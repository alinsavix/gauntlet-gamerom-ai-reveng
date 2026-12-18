"""Compare gauntpy's screen with MAME's, pixel for pixel, at chosen frames of standing flights.

    python tools/screen_check.py capture play-142     # run MAME once and keep its screens
    python tools/screen_check.py capture --all        # every flight in SCREENS
    python tools/screen_check.py compare play-142     # fly gauntpy and compare with them
    python tools/screen_check.py compare --all        # every flight that has a capture

``capture`` replays the flight on MAME (``mame_replay.py``) with a snapshot after each chosen
frame, and keeps the screenshots and the trace under ``traces/mame/screens/<name>/``. The trace
holds the flight's fingerprint, each pass's VBLANK count and the colour RAM at each snapshot.
Captures are not committed; each machine makes its own (MAME is found by ``mame_paths.py``).

``compare`` flies the same flight in the lockstep harness, without MAME, and renders gauntpy's
screen for each snapshot the way MAME drew it (S-270):

* MAME's screen after pass F is the one drawn at the VBLANK before it: video memory as pass F-1
  left it, with its warps and pokes, scrolled by the registers VBLANK loaded from pass F-2's
  shadows. That is gauntpy's state after pass F-1, which ``render_frame`` draws.
* The snapshot's colours are colour RAM at the end of pass F, since MAME turns the pens into
  colours when it saves it. The render takes gauntpy's colour RAM after pass F.

What MAME's timing changes is allowed for, and reported, never hidden:

* *Late passes.* A frame is skipped when pass F-1 or F spanned more than one VBLANK on MAME,
  since its screen was then drawn part-way through a pass.
* *A parted flight.* A late pass can throttle the generators (0x40F96), and from then on MAME
  plays another game than the harness. A frame is compared only while MAME's records and seed
  are still the harness's after pass F-1, as ``mame_replay.py --timing`` judges them.
* *The colour pulse.* After a late pass (level 1's load is one) the pulse runs a phase apart
  (S-263), so colour words that differ from MAME's are taken from MAME's C line and counted.
* *The beam.* The hardware reads MOB and alpha RAM as the beam scans, so on a long pass a sprite
  or a panel digit can be shown before the pass changes it, or split where the beam was when it
  did: the rows above as they were, the rows below as they became. Where pixels still differ,
  each MOB and alpha cell pass F-1 changed near them is tried split at each of its rows (all of
  it old at the bottom one), and the split kept if it removes differences.

A frame passes only when no pixel differs after that, or when it is one of the ``KNOWN``
differences, open in ISSUES.md, and differs by exactly the pixels recorded there: a change either
way fails it, so a fix or a new difference shows. The exit status is 1 when any frame differs
otherwise or a capture is stale; the differing frames' images go to ``--out``.

Needs GEX_ROM_DIR and the ROMs ``rom_exec.py`` needs.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import copy
import shutil
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from jobs import default_jobs  # noqa: E402

_CAPTURES = _ROOT / "traces" / "mame" / "screens"
_OUT = _ROOT / "check_all_out" / "screens"

# Colour RAM as gauntpy keeps it: (state field, first word of 0x910000 up, words).
_COLOUR_BANKS = (("alpha_color_ram", 0, 256), ("mob_color_ram", 256, 256),
                 ("playfield_shadow_color_ram", 512, 128), ("playfield_color_ram", 640, 128))


def _every(step: int, last: int, first: int | None = None) -> tuple[int, ...]:
    return tuple(range(first or step, last + 1, step))


# name: (the flight's mame_replay arguments, the frame MAME starts from, the frames to snapshot).
# MAME starts from the harness's RAM at the start frame (mame_replay.py --from), just before what
# the flight is there to show, because a late pass soon makes MAME play another game. The frames
# are frames of the flight; the screen after frame F shows the state after F-1.
SCREENS: dict[str, tuple[tuple[str, ...], int, tuple[int, ...]]] = {
    # Coined at once: character select, then levels 1 and 2.
    "play-142": (("--pilot", "2", "--seed", "142"), 0, (40, 80, 120, 160, *_every(250, 3000))),
    "play-143": (("--pilot", "3", "--seed", "143"), 0, _every(400, 4000)),
    # The dragon from when it comes on screen.
    "dragon-314": (("--pilot", "2", "--dragon", "--seed", "314"), 3000, _every(100, 4300, 3060)),
    # Forcefields, then the thief.
    "forcefield-516": (("--pilot", "2", "--thief", "--seed", "516"), 4250, _every(80, 5000, 4300)),
    "thief-516": (("--pilot", "2", "--thief", "--seed", "516"), 9280, _every(60, 9880, 9320)),
    # IT, Death and forcefields together on a trick level.
    "tricks-803": (("--pilot", "3", "--tricks", "--seed", "803"), 12400, _every(80, 13200, 12440)),
    # Crowded deep mazes, warped to.
    "deep-143": (("--pilot", "3", "--warp", "--seed", "143"), 1700, _every(60, 2300, 1730)),
    # After game over: the high scores, the legend and the title.
    "scores-1201": (("--pilot", "3", "--edges", "--coins", "2", "--seed", "1201"), 3500,
                    _every(60, 4400, 3530)),
    # Never coined: the attract demo from its start, then the legend.
    "demo": (("--pilot", "0"), 1490, _every(240, 9000, 1520)),
    # The level-end bonus tally, with a dead hero entering initials over it and on into level 2.
    "bonus-145": (("--pilot", "2", "--coins", "2", "--rich", "--seed", "145"), 5700, _every(30, 6030, 5730)),
    # The last hero's initials at game over, then the high scores.
    "initials-145": (("--pilot", "2", "--coins", "2", "--rich", "--seed", "145"), 14400,
                     _every(80, 18000, 14440)),
    # A secret room's tally with its task not done, NO BONUS, and the level splash after it.
    "treasure-1001": (("--pilot", "2", "--rooms", "--seed", "1001"), 8850, _every(40, 9400, 8880)),
    # Another secret room's NO BONUS, then the next secret room's own splash: its seconds and its rule.
    "treasure-room-1001": (("--pilot", "2", "--rooms", "--seed", "1001"), 11750, _every(40, 12300, 11780)),
    # A treasure room timing out with three heroes through its exit, paid 4,800, 2,400 and 1,200, and
    # the fourth still in it; then the next level's splash.
    "treasure-bonus-316": (("--pilot", "4", "--secret", "--warp", "--seed", "316"), 21660,
                           _every(30, 22200, 21690)),
    # A secret room's task done: 5,000 a coin to its winner, and the winner's name entry after it.
    "secret-bonus-316": (("--pilot", "4", "--secret", "--warp", "--seed", "316"), 15640,
                         _every(40, 16440, 15680)),
    # A thief's transport leaves a Death with picture 0 (6105), drawn as tile 0, and a ghost stepping
    # onto it locks the game up at 6114 (S-300).
    "blank-death-16227": (("--pilot", "1", "--thief", "--seed", "16227"), 6000, _every(4, 6112, 6072)),
}


# (name, frame): (pixels that differ, why it is not yet explained). Each is open in ISSUES.md.
KNOWN: dict[tuple[str, int], tuple[int, str]] = {
    ("tricks-803", 12840): (1, "IT moved from slot 0x23F to 0x21F as the beam crossed row 127, and MAME "
                               "shows both records on that row, the new one's shadow pixel over the old "
                               "one's top row; whole-render splits cannot layer two records (S-272)"),
}


# --- capture ---------------------------------------------------------------------------------

def capture(name: str) -> str:
    import mame_replay

    flight, start, frames = SCREENS[name]
    where = _CAPTURES / name
    if where.exists():
        shutil.rmtree(where)
    where.mkdir(parents=True)
    code = mame_replay.main([*flight, "--from", str(start), "--frames", str(max(frames)),
                             "--snaps", ",".join(map(str, frames)), "--snapdir", str(where),
                             "--trace", str(where / "trace.txt")])
    saved = len(list(where.glob("frame_*.png")))
    return f"{name}: {saved} of {len(frames)} screens captured (replay exit {code})"


# --- compare ---------------------------------------------------------------------------------

def _read_trace(trace: Path, start: int = 0) -> tuple[str, dict[int, int], dict[int, list[int]]]:
    """The flight's fingerprint, the VBLANK count after each frame, and the C lines by frame.

    The trace counts passes from the frame MAME started at, ``start``.
    """
    fingerprint, vblanks, colours = "", {}, {}
    with open(trace, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            fields = line.rstrip().split(",")
            if fields[0] == "FLIGHT":
                fingerprint = fields[1]
            elif fields[0] == "P":
                vblanks[start + int(fields[1])] = int(fields[6])
            elif fields[0] == "C":
                text = fields[2]
                colours[start + int(fields[1])] = [int(text[i:i + 4], 16) for i in range(0, len(text), 4)]
    return fingerprint, vblanks, colours


def _parted(trace: Path, digests: list[bytes], start: int = 0) -> int | None:
    """The first frame after which MAME's records or seed differ from the harness's, if any."""
    import mame_replay

    for number, seed, _mode, _overflow, _level, _vblanks, records in mame_replay.passes(trace):
        if 1 <= number <= len(digests) and \
                mame_replay._digest(mame_replay._mame_tables(records), seed, 0) != digests[number - 1]:
            return start + number
    return None


def _late(vblanks: dict[int, int], frame: int) -> bool:
    """Whether pass F-1 or F spanned more than one VBLANK on MAME (or is not in the trace)."""
    counts = [vblanks.get(frame - back) for back in (2, 1, 0)]
    if None in counts:
        return True
    return counts[1] - counts[0] != 1 or counts[2] - counts[1] != 1


def _differing(mame, ours) -> tuple[int, tuple[int, int, int, int] | None]:
    from PIL import ImageChops

    delta = ImageChops.difference(mame, ours)
    box = delta.getbbox()
    if box is None:
        return 0, None
    mask = delta.convert("L").point(lambda value: 255 if value else 0)
    return mask.histogram()[255], box


def _render(state, assets, cache=None):
    from gauntpy.render.compositor import RenderCache, render_frame

    fb, cache = render_frame(state, assets, cache=cache or RenderCache())
    return fb.to_pil_image().convert("RGB"), cache


def _beam(state, before, assets, cache, mame, ours, count, box):
    """Try what pass F-1 changed near ``box`` as the beam may have found it, one item at a time.

    ``before`` holds the MOB words, the alpha RAM and the whole state from before pass F-1. Each
    MOB or alpha cell that pass changed is rendered as it was; a MOB the pass took off the screen
    is taken from the earlier state's render, in its old place. A changed MOB is a candidate when
    its old sprite or its new one is near ``box``: a creature that moved to another slot leaves
    its old one holding something else, and its old sprite is the one the beam may have shown. Then for each row of what that
    changes, the rows above are taken from that render and the rest left as they are, and the best
    split is kept if it leaves fewer pixels differing. Returns the pixels still differing, the
    image, and what was kept.
    """
    from gauntpy.game.subsystems.camera import viewport_scroll
    from gauntpy.render.mobs import iter_visible_mobs

    mobs = state.mobs
    old_words, old_alpha, old_state = before
    scroll_x, scroll_y = viewport_scroll(state, 232, 240)

    def near(info):
        x, y = info.x - scroll_x, info.y - scroll_y
        return x < box[2] + 8 and x + info.width_px > box[0] - 8 and y < box[3] + 8 and y + info.height_px > box[1] - 8

    # The earlier state as this frame shows it: the same scroll registers and colours.
    old_state.vblank_hscroll_word, old_state.vblank_scroll_word = state.vblank_hscroll_word, state.vblank_scroll_word
    for field, _, _ in _COLOUR_BANKS:
        setattr(old_state, field, list(getattr(state, field)))
    old_state.playfield_color_generation += 1
    old_shown = {info.slot: info for info in iter_visible_mobs(old_state, scroll_x, scroll_y, 232, 240)}

    items = []
    shown = set()
    for info in iter_visible_mobs(state, scroll_x, scroll_y, 232, 240):
        shown.add(info.slot)
        was = old_shown.get(info.slot)
        if (near(info) or (was is not None and near(was))) and \
                (mobs.picture[info.slot], mobs.hpos[info.slot], mobs.vpos[info.slot]) != old_words[info.slot]:
            items.append(("MOB", info.slot))
    gone = [info for slot, info in old_shown.items() if slot not in shown and near(info)]
    if gone:
        earlier_all, _ = _render(old_state, assets)
        for info in gone:
            x, y = info.x - scroll_x, info.y - scroll_y
            items.append(("gone", (info.slot, (max(0, x), max(0, y), min(336, x + info.width_px),
                                               min(240, y + info.height_px)))))
    for row in range(max(0, box[1] // 8), min(30, box[3] // 8 + 1)):
        for column in range(max(0, box[0] // 8), min(42, box[2] // 8 + 1)):
            index = row * 64 + column
            if state.alpha_ram[index] != old_alpha[index]:
                items.append(("alpha", index))

    def swap(item, words):
        kind, key = item
        if kind == "MOB":
            now = (mobs.picture[key], mobs.hpos[key], mobs.vpos[key])
            mobs.picture[key], mobs.hpos[key], mobs.vpos[key] = words
        else:
            now = state.alpha_ram[key]
            state.alpha_ram[key] = words
        return now

    from PIL import ImageChops

    current, kept = ours, []
    for item in items:
        if not count:
            break
        if item[0] == "gone":
            rect = item[1][1]
            earlier = ours.copy()
            earlier.paste(earlier_all.crop(rect), rect[:2])
        else:
            now = swap(item, old_words[item[1]] if item[0] == "MOB" else old_alpha[item[1]])
            try:
                earlier, _ = _render(state, assets, cache)
            finally:
                swap(item, now)
        region = ImageChops.difference(ours, earlier).getbbox()
        if region is None:
            continue
        left, top, right, bottom = region
        best = (count, None, None)
        for split in range(top + 1, bottom + 1):
            trial = current.copy()
            trial.paste(earlier.crop((left, top, right, split)), (left, top))
            trial_count, _ = _differing(mame, trial)
            if trial_count < best[0]:
                best = (trial_count, split, trial)
        if best[1] is not None:
            count, current = best[0], best[2]
            whole = best[1] == bottom
            name = {"MOB": lambda key: f"MOB {key:#x}", "gone": lambda key: f"MOB {key[0]:#x} (taken off)",
                    "alpha": lambda key: f"alpha cell {key // 64},{key % 64}"}[item[0]](item[1])
            kept.append(name + ("" if whole else f" above row {best[1]}"))
    return count, current, kept


def compare(name: str, out: Path) -> tuple[bool, list[str]]:
    import mame_replay
    from PIL import Image
    from gauntpy.assets import AssetStore

    flight, start, frames = SCREENS[name]
    where = _CAPTURES / name
    trace = where / "trace.txt"
    if not trace.is_file():
        return True, [f"{name}: no capture (screen_check.py capture {name})"]
    fingerprint, vblanks, mame_colours = _read_trace(trace, start)

    wanted = set(frames)
    held: dict[int, object] = {}         # frame F: the state after pass F-1, as MAME drew it
    before: dict[int, tuple] = {}        # frame F: MOB words and alpha RAM before pass F-1
    colours: dict[int, dict[str, list[int]]] = {}   # frame F: colour RAM after pass F

    def observe(when: str, frame: int, lockstep) -> None:
        state = lockstep.state
        if when == "before":
            if frame in wanted:
                held[frame] = copy.deepcopy(state)
            if frame + 1 in wanted:
                mobs = state.mobs
                before[frame + 1] = (list(zip(mobs.picture, mobs.hpos, mobs.vpos)), list(state.alpha_ram),
                                     copy.deepcopy(state))
        elif frame in wanted:
            colours[frame] = {field: list(getattr(state, field)) for field, _, _ in _COLOUR_BANKS}

    # --timing leaves frame_overflow out of the digests: an overrun alone does not part the flights.
    args = mame_replay.build_parser().parse_args([*flight, "--from", str(start), "--frames", str(max(frames)),
                                                  "--timing"])
    image, inputs, digests, lockstep, _overflows, pokes = mame_replay.fly(args, observe=observe)
    lockstep.close()
    if mame_replay._fingerprint(image, inputs, pokes) != fingerprint:
        return False, [f"{name}: the capture is of another flight; capture it again "
                       f"(screen_check.py capture {name})"]
    parted = _parted(trace, digests, start)

    assets = AssetStore()
    lines, failed = [], False
    exact = allowed = skipped = 0
    for frame in sorted(frames):
        shot = where / f"frame_{frame}.png"
        if parted is not None and frame - 1 >= parted:
            skipped += 1
            continue
        if frame not in held or not shot.is_file() or _late(vblanks, frame):
            skipped += 1
            lines.append(f"  frame {frame}: skipped ({'late pass on MAME' if shot.is_file() else 'no screen'})")
            continue
        state = held.pop(frame)
        words = 0
        for field, first, count in _COLOUR_BANKS:
            bank = colours[frame][field]
            theirs = mame_colours.get(frame, [])[first:first + count]
            if len(theirs) == count:
                words += sum(1 for a, b in zip(bank, theirs) if (a & 0xFFFF) != b)
                bank = list(theirs)
            setattr(state, field, bank)
        state.playfield_color_generation += 1
        mame = Image.open(shot).convert("RGB")
        ours, cache = _render(state, assets)
        count, box = _differing(mame, ours)
        notes = []
        if words:
            notes.append(f"{words} colour words from MAME")
        if count:
            count, ours, kept = _beam(state, before[frame], assets, cache, mame, ours, count, box)
            if kept:
                notes.append(f"as the beam found them: {', '.join(kept)}")
        known = KNOWN.get((name, frame))
        if known is not None and count == known[0]:
            allowed += 1
            lines.append(f"  frame {frame}: the known difference of {count} pixels: {known[1]}")
            continue
        if known is not None:
            failed = True
            lines.append(f"  frame {frame}: {count} pixels differ where KNOWN records {known[0]}; "
                         "update or remove its entry")
            continue
        if count:
            failed = True
            _, box = _differing(mame, ours)
            lines.append(f"  frame {frame}: {count} pixels differ in {box}" + (f"; {'; '.join(notes)}" if notes else ""))
            keep = out / name
            keep.mkdir(parents=True, exist_ok=True)
            mame.save(keep / f"frame_{frame}_mame.png")
            ours.save(keep / f"frame_{frame}_gauntpy.png")
        elif notes:
            allowed += 1
            lines.append(f"  frame {frame}: matches; {'; '.join(notes)}")
        else:
            exact += 1
    differ = len(frames) - exact - allowed - skipped
    lines.insert(0, f"{name}: {exact} exact, {allowed} with timing allowed for, {skipped} skipped, "
                    f"{differ} differ" + (f"; MAME's flight parts from the harness's after frame {parted}"
                                          if parted is not None else ""))
    return not failed, lines


def _compare_job(name: str, out: str) -> tuple[bool, list[str]]:
    return compare(name, Path(out))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("capture", "compare"))
    parser.add_argument("names", nargs="*", help=f"flights from SCREENS: {', '.join(SCREENS)}")
    parser.add_argument("--all", action="store_true", help="every flight in SCREENS")
    parser.add_argument("--out", type=Path, default=_OUT, help="where differing frames' images go")
    parser.add_argument("--jobs", type=int, default=default_jobs())
    args = parser.parse_args(argv)
    names = list(SCREENS) if args.all else args.names
    unknown = [name for name in names if name not in SCREENS]
    if unknown or not names:
        parser.error(f"name one or more of {', '.join(SCREENS)}, or --all")

    if args.command == "capture":
        for name in names:
            print(capture(name), flush=True)
        return 0

    if args.command == "compare" and args.all:
        names = [name for name in names if (_CAPTURES / name / "trace.txt").is_file()]
        if not names:
            print("no captures to compare (screen_check.py capture --all)")
            return 0
    ok = True
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, min(args.jobs, len(names)))) as pool:
        for passed, lines in pool.map(_compare_job, names, [str(args.out)] * len(names)):
            ok &= passed
            print("\n".join(lines), flush=True)
    print(f"{len(names)} flights compared, {'no differences' if ok else 'differences found'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
