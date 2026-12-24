"""Projectile collision candidates, viewport gates, and reflection routines."""

from __future__ import annotations

import struct

from ..constants import MazeObjIds
from ..coords import POS_FIELD_MASK, position_field
from ..low_ram import link_word
from ..state import GameState
from ..words import signed_word
from .shot_data import CONSUMED
from .shot_state import _is_maxtier, _shot_slot, _u16
from .sound import sound_play

# shot_collision_width (0x40B98) and its companion span table (0x40BB0),
# twelve words each, in native position units.  Player shots index by
# character, other channels by channel.
_SHOT_COLLISION_WIDTH = [
    0x0580, 0x0400, 0x0480, 0x0400, 0x0480, 0x0480,
    0x0480, 0x0480, 0x0480, 0x0480, 0x0480, 0x0480,
]
_SHOT_COLLISION_HEIGHT = [
    0x0800, 0x0600, 0x0700, 0x0600, 0x0600, 0x0600,
    0x0600, 0x0600, 0x0600, 0x0600, 0x0600, 0x0600,
]
_DRAGON_SHOT_COLLISION_WIDTH_ADDR = 0x40BC8     # a width for each character; the spans follow at 0x40BD0
# A max-tier monster shot swaps in a fixed, much larger box (0x4094C).
_MAXTIER_HITBOX_WIDTH = 0x0880
_MAXTIER_HITBOX_HEIGHT = 0x0E80
_MAXTIER_H_BIAS = 0x0200          # 0x40990: nudge before masking

# shot_collision_probe_offsets -- ROM 0x40BD8, eight direction records of five
# (horizontal, vertical) signed word pairs.  The values are *word* indices
# into the MOB arrays: 2 per cell horizontally, 0x40 per maze row.  Each probe
# takes the previous probe's index, adds the horizontal delta, keeps only the
# column (``& 0x3E``), adds the vertical delta and re-adds the shot's own row.
_SHOT_COLLISION_PROBE_OFFSETS = [
    [(-64, -64), (62, 0), (4, 0), (-68, -64), (4, -64)],
    [(-62, -64), (-2, -64), (66, 0), (62, 64), (-66, 0)],
    [(2, 0), (-66, -64), (128, 64), (-126, -64), (128, 64)],
    [(66, 64), (-64, 0), (62, 64), (-66, 0), (-62, -64)],
    [(64, 64), (-66, 0), (4, 0), (64, 64), (-4, 64)],
    [(62, 64), (-64, 0), (66, 64), (-128, -64), (66, 0)],
    [(-2, 0), (-62, -64), (128, 64), (-2, 64), (-128, -64)],
    [(-66, -64), (64, 0), (-62, -64), (66, 0), (62, 64)],
]

# 0x40B58, 64 bytes: 0 = a max-tier shot collides with this object type,
# 0xFF = it passes straight through.
_MOB_COLLISION_TYPE_FILTER = [
    0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0xFF, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00,
    0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0xFF, 0xFF, 0x00, 0xFF, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xFF, 0xFF,
    0xFF, 0x00, 0xFF, 0x00, 0xFF, 0xFF, 0xFF, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0xFF, 0xFF,
]
_SOUND_REFLECT = 0x2C


# ROM: direct game:0x4AEA0 | Door-direction and recorded-separation predicate, despite its name.
def shot_onscreen_check(state: GameState, target: int,
                        h_limit: int, v_limit: int) -> int:
    """0x4AEA0 -- is the shot or hero near enough to the door at ``target``?

    Reads the separations ``shot_collision_candidate_core`` recorded for the
    accepted candidate and compares them, on the sides where the door runs on
    into another door cell (its bits in ``mob_state_link``), with the limits.  -1 = react, 0 = ignore.
    """
    door = state.mobs.state_link[target]

    if v_limit > state.collision_dist_V:
        if (door & 0x2000) and signed_word(state.shothit_dist_H) > -h_limit:
            return CONSUMED
        if (door & 0x0800) and h_limit > signed_word(state.shothit_dist_H):
            return CONSUMED
    if h_limit > state.collision_dist_H:
        if (door & 0x1000) and signed_word(state.shothit_dist_V) > -v_limit:
            return CONSUMED
        if (door & 0x0400) and v_limit > signed_word(state.shothit_dist_V):
            return CONSUMED
    return 0


# =============================================================================
# shot_mob_collision (0x40906) and its candidate core (0x40A78)
# =============================================================================

# ROM: direct game:0x40A78 | Represents the BSR candidate evaluator including wrapped/tagged cells and collision-distance outputs.
def shot_collision_candidate_core(state: GameState, index: int, shooter_id: int,
                    width: int, span: int, shot_h: int, shot_v: int,
                    self_index: int, maxtier: bool) -> int | None:
    """0x40A78 -- accept or reject one probed cell.

    ``index`` is the ROM's word index (``slot * 2``).  Returns the accepted
    MOB slot, or ``None``.  Also publishes the signed and folded separations
    the door check reads back.
    """
    mobs = state.mobs

    if index >= 0x800:
        # 0x40A84: the probe left the maze.  As a u16 this covers both a probe
        # that ran off the top (the index went negative) and one that ran off
        # the bottom.  The ROM wraps by a whole 0x800-word maze and returns the
        # cell as an immediate hit, without any separation test.  It only does
        # so for a non-max-tier shot (0x40A90 tests the sign bit set on the
        # biased hpos) whose own V word is negative and no greater than
        # 0xF3FF -- see ``_wrap_allowed``.
        if maxtier or not _wrap_allowed(state, shooter_id):
            return None
        return _u16(index + 0x800) >> 1

    if index < 0x40:
        # 0x40A9A-0x40AA0: row 0 shares the reserved MOB band, so an upward
        # shot in the top half of that row returns a 0x400-tagged playfield
        # target instead of reading a MOB record. resolve_shot_hit routes that
        # tag through the ordinary wall/reflect path.
        shot_v = state.mobs.vpos[_shot_slot(shooter_id)] & 0xFFFF
        if maxtier or shot_v <= 0xF3FF:
            return None
        return (index + 0x800) >> 1

    slot = index >> 1
    if mobs.picture[slot] == 0 or index == self_index:
        # 0x40AA6/0x40AAE: an empty cell, or the shooter's own record, is not a
        # candidate. A live hero *is* one -- its record migrates into the cell
        # it stands in, so the probe finds it here like any other occupant.
        return None

    picture = mobs.picture[slot]
    if picture & 0x8000:
        # 0x40B02: a static playfield tile is snapped to its cell first.
        sep_h = _u16(((mobs.hpos[slot] + 0x280) & 0xF800) - shot_h)
        sep_v = _u16(((mobs.vpos[slot] + 0x100) & 0xF800) - shot_v)
    else:
        sep_h = _u16(
            position_field(mobs.hpos[slot]) - shot_h + 0x200
        )
        sep_v = _u16(
            position_field(mobs.vpos[slot]) - shot_v
        )

    state.shothit_dist_H = sep_h
    folded_h = sep_h ^ POS_FIELD_MASK if sep_h & 0x8000 else sep_h
    if folded_h >= width:
        return None
    state.collision_dist_H = folded_h

    state.shothit_dist_V = sep_v
    folded_v = sep_v ^ POS_FIELD_MASK if sep_v & 0x8000 else sep_v
    if folded_v >= width:
        return None
    state.collision_dist_V = folded_v

    if span < _u16(folded_v + folded_h):
        return None

    if maxtier and _MOB_COLLISION_TYPE_FILTER[mobs.obj_type(slot)] != 0:
        return None      # 0x40B3A: this type ignores a max-tier shot
    return slot


# ROM: part game:0x40A78 | Extracts the vertical probe-wrap gate at 0x40A88-0x40A8A.
def _wrap_allowed(state: GameState, shooter_id: int) -> bool:
    """The vertical window at 0x40A88/0x40A8A gates the probe's maze wrap.

    Straight off the ROM now that the V word is the hardware's own: "negative
    and no greater than 0xF3FF", i.e. the shot has to be level with the bottom
    half of row 0 (9 <= screen y <= 240) before a probe may wrap to row 31.

    The companion window at 0x40A9A, ``V > 0xF3FF``, guards the row-0 case
    ``shot_collision_candidate_core`` refuses outright.
    """
    vpos = state.mobs.vpos[_shot_slot(shooter_id)] & 0xFFFF
    return 0x8000 <= vpos <= 0xF3FF


# ROM: direct game:0x40906 | Projectile collision-probe entry; candidate evaluation and dragon adjustment are delegated.
def shot_mob_collision(state: GameState, cell: int, shooter_id: int) -> int:
    """0x40906 -- the first MOB this shot overlaps, or -1.

    ``cell`` is the shot's own packed maze cell (the ROM passes
    ``mob_depth_key[shot]``).  The shot's own cell is probed first, then the
    five direction-dependent offsets from ``shot_collision_probe_offsets``.
    """
    mobs = state.mobs
    slot = _shot_slot(shooter_id)
    maxtier = _is_maxtier(state, shooter_id)

    if shooter_id >= 4:
        if maxtier:
            width, span = _MAXTIER_HITBOX_WIDTH, _MAXTIER_HITBOX_HEIGHT
        else:
            width = _SHOT_COLLISION_WIDTH[shooter_id]
            span = _SHOT_COLLISION_HEIGHT[shooter_id]
    else:
        character = state.players[shooter_id].character & 0x03
        width = _SHOT_COLLISION_WIDTH[character]
        span = _SHOT_COLLISION_HEIGHT[character]

    shot_h = mobs.hpos[slot]
    shot_v = mobs.vpos[slot]
    if maxtier:
        shot_h = _u16(shot_h + _MAXTIER_H_BIAS)
    shot_h = position_field(shot_h)
    shot_v = position_field(shot_v)

    self_index = _u16(_shot_owner(state, shooter_id) * 2)
    if shooter_id < 4 and state.reflect_count[shooter_id] != 4:
        self_index |= 0x8000    # 0x409BA: a reflected shot may hit its owner

    index = _u16(cell * 2)
    hit = shot_collision_candidate_core(
        state, index, shooter_id, width, span, shot_h, shot_v,
        self_index, maxtier,
    )
    if hit is not None:
        return dragon_shot_hitbox_adjust(state, hit, shooter_id, shot_h, shot_v,
                                    self_index, maxtier)

    row_base = index & 0x7C0
    for h_delta, v_delta in _SHOT_COLLISION_PROBE_OFFSETS[state.shot_direction[shooter_id] & 7]:
        index = _u16(_u16(index + h_delta) & 0x3E)
        index = _u16(index + v_delta + row_base)
        hit = shot_collision_candidate_core(
            state, index, shooter_id, width, span, shot_h, shot_v,
            self_index, maxtier,
        )
        if hit is not None:
            return dragon_shot_hitbox_adjust(state, hit, shooter_id, shot_h,
                                        shot_v, self_index, maxtier)
    return -1


# ROM: part game:0x40906 | The dragon's tighter box, 0x40A50-0x40A66, with its read past the four heroes.
def _dragon_hitbox(state: GameState, shooter_id: int) -> tuple[int, int]:
    """The width and span a shot has against the dragon's head, by its hero's character.

    The ROM looks up ``player_character[shooter]`` for a monster's shot too, and so reads past the
    four heroes: channels 4-7 find the joystick words (0x9048F0), and 8-11 the H speeds of the
    lobbers' shots (0x9048F8). Whatever they hold picks two words of the ROM around the table.
    """
    from ...maze_rom import coderom_get_bytes

    if shooter_id < 4:
        character = int(state.players[shooter_id].character)
    elif shooter_id < 8:
        character = state.player_joystick[shooter_id - 4]
    else:
        character = state.lobber_shot_vec_h[shooter_id - 8]
    at = _DRAGON_SHOT_COLLISION_WIDTH_ADDR + signed_word(character * 2)
    return struct.unpack(">h", coderom_get_bytes(at, 2))[0], struct.unpack(">h", coderom_get_bytes(at + 8, 2))[0]


# ROM: direct game:0x54B68 | Tests the moving head's overlap and tags the candidate; ROM timer resets are not certified here.
# ROM: part game:0x40906 | Also contains the caller's dragon-type and tighter-hitbox setup at 0x40A3E; that address is not the leaf entry.
def dragon_shot_hitbox_adjust(state: GameState, slot: int, shooter_id: int,
                         shot_h: int, shot_v: int, self_index: int,
                         maxtier: bool) -> int:
    """0x40A3E -- the dragon gets a second, tighter pass over the same cell."""
    if slot >= 0x400:
        # A tagged top-row hit (above) has no record, but 0x40A44 reads its type
        # all the same, from the RAM past the table: 0x903800 + 0x800 is 0x904000.
        obj_type = link_word(state, slot) >> 10
    else:
        obj_type = state.mobs.obj_type(slot)
    if obj_type != int(MazeObjIds.MONST_DRAGON):
        return slot
    # 0x54B6A: whoever shot it, the escape clock and the first hero's idle timer
    # start over.
    state.escape_timer = 0
    state.idle_timer = min(state.idle_timer, 0)
    facing = state.dragon_facing & 0x06
    # dragon_head_hitbox_offsets, ROM 0x54BD6. Facing indexes these as byte
    # offsets: V reads table[facing/2], H reads the following word.
    offsets = (0x0400, 0, 0x0400, 0, 0x0400)
    hsep = _u16(state.dragon_head_hpos - shot_h)
    if hsep & 0x8000:
        hsep ^= POS_FIELD_MASK
    hsep = signed_word(hsep - offsets[(facing >> 1) + 1])
    state.collision_dist_H = hsep & 0xFFFF                # 0x54BA0
    width, span = _dragon_hitbox(state, shooter_id)
    if hsep >= width:
        return slot

    vsep = _u16(state.dragon_head_vpos - shot_v)
    if vsep & 0x8000:
        vsep ^= POS_FIELD_MASK
    vsep = signed_word(vsep - offsets[facing >> 1])
    state.collision_dist_V = vsep & 0xFFFF                # 0x54BBC
    if vsep >= width or signed_word(hsep + vsep) >= span:
        return slot

    # The ROM adds 0x1000 to the doubled MOB index and then shifts right once,
    # so the public packed-cell result carries 0x0800 on a moving-head hit.
    return slot | 0x0800


# ROM: helper | Reads shot ownership through the Python player and monster-owner representations.
def _shot_owner(state: GameState, shooter_id: int) -> int:
    """``active_mob_ids[shooter]`` (0x9048C8) -- the MOB that fired."""
    if shooter_id < 4:
        return state.players[shooter_id].mob_slot
    return state.shot_owner_mob[shooter_id]


# =============================================================================
# shot_reflect_calc (0x53818)
# =============================================================================

_REFLECT_NONE = 0        # 0x53CAE: unchanged, and no counter/cell update
_REFLECT_KEEP = 1        # 0x53CB4: finish with the direction as computed
_REFLECT_XOR2 = 2        # 0x53CB6
_REFLECT_XOR6 = 3        # 0x53CB0

# 0x538FE / 0x53924 / 0x53948 / 0x5396A / 0x53992: the five signed-delta
# bands, each five entries wide, that pick the corner handler.
_REFLECT_BANDS = {
    -2: "A_", -1: "A_", 0: None, 1: "B_", 2: "B_",
    -66: "UL", -65: "UL", -64: None, -63: "UR", -62: "UR",
    -34: "UL", -33: "UL", -32: "U_", -31: "UR", -30: "UR",
    30: "DL", 31: "DL", 32: "D_", 33: "DR", 34: "DR",
    62: "DL", 63: "DL", 64: None, 65: "DR", 66: "DR",
}


# ROM: direct game:0x53818 | Represents the reflection callable; computed corner cases and common finish are extracted.
def shot_reflect_calc(state: GameState, target: int, shooter_id: int) -> int:
    """0x53818 -- the direction a reflected shot leaves the wall with.

    Cardinal shots simply reverse.  A diagonal picks its bounce from the
    signed cell delta between this wall and the last one, then confirms it
    against the two neighbouring wall pictures, exactly as 0x5399C-0x53C98 do.
    """
    mobs = state.mobs
    direction = state.shot_direction[shooter_id] & 0xFFFF
    if not direction & 1:                                     # 0x53842: btst #0
        return _reflect_finish(state, target, shooter_id, direction ^ 4,
                               _REFLECT_KEEP)                 # 0x53848: eori #4

    if target >= 0x400:
        # 0x53850: with no MOB to inspect, the shot's own vertical position
        # decides.  The ROM's ``vpos > 0xF7FF`` is "within 8 pixels of the top
        # of the maze" in the hardware's upward V word.
        near_top = (mobs.vpos[_shot_slot(shooter_id)] & 0xFFFF) > 0xF7FF
        if direction in (1, 7):
            outcome = _REFLECT_NONE if near_top else _REFLECT_XOR2
        else:
            outcome = _REFLECT_XOR2 if near_top else _REFLECT_NONE
        return _reflect_finish(state, target, shooter_id, direction, outcome)

    delta = signed_word(target - state.player_shot_last_wall_pos[shooter_id])
    if delta > 0x200:
        delta -= 0x400
    if (state.player_shot_last_wall_pos[shooter_id] & 0x3E0) == (target & 0x3E0):
        if delta > 2:
            delta -= 0x20
        elif delta < -2:
            delta += 0x20

    band = _REFLECT_BANDS.get(delta)
    if band is None:
        return _reflect_finish(state, target, shooter_id, direction,
                               _REFLECT_NONE)

    direction, outcome = _reflect_corner(state, target, shooter_id,
                                         direction, band)
    return _reflect_finish(state, target, shooter_id, direction, outcome)


# Each corner handler owns one diagonal; anything else snaps to its partner.
# (expected direction, fallback direction, column step, row step, negate H)
_REFLECT_CORNERS = {
    "UL": (7, 3, +1, +1, True),    # 0x5399C
    "UR": (1, 5, -1, +1, False),   # 0x53A50
    "DL": (5, 1, +1, -1, False),   # 0x53AFC
    "DR": (3, 7, -1, -1, True),    # 0x53BA6
}


# ROM: part game:0x53818 | Combines internal reflection dispatch cases at 0x5399C-0x53C98; these are not separate inventoried callables.
def _reflect_corner(state: GameState, target: int, shooter_id: int,
                    direction: int, band: str) -> tuple[int, int]:
    """0x5399C / 0x53A50 / 0x53AFC / 0x53BA6 and their three dispatchers."""
    if band == "A_":       # 0x53C84, same row, wall to the left
        if direction == 5:
            band = "DL"
        elif direction == 7:
            band = "UL"
        else:
            return direction, _REFLECT_NONE
    elif band == "B_":     # 0x53C98, same row, wall to the right
        if direction == 1:
            band = "UR"
        elif direction == 3:
            band = "DR"
        else:
            return direction, _REFLECT_NONE
    elif band == "U_":     # 0x53C58, one row up
        if direction == 1:
            band = "UR"
        elif direction == 7:
            band = "UL"
        else:
            return direction, _REFLECT_NONE
    elif band == "D_":     # 0x53C6E, one row down
        if direction == 3:
            band = "DR"
        elif direction == 5:
            band = "DL"
        else:
            return direction, _REFLECT_NONE

    expected, fallback, col_step, row_step, negate_h = _REFLECT_CORNERS[band]
    if direction != expected:
        return fallback, _REFLECT_KEEP

    mobs = state.mobs
    side = (target & 0xFFE0) | ((target + col_step) & 0x1F)
    if mobs.picture[side] == 0x8000:
        direction ^= 2
    # 0x539E0/0x53A94 stop below at 0x400; 0x53B42/0x53BEC stop above at 0x20, so
    # a wall on row 1 counts row 0 -- the shot and effect records -- as open.
    above = target + (row_step << 5)
    if not 0x20 <= above < 0x400 or mobs.picture[above] == 0x8000:
        direction ^= 6

    if direction != state.shot_direction[shooter_id]:
        return direction, _REFLECT_KEEP

    shot = _shot_slot(shooter_id)
    sep_h = mobs.hpos[target] - mobs.hpos[shot]
    if negate_h:
        sep_h = -sep_h
    sep_v = signed_word(mobs.vpos[target] - mobs.vpos[shot])
    nearer = signed_word(sep_h) < sep_v
    if band in ("UL", "UR"):
        return direction, _REFLECT_XOR2 if nearer else _REFLECT_XOR6
    return direction, _REFLECT_XOR6 if nearer else _REFLECT_XOR2


# ROM: part game:0x53818 | Extracts reflected direction, bounce-count, sound and last-wall updates at 0x53CB0-0x53D02.
def _reflect_finish(state: GameState, target: int, shooter_id: int,
                    direction: int, outcome: int) -> int:
    """0x53CB0-0x53D02 -- apply the outcome, spend a bounce, remember the wall."""
    if outcome == _REFLECT_NONE:
        return direction
    if outcome == _REFLECT_XOR2:
        direction ^= 2
    elif outcome == _REFLECT_XOR6:
        direction ^= 6

    state.reflect_count[shooter_id] = _u16(state.reflect_count[shooter_id] - 1)
    if state.reflect_count[shooter_id] != 0:
        sound_play(state, _SOUND_REFLECT)

    if target >= 0x190:
        slot = _shot_slot(shooter_id)
        key = state.mobs.depth_key[slot] if slot < len(state.mobs.depth_key) else 0
        state.player_shot_last_wall_pos[shooter_id] = key
    else:
        state.player_shot_last_wall_pos[shooter_id] = target
    return direction & 7
