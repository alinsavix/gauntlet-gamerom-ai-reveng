"""tools/screen_check.py: the capture's trace, the late-pass rule, and the flights it names."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "screen_check.py"
_SPEC = importlib.util.spec_from_file_location("gauntpy_screen_check", _TOOL)
screen_check = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = screen_check
_SPEC.loader.exec_module(screen_check)


def test_the_trace_gives_the_flight_the_vblanks_and_the_colour_ram(tmp_path):
    trace = tmp_path / "trace.txt"
    colour = "".join(f"{word:04x}" for word in range(1024))
    trace.write_text(
        "FLIGHT,abc123\n"
        "SYNC,0014\n"
        "P,1,0001,0000,0000,0001,21\n"
        "M,5,0001,0002,0003,0004,0005\n"
        "P,2,0002,0000,0000,0001,22\n"
        f"S,2\nC,2,{colour}\n",
        encoding="utf-8",
    )
    fingerprint, vblanks, colours = screen_check._read_trace(trace)
    assert fingerprint == "abc123"
    assert vblanks == {1: 21, 2: 22}
    assert colours[2][:3] == [0, 1, 2] and len(colours[2]) == 1024
    _, vblanks, colours = screen_check._read_trace(trace, start=500)    # MAME started at frame 500
    assert vblanks == {501: 21, 502: 22} and set(colours) == {502}


def test_a_frame_is_late_when_either_pass_spanned_more_than_one_vblank():
    vblanks = {8: 30, 9: 31, 10: 32, 11: 34, 12: 35}
    assert not screen_check._late(vblanks, 10)       # passes 9 and 10 took one VBLANK each
    assert screen_check._late(vblanks, 11)           # pass 11 took two: drawn part-way through it
    assert screen_check._late(vblanks, 12)           # pass 11 again, as F-1
    assert screen_check._late(vblanks, 14)           # not in the trace


def test_the_colour_banks_cover_the_rendered_colour_ram_in_order():
    first = 0
    for _field, start, count in screen_check._COLOUR_BANKS:
        assert start == first
        first += count
    assert first == 0x300            # 0x910000-0x9105FF; the rest of the page is not colours


def test_every_flight_is_one_mame_replay_accepts():
    sys.path.insert(0, str(_TOOL.parent))
    import mame_replay

    parser = mame_replay.build_parser()
    for name, (flight, start, frames) in screen_check.SCREENS.items():
        args = parser.parse_args([*flight, "--from", str(start), "--frames", str(max(frames))])
        assert args.frames == max(frames) and args.start == start, name
        # The screen after F shows pass F-1, and F-2's VBLANKs are needed to judge it on time.
        assert frames == tuple(sorted(set(frames))) and frames[0] >= start + 3, name


def test_each_known_difference_is_a_frame_of_a_flight_with_its_pixels_and_an_issue():
    for (name, frame), (pixels, why) in screen_check.KNOWN.items():
        assert frame in screen_check.SCREENS[name][2], (name, frame)
        assert pixels > 0 and "S-" in why, (name, frame)
