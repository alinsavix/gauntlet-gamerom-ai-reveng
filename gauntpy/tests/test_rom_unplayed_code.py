"""ROM routines whose rarer branches no flight, level load or sweep reaches, called on their own.

``tools/python_coverage.py`` names the gauntpy code nothing runs beside the ROM. Where the ROM has the
same branch and a state can be built that takes it, the comparison is here.
"""

from __future__ import annotations

import copy
import importlib.util
import random
import struct
import sys
from pathlib import Path

import pytest

from gauntpy.game import maze
from gauntpy.game.alpha_memory import write_alpha_word
from gauntpy.game.constants import GameMode, MazeObjIds, PlayerStatus
from gauntpy.game.coords import native_v
from gauntpy.game.eeprom_device import EepromImage, EepromRotation
from gauntpy.game.maze import maze_scan_objects, reset_and_load_level
from gauntpy.game.playfield import pf_replace
from gauntpy.game.rng import GameRandom
from gauntpy.game.state import GameState
from gauntpy.game.subsystems import (
    dragon, eeprom, exits, level_transitions, maze_objects, player_items, player_lifecycle, player_names,
    player_transport, players, score, session, shot_damage, shot_effects, shots, thief,
)
from gauntpy.game.subsystems.camera import scroll_to_slot
from gauntpy.game.subsystems.shot_collision import shot_mob_collision

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "rom_exec.py"
if "gauntpy_rom_exec" in sys.modules:       # one copy per process: it keeps the coverage record
    rom_exec = sys.modules["gauntpy_rom_exec"]
else:
    _SPEC = importlib.util.spec_from_file_location("gauntpy_rom_exec", _TOOL)
    rom_exec = importlib.util.module_from_spec(_SPEC)
    sys.modules[_SPEC.name] = rom_exec
    _SPEC.loader.exec_module(rom_exec)

_HERO = (10 << 5) | 10
_TABLES = (0x902000, 0x902800, 0x903000, 0x903800, 0x904066)      # picture, H, V, link, state


def _rom(state: GameState, as_is: bool = False):
    return rom_exec.RomMachine.from_state(copy.deepcopy(state), as_is=as_is)


def _call(machine, entry: int, *args: int) -> int:
    """The routine's D0 as a signed word."""
    value = machine.call(entry, *args) & 0xFFFF
    assert machine.halted, "the ROM routine did not return"
    return value - 0x10000 if value & 0x8000 else value


def _hero(state: GameState, index: int = 0, slot: int = _HERO, x: int | None = None) -> None:
    player = state.players[index]
    player.status, player.mob_slot = PlayerStatus.ALIVEHERE, slot
    player.health, player.coincount = 500, 1
    x = (slot & 0x1F) * 16 - 4 if x is None else x
    state.mobs.create(slot, tile=0x1E0D, hpos=((x << 7) & 0xFFFF) | (0x0C + index),
                      vpos=native_v((slot >> 5) * 16) << 7, obj_type=int(MazeObjIds.PLAYERSTART), state=index)
    state.player_tile_or_tport_dest[index] = slot
    state.level_players_active += 1


def _open_field() -> GameState:
    state = GameState(game_mode=GameMode.NORMAL)
    state.rng.seed = 0x1234
    _hero(state)
    scroll_to_slot(state, _HERO)
    return state


def _same_board(machine, state: GameState) -> None:
    """The records from row 1 down, the playfield and the random seed."""
    mobs = state.mobs
    for base, words in zip(_TABLES, (mobs.picture, mobs.hpos, mobs.vpos, mobs.link, mobs.state_link)):
        rom = machine.read_words(base, 1024)
        assert {hex(slot): (hex(rom[slot]), hex(words[slot] & 0xFFFF)) for slot in range(32, 1024)
                if rom[slot] != words[slot] & 0xFFFF} == {}, hex(base)
    playfield = struct.unpack(">4096H", bytes(machine.cpu.mem_read(0x900000, 0x2000)))
    assert [i for i in range(4096) if playfield[i] != state.playfield_ram[i] & 0xFFFF] == []
    assert machine.r16(0x904BFC) == state.rng.seed & 0xFFFF


# --- random numbers -----------------------------------------------------------------------

@pytest.mark.parametrize("seed", [0, 1, 0x1234, 0x7FFF, 0x8000, 0xFFFF])
def test_a_draw_from_a_given_seed_matches_the_rom(seed):
    """0x5FC22, which the game never calls: the same draw as 0x5FC4E, from the caller's own seed."""
    for bound in (1, 2, 5, 100, 0x3E0):
        machine = _rom(GameState())
        machine.w16(0x905800, seed)
        assert (_call(machine, 0x5FC22, bound, 0x905800), machine.r16(0x905800)) == \
            GameRandom(0x4321).random_seeded(bound, seed)


# --- cells and exits ----------------------------------------------------------------------

@pytest.mark.parametrize("occupant", ["wall", "nothing", "creature"])
@pytest.mark.parametrize("obj_type", [MazeObjIds.TILE_FLOOR, MazeObjIds.EXIT])
def test_retiling_a_cell_matches_the_rom(obj_type, occupant):
    """0x5F31E for the two types the ROM's nine calls ever pass it, over each kind of cell."""
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=6)
    state.rng.seed = 0x1234
    mobs = state.mobs
    inner = [slot for slot in range(64, 960) if 0 < slot & 0x1F < 31]
    if occupant == "wall":
        slot = next(s for s in inner if mobs.picture[s] == 0x8000)
    else:
        slot = next(s for s in inner if not mobs.picture[s])
    if occupant == "creature":
        mobs.create(slot, tile=0x800, hpos=((slot & 0x1F) * 16 - 4) << 7, vpos=native_v((slot >> 5) * 16) << 7,
                    obj_type=int(MazeObjIds.MONST_GHOST), state=0)
    machine = _rom(state, as_is=True)
    _call(machine, 0x5F31E, slot, int(obj_type))
    pf_replace(state, slot, int(obj_type))
    _same_board(machine, state)


@pytest.mark.parametrize("mode", [-1, 0, 3])
def test_looking_for_starts_exits_and_foods_where_there_are_none_matches_the_rom(mode):
    """0x43DFA: nothing found, so nothing is drawn or picked, not even a random number."""
    state = _open_field()
    state.mobs.unlink_and_clear(_HERO)
    state.players[0].status, state.players[0].mob_slot = PlayerStatus.REMOVED, 0
    machine = _rom(state)
    _call(machine, 0x43D8C, mode)
    maze_scan_objects(state, mode)
    _same_board(machine, state)


@pytest.mark.parametrize("slot", [0x151, 0x200, 0x2AA, 0x333])
def test_an_exits_place_in_the_list_matches_the_rom(slot):
    """0x52B06; for a cell that is not in it (0x333), the number of exits."""
    state = GameState()
    state.exit_slots = [0x151, 0x200, 0x2AA]
    machine = _rom(state)
    machine.w16(0x904A06, 3)
    machine.write_words(0x910740, state.exit_slots)
    assert _call(machine, 0x52B06, slot) == exits.exit_get_id(state, slot)


# --- level bookkeeping --------------------------------------------------------------------

@pytest.mark.parametrize("next_level", [6, 7, 20])
@pytest.mark.parametrize("maze", [20, 0x67, 0x68, 0x73])
@pytest.mark.parametrize("secret,potion,treasure", [(0, 0, 0), (1, 1, 1), (9, 0, 3), (0, 2, 0)])
def test_the_level_end_countdowns_match_the_rom(secret, potion, treasure, maze, next_level):
    """0x4A748-0x4A78C: a treasure countdown already out goes to the tally, as a bonus room does."""
    state = GameState()
    state.secret_possible_counter, state.level_next_potion = secret, potion
    state.level_next_treasure, state.level_next, state.mazenum_current = treasure, next_level, maze
    machine = _rom(state)
    for address, value in ((0x904878, secret), (0x904B7E, potion), (0x904B80, treasure),
                           (0x904B52, next_level), (0x904000, maze)):
        machine.w16(address, value)
    reached: list[int] = []

    def stop(cpu, address, _size, _data):
        reached.append(address)
        cpu.emu_stop()

    for address in (0x4A78C, 0x4ACC0):          # the tally's call, and the way past it
        machine.cpu.hook_add(rom_exec.unicorn.UC_HOOK_CODE, stop, begin=address, end=address)
    machine.call(0x4A748)
    assert reached == [0x4A78C if level_transitions.advance_level_countdowns(state) else 0x4ACC0]
    assert (machine.r16(0x904878), machine.r16(0x904B7E), machine.r16(0x904B80)) == (
        state.secret_possible_counter, state.level_next_potion, state.level_next_treasure)


@pytest.mark.parametrize("case,drawn", [
    ("plain", True), ("heroes playing", False), ("level 1", False), ("attract off", False), ("dying", False),
    ("choosing", True),
])
def test_when_the_continue_prompt_shows_matches_the_rom(case, drawn):
    """0x44C7E's four tests, by whether it goes on to its first call (0x44D06)."""
    state = GameState(game_mode=GameMode.NORMAL)
    state.levelnum_current, state.attract_timer = 1 if case == "level 1" else 5, 0
    if case == "heroes playing":
        state.level_players_active = 1
    if case == "attract off":
        state.attract_timer = 0xFFFF
    if case in ("dying", "choosing"):
        state.players[2].status = PlayerStatus.INITIALS if case == "dying" else PlayerStatus.SELECT
    machine = _rom(state)
    machine.w16(0x904B7C, state.attract_timer)
    calls = machine.count_calls(0x44D06)
    machine.call(0x44C7E)
    player_lifecycle.show_continue_prompt(state)
    assert bool(calls[0]) == bool(state.sound_log) == drawn


def test_a_hero_with_no_record_loses_no_health_as_on_the_rom():
    """0x46744: a hero in play whose record is gone, as after a thief lands on it."""
    state = _open_field()
    state.mobs.unlink_and_clear(_HERO)
    state.players[0].mob_slot = 0
    machine = _rom(state)
    machine.call(0x466F6)
    assert machine.halted
    player_lifecycle.main_health_countdown(state)
    assert struct.unpack(">i", bytes(machine.cpu.mem_read(0x904980, 4)))[0] == state.players[0].health == 500


def test_a_message_box_for_a_landing_off_the_screen_goes_to_the_middle_as_on_the_rom():
    """0x4CC22-0x4CC34, reached with the destination's cell and with the hero's own."""
    middles = 0
    for transporting in (False, True):
        for column in range(0, 32, 3):
            for row in range(1, 32, 3):
                state = GameState(game_mode=GameMode.NORMAL)
                state.dialog_box_width, state.dialog_box_height = 12, 5
                cell = (row << 5) | column
                _hero(state, 0, _HERO if transporting else cell)
                scroll_to_slot(state, _HERO)
                if transporting:
                    state.player_tport_phase[0] = 4
                    state.player_tile_or_tport_dest[0] = cell
                machine = _rom(state)
                machine.w16(0x904A9A, 12)
                machine.w16(0x904A9C, 5)
                _call(machine, 0x4CB50, 0)
                score.dialog_position_box(state, 0)
                assert (machine.r16(0x904AA0), machine.r16(0x904AA2)) == (
                    state.dialog_box_column, state.dialog_box_row), (transporting, column, row)
                middles += transporting and (state.dialog_box_column, state.dialog_box_row) == (8, 9)
    assert middles, "no box went to the middle, so that branch is not checked"


# --- transporters -------------------------------------------------------------------------

@pytest.mark.parametrize("picture", [0, 1, 0x800, 0x8000, 0x8001])
@pytest.mark.parametrize("obj_type", [0, 0x0D, 0x0E, 0x18, 0x2F, 0x3C, 0x3E])
def test_which_cells_a_transport_may_land_on_matches_the_rom(obj_type, picture):
    """0x50ADE, for each picture and type it names, each hero's colour and with and without a key."""
    cell = 0x155
    for palette in (0, 0x0C, 0x0D):
        for keys in (0, 1):
            state = _open_field()
            state.players[0].keysnum = keys
            state.mobs.picture[cell], state.mobs.hpos[cell] = picture, (0x55 << 11) | palette
            state.mobs.link[cell] = obj_type << 10
            machine = _rom(state)
            assert _call(machine, 0x50ADE, cell, 0) == player_transport.tport_check_dest(state, cell, 0)


@pytest.mark.parametrize("beside", ["another hero", "a wall", "an exit"])
def test_what_stops_a_landing_heros_look_around_matches_the_rom(beside):
    """0x50BF2-0x50C1C: the record a probe meets is left alone if it is a hero or a tile marker."""
    state = _open_field()
    neighbour = _HERO - 0x20
    if beside == "another hero":
        _hero(state, 1, neighbour)
        state.mobs.vpos[neighbour] = state.mobs.vpos[_HERO]                 # right on top of the lander
    else:
        # A marker is taken to its cell before it is measured, so give it the lander's.
        state.mobs.picture[neighbour] = 0x8000 if beside == "a wall" else 0x8001
        state.mobs.hpos[neighbour] = state.mobs.hpos[_HERO] & 0xFF80
        state.mobs.vpos[neighbour] = state.mobs.vpos[_HERO]
        state.mobs.link[neighbour] = int(MazeObjIds.WALL_REGULAR if beside == "a wall" else MazeObjIds.EXIT) << 10
    machine = _rom(state)
    assert _call(machine, 0x406B6, _HERO) == neighbour, "the probe meets nothing"
    for probe in (0x406B6, 0x40732, 0x4083A, 0x408A0):
        _call(machine, 0x50BB8, probe, _HERO, 0)
    player_transport.scan_move_path_interactions(state, _HERO, 0)
    _same_board(machine, state)


# --- the thief ----------------------------------------------------------------------------

_THIEF_WORDS = {"thief_mode": 0x904BA0, "thief_previous_pos": 0x904BA2, "thief_current_pos": 0x904BA4,
                "thief_next_pos": 0x904BA6, "tport_frame_counter": 0x904BD6, "tport_transition_mob": 0x904BE0}


def _thief(state: GameState, slot: int, mode: int = 1) -> None:
    state.mobs.create(slot, tile=0x2000, hpos=((slot & 0x1F) * 16 - 4) << 7, vpos=native_v((slot >> 5) * 16) << 7,
                      obj_type=int(MazeObjIds.PLAYERSTART))
    state.thief_mob_slot = state.thief_current_pos = state.thief_next_pos = slot
    state.thief_previous_pos = slot + 1
    state.thief_mode, state.thief_victim = mode, 0
    state.thief_enter_time = state.tport_frame_counter = -1


def _same_thief(machine, state: GameState) -> None:
    assert {name: machine.r16(address) for name, address in _THIEF_WORDS.items()} == {
        name: getattr(state, name) & 0xFFFF for name in _THIEF_WORDS}


@pytest.mark.parametrize("mode", [0x01, 0x02, 0x09, 0x0A, 0x81, 0x8A])
@pytest.mark.parametrize("out", [True, False])
@pytest.mark.parametrize("entry,routine", [(0x4E1B8, thief.thief_begin_dodge), (0x4E172, thief.thief_end_dodge)])
def test_starting_and_ending_a_dodge_match_the_rom(entry, routine, out, mode):
    """Neither does anything with no thief out, nor a second time running."""
    state = _open_field()
    if out:
        _thief(state, 0x18C, mode)
    state.thief_mode = mode
    machine = _rom(state)
    _call(machine, entry)
    routine(state)
    _same_thief(machine, state)


def test_robbing_a_hero_with_nothing_at_all_matches_the_rom():
    """0x4E306-0x4E314: even the multiplier 0, which no hero in play has."""
    state = _open_field()
    _thief(state, 0x18C)
    state.players[0].bonusmult = 0
    machine = _rom(state)
    assert _call(machine, 0x4E1FE, 0) == thief.thief_steal_from_player(state, 0)
    assert struct.unpack(">I", bytes(machine.cpu.mem_read(0x904BB4, 4)))[0] == state.thief_item_carried
    assert machine.r16(0x90490E) == state.players[0].bonusmult & 0xFFFF
    _same_thief(machine, state)


@pytest.mark.parametrize("beside", [False, True])
def test_a_thief_taking_a_pad_with_a_hero_beside_the_landing_matches_the_rom(beside):
    """0x4FBAA-0x4FBBC: the landing is refused, and the thief walks on."""
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=16)
    state.rng.seed = 0x1234
    pads = player_transport._tport_pos_table(state)
    near, far = pads[0], pads[1]
    state.tport_route_forward[1] = 2 << 8 | 3                  # pad 1 leads to pad 2
    state.tport_route_reverse[2] = 1 << 8 | 3                  # and the thief leaves that one to the right
    landing = far + 1
    if state.mobs.picture[landing]:
        state.mobs.unlink_and_clear(landing)
    if state.mobs.picture[landing + 1]:
        state.mobs.unlink_and_clear(landing + 1)
    hero = landing + 1 if beside else _HERO
    _hero(state, 0, hero, x=(hero & 0x1F) * 16 - 8)            # 12 pixels from the landing: under the limit of 15
    if state.mobs.picture[near - 1]:
        state.mobs.unlink_and_clear(near - 1)
    _thief(state, near - 1)
    state.thief_next_pos = near
    machine = _rom(state)
    result = _call(machine, 0x4FAD4, near)
    assert result == thief.thief_enter_tport(state, near) == (0 if beside else -1)
    _same_thief(machine, state)


# --- the dragon ---------------------------------------------------------------------------

@pytest.mark.parametrize("facing", [0, 2, 4, 6])
def test_a_dragon_aiming_across_the_mazes_edge_matches_the_rom(facing):
    """0x53D10: the distances are 16-bit words, so a hero just past the edge is close by."""
    locked = 0
    for row, column in ((1, 1), (1, 30), (30, 1), (15, 15), (30, 30)):
        head = (row << 5) | column
        for hero_row, hero_column in ((31, column), (1, column), (row, 31), (row, 0), (row, 1), (31, 31), (17, 15)):
            hero = (hero_row << 5) | hero_column
            if hero == head:
                continue
            for nudge in range(-24, 25, 8):
                state = GameState(game_mode=GameMode.NORMAL)
                _hero(state, 0, hero, x=hero_column * 16 - 4 + nudge)
                state.mobs.vpos[hero] = (state.mobs.vpos[hero] + (nudge << 7)) & 0xFF80
                state.mobs.create(head, tile=0x800, hpos=(column * 16) << 7, vpos=native_v(row * 16) << 7,
                                  obj_type=int(MazeObjIds.MONST_DRAGON))
                state.dragon_seg_mob_ids[0] = head
                state.dragon_facing, state.dragon_state = facing, 0
                state.dragon_move_state, state.dragon_anim_ctr = facing << 4, 0     # that hero, that way, near
                machine = _rom(state)
                _call(machine, 0x53D10)
                dragon.dragon_update_fire_lock(state, head)
                ours = bool(state.dragon_state & 8)
                assert bool(machine.r16(0x904890) & 8) == ours, (head, hero, nudge)
                locked += ours
    assert locked



# --- the EEPROM ---------------------------------------------------------------------------

_CONFIG = 0x10E000      # stands in for the block the OS keeps the EEPROM's contents in
_SCRATCH = 0x10E800


def _os_machine(state: GameState):
    machine = _rom(state)
    machine.cpu.mem_write(0x904FFC, _CONFIG.to_bytes(4, "big"))
    return machine


def _os_entry(machine, character: int, rank: int) -> tuple[int, str]:
    """``read_high_score_entry`` (OS 0x1AE)."""
    at = machine.call(0x1AE, character, rank)
    raw = bytes(machine.cpu.mem_read(at, 7))
    return int.from_bytes(raw[:4], "big"), raw[4:].decode("ascii")


def _os_write(machine, character: int, rank: int, value: int, initials: bytes) -> None:
    machine.cpu.mem_write(_SCRATCH, value.to_bytes(4, "big") + initials + b"\0")
    machine.call(0x1B4, character, rank, _SCRATCH)
    assert machine.halted


def test_stored_scores_and_initials_match_the_operating_systems():
    """OS 0x1B4 packs three characters into a word and 0x1AE unpacks them; every byte, in each place."""
    machine = _os_machine(GameState())
    for code in range(256):
        for initials in (bytes((code, 0x42, 0x20)), bytes((0x20, code, 0x39)), bytes((0x5A, 0x41, code))):
            value = code * 0x12345
            _os_write(machine, 1, 0, value, initials)
            stored = eeprom._stored_record(value, initials.decode("latin-1"))
            assert _os_entry(machine, 1, 0) == tuple(stored), initials


def test_a_new_high_score_moves_the_others_down_as_the_operating_system_does():
    state = GameState()
    machine = _os_machine(state)
    score._fill_ladders(state)
    for character, ladder in enumerate(state.high_scores):
        for rank in reversed(range(10)):
            _os_write(machine, character, 0, ladder[rank][0], ladder[rank][1].encode())
    for character, rank in ((0, 0), (1, 4), (2, 9), (3, 7)):
        _os_write(machine, character, rank, 12345, b"NEW")
        score.write_high_score_entry(state, character, rank, 12345, "NEW")
    assert [[_os_entry(machine, character, rank) for rank in range(10)] for character in range(4)] == state.high_scores


@pytest.mark.parametrize("held", [0, 1, 4, 5, 10])
def test_filling_the_high_score_tables_matches_the_rom(held):
    """0x49C24-0x49CB0: from the top if the table is empty, from fifth place if that is blank, or not at all."""
    state = GameState()
    machine = _os_machine(state)
    mine = [(90000 - rank, "ME ") for rank in range(held)] + [(0, "   ")] * (10 - held)
    state.high_scores = [list(mine) for _ in range(4)]
    for character in range(4):
        for value, initials in reversed(mine):
            _os_write(machine, character, 0, value, initials.encode())
    # From 0x49C1E: before it is the reset the settings word asks for, which comes from the EEPROM.
    machine.call(0x49BD0)
    assert machine.halted
    score.highscore_table_init(state)
    assert [[_os_entry(machine, character, rank) for rank in range(10)] for character in range(4)] == state.high_scores


def test_the_stored_maze_rotation_and_game_count_are_checked_as_on_the_rom():
    """0x42FF0-0x43080, with the game count on both sides of 2000 and of the sign.

    Past the pointer table's zero entry, 117, the ROM reads maze data as pointers and keeps the
    number, though no maze has it; gauntpy resets those (``MAZE_NUMBER_MAX``), so the bytes stop there.
    """
    def stop(cpu, _address, _size, _data):
        cpu.emu_stop()

    machine = _rom(GameState())
    machine.cpu.mem_write(0x184, b"\x70\x00\x4e\x75")          # moveq #0,d0; rts: the EEPROM is not busy
    machine.cpu.mem_write(0x24E, b"\x70\x00\x4e\x75")          # and its block, already in RAM here, was read well
    machine.install_slapstic()
    machine.cpu.hook_add(rom_exec.unicorn.UC_HOOK_CODE, stop, begin=0x43086, end=0x43086)
    counts = (0, 1, 1999, 2000, 2001, 0x7FFF, 0x8000, 0xFFFF)
    for byte in range(118):
        games = counts[byte % len(counts)]
        machine.cpu.mem_write(0x904B8E, bytes((byte,) * 4) + games.to_bytes(2, "big") + b"\0\0")
        machine.call(0x42F86)
        state = GameState()
        state.eeprom_storage.write(EepromImage(
            game_settings=0, coin_multiplier=None, high_scores=None, games_played_counter=games,
            rotation=EepromRotation(maze_number=byte, maze_stride=byte, treas_mazerand_num=byte,
                                       treas_mazerand_adder=byte)))
        eeprom.eeprom_load_config(state)
        assert (state.maze_number, state.maze_stride, state.treas_mazerand_num, state.treas_mazerand_adder,
                state.games_played_counter) == (
            machine.r16(0x904010), machine.r16(0x90400E), machine.r16(0x904018), machine.r16(0x904016),
            machine.r16(0x904B86)), (byte, games)


@pytest.mark.parametrize("settings", [0x6090, 0xE090, 0x1000, 0x7ABC])
@pytest.mark.parametrize("pricing", [0, 1, 2])
def test_the_settings_and_scores_loaded_at_boot_match_the_rom(settings, pricing):
    """0x4329E-0x43300: bit 12 asks for the factory word, which is saved without it; the scores come from the OS.

    The save file holds ten places, as gauntpy's did before S-322; the OS has only the first four to give."""
    state = GameState()
    machine = _os_machine(state)
    kept = [[(80000 - 7 * rank - character, "A1 ") for rank in range(10)] for character in range(4)]
    for character, ladder in enumerate(kept):
        for value, initials in reversed(ladder[:4]):
            _os_write(machine, character, 0, value, initials.encode())
    for entry in (0x42DC8, 0x43486, 0x1C0):                         # the hardware, the title and the EEPROM write
        machine.cpu.mem_write(entry, b"\x4e\x75")
    for entry, word in ((0x236, pricing), (0x1A8, settings)):       # move.w #word,d0; rts
        machine.cpu.mem_write(entry, b"\x30\x3c" + word.to_bytes(2, "big") + b"\x4e\x75")
    machine.hook_add(rom_exec.unicorn.UC_HOOK_CODE, lambda cpu, *_: cpu.emu_stop(), begin=0x43300, end=0x43300)
    machine.call(0x4327A)
    assert machine.fault_pc is None
    state.eeprom_storage.write(EepromImage(game_settings=settings, coin_multiplier=pricing, high_scores=kept))
    eeprom.eeprom_load_config(state)
    assert (state.game_settings, state.coin_multiplier) == (machine.r16(0x904A24), machine.r16(0x9049E2))
    for character, ladder in enumerate(state.high_scores):
        stored = [_os_entry(machine, character, rank) for rank in range(10)]
        assert stored == ladder + [(0, "   ")] * 6


# --- shots, corners and the dragon's death ------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
def test_what_a_shot_meets_at_the_mazes_top_and_bottom_matches_the_rom(seed):
    """0x40906 from the rows at either edge, where a probe leaves the table (0x40A84-0x40AA0)."""
    rng = random.Random(seed)
    results = set()
    for _ in range(120):
        state = GameState(game_mode=GameMode.NORMAL)
        shooter = rng.randrange(8)
        shot = shooter + 1
        cell = (rng.choice((0, 0, 1, 1, 30, 31)) << 5) | rng.randrange(32)
        x, v = (cell & 0x1F) * 16 + rng.randrange(-12, 13), native_v((cell >> 5) * 16) + rng.randrange(-15, 16)
        flags = 0x30 if rng.random() < 0.25 else 0
        state.mobs.create(shot, tile=0x1234, hpos=((x << 7) & 0xFF80) | flags, vpos=(v << 7) & 0xFF80,
                          obj_type=0, link_into_chain=False)
        _hero(state, 0, _HERO)
        state.players[0].character = rng.randrange(4)
        for index in range(1, 4):
            state.players[index].character = rng.randrange(4)
        state.shot_direction[shooter] = rng.randrange(8)
        state.shot_owner_mob[shooter] = _HERO + 0x40
        for near in {(cell + step) & 0x3FF for step in (-33, -32, -31, -1, 1, 31, 32, 33)} - {_HERO}:
            if near >= 32 and rng.random() < 0.3:
                marker = rng.random() < 0.5
                state.mobs.create(near, tile=0x8000 if marker else 0x800, hpos=((near & 31) * 16) << 7,
                                  vpos=native_v((near >> 5) * 16) << 7, link_into_chain=False,
                                  obj_type=int(MazeObjIds.WALL_REGULAR if marker else MazeObjIds.MONST_GHOST))
        machine = _rom(state, as_is=True)
        result = _call(machine, 0x40906, cell, shooter)
        assert result == shot_mob_collision(state, cell, shooter), (hex(cell), shooter)
        results.add("off the top" if result >= 0x400 else "wrapped" if result >= 0x3E0 and cell < 0x40 else "other")
    assert results == {"off the top", "wrapped", "other"} or seed, results


def _shot_through_a_diagonal_gap(character: int, direction: int, sideways: int) -> bool:
    """Whether a shot from right beside a gap between two walls touching at their corners gets through."""
    step_x, step_y = {1: (1, -32), 3: (1, 32), 5: (-1, 32), 7: (-1, -32)}[direction]
    state = _open_field()
    state.players[0].character, state.players[0].facing_dir = character, direction
    state.mobs.hpos[_HERO] += sideways << 7
    state.reflect_count[0] = 4                                           # a fresh shot's bounces (0x47BC8)
    for cell in (_HERO + step_x, _HERO + step_y):
        state.mobs.create(cell, tile=0x8000, hpos=((cell & 31) * 16) << 7, vpos=native_v((cell >> 5) * 16) << 7,
                          obj_type=int(MazeObjIds.WALL_REGULAR), link_into_chain=False)
    machine = _rom(state)
    _call(machine, 0x53666, 0)
    players.player_create_shot(state, 0)
    for _ in range(12):
        _call(machine, 0x474F6)
        shots.main_handle_shots(state)
        shot = (state.mobs.picture[1], state.mobs.hpos[1], state.mobs.vpos[1])
        assert tuple(_words(machine, 0x902002, 0x902802, 0x903002)) == shot
        if not shot[0]:
            return False
    return True


@pytest.mark.parametrize("direction", (1, 3, 5, 7))
def test_only_the_warriors_shot_cannot_pass_a_diagonal_gap(direction):
    """0x40A78: at the Warrior's sizes (0x40B98, 0x40BB0) a shot 16 pixels off by the two axes' sum still hits."""
    assert [_shot_through_a_diagonal_gap(character, direction, 0) for character in range(4)] == [
        False, True, True, True]
    assert not any(_shot_through_a_diagonal_gap(0, direction, sideways) for sideways in (-3, -2, -1, 1, 2, 3))


@pytest.mark.parametrize("seed", range(4))
def test_the_thiefs_corner_squeeze_matches_the_rom(seed):
    """0x4E7FC and the thief's arm of 0x4FEB2, over cells that hold heroes, creatures and walls.

    The arm tests the record the thief's step met by the register its caller's caller left (0x4EE30).
    """
    rng = random.Random(100 + seed)
    squeezed = 0
    for _ in range(150):
        state = _open_field()
        current = (rng.randrange(3, 29) << 5) | rng.randrange(3, 29)
        if abs(current - _HERO) < 70:
            continue
        _thief(state, current, rng.choice((0x01, 0x02, 0x81)))
        around = [current + step for step in (-33, -32, -31, -1, 1, 31, 32, 33)]
        state.thief_next_pos = rng.choice(around + [current])
        state.thief_previous_pos = rng.choice((current, state.thief_next_pos))
        state.thief_victim_pos = rng.choice(around + [current, _HERO])
        for near in around + [cell + step for cell in around[1::2] for step in (-32, 1)]:
            if not state.mobs.picture[near] and rng.random() < 0.5:
                kind = rng.choice((MazeObjIds.WALL_REGULAR, MazeObjIds.MONST_GHOST, MazeObjIds.MONST_DRAGON, 0))
                state.mobs.create(near, tile=0x8000 if kind == MazeObjIds.WALL_REGULAR else 0x800,
                                  hpos=(((near & 31) * 16) << 7) | (rng.choice((0x0C, 0x0D, 0x0E)) if not kind else 1),
                                  vpos=native_v((near >> 5) * 16) << 7, obj_type=int(kind))
        met = rng.choice(around)
        kind = state.mobs.obj_type(met)
        machine = _rom(state, as_is=True)
        machine.cpu.reg_write(rom_exec.registers.UC_M68K_REG_D4, met)
        result = _call(machine, 0x4E7FC, met, kind)
        assert result == thief.thief_test_move_tile(state, met, kind)
        _same_thief(machine, state)
        _same_board(machine, state)
        squeezed += result == -2
    assert squeezed, "no squeeze went through"


@pytest.mark.parametrize("progress", [0, 1, 2])
@pytest.mark.parametrize("trick", [9, 3])
def test_killing_the_dragon_under_the_dont_get_hit_trick_matches_the_rom(trick, progress):
    """0x54420-0x54444: a hero already hit (1) is out of it; any other wins it."""
    state = _open_field()
    head = 0x210
    state.mobs.create(head, tile=0x800, hpos=((head & 31) * 16) << 7, vpos=native_v((head >> 5) * 16) << 7,
                      obj_type=int(MazeObjIds.MONST_DRAGON))
    state.dragon_seg_mob_ids[0] = head
    state.dragon_hits, state.dragon_state = 8, 0                    # one more kills it
    state.dragon_path_num, state.dragon_anim_ctr = 0, 1 << 3        # a step of its walk that shows the head
    state.secret_trick_id = trick
    state.secret_tricks_flags[0] = progress
    machine = _rom(state)
    machine.w8(0x904872, progress)
    _call(machine, 0x54112, 0x400 | head, 0)
    dragon.dragon_shot_hit(state, 0x400 | head, 0)
    assert state.dragon_seg_mob_ids[0] == machine.r16(0x904894) == 0, "the dragon is still alive"
    assert machine.r8(0x904872) == state.secret_tricks_flags[0]
    assert machine.r16(0x90486E) == state.secret_need_hint
    _same_board(machine, state)


# --- the thief standing still, the forcefield table and the high-score reset --------------

@pytest.mark.parametrize("mode", [0x01, 0x81])
@pytest.mark.parametrize("counter", [0, 5, 14, 27, 0x7FFF, 0xFFFF])
def test_a_thief_that_fights_while_standing_still_matches_the_rom(counter, mode):
    """0x4ED0A-0x4ED4C with direction 8: the fight table's index runs on into the idle pictures."""
    state = _open_field()
    _thief(state, 0x18C, mode)
    state.thief_path_direction = 8                            # no way on is known, nor was one before
    state.thief_speed = 2
    state.thief_collision_direction_code = 3
    state.thief_anim_counter = counter
    machine = _rom(state)
    _call(machine, 0x4E8DC)
    thief.main_thief_anim(state)
    assert machine.r16(0x904B9C) == state.thief_direction == 8
    assert machine.r16(0x904BBC) == state.thief_anim_counter
    _same_thief(machine, state)
    _same_board(machine, state)


@pytest.mark.parametrize("across,down", [(2, 2), (2, 3), (4, 2), (7, 5)])
def test_a_field_of_forcefield_hubs_matches_the_rom(across, down):
    """0x53398: the search for hubs stops once 62 beams are found (0x533D2)."""
    state = GameState(game_mode=GameMode.NORMAL)
    for row in range(1, 32, down):
        for column in range(0, 32, across):
            state.mobs.create((row << 5) | column, tile=0x800, hpos=(column * 16) << 7,
                              vpos=native_v(row * 16) << 7, obj_type=int(MazeObjIds.FORCEFIELDHUB))
    machine = _rom(state)
    machine.call(0x53398, count=5_000_000)
    assert machine.halted
    maze_objects.forcefield_segments_setup(state)
    table = list(machine.read_words(0x910780, 64))
    assert table[:table.index(0)] == state.forcefield_segment_table
    assert len(state.forcefield_segment_table) >= 62
    links = machine.read_words(_TABLES[4], 1024)
    assert [slot for slot in range(32, 1024) if links[slot] != state.mobs.state_link[slot] & 0xFFFF] == []


@pytest.mark.parametrize("asked", [False, True])
def test_the_high_score_reset_the_settings_ask_for_matches_the_rom(asked):
    """0x49BEE-0x49CD4: bit 15 blanks every table's top score, refills them all, and is cleared at once."""
    state = GameState()
    machine = _os_machine(state)
    state.eeprom_storage.write(EepromImage(state.game_settings))
    state.game_settings = 0x6090 | (0x8000 if asked else 0)
    written = []
    # The settings word itself lives in the EEPROM, which is not here: 0x1A8 reads it, 0x1C0 writes it.
    machine.cpu.mem_write(0x1A8, b"\x30\x3c" + state.game_settings.to_bytes(2, "big") + b"\x4e\x75")
    machine.cpu.mem_write(0x1C0, b"\x4e\x75")
    machine.hook_add(
        rom_exec.unicorn.UC_HOOK_CODE,
        lambda cpu, *_: written.append(machine.r32(cpu.reg_read(rom_exec.registers.UC_M68K_REG_A7) + 8)),
        begin=0x1C0, end=0x1C0)
    mine = [(90000 - rank, "ME ") for rank in range(10)]
    state.high_scores = [list(mine) for _ in range(4)]
    for character in range(4):
        for value, initials in reversed(mine):
            _os_write(machine, character, 0, value, initials.encode())
    machine.call(0x49BD0)
    assert machine.halted
    score.highscore_table_init(state)
    assert [[_os_entry(machine, character, rank) for rank in range(10)] for character in range(4)] == state.high_scores
    assert machine.r16(0x904A24) == state.game_settings == 0x6090
    assert written == ([0x6090] if asked else []) and state.eeprom_write_timer == (1 if asked else 0)


@pytest.mark.parametrize("pursuit", [-1, 2])
@pytest.mark.parametrize("shot", [False, True])
def test_a_dodge_that_has_not_yet_moved_is_left_alone_as_on_the_rom(shot, pursuit):
    """0x4E9AC: until its first step is taken, a dodge outlives the shot that began it."""
    state = _open_field()
    _thief(state, 0x18C, 0x09)
    state.thief_next_pos, state.thief_speed = 0x18D, 2
    state.thief_pursuit_player, state.thief_pursuit_direction = 0, pursuit
    if shot:
        state.mobs.create(1, tile=0x1234, hpos=0x4000, vpos=0x4000, obj_type=0, link_into_chain=False)
    machine = _rom(state, as_is=True)
    _call(machine, 0x4E8DC)
    thief.main_thief_anim(state)
    assert bool(state.thief_mode & thief.THIEF_DODGE) == (pursuit < 0 or shot)
    _same_thief(machine, state)
    _same_board(machine, state)


def test_characters_written_off_the_screens_edge_reach_the_thiefs_routes_as_on_the_rom():
    """OS 0x3586 writes any alpha word; from column 42 on they hold the thief's routes and the transporters'."""
    state = GameState()
    machine = _rom(state)
    rng = random.Random(8)
    for index in range(28 * 64):
        word = rng.randrange(0x10000)
        machine.call(0x3586, index, word)
        write_alpha_word(state, index, word)
    assert machine.halted
    assert list(machine.read_words(0x905000, 28 * 64)) == list(state.alpha_ram[:28 * 64])
    for row in range(24):
        for at in range(row * 0x80, row * 0x80 + 44):
            assert machine.r8(0x905054 + at) == state.path_direction_grid[at], hex(at)
    routes = len(state.tport_route_forward)
    assert list(machine.read_words(0x905C54, 22)) == state.tport_route_forward[:22]
    assert list(machine.read_words(0x905CD4, routes - 22)) == state.tport_route_forward[22:]
    assert list(machine.read_words(0x905D54, 22)) == state.tport_route_reverse[:22]
    assert list(machine.read_words(0x905DD4, routes - 22)) == state.tport_route_reverse[22:]


@pytest.mark.parametrize("kind", [MazeObjIds.WALL_REGULAR, MazeObjIds.WALL_DESTRUCTABLE, MazeObjIds.WALL_TRAPCYC1,
                                  MazeObjIds.WALL_TRAPCYC3, MazeObjIds.WALL_SECRET])
@pytest.mark.parametrize("all_walls,trap_walls", [(True, False), (False, True), (True, True)])
def test_walls_a_level_hides_are_not_drawn_as_on_the_rom(all_walls, trap_walls, kind):
    """0x5EAB8 and, for the cycling walls, 0x5F024 leave the playfield alone when the level's flags hide the wall."""
    state = GameState(game_mode=GameMode.NORMAL, levelnum_current=9, mazenum_current=20)
    reset_and_load_level(state, 9, 20)
    state.level_flags_2 = (state.level_flags_2 & 0x7F) | (0x80 if all_walls else 0)
    state.level_flags = (state.level_flags & 0x7F) | (0x80 if trap_walls else 0)
    hidden = all_walls or (trap_walls and MazeObjIds.WALL_TRAPCYC1 <= kind <= MazeObjIds.WALL_TRAPCYC3)
    slot = next(cell for cell in range(0x84, 0x3E0) if state.mobs.picture[cell] == 0)
    state.mobs.create(slot, tile=0x8000, hpos=((slot & 0x1F) * 16) << 7, vpos=native_v((slot >> 5) * 16) << 7,
                      obj_type=int(kind), link_into_chain=False)
    machine = _rom(state)
    before = list(state.playfield_ram)
    cyclic = MazeObjIds.WALL_TRAPCYC1 <= kind <= MazeObjIds.WALL_TRAPCYC3
    for entry in (0x5EAB8, 0x5F024) if cyclic else (0x5EAB8,):
        if entry == 0x5F024 and not hidden:
            continue
        machine.cpu.reg_write(rom_exec.registers.UC_M68K_REG_D0, slot >> 5)
        machine.cpu.reg_write(rom_exec.registers.UC_M68K_REG_D1, slot & 0x1F)
        machine.call(entry)
        assert machine.halted
        if entry == 0x5EAB8:
            maze.pf_stamp_update(state, slot, maze._descriptor_for_cell(state, slot, int(kind)))
        else:
            maze.wall_place_playfield_update(state, slot, int(kind))
        _same_board(machine, state)
        assert (state.playfield_ram == before) == hidden


# --- states tools/state_fuzz.py reached ---------------------------------------------------

@pytest.mark.parametrize("beams", range(16))
def test_a_hub_is_drawn_for_its_beams_as_on_the_rom(beams):
    """0x5E8FA-0x5E91C. No maze has a hub with no beam (0) or with four (15)."""
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=6)
    state.mobs.create(0x2A8, tile=0x8000, hpos=0, vpos=0, obj_type=int(MazeObjIds.FORCEFIELDHUB), state=beams,
                      link_into_chain=False)
    machine = _rom(state, as_is=True)
    _call(machine, 0x5F598, 0x2A8, int(MazeObjIds.FORCEFIELDHUB))
    maze.refresh_tile_visual(state, 0x2A8, int(MazeObjIds.FORCEFIELDHUB))
    _same_board(machine, state)


def test_a_placed_hero_is_out_of_any_transport_as_on_the_rom():
    """0x48ECE."""
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=6)
    state.players[0].status, state.players[0].health = PlayerStatus.ALIVEHERE, 500
    state.player_tport_phase[:] = [0x2C, 0x11, -1, -1]
    machine = _rom(state, as_is=True)
    machine.w16(0x9049E0, state.maze_player_start_slot)
    _call(machine, 0x48BEC, 0)
    player_lifecycle.player_start_inner(state, 0)
    assert [phase & 0xFFFF for phase in state.player_tport_phase] == list(machine.read_words(0x904BCE, 4))
    assert state.player_tport_phase[:2] == [-1, 0x11]


@pytest.mark.parametrize("slot, address", [(0x19, 0x904BCE), (0x1C, 0x904BD4), (0x1D, 0x904BD6)])
def test_the_transport_effects_picture_alone_runs_its_count_as_on_the_rom(slot, address):
    """0x471C6 and 0x472D4 test the effect's picture, not the count, which is -1 when idle."""
    state = _open_field()
    state.player_tport_phase[:] = [-1] * 4
    state.tport_frame_counter = -1
    state.mobs.create(slot, tile=0x1DE1, hpos=0x5001, vpos=0x8012, obj_type=0)
    machine = _rom(state, as_is=True)
    for _ in range(3):
        _call(machine, 0x4715E)
        score.main_score_update(state)
        ours = [*state.player_tport_phase, state.tport_frame_counter]
        assert [count & 0xFFFF for count in ours] == list(machine.read_words(0x904BCE, 5))
        assert machine.r16(address) != 0xFFFF
        assert state.mobs.picture[slot] == machine.picture(slot)


@pytest.mark.parametrize("multiplier", [1, 2, 8, 9, 10, 15])
def test_a_multiplier_is_drawn_as_one_character_as_on_the_rom(multiplier):
    """0x45A14-0x45A20 adds it to "0". A party's cap is 8 (0x51A46), so no game goes past "9"."""
    state = _open_field()
    state.players[0].bonusmult = multiplier
    machine = _rom(state)
    _call(machine, 0x459A2, 0)
    score.draw_player_health(state, 0)
    cells = 8 * 64 + 31
    assert machine.read_words(0x905000 + 2 * cells, 2) == tuple(state.alpha_ram[cells:cells + 2])


@pytest.mark.parametrize("counter", [0, 3, 4, 0x7FFF, 0x8000, 0xFFFF])
def test_the_walk_counters_test_before_a_throw_is_signed_as_on_the_rom(counter):
    """0x47BB8: a hero in a fight's first pictures holds Fire without arming a throw."""
    state = _open_field()
    state.players[0].anim_counter = counter
    state.player_shooting[0] = -1
    state.player_input_raw[0] = 0xFFFD                                   # Fire held
    machine = _rom(state)
    machine.w16(0x9049B4, 0xFFFF)
    _call(machine, 0x474F6)
    shots.main_handle_shots(state)
    assert (machine.r16(0x9048BE), machine.r16(0x9049BC), machine.r16(0x9049B4)) == (
        state.reflect_count[0], state.players[0].anim_counter & 0xFFFF, state.player_shooting[0] & 0xFFFF)


# --- states tools/routine_fuzz.py reached -------------------------------------------------

def _words(machine, *addresses: int) -> list[int]:
    return [machine.r16(address) for address in addresses]


@pytest.mark.parametrize("shooter", range(4, 12))
def test_a_monsters_shot_at_the_dragons_head_matches_the_rom(shooter):
    """0x40A50-0x40A66 takes the box's size by hero, so a monster's shot reads past the four heroes."""
    rng, sizes = random.Random(shooter), set()
    for _ in range(60):
        state = _open_field()
        cell = 0x210
        x, y = (cell & 31) * 16 - 4, native_v((cell >> 5) * 16)
        state.mobs.create(cell, tile=0x800, hpos=x << 7, vpos=y << 7, obj_type=int(MazeObjIds.MONST_DRAGON))
        state.dragon_seg_mob_ids[0], state.dragon_facing = cell, rng.choice((0, 2, 4, 6))
        state.dragon_head_hpos, state.dragon_head_vpos = x + rng.randint(-8, 8) << 7, y + rng.randint(-8, 8) << 7
        state.mobs.create(shooter + 1, tile=0x1234, hpos=x + rng.randint(-6, 6) << 7 | 1,
                          vpos=y + rng.randint(-6, 6) << 7 | 9, obj_type=0)
        state.shot_owner_mob[shooter] = _HERO + 0x40
        state.player_joystick[:] = [rng.choice((0, 1, 2, 0x40, 0xF0, 0xFFF0)) for _ in range(4)]
        state.lobber_shot_vec_h[:] = [rng.choice((0, 3, 0x80, 0x140, 0xFF40)) for _ in range(4)]
        machine = _rom(state, as_is=True)
        for index in range(4):
            machine.w16(0x9048F0 + 2 * index, state.player_joystick[index])
            machine.w16(0x9048F8 + 2 * index, state.lobber_shot_vec_h[index])
            machine.w16(0x9048E8 + 2 * index, int(state.players[index].character))
        machine.w16(0x904882, state.dragon_head_hpos & 0xFFFF)
        machine.w16(0x904884, state.dragon_head_vpos & 0xFFFF)
        machine.w16(0x90488E, state.dragon_facing)
        result = _call(machine, 0x40906, cell, shooter)
        assert result == shot_mob_collision(state, cell, shooter)
        assert _words(machine, 0x904024, 0x904026) == [state.collision_dist_H & 0xFFFF, state.collision_dist_V & 0xFFFF]
        sizes.add(result)
    assert sizes >= {cell, cell | 0x800}, "both a hit on the body and one on the head"


@pytest.mark.parametrize("health", [0, 1, 500])
@pytest.mark.parametrize("status", list(PlayerStatus))
def test_whom_a_thief_goes_after_matches_the_rom(status, health):
    """0x4E018-0x4E03C: any status but 0 will do, so a hero on the way out is a target too."""
    state = _open_field()
    _hero(state, 1, _HERO + 5)
    state.players[0].keysnum = 1
    state.players[1].status, state.players[1].health, state.players[1].potionsnum = status, health, 9
    machine = _rom(state)
    machine.w16(0x9048CA, state.players[1].mob_slot)
    _call(machine, 0x4DFF6)
    thief.thief_target_calc(state)
    assert machine.r16(0x904B9A) == state.thief_victim & 0xFFFF == (1 if status and health else 0)


@pytest.mark.parametrize("channel", [-1, 0, 1, 2, 3])
def test_a_poof_with_no_effect_free_matches_the_rom(channel):
    """0x47C4E: it takes the channel's effect. A thief with no victim passes -1: slot 0x0C, and the byte before the
    counters."""
    state = _open_field()
    for slot in range(0x0D, 0x11):
        state.mobs.create(slot, tile=0xEFC, hpos=0x5001, vpos=0x8012, obj_type=0)
    state.mob_effect_anim_counter[:] = [3, 4, 5, 6]
    machine = _rom(state, as_is=True)
    machine.cpu.mem_write(0x90497C, bytes(state.mob_effect_anim_counter))
    _call(machine, 0x47C0E, _HERO, channel)
    shot_effects.tport_cycle_start(state, _HERO, channel)
    assert state.mobs.picture[0x0D + channel] == 0x924
    assert [machine.r8(0x90497C + index) for index in range(4)] == state.mob_effect_anim_counter
    assert machine.r16(0x904942 + 2 * 28) == state.mobs.depth_key[0x1D]
    _same_board(machine, state)


def test_a_coin_leaves_the_multiplier_alone_as_on_the_rom():
    """0x488CA-0x489B6 has no write to it: the hero's death had already put it back to 1."""
    state = _open_field()
    state.players[0].bonusmult, state.players[0].health = 3, 0
    machine = _rom(state)
    _call(machine, 0x488CA, 0)
    session.player_coindrop(state, 0)
    assert machine.r16(0x90490E) == state.players[0].bonusmult == 3


@pytest.mark.parametrize("counter", [0xFFFF, 0, 1, 0x30])
@pytest.mark.parametrize("dragon_state", [0, 1, 2, 3])
def test_walking_by_a_dragon_both_waking_and_stunned_matches_the_rom(dragon_state, counter):
    """0x54AAA-0x54ADA: a dragon that is still waking goes on to the test for a stunned one."""
    state = _open_field()
    head = _HERO + 3
    state.mobs.create(head, tile=0x800, hpos=((head & 31) * 16) << 7, vpos=native_v((head >> 5) * 16) << 7,
                      obj_type=int(MazeObjIds.MONST_DRAGON))
    state.dragon_seg_mob_ids[0] = head
    state.dragon_state, state.dragon_anim_ctr = dragon_state, counter - 0x10000 if counter > 0x7FFF else counter
    machine = _rom(state)
    machine.w16(0x904890, dragon_state)
    machine.w16(0x904892, counter)
    machine.w16(0x904894, head)
    _call(machine, 0x549EA, 0, _HERO)
    shot_damage.dragon_player_proximity(state, _HERO)
    assert machine.r16(0x904890) == state.dragon_state
    assert machine.r16(0x904892) == state.dragon_anim_ctr & 0xFFFF


@pytest.mark.parametrize("timer", [1, 0xA13, 0xA14, 0x7FFF, 0x8000, 0xFFFF])
def test_when_fire_ends_the_initials_matches_the_rom(timer):
    """0x49FAA is a signed test."""
    state = _open_field()
    player = state.players[0]
    player.status, player.state_timer, player.highscore_rank = PlayerStatus.INITIALS, timer, 0
    state.debounce_shift_fire[0] = 0x0C                                  # let go, then held for two frames
    machine = _rom(state)
    machine.w16(0x905F60, 0x0C)
    machine.w16(0x904A26, timer)
    machine.cpu.mem_write(0x904A3A, bytes((0, *player.initials)))
    _call(machine, 0x49DE6, 0)
    player_names.player_death_sequence(state, 0)
    assert (machine.r16(0x904A26), machine.r8(0x904A3A)) == (player.state_timer & 0xFFFF, player.initials_cursor)


_BAG = _HERO + 2


def _score(machine, index: int = 0) -> int:
    return int.from_bytes(machine.cpu.mem_read(0x904990 + 4 * index, 4), "big")


@pytest.mark.parametrize("carried,worth", [
    (0x7D30, 500),                                          # killed before it stole
    (int(MazeObjIds.POT_INVULN), 0), (int(MazeObjIds.KEY), 0),
    ((3 * 500 << 6) | int(MazeObjIds.TREASURE_BAG), 1500),
])
def test_killing_a_thief_changes_what_every_bag_on_the_level_pays(carried, worth):
    """S-319: 0x4F628 stores the upper bits of whatever it carried, in the one word every bag is paid from."""
    state = _open_field()
    _thief(state, 0x18C)
    state.thief_item_carried = carried
    state.special_bonus_score = 2000                        # a dragon's bag, still on the floor
    maze.maze_place_object(state, _BAG, int(MazeObjIds.TREASURE_BAG), 1)
    machine = _rom(state)
    machine.w16(0x904B56, 2000)
    machine.cpu.mem_write(0x904BB4, carried.to_bytes(4, "big"))
    machine.call(0x4F5C8, 0, 0)
    thief.thief_remove_and_drop_loot(state, 0, 0)
    assert machine.r16(0x904B56) == state.special_bonus_score == worth
    before = _score(machine)
    assert before == state.players[0].score
    _call(machine, 0x511AC, _BAG, 0)
    player_items.player_tile_interact(state, _BAG, 0)
    assert _score(machine) - before == state.players[0].score - before == worth


@pytest.mark.parametrize("carried,worth", [
    (0x7D30, 100), (int(MazeObjIds.POT_INVULN), 0), (int(MazeObjIds.KEY), 0),
    ((3 * 500 << 6) | int(MazeObjIds.TREASURE_BAG), 1500),
])
def test_escaped_loot_sets_what_the_next_levels_bags_pay(carried, worth):
    """S-319: 0x44166 stores 100, and 0x44192 then the upper bits of any loot the thief got away with."""
    state = _open_field()
    state.levelnum_current, state.mazenum_current, state.level_next_potion = 7, 20, 2
    state.thief_item_nextlevel, state.special_bonus_score = carried, 2000
    machine = _rom(state)
    for address, value in ((0x904B56, 2000), (0x904000, 20), (0x904004, 7), (0x904B7E, 2)):
        machine.w16(address, value)
    machine.cpu.mem_write(0x904BAC, carried.to_bytes(4, "big"))
    machine.call(0x43F68, 0, count=5_000_000)
    assert machine.halted
    maze.maze_addrandompickups(state, False)
    assert machine.r16(0x904B56) == state.special_bonus_score == worth


@pytest.mark.parametrize("value,shown", [
    (0, 500), (100, 500), (500, 500), (1000, 1000), (1500, 1000), (2000, 2000), (2500, 2000), (4000, 4000)])
def test_a_bags_popup_is_not_always_what_it_pays(value, shown):
    """S-319: 0x519A2-0x519B0 picks popup value/1000 + 1, and popup 1 reads 500; an ordinary bag pays 100."""
    pictures = {500: 0x1DB4, 1000: 0x1DB7, 2000: 0x1DBA, 4000: 0x1DC0}
    state = _open_field()
    state.special_bonus_score = value
    maze.maze_place_object(state, _BAG, int(MazeObjIds.TREASURE_BAG), 1)
    machine = _rom(state)
    machine.w16(0x904B56, value)
    _call(machine, 0x511AC, _BAG, 0)
    player_items.player_tile_interact(state, _BAG, 0)
    assert _score(machine) == state.players[0].score == value
    assert machine.picture(0x11) == state.mobs.picture[0x11] == pictures[shown]


def test_dying_and_joining_leave_dizziness_a_throw_and_a_blow_for_the_next_hero():
    """S-318, S-319: neither player_resetcounters (0x43360) nor player_start_inner (0x48BEC) touches these."""
    left = {0x905F48: 900, 0x9049AC: 5, 0x9049B4: 0xFFFF, 0x9049BC: 2, 0x904AFA: 11}
    state = _open_field()
    state.ptr_maze_data = bytes(64)                         # a level is loaded, or gauntpy lets nobody in
    state.dizzy_timer[1], state.player_fighting_dir[1], state.player_shooting[1] = 900, 5, -1
    state.players[1].anim_counter, state.hurt_speech_timer[1], state.players[1].stundelay = 2, 11, 30
    machine = _rom(state)
    for address, value in left.items():
        machine.w16(address + 2, value)
    machine.w16(0x904A54 + 2, 30)
    machine.call(0x43360, 1)
    player_lifecycle.player_resetcounters(state, 1)
    assert machine.r16(0x904A54 + 2) == state.players[1].stundelay == 0, "a stun does end with the hero"
    started = _call(machine, 0x48BEC, 1)
    assert started == player_lifecycle.player_start_inner(state, 1) == -1
    assert machine.player_slot(1) == state.players[1].mob_slot != 0
    assert {address: machine.r16(address + 2) for address in left} == left
    assert (state.dizzy_timer[1], state.player_fighting_dir[1], state.player_shooting[1],
            state.players[1].anim_counter, state.hurt_speech_timer[1]) == (900, 5, -1, 2, 11)
