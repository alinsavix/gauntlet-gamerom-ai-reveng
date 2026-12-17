"""pytest plugin: compare every test's ``player_try_move`` call with ROM 0x41BF0.

From gauntpy, with the ROMs in place:

    PYTHONPATH=tools python -m pytest -q -n 0 -p rom_xcheck_plugin

``-n 0`` runs the tests in one process, which keeps the one report: ``rom_xcheck.txt``
in the current directory. Every call should be identical. A mismatch is a lead, not a
verdict: the fixture may hold something the snapshot cannot represent (see
``rom_exec.py``). Give a test that needs a certain draw a real ``GameRandom`` with a
seed that makes it, since the ROM cannot run a stub, and mark one whose records are
meant to be odd ``real_positions``, which loads them as they are.

The plugin replaces ``player_try_move`` under every name that holds it: the test modules'
imports, and ``players``, through which the hero's own tick calls it. The tick leaves the
end of the ROM's routine, meeting what stands in the cell entered, to
``resolve_entered_cell``, so its moves are compared after that. Only the one-pixel shove
of another hero is not compared by itself: it is part of the shover's move.
"""

from __future__ import annotations

import atexit
import copy
import functools
import os
import sys

import rom_exec
from gauntpy.game.subsystems import player_movement as pm

_results: list[tuple[str, object, object]] = []
_try_move = pm.player_try_move
_resolve = pm.resolve_entered_cell
_as_is = False                                    # the running test is marked real_positions
_pending: dict[int, tuple[object, int]] = {}      # hero -> the ROM's answer and our step's, until it resolves


def _rom(state, player_index, delta):
    try:
        return rom_exec.rom_try_move(
            copy.deepcopy(state), player_index, delta, state.movement_type or 2, as_is=_as_is,
        )
    except Exception as error:  # noqa: BLE001 -- a fixture the snapshot cannot load
        return ("error", repr(error))


def _compare(state, player_index, rom, result):
    slot = state.players[player_index].mob_slot
    python = (result, slot, state.mobs.hpos[slot] & 0xFFF0, state.mobs.vpos[slot] & 0xFFFF)
    test = os.environ.get("PYTEST_CURRENT_TEST", "?").split(" ")[0]
    _results.append((test, rom, python))


@functools.wraps(_try_move)
def player_try_move(state, player_index, delta, movement_flags, **kwargs):
    _pending.pop(player_index, None)
    if kwargs.get("core_only"):                   # a shove, inside the shover's own compared move
        return _try_move(state, player_index, delta, movement_flags, **kwargs)
    rom = _rom(state, player_index, delta)
    result = _try_move(state, player_index, delta, movement_flags, **kwargs)
    if kwargs:
        _pending[player_index] = (rom, result)
    else:
        _compare(state, player_index, rom, result)
    return result


@functools.wraps(_resolve)
def resolve_entered_cell(state, player_index, *args, **kwargs):
    rom, result = _pending.pop(player_index, (None, None))
    entered, refused = _resolve(state, player_index, *args, **kwargs)
    if rom is not None:
        _compare(state, player_index, rom, 0xF0 if refused else result)
    return entered, refused


def _replace_everywhere():
    for module in list(sys.modules.values()):
        names = getattr(module, "__dict__", {})
        for original, wrapper in ((_try_move, player_try_move), (_resolve, resolve_entered_cell)):
            if names.get(original.__name__) is original:
                setattr(module, original.__name__, wrapper)


def pytest_configure(config):
    _replace_everywhere()


def pytest_collection_modifyitems(session, config, items):
    _replace_everywhere()


def pytest_runtest_setup(item):
    global _as_is
    _pending.clear()
    _as_is = item.get_closest_marker("real_positions") is not None


@atexit.register
def _report():
    with open("rom_xcheck.txt", "w", encoding="utf-8") as report:
        same = sum(1 for _, rom, python in _results if rom == python)
        report.write(f"{same}/{len(_results)} calls identical\n")
        for test, rom, python in _results:
            if rom != python:
                report.write(f"{test}\n   ROM {rom}\n   PY  {python}\n")
