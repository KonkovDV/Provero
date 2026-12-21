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
from provero.camel_guard import AutonomyLevel, TaintedValue
from provero.gge_parser import decode_xml_bytes, parse_act_date
from provero.kernel import ProveroKernel
from provero.messages_ru import detail_ru
from provero.model_matches import ModelMatches, load_model_matches
from provero.onec_bridge import to_1c_protocol
from provero.strict_json import MAX_JSON_BYTES, loads_strict
from provero.tabular_io import load_tabular_ks6a, read_ks2_text
from provero.wdl import VerificationLevel, WDLContract

# The modules of the other commands (the authority check, the anonymizer, the notary, the HTML and
# Markdown reports) are imported where their command runs: an audit called from 1C does not load them.


def _emit_error(message: str, code: str = "CLI_INPUT_ERROR") -> int:
    """Answer an input error with a message a person can act on; the English original stays for logs."""
    answer = {"error": detail_ru(message), "error_en": message, "code": code}
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 1


def _load_matches(path: Path, gge_xml: str, ks2_list: list[str], key: bytes | None) -> ModelMatches:
    """The model matches file, refused before reading when it is larger than any JSON the core takes."""
    if path.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("Model matches file: larger than the 8 MiB the program reads")
    return load_model_matches(path.read_text(encoding="utf-8"), gge_xml, ks2_list, signing_key=key)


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


# RFC 2104, section 3: an HMAC key shorter than the hash output (32 bytes for SHA-256) weakens it, and
# a word such as «demo-key» is found by trying a dictionary against one signed protocol. The rule is
# for keys that sign: an older, shorter key still verifies the protocols it signed.
MIN_SIGNING_KEY_BYTES = 32


def _strong(secret: str) -> bytes:
    key = secret.encode("utf-8")
    if len(key) < MIN_SIGNING_KEY_BYTES:
        raise ValueError(
            f"Signing key is {len(key)} bytes, at least {MIN_SIGNING_KEY_BYTES} are needed; make one with: "
            'python -c "import secrets; print(secrets.token_hex(32))"'
        )
    return key


def _resolve_signing_key(key_file: Path | None, *, signing: bool = True) -> bytes | None:
    """The customer's key from --signing-key-file or PROVERO_SIGNING_KEY; one that signs must be strong."""
    secret: str | None = None
    if key_file is not None:
        secret = key_file.read_text(encoding="utf-8").strip()
        if not secret:
            raise ValueError(f"Signing key file {key_file} is empty")
    elif (env_secret := os.environ.get("PROVERO_SIGNING_KEY")) is not None:
        secret = env_secret.strip()
        if not secret:
            raise ValueError("PROVERO_SIGNING_KEY environment variable is set but empty")
    if secret is None:
        return None
    return _strong(secret) if signing else secret.encode("utf-8")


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
        add_help=False,
        description="Проверо.Строй: проверка актов КС-2 по утверждённой смете до оплаты в 1С",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}", help="Показать версию и выйти"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Subcommand 1: Provero.Stroy construction audit
    p_audit = sub.add_parser(
        "audit",
        help="Проверить акты КС-2 (.xml, .xlsx, .csv) по смете Минстроя или «Гранд-Сметы»",
        allow_abbrev=False,
        add_help=False,
    )
    p_audit.add_argument(
        "--gge", required=True, type=Path, help="Смета: XML по схемам Минстроя или выгрузка «Гранд-Сметы»"
    )
    p_audit.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="Один или несколько актов КС-2: .xml, .xlsx, .csv, .tsv",
    )
    p_audit.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Журнал КС-6а с уже оплаченными объёмами: .json, .xlsx, .csv",
    )
    p_audit.add_argument(
        "--known-acts",
        nargs="*",
        default=None,
        help="Номера уже принятых актов этого договора, без проверяемых: на них может ссылаться сторно, "
        "а акт из этого списка, поданный снова, программа остановит",
    )
    p_audit.add_argument(
        "--vat-rate",
        default=None,
        help="Ставка НДС подрядчика, если смета её не указывает (в XML Минстроя её нет): 22, 20, 10, 7, 5 или 0",
    )
    p_audit.add_argument(
        "--accepted-on",
        default=None,
        help="День, когда заказчик примет акты (из 1С), 2026-01-20 или 20.01.2026: ставка НДС берётся "
        "по дню приёмки работ. Без ключа — по дате акта",
    )
    p_audit.add_argument(
        "--no-prior-acts",
        action="store_true",
        help="Прошлых актов по объекту нет, журнал КС-6а не нужен. Без журнала и без этого ключа "
        "программа не скажет «можно платить»: повторное предъявление оплаченных работ не проверить",
    )
    p_audit.add_argument(
        "--model-matches",
        type=Path,
        default=None,
        help="Файл сопоставлений модуля provero_ai (версия 0.2): позиции сметы для строк, чей шифр не "
        "нашёлся в смете. Программа берёт только позиции, которые подтвердил человек; "
        "неподтверждённое предложение не меняет ни вердикт, ни суммы",
    )
    p_audit.add_argument(
        "--approval-limit",
        default=None,
        help="Сумма к оплате в рублях, выше которой протокол требует подписи контролёра (по умолчанию 5000000)",
    )
    p_audit.add_argument(
        "--supplement",
        type=Path,
        default=None,
        help="Текст от подрядчика (например, допсоглашение) для проверки на скрытые команды",
    )
    p_audit.add_argument(
        "--iban",
        type=str,
        default=None,
        help="Расчётный счёт получателя: программа проверит, откуда он взят",
    )
    p_audit.add_argument(
        "--iban-source",
        type=str,
        default="erp_master",
        help="Откуда взят счёт: erp_master (справочник 1С) или contractor_pdf (документ подрядчика)",
    )
    p_audit.add_argument(
        "--iban-untrusted",
        action="store_true",
        help="Считать счёт взятым из недоверенного источника",
    )
    p_audit.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Файл журнала проверок (JSONL); без него журнал живёт только до конца прогона",
    )
    p_audit.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Файл ключа подписи протокола (или переменная окружения PROVERO_SIGNING_KEY)",
    )
    p_audit.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Куда записать результат: JSON проверки или протокол для 1С",
    )
    p_audit.add_argument(
        "--format",
        choices=("provero-json", "1c-json"),
        default="provero-json",
        help="Формат результата: provero-json или протокол для 1С (1c-json)",
    )
    p_audit.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Куда записать отчёт для финансового директора (Markdown)",
    )
    p_audit.add_argument(
        "--report-html",
        type=Path,
        default=None,
        help="Куда записать тот же отчёт страницей HTML для печати",
    )

    # Subcommand 2: Provero.Mandat authority check
    p_mandat = sub.add_parser(
        "mandat",
        help="Проверить полномочия подписанта по пакету JSON (задел, в версию 0.1 не входит)",
        allow_abbrev=False,
        add_help=False,
    )
    p_mandat.add_argument(
        "--package",
        required=True,
        type=Path,
        help="Файл пакета полномочий (JSON)",
    )
    p_mandat.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Файл журнала проверок (JSONL); без него журнал живёт только до конца прогона",
    )
    p_mandat.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Куда записать решение (JSON)",
    )

    # Subcommand 3: Offline customer-side archive anonymizer (from KonkovDV/SynAPS-ProgramPlan)
    p_anon = sub.add_parser(
        "anonymize",
        help="Обезличить смету, акты КС-2 и журнал КС-6а на компьютере заказчика перед аудитом архива",
        allow_abbrev=False,
        add_help=False,
    )
    p_anon.add_argument(
        "--gge", required=True, type=Path, help="Смета: XML по схемам Минстроя или выгрузка «Гранд-Сметы»"
    )
    p_anon.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="Акты КС-2 для обезличивания: .xml, .xlsx, .csv, .tsv",
    )
    p_anon.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Журнал КС-6а для обезличивания: .json, .xlsx, .csv, .tsv",
    )
    p_anon.add_argument(
        "--out-dir",
        required=True,
        type=Path,
        help="Папка для обезличенных файлов",
    )
    p_anon.add_argument(
        "--shift-days",
        type=int,
        default=0,
        help="Сдвинуть даты на столько дней; через 1 января 2026 года даты не переходят (по умолчанию 0)",
    )
    p_anon.add_argument(
        "--price-scale",
        type=str,
        default="1",
        help="Умножить цены и суммы на этот коэффициент, больше нуля (по умолчанию 1)",
    )
    p_anon.add_argument(
        "--salt",
        type=str,
        default="",
        help="Соль для кодов-псевдонимов: хранится только в памяти, на диск не пишется",
    )

    # Subcommand 4: Independent Notary protocol verification (from KonkovDV/Poruchenie)
    p_verify = sub.add_parser(
        "verify-protocol",
        help="Проверить протокол для 1С отдельно от ядра программы",
        allow_abbrev=False,
        add_help=False,
    )
    p_verify.add_argument(
        "--protocol",
        required=True,
        type=Path,
        help="Файл протокола Provero.1C.ПротоколВерификацииКС2.v2 (JSON)",
    )
    p_verify.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Файл ключа подписи (или переменная окружения PROVERO_SIGNING_KEY)",
    )
    p_verify.add_argument(
        "--require-hmac",
        action="store_true",
        help="Считать протокол без подписи или с неверной подписью недействительным",
    )
    p_verify.add_argument(
        "--max-age-seconds",
        type=int,
        default=None,
        help="Наибольший возраст протокола в секундах: защита от повторной отправки",
    )
    p_verify.add_argument(
        "--expected-root",
        type=str,
        default=None,
        help="Корень журнала проверок (hex), сохранённый вне этого компьютера, для сверки",
    )
    p_verify.add_argument(
        "--proof-json",
        type=Path,
        default=None,
        help="Файл JSON с доказательством, что запись есть в журнале (список хешей)",
    )

    for each in (parser, p_audit, p_mandat, p_anon, p_verify):
        each.add_argument("-h", "--help", action="help", help="Показать эту справку и выйти")

    args = parser.parse_args(argv)

    try:
        if args.command == "audit":
            gge_xml = decode_xml_bytes(args.gge.read_bytes(), args.gge.name)
            ks2_list = [read_ks2_text(p) for p in args.ks2]

            prior_ks6a: dict[str, Decimal] | None = None
            if args.no_prior_acts and args.ks6a:
                raise ValueError("--no-prior-acts and --ks6a exclude each other")
            if args.no_prior_acts:
                prior_ks6a = {}  # stated by the customer: no earlier acts, nothing billed before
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
            approval_limit = _parse_optional_decimal(args.approval_limit, "--approval-limit")
            if approval_limit is None:
                approval_limit = Decimal("5000000")
            if not approval_limit.is_finite() or approval_limit <= 0:
                raise ValueError("--approval-limit must be a positive amount of roubles")
            contract = WDLContract(
                contract_id="urn:provero:construction:ks2-audit:v1",
                intent="Deterministic KS-2 verification against Minstroy .gge / Grand-Smeta estimate",
                executor_id="contractor_submission_intake",
                verifier_id="provero_deterministic_verifier_v1",
                min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
                autonomy_level="A3",
                hard_ruin_limit_rub=approval_limit,
            )
            kernel = ProveroKernel(
                autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE,
                hard_ruin_limit_rub=approval_limit,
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
                vat_rate_pct=_parse_optional_decimal(args.vat_rate, "--vat-rate"),
                model_matches=_load_matches(args.model_matches, gge_xml, ks2_list, sign_key)
                if args.model_matches
                else None,
                accepted_on=parse_act_date(args.accepted_on, "--accepted-on") if args.accepted_on else None,
            )

            proto_1c = to_1c_protocol(report, signing_key=sign_key)
            output_obj = proto_1c if args.format == "1c-json" else report
            rendered = json.dumps(output_obj, indent=2, ensure_ascii=False)
            if args.out:
                args.out.write_text(rendered + "\n", encoding="utf-8")
            if args.report_md or args.report_html:
                from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown

                if args.report_md:
                    args.report_md.write_text(
                        render_shadow_audit_markdown(report, proto_1c), encoding="utf-8"
                    )
                if args.report_html:
                    args.report_html.write_text(render_shadow_audit_html(report, proto_1c), encoding="utf-8")
            print(rendered)
            return 0 if report["final_verdict"] == "VERIFIED" else 2

        if args.command == "mandat":
            from provero.mandat_engine import AuthorityPackage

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
            from provero.anonymizer import ConstructionAnonymizer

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
            from provero.notary import verify_1c_protocol_independently

            sign_key = _resolve_signing_key(args.signing_key_file, signing=False)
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
