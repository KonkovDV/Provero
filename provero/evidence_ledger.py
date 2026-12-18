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

import hashlib
import hmac
import json
import os
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _canonical_json_str(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _canonical_json(obj: Any) -> bytes:
    return _canonical_json_str(obj).encode("utf-8")


def _hash_leaf(data: bytes) -> str:
    return hashlib.sha256(b"\x00" + data).hexdigest()


def _hash_node(left_hex: str, right_hex: str) -> str:
    return hashlib.sha256(
        b"\x01" + bytes.fromhex(left_hex) + bytes.fromhex(right_hex)
    ).hexdigest()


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

    def _seal_anchor(self, size: int, root_hex: str) -> str | None:
        if self._signing_key is None:
            return None
        msg = f"{size}:{root_hex}".encode()
        return hmac.new(self._signing_key, msg, hashlib.sha256).hexdigest()

    def _load_from_disk(self) -> None:
        if self._storage_path is None:
            return
        for line in self._storage_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            self._entries.append(
                EvidenceEntry(
                    index=int(row["index"]),
                    timestamp_utc=str(row["timestamp_utc"]),
                    contract_id=str(row["contract_id"]),
                    actor_id=str(row["actor_id"]),
                    verifier_id=str(row["verifier_id"]),
                    verdict=str(row["verdict"]),
                    payload_json=_canonical_json_str(row["payload"]),
                    prev_hash=str(row["prev_hash"]),
                    entry_hash=str(row["entry_hash"]),
                )
            )

    def _load_anchors_from_disk(self) -> None:
        if self._anchor_path is None:
            return
        for line in self._anchor_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            self._anchored_roots.append(
                (int(row["tree_size"]), str(row["merkle_root"]), row.get("hmac_sha256"))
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
            self._entries.append(entry)
            if self._storage_path is not None:
                self._storage_path.parent.mkdir(parents=True, exist_ok=True)
                with self._storage_path.open("a", encoding="utf-8") as fh:
                    fh.write(_canonical_json_str(entry.to_storage_dict()) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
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

    @staticmethod
    def verify_inclusion_proof(
        entry_hash: str, proof: list[tuple[str, str]], expected_root: str
    ) -> bool:
        acc = entry_hash
        for direction, sibling in proof:
            if direction == "R":
                acc = _hash_node(acc, sibling)
            elif direction == "L":
                acc = _hash_node(sibling, acc)
            else:
                return False
        return hmac.compare_digest(acc, expected_root)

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
