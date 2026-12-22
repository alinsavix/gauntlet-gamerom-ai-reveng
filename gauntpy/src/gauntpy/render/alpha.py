"""Generic renderer for the cabinet's 42×30 visible alpha layer."""

from __future__ import annotations

from ..game.state import GameState
from ..game.subsystems.display import (
    ALPHA_ATTRIBUTE_MASK, ALPHA_GLYPH_MASK, ALPHA_VISIBLE_COLUMNS, alpha_palette_rgba,
)
from ..game.alpha_memory import ALPHA_COLUMNS, ALPHA_ROWS
from .text import GLYPH_H, GLYPH_W, draw_alpha_glyph

__all__ = ["draw_alpha_layer"]


# ROM: infrastructure | Host rasterization/presentation infrastructure; not a game-side video-memory writer.
def draw_alpha_layer(
    fb,
    state: GameState,
    *,
    clip: tuple[int, int, int, int] | None = None,
    origin: tuple[int, int] = (0, 0),
) -> None:
    """Composite every visible VRAM cell using its live color-RAM palette."""
    clip = clip or (0, 0, fb.width, fb.height)
    clip_x, clip_y, clip_w, clip_h = clip
    clip_right, clip_bottom = clip_x + clip_w, clip_y + clip_h
    origin_x, origin_y = origin
    palettes: dict[int, tuple[tuple[int, int, int, int], ...]] = {}
    glyphs = []

    for row in range(ALPHA_ROWS):
        y = origin_y + row * GLYPH_H
        if y + GLYPH_H <= clip_y or y >= clip_bottom:
            continue
        base = row * ALPHA_COLUMNS
        for column in range(ALPHA_VISIBLE_COLUMNS):
            x = origin_x + column * GLYPH_W
            if x + GLYPH_W <= clip_x or x >= clip_right:
                continue
            word = state.alpha_ram[base + column] & 0xFFFF
            opaque = bool(word & 0x8000)
            code = word & ALPHA_GLYPH_MASK
            if not opaque and code == 0:
                continue
            attribute = word & ALPHA_ATTRIBUTE_MASK
            palette = palettes.get(attribute)
            if palette is None:
                palette = alpha_palette_rgba(state, attribute)
                palettes[attribute] = palette
            glyphs.append((x, y, code, palette, opaque))
    fb.blit_alpha_glyphs(glyphs, renderer=draw_alpha_glyph)
