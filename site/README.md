# site/: templates of the GitHub Pages site

The files here are not published as they are. `scripts/build_site.py` turns them into `_site/`,
and `scripts/check_site.py` opens `_site/` in a browser before the Pages workflow deploys it.

```bash
make site          # Pyodide from scripts/package-lock.json, then python scripts/build_site.py --out _site
make install-site  # Chromium (requirements/site.lock) and axe-core (scripts/package-lock.json) for the check
make site-check    # banned phrases on the built pages, then the browser check
```

## How a page is written

A page template starts with a header and holds only what goes inside `<main>`:

```html
<!--page
title: Аудит архива за 48 часов — Проверо.Строй
description: One or two sentences for search engines and link previews.
styles: demo.css      (optional, besides styles.css)
scripts: demo.js      (optional, besides site.js)
layout: deck          (optional: no site header and footer, own stylesheet only)
jsonld: yes           (home page only)
robots: noindex       (404 only)
-->
```

The build adds the same head to every page (the CSP, canonical, Open Graph, icons, font preload, the
theme script), the header menu with the current page marked, and the footer. `build.json` names the commit the
site was built from. One CSP serves every page but the demo, whose policy also lets WebAssembly run.

A page outside the menu, such as `pitch-1c.html` (the deck for «1С / AI StartUP Challenge»), goes
into `UNLISTED` in `scripts/build_site.py`: it is built, put in the sitemap and checked in the
browser like the pages of the menu.

## The decks

- The three decks share `deck.css` and `pitch.js`; the ones that are read rather than shown add the class `deck-read`.
- The title of a slide states its conclusion, and the picture under it is the evidence. A chart has a title of its
  own that says what it shows.
- On a phone (600 px and narrower) the slides stand one under another. The build gives every table cell the name of
  its column (`data-label`), and a drawing that is too wide has a `phone-only` twin.
- `make deck` prints the four PDFs. `scripts/export_pitch_pdf.py` refuses a deck when a line is smaller than 14 px, a
  slide carries too many words, or the text runs over the footer.

## The demo page runs the program

`demo.html` has no rules of its own in JavaScript. `assets/js/demo.js` loads Pyodide (CPython for
WebAssembly) and `assets/program.zip`, closes the network with a second CSP, and hands the visitor's
choice to `demo.py`, which calls `provero audit` and lays the report out in the look of the site. The
build packs the archive from `provero/`, `demo.py` and the examples of the ready packages, and writes the
answer to the first package into the page, so it reads without JavaScript too.

- A new package: an entry in `PACKAGES` of `demo.py`, a radio card in `demo.html`, a case in `tests/test_site_demo.py`.
- A new version of Pyodide: `scripts/package.json`, `npm install --prefix scripts --ignore-scripts`, then the
  version in `pyodide/LICENSES.txt` and in `NOTICE.md`; a test compares the three.

## The lot page is worked out by the program

On `lot.html` the visitor is the contractor: he marks the works he overstated and the way the customer
chooses what to measure. `lot.py` builds every answer when the site is built, with `provero/lot.py` for
the chances and the draws and with `cbr_rates_2026.csv`, the rates the Bank of Russia set on each of the
240 days, for the calendar. `assets/js/lot.js` only shows the answer asked for: it has no arithmetic to
fall behind the program. `scripts/check_site.py` plays all 48 combinations and compares them with `lot.py`.

- The rates of another year: the three files of `XML_dynamic.asp` (R01235, R01239, R01375) joined into
  `date;USD;EUR;CNY`, four decimals. `tests/test_site_lot.py` compares the last day with the worked example of
  `docs/LOT.md`.

## Numbers are placeholders

Never type a number that the code can produce. Write `{{tests}} {{tests_word}}`,
`{{lab_cases}}`, `{{lab_p95}}`, `{{demo_confirmed}}` and so on; `values()` in
`scripts/build_site.py` lists them all, and an unknown placeholder stops the build.
`report.html` and `protocol-demo.json` are produced by the kernel of the commit at build time.

## Rules the checks enforce

- No inline `<script>` or `style=""`: the CSP forbids them. Scripts go to `assets/js/`, styles to `assets/*.css`.
- Colours come from the variables in `styles.css` (`--ink`, `--muted`, `--accent-text`, `--panel`…), so both themes
  stay readable; axe-core checks WCAG 2.2 AA in the light and the dark theme.
- Every control is at least 24×24 px; every picture has `alt`, `width` and `height`.
- Links to repository files use `{{repo}}/blob/main/…`; the build checks that the file exists.
- `assets/og.jpg` and the icons are made by `scripts/make_site_images.py`; the fonts are Golos Text (OFL, licence next to them).
