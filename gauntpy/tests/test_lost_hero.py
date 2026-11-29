"""A hero the thief has left with no position, and what the ROM does with it (ISSUES S-254).

When a hero's transport lands on the cell the thief has just entered and the thief moves on, the
hero's record keeps its picture with H and V both zero. Its palette nibble, the low bits of H, is
then 0, so every routine that knows a hero by its nibble takes it for a plain record of type 0,
the ROM's type for hero records. These pin what the ROM does in that state, each found by a
two-hero flight (the scratch ``lost_mp`` runs of seeds 1502 and 1505).
"""

from __future__ import annotations

import pytest

from gauntpy.game.constants import GameMode, MazeObjIds, PlayerStatus
from gauntpy.game.coords import encode_hpos, encode_vpos_at_y, pack_slot
from gauntpy.game.low_ram import rom_object_type
from gauntpy.game.state import GameState

pytestmark = pytest.mark.real_positions

_HERO_PICTURE = 0x0C3F


def _hero(state: GameState, index: int, slot: int, lost: bool = False) -> None:
    player = state.players[index]
    player.status, player.health, player.mob_slot = int(PlayerStatus.ALIVE_HERE), 500, slot
    row, col = slot >> 5, slot & 0x1F
    state.mobs.create(
        slot, tile=_HERO_PICTURE,
        hpos=0 if lost else encode_hpos(col * 16 - 4, 0x0C + index),
        vpos=0 if lost else encode_vpos_at_y(row * 16, 3, 3),
        obj_type=0, state=index,                  # a hero record: type 0, as the ROM makes it
    )
    state.player_tile_or_tport_dest[index] = slot


def test_a_hero_record_reads_as_type_0_but_the_thief_and_other_records_do_not():
    state = GameState(game_mode=GameMode.NORMAL)
    hero, thief, key = pack_slot(10, 10), pack_slot(12, 12), pack_slot(14, 14)
    _hero(state, 0, hero, lost=True)
    state.mobs.create(thief, tile=0x0E63, hpos=0, vpos=0, obj_type=int(MazeObjIds.PLAYERSTART))
    state.thief_mob_slot = state.thief_current_pos = thief
    state.mobs.create(key, tile=0x8AFC, hpos=0, vpos=0, obj_type=int(MazeObjIds.KEY))
    state.players[1].mob_slot = key       # a hero arriving by transport names its landing first

    assert rom_object_type(state, hero) == 0
    assert rom_object_type(state, thief) == int(MazeObjIds.PLAYERSTART)
    assert rom_object_type(state, key) == int(MazeObjIds.KEY)


def test_a_lost_hero_migrates_to_the_corner_its_zero_position_names():
    """0x424CA runs at the end of every move call, moved or not: (0, 0) is cell 0x3E0."""
    from gauntpy.game.subsystems.player_movement import player_try_move
    from gauntpy.game.subsystems.input import JOY_RIGHT

    state = GameState(game_mode=GameMode.NORMAL)
    lost = pack_slot(10, 10)
    _hero(state, 0, lost, lost=True)
    player_try_move(state, 0, JOY_RIGHT, 0)
    assert state.players[0].mob_slot in (0x3E0, 0x3E1)
    assert state.mobs.picture[lost] == 0


def test_a_shot_on_a_lost_hero_takes_the_bounds_check():
    """0x4B31E: type 0 is out of range, so the shot simply ends there."""
    from gauntpy.game.subsystems.shot_damage import resolve_shot_hit

    state = GameState(game_mode=GameMode.NORMAL)
    lost = pack_slot(10, 10)
    _hero(state, 1, lost, lost=True)
    state.mobs.create(2, tile=0x17FC, hpos=0, vpos=0, obj_type=0)      # hero 2's shot
    before = state.players[1].health
    resolve_shot_hit(state, lost, 1)
    assert state.players[1].health == before
    assert state.mobs.picture[lost] == _HERO_PICTURE


def test_a_transport_landing_against_a_lost_hero_removes_its_record():
    """0x50CB6-0x50CFE: not an exit, not the thief (type 0x0F), so the record goes."""
    from gauntpy.game.subsystems.player_transport import resolve_move_tile_interaction

    state = GameState(game_mode=GameMode.NORMAL)
    lost = pack_slot(10, 10)
    _hero(state, 1, lost, lost=True)
    _hero(state, 0, pack_slot(5, 5))
    assert resolve_move_tile_interaction(state, lost, 0) == 0
    assert state.mobs.picture[lost] == 0
    assert not any(state.score_display_timer)    # no loot dropped and scored as the thief's


def test_a_landing_record_carries_the_arriving_players_index():
    """0x50984-0x509C8: mob_create gets the player index, whatever the old record held."""
    from gauntpy.game.subsystems.player_movement import _move_player_to_slot

    state = GameState(game_mode=GameMode.NORMAL)
    start, landing = pack_slot(10, 10), pack_slot(20, 20)
    _hero(state, 1, start)
    state.mobs.set_state(start, 0)                # a record that names the other hero
    _move_player_to_slot(state, 1, landing)
    assert state.mobs.state(landing) == 1


def test_a_creature_touching_a_record_charges_the_player_its_state_word_names():
    """0x495CA: the victim is the record's state word, not whoever stands there."""
    from gauntpy.game.subsystems import monster_movement as mm

    state = GameState(game_mode=GameMode.NORMAL)
    cell, monster = pack_slot(11, 10), pack_slot(10, 10)
    _hero(state, 0, cell)
    state.players[1].status, state.players[1].health = int(PlayerStatus.ALIVE_HERE), 500
    state.mobs.set_state(cell, 1)                 # left over from a shared record
    state.mobs.hpos[cell] = (state.mobs.hpos[cell] & ~0x0F) | 0x0D
    state.mobs.create(monster, tile=0x0890, hpos=encode_hpos(10 * 16 - 4, 0x22),
                      vpos=encode_vpos_at_y(10 * 16), obj_type=int(MazeObjIds.MONST_GHOST))
    mm._march_hit_player(state, monster, cell, state.mobs.hpos[monster], state.mobs.vpos[monster])
    assert state.players[1].health < 500
    assert state.players[0].health == 500


def test_the_thief_sees_a_shot_fired_below_the_bottom_edge():
    """0x4FD14-0x4FDCA subtract the V words, so a lost hero's shot below row 31 is below the thief.

    Seed 1502, frame 12,515: the lost hero fires down from (0, 0), the shot stands at V 0xFF09,
    and the thief, two rows up the maze's left edge and walking up, starts a dodge.
    """
    from gauntpy.game.subsystems.thief import thief_find_aligned_shooter

    state = GameState(game_mode=GameMode.NORMAL)
    thief = 0x2E1
    state.thief_current_pos = state.thief_mob_slot = thief
    state.mobs.create(thief, tile=0x0E1B, hpos=0x0600, vpos=0x3E12, obj_type=int(MazeObjIds.PLAYERSTART))
    state.thief_direction = 0
    state.mobs.picture[1], state.mobs.hpos[1], state.mobs.vpos[1] = 0x1CBF, 0x020C, 0xFF09
    state.shot_direction[0] = 4
    assert thief_find_aligned_shooter(state) == 0


def test_a_hero_walking_into_a_lost_hero_is_blocked_not_taken_for_the_thief():
    """0x41D80 then 0x521EC: no hero palette, so mob_collision_test, where type 0 is blocked."""
    from gauntpy.game.subsystems.player_movement import _player_fight_collision

    state = GameState(game_mode=GameMode.NORMAL)
    mover, lost = pack_slot(10, 10), pack_slot(10, 11)
    _hero(state, 0, mover)
    _hero(state, 1, lost, lost=True)
    assert _player_fight_collision(state, 0, lost) == 0
    assert state.player_fighting_dir[0] == 0
    assert state.mobs.picture[lost] == _HERO_PICTURE


def test_the_thief_walking_into_a_lost_hero_clears_its_record():
    """0x4F8EA: type 0 is in the thief's remove table."""
    from gauntpy.game.subsystems.thief import thief_handle_tile_collision

    state = GameState(game_mode=GameMode.NORMAL)
    lost = pack_slot(10, 11)
    _hero(state, 1, lost, lost=True)
    state.thief_current_pos = state.thief_mob_slot = pack_slot(10, 10)
    assert thief_handle_tile_collision(state, lost) == -1
    assert state.mobs.picture[lost] == 0


def test_the_thiefs_placeholder_over_a_hero_keeps_the_thiefs_type():
    """Picture 0x1709 with no hero palette is the thief's placeholder, type 0x0F on the ROM too."""
    state = GameState(game_mode=GameMode.NORMAL)
    cell = pack_slot(10, 11)
    _hero(state, 1, cell)
    state.mobs.unlink_and_clear(cell)
    state.mobs.create(cell, tile=0x1709, hpos=encode_hpos(11 * 16 - 4, 0), vpos=encode_vpos_at_y(160),
                      obj_type=int(MazeObjIds.PLAYERSTART))
    assert rom_object_type(state, cell) == int(MazeObjIds.PLAYERSTART)
