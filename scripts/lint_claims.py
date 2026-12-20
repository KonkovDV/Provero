"""Fail if a banned claim appears anywhere outside the registry that defines it.

Every text file of the repository is read: README, docs, startup and academy texts, the site,
code and configs. A deck is read from the text of its slides and speaker notes, so a phrase that
is banned in the application is banned on the slides too. A no-break space counts as a space and
case is ignored, so "Пилот проведён" and "пилот&nbsp;проведён" are both caught.

    python scripts/lint_claims.py
"""

from __future__ import annotations

import html
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The registry and the list define the phrases; this script names them.
SKIP = {"CLAIMS_REGISTRY.md", "BANNED_CLAIMS.txt", "lint_claims.py"}
SUFFIXES = {".md", ".html", ".css", ".js", ".py", ".toml", ".json", ".yml", ".yaml", ".txt", ".cff", ".pptx"}
SKIP_DIRS = {
    "_site",
    ".git",
    ".venv",
    "var",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
}
SKIP_FILES = {"package-lock.json"}
# An accuracy figure in any wording: «точность 97 %», «accuracy of 99%». Accuracy on customer archives
# has not been measured (LIMITS.md), so no text may state one; exact phrases alone would miss rewordings.
# The idea comes from the founder's Kontur (scripts/check_claims.py).
# An accuracy figure in any order and wording: «точность 98 %», «98 % точность», «достоверность 99 %»,
# «угадывает в 98 % случаев». Shares come with their n and interval from a report, never as a bare claim.
_ACCURACY_WORD = r"(?:точност\w*|достоверн\w*|безошибочн\w*|угадыва\w*|accuracy|precision|recall)"
_PERCENT = r"\d{1,3}(?:[.,]\d+)?\s?%"
ACCURACY = re.compile(
    rf"(?i)\b{_ACCURACY_WORD}\b[^.\n%]{{0,40}}?{_PERCENT}|{_PERCENT}[^.\n%\d]{{0,25}}?\b{_ACCURACY_WORD}"
)
_PARAGRAPH = re.compile(r"<a:p[ >].*?</a:p>", re.DOTALL)
_RUN = re.compile(r"<a:t(?:\s[^>]*)?>([^<]*)</a:t>")
_DECK_PART = re.compile(r"ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml")


def deck_text(path: Path) -> str:
    """Text of every slide and speaker note, one paragraph per line."""
    lines: list[str] = []
    with zipfile.ZipFile(path) as deck:
        for name in sorted(n for n in deck.namelist() if _DECK_PART.fullmatch(n)):
            xml = deck.read(name).decode("utf-8")
            lines += [html.unescape("".join(_RUN.findall(p))) for p in _PARAGRAPH.findall(xml)]
    return "\n".join(lines)


def text_of(path: Path) -> str:
    text = deck_text(path) if path.suffix == ".pptx" else path.read_text(encoding="utf-8", errors="ignore")
    return text.replace("&nbsp;", " ").replace("\u00a0", " ").replace("\u202f", " ")


def load_banned_phrases(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def surfaces(root: Path) -> list[Path]:
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in SUFFIXES or path.name in SKIP | SKIP_FILES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        found.append(path)
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    roots = [Path(a).resolve() for a in args] or [
        ROOT
    ]  # e.g. the built site: python scripts/lint_claims.py _site
    phrases = load_banned_phrases(ROOT / "BANNED_CLAIMS.txt")
    files = [path for root in roots for path in surfaces(root)]
    hits: list[str] = []
    for path in files:
        lines = text_of(path).splitlines()
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        for number, line in enumerate(lines, start=1):
            lower = line.lower()
            for phrase in phrases:
                if phrase.lower() in lower:
                    hits.append(f"{shown.as_posix()}:{number}: {phrase!r}")
            # archive/ keeps old drafts as history (CONTRIBUTING.md, rule 12); current texts may not state one.
            if "archive" not in shown.parts and (claim := ACCURACY.search(line)) is not None:
                hits.append(f"{shown.as_posix()}:{number}: accuracy figure {claim.group(0)!r}")
    if hits:
        print("Banned claims found (see BANNED_CLAIMS.txt and CLAIMS_REGISTRY.md):", file=sys.stderr)
        print("\n".join(f"  - {hit}" for hit in hits), file=sys.stderr)
        return 1
    decks = sum(1 for path in files if path.suffix == ".pptx")
    print(
        f"Claims lint passed: {len(files)} files ({decks} decks) checked against {len(phrases)} banned phrases."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
