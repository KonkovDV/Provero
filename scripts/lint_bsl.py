"""Check the modules for 1C with BSL Language Server, the open analyser of 1C code, on its own settings.

The analyser knows the development standards that 1C publishes: the layout of a module, the description of
an exported method, how complex a function may be, what the platform forgives and a reader does not. One
remark fails the check. A module with known defects goes through together with ours: should the analyser
stop seeing them, the check says so instead of reporting a clean result.

The analyser (LGPL, https://github.com/1c-syntax/bsl-language-server) is a development tool and is not
shipped. Its version is pinned by the SHA-256 of the jar, compared before the jar is run. It needs Java 21.

Usage:
    python scripts/lint_bsl.py               # downloads the jar to var/bsl-language-server/ once
    python scripts/lint_bsl.py --jar <file>  # a jar that is there already, such as the cache of the CI
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import subprocess  # nosec B404 - runs Java with a fixed argument list
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MODULES = ROOT / "integrations" / "1c"
VERSION = "1.0.7"
SHA256 = "0ccb93c920b25ba0fff1e57f1cdc37771ab6ed510fbe854376980cdc13c1e688"
JAR = f"bsl-language-server-{VERSION}-exec.jar"
AT_MAVEN = f"maven2/io/github/1c-syntax/bsl-language-server/{VERSION}/{JAR}"
SOURCES = (
    f"https://repo1.maven.org/{AT_MAVEN}",
    f"https://maven-central.storage-download.googleapis.com/{AT_MAVEN}",
)
ROUNDS = 3
PAUSE_SECONDS = 15

# What the analyser must see in any run: a variable nobody reads and an empty branch.
CONTROL = "control_with_defects.bsl"
CONTROL_TEXT = """Процедура Проба(Значение)

	Лишняя = 1;
	Если Значение = 7 Тогда
	КонецЕсли;

КонецПроцедуры
"""
CONTROL_CODES = {"UnusedLocalVariable", "EmptyCodeBlock"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _download(jar: Path) -> Path:
    """The pinned jar, taken from the first source that gives exactly those bytes."""
    if jar.is_file():
        return jar
    jar.parent.mkdir(parents=True, exist_ok=True)
    part = jar.with_suffix(".part")
    for attempt, source in enumerate(SOURCES * ROUNDS):
        if attempt and attempt % len(SOURCES) == 0:
            time.sleep(PAUSE_SECONDS)
        print(f"Downloading {source}", flush=True)
        try:
            with urllib.request.urlopen(source, timeout=120) as answer, part.open("wb") as out:  # nosec B310
                shutil.copyfileobj(answer, out)
        except (OSError, http.client.HTTPException) as exc:
            print(f"  failed: {exc}")
            continue
        if _sha256(part) == SHA256:
            return part.replace(jar)
        print("  other bytes came: the SHA-256 differs")
    raise SystemExit("The analyser could not be downloaded: give it with --jar")


def _java() -> str:
    """The Java of the machine; a GitHub runner names its Java 21 in a variable of its own."""
    home = os.environ.get("JAVA_HOME_21_X64") or os.environ.get("JAVA_HOME")
    for java in (Path(home) / "bin" / "java" if home else None, shutil.which("java")):
        if java and Path(java).is_file():
            return str(java)
    raise SystemExit("Java 21 or newer is needed to run BSL Language Server")


def _remarks(jar: Path) -> dict[str, list[dict[str, Any]]]:
    """The remarks of the analyser by the name of the module."""
    with tempfile.TemporaryDirectory() as folder:
        source, out = Path(folder) / "src", Path(folder) / "out"
        source.mkdir()
        out.mkdir()  # the analyser writes its report only into a folder that exists
        for module in sorted(MODULES.glob("*.bsl")):
            shutil.copyfile(module, source / module.name)
        (source / CONTROL).write_text(CONTROL_TEXT, encoding="utf-8")
        run = subprocess.run(  # nosec B603
            [_java(), "-jar", str(jar), "analyze", "-s", str(source), "-o", str(out), "-r", "json"],
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            check=False,
        )
        report = out / "bsl-json.json"
        if not report.is_file():
            raise SystemExit(
                f"The analyser wrote no report (exit {run.returncode}):\n{run.stdout}{run.stderr}"
            )
        found = json.loads(report.read_text(encoding="utf-8"))["fileinfos"]
    return {item["path"].rsplit("/", 1)[-1]: item["diagnostics"] for item in found}


def _code(remark: dict[str, Any]) -> str:
    code = remark["code"]
    return str(code if isinstance(code, str) else code.get("left"))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--jar", type=Path, help="the jar of the analyser, if it is there already")
    jar = parser.parse_args().jar or _download(ROOT / "var" / "bsl-language-server" / JAR)
    if _sha256(jar) != SHA256:
        print(f"{jar} is not BSL Language Server {VERSION}: its SHA-256 differs from the pinned one")
        return 1
    found = _remarks(jar.resolve())
    if not {_code(remark) for remark in found.pop(CONTROL, [])} >= CONTROL_CODES:
        print("BSL Language Server does not see the defects of the control module: its answer means nothing")
        return 1
    names = {module.name for module in MODULES.glob("*.bsl")}
    if not names or found.keys() != names:
        print(f"BSL Language Server read {sorted(found)}, the folder holds {sorted(names)}")
        return 1
    total = 0
    for name in sorted(names):
        for remark in sorted(found[name], key=lambda item: item["range"]["start"]["line"]):
            total += 1
            line = remark["range"]["start"]["line"] + 1
            print(f"integrations/1c/{name}:{line}: {_code(remark)}: {remark['message']}")
    print(f"BSL Language Server {VERSION}, default settings: {len(names)} modules, {total} remarks")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
