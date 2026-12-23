"""tools/demo_compare.py: the trace reader, the pokes, and poked runs pinned to MAME."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

from gauntpy.game.constants import GameMode, MazeObjIds, PlayerStatus
from gauntpy.game.mainloop import tick
from gauntpy.game.maze import reset_and_load_level
from gauntpy.game.state import GameState
from gauntpy.game.subsystems.player_lifecycle import main_health_countdown, player_join

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "demo_compare.py"
_SPEC = importlib.util.spec_from_file_location("gauntpy_demo_compare", _TOOL)
demo_compare = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = demo_compare
_SPEC.loader.exec_module(demo_compare)


def _frame(frame: int, iteration: int, seed: int) -> str:
    fields = ["F", frame, f"{iteration:x}", "0", f"{seed:x}"] + ["0"] * 13
    return ",".join(str(field) for field in fields) + "\n"


def test_a_trace_keeps_the_last_sample_of_each_iteration(tmp_path):
    trace = tmp_path / "trace.txt"
    trace.write_text(
        "MAME's start-up chatter\n"
        + _frame(27, 0, 0x1111) + "M,40,100,0,0,0,0\n"   # setup, before the demo's first iteration
        + _frame(28, 1, 0x2222)                          # a lag frame: mid-iteration
        + _frame(29, 1, 0x3333) + "M,40,200,400,8000,1012,312\n"
        + _frame(30, 2, 0x4444),
        encoding="utf-8",
    )
    iterations = demo_compare.load_trace(trace)
    assert sorted(iterations) == [1, 2]
    assert iterations[1][0]["seed"] == 0x3333
    assert iterations[1][1][40] == (0x200, 0x400, 0x8000, 0x1012, 0x312)
    assert iterations[2][1][40] == (0x200, 0x400, 0x8000, 0x1012, 0x312), "a slot keeps its last dump"


def test_the_families_poke_moves_monsters_and_their_generators():
    state = GameState()
    mobs = state.mobs
    for slot, obj_type in ((33, MazeObjIds.MONST_GHOST), (34, MazeObjIds.MONST_GRUNT),
                           (35, MazeObjIds.MONST_AUX_GRUNT), (36, MazeObjIds.GEN_GHOST1),
                           (37, MazeObjIds.GEN_GRUNT3), (38, MazeObjIds.GEN_AUX_GRUNT2),
                           (39, MazeObjIds.MONST_ACID)):
        mobs.create(slot, tile=0x2300, hpos=0x4005, vpos=0x8012, obj_type=int(obj_type))
    demo_compare.POKES["families"][1](state)
    assert [mobs.obj_type(slot) for slot in range(33, 40)] == [
        MazeObjIds.MONST_DEMON, MazeObjIds.MONST_LOBBER, MazeObjIds.MONST_SORC,
        MazeObjIds.GEN_DEMON1, MazeObjIds.GEN_LOBBER3, MazeObjIds.GEN_SORC2,
        MazeObjIds.MONST_ACID,
    ]
    assert mobs.hpos[33] & 0xF == 8, "a demon's health nibble"
    assert mobs.hpos[34] & 0xF == 0xB
    assert mobs.hpos[39] == 0x4005, "other records are left alone"


def _run_demo(poke: str):
    """Yield (iteration, state) through the poked demo, poking as the capture did."""
    state = demo_compare.new_demo(poke)
    poke_at, poke_fn = demo_compare.POKES[poke] or (None, None)
    iteration = 0
    while True:
        tick(state)
        iteration += 1
        yield iteration, state
        if iteration == poke_at:
            poke_fn(state)


#: traces/mame/poked/families.txt, MAME 0.289: slot 850 is a demon, and at 5315 it fires
#: on frame 6 of its walk.  iteration: (seed, picture, H, V, state word >> 10).
_FAMILIES_SLOT_850 = {
    5314: (0xC264, 0x192D, 0x8B07, 0x2492, 0x37),
    5315: (0xEF88, 0x19D8, 0x8B17, 0x2492, 0x00),
    5352: (0x94A6, 0x1A63, 0x8B17, 0x2492, 0x10),
}


def test_a_poked_demon_fires_from_frame_zero_as_on_mame():
    """S-199.  With the demo's ghosts and grunts poked into other families, the whole run
    matched the capture; these are the samples around the first shot that used to split
    the two, and the run's end."""
    for iteration, state in _run_demo("families"):
        if iteration in _FAMILIES_SLOT_850:
            mobs = state.mobs
            assert (
                state.rng.seed, mobs.picture[850], mobs.hpos[850] & 0xFFFF,
                mobs.vpos[850] & 0xFFFF, mobs.state(850) & 0x3F,
            ) == _FAMILIES_SLOT_850[iteration], iteration
        if iteration == 7200:
            elf = state.players[1].mob_slot
            assert (state.rng.seed, elf, state.mobs.hpos[elf] & 0xFFFF, state.mobs.vpos[elf] & 0xFFFF) == (
                0xDE1F, 0x91, 0x840D, 0xDA12,
            )
            break


def test_monsters_still_see_a_hero_on_the_frame_it_dies():
    """S-200, from traces/mame/poked/death.txt, MAME 0.289.

    A dialog holds the gameplay band until 1609, so the Elf's zero health is first read
    then.  The acid blobs in slots 131 and 133 step that frame, because
    main_health_countdown runs after main_move_monsters, and the Elf leaves its drop.
    """
    for iteration, state in _run_demo("death"):
        mobs = state.mobs
        if iteration == 1608:
            assert state.players[1].mob_slot == 201
            assert (mobs.hpos[131] & 0xFFFF, mobs.vpos[131] & 0xFFFF) == (0x1601, 0xD792)
            assert (mobs.hpos[133] & 0xFFFF, mobs.vpos[133] & 0xFFFF) == (0x2601, 0xDA92)
        elif iteration == 1609:
            assert state.rng.seed == 0x324D
            assert state.players[1].mob_slot == 0
            assert (mobs.hpos[131] & 0xFFFF, mobs.vpos[131] & 0xFFFF) == (0x1601, 0xD812)
            assert (mobs.hpos[133] & 0xFFFF, mobs.vpos[133] & 0xFFFF) == (0x2681, 0xDA12)
            assert (mobs.picture[201], mobs.obj_type(201)) == (0x09BD, 0x1E)
        elif iteration == 2208:
            assert state.rng.seed == 0x947B
            break


def test_a_poked_lobber_run_matches_mame():
    """S-203, from traces/mame/poked/lobbers.txt, MAME 0.289.

    At 5400 a rock lands and its impact effect (slot 14) takes the ROM's odd depth key,
    so a passing rock (slot 11) sorts behind it.  At 5496 the Elf turns from its fight,
    which ends it and starts another, so the lobber survives the blow gauntpy used to
    land at 5500 and the two runs stay together to the end.
    """
    for iteration, state in _run_demo("lobbers"):
        mobs = state.mobs
        if iteration == 5400:
            assert (mobs.next_slot(11), mobs.prev_slot(11)) == (850, 14)
            assert (mobs.next_slot(14), mobs.prev_slot(14)) == (11, 685)
        elif iteration == 5496:
            assert mobs.picture[state.players[1].mob_slot] == 0x16B4
        elif iteration == 5500:
            assert state.rng.seed == 0xFF77
            assert (mobs.picture[914], mobs.hpos[914] & 0xFFFF) == (0x1BC7, 0x8C99)
            assert mobs.vpos[state.players[1].mob_slot] & 0xFFFF == 0x1012
        elif iteration == 7200:
            elf = state.players[1].mob_slot
            assert (state.rng.seed, elf, mobs.hpos[elf] & 0xFFFF, mobs.vpos[elf] & 0xFFFF) == (
                0x6D00, 0x248, 0x3F0D, 0x6812,
            )
            break


#: MAME 0.289 with ``demo_compare.py capture --poke throw``.  iteration: (seed, the Elf's cell, H, V, shot picture).
_THROW_MILESTONES = {
    152: (0xFCCA, 0x21, 0x060D, 0xF012, 0), 153: (0xA8EF, 0x21, 0x060D, 0xF012, 0x1C84),
    154: (0xC8E1, 0x21, 0x060D, 0xEF12, 0), 400: (0xA2B2, 0xC1, 0x060D, 0xCA12, 0),
    3000: (0xF668, 0x141, 0x068D, 0xA812, 0),
}


def test_a_throw_left_by_the_last_game_spoils_one_demo_as_on_mame():
    """S-318.  The Elf finishes the throw, starts late, and never leaves; the next hero there is free of it."""
    for iteration, state in _run_demo("throw"):
        if iteration == 1:
            assert state.player_shooting[1] == -1, "neither the demo's setup nor joining clears it"
        elf = state.players[1]
        if iteration in _THROW_MILESTONES:
            slot = elf.mob_slot
            assert (state.rng.seed, slot, state.mobs.hpos[slot] & 0xFFFF, state.mobs.vpos[slot] & 0xFFFF,
                    state.mobs.picture[2]) == _THROW_MILESTONES[iteration], iteration
        assert elf.status == PlayerStatus.ALIVEHERE, iteration
        if iteration == 7200:
            break
    assert state.player_shooting[1] == 0
    for iteration, state in _run_demo("none"):
        assert not state.mobs.picture[2] or iteration > 1000, "the recording's own first shot comes far later"
        if state.players[1].status != PlayerStatus.ALIVEHERE:
            break
    assert iteration < 7200, "the unspoiled Elf leaves by the exit"


def test_dying_in_a_throw_leaves_it_for_the_next_hero():
    """S-318.  0x467AC-0x46A1C clears the hero's slot but not 0x9049B4 or 0x9049BC."""
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=6)
    player_join(state, 1)
    state.player_shooting[1], state.players[1].anim_counter, state.players[1].health = -1, 2, 0
    main_health_countdown(state)
    assert state.players[1].mob_slot == 0
    assert (state.player_shooting[1], state.players[1].anim_counter) == (-1, 2)


#: MAME 0.289 with ``demo_compare.py capture --poke fight``.  iteration: (seed, the Elf's cell, H, V, score).
_FIGHT_MILESTONES = {
    152: (0xFCCA, 0x21, 0x060D, 0xF012, 0), 157: (0xF769, 0x21, 0x060D, 0xED12, 0),
    400: (0xA2B2, 0xC1, 0x060D, 0xCB12, 0), 3000: (0x955F, 0x141, 0x068D, 0xA812, 100),
    7200: (0x8F5D, 0x21, 0x060D, 0xF012, 100),
}


def test_a_blow_left_by_the_last_game_spoils_one_demo_as_on_mame():
    """S-319.  The Elf finishes a dead hero's blow, starts late, and never leaves."""
    for iteration, state in _run_demo("fight"):
        elf = state.players[1]
        if iteration == 1:
            assert state.player_fighting_dir[1] == 5, "neither the demo's setup nor joining clears it"
        if iteration in _FIGHT_MILESTONES:
            slot = elf.mob_slot
            assert (state.rng.seed, slot, state.mobs.hpos[slot] & 0xFFFF, state.mobs.vpos[slot] & 0xFFFF,
                    elf.score) == _FIGHT_MILESTONES[iteration], iteration
        assert elf.status == PlayerStatus.ALIVEHERE, iteration
        if iteration == 7200:
            break
    assert state.player_fighting_dir[1] == 0


def test_the_demos_bag_pays_what_the_last_game_left_as_on_mame():
    """S-319.  0x904B56 is not set for the demo: the Elf's bag at 1024 pays nothing after power-on, 2,000 after a dragon."""
    for poke, before, after, popup in (("none", 100, 100, 0x1DB4), ("bag", 100, 2100, 0x1DBA)):
        for iteration, state in _run_demo(poke):
            if iteration == 1023:
                assert state.players[1].score == before
            if iteration == 1024:
                assert (state.players[1].score, state.mobs.picture[0x11]) == (after, popup)
                break
