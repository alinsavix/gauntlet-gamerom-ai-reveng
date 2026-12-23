"""Enums and fixed constants.

``MazeObjIds`` mirrors ``gex.constants.MazeObjIds`` value-for-value; gex remains
authoritative for maze decoding, and is
restated here so the simulation core can be imported and tested without the
ROMs present.

Reference: ``doc/04_game_subsystems.md`` §1.2, ``doc/05_data_reference.md``.
"""

from __future__ import annotations

from enum import IntEnum


class MazeObjIds(IntEnum):
    """Maze object types -- ``mob_link`` bits 15-10."""

    TILE_FLOOR = 0
    TILE_STUN = 1
    WALL_REGULAR = 2
    WALL_MOVABLE = 3
    WALL_SECRET = 4
    WALL_DESTRUCTABLE = 5
    WALL_RANDOM = 6
    WALL_TRAPCYC1 = 7
    WALL_TRAPCYC2 = 8
    WALL_TRAPCYC3 = 9
    TILE_TRAP1 = 10
    TILE_TRAP2 = 11
    TILE_TRAP3 = 12
    DOOR_HORIZ = 13
    DOOR_VERT = 14
    PLAYERSTART = 15
    EXIT = 16
    EXITTO6 = 17
    MONST_GHOST = 18
    MONST_GRUNT = 19
    MONST_DEMON = 20
    MONST_LOBBER = 21
    MONST_SORC = 22
    MONST_AUX_GRUNT = 23
    MONST_DEATH = 24
    MONST_ACID = 25
    MONST_SUPERSORC = 26
    MONST_IT = 27
    GEN_GHOST1 = 28
    GEN_GHOST2 = 29
    GEN_GHOST3 = 30
    GEN_GRUNT1 = 31
    GEN_GRUNT2 = 32
    GEN_GRUNT3 = 33
    GEN_DEMON1 = 34
    GEN_DEMON2 = 35
    GEN_DEMON3 = 36
    GEN_LOBBER1 = 37
    GEN_LOBBER2 = 38
    GEN_LOBBER3 = 39
    GEN_SORC1 = 40
    GEN_SORC2 = 41
    GEN_SORC3 = 42
    GEN_AUX_GRUNT1 = 43
    GEN_AUX_GRUNT2 = 44
    GEN_AUX_GRUNT3 = 45
    TREASURE = 46
    TREASURE_LOCKED = 47
    TREASURE_BAG = 48
    FOOD_DESTRUCTABLE = 49
    FOOD_INVULN = 50
    POT_DESTRUCTABLE = 51
    POT_INVULN = 52
    KEY = 53
    POWER_INVIS = 54
    POWER_REPULSE = 55
    POWER_REFLECT = 56
    POWER_TRANSPORT = 57
    POWER_SUPERSHOT = 58
    POWER_INVULN = 59
    MONST_DRAGON = 60
    HIDDENPOT = 61
    TRANSPORTER = 62
    FORCEFIELDHUB = 63


#: Creature types dispatched by the shared monster handler (§3.2).
MONSTER_TYPES = range(MazeObjIds.MONST_GHOST, MazeObjIds.MONST_IT + 1)
#: Generator types (§3.2). ``handle_generate`` owns these.
GENERATOR_TYPES = range(MazeObjIds.GEN_GHOST1, MazeObjIds.GEN_AUX_GRUNT3 + 1)


class GameMode(IntEnum):
    """``game_mode`` (0x904918). See ``doc/03_game_rom_structure.md`` §2.3.

    Non-negative values are gameplay; the four attract-family screens are
    negative. Stored as a signed 16-bit word in the original, and a great deal
    of code branches on the *sign* rather than the value.
    """

    NORMAL = 0          # 0x0000
    TREAS_EXIT = 1   # 0x0001
    SCORES = -1         # 0xFFFF
    TITLE = -2          # 0xFFFE
    DEMO = -3           # 0xFFFD
    LEGEND = -4         # 0xFFFC

class PlayerStatus(IntEnum):
    """``player_status`` (0x9049A0), one byte per player. §4.1.

    0x08 is written in one place, ``player_exit_sequence`` (0x52C66), which parks
    a hero in it for the exit animation the status-8 branch of
    ``main_move_players`` (0x4A646-0x4A6E6) runs.
    """

    REMOVED = 0x00
    ALIVEHERE = 0x01
    ALIVENEXT = 0x02
    INITIALS = 0x04             # entering initials on the high-score table
    EXITING = 0x08
    SELECT = 0x10
    SCODE = 0x20                # entering a name after a secret room


class Character(IntEnum):
    """Character class index. Used to index most per-class ROM tables."""

    WARRIOR = 0
    VALKYRIE = 1
    WIZARD = 2
    ELF = 3


class PlayerPower(IntEnum):
    """``player_powers`` (0x9048E0) bit masks -- **ROM authoritative**.

    Transcribed from ``powerup_bit_masks`` (0x59B64), the 12-word table
    ``player_give_item_with_message`` (0x4C72A) indexes by power-up ID and ORs
    straight into ``player_powers`` at 0x4C77C.  Verified end to end: the tile
    jump table at 0x5122A routes each ``MazeObjIds`` power-up type to the arm
    that pushes its ID, and three independent ``bclr`` sites confirm the bit
    numbers from the other side (0x4A80E clears bit 8 when ``invis_timer``
    expires, 0x4A826 bit 9 with ``repulse_timer``, 0x4A880 bit 13 with the
    0x905F40 countdown -- each a ``bclr`` on the *high byte* of the word).

    The six stat powers are bits 0-5 and the six pickup powers bits 8-13
    (``05_data_reference.md`` §3.3).

    The pickup names follow the ``MazeObjIds`` type each bit is granted by,
    because the type -> bit mapping is what the ROM fixes.  Two of the labels
    were checked against what their bits actually *do*:

      * bit 9 (type 0x37) really is **Repulsiveness** -- ``btst #1`` on the high
        byte at 0x4185C is the test that makes a monster flee, and ``btst #0``
        at 0x4176C (bit 8) is the one that hides an invisible player from
        targeting.  Reflection is a different bit: shot reflection reads bit 10
        at 0x4B4B0, which is type 0x38.  **0x905F38** is ``repulse_timer``: its
        expiry clears bit 9 (0x4A826), and ``character_repulse_timer_init``
        (0x5B72C) is its duration table.
    """

    # Stat powers -- low byte.  Confirmed at two points: ``btst #0`` of the low byte selects the fast half of
    # player_speed_normal (0x4A932) and ``btst #1`` the armoured half of
    # forcefield_damage_table (0x4AA82).  The table's IDs 0-5 map onto them in
    # its own order: ARMOR, SPEED, MAGIC, SHOTPOWER, SHOTSPEED, FIGHT.
    SPEED = 0x0001        # ID 1
    ARMOR = 0x0002        # ID 0
    FIGHT = 0x0004        # ID 5
    SHOTSPEED = 0x0008    # ID 4
    SHOTPOWER = 0x0010    # ID 3
    MAGIC = 0x0020        # ID 2

    # Pickup powers -- high byte, one per MazeObjIds power-up tile.
    INVISIBILITY = 0x0100        # ID 6,  MazeObjIds.POWER_INVIS (0x36)
    REPULSIVE = 0x0200      # ID 7,  MazeObjIds.POWER_REPULSE (0x37)
    REFLECT = 0x0400      # ID 8,  MazeObjIds.POWER_REFLECT (0x38)
    TRANSPORT = 0x0800    # ID 9,  MazeObjIds.POWER_TRANSPORT (0x39)
    SUPERSHOT = 0x1000    # ID 10, MazeObjIds.POWER_SUPERSHOT (0x3A)
    # ID 11, MazeObjIds.POWER_INVULN (0x3B).  Its arm loads the 0x905F40
    # countdown with 900 frames (0x518A2), the only write that arms that word.
    # While it runs, monster contact (0x497EE), shots (0x4B05E), forcefields
    # (0x4AA50) and stun floors (0x512D4) do nothing, and the flat drain stops
    # (0x4674E), but main_move_players takes one health every eighth frame, two
    # when frame-counter bit 3 is clear (0x4A838-0x4A85E): about 170 health over
    # fifteen seconds.  Nothing reads this bit; it is cleared when the countdown
    # ends (0x4A880), so the timer is what protects.
    INVULN = 0x2000


#: ``powerup_bit_masks`` (0x59B64) verbatim, indexed by power-up ID 0-11.
POWERUP_BIT_MASKS: tuple[int, ...] = (
    0x0002, 0x0001, 0x0020, 0x0010, 0x0008, 0x0004,
    0x0100, 0x0200, 0x0400, 0x0800, 0x1000, 0x2000,
)

#: Power-up tile type -> its ID in ``POWERUP_BIT_MASKS``, read off the tile
#: jump table at 0x5122A (each entry lands on the arm that pushes the ID).
POWERUP_ITEM_ID: dict[int, int] = {
    int(MazeObjIds.POWER_INVIS): 6,
    int(MazeObjIds.POWER_REPULSE): 7,
    int(MazeObjIds.POWER_REFLECT): 8,
    int(MazeObjIds.POWER_TRANSPORT): 9,
    int(MazeObjIds.POWER_SUPERSHOT): 10,
    int(MazeObjIds.POWER_INVULN): 11,
}


# --- Operator settings and maze numbers (doc/05 §3.10, §3.13) --------------------

# Bits of ``game_settings`` (0x904A24).
GSETTING_COINHEALTH = 0x001F            # row of health_per_coin_table
GSETTING_DIFFICULTY_MASK = 0x00E0
GSETTING_DIFFICULTY_SHIFT = 5
GSETTING_COINTOSTART_MASK = 0x0300      # coins to start, less one
GSETTING_COINTOSTART_SHIFT = 8
GSETTING_TEXT_REDUCE = 0x0400           # the short message bank, and a shorter box timer
GSETTING_SPEECH_DISABLE = 0x0800
GSETTING_RESET_FLAG = 0x1000            # install the factory settings (0x432D8)
GSETTING_ALLOW_CONTEST_FLAG = 0x2000
GSETTING_ATTRACT_SOUNDS = 0x4000
GSETTING_SCORE_RESET_FLAG = 0x8000      # read by highscore_table_init (0x49BEE)

# Mazes 0-4 are levels 1-5; 5-101 rotate after them. From 104 on they are bonus rooms.
MAZENUM_FIRST = 5
MAZENUM_LAST = 101
MAZENUM_DEMO = 102
MAZENUM_LEGEND_SCORES = 103
MAZENUM_TREASURE_FIRST = 104
MAZENUM_TREASURE_LAST = 114
MAZENUM_SECRET_1 = 115
MAZENUM_SECRET_2 = 116


# --- MOB slot allocation (§1.2) -------------------------------------------------

NUM_MOB_SLOTS = 1024
NULL_SLOT = 0

#: Fixed slots 0-29 -- standing reservations, never allocated.
SLOT_PLAYER_SHOTS = range(1, 5)
SLOT_DEMON_SHOTS = range(5, 9)
SLOT_LOBBER_SHOTS = range(9, 13)
SLOT_SHOT_EXPLOSIONS = range(13, 17)
SLOT_SCORE_POPUPS = range(17, 21)
SLOT_EXIT_ANIMS = range(21, 25)
SLOT_TPORT_ANIMS = range(25, 30)

#: Dynamic slots: a maze object's slot number *is* its packed cell address.
FIRST_DYNAMIC_SLOT = 30

#: Row 0 (slots 0-31) overlaps the reserved block, so ``maze_setupnew`` fills
#: it with solid-wall markers immediately after decode (SOL-02, resolved).
FIRST_PLAYABLE_SLOT = 0x20

# --- depth chain / SLIPs (§24) --------------------------------------------------

NUM_SLIP_BANDS = 64
SLIP_BAND_PIXELS = 8

#: Words in ``mob_depth_key`` (0x904940) -- and, not coincidentally, the ROM's
#: own threshold for "managed low slot". ``moblist_insert`` (0x5DD14) and
#: ``insert_mob_depth_sorted`` (0x5DFFC) both compare a chain node against 0x20
#: to decide whether to order it by its slot number or by its depth key, so
#: this constant is a rule, not just a table size (see ``mob.MobTable.sort_key``).
NUM_DEPTH_KEYS = 32

# --- timing ---------------------------------------------------------------------

FRAMES_PER_SECOND = 60
HEALTH_DRAIN_MASK = 0x3F        # one point per player per 64 frames (§4.3)
FRAME_OVERFLOW_SET = 8          # ``frame_overflow`` reload value

# --- high scores ----------------------------------------------------------------

#: Records per class ladder: the OS's score calls refuse a rank above 9.
HIGHSCORE_RANKS = 10
#: The ranks the EEPROM has room for (OS 0x45FE, 0x3BA0): the other six come back from the factory list.
HIGHSCORE_SAVED_RANKS = 4
#: Character classes with their own ladder.
HIGHSCORE_CLASSES = 4

# --- level flags ----------------------------------------------------------------
#
# ``level_flags`` (0x90491C) is a longword; ``GameState`` keeps its four bytes apart, as
# ``level_flags`` and ``level_flags_2`` to ``_4``, and each mask here is one bit of its own byte.
# gex's masks of the same names are bits of the longword.

LFLAG1_INVIS_TRAPWALLS = 0x80
LFLAG2_INVIS_ALLWALLS = 0x80
LFLAG3_RANDOMFOOD_MASK = 0x07
LFLAG3_WALLS_CYCLIC = 0x08
LFLAG3_WALLS_DELETABLE1 = 0x10
LFLAG3_WALLS_DELETABLE2 = 0x20
LFLAG3_EXIT_MOVES = 0x40
#: Only one of several exits is real. ``maze_new_level_setup`` tests the pair with
#: ``andi.l #0xC000`` (0x43B6A), so a maze with neither flag keeps every exit it decoded.
LFLAG3_EXIT_CHOOSEONE = 0x80
LFLAG4_SHOTS_STUN = 0x01
LFLAG4_SHOTS_HURT = 0x02
LFLAG4_TRAPS_LOCAL = 0x04
LFLAG4_TRAPS_RANDOM = 0x08
LFLAG4_WRAP_V = 0x10
LFLAG4_WRAP_H = 0x20
LFLAG4_EXIT_FAKE = 0x40
LFLAG4_PLAYER_OFFSCREEN = 0x80
