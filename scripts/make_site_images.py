"""Draw the site icons and the link preview picture from site/assets/favicon.svg and the brand colours.

    python scripts/make_site_images.py

Writes site/assets/apple-touch-icon.png (180), icon-192.png, icon-512.png and og.jpg (1200x630,
the picture messengers show for a link), demo-report-slide.jpg (the top of the demo report for the
Academy deck) and docs/assets/demo-report.png, the report for the finance
director on the demo act that the README shows. Needs Playwright with Chromium (make install-site).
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
        page.screenshot(path=str(ROOT / "docs" / "assets" / "demo-report.png"), full_page=True)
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
        browser.close()
    print(
        "Wrote the icons, og.jpg and demo-report-slide.jpg to site/assets/ and demo-report.png to docs/assets/."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
