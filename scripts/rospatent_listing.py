"""Deposit materials and abstract for registering the program with Rospatent.

Writes to var/rospatent/ (git ignores var/):
- provero-deposit.pdf: the source text with a title page, A4, margins 20/20/20/25 mm, 12 pt, line
  spacing 1.5, sheets numbered through (rules of the order of Минэкономразвития № 211, п. 14 of the
  rules for documents and п. 27–29 of the rules for the application);
- provero-referat.pdf: the abstract, at most 900 characters, ending with the programming languages and
  the volume of the program in kilobytes (п. 30);
- provero-deposit.txt: the volume in bytes, the number of sheets, the commit and the SHA-256 of the files.

    python scripts/rospatent_listing.py
    python scripts/rospatent_listing.py --python-only            # without the module in the 1C language
    python scripts/rospatent_listing.py --first 30 --last 30     # fragments instead of the full text

The volume counts the files of the program as the abstract names them: provero/*.py, provero_ai/*.py,
provero_ai/*.json and, unless --python-only, integrations/1c/provero_client.bsl and
integrations/1c/provero_lot.bsl. Third-party code (the
Python standard library, onnxruntime, tokenizers, numpy, the model files) is not the author's and stays out.
Needs Playwright with Chromium (make install-site).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import math
import subprocess  # nosec B404: runs git with fixed arguments
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from provero import __version__  # noqa: E402

TITLE = "Проверо.Строй (Provero)"
# The order a reader follows: the entry points first, then the rules, then the AI module and 1C.
ORDER = [
    "provero/__init__.py",
    "provero/cli.py",
    "provero/kernel.py",
    "provero/audit.py",
    "provero/rules.py",
    "provero/order.py",
    "provero/linking.py",
    "provero/journal.py",
    "provero/figures.py",
    "provero/keys.py",
    "provero/grades.py",
    "provero/estimate.py",
    "provero/act.py",
    "provero/gge_parser.py",
    "provero/tabular_io.py",
    "provero/spreadsheet.py",
    "provero/table_layout.py",
    "provero/estimate_table.py",
    "provero/act_table.py",
    "provero/journal_table.py",
    "provero/journal_volumes.py",
    "provero/periods.py",
    "provero/unit_normalizer.py",
    "provero/onec_bridge.py",
    "provero/notary.py",
    "provero/lot.py",
    "provero/lot_page.py",
    "provero/evidence_ledger.py",
    "provero/model_matches.py",
    "provero/report_generator.py",
    "provero/page.py",
    "provero/anonymizer.py",
    "provero/masking.py",
    "provero/price_scale.py",
    "provero/camel_guard.py",
    "provero/strict_json.py",
    "provero/strict_xml.py",
    "provero/messages_ru.py",
    "provero/wdl.py",
]
BSL = (
    "integrations/1c/provero_client.bsl",
    "integrations/1c/provero_lot.bsl",
)
# 12 pt at line spacing 1.5 on A4 with margins 20/20/20/25 mm: about 64 characters and 36 lines a sheet.
WIDTH = 64
LINES_PER_SHEET = 36
REFERAT = (
    "{title}\n"
    "Программа предназначена для проверки акта о приёмке выполненных работ (форма № КС-2) до оплаты "
    "в «1С:Предприятии 8». Область применения: контроль затрат заказчика и застройщика в строительстве. "
    "Функции: сверка акта с утверждённой сметой и журналом учёта выполненных работ (форма № КС-6а); "
    "поиск лишнего объёма, завышенной цены, замены материала, ошибок в арифметике и в налоге на "
    "добавленную стоимость; расчёт переплаты; протокол проверки для «1С:Предприятия 8» и отчёт; журнал "
    "проверок с контролем целостности. Необязательный модуль на основе языковой модели предлагает "
    "позицию сметы для строки акта без шифра расценки, решение принимает пользователь. Проверка работает "
    "без сети Интернет. Тип ЭВМ: IBM PC-совместимая. Операционная система: Windows, Linux.\n"
    "Язык программирования: {languages}.\n"
    "Объём программы: {kilobytes} Кбайт."
)


def program_files(python_only: bool) -> list[Path]:
    listed = [ROOT / rel for rel in ORDER if (ROOT / rel).is_file()]
    rest = sorted(p for p in (ROOT / "provero").glob("*.py") if p.relative_to(ROOT).as_posix() not in ORDER)
    ai = sorted((ROOT / "provero_ai").glob("*.py"))
    files = listed + rest + ai
    if not python_only:
        files.extend(ROOT / rel for rel in BSL)
    return files


def volume_files(python_only: bool) -> list[Path]:
    """What the abstract's volume counts: the program files plus the AI module's own JSON settings."""
    return program_files(python_only) + sorted((ROOT / "provero_ai").glob("*.json"))


def printed_lines(files: list[Path]) -> list[str]:
    lines: list[str] = []
    for path in files:
        lines.append(f"===== {path.relative_to(ROOT).as_posix()} =====")
        for raw in path.read_text(encoding="utf-8").splitlines():
            text = raw.expandtabs(4)
            while len(text) > WIDTH:
                lines.append(text[:WIDTH])
                text = "  " + text[WIDTH:]
            lines.append(text)
    return lines


def commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, encoding="utf-8", check=False
    )  # nosec B603 B607
    return result.stdout.strip() or "—"


def uncommitted(files: list[Path]) -> list[str] | None:
    """Counted files that differ from the commit the title page names; None if git cannot tell."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", *(str(f.relative_to(ROOT)) for f in files)],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )  # nosec B603 B607
    if result.returncode != 0:
        return None
    return [line[3:] for line in result.stdout.splitlines() if line.strip()]


PAGE_CSS = (
    "@page{size:A4;margin:20mm 20mm 20mm 25mm}"
    "body{margin:0;font-family:'DejaVu Sans Mono','Courier New',monospace;font-size:12pt;line-height:1.5}"
    ".sheet{page-break-after:always;position:relative;height:257mm;overflow:hidden;display:flow-root}"
    ".sheet:last-child{page-break-after:auto}"
    "pre{margin:0;white-space:pre;font:inherit}"
    ".foot{position:absolute;bottom:0;left:0;right:0;text-align:center}"
    ".title{font-family:'DejaVu Sans',Arial,sans-serif}"
    ".title h1{font-size:16pt;margin:0 0 10mm;padding-top:40mm;text-align:center}"
    ".title p{margin:0 0 4mm}"
)


def deposit_html(
    sheets: list[tuple[int, list[str]]], total: int, author: str, frag: bool, dirty: bool = False
) -> str:
    kept = len(sheets) + 1
    title = (
        '<section class="sheet title">'
        f"<h1>{html.escape(TITLE)}</h1>"
        "<p>Программа для ЭВМ. Депонируемые материалы, идентифицирующие программу: "
        f"{'фрагменты исходного текста' if frag else 'исходный текст'}.</p>"
        f"<p>Правообладатель: {html.escape(author)}.</p>"
        f"<p>Автор: {html.escape(author)}.</p>"
        f"<p>Версия {__version__}, коммит {commit()}"
        + (" и изменения после него (просмотр, не для подачи)" if dirty else "")
        + ".</p>"
        f"<p>Листов в материалах: {kept}"
        + (
            f"; полный исходный текст — {total} листов, номера листов полного текста указаны в скобках"
            if frag
            else ""
        )
        + ".</p>"
        '<div class="foot">Лист 1</div></section>'
    )
    body = []
    for place, (number, lines) in enumerate(sheets, start=2):
        note = f" (лист {number} полного текста)" if frag else ""
        body.append(
            f'<section class="sheet"><pre>{html.escape(chr(10).join(lines))}</pre>'
            f'<div class="foot">Лист {place}{note}</div></section>'
        )
    return f"<!doctype html><html lang='ru'><head><meta charset='utf-8'><style>{PAGE_CSS}</style></head><body>{title}{''.join(body)}</body></html>"


def referat_html(text: str) -> str:
    paragraphs = "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines())
    css = (
        "@page{size:A4;margin:20mm 20mm 20mm 25mm}"
        "body{font-family:'DejaVu Sans',Arial,sans-serif;font-size:12pt;line-height:1.5;margin:0}"
        "h1{font-size:12pt;margin:0 0 6mm}p{margin:0 0 3mm}"
    )
    return f"<!doctype html><html lang='ru'><head><meta charset='utf-8'><style>{css}</style></head><body><h1>Реферат</h1>{paragraphs}</body></html>"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deposit materials and abstract for Rospatent.")
    parser.add_argument(
        "--author", default="Коньков Дмитрий Викторович", help="full name, as in the passport"
    )
    parser.add_argument("--python-only", action="store_true", help="leave out the module in the 1C language")
    parser.add_argument("--first", type=int, default=0, help="fragments: sheets from the beginning")
    parser.add_argument("--last", type=int, default=0, help="fragments: sheets from the end")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "var" / "rospatent")
    parser.add_argument(
        "--allow-uncommitted",
        action="store_true",
        help="a preview from a working copy with changes; the title page says so",
    )
    args = parser.parse_args(argv)

    files = program_files(args.python_only)
    # Every file the deposit counts, the data files of the AI module too: the volume and the text
    # must both be those of the commit on the title page.
    changed = uncommitted(volume_files(args.python_only))
    if changed is None and not args.allow_uncommitted:
        print(
            "git не ответил, совпадает ли текст программы с коммитом: депонировать такой текст нельзя.",
            file=sys.stderr,
        )
        return 1
    if changed and not args.allow_uncommitted:
        print(
            "Файлы программы изменены после коммита: депонируемый текст не совпал бы с коммитом на "
            "титульном листе. Сначала закоммитьте изменения: " + ", ".join(changed),
            file=sys.stderr,
        )
        return 1
    lines = printed_lines(files)
    pages = [lines[i : i + LINES_PER_SHEET] for i in range(0, len(lines), LINES_PER_SHEET)]
    total = len(pages)
    numbered = list(enumerate(pages, start=1))
    frag = args.first > 0 or args.last > 0
    chosen = numbered[: args.first] + numbered[max(total - args.last, args.first) :] if frag else numbered

    size = sum(p.stat().st_size for p in volume_files(args.python_only))
    kilobytes = math.ceil(size / 1024)
    languages = "Python 3.11" if args.python_only else "Python 3.11, встроенный язык «1С:Предприятие 8»"
    referat = REFERAT.format(title=TITLE, languages=languages, kilobytes=kilobytes)
    if len(referat) > 900:
        raise SystemExit(f"the abstract has {len(referat)} characters, the rules allow 900")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright  # the PDF only: the checks above need no browser

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(deposit_html(chosen, total, args.author, frag, dirty=changed != []))
        (args.out_dir / "provero-deposit.pdf").write_bytes(page.pdf(format="A4", prefer_css_page_size=True))
        page.set_content(referat_html(referat))
        (args.out_dir / "provero-referat.pdf").write_bytes(page.pdf(format="A4", prefer_css_page_size=True))
        browser.close()

    digest = hashlib.sha256()
    for path in volume_files(args.python_only):
        digest.update(path.read_bytes())
    summary = (
        f"Файлов программы: {len(volume_files(args.python_only))}; объём: {size} байт ({kilobytes} Кбайт); "
        f"листов исходного текста: {total}; в материалах с титульным: {len(chosen) + 1}; "
        f"реферат: {len(referat)} знаков; коммит {commit()}; SHA-256 файлов: {digest.hexdigest()}"
    )
    (args.out_dir / "provero-deposit.txt").write_text(summary + "\n\n" + referat + "\n", encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
