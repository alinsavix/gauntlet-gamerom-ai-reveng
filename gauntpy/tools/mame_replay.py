"""Replay a lockstep flight on MAME and find where real timing parts from the harness.

    python tools/mame_replay.py --pilot 2 --warp --seed 142 --frames 3000
    python tools/mame_replay.py --pilot 2 --dragon --seed 314 --from 9000 --frames 12000

``--from N`` flies the harness alone to frame N and hands MAME its RAM there, so a replay can
start past an early overrun and reach a dragon, a secret room or whatever the steering finds.
Pass numbers then count from N.

``--snaps F,F,...`` saves MAME's screen after those frames of the flight into ``--snapdir``, as
``frame_F.png``, to see what a state looks like on the real machine. The screen after pass F is the
one MAME drew at the VBLANK before it: video memory as pass F-1 left it, scrolled by the registers
pass F-2's shadows were copied to, in the colours colour RAM holds at the end of pass F (MAME turns
the pens into colours when it saves the snapshot). The trace keeps that colour RAM as a C line.

``--dump N`` compares MAME's game RAM, alpha RAM and colour RAM with the harness's after pass N,
word by word, naming each word from ``ram_map.py`` and the other words ``game_run.py`` compares,
and says when MAME ran late before it, since then its timing reaches the seed, the generators and
the colour pulse. Without ``--follow`` that is the comparison of memory itself on the real machine.

``--follow`` takes the real machine's timing back into lockstep. A crowded pass that overruns its
video field sets frame_overflow (0x42B4E), which zeroes the generators' chance on the next pass
(0x40F96), so after the first overrun MAME draws fewer random numbers than the harness, which
never overruns. With ``--follow`` the harness and gauntpy fly MAME's input again and are told
MAME's frame_overflow after every pass; each pass gauntpy is compared with the harness, and the
harness with MAME. It stops at the flight's first warp, which the pilot decides from a state that
following has changed.

tools/game_run.py runs the ROM under Unicorn one main-loop pass per frame, with VBLANK just
before each pass, and shows gauntpy matching it. A real board can overrun a frame, and then
VBLANK lands inside a pass. This flies the same flight, then has MAME boot normally, take the
harness ROM's RAM while its loop waits for VBLANK, and play the flight's input pass by pass.
Each pass's records and seed are compared with the harness's, and the first difference is
reported with the VBLANKs MAME counted, which is what shows an overrun.

The copy leaves MAME its own stack, OS words (0x904F00 up) and sound handshake, since its
sound board is real. Needs GEX_ROM_DIR, the ROMs ``rom_exec.py`` needs, MAME (``--mame``,
``MAME_EXE``) and its ROM path (``--rompath``, ``MAME_ROMPATH``).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import game_run  # noqa: E402
import mame_paths  # noqa: E402
import ram_map  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
_LUA = Path(__file__).resolve().with_name("mame_replay.lua")
# What the replay copies into MAME: playfield, records and game words up to the stack, the
# alpha RAM with its trailing words, and color RAM, less the sound queue and handshake. Each
# range ends at its last byte, inclusive: the first ends with thief_path_direction, the high
# byte of the word the sound queue starts in, which the image carries as a lone byte.
_IMAGE = ((0x900000, 0x90404A), (0x904055, 0x9049ED), (0x9049F6, 0x904C01),
          (0x905000, 0x905FFF), (0x910000, 0x9107FF))
_TABLES = (0x902000, 0x903800, 0x902800, 0x903000, 0x904066)   # picture, link, H, V, state
# The four classes' high-score ladders, 0x32 bytes each from 0x1E past the tables' base. The
# harness keeps them at its own base (game_run._SCORE_TABLES) and MAME at the OS's, each found
# through the pointer at 0x904FFC, so the image carries them as a chunk at address 0, which the
# replay writes at MAME's pointer: an entry made before --from is then on MAME's score screen too.
_SCORES = (0x1E, 4 * 0x32)


def _image(machine) -> bytes:
    out = bytearray()
    for start, end in _IMAGE:
        start &= ~1
        length = end + 1 - start
        out += struct.pack(">II", start, length) + bytes(machine.cpu.mem_read(start, length))
    offset, length = _SCORES
    out += struct.pack(">II", 0, length) + bytes(machine.cpu.mem_read(game_run._SCORE_TABLES + offset, length))
    return bytes(out)


def _words(machine) -> list[tuple[int, bytes]]:
    return [(start & ~1, bytes(machine.cpu.mem_read(start & ~1, ((end + 1) & ~1) - (start & ~1))))
            for start, end in _IMAGE]


def _pokes(before: list[tuple[int, bytes]], after: list[tuple[int, bytes]]) -> list[tuple[int, int]]:
    """The words a warp or a score poke changed on the harness's side, to make on MAME's too."""
    out = []
    for (start, old), (_, new) in zip(before, after):
        if old == new:
            continue
        for offset in range(0, len(old), 2):
            if old[offset:offset + 2] != new[offset:offset + 2] and start + offset != 0x904916:
                out.append((start + offset, int.from_bytes(new[offset:offset + 2], "big")))
    return out


def _digest(tables: list[bytes], seed: int, overflow: int) -> bytes:
    """The records, the seed, and frame_overflow, which a real overrun sets (0x42B4E)."""
    return hashlib.blake2b(b"".join(tables) + struct.pack(">HH", seed, overflow), digest_size=16).digest()


def _rom_tables(machine) -> list[bytes]:
    return [bytes(machine.cpu.mem_read(base, 2048)) for base in _TABLES]


def fly(args, stop: int | None = None, observe=None):
    """The flight: its input per pass, and the harness ROM's digest after each pass.

    ``observe(when, frame, lockstep)``, if given, is called with "before" just ahead of each
    frame's pass, once the last pass's warps and pokes are made (the state MAME draws its screen
    from), and with "after" once the pass has run, before this pass's own warps and pokes.

    Everything up to frame ``args.start`` is flown but not recorded: the image MAME starts from is
    the harness's RAM after that pass and its warps, and the passes, pokes and digests count from it.
    ``stop`` is a frame of the whole flight.
    """
    lockstep = game_run.Lockstep(args.seed, args.settings, args.pricing)
    pilot = game_run.Pilot(random.Random(args.seed), args.pilot, args.coins, args.dragon, args.secret, args.stall,
                           args.powers,
                           deep=(args.warp or args.dragon or args.secret or args.walls or args.thief or args.potions
                                 or args.shoot or args.tricks or args.hoard or args.shove or args.rooms
                                 or args.edges or args.seam or args.lose or args.it),
                           walls=args.walls, thief=args.thief, potions=args.potions, shoot=args.shoot,
                           tricks=args.tricks, hoard=args.hoard, shove=args.shove, rooms=args.rooms,
                           edges=args.edges, seam=args.seam, lose=args.lose, it=args.it)
    start = args.start
    image = _image(lockstep.machine)
    inputs, digests, overflows = [], [], []
    pokes: dict[int, list[tuple[int, int]]] = {}       # after pass N: (address, word)
    try:
        for frame in range(1, (stop or args.frames) + 1):
            recorded = frame > start
            if args.rich and frame == 100 and frame - 1 <= start:
                # Before the image's pass: the poke belongs in the image.
                for index, player in enumerate(lockstep.state.players):
                    if player.active:
                        lockstep.set_score(index, 3_000_000 + index * 1000)
                if frame - 1 == start:
                    image = _image(lockstep.machine)
            elif args.rich and frame == 100:
                before = _words(lockstep.machine)
                for index, player in enumerate(lockstep.state.players):
                    if player.active:
                        lockstep.set_score(index, 3_000_000 + index * 1000)
                pokes.setdefault(frame - 1 - start, []).extend(_pokes(before, _words(lockstep.machine)))
            if observe is not None:
                observe("before", frame, lockstep)
            raw, coins = pilot.inputs(frame, lockstep.state)
            for player in coins:
                lockstep.coin(player)
            lockstep.step(raw)
            if observe is not None:
                observe("after", frame, lockstep)
            if recorded:
                inputs.append((raw, coins))
                overflow = lockstep.machine.r16(0x904916)
                overflows.append((overflow, lockstep.state.levelnum_current, int(lockstep.state.game_mode)))
                digests.append(_digest(_rom_tables(lockstep.machine), lockstep.machine.r16(0x904BFC),
                                       0 if args.timing else overflow))
            if (args.warp or args.dragon or args.secret or args.stall or args.powers or args.walls or args.thief
                    or args.potions or args.shoot or args.tricks or args.hoard or args.shove or args.rooms
                    or args.edges or args.seam or args.lose or args.it):
                before = _words(lockstep.machine)
                pilot.warp(lockstep, frame)
                changed = _pokes(before, _words(lockstep.machine))
                if changed and recorded:
                    pokes.setdefault(frame - start, []).extend(changed)
            if frame == start:
                found = lockstep.differences()
                if found:
                    raise SystemExit(f"the harness and gauntpy already differ at frame {frame}: {found[0]}")
                image = _image(lockstep.machine)
        return image, inputs, digests, lockstep, overflows, pokes
    except BaseException:
        lockstep.close()
        raise


def _fingerprint(image: bytes, inputs, pokes) -> str:
    """What a trace was captured from: a saved trace is only reused for the same flight."""
    return hashlib.blake2b(repr((image, inputs, sorted(pokes.items()))).encode(), digest_size=12).hexdigest()


def capture(args, image: bytes, inputs, pokes, trace: Path) -> None:
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        for name in ("cfg", "nvram"):
            shutil.copytree(_REPO / name, work / name)
        shutil.copy(_LUA, work / _LUA.name)
        (work / "image.bin").write_bytes(image)
        with open(work / "input.txt", "w", encoding="ascii") as out:
            for raw, coins in inputs:
                out.write(" ".join(f"{word:04x}" for word in raw))
                out.write("".join(f" {player:x}" for player in coins) + "\n")
        with open(work / "pokes.txt", "w", encoding="ascii") as out:
            out.writelines(f"{number:x} {address:x} {word:04x}\n"
                           for number, words in sorted(pokes.items()) for address, word in words)
        env = {**os.environ, "REPLAY_IMAGE": str(work / "image.bin"), "REPLAY_POKES": str(work / "pokes.txt"),
               "REPLAY_DUMP": str(args.dump if args.dump is not None else -1),
               "REPLAY_INPUT": str(work / "input.txt"), "REPLAY_PASSES": str(len(inputs)),
               "REPLAY_SNAPS": ",".join(str(frame - args.start) for frame in args.snaps)}
        with open(trace, "w", encoding="utf-8") as out:
            out.write(f"FLIGHT,{_fingerprint(image, inputs, pokes)}" + "\n")
            out.flush()
            subprocess.run(
                [args.mame, "gaunt2", "-rompath", args.rompath, "-autoboot_script", _LUA.name,
                 "-window", "-nothrottle", "-sound", "none", "-skip_gameinfo",
                 "-seconds_to_run", str(60 + len(inputs) // 30)],
                cwd=work, stdout=out, stderr=subprocess.STDOUT, env=env, check=False,
                timeout=args.timeout,
            )
        if args.snaps:
            # MAME numbers its snapshots in the order taken; the trace's S lines say after which pass
            # each was taken, so one MAME never reached does not shift the names of the rest.
            shots = sorted((work / "snap").rglob("*.png"), key=lambda path: path.stat().st_mtime)
            with open(trace, encoding="utf-8", errors="replace") as lines:
                taken = [int(line.split(",")[1]) for line in lines if line.startswith("S,")]
            args.snapdir.mkdir(parents=True, exist_ok=True)
            for number, shot in zip(taken, shots):
                shutil.copy(shot, args.snapdir / f"frame_{args.start + number}.png")
            print(f"{min(len(shots), len(taken))} of {len(args.snaps)} screenshots saved in {args.snapdir}")


def passes(trace: Path):
    """Each pass's end: ``(pass, seed, mode, overflow, level, vblanks, records)``."""
    records: dict[int, tuple[int, ...]] = {}
    current = None
    with open(trace, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            fields = line.rstrip().split(",")
            if fields[0] == "P":
                sample = (int(fields[1]), *(int(x, 16) for x in fields[2:6]), int(fields[6]))
                if current is not None and sample[0] != current[0]:
                    yield (*current, records)
                current = sample
            elif fields[0] == "M" and current is not None:
                records[int(fields[1])] = tuple(int(x, 16) for x in fields[2:7])
    if current is not None:
        yield (*current, records)


def _mame_tables(records: dict[int, tuple[int, ...]]) -> list[bytes]:
    columns = [[0] * 1024 for _ in range(5)]
    for slot, (picture, link, h, v, word) in records.items():
        for column, value in zip(columns, (picture, link, h, v, word)):
            column[slot] = value
    return [struct.pack(">1024H", *column) for column in columns]


# Words game_run.py compares outside ram_map's tables, as (name, address, bytes).
_COMPARED_ELSEWHERE = (
    ("logo_scroll_ptr", 0x904A10, 4), ("logo_anim_ptr", 0x904A20, 4),
    ("ptr_exit_openclose_anim", 0x90489C, 4), ("exit_count", 0x904A06, 2), ("seed", 0x904BFC, 2),
    *((f"active_mob_ids[{i}] (hero {i}'s slot)", 0x9048C8 + 2 * i, 2) for i in range(4)),
    *((f"exit_pos_table[{i}]", 0x910740 + 2 * i, 2) for i in range(32)),
    *((f"cyclic_wall_assignments[{2 * i}-{2 * i + 1}]", 0x910600 + 2 * i, 2) for i in range(128)),
    *((f"forcefield_segment_table[{i}]", 0x910780 + 2 * i, 2) for i in range(64)),
    ("forcefield delay pointer", 0x904042, 4), ("player_redraw[0-1]", 0x904908, 2), ("player_redraw[2-3]", 0x90490A, 2),
)
# Words the harness answers for itself: the sound board's handshake and idle timer.
_HARNESS_WORDS = {0x9049EE: "sound_holdoff", 0x9049F0: "sound_queue_state", 0x9049F2: "sound_idle_timer",
                  0x9049F4: "sound_retry_count"}


def word_names() -> dict[int, str]:
    """The name of every word address the lockstep compares, from ram_map and game_run."""
    from gauntpy.game.state import GameState

    state = GameState()
    names: dict[int, str] = {}
    fields = [(*field, 0) for field in ram_map.FIELDS] + [field[:6] for field in ram_map.CONVERTED]
    for owner, field, address, size, stride, first in fields:
        value = None if owner == "player" else getattr(state, field)
        count = 4 if owner == "player" else len(value) if isinstance(value, (list, bytearray)) else 1
        for index in range(first, count):
            label = f"{field}[{index}]" if count > 1 else field
            start = address + index * stride
            for word in range(start & ~1, start + size, 2):
                _add_name(names, word, label)
    for label, address, size in _COMPARED_ELSEWHERE:
        for word in range(address, address + size, 2):
            _add_name(names, word, label)
    return names


def _add_name(names: dict[int, str], word: int, label: str) -> None:
    """A word holding two byte fields gets both names."""
    if word not in names:
        names[word] = label
    elif label not in names[word].split(" / "):
        names[word] += f" / {label}"


def describe_dump(ours: dict[int, int], mame: dict[int, int], names: dict[int, str]) -> list[str]:
    """What differs between two dumps, by kind: named words in full, the rest counted."""
    wrong = [address for address in sorted(mame) if ours.get(address) != mame[address]]
    named, harness, states, alpha, colour, other = [], [], [], [], [], []
    for address in wrong:
        line = f"{address:#x}: harness {ours.get(address, 0):#06x} MAME {mame[address]:#06x}"
        if address in _HARNESS_WORDS:
            harness.append(f"{_HARNESS_WORDS[address]} {line}")
        elif address in names:
            named.append(f"{names[address]} {line}")
        elif 0x904066 <= address < 0x904866:
            states.append(f"record {(address - 0x904066) // 2:#x} state {line}")
        elif 0x905000 <= address < 0x905F00:
            cell = (address - 0x905000) // 2
            alpha.append(f"alpha row {cell // 64} col {cell % 64} {line}")
        elif address >= 0x910000:
            colour.append(f"colour RAM [{(address - 0x910000) // 2:#x}] {line}")
        else:
            other.append(line)
    out = [f"{len(wrong)} of {len(mame)} dumped words differ"]
    for title, lines, shown in (("compared words", named, None), ("record state words", states, 20),
                                ("alpha cells", alpha, 10), ("colour RAM", colour, 10),
                                ("other words", other, 40),
                                ("answered by the harness (sound board)", harness, None)):
        if lines:
            out.append(f"  {title}: {len(lines)}")
            out += [f"    {line}" for line in (lines if shown is None else lines[:shown])]
            if shown is not None and len(lines) > shown:
                out.append(f"    ... {len(lines) - shown} more")
    return out


def _dump(args, image: bytes, inputs, pokes) -> int:
    """MAME's game, alpha and colour RAM after pass ``--dump`` against the harness's, word by word."""
    with tempfile.TemporaryDirectory() as work:
        trace = Path(work) / "trace.txt"
        capture(args, image, inputs[:args.dump + 1], {k: v for k, v in pokes.items() if k <= args.dump}, trace)
        mame = {}
        with open(trace, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if line.startswith("D,"):
                    _, start, words = line.rstrip().split(",")
                    start = int(start, 16)
                    for i in range(0, len(words), 4):
                        mame[start + i // 2] = int(words[i:i + 4], 16)
        late, last = [], None
        for number, _, _, _, _, vblanks, _ in passes(trace):
            if last is not None and vblanks - last > 1:
                late.append(number)
            last = vblanks
    if not mame:
        print(f"MAME left no dump: the flight ends before pass {args.dump} (--frames is its last frame)")
        return 1
    _, _, _, rom, _, _ = fly(args, stop=args.start + args.dump)
    try:
        ours = {address: rom.machine.r16(address) for address in mame}
    finally:
        rom.close()
    print(f"after pass {args.dump} (frame {args.start + args.dump}):", *describe_dump(ours, mame, word_names()),
          sep="\n")
    if late:
        print(f"MAME ran late on {len(late)} pass(es) before it, from pass {late[0]}: its timing reaches the seed, "
              f"the generators and the colour pulse, so those can differ; --follow compares under that timing")
    return 0


def _position_pokes(words: list[tuple[int, int]]) -> bool:
    """Whether every poke is a MOB H or V word (0x902800-0x903FFF)."""
    return all(0x902800 <= address < 0x903800 for address, _ in words)


def follow(args, inputs, pokes, trace: Path) -> int:
    """Fly MAME's input again with MAME's frame_overflow after each pass, comparing all three."""
    _, _, _, lockstep, _, _ = fly(args, stop=args.start)
    overruns = compared = 0
    last_vblanks = None
    try:
        for number, seed, mode, overflow, level, vblanks, records in passes(trace):
            if not 1 <= number <= len(inputs):
                continue
            raw, coins = inputs[number - 1]
            for player in coins:
                lockstep.coin(player)
            lockstep.step(raw)
            # What the real machine's timing left for the next pass, on both sides.
            lockstep.state.frame_overflow = overflow
            lockstep.machine.w16(0x904916, overflow)
            overruns += last_vblanks is not None and vblanks - last_vblanks > 1
            last_vblanks = vblanks
            found = lockstep.differences()
            if found:
                print(f"gauntpy differs from the harness at pass {number} (frame {args.start + number}) "
                      f"under MAME's timing, overflow {overflow}, level {level}:")
                print(*(f"  {line}" for line in found[:14]), sep="\n")
                return 1
            ours = _rom_tables(lockstep.machine)
            if _digest(ours, lockstep.machine.r16(0x904BFC), overflow) != _digest(_mame_tables(records), seed,
                                                                                   overflow):
                print(f"the harness differs from MAME at pass {number} (frame {args.start + number}), "
                      f"overflow {overflow}, level {level}:")
                rom_seed = lockstep.machine.r16(0x904BFC)
                if rom_seed != seed:
                    print(f"  seed: harness {rom_seed:#06x} MAME {seed:#06x}")
                theirs = _mame_tables(records)
                shown = 0
                for slot in range(1024):
                    pairs = [(name, struct.unpack_from(">H", a, 2 * slot)[0], struct.unpack_from(">H", b, 2 * slot)[0])
                             for name, a, b in zip(("picture", "link", "H", "V", "state"), ours, theirs)]
                    wrong = [f"{name} {a:#x}/{b:#x}" for name, a, b in pairs if a != b]
                    if wrong and shown < 12:
                        print(f"  slot {slot:#x} (harness/MAME): {', '.join(wrong)}")
                        shown += 1
                return 1
            compared = number
            if pokes.get(number) and _position_pokes(pokes[number]):
                # --lose's poke is only H and V words, which do not depend on the steering: make it
                # on this side too and follow on.
                for address, word in pokes[number]:
                    lockstep.machine.w16(address, word)
                    table = lockstep.state.mobs.hpos if address < 0x903000 else lockstep.state.mobs.vpos
                    table[(address & 0x7FF) >> 1] = word
            elif pokes.get(number):
                print(f"{compared} passes under MAME's timing ({overruns} overran) agree; "
                      f"the flight warps after pass {number}, so following stops")
                return 0
    finally:
        lockstep.close()
    print(f"{compared} passes under MAME's timing ({overruns} overran): gauntpy, the harness and MAME agree")
    return 0 if compared == len(inputs) else 1


def _report_timing(timing: list[tuple[int, int, int, int, int]]) -> None:
    if not timing:
        return
    print(f"frame_overflow differs on {len(timing)} passes (pass: harness/MAME, level, mode):")
    for number, ours, theirs, level, mode in timing[:40]:
        print(f"  {number}: {ours}/{theirs} level {level} mode {mode:#06x}")


def build_parser() -> argparse.ArgumentParser:
    """The flight's arguments, which ``screen_check.py`` shares."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=int, default=3000)
    parser.add_argument("--pilot", type=int, default=2)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--warp", action="store_true")
    parser.add_argument("--coins", type=int)
    parser.add_argument("--rich", action="store_true")
    parser.add_argument("--dragon", action="store_true", help="warp only to dragon mazes, and fight it")
    parser.add_argument("--secret", action="store_true", help="win the secret room on each level past 6")
    parser.add_argument("--stall", action="store_true", help="let each level time out, so its walls become exits")
    parser.add_argument("--powers", action="store_true", help="give the heroes permanent powers on each level")
    parser.add_argument("--walls", action="store_true", help="warp only to mazes with movable walls, and push them")
    parser.add_argument("--thief", action="store_true", help="deep transporter mazes: chase the thief, use the pads")
    parser.add_argument("--potions", action="store_true", help="drink potions in a fight, and run low on health")
    parser.add_argument("--shoot", action="store_true", help="shoot items, food, walls and the dragon too")
    parser.add_argument("--tricks", action="store_true", help="each level a trick maze with its trick live")
    parser.add_argument("--hoard", action="store_true", help="eleven keys and potions of twelve, and pickups")
    parser.add_argument("--shove", action="store_true", help="push movable walls into exits and transporters")
    parser.add_argument("--rooms", action="store_true", help="win a secret room each level and play its task")
    parser.add_argument("--edges", action="store_true", help="heroes left a few points; attract presses")
    parser.add_argument("--seam", action="store_true", help="a hero the thief chases goes up over the row seam")
    parser.add_argument("--lose", action="store_true", help="after frame 3000, hero 2 is left with no position")
    parser.add_argument("--it", action="store_true", help="mazes with two or more IT monsters, walked into")
    parser.add_argument("--settings", type=lambda text: int(text, 0))
    parser.add_argument("--pricing", type=lambda text: int(text, 0))
    parser.add_argument("--from", dest="start", type=int, default=0,
                        help="fly the harness alone to this frame and start MAME from its RAM there")
    parser.add_argument("--follow", action="store_true",
                        help="fly MAME's input again with MAME's frame_overflow after each pass, comparing all three")
    parser.add_argument("--dump", type=int, help="print the game RAM that differs after this pass")
    parser.add_argument("--timing", action="store_true",
                        help="compare records and seed only, and list where frame_overflow differs")
    parser.add_argument("--trace", type=Path, help="keep MAME's trace here (and reuse it if present)")
    parser.add_argument("--mame", default=mame_paths.default_mame())
    parser.add_argument("--rompath", default=mame_paths.default_rompath())
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--snaps", type=lambda text: [int(x) for x in text.split(",")], default=[],
                        help="flight frames after which to save MAME's screen")
    parser.add_argument("--snapdir", type=Path, default=Path("snaps"), help="where --snaps go")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    image, inputs, digests, lockstep, overflows, pokes = fly(args)
    lockstep.close()
    if args.dump is not None:
        return _dump(args, image, inputs, pokes)
    with tempfile.TemporaryDirectory() as work:
        trace = args.trace or Path(work) / "trace.txt"
        stale = False
        if trace.is_file():
            with open(trace, encoding="utf-8") as saved:
                stale = not saved.readline().startswith(f"FLIGHT,{_fingerprint(image, inputs, pokes)}")
        if stale:
            print(f"{trace} was captured from another flight; capturing again")
        if stale or not trace.is_file():
            capture(args, image, inputs, pokes, trace)
        if args.follow:
            return follow(args, inputs, pokes, trace)
        last_vblanks = 0
        compared = overruns = 0
        timing: list[tuple[int, int, int, int, int]] = []
        for number, seed, mode, overflow, level, vblanks, records in passes(trace):
            if not 1 <= number <= len(digests):
                continue
            overran = vblanks - last_vblanks > 1
            overruns += overran
            last_vblanks = vblanks
            compared = number
            if args.timing and overflow != overflows[number - 1][0]:
                timing.append((number, overflows[number - 1][0], overflow, level, mode))
            if _digest(_mame_tables(records), seed, 0 if args.timing else overflow) == digests[number - 1]:
                continue
            print(f"first difference at pass {number} (frame {args.start + number}): MAME seed {seed:#06x} mode {mode:#06x} "
                  f"overflow {overflow} level {level}, {'after an overrun' if overran else 'no overrun'}")
            _report_timing(timing)
            _, _, _, rom, _, _ = fly(args, stop=args.start + number)
            try:
                rom_seed = rom.machine.r16(0x904BFC)
                if rom_seed != seed:
                    print(f"  seed: harness {rom_seed:#06x} MAME {seed:#06x}")
                rom_overflow = rom.machine.r16(0x904916)
                if rom_overflow != overflow:
                    print(f"  frame_overflow: harness {rom_overflow} MAME {overflow}")
                ours = _rom_tables(rom.machine)
                theirs = _mame_tables(records)
                names = ("picture", "link", "H", "V", "state")
                shown = 0
                for slot in range(1024):
                    pairs = [(name, struct.unpack_from(">H", a, 2 * slot)[0], struct.unpack_from(">H", b, 2 * slot)[0])
                             for name, a, b in zip(names, ours, theirs)]
                    wrong = [f"{name} {a:#x}/{b:#x}" for name, a, b in pairs if a != b]
                    if wrong and shown < 12:
                        print(f"  slot {slot:#x} (harness/MAME): {', '.join(wrong)}")
                        shown += 1
            finally:
                rom.close()
            return 1
        _report_timing(timing)
        print(f"{compared} passes, no differences; {overruns} of them overran on MAME")
        return 0 if compared == len(digests) else 1


if __name__ == "__main__":
    raise SystemExit(main())
