"""Lint active project surfaces against BANNED_CLAIMS.txt (KonkovDV CI standard).

Prevents overstated or outdated marketing claims from re-entering active
investor, jury, landing-page, and README surfaces.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ACTIVE_SURFACES = [
    "README.md",
    "README.en.md",
    "CLAIMS_REGISTRY.md",
    "LIMITS.md",
    "SECURITY.md",
    "startup/01_startup_one_pager.md",
    "startup/02_ai_cohort11_application.md",
    "startup/03_pitch_deck_12_slides.md",
    "startup/04_pitch_script_and_qa.md",
    "startup/06_vc_data_room_and_investor_prep.md",
    "startup/09_jury_scoring_mastery_and_demo_spec.md",
    "site/index.html",
    "site/demo.html",
    "site/pitch.html",
]


def load_banned_phrases(path: Path) -> list[str]:
    phrases: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        cleaned = raw.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        phrases.append(cleaned)
    return phrases


def main() -> int:
    banned_path = ROOT / "BANNED_CLAIMS.txt"
    phrases = load_banned_phrases(banned_path)
    violations: list[str] = []

    for rel in ACTIVE_SURFACES:
        p = ROOT / rel
        if not p.exists():
            violations.append(f"Missing active surface: {rel}")
            continue
        lines = p.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines, start=1):
            lower = line.lower()
            for phrase in phrases:
                if phrase.lower() in lower:
                    violations.append(f"{rel}:{idx}: banned claim {phrase!r}")

    if violations:
        print("BANNED CLAIMS AUDIT FAILED:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    print(
        f"Claims lint passed: {len(ACTIVE_SURFACES)} active surfaces checked against "
        f"{len(phrases)} banned phrases."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
