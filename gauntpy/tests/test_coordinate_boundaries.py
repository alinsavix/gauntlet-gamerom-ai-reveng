"""Architecture guards for native MOB coordinate arithmetic."""

from __future__ import annotations

import ast
from pathlib import Path


SRC = Path(__file__).resolve().parents[1] / "src" / "gauntpy"
COORDS = SRC / "game" / "coords.py"


def _python_sources():
    yield from sorted(SRC.rglob("*.py"))


def test_native_mask_literals_live_only_in_coords():
    forbidden = {0xFF80}
    violations = []
    for path in _python_sources():
        if path == COORDS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in forbidden:
                violations.append(
                    f"{path.relative_to(SRC)}:{node.lineno}: {node.value:#06x}"
                )
    assert violations == [], (
        "use coords constants/helpers for native MOB masks:\n"
        + "\n".join(violations)
    )


def test_no_direct_position_shift_on_mob_words():
    violations = []
    for path in _python_sources():
        if path == COORDS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.BinOp) or not isinstance(
                node.op, (ast.LShift, ast.RShift)
            ):
                continue
            if not isinstance(node.right, ast.Constant) or node.right.value != 7:
                continue
            expression = ast.unparse(node.left).lower()
            if "hpos" in expression or "vpos" in expression:
                violations.append(
                    f"{path.relative_to(SRC)}:{node.lineno}: {ast.unparse(node)}"
                )
    assert violations == [], (
        "decode/encode MOB words through coords.py:\n" + "\n".join(violations)
    )


def test_no_direct_coordinate_field_masks():
    violations = []
    for path in _python_sources():
        if path == COORDS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            direct_mask = (
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.BitAnd)
                and isinstance(node.right, ast.Name)
                and node.right.id in {"POS_FIELD_MASK", "POS_LOW_MASK"}
            )
            augmented_mask = (
                isinstance(node, ast.AugAssign)
                and isinstance(node.op, ast.BitAnd)
                and isinstance(node.value, ast.Name)
                and node.value.id in {"POS_FIELD_MASK", "POS_LOW_MASK"}
            )
            if direct_mask or augmented_mask:
                violations.append(
                    f"{path.relative_to(SRC)}:{node.lineno}: {ast.unparse(node)}"
                )
    assert violations == [], (
        "use coords.position_field/low_field/replace_position:\n"
        + "\n".join(violations)
    )


def test_no_hand_packed_pixel_cell_formula():
    violations = []
    for path in _python_sources():
        if path == COORDS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.LShift):
                continue
            if not isinstance(node.right, ast.Constant) or node.right.value != 5:
                continue
            if any(
                isinstance(child, ast.BinOp)
                and isinstance(child.op, ast.RShift)
                and isinstance(child.right, ast.Constant)
                and child.right.value == 4
                for child in ast.walk(node.left)
            ):
                violations.append(
                    f"{path.relative_to(SRC)}:{node.lineno}: {ast.unparse(node)}"
                )
    assert violations == [], (
        "use coords.pixels_to_slot/mob_cell_of:\n"
        + "\n".join(violations)
    )


# Screen rows fold a position into the playfield and turn its sign over. The ROM works in the
# position words themselves, so wherever it decides something from a position, a screen row
# parts from it as soon as a position wraps through 0: below the bottom edge, at a seam, or a
# record with no position (the dragon's targeting, S-256; the thief's dodge scan, S-255).
_SCREEN_ROW_READS = {"vpos_y", "screen_y", "decode_vpos_at_y"}
# Display uses, where the result is taken modulo the screen or only drawn.
_SCREEN_ROW_ALLOWED = {
    ("game/mob.py", "position"),            # a convenience for tests and drawing; no game routine calls it
    ("game/subsystems/score.py", "vpos_y"),  # a text box's cell, taken modulo the screen (& 0x3F)
}


def test_game_logic_reads_positions_as_native_words():
    violations = []
    for path in sorted((SRC / "game").rglob("*.py")):
        if path == COORDS:
            continue
        relative = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                if name not in _SCREEN_ROW_READS:
                    continue
                if (relative, function.name) in _SCREEN_ROW_ALLOWED or (relative, name) in _SCREEN_ROW_ALLOWED:
                    continue
                violations.append(f"{relative}:{node.lineno}: {name}() in {function.name}")
    assert violations == [], (
        "game logic should take positions as native words (coords.vpos_v), not screen rows:\n"
        + "\n".join(sorted(set(violations)))
    )


# The ROM knows a hero by its record: the palette nibble of its H word (0x0C-0x0F), type 0 in its
# link word, and the player in its state word. Asking instead whose slot a cell is agrees in play
# and parts in edge states (a hero the thief leaves with no position, two heroes sharing a record,
# S-253 to S-257). Each such comparison here is audited; a new one has to be checked against the ROM.
_AUDITED_SLOT_COMPARISONS = {
    ("game/low_ram.py", "rom_object_type"): "the ROM's type for a hero's own record, the thief's excepted",
    ("game/subsystems/mob_probes.py", "_probe_candidate_deferred"): "the mover's own record and powers",
    ("game/subsystems/monster_movement.py", "_cell_player_index"): "used behind the palette test, victims by state word",
    ("game/subsystems/player_movement.py", "resolve_entered_cell"): "the mover's own record",
    ("game/subsystems/player_transport.py", "tport_player_move"): "the transporting hero's own record",
    ("game/subsystems/players.py", "main_move_players"): "the mover's own record and its cell test (0x424CA)",
}


def test_cells_are_matched_to_heroes_only_where_audited():
    found = set()
    for path in sorted((SRC / "game").rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Compare):
                    continue
                sides = [node.left, *node.comparators]
                slots = [side for side in sides if isinstance(side, ast.Attribute) and side.attr == "mob_slot"]
                others = [side for side in sides if side not in slots]
                if slots and not all(isinstance(side, ast.Constant) for side in others):
                    found.add((relative, function.name, node.lineno))
    unaudited = sorted(f"{path}:{line} in {name}" for path, name, line in found
                       if (path, name) not in _AUDITED_SLOT_COMPARISONS)
    assert unaudited == [], (
        "a cell matched to a hero by its slot; check what the ROM tests (palette, type or state "
        "word) and audit it:\n" + "\n".join(unaudited)
    )


# Every direction gauntpy keeps is on the ROM's compass (0 = up, 2 = right, ... 7 = up-left): the
# monsters' state words, the heroes' facing, the shots, the thief and the dragon. gauntpy used to
# keep monsters and heroes two steps round (0 = right) and convert where they met the ROM's tables,
# which is how the ROM test machine came to be handed the wrong state words (S-259). A quarter turn
# of a direction, or a table that is one, would bring a second compass back.
_QUARTER_TURNS = (
    [(i + 2) & 7 for i in range(8)],
    [(i + 6) & 7 for i in range(8)],
)


def test_game_logic_keeps_one_compass():
    found = []
    for path in sorted((SRC / "game").rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
                for turn, mask in ((node.left, node.right), (node.right, node.left)):
                    if (isinstance(mask, ast.Constant) and mask.value == 7
                            and isinstance(turn, ast.BinOp) and isinstance(turn.op, (ast.Add, ast.Sub))
                            and isinstance(turn.right, ast.Constant) and turn.right.value in (2, 6)):
                        found.append(f"{relative}:{node.lineno}: {ast.unparse(node)}")
            if (isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) == 8
                    and all(isinstance(e, ast.Constant) for e in node.elts)
                    and [e.value for e in node.elts] in _QUARTER_TURNS):
                found.append(f"{relative}:{node.lineno}: a quarter-turn table")
    assert found == [], (
        "a direction turned a quarter round; gauntpy keeps the ROM's compass throughout:\n"
        + "\n".join(found)
    )
