"""Check the character counts of the application texts against the texts themselves.

Two files hold one block per form field: the Academy of Innovators application
(academy/2-academy-application/application-texts.md) and the form of «1С / AI StartUP Challenge»
(academy/3-other-programs/1c-ai-challenge/form-answers.md):

    ## 2. Описание проекта

    _1 692 знака с пробелами_

    Text of the field...

The declared number must equal the real one, counted as the form counts it: characters
with spaces, each line break between paragraphs counts as one character. A line that starts
with «>» is a note to the applicant, not text for the form, and is not counted. A field where
the applicant picks from a list, ticks a box or uploads a file says so instead of a count
(«_выбор из списка_», «_несколько вариантов из списка_», «_отметка_», «_файл_»), and so does a
field this applicant leaves empty («_не заполняется_»). A block over LIMIT characters fails:
2 000 is our guard, not a limit either programme has published, so check the real form before
submitting. Places marked [like this] are notes to replace with facts; they are listed, not
failed, because only the applicant can fill them in.

Usage:
    python scripts/check_application.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = [
    ROOT / "academy" / "2-academy-application" / "application-texts.md",
    ROOT / "academy" / "3-other-programs" / "1c-ai-challenge" / "form-answers.md",
]
LIMIT = 2000

BLOCK = re.compile(r"^## (.+)$", re.MULTILINE)
COUNT = re.compile(r"^_([\d\s\u00a0\u202f]+) знак(?:|а|ов) с пробелами_\s*$", re.MULTILINE)
UNCOUNTED = re.compile(
    r"^_(выбор из списка|несколько вариантов из списка|отметка|файл|не заполняется)_\s*$", re.MULTILINE
)
NOTE = re.compile(r"\[[^\]\n]{3,}\](?!\()")


def form_text(body: str) -> str:
    """What goes into the form: the block without the notes to the applicant."""
    return "\n".join(line for line in body.splitlines() if not line.lstrip().startswith(">"))


def form_length(body: str) -> int:
    """Characters as a form field counts them: paragraphs joined by one line break."""
    return len("\n".join(line.strip() for line in body.strip().splitlines() if line.strip()))


def check_file(path: Path) -> tuple[list[str], list[str], int]:
    rel = path.relative_to(ROOT).as_posix()
    if not path.exists():
        return [f"{rel} not found"], [], 0
    text = path.read_text(encoding="utf-8")
    heads = list(BLOCK.finditer(text))
    errors: list[str] = []
    notes: list[str] = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        section = text[head.end() : end]
        title = f"{rel}: «{head.group(1).strip()}»"
        count = COUNT.search(section)
        marker = count or UNCOUNTED.search(section)
        if marker is None:
            errors.append(f"{title}: no line «_N знаков с пробелами_» or «_выбор из списка_»")
            continue
        body = form_text(section[marker.end() :])
        if count is not None:
            declared = int(re.sub(r"\D", "", count.group(1)))
            actual = form_length(body)
            if declared != actual:
                errors.append(f"{title}: {declared} declared, {actual} counted")
            if actual > LIMIT:
                errors.append(f"{title}: {actual} characters, over the {LIMIT} guard")
        elif marker.group(1) != "не заполняется" and not body.strip():
            errors.append(f"{title}: says what to pick, but not which option")
        notes += [f"{title}: {note}" for note in NOTE.findall(body)]
    if not heads:
        errors.append(f"{rel}: no «## » blocks found")
    return errors, notes, len(heads)


def main() -> int:
    errors: list[str] = []
    notes: list[str] = []
    blocks = 0
    for path in TEXTS:
        file_errors, file_notes, file_blocks = check_file(path)
        errors += file_errors
        notes += file_notes
        blocks += file_blocks
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    print(
        f"Application texts check passed: {blocks} blocks in {len(TEXTS)} files, every character count matches."
    )
    if notes:
        print(f"{len(notes)} notes to replace with facts before submitting:")
        for note in notes:
            print(f"  - {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
