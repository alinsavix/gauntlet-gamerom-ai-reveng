"""The ROM adapter acquires data; game setup owns every state/RNG write."""

import ast
import inspect

import pytest

from gauntpy.game import maze
from gauntpy import maze_rom
from gauntpy.game.constants import GameMode
from gauntpy.render.state_dump import state_dump_payload
from gauntpy.game.state import GameState


def test_game_maze_module_does_not_import_the_decoder_directly():
    tree = ast.parse(inspect.getsource(maze))
    assert not [
        node for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").split(".")[0] == "gex"
    ]


@pytest.mark.parametrize("reset", [False, True])
def test_failed_rom_acquisition_leaves_all_state_unchanged(monkeypatch, reset):
    state = GameState(
        levelnum_current=17, mazenum_current=16, level_players_active=2,
        thief_enter_time=123, monster_slowmo_timer=45,
    )
    state.mobs.picture[100] = 0x8000
    before = state_dump_payload(state)["state"]

    def unavailable(_number):
        raise maze.MazeError("deliberately unavailable test ROM")

    monkeypatch.setattr(maze, "find_maze", unavailable)
    if reset:
        assert maze.reset_and_load_level(state, 18, maze_number=17) is False
    else:
        with pytest.raises(maze.MazeError, match="deliberately unavailable"):
            maze.load_level(state, 18, maze_number=17)
    assert state_dump_payload(state)["state"] == before


def test_a_record_runs_to_the_end_of_its_bank(monkeypatch):
    reads = []

    def read(address, count):
        reads.append((address, count))
        return bytes(count)

    monkeypatch.setattr(maze_rom, "slapstic_read_bytes", read)
    assert maze_rom.maze_record_read(maze_rom.MazeLocation(2, 0x39F00)) == bytes(0x100)
    assert reads == [(0x38000 + 2 * 0x2000 + 0x1F00, 0x100)]


def test_adapter_exposes_acquisition_errors_without_game_fallbacks(monkeypatch):
    def unavailable(_address, _count):
        raise maze_rom.GexError("missing fixture")

    monkeypatch.setattr(maze_rom, "slapstic_read_bytes", unavailable)
    with pytest.raises(maze.MazeError, match="could not find maze 7") as error:
        maze_rom.find_maze(7)
    assert isinstance(error.value.__cause__, maze_rom.GexError)


@pytest.mark.parametrize(
    "mode,requested_maze", [(GameMode.SCORES, 103), (GameMode.DEMO, 102)],
)
def test_rom_free_attract_requests_scenery_without_pretending_it_loaded(
    monkeypatch, mode, requested_maze,
):
    from gauntpy.game.subsystems.attract import start_attract_screen

    requests = []

    def unavailable(number):
        requests.append(number)
        raise maze.MazeError("deliberately unavailable test ROM")

    monkeypatch.setattr(maze, "find_maze", unavailable)
    state = GameState(levelnum_current=42, mazenum_current=77)
    start_attract_screen(state, mode)
    assert requests == [requested_maze]
    assert state.levelnum_current == 1
    assert state.mazenum_current == (0 if mode == GameMode.DEMO else 103)   # 0x4A134
    assert state.ptr_maze_data is None
