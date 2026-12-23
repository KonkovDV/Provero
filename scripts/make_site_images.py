"""Draw the site icons and the link preview picture from site/assets/favicon.svg and the brand colours.

    python scripts/make_site_images.py

Writes site/assets/apple-touch-icon.png (180), icon-192.png, icon-512.png and og.jpg (1200x630,
the picture messengers show for a link), demo-report-slide.jpg (the top of the demo report for the
Academy deck) and, for the README, docs/assets/demo-report.png, the decision, the sums and the
findings from the finance director's report on the demo act, and docs/assets/how-it-works.png with
its twin for a dark page: which files come in and who gets what. Needs Playwright with Chromium
(make install-site).
Run it again after changing the logo or the title; the pictures are committed, so the site build
itself needs no browser.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from provero import __version__  # noqa: E402
from provero.report_generator import render_shadow_audit_html  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from build_site import demo_run  # noqa: E402

ASSETS = ROOT / "site" / "assets"


def font(name: str) -> str:
    """A font as a data: URI: a page made with set_content may not read file:// addresses."""
    data = base64.b64encode((ASSETS / "fonts" / name).read_bytes()).decode()
    return f"data:font/woff2;base64,{data}"


ICON = """<!doctype html><html><head><style>
html, body {{ margin: 0; background: #0b1426; }}
body {{ width: {size}px; height: {size}px; display: grid; place-items: center; }}
svg {{ width: {inner}px; height: {inner}px; }}
</style></head><body>{svg}</body></html>"""

OG = """<!doctype html><html lang="ru"><head><style>
@font-face {{ font-family: "Golos Text"; src: url("{golos_bold}") format("woff2"); font-weight: 700 800; }}
@font-face {{ font-family: "Golos Text"; src: url("{golos}") format("woff2"); font-weight: 400; }}
@font-face {{ font-family: "Golos Text"; src: url("{golos_semi}") format("woff2"); font-weight: 600; }}
html, body {{ margin: 0; }}
body {{ width: 1200px; height: 630px; box-sizing: border-box; padding: 72px 80px;
  background: radial-gradient(900px 500px at 85% 20%, #10b98133, transparent 60%), linear-gradient(135deg, #0b1426, #12233f);
  color: #f8fafc; font-family: "Golos Text", sans-serif; display: flex; flex-direction: column; justify-content: space-between; }}
.brand {{ display: flex; align-items: center; gap: 18px; font: 700 34px "Golos Text", sans-serif; letter-spacing: -0.02em; }}
.brand svg {{ width: 64px; height: 64px; }}
h1 {{ font: 800 64px/1.08 "Golos Text", sans-serif; letter-spacing: -0.03em; margin: 0; max-width: 980px; }}
h1 em {{ font-style: normal; color: #34d399; }}
p {{ font-size: 28px; line-height: 1.4; color: #cbd5e1; margin: 22px 0 0; max-width: 960px; }}
.foot {{ display: flex; justify-content: space-between; font-size: 24px; color: #94a3b8; }}
.foot b {{ color: #e2e8f0; font-weight: 600; }}
</style></head><body>
<div class="brand">{svg}Проверо.Строй</div>
<div><h1>Проверка акта КС-2 <em>до&nbsp;оплаты</em> в&nbsp;1С</h1>
<p>Сверяет акт со сметой и журналом КС-6а до копейки. Работает на сервере заказчика без интернета. Суммы считает программа, без нейросети.</p></div>
<div class="foot"><span><b>konkovdv.github.io/Provero</b></span><span>Исходный код на GitHub · v{version}</span></div>
</body></html>"""


# How the README shows the way of an act: the files that come in, the program, what each person gets.
SCHEME = """<!doctype html><html lang="ru"><head><style>
@font-face {{ font-family: "Golos Text"; src: url("{golos}") format("woff2"); font-weight: 400; }}
@font-face {{ font-family: "Golos Text"; src: url("{golos_semi}") format("woff2"); font-weight: 600; }}
@font-face {{ font-family: "Golos Text"; src: url("{golos_bold}") format("woff2"); font-weight: 700; }}
* {{ box-sizing: border-box; margin: 0; }}
html, body {{ background: transparent; }}
body {{ width: 1120px; padding: 4px; font: 400 18px/1.4 "Golos Text", sans-serif; color: {ink}; }}
main {{ display: grid; grid-template-columns: 236px 40px 1fr 40px 372px; align-items: stretch; }}
.side {{ display: grid; grid-auto-rows: 1fr; gap: 14px; }}
.card {{ display: flex; flex-direction: column; justify-content: center; padding: 14px 18px; border-radius: 10px;
  background: {card}; border: 1px solid {line}; }}
b {{ display: block; font-size: 20px; font-weight: 700; line-height: 1.3; }}
.card span {{ color: {muted}; font-size: 17px; }}
.arrow {{ display: grid; place-items: center; color: {accent}; }}
.arrow svg {{ width: 28px; height: 28px; }}
.program {{ padding: 22px 28px 14px; border-radius: 12px; background: {night}; color: #d9e1ea; border: 1px solid {night_line}; }}
.brand {{ display: flex; align-items: center; gap: 12px; color: #fff; font-size: 26px; font-weight: 700; letter-spacing: -0.02em; }}
.brand svg {{ width: 34px; height: 34px; }}
.where {{ margin: 4px 0 14px; color: #a9b6c5; font-size: 17px; }}
.step {{ display: grid; grid-template-columns: 112px 1fr; gap: 12px; padding: 9px 0; border-top: 1px solid #2b394e; }}
.step b {{ color: #6ee7b7; font-size: 18px; line-height: 1.4; }}
.answers {{ display: flex; gap: 8px; margin-top: 6px; }}
.answers i {{ padding: 2px 12px 3px; border-radius: 99px; font-style: normal; font-weight: 600; font-size: 17px; }}
.pay {{ background: {pay}; color: {pay_ink}; }}
.stop {{ background: {stop}; color: {stop_ink}; }}
</style></head><body><main>
<div class="side">
<div class="card"><b>Смета</b><span>сколько и&nbsp;почём</span></div>
<div class="card"><b>Журнал КС-6а</b><span>сколько уже приняли</span></div>
<div class="card"><b>Акт КС-2</b><span>сколько просят сейчас</span></div>
</div>
<div class="arrow">{arrow}</div>
<div class="program">
<div class="brand">{logo}Проверо.Строй</div>
<div class="where">на&nbsp;сервере заказчика, без&nbsp;интернета</div>
<div class="step"><b>Сверка</b>каждая строка акта проходит 21&nbsp;правило</div>
<div class="step"><b>Модуль ИИ</b>ищет в&nbsp;смете строку без&nbsp;шифра, выбирает человек</div>
<div class="step"><b>Жребий</b>решает, что измерить на&nbsp;объекте</div>
<div class="step"><b>Журнал</b>хранит каждый вывод, любую правку видно</div>
</div>
<div class="arrow">{arrow}</div>
<div class="side">
<div class="card"><b>1С</b><span>протокол с ответом</span>
<div class="answers"><i class="pay">платить</i><i class="stop">остановить</i></div></div>
<div class="card"><b>Финансовый директор</b><span>отчёт: сумма и расчёт каждой находки</span></div>
<div class="card"><b>Инженер на объекте</b><span>что измерить: 4–5 позиций из 500</span></div>
</div>
</main></body></html>"""
ARROW = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" '
    'stroke-linejoin="round"><path d="M4 12h15M13 6l6 6-6 6"/></svg>'
)
SCHEME_THEMES = {
    "how-it-works.png": {
        "ink": "#17212f",
        "muted": "#4b5866",
        "card": "#ffffff",
        "line": "#cbd5df",
        "accent": "#047857",
        "night": "#0f1a2b",
        "night_line": "#0f1a2b",
        "pay": "#d8f0e4",
        "pay_ink": "#065f46",
        "stop": "#fbe0db",
        "stop_ink": "#9b1c12",
    },
    "how-it-works-dark.png": {
        "ink": "#f1f5f9",
        "muted": "#b4c0ce",
        "card": "#161f2e",
        "line": "#33425a",
        "accent": "#6ee7b7",
        "night": "#0f1a2b",
        "night_line": "#3d8f72",
        "pay": "#0f3d2f",
        "pay_ink": "#8df0c6",
        "stop": "#4a1a17",
        "stop_ink": "#ffb4a8",
    },
}


def main() -> int:
    svg = (ASSETS / "favicon.svg").read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for name, size in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
            page = browser.new_page(viewport={"width": size, "height": size})
            page.set_content(ICON.format(size=size, inner=round(size * 0.72), svg=svg))
            page.screenshot(path=str(ASSETS / name))
            page.close()
        page = browser.new_page(viewport={"width": 1200, "height": 630})
        page.set_content(
            OG.format(
                svg=svg,
                golos_bold=font("GolosText-Bold.woff2"),
                version=__version__,
                golos=font("GolosText-Regular.woff2"),
                golos_semi=font("GolosText-SemiBold.woff2"),
            )
        )
        page.wait_for_function("document.fonts.status === 'loaded'")
        # JPEG keeps the preview a messenger downloads small without another dependency.
        page.screenshot(path=str(ASSETS / "og.jpg"), type="jpeg", quality=88)
        page.close()
        # The README picture: the real report of this commit's kernel on the demo act, at twice the
        # pixel density so that it stays sharp on a laptop screen.
        report, protocol = demo_run()
        html = render_shadow_audit_html(report, protocol, generated_at_utc=protocol["ДатаФормированияUTC"])
        page = browser.new_page(viewport={"width": 980, "height": 600}, device_scale_factor=2)
        page.set_content(html)
        # The decision, the sums and the findings: what the README needs. The whole report is one click away.
        rest = page.get_by_role("heading", name="Что осталось непроверенным").bounding_box()
        assert rest, "the report no longer has the section on what was not checked"
        page.screenshot(
            path=str(ROOT / "docs" / "assets" / "demo-report.png"),
            clip={"x": 0, "y": 0, "width": 980, "height": rest["y"] - 14},
            full_page=True,
        )
        # The deck picture: the top of the same report in a narrow window, so that its text stays readable
        # when the slide shows it at half the width.
        page.set_viewport_size({"width": 600, "height": 900})
        below_sums = page.get_by_text("Проверено актов КС-2").first.bounding_box()
        assert below_sums, "the report no longer says how many acts it checked"
        page.screenshot(
            path=str(ASSETS / "demo-report-slide.jpg"),
            clip={"x": 9, "y": 9, "width": 582, "height": below_sums["y"] - 12},
            type="jpeg",
            quality=88,
        )
        page.close()
        fonts = {
            "golos": font("GolosText-Regular.woff2"),
            "golos_semi": font("GolosText-SemiBold.woff2"),
            "golos_bold": font("GolosText-Bold.woff2"),
        }
        for name, colours in SCHEME_THEMES.items():
            page = browser.new_page(viewport={"width": 1120, "height": 400}, device_scale_factor=2)
            page.set_content(SCHEME.format(arrow=ARROW, logo=svg, **fonts, **colours))
            page.wait_for_function("document.fonts.status === 'loaded'")
            # A transparent page: the picture lies on whatever background the reader's theme has.
            page.screenshot(path=str(ROOT / "docs" / "assets" / name), full_page=True, omit_background=True)
            page.close()
        browser.close()
    print(
        "Wrote the icons, og.jpg and demo-report-slide.jpg to site/assets/, "
        "demo-report.png and how-it-works.png to docs/assets/."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
