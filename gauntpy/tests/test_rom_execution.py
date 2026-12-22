"""gauntpy against the original routines, executed under Unicorn (tools/rom_exec.py)."""

from __future__ import annotations

import copy
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

from gauntpy.game.constants import Character, GameMode, MazeObjIds, PlayerPower, PlayerStatus
from gauntpy.game.coords import encode_vpos_at_y, native_v
from gauntpy.game.state import GameState
from gauntpy.game.subsystems import input as gin
from gauntpy.game.maze import maze_place_object, reset_and_load_level
from gauntpy.game.subsystems.camera import scroll_to_slot
from gauntpy.game.subsystems import player_items
from gauntpy.game.subsystems import player_movement
from gauntpy.game.subsystems import player_transport
from gauntpy.game.subsystems import players as gp
from gauntpy.game.subsystems.monster_shooting import monster_create_shot
from gauntpy.game.subsystems.shot_effects import shot_impact_spawn
from gauntpy.game.subsystems.player_movement import player_try_move

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "rom_exec.py"
if "gauntpy_rom_exec" in sys.modules:       # one copy per process: it keeps the coverage record
    rom_exec = sys.modules["gauntpy_rom_exec"]
else:
    _SPEC = importlib.util.spec_from_file_location("gauntpy_rom_exec", _TOOL)
    rom_exec = importlib.util.module_from_spec(_SPEC)
    sys.modules[_SPEC.name] = rom_exec
    _SPEC.loader.exec_module(rom_exec)


def _cell(row: int, col: int) -> int:
    return (row << 5) | col


def _hero(state: GameState, index: int, slot: int, **fields):
    player = state.players[index]
    player.status = PlayerStatus.ALIVE_HERE
    player.mob_slot = slot
    player.health = fields.pop("health", 500)
    for name, value in fields.items():
        setattr(player, name, value)
    state.mobs.create(
        slot, tile=0x1E0D,
        hpos=((slot & 0x1F) * 16 - 4) << 7,
        vpos=native_v((slot >> 5) * 16) << 7,
        obj_type=int(MazeObjIds.PLAYERSTART), state=index,
    )
    state.level_flags_4 |= 0x80
    return player


def _wall(state: GameState, slot: int) -> None:
    state.mobs.create(
        slot, tile=0x8000, hpos=((slot & 31) * 16) << 7,
        vpos=encode_vpos_at_y((slot >> 5) * 16),
        obj_type=int(MazeObjIds.WALL_REGULAR), link_into_chain=False,
    )


def _movable(state: GameState, slot: int, dx: int = 0) -> None:
    state.mobs.create(
        slot, tile=0x20F6, hpos=(((slot & 31) * 16 + dx) << 7) & 0xFFFF,
        vpos=encode_vpos_at_y((slot >> 5) * 16),
        obj_type=int(MazeObjIds.WALL_MOVABLE),
    )


def _step_both(state: GameState, delta: int, watch: list[int] = ()):
    """One move from the same state in the ROM and in gauntpy."""
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = rom_exec.player_try_move(machine, state, 0, delta)
    hero = machine.player_slot(0)
    rom = (result, hero, machine.hpos(hero) & ~0xF, machine.vpos(hero))
    rom += tuple((machine.hpos(s), machine.vpos(s)) for s in watch)
    python_result = player_try_move(state, 0, delta, 0)
    hero = state.players[0].mob_slot
    python = (python_result & 0xFFFF, hero, state.mobs.hpos[hero] & ~0xF, state.mobs.vpos[hero])
    python += tuple((state.mobs.hpos[s], state.mobs.vpos[s]) for s in watch)
    return rom, python


# --- doors ---------------------------------------------------------------------

@pytest.mark.parametrize("door_state,keys", [(10, 0), (10, 1), (5, 0), (15, 0)])
def test_walking_into_a_door_matches_the_rom(door_state, keys):
    door = _cell(4, 5)
    state = GameState()
    state.mobs.link[door] = int(MazeObjIds.DOOR_HORIZ) << 10
    state.mobs.set_state(door, door_state)
    state.mobs.picture[door] = 1
    _hero(state, 0, _cell(5, 5), keysnum=keys)
    for step in range(16):
        rom, python = _step_both(state, gin.JOY_UP)
        assert rom == python, step


_DOOR_PICTURES = {1: 0x9D18, 2: 0x9D3C, 3: 0x9D7C}


@pytest.mark.parametrize("centre", [1, 2, 3])
def test_drawing_a_door_by_its_neighbours_matches_the_rom(centre):
    """0x5F880 for each class of door, with door neighbours on any of its four sides.

    A junction left with doors only to its left and right is drawn as a horizontal door
    (0x5F922-0x5F936), as happens when a door opens out of a T.
    """
    import random

    from gauntpy.game.subsystems.maze_objects import pf_door_draw_xy

    rng = random.Random(centre)
    door = _cell(12, 12)
    for sides in range(16):
        for _ in range(3):
            state = GameState(game_mode=GameMode.NORMAL)
            # Walls round the edge of a 5x5 block, some of them, for the orientation selector.
            for row in range(10, 15):
                for col in range(10, 15):
                    if abs(row - 12) + abs(col - 12) > 1 and rng.random() < 0.4:
                        _wall(state, _cell(row, col))
            state.mobs.create(door, tile=_DOOR_PICTURES[centre], hpos=(12 * 16) << 7,
                              vpos=native_v(12 * 16) << 7, obj_type=int(MazeObjIds.DOOR_HORIZ))
            for bit, (dr, dc) in enumerate(((-1, 0), (0, 1), (1, 0), (0, -1))):
                if sides >> bit & 1:
                    cell = _cell(12 + dr, 12 + dc)
                    state.mobs.create(cell, tile=_DOOR_PICTURES[rng.choice((1, 2, 3))],
                                      hpos=((12 + dc) * 16) << 7, vpos=native_v((12 + dr) * 16) << 7,
                                      obj_type=int(MazeObjIds.DOOR_HORIZ))
            machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
            machine.call(0x5F880, 12, 12, centre, count=200_000)
            assert machine.halted
            pf_door_draw_xy(state, door)
            assert machine.record(door) == _python_record(state, door), sides


# --- movable walls -------------------------------------------------------------

_PUSHES = {
    "up-free": (gin.JOY_UP, [(4, 5, 0)], []),
    "up-slide-right": (gin.JOY_UP, [(4, 5, 0)], [(3, 4), (3, 5), (3, 6)]),
    "up-slide-left": (gin.JOY_UP, [(4, 5, -6)], [(3, 3), (3, 4), (3, 5), (3, 6)]),
    "up-all-blocked": (
        gin.JOY_UP, [(4, 5, 0)],
        [(3, 4), (3, 5), (3, 6), (4, 6), (5, 6), (4, 4), (5, 4)],
    ),
    "right-free": (gin.JOY_RIGHT, [(5, 6, 0)], []),
    "right-both-blocked": (gin.JOY_RIGHT, [(5, 6, 0)], [(4, 7), (5, 7), (6, 7)]),
    "left-all-blocked": (
        gin.JOY_LEFT, [(5, 4, 0)],
        [(4, 3), (5, 3), (6, 3), (4, 4), (6, 4), (4, 5), (6, 5)],
    ),
    "down-slide": (gin.JOY_DOWN, [(6, 5, 0)], [(7, 4), (7, 5), (7, 6)]),
}


def _movable_walls(reader, slots=range(32, 1024)):
    return {s: (reader.hpos(s), reader.vpos(s)) for s in slots if reader.picture(s) == 0x20F6}


@pytest.mark.parametrize("name", _PUSHES)
def test_pushing_a_movable_wall_matches_the_rom(name):
    delta, movables, walls = _PUSHES[name]
    state = GameState()
    _hero(state, 0, _cell(5, 5))
    for row, col, dx in movables:
        _movable(state, _cell(row, col), dx)
    for row, col in walls:
        _wall(state, _cell(row, col))
    for step in range(12):
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        result = rom_exec.player_try_move(machine, state, 0, delta)
        rom_hero = machine.player_slot(0)
        rom_walls = _movable_walls(machine)
        python_result = player_try_move(state, 0, delta, 0)
        hero = state.players[0].mob_slot
        python_walls = {
            s: (state.mobs.hpos[s], state.mobs.vpos[s])
            for s in range(32, 1024) if state.mobs.picture[s] == 0x20F6
        }
        assert (result, rom_hero, machine.hpos(rom_hero) & ~0xF, machine.vpos(rom_hero)) == (
            python_result & 0xFFFF, hero, state.mobs.hpos[hero] & ~0xF, state.mobs.vpos[hero],
        ), step
        assert rom_walls == python_walls, step


@pytest.mark.parametrize("wall_row,delta", [
    (31, gin.JOY_UP | gin.JOY_LEFT), (31, gin.JOY_LEFT), (31, gin.JOY_DOWN | gin.JOY_LEFT),
    (31, gin.JOY_UP | gin.JOY_RIGHT), (1, gin.JOY_DOWN | gin.JOY_LEFT), (1, gin.JOY_LEFT),
])
def test_a_movable_wall_held_by_the_edge_matches_the_rom(wall_row, delta):
    """A push over the maze's edge leaves 0 in D1 (0x5E11A, 0x5E1E4), and the wall arm then asks which side
    of the hero cell 0 is on: no diagonal flank of one standing here, so it nudges nobody."""
    left = delta & gin.JOY_LEFT
    inward = -1 if wall_row == 31 else 1
    for offset in range(1, 16):
        state = GameState()
        hero = _cell(wall_row + inward, 2)
        _hero(state, 0, hero)
        state.mobs.vpos[hero] = (state.mobs.vpos[hero] + ((inward * offset) << 7)) & 0xFFFF
        column = 1 if left else 3
        _movable(state, _cell(wall_row, column))
        _wall(state, _cell(wall_row, 0 if left else 4))
        for step in range(8):
            rom, python = _step_both(state, delta, watch=[_cell(wall_row, column)])
            assert rom == python, (offset, step)


@pytest.mark.parametrize("name", ["up-free", "right-free", "down-slide"])
def test_a_pushed_movable_wall_takes_the_walk_marker_along_as_the_rom_does(name):
    """0x427DC-0x427E4: the wall is the monster walk's marker, so the marker moves with it."""
    delta, movables, walls = _PUSHES[name]
    state = GameState()
    _hero(state, 0, _cell(5, 5))
    for row, col, dx in movables:
        _movable(state, _cell(row, col), dx)
    for row, col in walls:
        _wall(state, _cell(row, col))
    wall = _cell(*movables[0][:2])
    state.monster_iter_ptr = wall
    moved = 0
    for step in range(24):
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        machine.w16(0x904A60, 2 * state.monster_iter_ptr)
        hits = machine.count_calls(0x427E4)
        rom_exec.player_try_move(machine, state, 0, delta)
        player_try_move(state, 0, delta, 0)
        assert _movable_walls(machine) == {
            s: (state.mobs.hpos[s], state.mobs.vpos[s])
            for s in range(32, 1024) if state.mobs.picture[s] == 0x20F6
        }, step
        assert machine.r16(0x904A60) >> 1 == state.monster_iter_ptr, step
        moved += hits[0]
    assert moved and state.monster_iter_ptr != wall
    assert state.mobs.picture[state.monster_iter_ptr] == 0x20F6


# --- shoves --------------------------------------------------------------------

@pytest.mark.parametrize("obj_type,picture", [
    (MazeObjIds.KEY, 0x0AFC), (MazeObjIds.WALL_MOVABLE, 0x20F6),
])
def test_a_shove_into_an_occupied_cell_matches_the_rom(obj_type, picture):
    state = GameState()
    mover = _hero(state, 0, _cell(5, 5), character=Character.WARRIOR)
    target = _hero(state, 1, _cell(5, 6), character=Character.WIZARD)
    state.mobs.hpos[mover.mob_slot] = (83 << 7) | 0x0C
    state.mobs.hpos[target.mob_slot] = (99 << 7) | 0x0D
    occupied = _cell(5, 7)
    state.mobs.create(
        occupied, tile=picture, hpos=(7 * 16) << 7,
        vpos=native_v(5 * 16) << 7, obj_type=int(obj_type),
    )
    for step in range(3):
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        result = rom_exec.player_try_move(machine, state, 0, gin.JOY_RIGHT)
        shoved = machine.player_slot(1)
        rom = (
            result, machine.player_slot(0), shoved, machine.hpos(shoved) & ~0xF,
            machine.keys(1), machine.picture(occupied),
        )
        python_result = player_try_move(state, 0, gin.JOY_RIGHT, 0)
        python = (
            python_result & 0xFFFF, mover.mob_slot, target.mob_slot,
            state.mobs.hpos[target.mob_slot] & ~0xF, target.keysnum,
            state.mobs.picture[occupied],
        )
        assert rom == python, step


@pytest.mark.parametrize("movement_type", [1, 2])
@pytest.mark.parametrize("delta,row,col", [
    (gin.JOY_RIGHT, 5, 6), (gin.JOY_LEFT, 5, 4), (gin.JOY_DOWN, 6, 5), (gin.JOY_UP, 4, 5)])
def test_walking_into_a_record_in_the_movers_own_colour_matches_the_rom(delta, row, col, movement_type):
    """0x41D88 and its siblings take the palette less 0xC as the hero hit, with no test that it is
    not the mover: a thief whose record carries hero 0's palette is hero 0 to hero 0, which shoves
    itself, reports the step and moves nowhere. Seeds 12437 and 12545."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    hero = _hero(state, 0, _cell(5, 5), coin_count=1)
    state.mobs.hpos[hero.mob_slot] |= 0x0C
    copy_cell = _cell(row, col)
    state.mobs.create(copy_cell, tile=0x0E48, hpos=((col * 16 - 4) << 7) | 0x0C,
                      vpos=encode_vpos_at_y(row * 16), obj_type=int(MazeObjIds.PLAYERSTART))
    state.movement_type = movement_type
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()
    result = rom_exec.player_try_move(machine, state, 0, delta, movement_type)
    assert machine.halted
    ours = player_try_move(state, 0, delta, 0)
    assert (result, machine.player_slot(0), machine.record(hero.mob_slot), machine.record(copy_cell),
            machine.r16(0x904BF2)) == (
        ours & 0xFFFF, hero.mob_slot, _python_record(state, hero.mob_slot), _python_record(state, copy_cell),
        state.movement_type & 0xFFFF)
    if movement_type == 2:                       # as main_move_players calls it: the step is reported
        assert result & delta == 0


# --- key piles and death drops -------------------------------------------------

def _python_record(state: GameState, slot: int):
    mobs = state.mobs
    return (mobs.picture[slot], mobs.hpos[slot], mobs.vpos[slot], mobs.obj_type(slot), mobs.state(slot))


@pytest.mark.parametrize("keys,potions,pile", [
    (2, 1, 5), (6, 4, 3), (0, 0, 0), (3, 0, 2), (10, 1, 4),
])
def test_collecting_a_key_pile_matches_the_rom(keys, potions, pile):
    state = GameState()
    player = _hero(state, 0, _cell(9, 9), keysnum=keys, potionsnum=potions)
    state.level_players_active = 1
    slot = 92
    state.mobs.create(
        slot, tile=0x1D76, hpos=((slot << 11) - 0x1FF) & 0xFFFF,
        vpos=(((slot & 0x3E0) ^ 0x3E0) << 6) + 0x11,
        obj_type=int(MazeObjIds.KEY), state=pile,
    )
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x511AC, slot, 0)
    assert machine.halted
    python_result = player_items.player_tile_interact(state, slot, 0)
    assert (result, machine.keys(0), machine.record(slot)) == (
        python_result & 0xFFFFFFFF, player.keysnum, _python_record(state, slot),
    )


@pytest.mark.parametrize("keys", [0, 1, 5])
def test_the_death_drop_matches_the_rom(keys):
    state = GameState(game_mode=GameMode.NORMAL)
    slot = _cell(10, 10)
    _hero(state, 0, slot, health=0, keysnum=keys, coin_count=1)
    state.mobs.hpos[slot] = (163 << 7) | 0x0C
    state.mobs.vpos[slot] = native_v(158) << 7
    state.level_players_active = 1
    state.frame_counter = 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x466F6)
    assert machine.halted
    gp.main_health_countdown(state)
    assert machine.record(slot) == _python_record(state, slot)


@pytest.mark.parametrize("hero", [0, 3])
def test_a_hero_dying_under_a_transport_sparkle_matches_the_rom(hero):
    """0x4696E-0x46992: the sparkle in slot 0x19 plus the player goes with the hero."""
    state = GameState(game_mode=GameMode.NORMAL)
    slot = _cell(10, 10)
    _hero(state, hero, slot, health=0, coin_count=1)
    state.mobs.hpos[slot] = (163 << 7) | (0x0C + hero)
    state.mobs.vpos[slot] = native_v(158) << 7
    state.level_players_active = 1
    state.frame_counter = 1
    sparkle = 0x19 + hero
    state.mobs.insert(sparkle, depth_key=slot)
    state.mobs.picture[sparkle] = 0x1E80
    state.mobs.hpos[sparkle], state.mobs.vpos[sparkle] = state.mobs.hpos[slot], state.mobs.vpos[slot]
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x466F6)
    assert machine.halted
    gp.main_health_countdown(state)
    assert state.mobs.picture[sparkle] == 0 and not state.mobs.is_linked(sparkle)
    for record in (slot, sparkle):
        assert machine.record(record) == _python_record(state, record), hex(record)
    assert [machine.r16(rom_exec._LINK + 2 * s) & 0x3FF for s in state.mobs.iter_chain()] == [
        state.mobs.link[s] & 0x3FF for s in state.mobs.iter_chain()]


@pytest.mark.parametrize("level,maze,next_maze,survivor,bonus", [
    (1, 8, 9, False, 6),
    (5, 40, 41, False, 6),
    (6, 40, 41, False, 6),      # the rotation's resume position is recorded
    (6, 0x68, 41, False, 6),    # a treasure room gives way to the next maze first
    (9, 40, 41, True, 1),
    (9, 40, 41, True, 2),       # one hero left: the survivor's bonus falls to 1
    (9, 40, 41, True, 6),
    (9, 0x68, 41, True, 6),     # the game is not over, so nothing is recorded
])
def test_the_death_blocks_game_state_matches_the_rom(level, maze, next_maze, survivor, bonus):
    state = GameState(game_mode=GameMode.NORMAL)
    dead, live = _cell(10, 10), _cell(14, 14)
    _hero(state, 0, dead, health=0, coin_count=1)
    state.level_players_active = 1
    if survivor:
        _hero(state, 1, live, health=500, coin_count=1, bonusmult=bonus)
        state.level_players_active = 2
    state.levelnum_current, state.mazenum_current = level, maze
    state.maze_next, state.maze_number = next_maze, 5
    state.secret_player = 2
    state.attract_timer = 0xFFFF
    state.frame_counter = 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w16(0x904004, level)
    machine.w16(0x904000, maze)
    machine.w16(0x904B54, next_maze)
    machine.w16(0x904010, 5)
    machine.w8(0x904063, 2)
    machine.w16(0x904B7C, 0xFFFF)
    machine.w16(0x90490E + 2, state.players[1].bonusmult)
    machine.call(0x466F6)
    assert machine.halted
    gp.main_health_countdown(state)
    assert (
        machine.r16(0x904928), machine.r16(0x904000), machine.r16(0x904010),
        machine.r8(0x904063), machine.r16(0x904B7C), machine.r16(0x90490E + 2),
        machine.r16(0x904BFC),
    ) == (
        state.level_players_active, state.mazenum_current, state.maze_number,
        state.secret_player & 0xFF, state.attract_timer, state.players[1].bonusmult,
        state.rng.seed,
    )


# --- monsters are not tiles ----------------------------------------------------

@pytest.mark.parametrize("obj_type", [MazeObjIds.MONST_ACID, MazeObjIds.MONST_IT])
def test_a_monster_is_not_a_tile(obj_type):
    """0x511DC-0x51226 send creatures to the unhandled exit at 0x51E60."""
    state = GameState(game_mode=GameMode.NORMAL)
    player = _hero(state, 0, _cell(10, 9))
    target = _cell(10, 10)
    state.mobs.create(
        target, tile=0x2300, hpos=(10 * 16) << 7,
        vpos=native_v(10 * 16) << 7, obj_type=int(obj_type),
    )
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    assert machine.call(0x511AC, target, 0) == 0
    assert machine.halted
    assert machine.r16(0x905F40) == 0
    assert player_items.player_tile_interact(state, target, 0) == 0
    assert player.invuln_timer == 0


@pytest.mark.parametrize("obj_type", [MazeObjIds.MONST_ACID, MazeObjIds.MONST_IT])
def test_a_transporting_hero_deletes_an_overlapped_monster(obj_type):
    """0x50BB8 -> 0x50C7A removes what the tile interaction leaves unhandled."""
    state = GameState(game_mode=GameMode.NORMAL)
    hero = _cell(10, 10)
    _hero(state, 0, hero)
    state.mobs.hpos[hero] |= 0x0C
    left = _cell(10, 9)
    state.mobs.create(
        left, tile=0x2300, hpos=(9 * 16) << 7,
        vpos=native_v(10 * 16) << 7, obj_type=int(obj_type),
    )
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x50BB8, 0x4083A, hero, 0)
    assert machine.halted
    assert machine.picture(left) == 0
    player_transport.scan_move_path_interactions(state, hero, 0)
    assert state.mobs.picture[left] == 0


# --- firing -------------------------------------------------------------------

@pytest.mark.parametrize("frame", [0, 3, 6])
@pytest.mark.parametrize("direction", range(8))
def test_firing_sets_the_shooters_state_word_like_the_rom(direction, frame):
    """0x490DC takes the ROM compass, which gauntpy's state field holds too."""
    state = GameState(game_mode=GameMode.NORMAL)
    slot = _cell(10, 10)
    state.mobs.create(
        slot, tile=0x18C6, hpos=((10 * 16) << 7) | 0x08,
        vpos=native_v(10 * 16) << 7, obj_type=int(MazeObjIds.MONST_DEMON),
        state=(frame << 3) | 1,
    )
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x490DC, slot, direction, 5)
    assert machine.halted
    monster_create_shot(state, slot, direction, 5)
    assert machine.record(slot)[4] == direction
    assert state.mobs.state(slot) == direction
    assert machine.hpos(slot) == state.mobs.hpos[slot]
    assert machine.record(5)[:3] == _python_record(state, 5)[:3]


# --- impact effects ------------------------------------------------------------

@pytest.mark.parametrize("target,shooter,hpos,flags", [
    (9, 8, 0x8C81, 0),          # a rock landing: the key's column comes from the raw H word
    (9, 8, 0x8C88, 0),          # the same path at its limit
    (9, 8, 0x8C90, 0),          # the 0x200 path, which has pixels by then
    (3, 2, 0x4601, 0),
    (11, 10, 0x1F81, 0),
    (0x352, 8, 0x8C81, 0),      # an ordinary MOB is its own key
    (0x352, 8, 0x8C90, 0),
    (0x340, 8, 0x8C81, 0),      # column zero uses the shot's position...
    (0x340, 8, 0x8C81, 0x20),   # ...unless the level wraps
    (0x400 + 0x145, 0, 0x8C81, 0),
    (0x400 + 0x05, 0, 0x8C81, 0),
])
def test_an_impact_takes_the_roms_position_and_depth_key(target, shooter, hpos, flags):
    state = GameState(game_mode=GameMode.NORMAL)
    state.level_flags_4 = flags
    mobs = state.mobs
    # Live records for the shot and, where it is one, the target.
    for slot in {shooter + 1, target} - {t for t in (target,) if t >= 0x400}:
        mobs.picture[slot] = 0x1C5C
        mobs.hpos[slot] = hpos
        mobs.vpos[slot] = 0x3809
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x47DAE, target, shooter)
    assert machine.halted
    shot_impact_spawn(state, target, shooter)
    assert machine.record(0x0D)[:3] == _python_record(state, 0x0D)[:3]
    assert machine.r16(0x904940 + 2 * 0x0D) == state.mobs.depth_key[0x0D]


# --- hand contact: mob_collision_test (0x52192) ---------------------------------

_HERO, _TARGET = _cell(10, 9), _cell(10, 10)
_MONSTERS = range(int(MazeObjIds.MONST_GHOST), int(MazeObjIds.MONST_IT) + 1)


def _contact_state(obj_type, *, fighting=False, movement_type=1, seed=0x1234, keys=0, low=None):
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = seed
    player = _hero(state, 0, _HERO, keysnum=keys, coin_count=1)
    state.mobs.hpos[_HERO] |= 0x0C
    state.level_players_active = 1
    state.level_flags_4 |= 0x80
    maze_place_object(state, _TARGET, int(obj_type), 1)
    if not state.mobs.picture[_TARGET]:
        state.mobs.create(
            _TARGET, tile=0x2000, hpos=((10 * 16) << 7) | 0x0B,
            vpos=native_v(10 * 16) << 7, obj_type=int(obj_type),
        )
    if low is not None:
        state.mobs.hpos[_TARGET] = (state.mobs.hpos[_TARGET] & ~0x3F) | low
    state.idle_timer, state.escape_timer = 77, 88
    state.movement_type = movement_type
    player.anim_counter = 99
    if fighting:
        state.player_fighting_dir[0] = player.direction + 1
    return state


def _rom_for_contact(state):
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    return machine, machine.count_calls(0x549EA)


def _compare_contact(state, monkeypatch, rom_slot=_TARGET):
    from gauntpy.game.subsystems import shot_damage

    machine, rom_dragon = _rom_for_contact(state)
    result = machine.call(0x52192, rom_slot, 0)
    assert machine.halted
    real = shot_damage.dragon_player_proximity
    our_dragon = []
    monkeypatch.setattr(
        shot_damage, "dragon_player_proximity",
        lambda *args, **kwargs: (our_dragon.append(args), real(*args, **kwargs)),
    )
    ours = player_movement._player_fight_collision(state, 0, rom_slot)
    mobs = state.mobs
    assert (
        result & 0xFFFF == 0xFFFF, bool(machine.r16(0x904A0E)),
        machine.r16(0x90490C), machine.r16(0x9048C6), machine.r16(0x904BFC),
        bool(machine.r16(0x9049AC)), machine.r16(0x9049BC), rom_dragon[0],
        machine.picture(rom_slot), machine.hpos(rom_slot),
        machine.r16(0x903800 + 2 * rom_slot) >> 10,
    ) == (
        ours == -1, ours == 1,
        state.idle_timer & 0xFFFF, state.escape_timer & 0xFFFF, state.rng.seed & 0xFFFF,
        bool(state.player_fighting_dir[0]), state.players[0].anim_counter, len(our_dragon),
        mobs.picture[rom_slot], mobs.hpos[rom_slot],
        mobs.obj_type(rom_slot),
    )
    return machine


_CONTACTS = [
    (int(MazeObjIds.GEN_GHOST1), None), (int(MazeObjIds.GEN_GHOST2), None),
    (int(MazeObjIds.GEN_GHOST3), None), (int(MazeObjIds.GEN_SORC1), None),
    (int(MazeObjIds.MONST_GRUNT), None), (int(MazeObjIds.MONST_DEMON), None),
    (int(MazeObjIds.MONST_LOBBER), None), (int(MazeObjIds.MONST_AUX_GRUNT), None),
    (int(MazeObjIds.MONST_SORC), 0x0B), (int(MazeObjIds.MONST_SORC), 0x1B),
    (int(MazeObjIds.MONST_GHOST), None), (int(MazeObjIds.MONST_ACID), None),
    (int(MazeObjIds.MONST_IT), None), (int(MazeObjIds.MONST_DEATH), None),
    (int(MazeObjIds.MONST_SUPERSORC), 0x0B), (int(MazeObjIds.MONST_SUPERSORC), 0x2B),
    (int(MazeObjIds.MONST_DRAGON), None), (int(MazeObjIds.WALL_REGULAR), None),
]


@pytest.mark.parametrize("seed", [0, 0x1234, 0xBEEF])
@pytest.mark.parametrize("movement_type", [1, 0])
@pytest.mark.parametrize("fighting", [False, True])
@pytest.mark.parametrize("obj_type,low", _CONTACTS)
def test_hand_contact_matches_the_rom(obj_type, low, fighting, movement_type, seed, monkeypatch):
    """Result, fight latch, timers, RNG, dragon calls and the record, for every arm."""
    state = _contact_state(
        obj_type, fighting=fighting, movement_type=movement_type, seed=seed, low=low,
    )
    machine = _compare_contact(state, monkeypatch)
    if state.mobs.picture[_TARGET] and obj_type in _MONSTERS:
        assert machine.r16(rom_exec._STATE + 2 * _TARGET) >> 10 == state.mobs.state(_TARGET)


@pytest.mark.parametrize("named", [0, 1])
@pytest.mark.parametrize("obj_type,low", [
    (MazeObjIds.MONST_GHOST, None), (MazeObjIds.MONST_ACID, 0x21)])
def test_walking_into_a_monster_charges_the_hero_the_record_names(obj_type, low, named, monkeypatch):
    """0x52314 hands 0x495A6 the mover's record, and 0x495CA charges the hero its state word
    names. Seed 11049: after two heroes shared a lost hero's record, hero 1 walked into a ghost
    and hero 0 took the blow and the points."""
    state = _contact_state(obj_type, low=low)
    other = _cell(20, 20)
    _hero(state, 1, other, coin_count=1)
    state.mobs.hpos[other] |= 0x0D
    state.level_players_active = 2
    state.mobs.set_state(_HERO, named)
    machine = _compare_contact(state, monkeypatch)
    assert [
        (machine.r32(0x904980 + 4 * i), machine.r32(0x904990 + 4 * i),
         machine.r16(0x904AD6 + 2 * i), machine.r16(0x905F30 + 2 * i))
        for i in (0, 1)
    ] == [
        (p.health, p.score, p.pending_damage, p.hurt_cooldown)
        for p in state.players[:2]
    ]
    assert state.players[named].pending_damage
    assert not state.players[1 - named].pending_damage


def test_a_killed_generator_draws_nothing_for_its_floor(monkeypatch):
    """A real level has neighbours to restamp, and the ROM leaves the floor alone."""
    state = _contact_state(MazeObjIds.GEN_GHOST1, fighting=True, seed=0)
    state.playfield_floor_catalog = {(0, 0): (0, 0, 0, 0)}
    _compare_contact(state, monkeypatch)


def test_locked_treasure_counts_as_activity(monkeypatch):
    state = _contact_state(MazeObjIds.TREASURE_LOCKED, keys=3)
    machine = _compare_contact(state, monkeypatch)
    assert machine.keys(0) == state.players[0].keysnum == 2
    assert (state.idle_timer, state.escape_timer) == (0, 0)


def _rom_and_ours_touch_super_sorcerer(toucher):
    """Two heroes; only the toucher's rear is clear, or nobody's when walled in."""
    state = GameState(game_mode=GameMode.NORMAL)
    first, second = _cell(10, 9), _cell(20, 20)
    _hero(state, 0, first, coin_count=1)
    _hero(state, 1, second, coin_count=1)
    state.players[1].direction = 0
    state.mobs.hpos[first] |= 0x0C
    state.mobs.hpos[second] |= 0x0D
    state.level_players_active = 2
    state.level_flags_4 |= 0x80
    target = _cell(10, 10) if toucher == 0 else _cell(20, 21)
    state.mobs.create(
        target, tile=0x2000, hpos=((target & 31) * 16 << 7) | 0x0B,
        vpos=native_v((target >> 5) * 16) << 7,
        obj_type=int(MazeObjIds.MONST_SUPERSORC),
    )
    state.movement_type = 1
    return state, target


@pytest.mark.parametrize("toucher", [0, 1])
def test_touching_a_super_sorcerer_sends_it_behind_that_hero(toucher):
    """0x5FDB8 passes the toucher to 0x5FDE0; only its own blink draws a random start."""
    state, target = _rom_and_ours_touch_super_sorcerer(toucher)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x52192, target, toucher)
    assert machine.halted
    assert player_movement._player_fight_collision(state, toucher, target) == -1
    assert result & 0xFFFF == 0xFFFF
    assert machine.r16(0x904BFC) == state.rng.seed == 0
    rom_home = [s for s in range(32, 1024)
                if machine.r16(0x903800 + 2 * s) >> 10 == int(MazeObjIds.MONST_SUPERSORC)]
    our_home = [s for s in range(32, 1024)
                if state.mobs.obj_type(s) == int(MazeObjIds.MONST_SUPERSORC)]
    assert rom_home == our_home and rom_home != [target]
    home = rom_home[0]
    assert machine.record(home)[:4] == _python_record(state, home)[:4]
    assert machine.r16(rom_exec._STATE + 2 * home) >> 10 == state.mobs.state(home)


def test_a_super_sorcerer_jumps_over_a_wall_that_is_out():
    """0x5FE80 asks each cell's picture only: a random wall that is out keeps its type and blocks nothing."""
    state, target = _rom_and_ours_touch_super_sorcerer(0)
    for row in range(1, 32):
        for col in range(32):
            slot = _cell(row, col)
            if state.mobs.picture[slot] == 0:
                state.mobs.create(slot, tile=0, hpos=(col * 16) << 7, vpos=encode_vpos_at_y(row * 16),
                                  obj_type=int(MazeObjIds.WALL_RANDOM), link_into_chain=False)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x52192, target, 0)
    assert machine.halted
    player_movement._player_fight_collision(state, 0, target)
    assert state.mobs.obj_type(target) != int(MazeObjIds.MONST_SUPERSORC)
    assert [machine.record(slot) for slot in range(0x20, 1024)] == [
        _python_record(state, slot) for slot in range(0x20, 1024)]


def test_a_super_sorcerer_with_nowhere_to_go_faces_the_hero_who_touched_it():
    state, target = _rom_and_ours_touch_super_sorcerer(0)
    for row in range(1, 32):
        for col in range(32):
            slot = _cell(row, col)
            if slot not in (_cell(10, 9), target, _cell(20, 20)):
                _wall(state, slot)
    state.idle_timer, state.escape_timer = 77, 88
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x52192, target, 0)
    assert machine.halted
    assert player_movement._player_fight_collision(state, 0, target) == 0
    assert result == 0
    assert machine.picture(target) == state.mobs.picture[target]
    assert machine.r16(rom_exec._STATE + 2 * target) >> 10 == state.mobs.state(target)
    assert (machine.r16(0x90490C), machine.r16(0x9048C6)) == (0, 0)
    assert (state.idle_timer, state.escape_timer) == (0, 0)


@pytest.mark.parametrize("item", [
    MazeObjIds.KEY, MazeObjIds.TREASURE, MazeObjIds.POT_DESTRUCTABLE,
])
def test_killing_the_thief_by_hand_matches_the_rom(item):
    """0x5227A has no thief test of its own; a real thief carries loot and has a slot."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    player = _hero(state, 0, _HERO, coin_count=1)
    state.mobs.hpos[_HERO] |= 0x0C
    state.level_players_active = 1
    state.level_flags_4 |= 0x80
    state.mobs.create(
        _TARGET, tile=0x2000, hpos=(10 * 16) << 7, vpos=native_v(10 * 16) << 7,
        obj_type=int(MazeObjIds.PLAYERSTART),
    )
    state.thief_mob_slot = state.thief_current_pos = _TARGET
    state.thief_item_carried = int(item)
    state.thief_victim = 0
    state.idle_timer, state.escape_timer = 77, 88
    state.movement_type = 1
    state.player_fighting_dir[0] = player.direction + 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.cpu.mem_write(0x904BB4, int(item).to_bytes(4, "big"))
    machine.w16(0x904BA4, _TARGET)
    machine.w16(0x904B9A, 0)
    result = machine.call(0x52192, _TARGET, 0)
    assert machine.halted and result & 0xFFFF == 0xFFFF
    assert player_movement._player_fight_collision(state, 0, _TARGET) == -1
    assert machine.record(_TARGET) == _python_record(state, _TARGET)
    assert machine.r16(0x904BFC) == state.rng.seed
    assert (machine.r16(0x90490C), machine.r16(0x9048C6)) == (0, 0)
    assert (state.idle_timer, state.escape_timer) == (0, 0)


def test_fighting_a_start_marker_with_no_thief_out_matches_the_rom():
    """A type-0x0F record is the thief to 0x5227A. With none deployed, 0x4F5C8 dissolves the cell
    and removes the record thief_current_pos names: 0, the top-left wall marker."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    player = _hero(state, 0, _HERO, coin_count=1)
    state.mobs.hpos[_HERO] |= 0x0C
    state.level_players_active = 1
    _wall(state, 0)
    state.mobs.create(
        _TARGET, tile=0x1E0D, hpos=(10 * 16) << 7, vpos=native_v(10 * 16) << 7,
        obj_type=int(MazeObjIds.PLAYERSTART),
    )
    state.thief_mode = 0x91                        # the mugger, gone: it carries nothing
    state.thief_victim = 3
    state.movement_type = 1
    state.player_fighting_dir[0] = player.direction + 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x52192, _TARGET, 0)
    assert machine.halted
    player_movement._player_fight_collision(state, 0, _TARGET)
    assert state.mobs.picture[0] == 0
    assert [machine.record(slot) for slot in range(0, 1024)] == [
        _python_record(state, slot) for slot in range(0, 1024)]
    assert [machine.r16(rom_exec._LINK + 2 * slot) & 0x3FF for slot in range(1024)] == [
        state.mobs.link[slot] & 0x3FF for slot in range(1024)]


@pytest.mark.parametrize("nibble", [0, 5])
def test_a_thief_fleeing_over_a_jump_it_never_took_matches_the_rom(nibble):
    """0x4FB5A-0x4FB8C take the far pad's forward nibble unchecked. Seed 10877: the hero's jump
    filled the route but not the nibble, which only the thief's own trip fills (0x4E73A), so
    the fleeing thief read direction -1 and came out five cells right of the far pad."""
    from gauntpy.game.coords import encode_hpos
    from gauntpy.game.subsystems.thief import THIEF_ENTER_OK, THIEF_ESCAPE, thief_enter_tport

    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    near, far, thief = _cell(4, 7), _cell(2, 13), _cell(4, 8)
    _hero(state, 0, _cell(12, 12), coin_count=1)
    state.mobs.hpos[_cell(12, 12)] |= 0x0C
    state.level_players_active = 1
    for pad in (far, near):
        maze_place_object(state, pad, int(MazeObjIds.TRANSPORTER), 1)
    state.mobs.create(
        thief, tile=0x0EB4, hpos=encode_hpos(8 * 16 - 4), vpos=encode_vpos_at_y(4 * 16),
        obj_type=int(MazeObjIds.PLAYERSTART),
    )
    state.thief_mob_slot = state.thief_current_pos = thief
    state.thief_mode = THIEF_ESCAPE | THIEF_ENTER_OK | 0x04
    state.thief_victim, state.thief_victim_pos = 0, _cell(12, 12)
    state.thief_previous_pos, state.thief_next_pos = _cell(5, 7), near
    state.thief_tport_timer = -1
    state.tport_route_forward[1] = 0x200 | nibble     # far -> near; the thief never went
    state.tport_route_reverse[2] = 0x104              # near -> far, as the hero's jump left it
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x4FAD4, near)
    assert machine.halted
    ours = thief_enter_tport(state, near)
    landing = far + 5 if nibble == 0 else _cell(3, 13)
    assert state.thief_tport_dest == landing
    assert (
        result & 0xFFFF, machine.r16(0x904BE0), machine.r16(0x904BA6), machine.r16(0x904BA2),
        machine.r16(0x904BD6), machine.r16(0x904BBE), machine.r16(0x905C54 + 2 * 2),
    ) == (
        ours & 0xFFFF, state.thief_tport_dest, state.thief_next_pos, state.thief_previous_pos,
        state.thief_tport_timer & 0xFFFF, state.thief_tport_active, state.tport_route_forward[2],
    )
    assert [machine.record(slot) for slot in range(1024)] == [
        _python_record(state, slot) for slot in range(1024)]


@pytest.mark.parametrize("stray", [0x0000, 0x0145])
def test_a_thief_fleeing_over_a_route_never_learned_matches_the_rom(stray):
    """A pad whose escape route was never learned gives destination ID 0, and 0x4FB20-0x4FB30 take
    the word before the pad table, the last two bytes of cyclic_wall_assignments (0x9106FE), as the
    far pad. Seed 13069: with that word 0 the thief came out at cell 5, on the reserved top row."""
    from gauntpy.game.coords import encode_hpos
    from gauntpy.game.subsystems.thief import THIEF_ENTER_OK, THIEF_ESCAPE, thief_enter_tport

    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    near, far, thief = _cell(4, 7), _cell(2, 13), _cell(4, 8)
    _hero(state, 0, _cell(12, 12), coin_count=1)
    state.mobs.hpos[_cell(12, 12)] |= 0x0C
    state.level_players_active = 1
    for pad in (far, near):
        maze_place_object(state, pad, int(MazeObjIds.TRANSPORTER), 1)
    state.mobs.create(
        thief, tile=0x0EB4, hpos=encode_hpos(8 * 16 - 4), vpos=encode_vpos_at_y(4 * 16),
        obj_type=int(MazeObjIds.PLAYERSTART),
    )
    state.thief_mob_slot = state.thief_current_pos = thief
    state.thief_mode = THIEF_ESCAPE | THIEF_ENTER_OK | 0x04
    state.thief_victim, state.thief_victim_pos = 0, _cell(12, 12)
    state.thief_previous_pos, state.thief_next_pos = _cell(5, 7), near
    state.thief_tport_timer = -1
    state.cyclic_wall_assignments[0xFE], state.cyclic_wall_assignments[0xFF] = stray >> 8, stray & 0xFF
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x4FAD4, near)
    assert machine.halted
    ours = thief_enter_tport(state, near)
    assert ours == -1 and state.thief_tport_dest == ((stray & 0x3E0) + ((stray + 5) & 0x1F))
    assert (
        result & 0xFFFF, machine.r16(0x904BE0), machine.r16(0x904BA6), machine.r16(0x904BA2),
        machine.r16(0x904BD6), machine.r16(0x905C54 + 2 * 2),
    ) == (
        ours & 0xFFFF, state.thief_tport_dest, state.thief_next_pos, state.thief_previous_pos,
        state.thief_tport_timer & 0xFFFF, state.tport_route_forward[2],
    )
    assert [machine.record(slot) for slot in range(1024)] == [
        _python_record(state, slot) for slot in range(1024)]


def test_a_hero_starting_while_its_hurt_flash_runs_keeps_it_as_the_rom_does():
    """player_start_inner's per-hero run (0x48E62-0x48EDC) clears the damage counters and timers but
    not hurt_cooldown (0x905F30). Seed 13535: hero 2 joined three frames after a blow, and the ROM
    went on counting its flash down where gauntpy had zeroed it."""
    from gauntpy.game.subsystems.player_lifecycle import player_start_inner

    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    _hero(state, 0, _cell(5, 5), coin_count=1)
    state.mobs.hpos[_cell(5, 5)] |= 0x0C
    state.level_players_active = 1
    state.mobs.create(_cell(10, 10), tile=0, hpos=(10 * 16) << 7, vpos=encode_vpos_at_y(10 * 16),
                      obj_type=int(MazeObjIds.PLAYERSTART))
    joining = state.players[2]
    joining.status, joining.health, joining.hurt_cooldown = int(PlayerStatus.ALIVE_NEXT), 750, 12
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    state.maze = object()                        # gauntpy places a hero only in a loaded maze
    machine.w16(0x905F30 + 2 * 2, 12)
    machine.install_slapstic()
    machine.call(0x48BEC, 2)
    assert machine.halted
    player_start_inner(state, 2)
    assert machine.r16(0x905F30 + 2 * 2) == joining.hurt_cooldown == 12
    assert machine.r16(0x904AE6 + 2 * 2) == joining.damage_sample_timer == 60


@pytest.mark.parametrize("hero,timers,after", [
    (0, [0, 0, 0, 0], [60, 0, 0, 0]), (0, [23, 0, 0, 0], [22, 59, 0, 0]),
    (0, [23, 1, 0, 0], [22, 0, 59, 0]), (1, [23, 0, 0, 0], [22, 60, 0, 0]),
    (1, [23, 1, 0, 0], [22, 60, 0, 0]),
])
def test_a_popup_raised_by_a_landing_is_aged_in_the_same_pass_as_the_rom_does(hero, timers, after):
    """0x47174-0x474E8 is one loop: index i ages popup i, then moves hero i. A popup that hero i's
    landing on a treasure bag raises in a later channel loses a frame at once, and a later channel
    about to run out is still taken. Seed 15354: gauntpy aged all four popups before any hero."""
    from gauntpy.game.subsystems.score import main_score_update

    state = GameState(game_mode=GameMode.NORMAL)
    start, landing = _cell(6, 6), _cell(6, 8)
    _hero(state, hero, start, coin_count=1)
    state.mobs.hpos[start] |= 0x0C + hero
    state.level_players_active = 1
    maze_place_object(state, landing, int(MazeObjIds.TREASURE_BAG), 1)
    state.special_bonus_score = 100
    state.score_display_timer = list(timers)
    for channel, timer in enumerate(timers):
        if timer:
            state.mobs.create(0x11 + channel, tile=0x1C88, hpos=state.mobs.hpos[landing],
                              vpos=state.mobs.vpos[landing], obj_type=0, link_into_chain=False)
            state.mobs.insert(0x11 + channel, depth_key=landing)
    state.mobs.create(0x19 + hero, tile=0x17A2, hpos=state.mobs.hpos[landing],
                      vpos=state.mobs.vpos[landing], obj_type=0, link_into_chain=False)
    state.mobs.insert(0x19 + hero, depth_key=landing)
    state.player_tport_type[hero], state.player_tile_or_tport_dest[hero] = 0, landing
    state.player_tport_phase[hero] = 2 * 0x0B - 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()
    for i in range(4):
        machine.w16(0x90493A + 2 * i, timers[i])
        machine.w16(0x904BCE + 2 * i, state.player_tport_phase[i] & 0xFFFF)
    machine.w16(0x904B56, 100)
    machine.call(0x4715E)
    assert machine.halted
    main_score_update(state)
    assert machine.player_slot(hero) == state.players[hero].mob_slot == landing
    assert [machine.r16(0x90493A + 2 * i) for i in range(4)] == state.score_display_timer == after
    assert [machine.picture(0x11 + i) for i in range(4)] == state.mobs.picture[0x11:0x15]


def test_a_level_load_keeps_the_depth_keys_as_the_rom_does():
    """Nothing in the load clears 0x904940: a shot in flight as the level ends leaves its key.
    Seed 16395: the thief stood on the top row, in shot slot 9, two levels later."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    state.levelnum_current = 7
    state.mobs.depth_key[9], state.mobs.depth_key[0x0C] = 0xDE, 0xFE
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()
    machine.w16(0x904000, 20)
    machine.w16(0x904004, 7)
    machine.call(0x40D4E, 20, count=100_000)
    machine.call(0x436FE, int.from_bytes(bytes(machine.cpu.mem_read(0x904B88, 4)), "big"), count=2_000_000)
    machine.call(0x438AE, count=50_000_000)
    assert machine.halted
    assert reset_and_load_level(state, 7, maze_number=20)
    keys = [machine.r16(0x904940 + 2 * slot) for slot in range(1, 30)]
    assert keys == state.mobs.depth_key[1:30]
    assert (keys[8], keys[11]) == (0xDE, 0xFE)


@pytest.mark.parametrize("key", [0, 0xDE])
def test_the_thief_in_a_shot_slot_is_removed_by_the_slots_old_key_as_the_rom_does(key):
    """0x5E0CA walks the band entries from the slot's key, whatever the record in it: from a key
    further down, the entries that name the record keep naming it, and the monster walk starts
    from them (0x49094)."""
    state = GameState(game_mode=GameMode.NORMAL)
    for slot in (9, 0x22, 0x84):
        state.mobs.create(slot, tile=0xE6C, hpos=0x4200, vpos=0xF812, obj_type=int(MazeObjIds.MONST_GHOST))
    state.mobs.depth_key[9] = key
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x5E064, 8)
    assert machine.halted
    state.mobs.depth_remove(8)
    heads = [machine.r16(0x905F80 + 2 * entry) for entry in range(64)]
    assert heads == state.mobs.slip_heads
    assert heads[0] == (9 if key else 0x22)


def test_a_monster_stepping_onto_an_invisible_record_locks_the_game_up_as_the_rom_does():
    """The insert's guard reads only the picture (0x5DCBC), so a linked record whose picture is 0 is
    linked again, to itself, and the next walk past it never ends (0x5DCFE-0x5DD2E). Seed 16227: the
    thief's transport put its saved picture, 0, on the Death in its way, and a ghost stepped there."""
    from gauntpy.game.mob import EndlessWalk

    state = GameState(game_mode=GameMode.NORMAL)
    # The ghost comes from the row below: from the next cell, with nothing between them in the
    # chain, its own removal would mend the loop. In the flight the thief's sparkle was between.
    death, ghost, behind = 0xD7, 0xF7, 0xF9
    for slot, kind in ((death, MazeObjIds.MONST_DEATH), (ghost, MazeObjIds.MONST_GHOST),
                       (behind, MazeObjIds.MONST_GHOST), (0xD9, MazeObjIds.MONST_GHOST)):
        state.mobs.create(slot, tile=0x8F3, hpos=0xB600, vpos=0xC812, obj_type=int(kind))
    state.mobs.picture[death] = 0
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x5DD72, ghost, death)
    assert machine.halted
    state.mobs.move_slot(ghost, death)
    assert machine.r16(rom_exec._LINK + 2 * death) == state.mobs.link[death]
    assert state.mobs.link[death] & 0x3FF == death
    machine.call(0x5DD72, behind, 0xD8, count=200_000)
    assert not machine.halted and machine.fault_pc is None
    assert 0x5DCFE <= machine.cpu.reg_read(rom_exec.registers.UC_M68K_REG_PC) <= 0x5DD2E
    with pytest.raises(EndlessWalk, match=r"moblist_insert, 0x5DCBC.*leads back to slot 0xd7 \(row 6, column 23; MONST_GHOST"):
        state.mobs.move_slot(behind, 0xD8)


def test_a_hero_whose_record_the_thief_took_lands_blank_and_can_lock_the_game_up_as_the_rom_does():
    """A squeezing hero saves its picture from its cell (0x50642) without asking whether the cell still
    holds it, and puts it back where it lands (0x50BAE). Seed 16663: the thief had walked off with the
    record the two shared, the Warrior became a linked record with picture 0, and a Grunt stepped there."""
    from gauntpy.game.subsystems.score import main_score_update

    state = GameState(game_mode=GameMode.NORMAL)
    start, landing, grunt = _cell(6, 6), _cell(8, 8), _cell(9, 8)
    _hero(state, 0, start, coin_count=1)
    state.mobs.hpos[start] |= 0x0C
    state.level_players_active = 1
    state.mobs.create(0x19, tile=0x17A2, hpos=state.mobs.hpos[start], vpos=state.mobs.vpos[start], obj_type=0,
                      link_into_chain=False)
    state.mobs.insert(0x19, depth_key=start)
    state.mobs.create(grunt, tile=0xA63, hpos=0x4204, vpos=0xA812, obj_type=int(MazeObjIds.MONST_GRUNT))
    state.mobs.unlink_and_clear(start)                              # the thief took it
    state.player_tport_type[0], state.player_tile_or_tport_dest[0] = 0, landing
    state.player_tport_phase[0] = 2 * 5 - 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()
    for i in range(4):
        machine.w16(0x904BCE + 2 * i, state.player_tport_phase[i] & 0xFFFF)
    for phase in range(2 * 5, 2 * 0x10 + 1):
        machine.call(0x4715E)
        assert machine.halted
        main_score_update(state)
        assert machine.r16(0x904BCE) == state.player_tport_phase[0] == phase
        assert machine.player_slot(0) == state.players[0].mob_slot == (start if phase < 2 * 0x0B else landing)
        cell = state.players[0].mob_slot
        assert machine.picture(cell) == state.mobs.picture[cell] == (0x1709 if phase < 2 * 0x10 else 0)
    assert state.mobs.is_linked(landing)
    machine.call(0x5DD72, grunt, landing)
    state.mobs.move_slot(grunt, landing)
    assert machine.r16(rom_exec._LINK + 2 * landing) == state.mobs.link[landing]
    assert state.mobs.link[landing] & 0x3FF == landing


# --- taking a tile: player_tile_interact (0x511AC) ------------------------------

_TAKEN = [
    (MazeObjIds.TREASURE, None), (MazeObjIds.TREASURE_BAG, None), (MazeObjIds.KEY, None),
    (MazeObjIds.FOOD_DESTRUCTABLE, None), (MazeObjIds.FOOD_DESTRUCTABLE, 0x25ED),
    (MazeObjIds.FOOD_INVULN, None), (MazeObjIds.POT_DESTRUCTABLE, None),
    (MazeObjIds.POT_DESTRUCTABLE, 0x20FC), (MazeObjIds.POT_INVULN, None),
    (MazeObjIds.POWER_INVIS, None), (MazeObjIds.POWER_INVULN, None),
    (MazeObjIds.DOOR_HORIZ, None), (MazeObjIds.DOOR_VERT, None),
]


@pytest.mark.parametrize("keys,potions", [(0, 0), (6, 6), (12, 0)])
@pytest.mark.parametrize("obj_type,picture", _TAKEN)
def test_taking_a_tile_matches_the_rom(obj_type, picture, keys, potions, monkeypatch):
    """The tail at 0x51E36-0x51E6A: hero proximity, idle timer, then the record."""
    from gauntpy.game.subsystems import shot_damage

    state = _contact_state(obj_type, keys=keys)
    state.players[0].potionsnum = potions
    if picture is not None:
        state.mobs.picture[_TARGET] = picture
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    rom_dragon = machine.count_calls(0x549EA)
    result = machine.call(0x511AC, _TARGET, 0)
    assert machine.halted
    real = shot_damage.dragon_player_proximity
    our_dragon = []
    monkeypatch.setattr(
        shot_damage, "dragon_player_proximity",
        lambda *args, **kwargs: (our_dragon.append(args), real(*args, **kwargs)),
    )
    ours = player_items.player_tile_interact(state, _TARGET, 0)
    assert (
        result & 0xFFFF == 0xFFFF, machine.r16(0x90490C), machine.r16(0x9048C6),
        rom_dragon[0], machine.picture(_TARGET), machine.keys(0),
    ) == (
        ours == -1, state.idle_timer & 0xFFFF, state.escape_timer & 0xFFFF,
        len(our_dragon), state.mobs.picture[_TARGET], state.players[0].keysnum,
    )


def test_the_games_counter_matches_the_rom():
    """0x46A4C-0x46A9E: one more game, and past 2000 a score reset is requested."""
    for before in (5, 1999, 2000):
        state = GameState(game_mode=GameMode.NORMAL)
        _hero(state, 0, _HERO, health=0, coin_count=1)
        state.level_players_active = 1
        state.frame_counter = 1
        state.game_settings = 0x6090
        state.games_played_counter = before
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        machine.cpu.mem_write(0x904012, state.eeprom_write_timer.to_bytes(4, "big"))
        machine.call(0x466F6)
        assert machine.halted
        gp.main_health_countdown(state)
        assert (
            machine.r16(0x904B86), machine.r16(0x904A24),
            int.from_bytes(bytes(machine.cpu.mem_read(0x904012, 4)), "big"),
        ) == (state.games_played_counter, state.game_settings, state.eeprom_write_timer)


# --- real levels ---------------------------------------------------------------



def _real_level(maze, hero_slot=None, avoid=()):
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=maze)
    hero = hero_slot or next(
        s for s in range(33, 1023) if s not in avoid and not state.mobs.picture[s]
    )
    player = state.players[0]
    player.status = PlayerStatus.ALIVE_HERE
    player.mob_slot = hero
    player.health, player.coin_count = 500, 1
    state.level_players_active = 1
    state.mobs.create(
        hero, tile=0x1E0D, hpos=(((hero & 0x1F) * 16 - 4) << 7) | 0x0C,
        vpos=native_v((hero >> 5) * 16) << 7, obj_type=int(MazeObjIds.PLAYERSTART), state=0,
    )
    state.player_tile_or_tport_dest[0] = hero
    state.rng.seed = 0x1234
    return state


@pytest.mark.parametrize("maze", [6, 39, 52, 76])
def test_loading_a_state_into_the_rom_leaves_it_unchanged(maze):
    """The check tools hand load_state the very state gauntpy goes on to run, uncopied.

    It must only read it, a picture-only fixture's records included.
    """
    import pickle

    state = _real_level(maze)
    state.mobs.picture[0x3A0] = 0x1000               # a record with a picture and no position
    state.mobs.hpos[0x3A0] = state.mobs.vpos[0x3A0] = 0
    state.shot_owner_mob[6] = 0x155
    before = pickle.dumps(state)
    rom_exec.RomMachine.from_state(state)
    assert pickle.dumps(state) == before


@pytest.mark.parametrize("maze,trigger", [
    (6, MazeObjIds.TILE_TRAP1), (6, MazeObjIds.TILE_TRAP2), (7, MazeObjIds.TILE_TRAP1),
    (15, MazeObjIds.TILE_TRAP1), (29, MazeObjIds.TILE_TRAP1), (43, MazeObjIds.TILE_TRAP1),
    (43, MazeObjIds.TILE_TRAP3), (76, MazeObjIds.TILE_TRAP3), (84, MazeObjIds.TILE_TRAP1),
    (87, MazeObjIds.TILE_TRAP1), (101, MazeObjIds.TILE_TRAP1), (13, MazeObjIds.TILE_STUN),
])
def test_a_floor_trigger_in_a_real_level_matches_the_rom(maze, trigger):
    """Every floor and wall draw spends the same random numbers, and doors follow.

    The trigger itself is floored by pf_replace (0x51254, 0x512C4): its H and V words stay.
    """
    probe = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(probe, 7, maze_number=maze)
    slot = next(s for s in range(32, 1024)
                if probe.mobs.obj_type(s) == int(trigger) and probe.mobs.picture[s])
    state = _real_level(maze, avoid=(slot,))
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x511AC, slot, 0)
    assert machine.halted
    player_items.player_tile_interact(state, slot, 0)
    assert machine.r16(0x904BFC) == state.rng.seed & 0xFFFF
    assert [s for s in range(32, 1024) if machine.picture(s) != state.mobs.picture[s]] == []
    assert state.mobs.hpos[slot] or state.mobs.vpos[slot], "the trigger's position is gone, so nothing is checked"
    assert [s for s in range(32, 1024) if (machine.hpos(s), machine.vpos(s))
            != (state.mobs.hpos[s], state.mobs.vpos[s])] == []


@pytest.mark.parametrize("stale", [MazeObjIds.EXIT, MazeObjIds.TRANSPORTER])
@pytest.mark.parametrize("maze,trigger", [(13, MazeObjIds.TILE_STUN), (6, MazeObjIds.TILE_TRAP1)])
def test_a_floor_trigger_beside_a_cell_whose_exit_has_gone_matches_the_rom(maze, trigger, stale):
    """0x5F5A0 redraws the neighbours by the type their records hold (0x5E8BC), not by what the maze
    once had there: an exit that moved or was taken leaves its cell plain floor."""
    import struct

    probe = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(probe, 7, maze_number=maze)
    slot = next(s for s in range(64, 1024)
                if probe.mobs.obj_type(s) == int(trigger) and probe.mobs.picture[s]
                and any(not probe.mobs.picture[s + d] and not probe.mobs.link[s + d] for d in (-32, -31, 1)))
    state = _real_level(maze, avoid=(slot,))
    for neighbour in (slot - 32, slot - 31, slot + 1, slot - 33, slot - 1, slot + 31, slot + 32, slot + 33):
        if not state.mobs.picture[neighbour] and not state.mobs.link[neighbour]:
            state.maze.data[(neighbour & 0x1F, neighbour >> 5)] = int(stale)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x511AC, slot, 0)
    assert machine.halted
    player_items.player_tile_interact(state, slot, 0)
    assert machine.r16(0x904BFC) == state.rng.seed & 0xFFFF
    rom = struct.unpack(">4096H", bytes(machine.cpu.mem_read(0x900000, 0x2000)))
    assert [i for i in range(4096) if rom[i] != state.playfield_ram[i] & 0xFFFF] == []


_APPROACHES = (
    (gin.JOY_RIGHT, 0, -1), (gin.JOY_LEFT, 0, 1), (gin.JOY_DOWN, -1, 0), (gin.JOY_UP, 1, 0),
)


@pytest.mark.parametrize("centred", [False, True])
@pytest.mark.parametrize("maze", [16, 36, 46, 72])
def test_a_transport_in_a_real_level_matches_the_rom(maze, centred):
    """Walking onto each pad: the stored cell, then where the hero really lands."""
    probe = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(probe, 7, maze_number=maze)
    pads = [s for s in range(32, 1024)
            if probe.mobs.obj_type(s) == int(MazeObjIds.TRANSPORTER) and probe.mobs.picture[s]]
    assert len(pads) >= 2
    compared = 0
    for pad in pads[:3]:
        for delta, row_step, col_step in _APPROACHES:
            hero = (((pad >> 5) + row_step & 31) << 5) | ((pad + col_step) & 31)
            if hero < 32 or probe.mobs.picture[hero]:
                continue
            state = _real_level(maze, hero)
            scroll_to_slot(state, hero)
            player = state.players[0]
            state.movement_type = 2
            machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
            for _ in range(24):
                rom_exec.player_try_move(machine, state, 0, delta)
                state.movement_type = 2
                origin = (player.mob_slot, state.mobs.hpos[player.mob_slot],
                          state.mobs.vpos[player.mob_slot])
                player_try_move(state, 0, delta, 0, track_thief=False)
                player_movement.resolve_entered_cell(state, 0, origin)
                assert machine.r16(0x904BCE) == state.player_tport_phase[0] & 0xFFFF
                if state.player_tport_phase[0] >= 0:
                    break
            else:
                continue
            assert machine.r16(0x904BE2) == state.player_tport_type[0]
            assert machine.r16(0x904BD8) == state.player_tile_or_tport_dest[0]
            stick = 0xFFFF if centred else 0xFFFF & ~delta
            machine.w16(0x904920, stick)
            state.player_input_raw[0] = stick
            machine.call(0x50662, 0, count=2_000_000)
            assert machine.halted
            player_transport.tport_player_move(state, 0)
            slot = machine.player_slot(0)
            assert (slot, machine.hpos(slot) & 0xFF80, machine.vpos(slot) & 0xFF80) == (
                player.mob_slot, state.mobs.hpos[player.mob_slot] & 0xFF80,
                state.mobs.vpos[player.mob_slot] & 0xFF80,
            )
            assert machine.r16(0x904BFC) == state.rng.seed & 0xFFFF
            compared += 1
    assert compared


# --- potions --------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(40))
def test_a_potion_blast_matches_the_rom(seed):
    """0x49034 -> 0x41532: the scan's order, its culling and every outcome.

    The order shows in which pop-up slot each Death's score lands, and some
    layouts make the scan destroy its own end marker (0x416CA).
    """
    import random

    from gauntpy.game.coords import encode_hpos
    from gauntpy.game.subsystems.monsters import main_move_monsters

    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    hero = _cell(rng.randrange(2, 30), rng.randrange(2, 30))
    # The hero's own record keeps the chain from emptying: a scan that destroys
    # the last record there spins on slot 0 for ever (0x416F6).
    _hero(state, 0, hero, character=rng.randrange(4))
    state.level_players_active = 1
    # Around the camera, which half the time straddles the maze's top and bottom
    # rows: there the band wraps the chain, and the order differs from the chain's.
    focus = _cell(rng.choice((0, 1, 30, 31)) if seed & 1 else rng.randrange(2, 30), rng.randrange(8, 24))
    near = {_cell(((focus >> 5) + dr) & 0x1F, (focus & 0x1F) + dc)
            for dr in range(-6, 7) for dc in range(-6, 7)}
    cells = rng.sample(sorted(near - {hero} - set(range(64))), rng.randrange(1, 12))
    for cell in cells:
        obj_type = rng.choice([t for t in range(0x12, 0x2E) if t != int(MazeObjIds.MONST_IT)]
                              + [int(MazeObjIds.MONST_DEATH)] * 12)    # Death leaves a pop-up
        state.mobs.create(
            cell, tile=1, hpos=encode_hpos((cell & 0x1F) * 16, palette=rng.randrange(1, 5)),
            vpos=encode_vpos_at_y((cell >> 5) * 16), obj_type=obj_type, state=0,
        )
    state.scroll_x = (focus & 0x1F) * 16 - 0x68
    state.scroll_y = (focus >> 5) * 16 - 0x74
    state.playfield_color_base, state.playfield_color_latch = 0x1234, 0xFF00
    state.potion_player = rng.choice((0, 4))
    state.death_hits = rng.randrange(8)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w16(0x90401E, 0xFF00)
    machine.w16(0x904020, 0x1234)
    machine.w16(0x904022, state.potion_player)
    machine.w16(0x904A5C, state.death_hits)
    machine.w16(0x904928, 1)
    machine.call(0x49034)
    assert machine.halted

    main_move_monsters(state)

    for slot in [*cells, *range(0x11, 0x15)]:
        assert (state.mobs.picture[slot], state.mobs.hpos[slot], state.mobs.obj_type(slot)) == (
            machine.picture(slot), machine.hpos(slot), machine.r16(0x903800 + 2 * slot) >> 10,
        ), hex(slot)


# --- placement over a dragon ---------------------------------------------------------

@pytest.mark.parametrize("mirror", [0, 0x04, 0x08, 0x0C])
@pytest.mark.parametrize("obj_type", [MazeObjIds.WALL_REGULAR, MazeObjIds.KEY, MazeObjIds.MONST_GHOST])
def test_placing_a_run_whose_first_cell_holds_the_dragon_matches_the_rom(obj_type, mirror):
    """0x45E9A-0x45F34: the dragon's record stays, and the run starts a cell on (0x45F32)."""
    from gauntpy.game.maze import mirror_slot

    state = GameState(game_mode=GameMode.NORMAL)
    state.levelnum_current = 8
    state.level_flags = mirror                   # LFLAG1 bits 2 and 3: mirrored either way
    start = _cell(12, 9)
    dragon = mirror_slot(state, start)
    state.mobs.create(
        dragon, tile=0x1234, hpos=((dragon & 31) * 16) << 7, vpos=native_v((dragon >> 5) * 16) << 7,
        obj_type=int(MazeObjIds.MONST_DRAGON),
    )
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    result = machine.call(0x45E40, start, int(obj_type), 2, count=2_000_000)
    assert machine.halted
    assert maze_place_object(state, start, int(obj_type), 2) == result & 0xFFFF == start + 2
    for slot in (dragon, mirror_slot(state, start + 1)):
        assert machine.record(slot) == _python_record(state, slot), hex(slot)
    assert state.mobs.obj_type(dragon) == int(MazeObjIds.MONST_DRAGON)


# --- random maze flags --------------------------------------------------------------

@pytest.mark.parametrize("traps_local", [False, True])
def test_a_random_maze_flag_matches_the_rom(traps_local):
    """0x436CC: one of 13 flags; on a TrapsLocal level the off-screen flag becomes 0x2 (0x436F8)."""
    from gauntpy.game.maze import get_random_maze_flags

    drawn = set()
    for seed in range(1, 120):
        state = GameState(game_mode=GameMode.NORMAL)
        state.rng.seed = seed * 0x9E37 & 0xFFFF or 1
        state.level_flags_4 = 0x04 if traps_local else 0
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        result = machine.call(0x436CC, count=50_000)
        assert machine.halted
        ours = get_random_maze_flags(state)
        assert (result, machine.r16(0x904BFC)) == (ours, state.rng.seed & 0xFFFF), seed
        drawn.add(ours)
    assert (0x80 in drawn) != traps_local and 0x2 in drawn


# --- the monster walk's marker ----------------------------------------------------

def _walk_layout(seed: int, odd_angle: bool = False) -> GameState:
    """A hero and up to nine creatures on screen, the camera straddling the maze's seam.

    The rows away from the screen stay empty, so the band heads either side of it
    (0x49076, 0x490AC) name the same record and the walk starts on its own marker:
    the one case where the marker can move under it. ``odd_angle`` adds odd-angle
    level flags and, mostly, the hero's repulse power.
    """
    import random

    from gauntpy.game.coords import encode_hpos
    from gauntpy.game.subsystems.monster_state import _MONSTER_MOVING_ANIMS

    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = rng.randrange(1, 0x10000)
    state.frame_counter = rng.randrange(0x10000)
    state.scroll_y = rng.randrange(23, 28) * 16 + rng.randrange(16)
    state.scroll_x = rng.randrange(0, 0x100)
    rows = [r for r in range(1, 32) if ((r * 16 - state.scroll_y) & 0x1FF) < 0xF0]
    cols = [c for c in range(1, 32) if 0 <= c * 16 - state.scroll_x < 0xF8]
    cells = [_cell(r, c) for r in rows for c in cols]
    hero = rng.choice(cells)
    _hero(state, 0, hero, character=rng.randrange(4), coin_count=1)
    state.mobs.hpos[hero] |= 0x0C
    state.level_players_active = 1
    kinds = (list(range(int(MazeObjIds.MONST_GHOST), int(MazeObjIds.MONST_IT)))
             + [int(MazeObjIds.MONST_GHOST)] * 4 + [int(MazeObjIds.MONST_SUPERSORC)] * 12)
    for cell in rng.sample([c for c in cells if c != hero], rng.randrange(1, 10)):
        obj_type = rng.choice(kinds)
        dx, dy = rng.randrange(-7, 8), rng.randrange(-7, 8)       # off centre, to cross cells
        state.mobs.create(
            cell, tile=0x2000, hpos=encode_hpos((cell & 31) * 16 + dx, palette=rng.randrange(1, 5)),
            vpos=encode_vpos_at_y((cell >> 5) * 16 + dy), obj_type=obj_type, state=rng.randrange(64),
        )
        # Only the flags the family uses: the Super Sorcerer's blink phases, and the
        # moving flag where the family has a moving bank (0x40DDA).
        if obj_type == int(MazeObjIds.MONST_SUPERSORC) and rng.random() < 0.7:
            state.mobs.hpos[cell] |= rng.choice((0x20, 0x10, 0x30))
        elif obj_type in _MONSTER_MOVING_ANIMS and rng.random() < 0.5:
            state.mobs.hpos[cell] |= 0x20
    if odd_angle:
        state.level_flags = rng.randrange(1, 0x100) & 0x73 or 0x01
        if rng.random() < 0.7:
            state.players[0].powers |= int(PlayerPower.REPULSE)
    return state


# The layouts where the marker moves: a creature on it steps into a free cell (0x41386),
# a Super Sorcerer on it teleports (0x410AC), or a ghost on it explodes on the hero, which
# hands the marker to the tail (0x41504-0x41514) and makes the walk take that record too
# (0x414DE-0x414EE).
_REMOVAL = (0x41504, 0x4150E, 0x41514, 0x414DE, 0x414E8, 0x414EE)
_WALK_MARKER_BLOCKS = {
    1: (0x41386,), 21: (0x410AC,), 30: (0x410AC, 0x41386),
    113: _REMOVAL, 355: (0x410AC, 0x41386, *_REMOVAL),
}
# Layouts where a Super Sorcerer's chosen cell is its own: 0x5FF2C still rewrites its position.
_WALK_OWN_CELL = (69, 76)
# Odd-angle layouts where a diagonal-only aimer turns from a repulsive hero (0x418B2).
_WALK_ODD_ANGLE = {23: (0x418B2,), 40: (0x418B2,)}
_WALK_CASES = [
    *[(seed, False) for seed in sorted({*range(24), *_WALK_MARKER_BLOCKS, *_WALK_OWN_CELL})],
    *[(seed, True) for seed in (*range(8), *_WALK_ODD_ANGLE)],
]


@pytest.mark.parametrize("seed,odd_angle", _WALK_CASES)
def test_the_monster_walk_matches_the_rom_when_it_starts_on_its_marker(seed, odd_angle):
    """0x49034 -> 0x40E6A for 64 frames: every record, the marker and the random seed."""
    from gauntpy.game.subsystems.monsters import _WALK_START, _WALK_STOP, _walk_band_head, main_move_monsters

    state = _walk_layout(seed, odd_angle)
    assert _walk_band_head(state, _WALK_START) == _walk_band_head(state, _WALK_STOP)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    expected = (_WALK_ODD_ANGLE if odd_angle else _WALK_MARKER_BLOCKS).get(seed, ())
    hits = {address: machine.count_calls(address) for address in expected}
    for frame in range(64):
        machine.call(0x49034)
        assert machine.halted, frame
        main_move_monsters(state)
        rom = [machine.record(slot) for slot in range(0x20, 1024)]
        ours = [_python_record(state, slot) for slot in range(0x20, 1024)]
        assert rom == ours, frame
        assert (machine.r16(0x904A60) >> 1, machine.r16(0x904BFC)) == (
            state.monster_iter_ptr, state.rng.seed & 0xFFFF,
        ), frame
        state.frame_counter = (state.frame_counter + 1) & 0xFFFF
        machine.w16(0x904006, state.frame_counter)
    assert {hex(a): n[0] > 0 for a, n in hits.items()} == {hex(a): True for a in hits}


@pytest.mark.parametrize("owner", [0x3C0, 0x3CA])
@pytest.mark.parametrize("seed", range(12))
def test_creatures_with_no_hero_in_sight_match_the_rom(seed, owner):
    """With no target D1 is -1, so the Repulse test (0x4185C and its kin) reads 0x9048DF, the low byte
    of the last lobber channel's owner: bit 1 of it turns every creature but a lobber round."""
    from gauntpy.game.subsystems.monsters import main_move_monsters

    state = _walk_layout(seed, odd_angle=seed % 2 == 1)
    state.players[0].powers |= int(PlayerPower.INVIS)
    state.shot_owner_mob[11] = owner
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.pin_stale_aim()
    for frame in range(64):
        machine.call(0x49034)
        assert machine.halted, frame
        main_move_monsters(state)
        assert [machine.record(slot) for slot in range(0x20, 1024)] == [
            _python_record(state, slot) for slot in range(0x20, 1024)], frame
        state.frame_counter = (state.frame_counter + 1) & 0xFFFF
        machine.w16(0x904006, state.frame_counter)


# --- moving exits ---------------------------------------------------------------

@pytest.mark.parametrize("occupant", ["nothing", "a wall that is out", "a ghost", "the thief", "a hero"])
def test_an_exit_moving_onto_a_cell_matches_the_rom(occupant, monkeypatch):
    """0x52918-0x52A32: only a picture is in the way, and the marker's words are written over what is left.
    A hero on the cell starts to leave before the descriptors and the sound (0x52958, 0x52A4C): seed 11655."""
    from gauntpy.game.subsystems import exits, level_transitions
    from gauntpy.game.subsystems.exits import main_exit_move

    old, new = _cell(6, 6), _cell(12, 12)
    state = GameState(game_mode=GameMode.NORMAL)
    _hero(state, 0, _cell(20, 20), coin_count=1)
    state.mobs.hpos[_cell(20, 20)] |= 0x0C
    state.level_players_active = 1
    state.level_flags_3 |= 0x40                              # ExitMoves, bit 14 of 0x90491C's long
    state.mobs.create(old, tile=0x8001, hpos=(6 * 16) << 7, vpos=encode_vpos_at_y(6 * 16),
                      obj_type=int(MazeObjIds.EXIT), state=5, link_into_chain=False)
    state.exit_slots = [old, new]
    state.exit_open_id = old
    state.exit_move_timer = 1
    position = dict(hpos=((12 * 16 - 4) << 7) | 1, vpos=encode_vpos_at_y(12 * 16))
    if occupant == "a wall that is out":
        state.mobs.create(new, tile=0, hpos=(12 * 16) << 7, vpos=encode_vpos_at_y(12 * 16),
                          obj_type=int(MazeObjIds.WALL_RANDOM), state=3, link_into_chain=False)
    elif occupant == "a ghost":
        state.mobs.create(new, tile=0x2000, obj_type=int(MazeObjIds.MONST_GHOST), state=9, **position)
    elif occupant == "the thief":
        state.mobs.create(new, tile=0x1F00, obj_type=int(MazeObjIds.PLAYERSTART), state=4, **position)
        state.thief_current_pos = state.thief_mob_slot = new
        state.thief_mode = 0x01
        state.thief_victim = 0
        state.thief_tport_timer = -1
        state.thief_item_carried = (500 << 6) | 0x30
    elif occupant == "a hero":
        _hero(state, 1, new, coin_count=1)
        state.mobs.hpos[new] |= 0x0D
        state.level_players_active = 2
    for row in (4, 11, 13, 18):                              # a chain on both sides of the two cells
        state.mobs.create(_cell(row, 3), tile=0x2000, hpos=((3 * 16 - 4) << 7) | 1,
                          vpos=encode_vpos_at_y(row * 16), obj_type=int(MazeObjIds.KEY))
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    for address, value in ((0x904A08, 1), (0x904A0A, old), (0x904A06, 2), (0x910740, old), (0x910742, new),
                           (0x9049EE, 0)):
        machine.w16(address, value)
    moved = machine.count_calls(0x528C2)
    rom_sounds, our_sounds = [], []
    machine.hook_add(rom_exec.unicorn.UC_HOOK_CODE, lambda cpu, *_: rom_sounds.append(
        cpu.mem_read(cpu.reg_read(rom_exec.registers.UC_M68K_REG_A7) + 7, 1)[0]), begin=0x4AD76, end=0x4AD76)
    for module in (exits, level_transitions):
        real = module.sound_play
        monkeypatch.setattr(module, "sound_play",
                            lambda st, code, real=real: (our_sounds.append(code & 0xFF), real(st, code)))
    machine.install_slapstic()                  # a hero leaving looks up the next maze (0x52ECA)
    machine.call(0x5287C)
    assert machine.halted and moved[0]
    main_exit_move(state)
    assert machine.r16(0x904A0A) == state.exit_open_id == new
    assert rom_sounds == our_sounds
    assert {slot: rom for slot in range(0x20, 1024)
            if (rom := (*machine.record(slot), machine.r16(rom_exec._LINK + 2 * slot) & 0x3FF,
                        machine.r16(rom_exec._STATE + 2 * slot) & 0x3FF))
            != (*_python_record(state, slot), state.mobs.link[slot] & 0x3FF,
                state.mobs.state_link[slot] & 0x3FF)} == {}


@pytest.mark.parametrize("mode", [GameMode.SCORES, GameMode.LEGEND, GameMode.DEMO])
def test_an_attract_maze_clears_the_last_games_trick_as_the_rom_does(mode):
    """The high scores (0x4A146), the legend (0x4CD60) and the demo (0x44A06) load their mazes
    through maze_new_level_setup (0x438AE), whose 0x43916-0x4395C clears the trick and the winner
    and takes the attract maze's header byte. Seed 11752: a game ended on trick 0x11, and gauntpy
    kept it into the high-score page."""
    from gauntpy.game.subsystems.attract import start_attract_screen

    state = GameState(game_mode=GameMode.NORMAL)
    state.secret_trick_id, state.secret_player = 0x11, 1
    state.secret_possible_counter = 0
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w8(0x904065, 0x11)
    machine.w8(0x904063, 1)
    machine.install_slapstic()
    machine.call(0x44414, int(mode) & 0xFFFF)
    assert machine.halted
    start_attract_screen(state, int(mode))
    assert (machine.r8(0x904065), machine.r8(0x904063)) == (
        state.secret_trick_id & 0xFF, state.secret_player & 0xFF)
    assert state.secret_trick_id != 0x11


def test_initials_count_down_beside_a_secret_winner_naming_itself_as_in_the_rom():
    """0x4A53A's loop serves every hero, and calls 0x54FE8 only in the turn of the hero whose status
    is 0x20. Seed 11259: hero 0 was entering initials while hero 1, the secret room's winner, named
    itself, and gauntpy ran only the winner's editor, so hero 0's countdowns stood still."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    initials, winner = state.players[0], state.players[1]
    initials.status, winner.status = int(PlayerStatus.DYING), int(PlayerStatus.SECRET_NAME_ENTRY)
    initials.state_timer, initials.name_entry_repeat_delay, initials.initials_cursor = 721, 3, 2
    winner.state_timer, winner.name_entry_repeat_delay = 423, 160
    state.secret_player = 1
    state.player_input_raw = [0xFFFF] * 4
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w8(0x904063, 1)
    for i, player in enumerate(state.players[:2]):
        machine.w16(0x904A26 + 2 * i, player.state_timer)
        machine.w8(0x904A36 + i, player.name_entry_repeat_delay)
        machine.w8(0x904A3A + 4 * i, player.initials_cursor)
        for k, code in enumerate(player.initials):
            machine.w8(0x904A3B + 4 * i + k, code)
    machine.call(0x4A53A)
    assert machine.halted
    gp.main_move_players(state)
    assert (machine.r16(0x904A26), machine.r8(0x904A36)) == (
        initials.state_timer, initials.name_entry_repeat_delay) == (720, 2)


@pytest.mark.parametrize("landed", [False, True])
def test_the_end_of_an_exit_removes_the_animation_slot_as_the_rom_does(landed):
    """0x4A6B8-0x4A6C0 remove slot 0x15 + player, the exit animation, whatever active_mob_ids
    names. Seed 11435: hero 3's transport landed at 0x183 while it was leaving (0x508D0), and the
    ROM left that record in the maze; gauntpy removed it instead of the animation."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    _hero(state, 0, _cell(4, 4), coin_count=1)
    state.mobs.hpos[_cell(4, 4)] |= 0x0C
    hero, anim, exit_cell, landing = state.players[3], 0x18, _cell(13, 1), _cell(12, 3)
    state.mobs.create(exit_cell, tile=0x8001, hpos=(1 * 16) << 7, vpos=encode_vpos_at_y(13 * 16),
                      obj_type=int(MazeObjIds.EXIT))
    state.mobs.create(anim, tile=0x17A2, hpos=((1 * 16 - 4) << 7) | 0x0F, vpos=encode_vpos_at_y(13 * 16),
                      obj_type=0, state=3, link_into_chain=False)
    state.mobs.insert(anim, depth_key=exit_cell)
    hero.status, hero.character, hero.direction, hero.anim_counter = int(PlayerStatus.EXITING), 3, 4, 0x1F
    hero.mob_slot = anim
    if landed:
        state.mobs.create(landing, tile=0x17A2, hpos=((3 * 16 - 4) << 7) | 0x0F,
                          vpos=encode_vpos_at_y(12 * 16), obj_type=0, state=3)
        hero.mob_slot = landing
    state.level_players_active = 2
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w16(0x9048C8 + 2 * 3, hero.mob_slot)
    machine.w8(0x9049A0 + 3, hero.status)
    machine.w16(0x904928, 2)
    machine.call(0x4A53A)
    assert machine.halted
    gp.main_move_players(state)
    assert machine.r16(0x9048C8 + 2 * 3) == hero.mob_slot == 0
    assert state.mobs.picture[landing] == (0x17A2 if landed else 0)
    assert {slot: rom for slot in range(0, 1024)
            if (rom := (*machine.record(slot), machine.r16(rom_exec._LINK + 2 * slot) & 0x3FF,
                        machine.r16(rom_exec._STATE + 2 * slot) & 0x3FF))
            != (*_python_record(state, slot), state.mobs.link[slot] & 0x3FF,
                state.mobs.state_link[slot] & 0x3FF)} == {}


@pytest.mark.parametrize("corner", [None, MazeObjIds.TREASURE])
def test_a_hero_with_no_position_tells_the_thief_of_the_corner_as_the_rom_does(corner):
    """With the stick centred the core still ends at the cell test (0x424CA): a record whose H and V
    are 0 names the bottom-left corner, 0x3E0, and moving into it tells the thief (0x42526). Seeds
    12001 and 12124: gauntpy moved the hero without telling it, and the thief's trail parted."""
    from gauntpy.game.subsystems.thief import _path_grid_offset

    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    cell = _cell(31, 26)
    _hero(state, 0, cell, coin_count=1)
    state.mobs.hpos[cell], state.mobs.vpos[cell] = 0, 0
    state.level_players_active = 1
    if corner is not None:
        maze_place_object(state, 0x3E0, int(corner), 1)
    state.thief_victim, state.thief_victim_pos = 0, cell
    state.player_input_raw = [0xFFFF] * 4
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x4A53A)
    assert machine.halted
    gp.main_move_players(state)
    assert machine.r16(0x9048C8) == state.players[0].mob_slot == 0x3E0
    assert machine.r16(0x904B98) == state.thief_victim_pos == 0x3E0
    offset = _path_grid_offset(cell)
    assert machine.r8(0x905054 + offset) == state.path_direction_grid[offset] != 0


def test_the_tally_leaves_the_treasure_timer_and_voice_as_the_rom_does():
    """show_level_end_bonus_screen (0x4D476) writes neither 0x9049E8 nor 0x904BC2: only the last
    hero's exit clears the timer (0x52E88), and the voice changes only at ten seconds and on owning
    up (0x4D33C, 0x4D3CE). Seed 12051: a room left during a fake countdown kept voice 2."""
    from gauntpy.game.subsystems.treasure_rooms import show_level_end_bonus_screen

    state = GameState(game_mode=GameMode.NORMAL)
    _hero(state, 0, _cell(5, 5), coin_count=1)
    state.mazenum_current, state.levelnum_current = 104, 209
    state.treasure_timer, state.treasure_voice_set = 300, 2
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.w16(0x9049E8, 300)
    machine.w16(0x904BC2, 2)
    machine.install_slapstic()
    machine.call(0x4D476)
    assert machine.halted
    show_level_end_bonus_screen(state)
    assert (machine.r16(0x9049E8), machine.r16(0x904BC2)) == (
        state.treasure_timer, state.treasure_voice_set) == (300, 2)


@pytest.mark.parametrize("voice", [1, 2, 3, 4])
def test_a_leftover_fake_countdown_speaks_the_bytes_the_rom_does(voice, monkeypatch):
    """0x4D378-0x4D3A0 test only that six seconds or more are left. A voice set left by a game that
    ended during a fake countdown is read from the start of the next treasure room, past its five
    numbers and the table. Seed 14328: gauntpy stopped with an IndexError at 25 seconds."""
    from gauntpy.game.subsystems import treasure_rooms

    for seconds in range(6, 27):
        if seconds == 10:
            continue                             # 0x4D330 rolls a new voice set here
        state = GameState(game_mode=GameMode.NORMAL)
        state.rng.seed = 0x1234
        _hero(state, 0, _cell(5, 5), coin_count=1)
        state.mobs.hpos[_cell(5, 5)] |= 0x0C
        state.level_players_active = 1
        state.mazenum_current, state.levelnum_current = 104, 53
        state.treasure_timer, state.treasure_voice_set = seconds * 60 + 1, voice
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        for address, value in ((0x904000, 104), (0x904004, 53), (0x9049E8, seconds * 60 + 1),
                               (0x904BC2, voice), (0x904BC0, 0), (0x904A4E, 0), (0x904928, 1)):
            machine.w16(address, value)
        rom_sounds, our_sounds = [], []
        machine.hook_add(rom_exec.unicorn.UC_HOOK_CODE, lambda cpu, *_, out=rom_sounds: out.append(
            cpu.mem_read(cpu.reg_read(rom_exec.registers.UC_M68K_REG_A7) + 7, 1)[0]), begin=0x4AD76, end=0x4AD76)
        monkeypatch.setattr(treasure_rooms, "sound_play", lambda st, code, out=our_sounds: out.append(code & 0xFF))
        machine.call(0x4D29E)
        assert machine.halted
        treasure_rooms.main_treasure_timer(state)
        assert rom_sounds and rom_sounds == our_sounds, (seconds, rom_sounds, our_sounds)
        assert machine.r16(0x904BC2) == state.treasure_voice_set


# --- crash reports --------------------------------------------------------------

def test_starting_unicorn_is_quiet_and_a_real_crash_is_not(tmp_path):
    """conftest.py hides Unicorn's start-up fault from faulthandler, and only that."""
    (tmp_path / "test_crash.py").write_text(
        "import faulthandler\n"
        "import rom_exec\n"
        "def test_crash():\n"
        "    rom_exec.RomMachine()\n"
        "    rom_exec.RomMachine()\n"
        "    faulthandler._read_null()\n",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p", "no:cacheprovider",
         "--rootdir", str(tmp_path), str(tmp_path / "test_crash.py")],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            str(root / name) for name in ("tests", "tools", "src"))},
    )
    assert run.returncode != 0
    assert run.stderr.count("Current thread") == 1, run.stderr
    assert "test_crash.py" in run.stderr


def _run_one_passing_test(directory: Path, *options: str, **environment: str) -> subprocess.CompletedProcess:
    """pytest on one test that passes, in ``directory``, under this suite's conftest.py."""
    (directory / "test_nothing.py").write_text("def test_nothing():\n    pass\n", encoding="utf-8")
    root = Path(__file__).resolve().parents[1]
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *options, "-p", "conftest", "-p", "no:cacheprovider",
         "--rootdir", str(directory), str(directory / "test_nothing.py")],
        cwd=directory, capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            str(path) for path in (directory, root / "tests", root / "src")), **environment},
    )


def test_a_run_without_the_roms_stops_before_any_test(tmp_path):
    """conftest.py names the files that are missing; it never lets a test skip for want of one."""
    run = _run_one_passing_test(tmp_path, GEX_ROM_DIR=str(tmp_path))
    assert run.returncode == pytest.ExitCode.USAGE_ERROR
    assert "136043-1105.10a" in run.stderr
    assert "passed" not in run.stdout


@pytest.mark.parametrize("package", ["unicorn", "capstone"])
def test_a_run_without_a_package_that_reads_the_rom_stops_before_any_test(tmp_path, package):
    (tmp_path / "hide_package.py").write_text(
        f"import sys\nsys.modules[{package!r}] = None\n", encoding="utf-8")
    run = _run_one_passing_test(tmp_path, "-p", "hide_package")
    assert run.returncode == pytest.ExitCode.USAGE_ERROR
    assert f"not installed: {package}\n" in run.stderr
    assert "passed" not in run.stdout


def test_a_reused_machine_starts_as_a_new_one():
    """RomMachine(reuse=True) hands out one CPU per process, reset to a new machine's state."""
    fresh = rom_exec.RomMachine()
    first = rom_exec.RomMachine(reuse=True)
    first.w16(0x904BFC, 0x1234)
    first.w16(0x100000, 0xBEEF)
    hits = first.count_calls(0x5FC4E)
    first.install_slapstic()
    first.cpu.reg_write(rom_exec.registers.UC_M68K_REG_D3, 0x55)

    second = rom_exec.RomMachine(reuse=True)
    assert first.cpu is None, "the machine that had the CPU gives it up"
    assert (second.r16(0x904BFC), second.r16(0x100000)) == (0, 0)
    assert bytes(second.cpu.mem_read(0x38000, 0x8000)) == bytes(fresh.cpu.mem_read(0x38000, 0x8000))
    assert second.cpu.reg_read(rom_exec.registers.UC_M68K_REG_D3) == 0
    second.call(0x5FC4E)                            # getrandom: the old counting hook is gone
    assert hits == [0]


def test_the_sound_boards_replies_are_handled_as_the_rom_handles_them(monkeypatch):
    """sound_response (0x42D0A) over each kind of reply, holdoff, fault, timer and retry count, with the
    OS's three sound calls answered here. The acknowledgement goes on into the idle handling (S-309)."""
    import itertools

    from gauntpy.game.subsystems import sound

    answer = {}
    machine = rom_exec.RomMachine()
    d0 = rom_exec.registers.UC_M68K_REG_D0
    for address, name in ((0x178, "reply"), (0x172, "accepted"), (0x254, "reset")):
        machine.cpu.mem_write(address, b"\x4e\x75")
        machine.hook_add(rom_exec.unicorn.UC_HOOK_CODE,
                         lambda cpu, *_, name=name: cpu.reg_write(d0, answer.get(name, 0)), address, address)
    monkeypatch.setattr(sound, "send_status_query", lambda _state: bool(answer["accepted"]))
    words = ((0x9049EE, "sound_holdoff"), (0x9049F0, "sound_queue_state"), (0x9049F2, "sound_idle_timer"),
             (0x9049F4, "sound_retry_count"))
    replies, holdoffs, faults = (0xFFFF, 0xFF, 0x00, 0x31), (0, 1, 2, 0xB4), (0, 1, 8)
    for reply, holdoff, fault, idle, retries, accepted in itertools.product(
            replies, holdoffs, faults, (0, 1, 240), (0, 0xB3, 0xB4), (0, 1)):
        state = GameState(sound_holdoff=holdoff, sound_queue_state=fault, sound_idle_timer=idle,
                          sound_retry_count=retries, sound_queue=[0x11],
                          sound_incoming=[] if reply == 0xFFFF else [reply])
        for address, name in words:
            machine.w16(address, getattr(state, name))
        machine.w8(0x90404B, 0x11)
        machine.w8(0x904054, 0)
        machine.w8(0x904053, 1)
        answer.update(reply=reply, accepted=accepted)
        machine.call(0x42D0A)
        assert machine.halted
        sound.sound_response(state)
        case = f"reply {reply:#x} holdoff {holdoff} fault {fault} idle {idle} retries {retries} sent {accepted}"
        assert [machine.r16(address) for address, _ in words] == [
            getattr(state, name) & 0xFFFF for _, name in words], case
        assert (machine.r8(0x904053) != machine.r8(0x904054)) == bool(state.sound_queue), case
