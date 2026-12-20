"""Estimate positions a model proposed for act lines, and the ones a person confirmed.

The optional module `provero_ai` (version 0.2, experimental) writes this file; the checking core
only reads it, with the standard library. The file is a separate document, not marks inside the
act: the act comes from the contractor, and a mark there could be forged.

What the core guarantees:

- The file fits exactly the documents it was made for. It names the SHA-256 of the estimate and
  of every act text; a file made for other documents, or for a different set of acts, is refused.
- Only a position a person confirmed counts. A proposal nobody confirmed changes nothing: the
  verdict and every amount stay as they are without the file (tests/test_model_matches.py and
  the Reliability Lab check this).
- A confirmed position is used only for a line whose own rate code, section and cited position
  find nothing in the estimate. Its price, volume and grade are then checked like any other.
- With the customer's signing key set (PROVERO_SIGNING_KEY or --signing-key-file), the file must
  carry an HMAC-SHA256 of its content made with that key when a person confirmed it; a file
  written or changed by anyone without the key is refused.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Any

from provero.gge_parser import (
    estimate_code_index,
    find_estimate_item,
    parse_estimate_full,
    parse_ks2_act_full,
    text_sha256,
)
from provero.strict_json import canonical_jcs_bytes, loads_strict

FORMAT = "provero.model-matches.v1"
MAX_ROWS = 100_000


@dataclass(frozen=True)
class ModelMatches:
    """A checked matches file: what the core may use and what it only shows."""

    model: dict[str, Any]
    sha256: str  # of the file's text: the evidence record names the confirmation it used
    # SHA-256 of the act text -> the line's place in the act (from 1) -> (its line number, estimate key)
    confirmed: dict[str, dict[int, tuple[int, str]]] = field(default_factory=dict)
    # Proposals nobody confirmed yet: shown in the report, never used for money.
    pending: list[dict[str, Any]] = field(default_factory=list)


def signature(data: dict[str, Any], key: bytes) -> str:
    """HMAC-SHA256 of the file's content (RFC 8785 canonical JSON) without its own signature."""
    body = {k: v for k, v in data.items() if k != "signature"}
    return hmac.new(key, canonical_jcs_bytes(body), hashlib.sha256).hexdigest()


def _str(row: dict[str, Any], name: str, where: str) -> str:
    value = row.get(name)
    if not isinstance(value, str):
        raise ValueError(f"Model matches file: {where}.{name} must be a string")
    return value


def _int(row: dict[str, Any], name: str, where: str) -> int:
    value = row.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"Model matches file: {where}.{name} must be a non-negative integer")
    return value


def load_model_matches(
    raw: str, gge_xml: str, ks2_acts_xml: list[str], signing_key: bytes | None = None
) -> ModelMatches:
    """Read a matches file and check it against the estimate and acts the core is about to check."""
    data = loads_strict(raw)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"Model matches file: format must be {FORMAT!r}")
    if signing_key is not None:
        stated = data.get("signature")
        if not isinstance(stated, str) or not hmac.compare_digest(stated, signature(data, signing_key)):
            raise ValueError("Model matches file is not signed with the customer's key")
    if _str(data, "estimate_sha256", "file") != text_sha256(gge_xml):
        raise ValueError("Model matches file was made for another estimate")
    acts = data.get("acts")
    if not isinstance(acts, list):
        raise ValueError("Model matches file: acts must be a list")
    given = {text_sha256(text): text for text in ks2_acts_xml}
    named = [_str(a, "sha256", "acts[]") if isinstance(a, dict) else "" for a in acts]
    if sorted(named) != sorted(given):
        raise ValueError("Model matches file was made for another set of acts")
    model = data.get("model")
    if not isinstance(model, dict):
        raise ValueError("Model matches file: model must be an object")

    estimate = parse_estimate_full(gge_xml).items
    by_code = estimate_code_index(estimate)
    confirmed: dict[str, dict[int, tuple[int, str]]] = {}
    pending: list[dict[str, Any]] = []
    rows_seen = 0
    for entry in acts:
        act_sha = entry["sha256"]
        act = parse_ks2_act_full(given[act_sha])
        lines = entry.get("lines")
        if not isinstance(lines, list):
            raise ValueError("Model matches file: acts[].lines must be a list")
        for row in lines:
            rows_seen += 1
            if rows_seen > MAX_ROWS or not isinstance(row, dict):
                raise ValueError("Model matches file: too many rows or a row that is not an object")
            index = _int(row, "line_index", "lines[]")
            line_no = _int(row, "line_no", "lines[]")
            if not 1 <= index <= len(act.lines) or act.lines[index - 1].line_no != line_no:
                raise ValueError(
                    f"Model matches file: act {act.act_id} has no line {line_no} at place {index}"
                )
            line = act.lines[index - 1]
            choice = row.get("confirmed")
            if choice is None:
                if row.get("proposal") is not None or row.get("top"):
                    pending.append(
                        {
                            "act_id": act.act_id,
                            "line_no": line_no,
                            "code": line.code,
                            "name": line.name,
                            "proposal": row.get("proposal"),
                            "reason": row.get("reason", ""),
                            "top": row.get("top", []),
                        }
                    )
                continue
            if not isinstance(choice, str) or choice not in estimate:
                raise ValueError(f"Model matches file: confirmed position {choice!r} is not in the estimate")
            if find_estimate_item(estimate, by_code, line) is not None:
                raise ValueError(
                    f"Model matches file: line {line_no} of act {act.act_id} finds its position by its own code"
                )
            per_act = confirmed.setdefault(act_sha, {})
            if index in per_act:
                raise ValueError(f"Model matches file: line {line_no} of act {act.act_id} appears twice")
            per_act[index] = (line_no, choice)
    return ModelMatches(model=model, sha256=text_sha256(raw), confirmed=confirmed, pending=pending)
