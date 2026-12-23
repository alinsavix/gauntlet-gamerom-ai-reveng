"""What `doc/02_os_rom.md` says the OS does, run on the OS ROM itself (S-321).

Only the claims that would surprise a reader: which high scores survive the power switch, and three
small bugs. The first is also asked of gauntpy (S-322); the rest only keep the chapter honest.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rom_exec  # noqa: E402

from gauntpy.game.state import GameState  # noqa: E402
from gauntpy.game.subsystems import eeprom, score  # noqa: E402

_EEPROM_PART = 0x802000
_WORK = 0x10E000                     # spare RAM for a caller's own buffers
_IMAGE = 0x10C000
_IMAGE_SIZE = 0xE6 + 4 * 20


def _boot(part: bytes) -> rom_exec.RomMachine:
    """The OS after ``eeprom_init`` (0x44E8) has loaded this EEPROM."""
    machine = rom_exec.RomMachine()
    machine.cpu.mem_write(0x47EC, struct.pack(">I", 1))        # the wait between two writes
    machine.cpu.mem_write(_EEPROM_PART, part)
    machine.cpu.mem_write(0x803008, b"\xff\xdf")               # self-test switch off
    machine.call(0x44E8, count=50_000_000)
    assert machine.halted
    # The OS keeps its image at the top of the stack, where the next call here would write over it.
    machine.cpu.mem_write(_IMAGE, bytes(machine.cpu.mem_read(machine.r32(0x904FFC), _IMAGE_SIZE)))
    machine.cpu.mem_write(0x904FFC, struct.pack(">I", _IMAGE))
    _finish_writes(machine)
    return machine


def _finish_writes(machine) -> None:
    for _ in range(20_000):
        if not machine.call(0x4802):                           # eeprom_check_busy
            return
        machine.call(0x432E)                                   # eeprom_process
    raise AssertionError("the EEPROM writes never finished")


def _scores(machine, character: int) -> list[int]:
    return [machine.r32(machine.call(0x39B0, character, rank)) for rank in range(10)]


def test_only_the_top_four_high_scores_survive_the_power_switch():
    machine = _boot(b"\xff" * 0x400)
    machine.call(0x3CF6, 12, machine.call(0x38C0, 12) & 0x7FFF)     # no factory reset waiting
    scores = [90000 - 100 * rank for rank in range(10)]
    for rank, value in enumerate(scores):
        machine.cpu.mem_write(_WORK, struct.pack(">I", value) + b"ABC")
        machine.call(0x3A7E, 1, rank, _WORK)
    _finish_writes(machine)
    assert _scores(machine, 1) == scores

    machine = _boot(bytes(machine.cpu.mem_read(_EEPROM_PART, 0x400)))
    assert _scores(machine, 1) == scores[:4] + [0] * 6
    machine.call(0x49BD0)                                           # the game's highscore_table_init
    factory = [machine.r32(0x57EBA + 80 + 8 * rank) for rank in range(10)]
    assert _scores(machine, 1) == scores[:4] + factory[4:]

    before, after = GameState(game_settings=0x6090), GameState()
    score.high_scores(before)
    for rank, value in enumerate(scores):
        score.write_high_score_entry(before, 1, rank, value, "ABC")
    eeprom.eeprom_write(before)
    after.eeprom_storage = before.eeprom_storage
    eeprom.eeprom_load_config(after)
    score.highscore_table_init(after)
    assert [[value for value, _ in ladder] for ladder in after.high_scores] == [
        _scores(machine, character) for character in range(4)]


def test_a_spoiled_coin_setting_counts_as_zero_not_as_free_play():
    machine = _boot(b"\xff" * 0x400)
    setting = _IMAGE + 0x0A
    for stored, expected in ((b"\x02\xfd", 3), (b"\x02\x55", 1), (b"\xe0\x1f", 0)):
        machine.cpu.mem_write(setting, stored)
        assert machine.call(0x3706) == expected


def test_one_full_histogram_bin_halves_every_players_row():
    machine = _boot(b"\xff" * 0x400)
    rows = _IMAGE + 0xE6
    machine.cpu.mem_write(rows, bytes([100]) * 80)
    machine.cpu.mem_write(rows + 40, b"\xff")
    machine.call(0x4038, 2, 1)
    assert bytes(machine.cpu.mem_read(rows, 80)) == bytes([50]) * 40 + b"\x80" + bytes([50]) * 39


def test_turning_a_line_backwards_loses_the_character_that_wraps():
    machine = rom_exec.RomMachine()
    machine.write_words(0x905000, range(0x800))
    machine.cpu.mem_write(_WORK, bytes([5, 3]) + struct.pack(">I", _WORK) + bytes(2))
    machine.call(0x2D74, _WORK)
    row = 3 * 64
    assert machine.read_words(0x905000 + 2 * row, 42) == (row, *range(row, row + 41))
    assert machine.r16(0x905000 + 2 * row - 2) == row + 41


def test_large_hex_numbers_ignore_the_padding_argument():
    drawn = []
    for padding in (0, 1):
        machine = rom_exec.RomMachine()
        machine.call(0x3310, 2, 2, 0x1A, 4, padding, 0x8000)
        drawn.append(machine.read_words(0x905000, 0x800))
    assert drawn[0] == drawn[1] and any(drawn[0])
