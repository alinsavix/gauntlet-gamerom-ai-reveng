"""gauntpy's stamp, palette and placement tables against the ROM's own words.

Most of them come through gex, which keeps its own transcription. A wrong entry shows in a comparison
only where a level draws it, so each table is checked whole here.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest

from gauntpy import maze_rom

_ROM = (Path(__file__).resolve().parents[2] / "row76.bin").read_bytes()
_BASE = 0x40000


class _Roll:
    """A random source that always answers the same."""

    def __init__(self, value: int) -> None:
        self.value = value

    def intn(self, _bound: int) -> int:
        return self.value


def _bytes(address: int, count: int) -> list[int]:
    return list(_ROM[address - _BASE:address - _BASE + count])


def _words(address: int, count: int) -> list[int]:
    return list(struct.unpack(f">{count}H", bytes(_bytes(address, 2 * count))))


def _long(address: int) -> int:
    return int.from_bytes(bytes(_bytes(address, 4)), "big")


def _numbers(stamp) -> list[int]:
    return [int(word) for word in stamp.numbers[:4]]


def _wall_stamp(pattern: int, adjacency: int, destructible: bool, roll: int) -> list[int]:
    """The four words pf_wall_draw (0x5ED20-0x5EDAC) picks."""
    if pattern >= 11:
        pattern -= 5                                                    # 0x5ED34
    if pattern > 6:
        return _words(0x5D3D0 if destructible else _long(0x5EDF4 + 4 * roll + (0x18 if pattern == 7 else 0)), 4)
    if pattern == 6:
        return _words(0x5D3D0 if destructible else 0x5D2F8 + 8 * _bytes(0x5EF24 + adjacency, 1)[0], 4)
    block = _words(0x5EDD4 + 2 * (5 if destructible else pattern), 1)[0]
    return _words(0x5BBE0 + 8 * (block + _bytes(0x5EE24 + adjacency, 1)[0]), 4)


def test_every_forcefield_hub_stamp_is_the_roms():
    assert [list(stamp) for stamp in maze_rom.forcefield_stamps_read()] == \
        [_words(_long(0x5BA70 + 4 * beams), 4) for beams in range(16)]


@pytest.mark.parametrize("pattern", range(9))
def test_every_floor_stamp_is_the_roms(pattern):
    assert [_numbers(maze_rom.floor_get_stamp(pattern, variant, 0)) for variant in range(32)] == \
        [[word + 0x30 * pattern for word in _words(0x5BAE0 + 8 * variant, 4)] for variant in range(32)]


@pytest.mark.parametrize("pattern", range(13))
@pytest.mark.parametrize("roll", range(6))
def test_every_wall_stamp_is_the_roms(pattern, roll):
    for adjacency in range(256):
        assert _numbers(maze_rom.wall_get_stamp(pattern, adjacency, 0, _Roll(roll))) == \
            _wall_stamp(pattern, adjacency, False, roll), adjacency
        assert _numbers(maze_rom.wall_get_destructable_stamp(pattern, adjacency, 0, _Roll(roll))) == \
            _wall_stamp(pattern, adjacency, True, roll), adjacency


def test_the_mazes_palettes_are_the_roms():
    """init_display's tables (0x43486): a colour is a nibble of the maze's header, so there are sixteen."""
    def words(palette) -> list[int]:
        return [int(color.irgb) & 0xFFFF for color in palette]

    for color in range(16):
        assert words(maze_rom.FLOOR_PALETTES[color]) == _words(0x5D5C8 + 32 * color, 16), color
        assert words(maze_rom.WALL_PALETTES[color]) == _words(0x5D7E8 + 32 * color, 16), color
    assert words(maze_rom.SHRUB_PALETTE_DEFAULT) == _words(0x5D7C8, 16)
    assert [list(row) for row in maze_rom.SHRUB_FLOOR_COLOR_NUMS] == \
        [_words(0x5710C + 12 * pattern, 6) for pattern in range(9)]


def test_every_object_types_picture_size_and_place_are_the_roms():
    kinds = range(64)
    assert [maze_rom.base_picture(kind) for kind in kinds] == _words(0x5868C, 64)
    assert [maze_rom.hpos_correction(kind) & 0xFFFF for kind in kinds] == _words(0x5858C, 64)
    assert [maze_rom.hsize_tier(kind) for kind in kinds] == _bytes(0x5864C, 64)
    assert [maze_rom.vpos_offset(kind) for kind in kinds] == _bytes(0x5860C, 64)


# Lists doc/05 gives for something other than the row's own consecutive words.
_NOT_A_RUN_OF_WORDS = {
    0x40E02,    # the first byte of each four-byte record
}


def _listed_values(text: str) -> list[int] | None:
    try:
        return [int(item.strip().replace("−", "-"), 0) for item in text.split(",")]
    except ValueError:
        return None


def _holds(address: int, size: int, values: list[int]) -> bool:
    """Whether the range holds the values one after another, as bytes, words or longwords."""
    data = _ROM[address - _BASE:address - _BASE + size]
    for width in (1, 2, 4):
        top = 1 << 8 * width
        if all(-(top >> 1) <= value < top for value in values):
            wanted = b"".join((value % top).to_bytes(width, "big") for value in values)
            if any(data.startswith(wanted, at) for at in range(0, len(data), width)):
                return True
    return False


def test_every_list_of_values_in_the_data_reference_is_the_roms():
    document = Path(__file__).resolve().parents[2] / "doc" / "05_data_reference.md"
    checked, wrong = 0, []
    for line in document.read_text(encoding="utf-8").splitlines():
        row = re.match(r"\| 0x(5[0-9A-F]{4}|4[0-9A-F]{4}) \| ([\d,]+) (B|W) ", line)
        if row is None or int(row[1], 16) in _NOT_A_RUN_OF_WORDS:
            continue
        size = int(row[2].replace(",", "")) * (2 if row[3] == "W" else 1)
        text = re.sub(r"[Tt]he former [^.]*?\{[^}]*\}", "", line)
        text = re.sub(r"and the value list `\{[^}]*\}`", "", text)
        for listed in re.findall(r"\{([^{}]*)\}", text):
            values = _listed_values(listed)
            if values is None or len(values) < 2:
                continue
            checked += 1
            if not _holds(int(row[1], 16), size, values):
                wrong.append((row[1], listed))
    assert wrong == []
    assert checked > 60
