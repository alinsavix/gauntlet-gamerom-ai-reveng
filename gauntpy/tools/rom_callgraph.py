"""Compare the ROM's call graph with gauntpy's, through the function crosswalk.

The ROM side is every call and tail jump radare2 finds in each documented game routine,
jump-table destination (the roots ``rom_coverage.py map`` uses) and OS routine, with the calls
through a register radare2 does not follow and the routines pushed as arguments, kept in
``ROM_CALL_GRAPH.csv`` so the comparison runs without radare2. ``--write-rom`` regenerates it.

The Python side is every reference one function in ``gauntpy.game`` makes to another: a call,
or a function named as a value (a dispatch table, a callback). Each function's ``# ROM:``
metadata names the routines it implements. A reference to a function with no routine (a
helper) is followed through it, so a routine reached through helpers is still a call.

For each game routine R, against the Python functions that name it:

- *missing*: R calls X, and no function implementing R reaches X, or implements X itself.
- *unported*: R calls X, and no Python function implements X at all (a veneer, a Slapstic command,
  an OS service gauntpy does not run): the crosswalk says why X is not ported.
- *extra*: a function implementing R reaches X, which neither R nor any routine merged with R
  into the same function calls.

A tail jump, and a routine named as a value, are calls here, on both sides. OS calls compare by
the routine a veneer jumps to. Each root is analysed on its own (``analysis_script``), and a call
belongs to the nearest root at or before it whose analysis reaches it, unless nothing references
that root, no code and no jump table, and an earlier one reaches the call too (``instruction_owner``,
``referenced_entries``); a jump-table destination
belongs to the catalogued routine at or before it. A routine
gauntpy has no function for is looked through: what it calls, its caller may call. A ``part``
annotation is a piece of a routine's body, so reaching it is not a call. A mismatch is a
difference in shape, not in behaviour: the lockstep decides behaviour. ``CALL_GRAPH_REVIEW.csv``
records the reviewed missing and extra calls with the reason each is so; ``--check`` fails on any
other, and on a review that no longer matches anything. Unported calls need no review: the
crosswalk records why each of those routines has no function.
"""

from __future__ import annotations

import argparse
import ast
import bisect
import csv
import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_REPO = _ROOT.parent
_SOURCE = _ROOT / "src" / "gauntpy"
_GRAPH = _ROOT / "ROM_CALL_GRAPH.csv"
_REVIEW = _ROOT / "CALL_GRAPH_REVIEW.csv"
_GAME = (0x40000, 0x60000)

sys.path.insert(0, str(_HERE))
import rom_crosswalk  # noqa: E402


# --- the ROM's graph -----------------------------------------------------------------------------

def _register_calls(ops: list[dict]) -> list[tuple[int, int]]:
    """``jsr (An)`` and ``jmp (An)`` after a ``movea.l #address,An`` or ``lea address,An``.

    The compiler keeps a much-called routine's address in a register (``sound_play`` in a2, say)
    and calls through it, which radare2 does not follow. The load before a call in address order
    is taken as the one that reaches it.
    """
    found, held = [], {}
    for op in sorted(ops, key=lambda op: op["addr"]):
        code = bytes.fromhex(op.get("bytes", ""))
        if len(code) < 2:
            continue
        word = int.from_bytes(code[:2], "big")
        register = (word >> 9) & 7
        if (word & 0xF1FF) in (0x207C, 0x41F9) and len(code) >= 6:
            held[register] = int.from_bytes(code[2:6], "big")
        elif (word & 0xFFF8) in (0x4E90, 0x4ED0) and word & 7 in held:
            found.append((op["addr"], held[word & 7]))
        elif word in (0x2F3C, 0x4879) and len(code) >= 6:     # move.l #address,-(a7) / pea address
            address = int.from_bytes(code[2:6], "big")
            if address < _GAME[1]:
                found.append((op["addr"], address))          # a routine handed on as an argument
    return found


def analysis_script(roots: list[tuple[int, str]], commands: str) -> str:
    """A radare2 script analysing each root on its own: ``commands`` run on it after ``?e ROOT``.

    ``af`` stops at code another function already owns, so with the earlier roots' functions in
    place a routine that a register entry runs into keeps only what lies before the shared code
    (``pf_floor_update`` at 0x5E892, after ``pf_floor_draw_xy`` at 0x5E888: 3 of its 117
    instructions). Each root's function is deleted after it is read, and the loader's empty entry
    put back, since those entries are what make a ``jmp`` to a routine a tail call (S-278).
    """
    entries = {}
    for line in (_REPO / "doc" / "gauntlet_loader.r2").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "af+":
            entries[int(parts[1], 16)] = parts[2]
    lines = []
    for address, _ in roots:
        lines += [f"af- {address:#x}", f"af @ {address:#x}", f"?e ROOT {address:#x}",
                  *(command.format(address=f"{address:#x}") for command in commands.split("\n")),
                  f"af- {address:#x}"]
        if address in entries:
            lines.append(f"af+ {address:#x} {entries[address]}")
    return "\n".join(lines)


def referenced_entries(targets: set[int] | None = None) -> set[int]:
    """The entries the ROM references: ``targets`` (by default the call graph's) and the jump tables'.

    A jump-table destination is reached through its table, never by a call or jump of its own, but
    it is an entry the game uses all the same: without it ``instruction_owner`` hands an arm the
    dispatching routine's analysis reaches to that routine.
    """
    import rom_coverage

    if targets is None:
        with _GRAPH.open(encoding="utf-8", newline="") as handle:
            targets = {int(row["target"], 16) for row in csv.DictReader(handle)}
    return set(targets) | {address for address, _ in rom_coverage._dispatch()}


def instruction_owner(at: int, reached: dict[int, set[int]], referenced: set[int]) -> int:
    """The root an instruction belongs to, of those whose analysis reaches it.

    The nearest root at or before it: the routine laid out there, or the jump-table destination,
    rather than a caller whose analysis flowed in. An entry no code references, though, takes no
    code an earlier root also reaches: ``refresh_tile_visual`` (0x5F5A0) branches over the
    unreferenced legacy entry at 0x5F644 into the redraw they share (0x5F65E, 0x5F666), where
    ``pf_floor_draw_xy`` (0x5E888) branches over ``pf_floor_update``'s argument loads into the
    body of a routine the game calls (S-278).
    """
    roots = reached[at]
    before = sorted((root for root in roots if root <= at), reverse=True)
    for index, root in enumerate(before):
        if root in referenced or index == len(before) - 1:
            return root
    return min(roots)


def write_rom_graph() -> int:
    """Ask radare2 for every root's outgoing calls and tail jumps, and keep them."""
    import rom_coverage

    roots = rom_coverage._roots() + [
        (int(row["address"], 16), row["name"])
        for row in csv.DictReader((_REPO / "doc" / "generated" / "os_all_function_contracts.csv")
                                  .open(encoding="utf-8-sig", newline=""))
    ]
    script = analysis_script(roots, "afbj @ {address}\naxffj @ {address}\npdfj @ {address}")
    with tempfile.TemporaryDirectory() as work:
        commands = Path(work) / "calls.r2"
        commands.write_text(script + "\n", encoding="ascii")
        out = subprocess.run(
            [rom_coverage._r2(), "-q", "-n", "-e", "scr.color=0", "-e", "asm.flags=false",
             "-i", str(_REPO / "doc" / "gauntlet_loader.r2"), "-i", str(commands), "-c", "q", "malloc://1"],
            cwd=_REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
        ).stdout
    rows, current, inside = {}, None, []
    reached: dict[int, set[int]] = defaultdict(set)      # each instruction's roots
    for line in out.splitlines():
        if line.startswith("ROOT "):
            current, inside = int(line.split()[1], 16), []
            continue
        if current is not None and line.startswith("{"):     # pdfj: the routine's instructions
            ops = json.loads(line).get("ops", [])
            for op in ops:
                reached[op["addr"]].add(current)
            for at, target in _register_calls(ops):
                row = rows.setdefault((at, target), {"at": at, "kind": "call", "target": target, "roots": set()})
                row["roots"].add(current)
            current = None
            continue
        if current is None or not line.startswith("["):
            continue
        records = json.loads(line)
        if records and "size" in records[0]:          # afbj: the root's own blocks
            inside = [(block["addr"], block["addr"] + block["size"]) for block in records]
            continue
        for ref in records:
            kind, target, at = ref["type"], ref["ref"], ref["at"]
            if kind not in ("CALL", "CODE", "DATA") or (kind == "DATA" and target >= _GAME[1]):
                continue                               # a DATA reference counts when it names a routine
            if kind == "CODE" and any(low <= target < high for low, high in inside):
                continue                               # a branch inside the routine
            row = rows.setdefault((at, target), {"at": at, "kind": kind.lower(), "target": target, "roots": set()})
            row["roots"].add(current)
    # A call belongs to its instruction's owner, of the roots whose analysis reaches it (a register
    # call may resolve only in a caller's analysis that flowed in).
    referenced = referenced_entries({row["target"] for row in rows.values()})
    with _GRAPH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["root", "at", "kind", "target"], lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):
            row = rows[key]
            reached[row["at"]] |= row["roots"]
            root = instruction_owner(row["at"], reached, referenced)
            writer.writerow({"root": f"0x{root:X}", "at": f"0x{row['at']:X}", "kind": row["kind"],
                             "target": f"0x{row['target']:X}"})
    return len(rows)


def rom_calls(roms: dict[str, rom_crosswalk.RomFunction]) -> dict[str, set[str]]:
    """Each catalogued routine's callees, as crosswalk references."""
    entries = sorted(rom.address for rom in roms.values() if rom.image == "game")
    os_entries = {rom.address for rom in roms.values() if rom.image == "os"}
    os_sorted = sorted(os_entries)
    veneers = {rom.address: rom.target for rom in roms.values() if rom.image == "os" and rom.target}
    calls: dict[str, set[str]] = defaultdict(set)
    with _GRAPH.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            root, target = int(row["root"], 16), int(row["target"], 16)
            if root < _GAME[0]:
                caller = f"os:0x{os_sorted[bisect.bisect_right(os_sorted, root) - 1]:X}"
            else:
                caller = f"game:0x{entries[bisect.bisect_right(entries, root) - 1]:X}"
            if _GAME[0] <= target < _GAME[1]:
                if target not in entries:
                    continue                           # into the middle of a routine, or a table
                callee = f"game:0x{target:X}"
            elif target in veneers:
                callee = veneers[target]
            elif target in os_entries:
                callee = f"os:0x{target:X}"
            else:
                continue
            if callee != caller:
                calls[caller].add(callee)
    return calls


# --- gauntpy's graph -----------------------------------------------------------------------------

def _module_name(path: Path) -> str:
    return "gauntpy." + path.relative_to(_SOURCE).with_suffix("").as_posix().replace("/", ".")


def python_graph() -> tuple[dict[str, set[str]], dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Every gauntpy.game function's references to other functions, its routines, and those it enters.

    A ``part`` annotation names a piece of a routine's body, not its entry: reaching that function
    is running some of the routine's code inline, not calling it.
    """
    roms = rom_crosswalk.load_rom_inventory(_REPO)
    veneers = {ref: rom.target for ref, rom in roms.items() if rom.target}
    functions = {f.symbol: f for f in rom_crosswalk.load_python_inventory(_REPO)}
    refs = {symbol: tuple(veneers.get(ref, ref) for ref in f.refs) for symbol, f in functions.items()}
    entries = {symbol: tuple(veneers.get(ref, ref) for annotation in f.annotations if annotation.kind != "part"
                             for ref in annotation.refs) for symbol, f in functions.items()}
    modules: dict[str, ast.Module] = {}
    imports: dict[str, dict[str, str]] = defaultdict(dict)       # module -> local name -> target
    for path in sorted((_SOURCE / "game").rglob("*.py")):
        module = _module_name(path)
        if module.endswith(".__init__"):
            module = module.removesuffix(".__init__")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules[module] = tree
        package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = package[:len(package) - (node.level - 1)] if node.level else []
                source = ".".join([*base, *(node.module.split(".") if node.module else [])])
                for alias in node.names:
                    imports[module][alias.asname or alias.name] = f"{source}.{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports[module][alias.asname or alias.name.split(".")[0]] = alias.name
    methods: dict[str, list[str]] = defaultdict(list)
    for symbol in functions:
        parts = symbol.split(".")
        if len(parts) >= 2 and parts[-2][:1].isupper():
            methods[parts[-1]].append(symbol)

    def resolve(symbol: str, depth: int = 0) -> str | None:
        """A dotted name, followed through re-exports to the function it names."""
        if symbol in functions:
            return symbol
        module, _, name = symbol.rpartition(".")
        if depth < 8 and name in imports.get(module, {}):
            return resolve(imports[module][name], depth + 1)
        return None

    graph: dict[str, set[str]] = defaultdict(set)

    def visit(node: ast.AST, scope: list[str], module: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inner = [*scope, node.name]
            for child in node.body:
                visit(child, inner, module)
            if isinstance(node, ast.ClassDef):
                return
            owner = f"{module}.{'.'.join(inner)}"
            if owner not in functions:
                return
            for child in ast.walk(node):
                targets: list[str] = []
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                    for depth in range(len(inner), -1, -1):      # nested defs, then the module
                        target = resolve(f"{module}.{'.'.join([*inner[:depth], child.id])}")
                        if target:
                            targets = [target]
                            break
                elif isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Load):
                    if isinstance(child.value, ast.Name) and child.value.id in imports[module]:
                        target = resolve(f"{imports[module][child.value.id]}.{child.attr}")
                        targets = [target] if target else []
                    else:
                        targets = methods.get(child.attr, [])    # a method: every class's of that name
                graph[owner].update(target for target in targets if target != owner)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scope, module)

    for module, tree in modules.items():
        visit(tree, [], module)
    return graph, refs, entries


def reached(graph: dict[str, set[str]], refs: dict[str, tuple[str, ...]], start: str) -> set[str]:
    """The functions with routines a function reaches, through any helpers on the way."""
    found: set[str] = set()
    seen = {start}
    pending = list(graph.get(start, ()))
    while pending:
        symbol = pending.pop()
        if symbol in seen:
            continue
        seen.add(symbol)
        if refs.get(symbol):
            found.add(symbol)
        else:
            pending.extend(graph.get(symbol, ()))
    return found


def why(routine: str, callee: str) -> list[list[str]]:
    """The Python paths by which a function implementing ``routine`` reaches one implementing ``callee``."""
    graph, refs, _ = python_graph()
    paths = []
    for start in sorted(symbol for symbol, routines in refs.items() if routine in routines):
        parent: dict[str, str | None] = {start: None}
        pending = [start]
        while pending:
            symbol = pending.pop(0)
            for target in sorted(graph.get(symbol, ())):
                if target in parent:
                    continue
                parent[target] = symbol
                if callee in refs.get(target, ()):
                    path, at = [], target
                    while at is not None:
                        path.append(at)
                        at = parent[at]
                    paths.append(path[::-1])
                elif not refs.get(target):
                    pending.append(target)
    return paths


def through_unported(calls: dict[str, set[str]], implementers: dict[str, list[str]], callees: set[str]) -> set[str]:
    """The callees, and what any of them gauntpy has no function for calls in turn.

    An unported routine's work is done inline by whoever calls it in gauntpy, so its callees are
    calls of the routine that called it.
    """
    found, pending = set(callees), [callee for callee in callees if callee not in implementers]
    while pending:
        for callee in calls.get(pending.pop(), ()):
            if callee not in found:
                found.add(callee)
                if callee not in implementers:
                    pending.append(callee)
    return found


# --- the comparison ------------------------------------------------------------------------------

def compare() -> list[dict[str, str]]:
    roms = rom_crosswalk.load_rom_inventory(_REPO)
    calls = rom_calls(roms)
    graph, refs, entries = python_graph()
    implementers: dict[str, list[str]] = defaultdict(list)
    for symbol, routines in refs.items():
        for routine in routines:
            implementers[routine].append(symbol)
    found = []
    for ref, rom in sorted(roms.items(), key=lambda item: item[1].address):
        if rom.image != "game" or ref not in implementers:
            continue
        merged = {routine for symbol in implementers[ref] for routine in refs[symbol]}
        # A function reached stands for all the routines it implements: the call matches when the
        # ROM calls any of them. Only the routines it enters make it a call at all.
        everything = {symbol for start in implementers[ref] for symbol in reached(graph, refs, start)}
        # What the functions implementing a routine merged with R reach counts too, as the
        # ROM's calls of those routines count on the other side.
        cluster = {symbol for routine in merged for start in implementers[routine]
                   for symbol in reached(graph, refs, start)}
        symbols = {symbol for symbol in everything if not set(refs[symbol]) & merged}
        theirs = calls.get(ref, set())
        allowed = through_unported(calls, implementers, set(theirs).union(*(calls.get(routine, set())
                                                                             for routine in merged)))
        ours = {routine for symbol in everything | cluster for routine in refs[symbol]}
        for callee in sorted(theirs - ours - merged):
            found.append({"routine": ref, "name": rom.name,
                          "kind": "missing" if callee in implementers else "unported", "callee": callee,
                          "callee_name": roms[callee].name if callee in roms else ""})
        extra = {entries[symbol][0] for symbol in symbols
                 if entries[symbol] and not set(refs[symbol]) & allowed}
        for callee in sorted(extra):
            found.append({"routine": ref, "name": rom.name, "kind": "extra", "callee": callee,
                          "callee_name": roms[callee].name if callee in roms else ""})
    return found


def call_order() -> list[tuple[int, str, str, str, list[str], list[str]]]:
    """Routines whose direct function makes the calls both sides share in another order.

    The ROM is compiled C, laid out in its source's order, so a routine's call sites by address
    are the order of its statements. A direct function's references are taken in the order they
    run (a call after its arguments), with helpers expanded where they are called. Each callee
    counts at its first call; an inversion is a pair the two sides call in opposite orders. A
    switch or an if/else whose arms are laid out in another order shows up too: only one arm runs,
    so that is shape, not order.
    """
    roms = rom_crosswalk.load_rom_inventory(_REPO)
    graph, refs, entries = python_graph()
    names = {ref: rom.name for ref, rom in roms.items()}
    owners = sorted(rom.address for rom in roms.values() if rom.image == "game")
    veneers = {rom.address: rom.target for rom in roms.values() if rom.image == "os" and rom.target}
    os_entries = {rom.address for rom in roms.values() if rom.image == "os"}
    rom_order: dict[str, list[tuple[int, str]]] = defaultdict(list)
    with _GRAPH.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            root, target, at = int(row["root"], 16), int(row["target"], 16), int(row["at"], 16)
            if root < _GAME[0]:
                continue
            caller = f"game:0x{owners[bisect.bisect_right(owners, root) - 1]:X}"
            if _GAME[0] <= target < _GAME[1]:
                callee = f"game:0x{target:X}" if target in owners else None
            else:
                callee = veneers.get(target) or (f"os:0x{target:X}" if target in os_entries else None)
            if callee and callee != caller:
                rom_order[caller].append((at, callee))
    functions = {f.symbol: f for f in rom_crosswalk.load_python_inventory(_REPO)}
    trees: dict[Path, ast.Module] = {}

    def node_of(symbol: str) -> ast.AST | None:
        function = functions[symbol]
        path = _SOURCE / function.path
        tree = trees.setdefault(path, ast.parse(path.read_text(encoding="utf-8")))
        return next((node for node in ast.walk(tree)
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == function.line),
                    None)

    def ordered(symbol: str, seen: frozenset[str]) -> list[str]:
        node = node_of(symbol)
        if node is None:
            return []
        by_name = {target.rsplit(".", 1)[-1]: target for target in graph.get(symbol, ())}
        when = {id(call.func): (call.end_lineno, call.end_col_offset)
                for call in ast.walk(node) if isinstance(call, ast.Call)}
        # A helper defined inside the function runs where it is called, not where it is
        # written, so its body is walked at each call (once, at its first).
        nested = {n.name: n for n in ast.walk(node)
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not node}
        inside = {id(n) for helper in nested.values() for n in ast.walk(helper) if n is not helper}
        found: list[str] = []

        def walk(names, expanded: frozenset[str]) -> None:
            for child in sorted(names, key=lambda n: when.get(id(n), (n.lineno, n.col_offset))):
                name = child.id if isinstance(child, ast.Name) else child.attr
                if isinstance(child, ast.Name) and name in nested and name not in expanded:
                    helper = nested[name]
                    walk([n for n in ast.walk(helper) if isinstance(n, (ast.Name, ast.Attribute))
                          and n is not helper and id(n) in inside], expanded | {name})
                    expanded = expanded | {name}
                    continue
                target = by_name.get(name)
                if not target or target in seen:
                    continue
                if refs.get(target):
                    found.extend(entries.get(target) or refs[target])
                else:
                    found.extend(ordered(target, seen | {target}))

        walk([n for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute)) and id(n) not in inside],
             frozenset())
        return found

    report = []
    for symbol, function in functions.items():
        for annotation in function.annotations:
            if annotation.kind != "direct":
                continue
            for routine in annotation.refs:
                if routine not in rom_order:
                    continue
                theirs = list(dict.fromkeys(callee for _, callee in sorted(rom_order[routine])))
                ours = list(dict.fromkeys(c for c in ordered(symbol, frozenset({symbol})) if c != routine))
                common = [callee for callee in theirs if callee in ours]
                ours_common = [callee for callee in ours if callee in common]
                inversions = sum(ours_common.index(a) > ours_common.index(b)
                                 for i, a in enumerate(common) for b in common[i + 1:])
                if inversions:
                    report.append((inversions, routine, names[routine], symbol,
                                   [names.get(c, c) for c in common], [names.get(c, c) for c in ours_common]))
    return sorted(report, reverse=True)


def _reviewed() -> dict[tuple[str, str, str], str]:
    if not _REVIEW.is_file():
        return {}
    with _REVIEW.open(encoding="utf-8", newline="") as handle:
        return {(row["routine"], row["kind"], row["callee"]): row["reason"] for row in csv.DictReader(handle)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write-rom", action="store_true", help="regenerate ROM_CALL_GRAPH.csv with radare2")
    parser.add_argument("--check", action="store_true", help="fail on a mismatch CALL_GRAPH_REVIEW.csv lacks")
    parser.add_argument("--all", action="store_true", help="list reviewed mismatches too")
    parser.add_argument("--prune", action="store_true", help="drop the reviews whose difference has gone")
    parser.add_argument("--order", action="store_true",
                        help="list the routines whose direct function makes its calls in another order")
    parser.add_argument("--why", nargs=2, metavar=("ROUTINE", "CALLEE"),
                        help="print the Python paths behind one mismatch, e.g. game:0x4280E game:0x40FAE")
    args = parser.parse_args(argv)
    if args.order:
        rows = call_order()
        for count, routine, name, symbol, theirs, ours in rows:
            print(f"{count:3d} {routine} {name}  ({symbol.removeprefix('gauntpy.game.')})")
            print(f"      ROM: {theirs}")
            print(f"      PY : {ours}")
        print(f"{len(rows)} routines with calls in another order")
        return 0
    if args.why:
        for path in why(*args.why):
            print(" -> ".join(symbol.removeprefix("gauntpy.game.") for symbol in path))
        return 0
    if args.write_rom:
        print(f"{write_rom_graph()} ROM calls written to {_GRAPH.name}")
    found = compare()
    reviewed = _reviewed()
    unported = [row for row in found if row["kind"] == "unported"]
    found = [row for row in found if row["kind"] != "unported"]
    if args.all:
        for row in unported:
            print(f"unported {row['routine']} {row['name']} -> {row['callee']} {row['callee_name']}")
    new = [row for row in found if (row["routine"], row["kind"], row["callee"]) not in reviewed]
    stale = set(reviewed) - {(row["routine"], row["kind"], row["callee"]) for row in found}
    for row in found if args.all else new:
        reason = reviewed.get((row["routine"], row["kind"], row["callee"]), "")
        print(f"{row['kind']:8s} {row['routine']} {row['name']} -> {row['callee']} {row['callee_name']}"
              + (f"  | {reason}" if reason else ""))
    for key in sorted(stale):
        print(f"stale review: {' '.join(key)}")
    if args.prune and stale:
        with _REVIEW.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, [row for row in reader
                                              if (row["routine"], row["kind"], row["callee"]) not in stale]
        with _REVIEW.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"{len(stale)} stale reviews dropped")
        stale = set()
    print(f"{len(found)} mismatches, {len(found) - len(new)} reviewed, {len(new)} new, {len(stale)} stale reviews; "
          f"{len(unported)} calls into routines the crosswalk says are not ported")
    return 1 if args.check and (new or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
