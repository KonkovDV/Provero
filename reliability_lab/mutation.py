"""Would anyone notice a mistake in the core? Every small one is made in turn, and the lab is asked.

A mutant is the core with one slip in it: `<` written for `<=`, a plus for a minus, `and` for `or`,
a tolerance a kopeck off, a branch never taken, a total never added up. It has two judges.

1. The random packages of reliability_lab/packages.py, some of them checked for a host program with
   decimal settings of its own and some with estimate positions a person confirmed. The core as it
   stands agrees with the reference model on all of them, so a mutant that answers any of them
   otherwise disagrees with the model there and is caught.
2. The tests of the core, for a mutant the packages have let through.

A slip neither of them notices changes no answer, or shows a case that nobody has thought of. Each has
to be looked at: `EQUIVALENT` names those that cannot change an answer, with the reason, and the run
fails on one that is not on the list.

The modules the reference model works out again are mutated: the rules, the run, the order of acts, the
search for a position and the reading of the journal. So is the lot; no package asks it anything, and its
judge is its own tests, which go through every outcome of small acts and repeat the draw by the notary's code.

    python -m reliability_lab.mutation            # about ten minutes in four processes
    make mutation                                 # and rewrites reliability_lab/reports/MUTATION_REPORT.md
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import decimal
import hashlib
import importlib.abc
import importlib.machinery
import io
import json
import multiprocessing
import os
import pickle  # nosec B403 - written and read by this module only
import random
import signal
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reliability_lab" / "reports"
MODULES = ("rules", "audit", "order", "linking", "journal", "lot")
# What words the finding, times the run or prints the result: no answer to a payment turns on it.
WORDS = {"to_dict", "volume", "per_unit", "volumes_text", "listed", "audit_construction_package"}
PACKAGES = 3000
SEED = 20261221
SECONDS = 120  # a slip may leave a loop without an end
# The tests of the core that run in one process, the closest to the rules first.
TESTS = (
    "money_and_volume",
    "positions",
    "works_without_codes",
    "red_team",
    "model_matches",
    "unified_form",
    "official_formats",
    "estimate_prices",
    "sota_modules",
    "rules_catalogue",
    "provero_mvk",
)
# A module no answer of the check turns on, and the tests that judge it.
OWN_TESTS = {"lot": ("lot",)}

_SWAPS: dict[type[ast.AST], type[ast.AST]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.And: ast.Or,
    ast.Or: ast.And,
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.USub: ast.UAdd,
}


@dataclass(frozen=True)
class Mutant:
    module: str
    line: int
    where: str  # the function the slip is in
    slip: str  # the line before and after it
    source: str


# --- the slips --------------------------------------------------------------------------------------


class _Slip(NamedTuple):
    """What to put in place of a node's field, or of an item of a list."""

    owner: Any
    place: Any
    value: Any

    def put(self, value: Any) -> Any:
        """Puts a value in the place and hands back what stood there."""
        if isinstance(self.owner, list):
            was, self.owner[self.place] = self.owner[self.place], value
            return was
        was = getattr(self.owner, self.place)
        setattr(self.owner, self.place, value)
        return was


def _next_figure(text: str) -> str | None:
    """A decimal constant one unit of its last digit up: 0.02 -> 0.03, 0 -> 1."""
    try:
        value = Decimal(text)
    except decimal.InvalidOperation:
        return None
    exponent = value.as_tuple().exponent
    return str(value + Decimal(1).scaleb(exponent)) if isinstance(exponent, int) else None


def _slips(node: Any) -> Iterator[_Slip]:
    """Every way to get one node of the program wrong."""
    if isinstance(node, ast.Compare):
        for at, op in enumerate(node.ops):
            yield _Slip(node.ops, at, _SWAPS[type(op)]())
    elif isinstance(node, (ast.BoolOp, ast.BinOp, ast.AugAssign, ast.UnaryOp)):
        if type(node.op) in _SWAPS:
            yield _Slip(node, "op", _SWAPS[type(node.op)]())
        elif isinstance(node.op, ast.Not):
            yield _Slip(node, "operand", ast.UnaryOp(ast.Not(), node.operand))
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            yield _Slip(node, "value", not node.value)
        elif isinstance(node.value, int):
            yield _Slip(node, "value", node.value + 1)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in ("max", "min"):
            yield _Slip(node, "func", ast.Name("min" if node.func.id == "max" else "max", ast.Load()))
        elif node.func.id == "Decimal" and node.args and isinstance(node.args[0], ast.Constant):
            other = _next_figure(str(node.args[0].value))
            if other is not None:
                yield _Slip(node, "args", [ast.Constant(other)])
    elif isinstance(node, ast.IfExp):
        yield _Slip(node, "test", ast.Constant(True))
        yield _Slip(node, "test", ast.Constant(False))
    elif isinstance(node, (ast.If, ast.While)):
        yield _Slip(node, "test", ast.Constant(False))
        if isinstance(node, ast.If):
            yield _Slip(node, "test", ast.Constant(True))
    for field in ("body", "orelse"):
        block = getattr(node, field, None)
        for at, statement in enumerate(block if isinstance(block, list) else ()):
            changes_state = isinstance(statement, ast.Assign) and not isinstance(
                statement.targets[0], (ast.Name, ast.Tuple)
            )
            calls = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
            leaves = isinstance(statement, (ast.Continue, ast.Break, ast.Return)) and not isinstance(
                node, (ast.FunctionDef, ast.Module)
            )
            if changes_state or calls or leaves or isinstance(statement, ast.AugAssign):
                yield _Slip(block, at, ast.Pass())


def _decides(tree: ast.Module) -> list[tuple[ast.AST, str]]:
    """The nodes an answer can turn on, each with the function it is in. Types, words of messages,
    decorators and tables of constants are left out."""
    kept: list[tuple[ast.AST, str]] = []

    def visit(node: ast.AST, where: str) -> None:
        if isinstance(node, ast.JoinedStr):
            return
        if isinstance(node, ast.FunctionDef):
            if node.name in WORDS:
                return
            where = f"{where}.{node.name}".strip(".")
            children: Sequence[ast.AST] = [*node.args.defaults, *node.args.kw_defaults, *node.body]  # type: ignore[list-item]
        elif isinstance(node, ast.ClassDef):
            children = [n for n in node.body if isinstance(n, ast.FunctionDef)]
            where = node.name
        elif isinstance(node, ast.Module):
            children = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
        elif isinstance(node, ast.AnnAssign):
            children = [node.value] if node.value is not None else []
        else:
            children = list(ast.iter_child_nodes(node))
        if where or isinstance(node, (ast.Assign, ast.Call, ast.Constant)):
            kept.append((node, where or "constants"))
        for child in children:
            if child is not None:
                visit(child, where)

    visit(tree, "")
    return kept


def mutants(module: str) -> list[Mutant]:
    """Every version of a module of the core with one slip in it."""
    tree = ast.parse((ROOT / "provero" / f"{module}.py").read_text(encoding="utf-8"))
    before = ast.unparse(tree).splitlines()
    found: dict[str, Mutant] = {}
    for node, where in _decides(tree):
        for slip in list(_slips(node)):
            was = slip.put(slip.value)
            text = ast.unparse(tree)
            slip.put(was)
            changed = ((a, b) for a, b in zip(before, text.splitlines(), strict=False) if a != b)
            for right, wrong in changed:
                words = f"{right.strip()} → {wrong.strip()}"
                found[text] = Mutant(module, getattr(node, "lineno", 0), where, words, text)
                break
    return list(found.values())


def _as_it_is(module: str) -> Mutant:
    """The module written out the same way with nothing wrong in it."""
    tree = ast.parse((ROOT / "provero" / f"{module}.py").read_text(encoding="utf-8"))
    return Mutant(module, 0, "", "no slip", ast.unparse(tree))


# --- a mutant at work ---------------------------------------------------------------------------------


class _Swapped(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Hands out one module of the core with the slip in it."""

    def __init__(self, name: str, source: str) -> None:
        self.name, self.source = name, source

    def find_spec(
        self, fullname: str, path: Any, target: Any = None
    ) -> importlib.machinery.ModuleSpec | None:
        return importlib.machinery.ModuleSpec(fullname, self) if fullname == self.name else None

    def exec_module(self, module: Any) -> None:
        exec(compile(self.source, self.name, "exec"), module.__dict__)  # noqa: S102  # nosec B102 - our own code


def decision(res: Any) -> tuple[object, ...]:
    """What a payment turns on: the verdict, every sum, and each finding's act, line, type and money."""
    return (
        res.verdict,
        res.acts_checked,
        res.acts_clean,
        res.prior_volumes_known,
        res.ks6a_may_hold_the_acts,
        res.total_claimed_rub,
        res.most_to_pay_rub,
        res.supported_rub,
        res.total_overpayment_rub,
        res.confirmed_overpayment_rub,
        res.estimated_material_risk_rub,
        res.vat_rate_pct,
        res.total_claimed_vat_rub,
        res.total_claimed_gross_rub,
        res.storno_adjustments_applied,
        tuple(res.ks6a_not_in_estimate),
        tuple(sorted((gap.kind, gap.act_id, gap.lines) for gap in res.not_checked)),
        repr(res.model_matches),
        tuple(tuple(sorted(act.items())) for act in res.checked_acts),
        tuple(sorted((f.act_id, f.line_no, f.finding_type, f.gge_code, f.overpayment_rub) for f in res.findings)),
    )  # fmt: skip


def _digest(res: Any) -> str:
    return hashlib.sha256(repr(decision(res)).encode()).hexdigest()


def _answers(packages: Sequence[tuple[str, list[str], dict[str, Any]]]) -> Iterator[str]:
    """The core's answer to each package; every third call comes from a program that keeps six digits."""
    from provero.audit import audit_construction_package

    host = decimal.Context(prec=6, rounding=decimal.ROUND_UP)
    for n, (estimate, acts, settings) in enumerate(packages):
        with decimal.localcontext(host if n % 3 == 0 else decimal.getcontext()):
            res = audit_construction_package(estimate, acts, **settings)
        yield _digest(res)


class _TooLong(BaseException):
    """A slip has left a loop without an end."""


def _stop(*_: object) -> None:
    raise _TooLong


# The packages, pickled, and the core's answers to them: a child process has them from its parent.
_EVIDENCE: list[Any] = []


def _judge(numbered: tuple[int, Mutant]) -> tuple[int, str]:
    """Who catches a mutant, by its number: «packages», «tests» or nobody. Runs in a process of its own."""
    (number, mutant), (packages, right) = numbered, _EVIDENCE
    for name in [name for name in sys.modules if name.split(".")[0] in ("provero", "reliability_lab")]:
        del sys.modules[name]
    sys.meta_path.insert(0, _Swapped(f"provero.{mutant.module}", mutant.source))
    if sys.platform != "win32":
        signal.signal(signal.SIGALRM, _stop)
    if mutant.module not in OWN_TESTS:
        if sys.platform != "win32":
            signal.alarm(SECONDS)
        try:
            for said, expected in zip(_answers(pickle.loads(packages)), right, strict=True):  # noqa: S301  # nosec B301
                if said != expected:
                    return number, "packages"
        except (Exception, _TooLong):  # whatever it is, a check that breaks down is noticed
            return number, "packages"
    if sys.platform != "win32":
        signal.alarm(SECONDS)
    try:
        return number, "tests" if _tests_fail(OWN_TESTS.get(mutant.module, TESTS)) else "nobody"
    except _TooLong:
        return number, "tests"


def _tests_fail(names: Sequence[str]) -> bool:
    import pytest

    os.chdir(ROOT)
    files = [f"tests/test_{name}.py" for name in names]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return pytest.main(["-x", "-q", "-p", "no:cacheprovider", *files]) != 0


def _packages(count: int) -> list[tuple[str, list[str], dict[str, Any]]]:
    from provero.act import parse_ks2_act_full
    from provero.estimate import parse_estimate_full
    from provero.strict_xml import text_sha256
    from reliability_lab.packages import random_package

    rng = random.Random(SEED)
    made = []
    for n in range(count):
        package = random_package(rng)
        settings = package.settings()
        if n % 4 == 0:  # a person has confirmed a position for every line
            target = min(parse_estimate_full(package.estimate).items)
            matches: dict[str, dict[int, tuple[int, str]]] = {}
            for text in package.acts:
                try:
                    lines = parse_ks2_act_full(text).lines
                except ValueError:
                    continue
                matches[text_sha256(text)] = {at: (line.line_no, target) for at, line in enumerate(lines, 1)}
            settings["confirmed_matches"] = matches
        made.append((package.estimate, package.acts, settings))
    return made


# --- the survivors that change no answer ---------------------------------------------------------------

# (module, function, slip) -> why no package can tell it from the core, in the words of the report.
_CACHE = "это память о посчитанном: без неё ответ считается заново и получается тот же"
EQUIVALENT: dict[tuple[str, str, str], str] = {
    ("audit", "_PackageAudit._bill", "if work.bill is None: → if True:"): _CACHE,
    **{
        ("audit", "_PackageAudit._ask_for_dates", slip): (
            "когда дата есть у всех актов, спрашивать не о чем: без раннего выхода меняется только время"
        )
        for slip in (
            "if all((work.act.act_date is not None for work in works)): → if False:",
            "return → pass",
        )
    },
    ("linking", "EstimateIndex._told_apart", "if place not in self._apart: → if True:"): _CACHE,
    **{
        ("linking", "EstimateIndex._numbered", f"if len(same) < 2: → {other}"): (
            "двух позиций с одним номером достаточно, чтобы номер никого не называл: меняется только время"
        )
        for other in ("if True:", "if len(same) < 3:", "if len(same) <= 2:")
    },
    (
        "linking",
        "EstimateIndex._by_name",
        "return numbered if len(alike) > 1 and number and numbered else alike → "
        "return numbered if len(alike) >= 1 and number and numbered else alike",
    ): "если такое название у одной позиции, номер укажет на неё же",
    (
        "linking",
        "EstimateIndex._without_a_code",
        "words, foreign = (name_key(name) if self.without_code else '', is_rate_code(code)) → "
        "words, foreign = (name_key(name) if True else '', is_rate_code(code))",
    ): "когда шифр есть у всех позиций, по названию ничего не ищут: меняется только время",
    (
        "linking",
        "EstimateIndex._without_a_code",
        "found = self._by_name(section, number, words) if words else [] → "
        "found = self._by_name(section, number, words) if True else []",
    ): "у каждой позиции без шифра в названии есть слова, поэтому пустое название с ней не совпадёт",
    (
        "linking",
        "EstimateIndex._why_without_a_code",
        "if len(found) > 1: → if len(found) >= 1:",
    ): "объясняют строку, которая не нашла одну позицию: подходящих у неё ноль или больше одной",
    (
        "lot",
        "tournament",
        "holder, held = (0, 0) → holder, held = (1, 0)",
    ): "пока шанс нулевой, держать его некому: первая же позиция с деньгами займёт это место",
    (
        "lot",
        "tournament",
        "if both <= WHOLE: → if both < WHOLE:",
    ): "когда два шанса дают ровно единицу, обе ветки бросают одну монету и выбирают одну позицию",
    (
        "lot",
        "limit_for",
        "low, high = (1, sum(kopecks) // 100 + 1) → low, high = (1, sum(kopecks) // 100 + 2)",
    ): "искомый предел меньше верхней границы, поэтому граница может быть и выше: меняется только время",
}


def run(count: int = PACKAGES, processes: int = 4, modules: Sequence[str] = MODULES) -> dict[str, Any]:
    from provero.kernel import core_sha256

    packages = _packages(count)
    _EVIDENCE[:] = [pickle.dumps(packages), list(_answers(packages))]
    made = [mutant for module in modules for mutant in mutants(module)]
    random.Random(SEED).shuffle(made)  # the slow ones, those that survive, spread over the processes
    # A process per mutant: a slip must not outlive its trial.
    with multiprocessing.get_context("fork").Pool(processes, maxtasksperchild=1) as pool:
        # A check that fails with no slip in the core would «catch» every one of them.
        for number, who in pool.imap_unordered(_judge, enumerate(map(_as_it_is, modules)), chunksize=1):
            if who != "nobody":
                raise RuntimeError(f"The {who} find a slip in provero/{modules[number]}.py as it is")
        judged = [(made[n], who) for n, who in pool.imap_unordered(_judge, enumerate(made), chunksize=1)]
    survivors = sorted((m for m, who in judged if who == "nobody"), key=lambda m: (m.module, m.line, m.slip))
    known = [m for m in survivors if (m.module, m.where, m.slip) in EQUIVALENT]
    unknown = [m for m in survivors if (m.module, m.where, m.slip) not in EQUIVALENT]
    return {
        "schema": "provero.mutation.v1",
        "core_sha256": core_sha256(),
        "packages": count,
        "seed": SEED,
        "mutants": len(judged),
        "caught_by": _judges(who for _, who in judged),
        "by_module": {module: _judges(who for m, who in judged if m.module == module) for module in modules},
        # Held by the tests alone: cases the packages never reach.
        "by_tests_alone": sorted(f"{m.module}.{m.where}: {m.slip}" for m, who in judged if who == "tests"),
        "equivalent": [_named(m, EQUIVALENT[(m.module, m.where, m.slip)]) for m in known],
        "unexplained": [_named(m, "") for m in unknown],
    }


def _judges(caught: Iterable[str]) -> dict[str, int]:
    counts = Counter(caught)
    return {who: counts[who] for who in ("packages", "tests", "nobody")}


def _named(mutant: Mutant, reason: str) -> dict[str, Any]:
    return {
        "module": f"provero/{mutant.module}.py",
        "line": mutant.line,
        "function": mutant.where,
        "slip": mutant.slip,
        "reason": reason,
    }


def render_markdown(report: dict[str, Any]) -> str:
    caught = report["caught_by"]
    rows = [
        f"| `provero/{module}.py` | {sum(by.values())} | {by['packages']} | {by['tests']} | {by['nobody']} |"
        for module, by in report["by_module"].items()
    ]
    packages, mutants = (f"{report[key]:,}".replace(",", "\u00a0") for key in ("packages", "mutants"))
    total = f"| Всего | {mutants} | {caught['packages']} | {caught['tests']} | {caught['nobody']} |"
    same: dict[str, list[str]] = {}
    for one in report["equivalent"]:
        same.setdefault(one["reason"], []).append(f"`{one['module']}`, `{one['function']}`: `{one['slip']}`")
    reasons = [f"- {reason[0].upper()}{reason[1:]}.\n" + _bullets(slips) for reason, slips in same.items()]
    left = [f"`{one['module']}:{one['line']}`: `{one['slip']}`" for one in report["unexplained"]]
    verdict = (
        "Каждая из них объяснена."
        if not left
        else f"Без объяснения — {len(left)}, их нужно разобрать:\n\n" + _bullets(left, indent="")
    )
    rest = "ни одного ответа не меняют" if not left else "разобраны ниже"
    return f"""# Заметят ли ошибку в ядре

Тесты проверяют программу, а этот прогон проверяет тесты. В ядро по одной вносят мелкие ошибки: `<` вместо `<=`,
плюс вместо минуса, «и» вместо «или», допуск на копейку больше, пропущенную ветку, забытое накопление.

Испорченных версий {mutants}. Случайные пакеты заметили {caught["packages"]}, тесты — ещё {caught["tests"]}. Оставшиеся {caught["nobody"]} {rest}.

Каждую испорченную версию судят дважды:

1. случайными пакетами, на которых ядро совпало с независимой моделью `reliability_lab/oracle.py`: другой ответ
   хотя бы на один из них и есть расхождение с моделью;
2. тестами ядра — то, чего пакеты не заметили.

Жребий судят его тесты: они перебирают все исходы для актов до четырёх позиций, а независимый нотариус повторяет
выбор своим кодом.

Повторить прогон: `make mutation`. Случайных пакетов {packages}, начальное число {report["seed"]}, ядро с хешем
`{report["core_sha256"]}`.

| Модуль | Испорченных версий | Заметили пакеты | Заметили тесты | Не заметил никто |
| :--- | ---: | ---: | ---: | ---: |
{chr(10).join([*rows, total])}

## Чего не заметил никто

Такая ошибка либо не меняет ни одного ответа, либо показывает случай, о котором никто не подумал, поэтому каждую
разбирают отдельно. {verdict}

{chr(10).join(reasons)}"""


def _bullets(items: Sequence[str], indent: str = "  ") -> str:
    return "".join(f"{indent}- {item}\n" for item in items)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make every small mistake in the core and see it caught.")
    parser.add_argument("--packages", type=int, default=PACKAGES)
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--module", choices=MODULES, action="append", help="mutate only this one")
    parser.add_argument("--out-dir", type=Path, default=None, help="where to write the report")
    args = parser.parse_args(argv)
    report = run(args.packages, args.processes, args.module or MODULES)
    if args.out_dir is not None:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        (args.out_dir / "mutation.json").write_text(text, encoding="utf-8")
        (args.out_dir / "MUTATION_REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    print(
        f"{report['mutants']} mutants, caught by {report['caught_by']}; "
        f"{len(report['equivalent'])} change no answer, {len(report['unexplained'])} unexplained"
    )
    for survivor in report["unexplained"]:
        print(f"  {survivor['module']}:{survivor['line']} {survivor['function']}: {survivor['slip']}")
    return 1 if report["unexplained"] else 0


if __name__ == "__main__":
    sys.exit(main())
