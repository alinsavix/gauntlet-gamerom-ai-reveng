"""Assembles the four layers into one framebuffer. PLAN.md §6 WP-2, "keep
the compositor a pure function of GameState + AssetStore -> framebuffer."

**The 336x240 screen split, resolved from the ROM.** This used to be a flagged
guess (240x240 playfield + a 96px strip) because no document gave a pixel
boundary. It does not have to be guessed: the info panel is a block of *opaque
alpha cells* (``doc/01_hardware.md`` §4.2 -- opaque alpha is the top display
layer; §9 -- 8px cells, 42 displayed columns), and ``setup_infopanel``
(0x452D0) says exactly which cells. Its clear loop walks one alpha row as
``a0 += 0x3A`` (29 words), 13 words of blank tile 0x8000, ``a0 += 0x2C`` (22
words) = 64 words, so the panel is **alpha columns 29-41** -- framebuffer
x 232-335, 104px wide. ``draw_player_score`` (0x45940) confirms it from the
other end: its 7-digit field starts at column 0x1D = 29 and
``draw_player_health``'s 5-digit field at column 0x25 = 37 ends on column 41,
the last displayed one. The playfield therefore gets x 0-231 and the panel
x 232-335. ``subsystems/score.py`` holds the alpha-grid constants; the generic
``render/alpha.py`` pass maps all 42 visible columns.

**Layer order implements the priority table by construction.** Draw
playfield, then MOBs (transparent/shadow-aware), then HUD (opaque-aware) --
that is exactly ``doc/01_hardware.md`` §4.2's priority list read bottom to
top, so no separate "resolve priority" pass is needed; later draws already
win.
"""

from __future__ import annotations

import dataclasses

from ..game.coords import WORLD_PIXELS
from ..game.state import GameState
from ..game.subsystems import score
from ..game.subsystems.camera import viewport_scroll
from .alpha import draw_alpha_layer
from .framebuffer import Framebuffer
from .hud import draw_pause_indicator
from .mobs import SpriteSource, draw_mob_layer
from .playfield import (
    PlayfieldCache, draw_playfield, playfield_cache_for_state, shadow_source_for,
)

__all__ = [
    "LOGICAL_WIDTH", "LOGICAL_HEIGHT", "PLAYFIELD_VIEWPORT", "HUD_PANEL",
    "HUD_PANEL_X", "FULL_PLAYFIELD_VIEWPORT", "FULL_PLAYFIELD_HUD",
    "OVERVIEW_WIDTH", "OVERVIEW_HEIGHT", "VIEWPORT_BOX_COLOR",
    "RenderCache", "render_frame", "render_full_playfield_frame",
]

#: doc/01_hardware.md §4, Confidence: Verified.
LOGICAL_WIDTH = 336
LOGICAL_HEIGHT = 240

#: The info panel's first alpha column (``subsystems/score.PANEL_COLUMN``, 29)
#: in framebuffer pixels -- 8px cells, so 232. See the module docstring.
HUD_PANEL_X = score.PANEL_COLUMN * 8

#: (dest_x, dest_y, width, height) in framebuffer pixels -- see the "screen
#: split" derivation above.
PLAYFIELD_VIEWPORT: tuple[int, int, int, int] = (0, 0, HUD_PANEL_X, LOGICAL_HEIGHT)
_HARDWARE_VIEWPORT: tuple[int, int, int, int] = (
    0, 0, LOGICAL_WIDTH, LOGICAL_HEIGHT,
)
HUD_PANEL: tuple[int, int, int, int] = (
    HUD_PANEL_X, 0, LOGICAL_WIDTH - HUD_PANEL_X, LOGICAL_HEIGHT,
)

#: Host-only whole-world raster used by ``gauntpy-play --full-playfield``.
FULL_PLAYFIELD_VIEWPORT: tuple[int, int, int, int] = (
    0, 0, WORLD_PIXELS, WORLD_PIXELS,
)
FULL_PLAYFIELD_HUD: tuple[int, int, int, int] = (
    WORLD_PIXELS, 0, HUD_PANEL[2], HUD_PANEL[3],
)
OVERVIEW_WIDTH = WORLD_PIXELS + HUD_PANEL[2]
OVERVIEW_HEIGHT = WORLD_PIXELS
VIEWPORT_BOX_COLOR: tuple[int, int, int, int] = (255, 255, 255, 255)


@dataclasses.dataclass
class RenderCache:
    """Cross-frame caches a host loop should hold and pass back in --
    keeping this outside ``GameState`` is what PLAN.md §3 rule 7 requires
    ("rendering reads state; it is never read by state"). Building this
    fresh every call still works (``render_frame`` does that when no cache
    is supplied); passing one back in just avoids re-decoding the maze into
    a fresh 512x512 raster on every one of 60 frames a second.
    """

    playfield: PlayfieldCache | None = None


# ROM: infrastructure | Host rasterization/presentation infrastructure; not a game-side video-memory writer.
def render_frame(
    state: GameState,
    assets: SpriteSource,
    *,
    cache: RenderCache | None = None,
    width: int = LOGICAL_WIDTH,
    height: int = LOGICAL_HEIGHT,
    paused: bool = False,
    framebuffer=None,
) -> tuple[Framebuffer, RenderCache]:
    """Composite one frame: playfield, then MOBs, then HUD.

    Pure with respect to ``state``/``assets``: for the same state, the same
    assets, and no reused cache, the output is the same framebuffer every
    time. ``cache`` is purely a performance seam (a rebuilt-from-nothing
    cache produces identical output to a reused, up-to-date one) -- see
    ``RenderCache``.

    Returns ``(framebuffer, cache)`` so a caller can hold the returned cache
    and pass it back on the next call.
    """
    cache = cache or RenderCache()
    fb = framebuffer or Framebuffer(width, height)
    if framebuffer is not None:
        fb.clear()

    # The screen scrolls by the hardware registers VBLANK loaded from the camera's
    # shadows (S-270), not by the shadows; the renderer wants a plain viewport
    # top-left. Convert once, here (I-23), so every layer sees the same corner.
    scroll_x, scroll_y = viewport_scroll(
        state, PLAYFIELD_VIEWPORT[2], PLAYFIELD_VIEWPORT[3],
    )

    shadow_src = None
    if state.ptr_maze_data is not None or state.playfield_generation:
        cache.playfield = playfield_cache_for_state(state, cache.playfield)
        draw_playfield(fb, cache.playfield, scroll_x, scroll_y, _HARDWARE_VIEWPORT)
        # Exact MOB shadows: the shadow-palette twin of the playfield the MOB
        # layer draws over. Both rasters are derived from the same VRAM words.
        shadow_src = shadow_source_for(
            cache.playfield, scroll_x, scroll_y, _HARDWARE_VIEWPORT,
        )

    draw_mob_layer(
        fb, state, assets, scroll_x, scroll_y, _HARDWARE_VIEWPORT,
        shadow_src=shadow_src,
    )

    draw_alpha_layer(fb, state)
    draw_pause_indicator(fb, HUD_PANEL, paused=paused)

    return fb, cache


# ROM: infrastructure | Host rasterization/presentation infrastructure; not a game-side video-memory writer.
def _draw_wrapped_viewport_box(
    fb,
    scroll_x: int,
    scroll_y: int,
    *,
    color: tuple[int, int, int, int] = VIEWPORT_BOX_COLOR,
) -> None:
    """Outline the visible camera window on the toroidal world raster."""
    world_w, world_h = FULL_PLAYFIELD_VIEWPORT[2:]
    view_w, view_h = PLAYFIELD_VIEWPORT[2:]
    left = scroll_x % world_w
    top = scroll_y % world_h
    right = (left + view_w - 1) % world_w
    bottom = (top + view_h - 1) % world_h
    for offset in range(view_w):
        x = (left + offset) % world_w
        fb.set_pixel(x, top, color)
        fb.set_pixel(x, bottom, color)
    for offset in range(view_h):
        y = (top + offset) % world_h
        fb.set_pixel(left, y, color)
        fb.set_pixel(right, y, color)


# ROM: infrastructure | Host rasterization/presentation infrastructure; not a game-side video-memory writer.
def render_full_playfield_frame(
    state: GameState,
    assets: SpriteSource,
    *,
    cache: RenderCache | None = None,
    paused: bool = False,
    framebuffer=None,
) -> tuple[Framebuffer, RenderCache]:
    """Render the complete world, camera outline, and adjacent gameplay HUD.

    This is a host-only diagnostic view. It reads the same playfield and MOB
    state as the normal compositor, but does not alter camera/gameplay state.
    Only fixed HUD columns are drawn; screen-wide alpha content is omitted.
    """
    cache = cache or RenderCache()
    fb = framebuffer or Framebuffer(OVERVIEW_WIDTH, OVERVIEW_HEIGHT)
    if framebuffer is not None:
        fb.clear()

    if state.ptr_maze_data is not None or state.playfield_generation:
        cache.playfield = playfield_cache_for_state(state, cache.playfield)
        draw_playfield(fb, cache.playfield, 0, 0, FULL_PLAYFIELD_VIEWPORT)
        shadow_src = shadow_source_for(
            cache.playfield, 0, 0, FULL_PLAYFIELD_VIEWPORT,
        )
    else:
        shadow_src = None

    draw_mob_layer(
        fb, state, assets, 0, 0, FULL_PLAYFIELD_VIEWPORT,
        shadow_src=shadow_src,
    )
    scroll_x, scroll_y = viewport_scroll(
        state, PLAYFIELD_VIEWPORT[2], PLAYFIELD_VIEWPORT[3],
    )
    _draw_wrapped_viewport_box(fb, scroll_x, scroll_y)
    draw_alpha_layer(
        fb,
        state,
        clip=FULL_PLAYFIELD_HUD,
        origin=(WORLD_PIXELS - HUD_PANEL_X, 0),
    )
    draw_pause_indicator(fb, FULL_PLAYFIELD_HUD, paused=paused)
    return fb, cache
