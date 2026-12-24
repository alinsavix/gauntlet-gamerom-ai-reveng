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

A flight's hook narrows as it goes, to the gaps between the block starts already recorded, so a
block it has seen runs with no call into Python; ``GAUNTPY_COVERAGE_FULL_HOOK=1`` keeps one hook over
the whole ROM. The other checks record through ``rom_exec``: with ``GAUNTPY_ROM_COVERAGE`` set, every
ROM machine hooks the game ROM and its process writes what ran there.

The report counts blocks, not instructions or paths: a block that ran once counts as covered.
Code outside the analysed routines (inline data, unreferenced code) is not in the map.
"""

from __future__ import annotations

import argparse
import bisect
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
# When a coverage flight narrows its hook to the code not yet seen: often at first, then steadily.
_REHOOK_EARLY = frozenset({30, 100, 300, 1000})
_REHOOK = 2000

# Blocks no play of the shipped game can run, each with the reason. The report counts them apart
# so the gaps it lists are ones a comparison could still reach. Add a block only with its proof.
# _UNREACHABLE_ROUTINES and _HARNESS_ROUTINES name whole routines by entry address.
_UNREACHABLE_REASONS = {
    "level 9999": "runs only on the sentinel level 9999 (0x270F): pf_wall_draw 0x5EB72, maze_tile_write_at 0x463C2",
    "no caller": "a stack-argument entry nothing in the game ROM calls or points to",
    "cycling walls": "wall patterns 6 and up reach wall_place_playfield_update only through cycling walls, "
                     "and every maze whose header turns them on (level_flags bit 11) has pattern 3 or lower; "
                     "the random level flags (0x57012) never add it",
    "pf_replace types": "every caller of pf_replace/mob_place_tile passes type 0, or 0x10 from "
                        "maze_convert_walls_to_exits and the secret-room setup (0x43CEA), so the wall, stun, EXITTO6 and object arms never run",
    "maze runs": "no shipped maze encodes these objects in maze_tile_write_at's runs: the level-load check "
                 "decodes all 117 mazes without reaching them, and maze 79 under all four mirrors uses the "
                 "unmirrored writer (0x46012) instead",
    "and zero": "0x4B7BA-0x4B7BE ANDs with zero, so the branch is always taken",
    "no reference": "nothing in either ROM calls, jumps to or holds the address, and the instruction "
                    "before it is an rts or bra, so nothing falls into it",
    "dormant veneer": "random_seeded: nothing in either ROM references it, and the bytes before it are a table "
                      "of four RAM pointers (0x5FC12-0x5FC21), so nothing falls into it",
    "dead caller": "its only caller is itself unreachable (moblist_remove's bsr at 0x5DDD0), and the "
                   "instruction before it is an rts",
    "glyph chars": "ascii_to_alpha_glyph's one caller, name_entry_draw_large_char (0x4A4DE), draws the backspace "
                   "and dash itself (0x4A46E, 0x4A4B0), and its five callers pass initials from the ring of "
                   "backspace, space and A-Z (0x55440) or the secret code's digits and letters (0x54CA6), so "
                   "the backspace and punctuation arms never run",
    "pad limit": "maze_new_level_setup resets the machine (jsr 0) on a 33rd transporter (0x43A0A-0x43A18), and "
                 "no maze has more than 17 (maze 83), as loading all 117 shows",
    "level-one text": "level_splash prints level 1's text from a chain of records at 0x59B2E (0x4BFBA), and the "
                      "shipped chain is one record, FIND EXIT TO NEXT LEVEL, with no second line and no link",
    "camera pull-back": "main_scroll_playfield pulls a hero more than 0x140 below the party's high edge 0xC8 "
                        "toward it (0x46E8A-0x46E92, 0x46EAE-0x46EB6), so the hero cannot pass that edge and "
                        "the branches that would raise it never run",
    "march drift": "a ray march's test of the far flanking cell (0x5E19A, 0x5E264 in H, 0x5E330 in V) goes "
                   "negative only for a probe standing past its own cell's edge across the march: a monster "
                   "keeps its old position when the cell it enters is occupied (0x4142E), and a hero's record "
                   "follows it or its step is undone, except over row 0, whose low slots hold the record back; "
                   "that drift is up from row 1, away from the cell below, or down from row 31, where the "
                   "march skips the cell below (0x5E308)",
    "dragon compass": "a dragon turns between facing up (0) and left (6) only if both are open at its head, and "
                      "its head never leaves its cell: it starts facing down (dragon setup) and turns only to an "
                      "open direction (0x53FEC-0x54000, walls only), and in all 16 placements, 4 mazes "
                      "(13, 41, 67, 78) under 4 mirrors, regular walls close up or left, so 0x540A0-0x540B0 "
                      "never sees a turn of 6 either way",
    "tile refresh types": "refresh_tile_visual (0x5F5A0) is passed 0 or 2 by main_walls_random_move "
                          "(0x5E4C8-0x5E4CC), 0 by pf_replace at 0x5F388 and 0x5F4CE, and pf_replace's own "
                          "type at 0x5F432, only ever 0 or 0x10, so the 0x3E, 0x11 and 0x3F arms never run",
    "door rows": "main_open_doors steps a door's opening right (0x45CBC) or left (0x45DAC) with the column "
                 "masked to 0x1F inside its row, then copies the up and down arms' edge tests: right stops at "
                 "cell 0x400 or more, which a row-masked cell never is, and left below 0x20, which needs a "
                 "door on row 0, whose cells are the heroes' and shots' records; the queue starts at a touched "
                 "door cell (0x51F9E) and the up arm stops short of row 0 (0x45C5A)",
    "multiplier floor": "thief_steal_from_player's last tie-break (0x4E30C) needs a multiplier of 0, and every write "
                        "keeps it at 1 or more: 1 when a hero's counters reset (0x433A4) and when the thief takes "
                        "it (0x4E3EC), 2 more per treasure with company (0x51A2A), the treasure cap of twice the "
                        "heroes on the level (0x51A60), one less only from above 1 (0x51A84-0x51A96), and a "
                        "death's cap of 1 or twice the survivors (0x46C2E-0x46C48)",
    "live maze table": "maze_checknum skips an empty entry at or below 0x65 (0x52EF8-0x52F18), and no entry is "
                       "empty: run against the ROM, it leaves every candidate 0-0x65 as it is",
    "unsigned clamps": "secret_name_entry_update tests its repeat counter with tst and then bcs (0x5503A) and "
                       "subq to 0xFFFF and then bcc (0x55062): tst clears the carry, so the first never branches "
                       "to the reset, and the counter reaches the second only from 0, so the -0xA0 clamp never "
                       "runs; player_death_sequence's editor makes the same tests signed (0x49E4A, 0x49E74)",
    "thief move result": "main_thief_anim skips the frame's rest when thief_move_engine returns below 0 "
                         "(0x4ECFC-0x4ECFE), and it returns the collision code plus 0 or 1 (0x4F5B0-0x4F5BC); "
                         "the code is 0 or the thief's direction plus one (0x4F86A, 0x4F8DA), and the direction "
                         "is 8 (0x4DF10) or calc_direction's 0-8 (0x4ECC8, 0x510FC-0x511A4)",
    "dragon programs": "a hit dragon draws a path program and steps through it for the step it was on "
                       "(0x541AA-0x541E6), passing into the next program only if that one lacks it; a hit "
                       "counts only outside the waking and turning states (0x5413C-0x54146), where the step "
                       "counter is 0-0x7F (0x545E2-0x545E4) and the program 0-4 (getrandom(5)), so the step "
                       "is an odd byte of the table at 0x5D578, and each of its five programs holds all four "
                       "odd steps, 1, 3, 5 and 7",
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
    **{a: "glyph chars" for a in (0x49B7E, 0x49B8A, 0x49B94, 0x49B9E, 0x49BA8, 0x49BB2, 0x49BBC, 0x49BC6)},
    0x43A14: "pad limit",
    **{a: "tile refresh types" for a in (0x5F5BA, 0x5F5DA, 0x5F5EC, 0x5F60E)},
    **{a: "level-one text" for a in (0x4BFFA, 0x4C032, 0x4C042)},
    **{a: "camera pull-back" for a in (0x46E9A, 0x46EBE)},
    **{a: "march drift" for a in (0x5E19A, 0x5E264, 0x5E330)},
    **{a: "dragon compass" for a in (0x540A6, 0x540B0)},
    **{a: "door rows" for a in (0x45CE4, 0x45DD4)},
    0x4E30C: "multiplier floor",
    0x52F18: "live maze table",
    **{a: "unsigned clamps" for a in (0x5504C, 0x55068)},
    0x4ECFE: "thief move result",
    **{a: "dragon programs" for a in (0x541DA, 0x541E4)},
}
_UNREACHABLE_ROUTINES = {
    **{a: "no caller" for a in (0x400DE, 0x400E4, 0x400EA, 0x400F0, 0x400F6)},     # jump veneers
    **{a: "no reference" for a in (0x5554E, 0x555C4, 0x5DDA8, 0x5F644, 0x5FC5E, 0x5EA26)},
    0x5DED4: "dead caller",
    0x5FC22: "dormant veneer",
}

# Blocks the real machine runs but the lockstep harness never reaches, by how the harness differs:
# it starts the game past its reset veneer, delivers no interrupts, does not run the OS, answers
# for the sound board and the EEPROM, and runs one pass of the main loop's body per frame. These
# are not steering gaps; a MAME replay is what can check them.
_HARNESS_REASONS = {
    "os entry": "entered only from the OS: its reset, interrupt and exception vectors, or its self-test, "
                "options and ROM-verify calls through the game's veneers, none of which the harness runs",
    "eeprom": "the harness stubs eeprom_load_config (0x42F86) and skips the high-score setup one_time_init "
              "calls at 0x43306, loading what they would leave from gauntpy's own copy",
    "main loop": "the harness runs the loop body 0x42A86-0x42B66 once per frame: the loop's entry, its wait "
                 "for VBLANK (0x42A7E), its overrun arm (0x42B4E) and its jump back never run",
    "vblank wait": "init_display waits here for a VBLANK the harness never delivers (0x434A2)",
    "self-test": "VBLANK hands over to the OS's self-test only with the self-test switch on (0x4047E)",
    "sound board": "the harness's sound board never sends a response byte (0x42D2A), reports no fault "
                   "(0x9049F0, 0x9049EE) and always answers the diagnostic poll (0x42D8C)",
}
_HARNESS_ROUTINES = {
    **{a: "os entry" for a in (0x40000, 0x40006, 0x4000C, 0x40012, 0x40018, 0x4001E, 0x40024, 0x40030,
                               0x40048, 0x40054, 0x40140, 0x44A82, 0x5317C, 0x56EAA)},
    **{a: "eeprom" for a in (0x42F86, 0x49BD0)},
}
_HARNESS_ONLY = {
    **{a: "eeprom" for a in (0x432E0, 0x43300)},
    **{a: "main loop" for a in (0x42A66, 0x42A7E, 0x42A82, 0x42B4E, 0x42B66)},
    **{a: "vblank wait" for a in (0x434AC, 0x434B6, 0x434BE)},
    **{a: "self-test" for a in (0x40484, 0x4048C)},
    **{a: "sound board" for a in (0x42D2C, 0x42D30, 0x42D36, 0x42D3A, 0x42D3C, 0x42D3E, 0x42D4E, 0x42D58,
                                   0x42D5E, 0x42D60, 0x42DA6, 0x42DBC)},
}


def _classified(routines: list[dict], blocks: dict[int, str], whole: dict[int, str]) -> dict[int, str]:
    """Block-level reasons, with every block of a whole-routine entry added."""
    found = dict(blocks)
    for routine in routines:
        if routine["entry"] in whole:
            found.update({start: whole[routine["entry"]] for start, _ in routine["blocks"]})
    return found


def _r2() -> str:
    for name in ("radare2", "r2"):
        found = shutil.which(name)
        if found and not found.lower().endswith((".bat", ".cmd")):
            return found
    raise SystemExit("rom_coverage: radare2 is not on PATH")


def _dispatch() -> list[tuple[int, str]]:
    """Every jump-table destination in the game ROM, with its table's name and index."""
    sys.path.insert(0, str(_REPO / "doc" / "generated"))
    from generate_control_target_report import dispatch_entries

    return dispatch_entries((_REPO / "row76.bin").read_bytes())


def _roots() -> list[tuple[int, str]]:
    """Every documented game routine, and every jump-table destination, with a name."""
    sys.path.insert(0, str(_REPO / "doc" / "generated"))
    from generate_control_target_report import function_rows

    roots = dict(function_rows((_REPO / "doc" / "07_function_index.md").read_text(encoding="utf-8")))
    for address, label in _dispatch():
        roots.setdefault(address, label)
    return sorted(roots.items())


def build_map() -> dict:
    """Ask radare2 for each root's basic blocks, analysing each root on its own.

    A block two roots reach belongs to ``rom_callgraph.instruction_owner``'s choice, the same rule
    the call graph and the data flow file by: the nearest entry before it, unless nothing references
    that entry and an earlier root reaches the block too (S-278). With every root's function left in
    place, a later root's analysis stopped at the code an earlier one owned, and 19 routines kept no
    blocks at all.
    """
    import rom_callgraph

    roots = _roots()
    script = rom_callgraph.analysis_script(roots, "afbj @ {address}")
    with tempfile.TemporaryDirectory() as work:
        commands = Path(work) / "blocks.r2"
        commands.write_text(script + "\n", encoding="ascii")
        out = subprocess.run(
            [_r2(), "-q", "-n", "-e", "scr.color=0", "-e", "asm.flags=false",
             "-i", str(_REPO / "doc" / "gauntlet_loader.r2"), "-i", str(commands), "-c", "q", "malloc://1"],
            cwd=_REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
            env={**os.environ, "PYTHONUTF8": "1"},
        ).stdout
    blocks: dict[int, list[tuple[int, int]]] = {}
    current = None
    for line in out.splitlines():
        if line.startswith("ROOT "):
            current = int(line.split()[1], 16)
            continue
        if current is None or not line.startswith("["):
            continue
        blocks[current] = [(block["addr"], block["size"]) for block in json.loads(line)
                           if _GAME[0] <= block["addr"] < _GAME[1]]
        current = None
    # Each block start's roots: those with a block there, or one running across it.
    reached: dict[int, set[int]] = {}
    for root, found in blocks.items():
        for start, _ in found:
            reached.setdefault(start, set()).add(root)
    starts = sorted(reached)
    for root, found in blocks.items():
        for start, size in found:
            for inside in starts[bisect.bisect_right(starts, start):bisect.bisect_left(starts, start + size)]:
                reached[inside].add(root)
    referenced = rom_callgraph.referenced_entries()
    routines = []
    for entry, name in roots:
        own = sorted([start, size] for start, size in blocks.get(entry, [])
                     if rom_callgraph.instruction_owner(start, reached, referenced) == entry)
        routines.append({"entry": entry, "name": name, "blocks": own})
    return {"routines": routines}


def _flight(name: str, argv: list[str]) -> dict:
    """Fly one game_run flight, recording every translated block the game ROM runs."""
    sys.path.insert(0, str(_HERE))
    import faulthandler

    faulthandler.disable()
    import game_run
    import unicorn

    parser = argparse.ArgumentParser()
    for flag in ("--warp", "--rich", "--dragon", "--secret", "--stall", "--powers", "--walls", "--thief", "--potions", "--shoot", "--tricks", "--hoard", "--shove", "--rooms", "--edges", "--seam", "--lose", "--it"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--pilot", type=int, default=0)       # as game_run.py: none, attract untouched
    parser.add_argument("--coins", type=int)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--frames", type=int, default=30000)
    parser.add_argument("--settings", type=lambda text: int(text, 0))
    parser.add_argument("--pricing", type=lambda text: int(text, 0))
    args = parser.parse_args(argv)

    ran: set[tuple[int, int]] = set()
    starts: set[int] = set()
    hooks: list = []

    # A block hook calls Python each time a translated block starts inside its range. A block
    # that starts where one already ran covers what that one covered, so every _REHOOK frames the
    # hook is replaced by hooks over the gaps between the starts seen so far, and the translation
    # cache flushed: blocks already recorded then run with no call, and a new start still lands
    # in a gap. GAUNTPY_COVERAGE_FULL_HOOK=1 keeps the one hook over the whole ROM, to compare.
    def hit(uc, address, size, data):
        ran.add((address, size))
        starts.add(address)

    def hook_gaps(cpu, first: bool = False) -> None:
        for handle in hooks:
            cpu.hook_del(handle)
        hooks.clear()
        low = _GAME[0]
        for start in [*([] if first else sorted(starts)), _GAME[1]]:
            if start > low:
                hooks.append(cpu.hook_add(unicorn.UC_HOOK_BLOCK, hit, begin=low, end=start - 1))
            low = start + 1
        cpu.ctl_flush_tb()

    # The hook goes in before the harness boots the ROM, so boot code counts too.
    boot = game_run.Lockstep._boot_rom
    step = game_run.Lockstep.step
    narrowing = os.environ.get("GAUNTPY_COVERAGE_FULL_HOOK") != "1"

    def hooked_boot(self, seed):
        hook_gaps(self.machine.cpu, first=True)
        self.passes = 0
        boot(self, seed)

    def hooked_step(self, raw):
        step(self, raw)
        self.passes += 1
        if narrowing and (self.passes in _REHOOK_EARLY or self.passes % _REHOOK == 0):
            hook_gaps(self.machine.cpu)

    game_run.Lockstep._boot_rom = hooked_boot
    game_run.Lockstep.step = hooked_step
    try:
        lockstep = game_run.Lockstep(args.seed, args.settings, args.pricing)
        try:
            frame, found = game_run._fly(lockstep, args.frames, False, args.seed, args.pilot, args.warp, args.coins,
                                         args.rich, args.dragon, args.secret, args.stall, args.powers, args.walls,
                                         args.thief, args.potions, args.shoot, args.tricks, args.hoard, args.shove,
                                         args.rooms, args.edges, args.seam, args.lose, args.it)
        finally:
            lockstep.close()
    finally:
        game_run.Lockstep._boot_rom = boot          # a test process flies more than once
        game_run.Lockstep.step = step
    return {"name": name, "argv": argv, "frames": frame, "differences": found[:3], "ran": sorted(ran)}


def report(runs: list[dict], show: int, routines: list[dict] | None = None,
           unreachable: dict[int, str] | None = None, harness_only: dict[int, str] | None = None) -> str:
    """Merge flight runs over the block map, routine by routine; unreachable and harness-only blocks apart."""
    if routines is None:
        routines = json.loads(_MAP.read_text())["routines"]
    if unreachable is None:
        unreachable = _classified(routines, _UNREACHABLE, _UNREACHABLE_ROUTINES)
    if harness_only is None:
        harness_only = _classified(routines, _HARNESS_ONLY, _HARNESS_ROUTINES)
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
    unreached = {s for r in routines for s, _ in r["blocks"] if s not in ran}
    gone = {s for s in unreached if s in unreachable}
    machine = {s for s in unreached if s in harness_only and s not in gone}
    dead = gone | machine
    reachable = total - len(dead)
    lines = [f"{len(runs)} recorded runs; {covered} of {total} blocks run ({100 * covered / max(total, 1):.1f}%)",
             f"{len(gone)} blocks known unreachable and {len(machine)} run only on the real machine; "
             f"{covered} of the {reachable} others run ({100 * covered / max(reachable, 1):.1f}%)",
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
    if args.command != "fly" and args.rest:
        # The catch-all holds fly's game_run options, and swallows a --show given after the command.
        extra = argparse.ArgumentParser()
        extra.add_argument("--show", type=int, default=args.show)
        args.show = extra.parse_args(args.rest).show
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
        if run["differences"]:
            return 1
    if args.command == "all":
        # Every flight and check through check_all, in one budget: the longest start first, and
        # the pool never idles at the end of one half while the other waits.
        sys.path.insert(0, str(_HERE))
        from check_all import _FLIGHTS

        for stale in _OUT.glob("run_*.json"):
            stale.unlink()
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(_HERE / "check_all.py"), "--flights", str(len(_FLIGHTS)),
             "--coverage"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
        lines = result.stdout.strip().splitlines() or [result.stderr.strip()[-300:]]
        print(*(line for line in lines if line.startswith("FAIL")), sep="\n")
        print(lines[-1])
    if args.command == "checks":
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
