"""``tools/state_fuzz.py``: a short run agrees, repeats exactly, and reports a change only one side got."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(_TOOLS))
_SPEC = importlib.util.spec_from_file_location("gauntpy_state_fuzz", _TOOLS / "state_fuzz.py")
state_fuzz = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(state_fuzz)


def test_a_short_run_agrees_and_repeats():
    first = state_fuzz.fly(100, frames=480)
    assert first[0] >= 12 and first[2] == []
    assert state_fuzz.fly(100, frames=480) == first


def test_a_change_the_rom_does_not_get_is_reported(monkeypatch):
    monkeypatch.setattr(state_fuzz, "_copy_board", lambda _lockstep: None)
    *_, bad = state_fuzz.fly(100, frames=480, kinds=("place",))
    assert bad and bad[0].startswith("--replay 100 ")
