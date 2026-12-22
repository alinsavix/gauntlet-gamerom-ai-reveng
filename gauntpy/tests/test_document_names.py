"""gauntpy calls the ROM's RAM and routines what the documents call them."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from gauntpy.game import constants
from gauntpy.game.subsystems import secret_rooms
from test_ram_map import _fields

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT.parent / "doc"

# Fields gauntpy keeps apart from the document's entry, each for a reason of its own.
OWN_NAMES = {
    "level_flags_2": "one byte of the level_flags longword, 0x90491C",
    "level_flags_3": "one byte of the level_flags longword, 0x90491C",
    "level_flags_4": "one byte of the level_flags longword, 0x90491C",
    "initials_cursor": "byte 0 of player_initials_buf, 0x904A3A",
    "door_endpoint_pos": "the first word of each door_open_start record, 0x904A76",
    "door_endpoint_dir": "the second half of door_open_start, 0x904A86",
    "vblank_scroll_word": "the low half of the longword the document lists at 0x905F6C",
    "shot_owner_mob": "entries 4-11 of active_mob_ids, 0x9048C8",
}


def _document_names(chapter: str, pattern: str) -> dict[int, set[str]]:
    names: dict[int, set[str]] = {}
    for address, cell in re.findall(pattern, (DOC / chapter).read_text(encoding="utf-8"), re.M):
        names.setdefault(int(address, 16), set()).update(re.findall(r"`(\w+)`", cell))
    return names


def test_ram_fields_have_the_documents_names():
    documented = _document_names(
        "05_data_reference.md", r"^\| (0x90[0-9A-Fa-f]{4})[^|]*\|[^|]*\|([^|]*)\|")
    assert len(documented) > 200
    wrong = {}
    for owner, field, address, *_ in _fields():
        want = documented.get(address, set())
        names = {field, f"player_{field}"} if owner == "player" else {field}
        if not names & want and field not in OWN_NAMES:
            wrong[field] = (hex(address), want)
    assert wrong == {}


def test_own_names_are_all_still_used():
    assert set(OWN_NAMES) <= {field for _, field, *_ in _fields()}


def test_direct_routines_have_the_documents_names():
    """A ``# ROM: direct`` function stands for one routine, so it takes that routine's name."""
    documented = _document_names(
        "07_function_index.md", r"^\| (0x[0-9A-Fa-f]{5})\s*\|([^|]*)\|")
    wrong = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for addresses, name in re.findall(
                r"^ *# ROM: direct ([^|\n]+?) *(?:\|[^\n]*)?\n(?: *(?:#|@)[^\n]*\n)* *def (\w+)", text, re.M):
            want = set()
            for address in re.findall(r"game:(0x[0-9A-Fa-f]{5})", addresses):
                want |= documented.get(int(address, 16), set())
            if want and not want & ({name.lstrip("_")} | METHODS.get(name, set())):
                wrong.append((path.name, name, sorted(want)))
    assert wrong == []


# MobTable's methods leave off the "mob" its class name already says.
METHODS = {"depth_remove": {"mob_depth_remove"}}


def _section(number: str) -> dict[str, int]:
    text = (DOC / "05_data_reference.md").read_text(encoding="utf-8")
    start = text.index(f"\n### {number} ")
    rows = re.findall(r"^\| (\w+) \| (0x[0-9A-Fa-f]+|\d+)\b", text[start:text.index("\n### ", start + 5)], re.M)
    return {name: int(value, 0) for name, value in rows}


@pytest.mark.parametrize("section, prefix, enum", [
    ("3.2", "CHAR_", constants.Character),
    ("3.9", "GAMEMODE_", constants.GameMode),
    ("3.16", "PSTATUS_", constants.PlayerStatus),
])
def test_enumerations_have_the_documents_names(section, prefix, enum):
    documented = _section(section)
    assert documented
    assert documented == {
        prefix + member.name: member.value & 0xFFFF for member in enum if member.name != "REMOVED"}


def test_player_powers_have_the_documents_bits():
    assert _section("3.3") == {
        f"POWER_{power.name}_BIT": power.value.bit_length() - 1 for power in constants.PlayerPower}


@pytest.mark.parametrize("section, module, prefix", [
    ("3.12", constants, "LFLAG"),
    ("3.13", constants, "MAZENUM_"),
    ("3.17", secret_rooms, "TRICK_"),
])
def test_constants_have_the_documents_names_and_values(section, module, prefix):
    documented = _section(section)
    ours = {name: value for name, value in vars(module).items() if name.startswith(prefix)}
    ours.pop("LFLAG3_RANDOMFOOD_MASK", None)       # the document lists its eight counts as one row
    assert ours
    assert {name: documented.get(name) for name in ours} == ours
