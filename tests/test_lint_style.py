"""The style lint catches traces of tools, debug leftovers and jargon, and leaves ordinary Russian alone."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("lint_style", ROOT / "scripts" / "lint_style.py")
assert _spec is not None and _spec.loader is not None
lint_style = importlib.util.module_from_spec(_spec)
# dataclasses look the module up in sys.modules while the class is being built.
sys.modules["lint_style"] = lint_style
_spec.loader.exec_module(lint_style)

# Assembled from parts so that this file holds no trace word itself.
VENDOR = "Cla" + "ude"


def _write(root: Path, files: dict[str, str]) -> list[str]:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return sorted(files)


def test_flags_traces_debug_emoji_latex_and_jury_jargon(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "README.md": (
                "# Проверка\n"
                f"Текст подготовил {VENDOR}.\n"
                "Стоит отметить, что это важно.\n"
                "Вход через Shadow Audit за 48 часов.\n"
                "Шаг $\\rightarrow$ шаг.\n"
                "Готово 🚀\n"
                "Лог лежит в /home/user/project.\n"
                "Решение уже внедрено на объекте.\n"
            ),
            "provero/tool.py": "def run() -> None:\n    pass  # TODO: remove\n",
        },
    )
    rules = {hit.rule for hit in lint_style.scan(tmp_path, files)}
    assert {
        "имя ИИ-ассистента",
        "фраза из чата",
        "жаргон: есть русское слово",
        "LaTeX в тексте",
        "эмодзи",
        "локальный путь",
        "утверждение без доказательства",
        "отладка",
    } <= rules


def test_ordinary_russian_and_code_pass(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "README.md": (
                "Кейсы сгенерированы стендом, реальных архивов программа не видела.\n"
                "Важные оговорки для внедрения расширения 1С.\n"
                "Уникальность номера протокола проверяет 1С.\n"
                "Флаги `--read-only` и `--network none` закрывают сеть.\n"
                "```bash\ndocker run --read-only provero audit\n```\n"
            ),
            "site/demo.html": '<div class="hitl-actions" data-hitl="x">Решает человек</div>\n',
            "site/assets/js/demo.js": 'document.querySelectorAll("[data-hitl]");\n',
        },
    )
    assert lint_style.scan(tmp_path, files) == []


def test_font_licenses_are_not_checked(tmp_path: Path) -> None:
    files = _write(tmp_path, {"site/assets/fonts/OFL.txt": "Shadow Audit и SOTA, стоит отметить.\n"})
    assert lint_style.scan(tmp_path, files) == []


def test_allowlist_needs_a_reason_right_before_each_entry(tmp_path: Path) -> None:
    good = tmp_path / "good.txt"
    good.write_text(
        "# header\n\n# reason: the speaker notes quote the banned word on purpose\nREADME.md:line\n",
        encoding="utf-8",
    )
    assert lint_style.load_allowlist(good) == [
        ("README.md", "line", "the speaker notes quote the banned word on purpose")
    ]

    for text in (
        "README.md:line\n",
        "# reason: too short\nREADME.md:line\n",
        "# reason: a reason that is long enough here\n\nREADME.md:line\n",
        "# reason: a reason that is long enough here\n/abs/path:line\n",
    ):
        bad = tmp_path / "bad.txt"
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            lint_style.load_allowlist(bad)


def test_pitch_texts_explain_technical_words_while_engineering_docs_may_use_them(tmp_path: Path) -> None:
    line = "Протокол подписан HMAC-SHA256, журнал на дереве Меркла, 50 обходов регулярных выражений.\n"
    files = _write(
        tmp_path,
        {
            "academy/2-academy-application/application-texts.md": line,
            "site/assets/js/pitch.js": 'const c1p = "Проверка в контуре заказчика, CI на каждом коммите";\n',
            "SECURITY.md": line,
        },
    )
    by_file = {(hit.path, hit.rule) for hit in lint_style.scan(tmp_path, files)}
    pitch_rule = "технический термин: напишите простыми словами"
    assert ("academy/2-academy-application/application-texts.md", pitch_rule) in by_file
    assert ("site/assets/js/pitch.js", pitch_rule) in by_file
    assert ("SECURITY.md", pitch_rule) not in by_file


def test_flags_limits_without_a_date_slogans_service_notes_and_placeholders(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "README.md": (
                "Главный риск — в команде пока один человек.\n"
                "Мы честно пишем, что пилотов пока нет.\n"
                "Переплату видно до оплаты, а не после претензии.\n"
                "Итог — подписанный протокол для 1С.\n"
            ),
            "site/pitch-1c.html": (
                "<p>Числа берутся из evidence.json, расчёт сделан кодом этой версии.</p>\n"
                "<p>Первый прогон — в коммите e4328b1, тест Макнемара p = 0,01.</p>\n"
            ),
            "site/index.html": "<p>Контактное лицо: [ФИО основателя], [телефон].</p>\n",
        },
    )
    rules = {hit.rule for hit in lint_style.scan(tmp_path, files)}
    assert {
        "граница без срока: скажите, что версия делает и что выйдет следующим",
        "лозунг вместо факта",
        "служебная пометка",
        "жаргон статистики и репозитория",
        "незаполненная пометка",
    } <= rules

    def verdicts(line: str) -> set[str]:
        _write(tmp_path, {"docs/note.md": line + "\n"})
        return {hit.rule for hit in lint_style.scan(tmp_path, ["docs/note.md"])}

    # A limit is a scope and a date, never a confession.
    for line in (
        "Продаж нет, клиентов ищем.",
        "Программа ещё не умеет читать сканы.",
        "Модуль пока не проверен на платформе 1С.",
        "Это только предположение.",
        "Увы, сканы не читаем.",
    ):
        assert verdicts(line) == {"граница без срока: скажите, что версия делает и что выйдет следующим"}, (
            line
        )
    # The Academy names the market by three English abbreviations; they follow the Russian words in brackets.
    assert verdicts("Весь рынок (TAM) — 8–20 млрд ₽ в год, Москва (SAM), цель на 2027 год (SOM).") == set()
    assert verdicts("TAM — 8–20 млрд ₽ в год.") == {"жаргон: есть русское слово"}
    # Officialese where a verb would do.
    for line in (
        "Сервис призван повысить прозрачность расчётов.",
        "Платформа способна обеспечить контроль.",
        "Это не про экономию, это про доверие.",
        "Мы проверяем не только цену, но и объём.",
        "Проверка осуществляется правилами.",
        "Программа является помощником сметчика.",
        "Работы идут в рамках пилота.",
        "Таким образом, переплата исчезает.",
        "Аудит значительно снижает потери.",
    ):
        assert verdicts(line) == {"канцелярит: скажите глаголом и примером"}, line


def test_what_the_program_says_is_read_as_well(tmp_path: Path) -> None:
    said = "Программу ещё не " + "запускали на архивах.\n"
    files = _write(
        tmp_path,
        {
            "reliability_lab/report.py": f'def text(n: int) -> str:\n    return f"""# Отчёт {{n}}\n{said}"""\n',
            "integrations/1c/module.bsl": f"// Модуль приёма протокола.\n// {said}",
            "reliability_lab/reports/REPORT.md": f"# Отчёт\n\n{said}",
            # A comment is for the developer, a test holds samples, and broken code is ruff's business.
            "provero/rules.py": f"LIMIT = 3  # {said}",
            "tests/test_text.py": f"SAMPLE = '{said.strip()}'\n",
            "provero/broken.py": f"def (:\n    '{said.strip()}'\n",
        },
    )
    hits = lint_style.scan(tmp_path, files)
    assert {(hit.path, hit.line) for hit in hits} == {
        ("reliability_lab/report.py", 3),
        ("integrations/1c/module.bsl", 2),
        ("reliability_lab/reports/REPORT.md", 3),
    }


def test_confident_scope_and_plain_words_pass(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "README.md": (
                "## Главные цифры\n"
                "Версия 0.1 читает XML, Excel и CSV; сканы — в следующей версии.\n"
                "Остановленный по ошибке честный акт задерживает деньги подрядчику.\n"
                "Демо проверяет файл прямо в браузере, см. [реестр](CLAIMS_REGISTRY.md).\n"
                "Позиции нет в смете, поэтому оплату по строке останавливаем.\n"
                "Чтение сканов выйдет во второй половине 2027 года.\n"
                "Строка предъявляет объём, который ещё не принят, а поле появляется после жребия.\n"
            ),
            "site/pitch-1c.html": "<p>Протокол с контрольным кодом HMAC-SHA256 на ключе заказчика.</p>\n",
        },
    )
    assert lint_style.scan(tmp_path, files) == []


def test_a_word_with_look_alike_letters_of_another_alphabet_is_flagged(tmp_path: Path) -> None:
    # «пpинимаю» with a Latin p, «οт» with a Greek omicron, «Теrritory» with Cyrillic Т and е, and an
    # all-capitals «ГOСТ» with a Latin O: text that only looks Russian.
    for text in ("Я пpинимаю вызов.\n", "Переход οт обзора.\n", "Карта и Теrritory.\n", "По ГOСТ 21.110.\n"):
        files = _write(tmp_path, {"docs/note.md": text})
        assert [hit.rule for hit in lint_style.scan(tmp_path, files)] == [
            "буквы разных алфавитов в одном слове"
        ]
    # Protocol fields switch alphabets at a capital letter; Latin and Russian words side by side are fine.
    files = _write(
        tmp_path,
        {"docs/note.md": "Поле ПодписьHMACSHA256 и ВызововLLMНаСмете; марка В25 и B25, формат JSON.\n"},
    )
    assert lint_style.scan(tmp_path, files) == []
