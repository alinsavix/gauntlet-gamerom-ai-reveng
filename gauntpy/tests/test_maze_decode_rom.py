"""Finding, unpacking and scanning a maze, each against the ROM routine it is ported from.

``level_load_check`` compares whole level loads; these run one routine at a time.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("unicorn")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import rom_exec  # noqa: E402

from gauntpy.game import maze as gm  # noqa: E402
from gauntpy.game.constants import GameMode, MazeObjIds  # noqa: E402
from gauntpy.game.rng import GameRandom  # noqa: E402
from gauntpy.game.state import GameState  # noqa: E402

_MAZES = range(117)


def _machine(state: GameState, maze: int | None = None) -> rom_exec.RomMachine:
    """The ROM with ``state`` in its RAM and, if given, a maze's bank selected."""
    machine = rom_exec.RomMachine.from_state(state, reuse=True)
    machine.install_slapstic()
    machine.w16(0x904BFC, state.rng.seed & 0xFFFF)
    if maze is not None:
        machine.w16(0x904000, maze)
        machine.call(0x40D4E, maze, count=100_000)
        machine.call(0x43826, count=100_000)       # the switch takes effect only when this runs
        assert machine.halted
    return machine


def _pointer(machine: rom_exec.RomMachine) -> int:
    return int.from_bytes(bytes(machine.cpu.mem_read(0x904B88, 4)), "big")


def _differences(machine: rom_exec.RomMachine, state: GameState) -> list[str]:
    mobs = state.mobs
    out = []
    for name, table, ours in (
        ("picture", rom_exec._PICTURE, mobs.picture), ("hpos", rom_exec._HPOS, mobs.hpos),
        ("vpos", rom_exec._VPOS, mobs.vpos), ("link", rom_exec._LINK, mobs.link),
        ("state", rom_exec._STATE, mobs.state_link),
    ):
        rom = machine.read_words(table, 1024)
        out += [f"{name} {slot:#x}: ROM {rom[slot]:#x} PY {ours[slot] & 0xFFFF:#x}"
                for slot in range(1024) if rom[slot] != ours[slot] & 0xFFFF]
    if machine.r16(0x904BFC) != state.rng.seed & 0xFFFF:
        out.append("seed")
    if machine.r16(0x9049E0) != state.maze_player_start_slot:
        out.append("start slot")
    return out


def test_find_maze_leaves_the_roms_bank_and_pointer():
    for maze in _MAZES:
        machine = _machine(GameState(), maze)
        location = gm.find_maze(maze)
        # row10.bin's table adds the bank to each pointer; the split chips hold the window's address
        # (doc/08). The bank is the same either way, since the window repeats every 8 KiB.
        assert (_pointer(machine) - 0x38000) % 0x2000 == location.addr - 0x38000, maze
        record = gm.maze_record_read(location)
        assert bytes(machine.cpu.mem_read(_pointer(machine), len(record))) == record, maze


# Mirror H and V in every combination, each with wrap H off and on, which moves the mirror's base.
@pytest.mark.parametrize("wrap", [0x00, 0x20])
@pytest.mark.parametrize("mirror", [0x00, 0x04, 0x08, 0x0C])
def test_maze_decode_unpacks_every_maze_as_the_rom_does(mirror, wrap):
    for maze in _MAZES:
        level = (3, 14, 9999)[maze % 3]
        state = GameState(game_mode=GameMode.NORMAL, levelnum_current=level, mazenum_current=maze,
                          level_flags=mirror, level_flags_4=wrap, rng=GameRandom(0x1234 + maze))
        data = gm.maze_record_read(gm.find_maze(maze))
        state.playfield_wallpattern = data[5] & 0x0F
        machine = _machine(state, maze)
        machine.w16(0x904B5E, state.playfield_wallpattern)
        machine.call(0x4C1BC, _pointer(machine), count=5_000_000)
        assert machine.halted, maze
        gm.maze_decode(state, data)
        assert _differences(machine, state) == [], maze


@pytest.mark.parametrize("level", [7, 14, 9999])
@pytest.mark.parametrize("mirror", [0x00, 0x0C])
@pytest.mark.parametrize("object_type", [
    MazeObjIds.TILE_FLOOR, MazeObjIds.WALL_REGULAR, MazeObjIds.WALL_DESTRUCTABLE, MazeObjIds.EXIT,
    MazeObjIds.TREASURE, MazeObjIds.FOOD_INVULN, MazeObjIds.MONST_GHOST, MazeObjIds.MONST_SUPERSORC,
    MazeObjIds.DOOR_VERT,
])
def test_maze_tile_write_at_writes_a_column_as_the_rom_does(object_type, mirror, level):
    """0x4631C, on its own and over a record that is there already."""
    for start, count in ((0x1E5, 6), (0x3FF, 1), (0x2A0, 9)):
        state = GameState(game_mode=GameMode.NORMAL, levelnum_current=level, level_flags=mirror,
                          playfield_wallpattern=6, rng=GameRandom(0x4321))
        if object_type in gm._SOLID_WALL_MARKERS | gm._TILE_MARKERS:
            gm.maze_place_object(state, start - 0x20, MazeObjIds.KEY, 1)
        machine = _machine(state)
        machine.w16(0x904B5E, 6)
        returned = machine.call(0x4631C, start, int(object_type), count, count=500_000)
        assert machine.halted
        assert returned & 0xFFFF == gm.maze_tile_write_at(state, start, object_type, count)
        assert _differences(machine, state) == []


@pytest.mark.parametrize("mode", [gm.SCAN_PLAYER_START, gm.SCAN_EXITS, 1, 3, 200])
@pytest.mark.parametrize("fake", [0x00, 0x40])
def test_maze_scan_objects_picks_as_the_rom_does(mode, fake):
    """0x43D8C on whole mazes, as they stand before it runs: no exits, one, and many; no food, and more."""
    chosen = set()
    for maze in (0, 6, 13, 26, 52, 70, 101, 110):
        for seed in (1, 0xBEEF):
            state = GameState(game_mode=GameMode.NORMAL, levelnum_current=14, mazenum_current=maze,
                              level_flags_3=0x40, level_flags_4=fake, rng=GameRandom(seed),
                              exit_open_id=0x123)
            data = state.ptr_maze_data = gm.maze_record_read(gm.find_maze(maze))
            gm.maze_setupnew(state, data)
            machine = _machine(state)
            machine.w16(0x904A0A, state.exit_open_id)
            machine.write_words(0x900000, state.playfield_ram)
            machine.call(0x43D8C, mode & 0xFFFFFFFF, count=5_000_000)
            assert machine.halted
            gm.maze_scan_objects(state, mode)
            assert _differences(machine, state) == [], (maze, seed)
            assert machine.r8(0x90491E) == state.level_flags_3, (maze, seed)
            assert machine.r16(0x904A0A) == state.exit_open_id, (maze, seed)
            assert list(machine.read_words(0x900000, 4096)) == state.playfield_ram, (maze, seed)
            chosen.add((state.exit_open_id, state.maze_player_start_slot))
    assert mode > 0 or len(chosen) > 4
