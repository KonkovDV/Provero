"""The model: where its files come from, how they are checked, how a text becomes a vector.

The files are pinned by revision and SHA-256 in `model.json`; `fetch` downloads them once with
the standard library and refuses a file whose size or hash differ. `OnnxEmbedder` reads them from
disk only, so a customer's computer needs no network: copy the folder and point
`PROVERO_AI_MODEL_DIR` at it.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import urllib.request
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import Any

Vector = tuple[float, ...]

MANIFEST: dict[str, Any] = json.loads(resources.files("provero_ai").joinpath("model.json").read_text("utf-8"))
DEFAULT_DIR = Path("models") / "e5-small"


def model_dir() -> Path:
    """Where the model lives: `PROVERO_AI_MODEL_DIR`, or `models/e5-small` in the working folder."""
    return Path(os.environ.get("PROVERO_AI_MODEL_DIR", DEFAULT_DIR))


def default_threads() -> int:
    """Processor threads for the model: `PROVERO_AI_THREADS`, or up to four of the machine's cores."""
    raw = os.environ.get("PROVERO_AI_THREADS", "").strip()
    if raw:
        threads = int(raw)
        if threads < 1:
            raise ValueError(f"PROVERO_AI_THREADS must be a positive number, got {raw!r}")
        return threads
    return max(1, min(4, os.cpu_count() or 1))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(directory: Path) -> list[str]:
    """What is wrong with the model files in `directory`: missing, of another size or another hash."""
    problems = []
    for spec in MANIFEST["files"]:
        path = directory / spec["path"]
        if not path.is_file():
            problems.append(f"{spec['path']}: missing")
        elif path.stat().st_size != spec["size"]:
            problems.append(f"{spec['path']}: {path.stat().st_size} bytes, expected {spec['size']}")
        elif _sha256(path) != spec["sha256"]:
            problems.append(f"{spec['path']}: SHA-256 differs from model.json")
    return problems


def fetch(directory: Path) -> None:
    """Download the pinned files into `directory`, each checked before it is put in place."""
    base = MANIFEST["repository"] + "/resolve/" + MANIFEST["revision"] + "/"
    for spec in MANIFEST["files"]:
        target = directory / spec["path"]
        if target.is_file() and target.stat().st_size == spec["size"] and _sha256(target) == spec["sha256"]:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            # A fixed https address from model.json; nothing from a file or a user is fetched.
            with urllib.request.urlopen(base + spec["path"], timeout=600) as response:  # nosec B310
                received = 0
                for block in iter(lambda: response.read(1 << 20), b""):
                    received += len(block)
                    if received > spec["size"]:  # a wrong or endless answer stops here
                        break
                    tmp.write(block)
        part = Path(tmp.name)
        if part.stat().st_size != spec["size"] or _sha256(part) != spec["sha256"]:
            part.unlink()
            raise ValueError(f"{spec['path']}: downloaded file does not match model.json")
        part.replace(target)


# Texts tokenized at a time to count their lengths before batching.
LENGTH_BLOCK = 256

GOLDEN_TEXTS = (
    "Устройство бетонной подготовки",
    "Монтаж металлических конструкций каркаса",
    "Разработка грунта экскаватором в отвал",
)


class OnnxEmbedder:
    """Sentence vectors from the ONNX model: mean of the token states, scaled to length one.

    The same text gives the same vector on the same machine; nothing leaves the process. On start the
    embedder checks three fixed texts against `golden.json`: if this machine's vectors drift from the
    ones the evaluation was made with, it refuses rather than propose with an unmeasured model.

    Speed without other vectors. Texts go to the model in batches of similar length, so a batch carries
    little padding; a padded token is masked out and changes no sum over the real ones. The model's
    operations split work between threads by rows and heads, never inside one sum. The evaluation
    (`python -m provero_ai evaluate`) compares, on every run, the similarities on several threads with
    those on one thread, bit for bit; the batching by length was compared once with the batches of 32
    in the given order on every text of the evaluation, with the same result.
    """

    def __init__(
        self,
        directory: Path | None = None,
        *,
        check: bool = True,
        prefixes: dict[str, str] | None = None,
        threads: int | None = None,
    ) -> None:
        directory = directory or model_dir()
        self.directory = directory
        if check and (problems := verify(directory)):
            raise ValueError(
                f"Model in {directory} is not the pinned one: "
                + "; ".join(problems)
                + ". Run: python -m provero_ai fetch"
            )
        # Imported here: the checking core and the tests run without these packages.
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if hasattr(ort, "disable_telemetry_events"):
            ort.disable_telemetry_events()  # Windows builds of onnxruntime can report usage events
        self._np = np
        self.prefixes = dict(prefixes or MANIFEST["prefixes"])
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=int(MANIFEST["max_tokens"]))
        self._tokenizer.enable_padding()
        options = ort.SessionOptions()
        self.threads = threads if threads is not None else default_threads()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(directory / "onnx" / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self.runtime = {"onnxruntime": ort.__version__, "numpy": np.__version__, "threads": self.threads}
        if check:
            self.check_golden()

    def embed(self, texts: Sequence[str], kind: str = "query", batch: int = 16) -> list[Vector]:
        """One vector per text, in the order given.

        The texts go to the model shortest first, `batch` at a time, each batch padded to its own
        longest text: a batch of short work names no longer carries the padding of a long one. The
        model's time grows with the tokens it reads, and the padding was 69 % on top of the real ones
        in the evaluation's acts. Lengths are counted `LENGTH_BLOCK` texts at a time and each batch is
        tokenized on its own, so memory does not grow with the number of texts: one call over 50 000
        lines would pad all of them to the longest and hold them at once.
        """
        if not texts:
            return []
        np = self._np
        prefixed = [self.prefixes[kind] + text for text in texts]
        lengths: list[int] = []
        for start in range(0, len(prefixed), LENGTH_BLOCK):
            block = self._tokenizer.encode_batch(prefixed[start : start + LENGTH_BLOCK])
            lengths.extend(sum(e.attention_mask) for e in block)
        order = sorted(range(len(texts)), key=lambda i: (lengths[i], i))
        vectors: list[Vector | None] = [None] * len(texts)
        for start in range(0, len(order), batch):
            rows = order[start : start + batch]
            encoded = self._tokenizer.encode_batch([prefixed[i] for i in rows])
            ids = np.array([e.ids for e in encoded], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feeds["token_type_ids"] = np.zeros_like(ids)
            states = self._session.run(None, feeds)[0]
            weights = mask[..., None].astype(np.float32)
            pooled = (states * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
            pooled = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
            for row, vector in zip(rows, pooled, strict=True):
                vectors[row] = tuple(float(x) for x in vector)
        return [v for v in vectors if v is not None]

    def golden(self) -> list[list[float]]:
        """The fixed texts' full vectors, rounded to six places, as `golden.json` stores them."""
        return [[round(x, 6) for x in v] for v in self.embed(list(GOLDEN_TEXTS), "query")]

    def check_golden(self, min_cosine: float = 0.9999, tolerance: float = 2e-3) -> None:
        """Refuse when this machine's vectors drift from those the measurement was made with: every
        fixed text must point the same way (cosine) and no component may move more than `tolerance`."""
        stored = json.loads(resources.files("provero_ai").joinpath("golden.json").read_text("utf-8"))
        if stored["texts"] != list(GOLDEN_TEXTS) or stored["prefix"] != self.prefixes["query"]:
            raise ValueError("golden.json was made for other texts or another prefix")
        for got, want in zip(self.golden(), stored["vectors"], strict=True):
            if len(got) != len(want):
                raise ValueError("golden.json holds vectors of another size")
            cosine = sum(a * b for a, b in zip(got, want, strict=True)) / (
                math.sqrt(sum(a * a for a in got)) * math.sqrt(sum(b * b for b in want))
            )
            drift = max(abs(a - b) for a, b in zip(got, want, strict=True))
            if cosine < min_cosine or drift > tolerance:
                raise ValueError(
                    f"The model gives other vectors on this machine (cosine {cosine:.6f}, largest change "
                    f"{drift:.4f}); its proposals were not measured here"
                )
