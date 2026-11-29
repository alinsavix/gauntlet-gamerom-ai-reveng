"""The game RAM words at 0x904000-0x90403F, which the ROM reads as MOB link words past the table.

The link table is 0x400 words at 0x903800, so a cell number from 0x400 to 0x41F (a step down
from row 31, or a tagged top-row hit) reads the word at 0x904000 + 2 * (cell - 0x400) instead.
The ROM uses that word's top six bits as an object type, as it would a record's.
"""

from __future__ import annotations

from .state import GameState

# The colour-set pointers at 0x904036, 0x90403A and 0x90403E (level setup, 0x44BB0-0x44BEC) are
# 0x910520, plus a byte from palette_offset1/2_by_floorpattern (0x405C8, 0x405D8) for the second
# and third, indexed by the maze's floor pattern.
_COLOUR_BASE = 0x910520
_COLOUR_OFFSET_1 = (20, 20, 20, 20, 20, 2, 18, 18, 18, 16, 16, 16, 16, 16, 16, 16)
_COLOUR_OFFSET_2 = (24, 24, 24, 24, 24, 4, 22, 2, 4, 16, 16, 16, 16, 16, 16, 16)


# ROM: helper | The colour-set pointers level setup writes at 0x44BB0-0x44BEC, from the floor-pattern tables at 0x405C8/0x405D8.
def colour_pointers(state: GameState) -> tuple[int, int, int]:
    """The three colour-set pointers level setup leaves at 0x904036, 0x90403A and 0x90403E."""
    pattern = getattr(state.maze, "floorpattern", 0) & 0x0F
    return _COLOUR_BASE, _COLOUR_BASE + _COLOUR_OFFSET_1[pattern], _COLOUR_BASE + _COLOUR_OFFSET_2[pattern]


# ROM: helper | The game RAM words at 0x904000-0x904041 that gauntpy keeps, by address.
def game_ram_word(state: GameState, address: int) -> int:
    """The word gauntpy holds for ``address`` in 0x904000-0x904041, or 0 for one it does not keep."""
    first, second, third = colour_pointers(state)
    words = {
        0x904000: state.mazenum_current,
        0x904002: state.vblank_semaphore,
        0x904004: state.levelnum_current,
        0x904006: state.frame_counter,
        0x904008: state.scroll_x,
        0x90400A: state.scroll_y,
        0x90400E: state.maze_stride,
        0x904010: state.maze_number,
        0x904012: state.eeprom_write_timer >> 16,
        0x904014: state.eeprom_write_timer,
        0x904016: state.treas_mazerand_adder,
        0x904018: state.treas_mazerand_num,
        0x90401A: state.cyclic_wall_timer,
        0x90401C: (state.cyclic_wall_phase & 0xFF) << 8,
        0x90401E: state.playfield_color_latch,
        0x904020: state.playfield_color_base,
        0x904022: state.potion_player,
        0x904024: state.collision_dist_H,
        0x904026: state.collision_dist_V,
        0x904028: state.shothit_dist_H,
        0x90402A: state.shothit_dist_V,
        0x90402C: state.palette_pulse_dir_b,
        0x90402E: state.palette_pulse_dir_a,
        0x904030: state.tport_cycle_pos,
        0x904032: state.tport_cycle_dir,
        0x904034: state.tport_cycle_divider,
        0x904036: first >> 16,
        0x904038: first,
        0x90403A: second >> 16,
        0x90403C: second,
        0x90403E: third >> 16,
        0x904040: third,
    }
    return words.get(address, 0) & 0xFFFF


# ROM: helper | A link-table read (0x903800) that runs on into game RAM for cells 0x400 and on.
def link_word(state: GameState, cell: int) -> int:
    """The link-table word the ROM reads for ``cell``, reading on into 0x904000 past cell 0x3FF."""
    cell &= 0xFFFF
    if cell < 0x400:
        return state.mobs.link[cell]
    return game_ram_word(state, 0x903800 + 2 * cell)


# ROM: helper | The object type the ROM reads from a cell's link word, where gauntpy marks hero records 0x0F.
def rom_object_type(state: GameState, cell: int) -> int:
    """The type bits the ROM finds in ``cell``'s link word (0x903800).

    gauntpy gives a hero's record type 0x0F (PLAYERSTART) to tell it apart, but the ROM's hero
    records have type 0. Code that tests a hero by its palette nibble first never sees the
    difference, except for a hero whose H word the thief cleared: its nibble reads 0, so the
    ROM goes on to its type, and finds 0.
    """
    kind = link_word(state, cell) >> 10
    cell &= 0xFFFF
    # A hero's own record: type 0x0F in a hero's cell that is not the thief's. (Arriving by
    # transport, a hero names its landing cell while another record, the thief's too, still
    # stands there.)
    if (kind == 0x0F and cell not in (state.thief_mob_slot, state.thief_current_pos)
            and any(player.mob_slot == cell for player in state.players)):
        return 0
    return kind
