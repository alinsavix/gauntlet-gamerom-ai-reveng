"""tools/mame_replay.py without MAME: what ``--from`` records for MAME to replay."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import pytest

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


def test_the_image_carries_the_high_score_ladders_for_mames_own_tables():
    """The ladders sit outside the copied RAM, at each machine's own base (0x904FFC), so the image
    ends with them as a chunk at address 0: an entry made before --from is then on MAME's screen."""
    _, _, _, rom, _, _ = mame_replay.fly(_args(0, 30))
    try:
        image = mame_replay._image(rom.machine)
        ladders = mame_replay.game_run._SCORE_TABLES + 0x1E
        rom.machine.cpu.mem_write(ladders, b"\x01\x50\x17\x12\x34")
        changed = mame_replay._image(rom.machine)
    finally:
        rom.close()
    address, length = mame_replay.struct.unpack(">II", changed[-8 - 4 * 0x32:-4 * 0x32])
    assert (address, length) == (0, 4 * 0x32)
    assert changed[-4 * 0x32:].startswith(b"\x01\x50\x17\x12\x34")
    assert changed[:-4 * 0x32] == image[:-4 * 0x32]


def _chunks(image: bytes) -> dict[int, bytes]:
    out, at = {}, 0
    while at < len(image):
        address, length = mame_replay.struct.unpack(">II", image[at:at + 8])
        out[address] = image[at + 8:at + 8 + length]
        at += 8 + length
    return out


def test_the_image_carries_the_thiefs_route_byte_but_not_the_sound_queue_beside_it():
    """thief_path_direction (0x90404A) is the high byte of the word the sound queue starts in; the
    image ends its first chunk on it, an odd length the replay writes as a lone byte. Without it, a
    replay of seed 10877 from frame 8800 sent MAME's thief a different way after its escape."""
    _, _, _, rom, _, _ = mame_replay.fly(_args(0, 30))
    try:
        rom.machine.cpu.mem_write(0x90404A, b"\x07\x55")
        chunks = _chunks(mame_replay._image(rom.machine))
    finally:
        rom.close()
    covering = [(address, data) for address, data in chunks.items()
                if address and address <= 0x90404B < address + len(data)]
    assert not covering
    first = chunks[0x900000]
    assert len(first) == 0x404B and first[-1] == 0x07
