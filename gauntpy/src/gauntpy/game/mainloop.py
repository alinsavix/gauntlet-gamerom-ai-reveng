"""The main loop -- ``g2mainloop`` (0x42A66).

One trip through this loop advances every system in the game by exactly one
frame, sixty times a second. The body is a straight line of 28 calls in a fixed
order, plus ``one_time_init`` before the first frame.

``game_frame`` below is that straight line, written as a straight line. The
order is load-bearing -- money and controls are read before anything can be
skipped, the world simulates, presentation reports on the result, and
persistence and sound flush last -- so it is expressed as ordinary sequential
calls rather than a table something walks. ROM addresses are comments, for
cross-referencing the disassembly.

``tests/test_mainloop.py`` parses this module and checks the call order against
``doc/generated/main_loop_contracts.csv``, so the sequence cannot drift from the
ROM's without a test failing.

Reference: ``doc/03_game_rom_structure.md`` §2.1-2.5; ``book/07_the_games_clock.md``.
"""

from __future__ import annotations

from .constants import FRAME_OVERFLOW_SET
from .state import GameState
from .subsystems.attract import main_attract, main_logo_updcolors
from .subsystems.boot import one_time_init
from .subsystems.camera import main_scroll_playfield
from .subsystems.display import alpha_palette_vblank, potion_flash_vblank
from .subsystems.dragon import main_handle_dragon
from .subsystems.eeprom import eeprom_periodic_write
from .subsystems.exits import main_exit_move
from .subsystems.input import input_debounce
from .subsystems.maze_objects import (
    main_cycle_tport_and_ffield,
    main_open_doors,
    main_walls_cyclic_move,
    main_walls_random_move,
    playfield_palette_vblank,
)
from .subsystems.monsters import main_move_monsters
from .subsystems.player_lifecycle import (
    main_handle_death,
    main_health_countdown,
    player_hurt_palette_vblank,
)
from .subsystems.players import main_move_players
from .subsystems.potions import main_handle_potions
from .subsystems.score import (
    main_msgbox_countdown,
    main_score_display,
    main_score_update,
)
from .subsystems.session import (
    character_select_input_update,
    coincheck,
    main_start_game,
)
from .subsystems.shots import main_handle_shots
from .subsystems.sound import main_update_sound, sound_response
from .subsystems.thief import main_start_thief, main_thief_anim
from .subsystems.treasure_rooms import main_treasure_timer


# ROM: part game:0x42A66 | Extracted per-frame dispatch band of g2mainloop; initialization, VBLANK wait and overflow tail are separate; host pause can omit the treasure timer.
def game_frame(state: GameState, *, treasure_timer_paused: bool = False) -> None:
    """Advance the world; optionally omit only the host-paused bonus timer."""

    # 0x42A8E restores the ordinary floor color before this frame can arm a
    # one-field potion flash for the next VBLANK.
    state.playfield_color_latch = state.playfield_color_base

    # Three services that run no matter what: money and controls are sampled
    # before anything can be skipped.
    main_logo_updcolors(state)              # 0x4DCBA
    input_debounce(state)                   # 0x40644
    coincheck(state)                        # 0x42B6A

    # The dialog gate. One word in RAM freezes the entire gameplay band as a
    # block: monsters halt, shots hang in the air, health stops draining. Not a
    # slow-down -- the code that would advance any of them simply does not run.
    if state.dialog_timer == 0:
        main_cycle_tport_and_ffield(state)  # 0x40528
        main_handle_potions(state)          # 0x46FEA
        main_open_doors(state)              # 0x45C00
        main_handle_shots(state)            # 0x474F6
        main_move_players(state)            # 0x4A53A
        main_scroll_playfield(state)        # 0x46CAA
        main_move_monsters(state)           # 0x49034
        main_handle_dragon(state)           # 0x54454
        main_thief_anim(state)              # 0x4E8DC
        main_start_thief(state)             # 0x4DEB8
        main_health_countdown(state)        # 0x466F6
        if not treasure_timer_paused:
            main_treasure_timer(state)      # 0x4D29E
        main_handle_death(state)            # 0x4664C
        main_exit_move(state)               # 0x5287C
        main_walls_cyclic_move(state)       # 0x5E62A
        main_walls_random_move(state)       # 0x5E41A

    # Presentation and housekeeping, which also always run. The message box
    # counts itself down, coins are still accepted, and sound still drains,
    # even while the world above is frozen.
    main_msgbox_countdown(state)            # 0x4CCBC
    character_select_input_update(state)    # 0x42DF4
    main_start_game(state)                  # 0x4800C
    main_score_update(state)                # 0x4715E
    main_score_display(state)               # 0x457C0
    main_attract(state)                     # 0x44562
    eeprom_periodic_write(state)            # 0x431EE
    sound_response(state)                   # 0x42D0A
    main_update_sound(state)                # 0x4AE20


# ROM: part game:0x42A66 | Extracted semaphore/overflow tail of g2mainloop, not an independently identified ROM callable.
def check_frame_overflow(state: GameState) -> None:
    """The loop's most self-aware moment.

    If the VBLANK flag is already set again, the display finished another field
    while we were still working: the frame ran long. Set ``frame_overflow`` to
    8. Otherwise halve it, so the signal decays to zero after a few good frames.

    This is more than a diagnostic. While it is nonzero the generator spawn
    probability is forced to zero, so an overloaded machine stops *adding* to
    the crowd instead of stuttering its display. It does not bound how many
    monsters are processed -- the chain walk still visits every one.
    """
    if state.vblank_semaphore:
        state.frame_overflow = FRAME_OVERFLOW_SET
    else:
        state.frame_overflow >>= 1


# ROM: part game:0x42A66,game:0x4017E | One-frame host stepping combines loop semaphore consumption with interrupt-side frame-counter publication; palette hooks are delegated and the full interrupt body is not modeled.
def tick(state: GameState, *, treasure_timer_paused: bool = False) -> None:
    """Consume one VBLANK and run one frame.

    Deliberately not tied to a clock: the host decides whether this happens on
    a 60 Hz timer, as fast as possible in a headless test, or one keypress at a
    time in a debugger. Determinism lives here -- same state, same inputs, same
    RNG seed produces the same frame, always. ``treasure_timer_paused`` is the
    playable host's explicit non-arcade F8 gate around only call 15.
    """
    # VBLANK comes first and reads the frame counter the last pass left; the loop
    # body counts this frame only once it starts (0x42A86).
    state.vblank_scroll_word = (state.scroll_y << 7) & 0xFFFF     # 0x4018E-0x4019C
    state.vblank_hscroll_word = state.scroll_x & 0xFFFF           # 0x401A2
    potion_flash_vblank(state)
    player_hurt_palette_vblank(state)
    alpha_palette_vblank(state)
    playfield_palette_vblank(state)
    state.frame_counter = (state.frame_counter + 1) & 0xFFFF
    state.vblank_semaphore = 0

    game_frame(state, treasure_timer_paused=treasure_timer_paused)

    check_frame_overflow(state)


# ROM: direct game:0x42A66 | Named non-returning loop boundary; host wait/present and tick replace the beam wait and extracted frame body, without claiming hardware equivalence.
def g2mainloop(state: GameState, host) -> None:  # noqa: ANN001
    """Run forever, locked to the beam. Never returns; the original never does.

    The loop does not free-run. It spins until the VBLANK interrupt raises the
    semaphore, consumes it, performs one full update, and goes back to waiting.
    Every quantity in the game that involves time is therefore denominated in
    frames.

    ``host`` supplies ``wait_for_vblank()`` and ``present(state)``. Most callers
    want ``tick()`` directly instead of this.
    """
    one_time_init(state)

    while True:
        host.wait_for_vblank(state)
        tick(
            state,
            treasure_timer_paused=bool(
                getattr(host, "treasure_timer_paused", False)
            ),
        )
        host.present(state)
