"""pytest plugin: compare every test's ``player_try_move`` call with ROM 0x41BF0.

From gauntpy, with the ROMs in place:

    PYTHONPATH=tools python -m pytest -q -n 8 -p rom_xcheck_plugin

The workers' results go into one report, ``rom_xcheck.txt`` in the current directory. Every call should be identical. A mismatch is a lead, not a
verdict: the fixture may hold something the snapshot cannot represent (see
``rom_exec.py``). Give a test that needs a certain draw a real ``GameRandom`` with a
seed that makes it, since the ROM cannot run a stub, and mark one whose records are
meant to be odd ``real_positions``, which loads them as they are.

The plugin replaces ``player_try_move`` under every name that holds it: the test modules'
imports, and ``players``, through which the hero's own tick calls it.
The one-pixel shove of another hero enters the core directly, so it is compared as part of
the shover's move.
"""

from __future__ import annotations

import copy
import functools
import os
import sys

import pytest

import rom_exec
from gauntpy.game.subsystems import player_movement as pm

_results: list[tuple[str, object, object]] = []
_try_move = pm.player_try_move
_as_is = False                                    # the running test is marked real_positions


def _rom(state, player_index, speed, delta):
    try:
        return rom_exec.rom_try_move(
            copy.deepcopy(state), player_index, delta, state.movement_type or 2, as_is=_as_is,
            speed=speed,
        )
    except Exception as error:  # noqa: BLE001 -- a fixture the snapshot cannot load
        return ("error", repr(error))


def _compare(state, player_index, rom, result):
    slot = state.players[player_index].mob_slot
    python = (result, slot, state.mobs.hpos[slot] & 0xFFF0, state.mobs.vpos[slot] & 0xFFFF)
    test = os.environ.get("PYTEST_CURRENT_TEST", "?").split(" ")[0]
    _results.append((test, rom, python))


@functools.wraps(_try_move)
def player_try_move(state, player_index, speed, joystick):
    rom = _rom(state, player_index, speed, ~joystick & 0xF0)
    result = _try_move(state, player_index, speed, joystick)
    _compare(state, player_index, rom, result)
    return result


def _replace_everywhere():
    for module in list(sys.modules.values()):
        names = getattr(module, "__dict__", {})
        if names.get("player_try_move") is _try_move:
            module.player_try_move = player_try_move


def pytest_configure(config):
    _replace_everywhere()


def pytest_collection_modifyitems(session, config, items):
    _replace_everywhere()


def pytest_runtest_setup(item):
    global _as_is
    _as_is = item.get_closest_marker("real_positions") is not None


def _lines():
    return [f"{test}\n   ROM {rom}\n   PY  {python}\n" for test, rom, python in _results if rom != python]


_workers: list[tuple[int, list[str]]] = []


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    """pytest-xdist, in the main process: one worker has finished, or died with its results."""
    found = getattr(node, "workeroutput", {}).get("rom_xcheck")
    _workers.append(tuple(found) if found else (0, [f"a worker's results were lost: {error}\n"]))


def pytest_sessionfinish(session):
    if hasattr(session.config, "workeroutput"):
        session.config.workeroutput["rom_xcheck"] = (len(_results), _lines())
        return
    calls = len(_results) + sum(count for count, _ in _workers)
    different = _lines() + [line for _, lines in _workers for line in lines]
    with open("rom_xcheck.txt", "w", encoding="utf-8") as report:
        report.write(f"{calls - len(different)}/{calls} calls identical\n")
        report.writelines(different)
