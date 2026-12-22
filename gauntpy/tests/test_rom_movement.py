"""Each hero-movement routine against the ROM's own (0x41BF0-0x42A64), in crowded random surroundings.

``test_rom_execution`` walks a hero through chosen situations. Here every routine is entered at its
own address with the ROM's registers set, on both sides from the same state, and the whole MOB
table is compared afterwards.
"""

from __future__ import annotations

import copy
import random
import sys
from pathlib import Path

import pytest
from unicorn import m68k_const as reg

from gauntpy.game.constants import GameMode, MazeObjIds, PlayerPower, PlayerStatus
from gauntpy.game.coords import encode_vpos_at_y, mob_cell_of
from gauntpy.game.state import GameState
from gauntpy.game.subsystems import player_movement as pm
from gauntpy.game.subsystems import players as gp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rom_exec  # noqa: E402

_CARRY, _ZERO = 0x01, 0x04
_MOVABLE, _WALL = 0x20F6, 0x8000
_STUBS = 0x9E0000                                 # RAM the game does not have

# What may stand near the hero: (object type, picture). Pictures with bit 15 are the placed tiles.
_THINGS = [
    (MazeObjIds.WALL_REGULAR, _WALL), (MazeObjIds.WALL_REGULAR, _WALL), (MazeObjIds.WALL_REGULAR, _WALL),
    (MazeObjIds.WALL_MOVABLE, _MOVABLE), (MazeObjIds.WALL_MOVABLE, _MOVABLE),
    (MazeObjIds.KEY, 0x8AFC), (MazeObjIds.FOOD_INVULN, 0x8AFC),
    (MazeObjIds.MONST_GHOST, 0x0890), (MazeObjIds.MONST_GRUNT, 0x0890), (MazeObjIds.MONST_DEATH, 0x0890),
    (MazeObjIds.GEN_GHOST2, 0x8890),
]


def _cell(row: int, col: int) -> int:
    return (row << 5) | (col & 0x1F)


def _record(state, rng, slot, kind, picture):
    """A record a few pixels off its cell, as a moving one is; placed tiles stand on the grid."""
    row, col = slot >> 5, slot & 0x1F
    dx = dy = 0
    if not picture & 0x8000:
        dx, dy = rng.randint(-7, 7), rng.randint(-7, 7)
    low = {MazeObjIds.MONST_GHOST: 2, MazeObjIds.MONST_GRUNT: 5}.get(kind, 0)
    state.mobs.create(slot, tile=picture, hpos=(((col * 16 - 4 + dx) << 7) & 0xFF80) | low,
                      vpos=(encode_vpos_at_y(row * 16) + (dy << 7)) & 0xFFFF, obj_type=int(kind))


def _hero(state, rng, index, slot):
    row, col = slot >> 5, slot & 0x1F
    while True:
        h = (((col * 16 - 4 + rng.randint(-8, 8)) << 7) & 0xFF80) | 0x0C + index
        v = (encode_vpos_at_y(row * 16) + (rng.randint(-8, 8) << 7) & 0xFFFF) | 0x12
        if mob_cell_of(h, v) == slot:
            break
    state.mobs.create(slot, tile=0x1E0D, hpos=h, vpos=v, obj_type=0, state=index)
    player = state.players[index]
    player.status = PlayerStatus.ALIVEHERE
    player.mob_slot, player.health, player.coincount = slot, 900, 1
    player.character, player.facing_dir = rng.randrange(4), rng.randrange(8)
    player.keysnum = rng.randrange(3)
    player.powers = rng.choice((0, 0, int(PlayerPower.FIGHT), int(PlayerPower.TRANSPORT)))
    player.stundelay = rng.choice((0, 0, 0, 5))
    state.player_fighting_dir[index] = rng.choice((0, player.facing_dir + 1))
    state.player_input_raw[index] = 0xFF0F | rng.randrange(16) << 4


def _world(seed: int, density: float = 0.4) -> GameState:
    """One to three heroes in a 5 by 5 block of walls, creatures and pickups, anywhere in the maze."""
    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    row = rng.choice((1, 2, 31, 30, rng.randrange(3, 30)))
    col = rng.choice((0, 31, rng.randrange(32), rng.randrange(32)))
    _hero(state, rng, 0, _cell(row, col))
    others = rng.randrange(3)
    for index in range(1, 1 + others):
        near = [_cell(r, col + c) for r in range(max(1, row - 1), min(31, row + 1) + 1) for c in (-1, 0, 1)]
        free = [slot for slot in near if not state.mobs.picture[slot]]
        _hero(state, rng, index, rng.choice(free))
    for r in range(max(1, row - 2), min(31, row + 2) + 1):
        for c in range(-2, 3):
            slot = _cell(r, col + c)
            if not state.mobs.picture[slot] and rng.random() < density:
                _record(state, rng, slot, *rng.choice(_THINGS))
    state.level_players_active = 1 + others
    state.level_flags_4 = rng.choice((0, 0x80))
    state.scroll_x = (col * 16 - rng.randrange(0, 240)) & 0x1FF
    state.scroll_y = (row * 16 - rng.randrange(0, 240)) & 0x1FF
    state.rng.seed = rng.randrange(0x10000)
    state.player_it = rng.choice((0xFFFF, 0, 1 if others else 0xFFFF))
    state.thief_victim, state.thief_victim_pos = 0, _cell(row, col)
    state.idle_timer, state.escape_timer = 77, 88
    state.movement_type = rng.randrange(3)
    # Leave the separations as something no probe writes, so an unwritten one is seen.
    state.collision_dist_H = state.collision_dist_V = 0x1234
    state.shothit_dist_H = state.shothit_dist_V = 0x4321
    return state


def _machine(state) -> "rom_exec.RomMachine":
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state), reuse=True, as_is=True)
    for address, value in ((0x904024, state.collision_dist_H), (0x904026, state.collision_dist_V),
                           (0x904028, state.shothit_dist_H), (0x90402A, state.shothit_dist_V),
                           (0x904A0E, 0), (0x904A60, 2 * state.monster_iter_ptr)):
        machine.w16(address, value)
    return machine


def _enter(machine, address, d=(), args=()):
    """Call a register-argument routine; returns (D1 as a slot, the condition codes).

    It is called from ``jsr address; move.w sr,d6; rts``, since the answer is in the flags and the
    emulator's own copy of them is not up to date once it has stopped.
    """
    stub = _STUBS + (address & 0xFFFF)              # one each: a reused CPU keeps its translations
    machine.cpu.mem_write(stub, b"\x4e\xb9" + address.to_bytes(4, "big") + b"\x40\xc6\x4e\x75")
    for number, value in enumerate(d):
        machine.cpu.reg_write(getattr(reg, f"UC_M68K_REG_D{number}"), value & 0xFFFFFFFF)
    for name, value in (("A2", 0x902000), ("A3", 0x902800), ("A4", 0x903000)):
        machine.cpu.reg_write(getattr(reg, f"UC_M68K_REG_{name}"), value)
    machine.call(stub, *args, count=400_000)
    assert machine.halted, hex(machine.fault_pc or 0)
    return ((machine.cpu.reg_read(reg.UC_M68K_REG_D1) & 0xFFFF) >> 1,
            machine.cpu.reg_read(reg.UC_M68K_REG_D6) & 0x1F)


def _separations(state):
    return (state.collision_dist_H, state.collision_dist_V, state.shothit_dist_H, state.shothit_dist_V)


def _mob_table(state):
    mobs = state.mobs
    return [tuple(word & 0xFFFF for word in table[:1024])
            for table in (mobs.picture, mobs.hpos, mobs.vpos, mobs.link, mobs.state_link)]


def _rom_mob_table(machine):
    return [machine.read_words(base, 1024) for base in (
        rom_exec._PICTURE, rom_exec._HPOS, rom_exec._VPOS, rom_exec._LINK, rom_exec._STATE)]


def _signed(value):
    return value - 0x10000 if value & 0x8000 else value


def _python_words(state):
    """The words movement and hand contact write outside the MOB table."""
    return {
        "slots": [p.mob_slot for p in state.players[:3]],
        "deferred": state.player_deferred_move_flags[:3],
        "stun": [p.stundelay for p in state.players[:3]],
        "fighting": state.player_fighting_dir[:3],
        "anim": [p.anim_counter for p in state.players[:3]],
        "keys": [p.keysnum for p in state.players[:3]],
        "score": [p.score for p in state.players[:3]],
        "health": [p.health for p in state.players[:3]],
        "it": state.player_it & 0xFFFF, "contact": bool(state.player_fight_contact),
        "pass": state.movement_type & 0xFFFF, "rng": state.rng.seed & 0xFFFF,
        "idle": state.idle_timer, "escape": state.escape_timer,
        "victim": state.thief_victim_pos, "walk": state.monster_iter_ptr,
        "separations": _separations(state),
    }


def _rom_words(machine):
    return {
        "slots": [machine.player_slot(i) for i in range(3)],
        "deferred": list(machine.read_words(0x9048B4, 3)),
        "stun": list(machine.read_words(0x904A54, 3)),
        "fighting": list(machine.read_words(0x9049AC, 3)),
        "anim": list(machine.read_words(0x9049BC, 3)),
        "keys": [machine.keys(i) for i in range(3)],
        "score": [machine.r32(0x904990 + 4 * i) for i in range(3)],
        "health": [machine.r32(0x904980 + 4 * i) for i in range(3)],
        "it": machine.r16(0x9049DC), "contact": bool(machine.r16(0x904A0E)),
        "pass": machine.r16(0x904BF2), "rng": machine.r16(0x904BFC),
        "idle": machine.r16(0x90490C), "escape": machine.r16(0x9048C6),
        "victim": machine.r16(0x904B98), "walk": machine.r16(0x904A60) >> 1,
        "separations": tuple(machine.read_words(0x904024 + 0, 4)[i] for i in (0, 1, 2, 3)),
    }


# --- the probes ------------------------------------------------------------------

_PROBES = {
    "up": (0x425D0, pm.probe_up, (0, 2)), "down": (0x4260C, pm.probe_down, (0, -2)),
    "left": (0x426D4, pm.probe_left, (-2, 0)), "right": (0x4270C, pm.probe_right, (2, 0)),
}


@pytest.mark.parametrize("name", _PROBES)
def test_each_probe_matches_the_rom(name):
    address, ours, (dh, dv) = _PROBES[name]
    answers = set()
    for seed in range(300):
        state = _world(seed, density=0.25)
        slot = state.players[0].mob_slot
        h = (state.mobs.hpos[slot] + (dh << 7)) & 0xFFFF
        v = (state.mobs.vpos[slot] + (dv << 7)) & 0xFFFF
        machine = _machine(state)
        cell, flags = _enter(machine, address, d=(0, 0, 2 * slot, h, v))
        rom = cell if flags & _CARRY else pm.NO_OVERLAP
        assert ours(state, slot, h, v) == rom, seed
        assert machine.read_words(0x904024, 4) == _separations(state), seed
        answers.add("clear" if rom == pm.NO_OVERLAP else "edge" if rom == 0 else "record")
    assert {"clear", "record"} <= answers
    assert ("edge" in answers) == (name in ("up", "down"))


# --- movable walls ----------------------------------------------------------------

_PUSHES = {
    "right": (0x4280E, pm.push_wall_right, (0, 1)), "left": (0x428A4, pm.push_wall_left, (0, -1)),
    "down": (0x4293A, pm.push_wall_down, (1, 0)), "up": (0x429D0, pm.push_wall_up, (-1, 0)),
}


@pytest.mark.parametrize("name", _PUSHES)
def test_each_wall_push_matches_the_rom(name):
    """Moved, stopped by a cell or by the maze's edge, and dissolved in an exit or a transporter."""
    address, ours, (dr, dc) = _PUSHES[name]
    outcomes = set()
    for seed in range(200):
        state = _world(seed, density=0.2)
        rng = random.Random(seed)
        row, col = rng.choice((1, 31, rng.randrange(2, 31))), rng.randrange(32)
        wall = _cell(row, col)
        if state.mobs.picture[wall]:
            continue
        _record(state, rng, wall, MazeObjIds.WALL_MOVABLE, _MOVABLE)
        state.monster_iter_ptr = rng.choice((0, wall))
        state.secret_trick_id = rng.choice((0, 10))
        state.secret_player = 0xFF
        ahead = _cell(row + dr, col + dc)
        if 0x20 <= ahead < 0x400 and not state.mobs.picture[ahead] and rng.random() < 0.5:
            _record(state, rng, ahead, *rng.choice((
                (MazeObjIds.EXIT, 0x8444), (MazeObjIds.TRANSPORTER, 0x8444), (MazeObjIds.WALL_REGULAR, _WALL))))
        machine = _machine(state)
        machine.w8(0x904063, 0xFF)
        cell, flags = _enter(machine, address, d=(0, 0, 2 * wall), args=(2 * 1,))            # the caller's saved D5
        rom = pm.NO_OVERLAP if flags & _ZERO else cell
        assert ours(state, wall, 1) == rom, seed
        assert _mob_table(state) == _rom_mob_table(machine), seed
        assert machine.r16(0x904A60) >> 1 == state.monster_iter_ptr, seed
        assert machine.r8(0x904063) == state.secret_player & 0xFF, seed
        moved = 0x20F6 in state.mobs.picture and state.mobs.picture[wall] != _MOVABLE
        outcomes.add("stopped" if rom != pm.NO_OVERLAP else "next cell" if moved else "stayed or dissolved")
        outcomes.add("named" if state.secret_player == 1 else "")
    assert {"stopped", "next cell", "stayed or dissolved", "named"} <= outcomes


def test_settling_a_pushed_wall_matches_the_rom():
    kept = moved = 0
    for seed in range(200):
        rng = random.Random(seed)
        state = _world(seed, density=0.5)
        wall = _cell(rng.randrange(1, 32), rng.randrange(32))
        if state.mobs.picture[wall]:
            continue
        _record(state, rng, wall, MazeObjIds.WALL_MOVABLE, _MOVABLE)
        state.monster_iter_ptr = rng.choice((0, wall))
        h = (state.mobs.hpos[wall] + (rng.randint(-9, 9) << 7)) & 0xFFFF
        v = (state.mobs.vpos[wall] + (rng.randint(-9, 9) << 7)) & 0xFFFF
        machine = _machine(state)
        _enter(machine, 0x427B4, d=(0, 0, 2 * wall, 0, h, v))
        pm.settle_pushed_wall(state, wall, h, v)
        assert _mob_table(state) == _rom_mob_table(machine), seed
        assert machine.r16(0x904A60) >> 1 == state.monster_iter_ptr, seed
        kept += state.mobs.picture[wall] == _MOVABLE
        moved += state.mobs.picture[wall] != _MOVABLE
    assert kept and moved


# --- the whole move -----------------------------------------------------------------

def _compare_move(seed: int, density: float):
    state = _world(seed, density)
    rng = random.Random(seed ^ 0x5A5A)
    speed = rng.choice((0x80, 0x100, 0x180, 0x200))
    joystick = rng.randrange(16) << 4 | 0x0F            # opposed directions and none at all included
    state.player_deferred_move_flags[0] = rng.choice((0, 0, 0x10, 0x20, 0x40, 0x80))
    state.movement_type = rng.choice((2, 2, 2, 1))
    state.player_input_raw[0] = 0xFF00 | joystick
    machine = _machine(state)
    result = machine.call(0x41BF0, 0, speed, joystick, count=400_000)
    assert machine.halted, (seed, hex(machine.fault_pc or 0))
    ours = pm.player_try_move(state, 0, speed, joystick)
    assert ours == result & 0xFFFF, seed
    assert _python_words(state) == _rom_words(machine), seed
    assert _mob_table(state) == _rom_mob_table(machine), seed
    return state


@pytest.mark.parametrize("batch", range(8))
def test_a_move_in_a_crowd_matches_the_rom(batch):
    """Result, every MOB record, and every word outside the table that a move can write."""
    for seed in range(batch * 150, (batch + 1) * 150):
        _compare_move(seed, density=0.15 + 0.1 * (seed % 4))


def _record_at(state, slot, kind, picture, low=0):
    state.mobs.create(slot, tile=picture, hpos=((((slot & 0x1F) * 16 - 4) << 7) & 0xFF80) | low,
                      vpos=encode_vpos_at_y((slot >> 5) * 16), obj_type=int(kind))


def _compare(state, speed, joystick, where):
    state.player_input_raw[0] = 0xFF00 | joystick                 # what the squeeze reads (0x4FEE8)
    machine = _machine(state)
    result = machine.call(0x41BF0, 0, speed, joystick, count=400_000)
    assert machine.halted, (where, hex(machine.fault_pc or 0))
    assert pm.player_try_move(state, 0, speed, joystick) == result & 0xFFFF, where
    assert _python_words(state) == _rom_words(machine), where
    assert _mob_table(state) == _rom_mob_table(machine), where


_STEPS = {"right": (0x10, 0, 1), "left": (0x20, 0, -1), "down": (0x40, 1, 0), "up": (0x80, -1, 0)}


@pytest.mark.parametrize("name", _STEPS)
def test_a_nudge_off_a_walls_corner_matches_the_rom(name):
    """A wall diagonally ahead, at every overlap, slides the hero a pixel off it, unless the stick
    is held toward it, the screen ends there, or something stands on that side."""
    switch, dr, dc = _STEPS[name]
    nudges = 0
    beside = (None, (MazeObjIds.WALL_REGULAR, _WALL, 0), (MazeObjIds.KEY, 0x8AFC, 0),
              (MazeObjIds.MONST_GRUNT, 0x0890, 5), (MazeObjIds.MONST_DEATH, 0x0890, 0))
    for side in (-1, 1):
        for offset in range(-7, 8):
            for index, neighbour in enumerate(beside):
                state = GameState(game_mode=GameMode.NORMAL)
                start = _cell(10, 10)
                _hero(state, random.Random(index), 0, start)
                h = ((10 * 16 - 4 + (offset if dr else 0)) << 7) & 0xFF80 | 0x0C
                v = (encode_vpos_at_y(160) + ((offset if dc else 0) << 7)) & 0xFF80 | 0x12
                state.mobs.hpos[start], state.mobs.vpos[start] = h, v
                _record_at(state, _cell(10 + dr + side * abs(dc), 10 + dc + side * abs(dr)),
                           MazeObjIds.WALL_REGULAR, _WALL)
                if neighbour:
                    _record_at(state, _cell(10 - side * abs(dc), 10 - side * abs(dr)), *neighbour)
                state.level_players_active = 1
                state.level_flags_4 = 0x80 if index % 2 else 0
                state.scroll_x, state.scroll_y = 40, 40
                state.thief_victim, state.thief_victim_pos = 0, start
                # The crossing direction held as well, on some: toward the wall or away from it.
                across = (0, 0x40, 0x80) if dc else (0, 0x10, 0x20)
                held = switch | across[(offset + index) % 3]
                state.movement_type, state.idle_timer, state.escape_timer = 2, 77, 88
                before = (state.mobs.hpos[start] if dr else state.mobs.vpos[start])
                _compare(state, 0x100, 0xFF & ~held, (side, offset, index))
                slot = state.players[0].mob_slot
                after = state.mobs.hpos[slot] if dr else state.mobs.vpos[slot]
                nudges += held == switch and before != after
    assert nudges


@pytest.mark.parametrize("name", _STEPS)
def test_a_step_onto_a_transporter_matches_the_rom(name):
    """player_tile_interact answers 2 when the transport starts, and the step is not written (0x42570)."""
    switch, dr, dc = _STEPS[name]
    state = GameState(game_mode=GameMode.NORMAL)
    start, pad = _cell(10, 10), _cell(10 + dr, 10 + dc)
    _hero(state, random.Random(3), 0, start)
    state.players[0].powers = 0
    state.mobs.hpos[start] = ((10 * 16 - 4) << 7) | 0x0C
    state.mobs.vpos[start] = encode_vpos_at_y(160) & 0xFF80 | 0x12
    _record_at(state, pad, MazeObjIds.TRANSPORTER, 0x8444)
    _record_at(state, _cell(20, 20), MazeObjIds.TRANSPORTER, 0x8444)
    state.level_players_active, state.level_flags_4 = 1, 0x80
    state.thief_victim, state.thief_victim_pos = 0, start
    for step in range(12):
        state.movement_type = 2
        _compare(state, 0x100, 0xFF & ~switch, step)
        if state.player_tport_phase[0] >= 0:
            break
    else:
        pytest.fail("the hero never reached the pad")
    assert state.players[0].mob_slot == start and state.thief_victim_pos == pad


# --- facing -------------------------------------------------------------------------

@pytest.mark.parametrize("held", range(16))
def test_every_stick_position_turns_the_hero_as_the_rom_does(held):
    """0x4A998 reads 0x5811C, where opposed directions held together face the hero up.

    A real joystick cannot do that; a keyboard can.
    """
    machine = rom_exec.RomMachine(reuse=True)
    state = GameState(game_mode=GameMode.NORMAL)
    _hero(state, random.Random(1), 0, _cell(10, 10))
    player = state.players[0]
    player.facing_dir, player.stundelay = 5, 0
    state.player_fighting_dir[0] = 0
    joystick = 0xFFFF & ~(held << 4)
    state.player_input_raw[0] = joystick
    gp.main_move_players(state)
    table = [machine.r16(0x5811C + 2 * i) for i in range(16)]
    assert pm._FIGHT_DIRECTION_MAP == table
    assert player.facing_dir == (table[joystick >> 4 & 0x0F] if held else 5)
