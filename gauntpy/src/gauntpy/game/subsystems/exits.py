"""Exit scanning/movement and public level-routine compatibility exports.

Transition, treasure-room, and secret-room routines have separate owners;
explicit imports retain their established entry points.

Reference: ``doc/04_game_subsystems.md`` §12, §16, §10.6;
``doc/06_maze_catalog.md`` §3.2-§3.5; ``doc/05_data_reference.md`` §5.5.
"""

from __future__ import annotations

from ..constants import FIRST_PLAYABLE_SLOT, MazeObjIds
from ..coords import unpack_slot
from ..playfield_vram import (
    EXIT_ANIM_FRAMES,
    EXIT_SETTLED_DESC,
    exit_descriptor,
    write_tile_descriptor,
)
from ..state import GameState
from .sound import sound_play


# Compatibility exports; each routine and table has a single game-side owner.
from .level_data import _LFLAG3_EXIT_MOVES
from .level_state import (
    in_bonus_room as in_bonus_room,
    in_secret_room as in_secret_room,
    player_activecount as player_activecount,
)
from .level_transitions import (
    advance_level_countdowns as advance_level_countdowns,
    compute_next_level as compute_next_level,
    maze_checknum as maze_checknum,
    player_exit_sequence as player_exit_sequence,
    show_level_start_screen as show_level_start_screen,
    update_monster_spawn_bonus_from_score_per_coin as update_monster_spawn_bonus_from_score_per_coin,
)
from .secret_rooms import (
    CHALLENGE_COUNT as CHALLENGE_COUNT,
    CHALLENGE_FIRST as CHALLENGE_FIRST,
    TRICK_BEPUSHY as TRICK_BEPUSHY,
    TRICK_DIET as TRICK_DIET,
    TRICK_IT as TRICK_IT,
    TRICK_NOFOOLED as TRICK_NOFOOLED,
    TRICK_NOGETHIT as TRICK_NOGETHIT,
    TRICK_NOGREEDY1 as TRICK_NOGREEDY1,
    TRICK_NOGREEDY2 as TRICK_NOGREEDY2,
    TRICK_NOHURTFRIENDS as TRICK_NOHURTFRIENDS,
    TRICK_NONE as TRICK_NONE,
    TRICK_NOUSEINVUL as TRICK_NOUSEINVUL,
    TRICK_NO_TREASURE as TRICK_NO_TREASURE,
    TRICK_SAVESUPERSHOTS as TRICK_SAVESUPERSHOTS,
    TRICK_WATCHSHOOT1 as TRICK_WATCHSHOOT1,
    TRICK_WATCHSHOOT2 as TRICK_WATCHSHOOT2,
    secret_check as secret_check,
    secret_check_winner as secret_check_winner,
    secret_new_level_setup as secret_new_level_setup,
    secret_room_spawn as secret_room_spawn,
    secret_trick_check as secret_trick_check,
    secret_trick_progress as secret_trick_progress,
    secret_trick_set as secret_trick_set,
    treasure_collected as treasure_collected,
)
from .treasure_rooms import (
    main_treasure_timer as main_treasure_timer,
    show_level_end_bonus_screen as show_level_end_bonus_screen,
)

# LFLAG3_EXIT_CHOOSEONE = 1 << 15 in the longword, i.e. bit 7 of the LFLAG3
# byte: "Exit1of", only one of several exits is real.  maze_new_level_setup
# tests the pair with ``andi.l #0xC000`` at 0x43B6A and only then calls
# maze_pick_one_exit, so a maze with neither flag keeps every exit it decoded.
_LFLAG3_EXIT_CHOOSEONE = 0x80
_LFLAG3_EXIT_PICK_MASK = _LFLAG3_EXIT_MOVES | _LFLAG3_EXIT_CHOOSEONE

# LFLAG4_EXIT_FAKE = 1 << 6 in the 32-bit longword.
# LFLAG4 is the fourth byte (bits 7-0 of the longword), so bit 6 in the
# longword = bit 6 of the LFLAG4 byte.
# Reference: gex.constants.LFLAG4_EXIT_FAKE; doc/04_game_subsystems.md §12
_LFLAG4_EXIT_FAKE = 0x40    # bit 6 of level_flags_4 byte

# Moving-exit timer reload = 0x12C (300 frames, 5 s).  Verified by disassembly:
# the game's exit_move_timer (0x904A08) is loaded with #0x12C both at level setup
# (0x43B90) and on reload inside main_exit_move (move.w #0x12c,(a0) at 0x52A74).
# Reference: doc/04_game_subsystems.md §12.2; main_exit_move (0x5287C).
_EXIT_MOVE_TIMER_RELOAD = 0x12C  # 300 frames

# The open/close stamp animation runs while exit_move_timer is negative: one step
# every fourth frame (``exit_move_timer & 3`` at 0x52A62), settling once the timer
# reaches -0x20 (0x52A6E), where it reloads.  So the real period between moves
# is 0x12C + 0x20 = 332 frames, not 300.
_EXIT_ANIM_SETTLE = -0x20        # 0x52A6E cmpi.w #$ffe0
_EXIT_ANIM_STEP_MASK = 3         # 0x52A66 moveq #3
# Marker the ROM ORs into a losing exit's hpos word when the FakeExit flag is
# set (0x43EAC); the exit tile stays but reads as a decoy.
_EXIT_FAKE_MARK = 0x10

# exit_move_stride, ROM 0x5B7FC (row76.bin offset 0x1B7FC) -- 33 bytes indexed
# by exit_count.  main_exit_move adds the selected entry to the open exit's
# index in exit_slot_list to pick the next one (0x528D8-0x528EA).
_EXIT_ROTATION_OFFSET_BY_COUNT = [
    0, 1, 1, 2, 3, 3, 5, 3, 3, 5, 7, 5, 5, 5, 5, 7,
    7, 7, 7, 7, 7, 5, 7, 7, 7, 11, 11, 11, 11, 11, 11, 0, 0,
]
# maze_new_level_setup stops recording exits at 32 (0x43A3A).
_MAX_EXIT_SLOTS = 0x20
TRICK_TRANSPORT1 = 1        # try transportability (land beside acid)
TRICK_TRANSPORT2 = 2        # ... onto death
TRICK_TRANSPORT3 = 3        # ... into the exit
TRICK_TRANSPORT4 = 4        # ... corner-transport through a secret wall
TRICK_PUSHWALL = 10

#: What each progress hook should name, so a caller never has to remember which
#: way round §3.17's two "greedy" entries go.
TRICK_NO_FOOD = TRICK_DIET              # 0x0D, bumped by eating
# Tricks 0x0F-0x11 need somebody else on the level; main_start_game cancels them
# in solo play (0x48294-0x482B2).
_TRICK_MULTIPLAYER_FIRST = 0x0F
_TRICK_MULTIPLAYER_LAST = 0x11


# ---------------------------------------------------------------------------
# main_exit_move (0x5287C) -- the moving exit
# ---------------------------------------------------------------------------

# ROM: part game:0x438AE | Exit table and moving-exit timer portion of maze_new_level_setup; the legacy full-function name/ownership is stale.
def exit_scan_level(state: GameState) -> None:
    """Rebuild the level's exit table -- ``maze_new_level_setup``'s exit work.

    Three ROM steps, in order:

      * the decode pass records every ``MAZEOBJ_EXIT`` tile into
        ``exit_slot_list`` (0x910740), capping the list at 32 (0x43A34-0x43A5A);
      * when the level carries ExitMoves or Exit1of (``andi.l #0xC000`` at
        0x43B6A), ``maze_pick_one_exit`` (0x43D8C, called with 0 at 0x43B76)
        chooses which of them is real;
      * the ExitMoves flag then either arms ``exit_move_timer`` with 0x12C or clears
        ``exit_open_id`` (0x43B7E-0x43B9A).

    Game-side level setup calls this after placement and before the secret-maze
    transformation. The port scans live markers in packed-slot order, starting
    at ``FIRST_PLAYABLE_SLOT``: the ROM scan starts at slot 0x20
    (``moveq #$20,d3`` at 0x43DA6), and row 0 is reserved.

    It runs once per level, as maze_new_level_setup does: the pick removes the
    losing exits, so a second scan of the same level would see one exit and
    disarm it. A level that reloads the maze before has the same exits, and the
    ROM picks among them again (S-260).
    """
    slots = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) == int(MazeObjIds.EXIT)
    ][:_MAX_EXIT_SLOTS]

    state.exit_slots = slots
    # exit_close_id carries over: the ROM never clears it (its one reference is
    # 0x5288A's pointer load). exit_open_id keeps its old value through the pick,
    # too: only 0x43B9A clears it, on a level whose exits stay put.
    state.exit_anim_frame = 0
    if state.mazenum_current >= 0x73:
        return              # 0x43AEC: a secret maze branches to 0x43C20, past the exit pick

    maze_pick_one_exit(state)                             # 0x43B62-0x43B76

    if state.level_flags_3 & _LFLAG3_EXIT_MOVES:
        state.exit_move_timer = _EXIT_MOVE_TIMER_RELOAD   # 0x43B90
    else:
        state.exit_open_id = 0                            # 0x43B9A


# ROM: part game:0x43D8C,game:0x438AE | Only scanner mode zero, plus its caller's ExitMoves/Exit1of gate; food-removal and player-start modes are in maze.py.
def maze_pick_one_exit(state: GameState) -> None:
    """0x43D8C called with 0 -- pick the one real exit out of the level's exits.

    Gated at 0x43B62-0x43B72 on ExitMoves or Exit1of (LFLAG longword bits 14-15),
    so an ordinary maze keeps every exit it decoded. When it does run it counts
    the exit tiles (0x43DA6-0x43DD8) and then:

      * **no exits** -- nothing to do (0x43DFE);
      * **exactly one exit** -- clear the ExitMoves flag (0x43ED4-0x43EE8), which
        is why a single-exit maze can never have a moving exit no matter what its
        header says, and why ``exit_open_id`` is left alone there;
      * **more than one** -- ``getrandom(count)`` picks the real one, whose slot
        becomes ``exit_open_id`` (0x43E28-0x43E8C). Every other exit is either
        marked as a decoy, when the FakeExit flag (LFLAG4 bit 6) is set -- the
        ROM ORs 0x10 into its hpos word at 0x43EAC and the exit-collision path
        reads it back -- or removed outright (``mob_remove`` at 0x43EBC), which
        is the Exit1of behaviour.
    """
    if not state.level_flags_3 & _LFLAG3_EXIT_PICK_MASK:  # 0x43B6A
        return

    # The scanner walks the records (0x43DA6-0x43DD8), not exit_slot_list, whose 32
    # entries maze 52's 201 exits overflow.
    exits = [
        slot for slot in range(FIRST_PLAYABLE_SLOT, len(state.mobs.link))
        if state.mobs.obj_type(slot) == int(MazeObjIds.EXIT)
    ]
    count = len(exits)
    if count == 0:                                        # 0x43DFA-0x43DFE
        return
    if count == 1:                                        # 0x43ED4-0x43EE8
        state.level_flags_3 &= ~_LFLAG3_EXIT_MOVES
        return

    chosen = state.getrandom(count)                       # 0x43E2E
    state.exit_open_id = exits[chosen]                    # 0x43E8C
    fake_exits = state.level_flags_4 & _LFLAG4_EXIT_FAKE  # 0x43E98
    for index, slot in enumerate(exits):
        if index == chosen:
            continue
        if fake_exits:
            state.mobs.hpos[slot] |= _EXIT_FAKE_MARK      # 0x43EAC
        else:
            from ..playfield import pf_replace
            pf_replace(state, slot, int(MazeObjIds.TILE_FLOOR))   # 0x43EBC: a marker keeps its H and V


# ROM: direct game:0x52B06 | Zero-based exit-table search returning table length on a miss.
def exit_get_id(state: GameState, slot: int) -> int:
    """0x52B06 ``exit_get_id`` -- index of *slot* in ``exit_slots``.

    Returns ``exit_count`` when the slot is not in the list, exactly as the
    ROM's loop falls out at 0x52B2C.
    """
    for index, candidate in enumerate(state.exit_slots):
        if candidate == slot:
            return index
    return len(state.exit_slots)


# ROM: direct game:0x5287C | Moving-exit timer and dispatch boundary; relocation and negative-timer animation are extracted, not maze_randomplace calls.
def main_exit_move(state: GameState) -> None:
    """0x5287C -- relocate the open exit while the ExitMoves flag is set.

    The ROM does not teleport a tile to a random cell (``maze_randomplace``,
    0x42E9A, is the *pickup* placer and is never called from here -- its only
    reference in the whole game ROM is ``maze_addrandompickups``' A3 at
    0x43F7C).  Every exit the maze decoded is already in ``exit_slot_list``, and
    this call walks that list with the stride from 0x5B7FC, destroying the exit
    MOB at the old slot and creating it at the new one (0x528C2-0x52A58).

    Gate (0x52890-0x528B6): ``exit_open_id`` must be nonzero, and either the
    timer has already run out or the ExitMoves flag is set with players on the
    level.  Then:

      * timer reaches **0** -- the swap happens and sound 0x31 plays
        (0x528BC-0x52A58);
      * timer **negative** -- the open/close stamp animation advances one step
        every fourth frame (``_exit_move_animate``, 0x52A5C-0x52AF8);
      * timer reaches **-0x20** -- the exit settles and the timer reloads to
        0x12C (0x52A74), so the true period between moves is 332 frames.

    Reference: doc/04_game_subsystems.md §12.2.
    """
    if not state.exit_open_id:                  # 0x52890
        return
    if state.exit_move_timer > 0 and not (
        state.level_flags_3 & _LFLAG3_EXIT_MOVES and state.level_players_active
    ):
        return                                  # 0x5289A-0x528B6

    state.exit_move_timer -= 1                  # 0x528BA
    if state.exit_move_timer == 0:              # 0x528BC ``bne`` -- swap frame
        _exit_relocate(state)
        return
    if state.exit_move_timer > 0:
        return

    _exit_move_animate(state)                   # 0x52A5C


# ROM: part game:0x5287C | Open/close descriptor animation and settled-floor reload at 0x52A5C-0x52AF8; 0x52A5C is not an inventory entry.
def _exit_move_animate(state: GameState) -> None:
    """0x52A5C-0x52AF8 -- the 32-frame open/close animation, then the reload.

    While ``exit_move_timer`` is negative the ROM stamps one frame of the closing
    script over ``exit_close_id`` and one frame of the opening script over
    ``exit_open_id`` every fourth frame, indexed by ``(-exit_move_timer) >> 2``.  The
    scripts themselves are playfield stamp descriptors reached through
    ``ptr_exit_openclose_anim`` (0x90489C, set from 0x5B81C + floorpattern*0x40
    at 0x44BAA) and drawn by ``pf_stamp_update`` (0x5E536) -- pixels, owned by
    WP-2 -- so what is modelled here is the step counter and the cadence it
    gates, which is what makes an exit take 332 frames rather than 300 to move
    again.

    At -0x20 the exit settles: the timer reloads to 0x12C, the open exit gets its
    resting stamp (0x5C8A0) and the vacated cell's floor is repainted by
    ``pf_floor_update`` (0x5E892) -- the MOB there was already cleared when the
    swap happened, so nothing more is owed to the simulation.
    """
    if state.exit_move_timer & _EXIT_ANIM_STEP_MASK:      # 0x52A62-0x52A6A
        return

    if state.exit_move_timer <= _EXIT_ANIM_SETTLE:        # 0x52A6E
        state.exit_move_timer = _EXIT_MOVE_TIMER_RELOAD   # 0x52A74
        state.exit_anim_frame = 0                         # settled stamp 0x5C8A0
        write_tile_descriptor(state, state.exit_open_id, EXIT_SETTLED_DESC)
        if state.exit_close_id:
            from ..maze import write_floor_descriptor
            write_floor_descriptor(state, state.exit_close_id)
        # 0x52A90-0x52AA4 repaint the vacated cell and leave exit_close_id
        # pointing at it: nothing in the ROM clears it.
        return

    state.exit_anim_frame = (-state.exit_move_timer) >> 2  # 0x52AAC-0x52AB4
    floorpattern = int(getattr(state.maze, "floorpattern", 0) or 0)
    write_tile_descriptor(
        state, state.exit_open_id,
        exit_descriptor(floorpattern, EXIT_ANIM_FRAMES + state.exit_anim_frame),
    )
    if state.exit_close_id:
        write_tile_descriptor(
            state, state.exit_close_id,
            exit_descriptor(floorpattern, state.exit_anim_frame),
        )


# ROM: part game:0x5287C | Exit stride, destination interactions and marker recreation at 0x528C2-0x52A58, with Python logical terrain updates and degenerate-state guards.
def _exit_relocate(state: GameState) -> None:
    """Move the open exit one stride along ``exit_slots`` (0x528C2-0x52A58)."""
    old_slot = state.exit_open_id
    state.exit_close_id = old_slot              # 0x528C8
    state.exit_anim_frame = 0                   # opening/closing scripts frame 0

    count = len(state.exit_slots)
    if count == 0:
        return
    index = exit_get_id(state, old_slot) + _EXIT_ROTATION_OFFSET_BY_COUNT[count]  # 0x528D8
    if index >= count:                          # 0x528EC-0x528F4
        index -= count
    new_slot = state.exit_slots[index]
    state.exit_open_id = new_slot               # 0x52908
    data = getattr(state.maze, "data", None)
    if data is not None and new_slot != old_slot:
        old_row, old_col = unpack_slot(old_slot)
        new_row, new_col = unpack_slot(new_slot)
        data[(old_col, old_row)] = int(MazeObjIds.TILE_FLOOR)
        data[(new_col, new_row)] = int(MazeObjIds.EXIT)
    floorpattern = int(getattr(state.maze, "floorpattern", 0) or 0)
    if new_slot == old_slot:
        # Single-exit maze: the stride wraps straight back. maze_pick_one_exit
        # clears the ExitMoves flag in that case (0x43EDE) so the ROM never gets
        # here; guarded because nothing has actually moved.
        write_tile_descriptor(state, new_slot, exit_descriptor(floorpattern, EXIT_ANIM_FRAMES))
        sound_play(state, 0x31)
        return

    # A hero standing on the destination exits through it (0x5293C-0x52958), the hero its
    # palette names (0x52936: 0x0C-0x0F, then & 3); anything else in the way is removed
    # (0x5296E), the thief with its loot. A hero the thief left with no position has palette
    # 0, so its record is removed like an object's.
    if state.mobs.is_occupied(new_slot):        # 0x52918
        palette = state.mobs.hpos[new_slot] & 0x0F
        if palette >= 0x0C:
            state.movement_type = 1             # 0x5293C
            player_exit_sequence(state, palette & 3, new_slot, int(MazeObjIds.EXIT))
        elif new_slot == state.thief_current_pos:
            from .thief import thief_remove_and_drop_loot

            thief_remove_and_drop_loot(state, -1, 0)    # 0x52976-0x5297E
        else:
            state.mobs.unlink_and_clear(new_slot)       # 0x5296E

    # 0x52984-0x52A32 rebuilds the tile marker from the destination slot. Moving
    # the old record would preserve its old H/V words, making a later exit
    # dissolve appear where the exit used to be.
    from ..maze import placement_geometry

    hpos, vpos = placement_geometry(int(MazeObjIds.EXIT), new_slot)
    state.mobs.picture[new_slot] = 0x8001
    state.mobs.hpos[new_slot] = hpos
    state.mobs.vpos[new_slot] = vpos
    # 0x529DE writes the whole link word, and nothing writes the state word. Where the thief has
    # just dropped its loot, that cuts the chain at this cell.
    state.mobs.link[new_slot] = int(MazeObjIds.EXIT) << 10
    write_tile_descriptor(
        state, new_slot, exit_descriptor(floorpattern, EXIT_ANIM_FRAMES),
    )                                           # 0x529F6

    # 0x529FC-0x52A32 zeroes four of the old marker's words; its state word stays.
    for words in (state.mobs.link, state.mobs.vpos, state.mobs.hpos, state.mobs.picture):
        words[old_slot] = 0
    write_tile_descriptor(state, old_slot, exit_descriptor(floorpattern, 0))   # 0x52A46
    # The sound comes last (0x52A4C), after a hero on the new cell has started to leave.
    sound_play(state, 0x31)
