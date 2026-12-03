"""Which ROM comparisons and standing lockstep flights a change can reach, from the routines it models.

    python tools/affected.py                 # against HEAD: the working tree's changes
    python tools/affected.py --since main    # everything since main

Each changed line of ``src/gauntpy/game`` belongs to a function, and each function names the ROM
routines it models in its ``# ROM:`` tag. A function with no game-ROM reference (a helper or an
adapter) stands for its callers, followed up until they name one. ``tools/rom_coverage.py`` has
recorded which game-ROM blocks each standing flight runs, and each of ``check_all.py``'s other checks
(``rom_coverage.py checks``); one is affected when it runs any block of those routines. A check with
no recorded coverage, such as a MAME demo comparison, runs whenever game code changed.

A flight is deterministic: the same input on the same frame. When the changed code never runs in
a flight, gauntpy does there exactly what it did before, so the flight cannot change. Anything the
map cannot place selects every flight, with the reason: a change outside a function (a constant,
an import), a function nothing tagged reaches, or the harness or the pilot. A flight with no
recorded run is always flown. Tests, docs, host and render code select none, but render code and
the screen tools (``SCREEN``) select the screen comparison, ``check_all.py``'s "screens" check.

``--game-only`` sets the harness aside, for a change to it known to leave the existing flights as
they were, such as a new pilot mode: only the game code chooses, and new flights still fly.
"""

from __future__ import annotations

import ast
import bisect
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_REPO = _ROOT.parent
_GAME = "gauntpy/src/gauntpy/game/"
_COVERAGE = _ROOT / "check_all_out" / "coverage"
_REFERENCE = re.compile(r"game:0x([0-9A-Fa-f]+)")
# What the lockstep harness itself is made of: a change here can move every flight.
_HARNESS = {
    "gauntpy/tools/game_run.py", "gauntpy/tools/rom_exec.py", "gauntpy/tools/ram_map.py",
    "gauntpy/src/gauntpy/host/startup.py", "gauntpy/src/gauntpy/host/eeprom.py",
    "gauntpy/src/gauntpy/maze_rom.py", "gauntpy/src/gauntpy/assets.py",
}
# What draws the screen, or compares it with MAME's: a change here can move the screen check alone.
_RENDER = "gauntpy/src/gauntpy/render/"
SCREEN = {"gauntpy/tools/screen_check.py", "gauntpy/tools/mame_replay.py", "gauntpy/tools/mame_replay.lua"}


@dataclass
class Selection:
    """The flights to fly, the routines that chose them, and why everything was chosen if it was."""

    everything: list[str] = field(default_factory=list)     # reasons every flight is needed
    set_aside: list[str] = field(default_factory=list)      # harness changes --game-only ignored
    routines: set[int] = field(default_factory=set)         # game-ROM addresses the change models
    functions: set[str] = field(default_factory=set)        # gauntpy functions changed
    screen: list[str] = field(default_factory=list)         # changes only the screen check can see


@dataclass(frozen=True)
class _Function:
    path: str
    qualname: str
    first: int               # its first line, ROM tag comments included
    last: int
    refs: tuple[int, ...]    # game-ROM addresses its tag names
    calls: frozenset[str]    # the bare names it calls
    names: frozenset[str]    # every bare name it reads, module constants included


def _parse_diff(diff: str) -> dict[str, set[int] | None]:
    """Changed new-side line numbers per file from ``git diff -U0`` output."""
    changes: dict[str, set[int] | None] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = None if line == "+++ /dev/null" else line[6:]
            if path is not None:
                changes.setdefault(path, set())
        elif line.startswith("@@") and path is not None:
            # "@@ -a,b +c,d @@": a pure deletion (d == 0) still touches the line it sat after.
            start, _, count = line.split(" ")[2][1:].partition(",")
            lines = changes[path]
            assert lines is not None
            lines.update(range(int(start), int(start) + max(int(count) if count else 1, 1)))
    return changes


def changed_lines(since: str = "HEAD", repo: Path = _REPO) -> dict[str, set[int] | None]:
    """Changed line numbers per file against ``since``, working tree included; None is a new file."""
    diff = subprocess.run(["git", "diff", "-U0", "--no-color", since, "--", "gauntpy"], cwd=repo,
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout
    changes = _parse_diff(diff)
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "gauntpy"], cwd=repo,
                               capture_output=True, text=True, encoding="utf-8", check=True).stdout
    for path in untracked.splitlines():
        changes[path] = None
    return changes


def _functions(source: str, path: str) -> list[_Function]:
    lines = source.splitlines()
    found = []

    def visit(node: ast.AST, parents: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = (*parents, child.name)
                if not isinstance(child, ast.ClassDef):
                    first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                    while first > 1 and lines[first - 2].strip().startswith("# ROM: "):
                        first -= 1
                    # Each tag line is "# ROM: kind refs | note"; only the part before the bar names.
                    refs = tuple(int(match, 16) for tag in lines[first - 1:child.lineno - 1]
                                 for match in _REFERENCE.findall(tag.partition("|")[0]))
                    calls = frozenset(
                        n.func.id if isinstance(n.func, ast.Name) else n.func.attr
                        for n in ast.walk(child) if isinstance(n, ast.Call)
                        and isinstance(n.func, (ast.Name, ast.Attribute))
                    )
                    names = frozenset(n.id for n in ast.walk(child) if isinstance(n, ast.Name))
                    found.append(_Function(path, ".".join(name), first, child.end_lineno or child.lineno,
                                           refs, calls, names))
                visit(child, name)
            else:
                visit(child, parents)

    visit(ast.parse(source, filename=path), ())
    return found


def _module_statement(source: str, line: int) -> ast.stmt | None:
    """The top-level statement holding a line, or None for a blank or comment line."""
    for statement in ast.parse(source).body:
        first = min([statement.lineno, *(d.lineno for d in getattr(statement, "decorator_list", []))])
        if first <= line <= (statement.end_lineno or statement.lineno):
            return statement
    return None


def _game_functions(repo: Path) -> list[_Function]:
    functions = []
    for file in sorted((repo / _GAME).rglob("*.py")):
        path = file.relative_to(repo).as_posix()
        functions.extend(_functions(file.read_text(encoding="utf-8"), path))
    return functions


def select(changes: dict[str, set[int] | None], repo: Path = _REPO, game_only: bool = False) -> Selection:
    """The game-ROM routines the changes model, or the reasons every flight is needed.

    With ``game_only`` a harness change is noted rather than choosing everything.
    """
    selection = Selection()
    functions = _game_functions(repo)
    by_path: dict[str, list[_Function]] = {}
    for function in functions:
        by_path.setdefault(function.path, []).append(function)
    touched: list[_Function] = []
    for path, lines in sorted(changes.items()):
        if path.startswith(_RENDER) or path in SCREEN:
            selection.screen.append(path)
        if path in _HARNESS:
            (selection.set_aside if game_only else selection.everything).append(f"{path} is part of the harness")
            continue
        if not (path.startswith(_GAME) and path.endswith(".py")):
            continue                                  # tests, tools, docs, host, render
        if lines is None:
            selection.everything.append(f"{path} is new")
            continue
        inside = by_path.get(path, [])
        source = (repo / path).read_text(encoding="utf-8")
        for line in sorted(lines):
            # The innermost function holding the line.
            holders = [f for f in inside if f.first <= line <= f.last]
            if holders:
                touched.append(max(holders, key=lambda f: f.first))
                continue
            statement = _module_statement(source, line)
            if statement is None or isinstance(statement, (ast.Import, ast.ImportFrom)):
                continue          # blank, a comment, or an import: whatever uses it changed too
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                assigned = {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
                # A module constant stands for the functions that read it, in any module.
                touched.extend(f for f in functions if f.names & assigned)
                continue
            selection.everything.append(f"{path}:{line} is a module statement the map cannot place")
    # An untagged function stands for whoever calls it, up to the tagged ones.
    callers: dict[str, list[_Function]] = {}
    for function in functions:
        for name in function.calls:
            callers.setdefault(name, []).append(function)
    seen: set[str] = set()
    work = list(touched)
    while work:
        function = work.pop()
        key = f"{function.path}:{function.qualname}"
        if key in seen:
            continue
        seen.add(key)
        selection.functions.add(key)
        if function.refs:
            selection.routines.update(function.refs)
            continue
        up = callers.get(function.qualname.rsplit(".", 1)[-1], [])
        if not up:
            selection.everything.append(f"nothing tagged reaches {key}")
        work.extend(up)
    return selection


def _routine_starts(routines: set[int], blocks_map: list[dict]) -> list[int]:
    """The block starts of every mapped routine that holds one of these addresses."""
    starts: set[int] = set()
    for address in routines:
        holders = [r for r in blocks_map if r["entry"] == address
                   or any(start <= address < start + size for start, size in r["blocks"])]
        if not holders:
            # An address the map does not hold: the routine whose entry is nearest below it.
            below = [r for r in blocks_map if r["entry"] <= address]
            holders = [max(below, key=lambda r: r["entry"])] if below else []
        for routine in holders:
            starts.update(start for start, _ in routine["blocks"])
    return sorted(starts)


def flight_name(flight: tuple[str, ...]) -> str:
    """The name ``rom_coverage.py`` records a standing flight under."""
    return "_".join(arg.lstrip("-") for arg in flight)


def affected_flights(flights, selection: Selection, coverage: Path = _COVERAGE) -> tuple[list[int], list[str]]:
    """Indices into ``flights`` that the selection reaches, and notes on how they were chosen."""
    if selection.everything:
        return list(range(len(flights))), selection.everything
    unrecorded = [index for index, flight in enumerate(flights)
                  if not (coverage / f"run_{flight_name(flight)}.json").is_file()]
    if not selection.routines:
        return unrecorded, [f"no recorded run for {flight_name(flights[index])}" for index in unrecorded]
    block_map = coverage / "rom_blocks.json"
    if not block_map.is_file():
        return list(range(len(flights))), [f"no block map at {block_map}: run rom_coverage.py map"]
    starts = _routine_starts(selection.routines, json.loads(block_map.read_text())["routines"])
    chosen, notes = [], []
    for index, flight in enumerate(flights):
        run = coverage / f"run_{flight_name(flight)}.json"
        if not run.is_file():
            chosen.append(index)
            notes.append(f"no recorded run for {flight_name(flight)}")
            continue
        if _reaches(json.loads(run.read_text())["ran"], starts):
            chosen.append(index)
    return chosen, notes


def _reaches(ran: list[list[int]], starts: list[int]) -> bool:
    """Whether any recorded block span holds one of these block starts."""
    return any(bisect.bisect_left(starts, a) < bisect.bisect_left(starts, a + size) for a, size in ran)


def affected_checks(names: list[str], selection: Selection, coverage: Path = _COVERAGE) -> tuple[list[str], list[str]]:
    """The other checks the selection reaches, by the coverage their processes recorded under their names.

    The screen check also runs for a change to what draws the screen or compares it (``SCREEN``).
    """
    screens = [name for name in names if name == "screens" and selection.screen]
    if selection.everything:
        return list(names), []
    if not selection.routines:
        return screens, []
    block_map = coverage / "rom_blocks.json"
    if not block_map.is_file():
        return list(names), []
    starts = _routine_starts(selection.routines, json.loads(block_map.read_text())["routines"])
    ran: dict[str, list[list[int]]] = {}
    for run in coverage.glob("run_proc_*.json"):
        record = json.loads(run.read_text())
        ran.setdefault(record["name"], []).extend(record["ran"])
    chosen = [name for name in names
              if name not in ran or _reaches(ran[name], starts) or name in screens]
    unrecorded = [name for name in names if name not in ran]
    notes = [f"no recorded coverage for {', '.join(unrecorded)}: run whenever game code changes"] if unrecorded else []
    return chosen, notes


def main(argv: list[str] | None = None) -> int:
    import argparse

    sys.path.insert(0, str(_HERE))
    from check_all import _FLIGHTS

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", default="HEAD", help="the revision to compare the working tree with")
    parser.add_argument("--game-only", action="store_true",
                        help="set harness changes aside: only game code chooses, and new flights fly")
    args = parser.parse_args(argv)
    from check_all import _checks

    selection = select(changed_lines(args.since), game_only=args.game_only)
    chosen, notes = affected_flights(_FLIGHTS, selection)
    others = [name for name, _ in _checks([])]
    kept, check_notes = affected_checks(others, selection)
    notes += check_notes + [f"set aside: {note}" for note in selection.set_aside]
    print(f"{len(selection.functions)} gauntpy functions, {len(selection.routines)} ROM routines: "
          + " ".join(f"{a:#x}" for a in sorted(selection.routines)))
    for note in notes:
        print(f"  {note}")
    print(f"{len(kept)} of {len(others)} checks: {', '.join(kept)}")
    print(f"{len(chosen)} of {len(_FLIGHTS)} flights:")
    for index in chosen:
        print(f"  {' '.join(_FLIGHTS[index])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
