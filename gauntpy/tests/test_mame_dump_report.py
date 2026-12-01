"""How ``mame_replay.py --dump`` names and groups the words that differ (no MAME needed)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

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


mame_replay = _load("mame_replay")
ram_map = _load("ram_map")


def test_every_word_the_lockstep_compares_has_a_name():
    names = mame_replay.word_names()
    for _, field, address, _, _ in ram_map.FIELDS:
        assert field in names[address & ~1], (field, hex(address))
    for _, field, address, _, stride, first, _ in ram_map.CONVERTED:
        assert field in names[(address + first * stride) & ~1], field
    assert names[0x904BFC] == "seed"
    assert names[0x904A20] == names[0x904A22] == "logo_anim_ptr"
    assert names[0x910742] == "exit_slot_list[1]"


def test_byte_fields_that_share_a_word_both_name_it():
    assert mame_replay.word_names()[0x90405A] == "keysnum[0] / keysnum[1]"


def test_the_report_sorts_what_differs_by_kind():
    names = mame_replay.word_names()
    ours = {0x904A9A: 5, 0x9049F2: 1, 0x904070: 3, 0x905002: 0, 0x910020: 1, 0x904C00: 2}
    mame = {**ours, 0x904A9A: 6, 0x9049F2: 2, 0x904070: 4, 0x905002: 9, 0x910020: 2}
    lines = mame_replay.describe_dump(ours, mame, names)
    assert lines[0] == "5 of 6 dumped words differ"
    text = "\n".join(lines)
    assert "compared words: 1\n    dialog_box_width 0x904a9a: harness 0x0005 MAME 0x0006" in text
    assert "record 0x5 state 0x904070" in text
    assert "alpha row 0 col 1" in text
    assert "colour RAM [0x10]" in text
    assert "answered by the harness (sound board): 1\n    sound_idle_timer" in text
    assert "0x904c00" not in text, "a word that agrees is not listed"
