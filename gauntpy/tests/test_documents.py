"""What `doc/` and `book/` cite exists: ROM addresses, sections, table sizes, the OS jump table.

The part of S-320 a program can repeat. Whether a sentence is *true* still takes a reader beside
the ROM, as with the comments (`test_comments.py`), whose address check this uses.
"""

from __future__ import annotations

import re

import pytest

from test_comments import REPO, _broken_addresses

DOCUMENTS = sorted((REPO / "doc").glob("*.md"))
CHAPTERS = [path for path in sorted((REPO / "book").glob("*.md"))
            if path.name not in ("OUTLINE.md", "REWRITE_REMOVALS.md")]

# Even addresses inside an instruction that are cited on purpose.
NOT_INSTRUCTIONS = {
    0x4B336: "the base resolve_shot_hit's jump table is read from, two bytes before it",
    0x511CE: "the base player_tile_interact's second jump table is read from",
    0x511EC: "the base player_tile_interact's first jump table is read from",
    0x521FC: "the base mob_collision_test's jump table is read from",
    0x5398C: "the base one of shot_reflect_calc's jump tables is read from",
    0x470CE: "a call out of the OS ROM's leftover module, into another game's code",
    0x48064: "the same",
    0x49C36: "the same",
}


def _lines(paths):
    return [(f"{path.name}:{at}", text) for path in paths
            for at, text in enumerate(path.read_text(encoding="utf-8").split("\n"), 1)]


def _misplaced_addresses(lines) -> list[tuple[str, str]]:
    # An odd address is the last byte of a range, never an instruction.
    return [(where, what) for where, what in _broken_addresses(lines)
            if not int(what.split()[0], 16) & 1 and int(what.split()[0], 16) not in NOT_INSTRUCTIONS]


def test_rom_addresses_are_whole_instructions():
    assert _misplaced_addresses(_lines(DOCUMENTS + CHAPTERS)) == []


def test_every_exception_is_still_used():
    cited = {int(what.split()[0], 16) for _, what in _broken_addresses(_lines(DOCUMENTS))}
    assert set(NOT_INSTRUCTIONS) - cited == set()


def _sections(text: str) -> set[str]:
    return set(re.findall(r"^#+ (?:Appendix )?(\d+(?:\.\d+)*)\b", text, re.M))


def _missing_sections(name: str, text: str, sections: dict[str, set[str]]) -> list[tuple[str, str]]:
    """Each `§` that names no heading.

    One written straight after a document's name must be in that document. Any other may be in its own
    document or in one named on the lines around it; `08_known_issues.md` says which two it means.
    """
    named = r"(\d\d)(?:_\w+\.md)[`)\]]*|\bdoc[/ ](\d\d)"
    whole = {each[:2]: each for each in sections}
    missing = []
    lines = text.split("\n")
    for at, line in enumerate(lines):
        nearby = {whole.get(one or other) for one, other in re.findall(named, " ".join(lines[max(0, at - 2):at + 3]))}
        nearby |= {whole["04"], whole["05"]} if name == "08_known_issues.md" else set()
        for found in re.finditer(rf"(?:(?:{named}),?\s*)?((?:§§?\s?\d+(?:\.\d+)*(?:[–/,-]\s?)?)+)", line):
            document = whole.get(found[1] or found[2])
            allowed = [document] if document else [name, *(nearby - {None})]
            missing += [(f"{name}:{at + 1}", f"{' or '.join(allowed)} §{section}")
                        for section in re.findall(r"\d+(?:\.\d+)*", found[3])
                        if not any(section in sections.get(each, ()) for each in allowed)]
    return missing


def test_sections_exist():
    texts = {path.name: path.read_text(encoding="utf-8") for path in DOCUMENTS}
    sections = {name: _sections(text) for name, text in texts.items() if name != "INDEX.md"}
    assert [each for name, text in texts.items() for each in _missing_sections(name, text, sections)] == []


def _wrong_sizes(lines) -> list[tuple[str, str]]:
    """Table rows whose stated size is not the length of the range beside it."""
    wrong = []
    for where, text in lines:
        cells = text.replace("`", "").split("|")
        if len(cells) < 4 or "aperture" in text:
            continue
        span = re.search(r"0x([0-9A-Fa-f]{4,6})\s*[–-]\s*0x([0-9A-Fa-f]{4,6})", " ".join(cells[1:3]))
        size = re.match(r"\s*([\d,]+)\s*(B|KB)\b", cells[2]) or re.match(r"\s*([\d,]+)\s*(B|KB)\b", cells[3])
        if span and size:
            stated = int(size[1].replace(",", "")) * (1024 if size[2] == "KB" else 1)
            real = int(span[2], 16) - int(span[1], 16) + 1
            if stated != real:
                wrong.append((where, f"{span[0]} is {real} bytes, not {stated}"))
    return wrong


def test_table_sizes_are_the_length_of_their_ranges():
    assert _wrong_sizes(_lines(DOCUMENTS)) == []


def test_the_os_jump_table_is_the_roms():
    rom_file = REPO / "row9.bin"
    if not rom_file.is_file():
        pytest.skip("the combined OS ROM is not here")
    rom = rom_file.read_bytes()
    rows = re.findall(r"^\| `0x([0-9A-F]{3})` \| `0x([0-9A-F]{4})` \|",
                      (REPO / "doc" / "02_os_rom.md").read_text(encoding="utf-8"), re.M)
    assert len(rows) == 56
    assert [(at, target) for at, target in rows
            if rom[int(at, 16):int(at, 16) + 6] != b"\x4e\xf9" + int(target, 16).to_bytes(4, "big")] == []


def test_a_mistake_is_noticed():
    assert _misplaced_addresses([("here", "0x5189E")]) != []
    assert _missing_sections("01_a.md", "see §9.9, 02_b.md §3", {"01_a.md": {"9", "3"}, "02_b.md": {"9.9"}}) == [
        ("01_a.md:1", "02_b.md §3")]
    assert _missing_sections("01_a.md", "see §9.9", {"01_a.md": {"9"}}) == [("01_a.md:1", "01_a.md §9.9")]
    assert _wrong_sizes([("here", "| 0x40000–0x4000F | 15 B | x |")]) != []


def test_the_audits_counts_are_the_reports():
    """The table audit's totals, which four documents quote."""
    def rows(name: str) -> int:
        return len((REPO / "doc" / "generated" / f"{name}.csv").read_text(encoding="utf-8").splitlines()) - 1

    text = (REPO / "doc" / "05_data_reference.md").read_text(encoding="utf-8")
    assert f"All {rows('rom_catalog_reconciliation')} parsed §5" in text
    assert f"gives all {rows('rom_flag_reconciliation')} non-code ROM flags" in text
    assert f"classifies {rows('rom_range_overlaps')} deliberate" in text
    assert f"extracts {rows('ram_operands')} distinct explicit" in text
