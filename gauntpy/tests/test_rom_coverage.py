"""tools/rom_coverage.py: merging the translated blocks flights ran over the ROM's block map."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "rom_coverage.py"
_SPEC = importlib.util.spec_from_file_location("gauntpy_rom_coverage", _TOOL)
rom_coverage = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rom_coverage)

_ROUTINES = [
    {"entry": 0x40100, "name": "walked", "blocks": [[0x40100, 4], [0x40104, 6], [0x4010A, 2]]},
    {"entry": 0x40200, "name": "never", "blocks": [[0x40200, 8]]},
]


def test_a_translated_block_covers_every_mapped_block_it_runs_across():
    """One translated block can run on through several mapped blocks (no branch between them)."""
    text = rom_coverage.report([{"ran": [[0x40100, 10]]}], show=5, routines=_ROUTINES)
    assert "2 of 4 blocks run" in text
    assert "walked: 1 of 3 missed: 0x4010a" in text
    assert "0x40200 never (1 blocks)" in text


def test_known_unreachable_blocks_are_counted_apart():
    text = rom_coverage.report([{"ran": [[0x40100, 4]]}], show=5, routines=_ROUTINES,
                               unreachable={0x40104: "x"}, harness_only={0x40200: "y"})
    assert "1 blocks known unreachable and 1 run only on the real machine; 1 of the 2 others run (50.0%)" in text
    assert "walked: 1 of 3 missed: 0x4010a" in text
    assert "never (" not in text


def test_a_whole_routine_entry_covers_all_its_blocks():
    found = rom_coverage._classified(_ROUTINES, {}, {0x40100: "r"})
    assert found == {0x40100: "r", 0x40104: "r", 0x4010A: "r"}


def test_every_listed_block_is_a_mapped_block_with_a_reason():
    unreachable = {**rom_coverage._UNREACHABLE, **rom_coverage._UNREACHABLE_ROUTINES}
    harness = {**rom_coverage._HARNESS_ONLY, **rom_coverage._HARNESS_ROUTINES}
    assert set(unreachable.values()) <= set(rom_coverage._UNREACHABLE_REASONS)
    assert set(harness.values()) <= set(rom_coverage._HARNESS_REASONS)
    if rom_coverage._MAP.is_file():
        import json

        routines = json.loads(rom_coverage._MAP.read_text())["routines"]
        starts = {s for r in routines for s, _ in r["blocks"]}
        entries = {r["entry"] for r in routines}
        assert set(rom_coverage._UNREACHABLE) | set(rom_coverage._HARNESS_ONLY) <= starts
        assert set(rom_coverage._UNREACHABLE_ROUTINES) | set(rom_coverage._HARNESS_ROUTINES) <= entries


def test_runs_merge_and_a_block_ends_before_the_next_start():
    runs = [{"ran": [[0x40100, 4]]}, {"ran": [[0x4010A, 2], [0x40200, 8]]}]
    text = rom_coverage.report(runs, show=5, routines=_ROUTINES)
    assert "3 of 4 blocks run" in text
    assert "2 of 2 routines entered" in text
    assert "walked: 1 of 3 missed: 0x40104" in text


def test_the_narrowed_hook_records_what_the_full_one_does(monkeypatch):
    """A coverage flight stops calling Python for block starts it has seen; that must lose nothing."""
    import pytest

    rom_exec = rom_coverage._HERE / "rom_exec.py"
    spec = importlib.util.spec_from_file_location("gauntpy_rom_exec_for_coverage", rom_exec)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from gex.roms import SLAPSTIC_ROMS, _rom_dir

    if not (module.roms_available() and (_rom_dir() / SLAPSTIC_ROMS[0]).is_file()):
        pytest.skip("ROM files not available")
    argv = ["--pilot", "2", "--warp", "--seed", "142", "--frames", "2500"]
    monkeypatch.delenv("GAUNTPY_COVERAGE_FULL_HOOK", raising=False)
    narrowed = rom_coverage._flight("narrowed", argv)
    monkeypatch.setenv("GAUNTPY_COVERAGE_FULL_HOOK", "1")
    full = rom_coverage._flight("full", argv)
    assert narrowed["frames"] == full["frames"] == 2500
    assert narrowed["ran"] == full["ran"]
