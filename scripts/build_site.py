"""Build the GitHub Pages site from the templates in site/ into _site/.

    python scripts/build_site.py --out _site

A template is a <!--page ... --> header plus the inside of <main> (site/README.md). Every page
gets the same head (one CSP, canonical, Open Graph, icons, font preload, the theme script), the
menu with the current page marked and a footer. ``{{key}}`` placeholders are
filled from evidence.json and from the demo package run through the kernel of this commit; an
unknown or unreplaced key stops the build, so a number on the site cannot drift from the code.
The CFO report and the signed 1C protocol are that run's output, the evidence page is generated
from CLAIMS_REGISTRY.md, and every local asset gets a ?v= hash of its content.

The demo page runs the program itself. The site carries provero/ of the commit, the examples and
site/demo.py in one archive, and the Python that runs them in a browser: Pyodide, pinned by hash in
scripts/package-lock.json (`npm ci --prefix scripts`). Its answer to the first example is written into
the page here, by the same site/demo.py.

The build ends by checking every local link, anchor and repository document the pages name;
scripts/check_site.py then opens the result in a browser.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import gzip
import hashlib
import html
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess  # nosec B404: runs git with fixed arguments
import sys
import zipfile
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from provero import __version__  # noqa: E402
from provero.camel_guard import AutonomyLevel  # noqa: E402
from provero.kernel import ProveroKernel, core_sha256  # noqa: E402
from provero.onec_bridge import to_1c_protocol  # noqa: E402
from provero.report_generator import render_shadow_audit_html  # noqa: E402
from provero.wdl import VerificationLevel, WDLContract  # noqa: E402

SOURCE = ROOT / "site"
EXAMPLES = ROOT / "examples"
REPO = "https://github.com/KonkovDV/Provero"
SITE_URL = "https://konkovdv.github.io/Provero/"
# Fixed so the published protocol is the same on every build; it is a public demo key, not a secret.
DEMO_KEY = b"provero-public-demo-key"
DEMO_PROTOCOL_ID = "00000000-0000-4000-8000-000000000001"
DEMO_TIME = "2026-12-19T00:00:00Z"
# The team's public contacts, the same on every page and in both decks.
CONTACT_NAME = "Дмитрий Коньков"
CONTACT_EMAIL = "konkov-dmitrij@yandex.ru"
CONTACT_PHONE = "+7 915 452-88-64"
CONTACT_MAILTO = f"mailto:{CONTACT_EMAIL}?subject={quote('Проверо.Строй')}"
TEAM = (
    ("Дмитрий Коньков", "Руководитель проекта, архитектор"),
    ("Елена Конькова", "Системный инженер"),
)
# The policy of every page: scripts, styles, fonts and pictures only from the site itself, nothing inline.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'none'; manifest-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'"
)
# Python for the browser: what the demo page loads of the npm package, and nothing else of it.
PYODIDE = ROOT / "scripts" / "node_modules" / "pyodide"
PYODIDE_FILES = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
)
PROGRAM = "assets/program.zip"
PLACEHOLDER = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
NBSP = "\u00a0"


# Russian typography in page text, after mandat/scripts/build_site.py: «№ 783» stays together, a dash never
# starts a line, a one- or two-letter preposition or conjunction does not hang at the end of a line, and a
# number keeps its unit and its thousands («1 365 000 ₽»). «3–5» and «214-ФЗ» do not break after the dash,
# «871/пр» after the slash, and «акт КС-2» is one name.
# Scripts, styles, code, preformatted text, form fields, drawings, titles and attributes are left alone.
TEXT_NODE = re.compile(
    r"(<(script|style|code|pre|textarea|svg|title|option|button)\b.*?</\2>)|(?<=>)([^<]+)(?=<)", re.S | re.I
)
ONE_LINE = re.compile(
    r"(?<![\w.,–-])(\d+(?:[.,]\d+)?–\d+(?:[.,]\d+)?|\d+-(?:ФЗ|процентн\w+|[а-яё]{1,2})|(?:HMAC-)?SHA-?256|КС-\d[а-я]?|\d+/пр)(?![\w–-])"
)


def typo(page: str) -> str:
    def text(match: re.Match[str]) -> str:
        if match.group(1):
            return match.group(1)
        body = match.group(3)
        body = re.sub(r"№ (?=\d)", "№" + NBSP, body)
        body = re.sub(r"(?<!\w)([Аа]кт\w*) (?=КС-\d)", "\\1" + NBSP, body)
        body = re.sub(r" +—", NBSP + "—", body)
        body = re.sub(r"(?<![\w&;-])([А-ЯЁа-яё]{1,2}) +(?=[\w«„(№])", "\\1" + NBSP, body)
        body = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", NBSP, body)
        body = re.sub(r"(?<![\d.,])(\d+(?:,\d+)?) +(?=[а-яё]{3}|[₽$%])", "\\1" + NBSP, body)
        body = re.sub(r"(?<=\d.)(тыс\.|млн|млрд|трлн) +(?=[₽$])", "\\1" + NBSP, body)
        body = ONE_LINE.sub(r'<span class="nobr">\1</span>', body)
        return body

    return TEXT_NODE.sub(text, page)


def ru_int(value: int) -> str:
    """1050 -> «1 050» with a non-breaking space, as Russian typography groups thousands."""
    return f"{value:,}".replace(",", NBSP)


def ru_money(value: str | Decimal) -> str:
    """1365000.00 -> «1 365 000,00 ₽»."""
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    whole, frac = f"{amount:.2f}".split(".")
    return f"{ru_int(int(whole))},{frac}{NBSP}₽"


def ru_plural(count: int, one: str, few: str, many: str) -> str:
    if 11 <= count % 100 <= 14:
        return many
    if count % 10 == 1:
        return one
    if 2 <= count % 10 <= 4:
        return few
    return many


def ru_of(count: int, one: str, many: str) -> str:
    """«из 21 строки», «из 155 строк»: the genitive after «из» has one form for 1, 21… and one for the rest."""
    return f"{count}{NBSP}{one if count % 10 == 1 and count % 100 != 11 else many}"


def ru_share(share: float, digits: int = 1) -> str:
    """0.0063 -> «0,6 %», 0.05 -> «5 %»: a share as the texts write it."""
    value = (Decimal(str(share)) * 100).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    text = f"{value.normalize():f}" if value == value.to_integral() else f"{value:f}"
    return text.replace(".", ",") + f"{NBSP}%"


def ru_p(p: float) -> str:
    """A McNemar p-value: a bound under 0,05, the value itself above it."""
    for bound in ("0.001", "0.01", "0.05"):
        if p < float(bound):
            return f"p < {bound.replace('.', ',')}"
    return f"p = {p:.2f}".replace(".", ",")


def k_of_n(x: dict[str, Any]) -> str:
    """{"k": 2, "n": 317} -> «2 из 317»."""
    return f"{x['k']} из {x['n']}"


def acts_total(protocol: dict[str, Any]) -> Decimal:
    """What the checked acts claim without VAT, storno acts left out."""
    return sum(
        (Decimal(a["СуммаБезНДСРуб"]) for a in protocol["ПроверенныеАкты"] if not a["Сторно"]), Decimal(0)
    )


def svg_demo_bar(protocol: dict[str, Any]) -> str:
    """The demo act as one bar: overpayment by calculation, the material risk, the rest of the act."""
    total = acts_total(protocol)
    confirmed = Decimal(protocol["ПодтвержденнаяПереплатаРуб"])
    risk = Decimal(protocol["ОценочныйРискПодменыМатериаловРуб"])
    width = Decimal(600)
    w_confirmed = width * confirmed / total
    w_risk = width * risk / total
    w_rest = width - w_confirmed - w_risk
    label = (
        f"Акт на {ru_rub(total)}: {ru_rub(confirmed)} переплаты по расчёту, {ru_rub(risk)} риска подмены "
        "материала, остальные строки без расхождений"
    )
    return (
        f'<svg class="chart" viewBox="0 0 600 22" role="img" aria-label="{html.escape(label)}">'
        f'<rect x="0" y="0" width="{w_confirmed - 2:.1f}" height="22" rx="3" fill="#dc2626"/>'
        f'<rect x="{w_confirmed:.1f}" y="0" width="{w_risk - 2:.1f}" height="22" rx="3" fill="#d97706"/>'
        f'<rect x="{w_confirmed + w_risk:.1f}" y="0" width="{w_rest:.1f}" height="22" rx="3" fill="#cdd6df"/>'
        "</svg>"
    )


def svg_ai_risks(ai: dict[str, Any], width: float = 470.0, shown: str = "wide-only") -> str:
    """The two mistakes of the model on the test half: the share, its 95 % interval and the limit of the plan."""
    rows = [
        (
            "Предложила не ту позицию",
            "Не та позиция",
            ai["wrong_of_present"],
            ai["limits"]["wrong_of_present"],
        ),
        (
            "Приняла работу не из сметы за сметную",
            "Чужая работа",
            ai["absent_proposed"],
            ai["limits"]["absent_proposed"],
        ),
    ]
    # The axis ends at the next 5 % above the highest interval or limit, with room for the limit's label.
    step = 0.05
    top = step * math.ceil(max(max(x["high_95"], limit) for _, _, x, limit in rows) * 1.15 / step)

    def x_of(share: float) -> float:
        return width * share / top

    parts = []
    for i, (label, short, x, limit) in enumerate(rows):
        y = i * 78
        lo, hi, lim = x_of(x["low_95"]), x_of(x["high_95"]), x_of(limit)
        parts += [
            f'<text x="0" y="{y + 15}" font-size="16" fill="#394656">{label if width > 400 else short}: '
            f'<tspan font-weight="700" fill="#17212f">{k_of_n(x)}</tspan></text>',
            f'<line x1="0" y1="{y + 34}" x2="{width:.0f}" y2="{y + 34}" stroke="#d3dae2"/>',
            f'<rect x="0" y="{y + 26}" width="{max(x_of(x["share"]), 2):.1f}" height="16" rx="3" fill="#047857"/>',
            f'<path d="M{lo:.1f} {y + 34}H{hi:.1f}M{lo:.1f} {y + 29}v10M{hi:.1f} {y + 29}v10" '
            'stroke="#17212f" stroke-width="2" fill="none"/>',
            f'<line x1="{lim:.1f}" y1="{y + 22}" x2="{lim:.1f}" y2="{y + 46}" stroke="#b42318" stroke-width="2"/>',
            f'<text x="{lim:.1f}" y="{y + 63}" font-size="15" fill="#b42318" '
            f'text-anchor="middle">допускали {ru_share(limit)}</text>',
        ]
    label = "; ".join(
        f"{name.lower()}: {k_of_n(x)}, {ru_share(x['share'])}, 95-процентный интервал "
        f"{ru_share(x['low_95'])}–{ru_share(x['high_95'])}, допуск {ru_share(limit)}"
        for name, _, x, limit in rows
    )
    return (
        f'<svg class="chart {shown}" viewBox="0 0 {width:.0f} 146" role="img" aria-label="{html.escape(label)}">'
        + "".join(parts)
        + "</svg>"
    )


# The plan of sales in millions of roubles, one for every deck: a period, the least and the most it brings.
PLAN = (
    ("2026", None),
    ("весна 2027 года", ("0,8", "1,4")),
    ("вторая половина 2027 года", ("15", "25")),
    ("2028", ("70", "110")),
)


def svg_plan(width: int = 1152, gap: int = 32, height: int = 250) -> str:
    """The plan as four columns over the text of the periods: up to the lower figure solid, up to the upper
    one lighter. One scale for all four, so the first audits are the thin line they are."""

    def number(said: str) -> float:
        return float(said.replace(",", "."))

    top = max(number(span[1]) for _, span in PLAN if span)
    column = (width - gap * (len(PLAN) - 1)) / len(PLAN)
    base = height - 2
    parts = [f'<line x1="0" y1="{base}" x2="{width}" y2="{base}" stroke="#aeb9c5"/>']
    said = []
    for i, (period, span) in enumerate(PLAN):
        x = i * (column + gap)
        if span is None:
            parts.append(f'<text x="{x:.0f}" y="{base - 14}" font-size="18" fill="#596676">разработка</text>')
            continue
        low, high = (max(number(s) / top * (height - 44), 2) for s in span)
        parts += [
            f'<rect x="{x:.0f}" y="{base - high:.1f}" width="96" height="{high:.1f}" rx="3" fill="#a7d9c4"/>',
            f'<rect x="{x:.0f}" y="{base - low:.1f}" width="96" height="{low:.1f}" fill="#047857"/>',
            f'<text x="{x:.0f}" y="{base - high - 12:.1f}" font-size="24" font-weight="700" fill="#17212f">'
            f"{span[0]}–{span[1]}{NBSP}млн{NBSP}₽</text>",
        ]
        said.append(f"{period} — {span[0]}–{span[1]} млн ₽")
    return (
        f'<svg class="chart wide-only" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="План выручки: {html.escape("; ".join(said))}">' + "".join(parts) + "</svg>"
        f'<p class="phone-only">План выручки: {html.escape(", ".join(said))}.</p>'
    )


def svg_returned(width: int = 1152) -> str:
    """The roadworks audit of the Accounts Chamber: what was found and what came back while it ran."""
    found, returned = 7_100, 794
    back = width * returned / found
    return (
        f'<svg class="chart wide-only" viewBox="0 0 {width} 92" role="img" '
        f'aria-label="Нарушений на 7,1 млрд ₽, за время проверки вернули 794 млн ₽, {ru_share(returned / found, 0)}">'
        f'<rect x="0" y="0" width="{back - 2:.1f}" height="24" rx="3" fill="#047857"/>'
        f'<rect x="{back:.1f}" y="0" width="{width - back:.1f}" height="24" rx="3" fill="#e9b5ae"/>'
        f'<text x="0" y="54" font-size="20" font-weight="700" fill="#17212f">794{NBSP}млн{NBSP}₽</text>'
        f'<text x="0" y="80" font-size="18" fill="#394656">вернули в бюджет</text>'
        f'<text x="{width}" y="54" font-size="20" font-weight="700" fill="#17212f" text-anchor="end">'
        f"7,1{NBSP}млрд{NBSP}₽</text>"
        f'<text x="{width}" y="80" font-size="18" fill="#394656" text-anchor="end">'
        "нарушений в дорожных контрактах</text></svg>"
        '<p class="phone-only">В бюджет пришли 794 млн ₽.</p>'
    )


def svg_payback(width: int = 1152) -> str:
    """A year of payments as one bar and the subscription as a slice of it, drawn to scale."""
    paid, price = 2_000_000_000, 4_200_000
    slice_ = width * price / paid
    label = f"Из 2 млрд ₽ оплат за год подписка — 4,2 млн ₽, {ru_share(price / paid, 2)}"
    return (
        f'<svg class="chart wide-only" viewBox="0 0 {width} 104" role="img" aria-label="{html.escape(label)}">'
        f'<text x="0" y="22" font-size="21" fill="#17212f">Пример: застройщик платит подрядчикам '
        f"2{NBSP}млрд{NBSP}₽ в год</text>"
        f'<rect x="0" y="38" width="{width - slice_ - 2:.1f}" height="22" rx="3" fill="#cdd6df"/>'
        f'<rect x="{width - slice_:.1f}" y="32" width="{slice_:.1f}" height="34" fill="#047857"/>'
        f'<text x="{width}" y="94" font-size="21" font-weight="700" fill="#17212f" text-anchor="end">'
        f"зелёная полоска — подписка за 4,2{NBSP}млн{NBSP}₽</text></svg>"
        '<p class="phone-only">Пример: застройщик платит подрядчикам 2 млрд ₽ в год, подписка стоит 4,2 млн ₽.</p>'
    )


def demo_run() -> tuple[dict[str, Any], dict[str, Any]]:
    """The demo package of the README through the kernel of this commit: report and signed 1C protocol."""
    contract = WDLContract(
        contract_id="urn:provero:construction:ks2-audit:v1",
        intent="Deterministic KS-2 verification against Minstroy .gge",
        executor_id="contractor_submission_intake",
        verifier_id="provero_deterministic_verifier_v1",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    kernel = ProveroKernel(autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE)
    prior = json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8"))
    report = kernel.run_construction_audit(
        contract,
        gge_xml=(EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={code: Decimal(str(qty)) for code, qty in prior.items()},
    )
    protocol = to_1c_protocol(report, signing_key=DEMO_KEY, require_hmac=True, protocol_id=DEMO_PROTOCOL_ID)
    return report, protocol


# ---------- Pages with a module of their own ----------
def page_module(name: str) -> ModuleType:
    """site/<name>.py, by its path: `site` is also a module of the standard library."""
    if f"site_{name}" not in sys.modules:
        spec = importlib.util.spec_from_file_location(f"site_{name}", SOURCE / f"{name}.py")
        if spec is None or spec.loader is None:
            raise SystemExit(f"site/{name}.py cannot be imported")
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"site_{name}"] = module
        spec.loader.exec_module(module)
    return sys.modules[f"site_{name}"]


def lot_page_values() -> dict[str, str]:
    """The game of the lot page. Its script puts texts on the page, and they get the typography here."""
    values_: dict[str, str] = page_module("lot").page_values(lambda text: typo(f"<p>{text}</p>")[3:-4])
    return values_


# ---------- The demo page: the program itself, run by the reader's browser ----------


def demo_answer(request: dict[str, Any]) -> dict[str, Any]:
    """What the program of this commit answers to a request of the demo page."""
    with contextlib.chdir(ROOT):  # the paths of the examples in a request are relative, as in the archive
        answer: dict[str, Any] = json.loads(page_module("demo").answer(json.dumps(request)))
    return answer


def program_archive() -> bytes:
    """The program for the browser: provero/, site/demo.py and the examples the page checks. The same
    files give the same bytes, so the archive's ?v= hash changes only with the program."""
    files = {f"provero/{path.name}": path for path in (ROOT / "provero").glob("*.py")}
    files["demo.py"] = SOURCE / "demo.py"
    for package in page_module("demo").PACKAGES.values():
        files.update({f"examples/{name}": EXAMPLES / name for name in package.files()})
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name)  # dated 1 January 1980: a checkout has no dates of its own
            archive.writestr(entry, files[name].read_bytes(), zipfile.ZIP_DEFLATED, 9)
    return packed.getvalue()


def pyodide_version() -> str:
    """The version scripts/package.json pins, once `npm ci` has put exactly it into node_modules."""
    pinned = json.loads((ROOT / "scripts" / "package.json").read_text(encoding="utf-8"))
    version = str(pinned["dependencies"]["pyodide"])
    package = PYODIDE / "package.json"
    if not package.is_file() or json.loads(package.read_text(encoding="utf-8"))["version"] != version:
        raise SystemExit(
            f"Pyodide {version} is not in scripts/node_modules: run "
            "`npm ci --prefix scripts --ignore-scripts`"
        )
    return version


def publish_program(out: Path) -> dict[str, str]:
    """Puts the program and its Python on the site; returns what the demo page says about them."""
    version = pyodide_version()
    folder = out / "assets" / f"pyodide-{version}"
    folder.mkdir()
    for name in PYODIDE_FILES:
        shutil.copyfile(PYODIDE / name, folder / name)
    shutil.copyfile(SOURCE / "pyodide" / "LICENSES.txt", folder / "LICENSES.txt")
    (out / PROGRAM).write_bytes(program_archive())
    # What a first check downloads: the server compresses everything but the archives.
    size = sum(
        path.stat().st_size if path.suffix == ".zip" else len(gzip.compress(path.read_bytes(), 6))
        for path in (*(folder / name for name in PYODIDE_FILES), out / PROGRAM)
    )
    return {
        "demo_pyodide": version,
        "demo_python_dir": folder.name,
        "demo_megabytes": str(round(size / 1_000_000)),
    }


def demo_page_values() -> dict[str, str]:
    """The first answer of the demo page and the texts its form starts with."""
    packages = page_module("demo").PACKAGES
    first = demo_answer({"package": "overpaid"})

    def text(name: str) -> str:
        return html.escape((EXAMPLES / name).read_text(encoding="utf-8").strip(), quote=False)

    return {
        "demo_answer": first["html"],
        "demo_command": html.escape(first["command"], quote=False),
        "demo_act": text(packages["overpaid"].act),
        "demo_letter": text(packages["letter"].letter),
    }


def demo_csp(report: str) -> str:
    """The policy of the demo page: the policy of the site, plus WebAssembly, the files of the program
    from this site and the style of the report. The report opens in a tab of its own under the policy
    of the page that made it. Once the program is loaded, demo.js closes the network again."""
    [style] = re.findall(r"<style>(.*?)</style>", report, re.S)
    digest_ = base64.b64encode(hashlib.sha256(style.encode("utf-8")).digest()).decode("ascii")
    policy = CSP
    for source, more in (
        ("script-src 'self'", "script-src 'self' 'wasm-unsafe-eval'"),
        ("style-src 'self'", f"style-src 'self' 'sha256-{digest_}'"),
        ("connect-src 'none'", "connect-src 'self'"),
    ):
        if policy.count(source) != 1:
            raise SystemExit(f"the policy of the site has no {source}")
        policy = policy.replace(source, more)
    return policy


def ru_rub(value: str | Decimal) -> str:
    """485000.06 -> «485 000 ₽»: whole roubles for prose, the exact sum stays in the tables."""
    return f"{ru_int(int(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)))}{NBSP}₽"


def values(evidence: dict[str, Any], protocol: dict[str, Any]) -> dict[str, str]:
    lab = evidence["reliability_lab"]
    slips = evidence["mutation"]
    tests = evidence["pytest_tests"]
    return {
        "repo": REPO,
        "version": __version__,
        "contact_name": CONTACT_NAME,
        "contact_email": CONTACT_EMAIL,
        "contact_phone": CONTACT_PHONE.replace(" ", NBSP),
        "contact_tel": "tel:" + "".join(ch for ch in CONTACT_PHONE if ch.isdigit() or ch == "+"),
        "contact_mailto": CONTACT_MAILTO,
        "tests": str(tests),
        "tests_word": ru_plural(tests, "автотест", "автотеста", "автотестов"),
        "modules": str(evidence["package_module_count"]),
        "deps": str(evidence["runtime_dependency_count"]),
        "lab_cases": ru_int(lab["total_cases"]),
        "slips": ru_int(slips["slips"]),
        "slips_word": ru_plural(slips["slips"], "мелкая ошибка", "мелкие ошибки", "мелких ошибок"),
        "slips_noticed": ru_int(slips["caught_by_packages"] + slips["caught_by_tests"]),
        "lab_construction": ru_int(lab["construction_cases"]),
        "lab_real_format": str(lab["real_format_adversarial_cases"]),
        "lab_bad": ru_int(lab["construction_defective_blocked"]),
        "lab_clean": ru_int(lab["construction_clean_verified"]),
        "lab_far": f"{lab['construction_false_acceptance_rate'] * 100:.1f}".replace(".", ","),
        "lab_p95": f"{lab['construction_latency_p95_ms']:.2f}".replace(".", ","),
        "red_team": f"{lab['red_team_blocked']}/{lab['red_team_total']}",
        "red_blocked": str(lab["red_team_blocked"]),
        "red_total": str(lab["red_team_total"]),
        "merkle_detected": str(lab["merkle_tamper_detected"]),
        "merkle_trials": str(lab["merkle_tamper_trials"]),
        "zero_regex": f"{lab['zero_regex_structural_evasions_blocked']}/{lab['zero_regex_structural_evasions_total']}",
        "merkle": f"{lab['merkle_tamper_detected']}/{lab['merkle_tamper_trials']}",
        "seed": str(lab["seed"]),
        "demo_confirmed": ru_money(protocol["ПодтвержденнаяПереплатаРуб"]),
        "demo_risk": ru_money(protocol["ОценочныйРискПодменыМатериаловРуб"]),
        "demo_total": ru_money(protocol["ИтогоВыявленоПереплатРуб"]),
        "demo_confirmed_rub": ru_rub(protocol["ПодтвержденнаяПереплатаРуб"]),
        "demo_risk_rub": ru_rub(protocol["ОценочныйРискПодменыМатериаловРуб"]),
        "demo_total_rub": ru_rub(protocol["ИтогоВыявленоПереплатРуб"]),
        **demo_values(protocol),
        "lab_miss_upper": ru_share(lab["construction_miss_rate_upper_95"], 2),
        "lab_false_stop_upper": ru_share(lab["construction_false_stop_rate_upper_95"], 2),
        **ai_values(evidence["ai_matching"]),
        **scale_values(evidence["scale"]),
        **growth_values(evidence["scale_growth"]),
        **lot_values(),
        "plan_chart": svg_plan(),
        "plan_chart_small": svg_plan(1168, 24, 236),
        "payback_chart": svg_payback(),
        "returned_chart": svg_returned(),
        "rules_last": rules_last(),
    }


def rules_last() -> str:
    """The last rule number of docs/RULES.md («R-20»): the decks name the range without counting by hand."""
    numbers = re.findall(
        r"^\| (R-\d\d) \|", (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8"), re.MULTILINE
    )
    if not numbers:
        raise ValueError("docs/RULES.md lists no rules")
    return max(numbers)


def lot_values() -> dict[str, str]:
    """The worked example of docs/LOT.md as the decks quote it. tests/test_lot.py ties the tables of that page
    to the program, so the slides take the figures from the page and hold none of their own."""
    lines = (ROOT / "docs" / "LOT.md").read_text(encoding="utf-8").splitlines()
    rows = [[cell.strip() for cell in line.split("|")[1:-1]] for line in lines if line.startswith("|")]
    last = {row[0]: row[-1] for row in rows}
    by_lot = [answer for name, answer in last.items() if name.startswith("Жребий, в среднем")]
    if not {"Две самые дорогие", "Две наугад", "1 млн ₽"} <= last.keys() or len(by_lot) != 1:
        raise ValueError(
            "docs/LOT.md: the tables of the worked example are not where the decks look for them"
        )
    gains = [
        ("Измерили две самые дорогие позиции", last["Две самые дорогие"]),
        ("Измерили две позиции наугад", last["Две наугад"]),
        ("Измерили те, что выбрал жребий", by_lot[0]),
    ]
    return {
        "lot_bars": svg_lot_gains(gains, 620, 21) + svg_lot_gains(gains, 330, 17, "phone-only"),
        "lot_bars_small": svg_lot_gains(gains, 500, 17) + svg_lot_gains(gains, 330, 17, "phone-only"),
        "lot_measured": last["1 млн ₽"].replace(" или ", "–"),
        "lot_gain_dearest": gains[0][1].replace(" ", NBSP),
        "lot_gain_random": gains[1][1].replace(" ", NBSP),
        "lot_gain_lot": gains[2][1].replace(" ", NBSP),
    }


def svg_lot_gains(gains: list[tuple[str, str]], width: int, size: int, shown: str = "wide-only") -> str:
    """What a contractor who overstates gains on average, by the way the positions to measure are chosen.
    The usual ways are grey, the lot is green; a gain of nothing has no bar, only its figure."""
    roubles = [int(re.sub(r"\D", "", said)) for _, said in gains]
    top = max(roubles)
    step = size * 4
    parts = []
    for i, ((name, said), amount) in enumerate(zip(gains, roubles, strict=True)):
        y = i * step
        said = said.replace(" ", NBSP)
        ours = i == len(gains) - 1
        long = (width - size * 8.4) * amount / top
        parts += [
            f'<text x="0" y="{y + size}" font-size="{size}" fill="#394656">{name}</text>',
            f'<line x1="0" y1="{y + size * 1.55:.1f}" x2="0" y2="{y + size * 1.55 + 22:.1f}" '
            f'stroke="#aeb9c5" stroke-width="2"/>',
            f'<text x="{long + 12:.1f}" y="{y + size * 1.55 + 11 + size * 0.44:.1f}" font-size="{size * 1.25:.0f}" '
            f'font-weight="700" fill="{"#047857" if ours else "#17212f"}">{said}</text>',
        ]
        if amount:
            parts.append(
                f'<rect x="0" y="{y + size * 1.55:.1f}" width="{long:.1f}" height="22" rx="3" fill="#8b99a9"/>'
            )
    label = "; ".join(f"{name.lower()} — {said}" for name, said in gains)
    return (
        f'<svg class="chart {shown}" viewBox="0 0 {width} {step * (len(gains) - 1) + size * 1.55 + 24:.0f}" role="img" '
        f'aria-label="Средний выигрыш подрядчика от завышения: {html.escape(label)}">'
        + "".join(parts)
        + "</svg>"
    )


def demo_values(protocol: dict[str, Any]) -> dict[str, str]:
    """The demo act on the 1C deck: its sum, the bar and the reasons the protocol gives, word for word."""
    reasons = {line["ТипНарушения"]: line["Обоснование"] for line in protocol["СтрокиРасхождений"]}
    # «Накопленный объём 1560 м³ превышает лимит сметы 1140 м³ на 420 м³»: the act on the covers of the decks.
    volumes = [ru_int(int(n)) for n in re.findall(r"(\d+) м³", reasons["DOUBLE_BILLING"])]
    if len(volumes) != 3:
        raise ValueError("the demo act no longer names its three volumes in m³")
    return {
        "demo_volume_claimed": volumes[0],
        "demo_volume_limit": volumes[1],
        "demo_volume_excess": volumes[2],
        "demo_act_rub": ru_rub(acts_total(protocol)),
        "demo_bar": svg_demo_bar(protocol),
        "demo_reason_volume": html.escape(reasons["DOUBLE_BILLING"], quote=False),
        "demo_reason_grade": html.escape(reasons["MATERIAL_SUBSTITUTION"], quote=False),
    }


def scale_values(scale: list[dict[str, Any]]) -> dict[str, str]:
    """Time on large packages (evidence.json, block scale): a 1 000-line act and a year's archive."""
    coded = [r for r in scale if r.get("kind", "coded") == "coded"]
    act = next(r for r in coded if r["acts"] == 1 and r["lines_per_act"] == 1000)
    year = max(coded, key=lambda r: r["acts"] * r["lines_per_act"])

    def seconds(value: float) -> str:
        return f"{value:.2f}".replace(".", ",")

    return {
        "scale_act_seconds": seconds(act["seconds_median"]),
        "scale_year_seconds": seconds(year["seconds_median"]),
        "scale_year_acts": str(year["acts"]),
        "scale_year_lines": ru_int(year["lines_per_act"]),
        "scale_year_positions": ru_int(year["estimate_positions"]),
    }


def growth_values(growth: dict[str, Any]) -> dict[str, str]:
    """The largest package of the growth check (evidence.json, block scale_growth): time grows in
    proportion to size up to it, for acts with rate codes and for acts that cite position numbers."""
    largest = growth["cited"]["largest"]
    return {
        "scale_growth_lines": ru_int(largest["lines"]),
        "scale_growth_positions": ru_int(largest["positions"]),
    }


def ai_values(ai: dict[str, Any]) -> dict[str, str]:
    """The provero_ai measurement (evidence.json, block ai_matching) as the 1C deck quotes it."""
    own, dist = ai["own_words"], ai["distortions"]
    trigram, bm25 = ai["own_words_right_proposals_vs_trigram"], ai["own_words_right_proposals_vs_bm25"]

    def lines(count: int) -> str:
        return f"{count}{NBSP}{ru_plural(count, 'строка', 'строки', 'строк')}"

    def k_of_lines(x: dict[str, Any]) -> str:
        return f"{x['k']} из {ru_of(x['n'], 'строки', 'строк')}"

    return {
        "ai_version": ".".join(ai["module_version"].split(".")[:2]),
        "ai_rates": f"{ai['rates']}{NBSP}{ru_plural(ai['rates'], 'расценка', 'расценки', 'расценок')}",
        "ai_tables": ru_of(ai["tables"], "таблицы", "таблиц"),
        "ai_decision": "включено" if ai["proposal_on"] else "выключено",
        "ai_first_own": k_of_lines(own["first_right"]),
        "ai_in_three_own": k_of_lines(own["in_three"]),
        "ai_in_three_dist": k_of_lines(dist["in_three"]),
        "ai_tri_model": lines(trigram["only_model"]),
        "ai_tri_other": str(trigram["only_other"]),
        "ai_tri_p": html.escape(ru_p(trigram["mcnemar_p"])),
        "ai_bm25_model": lines(bm25["only_model"]),
        "ai_bm25_other": str(bm25["only_other"]),
        "ai_bm25_p": html.escape(ru_p(bm25["mcnemar_p"])),
        "ai_seconds": f"{ai['seconds_per_act_median']:.1f}".replace(".", ","),
        "ai_lines": ru_of(round(ai["lines_per_act"]), "строки", "строк"),
        "ai_positions": ru_of(ai["positions_per_estimate"], "позиции", "позиций"),
        "ai_risk_chart": svg_ai_risks(ai) + svg_ai_risks(ai, 330, "phone-only"),
        "ai_wrong": k_of_lines(ai["wrong_of_present"]),
        "ai_extra": k_of_lines(ai["absent_proposed"]),
        "ai_wrong_limit": ru_share(ai["limits"]["wrong_of_present"]),
        "ai_extra_limit": ru_share(ai["limits"]["absent_proposed"]),
    }


def fill(text: str, table: dict[str, str], where: str) -> str:
    def one(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in table:
            raise SystemExit(f"{where}: unknown placeholder {{{{{key}}}}}")
        return table[key]

    out = PLACEHOLDER.sub(one, text)
    # Every placeholder opens with "{{"; a lone "}}" is legal (nested JSON in the JSON-LD block ends so).
    if "{{" in out:
        raise SystemExit(f"{where}: an unreplaced or malformed placeholder is left")
    return out


# ---------- The evidence page from CLAIMS_REGISTRY.md ----------
_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def inline_md(text: str) -> str:
    """The Markdown that table cells of the registry use: code, bold and links. A dollar sign is money."""
    parts: list[str] = []
    pos = 0
    for match in _CODE.finditer(text):
        parts.append(_inline_plain(text[pos : match.start()]))
        parts.append(f"<code>{html.escape(match.group(1))}</code>")
        pos = match.end()
    parts.append(_inline_plain(text[pos:]))
    return "".join(parts)


def _inline_plain(text: str) -> str:
    out = _BOLD.sub(r"<strong>\1</strong>", html.escape(text, quote=False))

    def link(m: re.Match[str]) -> str:
        target = m.group(2)
        if not target.startswith(("http://", "https://")):
            target = f"{REPO}/blob/main/{target.lstrip('./')}"
        return f'<a href="{html.escape(target)}">{m.group(1)}</a>'

    return _LINK.sub(link, out)


def registry_tables() -> list[tuple[str, list[list[str]]]]:
    """Sections of CLAIMS_REGISTRY.md (## heading) with the rows of their table."""
    sections: list[tuple[str, list[list[str]]]] = []
    for line in (ROOT / "CLAIMS_REGISTRY.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif line.startswith("|") and sections and not re.match(r"^\|\s*:?-", line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            sections[-1][1].append(cells)
    return [(title, rows) for title, rows in sections if len(rows) > 1]


def evidence_tables() -> str:
    blocks = []
    for title, rows in registry_tables():
        head, body = rows[0], rows[1:]
        heading = re.sub(r"^\d+\.\s*", "", title)
        ths = "".join(f'<th scope="col">{inline_md(c)}</th>' for c in head)
        trs = "\n".join("<tr>" + "".join(f"<td>{inline_md(c)}</td>" for c in row) + "</tr>" for row in body)
        blocks.append(
            f'<h2>{html.escape(heading)}</h2>\n<div class="table-wrap" tabindex="0" role="region" '
            f'aria-label="{html.escape(heading)}">\n<table class="claims">\n<thead><tr>{ths}</tr></thead>\n'
            f"<tbody>\n{trs}\n</tbody>\n</table>\n</div>"
        )
    return "\n\n".join(blocks)


# ---------- Pages: a template is a header comment plus the inside of <main> ----------
# The menu, in reading order; the home page is reached by the brand link and the footer.
PAGES = [
    ("index.html", "Главная"),
    ("demo.html", "Демо"),
    ("lot.html", "Жребий"),
    ("report.html", "Образец отчёта"),
    ("pilot.html", "Пилот"),
    ("evidence.html", "Доказательства"),
    ("pitch.html", "Слайды"),
]
# Built, put in the sitemap and checked in the browser like the pages above, but kept out of the menu:
# the deck for one program, printed to its own PDF by scripts/export_pitch_pdf.py --deck 1c.
UNLISTED = [
    ("pitch-1c.html", "Слайды для «1С / AI StartUP Challenge»"),
    ("pitch-1c-tech.html", "Техническое приложение для экспертов 1С"),
]
FRONT = re.compile(r"\A<!--page\n(.*?)\n-->\n", re.S)
FRONT_KEYS = {"title", "description", "layout", "styles", "scripts", "jsonld", "robots"}
BASE_PATH = urlsplit(SITE_URL).path  # "/Provero/": GitHub Pages serves 404.html at any depth
OG_ALT = "Проверо.Строй: проверка акта КС-2 до оплаты в 1С"
LOGO = (
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">'
    '<path d="M12 2L4 5.5V11.5C4 16.8 7.4 21.6 12 23C16.6 21.6 20 16.8 20 11.5V5.5L12 2Z" '
    'stroke="#10B981" stroke-width="2" stroke-linejoin="round"/>'
    '<path d="M8.5 12.2L11 14.7L15.8 9.8" stroke="#FFFFFF" stroke-width="2.2" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)
MOON = (
    '<svg class="icon-moon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
    '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>'
)
SUN = (
    '<svg class="icon-sun" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="4"/>'
    '<path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>'
)


def parse_page(text: str, where: str) -> tuple[dict[str, str], str]:
    match = FRONT.match(text)
    if not match:
        raise SystemExit(f"{where}: a page template starts with a <!--page ... --> header")
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if not sep or key.strip() not in FRONT_KEYS:
            raise SystemExit(f"{where}: bad header line {line!r}")
        meta[key.strip()] = value.strip()
    for key in ("title", "description"):
        if not meta.get(key):
            raise SystemExit(f"{where}: the header has no {key}")
    return meta, text[match.end() :]


def label_cells(page: str) -> str:
    """The tables of a deck for a phone: a cell carries the name of its column, and the styles set a row
    as a card instead of pushing the table past the slide."""

    def table(match: re.Match[str]) -> str:
        names = [
            re.sub(r"<[^>]+>", "", name).strip()
            for name in re.findall(r"<th\b[^>]*>(.*?)</th>", match.group(0), re.S)
        ]

        def row(found: re.Match[str]) -> str:
            cells = iter(names)
            if (count := found.group(0).count("<td")) not in (0, len(names)):
                raise SystemExit(f"a row of {count} cells under {len(names)} columns: {found.group(0)[:80]}")
            return re.sub(r"<td\b", lambda _: f'<td data-label="{html.escape(next(cells))}"', found.group(0))

        return re.sub(r"<tr\b.*?</tr>", row, match.group(0), flags=re.S)

    return re.sub(r"<table\b.*?</table>", table, page, flags=re.S)


def build_info() -> dict[str, str]:
    """The commit and CI run the site is built from, for build.json."""
    sha = os.environ.get("GITHUB_SHA", "")
    if not sha:
        try:
            sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            sha = ""
    run = ""
    if os.environ.get("GITHUB_RUN_ID") and os.environ.get("GITHUB_REPOSITORY"):
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        run = f"{server}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    return {"sha": sha, "run": run}


def page_list(root: str) -> str:
    items = "\n".join(
        f'      <li><a href="{(root or "./") if name == "index.html" else root + name}">{label}</a></li>'
        for name, label in PAGES
    )
    return f'    <ul class="footer-list">\n{items}\n    </ul>'


def jsonld(evidence: dict[str, Any]) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "SoftwareSourceCode",
        "name": "Проверо.Строй (Provero)",
        "description": "Детерминированная проверка актов КС-2 по смете и КС-6а до оплаты в 1С.",
        "codeRepository": REPO,
        "url": SITE_URL,
        "programmingLanguage": "Python",
        "runtimePlatform": "Python 3.11+",
        "version": __version__,
        "inLanguage": "ru",
        "license": f"{REPO}/blob/main/LICENSE",
        "author": {"@type": "Person", "name": CONTACT_NAME, "url": "https://github.com/KonkovDV"},
        "publisher": {
            "@type": "Organization",
            "name": "Команда «Проверо.Строй»",
            "email": CONTACT_EMAIL,
            "member": [{"@type": "Person", "name": name, "jobTitle": role} for name, role in TEAM],
        },
    }
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # A data block cannot be closed early by a string inside it.
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def header(current: str, root: str) -> str:
    links = []
    for name, label in PAGES[1:]:
        mark = ' aria-current="page"' if name == current else ""
        links.append(f'      <a href="{root}{name}"{mark}>{label}</a>')
    nav = "\n".join(links)
    home_mark = ' aria-current="page"' if current == "index.html" else ""
    return f"""<header class="site-header">
  <div class="container header-inner">
    <a href="{root or "./"}" class="brand"{home_mark}><span class="brand-mark">{LOGO}</span><span>Проверо.Строй</span></a>
    <nav class="site-nav" aria-label="Страницы сайта">
{nav}
    </nav>
    <div class="header-tools">
      <button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false">{MOON}{SUN}<span class="sr-only">Тёмная тема</span></button>
      <a href="{REPO}" class="btn btn-outline btn-sm">GitHub</a>
    </div>
  </div>
</header>"""


def footer(root: str) -> str:
    docs = [
        ("Репозиторий", REPO),
        ("Границы версии", f"{REPO}/blob/main/LIMITS.md"),
        ("Реестр утверждений", f"{REPO}/blob/main/CLAIMS_REGISTRY.md"),
        ("Безопасность", f"{REPO}/blob/main/SECURITY.md"),
        ("Лицензия", f"{REPO}/blob/main/LICENSE"),
    ]
    doc_items = "\n".join(f'        <li><a href="{url}">{label}</a></li>' for label, url in docs)
    return f"""<footer class="site-footer">
  <div class="container footer-grid">
    <div>
      <p class="footer-title">Проверо.Строй</p>
      <p>Проверка акта КС-2 до оплаты в 1С. Версия {{{{version}}}}.</p>
      <p>Демо и образец отчёта посчитаны на модельных данных. Об оплате решает заказчик.</p>
      <p>«1С», «ГРАНД-Смета» и названия других программ принадлежат их правообладателям.</p>
      <p>Связаться: <a href="{CONTACT_MAILTO}">{CONTACT_EMAIL}</a></p>
    </div>
    <nav aria-label="Карта сайта">
      <p class="footer-title">Страницы</p>
{page_list(root)}
    </nav>
    <div>
      <p class="footer-title">Код и документы</p>
      <ul class="footer-list">
{doc_items}
      </ul>
    </div>
  </div>
  <div class="container footer-meta">© 2026 Дмитрий Коньков</div>
</footer>"""


def render_page(name: str, meta: dict[str, str], body: str, evidence: dict[str, Any], csp: str = CSP) -> str:
    root = BASE_PATH if name == "404.html" else ""
    canonical = SITE_URL + ("" if name == "index.html" else name)
    # A deck page has a stylesheet of its own: the site styles (tables, cards, body) would restyle the slides.
    styles = [*([] if meta.get("layout") == "deck" else ["styles.css"]), *meta.get("styles", "").split()]
    scripts = ["site.js", *meta.get("scripts", "").split()]
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">',
        '<meta name="referrer" content="strict-origin-when-cross-origin">',
        f"<title>{html.escape(meta['title'], quote=False)}</title>",
        f'<meta name="description" content="{html.escape(meta["description"])}">',
        '<meta name="color-scheme" content="light dark">',
        '<meta name="theme-color" content="#f8fafc" media="(prefers-color-scheme: light)">',
        '<meta name="theme-color" content="#0b1120" media="(prefers-color-scheme: dark)">',
    ]
    if meta.get("robots"):
        head.append(f'<meta name="robots" content="{html.escape(meta["robots"])}">')
    else:
        head.append(f'<link rel="canonical" href="{canonical}">')
    head += [
        '<meta property="og:type" content="website">',
        '<meta property="og:locale" content="ru_RU">',
        '<meta property="og:site_name" content="Проверо.Строй">',
        f'<meta property="og:title" content="{html.escape(meta["title"])}">',
        f'<meta property="og:description" content="{html.escape(meta["description"])}">',
        f'<meta property="og:url" content="{canonical}">',
        f'<meta property="og:image" content="{SITE_URL}assets/og.jpg">',
        '<meta property="og:image:type" content="image/jpeg">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{OG_ALT}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml">',
        f'<link rel="apple-touch-icon" href="{root}assets/apple-touch-icon.png">',
        f'<link rel="manifest" href="{root}manifest.webmanifest">',
        f'<link rel="preload" href="{root}assets/fonts/GolosText-Regular.woff2" as="font" type="font/woff2" crossorigin>',
        f'<link rel="preload" href="{root}assets/fonts/GolosText-Bold.woff2" as="font" type="font/woff2" crossorigin>',
        *(f'<link rel="stylesheet" href="{root}assets/{css}">' for css in styles),
        f'<script src="{root}assets/js/theme.js"></script>',
    ]
    if meta.get("jsonld") == "yes":
        head.append(f'<script type="application/ld+json">{jsonld(evidence)}</script>')
    data = (
        f' data-version="{__version__}" data-tests="{evidence["pytest_tests"]}"'
        f' data-lab-cases="{evidence["reliability_lab"]["total_cases"]}"'
    )
    tail = "\n".join(f'<script src="{root}assets/js/{js}"></script>' for js in scripts)
    if meta.get("layout") == "deck":
        page_body = f"{label_cells(body).rstrip()}\n{tail}"
    elif meta.get("layout"):
        raise SystemExit(f"{name}: unknown layout {meta['layout']!r}")
    else:
        page_body = (
            f'<a class="skip-link" href="#main">К содержанию</a>\n{header(name, root)}\n'
            f'<main id="main">\n{body.rstrip()}\n</main>\n{footer(root)}\n{tail}'
        )
    return (
        '<!DOCTYPE html>\n<html lang="ru">\n<head>\n'
        + "\n".join(head)
        + f"\n</head>\n<body{data}>\n{page_body}\n</body>\n</html>\n"
    )


# ---------- Cache busting: ?v= is the hash of the file, so a new page never meets an old stylesheet ----------
_ASSET = re.compile(
    r'(?P<attr>href|src|content|data-program)="'
    r'(?P<url>(?:https://konkovdv\.github\.io/Provero/|/Provero/)?assets/(?!fonts/|pyodide-)[^"?#]+)"'
)


def digest(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix in {".css", ".js", ".svg", ".html", ".json", ".webmanifest"}:
        data = data.replace(b"\r\n", b"\n")  # the same hash from a Windows checkout
    return hashlib.sha256(data).hexdigest()[:10]


def stamp(text: str, out: Path, where: str) -> str:
    def one(match: re.Match[str]) -> str:
        url = match.group("url")
        rel = url.removeprefix(SITE_URL).removeprefix(BASE_PATH)
        path = out / rel
        if not path.is_file():
            raise SystemExit(f"{where}: {url} is not on the site")
        return f'{match.group("attr")}="{url}?v={digest(path)}"'

    return _ASSET.sub(one, text)


# ---------- Local links of the built site ----------
class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if value is None:
                continue
            if name in {"href", "src"}:
                self.links.append(value)
            elif name in {"id", "name"}:
                self.ids.add(value)


def check_local_links(out: Path) -> list[str]:
    pages: dict[Path, _Links] = {}
    for page in out.rglob("*.html"):
        parser = _Links()
        parser.feed(page.read_text(encoding="utf-8"))
        pages[page] = parser
    problems = []
    for page, parser in pages.items():
        for link in parser.links:
            if not link:
                problems.append(f"{page.relative_to(out).as_posix()}: empty href/src attribute")
                continue
            parts = urlsplit(link)
            blob = f"{REPO}/blob/main/"
            if link.startswith(blob):  # a document of the repository: it must exist in this commit
                name = unquote(parts.path.removeprefix(urlsplit(blob).path))
                if not (ROOT / name).exists():
                    problems.append(
                        f"{page.relative_to(out).as_posix()}: {link} -> no {name} in the repository"
                    )
                continue
            if parts.scheme or link.startswith(("//", "mailto:", "tel:", "data:")):
                continue
            path = unquote(parts.path)
            if path.startswith(BASE_PATH):
                target = (out / path.removeprefix(BASE_PATH)).resolve()
            elif path.startswith("/"):
                problems.append(f"{page.relative_to(out).as_posix()}: {link} -> outside {BASE_PATH}")
                continue
            else:
                target = (page.parent / path).resolve() if path else page
            if target.is_dir():
                target = target / "index.html"
            rel = page.relative_to(out).as_posix()
            if not target.exists():
                problems.append(f"{rel}: {link} -> no such file on the site")
            elif parts.fragment and target.suffix == ".html":
                ids = pages[target].ids if target in pages else set()
                if unquote(parts.fragment) not in ids:
                    problems.append(f"{rel}: {link} -> no anchor #{parts.fragment}")
    return problems


def build(out: Path) -> dict[str, str]:
    evidence = json.loads((ROOT / "evidence.json").read_text(encoding="utf-8"))
    report, protocol = demo_run()
    table = values(evidence, protocol)
    table["claims_tables"] = evidence_tables()
    info = build_info()
    report_html = render_shadow_audit_html(report, protocol, generated_at_utc=protocol["ДатаФормированияUTC"])
    policies = {"demo.html": demo_csp(report_html)}  # the pages whose policy is not the common one

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(
        SOURCE,
        out,
        ignore=shutil.ignore_patterns(
            "README.md", "*.html", ".nojekyll", "*.tmpl", "*.py", "*.csv", "__pycache__", "pyodide"
        ),
    )
    table |= publish_program(out) | demo_page_values() | lot_page_values()
    rendered: dict[str, str] = {}
    decks: list[str] = []
    for template in sorted(SOURCE.glob("*.html")):
        meta, body = parse_page(template.read_text(encoding="utf-8"), template.name)
        root = BASE_PATH if template.name == "404.html" else ""
        page = render_page(template.name, meta, body, evidence, policies.get(template.name, CSP))
        rendered[template.name] = fill(
            page, {**table, "root": root, "page_list": page_list(root)}, template.name
        )
        if meta.get("layout") == "deck":
            decks.append(template.name)
    published = [name for name, _ in PAGES + UNLISTED]
    missing = {name for name in published if name != "report.html"} - set(rendered)
    if missing:
        raise SystemExit(f"site/ has no template for {sorted(missing)}")

    # The CFO report exactly as a customer receives it, plus one line that leads back to the site.
    report_html = report_html.replace(
        "<body>",
        '<body>\n  <p style="margin:0 0 16px;font:14px/1.5 system-ui,sans-serif">'
        '<a href="./">← Проверо.Строй</a> · образец отчёта на демо-комплекте: данные модельные, '
        "расчёт выполнен кодом этой версии при сборке сайта</p>",
        1,
    )
    (out / "report.html").write_text(report_html, encoding="utf-8")
    (out / "protocol-demo.json").write_text(
        json.dumps(protocol, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "name": "Проверо.Строй — проверка акта КС-2 до оплаты в 1С",
        "short_name": "Проверо",
        "lang": "ru",
        "dir": "ltr",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "background_color": "#0b1120",
        "theme_color": "#0b1120",
        "icons": [
            {"src": "assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "assets/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    }
    (out / "manifest.webmanifest").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for name, text in rendered.items():
        (out / name).write_text(stamp(typo(text), out, name), encoding="utf-8")

    urls = "\n".join(
        f"  <url><loc>{SITE_URL}{'' if name == 'index.html' else name}</loc></url>" for name in published
    )
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</urlset>\n",
        encoding="utf-8",
    )
    (out / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n",
        encoding="utf-8",
    )
    # What scripts/check_site.py compares the browser with: the pages, their policies, the program.
    record = {
        "version": __version__,
        "commit": info["sha"],
        "pages": published,
        # Slides have no site menu: the browser check does not look for the current page there.
        "decks": decks,
        "csp": CSP,
        "csp_by_page": policies,
        "tests": evidence["pytest_tests"],
        "core_sha256": core_sha256(),
        "pyodide": table["demo_pyodide"],
    }
    (out / "build.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / ".nojekyll").touch()

    problems = check_local_links(out)
    for problem in problems:
        print(f"ERROR: {problem}", file=sys.stderr)
    if problems:
        raise SystemExit(f"{len(problems)} broken local links on the built site")
    return table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "_site", help="output folder (default: _site)")
    args = parser.parse_args(argv)
    table = build(args.out.resolve())
    count = len(list(args.out.rglob("*.html")))
    print(
        f"Site built in {args.out}: {count} pages, {table['tests']} tests, "
        f"demo {table['demo_confirmed']} + {table['demo_risk']}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
