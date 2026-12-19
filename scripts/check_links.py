"""Check every relative link and anchor in the Markdown and HTML files of the repository.

A link fails when its file does not exist, when its #anchor is not a heading of the
target Markdown file (GitHub slug rules) or an id of the target HTML page, or when a page
under site/ points outside site/: GitHub Pages publishes only that folder, so such a link
would be dead on the published site. External links (http, https, mailto, tel) are not
fetched: the check runs offline.

Usage:
    python scripts/check_links.py
"""

from __future__ import annotations

import re
import sys
from functools import cache
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
# site/ holds page templates and _site/ their build: scripts/build_site.py checks both after the build.
SKIP_DIRS = {
    "site",
    "_site",
    ".git",
    ".venv",
    "var",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}
EXTERNAL = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "//")

FENCE = re.compile(r"^\s*(```|~~~)")
MD_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
MD_REF = re.compile(r"^\s*\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+\"[^\"]*\")?\s*$")
HTML_ATTR = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
HTML_ID = re.compile(r"""\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
INLINE_CODE = re.compile(r"`([^`]*)`")


def _files() -> list[Path]:
    found = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.is_file() and path.suffix in {".md", ".html"} and not any(p in SKIP_DIRS for p in rel.parts):
            found.append(path)
    return found


def github_slug(heading: str) -> str:
    """Anchor GitHub gives a Markdown heading: rendered text, lower case, punctuation dropped."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # links keep their text
    text = INLINE_CODE.sub(r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)  # inline HTML
    text = text.replace("*", "").lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


@cache
def anchors(path: Path) -> frozenset[str]:
    text = path.read_text(encoding="utf-8")
    found: set[str] = set(HTML_ID.findall(text))
    if path.suffix == ".md":
        seen: dict[str, int] = {}
        in_code = False
        for line in text.splitlines():
            if FENCE.match(line):
                in_code = not in_code
                continue
            match = None if in_code else HEADING.match(line)
            if match:
                slug = github_slug(match.group(2))
                count = seen.get(slug, 0)
                seen[slug] = count + 1
                found.add(slug if count == 0 else f"{slug}-{count}")
    return frozenset(found)


def links(path: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    in_code = False
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if path.suffix == ".md":
            if FENCE.match(line):
                in_code = not in_code
                continue
            if in_code:
                continue
            bare = INLINE_CODE.sub("", line)
            found += [(lineno, m.group(1)) for m in MD_LINK.finditer(bare)]
            found += [(lineno, m.group(1)) for m in MD_REF.finditer(bare)]
            found += [(lineno, m.group(1)) for m in HTML_ATTR.finditer(bare)]
        else:
            found += [(lineno, m.group(1)) for m in HTML_ATTR.finditer(line)]
    return found


def check(path: Path) -> list[str]:
    errors: list[str] = []
    rel = path.relative_to(ROOT).as_posix()
    site = ROOT / "site"
    for lineno, target in links(path):
        if target.startswith(EXTERNAL) or "${" in target or "{{" in target:
            continue
        address, _, anchor = target.partition("#")
        address = unquote(address.split("?", 1)[0])
        dest = (path.parent / address).resolve() if address else path
        where = f"{rel}:{lineno}: {target}"
        if address and not dest.exists():
            errors.append(f"{where} -> no such file")
            continue
        if path.is_relative_to(site) and not dest.is_relative_to(site):
            errors.append(f"{where} -> leaves site/, dead on GitHub Pages (use the GitHub URL)")
            continue
        if (
            anchor
            and dest.is_file()
            and dest.suffix in {".md", ".html"}
            and unquote(anchor) not in anchors(dest)
        ):
            errors.append(f"{where} -> no anchor #{anchor} in {dest.relative_to(ROOT).as_posix()}")
    return errors


def main() -> int:
    files = _files()
    errors = [error for path in files for error in check(path)]
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} broken links.", file=sys.stderr)
        return 1
    total = sum(len(links(path)) for path in files)
    print(f"Links check passed: {total} links in {len(files)} Markdown and HTML files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
