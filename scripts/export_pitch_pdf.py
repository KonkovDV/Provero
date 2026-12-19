"""Export the pitch deck (site/pitch.html) to PDF and check the file before it is uploaded.

The web deck and the PDF come from one source: the built site (`python scripts/build_site.py`),
served the way GitHub Pages serves it and printed by Chromium at 1280 x 720 px, one slide a page.
`--target` picks the last slide's request, as the deck's own menu does (mik: the Academy,
1c_skolkovo: «1С: ИИ Вызов», corp: МТС StartUp Hub and corporate programs, buildup, universal). The check: the page count, a 16:9 page, every font embedded, the size under 10 MB.

    python scripts/export_pitch_pdf.py                       # academy/1-presentation/provero-academy-pitch.pdf
    python scripts/export_pitch_pdf.py --target 1c_skolkovo --out academy/3-other-programs/provero-1c-pitch.pdf
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_site import serve  # noqa: E402 - the same miniature GitHub Pages server as the site check

ROOT = Path(__file__).resolve().parent.parent
SLIDES = 11  # the Academy memo: title, problem, solution, technology, market, competitors,
# business model (two slides), dynamics, team, request
MAX_BYTES = 10 * 1024 * 1024
PAGE = re.compile(rb"/Type\s*/Page(?![s\w])")
MEDIABOX = re.compile(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]")


def check(pdf: bytes) -> list[str]:
    errors = []
    pages = len(PAGE.findall(pdf))
    if pages != SLIDES:
        errors.append(f"{pages} pages, the deck has {SLIDES} slides")
    for width, height in {(float(w), float(h)) for w, h in MEDIABOX.findall(pdf)}:
        if abs(width / height - 16 / 9) > 0.01:
            errors.append(f"page {width:g} x {height:g} pt is not 16:9")
    if b"/FontFile" not in pdf:
        errors.append("no embedded font program")
    if re.search(rb"/BaseFont\s*/(?!(?:[A-Z]{6}\+))", pdf):
        errors.append("a font is referenced but not embedded")
    if len(pdf) > MAX_BYTES:
        errors.append(f"{len(pdf)} bytes, over the 10 MB limit of the form")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", type=Path, default=ROOT / "_site", help="the built site")
    parser.add_argument(
        "--target", choices=("mik", "universal", "1c_skolkovo", "buildup", "corp"), default="mik"
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "academy" / "1-presentation" / "provero-academy-pitch.pdf"
    )
    args = parser.parse_args(argv)
    args.out = args.out.resolve()
    if not (args.site / "pitch.html").is_file():
        print(f"ERROR: {args.site}/pitch.html not found: run python scripts/build_site.py", file=sys.stderr)
        return 1
    with serve(args.site) as base, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720}, locale="ru-RU")
        errors: list[str] = []
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.goto(f"{base}pitch.html?target={args.target}", wait_until="networkidle")
        page.evaluate("document.fonts.ready.then(() => document.fonts.size)")
        page.emulate_media(media="print")
        pdf = page.pdf(width="1280px", height="720px", print_background=True, prefer_css_page_size=True)
        browser.close()
    errors += check(pdf)
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(pdf)
    print(
        f"Wrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}: {SLIDES} slides, 16:9, fonts embedded, {len(pdf) // 1024} KB."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
