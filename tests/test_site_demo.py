"""The demo page of the site runs the program itself.

Its answers are those of the command line for the same options, and every ready package ends as the page
says it does. The browser's part of the same promise is checked by scripts/check_site.py, on the built
site: there the program runs as it does for a visitor.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from provero import cli
from provero.report_generator import report_page

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
_spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
assert _spec is not None and _spec.loader is not None
build_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_site)
demo = build_site.page_module("demo")
PAGE = (ROOT / "site" / "demo.html").read_text(encoding="utf-8")

# The time, the number of the protocol and what is counted from them are different in every run.
PASSING = {
    "ИдентификаторПротокола",
    "ДатаФормированияUTC",
    "ВремяПроверкиМс",
    "РегистрДоказательств",
    "КонтрольнаяСуммаПротоколаSHA256",
}


def _protocol(answer: dict[str, Any]) -> dict[str, Any]:
    protocol: dict[str, Any] = json.loads(answer["protocol"])
    return {field: value for field, value in protocol.items() if field not in PASSING}


# ---- The page and the command line give one answer ----------------------------------------------------


@pytest.mark.parametrize(
    ("package", "tone", "verdict"),
    [
        ("overpaid", "stop", "BLOCKED_OVERPAYMENT"),
        ("contract", "stop", "BLOCKED_OVERPAYMENT"),
        ("clean", "ok", "VERIFIED"),
        ("letter", "stop", "BLOCKED_SECURITY_INJECTION"),
    ],
)
def test_a_package_of_the_page_is_checked_as_the_command_line_checks_it(
    package: str, tone: str, verdict: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    answer = build_site.demo_answer({"package": package})
    assert (answer["tone"], _protocol(answer)["ВнутреннийВердикт"]) == (tone, verdict)
    # The command under the answer is not a picture: run as it stands, it gives the same protocol.
    program, *words = shlex.split(answer["command"])
    assert program == "provero"
    monkeypatch.chdir(ROOT)
    out = tmp_path / "protocol.json"
    cli.main([*words, "--format", "1c-json", "--out", str(out)])
    assert _protocol({"protocol": out.read_text(encoding="utf-8")}) == _protocol(answer)


def test_every_choice_of_the_page_is_a_package_and_every_package_is_offered() -> None:
    assert set(re.findall(r'name="package" value="(\w+)"', PAGE)) == {*demo.PACKAGES, "own"}
    assert set(re.findall(r'name="account_source" value="(\w+)"', PAGE)) == set(demo.ACCOUNTS)
    # The script reads the form by the names of its fields: a renamed field would be read as nothing.
    script = (ROOT / "site" / "assets" / "js" / "demo.js").read_text(encoding="utf-8")
    fields = set(re.findall(r'name="(\w+)"', PAGE))
    assert {"act", "letter", "account_source", "no_prior_acts"} <= set(re.findall(r"fields\.(\w+)", script))
    assert set(re.findall(r"fields\.(\w+)", script)) <= fields
    assert set(re.findall(r'taken\("(\w+)"\)', script)) == {"estimate", "acts", "journal"} <= fields


def test_what_the_page_invites_to_change_ends_as_it_says(tmp_path: Path) -> None:
    # «Замените A400 на A500C, и резерв исчезнет. Уберите ещё и строку с бетоном, и акт сойдётся».
    act = (EXAMPLES / demo.PACKAGES["overpaid"].act).read_text(encoding="utf-8")
    assert "Замените A400 на A500C" in PAGE and act.count("A400") == 1
    steel = tmp_path / "act.xml"
    steel.write_text(act.replace("A400", "A500C"), encoding="utf-8")
    protocol = _protocol(build_site.demo_answer({"package": "overpaid", "acts": [str(steel)]}))
    assert protocol["ОценочныйРискПодменыМатериаловРуб"] == "0.00"
    assert protocol["ПодтвержденнаяПереплатаРуб"] == "1365000.00"
    steel.write_text(
        re.sub(r"\s*<Line[^>]*06-01-001-01[^>]*/>", "", steel.read_text(encoding="utf-8")), encoding="utf-8"
    )
    answer = build_site.demo_answer({"package": "overpaid", "acts": [str(steel)]})
    assert answer["tone"] == "ok" and _protocol(answer)["ВнутреннийВердикт"] == "VERIFIED"


def test_the_account_stops_a_letter_that_has_no_command_in_it(tmp_path: Path) -> None:
    # «Сотрите команду, выберите счёт из письма… Оплата всё равно остановится».
    letter = tmp_path / "letter.txt"
    letter.write_text("Просим оплатить работы по акту.", encoding="utf-8")
    request = {"package": "letter", "supplement": str(letter)}
    trusted = _protocol(build_site.demo_answer(request))
    assert not trusted["ВнутреннийВердикт"].startswith("BLOCKED")
    answer = build_site.demo_answer({**request, "account_source": "contractor_pdf"})
    assert _protocol(answer)["ВнутреннийВердикт"] == "BLOCKED_SECURITY_TAINT"
    assert "расчётный счёт получателя взят из документа подрядчика" in answer["html"]


# ---- Files of a visitor -------------------------------------------------------------------------------


def test_a_visitor_sees_the_reason_in_russian_when_a_file_does_not_fit(tmp_path: Path) -> None:
    act, estimate = EXAMPLES / "ks2_unified_form.csv", EXAMPLES / "lsr_bim_1_09.gge"
    letter = tmp_path / "письмо.csv"
    letter.write_text("просто текст\n", encoding="utf-8")
    numbers = {"package": "own", "estimate": str(estimate), "acts": [str(act)], "no_prior_acts": True}
    for changed, words in (
        ({"estimate": str(act)}, "это не смета"),
        ({"acts": [str(letter)]}, "не найдена строка заголовков"),
        ({"journal": str(letter)}, "журнал"),
        ({"vat_rate": "много"}, "много"),
        ({"vat_rate": "nan"}, "ставка НДС должна быть от 0 до 100"),
        ({"vat_rate": "-5"}, "ставка НДС должна быть от 0 до 100"),
        ({"accepted_on": "31.02.2026"}, "дата «31.02.2026» не читается"),
        ({"known_acts": "--known"}, "не приняла"),
        ({"known_acts": "--no-prior-acts, --approval-limit, 999999999"}, "не приняла"),
        ({"known_acts": "-h"}, "не приняла"),
        ({"package": "nonexistent"}, "не приняла"),
        ({"account_source": "--help"}, "не приняла"),
    ):
        answer = build_site.demo_answer({**numbers, **changed})
        assert answer["tone"] == "error" and "report" not in answer, changed
        text = re.sub(r"<[^>]+>", " ", answer["html"])
        assert words in text and "Traceback" not in text and str(tmp_path) not in text, text
    # An XML with no position in it is an answer of the check itself: stop, and here is why.
    empty = tmp_path / "смета.xml"
    empty.write_text("<Estimate/>", encoding="utf-8")
    answer = build_site.demo_answer({**numbers, "estimate": str(empty)})
    assert answer["tone"] == "stop" and "Что не прочитано" in answer["html"] and "₽" not in answer["html"]


def test_a_journal_of_the_whole_object_is_read_up_to_the_day_the_visitor_names(tmp_path: Path) -> None:
    # The journal already holds the work of the act. Without the day the volume would be counted twice, so
    # the page answers what to fill in, and the field it speaks of is on the page.
    journal = tmp_path / "КС-6а.csv"
    journal.write_text(
        "Обоснование;Ед. изм.;январь 2026;февраль 2026\nГЭСН06-01-001-01;м3;60;40\n", encoding="utf-8"
    )
    estimate, act = tmp_path / "смета.xml", tmp_path / "акт.xml"
    estimate.write_text(
        '<GgeEstimate objectId="О-1"><Item code="ГЭСН06-01-001-01" name="Бетон" unit="м3" qty="100" '
        'unitPrice="100.00"/></GgeEstimate>',
        encoding="utf-8",
    )
    act.write_text(
        '<KS2Act actId="2" date="2026-02-28" periodFrom="2026-02-01"><Line code="ГЭСН06-01-001-01" '
        'unit="м3" qty="40" unitPrice="100.00" total="4000.00"/></KS2Act>',
        encoding="utf-8",
    )
    own = {"package": "own", "estimate": str(estimate), "acts": [str(act)], "journal": str(journal)}
    refused = build_site.demo_answer({**own, "known_acts": "1"})
    assert refused["tone"] == "error" and "2026" in refused["html"]
    answer = build_site.demo_answer({**own, "known_acts": "1", "ks6a_before": "2026-02-01"})
    assert answer["tone"] == "ok" and "--ks6a-before 2026-02-01" in answer["command"]
    assert _protocol(answer)["ПараметрыПроверки"]["ЖурналКС6аДо"] == "2026-02-01"
    assert re.search(r'<input id="ks6a_before" type="date" name="ks6a_before">', PAGE)


def test_a_text_of_a_visitors_file_stays_text(tmp_path: Path) -> None:
    # Windows allows no angle brackets in a file name; a browser takes any name the visitor's system has.
    script = "<img src=x onerror=alert(1)>" if os.name != "nt" else "акт & ещё один"
    act = tmp_path / f"{script}.xml"
    act.write_text(
        '<KS2Act actId="&lt;img src=x onerror=alert(1)&gt;"><Line code="ГЭСН06-01-019-01" unit="т" '
        'qty="1" unitPrice="99999.00" total="99999.00" name="&lt;script&gt;alert(1)&lt;/script&gt;"/></KS2Act>',
        encoding="utf-8",
    )
    answer = build_site.demo_answer({"package": "overpaid", "acts": [str(act)]})
    for page in (answer["html"], answer["report"]):
        assert "<img" not in page and "<script" not in page and "&lt;img src=x" in page
    assert f"{script}.xml'" in answer["command"]  # the page writes it as text, not as HTML


def test_what_the_page_folds_away_is_in_the_report() -> None:
    chosen = demo.options({"package": "overpaid"})
    report, protocol = cli.run_audit(
        cli.arguments().parse_args(
            ["audit", *(str(ROOT / w) if w.startswith("examples/") else w for w in chosen)]
        )
    )
    titles = [section.title for section in report_page(report, protocol).sections]
    assert titles[-len(demo.FOLDED) :] == list(demo.FOLDED)


# ---- What the site publishes --------------------------------------------------------------------------


def test_the_archive_of_the_program_is_complete_and_always_the_same(tmp_path: Path) -> None:
    packed = build_site.program_archive()
    assert packed == build_site.program_archive()
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        names = set(archive.namelist())
        archive.extractall(tmp_path)
    assert {f"provero/{path.name}" for path in (ROOT / "provero").glob("*.py")} <= names
    # Unpacked on its own, as in a browser, it answers as this checkout does. -I: nothing else is on the way.
    run = "import os, sys; os.chdir(sys.argv[1]); sys.path.insert(0, sys.argv[1]); import demo; print(demo.answer(sys.argv[2]))"
    for package in demo.PACKAGES:
        request = json.dumps({"package": package})
        done = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-c", run, str(tmp_path), request],
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        assert _protocol(json.loads(done.stdout)) == _protocol(build_site.demo_answer({"package": package}))


def test_the_policy_of_the_demo_page_is_wider_only_where_the_program_needs_it() -> None:
    report = build_site.demo_answer({"package": "overpaid"})["report"]
    common, page = (
        {part.split()[0]: part.split()[1:] for part in policy.split("; ")}
        for policy in (build_site.CSP, build_site.demo_csp(report))
    )
    more = {name: sorted(set(page[name]) - set(common[name])) for name in page if page[name] != common[name]}
    [style] = more.pop("style-src")
    assert re.fullmatch(r"'sha256-[A-Za-z0-9+/]{43}='", style)
    assert more == {"script-src": ["'wasm-unsafe-eval'"], "connect-src": ["'self'"]}
    assert page.keys() == common.keys()
    # The report of any package has the same style, so its hash holds for a visitor's report too.
    other = build_site.demo_answer({"package": "clean"})["report"]
    assert build_site.demo_csp(other) == build_site.demo_csp(report)


def test_the_version_of_pyodide_is_pinned_by_its_hash() -> None:
    package = json.loads((ROOT / "scripts" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "scripts" / "package-lock.json").read_text(encoding="utf-8"))
    version = package["dependencies"]["pyodide"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    pinned = lock["packages"]["node_modules/pyodide"]
    assert pinned["version"] == version and pinned["integrity"].startswith("sha512-")
    notice = (ROOT / "site" / "pyodide" / "LICENSES.txt").read_text(encoding="utf-8")
    assert f"version {version}" in notice and f"/pyodide/tree/{version}" in notice
    assert f"Pyodide {version}" in (ROOT / "NOTICE.md").read_text(encoding="utf-8")
    assert "Mozilla Public License Version 2.0" in notice and "PYTHON SOFTWARE FOUNDATION LICENSE" in notice
