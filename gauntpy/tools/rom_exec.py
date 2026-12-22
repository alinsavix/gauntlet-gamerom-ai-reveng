"""Run original game-ROM routines under Unicorn on a gauntpy GameState.

This executes the routine itself, so it answers "what does the ROM do in exactly
this situation?" without MAME. It needs the ``unicorn`` dev dependency and the
owner's local ``row9.bin``, ``row10.bin`` and ``row76.bin`` at the repository
root. The test suite stops at once when an image is missing (tests/conftest.py).

    machine = RomMachine.from_state(state)
    result = machine.call(0x511AC, slot, player_index)
    machine.record(slot)              # picture, H, V, type, state

Limits. It runs one routine against a reconstructed snapshot of RAM, not the
whole machine: there are no interrupts, and only the fields ``load_state``
copies are present. Fixtures can therefore produce false mismatches, usually
through zero positions, a hero without its palette nibble, or a slot/position
disagreement, so check any difference before believing it. It measures no
timing; use MAME for that.

Also usable as a pytest plugin that compares every ``player_try_move`` call in
the suite with the ROM (see ``rom_xcheck_plugin.py``).
"""

from __future__ import annotations

import atexit
import json
import multiprocessing.util
import os
from pathlib import Path
import struct

import unicorn
from unicorn import m68k_const as registers

from gauntpy.game import low_ram
from gauntpy.game.coords import native_v
from gauntpy.game.subsystems.player_transport import _tport_pos_table

REPO_ROOT = Path(__file__).resolve().parents[2]
ROM_FILES = {"row9.bin": 0x00000, "row10.bin": 0x38000, "row76.bin": 0x40000}

HALT = 0x5FFF0
STACK_TOP = 0x10F000
_PICTURE, _HPOS, _VPOS, _LINK, _STATE = (
    0x902000, 0x902800, 0x903000, 0x903800, 0x904066,
)


# Direct bank selects, by word offset from 0x38000.
_SLAPSTIC_BANKS = {0x0008: 0, 0x000A: 1, 0x000C: 2, 0x000E: 3}


class Slapstic:
    """Slapstic 137412-106, Gauntlet II's: MAME's state machine over word offsets from 0x38000.

    Every access to 0x38000-0x3FFFF drives it, reads included, and those addresses all
    show the current 8 KB bank of ``row10.bin``.
    """

    def __init__(self, image: bytes) -> None:
        self.image = image
        self.bank = 3
        self.loaded = 0
        self.state = "idle"

    def access(self, word: int) -> None:
        state = self.state
        if word == 0:
            self.state = "active"
        elif state == "active":
            if word in _SLAPSTIC_BANKS:
                self.bank = _SLAPSTIC_BANKS[word]
                self.state = "idle"
            elif word & 0x7F == 0x2B:
                self.state = "alt_valid"
            elif word & 0x3FF0 == 0x3DA0:
                self.state = "bit_load"
        elif state == "alt_valid":
            self.state = "alt_select" if word & 0x3FFF == 0x0052 else "active"
        elif state == "alt_select":
            if word & 0x3FFC == 0x0064:
                self.loaded = word & 3
                self.state = "alt_commit"
            else:
                self.state = "active"
        elif state == "alt_commit":
            if word & 0x3FF9 == 0x0008:
                self.bank = self.loaded
                self.state = "idle"
        elif state == "bit_load":
            if word & 0x3FF9 == 0x0008:
                self.loaded = self.bank
                self.state = "bit_odd"
        elif state in ("bit_odd", "bit_even"):
            if word & 0x3FF8 == 0x3DB0:
                self.bank = self.loaded
                self.state = "idle"
            elif word & 0x3FF3 in (0x3DA0, 0x3DA1, 0x3DA2, 0x3DA3):
                code = word & 3
                if state == "bit_even":
                    code = 3 - code
                self.loaded = (self.loaded & ~(1 << (code >> 1))) | ((code & 1) << (code >> 1))
                self.state = "bit_even" if state == "bit_odd" else "bit_odd"

    def read(self, _cpu, offset: int, size: int, _data) -> int:
        self.access((offset >> 1) & 0x3FFF)
        if size == 4:
            self.access(((offset + 2) >> 1) & 0x3FFF)
        window = self.bank * 0x2000 + (offset & 0x1FFF)
        return int.from_bytes(self.image[window:window + size], "big")

    def write(self, _cpu, offset: int, size: int, _value: int, _data) -> None:
        self.access((offset >> 1) & 0x3FFF)
        if size == 4:
            self.access(((offset + 2) >> 1) & 0x3FFF)


# With GAUNTPY_ROM_COVERAGE set to a directory, every machine records the game-ROM blocks it
# runs, and each process writes them there as it ends (tools/rom_coverage.py merges them).
_COVERAGE_DIR = os.environ.get("GAUNTPY_ROM_COVERAGE")
_covered: set[tuple[int, int]] = set()


def _record_block(_cpu, address: int, size: int, _data) -> None:
    _covered.add((address, size))


def _write_coverage() -> None:
    if _covered and _COVERAGE_DIR:
        path = Path(_COVERAGE_DIR) / f"run_proc_{os.getpid()}.json"
        # check_all.py names the check a process belongs to; pool workers inherit it.
        name = os.environ.get("GAUNTPY_CHECK", f"proc {os.getpid()}")
        # A process can hold more than one copy of this module (test files and tools each load
        # their own), and every copy writes this file as it exits: keep what the others wrote.
        ran = set(_covered)
        if path.exists():
            ran.update(tuple(block) for block in json.loads(path.read_text())["ran"])
        path.write_text(json.dumps({"name": name, "ran": sorted(ran)}))


if _COVERAGE_DIR:
    atexit.register(_write_coverage)
    # A process-pool worker ends without atexit; multiprocessing runs these finalizers instead.
    multiprocessing.util.Finalize(None, _write_coverage, exitpriority=100)


# One CPU a process hands out again and again (RomMachine(reuse=True)), reset each time to how a
# new one starts. Making a machine, and translating the ROM's code afresh in it, cost more than
# most cases do; a reused CPU keeps its translations.
_REUSED: dict = {}
# GAUNTPY_ROM_REUSE=0 gives every machine its own CPU, to compare.
_REUSE = os.environ.get("GAUNTPY_ROM_REUSE") != "0"
_REGISTERS = [getattr(registers, f"UC_M68K_REG_{name}{i}") for name in ("D", "A") for i in range(8)]
_REGISTERS += [registers.UC_M68K_REG_SR, registers.UC_M68K_REG_PC]
# Under coverage a reused CPU narrows its hook to the gaps between the block starts seen so far,
# as rom_coverage.py's flights do, after this many cases and then every _REHOOK_CASES.
_REHOOK_CASES = 200


class RomMachine:
    """A 68000 with the ROMs and RAM mapped, ready to call game routines.

    ``reuse=True`` takes the process's shared CPU instead of a new one, reset to the same state:
    RAM zeroed, the ROM area as loaded, no Slapstic, no hooks, registers as a new CPU's. The
    machine it last went to loses it, so only one such machine is live at a time.
    """

    def __init__(self, reuse: bool = False) -> None:
        self.halted = False
        self.fault_pc: int | None = None
        reuse = reuse and _REUSE
        if reuse and _REUSED:
            self._take_reused()
            return
        cpu = unicorn.Uc(unicorn.UC_ARCH_M68K, unicorn.UC_MODE_BIG_ENDIAN)
        cpu.ctl_set_cpu_model(registers.UC_CPU_M68K_M68000)
        coverage_hooks = []
        if _COVERAGE_DIR:
            coverage_hooks.append(cpu.hook_add(unicorn.UC_HOOK_BLOCK, _record_block, begin=0x40000, end=0x5FFFF))
        cpu.mem_map(0x0, 0x60000)
        for name, base in ROM_FILES.items():
            cpu.mem_write(base, (REPO_ROOT / name).read_bytes())
        cpu.mem_write(HALT, b"\x60\xfe")          # bra.s self
        cpu.mem_map(0x800000, 0x200000)
        cpu.mem_map(0x100000, 0x10000)
        self.cpu = cpu
        self._hooks: list = []
        self._slapstic_mapped = False
        if reuse:
            _REUSED.update(cpu=cpu, low=bytes(cpu.mem_read(0, 0x60000)), owner=self, cases=0,
                           registers=[cpu.reg_read(r) for r in _REGISTERS], coverage_hooks=coverage_hooks)

    def _take_reused(self) -> None:
        """Reset the shared CPU to a new one's state and take it from the machine that had it."""
        cpu = _REUSED["cpu"]
        previous = _REUSED["owner"]
        for handle in previous._hooks:
            cpu.hook_del(handle)
        if previous._slapstic_mapped:
            cpu.mem_unmap(0x38000, 0x8000)
            cpu.mem_map(0x38000, 0x8000)
            cpu.mem_write(0x38000, _REUSED["low"][0x38000:0x40000])
        previous.cpu = None                       # a stale machine fails at once rather than share
        if bytes(cpu.mem_read(0, 0x60000)) != _REUSED["low"]:
            cpu.mem_write(0, _REUSED["low"])      # (only now: a write there flushes the translations)
        cpu.mem_write(0x800000, bytes(0x200000))
        cpu.mem_write(0x100000, bytes(0x10000))
        for register, value in zip(_REGISTERS, _REUSED["registers"]):
            cpu.reg_write(register, value)
        self.cpu = cpu
        self._hooks = []
        self._slapstic_mapped = False
        _REUSED["owner"] = self
        _REUSED["cases"] += 1
        if _COVERAGE_DIR and _REUSED["cases"] % _REHOOK_CASES == 0:
            self._narrow_coverage_hook()

    def _narrow_coverage_hook(self) -> None:
        """Hook only the gaps between the block starts recorded so far (see rom_coverage.py)."""
        cpu = self.cpu
        for handle in _REUSED["coverage_hooks"]:
            cpu.hook_del(handle)
        hooks, low = [], 0x40000
        for start in [*sorted({address for address, _ in _covered}), 0x60000]:
            if start > low:
                hooks.append(cpu.hook_add(unicorn.UC_HOOK_BLOCK, _record_block, begin=low, end=start - 1))
            low = start + 1
        _REUSED["coverage_hooks"] = hooks
        cpu.ctl_flush_tb()

    def hook_add(self, kind, callback, begin: int = 1, end: int = 0):
        """A hook on this machine's CPU, removed when a reused CPU goes to the next machine."""
        handle = self.cpu.hook_add(kind, callback, begin=begin, end=end)
        self._hooks.append(handle)
        return handle

    @classmethod
    def from_state(cls, state, reuse: bool = False, as_is: bool = False) -> "RomMachine":
        machine = cls(reuse=reuse)
        machine.load_state(state, as_is)
        return machine

    def install_slapstic(self) -> Slapstic:
        """Put the banked maze ROM behind a Slapstic, for routines that decode mazes."""
        slapstic = Slapstic((REPO_ROOT / "row10.bin").read_bytes())
        self.cpu.mem_unmap(0x38000, 0x8000)
        self.cpu.mmio_map(0x38000, 0x8000, slapstic.read, None, slapstic.write, None)
        self._slapstic_mapped = True
        # The alternate select's first step is no data access: the chip sees the 68000 prefetch
        # the word after 0x56E54 (``move.w (a0),(a1)``), whose address has the low bits it wants.
        self.hook_add(
            unicorn.UC_HOOK_CODE, lambda *_: slapstic.access(0x2B), begin=0x56E54, end=0x56E54,
        )
        return slapstic

    # --- RAM access ----------------------------------------------------------

    def write_words(self, address: int, words) -> None:
        """A run of words in one write, as a table copy needs."""
        words = [word & 0xFFFF for word in words]
        self.cpu.mem_write(address, struct.pack(f">{len(words)}H", *words))

    def w16(self, address: int, value: int) -> None:
        self.cpu.mem_write(address, struct.pack(">H", value & 0xFFFF))

    def r16(self, address: int) -> int:
        return struct.unpack(">H", bytes(self.cpu.mem_read(address, 2)))[0]

    def read_words(self, address: int, count: int) -> tuple[int, ...]:
        """``count`` words from ``address`` in one read: a read per word costs far more than its word."""
        return struct.unpack(f">{count}H", bytes(self.cpu.mem_read(address, 2 * count)))

    def w8(self, address: int, value: int) -> None:
        self.cpu.mem_write(address, bytes([value & 0xFF]))

    def r32(self, address: int) -> int:
        return int.from_bytes(self.cpu.mem_read(address, 4), "big")

    def r8(self, address: int) -> int:
        return bytes(self.cpu.mem_read(address, 1))[0]

    def load_depth_chain(self, mobs) -> None:
        """The chain's links and its way in, after a record has moved on gauntpy's side.

        The ROM's bookmark for a row is entry (row + 1) * 2 of 0x905F80, and 0x9049DE holds
        the tail. Without them a placement appends to the chain.
        """
        chain = list(mobs.iter_chain())
        for slot in chain:
            self.w16(_LINK + 2 * slot, mobs.link[slot])
            self.w16(_STATE + 2 * slot, mobs.state_link[slot])
        self.w16(0x9049DE, mobs.depth_list_tail & 0xFFFF)
        self.write_words(0x905F80, mobs.slip_heads)

    def load_state(self, state, as_is: bool = False) -> None:
        """Copy the fields movement, pickups and monsters read into RAM.

        A fixture may leave out parts of a record: one with a picture and no position is given
        its cell's, and a hero's is given the hero's palette. ``as_is`` loads every record as
        it stands, for a state where those words are what is being tested.
        """
        mobs = state.mobs
        hpos, vpos = list(mobs.hpos[:1024]), list(mobs.vpos[:1024])
        for slot in range(32, 1024) if not as_is else ():
            if mobs.picture[slot] and hpos[slot] == 0 and vpos[slot] == 0:
                # Fixtures that set only a picture: give the record the position
                # its cell implies, as a real maze record would carry.
                hpos[slot] = ((slot & 0x1F) * 16 << 7) & 0xFFFF
                vpos[slot] = (native_v((slot >> 5) * 16) << 7) & 0xFFFF
        # One write per table: the five are adjacent 0x800-byte blocks.
        for base, words in ((_PICTURE, mobs.picture), (_HPOS, hpos), (_VPOS, vpos),
                            (_LINK, mobs.link), (_STATE, mobs.state_link)):
            self.cpu.mem_write(base, struct.pack(">1024H", *(w & 0xFFFF for w in words[:1024])))
        # The playfield, which check_forcefield_collision reads a beam's palette from (0x5337A).
        self.cpu.mem_write(0x900000, struct.pack(">4096H", *(w & 0xFFFF for w in state.playfield_ram[:4096])))
        self.w16(0x904BFC, state.rng.seed)
        self.load_depth_chain(mobs)
        self.w16(0x904876, state.current_player)
        self.write_words(0x910780, state.forcefield_segment_table)
        self.cpu.mem_write(0x910600, bytes(code & 0xFF for code in state.cyclic_wall_assignments))
        for i, player in enumerate(state.players):
            if not as_is and player.active and player.mob_slot and (mobs.hpos[player.mob_slot] & 0xF) < 0xC:
                # Fixture heroes without the palette nibble the ROM reads them by.
                self.w16(_HPOS + 2 * player.mob_slot,
                         (mobs.hpos[player.mob_slot] & ~0xF) | (0xC + i))
            self.w16(0x9048C8 + 2 * i, player.mob_slot if player.active else 0)
            self.w16(0x9048E8 + 2 * i, int(player.character))
            self.w16(0x9048E0 + 2 * i, player.powers)
            self.w16(0x904A54 + 2 * i, player.stundelay)
            self.w16(0x904920 + 2 * i, state.player_input_raw[i])
            self.w16(0x9048B4 + 2 * i, state.player_deferred_move_flags[i])
            self.cpu.mem_write(0x904980 + 4 * i, struct.pack(">i", player.health))
            self.w8(0x9049A0 + i, int(player.status))
            self.w8(0x90405A + i, player.keysnum)
            self.w8(0x904055 + i, player.potionsnum)
            self.w16(0x904B2A + 2 * i, player.coin_count)
            self.w16(0x904BCE + 2 * i, state.player_tport_phase[i])
            self.w16(0x9049A4 + 2 * i, player.direction & 7)
            self.w16(0x9049BC + 2 * i, player.anim_counter)
            self.w16(0x9049AC + 2 * i, state.player_fighting_dir[i])   # facing + 1, or 0
        pads = _tport_pos_table(state)
        for i, pad in enumerate(pads):
            self.w16(0x910700 + 2 * i, pad)
        self.w16(0x904B84, len(pads))
        for i, player in enumerate(state.players):
            self.w16(0x90490E + 2 * i, player.bonusmult)
            self.w16(0x904BD8 + 2 * i, state.player_tile_or_tport_dest[i])
        self.w16(0x904B98, state.thief_victim_pos)
        self.w16(0x904B9A, state.thief_victim)
        self.w16(0x904B9E, state.thief_enter_time)
        self.w16(0x904BA0, state.thief_mode)
        self.w16(0x904BA2, state.thief_previous_pos)
        self.w16(0x904BA4, state.thief_current_pos)
        self.w16(0x904BA6, state.thief_next_pos)
        self.w16(0x904BBA, state.thief_start_location)
        self.w16(0x904BD6, state.thief_tport_timer)
        self.cpu.mem_write(0x904BA8, struct.pack(">I", state.mugger_item_nextlevel & 0xFFFFFFFF))
        self.cpu.mem_write(0x904BAC, struct.pack(">I", state.thief_item_nextlevel & 0xFFFFFFFF))
        self.cpu.mem_write(0x904BB0, struct.pack(">I", state.mugger_item_carried & 0xFFFFFFFF))
        self.cpu.mem_write(0x904BB4, struct.pack(">I", state.thief_item_carried & 0xFFFFFFFF))
        self.cpu.mem_write(0x9049E4, struct.pack(">I", state.dialog_first_encounter_flags))
        self.w16(0x90487E, state.dialog_once_flags)
        self.w16(0x904A9E, state.dialog_timer)
        self.w8(0x90404A, state.thief_path_direction)
        self.w16(0x904B9C, state.thief_direction)
        self.w8(0x904060, state.thief_pursuit_direction)
        self.w8(0x904061, state.thief_pursuit_player)
        self.w8(0x904062, state.thief_pursuit_shot_direction)
        self.w16(0x9048B0, state.thief_direction_change_pos)
        self.w16(0x9048BC, state.thief_speed)
        self.w16(0x904BB8, state.thief_collision_direction_code)
        self.w16(0x904BBC, state.thief_stolen_item)
        self.w16(0x904BBE, state.thief_tport_active)
        self.w16(0x904BCC, state.thief_tport_saved_picture)
        self.w16(0x904BE0, state.thief_tport_dest)
        for address, value in (
            (0x90487C, state.dragon_fire_cooldown), (0x904880, state.dragon_hits),
            (0x904882, state.dragon_head_hpos), (0x904884, state.dragon_head_vpos),
            (0x904886, state.dragon_path_num), (0x90488C, state.dragon_move_state),
            (0x90488E, state.dragon_facing), (0x904890, state.dragon_state),
            (0x904892, state.dragon_anim_ctr),
        ):
            self.w16(address, value)
        self.w16(0x90486E, state.secret_need_hint)
        for i in range(4):
            self.w16(0x9048BE + 2 * i, state.reflect_count[i])
            self.w16(0x9048A8 + 2 * i, state.player_shot_last_wall_pos[i])
        for slot, key in enumerate(state.mobs.depth_key):
            self.w16(0x904940 + 2 * slot, key)
        self.w16(0x904B56, state.special_bonus_score)
        for i, slot in enumerate(state.dragon_seg_mob_ids):
            self.w16(0x904894 + 2 * i, slot)
        for channel in range(4, 12):
            self.w16(0x9048C8 + 2 * channel, state.shot_owner_mob[channel])
        for channel, counter in enumerate(state.shot_anim_lifetime_counter):
            self.w16(0x904B02 + 2 * channel, counter)
        for i, timer in enumerate(state.shot_timer_next):
            self.w16(0x90492A + 2 * i, timer)
        for i, direction in enumerate(state.shot_direction):
            self.w16(0x9049C4 + 2 * i, direction)
        # The route grid and the transporter route words live in the alpha
        # workspace past column 41 (0x50FD2, 0x510BC).
        self.cpu.mem_write(0x905054, bytes(state.path_direction_grid))
        for pad in range(1, len(state.tport_route_forward)):
            offset = (pad // 22) * 0x80 + (pad % 22) * 2
            self.w16(0x905C54 + offset, state.tport_route_forward[pad])
            self.w16(0x905D54 + offset, state.tport_route_reverse[pad])
        self.w16(0x9049DC, state.player_it)
        self.w16(0x904006, state.frame_counter)
        self.w16(0x904918, int(state.game_mode))
        self.w16(0x904928, state.level_players_active)
        self.w8(0x904065, state.secret_trick_id)
        self.w8(0x90491C, state.level_flags & 0xFF)
        self.w8(0x90491D, state.level_flags_2 & 0xFF)
        self.w8(0x90491E, state.level_flags_3 & 0xFF)
        self.w8(0x90491F, state.level_flags_4 & 0xFF)
        self.w16(0x904004, state.levelnum_current)
        self.w16(0x904A24, state.game_settings)
        self.w16(0x904B86, state.games_played_counter)
        if state.ptr_maze_data is not None:
            for address, value in ((0x904B58, state.playfield_floorcolor), (0x904B5A, state.playfield_wallcolor),
                                   (0x904B5C, state.playfield_floorpattern), (0x904B5E, state.playfield_wallpattern)):
                self.w16(address, value)
            # The colour-set pointers level setup leaves (0x44BB0-0x44BEC), which a cell past
            # 0x3FF reads as link words.
            for address, pointer in zip((0x904036, 0x90403A, 0x90403E), low_ram.colour_pointers(state)):
                self.cpu.mem_write(address, struct.pack(">I", pointer))
        self.w16(0x90490C, state.idle_timer)
        self.w16(0x9048C6, state.escape_timer)
        self.w16(0x904BF2, state.movement_type)
        self.w16(0x904008, state.scroll_x)
        self.w16(0x90400A, state.scroll_y)
        self.w16(0x904AC2, (state.scroll_x - 8) << 7)
        self.w16(0x904AC4, (0x108 - state.scroll_y) << 7)

    # --- calling -------------------------------------------------------------

    def call(self, entry: int, *args: int, count: int = 5_000_000) -> int:
        """Run ``entry`` with longword stack arguments; returns D0.

        ``halted`` says whether it returned. A routine that faulted (usually
        hardware or state this snapshot lacks) leaves ``fault_pc`` set, and one
        that ran out of ``count`` instructions has neither.
        """
        self.cpu.mem_write(STACK_TOP, struct.pack(f">I{len(args)}I", HALT, *[a & 0xFFFFFFFF for a in args]))
        self.cpu.reg_write(registers.UC_M68K_REG_SR, 0x2700)
        self.cpu.reg_write(registers.UC_M68K_REG_A7, STACK_TOP)
        self.fault_pc = None
        try:
            self.cpu.emu_start(entry, HALT, count=count)
        except unicorn.UcError:
            self.fault_pc = self.cpu.reg_read(registers.UC_M68K_REG_PC)
        self.halted = self.cpu.reg_read(registers.UC_M68K_REG_PC) == HALT
        return self.cpu.reg_read(registers.UC_M68K_REG_D0) & 0xFFFFFFFF

    def pin_stale_aim(self) -> None:
        """Give a creature with no hero in sight the aim gauntpy gives it.

        0x41810 then aims from locals nothing wrote. They hold whatever the last call to
        reach this stack depth left there, which the port has no stack to reproduce, so both
        sides are given its commonest leftover.
        """
        def pin(cpu, _address, _size, _data):
            frame = cpu.reg_read(registers.UC_M68K_REG_A6)
            if struct.unpack(">h", cpu.mem_read(frame - 0xC, 2))[0] == -1:
                cpu.mem_write(frame - 0xA, struct.pack(">IHH", 0x00902000, 0x0090, 0x4066))

        self.hook_add(unicorn.UC_HOOK_CODE, pin, begin=0x41810, end=0x41810)

    def count_calls(self, address: int) -> list[int]:
        """A one-element list counting executions of ``address``."""
        hits = [0]

        def hook(_cpu, _address, _size, _data):
            hits[0] += 1

        self.hook_add(unicorn.UC_HOOK_CODE, hook, begin=address, end=address)
        return hits

    # --- reading -------------------------------------------------------------

    def picture(self, slot: int) -> int:
        return self.r16(_PICTURE + 2 * slot)

    def hpos(self, slot: int) -> int:
        return self.r16(_HPOS + 2 * slot)

    def vpos(self, slot: int) -> int:
        return self.r16(_VPOS + 2 * slot)

    def record(self, slot: int) -> tuple[int, int, int, int, int]:
        """``(picture, H, V, object type, state)`` of a MOB record."""
        return (
            self.picture(slot), self.hpos(slot), self.vpos(slot),
            self.r16(_LINK + 2 * slot) >> 10, self.r16(_STATE + 2 * slot) >> 10,
        )

    def player_slot(self, player_index: int) -> int:
        return self.r16(0x9048C8 + 2 * player_index)

    def keys(self, player_index: int) -> int:
        return self.r8(0x90405A + player_index)


def player_try_move(
    machine: RomMachine, state, player_index: int, delta: int,
    movement_type: int = 2, speed: int | None = None,
) -> int:
    """ROM ``player_try_move`` (0x41BF0), at the hero's own speed unless given one; returns the result word."""
    from gauntpy.game.subsystems.player_movement import _player_speed_units

    machine.w16(0x904BF2, movement_type)
    if speed is None:
        speed = _player_speed_units(state, state.players[player_index])
    joystick = (0xFF & ~delta) & 0xFF
    # corner_squeeze_geometry reads the stick from RAM rather than its argument (0x4FEE8).
    machine.w16(0x904920 + 2 * player_index, joystick)
    return machine.call(0x41BF0, player_index, speed, joystick, count=200_000) & 0xFFFF


def rom_try_move(state, player_index: int, delta: int, movement_type: int = 2, as_is: bool = False,
                 speed: int | None = None):
    """One ROM step from ``state``: ``(result word, slot, H less palette, V)``.

    Raises ``RuntimeError`` if the routine did not return: D0 then holds no result.
    """
    machine = RomMachine.from_state(state, as_is=as_is)
    machine.install_slapstic()                    # an exit reads the maze table, 0x52EF2
    result = player_try_move(machine, state, player_index, delta, movement_type, speed)
    if not machine.halted:
        where = f"faulted at {machine.fault_pc:#x}" if machine.fault_pc else "ran out of instructions"
        raise RuntimeError(f"player_try_move {where}")
    slot = machine.player_slot(player_index)
    return result, slot, machine.hpos(slot) & ~0xF, machine.vpos(slot)
