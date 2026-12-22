"""tools/python_coverage.py: what of gauntpy no ROM comparison runs, and the reasons kept for it."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import textwrap

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SPEC = importlib.util.spec_from_file_location("gauntpy_python_coverage", TOOLS / "python_coverage.py")
coverage = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = coverage
SPEC.loader.exec_module(coverage)

SOURCE = textwrap.dedent('''\
    def walk(state):
        """Words."""
        if state.a:
            return 1
        for cell in state.cells:
            if cell:
                state.b = 1
                state.c = 2
        return 0


    def never(state):
        state.a = 0
    ''')


def _found(ran, plain=frozenset(), source=SOURCE):
    found, total = coverage.stretches(source, "m.py", set(ran), set(plain))
    return [(s.function, s.where, s.line, s.statements) for s in found], total


def test_a_branch_nothing_ran_is_one_stretch_named_by_its_test():
    found, total = _found({3, 5, 6, 9, 13})
    assert found == [("walk", "if state.a", 4, 1), ("walk", "if cell", 7, 2)]
    assert total == 8


def test_a_function_nothing_entered_is_one_stretch():
    found, _ = _found({3, 4, 5, 6, 7, 8, 9})
    assert found == [("never", "the whole function", 13, 1)]


def test_what_follows_a_statement_that_always_left_is_named_after_it():
    found, _ = _found({3, 4, 13})
    assert found == [("walk", "after if state.a", 5, 5)]


def test_a_statement_over_several_lines_ran_if_any_of_them_did():
    source = "def f(a):\n    return (a +\n            1)\n"
    assert _found({3}, source=source) == ([], 1)


def test_branches_that_read_alike_are_numbered():
    source = "def f(a):\n    if a:\n        a = 1\n    if a:\n        a = 2\n"
    found, _ = _found({2, 4}, source=source)
    assert [where for _, where, _, _ in found] == ["if a", "if a (#2)"]
    assert {("f", "if a"), ("f", "if a (#2)")} <= coverage._places(source)


def test_every_name_a_stretch_can_have_is_a_place_in_the_source():
    """The stale-review test below rests on this: check it on every module, as if nothing or little ran."""
    for path in sorted(coverage._GAME.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        places = coverage._places(source)
        lines = range(1, source.count("\n") + 2)
        for ran in (set(), set(lines[::2]), set(lines[::3]), set(lines[::7])):
            for stretch in coverage.stretches(source, path.name, ran)[0]:
                assert (stretch.function, stretch.where) in places, stretch


def test_every_review_names_code_still_in_the_source():
    """The full run (check_all.py --flights 50) finds code newly unrun; a review left behind shows here."""
    assert coverage.misplaced_reviews() == [], "stale: run check_all.py --flights 50, then --prune"
    assert all(reason.strip() for reason in coverage.reviewed().values())


def test_a_recorded_process_writes_the_lines_it_ran(tmp_path):
    """Through start-up, as check_all.py's processes and their pool workers record."""
    env = {**os.environ, "GAUNTPY_LINE_COVERAGE": str(tmp_path), "PYTHONPATH": os.pathsep.join(
        (str(TOOLS / "record_lines"), str(TOOLS.parent / "src"), str(TOOLS)))}
    program = "from gauntpy.game import coords; coords.pack_slot(3, 4)"
    subprocess.run([sys.executable, "-c", program], env=env, check=True)
    ran = coverage._recorded(tmp_path, ("run",))["coords.py"]
    found, _ = coverage.stretches((coverage._GAME / "coords.py").read_text(encoding="utf-8"), "coords.py", ran)
    whole = {stretch.function for stretch in found if stretch.where == "the whole function"}
    assert "pack_slot" not in whole and "unpack_slot" in whole
