"""Stop a commit from publishing what is under NDA.

The repository is public. Names of companies, people and objects from interviews, letters of intent and
pilot archives go into `nda/patterns.txt`: one per line, `#` starts a comment. The folder is ignored
by git (`.gitignore`), so the list itself is never published. This check reads every tracked file
and fails if one contains a listed name; it prints the file and the line number, never the name.

    python scripts/check_nda.py      # skipped, with a note, when there is no nda/patterns.txt

The idea comes from the founder's AeroBIM (scripts/scan_nda_gate_patterns.py); this file is new code.
"""

from __future__ import annotations

import subprocess  # nosec B404 - runs `git ls-files` with a fixed argument list
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = ROOT / "nda" / "patterns.txt"


# Latin letters that look like Cyrillic ones: «OOO Ромашка» typed with a Latin O is the same name.
_LOOKALIKES = str.maketrans("aceopxykmthb", "асеорхукмтнв")


def fold(text: str) -> str:
    """Text as names are compared: case folded, «ё» as «е», Latin look-alikes as Cyrillic, one space."""
    return " ".join(text.casefold().replace("ё", "е").translate(_LOOKALIKES).split())


def load_patterns(path: Path) -> list[str]:
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [fold(line) for line in lines if len(line) >= 3]


def tracked_files() -> list[Path]:
    out = subprocess.run(  # nosec B603 B607 - fixed command, no shell
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode("utf-8")
    return [ROOT / name for name in out.split("\0") if name]


def leaks(patterns: list[str], files: list[Path]) -> list[str]:
    found = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary files: decks are built from the site, which is text and is checked
        for number, line in enumerate(text.splitlines(), start=1):
            folded = fold(line)
            if any(p in folded for p in patterns):
                found.append(f"{path.relative_to(ROOT)}:{number}")
    return found


def main() -> int:
    if not PATTERNS.exists():
        print("NDA check skipped: no nda/patterns.txt in this working copy.")
        return 0
    patterns = load_patterns(PATTERNS)
    found = leaks(patterns, tracked_files())
    for where in found:
        print(f"ERROR: {where}: a name from nda/patterns.txt is in a tracked file")
    if found:
        return 1
    print(f"NDA check passed: {len(patterns)} names, none in tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
