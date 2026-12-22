"""One hero step as ``main_move_players`` makes it, for tests that name directions held."""

from __future__ import annotations

from gauntpy.game.state import GameState
from gauntpy.game.subsystems import player_movement


def step_hero(state: GameState, player_index: int, directions: int = 0) -> int:
    """Call ``player_try_move`` at the hero's own speed with these ``JOY_*`` bits held.

    The caller sets ``movement_type`` (2 from the main loop) where the test needs the first pass.
    With no direction held the call still ends at the cell test, as the ROM's does.
    """
    speed = player_movement._player_speed_units(state, state.players[player_index])
    state.player_fight_contact = False                       # 0x4AA12
    return player_movement.player_try_move(state, player_index, speed, 0xFFFF & ~directions)
