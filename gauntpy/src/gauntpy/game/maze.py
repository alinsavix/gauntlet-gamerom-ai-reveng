"""Maze and level system -- WP-3.

The public entry point is ``load_level(state, level_number)``, called at
level transitions: WP-20's boot/front-end path (``session.main_start_game``
via ``reset_and_load_level``), WP-15's exit sequence, WP-17's attract demo,
and the ``gauntpy-play`` runner all reach the maze through it.

ROM acquisition and decoder/stamp access belong to ``maze_rom``. This module
owns the game-side setup sequence, level-flag randomization, maze mirroring,
row-0 wall fill, and native MOB and playfield writes. In particular, random
stamp selection stays at the original game-side write point.

Reference: ``doc/04_game_subsystems.md`` section 5; ``doc/06_maze_catalog.md``;
``book/09_mazes_and_slapstic.md``; ``../python-gex/src/gex/{roms,mazedecode}.py``.

Scope note -- find_maze vs. level selection
--------------------------------------------
``doc/04_game_subsystems.md`` section 5.1 is explicit that ``find_maze``
(0x40C78) "Maps maze number -> data pointer + slapstic bank" -- it takes a
*maze number*, not a level number, and the 117-maze table in
``doc/06_maze_catalog.md`` has no level column (there is no fixed
level -> maze relationship past level 5; "the level -> maze mapping is
cabinet state, not a formula", doc/06 section 3). The much larger,
EEPROM-backed rotation algorithm that actually picks *which* maze number
plays as level 6 and beyond lives in ``player_exit_sequence`` (0x52B40) and
``maze_checknum`` (0x52ECA) -- both explicitly assigned to WP-15 in
``PLAN.md`` section 6 ("Exits, treasure rooms, secret rooms"), not WP-3, and
the resume-position write lives in ``main_health_countdown`` (WP-6).

So ``find_maze`` here is deliberately the narrow thing the doc describes:
maze number -> (bank, address). ``maze_for_level`` below implements only the
one *fixed* rule doc/06 section 3.1 documents (levels 1-5 -> mazes 0-4);
for level 6 and up, ``load_level`` trusts ``state.mazenum_current`` to have
already been set by whichever package computes the rotation. This is a
deliberate scope decision, not an oversight -- flagged here rather than
silently porting a level->maze formula the doc says does not exist.
"""

from __future__ import annotations

import struct
from dataclasses import replace

from . import coords, low_ram
from .constants import FIRST_PLAYABLE_SLOT, FRAME_OVERFLOW_SET, GameMode, MazeObjIds
from ..maze_rom import (
    FLOOR_PALETTES, GexError, LFLAG4_TRAPS_LOCAL, LFLAG4_WRAP_H, LFLAG4_WRAP_V,
    PICTURE_MARKER, SHRUB_FLOOR_COLOR_NUMS, SHRUB_PALETTE_DEFAULT, WALL_PALETTES,
    Maze, MazeError, MazeLocation, SeededRandom, base_picture, checkffadj4,
    coderom_get_bytes, decode_maze, ff_get_stamp, ff_make_map, find_maze,
    floor_get_stamp, food_invuln_pictures_read as _food_invuln_pictures_read,
    hpos_correction, hsize_tier,
    random_maze_flags_table_read as _random_maze_flags_table_read,
    vpos_offset, wall_get_destructable_stamp, wall_get_stamp, whatis,
)
from .mob import MobTable
from .playfield_vram import (
    EXIT_SETTLED_DESC,
    EXITTO6_SETTLED_DESC,
    TRANSPORTER_DESC,
    playfield_index,
    read_tile_descriptor,
    write_tile_descriptor,
)
from .state import GameState

__all__ = [
    "MazeError",
    "MazeLocation",
    "find_maze",
    "decode_maze",
    "maze_for_level",
    "level_flags_long",
    "mirror_slot",
    "mirror_maze",
    "maze_place_object",
    "place_decoded_objects",
    "get_random_maze_flags",
    "maze_load_pickup_config",
    "load_level",
    "reset_and_load_level",
    "set_cell_descriptor",
    "clear_cell_descriptor",
    "write_floor_descriptor",
    "postdecode_level_setup",
    "initialize_playfield_ram",
    "initialize_maze_color_ram",
    "load_attract_display_tilemap",
]

_ATTRACT_TILE_STREAM_ADDR = 0x5CB28
_ATTRACT_RUN_CONTROL_ADDR = 0x5850E
_ATTRACT_TILE_COLUMNS = 40
_ATTRACT_TILE_ROWS = 25
_ATTRACT_TILE_LEFT = 1
_ATTRACT_TILE_TOP = 5
_ATTRACT_RUN_CONTROL_SIZE = 125
_ATTRACT_FIXED_PALETTE_ADDR = 0x5AC5E


# ROM: direct game:0x4438E | Attract tile stream and palette-run loader; missing-ROM escape and cache generation are Python additions. Not the full game_playfield_init at 0x44A82.
def load_attract_display_tilemap(state: GameState) -> None:
    """Port ``load_attract_display_tilemap`` 0x4438E into playfield VRAM."""
    count = _ATTRACT_TILE_COLUMNS * _ATTRACT_TILE_ROWS
    try:
        raw_words = coderom_get_bytes(_ATTRACT_TILE_STREAM_ADDR, count * 2)
        controls = coderom_get_bytes(
            _ATTRACT_RUN_CONTROL_ADDR, _ATTRACT_RUN_CONTROL_SIZE,
        )
    except GexError:
        return
    words = struct.unpack(f">{count}H", raw_words)
    word_index = 0
    control_index = 0
    remaining = 0
    palette = 0
    for row in range(_ATTRACT_TILE_TOP, _ATTRACT_TILE_TOP + _ATTRACT_TILE_ROWS):
        for column in range(
            _ATTRACT_TILE_LEFT, _ATTRACT_TILE_LEFT + _ATTRACT_TILE_COLUMNS,
        ):
            if remaining == 0:
                control = controls[control_index]
                control_index += 1
                palette = (control & 0xE0) << 7
                remaining = control & 0x1F
            state.playfield_ram[playfield_index(column, row)] = (
                words[word_index] & 0x0FFF
            ) | palette
            word_index += 1
            remaining -= 1
    state.playfield_generation += 1


# ROM: infrastructure | Acquires and unpacks the fixed TITLE palette asset; 0x5AC5E is data, not a callable, and this does not implement init_display.
def load_attract_fixed_palette() -> tuple[int, ...] | None:
    """Read init_display's fixed 128-word TITLE palette at ROM 0x5AC5E."""
    try:
        raw = coderom_get_bytes(_ATTRACT_FIXED_PALETTE_ADDR, 128 * 2)
    except GexError:
        return None
    return struct.unpack(">128H", raw)



# ROM: direct game:0x5F5A0 | Refresh dispatcher with extracted descriptor selection and shared neighbor-redraw epilogue; also synchronizes Python logical cells. Not a separate implementation of the unreferenced legacy entry.
# ROM: adapter game:0x5F598 | The normal-stack refresh veneer reaches the same dispatcher; Python has no separate stack/register entry.
def set_cell_descriptor(state: GameState, slot: int, object_type: int) -> None:
    """Update a logical cell and perform the ROM-equivalent local restamps."""
    slot &= 0x3FF
    set_cell_type(state, slot, object_type)
    data = getattr(state.maze, "data", None)

    if state.playfield_floor_catalog and data is not None:
        row, col = coords.unpack_slot(slot)
        write_tile_descriptor(
            state, slot, _descriptor_for_cell(state, slot, int(object_type)),
        )

        from .subsystems.maze_objects import pf_door_update_surrounding_xy

        pf_door_update_surrounding_xy(state, slot)

        # refresh_tile_visual 0x5F66E-0x5F76C visits these cells in this exact
        # order. Only north, north-east, and east have a floor fallback because
        # those are the three checkwalladj3 textures whose input includes the
        # changed center cell.
        refreshes = (
            (-1, -1, False), (0, -1, True), (1, -1, True),
            (-1, 0, False), (1, 0, True),
            (-1, 1, False), (0, 1, False), (1, 1, False),
        )
        for dx, dy, refresh_floor in refreshes:
            neighbour = coords.pack_slot(row + dy, col + dx)
            # 0x5E8BC and 0x5EAB8 read the type from the record's link word, so an exit that has
            # moved or been taken is the type its cell holds now. Row 0 is all wall to 0x5EA32.
            neighbour_type = (
                state.mobs.obj_type(neighbour) if neighbour >> 5
                else _logical_cell_type(state, col + dx, row + dy)
            )
            wall_refreshed = _wall_needs_refresh(
                state, neighbour, neighbour_type,
            )
            if wall_refreshed:
                # 0x5EAB8 paints a whole wall, and a destructible wall keeps its
                # damage in its palette: a neighbour's change heals it (0x5312E).
                write_tile_descriptor(
                    state, neighbour,
                    _descriptor_for_cell(state, neighbour, neighbour_type),
                )
            elif refresh_floor:
                # 0x5E888 asks nothing more: a random wall that is off has its type
                # still, and is floor to the picture test at 0x5EA44.
                write_tile_descriptor(
                    state, neighbour,
                    _descriptor_for_cell(
                        state, neighbour,
                        int(MazeObjIds.TILE_FLOOR) if neighbour_type in _WALL_TYPES else neighbour_type,
                    ),
                )

            if (
                (dx, dy) in ((0, -1), (1, 0))
                or wall_refreshed and (dx, dy) in ((-1, 0), (0, 1))
            ):
                pf_door_update_surrounding_xy(state, neighbour)
        return

    write_tile_descriptor(
        state, slot, _descriptor_for_cell(state, slot, int(object_type)),
    )


# ROM: helper | Python's logical maze dictionary, which the ROM keeps in the MOB records themselves.
def set_cell_type(state: GameState, slot: int, object_type: int) -> None:
    """Note a cell's new type without touching the playfield."""
    data = getattr(state.maze, "data", None)
    if data is not None and slot >= FIRST_PLAYABLE_SLOT:
        row, col = coords.unpack_slot(slot)
        data[(col, row)] = int(object_type)


# ROM: adapter game:0x5F5A0 | Fixed-floor specialization delegating to set_cell_descriptor; not a new ROM callable or the complete MOB replacement operation.
def clear_cell_descriptor(state: GameState, slot: int) -> None:
    """Replace one living-maze descriptor with floor."""
    set_cell_descriptor(state, slot, int(MazeObjIds.TILE_FLOOR))


# ROM: part game:0x5E892 | Only the ordinary center-floor branch and stamp, with descriptor selection extracted; the full floor renderer also handles exits, transporters and hubs.
# ROM: adapter game:0x5E888 | Used for ordinary-floor calls through the alternate register wrapper; this does not supply its other type-dispatch branches.
def write_floor_descriptor(state: GameState, slot: int) -> None:
    """Run one centre-only ``pf_floor_update`` ordinary-floor write."""
    write_tile_descriptor(state, slot, _fresh_floor_descriptor(state, slot))


_SPECIAL_FLOORS = frozenset((
    int(MazeObjIds.TILE_STUN),
    int(MazeObjIds.TILE_TRAP1),
    int(MazeObjIds.TILE_TRAP2),
    int(MazeObjIds.TILE_TRAP3),
))
_WALL_TYPES = frozenset((
    int(MazeObjIds.WALL_REGULAR),
    int(MazeObjIds.WALL_SECRET),
    int(MazeObjIds.WALL_DESTRUCTABLE),
    int(MazeObjIds.WALL_RANDOM),
    int(MazeObjIds.WALL_TRAPCYC1),
    int(MazeObjIds.WALL_TRAPCYC2),
    int(MazeObjIds.WALL_TRAPCYC3),
))
_TRAP_WALL_TYPES = frozenset((
    int(MazeObjIds.WALL_TRAPCYC1),
    int(MazeObjIds.WALL_TRAPCYC2),
    int(MazeObjIds.WALL_TRAPCYC3),
))

_WALL_ADJ8 = (
    (-1, -1, 0x01), (0, -1, 0x02), (1, -1, 0x04),
    (-1, 0, 0x08), (1, 0, 0x10),
    (-1, 1, 0x20), (0, 1, 0x40), (1, 1, 0x80),
)
_FLOOR_ADJ3 = ((-1, 0, 4), (0, 1, 16), (-1, 1, 8))


# ROM: helper | Python logical-maze dictionary lookup with wrapping and missing-maze default; no independently identified ROM callable.
def _logical_cell_type(state: GameState, col: int, row: int) -> int:
    data = getattr(state.maze, "data", None)
    if data is None:
        return int(MazeObjIds.TILE_FLOOR)
    return int(data.get((col & 0x1F, row & 0x1F), MazeObjIds.TILE_FLOOR))


# ROM: part game:0x5F5A0 | Extracted neighbor-wall refresh decision, expressed using logical types and Python destructible-stage state rather than a standalone ROM predicate.
def _wall_needs_refresh(
    state: GameState, slot: int, object_type: int,
) -> bool:
    """0x5EA2E -- refresh_tile_visual's wall probe, asked of the live record."""
    if not slot >> 5:                                       # 0x5EA32: the top row always is
        return object_type in _WALL_TYPES
    return (
        state.mobs.picture[slot] == 0x8000
        and state.mobs.obj_type(slot) != 0x3F
    )


# ROM: part game:0x5F2C0,game:0x5EAB8 | Shared extracted wall visibility gates, including the level sentinel; not the whole initialization pass or wall renderer.
def _wall_is_visible(state: GameState, object_type: int) -> bool:
    """Apply maze_init_walls/pf_wall_draw's two invisibility gates."""
    if state.levelnum_current == LEVEL_SENTINEL:
        return True
    if state.level_flags_2 & 0x80:
        return False
    return not (
        object_type in _TRAP_WALL_TYPES and state.level_flags & 0x80
    )


# ROM: part game:0x5EAB8 | Eight-neighbor connectivity-mask portion of the wall renderer; consumes the Python logical/live-MOB views.
def _wall_adjacency(state: GameState, slot: int) -> int:
    row, col = coords.unpack_slot(slot)
    return sum(
        bit for dx, dy, bit in _WALL_ADJ8
        if (
            (neighbor := coords.pack_slot(
                (row + dy) & 0x1F, (col + dx) & 0x1F,
            )) < FIRST_PLAYABLE_SLOT
            or (
                state.mobs.picture[neighbor] == 0x8000
                and _logical_cell_type(state, col + dx, row + dy) in _WALL_TYPES
            )
        )
    )


# ROM: part game:0x5E892,game:0x5EA66 | Floor-neighbor accumulation with an inlined connectability predicate; not a complete pf_floor_update or an exact standalone pf_is_connectable_floor_xy boundary.
def _floor_adjacency(state: GameState, slot: int) -> int:
    if state.playfield_wallpattern >= 11:
        return 0
    if state.level_flags_2 & 0x80 and state.levelnum_current != LEVEL_SENTINEL:   # 0x5E96C-0x5E97E
        return 0
    row, col = coords.unpack_slot(slot)
    return sum(
        bit for dx, dy, bit in _FLOOR_ADJ3
        if not (row + dy) & 0x1F                     # 0x5EA6A: row zero is always joined
        or (
            (object_type := _logical_cell_type(
                state, col + dx, row + dy,
            )) in _WALL_TYPES
            and _wall_is_visible(state, object_type)
            and not (
                object_type in _TRAP_WALL_TYPES
                and (
                    state.level_flags & 0x80
                    or state.level_flags_3 & 0x08
                )
            )
            and state.mobs.picture[
                coords.pack_slot((row + dy) & 0x1F, (col + dx) & 0x1F)
            ] == 0x8000
        )
    )


# ROM: direct game:0x5F024 | Center-only cyclic-wall connectivity, descriptor selection and stamp; uses gex descriptors and a logical shadow, with missing-data exits.
def write_cyclic_wall_descriptor(
    state: GameState, slot: int, object_type: int,
) -> None:
    """Center-only wall_place_playfield_update for cyclic wall types 7-9."""
    row, col = coords.unpack_slot(slot)
    maze = state.maze
    data = getattr(maze, "data", None)
    if data is not None:
        data[(col, row)] = int(object_type)
    if not _wall_is_visible(state, object_type):
        return
    adjacency = sum(
        bit for dx, dy, bit in _WALL_ADJ8
        if (
            (neighbor := coords.pack_slot(
                (row + dy) & 0x1F, (col + dx) & 0x1F,
            )) >= FIRST_PLAYABLE_SLOT
            and state.mobs.picture[neighbor] == 0x8000
            and state.mobs.obj_type(neighbor) in _TRAP_WALL_TYPES
        )
    )
    if maze is None:
        return
    try:
        stamp = wall_get_stamp(
            int(getattr(maze, "wallpattern", 0)), adjacency,
            int(getattr(maze, "wallcolor", 0)), _StateRandom(state),
        )
    except GexError:
        return
    write_tile_descriptor(state, slot, _descriptor_words(stamp, 7))


# ROM: part game:0x5E892 | A hub's beam-direction bits, which forcefield_segments_setup (0x53398) left in its state word: 1 down-end, 2 across-start, 4 down-start, 8 across-end.
def _forcefield_adjacency(state: GameState, slot: int) -> int:
    return state.mobs.state(slot) & 0x0F


# ROM: merged game:0x5E892,game:0x5EAB8 | Combines floor special-type dispatch and wall descriptor selection; returns cached/provider descriptors instead of implementing either complete VRAM-writing boundary.
def _descriptor_for_cell(
    state: GameState, slot: int, object_type: int,
) -> tuple[int, int, int, int]:
    slot &= 0x3FF
    object_type = int(object_type)
    if object_type == int(MazeObjIds.TILE_FLOOR):
        return _fresh_floor_descriptor(state, slot)
    if object_type in _SPECIAL_FLOORS:
        palette = 2 if object_type == int(MazeObjIds.TILE_STUN) else 1
        return _fresh_floor_descriptor(state, slot, palette=palette)
    if object_type == int(MazeObjIds.EXIT):
        return EXIT_SETTLED_DESC
    if object_type == int(MazeObjIds.EXITTO6):
        return EXITTO6_SETTLED_DESC
    if object_type == int(MazeObjIds.TRANSPORTER):
        return TRANSPORTER_DESC
    if object_type == int(MazeObjIds.WALL_DESTRUCTABLE):
        if not _wall_is_visible(state, object_type):
            return read_tile_descriptor(state, slot)
        # 0x5ED46 rolls the shrub variant before 0x5ED70 tests for this type, so
        # the roll is spent even though the destructible art has no variants.
        if state.playfield_wallpattern >= 7 and state.playfield_wallpattern != 11:
            state.getrandom(6)
        descriptor = state.playfield_destruct_catalog.get(
            _wall_adjacency(state, slot)
        )
        if descriptor is not None:
            return descriptor
        maze = state.maze
        if maze is None or not hasattr(maze, "wallpattern"):
            return read_tile_descriptor(state, slot)
        if maze is not None:
            try:
                stamp = wall_get_destructable_stamp(
                    int(getattr(maze, "wallpattern", 0)),
                    _wall_adjacency(state, slot),
                    int(getattr(maze, "wallcolor", 0)),
                    _StateRandom(state),
                )
            except GexError:
                return read_tile_descriptor(state, slot)
            return _descriptor_words(stamp, 7)
    if object_type in _WALL_TYPES:
        if not _wall_is_visible(state, object_type):
            return read_tile_descriptor(state, slot)
        descriptor = state.playfield_wall_catalog.get(
            _wall_adjacency(state, slot)
        )
        if descriptor is not None:
            return descriptor
        maze = state.maze
        if maze is None or not hasattr(maze, "wallpattern"):
            return read_tile_descriptor(state, slot)
        if maze is not None:
            try:
                stamp = wall_get_stamp(
                    int(getattr(maze, "wallpattern", 0)),
                    _wall_adjacency(state, slot),
                    int(getattr(maze, "wallcolor", 0)),
                    _StateRandom(state),
                )
            except GexError:
                return read_tile_descriptor(state, slot)
            return _descriptor_words(stamp, 7)
    if object_type == int(MazeObjIds.FORCEFIELDHUB):
        adjacency = _forcefield_adjacency(state, slot)
        descriptor = state.playfield_forcefield_catalog.get(
            adjacency
        )
        if descriptor is not None:
            return descriptor
        return _descriptor_words(ff_get_stamp(adjacency), 4)
    if object_type in _WALL_TYPES:
        return read_tile_descriptor(state, slot)
    return _fresh_floor_descriptor(state, slot)


# ROM: part game:0x5E892 | Per-cell fixed/special/ordinary-floor dispatch. Despite its docstring shorthand, these decisions belong to the floor renderer, not the 0x5EA00 iteration-only wrapper.
def _initial_floor_descriptor(
    state: GameState, slot: int, object_type: int,
) -> tuple[int, int, int, int]:
    """Make the one descriptor decision made by ``maze_floor_decor``.

    The ROM checks the four descriptor-owned object types before reaching its
    random-floor branch.  Everything else receives one floor draw here; walls
    are replaced by the separate wall pass afterwards.
    """
    object_type = int(object_type)
    if object_type in (
        int(MazeObjIds.EXIT),
        int(MazeObjIds.EXITTO6),
        int(MazeObjIds.TRANSPORTER),
        int(MazeObjIds.FORCEFIELDHUB),
    ):
        return _descriptor_for_cell(state, slot, object_type)
    if object_type in _SPECIAL_FLOORS:
        palette = 2 if object_type == int(MazeObjIds.TILE_STUN) else 1
        return _fresh_floor_descriptor(state, slot, palette=palette)
    return _fresh_floor_descriptor(state, slot)


# ROM: helper | Reconciles live MOB types with decoded Python terrain and consumed cyclic markers for initialization.
def _initial_object_type(
    state: GameState, maze: Maze, slot: int, col: int, row: int,
) -> int:
    """Read the post-setup MOB type, falling back to decoded floor-only data."""
    if state.mobs.picture[slot] or state.mobs.link[slot]:      # a wall that is out keeps its type
        return state.mobs.obj_type(slot)
    decoded = int(whatis(maze, col, row))
    if state.level_flags_3 & 0x08 and decoded in _TRAP_WALL_TYPES:   # maze_forcefield_setup took them (0x44C32)
        return int(MazeObjIds.TILE_FLOOR)
    return decoded


class _StateRandom:
    """gex stamp-provider adapter over the game's single live RNG stream."""

    # ROM: helper | Stores the state binding for the gex random-provider protocol.
    def __init__(self, state: GameState) -> None:
        self.state = state

    # ROM: helper | gex's intn protocol, delegating to the shared game RNG (GameRandom.getrandom, 0x5FC4E); not another RNG body.
    def intn(self, bound: int) -> int:
        return self.state.getrandom(bound)


# ROM: part game:0x5E892 | Extracted ordinary-floor random variant, adjacency and palette decision; adds Python descriptor caches and leaves stamping to the caller.
def _fresh_floor_descriptor(
    state: GameState, slot: int, *, palette: int | None = None,
) -> tuple[int, int, int, int]:
    """Draw the texture variant at the descriptor write point, as the ROM does."""
    variation = state.getrandom(4)
    adjacency = _floor_adjacency(state, slot)
    descriptor = state.playfield_floor_catalog.get((adjacency, variation))
    if descriptor is None:
        if not state.playfield_floor_catalog:
            descriptor = state.playfield_floor_descriptors[slot]
        else:
            maze = state.maze
            if maze is None:
                descriptor = state.playfield_floor_descriptors[slot]
            else:
                descriptor = _descriptor_words(
                    floor_get_stamp(
                        int(getattr(maze, "floorpattern", 0)),
                        adjacency + variation,
                        int(getattr(maze, "floorcolor", 0)),
                    ),
                    0,
                )
    if palette is None:
        palette = 3 if slot in state.playfield_forcefield_cells else 0
    descriptor = tuple(
        (word & 0x8FFF) | ((palette & 7) << 12) for word in descriptor
    )
    state.playfield_floor_descriptors[slot] = descriptor
    return descriptor


# ROM: helper | Converts a provider stamp object to four numeric descriptor words with a palette field.
def _descriptor_words(stamp, palette: int) -> tuple[int, int, int, int]:  # noqa: ANN001
    return tuple(
        (int(word) & 0x0FFF) | ((palette & 7) << 12)
        for word in stamp.numbers[:4]
    )


# ROM: helper | Converts provider color objects to 16-bit palette words.
def _palette_words(palette) -> list[int]:  # noqa: ANN001
    return [int(color.irgb) & 0xFFFF for color in palette]


# ROM: part game:0x43486 | Decoded-maze palette selection and shrub substitutions for the init_display palette path; the live color writer is delegated and the full display initializer is elsewhere.
def initialize_maze_color_ram(
    state: GameState, maze: Maze, *, floorcolor: int | None = None,
) -> None:
    """Run the palette half of init_display for a decoded maze."""
    from .subsystems.display import init_playfield_color_ram

    selected_floorcolor = maze.floorcolor if floorcolor is None else floorcolor
    palette7_substitutions: tuple[tuple[int, int], ...] = ()
    if maze.wallpattern >= 6:
        raw_special = (
            WALL_PALETTES[maze.wallcolor - 1]
            if maze.wallcolor else SHRUB_PALETTE_DEFAULT
        )
        first = 3 if maze.wallpattern >= 11 else 0
        floor_indices = SHRUB_FLOOR_COLOR_NUMS[maze.floorpattern][first:first + 3]
        palette7_substitutions = tuple(
            (13 + offset, FLOOR_PALETTES[selected_floorcolor][source].irgb)
            for offset, source in enumerate(floor_indices)
        )
    else:
        raw_special = WALL_PALETTES[maze.wallcolor]
    init_playfield_color_ram(
        state,
        _palette_words(FLOOR_PALETTES[selected_floorcolor]),
        _palette_words(raw_special),
        palette7_substitutions=palette7_substitutions,
    )


# ROM: merged game:0x5EA00,game:0x5F2C0 | Contains the separate full floor and wall initialization sweeps, plus Python catalog/cache construction; ordinary called palette/render helpers are not additional merged entries.
def initialize_playfield_ram(state: GameState, maze: Maze) -> None:
    """Commit one level's randomly selected 64x64 descriptor table.

    This is the gex-using level bridge corresponding to ``maze_floor_decor`` and
    the initial ``refresh_tile_visual`` sweep. Every random descriptor choice is
    drawn from ``state.getrandom`` at the point where its four words are written.
    """
    initialize_maze_color_ram(state, maze)

    state.playfield_ram[:] = [0] * len(state.playfield_ram)
    state.playfield_floor_descriptors[:] = [(0, 0, 0, 0)] * 1024
    state.playfield_floor_catalog.clear()
    state.playfield_wall_catalog.clear()
    state.playfield_destruct_catalog.clear()
    state.playfield_forcefield_catalog.clear()
    state.playfield_wallpattern = int(maze.wallpattern)
    state.playfield_forcefield_cells = set()
    for segment in state.forcefield_segment_table:
        hub = segment & 0x3FF
        row, col = coords.unpack_slot(hub)
        length = ((segment >> 10) & 0x0F) + 1
        horizontal = bool(segment & 0x8000)
        for distance in range(1, length):
            state.playfield_forcefield_cells.add(
                (row << 5) | ((col + distance) & 0x1F)
                if horizontal
                else (((row + distance) & 0x1F) << 5) | col
            )
    for adjacency in (0, 4, 8, 12, 16, 20, 24, 28):
        for variation in range(4):
            state.playfield_floor_catalog[(adjacency, variation)] = (
                _descriptor_words(
                    floor_get_stamp(
                        maze.floorpattern, adjacency + variation,
                        maze.floorcolor,
                    ),
                    0,
                )
            )

    if maze.wallpattern in (0, 1, 2, 3, 4, 5, 6, 11):
        for adjacency in range(256):
            state.playfield_wall_catalog[adjacency] = _descriptor_words(
                wall_get_stamp(
                    maze.wallpattern, adjacency, maze.wallcolor,
                    SeededRandom(5),
                ),
                7,
            )
    for adjacency in range(256):
        state.playfield_destruct_catalog[adjacency] = _descriptor_words(
            wall_get_destructable_stamp(
                maze.wallpattern, adjacency, maze.wallcolor, SeededRandom(5),
            ),
            7,
        )
    for adjacency in range(16):
        state.playfield_forcefield_catalog[adjacency] = _descriptor_words(
            ff_get_stamp(adjacency), 4,
        )

    # maze_floor_decor calls pf_floor_update once per cell. Fixed descriptor
    # types return before the RNG branch; ordinary floors and object underlays
    # draw exactly one variation. Wall graphics are a later, separate pass.
    for col in range(32):
        for row in range(32):
            slot = coords.pack_slot(row, col)
            obj = _initial_object_type(state, maze, slot, col, row)
            descriptor = _initial_floor_descriptor(state, slot, obj)
            write_tile_descriptor(state, slot, descriptor)

    # maze_init_walls owns wall descriptor selection and its pattern-specific
    # random draws. No floor decision is repeated in this pass.
    for row in range(32):
        for col in range(32):
            slot = coords.pack_slot(row, col)
            obj = _initial_object_type(state, maze, slot, col, row)
            if obj in _WALL_TYPES and _wall_is_visible(state, obj):
                descriptor = _descriptor_for_cell(state, slot, obj)
                write_tile_descriptor(state, slot, descriptor)


# ---------------------------------------------------------------------------
# Level -> maze selection -- the opening act only (see "Scope note" above)
# ---------------------------------------------------------------------------

# ROM: helper | Python query exposing only the fixed opening-level rule; returns None beyond level five and is not find_maze or the cabinet rotation routine.
def maze_for_level(level_number: int) -> int | None:
    """The one *fixed* level -> maze rule: levels 1-5 always play mazes 0-4,
    in that order (doc/06 section 3.1; ``book/09_mazes_and_slapstic.md``).
    Returns ``None`` for any other level number -- from level 6 on,
    the maze number is cabinet-rotation state, not a function of the level
    number alone (see module docstring "Scope note").
    """
    if 1 <= level_number <= 5:
        return level_number - 1
    return None


# ---------------------------------------------------------------------------
# Level-flag mirroring (maze_place_object 0x45E9A-0x45FD0)
# ---------------------------------------------------------------------------
#
# Two of the level-flags longword's bits flip the whole maze as it is placed,
# and they are exactly the two bits ``maze_load_pickup_config`` re-randomizes
# on every level (doc/04 sec 5.5: "LFLAG1 bits 2-3 (long bits 26-27) are XOR'd
# with getrandom(4) every level"). That is why the same maze number never
# quite plays the same way twice, and why ``doc/07_function_index.md``'s
# ``maze_tile_write_at`` entry speaks of "the level_flags (0x90491C) mirror
# bits" without naming them: verified by disassembly at ROM 0x45E9E-0x45FBC
# and 0x45F42-0x45FBC, bit 26 mirrors horizontally and bit 27 vertically.
#
# gex names the same two bits ``LFLAG1_ODDANGLE_DEMONS`` / ``_LOBBERS`` and
# doc/05 sec 3.12 lists them the same way; the odd-angle override table
# (0x40E02) covers ghosts/grunts/sorcerers/aux-grunts/Death, not demons and
# lobbers, so the placement use is the one with evidence behind it. Named
# here for what the code does with them, cross-referenced rather than
# renamed in gex.

MIRROR_H_FLAG = 1 << 26   # LFLAG1 bit 2
MIRROR_V_FLAG = 1 << 27   # LFLAG1 bit 3

#: ``levelnum_current`` sentinel (0x270F) used by the secret/treasure rooms:
#: with it set, placement is never mirrored and the flags are never
#: randomized (ROM 0x45FC4-0x45FCC, 0x4374C).
LEVEL_SENTINEL = 9999


# ROM: helper | Reassembles four Python state bytes into the ROM-shaped flags longword; 0x90491C is RAM, not an entry.
def level_flags_long(state: GameState) -> int:
    """The four level-flags bytes as the one longword at 0x90491C."""
    return _join_flags(
        state.level_flags, state.level_flags_2, state.level_flags_3, state.level_flags_4
    )


# ROM: part game:0x45E40 | Extracted placement mirror block at 0x45F3E-0x45FD0, including wrap and sentinel gates; those interior addresses are not callable entries.
def mirror_slot(state: GameState, slot: int) -> int:
    """Apply the level's mirror flags to a packed slot (ROM 0x45F3E-0x45FD0).

    Horizontal first, then vertical -- the ROM's order, though each preserves
    the other's axis so it does not matter:

      * horizontal: ``col -> (base - col) & 0x1F`` with ``base`` 0x1F when
        LFLAG4 WrapH is set and 0x20 otherwise, so a wrapping level mirrors
        about the seam and a non-wrapping one keeps column 0 (its border wall)
        in place;
      * vertical: ``row -> 32 - row``, which is why row 0 -- the reserved
        block the decoder never emits -- has no mirror image.

    Slots below ``FIRST_PLAYABLE_SLOT`` (the row-0 wall fill) and the
    ``levelnum_current == 9999`` sentinel bypass mirroring entirely
    (0x45FBC-0x45FCC).
    """
    if slot < FIRST_PLAYABLE_SLOT or state.levelnum_current == LEVEL_SENTINEL:
        return slot
    return _mirror_by_flags(state, slot)


# ROM: part game:0x45E40 | The mirror arithmetic itself, as 0x45E9A-0x45F14 and 0x45F3E-0x45FB8 both write it.
def _mirror_by_flags(state: GameState, slot: int) -> int:
    """``slot`` mirrored by the level's flags alone, with neither of ``mirror_slot``'s bypasses."""
    flags = level_flags_long(state)
    if flags & MIRROR_H_FLAG:
        base = 0x1F if state.level_flags_4 & LFLAG4_WRAP_H else 0x20
        slot = (slot & 0x3E0) | ((base - slot) & 0x1F)
    if flags & MIRROR_V_FLAG:
        slot = (slot & 0x1F) + (0x400 - (slot & 0x3E0))
    return slot


# ROM: part game:0x45E40 | Placement mirroring and dragon-anchor correction extracted from the object-placement body.
def _placement_slot(state: GameState, slot: int, object_type: int) -> int:
    """Mirror one placement and correct a dragon's 2x2 anchor."""
    slot = mirror_slot(state, slot)
    if object_type != int(MazeObjIds.MONST_DRAGON):
        return slot
    flags = level_flags_long(state)
    if flags & MIRROR_H_FLAG:
        slot = (slot & 0x3E0) | ((slot - 1) & 0x1F)
    if flags & MIRROR_V_FLAG:
        slot = (slot + 0x20) & 0x3FF
    return slot


# ROM: adapter game:0x4631C | Mirrored Python terrain view substitutes for mirrored decode-time tile writes; does not implement maze_tile_write_at's upward span walk or complete marker/MOB behavior.
def mirror_maze(state: GameState, maze: Maze) -> Maze:
    """A copy of ``maze`` with ``data`` moved through ``mirror_slot``.

    ``maze_place_object`` mirrors each cell as it places it, so the MobTable
    is already correct without this. The *terrain* is a second consumer:
    ``render/playfield.py`` builds its tile image straight from
    ``state.maze.data``, and the original mirrors that too (the same flags are
    applied by ``maze_tile_write``/``maze_tile_write_at`` inside
    ``maze_decode``, ``doc/07_function_index.md`` 0x4631C). Storing the
    mirrored view keeps the drawn walls and the walls you collide with the
    same walls.
    """
    mirrored = {}
    for (col, row), object_type in maze.data.items():
        slot = _placement_slot(
            state, coords.pack_slot(row, col), int(object_type),
        )
        new_row, new_col = coords.unpack_slot(slot)
        mirrored[(new_col, new_row)] = object_type
    return replace(maze, data=mirrored)


# ---------------------------------------------------------------------------
# maze_place_object (0x45E40) and MobTable population
# ---------------------------------------------------------------------------
#
# The dispatcher splits its 64 object types three ways (doc/04 sec 5.4,
# verified at ROM 0x45FD2-0x4610A):
#
#   * solid-wall markers write ``mob_picture`` 0x8000 straight into the five
#     arrays -- no ``mob_create``, and so never a member of the depth chain;
#   * tile markers do the same with 0x8001;
#   * everything else is a real sprite built by ``mob_create`` from the master
#     parameter tables.

#: Types whose marker word is 0x8000 (ROM 0x45FD2-0x4600E). Forcefield hubs
#: are solid endpoints; contact damage comes from the beam segment cells between
#: hubs, not by walking through a hub.
_SOLID_WALL_MARKERS = frozenset((
    int(MazeObjIds.WALL_REGULAR),
    int(MazeObjIds.WALL_SECRET),
    int(MazeObjIds.WALL_DESTRUCTABLE),
    int(MazeObjIds.WALL_RANDOM),
    int(MazeObjIds.WALL_TRAPCYC1),
    int(MazeObjIds.WALL_TRAPCYC2),
    int(MazeObjIds.WALL_TRAPCYC3),
    int(MazeObjIds.FORCEFIELDHUB),
))

#: Types whose marker word is 0x8001 (ROM 0x460B8-0x46100) -- floor-level
#: things drawn by the playfield layer or by their own animated MOB in a fixed
#: slot, never by a base sprite. Marker records never enter the MOB depth chain,
#: so the sprite renderer does not see these words.
_TILE_MARKERS = frozenset((
    int(MazeObjIds.TILE_STUN),
    int(MazeObjIds.TILE_TRAP1),
    int(MazeObjIds.TILE_TRAP2),
    int(MazeObjIds.TILE_TRAP3),
    int(MazeObjIds.EXIT),
    int(MazeObjIds.EXITTO6),
    int(MazeObjIds.TRANSPORTER),
))

#: Every type the ROM stamps as a marker. Their
#: ``mazeobj_hpos_correction_tbl`` entries are dead data (the marker branch
#: uses a fixed word instead), which matters because entry 0x3F holds 8000 --
#: 62 px of "correction" that would fling the hub across the maze.
_ROM_MARKER_TYPES = _SOLID_WALL_MARKERS | _TILE_MARKERS

#: The solid-wall marker word (doc/04 sec 5.4; ``player_movement._slot_is_blocking``).
WALL_MARKER_PICTURE = 0x8000
#: Floor/animated marker word (ROM 0x460B8-0x46100).
TILE_MARKER_PICTURE = 0x8001
#: A destructible wall's marker during floor and wall drawing on these patterns (0x4603A).
LATE_WALL_MARKER_PICTURE = 0x8003
_LATE_WALL_PATTERNS = (6, 11)

# ``getrandom(3)`` picks the invulnerable-food picture from a three-word ROM
# table at 0x58F20 (doc/04 sec 5.4; ROM 0x46150-0x46168). Read through gex's
# generic code-ROM reader and cached, like the level-flags table below --
# never transcribed by hand.
_FOOD_INVULN_PICTURES_COUNT = 3

# challenge_target_object_types, ROM 0x57056 -- one generator type selected by
# each challenge code 0x50-0x5D. maze_new_level_setup 0x43C20-0x43D10 turns
# every matching generator into an exit and removes the other eligible ones.
_CHALLENGE_TARGET_OBJECT_TYPES = (
    0x2C, 0x2A, 0x2A, 0x29, 0x2D, 0x28, 0x2B,
    0x2D, 0x28, 0x2C, 0x29, 0x2A, 0x2A, 0x2B,
)
_CHALLENGE_FIRST = 0x50
_CHALLENGE_LAST = 0x5D
_SECRET_MAZE_FIRST = 0x73
_CHALLENGE_MONSTER_FIRST = 0x13
_CHALLENGE_MONSTER_LAST = 0x18
_CHALLENGE_GENERATOR_FIRST = 0x28
_CHALLENGE_GENERATOR_LAST = 0x2D
_CHALLENGE_HIDDEN_POTION_BASE = 0xA728
_LFLAG4_TRAPS_RANDOM = 0x08
_LFLAG3_WALLS_DELETABLE1 = 0x10
_LFLAG3_WALLS_DELETABLE2 = 0x20
_TRAP_TYPE_FIRST = int(MazeObjIds.TILE_TRAP1)
_TRAP_TYPE_COUNT = 3
_ADAPTIVE_FOOD_PICTURE = 0x277B


# ROM: part game:0x45E40 | Extracted early-level dragon suppression gate at 0x45E6A-0x45E8A.
def _dragon_suppressed(state: GameState, object_type: int) -> bool:
    """Dragons never spawn from maze data before level 12 of a normal game.

    ROM 0x45E6A-0x45E8A: type 0x3C with ``game_mode == 0``,
    ``levelnum_current < 12`` and the level not the 9999 sentinel is written
    as empty -- ``maze_place_object`` returns ``start_slot + count`` without
    touching a single array.
    """
    return (
        object_type == MazeObjIds.MONST_DRAGON
        and state.game_mode == GameMode.NORMAL
        and state.levelnum_current < 12
        and state.levelnum_current != LEVEL_SENTINEL
    )


# ROM: direct game:0x45E40 | Consecutive-placement boundary and unmirrored cursor return; mirror, marker, geometry and generic-construction bodies are split into helpers.
def maze_place_object(state: GameState, start_slot: int, object_type: int, count: int) -> int:
    """``maze_place_object`` (0x45E40): create ``count`` MOBs of
    ``object_type`` at consecutive slots starting at ``start_slot``,
    returning the next slot (doc/04 section 5.4;
    ``doc/generated/maze_contracts.csv`` row for 0x45E40: "uint16 next slot
    in D0.l"). The original returns this in D0.l; here it is a normal
    Python return.

    Two whole-call escapes come first (ROM 0x45E64-0x45E96): ``TILE_FLOOR``
    places nothing, and a suppressed dragon places nothing -- both still
    return ``start_slot + count``, so a decoder run keeps its cursor.

    Each slot is then run through ``mirror_slot`` before anything is written.
    The returned cursor is always the *unmirrored* one, which is what makes
    the mirror invisible to callers.

    Used both for individual decoded tokens (``count`` always 1 -- gex's
    decoder has already expanded runs into individual cells, see
    ``place_decoded_objects``) and, critically, for ``maze_setupnew``'s
    row-0 fill (``load_level`` below calls this with
    ``count=FIRST_PLAYABLE_SLOT`` to stamp slots 0-31 as solid walls).
    """
    object_type = int(object_type)
    if object_type == MazeObjIds.TILE_FLOOR or _dragon_suppressed(state, object_type):
        return start_slot + count

    # 0x45E9A-0x45F34: before its loop the ROM mirrors the first cell by the flags alone and
    # reads that cell's type. A dragon's record standing there is kept: the run starts a cell
    # on, one shorter, and returns the same cursor.
    first = start_slot
    if low_ram.rom_object_type(state, _mirror_by_flags(state, start_slot)) == int(MazeObjIds.MONST_DRAGON):
        first += 1
    for slot in range(first, start_slot + count):
        _place_one(state, _placement_slot(state, slot, object_type), object_type)
    return start_slot + count


# ROM: part game:0x45E40 | Single-cell marker-versus-sprite dispatcher after mirroring; reused by replacement callers, not a separate mob_place_tile implementation.
def _place_one(state: GameState, slot: int, object_type: int) -> None:
    """Write one object at an already-mirrored slot."""
    if object_type in _SOLID_WALL_MARKERS:
        _write_marker(state, slot, object_type, WALL_MARKER_PICTURE)
    elif object_type in _TILE_MARKERS:
        _write_marker(state, slot, object_type, TILE_MARKER_PICTURE)
    else:
        _create_generic(state, slot, object_type)


# ROM: direct game:0x42E9A | Random starting cell, deterministic empty-cell walk and pickup creation, including the hidden-potion picture draw.
def maze_randomplace(state: GameState, object_type: int) -> int:
    """0x42E9A -- place one pickup in the ROM's deterministic empty-cell walk."""
    object_type = int(object_type)
    slot = state.getrandom(0x3E0) + FIRST_PLAYABLE_SLOT
    while slot < FIRST_PLAYABLE_SLOT or state.mobs.picture[slot]:
        slot = (slot + 0x51) & 0x3FF
    picture = placement_base_picture(object_type)
    if object_type == int(MazeObjIds.HIDDENPOT):
        picture = 0xA728 + (state.getrandom(6) << 2)
    hpos, vpos = placement_geometry(object_type, slot)
    state.mobs.create(slot, picture, hpos, vpos, object_type, 0)
    return slot


# ROM: part game:0x43F68 | Deferred thief/mugger loot arm at 0x44166-0x441A6; returned slot list is a Python diagnostic addition.
def place_deferred_thief_pickups(state: GameState) -> list[int]:
    """0x44166-0x441A6 -- restore loot carried off on the previous level."""
    placed: list[int] = []
    if state.mazenum_current >= 0x73:
        return placed
    state.special_bonus_score = 100
    if state.mugger_item_nextlevel:
        placed.append(maze_randomplace(state, MazeObjIds.FOOD_INVULN))
    if state.thief_item_nextlevel != 0x7D30:
        state.special_bonus_score = state.thief_item_nextlevel >> 6
        placed.append(maze_randomplace(
            state, state.thief_item_nextlevel & 0x3F,
        ))
    return placed


# ROM: part game:0x43D8C | Positive-count food-removal mode only, retaining the monotonic selection cursor; the exit and player-start modes have different Python owners.
def _remove_random_food(state: GameState, count: int) -> list[int]:
    """maze_scan_objects(count), 0x43D8C -- remove up to count food MOBs."""
    removed: list[int] = []
    food_types = {
        int(MazeObjIds.FOOD_DESTRUCTABLE),
        int(MazeObjIds.FOOD_INVULN),
    }
    foods = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.picture))
        if state.mobs.obj_type(slot) in food_types
    ]
    count = min(max(0, count), len(foods))
    remaining_ahead = len(foods)
    cursor = 0
    while count:
        choice_window = remaining_ahead // count
        choice = state.getrandom(choice_window)
        selected = cursor + choice
        slot = foods[selected]
        state.mobs.unlink_and_clear(slot)
        removed.append(slot)
        # maze_scan_objects keeps its A2 sweep pointer after the selected food.
        # Foods passed over cannot be selected by a later iteration.
        remaining_ahead -= choice + 1
        cursor = selected + 1
        count -= 1
    return removed


# ROM: direct game:0x43F68 | Random pickup orchestration, difficulty and spawn-bonus adjustments; deferred loot is an extracted arm and the returned list is a Python addition.
def maze_addrandompickups(
    state: GameState, enable_random_pickups: bool,
) -> list[int]:
    """0x43F68 -- add/remove the level's complete random pickup set."""
    if state.mazenum_current >= 0x73:
        return []

    placed: list[int] = []

    # The guaranteed hidden-potion cadence begins at level 6 and reloads its
    # next-level countdown to three after placement.
    if state.level_next_potion == 0 and state.levelnum_current >= 6:
        placed.append(maze_randomplace(state, MazeObjIds.HIDDENPOT))
        state.level_next_potion = 3

    pickup_delta = state.level_flags_3 & 0x07
    active = max(0, min(int(state.level_players_active), 4))
    difficulty = (state.game_settings & 0xE0) >> 5
    character_index = 1

    if state.mazenum_current < 0x68 and enable_random_pickups:
        if active == 1:
            player_index = next(
                (
                    index for index in range(len(state.players) - 1, -1, -1)
                    if state.players[index].mob_slot
                ),
                0,
            )
            character_index = int(state.players[player_index].character) & 0x03

            if character_index == 2:  # Wizard
                draw = state.getrandom(4)
                if difficulty > 4:
                    pickup_delta -= 2 if draw <= 8 - difficulty else 3
                else:
                    pickup_delta -= 1 if draw <= 4 - difficulty else 2
            elif character_index == 0:  # Warrior
                draw = state.getrandom(4)
                if difficulty >= 4:
                    pickup_delta -= 1 if draw <= 7 - difficulty else 2
                elif draw > 3 - difficulty:
                    pickup_delta -= 1
            elif character_index == 3 and difficulty >= 4:  # Elf
                if state.getrandom(4) > 6 - difficulty:
                    pickup_delta -= 1
        else:
            character_index = 1
            if active == 2:
                if state.getrandom(4) > 7 - difficulty:
                    pickup_delta -= 1
            elif active == 3:
                pickup_delta += 1
            elif active == 4:
                pickup_delta += 2

        class_bonus = (3, 0, 4, 0)[character_index]
        spawn_bonus = state.monster_spawn_probability_bonus & 0xFF
        if spawn_bonus & 0x80:
            spawn_bonus -= 0x100
        excess = spawn_bonus - class_bonus
        if excess > 0:
            pickup_delta -= excess >> 2
            if state.getrandom(4) < (excess & 3):
                pickup_delta -= 1

    if pickup_delta < 0:
        _remove_random_food(state, -pickup_delta)
    else:
        for _ in range(pickup_delta):
            placed.append(maze_randomplace(state, MazeObjIds.FOOD_DESTRUCTABLE))

    placed.extend(place_deferred_thief_pickups(state))

    # From level 3 onward, a pair of independent draws can add one authored
    # special pickup. The second draw selects slow food versus a potion.
    if state.levelnum_current >= 3 and state.getrandom(0x40) < 0x18:
        if state.getrandom(0x40) < 0x20:
            slot = maze_randomplace(state, MazeObjIds.POT_DESTRUCTABLE)
            state.mobs.picture[slot] = 0x20FC
        else:
            slot = maze_randomplace(state, MazeObjIds.FOOD_DESTRUCTABLE)
            state.mobs.picture[slot] = 0x25ED
        placed.append(slot)

    return placed


# ROM: part game:0x45E40 | Marker-array writes from 0x46012-0x46100, with shared Python unlink safety for replacement callers; not mob_create.
def _write_marker(state: GameState, slot: int, object_type: int, picture: int) -> None:
    """Stamp a marker straight into the five arrays (ROM 0x46012-0x460B4).

    No ``mob_create``, so no depth-chain membership: walls and floor markers
    are drawn by the playfield layer, and a maze's several hundred of them
    would otherwise swamp the one list every per-frame chain walk traverses.
    Any previous occupant is unlinked first, exactly as
    ``mob_place_tile`` (0x5F310) does.
    """
    mobs = state.mobs
    mobs.unlink(slot)
    x, y = coords.slot_to_pixels(slot)
    mobs.picture[slot] = picture
    mobs.hpos[slot] = coords.encode_hpos(x)
    mobs.vpos[slot] = coords.encode_vpos_at_y(y)
    mobs.set_obj_type(slot, object_type)
    mobs.set_state(slot, 0)


# ROM: part game:0x45E40 | Object picture selection, including the invulnerable-food draw at 0x46150; table addresses are data and missing-ROM fallback is Python policy.
def placement_picture(state: GameState, object_type: int) -> int:
    """The ``mob_picture`` a decoded object of ``object_type`` is created with.

    From the master ``mazeobj_base_picture_tbl`` (0x5868C, doc/05 §5.2) via
    gex's ``objparams.base_picture``, except for invulnerable food, whose
    picture is one of three drawn with ``getrandom(3)`` (ROM 0x46150).

    ``PICTURE_MARKER`` (0x8001) entries reaching here belong to types the ROM
    would have stamped as markers; they are left at picture 0 for the reason
    given on ``_TILE_MARKERS``.
    """
    if object_type == MazeObjIds.FOOD_INVULN:
        # The draw happens even when the table cannot be read, so the shared
        # RNG stream stays in step with the real game either way (PLAN.md's
        # "route randomness through state.getrandom()" rule).
        variant = state.getrandom(_FOOD_INVULN_PICTURES_COUNT)
        try:
            return _food_invuln_pictures_read()[variant]
        except GexError:
            return base_picture(object_type)

    pic = base_picture(object_type)
    return 0 if pic == PICTURE_MARKER else pic


# ROM: helper | Thin accessor for literal object-picture table data without placement RNG; no separately identified ROM routine.
def placement_base_picture(object_type: int) -> int:
    """The literal mazeobj_base_picture_tbl entry, without placement RNG."""
    return base_picture(object_type)


# ROM: part game:0x45E40 | Native H/V construction and per-type corrections from 0x4617C-0x461CC; returns Python words rather than writing a complete object.
def placement_geometry(object_type: int, slot: int) -> tuple[int, int]:
    """``(hpos, vpos)`` words for a decoded object -- ROM 0x4617C-0x461CC.

    Three of the four master parameter tables meet here:

      * ``mazeobj_hsize_tier_tbl`` (0x5864C) is the low nibble OR'd into hpos.
        doc/08 corrects its name: that nibble is the **MOB palette number**,
        and for a monster it is simultaneously its health tier -- which is why
        ``shots``, ``monsters`` and ``potions`` all read the hpos nibble as
        remaining health. Placing monsters without it left every maze-placed
        creature at tier 0.
      * ``mazeobj_vpos_offset_tbl`` (0x5860C) is the packed size: bits 5-3
        width-1, bits 2-0 height-1. Monsters are 3x3 tiles, pickups 2x2, the
        dragon 4x4.
      * ``mazeobj_hpos_correction_tbl`` (0x5858C) centers a sprite wider than
        its cell. Its entries are native hpos field units -- the same units
        gauntpy stores -- so a correction is subtracted from the word
        directly; the one value that occurs, 512, is 4 px, exactly half the
        overhang of a 24 px sprite in a 16 px cell. Marker types skip it: the
        ROM's marker branch uses a fixed word instead, so their table entries
        are dead data.

    Vertically the ROM stores ``(31 - row) * 16`` px with no per-type addend at
    all -- its V field counts up from the playfield floor, which makes the
    stored value the cell's *bottom* edge, and gauntpy stores exactly that
    word. Whether a taller sprite then hangs upward from that edge is the
    display hardware's business, and ``coords.sprite_top_y`` is where the
    renderer settles it. Only the packed size travels from
    ``mazeobj_vpos_offset_tbl``; its position bits are zero for every one of
    the 64 types, so nothing is being dropped.
    """
    size = vpos_offset(object_type) & 0x3F
    width = ((size >> 3) & 0x07) + 1
    height = (size & 0x07) + 1

    x, y = coords.slot_to_pixels(slot)
    hpos = coords.encode_hpos(x, hsize_tier(object_type) & 0x0F)
    if object_type not in _ROM_MARKER_TYPES:
        hpos = (hpos - hpos_correction(object_type)) & 0xFFFF

    return hpos, coords.encode_vpos_at_y(y, width, height)


# ROM: merged game:0x45E40,game:0x462AE | Generic placement arm plus inlined dragon-footprint reservation writes; mob_create and dragon_setup_segments remain ordinary callees, not this function's entries.
def _create_generic(state: GameState, slot: int, object_type: int) -> None:
    """``mob_create`` one decoded object: picture, geometry, type (ROM 0x46260).

    Slot 0 is never linked into the depth chain: ``constants.NULL_SLOT`` is
    0, the chain's own terminator/"empty" sentinel (``mob.py``'s
    ``depth_list_head`` and every ``next``/``prev`` pointer use 0 to mean
    "nothing here"), so inserting a real record *at* slot 0 makes the chain
    unable to tell "list is empty" from "slot 0 is the head" and corrupts
    traversal. Slot 0 is inside the row-0 wall fill, which the original
    stamps as a marker anyway, so nothing reaches here with slot 0 in
    practice -- the guard is belt and braces.

    Dragons also reserve the other three cells of their 2x2 footprint exactly
    as 0x46206-0x4625C does before creating the primary record.
    """
    hpos, vpos = placement_geometry(object_type, slot)
    picture = placement_picture(state, object_type)
    # objects.c seeds ordinary monsters with direction 4 (down).
    mob_state = 4 if (
        int(MazeObjIds.MONST_GHOST)
        <= object_type
        <= int(MazeObjIds.MONST_IT)
    ) else 0
    if (object_type == int(MazeObjIds.MONST_SUPERSORC)
            and state.levelnum_current != LEVEL_SENTINEL
            and state.game_mode != int(GameMode.LEGEND)):
        hpos |= 0x10
        picture = 0x1709
    if object_type == int(MazeObjIds.MONST_DRAGON):
        row = slot & 0x3E0
        right = row | ((slot + 1) & 0x1F)
        for reserved in ((slot - 0x20) & 0x3FF, right,
                         (right - 0x20) & 0x3FF):
            state.mobs.unlink_and_clear(reserved)
            x, y = coords.slot_to_pixels(reserved)
            state.mobs.picture[reserved] = 0x8002
            state.mobs.hpos[reserved] = coords.encode_hpos(x)
            state.mobs.vpos[reserved] = coords.encode_vpos_at_y(y, 2, 2)
            state.mobs.set_obj_type(reserved, object_type)
            state.mobs.set_state(reserved, 0)
    state.mobs.create(
        slot,
        picture,
        hpos=hpos,
        vpos=vpos,
        obj_type=object_type,
        state=mob_state,
        link_into_chain=slot != 0,
    )
    if object_type == int(MazeObjIds.MONST_DRAGON):
        from .subsystems.dragon import dragon_setup_segments

        dragon_setup_segments(state, slot)


# ROM: part game:0x438AE | Secret-maze actor replacement and generated-exit arm at 0x43C20-0x43D10.
def _prepare_secret_challenge(state: GameState) -> None:
    """0x43C20-0x43D10 -- replace secret-maze actors and create its exits."""
    if state.mazenum_current < _SECRET_MAZE_FIRST:
        return
    task = int(state.secret_trick_id)
    if not _CHALLENGE_FIRST <= task <= _CHALLENGE_LAST:
        return

    target_type = _CHALLENGE_TARGET_OBJECT_TYPES[task - _CHALLENGE_FIRST]
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        object_type = state.mobs.obj_type(slot)
        if _CHALLENGE_MONSTER_FIRST <= object_type <= _CHALLENGE_MONSTER_LAST:
            picture = (
                _CHALLENGE_HIDDEN_POTION_BASE
                + (object_type - _CHALLENGE_MONSTER_FIRST) * 4
            )
            state.mobs.unlink_and_clear(slot)
            hpos, vpos = placement_geometry(int(MazeObjIds.HIDDENPOT), slot)
            state.mobs.create(
                slot, picture, hpos, vpos, int(MazeObjIds.HIDDENPOT), 0,
            )
            # 0x43CDA is only mob_create: the floor under the record stays as drawn.
            set_cell_type(state, slot, int(MazeObjIds.HIDDENPOT))
            continue
        if not _CHALLENGE_GENERATOR_FIRST <= object_type <= _CHALLENGE_GENERATOR_LAST:
            continue

        from .playfield import pf_replace

        pf_replace(                                    # 0x43CE6-0x43D08
            state, slot,
            int(MazeObjIds.EXIT) if object_type == target_type else int(MazeObjIds.TILE_FLOOR),
        )


# ROM: part game:0x438AE | Trap-identity rotation block at 0x439B0-0x43A8E, with Python logical-maze synchronization.
def _randomize_trap_types(state: GameState) -> None:
    """0x439B0-0x43A8E -- rotate type-10/11/12 trap identities together."""
    if not state.level_flags_4 & _LFLAG4_TRAPS_RANDOM:
        return
    rotation = state.getrandom(_TRAP_TYPE_COUNT)
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        object_type = state.mobs.obj_type(slot)
        if not _TRAP_TYPE_FIRST <= object_type < _TRAP_TYPE_FIRST + _TRAP_TYPE_COUNT:
            continue
        randomized = _TRAP_TYPE_FIRST + (
            object_type - _TRAP_TYPE_FIRST + rotation
        ) % _TRAP_TYPE_COUNT
        state.mobs.set_obj_type(slot, randomized)
        data = getattr(state.maze, "data", None)
        if data is not None:
            row, col = coords.unpack_slot(slot)
            data[(col, row)] = randomized


# ROM: part game:0x438AE | Authored-food selection and adaptive-food conversion at 0x43AF0-0x43B5A.
def _mark_adaptive_food(state: GameState) -> None:
    """0x43AF0-0x43B5A -- choose one authored food for adaptive healing."""
    if state.mazenum_current >= _SECRET_MAZE_FIRST or state.levelnum_current <= 6:
        return
    food_types = {
        int(MazeObjIds.FOOD_DESTRUCTABLE),
        int(MazeObjIds.FOOD_INVULN),
    }
    foods = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) in food_types
    ]
    if not foods:
        return
    slot = foods[state.getrandom(len(foods))]
    state.mobs.picture[slot] = _ADAPTIVE_FOOD_PICTURE
    state.mobs.set_obj_type(slot, int(MazeObjIds.FOOD_DESTRUCTABLE))
    data = getattr(state.maze, "data", None)
    if data is not None:
        row, col = coords.unpack_slot(slot)
        data[(col, row)] = int(MazeObjIds.FOOD_DESTRUCTABLE)


# ROM: direct game:0x5E7A6 | Trap-trigger and matching wall-family removal with TrapsLocal visibility gate; Python bool corresponds to the wall-family result.
def maze_place_object_types(state: GameState, trap_type: int) -> bool:
    """0x5E7A6 -- replace one trap trigger and its matching wall group."""
    wall_type = trap_type - 3
    found_wall = False
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        object_type = state.mobs.obj_type(slot)
        if object_type not in (wall_type, trap_type):
            continue
        # 0x5E7DA: a wall anywhere counts, though the gate below may leave it standing.
        found_wall |= object_type == wall_type
        if state.level_flags_4 & LFLAG4_TRAPS_LOCAL:
            from .subsystems.dragon import tile_near_screen_test

            if not tile_near_screen_test(state, slot):
                continue
        # 0x5E7A6 floors the cell through pf_replace: a wall is a marker (0x5F37E), which keeps its
        # H, V and state words; a real record is removed (0x5F36C).
        if state.mobs.picture[slot] in (0x8000, 0x8001):
            state.mobs.clear_marker(slot)
        else:
            state.mobs.unlink_and_clear(slot)
        clear_cell_descriptor(state, slot)
    return found_wall


# ROM: part game:0x438AE | Flag-selected one/two trap-wall-group deletion block at 0x43BA0-0x43C1A; called replacement routines are not merged bodies.
def _remove_deletable_trap_walls(state: GameState) -> None:
    """0x43BA0-0x43C1A -- remove one or two randomly selected trap-wall groups."""
    if state.level_flags_3 & _LFLAG3_WALLS_DELETABLE1:
        maze_place_object_types(
            state, _TRAP_TYPE_FIRST + state.getrandom(_TRAP_TYPE_COUNT),
        )
    if state.level_flags_3 & _LFLAG3_WALLS_DELETABLE2:
        group = state.getrandom(_TRAP_TYPE_COUNT)
        maze_place_object_types(state, _TRAP_TYPE_FIRST + group)
        maze_place_object_types(
            state, _TRAP_TYPE_FIRST + ((group + 1) % _TRAP_TYPE_COUNT),
        )


# ROM: part game:0x438AE | Orchestrates extracted trap, random-wall and adaptive-food setup; only the shared post-playfield portion of maze_new_level_setup.
def postdecode_level_setup(state: GameState) -> None:
    """Apply the shared post-playfield portion of maze_new_level_setup."""
    _randomize_trap_types(state)
    from .subsystems.maze_objects import setup_random_walls

    setup_random_walls(state)
    _mark_adaptive_food(state)


# ROM: adapter game:0x4C1BC | Replays an already-decoded Python cell dictionary in slot order and excludes row zero; it is the decoder-to-placement bridge, not the ROM compressed-token decoder.
def place_decoded_objects(state: GameState, maze: Maze) -> None:
    """Populate ``MobTable`` from gex's decoded ``Maze.data``: slot number
    is the packed cell address, so placement is arithmetic, not a search
    (task brief; doc/04 sections 5.3-5.4).

    gex keys ``Maze.data`` by ``(x, y)`` = ``(col, row)`` -- see
    ``gex.mazedecode.index2xy``. gex's own linear decode cursor is already
    ``row * 32 + col``, which is exactly ``coords.pack_slot(row, col)``, so
    no coordinate translation beyond a swap is needed. Cells are placed in
    ascending slot order so that the depth chain is built the way the
    original's decoder builds it, front to back.

    Row 0 (``row == 0``, i.e. slots 0-31) is skipped: gex's
    ``maze_decompress`` bakes a row-0 wall border directly into
    ``Maze.data`` as a decode-completeness convenience
    (``mazedecode.py``: ``maze.data.update({(i, 0): WALL_REGULAR ...})``
    before its token loop even starts), but the *real* ``maze_decode``
    (0x4C1BC) never emits row 0 at all -- "the tile cursor starts at slot
    0x20 (row 0 is not emitted by this function)", doc/04 section 5.3. That
    row is instead filled by a separate, later call
    (``maze_place_object(0, 2, 0x20)``, doc/04 sections 5.2-5.3), which
    ``load_level`` issues itself below. Placing it here too would
    double-create slots 0-31 -- and row 0 has no mirror image, so it must not
    go through the mirroring path either.
    """
    writes = getattr(maze, "write_order", None)
    if writes is None:                         # a maze built by a scenario or a test
        cells = sorted(
            ((coords.pack_slot(row, col), object_type)
             for (col, row), object_type in maze.data.items()
             if row != 0),
        )
        for slot, object_type in cells:
            maze_place_object(state, slot, object_type, 1)
        return

    # A vertical run writes upward over cells already placed. Only the last write to a
    # cell survives, but a food the run covers still spent its picture draw (0x46154).
    last_write = {slot: index for index, (slot, _) in enumerate(writes)}
    for index, (slot, object_type) in enumerate(writes):
        if slot < FIRST_PLAYABLE_SLOT:
            continue
        if last_write[slot] == index:
            maze_place_object(state, slot, object_type, 1)
        elif object_type == int(MazeObjIds.FOOD_INVULN):
            state.getrandom(_FOOD_INVULN_PICTURES_COUNT)


# ROM: part game:0x43D8C | Scan mode -1 only: choose a player start and process losing starts; not the full multi-mode scanner.
def select_player_start_slot(state: GameState) -> None:
    """Port maze_scan_objects(-1): select a start and process every loser."""
    starts = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) == int(MazeObjIds.PLAYERSTART)
    ]
    state.maze_player_start_slot = 0
    if not starts:
        return
    selected = starts[state.getrandom(len(starts))]
    state.maze_player_start_slot = selected
    data = getattr(state.maze, "data", None)
    for slot in starts:
        if slot != selected and state.level_flags_4 & 0x40:
            state.mobs.hpos[slot] |= 0x10
            continue
        # 0x43E7E: pf_replace with floor, which leaves a marker its H, V and state words.
        if state.mobs.picture[slot] in (0x8000, 0x8001):
            state.mobs.clear_marker(slot)
        else:
            state.mobs.unlink_and_clear(slot)
        if data is not None:
            row, col = coords.unpack_slot(slot)
            data.pop((col, row), None)


# ---------------------------------------------------------------------------
# maze_load_pickup_config (0x436FE) -- level flags load & randomization
# ---------------------------------------------------------------------------

# ROM: helper | Python flags-word to four-byte representation conversion.
def _split_flags(longword: int) -> tuple[int, int, int, int]:
    """32-bit level-flags longword -> its 4 big-endian bytes (LFLAG1..4)."""
    longword &= 0xFFFFFFFF
    return (
        (longword >> 24) & 0xFF,
        (longword >> 16) & 0xFF,
        (longword >> 8) & 0xFF,
        longword & 0xFF,
    )


# ROM: helper | Python four-byte to flags-word representation conversion.
def _join_flags(b1: int, b2: int, b3: int, b4: int) -> int:
    """Inverse of ``_split_flags``."""
    return ((b1 & 0xFF) << 24) | ((b2 & 0xFF) << 16) | ((b3 & 0xFF) << 8) | (b4 & 0xFF)


# get_random_maze_flags (0x436CC): thirteen longwords at ROM 0x57012.
# maze_rom reads and caches the literal table; this routine owns selection
# and its game RNG draw (doc/04 sec 5.5, doc/05_data_reference.md sec 5.2).
_RANDOM_MAZE_FLAGS_COUNT = 13


# ROM: direct game:0x436CC | Selects one of thirteen flag words and applies the TrapsLocal override; 0x57012 is its data table, not its entry.
def get_random_maze_flags(state: GameState) -> int:
    """``get_random_maze_flags`` (0x436CC): selects a random entry from the
    13-entry ROM table at 0x57012 via ``getrandom(13)``. If LFLAG4 bit 2
    (TrapsLocal) is set and the selected entry is 0x80, overrides to 0x2
    (doc/04 sec 5.5) -- verified directly against the game ROM: entry 1 is
    0x80 (``LFLAG4_PLAYER_OFFSCREEN``) and entry 3 is 0x2
    (``LFLAG4_SHOTS_HURT``), consistent with every other populated entry
    being a single set bit somewhere across LFLAG1/2/4 (e.g. 0x1000000 =
    ``LFLAG1_ODDANGLE_GHOSTS``, 0x10000 = ``LFLAG2_FAST_GHOSTS``).
    """
    table = _random_maze_flags_table_read()
    result = table[state.getrandom(_RANDOM_MAZE_FLAGS_COUNT)]
    if state.level_flags_4 & LFLAG4_TRAPS_LOCAL and result == 0x80:
        result = 0x2
    return result


# ROM: direct game:0x436FE | Header flag load and documented ordinary/treasure randomization tiers, using a decoded header instead of a ROM pointer; structural correspondence only.
def maze_load_pickup_config(state: GameState, maze: Maze) -> None:
    """``maze_load_pickup_config`` (0x436FE): assemble the maze header's
    four level-flags bytes into the level-flags longword, then randomize
    (doc/04 sec 5.5; doc/06 sec 4/8).

    gex has already assembled header bytes 1-4 into ``maze.flags``
    (``mazedecode.maze_decompress``: ``struct.unpack(">I", compressed[1:5])``)
    -- this function stores that (as 4 separate bytes, matching the RAM
    layout at 0x90491C-0x90491F: ``wrap_h``/``wrap_v`` below read
    ``level_flags_4`` as a standalone byte exactly like the pre-existing
    field comments in state.py do) and applies the documented
    randomization on top.
    """
    b1, b2, b3, b4 = _split_flags(maze.flags)
    state.level_flags, state.level_flags_2, state.level_flags_3, state.level_flags_4 = b1, b2, b3, b4

    # The whole randomization block is skipped on the level==9999 sentinel and
    # in attract mode (game_mode < 0). ROM 0x4374C-0x43760: cmpi.w #0x270F on
    # levelnum, then tst.w/bge on game_mode -- verified by disassembly. In
    # those cases the base header flags stored above are the final value.
    if state.levelnum_current != LEVEL_SENTINEL and state.game_mode >= 0:
        # LFLAG1 bits 2-3 (longword bits 26-27) XOR'd with getrandom(4), every
        # level (doc/04 sec 5.5; ROM 0x43764-0x43772). These are the two
        # placement mirror bits -- see MIRROR_H_FLAG/MIRROR_V_FLAG -- so this
        # single draw is what re-flips the maze on each new level.
        state.level_flags ^= (state.getrandom(4) << 2) & 0x0C

        longword = _join_flags(
            state.level_flags, state.level_flags_2, state.level_flags_3, state.level_flags_4
        )

        mazenum = state.mazenum_current
        levelnum = state.levelnum_current

        if 5 <= mazenum <= 101:
            # doc/04 sec 5.5, verified by disassembly at ROM 0x43774-0x437D4:
            # level%400 > 297 -> get_random_maze_flags() then +0x30
            # (WrapV|WrapH) unless LFLAG4 bit 2 (TrapsLocal); > 200 -> random
            # flags only; > 103 -> +0x30 unless TrapsLocal. The >103 TrapsLocal
            # gate (ROM 0x437C8: btst #2,$3(a3); bne) was missing from the
            # earlier reading -- it is the same gate as the >297 tier.
            depth = levelnum % 400
            if depth > 297:
                extra = get_random_maze_flags(state)
                if not (state.level_flags_4 & LFLAG4_TRAPS_LOCAL):
                    extra |= LFLAG4_WRAP_V | LFLAG4_WRAP_H
                longword |= extra
            elif depth > 200:
                longword |= get_random_maze_flags(state)
            elif depth > 103:
                if not (state.level_flags_4 & LFLAG4_TRAPS_LOCAL):
                    longword |= LFLAG4_WRAP_V | LFLAG4_WRAP_H
        elif 104 <= mazenum <= 114:
            # Treasure mazes: a graduated 3-tier threshold on level%160,
            # exactly parallel to the mazes-5-101 rule -- verified by
            # disassembly at ROM 0x437D6-0x4381A. The doc/04 sec 5.5 summary
            # ("level%160 with 0xB0") named only the top tier; the full rule:
            #   > 120 -> 0xB0 (LFLAG4 offscreen + both wraps)
            #   >  80 -> 0x80 (offscreen only)
            #   >  40 -> 0x30 (both wraps)
            #   <= 40 -> nothing
            depth = levelnum % 160
            if depth > 120:
                longword |= 0x80 | LFLAG4_WRAP_V | LFLAG4_WRAP_H  # 0xB0; 0x80 = PLAYER_OFFSCREEN
            elif depth > 80:
                longword |= 0x80  # LFLAG4_PLAYER_OFFSCREEN
            elif depth > 40:
                longword |= LFLAG4_WRAP_V | LFLAG4_WRAP_H  # 0x30

        state.level_flags, state.level_flags_2, state.level_flags_3, state.level_flags_4 = _split_flags(longword)

    # 0x90491F bits 5/4 -- see the pre-existing field comments in state.py.
    state.wrap_h = bool(state.level_flags_4 & LFLAG4_WRAP_H)
    state.wrap_v = bool(state.level_flags_4 & LFLAG4_WRAP_V)


# ROM: part game:0x44DB4 | The start screen's 0x45216-0x4521C: the next maze's header flags and their draws, before the splash's.
def load_start_screen_pickup_config(state: GameState) -> None:
    """The level's flags are drawn before the splash, which reads them and draws too."""
    try:
        decoded = decode_maze(state.mazenum_current)
    except MazeError:
        return
    maze_load_pickup_config(state, decoded)
    state.pickup_config_maze = state.mazenum_current


# ---------------------------------------------------------------------------
# load_level -- the public entry point
# ---------------------------------------------------------------------------

# ROM: helper | Python explicit-maze override and fixed-opening-level selection for loading APIs.
def _level_maze_number(
    state: GameState, level_number: int, maze_number: int | None,
) -> int:
    if maze_number is not None:
        return maze_number
    opening_maze = maze_for_level(level_number)
    return state.mazenum_current if opening_maze is None else opening_maze


# ROM: adapter game:0x438AE,game:0x44AC2 | Acquisition-first Python entry delegating setup to _setup_decoded_level; consolidates original call phases and is not itself either complete ROM body.
def load_level(state: GameState, level_number: int, maze_number: int | None = None) -> None:
    """Load and set up the maze for ``level_number`` (PLAN.md sec 6 WP-3).

    Owns no main-loop call; it is called at level transitions -- WP-20 boot
    and the front end (``session.main_start_game``), WP-15's exit sequence,
    WP-17's attract demo, and the ``gauntpy-play`` runner all arrive here,
    usually through ``reset_and_load_level`` below.

    Consolidates ``maze_new_level_setup``'s (0x438AE) game-side setup:
    decode and mirrored placement, row-zero fill, start selection, camera snap,
    playfield construction, trap/random-wall/food post-processing, exit-table
    scan, and the secret-challenge transformation.

    (The original calls ``maze_load_pickup_config`` from ``maze_setupnew``
    only for the 9999 sentinel and attract -- ROM 0x44B30-0x44B4E -- and from
    the game-start and level-splash paths otherwise, 0x4521C/0x48556/0x48636.
    Calling it unconditionally here is the same net effect for a single
    consolidated entry point, and it is the only way the flags are set at all
    in normal play.)

    The common post-spawn tail in ``level_transitions._spawn_level_players`` owns thief
    scheduling and party-dependent random pickups. Transporter position-table
    reads are represented by ordered live-MOB scans because packed slot is
    already the stored table value.
    """
    mazenum = _level_maze_number(state, level_number, maze_number)
    decoded = decode_maze(mazenum)
    _setup_decoded_level(state, level_number, mazenum, decoded)


# ROM: merged game:0x438AE,game:0x44AC2 | Combines new-level resets/postprocessing with setupnew placement, row-zero fill and display setup; decoding is delegated, pickup-config scheduling is consolidated, and secret objective/countdown pieces live elsewhere.
def _setup_decoded_level(
    state: GameState, level_number: int, mazenum: int, maze: Maze,
) -> None:
    """Run the game-owned setup writes after ROM acquisition succeeds."""
    state.dragon_seg_mob_ids[0] = 0                        # 0x44ADA: until this maze places one
    state.levelnum_current = level_number
    state.monster_slowmo_timer = 0                         # 0x438C2
    state.thief_enter_time = -1                            # 0x438CA
    state.thief_victim = -1                                # 0x438D0
    state.thief_current_pos = 0                            # 0x438D6
    state.thief_mob_slot = 0       # Python alias of the deployed visitor identity
    state.dialog_once_flags &= ~1                       # 0x438DC
    from .subsystems.maze_objects import select_forcefield_delay_profile
    select_forcefield_delay_profile(state)

    state.mazenum_current = mazenum

    if state.pickup_config_maze == mazenum:
        state.pickup_config_maze = -1        # the start screen already ran it, 0x4521C
    else:
        maze_load_pickup_config(state, maze)
    # 0x438E4: the countdown is armed the first time the cabinet reaches level 6.
    if level_number == 6:
        state.level_next_treasure = state.getrandom(3) + 3

    # Decode cursor never emits row 0 (doc/04 sec 5.3) -- populate the
    # decoded tokens first, then stamp the reserved row separately, exactly
    # as the original orders it ("Immediately after the decoder returns,
    # maze_setupnew calls maze_place_object(0, 2, 0x20)").
    place_decoded_objects(state, maze)
    maze_place_object(state, 0, MazeObjIds.WALL_REGULAR, FIRST_PLAYABLE_SLOT)
    _mark_late_destructible_walls(state, int(maze.wallpattern))
    # Logical maze data remains useful to gameplay/catalog code. The display
    # bridge commits its random texture decisions once into hardware-shaped
    # descriptor RAM; rendering never treats this dictionary as pixels.
    state.maze = mirror_maze(state, maze)
    from .subsystems.maze_objects import (
        forcefield_segments_setup, maze_forcefield_setup,
    )
    forcefield_segments_setup(state)
    if state.level_flags_3 & 0x08:
        maze_forcefield_setup(state)
    initialize_playfield_ram(state, state.maze)
    maze_special_floor(state)
    from .subsystems.maze_objects import maze_doors_setup
    maze_doors_setup(state)
    # The start cell's draw comes after every floor and wall draw of maze_setupnew,
    # so taking it earlier gives each cell the art of the one before.
    select_player_start_slot(state)              # maze_scan_objects(-1), 0x4395E
    from .subsystems.camera import scroll_to_slot
    scroll_to_slot(state, state.maze_player_start_slot)  # 0x43974
    postdecode_level_setup(state)                        # 0x439B0-0x43B5A
    # The ROM scans existing exits before its secret-maze transformation, so
    # generated challenge exits are deliberately absent from the position table.
    # Player collision still sees their live marker records.
    from .subsystems.exits import exit_scan_level
    exit_scan_level(state)
    _remove_deletable_trap_walls(state)                 # 0x43BA0-0x43C1A
    _prepare_secret_challenge(state)
    _clear_managed_slot_pictures(state)                 # 0x43D16-0x43D7E
    _mark_level_setup_overrun(state)


# ROM: part game:0x42A66 | Models the overrun level setup causes: a field arrives after its last semaphore clear, so the check after call 28 loads frame_overflow.
def _mark_level_setup_overrun(state: GameState) -> None:
    """Level setup outlasts a field, the one overrun gauntpy reproduces.

    The MAME demo capture shows setup (about 27 fields) leave 8, which decays
    over the next four iterations. Raising the semaphore lets the closing check
    of a ``tick`` that loads a level set the 8; the direct write covers setup
    that runs outside a tick. No other overrun is modelled, deliberately: the
    arcade's depend on how long the 68000 took, and nothing here has that
    timing (FIDELITY.md rule 110).
    """
    state.vblank_semaphore = 1
    state.frame_overflow = FRAME_OVERFLOW_SET


# ROM: part game:0x45E40 | The 0x8003 arm of the wall markers at 0x46012-0x4603A; the mirrored decode write 0x4643C is the same rule.
def _mark_late_destructible_walls(state: GameState, wallpattern: int) -> None:
    """Patterns 6 and 11 give destructible walls a marker the drawing passes skip.

    Floors and walls connect only to picture 0x8000, so while these hold 0x8003 nothing
    draws as joined to them, though the wall pass still draws them. ``maze_special_floor``
    makes them ordinary walls afterwards.
    """
    if wallpattern not in _LATE_WALL_PATTERNS:
        return
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        if state.mobs.obj_type(slot) == int(MazeObjIds.WALL_DESTRUCTABLE):
            state.mobs.picture[slot] = LATE_WALL_MARKER_PICTURE


# ROM: direct game:0x5E868 | Turns the 0x8003 markers back into 0x8000 once floors and walls are drawn; its caller's pattern gate is 0x44C52-0x44C66, and no other pattern has a marker to change.
def maze_special_floor(state: GameState) -> None:
    """0x5E868 -- the destructible walls of patterns 6 and 11 become plain markers."""
    pictures = state.mobs.picture
    for slot, picture in enumerate(pictures):
        if picture == LATE_WALL_MARKER_PICTURE:
            pictures[slot] = WALL_MARKER_PICTURE


# ROM: part game:0x438AE | Final managed-slot picture clear at 0x43D16-0x43D7E.
def _clear_managed_slot_pictures(state: GameState) -> None:
    """Clear the pictures of managed MOB slots 1-29 on every level load.

    The row-zero fill leaves picture 0x8000 in all 32 reserved records; the
    ROM then zeroes only the picture words (A3 = 0x902000) of the seven
    four-slot channel groups 1-28 and slot 29 (``clr.w $3A(a3)``). Links,
    positions and slots 0/30/31 keep the fill's wall marker.
    """
    for slot in range(1, 30):
        state.mobs.picture[slot] = 0

# ROM: adapter game:0x438AE,game:0x44AC2 | Atomic acquisition-before-reset bridge with fresh MobTable and boolean failure result; preserves old Python state on missing ROMs rather than adding a ROM callable.
def reset_and_load_level(
    state: GameState, level_number: int, maze_number: int | None = None
) -> bool:
    """Start a fresh level: drop the old maze's MOBs, reset the active-player
    count, and load ``level_number`` (the ``maze_new_level_setup`` framing --
    the ROM rebuilds the whole MOB table on a level change). Pass
    ``maze_number`` to pin a specific maze (attract demo/legend, treasure rooms)
    instead of the level's fixed maze.

    Returns ``True`` on success. A decode failure returns ``False`` without
    changing state, retaining the explicit ROM-free harness path without a
    partially initialized level. Other setup errors propagate. Players are
    re-placed by the caller after a successful load.
    """
    mazenum = _level_maze_number(state, level_number, maze_number)
    try:
        decoded = decode_maze(mazenum)
    except MazeError:
        return False
    # No level load clears the 32 depth keys (0x904940): a shot in flight as the level ends leaves
    # its key, and a record put in that slot by hand is later removed by it (0x5E0CA).
    depth_key = state.mobs.depth_key
    state.mobs = MobTable()
    state.mobs.depth_key[:] = depth_key
    state.level_players_active = 0
    _setup_decoded_level(state, level_number, mazenum, decoded)
    return True
