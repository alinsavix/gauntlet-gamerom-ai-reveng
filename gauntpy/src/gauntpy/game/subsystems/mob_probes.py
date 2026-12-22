"""Public MOB probe family (0x406B6-0x408A0); the hero's own probes are in player_movement."""

from __future__ import annotations

from ..coords import POS_SHIFT, native_v
from ..state import GameState
from .player_data import (
    _PROBE_OVERLAP as _PROBE_OVERLAP,
    _TOP_PLAYER_BOUNDARY_V as _TOP_PLAYER_BOUNDARY_V,
    _VERTICAL_BOUNDARY as _VERTICAL_BOUNDARY,
)

#: What a probe returns when no record overlaps the mover. Cell 0 is a real answer (the edges).
NO_OVERLAP = -1


# ROM: helper | Python signed-16-bit distance utility shared by collision readers; no independent ROM callable.
def _wrapped_position_delta(a: int, b: int) -> int:
    """Absolute signed distance in the one-maze 16-bit position word space."""
    value = (a - b) & 0xFFFF
    if value & 0x8000:
        value -= 0x10000
    return abs(value)


# ROM: part game:0x407A6,game:0x42648 | Extracts both candidate routines' high-picture-bit H/V rounding arms.
def _probe_candidate_anchor(state: GameState, candidate: int) -> tuple[int, int]:
    """Return tile_lookup_core's live/rounded collision anchor.

    The words are taken as they are, even both zero: a hero whose record the thief has moved
    off keeps a picture with no position, which no probe overlaps.
    """
    candidate_h = state.mobs.hpos[candidate]
    candidate_v = state.mobs.vpos[candidate]

    if state.mobs.picture[candidate] & 0x8000:
        candidate_h = (((candidate_h + 0x280) & 0xF800) - 0x200) & 0xFFFF
        candidate_v = (candidate_v + 0x100) & 0xF800
    return candidate_h, candidate_v


# ROM: merged game:0x407A6,game:0x42648 | mob_probe_candidate and tile_lookup_core, the same instructions but for where the mover's position is kept.
def mob_probe_candidate(state: GameState, candidate: int, hpos: int, vpos: int) -> bool:
    """0x407A6/0x42648 -- whether ``candidate`` holds a record overlapping a mover at these words.

    Any record counts, whatever its type; the caller decides what it means. Each one examined
    leaves its signed separations in 0x904028/0x90402A and their sizes in 0x904024/0x904026,
    the vertical pair only once the horizontal size is under 0x7C0. ``shot_onscreen_check``
    reads them back for a door, and the hero's wall and shove arms for how far across it is.
    """
    if state.mobs.picture[candidate] == 0:
        return False
    candidate_h, candidate_v = _probe_candidate_anchor(state, candidate)

    state.shothit_dist_H = (candidate_h - hpos) & 0xFFFF
    distance = _wrapped_position_delta(candidate_h, hpos)
    if distance >= _PROBE_OVERLAP:
        return False
    state.collision_dist_H = distance
    state.shothit_dist_V = (candidate_v - vpos) & 0xFFFF
    distance = _wrapped_position_delta(candidate_v, vpos)
    state.collision_dist_V = distance
    return distance < _PROBE_OVERLAP


# ---------------------------------------------------------------------------
# The four directional probes (§4.2, contracts CSV)
# ---------------------------------------------------------------------------
# Each probe checks three candidates: the cell in the target direction plus
# its two flanking neighbours (§4.2), and returns the first one whose record
# overlaps the mover, whatever it is. Callers decide what that record means.
# Flank columns always wrap within their row (``andi.w #$3E``); flank rows are
# skipped at the top (slot < 0x40) and bottom (slot >= 0x3E0) instead.

# ROM: helper | Ordered first-overlap walk shared by the four public probes (the bcs exits after each bsr 0x407A6).
def _first_public_overlap(
    state: GameState, mob_slot: int, candidates: list[int], *,
    hpos: int | None, vpos: int | None,
) -> int:
    mover_h = state.mobs.hpos[mob_slot] if hpos is None else hpos
    mover_v = state.mobs.vpos[mob_slot] if vpos is None else vpos
    for candidate in candidates:
        if mob_probe_candidate(state, candidate, mover_h, mover_v):
            return candidate
    return NO_OVERLAP


# ROM: helper | Candidate order of the column-major probes 0x406B6/0x40732: target, column-1, column+1, each wrapped in the row.
def _row_triplet(row: int, col: int) -> list[int]:
    return [(row << 5) | ((col + dc) & 0x1F) for dc in (0, -1, 1)]


# ROM: helper | Candidate order of the row-major probes 0x4083A/0x408A0: target row, row above when slot >= 0x40, row below when slot < 0x3E0.
def _column_triplet(mob_slot: int, col: int) -> list[int]:
    row = mob_slot >> 5
    rows = [row]
    if mob_slot >= 0x40:                       # 0x4086E / 0x408D4
        rows.append(row - 1)
    if mob_slot < 0x3E0:                       # 0x40880 / 0x408E6
        rows.append(row + 1)
    return [(r << 5) | (col & 0x1F) for r in rows]


# ROM: direct game:0x406B6 | Public three-candidate upward probe boundary, including its vertical sentinel; distinct from private probe_up.
def mob_probe_up(
    state: GameState, mob_slot: int, *, hpos: int | None = None,
    vpos: int | None = None,
) -> int:
    """0x406B6 -- the first record overlapping the mover from the row above.

    Returns that slot, -1 when nothing overlaps, or 0x0400 when the live V
    word of a mover in the top two slot rows is above the top boundary.
    Callers must not treat every non-negative return as a valid slot.
    """
    if mob_slot < 0x40:                                    # 0x406C2
        live_vpos = state.mobs.vpos[mob_slot] if vpos is None else vpos
        if (live_vpos & 0xFFFF) > _TOP_PLAYER_BOUNDARY_V:  # 0x406C8
            return _VERTICAL_BOUNDARY
        return NO_OVERLAP
    return _first_public_overlap(
        state, mob_slot, _row_triplet((mob_slot >> 5) - 1, mob_slot & 0x1F),
        hpos=hpos, vpos=vpos,
    )


# ROM: direct game:0x40732 | Public three-candidate downward probe boundary, including its vertical sentinel; distinct from private probe_down.
def mob_probe_down(
    state: GameState, mob_slot: int, *, hpos: int | None = None,
    vpos: int | None = None,
) -> int:
    """0x40732 -- the first record overlapping the mover from the row below.

    Returns that slot, -1, or 0x0400 when a row-31 mover's live V word is
    negative.
    """
    if mob_slot >= 0x3E0:                                  # 0x4073E
        live_vpos = state.mobs.vpos[mob_slot] if vpos is None else vpos
        return _VERTICAL_BOUNDARY if live_vpos & 0x8000 else NO_OVERLAP
    return _first_public_overlap(
        state, mob_slot, _row_triplet((mob_slot >> 5) + 1, mob_slot & 0x1F),
        hpos=hpos, vpos=vpos,
    )


# ROM: direct game:0x4083A | Public left-and-flanks probe boundary.
def mob_probe_left(
    state: GameState, mob_slot: int, *, hpos: int | None = None,
    vpos: int | None = None,
) -> int:
    """0x4083A -- the first record overlapping the mover from the column to
    the left (wrapped within the row), then its upper and lower flanks.

    Left/right probes have no boundary sentinel.
    """
    return _first_public_overlap(
        state, mob_slot, _column_triplet(mob_slot, (mob_slot & 0x1F) - 1),
        hpos=hpos, vpos=vpos,
    )


# ROM: direct game:0x408A0 | Public right-and-flanks probe boundary.
def mob_probe_right(
    state: GameState, mob_slot: int, *, hpos: int | None = None,
    vpos: int | None = None,
) -> int:
    """0x408A0 -- the first record overlapping the mover from the column to
    the right (wrapped within the row), then its upper and lower flanks."""
    return _first_public_overlap(
        state, mob_slot, _column_triplet(mob_slot, (mob_slot & 0x1F) + 1),
        hpos=hpos, vpos=vpos,
    )
