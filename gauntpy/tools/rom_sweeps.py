"""Sweep every object type through gauntpy and the ROM (tools/rom_exec.py).

    python tools/rom_sweeps.py walk    # walk a hero into each type, in four directions
    python tools/rom_sweeps.py scan    # run the transporter arrival scan on each type
    python tools/rom_sweeps.py shots   # resolve_shot_hit on each type, shooter and power
    python tools/rom_sweeps.py exits   # player_exit_sequence on real levels, tricks and parties
    python tools/rom_sweeps.py routes  # tport_route_connect and its if-empty form
    python tools/rom_sweeps.py reflect # shot_reflect_calc, every approach and corner (minutes)
    python tools/rom_sweeps.py landings # transports that land on an exit, by pad and by corner
    python tools/rom_sweeps.py pushes  # a movable wall pushed into an exit or a transporter
    python tools/rom_sweeps.py camera  # main_scroll_playfield on parties across the seams
    python tools/rom_sweeps.py marches # the four ray marches among close neighbours
    python tools/rom_sweeps.py floors  # hits worth more than a hero's health, and the damage sample
    python tools/rom_sweeps.py dragonaim # the dragon's choice of hero and facing, head below the edge too

``walk`` steps one continuous ROM run against gauntpy's movement and occupied-cell tail,
comparing the result word, position, keys, the fight latch and how often
player_tile_interact runs. It does main_move_players' 0x4AA12 and 0x4AA36-0x4AA3E around
each ROM call, which is what ends a fight when a swing misses.
``scan`` forces each type to overlap a landed hero and reports records that survive or
an instruction limit, which would be a hang.
``landings`` transports a hero onto an exit in real levels: from a pad whose partner has an
exit beside it, with the stick toward the exit and centred, and with Transportability through
every wall corner that has an exit diagonally beyond it. It compares where the hero ends, its
status, the landing cell's picture and the random seed after ``tport_player_move`` (0x50662).
``camera`` runs ``main_scroll_playfield`` (0x46CAA) for a few frames on random parties of one to four
heroes, gathered by a seam, spread wide or caught in a transport, in mazes that wrap either way or not,
and compares the scroll word after each frame.
``marches`` calls each of the four ray marches a monster's move probes with (0x5E10C, 0x5E1D8,
0x5E2A2, 0x5E35E) for a creature among neighbours that each stand anywhere in their own cells, half
the time by a maze edge or the column seam, and compares the cell it blocks on with gauntpy's
``_ray_march``. Neighbours that close reach the far-side arms, where a record in the cell ahead
stands past the probe (0x5E19A, 0x5E20E-0x5E272, 0x5E330, 0x5E380).
``floors`` charges a hero with little health left: standing in a lit forcefield of a real level
(``main_move_players``, 0x4A53A), touched by each kind of monster at each strength
(``monster_playerhit``, 0x495A6), and through ``player_damage_sample_update`` (0x50E34) with
random sample words, a large pending charge among them. It compares health and the damage words.
``dragonaim`` runs ``dragon_choose_move_direction`` (0x53E4A) for a head anywhere, half the time on the
bottom row with its V word just under 0, among one to four heroes, and compares the move state,
facing, turn counter and dragon state.
``pushes`` walks a hero into a movable wall with an exit or transporter beyond it, in each
direction and under trick 10 ("push a wall into the exit"), as ``walk`` does, and also compares
the two cells' pictures and ``secret_player`` at every step.

``walk`` skips PLAYERSTART: a real one is a hero or the thief, and those need more than a
placed record (tests/test_rom_execution.py has the thief). It stops once a hero starts to
transport or leaves through an exit, because main_move_players stops moving them too. Comparing
RNG seeds needs a real level, since a fixture has no neighbours for floor restamps to draw for,
so ``shots`` and ``exits`` load one.

A difference is a lead, not a verdict: fixtures here are not real maze states, and a fault
usually means RAM the snapshot lacks. Hand-traced conclusions live in doc/04 §7.2.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import copy
from pathlib import Path
import random
import sys

_TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(_TOOLS), str(_TOOLS.parent / "src")]

import rom_exec  # noqa: E402
from jobs import default_jobs  # noqa: E402
from gauntpy.game.constants import GameMode, MazeObjIds, PlayerStatus  # noqa: E402
from gauntpy.game.coords import native_v  # noqa: E402
from gauntpy.game.maze import maze_place_object, reset_and_load_level, set_cell_descriptor  # noqa: E402
from gauntpy.game.state import GameState  # noqa: E402
from gauntpy.game.subsystems import input as gin  # noqa: E402
from gauntpy.game.subsystems import player_items  # noqa: E402
from gauntpy.game.subsystems import player_movement as pm  # noqa: E402
from gauntpy.game.subsystems import thief  # noqa: E402
from gauntpy.game.subsystems.level_transitions import player_exit_sequence  # noqa: E402
from gauntpy.game.subsystems.player_lifecycle import player_start_inner  # noqa: E402
from gauntpy.game.subsystems.shot_collision import shot_reflect_calc  # noqa: E402
from gauntpy.game.subsystems.shots import resolve_shot_hit  # noqa: E402
from gauntpy.game.subsystems.shot_state import _shot_slot  # noqa: E402
from gauntpy.game.subsystems.player_transport import scan_move_path_interactions  # noqa: E402
from gauntpy.game.subsystems import player_transport  # noqa: E402
from gauntpy.game.subsystems.camera import main_scroll_playfield, scroll_to_slot  # noqa: E402
from gauntpy.game.subsystems import maze_objects, monster_contact, monster_movement, player_lifecycle  # noqa: E402
from gauntpy.game.subsystems.players import main_move_players  # noqa: E402
from gauntpy.game.subsystems import dragon  # noqa: E402
from gauntpy.game.constants import MONSTER_TYPES  # noqa: E402
from unicorn import m68k_const as registers  # noqa: E402

_JOBS = default_jobs()

_NEIGHBOUR = {
    gin.JOY_RIGHT: (10 << 5) | 10, gin.JOY_LEFT: (10 << 5) | 8,
    gin.JOY_UP: (9 << 5) | 9, gin.JOY_DOWN: (11 << 5) | 9,
}


def _name(obj_type: int) -> str:
    try:
        return MazeObjIds(obj_type).name
    except ValueError:
        return hex(obj_type)


def _state_with_hero(slot: int, *, keys: int = 0, powers: int = 0) -> GameState:
    state = GameState(game_mode=GameMode.NORMAL)
    player = state.players[0]
    player.status = PlayerStatus.ALIVE_HERE
    player.mob_slot = slot
    player.health = 500
    player.keysnum = keys
    player.powers = powers
    player.coin_count = 1
    state.level_players_active = 1
    state.level_flags_4 |= 0x80
    state.movement_type = 2
    state.mobs.create(
        slot, tile=0x1E0D, hpos=((((slot & 0x1F) * 16 - 4) << 7) | 0x0C) & 0xFFFF,
        vpos=native_v((slot >> 5) * 16) << 7,
        obj_type=int(MazeObjIds.PLAYERSTART), state=0,
    )
    state.player_tile_or_tport_dest[0] = slot
    return state


def _walk(obj_type: int, keys: int, delta: int, steps: int = 24, beyond_type: int | None = None,
          trick: int = 0, health: int = 500, potions: int = 0, progress: int = 0, players: int = 1,
          maze: int = 0, picture: int | None = None, fake: bool = False, eaten: int = 0, powers: int = 0,
          beside: tuple[int, ...] = (), hero: int = (10 << 5) | 9):
    """Walk the hero into one object, and compare each step; the keywords set up the pickup cases."""
    state = _state_with_hero(hero, keys=keys, powers=powers)
    state.secret_trick_id = trick
    player = state.players[0]
    player.health = health
    player.potionsnum = potions
    state.secret_tricks_flags[0] = progress
    state.level_players_active = players
    state.mazenum_current = maze
    state.player_eatcount[0] = eaten
    row_step, column_step = {gin.JOY_RIGHT: (0, 1), gin.JOY_LEFT: (0, -1), gin.JOY_UP: (-1, 0),
                             gin.JOY_DOWN: (1, 0)}[delta]
    target = _step(hero, row_step, column_step)
    maze_place_object(state, target, obj_type, 1)
    if not state.mobs.picture[target]:
        return None
    if picture is not None:
        state.mobs.picture[target] = picture
    for cell in beside:
        # A ghost near the pushed wall's path, which the ray march measures against (0x5E192 etc.).
        maze_place_object(state, cell & 0x3FF, int(MazeObjIds.MONST_GHOST), 1)
    if fake:
        state.mobs.hpos[target] |= 0x10         # hpos bit 4 marks a fake exit (0x513E4)
    extra = (health, potions, progress, players, maze, picture, fake, eaten, powers) != (
        500, 0, 0, 1, 0, None, False, 0, 0)
    beyond = None
    if beyond_type is not None:
        # The cell past the target, the same way: what a pushed wall runs into.
        beyond = _step(target, row_step, column_step)
        maze_place_object(state, beyond, beyond_type, 1)
    if obj_type == int(MazeObjIds.HIDDENPOT) and picture is None:
        state.mobs.picture[target] = 0xA728       # 0x4C86A indexes a table by the picture
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()                    # an exit reads the maze table, 0x52EF2
    if beyond is not None:
        machine.w8(0x904063, state.secret_player & 0xFF)        # secret_player: no winner yet
    if extra:
        # What the machine's state copy leaves out: the maze number, progress, potions, food eaten.
        machine.w16(0x904000, maze)
        machine.w8(0x904872, progress & 0xFF)
        machine.w8(0x904055, potions & 0xFF)
        machine.w8(0x904AF6, eaten & 0xFF)
    rom_calls = machine.count_calls(0x511AC)
    our_calls = [0]
    original = player_items.player_tile_interact

    def counted(*args):
        our_calls[0] += 1
        return original(*args)

    player_items.player_tile_interact = counted
    try:
        for step in range(steps):
            machine.w16(0x904A0E, 0)
            result = rom_exec.player_try_move(machine, state, 0, delta)
            if not machine.halted:
                return f"ROM stopped at step {step}, fault {machine.fault_pc}"
            if not machine.r16(0x904A0E):
                machine.w16(0x9049AC, 0)
            slot = machine.player_slot(0)
            rom = (result, slot, machine.hpos(slot) & ~0xF, machine.vpos(slot),
                   machine.keys(0), rom_calls[0], bool(machine.r16(0x9049AC)))
            if beyond is not None:
                rom += (machine.picture(target), machine.picture(beyond), machine.r8(0x904063))
            if extra:
                rom += (int.from_bytes(bytes(machine.cpu.mem_read(0x904980, 4)), "big", signed=True),
                        machine.r8(0x904055), machine.r8(0x904872), machine.r8(0x904AF6), machine.r16(0x904BFC))
            state.movement_type = 2
            # corner_squeeze_geometry reads the stick itself (0x4FEE8), as rom_exec sets it for the ROM.
            state.player_input_raw[0] = 0xFFFF & ~delta
            origin = (player.mob_slot, state.mobs.hpos[player.mob_slot],
                      state.mobs.vpos[player.mob_slot])
            moved = pm.player_try_move(state, 0, delta, 0, track_thief=False)
            _, refused = pm.resolve_entered_cell(state, 0, origin)
            if not state.player_fight_contact:        # 0x4AA36, as for the ROM above
                state.player_fighting_dir[0] = 0
            slot = player.mob_slot
            ours = (0xF0 if refused else moved & 0xFFFF, slot, state.mobs.hpos[slot] & ~0xF,
                    state.mobs.vpos[slot], player.keysnum, our_calls[0],
                    bool(state.player_fighting_dir[0]))
            if beyond is not None:
                ours += (state.mobs.picture[target], state.mobs.picture[beyond], state.secret_player & 0xFF)
            if extra:
                ours += (player.health, player.potionsnum & 0xFF, state.secret_tricks_flags[0] & 0xFF,
                         state.player_eatcount[0] & 0xFF, state.rng.seed & 0xFFFF)
            rom_status = machine.r8(0x9049A0)
            if rom_status != int(player.status):
                return f"status differs at step {step}: ROM {rom_status:#x} gauntpy {int(player.status):#x}"
            if rom_status != int(PlayerStatus.ALIVE_HERE):
                break
            if rom != ours:
                return f"differs at step {step}: ROM {[hex(x) for x in rom]} gauntpy {[hex(x) for x in ours]}"
            if state.player_tport_phase[0] >= 0:
                break
    finally:
        player_items.player_tile_interact = original
    return "same"


def _route_address(base: int, pad: int) -> int:
    return base + ((pad // 0x16) << 7) + (pad % 0x16) * 2     # 0x51088-0x51094


def routes(count: int = 4000) -> int:
    """tport_route_connect (0x4E684) and its if-empty form (0x4E73A) on random pads and routes."""
    rng = random.Random(4)
    bad = 0
    for _ in range(count):
        state = GameState()
        pads = rng.sample(range(0x40, 0x3C0), rng.randint(2, 12))
        for pad in pads:
            state.mobs.create(pad, tile=0x8001, hpos=(pad & 0x1F) * 16 << 7,
                              vpos=native_v((pad >> 5) * 16) << 7,
                              obj_type=int(MazeObjIds.TRANSPORTER))
        for pad in range(1, len(pads) + 1):
            state.tport_route_forward[pad] = rng.choice((0, rng.getrandbits(16) & 0x0F0F))
            state.tport_route_reverse[pad] = rng.choice((0, rng.getrandbits(16) & 0x0F0F))
        ordered = sorted(pads)
        source = rng.choice((*ordered, rng.randrange(0x40, 0x3C0)))
        destination = rng.choice((*ordered, rng.randrange(0x40, 0x3C0)))
        other = (destination + rng.choice((1, -1, 32, -32, 33, -33, 31, -31))) & 0x3FF
        if_empty = rng.random() < 0.5
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        machine.call(0x4E73A if if_empty else 0x4E684, source, destination, other)
        (thief.tport_route_connect_if_empty if if_empty else thief.tport_route_connect)(
            state, source, destination, other,
        )
        for pad in range(1, len(ordered) + 2):
            rom = (machine.r16(_route_address(0x905C54, pad)), machine.r16(_route_address(0x905D54, pad)))
            ours = (state.tport_route_forward[pad], state.tport_route_reverse[pad])
            if rom != ours or not machine.halted:
                bad += 1
                if bad <= 5:
                    print(f"  {source:#x}->{destination:#x} via {other:#x} if_empty={if_empty} "
                          f"pad {pad}: ROM {rom[0]:#x},{rom[1]:#x} gauntpy {ours[0]:#x},{ours[1]:#x}")
                break
    print(f"routes: {bad} of {count} differ")
    return bad


def _reflect_pair(pair: tuple[int, int, int, int]) -> tuple[int, int, list[str]]:
    """Every case of shot_reflect_calc for one direction and shooter, off a wall on one row and column.

    Row 1 is the edge case: the cell above it is row 0, which holds records rather than maze.
    Columns 0 and 31 put the wall on the seam, where a neighbour and the last wall hit wrap.
    """
    direction, shooter, row, column = pair
    bad = cases = 0
    lines: list[str] = []
    target = (row << 5) | column
    neighbours = {"up": target - 32, "down": target + 32, "left": (row << 5) | ((column - 1) & 0x1F),
                  "right": (row << 5) | ((column + 1) & 0x1F)}
    near_cell = (0, 1, -1, 32, -32, 33, -33, 31, -31, 2, -2, 64)
    for wall_mask in range(16):
        for delta in near_cell:
            for count in (0, 1, 3):
                for raw_target in (target, target | 0x400):
                    for top in (False, True):
                        cases += 1
                        state = GameState()
                        for bit, cell in enumerate(neighbours.values()):
                            if wall_mask >> bit & 1:
                                state.mobs.picture[cell] = 0x8000
                                state.mobs.hpos[cell] = (cell & 0x1F) * 16 << 7
                                state.mobs.vpos[cell] = native_v((cell >> 5) * 16) << 7
                                state.mobs.link[cell] = int(MazeObjIds.WALL_REGULAR) << 10
                        state.shot_direction[shooter] = direction
                        state.reflect_count[shooter] = count
                        state.player_shot_last_wall_pos[shooter] = (target - delta) & 0x3FF
                        slot = _shot_slot(shooter)
                        state.mobs.picture[slot] = 0x1000
                        state.mobs.hpos[slot] = column * 16 << 7
                        state.mobs.vpos[slot] = 0xF900 if top else native_v(row * 16) << 7
                        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
                        rom = machine.call(0x53818, raw_target, shooter, count=500_000) & 0xFFFF
                        ours = shot_reflect_calc(state, raw_target, shooter) & 0xFFFF
                        pairs = (
                            ("result", rom, ours),
                            ("direction", machine.r16(0x9049C4 + 2 * shooter), state.shot_direction[shooter] & 0xFFFF),
                            ("bounces", machine.r16(0x9048BE + 2 * shooter), state.reflect_count[shooter] & 0xFFFF),
                            ("h", machine.hpos(slot), state.mobs.hpos[slot] & 0xFFFF),
                            ("v", machine.vpos(slot), state.mobs.vpos[slot] & 0xFFFF),
                            ("seed", machine.r16(0x904BFC), state.rng.seed & 0xFFFF),
                        )
                        wrong = [f"{name} ROM {a:#x} PY {b:#x}" for name, a, b in pairs if a != b]
                        if wrong or not machine.halted:
                            bad += 1
                            lines.append(f"  row {row} column {column} dir {direction} shooter {shooter} walls {wall_mask:#x} "
                                         f"delta {delta} count {count} target {raw_target:#x} top {top}: "
                                         f"{wrong[:3]}")
    return bad, cases, lines


def reflect() -> int:
    """shot_reflect_calc (0x53818) for every direction, approach, corner and bounce state."""
    bad = cases = 0
    shown: list[str] = []
    pairs = [(direction, shooter, row, 12) for direction in range(8) for shooter in (0, 2) for row in (12, 1)]
    pairs += [(direction, 0, 12, column) for direction in range(8) for column in (0, 31)]
    with concurrent.futures.ProcessPoolExecutor(_JOBS) as pool:
        for pair_bad, pair_cases, lines in pool.map(_reflect_pair, pairs):
            bad += pair_bad
            cases += pair_cases
            shown += lines
    for line in shown[:6]:
        print(line)
    print(f"reflect: {bad} of {cases} differ")
    return bad


def exits(count: int = 1500) -> int:
    """player_exit_sequence (0x52B40) on real levels, across tricks, stride and party."""
    rng = random.Random(9)
    bad = 0
    mazes = (1, 5, 7, 14, 20, 30, 39, 47, 52, 60, 77, 90, 100, 101, 102, 103, 104, 108, 112)
    for _ in range(count):
        maze = rng.choice(mazes)
        level = rng.choice((1, 2, 3, 4, 5, 6, 7, 8, 20, 100, 104, 300, 500, 998, 999))
        state = GameState()
        state.game_mode = 0
        state.levelnum_current = level
        state.rng.seed = rng.getrandbits(16)
        state.mazenum_current = maze
        if not reset_and_load_level(state, level, maze_number=maze):
            return -1
        exit_cells = [slot for slot in range(32, 1024)
                      if state.mobs.obj_type(slot) in (int(MazeObjIds.EXIT), int(MazeObjIds.EXITTO6))]
        if not exit_cells:
            cell = rng.randrange(0x60, 0x3A0)
            state.mobs.unlink_and_clear(cell)
            maze_place_object(state, cell, rng.choice((MazeObjIds.EXIT, MazeObjIds.EXITTO6)), 1)
            exit_cells = [cell]
        heroes = rng.sample(range(4), rng.randint(1, 4))
        hero = heroes[0]
        for index in heroes:
            player = state.players[index]
            status = int(PlayerStatus.ALIVE_HERE) if index == hero else rng.choice((1, 1, 2))
            player.status = status
            player.health = 500
            player.character = index
            player.coin_count = 1
            player_start_inner(state, index)
            player.status = status
        cell = rng.choice(exit_cells)
        exit_type = state.mobs.obj_type(cell)
        state.players[hero].powers = rng.choice((0, 0xC00, 0x401, 0x8FF))
        state.maze_number = rng.choice((5, 6, 50, 101))
        state.maze_stride = rng.randint(0, 7)
        state.level_next = state.maze_next = 0
        state.treasure_timer = rng.choice((0, 600))
        state.secret_trick_id = rng.choice((0, 0, 5, 6, 7, 8, 9, 0xB, 0xC, 0xD, 0xE, 0xF, 0x10, 0x11))
        state.secret_tricks_flags = [rng.choice((0, 1, 2, 3, 0xFF)) for _ in range(4)]
        state.secret_player = rng.choice((-1, -1, hero))
        state.secret_possible_counter = 0
        state.current_player = rng.choice((hero, hero, rng.randint(0, 3)))
        state.player_it = rng.choice((0xFFFF, hero))
        state.thief_victim = rng.choice((-1, hero))
        state.level_flags_3 |= rng.choice((0, 0x40, 0x80))
        state.movement_type = rng.choice((0, 2))
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        machine.install_slapstic()
        machine.call(0x40D4E, maze, count=100_000)
        for address, value in (
            (0x904000, maze), (0x904004, level), (0x90400E, state.maze_stride),
            (0x904010, state.maze_number), (0x904B52, 0), (0x904B54, 0),
            (0x9049E8, state.treasure_timer),
        ):
            machine.w16(address, value)
        machine.w8(0x904063, state.secret_player & 0xFF)
        machine.w8(0x904065, state.secret_trick_id)
        machine.w8(0x90491E, state.level_flags_3)
        for index, flag in enumerate(state.secret_tricks_flags):
            machine.w8(0x904872 + index, flag)
        for index, player in enumerate(state.players):
            machine.w8(0x9049A0 + index, player.status)
            machine.w16(0x9048C8 + 2 * index, player.mob_slot)
            machine.w16(0x9048E0 + 2 * index, player.powers)
            machine.w8(0x905F68 + index, player.supershot)
        machine.call(0x52B40, hero, cell, exit_type, count=8_000_000)
        if not machine.halted:
            bad += 1
            print(f"  maze {maze} level {level}: ROM fault {machine.fault_pc}")
            continue
        player_exit_sequence(state, hero, cell, exit_type)
        player = state.players[hero]
        words = (
            ("status", machine.r8(0x9049A0 + hero), int(player.status)),
            ("slot", machine.r16(0x9048C8 + 2 * hero), player.mob_slot),
            ("powers", machine.r16(0x9048E0 + 2 * hero), player.powers & 0xFFFF),
            ("level_next", machine.r16(0x904B52), state.level_next & 0xFFFF),
            ("maze_next", machine.r16(0x904B54), state.maze_next & 0xFFFF),
            ("treasure_timer", machine.r16(0x9049E8), state.treasure_timer & 0xFFFF),
            ("stride", machine.r16(0x90400E), state.maze_stride & 0xFFFF),
            ("anim", machine.r16(0x9049BC + 2 * hero), player.anim_counter & 0xFFFF),
            ("flags_3", machine.r8(0x90491E), state.level_flags_3 & 0xFF),
            ("secret_player", machine.r8(0x904063), state.secret_player & 0xFF),
            ("seed", machine.r16(0x904BFC), state.rng.seed & 0xFFFF),
        )
        wrong = [f"{name} ROM {rom:#x} PY {python:#x}" for name, rom, python in words if rom != python]
        heroes_now = {other.mob_slot for other in state.players if other.mob_slot} | {cell}
        for slot in range(32, 1024):
            rom_record = (machine.picture(slot), machine.hpos(slot), machine.vpos(slot))
            our_record = (state.mobs.picture[slot], state.mobs.hpos[slot], state.mobs.vpos[slot])
            if (rom_record[0] or our_record[0]) and rom_record != our_record:
                wrong.append(f"record {slot:#x} ROM {rom_record} PY {our_record}")
            elif (rom_record[0] or our_record[0]) and slot not in heroes_now \
                    and machine.r16(rom_exec._LINK + 2 * slot) != state.mobs.link[slot] & 0xFFFF:
                wrong.append(f"link {slot:#x}")
        if wrong:
            bad += 1
            if bad <= 6:
                print(f"  maze {maze} level {level} hero {hero} trick {state.secret_trick_id:#x}: {wrong[:3]}")
    print(f"exits: {bad} of {count} differ")
    return bad


def _shot_words(machine, state: GameState, shooter: int, target: int) -> list[tuple]:
    words = [("seed", machine.r16(0x904BFC), state.rng.seed & 0xFFFF)]
    for index, player in enumerate(state.players):
        words += [
            (f"score{index}", int.from_bytes(bytes(machine.cpu.mem_read(0x904990 + 4 * index, 4)), "big"),
             player.score & 0xFFFFFFFF),
            (f"health{index}", int.from_bytes(bytes(machine.cpu.mem_read(0x904980 + 4 * index, 4)), "big"),
             player.health & 0xFFFFFFFF),
            (f"keys{index}", machine.r8(0x90405A + index), player.keysnum & 0xFF),
            (f"potions{index}", machine.r8(0x904055 + index), player.potionsnum & 0xFF),
            (f"status{index}", machine.r8(0x9049A0 + index), int(player.status)),
        ]
    if shooter < 4:
        words.append(("bounces", machine.r16(0x9048BE + 2 * shooter), state.reflect_count[shooter] & 0xFFFF))
    words += [
        ("direction", machine.r16(0x9049C4 + 2 * shooter), state.shot_direction[shooter] & 0xFFFF),
        ("thief", machine.r16(0x904BA4), state.thief_current_pos & 0xFFFF),
    ]
    return words


_HERO_TARGET = 0     # _shots_for's stand-in for "another hero", which no maze object type is


def _shot_case(obj_type: int, shooter: int, powers: int, health: int, seed: int, trick: int = 0,
               progress: int = 0, charge: int = 0, tier: int = 0, flags4: int = 0, players: int = 1,
               seen: bool = False):
    """One resolve_shot_hit case on both sides: None when it cannot be set up, else (wrong, line)."""
    # A real level, so a redraw has floors to draw on both sides.
    state = GameState()
    state.game_mode = 0
    state.levelnum_current = 8
    state.rng.seed = seed
    if not reset_and_load_level(state, 8, maze_number=20):
        raise SystemExit("shots: maze 20 does not load")
    hero_player = state.players[0]
    hero_player.status = int(PlayerStatus.ALIVE_HERE)
    hero_player.coin_count = 1
    hero_player.health = 500
    player_start_inner(state, 0)
    hero_player.status = int(PlayerStatus.ALIVE_HERE)
    state.player_input_raw[0] = 0xFFFF
    target = next(
        cell for cell in range(12 << 5, 1000)
        if not state.mobs.picture[cell] and (cell & 0x1F) not in (0, 31)
    )
    victim = state.players[0]
    if obj_type == _HERO_TARGET:
        # The second hero stands in the target cell, and the first fires at it.
        victim = state.players[1]
        victim.status = int(PlayerStatus.ALIVE_HERE)
        victim.coin_count = 1
        victim.mob_slot = target
        state.level_players_active = 2
        state.mobs.create(target, tile=0x1E0D, hpos=(((target & 0x1F) * 16 - 4) << 7) | 0x0D,
                          vpos=native_v((target >> 5) * 16) << 7, obj_type=int(MazeObjIds.PLAYERSTART), state=1)
    else:
        maze_place_object(state, target, obj_type, 1)
        if not state.mobs.picture[target]:
            return None
        # wall_crumble reads its headroom from the tile's palette (0x5313A).
        if state.mobs.picture[target] == 0x8000:
            set_cell_descriptor(state, target, obj_type)
        if obj_type == int(MazeObjIds.HIDDENPOT):
            state.mobs.picture[target] = 0xA728
    hero = state.players[0]
    hero.powers = powers
    victim.health = health
    if obj_type != _HERO_TARGET:
        # Only the count matters to the secret wall's prize roll (0x4B57C).
        state.level_players_active = players
    if seen:
        # Every first-encounter message already shown, so none takes the place of speech.
        state.dialog_first_encounter_flags = 0xFFFFFFFF
    if obj_type != _HERO_TARGET:
        hero.health = health
    state.secret_trick_id = trick
    state.secret_tricks_flags = [progress] * 4
    state.level_flags_4 = (state.level_flags_4 & ~0x03) | flags4
    if shooter < 4:
        state.players[shooter].supershot = charge
    slot = _shot_slot(shooter)
    state.mobs.picture[slot] = 0x1000
    state.mobs.hpos[slot] = (((target & 0x1F) * 16) << 7) | tier
    state.mobs.vpos[slot] = native_v((target >> 5) * 16) << 7
    state.shot_direction[shooter] = 2
    if shooter < 4:
        state.reflect_count[shooter] = 2
        state.player_shot_last_wall_pos[shooter] = target - 1
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()
    for address, value in ((0x904000, 20), (0x904004, 8), (0x904B5C, int(state.maze.floorpattern)),
                           (0x904B5E, int(state.maze.wallpattern))):
        machine.w16(address, value)
    machine.write_words(0x900000, state.playfield_ram)
    # The machine's state copy leaves out the progress bytes and the charges.
    for index in range(4):
        machine.w8(0x904872 + index, state.secret_tricks_flags[index] & 0xFF)
        machine.w8(0x905F68 + index, state.players[index].supershot & 0xFF)
    rom_result = machine.call(0x4AF50, target, shooter, count=3_000_000) & 0xFFFF
    if not machine.halted:
        return ["ROM stops"], f"  {_name(obj_type)}: the ROM stops"
    our_result = resolve_shot_hit(state, target, shooter) & 0xFFFF
    wrong = [name for name, rom, ours in _shot_words(machine, state, shooter, target) if rom != ours]
    wrong += [f"progress{index}" for index in range(4)
              if machine.r8(0x904872 + index) != state.secret_tricks_flags[index] & 0xFF]
    if rom_result != our_result:
        wrong.append("result")
    rom_record = (machine.picture(target), machine.hpos(target), machine.vpos(target))
    our_record = (state.mobs.picture[target], state.mobs.hpos[target], state.mobs.vpos[target])
    if rom_record != our_record:
        wrong.append("target record")
    name = "another hero" if obj_type == _HERO_TARGET else _name(obj_type)
    line = (f"  {name} shooter {shooter} powers {powers:#x} health {health} trick {trick:#x} progress "
            f"{progress:#x} charge {charge} tier {tier:#x} flags4 {flags4}: {wrong[:4]} result ROM "
            f"{rom_result:#x} PY {our_result:#x} record ROM {tuple(map(hex, rom_record))} "
            f"PY {tuple(map(hex, our_record))}")
    return wrong, line


def _shot_cases(obj_type: int):
    """The cases for one target: every shooter and power, then the trick hooks and super shots."""
    if obj_type == _HERO_TARGET:
        # A shot at another hero: the damage arms with their floors (0x4B0E4-0x4B14C), and
        # "don't hurt friends" (0x4B046).
        for shooter in (0, 4, 7, 9):
            for health in (1, 500):
                for flags4 in (0, 1, 2):
                    for charge in (0, 3):
                        for trick in (0, 0x11):
                            yield dict(shooter=shooter, powers=0, health=health, seed=0x1234, trick=trick,
                                       charge=charge, flags4=flags4)
        return
    for shooter in (0, 1, 4, 7):
        for powers in (0, 0x400, 0x10):
            for health in (500, 40):
                for seed in (0x1234, 0xBFE6):
                    yield dict(shooter=shooter, powers=powers, health=health, seed=seed)
    # The objectives a shot counts toward, with a hero who joined during the level (0xFF) or not,
    # with and without a super shot charge, and from a monster shot's highest tier.
    # Types whose arms draw random numbers get more seeds: the secret wall's prize (0x4B560) and
    # the speech for a super shot that bursts a potion (0x4BA94, 0x4BAB2).
    rolled = (int(MazeObjIds.WALL_SECRET), int(MazeObjIds.POT_DESTRUCTABLE), int(MazeObjIds.HIDDENPOT))
    seeds = range(0x2000, 0x2010) if obj_type in rolled else (0x1234, 0xBFE6, 0x0001)
    for trick in (5, 6, 0x52, 0x5A):
        for progress in (0, 0xFF):
            for charge in (0, 3):
                for seed in seeds:
                    yield dict(shooter=0, powers=0, health=500, seed=seed, trick=trick, progress=progress,
                               charge=charge)
    for seed in seeds:
        yield dict(shooter=4, powers=0, health=500, seed=seed, tier=0x30)
    if obj_type == int(MazeObjIds.WALL_SECRET):
        # A bigger party makes more of the prize table reachable (roll < 2 x players + 2). Only
        # some seeds leave room for the wall, so there are many.
        for players in (2, 3, 4):
            for seed in range(0x2000, 0x2100):
                yield dict(shooter=0, powers=0, health=500, seed=seed, players=players)
    if obj_type in rolled:
        for seed in range(0x2000, 0x2040):
            for charge in (0, 3):
                yield dict(shooter=0, powers=0, health=500, seed=seed, charge=charge, seen=True)


def _shots_for(obj_type: int) -> tuple[int, int, dict[str, int], list[tuple[str, str]]]:
    """Every shots case for one target: (differing, cases, kinds, first line of each kind)."""
    bad = cases = 0
    kinds: dict[str, int] = {}
    lines: list[tuple[str, str]] = []
    for case in _shot_cases(obj_type):
        outcome = _shot_case(obj_type, **case)
        if outcome is None:
            continue
        cases += 1
        wrong, line = outcome
        if wrong:
            bad += 1
            name = "another hero" if obj_type == _HERO_TARGET else _name(obj_type)
            key = f"{name} shooter {'hero' if case['shooter'] < 4 else 'monster'}: {wrong[0]}"
            if key not in kinds:
                lines.append((key, line))
            kinds[key] = kinds.get(key, 0) + 1
    return bad, cases, kinds, lines


def shots() -> int:
    """resolve_shot_hit (0x4AF50): every object type, shooter and power, seen from the records."""
    bad = cases = 0
    kinds: dict[str, int] = {}
    shown = 0
    with concurrent.futures.ProcessPoolExecutor(_JOBS) as pool:
        for part_bad, part_cases, part_kinds, lines in pool.map(_shots_for, range(0, 0x40)):
            bad += part_bad
            cases += part_cases
            for key, line in lines:
                if key not in kinds and shown < 60:
                    print(line)
                    shown += 1
            for key, count in part_kinds.items():
                kinds[key] = kinds.get(key, 0) + count
    print(f"shots: {bad} of {cases} differ")
    for key, count in sorted(kinds.items()):
        print(f"  {count:5} {key}")
    return bad


_EXIT_TYPES = (int(MazeObjIds.EXIT), int(MazeObjIds.EXITTO6))
# Joystick bits for a step of (row, column).
_STICK_BITS = {(-1, 0): gin.JOY_UP, (1, 0): gin.JOY_DOWN, (0, -1): gin.JOY_LEFT, (0, 1): gin.JOY_RIGHT}


def _step(cell: int, row_step: int, column_step: int) -> int:
    return ((((cell >> 5) + row_step) & 0x1F) << 5) | ((cell + column_step) & 0x1F)


def _level(maze: int) -> GameState:
    state = GameState(game_mode=GameMode.NORMAL)
    reset_and_load_level(state, 7, maze_number=maze)
    state.rng.seed = 0x1234
    return state


def _with_hero(level: GameState, hero: int, powers: int = 0) -> GameState:
    """A copy of the level with hero 0 standing on ``hero``, cleared first if a wall stands there."""
    state = copy.deepcopy(level)
    if state.mobs.picture[hero]:
        state.mobs.unlink_and_clear(hero)
    player = state.players[0]
    player.status = PlayerStatus.ALIVE_HERE
    player.mob_slot = hero
    player.health, player.coin_count, player.powers = 500, 1, powers
    state.level_players_active = 1
    state.mobs.create(
        hero, tile=0x1E0D, hpos=(((hero & 0x1F) * 16 - 4) << 7) | 0x0C,
        vpos=native_v((hero >> 5) * 16) << 7, obj_type=int(MazeObjIds.PLAYERSTART), state=0,
    )
    state.player_tile_or_tport_dest[0] = hero
    scroll_to_slot(state, hero)
    return state


def _starts(state: GameState, delta: int) -> int | None:
    """The cell a transport would land on if the hero walks that way, from gauntpy alone, or None."""
    player = state.players[0]
    for _ in range(24):
        state.movement_type = 2
        state.player_input_raw[0] = 0xFFFF & ~delta     # corner_squeeze_geometry reads the stick (0x4FEE8)
        origin = (player.mob_slot, state.mobs.hpos[player.mob_slot], state.mobs.vpos[player.mob_slot])
        pm.player_try_move(state, 0, delta, 0, track_thief=False)
        pm.resolve_entered_cell(state, 0, origin)
        if player.status != PlayerStatus.ALIVE_HERE:
            return None
        if state.player_tport_phase[0] >= 0:
            # The whole word: a pad on the last row can name a landing below it, 0x400 up (0x50578).
            return state.player_tile_or_tport_dest[0] & 0xFFFF
    return None


def _land(state: GameState, delta: int, stick: int) -> str:
    """Step a hero until a transport starts, then move it on both sides and compare."""
    player = state.players[0]
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.install_slapstic()                    # an exit reads the maze table, 0x52EF2
    for _ in range(24):
        state.movement_type = 2
        rom_exec.player_try_move(machine, state, 0, delta)
        state.movement_type = 2
        state.player_input_raw[0] = 0xFFFF & ~delta
        origin = (player.mob_slot, state.mobs.hpos[player.mob_slot], state.mobs.vpos[player.mob_slot])
        pm.player_try_move(state, 0, delta, 0, track_thief=False)
        pm.resolve_entered_cell(state, 0, origin)
        if machine.r16(0x904BCE) != state.player_tport_phase[0] & 0xFFFF:
            return "the transport starts differently"
        if state.player_tport_phase[0] >= 0:
            break
    else:
        return "no transport on either side"
    landing = state.player_tile_or_tport_dest[0] & 0xFFFF
    if machine.r16(0x904BD8) != landing:
        return f"landing cell: ROM {machine.r16(0x904BD8):#x} gauntpy {landing:#x}"
    machine.w16(0x904920, stick)
    state.player_input_raw[0] = stick
    machine.call(0x50662, 0, count=2_000_000)
    if not machine.halted:
        return f"ROM stopped, fault {machine.fault_pc}"
    player_transport.tport_player_move(state, 0)
    landing = state.player_tile_or_tport_dest[0] & 0x3FF
    slot = machine.player_slot(0)
    rom = (slot, machine.hpos(slot) & 0xFF80, machine.vpos(slot) & 0xFF80, machine.r8(0x9049A0),
           machine.picture(landing), machine.r16(0x904BFC))
    ours = (player.mob_slot, state.mobs.hpos[player.mob_slot] & 0xFF80, state.mobs.vpos[player.mob_slot] & 0xFF80,
            int(player.status), state.mobs.picture[landing], state.rng.seed & 0xFFFF)
    if rom != ours:
        return f"ROM {[hex(x) for x in rom]} gauntpy {[hex(x) for x in ours]}"
    # Landing on an exit starts it, and 0x50950 puts the saved picture back on the cell.
    return "exits" if player.status == PlayerStatus.EXITING else "same"


_DIRECTIONS = tuple(bits for bits in (
    gin.JOY_UP, gin.JOY_DOWN, gin.JOY_LEFT, gin.JOY_RIGHT,
    gin.JOY_UP | gin.JOY_LEFT, gin.JOY_UP | gin.JOY_RIGHT, gin.JOY_DOWN | gin.JOY_LEFT, gin.JOY_DOWN | gin.JOY_RIGHT,
))


def landings() -> int:
    """Transports onto an exit: by pad, with the stick toward it, and with Transportability near one."""
    bad = same = exited = 0
    for maze in range(1, 0x68):
        level = _level(maze)
        mobs = level.mobs
        exits = [s for s in range(32, 1024) if mobs.picture[s] and mobs.obj_type(s) in _EXIT_TYPES]
        pads = [s for s in range(32, 1024) if mobs.picture[s] and mobs.obj_type(s) == int(MazeObjIds.TRANSPORTER)]
        cases = []
        if len(pads) == 2:
            # With two pads the other is always the destination (0x502AA), and the stick picks the
            # landing around it (0x506BC-0x506F6).
            for source, destination in (pads, pads[::-1]):
                for exit_cell in exits:
                    offsets = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
                               if (dr or dc) and _step(destination, dr, dc) == exit_cell]
                    for dr, dc in offsets:
                        toward = _STICK_BITS.get((dr, 0), 0) | _STICK_BITS.get((0, dc), 0)
                        for (row_step, column_step), delta in _STICK_BITS.items():
                            hero = _step(source, -row_step, -column_step)
                            if hero >= 32 and mobs.obj_type(hero) not in _EXIT_TYPES + (int(MazeObjIds.TRANSPORTER),):
                                for stick in (0xFFFF & ~toward, 0xFFFF):
                                    cases.append((hero, delta, stick, 0))
        # With Transportability a hero walking into a wall can be carried past it (0x42744,
        # 0x4FEB2): every empty cell near an exit, every way, kept when gauntpy lands on the exit.
        near = {_step(exit_cell, dr, dc) for exit_cell in exits for dr in range(-2, 3) for dc in range(-2, 3)}
        for hero in sorted(near):
            if hero < 32 or mobs.picture[hero]:
                continue
            for delta in _DIRECTIONS:
                if _starts(_with_hero(level, hero, 0x0800), delta) in exits:
                    cases.append((hero, delta, 0xFFFF & ~delta, 0x0800))
        for hero, delta, stick, powers in cases:
            outcome = _land(_with_hero(level, hero, powers), delta, stick)
            if outcome == "no transport on either side":
                continue
            if outcome in ("same", "exits"):
                same += 1
                exited += outcome == "exits"
            else:
                bad += 1
                print(f"  maze {maze}, hero {hero:#x}, way {delta:#x}, stick {stick:#06x}, powers {powers:#x}: {outcome}")
        # Another hero already on the way to the same cell: pad landings (0x50412-0x5045E) and
        # corner squeezes (0x501A6-0x501EA) refuse a cell a transport in flight is bound for.
        crowded = [case for case in cases if case[3]][:6] + [case for case in cases if not case[3]][:2]
        for source in pads[:2]:
            for (row_step, column_step), delta in _STICK_BITS.items():
                hero = _step(source, -row_step, -column_step)
                if hero >= 32 and not mobs.picture[hero]:
                    crowded.append((hero, delta, 0xFFFF, 0))
                    break
        for hero, delta, stick, powers in crowded:
            landing = _starts(_with_hero(level, hero, powers), delta)
            if landing is None:
                continue
            for other in (1, 2, 3):
                for phase in (0, -1):
                    state = _with_hero(level, hero, powers)
                    state.player_tport_phase[other] = phase
                    state.player_tile_or_tport_dest[other] = landing
                    outcome = _land(state, delta, stick)
                    if outcome == "no transport on either side":
                        continue
                    if outcome in ("same", "exits"):
                        same += 1
                    else:
                        bad += 1
                        print(f"  maze {maze}, hero {hero:#x}, hero {other} bound for {landing:#x} "
                              f"(phase {phase}): {outcome}")
    print(f"{same} transports the same, {exited} of them onto an exit and out by it; {bad} different")
    return bad + (exited == 0)


def pushes() -> int:
    """A movable wall pushed into an exit or transporter: door_traverse_* (0x4280E-0x42A1A)."""
    bad = same = 0
    for name, delta in (("right", gin.JOY_RIGHT), ("left", gin.JOY_LEFT),
                        ("up", gin.JOY_UP), ("down", gin.JOY_DOWN)):
        for beyond in (MazeObjIds.EXIT, MazeObjIds.EXITTO6, MazeObjIds.TRANSPORTER):
            for trick in (0, 10):
                outcome = _walk(int(MazeObjIds.WALL_MOVABLE), 0, delta, steps=48, beyond_type=int(beyond),
                                trick=trick)
                if outcome == "same":
                    same += 1
                else:
                    bad += 1
                    print(f"  {name} into {beyond.name}, trick {trick}: {outcome}")
    # A record beside the wall's path, which the ray march measures (0x5E10C-0x5E3A0): mid-maze,
    # and with the wall on a seam so the record beside it lies across the wrap.
    moves = {"right": (gin.JOY_RIGHT, 0, 1), "left": (gin.JOY_LEFT, 0, -1), "up": (gin.JOY_UP, -1, 0),
             "down": (gin.JOY_DOWN, 1, 0)}
    for name, (delta, row_step, column_step) in moves.items():
        for hero in ((10 << 5) | 9, (10 << 5) | 31, (10 << 5) | 0, (2 << 5) | 9, (30 << 5) | 9):
            target = _step(hero, row_step, column_step)
            for side in (-1, 1):
                for along in (1, 2):
                    cell = _step(target, along * row_step + (side if column_step == 0 else 0) * 0,
                                 along * column_step)
                    cell = _step(cell, side if row_step == 0 else 0, side if column_step == 0 else 0)
                    if cell < 0x40 or cell in (hero, target):
                        continue
                    outcome = _walk(int(MazeObjIds.WALL_MOVABLE), 0, delta, steps=48, beside=(cell,), hero=hero)
                    if outcome == "same":
                        same += 1
                    elif outcome is not None:
                        bad += 1
                        print(f"  {name} from {hero:#x} with a ghost at {cell:#x}: {outcome}")
    print(f"{same} pushes the same, {bad} different")
    return bad


def _camera_case(seed: int) -> list[str]:
    """One random party and camera, three frames of main_scroll_playfield on both sides."""
    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    state.wrap_h, state.wrap_v = rng.random() < 0.6, rng.random() < 0.6
    state.level_flags_4 = (0x20 if state.wrap_h else 0) | (0x10 if state.wrap_v else 0)
    state.scroll_x, state.scroll_y = rng.randrange(0x200), rng.randrange(0x200)
    heroes = rng.randint(1, 4)
    # Where the party stands: around a seam, spread far apart, or anywhere.
    layout = rng.choice(("seam", "spread", "any"))
    cells = set()
    for index in range(heroes):
        if layout == "seam":
            row = rng.choice((1, 2, 30, 31, rng.randrange(1, 32)))
            column = rng.choice((0, 1, 30, 31, rng.randrange(32)))
        elif layout == "spread":
            row, column = rng.randrange(1, 32), rng.choice((rng.randrange(0, 8), rng.randrange(24, 32)))
        else:
            row, column = rng.randrange(1, 32), rng.randrange(32)
        cell = (row << 5) | column
        if cell in cells:
            continue
        cells.add(cell)
        player = state.players[index]
        player.status = int(PlayerStatus.ALIVE_HERE)
        player.mob_slot = cell
        player.health, player.coin_count = 500, 1
        h = ((column * 16 - 4 + rng.randrange(-6, 7)) << 7) & 0xFF80 | (0x0C + index)
        v = (native_v(row * 16 + rng.randrange(-6, 7)) << 7) & 0xFF80 | 0x12
        state.mobs.create(cell, tile=0x1E0D, hpos=h, vpos=v, obj_type=int(MazeObjIds.PLAYERSTART), state=0)
        if rng.random() < 0.2:
            # Caught in a transport: the camera also takes in where the hero is going (0x46D36).
            state.player_tport_phase[index] = rng.randrange(0, 20)
            state.player_tile_or_tport_dest[index] = rng.randrange(0x20, 0x400)
        else:
            state.player_tile_or_tport_dest[index] = cell
    state.level_players_active = len(cells)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    wrong = []
    for frame in range(3):
        machine.call(0x46CAA, count=200_000)
        main_scroll_playfield(state)
        rom = (machine.r16(0x904008), machine.r16(0x90400A))
        ours = (state.scroll_x & 0xFFFF, state.scroll_y & 0xFFFF)
        if not machine.halted:
            return [f"seed {seed}: the ROM stops"]
        if rom != ours:
            wrong.append(f"seed {seed} {layout} wrap {state.wrap_h:d}{state.wrap_v:d} frame {frame}: "
                         f"ROM {rom[0]:#x},{rom[1]:#x} PY {ours[0]:#x},{ours[1]:#x}")
            break
    return wrong


# The four ray marches, with the probe direction gauntpy's _ray_march takes for each.
_MARCHES = ((0x5E10C, (-1, 0)), (0x5E1D8, (1, 0)), (0x5E2A2, (0, -1)), (0x5E35E, (0, 1)))


def _marches_case(seed: int) -> list[str]:
    """One creature among close neighbours, each of the four ray marches on both sides."""
    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    by_seam = rng.random() < 0.5
    row = rng.choice((0, 1, 2, 30, 31)) if by_seam else rng.randrange(3, 30)
    column = rng.choice((0, 1, 30, 31)) if by_seam else rng.randrange(32)
    slot = (row << 5) | column

    def anchor(cell: int) -> tuple[int, int]:
        return ((cell & 0x1F) << 11) - 0x200, (31 - (cell >> 5)) << 11

    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            cell = ((row + dr) << 5) | ((column + dc) & 0x1F)
            if not 0 <= row + dr < 32 or (dr == dc == 0) or rng.random() < 0.3:
                continue
            h, v = anchor(cell)
            # A wall's H word is the cell's own (bit 15 of the picture, 0x5E1F4); a creature stands
            # anywhere in its cell.
            if rng.random() < 0.25:
                picture, h = rng.choice((0x8000, 0x8123)), h + 0x200
            else:
                picture = rng.randrange(1, 0x8000)
                h += rng.randrange(-0x3F, 0x40) << 4
                v += rng.randrange(-0x3F, 0x40) << 4
            state.mobs.picture[cell] = picture
            state.mobs.hpos[cell] = (h & 0xFF80) | rng.randrange(0x10)
            state.mobs.vpos[cell] = (v & 0xFF80) | rng.randrange(0x80)
    h, v = anchor(slot)
    h = (h + (rng.randrange(-0x3F, 0x40) << 4)) & 0xFFFF
    v = (v + (rng.randrange(-0x3F, 0x40) << 4)) & 0xFFFF
    state.mobs.picture[slot] = 1
    machine = rom_exec.RomMachine.from_state(state)
    wrong = []
    for entry, probe in _MARCHES:
        step = rng.choice((0x80, 0x100, 0x200))
        ph = (h + probe[1] * step) & 0xFFFF
        pv = (v - probe[0] * step) & 0xFFFF
        for register, value in ((registers.UC_M68K_REG_D2, slot * 2), (registers.UC_M68K_REG_D3, 0x7C0),
                                (registers.UC_M68K_REG_D4, ph), (registers.UC_M68K_REG_D5, pv),
                                (registers.UC_M68K_REG_A2, rom_exec._PICTURE),
                                (registers.UC_M68K_REG_A3, rom_exec._HPOS),
                                (registers.UC_M68K_REG_A4, rom_exec._VPOS)):
            machine.cpu.reg_write(register, value)
        machine.call(entry, count=10_000)
        if not machine.halted:
            return [f"seed {seed} {entry:#x}: the ROM stops"]
        d1 = machine.cpu.reg_read(registers.UC_M68K_REG_D1) & 0xFFFF
        rom = None if d1 == 0xFFFF else d1 >> 1
        ours = monster_movement._ray_march(state, slot, probe, ph, pv)
        # At a maze edge the ROM blocks with D1 = 0 and gauntpy names the creature's own cell.
        if rom == 0 and ours == slot:
            continue
        if rom != ours:
            wrong.append(f"seed {seed} {entry:#x} cell {slot:#x} probe {ph:#x},{pv:#x}: ROM {rom} PY {ours}")
    return wrong


_FORCEFIELD_MAZES = (13, 14, 17, 42, 46, 48, 50, 59, 60, 64, 67, 74, 80, 83, 88, 91, 99)
_FLOOR_LEVELS: dict[int, tuple] = {}


def _hero_words(machine, state: GameState) -> list[str]:
    wrong = []
    player = state.players[0]
    health = int.from_bytes(bytes(machine.cpu.mem_read(0x904980, 4)), "big", signed=True)
    if health != player.health:
        wrong.append(f"health: ROM {health} PY {player.health}")
    for name, address in (("pending_damage", 0x904AD6), ("cumulative_damage", 0x904ADE),
                          ("damage_sample_timer", 0x904AE6), ("damage_sample_count", 0x904AEE)):
        rom, ours = machine.r16(address), getattr(player, name) & 0xFFFF
        if rom != ours:
            wrong.append(f"{name}: ROM {rom:#x} PY {ours:#x}")
    return wrong


def _forcefield_floor(seed: int) -> list[str] | None:
    """A hero in a lit forcefield with a few points left, one pass of main_move_players."""
    rng = random.Random(seed)
    maze = rng.choice(_FORCEFIELD_MAZES)
    if maze not in _FLOOR_LEVELS:
        level = GameState(game_mode=GameMode.NORMAL)
        reset_and_load_level(level, 7, maze_number=maze)
        maze_objects.forcefield_segments_setup(level)
        cells = [cell for cell in range(0x40, 0x3E0)
                 if not level.mobs.picture[cell] and maze_objects.check_forcefield_collision(level, cell)]
        _FLOOR_LEVELS[maze] = (level, cells)
    level, cells = _FLOOR_LEVELS[maze]
    if not cells:
        return None
    cell = rng.choice(cells)
    state = _with_hero(level, cell, powers=rng.choice((0, 0x02)))
    player = state.players[0]
    player.character = rng.randrange(4)
    player.health = rng.randint(1, 12)
    state.forcefield_color = rng.choice((0x0F00, 0x1234))
    state.forcefield_segments_ready = True
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x53398, count=5_000_000)              # the segment table at 0x910780
    machine.w16(0x904046, state.forcefield_color)
    machine.call(0x4A53A, count=5_000_000)
    if not machine.halted:
        return [f"forcefield seed {seed}: the ROM stops (fault {machine.fault_pc})"]
    main_move_players(state)
    wrong = _hero_words(machine, state)
    return [f"forcefield seed {seed} maze {maze} cell {cell:#x}: " + "; ".join(wrong)] if wrong else []


def _contact_floor(seed: int) -> list[str]:
    """A monster of each kind and strength touching a hero with a few points left."""
    rng = random.Random(seed)
    hero = (10 << 5) | 10
    state = _state_with_hero(hero)
    player = state.players[0]
    player.character = rng.randrange(4)
    player.powers = rng.choice((0, 0x02))
    player.health = rng.randint(1, 40)
    monster = hero + rng.choice((-1, 1, -0x20, 0x20))
    obj_type = rng.choice(sorted(t for t in MONSTER_TYPES if t != int(MazeObjIds.MONST_IT)))
    # A strength nibble whose damage row is in the table, rows 0-7 (0x495F0-0x49620): gauntpy
    # deals nothing for any other, where the ROM reads on into the next table.
    base = monster_contact._MAZEOBJ_HSIZE_TIER_TBL.get(obj_type, 0) - 2
    offset = monster_contact._CONTACT_ROW_OFFSET.get(obj_type, 0)
    tier = rng.choice([t for t in range(16) if 0 <= t - base + offset <= 7] or [base + 2])
    # Now and then the demo, where acid's first touch hurts at once instead of winding up (0x49934),
    # and a creature not yet moving.
    if rng.random() < 0.25:
        state.game_mode = GameMode.DEMO
    moving = 0x20 if rng.random() < 0.75 else 0
    state.mobs.create(monster, tile=1, hpos=((((monster & 0x1F) * 16 - 4) << 7) | moving | tier) & 0xFFFF,
                      vpos=native_v((monster >> 5) * 16) << 7, obj_type=obj_type, state=0)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x495A6, hero, monster, count=1_000_000)
    if not machine.halted:
        return [f"contact seed {seed}: the ROM stops (fault {machine.fault_pc})"]
    monster_contact.monster_playerhit(state, 0, monster)
    wrong = _hero_words(machine, state)
    return [f"contact seed {seed} {_name(obj_type)} tier {tier}: " + "; ".join(wrong)] if wrong else []


def _sample_floor(seed: int) -> list[str]:
    """player_damage_sample_update with random sample words, the pending charge often large."""
    rng = random.Random(seed)
    state = _state_with_hero((10 << 5) | 10)
    player = state.players[0]
    player.health = rng.choice((rng.randint(1, 600), rng.randint(1, 5000)))
    player.pending_damage = rng.choice((rng.randrange(0, 40), rng.randrange(0, 0x800), rng.randrange(0x8000)))
    player.cumulative_damage = rng.choice((rng.randrange(0, 0x400), rng.randrange(0x7000, 0x7D01)))
    player.damage_sample_timer = rng.choice((1, 1, rng.randrange(-3, 40)))
    player.damage_sample_count = rng.randrange(0, 12)
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    for name, address in (("pending_damage", 0x904AD6), ("cumulative_damage", 0x904ADE),
                          ("damage_sample_timer", 0x904AE6), ("damage_sample_count", 0x904AEE)):
        machine.w16(address, getattr(player, name))
    machine.w16(0x904BFC, state.rng.seed)
    machine.call(0x50E34, 0, count=1_000_000)
    if not machine.halted:
        return [f"sample seed {seed}: the ROM stops (fault {machine.fault_pc})"]
    player_lifecycle.player_damage_sample_update(state, 0)
    wrong = _hero_words(machine, state)
    return [f"sample seed {seed}: " + "; ".join(wrong)] if wrong else []


def _floors_case(seed: int) -> list[str]:
    return _contact_floor(seed) + _sample_floor(seed) + (_forcefield_floor(seed) or [])


def floors(count: int = 3000) -> int:
    """Hits worth more than the hero's health, and the damage sample, against the ROM."""
    with concurrent.futures.ProcessPoolExecutor(_JOBS) as pool:
        results = list(pool.map(_floors_case, range(count), chunksize=50))
    bad = [line for wrong in results for line in wrong]
    for line in bad[:10]:
        print("  " + line)
    print(f"floors: {len(bad)} of {3 * count} differ")
    return len(bad)


def _dragon_aim_case(seed: int) -> list[str]:
    """One head and up to four heroes, dragon_choose_move_direction (0x53E4A) on both sides."""
    rng = random.Random(seed)
    state = GameState(game_mode=GameMode.NORMAL)
    # The head anywhere, but often on the bottom row with its V word just under 0, where the
    # appendix's dragon heads off the bottom of the maze.
    if rng.random() < 0.5:
        head = (31 << 5) | rng.randrange(1, 31)
        head_v = rng.choice((rng.randrange(0xF800, 0x10000), rng.randrange(0, 0x800))) & 0xFF80
    else:
        head = (rng.randrange(2, 31) << 5) | rng.randrange(1, 31)
        head_v = ((31 - (head >> 5)) << 11) + (rng.randrange(-0x3F, 0x40) << 4) & 0xFF80
    head_h = (((head & 0x1F) << 11) + (rng.randrange(-0x3F, 0x40) << 4)) & 0xFF80
    state.mobs.create(head, tile=0xA2E0, hpos=head_h, vpos=head_v & 0xFFFF,
                      obj_type=int(MazeObjIds.MONST_DRAGON), state=0)
    state.dragon_seg_mob_ids[0] = state.dragon_mob_slot = head
    state.dragon_facing = rng.choice((0, 2, 4, 6))
    state.dragon_move_state = rng.randrange(0x10000)
    state.dragon_state = 0
    for index in range(rng.randint(1, 4)):
        cell = (rng.randrange(1, 32) << 5) | rng.randrange(32)
        if state.mobs.picture[cell]:
            continue
        player = state.players[index]
        player.status, player.mob_slot, player.health = int(PlayerStatus.ALIVE_HERE), cell, 500
        h = (((cell & 0x1F) << 11) - 0x200 + (rng.randrange(-0x3F, 0x40) << 4)) & 0xFF80
        v = (((31 - (cell >> 5)) << 11) + (rng.randrange(-0x3F, 0x40) << 4)) & 0xFF80
        state.mobs.create(cell, tile=0x1E0D, hpos=h | (0x0C + index), vpos=v | 0x12,
                          obj_type=int(MazeObjIds.PLAYERSTART), state=index)
        state.player_tile_or_tport_dest[index] = cell
    machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
    machine.call(0x53E4A, count=200_000)
    if not machine.halted:
        return [f"seed {seed}: the ROM stops (fault {machine.fault_pc})"]
    dragon._choose_move_direction(state, head)
    wrong = []
    for name, address in (("dragon_move_state", 0x90488C), ("dragon_facing", 0x90488E),
                          ("dragon_state", 0x904890), ("dragon_anim_ctr", 0x904892)):
        rom, ours = machine.r16(address), getattr(state, name) & 0xFFFF
        if rom != ours:
            wrong.append(f"{name}: ROM {rom:#x} PY {ours:#x}")
    return [f"seed {seed} head {head:#x} V {head_v & 0xFFFF:#x}: " + "; ".join(wrong)] if wrong else []


def dragonaim(count: int = 20000) -> int:
    """dragon_choose_move_direction (0x53E4A), the head often below the bottom edge."""
    with concurrent.futures.ProcessPoolExecutor(_JOBS) as pool:
        results = list(pool.map(_dragon_aim_case, range(count), chunksize=500))
    bad = [wrong[0] for wrong in results if wrong]
    for line in bad[:8]:
        print("  " + line)
    print(f"dragonaim: {len(bad)} of {count} differ")
    return len(bad)


def marches(count: int = 20000) -> int:
    """The four ray marches (0x5E10C, 0x5E1D8, 0x5E2A2, 0x5E35E) among close neighbours."""
    with concurrent.futures.ProcessPoolExecutor(_JOBS) as pool:
        results = list(pool.map(_marches_case, range(count), chunksize=500))
    bad = [wrong[0] for wrong in results if wrong]
    for line in bad[:8]:
        print("  " + line)
    print(f"marches: {len(bad)} of {count} differ")
    return len(bad)


def camera(count: int = 6000) -> int:
    """main_scroll_playfield (0x46CAA) on random parties, across and away from the seams."""
    bad = 0
    shown = 0
    for seed in range(count):
        wrong = _camera_case(seed)
        if wrong:
            bad += 1
            if shown < 8:
                print("  " + wrong[0])
                shown += 1
    print(f"camera: {bad} of {count} differ")
    return bad


def walk() -> int:
    bad = 0
    for name, delta in (("right", gin.JOY_RIGHT), ("left", gin.JOY_LEFT),
                        ("up", gin.JOY_UP), ("down", gin.JOY_DOWN)):
        # Transportability (0x800) carries a hero past what stands in the way (0x42744).
        for keys, powers in ((0, 0), (3, 0), (0, 0x800)):
            same = 0
            print(f"--- {name}, keys={keys}, powers={powers:#x}")
            for obj_type in range(1, 0x40):
                if obj_type == int(MazeObjIds.PLAYERSTART):
                    continue
                outcome = _walk(obj_type, keys, delta, powers=powers)
                if outcome == "same":
                    same += 1
                elif outcome is not None:
                    bad += 1
                    print(f"  {_name(obj_type)}: {outcome}")
            print(f"  {same} types the same")
    # Pickups in particular circumstances, each compared with health, potions, progress, the
    # food run and the seed too.
    m = MazeObjIds
    cases = (
        ("poisoned food at 30 health", m.FOOD_DESTRUCTABLE, dict(picture=0x25ED, health=30)),
        ("the poison potion at 30 health", m.POT_DESTRUCTABLE, dict(picture=0x20FC, health=30)),
        ("random food on the diet", m.FOOD_DESTRUCTABLE, dict(picture=0x277B, trick=0x0D)),
        ("a tenth food in a row, solo", m.FOOD_DESTRUCTABLE, dict(eaten=9)),
        ("a tenth food in a row, with a party", m.FOOD_DESTRUCTABLE, dict(eaten=9, players=2)),
        ("a first food, with a party", m.FOOD_DESTRUCTABLE, dict(players=2)),
        # The picture picks the power a hidden potion offers (0x518E2); a hero who has it already
        # takes a potion instead, or with full pockets some points when alone (0x5191E-0x51994).
        *((f"hidden potion {kind}, the power held, pockets {pockets}, {party}", m.HIDDENPOT,
           dict(keys=6, potions=6 if pockets == "full" else 0, players=players, picture=0xA728 + 4 * kind,
                powers=0xFFFF & ~0x800))            # Transportability would carry the hero over it
          for kind in (0, 3) for pockets in ("full", "not full") for party, players in (("solo", 1), ("with a party", 2))),
        ("Repulse in a secret room", m.POWER_REPULSE, dict(maze=0x73)),
        ("a fake exit on DON'T BE FOOLED", m.EXIT, dict(fake=True, trick=0x0B)),
        ("a fake exit", m.EXIT, dict(fake=True)),
    )
    same = 0
    print("--- pickups")
    for name, obj_type, options in cases:
        keys = options.pop("keys", 0)
        outcome = _walk(int(obj_type), keys, gin.JOY_RIGHT, **options)
        if outcome == "same":
            same += 1
        else:
            bad += 1
            print(f"  {name}: {outcome}")
    print(f"  {same} of {len(cases)} the same")
    return bad


def scan() -> int:
    bad = 0
    hero = (10 << 5) | 10
    left = (10 << 5) | 9
    # A hidden potion needs a real picture.
    rom_skipped = {0x3D}
    for keys, powers in ((0, 0), (1, 0), (12, 0), (0, 0xFFFF)):
        limit, faults, rom_survived, our_survived = [], [], [], []
        for obj_type in range(1, 0x40):
            state = _state_with_hero(hero, keys=keys, powers=powers)
            # Exits and pads carry a marker picture, which ends the scan at 0x50C02.
            marker = obj_type in (int(MazeObjIds.EXIT), int(MazeObjIds.EXITTO6),
                                  int(MazeObjIds.TRANSPORTER))
            state.mobs.create(left, tile=0x8001 if marker else 0x0AFC, hpos=(9 * 16) << 7,
                              vpos=native_v(10 * 16) << 7, obj_type=obj_type)
            if obj_type not in rom_skipped:
                machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
                machine.call(0x50BB8, 0x4083A, hero, 0, count=1_500_000)
                if machine.fault_pc is not None:
                    faults.append((_name(obj_type), hex(machine.fault_pc)))
                elif not machine.halted:
                    limit.append(_name(obj_type))
                elif machine.picture(left):
                    rom_survived.append(_name(obj_type))
            scan_move_path_interactions(state, hero, 0)
            if state.mobs.picture[left]:
                our_survived.append(_name(obj_type))
        print(f"keys={keys} powers={powers:#x}")
        print("  ROM instruction limit:", limit)
        print("  ROM faults:", faults)
        print("  ROM record survived:", rom_survived)
        print("  gauntpy record survived:", our_survived)
        bad += len(limit) + len(faults) + (rom_survived != our_survived)
        # Real records never survive to loop, since the marker pictures stop first.
    # Tricks 1 and 2: landing beside acid or Death wins them on the spot (0x50C30-0x50C52).
    for trick, obj_type in ((1, MazeObjIds.MONST_ACID), (2, MazeObjIds.MONST_DEATH), (2, MazeObjIds.MONST_ACID)):
        state = _state_with_hero(hero)
        state.secret_trick_id = trick
        state.mobs.create(left, tile=0x0AFC, hpos=(9 * 16) << 7, vpos=native_v(10 * 16) << 7, obj_type=int(obj_type))
        machine = rom_exec.RomMachine.from_state(copy.deepcopy(state))
        machine.w8(0x904063, state.secret_player & 0xFF)
        machine.call(0x50BB8, 0x4083A, hero, 0, count=1_500_000)
        scan_move_path_interactions(state, hero, 0)
        rom, ours = machine.r8(0x904063), state.secret_player & 0xFF
        print(f"trick {trick} beside {_name(int(obj_type))}: winner ROM {rom:#x} gauntpy {ours:#x}")
        bad += rom != ours or not machine.halted
    return bad


def main() -> int:
    global _JOBS
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sweep", choices=("walk", "scan", "routes", "reflect", "exits", "shots", "landings",
                                          "pushes", "camera", "marches", "floors", "dragonaim"))
    parser.add_argument("--jobs", type=int, default=_JOBS,
                        help="worker processes for reflect; every case runs once whatever the count")
    args = parser.parse_args()
    _JOBS = max(1, args.jobs)
    sweep = {"walk": walk, "scan": scan, "routes": routes, "reflect": reflect, "exits": exits,
             "shots": shots, "landings": landings, "pushes": pushes, "camera": camera,
             "marches": marches, "floors": floors,
             "dragonaim": dragonaim}[args.sweep]
    return 1 if sweep() else 0


if __name__ == "__main__":
    raise SystemExit(main())
