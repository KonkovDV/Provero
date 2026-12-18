"""Command-line interface for Provero MVK v0.1 (on-premise / Docker ready)."""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

from provero.camel_guard import AutonomyLevel, TaintedValue
from provero.kernel import ProveroKernel
from provero.onec_bridge import to_1c_protocol
from provero.wdl import VerificationLevel, WDLContract


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="provero",
        description="Provero MVK v0.1 — Deterministic construction audit & Merkle evidence CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser(
        "audit",
        help="Verify KS-2 XML acts against an approved Minstroy/GGE (.gge) estimate",
    )
    p_audit.add_argument("--gge", required=True, type=Path, help="Path to .gge XML estimate")
    p_audit.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="One or more KS-2 XML act paths",
    )
    p_audit.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Optional JSON map of prior KS-6a cumulative quantities",
    )
    p_audit.add_argument(
        "--supplement",
        type=Path,
        default=None,
        help="Optional untrusted supplement text file to scan for OWASP ASI01 injections",
    )
    p_audit.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to write JSON Evidence Bundle",
    )
    p_audit.add_argument(
        "--format",
        choices=("provero-json", "1c-json"),
        default="provero-json",
        help="Output schema: native provero-json or 1C:USO/ERP exchange protocol (1c-json)",
    )

    args = parser.parse_args(argv)

    if args.command == "audit":
        gge_xml = args.gge.read_text(encoding="utf-8")
        ks2_list = [p.read_text(encoding="utf-8") for p in args.ks2]
        prior_ks6a = None
        if args.ks6a:
            raw = json.loads(args.ks6a.read_text(encoding="utf-8"))
            prior_ks6a = {k: Decimal(str(v)) for k, v in raw.items()}

        supp_text = args.supplement.read_text(encoding="utf-8") if args.supplement else ""

        contract = WDLContract(
            contract_id="urn:provero:construction:ks2-audit:v1",
            intent="Deterministic KS-2 verification against Minstroy .gge estimate",
            executor_id="contractor_submission_intake",
            verifier_id="provero_deterministic_verifier_v1",
            min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
            autonomy_level="A3",
            hard_ruin_limit_rub=Decimal("5000000"),
        )
        kernel = ProveroKernel(autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE)
        report = kernel.run_construction_audit(
            contract=contract,
            gge_xml=gge_xml,
            ks2_acts_xml=ks2_list,
            prior_ks6a_cumulative=prior_ks6a,
            untrusted_supplement_text=supp_text,
            proposed_payment_iban=TaintedValue.trusted("40702810100000012345", "erp_master")
            if supp_text
            else None,
            payment_amount_rub=Decimal("500000"),
        )

        output_obj = to_1c_protocol(report) if args.format == "1c-json" else report
        rendered = json.dumps(output_obj, indent=2, ensure_ascii=False)
        if args.out:
            args.out.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0 if report["final_verdict"] == "VERIFIED" else 2

    return 1


if __name__ == "__main__":
    sys.exit(main())
