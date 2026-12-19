"""Check the character counts of the application texts against the texts themselves.

academy/2-academy-application/application-texts.md holds one block per form field:

    ## 2. Описание проекта

    _1 692 знака с пробелами_

    Text of the field...

The declared number must equal the real one, counted as the form counts it: characters
with spaces, each line break between paragraphs counts as one character. A block over
LIMIT characters fails: 2 000 is our guard, not a limit the Academy has published, so
check the real form before submitting. Places marked [like this] are notes to replace
with facts; they are listed, not failed, because only the applicant can fill them in.

Usage:
    python scripts/check_application.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "academy" / "2-academy-application" / "application-texts.md"
LIMIT = 2000

BLOCK = re.compile(r"^## (.+)$", re.MULTILINE)
COUNT = re.compile(r"^_([\d\s\u00a0\u202f]+) знак(?:|а|ов) с пробелами_\s*$", re.MULTILINE)
NOTE = re.compile(r"\[[^\]\n]{3,}\](?!\()")


def form_length(body: str) -> int:
    """Characters as a form field counts them: paragraphs joined by one line break."""
    return len("\n".join(line.strip() for line in body.strip().splitlines() if line.strip()))


def main() -> int:
    if not TEXTS.exists():
        print(f"ERROR: {TEXTS.relative_to(ROOT)} not found", file=sys.stderr)
        return 1
    text = TEXTS.read_text(encoding="utf-8")
    heads = list(BLOCK.finditer(text))
    errors: list[str] = []
    notes: list[str] = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        section = text[head.end() : end]
        title = head.group(1).strip()
        count = COUNT.search(section)
        if count is None:
            errors.append(f"«{title}»: no line «_N знаков с пробелами_»")
            continue
        declared = int(re.sub(r"\D", "", count.group(1)))
        body = section[count.end() :]
        actual = form_length(body)
        if declared != actual:
            errors.append(f"«{title}»: {declared} declared, {actual} counted")
        if actual > LIMIT:
            errors.append(f"«{title}»: {actual} characters, over the {LIMIT} guard")
        notes += [f"«{title}»: {note}" for note in NOTE.findall(body)]
    if not heads:
        errors.append("no «## » blocks found")
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"Application texts check passed: {len(heads)} blocks, every character count matches.")
    if notes:
        print(f"{len(notes)} notes to replace with facts before submitting:")
        for note in notes:
            print(f"  - {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
