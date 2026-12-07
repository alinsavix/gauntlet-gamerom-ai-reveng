"""What gauntpy's functions read, write and test keeps to the ROM's routines, and every difference
has a recorded reason. The comparison runs from ROM_DATA_ACCESS.csv, without radare2."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import sys

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "rom_dataflow.py"
sys.path.insert(0, str(TOOL.parent))
SPEC = importlib.util.spec_from_file_location("gauntpy_rom_dataflow_tool", TOOL)
dataflow = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = dataflow
SPEC.loader.exec_module(dataflow)

NAMES = {entry[1] for entry in dataflow.ram_map.FIELDS + dataflow.ram_map.CONVERTED}


def test_every_data_flow_difference_is_reviewed():
    """A new missing or extra read, write or test fails until DATA_FLOW_REVIEW.csv says why; so does a stale review."""
    found, _ = dataflow.compare()
    found = {(row["routine"], row["kind"], row["mode"], row["field"]) for row in found}
    reviewed = set(dataflow._reviewed())
    assert sorted(found - reviewed) == [], "unreviewed: run tools/rom_dataflow.py"
    assert sorted(reviewed - found) == [], "stale reviews: the difference is gone, so is its reason"


def _python(source: str) -> dict[str, set[str]]:
    node = ast.parse(source).body[0]
    return {field: modes for field, modes in dataflow.function_access(node, NAMES).items() if field[0] not in "@^"}


def test_a_field_is_read_off_the_record_that_holds_it():
    """A saved EEPROM image's two_player_mode is what was stored, not the game's."""
    found = _python("def f(state, image):\n    if image.two_player_mode is not None:\n        state.two_player_mode = 1\n")
    assert found == {"two_player_mode": {"write"}}


def test_a_conversion_carries_its_argument_to_the_branch():
    found = _python("def f(state, player):\n    magic = bool(player.powers & 0x20)\n    if magic:\n        pass\n")
    assert "test" in found["powers"]


def test_a_value_passed_to_a_call_in_a_condition_is_not_tested():
    """``if f(cell)`` tests what f returns, as the ROM tests the register a jsr leaves."""
    found = _python("def f(state):\n    if lookup(state, state.thief_current_pos):\n        pass\n")
    assert found == {"thief_current_pos": {"read"}}


def test_an_element_stored_through_a_local_name_for_a_field_is_a_write():
    found = _python("def f(state):\n    flags = state.secret_tricks_flags\n    flags[0] = 1\n")
    assert found["secret_tricks_flags"] >= {"write"}


def test_enumerate_hands_the_field_to_the_element_not_the_index():
    element = _python("def f(state):\n    for channel, position in enumerate(state.door_endpoint_pos):\n"
                      "        if position == 0:\n            pass\n")
    assert "test" in element["door_endpoint_pos"]
    index = _python("def f(state):\n    for channel, position in enumerate(state.door_endpoint_pos):\n"
                    "        if channel == 2:\n            pass\n")
    assert "test" not in index["door_endpoint_pos"]


def test_a_word_of_another_name_is_the_same_field():
    """ram_map: pending_character is the same word as character."""
    assert dataflow.aliases()["pending_character"] == "character"


def test_an_index_into_a_tables_first_element_names_the_table():
    """``btst #2,1(a2,d0.w)`` with a2 = 0x9048E0 tests the low byte of each hero's powers word (0x521B8)."""
    fields, arrays = dataflow.field_bytes(), dataflow.field_bytes(arrays=True)
    row = {"address": "0x9048E1", "size": "1", "indexed": "1"}
    assert dataflow._row_fields(row, fields, arrays) == {"powers"}


def test_a_long_read_is_one_read_of_the_fields_it_covers():
    """``move.l $90491c.l,d0`` reads the four level-flag bytes at once (0x43FB0); gauntpy reading any matches it."""
    roms = dataflow.rom_crosswalk.load_rom_inventory(dataflow._REPO)
    _, _, reads = dataflow.rom_access(roms)
    flags = frozenset(("level_flags", "level_flags_2", "level_flags_3", "level_flags_4"))
    assert flags in reads["game:0x43F68"]["level_flags"]


def test_a_test_reads_what_it_tests():
    assert dataflow._MATCHED["read"] == {"read", "test"}
    assert dataflow._MATCHED["test"] == {"test"}


def test_the_helpers_left_out_as_reads_by_address_still_exist():
    """A renamed helper would quietly count again: every name in _BY_ADDRESS is a gauntpy function."""
    symbols = {function.symbol for function in dataflow.rom_crosswalk.load_python_inventory(dataflow._REPO)}
    assert dataflow._BY_ADDRESS <= symbols


def _rom(ops: list[tuple[int, str]], traced=None) -> set[tuple[int, int, int, str, bool]]:
    pytest.importorskip("capstone")
    return set(dataflow._accesses([(at, bytes.fromhex(code)) for at, code in ops], traced))


def test_movea_of_an_immediate_loads_a_pointer_and_of_an_address_reads_it():
    """radare2 prints 2X7C and 2X79 alike (doc/03 section 4.6); capstone marks the immediate."""
    pointer = _rom([(0x42F94, "267c00904010"), (0x42FFA, "3013")])       # movea.l #$904010,a3; move.w (a3),d0
    assert (0x42FFA, 0x904010, 2, "read", False) in pointer
    loaded = _rom([(0x42F94, "267900904010"), (0x42FFA, "3013")])        # movea.l $904010.l,a3; move.w (a3),d0
    assert {access[1] for access in loaded if access[0] == 0x42FFA} == set()
    assert (0x42F94, 0x904010, 4, "read", False) in loaded           # a long, read where it stands


def test_a_traced_operand_takes_only_its_own_kind_of_access():
    """``move.b $904011.l,(a0)``: the flight saw the read of 0x904011 and the write through a0."""
    traced = {0x431A0: {(0x904011, 1, False), (0x904B8E, 1, True)}}
    found = _rom([(0x431A0, "10b900904011")], traced)
    assert (0x431A0, 0x904B8E, 1, "write", False) in found
    assert (0x431A0, 0x904011, 1, "write", False) not in found
