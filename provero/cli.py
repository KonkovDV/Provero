"""Command-line interface of Provero: runs on the customer's machine or in a Docker container without network.

Subcommands:
- `audit`: Deterministic KS-2 verification against the approved estimate; both may be XML or a table
  (.xlsx, or .csv in UTF-8 or cp1251).
- `mandat`: Deterministic corporate authority verification (Provero.Mandat) from normalized JSON.
- `anonymize`: an offline copy of a package without names, on the customer's side.
- `verify-protocol`: the notary, which checks a protocol for 1C apart from the core.
- `lot`, `draw`, `verify-lot`: which volumes to measure on site, chosen by a draw nobody controls
  (provero/lot.py, docs/LOT.md).

`arguments` holds the options of every command and `run_audit` is the check itself: the demo page of
the site calls both, so what a visitor sees is what this command line answers.

Security hygiene:
- HMAC signing secrets are loaded from `PROVERO_SIGNING_KEY` env var or `--signing-key-file`
  (preventing exposure in process lists / shell history).
- Boolean JSON fields in `mandat` enforce strict `isinstance(v, bool)` (rejects `"false"`).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from provero import __version__
from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.camel_guard import AutonomyLevel, TaintedValue
from provero.gge_parser import parse_act_date
from provero.journal import Journal
from provero.kernel import ProveroKernel
from provero.messages_ru import NOTARY_RU, detail_ru
from provero.model_matches import ModelMatches, load_model_matches
from provero.onec_bridge import to_1c_protocol
from provero.order import under_check
from provero.strict_json import MAX_JSON_BYTES, loads_strict
from provero.strict_xml import decode_xml_bytes, text_sha256
from provero.tabular_io import Document, read_estimate_text, read_ks2_text, read_ks6a_file
from provero.wdl import VerificationLevel, WDLContract

if TYPE_CHECKING:
    from provero.notary import NotaryCheckResult

# The modules of the other commands (the authority check, the anonymizer, the notary, the HTML and
# Markdown reports) are imported where their command runs: an audit called from 1C does not load them.

# What a parser or the core raises on damaged input: the customer gets a message, never a traceback.
INPUT_ERRORS = (OSError, ValueError, KeyError)


def input_error(problem: Exception, code: str = "CLI_INPUT_ERROR") -> dict[str, str]:
    """The answer to an input error: a message a person can act on; the English original stays for logs."""
    message = f"Missing field {problem}" if isinstance(problem, KeyError) else str(problem)
    return {"error": detail_ru(message), "error_en": message, "code": code}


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


def _parse_confidence(raw: Any, field_name: str = "charter_extraction_confidence") -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValueError(f"Invalid decimal for {field_name}: {raw!r}")
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid decimal for {field_name}: {raw!r}") from exc


# RFC 2104, section 3: an HMAC key shorter than the hash output (32 bytes for SHA-256) weakens it, and
# a word such as «demo-key» is found by trying a dictionary against one signed protocol. The rule is
# for keys that sign: an older, shorter key still verifies the protocols it signed.
MIN_SIGNING_KEY_BYTES = 32
_MAKE_A_KEY = 'python -c "import secrets; print(secrets.token_hex(32))"'


def _strong(secret: str) -> bytes:
    key = secret.encode("utf-8")
    if len(key) < MIN_SIGNING_KEY_BYTES:
        raise ValueError(
            f"Signing key is {len(key)} bytes, at least {MIN_SIGNING_KEY_BYTES} are needed; "
            f"make one with: {_MAKE_A_KEY}"
        )
    return key


def _text_of_key(key_file: Path) -> str:
    """The key of a file as 1C stores it, as text. `>` in Windows PowerShell writes UTF-16 and Notepad a
    byte order mark: neither is a part of the key."""
    raw = key_file.read_bytes()
    try:
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Signing key file {key_file} is not a text; make one with: {_MAKE_A_KEY}") from exc
    return text.strip()


def _resolve_signing_key(key_file: Path | None, *, signing: bool = True) -> bytes | None:
    """The customer's key from --signing-key-file or PROVERO_SIGNING_KEY; one that signs must be strong."""
    secret: str | None = None
    if key_file is not None:
        secret = _text_of_key(key_file)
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


def _emit(answer: object, path: Path | None = None) -> None:
    """Print an answer as JSON and, when a path is given, leave the same text in the file."""
    rendered = json.dumps(answer, indent=2, ensure_ascii=False)
    if path:
        _write(path, rendered + "\n")
    print(rendered)


def _write(path: Path, text: str) -> None:
    """A file of the answer. Its folder may be a new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# The options that name a file to write. Any other path of a command is read.
_WRITTEN = frozenset({"out", "report_md", "report_html", "ledger_file"})


def _keep_what_is_read(args: argparse.Namespace) -> None:
    """Refuse to write an answer over the estimate, an act, the key, the ledger or another answer, be it
    through a link: what stood in the file would be lost."""
    read: list[tuple[str, Path]] = []
    written: list[tuple[str, Path]] = []
    for option, value in vars(args).items():
        for path in value if isinstance(value, list) else [value]:
            if isinstance(path, Path):
                (written if option in _WRITTEN else read).append((f"--{option.replace('_', '-')}", path))
    for n, (option, path) in enumerate(written):
        for other, taken in (*read, *written[:n]):
            if _same_file(path, taken):
                raise ValueError(f"{option} names the file of {other}: {path}")


def _same_file(one: Path, other: Path) -> bool:
    with contextlib.suppress(OSError):  # one of them is not there yet
        return one.samefile(other)
    return os.path.normcase(one.resolve()) == os.path.normcase(other.resolve())


# --- the options --------------------------------------------------------------------------------------------


def _package_options(command: argparse.ArgumentParser) -> None:
    """The estimate, the acts, the journal, and what 1C knows about them: what a check starts from."""
    command.add_argument(
        "--gge",
        required=True,
        type=Path,
        help="Смета: XML по схеме Минстроя (.gge), таблица .xlsx, .csv, .tsv или простой XML с ценами позиций",
    )
    command.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="Один или несколько актов КС-2: .xml, .xlsx, .csv, .tsv",
    )
    command.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Журнал КС-6а с уже принятыми объёмами, без проверяемых актов: .json, .xlsx, .csv",
    )
    _journal_day(command)
    command.add_argument(
        "--known-acts",
        nargs="*",
        default=None,
        help="Номера уже принятых актов этого договора, без проверяемых: на них может ссылаться сторно, "
        "а акт из этого списка, поданный снова, программа остановит",
    )
    command.add_argument(
        "--vat-rate",
        default=None,
        help="Ставка НДС подрядчика, если смета её не указывает (в XML Минстроя её нет): 22, 20, 10, 7, 5 или 0",
    )
    command.add_argument(
        "--accepted-on",
        default=None,
        help="День, когда заказчик примет акты (из 1С), 2026-01-20 или 20.01.2026: ставка НДС берётся "
        "по дню приёмки работ. Без ключа — по дате акта",
    )
    command.add_argument(
        "--no-prior-acts",
        action="store_true",
        help="Прошлых актов по объекту нет, журнал КС-6а не нужен. Без журнала и без этого ключа "
        "программа не скажет «можно платить»: повторное предъявление оплаченных работ не проверить",
    )
    command.add_argument(
        "--model-matches",
        type=Path,
        default=None,
        help="Файл сопоставлений модуля provero_ai (версия 0.2): позиции сметы для строк, чей шифр не "
        "нашёлся в смете. Программа берёт только позиции, которые подтвердил человек; "
        "неподтверждённое предложение не меняет ни вердикт, ни суммы",
    )
    command.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Файл ключа подписи (или переменная окружения PROVERO_SIGNING_KEY)",
    )


def _journal_day(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--ks6a-before",
        default=None,
        help="Месяц 2026-01 или день 2026-01-15, с которого начались проверяемые работы. Нужен, когда "
        "журнал ведут по месяцам и эти работы в нём уже записаны: прошлым считается то, что сделано раньше",
    )


def _audit_options(audit: argparse.ArgumentParser) -> None:
    _package_options(audit)
    audit.add_argument(
        "--approval-limit",
        default=None,
        help="Сумма к оплате в рублях, выше которой протокол требует подписи контролёра (по умолчанию 5000000)",
    )
    audit.add_argument(
        "--supplement",
        type=Path,
        default=None,
        help="Текст от подрядчика (например, допсоглашение) для проверки на скрытые команды",
    )
    audit.add_argument(
        "--iban",
        type=str,
        default=None,
        help="Расчётный счёт получателя: программа проверит, откуда он взят",
    )
    audit.add_argument(
        "--iban-source",
        type=str,
        default="erp_master",
        help="Откуда взят счёт: erp_master (справочник 1С) или contractor_pdf (документ подрядчика)",
    )
    audit.add_argument(
        "--iban-untrusted",
        action="store_true",
        help="Считать счёт взятым из недоверенного источника",
    )
    audit.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Файл журнала проверок (JSONL); без него журнал живёт только до конца прогона",
    )
    audit.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Куда записать результат: JSON проверки или протокол для 1С",
    )
    audit.add_argument(
        "--format",
        choices=("provero-json", "1c-json"),
        default="provero-json",
        help="Формат результата: provero-json или протокол для 1С (1c-json)",
    )
    audit.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Куда записать отчёт для финансового директора (Markdown)",
    )
    audit.add_argument(
        "--report-html",
        type=Path,
        default=None,
        help="Куда записать тот же отчёт страницей HTML для печати",
    )


def _mandat_options(mandat: argparse.ArgumentParser) -> None:
    mandat.add_argument(
        "--package",
        required=True,
        type=Path,
        help="Файл пакета полномочий (JSON)",
    )
    mandat.add_argument(
        "--ledger-file",
        type=Path,
        default=None,
        help="Файл журнала проверок (JSONL); без него журнал живёт только до конца прогона",
    )
    mandat.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Куда записать решение (JSON)",
    )


def _anonymize_options(anonymize: argparse.ArgumentParser) -> None:
    anonymize.add_argument(
        "--gge",
        required=True,
        type=Path,
        help="Смета: XML по схеме Минстроя (.gge), таблица .xlsx, .csv, .tsv или простой XML с ценами позиций",
    )
    anonymize.add_argument(
        "--ks2",
        required=True,
        nargs="+",
        type=Path,
        help="Акты КС-2 для обезличивания: .xml, .xlsx, .csv, .tsv",
    )
    anonymize.add_argument(
        "--ks6a",
        type=Path,
        default=None,
        help="Журнал КС-6а для обезличивания: .json, .xlsx, .csv, .tsv",
    )
    _journal_day(anonymize)
    anonymize.add_argument(
        "--known-acts",
        nargs="*",
        default=[],
        help="Номера ранее принятых актов: программа назовёт их коды для проверки копии",
    )
    anonymize.add_argument(
        "--out-dir",
        required=True,
        type=Path,
        help="Новая или пустая папка для обезличенных файлов",
    )
    anonymize.add_argument(
        "--shift-days",
        type=int,
        default=0,
        help="Сдвинуть даты на столько дней от 1 января 2026 года: более ранние назад, более поздние "
        "вперёд. Порядок актов и ставка НДС не меняются (по умолчанию 0)",
    )
    anonymize.add_argument(
        "--price-scale",
        type=str,
        default="1",
        help="Умножить цены и суммы на этот коэффициент, больше нуля (по умолчанию 1)",
    )
    anonymize.add_argument(
        "--price-spread",
        type=str,
        default="0",
        help="Разброс коэффициента в процентах: при 10 у каждой расценки свой множитель, в пределах 10 %% "
        "от общего, и по одной известной цене остальные не вычислить (по умолчанию 0)",
    )
    anonymize.add_argument(
        "--salt",
        type=str,
        default="",
        help="Соль для кодов-псевдонимов: хранится только в памяти, на диск не пишется",
    )


def _verify_options(verify: argparse.ArgumentParser) -> None:
    verify.add_argument(
        "--protocol",
        required=True,
        type=Path,
        help="Файл протокола Provero.1C.ПротоколВерификацииКС2.v2 (JSON)",
    )
    verify.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Файл ключа, которым подписан протокол (или переменная окружения PROVERO_SIGNING_KEY)",
    )
    verify.add_argument(
        "--without-key",
        action="store_true",
        help="Проверить только целость файла и его суммы, когда ключа под рукой нет. Кто составил протокол, "
        "так не узнать",
    )
    verify.add_argument(
        "--require-hmac",
        action="store_true",
        help="Прежний ключ командной строки: подпись теперь проверяется всегда",
    )
    verify.add_argument(
        "--max-age-seconds",
        type=int,
        default=None,
        help="Наибольший возраст протокола в секундах: защита от повторной отправки",
    )
    verify.add_argument(
        "--expected-root",
        type=str,
        default=None,
        help="Корень журнала проверок (hex), сохранённый вне этого компьютера, для сверки",
    )
    verify.add_argument(
        "--proof-json",
        type=Path,
        default=None,
        help="Файл JSON с доказательством, что запись есть в журнале (список хешей)",
    )


def _lot_options(lot: argparse.ArgumentParser) -> None:
    _package_options(lot)
    lot.add_argument(
        "--loss-limit",
        default=None,
        help="Предел потерь в рублях без НДС: столько в среднем может пройти незамеченным за весь договор. "
        "Если штраф за завышенный объём не меньше, завышать подрядчику невыгодно",
    )
    lot.add_argument(
        "--measurements",
        type=int,
        default=None,
        help="Сколько обмеров в среднем вы готовы сделать: программа сама найдёт наименьший предел потерь",
    )
    lot.add_argument(
        "--registered",
        default=None,
        help="День, когда список передают второй стороне, 2026-12-22 или 22.12.2026 (по умолчанию сегодня)",
    )
    lot.add_argument(
        "--after",
        type=Path,
        default=None,
        help="Файл прошлого жребия по этому договору: объёмы, которые в нём были, второй раз не разыгрывают",
    )
    lot.add_argument(
        "--prior-accepted",
        action="store_true",
        help="Прошлые объёмы журнала приняты без жребия: разыгрываются только новые",
    )
    _lot_files(lot, "список")


def _draw_options(draw: argparse.ArgumentParser) -> None:
    draw.add_argument("--lot", required=True, type=Path, help="Файл списка, который составила команда lot")
    draw.add_argument(
        "--rates",
        required=True,
        type=Path,
        help="Файл курсов Банка России на день: https://www.cbr.ru/scripts/XML_daily.asp?date_req=24/12/2026",
    )
    _lot_files(draw, "жребий")


def _lot_files(command: argparse.ArgumentParser, what: str) -> None:
    command.add_argument("--out", type=Path, default=None, help=f"Куда записать {what} (JSON)")
    command.add_argument(
        "--report-html", type=Path, default=None, help=f"Куда записать {what} страницей HTML для печати"
    )


def _verify_lot_options(verify: argparse.ArgumentParser) -> None:
    verify.add_argument("--lot", required=True, type=Path, help="Файл списка или жребия (JSON)")
    verify.add_argument(
        "--rates",
        type=Path,
        default=None,
        help="Файл курсов, скачанный с сайта Банка России: программа сверит курсы жребия с ним",
    )


# --- the commands -------------------------------------------------------------------------------------------


class _Package(NamedTuple):
    """What the options name: the texts of the estimate and of the acts, the journal (None when nobody
    spoke of it), and the files all of it was read from, for `run_construction_audit`."""

    estimate: str
    acts: list[str]
    journal: Journal | None
    files: list[dict[str, str]]


def _package(args: argparse.Namespace) -> _Package:
    before = _before(args)
    if args.no_prior_acts and args.ks6a:
        raise ValueError("--no-prior-acts and --ks6a exclude each other")
    document = Document.at(args.gge)
    estimate = read_estimate_text(document)
    files, acts = [_file("estimate", document, estimate)], []
    for path in args.ks2:
        document = Document.at(path)
        acts.append(read_ks2_text(document))
        files.append(_file("act", document, acts[-1]))
    if args.no_prior_acts:  # stated by the customer: no earlier acts, nothing billed before
        return _Package(estimate, acts, {}, files)
    if args.ks6a is None:
        return _Package(estimate, acts, None, files)
    document = Document.at(args.ks6a)
    billing = under_check(_readable(acts), args.known_acts or ())
    journal = read_ks6a_file(document, before=before, acts=billing)
    return _Package(estimate, acts, journal, [*files, _file("journal", document)])


def _file(kind: str, document: Document, text: str = "") -> dict[str, str]:
    """A file as the report names it: its own checksum, and that of the text the core read out of it."""
    read = text_sha256(text) if text else ""
    return {"kind": kind, "name": document.name, "sha256": document.sha256, "text_sha256": read}


def _readable(ks2_list: list[str]) -> list[ParsedKS2Act]:
    """The acts that can be read: what is wrong with the others the check says itself."""
    acts = []
    for text in ks2_list:
        with contextlib.suppress(ValueError):
            acts.append(parse_ks2_act_full(text))
    return acts


_A_MONTH = re.compile(r"(\d{4})-(\d\d)|(\d\d)\.(\d{4})")


def _before(args: argparse.Namespace) -> date | None:
    """The day of --ks6a-before; a month stands for its first day."""
    if args.ks6a_before is None:
        return None
    if args.ks6a is None:
        raise ValueError("--ks6a-before needs the journal: --ks6a")
    raw = str(args.ks6a_before).strip()
    month = _A_MONTH.fullmatch(raw)
    with contextlib.suppress(ValueError):
        day = f"{month[1] or month[4]}-{month[2] or month[3]}-01" if month else raw
        return parse_act_date(day, "--ks6a-before")
    raise ValueError(f"--ks6a-before takes a month or a day, not {raw!r}")


def run_audit(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    """The check the options describe: the report of the kernel and the protocol for 1C made from it."""
    package = _package(args)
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
        intent="Deterministic KS-2 verification against the approved estimate",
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
        gge_xml=package.estimate,
        ks2_acts_xml=package.acts,
        prior_ks6a_cumulative=package.journal,
        untrusted_supplement_text=supp_text,
        proposed_payment_iban=proposed_iban,
        payment_amount_rub=None,
        known_prior_act_ids=set(args.known_acts) if args.known_acts else None,
        vat_rate_pct=_parse_optional_decimal(args.vat_rate, "--vat-rate"),
        model_matches=_load_matches(args.model_matches, package.estimate, package.acts, sign_key)
        if args.model_matches
        else None,
        accepted_on=parse_act_date(args.accepted_on, "--accepted-on") if args.accepted_on else None,
        ks6a_before=_before(args),
        files=package.files,
    )
    return report, to_1c_protocol(report, signing_key=sign_key)


def _audit(args: argparse.Namespace) -> int:
    report, protocol = run_audit(args)
    if args.report_md or args.report_html:
        from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown

        if args.report_md:
            _write(args.report_md, render_shadow_audit_markdown(report, protocol))
        if args.report_html:
            _write(args.report_html, render_shadow_audit_html(report, protocol))
    _emit(protocol if args.format == "1c-json" else report, args.out)
    return 0 if report["final_verdict"] == "VERIFIED" else 2


def _mandat(args: argparse.Namespace) -> int:
    from provero.mandat_engine import AuthorityPackage

    raw_pkg = loads_strict(args.package.read_text(encoding="utf-8"))
    if not isinstance(raw_pkg, dict):
        raise ValueError("--package JSON must be an object")

    def day(name: str) -> date | None:
        return parse_act_date(str(raw_pkg[name]), name) if raw_pkg.get(name) else None

    expiry, check_dt = day("mchd_expiry_date"), day("check_date") or date.today()
    pkg = AuthorityPackage(
        inn=str(raw_pkg["inn"]),
        company_status=str(raw_pkg["company_status"]),
        transaction_amount_rub=_parse_optional_decimal(
            raw_pkg["transaction_amount_rub"], "transaction_amount_rub"
        )
        or Decimal("0"),
        mchd_valid_signature=_require_bool(raw_pkg["mchd_valid_signature"], "mchd_valid_signature"),
        mchd_expiry_date=expiry,
        mchd_chain_continuous=_require_bool(raw_pkg["mchd_chain_continuous"], "mchd_chain_continuous"),
        mchd_subdelegation_used=_require_bool(raw_pkg["mchd_subdelegation_used"], "mchd_subdelegation_used"),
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
        charter_extraction_confidence=_parse_confidence(raw_pkg.get("charter_extraction_confidence", 1.0)),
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
    _emit(report, args.out)
    return 0 if report["final_verdict"] == "APPROVE" else 2


def _anonymize(args: argparse.Namespace) -> int:
    from provero.anonymizer import ConstructionAnonymizer

    scale = _parse_optional_decimal(args.price_scale, "price-scale")
    spread = _parse_optional_decimal(args.price_spread, "price-spread")
    if scale is None:
        raise ValueError("--price-scale must be a positive Decimal")
    anon = ConstructionAnonymizer(
        shift_days=args.shift_days,
        price_scale=scale,
        price_spread=spread or Decimal(0),
        salt=args.salt,
    )
    stats = anon.anonymize_package(
        gge_path=args.gge,
        ks2_paths=list(args.ks2),
        out_dir=args.out_dir,
        ks6a_path=args.ks6a,
        known_acts=args.known_acts,
        ks6a_before=_before(args),
    )
    _emit(
        {
            "status": "ANONYMIZED",
            "out_dir": str(args.out_dir),
            "files_processed": stats.files_processed,
            "files": dict(stats.names),
            "acts": dict(stats.acts),
            "known_acts": list(stats.known_acts),
            "pseudonyms_issued": stats.pseudonyms_issued,
            "dates_shifted": stats.dates_shifted,
            "prices_scaled": stats.prices_scaled,
            "pii_patterns_scrubbed": stats.pii_patterns_scrubbed,
            "mapping_persisted": False,
        }
    )
    return 0


def _verify_protocol(args: argparse.Namespace) -> int:
    from provero.notary import verify_1c_protocol_independently

    if args.without_key and (args.signing_key_file or args.require_hmac):
        raise ValueError("--without-key leaves the signature out: give it without --signing-key-file")
    sign_key = None if args.without_key else _resolve_signing_key(args.signing_key_file, signing=False)
    proof_hashes: list[str] | None = None
    if args.proof_json is not None:
        raw_proof = loads_strict(args.proof_json.read_text(encoding="utf-8"))
        if not isinstance(raw_proof, list) or not all(isinstance(h, str) for h in raw_proof):
            raise ValueError("--proof-json must contain a JSON array of hex hash strings")
        proof_hashes = raw_proof
    raw = args.protocol.read_bytes()
    answer = verify_1c_protocol_independently(
        raw,
        signing_key=sign_key,
        seal_only=args.without_key,
        max_age_seconds=args.max_age_seconds,
        expected_merkle_root=args.expected_root,
        compact_inclusion_proof=proof_hashes,
    )
    says = ""
    if answer.verdict_code == "NOTARY_VERIFIED":  # genuine is not «pay»: name what the protocol says
        says = ". Оплату он останавливает" if loads_strict(raw)["ЗапретОплаты"] else ". Оплату он разрешает"
    return _emit_notary(answer, says)


def _emit_notary(answer: NotaryCheckResult, says: str = "") -> int:
    """The notary's answer: what it comes to and what is wrong, in Russian; the English stays for logs."""
    _emit(
        {
            "ok": answer.ok,
            "verdict_code": answer.verdict_code,
            "verdict": NOTARY_RU[answer.verdict_code] + says,
            "checks_passed": answer.checks_passed,
            "violations": [detail_ru(violation) for violation in answer.violations],
            "violations_en": list(answer.violations),
            "document_sha256": answer.document_sha256,
            "certificate_sha256": answer.certificate_sha256,
        }
    )
    return 0 if answer.ok else 2


def _lot(args: argparse.Namespace) -> int:
    from provero.lot import make_list, read_lot

    package = _package(args)
    matches = None
    if args.model_matches:
        key = _resolve_signing_key(args.signing_key_file)
        matches = _load_matches(args.model_matches, package.estimate, package.acts, key).confirmed
    lot = make_list(
        package.estimate,
        package.acts,
        package.journal,
        registered=parse_act_date(args.registered, "--registered") if args.registered else date.today(),
        limit_rub=_parse_optional_decimal(args.loss_limit, "--loss-limit"),
        measurements=args.measurements,
        after=read_lot(args.after.read_bytes()) if args.after else None,
        prior_accepted=args.prior_accepted,
        known_prior_act_ids=set(args.known_acts) if args.known_acts else None,
        vat_rate_pct=_parse_optional_decimal(args.vat_rate, "--vat-rate"),
        accepted_on=parse_act_date(args.accepted_on, "--accepted-on") if args.accepted_on else None,
        confirmed_matches=matches,
    )
    return _emit_lot(lot, args)


def _draw(args: argparse.Namespace) -> int:
    from provero.lot import draw, read_lot, read_rates

    rates = read_rates(decode_xml_bytes(args.rates.read_bytes()))
    return _emit_lot(draw(read_lot(args.lot.read_bytes()), rates), args)


def _emit_lot(lot: dict[str, Any], args: argparse.Namespace) -> int:
    from provero.lot_page import render_lot_html

    if args.report_html:
        _write(args.report_html, render_lot_html(lot))
    _emit(lot, args.out)
    return 0


def _verify_lot(args: argparse.Namespace) -> int:
    from provero.notary import verify_lot_independently

    rates = None
    if args.rates:
        from provero.lot import read_rates

        official = read_rates(decode_xml_bytes(args.rates.read_bytes()))
        rates = official.day.isoformat(), official.rub
    return _emit_notary(verify_lot_independently(args.lot.read_bytes(), official_rates=rates))


def arguments() -> argparse.ArgumentParser:
    """The command line: every command, its options and the function that runs it."""
    parser = argparse.ArgumentParser(
        prog="provero",
        add_help=False,
        description="Проверо.Строй: проверка актов КС-2 по утверждённой смете до оплаты в 1С",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}", help="Показать версию и выйти"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    parsers = [parser]
    for name, about, options, run in (
        (
            "audit",
            "Проверить акты КС-2 (.xlsx, .csv, .xml) по утверждённой смете и журналу КС-6а",
            _audit_options,
            _audit,
        ),
        (
            "mandat",
            "Проверить полномочия подписанта по пакету JSON (задел, в версию 0.1 не входит)",
            _mandat_options,
            _mandat,
        ),
        (
            "anonymize",
            "Обезличить смету, акты КС-2 и журнал КС-6а на компьютере заказчика перед аудитом архива",
            _anonymize_options,
            _anonymize,
        ),
        (
            "verify-protocol",
            "Проверить протокол для 1С отдельно от ядра программы",
            _verify_options,
            _verify_protocol,
        ),
        (
            "lot",
            "Составить список к жребию: какие объёмы акта измерить на объекте и с каким шансом",
            _lot_options,
            _lot,
        ),
        (
            "draw",
            "Бросить жребий по курсам Банка России и напечатать задание на обмер",
            _draw_options,
            _draw,
        ),
        (
            "verify-lot",
            "Проверить список или жребий отдельно от программы, которая их составила",
            _verify_lot_options,
            _verify_lot,
        ),
    ):
        command = commands.add_parser(name, help=about, allow_abbrev=False, add_help=False)
        options(command)
        command.set_defaults(run=run)
        parsers.append(command)
    for each in parsers:
        each.add_argument("-h", "--help", action="help", help="Показать эту справку и выйти")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    args = arguments().parse_args(argv)
    try:
        _keep_what_is_read(args)
        return int(args.run(args))
    except INPUT_ERRORS as exc:
        _emit(input_error(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
