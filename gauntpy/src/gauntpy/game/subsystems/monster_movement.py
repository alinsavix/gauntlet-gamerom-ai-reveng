"""Monster ray marches, native-word movement, and MOB record handoff."""

from __future__ import annotations

from ..constants import MazeObjIds
from ..coords import POS_SHIFT, mob_cell_of
from ..state import GameState
from .monster_data import (
    _BLANK_PICTURE,
    _HPOS_FLAG_ATTACK,
    _HPOS_FLAG_MOVING,
    _MONSTER_ODDANGLE_TABLE,
    _OVERLAP,
    _SOFTWARE_MOB_BIAS,
)
from .monster_state import (
    _anim_add_high,
    _anim_advance,
    _get_direction,
    _s16,
    _set_direction,
    monster_show_moving,
    monster_update_anim_tile,
)

#: 0x41484 -- extra counter bump applied when entering the blink state.
_BLINK_ANIM_BUMP = 0x60
#: 0x5E112 / 0x5E1DE -- the vertical edge guards, on the V word itself: a march
#: towards row 0 stops unless the word is at or below 0xF080, and a march
#: towards row 31 stops once the word has gone negative through the floor.
_EDGE_TOP_LIMIT = 0xF080

# Probe descriptors: (row step, column step) of the cell straight ahead, and
# the axis the two flanking cells are taken along.
_PROBE_UP = (-1, 0)
_PROBE_DOWN = (1, 0)
_PROBE_LEFT = (0, -1)
_PROBE_RIGHT = (0, 1)


# ROM: helper | Reusable Python packed-cell arithmetic with row and column masking.
def _cell_at(row: int, col: int) -> int:
    """Slot of a maze cell; the column wraps inside its row (``andi #0x3E``)."""
    return ((row & 0x1F) << 5) | (col & 0x1F)


# ROM: part game:0x5E10C,game:0x5E1D8,game:0x5E2A2,game:0x5E35E | Extracts the repeated empty-picture, software-MOB bias and position-overlap checks from the four ray marches.
def _march_cell_blocks(state: GameState, cell: int, h: int, v: int) -> bool:
    """One cell of a ray march: does its occupant overlap the probe position?

    ``tst.w (a2,d1.w)`` empty -> no; picture bit 15 (a software MOB) shifts the
    stored H by 0x200 first; otherwise both axis separations have to be inside
    ``_OVERLAP`` for the cell to block.

    The separations are taken *modulo the maze*: the position words span
    exactly one maze in 16 bits, so the subtraction wraps at the seam on its
    own and a creature on column 31 sees column 0 as its neighbour.

    A hero needs no special case: its record migrates into the cell it stands
    in, so a walking player is simply that cell's occupant.
    """
    picture = state.mobs.picture[cell]
    if picture == 0:
        return False
    cell_h = state.mobs.hpos[cell]
    if picture & 0x8000:
        cell_h = (cell_h - _SOFTWARE_MOB_BIAS) & 0xFFFF
    if abs(_s16(cell_h - h)) >= _OVERLAP:
        return False
    return abs(_s16(v - state.mobs.vpos[cell])) < _OVERLAP


# ROM: merged game:0x5E10C,game:0x5E1D8,game:0x5E2A2,game:0x5E35E | Parameterizes the four directional ray-march bodies, preserving their distinct edge and neighboring-cell branches.
def _ray_march(state: GameState, slot: int, probe: tuple[int, int],
               h: int, v: int) -> int | None:
    """The four ray marches -- returns the blocking cell, or None when clear.

    Each march looks at the cell straight ahead and the two cells flanking it
    on the perpendicular axis, because a 16-pixel creature clips its
    neighbours.  The ROM signals "clear" by returning with N set and a -1 cell,
    and records it by setting bit 31 of D2; here that is simply ``None``.
    """
    row, col = slot >> 5, slot & 0x1F
    d_row, d_col = probe

    if d_row:                                   # vertical march
        if d_row < 0:                           # 0x5E10C: towards row 0
            if row < 2:                         # cmpi.w #0x80,d2
                return None if (v & 0xFFFF) <= _EDGE_TOP_LIMIT else slot
        elif row >= 31:                         # 0x5E1D8: cmpi.w #0x7C0,d2
            return None if _s16(v) >= 0 else slot
        ahead_row = row + d_row
        cells = (_cell_at(ahead_row, col),
                 _cell_at(ahead_row, col - 1),
                 _cell_at(ahead_row, col + 1))
    else:                                       # horizontal march
        ahead_col = col + d_col
        cells = [_cell_at(row, ahead_col)]
        if row >= 2:                            # 0x5E2DE: skip near the top
            cells.append(_cell_at(row - 1, ahead_col))
        if row < 31:                            # 0x5E308: skip on the last row
            cells.append(_cell_at(row + 1, ahead_col))

    for cell in cells:
        if cell != slot and _march_cell_blocks(state, cell, h, v):
            return cell
    return None


# ROM: part game:0x4119A | Extracts the four rotating direction probes at 0x41272-0x41336 from the shared monster handler.
def _probe_phase(state: GameState, slot: int, step: int,
                 ) -> tuple[int, int, int, bool, int | None]:
    """0x41272-0x41336 -- the four axis probes.

    Returns ``(hpos, vpos, d6, any_clear, blocking_cell)``.  ``d6`` is the
    ROM's rotating direction counter *after* the final ``+0x400`` and mask, so
    it is the heading to store; ``blocking_cell`` is set only when a probe ran
    into something the caller has to resolve as contact.
    """
    h = state.mobs.hpos[slot]
    v = state.mobs.vpos[slot]
    rom_dir = (_get_direction(state, slot) + 2) & 0x07
    d6 = ((rom_dir << 10) + 0x400) & 0x1C00
    clear = False

    # --- probe 1 (0x41288): the "up the screen" component -------------------
    if d6 < 0xC00:
        v = (v + step) & 0xFFFF
        blocker = _ray_march(state, slot, _PROBE_UP, h, v)
        if blocker is None:
            clear = True
        else:
            v = (v - step) & 0xFFFF
            d6 = (2 * d6 - 0x400) & 0xFFFF
            if _is_player_cell(state, blocker):
                return h, v, d6, clear, blocker
    d6 = (d6 - 0x1000) & 0xFFFF

    # --- probe 2 (0x412B4): the "down the screen" component -----------------
    if d6 < 0xC00:
        v = (v - step) & 0xFFFF
        blocker = _ray_march(state, slot, _PROBE_DOWN, h, v)
        if blocker is None:
            clear = True
        else:
            v = (v + step) & 0xFFFF
            d6 = (2 * d6 - 0x400) & 0xFFFF
            if _is_player_cell(state, blocker):
                return h, v, d6, clear, blocker
    d6 = (d6 - 0x800) & 0x1C00

    # --- probe 3 (0x412E4): the leftward component --------------------------
    if d6 < 0xC00:
        h = (h - step) & 0xFFFF
        blocker = _ray_march(state, slot, _PROBE_LEFT, h, v)
        if blocker is None:
            clear = True
        else:
            h = (h + step) & 0xFFFF
            d6 = (2 * d6 - 0x400) & 0xFFFF
            if _is_player_cell(state, blocker):
                return h, v, d6, clear, blocker
    d6 = (d6 + 0x1000) & 0x1C00

    # --- probe 4 (0x41314): the rightward component -------------------------
    if d6 < 0xC00:
        h = (h + step) & 0xFFFF
        blocker = _ray_march(state, slot, _PROBE_RIGHT, h, v)
        if blocker is None:
            clear = True
        else:
            h = (h - step) & 0xFFFF
            d6 = (2 * d6 - 0x400) & 0xFFFF
            if _is_player_cell(state, blocker):
                return h, v, d6, clear, blocker
    d6 = (d6 + 0x400) & 0x1C00
    return h, v, d6, clear, None


# ROM: part game:0x4119A | Extracted player-contact branch predicate at 0x4129E, using live Python identity instead of the ROM palette nibble.
def _is_player_cell(state: GameState, cell: int) -> bool:
    """0x4129E -- the palette nibble the ROM reads a hero sprite by.

    The nibble decides, not the record's identity: while a hero transports, its record
    can hold the placeholder (picture 0x1709, palette 0), which only blocks a creature.
    """
    return (state.mobs.hpos[cell] & 0x0F) >= 0x0C and _cell_player_index(state, cell) is not None


# ROM: part game:0x4119A | Extracted movement phase beginning at 0x4126A; that interior address is not a separate inventoried callable.
def _monster_move_engine(state: GameState, slot: int, obj_type: int, index: int,
                         frame_word: int, acted: bool = False) -> None:
    """0x4126A -- probe, slide, relocate, and animate.

    ``D6`` walks a rotating direction counter: it starts one step clockwise of
    the creature's heading and each probe block moves it on, so a run with
    nothing blocked lands back exactly where it started.  A probe that *is*
    blocked doubles it first (``add.w d6,d6; subi #0x400``), which is how the
    creature turns away from what it hit.
    """
    speed = _monster_speed(state, obj_type, frame_word)
    h, v, d6, clear, blocker = _probe_phase(state, slot, speed << POS_SHIFT)
    if blocker is not None:
        _march_hit_player(state, slot, blocker, h, v)
        return
    _commit_move(state, slot, index, d6, h, v, clear, frame_word, acted)


# ROM: part game:0x4119A | Extracts blocked-probe player contact and post-hit direction handling at 0x413B0.
def _march_hit_player(state: GameState, slot: int, blocker: int, h: int, v: int) -> None:
    """0x4129A/0x413B0 -- a blocked probe that ran into a player is contact.

    The ROM branches out of the probe loop *before* it commits the heading or
    drops the moving flag (0x41348), so the creature neither moves nor leaves
    its attack state: this is the frame it lands a blow.  Afterwards it turns
    to face what it hit (0x413CC), unless the contact removed it -- a ghost
    exploding on the player. ``h`` and ``v`` are the registers it turns from:
    any step an earlier clear probe kept, which the record does not have yet.
    """
    from .monster_contact import monster_playerhit

    if _cell_player_index(state, blocker) is None:
        return
    # 0x495CA charges the player the record's state word names. That is the hero standing
    # there, except after two heroes have shared a lost hero's record: then a hero can drive
    # a record that still names the other, and the other takes the blow.
    victim = state.mobs.state(blocker) & 0x3F
    if victim >= len(state.players):
        victim = _cell_player_index(state, blocker)
    monster_playerhit(state, victim, slot)
    if state.mobs.picture[slot] == 0:
        _iter_ptr_forget(state, slot)          # 0x413C4: it removed itself
        return
    apply_direction_from_delta(state, slot, blocker, h, v)  # 0x413CC
    obj_type = state.mobs.obj_type(slot)
    if state.mobs.hpos[slot] & _HPOS_FLAG_MOVING:     # 0x413D2
        monster_show_moving(state, slot, obj_type)
    else:
        monster_update_anim_tile(state, slot, obj_type)


# ROM: helper | Resolves a live Python player identity from its migrating MOB slot rather than interpreting a palette nibble.
def _cell_player_index(state: GameState, cell: int) -> int | None:
    """Which player, if any, the given cell counts as.

    The ROM tests the cell's palette nibble (>= 0xC, the four hero palettes)
    and then charges the hit to that player.  This port asks the authoritative
    question instead -- which live record *is* this cell -- because
    ``active_mob_ids`` is the identity and a nibble is only its colour
    (``FIDELITY.md`` rule 6).  Both answers are the same cell now that a hero's
    record migrates with it, except for a hero whose H word the thief has cleared
    (its nibble reads 0), so the contact tests ask ``_is_player_cell``, which wants
    both.
    """
    for p in state.players:
        if p.active and p.mob_slot == cell:
            return p.index
    return None


# ROM: direct game:0x41B7E | Represents the register-entry direction update from the D4/D5 position and target MOB positions.
def apply_direction_from_delta(state: GameState, slot: int, victim_cell: int,
                               h: int, v: int) -> None:
    """``apply_direction_from_delta`` (0x41B7E) -- turn towards what was hit.

    ``h`` and ``v`` are the ROM's D4 and D5, the creature's position with its
    kept steps, not the record's.  Full position-word deltas, not the aim
    picker's high-byte units: an axis closer than 0x400 (8 pixels) counts as
    aligned, the vertical test winning when both are, and the signs then fold
    the up/up-right/right choice into the other quadrants (``0x20 - d3`` for
    left, ``0x30 - d3`` for below).
    """
    victim = _cell_player_index(state, victim_cell)
    target_slot = (
        state.players[victim].mob_slot if victim is not None else victim_cell
    )
    dh = (state.mobs.hpos[target_slot] - h) & 0xFFFF
    dv = (state.mobs.vpos[target_slot] - v) & 0xFFFF
    rom_dir = 1                                             # 0x41B96
    if min(dh, 0x10000 - dh) < 0x400:
        rom_dir = 0
    if min(dv, 0x10000 - dv) < 0x400:
        rom_dir = 2
    if dh & 0x8000:                                         # 0x41BAC
        rom_dir = (8 - rom_dir) & 0x07
    if dv & 0x8000:                                         # 0x41BBA
        rom_dir = (12 - rom_dir) & 0x07
    _set_direction(state, slot, (rom_dir - 2) & 0x07)


# ROM: part game:0x4119A | Extracts the post-probe direction write at 0x4133E with Python compass conversion.
def _write_direction(state: GameState, slot: int, d6: int) -> None:
    """0x4133E -- store the ROM-compass direction field back into the state."""
    _set_direction(state, slot, ((d6 >> 10) - 2) & 0x07)


# ROM: part game:0x4119A | Extracted relocation-cell calculation at 0x41358-0x41374, delegated to the shared coordinate implementation.
def _destination_cell(h: int, v: int) -> int:
    """0x41358-0x41374 -- which cell a position belongs to, sprite bias and all.

    The ROM adds 0x400 to V and 0x600 to H before slicing out the row and
    column, and its rows run the other way -- which is exactly what the stored
    words do too, so this is the ROM's own arithmetic. ``coords.mob_cell_of``
    owns it, because ``player_try_move_core`` (0x424CA) applies the identical
    sequence to relocate a hero's record.
    """
    return mob_cell_of(h, v)


# ROM: part game:0x4119A | Extracts direction commit, movement-flag clearing, relocation and occupied-destination contact.
def _commit_move(state: GameState, slot: int, index: int, d6: int, h: int,
                 v: int, clear: bool, frame_word: int, acted: bool) -> None:
    """0x4133E-0x413AE -- store the heading, then relocate if a probe was clear."""
    from .monster_contact import monster_playerhit

    _write_direction(state, slot, d6)
    h &= ~_HPOS_FLAG_MOVING                    # 0x41348: bclr #5
    state.mobs.hpos[slot] = h

    if not clear:
        _move_tail(state, slot, index, frame_word, moved=False, acted=acted)
        return

    dest = _destination_cell(h, v)
    if dest == slot:                            # 0x4144C: same cell
        state.mobs.vpos[slot] = v
        _move_tail(state, slot, index, frame_word, moved=True, acted=acted)
        return

    if state.mobs.picture[dest] == 0:           # 0x41380: the cell is free
        if state.monster_iter_ptr == slot:
            state.monster_iter_ptr = dest
        state.mobs.hpos[slot] = h
        state.mobs.vpos[slot] = v
        state.mobs.move_slot(slot, dest)
        _move_tail(state, dest, index, frame_word, moved=True, acted=acted)
        return

    # 0x413A2 asks the occupant's palette nibble. A hero whose H word the thief cleared has
    # nibble 0, so a creature walking into its cell is only blocked.
    if not _is_player_cell(state, dest):
        _move_tail(state, slot, index, frame_word, moved=False, acted=acted)
        return
    _march_hit_player(state, slot, dest, h, v)   # 0x413B0


# ROM: part game:0x4119A | Extracts the moved/refused animation and blink tails at 0x4142E and 0x41454.
def _move_tail(state: GameState, slot: int, index: int, frame_word: int,
               moved: bool, acted: bool) -> None:
    """0x41454 (moved) and 0x4142E (refused) -- the shared animation tail.

    The frame mask comes from ``monster_oddangle_table``: byte 1 after a step,
    byte 0 when the step was refused.  A zero mask on the refused path means
    "do nothing at all"; a negative one (the two sorcerers) drops the attack
    flag instead.  When the counter wraps, byte 2 either bumps it further or --
    with bit 0 set -- flips the creature into its blink state.

    The idle picture (0x414A4) changes only where this tail lets it: after the
    frame mask passes on a creature not in its attack state, when an attack or
    blink ends, and after a refused step that followed an action. A step that
    the mask gates off keeps the old picture.
    """
    row = _MONSTER_ODDANGLE_TABLE[index]
    obj_type = int(MazeObjIds.MONST_GHOST) + index
    if moved:
        mask = row[1]
    else:
        if acted:                               # 0x41430: btst #30
            monster_update_anim_tile(state, slot, obj_type)
            return
        mask = row[0]
        if mask == 0:
            return
        if mask & 0x80:                         # 0x41442: bmi
            if state.mobs.hpos[slot] & _HPOS_FLAG_ATTACK:
                state.mobs.hpos[slot] &= ~_HPOS_FLAG_ATTACK
                monster_update_anim_tile(state, slot, obj_type)
            return

    if mask & (frame_word & 0xFF):              # 0x41460
        return
    if _anim_advance(state, slot):              # 0x41466
        delta = row[2]
        if delta & 0x01:                        # 0x41472: the blink families
            if state.mobs.hpos[slot] & _HPOS_FLAG_ATTACK:
                state.mobs.hpos[slot] &= ~_HPOS_FLAG_ATTACK
                monster_update_anim_tile(state, slot, obj_type)
                return
            state.mobs.hpos[slot] |= _HPOS_FLAG_ATTACK
            _anim_add_high(state, slot, _BLINK_ANIM_BUMP)
            state.mobs.picture[slot] = _BLANK_PICTURE
            return
        _anim_add_high(state, slot, delta)
    if not state.mobs.hpos[slot] & _HPOS_FLAG_ATTACK:  # 0x4149E
        monster_update_anim_tile(state, slot, obj_type)


# Base per-step movement in pixels; the ROM's 0x80/0x100 words are one and two
# native position pixels.
_MONSTER_SPEED_BASE = 1
_MONSTER_SPEED_FAST = 2

# obj_type -> its per-family LFLAG2 "fast" bit in the ``level_flags_2`` byte.
# Each fast flag speeds up exactly one family (gex.constants LFLAG2_FAST_*:
# longword bits 16-22 = level_flags_2 byte bits 0-6). Acid, Super Sorcerer, and
# IT have no fast flag. §3.3.
_FAST_FAMILY_BIT = {
    int(MazeObjIds.MONST_GHOST): 0x01,       # LFLAG2_FAST_GHOSTS
    int(MazeObjIds.MONST_GRUNT): 0x02,       # LFLAG2_FAST_GRUNTS
    int(MazeObjIds.MONST_DEMON): 0x04,       # LFLAG2_FAST_DEMONS
    int(MazeObjIds.MONST_LOBBER): 0x08,      # LFLAG2_FAST_LOBBERS
    int(MazeObjIds.MONST_SORC): 0x10,        # LFLAG2_FAST_SORCERERS
    int(MazeObjIds.MONST_AUX_GRUNT): 0x20,   # LFLAG2_FAST_AUX_GRUNTS
    int(MazeObjIds.MONST_DEATH): 0x40,       # LFLAG2_FAST_DEATHS
}


# ROM: part game:0x40E6A | Extracts per-family speed setup from 0x40EEE-0x40F34; the ODDANGLE data table is not an entry.
def _monster_speed(state: GameState, obj_type: int, frame_word: int) -> int:
    """Base 0x80 (1 px); a family raised to 0x100 (2 px) on frames where bit 1 of
    the frame word is set, averaging ~1.5x (§3.3).

    Verified by disassembly of monsters_everything (0x40EEE-0x40F34): the config
    pushes 0x80 for every family, and only when ``level_flags_2`` has *that
    family's* fast bit set **and** bit 1 of the cadence word is set is it raised
    to 0x100.  That word is ``frame_counter`` doubled outside slow-motion, so
    without slow-motion the test lands on ``frame_counter`` bit 0.

    The ``level_flags`` ODDANGLE override at 0x40E02 rides in the *high* byte of
    the same longword and is not a speed at all -- see ``_oddangle_override``.
    """
    bit = _FAST_FAMILY_BIT.get(obj_type)
    if bit and (state.level_flags_2 & bit) and (frame_word & 2):
        return _MONSTER_SPEED_FAST
    return _MONSTER_SPEED_BASE


# ROM: part game:0x40E6A | Extracts removed-creature iteration-marker repair from the outer walk tail at 0x414FE.
def _iter_ptr_forget(state: GameState, slot: int) -> None:
    """0x414FE -- a creature that removed itself hands the marker back."""
    if state.monster_iter_ptr != slot:
        return
    state.monster_iter_ptr = (state.mobs.prev_slot(slot)
                              or state.mobs.depth_list_head)
