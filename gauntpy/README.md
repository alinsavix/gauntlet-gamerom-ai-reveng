# gauntpy

A Python reimplementation of the Gauntlet II arcade game, built from the
reverse-engineering documentation in [`../doc`](../doc/INDEX.md) and
[`../book`](../book/README.md).

Not an emulator. The 68010 game code is reimplemented at the logic level while
keeping the original's structure: the same main-loop call order, the same object
model, the same tables and thresholds. Graphics data is read from the original
ROMs through [`gex`](../python-gex/README.md). Sound-board commands are captured
in a deterministic host log. With `--sound`, the pygame harness plays
command-named static WAVs without emulating the separate sound CPU.

**Status.** The simulation core, the main loop, and all 28 per-frame subsystem
calls are implemented and tested. ROM data tables are transcribed from the ROMs
and verified against radare2/Unicorn (`tools/rom_exec.py`). The playable runner covers boot, attract,
coin/character selection, gameplay, treasure/secret rooms, and level rotation.
See [PLAN.md](PLAN.md) and [ISSUES.md](ISSUES.md).
Contributors should also read the concise [fidelity rules](FIDELITY.md) before
changing simulation state or coordinate arithmetic.

## Code boundaries

`gauntpy.game` owns ROM/game logic, modeled RAM, literal tables, and video-memory
writers. Its `subsystems` directory groups routines by ROM family, not by a new
entity/component model. Individual routines retain their ROM-shaped bodies and
the explicit frame sequence. Import game modules through `gauntpy.game.*`;
the former root game-module and `gauntpy.subsystems.*` paths are no longer
provided. Larger modules inside `game.subsystems` retain a finite set of
public compatibility reexports as the same function objects; private imports
are implementation details, not compatibility APIs. Internal callers import
the defining module, including for normal cross-subsystem ROM calls.

`gauntpy.host` owns application startup, window/input pacing, audio playback,
diagnostics, troubleshooting controls, and state snapshots. `render` composes
game-owned video memory into pixels; its old host imports remain compatibility
exports. `gauntpy.play` preserves the CLI and `build_state`/`run` APIs.
Cold boot, direct play, synthetic fixtures, and snapshot resume remain distinct
entry paths: resuming never boots the cabinet or rebuilds game/video memory.
`host.session.HostSession` is caller-owned, never attached to `GameState`.
Existing synthetic-state APIs retain their runtime attachment and serialize
its provenance in the separate synthetic-scenario envelope.
Synthetic fixtures and performance workloads stay host-side test inputs, not
evidence of original arcade behavior.
`host.application` keeps the input/update/presentation order explicit;
`host.run_policy` accounts for benchmark warm-up and stress phases without
sampling clocks, constructing states, or stepping the game itself.

The EEPROM subsystem talks to a typed device, not to JSON or filesystem APIs.
Bare/headless states use an isolated memory device. Interactive startup binds
the local JSON backend explicitly; operator re-reads still observe live edits.
Benchmark/stress runs, synthetic play, and resumed snapshots never write that
file. Their modeled EEPROM timer and accepted in-memory writes still advance.
For a custom host, call `host.eeprom.bind_eeprom_storage(state)` after choosing
`state.eeprom_save_path` and before booting or stepping; changing legacy path or
enable fields later requires rebinding the device.

## ROM/Python function crosswalk

[FUNCTION_CROSSWALK.md](FUNCTION_CROSSWALK.md) lists the correspondence in both
directions: one-to-one routine matches, split/merged/adapted mappings, Python-only
helpers, unresolved provenance, and ROM entries without an identified Python
definition. Host, renderer, and harness infrastructure has a separate list.
The inputs are the documented game and OS callable inventories, not a new
disassembly of every possible entry point.

Every named function under `src/gauntpy` carries a structured `# ROM:` comment
immediately before its definition or first decorator. Mapped comments identify
the ROM image and callable address; Python-only and unresolved functions say so
instead of inventing an address. Correspondence is not a claim of behavioral
equivalence. The existing [coverage audit](ROM_FUNCTION_AUDIT.md) answers that
different, historically assessed question.

After editing annotations, regenerate the readable report and both CSV views:

```powershell
python tools\rom_crosswalk.py --write
python tools\rom_crosswalk.py --check
```

The same metadata compares the ROM's call graph with gauntpy's.
`tools/rom_callgraph.py` names each call one side makes and the other does not;
`CALL_GRAPH_REVIEW.csv` holds the reason for every one, and
`tests/test_rom_callgraph.py` fails on a new difference. `--why ROUTINE CALLEE`
shows the Python path behind one, `--order` the routines whose calls run in
another order, and `--write-rom` rebuilds `ROM_CALL_GRAPH.csv` with radare2.

```powershell
python tools\rom_callgraph.py --check
python tools\rom_callgraph.py --order
```

`tools/python_coverage.py` names the gauntpy code that no comparison with the ROM runs.
A full run of `tools/check_all.py` records it and fails on anything new;
`PYTHON_COVERAGE_REVIEW.csv` holds the reason for what is left.

## Play it

With [uv](https://docs.astral.sh/uv/) (recommended — it resolves the local
`gex` package, Pillow, and pygame automatically) and your Gauntlet II ROMs in
`../ROMs` (or `GEX_ROM_DIR` set):

```bash
cd gauntpy && uv run --all-extras gauntpy-play
```

A window opens at **4x scale** on a real Gauntlet II maze with your hero's
genuine class sprite. Use `--scale` to override it. Audio is off by default;
pass `--sound` to enable playback from the local recording library. The host
normally limits simulation to 60 frames per second; `--uncapped` removes that
wait and disables sound for accelerated testing while retaining one complete
game update per rendered frame.

Pass `--full-playfield` for a host-only view with the entire 512x512 playfield
and the 104x240 gameplay HUD beside it. A white box over the world shows the
current 232x240 gameplay viewport, including correctly split outlines at wrap
seams. Screen-wide alpha content is omitted, and the view does not change
camera movement or any other gameplay behavior. It defaults to native 1x
scale; an explicit `--scale` still overrides it.

Put the locally generated recordings in `sounds/`, named
`0xNN_description.wav` by sound-board command byte. The directory is ignored
because the recordings are ROM-derived and are not distributed by this
repository. `GAUNTPY_SOUND_DIR` may point at another library. The directory is
examined only with `--sound`; if requested playback has no library, the runner
prints a warning and continues silently.

The host plays effects concurrently, serializes speech through the sound
board's priority queue rules, loops Death/forcefield/slow-motion beds until
their matching stop commands, and applies the theme and treasure-music fades.
All 62 sequence commands also carry their verified physical-channel and
priority records: equal-priority members replace, higher-priority members
suppress lower playback, and a lower sequence can resume when the winner ends.
Because each local WAV is already mixed, partial suppression inside one
multi-channel recording cannot separate its individual stems.
This consumes accepted `sound_log` bytes only; it does not alter the game's
sound ring, timing, or modeled state.

For repeatable performance work, run a fixed number of measured frames:

```bash
uv run --all-extras gauntpy-play --benchmark
uv run --all-extras gauntpy-play --benchmark 2000 --scale 1
uv run --all-extras gauntpy-play --benchmark 600 --workload benchmark-generators
uv run --all-extras gauntpy-play --benchmark 600 --workload all
```

`--benchmark [FRAMES]` defaults to 600 measured frames after up to 30 warm-up
frames. It disables the limiter, sound playback, and external EEPROM writes,
then reports mean, median, nearest-rank p95, minimum, and maximum durations for
host input/event sampling, the complete game update, game-raster composition
through window blitting, display-flip synchronization alone, and the complete
host loop. The first four rows are independent timing boundaries; the complete
loop is cumulative and includes them plus harness overhead.
`--workload NAME` builds a repeatable named workload before measuring it;
`--workload all` runs and reports every workload separately, with the requested
measured-frame count applied to each one.

Use the timed graphical stress workload to exercise different display and
simulation shapes continuously:

```bash
uv run --all-extras gauntpy-play --stresstest 60
uv run --all-extras gauntpy-play --stresstest 60 --workload benchmark-mobs
uv run --all-extras gauntpy-play --list-workloads
```

`--stresstest SECONDS` runs uncapped and silent, cycling through the ROM-backed
TITLE, DEMO, dragon level, moving/fake-exit level, SCORES, and LEGEND setup
paths plus synthetic open-arena, generator, monster-family, random-wall, and
cyclic-wall fixtures, followed by the pathological suite below. Select one
workload with `--workload`; the default and `--workload all` rotate through the
complete catalog. The synthetic fixtures play deterministic
direction/Fire/Magic scripts, while the ROM-backed phases continue to use the
normal game-side screen or level setup routines.

Scenario-backed workload names are exactly their `.gsc` filename stems, so the
name printed in the console can be pasted directly after `--workload`. The
generator and monster benchmarks contain 81 generators and 196 ordinary
monsters respectively, with dense subsets inside the initial camera view.

Benchmark and stress modes check the MOB depth chain, reciprocal links, and
SLIP bookmarks after every game update and stop at the first inconsistent
frame. This check is read-only host instrumentation; it does not repair state
or alter game logic. Synthetic workloads are engineering fixtures for load,
regression, and profiling coverage, not evidence of original-game behavior.

| Pathological workload | Edge under test |
|---|---|
| `pathological-ten-dragons` | ten 2x2 bodies contending for one dragon state machine |
| `pathological-slot-saturation` | 899 linked records with almost no free maze cells |
| `pathological-projectile-channels` | all 12 fixed player/demon/lobber channels seeded around the initial view |
| `pathological-four-players` | four visible heroes alternate movement, Fire, and Magic phases |
| `pathological-boxed-generators` | generators repeatedly finding no legal spawn |
| `pathological-overlapping-specials` | exits/transporters on dragon segments, covered or refused |
| `pathological-wall-intersection` | moving, random, cyclic, and forcefield systems together |
| `pathological-wrap-seams` | actors and projectiles crowded against both wrap seams |
| `pathological-counter-wrap` | events before and after frame `0xFFFF -> 0x0000` |

The four-player and projectile fixtures use setup hooks in the host workload
module to join the extra heroes and seed the fixed shot channels through normal
game-side creation routines. The counter fixture starts its modeled frame word
at `0xFFF0`. These hooks prepare state only; no stress-only branches run inside
the simulation.

| Key | Action |
|-----|--------|
| **arrow keys** | move |
| **Ctrl / Space** | fire |
| **Alt / Enter** | Magic (also start / commit a character) |
| **5** | insert a coin |
| **P** | pause / resume |
| **gamepad D-pad / left stick** | move |
| **gamepad A / button 1** | fire |
| **gamepad B / button 2** | Magic (also start / commit a character) |
| **gamepad Back / button 7** | insert a coin |
| **gamepad Start / button 8** | pause / resume |
| **F1** | show / hide the host diagnostics panel |
| **F2 / F3** | previous / next diagnostics page |
| **F4** | save a complete modeled-state JSON dump |
| **F5** | show the next level's normal `LEVEL n` splash |
| **F6** | give the host player one key |
| **F7** | give the host player one potion |
| **F8** | pause / resume the current treasure or secret-room timer |
| **F9** | arm this maze's secret trick; perform it and exit |
| **F10** | force the host player into a secret room on exit |
| **F11** | restore the current level's captured starting state |
| **[ / ]** | select the previous / next occupied MOB |

The first connected gamepad is used, including devices connected after launch.
Keyboard and gamepad controls may be mixed; both map to the same active-low
cabinet input word before the original debounce and game routines consume it.

Walls collide, the camera follows, the HUD tracks score/health, health drains,
you pick up items and open doors, you fire, and walking into an **exit loads the
next level** — the opening act plays mazes 0–4 as levels 1–5, then the cabinet
rotation takes over.

The **F1** panel is host-only: it reads an immutable post-frame snapshot and
shows mode, level/maze, camera, RNG, IT owner, demo pointers, MOB counts, and
per-player state. It does not use the arcade alpha renderer or write modeled
video/game memory. Its text remains at native host resolution when the game
raster is enlarged with `--scale`, using an anti-aliased system monospace font.
Its pages cover overview, players and raw input, decoded demo records, level
timers and active depth gates, a separate raw/decoded level-flags page, actor
counts and raw MOB words,
thief/dragon AI, display memory, live pursuit/escape routing grids,
audio queues, a rolling event log inferred from snapshots while the panel is
open, synthetic-scenario event queues/timers, and a 120-sample render-time
graph. The displayed `RENDER` value is a rolling average of the latest ten
frames. The graph labels its dynamic Y axis in milliseconds and marks the
16.67 ms frame budget. The AUDIO page shows the twelve most recently accepted sound commands
chronologically, one per line with hexadecimal command number and its packaged
sound-command catalog description. These names remain available when playback
is disabled and do not depend on the local WAV filenames.
**F4** atomically saves every modeled `GameState` field, including players,
MOB tables and links, the maze record, playfield/alpha/color RAM, path grids,
timers, inputs, and the RNG seed. Files are written under
`traces/state-dumps/`, which Git ignores; the exact path is printed to the
terminal. Resume one of those files without rerunning boot or level setup:

```bash
uv run --all-extras gauntpy-play --load-state traces/state-dumps/state-frame-....json
```

If the game reaches the one state in which the original locks up, the player stops
with an error that says so, and saves the state in the same place. The arcade
machine restarts itself there; see "The blank Death that stops the game" in
[the book's appendix](../book/appendix_bugs.md).

Saved states are versioned, exact runtime snapshots. Original schema-1 captures
are migrated for the handful of fields added since F4 shipped; an otherwise
incompatible schema or `GameState` shape is rejected rather than partially
loaded. Resumed sessions do not write EEPROM JSON, so loading an older gameplay
snapshot cannot roll back newer settings, high scores, or maze rotation.
Synthetic-scenario dumps additionally embed the complete normalized fixture,
its SHA-256 and source filename, plus event progress, so resume never depends on
the original file remaining present or unchanged.

During the attract demo, the stick also moves the game on to the legend
screens. A cabinet does this with the sticks at positions 1 and 2, which a
single keyboard does not have, so the host lends its stick to position 1 while
the demo runs. It takes effect after the demo's one-second input lockout.

F5–F11 are host troubleshooting controls, not original cabinet inputs. The
level skip uses the live cabinet maze rotation, enters the normal `LEVEL n`
splash, and respawns the surviving party when its presentation timer expires.
Inventory grants update the selected host
player's game-side counters and alpha-RAM inventory display. F8 gates only
`main_treasure_timer`, so actors, input, combat, and every other frame routine
continue while the room clock is held; it clears automatically when that room
ends. F9 runs the
current maze through the ROM's objective-setup block with the availability
counter open, including the normal solo-party cancellation, so the listed trick
must still be completed before exiting. From level 6 onward, F10 sets the
selected live player as the sole winner and disables further ordinary-objective
selection, but the exit animation and between-level secret-room handoff still
run.

**F11** rewinds to an in-memory copy taken after direct-start setup, or at the
end of the first frame completing a new playable level's setup. It restores
players, inventory, randomly placed objects, all modeled video memory, timers,
RNG, and any synthetic scenario's provenance and event progress—not a newly
generated version of the maze. Each new level replaces the checkpoint, including
treasure/secret rooms and returns to the same layout. Attract screens and
new-level splashes have no usable checkpoint. After `--load-state`,
F11 remains unavailable until the next new level: an arbitrary mid-level dump
is not a level start, and F4 does not save this host checkpoint.

The restored frame is displayed before simulation resumes. `P` pause is
preserved; F8's timer hold, diagnostic history, and render caches are cleared.
Playback stops and skips the restored historical sound log (music/speech already
in progress is not reconstructed). The captured EEPROM device image is restored
to isolated memory; external EEPROM writes stay disabled for the rest of the run,
while modeled EEPROM timers and accepted device writes continue normally.

By default the runner drops you straight into a level. Options:

```bash
uv run --all-extras gauntpy-play --sound --level 2 --character elf --scale 3
```

`--level` selects the dungeon level and follows the cabinet's maze rotation
after level 5. `--maze` selects an exact stored maze independently; combine
them when reproducing a layout at a particular difficulty depth:

```bash
uv run --all-extras gauntpy-play --level 115 --maze 3
```

Direct play can seed inventory and temporary powers for testing:

```bash
uv run --all-extras gauntpy-play --keys 3 --potions 2 \
  --power reflective-shots --power transportability
```

`--power` may be repeated and accepts `invisibility`, `repulsiveness`,
`reflective-shots`, `transportability`, `super-shots`, and `invulnerability`.
These test-start options cannot be combined with `--attract`.

Runs use RNG seed zero by default so repeated playthroughs stay reproducible.
Select another repeatable stream with `--seed 1234`, or request a host-random
power-on value with `--seed random`. A seed applies to direct and attract starts;
loaded state dumps retain their saved RNG state and reject `--seed`.

Use the cabinet ROM's **Reduce Text** operator setting from the command line:

```bash
uv run --all-extras gauntpy-play --reduce-text
```

In normal play the ROM selects its alternate short-message bank, where only
the food entry is populated. Most first-encounter messages—including initial
damage, potion use, and destructible walls—therefore produce no speech, box,
chime, or pause. The surviving food box holds for 120 rather than 150 frames.
Negative attract modes retain the full message bank, so the recorded demo keeps
its dialog timing. Speech for retained records remains controlled independently
by the cabinet's Disable Speech setting.

Or boot through the **real front end** — attract → coin → character select →
start — exactly as the cabinet does:

```bash
uv run --all-extras gauntpy-play --attract
```

Press **5** to insert a coin, steer to pick a class, and press **Enter** to
start.

Verify and decode a secret-room contest code from the two fields Atari asked
the player to submit:

```bash
uv run python -m gauntpy.secret_code_verifier "ALINSA" FB9-AD9
```

On Windows, `verify-secret-code.bat` wraps that `uv` invocation.

The title, high-score, legend, and character-select screens render in the
cabinet's **own alpha-ROM font**, while the native 328x48 title wordmark is
assembled from the graphics ROMs at runtime, driven by the genuine `coincheck`
→ `character_select` → `main_start_game` path.

## Try the diagnostics

```bash
cd gauntpy && uv run gauntpy        # headless loop-structure demo (no ROMs/deps)
cd gauntpy && uv run pytest -q      # the test suite, on the GAUNTPY_JOBS budget (a quarter of the CPUs)
GEX_ROM_DIR=../ROMs uv run python tools/check_all.py --affected   # the comparisons a change can reach
GEX_ROM_DIR=../ROMs uv run python tools/check_all.py --flights 50  # every ROM comparison
GEX_ROM_DIR=../ROMs uv run python tools/check_all.py --new-seeds 300 --first-seed 10600   # look for new differences
GEX_ROM_DIR=../ROMs uv run python tools/state_fuzz.py --flights 40 --first-seed 100   # the same, from states changed by hand
GEX_ROM_DIR=../ROMs uv run python tools/routine_fuzz.py --flights 128 --first-seed 5000   # the same, one routine at a time
GEX_ROM_DIR=../ROMs uv run python tools/mame_replay.py --pilot 2 --seed 142 --frames 6000  # the same on MAME
GEX_ROM_DIR=../ROMs uv run python tools/mame_replay.py --pilot 2 --warp --seed 142 --frames 600 --dump 570  # MAME's RAM, word by word
GEX_ROM_DIR=../ROMs uv run python tools/screen_check.py capture --all   # MAME's screens, once per machine
GEX_ROM_DIR=../ROMs uv run python tools/screen_check.py compare --all   # gauntpy's screen against them
```

The suite needs the ROMs: the chips in `../ROMs` (or where `GEX_ROM_DIR` says), and
`row9.bin`, `row10.bin` and `row76.bin` at the repository root, made as the appendix of
[`../README.md`](../README.md) describes. It also needs the packages that read them, `gex`,
Unicorn and Capstone (`uv sync --all-extras`). It stops at once, naming what is missing,
rather than skip the tests that use it. It runs in parallel through pytest-xdist; `-n 0` runs it in one process, which
is the easier way to step through a failure. `tools/check_all.py` runs every ROM
comparison tool and prints one line each; the slow ones share their cases between
processes, so every case still runs. Both stay within `GAUNTPY_JOBS` busy processes, a
quarter of the logical CPUs unless you set it: a whole machine's worth of Unicorn runs
can overheat a laptop. Raise it on a desktop with cooling to spare.

`tools/screen_check.py` compares the rendered screen with MAME's, pixel for pixel, at chosen
frames of fifteen standing flights, the attract demo, name entry and the bonus tallies among them. `capture` runs MAME once and keeps its screenshots under
`traces/mame/screens/` (not committed); `compare` needs only the harness, and `check_all.py` runs
it as its "screens" check once captures exist. It allows for MAME's timing (late passes, the
colour pulse after one, sprites shown before a long pass moved them) and says so for each frame;
any other differing pixel fails the frame.

The demo prints the loop's call trace for a normal frame, shows the dialog gate
freezing exactly the sixteen gameplay calls, and shows `frame_overflow` setting
and decaying.

For deterministic gameplay investigations, use the scenario runner:

```bash
cd gauntpy
GEX_ROM_DIR=../ROMs uv run gauntpy-scenario list
GEX_ROM_DIR=../ROMs uv run gauntpy-scenario run level7-seam --every 4
GEX_ROM_DIR=../ROMs uv run gauntpy-scenario run forcefields \
  --output traces/scenarios/forcefields.json
```

The catalog includes level 1, the level-7 seam, forcefields, dragon range,
attract-demo playback, and point-blank combat. Traces are compact JSON and
deterministic from the same committed state.

For minimized reproductions, load a declarative synthetic maze:

```bash
uv run --all-extras gauntpy-play --scenario scenarios/narrow-lane-thief.gsc
uv run --all-extras gauntpy-scenario run scenarios/narrow-lane-thief.gsc \
  --every 60
```

The `.gsc` format is documented in `scenarios/README.md`: a normal level-flags
longword and other setup fields, an exact 32x32 ASCII grid, optional symbol
bindings, and a small allowlisted event language. These fixtures use normal
game-side state/VRAM writers but are always labeled **synthetic**. They are
reproduction tools, not evidence of ROM behavior.

Without uv, everything still runs from the source tree directly (set
`PYTHONPATH=src`, and `GEX_ROM_DIR` for the graphical runner):

```bash
cd gauntpy && PYTHONPATH=src python -m gauntpy
cd gauntpy && PYTHONPATH=src python -m pytest tests -q
cd gauntpy && GEX_ROM_DIR=../ROMs PYTHONPATH=src python -m gauntpy.play
```

## What's here

| Module | What it is |
|--------|-----------|
| [`game/coords.py`](src/gauntpy/game/coords.py) | Maze cells, packed slots, world pixels, playfield tiles, and native MOB H/V encoding |
| [`game/mob.py`](src/gauntpy/game/mob.py) | Five parallel word arrays, the doubly linked depth chain, its 64 band entries (0x905F80) and tail word (0x9049DE), kept by ports of the ROM's chain routines |
| [`game/rng.py`](src/gauntpy/game/rng.py) | The game's LCG, ported from `random_core` (0x5FC2C) |
| [`game/state.py`](src/gauntpy/game/state.py) | Modeled working RAM, preserving the original's variable names |
| [`game/mainloop.py`](src/gauntpy/game/mainloop.py) | The 28-call frame sequence as straight-line code |
| [`game/subsystems/`](src/gauntpy/game/subsystems/) | Main-loop entries and supporting ROM routine families |
| [`input.py`](src/gauntpy/game/subsystems/input.py) | `input_debounce`, a completed work-package example |
| [`host/`](src/gauntpy/host/) | Startup, CLI, window, diagnostics, snapshots, and external persistence policy |
| [`maze_rom.py`](src/gauntpy/maze_rom.py) / [`game/maze.py`](src/gauntpy/game/maze.py) | ROM acquisition adapters / game-owned level setup and descriptor decisions |
| [`game/playfield.py`](src/gauntpy/game/playfield.py) / [`game/alpha_memory.py`](src/gauntpy/game/alpha_memory.py) | Shared cell replacement / coupled hidden-alpha and route-byte writes |

Within `game/subsystems`, `players`, `monsters`, `shots`, and `exits` retain
their main orchestration and compatibility exports. Their supporting families
have explicit owners:

| Family | Modules |
|---|---|
| Players | `player_lifecycle`, `player_items`, `player_transport`, `player_movement`, `player_input`, `player_animation`, `player_names` |
| Generic MOB probes | `mob_probes` (not the private player probes or monster ray marches) |
| Monsters | `monster_movement`, `monster_shooting`, `monster_spawning`, `monster_state`, `monster_contact` |
| Projectiles | `shot_collision`, `shot_damage`, `shot_state`, `shot_effects` |
| Level progression | `level_state`, `level_transitions`, `treasure_rooms`, `secret_rooms` |

Cross-family literal tables live in the corresponding `*_data` modules.
The shared `player_add_score_with_mult` belongs to `score`; `tport_find_id`
belongs to `player_transport`. Their callers retain ROM-specific argument
preparation rather than embedding duplicate implementations.

Extracted families do not import their orchestration/compatibility facade.
Shared input selection, level predicates, MOB-state operations, and effects
have their own owners instead. `players.player_exit_sequence` is the one
legacy optional-argument adapter; game callers supply the explicit arguments
to `level_transitions.player_exit_sequence`.

`game_frame` calls its subsystems by name, directly — the loop is a function,
not a table something interprets. [test_mainloop.py](tests/test_mainloop.py)
parses it and checks the call order against
[`main_loop_contracts.csv`](../doc/generated/main_loop_contracts.csv), so the
sequence cannot drift from the ROM's without a test failing.

## Design in one paragraph

A thing in the maze is a **MOB slot**: one index into five parallel arrays of
16-bit words. For dynamic objects the slot number *is* the packed maze cell
address, so "what is in that cell?" is arithmetic rather than a search, and
moving a monster means moving its record to another slot. All slots are threaded
onto one doubly linked chain sorted by depth, which serves as both draw order and
iteration order; 64 SLIP bookmarks index into that one chain so the renderer can
skip to the bands it needs. The main loop advances every system by exactly one
frame, sixty times a second, through a fixed sequence of 28 calls — sixteen of
which are skipped as a block whenever a message box is up.

## Contributing

Read [PLAN.md](PLAN.md) §3 for the ground rules and §4 for naming. Reuse shared
subsystem APIs instead of duplicating them, keep persistent state in
`GameState`, **use the names from `doc/` and `book/`**, and cite every
non-obvious constant with its section or ROM address. `mainloop.py` calls the
28 subsystem entries directly in ROM order.

No ROM images or ROM-derived data may be committed. Tables are transcribed from
the documentation as cited source; pixels are read from your own ROMs at runtime
via `GEX_ROM_DIR`.

## License

GPL-3.0, matching the rest of the repository.
