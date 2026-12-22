"""Change a running game's state the same way in the ROM and in gauntpy, and compare what each does next.

    python tools/state_fuzz.py                               # sixteen flights, a change every 60 frames
    python tools/state_fuzz.py --flights 64 --first-seed 5000    # look further, on new seeds
    python tools/state_fuzz.py --replay 5003 2460 4          # one trial again: its changes and frames

A flight only meets the states its heroes play into. This one stops every so often, keeps both
sides' RAM, and from there runs trials: each makes one to a dozen changes on both sides, steps the
game on random input, compares everything ``game_run.py`` does after every frame, and puts both sides
back. A trial makes one kind of change, or several:

``field``    one to three RAM fields (``ram_map.FIELDS``) take values they held earlier in the flight
``place``    objects of any type appear, mostly near a hero
``hero``     a hero moves beside some object
``monster``  monsters move beside a hero
``record``   monsters' state, health tier and place within the cell change, and shots shift
``level``    the party leaves for any level and maze, with other operator settings, powers and counters

Each value alone is one play produces; what is new is meeting it here. Changes that would make a state
no play can hold are left out: ``_FIXED`` and ``_TYPES`` say which and why. A difference is still only a
lead, for the changes of one trial can contradict each other.

Every choice comes from the flight's seed, the frame and the trial's number, so a run repeats exactly.
Needs GEX_ROM_DIR and the ROMs ``rom_exec.py`` needs.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import pickle
import random
import struct
import sys
import traceback
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import game_run  # noqa: E402
import ram_map  # noqa: E402
import rom_exec  # noqa: E402
from game_run import MONSTERS, Lockstep, LockUp, Pilot  # noqa: E402
from jobs import default_jobs  # noqa: E402
from gauntpy.game.maze import _mirror_by_flags, maze_tile_write_at  # noqa: E402

_KINDS = ("field", "place", "hero", "monster", "record", "level", "several")
# Frames a trial runs. A level change needs its heroes' walk out and the next level's first frames.
_FRAMES = {"level": 260, "several": 40}
_FRAMES_ELSE = 20
_TRIALS = 6                 # at each stop
_EVERY = 60                 # frames of flight between stops
_FROM = 300
_FLIGHT_FRAMES = 6000
_PILOTS = ("deep", "dragon", "thief", "tricks", "edges", "shoot", "rooms", "it", "walls")

# RAM either side can write: the ports, playfield, records and game RAM, colours, scroll, the OS's scores.
_RAM = ((0x803000, 0x20), (0x900000, 0x6000), (0x910000, 0x800), (0x930000, 4), (0x100000, 0x10000))
# The hero words game_run compares outside ram_map's tables.
_FIELDS = (*ram_map.FIELDS, ("player", "stundelay", 0x904A54, 2, 2), ("player", "invuln_timer", 0x905F40, 2, 2),
           ("player", "bonusmult", 0x90490E, 2, 2), ("player", "anim_counter", 0x9049BC, 2, 2),
           ("state", "thief_anim_counter", 0x904BBC, 2, 2))
# Fields left alone, for a value from elsewhere would contradict something set up along with them.
_FIXED = {
    **dict.fromkeys(("floorpattern", "wallpattern", "floorcolor", "wallcolor", "level_flags", "level_flags_2",
                     "level_flags_3", "level_flags_4", "maze_stride", "mazenum_current"),
                    "the level's: what is on the board was built from it"),
    **dict.fromkeys(("random_wall_low_mark", "random_wall_target", "random_wall_current", "random_wall_timer",
                     "exit_open_id", "exit_close_id"), "cells of this level's walls and exits"),
    **dict.fromkeys(("tport_cycle_pos", "tport_cycle_dir", "tport_cycle_divider"), "one position in a cycle"),
    **dict.fromkeys(("dialog_timer", "ptr_dialog_pos", "dialog_box_width", "dialog_box_height",
                     "dialog_box_column", "dialog_box_row"), "one box's: the ROM clears by them, wherever they point"),
    **dict.fromkeys(("status", "character"), "a hero's record, palettes and stubs in RAM were made for it"),
    "thief_current_pos": "the cell of the thief's record",
    "game_mode": "the whole screen is one mode's",
    "player_input_raw": "each frame's input overwrites it",
}
# Types not placed. The rest cover the board's 0x01-0x3D.
_TYPES = [kind for kind in range(1, 0x40) if kind not in (
    0x0F, 0x30,             # a hero and an unused type
    0x3C,                   # the dragon is set up with its path
    0x3D,                   # a hidden potion's picture says which power it is
    0x3E, 0x3F,             # pads and hubs are listed when the level is built
)]
# The health tiers play gives each kind of monster: the palette it is placed with, and what hits leave.
_TIERS = {0x12: (2, 3, 4), 0x13: (2, 3, 4), 0x14: (6, 7, 8), 0x15: (9, 10, 11), 0x16: (9, 10, 11),
          0x17: (2, 3, 4), 0x18: (0,), 0x19: (1,), 0x1A: (11,), 0x1B: (8,)}
# Set before a level change: what the next level's set-up reads.
_LEVEL_FIELDS = {"level_next_potion", "level_next_treasure", "secret_possible_counter", "secret_possible_start",
                 "treas_mazerand_adder", "treas_mazerand_num", "thief_item_nextlevel", "mugger_item_nextlevel",
                 "powers", "keysnum", "potionsnum", "health", "secret_prev_maze", "dialog_first_encounter_flags"}
_STICKS = (0xFFFF, *game_run._STICK)


def _values(state, field) -> list:
    if field[0] == "player":
        return [getattr(player, field[1]) for player in state.players]
    value = getattr(state, field[1])
    return list(value) if isinstance(value, list) else [value]


def _put(lockstep: Lockstep, field, index: int, value: int) -> None:
    owner, name, address, size, stride = field
    if owner == "player":
        setattr(lockstep.state.players[index], name, value)
    elif isinstance(held := getattr(lockstep.state, name), list):
        held[index] = value
    else:
        setattr(lockstep.state, name, value)
    lockstep.machine.cpu.mem_write(address + index * stride, (int(value) & ((1 << 8 * size) - 1)).to_bytes(size, "big"))


def _keep(lockstep: Lockstep) -> tuple:
    cpu = lockstep.machine.cpu
    return (pickle.dumps(lockstep.state, -1), [bytes(cpu.mem_read(*span)) for span in _RAM],
            lockstep.frame, lockstep.coins, lockstep.ram_compared)


def _put_back(lockstep: Lockstep, kept: tuple) -> None:
    lockstep.state = pickle.loads(kept[0])
    for (address, _), raw in zip(_RAM, kept[1]):
        lockstep.machine.cpu.mem_write(address, raw)
    lockstep.frame, lockstep.coins, lockstep.ram_compared = kept[2:]


def _copy_board(lockstep: Lockstep) -> None:
    """The records, chain, playfield and seed as gauntpy now has them, into the ROM's RAM."""
    state, mobs = lockstep.state, lockstep.state.mobs
    for address, words in (
        (rom_exec._PICTURE, mobs.picture), (rom_exec._HPOS, mobs.hpos), (rom_exec._VPOS, mobs.vpos),
        (rom_exec._LINK, mobs.link), (rom_exec._STATE, mobs.state_link), (0x905F80, mobs.slip_heads),
        (0x904942, mobs.depth_key[1:30]), (0x9049DE, [mobs.depth_list_tail]), (0x900000, state.playfield_ram),
        (0x904BFC, [state.rng.seed]),
    ):
        lockstep.machine.cpu.mem_write(address, struct.pack(f">{len(words)}H", *(word & 0xFFFF for word in words)))


def _move(mobs, source: int, cell: int) -> None:
    """A record to another cell, as far into it as it was into its own."""
    across, down = (cell & 0x1F) - (source & 0x1F), (cell >> 5) - (source >> 5)
    hpos, vpos = mobs.hpos[source] + (across * 16 << 7), mobs.vpos[source] - (down * 16 << 7)
    mobs.move_slot(source, cell)
    mobs.hpos[cell], mobs.vpos[cell] = hpos & 0xFFFF, vpos & 0xFFFF


def _empty_near(mobs, cell: int, reach: int) -> list[int]:
    # From row 2: a hero high in a cell of row 1 would step into row 0, which play never reaches.
    return [near for near in range(0x40, 0x400)
            if not mobs.picture[near] and not mobs.link[near] >> 10
            and abs((near & 0x1F) - (cell & 0x1F)) <= reach and abs((near >> 5) - (cell >> 5)) <= reach]


class _Changes:
    """One trial's changes: each method makes one kind on both sides and says what it did."""

    def __init__(self, lockstep: Lockstep, rng: random.Random, held: dict[tuple, list[int]]) -> None:
        self.lockstep, self.rng, self.held = lockstep, rng, held
        self.state, self.mobs = lockstep.state, lockstep.state.mobs
        self.heroes = [i for i, player in enumerate(self.state.players) if player.mob_slot >= 0x20]
        self.done: list[str] = []

    def make(self, kind: str) -> None:
        kinds = self.rng.sample(("field", "place", "hero", "monster", "record"), 3) if kind == "several" else [kind]
        for each in kinds:
            getattr(self, each)()

    def _hero_cell(self) -> int:
        return self.state.players[self.rng.choice(self.heroes)].mob_slot

    def field(self) -> None:
        rng = self.rng
        for _ in range(rng.choice((1, 1, 2, 3))):
            field = rng.choice(_FIELDS)
            values, held = _values(self.state, field), self.held.get(field[:2])
            if field[1] in _FIXED or not held:
                continue
            index = rng.choice(self.heroes) if len(values) == 4 else rng.randrange(len(values))
            value = rng.choice(held)
            if value != values[index]:
                _put(self.lockstep, field, index, value)
                self.done.append(f"{field[1]}[{index}] {int(values[index]):#x} -> {int(value):#x}")

    def place(self) -> None:
        for _ in range(self.rng.choice((1, 3, 8))):
            cells = _empty_near(self.mobs, self._hero_cell(), 3 if self.rng.random() < 0.8 else 31)
            if cells:
                cell, kind = self.rng.choice(cells), self.rng.choice(_TYPES)
                maze_tile_write_at(self.state, _mirror_by_flags(self.state, cell), kind, 1)   # which mirrors it back
                self.done.append(f"type {kind:#x} at {cell:#x}")
        _copy_board(self.lockstep)

    def hero(self) -> None:
        index = self.rng.choice(self.heroes)
        player = self.state.players[index]
        objects = [cell for cell in range(0x40, 0x400)
                   if self.mobs.picture[cell] and self.mobs.link[cell] >> 10 > 2 and cell != player.mob_slot]
        cells = _empty_near(self.mobs, self.rng.choice(objects), 1) if objects else []
        if cells:
            cell = self.rng.choice(cells)
            self.done.append(f"hero {index} {player.mob_slot:#x} -> {cell:#x}")
            _move(self.mobs, player.mob_slot, cell)
            player.mob_slot = cell
            self.lockstep.machine.w16(0x9048C8 + 2 * index, cell)
            _copy_board(self.lockstep)

    def _monsters(self) -> list[int]:
        return [cell for cell in range(0x20, 0x400) if self.mobs.link[cell] >> 10 in MONSTERS]

    def monster(self) -> None:
        monsters = self._monsters()
        for source in self.rng.sample(monsters, min(len(monsters), self.rng.choice((1, 2, 5)))):
            cells = _empty_near(self.mobs, self._hero_cell(), 2)
            if cells:
                cell = self.rng.choice(cells)
                _move(self.mobs, source, cell)
                self.done.append(f"monster {source:#x} -> {cell:#x}")
        _copy_board(self.lockstep)

    def record(self) -> None:
        rng, mobs, monsters = self.rng, self.mobs, self._monsters()
        for cell in rng.sample(monsters, min(len(monsters), rng.choice((2, 6, 12)))):
            what = rng.choice(("state", "tier", "place"))
            if what == "state":
                mobs.set_state(cell, rng.randrange(64))
            elif what == "tier":
                mobs.hpos[cell] = mobs.hpos[cell] & 0xFFF0 | rng.choice(_TIERS[mobs.link[cell] >> 10])
            else:
                self._shift(cell, 7)
            self.done.append(f"{what} of {cell:#x}")
        for shot in range(1, 13):
            if mobs.picture[shot] and rng.random() < 0.6:
                self._shift(shot, 8)
                self.done.append(f"shot {shot:#x} shifted")
        _copy_board(self.lockstep)

    def _shift(self, slot: int, pixels: int) -> None:
        for words in (self.mobs.hpos, self.mobs.vpos):
            words[slot] = (words[slot] + (self.rng.randint(-pixels, pixels) << 7)) & 0xFFFF

    def level(self) -> None:
        rng, state, machine = self.rng, self.state, self.lockstep.machine
        level = rng.choice((rng.randint(1, 12), rng.randint(1, 998),
                            rng.choice((5, 6, 7, 99, 100, 255, 256, 998, 999))))
        self.lockstep.aim(level, rng.randint(1, 0x67))
        state.game_settings = rng.choice((0x6090, state.game_settings ^ 1 << rng.randrange(12),
                                          0x6000 | rng.randrange(0x1000)))
        machine.w16(0x904A24, state.game_settings)
        for field in _FIELDS:
            if field[1] in _LEVEL_FIELDS and self.held.get(field[:2]) and rng.random() < 0.5:
                indexes = self.heroes if field[0] == "player" else range(len(_values(state, field)))
                for index in indexes:
                    _put(self.lockstep, field, index, rng.choice(self.held[field[:2]]))
        for index in self.heroes:
            self.lockstep.force_exit(index)
        self.done.append(f"to level {state.level_next}, maze {state.maze_next}, settings {state.game_settings:#x}")


def _input(rng: random.Random, sticks: list[int]) -> tuple[int, int, int, int]:
    """Sticks held for a while, Fire a third of the time and Magic now and then."""
    for index in range(4):
        if rng.random() < 0.1:
            sticks[index] = rng.choice(_STICKS)
    return tuple(stick & ~(2 if rng.random() < 0.3 else 0) & ~(1 if rng.random() < 0.05 else 0) for stick in sticks)


def _trial(lockstep: Lockstep, seed: int, frame: int, trial: int, held, kinds) -> tuple[list[str], int, list[str]]:
    """What one trial changed, how many frames it ran, and the differences it ended on."""
    rng = random.Random(f"{seed}/{frame}/{trial}")
    changes = _Changes(lockstep, rng, held)
    kind = rng.choices(kinds, [1 if kind == "level" else 4 for kind in kinds])[0]
    sticks, step = [rng.choice(_STICKS) for _ in range(4)], 0
    try:
        changes.make(kind)
        for step in range(1, _FRAMES.get(kind, _FRAMES_ELSE) + 1):
            lockstep.step(_input(rng, sticks))
            found = lockstep.differences()
            if found:
                return changes.done, step, found
    except LockUp:
        return changes.done, step, []                      # both lock up, on the same walk (S-300)
    except Exception as error:                             # a fault on either side is a difference
        where = traceback.extract_tb(error.__traceback__)[-1]
        return changes.done, step, [f"{type(error).__name__}: {error} ({Path(where.filename).name}:{where.lineno})"]
    return changes.done, step, []


def fly(seed: int, frames: int = _FLIGHT_FRAMES, kinds: tuple[str, ...] = _KINDS,
        only: tuple[int, int] | None = None) -> tuple[int, int, list[str]]:
    """One flight and its trials: how many ran, their frames, and a line for each that differed.

    ``only`` is one trial's (frame, number): the flight goes straight there and runs it alone.
    """
    rng = random.Random(seed)
    pilot_kind = _PILOTS[seed % len(_PILOTS)]
    options = {pilot_kind: True, "deep": True}
    if pilot_kind == "rooms":
        options["secret"] = True
    lockstep, trials, stepped, bad = Lockstep(seed), 0, 0, []
    pilot = Pilot(random.Random(seed), rng.randint(1, 4), **options)
    held: dict[tuple, set[int]] = defaultdict(set)
    try:
        for frame in range(1, frames + 1):
            raw, due = pilot.inputs(frame, lockstep.state)
            for player in due:
                lockstep.coin(player)
            lockstep.step(raw)
            pilot.warp(lockstep, frame)
            state = lockstep.state
            if frame % 7 == 0 and state.game_mode >= 0:
                for field in _FIELDS:
                    held[field[:2]].update(_values(state, field))
            if (frame < _FROM or frame % _EVERY or state.game_mode < 0 or not state.level_players_active
                    or not any(player.mob_slot >= 0x20 for player in state.players) or only and frame != only[0]):
                continue
            found = lockstep.differences()
            if found:
                bad.append(f"seed {seed} frame {frame}, before any change: {found[:4]}")
                break
            pool, kept = {name: sorted(values, key=int) for name, values in held.items()}, _keep(lockstep)
            for trial in range(_TRIALS) if only is None else [only[1]]:
                done, steps, found = _trial(lockstep, seed, frame, trial, pool, kinds)
                trials, stepped = trials + 1, stepped + steps
                if found:
                    bad.append(f"--replay {seed} {frame} {trial}, after {steps} frames: {'; '.join(done)}\n"
                               f"    {len(found)} differences: {found[:4]}")
                    if "Error" in found[0]:
                        return trials, stepped, bad        # a faulting ROM may have written anywhere
                elif only:
                    print(f"no difference in {steps} frames after: {'; '.join(done)}")
                _put_back(lockstep, kept)
            if only:
                break
    finally:
        lockstep.close()
    return trials, stepped, bad


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--flights", type=int, default=16)
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--frames", type=int, default=_FLIGHT_FRAMES, help="frames of each flight between its trials")
    parser.add_argument("--kinds", default=",".join(_KINDS), help="the kinds of change to make")
    parser.add_argument("--replay", type=int, nargs=3, metavar=("SEED", "FRAME", "TRIAL"))
    parser.add_argument("--jobs", type=int, default=default_jobs())
    args = parser.parse_args()
    kinds = tuple(args.kinds.split(","))
    if args.replay:
        seed, frame, trial = args.replay
        results = [fly(seed, frame, kinds, (frame, trial))]
    else:
        seeds = range(args.first_seed, args.first_seed + args.flights)
        with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
            results = list(pool.map(fly, seeds, [args.frames] * len(seeds), [kinds] * len(seeds)))
    bad = [line for *_, lines in results for line in lines]
    print(*bad, sep="\n", end="\n" if bad else "")
    print(f"{sum(result[0] for result in results)} trials, {sum(result[1] for result in results)} frames after a "
          f"change, {len(bad)} with a difference")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
