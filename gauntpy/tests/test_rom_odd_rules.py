"""Rules the ROM follows that a reader would not expect, each on the ROM and in gauntpy (S-323)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from gauntpy.game import romtext
from gauntpy.game.constants import GameMode, MazeObjIds, PlayerStatus
from gauntpy.game.coords import HPOS_FLAG_STRIKE, encode_hpos, encode_vpos_at_y
from gauntpy.game.state import GameState
from gauntpy.game.subsystems.camera import main_scroll_playfield
from gauntpy.game.subsystems.dragon import dragon_shot_hit
from gauntpy.game.subsystems.monster_contact import monster_playerhit
from gauntpy.game.subsystems.shot_damage import resolve_shot_hit

_NAME = "gauntpy_rom_exec"
if _NAME not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        _NAME, Path(__file__).resolve().parents[1] / "tools" / "rom_exec.py")
    sys.modules[_NAME] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules[_NAME])
rom_exec = sys.modules[_NAME]

_STRIKE_BIT = 0x20
_TRICK_FLAGS = 0x904872


def _hero(state: GameState, index: int, cell: int, health: int = 500) -> None:
    player = state.players[index]
    player.status, player.mob_slot, player.health = int(PlayerStatus.ALIVEHERE), cell, health
    state.mobs.create(cell, tile=0x1E0D, hpos=encode_hpos((cell & 31) * 16 - 4, palette=12 + index),
                      vpos=encode_vpos_at_y((cell >> 5) * 16), obj_type=0, state=index)
    state.level_players_active += 1


@pytest.mark.parametrize("hits, passes", [(0, False), (1, False), (2, True)])
def test_two_late_hits_give_the_dragons_killer_the_trick_back(hits, passes):
    """Killing the dragon sets the killer's count to 2 (0x54444); shots still flying add to it."""
    head, hero, shot = 20 * 32 + 10, 28 * 32 + 10, 5
    state = GameState(game_mode=GameMode.NORMAL)
    state.mobs.create(head, tile=0xA2E0, hpos=((head & 31) << 11) | 8, vpos=(11 << 11) | 0x1B,
                      obj_type=int(MazeObjIds.MONST_DRAGON), state=0)
    state.dragon_seg_mob_ids = [head, head - 32, head + 1, head - 31]
    state.dragon_facing, state.dragon_state = 2, 8
    state.dragon_anim_ctr, state.dragon_hits = 8, 8
    state.secret_trick_id = 9
    _hero(state, 0, hero)
    state.mobs.picture[shot], state.mobs.hpos[shot], state.mobs.vpos[shot] = 0xBEEF, 0x502E, 0x2012

    machine = rom_exec.RomMachine.from_state(state)
    machine.w16(0x904880, 8)
    machine.w16(0x904892, 8)
    machine.w16(0x904886, state.dragon_path_num & 0xFFFF)
    machine.w8(0x904065, 9)
    machine.call(0x54112, head + 0x800, 0)
    dragon_shot_hit(state, head + 0x800, 0)
    assert machine.halted
    assert (machine.r16(0x904894), machine.r8(_TRICK_FLAGS)) == (0, 2)
    assert (state.dragon_seg_mob_ids[0], state.secret_tricks_flags[0]) == (0, 2)
    assert machine.picture(shot) == state.mobs.picture[shot] == 0xBEEF, "the shot outlives the dragon"

    for _ in range(hits):
        machine.call(0x4AF50, hero, shot - 1)
        assert machine.halted
        resolve_shot_hit(state, hero, shot - 1)
    count = machine.r8(_TRICK_FLAGS)
    assert count == state.secret_tricks_flags[0] == 2 + hits
    assert (count & 3 == 0) is passes              # the exit's test, 0x52BF0


def test_the_camera_ignores_a_hero_too_far_from_the_rest():
    """0x46CAA drops a hero more than 320 pixels beyond the far side of the party, on that axis."""
    def scrolls(cells):
        state = GameState(game_mode=GameMode.NORMAL)
        state.scroll_x, state.scroll_y = 0, 200
        for index, cell in enumerate(cells):
            _hero(state, index, cell)
            state.player_tport_phase[index] = -1
        machine = rom_exec.RomMachine.from_state(state)
        out = []
        for _ in range(20):
            machine.call(0x46CAA, count=200_000)
            assert machine.halted
            main_scroll_playfield(state)
            rom = machine.r16(0x904008), machine.r16(0x90400A)
            assert rom == (state.scroll_x & 0xFFFF, state.scroll_y & 0xFFFF)
            out.append(rom)
        return out

    row = 20 * 32
    alone = scrolls([row + 4])
    assert scrolls([row + 4, row + 28]) == alone, "24 columns away: left out"
    assert scrolls([row + 4, row + 14]) != alone, "10 columns away: counted"


@pytest.mark.parametrize("generator", range(int(MazeObjIds.GEN_GHOST1), int(MazeObjIds.GEN_GHOST1) + 18))
def test_a_monster_shot_destroys_only_a_ghost_generator(generator):
    """0x4BCCA-0x4BCF2: a hit that should destroy any other generator leaves it as it was."""
    cell, demon_shot = 12 * 32 + 12, 4
    state = GameState(game_mode=GameMode.NORMAL, level_players_active=1)
    state.mobs.create(cell, tile=1, hpos=encode_hpos(12 * 16 - 4, palette=5), vpos=encode_vpos_at_y(192),
                      obj_type=generator, state=0)
    slot = demon_shot + 1
    state.mobs.picture[slot], state.mobs.hpos[slot], state.mobs.vpos[slot] = 0x100, 0x600E, 0x9009
    machine = rom_exec.RomMachine.from_state(state)
    machine.call(0x4AF50, cell, demon_shot)
    assert machine.halted
    resolve_shot_hit(state, cell, demon_shot)
    rom = machine.picture(cell), machine.r16(0x903800 + 2 * cell) >> 10
    assert rom[0] == state.mobs.picture[cell]
    if rom[0]:
        assert rom[1] == state.mobs.obj_type(cell)
        weakest = (generator - int(MazeObjIds.GEN_GHOST1)) % 3 == 0
        assert rom[1] == (generator if weakest else generator - 1)
    assert (rom[0] == 0) is (generator == int(MazeObjIds.GEN_GHOST1))


def test_the_tenth_tip_is_never_drawn():
    """0x4C12A draws one of nine tips from a table of ten, whatever the seed."""
    state = GameState(game_mode=GameMode.NORMAL)
    machine = rom_exec.RomMachine.from_state(state)
    push, count = machine.r16(0x4C12A), machine.r16(0x4C12C)
    assert (push, count) == (0x4878, 9)              # pea 9.w
    drawn = set()
    for seed in range(0x10000):
        machine.w16(0x904BFC, seed)
        drawn.add(machine.call(0x5FC4E, count))
    assert drawn == set(range(9))
    assert romtext.GAMEPLAY_TIPS[9] == ("JOYSTICK CONTROLS", "EXIT FROM TRANSPORTER")
    for table, line in ((0x59736, 0), (0x5975E, 1)):
        text = romtext.GAMEPLAY_TIPS[9][line].encode() + b"\0"
        address = machine.r32(table + 4 * 9)
        assert bytes(machine.r8(address + i) for i in range(len(text))) == text


def test_bit_5_of_a_creatures_h_word_is_a_blow_not_a_step():
    """0x49926: a creature's first touch sets the bit and does no harm."""
    hero, grunt = 12 * 32 + 12, 12 * 32 + 13
    state = GameState(game_mode=GameMode.NORMAL)
    _hero(state, 0, hero)
    state.mobs.create(grunt, tile=1, hpos=encode_hpos(13 * 16 - 4, palette=4), vpos=encode_vpos_at_y(192),
                      obj_type=int(MazeObjIds.MONST_GRUNT), state=0)
    machine = rom_exec.RomMachine.from_state(state)
    machine.call(0x495A6, 0, grunt)
    assert machine.halted
    monster_playerhit(state, 0, grunt)
    assert HPOS_FLAG_STRIKE == _STRIKE_BIT
    assert machine.r16(0x902800 + 2 * grunt) == state.mobs.hpos[grunt]
    assert state.mobs.hpos[grunt] & _STRIKE_BIT
    assert machine.r32(0x904980) == state.players[0].health == 500, "nothing lost on the first touch"
