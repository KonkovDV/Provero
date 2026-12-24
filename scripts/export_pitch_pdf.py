"""Export a deck of the site to PDF and check the file before it is uploaded.

The web deck and the PDF come from one source: the built site (`python scripts/build_site.py`),
served the way GitHub Pages serves it and printed by Chromium at 1280 x 720 px, one slide a page.

Three decks:
- `--deck academy` (default): site/pitch.html, the Academy of Innovators deck. `--target` picks the
  words of the last slide (mik: the Academy, corp: МТС StartUp Hub and corporate programs, buildup,
  universal), as `?target=` does on the site.
- `--deck 1c`: site/pitch-1c.html, the deck for «1С / AI StartUP Challenge» (at most 13 slides and
  20 MB by the programme's regulations).
- `--deck 1c-tech`: site/pitch-1c-tech.html, its technical appendix for the subject experts of 1C.

The check: one page per slide and no more pages than the programme allows, a 16:9 page, every font
embedded, the size under the form's limit, and, in print layout, no element that runs past its slide
or is cut off inside its box, no text over the footer, no type under 14 px, no slide with more words
than its deck allows.

    python scripts/export_pitch_pdf.py                       # academy/1-presentation/provero-academy-pitch.pdf
    python scripts/export_pitch_pdf.py --target corp --out academy/3-other-programs/provero-mts-startup-hub-pitch.pdf
    python scripts/export_pitch_pdf.py --deck 1c             # academy/3-other-programs/1c-ai-challenge/provero-1c-ai-challenge.pdf
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_site import serve  # noqa: E402 - the same miniature GitHub Pages server as the site check

ROOT = Path(__file__).resolve().parent.parent
MB = 1024 * 1024
PAGE = re.compile(rb"/Type\s*/Page(?![s\w])")
MEDIABOX = re.compile(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]")
LOCALHOST_URI = re.compile(rb"/URI\s*\([^)]*(?:127\.0\.0\.1|localhost)", re.IGNORECASE)


@dataclass(frozen=True)
class Deck:
    page: str
    out: Path
    max_pages: int
    max_bytes: int
    form: str
    max_words: int


DECKS = {
    # The Academy memo: title, problem, solution, technology, market, competitors, business model
    # (two slides), dynamics, team, request; the form takes files up to 10 MB.
    "academy": Deck(
        "pitch.html",
        ROOT / "academy" / "1-presentation" / "provero-academy-pitch.pdf",
        11,
        10 * MB,
        "Академии",
        150,
    ),
    # «1С / AI StartUP Challenge»: at most 13 slides in Russian, attachments up to 20 MB in all.
    "1c": Deck(
        "pitch-1c.html",
        ROOT / "academy" / "3-other-programs" / "1c-ai-challenge" / "provero-1c-ai-challenge.pdf",
        13,
        20 * MB,
        "«1С / AI StartUP Challenge»",
        240,
    ),
    # The second file of the same form: the technical appendix for the subject experts of 1C.
    "1c-tech": Deck(
        "pitch-1c-tech.html",
        ROOT / "academy" / "3-other-programs" / "1c-ai-challenge" / "provero-1c-tech-appendix.pdf",
        6,
        20 * MB,
        "«1С / AI StartUP Challenge»",
        240,
    ),
}

# In print layout every slide is 1280 x 720 px and clips what does not fit: find what would be lost.
_CUT_OFF = """() => {
  const name = el => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "")
    + (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\\s+/).join(".") : "")
    + " «" + (el.textContent || "").trim().replace(/\\s+/g, " ").slice(0, 40) + "»";
  const out = [];
  document.querySelectorAll(".slide").forEach((slide, i) => {
    const box = slide.getBoundingClientRect();
    if (slide.scrollHeight > slide.clientHeight + 1 || slide.scrollWidth > slide.clientWidth + 1) {
      out.push("slide " + (i + 1) + ": the content is " + (slide.scrollHeight - slide.clientHeight)
        + " px taller and " + (slide.scrollWidth - slide.clientWidth) + " px wider than the slide");
    }
    for (const el of slide.querySelectorAll("*")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) { continue; }
      if (r.bottom > box.bottom + 0.5 || r.right > box.right + 0.5 || r.left < box.left - 0.5) {
        out.push("slide " + (i + 1) + ": " + name(el) + " runs past the slide");
        break;
      }
      const cs = getComputedStyle(el);
      const clips = cs.overflowX !== "visible" || cs.overflowY !== "visible";
      if (clips && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1)) {
        out.push("slide " + (i + 1) + ": " + name(el) + " cuts off its content");
        break;
      }
    }
  });
  return out;
}"""

# A slide is read from the back of a room or in two minutes at a desk: no small type, no wall of text, and
# the text stops before the footer.
SMALLEST_PX = 14
_HARD_TO_READ = """([smallest, maxWords]) => {
  const out = [];
  document.querySelectorAll(".slide").forEach((slide, i) => {
    const words = (slide.innerText.match(/[\\p{L}\\p{N}][^\\s]*/gu) || []).length;
    if (words > maxWords) { out.push("slide " + (i + 1) + ": " + words + " words, the deck allows " + maxWords); }
    const walker = document.createTreeWalker(slide, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const text = walker.currentNode.textContent.trim(), el = walker.currentNode.parentElement;
      if (!text || !el || el.closest("svg")) { continue; }
      const size = parseFloat(getComputedStyle(el).fontSize);
      if (size < smallest) { out.push("slide " + (i + 1) + ": «" + text.slice(0, 40) + "» is set at " + size + " px"); }
    }
    const foot = slide.querySelector(":scope > .slide-foot"), body = slide.querySelector(":scope > .slide-body");
    if (body) {
      const limit = foot ? foot.getBoundingClientRect().top : slide.getBoundingClientRect().bottom;
      const bottom = Math.max(...[...body.children].map(el => el.getBoundingClientRect().bottom));
      if (bottom > limit + 1) { out.push("slide " + (i + 1) + ": the text runs " + Math.round(bottom - limit) + " px over the footer"); }
    }
  });
  return out;
}"""


def check(pdf: bytes, slides: int, deck: Deck) -> list[str]:
    errors = []
    pages = len(PAGE.findall(pdf))
    if pages != slides:
        errors.append(f"{pages} pages, the deck has {slides} slides")
    if pages > deck.max_pages:
        errors.append(f"{pages} pages, the form of {deck.form} takes at most {deck.max_pages}")
    for width, height in {(float(w), float(h)) for w, h in MEDIABOX.findall(pdf)}:
        if abs(width / height - 16 / 9) > 0.01:
            errors.append(f"page {width:g} x {height:g} pt is not 16:9")
    if b"/FontFile" not in pdf:
        errors.append("no embedded font program")
    if re.search(rb"/BaseFont\s*/(?!(?:[A-Z]{6}\+))", pdf):
        errors.append("a font is referenced but not embedded")
    if LOCALHOST_URI.search(pdf):
        errors.append("a link in the PDF points to localhost or 127.0.0.1")
    if len(pdf) > deck.max_bytes:
        errors.append(
            f"{len(pdf)} bytes, over the {deck.max_bytes // MB} MB limit of the form of {deck.form}"
        )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--site", type=Path, default=ROOT / "_site", help="the built site")
    parser.add_argument("--deck", choices=sorted(DECKS), default="academy")
    parser.add_argument("--target", choices=("mik", "universal", "buildup", "corp"), help="Academy deck only")
    parser.add_argument("--out", type=Path, help="default: the deck's file in academy/")
    args = parser.parse_args(argv)
    deck = DECKS[args.deck]
    if args.target and args.deck != "academy":
        parser.error("--target picks the request slide of the Academy deck; the 1C decks have none")
    out = (args.out or deck.out).resolve()
    if not (args.site / deck.page).is_file():
        print(f"ERROR: {args.site}/{deck.page} not found: run python scripts/build_site.py", file=sys.stderr)
        return 1
    query = f"?target={args.target or 'mik'}" if args.deck == "academy" else ""
    with serve(args.site) as base, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720}, locale="ru-RU")
        errors: list[str] = []
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}{deck.page}{query}", wait_until="networkidle")
        page.evaluate("document.fonts.ready.then(() => document.fonts.size)")
        page.emulate_media(media="print")
        slides = page.locator(".slide").count()
        errors += page.evaluate(_CUT_OFF)
        errors += page.evaluate(_HARD_TO_READ, [SMALLEST_PX, deck.max_words])
        # No tagged outline: Chromium joins the words of a wrapped heading without a space
        # («уходитв оплату»), and the bookmarks would show the slide titles broken.
        pdf = page.pdf(width="1280px", height="720px", print_background=True, prefer_css_page_size=True)
        browser.close()
    errors += check(pdf, slides, deck)
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pdf)
    print(
        f"Wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}: {slides} slides, 16:9, "
        f"fonts embedded, nothing cut off, {len(pdf) // 1024} KB."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
