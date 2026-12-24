"""The demo page's side of the program: `provero audit` run in the reader's browser.

The page loads CPython compiled to WebAssembly (Pyodide) and the archive scripts/build_site.py packs:
the package provero/ of this commit, the examples and this module. A check goes the way the command
line goes, through the same options and the same functions, so the demo has no rules of its own to fall
behind the program. The build calls `check` as well and writes the answer the page shows before
anything is loaded.

site/assets/js/demo.js calls `answer`, and only it: a request in JSON, an answer in JSON.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from provero import __version__, cli
from provero.page import Html, Page, Section
from provero.report_generator import render_shadow_audit_html, report_page

# The payee's account by the source it is taken from. The guard looks at the source, not at the number.
ACCOUNTS = {"erp_master": "40702810000000000001", "contractor_pdf": "40702810900009998877"}


@dataclass(frozen=True)
class Package:
    """A ready package of the page, made of files of examples/."""

    estimate: str
    act: str
    journal: str = ""  # none: the customer states that there were no earlier acts
    accepted: str = ""  # the numbers of the acts in the journal
    letter: str = ""  # a text of the contractor that came with the act

    def request(self) -> dict[str, Any]:
        chosen: dict[str, Any] = {
            "estimate": f"examples/{self.estimate}",
            "acts": [f"examples/{self.act}"],
            "journal": self.journal and f"examples/{self.journal}",
            "known_acts": self.accepted,
            "no_prior_acts": not self.journal,
        }
        if self.letter:
            chosen |= {"supplement": f"examples/{self.letter}", "account_source": "erp_master"}
        return chosen

    def files(self) -> tuple[str, ...]:
        return tuple(name for name in (self.estimate, self.act, self.journal, self.letter) if name)


# The choices of the page (site/demo.html), except the visitor's own files.
PACKAGES = {
    "overpaid": Package("demo_estimate.gge", "ks2_07_overpayment.xml", journal="ks6a_prior.json"),
    # A public contract: three workbooks and no rate code in any of them.
    "contract": Package(
        "contract_estimate.xlsx", "contract_ks2.xlsx", journal="contract_ks6a.xlsx", accepted="1"
    ),
    "clean": Package("lsr_bim_1_09.gge", "ks2_from_1c.xlsx"),
    # The same act: it is in order, so nothing but the guard can stop the payment.
    "letter": Package("lsr_bim_1_09.gge", "ks2_from_1c.xlsx", letter="contractor_letter.txt"),
}

# Sections of the report for the one who checks the check: folded under the answer.
FOLDED = ("Проверенные документы", "Как проверить, что отчёт не меняли")


def _known_acts(request: dict[str, Any]) -> list[str]:
    return [number.strip() for number in str(request.get("known_acts") or "").split(",") if number.strip()]


def options(request: dict[str, Any]) -> list[str]:
    """The options of `provero audit` for what the visitor chose."""
    package = request.get("package")
    if package in PACKAGES:
        request = {**PACKAGES[package].request(), **request}
    elif package not in (None, "own"):
        raise ValueError(f"Unknown demo package: {package!r}")
    chosen = ["--gge", request["estimate"], "--ks2", *request["acts"]]
    if request.get("journal"):
        chosen += ["--ks6a", request["journal"]]
    elif request.get("no_prior_acts"):
        chosen.append("--no-prior-acts")
    known = _known_acts(request)
    if known:
        chosen += ["--known-acts", *known]
    if request.get("journal") and (since := str(request.get("ks6a_before") or "").strip()):
        chosen += [f"--ks6a-before={since}"] if since.startswith("-") else ["--ks6a-before", since]
    for option, name in (("--vat-rate", "vat_rate"), ("--accepted-on", "accepted_on")):
        if value := str(request.get(name) or "").strip():
            text = value.replace(",", ".") if name == "vat_rate" else value
            chosen += [f"{option}={text}"] if text.startswith("-") else [option, text]
    if request.get("supplement"):
        chosen += ["--supplement", request["supplement"]]
    if source := request.get("account_source"):
        if source not in ACCOUNTS:
            raise ValueError(f"Unknown account_source: {source!r}")
        chosen += ["--iban", ACCOUNTS[source], "--iban-source", source]
    return chosen


def command(chosen: Sequence[str]) -> str:
    """The same check on one's own computer: the options as they are, a visitor's file by its name."""
    shown = [PurePath(word).name if word.startswith("/") else word for word in chosen]
    return shlex.join(["provero", "audit", *shown])


def check(chosen: Sequence[str]) -> dict[str, Any]:
    """`provero audit` with these options: its answer as the page shows it and the files it writes."""
    try:
        report, protocol = cli.run_audit(cli.arguments().parse_args(["audit", *chosen]))
    except cli.INPUT_ERRORS as exc:
        return {"tone": "error", "html": _refusal(cli.input_error(exc)["error"])}
    except SystemExit:  # argparse: an act number that looks like an option, for one
        return {"tone": "error", "html": _refusal("Программа не приняла параметры проверки.")}
    page = report_page(report, protocol)
    return {
        "tone": page.tone,
        "verdict": page.verdict,
        "html": _answer(page),
        "report": render_shadow_audit_html(report, protocol),
        "protocol": json.dumps(protocol, ensure_ascii=False, indent=2) + "\n",
        "milliseconds": report["audit"]["elapsed_ms"],
        "version": __version__,
    }


def answer(request: str) -> str:
    parsed = json.loads(request)
    if not isinstance(parsed, dict):
        return json.dumps(
            {"command": "", "tone": "error", "html": _refusal("Программа не приняла параметры проверки.")},
            ensure_ascii=False,
        )
    try:
        chosen = options(parsed)
    except cli.INPUT_ERRORS:
        return json.dumps(
            {"command": "", "tone": "error", "html": _refusal("Программа не приняла параметры проверки.")},
            ensure_ascii=False,
        )
    # Reject flag-like act numbers before argparse so known_acts can never inject CLI options (e.g. --no-prior-acts).
    if any(number.startswith("-") for number in _known_acts(parsed)):
        return json.dumps(
            {
                "command": command(chosen),
                "tone": "error",
                "html": _refusal("Программа не приняла параметры проверки."),
            },
            ensure_ascii=False,
        )
    return json.dumps({"command": command(chosen), **check(chosen)}, ensure_ascii=False)


# --- the report in the look of the site: the blocks are the program's own, so is their escaping ----------------


def _answer(page: Page) -> str:
    html = Html()
    plain = [section for section in page.sections if section.title not in FOLDED]
    folded = [section for section in page.sections if section.title in FOLDED]
    parts = [
        f'<p class="verdict {page.tone}">{html.text(page.label)}</p>',
        f'<p class="answer-about">{html.about(page)}</p>',
        _sections(html, plain),
    ]
    if folded:
        titles = " · ".join(html.text(section.title) for section in folded)
        parts.append(
            f'<details class="fold"><summary>{titles}</summary>\n{_sections(html, folded)}\n</details>'
        )
    return "\n".join(parts)


def _sections(html: Html, sections: Iterable[Section]) -> str:
    return "\n".join(
        f"<h3>{html.text(section.title)}</h3>\n" + "\n".join(html.block(block) for block in section.blocks)
        for section in sections
    )


# The options a refusal may ask for, by the words of the field that gives them on the page.
FIELDS = {
    "--known-acts": "Номера принятых актов",
    "--vat-rate": "Ставка НДС в процентах",
    "--accepted-on": "День приёмки работ",
    "--ks6a-before": "С какого дня начались эти работы",
}


def _refusal(text: str) -> str:
    asked = [f"«{field}»" for option, field in FIELDS.items() if option in text]
    where = f"На этой странице ключу отвечает поле {', '.join(asked)} под строкой «Что ещё известно из 1С»."
    return (
        '<p class="verdict stop">Файл не прочитан, проверки не было</p>\n'
        f'<p class="note doubt">{Html().text(text)}</p>' + (f"\n<p>{where}</p>" if asked else "")
    )
