"""A record's V word read back as a screen row, for tests that place records by screen row."""

from __future__ import annotations

from gauntpy.game.coords import decode_vpos, screen_y


def decode_vpos_at_y(word: int) -> tuple[int, int, int]:
    """``(y, width, height)``, the inverse of ``coords.encode_vpos_at_y``."""
    v, width, height = decode_vpos(word)
    return screen_y(v), width, height
