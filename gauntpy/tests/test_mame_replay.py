"""tools/mame_replay.py without MAME: what ``--from`` records for MAME to replay."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import pytest
from gex.roms import SLAPSTIC_ROMS, _rom_dir

_TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _load(name: str):
    if name in sys.modules:
        return sys.modules[name]
    sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(name, _TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rom_exec = _load("rom_exec")
mame_replay = _load("mame_replay")

pytestmark = pytest.mark.skipif(
    not (rom_exec.roms_available() and (_rom_dir() / SLAPSTIC_ROMS[0]).is_file()),
    reason="ROM files not available",
)


def _args(start: int, frames: int) -> argparse.Namespace:
    flags = dict.fromkeys(("warp", "rich", "dragon", "secret", "stall", "powers", "walls", "thief", "potions",
                           "shoot", "tricks", "hoard", "shove", "rooms", "edges", "seam", "lose", "it", "timing"), False)
    return argparse.Namespace(seed=7, settings=None, pricing=None, pilot=1, coins=None, frames=frames,
                              start=start, **flags)


def test_a_flight_from_a_frame_records_only_what_follows_it():
    """The passes from N on are the full flight's, and MAME starts from the harness's RAM after pass N."""
    full_image, full_inputs, full_digests, rom, _, _ = mame_replay.fly(_args(0, 260))
    rom.close()
    image, inputs, digests, rom, _, pokes = mame_replay.fly(_args(200, 260))
    rom.close()
    assert inputs == full_inputs[200:]
    assert digests == full_digests[200:]
    assert image != full_image
    _, _, _, at_200, _, _ = mame_replay.fly(_args(0, 200))
    try:
        assert image == mame_replay._image(at_200.machine)
    finally:
        at_200.close()
    assert all(1 <= number <= 60 for number in pokes)


def test_a_flight_already_apart_at_its_start_is_refused(monkeypatch):
    original = mame_replay.game_run.Lockstep.differences
    monkeypatch.setattr(mame_replay.game_run.Lockstep, "differences",
                        lambda self: ["made up"] if self.frame == 50 else original(self))
    with pytest.raises(SystemExit, match="already differ at frame 50"):
        mame_replay.fly(_args(50, 60))
