"""`import provero` loads nothing but a table, and every module and public name is still reachable."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _fresh(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-S", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r})\n{code}"],
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def test_a_bare_import_loads_no_module_and_reaches_every_one() -> None:
    code = (
        "import provero\n"
        "print(sorted(m for m in sys.modules if m.startswith('provero.')))\n"
        "print(provero.gge_parser.audit_construction_package is provero.audit_construction_package)\n"
        "print(provero.unit_normalizer.parse_unit('100 м3').scale_to_base)"
    )
    assert _fresh(code).splitlines() == ["[]", "True", "100"]


def test_dir_shows_what_the_package_offers() -> None:
    import provero

    names = dir(provero)
    assert {"gge_parser", "audit_construction_package", "__version__"} <= set(names)
    assert not {"importlib", "Any", "TYPE_CHECKING"} & set(names)
    assert set(provero.__all__) <= set(names)


def test_every_module_of_the_package_is_listed() -> None:
    import provero

    on_disk = {p.stem for p in (ROOT / "provero").glob("*.py")} - {"__init__"}
    assert provero._SUBMODULES == on_disk
