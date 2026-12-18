"""Cryptographic Merkle Tree & Hash-Chained WORM Evidence Ledger (RFC 6962 style).

Addresses database-administrator tamper risk:
- Every record is hash-chained to the previous entry (prev_hash) AND indexed into
  a binary SHA-256 Merkle Tree with domain separation (0x00 leaf, 0x01 internal node).
- Anchored Merkle roots allow external verification of any historical entry via
  inclusion proofs, detecting even single-byte tampering by a privileged DB admin.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any


def _canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _hash_leaf(data: bytes) -> str:
    return hashlib.sha256(b"\x00" + data).hexdigest()


def _hash_node(left_hex: str, right_hex: str) -> str:
    return hashlib.sha256(
        b"\x01" + bytes.fromhex(left_hex) + bytes.fromhex(right_hex)
    ).hexdigest()


@dataclass
class EvidenceEntry:
    index: int
    timestamp_utc: str
    contract_id: str
    actor_id: str
    verifier_id: str
    verdict: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str


class MerkleEvidenceLedger:
    """Append-only cryptographic evidence log with Merkle root anchoring & tamper detection."""

    GENESIS_HASH = "0" * 64

    def __init__(self) -> None:
        self._entries: list[EvidenceEntry] = []
        self._anchored_roots: list[tuple[int, str]] = []

    def append(
        self,
        contract_id: str,
        actor_id: str,
        verifier_id: str,
        verdict: str,
        payload: dict[str, Any],
    ) -> EvidenceEntry:
        if actor_id.strip().lower() == verifier_id.strip().lower():
            raise ValueError("Evidence ledger rejects self-verified entries (actor == verifier)")

        index = len(self._entries)
        prev_hash = self._entries[-1].entry_hash if self._entries else self.GENESIS_HASH
        ts = datetime.now(timezone.utc).isoformat()
        body = {
            "index": index,
            "timestamp_utc": ts,
            "contract_id": contract_id,
            "actor_id": actor_id,
            "verifier_id": verifier_id,
            "verdict": verdict,
            "payload": payload,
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
            payload=payload,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[EvidenceEntry]:
        return list(self._entries)

    def merkle_root(self, up_to_count: int | None = None) -> str:
        """Compute RFC 6962-style binary Merkle root over entry hashes."""
        subset = self._entries if up_to_count is None else self._entries[:up_to_count]
        if not subset:
            return self.GENESIS_HASH
        level = [e.entry_hash for e in subset]
        while len(level) > 1:
            next_level: list[str] = []
            for i in range(0, len(level), 2):
                left = level[i]
                right = level[i + 1] if i + 1 < len(level) else left
                next_level.append(_hash_node(left, right))
            level = next_level
        return level[0]

    def anchor_root(self) -> tuple[int, str]:
        """Snapshot current (tree_size, merkle_root) for external WORM/timestamp anchoring."""
        checkpoint = (len(self._entries), self.merkle_root())
        self._anchored_roots.append(checkpoint)
        return checkpoint

    def inclusion_proof(self, index: int) -> list[tuple[str, str]]:
        """Generate Merkle inclusion proof as list of (direction, sibling_hash)."""
        if index < 0 or index >= len(self._entries):
            raise IndexError(f"Entry index out of range: {index}")
        proof: list[tuple[str, str]] = []
        level = [e.entry_hash for e in self._entries]
        pos = index
        while len(level) > 1:
            if pos % 2 == 0:
                sib = level[pos + 1] if pos + 1 < len(level) else level[pos]
                proof.append(("R", sib))
            else:
                sib = level[pos - 1]
                proof.append(("L", sib))
            next_level = []
            for i in range(0, len(level), 2):
                left = level[i]
                right = level[i + 1] if i + 1 < len(level) else left
                next_level.append(_hash_node(left, right))
            level = next_level
            pos //= 2
        return proof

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
        return acc == expected_root

    def verify_integrity(self) -> tuple[bool, str]:
        """Recompute all leaf hashes, chain links, and anchored Merkle checkpoints."""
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
            if recomputed != e.entry_hash:
                return False, f"Payload tampered at index {i} (hash mismatch)"
            prev = e.entry_hash

        for size, expected_root in self._anchored_roots:
            if size > len(self._entries):
                return False, f"Entries truncated below anchored size {size}"
            actual_root = self.merkle_root(up_to_count=size)
            if actual_root != expected_root:
                return False, f"Anchored Merkle root mismatch at size {size}"

        return True, "OK"
