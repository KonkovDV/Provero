"""Cryptographic RFC 6962 Merkle Tree & Hash-Chained Evidence Ledger.

Implements exact RFC 6962 section 2.1 Merkle Tree Hash (MTH) using largest-power-of-two
splitting (zero odd-node duplication / zero odd-leaf malleability) with domain separation
(0x00 leaf prefix, 0x01 interior node prefix).

Hardening invariants:
- Frozen immutable EvidenceEntry storing canonical payload JSON (external dict mutation cannot
  corrupt ledger state).
- Thread-safe operations guarded by RLock.
- Optional append-only JSONL disk persistence (fsync) and external anchor checkpoint file with
  optional HMAC-SHA256 root sealing. Note: production WORM requires independent admin isolation
  (S3 Object Lock / external TSA) outside the application host.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from provero.strict_json import loads_strict

_Row = TypeVar("_Row")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def _is_hex64(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX_CHARS for c in value)


def _canonical_json_str(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@contextlib.contextmanager
def _exclusive(handle: Any) -> Iterator[None]:
    """An exclusive lock on an open ledger file while the block runs. Two checks writing to one
    ledger at once would both chain to the same last entry and break the chain."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _canonical_json(obj: Any) -> bytes:
    return _canonical_json_str(obj).encode("utf-8")


def _hash_leaf(data: bytes) -> str:
    return hashlib.sha256(b"\x00" + data).hexdigest()


def _hash_node(left_hex: str, right_hex: str) -> str:
    return hashlib.sha256(b"\x01" + bytes.fromhex(left_hex) + bytes.fromhex(right_hex)).hexdigest()


def _largest_power_of_two_less_than(n: int) -> int:
    """Return largest k = 2^j such that k < n (RFC 6962 section 2.1)."""
    return 1 << ((n - 1).bit_length() - 1)


def _rfc6962_mth(leaf_hashes: list[str]) -> str:
    """Compute exact RFC 6962 section 2.1 Merkle Tree Hash over leaf hashes."""
    n = len(leaf_hashes)
    if n == 0:
        return hashlib.sha256(b"").hexdigest()
    if n == 1:
        return leaf_hashes[0]
    k = _largest_power_of_two_less_than(n)
    return _hash_node(_rfc6962_mth(leaf_hashes[:k]), _rfc6962_mth(leaf_hashes[k:]))


def _rfc6962_audit_path(index: int, leaf_hashes: list[str]) -> list[tuple[str, str]]:
    """Compute exact RFC 6962 section 2.1.1 inclusion proof as (direction, sibling_hash)."""
    n = len(leaf_hashes)
    if n <= 1:
        return []
    k = _largest_power_of_two_less_than(n)
    if index < k:
        path = _rfc6962_audit_path(index, leaf_hashes[:k])
        path.append(("R", _rfc6962_mth(leaf_hashes[k:])))
        return path
    path = _rfc6962_audit_path(index - k, leaf_hashes[k:])
    path.append(("L", _rfc6962_mth(leaf_hashes[:k])))
    return path


def _rfc6962_compact_path(index: int, leaf_hashes: list[str]) -> list[str]:
    """Compute compact direction-free RFC 9162 section 2.1.3.1 inclusion proof."""
    n = len(leaf_hashes)
    if n <= 1:
        return []
    k = _largest_power_of_two_less_than(n)
    if index < k:
        return [*_rfc6962_compact_path(index, leaf_hashes[:k]), _rfc6962_mth(leaf_hashes[k:])]
    return [*_rfc6962_compact_path(index - k, leaf_hashes[k:]), _rfc6962_mth(leaf_hashes[:k])]


def _rfc6962_consistency_subproof(m: int, leaf_hashes: list[str], is_complete: bool) -> list[str]:
    """Compute RFC 6962 section 2.1.2 SUBPROOF(m, D[n], b)."""
    n = len(leaf_hashes)
    if m == n:
        return [] if is_complete else [_rfc6962_mth(leaf_hashes)]
    k = _largest_power_of_two_less_than(n)
    if m <= k:
        return [
            *_rfc6962_consistency_subproof(m, leaf_hashes[:k], is_complete),
            _rfc6962_mth(leaf_hashes[k:]),
        ]
    return [
        *_rfc6962_consistency_subproof(m - k, leaf_hashes[k:], False),
        _rfc6962_mth(leaf_hashes[:k]),
    ]


@dataclass(frozen=True)
class EvidenceEntry:
    index: int
    timestamp_utc: str
    contract_id: str
    actor_id: str
    verifier_id: str
    verdict: str
    payload_json: str
    prev_hash: str
    entry_hash: str

    @property
    def payload(self) -> dict[str, Any]:
        """Return a fresh copy of the payload dict so callers cannot mutate ledger state."""
        return json.loads(self.payload_json)

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "timestamp_utc": self.timestamp_utc,
            "contract_id": self.contract_id,
            "actor_id": self.actor_id,
            "verifier_id": self.verifier_id,
            "verdict": self.verdict,
            "payload": json.loads(self.payload_json),
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


def _rows(path: Path, read: Callable[[Any], _Row]) -> Iterator[_Row]:
    """The rows of a JSONL file of the ledger; one that cannot be read is named by its number.

    A row ends with a line feed only. An act number may hold U+2028 or U+0085, which `splitlines` takes
    for the end of a line: with it one act of a contractor would leave the customer's ledger unreadable."""
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if not line.strip():
            continue
        try:
            row = read(loads_strict(line))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Evidence ledger {path} fails its own check: Unreadable row {number}") from exc
        yield row


class MerkleEvidenceLedger:
    """Append-only cryptographic evidence log with RFC 6962 Merkle proofs and optional persistence."""

    GENESIS_HASH = "0" * 64

    def __init__(
        self,
        storage_path: Path | None = None,
        anchor_path: Path | None = None,
        signing_key: bytes | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._storage_path = storage_path
        self._anchor_path = anchor_path
        self._signing_key = signing_key
        self._entries: list[EvidenceEntry] = []
        self._anchored_roots: list[tuple[int, str, str | None]] = []

        if self._storage_path and self._storage_path.exists():
            self._load_from_disk()
        if self._anchor_path and self._anchor_path.exists():
            self._load_anchors_from_disk()
        # A ledger read from disk is checked before anything is added to it: a broken chain is
        # reported at the next check, not found months later, and a new entry never covers it.
        if self._entries or self._anchored_roots:
            ok, reason = self.verify_integrity()
            if not ok:
                raise ValueError(f"Evidence ledger {self._storage_path} fails its own check: {reason}")

    def _seal_anchor(self, size: int, root_hex: str) -> str | None:
        if self._signing_key is None:
            return None
        msg = f"{size}:{root_hex}".encode()
        return hmac.new(self._signing_key, msg, hashlib.sha256).hexdigest()

    def _load_from_disk(self) -> None:
        if self._storage_path is None:
            return
        self._entries.extend(
            _rows(
                self._storage_path,
                lambda row: EvidenceEntry(
                    index=int(row["index"]),
                    timestamp_utc=str(row["timestamp_utc"]),
                    contract_id=str(row["contract_id"]),
                    actor_id=str(row["actor_id"]),
                    verifier_id=str(row["verifier_id"]),
                    verdict=str(row["verdict"]),
                    payload_json=_canonical_json_str(row["payload"]),
                    prev_hash=str(row["prev_hash"]),
                    entry_hash=str(row["entry_hash"]),
                ),
            )
        )

    def _load_anchors_from_disk(self) -> None:
        if self._anchor_path is None:
            return
        self._anchored_roots.extend(
            _rows(
                self._anchor_path,
                lambda row: (int(row["tree_size"]), str(row["merkle_root"]), row.get("hmac_sha256")),
            )
        )

    def append(
        self,
        contract_id: str,
        actor_id: str,
        verifier_id: str,
        verdict: str,
        payload: dict[str, Any],
    ) -> EvidenceEntry:
        if not actor_id.strip() or not verifier_id.strip():
            raise ValueError("Evidence ledger requires non-empty actor_id and verifier_id")
        if actor_id.strip().lower() == verifier_id.strip().lower():
            raise ValueError("Evidence ledger rejects self-verified entries (actor == verifier)")

        # Snapshot payload canonically immediately so later caller mutation has zero effect
        canonical_payload_str = _canonical_json_str(payload)
        canonical_payload_obj = json.loads(canonical_payload_str)

        with self._lock:
            index = len(self._entries)
            prev_hash = self._entries[-1].entry_hash if self._entries else self.GENESIS_HASH
            ts = datetime.now(UTC).isoformat()
            body = {
                "index": index,
                "timestamp_utc": ts,
                "contract_id": contract_id,
                "actor_id": actor_id,
                "verifier_id": verifier_id,
                "verdict": verdict,
                "payload": canonical_payload_obj,
                "prev_hash": prev_hash,
            }
            entry_hash = _hash_leaf(_canonical_json(body))
            entry = EvidenceEntry(
                index=index,
                timestamp_utc=ts,
                contract_id=contract_id,
                actor_id=actor_id,
                verifier_id=verifier_id,
                verdict=verdict,
                payload_json=canonical_payload_str,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
            if self._storage_path is not None:
                self._storage_path.parent.mkdir(parents=True, exist_ok=True)
                with self._storage_path.open("a+", encoding="utf-8") as fh, _exclusive(fh):
                    fh.seek(0)
                    on_disk = sum(1 for line in fh if line.strip())
                    if on_disk != index:
                        raise ValueError(
                            f"Evidence ledger {self._storage_path} changed on disk since it was opened"
                        )
                    fh.seek(0, os.SEEK_END)
                    fh.write(_canonical_json_str(entry.to_storage_dict()) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            self._entries.append(entry)
            return entry

    @property
    def entries(self) -> list[EvidenceEntry]:
        with self._lock:
            return list(self._entries)

    def merkle_root(self, up_to_count: int | None = None) -> str:
        """Compute exact RFC 6962 binary Merkle root over entry hashes."""
        with self._lock:
            subset = self._entries if up_to_count is None else self._entries[:up_to_count]
            if not subset:
                return self.GENESIS_HASH
            return _rfc6962_mth([e.entry_hash for e in subset])

    def anchor_root(self) -> tuple[int, str]:
        """Snapshot current (tree_size, merkle_root) and optionally persist sealed anchor."""
        with self._lock:
            size = len(self._entries)
            root = self.merkle_root()
            mac = self._seal_anchor(size, root)
            self._anchored_roots.append((size, root, mac))
            if self._anchor_path is not None:
                self._anchor_path.parent.mkdir(parents=True, exist_ok=True)
                rec = {"tree_size": size, "merkle_root": root, "hmac_sha256": mac}
                with self._anchor_path.open("a", encoding="utf-8") as fh:
                    fh.write(_canonical_json_str(rec) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            return size, root

    def inclusion_proof(self, index: int) -> list[tuple[str, str]]:
        """Generate exact RFC 6962 Merkle inclusion proof as list of (direction, sibling_hash)."""
        with self._lock:
            if index < 0 or index >= len(self._entries):
                raise IndexError(f"Entry index out of range: {index}")
            return _rfc6962_audit_path(index, [e.entry_hash for e in self._entries])

    def compact_inclusion_proof(self, index: int) -> list[str]:
        """Generate compact direction-free RFC 9162 inclusion proof (list of sibling hex hashes)."""
        with self._lock:
            if index < 0 or index >= len(self._entries):
                raise IndexError(f"Entry index out of range: {index}")
            return _rfc6962_compact_path(index, [e.entry_hash for e in self._entries])

    @staticmethod
    def verify_compact_inclusion(
        entry_hash: str,
        index: int,
        tree_size: int,
        proof: Sequence[str],
        expected_root: str,
    ) -> bool:
        """Verify direction-free RFC 9162 section 2.1.3.2 inclusion proof."""
        if tree_size <= 0 or not (0 <= index < tree_size):
            return False
        if not (_is_hex64(entry_hash) and _is_hex64(expected_root)):
            return False
        fn = index
        sn = tree_size - 1
        acc = entry_hash.lower()
        for sibling in proof:
            if sn == 0 or not _is_hex64(sibling):
                return False
            if (fn & 1) or (fn == sn):
                acc = _hash_node(sibling, acc)
                if not (fn & 1):
                    while (fn & 1) == 0 and fn != 0:
                        fn >>= 1
                        sn >>= 1
            else:
                acc = _hash_node(acc, sibling)
            fn >>= 1
            sn >>= 1
        return sn == 0 and hmac.compare_digest(acc, expected_root.lower())

    def consistency_proof(self, old_size: int, new_size: int | None = None) -> list[str]:
        """Generate RFC 6962 section 2.1.2 consistency proof between two ledger checkpoints."""
        with self._lock:
            target = len(self._entries) if new_size is None else new_size
            if old_size <= 0 or target > len(self._entries) or old_size > target:
                raise ValueError(f"Invalid consistency proof range: old_size={old_size}, new_size={target}")
            if old_size == target:
                return []
            leaves = [e.entry_hash for e in self._entries[:target]]
            return _rfc6962_consistency_subproof(old_size, leaves, True)

    @staticmethod
    def verify_consistency_proof(
        old_size: int,
        new_size: int,
        old_root: str,
        new_root: str,
        proof: Sequence[str],
    ) -> bool:
        """Verify RFC 6962/9162 append-only consistency proof in O(log n) hashes."""
        if old_size <= 0 or old_size > new_size:
            return False
        if not (_is_hex64(old_root) and _is_hex64(new_root)):
            return False
        old_norm = old_root.lower()
        new_norm = new_root.lower()
        if old_size == new_size:
            return len(proof) == 0 and hmac.compare_digest(old_norm, new_norm)
        proof_list = list(proof)
        if not proof_list or not all(_is_hex64(item) for item in proof_list):
            return False

        node = old_size - 1
        last_node = new_size - 1
        while node & 1:
            node >>= 1
            last_node >>= 1

        if node != 0:
            fn_hash = proof_list[0].lower()
            sn_hash = proof_list[0].lower()
            rest = proof_list[1:]
        else:
            fn_hash = old_norm
            sn_hash = old_norm
            rest = proof_list

        for sibling in rest:
            if last_node == 0:
                return False
            if (node & 1) or (node == last_node):
                fn_hash = _hash_node(sibling, fn_hash)
                sn_hash = _hash_node(sibling, sn_hash)
                while node != 0 and (node & 1) == 0:
                    node >>= 1
                    last_node >>= 1
            else:
                sn_hash = _hash_node(sn_hash, sibling)
            node >>= 1
            last_node >>= 1

        return (
            last_node == 0
            and hmac.compare_digest(fn_hash, old_norm)
            and hmac.compare_digest(sn_hash, new_norm)
        )

    @staticmethod
    def verify_inclusion_proof(entry_hash: str, proof: list[tuple[str, str]], expected_root: str) -> bool:
        if not (_is_hex64(entry_hash) and _is_hex64(expected_root)):
            return False
        acc = entry_hash.lower()
        for direction, sibling in proof:
            if not _is_hex64(sibling):
                return False
            if direction == "R":
                acc = _hash_node(acc, sibling)
            elif direction == "L":
                acc = _hash_node(sibling, acc)
            else:
                return False
        return hmac.compare_digest(acc, expected_root.lower())

    def verify_integrity(self) -> tuple[bool, str]:
        """Recompute all leaf hashes, chain links, and anchored RFC 6962 Merkle checkpoints."""
        with self._lock:
            prev = self.GENESIS_HASH
            for i, e in enumerate(self._entries):
                if e.index != i:
                    return False, f"Index mismatch at position {i}"
                if e.prev_hash != prev:
                    return False, f"Broken hash chain at index {i}"
                body = {
                    "index": e.index,
                    "timestamp_utc": e.timestamp_utc,
                    "contract_id": e.contract_id,
                    "actor_id": e.actor_id,
                    "verifier_id": e.verifier_id,
                    "verdict": e.verdict,
                    "payload": e.payload,
                    "prev_hash": e.prev_hash,
                }
                recomputed = _hash_leaf(_canonical_json(body))
                if not hmac.compare_digest(recomputed, e.entry_hash):
                    return False, f"Payload tampered at index {i} (hash mismatch)"
                prev = e.entry_hash

            for size, expected_root, mac in self._anchored_roots:
                if size > len(self._entries):
                    return False, f"Entries truncated below anchored size {size}"
                actual_root = self.merkle_root(up_to_count=size)
                if not hmac.compare_digest(actual_root, expected_root):
                    return False, f"Anchored Merkle root mismatch at size {size}"
                if self._signing_key is not None:
                    expected_mac = self._seal_anchor(size, expected_root)
                    if not mac or not expected_mac or not hmac.compare_digest(mac, expected_mac):
                        return False, f"Anchored root HMAC verification failed at size {size}"

            return True, "OK"
