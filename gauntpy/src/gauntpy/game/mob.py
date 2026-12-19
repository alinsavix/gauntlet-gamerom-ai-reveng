"""MOB slot table and the shared depth chain.

A "thing in the maze" is one index into five parallel arrays of 16-bit words.
Four of them are the VRAM tables the display hardware reads; the fifth lives in
working RAM and completes the record.

Reference: ``doc/04_game_subsystems.md`` §1.1, §2.1, §24;
``book/06_a_world_in_ten_bytes.md``.

    array           hw?  contents
    picture         yes  tile number (bits 14-0), software flag (bit 15)
    hpos            yes  X (15-7), flags (6-4), palette (3-0)
    vpos            yes  Y (15-7), spare (6), width-1 (5-3), height-1 (2-0)
    link            yes  object type (15-10), next slot (9-0)
    state_link      no   object state (15-10), previous slot (9-0)

The low ten bits of ``link``/``state_link`` make one doubly linked chain,
sorted by depth. The 64 band entries (``priority_bucket_heads``, 0x905F80) are
bookmarks *into that same chain* -- they are not 64 independent lists -- and
entry ``b`` names the first MOB of band ``b`` or a later one. A record's band
is ``2 * (row + 1)`` of its ordering key, entry 63 past row 30; entries 0 and 1
therefore name the chain's first record, and there is no other head.

Ordering (``moblist_insert`` 0x5DCBC, ``insert_mob_depth_sorted`` 0x5DFA6,
both read off ``row76.bin``) is by **packed slot number**, not by pixel Y: a
maze object's slot *is* its cell address, so ascending slot is exactly
row-major depth order, with the column as a free tie-breaker. The managed low
slots 0-0x1F have no cell of their own, so they sort by the explicit
``mob_depth_key`` word (0x904940) the placement wrappers hand them -- a shot's
key is the slot it was fired from, and that is how it lands at the right depth.
``MobTable.sort_key`` is that one rule.

Two ROM details that are easy to miss and that the tests pin down:

* ``mob_create`` links the slot *before* writing the new picture, and
  ``moblist_insert`` returns immediately unless the picture already there is 0
  or 0x8000 (0x5DCC0-0x5DCC6). Creating over a live object therefore rewrites
  its five words but does **not** link it a second time.
* ``mob_depth_list_head`` (0x9049DE), despite its name, is the chain's *tail*:
  an insert that runs off the end takes it as the new record's predecessor and
  becomes it, and removing the record it names hands it to that record's
  predecessor. Traversal enters through the band entries.
"""

from __future__ import annotations

from collections.abc import Iterator

from . import coords
from .constants import (
    NULL_SLOT,
    NUM_DEPTH_KEYS,
    NUM_MOB_SLOTS,
    NUM_SLIP_BANDS,
    SLIP_BAND_PIXELS,
    MazeObjIds,
)

LINK_MASK = 0x03FF   # bits 9-0: slot pointer
UPPER_SHIFT = 10     # bits 15-10: type (link) or state (state_link)
UPPER_MASK = 0x3F

#: A maze row is 16 px and a band 8 px, so each row spans two band entries
#: (``moblist_insert`` 0x5DCD8-0x5DCE6 derives the entry from the key's row).
BANDS_PER_ROW = coords.CELL_PIXELS // SLIP_BAND_PIXELS
#: The last entry, which every row from 31 on shares (0x5DCE0-0x5DCE6: ``cmpi #$80``).
LAST_BAND = NUM_SLIP_BANDS - 1


# ROM: part game:0x5DCBC,game:0x5DFA6,game:0x5DED4,game:0x5E064 | The band-entry index each chain routine takes from a key at 0x5DCD6, 0x5DFC2, 0x5DF20 and 0x5E0CA.
def band_entry(key: int) -> int:
    """``(row + 1) * 2`` of a 16-bit ordering key, capped at entry 63."""
    return min((((key & 0xFFFF) >> 5) + 1) * BANDS_PER_ROW, LAST_BAND)


# ROM: helper | Signed-word view for the managed-slot key comparison (ble at 0x5DD1E / 0x5E006).
def _s16(value: int) -> int:
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value

#: Pictures a slot may already hold and still be linkable: empty, or the solid
#: wall marker (``moblist_insert``'s guard at 0x5DCC0-0x5DCC6).
LINKABLE_PICTURES = (0, 0x8000)


class EndlessWalk(RuntimeError):
    """A walk of the depth chain that can never finish. The ROM has no such guard: it reads on
    until the VBLANKs it leaves unanswered reach 0x40 (0x401BE), and the board resets. Play can
    reach it: a monster stepping onto a linked record whose picture is 0 links it twice (S-300).
    The thief's transport can blank a record that way, and so can a hero's (S-302).
    gauntpy stops with this error, and a note, by the owner's decision (S-301)."""

    # ROM: infrastructure | Wording of the host's lock-up error; the ROM has no counterpart.
    def __init__(self, mobs: MobTable, slot: int, walk: str) -> None:
        """``walk`` names the search, and ``slot`` is the record it had reached."""
        seen: list[int] = []
        while slot != NULL_SLOT and slot not in seen:
            seen.append(slot)
            slot = mobs.next_slot(slot)
        if slot == NULL_SLOT:
            why = "the record it stops at is no longer in the list"
        else:
            loop = seen[seen.index(slot):]
            names = [_describe(mobs, record) for record in loop[:4]]
            if len(loop) > 4:
                names.append(f"{len(loop) - 4} more")
            why = f"the list leads back to {names[0]}"
            if len(loop) > 1:
                why += ", by way of " + ", then ".join(names[1:])
        super().__init__(f"the game has locked up: {walk} never ends, because {why}")
        self.add_note(
            "The arcade program has no way out of this search either. It freezes here, and about a second\n"
            "later its watchdog restarts the cabinet. gauntpy stops instead.\n"
            'The known causes are in book/appendix_bugs.md, "The blank Death that stops the game". If neither\n'
            "of those is what happened, it may be a fault in gauntpy."
        )


# ROM: infrastructure | Names a record for the lock-up error; the ROM has no counterpart.
def _describe(mobs: MobTable, slot: int) -> str:
    kind = MazeObjIds(mobs.obj_type(slot)).name
    place = f"row {slot >> 5}, column {slot & 0x1F}" if slot >= NUM_DEPTH_KEYS else "an effect"
    return f"slot {slot:#x} ({place}; {kind}, picture {mobs.picture[slot]:#x})"


class MobTable:
    """The 1024 MOB slots plus the depth chain that orders them."""

    __slots__ = (
        "picture", "hpos", "vpos", "link", "state_link",
        "depth_list_tail", "slip_heads", "depth_key",
    )

    # ROM: helper | Allocates the five record tables, the band entries, the depth keys and the tail word.
    def __init__(self) -> None:
        n = NUM_MOB_SLOTS
        self.picture = [0] * n
        self.hpos = [0] * n
        self.vpos = [0] * n
        self.link = [0] * n
        self.state_link = [0] * n

        # 0x9049DE ``mob_depth_list_head``: the chain's last record.
        self.depth_list_tail = NULL_SLOT
        # 0x905F80 ``priority_bucket_heads``: the band entries into the one chain.
        self.slip_heads = [NULL_SLOT] * NUM_SLIP_BANDS
        # Ordering keys for the managed low slots (0x904940). These are *not*
        # a second backward-link table: they stand in for the slot number when
        # a fixed slot has to sort as if it lived at some maze cell.
        self.depth_key = [0] * NUM_DEPTH_KEYS

    # --- packed field accessors -------------------------------------------------

    # ROM: helper | Packed upper-link object-type accessor; no separately identified ROM callable.
    def obj_type(self, slot: int) -> int:
        return (self.link[slot] >> UPPER_SHIFT) & UPPER_MASK

    # ROM: helper | Packed object-type setter preserving the next-slot bits.
    def set_obj_type(self, slot: int, obj_type: int) -> None:
        self.link[slot] = (self.link[slot] & LINK_MASK) | ((obj_type & UPPER_MASK) << UPPER_SHIFT)

    # ROM: helper | Python accessor for the packed next-slot field.
    def next_slot(self, slot: int) -> int:
        return self.link[slot] & LINK_MASK

    # ROM: helper | Python next-slot setter preserving upper type bits.
    def set_next(self, slot: int, nxt: int) -> None:
        self.link[slot] = (self.link[slot] & ~LINK_MASK) | (nxt & LINK_MASK)

    # ROM: helper | Python accessor for the packed object-state field.
    def state(self, slot: int) -> int:
        return (self.state_link[slot] >> UPPER_SHIFT) & UPPER_MASK

    # ROM: helper | Python object-state setter preserving previous-slot bits.
    def set_state(self, slot: int, value: int) -> None:
        self.state_link[slot] = (
            (self.state_link[slot] & LINK_MASK) | ((value & UPPER_MASK) << UPPER_SHIFT)
        )

    # ROM: helper | Python accessor for the packed previous-slot field.
    def prev_slot(self, slot: int) -> int:
        return self.state_link[slot] & LINK_MASK

    # ROM: helper | Python previous-slot setter preserving upper state bits.
    def set_prev(self, slot: int, prev: int) -> None:
        self.state_link[slot] = (self.state_link[slot] & ~LINK_MASK) | (prev & LINK_MASK)

    # --- geometry ----------------------------------------------------------------

    # ROM: helper | Convenience conversion of native MOB words to downward-screen pixel coordinates.
    def position(self, slot: int) -> tuple[int, int]:
        """World pixel (x, y) of a slot, converted to downward screen Y."""
        return coords.hpos_x(self.hpos[slot]), coords.vpos_y(self.vpos[slot])

    # ROM: part game:0x5DCBC,game:0x5DFA6 | Extracted dynamic-slot versus managed-depth-key rule; 0x5DCFE and 0x5DFE6 in the docstring are interior sites, not entries.
    def sort_key(self, slot: int) -> int:
        """The chain's ordering key for ``slot`` (0x5DCFE / 0x5DFE6).

        A dynamic slot *is* a packed cell address, so it orders itself. The
        managed low slots (0-0x1F: shots, explosions, popups, exit and
        transporter animations) have no cell, so they order by the explicit
        ``mob_depth_key`` word the placement wrappers stored for them --
        typically the packed slot of whatever spawned the effect.
        """
        if slot < NUM_DEPTH_KEYS:
            return self.depth_key[slot]
        return slot

    # ROM: part game:0x5DCBC,game:0x5DFA6 | The band entry a record is filed under, from its ordering key's row.
    def band_of(self, slot: int) -> int:
        """The band entry for a slot: its ordering key's row, as the chain routines take it.

        Derived from the key's *row*, not from the live pixel Y (0x5DCD6-0x5DCE6):
        bands measure the playfield, so a sprite's band neither changes when the
        camera scrolls nor drifts as it walks between cells.
        """
        return band_entry(self.sort_key(slot))

    # ROM: helper | The chain's first record: band entry 0 (0x905F80), where the ROM keeps it.
    @property
    def depth_list_head(self) -> int:
        return self.slip_heads[0]

    # ROM: helper | Python slot-occupancy predicate over the parallel arrays.
    def is_occupied(self, slot: int) -> bool:
        """Whether a slot currently holds an object: its picture is not 0.

        Because slot number equals cell address, this is the whole of
        "what is in that cell?" -- arithmetic, not a search.  The ROM asks the
        picture alone (``tst.w`` at 0x4FC40, 0x52918, 0x5FE80), so a random or
        cyclic wall that is out leaves its cell free though its type word stays.
        """
        return self.picture[slot] != 0

    # ROM: helper | Python head/next/previous membership test used for synthetic-marker safety; not a ROM entry.
    def is_linked(self, slot: int) -> bool:
        """Whether ``slot`` is currently a member of the depth chain.

        Marker objects (walls, floor tiles) live in the five arrays without
        ever joining the chain, so "occupied" and "linked" are different
        questions and both get asked.
        """
        return (
            self.depth_list_head == slot
            or self.next_slot(slot) != NULL_SLOT
            or self.prev_slot(slot) != NULL_SLOT
        )

    # --- chain traversal ----------------------------------------------------------

    # ROM: helper | Python forward iterator with cycle detection, entering at band entry 0 by default.
    def iter_chain(self, start: int | None = None) -> Iterator[int]:
        """Walk the depth chain from ``start`` (default: the global head).

        Slot 0 terminates. Guarded against cycles so a corrupt chain fails
        loudly in tests instead of hanging the frame.
        """
        slot = self.depth_list_head if start is None else start
        seen = 0
        while slot != NULL_SLOT:
            yield slot
            slot = self.next_slot(slot)
            seen += 1
            if seen > NUM_MOB_SLOTS:
                raise EndlessWalk(self, slot, "reading through the list of objects")

    # ROM: helper | Python iterator convenience entering through a cumulative SLIP bookmark.
    def iter_from_band(self, band: int) -> Iterator[int]:
        """Enter the chain at a SLIP band -- the hardware's traversal."""
        return self.iter_chain(self.slip_heads[band])

    # --- chain mutation -----------------------------------------------------------

    # ROM: merged game:0x5DCBC,game:0x5DFA6 | The shared body of moblist_insert (from 0x5DCCA) and insert_mob_depth_sorted, the two routines' differences kept: the managed-slot bound, the depth key store, whole-word links.
    def insert(self, slot: int, depth_key: int | None = None) -> None:
        """Link ``slot`` into the chain: ``moblist_insert`` (0x5DCBC) past its guard, or,
        with ``depth_key``, ``insert_mob_depth_sorted`` (0x5DFA6).

        The walk starts at the band entry of the key's row (0x5DCEA / 0x5DFD6) and goes
        on while each record's raw slot is not above the key, stopping at a managed
        slot whose own depth key is at or above it (0x5DD1A / 0x5E002). Equal keys go
        before a managed slot and after a dynamic one. ``moblist_insert`` takes slot
        0x20 as managed too (``bhi``), where 0x5DFFC does not (``bcc``): its depth key
        is past the table, the high word of the first hero's health, which is 0.

        Running off the end appends after the tail word and makes the new record the
        tail (0x5DD06 / 0x5DFEE). The new record's neighbours take it in their low ten
        bits; every band entry from the key's down that was empty or named the record
        it now precedes names it instead (0x5DD5E-0x5DD6E / 0x5E03E-0x5E04E); and its
        own link and state words are written whole, which ``insert_mob_depth_sorted``
        writes last, with the depth key (0x5E050-0x5E05A).
        """
        sorted_by_key = depth_key is not None
        key = depth_key & 0xFFFF if sorted_by_key else slot
        link, state_link, depth_keys, heads = self.link, self.state_link, self.depth_key, self.slip_heads
        entry = band_entry(key)
        nxt = heads[entry]
        prev = state_link[nxt] & LINK_MASK
        for _ in range(NUM_MOB_SLOTS + 1):
            if nxt > key:
                break
            if nxt == NULL_SLOT:
                prev, self.depth_list_tail = self.depth_list_tail, slot
                break
            managed = nxt < NUM_DEPTH_KEYS if sorted_by_key else nxt <= NUM_DEPTH_KEYS
            if managed and key <= _s16(depth_keys[nxt] if nxt < NUM_DEPTH_KEYS else 0):
                break
            prev, nxt = nxt, link[nxt] & LINK_MASK
        else:
            walk = "insert_mob_depth_sorted, 0x5DFA6" if sorted_by_key else "moblist_insert, 0x5DCBC"
            raise EndlessWalk(self, nxt, f"adding slot {slot:#x} to the list of objects ({walk})")
        if not sorted_by_key:
            link[slot], state_link[slot] = nxt, prev                  # 0x5DD30-0x5DD34
        if nxt:
            state_link[nxt] = (state_link[nxt] & ~LINK_MASK) | slot
        if prev:
            link[prev] = (link[prev] & ~LINK_MASK) | slot
        while entry >= 0 and heads[entry] in (NULL_SLOT, nxt):
            heads[entry] = slot
            entry -= 1
        if sorted_by_key:
            link[slot], state_link[slot] = nxt, prev                  # 0x5E050-0x5E056
            depth_keys[slot] = key                                    # 0x5E05A

    # ROM: adapter game:0x5DCBC | The existing-picture guard (0x5DCC0-0x5DCC6) before the shared insert body; adds a boolean result.
    def moblist_insert(self, slot: int) -> bool:
        """``moblist_insert`` (0x5DCBC) proper: insert unless the slot is live.

        The guard reads the picture that is *already* in the slot: anything other than
        empty or the 0x8000 wall marker means a real object is there and already in the
        chain, so it returns without touching the links. Both callers -- ``mob_create``
        and ``move_mob_slot`` -- run it before the new record is written.

        Returns whether the slot was linked. The depth-placed wrappers use ``insert``
        with a key instead; ``insert_mob_depth_sorted`` (0x5DFA6) has no such guard.
        """
        if self.picture[slot] not in LINKABLE_PICTURES:
            return False
        self.insert(slot)
        return True

    # ROM: part game:0x5DED4,game:0x5DE44,game:0x5E064 | The shared removal body of moblist_remove, moblist_remove_and_clear and mob_depth_remove: neighbours, tail word and band entries.
    def _remove(self, slot: int, key: int) -> None:
        """Take ``slot`` out of the chain; the band entries are walked from ``key``'s row.

        Its neighbours take each other in their low ten bits; if it was the tail its
        predecessor becomes the tail; and every band entry from the key's down that was
        empty or named it names its successor instead.
        """
        link, state_link, heads = self.link, self.state_link, self.slip_heads
        nxt = link[slot] & LINK_MASK
        prev = state_link[slot] & LINK_MASK
        if prev:
            link[prev] = (link[prev] & ~LINK_MASK) | nxt
        if nxt:
            state_link[nxt] = (state_link[nxt] & ~LINK_MASK) | prev
        if slot == self.depth_list_tail:
            self.depth_list_tail = prev
        entry = band_entry(key)
        while entry >= 0 and heads[entry] in (NULL_SLOT, slot):
            heads[entry] = nxt
            entry -= 1

    # ROM: adapter game:0x5DDA8,game:0x5DED4 | The stack wrapper and its register body: removal keyed by the raw slot, the low ten bits of both words then cleared.
    def unlink(self, slot: int) -> None:
        """``moblist_remove`` (0x5DDA8 -> 0x5DED4): out of the chain, the record kept.

        Picture/H/V and the upper type/state bits survive -- callers rely on this when
        lifting an object out of the chain for a while. The band entries are walked from
        the *raw slot's* row (0x5DF0E-0x5DF22), not its depth key: for a managed slot that
        is row 0, so an entry further down that named it keeps naming it. A slot that is
        not in the chain has no neighbours and no entry names it, so nothing changes.
        """
        self._remove(slot, slot)
        self.link[slot] &= ~LINK_MASK                                 # 0x5DF4C-0x5DF54
        self.state_link[slot] &= ~LINK_MASK

    # ROM: part game:0x5F31E | pf_replace's marker branch at 0x5F37E-0x5F384, shared by the level setup's own removals.
    def clear_marker(self, slot: int) -> None:
        """Floor over a tile marker (picture 0x8000/0x8001): only its picture and link words go.

        Its H, V and state words stay, for whatever reads the cell next: ``shot_impact_spawn``, or
        the thief from past row 31. A level's markers are never in the chain; ``unlink`` leaves
        such a record alone, and takes one a caller linked by hand back out first.
        """
        self.unlink(slot)
        self.picture[slot] = 0
        self.link[slot] = 0

    # ROM: adapter game:0x5DDDA,game:0x5DE44 | The stack wrapper and its register body: removal keyed by the raw slot, then all five words zeroed.
    def unlink_and_clear(self, slot: int) -> None:
        """``moblist_remove_and_clear`` (0x5DDDA -> 0x5DE44): remove, then zero all five words."""
        self._remove(slot, slot)
        self.picture[slot] = 0                                        # 0x5DEBC-0x5DECE
        self.hpos[slot] = 0
        self.vpos[slot] = 0
        self.link[slot] = 0
        self.state_link[slot] = 0

    # ROM: direct game:0x5E064 | Managed-slot removal keyed by the slot's depth key; its depth key, link and state words cleared, picture/H/V kept.
    def depth_remove(self, physical_slot_minus_one: int) -> None:
        """``mob_depth_remove`` (0x5E064) for temporary depth-placed MOBs.

        The argument names ``physical slot - 1``. Unlike ``moblist_remove`` the band
        entries are walked from the slot's *depth key* (0x5E0CA). It clears the depth
        key and the whole link and state words, and leaves picture/H/V to the caller.
        """
        slot = (physical_slot_minus_one + 1) & LINK_MASK
        self._remove(slot, self.depth_key[slot] if slot < len(self.depth_key) else 0)
        if slot < len(self.depth_key):
            self.depth_key[slot] = 0                                  # 0x5E0F8-0x5E102
        self.link[slot] = 0
        self.state_link[slot] = 0

    # ROM: adapter game:0x5DE0A,game:0x5DD72 | Relocation body and its normal-stack wrapper, falling into moblist_remove_and_clear (0x5DE44) for the source.
    def move_slot(self, src: int, dst: int) -> None:
        """``move_mob_slot`` (0x5DE0A): relocate a record to a new cell.

        Order matters and is the ROM's: link the destination **first**, while its
        picture still says whether anything already lives there (the ``moblist_insert``
        guard), then copy the five words, the destination keeping its own low ten bits,
        then remove and clear the source. This is how anything in the maze "moves" -- a
        monster (``monster_loop_core`` 0x410B0), a pushed movable wall (``failed_door_post``
        0x42802) and a live hero (``player_try_move_core`` 0x42520) all end here:
        identity is location, so moving means changing which slot holds the record.
        """
        self.moblist_insert(dst)
        self.picture[dst] = self.picture[src]                         # 0x5DE0E-0x5DE1A
        self.hpos[dst] = self.hpos[src]
        self.vpos[dst] = self.vpos[src]
        self.set_obj_type(dst, self.obj_type(src))                     # 0x5DE20-0x5DE40
        self.set_state(dst, self.state(src))
        self.unlink_and_clear(src)

    # --- construction ---------------------------------------------------------------

    # ROM: adapter game:0x5DC58 | Record construction: moblist_insert, then the five words, the link and state words keeping their low ten bits; an optional unlinked marker path and a Python slot return.
    def create(
        self,
        slot: int,
        tile: int,
        hpos: int,
        vpos: int,
        obj_type: int | MazeObjIds,
        state: int = 0,
        link_into_chain: bool = True,
    ) -> int:
        """``mob_create`` (0x5DC58), argument order per §23.5.

        The chain link happens *before* the picture is written, and
        ``moblist_insert`` bails out unless what is already there is empty or
        the solid-wall marker (0x5DCC0-0x5DCC6). So creating over a live object
        overwrites its record but leaves the chain alone -- the ROM's guard
        against linking one slot twice, and the reason a re-created cell never
        corrupts the list.

        ``link_into_chain=False`` is the marker path: walls, traps and
        forcefield hubs are stamped straight into the five arrays by
        ``maze_place_object`` without ever going through ``mob_create``
        (doc/04 §5.4), so they are never chain members at all.
        """
        if link_into_chain:
            self.moblist_insert(slot)                                 # 0x5DC80
        self.picture[slot] = tile                                     # 0x5DC82-0x5DC8E
        self.hpos[slot] = hpos
        self.vpos[slot] = vpos
        # 0x5DC94/0x5DCA6 keep the low ten-bit next/previous links, the chain's.
        self.set_obj_type(slot, int(obj_type))
        self.set_state(slot, state)
        return slot

    # --- internals -------------------------------------------------------------------

    # ROM: helper | Python collection length computed through the guarded iterator.
    def __len__(self) -> int:
        return sum(1 for _ in self.iter_chain())
