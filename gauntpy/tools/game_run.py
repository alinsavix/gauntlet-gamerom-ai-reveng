"""Run the whole game in the ROM and in gauntpy, in lockstep from a cold boot.

    python tools/game_run.py --frames 6000                      # attract, untouched
    python tools/game_run.py --play 1 --frames 8000             # a coin, a hero, random input
    python tools/game_run.py --pilot 4 --frames 30000           # four heroes, played through levels
    python tools/game_run.py --pilot 2 --warp --frames 30000    # each exit leads somewhere deep
    python tools/game_run.py --pilot 2 --coins 2 --rich --frames 30000  # heroes die, enter initials, play again

The ROM's main loop body (0x42A86-0x42B66) and VBLANK handler (0x4017E) run under Unicorn against
gauntpy's ``tick``, with the same raw input on the same frame. Each frame compares the records,
depth links, seed, playfield, alpha, sound requests and game words, and the run stops at the first
difference, because everything after it depends on it.

The ROM's boot runs for real but for the OS's EEPROM queue, which needs interrupts: its two
readers are stubbed and handed the settings gauntpy boots with. A difference is a lead, not a
verdict, though here both sides built their own RAM from the same input.

Needs GEX_ROM_DIR and the ROMs ``rom_exec.py`` needs.
"""

from __future__ import annotations

import argparse
from array import array
from collections import deque
from itertools import compress
import operator
from pathlib import Path
import random
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ram_map  # noqa: E402
import rom_exec  # noqa: E402
from rom_exec import registers  # noqa: E402
from gauntpy.game.constants import MONSTER_TYPES, GameMode, MazeObjIds, PlayerStatus  # noqa: E402
from gauntpy.game.mainloop import tick  # noqa: E402
from gauntpy.game.mob import EndlessWalk  # noqa: E402
from gauntpy.game.subsystems import sound  # noqa: E402
from gauntpy.game.subsystems.level_transitions import maze_checknum, player_exit_sequence  # noqa: E402
from gauntpy.game.subsystems.eeprom import encode_initials  # noqa: E402
from gauntpy.host.eeprom import PersistencePolicy  # noqa: E402
from gauntpy.host.startup import build_cold_boot_state  # noqa: E402

MONSTERS = {int(t) for t in MONSTER_TYPES}
_EXITS = {int(MazeObjIds.EXIT), int(MazeObjIds.EXITTO6)}
_CLOSED = {int(MazeObjIds.DOOR_HORIZ), int(MazeObjIds.DOOR_VERT), int(MazeObjIds.WALL_MOVABLE)}
_DOORS = frozenset({int(MazeObjIds.DOOR_HORIZ), int(MazeObjIds.DOOR_VERT)})
_GENERATORS = range(0x1C, 0x2E)
# Every maze the dragon lives in, from loading each one.
_DRAGON_MAZES = (6, 13, 17, 28, 35, 39, 41, 50, 60, 67, 74, 78, 83, 84, 90, 96, 99, 103)
# Every maze with a movable wall, from loading each one.
_WALL_MAZES = (3, 11, 21, 35, 38, 40, 46, 48, 50, 51, 57, 58, 59, 62, 71, 72, 74, 79, 82, 88, 91, 93, 95, 101,
               102, 103)
# The only mazes with a movable wall in line with an exit or transporter, short of a wall or door.
_SHOVE_MAZES = (51, 59, 95)
# Mazes with a forcefield, and mazes with the IT monster, from loading each one.
_FORCEFIELD_MAZES = (13, 14, 17, 42, 46, 48, 50, 59, 60, 64, 67, 74, 80, 83, 88, 91, 99)
_IT_MAZES = (18, 35, 37, 41, 43, 46, 50, 69, 72, 75, 87, 91, 93, 94, 99)
# The mazes with two or more IT monsters, so one can tag a hero while another holds IT (0x49690).
_IT_PAIR_MAZES = (18, 50, 69)
# Every maze with two or more transporters, from loading each one.
_TPORT_MAZES = (16, 17, 23, 29, 32, 36, 38, 42, 43, 44, 46, 47, 48, 56, 58, 59, 60, 63, 65, 66, 68, 69, 72, 73,
                74, 75, 80, 81, 83, 86, 87, 93, 97, 99, 102)
# The mazes whose trick is 1-4, "try transportability": a corner transport that lands beside acid, on
# Death, in the exit, or through a secret wall wins it (0x508FA-0x50922, 0x507B8).
# The ordinary mazes by the trick their header names (Maze.secret), from loading each one.
_TRICK_MAZES = {
    1: (56, 58, 59, 72, 75, 83), 2: (16, 22, 29, 65, 80, 95), 3: (9, 10, 23, 32, 68, 86),
    4: (17, 43, 64, 73, 101), 5: (11, 24, 26, 34, 48, 100), 6: (5, 70, 71), 7: (20, 27, 49, 74, 82, 85),
    8: (12, 14, 28, 54, 84, 88), 9: (13, 41, 67, 78, 90, 99), 10: (38, 40, 51, 62, 79, 91, 93),
    11: (15, 33, 39, 60, 69, 77), 12: (18, 25, 61, 63, 81, 92, 97), 13: (6, 7, 44, 66, 76, 96),
    14: (19, 45, 52, 98), 15: (8, 30, 55, 89), 16: (35, 37, 46, 50, 87, 94),
    17: (21, 31, 36, 42, 47, 53, 57),
}
_TRICK_TPORT_MAZES = (9, 10, 16, 17, 22, 23, 29, 32, 43, 56, 58, 59, 64, 65, 68, 72, 73, 75, 80, 83, 86, 95, 101)
_ESCAPE_LIMIT = 0x5208          # 0x4AD0C: escape_timer that turns walls into exits
_PERMANENT_POWERS = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20)
_STEPS = ((-32, 0xFF7F), (32, 0xFFBF), (-1, 0xFFDF), (1, 0xFFEF))     # up, down, left, right
_RTS = b"\x4e\x75"
_VBLANK_RTE = 0x4049E
_SCORE_TABLES = 0x100000
_ATTRACT_SOUND = 0x4000         # game_settings: the title plays its theme (0x444DE)
_IDLE = 0xFFFF
_FREE_PLAY_WAIT = 15000    # frames a free-play --edges flight leaves attract alone but for its presses
_POTIONS = {int(MazeObjIds.POT_DESTRUCTABLE), int(MazeObjIds.POT_INVULN)}
_STICK = (0xFFEF, 0xFFDF, 0xFFBF, 0xFF7F, 0xFFEF & 0xFF7F, 0xFFDF & 0xFF7F, 0xFFEF & 0xFFBF, 0xFFDF & 0xFFBF)


def _word_list(raw: bytes) -> list[int]:
    """Big-endian words as a list, to compare with gauntpy's own lists as they stand."""
    words = array("H", raw)
    if sys.byteorder == "little":
        words.byteswap()
    return words.tolist()


def _words(machine: rom_exec.RomMachine, address: int, count: int) -> list[int]:
    return _word_list(machine.cpu.mem_read(address, count * 2))


def _sound_request_trampoline(state, sound_id: int) -> None:
    _lockstep_sound_request(state, sound_id)  # noqa: F821 - runs with sound.py's globals


# Boot leaves some words at the ROM's power-on values that gauntpy's defaults do not share,
# until the first hero is placed (player_it, for one, at 0x48C08): the RAM comparison starts
# there, and not before frame 60.
_RAM_FROM = 60
_RAM_LO, _RAM_HI = 0x904000, 0x906000


_ENCODE = {
    "same": lambda value: value,
    "x2": lambda value: value * 2,
}


# The thief's route grid spans 0x905054-0x905C53, but only each 128-byte row's off-screen columns
# (84 and up) are its own: the rest of the span is the alpha layer.
_GRID_RUNS = tuple(
    (start, min(start + (0x80 - (0x54 + start) % 0x80), 0xC00))
    for start in range(0xC00) if (0x54 + start) % 0x80 == 84
)


_RAM_FIELDS = [(*field, 0, "same") for field in ram_map.FIELDS] + list(ram_map.CONVERTED)
_UNPACK = {1: "B", 2: "H", 4: "I"}


_SCALAR_PLAN: list = []


def _scalar_plan(state) -> tuple[struct.Struct, operator.attrgetter, tuple[int, ...], list[tuple]]:
    """The single-word fields of the state, read in one unpack and fetched in one attrgetter.

    The fields are taken in address order, one that overlaps the field before it left out, with
    the mask of each (gauntpy holds some as -1), and the other fields are returned for the loop.
    Built once, from the first state it is given: a field that later holds something else only
    makes the quick test fail, and the loop decides.
    """
    if not _SCALAR_PLAN:
        picked = sorted((address, size, field) for owner, field, address, size, _stride, first, encoding
                        in _RAM_FIELDS if owner == "state" and encoding == "same" and first == 0
                        and size in _UNPACK and not isinstance(getattr(state, field), list))
        layout, at, kept = [">"], _RAM_LO, set()
        for address, size, field in picked:
            if address >= at:
                layout.append(f"{address - at}x{_UNPACK[size]}")
                at = address + size
                kept.add(field)
        order = [(field, (1 << 8 * size) - 1) for _address, size, field in picked if field in kept]
        rest = [entry for entry in _RAM_FIELDS if entry[0] != "state" or entry[1] not in kept]
        _SCALAR_PLAN[:] = [struct.Struct("".join(layout)), operator.attrgetter(*(field for field, _ in order)),
                           tuple(mask for _, mask in order), rest]
    return tuple(_SCALAR_PLAN)


def _ram_differences(ram: bytes, state) -> list[str]:
    """Every word ram_map mirrors, from game RAM read in one go, against gauntpy's state.

    The single-word fields are first compared all at once, as they stand; then a field whose
    elements sit side by side is read in one unpack and compared as it stands. Only one that
    differs is walked, masked and encoded, to say where.
    """
    out: list[str] = []
    scalars, values, masks, rest = _scalar_plan(state)
    quick = scalars.unpack_from(ram) == tuple(map(operator.and_, values(state), masks))
    for owner, field, address, size, stride, first, encoding in rest if quick else _RAM_FIELDS:
        if owner == "player":
            ours = [getattr(player, field) for player in state.players]
        else:
            value = getattr(state, field)
            ours = list(value[:64]) if isinstance(value, list) else [value]
        count = len(ours) - first
        if count <= 0:
            continue
        at = address - _RAM_LO + first * stride
        if encoding == "same" and stride == size and size in _UNPACK:
            if list(struct.unpack_from(f">{count}{_UNPACK[size]}", ram, at)) == ours[first:]:
                continue
        mask = (1 << (8 * size)) - 1
        encode = _ENCODE[encoding]
        for index in range(first, len(ours)):
            value = encode(int(ours[index])) & mask
            at = address - _RAM_LO + index * stride
            rom = int.from_bytes(ram[at:at + size], "big")
            if rom != value:
                out.append(f"ram {field}[{index}] {address + index * stride:#x}: ROM {rom:#x} PY {value:#x}")
                break
    return out


def _unlike_differences(machine, ram: bytes, state) -> list[str]:
    """The words gauntpy keeps in a form ram_map's tables cannot describe."""
    pairs = []
    for index, player in enumerate(state.players):
        pairs.append((f"player_redraw[{index}] {0x904908 + index:#x}", ram[0x908 + index],
                      bool(state.score_dirty[index]) | bool(state.health_dirty[index]) << 1))
        at = 0xA3B + 4 * index
        pairs.append((f"initials[{index}] {0x904000 + at:#x}", list(ram[at:at + 3]), list(player.initials)))
    head, tail = ram[0x54], ram[0x53]            # 0x904054 reads, 0x904053 writes
    pairs.append(("sound ring 0x90404b", [ram[0x4B + ((head + i) & 7)] for i in range((tail - head) & 7)],
                  list(state.sound_queue)))
    delays = int.from_bytes(ram[0x42:0x46], "big")
    pairs.append(("forcefield delays 0x904042", list(machine.cpu.mem_read(delays, 8)),
                  list(state.forcefield_step_durations)))
    return [f"ram {name}: ROM {rom} PY {ours}" for name, rom, ours in pairs if rom != ours]


class LockUp(Exception):
    """The ROM's pass never ends and gauntpy's walk of the same chain is endless too."""


class Lockstep:
    def __init__(self, seed: int = 0, settings: int | None = None, pricing: int | None = None) -> None:
        self.state = build_cold_boot_state(seed, persistence_policy=PersistencePolicy.ISOLATED)
        # The operator's word (0x904A24) and pricing (0x9049E2), on both sides from boot.
        if settings is not None:
            self.state.game_settings = settings & 0xFFFF
            self.state.eeprom_settings_cache = settings & 0xFFFF    # 0x904B94, as boot copies it
            # gauntpy's boot has shown the first title under the factory settings, which play its
            # theme. With attract sound off the ROM steps the count down instead (0x444E0-0x44500).
            if not settings & _ATTRACT_SOUND:
                self.state.title_intro_state = 0xFFFF
        if pricing is not None:
            self.state.two_player_mode = pricing & 0xFFFF
        self.machine = rom_exec.RomMachine()
        self.frame = 0
        self.ram_compared = False
        self.coins = 0
        self.rom_sounds: list[int] = []
        self.python_sounds: list[int] = []
        self._boot_rom(seed)
        self._watch_sounds()

    def _watch_sounds(self) -> None:
        """Hear each side ask for a sound, before the queue or the sound CPU has a say."""
        def rom_request(cpu, _address, _size, _data) -> None:
            stack = cpu.reg_read(registers.UC_M68K_REG_A7)
            self.rom_sounds.append(cpu.mem_read(stack + 7, 1)[0])

        self.machine.cpu.hook_add(rom_exec.unicorn.UC_HOOK_CODE, rom_request, begin=0x4AD76, end=0x4AD76)

        self.machine.pin_stale_aim()
        # Every caller holds this one function object, so it is wrapped in place.
        original = sound.sound_play
        passthrough = type(original)(original.__code__, original.__globals__, "sound_play_inner")

        def python_request(state, sound_id: int) -> None:
            self.python_sounds.append(sound_id & 0xFF)
            passthrough(state, sound_id)

        sound.__dict__["_lockstep_sound_request"] = python_request
        self._sound_code = original.__code__
        original.__code__ = _sound_request_trampoline.__code__

    def close(self) -> None:
        """Hand ``sound_play`` back: the wrapper outlives this object otherwise."""
        sound.sound_play.__code__ = self._sound_code
        sound.__dict__.pop("_lockstep_sound_request", None)

    def set_score(self, index: int, score: int) -> None:
        """A score the same on both sides, as the high-score table needs a large one."""
        self.state.players[index].score = score
        self.machine.cpu.mem_write(0x904990 + 4 * index, struct.pack(">I", score))

    def lose_hero(self, index: int) -> None:
        """Leave a hero's record as the thief does (ISSUES S-253): its picture, with H and V both 0."""
        slot = self.state.players[index].mob_slot
        self.state.mobs.hpos[slot] = self.state.mobs.vpos[slot] = 0
        self.machine.w16(rom_exec._HPOS + 2 * slot, 0)
        self.machine.w16(rom_exec._VPOS + 2 * slot, 0)

    def set_games(self, count: int) -> None:
        """The games counter (0x904B86) that resets the high scores past 2,000, on both sides."""
        self.state.games_played_counter = count
        self.machine.w16(0x904B86, count)

    def set_health(self, index: int, health: int) -> None:
        self.state.players[index].health = health
        self.machine.cpu.mem_write(0x904980 + 4 * index, struct.pack(">i", health))

    def aim(self, level: int, maze: int) -> None:
        """Send the next level somewhere else: both sides hold it in the same two words."""
        state = self.state
        state.level_next = level
        state.maze_next = maze
        maze_checknum(state)
        self.machine.w16(0x904B52, state.level_next)
        self.machine.w16(0x904B54, state.maze_next)
        # A maze past 101 wraps and forces an EEPROM check next frame, on both sides.
        self.machine.cpu.mem_write(0x904012, struct.pack(">I", state.eeprom_write_timer & 0xFFFFFFFF))
        # Level 6 seeds the treasure-room countdown (0x438E4), and a warp can jump over it.
        if not state.level_next_treasure:
            state.level_next_treasure = 3
            self.machine.w16(0x904B80, 3)

    def force_secret(self, player: int) -> None:
        """Make a hero this level's secret-room winner, as debug_force_secret_room does, on both sides."""
        self.state.secret_trick_id = 0          # 0x904065: no objective left to spoil it
        self.state.secret_player = player       # 0x904063
        self.machine.w8(0x904065, 0)
        self.machine.w8(0x904063, player)

    def ready_trick(self) -> None:
        """Run the secret-room countdown (0x904878) out, so the next maze's trick applies (0x43930)."""
        self.state.secret_possible_counter = 0
        self.machine.w16(0x904878, 0)

    def set_task(self, task: int) -> None:
        """Change the secret room's challenge task (0x904065), on both sides."""
        self.state.secret_trick_id = task
        self.machine.w8(0x904065, task)

    def force_stall(self) -> None:
        """Bring the escape timeout (0x9048C6) to a few frames from turning every wall into an exit."""
        self.state.escape_timer = _ESCAPE_LIMIT - 8
        self.machine.w16(0x9048C6, _ESCAPE_LIMIT - 8)

    def give_powers(self, player: int, bits: int) -> None:
        """Add permanent powers (the low byte of 0x9048E0) to a hero, on both sides."""
        hero = self.state.players[player]
        hero.powers |= bits
        self.machine.w16(0x9048E0 + 2 * player, hero.powers & 0xFFFF)

    def give_timer(self, player: int, address: int, frames: int) -> None:
        """Start a pickup power's countdown, as its pickup does: Repulse at 0x905F38 or
        invulnerability at 0x905F40, a word per player, on both sides."""
        if address == 0x905F38:
            self.state.player_repulse_timer[player] = frames
        elif address == 0x905F40:
            self.state.players[player].invuln_timer = frames
        else:
            raise ValueError(f"no such power timer: {address:#x}")
        self.machine.w16(address + 2 * player, frames)

    def give_supershots(self, player: int, count: int) -> None:
        """Set a hero's supershot charges (0x905F68 + player, a byte), on both sides."""
        self.state.players[player].supershot = count
        self.machine.w8(0x905F68 + player, count)

    def give_keys(self, player: int, count: int) -> None:
        """Set a hero's keys (0x90405A + player, a byte), on both sides."""
        self.state.players[player].keysnum = count
        self.machine.w8(0x90405A + player, count)

    def give_potions(self, player: int, count: int) -> None:
        """Set a hero's potions (0x904055 + player, a byte), on both sides."""
        self.state.players[player].potionsnum = count
        self.machine.w8(0x904055 + player, count)

    def force_exit(self, player: int) -> None:
        """Walk a hero out on the spot, on both sides: some mazes hold a pilot for ever."""
        state = self.state
        slot = state.players[player].mob_slot
        self.machine.call(0x52B40, player, slot, int(MazeObjIds.EXIT), count=2_000_000)
        player_exit_sequence(state, player, slot, int(MazeObjIds.EXIT))

    def _boot_rom(self, seed: int) -> None:
        machine, state = self.machine, self.state
        machine.install_slapstic()
        machine.cpu.mem_write(0x42F86, _RTS)            # eeprom_load_config: the OS's queue
        # 0x444A4 re-reads the settings from the EEPROM every 13th title. There is no EEPROM here:
        # the settings stay as _load_settings wrote them, as the file does on the other side.
        machine.cpu.mem_write(0x444A4, bytes.fromhex("6022"))    # bra.b 0x444C8
        cpu = machine.cpu
        machine.w16(0x904BFC, seed)
        cpu.mem_write(rom_exec.STACK_TOP, struct.pack(">I", rom_exec.HALT))
        cpu.reg_write(registers.UC_M68K_REG_SR, 0x2700)
        cpu.reg_write(registers.UC_M68K_REG_A7, rom_exec.STACK_TOP)
        # game_start's four pointers, then one_time_init up to its first attract screen.
        cpu.emu_start(0x4014C, 0x40174, count=100)
        cpu.emu_start(0x4327A, 0x43300, count=2_000_000)
        cpu.reg_write(registers.UC_M68K_REG_PC, 0x43312)
        self._load_settings()
        cpu.emu_start(0x43312, 0x4334A, count=100_000)
        machine.call(0x44414, 0xFFFFFFFE, count=2_000_000)
        if not machine.halted:
            raise RuntimeError(f"ROM boot stopped at {cpu.reg_read(registers.UC_M68K_REG_PC):#x}")
        machine.cpu.mem_write(0x904FFC, struct.pack(">I", _SCORE_TABLES))
        # The sound board has answered its reset by now on a real cabinet. Nothing answers here,
        # and without that every sound would go through the ring (0x4AD7C), which matters:
        # the transporter's landing choice reads the A1 that the ring leaves (0x505AC).
        machine.w16(0x9049EE, 0)
        state.sound_holdoff = 0

    def _load_settings(self) -> None:
        """What eeprom_load_config and highscore_table_init leave, from gauntpy's own copy."""
        machine, state = self.machine, self.state
        for address, value in (
            (0x904A24, state.game_settings), (0x9049E2, state.two_player_mode),
            (0x904010, state.maze_number), (0x90400E, state.maze_stride),
            (0x904018, state.treas_mazerand_num), (0x904016, state.treas_mazerand_adder),
            (0x904B86, state.games_played_counter),
        ):
            machine.w16(address, value)
        machine.cpu.mem_write(0x904FFC, struct.pack(">I", _SCORE_TABLES))
        for klass, ladder in enumerate(state.high_scores):
            for rank, (value, initials) in enumerate(ladder):
                machine.cpu.mem_write(
                    _SCORE_TABLES + 0x1E + klass * 0x32 + rank * 5,
                    value.to_bytes(3, "big") + encode_initials(initials).to_bytes(2, "big"),
                )
        for player in range(4):
            machine.cpu.mem_write(0x904A3B + 4 * player, b"AAA")

    def coin(self, player: int) -> None:
        self.machine.cpu.mem_write(0x904FEC + player, b"\x01")
        field = 3 << (2 * player)
        self.coins = (self.coins & ~field) | ((self.coins + (1 << (2 * player))) & field)
        self.state.coin_counters = self.coins

    def step(self, raw: tuple[int, int, int, int]) -> None:
        machine, state = self.machine, self.state
        cpu = machine.cpu
        self.frame += 1
        self.rom_sounds.clear()
        self.python_sounds.clear()
        for index, word in enumerate(raw):
            machine.w16(0x803000 + 2 * index, word)
            state.player_input_raw[index] = word
        # The board has answered the last diagnostic poll: the OS is no longer waiting on it
        # (0x41A8), and it reported nothing wrong (0x42D40).
        machine.cpu.mem_write(0x904F94, bytes(4))
        machine.w16(0x9049F0, 0)
        # VBLANK, up to its rte: Unicorn cannot take that return here, and nothing needs it to.
        cpu.reg_write(registers.UC_M68K_REG_A7, rom_exec.STACK_TOP - 0x40)
        cpu.reg_write(registers.UC_M68K_REG_SR, 0x2700)
        # Bit 3 of this port means the self-test switch is off to VBLANK (0x4047E), but sends
        # init_display waiting for a VBLANK no interrupt will bring (0x434A2).
        machine.w16(0x803008, 0xFFFF)
        cpu.emu_start(0x4017E, _VBLANK_RTE, count=2_000_000)
        machine.w16(0x803008, 0)
        cpu.reg_write(registers.UC_M68K_REG_SR, 0x2300 | 0x0700)
        cpu.reg_write(registers.UC_M68K_REG_A2, 0x904002)
        cpu.reg_write(registers.UC_M68K_REG_A6, rom_exec.STACK_TOP)
        cpu.reg_write(registers.UC_M68K_REG_A3, rom_exec.STACK_TOP - 2)
        cpu.reg_write(registers.UC_M68K_REG_A7, rom_exec.STACK_TOP - 0x40)
        cpu.emu_start(0x42A86, 0x42B66, count=120_000_000)
        pc = cpu.reg_read(registers.UC_M68K_REG_PC)
        if pc != 0x42B66:
            # The original can lock up: a walk of a depth chain that loops never ends (S-300).
            # gauntpy agrees when it finds the same frame's walk endless too.
            try:
                tick(state)
            except EndlessWalk as walk:
                raise LockUp(f"frame {self.frame}: the ROM never leaves {pc:#x}; gauntpy: {walk}") from walk
            raise RuntimeError(f"frame {self.frame}: ROM stopped at {pc:#x}")
        tick(state)
        # A level setup overruns its frame on the real machine (0x42B4E), and gauntpy models
        # that. A frame here is one pass of the loop and never overruns, so the ROM is told.
        machine.w16(0x904916, state.frame_overflow & 0xFFFF)

    def differences(self) -> list[str]:
        machine, state = self.machine, self.state
        mobs = state.mobs
        out: list[str] = []
        # Game RAM is read once a frame and every word below comes from it: a Unicorn read per
        # word cost more than the frame it checked.
        ram = bytes(machine.cpu.mem_read(_RAM_LO, _RAM_HI - _RAM_LO))

        def r8(address: int) -> int:
            return ram[address - _RAM_LO]

        def r16(address: int) -> int:
            at = address - _RAM_LO
            return (ram[at] << 8) | ram[at + 1]

        def r32(address: int, signed: bool = False) -> int:
            at = address - _RAM_LO
            return int.from_bytes(ram[at:at + 4], "big", signed=signed)

        # The four record tables sit side by side: one read.
        records = _words(machine, 0x902000, 4 * 1024)
        pictures, hpos, vpos, links = (records[at:at + 1024] for at in range(0, 4 * 1024, 1024))
        states = _word_list(ram[0x66:0x66 + 2048])
        heroes = {player.mob_slot for player in state.players if player.mob_slot}
        mode = int(state.game_mode)
        # Equal as they stand means equal masked: the walk below only runs to say what differs.
        # Empty records are compared too: gauntpy keeps the H and V words the ROM leaves in them.
        same_links = links == mobs.link and states == mobs.state_link
        same_records = (
            pictures == mobs.picture
            and hpos == mobs.hpos
            and vpos == mobs.vpos
            and (same_links or (
                [word >> 10 for word in links] == [word >> 10 for word in mobs.link]
                and [word >> 10 for word in states] == [(word >> 10) & 0x3F for word in mobs.state_link]))
        )
        # The chain itself: each record's next (link) and previous (state) pointer, the low ten bits.
        if not same_links:
            for name, rom_words, our_words in (("next", links, mobs.link), ("previous", states, mobs.state_link)):
                bad = [slot for slot in range(1024) if rom_words[slot] & 0x3FF != our_words[slot] & 0x3FF]
                if bad:
                    slot = bad[0]
                    out.append(f"chain {name} of {slot:#x}: ROM {rom_words[slot] & 0x3FF:#x} "
                               f"PY {our_words[slot] & 0x3FF:#x} ({len(bad)} records)")
        for slot in () if same_records else range(1024):
            if (pictures[slot], hpos[slot], vpos[slot]) != (
                mobs.picture[slot] & 0xFFFF, mobs.hpos[slot] & 0xFFFF, mobs.vpos[slot] & 0xFFFF,
            ):
                out.append(f"record {slot:#x}: ROM {pictures[slot]:#x},{hpos[slot]:#x},{vpos[slot]:#x} "
                           f"PY {mobs.picture[slot]:#x},{mobs.hpos[slot]:#x},{mobs.vpos[slot]:#x}")
            if slot in heroes or slot < 32:
                continue
            if mode == GameMode.TITLE and not links[slot] >> 10 and mobs.link[slot] >> 10 == 0x0F:
                continue        # a hero's old record: its type is 0 on the ROM's side
            if links[slot] >> 10 != mobs.link[slot] >> 10:
                out.append(f"type {slot:#x}: ROM {links[slot] >> 10:#x} PY {mobs.link[slot] >> 10:#x}")
            field = (mobs.state_link[slot] >> 10) & 0x3F
            if states[slot] >> 10 != field:
                out.append(f"state {slot:#x}: ROM {states[slot] >> 10:#x} PY {field:#x}")
        words = [
            ("seed", r16(0x904BFC), state.rng.seed & 0xFFFF),
            ("frame", r16(0x904006), state.frame_counter & 0xFFFF),
            ("mode", r16(0x904918), int(state.game_mode) & 0xFFFF),
            ("level", r16(0x904004), state.levelnum_current),
            ("maze", r16(0x904000), state.mazenum_current),
            ("attract", r16(0x904B7C), state.attract_timer & 0xFFFF),
            ("delay", r16(0x904A4E), state.global_delay_timer & 0xFFFF),
            ("treasure", r16(0x9049E8), state.treasure_timer & 0xFFFF),
            ("dialog", r16(0x904A9E), state.dialog_timer & 0xFFFF),
            ("active", r16(0x904928), state.level_players_active),
            ("scroll", (r16(0x904008), r16(0x90400A)), (state.scroll_x & 0xFFFF, state.scroll_y & 0xFFFF)),
            ("hscroll register", machine.r16(0x930000), state.vblank_hscroll_word & 0xFFFF),
            ("secret hint", r16(0x90486E), state.secret_need_hint & 0xFFFF),
            ("popup timers", tuple(r16(0x90493A + 2 * i) for i in range(4)),
             tuple(t & 0xFFFF for t in state.score_display_timer)),
            ("transporter cycle", (r16(0x904030), r16(0x904032), r16(0x904034)),
             (state.tport_cycle_pos & 0xFFFF, state.tport_cycle_dir & 0xFFFF, state.tport_cycle_divider & 0xFFFF)),
        ]
        if mode >= 0:      # a new game sets the loot words, and gauntpy boots with them set
            words += [
                ("thief mode", r16(0x904BA0), state.thief_mode & 0xFFFF),
                ("thief cell", r16(0x904BA4), state.thief_current_pos & 0xFFFF),
                ("thief next", r16(0x904BA6), state.thief_next_pos & 0xFFFF),
                ("thief previous", r16(0x904BA2), state.thief_previous_pos & 0xFFFF),
                ("thief heading", r16(0x904B9C), state.thief_direction & 0xFFFF),
                ("thief timer", r16(0x904B9E), state.thief_enter_time & 0xFFFF),
                ("thief speed", r16(0x9048BC), state.thief_speed & 0xFFFF),
                ("thief contact", r16(0x904BB8), state.thief_collision_direction_code & 0xFFFF),
                ("thief count", r16(0x904BBC), state.thief_stolen_item & 0xFFFF),
                ("thief carried", r32(0x904BB4), state.thief_item_carried & 0xFFFFFFFF),
                ("mugger carried", r32(0x904BB0), state.mugger_item_carried & 0xFFFFFFFF),
                ("thief next level", r32(0x904BAC), state.thief_item_nextlevel & 0xFFFFFFFF),
                ("mugger next level", r32(0x904BA8), state.mugger_item_nextlevel & 0xFFFFFFFF),
                ("next level", r16(0x904B52), state.level_next & 0xFFFF),
                ("next maze", r16(0x904B54), state.maze_next & 0xFFFF),
                ("treasure in", r16(0x904B80), state.level_next_treasure & 0xFFFF),
                ("potion in", r16(0x904B7E), state.level_next_potion & 0xFFFF),
                ("secret in", r16(0x904878), state.secret_possible_counter & 0xFFFF),
                ("idle", r16(0x90490C), state.idle_timer & 0xFFFF),
                ("escape", r16(0x9048C6), state.escape_timer & 0xFFFF),
                ("spawn bonus", r8(0x90405F), state.monster_spawn_probability_bonus & 0xFF),
            ]
        for index, player in enumerate(state.players):
            words += [
                (("status", index), r8(0x9049A0 + index), int(player.status)),
                (("slot", index), r16(0x9048C8 + 2 * index), player.mob_slot),
                (("health", index), r32(0x904980 + 4 * index, signed=True), player.health),
                (("score", index), r32(0x904990 + 4 * index), player.score & 0xFFFFFFFF),
                (("keys", index), r8(0x90405A + index), player.keysnum & 0xFF),
                (("potions", index), r8(0x904055 + index), player.potionsnum & 0xFF),
                (("powers", index), r16(0x9048E0 + 2 * index), player.powers & 0xFFFF),
                (("coins", index), r16(0x904B2A + 2 * index), player.coin_count & 0xFFFF),
                (("anim", index), r16(0x9049BC + 2 * index), player.anim_counter & 0xFFFF),
                (("shoot", index), r16(0x9049B4 + 2 * index), state.player_shooting[index] & 0xFFFF),
                (("stun", index), r16(0x904A54 + 2 * index), player.stundelay & 0xFFFF),
                (("bonus", index), r16(0x90490E + 2 * index), player.bonusmult & 0xFFFF),
                (("supershot", index), r8(0x905F68 + 1 * index), player.supershot & 0xFF),
                (("invuln", index), r16(0x905F40 + 2 * index), player.invuln_timer & 0xFFFF),
                (("invis", index), r16(0x905F50 + 2 * index), state.player_invis_timer[index] & 0xFFFF),
                (("repulse", index), r16(0x905F38 + 2 * index), state.player_repulse_timer[index] & 0xFFFF),
                (("dizzy", index), r16(0x905F48 + 2 * index), state.player_dizzy_timer[index] & 0xFFFF),
                (("hurt", index), r16(0x905F30 + 2 * index), player.hurt_cooldown & 0xFFFF),
                (("statetimer", index), r16(0x904A26 + 2 * index), player.state_timer & 0xFFFF),
                (("magic", index), r16(0x905F58 + 2 * index), state.debounce_shift_magic[index] & 0xFFFF),
                (("fire", index), r16(0x905F60 + 2 * index), state.debounce_shift_fire[index] & 0xFFFF),
                (("character", index), r16(0x9048E8 + 2 * index), int(player.character) & 0xFFFF),
            ]
            if player.mob_slot:      # gauntpy only loads these words with the hero, as they first matter
                words += [
                    (("moved", index), r16(0x9048F0 + 2 * index), state.player_joystick[index] & 0xFFFF),
                    (("pending", index), r16(0x904AD6 + 2 * index), player.pending_damage & 0xFFFF),
                    (("cumulative", index), r16(0x904ADE + 2 * index), player.cumulative_damage & 0xFFFF),
                    (("sampletimer", index), r16(0x904AE6 + 2 * index), player.damage_sample_timer & 0xFFFF),
                    (("samplecount", index), r16(0x904AEE + 2 * index), player.damage_sample_count & 0xFFFF),
                ]
        # maze_new_level_setup's exit table (0x43A34-0x43A5A): the count at 0x904A06 and the
        # cells at exit_slot_list (0x910740), which main_exit_move walks.
        exit_count = r16(0x904A06)
        # The level tables in colour RAM's spare words, 0x910600-0x9107FF: the cyclic-wall codes,
        # the pads (not compared here), the exits and the beams. A level without cyclic walls
        # keeps the last one's codes, which a thief can read (0x9106FE, S-309).
        spare = bytes(machine.cpu.mem_read(0x910600, 0x200))
        beams = state.forcefield_segment_table
        words += [
            ("exit count", exit_count, len(state.exit_slots)),
            ("exit cells", _word_list(spare[0x140:0x140 + 2 * min(exit_count, 32)]), list(state.exit_slots)),
            ("forcefield beams 0x910780", _word_list(spare[0x180:]), beams + [0] * (64 - len(beams))),
        ]
        codes = state.cyclic_wall_assignments
        if list(spare[:256]) != codes:
            at = next(i for i in range(256) if spare[i] != codes[i] & 0xFF)
            out.append(f"cyclic-wall codes [{at}] {0x910600 + at:#x}: ROM {spare[at]:#x} PY {codes[at]:#x}")
        # A hero's words are named (name, index), joined only when one differs.
        out += [f"{name if isinstance(name, str) else '%s%d' % name}: ROM {rom} PY {python}"
                for name, rom, python in words if rom != python]
        if self.rom_sounds != self.python_sounds:
            out.append(f"sounds: ROM {[hex(s) for s in self.rom_sounds]} PY {[hex(s) for s in self.python_sounds]}")
        if mode >= 0:
            grid = ram[0x1054:0x1054 + 0xC00]
            # Only the offscreen columns are the thief's: the rest of the span is the alpha below.
            ours = state.path_direction_grid
            bad = [] if all(grid[a:b] == ours[a:b] for a, b in _GRID_RUNS) else [
                i for i in range(0xC00)
                if (0x54 + i) % 0x80 >= 84 and grid[i] != state.path_direction_grid[i]
            ]
            if bad:
                at = bad[0]
                out.append(f"route grid [{at:#x}]: ROM {grid[at]:#x} PY {state.path_direction_grid[at]:#x} ({len(bad)} bytes)")
        # The transporter routes share alpha rows 24-27's off-screen columns (0x5107A).
        for name, base, ours in (("transporter routes", 0x905C54, state.tport_route_forward),
                                 ("transporter routes back", 0x905D54, state.tport_route_reverse)):
            for index in range(1, len(ours)):
                address = base + (index // 22) * 128 + (index % 22) * 2
                if r16(address) != ours[index] & 0xFFFF:
                    out.append(f"{name} [{index}]: ROM {r16(address):#x} PY {ours[index] & 0xFFFF:#x}")
                    break
        alpha = _word_list(ram[0x1000:0x1000 + 2 * 64 * 30])
        bad = [] if alpha == state.alpha_ram else [
            i for i in range(64 * 30) if i % 64 < 42 and alpha[i] != state.alpha_ram[i]
        ]
        if bad:
            at = bad[0]
            out.append(f"alpha row {at // 64} col {at % 64}: ROM {alpha[at]:#x} PY {state.alpha_ram[at]:#x} ({len(bad)} cells)")
        colors = _words(machine, 0x910000, 0x300)
        for name, base, ours in (("alpha color", 0, state.alpha_color_ram),
                                 ("mob color", 0x100, state.mob_color_ram),
                                 ("playfield shadow color", 0x200, state.playfield_shadow_color_ram),
                                 ("playfield color", 0x280, state.playfield_color_ram)):
            if colors[base:base + len(ours)] == ours:
                continue
            bad = [i for i, word in enumerate(ours) if colors[base + i] != word & 0xFFFF]
            if bad:
                at = bad[0]
                out.append(f"{name} [{at}]: ROM {colors[base + at]:#x} PY {ours[at] & 0xFFFF:#x} ({len(bad)} words)")
        playfield = _words(machine, 0x900000, 64 * 64)
        bad = [] if playfield == state.playfield_ram else [
            i for i in range(64 * 64) if playfield[i] != state.playfield_ram[i]
        ]
        if bad:
            at = bad[0]
            out.append(f"playfield [{at:#x}]: ROM {playfield[at]:#x} PY {state.playfield_ram[at]:#x} ({len(bad)} words)")
        if mode >= 0 and self.frame >= _RAM_FROM and state.level_players_active > 0:
            self.ram_compared = True
        # The depth chain's band entry points (priority_bucket_heads, 0x905F80), which pick the stretch
        # of the chain the monster walk covers (0x49076); gauntpy's are one ROM entry in from 2.
        slips = struct.unpack_from(">64H", ram, 0x1F80)
        if self.ram_compared and list(slips) != [head & 0xFFFF for head in state.mobs.slip_heads]:
            band = next(b for b in range(64) if slips[b] != state.mobs.slip_heads[b] & 0xFFFF)
            out.append(f"slip head [{band}] {0x905F80 + 2 * band:#x}: ROM {slips[band]:#x} "
                       f"PY {state.mobs.slip_heads[band] & 0xFFFF:#x}")
        # The managed slots' depth keys (0x904940), but the words other variables share: key 0 is the
        # last popup timer, and keys 30 and 31 are the effect counters.
        keys = struct.unpack_from(">30H", ram, 0x940)
        if self.ram_compared:
            out += [f"depth key of slot {slot:#x}: ROM {keys[slot]:#x} PY {state.mobs.depth_key[slot] & 0xFFFF:#x}"
                    for slot in range(1, 30) if keys[slot] != state.mobs.depth_key[slot] & 0xFFFF]
        # mob_depth_list_head (0x9049DE), the chain's tail.
        if self.ram_compared and r16(0x9049DE) != state.mobs.depth_list_tail & 0xFFFF:
            out.append(f"chain tail 0x9049de: ROM {r16(0x9049DE):#x} PY {state.mobs.depth_list_tail:#x}")
        if self.ram_compared:
            out += _ram_differences(ram, state)
            out += _unlike_differences(machine, ram, state)
            # Three ROM pointers gauntpy keeps as an index or derives from its maze.
            floorpattern = getattr(state.maze, "floorpattern", None)
            motion = 0x5AC2E if state.title_logo_full_program else 0x5AC4E
            pointers = [
                ("logo_anim_ptr", 0x904A20, 0x5AC20 + 2 * state.logo_color_index),
                ("logo_scroll_ptr", 0x904A10, motion + 4 * state.logo_motion_index),
            ]
            if floorpattern is not None:
                pointers.append(("ptr_exit_openclose_anim", 0x90489C, 0x5B81C + 0x40 * (int(floorpattern) & 0x0F)))
            out += [f"ram {name} {address:#x}: ROM {r32(address):#x} PY {value & 0xFFFFFFFF:#x}"
                    for name, address, value in pointers if r32(address) != value & 0xFFFFFFFF]
        return out


def script(rng: random.Random, frames: int, play: bool):
    """Raw input per frame, and on which frame a coin drops."""
    held = _IDLE
    until = 0
    for frame in range(1, frames + 1):
        if not play or frame < 60:
            yield frame, _IDLE, frame == 20 and play
            continue
        if frame < 64:
            yield frame, _IDLE & ~1, False      # Magic, which starts the hero
            continue
        if frame >= until:
            until = frame + rng.randint(5, 80)
            held = rng.choice(_STICK)
            if rng.random() < 0.5:
                held &= ~2                      # hold Fire too
            if rng.random() < 0.1:
                held &= ~1                      # Magic
        yield frame, held, False


# The object types each goal but "monster" walks to; Pilot._goal_kinds adds that one.
_GOAL_KINDS = {
    "exit": frozenset(int(kind) for kind in _EXITS),
    "item": frozenset(range(0x2E, 0x3F)),
    "key": frozenset({int(MazeObjIds.KEY)}),
    "door": frozenset({int(MazeObjIds.DOOR_HORIZ), int(MazeObjIds.DOOR_VERT)}),
    "wall": frozenset({int(MazeObjIds.WALL_MOVABLE)}),
    "tport": frozenset({int(MazeObjIds.TRANSPORTER)}),
    "potion": frozenset(int(kind) for kind in _POTIONS),
    "secret": frozenset({int(MazeObjIds.WALL_SECRET)}),
    "it": frozenset({int(MazeObjIds.MONST_IT)}),
}


def _step(cell: int, step: int) -> int:
    """The cell one step away: a row wraps in itself, and rows wrap top to bottom."""
    row, column = cell >> 5, cell & 0x1F
    if step in (-1, 1):
        return row << 5 | ((column + step) & 0x1F)
    return ((row + step // 32) & 0x1F) << 5 | column


# Each cell's neighbours a walk may enter, in _STEPS order, with the stick for each: row 0 is the
# low slots, which no walk enters.
_NEIGHBOURS = tuple(
    tuple((next_cell, stick) for next_cell, stick in ((_step(cell, step), stick) for step, stick in _STEPS)
          if next_cell >= 0x20)
    for cell in range(1024)
)


def _towards(state, start: int, wanted: set[int], through: frozenset[int] = frozenset()) -> int:
    """The stick that starts the shortest walk from a cell to one of the wanted cells, or idle.

    Doors and movable walls block the walk, except the object types in ``through``: doors, for a
    hero whose key opens them on the way.
    """
    links, pictures = state.mobs.link, state.mobs.picture
    seen = {start: _IDLE}
    queue = deque([start])
    pop, push = queue.popleft, queue.append
    while queue:
        cell = pop()
        if cell in wanted:
            return seen[cell]
        first = seen[cell]
        for next_cell, stick in _NEIGHBOURS[cell]:
            if next_cell in seen:
                continue
            kind = (links[next_cell] >> 10) & 0x3F
            blocked = (pictures[next_cell] & 0x8000 or kind in _CLOSED) and kind not in through
            if blocked and next_cell not in wanted:
                continue
            seen[next_cell] = stick if cell == start else first
            push(next_cell)
    return _IDLE


def _aligned(state, cell: int, stick: int) -> int:
    """The stick, with the sideways press that lines a hero up with its cell before it turns.

    A hero is a cell wide but moves by pixels, so one a few pixels off its cell catches the
    wall beside the opening it is heading for. Pressing the diagonal slides it along the wall
    until it is square with the opening.
    """
    h_offset = ((state.mobs.hpos[cell] >> 7) + 4) & 0xF            # square at (column << 11) - 0x200 (0x50984)
    v_offset = (state.mobs.vpos[cell] >> 7) & 0xF
    if stick in (0xFF7F, 0xFFBF) and h_offset:
        return stick & (0xFFDF if h_offset < 8 else 0xFFEF)    # left or right
    if stick in (0xFFDF, 0xFFEF) and v_offset:
        return stick & (0xFFBF if v_offset < 8 else 0xFF7F)    # V grows up the screen: down or up
    return stick


class Pilot:
    """Heroes who join, stay fed, and walk to exits, items and monsters.

    It reads only gauntpy's state, which equals the ROM's until the run stops, and the same
    input goes to both sides. With ``coins`` each hero has only that many per game, so heroes
    die, work the initials editor when they qualify, and come back from attract for another game.
    """

    def __init__(self, rng: random.Random, heroes: int, coins: int | None = None,
                 dragon: bool = False, secret: bool = False, stall: bool = False, powers: bool = False,
                 deep: bool = True, walls: bool = False, thief: bool = False, potions: bool = False,
                 shoot: bool = False, tricks: bool = False, hoard: bool = False, shove: bool = False,
                 rooms: bool = False, edges: bool = False, seam: bool = False, lose: bool = False,
                 it: bool = False) -> None:
        self.rng = rng
        self.heroes = heroes
        self.coins = coins
        self.dragon = dragon          # warp only to dragon mazes, and hunt it
        self.secret = secret          # win each ordinary level past 6's secret room
        self.secret_level = -1
        self.room_time = rng.randint(300, 1500)
        self.stall = stall            # let each level time out, so its walls become exits
        self.stall_level = -1
        self.powers = powers          # heroes carry several permanent powers
        self.powers_level = -1
        self.deep = deep              # send each exit somewhere deep
        self.walls = walls            # visit mazes with movable walls, and push them
        self.thief = thief            # deep transporter mazes: chase and shoot the thief, use the pads
        # A thief-mode hero lets go of the stick for half its transports, so the ROM picks the side
        # of the pad (0x506C4-0x506E8). A stream of its own leaves the pilot's other choices alone.
        self.release_rng = random.Random(rng.random()) if thief else rng
        self.released: list[bool | None] = [None] * 4
        self.trick_level = -1         # the level whose heroes were last given Transportability
        # Collect potions and drink them beside monsters and the dragon; let health run low before
        # feeding, so the spoken warnings play; carry permanent powers for "all your powers".
        self.potions = potions
        # Shoot what a hero would otherwise pick up or push: treasure, food, potions, keys, powers,
        # movable walls, and the dragon (resolve_shot_hit's arms by object type, 0x4B338).
        self.shoot = shoot
        # Every level a trick maze with its trick live (the countdown run out, 0x43930): collect and
        # shoot items by turns, shoot walls and monsters, and win a trick into a secret room.
        self.tricks = tricks
        # Pockets a key or a potion short of the twelve they hold, so pickups meet a full or
        # nearly full inventory (0x51530-0x515FA); and movable walls shoved into an exit or a
        # transporter (door_traverse_*, 0x4283A-0x4285E).
        self.hoard = hoard
        self.hoard_level = -1
        self.shove = shove
        self.shove_stick = [_IDLE] * 4
        # Win a secret room each level, as --secret does, and play its task: on arrival the task
        # becomes one no flight had reached (0x56 in maze 115, 0x5A or 0x5D in maze 116).
        self.rooms = rooms
        if rooms:
            self.secret = True
            self.room_time = 10_000           # stay until the room's own time runs out
        self.room_level = -1
        # Hits that leave too little health (0x49A04, 0x4A864, 0x4AAAE, 0x4E244): now and then a
        # hero among monsters, forcefields or the thief is left a few points and not fed for a
        # while. With coins, attract also gets button presses from every stick, and the games
        # counter starts at 2,000, so the first game to end asks for the high-score reset.
        self.edges = edges
        # With --thief: deep levels, whose mazes wrap, and a hero the thief chases walks up over the
        # row seam and stands beyond it (_seam_move), logging where the thief goes.
        self.seam = seam
        if seam:
            self.thief = True
        self.climbing = [0] * 4
        self.crossed = [0] * 4
        # Once every hero is in play after frame 3,000, hero 2 is left with no position, as a
        # transport onto the thief's cell leaves a hero (ISSUES S-253), and nobody is walked out
        # by force any more, so the game has to free it.
        self.lose = lose
        self.lost_at = 0
        # Mazes with two or more IT monsters, and heroes who walk into them without firing (a shot
        # only phases IT out, 0x4BC48): a second tag lands while a hero holds IT (0x49690), now and
        # then on the holder itself (0x4587A).
        self.it = it
        self.it_level = -1
        self.frail_until = [0] * 4
        self.games_set = False
        self.room_shots_level = -1
        self.room_keys_level = -1
        self.backing = [False] * 4    # stepping back over an initial
        self.paid = [0] * 4
        self.goal = ["exit"] * 4
        self.until = [0] * 4
        self.jitter = [0] * 4
        self.stick = [_IDLE] * 4
        self.last_cell = [0] * 4
        self.still = [0] * 4
        self.fed = [0] * 4
        self.selecting = [0] * 4      # the frame each hero entered character select, or 0
        self.loiter = [False] * 4     # --edges: this hero leaves character select to time out
        self.level = 0
        self.arrived = 0
        self.target = (0, 0)
        self.patience = 3000

    def _targets(self, state, goal: str) -> set[int]:
        kinds = self._goal_kinds(state, goal)
        links, pictures = state.mobs.link, state.mobs.picture
        cells = {cell for cell in compress(range(0x20, 1024), pictures[0x20:]) if (links[cell] >> 10) & 0x3F in kinds}
        if goal == "thief" and state.thief_mob_slot >= 0x20:
            cells.add(state.thief_mob_slot)
        return cells

    def _goal_kinds(self, state, goal: str) -> frozenset[int]:
        """The object types a goal walks to."""
        if goal == "monster":
            kinds = {int(kind) for kind in MONSTERS} | set(_GENERATORS)
            if self.dragon or (self.tricks and state.secret_trick_id == 9):
                kinds.add(int(MazeObjIds.MONST_DRAGON))
            return frozenset(kinds)
        return _GOAL_KINDS.get(goal, frozenset())

    def _seam_move(self, frame: int, state, index: int) -> int | None:
        """Lead the thief's victim up over the row seam, and stand beyond it; None to steer as usual.

        A hero going up from row 1 keeps its record there while it crosses row 0, which is the
        low slots, and it migrates straight to row 31 (0x424EC). The trail on row 1 then points
        up, at a cell in row 0, and this is how to see what the thief does with it.
        """
        cell = state.players[index].mob_slot
        if self.crossed[index]:
            since = frame - self.crossed[index]
            if since % 60 == 0 and since <= 1800:
                print(f"seam: frame {frame}: hero {index} at {cell:#x}; thief at {state.thief_current_pos:#x} "
                      f"heading for {state.thief_next_pos:#x}, mode {state.thief_mode:#x}", flush=True)
            return _IDLE
        chased = (state.thief_mob_slot >= 0x20 and state.thief_mode & 1 and state.thief_victim == index)
        if not chased and not self.climbing[index]:
            return None
        row = cell >> 5
        if self.climbing[index] and row >= 28:
            self.crossed[index] = frame
            print(f"seam: frame {frame}: hero {index} crossed the row seam to {cell:#x}; thief at "
                  f"{state.thief_current_pos:#x}", flush=True)
            return _IDLE
        if self.climbing[index] and frame - self.climbing[index] > 300:
            self.climbing[index] = 0                            # blocked: look for another way up
        if (cell >> 5) == 1 and not state.mobs.picture[(31 << 5) | (cell & 0x1F)]:
            self.climbing[index] = self.climbing[index] or frame
        if self.climbing[index]:
            return _aligned(state, cell, 0xFF7F)                # up
        gates = {(1 << 5) | column for column in range(32)
                 if not any(state.mobs.picture[(row << 5) | column] for row in (1, 30, 31))}
        stick = _towards(state, cell, gates)
        return None if stick == _IDLE else _aligned(state, cell, stick)

    def _hero(self, frame: int, state, index: int) -> int:
        rng, player = self.rng, state.players[index]
        cell = player.mob_slot
        if not player.active or cell < 0x20:
            if self.edges and state.two_player_mode == 0 and frame < _FREE_PLAY_WAIT:
                # Free play starts on any press, and never returns to attract, so --edges holds
                # the heroes back a while: its attract presses then reach the title, the demo and
                # the legend's pages, and one of them starts the game (0x44646-0x448CE).
                return _IDLE
            return _IDLE & ~1 if frame % 20 < 4 else _IDLE      # Magic starts a hero
        if self.seam and state.wrap_v:
            move = self._seam_move(frame, state, index)
            if move is not None:
                return move
        if self.thief:
            if state.player_tport_phase[index] < 0:
                self.released[index] = None
            else:
                if self.released[index] is None:
                    self.released[index] = self.release_rng.random() < 0.5
                if self.released[index]:
                    return _IDLE
        if frame >= self.until[index]:
            self.until[index] = frame + rng.randint(120, 600)
            # A hero with a key looks for a door, and one without looks for a key.
            lock = "door" if player.keysnum else "key"
            # Hunting the dragon means mostly fighting.
            weights = (2, 1, 8, 1, 0) if self.dragon else (2, 1, 1, 1, 8) if self.walls else (5, 2, 1, 4, 1)
            goals = ["exit", "item", "monster", lock, "wall"]
            if self.thief:
                # Chase a thief that is about, and otherwise lay transports on the trail it follows.
                about = state.thief_mob_slot >= 0x20
                goals, weights = goals + ["thief", "tport"], (1, 1, 1, 1, 0, 8 if about else 0, 1 if about else 6)
            elif self.shoot:
                goals, weights = goals, (1, 6, 2, 1, 4)
            elif self.rooms and state.mazenum_current >= 0x73:
                # The room's task: pads for 0x56, its treasure and potions for 0x5A and 0x5D.
                task = state.secret_trick_id
                # Maze 115's pads lie behind doors and secret walls: the heroes carry keys through the doors
                # and shoot the secret walls open.
                goals, weights = (goals + ["tport", "secret"],
                                  (0, 1, 1, 0, 0, 8, 4) if task == 0x56 else (0, 8, 1, 0, 0, 0, 0))
            elif self.tricks:
                trick = state.secret_trick_id
                if trick == 4:
                    goals, weights = goals + ["corner"], (1, 1, 1, 1, 0, 8)       # squeeze into a secret wall
                elif trick == 5:
                    goals, weights = goals, (1, 8, 2, 1, 0)                     # shoot the food and treasure
                elif trick == 9:
                    goals, weights = goals, (1, 1, 8, 1, 0)                     # fight the dragon
                elif trick == 12:
                    goals, weights = goals + ["potion"], (1, 1, 1, 1, 0, 8)     # pick up potions
                else:
                    goals, weights = goals, (1, 5, 3, 1, 2)
            elif self.it:
                goals, weights = goals + ["it"], (1, 1, 0, 1, 0, 10)
            elif self.shove:
                goals, weights = goals + ["shove"], (1, 1, 1, 1, 1, 8)
            elif self.hoard:
                goals, weights = goals, (1, 8, 2, 2, 0)
            elif self.potions:
                # A hero short of potions looks for them, and otherwise looks for a fight.
                goals, weights = goals + ["potion"], (1, 1, 6, 1, 0, 6 if player.potionsnum < 3 else 1)
            self.goal[index] = rng.choices(goals, weights)[0]
        self.still[index] = self.still[index] + 1 if cell == self.last_cell[index] else 0
        self.last_cell[index] = cell
        if self.still[index] > 40:                              # stuck on a corner
            self.still[index] = 0
            self.jitter[index] = frame + rng.randint(5, 30)
            self.stick[index] = rng.choice(_STICK)
        if self.goal[index] == "corner":
            corners = self._corners(state)
            if cell in corners:
                return corners[cell]                            # press into the corner
        if self.goal[index] == "shove":
            pushes = self._shoves(state)
            if cell in pushes:
                # Lean on the wall, firing down the line to clear what stands before the exit.
                return pushes[cell] & ~2 if frame % 16 < 10 else pushes[cell]
        if frame >= self.jitter[index]:
            wanted = (set(self._shoves(state)) if self.goal[index] == "shove"
                      else set(self._corners(state)) if self.goal[index] == "corner"
                      else self._targets(state, self.goal[index]))
            through = _DOORS if (self.rooms or self.it) and player.keysnum else frozenset()
            self.stick[index] = _towards(state, cell, wanted, through)
            if self.rooms:
                self.stick[index] = _aligned(state, cell, self.stick[index])
            if self.stick[index] == _IDLE:
                self.stick[index] = rng.choice(_STICK)
        word = self.stick[index]
        firing = ("monster", "thief", "item", "wall") if self.shoot else ("monster", "thief")
        if self.tricks:
            # Shoot items for half of each second-long spell, and collect them for the other half;
            # on trick 5, "watch what you shoot", shoot them always.
            shoot_items = frame % 128 < 64 or state.secret_trick_id == 5
            firing = ("monster", "thief", "wall") + (("item",) if shoot_items else ())
        if self.rooms and state.mazenum_current >= 0x73:
            firing = ("monster", "item") if state.secret_trick_id == 0x5A else ("monster", "secret")
        if self.goal[index] in firing and frame % 16 < 10:
            word &= ~2                                          # Fire
        if self.potions:
            if player.potionsnum and frame % 24 < 2 and self._beset(state, cell):
                word &= ~1                                      # Magic, a fresh press each time
        elif rng.random() < 0.002:
            word &= ~1                                          # Magic
        return word

    @staticmethod
    def _corners(state) -> dict[int, int]:
        """Floor cells in a wall corner whose diagonal cell is a secret wall, with the diagonal stick.

        A hero with Transportability pressing into such a corner is carried onto the secret wall,
        which trick 4 counts as its win (0x507B8-0x507D4).
        """
        mobs = state.mobs
        out = {}
        sticks = {(-1, -1): 0xFFDF & 0xFF7F, (1, -1): 0xFFEF & 0xFF7F, (-1, 1): 0xFFDF & 0xFFBF,
                  (1, 1): 0xFFEF & 0xFFBF}
        for cell in range(0x20, 1024):
            if mobs.picture[cell]:
                continue
            row, column = cell >> 5, cell & 0x1F
            for (dc, dr), stick in sticks.items():
                side = (row << 5) | ((column + dc) & 0x1F)
                vertical = (((row + dr) & 0x1F) << 5) | column
                diagonal = (((row + dr) & 0x1F) << 5) | ((column + dc) & 0x1F)
                if (diagonal >= 0x20 and mobs.obj_type(diagonal) == MazeObjIds.WALL_SECRET
                        and mobs.picture[side] & 0x8000 and mobs.picture[vertical] & 0x8000):
                    out[cell] = stick
        return out

    @staticmethod
    def _shoves(state) -> dict[int, int]:
        """Push cells for movable walls with an exit or transporter beyond them, short of any wall or door.

        Each maps to the stick that pushes from it: the hero stands on the far side of the wall.
        """
        mobs = state.mobs
        ends = {int(MazeObjIds.EXIT), int(MazeObjIds.EXITTO6), int(MazeObjIds.TRANSPORTER)}
        out = {}
        for wall in range(0x20, 1024):
            if mobs.obj_type(wall) != MazeObjIds.WALL_MOVABLE:
                continue
            for step, stick in _STEPS:
                def ahead(cell, k=1):
                    row, column = cell >> 5, cell & 0x1F
                    if step in (-1, 1):
                        return (row << 5) | ((column + step * k) & 0x1F)
                    return (((row + (step // 32) * k) & 0x1F) << 5) | column
                for k in range(1, 32):
                    beyond = ahead(wall, k)
                    if beyond < 0x20:
                        break
                    if mobs.obj_type(beyond) in ends:
                        push = ahead(wall, -1)
                        if push >= 0x20 and not mobs.picture[push]:
                            out[push] = stick
                        break
                    if mobs.picture[beyond] & 0x8000 or mobs.obj_type(beyond) in _CLOSED:
                        break                                   # items and monsters can be cleared
        return out

    @staticmethod
    def _beset(state, cell: int) -> bool:
        """A monster, generator or dragon within three cells of a hero's cell."""
        row, col = cell >> 5, cell & 0x1F
        mobs = state.mobs
        for d_row in range(-3, 4):
            for d_col in range(-3, 4):
                near = (((row + d_row) & 0x1F) << 5) | ((col + d_col) & 0x1F)
                if near >= 0x20 and mobs.picture[near]:
                    kind = mobs.obj_type(near)
                    if kind in MONSTERS or kind in _GENERATORS or kind == MazeObjIds.MONST_DRAGON:
                        return True
        return False

    def warp(self, lockstep: Lockstep, frame: int) -> None:
        """Send the party somewhere deep from each ordinary level, after a while if need be."""
        state = lockstep.state
        if state.levelnum_current != self.level:
            self.level = state.levelnum_current
            self.arrived = frame
            self.climbing, self.crossed = [0] * 4, [0] * 4
            if self.dragon:
                self.target = (self.rng.randint(7, 400), self.rng.choice(_DRAGON_MAZES))
            elif self.walls:
                self.target = (self.rng.randint(7, 400), self.rng.choice(_WALL_MAZES))
            elif self.it:
                self.target = (self.rng.randint(7, 400), self.rng.choice(_IT_PAIR_MAZES))
            elif self.edges:
                pick = self.rng.random()
                mazes = _IT_MAZES if pick < 0.4 else _FORCEFIELD_MAZES if pick < 0.8 else _DRAGON_MAZES
                self.target = (self.rng.randint(64, 400), self.rng.choice(mazes))
            elif self.shove or self.hoard:
                self.target = (self.rng.randint(7, 400), self.rng.choice(_SHOVE_MAZES) if self.shove
                               else self.rng.randint(5, 0x65))
            elif self.tricks:
                # Mostly the tricks whose arms no flight has reached yet.
                trick = (self.rng.choice((4, 5, 8, 9, 12, 13)) if self.rng.random() < 0.7
                         else self.rng.randint(1, 17))
                self.target = (self.rng.randint(12, 400), self.rng.choice(_TRICK_MAZES[trick]))
            elif self.shoot:
                # Movable walls to shoot on half the levels, and a dragon on some of the rest.
                pick = self.rng.random()
                maze = (self.rng.choice(_WALL_MAZES) if pick < 0.5 else self.rng.choice(_DRAGON_MAZES) if pick < 0.67
                        else self.rng.randint(5, 0x65))
                self.target = (self.rng.randint(7, 400), maze)
            elif self.potions:
                # Half the levels have a dragon to stun with a potion (0x470D2-0x47128).
                maze = self.rng.choice(_DRAGON_MAZES) if self.rng.random() < 0.5 else self.rng.randint(5, 0x65)
                self.target = (self.rng.randint(7, 400), maze)
            elif self.thief:
                # From level 64 every level rolls a thief (0x4E480-0x4E494: level >> 3 against getrandom(8)).
                # Half the levels go to a transportability trick's maze instead.
                mazes = _TRICK_TPORT_MAZES if self.release_rng.random() < 0.5 else _TPORT_MAZES
                self.target = (self.rng.randint(104 if self.seam else 64, 400), self.rng.choice(mazes))
            else:
                self.target = (self.rng.randint(7, 400), self.rng.randint(5, 0x65))
        if (self.rooms and self.room_level != self.level and state.mazenum_current in (0x73, 0x74)
                and 0x50 <= state.secret_trick_id <= 0x5D):
            lockstep.set_task(0x56 if state.mazenum_current == 0x73 else self.rng.choice((0x5A, 0x5D)))
            self.room_level = self.level
        if (self.rooms and self.room_shots_level != self.level and state.secret_trick_id == 0x5A
                and any(p.mob_slot >= 0x20 and p.status == PlayerStatus.ALIVE_HERE for p in state.players)):
            # Treasure counts toward the task only when a supershot takes it (0x4B81E-0x4B83A). Entering
            # the room stashed and zeroed the heroes' charges, so they come once the heroes are in.
            for player in state.players:
                if player.mob_slot >= 0x20 and player.status == PlayerStatus.ALIVE_HERE:
                    lockstep.give_supershots(player.index, 40)
            self.room_shots_level = self.level
        if (self.rooms and self.room_keys_level != self.level and state.secret_trick_id == 0x56
                and any(p.mob_slot >= 0x20 and p.status == PlayerStatus.ALIVE_HERE for p in state.players)):
            # Keys for maze 115's doors, once the heroes are in: entering the room stashed the winner's.
            for player in state.players:
                if player.mob_slot >= 0x20 and player.status == PlayerStatus.ALIVE_HERE:
                    lockstep.give_keys(player.index, 6)
            self.room_keys_level = self.level
        if (self.lose and not self.lost_at and frame > 3000 and state.levelnum_current > 1
                and all(p.status == PlayerStatus.ALIVE_HERE and p.mob_slot >= 0x20
                        for p in state.players[:self.heroes])):
            lockstep.lose_hero(min(1, self.heroes - 1))
            self.lost_at = frame
            self.patience = 10 ** 9
            print(f"lose: frame {frame}: hero {min(1, self.heroes - 1) + 1} left with no position at "
                  f"{state.players[min(1, self.heroes - 1)].mob_slot:#x}, level {state.levelnum_current}", flush=True)
        if self.edges and not self.games_set:
            lockstep.set_games(2000)
            self.games_set = True
        if (self.edges and state.two_player_mode == 0 and frame - self.arrived > 200 and state.dialog_timer > 0
                and state.level_players_active == 1 and self.rng.random() < 1 / 40):
            # In free play: the last hero dying while a message box is up cuts the box short
            # (0x46B30-0x46B48).
            last = [p.index for p in state.players if p.status == PlayerStatus.ALIVE_HERE and p.mob_slot >= 0x20]
            if last and frame >= self.frail_until[last[0]]:
                lockstep.set_health(last[0], 1)
                self.frail_until[last[0]] = frame + 300
        if self.edges and frame - self.arrived > 200 and self.rng.random() < 1 / 400:
            here_now = [p.index for p in state.players if p.status == PlayerStatus.ALIVE_HERE and p.mob_slot >= 0x20]
            if here_now:
                index = self.rng.choice(here_now)
                if frame >= self.frail_until[index]:
                    lockstep.set_health(index, self.rng.randint(1, 9))
                    if self.rng.random() < 0.3:
                        lockstep.give_timer(index, 0x905F40, 300)  # invulnerability drains what is left
                    self.frail_until[index] = frame + 300
        if self.secret and state.mazenum_current >= 0x73 and 0 <= state.secret_player < 4:
            # A secret room's winner walks out once it has had a while at the task.
            winner = state.players[state.secret_player]
            if (frame - self.arrived > self.room_time and winner.mob_slot >= 0x20
                    and winner.status == PlayerStatus.ALIVE_HERE and state.player_tport_phase[winner.index] < 0):
                lockstep.force_exit(winner.index)
                self.room_time = 10_000 if self.rooms else self.rng.randint(300, 1500)
        if state.mazenum_current >= 0x68:
            return
        here = [p.index for p in state.players if p.status == PlayerStatus.ALIVE_HERE and p.mob_slot >= 0x20]
        if self.it and self.it_level != self.level and here:
            # Most of these mazes' IT monsters wait behind doors: keys to open the way.
            for index in here:
                lockstep.give_keys(index, 6)
            self.it_level = self.level
        if self.hoard and self.hoard_level != self.level and here:
            for index in here:
                keys = self.rng.randint(1, 10)
                lockstep.give_keys(index, keys)
                lockstep.give_potions(index, 11 - keys)
                if state.players[index].character == 2:
                    # The Wizard's Repulse, so VBLANK cycles its power palette (0x404E4): 608 frames,
                    # its entry in the pickup's table at 0x5B72C.
                    lockstep.give_timer(index, 0x905F38, 608)
            self.hoard_level = self.level
        if self.tricks and self.trick_level != self.level and here and state.secret_trick_id == 5:
            # "Watch what you shoot" counts invulnerable food only a supershot breaks (0x4B840-0x4B85C).
            for index in here:
                lockstep.give_supershots(index, 40)
            self.trick_level = self.level
        if self.tricks and self.trick_level != self.level and here and state.secret_trick_id == 8:
            # "Don't use invulnerability": give it, so the trick's hooks see it used (0x49892, 0x4B306).
            for index in here:
                lockstep.give_timer(index, 0x905F40, 900)
            self.trick_level = self.level
        if (self.powers or self.potions) and self.powers_level != self.level and here:
            for index in here:
                # One power now and then, for the low-health warning's single-power arm (0x4884A).
                count = self.rng.randint(1 if self.potions else 2, 4)
                lockstep.give_powers(index, sum(self.rng.sample(_PERMANENT_POWERS, count)))
                if self.potions and state.mazenum_current in _DRAGON_MAZES:
                    # Potions in a row beside the dragon stun it, wake it, and stun it again.
                    lockstep.give_potions(index, 3)
            self.powers_level = self.level
        if ((self.thief or self.tricks) and self.trick_level != self.level and here
                and 1 <= state.secret_trick_id <= 4):
            for index in here:
                lockstep.give_powers(index, 0x0800)             # Transportability, for the trick
            self.trick_level = self.level
        if self.stall and self.stall_level != self.level and here and frame - self.arrived > 300:
            lockstep.force_stall()
            self.stall_level = self.level
        if not self.deep:
            return
        if self.secret and self.secret_level != self.level and state.levelnum_current >= 6 and here:
            lockstep.force_secret(here[0])
            self.secret_level = self.level
        # Each hero's exit computes the next level again, so this holds to the last one.
        if any(player.status == PlayerStatus.EXITING for player in state.players):
            lockstep.aim(*self.target)
            if self.tricks or (self.thief and self.target[1] in _TRICK_TPORT_MAZES):
                lockstep.ready_trick()
            if self.tricks and state.secret_trick_id and state.secret_trick_id < 0x50:
                # The exit has judged the trick. secret_check would reload the countdown at the level's
                # end (0x4874A) and keep the next maze's trick off; with none live it returns (0x48708).
                lockstep.set_task(0)
        elif frame - self.arrived > self.patience:
            for player in state.players:
                if player.active and player.mob_slot >= 0x20 and state.player_tport_phase[player.index] < 0:
                    lockstep.force_exit(player.index)
            lockstep.aim(*self.target)
            if self.tricks or (self.thief and self.target[1] in _TRICK_TPORT_MAZES):
                lockstep.ready_trick()

    def _initials(self, frame: int, player) -> int:
        """A press now and then, and a push of the stick between them.

        Past the first initial a hero sometimes changes its mind: it pushes down to the
        backspace glyph, below the space under 'A' (0x55440), and presses to step back.
        """
        index, cursor = player.index, player.initials_cursor
        if self.backing[index]:
            if not 0 < cursor < 3:
                self.backing[index] = False
            elif player.initials[cursor] == 0x08:
                if frame % 8 < 2:
                    self.backing[index] = False
                    return _IDLE & ~2
                return _IDLE
            else:
                return 0xFFDF if frame % 2 else _IDLE         # a tap down at a time
        beat = frame % 48
        if beat == 0 and 0 < cursor < 3 and self.rng.random() < 0.25:
            self.backing[index] = True
        if beat < 3:
            return self.rng.choice((_IDLE & ~1, _IDLE & ~2))
        if 12 <= beat < 12 + self.rng.randint(1, 20):
            return self.rng.choice((0xFFDF, 0xFFEF))
        return _IDLE

    def inputs(self, frame: int, state) -> tuple[tuple[int, int, int, int], list[int]]:
        coins = []
        raw = [_IDLE] * 4
        # Coins again once attract has run a while; --edges lets it cycle its screens first.
        if self.coins is not None and state.game_mode < 0 and frame % (4000 if self.edges else 400) == 0:
            self.paid = [0] * 4
        for index in range(self.heroes):
            player = state.players[index]
            # Settings that want several coins before a start hold a hero in character select:
            # one held there for two seconds gets another coin.
            if player.status == PlayerStatus.SELECTING:
                if not self.selecting[index] and self.edges and state.two_player_mode == 0:
                    # In free play, now and then a hero leaves character select alone until it
                    # times out, and the game starts all the same (0x448A4-0x448CE).
                    self.loiter[index] = self.rng.random() < 0.3
                self.selecting[index] = self.selecting[index] or frame
            else:
                self.selecting[index] = 0
                self.loiter[index] = False
            stuck = bool(self.selecting[index]) and frame - self.selecting[index] > 120 and not self.loiter[index]
            if (
                frame >= 20 + 10 * index and (player.health < (150 if self.potions else 500) or stuck)
                and frame >= self.fed[index] and frame >= self.frail_until[index]
                and (self.coins is None or self.paid[index] < self.coins)
            ):
                coins.append(index)
                self.paid[index] += 1
                self.fed[index] = frame + 90
            if self.coins is not None and player.status == PlayerStatus.DYING:
                raw[index] = self._initials(frame, player)
            elif self.loiter[index]:
                raw[index] = _IDLE
            else:
                raw[index] = self._hero(frame, state, index)
        if self.edges and state.game_mode < 0:
            # Attract mode: Fire, Magic or a direction now and then on every stick, which steps
            # its screens: buttons to the scores or title, directions to the demo or the legend's
            # pages (0x445E2-0x448CE).
            for index in range(4):
                if self.rng.random() < 0.01:
                    raw[index] = self.rng.choice((_IDLE & ~2, _IDLE & ~1, _IDLE & ~3) + _STICK)
        return tuple(raw), coins


def run(
    frames: int, play: bool, seed: int, heroes: int = 0, warp: bool = False,
    coins: int | None = None, rich: bool = False, settings: int | None = None, pricing: int | None = None,
    dragon: bool = False, secret: bool = False, stall: bool = False, powers: bool = False, walls: bool = False,
    thief: bool = False, potions: bool = False, shoot: bool = False, tricks: bool = False,
    hoard: bool = False, shove: bool = False, rooms: bool = False, edges: bool = False, seam: bool = False,
    lose: bool = False, it: bool = False,
) -> tuple[int, list[str]]:
    lockstep = Lockstep(seed, settings, pricing)
    try:
        return _fly(lockstep, frames, play, seed, heroes, warp, coins, rich, dragon, secret, stall, powers, walls,
                    thief, potions, shoot, tricks, hoard, shove, rooms, edges, seam, lose, it)
    finally:
        lockstep.close()


def _fly(
    lockstep: Lockstep, frames: int, play: bool, seed: int, heroes: int, warp: bool,
    coins: int | None, rich: bool, dragon: bool = False, secret: bool = False, stall: bool = False,
    powers: bool = False, walls: bool = False, thief: bool = False, potions: bool = False, shoot: bool = False,
    tricks: bool = False, hoard: bool = False, shove: bool = False, rooms: bool = False, edges: bool = False,
    seam: bool = False, lose: bool = False, it: bool = False,
) -> tuple[int, list[str]]:
    rng = random.Random(seed)
    found = lockstep.differences()
    if found:
        return 0, found
    if heroes:
        pilot = Pilot(rng, heroes, coins, dragon, secret, stall, powers,
                      deep=(warp or dragon or secret or walls or thief or potions or shoot or tricks or hoard or shove
                            or rooms or edges or seam or lose or it),
                      walls=walls, thief=thief, potions=potions, shoot=shoot, tricks=tricks, hoard=hoard, shove=shove,
                      rooms=rooms, edges=edges, seam=seam, lose=lose, it=it)
        for frame in range(1, frames + 1):
            if rich and frame == 100:
                for index, player in enumerate(lockstep.state.players):
                    if player.active:
                        lockstep.set_score(index, 3_000_000 + index * 1000)
            raw, due = pilot.inputs(frame, lockstep.state)
            for player in due:
                lockstep.coin(player)
            lockstep.step(raw)
            found = lockstep.differences()
            if found:
                return frame, found
            if (warp or dragon or secret or stall or powers or walls or thief or potions or shoot or tricks or hoard
                    or shove or rooms or edges or seam or lose or it):
                pilot.warp(lockstep, frame)
        return frames, []
    for frame, raw, coin in script(rng, frames, play):
        if coin:
            lockstep.coin(0)
        lockstep.step((raw, _IDLE, _IDLE, _IDLE))
        found = lockstep.differences()
        if found:
            return frame, found
    return frames, []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=int, default=3000)
    parser.add_argument("--play", type=int, default=0)
    parser.add_argument("--pilot", type=int, default=0, help="this many heroes, walked to goals")
    parser.add_argument("--warp", action="store_true", help="send each exit to a random deep level")
    parser.add_argument("--coins", type=int, help="this many coins per hero per game, so heroes die")
    parser.add_argument("--rich", action="store_true", help="a score high enough for the high-score table")
    parser.add_argument("--settings", type=lambda text: int(text, 0),
                        help="operator settings word (0x904A24), as 0x6090 is by default")
    parser.add_argument("--pricing", type=lambda text: int(text, 0), help="0 is free play, 1 paid (0x9049E2)")
    parser.add_argument("--dragon", action="store_true", help="warp only to dragon mazes, and fight it")
    parser.add_argument("--secret", action="store_true", help="win the secret room on each level past 6")
    parser.add_argument("--stall", action="store_true", help="let each level time out, so its walls become exits")
    parser.add_argument("--powers", action="store_true", help="give the heroes permanent powers on each level")
    parser.add_argument("--walls", action="store_true", help="warp only to mazes with movable walls, and push them")
    parser.add_argument("--thief", action="store_true",
                        help="deep transporter mazes: chase and shoot the thief, and use the pads")
    parser.add_argument("--potions", action="store_true",
                        help="drink potions beside monsters and the dragon, and run low on health")
    parser.add_argument("--shoot", action="store_true",
                        help="shoot items, food, movable walls and the dragon as well as monsters")
    parser.add_argument("--rooms", action="store_true",
                        help="win a secret room each level and play its task: pads, treasure or potions")
    parser.add_argument("--edges", action="store_true",
                        help="heroes left a few points among IT, forcefields and thieves; attract presses")
    parser.add_argument("--seam", action="store_true",
                        help="deep thief levels: a hero the thief chases goes up over the row seam and waits")
    parser.add_argument("--lose", action="store_true",
                        help="after frame 3000, leave hero 2 with no position, as the thief can (S-253)")
    parser.add_argument("--hoard", action="store_true",
                        help="heroes hold eleven keys and potions of twelve, and go for pickups")
    parser.add_argument("--shove", action="store_true",
                        help="wall mazes: push movable walls into exits and transporters")
    parser.add_argument("--tricks", action="store_true",
                        help="each level a trick maze with its trick live, and the heroes trying it")
    parser.add_argument("--it", action="store_true",
                        help="mazes with two or more IT monsters, and heroes walking into them")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    try:
        frame, found = run(args.frames, bool(args.play), args.seed, args.pilot, args.warp, args.coins, args.rich,
                           args.settings, args.pricing, args.dragon, args.secret, args.stall, args.powers,
                           args.walls, args.thief, args.potions, args.shoot, args.tricks, args.hoard, args.shove,
                           args.rooms, args.edges, args.seam, args.lose, args.it)
    except LockUp as lockup:
        print(f"both lock up, with no differences before it: {lockup}")
        return 0
    if found:
        print(f"first difference at frame {frame}:")
        print(*found[:14], sep="\n")
        print(f"... {len(found)} in all")
        return 1
    print(f"{frame} frames, no differences")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
