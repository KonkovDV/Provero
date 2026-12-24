"""Tests for SOTA modules ported from KonkovDV flagship repos (0 runtime deps)."""

from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path

import pytest

from provero import (
    ConstructionAnonymizer,
    MerkleEvidenceLedger,
    ProveroKernel,
    StrictJsonError,
    WDLContract,
    canonical_jcs,
    loads_strict,
    verify_1c_protocol_independently,
)
from provero.cli import main as cli_main
from provero.onec_bridge import to_1c_protocol
from provero.wdl import VerificationLevel

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def _make_contract() -> WDLContract:
    return WDLContract(
        contract_id="urn:provero:construction:sota-test:v1",
        intent="Verify KS-2 acts deterministically",
        executor_id="contractor_intake",
        verifier_id="provero_deterministic_verifier_v1",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )


def test_strict_json_rejects_duplicate_keys_nan_surrogates_and_depth() -> None:
    with pytest.raises(StrictJsonError, match="Duplicate"):
        loads_strict('{"a": 1, "a": 2}')
    with pytest.raises(StrictJsonError, match="Non-finite"):
        loads_strict('{"x": NaN}')
    with pytest.raises(StrictJsonError, match="Non-finite"):
        loads_strict('{"x": Infinity}')
    with pytest.raises(StrictJsonError, match="surrogate"):
        loads_strict('{"s": "\\ud800"}')
    with pytest.raises(StrictJsonError, match="depth"):
        loads_strict("[" * 70 + "0" + "]" * 70)
    assert loads_strict('{"ok": 42, "cyr": "Проверо"}') == {"ok": 42, "cyr": "Проверо"}


def test_rfc8785_jcs_utf16_key_ordering_and_numbers() -> None:
    # RFC 8785 section 3.2.3: keys sorted by UTF-16 code units (BMP < supplementary)
    obj = {"\u20ac": "Euro", "\r": "CR", "\n": "LF", "1": "One", "\U0001f600": "Emoji", "\u0080": "Ctrl"}
    assert canonical_jcs(obj) == ('{"\\n":"LF","\\r":"CR","1":"One","\u0080":"Ctrl","€":"Euro","😀":"Emoji"}')
    assert canonical_jcs({"z": -0.0, "a": 1.0, "b": True, "c": None}) == ('{"a":1,"b":true,"c":null,"z":0}')
    with pytest.raises(StrictJsonError):
        canonical_jcs({"big": 2**53})


def test_notary_ast_isolation() -> None:
    """Enforce KonkovDV/Poruchenie pattern: notary.py must NOT import primary parser/kernel.

    The one module it shares with the checker is the strict JSON reader; the test names what is
    allowed, so a new module of the core cannot slip in."""
    allowed = {"provero.strict_json"}
    tree = ast.parse((ROOT / "provero" / "notary.py").read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module or "." for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    own = {name for name in imported if name.split(".")[0] in {"provero", "provero_ai", ""}}
    assert own == allowed
    # Its sums are whole kopecks: there is no decimal context of the host program to depend on.
    assert "decimal" not in imported


def test_merkle_compact_inclusion_and_consistency_proofs() -> None:
    ledger = MerkleEvidenceLedger()
    for i in range(11):
        ledger.append("urn:test", "actor", "verifier", "VERIFIED", {"seq": i})
    full_root = ledger.merkle_root()
    tree_size = len(ledger.entries)

    for idx in range(tree_size):
        proof = ledger.compact_inclusion_proof(idx)
        assert MerkleEvidenceLedger.verify_compact_inclusion(
            ledger.entries[idx].entry_hash, idx, tree_size, proof, full_root
        )
        assert not MerkleEvidenceLedger.verify_compact_inclusion("0" * 64, idx, tree_size, proof, full_root)

    # RFC 6962/9162 consistency proofs across all (old_size, new_size) pairs
    for old_size in (1, 2, 3, 4, 5, 7, 8, 10, 11):
        old_root = ledger.merkle_root(up_to_count=old_size)
        for new_size in range(old_size, tree_size + 1):
            new_root = ledger.merkle_root(up_to_count=new_size)
            cproof = ledger.consistency_proof(old_size, new_size)
            assert MerkleEvidenceLedger.verify_consistency_proof(
                old_size, new_size, old_root, new_root, cproof
            ), f"Consistency failed for ({old_size}, {new_size})"
            assert not MerkleEvidenceLedger.verify_consistency_proof(
                old_size, new_size, "f" * 64 if old_size < new_size else "a" * 64, new_root, cproof
            )

    # Malformed / non-ASCII hex inputs must return False (never crash with TypeError or ValueError).
    sample_leaf = ledger.entries[0].entry_hash
    sample_compact = ledger.compact_inclusion_proof(0)
    sample_inc = ledger.inclusion_proof(0)
    sample_cons = ledger.consistency_proof(3, tree_size)
    assert MerkleEvidenceLedger.verify_compact_inclusion(
        sample_leaf.upper(), 0, tree_size, [s.upper() for s in sample_compact], full_root.upper()
    )
    assert MerkleEvidenceLedger.verify_inclusion_proof(
        sample_leaf.upper(), [(d, s.upper()) for d, s in sample_inc], full_root.upper()
    )
    assert MerkleEvidenceLedger.verify_consistency_proof(
        3, tree_size, ledger.merkle_root(3).upper(), full_root.upper(), [s.upper() for s in sample_cons]
    )
    for bad in ("я" * 64, "z" * 64, "abc"):
        assert not MerkleEvidenceLedger.verify_compact_inclusion(bad, 0, tree_size, sample_compact, full_root)
        assert not MerkleEvidenceLedger.verify_compact_inclusion(
            sample_leaf, 0, tree_size, sample_compact, bad
        )
        assert not MerkleEvidenceLedger.verify_compact_inclusion(
            sample_leaf, 0, tree_size, [bad, *sample_compact[1:]], full_root
        )
        assert not MerkleEvidenceLedger.verify_consistency_proof(3, tree_size, bad, full_root, sample_cons)
        assert not MerkleEvidenceLedger.verify_consistency_proof(
            3, tree_size, ledger.merkle_root(3), bad, sample_cons
        )
        assert not MerkleEvidenceLedger.verify_consistency_proof(
            3, tree_size, ledger.merkle_root(3), full_root, [bad, *sample_cons[1:]]
        )
        assert not MerkleEvidenceLedger.verify_inclusion_proof(bad, sample_inc, full_root)
        assert not MerkleEvidenceLedger.verify_inclusion_proof(sample_leaf, sample_inc, bad)
        assert not MerkleEvidenceLedger.verify_inclusion_proof(sample_leaf, [("R", bad)], full_root)


def test_notary_verifies_valid_1c_protocol_and_blocks_tampering(tmp_path: Path) -> None:
    key = b"notary-secret-key-for-tests-only-not-a-secret"
    kernel = ProveroKernel(ledger_signing_key=key)
    # Seed prior entries so tree_size > 1 exercises real non-empty RFC 9162 inclusion proof
    for i in range(4):
        kernel.ledger.append("urn:seed", "actor", "verifier", "VERIFIED", {"seed": i})

    report = kernel.run_construction_audit(
        contract=_make_contract(),
        gge_xml=(EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={
            k: Decimal(str(v))
            for k, v in json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8")).items()
        },
    )
    proto = to_1c_protocol(report, signing_key=key, require_hmac=True)
    raw = json.dumps(proto, ensure_ascii=False)
    idx = report["evidence"]["index"]
    proof = kernel.ledger.compact_inclusion_proof(idx)

    ok_res = verify_1c_protocol_independently(
        raw,
        signing_key=key,
        require_hmac=True,
        max_age_seconds=300,
        expected_merkle_root=report["evidence"]["merkle_root"],
        compact_inclusion_proof=proof,
    )
    assert ok_res.ok, ok_res.violations
    assert ok_res.verdict_code == "NOTARY_VERIFIED"

    # Duplicate key injection attack must be rejected by strict RFC 7493 parser
    dup_raw = raw[:-1] + ',"ЗапретОплаты":false}'
    dup_res = verify_1c_protocol_independently(dup_raw, signing_key=key, require_hmac=True)
    assert not dup_res.ok
    assert dup_res.verdict_code == "NOTARY_REJECTED_STRICT_JSON"

    # Tampered payment gate flag must be rejected
    tampered = dict(proto)
    tampered["ЗапретОплаты"] = False
    bad_res = verify_1c_protocol_independently(
        json.dumps(tampered, ensure_ascii=False), signing_key=key, require_hmac=True
    )
    assert not bad_res.ok

    # CLI verify-protocol integration test
    proto_path = tmp_path / "proto.json"
    proof_path = tmp_path / "proof.json"
    key_path = tmp_path / "hmac.key"
    proto_path.write_text(raw, encoding="utf-8")
    proof_path.write_text(json.dumps(proof), encoding="utf-8")
    key_path.write_text(key.decode("utf-8"), encoding="utf-8")
    rc = cli_main(
        [
            "verify-protocol",
            "--protocol",
            str(proto_path),
            "--signing-key-file",
            str(key_path),
            "--require-hmac",
            "--expected-root",
            report["evidence"]["merkle_root"],
            "--proof-json",
            str(proof_path),
        ]
    )
    assert rc == 0


def test_anonymizer_scrubs_pii_and_preserves_scaled_overpayment_math(tmp_path: Path) -> None:
    gge_src = (EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8")
    gge_with_pii = gge_src.replace(
        "<ObjectName>",
        "<Contractor>ООО «СтройИнвест-М» ИНН 7701234567 +7 (495) 123-45-67 a@b.ru</Contractor><ObjectName>",
    )
    gge_file = tmp_path / "est.gge.xml"
    gge_file.write_text(gge_with_pii, encoding="utf-8")
    ks2_file = EXAMPLES / "ks2_07_overpayment.xml"
    ks6a_file = EXAMPLES / "ks6a_prior.json"

    out_dir = tmp_path / "anon_out"
    anon = ConstructionAnonymizer(shift_days=100, price_scale=Decimal("2"))
    stats = anon.anonymize_package(
        gge_path=gge_file, ks2_paths=[ks2_file], ks6a_path=ks6a_file, out_dir=out_dir
    )
    assert stats.files_processed == 3
    assert stats.pseudonyms_issued >= 2
    assert stats.prices_scaled > 0

    anon_gge = (out_dir / "estimate.xml").read_text(encoding="utf-8")
    assert "СтройИнвест" not in anon_gge
    assert "7701234567" not in anon_gge
    assert "a@b.ru" not in anon_gge

    # Verify the anonymized package still audits cleanly and scales overpayment by ~2x
    kernel = ProveroKernel()
    orig_report = kernel.run_construction_audit(
        contract=_make_contract(),
        gge_xml=gge_src,
        ks2_acts_xml=[ks2_file.read_text(encoding="utf-8")],
        prior_ks6a_cumulative={
            k: Decimal(str(v)) for k, v in json.loads(ks6a_file.read_text(encoding="utf-8")).items()
        },
    )
    anon_report = kernel.run_construction_audit(
        contract=_make_contract(),
        gge_xml=anon_gge,
        ks2_acts_xml=[(out_dir / "act_001.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={
            k: Decimal(str(v))
            for k, v in json.loads((out_dir / "ks6a.json").read_text(encoding="utf-8")).items()
        },
    )
    assert anon_report["final_verdict"] == orig_report["final_verdict"] == "BLOCKED_OVERPAYMENT"
    orig_total = Decimal(orig_report["audit"]["total_overpayment_rub"])
    anon_total = Decimal(anon_report["audit"]["total_overpayment_rub"])
    # Price scaling by 2x scales monetary overpayment by 2x (up to kopeck rounding)
    assert abs(anon_total - (orig_total * Decimal("2"))) <= Decimal("1.00")

    # CLI anonymize smoke test
    cli_out = tmp_path / "cli_anon"
    rc = cli_main(
        [
            "anonymize",
            "--gge",
            str(EXAMPLES / "simple_estimate_sections.xml"),
            "--ks2",
            str(EXAMPLES / "ks2_from_1c.csv"),
            "--out-dir",
            str(cli_out),
            "--shift-days",
            "30",
        ]
    )
    assert rc == 0
    assert sorted(p.name for p in cli_out.iterdir()) == ["act_001.csv", "estimate.xml"]


def test_schemas_and_cyclonedx_sbom_are_valid() -> None:
    for rel in ("schemas/1c_protocol.schema.json", "schemas/evidence_bundle.schema.json", "sbom.cdx.json"):
        data = loads_strict((ROOT / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict)
    sbom = loads_strict((ROOT / "sbom.cdx.json").read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["components"] == []


# --- RFC 9162 conformance against verifiers written from the RFC text, not from this code ---------


def _rfc_node(left: str, right: str) -> str:
    import hashlib

    return hashlib.sha256(b"\x01" + bytes.fromhex(left) + bytes.fromhex(right)).hexdigest()


def _rfc9162_inclusion(index: int, size: int, path: list[str], root: str, leaf: str) -> bool:
    """RFC 9162 section 2.1.3.2, step by step."""
    if index >= size:
        return False
    fn, sn, r = index, size - 1, leaf
    for p in path:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            r = _rfc_node(p, r)
            while not fn & 1 and fn != 0:
                fn, sn = fn >> 1, sn >> 1
        else:
            r = _rfc_node(r, p)
        fn, sn = fn >> 1, sn >> 1
    return sn == 0 and r == root


def _rfc9162_consistency(first: int, second: int, first_hash: str, second_hash: str, path: list[str]) -> bool:
    """RFC 9162 section 2.1.4.2, step by step; equal sizes need an empty proof and equal roots."""
    if first == second:
        return not path and first_hash == second_hash
    if not path:
        return False
    if first & (first - 1) == 0:
        path = [first_hash, *path]
    fn, sn = first - 1, second - 1
    while fn & 1:
        fn, sn = fn >> 1, sn >> 1
    fr = sr = path[0]
    for c in path[1:]:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            fr, sr = _rfc_node(c, fr), _rfc_node(c, sr)
            while not fn & 1 and fn != 0:
                fn, sn = fn >> 1, sn >> 1
        else:
            sr = _rfc_node(sr, c)
        fn, sn = fn >> 1, sn >> 1
    return fr == first_hash and sr == second_hash and sn == 0


def test_the_ledger_proofs_agree_with_rfc9162_on_every_small_tree() -> None:
    # A review read the verifiers as shifting inside the branches only. Whatever the reading, the
    # property is checked here: for every tree of 1 to 32 entries and every index and pair, the
    # ledger's proofs pass the RFC verifiers, the ledger's verifiers pass proofs the RFC way, and a
    # proof with one sibling changed is refused by both.
    from provero.evidence_ledger import MerkleEvidenceLedger, _rfc6962_mth

    size_max = 32
    ledger = MerkleEvidenceLedger()
    for i in range(size_max):
        ledger.append("urn:rfc", "actor", "verifier", "VERIFIED", {"i": i})
    hashes = [e.entry_hash for e in ledger.entries]

    def rfc_path(m: int, leaves: list[str]) -> list[str]:  # RFC 9162 2.1.3.1 PATH(m, D[n])
        if len(leaves) == 1:
            return []
        k = 1 << ((len(leaves) - 1).bit_length() - 1)
        if m < k:
            return [*rfc_path(m, leaves[:k]), _rfc6962_mth(leaves[k:])]
        return [*rfc_path(m - k, leaves[k:]), _rfc6962_mth(leaves[:k])]

    for size in range(1, size_max + 1):
        root = _rfc6962_mth(hashes[:size])
        for index in range(size):
            path = rfc_path(index, hashes[:size])
            assert MerkleEvidenceLedger.verify_compact_inclusion(hashes[index], index, size, path, root)
            assert _rfc9162_inclusion(index, size, path, root, hashes[index])
            if path:
                forged = [*path[:-1], "0" * 64]
                assert not MerkleEvidenceLedger.verify_compact_inclusion(
                    hashes[index], index, size, forged, root
                )
                assert not _rfc9162_inclusion(index, size, forged, root, hashes[index])
        own = ledger.compact_inclusion_proof(size - 1) if size == size_max else None
        if own is not None:
            assert _rfc9162_inclusion(size - 1, size, own, root, hashes[size - 1])
    for first in range(1, size_max + 1):
        for second in range(first, size_max + 1):
            proof = ledger.consistency_proof(first, second)
            h1, h2 = _rfc6962_mth(hashes[:first]), _rfc6962_mth(hashes[:second])
            assert _rfc9162_consistency(first, second, h1, h2, proof), (first, second)
            assert MerkleEvidenceLedger.verify_consistency_proof(first, second, h1, h2, proof)
            if proof:
                forged = [*proof[:-1], "0" * 64]
                assert not _rfc9162_consistency(first, second, h1, h2, forged)
                assert not MerkleEvidenceLedger.verify_consistency_proof(first, second, h1, h2, forged)
