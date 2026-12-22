"""Hero movement: ``player_try_move`` (0x41BF0), its core, and the routines the core calls.

The core moves one axis at a time -- right, left, down, up -- and each axis reads the same
way: take the whole step, probe the three cells ahead, and act on the first record the hero
now overlaps. The step stands, is taken back, is rounded to the even pixel against a wall, or
turns into a push (a movable wall) or a shove (another hero). Then ``_finish_move`` gives the
record to the cell its position names.

Positions are the MOB record's own words: a pixel is 0x80, and V grows *up* the screen. The
joystick is the raw word, whose switches are active low: a clear bit is a direction held.
The ROM keeps the hero's slot, H and V in D2-D4, the player in D5, the speed in D6 and the
joystick in D7; here they are ``slot``, ``h``, ``v``, ``player_index``, ``speed`` and
``joystick``.
"""

from __future__ import annotations

from ..constants import FIRST_PLAYABLE_SLOT, GENERATOR_TYPES, GameMode, MazeObjIds, PlayerPower, PlayerStatus
from ..coords import POS_SHIFT, encode_hpos, encode_vpos_at_y, mob_cell_of, replace_position
from ..state import GameState
from .mob_probes import NO_OVERLAP, mob_probe_candidate as tile_lookup_core
from .sound import sound_play as _sound_play
from .player_data import (
    _FIGHT_PASS_TYPES as _FIGHT_PASS_TYPES,
    _NO_MOVE as _NO_MOVE,
    _PLAYER_OFFSCREEN as _PLAYER_OFFSCREEN,
    _TOP_PLAYER_BOUNDARY_V as _TOP_PLAYER_BOUNDARY_V,
    _WALL_PICTURE as _WALL_PICTURE,
)

_DIALOG_LOCKED_TREASURE = 0x08000000  # record 27, mob_collision_test 0x52614

# The four direction switches of the raw word (05_data_reference.md §3.11), active low.
_JOY_RIGHT = 0x10   # bit 4
_JOY_LEFT  = 0x20   # bit 5
_JOY_DOWN  = 0x40   # bit 6
_JOY_UP    = 0x80   # bit 7

_PIXEL = 1 << POS_SHIFT                               # 0x80, one pixel in a position word
_EVEN_PIXEL = 0xFF7F                                  # the wall arms' andi.w: the odd pixel dropped
_MOVABLE_WALL_PICTURE = 0x20F6                        # 0x41C84
_NUDGE_OVERLAP = 0x540                                # 0x41CDA: a wall this far across may nudge the hero
_SHOVE_SLIDE_OVERLAP = 0x3C0                          # 0x41E46: a shove this far across also slides
# The windows are measured from the record's own position, not the sprite's far edge.
_SCREEN_H_SPAN = 0x7000                               # 0x41C66
_SCREEN_V_SPAN = 0x7400                               # 0x420A6
_DOOR_REACT_H_LIMIT = 0x5C0                           # 0x522DC
_DOOR_REACT_V_LIMIT = 0x4C0                           # 0x522D8
_HAND_POWER = (2, 2, 1, 1, 3, 3, 2, 2)                # fight.c handpower
_HAND_RANDOM = (0, 0, 0, 2)                           # fight.c rhandpower
_GENERATOR_FIGHT_POWER = (3, 2, 0, 0, 4, 3, 0, 1)    # fight.c generpwr

#: 0x41BD0, indexed [target character][mover character]: whether a hero
#: pressing back toward the mover can still be shoved by that class.
_SHOVE_PERMITTED = (
    (0, 0, 0, 0),
    (0, 0, 0, 0),
    (2, 2, 0, 1),
    (1, 1, 0, 0),
)

# player_speed_normal -- transcribed from ROM 0x580A8 (row76.bin offset
# 0x180A8), 8 words indexed by ``character + 4 * extra_speed_power``.  Verified
# by disassembly of main_move_players (0x4A92C-0x4A942): d2 = character, then
# ``btst #0`` of player_powers (POWER_SPEED_BIT) adds 4, then the word is read
# from 0x580A8.  Base: Warrior/Valkyrie/Wizard = 0x80, Elf = 0x100; with the
# extra-speed power all become 0x100.  These are native position words, one
# pixel per 0x80.
_PLAYER_SPEED_NORMAL = [0x80, 0x80, 0x80, 0x100, 0x100, 0x100, 0x100, 0x100]
# player_anim_rate -- ROM 0x580B8 (row76.bin offset 0x180B8), the 8 words
# parallel to player_speed_normal.  main_move_players ANDs the entry with
# ``frame_counter`` at 0x4A950 and adds a +0x80 boost whenever the result is
# non-zero (0x4A95C), so the rate word is a duty-cycle mask, not a divider:
# Warrior/Wizard boost on every odd frame, the Valkyrie on three frames in
# four, the Elf never -- until the extra-speed power swaps the halves, after
# which only the Elf boosts.  This is the sub-pixel smoothing the port used to
# drop, and it is the difference between 2 and 3 px/frame for a Warrior.
_PLAYER_ANIM_RATE = [0x01, 0x03, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01]
_PLAYER_SPEED_BOOST = 0x80
# Mazes 0x73 and above (the treasure/secret rooms) bypass the tables entirely
# and run everyone at 0x100 (0x4A920-0x4A962).
_SPECIAL_MAZE_FIRST = 0x73
_TPORT_PLACEHOLDER_PICTURE = 0x1709  # what a transporting record shows (0x50652, 0x509BE)
_SPECIAL_MAZE_SPEED = 0x100
# POWER_SPEED_BIT (05_data_reference.md §3): player_powers bit 0.
_POWER_SPEED = int(PlayerPower.SPEED)

# joystick_nibble_to_direction -- ROM 0x580FC, indexed by the active-low
# joystick high nibble. Direction order is up, up-right, right, down-right,
# down, down-left, left, up-left; 8 means no valid direction.
_JOYSTICK_NIBBLE_TO_DIRECTION = [
    8, 8, 8, 8, 8, 7, 1, 0, 8, 5, 3, 4, 8, 6, 2, 8,
]
# fight_direction_map -- ROM 0x5811C, the same table for the hero's facing (0x4A998), with 0
# in place of 8: opposite directions held together turn the hero to face up.
_FIGHT_DIRECTION_MAP = [
    0, 0, 0, 0, 0, 7, 1, 0, 0, 5, 3, 4, 0, 6, 2, 0,
]

# direction_column_delta / direction_row_delta -- ROM 0x5B64A / 0x5B65C.
_DIRECTION_COLUMN_DELTA = [0, 1, 1, 1, 0, -1, -1, -1, 0]
_DIRECTION_ROW_DELTA = [-0x20, -0x20, 0, 0x20, 0x20, 0x20, 0, -0x20, 0]


# ROM: part game:0x4A53A | Character/power/frame-mask speed selector extracted from main_move_players at 0x4A920-0x4A962.
def _player_speed_units(state: GameState, player) -> int:  # noqa: ANN001
    """The native position units main_move_players loads into D3 (0x4A920-0x4A962).

    ``mazenum_current >= 0x73`` short-circuits to a flat 0x100.  Otherwise the
    per-character ``player_speed_normal`` word is taken (index shifted by 4 when
    the extra-speed power bit is set) and ``player_anim_rate`` decides whether
    this frame also gets the +0x80 boost.
    """
    if state.mazenum_current >= _SPECIAL_MAZE_FIRST:
        return _SPECIAL_MAZE_SPEED
    idx = (player.character & 0x03) + (4 if player.powers & _POWER_SPEED else 0)
    units = _PLAYER_SPEED_NORMAL[idx]
    if state.frame_counter & _PLAYER_ANIM_RATE[idx]:
        units += _PLAYER_SPEED_BOOST
    return units


# ROM: part game:0x4FEB2,game:0x50224,game:0x50662 | Extracted wrapped row/column neighbor arithmetic shared by corner transport, pad selection and landing-direction selection.
def _direction_neighbor(slot: int, direction: int) -> int:
    """Apply the ROM's independently wrapped row/column direction tables."""
    col = (slot + _DIRECTION_COLUMN_DELTA[direction]) & 0x1F
    row = ((slot & 0x3E0) + _DIRECTION_ROW_DELTA[direction]) & 0x3E0
    return row | col


# =============================================================================
# player_try_move and its core (0x41BF0-0x42596)
# =============================================================================

# ROM: direct game:0x41BF0 | The wrapper: folds and clears the switches a shove cancelled, counts the movement pass, enters the core.
def player_try_move(state: GameState, player_index: int, speed: int, joystick: int) -> int:
    """0x41BF0 -- move one hero by its joystick, and meet what stands in the way (§4.2).

    ``speed`` is in position units (``_player_speed_units``), ``joystick`` the raw active-low
    word. Returns 0xF0 with the bit of each direction that stepped cleared, so 0xF0 is no step.
    """
    joystick |= state.player_deferred_move_flags[player_index]             # 0x41C08
    state.player_deferred_move_flags[player_index] = 0
    # main_move_players seeds 2, so the hero's own pass sees 1, a hero it shoves sees 0.
    state.movement_type = (state.movement_type - 1) & 0xFFFF               # 0x41C22
    return player_try_move_core(state, player_index, speed, joystick)


# ROM: direct game:0x41C30 | The four axes in the ROM's order, each with its probe, squeeze, movable-wall, wall, hero and contact arms; the stretches the ROM repeats per axis (IT and shove, nudges, tail) are functions.
def player_try_move_core(state: GameState, player_index: int, speed: int, joystick: int) -> int:
    """0x41C30 -- the move itself; a shove enters here for the other hero, at one pixel."""
    from .player_transport import squeeze_through_check
    from .thief import thief_track_victim_move

    mobs = state.mobs
    slot = state.players[player_index].mob_slot
    h = mobs.hpos[slot]
    v = mobs.vpos[slot]
    result = _NO_MOVE

    # --- right (0x41C4A) ------------------------------------------------------------
    if not joystick & _JOY_RIGHT and _on_screen_h(state, h + speed):
        h = (h + speed) & 0xFFFF
        blocker = probe_right(state, slot, h, v)
        if blocker == NO_OVERLAP:
            result &= ~_JOY_RIGHT                                          # 0x41E7E
        elif squeeze_through_check(state, blocker, slot, player_index):    # 0x41C78
            thief_track_victim_move(state, blocker, player_index)          # 0x42576
            return result
        elif mobs.picture[blocker] in (_MOVABLE_WALL_PICTURE, _WALL_PICTURE):
            h = (h - speed) & 0xFFFF
            wall = blocker
            if mobs.picture[blocker] == _MOVABLE_WALL_PICTURE:             # 0x41C84
                wall = push_wall_right(state, blocker, player_index)
                if wall != NO_OVERLAP:
                    wall = _push_wall_across_v(state, blocker, slot, player_index)
            if wall != NO_OVERLAP:                                         # 0x41CD2
                h = (h + _PIXEL) & _EVEN_PIXEL
                if state.collision_dist_V > _NUDGE_OVERLAP:
                    row = ((wall - slot) * 2) & 0x7C0
                    if row == 0x40:                                        # the row below: up, away from it
                        if joystick & _JOY_DOWN and _on_screen_v(state, v + _PIXEL):
                            v = _nudge_up(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
                    elif row == 0x7C0:                                     # the row above: down
                        if joystick & _JOY_UP and _on_screen_v(state, v - _PIXEL):
                            v = _nudge_down(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
        elif mobs.hpos[blocker] & 0x0F >= 0x0C:                            # 0x41D80: another hero
            h = (h - speed) & 0xFFFF
            if _shove_hero(state, player_index, blocker, _JOY_RIGHT, h, v, joystick):
                result &= ~_JOY_RIGHT
        elif mob_collision_test(state, blocker, player_index):             # 0x41D8E
            result &= ~_JOY_RIGHT
        else:
            h = (h - speed) & 0xFFFF

    # --- left (0x41E82) -------------------------------------------------------------
    if not joystick & _JOY_LEFT and _on_screen_h(state, h - speed):
        h = (h - speed) & 0xFFFF
        blocker = probe_left(state, slot, h, v)
        if blocker == NO_OVERLAP:
            result &= ~_JOY_LEFT                                           # 0x42086
        elif squeeze_through_check(state, blocker, slot, player_index):    # 0x41EB0
            thief_track_victim_move(state, blocker, player_index)
            return result
        elif mobs.picture[blocker] in (_MOVABLE_WALL_PICTURE, _WALL_PICTURE):
            h = (h + speed) & 0xFFFF
            wall = blocker
            if mobs.picture[blocker] == _MOVABLE_WALL_PICTURE:             # 0x41EBC
                wall = push_wall_left(state, blocker, player_index)
                if wall != NO_OVERLAP:
                    wall = _push_wall_across_v(state, blocker, slot, player_index)
            if wall != NO_OVERLAP:                                         # 0x41F0A
                h &= _EVEN_PIXEL
                if state.collision_dist_V > _NUDGE_OVERLAP:
                    # The other way round from the right arm (0x41F1A): these are whole
                    # cells, so across the column seam the two borrow a row differently.
                    row = ((slot - wall) * 2) & 0x7C0
                    if row == 0x7C0:                                       # the row below: up
                        if joystick & _JOY_DOWN and _on_screen_v(state, v + _PIXEL):
                            v = _nudge_up(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
                    elif row == 0x40:                                      # the row above: down
                        if joystick & _JOY_UP and _on_screen_v(state, v - _PIXEL):
                            v = _nudge_down(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
        elif mobs.hpos[blocker] & 0x0F >= 0x0C:                            # 0x41F88
            h = (h + speed) & 0xFFFF
            if _shove_hero(state, player_index, blocker, _JOY_LEFT, h, v, joystick):
                result &= ~_JOY_LEFT
        elif not mob_collision_test(state, blocker, player_index):         # 0x41F96
            h = (h + speed) & 0xFFFF
        # Only this axis goes past its own result bit when the contact lets the hero through
        # (0x41F9A), so walking left through a pickup reports no step.

    # --- down (0x4208A) -------------------------------------------------------------
    if not joystick & _JOY_DOWN and _on_screen_v(state, v - speed):
        v = (v - speed) & 0xFFFF
        blocker = probe_down(state, slot, h, v)
        if blocker == NO_OVERLAP:
            result &= ~_JOY_DOWN                                           # 0x422BA
        elif squeeze_through_check(state, blocker, slot, player_index):    # 0x420B8
            thief_track_victim_move(state, blocker, player_index)
            return result
        elif mobs.picture[blocker] in (_MOVABLE_WALL_PICTURE, _WALL_PICTURE):
            v = (v + speed) & 0xFFFF
            wall = blocker
            if mobs.picture[blocker] == _MOVABLE_WALL_PICTURE:             # 0x420C4
                wall = push_wall_down(state, blocker, player_index)
                if wall != NO_OVERLAP:
                    wall = _push_wall_across_h(state, blocker, slot, player_index)
            if wall != NO_OVERLAP:                                         # 0x42112
                v &= _EVEN_PIXEL
                if state.collision_dist_H > _NUDGE_OVERLAP:
                    column = (wall - slot) & 0x1F
                    if column == 0x1F:                                     # the column to the left: right
                        if joystick & _JOY_LEFT and _on_screen_h(state, h + _PIXEL):
                            h = _nudge_right(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
                    elif column == 1:                                      # the column to the right: left
                        if joystick & _JOY_RIGHT and _on_screen_h(state, h - _PIXEL):
                            h = _nudge_left(state, player_index, slot, h, v)
                            return _finish_move(state, player_index, slot, h, v, result)
        elif mobs.hpos[blocker] & 0x0F >= 0x0C:                            # 0x421BC
            v = (v + speed) & 0xFFFF
            if _shove_hero(state, player_index, blocker, _JOY_DOWN, h, v, joystick):
                result &= ~_JOY_DOWN
        elif mob_collision_test(state, blocker, player_index):             # 0x421CA
            result &= ~_JOY_DOWN
        else:
            v = (v + speed) & 0xFFFF

    # --- up (0x422BE) ---------------------------------------------------------------
    if not joystick & _JOY_UP and _on_screen_v(state, v + speed):
        v = (v + speed) & 0xFFFF
        blocker = probe_up(state, slot, h, v)
        if blocker == NO_OVERLAP:
            result &= ~_JOY_UP                                             # 0x424C6
        elif squeeze_through_check(state, blocker, slot, player_index):    # 0x422EC
            thief_track_victim_move(state, blocker, player_index)
            return result
        elif mobs.picture[blocker] in (_MOVABLE_WALL_PICTURE, _WALL_PICTURE):
            v = (v - speed) & 0xFFFF
            wall = blocker
            if mobs.picture[blocker] == _MOVABLE_WALL_PICTURE:             # 0x422F8
                wall = push_wall_up(state, blocker, player_index)
                if wall != NO_OVERLAP:
                    wall = _push_wall_across_h(state, blocker, slot, player_index)
            if wall != NO_OVERLAP:                                         # 0x42346
                v = (v + _PIXEL) & _EVEN_PIXEL
                if state.collision_dist_H > _NUDGE_OVERLAP:
                    column = (wall - slot) & 0x1F
                    if column == 0x1F:
                        if joystick & _JOY_LEFT and _on_screen_h(state, h + _PIXEL):
                            h = _nudge_right(state, player_index, slot, h, v)
                    elif column == 1:
                        if joystick & _JOY_RIGHT and _on_screen_h(state, h - _PIXEL):
                            h = _nudge_left(state, player_index, slot, h, v)
        elif mobs.hpos[blocker] & 0x0F >= 0x0C:                            # 0x423C8
            v = (v - speed) & 0xFFFF
            if _shove_hero(state, player_index, blocker, _JOY_UP, h, v, joystick):
                result &= ~_JOY_UP
        elif mob_collision_test(state, blocker, player_index):             # 0x423D6
            result &= ~_JOY_UP
        else:
            v = (v - speed) & 0xFFFF

    return _finish_move(state, player_index, slot, h, v, result)


# ROM: part game:0x41C30 | The core's tail, 0x424CA-0x42596, which every path but the squeeze reaches: same cell, empty cell, or a cell to interact with first.
def _finish_move(state: GameState, player_index: int, slot: int, h: int, v: int, result: int) -> int:
    """0x424CA -- write the position back, and move the record if it names another cell.

    Identity is location: a hero owns the slot of the cell it stands in, as a creature does.
    An occupied cell goes to ``player_tile_interact`` first, while the record still holds the
    old position (a transporter's sparkle reads it). If that refuses the hero, nothing is
    written and the whole move is off, both axes; so it is when a teleport has started.
    """
    from .player_items import TILE_TELEPORTED, player_tile_interact
    from .shot_damage import dragon_player_proximity
    from .thief import thief_track_victim_move

    mobs = state.mobs
    player = state.players[player_index]
    cell = mob_cell_of(h, v)
    if cell == slot:                                                       # 0x4258C
        mobs.hpos[slot] = h
        mobs.vpos[slot] = v
        return result

    if mobs.picture[cell] != 0:                                            # 0x42542
        handled = player_tile_interact(state, cell, player_index)
        if not handled:
            return _NO_MOVE                                                # 0x4255A
        if handled == TILE_TELEPORTED:                                     # 0x42570
            thief_track_victim_move(state, cell, player_index)
            return result

    mobs.hpos[slot] = h                                                    # 0x424F2
    mobs.vpos[slot] = v
    left = player.mob_slot                                                 # 0x42504
    player.mob_slot = cell
    mobs.move_slot(slot, cell)                                             # 0x42520
    thief_track_victim_move(state, cell, player_index)                     # 0x42526
    dragon_player_proximity(state, cell, left)                             # 0x42536
    return result


# ROM: part game:0x41C30 | The horizontal screen gate, 0x41C52-0x41C6A and its five copies.
def _on_screen_h(state: GameState, h: int) -> bool:
    """Whether an H position is inside the window, or heroes may leave it (level_flags_4 bit 7)."""
    if state.level_flags_4 & _PLAYER_OFFSCREEN:
        return True
    origin = (state.scroll_x - 8) << POS_SHIFT                             # scroll_hpos_origin, 0x904AC2
    return (h - origin) & 0xFFFF < _SCREEN_H_SPAN


# ROM: part game:0x41C30 | The vertical screen gate, 0x42092-0x420AA and its five copies.
def _on_screen_v(state: GameState, v: int) -> bool:
    if state.level_flags_4 & _PLAYER_OFFSCREEN:
        return True
    origin = (0x108 - state.scroll_y) << POS_SHIFT                         # scroll_vpos_origin, 0x904AC4
    return (v - origin) & 0xFFFF < _SCREEN_V_SPAN


# A wall caught by the hero's corner rather than its middle slides it one pixel off that corner.
# The nudge stays if nothing is there, or what is there lets the hero through; the axis still to
# come is skipped either way.

# ROM: part game:0x41C30 | The nudge at 0x41D1A-0x41D32, shared by the right and left arms.
def _nudge_up(state: GameState, player_index: int, slot: int, h: int, v: int) -> int:
    nudged = (v + _PIXEL) & 0xFFFF
    blocker = probe_up(state, slot, h, nudged)
    if blocker == NO_OVERLAP or mob_collision_test(state, blocker, player_index):
        return nudged
    return v


# ROM: part game:0x41C30 | The nudge at 0x41D64-0x41D7C, shared by the right and left arms.
def _nudge_down(state: GameState, player_index: int, slot: int, h: int, v: int) -> int:
    nudged = (v - _PIXEL) & 0xFFFF
    blocker = probe_down(state, slot, h, nudged)
    if blocker == NO_OVERLAP or mob_collision_test(state, blocker, player_index):
        return nudged
    return v


# ROM: part game:0x41C30 | The nudge at 0x42156-0x4216E, shared by the down and up arms.
def _nudge_right(state: GameState, player_index: int, slot: int, h: int, v: int) -> int:
    nudged = (h + _PIXEL) & 0xFFFF
    blocker = probe_right(state, slot, nudged, v)
    if blocker == NO_OVERLAP or mob_collision_test(state, blocker, player_index):
        return nudged
    return h


# ROM: part game:0x41C30 | The nudge at 0x421A0-0x421B8, shared by the down and up arms.
def _nudge_left(state: GameState, player_index: int, slot: int, h: int, v: int) -> int:
    nudged = (h - _PIXEL) & 0xFFFF
    blocker = probe_left(state, slot, nudged, v)
    if blocker == NO_OVERLAP or mob_collision_test(state, blocker, player_index):
        return nudged
    return h


# ROM: part game:0x41C30 | The hero arms at 0x41D9C-0x41E7A, 0x41FA4-0x42082, 0x421D8-0x422B6 and 0x423E4-0x424C2, which differ only in the direction: IT passed on, then the shove.
def _shove_hero(state: GameState, player_index: int, blocker: int, push: int,
                h: int, v: int, joystick: int) -> bool:
    """0x41D9C -- pass IT on, and push the hero in the way one pixel; False when refused.

    The hero is known by the record's palette, not by whose slot it is, and nobody asks whether
    it is the mover: a copy of the mover's own record in the next cell makes it shove itself.
    ``push`` is the direction switch the mover was blocked in.
    """
    from .score import player_it_label_clear, player_it_label_set

    if state.movement_type == 0:                                           # 0x41D9E: already a shoved hero's move
        return False
    target_index = (state.mobs.hpos[blocker] & 0x0F) - 0x0C
    target = state.players[target_index]
    mover = state.players[player_index]

    if state.player_it == player_index:                                    # 0x41DAC
        player_it_label_clear(state, player_index)
        player_it_label_set(state, target_index)
        _sound_play(state, 0x35)
        state.player_it = target_index
        target.stundelay = 0x40

    # A hero pushing back holds its ground, unless it is stunned or the classes say otherwise;
    # then its next move goes without that direction.
    back = {_JOY_RIGHT: _JOY_LEFT, _JOY_LEFT: _JOY_RIGHT, _JOY_DOWN: _JOY_UP, _JOY_UP: _JOY_DOWN}[push]
    if not state.player_input_raw[target_index] & back and not target.stundelay:  # 0x41DFE
        if not _SHOVE_PERMITTED[target.character][mover.character]:        # 0x41E32
            return False
        state.player_deferred_move_flags[target_index] |= back             # 0x41E3C

    # 0x41E46: well off centre, the shove also slides the hero away to its own side, unless
    # the mover is pressing toward that side itself.
    held = push
    if push in (_JOY_RIGHT, _JOY_LEFT):
        if state.collision_dist_V >= _SHOVE_SLIDE_OVERLAP:
            if v < state.mobs.vpos[blocker]:
                if joystick & _JOY_DOWN:
                    held |= _JOY_UP
            elif joystick & _JOY_UP:
                held |= _JOY_DOWN
    elif state.collision_dist_H >= _SHOVE_SLIDE_OVERLAP:
        if h < state.mobs.hpos[blocker]:
            if joystick & _JOY_LEFT:
                held |= _JOY_RIGHT
        elif joystick & _JOY_RIGHT:
            held |= _JOY_LEFT

    state.movement_type = (state.movement_type - 1) & 0xFFFF               # 0x41E70
    player_try_move_core(state, target_index, _PIXEL, 0xF0 & ~held)        # 0x41E76
    return True


# =============================================================================
# The core's own probes (0x425D0-0x42742)
# =============================================================================
# Each looks at the cell straight ahead and the two beside it, and returns the first whose record
# overlaps the hero at the proposed position, whatever it is, or NO_OVERLAP. The ROM returns the
# cell in D1 and the answer in the carry flag.

# ROM: direct game:0x425D0 | The upward probe; the cells after the first are _probe_row's.
def probe_up(state: GameState, slot: int, h: int, v: int) -> int:
    """0x425D0 -- the row above, except from row 1, where only the position is tested.

    Row 0's records are shots and effects during play. At the edge the blocker is cell 0.
    """
    if slot <= 0x3F:
        return 0 if v > _TOP_PLAYER_BOUNDARY_V else NO_OVERLAP
    return _probe_row(state, slot - 0x20, h, v)


# ROM: direct game:0x4260C | The downward probe; the cells after the first are _probe_row's.
def probe_down(state: GameState, slot: int, h: int, v: int) -> int:
    """0x4260C -- the row below. From row 31 the V word going negative is the edge, cell 0 again."""
    if slot >= 0x3E0:
        return 0 if v & 0x8000 else NO_OVERLAP
    return _probe_row(state, slot + 0x20, h, v)


# ROM: part game:0x425D0,game:0x4260C | The three lookups both make: the cell, then left and right of it, wrapped in the row.
def _probe_row(state: GameState, cell: int, h: int, v: int) -> int:
    row, column = cell & 0x3E0, cell & 0x1F
    for candidate in (cell, row | ((column - 1) & 0x1F), row | ((column + 1) & 0x1F)):
        if tile_lookup_core(state, candidate, h, v):
            return candidate
    return NO_OVERLAP


# ROM: direct game:0x426D4 | The leftward probe; the lookups are _probe_column's.
def probe_left(state: GameState, slot: int, h: int, v: int) -> int:
    """0x426D4 -- the column to the left, wrapped in the row."""
    return _probe_column(state, slot, (slot & 0x3E0) | ((slot - 1) & 0x1F), h, v)


# ROM: direct game:0x4270C | The rightward probe; the lookups are _probe_column's.
def probe_right(state: GameState, slot: int, h: int, v: int) -> int:
    """0x4270C -- the column to the right, wrapped in the row."""
    return _probe_column(state, slot, (slot & 0x3E0) | ((slot + 1) & 0x1F), h, v)


# ROM: part game:0x426D4,game:0x4270C | The three lookups both make: the cell, the one above unless the hero is in row 1, the one below unless in row 31.
def _probe_column(state: GameState, slot: int, cell: int, h: int, v: int) -> int:
    if tile_lookup_core(state, cell, h, v):
        return cell
    if slot >= 0x40 and tile_lookup_core(state, cell - 0x20, h, v):        # 0x426EC
        return cell - 0x20
    if slot < 0x3E0 and tile_lookup_core(state, cell + 0x20, h, v):        # 0x426FE
        return cell + 0x20
    return NO_OVERLAP


# =============================================================================
# Movable walls (0x427B4-0x42A64; "door_traverse" in doc/07)
# =============================================================================
# One pixel per call. NO_OVERLAP says the push worked, the wall moved or dissolved; anything else
# is the cell that stopped it, 0 at the maze's top and bottom edges. They measure with the
# monsters' ray marches, not the hero's probes.

# ROM: direct game:0x4280E | Rightward push; the dissolving arm is _end_push's.
def push_wall_right(state: GameState, wall: int, player_index: int) -> int:
    """0x4280E."""
    from .monster_movement import _ray_march

    h = (state.mobs.hpos[wall] + _PIXEL) & 0xFFFF
    v = state.mobs.vpos[wall]
    return _end_push(state, wall, _ray_march(state, wall, (0, 1), h, v), h, v, player_index)


# ROM: direct game:0x428A4 | Leftward push; the dissolving arm is _end_push's.
def push_wall_left(state: GameState, wall: int, player_index: int) -> int:
    """0x428A4."""
    from .monster_movement import _ray_march

    h = (state.mobs.hpos[wall] - _PIXEL) & 0xFFFF
    v = state.mobs.vpos[wall]
    return _end_push(state, wall, _ray_march(state, wall, (0, -1), h, v), h, v, player_index)


# ROM: direct game:0x4293A | Downward push; the dissolving arm is _end_push's.
def push_wall_down(state: GameState, wall: int, player_index: int) -> int:
    """0x4293A."""
    from .monster_movement import _ray_march

    h = state.mobs.hpos[wall]
    v = (state.mobs.vpos[wall] - _PIXEL) & 0xFFFF
    return _end_push(state, wall, _ray_march(state, wall, (1, 0), h, v), h, v, player_index)


# ROM: direct game:0x429D0 | Upward push; the dissolving arm is _end_push's.
def push_wall_up(state: GameState, wall: int, player_index: int) -> int:
    """0x429D0."""
    from .monster_movement import _ray_march

    h = state.mobs.hpos[wall]
    v = (state.mobs.vpos[wall] + _PIXEL) & 0xFFFF
    return _end_push(state, wall, _ray_march(state, wall, (-1, 0), h, v), h, v, player_index)


# ROM: part game:0x4280E,game:0x428A4,game:0x4293A,game:0x429D0 | What all four do with the ray march's answer, 0x42824-0x428A2 and its three copies.
def _end_push(state: GameState, wall: int, blocker: int | None, h: int, v: int, player_index: int) -> int:
    from .shot_effects import tport_cycle_start

    if blocker is None:                                                    # 0x42898, 0x429C4: the axis pushed along
        state.mobs.hpos[wall] = h
        state.mobs.vpos[wall] = v
        settle_pushed_wall(state, wall, h, v)
        return NO_OVERLAP
    blocker_type = state.mobs.obj_type(blocker)
    if blocker_type not in (int(MazeObjIds.TRANSPORTER), int(MazeObjIds.EXIT)):
        return blocker
    if blocker_type == int(MazeObjIds.EXIT) and state.secret_trick_id == 10:
        state.secret_player = player_index                                 # 0x42858
    tport_cycle_start(state, wall, player_index)                           # 0x4286E
    state.mobs.unlink_and_clear(wall)
    return NO_OVERLAP


# ROM: direct game:0x427B4 | The pushed wall's cell handoff; its callers have stored the axis that moved.
def settle_pushed_wall(state: GameState, wall: int, h: int, v: int) -> None:
    """0x427B4 -- move the wall's record to the cell its new position names, if that is empty."""
    cell = mob_cell_of(h, v)
    if cell == wall or state.mobs.picture[cell] != 0:
        return
    if state.monster_iter_ptr == wall:                                     # 0x427DC: the monster walk stops here
        state.monster_iter_ptr = cell
    state.mobs.hpos[wall] = h                                              # 0x427EA
    state.mobs.vpos[wall] = v
    state.mobs.move_slot(wall, cell)                                       # 0x42802


# ROM: part game:0x41C30 | The second push of the right and left arms, 0x41C98-0x41CBC and 0x41ED0-0x41EF4: up or down, away from the hero.
def _push_wall_across_v(state: GameState, wall: int, slot: int, player_index: int) -> int:
    if (state.mobs.vpos[wall] - state.mobs.vpos[slot]) & 0x8000:
        return push_wall_down(state, wall, player_index)
    return push_wall_up(state, wall, player_index)


# ROM: part game:0x41C30 | The second push of the down and up arms, 0x420D8-0x420FC and 0x4230C-0x42330: right or left, away from the hero.
def _push_wall_across_h(state: GameState, wall: int, slot: int, player_index: int) -> int:
    if (state.mobs.hpos[wall] - state.mobs.hpos[slot]) & 0x8000:
        return push_wall_left(state, wall, player_index)
    return push_wall_right(state, wall, player_index)


# =============================================================================
# Contact (0x52192)
# =============================================================================

# ROM: adapter game:0x47DAE | Delegated contact-burst boundary to shot_effects.shot_impact_spawn.
def _fight_effect(state: GameState, slot: int, player_index: int) -> None:
    """The contact burst shared by hand-to-hand monster/generator hits."""
    from .shot_effects import shot_impact_spawn

    shot_impact_spawn(state, slot, player_index)


# ROM: part game:0x52192 | The tail shared by every fight outcome, at 0x52360 and 0x5249A.
def _fight_counts_as_activity(state: GameState) -> None:
    """0x52360/0x5249A -- hand contact holds off the idle doors and escape exits."""
    if state.idle_timer > 0:
        state.idle_timer = 0
    state.escape_timer = 0


# ROM: part game:0x52192 | The tail of a fight still going on, 0x52492-0x524AE (0x5257E joins it).
def _fight_blocks(state: GameState) -> int:
    """0x52492 -- the hero is fighting and stays put; main_move_players keeps the fight up."""
    state.player_fight_contact = True
    _fight_counts_as_activity(state)
    return 0


# ROM: direct game:0x52192 | Contact with whatever stopped a probe, by object type. The register wrappers 0x42598 and 0x425B4 only save D1 around it.
def mob_collision_test(state: GameState, slot: int, player_index: int) -> int:
    """0x52192 -- the hero has run into ``slot``: nonzero lets it through, 0 blocks it.

    Tiles, exits and pickups let it through, to be met when it enters their cell. Creatures and
    generators are fought. A record of a type outside the table blocks, a hero's type 0 included.
    """
    from .player_items import (
        _dialog as _dialog,
        player_tile_interact as player_tile_interact,
    )
    from .player_lifecycle import (
        player_inv_update as player_inv_update,
    )
    from .score import player_add_score_with_mult
    from .shot_damage import dragon_player_proximity

    player = state.players[player_index]
    obj_type = state.mobs.obj_type(slot)
    powered = 4 if player.powers & int(PlayerPower.FIGHT) else 0
    power_index = (player.character & 3) + powered

    # The arms follow the ROM's layout of mob_collision_test's cases (0x5227A-0x52864).

    # 0x5227A dispatches on the type alone, and only the thief's records carry 0x0F: its own,
    # and the transport placeholder it leaves, even over a hero's cell.
    if obj_type == int(MazeObjIds.PLAYERSTART):
        if state.player_fighting_dir[player_index]:
            from .thief import thief_remove_and_drop_loot

            thief_remove_and_drop_loot(state, player_index, slot)
            dragon_player_proximity(state, slot)               # 0x5229E
            _fight_counts_as_activity(state)
            return -1
        if state.movement_type == 1:
            state.player_fighting_dir[player_index] = player.direction + 1
            player.anim_counter = 0
        return _fight_blocks(state)

    if obj_type in (int(MazeObjIds.DOOR_HORIZ), int(MazeObjIds.DOOR_VERT)):
        # 0x522D8: a door reacts only inside the 0x5C0 x 0x4C0 box on its open
        # sides, using the separations the probe just recorded; elsewhere the
        # hero passes (0x52308 -> 0x52600) and keeps closing on it.
        from .shot_collision import shot_onscreen_check

        if not shot_onscreen_check(
            state, slot, _DOOR_REACT_H_LIMIT, _DOOR_REACT_V_LIMIT,
        ):
            return -1
        return -1 if player_tile_interact(state, slot, player_index) else 0

    if obj_type in (
        int(MazeObjIds.MONST_GHOST),
        int(MazeObjIds.MONST_ACID),
        int(MazeObjIds.MONST_IT),
    ):
        from .monster_contact import monster_playerhit

        # 0x52314 passes the mover's record, not its index, and 0x495CA charges the hero that
        # record's state word names: after two heroes have shared a lost hero's record, the
        # other hero takes the blow and the points (as in _march_hit_player).
        victim = state.mobs.state(player.mob_slot)
        if victim >= len(state.players):
            raise RuntimeError(f"hero {player_index}'s record names player {victim}")
        monster_playerhit(state, victim, slot)
        return -1

    if (obj_type == int(MazeObjIds.MONST_SORC)
            and state.mobs.hpos[slot] & 0x10):
        from .monster_state import monster_update_anim_tile

        state.mobs.hpos[slot] &= ~0x10
        monster_update_anim_tile(state, slot, obj_type)
        return _fight_blocks(state)

    # 0x523CE: grunt, demon, lobber and auxiliary grunt fight here, and so does a sorcerer
    # that is not in its attack state (0x52378 falls in).
    if obj_type in (int(MazeObjIds.MONST_GRUNT), int(MazeObjIds.MONST_DEMON), int(MazeObjIds.MONST_LOBBER),
                    int(MazeObjIds.MONST_SORC), int(MazeObjIds.MONST_AUX_GRUNT)):
        if not state.player_fighting_dir[player_index]:
            if state.movement_type == 1:
                state.player_fighting_dir[player_index] = player.direction + 1
                player.anim_counter = 0
            return _fight_blocks(state)

        dragon_player_proximity(state, slot)                       # 0x523E2

        # fight.c indexes rhandpower by cabinet player slot, not character.
        random_bound = _HAND_RANDOM[player_index & 3]
        damage = _HAND_POWER[power_index] + state.getrandom(random_bound)
        # The whole word takes the hit, so a killing blow borrows from the position, and
        # the effect placed below reads what is left.
        state.mobs.hpos[slot] = (state.mobs.hpos[slot] - damage) & 0xFFFF
        low = state.mobs.hpos[slot] & 0x0F
        base = {
            int(MazeObjIds.MONST_GRUNT): 4,
            int(MazeObjIds.MONST_AUX_GRUNT): 4,
            int(MazeObjIds.MONST_DEMON): 8,
            int(MazeObjIds.MONST_LOBBER): 11,
            int(MazeObjIds.MONST_SORC): 11,
        }.get(obj_type, 0)
        if not 0 <= low - base + 2 < 3:
            # 0x5243A joins the ghost arm's tail: a killing blow scores, then draws.
            player_add_score_with_mult(state, player_index, 25)    # 0x52336
            _fight_effect(state, slot, player_index)               # 0x52348
            state.mobs.unlink_and_clear(slot)                      # 0x52354
            state.player_fighting_dir[player_index] = 0            # 0x5235C
            _fight_counts_as_activity(state)
            return -1
        _fight_effect(state, slot, player_index)                   # 0x5244A
        player_add_score_with_mult(state, player_index, 25)        # 0x5245A
        return _fight_blocks(state)

    if obj_type in GENERATOR_TYPES:
        fight_power = _GENERATOR_FIGHT_POWER[power_index]
        if not state.player_fighting_dir[player_index]:
            if fight_power > 0 and state.movement_type == 1:
                state.player_fighting_dir[player_index] = (
                    player.direction + 1
                )
                player.anim_counter = 0
                return _fight_blocks(state)                    # 0x5257E
            return 0

        if fight_power > state.getrandom(4):
            from ..maze import placement_picture

            # The floor under a generator is already drawn, so neither outcome
            # restamps the playfield or draws a floor variant.
            tier = ((obj_type - int(MazeObjIds.GEN_GHOST1)) % 3) + 1
            if tier == 1:
                player_add_score_with_mult(state, player_index, 10)  # 0x524E4
                dragon_player_proximity(state, slot)           # 0x524F2
                _fight_effect(state, slot, player_index)       # 0x52348
                state.mobs.unlink_and_clear(slot)              # 0x52354
                state.player_fighting_dir[player_index] = 0
                _fight_counts_as_activity(state)
                return -1
            dragon_player_proximity(state, slot)               # 0x5252E
            _fight_effect(state, slot, player_index)           # 0x5253C
            new_type = obj_type - 1
            state.mobs.set_obj_type(slot, new_type)
            state.mobs.picture[slot] = placement_picture(state, new_type)
            player_add_score_with_mult(state, player_index, 10)  # 0x52578
            return _fight_blocks(state)
        return 0

    if obj_type == int(MazeObjIds.TREASURE_BAG):
        return -1 if player_tile_interact(state, slot, player_index) else 0

    if obj_type in _FIGHT_PASS_TYPES:
        return -1

    if obj_type == int(MazeObjIds.TREASURE_LOCKED):
        if player.keysnum == 0:
            _dialog(state, player_index, _DIALOG_LOCKED_TREASURE)
            return 0

        player.keysnum = (player.keysnum - 1) & 0xFF
        player_inv_update(state, player_index)
        _sound_play(state, 0x2A)                         # 0x52644
        player.stundelay = 30                            # 0x52654

        from .shot_damage import _MAZEOBJ_BASE_PICTURE_TBL
        from .shot_effects import tport_cycle_start

        tport_cycle_start(state, slot, player_index)     # start_poof
        roll = state.getrandom(8 + 2 * state.level_players_active)
        if state.game_mode == int(GameMode.DEMO):          # 0x52688
            reward = int(MazeObjIds.TREASURE_BAG)
        elif roll == 1:
            reward = int(MazeObjIds.MONST_DEATH)
        elif roll < 3:
            reward = int(MazeObjIds.KEY)
        elif roll < 7:
            reward = int(MazeObjIds.TREASURE_BAG)
        elif roll in (7, 9):
            reward = int(MazeObjIds.POT_DESTRUCTABLE)
        else:
            reward = int(MazeObjIds.FOOD_DESTRUCTABLE)

        from ..maze import placement_geometry

        hpos, vpos = placement_geometry(reward, slot)
        state.mobs.create(
            slot, _MAZEOBJ_BASE_PICTURE_TBL[reward],
            # State 0: the Death prize faces up, direction 0.
            hpos, vpos, reward, 0,
        )
        dragon_player_proximity(state, slot)
        _fight_counts_as_activity(state)
        return 0

    if obj_type == int(MazeObjIds.MONST_SUPERSORC):
        dragon_player_proximity(state, slot)                   # 0x5275A
        if state.mobs.hpos[slot] & 0x30 == 0x20:
            dragon_player_proximity(state, slot)               # 0x5286C
            return 0
        from .monster_state import monster_update_anim_tile
        from .monster_spawning import supersorc_place
        from .thief import calc_direction

        # 0x52782-0x52792 sets frame 7 outright, on the ROM's direction 0.
        state.mobs.set_state(slot, 7 << 3)
        state.mobs.hpos[slot] &= ~0x30
        destination = supersorc_place(state, slot, player_index)  # 0x527B4
        _fight_counts_as_activity(state)
        if destination and destination != slot:
            state.mobs.move_slot(slot, destination)            # 0x527CE; the walk marker stays behind
            monster_update_anim_tile(
                state, destination, int(MazeObjIds.MONST_SUPERSORC),
            )
            return -1
        # 0x52806: no new cell, so it faces the hero who touched it, by ORing the
        # direction in (0x52830) over whatever the search left in the field.
        direction = calc_direction(state, slot, player.mob_slot)  # 0x52826
        placed = state.mobs.state(slot) & 0x07
        state.mobs.set_state(slot, (7 << 3) | ((placed | direction) & 0x07))
        monster_update_anim_tile(
            state, slot, int(MazeObjIds.MONST_SUPERSORC),
        )
        return 0

    if obj_type == int(MazeObjIds.MONST_DRAGON):               # 0x52864
        dragon_player_proximity(state, slot)
        return 0

    # 0x5286E: Death, and every type outside the table, blocks.
    return 0


# =============================================================================
# The transporter's landing (0x508BA-0x509C8)
# =============================================================================

# ROM: part game:0x50662 | Extracted transporter relocation at 0x508BA-0x509C8: old-record removal, landing-occupant tricks and resolution, the exit early return, and hero creation.
def _move_player_to_slot(state: GameState, player_index: int, slot: int) -> int:
    """Commit the transporter move milestone, including landing replacement.

    Returns 0 when the destination is refused, 2 when resolving the landing
    occupant started an exit (0x50940-0x50968: the saved picture goes back on
    the slot and the milestone ends), and 1 when the hero has landed.
    """
    from .player_transport import (
        resolve_move_tile_interaction as resolve_move_tile_interaction,
        tport_check_dest as tport_check_dest,
    )

    player = state.players[player_index]
    source = player.mob_slot
    if slot < FIRST_PLAYABLE_SLOT:
        state.player_tile_or_tport_dest[player_index] = source
        return 0

    if slot != source and tport_check_dest(state, slot, player_index):
        state.player_tile_or_tport_dest[player_index] = source
        return 0

    old_h = state.mobs.hpos[source]
    old_v = state.mobs.vpos[source]
    x = ((slot & 0x1F) << 4) - 4
    y = (slot >> 5) << 4

    if slot != source:
        # 0x508BA-0x508D0 removes the old hero record and names the landing
        # cell before resolving whatever occupies it.
        state.mobs.unlink_and_clear(source)
        player.mob_slot = slot
        if state.mobs.picture[slot] != 0:                         # 0x508DE
            occupant = state.mobs.obj_type(slot)
            trick = state.secret_trick_id
            if (
                (trick == 1 and occupant == int(MazeObjIds.MONST_ACID))
                or (trick == 2 and occupant == int(MazeObjIds.MONST_DEATH))
                or (trick == 3 and occupant == int(MazeObjIds.EXIT))
            ):
                state.secret_player = player_index               # 0x508FA-0x50922
            if (
                resolve_move_tile_interaction(state, slot, player_index)
                and player.status == int(PlayerStatus.EXITING)
            ):                                                    # 0x50934-0x5094E
                state.mobs.picture[slot] = state.player_tport_saved_picture[
                    player_index
                ]                                                 # 0x50950-0x50962
                return 2
        if state.mobs.obj_type(slot) != int(MazeObjIds.EXIT):    # 0x5097E
            # 0x50984-0x509C8 write the picture and position words afresh rather than
            # copy the old ones: this hero's palette, and the sprite size bits 0x12.
            # The old record is not always the hero's own: a thief arriving on the
            # hero's cell overwrites it with its placeholder, palette 0, and two heroes
            # can share one record after a lost hero's is taken over. So the type is
            # 0 and the state the arriving player's index (0x5098A, 0x50984), whatever
            # the old record held.
            state.mobs.create(
                slot,
                tile=_TPORT_PLACEHOLDER_PICTURE,                  # 0x509BE
                hpos=(((slot << 11) - 0x200 + 0x0C + player_index) & 0xFFFF),
                vpos=((((slot & 0x3E0) ^ 0x3E0) << 6) + 0x12) & 0xFFFF,
                obj_type=0,
                state=player_index,
            )                                                     # 0x509C8
    else:
        state.mobs.hpos[source] = replace_position(old_h, encode_hpos(x))
        state.mobs.vpos[source] = replace_position(
            old_v, encode_vpos_at_y(y),
        )

    state.player_tile_or_tport_dest[player_index] = slot
    return 1
