"""Run every ROM comparison at once and report one line each.

    python tools/check_all.py               # every tool, the demo and screen captures if present
    python tools/check_all.py --flights 6   # and the first six lockstep flights of 30,000 frames
    python tools/check_all.py --affected    # and the flights the working tree's changes can reach
    python tools/check_all.py --affected --game-only   # the same, a harness change set aside
    python tools/check_all.py --flights 50 --coverage   # recording what ROM code each runs
    python tools/check_all.py --new-seeds 300 --first-seed 10000   # only flights, on seeds of their own

``--coverage`` flies each flight through ``rom_coverage.py fly``, which records its blocks, and
runs the other checks with ``GAUNTPY_ROM_COVERAGE`` set, all into ``check_all_out/coverage``, so
``rom_coverage.py all`` keeps every flight and check inside the one budget.

``--affected REV`` asks ``affected.py`` which checks and standing flights run the ROM routines the
changes since ``REV`` (HEAD by default) model, from the coverage ``rom_coverage.py`` recorded.

``--new-seeds N`` flies the standing flights' pilots and settings in turn on N seeds counted from
``--first-seed``, to look for a difference the standing seeds never meet. Give each search a first
seed past the last one's; HANDOFF.md says which have been flown.

It keeps at most ``--jobs`` processes busy (``GAUNTPY_JOBS``, a quarter of the logical
CPUs unless set; see ``jobs.py``). The slowest tools get a share of that budget for their
own workers and start first; the rest take one each. Every case runs exactly as it does
when the tool is started by hand. The exit status is 1 when any tool reports a difference
or fails, and each tool's full output goes to ``--out``.

A run of all the flights also records which of gauntpy's own statements the comparisons run, those
of the tests that execute the ROM included, and ends by failing on any nothing runs that
``PYTHON_COVERAGE_REVIEW.csv`` gives no reason for (``python_coverage.py``).

Needs GEX_ROM_DIR and the ROMs ``rom_exec.py`` needs.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import python_coverage  # noqa: E402
from jobs import default_jobs  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
_TRACES = _ROOT / "traces" / "mame"
_SCREENS = _TRACES / "screens"     # screen_check.py's MAME captures
_COVERAGE = _ROOT / "check_all_out" / "coverage"      # where rom_coverage.py records runs
# Flights that between them reach deaths, initials, second games, doors and deep levels, and
# from the twelfth on other operator settings and free play.
_FLIGHTS = (
    ("--pilot", "1", "--warp", "--seed", "141"),
    ("--pilot", "2", "--warp", "--seed", "142"),
    ("--pilot", "3", "--warp", "--seed", "143"),
    ("--pilot", "4", "--warp", "--seed", "144"),
    ("--pilot", "2", "--coins", "2", "--rich", "--seed", "145"),
    ("--pilot", "3", "--coins", "2", "--rich", "--warp", "--seed", "146"),
    ("--pilot", "4", "--coins", "1", "--warp", "--seed", "89"),
    ("--pilot", "1", "--coins", "2", "--warp", "--seed", "85"),
    ("--pilot", "2", "--warp", "--seed", "201", "--settings", "0x60FF"),
    ("--pilot", "3", "--warp", "--seed", "202", "--settings", "0x6000"),
    ("--pilot", "2", "--coins", "2", "--rich", "--seed", "203", "--settings", "0x6C90"),
    ("--pilot", "4", "--warp", "--seed", "204", "--settings", "0x6390"),
    ("--pilot", "2", "--coins", "2", "--rich", "--warp", "--seed", "205", "--settings", "0x0090"),
    ("--pilot", "3", "--warp", "--seed", "206", "--pricing", "0"),
    ("--pilot", "4", "--coins", "2", "--rich", "--warp", "--seed", "209", "--pricing", "0"),
    ("--pilot", "2", "--dragon", "--seed", "314"),       # shoots the dragon (311 stopped landing hits)
    ("--pilot", "4", "--dragon", "--seed", "317"),       # a hero stunned by another's shot
    ("--pilot", "4", "--secret", "--warp", "--seed", "316"),
    ("--pilot", "2", "--secret", "--warp", "--coins", "2", "--seed", "403"),
    ("--pilot", "2", "--stall", "--powers", "--coins", "2", "--seed", "401"),
    ("--pilot", "3", "--walls", "--coins", "2", "--rich", "--seed", "402"),
    ("--pilot", "2", "--thief", "--seed", "516"),        # the thief dodges shots and takes transporters
    ("--pilot", "1", "--thief", "--seed", "508"),        # a thief's placeholder over a hero, who transports on
    ("--pilot", "2", "--thief", "--seed", "511"),        # landing on acid and Death for tricks 1 and 2
    ("--pilot", "4", "--thief", "--seed", "514"),        # a trick 3 win, and a thief squeezing past row 0
    ("--frames", "60000"),                               # attract, never coined: demo, messages, legend
    ("--pilot", "2", "--potions", "--seed", "605"),      # potions beside the dragon; "all your powers"
    ("--pilot", "3", "--potions", "--seed", "603"),      # the dragon stunned, woken and stunned again
    ("--pilot", "1", "--shoot", "--seed", "701"),        # walls that vanish at the first shot
    ("--pilot", "2", "--shoot", "--seed", "705"),        # shot treasure, bags and food
    ("--pilot", "2", "--tricks", "--seed", "802"),       # the keys and multiplayer tricks live
    ("--pilot", "3", "--tricks", "--seed", "803"),       # IT tags the hero who holds it
    ("--pilot", "3", "--tricks", "--seed", "808"),       # food shot on the watch-what-you-shoot level
    ("--pilot", "4", "--tricks", "--seed", "809"),       # poisoned food on the diet level
    ("--pilot", "3", "--hoard", "--seed", "903"),        # pickups into a full or nearly full inventory
    ("--pilot", "3", "--shove", "--seed", "923"),        # a hero meets the thief's placeholder over a hero
    ("--pilot", "4", "--tricks", "--seed", "814"),       # random food on the diet level
    ("--pilot", "3", "--hoard", "--seed", "905"),        # a Wizard's Repulse; a dead hero keeps its Death count
    ("--pilot", "3", "--tricks", "--seed", "818"),       # the dragon trick, potions on trick 12, food on trick 5
    ("--pilot", "2", "--rooms", "--seed", "1001"),       # secret-room tasks 0x5A and 0x5D
    ("--pilot", "3", "--edges", "--coins", "2", "--seed", "1201"),   # health floors, attract input, 2,000 games
    ("--pilot", "2", "--edges", "--coins", "2", "--seed", "1202", "--settings", "0x6890"),  # the thief's floor
    ("--pilot", "2", "--warp", "--seed", "1203", "--settings", "0x6890"),  # a treasure countdown with speech off
    ("--pilot", "1", "--seam", "--seed", "1304"),     # the thief waits on row 1 for a hero across the seam
    ("--pilot", "1", "--seam", "--seed", "1305"),     # a hero record the thief left with no position (5199)
    ("--pilot", "2", "--edges", "--coins", "2", "--pricing", "0", "--seed", "1403"),  # free play's attract arms
    ("--pilot", "2", "--edges", "--coins", "2", "--pricing", "0", "--seed", "1405"),  # and a start from select
    ("--pilot", "2", "--warp", "--lose", "--seed", "1502"),   # a hero lands on a lost hero; records traded
    ("--pilot", "2", "--warp", "--lose", "--seed", "1505"),   # a lost hero plays on from the open corner
    ("--pilot", "4", "--it", "--seed", "1603"),               # IT tags a hero while another holds it
)


# These share their cases between workers; the rest run in one process each.
_HEAVY = {"level loads", "secret rooms", "name entry", "thief", "sweep reflect", "sweep shots", "sweep exits",
          "sweep routes", "screens", "altered states", "single routines",
          "tests that run the ROM"}


class _Budget:
    """A count of busy processes that a check holds while it runs, handed out in turn."""

    def __init__(self, slots: int) -> None:
        self.free = slots
        self.ready = threading.Condition()
        self.issued = 0
        self.serving = 0

    def take(self, slots: int) -> None:
        with self.ready:
            ticket = self.issued
            self.issued += 1
            self.ready.wait_for(lambda: self.serving == ticket and self.free >= slots)
            self.free -= slots
            self.serving += 1
            self.ready.notify_all()

    def give(self, slots: int) -> None:
        with self.ready:
            self.free += slots
            self.ready.notify_all()


def flight_name(flight: tuple[str, ...]) -> str:
    """The name ``rom_coverage.py`` files a flight's run under."""
    return "_".join(argument.lstrip("-") for argument in flight)


def new_flights(count: int, first_seed: int) -> list[tuple[str, ...]]:
    """``count`` flights: each kind of standing flight in turn, every one on a new seed."""
    kinds = []
    for flight in _FLIGHTS:
        if "--seed" not in flight:             # attract without a pilot draws nothing from a seed
            continue
        at = flight.index("--seed")
        kind = flight[:at] + flight[at + 2:]
        if kind not in kinds:
            kinds.append(kind)
    return [(*kinds[index % len(kinds)], "--seed", str(first_seed + index)) for index in range(count)]


def _checks(flights: list[int], coverage: Path | None = None) -> list[tuple[str, list[str]]]:
    checks = [
        ("level loads", ["level_load_check.py"]),
        ("name entry", ["name_entry_check.py"]),
        ("forcefields", ["forcefield_check.py"]),
        ("secret rooms", ["secret_check.py"]),
        ("thief", ["thief_walk.py"]),
        ("dragon", ["dragon_walk.py"]),
        ("altered states", ["state_fuzz.py"]),
        ("single routines", ["routine_fuzz.py"]),
        ("ram widths", ["ram_widths.py", "--check"]),
    ]
    checks += [(f"sweep {sweep}", ["rom_sweeps.py", sweep])
               for sweep in ("walk", "scan", "routes", "reflect", "exits", "shots", "landings", "pushes", "camera",
                             "marches", "floors", "dragonaim")]
    demos = (("none", _TRACES / "demo-state" / "20261031" / "trace.txt"),
             *((poke, _TRACES / "poked" / f"{poke}.txt") for poke in ("families", "lobbers", "death")))
    checks += [(f"demo {poke}", ["demo_compare.py", "compare", str(trace), "--poke", poke])
               for poke, trace in demos if trace.is_file()]
    if any(_SCREENS.glob("*/trace.txt")):
        checks.append(("screens", ["screen_check.py", "compare", "--all"]))
    for index in flights:
        name = f"flight {' '.join(_FLIGHTS[index])}"
        if coverage is None:
            checks.append((name, ["game_run.py", "--frames", "30000", *_FLIGHTS[index]]))
        else:
            checks.append((name, ["rom_coverage.py", "fly", flight_name(_FLIGHTS[index]), "--", *_FLIGHTS[index]]))
    return checks


def _rom_tests() -> list[str]:
    """The test files that reach for something that runs the ROM. Which of their tests do is found out as they run."""
    tools = ("rom_exec", "unicorn", "game_run", "_walk", "_check")
    return [f"tests/{path.name}" for path in sorted((_ROOT / "tests").glob("test_*.py"))
            if any(tool in path.read_text(encoding="utf-8") for tool in tools)]


def _run(name: str, argv: list[str], out: Path, budget: _Budget, slots: int,
         coverage: Path | None = None, lines: bool = False) -> tuple[str, int, float, str]:
    budget.take(slots)
    try:
        return _run_one(name, argv, out, slots, coverage, lines)
    finally:
        budget.give(slots)


def _run_one(name: str, argv: list[str], out: Path, slots: int,
             coverage: Path | None = None, lines: bool = False) -> tuple[str, int, float, str]:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(_ROOT / "src"), str(_ROOT / "tools"))),
           "GAUNTPY_JOBS": str(slots), "GAUNTPY_CHECK": name}
    if coverage is not None and argv[0] != "rom_coverage.py":
        # A flight records through its own block hook; the other checks through rom_exec's.
        env["GAUNTPY_ROM_COVERAGE"] = str(coverage)
    command = [str(_ROOT / "tools" / argv[0]), *argv[1:]]
    if argv[0] == "pytest":
        env["GAUNTPY_TEST_LINES"] = str(python_coverage.OUT)
        command = ["-m", "pytest", "-q", "-p", "python_coverage", "-p", "no:cacheprovider", *argv[1:]]
    elif lines:
        env["GAUNTPY_LINE_COVERAGE"] = str(python_coverage.OUT)
        env["PYTHONPATH"] = os.pathsep.join((str(_ROOT / "tools" / "record_lines"), env["PYTHONPATH"]))
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-X", "utf8", *command],
        cwd=_ROOT, env=env, capture_output=True, check=False, text=True, encoding="utf-8", errors="replace",
    )
    seconds = time.perf_counter() - started
    text = result.stdout + result.stderr
    (out / (name.replace(" ", "_").replace("-", "") + ".txt")).write_text(text, encoding="utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    return name, result.returncode, seconds, lines[-1].strip() if lines else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--flights", type=int, default=0,
                        help=f"up to {len(_FLIGHTS)} lockstep flights; past 8 they vary the operator settings, "
                             "past 15 they fight dragons, win secret rooms, stall, carry powers and push walls")
    parser.add_argument("--affected", nargs="?", const="HEAD", metavar="REV",
                        help="instead, the flights the changes since REV (HEAD) can reach")
    parser.add_argument("--game-only", action="store_true",
                        help="with --affected: set harness changes aside, for one known to leave flights as they were")
    parser.add_argument("--new-seeds", type=int, default=0, metavar="N",
                        help="instead, only N flights of the standing kinds, on new seeds")
    parser.add_argument("--first-seed", type=int, default=10000, help="with --new-seeds: the first of them")
    parser.add_argument("--out", type=Path, default=_ROOT / "check_all_out")
    parser.add_argument("--coverage", action="store_true",
                        help="record the ROM code each flight and check runs, as rom_coverage.py all does")
    parser.add_argument("--jobs", type=int, default=default_jobs(),
                        help="processes kept busy at once (GAUNTPY_JOBS; a quarter of the CPUs by default)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.coverage = _COVERAGE if args.coverage else None
    jobs = max(1, args.jobs)
    budget = _Budget(jobs)
    heavy_share = max(1, jobs // 2)
    flights = list(range(min(args.flights, len(_FLIGHTS))))
    if args.new_seeds:
        checks = [(f"flight {' '.join(flight)}", ["game_run.py", "--frames", "30000", *flight])
                  for flight in new_flights(args.new_seeds, args.first_seed)]
    elif args.affected is not None:
        import affected

        selection = affected.select(affected.changed_lines(args.affected), game_only=args.game_only)
        flights, notes = affected.affected_flights(_FLIGHTS, selection)
        others = [name for name, _ in _checks([])]
        kept, check_notes = affected.affected_checks(others, selection)
        print(f"changes since {args.affected} model {len(selection.routines)} ROM routines: "
              f"{len(kept)} of {len(others)} checks, {len(flights)} of {len(_FLIGHTS)} flights", flush=True)
        for note in [*notes, *check_notes, *(f"set aside: {note}" for note in selection.set_aside)]:
            print(f"  {note}", flush=True)
        checks = [check for check in _checks(flights, args.coverage)
                  if check[0] in kept or check[0].startswith("flight ")]
    else:
        checks = _checks(flights, args.coverage)
    checks = sorted(checks, key=lambda check: check[0] not in _HEAVY)   # heavy first
    lines = len(flights) == len(_FLIGHTS) and args.affected is None and not args.new_seeds
    if lines:
        checks.insert(0, ("tests that run the ROM", ["pytest", *_rom_tests()]))
        python_coverage.start()
    started = time.perf_counter()
    failed = 0
    print(f"{len(checks)} checks, at most {jobs} processes at once", flush=True)
    if not checks:              # --affected on a change no ROM routine's model depends on
        return 0
    with concurrent.futures.ThreadPoolExecutor(len(checks)) as pool:
        futures = []
        for name, argv in checks:
            futures.append(pool.submit(_run, name, argv, args.out, budget,
                                       heavy_share if name in _HEAVY else 1, args.coverage, lines))
            time.sleep(0.02)        # each thread takes its ticket in this order
        for future in concurrent.futures.as_completed(futures):
            name, code, seconds, last = future.result()
            failed += code != 0
            print(f"{'FAIL' if code else 'ok  '} {seconds:6.0f}s  {name}: {last[:100]}", flush=True)
    if lines:
        print("gauntpy statements no comparison runs:", flush=True)
        failed += python_coverage.main([]) != 0
    print(f"{len(checks) + lines} checks, {failed} failed, {time.perf_counter() - started:.0f}s; output in {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
