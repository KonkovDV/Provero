"""Command-line interface of Provero: runs on the customer's machine or in a Docker container without network.

Subcommands:
- `audit`: Deterministic KS-2 verification against Minstroy .gge or Grand-Smeta XML
  (supports .xml, .xlsx, and UTF-8/cp1251 .csv inputs).
- `mandat`: Deterministic corporate authority verification (Provero.Mandat) from normalized JSON.

Security hygiene:
- HMAC signing secrets are loaded from `PROVERO_SIGNING_KEY` env var or `--signing-key-file`
  (preventing exposure in process lists / shell history).
- Boolean JSON fields in `mandat` enforce strict `isinstance(v, bool)` (rejects `"false"`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from provero import __version__
from provero.anonymizer import ConstructionAnonymizer
from provero.camel_guard import AutonomyLevel, TaintedValue
from provero.gge_parser import decode_xml_bytes
from provero.kernel import ProveroKernel
from provero.mandat_engine import AuthorityPackage
from provero.messages_ru import detail_ru
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import to_1c_protocol
from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
from provero.strict_json import loads_strict
from provero.tabular_io import load_tabular_ks6a, tabular_ks2_to_xml
from provero.wdl import VerificationLevel, WDLContract


def _emit_error(message: str, code: str = "CLI_INPUT_ERROR") -> int:
    """Answer an input error with a message a person can act on; the English original stays for logs."""
    answer = {"error": detail_ru(message), "error_en": message, "code": code}
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 1


def _parse_optional_decimal(raw: Any, field_name: str) -> Decimal | None:
    if raw is None:
        return None
    try:
        val = Decimal(str(raw))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal for {field_name}: {raw!r}") from exc
    return val


def _require_bool(raw: Any, field_name: str) -> bool:
    if not isinstance(raw, bool):
        raise ValueError(f"Field {field_name!r} must be a strict JSON boolean, got {type(raw).__name__}")
    return raw


def _resolve_signing_key(key_file: Path | None) -> bytes | None:
    if key_file is not None:
        secret = key_file.read_text(encoding="utf-8").strip()
        if not secret:
            raise ValueError(f"Signing key file {key_file} is empty")
        return secret.encode("utf-8")
    env_secret = os.environ.get("PROVERO_SIGNING_KEY")
    if env_secret is not None:
        cleaned = env_secret.strip()
        if not cleaned:
            raise ValueError("PROVERO_SIGNING_KEY environment variable is set but empty")
        return cleaned.encode("utf-8")
    return None


def _utf8_streams() -> None:
    """Send JSON and reports out as UTF-8 (RFC 8259, section 8.1) whatever the console's code page.

    On a Russian Windows a redirected stdout is cp1251: 1C would read the Cyrillic garbled, and a
    reason with "₽" (absent from cp1251) would stop the CLI with UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(
        prog="provero",
        description="Provero — checks KS-2 acts against the approved estimate before they are paid in 1C",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # Subcommand 1: Provero.Stroy construction audit
    p_audit = sub.add_parser(
        "audit",
        help="Verify KS-2 (.xml/.xlsx/.csv) acts against approved .gge or Grand-Smeta estimate",
        allow_abbrev=False,
    )
    p_audit.add_argument("--gge", required=True, type=Path, help="Path to .gge / Grand-Smeta XML")
    p_audit.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="One or more KS-2 act paths (.xml, .xlsx, .csv, .tsv)",
    )
    p_audit.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Optional prior KS-6a cumulative quantities (.json, .xlsx, .csv)",
    )
    p_audit.add_argument(
        "--known-acts",
        nargs="*",
        default=None,
        help="Optional list of previously verified act IDs permitted as STORNO refActId targets",
    )
    p_audit.add_argument(
        "--supplement",
        type=Path,
        default=None,
        help="Optional untrusted supplement text file to scan for OWASP ASI01 injections",
    )
    p_audit.add_argument(
        "--iban",
        type=str,
        default=None,
        help="Optional payment account (IBAN / R/s) to authorize through CaMeL guard",
    )
    p_audit.add_argument(
        "--iban-source",
        type=str,
        default="erp_master",
        help="Provenance source label for --iban (e.g. erp_master or contractor_pdf)",
    )
    p_audit.add_argument(
        "--iban-untrusted",
        action="store_true",
        help="Mark --iban as UNTRUSTED provenance (tests CaMeL taint blocking)",
    )
    p_audit.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Optional append-only JSONL file path for persistent Merkle ledger",
    )
    p_audit.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Optional path to HMAC-SHA256 signing key file (alternative: PROVERO_SIGNING_KEY env)",
    )
    p_audit.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to write JSON Evidence Bundle or 1C protocol",
    )
    p_audit.add_argument(
        "--format",
        choices=("provero-json", "1c-json"),
        default="provero-json",
        help="Output schema: native provero-json or 1C:USO/ERP exchange protocol (1c-json)",
    )
    p_audit.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Optional path to write the report for the finance director in Markdown (Russian)",
    )
    p_audit.add_argument(
        "--report-html",
        type=Path,
        default=None,
        help="Optional path to write the same report as a standalone printable HTML page",
    )

    # Subcommand 2: Provero.Mandat authority check
    p_mandat = sub.add_parser(
        "mandat",
        help="Evaluate corporate authority rules (Provero.Mandat) from a JSON package",
        allow_abbrev=False,
    )
    p_mandat.add_argument(
        "--package",
        required=True,
        type=Path,
        help="Path to JSON authority package file",
    )
    p_mandat.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Optional append-only JSONL file path for persistent Merkle ledger",
    )
    p_mandat.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to write JSON Mandat verdict",
    )

    # Subcommand 3: Offline customer-side archive anonymizer (from KonkovDV/SynAPS-ProgramPlan)
    p_anon = sub.add_parser(
        "anonymize",
        help="Anonymize an estimate, KS-2 acts and KS-6a on the customer's machine before an archive audit",
        allow_abbrev=False,
    )
    p_anon.add_argument("--gge", required=True, type=Path, help="Path to .gge / Grand-Smeta XML")
    p_anon.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="One or more KS-2 files (.xml, .xlsx, .csv, .tsv) to anonymize",
    )
    p_anon.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Optional KS-6a cumulative file (.json, .xlsx, .csv, .tsv) to anonymize",
    )
    p_anon.add_argument(
        "--out-dir",
        required=True,
        type=Path,
        help="Destination directory for anonymized package files",
    )
    p_anon.add_argument(
        "--shift-days",
        type=int,
        default=0,
        help="Optional constant day shift for ISO and DD.MM.YYYY dates (default: 0)",
    )
    p_anon.add_argument(
        "--price-scale",
        type=str,
        default="1",
        help="Optional positive constant Decimal factor to scale unit prices/totals (default: 1)",
    )
    p_anon.add_argument(
        "--salt",
        type=str,
        default="",
        help="Optional in-memory salt for hash-based pseudonym codes (never written to disk)",
    )

    # Subcommand 4: Independent Notary protocol verification (from KonkovDV/Poruchenie)
    p_verify = sub.add_parser(
        "verify-protocol",
        help="Independently verify a 1C JSON protocol using the isolated Notary checker",
        allow_abbrev=False,
    )
    p_verify.add_argument(
        "--protocol",
        required=True,
        type=Path,
        help="Path to Provero.1C.ПротоколВерификацииКС2.v1 JSON file",
    )
    p_verify.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Optional path to HMAC-SHA256 key file (alternative: PROVERO_SIGNING_KEY env)",
    )
    p_verify.add_argument(
        "--require-hmac",
        action="store_true",
        help="Fail closed if HMAC-SHA256 signature is absent or invalid",
    )
    p_verify.add_argument(
        "--max-age-seconds",
        type=int,
        default=None,
        help="Optional maximum protocol age in seconds (anti-replay freshness check)",
    )
    p_verify.add_argument(
        "--expected-root",
        type=str,
        default=None,
        help="Optional anchored RFC 6962 Merkle root hex digest to cross-check",
    )
    p_verify.add_argument(
        "--proof-json",
        type=Path,
        default=None,
        help="Optional JSON file containing compact RFC 9162 inclusion proof list of hex hashes",
    )

    args = parser.parse_args(argv)

    try:
        if args.command == "audit":
            gge_xml = decode_xml_bytes(args.gge.read_bytes(), args.gge.name)
            ks2_list: list[str] = []
            for p in args.ks2:
                if p.suffix.lower() in {".xlsx", ".csv", ".tsv"}:
                    ks2_list.append(tabular_ks2_to_xml(p))
                else:
                    ks2_list.append(decode_xml_bytes(p.read_bytes(), p.name))

            prior_ks6a: dict[str, Decimal] | None = None
            if args.ks6a:
                if args.ks6a.suffix.lower() in {".xlsx", ".csv", ".tsv"}:
                    prior_ks6a = load_tabular_ks6a(args.ks6a)
                else:
                    raw = loads_strict(args.ks6a.read_text(encoding="utf-8"))
                    if not isinstance(raw, dict):
                        raise ValueError("--ks6a JSON must be a flat object mapping code -> quantity")
                    prior_ks6a = {}
                    for k, v in raw.items():
                        dec = _parse_optional_decimal(v, f"ks6a.{k}")
                        if dec is None or not dec.is_finite() or dec < Decimal("0"):
                            raise ValueError(f"Invalid KS-6a quantity for {k!r}: {v!r}")
                        prior_ks6a[str(k)] = dec

            supp_text = args.supplement.read_text(encoding="utf-8") if args.supplement else ""
            proposed_iban: TaintedValue | None = None
            if args.iban is not None:
                if args.iban_untrusted:
                    proposed_iban = TaintedValue.untrusted(args.iban, args.iban_source)
                else:
                    proposed_iban = TaintedValue.trusted(args.iban, args.iban_source)

            sign_key = _resolve_signing_key(args.signing_key_file)
            contract = WDLContract(
                contract_id="urn:provero:construction:ks2-audit:v1",
                intent="Deterministic KS-2 verification against Minstroy .gge / Grand-Smeta estimate",
                executor_id="contractor_submission_intake",
                verifier_id="provero_deterministic_verifier_v1",
                min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
                autonomy_level="A3",
                hard_ruin_limit_rub=Decimal("5000000"),
            )
            kernel = ProveroKernel(
                autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE,
                ledger_storage_path=args.ledger_file,
                ledger_signing_key=sign_key,
            )
            report = kernel.run_construction_audit(
                contract=contract,
                gge_xml=gge_xml,
                ks2_acts_xml=ks2_list,
                prior_ks6a_cumulative=prior_ks6a,
                untrusted_supplement_text=supp_text,
                proposed_payment_iban=proposed_iban,
                payment_amount_rub=None,
                known_prior_act_ids=set(args.known_acts) if args.known_acts else None,
            )

            proto_1c = to_1c_protocol(report, signing_key=sign_key)
            output_obj = proto_1c if args.format == "1c-json" else report
            rendered = json.dumps(output_obj, indent=2, ensure_ascii=False)
            if args.out:
                args.out.write_text(rendered + "\n", encoding="utf-8")
            if args.report_md:
                args.report_md.write_text(render_shadow_audit_markdown(report, proto_1c), encoding="utf-8")
            if args.report_html:
                args.report_html.write_text(render_shadow_audit_html(report, proto_1c), encoding="utf-8")
            print(rendered)
            return 0 if report["final_verdict"] == "VERIFIED" else 2

        if args.command == "mandat":
            raw_pkg = loads_strict(args.package.read_text(encoding="utf-8"))
            if not isinstance(raw_pkg, dict):
                raise ValueError("--package JSON must be an object")
            expiry = (
                date.fromisoformat(raw_pkg["mchd_expiry_date"]) if raw_pkg.get("mchd_expiry_date") else None
            )
            check_dt = (
                date.fromisoformat(raw_pkg["check_date"]) if raw_pkg.get("check_date") else date.today()
            )
            pkg = AuthorityPackage(
                inn=str(raw_pkg["inn"]),
                company_status=str(raw_pkg["company_status"]),
                transaction_amount_rub=_parse_optional_decimal(
                    raw_pkg["transaction_amount_rub"], "transaction_amount_rub"
                )
                or Decimal("0"),
                mchd_valid_signature=_require_bool(raw_pkg["mchd_valid_signature"], "mchd_valid_signature"),
                mchd_expiry_date=expiry,
                mchd_chain_continuous=_require_bool(
                    raw_pkg["mchd_chain_continuous"], "mchd_chain_continuous"
                ),
                mchd_subdelegation_used=_require_bool(
                    raw_pkg["mchd_subdelegation_used"], "mchd_subdelegation_used"
                ),
                charter_allows_subdelegation=_require_bool(
                    raw_pkg["charter_allows_subdelegation"], "charter_allows_subdelegation"
                ),
                charter_major_deal_limit_rub=_parse_optional_decimal(
                    raw_pkg.get("charter_major_deal_limit_rub"), "charter_major_deal_limit_rub"
                ),
                osu_protocol_approved_limit_rub=_parse_optional_decimal(
                    raw_pkg.get("osu_protocol_approved_limit_rub"),
                    "osu_protocol_approved_limit_rub",
                ),
                charter_two_keys_threshold_rub=_parse_optional_decimal(
                    raw_pkg.get("charter_two_keys_threshold_rub"),
                    "charter_two_keys_threshold_rub",
                ),
                second_signature_present=_require_bool(
                    raw_pkg["second_signature_present"], "second_signature_present"
                ),
                charter_extraction_confidence=float(raw_pkg.get("charter_extraction_confidence", 1.0)),
                check_date=check_dt,
            )
            contract = WDLContract(
                contract_id="urn:provero:bank:mandat-check:v1",
                intent="Deterministic corporate authority verification (Provero.Mandat)",
                executor_id="bank_credit_intake",
                verifier_id="provero_mandat_verifier_v1",
                min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
                autonomy_level="A5",
                hard_ruin_limit_rub=Decimal("50000000"),
            )
            kernel = ProveroKernel(
                autonomy_level=AutonomyLevel.A5_RESTRICTED,
                hard_ruin_limit_rub=Decimal("50000000"),
                ledger_storage_path=args.ledger_file,
            )
            report = kernel.run_mandat_check(contract=contract, authority_package=pkg)
            rendered = json.dumps(report, indent=2, ensure_ascii=False)
            if args.out:
                args.out.write_text(rendered + "\n", encoding="utf-8")
            print(rendered)
            return 0 if report["final_verdict"] == "APPROVE" else 2

        if args.command == "anonymize":
            scale = _parse_optional_decimal(args.price_scale, "price-scale")
            if scale is None:
                raise ValueError("--price-scale must be a positive Decimal")
            anon = ConstructionAnonymizer(
                shift_days=args.shift_days,
                price_scale=scale,
                salt=args.salt,
            )
            stats = anon.anonymize_package(
                gge_path=args.gge,
                ks2_paths=list(args.ks2),
                out_dir=args.out_dir,
                ks6a_path=args.ks6a,
            )
            summary = {
                "status": "ANONYMIZED",
                "out_dir": str(args.out_dir),
                "files_processed": stats.files_processed,
                "pseudonyms_issued": stats.pseudonyms_issued,
                "dates_shifted": stats.dates_shifted,
                "prices_scaled": stats.prices_scaled,
                "pii_patterns_scrubbed": stats.pii_patterns_scrubbed,
                "mapping_persisted": False,
            }
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0

        if args.command == "verify-protocol":
            sign_key = _resolve_signing_key(args.signing_key_file)
            proof_hashes: list[str] | None = None
            if args.proof_json is not None:
                raw_proof = loads_strict(args.proof_json.read_text(encoding="utf-8"))
                if not isinstance(raw_proof, list) or not all(isinstance(h, str) for h in raw_proof):
                    raise ValueError("--proof-json must contain a JSON array of hex hash strings")
                proof_hashes = raw_proof
            res = verify_1c_protocol_independently(
                args.protocol.read_bytes(),
                signing_key=sign_key,
                require_hmac=args.require_hmac,
                max_age_seconds=args.max_age_seconds,
                expected_merkle_root=args.expected_root,
                compact_inclusion_proof=proof_hashes,
            )
            print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
            return 0 if res.ok else 2

    except (OSError, json.JSONDecodeError, ValueError, KeyError) as exc:
        # Parsers turn damaged input into ValueError; the customer gets a message, never a traceback.
        return _emit_error(str(exc))

    return 1


if __name__ == "__main__":
    sys.exit(main())
