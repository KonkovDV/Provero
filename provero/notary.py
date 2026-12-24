"""Independent check of a payment protocol for 1C («Нотариус»).

The notary shares nothing with the check of the acts: it reads the protocol alone and asks whether
the document agrees with its signature and with itself. An integrator of 1C, a CFO or an auditor runs
it on any `Provero.1C.ПротоколВерификацииКС2.v2` without trusting the program that wrote it. The one
module it may import is the strict JSON reader, and a test over the imports of this file keeps it so.

Only the key tells a protocol of the customer's own program from a forged one: the SHA-256 seal is
counted anew by whoever changes the text. So without a key there is no answer, unless the caller asks
for the seal alone, and then the answer has a name of its own, NOTARY_SEAL_VERIFIED.

What a protocol must meet, one function each:

1. strict JSON (RFC 7493): no key twice, no NaN, no lone surrogates;
2. the format, the identifier that tells a repeated protocol, the time of issue;
3. the SHA-256 seal and the HMAC-SHA256 signature of the customer's key;
4. sums that add up: every rouble stopped stands in a row, every act's VAT in its total;
5. the documents it is about: the SHA-256 of the estimate and of every checked act;
6. payment allowed only by VERIFIED, with nothing stopped and every act in order;
7. no language model behind the estimate check;
8. a place in the evidence ledger, and with a proof its inclusion there (RFC 9162, 2.1.3.2).

Sums are read as whole kopecks from the text of the protocol, so the answer depends neither on binary
fractions nor on the decimal settings of the program that calls the notary.

`verify_lot_independently` does the same for a lot («Проверо.Жребий»): it draws the positions once more
from the sealed list and the Bank of Russia's rates, by the algorithm of docs/LOT.md and by code that
shares nothing with provero/lot.py. The contractor, a bank or a court runs it on the file they were given.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from fractions import Fraction
from typing import Any

from provero.strict_json import StrictJsonError, canonical_jcs_bytes, loads_strict

_EXPECTED_FORMAT = "Provero.1C.ПротоколВерификацииКС2.v2"
# The status 1C shows for a verdict: worked out here on its own, as everything else.
_STATUS_OF = {
    "VERIFIED": "ПровереноБезРасхождений",
    "BLOCKED_OVERPAYMENT": "БлокировкаОплатыРасхождения",
    "BLOCKED_MALFORMED": "БлокировкаОплатыОшибкаФормата",
    "BLOCKED_SECURITY_INJECTION": "БлокировкаБезопасности",
    "BLOCKED_SECURITY_TAINT": "БлокировкаБезопасности",
    "BLOCKED_SECURITY_POLICY": "БлокировкаБезопасности",
    "ESCALATED_HITL": "ТребуетсяСогласованиеКонтролера",
}
_SEALS = {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
_TOTAL = "ИтогоВыявленоПереплатРуб"
_PROVEN = "ПодтвержденнаяПереплатаРуб"
_RESERVE = "ОценочныйРискПодменыМатериаловРуб"
_HEX64_CHARS = frozenset("0123456789abcdef")
# «рубли.копейки» in ASCII digits; the longest figure of a document has 40.
_AMOUNT = re.compile(r"-?[0-9]{1,60}\.[0-9]{2}")

Protocol = Mapping[str, Any]


@dataclass(frozen=True)
class NotaryCheckResult:
    ok: bool
    verdict_code: str
    checks_passed: int
    violations: tuple[str, ...]
    document_sha256: str  # of the file as it was read: the answer is about this one and no other
    certificate_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "verdict_code": self.verdict_code,
            "checks_passed": self.checks_passed,
            "violations": list(self.violations),
            "document_sha256": self.document_sha256,
            "certificate_sha256": self.certificate_sha256,
        }


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX64_CHARS for c in value.lower())


def _kopecks(raw: Any) -> int | None:
    """A sum of the protocol in whole kopecks; None when its text is not «roubles.kopecks»."""
    if not isinstance(raw, str) or not _AMOUNT.fullmatch(raw):
        return None
    return int(raw.replace(".", ""))


_SHOWN = 60  # characters of a value that a message repeats


def _written(value: Any) -> str:
    """A value of the file for a message: a text in quotes, a long one cut short; the rest as JSON has it."""
    if value is None or isinstance(value, bool | int | float):
        return "nothing" if value is None else json.dumps(value)
    if isinstance(value, str):
        return repr(value if len(value) <= _SHOWN else f"{value[:_SHOWN]}…")
    return "a list or an object"


def _rub(kopecks: int) -> str:
    return f"{'-' if kopecks < 0 else ''}{abs(kopecks) // 100}.{abs(kopecks) % 100:02d}"


def _whole_as_int(value: Any) -> Any:
    """1C writes the number 1.0 back as 1, so the seal is taken over whole numbers without a point."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _whole_as_int(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_whole_as_int(item) for item in value]
    return value


def _sealed_bytes(doc: Protocol) -> bytes:
    """The bytes the seal and the signature are taken over: everything but themselves, keys sorted."""
    body = {key: _whole_as_int(value) for key, value in doc.items() if key not in _SEALS}
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _hash_merkle_node(left_hex: str, right_hex: str) -> str:
    return hashlib.sha256(b"\x01" + bytes.fromhex(left_hex) + bytes.fromhex(right_hex)).hexdigest()


def _verify_rfc9162_inclusion_independent(
    leaf_hex: str,
    index: int,
    tree_size: int,
    proof_hashes: Sequence[str],
    expected_root_hex: str,
) -> bool:
    """Independent RFC 9162 section 2.1.3.2 inclusion proof verifier."""
    if not (_is_hex64(leaf_hex) and _is_hex64(expected_root_hex)):
        return False
    if tree_size <= 0 or not (0 <= index < tree_size):
        return False
    fn = index
    sn = tree_size - 1
    acc = leaf_hex.lower()
    for sibling in proof_hashes:
        if not _is_hex64(sibling) or sn == 0:
            return False
        sib = sibling.lower()
        if (fn & 1) or (fn == sn):
            acc = _hash_merkle_node(sib, acc)
            if not (fn & 1):
                while (fn & 1) == 0 and fn != 0:
                    fn >>= 1
                    sn >>= 1
        else:
            acc = _hash_merkle_node(acc, sib)
        fn >>= 1
        sn >>= 1
    return sn == 0 and hmac.compare_digest(acc, expected_root_hex.lower())


# --- the checks: each names what is wrong, and a protocol in order gives nothing -----------------------


def _envelope(doc: Protocol) -> Iterator[str]:
    if doc.get("ФорматОбмена") != _EXPECTED_FORMAT:
        yield f"ФорматОбмена must be {_EXPECTED_FORMAT}, got {_written(doc.get('ФорматОбмена'))}"
    number = doc.get("ИдентификаторПротокола")
    if not isinstance(number, str) or len(number.strip()) < 8:
        yield "ИдентификаторПротокола is missing or shorter than 8 characters"


def _time_of_issue(doc: Protocol, max_age_seconds: int | None) -> Iterator[str]:
    stated = doc.get("ДатаФормированияUTC")
    if not isinstance(stated, str) or not stated.strip():
        yield "ДатаФормированияUTC is missing"
        return
    try:
        issued = datetime.fromisoformat(stated)
    except ValueError:
        yield f"ДатаФормированияUTC is no moment of time: {_written(stated)}"
        return
    if max_age_seconds is not None:
        age = (datetime.now(UTC) - (issued if issued.tzinfo else issued.replace(tzinfo=UTC))).total_seconds()
        if age > max_age_seconds:
            yield f"The protocol is {age:.0f} s old, and no more than {max_age_seconds} s are allowed"
        elif age < -60:
            yield f"The protocol is dated {-age:.0f} s from now, in the future"


def _seal(doc: Protocol) -> Iterator[str]:
    stated = doc.get("КонтрольнаяСуммаПротоколаSHA256")
    counted = hashlib.sha256(_sealed_bytes(doc)).hexdigest()
    if not _is_hex64(stated) or not hmac.compare_digest(counted, str(stated).lower()):
        yield "The text does not match its SHA-256: the protocol was changed after it was made"


def _signature(doc: Protocol, signing_key: bytes) -> Iterator[str]:
    stated = doc.get("ПодписьHMACSHA256")
    counted = hmac.new(signing_key, _sealed_bytes(doc), hashlib.sha256).hexdigest()
    if _is_hex64(stated) and hmac.compare_digest(counted, str(stated).lower()):
        return
    # The code decides. The fingerprint, counted here as provero/onec_bridge.py counts it, only hints
    # which key to try next: a forger can write any fingerprint.
    this_key = hashlib.sha256(b"provero-hmac-key/v1\x00" + signing_key).hexdigest()[:16]
    named = doc.get("ОтпечатокКлючаHMAC")
    if doc.get("ПодписьHMACSHA256") in (None, ""):
        yield "The protocol is not signed"
    elif isinstance(named, str) and named != this_key:
        yield (
            f"The signature is not of this key: the protocol names key {_written(named)}, "
            f"this key is {_written(this_key)}"
        )
    else:
        yield "The signature is not of this key, or the protocol was changed"


def _sums(doc: Protocol) -> Iterator[str]:
    """The sum stopped is the proven overpayment and the reserve, and each is the sum of its rows."""
    stated: dict[str, int] = {}
    for name in (_TOTAL, _PROVEN, _RESERVE):
        amount = _kopecks(doc.get(name))
        if amount is None or amount < 0:
            yield f"{name} must be a non-negative kopeck amount (0.01), got {_written(doc.get(name))}"
        else:
            stated[name] = amount
    if len(stated) == 3 and stated[_PROVEN] + stated[_RESERVE] != stated[_TOTAL]:
        yield (
            f"The overpayment {_rub(stated[_PROVEN])} and the reserve {_rub(stated[_RESERVE])} "
            f"do not make the total {_rub(stated[_TOTAL])}"
        )
    rows = doc.get("СтрокиРасхождений")
    if not isinstance(rows, list):
        yield "СтрокиРасхождений must be a list"
        return
    added = {_PROVEN: 0, _RESERVE: 0}
    for at, row in enumerate(rows):
        amount = _kopecks(row.get("СуммаПереплатыРуб")) if isinstance(row, dict) else None
        if amount is None or amount < 0:
            stated_sum = row.get("СуммаПереплатыРуб") if isinstance(row, dict) else None
            yield (
                f"СтрокиРасхождений[{at}].СуммаПереплатыРуб must be a non-negative kopeck amount (0.01), "
                f"got {_written(stated_sum)}"
            )
            return
        added[_RESERVE if row.get("ТипНарушения") == "MATERIAL_SUBSTITUTION" else _PROVEN] += amount
    for name, amount in added.items():
        if stated.get(name, amount) != amount:
            yield f"{name} is {_rub(stated[name])}, and its rows come to {_rub(amount)}"


def _documents(doc: Protocol) -> Iterator[str]:
    """What the verdict is about (format v2): a protocol of one act cannot pay for another."""
    acts = doc.get("ПроверенныеАкты")
    if not isinstance(acts, list) or not _is_hex64(doc.get("КонтрольнаяСуммаСметыSHA256")):
        yield "ПроверенныеАкты must be a list and КонтрольнаяСуммаСметыSHA256 a SHA-256"
        return
    for name in ("КонтрольнаяСуммаФайлаСметыSHA256", "КонтрольнаяСуммаФайлаЖурналаSHA256"):
        if name in doc and doc[name] != "" and not _is_hex64(doc[name]):
            yield f"{name} must be empty or a SHA-256"
    if "ПараметрыПроверки" in doc and not isinstance(doc["ПараметрыПроверки"], dict):
        yield "ПараметрыПроверки must be an object"
    for act in acts:
        if (
            not isinstance(act, dict)
            or not isinstance(act.get("НомерАкта"), str)
            or not _is_hex64(act.get("КонтрольнаяСуммаАктаSHA256"))
        ):
            yield "Every checked act needs its НомерАкта and КонтрольнаяСуммаАктаSHA256"
            return
        if (
            "КонтрольнаяСуммаФайлаSHA256" in act
            and act["КонтрольнаяСуммаФайлаSHA256"] != ""
            and not _is_hex64(act["КонтрольнаяСуммаФайлаSHA256"])
        ):
            yield "КонтрольнаяСуммаФайлаSHA256 must be empty or a SHA-256"
            return
        stated = [act.get(name) for name in ("СуммаБезНДСРуб", "СуммаНДСРуб", "СуммаСНДСРуб")]
        net, vat, gross = map(_kopecks, stated)
        # Without a VAT rate the last two are empty, and the act is paid by its sum without VAT.
        if net is None or (stated[1:] != ["", ""] and (vat is None or net + vat != gross)):
            yield (
                f"The sums of act {_written(act['НомерАкта'])} do not add up: "
                f"{', '.join(_written(amount) for amount in stated)}"
            )


def _payment(doc: Protocol) -> Iterator[str]:
    """Payment is allowed by one verdict only, and by a protocol with nothing against it."""
    verdict, status, stopped = (
        doc.get(name) for name in ("ВнутреннийВердикт", "СтатусВерификации", "ЗапретОплаты")
    )
    expected = _STATUS_OF.get(verdict) if isinstance(verdict, str) else None
    if expected is None:
        yield f"ВнутреннийВердикт is unknown: {_written(verdict)}"
    elif status != expected:
        yield f"The verdict {verdict} has the status {expected}, and the protocol says {_written(status)}"
    if not isinstance(stopped, bool):
        yield f"ЗапретОплаты must be true or false, got {_written(stopped)}"
    elif stopped and verdict == "VERIFIED":
        yield "The verdict VERIFIED allows payment, and ЗапретОплаты stops it"
    elif not stopped and verdict != "VERIFIED":
        yield f"The verdict {_written(verdict)} stops payment, and ЗапретОплаты allows it"
    if stopped is True and verdict != "VERIFIED":
        return
    # Whatever says «pay», the verdict or the flag, is held to all of this.
    if _kopecks(doc.get(_TOTAL)) != 0 or doc.get("СтрокиРасхождений") != []:
        yield "A protocol that allows payment has an overpayment or rows of findings"
    if doc.get("ПричиныЗапретаОплаты", []) != []:
        yield "A protocol that allows payment states reasons to stop it"
    if doc.get("ЖурналКС6аПередан") is not True:
        yield "A protocol that allows payment was made without the KS-6a journal"
    acts = doc.get("ПроверенныеАкты")
    if not acts:
        yield "A protocol that allows payment names no checked act"
    elif isinstance(acts, list) and any(
        type(doc.get(name)) is not int or doc.get(name) != len(acts)
        for name in ("ПровереноАктов", "АктовБезНарушений")
    ):
        yield "A protocol that allows payment counts an act that is not in order"


def _models(doc: Protocol) -> Iterator[str]:
    """No model behind the estimate check; a position a model proposed has a person's confirmation."""
    calls, lines = doc.get("ВызововLLMНаСмете"), doc.get("СтрокПоПозициямМодели", 0)
    if type(calls) is not int or calls != 0:
        yield f"ВызововLLMНаСмете must be 0, got {_written(calls)}"
    if type(lines) is not int or lines < 0:
        yield f"СтрокПоПозициямМодели must be a count, got {_written(lines)}"
    elif lines and not _is_hex64(doc.get("ФайлСопоставленийМоделиSHA256")):
        yield "Lines checked by model matches, and no SHA-256 of the file that confirms them"


def _evidence(doc: Protocol, expected_root: str | None, proof: Sequence[str] | None) -> Iterator[str]:
    entry = doc.get("РегистрДоказательств")
    if not isinstance(entry, dict):
        yield "РегистрДоказательств is missing"
        return
    index, size = entry.get("ИндексЗаписи"), entry.get("РазмерДерева")
    leaf, root = entry.get("ХэшЗаписиSHA256"), entry.get("КореньМерклаRFC6962")
    if (
        type(index) is not int
        or type(size) is not int
        or not 0 <= index < size
        or not isinstance(leaf, str)
        or not isinstance(root, str)
        or not (_is_hex64(leaf) and _is_hex64(root))
    ):
        yield "РегистрДоказательств is damaged: the place in the ledger, the SHA-256 or the root"
        return
    if expected_root is not None:
        if not _is_hex64(expected_root) or not hmac.compare_digest(root.lower(), expected_root.lower()):
            yield "КореньМерклаRFC6962 is not the root that was kept"
    if proof is not None:
        if not _verify_rfc9162_inclusion_independent(leaf, index, size, proof, expected_root or root):
            yield "The proof does not place the record of the protocol in the ledger"


# --- the answer ----------------------------------------------------------------------------------------


def _answer(
    document: str | bytes, verdict_code: str, checks_passed: int, violations: Sequence[str] = ()
) -> NotaryCheckResult:
    """The result, tied to the document by its SHA-256, with a SHA-256 of its own: a filed answer names
    the file it is about, and a slip in it shows."""
    raw = document if isinstance(document, bytes) else document.encode("utf-8", "surrogatepass")
    document_sha256 = hashlib.sha256(raw).hexdigest()
    said = {
        "ok": not violations,
        "verdict_code": verdict_code,
        "checks_passed": checks_passed,
        "violations": list(violations),
        "document_sha256": document_sha256,
    }
    return NotaryCheckResult(
        ok=not violations,
        verdict_code=verdict_code,
        checks_passed=checks_passed,
        violations=tuple(violations),
        document_sha256=document_sha256,
        certificate_sha256=hashlib.sha256(canonical_jcs_bytes(said)).hexdigest(),
    )


def verify_1c_protocol_independently(
    protocol_raw: str | bytes,
    *,
    signing_key: bytes | None = None,
    seal_only: bool = False,
    max_age_seconds: int | None = None,
    expected_merkle_root: str | None = None,
    compact_inclusion_proof: Sequence[str] | None = None,
) -> NotaryCheckResult:
    """Check a protocol as it is written, bytes or text. Never raises on its content: whatever is in
    the file, the answer is a list of what is wrong with it.

    `seal_only` is for a reader without the customer's key: the file is whole and its sums add up, but
    who made it is not known. A key that is given is always used.
    """
    if signing_key is not None and len(signing_key) == 0:
        return _answer(protocol_raw, "NOTARY_INVALID_KEY", 0, ["The signing key is empty"])
    if signing_key is None and not seal_only:
        missing = "No signing key was given: the seal alone does not tell who made the protocol"
        return _answer(protocol_raw, "NOTARY_MISSING_KEY", 0, [missing])
    try:
        doc = loads_strict(protocol_raw)
    except StrictJsonError as exc:
        return _answer(protocol_raw, "NOTARY_REJECTED_STRICT_JSON", 0, [f"Strict I-JSON check failed: {exc}"])
    if not isinstance(doc, dict):
        return _answer(protocol_raw, "NOTARY_REJECTED_SCHEMA", 0, ["Protocol root must be a JSON object"])

    checks = [
        _envelope(doc),
        _time_of_issue(doc, max_age_seconds),
        _seal(doc),
        *([] if signing_key is None else [_signature(doc, signing_key)]),
        _sums(doc),
        _documents(doc),
        _payment(doc),
        _models(doc),
        _evidence(doc, expected_merkle_root, compact_inclusion_proof),
    ]
    passed, violations = 1, []  # strict JSON is the first one
    for check in checks:
        found = list(check)
        passed += not found
        violations += found
    accepted = "NOTARY_SEAL_VERIFIED" if signing_key is None else "NOTARY_VERIFIED"
    return _answer(protocol_raw, "NOTARY_REJECTED" if violations else accepted, passed, violations)


# --- a lot («Проверо.Жребий») ---------------------------------------------------------------------------

LOT_FORMAT = "Provero.Жребий.v1"
_CURRENCIES = ("USD", "EUR", "CNY")
_PARTS = 10**12  # a chance of 1
_LOT_FIELDS: dict[str, type] = {
    "ФорматОбмена": str,
    "ВерсияПрограммы": str,
    "Список": dict,
    "ОтпечатокСпискаSHA256": str,
}
_LIST_FIELDS: dict[str, type] = {
    "ИдентификаторОбъекта": str,
    "КонтрольнаяСуммаСметыSHA256": str,
    "Акты": list,
    "ДатаРегистрации": str,
    "ПределПотерьРуб": str,
    "ИтогоНаСловеРуб": str,
    "ОтпечатокПрошлогоСписка": str,
    "ПрошлыеОбъемыПриняты": bool,
    "СтрокиЖурналаВнеСметы": list,
    "Позиции": list,
}
_LISTED_ACT: dict[str, type] = dict.fromkeys(("НомерАкта", "ДатаАкта", "КонтрольнаяСуммаАктаSHA256"), str)
_LISTED_POSITION: dict[str, type] = dict.fromkeys(
    (
        "КодСметы",
        "НомерПоСмете",
        "Наименование",
        "Единица",
        "ОбъемСНачала",
        "ОбъемНаСлове",
        "СуммаНаСловеРуб",
    ),
    str,
)
_DRAW_FIELDS: dict[str, type] = {
    "ДатаКурсов": str,
    "КурсыРуб": dict,
    "БудниБезКурсов": list,
    "ПозицииКОбмеру": list,
}
_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_VOLUME = re.compile(r"[0-9]{1,40}(?:\.[0-9]{1,80})?")
_RATE = re.compile(r"[0-9]{1,9}\.[0-9]{4,20}")
# 10^14 roubles in kopecks: with the parts of a chance the products stay within the 28 digits 1C counts in.
_MOST_KOPECKS = 10**16
# The longest pause between two official rates is the New Year's, under two weeks.
_LONGEST_WAIT_DAYS = 31


def _shaped(value: Any, fields: Mapping[str, type]) -> bool:
    """Whether a JSON object has exactly these fields, each of its type."""
    return (
        isinstance(value, dict)
        and value.keys() == fields.keys()
        and all(type(value[name]) is kind for name, kind in fields.items())
    )


def _sum_of(raw: str) -> int | None:
    """A sum of a lot in kopecks: never negative and never beyond what 1C counts exactly."""
    kopecks = _kopecks(raw)
    return kopecks if kopecks is not None and 0 <= kopecks < _MOST_KOPECKS else None


def _day_of(raw: Any) -> int | None:
    """A day of the calendar as its number; None for a text that is no «2026-12-22»."""
    if not isinstance(raw, str) or not _ISO_DAY.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw).toordinal()
    except ValueError:
        return None


def _lot_form(lot: Mapping[str, Any]) -> Iterator[str]:
    drawn = {"Жребий": dict} if "Жребий" in lot else {}
    if not _shaped(lot, _LOT_FIELDS | drawn):
        yield "The file has a field missing, extra or of another type"
        return
    yield from _list_form(lot["Список"])
    if drawn:
        yield from _draw_form(lot["Жребий"])


def _list_form(the_list: Any) -> Iterator[str]:
    if not _shaped(the_list, _LIST_FIELDS):
        yield "The list has a field missing, extra or of another type"
        return
    if not _is_hex64(the_list["КонтрольнаяСуммаСметыSHA256"]):
        yield "КонтрольнаяСуммаСметыSHA256 is not a SHA-256"
    if the_list["ОтпечатокПрошлогоСписка"] and not _is_hex64(the_list["ОтпечатокПрошлогоСписка"]):
        yield "ОтпечатокПрошлогоСписка is not a SHA-256"
    if _day_of(the_list["ДатаРегистрации"]) is None:
        yield f"ДатаРегистрации is no date: {_written(the_list['ДатаРегистрации'])}"
    if not all(isinstance(name, str) for name in the_list["СтрокиЖурналаВнеСметы"]):
        yield "СтрокиЖурналаВнеСметы must be texts"
    acts = the_list["Акты"]
    if not acts or not all(
        _shaped(act, _LISTED_ACT) and _is_hex64(act["КонтрольнаяСуммаАктаSHA256"]) for act in acts
    ):
        yield "Every act of the list needs its НомерАкта, ДатаАкта and КонтрольнаяСуммаАктаSHA256"
    if not _sum_of(the_list["ПределПотерьРуб"]):
        yield f"ПределПотерьРуб must be a sum above zero: {_written(the_list['ПределПотерьРуб'])}"
    total = 0
    for number, row in enumerate(the_list["Позиции"], start=1):
        money = _sum_of(row["СуммаНаСловеРуб"]) if _shaped(row, _LISTED_POSITION) else None
        volumes = [row["ОбъемНаСлове"], row["ОбъемСНачала"]] if money is not None else []
        if (
            not volumes
            or not all(map(_VOLUME.fullmatch, volumes))
            or Fraction(volumes[0]) > Fraction(volumes[1])
        ):
            yield f"Position {number} of the list is damaged"
            return
        total += money or 0
    if _sum_of(the_list["ИтогоНаСловеРуб"]) != total or not total:
        stated = _written(the_list["ИтогоНаСловеРуб"])
        yield f"ИтогоНаСловеРуб {stated} is not the sum of the positions, {_rub(total)}"


def _draw_form(facts: Any) -> Iterator[str]:
    if not _shaped(facts, _DRAW_FIELDS):
        yield "The draw has a field missing, extra or of another type"
    elif _day_of(facts["ДатаКурсов"]) is None:
        yield f"ДатаКурсов is no date: {_written(facts['ДатаКурсов'])}"
    elif facts["КурсыРуб"].keys() != set(_CURRENCIES) or not all(
        isinstance(rate, str) and _RATE.fullmatch(rate) for rate in facts["КурсыРуб"].values()
    ):
        yield "КурсыРуб must name the rates of USD, EUR and CNY"


def _drawn_again(lot: Mapping[str, Any]) -> list[int]:
    """The positions the sealed list and the rates choose, by the steps of docs/LOT.md."""
    the_list, facts = lot["Список"], lot["Жребий"]
    limit = _kopecks(the_list["ПределПотерьРуб"]) or 0
    told = [
        lot["ОтпечатокСпискаSHA256"],
        facts["ДатаКурсов"],
        *(facts["КурсыРуб"][name] for name in _CURRENCIES),
    ]

    def toss(number: int) -> int:
        """Forty-eight bits for the match that this position enters."""
        return int.from_bytes(hashlib.sha256(";".join([*told, str(number)]).encode("utf-8")).digest()[:6])

    chosen: set[int] = set()
    waiting: tuple[int, int] | None = None  # the position whose chance is still open, and that chance
    for number, row in enumerate(the_list["Позиции"], start=1):
        money = _kopecks(row["СуммаНаСловеРуб"]) or 0
        if money == 0:
            continue
        parts, over = divmod(money * _PARTS, money + limit)
        parts += over > 0
        if waiting is None:
            waiting = number, parts
            continue
        first, open_parts = waiting
        if open_parts + parts <= _PARTS:
            stays = toss(number) * (open_parts + parts) < open_parts << 48
            waiting = first if stays else number, open_parts + parts
        else:
            goes = toss(number) * (2 * _PARTS - open_parts - parts) < (_PARTS - parts) << 48
            chosen.add(first if goes else number)
            waiting = number if goes else first, open_parts + parts - _PARTS
    if waiting is not None and toss(len(the_list["Позиции"]) + 1) * _PARTS < waiting[1] << 48:
        chosen.add(waiting[0])
    return sorted(chosen)


def _draw(lot: Mapping[str, Any]) -> Iterator[str]:
    """The rates came after the list, no weekday was passed over in silence, and the draw is theirs."""
    facts = lot["Жребий"]
    registered, rates = _day_of(lot["Список"]["ДатаРегистрации"]) or 0, _day_of(facts["ДатаКурсов"]) or 0
    # A rate is set the day before it comes into force, and the list was sealed on the day before that.
    if not 2 <= rates - registered <= _LONGEST_WAIT_DAYS:
        yield (
            f"Rates in force from {facts['ДатаКурсов']} cannot decide a list of "
            f"{lot['Список']['ДатаРегистрации']}: the first ones set after that day do"
        )
        return
    # Day 1 of the calendar was a Monday.
    passed = [
        date.fromordinal(day).isoformat() for day in range(registered + 1, rates - 1) if (day - 1) % 7 < 5
    ]
    if facts["БудниБезКурсов"] != passed:
        yield f"БудниБезКурсов must name the weekdays without rates: {', '.join(passed) or 'none'}"
    if facts["ПозицииКОбмеру"] != (again := _drawn_again(lot)):
        yield f"ПозицииКОбмеру do not follow from the list and the rates: they are {again}"


def _official(lot: Mapping[str, Any], day: str, rates: Mapping[str, str]) -> Iterator[str]:
    facts = lot["Жребий"]
    if (facts["ДатаКурсов"], facts["КурсыРуб"]) != (day, dict(rates)):
        yield f"The rates of the draw are not those of the file, in force from {day}"


def verify_lot_independently(
    lot_raw: str | bytes, *, official_rates: tuple[str, Mapping[str, str]] | None = None
) -> NotaryCheckResult:
    """Check a lot as it is written: the list under its seal and, once drawn, the draw.

    The rates are taken from the file itself; with `official_rates` (the day they are in force from and
    the rate of each currency, out of the Bank of Russia's own file) they are compared with those.
    """
    try:
        lot = loads_strict(lot_raw)
    except StrictJsonError as exc:
        return _answer(lot_raw, "NOTARY_REJECTED_STRICT_JSON", 0, [f"Strict I-JSON check failed: {exc}"])
    if not isinstance(lot, dict) or lot.get("ФорматОбмена") != LOT_FORMAT:
        return _answer(lot_raw, "NOTARY_REJECTED_SCHEMA", 0, [f"The file is not a lot ({LOT_FORMAT})"])
    drawn = "Жребий" in lot
    damaged = list(_lot_form(lot))
    if official_rates is not None and not drawn:
        damaged.append("The lot has not been drawn yet: there are no rates to compare")
    if damaged:  # what follows reads these fields
        return _answer(lot_raw, "NOTARY_REJECTED", 1, damaged)
    if hashlib.sha256(canonical_jcs_bytes(lot["Список"])).hexdigest() != lot["ОтпечатокСпискаSHA256"]:
        changed = "The list does not match its SHA-256: it was changed after it was sealed"
        return _answer(lot_raw, "NOTARY_REJECTED", 2, [changed])
    passed, violations = 3, []
    for check in (_draw(lot), _official(lot, *official_rates) if official_rates else ()) if drawn else ():
        found = list(check)
        passed += not found
        violations += found
    if violations:
        return _answer(lot_raw, "NOTARY_REJECTED", passed, violations)
    return _answer(lot_raw, "NOTARY_DRAW_VERIFIED" if drawn else "NOTARY_LIST_VERIFIED", passed)
