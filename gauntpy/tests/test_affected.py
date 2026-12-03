"""tools/affected.py: which standing flights a change can reach."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import affected  # noqa: E402

_MODULE = '''\
from .other import thing

LIMIT = 3


# ROM: direct game:0x41000 | The walker.
def walk(state):
    return step(state) + LIMIT


# ROM: helper | Shared by the walker and the runner.
def step(state):
    return 1


# ROM: direct game:0x42000 | The runner.
# ROM: part game:0x43000 | Its tail.
def run(state):
    return step(state)


# ROM: direct game:0x44000 | Reads nothing shared.
def rest(state):
    return 0
'''
_PATH = affected._GAME + "subsystems/sample.py"


def _repo(tmp_path: Path) -> Path:
    module = tmp_path / _PATH
    module.parent.mkdir(parents=True)
    module.write_text(_MODULE, encoding="utf-8")
    return tmp_path


def _line(text: str) -> int:
    return _MODULE.splitlines().index(text) + 1


class TestSelect:
    def test_a_tagged_function_names_its_routines(self, tmp_path):
        selection = affected.select({_PATH: {_line("    return step(state)")}}, _repo(tmp_path))
        assert selection.routines == {0x42000, 0x43000}
        assert not selection.everything

    def test_a_helper_stands_for_its_callers(self, tmp_path):
        selection = affected.select({_PATH: {_line("    return 1")}}, _repo(tmp_path))
        assert selection.routines == {0x41000, 0x42000, 0x43000}

    def test_a_module_constant_stands_for_its_readers(self, tmp_path):
        selection = affected.select({_PATH: {_line("LIMIT = 3")}}, _repo(tmp_path))
        assert selection.routines == {0x41000}

    def test_blank_comment_and_import_lines_choose_nothing(self, tmp_path):
        lines = {1, 2, _line("# ROM: helper | Shared by the walker and the runner.") - 1}
        selection = affected.select({_PATH: lines}, _repo(tmp_path))
        assert not selection.routines and not selection.everything

    def test_the_harness_and_a_new_module_need_every_flight(self, tmp_path):
        selection = affected.select({"gauntpy/tools/game_run.py": {1}, _PATH: None}, _repo(tmp_path))
        assert len(selection.everything) == 2

    def test_game_only_sets_the_harness_aside(self, tmp_path):
        changes = {"gauntpy/tools/game_run.py": {1}, _PATH: {_line("    return 0")}}
        selection = affected.select(changes, _repo(tmp_path), game_only=True)
        assert not selection.everything
        assert selection.set_aside == ["gauntpy/tools/game_run.py is part of the harness"]
        assert selection.routines == {0x44000}

    def test_tests_and_docs_choose_nothing(self, tmp_path):
        selection = affected.select({"gauntpy/tests/test_x.py": {1}, "gauntpy/ISSUES.md": {1}}, _repo(tmp_path))
        assert not selection.routines and not selection.everything

    def test_render_code_and_the_screen_tools_choose_the_screen_check_alone(self, tmp_path):
        changes = {"gauntpy/src/gauntpy/render/mobs.py": {1}, "gauntpy/tools/screen_check.py": {1}}
        selection = affected.select(changes, _repo(tmp_path))
        assert not selection.routines and not selection.everything
        assert selection.screen == ["gauntpy/src/gauntpy/render/mobs.py", "gauntpy/tools/screen_check.py"]


class TestAffectedFlights:
    _FLIGHTS = (("--seed", "1"), ("--seed", "2"), ("--seed", "3"))

    def _coverage(self, tmp_path: Path) -> Path:
        coverage = tmp_path / "coverage"
        coverage.mkdir()
        routines = [{"entry": 0x41000, "name": "walk", "blocks": [[0x41000, 8], [0x41010, 4]]},
                    {"entry": 0x42000, "name": "run", "blocks": [[0x42000, 6]]}]
        (coverage / "rom_blocks.json").write_text(json.dumps({"routines": routines}))
        # Flight 1 runs the walker's second block, flight 2 only the runner; flight 3 has no run.
        (coverage / "run_seed_1.json").write_text(json.dumps({"ran": [[0x41010, 4]]}))
        (coverage / "run_seed_2.json").write_text(json.dumps({"ran": [[0x42000, 6]]}))
        return coverage

    def test_a_flight_is_chosen_when_it_ran_any_block_of_the_routine(self, tmp_path):
        selection = affected.Selection(routines={0x41000})
        chosen, notes = affected.affected_flights(self._FLIGHTS, selection, self._coverage(tmp_path))
        assert chosen == [0, 2]
        assert notes == ["no recorded run for seed_3"]

    def test_an_interior_address_selects_the_routine_holding_it(self, tmp_path):
        selection = affected.Selection(routines={0x41012})
        chosen, _ = affected.affected_flights(self._FLIGHTS, selection, self._coverage(tmp_path))
        assert chosen == [0, 2]

    def test_nothing_modelled_flies_only_the_unrecorded_and_everything_flies_all(self, tmp_path):
        coverage = self._coverage(tmp_path)
        assert affected.affected_flights(self._FLIGHTS, affected.Selection(), coverage) == (
            [2], ["no recorded run for seed_3"])
        chosen, notes = affected.affected_flights(self._FLIGHTS, affected.Selection(everything=["why"]), coverage)
        assert chosen == [0, 1, 2] and notes == ["why"]

    def test_no_block_map_chooses_every_flight(self, tmp_path):
        chosen, notes = affected.affected_flights(self._FLIGHTS, affected.Selection(routines={1}), tmp_path)
        assert chosen == [0, 1, 2] and "no block map" in notes[0]


def test_the_diff_parser_reads_new_side_lines():
    diff = (
        "diff --git a/gauntpy/x.py b/gauntpy/x.py\n--- a/gauntpy/x.py\n+++ b/gauntpy/x.py\n"
        "@@ -3,0 +4,2 @@\n+a\n+b\n@@ -10 +12 @@\n-c\n+d\n@@ -20,3 +21,0 @@\n-e\n"
        "--- a/gauntpy/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-f\n"
    )
    assert affected._parse_diff(diff) == {"gauntpy/x.py": {4, 5, 12, 21}}


class TestAffectedChecks:
    _NAMES = ["level loads", "thief", "demo none"]

    def _coverage(self, tmp_path: Path) -> Path:
        coverage = tmp_path / "coverage"
        coverage.mkdir()
        routines = [{"entry": 0x41000, "name": "walk", "blocks": [[0x41000, 8]]},
                    {"entry": 0x42000, "name": "run", "blocks": [[0x42000, 6]]}]
        (coverage / "rom_blocks.json").write_text(json.dumps({"routines": routines}))
        # Two worker processes of one check, and one of another; the demo check records none.
        (coverage / "run_proc_1.json").write_text(json.dumps({"name": "level loads", "ran": [[0x41000, 8]]}))
        (coverage / "run_proc_2.json").write_text(json.dumps({"name": "level loads", "ran": [[0x42000, 6]]}))
        (coverage / "run_proc_3.json").write_text(json.dumps({"name": "thief", "ran": [[0x41000, 8]]}))
        return coverage

    def test_a_check_is_chosen_by_what_any_of_its_processes_ran(self, tmp_path):
        chosen, notes = affected.affected_checks(self._NAMES, affected.Selection(routines={0x42000}),
                                                 self._coverage(tmp_path))
        assert chosen == ["level loads", "demo none"]
        assert "demo none" in notes[0]

    def test_no_game_change_runs_no_check_and_the_harness_runs_all(self, tmp_path):
        coverage = self._coverage(tmp_path)
        assert affected.affected_checks(self._NAMES, affected.Selection(), coverage) == ([], [])
        assert affected.affected_checks(self._NAMES, affected.Selection(everything=["x"]), coverage)[0] == self._NAMES

    def test_a_render_change_runs_the_screen_check_and_a_game_change_runs_it_too(self, tmp_path):
        coverage = self._coverage(tmp_path)
        names = [*self._NAMES, "screens"]
        render = affected.Selection(screen=["gauntpy/src/gauntpy/render/mobs.py"])
        assert affected.affected_checks(names, render, coverage) == (["screens"], [])
        chosen, _ = affected.affected_checks(names, affected.Selection(routines={0x44000}), coverage)
        assert "screens" in chosen          # it records no coverage, so game code always runs it
