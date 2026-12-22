"""Attract mode, demo playback, and logo colour cycling -- WP-17.

Demo playback is the engine running on recorded inputs: the same
``main_move_players`` path, fed from per-player streams of ``[timer, joystick]``
pairs, with ``0xFF`` = a dialog message and ``0xFE`` = a join record (hi nibble =
character class, lo nibble = slot; §6.2 -- it is *not* an end-of-sequence
marker: a stream ends with an ordinary record whose duration byte is 0).
Demo joystick bytes are active low, like the hardware.

Reference: ``doc/04_game_subsystems.md`` §6 (all), §14.3;
``doc/generated/startup_attract_contracts.csv``; ``book/15_attract_and_demo.md``.

Scope note. The four attract screens' *content* (high-score render, title logo,
legend art) and the palette colour cycling in ``main_logo_updcolors`` are
rendering, owned by WP-2. This module owns the state machine: the real recorded
byte streams (transcribed from ROM 0x5818C+), screen rotation on the documented
timers, the one-second input lockout that gates screen switching, the five
interruption test blocks, and the three expiry outcomes at 0x44860-0x4491A
(legend paging, the ``start_attract_to_game`` hand-off at 0x448CE, and the
``game_mode -= 1`` rotation). Consuming a stream's 0xFE join record is WP-6's
``player_input._demo_playback``.
"""

from __future__ import annotations

from ..coords import vpos_v

from .. import romtext
from ..constants import GameMode, PlayerStatus
from ..state import GameState
from .display import (
    alpha_word,
    fill_alpha_rect,
    write_alpha_decimal,
    write_alpha_large_text,
    write_alpha_text,
)
from .score import maze_hide
from .sound import sound_play as _sound_play

# =============================================================================
# Screen timing tables (§6.1, §6.4)
# =============================================================================

# Loaded countdown per attract screen.
_LOADED_TIMER = {
    int(GameMode.SCORES): 0x258,    # ~10 s
    int(GameMode.TITLE): 0x5DD,     # ~25 s
    int(GameMode.DEMO): 0x1C20,     # ~119 s
    int(GameMode.LEGEND): 0x258,    # ~10 s
}

# Input-lockout threshold: exactly 60 frames below the loaded timer. A block
# tests its input only once the timer is below this (``blt``), and never on the
# screen it would start (§6.4).
_INPUT_THRESHOLD = {
    int(GameMode.SCORES): 0x21C,
    int(GameMode.TITLE): 0x5A1,
    int(GameMode.DEMO): 0x1BE4,
    int(GameMode.LEGEND): 0x21C,
}

# Natural rotation order when a screen's timer expires (§6.1).
_NEXT_SCREEN = {
    int(GameMode.SCORES): int(GameMode.TITLE),
    int(GameMode.TITLE): int(GameMode.DEMO),
    int(GameMode.DEMO): int(GameMode.LEGEND),
    int(GameMode.LEGEND): int(GameMode.SCORES),
}

# Sound theme played on the title screen when attract sounds are enabled (§6.1).
_SOUND_TITLE_THEME = 0x3B
# Screen-change sounds every start_attract_screen plays before its per-mode
# setup: 0x01 at 0x4444E and the theme fade-out 0x3C at 0x4447A.
_SOUND_SCREEN_CHANGE = 0x01
_SOUND_THEME_FADE = 0x3C
# game_settings bit 14 -- the operator "Music/attract sound enable" option
# (doc/05_data_reference.md §1.10).  start_attract_screen masks it with
# ``andi.l #0x4000,d0`` at 0x444DA-0x444E6 and only then plays the title theme.
_SETTINGS_ATTRACT_SOUND = 0x4000
# Every 13th TITLE setup re-reads the operator settings from EEPROM
# (0x4448E-0x444C2); ``attract_count`` (0x904B60) is that cycle counter.
_TITLE_SETTINGS_REFRESH_CYCLE = 0xD

# start_attract_screen resets the level/maze counters before its per-mode setup
# so every attract screen starts from a known position (0x4445A-0x44462).
_ATTRACT_LEVEL = 1
_ATTRACT_MAZE = 0

# Demo level maze numbers (§6.1).
_DEMO_MAZE = 102
_LEGEND_MAZE = 103

# logo_motion_program_full/short, ROM 0x5AC2E/0x5AC4E. Each record is
# (duration, ordinary-logo V delta, "II" V delta, playfield V-scroll delta).
_LOGO_MOTION_PROGRAM_FULL = (
    (0x90, 2, 0, 0),
    (0x03, -2, 0, 2),
    (0x06, 1, 0, -1),
    (0x01, 0, 0, 0),
    (0xB3, 0, 2, 0),
    (0x03, 0, -2, 2),
    (0x06, 0, 1, -1),
    (0x00, 0, 0, 0),
)
_TITLE_MOTION_SHORT = (
    (0x90, 2, 0, 0),
    (0x01, 0, 0, 0),
    (0xB3, 0, 2, 0),
    (0x00, 0, 0, 0),
)
_TITLE_MOB_FIRST = 0x20
_TITLE_MOB_LAST = 0xBE


# ROM: helper | Convenience wrapper for constructing one modeled title MOB; no separate title-record callable identified.
def _title_mob_record(
    state: GameState, slot: int, picture: int, hpos: int, vpos: int,
) -> None:
    state_word = state.mobs.state_link[slot]   # 0x4DAE2 writes four of the five tables
    # It writes the link word itself rather than inserting the record (_link_title_records).
    state.mobs.create(slot, tile=picture, hpos=hpos, vpos=vpos, obj_type=0, link_into_chain=False)
    state.mobs.state_link[slot] = state_word


#: The "II" of the title's logo, the second of the two record groups title_logo_init links.
_TITLE_II_PICTURES = range(0x2700, 0x2728)


# ROM: part game:0x4DA3E | The link words title_logo_init writes for its records (from 0x4DAE2), not through moblist_insert.
def _link_title_records(state: GameState) -> None:
    """Chain the title's records as title_logo_init leaves them.

    It writes each record's link word itself: the logo's records and its "II" records each link
    on to the next record of their own group, the logo's last to the slot after it, and the
    "II"'s last to itself. Nothing is inserted, so the chain head and the band heads keep the
    zeros the screen clear left (0x5FD14), and no record has a previous link.
    """
    mobs = state.mobs
    title = [slot for slot in range(_TITLE_MOB_FIRST, _TITLE_MOB_LAST + 1) if mobs.picture[slot]]
    logo = [slot for slot in title if mobs.picture[slot] not in _TITLE_II_PICTURES]
    second = [slot for slot in title if mobs.picture[slot] in _TITLE_II_PICTURES]
    for group, last in ((logo, logo[-1] + 1), (second, second[-1])):
        for slot, following in zip(group, [*group[1:], last]):
            mobs.link[slot] = following         # type 0, next record


# ROM: part game:0x4DA3E | MOB construction and initial motion state extracted from title_logo_init; colors and full/short selection are elsewhere, and no title_logo_init Python function exists.
def _init_title_logo_mobs(state: GameState) -> None:
    """Port title_logo_init 0x4DA9A-0x4DCB8 into the four MOB arrays."""
    slot = _TITLE_MOB_FIRST
    picture = 0x2000
    main_vpos = 0x6400
    ii_picture = 0x2700
    ii_vpos = 0x4000

    for row in range(9):
        if row == 6:
            picture = 0x2560
        hpos = 0x0200 + row
        for _ in range(3):
            _title_mob_record(state, slot, picture, hpos, main_vpos + 0x38)
            slot += 1
            picture += 8
            hpos += 0x2000

        if row < 5:
            _title_mob_record(state, slot, picture, hpos, main_vpos + 0x20)
            slot += 1
            picture += 5
            hpos += 0x1400
            for _ in range(12):
                _title_mob_record(state, slot, picture, hpos, main_vpos)
                slot += 1
                picture += 1
                hpos += 0x0400
        else:
            _title_mob_record(state, slot, picture, hpos, main_vpos + 0x10)
            slot += 1
            picture += 3
            hpos += 0x0C00
            _title_mob_record(state, slot, picture, hpos, main_vpos)
            slot += 1

            ii_hpos = 0x6E00 + row
            _title_mob_record(state, slot, ii_picture, ii_hpos, ii_vpos + 0x08)
            slot += 1
            ii_picture += 2
            ii_hpos += 0x0800
            for _ in range(6):
                _title_mob_record(state, slot, ii_picture, ii_hpos, ii_vpos)
                slot += 1
                ii_picture += 1
                ii_hpos += 0x0400

            hpos += 0x2000
            picture += 8
            for _ in range(6):
                _title_mob_record(state, slot, picture, hpos, main_vpos)
                slot += 1
                picture += 1
                hpos += 0x0400

        main_vpos -= 0x0400
        ii_vpos -= 0x0400

    ii_hpos = 0x6E09
    _title_mob_record(state, slot, ii_picture, ii_hpos, ii_vpos + 0x08)
    slot += 1
    ii_picture += 2
    ii_hpos += 0x0800
    for _ in range(6):
        _title_mob_record(state, slot, ii_picture, ii_hpos, ii_vpos)
        slot += 1
        ii_picture += 1
        ii_hpos += 0x0400

    assert slot - 1 == _TITLE_MOB_LAST
    _link_title_records(state)
    _scroll_title_mobs(state, -1, 0)
    state.logo_motion_index = -1
    state.logo_scroll_timer = 0


#: The last logo record of each of the title's rows 4-8 (0x4D974: 0x9038DE, 0x24 bytes apart).
_TITLE_ROW_ENDS = range(0x6F, 0x6F + 5 * 18, 18)
#: Where a row of the title's records starts: rows 0-4 hold 16 records, rows 5-8 hold 18.
_TITLE_ROW_STARTS = (0x20, 0x30, 0x40, 0x50, 0x60, 0x70, 0x82, 0x94, 0xA6)
#: priority_bucket_heads has 64 entries.
_ROM_BUCKETS = 64


# ROM: direct game:0x4D956 | scroll_apply over the title's two record groups, its band heads and its zero-move relink; the Boolean result keeps the caller's own use.
def _scroll_title_mobs(
    state: GameState, body_delta: int, ii_delta: int,
) -> bool:
    """scroll_apply (0x4D956): move the title's records and point the band heads at its rows.

    A zero move (0x4D96C-0x4D98E) links the last record of rows 4-8 on to the "II" (0x75) and
    moves nothing. Otherwise every record from 0x20 on moves, while its link word is nonzero
    (0x4D9A0), so past the title too if a stale link leads on; the "II" pictures by ``ii_delta``.
    The band heads are then written from the band of record 0x20's V word down (0x4D9BE-0x4DA30):
    0x20 if the logo itself moved, each row's first record, and 0x75 to the end of the table.
    Entries above that band keep what they held.
    """
    mobs = state.mobs
    if body_delta == 0 and ii_delta == 0:
        for slot in _TITLE_ROW_ENDS:
            mobs.link[slot] = 0x75
        return False
    slot = _TITLE_MOB_FIRST
    while slot < len(mobs.link) and mobs.link[slot]:
        delta = ii_delta if 0x2700 <= mobs.picture[slot] < 0x2728 else body_delta
        mobs.vpos[slot] = (mobs.vpos[slot] + (delta << 7)) & 0xFFFF
        slot += 1
    first = ((0x1FF - vpos_v(mobs.vpos[_TITLE_MOB_FIRST])) >> 3) - 1     # lsr.l #7 of the word (0x4D9CA)
    heads = ([_TITLE_MOB_FIRST] if body_delta else []) + list(_TITLE_ROW_STARTS)
    heads += [0x75] * max(0, _ROM_BUCKETS - first - len(heads))
    for offset, head in enumerate(heads):
        entry = first + offset
        if 0 <= entry < _ROM_BUCKETS:
            mobs.slip_heads[entry] = head
    return True


# ROM: part game:0x4DCBA | Extracted title motion-script/timer portion of main_logo_updcolors; scroll_apply remains a delegated callable.
def _update_title_logo_motion(state: GameState) -> None:
    program = _LOGO_MOTION_PROGRAM_FULL if state.title_logo_full_program else _TITLE_MOTION_SHORT
    while True:
        if state.logo_scroll_timer == 0:
            state.logo_motion_index += 1
            duration, body_delta, ii_delta, scroll_delta = program[
                state.logo_motion_index
            ]
            state.logo_scroll_timer = duration
            if duration == 0:
                state.logo_scroll_timer = -1
            elif scroll_delta:
                state.scroll_y = (state.scroll_y + scroll_delta) & 0x1FF

        if state.logo_scroll_timer <= 0:
            return
        state.logo_scroll_timer -= 1
        duration, body_delta, ii_delta, scroll_delta = program[
            state.logo_motion_index
        ]
        if state.logo_scroll_timer > 0 and scroll_delta:
            state.scroll_y = (state.scroll_y + scroll_delta) & 0x1FF
        if _scroll_title_mobs(state, body_delta, ii_delta):
            return


# ROM: direct game:0x4CFAE | The credits page: two descriptor chains.
def draw_legend_overview_page(state: GameState) -> None:
    """0x4CFAE -- headings in white, names in the second colour."""
    from .display import display_text, text_chain

    for attribute, lines in romtext.LEGEND_CREDITS_CHAINS:          # 0x4CFBE, 0x4CFD0
        display_text(state, text_chain(lines), attribute)


# ROM: direct game:0x4CFDA | The rules page: its scroll, decorative records, title, six reveal windows and three descriptor chains.
def draw_legend_rules_page(state: GameState) -> None:
    """0x4CFDA -- the pickups and walls, each beside its picture."""
    from .display import display_large_text_at, display_text, text_chain

    state.scroll_x = 0x2C                                            # 0x4CFE8
    state.scroll_y = 0x108                                           # 0x4CFF0
    for slot, picture in (                                           # 0x4CFF8-0x4D028
        (0x24F, 0x09A2), (0x2CF, 0x2728), (0x2D0, 0x272C),
        (0x2EF, 0x2730), (0x2F0, 0x2734), (0x30F, 0x2738),
        (0x310, 0x273C),
    ):
        state.mobs.picture[slot] = picture
    for slot, delta in (                                             # 0x4D030-0x4D058
        (0x2C3, 0x0100), (0x2C4, -0x0100), (0x2E3, 0x0200),
        (0x303, 0x0200), (0x323, -0x0100), (0x324, 0x0600),
    ):
        state.mobs.vpos[slot] = (state.mobs.vpos[slot] + delta) & 0xFFFF
    display_large_text_at(state, 14 - len("LEGEND"), 0, "LEGEND", 0x8000)   # 0x4D082
    for column, width, row, height in (                              # 0x4D088-0x4D0EC
        (0, 5, 2, 5), (0, 5, 10, 9), (0, 5, 22, 7),
        (22, 7, 2, 5), (24, 5, 11, 6), (24, 5, 20, 9),
    ):
        fill_alpha_rect(state, column, row, width, height, 0)        # alpha_clear_rect
    for attribute, lines in romtext.LEGEND_RULES_CHAINS:             # 0x4D0FA-0x4D11E
        display_text(state, text_chain(lines), attribute)


# ROM: direct game:0x4CDB8 | The monsters page: its scroll, title, art window, headings, capability table and fourteen record nudges.
def draw_legend_monsters_page(state: GameState) -> None:
    """0x4CDB8 -- each monster beside its picture, and what hurts it."""
    from .display import display_large_text_at

    state.scroll_x = 0xE0                                            # 0x4CDC6
    state.scroll_y = 0x100                                           # 0x4CDCE
    display_large_text_at(state, 14 - len("MONSTERS"), 0, "MONSTERS", 0x8000)   # 0x4CDF8
    fill_alpha_rect(state, 16, 3, 10, 14, 0)                         # 0x4CE0E alpha_clear_rect
    write_alpha_text(state, 1, 18, "Type", 0x8000)                   # 0x4CE2E
    write_alpha_text(state, 1, 3, "Type", 0x8000)                    # 0x4CE4C
    for text, column in (("Fight", 12), ("Shoot", 18), ("Magic", 24)):   # 0x4CE64-0x4CE94
        write_alpha_text(state, column, 18, text, 0x8000)
    for index, (name, fight, shoot, magic) in enumerate(             # 0x4CEA2-0x4CF30
        romtext.LEGEND_MONSTER_ROWS
    ):
        table_row = 19 + index
        art_row = 4 + index + (2 if index == 9 else 0)
        write_alpha_text(state, 0, table_row, name, 0x9000)
        write_alpha_text(state, 0, art_row, name, 0x9000)
        for text, column in ((fight, 15), (shoot, 20), (magic, 25)):
            attribute = romtext.LEGEND_MONSTER_VALUE_ATTRIBUTES[text]
            write_alpha_text(state, column, table_row, text, attribute)
    for array, slot, delta in (                                      # 0x4CF34-0x4CF9C
        (state.mobs.hpos, 0x257, -0x0400),
        (state.mobs.vpos, 0x258, -0x0400),
        (state.mobs.hpos, 0x279, 0x0400),
        (state.mobs.hpos, 0x277, -0x0400),
        (state.mobs.vpos, 0x277, -0x0200),
        (state.mobs.vpos, 0x278, -0x0600),
        (state.mobs.hpos, 0x299, 0x0400),
        (state.mobs.vpos, 0x299, -0x0200),
        (state.mobs.hpos, 0x2B7, -0x0400),
        (state.mobs.vpos, 0x2B8, -0x0400),
        (state.mobs.hpos, 0x2D9, 0x0400),
        (state.mobs.vpos, 0x2D9, 0x0100),
        (state.mobs.hpos, 0x2F7, -0x0600),
        (state.mobs.vpos, 0x2F7, -0x0300),
    ):
        array[slot] = (array[slot] + delta) & 0xFFFF


# ROM: part game:0x438AE | The secret-objective block of maze_new_level_setup, which every attract maze load runs too.
def _attract_level_setup(state: GameState) -> None:
    """0x43916-0x4395C for an attract maze: the legend (0x4CD60), the high scores (0x4A146) and the
    demo (0x44A06) load theirs through 0x438AE, as a game level does, so a trick left from the last
    game is cleared and the attract maze's own header byte is taken."""
    from .secret_rooms import secret_new_level_setup

    secret_new_level_setup(state)


# ROM: direct game:0x4CD1C | The legend maze, the opaque curtain, the page's palette and the page itself.
def load_legend_page(state: GameState) -> None:
    """Port load_legend_page 0x4CD1C for page ``attract_legend``."""
    from .. import maze

    page = int(state.attract_legend)                                 # 0x4CD24
    from ..alpha_memory import fill_alpha_words

    for row in range(30):                                            # 0x4CD3C-0x4CD5E: the curtain,
        fill_alpha_words(state, row * 64, 29, 0x8000)                # an inline loop, not a call
    if maze.reset_and_load_level(                                    # 0x4CD28-0x4CD36, 0x4CD60
        state, state.levelnum_current, maze_number=_LEGEND_MAZE,
    ):
        _attract_level_setup(state)
    if page == 1 and state.maze is not None:                         # 0x4CD66-0x4CD88
        maze.initialize_maze_color_ram(state, state.maze, floorcolor=7)
    if page == 0:                                                    # 0x4CD8E
        draw_legend_overview_page(state)
    elif page == 2:                                                  # 0x4CD9C
        draw_legend_rules_page(state)
    else:
        draw_legend_monsters_page(state)                             # 0x4CDA8


# Recorded demo input streams, transcribed from ROM (row76.bin).  Each is a
# flat list of bytes read as [timer, joystick] pairs, with 0xFF = message marker
# and 0xFE = join record (hi nibble = character class, lo nibble = slot).  The
# initial pointer table at 0x58098 is {0x5818C, 0x581C4, 0x5825A, 0x5825C}.
# Player 1's stream (0x581C4) is the active Elf run in standard attract (§6.2).
_DEMO_STREAM_P0 = [  # ROM 0x5818C, 56 bytes
    1, 243, 11, 115, 11, 227, 41, 243, 44, 227, 90, 243, 88, 227, 44, 115,
    22, 227, 255, 8, 139, 243, 44, 179, 47, 243, 112, 227, 58, 115, 22, 211,
    6, 179, 255, 11, 22, 211, 14, 179, 12, 243, 180, 243, 139, 115, 224, 243,
    22, 211, 44, 83, 55, 115, 0, 243,
]
_DEMO_STREAM_P1 = [  # ROM 0x581C4, 150 bytes -- active Elf stream
    1, 243, 255, 0, 8, 179, 255, 1, 144, 179, 40, 227, 16, 211, 8, 179,
    14, 147, 255, 2, 3, 147, 45, 243, 8, 147, 16, 227, 255, 3, 8, 227,
    8, 115, 16, 227, 8, 163, 16, 227, 48, 115, 6, 209, 30, 243, 12, 209,
    255, 4, 24, 211, 24, 115, 20, 211, 20, 115, 1, 227, 255, 5, 6, 225,
    30, 243, 63, 227, 24, 179, 60, 243, 88, 179, 50, 211, 20, 179, 60, 243,
    9, 179, 240, 243, 44, 243, 255, 6, 67, 179, 66, 243, 6, 113, 78, 243,
    6, 177, 86, 243, 6, 113, 30, 243, 16, 179, 1, 211, 1, 227, 255, 7,
    254, 32, 254, 3, 65, 243, 131, 243, 96, 227, 244, 243, 80, 227, 8, 115,
    24, 227, 32, 115, 16, 211, 121, 243, 212, 243, 104, 115, 255, 10, 240, 243,
    1, 242, 72, 83, 0, 243,
]
_DEMO_STREAM_P2 = [0, 243]  # ROM 0x5825A, 2 bytes (parking record)
_DEMO_STREAM_P3 = [  # ROM 0x5825C, 48 bytes
    1, 243, 11, 179, 22, 227, 30, 243, 44, 227, 90, 243, 99, 227, 11, 179,
    59, 227, 116, 243, 52, 113, 120, 243, 33, 115, 34, 243, 64, 227, 42, 115,
    255, 9, 180, 243, 139, 115, 253, 243, 3, 243, 88, 83, 33, 211, 0, 243,
]
_DEMO_STREAMS = [_DEMO_STREAM_P0, _DEMO_STREAM_P1, _DEMO_STREAM_P2, _DEMO_STREAM_P3]
# Standard attract runs player 1 (the Elf); character class 3 = Elf.
_DEMO_ACTIVE_PLAYER = 1
_DEMO_ELF_CLASS = 3

# Raw-input bit masks (active low; §6.2, §6.4).
_FIRE_BIT = 0x02
_MAGIC_BIT = 0x01
_DIRECTION_BITS = 0xF0


# =============================================================================
# main_logo_updcolors (0x4DCBA)
# =============================================================================

# ROM: merged game:0x4DCBA,game:0x4DE76 | Main logo update boundary delegates title sub-bodies but inlines score_screen_color_cycle's SCORES palette rotation; diagnostic timer is Python bookkeeping.
def main_logo_updcolors(state: GameState) -> None:
    """0x4DCBA -- palette-driven colour animation and title logo effects.

    TITLE delegates the exact nested timer and 0x910204/0x910332 writes to the
    game-owned color-RAM model. ``logo_color_timer`` remains only a diagnostic
    frame count for callers that observed the earlier migration.
    """
    state.logo_color_timer = (state.logo_color_timer + 1) & 0xFFFF
    if int(state.game_mode) == int(GameMode.SCORES):
        if (state.frame_counter & 0x0F) == 0:
            # 0x4DE8C-0x4DEAC preserves the last four words, shifts the
            # preceding twelve, and restores the saved group at the front.
            block = state.alpha_color_ram[144:160]
            state.alpha_color_ram[144:160] = block[-4:] + block[:-4]
    elif int(state.game_mode) == int(GameMode.TITLE):
        from .display import update_title_logo_colors

        update_title_logo_colors(state)
        _update_title_logo_motion(state)


# =============================================================================
# main_attract (0x44562)
# =============================================================================

# ROM: helper | Python signed-16-bit representation helper; no ROM callable.
def _signed_word(value: int) -> int:
    """Read a GameState counter the way the ROM reads its 16-bit RAM word.

    ``attract_timer`` (0x904B7C) is tested with ``tst.w``/``blt``, so the
    disabled sentinel ``0xFFFF`` that ``start_attract_to_game`` writes at
    0x4436C has to compare as -1, not 65535.
    """
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


# ROM: part game:0x44562 | Extracted NORMAL-mode out/selecting-player gate from main_attract.
def _select_phase_idle(state: GameState) -> bool:
    """0x4457C-0x445CE -- in NORMAL, is every player either out or selecting?

    The attract machine keeps running in ``game_mode`` 0 while the cabinet sits
    on the character-select screen: each player's status must be REMOVED (0) or
    SELECTING (0x10), otherwise somebody is actually playing and the machine is
    idle.
    """
    return all(
        p.status in (int(PlayerStatus.REMOVED), int(PlayerStatus.SELECTING))
        for p in state.players
    )


# ROM: direct game:0x44562 | Attract state-machine boundary; idle, interruption and expiry blocks are split into named Python functions.
def main_attract(state: GameState) -> None:
    """0x44562 -- the attract state machine (§6).

    Runs in the four attract screens and, per 0x4457C-0x445CE, in NORMAL while
    every player is still out or selecting.  It decrements the current screen
    timer (unless the 0xFFFF "disabled" sentinel is loaded), honours the
    one-second input lockout, restarts a screen on any interruption test, and on
    expiry either pages the legend, starts a session, or rotates to the next
    screen.
    """
    if state.game_mode > 0:
        return   # gameplay proper: the attract machine is idle (0x44576)

    mode = int(state.game_mode)
    if mode != int(GameMode.NORMAL) and mode not in _LOADED_TIMER:
        return
    if mode == int(GameMode.NORMAL) and not _select_phase_idle(state):
        return   # somebody is playing (0x445D0)

    if _signed_word(state.attract_timer) < 0:
        return   # disabled sentinel, e.g. straight after start_attract_to_game

    state.attract_timer -= 1                       # 0x445DA

    # 0x44984-0x449B6: NORMAL with no live players is the continue screen.
    # The prompt itself contains a four-space hole; once per full second this
    # tail writes the two-digit seconds value into that modeled alpha RAM.
    if (
        mode == int(GameMode.NORMAL)
        and state.levelnum_current != 1
        and state.attract_timer >= 0
        and state.attract_timer % 60 == 0
    ):
        write_alpha_decimal(
            state, 13, 14, state.attract_timer // 60, 2, 0x8000,
        )

    if mode != int(GameMode.NORMAL):
        threshold = _INPUT_THRESHOLD[mode]
        # The one-second lockout gates screen switching only: interruption tests
        # are armed once the timer drops below the threshold.
        if state.attract_timer < threshold:
            if _check_attract_interrupt(state, mode):
                return

    if state.attract_timer >= 0:
        return                     # 0x44860 ``tst.w (a0); bge`` -- not expired yet

    _attract_timer_expired(state, mode)


# ROM: part game:0x44562 | Extracted screen-expiry and legend/session rotation paths inside main_attract; 0x44860 is not an entry.
def _attract_timer_expired(state: GameState, mode: int) -> None:
    """0x44860-0x4491A -- what happens when the screen timer runs out."""
    state.logo_color_timer = 0                     # gauntpy's diagnostic count, no ROM word
    state.logo_cycle_timer = 0xFFFF                # 0x44866: bit 15 stops the logo's colour cycle

    if mode == int(GameMode.LEGEND):               # 0x4486E
        if state.attract_legend == 0:
            state.game_mode = int(GameMode.SCORES)  # 0x4487C
        else:
            # Page on to the next legend screen without restarting the screen
            # (0x44882-0x4489C, and the attract_legend != 2 skip at 0x44904).
            state.attract_legend -= 1
            state.attract_timer = _LOADED_TIMER[int(GameMode.LEGEND)]
            from .player_lifecycle import player_resetall

            player_resetall(state)
            load_legend_page(state)                # 0x4488C-0x4489C
            return
    elif mode == int(GameMode.NORMAL):             # 0x448A4
        # The character-select screen timed out. A player still holding health
        # means the cabinet owes them a game, so restart the session rather than
        # falling back into attract (0x448A8-0x448CE).
        if any(p.health for p in state.players):
            from .session import start_attract_to_game
            start_attract_to_game(state)           # 0x448CE
            return
        state.game_mode = int(GameMode.SCORES)     # 0x448D6: game_mode -= 1
    else:
        # Rotation is literally ``subq.w #1,game_mode`` (0x448D6):
        # SCORES -> TITLE -> DEMO -> LEGEND.
        state.game_mode = _NEXT_SCREEN[mode]
        if state.game_mode == int(GameMode.LEGEND):
            _enter_legend(state)

    start_attract_screen(state, int(state.game_mode))   # 0x4490E


# ROM: part game:0x44562 | Extracted legend setup shared by the rotation at 0x448DE-0x448F2 and the interruption at 0x447AC-0x447C4.
def _enter_legend(state: GameState) -> None:
    """0x448DE/0x447AC -- start from page 2, with the maze and panel cleared."""
    from .player_lifecycle import setup_infopanel

    state.game_mode = int(GameMode.LEGEND)
    state.attract_legend = 2                       # 0x448DE
    maze_hide(state)                               # 0x448E6
    setup_infopanel(state, -1)                     # 0x448EC-0x448F2


# ROM: part game:0x44414 | Extracted every-thirteenth-TITLE settings refresh from start_attract_screen: the stored pricing and settings word, nothing else.
def _refresh_operator_settings(state: GameState) -> None:
    """0x444A4-0x444C2 -- re-read the operator configuration every 13th TITLE.

    The ROM calls OS ``read_pricing`` (0x236) into ``two_player_mode`` and OS
    ``read_config_word(0xC)`` (0x1A8) into ``game_settings``, so a change made in
    the operator menu takes effect without a reboot. Those two words are all it
    reads: the high scores, the maze rotation and the games counter stay as RAM
    has them, and so does the settings cache (0x904B94), which only boot copies.
    A missing file leaves the live values alone, which is the factory-default
    case.
    """
    image = state.eeprom_storage.read()
    if image is None:
        return
    state.game_settings = image.game_settings & 0xFFFF           # 0x444B8-0x444C2
    if image.two_player_mode is not None:
        state.two_player_mode = image.two_player_mode & 0xFFFF   # 0x444AC-0x444B2


# ROM: direct game:0x44414 | Attract screen transition/dispatch boundary; display, legend and demo callees are not additional whole-body mappings.
# ROM: part game:0x4DA3E | Owns title_logo_init's full/short motion-program selection, with its palette and MOB construction split into separate helpers.
def start_attract_screen(state: GameState, mode: int) -> None:
    """0x44414 -- switch to an attract screen and load its timer (§6.1).

    Every screen change plays the change sound 0x01 and the theme fade 0x3C,
    resets the position counters to level 1 / maze 0 (0x4444E-0x4447A), and runs
    ``player_resetall`` (0x4446E) so a session that ended deep in the rotation
    cannot leak its heroes' inventory, powers, timers or status into the attract
    screens.  TITLE additionally counts screens: every 13th one would re-read the
    operator settings from EEPROM (0x4448E-0x444C2, WP-19's job) and, when
    settings bit 14 (attract sound) is set, plays the Gauntlet II theme.

    Per-screen *rendering* (high-score page, title logo, legend art) is WP-2's.
    """
    state.game_mode = mode
    if state.dialog_timer:                         # 0x44438-0x44448
        from .score import main_msgbox_countdown

        state.dialog_timer = 1
        main_msgbox_countdown(state)
    _sound_play(state, _SOUND_SCREEN_CHANGE)       # 0x4444E
    state.levelnum_current = _ATTRACT_LEVEL        # 0x4445A
    state.mazenum_current = _ATTRACT_MAZE          # 0x44462

    from .display import display_state_clear, pf_palette_clear, restore_alpha_color_ram
    from .player_lifecycle import player_resetall

    pf_palette_clear(state)                          # 0x44468
    player_resetall(state)                           # 0x4446E
    display_state_clear(state)                       # 0x44474
    restore_alpha_color_ram(state)                   # init_display common prefix
    _sound_play(state, _SOUND_THEME_FADE)          # 0x4447A
    state.attract_timer = _LOADED_TIMER.get(mode, 0x258)

    if mode == int(GameMode.TITLE):
        from ..maze import (
            load_attract_display_tilemap,
            load_attract_fixed_palette,
        )
        from .display import (
            init_alpha_color_ram,
            init_fixed_playfield_color_ram,
            init_title_logo_colors,
        )

        # attract_display (0x4438E) finishes with init_display(0x10, 0x10),
        # which restores alpha colors but deliberately skips playfield/MOB
        # palettes. The title routine then builds its own MOB display list.
        load_attract_display_tilemap(state)
        init_alpha_color_ram(state, initialize_mobs=False)
        fixed_palette = load_attract_fixed_palette()
        if fixed_palette is not None:
            init_fixed_playfield_color_ram(state, fixed_palette)
        state.attract_count = (state.attract_count + 1) & 0xFFFF   # 0x4448E
        if state.attract_count >= _TITLE_SETTINGS_REFRESH_CYCLE:   # 0x44498
            state.attract_count = 0
            _refresh_operator_settings(state)          # 0x444A4-0x444C2
        state.title_logo_full_program = state.title_intro_state == 0
        init_title_logo_colors(state)               # title_logo_init 0x444D2
        _init_title_logo_mobs(state)
        if (
            state.game_settings & _SETTINGS_ATTRACT_SOUND
            and state.title_intro_state == 0
        ):
            _sound_play(state, _SOUND_TITLE_THEME)
            state.title_intro_state = 2
        else:
            state.title_intro_state = (state.title_intro_state - 1) & 0xFFFF
    elif mode == int(GameMode.SCORES):                # 0x44502
        from .. import maze
        from .score import attract_highscores

        if maze.reset_and_load_level(                        # 0x4A140, 0x4A146
            state, state.levelnum_current, maze_number=_LEGEND_MAZE,
        ):
            _attract_level_setup(state)
        state.scroll_x = 9
        state.scroll_y = 5
        attract_highscores(state)              # attract_highscores 0x4450C
    elif mode == int(GameMode.DEMO):                  # 0x44514
        attract_demo_init(state)
    elif mode == int(GameMode.LEGEND):                # 0x4452C
        from .player_lifecycle import setup_infopanel

        state.attract_legend = 2
        maze_hide(state)                           # 0x44536
        setup_infopanel(state, -1)                 # 0x44542
        load_legend_page(state)                    # 0x44552


# ROM: direct game:0x449D4 | Recorded demo initialization boundary; maze acquisition has an explicit ROM-less fallback and gameplay callees remain delegated.
def attract_demo_init(state: GameState) -> None:
    """0x449D4 -- set up demo playback on the demo level (§6.3).

    Loads the demo maze (its walls, monsters, generators, and items), resets the
    frame counter, installs the recorded input streams (transcribed from ROM
    0x5818C+), and drops the scripted player 1 Elf in at the maze's PLAYERSTART.
    ``main_move_players`` then drives the demo through the identical input path
    the hardware would use, so the DEMO attract screen shows a real world with a
    hero moving through it.

    The 0xFE join records inside the streams (``FE 20`` = slot 0 as Wizard,
    ``FE 03`` = slot 3 as Warrior, both at ROM 0x58234/0x58236) are consumed by
    ``player_input._demo_playback``; acting on them -- writing ``player_character``,
    calling ``player_join``, and reloading that slot's pointer from the table at
    0x58098 (0x4A5B2-0x4A5DE) -- is WP-6's side of §6.2.
    """
    state.frame_counter = 0
    state.demo_active_player = _DEMO_ACTIVE_PLAYER
    for i in range(len(state.demo_streams)):
        state.demo_streams[i] = list(_DEMO_STREAMS[i])
    # 0x44A76 -- the demo has no random spawn draw; its generators run off this
    # countdown instead (``monster_spawning.handle_generate``'s negative-game_mode path).
    from .monster_spawning import GENERATOR_RETRY_RELOAD

    state.monster_generation_retry_timer = GENERATOR_RETRY_RELOAD

    from .. import maze
    from .player_input import demo_playback_start
    from .player_lifecycle import player_join, setup_infopanel

    maze_hide(state)                               # 0x449D8
    setup_infopanel(state, -1)                     # 0x449DE-0x449E4
    state.dialog_once_flags = 0                    # 0x449EC
    state.dialog_first_encounter_flags = 0         # 0x449F6

    # Player 1 is the Elf hero driving the standard demo (§6.3).
    elf = state.players[_DEMO_ACTIVE_PLAYER]
    elf.character = _DEMO_ELF_CLASS                # 0x44A26; player_join credits it (0x48A6A)

    # Load the demo maze and place the Elf, so the recorded inputs have a world
    # to move through. Guarded so a ROM-less environment still sets up the demo
    # state (it just has no maze). maze.reset_and_load_level resets the MOB table.
    if maze.reset_and_load_level(state, state.levelnum_current, maze_number=_DEMO_MAZE):
        _attract_level_setup(state)                     # 0x44A06
        # 0x449FC selects the demo's maze by bank alone: 0x904000 stays at attract's (0x44462).
        state.mazenum_current = _ATTRACT_MAZE
        player_join(state, _DEMO_ACTIVE_PLAYER)          # 0x44A32
    demo_playback_start(state, _DEMO_ACTIVE_PLAYER)      # 0x44A38-0x44A70


# =============================================================================
# Interruption test blocks (§6.4)
# =============================================================================

# ROM: part game:0x44562 | Extracted five attract input-interruption blocks.
def _check_attract_interrupt(state: GameState, mode: int) -> bool:
    """Run the five interruption tests; restart a screen on the first match.

    Each block restarts an *attract screen* -- it does not start a session.
    Entering gameplay is a separate path (``coincheck`` / ``main_start_game``)
    that runs every frame regardless of this lockout (§6.4).
    """
    # Block 1 (0x445E2, positions 1, 2): FIRE/MAGIC -> SCORES.
    if mode != int(GameMode.SCORES) and (
        _button_pressed(state, 1) or _button_pressed(state, 2)
    ):
        start_attract_screen(state, int(GameMode.SCORES))
        return True

    # Block 2 (0x44676, positions 0, 3): FIRE/MAGIC -> TITLE.
    if mode != int(GameMode.TITLE) and (
        _button_pressed(state, 0) or _button_pressed(state, 3)
    ):
        start_attract_screen(state, int(GameMode.TITLE))
        return True

    # Block 3 (0x446FC, positions 0, 3): joystick direction -> DEMO.
    if mode != int(GameMode.DEMO) and (
        _direction_pressed(state, 0) or _direction_pressed(state, 3)
    ):
        start_attract_screen(state, int(GameMode.DEMO))
        return True

    if not (_direction_pressed(state, 1) or _direction_pressed(state, 2)):
        return False

    # Block 4 (0x4474E, positions 1, 2): joystick direction -> LEGEND, from page 2.
    if mode != int(GameMode.LEGEND):
        _enter_legend(state)
        start_attract_screen(state, int(GameMode.LEGEND))
        return True

    # Block 5 (0x447DA, positions 1, 2, LEGEND only): the next page, or SCORES
    # when the last page has shown.
    if state.attract_legend > 0:
        state.attract_legend -= 1
        state.attract_timer = _LOADED_TIMER[int(GameMode.LEGEND)]
        from .player_lifecycle import player_resetall

        player_resetall(state)
        load_legend_page(state)
    else:
        start_attract_screen(state, int(GameMode.SCORES))
    return True


# ROM: part game:0x44562 | Extracted raw FIRE/paid-MAGIC predicates used by the main_attract interruption blocks.
def _button_pressed(state: GameState, position: int) -> bool:
    """FIRE (paid: or MAGIC) held at a raw-input position (active low; §6.4)."""
    raw = state.player_input_raw[position]
    mask = (_FIRE_BIT | _MAGIC_BIT) if state.two_player_mode else _FIRE_BIT
    return (raw & mask) != mask


# ROM: part game:0x44562 | Extracted raw directional predicate from main_attract's screen-interruption blocks.
def _direction_pressed(state: GameState, position: int) -> bool:
    """Any joystick direction held at a raw-input position (active low)."""
    raw = state.player_input_raw[position]
    return (raw & _DIRECTION_BITS) != _DIRECTION_BITS
