"""Check the built site twice: its files, then what a reader meets in a browser.

    python scripts/build_site.py --out _site
    python scripts/check_site.py _site [--shots var/shots]

Files: every page carries the one CSP of the site and no inline script or style; every
asset reference has the ?v= hash of the file it names; every picture has a text and a
size; the sitemap lists the canonical pages; fonts stay small and come with their licence.

Browser (Chromium from requirements/site.lock, axe-core from scripts/package-lock.json):
the site is served under /Provero/ as GitHub Pages serves it, unknown addresses get
404.html with status 404. Every page is opened at 8 widths from a folded phone (280 px)
to a 2560 px monitor, in the light theme and, at a phone and a laptop width, in the dark
one. A page fails on a script error, a CSP violation, a request that fails or answers
400 or more; on content wider than the screen or cut off by its box; on a dead anchor, a
picture that does not load, NaN/undefined/Infinity in the text, text over a gradient
below 4.5:1, or a control smaller than 24×24 px (WCAG 2.5.8); on fonts that did not load or lack ₽ and №; and on any axe
WCAG 2.2 AA violation in either theme. The payback calculator is compared with the model
below, the theme switch must stick after a reload, and the in-browser demo must give the
verdict the kernel gave at build time (build.json), through the button and through the
two file pickers, the way a reader drives it.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import io
import json
import re
import sys
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Dialog, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE_PATH = "/Provero/"
SITE_URL = "https://konkovdv.github.io/Provero/"
WIDTHS = (280, 320, 390, 768, 1024, 1280, 1920, 2560)
DARK_WIDTHS = (390, 1280)
AXE = ROOT / "scripts" / "node_modules" / "axe-core" / "axe.min.js"
FONT_BUDGET = 110_000  # bytes of woff2 on the site
DEMO_GGE = ROOT / "examples" / "moscow_minstroy_rim_301.gge.xml"
# A KS-2 as 1C prints it (unified form), which the demo must read as the kernel does.
DEMO_FORM = ROOT / "examples" / "ks2_unified_form.csv"
# An estimate laid out by the Minstroy schema LocalEstimateBaseIndexMethod 1.09.
DEMO_LSR = ROOT / "examples" / "lsr_bim_1_09.gge"
DEMO_KS2 = ROOT / "examples" / "ks2_07_overpayment.xml"

# Payback calculator inputs: tariff (million RUB a year), payments (billion RUB a year), share found (%).
ROI_CASES = [
    (tariff, budget, rate)
    for tariff in ("4.2", "7.8")
    for budget in ("0.5", "2", "12.5", "30")
    for rate in ("0.1", "0.7", "1.5", "3")
]

_OVERFLOW = """() => {
  const doc = document.documentElement, width = doc.clientWidth;
  const extra = doc.scrollWidth - width;
  if (extra <= 0) { return null; }
  const out = [];
  const scrolls = el => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      if (getComputedStyle(p).overflowX !== "visible") { return true; }
    }
    return false;
  };
  for (const el of document.body.querySelectorAll("*")) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.right > width + 1 && !scrolls(el)) {
      const cls = typeof el.className === "string" && el.className.trim()
        ? "." + el.className.trim().split(/\\s+/).join(".") : "";
      out.push(el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + cls + " ends at " + Math.round(r.right));
      if (out.length >= 5) { break; }
    }
  }
  // Text that runs out of its box (a long hash or URL) widens the page while every box stays inside.
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node && out.length < 5; node = walker.nextNode()) {
    const box = node.parentElement;
    if (!node.textContent.trim() || getComputedStyle(box).overflowX !== "visible" || scrolls(box)) { continue; }
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (r.width > 0 && r.right > width + 1) {
      out.push("text «" + node.textContent.trim().slice(0, 32) + "» in " + node.parentElement.tagName.toLowerCase()
        + (node.parentElement.id ? "#" + node.parentElement.id : "") + " ends at " + Math.round(r.right));
    }
  }
  return "wider than the screen by " + extra + " px: " + out.join("; ");
}"""


def wait_until(page: Page, expression: str, timeout_s: float = 15.0) -> None:
    """Poll a condition from Python. page.wait_for_function polls with eval inside the page, which the
    site's CSP forbids (script-src 'self'), so it fails whenever the condition is not true at once."""
    deadline = time.monotonic() + timeout_s
    while not page.evaluate(expression):
        if time.monotonic() > deadline:
            raise TimeoutError(f"timed out after {timeout_s} s waiting for {expression}")
        page.wait_for_timeout(50)


_CLIPPED = """() => {
  const out = [];
  for (const el of document.body.querySelectorAll("*")) {
    const cs = getComputedStyle(el);
    // A visually hidden label (.sr-only: 1×1 px, clipped on purpose) is for screen readers, not cut off.
    if (cs.display === "none" || cs.visibility === "hidden" || el.clientWidth <= 1) { continue; }
    if (cs.overflowX === "auto" || cs.overflowX === "scroll") { continue; }
    const clips = cs.position === "fixed" || cs.overflowX === "hidden" || cs.overflowX === "clip";
    const extra = el.scrollWidth - el.clientWidth;
    if (clips && extra > 1) {
      const cls = typeof el.className === "string" && el.className.trim()
        ? "." + el.className.trim().split(/\\s+/).join(".") : "";
      out.push(el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + cls + " cuts off " + extra + " px");
      if (out.length >= 5) { break; }
    }
  }
  return out;
}"""

_DEAD_ANCHORS = """() => {
  const here = location.origin + location.pathname, bad = [];
  for (const a of document.querySelectorAll("a[href]")) {
    const u = new URL(a.getAttribute("href"), location.href);
    if (u.origin + u.pathname !== here || u.hash.length < 2) { continue; }
    if (!document.getElementById(decodeURIComponent(u.hash.slice(1)))) { bad.push(a.getAttribute("href")); }
  }
  return bad;
}"""

_IMAGES = """() => Promise.all(Array.from(document.images, img => {
  img.loading = "eager";
  return img.decode().then(() => null, () => img.getAttribute("src"));
})).then(bad => bad.filter(Boolean))"""

# Text a script wrote from a number that was not there; code and JSON examples are left alone.
_BAD_NUMBERS = """() => {
  const out = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement.closest("pre, code, textarea, script, style")) { continue; }
    const m = node.textContent.match(/\\b(NaN|undefined|Infinity)\\b/);
    if (m) { out.push("«" + node.textContent.trim().slice(0, 40) + "»"); }
  }
  return out.slice(0, 5);
}"""

# Controls a finger has to hit: at least 24×24 px (WCAG 2.5.8). A link inside a sentence is exempt,
# a radio button counts with its label, and a control off the screen (the skip link) is not measured.
_SMALL_TARGETS = """() => {
  const out = [];
  for (const el of document.querySelectorAll("a[href], button, input, select, summary, [role=button]")) {
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || el.closest("[hidden], [aria-hidden=true]")) { continue; }
    if (el.tagName === "A" && cs.display === "inline") { continue; }
    const target = el.closest("label") || el, r = target.getBoundingClientRect();
    if (r.width === 0 || r.height === 0 || r.bottom <= 0 || r.right <= 0) { continue; }
    if (r.width < 24 || r.height < 24) {
      const name = (el.getAttribute("aria-label") || el.textContent || el.id || el.tagName).trim().slice(0, 30);
      out.push(el.tagName.toLowerCase() + " «" + name + "» is " + Math.round(r.width) + "×" + Math.round(r.height));
    }
  }
  return out.slice(0, 8);
}"""

# Golos Text is loaded, and it has the glyphs a Russian money page needs: if it lacked one, the two
# stacks below would draw it with different fallback fonts and measure differently.
_FONTS = """async () => {
  await document.fonts.ready;
  const family = getComputedStyle(document.body).fontFamily;
  if (!family.includes("Golos Text")) { return "the page font is " + family; }
  const loaded = [...document.fonts].some(f => f.family.replace(/"/g, "") === "Golos Text" && f.status === "loaded");
  if (!loaded) { return "Golos Text did not load"; }
  const ctx = document.createElement("canvas").getContext("2d");
  const width = stack => { ctx.font = "20px " + stack; return ctx.measureText("₽№«»—").width; };
  const a = width('"Golos Text", serif'), b = width('"Golos Text", monospace');
  return Math.abs(a - b) < 0.01 ? null : "Golos Text lacks one of ₽ № « » —";
}"""

_AXE_RUN = """async () => {
  await Promise.all(document.getAnimations().map(a => a.finished.catch(() => null)));
  const result = await window.axe.run(document, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    resultTypes: ["violations"],
  });
  return result.violations.map(v => v.id + " (" + v.impact + ") ×" + v.nodes.length + ": "
    + v.nodes.slice(0, 3).map(n => n.target.join(" ")).join(" | "));
}"""

# axe cannot measure text over a gradient and leaves it as "incomplete": the hero of the home page once
# kept a white gradient in the dark theme and its heading vanished. Every gradient stop is measured here.
_GRADIENT_TEXT = """() => {
  const parse = s => (s.match(/rgba?\\([^)]+\\)/g) || []).map(c => c.match(/[\\d.]+/g).map(Number));
  const lum = ([r, g, b]) => {
    const f = v => (v /= 255) <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const out = [];
  for (const el of document.querySelectorAll("main h1, main h2, main h3, main p, main li")) {
    if (!el.textContent.trim() || !el.getClientRects().length) { continue; }
    const fg = parse(getComputedStyle(el).color)[0];
    for (let p = el; p; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const stops = cs.backgroundImage.includes("gradient") ? parse(cs.backgroundImage) : [];
      if (stops.length) {
        const worst = Math.min(...stops.filter(s => s.length < 4 || s[3] > 0.5).map(s => ratio(fg, s)));
        if (worst < 4.5) {
          out.push(el.tagName.toLowerCase() + " «" + el.textContent.trim().slice(0, 30) + "» over a gradient: " + worst.toFixed(2) + ":1");
        }
        break;
      }
      const bg = parse(cs.backgroundColor)[0];
      if (bg && (bg.length < 4 || bg[3] > 0.5)) { break; }
    }
  }
  return out.slice(0, 5);
}"""

_SET_VALUE = """([selector, value]) => {
  const el = document.querySelector(selector);
  el.value = String(value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  return el.value;
}"""


def _to_fixed(value: float, digits: int) -> str:
    """JavaScript Number.prototype.toFixed: the exact binary value, ties away from zero."""
    return str(Decimal(value).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def _ru(value: float, digits: int) -> str:
    return _to_fixed(value, digits).replace(".", ",")


def roi_model(tariff: str, budget: str, rate: str) -> dict[str, str]:
    """The payback calculator of site/assets/js/index.js, operation for operation."""
    cost, payments, share = float(tariff), float(budget), float(rate)
    found = payments * 1000 * share / 100
    months = 12 * cost / found
    threshold = cost / (payments * 1000) * 100
    nb = "\u00a0"
    return {
        "out-found": f"{_ru(found, 1)}{nb}млн{nb}₽",
        "out-price": f"{_ru(cost, 1)}{nb}млн{nb}₽",
        "out-payback": "больше года" if months > 12 else f"{_ru(months, 1)}{nb}мес.",
        "out-threshold": f"{_ru(threshold, 2)}{nb}%",
    }


# ---------- Files ----------
class _Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.inline_script = False
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        self.tags.append((tag, values))
        self._in_script = tag == "script" and "src" not in values

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            types = [a.get("type", "") for t, a in self.tags if t == "script"]
            if types and types[-1] != "application/ld+json":
                self.inline_script = True


def _digest(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix in {".css", ".js", ".svg", ".html", ".json", ".webmanifest"}:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:10]


def check_files(site: Path, info: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    pages = [*info["pages"], "404.html"]
    for name in pages:
        path = site / name
        if not path.is_file():
            problems.append(f"{name}: not built")
            continue
        text = path.read_text(encoding="utf-8")
        parser = _Tags()
        parser.feed(text)
        csp = [
            a.get("content", "")
            for t, a in parser.tags
            if t == "meta" and a.get("http-equiv") == "Content-Security-Policy"
        ]
        if name == "report.html":  # the report as the customer receives it: one file, its own policy
            if len(csp) != 1 or not csp[0].startswith("default-src 'none'"):
                problems.append(f"{name}: the report must keep its own default-src 'none' policy")
            continue
        if csp != [info["csp"]]:
            problems.append(f"{name}: the CSP differs from the site policy: {csp}")
        if re.search(r"\sstyle=", text):
            problems.append(f"{name}: an inline style attribute (the CSP blocks it)")
        if parser.inline_script:
            problems.append(f"{name}: an inline script (the CSP blocks it)")
        for tag, attrs in parser.tags:
            if (
                tag == "script"
                and attrs.get("src")
                and not attrs["src"].startswith(("assets/js/", BASE_PATH + "assets/js/"))
            ):
                problems.append(f"{name}: script from outside the site {attrs['src']}")
            if tag == "img" and not all(k in attrs for k in ("alt", "width", "height")):
                problems.append(f"{name}: picture {attrs.get('src')} without alt, width or height")
        for url, version in re.findall(
            r'"((?:https://konkovdv\.github\.io/Provero/|/Provero/)?assets/[^"?#]+)\?v=([0-9a-f]+)"', text
        ):
            rel = url.removeprefix(SITE_URL).removeprefix(BASE_PATH)
            if not (site / rel).is_file() or _digest(site / rel) != version:
                problems.append(f"{name}: {url}?v={version} is not the hash of the file")
        # A deck (pitch.html, pitch-1c.html) has no site menu; every other page marks itself in the menu.
        if (
            name not in {"404.html", *info.get("decks", ["pitch.html"])}
            and text.count('aria-current="page"') != 1
        ):
            problems.append(f"{name}: the menu must mark exactly one current page")
    sitemap = re.findall(r"<loc>([^<]+)</loc>", (site / "sitemap.xml").read_text(encoding="utf-8"))
    canonical = [SITE_URL + ("" if n == "index.html" else n) for n in info["pages"]]
    if sitemap != canonical:
        problems.append(f"sitemap.xml lists {sitemap}, the pages are {canonical}")
    fonts = list((site / "assets" / "fonts").glob("*.woff2"))
    size = sum(f.stat().st_size for f in fonts)
    if size > FONT_BUDGET:
        problems.append(f"fonts take {size} bytes, the budget is {FONT_BUDGET}")
    for family in {f.name.split("-")[0] for f in fonts}:
        if not (site / "assets" / "fonts" / f"OFL-{family}.txt").is_file():
            problems.append(f"font {family} is published without its licence")
    css = (site / "assets" / "styles.css").read_text(encoding="utf-8")
    for rule in ("prefers-reduced-motion", "@media print"):
        if rule not in css:
            problems.append(f"styles.css has no {rule} rules")
    return problems


# ---------- Browser ----------
class _Handler(SimpleHTTPRequestHandler):
    """GitHub Pages in miniature: the site lives under /Provero/, a missing page gets 404.html and 404."""

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def send_head(self):  # noqa: ANN201 - the base class leaves it untyped
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith(BASE_PATH):
            local = Path(self.translate_path("/" + path.removeprefix(BASE_PATH)))
            if local.is_dir():
                local = local / "index.html"
            if local.is_file():
                self.path = "/" + path.removeprefix(BASE_PATH) + ("index.html" if path.endswith("/") else "")
                return super().send_head()
        body = (Path(self.directory) / "404.html").read_bytes()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)


@contextmanager
def serve(directory: Path) -> Iterator[str]:
    handler = functools.partial(_Handler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}{BASE_PATH}"
    finally:
        server.shutdown()
        server.server_close()


class Checker:
    def __init__(self, browser: Browser, base: str, info: dict[str, Any]) -> None:
        self.browser = browser
        self.base = base
        self.info = info
        self.problems: list[str] = []
        self.counts = {"openings": 0, "axe": 0, "roi": 0, "demo": 0}

    def fail(self, where: str, what: str) -> None:
        message = f"{where}: {what}"
        if message not in self.problems:
            self.problems.append(message)

    def context(self, width: int = 1280, scheme: str = "light", **extra: Any) -> BrowserContext:
        return self.browser.new_context(
            viewport={"width": width, "height": 900},
            color_scheme=scheme,
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            **extra,
        )

    def open(self, context: BrowserContext, path: str) -> tuple[Page, list[str]]:
        page = context.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("requestfailed", lambda r: errors.append(f"{r.url} did not load"))
        page.on(
            "response", lambda r: errors.append(f"{r.url} answered {r.status}") if r.status >= 400 else None
        )

        def dialog(d: Dialog) -> None:
            errors.append(f"a dialog opened: {d.message}")
            d.dismiss()

        page.on("dialog", dialog)
        page.goto(self.base + ("" if path == "index.html" else path), wait_until="load")
        return page, errors

    def report(self, where: str, errors: list[str]) -> None:
        for error in errors:
            self.fail(where, error)

    def pages(self, shots: Path | None) -> None:
        for name in self.info["pages"]:
            runs = [(w, "light") for w in WIDTHS] + [(w, "dark") for w in DARK_WIDTHS]
            for width, scheme in runs:
                where = f"{name} at {width} px, {scheme}"
                context = self.context(width, scheme)
                page, errors = self.open(context, name)
                self.counts["openings"] += 1
                overflow = page.evaluate(_OVERFLOW)
                if overflow:
                    self.fail(where, overflow)
                for clipped in page.evaluate(_CLIPPED):
                    self.fail(where, clipped)
                for text in page.evaluate(_BAD_NUMBERS):
                    self.fail(where, f"the text shows a broken number: {text}")
                for small in page.evaluate(_SMALL_TARGETS):
                    self.fail(where, f"control smaller than 24×24 px: {small}")
                if width == 1280:
                    for text in page.evaluate(_GRADIENT_TEXT):
                        self.fail(where, text)
                if width == 1280 and scheme == "light":
                    for anchor in page.evaluate(_DEAD_ANCHORS):
                        self.fail(name, f"link {anchor} points to an anchor the page does not have")
                    for src in page.evaluate(_IMAGES):
                        self.fail(name, f"picture {src} does not load")
                    if name != "report.html":
                        font = page.evaluate(_FONTS)
                        if font:
                            self.fail(name, font)
                if shots is not None:
                    page.screenshot(
                        path=str(shots / f"{name.removesuffix('.html')}-{width}-{scheme}.png"), full_page=True
                    )
                self.report(where, errors)
                context.close()

    def not_found(self) -> None:
        context = self.context()
        page = context.new_page()
        errors: list[str] = []
        # The browser logs the 404 of the page itself as an error; any other error still counts.
        page.on(
            "console",
            lambda m: errors.append(m.text) if m.type == "error" and "status of 404" not in m.text else None,
        )
        page.on("requestfailed", lambda r: errors.append(f"{r.url} did not load"))
        response = page.goto(self.base + "nichego-net/deeper", wait_until="load")
        if response is None or response.status != 404:
            self.fail("404", f"a missing page answers {response.status if response else None}, not 404")
        # The build glues short words to the next one with a no-break space; compare the words.
        if " ".join((page.text_content("h1") or "").split()) != "Страница не найдена":
            self.fail("404", "a missing page does not show the 404 page")
        self.report("404 at a nested address", errors)
        context.close()

    def axe(self) -> None:
        if not AXE.is_file():
            self.fail("axe", f"{AXE} is missing: run `npm ci --prefix scripts`")
            return
        source = AXE.read_text(encoding="utf-8")
        for scheme in ("light", "dark"):
            context = self.context(1280, scheme, reduced_motion="reduce")
            for name in self.info["pages"]:
                page, errors = self.open(context, name)
                page.evaluate(source)  # DevTools evaluation: the page keeps its CSP
                for violation in page.evaluate(_AXE_RUN):
                    self.fail(f"axe {scheme} {name}", violation)
                self.counts["axe"] += 1
                self.report(f"axe {scheme} {name}", errors)
                page.close()
            context.close()

    def roi_and_theme(self) -> None:
        context = self.context()
        page, errors = self.open(context, "index.html")
        for tariff, budget, rate in ROI_CASES:
            page.check(f"input[name='tariff'][value='{tariff}']")
            budget = page.evaluate(_SET_VALUE, ["#in-budget", budget])
            rate = page.evaluate(_SET_VALUE, ["#in-rate", rate])
            self.counts["roi"] += 1
            for out_id, want in roi_model(tariff, budget, rate).items():
                got = page.text_content(f"#{out_id}")
                if got != want:
                    self.fail(
                        "index.html calculator",
                        f"#{out_id} shows {got!r}, expected {want!r} for {tariff}, {budget}, {rate}",
                    )
        before = page.get_attribute("html", "data-theme")
        page.click("[data-theme-toggle]")
        after = page.get_attribute("html", "data-theme")
        if {before, after} != {"light", "dark"}:
            self.fail("theme", f"the switch goes from {before!r} to {after!r}")
        if page.get_attribute("[data-theme-toggle]", "aria-pressed") != (
            "true" if after == "dark" else "false"
        ):
            self.fail("theme", "aria-pressed does not follow the theme")
        page.goto(self.base + "pilot.html", wait_until="load")
        if page.get_attribute("html", "data-theme") != after:
            self.fail("theme", "the chosen theme is lost on the next page")
        self.report("index.html calculator and theme", errors)
        context.close()

    def demo_result(self, page: Page, where: str) -> None:
        self.counts["demo"] += 1
        wait_until(page, "document.getElementById('c1-1c-preview').textContent.length > 0")
        protocol = json.loads(page.text_content("#c1-1c-preview") or "{}")
        for key, want in self.info["demo"].items():
            if protocol.get(key) != want:
                self.fail(where, f"{key} = {protocol.get(key)!r}, the kernel gave {want!r} at build time")
        tile = (page.text_content("#c1-val-overpay") or "").replace("\u202f", "\u00a0").replace(" ", "\u00a0")
        want_tile = self.info["demo_total"].replace(" ", "\u00a0")
        if tile != want_tile:
            self.fail(where, f"the overpayment tile shows {tile!r}, expected {want_tile!r}")

    def demo(self) -> None:
        context = self.context()
        page, errors = self.open(context, "demo.html")
        page.click("#run-case1")
        self.demo_result(page, "demo.html, the button")
        self.report("demo.html, the button", errors)
        context.close()

        context = self.context()
        page, errors = self.open(context, "demo.html")
        page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
        page.set_input_files("#upload-gge", str(DEMO_GGE))
        wait_until(page, "document.getElementById('upload-status').textContent.includes('смета')")
        page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
        page.set_input_files("#upload-ks2", str(DEMO_KS2))
        wait_until(page, "document.getElementById('upload-status').textContent.includes('КС-2')")
        self.demo_result(page, "demo.html, the file pickers")
        self.report("demo.html, the file pickers", errors)
        context.close()

        # The same form saved by 1C on Windows: windows-1251, CRLF, a header block, a split header.
        context = self.context()
        page, errors = self.open(context, "demo.html")
        with tempfile.TemporaryDirectory() as tmp:
            form = Path(tmp) / "act_7.csv"
            form.write_bytes(DEMO_FORM.read_text(encoding="utf-8").replace("\n", "\r\n").encode("cp1251"))
            page.set_input_files("#upload-ks2", str(form))
            wait_until(page, "document.getElementById('upload-status').textContent.length > 0")
        act = page.input_value("#in-ks2")
        wants = (
            'actId="7"',
            'date="2026-01-31"',
            'vatTotal="943088.28"',
            'actTotal="4286764.90"',
            'actTotalWithVat="5229853.18"',
            'section="2"',
            "бетон В25",
        )
        for want in wants:
            if want not in act:
                self.fail("demo.html, a 1C form", f"the act read in the browser lacks {want}")
        if act.count("<Line ") != 4:
            self.fail("demo.html, a 1C form", f"{act.count('<Line ')} work lines read, the form has 4")
        self.counts["demo"] += 1
        self.report("demo.html, a 1C form", errors)
        context.close()

        # The 1C form against an estimate in the Minstroy schema: codes with and without a space,
        # «м3» against «100 м3», sections; the browser must agree with the kernel that it is clean.
        context = self.context()
        page, errors = self.open(context, "demo.html")
        page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
        page.set_input_files("#upload-gge", str(DEMO_LSR))
        wait_until(page, "document.getElementById('upload-status').textContent.includes('смета')")
        with tempfile.TemporaryDirectory() as tmp:
            form = Path(tmp) / "act_7.csv"
            form.write_bytes(DEMO_FORM.read_text(encoding="utf-8").replace("\n", "\r\n").encode("cp1251"))
            page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
            page.set_input_files("#upload-ks2", str(form))
            wait_until(page, "document.getElementById('c1-1c-preview').textContent.length > 0")
        protocol = json.loads(page.text_content("#c1-1c-preview") or "{}")
        if protocol.get("ВнутреннийВердикт") != "VERIFIED":
            self.fail(
                "demo.html, the Minstroy schema",
                f"verdict {protocol.get('ВнутреннийВердикт')!r}, the kernel says VERIFIED",
            )
        self.counts["demo"] += 1
        self.report("demo.html, the Minstroy schema", errors)
        context.close()

        # The same form with «Итого» a million above its lines: payment follows «Итого», so the browser,
        # like the kernel, stops it with every line in order.
        context = self.context()
        page, errors = self.open(context, "demo.html")
        page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
        page.set_input_files("#upload-gge", str(DEMO_LSR))
        wait_until(page, "document.getElementById('upload-status').textContent.includes('смета')")
        with tempfile.TemporaryDirectory() as tmp:
            form = Path(tmp) / "act_7.csv"
            text = DEMO_FORM.read_text(encoding="utf-8").replace(
                ";;Итого;;;;;4 286 764,90", ";;Итого;;;;;5 286 764,90"
            )
            form.write_bytes(text.replace("\n", "\r\n").encode("cp1251"))
            page.evaluate("document.getElementById('c1-1c-preview').textContent = ''")
            page.set_input_files("#upload-ks2", str(form))
            wait_until(page, "document.getElementById('c1-1c-preview').textContent.length > 0")
        protocol = json.loads(page.text_content("#c1-1c-preview") or "{}")
        found = sorted({str(f.get("ТипНарушения")) for f in protocol.get("СтрокиРасхождений", [])})
        if protocol.get("ВнутреннийВердикт") != "BLOCKED_OVERPAYMENT" or found != ["ACT_TOTAL_MISMATCH"]:
            self.fail(
                "demo.html, an inflated act total",
                f"verdict {protocol.get('ВнутреннийВердикт')!r} with {found}, the kernel stops it for the total",
            )
        self.counts["demo"] += 1
        self.report("demo.html, an inflated act total", errors)
        context.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("site", type=Path, help="the built site (python scripts/build_site.py --out _site)")
    parser.add_argument("--shots", type=Path, help="save a full-page screenshot of every opening")
    args = parser.parse_args(argv)
    site = args.site.resolve()
    info = json.loads((site / "build.json").read_text(encoding="utf-8"))
    problems = check_files(site, info)
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    with serve(site) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        checker = Checker(browser, base, info)
        checker.pages(args.shots)
        checker.not_found()
        checker.axe()
        checker.roi_and_theme()
        checker.demo()
        browser.close()
    problems += checker.problems
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    c = checker.counts
    summary = (
        f"{len(info['pages'])} pages, {c['openings']} openings at {len(WIDTHS)} widths and 2 themes, "
        f"{c['axe']} axe passes, {c['roi']} calculator cases, {c['demo']} demo runs"
    )
    if problems:
        print(f"Site check failed: {len(problems)} problems; {summary}.", file=sys.stderr)
        return 1
    print(f"Site check passed: {summary}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
