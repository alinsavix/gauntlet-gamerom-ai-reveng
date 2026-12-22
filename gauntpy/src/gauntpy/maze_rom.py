"""Reads of the maze ROMs, and gex's stamp and palette tables; no game-state changes or game RNG draws.

A maze's record is found and handed on as raw bytes, as the ROM leaves a pointer to it: ``game.maze``
decodes it.

Stamp providers retain their explicit random-source argument. The game owns
when that source is consumed, including during live wall descriptor writes.
"""

from __future__ import annotations

import struct
from typing import NamedTuple

from gex.constants import MAX_MAZE_NUM
from gex.floor import floor_get_stamp
from gex.objparams import (
    PICTURE_MARKER, base_picture, hpos_correction, hsize_tier, vpos_offset,
)
from gex.palettes import (
    FLOOR_PALETTES, SHRUB_FLOOR_COLOR_NUMS, SHRUB_PALETTE_DEFAULT, WALL_PALETTES,
)
from gex.rand import SeededRandom
from gex.roms import GexError, coderom_get_bytes, slapstic_read_bytes
from gex.wall import wall_get_destructable_stamp, wall_get_stamp


class MazeError(Exception):
    """An invalid maze number or a failure to read its ROM record."""


class MazeLocation(NamedTuple):
    """What find_maze (0x40C78) leaves: the Slapstic bank, and the pointer it stores at 0x904B88."""

    bank: int
    addr: int           # in the 8 KiB window the banks share, 0x38000-0x39FFF: as the split chips hold it


_WINDOW = 0x38000                  # the Slapstic's window on its 32 KiB of data
_BANK_SIZE = 0x2000
_MAZE_BANKS_ADDR = 0x39FE0         # in bank 3: two bits a maze, four mazes a byte, lowest first


# ROM: infrastructure | Reads the Slapstic data as the game sees it in the window, one bank selected.
def _window_read(bank: int, addr: int, count: int) -> bytes:
    """``count`` bytes from ``addr`` with ``bank`` selected."""
    return slapstic_read_bytes(_WINDOW + bank * _BANK_SIZE + (addr - _WINDOW), count)


# ROM: direct game:0x40C78 | The bank and pointer lookup, returned rather than left in D1 and 0x904B88; the Slapstic commands around each read (0x56E6E, 0x56E58) are the bank argument here.
def find_maze(maze_number: int) -> MazeLocation:
    """Find a maze's record by its number, which is not the level's."""
    if not (0 <= maze_number <= MAX_MAZE_NUM):
        raise MazeError(f"maze number {maze_number} out of range 0..{MAX_MAZE_NUM}")
    try:
        banks = _window_read(3, _MAZE_BANKS_ADDR + (maze_number >> 2), 1)[0]    # 0x40C78-0x40C8C
        bank = (banks >> ((maze_number << 1) & 7)) & 3                          # 0x40C90-0x40C98
        table = int.from_bytes(_window_read(0, _WINDOW, 4), "big")              # 0x40CA6
        addr = int.from_bytes(_window_read(0, table + (maze_number << 2), 4), "big")   # 0x40CB6-0x40CB8
    except GexError as exc:
        raise MazeError(f"could not find maze {maze_number}: {exc}") from exc
    return MazeLocation(bank, addr)


# ROM: infrastructure | What ptr_maze_data points at with the maze's bank selected; a record has no length, so this is everything to the end of the window.
def maze_record_read(location: MazeLocation) -> bytes:
    """A maze's compressed record, and whatever follows it in its bank."""
    bank, addr = location
    try:
        return _window_read(bank, addr, _WINDOW + _BANK_SIZE - addr)
    except GexError as exc:
        raise MazeError(f"could not read the maze record at {addr:#x} in bank {bank}: {exc}") from exc


_FOOD_INVULN_PICTURES_ADDR = 0x58F20
_FOOD_INVULN_PICTURES_COUNT = 3
_food_invuln_pictures: tuple[int, ...] | None = None
_FORCEFIELD_GFX_PTRS_ADDR = 0x5BA70
_RANDOM_MAZE_FLAGS_ADDR = 0x57012
_RANDOM_MAZE_FLAGS_COUNT = 13
_random_maze_flags_table: tuple[int, ...] | None = None


# ROM: infrastructure | Cached acquisition of the literal invulnerable-food picture table; 0x58F20 is data, not an entry.
def food_invuln_pictures_read() -> tuple[int, ...]:
    """Read the literal three-word invulnerable-food picture table (0x58F20)."""
    global _food_invuln_pictures
    if _food_invuln_pictures is None:
        raw = coderom_get_bytes(
            _FOOD_INVULN_PICTURES_ADDR, _FOOD_INVULN_PICTURES_COUNT * 2,
        )
        _food_invuln_pictures = struct.unpack(f">{_FOOD_INVULN_PICTURES_COUNT}H", raw)
    return _food_invuln_pictures


# ROM: infrastructure | Reads forcefield_gfx_ptrs and the stamps it points at; 0x5BA70 is data, not an entry.
def forcefield_stamps_read() -> tuple[tuple[int, ...], ...]:
    """The sixteen stamps of a forcefield hub, one for each set of beam directions (0x5BA70).

    gex's copy (``ff_map``) has tile 0xFAE for 0x4AE in the hubs with no beam and with all four.
    """
    pointers = struct.unpack(">16I", coderom_get_bytes(_FORCEFIELD_GFX_PTRS_ADDR, 64))
    return tuple(struct.unpack(">4H", coderom_get_bytes(pointer, 8)) for pointer in pointers)


# ROM: infrastructure | Cached acquisition of all random-maze flag records; does not perform get_random_maze_flags selection or RNG work.
def random_maze_flags_table_read() -> tuple[int, ...]:
    """Read all thirteen flag records (0x57012), without selecting one."""
    global _random_maze_flags_table
    if _random_maze_flags_table is None:
        raw = coderom_get_bytes(_RANDOM_MAZE_FLAGS_ADDR, _RANDOM_MAZE_FLAGS_COUNT * 4)
        _random_maze_flags_table = struct.unpack(f">{_RANDOM_MAZE_FLAGS_COUNT}I", raw)
    return _random_maze_flags_table
