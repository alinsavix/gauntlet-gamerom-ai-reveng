"""Call one routine at a time in the ROM and in gauntpy, from the same hand-changed state, and compare everything.

    python tools/routine_fuzz.py                                    # every routine below, about a minute
    python tools/routine_fuzz.py --flights 128 --first-seed 5000        # look further, on new seeds
    python tools/routine_fuzz.py --only shot_mob_collision,thief_target_calc
    python tools/routine_fuzz.py --replay 5003 737 4 --only thief_target_calc     # one trial again

``state_fuzz.py`` changes a state and plays on, so a branch is only met when a whole frame leads to it.
This one goes to the routine. A flight stops every so often; at each stop every routine in ``ROUTINES``
gets a few trials. A trial gives the fields the routine tests values at and around their limits, moves the
heroes, shots or monsters it measures from, picks arguments, calls the ROM's routine and gauntpy's,
compares all that ``game_run.py`` does and the result, and puts both sides back.

``_RANGES`` holds each field to values play gives it, but the values of one trial can still contradict
each other: a difference is a lead to read beside the ROM, not yet a fault. Every choice comes from the
flight's seed, the frame, the routine and the trial's number, so a run repeats exactly.
Needs GEX_ROM_DIR and the ROMs ``rom_exec.py`` needs.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib
import random
import re
import sys
import traceback
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import state_fuzz  # noqa: E402
from game_run import MONSTERS, Lockstep, Pilot  # noqa: E402
from jobs import default_jobs  # noqa: E402
from unicorn.m68k_const import UC_M68K_REG_A4, UC_M68K_REG_D4  # noqa: E402
from gauntpy.game import maze  # noqa: E402
from gauntpy.game.coords import mob_cell_of  # noqa: E402

_TRIALS = 6                 # of each routine at each stop
_STOPS = 4                  # in each flight
_EVERY = 137                # frames between stops, so that they fall on different parts of every cycle
_FROM = 600
_LAST_FRAME = 20000         # a flight that never meets its dragon or thief gives up here
_PILOTS = ("deep", "dragon", "thief", "tricks", "shoot", "rooms", "it", "walls")
_COUNT = 3_000_000          # instructions a routine may run

# Limits the ROM compares with, tried whatever the field.
_EDGES = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 31, 32, 33, 63, 64, 100, 119, 120, 121,
          127, 128, 199, 200, 201, 255, 256, 0x7FFF)
# The values play gives a field: (lowest, highest), or a list. A field not here takes only values the flight held.
_RANGES: dict[str, tuple[int, int] | list[int]] = {
    "anim_counter": (0, 40), "bonusmult": (1, 8), "coincount": (1, 40), "cyclic_wall_phase": [0, 1, 2],
    "cyclic_wall_timer": (0, 300), "damage_sample_count": (0, 10), "damage_sample_timer": (0, 61),
    "damage_total": (0, 400), "death_touch_timer": (0, 130), "dialog_once_flags": (0, 0xFFFF),
    "dizzy_timer": (0, 300), "dragon_anim_ctr": (0, 0x31), "dragon_facing": [0, 2, 4, 6],
    "dragon_fire_cooldown": (0, 40), "dragon_hits": (0, 8), "dragon_path_num": (0, 4),
    "dragon_state": [0, 1, 2, 3, 4, 5, 8, 9], "eeprom_write_timer": (0, 40000), "escape_timer": (0, 400),
    "exit_move_timer": (0, 300), "facing_dir": (0, 7), "forcefield_hurt_timer": (0, 130),
    "forcefield_step": (0, 7), "forcefield_step_timer": (0, 200), "frame_counter": (0, 0xFFFF),
    "frame_overflow": [0, 1, 2, 4, 8], "games_played_counter": [0, 1, 1799, 1800, 1801, 1999, 2000, 2001, 30000],
    "global_delay_timer": (0, 300), "health": [1, 2, 3, 8, 9, 10, 20, 49, 50, 51, 99, 100, 101, 199, 200, 201,
                                              500, 2000, 9998, 9999, 10000, 32767],
    "hurt_cooldown": [0, 6, 12, 18], "hurt_speech_timer": (0, 70), "invis_timer": (0, 300),
    "invuln_timer": (0, 300), "keysnum": (0, 12), "level_next_treasure": (0, 6), "level_players_active": (1, 4),
    "levelnum_current": (1, 1000), "maze_number": (5, 103), "maze_stride": (0, 40),
    "monster_generation_retry_timer": (0, 60), "monster_slowmo_timer": (0, 300),
    "monster_spawn_probability_bonus": (0, 30), "death_damage_counter": (0, 220),
    "player_fighting_dir": (0, 8), "player_lowhealth_spoken": [0, 1], "player_respawn_speech_timer": (-1, 3), "player_shooting": [0, -1], "player_tport_phase": (0, 47),
    "potionsnum": (0, 12), "powers": (0, 0x3FFF), "reflect_count": (0, 4), "repulse_timer": (0, 300),
    "score": [0, 1, 99, 1000, 16383, 16384, 16385, 99999, 123456, 1000000, 9999999], "secret_need_hint": [0, 1],
    "secret_player": (-1, 3), "secret_possible_counter": (0, 20), "secret_possible_start": (0, 20),
    "secret_trick_id": (0, 17), "secret_tricks_flags": [0, 1, 2, 3, 4, 5, 9, 10, 11, 0x7F, 0x80, 0x81, 0xFF],
    "sound_holdoff": (0, 3), "stundelay": (0, 60), "supershot": (0, 11), "thief_anim_counter": (0, 20),
    "thief_enter_time": (-1, 300), "thief_path_direction": (0, 7), "thief_pursuit_direction": (-1, 7),
    "tport_frame_counter": (-1, 60), "treas_mazerand_adder": (0, 10), "treas_mazerand_num": (104, 114),
    "treasure_timer": (0, 1900), "welcome_elapsed_frames": (0, 700),
}
_FIELDS = {field[1]: field for field in (
    *state_fuzz._FIELDS, ("state", "level_players_active", 0x904928, 2, 2), ("state", "level_next", 0x904B52, 2, 2),
    ("state", "thief_item_nextlevel", 0x904BAC, 4, 4))}


class _Pick:
    """What a routine's arguments are chosen from. A choice with nothing to choose is None: no trial."""

    def __init__(self, lockstep: Lockstep, rng: random.Random, hero: int) -> None:
        self.state, self.mobs, self.rng, self.hero = lockstep.state, lockstep.state.mobs, rng, hero
        self.slot = lockstep.state.players[hero].mob_slot

    def _one(self, choices):
        return self.rng.choice(choices) if choices else None

    def among(self, *choices: int) -> int:
        return self.rng.choice(choices)

    def upto(self, low: int, high: int) -> int:
        return self.rng.randint(low, high)

    def cell(self) -> int:
        return self.rng.randrange(0x20, 0x400)

    def of_type(self, *kinds: int) -> int | None:
        return self._one([cell for cell in range(0x20, 0x400) if self.mobs.link[cell] >> 10 in kinds])

    def object(self) -> int | None:
        heroes = {player.mob_slot for player in self.state.players}
        return self._one([cell for cell in range(0x20, 0x400) if self.mobs.picture[cell] and cell not in heroes])

    def monster(self) -> int | None:
        return self.of_type(*MONSTERS)

    def shot(self, channels: int = 12) -> int | None:
        return self._one([shot for shot in range(channels) if self.mobs.picture[shot + 1]])

    def shot_at_its_cell(self) -> tuple[int | None, ...]:
        shot = self.shot()
        return (None,) if shot is None else (mob_cell_of(self.mobs.hpos[shot + 1], self.mobs.vpos[shot + 1]), shot)

    def generator(self) -> tuple:
        cell = self._one([cell for cell in range(0x20, 0x400)
                          if 0x1C <= self.mobs.link[cell] >> 10 <= 0x2D and self.mobs.picture[cell] not in (0, 0x8000)])
        if cell is None:
            return (None,)
        kind = self.mobs.link[cell] >> 10
        return cell, (kind - 0x1C, kind), self.among(-1, 0, 1, 5, 31, 32, 100)

    def door(self) -> tuple:
        cell = self.of_type(0x0D, 0x0E)
        return (None,) if cell is None else (cell, self.hero, (self.mobs.link[cell] >> 10, _ROM_ONLY))

    def step(self) -> tuple:
        now, before = self.cell(), self.among(0, self.cell())
        return (before, now), (now, before)

    def landing(self) -> tuple:
        """A hero under way to somewhere."""
        under_way = (self.state.player_tport_phase[self.hero] >= 0
                     and self.state.player_tile_or_tport_dest[self.hero] >= 0x20)
        return (self.hero if under_way else None,)


_ROM_ONLY = object()        # gauntpy's routine has no such argument


class Routine(NamedTuple):
    """An argument that differs between the two sides is a pair, the ROM's first."""

    entry: int
    module: str
    args: Callable[[_Pick], tuple] = lambda pick: ()
    fields: str = ""
    moves: str = ""
    result: str = ""        # "word" or "truth": how D0 is compared; none where the ROM's is left over


def _hero(pick: _Pick) -> tuple:
    return (pick.hero,)


def _cell(pick: _Pick) -> tuple:
    return (pick.cell(),)


def _hero_slot(pick: _Pick) -> tuple:
    return (pick.slot,)


ROUTINES = {
    # the dragon
    "dragon_choose_move_direction": Routine(0x53E4A, "dragon", lambda p: (p.state.dragon_seg_mob_ids[0] or None,),
                                            "dragon_facing", "hero head"),
    "main_handle_dragon": Routine(0x54454, "dragon", fields="dragon_facing dragon_anim_ctr dragon_state "
                                  "dragon_path_num dragon_fire_cooldown", moves="hero head"),
    "dragon_shot_hit": Routine(0x54112, "dragon", lambda p: (
        p.among(*p.state.dragon_seg_mob_ids) + p.among(0, 0x800) if p.state.dragon_seg_mob_ids[0] else None, p.hero),
        "dragon_anim_ctr dragon_state dragon_path_num dragon_hits dragon_facing"),
    "dragon_player_proximity": Routine(0x549EA, "shot_damage", _Pick.step, "dragon_anim_ctr dragon_state"),
    # shots
    "main_handle_shots": Routine(0x474F6, "shots", fields="reflect_count anim_counter stundelay", moves="shots input"),
    "shot_mob_collision": Routine(0x40906, "shot_collision", _Pick.shot_at_its_cell, moves="shots", result="word"),
    "shot_reflect_calc": Routine(0x53818, "shot_collision", lambda p: (p.object(), p.shot(4)),
                                 "reflect_count shothit_dist_H shothit_dist_V collision_dist_H collision_dist_V",
                                 "shots", "word"),
    "resolve_shot_hit": Routine(0x4AF50, "shot_damage", lambda p: (p.object(), p.shot()),
                                "health supershot reflect_count powers bonusmult invuln_timer shothit_dist_H "
                                "shothit_dist_V secret_trick_id stundelay", "shots", "truth"),
    "shot_impact_spawn": Routine(0x47DAE, "shot_effects", lambda p: (p.object(), p.shot()), moves="shots"),
    "playfield_showscore": Routine(0x49498, "shot_effects", lambda p: (p.object(), p.upto(0, 7))),
    "wall_crumble": Routine(0x5303A, "shot_effects", lambda p: (p.object(), p.upto(1, 5))),
    "tport_cycle_start": Routine(0x47C0E, "shot_effects", lambda p: (p.object(), p.upto(-1, 3))),
    "monster_create_shot": Routine(0x490DC, "monster_shooting", lambda p: (p.monster(), p.upto(0, 7), p.upto(5, 8)),
                                   moves="near"),
    "player_create_shot": Routine(0x53666, "players", _hero, "facing_dir powers supershot", "hero"),
    # doors, walls, exits and the level's objects
    "main_open_doors": Routine(0x45C00, "maze_objects"),
    "door_open_start": Routine(0x51E80, "player_items", _Pick.door),
    "open_timed_doors": Routine(0x47FAC, "maze_objects"),
    "main_walls_cyclic_move": Routine(0x5E62A, "maze_objects", fields="cyclic_wall_timer cyclic_wall_phase"),
    "main_walls_random_move": Routine(0x5E41A, "maze_objects", fields="random_wall_timer random_wall_current "
                                      "random_wall_low_mark random_wall_target"),
    "main_cycle_tport_and_ffield": Routine(0x40528, "maze_objects", fields="forcefield_step forcefield_step_timer"),
    "maze_convert_walls_to_exits": Routine(0x5E80C, "player_items"),
    "pf_isff": Routine(0x5FC5E, "maze_objects", _cell, result="truth"),
    "main_exit_move": Routine(0x5287C, "exits", fields="exit_move_timer"),
    "maze_addrandompickups": Routine(0x43F68, "maze", lambda p: (p.upto(0, 1),),
                                     "level_next_potion levelnum_current monster_spawn_probability_bonus "
                                     "level_players_active", "difficulty"),
    "maze_randomplace": Routine(0x42E9A, "maze", lambda p: (p.upto(0x2E, 0x36),)),
    "maze_scan_objects": Routine(0x43D8C, "maze", lambda p: (p.upto(-1, 3),)),
    "maze_place_object_types": Routine(0x5E7A6, "maze", lambda p: (p.among(*range(4, 16), 0x34, 0x35, 0x36),)),
    "maze_tile_write_at": Routine(0x4631C, "maze", lambda p: (p.cell(), p.upto(1, 0x3B), 1)),
    "maze_place_object": Routine(0x45E40, "maze", lambda p: (p.cell(), p.upto(1, 0x3B), 1)),
    # movement and transports
    "mob_probe_up": Routine(0x406B6, "mob_probes", _hero_slot, moves="hero near", result="word"),
    "mob_probe_down": Routine(0x40732, "mob_probes", _hero_slot, moves="hero near", result="word"),
    "mob_probe_left": Routine(0x4083A, "mob_probes", _hero_slot, moves="hero near", result="word"),
    "mob_probe_right": Routine(0x408A0, "mob_probes", _hero_slot, moves="hero near", result="word"),
    "player_try_move": Routine(0x41BF0, "player_movement", lambda p: (
        p.hero, p.upto(1, 8), p.among(0, 0x10, 0x20, 0x40, 0x80, 0x50, 0x90, 0x60, 0xA0)), moves="hero near"),
    "mob_collision_test": Routine(0x52192, "player_movement", lambda p: (p.object(), p.hero),
                                  "player_fighting_dir anim_counter invuln_timer powers health", "near"),
    "player_tile_interact": Routine(0x511AC, "player_items", lambda p: (p.object(), p.hero),
                                    "health keysnum potionsnum powers supershot invuln_timer secret_trick_id "
                                    "secret_tricks_flags levelnum_current thief_item_nextlevel bonusmult",
                                    "near", "truth"),
    "main_move_players": Routine(0x4A53A, "players", fields="state_timer anim_counter stundelay player_shooting "
                                 "player_fighting_dir invuln_timer forcefield_hurt_timer dizzy_timer invis_timer "
                                 "repulse_timer hurt_cooldown frame_counter powers facing_dir escape_timer health",
                                 moves="input near nudge"),
    "nearby_mob_clearance_test": Routine(0x50D14, "player_transport", lambda p: (p.cell(), p.upto(0, 4)),
                                         moves="near", result="truth"),
    "tport_check_dest": Routine(0x50ADE, "player_transport", lambda p: (p.cell(), p.hero), moves="near"),
    "tport_player_move": Routine(0x50662, "player_transport", _Pick.landing, "player_tport_phase", "hero near"),
    "handle_tport": Routine(0x47CFE, "player_transport", lambda p: (p.object(), p.hero)),
    "tile_on_screen_test": Routine(0x5E584, "player_transport", _cell, moves="scroll", result="truth"),
    "tile_near_screen_test": Routine(0x5E5D8, "dragon", _cell, moves="scroll", result="truth"),
    "main_scroll_playfield": Routine(0x46CAA, "camera", fields="player_tport_phase", moves="hero scroll"),
    # heroes' lives and powers
    "main_health_countdown": Routine(0x466F6, "player_lifecycle",
                                     fields="health frame_counter global_delay_timer invuln_timer powers"),
    "main_handle_death": Routine(0x4664C, "player_lifecycle",
                                 fields="forcefield_hurt_timer death_touch_timer health"),
    "player_damage_sample_update": Routine(0x50E34, "player_lifecycle", _hero,
                                           "damage_sample_timer damage_total health damage_sample_count"),
    "speech_welcome": Routine(0x48754, "player_lifecycle", _hero, "welcome_elapsed_frames"),
    "player_lowhealth": Routine(0x487CA, "player_lifecycle", _hero, "powers player_lowhealth_spoken player_respawn_speech_timer"),
    "player_resetcounters": Routine(0x43360, "player_lifecycle", _hero),
    "player_start_inner": Routine(0x48BEC, "player_lifecycle", _hero, "level_players_active"),
    "player_join_finalize": Routine(0x48A36, "player_lifecycle", _hero, "levelnum_current"),
    "show_continue_prompt": Routine(0x44C7E, "player_lifecycle", fields="levelnum_current"),
    "setup_infopanel": Routine(0x452D0, "player_lifecycle", lambda p: (p.upto(-1, 3),), "health score"),
    "player_coindrop": Routine(0x488CA, "session", _hero, "health coincount bonusmult"),
    "player_give_item_with_message": Routine(0x4C72A, "player_items", lambda p: (p.hero, p.upto(0, 9)), "powers",
                                             "hero"),
    "main_handle_potions": Routine(0x46FEA, "potions", fields="potionsnum dragon_anim_ctr dragon_state",
                                   moves="input near"),
    "player_death_sequence": Routine(0x49DE6, "player_names", _hero, "state_timer score"),
    "highscore_check": Routine(0x49D0E, "player_names", _hero, "games_played_counter score coincount health"),
    # monsters and generators
    "main_move_monsters": Routine(0x49034, "monsters", fields="monster_slowmo_timer frame_counter levelnum_current "
                                  "monster_generation_retry_timer", moves="near nudge states"),
    "monster_playerhit": Routine(0x495A6, "monster_contact", lambda p: ((p.slot, p.hero), p.monster()),
                                 "health powers invuln_timer death_touch_timer death_damage_counter "
                                 "hurt_cooldown secret_trick_id secret_tricks_flags", "near"),
    "player_hurt_speech_timer": Routine(0x49A98, "monster_contact", _hero, "hurt_speech_timer health"),
    "death_damage_accumulate": Routine(0x49A3C, "shot_damage", lambda p: (p.hero, p.monster(), p.among(3, 4, 25)),
                                       "death_damage_counter"),
    "tile_occupancy_test": Routine(0x48F12, "monster_spawning", _cell, moves="near", result="truth"),
    "handle_generate": Routine(0x492C0, "monster_spawning", _Pick.generator,
                               "frame_overflow monster_spawn_probability_bonus levelnum_current", "near"),
    "update_monster_spawn_bonus_from_score_per_coin": Routine(
        0x48B58, "level_transitions", fields="score coincount monster_spawn_probability_bonus"),
    # the thief
    "calc_direction": Routine(0x510FC, "thief", lambda p: (p.cell(), p.cell()), moves="wraps", result="word"),
    "main_thief_anim": Routine(0x4E8DC, "thief", fields="thief_mode thief_speed thief_pursuit_direction "
                               "thief_pursuit_player thief_path_direction escape_timer thief_anim_counter potionsnum "
                               "keysnum powers bonusmult", moves="thief nudge near"),
    "main_start_thief": Routine(0x4DEB8, "thief", fields="thief_enter_time thief_mode", moves="near"),
    "thief_setup": Routine(0x4E432, "thief", fields="levelnum_current thief_victim score powers coincount potionsnum "
                           "keysnum thief_item_nextlevel mugger_item_nextlevel"),
    "thief_target_calc": Routine(0x4DFF6, "thief", fields="powers potionsnum keysnum bonusmult health score"),
    "thief_timer_set": Routine(0x4E4D8, "thief", fields="thief_victim levelnum_current health"),
    "thief_compute_path": Routine(0x4F912, "thief", fields="thief_mode thief_path_direction", moves="thief"),
    "thief_find_aligned_shooter": Routine(0x4FCF0, "thief", fields="thief_path_direction", moves="thief shots",
                                          result="word"),
    "thief_steal_from_player": Routine(0x4E1FE, "thief", _hero, "powers potionsnum keysnum bonusmult health "
                                       "thief_mode levelnum_current", "thief"),
    "thief_remove_and_drop_loot": Routine(0x4F5C8, "thief", lambda p: (
        p.among(-1, p.hero), p.among(0, p.state.thief_current_pos)), "thief_mode", "thief"),
    "thief_handle_tile_collision": Routine(0x4F742, "thief", lambda p: (p.object(),),
                                           "thief_mode thief_pursuit_player", "thief near"),
    "thief_exit": Routine(0x4E122, "thief", fields="thief_mode thief_enter_time", moves="thief"),
    "thief_track_victim_move": Routine(0x4E630, "thief", lambda p: (p.cell(), p.hero), "thief_victim", "thief"),
    "thief_begin_dodge": Routine(0x4E1B8, "thief", fields="thief_mode"),
    "thief_end_dodge": Routine(0x4E172, "thief", fields="thief_mode"),
    "tport_route_connect": Routine(0x4E684, "thief", lambda p: (p.of_type(0x3E), p.of_type(0x3E), p.cell())),
    "path_grid_get_direction": Routine(0x5103E, "thief", _cell, result="word"),
    # scores, messages and sound
    "main_score_update": Routine(0x4715E, "score", fields="player_tport_phase tport_frame_counter"),
    "main_score_display": Routine(0x457C0, "score", fields="health frame_counter score bonusmult state_timer"),
    "draw_player_health": Routine(0x459A2, "score", _hero, "health bonusmult invuln_timer state_timer frame_counter"),
    "draw_player_score": Routine(0x45940, "score", _hero, "score"),
    "player_add_score_with_mult": Routine(0x5214C, "score", lambda p: (
        p.hero, p.among(0, 1, 10, 100, 500, 1000, 2000, 30000, 65535)), "score bonusmult health"),
    "player_inv_update": Routine(0x45ACA, "score", _hero, "keysnum potionsnum powers"),
    "player_it_label_set": Routine(0x45866, "score", _hero),
    "dialog_position_box": Routine(0x4CB50, "score", _hero, "player_tport_phase", "hero scroll"),
    "dialog_first_encounter": Routine(0x4C440, "score", lambda p: (p.hero, 1 << p.upto(0, 31), p.among(*_EDGES)),
                                      "dialog_once_flags dialog_first_encounter_flags", "hero"),
    "main_msgbox_countdown": Routine(0x4CCBC, "score", fields="global_delay_timer"),
    "main_update_sound": Routine(0x4AE20, "sound", fields="sound_holdoff"),
    "sound_play": Routine(0x4AD76, "sound", lambda p: (p.upto(0, 0xFF),), "sound_holdoff"),
    "enqueue_sound": Routine(0x4ADD6, "sound", lambda p: (p.upto(1, 0xFF),)),
    # secret rooms, treasure rooms and the way between levels
    "secret_check": Routine(0x486FE, "secret_rooms", fields="secret_player secret_trick_id secret_possible_counter "
                            "secret_possible_start levelnum_current secret_need_hint secret_tricks_flags"),
    "secret_check_winner": Routine(0x4D1A4, "secret_rooms", fields="secret_trick_id secret_tricks_flags",
                                   result="truth"),
    "main_treasure_timer": Routine(0x4D29E, "treasure_rooms",
                                   fields="treasure_timer levelnum_current level_next_treasure global_delay_timer"),
    "remove_dying_player_sprites": Routine(0x489B8, "treasure_rooms", _hero),
    "show_level_end_bonus_screen": Routine(0x4D476, "treasure_rooms", fields="health score level_next maze_next "
                                           "bonusmult secret_trick_id treasure_timer"),
    "level_splash": Routine(0x4BE24, "level_transitions", fields="levelnum_current level_next_treasure"),
    "maze_checknum": Routine(0x52ECA, "level_transitions", fields="maze_next level_next mazenum_current "
                             "levelnum_current level_next_treasure treas_mazerand_num treas_mazerand_adder maze_stride "
                             "maze_number"),
    "player_exit_sequence": Routine(0x52B40, "level_transitions", lambda p: (
        p.hero, p.state.exit_slots[0] if p.state.exit_slots else None, p.among(0x10, 0x11)),
        "levelnum_current level_next maze_next level_players_active treas_mazerand_num treas_mazerand_adder "
        "level_next_treasure maze_stride secret_trick_id"),
    "eeprom_periodic_write": Routine(0x431EE, "eeprom", fields="eeprom_write_timer"),
}
for _name, _routine in ROUTINES.items():
    if _unknown := set(_routine.fields.split()) - _FIELDS.keys():
        raise ValueError(f"{_name}: no such field as {sorted(_unknown)}")


def _function(name: str):
    module = ROUTINES[name].module
    return getattr(importlib.import_module(
        "gauntpy.game.maze" if module == "maze" else f"gauntpy.game.subsystems.{module}"), name)


class _Moves:
    """The kinds of move a routine asks for: each is made in gauntpy's state, then copied to the ROM."""

    def __init__(self, lockstep: Lockstep, rng: random.Random) -> None:
        self.lockstep, self.rng = lockstep, rng
        self.state, self.mobs = lockstep.state, lockstep.state.mobs
        self.heroes = [player.mob_slot for player in self.state.players if player.mob_slot >= 0x20]

    def _put(self, slot: int, across: int, down: int) -> None:
        for words, value in ((self.mobs.hpos, across), (self.mobs.vpos, down)):
            words[slot] = (value & 0x1FF) << 7 | words[slot] & 0x7F

    def _shift(self, slot: int, pixels: int) -> None:
        self._put(slot, (self.mobs.hpos[slot] >> 7) + self.rng.randint(-pixels, pixels),
                  (self.mobs.vpos[slot] >> 7) + self.rng.randint(-pixels, pixels))

    def hero(self) -> None:
        """Anywhere in the maze, half the time within a step of a column's line."""
        across = self.rng.randrange(512)
        if self.rng.random() < 0.5:
            across = self.rng.randrange(32) * 16 + self.rng.randint(-9, 1)
        self._put(self.rng.choice(self.heroes), across, self.rng.randrange(512))

    def nudge(self) -> None:
        self._shift(self.rng.choice(self.heroes), 8)

    def near(self) -> None:
        """Half the objects within three cells of a hero, by up to nine pixels."""
        row, column = divmod(self.rng.choice(self.heroes), 0x20)
        for cell in range(0x20, 0x400):
            if (self.mobs.picture[cell] not in (0, 0x8000, 0x8001) and cell not in self.heroes
                    and abs((cell >> 5) - row) < 4 and abs((cell & 0x1F) - column) < 4 and self.rng.random() < 0.5):
                self._shift(cell, 9)

    def head(self) -> None:
        if head := self.state.dragon_seg_mob_ids[0]:
            self._put(head, self.rng.randrange(512), self.rng.randrange(512))

    def thief(self) -> None:
        if self.state.thief_current_pos:
            self._shift(self.state.thief_current_pos, 10)

    def shots(self) -> None:
        """Every shot, to within fourteen pixels of some object."""
        objects = [cell for cell in range(0x20, 0x400) if self.mobs.picture[cell]]
        for shot in range(1, 13):
            if self.mobs.picture[shot]:
                cell = self.rng.choice(objects)
                self._put(shot, (cell & 0x1F) * 16 - 4 + self.rng.randint(-14, 14),
                          (0x3E0 - (cell & 0x3E0)) // 2 + self.rng.randint(-14, 14))

    def states(self) -> None:
        for cell in range(0x20, 0x400):
            if self.mobs.link[cell] >> 10 in MONSTERS and self.rng.random() < 0.3:
                self.mobs.set_state(cell, self.rng.randrange(64))

    def scroll(self) -> None:
        self.state.scroll_x, self.state.scroll_y = x, y = self.rng.randrange(512), self.rng.randrange(512)
        for address, word in ((0x904008, x), (0x90400A, y), (0x904AC2, x - 8 << 7), (0x904AC4, 0x108 - y << 7)):
            self.lockstep.machine.w16(address, word & 0xFFFF)

    def input(self) -> None:
        for index in range(4):
            word = self.rng.choice(state_fuzz._STICKS)
            word &= ~(2 if self.rng.random() < 0.4 else 0) & ~(1 if self.rng.random() < 0.4 else 0)
            self.state.player_input_raw[index] = word
            for port in (0x904920, 0x803000):
                self.lockstep.machine.w16(port + 2 * index, word)

    def difficulty(self) -> None:
        settings = self.state.game_settings & ~0xE0 | self.rng.randrange(8) << 5
        state_fuzz._put(self.lockstep, _FIELDS["game_settings"], 0, settings)

    def wraps(self) -> None:
        flags = self.rng.randrange(4) << 4
        self.state.level_flags_4 = self.state.level_flags_4 & ~0x30 | flags
        self.state.wrap_h, self.state.wrap_v = bool(flags & maze.LFLAG4_WRAP_H), bool(flags & maze.LFLAG4_WRAP_V)
        self.lockstep.machine.cpu.mem_write(0x90491F, bytes([self.state.level_flags_4]))


def _value(rng: random.Random, name: str, held: list[int]) -> int | None:
    """One the flight held, or one from the field's range, its ends and the ROM's usual limits most of all."""
    known = _RANGES.get(name)
    if name == "coincount":
        held = [coins for coins in held if coins]       # 0 is a hero who has not joined: the ROM divides by the total
    if known is None or held and rng.random() < 0.3:
        return rng.choice(held) if held else None
    if isinstance(known, list):
        return rng.choice(known)
    low, high = known
    return rng.choice((rng.randint(low, high), rng.randint(low, high), min(max(rng.choice(_EDGES), low), high),
                       min(high, low + rng.randrange(4)), max(low, high - rng.randrange(4))))


def _change(lockstep: Lockstep, rng: random.Random, routine: Routine, hero: int, held) -> list[str]:
    done, moves = [], _Moves(lockstep, rng)
    for move in routine.moves.split():
        if rng.random() < 0.8:
            getattr(moves, move)()
            done.append(move)
    state_fuzz._copy_board(lockstep)
    for name in routine.fields.split():
        field = _FIELDS[name]
        values = state_fuzz._values(lockstep.state, field)
        value = _value(rng, name, held.get(field[:2], []))
        if value is not None and rng.random() < 0.65:
            index = hero if len(values) == 4 else rng.randrange(len(values))
            state_fuzz._put(lockstep, field, index, value)
            done.append(f"{name}[{index}]={int(value):#x}")
    return done


def _trial(lockstep: Lockstep, name: str, rng: random.Random, held) -> tuple[list[str], list[str]] | None:
    """What one trial changed and the differences after it, or None where it had nothing to call with."""
    routine, state = ROUTINES[name], lockstep.state
    hero = rng.choice([player.index for player in state.players if player.mob_slot >= 0x20])
    done = _change(lockstep, rng, routine, hero, held)
    args = routine.args(_Pick(lockstep, rng, hero))
    if None in args:
        return None
    rom = [arg[0] if isinstance(arg, tuple) else arg for arg in args]
    ours = [arg[1] if isinstance(arg, tuple) else arg for arg in args]
    ours = [arg for arg in ours if arg is not _ROM_ONLY]
    done.append(f"called with {', '.join(f'{arg:#x}' for arg in rom)}")
    lockstep.rom_sounds.clear()
    lockstep.python_sounds.clear()
    # What two callers leave in registers the routine reads: player_try_move's, and the thief's probe (0x4EE30).
    lockstep.machine.cpu.reg_write(UC_M68K_REG_A4, 0x903000)
    lockstep.machine.cpu.reg_write(UC_M68K_REG_D4, rom[0] if rom else 0)
    d0 = lockstep.machine.call(routine.entry, *rom, count=_COUNT) & 0xFFFF
    if not lockstep.machine.halted:
        return done, ["the ROM routine did not return"]
    try:
        result = _function(name)(state, *ours)
        found = lockstep.differences()
    except Exception as error:                                          # a fault is a difference
        where = traceback.extract_tb(error.__traceback__)[-1]
        return done, [f"{type(error).__name__}: {error} ({Path(where.filename).name}:{where.lineno})"]
    if routine.result == "word" and int(result) & 0xFFFF != d0 or routine.result == "truth" and bool(result) != bool(d0):
        found = [*found, f"result: ROM {d0:#x} PY {result!r}"]
    return done, found


def _wanted(kind: str, state) -> bool:
    if state.game_mode or not any(player.mob_slot >= 0x20 for player in state.players):
        return False
    return {"dragon": state.dragon_seg_mob_ids[0], "thief": state.thief_current_pos}.get(kind, 1) != 0


def fly(seed: int, stops: int = _STOPS, names: tuple[str, ...] = tuple(ROUTINES),
        only: tuple[int, int] | None = None) -> tuple[Counter, dict[tuple[str, str], list]]:
    """One flight: each routine's trials, and for each kind of difference how often and the first trial with it."""
    pilot_kind = _PILOTS[seed % len(_PILOTS)]
    options = {pilot_kind: True, "deep": True}
    if pilot_kind == "rooms":
        options["secret"] = True
    lockstep, ran, bad = Lockstep(seed), Counter(), {}
    pilot = Pilot(random.Random(seed), random.Random(seed).randint(2, 4), **options)
    held: dict[tuple, set[int]] = defaultdict(set)
    try:
        for frame in range(1, _LAST_FRAME + 1):
            raw, due = pilot.inputs(frame, lockstep.state)
            for player in due:
                lockstep.coin(player)
            lockstep.step(raw)
            pilot.warp(lockstep, frame)
            state = lockstep.state
            if frame % 7 == 0 and state.game_mode >= 0:
                for field in _FIELDS.values():
                    held[field[:2]].update(state_fuzz._values(state, field))
            if (frame < _FROM or frame % _EVERY or not _wanted(pilot_kind, state) or only and frame != only[0]
                    or lockstep.differences()):
                continue
            registers, kept = lockstep.machine.cpu.context_save(), state_fuzz._keep(lockstep)
            pool = {name: sorted(values, key=int) for name, values in held.items()}
            for name in names:
                for trial in range(_TRIALS) if only is None else [only[1]]:
                    outcome = _trial(lockstep, name, random.Random(f"{seed}/{frame}/{name}/{trial}"), pool)
                    state_fuzz._put_back(lockstep, kept)
                    lockstep.machine.cpu.context_restore(registers)
                    if outcome is None:
                        continue
                    ran[name] += 1
                    done, found = outcome
                    if only:
                        print(f"{name}: {'; '.join(done)}", *(found or ["no difference"]), sep="\n    ")
                    if found:
                        kind = re.sub(r"0x[0-9a-fA-F]+|\d+", "#", found[0])
                        entry = bad.setdefault((name, kind), [0, f"--replay {seed} {frame} {trial} --only {name}: "
                                                                 f"{'; '.join(done)}\n    {found[:4]}"])
                        entry[0] += 1
            stops -= 1
            if not stops or only:
                break
    finally:
        lockstep.close()
    return ran, bad


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--flights", type=int, default=48)
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--stops", type=int, default=_STOPS, help="stops in each flight")
    parser.add_argument("--only", help="routines to call, separated by commas")
    parser.add_argument("--replay", type=int, nargs=3, metavar=("SEED", "FRAME", "TRIAL"))
    parser.add_argument("--jobs", type=int, default=default_jobs())
    args = parser.parse_args()
    names = tuple(args.only.split(",")) if args.only else tuple(ROUTINES)
    if args.replay:
        seed, frame, trial = args.replay
        return 1 if fly(seed, 1, names, (frame, trial))[1] else 0
    ran, bad = Counter(), {}
    seeds = range(args.first_seed, args.first_seed + args.flights)
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        for trials, found in pool.map(fly, seeds, [args.stops] * len(seeds), [names] * len(seeds)):
            ran += trials
            for key, (count, line) in found.items():
                bad.setdefault(key, [0, line])[0] += count
    for (name, _kind), (count, line) in sorted(bad.items()):
        print(f"{name}: {count} times, first {line}")
    if missing := [name for name in names if not ran[name]]:
        print(f"never called: {', '.join(missing)}")
    print(f"{ran.total()} trials of {len(ran)} routines, {sum(count for count, _ in bad.values())} with a difference")
    return 1 if bad or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
