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


def test_archive_is_not_checked(tmp_path: Path) -> None:
    files = _write(tmp_path, {"archive/docs/01.md": "Shadow Audit и SOTA, стоит отметить.\n"})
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
