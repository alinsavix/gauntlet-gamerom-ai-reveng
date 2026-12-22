"""Mazes and levels: finding a maze's record, unpacking it, and building the level from it.

The routines follow the ROM's own, in the order a level load runs them:

  1. ``maze_select_bank`` finds the maze's record and points ``ptr_maze_data`` at it;
  2. ``maze_load_pickup_config`` takes the level's flags from it and changes some at random;
  3. ``maze_new_level_setup`` builds the level. It calls ``maze_setupnew``, which clears the MOB
     table, unpacks the record into it (``maze_decode``), and draws the floors, walls and doors;
     then it picks the start and the exits and sets up the traps, food and random walls.

``load_level`` runs all three at once, for the command line, the tools and the tests. ``maze_rom``
reads the ROM bytes; everything that happens to them happens here. The random draws fall in the
ROM's order, since each one shares the game's single stream.

Reference: ``doc/04_game_subsystems.md`` section 5; ``doc/06_maze_catalog.md``;
``book/09_mazes_and_slapstic.md``.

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

from . import coords, low_ram
from .constants import FIRST_PLAYABLE_SLOT, FRAME_OVERFLOW_SET, GameMode, MazeObjIds
from ..maze_rom import (
    FLOOR_PALETTES, GexError, LFLAG4_TRAPS_LOCAL, LFLAG4_WRAP_H, LFLAG4_WRAP_V,
    PICTURE_MARKER, SHRUB_FLOOR_COLOR_NUMS, SHRUB_PALETTE_DEFAULT, WALL_PALETTES,
    MazeError, MazeLocation, SeededRandom, base_picture,
    coderom_get_bytes, ff_get_stamp, find_maze, floor_get_stamp, food_invuln_pictures_read as _food_invuln_pictures_read,
    hpos_correction, hsize_tier,
    maze_record_read,
    random_maze_flags_table_read as _random_maze_flags_table_read,
    vpos_offset, wall_get_destructable_stamp, wall_get_stamp,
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
    "maze_record_read",
    "maze_for_level",
    "level_flags_long",
    "mirror_slot",
    "maze_place_object",
    "maze_tile_write_at",
    "maze_decode",
    "maze_scan_objects",
    "get_random_maze_flags",
    "maze_load_pickup_config",
    "maze_select_bank",
    "maze_setupnew",
    "maze_new_level_setup",
    "load_selected_level",
    "load_level",
    "reset_and_load_level",
    "set_cell_descriptor",
    "clear_cell_descriptor",
    "write_floor_descriptor",
    "prepare_playfield_stamps",
    "maze_floor_decor",
    "maze_init_walls",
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



# ROM: direct game:0x5F5A0 | Refresh dispatcher with extracted descriptor selection and shared neighbor-redraw epilogue. Not a separate implementation of the unreferenced legacy entry.
# ROM: adapter game:0x5F598 | The normal-stack refresh veneer reaches the same dispatcher; Python has no separate stack/register entry.
def set_cell_descriptor(state: GameState, slot: int, object_type: int) -> None:
    """Restamp a cell and the neighbours whose art depends on it."""
    slot &= 0x3FF

    if state.playfield_floor_catalog:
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
                else int(MazeObjIds.WALL_REGULAR)
            )
            wall_refreshed = _wall_needs_refresh(state, neighbour)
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


# ROM: part game:0x5F5A0 | Extracted neighbor-wall refresh decision, the picture and type test at 0x5EA2E.
def _wall_needs_refresh(state: GameState, slot: int) -> bool:
    """0x5EA2E -- refresh_tile_visual's wall probe, asked of the live record."""
    if not slot >> 5:                                       # 0x5EA32: the top row always is
        return True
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


# ROM: part game:0x5EAB8 | Eight-neighbor connectivity-mask portion of the wall renderer; row 0 counts as wall.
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
                and state.mobs.obj_type(neighbor) in _WALL_TYPES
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
            (object_type := state.mobs.obj_type(
                coords.pack_slot((row + dy) & 0x1F, (col + dx) & 0x1F)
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


# ROM: direct game:0x5F024 | Center-only cyclic-wall connectivity, descriptor selection and stamp; uses gex descriptors, and draws nothing with no maze loaded.
def write_cyclic_wall_descriptor(
    state: GameState, slot: int, object_type: int,
) -> None:
    """Center-only wall_place_playfield_update for cyclic wall types 7-9."""
    row, col = coords.unpack_slot(slot)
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
    if state.ptr_maze_data is None:
        return
    try:
        stamp = wall_get_stamp(
            state.playfield_wallpattern, adjacency,
            0, _StateRandom(state),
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
        if state.ptr_maze_data is None:
            return read_tile_descriptor(state, slot)
        try:
            stamp = wall_get_destructable_stamp(
                state.playfield_wallpattern, _wall_adjacency(state, slot),
                0, _StateRandom(state),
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
        if state.ptr_maze_data is None:
            return read_tile_descriptor(state, slot)
        try:
            stamp = wall_get_stamp(
                state.playfield_wallpattern, _wall_adjacency(state, slot),
                0, _StateRandom(state),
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
        if not state.playfield_floor_catalog or state.ptr_maze_data is None:
            descriptor = state.playfield_floor_descriptors[slot]
        else:
            descriptor = _descriptor_words(
                floor_get_stamp(
                    state.playfield_floorpattern, adjacency + variation, 0,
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


# ROM: part game:0x43486 | The level palettes and shrub substitutions of init_display, which a level load's callers run after it (0x48224, 0x48576, 0x48656); the live color writer is delegated and the full display initializer is elsewhere.
def initialize_maze_color_ram(state: GameState) -> None:
    """Run the palette half of init_display on the loaded maze's patterns and colours."""
    from .subsystems.display import init_playfield_color_ram

    floorcolor = state.playfield_floorcolor
    wallcolor = state.playfield_wallcolor
    palette7_substitutions: tuple[tuple[int, int], ...] = ()
    if state.playfield_wallpattern >= 6:                               # 0x434FA, 0x43616
        raw_special = WALL_PALETTES[wallcolor - 1] if wallcolor else SHRUB_PALETTE_DEFAULT
        first = 3 if state.playfield_wallpattern >= 11 else 0          # 0x43628
        floor_indices = SHRUB_FLOOR_COLOR_NUMS[state.playfield_floorpattern][first:first + 3]
        palette7_substitutions = tuple(
            (13 + offset, FLOOR_PALETTES[floorcolor][source].irgb)
            for offset, source in enumerate(floor_indices)
        )
    else:
        raw_special = WALL_PALETTES[wallcolor]
    init_playfield_color_ram(
        state,
        _palette_words(FLOOR_PALETTES[floorcolor]),
        _palette_words(raw_special),
        palette7_substitutions=palette7_substitutions,
    )


# ROM: helper | Works out the level's floor, wall and forcefield stamps ahead of the drawing passes; the ROM looks each one up in its tables as it draws.
def prepare_playfield_stamps(state: GameState) -> None:
    """Fill the stamp tables the drawing below reads, from the level's patterns.

    gex's stamp functions take a colour too, but it changes no tile number, and the numbers are
    all a playfield word holds: the colours go to colour RAM. So they are given 0.
    """
    state.playfield_floor_descriptors[:] = [(0, 0, 0, 0)] * 1024
    state.playfield_floor_catalog.clear()
    state.playfield_wall_catalog.clear()
    state.playfield_destruct_catalog.clear()
    state.playfield_forcefield_catalog.clear()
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
                        state.playfield_floorpattern, adjacency + variation, 0,
                    ),
                    0,
                )
            )

    if state.playfield_wallpattern in (0, 1, 2, 3, 4, 5, 6, 11):
        for adjacency in range(256):
            state.playfield_wall_catalog[adjacency] = _descriptor_words(
                wall_get_stamp(
                    state.playfield_wallpattern, adjacency, 0,
                    SeededRandom(5),
                ),
                7,
            )
    for adjacency in range(256):
        state.playfield_destruct_catalog[adjacency] = _descriptor_words(
            wall_get_destructable_stamp(
                state.playfield_wallpattern, adjacency, 0, SeededRandom(5),
            ),
            7,
        )
    for adjacency in range(16):
        state.playfield_forcefield_catalog[adjacency] = _descriptor_words(
            ff_get_stamp(adjacency), 4,
        )


# ROM: direct game:0x5EA00 | The floor pass over every cell, column by column; the per-cell work of pf_floor_update is in _initial_floor_descriptor.
def maze_floor_decor(state: GameState) -> None:
    """0x5EA00 -- draw a floor in every cell, walls included, each with its own draw of the dice."""
    for col in range(32):
        for row in range(32):
            slot = coords.pack_slot(row, col)
            write_tile_descriptor(
                state, slot, _initial_floor_descriptor(state, slot, state.mobs.obj_type(slot)),
            )


# ROM: direct game:0x5F2C0 | The wall pass over every cell, row by row; the per-cell work of pf_wall_draw (0x5EAB8) is in _descriptor_for_cell.
def maze_init_walls(state: GameState) -> None:
    """0x5F2C0 -- draw the walls over the floors, unless the level hides them all."""
    if state.level_flags_2 & 0x80 and state.levelnum_current != LEVEL_SENTINEL:   # 0x5F2C0-0x5F2D4
        return
    for slot, picture in enumerate(state.mobs.picture):
        if picture not in (WALL_MARKER_PICTURE, LATE_WALL_MARKER_PICTURE):        # 0x5F2E4-0x5F2F0
            continue
        object_type = state.mobs.obj_type(slot)
        if object_type in _WALL_TYPES and _wall_is_visible(state, object_type):   # 0x5EAB8
            write_tile_descriptor(state, slot, _descriptor_for_cell(state, slot, object_type))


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
_TRAP_TYPE_LAST = int(MazeObjIds.TILE_TRAP3)
_FOOD_TYPES = (int(MazeObjIds.FOOD_DESTRUCTABLE), int(MazeObjIds.FOOD_INVULN))
_ADAPTIVE_FOOD_PICTURE = 0x277B
#: A super sorcerer waits out of sight until it attacks (0x46200, 0x465F6).
_SUPERSORC_HIDDEN_PICTURE = 0x1709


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
    """``maze_place_object`` (0x45E40): place ``count`` objects side by side from ``start_slot``.

    Returns the cell after the last, which is where the decoder goes on. That cursor is never
    mirrored, though each object is placed through ``mirror_slot``, so a caller need not know the
    level is flipped.

    Floor places nothing, and neither does a dragon too early in the game: both still move the
    cursor on (0x45E64-0x45E96). ``maze_setupnew`` also calls this to fill row 0 with wall.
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
    for cursor in range(first, start_slot + count):
        slot = _placement_slot(state, cursor, object_type)
        if object_type in _SOLID_WALL_MARKERS:                            # 0x45FD2-0x4600E
            _write_marker(state, slot, object_type, _wall_marker_picture(state, object_type))
        elif object_type in _TILE_MARKERS:                                # 0x460B8-0x46100
            _write_marker(state, slot, object_type, TILE_MARKER_PICTURE)
        else:
            _create_generic(state, slot, object_type)
    return start_slot + count


# ROM: part game:0x45E40,game:0x4631C | Which wall marker a decoded wall gets, the test both placement routines make (0x46012-0x4604E, 0x4641A-0x46448).
def _wall_marker_picture(state: GameState, object_type: int) -> int:
    """Patterns 6 and 11 give destructible walls a marker of their own while the level is drawn.

    Floors and walls connect only to picture 0x8000, so while these hold 0x8003 nothing
    draws as joined to them, though the wall pass still draws them. ``maze_special_floor``
    makes them ordinary walls afterwards.
    """
    if object_type == int(MazeObjIds.WALL_DESTRUCTABLE) and state.playfield_wallpattern in _LATE_WALL_PATTERNS:
        return LATE_WALL_MARKER_PICTURE
    return WALL_MARKER_PICTURE


# ROM: direct game:0x4631C | The upward span; the marker writes, picture and geometry are the helpers maze_place_object uses.
def maze_tile_write_at(state: GameState, start_slot: int, object_type: int, count: int) -> int:
    """``maze_tile_write_at`` (0x4631C): place ``count`` objects upward from ``start_slot``.

    The decoder's cursor moves on by one cell only, since the rest of the column lies above it, on
    rows already decoded. So this can cover what is there: a wall or floor marker takes the old
    record out first, but any other object is created over it (0x46552).
    """
    object_type = int(object_type)
    if object_type == MazeObjIds.TILE_FLOOR:                              # 0x4633E
        return start_slot + 1
    cursor = start_slot
    for _ in range(count):
        # 0x463C2: at level 9999 the ROM puts every one of the span in the first cell.
        slot = (
            start_slot if state.levelnum_current == LEVEL_SENTINEL
            else _mirror_by_flags(state, cursor)
        )
        if object_type in _SOLID_WALL_MARKERS:
            state.mobs.unlink_and_clear(slot)                             # 0x46414
            _write_marker(state, slot, object_type, _wall_marker_picture(state, object_type))
        elif object_type in _TILE_MARKERS:
            state.mobs.unlink_and_clear(slot)                             # 0x464E6
            _write_marker(state, slot, object_type, TILE_MARKER_PICTURE)
        else:
            picture, hpos, vpos, mob_state = _new_object(state, slot, object_type)
            if (object_type == int(MazeObjIds.MONST_SUPERSORC)
                    and state.levelnum_current != LEVEL_SENTINEL):        # 0x465E2-0x465F6
                hpos |= 0x10
                picture = _SUPERSORC_HIDDEN_PICTURE
            state.mobs.create(slot, picture, hpos, vpos, object_type, mob_state)   # 0x4661E
        cursor -= 0x20                                                    # 0x46628
    return start_slot + 1


# ROM: part game:0x45E40,game:0x4631C | A sprite's picture, H, V and first state word, which both placement routines work out alike (0x4614A-0x461E0, 0x46552-0x465E0).
def _new_object(state: GameState, slot: int, object_type: int) -> tuple[int, int, int, int]:
    """The words a decoded object is created with; a monster starts out facing down (4)."""
    picture = placement_picture(state, object_type)
    hpos, vpos = placement_geometry(object_type, slot)
    monster = int(MazeObjIds.MONST_GHOST) <= object_type <= int(MazeObjIds.MONST_IT)
    return picture, hpos, vpos, 4 if monster else 0


# ROM: direct game:0x4C1BC | The whole token walk. Its jump table and shared call tails are written out as branches.
def maze_decode(state: GameState, data: bytes) -> None:
    """``maze_decode`` (0x4C1BC): unpack a maze's record straight into the MOB table.

    The cells of rows 1-31 are described in order by a stream of one-byte tokens. A token's top two
    bits say what it does and the rest hold an object type or a count:

      * ``00tttttt``  one object of type ``t``, which becomes the last type;
      * ``01kknnnn``  the maze's own type ``k``, one of four in its header, becomes the last type,
        and that type's own top bits say what to do with it: ``00`` place ``n`` of it (upward if
        ``k`` is odd), ``01`` ``n`` floors and then it, ``10`` it and then ``n`` floors, ``11``
        ``n`` walls and then it;
      * ``100nnnnn``  ``n`` more of the last type;
      * ``101vnnnn``  ``n`` walls, upward if ``v`` is set;
      * ``11wnnnnn``  ``n`` floors, and then a wall if ``w`` is set.

    Counts are stored one less than they are. There is no end mark: the walk stops once the cursor
    has passed the last cell.
    """
    # 0x904866, 0x904868, 0x90486A, 0x90486C, in the order the table at 0x59B54 names them.
    maze_types = (data[7], data[9], data[8], data[10])
    last_type = data[8]                                                   # 0x4C1FA
    floor, wall = int(MazeObjIds.TILE_FLOOR), int(MazeObjIds.WALL_REGULAR)
    cursor = FIRST_PLAYABLE_SLOT                                          # 0x4C202: row 0 is not in the record
    position = 11
    while cursor < 0x400:                                                 # 0x4C208
        token = data[position]
        position += 1
        action = token & 0xC0
        upward = token & 0x10
        count = (token & 0x0F) + 1
        long_count = (token & 0x1F) + 1

        if action == 0x00:                                                # 0x4C254
            last_type = token
            cursor = maze_place_object(state, cursor, last_type & 0x3F, 1)

        elif action == 0x40:                                              # 0x4C274
            last_type = maze_types[(token & 0x30) >> 4]
            object_type = last_type & 0x3F
            pattern = last_type & 0xC0
            if pattern == 0x00:                                           # 0x4C2C8
                if upward:
                    cursor = maze_tile_write_at(state, cursor, object_type, count)
                else:
                    cursor = maze_place_object(state, cursor, object_type, count)
            elif pattern == 0x40:                                         # 0x4C316
                cursor = maze_place_object(state, cursor, floor, count)
                cursor = maze_place_object(state, cursor, object_type, 1)
            elif pattern == 0x80:                                         # 0x4C326
                cursor = maze_place_object(state, cursor, object_type, 1)
                cursor = maze_place_object(state, cursor, floor, count)
            else:                                                         # 0x4C34C
                cursor = maze_place_object(state, cursor, wall, count)
                cursor = maze_place_object(state, cursor, object_type, 1)

        elif action == 0x80:                                              # 0x4C382
            if not token & 0x20:                                          # 0x4C3C8
                cursor = maze_place_object(state, cursor, last_type & 0x3F, long_count)
            elif upward:                                                  # 0x4C38E
                cursor = maze_tile_write_at(state, cursor, wall, count)
            else:                                                         # 0x4C3AA
                cursor = maze_place_object(state, cursor, wall, count)

        else:                                                             # 0x4C3E8
            cursor = maze_place_object(state, cursor, floor, long_count)
            if token & 0x20:
                cursor = maze_place_object(state, cursor, wall, 1)


# ROM: part game:0x45E40 | Single-cell marker-versus-sprite dispatcher after mirroring; reused by replacement callers, not a separate mob_place_tile implementation.
def _place_one(state: GameState, slot: int, object_type: int) -> None:
    """Write one object at an already-mirrored slot."""
    if object_type not in _ROM_MARKER_TYPES:
        _create_generic(state, slot, object_type)
        return
    state.mobs.unlink(slot)
    state.mobs.set_state(slot, 0)
    _write_marker(
        state, slot, object_type,
        WALL_MARKER_PICTURE if object_type in _SOLID_WALL_MARKERS else TILE_MARKER_PICTURE,
    )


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


#: What maze_scan_objects is asked for, when it is not a number of foods.
SCAN_PLAYER_START = -1
SCAN_EXITS = 0


# ROM: direct game:0x43D8C | All three scans: the player start (-1), the exits (0) and a count of foods to take away.
def maze_scan_objects(state: GameState, mode: int) -> None:
    """``maze_scan_objects`` (0x43D8C): pick at random among the maze's starts, exits or foods.

    * ``SCAN_PLAYER_START`` picks the start the camera goes to, and clears its cell;
    * ``SCAN_EXITS`` picks the exit that is real. A lone exit is left alone, and does not move;
    * any other number takes away that many foods, or all there are.

    The starts and exits not picked are cleared too, unless the level has fake exits: then they
    stay, marked by a bit in their H word that the exit collision looks at.
    """
    if mode > 0:                                                       # 0x43DA0, 0x43E20-0x43E24
        _remove_foods(state, mode)
        return

    wanted_type = int(MazeObjIds.EXIT if mode == SCAN_EXITS else MazeObjIds.PLAYERSTART)
    found = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) == wanted_type
    ]
    if not found:                                                      # 0x43DFA
        return

    from .playfield import pf_replace
    from .subsystems.exits import EXIT_FAKE_MARK, LFLAG4_EXIT_FAKE
    from .subsystems.level_data import LFLAG3_EXIT_MOVES

    if mode == SCAN_EXITS and len(found) == 1:                         # 0x43ED4-0x43EDE
        state.level_flags_3 &= ~LFLAG3_EXIT_MOVES                      # a lone exit does not move
        return

    chosen = found[state.getrandom(len(found))]                        # 0x43E2E
    for slot in found:
        if slot == chosen and mode == SCAN_EXITS:
            state.exit_open_id = slot                                  # 0x43E8C
        elif slot == chosen:
            state.maze_player_start_slot = slot                        # 0x43E70
            pf_replace(state, slot, int(MazeObjIds.TILE_FLOOR))        # 0x43E7E
        elif state.level_flags_4 & LFLAG4_EXIT_FAKE:                   # 0x43E98
            state.mobs.hpos[slot] |= EXIT_FAKE_MARK                    # 0x43EAC
        else:
            pf_replace(state, slot, int(MazeObjIds.TILE_FLOOR))        # 0x43EBC


# ROM: part game:0x43D8C | The food arm, 0x43EEC-0x43F5C.
def _remove_foods(state: GameState, count: int) -> None:
    """Take away ``count`` foods picked at random, or all there are."""
    foods = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) in _FOOD_TYPES
    ]
    ahead = 0                       # the scan never goes back to a food it has passed
    for wanted in range(min(count, len(foods)), 0, -1):             # 0x43E02-0x43E0A
        ahead += state.getrandom((len(foods) - ahead) // wanted)   # 0x43EF8-0x43F06
        state.mobs.unlink_and_clear(foods[ahead])                  # 0x43F52
        ahead += 1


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
        maze_scan_objects(state, -pickup_delta)               # 0x4414C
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

    What stood in the cell is not unlinked: where the decoder can write over a record,
    ``maze_tile_write_at`` takes it out first. The link word is written whole, so its pointer
    goes, and the state word is left alone.
    """
    mobs = state.mobs
    x, y = coords.slot_to_pixels(slot)
    mobs.picture[slot] = picture
    mobs.hpos[slot] = coords.encode_hpos(x)
    mobs.vpos[slot] = coords.encode_vpos_at_y(y)
    mobs.link[slot] = object_type << 10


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
    picture, hpos, vpos, mob_state = _new_object(state, slot, object_type)
    if (object_type == int(MazeObjIds.MONST_SUPERSORC)
            and state.levelnum_current != LEVEL_SENTINEL
            and state.game_mode != int(GameMode.LEGEND)):
        hpos |= 0x10
        picture = _SUPERSORC_HIDDEN_PICTURE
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
            continue                # 0x43CDA is only mob_create: the floor under it stays as drawn
        if not _CHALLENGE_GENERATOR_FIRST <= object_type <= _CHALLENGE_GENERATOR_LAST:
            continue

        from .playfield import pf_replace

        pf_replace(                                    # 0x43CE6-0x43D08
            state, slot,
            int(MazeObjIds.EXIT) if object_type == target_type else int(MazeObjIds.TILE_FLOOR),
        )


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


# ROM: direct game:0x436FE | Header flag load and documented ordinary/treasure randomization tiers.
def maze_load_pickup_config(state: GameState, data: bytes) -> None:
    """``maze_load_pickup_config`` (0x436FE): the level flags, from bytes 1-4 of the maze's
    record, and then the level's own random changes to them (doc/04 sec 5.5; doc/06 sec 4/8).
    """
    state.level_flags, state.level_flags_2, state.level_flags_3, state.level_flags_4 = data[1:5]   # 0x4371C-0x4374A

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


# ROM: adapter game:0x40CC4,game:0x40CF2,game:0x40D24,game:0x40D4E | The four routines that find a maze and select its bank differ only in how they command the Slapstic; without the ROMs this answers False and changes nothing.
def maze_select_bank(state: GameState, maze_number: int) -> bool:
    """Point ``ptr_maze_data`` (0x904B88) at a maze's record, ready for the routines below."""
    try:
        state.ptr_maze_data = maze_record_read(find_maze(maze_number))
    except MazeError:
        return False
    return True


# ROM: direct game:0x438AE | The per-object scan, the exit choice, the trap walls and the secret room's changes are its own blocks, extracted in the order it runs them; the overrun it causes is modelled at the end.
def maze_new_level_setup(state: GameState) -> None:
    """``maze_new_level_setup`` (0x438AE): build the level from the selected maze.

    The caller has set ``levelnum_current`` and ``mazenum_current``, selected the maze
    (``maze_select_bank``) and, in a game, loaded its flags (``maze_load_pickup_config``).
    """
    state.monster_slowmo_timer = 0                         # 0x438C2
    state.thief_enter_time = -1                            # 0x438CA
    state.thief_victim = -1                                # 0x438D0
    state.thief_current_pos = 0                            # 0x438D6
    state.thief_mob_slot = 0       # Python alias of the deployed visitor identity
    state.dialog_once_flags &= ~1                          # 0x438DC
    if state.levelnum_current == 6:                        # 0x438E4: the first treasure room is due after this
        state.level_next_treasure = state.getrandom(3) + 3

    maze_setupnew(state, state.ptr_maze_data)              # 0x43910

    from .subsystems.secret_rooms import secret_new_level_setup
    secret_new_level_setup(state)                          # 0x43916-0x43958
    maze_scan_objects(state, SCAN_PLAYER_START)            # 0x4395E
    from .subsystems.camera import scroll_to_slot
    scroll_to_slot(state, state.maze_player_start_slot)    # 0x43974

    foods = _scan_level_objects(state)                     # 0x4397A-0x43ADE
    if state.mazenum_current < _SECRET_MAZE_FIRST:         # 0x43AE4
        _mark_adaptive_food(state, foods)                  # 0x43AF0-0x43B5C
        _choose_level_exits(state)                         # 0x43B62-0x43B9A
        _remove_deletable_trap_walls(state)                # 0x43BA0-0x43C1A
    else:
        _prepare_secret_challenge(state)                   # 0x43C20-0x43D12
    # 0x43D16-0x43D7E: row 0's records belong to shots and effects from here on. Only their
    # pictures go, and slots 0, 30 and 31 keep the wall's.
    for slot in range(1, 30):
        state.mobs.picture[slot] = 0
    _mark_level_setup_overrun(state)


# ROM: direct game:0x44AC2 | The transporter and forcefield colour pointers it stores (0x44B9A-0x44BEC) are worked out from the floor pattern where they are used.
def maze_setupnew(state: GameState, data: bytes) -> None:
    """``maze_setupnew`` (0x44AC2): clear the MOB table, unpack the maze into it and draw it."""
    state.maze_player_start_slot = 0                       # 0x44AD4
    state.dragon_seg_mob_ids[0] = 0                        # 0x44ADA: until this maze places one
    # 0x44AE0-0x44B2A clear the five record tables, the band entries, the heroes' slots and the
    # tail word, but not the 32 depth keys (0x904940): a shot in flight as the level ends leaves
    # its key, and a record put in that slot by hand is later removed by it (0x5E0CA).
    depth_key = state.mobs.depth_key
    state.mobs = MobTable()
    state.mobs.depth_key[:] = depth_key
    for player in state.players:
        player.mob_slot = 0                                # 0x44B10-0x44B28

    # 0x44B30-0x44B48: in a game the start screen or the reload has loaded the flags already.
    if state.levelnum_current == LEVEL_SENTINEL or state.game_mode < 0:
        maze_load_pickup_config(state, data)
    state.playfield_floorcolor, state.playfield_wallcolor = data[6] >> 4, data[6] & 0x0F         # 0x44B4E-0x44B6C
    state.playfield_floorpattern, state.playfield_wallpattern = data[5] >> 4, data[5] & 0x0F     # 0x44B72-0x44B8C
    maze_decode(state, data)                               # 0x44B94

    from .subsystems.maze_objects import (
        forcefield_segments_setup, maze_doors_setup, maze_forcefield_setup,
        select_forcefield_delay_profile,
    )
    select_forcefield_delay_profile(state)                 # 0x44BF2-0x44C06
    maze_place_object(state, 0, MazeObjIds.WALL_REGULAR, FIRST_PLAYABLE_SLOT)   # 0x44C18
    forcefield_segments_setup(state)                       # 0x44C1E
    if state.levelnum_current != LEVEL_SENTINEL and state.level_flags_3 & 0x08:   # 0x44C24-0x44C3E
        maze_forcefield_setup(state)
    prepare_playfield_stamps(state)
    maze_floor_decor(state)                                # 0x44C46
    maze_init_walls(state)                                 # 0x44C4C
    if state.playfield_wallpattern in _LATE_WALL_PATTERNS:   # 0x44C52-0x44C66
        maze_special_floor(state)
    maze_doors_setup(state)                                # 0x44C6E


# ROM: part game:0x438AE | The one pass over the new maze's objects, 0x4397A-0x43ADE: traps, transporters, exits, random walls and food.
def _scan_level_objects(state: GameState) -> int:
    """Note where things are, and shuffle the trap kinds. Returns how much food there is.

    The transporters go in a table too (0x910700, 0x43A08-0x43A2C), which gauntpy reads off the
    records when it needs it (``player_transport._tport_pos_table``).
    """
    from .subsystems.exits import MAX_EXIT_SLOTS

    state.exit_slots = []                                  # 0x439A4
    state.exit_anim_frame = 0
    rotation = state.getrandom(3) if state.level_flags_4 & _LFLAG4_TRAPS_RANDOM else 0   # 0x439B0-0x439CA
    state.random_wall_timer = -1                           # 0x439CC
    state.random_wall_target = 0
    state.random_wall_low_mark = 0
    foods = 0
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        object_type = state.mobs.obj_type(slot)
        if object_type == int(MazeObjIds.EXIT):            # 0x43A34
            if len(state.exit_slots) < MAX_EXIT_SLOTS:
                state.exit_slots.append(slot)
        elif rotation and _TRAP_TYPE_FIRST <= object_type <= _TRAP_TYPE_LAST:   # 0x43A5C-0x43A8A
            object_type += rotation
            if object_type > _TRAP_TYPE_LAST:
                object_type -= _TRAP_TYPE_COUNT
            state.mobs.set_obj_type(slot, object_type)
        elif object_type == int(MazeObjIds.WALL_RANDOM):   # 0x43A90
            if not state.random_wall_low_mark:
                state.random_wall_low_mark = slot
            state.random_wall_target = slot
        elif object_type in _FOOD_TYPES:                   # 0x43AAC
            foods += 1
    if state.random_wall_low_mark:                         # 0x43AC6
        state.random_wall_timer = 0
        state.random_wall_current = state.random_wall_low_mark - 1
    return foods


# ROM: part game:0x438AE | Authored-food selection and adaptive-food conversion at 0x43AF0-0x43B5C.
def _mark_adaptive_food(state: GameState, foods: int) -> None:
    """Past level 6, one of the maze's foods becomes the kind that heals by need."""
    if state.levelnum_current <= 6 or not foods:
        return
    chosen = state.getrandom(foods)                        # 0x43B08
    for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link)):
        if state.mobs.obj_type(slot) not in _FOOD_TYPES:
            continue
        if chosen == 0:                                    # 0x43B38
            state.mobs.picture[slot] = _ADAPTIVE_FOOD_PICTURE
            state.mobs.set_obj_type(slot, int(MazeObjIds.FOOD_DESTRUCTABLE))
            return
        chosen -= 1


# ROM: part game:0x438AE | The ExitMoves/Exit1of gate on the exit scan and the moving exit's timer, 0x43B62-0x43B9A.
def _choose_level_exits(state: GameState) -> None:
    """Pick the real exit on a level that has only one, and start a moving exit's clock."""
    from .subsystems.exits import EXIT_MOVE_TIMER_RELOAD, LFLAG3_EXIT_CHOOSEONE
    from .subsystems.level_data import LFLAG3_EXIT_MOVES

    if state.level_flags_3 & (LFLAG3_EXIT_MOVES | LFLAG3_EXIT_CHOOSEONE):       # 0x43B62-0x43B72
        maze_scan_objects(state, SCAN_EXITS)
    if state.level_flags_3 & LFLAG3_EXIT_MOVES:            # 0x43B7E: the scan clears it for a lone exit
        state.exit_move_timer = EXIT_MOVE_TIMER_RELOAD     # 0x43B90
    else:
        state.exit_open_id = 0                             # 0x43B9A


# ROM: infrastructure | The level setup and the palettes its callers load after it, with a boolean for a state that has no maze selected because the ROMs are missing.
def load_selected_level(state: GameState) -> bool:
    """Build the level from the maze last selected, if there is one."""
    if state.ptr_maze_data is None:
        return False
    maze_new_level_setup(state)
    initialize_maze_color_ram(state)
    return True


# ROM: infrastructure | Loads any level at once, for the command line, the tools and the tests; the game's own paths select the maze, load its flags and build it at the ROM's call sites.
def load_level(state: GameState, level_number: int, maze_number: int | None = None) -> None:
    """Select a maze, load its flags and build it. ``MazeError`` if it cannot be read,
    with the state as it was."""
    mazenum = _level_maze_number(state, level_number, maze_number)
    state.ptr_maze_data = maze_record_read(find_maze(mazenum))
    state.levelnum_current = level_number
    state.mazenum_current = mazenum
    if state.game_mode >= 0 and level_number != LEVEL_SENTINEL:
        maze_load_pickup_config(state, state.ptr_maze_data)
    load_selected_level(state)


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


# ROM: direct game:0x5E868 | Turns the 0x8003 markers back into 0x8000 once floors and walls are drawn; its caller's pattern gate is 0x44C52-0x44C66, and no other pattern has a marker to change.
def maze_special_floor(state: GameState) -> None:
    """0x5E868 -- the destructible walls of patterns 6 and 11 become plain markers."""
    pictures = state.mobs.picture
    for slot, picture in enumerate(pictures):
        if picture == LATE_WALL_MARKER_PICTURE:
            pictures[slot] = WALL_MARKER_PICTURE


# ROM: infrastructure | load_level with nobody in the level and a boolean for missing ROMs.
def reset_and_load_level(
    state: GameState, level_number: int, maze_number: int | None = None
) -> bool:
    """``load_level`` for a level no hero has entered. ``False``, and no change, without the ROMs."""
    try:
        load_level(state, level_number, maze_number)
    except MazeError:
        return False
    state.level_players_active = 0
    return True
