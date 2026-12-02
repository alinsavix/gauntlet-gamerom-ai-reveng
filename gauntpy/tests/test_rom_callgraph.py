"""gauntpy's call graph keeps to the ROM's, and every difference has a recorded reason."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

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
