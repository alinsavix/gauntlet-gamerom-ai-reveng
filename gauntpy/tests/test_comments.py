"""What the comments and docstrings name exists: routines, fields, files, issues, ROM addresses.

Nothing else notices when the thing a comment names is moved or renamed. This catches the part a
program can; whether what a comment says is *true* still takes a reader beside the ROM (S-316).
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
SOURCE = ROOT / "src" / "gauntpy"
ROM = REPO / "row76.bin"

# Words shaped like names that are not names of anything, each for a reason of its own.
NOT_NAMES = {
    "any_clear": "the first value monster_movement's axis probes return",
    "blocking_cell": "the second value monster_movement's axis probes return",
    "phase_bits": "the low bits of the forcefield's step, in a formula",
    "state_byte": "the low byte of a MOB's state word, in a formula",
    "palette_offset1": "short for palette_offset1/2_by_floorpattern",
}


def _comments(path: Path) -> list[tuple[int, str]]:
    """Every comment, and every line of every docstring, of one file."""
    text = path.read_text(encoding="utf-8")
    found = [(token.start[0], token.string)
             for token in tokenize.generate_tokens(io.StringIO(text).readline)
             if token.type == tokenize.COMMENT]
    lines = text.split("\n")
    for node in ast.walk(ast.parse(text)):
        body = getattr(node, "body", None)
        for statement in body if isinstance(body, list) else ():
            if (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
                    and isinstance(statement.value.value, str)):
                found += [(at, lines[at - 1]) for at in range(statement.lineno, statement.end_lineno + 1)]
    return found


@lru_cache(maxsize=None)
def _all_comments() -> tuple[tuple[str, str], ...]:
    return tuple(
        (f"{path.relative_to(SOURCE)}:{line}", text)
        for path in sorted(SOURCE.rglob("*.py")) for line, text in _comments(path))


@lru_cache(maxsize=None)
def _test_and_tool_comments() -> tuple[tuple[str, str], ...]:
    return tuple(
        (f"{path.relative_to(ROOT)}:{line}", text)
        for folder in ("tests", "tools") for path in sorted((ROOT / folder).glob("*.py"))
        if path != Path(__file__).resolve() for line, text in _comments(path))


@lru_cache(maxsize=None)
def _python_files() -> tuple[Path, ...]:
    return tuple(
        path for folder in (ROOT / "src", ROOT / "tests", ROOT / "tools",
                            REPO / "python-gex" / "src", REPO / "python-gex" / "tests")
        for path in folder.rglob("*.py") if path != Path(__file__).resolve())


def _names_in(path: Path) -> set[str]:
    """Every name one file's code uses, with the words of its short strings; its comments do not count."""
    names = set()
    for token in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline):
        if token.type == tokenize.NAME:
            names.add(token.string)
        elif token.type == tokenize.STRING and re.fullmatch(r"[rbf]*[\"'][\w. ]+[\"']", token.string):
            names.update(re.findall(r"\w+", token.string))
    return names


@lru_cache(maxsize=None)
def _known_names() -> frozenset[str]:
    """Every name in the Python code, and every word of the documents."""
    known = {path.stem for path in (REPO / "doc" / "generated").iterdir()}
    for folder in ("doc", "book"):
        for path in (REPO / folder).glob("*.md"):
            known.update(re.findall(r"\w+", path.read_text(encoding="utf-8")))
    for path in _python_files():
        known.add(path.stem)
        known |= _names_in(path)
    return frozenset(known)


def _unknown_names(comments) -> list[tuple[str, str]]:
    # A name cut short by a slash, star or brace stands for several, so it is left alone.
    return [
        (where, name) for where, text in comments
        for name in re.findall(
            r"(?<![\w./*-])(_?[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)(?![\w/*{]|\.\w+/)", text)
        if name not in _known_names() and name not in NOT_NAMES]


def test_names_in_comments_exist():
    assert _unknown_names(_all_comments()) == []


def test_every_exception_is_still_used():
    text = "\n".join(text for _, text in _all_comments())
    assert [name for name in NOT_NAMES if not re.search(rf"\b{name}\b", text)] == []


def test_files_in_comments_exist():
    paths = ["/" + path.as_posix() for path in _python_files()]
    wrong = [
        (where, name) for where, text in _all_comments()
        for name in re.findall(r"(?<![\w}/-])[\w/-]+\.py\b", text)
        if not any(path.endswith("/" + name) for path in paths)]
    assert wrong == []


@lru_cache(maxsize=None)
def _module_names() -> dict[str, set[str]]:
    """What each source module's code names, by the module's short name, as the comments write it."""
    names: dict[str, set[str]] = {}
    for path in _python_files():
        if "src" in path.parts:
            names.setdefault(path.stem, set()).update(_names_in(path))
    return names


def _misplaced(comments) -> list[tuple[str, str]]:
    """``module.name`` for a name that module's code does not have."""
    return [
        (where, f"{module}.{name}") for where, text in comments
        for module, name in re.findall(r"`(?:\w+\.)*?(\w+)\.(\w+)\b(?!\.)", text)
        if name not in ("py", "jsonc") and name not in _module_names()
        and name not in _module_names().get(module, {name})]


def test_module_names_in_comments_hold_what_they_are_said_to():
    assert _misplaced(_all_comments() + _test_and_tool_comments()) == []


def test_issues_and_sections_in_comments_exist():
    issues = (ROOT / "ISSUES.md").read_text(encoding="utf-8")
    wrong = []
    for where, text in _all_comments():
        wrong += [(where, issue) for issue in re.findall(r"\b[SNI]-\d{2,3}\b", text)
                  if not re.search(rf"\b{issue}\b", issues)]
        for folder, chapter, section in re.findall(
                r"\b(doc|book)/(\w+\.md)`* *§ ?(\d+(?:\.\d+)*)", text):
            path = REPO / folder / chapter
            if not path.is_file() or not re.search(
                    rf"^#+ .*?\b{re.escape(section)}\b", path.read_text(encoding="utf-8"), re.M):
                wrong.append((where, f"{chapter} §{section}"))
    assert wrong == []


@lru_cache(maxsize=None)
def _inside_instructions() -> dict[int, int]:
    """Each address inside an instruction, with that instruction's own address.

    The game ROM decoded from every routine in doc/07 and every jump-table entry in doc/05, along
    every branch and call. Only what is reached that way counts, so a table is never taken for code.
    """
    capstone = pytest.importorskip("capstone")
    if not ROM.is_file():
        pytest.skip("the combined game ROM is not here")
    rom = ROM.read_bytes()
    decoder = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_BIG_ENDIAN | capstone.CS_MODE_M68K_010)
    index = (REPO / "doc" / "07_function_index.md").read_text(encoding="utf-8")
    waiting = [int(address, 16) for address in re.findall(r"^\| (0x[0-9A-Fa-f]{5})\s*\|", index, re.M)]
    tables = (REPO / "doc" / "05_data_reference.md").read_text(encoding="utf-8")
    for table, count in re.findall(r"^\| (0x[0-9A-Fa-f]{5}) `\w+_jumptbl` \| (\d+) × 2 B", tables, re.M):
        first = int(table, 16)             # each entry is a signed distance from the table itself
        waiting += [first + int.from_bytes(rom[at:at + 2], "big", signed=True)
                    for at in range(first - 0x40000, first - 0x40000 + 2 * int(count), 2)]
    size: dict[int, int] = {}
    while waiting:
        at = waiting.pop()
        while 0x40000 <= at < 0x60000 and at not in size:
            instruction = next(decoder.disasm(rom[at - 0x40000:at - 0x40000 + 12], at, 1), None)
            if instruction is None:
                break
            size[at] = instruction.size
            mnemonic = instruction.mnemonic.split(".")[0]
            target = re.fullmatch(r"\$([0-9a-f]+)(?:\.l)?", instruction.op_str.split(", ")[-1])
            if target and (mnemonic in ("jsr", "jmp") or mnemonic.startswith("db")
                           or mnemonic.startswith("b") and mnemonic not in ("btst", "bset", "bclr", "bchg")):
                waiting.append(int(target[1], 16))
            if mnemonic in ("rts", "rte", "rtr", "jmp", "bra"):
                break
            at += instruction.size
    assert len(size) > 27_000
    return {at + inside: at for at, length in size.items()
            for inside in range(1, length) if at + inside not in size}


def _broken_addresses(comments) -> list[tuple[str, str]]:
    inside = _inside_instructions()
    return [
        (where, f"0x{address} is inside the instruction at {inside[int(address, 16)]:#x}")
        for where, text in comments for address in re.findall(r"\b0x([45][0-9A-Fa-f]{4})\b", text)
        if int(address, 16) in inside]


def test_rom_addresses_in_comments_are_whole_instructions():
    assert _broken_addresses(_all_comments() + _test_and_tool_comments()) == []


def test_a_mistake_is_noticed():
    assert _unknown_names([("here", "``no_such_routine`` (0x40000)")]) == [("here", "no_such_routine")]
    assert _misplaced([("here", "``shots.resolve_no_hit``")]) == [("here", "shots.resolve_no_hit")]
    assert _broken_addresses([("here", "(0x518A2)")]) == []
    assert _broken_addresses([("here", "(0x5189E)")]) != []
