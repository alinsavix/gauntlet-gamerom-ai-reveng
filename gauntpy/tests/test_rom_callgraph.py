"""gauntpy's call graph keeps to the ROM's, and every difference has a recorded reason."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "rom_callgraph.py"
sys.path.insert(0, str(TOOL.parent))
SPEC = importlib.util.spec_from_file_location("gauntpy_rom_callgraph_tool", TOOL)
callgraph = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = callgraph
SPEC.loader.exec_module(callgraph)


def test_every_difference_from_the_roms_call_graph_is_reviewed():
    """A new missing or extra call fails until CALL_GRAPH_REVIEW.csv says why; so does a stale review."""
    found = {(row["routine"], row["kind"], row["callee"]) for row in callgraph.compare()
             if row["kind"] != "unported"}
    reviewed = set(callgraph._reviewed())
    assert sorted(found - reviewed) == [], "unreviewed: run tools/rom_callgraph.py"
    assert sorted(reviewed - found) == [], "stale reviews: the difference is gone, so is its reason"


def test_a_register_call_is_the_address_loaded_before_it():
    """movea.l #0x4AD76,a2 then jsr (a2): the compiler's way of calling sound_play repeatedly."""
    ops = [
        {"addr": 0x46654, "bytes": "247c0004ad76"},      # movea.l #0x4ad76, a2
        {"addr": 0x46676, "bytes": "4e92"},              # jsr (a2)
        {"addr": 0x46680, "bytes": "2f3c000408a0"},      # move.l #0x408a0, -(a7)
    ]
    assert callgraph._register_calls(ops) == [(0x46676, 0x4AD76), (0x46680, 0x408A0)]


def test_shared_code_belongs_to_the_entry_the_game_uses():
    """pf_floor_draw_xy and refresh_tile_visual both branch past a later entry's prologue into code
    they share. pf_floor_update (0x5E892) is called, so it keeps its body; the legacy entry at
    0x5F644 is referenced by nothing, so the redraw is refresh_tile_visual's (0x5F5A0)."""
    reached = {0x5E946: {0x5E888, 0x5E892}, 0x5F666: {0x5F598, 0x5F5A0, 0x5F644}}
    referenced = {0x5E888, 0x5E892, 0x5F598, 0x5F5A0}
    assert callgraph.instruction_owner(0x5E946, reached, referenced) == 0x5E892
    assert callgraph.instruction_owner(0x5F666, reached, referenced) == 0x5F5A0


def test_a_jump_table_destination_counts_as_referenced():
    """Nothing calls or jumps to a jump-table arm by itself, but its table is a reference: arm 1 of
    richest_player_tie_jumptbl (0x4FE28) keeps its code from the routine that dispatches to it."""
    if not (callgraph._REPO / "row76.bin").exists():
        pytest.skip("needs the game ROM, row76.bin")
    referenced = callgraph.referenced_entries(set())
    assert 0x4FE28 in referenced
    reached = {0x4FE30: {0x4FDB0, 0x4FE28}}
    assert callgraph.instruction_owner(0x4FE30, reached, referenced | {0x4FDB0}) == 0x4FE28
