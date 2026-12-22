"""The ROM/Python audit must classify every callable entry exactly once."""

from __future__ import annotations

import csv
from dataclasses import fields
import importlib
from pathlib import Path
import re
import subprocess

from gauntpy.game.state import GameState


ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "doc" / "generated" / "callable_contract_coverage.csv"
CROSSWALK = ROOT / "gauntpy" / "ROM_FUNCTION_AUDIT.csv"
FUNCTION_INDEX = ROOT / "doc" / "07_function_index.md"
DATA_REFERENCE = ROOT / "doc" / "05_data_reference.md"

MISSING = set()
PARTIAL = set()
OMITTED = {
    0x40000, 0x40006, 0x4000C, 0x40012, 0x40018, 0x4001E, 0x40024,
    0x40030, 0x40048, 0x40054, 0x400DE, 0x400E4, 0x400EA, 0x400F0,
    0x400F6, 0x40140, 0x4014C,
    0x43826,
    0x56E58, 0x56E6E, 0x56E84, 0x56E90, 0x56E98, 0x56EAA,
    0x42598, 0x425B4, 0x5DE44, 0x5DED4, 0x5E542,
    0x5E5D2, 0x5EA26, 0x5EAC2, 0x5F598, 0x5F772, 0x5FC56,
    0x5554E, 0x555C4, 0x5F644,
    0x449CC, 0x5317C,
    0x45BE8, 0x5FD58, 0x5FD64, 0x5FD6A,
}


def _inventory_addresses() -> set[int]:
    with INVENTORY.open(newline="", encoding="utf-8") as handle:
        return {int(row["address"], 16) for row in csv.DictReader(handle)}


def _addressed_names(
    path: Path, name_column: int, *, all_names: bool = False,
) -> dict[int, set[str]]:
    names: dict[int, set[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = line.split("|")
        if len(cells) <= name_column:
            continue
        address = cells[1].strip()
        if not re.fullmatch(r"0x[0-9A-Fa-f]+", address):
            continue
        found = re.findall(r"`([^`]+)`", cells[name_column])
        if found:
            names.setdefault(int(address, 16), set()).update(
                found if all_names else found[:1]
            )
    return names


def test_every_callable_has_exactly_one_audit_class():
    inventory = _inventory_addresses()
    exceptions = MISSING | PARTIAL | OMITTED

    assert len(inventory) == 322
    assert not (MISSING & PARTIAL)
    assert not (MISSING & OMITTED)
    assert not (PARTIAL & OMITTED)
    assert exceptions <= inventory
    assert len(inventory - exceptions) == 278


def test_crosswalk_matches_the_callable_inventory_and_class_totals():
    with CROSSWALK.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 322
    assert {int(row["address"], 16) for row in rows} == _inventory_addresses()
    assert len({row["rom_name"] for row in rows}) == 322
    assert {
        status: sum(row["status"] == status for row in rows)
        for status in {"complete", "partial", "unnecessary", "missing_gameplay"}
    } == {
        "complete": 278,
        "partial": 0,
        "unnecessary": 44,
        "missing_gameplay": 0,
    }


def test_crosswalk_names_match_canonical_function_index():
    canonical = _addressed_names(FUNCTION_INDEX, 2)
    with CROSSWALK.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert all(int(row["address"], 16) in canonical for row in rows)
    assert not [
        (row["address"], row["rom_name"], sorted(canonical[int(row["address"], 16)]))
        for row in rows
        if row["rom_name"] not in canonical[int(row["address"], 16)]
    ]


def test_direct_python_ports_keep_canonical_function_names():
    direct_ports = {
        0x40A78: ("gauntpy.game.subsystems.shot_collision", "shot_collision_candidate_core"),
        0x414A4: ("gauntpy.game.subsystems.monster_state", "monster_update_anim_tile"),
        0x41B16: ("gauntpy.game.subsystems.monster_shooting", "find_unused_shot"),
        0x41B52: ("gauntpy.game.subsystems.monster_shooting", "monster_shooter_in_view"),
        0x41B7E: ("gauntpy.game.subsystems.monster_movement", "apply_direction_from_delta"),
        0x41BF0: ("gauntpy.game.subsystems.player_movement", "player_try_move"),
        0x41C30: ("gauntpy.game.subsystems.player_movement", "player_try_move_core"),
        0x425D0: ("gauntpy.game.subsystems.player_movement", "probe_up"),
        0x4260C: ("gauntpy.game.subsystems.player_movement", "probe_down"),
        0x426D4: ("gauntpy.game.subsystems.player_movement", "probe_left"),
        0x4270C: ("gauntpy.game.subsystems.player_movement", "probe_right"),
        0x4526A: ("gauntpy.game.subsystems.display", "maze_show"),
        0x45940: ("gauntpy.game.subsystems.score", "draw_player_score"),
        0x459A2: ("gauntpy.game.subsystems.score", "draw_player_health"),
        0x46F56: ("gauntpy.game.subsystems.camera", "set_scroll_pos"),
        0x47C0E: ("gauntpy.game.subsystems.shot_effects", "tport_cycle_start"),
        0x47DAE: ("gauntpy.game.subsystems.shot_effects", "shot_impact_spawn"),
        0x488CA: ("gauntpy.game.subsystems.session", "player_coindrop"),
        0x49498: ("gauntpy.game.subsystems.shot_effects", "playfield_showscore"),
        0x495A6: ("gauntpy.game.subsystems.monster_contact", "monster_playerhit"),
        0x49A98: ("gauntpy.game.subsystems.monster_contact", "player_hurt_speech_timer"),
        0x49D0E: ("gauntpy.game.subsystems.player_names", "highscore_check"),
        0x49DE6: ("gauntpy.game.subsystems.player_names", "player_death_sequence"),
        0x4A124: ("gauntpy.game.subsystems.score", "attract_highscores"),
        0x4A2CA: ("gauntpy.game.subsystems.score", "draw_player_initials_entry"),
        0x4C9A2: ("gauntpy.game.subsystems.score", "demo_message_show"),
        0x4CB50: ("gauntpy.game.subsystems.score", "dialog_position_box"),
        0x4CD1C: ("gauntpy.game.subsystems.attract", "load_legend_page"),
        0x4D1A4: ("gauntpy.game.subsystems.secret_rooms", "secret_check_winner"),
        0x4D900: ("gauntpy.game.subsystems.level_state", "player_activecount"),
        0x4E7C0: ("gauntpy.game.subsystems.player_transport", "tport_find_id"),
        0x50BB8: ("gauntpy.game.subsystems.player_transport", "scan_move_path_interactions"),
        0x51E80: ("gauntpy.game.subsystems.player_items", "door_open_start"),
        0x5214C: ("gauntpy.game.subsystems.score", "player_add_score_with_mult"),
        0x52192: ("gauntpy.game.subsystems.player_movement", "mob_collision_test"),
        0x52B40: ("gauntpy.game.subsystems.level_transitions", "player_exit_sequence"),
        0x5303A: ("gauntpy.game.subsystems.shot_effects", "wall_crumble"),
        0x540E8: ("gauntpy.game.subsystems.dragon", "dragon_find_free_shot_slot"),
        0x545FA: ("gauntpy.game.subsystems.dragon", "dragon_head_pose_update"),
        0x54748: ("gauntpy.game.subsystems.dragon", "dragon_fire_setup"),
        0x5496E: ("gauntpy.game.subsystems.dragon", "dragon_setup_segments"),
        0x549EA: ("gauntpy.game.subsystems.shot_damage", "dragon_player_proximity"),
        0x54BE0: ("gauntpy.game.subsystems.player_names", "secret_code_build"),
        0x54EC6: ("gauntpy.game.subsystems.player_names", "secret_getname"),
        0x54FE8: ("gauntpy.game.subsystems.player_names", "secret_name_entry_update"),
        0x55440: ("gauntpy.game.subsystems.player_names", "name_entry_step_char"),
        0x5E57E: ("gauntpy.game.subsystems.monster_spawning", "tile_on_screen_d4"),
        0x5E584: ("gauntpy.game.subsystems.player_transport", "tile_on_screen_test"),
        0x5E5D8: ("gauntpy.game.subsystems.dragon", "tile_near_screen_test"),
        0x5EA2E: ("gauntpy.game.subsystems.maze_objects", "pf_isblankfloor"),
        0x5F31E: ("gauntpy.game.playfield", "pf_replace"),
        0x5F7C0: ("gauntpy.game.subsystems.maze_objects", "maze_doors_setup"),
        0x5F7F0: ("gauntpy.game.subsystems.maze_objects", "pf_door_update_surrounding_xy"),
        0x5F876: ("gauntpy.game.subsystems.maze_objects", "pf_door_draw_xy"),
        0x5FDE0: ("gauntpy.game.subsystems.monster_spawning", "supersorc_place"),
    }
    canonical = _addressed_names(FUNCTION_INDEX, 2)
    with CROSSWALK.open(newline="", encoding="utf-8") as handle:
        crosswalk = {
            int(row["address"], 16): row for row in csv.DictReader(handle)
        }

    for address, (module_name, name) in direct_ports.items():
        assert canonical[address] == {name}
        routine = getattr(importlib.import_module(module_name), name)
        assert callable(routine)
        assert routine.__module__ == module_name
        source_path = module_name.replace(".", "/") + ".py"
        assert crosswalk[address]["python_equivalent"].startswith(
            f"gauntpy/src/{source_path} ::"
        )
        assert name in crosswalk[address]["python_equivalent"]


def test_crosswalk_source_paths_exist():
    with CROSSWALK.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    paths = {
        match.group()
        for row in rows
        for match in re.finditer(
            r"gauntpy/src/gauntpy/[A-Za-z0-9_./-]+\.py",
            row["python_equivalent"],
        )
    }
    assert paths
    assert not [path for path in sorted(paths) if not (ROOT / path).is_file()]


def test_modeled_ram_fields_keep_canonical_data_reference_names():
    addressed_fields = {
        0x904002: "vblank_semaphore",
        0x90400E: "maze_stride",
        0x904010: "maze_number",
        0x904012: "eeprom_write_timer",
        0x90401A: "cyclic_wall_timer",
        0x90401C: "cyclic_wall_phase",
        0x904048: "forcefield_step_timer",
        0x904049: "forcefield_step",
        0x90404B: "sound_queue",
        0x90405F: "monster_spawn_probability_bonus",
        0x904063: "secret_player",
        0x904064: "secret_trick_last",
        0x904065: "secret_trick_id",
        0x9048A0: "random_wall_low_mark",
        0x9048A2: "random_wall_target",
        0x9048A4: "random_wall_current",
        0x9048A6: "random_wall_timer",
        0x9048F0: "player_joystick",
        0x9049EE: "sound_holdoff",
        0x9049F4: "sound_retry_count",
        0x904024: "collision_dist_H",
        0x904026: "collision_dist_V",
        0x904028: "shothit_dist_H",
        0x90402A: "shothit_dist_V",
        0x904A08: "exit_move_timer",
        0x904A4E: "global_delay_timer",
        0x904A62: "monster_cull_h_origin",
        0x904A64: "monster_cull_v_origin",
        0x904A9A: "dialog_box_width",
        0x904A9C: "dialog_box_height",
        0x904B4A: "forcefield_hurt_timer",
        0x904B94: "eeprom_settings_cache",
        0x910600: "cyclic_wall_assignments",
        0x910780: "forcefield_segment_table",
    }
    canonical = _addressed_names(DATA_REFERENCE, 3, all_names=True)
    modeled = {field.name for field in fields(GameState)}

    for address, name in addressed_fields.items():
        assert name in canonical[address]
        assert name in modeled


def test_approved_names_replace_stale_identifiers_on_current_audit_surfaces():
    stale_names = {
        "ff_" + "hurt_timer",
        "ff_" + "cycle_index",
        "ff_" + "cycle_timer",
        "forcefield_" + "segments",
        "ff_" + "segment_table",
        "wallcycle_" + "time",
        "wallcycle_" + "type",
        "wallcycle_type_" + "pad",
        "cyclic_wall_" + "assign",
        "cycle_phase_" + "assignments",
        "randwall_" + "timer",
        "randwall_" + "low_watermark",
        "randwall_" + "target",
        "randwall_" + "current",
        "dialog_dim_" + "H",
        "dialog_box_" + "rows",
        "dialog_dim_" + "V",
        "exit_" + "timer",
        "secret_" + "winner",
        "trick_" + "player",
        "trick_" + "tasknum",
        "trick_" + "last",
        "bonus_" + "timer",
        "global_ui_delay_" + "timer",
        "sound" + "queue",
        "speech_" + "counter",
        "sound_cpu_retry_" + "count",
        "timer_" + "eepromwrite",
        "eeprom_cache_" + "settings",
        "maze_" + "resume",
        "mazerand_" + "num",
        "mazerand_" + "adder",
        "secret_bonus_" + "earned",
        "door_record_" + "endpoints",
        "demo_speech_" + "cmd",
    }
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    paths = {
        ROOT / relative for relative in result.stdout.splitlines()
        if (ROOT / relative).is_file()
    }
    paths.update((ROOT / "gauntpy" / "src").rglob("*.py"))
    paths.update((ROOT / "gauntpy" / "tests").glob("test_*.py"))
    violations = []
    for path in sorted(paths):
        relative = str(path.relative_to(ROOT))
        if path.suffix not in {".py", ".md", ".csv", ".json", ".r2"}:
            continue
        text = path.read_text(encoding="utf-8")
        for name in stale_names:
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text):
                violations.append((relative, name))
    assert not violations


def test_literal_tables_keep_canonical_data_reference_names():
    tables = {
        0x40E46: ("gauntpy.game.subsystems.monster_spawning", "_MONSTER_SPAWN_PROBABILITY_TABLE"),
        0x576A8: ("gauntpy.game.subsystems.player_lifecycle", "_HEARTBEAT_MASK_TABLE"),
        0x57862: ("gauntpy.game.subsystems.session", "_HEALTH_PER_COIN_TABLE"),
        0x57942: ("gauntpy.game.subsystems.player_lifecycle", "_HEARTBEAT_SOUND_TABLE"),
        0x579D2: ("gauntpy.game.subsystems.potions", "_DEATH_POTION_SCORE_TABLE"),
        0x579E2: ("gauntpy.game.subsystems.potions", "_DEATH_POTION_POPUP_TYPE_TABLE"),
        0x579F2: ("gauntpy.game.subsystems.shot_effects", "_SCORE_POPUP_PICTURE_TABLE"),
        0x57A2E: ("gauntpy.game.subsystems.monster_contact", "_MONSTER_CONTACT_DAMAGE_TABLE"),
        0x58A4A: ("gauntpy.game.subsystems.player_animation", "_ANIM_TABLE_IDLE"),
        0x58A8A: ("gauntpy.game.subsystems.player_animation", "_ANIM_TABLE_WALKING"),
        0x5884A: ("gauntpy.game.subsystems.player_animation", "_ANIM_TABLE_FIGHTING"),
        0x5874A: ("gauntpy.game.subsystems.player_animation", "_ANIM_TABLE_SHOOTING"),
        0x571DA: ("gauntpy.game.subsystems.maze_objects", "_FORCEFIELD_CYCLE_DELAY_PROFILES"),
        0x5737C: ("gauntpy.game.subsystems.secret_rooms", "_CHALLENGE_TIMER_RANDOM_MINUTES"),
        0x5864C: ("gauntpy.game.subsystems.monster_data", "MAZEOBJ_HSIZE_TIER_TBL"),
        0x580FC: ("gauntpy.game.subsystems.player_data", "JOYSTICK_NIBBLE_TO_DIRECTION"),
        0x57AAE: ("gauntpy.game.subsystems.monster_contact", "_CHARACTER_HURT_SOUND_BANKS"),
        0x57B50: ("gauntpy.game.subsystems.monster_spawning", "_GENERATOR_CELL_DX"),
        0x578A2: ("gauntpy.game.subsystems.monster_spawning", "_SPAWN_CANDIDATE_COLUMN_DELTA"),
        0x5AB90: ("gauntpy.game.subsystems.treasure_rooms", "_TREASURE_FAKE_COUNTDOWN_SEQUENCES"),
        0x5AC2E: ("gauntpy.game.subsystems.attract", "_LOGO_MOTION_PROGRAM_FULL"),
        0x5AFAE: ("gauntpy.game.playfield_vram", "TPORT_PALETTE_CYCLE_BLOCKS"),
        0x5B7FC: ("gauntpy.game.subsystems.exits", "_EXIT_ROTATION_OFFSET_BY_COUNT"),
        0x5BAB0: ("gauntpy.game.subsystems.players", "_PLAYER_SHOT_SPAWN_H_OFFSET"),
        0x5BAC0: ("gauntpy.game.subsystems.players", "_PLAYER_SHOT_SPAWN_V_OFFSET"),
        0x5BAD0: ("gauntpy.game.subsystems.players", "_PLAYER_SHOT_SOUND_IDS"),
        0x5B62E: ("gauntpy.game.subsystems.thief", "_THIEF_STEALABLE_POWER_MASKS"),
        0x5B70A: ("gauntpy.game.subsystems.thief", "_THIEF_DIRECTION_STEP_SIZE"),
        0x5B72C: ("gauntpy.game.subsystems.player_items", "_CHARACTER_REPULSE_TIMER_INIT"),
        0x5D438: ("gauntpy.game.subsystems.dragon", "_DRAGON_HEAD_HDELTA"),
        0x5DA98: ("gauntpy.game.subsystems.potions", "_POTION_EFFECT_MATRIX"),
        0x5FDAC: ("gauntpy.game.subsystems.monster_spawning", "_SUPERSORC_DIRECTION_BIAS"),
    }
    canonical = _addressed_names(DATA_REFERENCE, 3, all_names=True)

    for address, (module_name, constant_name) in tables.items():
        assert constant_name.removeprefix("_").lower() in {
            name.lower() for name in canonical[address]
        }
        assert hasattr(importlib.import_module(module_name), constant_name)
