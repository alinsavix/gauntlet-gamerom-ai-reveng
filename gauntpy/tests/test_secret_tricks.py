"""The seventeen secret tricks: what the ROM's exit accepts, and what doc/06 calls each maze's."""

from __future__ import annotations

import csv
from pathlib import Path
import re

import pytest

from gauntpy.game.constants import MazeObjIds
from gauntpy.game.coords import native_v
from gauntpy.game.subsystems.level_transitions import player_exit_sequence
from gauntpy.game.subsystems.shot_damage import resolve_shot_hit

from test_rom_unplayed_code import _HERO, _call, _open_field, _rom, rom_exec

_DOC = Path(__file__).resolve().parents[2] / "doc"
_EXIT = _HERO + 1
_POISON = 0x25ED

#: doc/05 §3.17: the progress bytes that win at the exit, for the tricks decided there by progress.
_WINNING_PROGRESS = {
    5: lambda progress: 2 <= progress < 0x80, 6: lambda progress: 2 <= progress < 0x80,
    8: lambda progress: progress == 1,
    9: lambda progress: progress % 4 == 0, 13: lambda progress: progress % 4 == 0,
    11: lambda progress: progress == 0, 17: lambda progress: progress == 0,
    12: lambda progress: progress % 8 == 0, 14: lambda progress: progress % 8 == 0,
}


def _leave(trick: int, progress: int = 0, supershots: int = 0, it: int = -1, shoved: bool = False):
    """Hero 1 takes an exit on both sides; the winner each names, and hero 2's progress after."""
    state = _open_field()
    state.secret_trick_id, state.secret_player, state.current_player = trick, -1, 0
    state.secret_tricks_flags[0], state.player_it = progress, it
    state.players[0].supershot = supershots
    state.movement_type = 0 if shoved else 1
    state.mobs.create(_EXIT, tile=0x8001, hpos=((_EXIT & 31) * 16) << 7, vpos=native_v((_EXIT >> 5) * 16) << 7,
                      obj_type=int(MazeObjIds.EXIT), link_into_chain=False)
    machine = _rom(state)
    for address, value in ((0x904065, trick), (0x904063, 0xFF), (0x904872, progress), (0x905F68, supershots)):
        machine.w8(address, value)
    for address, value in ((0x9049DC, it & 0xFFFF), (0x904BF2, state.movement_type), (0x904876, 0)):
        machine.w16(address, value)
    # Stop once the winner is named: the rest looks up the next maze, which this RAM lacks.
    reached = []
    machine.cpu.hook_add(rom_exec.unicorn.UC_HOOK_CODE, lambda cpu, *_: (reached.append(True), cpu.emu_stop()),
                         begin=0x52C5E, end=0x52C5E)
    machine.call(0x52B40, 0, _EXIT, int(MazeObjIds.EXIT), count=500_000)
    assert reached
    player_exit_sequence(state, 0, _EXIT, int(MazeObjIds.EXIT))
    rom = bytes(machine.cpu.mem_read(0x904063, 1))[0], bytes(machine.cpu.mem_read(0x904873, 1))[0]
    assert rom == (state.secret_player & 0xFF, state.secret_tricks_flags[1])
    return rom[0] == 0, rom[1]


@pytest.mark.parametrize("trick", _WINNING_PROGRESS)
def test_the_progress_that_wins_a_trick_at_the_exit(trick):
    won = [value for value in range(256) if _leave(trick, value)[0]]
    assert won == [value for value in range(256) if _WINNING_PROGRESS[trick](value)]


def test_the_tricks_the_exit_decides_without_progress():
    assert [count for count in range(9, 14) if _leave(7, supershots=count)[0]] == [11, 12, 13]
    assert _leave(15, shoved=True)[0] and not _leave(15)[0]
    assert _leave(16, it=0) == (True, 1), "the first hero out marks the others"
    assert not _leave(16, it=1)[0] and not _leave(16, progress=1, it=0)[0]
    assert not any(_leave(trick)[0] for trick in (1, 2, 3, 4, 10)), "won when they happen, not at the exit"


@pytest.mark.parametrize("kind, picture, supershots, counted", [
    (MazeObjIds.FOOD_DESTRUCTABLE, 0x0963, 0, 1), (MazeObjIds.FOOD_DESTRUCTABLE, 0x0963, 3, 1),
    (MazeObjIds.FOOD_DESTRUCTABLE, _POISON, 0, 0), (MazeObjIds.FOOD_DESTRUCTABLE, _POISON, 3, 0),
    (MazeObjIds.FOOD_INVULN, 0x0963, 0, 0), (MazeObjIds.FOOD_INVULN, 0x0963, 3, 1),
])
def test_which_food_counts_for_watch_what_you_shoot(kind, picture, supershots, counted):
    """0x4B840 and 0x4B904: any food a shot destroys but poison; tough food takes a super shot."""
    state = _open_field()
    state.secret_trick_id, state.players[0].supershot = 5, supershots
    food = _HERO + 2
    hpos, vpos = ((food & 31) * 16 - 4) << 7, native_v((food >> 5) * 16) << 7
    state.mobs.create(food, tile=picture, hpos=hpos, vpos=vpos, obj_type=int(kind))
    state.mobs.create(1, tile=0x1234, hpos=hpos, vpos=vpos, obj_type=0, link_into_chain=False)
    machine = _rom(state)
    for address, value in ((0x904065, 5), (0x904872, 0), (0x905F68, supershots)):
        machine.w8(address, value)
    _call(machine, 0x4AF50, food, 0)
    resolve_shot_hit(state, food, 0)
    assert bytes(machine.cpu.mem_read(0x904872, 1))[0] == state.secret_tricks_flags[0] == counted


def test_the_maze_catalog_names_the_trick_in_each_header():
    with open(_DOC / "generated" / "maze_catalog.csv", encoding="utf-8") as table:
        header = {int(row["maze"]): int(row["secret_trick"], 16) for row in csv.DictReader(table)}
    names: dict[int, set[str]] = {}
    for line in (_DOC / "06_maze_catalog.md").read_text(encoding="utf-8").splitlines():
        row = re.match(r"\| (\d+) \| [^|]+ \| \d \| 0x\w+ \| ([^|]+) \|", line)
        if row:
            names.setdefault(header.pop(int(row[1])), set()).add(row[2])
    assert not header, "every maze has a row"
    names.pop(0)                                                         # the mazes with no trick
    assert {trick: len(used) for trick, used in names.items()} == dict.fromkeys(range(1, 18), 1)
    assert "Diet (no food)" in names[13] and "No Greedy (treasure)" in names[14]
    assert "Transport3 (into exit)" in names[3] and "Transport4 (through secret wall)" in names[4]
