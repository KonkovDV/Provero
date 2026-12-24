"""The two sheets of «Проверо.Жребий» that people print: the list, and the order to measure.

The JSON file is what both sides keep and check; a sheet shows the same file to the engineer and to the
contractor. Like the report, it loads nothing and holds every text of a document as text (provero/page.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from provero.lot import WHOLE, chances_of
from provero.messages_ru import measure
from provero.page import (
    Block,
    Code,
    Column,
    Figure,
    Html,
    Items,
    Note,
    Page,
    Section,
    Summary,
    Table,
    Text,
    ru_day,
    rub,
)

MADE_NOTE = "Лист собрала программа «Проверо.Строй» без обращений к нейросети и без отправки файлов в сеть."
FOUND = [
    "Измеренный объём сравните с предъявленным с начала работ, а не с последним актом.",
    "Объёмы всех выбранных позиций сошлись: акт можно оплатить, остальное измерять не нужно.",
    (
        "Хотя бы одна завышена: измерьте всё, что предъявлено по договору, лишнее снимите сторно-актом "
        "(команда audit проверит и его), взыщите штраф, а следующие акты принимайте по обмеру целиком."
    ),
    "На этих правилах держится расчёт предела потерь, поэтому их записывают в договор.",
]


def _share(parts: int) -> str:
    """A chance as a person reads it: 31,5 %."""
    return "меньше 0,1 %" if 0 < parts < WHOLE // 1000 else f"{100 * parts / WHOLE:.1f} %".replace(".", ",")


def _volume(row: Mapping[str, Any], name: str) -> str:
    return f"{row[name].replace('.', ',')} {measure(row['Единица'])}".rstrip()


def _place(row: Mapping[str, Any]) -> Text:
    number = row["НомерПоСмете"]
    return (Code(row["КодСметы"]), f", № {number}") if number else (Code(row["КодСметы"]),)


def _figures(the_list: Mapping[str, Any], chances: list[int]) -> Summary:
    mean = f"{sum(chances) / WHOLE:.1f}".replace(".", ",")
    return Summary(
        [
            Figure("На слове подрядчика, без НДС", rub(the_list["ИтогоНаСловеРуб"]), main=True),
            Figure(
                "Предел потерь: столько в среднем может пройти незамеченным за весь договор",
                rub(the_list["ПределПотерьРуб"]),
                main=True,
            ),
            Figure("Обмеров в среднем", mean, main=True),
            Figure("Позиций в списке", str(len(chances))),
        ]
    )


def _acts(the_list: Mapping[str, Any]) -> list[Text]:
    return [
        ("Акт ", Code(act["НомерАкта"]), f" от {ru_day(act['ДатаАкта'])}" if act["ДатаАкта"] else "")
        for act in the_list["Акты"]
    ]


def _sealed(lot: Mapping[str, Any]) -> Text:
    return ("Отпечаток списка, SHA-256: ", Code(lot["ОтпечатокСпискаSHA256"]))


def list_page(lot: Mapping[str, Any]) -> Page:
    """What stands on the contractor's word, every position's chance, and when the lot is drawn."""
    the_list = lot["Список"]
    chances = chances_of(the_list)
    made = date.fromisoformat(the_list["ДатаРегистрации"])
    rows: list[tuple[Text, ...]] = [
        (
            str(number),
            _place(row),
            row["Наименование"],
            _volume(row, "ОбъемНаСлове"),
            rub(row["СуммаНаСловеРуб"]),
            _share(parts),
        )
        for number, (row, parts) in enumerate(zip(the_list["Позиции"], chances, strict=True), start=1)
    ]
    columns = (
        Column("№", "right"),
        Column("Позиция сметы"),
        Column("Работы"),
        Column("Объём на слове", "right"),
        Column("Сумма, без НДС", "right"),
        Column("Шанс обмера", "right"),
    )
    left_out = the_list["СтрокиЖурналаВнеСметы"]
    notes: list[Block] = []
    if the_list["ПрошлыеОбъемыПриняты"]:
        notes.append(Note("Объёмы журнала КС-6а заказчик принял без жребия: в списке только новые."))
    if left_out:
        notes.append(Note(("В журнале есть строки, которых нет в смете: ", Code(", ".join(left_out)))))
    return Page(
        title="Список к жребию",
        object_id=the_list["ИдентификаторОбъекта"],
        label="Жребий ещё не брошен",
        tone="doubt",
        verdict="",
        about=f"Составлен {ru_day(made)}",
        sections=[
            Section("Итог", [_figures(the_list, chances), Items(_acts(the_list)), *notes]),
            Section("Позиции и шансы", [Table("Позиции и шансы", columns, rows)]),
            Section(
                "Как бросают жребий",
                [
                    Items(
                        [
                            _sealed(lot),
                            f"Отпечаток передайте второй стороне {ru_day(made)}: с этого дня список нельзя "
                            "изменить так, чтобы она этого не увидела.",
                            "Позиции выберут первые официальные курсы Банка России, "
                            + (
                                f"действующие с {ru_day(made + timedelta(days=2))} или позже"
                                if (date.max - made).days >= 2
                                else f"установленные после {ru_day(made)}"
                            )
                            + f". Их установят после {ru_day(made)}, поэтому сегодня результата не знает никто.",
                            "Выбранные позиции измеряют, даже если акт потом отозвали.",
                        ]
                    )
                ],
            ),
        ],
        closing=[MADE_NOTE],
        tab="список к жребию",
    )


def order_page(lot: Mapping[str, Any]) -> Page:
    """What to measure, with room for the figures of the engineer, and what chose it."""
    the_list, facts = lot["Список"], lot["Жребий"]
    chances, chosen = chances_of(the_list), facts["ПозицииКОбмеру"]
    rows: list[tuple[Text, ...]] = [
        (
            str(number),
            _place(row := the_list["Позиции"][number - 1]),
            row["Наименование"],
            _volume(row, "ОбъемСНачала"),
            _share(chances[number - 1]),
            "",
            "",
        )
        for number in chosen
    ]
    columns = (
        Column("№ в списке", "right"),
        Column("Позиция сметы"),
        Column("Работы"),
        Column("Предъявлено с начала работ", "right"),
        Column("Шанс был", "right"),
        Column("Измерено"),
        Column("Подпись"),
    )
    day = ru_day(facts["ДатаКурсов"])
    rates = ", ".join(f"{name} {rate.replace('.', ',')}" for name, rate in facts["КурсыРуб"].items())
    proof: list[Text] = [
        _sealed(lot),
        f"Курсы Банка России, действующие с {day}: {rates}.",
    ]
    if passed := facts["БудниБезКурсов"]:
        proof.append(f"Будни, на которые курсы не устанавливались: {', '.join(map(ru_day, passed))}.")
    proof.append(
        "Отпечаток и курсы дают эти позиции у каждого, кто повторит расчёт: командой verify-lot, модулем для "
        "1С или по описанию docs/LOT.md."
    )
    order: Block = (
        Table("Задание на обмер", columns, rows)
        if rows
        else Note(
            "Жребий не выбрал ни одной позиции: сумма на слове мала по сравнению с пределом потерь.", "ok"
        )
    )
    return Page(
        title="Задание на обмер",
        object_id=the_list["ИдентификаторОбъекта"],
        label=f"Измерить позиций: {len(chosen)} из {len(chances)}",
        tone="doubt" if chosen else "ok",
        verdict="",
        about=f"Список от {ru_day(the_list['ДатаРегистрации'])}, жребий по курсам на {day}",
        sections=[
            Section("Что измерить", [order]),
            Section("Что делать с результатом", [Items(list[Text](FOUND))]),
            Section("Итог", [_figures(the_list, chances), Items(_acts(the_list))]),
            Section("Почему эти позиции", [Items(proof)]),
        ],
        closing=[MADE_NOTE],
        tab="задание на обмер",
    )


def render_lot_html(lot: Mapping[str, Any]) -> str:
    """The sheet a lot is at: the list until it is drawn, the order to measure after."""
    return Html().page(order_page(lot) if "Жребий" in lot else list_page(lot))
