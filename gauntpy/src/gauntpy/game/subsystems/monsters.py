"""Camera-bounded monster/generator traversal and shared monster dispatch.

Movement, shooting, spawning, contact, and MOB-state operations live in their
own modules. Public routine aliases below preserve the existing entry points
without wrapper calls.

Reference: ``doc/04_game_subsystems.md`` §3 (all of it);
``doc/generated/monster_combat_contracts.csv``; ``book/04_the_horde.md``.

Traversal and dispatch invariants:

- ``main_move_monsters`` selects a camera-bounded arc between two SLIP bucket
  heads. ``monsters_everything`` walks from the near head, wrapping as needed,
  until the next entry reaches ``monster_iter_ptr`` (0x904A60), the far-edge
  marker. It does not process the entire depth chain every frame.
- There is **no jump table**. One shared handler (0x4119A) with branches.
- ``D6`` in the original is ``monster_index * 4``, **not** an object type.
  Here it is just ``monster_index = obj_type - MONST_GHOST`` (0-9).
- ``monster_slowmo_timer`` skips the entire pass on even frames -- it is a
  global effect on monsters, not a player debuff.
- Generators are throttled by ``frame_overflow``, which zeroes their spawn
  probability; it does not cap how many monsters are processed.
- The cadence word the whole pass runs on is **not** ``frame_counter`` itself.
  ``monsters_everything`` loads ``d6`` from ``frame_counter`` (0x904006) and
  *doubles* it (0x40EEC) when slow-motion is off; under slow-motion it keeps
  the undoubled value and only runs on odd frames (0x40EE0).  Every ``& 6`` /
  ``& 0x1E`` stagger below is therefore against that derived word, which keeps
  a creature's cadence the same per monster pass, so slow-motion halves it in
  real time: ``& 6`` passes every 4th frame (8th under slow-motion) and
  ``& 0x1E`` every 16th (32nd).
- A monster or generator outside the **culling rectangle** (0x40FF6-0x4101A) is
  skipped entirely for the frame, and shooters additionally need to be inside
  the smaller ``monster_shooter_in_view`` box (0x41B52).  Both are anchored on
  the origins ``main_move_monsters`` derives from the camera (0x49052).
- The LFLAG1 "odd angle" flags do not change speed: they swap the *aiming*
  routine for a family so it can only face diagonals (0x40E02 + 0x41810).

Movement model. The original moves a monster by relocating its
record to a new cell (``move_mob_slot`` -- "identity is location"), tracking a
pixel position inside ``mob_hpos``/``mob_vpos``. The monster mover keeps that dual
representation: each axis component of the heading is probed with a ray march
(0x5E10C and friends), the components that
came back clear are kept -- which is what makes a diagonal walker slide along a
wall -- and the record is relocated when the resulting position lands in a new
cell. The animation counter in the state word's top three bits drives the
whole thing: creatures hold a pose for eight gated frames, and the *wrap* is
what releases the next step, shot or blink.  A generated creature is created
with the exact walk frame its heading names (``monster_anim_walk_tbl``, 0x40DB2),
so it has real artwork from the frame it appears. The game selects later
animation frames through ``monster_update_anim_tile`` and owns the live MOB
picture and palette/tier words; the renderer consumes those words.
"""

from __future__ import annotations

from ..constants import (
    GENERATOR_TYPES,
    MONSTER_TYPES,
    MazeObjIds,
)
from ..coords import POS_SHIFT
from ..mob import LINK_MASK, UPPER_MASK, UPPER_SHIFT, EndlessWalk
from ..state import GameState
from .sound import sound_play as _sound_play


# Internal dependencies come directly from their implementation owners.
from .monster_data import (
    _HPOS_FLAG_ATTACK,
    _HPOS_FLAG_MOVING,
    _MONSTER_ODDANGLE_TABLE,
)
from .monster_movement import _monster_move_engine
from .monster_spawning import _handle_generator, _supersorc_dispatch
from .monster_state import (
    _anim_add_high,
    _anim_advance,
    _monster_index,
    _set_direction,
)

# Limited compatibility exports: public routines and the generator retry value.
from .score import player_add_score_with_mult as player_add_score_with_mult
from .monster_contact import (
    monster_playerhit as monster_playerhit,
    player_hurt_speech_timer as player_hurt_speech_timer,
)
from .monster_movement import (
    apply_direction_from_delta as apply_direction_from_delta,
)
from .monster_shooting import (
    find_unused_shot as find_unused_shot,
    monster_create_shot as monster_create_shot,
    monster_find_and_shoot as monster_find_and_shoot,
    monster_shooter_in_view as monster_shooter_in_view,
)
from .monster_spawning import (
    GENERATOR_RETRY_RELOAD as GENERATOR_RETRY_RELOAD,
    generator_candidate_slot as generator_candidate_slot,
    handle_generate as handle_generate,
    monster_walk_picture as monster_walk_picture,
    supersorc_place as supersorc_place,
    tile_occupancy_test as tile_occupancy_test,
    tile_on_screen_d4 as tile_on_screen_d4,
)
from .monster_state import (
    _ANIM_IT_SPECIAL,
    monster_set_anim_picture,
    monster_show_attack,
    monster_show_moving,
    monster_update_anim_tile as monster_update_anim_tile,
)

# Slow-motion looping-sound cues (§3.3, refs/soundcmds.csv).  The ROM plays
# 0x38 as the timer passes 0x1E and 0x39 as it reaches 0 (0x40EC0/0x40ED2);
# refs/soundcmds.csv labels 0x38 "End of Slow Motion" and 0x39 "Slow Motion
# Silencer", i.e. the *names* in the CSV are the other way round.  Behaviour
# below follows the ROM.
_SOUND_SLOWMO_SILENCER = 0x38   # fires as the timer passes 0x1E
_SOUND_SLOWMO_END = 0x39        # fires as the timer reaches 0

# Acid acts once every 16 frames, 32 under slow-motion: (frame_word & 0x1E) == 0
# with the doubled frame word (0x413E6).
_ACID_RATE_MASK = 0x1E

# Treasure shimmer (0x40FCC-0x40FDA): picture + 9, wrapping 0x999 -> 0x987.
_TREASURE_SHIMMER_FIRST = 0x987
_TREASURE_SHIMMER_STEP = 9
_TREASURE_SHIMMER_END = 0x99A

# =============================================================================
# Culling rectangle (0x49052 origins, 0x40FF6 test, 0x41B52 shooter box)
# =============================================================================
# main_move_monsters derives two origins from the camera:
#     monster_cull_h_origin = (pf_hscroll - 0x17) << 7
#     monster_cull_v_origin = (0xF9 - pf_vscroll_lo) << 7
# and both are stored, and compared against, as native position words.
_CULL_H_BIAS = 0x17
_CULL_V_BIAS = 0xF9
_CULL_WIDTH = 0x7F80        # 255 px across
_CULL_HEIGHT = 0x8380       # 263 px down: a screen-sized box on the camera


# ROM: part game:0x49034 | Extracts camera-derived culling origins at 0x49052-0x49076.
def _update_cull_rect(state: GameState) -> None:
    """0x49052-0x49076 -- re-anchor the culling rectangle on the camera."""
    state.monster_cull_h_origin = ((state.scroll_x - _CULL_H_BIAS) << POS_SHIFT) & 0xFFFF
    state.monster_cull_v_origin = ((_CULL_V_BIAS - state.scroll_y) << POS_SHIFT) & 0xFFFF


# ROM: part game:0x40FAE,game:0x40E6A | Shares the ordinary core culling test at 0x40FF6 and alternate potion-scan test at 0x41560.
def _in_cull_rect(state: GameState, slot: int) -> bool:
    """0x40FF6-0x4101A -- whether a creature is processed at all this frame."""
    if ((state.mobs.hpos[slot] - state.monster_cull_h_origin) & 0xFFFF) >= _CULL_WIDTH:
        return False
    return ((state.mobs.vpos[slot] - state.monster_cull_v_origin) & 0xFFFF) < _CULL_HEIGHT


# =============================================================================
# Top-level main-loop call
# =============================================================================

# ROM: direct game:0x49034 | Camera-bounded per-frame dispatch entry.
# ROM: part game:0x40E6A | Also contains the potion diversion and slow-motion timer/gate moved out of monsters_everything.
def main_move_monsters(state: GameState) -> None:
    """0x49034 -- advance monsters and generators in the camera-bounded arc.

    Re-anchors the culling rectangle on the camera, picks the arc of the depth
    chain the walk will cover, applies the global slow-motion gate (which
    halves the monster update rate without touching players), and then walks
    that arc.

    With no player on the level the ROM returns before touching any of it
    (0x4904E), so an empty maze freezes its monsters.
    """
    if state.level_players_active <= 0:
        return
    _update_cull_rect(state)

    # 0x49076-0x490CC: two SLIP bucket heads bracket the on-screen band of the
    # chain -- the walk starts at one and stops at the other.
    start_slot = _walk_band_head(state, _WALK_START)
    state.monster_iter_ptr = (_walk_band_head(state, _WALK_STOP)
                              or state.mobs.depth_list_head)

    # monsters_everything 0x40E9A branches to the potion scan instead of its
    # ordinary walk while the one-field color latch differs from the level
    # floor color. This keeps surviving/revealed targets from acting afterward.
    # The scan walks the same band, from the same start.
    if state.playfield_color_latch != state.playfield_color_base:
        from .potions import potion_blast

        owner = state.potion_player & 0x03
        potion_blast(
            state, owner, shot_triggered=bool(state.potion_player & 0x04),
            start_slot=start_slot,
        )
        return

    slowmo = state.monster_slowmo_timer > 0
    if slowmo:
        state.monster_slowmo_timer -= 1
        if state.monster_slowmo_timer == _ACID_RATE_MASK:   # 0x1E
            _sound_play(state, _SOUND_SLOWMO_SILENCER)       # 0x38
        elif state.monster_slowmo_timer == 0:
            _sound_play(state, _SOUND_SLOWMO_END)            # 0x39
        # While slow-motion is active the whole walk is dropped on even frames.
        if (state.frame_counter & 1) == 0:
            return

    monsters_everything(state, _frame_word(state, slowmo), start_slot)


# ROM: part game:0x40E6A | Extracts the slow-motion-dependent cadence-word preparation at 0x40EE0-0x40EEC.
def _frame_word(state: GameState, slowmo: bool) -> int:
    """``d6`` -- the cadence word every stagger in the pass is taken against.

    ``frame_counter`` doubled (0x40EEC) unless slow-motion is running, in which
    case the raw value is used and only odd frames run at all (0x40EE0).  The
    doubling keeps a creature's real-time cadence the same either way.
    """
    if slowmo:
        return state.frame_counter & 0xFFFF
    return (state.frame_counter * 2) & 0xFFFF


# ROM: direct game:0x40E6A | Represents the monster-walk entry; setup, alternate potion processing and family bodies are split across helpers.
# ROM: part game:0x40FAE | Retains the shared core's iteration and continuation behavior; not a second independent Python callable.
def monsters_everything(state: GameState, frame_word: int | None = None,
                        start_slot: int | None = None) -> None:
    """0x40E6A -- walk the on-screen arc of the depth chain.

    The walk enters at ``start_slot`` and runs forward -- wrapping from the end
    of the chain back to its head, exactly as the ROM wraps to
    ``priority_bucket_heads`` -- until it reaches ``monster_iter_ptr``, the
    bucket head that marks the far edge of the visible band.  Because the chain
    is sorted top-to-bottom, that arc *is* the band of creatures near the
    screen; the culling rectangle then trims the corners.

    The marker can move while the walk is on it: a creature that is the marker
    and steps or teleports into a free cell takes it along (0x41386, 0x410AC),
    and one that removes itself hands it to its predecessor, or to the chain's
    tail when it had none (0x414FE-0x4151A).  That second case also leaves the
    marker unfinished (``monster_walk_finish``): the walk then takes the new
    marker too, stepping the marker on to the record after it (0x414D8-0x414FA),
    and stops when it gets there.  Both arise only when the walk starts on the
    marker, which it does when the band heads either side of the screen name
    the same record.
    """
    if frame_word is None:
        frame_word = _frame_word(state, state.monster_slowmo_timer > 0)

    if state.mobs.depth_list_head == 0:
        state.monster_iter_ptr = 0
        return
    if start_slot is None:
        start_slot = _walk_band_head(state, _WALK_START)

    mobs = state.mobs
    link = mobs.link
    state.monster_walk_finish = True                # 0x40E96: the flag starts set
    slot = start_slot or mobs.depth_list_head
    for _ in range(2 * len(mobs.picture) + 2):    # cycle guard
        if slot == 0 or mobs.depth_list_head == 0:
            return
        # 0x40FAE reads the link before the record is processed.
        word = link[slot]
        # Most of the arc is walls and floor items, which the dispatch would turn away on
        # their type alone: it is decoded here, once, as 0x40FB4 does.
        if ((word >> UPPER_SHIFT) & UPPER_MASK) in _WALKED_TYPES:
            _dispatch_chain_entry(state, slot, frame_word)
        # 0x414C2-0x414C8: a zero link wraps to the chain's first record, read after the
        # record was processed, so a creature that relocated and re-headed the list
        # cannot strand the walk. 0x414D0 compares *after* processing, so the entry
        # the walk starts on is always handled even when it is the marker itself.
        slot = (word & LINK_MASK) or mobs.depth_list_head
        if slot != state.monster_iter_ptr:
            continue
        if state.monster_walk_finish:
            return
        # 0x414DE-0x414FA: take the marker as well, then stop at the record after it.
        state.monster_iter_ptr = mobs.next_slot(slot) or mobs.depth_list_head
        state.monster_walk_finish = True
    raise EndlessWalk(mobs, slot, "the monsters' walk of the list of objects (0x40E6A)")


# The types the walk acts on: everything else leaves 0x40FB4 for the next record.
_TREASURE = int(MazeObjIds.TREASURE)
_SUPERSORC = int(MazeObjIds.MONST_SUPERSORC)
_WALKED_TYPES = frozenset({_TREASURE, *GENERATOR_TYPES, *MONSTER_TYPES})


# ROM: part game:0x40FAE | Extracts core type decode, culling and family routing at 0x40FB4-0x4105E.
def _dispatch_chain_entry(state: GameState, slot: int, frame_word: int) -> None:
    """0x40FB4-0x4105E -- type decode, culling, then the family dispatch."""
    obj_type = state.mobs.obj_type(slot)
    if obj_type == _TREASURE:
        # 0x40FBA-0x40FE2: treasure in the walked arc shimmers through its
        # three pictures every fourth frame, before the culling test.
        if frame_word & 6:
            return
        picture = (state.mobs.picture[slot] + _TREASURE_SHIMMER_STEP) & 0xFFFF
        if picture >= _TREASURE_SHIMMER_END:
            picture = _TREASURE_SHIMMER_FIRST
        state.mobs.picture[slot] = picture
        return
    if obj_type not in GENERATOR_TYPES and obj_type not in MONSTER_TYPES:
        return
    if not _in_cull_rect(state, slot):
        return
    if obj_type in GENERATOR_TYPES:
        _handle_generator(state, slot, obj_type, frame_word)
    elif obj_type == _SUPERSORC:
        _supersorc_dispatch(state, slot, frame_word)
    else:
        _dispatch_monster(state, slot, obj_type, frame_word)


# 0x490AC and 0x49076 -- the walk covers the arc of the chain between the band
# entries for the vertical scroll word less 8 and plus 0x118: 288 px, wider than
# the 263 px culling rectangle, so nothing on screen is skipped by the arc alone.
_WALK_START = -8
_WALK_STOP = 0x118


# ROM: part game:0x49034 | Extracts the band-entry reads at 0x49076-0x490C6.
def _walk_band_head(state: GameState, offset: int) -> int:
    """The chain entry for the band ``offset`` pixels from the vertical scroll word.

    0x49076 and 0x490AC mask ``scroll + offset`` with 0x1F0, which wraps the window
    at the maze's vertical seam, and read the word that many bytes, shifted right
    by two, past 0x905F82: entry ``k + 1``, with ``k`` the masked value shifted
    right by three. An empty entry means the chain's first record, entry 0.
    """
    entry = (((state.scroll_y + offset) & 0x1F0) >> 3) + 1
    return state.mobs.slip_heads[entry] or state.mobs.depth_list_head


# ROM: direct game:0x4119A | Represents monster_special_handler, the shared moving, attack and idle branch entry.
def _dispatch_monster(state: GameState, slot: int, obj_type: int,
                      frame_word: int) -> None:
    """One shared handler with per-state and per-family branches (§3.3)."""
    index = _monster_index(obj_type)
    hpos = state.mobs.hpos[slot]

    if hpos & _HPOS_FLAG_MOVING:
        # 0x4119A -- walking.  One animation step every fourth frame; the step
        # itself only happens on the frame the counter wraps.
        if frame_word & 6:
            return
        if not _anim_advance(state, slot):
            monster_show_moving(state, slot, obj_type)         # 0x411B6
            return
        _anim_add_high(state, slot, _MONSTER_ODDANGLE_TABLE[index][3])
        _monster_move_engine(state, slot, obj_type, index, frame_word)
        return

    if hpos & _HPOS_FLAG_ATTACK:
        # 0x411CC -- winding up.  IT and acid have their own gates, the
        # sorcerer skips straight to the mover, everyone else fires when the
        # wind-up animation completes.
        if obj_type == int(MazeObjIds.MONST_IT):                   # 0x413F0
            _anim_finish_attack(state, slot, obj_type, index,
                                _MONSTER_ODDANGLE_TABLE[index][1], frame_word)
            return
        if obj_type == int(MazeObjIds.MONST_ACID):                 # 0x413E6
            _anim_finish_attack(state, slot, obj_type, index,
                                _ACID_RATE_MASK, frame_word)
            return
        if obj_type == int(MazeObjIds.MONST_SORC):                 # 0x411E2
            _monster_move_engine(state, slot, obj_type, index, frame_word)
            return
        if frame_word & 6:
            return
        if not _anim_advance(state, slot):
            monster_show_attack(state, slot, obj_type)         # 0x41208
            return
        state.mobs.hpos[slot] &= ~_HPOS_FLAG_ATTACK                # 0x411FE
        shoot = True                       # then the shared call at 0x41252
    else:
        # 0x41222 -- idle: on its turn the creature re-aims (or, for acid, rolls a
        # new direction), otherwise it just keeps walking.
        if (((slot * 2) | 2) ^ frame_word) & 0x1E:
            _monster_move_engine(state, slot, obj_type, index, frame_word)
            return
        shoot = obj_type != int(MazeObjIds.MONST_ACID)             # 0x4123A
        if not shoot:
            # 0x41242-0x4124C store the roll as the direction, then skip to 0x41256.
            _set_direction(state, slot, state.getrandom(8))
    if shoot:
        monster_find_and_shoot(state, slot, obj_type)              # 0x41252
    _post_action(state, slot, obj_type, index, frame_word)         # 0x41256


# ROM: part game:0x4119A | Extracts gated acid/IT attack-completion tails at 0x413E6-0x4141C.
def _anim_finish_attack(state: GameState, slot: int, obj_type: int, index: int,
                        mask: int, frame_word: int) -> None:
    """0x413E6/0x413F0/0x4141C -- gated wind-up that ends by dropping the
    attack flag and nudging the animation counter by the family's byte 2.
    IT shows its special bank on the way (0x41412); acid holds its picture."""
    if mask & (frame_word & 0xFF):
        return
    if not _anim_advance(state, slot):
        if obj_type == int(MazeObjIds.MONST_IT):               # 0x4140A
            monster_set_anim_picture(state, slot, _ANIM_IT_SPECIAL)
        return
    state.mobs.hpos[slot] &= ~_HPOS_FLAG_ATTACK
    _anim_add_high(state, slot, _MONSTER_ODDANGLE_TABLE[index][2])
    monster_update_anim_tile(state, slot, obj_type)            # 0x4142C


# ROM: part game:0x4119A | Extracts the attack-versus-walk continuation at 0x41256.
def _post_action(state: GameState, slot: int, obj_type: int, index: int,
                 frame_word: int) -> None:
    """0x41256 -- a creature that just acted animates its attack or walks."""
    if state.mobs.hpos[slot] & _HPOS_FLAG_ATTACK:
        monster_show_attack(state, slot, obj_type)             # 0x41268 -> 0x41208
        return
    _monster_move_engine(state, slot, obj_type, index, frame_word, acted=True)
