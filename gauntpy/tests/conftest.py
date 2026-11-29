"""Keep real crash reports readable while Unicorn starts up."""

from __future__ import annotations

import faulthandler
import os

from _pytest.faulthandler import fault_handler_stderr_fd_key
import pytest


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
    except ImportError:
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
    places it on the ROM's side. Mark a test ``real_positions`` to probe the words as they are.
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
