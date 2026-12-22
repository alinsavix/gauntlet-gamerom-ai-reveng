"""Which of gauntpy's own statements no comparison with the original runs.

``rom_coverage.py`` asks this of the ROM's code; this asks it of ``src/gauntpy/game``. A statement
nothing runs beside the ROM is one whose behaviour nobody has checked, or one the ROM has no use for.

    python tools/check_all.py --flights 50        # records as it goes, and ends with this check
    python tools/python_coverage.py               # that recording again: what is new, what is stale
    python tools/python_coverage.py --all         # the reviewed ones too
    python tools/python_coverage.py --prune       # drop the reviews whose code has gone or now runs

A statement counts as run when any process of a full run executed it (the flights, the sweeps, the
level loads, the comparisons with MAME), or a test that also ran the ROM did. What is left is grouped
into stretches: a whole function, a branch, or what follows a statement that always leaves. Each
needs its reason in ``PYTHON_COVERAGE_REVIEW.csv``, or the check fails.

It counts statements, not outcomes: ``a if x else b`` and ``x and y`` count as run whichever way they
went, and a statement run while a comparison sets up counts though nothing compared its result.
``gauntpy/host`` and ``gauntpy/render`` are not counted: they have no ROM routine to be compared with.
"""

from __future__ import annotations

import argparse
import ast
import atexit
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_GAME = _ROOT / "src" / "gauntpy" / "game"
_REVIEW = _ROOT / "PYTHON_COVERAGE_REVIEW.csv"
_MARK = "/gauntpy/game/"
#: Where a full run records; check_all.py empties it first.
OUT = _ROOT / "check_all_out" / "lines"
_FIELDS = ("file", "function", "where", "reason")


# --- recording ---------------------------------------------------------------------------

def _relative(cache: dict[str, str], filename: str) -> str:
    found = cache.get(filename)
    if found is None:
        path = filename.replace("\\", "/")
        at = path.rfind(_MARK)
        found = cache[filename] = path[at + len(_MARK):] if at >= 0 else ""
    return found


def _monitor(callback) -> None:
    """Call ``callback(file, line)`` the first time each line of gauntpy.game runs."""
    monitoring = sys.monitoring
    files: dict[str, str] = {}

    def line(code, number):
        name = _relative(files, code.co_filename)
        if name:
            callback(name, number)
        return monitoring.DISABLE

    monitoring.use_tool_id(monitoring.COVERAGE_ID, "gauntpy")
    monitoring.register_callback(monitoring.COVERAGE_ID, monitoring.events.LINE, line)
    monitoring.set_events(monitoring.COVERAGE_ID, monitoring.events.LINE)
    # The interpreter takes modules apart as it ends, and lines still run while it does.
    atexit.register(monitoring.set_events, monitoring.COVERAGE_ID, 0)


def _output(directory: str, kind: str) -> int:
    path = os.path.join(directory, f"{kind}_{os.getpid()}_{os.urandom(3).hex()}.txt")
    return os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY)


def record_process(directory: str) -> None:
    """Record this process. Each line is written as it first runs: a pool's worker may end without notice."""
    out = _output(directory, "run")
    _monitor(lambda name, number: os.write(out, f"{name} {number}\n".encode()))


def start(directory: Path = OUT) -> None:
    """Empty the recording, and note the source it will be of."""
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("*.txt"):
        stale.unlink()
    (directory / "source.json").write_text(json.dumps(_digests()), encoding="utf-8")


def _digests() -> dict[str, str]:
    return {path.relative_to(_GAME).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(_GAME.rglob("*.py"))}


# As a pytest plugin (-p python_coverage, with GAUNTPY_TEST_LINES naming the directory): a test's lines
# are kept as "test" when it ran the ROM, and as "plain", which counts for nothing, when it did not.
if os.environ.get("GAUNTPY_TEST_LINES"):
    import pytest

    _hits: set[tuple[str, int]] = set()
    _ran_rom = False
    _files: dict[str, int] = {}
    _written: set[tuple[str, str, int]] = set()

    def pytest_configure(config):
        import unicorn

        real = unicorn.Uc.emu_start

        def emu_start(self, *args, **kwargs):
            global _ran_rom
            _ran_rom = True
            return real(self, *args, **kwargs)

        unicorn.Uc.emu_start = emu_start
        _monitor(lambda name, number: _hits.add((name, number)))

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_protocol(item, nextitem):
        global _ran_rom
        _hits.clear()
        _ran_rom = False
        sys.monitoring.restart_events()
        result = yield
        kind = "test" if _ran_rom else "plain"
        new = [hit for hit in _hits if (kind, *hit) not in _written]
        if new:
            if kind not in _files:
                _files[kind] = _output(os.environ["GAUNTPY_TEST_LINES"], kind)
            os.write(_files[kind], "".join(f"{name} {number}\n" for name, number in new).encode())
            _written.update((kind, *hit) for hit in new)
        return result


# --- reading the source --------------------------------------------------------------------

@dataclass(frozen=True)
class Stretch:
    """Statements in a row that nothing ran."""

    file: str
    function: str
    where: str
    line: int
    statements: int
    plain: bool                    # a test that runs no ROM reached some of it

    @property
    def key(self) -> tuple[str, str, str]:
        return self.file, self.function, self.where


def _counts(statement: ast.stmt) -> bool:
    if isinstance(statement, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.FunctionDef, ast.ClassDef)):
        return False
    return not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))


def _blocks(statement: ast.stmt) -> list[tuple[str, list[ast.stmt]]]:
    """The blocks a compound statement holds, each with the words that say when it runs."""
    if isinstance(statement, (ast.If, ast.While)):
        word, test = "if" if isinstance(statement, ast.If) else "while", ast.unparse(statement.test)
        return [(f"{word} {test}", statement.body), (f"else of {word} {test}", statement.orelse)]
    if isinstance(statement, ast.For):
        header = f"for {ast.unparse(statement.target)} in {ast.unparse(statement.iter)}"
        return [(header, statement.body), (f"else of {header}", statement.orelse)]
    if isinstance(statement, ast.With):
        return [(f"with {', '.join(ast.unparse(item) for item in statement.items)}", statement.body)]
    if isinstance(statement, ast.Try):
        handlers = [(f"except {ast.unparse(handler.type) if handler.type else ''}".rstrip(), handler.body)
                    for handler in statement.handlers]
        return [("try", statement.body), *handlers, ("else of try", statement.orelse),
                ("finally", statement.finalbody)]
    if isinstance(statement, ast.Match):
        return [(f"case {ast.unparse(case.pattern)}", case.body) for case in statement.cases]
    return []


def _own_lines(statement: ast.stmt) -> range:
    """The lines of a statement itself, not of the blocks it holds."""
    first = [block[0].lineno for _, block in _blocks(statement) if block]
    if isinstance(statement, ast.Try):
        return range(0)
    end = min(first) - 1 if first else statement.end_lineno
    return range(statement.lineno, max(end, statement.lineno) + 1)


def _header(statement: ast.stmt) -> str:
    blocks = _blocks(statement)
    text = blocks[0][0] if blocks else ast.unparse(statement).splitlines()[0]
    return text if len(text) <= 100 else text[:97] + "..."


def _functions(tree: ast.Module):
    def visit(node: ast.AST, scope: tuple[str, ...]):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                name = (*scope, child.name)
                if isinstance(child, ast.FunctionDef):
                    yield ".".join(name), child
                yield from visit(child, name)
            else:
                yield from visit(child, scope)
    yield from visit(tree, ())


def stretches(source: str, file: str, ran: set[int], plain: set[int] = frozenset()) -> tuple[list[Stretch], int]:
    """What of one module's functions no line in ``ran`` reaches, and how many statements it has."""
    found: list[Stretch] = []
    total = 0

    def size(statement: ast.stmt) -> int:
        own = _counts(statement) and not isinstance(statement, ast.Try)
        return own + sum(size(child) for _, block in _blocks(statement) for child in block)

    def reached(statement: ast.stmt, lines: set[int]) -> bool:
        if not lines.isdisjoint(_own_lines(statement)):
            return True
        return any(reached(child, lines) for _, block in _blocks(statement) for child in block)

    def walk(function: str, block: list[ast.stmt], where: str) -> None:
        run: list[ast.stmt] = []
        label = where

        def close() -> None:
            if run:
                found.append(Stretch(file, function, label, run[0].lineno, sum(map(size, run)),
                                     any(reached(statement, plain) for statement in run)))
                run.clear()

        previous: ast.stmt | None = None
        for statement in block:
            if not size(statement):                  # imports, a nested def, a docstring
                continue
            if reached(statement, ran):
                close()
                for inner, child in _blocks(statement):
                    walk(function, child, inner)
            else:
                if not run:
                    label = where if previous is None else f"after {_header(previous)}"
                run.append(statement)
            previous = statement
        close()

    for name, node in _functions(ast.parse(source)):
        total += sum(map(size, node.body))
        walk(name, node.body, "the whole function")

    # Two branches of one function can read alike: number the later ones.
    seen: Counter = Counter()
    numbered = []
    for stretch in sorted(found, key=lambda s: s.line):
        seen[stretch.key] += 1
        if seen[stretch.key] > 1:
            stretch = Stretch(stretch.file, stretch.function, f"{stretch.where} (#{seen[stretch.key]})",
                              stretch.line, stretch.statements, stretch.plain)
        numbered.append(stretch)
    return numbered, total


def _places(source: str) -> set[tuple[str, str]]:
    """Every (function, where) a stretch of this module could have, for telling a stale review."""
    places: Counter = Counter()

    def walk(function: str, block: list[ast.stmt], where: str) -> None:
        places[function, where] += 1
        previous = None
        for statement in block:
            if not _counts(statement) and not _blocks(statement):
                continue
            if previous is not None:
                places[function, f"after {_header(previous)}"] += 1
            for inner, child in _blocks(statement):
                if child:
                    walk(function, child, inner)
            previous = statement

    for name, node in _functions(ast.parse(source)):
        walk(name, node.body, "the whole function")
    return {(function, where if number == 1 else f"{where} (#{number})")
            for (function, where), count in places.items() for number in range(1, count + 1)}


# --- the check ------------------------------------------------------------------------------

def _recorded(directory: Path, kinds: tuple[str, ...]) -> dict[str, set[int]]:
    lines: dict[str, set[int]] = {}
    for kind in kinds:
        for path in directory.glob(f"{kind}_*.txt"):
            for entry in path.read_text().splitlines():
                name, _, number = entry.rpartition(" ")
                lines.setdefault(name, set()).add(int(number))
    return lines


def compare(directory: Path = OUT) -> tuple[list[Stretch], int]:
    """The stretches a recording leaves unrun, over every module, and the number of statements."""
    ran, plain = _recorded(directory, ("run", "test")), _recorded(directory, ("plain",))
    found: list[Stretch] = []
    total = 0
    for path in sorted(_GAME.rglob("*.py")):
        name = path.relative_to(_GAME).as_posix()
        some, count = stretches(path.read_text(encoding="utf-8"), name, ran.get(name, set()), plain.get(name, set()))
        found += some
        total += count
    return found, total


def reviewed() -> dict[tuple[str, str, str], str]:
    if not _REVIEW.is_file():
        return {}
    with _REVIEW.open(newline="", encoding="utf-8") as handle:
        return {(row["file"], row["function"], row["where"]): row["reason"] for row in csv.DictReader(handle)}


def write_reviews(reviews: dict[tuple[str, str, str], str]) -> None:
    with _REVIEW.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(_FIELDS)
        writer.writerows((*key, reason) for key, reason in sorted(reviews.items()))


def misplaced_reviews() -> list[tuple[str, str, str]]:
    """Reviews of code that is no longer in the source. Needs no recording."""
    places: dict[str, set[tuple[str, str]]] = {}
    missing = []
    for file, function, where in reviewed():
        if file not in places:
            path = _GAME / file
            places[file] = _places(path.read_text(encoding="utf-8")) if path.is_file() else set()
        if (function, where) not in places[file]:
            missing.append((file, function, where))
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="list the reviewed stretches too")
    parser.add_argument("--prune", action="store_true", help="drop the reviews whose code has gone or now runs")
    parser.add_argument("--from", dest="directory", type=Path, default=OUT, help="the recording to read")
    args = parser.parse_args(argv)
    noted = args.directory / "source.json"
    if not noted.is_file() or not any(args.directory.glob("run_*.txt")):
        print("nothing recorded: run tools/check_all.py --flights 50")
        return 1
    if json.loads(noted.read_text(encoding="utf-8")) != _digests():
        print("the source has changed since it was recorded: run tools/check_all.py --flights 50")
        return 1
    found, total = compare(args.directory)
    reviews = reviewed()
    keys = {stretch.key for stretch in found}
    new = [stretch for stretch in found if stretch.key not in reviews]
    stale = [key for key in reviews if key not in keys]
    for stretch in found if args.all else new:
        mark = "reviewed" if stretch.key in reviews else "new     "
        tests = "; only tests without the ROM run it" if stretch.plain else ""
        print(f"{mark} src/gauntpy/game/{stretch.file}:{stretch.line} {stretch.function}: {stretch.where} "
              f"({stretch.statements}{tests})")
    for key in stale:
        print("stale review:", *key)
    if args.prune and stale:
        write_reviews({key: reason for key, reason in reviews.items() if key in keys})
        print(f"{len(stale)} stale reviews dropped")
        stale = []
    unrun = sum(stretch.statements for stretch in found)
    print(f"{unrun} of {total} statements run in no comparison, in {len(found)} stretches: "
          f"{len(new)} new, {len(stale)} stale reviews")
    return 1 if new or stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
