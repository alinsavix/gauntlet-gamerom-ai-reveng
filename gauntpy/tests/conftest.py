"""Stop a run that lacks the ROMs or the packages that read them.

Also keeps real crash reports readable while Unicorn starts up.
"""

from __future__ import annotations

import faulthandler
import importlib.util
import os
from pathlib import Path

from _pytest.faulthandler import fault_handler_stderr_fd_key
import pytest

_REPO = Path(__file__).resolve().parents[2]
#: The interleaved images the ROM comparisons run, kept at the repository root.
_IMAGES = ("row9.bin", "row10.bin", "row76.bin")
#: gex reads the ROMs, Unicorn runs them and Capstone disassembles them.
_PACKAGES = ("gex", "unicorn", "capstone")


def missing_roms() -> list[Path]:
    """The ROM files the suite reads that are not there."""
    from gex.alphafont import ALPHA_ROM
    from gex.roms import CODE_ROMS, SLAPSTIC_ROMS, TILE_ROMS, _rom_dir

    chips = [*SLAPSTIC_ROMS, *(chip for bank in (*CODE_ROMS, *TILE_ROMS) for chip in bank), ALPHA_ROM]
    wanted = [_rom_dir() / chip for chip in chips] + [_REPO / image for image in _IMAGES]
    return [path for path in wanted if not path.is_file()]


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Stop before any test when a ROM or one of ``_PACKAGES`` is missing: no test skips for want of one.

    As for the game itself, an unset ``GEX_ROM_DIR`` means the repository's ``ROMs/``.
    The setting is made absolute, for the tests that start a process in another directory;
    xdist's workers start after this and inherit it.
    """
    absent = [name for name in _PACKAGES if importlib.util.find_spec(name) is None]
    if absent:
        raise pytest.UsageError(
            f"the test suite needs these Python packages, which are not installed: {', '.join(absent)}\n"
            "From gauntpy/, uv sync --all-extras installs everything it needs."
        )

    from gauntpy.host.application import _ensure_rom_dir
    from gex.roms import _rom_dir

    _ensure_rom_dir()
    os.environ["GEX_ROM_DIR"] = str(_rom_dir().resolve())
    missing = missing_roms()
    if missing:
        raise pytest.UsageError(
            "the test suite needs the Gauntlet II ROMs, and these files are missing:\n"
            + "".join(f"  {path}\n" for path in missing)
            + "Set GEX_ROM_DIR to the directory holding the ROM chips, or put them in the repository's "
            "ROMs/. row9.bin, row10.bin and row76.bin go at the repository root; the appendix of its "
            "README.md says how to make them."
        )


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int:
    """``-n auto``: the shared budget in tools/jobs.py, not every core (it gets hot)."""
    text = os.environ.get("GAUNTPY_JOBS", "").strip()
    if text.isdigit() and int(text) > 0:
        return int(text)
    return max(1, (os.cpu_count() or 1) // 4)


@pytest.hookimpl(trylast=True)
def pytest_configure(config: pytest.Config) -> None:
    """Turn pytest's faulthandler off around ``Uc.mem_map`` and ``Uc.emu_start``.

    On 64-bit Windows the first ``mem_map`` starts Unicorn's engine, which reserves
    its code buffer and writes to it uncommitted; its own exception handler commits
    the memory and the write is retried. A long ``emu_start`` grows the same buffer
    the same way. faulthandler sees that access violation first and prints "Windows
    fatal exception" each time, which would bury a real crash. It has no way to
    report its file, so this takes it from pytest. A crash anywhere else is still
    reported.
    """
    config.addinivalue_line(
        "markers", "real_positions: probes take a record's position words as they are, even both zero")
    crash_log = config.stash.get(fault_handler_stderr_fd_key, None)
    if crash_log is None:                         # -p no:faulthandler
        return
    try:
        import unicorn
    except ImportError:                           # pytest_sessionstart says so
        return
    def without_faulthandler(method):
        def call(self, *args, **kwargs):
            faulthandler.disable()
            try:
                return method(self, *args, **kwargs)
            finally:
                faulthandler.enable(file=crash_log)
        return call

    unicorn.Uc.mem_map = without_faulthandler(unicorn.Uc.mem_map)
    unicorn.Uc.emu_start = without_faulthandler(unicorn.Uc.emu_start)


@pytest.fixture(autouse=True)
def _fixture_records_stand_on_their_cells(request, monkeypatch):
    """A test record given only a picture is probed where its cell is.

    Fixtures often set a picture alone. The game takes a record's position words as they are,
    and a record whose words are both zero overlaps nothing (it happens: a hero the thief has
    moved off). Here such a record stands at its cell's anchor instead, as ``rom_exec.load_state``
    places it on the ROM's side. Mark a test ``real_positions`` to probe the words as they are;
    ``rom_xcheck_plugin`` then hands them to the ROM as they are too, a hero's palette included.
    """
    if request.node.get_closest_marker("real_positions"):
        return
    from gauntpy.game.coords import POS_SHIFT, native_v
    from gauntpy.game.subsystems import mob_probes

    real = mob_probes._probe_candidate_anchor

    def anchor(state, candidate):
        if state.mobs.hpos[candidate] == 0 and state.mobs.vpos[candidate] == 0:
            saved = state.mobs.hpos[candidate], state.mobs.vpos[candidate]
            state.mobs.hpos[candidate] = ((candidate & 0x1F) * 16 << POS_SHIFT) & 0xFFFF
            state.mobs.vpos[candidate] = (native_v((candidate >> 5) * 16) << POS_SHIFT) & 0xFFFF
            try:
                return real(state, candidate)
            finally:
                state.mobs.hpos[candidate], state.mobs.vpos[candidate] = saved
        return real(state, candidate)

    monkeypatch.setattr(mob_probes, "_probe_candidate_anchor", anchor)
