"""``tools/routine_fuzz.py``: a short run agrees, repeats exactly, and reports a routine that is wrong."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(_TOOLS))
_SPEC = importlib.util.spec_from_file_location("gauntpy_routine_fuzz", _TOOLS / "routine_fuzz.py")
routine_fuzz = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = routine_fuzz
_SPEC.loader.exec_module(routine_fuzz)

_NAMES = ("mob_probe_up", "thief_target_calc", "main_score_display", "player_add_score_with_mult")


def test_a_short_run_agrees_and_repeats():
    ran, bad = first = routine_fuzz.fly(0, 1, _NAMES)
    assert set(ran) == set(_NAMES) and bad == {}
    assert routine_fuzz.fly(0, 1, _NAMES) == first


def test_a_wrong_routine_is_reported(monkeypatch):
    monkeypatch.setattr(routine_fuzz, "_function", lambda _name: lambda _state, *_args: None)
    _, bad = routine_fuzz.fly(0, 1, ("player_add_score_with_mult",))
    assert bad and all(line.startswith("--replay 0 ") for _, line in bad.values())


def test_every_routine_named_is_there():
    for name in routine_fuzz.ROUTINES:
        assert callable(routine_fuzz._function(name)), name
