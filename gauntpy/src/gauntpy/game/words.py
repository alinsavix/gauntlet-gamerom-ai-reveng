"""The 68000's signed readings of a byte, a word and a longword, and the ROM's word tables as text."""

from __future__ import annotations


# ROM: helper | Python signed-byte arithmetic primitive.
def signed_byte(value: int) -> int:
    """A byte as ``ext.w`` reads it."""
    value &= 0xFF
    return value - 0x100 if value & 0x80 else value


# ROM: helper | Python signed-word arithmetic primitive.
def signed_word(value: int) -> int:
    """A word as ``ext.l`` and the signed branches read it."""
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


# ROM: helper | Python signed-longword arithmetic primitive.
def signed_long(value: int) -> int:
    """A longword as ``blt`` and ``bgt`` read it."""
    value &= 0xFFFF_FFFF
    return value - 0x1_0000_0000 if value & 0x8000_0000 else value


# ROM: helper | Reads a transcribed ROM word table.
def rom_words(words: str) -> tuple[int, ...]:
    """Hexadecimal words separated by white space, as a table."""
    return tuple(int(word, 16) for word in words.split())
