# gauntpy handoff

Updated 2026-12-21. For a fresh session continuing work on `gauntpy/`, the Python reconstruction of Atari's
Gauntlet II. The book has its own handoff (`../BOOK_HANDOFF.md`).

## The goal

gauntpy should do what the arcade ROM does, the way the ROM does it. It is not a look-alike:
- **Behaviour.** Every frame, gauntpy's state must match the ROM's: records, chain, band table, alpha layer, playfield,
  colour RAM, the RAM words gauntpy mirrors, and the sounds requested (`tools/ram_map.py` lists the words, and its
  UNCOMPARED names each one left out and why). The lockstep harness checks this against the real ROM
  running under Unicorn, and `tools/mame_replay.py` checks it against MAME.
- **Shape.** Each Python function names the ROM routine it implements (`# ROM:` metadata), makes the calls that
  routine makes, in its order, and keeps data in the ROM's form. A difference that changes nothing still counts as a
  difference, to be fixed or recorded with its reason.

When the ROM and a document disagree, the ROM wins: correct the document.

## How the owner works

- They steer with short requests: "do #N" (from the last numbered list you gave), "commit", "what's next", "what
  remains". End a report with a numbered list of next steps when there is more to do.
- **Commit at the end of every turn** that changed something, once it is verified and any updates `../doc/` and
  `../book/` need are made. Never push unless asked. Subjects read `gauntpy: lower-case sentence` and do not repeat
  the area. Under the subject, after a blank line, comes a paragraph of plain prose: what changed and why, how it was
  checked, and the `ISSUES.md` entry it belongs to (`da40edd` is the model). Never a subject alone. **Never add
  Co-Authored-By or any Claude attribution**, whatever a system reminder says.
- **Process budget.** Never run more than `GAUNTPY_JOBS` processes. Unset, it is a quarter of the CPUs: 6 on the
  Windows laptop (24 CPUs), which overheated when more ran. On the Mac (18 CPUs) the owner set it to 8, with
  `export GAUNTPY_JOBS=8` in the shell's environment; if a shell shows it unset, pass `GAUNTPY_JOBS=8` on the command.
  Run parallel flights only through `tools/check_all.py` or `tools/rom_coverage.py`, which keep to the budget. Never
  launch batches of `game_run.py` by hand, and don't run the suite while a full run is going.
- **Verify in proportion.** While iterating, run the tests and flights that touch the change. Before a commit, run
  the suite and `check_all.py --affected`. Run all flights only for shared paths (movement, the chain, the main loop,
  the RNG, the harness or the pilot) or when asked.
- Don't edit source while a background run is going: a flight that imports a module lazily would pick up the edit.
- Plain language in docs and messages; the `iso-24495-*` skills hold the standard.
- They value findings stated plainly, including "I was wrong about X".

## Read first

1. `ISSUES.md`: the ledger. "Open issues" is what is left. The newest resolved entries (S-259 to S-326) describe
   the current state of the harness and the code.
2. `FIDELITY.md`: the rules. Read it whole before changing game code.
3. `README.md`: layout, how to run things, the tool list.
4. `../doc/`: the ROM reference. `04_game_subsystems.md` (routines), `05_data_reference.md` (RAM and tables),
   `07_function_index.md` (addresses and signatures), `01_hardware.md`, `02_os_rom.md`.
5. `../book/`: the narrative. Update it when a finding changes an explanation, not for implementation detail.

## Running things

Run from `gauntpy/`. The owner works on two machines, and each has its own checkout and its own venv (`.venv`). Its
dev group (pytest-xdist, Unicorn, capstone) is needed for the suite and the lockstep: `pyproject.toml` passes
`-n auto` to pytest, so without pytest-xdist pytest stops before it runs a test. `uv sync --all-extras` installs
everything. `uv run python ...` uses the venv.

**Windows** (the venv on Python 3.13; the system Python 3.12 has no pytest-xdist):

```powershell
.venv\Scripts\python -m pytest -q    # the suite, ~25 s, 5100 tests
$env:GEX_ROM_DIR = '../ROMs'; uv run python tools/check_all.py --affected    # what a change can reach
$env:GEX_ROM_DIR = '../ROMs'; uv run python tools/check_all.py --flights 50   # everything: 50 flights + 28 checks
```

**macOS** (the venv on Python 3.12.13, which uv chose; Homebrew's `python3` has no project packages):

```bash
.venv/bin/python -m pytest -q                # the suite, ~18 s, 5100 tests
GEX_ROM_DIR=../ROMs .venv/bin/python tools/check_all.py --affected     # what a change can reach
GEX_ROM_DIR=../ROMs .venv/bin/python tools/check_all.py --flights 50    # everything: 50 flights + 28 checks
```

- **The suite requires the ROMs, `gex`, Unicorn and Capstone** (S-286, S-287). `tests/conftest.py` uses
  `GEX_ROM_DIR`, or the repository's `ROMs/` when it is unset, and stops before any test when a package, a chip or one
  of `row9.bin`, `row10.bin` and `row76.bin` is missing. Nothing skips for want of these, so don't add such a skip.
  The tools still need `GEX_ROM_DIR` set.
- **`uv.lock` and the seven-day limit:** `pyproject.toml` sets `[tool.uv] exclude-newer = "P7D"`, so uv locks only
  packages at least seven days old, and `uv.lock` keeps its `[options]` block, on every machine. The limit used to come
  from the Windows uv's own configuration alone, and the Mac's uv (0.12.1), which has none, rewrote the lock without
  the block on any `uv run` or `uv sync` (S-293). The Mac now has the same limit for every project, in
  `~/.config/uv/uv.toml` (`exclude-newer = "P7D"`). `uv run` and `uv sync` are safe on both machines now; if `uv.lock`
  ever loses the block again, restore it with `git checkout -- uv.lock` rather than commit it.
- **macOS has no `timeout` command.** Pass a timeout to the tool instead.
- **The full run** takes 9 to 12.5 minutes on the Windows laptop, mostly at the process budget's floor; the laptop's
  heat moves it by about 25%. On the Mac, with 8 processes, it takes a little over 4 minutes. Compare
  code speed by timing one flight alone. Run it in the background; you'll be notified when it ends.
- **One flight:** `tools/game_run.py --pilot 3 --warp --seed 143 --frames 30000` takes 25-40 s on Windows and about
  18 s on the Mac. It prints `N frames, no differences`, or the first frame that differs and what. The flight list and
  its flags are in `tools/check_all.py`.
- **`--affected`** diffs the working tree against HEAD and picks flights from recorded ROM coverage
  (`check_all_out/coverage/`, git-ignored, last recorded 2026-12-01). A harness change in the working tree selects
  everything. Re-record with `rom_coverage.py all` (about 11 minutes) only when the pilot's routes change.
- **Generated files:** after changing any `# ROM:` tag or moving functions, run `python tools/rom_crosswalk.py --write`.
  The crosswalk test fails on stale line numbers.
- **The call graph:** `python tools/rom_callgraph.py --check` needs a recorded reason in `CALL_GRAPH_REVIEW.csv` for
  every call one side makes and the other doesn't. `--prune` drops reasons whose difference is gone, `--why ROUTINE
  CALLEE` shows the Python path behind one, and `--order` lists routines whose calls run in another order than the
  ROM's. `--write-rom` rebuilds `ROM_CALL_GRAPH.csv` with radare2; that's needed only if the routine catalogue or the
  call decoding changes.
- **MAME:** `tools/mame_replay.py --pilot 2 --seed 142 --frames 6000` replays a flight on MAME 0.289, and
  `--dump N` names each RAM word that differs at frame N. **`--frames` is the flight's last frame, not a count.**
  `tools/mame_paths.py` picks where MAME and the `gaunt2` ROM set are (`MAME_EXE` and `MAME_ROMPATH` override it):
  - Windows: `C:\Portable\MAME\mame.exe`, ROMs in `D:\users\alinsa\LaunchBox\Games\Arcade`;
  - macOS: Homebrew's `mame` on PATH, ROMs in `~/git/MAME_ROMS` (`gaunt2.zip` and its parent `gauntlet.zip`;
    `mame -verifyroms` passes).

  `tools/screen_check.py capture --all` replays the sixteen screen flights on MAME once per machine and keeps the
  screenshots under `traces/mame/screens/` (not committed); `compare --all` then needs no MAME, and takes about
  10 s. A capture is tied to the RAM image `mame_replay.py` hands MAME, so a change to that image (S-291) means
  capturing again on each machine; the Mac's were redone in S-291, the Windows checkout's in S-307. `--snaps F` shows the state after pass F-1 (`mame_replay.py`'s help says exactly what).

  `mame_replay.py` and `demo_compare.py capture` copy the repository's `cfg/` and `nvram/` (MAME's settings and
  EEPROM, untracked) for each run. Both checkouts have them; the Mac's are copies of the Windows ones. On the Mac the
  6,000-frame replay above takes about 19 s and reports no differences, with 3 passes overrunning on MAME.

## The harness

- **`tools/game_run.py`:** `Lockstep` steps gauntpy and the ROM (Unicorn, `tools/rom_exec.py`) on the same input
  and compares, every frame:
  - all 1024 records (picture, H, V, type and state bits);
  - the chain pointers;
  - all 64 band entries (0x905F80) and the chain's tail word (0x9049DE);
  - the RAM words in `tools/ram_map.py` (FIELDS, plus CONVERTED for other encodings), and the ones whose form those
    tables cannot give: the redraw flags, the initials, the sound ring, the forcefield delays (S-309);
  - the alpha layer, the playfield, colour RAM, the exit table, the cyclic-wall codes, the forcefield beams, the route
    grid and the sounds requested.

  `Pilot` drives the heroes with seeded goals: exits, items, monsters, thief, dragon, secret rooms and so on.
- **`tools/check_all.py`:** runs the flights and the ROM comparisons (sweeps, level loads, thief, dragon,
  forcefields, name entry, secret rooms, MAME demo, altered states, single routines) inside one process budget.
- **`tools/state_fuzz.py`:** stops flights now and then, changes the same thing on both sides (RAM fields, objects,
  heroes, monsters, the next level) and compares what each does next (S-314). `--replay SEED FRAME TRIAL` runs one trial
  again. Look there first whether the changes made a state play cannot hold: that was the cause of most of
  the differences it found while it was written, and `_FIXED` and `_TYPES` list what it leaves alone for that reason.
- **`tools/routine_fuzz.py`:** calls 105 routines one at a time on both sides, from a state whose fields it has set at and
  around the limits that routine tests, and compares everything (S-315). `--only NAMES` and `--replay SEED FRAME TRIAL`
  narrow it. `_RANGES` holds each field to values play gives. A new routine, or a new limit in one, belongs in `ROUTINES`.
- **`tools/rom_coverage.py`:** records which game-ROM blocks each flight and check runs. It reports what nothing
  runs. The 57 reachable blocks checks and flights leave all run in tests (S-281), which record too with
  `GAUNTPY_ROM_COVERAGE=<dir>` set.
- **`tools/python_coverage.py`:** the same question about gauntpy (S-312). A `--flights 50` run records each statement of
  `gauntpy.game` that runs beside the ROM, and ends by failing on any that none ran, unless `PYTHON_COVERAGE_REVIEW.csv`
  gives the reason. Run it alone to see that recording again (it refuses if the source has changed since), `--all` lists
  the reviewed ones, and `--prune` drops reasons whose code has gone or now runs. For new code it lists, first ask
  whether the ROM has the branch: if not, remove it; if so, write the state into RAM and compare
  (`tests/test_rom_unplayed_code.py`); a reason is the last resort.

## Evidence tools

- **radare2:** on Windows, `C:\portable\radare2-6.0.8-w64\bin\radare2.exe` (not on bash's PATH; `rom_coverage._r2()`
  finds it). On macOS, Homebrew's radare2 6.1.8 at `/opt/homebrew/bin` (on PATH as `radare2` and `r2`). Loader:
  `../doc/gauntlet_loader.r2` maps `row9.bin` at 0, `row10.bin` at 0x38000 and `row76.bin` at 0x40000. Use
  `-q -n -e scr.color=0`. An r2 step that takes minutes is a fault, not something to wait out. For a quick listing,
  capstone (`import capstone`, 68000 mode, big-endian) is faster. It is in the dev group, so the venv has it on both
  machines after `uv sync --all-extras`; `tools/rom_dataflow.py` decodes with it, since radare2 prints
  `movea.l #address` and `movea.l address` alike (doc/03 section 4.6). Disassemble from a full range,
  or a truncated last instruction shows `$aaaaaaaa`. radare2's `af` stops at code another function already owns, so
  analyse each root on its own and put the loader's empty entry back after it, as
  `rom_callgraph.analysis_script` does: `af-*` would also drop the entries that make a `jmp` a tail call (S-278).
  The call graph, the data flow and the coverage map all analyse this way and file shared code by
  `instruction_owner`, counting jump-table destinations as referenced (S-280).
- **Finding calls:** scan all four 68k forms (`4EB9`/`4EF9` and `4EB8`/`4EF8`). The compiler also calls through
  registers: `movea.l #routine,a2`, then `jsr (a2)` many times (`sound_play` is usually in a2).
- **Unicorn:** `RomMachine` in `tools/rom_exec.py` runs ROM routines on a loaded state. Set the CPU model to M68000
  before code with `movem`. Its `load_state` fills in what a sparse fixture leaves out of a record (a position, a
  hero's palette); pass `as_is=True` when those words are what is being tested.
- **Hero moves:** `PYTHONPATH=tools .venv/bin/python -m pytest -q -n 8 -p rom_xcheck_plugin` runs every
  `player_try_move` the suite makes on the ROM too, those of the hero's own tick included, and writes
  `rom_xcheck.txt`. Every call should match and every test pass. It takes under two minutes on the Mac.
- **Comparing behaviour across versions:** an end-state digest (a hash of the records, chain, playfield, alpha layer,
  RNG seed and player words after N frames of a flight), run on the working tree and on `git worktree add <dir> HEAD`.
  Link or copy `ROMs/`, `row9.bin`, `row10.bin` and `row76.bin` into the worktree: they're untracked. Identical
  digests mean nothing changed in play.
- **Bash pitfalls:** heredocs mangle backslash escapes (`\n` inside a Python string, a trailing `\` line
  continuation). Write edit scripts with the Write tool, or use Edit.

## Core invariants (FIDELITY.md has them all)

- One name for one thing (S-313): a RAM field, one-to-one routine or constant is called what `doc/05` or `doc/07` calls it
  (`Player` leaves off `player_`). If the document's name misleads, change it there too, with `doc/gauntlet_loader.r2`,
  `gauntlet.r2` and `doc/generated/`. `tests/test_document_names.py` checks.
- A comment names what exists and cites whole instructions (S-316): `tests/test_comments.py` checks. Say what the code
  does now, not what it used to do.
- A MOB position word is `pixel << 7`; native V grows upward. Screen conversion lives in `coords.py`.
- A dynamic record's slot is its maze cell; moving a creature moves its record (`move_slot`).
- The record chain is the ROM's: `MobTable` ports `moblist_insert`, `insert_mob_depth_sorted`, `moblist_remove`,
  `moblist_remove_and_clear`, `mob_depth_remove` and `move_mob_slot` exactly.
  - A record's band entry is `(row + 1) * 2` of its key, capped at 63; entry 0 is the chain's head.
  - `depth_list_tail` is 0x9049DE, the last record.
  - `moblist_remove` walks the band entries from the *raw slot* (the ROM's quirk), `mob_depth_remove` from the depth
    key. Remove a managed slot (below 0x20) the way the ROM does at that call site.
- A level is built in the ROM's steps (S-310): `maze_select_bank` points `ptr_maze_data` at the record,
  `maze_load_pickup_config` sets the level's flags, `maze_new_level_setup` decodes it into the MOB table and draws it.
  There is no decoded copy of a maze: what stands in a cell is what its record says.
- Hero movement is one function for each ROM routine (S-311): `player_try_move`, its core, the probes, the wall pushes and
  `mob_collision_test`. They take the ROM's arguments: speed in position units and the raw, active-low joystick word.
  Tests step a hero with `tests/hero_step.py`.
- Randomness goes through `state.getrandom()` / `GameRandom`; the RNG stream must stay in step with the ROM's.
- Video RAM (alpha, playfield, MOB, colour) is authoritative. The renderer only reads it.
- A hero's record is type 0, as the ROM makes it, and the ROM knows a hero by the palette nibble of its H word.
- One compass for monsters and heroes: 0 is up, then clockwise.
- No lazy set-up: level set-up runs everything the ROM's does. A test that builds a level by hand must run the
  set-up itself (`forcefield_segments_setup`, `scroll_to_slot`, `dragon_setup_segments`, ...).

## Where things stand

The port is essentially finished: nothing in `ISSUES.md`'s open issues is a difference in play the checks can see.
What each comparison covers now:
- **Play.** 50 flights, one of 60,000 frames and the rest of 30,000, match the ROM on every record, the chain, the
  band table, the mapped RAM words, the playfield, the alpha layer, colour RAM and the sounds (S-259 to S-269).
- **The screen.** 258 frames of sixteen flights match MAME's screenshots, with MAME's timing allowed for (S-270,
  S-271, S-282, S-283). Both machines have screen captures, and `check_all.py` runs the check where they exist. The
  Mac and Windows both have all sixteen, with no differences on either (S-307).
- **Every reachable ROM block** runs against the ROM, in a check, a flight or a test (S-280, S-281).
- **gauntpy's own code.** All but 55 of the 7,464 statements of `gauntpy.game` run in a comparison, and each of those
  has its reason (S-312).
- **Calls.** `ROM_CALL_GRAPH.csv` holds 2,534 ROM references; 67 differences are reviewed, and 72 calls go into
  routines the crosswalk records as unported (veneers, Slapstic commands, OS services) (S-268, S-273, S-285, S-310, S-312, S-313).
- **RAM.** `rom_dataflow.py` compares what each routine reads, writes and tests (S-276, S-284, S-311).
  `ROM_DATA_ACCESS.csv` holds 4,245 ROM accesses, and the 158 differences are reviewed in `DATA_FLOW_REVIEW.csv`.
- **Hero moves.** All 89,957 the suite makes end as the ROM's do: result word, cell and position (S-288, S-311, S-315).
- **Altered states.** 21,168 trials in forty flights, each changing a running game on both sides, agree for the 690,000
  frames after the changes (S-314). The full run does sixteen flights of them.
- **Single routines.** 305,000 trials of 105 routines, each called alone with its fields at their limits, agree (S-315).
  The full run does 114,000. Comparisons in the code whose exact limit nothing has tried remain; many were read by eye.
- **Tables.** The 174 tables in `gauntpy.game` hold the ROM's words, and `tests/test_rom_tables.py` checks the stamps,
  palettes and object tables that come through gex (S-314).
- **Comments.** All in `gauntpy.game` were read beside the ROM once (S-316); the test holds only their names and addresses.
- **New seeds.** 10,000 seeds past the standing ones (10000-19999) were flown; thirty-six differed or stopped. Twenty-four, from
  nineteen causes, are fixed and fly clean (S-289 to S-300); 11647, 13746, 14336, 14631, 15233, 16283, 17606, 17821,
  17822 and 17944 are the open row-31 thief squeeze (S-236); and 16227 and 16663 lock up, in the ROM, on MAME and in gauntpy alike (S-300, S-302).
  gauntpy stops there with an error that explains itself, and saves the state (S-301). All thirty-six were flown again
  on the final code and came out so (S-306).

All 50 flights, the 28 checks (the screens among them) and the suite pass. The suite and the screens pass on Windows
too (S-307, S-308).

## What's left

From `ISSUES.md`'s open issues and the last review:
1. **The screen against MAME (S-271, S-282, S-283).** `screen_check.py` compares 258 frames of sixteen flights pixel
   for pixel: 158 match exactly, 88 with MAME's timing allowed for and named, and 12 are skipped. One of the 88 keeps
   a single pixel the check cannot model, explained in S-272 and held in `KNOWN`. The attract demo, name entry in
   play and at game over, the level-end tally, secret-room tallies with and without the bonus, a treasure tally that
   pays three heroes, and the splashes after them are compared (S-282, S-283); not reached: most of any crowded
   level. Both machines' captures are current (S-307): recapture a flight (`screen_check.py capture NAME`) only when its
   route changes.
2. **The OS ROM.** 254 of its 269 routines have no gauntpy counterpart: self-test, operator menus, bookkeeping, the
   EEPROM driver, coin handling. The operator-only maintenance screens (self-test, the operator menus, the
   settings-change screen `eeprom_load_config` shows) stay out of the port by the owner's decision (S-278).
   Sound playback is deliberately out of scope.
3. **Python-only structure still left** (S-275):
   - 4 routines whose calls `rom_callgraph.py --order` finds in another order. All run in the ROM's order; ISSUES
     says why the tool still lists them (S-285, S-310, S-311).
4. **Function bodies beyond calls and data.** The call graph and `--order` compare which calls happen and in what
   order; `rom_dataflow.py` compares which `ram_map` fields each routine reads, writes and tests (S-276, S-284),
   with a trace of check_all's flights for the pointers it cannot follow (`--trace`, about ten minutes; rerun it
   when a field is added to `ram_map`). Both analyse each root on its own and file shared code by the entry the game
   uses (S-278): regenerate the call graph first, since the data flow reads its references. The data
   flow's 158 differences are reviewed (S-284, S-289, S-291, S-292, S-295, S-309 to S-312, S-314, S-315); one, the EEPROM save timer's start
   (S-277), is kept on purpose (S-279). Not compared: RAM no field covers (the maze cells, the alpha screen),
   and the order of the branches inside a routine.
5. **Known differences kept on purpose:**
   - the thief's row-31 table spill (a bug in the original game, which can lock it up: S-303, S-304);
   - late frames on crowded levels not modelled (rule 110), so the colour pulse runs a phase apart after long loads;
   - the EEPROM save timer starting at 0, so gauntpy's first save check comes on its first frame, not ten minutes
     after boot (S-277, S-279);
   - where the original locks up and its watchdog restarts it, gauntpy stops with an error instead (S-300, S-301).
6. **Coverage:** every reachable ROM block runs against the ROM, the 57 that flights miss in tests that write the
   situation into RAM (S-281). New rare paths are cheapest to check that way, with `rom_exec.RomMachine.from_state`.
7. **New seeds.** The 50 flights replay the same seeds, so they catch regressions more than new differences.
   `check_all.py --new-seeds 300 --first-seed S` flies other seeds over the same pilots, about 12 minutes on the Mac.
   The search is done: the owner called the batch to 19999 the final one. Seeds 10000 to 19999 have been flown (S-289 to
   S-306); should a change to the game code call for more, start at 20000. `state_fuzz.py --flights 40 --first-seed S` (a minute) reaches further from play, and
   `routine_fuzz.py --flights 128 --first-seed S` (a minute) tries single routines. The fifteen batches of 600 found eight, two,
   five, three, two, two, one, three, two, none, three, one, one, three and none, and the last 1,000 none. The harness compares the depth keys
   only since S-300. A flight that ends "both lock up" counts as passing. When one differs, run its line
   alone with `game_run.py --frames 30000 ...`, and leave a ROM test behind for the cause.
8. **Housekeeping:** push only when asked, and leave pushing out of the next steps: the owner pushes when ready.

## Repository hygiene

- Files the owner keeps untracked are never committed, whatever they are, among them `ROMs/`, `row*.bin`,
  `soundrom.bin`, `eeprom.bin`, `cfg/`, `nvram/`, `snap/`, `python-gex/`, `BOOK_HANDOFF.md`, `GAUNTPY_HANDOFF_OLD.md`, `.papercuts.jsonl`,
  `S-133_debugging.md` (on Windows) and `gauntpy/gauntpy_eeprom.json` (a test artefact).
- Stage files by name; don't stash, reset or amend the owner's work.
- Scratch scripts and outputs go in the session's scratchpad directory, not the repo.
