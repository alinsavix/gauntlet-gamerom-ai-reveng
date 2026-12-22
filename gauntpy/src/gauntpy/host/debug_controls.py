"""Host troubleshooting controls that reuse game-side state writers."""

from __future__ import annotations

from ..game.constants import GameMode, MazeObjIds, PlayerStatus
from ..game.state import GameState


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def debug_add_key(state: GameState, player_index: int) -> bool:
    """Give one active player a key and refresh the modeled inventory panel."""
    if not 0 <= player_index < len(state.players):
        return False
    player = state.players[player_index]
    if not player.active:
        return False
    player.keysnum = (player.keysnum + 1) & 0xFF
    from ..game.subsystems.player_lifecycle import player_inv_update

    player_inv_update(state, player_index)
    return True


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def debug_add_potion(state: GameState, player_index: int) -> bool:
    """Give one active player a potion and refresh the modeled inventory panel."""
    if not 0 <= player_index < len(state.players):
        return False
    player = state.players[player_index]
    if not player.active:
        return False
    player.potionsnum = (player.potionsnum + 1) & 0xFF
    from ..game.subsystems.player_lifecycle import player_inv_update

    player_inv_update(state, player_index)
    return True


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def debug_enable_secret_room(state: GameState) -> bool:
    """Arm the current ordinary maze's ROM objective for normal exit checking."""
    if state.game_mode != int(GameMode.NORMAL):
        return False

    from ..game.subsystems.level_state import in_bonus_room
    from ..game.subsystems.secret_rooms import TRICK_NONE, secret_new_level_setup

    if in_bonus_room(state):
        return False
    if not any(
        player.status == int(PlayerStatus.ALIVE_HERE)
        for player in state.players
    ):
        return False
    if state.secret_trick_id != TRICK_NONE:
        return True

    previous_counter = state.secret_possible_counter
    state.secret_possible_counter = 0
    secret_new_level_setup(state)
    from ..game.subsystems.session import _cancel_solo_only_trick

    _cancel_solo_only_trick(state)
    if state.secret_trick_id == TRICK_NONE:
        state.secret_possible_counter = previous_counter
        return False
    return True


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def debug_force_secret_room(state: GameState, player_index: int) -> bool:
    """Select one live player for the normal secret-room exit handoff."""
    if state.game_mode != int(GameMode.NORMAL):
        return False
    if not 0 <= player_index < len(state.players):
        return False

    from ..game.subsystems.level_state import in_bonus_room
    from ..game.subsystems.secret_rooms import TRICK_NONE

    if in_bonus_room(state):
        return False
    # The ROM does not consult secret_player until the destination is past level
    # six (show_level_start_screen 0x44DCA).
    if state.levelnum_current < 6:
        return False
    if state.players[player_index].status != int(PlayerStatus.ALIVE_HERE):
        return False
    # Disable ordinary objective producers so another player cannot replace the
    # explicitly selected winner before the last exit dissolve completes.
    state.secret_trick_id = TRICK_NONE
    state.secret_player = player_index
    return True


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def demo_skip_stick(state: GameState, player: int, raw: int) -> None:
    """Hand the keyboard's stick to position 1 for as long as the demo runs.

    A cabinet leaves the demo through the sticks at positions 1 and 2 (block 4 at
    0x4474E); position 0's stick is ignored there.  A host with one keyboard has
    only one stick, so it stands in for position 1 and the ROM's own path, lockout
    included, does the rest.  The demo's heroes read recorded input, not this word.
    """
    if player in (1, 2):
        return
    state.player_input_raw[1] = (
        0xFF0F | (raw & 0x00F0) if state.game_mode == int(GameMode.DEMO) else 0xFFFF
    )


# ROM: infrastructure | Host lifecycle, I/O or inspection infrastructure; no game/OS-ROM callable counterpart.
def debug_skip_level(state: GameState) -> bool:
    """Enter the next rotation level's ordinary splash, preserving survivors."""
    if state.game_mode != int(GameMode.NORMAL):
        return False
    survivors = [
        index for index, player in enumerate(state.players)
        if (
            player.status in (
                int(PlayerStatus.ALIVE_HERE),
                int(PlayerStatus.ALIVE_NEXT),
            )
            or player.status == int(PlayerStatus.EXITING)
        )
    ]
    if not survivors:
        return False

    from ..game.subsystems.level_state import in_bonus_room, in_secret_room
    from ..game.subsystems.level_transitions import (
        _finish_level_end, advance_level_countdowns, compute_next_level,
    )
    from ..game.subsystems.secret_rooms import _secret_room_payout, secret_check
    from ..game.subsystems.treasure_rooms import show_level_end_bonus_screen

    old_level = state.levelnum_current
    was_bonus_room = in_bonus_room(state)
    was_secret_room = in_secret_room(state)
    transition_in_flight = any(
        state.players[index].status == int(PlayerStatus.EXITING) for index in survivors
    )
    if not was_bonus_room and not transition_in_flight:
        compute_next_level(state, int(MazeObjIds.EXIT))

    for index in survivors:
        player = state.players[index]
        player.status = int(PlayerStatus.ALIVE_NEXT)

    advance_level_countdowns(state)
    if was_bonus_room:
        if was_secret_room:
            if state.level_players_active == 0:
                # The room's start screen is up and its challenger not yet placed, so
                # no inventory has been stashed. Cancel the winner without a payout.
                state.secret_player = -1
            else:
                # A skipped active challenge is a timeout: forfeit its award,
                # but return the inventory stashed on entry.
                _secret_room_payout(state, False)
            state.secret_need_hint = 0
            state.treasure_timer = 0
            state.treasure_voice_set = 0
            state.treasure_announcement_delay = 0xFFFF
            state.levelnum_current = state.level_next or old_level + 1
            if state.maze_next:
                state.mazenum_current = state.maze_next
        else:
            # Settle collected treasure and commit the queued ordinary position,
            # but skip the host-unhelpful bonus tally hold, and the display mode with it.
            show_level_end_bonus_screen(state)
            state.game_mode = int(GameMode.NORMAL)
    else:
        secret_check(state)
        state.levelnum_current = state.level_next or old_level + 1
        state.mazenum_current = state.maze_next

    # Every hero has left now, as when each one's exit has run out (0x4A6E6).
    state.level_players_active = 0
    if not _finish_level_end(state):
        raise RuntimeError(
            "debug level skip could not load "
            f"level {state.levelnum_current} / maze {state.mazenum_current}"
        )
    return True
