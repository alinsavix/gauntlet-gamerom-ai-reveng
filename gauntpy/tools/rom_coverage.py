"""Which game-ROM code the lockstep flights execute, and which they never reach.

The map comes from the ROM: radare2 analyses every routine in ``doc/07_function_index.md`` and every
jump-table destination ``doc/generated/generate_control_target_report.py`` decodes, and lists their
basic blocks. A flight then runs with one block hook over the game ROM, recording each translated
block the CPU runs; a mapped block counts as run when its first instruction lies inside one.

    python tools/rom_coverage.py map                      # the blocks, into check_all_out/coverage
    python tools/rom_coverage.py fly NAME -- <game_run options>
    python tools/rom_coverage.py checks                   # run check_all's other checks, recording
    python tools/rom_coverage.py report                   # merge every run so far
    python tools/rom_coverage.py all                      # map, flights, other checks, report

The other checks record through ``rom_exec``: with ``GAUNTPY_ROM_COVERAGE`` set, every ROM machine
hooks the game ROM and its process writes what ran there.

The report counts blocks, not instructions or paths: a block that ran once counts as covered.
Code outside the analysed routines (inline data, unreferenced code) is not in the map.
"""

from __future__ import annotations

import argparse
import bisect
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_REPO = _ROOT.parent
_OUT = _ROOT / "check_all_out" / "coverage"
_MAP = _OUT / "rom_blocks.json"
_GAME = (0x40000, 0x60000)

# Blocks no play of the shipped game can run, each with the reason. The report counts them apart
# so the gaps it lists are ones a comparison could still reach. Add a block only with its proof.
_UNREACHABLE_REASONS = {
    "level 9999": "runs only on the sentinel level 9999 (0x270F): pf_wall_draw 0x5EB72, maze_tile_write_at 0x463C2",
    "no caller": "a stack-argument entry nothing in the game ROM calls or points to",
    "cycling walls": "wall patterns 6 and up reach wall_place_playfield_update only through cycling walls, "
                     "and every maze whose header turns them on (level_flags bit 11) has pattern 3 or lower; "
                     "the random level flags (0x57012) never add it",
    "pf_replace types": "every caller of pf_replace/mob_place_tile passes type 0, or 0x10 from "
                        "maze_convert_walls_to_exits, so the wall, stun, EXITTO6 and object arms never run",
    "maze runs": "no shipped maze encodes these objects in maze_tile_write_at's runs: the level-load check "
                 "decodes all 117 mazes without reaching them, and maze 79 under all four mirrors uses the "
                 "unmirrored writer (0x46012) instead",
    "and zero": "0x4B7BA-0x4B7BE ANDs with zero, so the branch is always taken",
}
_UNREACHABLE = {
    **{a: "level 9999" for a in (0x5EB7C, 0x5EB86, 0x5EB8C, 0x5EB90, 0x5EB96, 0x5EB9A, 0x5EBA0, 0x5EBA6,
                                  0x5EBAC, 0x5EBB2, 0x5EBB6, 0x5EBB8, 0x463CC)},
    **{a: "no caller" for a in (0x5EAC2, 0x5F598, 0x5F7FA, 0x5F880)},
    **{a: "cycling walls" for a in (0x5F22E, 0x5F230, 0x5F236, 0x5F23E, 0x5F246, 0x5F25C, 0x5F260, 0x5F278,
                                     0x5F27A)},
    **{a: "pf_replace types" for a in (0x5F3C6, 0x5F3CE, 0x5F3D6, 0x5F3DC, 0x5F3EC, 0x5F466, 0x5F46E, 0x5F4B2,
                                        0x5F4BC, 0x5F4C4, 0x5F4D6, 0x5F53E, 0x5F542, 0x5F548, 0x5F54A, 0x5F552,
                                        0x5F558, 0x5F58A)},
    **{a: "maze runs" for a in (0x46342, 0x46438, 0x46558, 0x465E8, 0x465F2)},
    **{a: "and zero" for a in (0x4B7C0, 0x4B7CA, 0x4B7D2)},
}


def _r2() -> str:
    for name in ("radare2", "r2"):
        found = shutil.which(name)
        if found and not found.lower().endswith((".bat", ".cmd")):
            return found
    raise SystemExit("rom_coverage: radare2 is not on PATH")


def _roots() -> list[tuple[int, str]]:
    """Every documented game routine, and every jump-table destination, with a name."""
    sys.path.insert(0, str(_REPO / "doc" / "generated"))
    from generate_control_target_report import dispatch_entries, function_rows

    roots = dict(function_rows((_REPO / "doc" / "07_function_index.md").read_text(encoding="utf-8")))
    rom = (_REPO / "row76.bin").read_bytes()
    for address, label in dispatch_entries(rom):
        roots.setdefault(address, label)
    return sorted(roots.items())


def build_map() -> dict:
    """Ask radare2 for each root's basic blocks; a block shared by two roots belongs to the first."""
    roots = _roots()
    # The loader declares each routine with af+ and no blocks: clear that before analysing.
    script = "\n".join(f"af- {a:#x}\naf @ {a:#x}\n?e ROOT {a:#x}\nafbj @ {a:#x}" for a, _ in roots)
    with tempfile.TemporaryDirectory() as work:
        commands = Path(work) / "blocks.r2"
        commands.write_text(script + "\n", encoding="ascii")
        out = subprocess.run(
            [_r2(), "-q", "-n", "-e", "scr.color=0", "-e", "asm.flags=false",
             "-i", str(_REPO / "doc" / "gauntlet_loader.r2"), "-i", str(commands), "-c", "q", "malloc://1"],
            cwd=_REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
            env={**os.environ, "PYTHONUTF8": "1"},
        ).stdout
    names = dict(roots)
    routines, owner, current = [], {}, None
    for line in out.splitlines():
        if line.startswith("ROOT "):
            current = int(line.split()[1], 16)
            continue
        if current is None or not line.startswith("["):
            continue
        blocks = []
        for block in json.loads(line):
            start, size = block["addr"], block["size"]
            if _GAME[0] <= start < _GAME[1] and start not in owner:
                owner[start] = current
                blocks.append([start, size])
        routines.append({"entry": current, "name": names[current], "blocks": sorted(blocks)})
        current = None
    return {"routines": routines}


def _flight(name: str, argv: list[str]) -> dict:
    """Fly one game_run flight with a self-removing hook on every mapped block."""
    sys.path.insert(0, str(_HERE))
    import faulthandler

    faulthandler.disable()
    import game_run
    import unicorn

    parser = argparse.ArgumentParser()
    for flag in ("--warp", "--rich", "--dragon", "--secret", "--stall", "--powers", "--walls", "--thief", "--potions", "--shoot", "--tricks"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--pilot", type=int, default=0)       # as game_run.py: none, attract untouched
    parser.add_argument("--coins", type=int)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--frames", type=int, default=30000)
    parser.add_argument("--settings", type=lambda text: int(text, 0))
    parser.add_argument("--pricing", type=lambda text: int(text, 0))
    args = parser.parse_args(argv)

    ran: set[tuple[int, int]] = set()

    # One block hook over the game ROM costs little; thousands of per-address code hooks cost
    # in proportion to their number on every instrumented instruction.
    def hit(uc, address, size, data):
        ran.add((address, size))

    # The hook goes in before the harness boots the ROM, so boot code counts too.
    boot = game_run.Lockstep._boot_rom

    def hooked_boot(self, seed):
        self.machine.cpu.hook_add(unicorn.UC_HOOK_BLOCK, hit, begin=_GAME[0], end=_GAME[1] - 1)
        self.machine.cpu.ctl_flush_tb()
        boot(self, seed)

    game_run.Lockstep._boot_rom = hooked_boot
    lockstep = game_run.Lockstep(args.seed, args.settings, args.pricing)
    try:
        frame, found = game_run._fly(lockstep, args.frames, False, args.seed, args.pilot, args.warp, args.coins,
                                     args.rich, args.dragon, args.secret, args.stall, args.powers, args.walls,
                                     args.thief, args.potions, args.shoot, args.tricks)
    finally:
        lockstep.close()
    return {"name": name, "argv": argv, "frames": frame, "differences": found[:3], "ran": sorted(ran)}


def report(runs: list[dict], show: int, routines: list[dict] | None = None,
           unreachable: dict[int, str] | None = None) -> str:
    """Merge flight runs over the block map, routine by routine; known-unreachable blocks apart."""
    if unreachable is None:
        unreachable = _UNREACHABLE
    if routines is None:
        routines = json.loads(_MAP.read_text())["routines"]
    # A translated block can run on across several mapped blocks: each mapped block whose first
    # instruction lies inside one that ran counts as run.
    spans = sorted({(a, a + size) for run in runs for a, size in run["ran"]})
    starts = sorted(s for r in routines for s, _ in r["blocks"])
    ran: set[int] = set()
    for begin, end in spans:
        lo = bisect.bisect_left(starts, begin)
        hi = bisect.bisect_left(starts, end)
        ran.update(starts[lo:hi])
    total = sum(len(r["blocks"]) for r in routines)
    covered = sum(1 for r in routines for start, _ in r["blocks"] if start in ran)
    dead = {s for r in routines for s, _ in r["blocks"] if s in unreachable and s not in ran}
    reachable = total - len(dead)
    lines = [f"{len(runs)} recorded runs; {covered} of {total} blocks run ({100 * covered / max(total, 1):.1f}%)",
             f"{len(dead)} blocks known unreachable; {covered} of the {reachable} others run "
             f"({100 * covered / max(reachable, 1):.1f}%)",
             f"{sum(1 for r in routines if any(s in ran for s, _ in r['blocks']))} of {len(routines)} routines entered"]
    never = [r for r in routines if r["blocks"] and not any(s in ran or s in dead for s, _ in r["blocks"])]
    lines.append(f"\nNever entered ({len(never)}):")
    lines += [f"  {r['entry']:#x} {r['name']} ({len(r['blocks'])} blocks)" for r in never]
    partial = []
    for r in routines:
        missed = [s for s, _ in r["blocks"] if s not in ran and s not in dead]
        if missed and len(missed) < len(r["blocks"]):
            partial.append((len(missed), r, missed))
    partial.sort(key=lambda item: -item[0])
    lines.append(f"\nEntered, with blocks never run ({len(partial)} routines; most missed first):")
    for count, r, missed in partial[:show]:
        lines.append(f"  {r['entry']:#x} {r['name']}: {count} of {len(r['blocks'])} missed: "
                     + " ".join(f"{s:#x}" for s in missed[:12]) + (" ..." if len(missed) > 12 else ""))
    return "\n".join(lines)


def _runs() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(_OUT.glob("run_*.json"))]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("map", "fly", "checks", "report", "all"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("--show", type=int, default=60, help="partly covered routines to list")
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    _OUT.mkdir(parents=True, exist_ok=True)
    if args.command in ("map", "all"):
        mapping = build_map()
        _MAP.write_text(json.dumps(mapping))
        print(f"mapped {sum(len(r['blocks']) for r in mapping['routines'])} blocks in "
              f"{len(mapping['routines'])} routines")
    if args.command == "fly":
        rest = args.rest[1:] if args.rest[:1] == ["--"] else args.rest
        run = _flight(args.name, rest)
        (_OUT / f"run_{args.name}.json").write_text(json.dumps(run))
        print(f"{args.name}: {run['frames']} frames, {len(run['ran'])} translated blocks run"
              + (f", stopped: {run['differences'][0]}" if run["differences"] else ""))
    if args.command == "all":
        sys.path.insert(0, str(_HERE))
        from check_all import _FLIGHTS
        from jobs import default_jobs

        for stale in _OUT.glob("run_*.json"):
            if not stale.name.startswith("run_proc_"):
                stale.unlink()
        names = ["_".join(a.lstrip("-") for a in flight) for flight in _FLIGHTS]
        with concurrent.futures.ThreadPoolExecutor(default_jobs()) as pool:
            for result in pool.map(lambda pair: subprocess.run(
                    [sys.executable, "-X", "utf8", str(Path(__file__)), "fly", pair[0], "--", *pair[1]],
                    capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
                    env={**os.environ, "PYTHONPATH": os.pathsep.join((str(_ROOT / "src"), str(_HERE)))}),
                    zip(names, _FLIGHTS)):
                print((result.stdout.strip().splitlines() or [result.stderr.strip()[-300:]])[-1])
    if args.command in ("checks", "all"):
        # Every other ROM comparison, recorded by rom_exec's own hook in each of its processes.
        for stale in _OUT.glob("run_proc_*.json"):
            stale.unlink()
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(_HERE / "check_all.py"), "--flights", "0"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
            env={**os.environ, "GAUNTPY_ROM_COVERAGE": str(_OUT)})
        print((result.stdout.strip().splitlines() or [result.stderr.strip()[-300:]])[-1])
    if args.command in ("report", "all", "checks"):
        text = report(_runs(), args.show)
        (_OUT / "report.txt").write_text(text + "\n", encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
