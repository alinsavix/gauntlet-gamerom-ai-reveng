"""Scoring, HUD, and dialogs -- WP-14.

The two numeric HUD renderers (``draw_player_score`` 0x45940 and
``draw_player_health`` 0x459A2) write the alpha (text) layer on real hardware.
The game-side routines here write those same attribute/glyph words into
``GameState.alpha_ram`` at their ROM call sites. The renderer consumes only that
display memory; it never re-derives content from live player state.

The panel geometry below is not invented: it is read straight off the ROM's own
drawing coordinates, disassembled from ``row76.bin`` (game address ``A`` maps to
file offset ``A - 0x40000``) --

* ``draw_player_score`` (0x45940) pushes ``display_decimal_value``
  (OS 0x260) ``(column 0x1D, row p*5+9, player_score[p], width 7, pad 1,
  player_text_palette_words[p])`` and then clears ``player_redraw`` bit 0.
* ``draw_player_health`` (0x459A2) writes the bonus multiplier as two alpha
  words at ``0x90503E + (row-1)*128`` (row ``p*5+8``, column 31) and pushes
  ``(column 0x25, row p*5+9, player_health[p], width 5, pad 1, attribute)``.
* ``setup_infopanel`` (0x452D0) clears 13 words per row starting 0x3A bytes
  into the row (columns 29-41), draws the character-name glyph run at column
  0x23, the SCORE/HEALTH label run at column 0x21, and "LEVEL " + a 3-digit
  level at row 6.
* ``player_inv_update`` (0x45ACA) fills 12 cells at column 30 of row ``p*5+10``.

Reference: ``doc/04_game_subsystems.md`` §10, §14, §25;
``doc/05_data_reference.md`` (0x57350 ``player_text_palette_words``, 0x57EBA
``factory_highscore_records``); ``doc/02_os_rom.md`` §8.1/§8.2 (``format_decimal``
padding mode: nonzero pads with **spaces**); ``doc/07_function_index.md``
(0x45940 / 0x459A2 / 0x49BD0 row and attribute notes);
``doc/generated/score_coin_dialog_contracts.csv``;
``book/08_what_a_quarter_buys.md``.
"""

from __future__ import annotations

from .. import romtext
from ..constants import GameMode, PlayerStatus
from ..coords import hpos_x, vpos_y
from ..state import NUM_PLAYERS, GameState
from .player_data import _SPEECH_CHARNAME_TBL
from ..alpha_memory import write_alpha_word
from .display import (
    alpha_index,
    alpha_word,
    clear_alpha_visible,
    fill_alpha_rect,
    maze_show as _clear_alpha_outside_panel,
    write_alpha_large_char,
    write_alpha_name_entry_large_char,
    write_alpha_large_text,
    write_alpha_decimal,
    write_alpha_glyphs,
    write_alpha_text,
)
from .sound import sound_play, sound_speech_play


# ROM: direct game:0x5214C | Named unsigned score/multiplier accumulation boundary with longword wrap and redraw latch.
def player_add_score_with_mult(
    state: GameState, player_index: int, base_score: int,
) -> None:
    """0x5214C -- multiply unsigned score/bonus words and add to a longword.

    The caller's base is narrowed at 0x52158 before MULU.W at 0x52176.
    ADD.L at 0x52178 wraps the score; ORI.B at 0x52182 sets only redraw bit
    zero. No high-score check or other game-state writes occur here.
    """
    player = state.players[player_index]
    award = (base_score & 0xFFFF) * (player.bonusmult & 0xFFFF)
    player.score = (player.score + award) & 0xFFFF_FFFF
    state.score_dirty[player_index] = 1


# score_star_picture_cycle / score_effect_picture_cycle_a/b -- ROM
# 0x576B6 / 0x576D2 / 0x576DA.  Transcribed byte-for-byte from row76.bin
# (28 B + 8 B + 8 B of big-endian words, ending exactly where
# ``shot_velocity_x`` starts at 0x576E2 -- doc/05_data_reference.md).
_TPORT_EFFECT_PICTURES = (
    0x0924, 0x0924, 0x092D, 0x092D, 0x0936, 0x0936, 0x093F,
    0x093F, 0x0948, 0x0948, 0x0951, 0x0951, 0x095A, 0x095A,
)
_PLAYER_IMPACT_PICTURES = (0x0EFC, 0x0EFC, 0x0FFC, 0x10FC)
_MONSTER_IMPACT_PICTURES = (0x1C5C, 0x1C5C, 0x1C60, 0x1C64)

#: ``tport_transition_pictures`` -- ROM 0x578F2, the twelve-word sparkle cycle
#: both transition loops step their animation MOB through (indices 0-11; the
#: sequence expands and contracts symmetrically). Transcribed from row76.bin.
_TPORT_TRANSITION_PICTURES = (
    0x1DCF, 0x1DD8, 0x1DE1, 0x1DEA, 0x1DF3, 0x1E00,
    0x1E00, 0x1DF3, 0x1DEA, 0x1DE1, 0x1DD8, 0x1DCF,
)


# ROM: part game:0x4715E | Extracted shared-effect expiry removal from main_score_update's third loop; no separate effect-removal entry identified.
def _remove_effect(state: GameState, channel: int) -> None:
    # 0x4740A-0x4742A: mob_depth_remove, then the picture alone is cleared. The H and V
    # words stay, as words the thief can read from past row 31 (0x5004C, cells 0x40D-0x410).
    state.mobs.depth_remove(0x0D + channel - 1)
    state.mobs.picture[0x0D + channel] = 0


# ROM: part game:0x4715E | Extracted per-channel effect-aging part of main_score_update.
def _advance_effect(state: GameState, channel: int) -> None:
    """Part 3 of 0x4715E -- age one occupied shared effect channel."""
    slot = 0x0D + channel
    picture = state.mobs.picture[slot]
    if picture == 0:
        return

    counter = (state.mob_effect_anim_counter[channel] + 1) & 0xFF
    state.mob_effect_anim_counter[channel] = counter
    if counter & 1:
        return

    frame = counter // 2
    if 0x0924 <= picture <= 0x095A:
        if frame >= len(_TPORT_EFFECT_PICTURES):
            _remove_effect(state, channel)
        else:
            state.mobs.picture[slot] = _TPORT_EFFECT_PICTURES[frame]
        return

    pictures = (
        _PLAYER_IMPACT_PICTURES
        if 0x0EFC <= picture <= 0x10FC
        else _MONSTER_IMPACT_PICTURES
    )
    if frame >= len(pictures):
        _remove_effect(state, channel)
    else:
        state.mobs.picture[slot] = pictures[frame]


# ---------------------------------------------------------------------------
# The info panel (§14.1/§14.2) -- ROM geometry and the latched draw model.
# ---------------------------------------------------------------------------

#: ``player_text_palette_words`` (ROM 0x57350, doc/05_data_reference.md): four
#: player-indexed alpha attribute words. Bit 15 = opaque, bit 14 = palette
#: bank, bits 13-10 = palette number (doc/01_hardware.md §9), so these select
#: palettes 4, 5, 6, 7 -- one per player, the RED/BLUE/YELLOW/GREEN identities
#: the ROM's own ``player_color_name_strings`` (0x57222) name.
PLAYER_TEXT_PALETTE_WORDS = (0xD000, 0xD400, 0xD800, 0xDC00)
# player_inv_update 0x45AFA-0x45B6E: keys and potions use separate alpha
# palette families, each advanced by player<<10.
KEY_PALETTE_WORDS = (0xE000, 0xE400, 0xE800, 0xEC00)
POTION_PALETTE_WORDS = (0xF000, 0xF400, 0xF800, 0xFC00)

#: Alpha grid: 64 words per row, leftmost 42 columns displayed
#: (doc/01_hardware.md §9). The info panel is the 13-column block
#: ``setup_infopanel``'s clear loop walks: ``a0 += 0x3A`` (29 words) then 13
#: words then ``a0 += 0x2C`` (22 words) = one 64-word row.
PANEL_COLUMN = 29
PANEL_WIDTH = 13
PANEL_LAST_COLUMN = PANEL_COLUMN + PANEL_WIDTH - 1     # 41, the last shown column

#: Panel header (the ``player_selector == -1`` pass): "LEVEL " at row 6 column
#: 0x1F and a 3-digit level number at row 6 column 0x25.
LEVEL_ROW = 6
LEVEL_LABEL_COLUMN = 0x1F
LEVEL_VALUE_COLUMN = 0x25
LEVEL_DIGITS = 3

#: Per-player block: ``d4 = p*5 + 7`` names its first row, and the routine
#: clears four rows from there.
PLAYER_BLOCK_STRIDE = 5
PLAYER_NAME_ROW = 7          # character-name glyph run, column 0x23
PLAYER_LABEL_ROW = 8         # SCORE/HEALTH label run, column 0x21
PLAYER_VALUE_ROW = 9         # the two numeric fields
PLAYER_INV_ROW = 10          # keys/potions, column 30 (pointers at ROM 0x5FC12)
PLAYER_BLOCK_ROWS = 4

PLAYER_NAME_COLUMN = 0x23
PLAYER_LABEL_COLUMN = 0x21
SCORE_COLUMN = 0x1D
SCORE_DIGITS = 7
HEALTH_COLUMN = 0x25
HEALTH_DIGITS = 5
BONUSMULT_COLUMN = 31        # 0x90503E -> byte 0x3E of the row -> word 31
IT_LABEL_COLUMN = 0x24       # 0x905048, two ASCII glyph cells between labels
INVENTORY_COLUMN = 30
INVENTORY_CELLS = 12
ALPHA_ROW_STRIDE = 64
# OS draw_string maps ASCII space to alpha glyph zero (0x2F68-0x2F70).
ALPHA_SPACE_GLYPH = 0
# player_inv_update 0x45B88-0x45BDC. The six power bits stamp complete
# attribute/glyph words around (not over) the character name on row p*5+7. 0x45B8C
# writes column 29 as it steps to the base, so column 29 is always blank.
POWER_ICON_COLUMNS = (41, 40, 33, 32, 31, 30)  # ROM 0x5732E + base column 30
POWER_ICON_WORDS = (                           # ROM 0x57334
    0x983B, 0x9D7A, 0xA0A2, 0xA49C, 0xA97B, 0xACA3,
)

#: Health redraw also fires below this value every time the player is selected,
#: which is what makes the low-health warning pulse (§14.2).
HEALTH_PULSE_THRESHOLD = 0xC8

#: Low-health dim: ``draw_player_health`` tests ``player_state_timer & 0xF``
#: against 8 and, on the dim half (and only while the timer is not its 0xFFFF
#: idle sentinel and the player has a live MOB), subtracts 0x1000 from the
#: attribute word. An invulnerable player instead gets -0x2000.
LOW_HEALTH_PULSE_MASK = 0xF
LOW_HEALTH_DIM_PHASE = 8
STATE_TIMER_IDLE = 0xFFFF
#: ``game_settings`` bit 10, the reduced-text selector (doc/05 §1.10).
_GSETTING_SHORT_TEXT = 0x0400
ATTR_LOW_HEALTH_SHIFT = -0x1000
ATTR_INVULN_SHIFT = -0x2000


# ROM: part os:0x2ABE | OS format_decimal's space-padded field behavior expressed as a Python string; no zero-padding option, unsigned ABI or NUL destination buffer.
def format_field(value: int, width: int) -> str:
    """OS ``format_decimal`` (0x2ABE) with padding mode 1: right-aligned in
    ``width`` columns, padded with **spaces**, not zeroes (doc/02_os_rom.md
    §8.1). Both HUD numbers are drawn that way; a value too wide for the field
    keeps its low ``width`` digits, matching the fixed-width alpha cells.
    """
    text = str(max(0, int(value)))
    return text[-width:].rjust(width)


# ROM: helper | Accessor for the Python diagnostic information-panel shadow; not a ROM service.
def info_panel(state: GameState):
    """The info-panel shadow (``state.info_panel``, VRAM 0x905000).

    A plain accessor kept for call-site readability -- the panel is a real,
    default-constructed ``GameState`` field (``state.InfoPanel``), so there is
    nothing to create here.
    """
    return state.info_panel


# ROM: part game:0x452D0 | Extracted opaque per-player background cells from setup_infopanel.
def write_player_panel_background(state: GameState, player_index: int) -> None:
    """Write setup_infopanel's opaque player-colored space cells to alpha RAM."""
    attribute = PLAYER_TEXT_PALETTE_WORDS[player_index]
    first = player_index * PLAYER_BLOCK_STRIDE + PLAYER_NAME_ROW
    for row in range(first, first + PLAYER_BLOCK_ROWS):       # 0x4549C-0x454B4
        start = row * ALPHA_ROW_STRIDE + PANEL_COLUMN
        state.alpha_ram[start:start + PANEL_WIDTH] = [
            alpha_word(attribute, ALPHA_SPACE_GLYPH)
        ] * PANEL_WIDTH


# ROM: part game:0x452D0 | Extracted ordinary-level versus bonus-room header branch of setup_infopanel.
def write_info_panel_header(state: GameState) -> None:
    """Write setup_infopanel's ordinary or bonus-room header."""
    fill_alpha_rect(
        state, PANEL_COLUMN, 0, PANEL_WIDTH, LEVEL_ROW + 1,
        alpha_word(0x8000),
    )
    from .display import TextDescriptor, display_text

    if state.mazenum_current < 0x68:
        # 0x4532A: one descriptor chain (0x57628 -> 0x575FC), a row each.
        from .display import text_chain

        display_text(state, text_chain(
            ("".join(map(chr, glyphs)), 30, row)
            for row, glyphs in enumerate(romtext.DUNGEON_HEADER_GLYPHS)
        ), 0x9400)
        write_alpha_text(
            state, LEVEL_LABEL_COLUMN, LEVEL_ROW, romtext.TEXT_LEVEL, 0x8000,
        )
        write_alpha_decimal(
            state, LEVEL_VALUE_COLUMN, LEVEL_ROW, state.levelnum_current,
            LEVEL_DIGITS, 0x8000,
        )
    else:
        # setup_infopanel 0x45314-0x4537C: after the seven-row clear, the
        # 0x5758E descriptor writes only TIME: at alpha column 34, row 1.
        display_text(state, TextDescriptor(34, 1, romtext.TEXT_TIME), 0x8000)


# ROM: direct game:0x4529A | Maze-hide alpha rewrite boundary; reuses the maze-show clear operation and fills the information-panel region.
def maze_hide(state: GameState) -> None:
    """Port maze_hide's complete alpha-RAM rewrite at 0x4529A-0x452CA."""
    _clear_alpha_outside_panel(state)
    fill_alpha_rect(
        state, PANEL_COLUMN, 0, PANEL_WIDTH, 30, alpha_word(0x8000),
    )


# ROM: part game:0x452D0 | Extracted player identity and SCORE/HEALTH label writes from setup_infopanel.
def write_player_panel_static(state: GameState, player_index: int) -> None:
    """Write one setup_infopanel identity/label block into alpha VRAM."""
    write_player_panel_background(state, player_index)
    base = player_index * PLAYER_BLOCK_STRIDE
    attribute = PLAYER_TEXT_PALETTE_WORDS[player_index]
    klass = int(state.players[player_index].character) & 3
    write_alpha_glyphs(
        state, PLAYER_NAME_COLUMN, base + PLAYER_NAME_ROW,
        romtext.CHARACTER_HUD_GLYPHS[klass], attribute,
    )
    write_alpha_glyphs(
        state, PLAYER_LABEL_COLUMN, base + PLAYER_LABEL_ROW,
        (*romtext.LABEL_SCORE_GLYPHS, 0x20, 0x20,
         *romtext.LABEL_HEALTH_GLYPHS),
        attribute,
    )


# ROM: direct game:0x45ACA | Renamed player_inv_update boundary for inventory/power glyphs, including the DEMO skip of the key/potion row.
def write_player_inventory(state: GameState, player_index: int) -> None:
    """player_inv_update's key/potion row and six power-up icon cells.

    In DEMO (0x45AD6) the ROM skips the key/potion row (0x45AE4-0x45B76) and
    only refreshes the power-up icons from 0x45B78.
    """
    player = state.players[player_index]
    if state.game_mode != int(GameMode.DEMO):
        row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_INV_ROW
        keys = min(max(0, player.keysnum), INVENTORY_CELLS)
        potions = min(max(0, player.potionsnum), INVENTORY_CELLS - keys)
        blanks = INVENTORY_CELLS - keys - potions
        words = (
            [alpha_word(KEY_PALETTE_WORDS[player_index], romtext.GLYPH_KEY)] * keys
            + [alpha_word(PLAYER_TEXT_PALETTE_WORDS[player_index])] * blanks
            + [alpha_word(POTION_PALETTE_WORDS[player_index], romtext.GLYPH_POTION)]
            * potions
        )
        start = row * ALPHA_ROW_STRIDE + INVENTORY_COLUMN
        state.alpha_ram[start:start + INVENTORY_CELLS] = words
    power_row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_NAME_ROW
    state.alpha_ram[power_row * ALPHA_ROW_STRIDE + PANEL_COLUMN] = 0x8000
    for bit, (column, word) in enumerate(zip(POWER_ICON_COLUMNS, POWER_ICON_WORDS)):
        state.alpha_ram[power_row * ALPHA_ROW_STRIDE + column] = (
            word if player.powers & (1 << bit) else 0x8000
        )


# ROM: part game:0x452D0 | The health-per-coin and minimum-coin lines at 0x4539A-0x4546A.
def write_pricing_lines(state: GameState) -> None:
    """The bottom of the panel: what a coin buys, or free play's health."""
    from .session import _HEALTH_PER_COIN_TABLE

    from .display import TextDescriptor, display_text

    paid = state.two_player_mode
    display_text(state, TextDescriptor(30, 28, romtext.TEXT_PRICE_HEALTH), 0x8000)  # 0x453A6: 0x575C2
    if paid:
        display_text(state, TextDescriptor(33, 27, romtext.TEXT_ONE_COIN), 0x8000)   # 0x5759C
    else:
        display_text(state, TextDescriptor(30, 27, romtext.TEXT_FREE_PLAY), 0x8000)  # 0x575AE
    index = state.game_settings & 0x1F if paid else 0x1F
    write_alpha_decimal(state, 30, 28, _HEALTH_PER_COIN_TABLE[index], 4, 0x8000)
    if paid:
        coins = ((state.game_settings & 0x300) >> 8) + 1
        if coins > 1:
            display_text(state, TextDescriptor(33, 29, romtext.TEXT_COIN_MIN), 0x8400)  # 0x45446: 0x5757C
            write_alpha_decimal(state, 31, 29, coins, 1, 0x8400)


# ROM: part game:0x452D0 | setup_infopanel's per-player status-text chain at 0x4554E-0x457AE.
def write_player_panel_status(state: GameState, player_index: int) -> None:
    """Write the status line setup_infopanel picks at 0x4554E-0x457AE.

    The first matching branch wins: ON LEVEL for a hero waiting on the next
    level, GAME OVER, INSERT COIN whenever the hero has no health or the game
    is the demo (unless bit 10 of ``game_settings`` asks for less text),
    ADD n COIN(S) while coins-to-start is not yet met, SELECT HERO, and PRESS
    START. A playing demo hero therefore shows INSERT COIN on this row.
    """
    from .eeprom import coins_to_start

    player = state.players[player_index]
    row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_INV_ROW
    attribute = PLAYER_TEXT_PALETTE_WORDS[player_index]
    mode = int(state.game_mode)
    demo = mode == int(GameMode.DEMO)
    no_mob = not player.mob_slot
    if no_mob and mode >= 0 and player.status in (
        int(PlayerStatus.ALIVE_NEXT), int(PlayerStatus.SECRET_NAME_ENTRY),
    ):                                                          # 0x4554E
        write_alpha_text(state, 30, row, romtext.TEXT_ON_LEVEL, attribute - 0x1000)
        write_alpha_decimal(state, 39, row, state.level_next, 3, attribute)
        return
    if (
        no_mob and mode >= 0 and not player.health
        and player.state_timer != STATE_TIMER_IDLE
    ):                                                          # 0x455D8
        write_alpha_text(state, PANEL_COLUMN, row, romtext.TEXT_GAME_OVER, attribute - 0x1000)
        return
    if (not player.health or demo) and state.two_player_mode:  # 0x45628
        if not state.game_settings & _GSETTING_SHORT_TEXT:      # 0x4564C
            write_alpha_text(
                state, PANEL_COLUMN, row, romtext.TEXT_INSERT_COIN, attribute - 0x1000,
            )
        return
    unplaced = (no_mob and player.status != int(PlayerStatus.ALIVE_NEXT)) or demo
    if unplaced and state.two_player_mode:                      # 0x45682
        needed = coins_to_start(state) - player.coin_count      # 0x456BA-0x456D8
        if needed > 0:
            text = romtext.TEXT_ADD_COINS if needed > 1 else romtext.TEXT_ADD_COIN
            write_alpha_text(state, PANEL_COLUMN, row, text, attribute - 0x2000)
            write_alpha_decimal(state, 35, row, needed, 1, attribute - 0x2000)
            return
    if player.status == int(PlayerStatus.SELECTING):           # 0x4573C
        write_alpha_text(state, PANEL_COLUMN, row, romtext.TEXT_SELECT_HERO, attribute - 0x2000)
    elif unplaced:                                              # 0x45760
        write_alpha_text(state, PANEL_COLUMN, row, romtext.TEXT_PRESS_START, attribute - 0x2000)


# ROM: part game:0x45866 | The announcement at 0x458BC-0x458FE: the new holder's name, then 0xD4 if nobody held IT or 0xD3 if someone did.
def player_it_announce(state: GameState, player_index: int) -> None:
    """Call before ``player_it`` changes: both tests read the old holder (0x45872, 0x458E6)."""
    if player_index == state.player_it:
        return
    character = state.players[player_index].character & 0x03
    sound_play(state, _SPEECH_CHARNAME_TBL[character + player_index * 4])  # 0x458E0
    sound_play(state, 0xD4 if state.player_it == 0xFFFF else 0xD3)         # 0x458FE


# ROM: direct game:0x4590E | Writes the two blank cells of one hero's IT label in the panel attribute.
def player_it_label_clear(state: GameState, player_index: int) -> None:
    """0x4590E -- blank one hero's IT label: glyph 0 in ``0xD000 | player << 10``, twice."""
    row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_LABEL_ROW
    write_alpha_glyphs(state, IT_LABEL_COLUMN, row, (0, 0), PLAYER_TEXT_PALETTE_WORDS[player_index])


# ROM: direct game:0x45866 | IT label set and announcement, skipped whole for the current holder.
def player_it_label_set(state: GameState, player_index: int) -> None:
    """0x45866 -- write "IT" in the new holder's panel and announce it.

    Called before ``player_it`` changes. For the hero who already holds IT it does nothing
    (0x45872-0x4587A), so a holder tagged again keeps the blank the clear just wrote.
    """
    if player_index == state.player_it:
        return
    row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_LABEL_ROW
    write_alpha_glyphs(state, IT_LABEL_COLUMN, row, romtext.LABEL_IT_GLYPHS,
                       0xB000 | (player_index << 10))                                # 0x4589E-0x458BA
    player_it_announce(state, player_index)


# ROM: part game:0x45866,game:0x4590E | Combines only the IT-label set/clear glyph portions across players; player_it_announce owns player_it_label_set's sounds, so not two whole-callable implementations.
def write_it_labels(state: GameState) -> None:
    """Synchronize player_it_label_set's two literal glyph cells."""
    for player_index in range(NUM_PLAYERS):
        if state.players[player_index].status in (
            int(PlayerStatus.DYING), int(PlayerStatus.SECRET_NAME_ENTRY),
        ):
            continue
        row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_LABEL_ROW
        is_it = state.player_it == player_index
        # player_it_label_set 0x4589E writes 0xB000 | player_index<<10,
        # independently of the ordinary red/blue/yellow/green text palettes.
        # Clearing the label restores the normal panel attribute.
        attribute = (
            0xB000 | (player_index << 10)
            if is_it else PLAYER_TEXT_PALETTE_WORDS[player_index]
        )
        glyphs = romtext.LABEL_IT_GLYPHS if is_it else (0, 0)
        write_alpha_glyphs(state, IT_LABEL_COLUMN, row, glyphs, attribute)


# ---------------------------------------------------------------------------
# High-score table (§10.3, highscore_table_init 0x49BD0)
# ---------------------------------------------------------------------------

#: ``factory_highscore_records`` -- ROM 0x57EBA, 40 eight-byte records
#: ``{uint32_be score, char initials[3], uint8 zero}`` arranged as four
#: character-class lists of ten, because ``highscore_table_init`` indexes them
#: with ``class * 0x50 + rank * 8`` (doc/05_data_reference.md; transcribed from
#: row76.bin, which starts the block with score 0x1F40 = 8000 and initials
#: "AWC"). This is what a factory-fresh cabinet shows on its SCORES attract
#: screen.
FACTORY_HIGHSCORE_RECORDS: tuple[tuple[tuple[int, str], ...], ...] = (
    (   # Warrior
        (8000, "AWC"), (7600, "CJS"), (7200, "PAT"), (6800, "GDC"), (6400, "JDM"),
        (6000, "JG "), (5600, "RRC"), (5200, "JLR"), (4800, "TJK"), (4400, "DP "),
    ),
    (   # Valkyrie
        (8000, "RPA"), (7600, "JMR"), (7200, "RSA"), (6800, "MHW"), (6400, "TDL"),
        (6000, "BLK"), (5600, "MWC"), (5200, "SAK"), (4800, "TJG"), (4400, "GSF"),
    ),
    (   # Wizard
        (8000, "GAT"), (7600, "JRM"), (7200, "LCH"), (6800, "DSS"), (6400, "MRJ"),
        (6000, "DAY"), (5600, "MTH"), (5200, "SBH"), (4800, "CMH"), (4400, "SAL"),
    ),
    (   # Elf
        (8000, "T H"), (7600, "APK"), (7200, "BCG"), (6800, "BWH"), (6400, "BEA"),
        (6000, "BEM"), (5600, "MJS"), (5200, "JBD"), (4800, "SP "), (4400, "TRS"),
    ),
)

#: Ranks per class list (``read_high_score_entry`` returns 0 above rank 9).
HIGHSCORE_RANKS = 10


# ROM: direct game:0x49BD0 | Factory high-score bank initialization boundary using Python ladders; physical EEPROM reads are outside this body.
def highscore_table_init(state: GameState) -> None:
    """0x49BD0 -- seed the high-score banks from the ROM factory lists.

    The original reads the EEPROM through the OS high-score APIs and, "when the
    high-score banks are empty, copies the four class-specific ten-entry
    factory lists from ROM 0x57EBA" (doc/07_function_index.md). An empty
    ``state.high_scores[c]`` is that "bank is empty" condition, so this fills
    exactly the banks the EEPROM did not supply and leaves any restored ladder
    alone -- which is what lets an EEPROM load run before this call.

    ``GSETTING_SCORE_RESET`` is what asks for a reset: set by ``_player_dies`` after
    2000 games, and carried by the factory word. 0x49BEE-0x49C1C blanks each
    ladder's top entry, so the fill below replaces all ten, and 0x49CC0 clears the bit.
    A ladder whose fifth entry is blank is refilled from there (0x49C5E).
    """
    from .eeprom import GSETTING_SCORE_RESET

    reset = state.game_settings & GSETTING_SCORE_RESET
    _fill_ladders(state, reset=bool(reset))
    if reset:
        state.game_settings &= ~GSETTING_SCORE_RESET & 0xFFFF
        # An unprogrammed part has nothing to reset; anything else must lose the
        # bit at once, or the next power-on would wipe the ladders again.
        if state.eeprom_storage.read() is None:
            state.eeprom_settings_cache = state.game_settings
        else:
            state.eeprom_write_timer = 1


# ROM: part game:0x49BD0 | Factory-fill loop at 0x49C24-0x49CB2, shared with Python's lazy ladder accessor.
def _fill_ladders(state: GameState, *, reset: bool = False) -> None:
    """0x49C24-0x49CB2 -- fill each ladder from its first blank entry."""
    for character, records in enumerate(FACTORY_HIGHSCORE_RECORDS):
        ladder = state.high_scores[character]
        if reset or not ladder or not ladder[0][0]:
            first = 0
        elif len(ladder) > 4 and not ladder[4][0]:
            first = 4
        else:
            continue
        state.high_scores[character] = ladder[:first] + [
            (value, initials) for value, initials in records[first:]
        ]


# ROM: helper | Lazily initialized Python ladder accessor; does not implement OS read_high_score_entry's indexed packed-record expansion.
def high_scores(state: GameState) -> list[list[tuple[int, str]]]:
    """The live per-class high-score ladders, seeded on first use.

    ``high_scores(state)[character][rank]`` is ``(score, initials)``, ranks 0-9
    best first -- the shape ``read_high_score_entry`` (OS 0x1AE) exposes.
    """
    if any(not ladder for ladder in state.high_scores):
        _fill_ladders(state)
    return state.high_scores


#: The maze behind the high scores, which the legend uses too.
_SCORES_MAZE = 0x67


# ROM: direct game:0x4A124 | High-score attract-page drawing boundary; delegates number/string primitives.
def attract_highscores(state: GameState) -> None:
    """attract_highscores (0x4A124): its maze, and its complete alpha page."""
    from .. import maze

    state.mazenum_current = _SCORES_MAZE                          # 0x4A134
    if maze.maze_select_bank(state, _SCORES_MAZE):                # 0x4A140
        maze.load_selected_level(state)                           # 0x4A146-0x4A160
    state.scroll_x = 9                                            # 0x4A166
    state.scroll_y = 5                                            # 0x4A16E
    clear_alpha_visible(state)
    column, row = romtext.TEXT_SCORE_PER_COIN_POS
    write_alpha_large_text(state, column, row, romtext.TEXT_SCORE_PER_COIN, 0)
    ladders = high_scores(state)
    for klass, header_column, header_row in romtext.HIGHSCORE_QUADRANTS:
        attribute = 0x5000 + (klass << 10)
        write_alpha_large_text(
            state, header_column, header_row,
            romtext.CHARACTER_NAME_PLURALS[klass], attribute,
        )
        entry_column = 24 if klass >= 2 else 2
        entry_row = 19 if klass in (1, 2) else 3
        for rank, (value, initials) in enumerate(ladders[klass][:HIGHSCORE_RANKS]):
            rank_text = f"#{rank + 1}" if rank == 9 else f" #{rank + 1}"
            write_alpha_text(
                state, entry_column, entry_row + rank,
                f"{rank_text} {(initials + '   ')[:3]}", attribute,
            )
            write_alpha_decimal(
                state, entry_column + 9, entry_row + rank,
                value, 7, attribute,
            )


# ROM: helper | One initial of the entry panel, as 0x49F14, 0x49FF2, 0x4A05C and the loop at 0x4A418-0x4A42E hand it to name_entry_draw_large_char (0x4A44A).
def draw_initial(state: GameState, player_index: int, offset: int, attribute: int) -> None:
    code = state.players[player_index].initials[offset]
    character = "\b" if code == 0x08 else chr(code or 0x20)
    write_alpha_name_entry_large_char(state, 36 + offset * 2, player_index * 5 + 9, character, attribute)


# ROM: direct game:0x4A2CA | Per-player score/rank/initials display boundary; large-character drawing is delegated, not a body of the separate small-character routine.
def draw_player_initials_entry(state: GameState, player_index: int) -> None:
    """Port draw_player_initials_entry 0x4A2CA into alpha RAM."""
    player = state.players[player_index]
    attribute = PLAYER_TEXT_PALETTE_WORDS[player_index]
    row = player_index * 5 + 7
    write_alpha_text(state, 29, row, "  Enter your ", attribute - 0x1000)
    write_alpha_text(state, 29, row + 1, "   initials: ", attribute - 0x1000)
    write_alpha_decimal(
        state, 29, row + 2, player.score_per_coin, 7, attribute,
    )
    rank = player.highscore_rank
    rank_text = "#10" if rank == 9 else f" #{rank + 1}"      # 0x4A398-0x4A3C6
    write_alpha_text(state, 32, row + 3, rank_text, attribute - 0x1000)
    for offset in range(3):                                  # 0x4A418-0x4A42E
        draw_initial(
            state, player_index, offset,
            attribute - 0x1000 if offset == player.initials_cursor else attribute,
        )


# ROM: part game:0x54EC6 | Prompt and editable-buffer drawing extracted from secret_getname; no input/session orchestration or small-character control routine.
def write_secret_name_entry(state: GameState, player_index: int) -> None:
    """Write secret_getname's prompt and 29-character editable buffer."""
    row = player_index * 5 + 7
    cursor = state.players[player_index].initials_cursor
    write_alpha_large_text(state, 4, 1, "ENTER YOUR", 0x8000)
    from .display import TextDescriptor, display_text

    display_text(state, TextDescriptor(3, 4, "'LAST-NAME FIRST-NAME'"), 0x8000)   # 0x54FB6: 0x5DA2A
    for offset, code in enumerate(state.secret_name_buffer[:29]):
        attribute = 0xB000 + player_index * 0x0400
        if offset != cursor:
            attribute += 0x1000
        write_alpha_glyphs(state, offset, row, (code,), attribute)


# ROM: direct game:0x554B6 | name_entry_draw_char: one name cell, with a space blank only in the 0xD000-0xDC00 palettes and backspace as glyph 0x3B.
def secret_name_draw_char(state: GameState, player_index: int, offset: int, attribute: int) -> None:
    """0x554B6 -- redraw one cell of the secret winner's name.

    The character goes to the alpha cell as its raw code, except that a space is
    blank (glyph 0) only in the 0xD000-0xDC00 palettes (0x554CA-0x554E0) and a
    backspace shows glyph 0x3B (0x554E4-0x554EA). So the cursor's space, in the
    0xB000 family, shows the raw 0x20 glyph.
    """
    code = state.secret_name_buffer[offset] & 0xFF
    if code == 0x20 and 0xD000 <= attribute <= 0xDC00:
        code = 0
    elif code == 0x08:
        code = 0x3B
    row = player_index * 5 + 7
    if 0 <= offset < 64:
        write_alpha_word(state, alpha_index(offset, row), alpha_word(attribute, code))


# ROM: part game:0x54FE8 | Result-page drawing portion of secret_name_entry_update, not its full editing/contest workflow.
def write_secret_code_result(state: GameState, player_index: int) -> None:
    """Write secret_name_entry_update's contest-code result page."""
    row = player_index * 5 + 7
    attribute = 0x8400 + player_index * 0x0400
    # 0x5528A-0x552DA blank the name row and the row two below it.
    fill_alpha_rect(state, 0, row, 29, 1, alpha_word(0x8000))
    fill_alpha_rect(state, 0, row + 2, 29, 1, alpha_word(0x8000))
    write_alpha_large_text(state, 1, 1, "REMEMBER YOUR", 0x8000)
    write_alpha_large_text(state, 3, 4, "SECRET CODE", 0x8000)
    write_alpha_text(state, 10, row + 2, "TASK", attribute)
    write_alpha_decimal(
        state, 15, row + 2, state.secret_trick_id - 0x50, 2, attribute,
    )
    # 0x5534C-0x553B2: the contest lines are in the plain 0x8000 palette.
    write_alpha_text(state, 2, row + 3, "SEND CONTEST ENTRY FORM", 0x8000)
    write_alpha_text(state, 2, row + 4, " TO ATARI GAMES CORP.  ", 0x8000)
    write_alpha_text(state, 2, row + 5, " CONTEST ENDS 12/19/86 ", 0x8000)
    for offset, character in enumerate(state.secret_code):
        write_alpha_name_entry_large_char(
            state, 7 + offset * 2, row, character, attribute,
        )


# ROM: direct os:0x3F68 | OS rank_high_score boundary on typed ladders; omits the documented out-of-24-bit error path. Public veneer is 0x1C6, not a second implementation.
def rank_high_score(state: GameState, character: int, value: int) -> int:
    """OS ``rank_high_score`` (0x1C6) -- where ``value`` would place in that
    class's ladder: rank 0-9, or ``HIGHSCORE_RANKS`` when it does not rank.

    §10.3: ``highscore_check`` (0x49D0E) passes the player's 24-bit
    **score-per-coin** value, not the raw score.
    """
    if value > 0xFFFFFF:                                  # 0x3FAC: no table holds more
        return -1
    ladder = high_scores(state)[character & 3]
    for rank, (entry_value, _initials) in enumerate(ladder):
        if value > entry_value:
            return rank
    return HIGHSCORE_RANKS


# ROM: part os:0x3A7E | Only expanded-ladder insertion/shift portion of the OS writer; base-40 encoding, physical record storage, region queuing and error returns are not here.
def write_high_score_entry(
    state: GameState, character: int, rank: int, value: int, initials: str
) -> None:
    """OS ``write_high_score_entry`` (0x1B4) -- insert at ``rank``, shifting
    the class's records down and dropping the tenth."""
    if not 0 <= rank < HIGHSCORE_RANKS:
        return
    ladder = high_scores(state)[character & 3]
    ladder.insert(rank, (value, (initials + "   ")[:3]))
    del ladder[HIGHSCORE_RANKS:]


# ---------------------------------------------------------------------------
# The two numeric HUD writers (§14.2). They retain the diagnostic panel latch
# and synchronously write the same words to alpha VRAM.
# ---------------------------------------------------------------------------

# ROM: direct game:0x45940 | Score-field display boundary; also updates a Python diagnostic shadow.
def draw_player_score(state: GameState, player_index: int) -> None:
    """``draw_player_score`` (0x45940) -- 7-digit score via OS 0x260.

    Column 0x1D, row ``player_index * 5 + 9``, field width 7, padding mode 1,
    attribute ``player_text_palette_words[player_index]``. Clears
    ``player_redraw`` bit 0 (0x45992).
    """
    state.score_dirty[player_index] = 0
    field = info_panel(state).players[player_index]
    field.score = state.players[player_index].score
    field.score_attr = PLAYER_TEXT_PALETTE_WORDS[player_index]
    field.score_drawn = True
    write_alpha_decimal(
        state, SCORE_COLUMN,
        player_index * PLAYER_BLOCK_STRIDE + PLAYER_VALUE_ROW,
        field.score, SCORE_DIGITS, field.score_attr,
    )


# ROM: part game:0x459A2 | Extracted low-health/acid palette selection inside draw_player_health; cited 0x45A32 is an interior site.
def _health_attribute(state: GameState, player_index: int) -> int:
    """The attribute word ``draw_player_health`` passes to OS 0x260.

    Disassembly of 0x45A32-0x45A88: the dim half of the low-health pulse is
    ``(player_state_timer & 0xF) < 8``, and it only dims while that timer is
    not its 0xFFFF idle sentinel *and* the player still has a live MOB
    (``active_mob_ids[p] != 0``). Failing that, an invulnerable player
    (``0x905F40[p] > 0``) shifts by -0x2000 instead.
    """
    player = state.players[player_index]
    attr = PLAYER_TEXT_PALETTE_WORDS[player_index]
    timer = player.state_timer & 0xFFFF
    if (
        (timer & LOW_HEALTH_PULSE_MASK) < LOW_HEALTH_DIM_PHASE
        and timer != STATE_TIMER_IDLE
        and player.mob_slot
    ):
        return attr + ATTR_LOW_HEALTH_SHIFT
    if player.invuln_timer > 0:
        return attr + ATTR_INVULN_SHIFT
    return attr


# ROM: direct game:0x459A2 | Health/multiplier field display boundary; palette selection is extracted.
def draw_player_health(state: GameState, player_index: int) -> None:
    """``draw_player_health`` (0x459A2) -- bonus multiplier + 5-digit health.

    The multiplier occupies alpha columns 31-32 of row ``p*5+8`` and is only
    written when it is greater than one (otherwise those two cells are blanked
    with the player's own attribute word); the health field is column 0x25,
    row ``p*5+9``, width 5, padding mode 1. Clears ``player_redraw`` bit 1
    (0x45ABA).
    """
    state.health_dirty[player_index] = 0
    player = state.players[player_index]
    field = info_panel(state).players[player_index]
    field.health = player.health
    field.bonusmult = player.bonusmult
    field.health_attr = _health_attribute(state, player_index)
    field.health_drawn = True
    row = player_index * PLAYER_BLOCK_STRIDE + PLAYER_LABEL_ROW
    if player.bonusmult > 1:
        bonus_attr = 0xC000 + (player_index << 10)
        write_alpha_glyphs(
            state, BONUSMULT_COLUMN, row,
            (ord(str(min(player.bonusmult, 9))), ord("x")), bonus_attr,
        )
    else:
        write_alpha_glyphs(
            state, BONUSMULT_COLUMN, row, (0, 0),
            PLAYER_TEXT_PALETTE_WORDS[player_index],
        )
    write_alpha_decimal(
        state, HEALTH_COLUMN, row + 1, field.health, HEALTH_DIGITS,
        field.health_attr,
    )


# ---------------------------------------------------------------------------
# Dialogs (§10.4). The message-box text lives on GameState, so the renderer
# draws what the game actually said.
# ---------------------------------------------------------------------------

#: Message records reached through the pointer table at ROM 0x5A200, indexed by
#: the *bit number* of the encounter mask. Each ROM record is three longword
#: line pointers (a NULL pointer ends the box early), transcribed here as the
#: lines themselves. The ROM pads each line to a fixed width so the box centres
#: without measuring; the padding is kept.
#: The shared second line of records 8-15, ROM string 0x59D80. Its identity --
#: not the record number -- is what 0x4C63C tests (``cmp.l #$59D80,4(a3)``)
#: before drawing the numeric field, so the port compares the same way.
DIALOG_NUMERIC_LINE = "  PLAYER LOSES    HEALTH  "
#: 0x4C654-0x4C674: ``display_number(column + 0xF, row, value, 2, 1, attr)``.
DIALOG_NUMERIC_COLUMN = 0x0F
DIALOG_NUMERIC_WIDTH = 2

DIALOG_MESSAGES: tuple[tuple[str, ...], ...] = (
    (" FOOD:  HEALTH ", " INCREASED BY  ", "       100     "),
    (" SOME FOOD ", " DESTROYED ", " BY SHOTS  "),
    (" INSERT COINS FOR ", "   MORE HEALTH    "),
    (" SAVE KEYS TO  ", " OPEN DOORS OR ", "   TREASURES   "),
    (" COLLECT MAGIC POTION  ", " BEFORE PRESSING MAGIC "),
    (" SAVE POTIONS  ", " FOR LATER USE "),
    ("  SHOOTING A POTION  ", " HAS A LESSER EFFECT "),
    (" SHOOTING POISON ", "  SLOWS MONSTERS "),
    ("  SHOOT OR AVOID GHOSTS   ", DIALOG_NUMERIC_LINE),
    ("  SHOOT OR FIGHT GRUNTS   ", DIALOG_NUMERIC_LINE),
    ("  SHOOT OR FIGHT DEMONS   ", DIALOG_NUMERIC_LINE),
    ("  SHOOT OR FIGHT LOBBERS  ", DIALOG_NUMERIC_LINE),
    (" SHOOT OR FIGHT SORCERERS ", DIALOG_NUMERIC_LINE),
    ("  POISONED: YOU ARE DIZZY ", DIALOG_NUMERIC_LINE),
    ("   SHOOT DRAGON'S HEAD    ", DIALOG_NUMERIC_LINE),
    ("    AVOID ACID PUDDLES    ", DIALOG_NUMERIC_LINE),
    ("   SHOOT SUPER SORCEROR   ", DIALOG_NUMERIC_LINE),
    ("  USE MAGIC TO KILL DEATH ", DIALOG_NUMERIC_LINE),
    ("  SHOTS DO NOT HURT  ", " OTHER PLAYERS (YET) "),
    (" MAGIC POTIONS AFFECT ", " EVERYTHING ON SCREEN "),
    (" KILL THIEF TO RECOVER ", "     STOLEN ITEM       "),
    ("    FIND STOLEN     ", " ITEM ON NEXT LEVEL "),
    (" SOME WALLS MAY ", "  BE DESTROYED  "),
    ("   TRAPS MAKE    ", " WALLS DISAPPEAR "),
    ("  TRANSPORTERS MOVE  ", " YOU TO THE CLOSEST  ",
     " VISIBLE TRANSPORTER "),
    ("  YOU ARE FULL OF  ", " BOMBS AND/OR KEYS "),
    (" SOME TILES STUN ", "     PLAYERS     "),
    (" USE KEY TO OPEN ", "  TREASURE CHEST "),
    (" YOU ARE NOW IT ",),
    (" KILL MUGGER TO ", "  RECOVER FOOD  "),
    (" FAKE EXIT:       ", "   FIND REAL EXIT "),
    ("    AVOID FORCE FIELDS    ", DIALOG_NUMERIC_LINE),
)

#: The parallel bank at ROM 0x5A300 -- the short forms used when the operator's
#: "Reduce Text" bit is set *and* game_mode is nonnegative. Only entry 0
#: is populated in the ROM; a ``None`` falls back to nothing (the record
#: pointer is NULL, so the ROM returns without a box).
DIALOG_MESSAGES_SHORT: tuple[tuple[str, ...] | None, ...] = (
    (" FOOD/DRINK: ", "  100 HEALTH "),
) + (None,) * 31

#: Speech ids at ROM 0x5A280, indexed the same way; 0 = no speech entry. The
#: routine's return value is 1 exactly when it played one.
DIALOG_SPEECH_IDS: tuple[int, ...] = (
    0x00, 0x9D, 0x00, 0x00, 0x00, 0x00, 0xA8, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x9E, 0x00, 0xB6, 0x00, 0xB7, 0xB8,
    0x00, 0x00, 0x00, 0xD2, 0x00, 0x00, 0x00, 0x00,
)

#: game_settings (0x904A24) bit 10 -- the operator "Reduce Text" option. It
#: selects the short message bank during attract and shortens the box timer.
GAME_SETTINGS_REDUCE_TEXT = 0x400

#: dialog_timer reload, 0x4C6DC/0x4C6E6: 150 frames normally, 120 with Reduce
#: Text set.
DIALOG_TIMER_FRAMES = 0x96
DIALOG_TIMER_FRAMES_SHORT = 0x78

# ``dialog_tip_ptrs`` at ROM 0x5815C, selected by 0xFF demo records.
DEMO_MESSAGES: tuple[tuple[str, ...], ...] = (
    ("   BLUE   ", " SELECTED ", "   ELF    "),
    ("  PUSH   ", " MOVABLE ", "  WALLS  "),
    ("  SOME TREASURE ", "  REQUIRES KEYS "),
    (" THERE CAN BE  ", " MORE THAN ONE ", "      TRAP     "),
    (" ACID PUDDLES  ", " MOVE RANDOMLY "),
    ("  SOME WALLS CAN  ", " BE SHOT AND TURN ", " INTO GOOD OR BAD "),
    (" DEATH DIES AFTER ", " TAKING UP TO 200 ", "      HEALTH      "),
    (" HAVE FRIENDS ", "   JOIN IN    ", "   ANY TIME   "),
    (" MONSTERS FOLLOW ", "  PLAYER WHO IS  ", "       IT        "),
    (" SOME WALLS MOVE ", "     RANDOMLY    "),
    (" MONSTERS MAY MOVE ", "    DIFFERENTLY    "),
    (" TAG, YOU'RE IT ",),
)

#: Sound 0x1C, "Message appears on screen" (§11.5), played at 0x4C6EE.
SOUND_MESSAGE_APPEARS = 0x1C

#: Alpha RAM, which ptr_dialog_pos (0x904A96) points into.
_ALPHA_BASE = 0x905000
#: Box height: three rows plus one per extra line (0x4C54C).
DIALOG_BOX_BASE_ROWS = 3
POWERUP_BOX_WIDTH = 0x16


# ROM: part game:0x4CCBC | Extracted expired-box rectangle erasure from main_msgbox_countdown; unlike 0x4C70A, this clears alpha cells rather than filling a string buffer.
def _clear_dialog_alpha(state: GameState) -> None:
    # 0x4CCD8-0x4CD10 clears exactly width by height cells from ptr_dialog_pos, moving it on a
    # row (0x80 bytes) at the end of each.
    cell = ((state.dialog_pos_ptr - _ALPHA_BASE) >> 1) & 0xFFFF
    fill_alpha_rect(
        state, cell % 64, cell // 64,
        state.dialog_box_width, state.dialog_box_height, 0,
    )
    state.dialog_pos_ptr = (state.dialog_pos_ptr + 0x80 * max(0, state.dialog_box_height)) & 0xFFFFFFFF


# ROM: part game:0x4C440,game:0x4C9A2 | Shared extraction of first-encounter/demo box background and line drawing; these are portions of the two dialog entries.
def _write_dialog_alpha(state: GameState, attribute: int | None = None) -> int:
    """Write the positioned box: a blank row, its lines, a blank row (0x4C5C8-0x4C5E6).

    Each line is drawn at the box column, and a blank row is a width-long line of
    spaces (0x4C5C2). ``attribute`` defaults to the first-encounter palette. Returns the
    box's top row; the row word ends on the box's bottom row.
    """
    top = state.dialog_box_row
    state.dialog_pos_ptr = _ALPHA_BASE + 2 * (top * 64 + state.dialog_box_column)   # 0x4C598-0x4C59E
    if attribute is None:
        attribute = (
            PLAYER_TEXT_PALETTE_WORDS[state.dialog_player] - 0x1000
            if 0 <= state.dialog_player < NUM_PLAYERS else 0x8000
        )
    blank = " " * state.dialog_box_width
    rows = [blank, *state.dialog_message, blank]
    for offset, line in enumerate(rows):
        write_alpha_text(
            state, state.dialog_box_column, top + offset,
            line, attribute,
        )
    # addq.w #1,(a2) after each line but the closing blank row, which goes where the
    # cursor stands (0x4C5D8, 0x4C5F8, 0x4C624, 0x4C692).
    state.dialog_box_row = (top + len(rows) - 1) & 0xFFFF
    return top


# ROM: adapter game:0x4C70A | Replaces the fixed space-filled/NUL-terminated dialog buffer with an empty Python message list; the original takes a last-character index.
def dialog_clear_message(state: GameState) -> None:
    """0x4C70A -- blank the message buffer at 0x904AA4.

    The ROM writes spaces over the buffer before a new message goes in; here the
    buffer is the list of lines. It touches nothing else: the box on screen is
    erased when it expires (0x4CCBC), and its size and origin keep their values.
    """
    state.dialog_message = []


# ROM: direct game:0x4CB50 | Player-relative or centered box-positioning boundary using modeled MOB/scroll coordinates.
def dialog_position_box(state: GameState, player_index: int) -> None:
    """0x4CB50 -- choose an alpha-cell origin near the owning player."""
    column, row = 14, 15
    if 0 <= player_index < NUM_PLAYERS:
        player = state.players[player_index]
        if state.player_tport_phase[player_index] >= 0:
            # 0x4CB7E-0x4CBBA: a transporting hero's box goes by its destination.
            slot = state.player_tile_or_tport_dest[player_index]
            x = (slot & 0x1F) * 16 - state.scroll_x - 4
            y = ((slot & 0x3E0) >> 1) - state.scroll_y
            column = (x >> 3) & 0x3F
            row = (y >> 3) & 0x3F
            if column > 28 or row > 29:
                column, row = 14, 15
        elif player.mob_slot:
            x = hpos_x(state.mobs.hpos[player.mob_slot]) - state.scroll_x
            y = vpos_y(state.mobs.vpos[player.mob_slot]) - state.scroll_y - 8
            column = (x >> 3) & 0x3F
            row = (y >> 3) & 0x3F
            if column > 28 or row > 29:
                column, row = 14, 15

    if row < 15:
        row += 4
    else:
        row -= state.dialog_box_height + 1
    width = state.dialog_box_width
    if (column > (width >> 1)
            and column < 29 - ((width + 1) >> 1)):
        column -= width >> 1
    elif column >= 29 - ((width + 1) >> 1):
        column = 28 - width
    else:
        column = 1
    state.dialog_box_column = column
    state.dialog_box_row = row


# ROM: direct game:0x4C9A2 | Recorded demo-tip display boundary; box drawing and positioning are extracted helpers.
def demo_message_show(state: GameState, player_index: int,
                      message_index: int) -> None:
    """0x4C9A2 -- display one recorded attract-demo tip."""
    if not 0 <= message_index < len(DEMO_MESSAGES):
        return
    if state.dialog_timer:
        state.dialog_timer = 1
        main_msgbox_countdown(state)

    lines = DEMO_MESSAGES[message_index]
    state.dialog_box_height = DIALOG_BOX_BASE_ROWS + (len(lines) - 1)
    state.dialog_box_width = len(lines[0])
    state.dialog_player = player_index if 0 <= player_index < NUM_PLAYERS else -1
    dialog_position_box(state, state.dialog_player)    # 0x4CA30
    dialog_clear_message(state)                        # 0x4CA6C
    state.dialog_message = list(lines)
    _write_dialog_alpha(state)
    state.dialog_timer = (
        DIALOG_TIMER_FRAMES_SHORT
        if state.game_settings & GAME_SETTINGS_REDUCE_TEXT
        else DIALOG_TIMER_FRAMES
    )


# ROM: part game:0x4C440 | Numeric-field splice extracted from dialog_first_encounter at 0x4C63C-0x4C67A; those locations are not callable entries.
def _dialog_line(line: str, numeric_value: int) -> str:
    """0x4C63C-0x4C67A -- splice the numeric field into the shared line.

    After each record line is drawn, the ROM compares the record's *second*
    string pointer against 0x59D80 and, when they match, draws a two-digit
    right-aligned decimal field over that line at ``column + 0xF`` in the
    player's palette shifted by +0x1000 (``display_number``, OS 0x260, width 2,
    padding mode 1).  The line the pointer names is
    ``"  PLAYER LOSES    HEALTH  "``, whose columns 15-16 are the blank gap
    between the two words -- so records 8-15 all read "PLAYER LOSES nn HEALTH"
    with the damage the caller passed in.  Every other line is drawn as it is.
    """
    if line != DIALOG_NUMERIC_LINE:
        return line
    field = format_field(numeric_value, DIALOG_NUMERIC_WIDTH)
    start = DIALOG_NUMERIC_COLUMN
    return line[:start] + field + line[start + DIALOG_NUMERIC_WIDTH:]


# ROM: direct game:0x4C440 | First-encounter dialog boundary with once flags, message selection, optional numeric field and speech result.
def dialog_first_encounter(
    state: GameState, player_index: int, encounter_mask: int, numeric_value: int = 0
) -> int:
    """0x4C440 -- show a first-encounter message box once per game (§10.4).

    Returns 1 when the selected record has a speech entry and 0 otherwise,
    including the already-seen and no-record paths -- the contract checked in
    ``doc/generated/score_coin_dialog_contracts.csv``.

    Verified structure (disassembly of 0x4C440-0x4C708):

    * already-flagged masks return immediately, except that fake exits
      (0x40000000) play sound 0xA6 once per level through dialog_once_flags;
    * a box already on screen is force-expired by setting ``dialog_timer`` to 1
      and calling ``main_msgbox_countdown``;
    * the mask's bit number selects the record; the 0x5A300 bank is used only
      when Reduce Text is set *and* ``game_mode`` is negative;
    * a NULL record returns 0 without showing anything;
    * the box is 3 rows plus one per extra line, drawn in the player's text
      palette shifted by -0x1000, and sound 0x1C plays;
    * records 8-15 share the ``PLAYER LOSES __ HEALTH`` line, and the
      ``numeric_value`` argument is drawn into its gap as a two-digit field
      (0x4C63C-0x4C67A) -- see ``_dialog_line``.
    """
    mask = encounter_mask & 0xFFFFFFFF
    if state.dialog_first_encounter_flags & mask:
        if mask == 0x40000000 and not (state.dialog_once_flags & 1):
            state.dialog_once_flags |= 1
            sound_play(state, 0xA6)
        return 0

    # 0x4C49A-0x4C4AA: a box still up is retired first, whether or not this record
    # turns out to have a message.
    if state.dialog_timer:
        state.dialog_timer = 1
        main_msgbox_countdown(state)
    state.dialog_first_encounter_flags |= mask             # 0x4C4B2

    index = 0
    while index < 32 and not (mask & (1 << index)):
        index += 1
    if index >= len(DIALOG_MESSAGES):
        return 0

    reduce_text = bool(state.game_settings & GAME_SETTINGS_REDUCE_TEXT)
    if reduce_text and state.game_mode >= 0:
        lines = DIALOG_MESSAGES_SHORT[index]
    else:
        lines = DIALOG_MESSAGES[index]
    if lines is None:
        return 0

    spoken = 0
    speech_id = DIALOG_SPEECH_IDS[index]
    if speech_id:
        sound_speech_play(state, speech_id)
        spoken = 1

    state.dialog_box_height = DIALOG_BOX_BASE_ROWS + (len(lines) - 1)
    state.dialog_box_width = max(len(line) for line in lines)
    state.dialog_player = player_index if 0 <= player_index < NUM_PLAYERS else -1
    dialog_position_box(state, state.dialog_player)    # 0x4C584
    dialog_clear_message(state)                        # 0x4C5C2
    state.dialog_message = [_dialog_line(line, numeric_value) for line in lines]
    top = _write_dialog_alpha(state)
    if 0 <= state.dialog_player < NUM_PLAYERS:
        for offset, line in enumerate(lines, 1):
            if line == DIALOG_NUMERIC_LINE:          # 0x4C63C-0x4C67A: the row just drawn
                write_alpha_text(
                    state, state.dialog_box_column + DIALOG_NUMERIC_COLUMN,
                    top + offset,
                    format_field(numeric_value, DIALOG_NUMERIC_WIDTH),
                    PLAYER_TEXT_PALETTE_WORDS[state.dialog_player],
                )
    state.dialog_timer = (
        DIALOG_TIMER_FRAMES_SHORT if reduce_text else DIALOG_TIMER_FRAMES
    )
    sound_play(state, SOUND_MESSAGE_APPEARS)
    return spoken


# ROM: part game:0x4C72A | Power-up box: retires an open box, then positions and draws its own, in the unshifted player palette.
def powerup_box_draw(state: GameState, player_index: int, item_id: int) -> None:
    """0x4C7BC-0x4C962 -- the box's lines, less the speech its caller interleaves."""
    if state.dialog_timer:
        state.dialog_timer = 1                  # 0x4C7C4
        main_msgbox_countdown(state)            # 0x4C7CC
    dialog_clear_message(state)
    item = romtext.POWERUP_ITEM_LINES[item_id]
    if state.game_settings & GAME_SETTINGS_REDUCE_TEXT:      # 0x4C882
        lines = [item]
    else:
        character = state.players[player_index].character & 0x03
        lines = [romtext.POWERUP_OWNER_LINES[character], item]
    state.dialog_message = lines
    state.dialog_box_width = POWERUP_BOX_WIDTH               # 0x4C7D2
    state.dialog_box_height = DIALOG_BOX_BASE_ROWS + (len(lines) - 1)  # 0x4C7EA, 0x4C7F4
    state.dialog_player = player_index
    dialog_position_box(state, player_index)                 # 0x4C802
    _write_dialog_alpha(state, PLAYER_TEXT_PALETTE_WORDS[player_index])  # 0x4C830


# ROM: part game:0x4C72A | Power-up box tail: the appearance sound and the dialog timer that freezes the gameplay band.
def powerup_box_finish(state: GameState) -> None:
    """0x4C968-0x4C98E -- sound 0x1C and the timer, after the speech."""
    sound_play(state, SOUND_MESSAGE_APPEARS)
    state.dialog_timer = (
        DIALOG_TIMER_FRAMES_SHORT
        if state.game_settings & GAME_SETTINGS_REDUCE_TEXT
        else DIALOG_TIMER_FRAMES
    )


# ---------------------------------------------------------------------------
# Main-loop calls (WP-14 owns these three addresses)
# ---------------------------------------------------------------------------

# ROM: direct game:0x4CCBC | Timer/expiry boundary; the rectangle erasure is split into _clear_dialog_alpha.
def main_msgbox_countdown(state: GameState) -> None:
    """0x4CCBC -- decrement ``dialog_timer`` and erase the box at zero.

    This is the call that releases the gate in ``game_frame``. A value of 1 is
    also used to force immediate cleanup during screen transitions, which is
    how ``dialog_first_encounter`` retires a box that is still up.
    """
    if state.dialog_timer == 0:
        return
    state.dialog_timer -= 1
    if state.dialog_timer == 0:
        _clear_dialog_alpha(state)          # 0x4CCD4-0x4CD10: the box's cells, and nothing else


#: Fixed MOB slots the two transition passes drive (constants.SLOT_TPORT_ANIMS
#: is 25-29). Part 2 animates 25-28, one per player; part 1b animates the
#: shared slot 29.
_TPORT_ANIM_SLOT = 0x19          # + player index
_THIEF_ANIM_SLOT = 0x1D

#: Milestones of both passes, on ``counter >> 1`` (0x471D8 / 0x472EE); each is
#: acted on only when the counter itself is even.
_TRANSITION_SAVE = 0x05
_TRANSITION_MOVE = 0x0B
_TRANSITION_RESTORE = 0x10
_TRANSITION_LAST = 0x16          # "> 0x16" is the cleanup branch
_TRANSITION_IDLE = -1            # the ROM stores 0xFFFF


# ROM: part game:0x4715E | Extracted two-pass sparkle-table indexing from main_score_update; 0x578F2 is data, not a callable entry.
def _transition_picture(step: int) -> int | None:
    """The sparkle frame for milestone ``step`` -- table 0x578F2 indexed by
    ``step`` below 0x0B and by ``step - 0x0B`` from 0x0B to 0x16 (0x47296 and
    0x472B4), so the cycle runs twice: once collapsing, once re-forming."""
    if step < _TRANSITION_MOVE:
        return _TPORT_TRANSITION_PICTURES[step]
    if step <= _TRANSITION_LAST:
        return _TPORT_TRANSITION_PICTURES[step - _TRANSITION_MOVE]
    return None


# ROM: part game:0x4715E | Extracted thief transition pass inside main_score_update; transporter/path calls are ordinary callees and not additional body correspondences.
def _advance_thief_transition(state: GameState) -> None:
    """Part 1b (0x471BA-0x472C6) -- the thief's transporter dissolve.

    Gated on the shared animation MOB (slot 0x1D) having a picture. The counter
    at 0x904BD6 advances every frame; milestones act on even counts only.
    """
    if (
        state.thief_tport_timer < 0
        or state.mobs.picture[_THIEF_ANIM_SLOT] == 0
    ):
        return

    counter = (state.thief_tport_timer + 1) & 0xFFFF
    state.thief_tport_timer = counter
    if counter & 1:
        return
    step = counter >> 1

    if step == _TRANSITION_SAVE:
        # 0x471EC: stash the thief's picture, unlink it, and adopt the
        # destination cell recorded at 0x904BE0 as the thief's new position.
        state.thief_tport_saved_picture = state.mobs.picture[state.thief_current_pos]
        state.mobs.unlink_and_clear(state.thief_current_pos)
        state.thief_current_pos = state.thief_tport_dest
        state.thief_mob_slot = 0
    elif step == _TRANSITION_MOVE:
        # 0x47218: re-stamp the fixed thief animation channel (25 + 4) at the
        # destination through the one implementation of handle_tport.
        from .player_transport import handle_tport
        handle_tport(state, state.thief_tport_dest, 4)
    elif step == _TRANSITION_RESTORE:
        # 0x47236: put the saved picture back at the new position.
        state.mobs.picture[state.thief_current_pos] = state.thief_tport_saved_picture
    elif step > _TRANSITION_LAST:
        # 0x4724A: retire the animation MOB and re-plan the thief's route.
        state.mobs.depth_remove(_THIEF_ANIM_SLOT - 1)      # pea.l $1c.w
        state.mobs.picture[_THIEF_ANIM_SLOT] = 0
        state.thief_tport_timer = _TRANSITION_IDLE
        state.thief_mob_slot = state.thief_current_pos
        from .thief import (
            calc_direction,
            path_grid_set_high_direction_if_empty,
            thief_compute_path,
        )

        path_grid_set_high_direction_if_empty(
            state,
            state.thief_current_pos,
            calc_direction(
                state, state.thief_current_pos, state.thief_previous_pos,
            ),
        )
        thief_compute_path(state)
        return

    picture = _transition_picture(step)
    if picture is not None:
        state.mobs.picture[_THIEF_ANIM_SLOT] = picture


# ROM: part game:0x4715E | Extracted per-player transporter milestone loop from main_score_update.
# ROM: merged game:0x50616,game:0x50B88 | Inlines tport_player_flash's save/0x1709 replacement and tport_restore_player_picture's restore; Python also clears the saved slot. Legacy state.py restore owner does not exist.
def _advance_player_transition(state: GameState, player_index: int) -> None:
    """Part 2 (0x472CA-0x473C0) -- one player's transporter transition.

    Identical milestone machine to part 1b, per player, on the animation MOB at
    slot 25+i and the phase counter ``player_tport_phase[i]`` (0x904BCE). The
    ROM's three helpers are the save (0x50616), the move (0x50662) and the
    restore (``tport_restore_player_picture`` 0x50B88).
    """
    anim_slot = _TPORT_ANIM_SLOT + player_index
    if (
        state.player_tport_phase[player_index] < 0
        or state.mobs.picture[anim_slot] == 0
    ):
        return

    counter = (state.player_tport_phase[player_index] + 1) & 0xFFFF
    state.player_tport_phase[player_index] = counter
    if counter & 1:
        return
    step = counter >> 1

    panel_saved = state.player_tport_saved_picture
    player = state.players[player_index]

    if step == _TRANSITION_SAVE:
        panel_saved[player_index] = state.mobs.picture[player.mob_slot]
        state.mobs.picture[player.mob_slot] = 0x1709
    elif step == _TRANSITION_MOVE:
        from .player_transport import tport_player_move
        tport_player_move(state, player_index)
    elif step == _TRANSITION_RESTORE:
        # 0x50B88 copies the saved picture back and leaves it saved.
        state.mobs.picture[player.mob_slot] = panel_saved[player_index]
    elif step > _TRANSITION_LAST:
        state.mobs.depth_remove(
            _TPORT_ANIM_SLOT + player_index - 1,
        )  # 0x4734A: d4 + 0x18
        state.mobs.picture[anim_slot] = 0
        state.player_tport_phase[player_index] = _TRANSITION_IDLE
        return

    picture = _transition_picture(step)
    if picture is not None:
        state.mobs.picture[anim_slot] = picture

# ROM: direct game:0x4715E | Main popup/effect/transport update boundary; individual loops are extracted and transporter save/restore bodies live in _advance_player_transition.
def main_score_update(state: GameState) -> None:
    """0x4715E -- one indexed loop, with the thief's transition inside its first pass.

    The parts are numbered 1 (popup), 1b (thief), 2 (hero) and 3 (effect), as in doc/04 section 25.

    Popup timers, the shared thief transition, per-player transition MOBs, and
    the four ``mob_effect_anim_counter`` bytes. Projectile movement is **not**
    here; it is ``main_handle_shots``, an independent top-level call.
    """
    # One pass over the four indices (0x47174-0x474E8). Each ages its score popup, then its
    # hero's transporter MOB, then its effect MOB. So a popup that a hero's landing on a
    # treasure bag raises is aged in the same frame when its channel comes after the hero's
    # index (59 frames left), and not when the channel has already been passed (60).
    for i in range(4):
        if state.score_display_timer[i] > 0:
            state.score_display_timer[i] -= 1
            if state.score_display_timer[i] == 0:
                # 0x471A4: mob_depth_remove(0x10 + i) drops the popup's own slot, 0x11 + i;
                # see MobTable.depth_remove.
                state.mobs.picture[0x11 + i] = 0
                state.mobs.depth_remove(0x10 + i)
        if i == 0:
            _advance_thief_transition(state)            # 0x471B4: the first index only
        _advance_player_transition(state, i)
        # The effect's byte counter wraps, advances pictures only on even values, and
        # releases the channel at the end of its ROM picture sequence.
        _advance_effect(state, i)


# ROM: direct game:0x457C0 | Round-robin HUD update boundary driven only by the player_redraw bits, frame-counter phase and low-health pulse.
def main_score_display(state: GameState) -> None:
    """0x457C0 -- redraw at most one HUD field for one player. See §14.

    Called every frame.  Skips TITLE (0xFFFE) and SCORES (0xFFFF) screens.
    Services player ``frame_counter & 3`` unless that player is dying or has
    no health. The only change detection is ``player_redraw`` (0x904908),
    which each producer sets and the draw routines clear: bit 0 for the score,
    bit 1 for health and the bonus multiplier.

    0x45814 tests ``frame_counter`` bit 2 (the low byte at 0x904007) before
    the score bit, so a player's score is eligible only in alternate
    four-frame windows. A score draw ends the call; otherwise the health bit,
    or health below 0xC8 for the warning pulse, draws the health field.
    """
    # Gate: TITLE and SCORES attract screens do not show the in-game HUD.
    if state.game_mode in (GameMode.TITLE, GameMode.SCORES):
        return

    # One player per frame, round-robin over the four slots.
    player_index = state.frame_counter & 3
    player = state.players[player_index]
    if player.status == PlayerStatus.DYING or player.health == 0:
        return

    if state.frame_counter & 0x04 and state.score_dirty[player_index]:
        draw_player_score(state, player_index)              # 0x4582A
        return

    if (
        state.health_dirty[player_index]
        or player.health < HEALTH_PULSE_THRESHOLD
    ):
        draw_player_health(state, player_index)             # 0x4585C
