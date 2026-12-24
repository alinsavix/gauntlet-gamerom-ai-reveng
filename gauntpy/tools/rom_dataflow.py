"""Compare which RAM fields each ROM routine reads, writes and tests with gauntpy's, through the crosswalk.

The call graph (``rom_callgraph.py``) compares which routines call which. This compares what they
do to the game's RAM: for every game routine, the fields of ``tools/ram_map.py`` (the RAM gauntpy
ties to an address, and the lockstep compares every frame) that its code reads, writes and tests.

The ROM side is every instruction radare2 finds in each root's analysis (the roots
``rom_callgraph.py`` uses, each analysed on its own), decoded with capstone from its bytes;
radare2 is trusted for which bytes are code, not for operands, since it prints ``movea.l
#address`` and ``movea.l address`` alike (doc/03 section 4.6). An instruction that names a
game-RAM address, or reaches one through an address register a ``movea.l #address`` or ``lea``
loaded, accesses that address: a ``move`` or ``clr`` writes its destination, an ``add``, ``subq``,
``bset`` or shift reads and writes it, a ``tst``, ``cmp``, ``btst`` or ``chk`` tests it, a branch
on the condition codes tests what set them, and any other operand is read. A register's address
and a data register's source are followed through the routine in address order, past calls for
a2-a6 and d2-d7 (the compiler keeps them across calls), until the register is loaded with
something else. An access belongs to its instruction's root, as a call does in the call graph
(``rom_callgraph.instruction_owner``, which reads the references in ``ROM_CALL_GRAPH.csv`` and the jump tables, so
``rom_callgraph.py --write-rom`` comes first). A pointer the static pass cannot follow (an argument, a pointer read from memory) is
resolved from ``ROM_DATA_TRACE.csv``: every game-ROM instruction's RAM reads and writes over
check_all's flights, from a Unicorn memory hook (``--trace``), where they reach a field.
``ROM_DATA_ACCESS.csv`` keeps the result, so the comparison runs without radare2 or capstone;
``--write-rom`` regenerates it.

The Python side is every function in ``gauntpy.game``, read from its source: an attribute named
for a field (a state field read off ``state``, a player's off any player, and neither off a
record that only shares the name) is a write when assigned, deleted, augmented (also a read),
assigned through an index or slice or a local bound to the field, or changed by a list method; a
test when a branch decides on it (``if``, ``while``, a conditional expression, a comprehension's
filter, a comparison, ``not``, the leading operands of ``and``/``or``, a clamp, a ``range`` bound),
through arithmetic, ``bool``/``int``/``any``/``all``, and locals computed from it, but not
through an index or a call's arguments; and otherwise a read. A helper (a function with no
routine) counts as its caller's body, and so do the fields its result carries, properties
included. ram_map's "a bit of" and "the same word as" entries name the same field.

For each game routine R with a function, against the functions implementing R and every routine
merged with R into one function (as the call graph's clusters):

- *missing*: R reads (or writes, or tests) a field, and none of those functions or their helpers does.
- *extra*: one of them reads (or writes, or tests) a field that neither R, a routine merged with it,
  nor a routine they call that gauntpy has no function for reads (or writes, or tests).

A test reads the field it tests, so a read is matched by a read or a test on the other side. An
instruction that reads several fields at once (a long over the four level-flag bytes, masked
after) is matched when gauntpy reads any of them. A helper that returns the word at a RAM address
(``_BY_ADDRESS``) stands for an indexed read the ROM makes off another table, filed under that
table, so its own fields are left out. Many read differences are where the value is kept: the
ROM reads back a word it has just stored, or a field its caller passed as an argument, where
gauntpy holds a local, and the other way round. A difference is shape, not behaviour, as in the call graph:
the lockstep decides behaviour. ``DATA_FLOW_REVIEW.csv`` records each reviewed difference with
the reason; ``--check`` fails on any other, and on a review that no longer matches anything. What
the ROM pass cannot see is named there: a value through a stack local, a register loaded on two
paths that meet at its test (address order takes the later), and a table indexed from a base
biased before it.
"""

from __future__ import annotations

import argparse
import ast
import bisect
import csv
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_REPO = _ROOT.parent
_SOURCE = _ROOT / "src" / "gauntpy"
_ACCESS = _ROOT / "ROM_DATA_ACCESS.csv"
_TRACE = _ROOT / "ROM_DATA_TRACE.csv"
_REVIEW = _ROOT / "DATA_FLOW_REVIEW.csv"
_GAME = (0x40000, 0x60000)
_RAM = (0x904000, 0x906000)
# The board's RAM (doc/01 section 2): a register loaded with an address here is followed, even
# where the fields do not reach, so that an index running off a table (0x40A44, doc/08) is not
# taken for the routine reaching the fields past it.
_BOARD = (0x900000, 0x910800)
_CHECKED = ("read", "write", "test")
# What the other side must do to a field to match: a test reads the field it tests.
_MATCHED = {"read": {"read", "test"}, "write": {"write"}, "test": {"test"}}

sys.path.insert(0, str(_HERE))
import ram_map  # noqa: E402
import rom_callgraph  # noqa: E402
import rom_crosswalk  # noqa: E402


# --- the fields ----------------------------------------------------------------------------------

def field_bytes(arrays: bool = False) -> dict[int, str]:
    """Each RAM byte a ram_map field covers, every element of it, by its field's name.

    With ``arrays``, only the bytes of the first element of each field with more than one
    element. Compiled code indexes a table from its start, so an indexed access names the field
    whose first element holds its base, the displacement picking a byte of the element
    (``btst #2,1(a2,d0.w)`` on ``powers`` at 0x9048E0, 0x521B8); a base anywhere else is another
    table laid over this one (``mob_depth_key`` at 0x904940, whose element 0 is
    ``score_display_timer[3]``, doc/05) or a base biased before a table, and names no field.
    """
    sys.path.insert(0, str(_SOURCE.parent))
    from gauntpy.game.state import GameState

    state = GameState()
    found: dict[int, str] = {}
    for entry in [(*field, 0) for field in ram_map.FIELDS] + [field[:6] for field in ram_map.CONVERTED]:
        owner, field, address, size, stride, first = entry
        if owner == "player":
            count = len(state.players)
        else:
            value = getattr(state, field, None)
            count = len(value) if isinstance(value, (list, tuple, bytearray)) else 1
        if arrays:
            if count - first > 1:
                for offset in range(size):
                    found.setdefault(address + first * stride + offset, field)
            continue
        for index in range(first, count):         # a converted field's elements start at ``first``
            for offset in range(size):
                found.setdefault(address + index * stride + offset, field)
    return found


# --- the ROM's accesses --------------------------------------------------------------------------

_SIZE = {"b": 1, "w": 2, "l": 4}
_WRITES = {"move", "clr", "st", "sf", "movep"} | {f"s{cc}" for cc in
                                                   ("hi", "ls", "cc", "cs", "ne", "eq", "vc", "vs",
                                                    "pl", "mi", "ge", "lt", "gt", "le")}
_UPDATES = {"add", "addi", "addq", "addx", "sub", "subi", "subq", "subx", "and", "andi", "or", "ori",
            "eor", "eori", "not", "neg", "negx", "nbcd", "abcd", "sbcd", "bset", "bclr", "bchg", "tas",
            "asl", "asr", "lsl", "lsr", "rol", "ror", "roxl", "roxr"}
_TESTS = {"tst", "cmp", "cmpi", "cmpa", "cmpm", "btst", "chk"}
_ADDRESS = {"lea", "pea", "jsr", "jmp"}
_SAVED = {"a2", "a3", "a4", "a5", "a6"}
_ABSOLUTE = re.compile(r"^\$([0-9a-f]+)\.[wl]$")
_INDIRECT = re.compile(r"^(-?\$[0-9a-f]+|-?\d+)?\((a[0-7])(,\s*[ad][0-7]\.[wl](?:\*\d)?)?\)(\+)?$")
_PREDEC = re.compile(r"^-\((a[0-7])\)$")
_DATA = re.compile(r"^d[0-7]$")
_CONDITIONS = {"hi", "ls", "cc", "cs", "ne", "eq", "vc", "vs", "pl", "mi", "ge", "lt", "gt", "le"}
# Instructions that leave the condition codes as they were.
_KEEP_FLAGS = {"movea", "lea", "adda", "suba", "pea", "movem", "exg", "jmp", "bra", "nop"}


def _operands(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return parts


def _number(text: str) -> int:
    negative = text.startswith("-")
    text = text.lstrip("-")
    value = int(text[1:], 16) if text.startswith("$") else int(text)
    return -value if negative else value


_BITS = {"btst", "bset", "bclr", "bchg"}
_MASKS = {"andi": 0xFF, "and": 0xFF, "ori": 0x00, "or": 0x00, "eori": 0x00, "eor": 0x00}


def _narrow(entries, mnemonic: str, immediate: int | None, size: int, kept: int | None = None):
    """The bytes a bit number or mask reaches in each value: one flag byte of a long, not all four.

    A bit operation reaches one byte, bit ``n`` of a value read from ``address`` being in byte
    ``address + width - 1 - n // 8`` (big-endian). A mask reaches the bytes it does not leave as
    they were: for ``and``, those not ``$FF`` (``kept``, when testing, those not ``$00``); for
    ``or`` and ``eor``, those not ``$00``.
    """
    if immediate is None:
        return set(entries)
    narrowed = set()
    for address, width, indexed in entries:
        if indexed or width == 1:
            narrowed.add((address, width, indexed))
        elif mnemonic in _BITS:
            narrowed.add((address + width - 1 - (immediate % (8 * width)) // 8, 1, False))
        elif mnemonic in _MASKS:
            same = _MASKS[mnemonic] if kept is None else kept
            for byte in range(width):
                shift = 8 * (width - 1 - byte)
                if byte >= width - size and (immediate >> shift) & 0xFF != same:
                    narrowed.add((address + byte, 1, False))
        else:
            narrowed.add((address, width, indexed))
    return narrowed


def _modes(mnemonic: str, index: int, last: int, operands: list[str]) -> list[str]:
    """What an instruction does to its operand at ``index``: read it, write it, or both, or test it."""
    if mnemonic in _TESTS:
        return ["test"]
    if index == last and index > 0 and mnemonic in _WRITES:
        return ["write"]
    if index == last and mnemonic in _UPDATES:
        return ["read", "write"]
    if index == last and len(operands) == 1 and mnemonic in _WRITES:
        return ["write"]
    if mnemonic == "movem":
        return ["read"] if index == 0 else ["write"]
    return ["read"]


def _operand_access(found, read_here, updated_here, at, mnemonic, operand, index, last, operands, size,
                    immediate, held, unknown, seen) -> None:
    """One operand's RAM access, if it has one: its address, mode and the bytes it reaches.

    ``seen`` is an (address, size) a flight saw this instruction reach, for an operand through a
    register the static pass does not hold.
    """
    address, indexed = None, False
    if seen is not None:
        address, size = seen
    elif match := _ABSOLUTE.match(operand):
        address = int(match.group(1), 16)
    elif (match := _INDIRECT.match(operand)) and match.group(2) in held:
        address = held[match.group(2)] + (_number(match.group(1)) if match.group(1) else 0)
        indexed = bool(match.group(3)) or match.group(2) in unknown
        if match.group(4):
            held[match.group(2)] += size
    elif (match := _PREDEC.match(operand)) and match.group(1) in held:
        held[match.group(1)] -= size
        address = held[match.group(1)]
        indexed = match.group(1) in unknown
    if address is None or not _RAM[0] <= address < _RAM[1]:
        return
    modes = _modes(mnemonic, index, last, operands)
    reached = _narrow({(address, size, indexed)}, mnemonic, immediate, size,
                      kept=0x00 if mnemonic in _TESTS else None)
    for mode in modes:
        for byte, width, element in sorted(reached):
            found.append((at, byte, width, mode, element))
    if "read" in modes:
        read_here |= reached
    if modes == ["read", "write"]:
        updated_here |= reached


def _accesses(ops: list[tuple[int, bytes]], traced: dict[int, set[tuple[int, int, bool]]] | None = None
               ) -> list[tuple[int, int, int, str, bool]]:
    """(at, address, size, mode, indexed) for every RAM access in one root's instructions.

    ``traced`` gives the addresses flights saw an instruction reach, by its address: an operand
    through a register the static pass cannot follow (a pointer the caller passed, a record
    pointer read from memory) takes them, when it is the instruction's only such operand: the
    writes when the instruction writes it, the reads otherwise. The stack (a7) is never one.
    """
    traced = traced or {}
    import capstone

    decoder = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_BIG_ENDIAN | capstone.CS_MODE_M68K_010)
    held: dict[str, int] = {}
    unknown: set[str] = set()                  # registers an index was added to: element unknown
    # What a data register's value was computed from, and what the condition codes were last set
    # from: a branch on a value read into a register, or on a field just updated, tests it.
    carried: dict[str, set[tuple[int, int, bool]]] = {}
    flags: tuple[int, set[tuple[int, int, bool]]] = (0, set())
    found = []
    for at, code in sorted(ops):
        decoded = next(decoder.disasm(code, at), None)
        if decoded is None:
            continue
        mnemonic, _, suffix = decoded.mnemonic.partition(".")
        size = _SIZE.get(suffix, 1 if mnemonic in ("tas", "nbcd") or mnemonic.startswith("s") else 2)
        operands = _operands(decoded.op_str)
        last = len(operands) - 1
        # The address register an instruction loads with a RAM address, for the uses after it:
        # ``movea.l #address`` (2X7C) and ``lea address`` load the address itself, while
        # ``movea.l address`` (2X79) loads the word stored there, a read and not a pointer.
        # radare2 prints the first two kinds alike (doc/03 section 4.6); capstone marks the
        # immediate with ``#``.
        load, indirect = None, None
        if mnemonic in ("movea", "lea") and len(operands) == 2:
            source, register = operands
            match = (re.match(r"^#\$([0-9a-f]+)$", source) if mnemonic == "movea" else _ABSOLUTE.match(source))
            indirect = _INDIRECT.match(source) if mnemonic == "lea" else None
            if match and _BOARD[0] <= int(match.group(1), 16) < _BOARD[1]:
                load = (register, int(match.group(1), 16))
            elif indirect and indirect.group(2) in held and not indirect.group(3):
                load = (register, held[indirect.group(2)] + (_number(indirect.group(1)) if indirect.group(1) else 0))
        stem = mnemonic.removeprefix("b").removeprefix("s")
        if (mnemonic.startswith(("b", "s")) and stem in _CONDITIONS) and flags[1]:
            for address, width, indexed in flags[1]:
                found.append((flags[0], address, width, "test", indexed))
        read_here: set[tuple[int, int, bool]] = set()
        updated_here: set[tuple[int, int, bool]] = set()
        immediate = (_number(operands[0][1:]) & 0xFFFFFFFF if len(operands) == 2 and operands[0].startswith("#")
                     and mnemonic in _BITS | set(_MASKS) else None)
        unresolved = [operand for operand in operands
                      if ((m := _INDIRECT.match(operand)) and m.group(2) not in held and m.group(2) != "a7")
                      or ((m := _PREDEC.match(operand)) and m.group(1) not in held and m.group(1) != "a7")]
        for index, operand in enumerate(operands):
            if mnemonic in _ADDRESS or (mnemonic in ("movea",) and index == 0 and operand.startswith("#")):
                break
            if unresolved == [operand] and at in traced and mnemonic not in ("movem",):
                writes = "write" in _modes(mnemonic, index, last, operands)
                addresses = sorted((address, width) for address, width, write in traced[at] if write == writes)
            else:
                addresses = [None]
            for seen in addresses:
                _operand_access(found, read_here, updated_here, at, mnemonic, operand, index, last, operands,
                                size, immediate, held, unknown, seen)
        # Where this instruction's result, and so its condition codes, came from.
        destination = operands[last] if operands else ""
        sources = set(read_here)
        for operand in operands[:-1] if len(operands) > 1 else operands:
            sources |= carried.get(operand, set())
        if mnemonic in _TESTS:
            for operand in operands:
                for address, width, indexed in _narrow(carried.get(operand, ()), mnemonic, immediate, size):
                    found.append((at, address, width, "test", indexed))
            sets = set()
        elif mnemonic == "movea" and not operands[0].startswith("#"):
            carried[destination] = sources            # a value read into an address register
            sets = flags[1]
        elif mnemonic == "exg":
            first, second = operands
            carried[first], carried[second] = carried.get(second, set()), carried.get(first, set())
            sets = flags[1]
        elif _DATA.match(destination):
            if mnemonic in ("move", "moveq", "clr") or (mnemonic.startswith("s") and stem in _CONDITIONS):
                carried[destination] = sources if mnemonic == "move" else set()
            elif immediate is not None and mnemonic in ("andi", "and"):
                carried[destination] = _narrow(carried.get(destination, set()), mnemonic, immediate, size, kept=0x00)
            else:
                carried[destination] = carried.get(destination, set()) | sources
            sets = carried[destination]
        else:
            sets = updated_here | (sources if mnemonic == "move" else set())
        if mnemonic not in _KEEP_FLAGS:
            flags = (at, sets)
        if mnemonic in ("jsr", "bsr"):
            for register in ("d0", "d1"):
                carried.pop(register, None)
            flags = (at, set())
        # Registers written: what they held is gone, unless this loaded a RAM address.
        if mnemonic in ("jsr", "bsr"):
            for register in ("a0", "a1"):
                held.pop(register, None)
        if load:
            held[load[0]] = load[1]
            unknown.discard(load[0])
            if indirect and indirect.group(2) in unknown:
                unknown.add(load[0])
        elif destination in held and mnemonic not in _TESTS:
            first = operands[0] if len(operands) == 2 else ""
            if mnemonic in ("addq", "adda", "subq", "suba") and first.startswith("#"):
                held[destination] += _number(first[1:]) * (-1 if mnemonic.startswith("sub") else 1)
            elif mnemonic in ("adda", "add") and re.match(r"^d[0-7]$", first):
                unknown.add(destination)        # base plus an index: an element of the array
            else:
                held.pop(destination)
                unknown.discard(destination)
        elif mnemonic == "exg":
            first, second = operands
            for register, other in ((first, second), (second, first)):
                held.pop(register, None)
            # exg swaps the two: a pointer moved through a data register is still the pointer
    return found


_FLAGS = ("--warp", "--rich", "--dragon", "--secret", "--stall", "--powers", "--walls", "--thief", "--potions",
          "--shoot", "--tricks", "--hoard", "--shove", "--rooms", "--edges", "--seam", "--lose", "--it")


def _trace_flight(argv: list[str]) -> set[tuple[int, int, int, bool]]:
    """Fly one lockstep flight, recording each game-ROM instruction's RAM accesses: (pc, address, size, write).

    A Unicorn memory hook reports the PC of the instruction making the access (checked against
    every absolute-address instruction a short flight runs).
    """
    import faulthandler

    faulthandler.disable()
    import game_run
    import unicorn
    from unicorn.m68k_const import UC_M68K_REG_PC

    parser = argparse.ArgumentParser(exit_on_error=False)
    parser.add_argument("--frames", type=int, default=30000)    # check_all's length, which a flight may set
    for flag in _FLAGS:
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--pilot", type=int, default=0)
    parser.add_argument("--coins", type=int)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--settings", type=lambda text: int(text, 0))
    parser.add_argument("--pricing", type=lambda text: int(text, 0))
    try:
        args = parser.parse_args(argv)
    except (SystemExit, argparse.ArgumentError) as stop:    # name the flight, not just the flag
        raise RuntimeError(f"flight {' '.join(argv)}: arguments not understood") from stop
    seen: set[tuple[int, int, int, bool]] = set()

    def hook(cpu, access, address, size, value, data):
        pc = cpu.reg_read(UC_M68K_REG_PC)
        if _GAME[0] <= pc < _GAME[1]:
            seen.add((pc, address, size, access == unicorn.UC_MEM_WRITE))

    boot = game_run.Lockstep._boot_rom

    def hooked_boot(self, seed):
        self.machine.cpu.hook_add(unicorn.UC_HOOK_MEM_READ | unicorn.UC_HOOK_MEM_WRITE, hook,
                                  begin=_RAM[0], end=_RAM[1] - 1)
        boot(self, seed)

    game_run.Lockstep._boot_rom = hooked_boot
    try:
        lockstep = game_run.Lockstep(args.seed, args.settings, args.pricing)
        try:
            game_run._fly(lockstep, args.frames, False, args.seed, args.pilot, args.warp, args.coins, args.rich,
                          args.dragon, args.secret, args.stall, args.powers, args.walls, args.thief, args.potions,
                          args.shoot, args.tricks, args.hoard, args.shove, args.rooms, args.edges, args.seam,
                          args.lose, args.it)
        finally:
            lockstep.close()
    finally:
        game_run.Lockstep._boot_rom = boot
    return seen


def write_trace() -> int:
    """Fly every check_all flight with a memory hook and keep what each instruction reached.

    Only accesses to bytes a field covers are kept: what else the flights reach (the maze's
    cell words, the alpha screen, the boot's RAM clear) is no field, and gives the comparison
    nothing. A field added to ram_map is traced once ``--trace`` runs again.
    """
    import concurrent.futures
    import multiprocessing

    import check_all
    import jobs

    seen: set[tuple[int, int, int, bool]] = set()
    # An executor, not multiprocessing.Pool: a Pool worker that dies (a SystemExit, a crash) is
    # replaced and its flight never answers, so the run waits for ever; here it raises.
    with concurrent.futures.ProcessPoolExecutor(jobs.default_jobs(), mp_context=multiprocessing.get_context("spawn")
                                                ) as pool:
        flights = [pool.submit(_trace_flight, list(flight)) for flight in check_all._FLIGHTS]
        try:
            for flight in concurrent.futures.as_completed(flights):
                seen |= flight.result()
        except BaseException:
            pool.shutdown(cancel_futures=True)     # stop at the first failure, not after every flight
            raise
    covered = field_bytes()
    seen = {access for access in seen if any(byte in covered for byte in range(access[1], access[1] + access[2]))}
    with _TRACE.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["pc", "address", "size", "kind"])
        for pc, address, size, write in sorted(seen):
            writer.writerow([f"0x{pc:X}", f"0x{address:X}", size, "write" if write else "read"])
    return len(seen)


def _traced() -> dict[int, set[tuple[int, int, bool]]]:
    found: dict[int, set[tuple[int, int, bool]]] = defaultdict(set)
    if _TRACE.is_file():
        with _TRACE.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                found[int(row["pc"], 16)].add((int(row["address"], 16), int(row["size"]), row["kind"] == "write"))
    return found


def write_rom_access() -> int:
    """Ask radare2 for every root's instructions, decode them, and keep their RAM accesses."""
    import rom_coverage

    roots = rom_coverage._roots()
    script = rom_callgraph.analysis_script(roots, "pdfj @ {address}")
    with tempfile.TemporaryDirectory() as work:
        commands = Path(work) / "ops.r2"
        commands.write_text(script + "\n", encoding="ascii")
        out = subprocess.run(
            [rom_coverage._r2(), "-q", "-n", "-e", "scr.color=0", "-e", "asm.flags=false",
             "-i", str(_REPO / "doc" / "gauntlet_loader.r2"), "-i", str(commands), "-c", "q", "malloc://1"],
            cwd=_REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
        ).stdout
    rows: set[tuple] = set()
    reached: dict[int, set[int]] = defaultdict(set)      # each instruction's roots
    traced = _traced()
    current = None
    for line in out.splitlines():
        if line.startswith("ROOT "):
            current = int(line.split()[1], 16)
            continue
        if current is None or not line.startswith("{"):
            continue
        ops = [(op["addr"], bytes.fromhex(op["bytes"])) for op in json.loads(line).get("ops", [])
               if op.get("bytes") and _GAME[0] <= op["addr"] < _GAME[1]]
        for at, _ in ops:
            reached[at].add(current)
        rows.update(_accesses(ops, traced))
        current = None
    # An access belongs to its instruction's owner (rom_callgraph.instruction_owner): a pointer another
    # root loaded before running into it may resolve it only in that root's analysis.
    referenced = rom_callgraph.referenced_entries()
    with _ACCESS.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["root", "at", "address", "size", "mode", "indexed"], lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):                     # the whole row: the same file on every run
            at, address, size, mode, indexed = key
            root = rom_callgraph.instruction_owner(at, reached, referenced)
            writer.writerow({"root": f"0x{root:X}", "at": f"0x{at:X}", "address": f"0x{address:X}", "size": size,
                             "mode": mode, "indexed": int(indexed)})
    return len(rows)


def rom_access(roms: dict[str, rom_crosswalk.RomFunction]
               ) -> tuple[dict[str, dict[str, set[str]]], int, dict[str, dict[str, set[frozenset[str]]]]]:
    """Each game routine's fields by mode, how many accesses name RAM no field covers, and its reads.

    The reads are each field's, as the sets of fields read by one instruction: a long read takes
    the four flag bytes at once where the code wants one of them.
    """
    fields, arrays = field_bytes(), field_bytes(arrays=True)
    entries = sorted(rom.address for rom in roms.values() if rom.image == "game")
    found: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    reads: dict[str, dict[str, set[frozenset[str]]]] = defaultdict(lambda: defaultdict(set))
    untied = 0
    with _ACCESS.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            routine = f"game:0x{entries[bisect.bisect_right(entries, int(row['root'], 16)) - 1]:X}"
            names = _row_fields(row, fields, arrays)
            if not names:
                untied += 1
            for name in names:
                found[routine][name].add(row["mode"])
                if row["mode"] == "read":
                    reads[routine][name].add(frozenset(names))
    return found, untied, reads


# --- gauntpy's accesses --------------------------------------------------------------------------

_MUTATORS = {"append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse", "fill"}


# Builtins whose result is their argument's value in another form, or decided by its values.
_CONVERSIONS = frozenset(("bool", "int", "any", "all"))

# Records that are not the game state but carry some of its fields' names.
_OTHER_RECORDS = {
    "image",    # a saved EEPROM image (eeprom.py, attract.py): its ``coin_multiplier`` is what was stored
    "field",    # the info panel's record of a player's line (score.py): the score and health it shows
}

# Helpers that return the word at a RAM address: what they read stands for an indexed read the ROM
# makes off another table, which the ROM side files under that table, so their fields are left out.
_BY_ADDRESS = frozenset((
    "gauntpy.game.low_ram.game_ram_word",   # the link table (0x903800) read past cell 0x3FF
))


def _owners() -> dict[str, str]:
    owners = {entry[1]: entry[0] for entry in ram_map.FIELDS + ram_map.CONVERTED}
    owners.update({name: owners.get(field, "state") for name, field in aliases().items()})
    return owners


def _is_field(node: ast.AST, names: set[str], owners: dict[str, str]) -> bool:
    """Whether an attribute is one of the fields: a state field read off ``state``, a player's
    off any player, and neither off a record that only shares the name (``_OTHER_RECORDS``)."""
    if not isinstance(node, ast.Attribute) or node.attr not in names:
        return False
    base = node.value
    if isinstance(base, ast.Name) and base.id in _OTHER_RECORDS:
        return False
    if owners.get(node.attr) == "state":
        return isinstance(base, ast.Name) and base.id == "state"
    return True


def _field_of(node: ast.AST, names: set[str], owners: dict[str, str]) -> str | None:
    """The field an expression's value is, through any indexing: ``state.field``, ``state.field[i][j]``."""
    while isinstance(node, ast.Subscript):
        node = node.value
    return node.attr if _is_field(node, names, owners) else None


def aliases() -> dict[str, str]:
    """gauntpy's other names for a field or part of one: ``wrap_h``, which ram_map calls a bit of
    level_flags_4, and ``pending_character``, the same word as ``character``."""
    found = {}
    for name, reason in ram_map.UNCOMPARED.items():
        match = re.match(r"^(?:a bit of|the same word as) (\w+)\b", reason)
        if match:
            found[name] = match.group(1)
    return found


def _decided(condition: ast.AST) -> list[ast.AST]:
    """The nodes a condition decides on: through arithmetic, comparisons and bit tests, as a
    branch on a register, but not into an index (``TABLE[x]`` tests the table's value) nor into
    a call's arguments (``f(x)`` tests what f returns; a helper testing x is ``Helpers.tests``)."""
    found, pending = [], [condition]
    while pending:
        n = pending.pop()
        found.append(n)
        if isinstance(n, ast.Subscript):
            pending.append(n.value)
        elif isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id in _CONVERSIONS:
                pending.extend(n.args)
            else:
                pending.append(n.func)
        else:
            pending.extend(ast.iter_child_nodes(n))
    return found


def _called(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        func = node.func
        return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    return None


def _parameters(node: ast.AST) -> list[str]:
    arguments = node.args
    return [a.arg for a in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)]


class Helpers:
    """What gauntpy's helpers (functions naming no routine) do with their inputs, by name.

    ``returns``: the fields a helper reads, which a condition on what it returns tests.
    ``properties``: the helpers read as attributes (``player.active``), which return the same way.
    ``passes``: each helper's parameters and those its return value is computed from
    (``_u16(x)`` returns x), so what a caller passes there its result carries.
    ``tests``: the parameters a function tests, with the routines it names. A field passed there
    is tested by a caller that shares a routine with it (a ``part`` is a piece of the same body)
    or by any caller of a helper; a call into another routine's function is that routine's test.
    """

    def __init__(self) -> None:
        self.returns: dict[str, set[str]] = defaultdict(set)
        self.properties: set[str] = set()
        self.passes: dict[str, tuple[list[str], set[str]]] = {}
        self.tests: dict[str, tuple[list[str], set[str], frozenset[str]]] = {}
        self.caller: frozenset[str] = frozenset()

    def arguments(self, call: ast.Call, parameters: list[str]) -> list[tuple[str | None, ast.AST]]:
        """Each argument of a call with the parameter it binds."""
        offset = 1 if parameters[:1] == ["self"] else 0
        passed = [(parameters[i + offset] if i + offset < len(parameters) else None, arg)
                  for i, arg in enumerate(call.args)]
        return passed + [(keyword.arg, keyword.value) for keyword in call.keywords]

    def through_call(self, call: ast.AST, carried_by) -> set[str]:
        """The fields a condition on this call tests: what it reads, and what it is passed to test."""
        name = _called(call)
        if not name:
            return set()
        found = set(self.returns.get(name, ()))
        if name in self.tests and (not self.tests[name][2] or self.tests[name][2] & self.caller):
            parameters, tested, _ = self.tests[name]
            for parameter, arg in self.arguments(call, parameters):
                if parameter in tested:
                    found |= carried_by(arg)
        return found


def function_access(node: ast.AST, names: set[str], helpers: Helpers | None = None
                    ) -> dict[str, set[str]]:
    """The fields one function's body reads, writes and tests.

    A local computed from a field, or a loop variable over one, carries it (``flags =
    state.level_flags & 4`` then ``if flags``), and so does a parameter, as ``@name``: a test of
    it is a test of what the caller passed. A call to a helper carries what ``helpers`` says it
    reads, and in a call a helper tests its argument, the argument is tested.
    """
    alias = aliases()
    names = names | set(alias)
    owners = _owners()
    helpers = helpers or Helpers()
    found: dict[str, set[str]] = defaultdict(set)
    tested: set[int] = set()
    written: set[int] = set()
    carried: dict[str, set[str]] = defaultdict(set)
    for parameter in _parameters(node):
        carried[parameter].add(f"@{parameter}")

    def carried_by(value: ast.AST) -> set[str]:
        """What a value is computed from, as the ROM side follows a register: through arithmetic
        and bit operations, not through an index (a table looked up by a field is the table's
        value) and not through a call's arguments (what a helper returns carries what it reads),
        but through a builtin that only converts its argument (``bool(powers & MAGIC)``)."""
        fields = set()
        pending = [value]
        while pending:
            n = pending.pop()
            if _is_field(n, names, owners):
                fields.add(n.attr)
                continue
            if isinstance(n, ast.Attribute) and n.attr in helpers.properties:
                fields |= helpers.returns.get(n.attr, set())
            if isinstance(n, ast.Name):
                fields |= carried.get(n.id, set())
            elif isinstance(n, ast.Subscript):
                pending.append(n.value)
                continue
            elif isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name) and n.func.id in _CONVERSIONS:
                    pending.extend(n.args)
                    continue
                fields |= helpers.returns.get(_called(n) or "", set())
                if (name := _called(n)) in helpers.passes:
                    parameters, returned = helpers.passes[name]
                    pending.extend(arg for parameter, arg in helpers.arguments(n, parameters) if parameter in returned)
                continue
            pending.extend(ast.iter_child_nodes(n))
        return fields

    for _ in range(2):                          # twice: a local computed from a later one
        for child in ast.walk(node):
            value, targets = None, []
            if isinstance(child, ast.Assign):
                value, targets = child.value, child.targets
            elif isinstance(child, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and child.value is not None:
                value, targets = child.value, [child.target]
            elif isinstance(child, (ast.For, ast.comprehension)):
                value, targets = child.iter, [child.target]
                if (isinstance(value, ast.Call) and _called(value) == "enumerate" and value.args
                        and isinstance(child.target, ast.Tuple) and len(child.target.elts) == 2):
                    value, targets = value.args[0], [child.target.elts[1]]   # the element, not the index
            if value is None:
                continue
            fields = carried_by(value)
            pending = list(targets)
            while pending:                      # the names bound: ``x``, ``a, b``, ``*rest``
                target = pending.pop()
                if isinstance(target, ast.Name):
                    carried[target.id] |= fields
                elif isinstance(target, (ast.Tuple, ast.List)):
                    pending.extend(target.elts)
                elif isinstance(target, ast.Starred):
                    pending.append(target.value)
    # A local bound to a field itself (``flags = state.secret_tricks_flags``, ``for row in
    # state.table``) is that list: an element stored through it is stored in the field.
    aliased: dict[str, str] = {}
    for child in ast.walk(node):
        if (isinstance(child, ast.Assign) and len(child.targets) == 1 and isinstance(child.targets[0], ast.Name)
                and (field := _field_of(child.value, names, owners))):
            aliased[child.targets[0].id] = field
        elif (isinstance(child, (ast.For, ast.comprehension)) and isinstance(child.target, ast.Name)
              and (field := _field_of(child.iter, names, owners))):
            aliased[child.target.id] = field

    def stored_in(target: ast.AST) -> str | None:
        field = _field_of(target, names, owners)
        if field or not isinstance(target, ast.Subscript):
            return field
        while isinstance(target, ast.Subscript):
            target = target.value
        return aliased.get(target.id) if isinstance(target, ast.Name) else None

    for child in ast.walk(node):
        conditions = []
        if isinstance(child, (ast.If, ast.While, ast.IfExp)):
            conditions.append(child.test)
        elif isinstance(child, ast.comprehension):
            conditions.extend(child.ifs)
        elif isinstance(child, ast.Compare) or (isinstance(child, ast.UnaryOp) and isinstance(child.op, ast.Not)):
            conditions.append(child)
        elif isinstance(child, ast.BoolOp):
            conditions.extend(child.values[:-1])     # ``a or b`` as a value: b is the result, a the test
        elif _called(child) in ("min", "max", "abs") and isinstance(child.func, ast.Name):
            conditions.extend(child.args)        # a clamp is a compare and a branch in the ROM
        if (isinstance(child, (ast.For, ast.comprehension)) and isinstance(child.iter, ast.Call)
                and isinstance(child.iter.func, ast.Name) and child.iter.func.id == "range"):
            conditions.extend(child.iter.args)   # a loop's bound is the ROM's compare of its counter
        for condition in conditions:
            decided = _decided(condition)
            tested.update(id(n) for n in decided if isinstance(n, ast.Attribute))
            bases = {id(n.value) for n in decided if isinstance(n, ast.Attribute)}
            for n in decided:
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and id(n) not in bases:
                    for field in carried.get(n.id, ()):
                        found[field].add("test")
                for field in helpers.through_call(n, carried_by):
                    found[field].add("test")
                if isinstance(n, ast.Attribute) and n.attr in helpers.properties:
                    for field in helpers.returns.get(n.attr, ()):
                        found[field].add("test")
        if isinstance(child, ast.Call):
            # A helper that tests what it is passed tests the field passed, wherever it is called.
            for field in helpers.through_call(child, carried_by) - set(helpers.returns.get(_called(child) or "", ())):
                found[field].add("test")
        targets: list[ast.AST] = []
        if isinstance(child, ast.Assign):
            targets = child.targets
        elif isinstance(child, (ast.AugAssign, ast.AnnAssign)):
            targets = [child.target]
        elif isinstance(child, ast.Delete):
            targets = child.targets
        elif isinstance(child, (ast.For, ast.comprehension)):
            targets = [child.target]
        for target in targets:
            for part in ast.walk(target):
                if isinstance(part, ast.Starred):
                    continue
                if isinstance(part, (ast.Attribute, ast.Subscript)):
                    field = stored_in(part)
                    if field:
                        found[field].add("write")
                        written.add(id(part))
                        if isinstance(child, ast.AugAssign):
                            found[field].add("read")
        if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                and child.func.attr in _MUTATORS):
            base = child.func.value
            field = _field_of(base, names, owners) or (aliased.get(base.id) if isinstance(base, ast.Name) else None)
            if field:
                found[field].add("write")
    for child in ast.walk(node):
        if _is_field(child, names, owners) and id(child) not in written:
            found[child.attr].add("test" if id(child) in tested else "read")
    for name, field in alias.items():
        if name in found:
            found[field] |= found.pop(name)
    returned = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Return) and child.value is not None:
            returned |= {f[1:] for f in carried_by(child.value) if f[0] == "@"}
    if returned:
        found["^return"] = returned                # the parameters the result carries: Helpers.passes
    return found


def python_access(names: set[str]) -> dict[str, dict[str, set[str]]]:
    """Every gauntpy.game function's fields by mode, ``@`` parameters left out."""
    functions = {f.symbol: f for f in rom_crosswalk.load_python_inventory(_REPO)}
    trees: dict[Path, ast.Module] = {}
    nodes = {}
    for symbol, function in functions.items():
        path = _SOURCE / function.path
        tree = trees.setdefault(path, ast.parse(path.read_text(encoding="utf-8")))
        node = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.lineno == function.line), None)
        if node is not None:
            nodes[symbol] = node
    helpers = Helpers()
    found = {}
    for _ in range(3):                          # helpers calling helpers: settle it in a few passes
        found = {}
        for symbol, node in nodes.items():
            helpers.caller = frozenset(functions[symbol].refs)
            found[symbol] = {} if symbol in _BY_ADDRESS else function_access(node, names, helpers)
        settled = Helpers()
        for symbol, used in found.items():
            name = symbol.rsplit(".", 1)[-1]
            routines = frozenset(functions[symbol].refs)
            if not routines:          # a routine's result is a register the ROM side drops at the call
                settled.passes[name] = (_parameters(nodes[symbol]), set(used.get("^return", ())))
                settled.returns[name] |= {f for f, modes in used.items() if modes - {"write"} and f[0] not in "@^"}
                if any(isinstance(d, ast.Name) and d.id == "property" for d in nodes[symbol].decorator_list):
                    settled.properties.add(name)
            tested = {f[1:] for f, modes in used.items() if f[0] == "@" and "test" in modes}
            previous = settled.tests.get(name, ([], set(), frozenset()))
            settled.tests[name] = (_parameters(nodes[symbol]), previous[1] | tested, previous[2] | routines)
        helpers = settled
    return {symbol: {f: modes for f, modes in used.items() if f[0] not in "@^"} for symbol, used in found.items()}


def _with_helpers(graph, refs, start: str) -> set[str]:
    """A function and the helpers it reaches without passing through another routine's function.

    Only gauntpy.game's: a method name the call graph matches in the host (``wait_for_vblank``)
    is the shell's, not the game's body.
    """
    found, pending = {start}, list(graph.get(start, ()))
    while pending:
        symbol = pending.pop()
        if symbol in found or refs.get(symbol) or not symbol.startswith("gauntpy.game."):
            continue
        found.add(symbol)
        pending.extend(graph.get(symbol, ()))
    return found


# --- the comparison ------------------------------------------------------------------------------

def _row_fields(row: dict[str, str], fields: dict[int, str], arrays: dict[int, str]) -> set[str]:
    address, size = int(row["address"], 16), int(row["size"])
    if row["indexed"] == "1":
        return {arrays[address]} if address in arrays else set()
    return {fields[byte] for byte in range(address, address + size) if byte in fields}


def sites(routine: str, field: str) -> list[str]:
    """The ROM instructions behind one routine's access to one field, disassembled."""
    import capstone

    roms = rom_crosswalk.load_rom_inventory(_REPO)
    fields, arrays = field_bytes(), field_bytes(arrays=True)
    entries = sorted(rom.address for rom in roms.values() if rom.image == "game")
    image = (_REPO / "row76.bin").read_bytes()
    decoder = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_BIG_ENDIAN | capstone.CS_MODE_M68K_010)
    found = []
    with _ACCESS.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            root, at = int(row["root"], 16), int(row["at"], 16)
            owner = f"game:0x{entries[bisect.bisect_right(entries, root) - 1]:X}"
            if owner != routine or field not in _row_fields(row, fields, arrays):
                continue
            code = image[at - _GAME[0]:at - _GAME[0] + 10]
            decoded = next(decoder.disasm(code, at))
            found.append(f"0x{at:X} {row['mode']:5s} {decoded.mnemonic} {decoded.op_str}")
    return found


def _context():
    roms = rom_crosswalk.load_rom_inventory(_REPO)
    names = {entry[1] for entry in ram_map.FIELDS + ram_map.CONVERTED}
    graph, refs, _ = rom_callgraph.python_graph()
    implementers: dict[str, list[str]] = defaultdict(list)
    for symbol, routines in refs.items():
        for routine in routines:
            implementers[routine].append(symbol)
    return roms, names, graph, refs, implementers


def why(routine: str, field: str) -> list[str]:
    """The Python functions naming a routine, and their helpers, that touch one field, and how."""
    _, names, graph, refs, implementers = _context()
    access = python_access(names)
    found = []
    for start in sorted(implementers.get(routine, ())):
        for symbol in sorted(_with_helpers(graph, refs, start)):
            used = access.get(symbol, {}).get(field)
            if used:
                found.append(f"{','.join(sorted(used)):16s} {symbol.removeprefix('gauntpy.game.')}"
                             + ("" if symbol == start else f"  (helper of {start.removeprefix('gauntpy.game.')})"))
    return found


def compare(modes: tuple[str, ...] = _CHECKED) -> tuple[list[dict[str, str]], int]:
    roms, names, graph, refs, implementers = _context()
    theirs_by_routine, untied, reads_by_routine = rom_access(roms)
    ours_by_symbol = python_access(names)
    calls = rom_callgraph.rom_calls(roms)
    # The call graph's differences, which its review explains. What a call gauntpy leaves out
    # would touch, the routine's functions may touch inline; what a routine's own access may have
    # moved into is a function gauntpy calls and the ROM does not.
    missing_calls: dict[str, set[str]] = defaultdict(set)
    extra_calls: dict[str, set[str]] = defaultdict(set)
    for row in rom_callgraph.compare():
        if row["kind"] in ("missing", "extra"):
            (missing_calls if row["kind"] == "missing" else extra_calls)[row["routine"]].add(row["callee"])

    def ours(symbols) -> dict[str, set[str]]:
        found_here: dict[str, set[str]] = defaultdict(set)
        for symbol in {helper for start in symbols for helper in _with_helpers(graph, refs, start)}:
            for field, used in ours_by_symbol.get(symbol, {}).items():
                found_here[field] |= used
        return found_here

    found = []
    # Missing: R's own access, against every function naming R, the routines merged with it into
    # one function, and the functions of the calls only gauntpy makes.
    for ref, rom in sorted(roms.items(), key=lambda item: item[1].address):
        if rom.image != "game" or ref not in implementers:
            continue
        merged = {routine for symbol in implementers[ref] for routine in refs[symbol]}
        extra = {callee for routine in merged for callee in extra_calls.get(routine, ())}
        reached = ours({symbol for routine in merged | extra for symbol in implementers.get(routine, ())})
        own = theirs_by_routine.get(ref, {})

        def unmatched(field: str, mode: str) -> bool:
            if mode != "read":
                return not _MATCHED[mode] & reached.get(field, set())
            # A read is missing where an instruction reads the field and gauntpy reads none of
            # the fields that instruction reads with it.
            return any(not any(_MATCHED[mode] & reached.get(other, set()) for other in together)
                       for together in reads_by_routine[ref][field])

        for mode in modes:
            for field in sorted(f for f, used in own.items() if mode in used and unmatched(f, mode)):
                found.append({"routine": ref, "name": rom.name, "kind": "missing", "mode": mode, "field": field})
    # Extra: one function's access, with its helpers, against the routines it names, what they
    # call that gauntpy leaves out, and the routines gauntpy has no function for under those.
    for symbol, routines in sorted(refs.items()):
        if not routines or not any(routine.startswith("game:") for routine in routines):
            continue
        named = set(routines)
        left_out = {callee for routine in named for callee in missing_calls.get(routine, ())}
        under = rom_callgraph.through_unported(calls, implementers, named | left_out)
        allowed: dict[str, set[str]] = defaultdict(set)
        for routine in named | left_out | {r for r in under if r not in implementers}:
            for field, used in theirs_by_routine.get(routine, {}).items():
                allowed[field] |= used
        mine = ours({symbol})
        first = next(routine for routine in routines if routine.startswith("game:"))
        for mode in modes:
            for field in sorted(f for f, used in mine.items()
                                if mode in used and not _MATCHED[mode] & allowed.get(f, set())):
                found.append({"routine": first, "name": roms[first].name if first in roms else "", "kind": "extra",
                              "mode": mode, "field": field, "symbol": symbol.removeprefix("gauntpy.game.")})
    unique = {(row["routine"], row["kind"], row["mode"], row["field"]): row for row in found}
    return list(unique.values()), untied


def _reviewed() -> dict[tuple[str, str, str, str], str]:
    if not _REVIEW.is_file():
        return {}
    with _REVIEW.open(encoding="utf-8", newline="") as handle:
        return {(row["routine"], row["kind"], row["mode"], row["field"]): row["reason"]
                for row in csv.DictReader(handle)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write-rom", action="store_true", help="regenerate ROM_DATA_ACCESS.csv")
    parser.add_argument("--trace", action="store_true",
                        help="fly check_all's flights with a memory hook to regenerate ROM_DATA_TRACE.csv "
                             "(then --write-rom)")
    parser.add_argument("--check", action="store_true", help="fail on a difference DATA_FLOW_REVIEW.csv lacks")
    parser.add_argument("--all", action="store_true", help="list reviewed differences too")
    parser.add_argument("--prune", action="store_true", help="drop the reviews whose difference has gone")
    parser.add_argument("--sites", nargs=2, metavar=("ROUTINE", "FIELD"),
                        help="print the ROM instructions behind one difference, e.g. game:0x4A7B6 status")
    parser.add_argument("--why", nargs=2, metavar=("ROUTINE", "FIELD"),
                        help="print the Python functions behind one difference")
    args = parser.parse_args(argv)
    if args.sites or args.why:
        for line in sites(*args.sites) if args.sites else why(*args.why):
            print(line)
        return 0
    if args.trace:
        print(f"{write_trace()} traced accesses written to {_TRACE.name}")
    if args.write_rom:
        print(f"{write_rom_access()} ROM accesses written to {_ACCESS.name}")
    found, untied = compare()
    reviewed = _reviewed()
    key = lambda row: (row["routine"], row["kind"], row["mode"], row["field"])  # noqa: E731
    checked = found
    new = [row for row in checked if key(row) not in reviewed]
    stale = set(reviewed) - {key(row) for row in checked}
    for row in found if args.all else new:
        reason = reviewed.get(key(row), "")
        where = f" ({row['symbol']})" if row.get("symbol") else ""
        print(f"{row['kind']:8s} {row['mode']:5s} {row['routine']} {row['name']}: {row['field']}{where}"
              + (f"  | {reason}" if reason else ""))
    for item in sorted(stale):
        print(f"stale review: {' '.join(item)}")
    if args.prune and stale:
        with _REVIEW.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, [row for row in reader if key(row) not in stale]
        with _REVIEW.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"{len(stale)} stale reviews dropped")
        stale = set()
    print(f"{len(checked)} differences, {len(checked) - len(new)} reviewed, {len(new)} new, {len(stale)} stale "
          f"reviews; {untied} ROM accesses name RAM no field covers")
    return 1 if args.check and (new or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
