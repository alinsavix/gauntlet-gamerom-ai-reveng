# gauntpy — Known Issues

Issues discovered during implementation waves and the post-wave review. Each
entry notes which WP first encountered it, current status, and what to do about
it.

Status legend: **open** = needs action; **resolved** = fixed (kept for the
record).

All 28 main-loop calls and `one_time_init` are implemented. The test suite
requires the ROMs, `gex`, Unicorn and Capstone, and stops at once without them
(S-286, S-287). The last recorded sibling gex result is **724 passed**. The six original blocked ROM tables have been transcribed
from `row76.bin`, the
disassembly-verifiable constants (player speed, exit timer, monster-speed
cadence, Death-contact damage) confirmed against radare2, and the
subsystem-isolation rule has been lifted (I-09/I-21/I-22 cross-imports wired).

WP-20 level-transition orchestration has landed: player exits drive the
next-level/maze computation and reload (I-12), players spawn into the maze from
their PLAYERSTART (I-08) and their record then migrates cell by cell as they
walk (S-63), firing works (N-02), and tile interaction is wired
into the player loop so pickups, doors, and exits all fire during gameplay.

The **front-end session flow** is now wired too: `start_attract_to_game`
(0x44204) leaves attract and loads level 1, so the `coincheck` →
`character_select_input_update` → `main_start_game` path takes a coin insert
through character select to a spawned hero — verified end-to-end through the
real frame loop (`test_level_transition.py::TestFrontEndFlow`). The playable
runner — `uv run gauntpy-play` — walks a hero around a real maze at 60 Hz,
advances level-to-level at an exit (N-05), and with `--attract` boots through
that whole front end live (coin key `5`, joystick to pick a class, Enter to
start).

---

## Open issues

None of these is a known difference in play the harness can see; each is a limit on what has been checked.

* **What no comparison runs** (`tools/rom_coverage.py`, S-233, S-235 to S-260, S-280, S-281): with every check
  and flight recorded, 5,435 of the 5,720 mapped blocks run (95.0%). 132 more are known unreachable and 96 run only
  on the real machine, so 99.0% of the rest run, and every routine is entered. The 57 that checks and flights leave
  all run against the ROM in `tests/`, which the report does not count, since it records only `check_all`; run the
  suite with `GAUNTPY_ROM_COVERAGE=<dir>` to see them. S-281 says which test reaches each. None needs a flight.
  `tools/python_coverage.py` asks the same of gauntpy's code (S-312).
* **A thief squeezing down from row 31 onto an empty H word is not modelled** (S-236, S-246). The ROM's first step
  there is cell 0x400-0x41F, which reads the H-position table; if that word is 0 it files the thief's placeholder at
  that cell, so each of its five MOB words lands one table further on: slot 0x0C's H and V words take its picture
  and H, `treas_mazerand_num` (0x904018) its link and `dialog_once_flags` (0x90487E) its state, and the thief goes
  on from cell 0x40C. gauntpy takes the second step instead, to row 1, as the ROM does for any other H word (S-303). (The H words that test reads for cells
  0x40D-0x410, the effect records', now hold what the ROM's do, S-261.) `game_run.py --pilot 2 --tricks --seed 815`
  reaches it at frame 27261. The column decides which words go: cell 0x400 + c files its link at 0x904000 + 2c and
  its state at 0x904866 + 2c. Ten of the 10,000 new seeds flown since S-289 reach it too: 11647 (`--pilot 1 --seam`,
  frame 14813) at cell 0x40A, whose state word is `secret_possible_start` (0x90487A), and six at cell 0x400, whose
  link word is `mazenum_current` (0x904000), so the maze number becomes 15360: 13746 (`--pilot 4 --thief`, frame 29765),
  14336 (`--pilot 3 --warp --pricing 0`, frame 4725), 14631 (`--pilot 2 --thief`, frame 6204), 15233
  (`--pilot 4 --thief`, frame 5481), 16283 (`--pilot 1 --seam`, frame 29982) and 17944 (`--pilot 2 --thief`, frame 5610)
  (S-296 to S-304); 17606 (`--pilot 1 --seam`, frame 14445) at cell 0x401, whose link word is the VBLANK count
  (0x904002); and 17821 (`--pilot 2 --thief`, frame 17582) and 17822 (`--pilot 1 --thief`, frame 29449) at 0x40C. The
  ROM locks up soon after in 815, 11647, 15233, 17606, 17821, 17822 and 17944 (S-303, S-304). This is a bug in the original game, left unmodelled on purpose: reproducing it would
  mean letting gauntpy's tables spill into unrelated state. The book's appendix of bugs
  (`book/appendix_bugs.md`) describes it, so the entry stays open as a known divergence, not as work to do.
* **Crowded passes that overrun on the arcade are not modelled** (rule 110, decided in S-244), so gauntpy played on
  its own never throttles generators or sound for lateness. On MAME that is most of a crowded deep level: the
  generators were held off on 87% of 1,265 passes at level 64, and 17% of 1,469 at level 81 (S-242). gauntpy's
  response to the flag matches the ROM. Lateness is predictable from cycle cost, but modelling that cost was judged
  not worth it. A long pass also runs VBLANK more than once: level 1's load spans 28 fields on MAME, and the 27 extra
  VBLANKs step the playfield colour pulse (0x403C4) about 13 times with the frame counter standing still, so the
  pulsing colours run a phase apart from the harness's for the rest of the level (S-263). Only the pulse reads them.
* **Calls still in another order than the ROM's** (S-273, S-274, S-278, S-285, S-310, S-311). `tools/rom_callgraph.py --order` lists
  four routines, `player_try_move_core` (19), `mob_collision_test` (3), `player_tile_interact` (2) and `show_level_start_screen` (1). All make their calls in the ROM's order
  when they run; what is left is how the tool sees them. It takes the ROM's calls by address, and a fight's killing
  blow runs after the damage roll (0x523F6) but at a lower address, in the ghost arm's tail (0x5232C). And the ROM's
  first random draw in `player_tile_interact` is the poisoned potion's hurt line (0x51696), which gauntpy draws
  through `_play_random_character_voice`, filed under another routine, so the tool first sees the food arm's draw. The start screen selects a secret room's
  bank and a treasure room's through two routines of the ROM, which are one in gauntpy (`maze_select_bank`), and the
  tool takes that one for the wrong ROM name. The movement core's four arms share exits and wall pushes in the ROM,
  which jumps forward to one copy at the end; gauntpy names them in each arm, so the tool meets them sooner.
* **What the screen comparison does not reach** (S-271, S-282, S-283): most of any crowded level, where MAME soon
  runs late and plays another game. Each screen flight starts MAME just before what it is there to show.

* **The EEPROM save check runs on gauntpy's first frame** (S-277, left as is in S-279). The ROM loads
  `eeprom_write_timer` with 0x8CA0 as it loads the image (0x43086), so its first check of what to save comes ten
  minutes after boot; gauntpy starts it at 0, so `eeprom_periodic_write` checks at once and counts one behind the
  ROM from then. The check finds the image it has just loaded, so it saves only what loading corrected: play, the
  screen and what is saved are the same, and only when the image is written differs. The lockstep cannot see it, and
  making it load the saved settings to compare one timer was judged not worth it, so the entry stays open as a known
  divergence, not as work to do.

## Resolved issues

### S-327 · Saved files use the documents' names

The EEPROM file and the EEPROM part of a state dump now call their fields `coin_multiplier` and `games_played_counter`,
as the RAM reference and the code do. They were `two_player_mode` and `games_played`. The owner does not need older saves
to load, so everything that translated them is gone: the lists of renamed, retired and added fields, the conversion of
the old decoded maze, the `repr` form of byte arrays, and dumps with no EEPROM. State dumps are now schema 2, and any
other is refused. An EEPROM file with no games count is no longer given special treatment: its settings word is taken as
it stands, so bit 15 asks for the scores to be reset, as on the cabinet.

### S-326 · The data reference, table by table

`doc/05_data_reference.md` was read beside the disassembly. A script compared every list of values with the ROM and
printed, for every row, the instructions that use its address and the ones it cites. Every list was right. About forty
descriptions of what a table or variable is *for* were not. The ones that would mislead most:

* **0x9049E2 is not a two-player flag.** It holds what a coin is worth, from OS `get_coin_multiplier`, and 0 means free
  play. It is now `coin_multiplier` here and in the documents. Saved files follow in S-327.
* **`treasure_timer` is the time left**, not the time spent.
* **`random_wall_target` starts as the last random wall**, not the first, and `random_wall_timer` counts to the next
  pass, while the walls of the present one change one a call.
* **The transporter's colour step runs 0 to 5 and back**, not 0 to 4.
* **The points table at 0x40D78 is for potions only.** The sound tables at 0x578DA, 0x5B6FA and 0x5B702 are a hero's
  poisoned and dying sounds, the thief's laugh and its taunt.
* **The picture tables at 0x58E3E and 0x58EDE** are the dragon's close breath and the Lobber's rock, and nothing else.
* **Text descriptors are column first.** Four rows had it backwards.
* **Coins to Start is read in five places**, not one.
* **A grunt's walk is 0-0-0-1-2-2-1-0.** Only the one facing left has a fourth picture, in place of its second.

All twelve text-cell names are now verified, and so is the pair of words in each row of `monster_shoot_axis_thresholds`.
Some table names and comments were replaced by plainer ones of our own. Nothing about play changed.
`tests/test_rom_tables.py` now compares the document's lists of values with the ROM, and `tests/test_documents.py` its
audit totals, which were one row out of date, with the generated reports.

### S-325 · The tenth gameplay tip, and which ROM never shows it

The owner doubted the note that `JOYSTICK CONTROLS / EXIT FROM TRANSPORTER` never appears. It holds for this ROM set:
the push at 0x4C12A is 9, `getrandom` gives 0-8 for all 65,536 seeds, nothing else points at the tables or the strings,
and the dump has MAME's checksums. The note now names the set it is about, since the game has other
releases. The German and two-player sets were not available to check. `tests/test_rom_odd_rules.py`
holds the draw, and chapter 18 of the book mentions the tip.

### S-324 · python-gex's monsters walk on the walking pictures

`python-gex` took the `walk` animations of the grunt, demon, sorcerer, Death and acid from the strike bank (0x40DDA),
the mistake S-323 corrected here, and for all but the ghost and IT it dropped repeated pictures, which shortened the
cycle. `walk` is now the walking bank (0x40DB2) for all nine families, `strike` is a new action holding the other, and
`idle` is the same as `walk`, since the ROM has no standing animation for monsters. Its tests now compare every bank with
the ROM.

gauntpy draws the same as before: it looks a picture up by number, and all 542 numbers still belong to the same
creature. Only the count of frames in `tests/test_assets.py` changed, from 1,520 to 1,976.

### S-323 · The subsystems chapter line by line

`doc/04_game_subsystems.md` was read beside the disassembly statement by statement, and the claims most likely to
surprise were run on the ROM. About 210 passages of the chapter changed, with what repeated them in the other documents,
the book and the code's comments. No difference in play between gauntpy and the ROM turned up. The ones that would
mislead most:

* **Bit 5 of a creature's H word means it is striking a hero, not moving** (set at 0x49926, cleared by the next step at
  0x41348). The pictures at 0x40DDA are the strike; every creature walks on the bank at 0x40DB2. S-316's "correction"
  of that table was itself wrong. The names are now `monster_anim_walk_ptrs`, `monster_anim_strike_ptrs`,
  `anim_tiles_*_strike` and `HPOS_FLAG_STRIKE`.
* **A monster's shot destroys only a ghost generator** (0x4BCCA-0x4BCF2). Any other at its weakest is left as it was.
* **The camera ignores a far hero.** Its 200-pixel shift never reaches the party's extent (0x46CAA).
* **A door's reach** is 0x5C0 across and 0x4C0 up or down whichever way the door runs, and the bits it tests are the
  sides with another door cell, not the open ones.
* **The dragon's killer can still pass trick 9.** Shots already flying go on counting: two bring the byte from 2 to 4.
* **A stun is about two seconds** (113-128 frames), and only for acid or a hidden Super Sorcerer.
* **Extra Speed** gives no blow more strength or pace, but the hero reaches the next monster sooner. **Extra Fight**
  adds a point against monsters for everyone, and one chance in four against generators for all but the Wizard, who
  has none.

Chapter 3 of the book has a new section on what each upgrade buys. In the code, only the arithmetic of the dragon's
drop changed: the ROM adds 0x400 to the head's words before it takes 0x400 off (0x54242, 0x542B6). The drop lands on the
same cells as before for a head on its cell, which is the only place one stands.

`tests/test_rom_odd_rules.py` holds four of these on the ROM and in gauntpy. Not checked again: statements that rest on
earlier MAME captures or long seeded runs, and what 11.3 and 11.6 say about the sound ROM.

The sibling `python-gex` project had the same mistake in its `walk` animations; S-324 corrects it.

### S-322 · Four high scores per character are saved, as on the cabinet

gauntpy's save file held all ten places of each character's table, so a fifth to tenth place outlasted a restart. The
OS keeps ranks 0-3 only (S-321).

* `eeprom.py` saves and loads `HIGHSCORE_SAVED_RANKS` (4) places. A new fifth-to-tenth place no longer causes a save,
  as `write_high_score_entry` queues nothing for one (OS 0x3BA0).
* `_fill_ladders` in `score.py` puts the factory list back from rank 4 when that rank is missing as well as when it is
  blank (0x49C44).
* A save file from before this still loads. Its fifth to tenth places are ignored, and go from the file at its next
  save.

`tests/test_os_rom.py` takes the same scores through a power cycle in gauntpy and on both ROMs and compares all four
tables. The boot test in `tests/test_rom_unplayed_code.py` loads a ten-place file beside the OS's four.

The full run also turned up a break from S-319: the demo comparison had come to expect a score column that captures
made before it lack, so its four checks stopped on an error. `demo_compare.py` now compares the score only where the
capture has it.

### S-321 · The OS ROM chapter, line by line

S-320 only spot-checked `doc/02_os_rom.md`. This read all the code from 0x0300 to 0x5999, with its data, beside every
statement in the chapter, and the leftover module's routines beside their table; its 1,400-byte path mover (0x9284) was
only skimmed. The claims most likely to surprise were run on the ROM. No game code changed.

* **Only the top four high scores per character are saved.** The part has room for four. `highscore_table_init` tests
  the fifth place (0x49C44) and refills the rest from the factory list at power-on. A power cycle run on both ROMs
  shows it. gauntpy kept all ten until S-322.
* **Header byte 0x4006F is not a difficulty.** It shapes the play-time histograms: four rows, one a player, 15-second
  bins, starting one up. It is now `game_histogram_config`; the "difficulty rows" are the players' rows.
* **Header byte 0x40073 has a reader**: it tells the Sound Test there is a speech chip.
* **Boot does not validate the EEPROM**; that step is `validate_game_rom` (0x21A0). The four startup hooks are extra
  self-test screens, and 0x40060, named for MOB RAM, fills the playfield.
* A spoiled coin setting counts as zero, giving a multiplier of 1, not free play. The four EEPROM write retries are
  for a whole block copy, not each byte. A sound command holds off VBLANK, not the sound interrupt.
  `init_alpha_display` clears the 42 visible columns, not all of alpha RAM. The "service inputs" of the self-test
  reader are the joystick.
* **Shipped bugs, none reached by Gauntlet II**: turning a text line backwards loses the character that wraps
  (0x2DC2); large hex numbers ignore their padding argument (0x3316); the game options editor, given no option list,
  saves a region number over the settings (0x592A); zero-filled hex wider than eight digits shows a stray 8.
* New in the chapter: what each EEPROM block holds, the formatter's layout modes, and when each hook runs.

`tests/test_os_rom.py` runs five of these on the OS ROM.

### S-320 · Every document read beside the ROM

S-316 did this for the comments. This did it for `book/` and `doc/`: scripts first, for what a program can check, then a
reading of all of it, checking doubtful statements against the disassembly or gauntpy. Not every sentence was
re-derived: the OS ROM chapter in particular was spot-checked. No game code changed; what was wrong was the writing.

* **63 cited addresses were inside an instruction**, mostly the address of its operand. Each now names the instruction.
* **The OS's "asynchronous EEPROM read" is a queued write.** OS call 0x24E reads only in mode 0; any other mode queues
  the caller's ten bytes to be written (0x4858, 0x4398). It is how the game saves its settings. The book had it right.
* **The door routines were described as wall routines** (doc/04 §13): 0x5F77A, 0x5F7F0, 0x5F876 and their three tables.
* **Friendly fire** (chapters 2 and 3): stun is tested first and costs no health; then a hurt level takes 2 whatever the
  shot; then a super shot takes 10 on any other level. Only invulnerability protects.
* **Killing the dragon fails *Don't Get Hit*** for the killer, where doc/04 §8.3 said it completes it.
* **Names marked Unknown that the ROM does test**: the four dragon state bits (through A3), the thief's three odd mode
  bits, the legend screen's mode, and three settings bits the game itself reads.
* **What runs when** (doc/03 §2.4): scrolling, the treasure timer, the random walls and the score display skip modes the
  table said they run in.
* Also: the title's motion records, the join and thief sounds' tables, the contact timers' start value (-16), the cyclic
  walls' 121 calls, the portrait frames' addresses, what `start_attract_to_game` sets up, S-319's "to either side of
  down", and references to two files no longer in the repository.
* **The demo tolerates its starting values.** 3,000 demos in gauntpy, each from a random seed, transporter position and
  forcefield step, all took the Elf to the exit, between iterations 6,910 and 7,066 (doc/04 §6.3).

`tests/test_documents.py` keeps the part a program can check: cited ROM addresses are whole instructions, cited sections
exist, a table row's size is the length of its range, and the OS jump table is the ROM's.

### S-319 · What a dead hero leaves behind, and what a bag is worth

S-318's leftover throw raised the question of what else survives a death. It was searched for, not guessed at: 62
flights in gauntpy, and at every join, game start and demo each value that differed from power-on was undone in turn and
the same input played again. Per-hero values no flight left set were then forced before a join. What mattered was
confirmed on the ROM. gauntpy already did all of it; none of it was documented.

* **Poison dizziness** (0x905F48) waits for the next hero in the position, through a game over too. Played on the ROM and
  gauntpy together: poisoned, dead with 1,190 frames left, back with 1,190.
* **A blow in progress** (0x9049AC) is finished by the next hero if it points down or to either side of down. In position 1 or
  3 it spoils one demo as a throw does. Played from a real fight through two demos on the ROM, and
  `demo_compare.py --poke fight` matched MAME 0.289 for all 7,200 frames.
* **A bag's value** (0x904B56) is one word for the whole level. Killing a thief who carries a potion, a key or a power
  sets it to 0, so every other bag pays nothing, a dragon's included; so does such loot put back on the next level.
  Killing one who stole nothing sets 500. The demo never sets it, so the Elf's bag pays what the last game left
  (`--poke bag`, the whole run matched, scores included).
* **An ordinary bag says 500 and pays 100.** The popup is value / 1000 + 1, and picture 1 reads 500. Chapter 8 had said
  the popup shows the bag's value.
* Harmless: the hurt cry's countdown, the red flash, one frame's held-off move, the step the walk starts on.

Also corrected: any wholesome food cures dizziness (0x51BF8, 0x51CDA), not only a potion. `demo_compare.py` now compares
the Elf's score, and lists iterations MAME ran late instead of stopping there (rule 110): the blow's run has one.

What the search covers: gauntpy's own state, over the first 400 frames after a join or a new game and the whole of a
demo, plus seven second games of 5,000 frames for the values the party shares. Left out on purpose: screen, colour and
sound memory, the maze's records, the random seed, the high scores, the clocks and the buttons' debounce.

No game code changed.

### S-318 · The secret tricks spelled out, and the throw that spoils the demo

Two things players remember, checked against the ROM.

**The seventeen secret tricks** were documented in four places and in full nowhere. Every read of the live trick
(0x904065) and the exit test (0x52B40) were gone through, and `doc/05` §3.17 now has one table with each condition and
its address; chapter 13 has the same in plain words, with the fourteen trials inside the room. Four things we had written
were wrong:

* The book said the food trick needs super shots. Ordinary food broken by any shot counts (0x4B904); only the tough kind
  needs one, and poisoned food never counts.
* `doc/06` named the wrong trick for eighteen mazes: diet and treasure were swapped, and four secret-wall mazes read "into
  exit". `test_secret_tricks.py` now holds the column to the maze headers.
* `doc/04` §10.6 had tricks 1 and 2 tested on the pad's neighbours before the jump. They are tested on the landing cell,
  and on whatever the hero overlaps once landed, as §7.2 already said.
* One trial shows no condition and has one: 0x53 pays only if no monster or generator is left. Nothing said so plainly.

**A throw left over from the last game.** A hero who dies winding up a throw leaves `player_shooting` (0x9049B4) set, and
no reset touches it. The next hero in that position finishes the throw. When that is the demo's Elf, position 1, the shot
comes as soon as the opening message clears, the first steps are partly lost, and the Elf never reaches the exit; the
showing after that is normal. The red and green heroes who join the demo late can spoil its end the same way. gauntpy
already did all this. It was played from the coin to the second demo on the ROM and in gauntpy together with no difference,
and `demo_compare.py --poke throw` matched MAME 0.289 for all 7,200 frames. Now in `doc/04` §6.3 and the appendix of bugs.

No game code changed.

### S-317 · Why the Warrior cannot shoot through a diagonal gap

Asked whether this was written down: it was not. `doc/05` listed the shot sizes, and nothing said what they mean in play.
It is a rule and not a bug. A shot hits when its distances from a wall across and up are each under one size (0x40B98)
and together no more than another (0x40BB0). Between two walls that touch at their corners that sum is 16 pixels all
the way along the diagonal, and the Warrior's limit is 16. The Valkyrie's and Elf's is 12 and the Wizard's 14.

Checked by firing 4,992 shots on the ROM and in gauntpy: each hero, each diagonal, with and without Shot Speed, from up to
two cells back and up to six pixels off the line. None of the Warrior's 1,248 got through, some of every other hero's
did, and the two agreed on every frame. `test_only_the_warriors_shot_cannot_pass_a_diagonal_gap` keeps a sample. Now in
`doc/04` §26, `doc/05` and chapter 2 of the book. No game code changed.

### S-316 · The comments, read beside the ROM

Every check compares code, and none reads a comment. gauntpy is there to be read in place of the assembly, so a comment
that is wrong misleads just as code would. All of them in `gauntpy.game` were read, the addresses they cite were set beside
the ROM's instructions there, and the tables beside the ROM's words. No game code changed, but for
a constant only the tests used, which is now theirs.

**What was wrong.** About three dozen statements, out of some 1,900 cited addresses and 133 tables that name one. Nearly
every address and all the tables were right; the sentences around them had aged. The ones that would mislead:

* **Shooting a mugger** (0x4B7F0) was said to slow it down or drag it back. The first ordinary shot makes it *faster*, as
  fast as the thief; the next one kills it. `doc/` and `book/` did not mention this and now do.
* **The short message boxes** (0x4C4D0-0x4C4F8) are used in play, not in attract mode.
* **`thief_speed`'s** two values were named the wrong way round, though the code had them right.
* **`monster_anim_moving_ptrs`** (0x40DDA) holds the walking pictures, not the attack. (Wrong: it is the
  strike after all, S-323.)
* **A generator's eight tries** take the cardinals from a random start on, then the diagonals, and last the cardinals it
  skipped. Two comments said all four cardinals come first.
* **Joining**: only a level's first hero takes a start cell, and the starting health comes with the coin.
* **Descriptions of code that has gone**: a wall-damage table, an exit animation "left to the renderer", what the port "used
  to" do, and routines said to be in files they have since left.

**What stops it.** `tests/test_comments.py` checks that each name, file, issue and section a comment gives exists, that
`module.name` is in that module, and that no cited address falls inside an instruction, which 63 citations here did
and 23 in the tests and tools (most were ends of ranges). The last two checks cover those folders too. It cannot tell whether
a sentence is true. The reading did that, once.

### S-315 · Another look: one routine at a time, at the limits it tests

The flights and the altered states of S-314 play on for whole frames, so they meet a routine's limits only when play
leads there. This one asked, for every comparison `gauntpy.game` makes, whether any check had tried it both ways and
at its limit; 528 of 2,589 had not. It then called the routines on their own. No difference it found has been seen in
play, and for most of them something else in the game rules it out.

**How it looked.** `tools/routine_fuzz.py` stops a flight, gives the fields one routine tests values at and around
their limits, moves the heroes, shots or monsters it measures from, calls the ROM's routine and gauntpy's, compares all
the lockstep does and the result, and puts both sides back. It covers 105 routines and is the "single routines" check
of a full run. Against the code before this entry it reports all eight differences below; after it, none in 305,000
trials. Many of the limits it still does not try were read beside the ROM, not all. The RAM the ROM writes that no comparison sees was
gone through as well: all of it is derived, unread or the operating system's.

**What differed, now as the ROM has it.**

* **A monster's shot at the dragon** (0x40A50-0x40A66). The ROM takes the size of the head's box by the shooter's
  character with no test for a hero, so a monster's shot reads the joystick words or the lobbers' shot speeds instead.
  gauntpy used the Warrior's box. Only two scratch words show it (0x904024, 0x904026). One recorded run did send
  a monster's shot there, and both boxes gave the same answer.
* **Whom the thief goes after** (0x4DFF6). Any nonzero status will do, so a hero on the way out of an exit counts, and
  a wealth of 0 never does. gauntpy asked for a hero in play.
* **A poof with all four effect slots in use** (0x47C4E). `tport_cycle_start` does not limit the channel to 0-3; only
  `shot_impact_spawn` does. A thief with no victim passes -1, which is slot 0x0C and the byte before the counters.
* **A coin for a hero with no health** (0x488CA) leaves the bonus multiplier alone. gauntpy put it back to 1, as the
  hero's death already had.
* **Walking by a dragon both waking and stunned** (0x54AAA-0x54ADA) ends the stun. The dragon is never both.
* **When Fire may end the initials** (0x49FAA) is a signed test.
* **A shot's probe that wraps outside the maze** (0x40A94) is taken as the ROM takes it. gauntpy stopped with an
  assertion.
* **`thief_find_aligned_shooter` with no thief** (0x4FCF0) reads cell 0. gauntpy returned early; nothing calls it so.

Two data-flow reviews that explained the thief's away went with them, and five for the dragon's box are new.

### S-314 · Another look past the flights: tables read whole, and states changed by hand

The flights compare gauntpy with the ROM only in states their heroes play into, and a table only where a level draws
from it. This looked past both. No difference it found has been seen in play.

**How it looked.**

* **The tables.** The 174 tables in `gauntpy.game` are in the ROM word for word. Those that come through gex (floor,
  wall and hub stamps, palettes, and each object's picture, size and place) are now checked whole by
  `tests/test_rom_tables.py`.
* **Changed states.** `tools/state_fuzz.py` stops a flight, changes the same thing on both sides (RAM fields, objects,
  heroes, monsters, or a jump to any level with any settings), runs both on, compares every frame, and puts both back.
  It is the "altered states" check of a full run.
* **The reviewed differences.** Each reason in the three review files was read again.

**What differed, now as the ROM has it.**

* **A hub's stamp with no beam, or with four** (0x5BA70). gex's `ff_map` had tile 0xFAE where the ROM has 0x4AE, a typo.
  No maze has such a hub. gauntpy now reads the ROM's own table, and gex, a repository of its own, is corrected and
  checks its copy against the ROM.
* **A hero placed on a level is out of any transport** (0x48ECE). gauntpy left `player_tport_phase` alone, reviewed as
  having no effect because the phase is always -1 by then. A level change forced in mid-transport shows it is not: the
  hero arrived with the transport still counting. Letting a treasure or secret room's clock run out in mid-transport,
  in 154 cases, did not bring it about, so whether play can is not known.
* **The transport and thief effects run while their record has a picture** (0x471C6, 0x472D4). gauntpy also asked that
  the count not be negative.
* **The bonus multiplier is drawn as "0" plus its value** (0x45A1A). gauntpy stopped at 9; a party's cap is 8.
* **The walk counter's test before a throw is signed** (0x47BB8), as are the ones after a step (0x4ABE0, 0x4ABF4).
* **The next maze and level are taken as they stand** (0x4D8E2, 0x4D8EC). gauntpy had fallbacks for zero.
* **The hurt timer just loses 6 a frame** (0x4020E), with no floor at 0. It is only ever loaded with 0x12.

Three data-flow reviews went with them. Two differences stay, both past any value play reaches: a random wall's low mark
compared unsigned when the current wall is 0xFFFF, and the sign of some timers at 0x8000 and above.

Forty flights of changed states (21,168 trials) agree, as do all 50 flights, the 27 checks, 4,955 tests and all 87,233
hero moves.

### S-313 · Names that match the documents

gauntpy, `doc/05` and `doc/07` now call the same thing by the same name, so a name found in one can be searched for in
the others. A field of `Player` leaves off the document's `player_`. `tests/test_document_names.py` holds the RAM
fields, the one-to-one routines and the constants to it, and lists the eight fields that keep a name of their own, with
why. No behaviour changed.

* **gauntpy took the document's name** where that one was right. RAM: `floorcolor`, `wallcolor`, `floorpattern`,
  `wallpattern`, `demo_timer`, `ptr_dialog_pos`, `tport_frame_counter`, `tport_transition_mob`, `tport_saved_picture`,
  `repulse_timer`, `dizzy_timer`, `invis_timer`, and on `Player` `facing_dir`, `damage_total`, `scorepercoin`,
  `coincount`, `name_entry_scroll_velocity`. Routines: `refresh_tile_visual`, `pf_floor_draw_xy`,
  `wall_place_playfield_update`, `pf_stamp_update`, `alpha_clear_rect`, `name_entry_draw_char` and `_large_char`,
  `scroll_apply`, the three `dragon_...` helpers, `eeprom_load_config`, `eeprom_write`, `level_splash`,
  `monster_special_handler`. Constants: `PlayerStatus` (`INITIALS` was `DYING`, though a hero there is entering
  initials), `PlayerPower`, `GSETTING_*`, `MAZENUM_*`, and some forty tables. Demo mode (-3) was called the secret-room
  mode in `shot_damage`.
* **The document took a new name** where its own misled: `door_traverse_*` push walls (`push_wall_*`, and up and down
  were swapped, as they were in `ray_march_*`), `failed_door_post` is `settle_pushed_wall`, `dragon_update_segments` is
  `dragon_update_fire_lock`, `ptr_dialog_box_x/y` are `dialog_box_column/row`, `playfield_palette_index` and
  `playfield_special_variant` are `floorcolor` and `wallcolor`, `tport_saved_mob_state` is `thief_tport_saved_picture`,
  `thief_stolen_item` is `thief_anim_counter`, `mob_depth_list_head` is `mob_depth_list_tail`. Tables:
  `shot_reflect_hdelta`, `_vdelta` and `_sound_tbl` are `player_shot_spawn_h_offset`, `_v_offset` and
  `player_shot_sound_ids`, `score_spin_picture_cycle` is `tport_transition_pictures`, `generator_spawn_vpos_correction`
  is `generator_spawn_tier_penalty` (it comes off the H word, 0x493E4) and `character_announcement_speech_ptrs` is
  `coin_slot_sounds`. The radare2 files and `doc/generated/` follow. Older entries here keep the old names.
* **Defined once.** Sign extension and ROM word reads (`game/words.py`), the level-flag, settings and maze-number
  constants (`constants.py`), the alpha screen's size, the object strength table, the projectile pictures and the
  joystick table each had two to five copies. Functions that only called another are gone.
* **Cleared.** The work-package labels in comments, notes on what the code used to be, and imports nothing used.

A state dump saved under the old names still loads (`host/state_dump.py`).

All 50 flights and the 26 checks pass, as do 4,831 tests and all 84,501 hero moves; 67 call differences are reviewed, one
more than before, because `check_forcefield_collision` now shows its call to `pf_isff`.

### S-312 · The Python code no comparison ran

`rom_coverage.py` says which of the ROM's code the comparisons run. Nothing said the same of gauntpy's, and a count in
S-309 found about 300 of its 7,864 statements in no comparison. A full run (`check_all.py --flights 50`) now records
every statement of `gauntpy.game` that runs beside the ROM, in the flights, the checks and the tests that run it, and
ends with `tools/python_coverage.py`, which fails on any left over without a reason in `PYTHON_COVERAGE_REVIEW.csv`.
A test in the suite fails if a reason names code that has gone.

Of what it listed, most went one of two ways:

* **Removed.** Helpers nothing called, guards for states neither side can reach, tables and names left from earlier
  shapes, second copies of a routine (`magic_press_edge` had one), and arms the ROM's callers never take, such as
  `pf_replace` stamping anything but floor or an exit.
* **Tested.** `test_rom_unplayed_code.py` (218 tests) puts the original and gauntpy in the same state and calls the
  routine on both: stored initials and scores against the OS, high-score tables, the stored maze rotation, transporter
  landings, a thief's dodge, its corner squeeze and what it steals from a hero with nothing, shots at the maze's top
  and bottom, a field of 62 forcefield beams, walls a level hides, and more.

61 of 7,492 statements are left, in 46 places, each with its reason: they serve the host or a start without the ROMs,
report a lock-up or an impossible record, or stand for a branch the ROM has and never takes.

**What it turned up.** None of it had shown in a flight:

* **The games counter's limits are signed tests** (2000 at 0x4307E and 0x46A72, 1800 at 0x49DB4), so a stored count of
  0x8000 or more, which only a damaged EEPROM holds, is kept. gauntpy cleared it.
* **The IT label.** A death clears the dead hero's own label (0x469D2), and the end of an exit only forgets who is IT
  (0x4A6D6-0x4A6E6) and draws nothing. gauntpy redrew every hero's label at both.
* **The dragon's aim wraps in both axes.** The distances are word subtractions (0x53DEC, 0x53E00); gauntpy wrapped the
  horizontal one only.
* **A thief that fights with no way to go** has direction 8, and the ROM's index runs past the fight pictures into the
  idle ones (0x4ED16-0x4ED48). gauntpy left the picture as it was.

One difference is left: a stored maze number of 118 to 127, which only a damaged part holds and which names no maze.
The ROM tests it by reading past its pointer table and keeps it; gauntpy goes back to maze 5. A stored byte of 0x80 or
more is negative there and reads outside the maze ROM; it was not compared.

**Checked:** all 50 flights and the 26 checks pass, and 4,820 tests. The reviewed differences are down to 66 calls and
158 data accesses. A statement counts as run whichever way its conditions went, and even if nothing compared
its result, so the check finds code nobody has looked at, not every mistake.

### S-311 · Hero movement, in the ROM's own shape

gauntpy moved a hero with the ROM's results but not its structure: probes, wall answers, shoves and the move into the next
cell were spread over helpers that matched no routine, a fight had a return value of its own, and an occupied cell
was dealt with later, by `main_move_players`. `player_movement.py` now has one function for each of the ROM's, with its
arguments, results and order:

* `player_try_move` (0x41BF0) takes the speed in position units and the raw joystick word, and calls
  `player_try_move_core` (0x41C30), whose four arms run right, left, down, up. Everything ends at `_finish_move`
  (0x424CA), which meets what stands in the new cell and moves the record. A shove enters the core for the other hero.
* `probe_up`, `probe_down`, `probe_left` and `probe_right` (0x425D0-0x4270C) return the blocking cell. The lookup they
  share (0x42648) is the monsters' own (0x407A6), the same code twice in the ROM, so it is one function.
* `push_wall_right`, `push_wall_left`, `push_wall_down` and `push_wall_up` (0x4280E-0x429D0), and `settle_pushed_wall`
  (0x427B4).
* `mob_collision_test` (0x52192) answers as the ROM's does: nonzero lets the hero through, 0 blocks, and a fight sets
  0x904A0E on the way. `main_move_players` clears that before the move and reads it after.
* `supersorc_place` (0x5FDE0) finds the Super Sorcerer a cell, and its two callers move the record, as in the ROM.

**What it turned up.**

* **One difference in play.** The ROM turns a hero with the table at 0x5811C, where opposite directions held together
  give 0, up. gauntpy read 0x580FC, where they give 8, none, and kept the old facing. A joystick cannot do that, and
  the flights' pilot never does, but a keyboard can.
* The old code returned early for a hero with no slot and for a move into row 0, and kept its own guards against a hero
  shoving itself. The ROM has none of these, and gauntpy no longer does.
* doc/ had the wall pushes as door routines, with up and down the wrong way round, and called the hero's index they
  read from the stack a coordinate. What a zero return means was marked as inferred; it is now confirmed.

**Checked** in the new `test_rom_movement.py`, which enters each routine at its own address with the ROM's registers, from
the same random surroundings on both sides: the probes, the pushes, the wall's settling, and 1,200 whole moves with
every speed and every stick position, comparing all 1024 records and the words a move writes. Aimed cases cover the
nudge off a wall's corner at every overlap, and a step onto a transporter. Eleven mistakes planted in the code show what
the tests catch: nine fail, and the other two cannot change a result. `rom_xcheck_plugin.py` runs on parallel workers
now, and all 84,501 hero moves the suite makes match. All 50 flights and the 24 checks pass, and 4,609 tests. The data
flow is down from 173 reviewed differences to 164; the call graph stays at 70, one gone and one the tool cannot
follow (a call through a register).

### S-310 · The maze decoder and level setup, in the ROM's own shape

gauntpy unpacked a maze with gex's decoder into a dictionary of cells, then mirrored it, placed its objects, and patched
up what the order of writing had changed. The results matched, but the code could not be read as the ROM's. It is now a
port of the ROM's routines, one function each, in `game/maze.py`:

* `maze_decode` (0x4C1BC) walks the record's tokens and writes each object straight into the MOB table, through
  `maze_place_object` (0x45E40) and `maze_tile_write_at` (0x4631C). There is no decoded copy: `state.maze` and
  `game/maze_data.py` are gone, and what read them reads the records, as the ROM does.
* `maze_new_level_setup` (0x438AE) and `maze_setupnew` (0x44AC2) are two routines again, and `maze_scan_objects`
  (0x43D8C) does all three of its jobs: the start, the exits and the foods to take away. `maze_floor_decor` (0x5EA00) and
  `maze_init_walls` (0x5F2C0) are the drawing passes.
* `find_maze` (0x40C78) reads the ROM's bank and pointer tables, and `ptr_maze_data` holds the maze's record. The callers
  (the start of a game, the level end, the secret rooms, the attract screens) select the bank, load the flags and set up
  the level in the ROM's order. The floor and wall colours and the floor pattern are kept as the ROM keeps them
  (0x904B58-0x904B5C).

**Four small things came of it.**

* `maze_place_object` writes a wall over a sprite without taking the sprite out of the depth chain; gauntpy took it out.
  It shows only at level 9999, on some mazes with the vertical mirror, where a dragon's anchor moves onto a cell a wall
  then fills. None of the 14,663 loads below shows it.
* The debug level skip leaned on the old loader to zero the count of active heroes; it does so itself now.
* State dumps written before this still load: the reader turns their decoded maze back into a record.
* The open entry on `ptr_maze_data` is explained and closed: 0x3E4B7 in the harness and 0x384B7 on MAME are maze 93's
  pointer in two copies of the ROM. The combined `row10.bin` adds 0x2000 for each bank to its table; the split chips MAME
  loads do not. The Slapstic's window repeats every 0x2000, so both read the same byte.

**Checked** against the ROM one routine at a time in the new `test_maze_decode_rom.py`: `find_maze`, and `maze_decode` for
all 117 mazes under each mirror and wrap, `maze_tile_write_at`, and `maze_scan_objects`. `level_load_check.py` finds no
difference in 14,663 loads and 3,000 panels. All 50 flights and the 24 checks pass, and 4,570 tests. The call graph is
down from 87 reviewed differences to 70, and the data flow from 178 to 173, with the three new fields traced.

### S-309 · The RAM words nothing compared, and four differences they hid

`ram_map.py` said its UNCOMPARED list named every annotated field the lockstep leaves out, and the handoff said every
mirrored RAM word was compared. Neither was true: about two dozen words were in neither table. Four differences
came of looking at them:

* **The cyclic-wall codes were cleared on every level load.** The ROM writes them (0x910600) at one place, 0x52F84 in
  `maze_forcefield_setup`, which runs only on a level with cyclic walls (0x44C32) and starts at cell 0x20. Every other
  level keeps the last one's. It matters to one reader: a thief fleeing over a route never learned takes the table's
  last word (0x9106FE) as the far pad (S-295). Of eight flights looked at, the word differed for whole levels in six.
  Called on both sides with two of the words seen there, 0x0200 and 0x0300, the ROM's thief lands at 0x205 and 0x305
  and gauntpy's landed at 0x005. No flight is known to have shown it. `select_forcefield_delay_profile` no longer
  clears the codes or the beams, and `maze_forcefield_setup` leaves bytes 0-7 alone.
* **`sound_response` stopped at the board's acknowledgement.** On 0xFF with the holdoff on, the ROM clears the holdoff
  and goes on into the idle handling (0x42D36-0x42D40), so the frame still tests the fault bits and counts the idle
  timer down. gauntpy returned. Nothing answers for the board in a flight, so none could show it.
* **`thief_tport_active` was cleared when a thief dies in mid-transport.** Only 0x4ECDC clears it in the ROM, before each
  step the thief takes, so this changed nothing in play. `thief_setup` also cleared `thief_tport_dest`, which the ROM
  does not.
* **The demo's recorded input was armed a frame late.** `attract_demo_init` loads the Elf's timer and clears the other
  three (0x44A38-0x44A70) as the screen starts; gauntpy left it to the first `main_move_players`. The first record holds
  nothing, so only the timer (0x904B77) showed it: seeds 1202 (frame 2704) and 1201 (frame 11877), once compared.

The lockstep now compares twenty more words from `ram_map.py`, and, in `game_run.py`, the redraw flags (0x904908), the
initials, the sound ring, the forcefield delays, the cyclic-wall codes and the beam table. UNCOMPARED names the rest,
with the reason for each. One difference was the harness's own: gauntpy boots under the factory settings, and
`--settings` with attract sound off left `title_intro_state` two titles out of step. `level_load_check.py` compared the
cyclic-wall codes only on levels that have such walls, which hid the first difference; it compares them on every level.

The data flow was traced again with the new fields: 4,245 accesses, and 21 more differences, all of form, reviewed (178
now). All 50 flights and the 24 checks pass, and 4,519 tests. New ROM tests: 864 cases of `sound_response` and level
loads over old cyclic-wall codes, both of which fail on the code before. doc/05 called 0x904A0E `movement_blocked`: the
ROM sets it when a hero's move ends in a fight (0x52492, 0x5257E), and it is `player_fight_contact` there now, as here.

**Still not covered:** gauntpy statements no ROM comparison runs. A count on this day found about 300 of 7,864: guards,
settings loading, sound recovery and small helpers. Nothing kept that count up to date until S-312.

### S-308 · A missing-ROMs test that failed where the current directory holds `ROMs`

On Windows one test of the suite failed: `test_clear_actionable_error_when_env_unset` unsets `GEX_ROM_DIR` and expects an
error, but gex then looks for `ROMs` in the current directory, and the test took it that there is none. Started from the
repository root, or from any directory with a `ROMs` in it, the suite failed the same way on the Mac. The test now stands
in an empty directory. All 4,515 tests pass from `gauntpy/` and from the repository root, and
the owner reports that they all pass on Windows with the fix. Only the test was at fault.

### S-307 · The sixteen screen flights match on Windows too

The owner's comparison on the Windows checkout gives "16 flights compared, no differences". Its captures had been out of
date since S-291 changed every flight's fingerprint, and it had only the first thirteen. Both machines now have all
sixteen, `blank-death-16227` among them. No code changed.

### S-306 · The last 1,000 seeds, with no differences

Seeds 19000-19999, the final batch by the owner's decision: all 1,000 flew 30,000 frames with no differences, and none
locked up. That makes 10,000 new seeds since S-289, of which thirty-six differed or stopped. Those thirty-six were flown
again on the current code: the twenty-four fixed ones have no differences in 30,000 frames, the ten row-31 squeezes
(S-236) differ where they did before, and 16227 and 16663 lock up in both programs on the same frames. The other seeds
flew clean on the code of their own batch; those from 17800 on flew on the current code. Seeds past 19999 have not been
flown.

### S-305 · 600 more seeds, with no differences

Seeds 18400-18999: all 600 flew 30,000 frames with no differences, and none locked up. Nothing changed but the totals.

### S-304 · 600 more seeds: three more row-31 squeezes, and how column 0 locks up

Seeds 17800-18399: 597 of 600 flew 30,000 frames with no differences. The other three are the open row-31 thief squeeze
(S-236): 17821 (`--pilot 2 --thief`, frame 17582) and 17822 (`--pilot 1 --thief`, frame 29449) at cell 0x40C, and 17944
(`--pilot 2 --thief`, frame 5610) at 0x400. No game code changed.

**The ROM locks up after all three**, and so does MAME. 17822, 2 frames on: slot 0x0C is a Lobber's shot on the list, which
loops. 17821, 47 frames on: the thief walks back to row 0 and the first entry is left 0, as in 815. MAME stops in the same
pass from two start points each. 17944, 87 frames on; that far on MAME needs the pilot's own input past the squeeze,
and then it stops in the same pass from five start points of six, and 34 passes sooner from the sixth.

**Column 0 can lock up too.** S-303 said of it only that four games ran on. When the thief goes from 0x400 round to cell
0, unlinking it (0x5DD68) empties the whole list. The monster walk ends at once on an empty list, so the game plays on until
something is filed: a Lobber's shot in 17944 (lost at 5659, filed at 5697), slot 0x0E in 15233 (5569, 5662). 14631 lost
its list too, at 6253, and a monster's step (0x5DEB4) brought it back at 6451. With the pilot's input 15233 still does not
freeze on MAME, from four start points: the level overruns there and the game goes another way.

gauntpy alone flies on 3,000 frames past the squeeze in all three. The book's entry and doc/04 are brought up to date.

### S-303 · 600 more seeds, and what the row-31 squeeze does next

Seeds 17200-17799: 599 of 600 flew 30,000 frames with no differences. 17606 (`--pilot 1 --seam`, frame 14445) is the open
row-31 thief squeeze (S-236), at a new column: cell 0x401, whose link word is the VBLANK count. No seed locked up before it
differed.

**The original can lock up after it.** A flight stops at its first difference, so nothing had looked further, except for
13746 (S-296). Run on past the squeeze, the ROM never leaves the monster walk in four of the eight games: 11647 (20 frames
on), 815 (47), 17606 (47) and 15233 (181, with the pilot's input). MAME freezes on the same frame in the first three and
resets (17606 from four start points, 815 from two, 11647 from one). 15233's level overruns at once on MAME, which played another game and did not freeze.
In 11647 cell 0x40A reads as slot 0x0A, a shot in flight, and the list loops; in 815 and 17606 the thief walks back to row 0
and the list's first entry is left 0. 13746, 14336, 14631 and 16283 ran on for 4,000 frames.

**gauntpy broke where the original went on.** It folded cell 0x400 + c back to c. At column 0 that is record 0, the end of
the list, so the whole list vanished, and 22 frames later the monster walk raised `EndlessWalk`, which since S-301 says the
arcade program would have frozen too: wrong in 13746, 14336 and 16283. It now takes the second step, to row 1, which is
what the ROM does whenever the H word is not 0, and flies on past the squeeze in all of them. The spill itself stays
unmodelled, by the owner's decision (S-236), so these flights still differ from the ROM at the squeeze.

Test: a squeeze down from row 31 at columns 0, 1 and 10 leaves the list whole; the three cases with an empty H word fail on
the code before. The book's entry and doc/04 tell what follows.

### S-302 · 600 more seeds: a second way to the lock-up, and the display enters the list at every band

Seeds 16600-17199: 599 of 600 flew 30,000 frames with no differences, and 16663 (`--pilot 1 --thief`) locks up in both
programs at frame 23815, in the monster walk (0x40E6A) and not in an insert as 16227 did.

**The Warrior blanks itself.** 23731: the thief squeezes onto the Warrior, standing at 0x240, past the same off-by-one
test (0x501A2), and from 23740 the two share the placeholder's record. 23771: the Warrior starts a squeeze. 23778: the
thief walks off with the record. 23780: the Warrior's picture is saved from the empty cell (0x50642), 0. 23792: it lands
at 0x29E; 23802: the 0 is put back on it (0x50BAE). 23814: a Grunt steps on and the list loops; the next pass never ends.
MAME agrees on all 214 passes from 23600 under its own timing, stops in the same pass and resets 1.2 seconds later. With
0x501A2 patched, and gauntpy to match, 16663 flies 30,000 frames with no differences.

Nothing in the game code changed. The lock-up error no longer says there is one known cause.

**The renderer.** S-301 had it stop at a loop, which lost everything lower on the screen. The hardware enters the list
again at every 8-line band (doc/01 §8.4), and MAME's frozen screens show everything past the next entry. gauntpy now
enters at every band too, which also covers a list that is cut short (the exit that lands on the thief). A record the
hardware would draw in some of its bands only is drawn whole. The sixteen screen flights match as before. 16663's level
overruns too often on MAME for `screen_check.py`, which wants passes on time, so it is not one of them; compared under
MAME's timing in a one-off, the blank Warrior's block looks the same in both, and the frozen screen differs in 2,287
pixels: the clipped row, and monsters MAME went on moving while it was stuck.

The book's entry tells the second case, with a picture, and "An exit that lands on the thief" no longer says that nothing
below the exit is drawn. Test: the ROM and gauntpy take a hero without a record through a whole squeeze to the same loop
(gauntpy already did). Seeds past 17199 have not been flown.

### S-301 · a lock-up stops gauntpy with an error that explains itself

The owner decided it: where the original locks up and the watchdog restarts the cabinet (S-300), gauntpy stops with an
error and does not act out the restart.

- `EndlessWalk` now says which search never ends and which records the list leads back through, or that the record the
  search stops at has left the list. A note says what the arcade program does and where the book explains it.
- The player (`host/application.py`) closes the window, adds the level, maze and frame, saves the state as F4 does, and
  lets the error go on, so Python prints the traceback and the notes. `game_run.py` still reports "both lock up".
- The renderer stops at a record it has already drawn, as MAME does. It used to raise the error itself, which would have
  stopped a game over a loop that the game's own searches had not run into.

Checked in the player: a state saved at frame 6112 of seed 16227 and loaded with `--load-state` stops at frame 6114 with
the error, and the state it saves loads again.

**Where it starts.** The thief squeezes through corners here; S-300 and the book said it transported. The test that should
keep it off a hero's cell is off by one (0x501A2, `blt` for `ble`) and misses the first player's hero, both times. With
that branch patched in the ROM and the same change in gauntpy, 16227 flies 30,000 frames with no differences. gauntpy
keeps the original's test. The book's entry is now a full account, with a picture of the frozen screen, on which the
ghosts past the loop are gone; doc/04 §24 has the addresses.

### S-300 · 600 more seeds, a lock-up in the original, and depth keys kept across levels

Seeds 16000-16599 passed 597 of 600. 16283 (`--pilot 1 --seam`, frame 29982) is the open row-31 thief squeeze (S-236).

**The original locks up** (16227, `--pilot 1 --thief`, frame 6114). The ROM never left `moblist_insert`'s walk (0x5DD04):

- 6024: the thief transports to cell 0x95, where hero 0 stands, and its placeholder takes the hero's record. 6042: the
  hero transports on to 0xD7 and its record goes with it, so the thief's picture is put back on an empty cell.
- 6072: the thief, with no position, moves to cell 1 and leaves nothing there. 6074: it transports to 0xD7, again onto
  the hero. 6083: its picture is saved, and cell 1's is 0.
- By 6102 the hero has left 0xD7 and a Death has stepped in. 6105: the restore (0x4723A) writes 0 to the Death's picture.
- 6114: a ghost steps from 0xD8 to 0xD7. The insert takes picture 0 for a free cell and links the record to itself; the
  thief's sparkle (slot 0x1D) lies between the two in the chain, so the ghost's removal does not mend it. The next insert
  never returns.

MAME, started from the harness's RAM at frame 6000, agrees on all 113 passes, stops at the same PC in pass 114, and
resets 1.2 seconds later: 64 unanswered VBLANKs (0x401BE), then the watchdog. gauntpy raised "cycle detected" on the same
frame, so nothing in its game code changed, but the error is now its own class, `EndlessWalk`, and `game_run.py` reports
"both lock up" and passes when the ROM's pass and gauntpy's walk are both endless on one frame. gauntpy stops with the
error where the cabinet would restart (S-301).

**The blank Death is drawn.** MAME shows it as a blue and grey block, tiles 0-8. gauntpy's renderer skipped records with
picture 0, and gex's item table would have given it a blank 2x2. Both are fixed: every linked record is drawn at its own
size. `screen_check.py` has a new flight, `blank-death-16227`; two of its eleven screens differed before, and all are exact
now, with the other fifteen flights as they were.

**Depth keys outlive the level** (16395, `--pilot 1 --shoot`, frame 18419). The thief stood at cell 9 on the top row, which
is shot slot 9, and `main_handle_shots` removed it as a shot off the screen. The ROM walks the band entries from the slot's
depth key, and that was still 0xDE, left by a shot in flight when a level ended at frame 15387. gauntpy's level load makes a
new table and had cleared it, so the entries, and the cell the monster walk starts from, parted. `reset_and_load_level` now
keeps the keys, and the harness compares keys 1-29 every frame; all 50 flights agree.

Tests: the ROM and gauntpy keep the same keys over a level load (fails on the code before), remove a record by an old key,
and both walk for ever after a step onto a record with picture 0; the last two held before, but for the error's new class.
16395 flies 30,000 frames clean. Seeds past 16599 have not been flown.

### S-299 · the leftover countdown on MAME, and 600 seeds with no difference

**MAME.** The fake countdown a finished game leaves behind (S-297) holds on MAME. Seed 14328 (`--pilot 3 --coins 2 --rich
--warp`) was replayed with `mame_replay.py --follow` in two pieces, with a scratch copy of the Lua that also logged the
writes to the sound latch (0x803170) and the voice set (0x904BC2) after each pass. Every pass agrees.

- Frames 9850-10120, 270 passes: the set becomes 1 at frame 9915, and is still 1 when the last hero has died (10019)
  and the game is over.
- Frames 25430-26560, 1,130 passes, 8 of them late: from frame 25603, with 25 seconds left, MAME's game sends the board
  0x4D-0x52, 0x51, 0x4D, 0x4C, 0x4B, 0x50, 0x4F, 0x4E, 0x4D, 0x4C (FOUR to NINE, EIGHT, FOUR, THREE, TWO, SEVEN, SIX, FIVE,
  FOUR, THREE), one a second, on the same frames as the harness. At ten seconds (26503) it sends TEN (0x53) and the set is
  cleared.

The replay starts from the harness's RAM, so the second piece was handed the stale set; that MAME's own game leaves it
set is what the first piece shows. The frames between, which the pilot's warps break up, were not replayed. The board was
sent the numbers; nobody listened to it. The book has a picture (`appendix_leftover_countdown.png`, frame 25785).

**Seeds 15400-15999** all passed, the first batch of 600 to find nothing. gauntpy's code did not change. S-300 flew the next 600.

### S-298 · 600 more seeds, and the order inside main_score_update

Seeds 14800-15399 passed 598 of 600. 15233 (`--pilot 4 --thief`, frame 5481) is the open row-31 thief squeeze (S-236):
the thief at 0x3E0 goes to cell 0x400 and the maze number becomes 15360. The other was gauntpy's:

- **A popup raised by a landing** (15354, `--pilot 2 --thief`, frame 5930). Hero 0's transporter landed it on a treasure
  bag, whose score popup took channel 1. `main_score_update` (0x4715E) is one loop over four indices: it ages popup i,
  then moves hero i, then ages effect i. So channel 1 was aged after the popup was raised, and the ROM's timer read 59
  where gauntpy's read 60. gauntpy aged all four popups first; it now runs the ROM's single loop. The same order decides
  which channel a popup takes when a later one is about to run out.

`test_a_popup_raised_by_a_landing_is_aged_in_the_same_pass_as_the_rom_does` runs five cases against the ROM; the two
where the order matters fail on the code before, and the other three hold on both. 15354 now flies 30,000 frames clean.
doc/04 section 25 described three loops run one after another; it now describes one. S-299 flew the next 600.

### S-297 · two thief entries on MAME, 600 more seeds, and a crash in the treasure countdown

**MAME.** Both newer thief entries hold, each on every pass under `--follow`, and MAME's own trace shows the event itself:

- Seed 13069 (S-295), `mame_replay.py --pilot 2 --tricks --from 5500 --frames 5900`: 400 passes. The mugger's placeholder
  is filed at cell 5 at frame 5568, the mugger is drawn there at 5614, and it has walked down to cell 0x26 by 5616.
- Seed 12545 (S-294), `mame_replay.py --pilot 1 --thief --from 28480 --frames 28800`: 320 passes. The thief reaches cell
  0x12C at 28527, the hero lands on it at 28532, and the thief leaves at 28551 in the hero's palette. The hero's slot is
  left on an empty cell; a ghost steps in, the hero draws and moves the ghost's record (28555-28559), and when that goes
  the hero has no position. S-294 had the two arriving together; they are five frames apart.

The book has pictures of both (`appendix_thief_top_strip.png`, `appendix_thief_hero_colour.png`).

**Seeds 14200-14799** passed 597 of 600. 14336 and 14631 are the open row-31 thief squeeze (S-236). The third crashed
gauntpy:

- **A fake countdown left by the last game** (14328, `--pilot 3 --coins 2 --rich --warp`, frame 25603, `IndexError`). The
  voice set was rolled at frame 9915, and the last hero died at 10019 with eight seconds left, so the game ended with no
  tally. The next game's first treasure room read the set at 25 seconds. The ROM tests only that six or more are left
  (0x4D378-0x4D3A0) and reads on past the five numbers; gauntpy's list ended there. It now holds the 36 bytes that the
  longest countdown, 26 seconds, can reach.

The crash was not new: the code before S-292 stops on the same frame. But doc/04, as S-292 left it, said that a stale
set is always cleared at ten seconds before it is read. That holds only after a tally, whose parked delay keeps the
voice silent until then; doc/04 and doc/05 are corrected.

`test_a_leftover_fake_countdown_speaks_the_bytes_the_rom_does` compares the sounds for every second from 6 to 26 but 10,
for each of the four sets, and fails on the code before for all four. 14328 now flies clean; S-298 flew the next 600.

### S-296 · 600 more seeds, and the thief off the bottom row again

Seeds 13600-14199 passed 599 of 600. The one that differed, 13746 (`--pilot 4 --thief`, frame 29765), is the open entry
for a thief squeezing down from row 31 (S-236, S-246), so nothing in gauntpy changed. The thief, at 0x3E1 on the bottom
row, squeezed down-left to cell 0x400, whose H-table word was 0. Its placeholder's link word landed on
`mazenum_current` (0x904000), and the maze number went from 9 to 15360.

The ROM was then run on alone for 3,000 frames with the sticks centred. It did not stop. The maze number stayed wrong
(15364 from frame 29774, when the thief arrived), and the thief stayed at cell 0x400 throughout. What the number does
at the end of the level was not run. The open entry, doc/04 and the book's appendix now say that the column decides
which variables are overwritten. S-297 flew the next 600.

### S-295 · 600 more seeds, and two more differences

Seeds 13000-13599 passed 598 of 600. Both that differed were gauntpy's:

- **A thief fleeing over a route never learned** (13069, `--pilot 2 --tricks`, frame 5568). The thief's escape led over
  pad 3, from which no hero had jumped, so its reverse route was 0. `thief_enter_tport` takes destination ID 0 with no
  test and reads the word before `tport_pos_table`, 0x9106FE (0x4FB30), the last two bytes of
  `cyclic_wall_assignments`; here 0, and with the far pad's nibble 0 too (direction -1, S-290) the thief landed at
  cell 5, on the reserved top row, and `connect_if_empty` filled pad 3's forward nibble. gauntpy refused IDs outside
  1 to the pad count, which S-290 had left because no flight had reached it. ID 0 now reads that word; IDs past the
  count stay refused, since `tport_find_id` cannot give one for a pad.
- **A hero placed while its hurt flash ran lost it** (13535, `--pilot 3 --warp`, frame 22782). `player_start_inner`'s
  per-hero run (0x48E62-0x48EDC) clears the damage counters, the damage sample, the forcefield and Death timers and the
  trick byte, but not `hurt_cooldown` (0x905F30). gauntpy zeroed it, which `DATA_FLOW_REVIEW.csv` had reviewed on the
  grounds that it is always 0 by then; hero 2, hit three frames before it rejoined, showed otherwise. The clear and its
  review row are gone (157 now), and `test_player_start_inner_clears_the_death_damage_counter` expects the flash kept.

Each has a test against the ROM in `test_rom_execution.py`; three cases fail on the code before. doc/04, doc/05 and
the book's appendix of bugs describe them. Both flights now fly clean. S-296 flew the next 600.

### S-294 · 600 more seeds, and a hero who shoves itself

Seeds 12400-12999 passed 598 of 600. Both that differed, 12437 (`--pilot 1 --seam`, frame 12748) and 12545
(`--pilot 1 --thief`, frame 28560), had one cause: hero 0 walked into the thief, whose record carried hero 0's palette
(0xC), and the ROM reported the step and lowered `movement_type` where gauntpy reported none. The hero-palette arm
(0x41D80-0x41D8C and its three siblings) takes the palette less 0xC as the hero hit and never asks whether it is the
mover, so the mover shoves itself: the recursive core (0x41E76) moves its own record against the same record, stops
with `movement_type` lowered, and the outer call clears the step bit (0x41E7E). `_player_index_at` returned no hero
for the mover's own palette and the probe was simply blocked. It now returns the mover too, and `_shove_player` starts
the shoved hero's move from the record its slot names, as the recursive core does, not from the probed cell.

How the thief came by the palette differs. On 12545 the hero's transport landing created its record on the cell the
thief's own transport had reached five frames before (frames 28527 and 28532), and the thief walked off with it, leaving the hero's slot on the
cell. On 12437 the thief walked up past the top of a wrapping maze, through effect slot 1, and came back down at 0x155
with H 0xA30C (frame 12747); where the nibble came from there was not traced further. Both are the ROM's, and the
lockstep agreed on them until the walk.

`test_walking_into_a_record_in_the_movers_own_colour_matches_the_rom` covers the four directions at both values of
`movement_type`; the four at 2, as `main_move_players` calls it, fail on the code before. doc/04 and the book's appendix
of bugs (with "The Warrior who turned grey", its converse) describe it. Both flights now fly clean. S-295 flew the
next 600.

### S-293 · the seven-day package limit kept in the project

`uv.lock` turned up modified on the Mac, without its `[options]` block (`exclude-newer-span = "P7D"`). The owner's
`uv run --script tools/mame_replay.py ...` at 11:17:10 on 17 December changed it to the second: `uv run` locks and syncs
the project first, and the limit lived only in the Windows uv's own configuration. The Mac has none (no `uv.toml` at
the project, user or system level, no `UV_` variable), so its uv 0.12.1 took the committed lock for out of date and
wrote it again without the limit. Nothing was installed but gauntpy's own editable package, and no version changed.

`pyproject.toml` now sets `[tool.uv] exclude-newer = "P7D"`. Tried on a copy first: without it `uv lock --check` calls
the committed lock out of date, and with it the check passes and `uv lock` leaves the file byte for byte as committed.
In the checkout, after `git checkout -- uv.lock`, `uv lock --check` passes and a `uv run` leaves the lock alone.
HANDOFF's advice to avoid `uv run` on the Mac is replaced. On Windows the project setting is the same span the uv
configuration there gives, so nothing changes.

### S-292 · the copy left behind on MAME, 600 more seeds, and two more differences

**MAME.** The S-291 copy left behind holds on MAME. `--follow` stops at the pilot's pokes, and on seed 11435 it pokes
the next level at frame 5070 and the next maze at 5081, so the check is two replays: `mame_replay.py --pilot 4
--tricks --seed 11435 --from 5071 --frames 5400 --follow` agrees for its 10 passes, through the landing at 5080, and
`--from 5082` for all 318 to frame 5400, past the end of the exit at about 5270. The screenshots showed what the
first write-up missed: from the landing the exit's dissolve is drawn on the landed record (0x4A796 writes through
`active_mob_ids`), and what stays is its last picture, a scrap of the hero a few pixels across. The book's entry is
corrected and has the two frames, `book/img/appendix_copy_left_behind.png`.

**Seeds 11800-12399** passed 597 of 600. The three that differed had two causes, both gauntpy's:

- **A hero with no position and the stick centred did not tell the thief** (12001 and 12124, `--pilot 1 --seam`,
  frames 14941 and 8459). Its record's words name the bottom-left corner, and the core's cell test moves it there
  and calls `thief_track_victim_move` (0x42526). gauntpy's centred-stick branch moved it in silence, so
  `thief_victim_pos` and the trail's arrow at the cell left parted. It now tells the thief as the walking branch does:
  after a move into the cell, or a teleport the cell starts, unless the cell refuses the hero.
- **The tally cleared the treasure timer and the fake countdown's voice** (12051, `--pilot 3 --coins 2 --rich --warp`,
  frame 9699). `show_level_end_bonus_screen` writes neither; the timer is cleared only by the last hero's exit
  (0x52E88) and the voice at the ten-second mark and on owning up (0x4D33C, 0x4D3CE). gauntpy cleared both, which
  `DATA_FLOW_REVIEW.csv` had reviewed as harmless; the lockstep compares the voice, and a room left during a fake
  countdown showed it. The clears and their two review rows are gone (158 now).

Each has a test against the ROM in `test_rom_execution.py`; three cases fail on the code before. doc/04 and doc/05
describe both. All three flights now fly clean. S-294 flew the next 600.

### S-291 · the thief's transporter on MAME, 600 more seeds, and four more differences

**MAME.** `mame_replay.py --pilot 3 --hoard --seed 10877 --from 8800 --frames 9200 --follow` first differed at
frame 8973, on the thief's next cell. `--dump` showed `thief_path_direction` (0x90404A) apart from pass 1: the
image `--from` hands MAME rounded every range to whole words, so the first, which should end on that byte, stopped
short of it (the word's low byte starts the sound queue, which is left out). The image now ends each range on its
last byte, and `mame_replay.lua` writes an odd chunk's last byte alone. With that, gauntpy, the harness and MAME agree
for all 400 passes, the thief's jump to five cells right of the pad (S-290) among them; MAME ran 32 of the passes
late, which `--follow` takes in. The landing cell was off screen, so no screenshot shows it. The 6,000-frame replay of
seed 142 still finds no differences. Each screen capture is tied to the image it was made from, so the change made
every capture "of another flight": `screen_check.py capture --all` was run again on the Mac, and `compare --all` finds
no differences in the 15. The Windows checkout's captures need the same before its `screens` check passes.

**Seeds 11200-11799** passed 595 of 600. One, 11647 (`--pilot 1 --seam`, frame 14813), is the open entry for a thief
squeezing down from row 31 (S-236, S-246). The other four were gauntpy's:

- **The moving exit's sound came first** (11655, `--pilot 2 --coins 2 --rich`, frame 18966). `_exit_relocate` wrote
  both descriptors and played 0x31 before dealing with the new cell's occupant. The ROM plays it last (0x52A4C),
  after the occupant (0x52918-0x5297E), the new marker and its descriptor (0x529F6), and the old marker and its
  descriptor (0x52A46), so a hero on the cell sounds its exit first. It now follows that order.
- **An attract maze kept the last game's trick** (11752, `--pilot 2 --stall --powers --coins 2`, frame 26414). The
  demo (0x44A06), the high scores (0x4A146) and the legend (0x4CD60) load their mazes through `maze_new_level_setup`,
  whose 0x43916-0x4395C clears the trick and the winner and takes the maze's own byte. gauntpy's attract loads skipped
  `secret_new_level_setup`; they now run it.
- **A secret winner naming itself froze another hero's initials** (11259, `--pilot 2 --secret --warp --coins 2`,
  frame 24614). `main_move_players` ran `secret_name_entry_update` and returned before its loop. The ROM's only call
  is in the loop, in the winner's turn (0x4A616-0x4A624), and the other heroes are served as usual. The shortcut is
  gone, and with it the two reviewed data-flow differences it caused (`DATA_FLOW_REVIEW.csv`, 160 now).
- **The end of an exit removed the wrong record** (11435, `--pilot 4 --tricks`, frame 5270). The ROM removes slot
  0x15 + player (0x4A6B8-0x4A6C0); `_status8_complete` removed what `mob_slot` named. They are the same record unless
  the hero's transport lands while it leaves: here hero 3 squeezed through a corner at frame 5059, went into the exit
  beside it at 5070, and the squeeze landed it at 0x183 at 5080 (0x508D0). The ROM leaves that record in the maze for
  the rest of the level; the book's appendix of bugs has it.

Each has a test against the ROM in `test_rom_execution.py`, and `test_mame_replay.py` one for the image; seven cases
fail on the code before. doc/04 (§§4.1, 5.2, 12.2) and the book describe them. All four flights now fly clean. S-292 flew
the next 600.

### S-290 · 600 more seeds, and two more differences

Seeds 10600-11199, flown with `check_all.py --new-seeds 600 --first-seed 10600`, passed 598 of 600. The two that
differed had a cause each, both gauntpy's:

- **A thief fleeing over a jump it never took** (10877, `--pilot 3 --hoard`, frame 8927). `thief_enter_tport` takes the
  far pad's step-off nibble with no test (0x4FB5A). A hero's jump writes the route (0x4E684), but the nibble is filled
  only by the thief's own trip through that pad (0x4E73A), and here the hero had jumped from pad 1 to pad 2 long
  before the thief came out, and the thief's chase used pad 2 alone. Fleeing back from pad 2, it read 0 as direction
  -1, which reads the words before the delta tables at 0x5B64A and 0x5B65C, 5 and 0, and came out five columns right
  of pad 1. gauntpy refused the move for a direction outside 0-7; it now takes the same step.
- **A hero walking into a ghost charged the wrong hero** (11049, `--pilot 2 --warp --lose`, frame 9549). For a ghost,
  acid or IT, `mob_collision_test` hands `monster_playerhit` the mover's record (0x52314), and the player charged is
  that record's state word (0x495CA). After the two heroes had traded records round a lost hero, hero 1's record
  named hero 0, who took the damage and the ten points. gauntpy passed the mover's index; it now reads the state word,
  as the creature side (`_march_hit_player`) already did.

The other range tests in `thief_enter_tport` (route and destination IDs) are kept: no flight has reached
them, and what the ROM reads there is not modelled. Each fix has a test against the ROM in `test_rom_execution.py`,
three of whose cases fail on the code before. doc/04, doc/05, doc/07, chapter 11 and the book's appendix of bugs
describe both; while writing them up, a replay of seed 10877 showed the thief's chase skipping pad 1, not, as first
drafted, a thief that arrived on the far side. Both flights now fly clean. S-291 flew the next 600.

### S-289 · 600 new seeds, and the five differences they found

The standing flights replay 50 seeds. `check_all.py --new-seeds N --first-seed S` flies their 41 kinds of pilot and
settings on seeds never flown, 30,000 frames each. Seeds 10000-10599 found eight flights that differed, from five
causes, all gauntpy's:

- **A creature with no target could not be repulsed** (10079, 10128, 10146). With every hero invisible or gone the ROM's
  hero offset stays -1, and its Repulse test (0x4185C and four like it) reads 0x9048DF, the low byte of
  `shot_owner_mob[11]`. When bit 1 of it is set, every creature but a lobber turns round. gauntpy took no target to
  mean no Repulse; `monster_find_and_shoot` now reads the byte.
- **A movable wall held by the maze's edge nudged the hero** (10073, 10143). A ray march stopped by the top or bottom
  edge returns cell 0 (0x5E11A, 0x5E1E4); `_ray_march` returned the mover's own cell, and the wall arm, which asks
  what side of the hero that cell is on, nudged. `rom_sweeps.py marches` had met the difference and was told to pass
  over it. The pass is gone: 3,962 of its 20,000 cases differed before the fix, and none do now.
- **A wall that was out blocked a Super Sorcerer's jump** (10119). A random or cyclic wall that is out has picture 0 and
  keeps its type, and the ROM asks for the picture alone (0x5FE80). `MobTable.is_occupied` counted the type as well.
  It now means a nonzero picture, as at 0x4FC40 and 0x52918.
- **A start marker fought as the thief** (10463). On a level that keeps fake exits, unused start markers stay, and they
  are type 0x0F, the thief's. A hero who fights one runs `thief_remove_and_drop_loot`, which pays the bounty,
  dissolves the cell and removes the record at `thief_current_pos` with no test (0x4F650, 0x4F65C). With no thief out
  that is slot 0, the top-left wall marker; the start marker stays, and each blow pays again. gauntpy skipped all of
  it when no thief was out (`thief_current_pos or thief_mob_slot`), and now runs it as the ROM does.
- **A floor redraw read the decoded maze** (10393). Taking a floor trigger redraws the cells round it, and the ROM
  reads each one's type from its record (0x5E8BC). gauntpy read `state.maze.data`, the maze as decoded, which still
  said EXIT for a cell whose exit was gone, and drew exit art without the floor's random draw. It reads the record now.

Going through `is_occupied`'s callers found more in `_exit_relocate`, which no check had run with anything in the
way. The ROM stores the new exit's link word whole (0x529DE) and writes neither exit's state word. When the exit
lands on the thief, that cuts the chain below the cell until the thief's dissolve effect ends, 29 frames later; gauntpy
kept the link. It now writes what the ROM writes. `thief_remove_and_drop_loot` also no longer clears a drop cell the
ROM only writes over, and `_supersorc_relocate` has lost a guard nothing could reach.

Each has a test against the ROM in `test_rom_execution.py`, and 23 of those cases fail on the code before.
doc/04, doc/07, doc/08 and the book's appendix of bugs describe the findings; doc/04 also had the ray marches' "clear"
and "blocked" results the wrong way round. All eight flights now fly clean. Nothing about these cases is in the 50
standing flights, which still pass. S-290 flew the next 600.

### S-288 · every hero move in the suite matches the ROM

`tools/rom_xcheck_plugin.py` runs each `player_try_move` the suite makes on the ROM as well. Nine calls differed,
and the open issue explained them with S-213's reasons. Seven were as it said. The other two were not the two S-213
saw: they came from tests written three and four weeks later, and the count had stayed at nine.

- **Seven tests replaced the random generator with a stub**, which has no seed to give the ROM. Each makes one draw,
  so each now uses the real `GameRandom` with a seed that draws what the test needs, and the ROM draws the same.
- **Two tests set up records `rom_exec.load_state` then changed.** To help sparse fixtures, it gives a record with a
  picture and no position its cell's position, and gives a hero's record the hero's palette. One test is about a hero
  the thief left at (0, 0), the other about the thief's placeholder, with no hero palette, on a hero's cell. So the
  ROM was moving a hero in a different state. `load_state(as_is=True)` leaves records alone, and the plugin uses it
  for tests marked `real_positions`.

That made all 679 calls it compared identical, but it had been missing most of them:

- **The hero's own tick was never compared.** One architecture test failed under the plugin, since `players`
  re-exports `player_try_move` and kept the plain function while the plugin replaced the original. The tick calls it
  through `players`, with a keyword argument, and the plugin passed over any call with one. Both are fixed. The tick
  leaves the end of the ROM's routine, meeting what stands in the cell entered (0x424EC-0x42588), to
  `resolve_entered_cell`, so its moves are compared after that. 30,577 more moves are compared, and no test fails.
- **A ROM run that crashed was taken for an answer.** 21 of the new moves took an exit, which reads the maze table
  (0x52EF2) behind a Slapstic the plugin's machine lacked, and the result was whatever D0 held. `rom_try_move` now
  fits the chip, and raises an error if the routine does not return.
- **One test's hero stood in slot 30**, an effects slot no living hero has, with no picture or position. It now
  stands in a real cell.

gauntpy's own code did not change. All 31,256 moves are identical, the suite's 4,420 tests pass, and all 50 flights
and 24 checks pass.

### S-287 · the test suite requires Unicorn and Capstone

S-286 left the skips for two packages. Without Capstone, two data-flow tests skipped and the run passed. Without
Unicorn, seven test files skipped, and the run failed only because two others import the harness with no skip, with an
error that did not name the package. `tests/conftest.py` now looks for `gex`, Unicorn and Capstone before it looks
for the ROMs, and stops with the names of those not installed; their skips are gone. A test hides Unicorn, then
Capstone, and checks that the run stops. The skips left are for pygame, the contract CSVs, `gex`'s reference images
and one `gex` module. 4,420 tests pass and none skip.

### S-286 · the test suite requires the ROMs

Without `GEX_ROM_DIR`, 481 to 483 tests skipped and the run still passed, and those were the ones that compare
gauntpy with the ROM. The count moved with the number of workers: a launcher test runs `_ensure_rom_dir`, which
sets the variable for the rest of its worker, so the tests after it ran. The owner chose to require the ROMs.

- `tests/conftest.py` takes the repository's `ROMs/` when the variable is unset, as the game does, and makes the
  setting absolute, since one test starts pytest in another directory. Before any test, it looks for every chip
  `gex` reads and for `row9.bin`, `row10.bin` and `row76.bin`, and stops with the names of those missing.
- The ROM skip conditions are gone from 28 test files, and `rom_exec.roms_available` with them. The skips left are
  for other things: a Python package, the contract CSVs and `gex`'s reference images.
- The run without ROMs was what tried the paths that work without them. A test now starts a game with no ROMs to
  find, and `TestMissingRoms`, the launcher's error and the failed level load already had theirs.

4,418 tests pass and none skip, with the variable set, unset or empty. `check_all --affected` ran 74 comparisons,
all 50 flights among them, with no differences.

### S-285 · a killing blow's order, and the trap tiles through pf_replace

Asked what the three call-order differences were, I read each at its sites. The open issue had called them all the
compiler's layout; two were more than that.
- **A killing blow scores before it draws.** The fight arm branches to the ghost arm's tail (0x5243A to 0x5232C),
  which adds the 25 points, draws the hit and removes the creature; a blow that does not kill draws and then scores
  (0x5244A, 0x5245A). The entry had said the ROM draws first either way, and gauntpy did. It now follows the ROM.
  Play was the same: the score touches only the score and its redraw bit, the hit only an effect record.
- **A trap or stun tile is floored by `pf_replace`** (0x51254, 0x512C4). gauntpy had a helper of its own,
  `_clear_floor_marker`, from before `pf_replace` kept a marker's position. It cleared all five of the record's
  words where the ROM clears the picture and link, so the cell lost its H and V. The lockstep compares empty records
  but never saw it: in the contacts watched, the hero enters the cell in the same frame and writes its own record
  there. The helper is gone and both arms call `pf_replace`; the ROM test of twelve real triggers now compares every
  cell's H and V, not only its picture.
- **`pf_replace` is laid out as the ROM's**: floor first, a real record before a marker, and the placement of any
  other type last (0x5F394). Only one arm ever runs, so this is shape alone.

`--order` now lists two routines, both explained in the open issues, and two call-graph reviews are gone, leaving
87. Both suites, the 13 checks the changes reach and all 50 flights pass.

### S-284 · reads compared with the ROM's, and every difference reviewed

`rom_dataflow.py` listed reads with `--reads` and left them unchecked: 303 differences, 88 reads the ROM makes
that gauntpy's functions do not and 215 the other way. Most were how the two were counted, and three rules,
each in the tool's docstring, take them away:
- **A test reads the field it tests.** The ROM moves a field to a register and tests the register, a read;
  gauntpy's `if state.level_flags & X` is a test. A read is now matched by a read or a test (`_MATCHED`).
- **One instruction can read several fields.** The ROM reads the four level-flag bytes as one long and masks the
  bit it wants (0x43FB0, 0x5289E); gauntpy reads the byte that holds it. A field read in such an instruction is
  matched when gauntpy reads any field the instruction reads.
- **A helper that returns the word at an address is left out** (`_BY_ADDRESS`). `low_ram.game_ram_word` gives the
  game word the ROM's link-table read reaches past cell 0x3FF, by name, so every function that asks for a cell's
  type seemed to read 17 or 18 unrelated words; the ROM files that read under the link table at 0x903800.

That left 46, each read at its sites (`--sites`, `--why`) and reviewed in `DATA_FLOW_REVIEW.csv`; none is a
difference in behaviour. They are mostly where a value is kept: the ROM reads back a word it has just stored
(the random-wall low mark, the dialog box position as it is clamped, the dragon's segments), or reads a field its
caller passes on the stack (the legend page, the dragon's head cell), where gauntpy holds a local or reads the
field in the callee, and the other way round (`&=` and `|=` on the stored word, the level passed to
`reset_and_load_level`). Thirteen are the reads behind extra tests and writes already reviewed. Two things the
reads showed:
- **player_onlevel (0x904B32) is never read.** The game ROM writes the level there in four places (0x4811E,
  0x48AFE, 0x48E46, 0x52E98), and neither OS ROM image holds its address; gauntpy keeps neither the word nor the
  copy. doc/05 now says so.
- **The hero palettes go through jump stubs in RAM.** game_vblank calls each hero's class copy body through
  player_hurt_palette_stubs and player_power_palette_stubs (0x905F00, 0x905F18; 0x40206-0x40226), which
  player_join_setup patches with the hero's class (doc/05); gauntpy reads the hero's character each frame.

`--check` and the suite's test now cover reads: 160 differences, all reviewed. Three tests check the rules.
No gauntpy code changed.

### S-283 · the tallies that pay a bonus compared with MAME's screen

S-282 said flight 1001's two tallies were treasure rooms'. They are secret rooms' (mazes 0x74 and 0x73), each
with its task not done, so each says NO BONUS; the comments in `SCREENS` now say so. A scan of each tally in eight
standing flights found both kinds of payout in flight 316 (`--pilot 4 --secret --warp`), and `screen_check.py`
gains two of its stretches:
- `treasure-bonus-316`: treasure room 0x69 at level 259 times out at frame 21,722 with three heroes through its
  exit and the fourth still in it. The tally pays 4,800, 2,400 and 1,200 (100 × 4 heroes × coins × treasures,
  0x4D550-0x4D68C) and shows NO BONUS for the fourth (0x4D6EA); then the splash of level 259.
- `secret-bonus-316`: hero 1 leaves secret room 0x74 with task 0x58 done at frame 15,688, and is paid 5,000 a
  coin, 10,000 (0x4D766-0x4D7A6), over the secret room's name entry (0x4D7E0), which runs to frame 16,381.

All 38 of their frames match exactly; the tally's long pass overruns on MAME, which the comparison sets aside.
With the other thirteen, 247 frames: 147 exact, 88 with MAME's timing allowed for, 12 skipped, none differing. The
Mac has the captures; Windows needs the two captured. No gauntpy code changed.

### S-282 · the attract demo, name entry and the tallies compared with MAME's screen

`screen_check.py` gains five flights: `demo`, the attract demo from its start and on into the legend; `bonus-145`,
the level-end tally with a dead hero entering initials over it and on into level 2; `initials-145`, the last hero's
initials at game over and the high scores after; `treasure-1001`, a treasure room's tally and the splash after it;
and `treasure-room-1001`, another tally and the next treasure room's own splash. All 116 of their frames match, 77
exactly and 39 with differing colour words taken from MAME, as the check does after a late pass (the demo's load is
one). With the first eight, 209 frames: 109 exact, 88 with MAME's timing allowed for (the one known pixel of S-272
among them), 12 skipped, none differing. S-271's 42 exact frames were counted on other frame lists; the committed
tools give the current counts too, which a capture of play-142 from HEAD confirmed.

Two things the replay lacked:
- **The demo clears the frame counter** (0x44524), and the replay counted its passes by that counter, so MAME lost
  its place as the demo began. `mame_replay.lua` now counts passes itself, at the loop's own increment
  (0x42A86); the whole 7,470-pass demo replays with no difference.
- **The high-score ladders are outside the copied RAM.** Each machine finds them through the pointer at 0x904FFC,
  the harness at its own base and MAME at the OS's, so a flight started with `--from` showed MAME's ladders without
  the entries made before it: frame 17,960 lacked hero 2's entry from frame 6,001 and differed by 1,083 pixels. The
  image now ends with the four ladders as a chunk at address 0, which the replay writes 0x1E past MAME's pointer.
  This changes every capture's fingerprint, so all thirteen were recaptured, on the Mac and then on Windows, and
  both compare with no differences.

A test checks the image carries the ladders. No gauntpy code changed: nothing in these screens differed.

### S-281 · every reachable block run against the ROM, from states written straight into RAM

**The approach.** A flight has to steer the game into a rare situation; a test can write the situation into RAM.
`rom_exec.RomMachine.from_state` builds the ROM's RAM from a gauntpy state, runs one routine under Unicorn, and the
test runs gauntpy's version on the same state. MAME is not needed for this. New tests reach every one of the 57
blocks that checks and flights leave, each asserting that it reaches its blocks:
- *the monster walk's marker*: `test_the_monster_walk_matches_the_rom_when_it_starts_on_its_marker`, 64 frames of
  `main_move_monsters` on random layouts with the camera on the maze's seam and the rows away from it empty, so the
  band heads name one record and the walk starts on its marker (0x410AC, 0x41386, 0x41504-0x41514,
  0x414DE-0x414EE), and on odd-angle levels with a repulsive hero (0x418B2);
  `test_a_pushed_movable_wall_takes_the_walk_marker_along_as_the_rom_does` (0x427E4);
- *the thief*: tied thefts in `test_a_theft_matches_the_rom` (0x4E2FE-0x4E30A); `test_setting_up_the_thief_matches_the_rom`
  with no hero to rob (0x4E4A8); `test_a_thief_centring_from_off_its_anchor_matches_the_rom`, a thief written up to
  60 pixels off its cell's anchor by a seam (0x4EAAE, 0x4EACC, 0x4EADC), which play reaches only through the
  original game's fall off the bottom (S-252); `test_the_thief_spotting_a_shot_on_its_line_matches_the_rom`, all
  eight lines (0x4FE30, 0x4FE72);
- *level flow*: `test_a_moving_exit_landing_on_a_hero_matches_the_rom` (0x5293C); `test_choosing_a_character_matches_the_rom`
  (0x42E34-0x42E64); `test_a_random_maze_flag_matches_the_rom` (0x436F8); `test_the_treasure_room_rotation_wraps_like_the_rom`
  (0x44EE4, 0x44F06); `test_placing_a_run_whose_first_cell_holds_the_dragon_matches_the_rom` (0x45F32);
  `test_a_hero_dying_under_a_transport_sparkle_matches_the_rom` (0x4696E); `test_the_demo_ending_with_a_box_up_matches_the_rom`
  (0x480D4); `test_a_second_hero_joins_as_the_rom_joins_them` in secret rooms (0x485BC, 0x486AE); a free-play reload
  with `level_next_potion` 3 in `test_the_first_hero_reloads_the_level_as_the_rom_does` (0x4862A);
  `test_a_tally_with_a_hero_still_in_the_exit_matches_the_rom` (0x4D6A0, 0x4D7BA, 0x4D840);
- *the rest*: `test_the_low_health_warning_matches_the_rom` (0x48852); held sticks in both name editors
  (0x49E54, 0x49E76, 0x55046); `test_a_demo_tip_matches_the_rom_cell_for_cell` with reduced text, a box open and a
  hero with no record (0x4CB3E, 0x4C9D4, 0x4CA2A); `test_drawing_a_door_by_its_neighbours_matches_the_rom`, every
  neighbour set for each door class (0x5F936, a junction left with doors only to its sides, drawn horizontal).

**Four differences in gauntpy, fixed.**
- *The monster walk when its marker removes itself.* A creature that is the walk's marker and explodes on a hero
  hands the marker to its predecessor, and the removal has already cleared that link, so it goes to the chain's
  tail (0x4150E). The walk then takes that record too and stops at the one after it (0x414D8-0x414FA), so it goes
  round the whole chain. gauntpy handed the marker to the chain's head and stopped at once, leaving every other
  creature still that frame. `monsters_everything` now keeps the ROM's second local, `monster_walk_finish`, and
  reads the chain's head after a record is processed, not before (0x414C8).
- *A Super Sorcerer whose chosen cell is its own.* 0x5FF2C writes the new position into the record where it stands,
  before the caller moves it, so a sorcerer that "teleports" onto its own cell is still set onto that cell's grid
  position, four pixels left of the cell. gauntpy only turned it.
- *A thief stepping into cell 0.* The ROM draws the thief through `thief_current_pos` with no test (0x4ED4E,
  0x4EDB2, 0x4EDF2), so one that has stepped into row 0, column 0 is drawn in record 0 and its animation counter
  runs; gauntpy took slot 0 as no thief. Seen only from a written state.
- *Placing onto a dragon.* Before its loop, `maze_place_object` mirrors the first cell by the level's flags alone
  and reads its type: a dragon's record there is kept, and the run starts a cell on (0x45E9A-0x45F34). gauntpy
  overwrote the dragon. No flight or check reaches it with a real maze. The synthetic
  `pathological-overlapping-specials` scenario does: its dragons now keep all eight cells, and its description says
  so.

**Three more unreachable.** `rom_coverage.py` counts them apart with their proofs:
- `main_thief_anim`'s skip when the move engine fails (0x4ECFE): the engine returns the collision code plus 0 or 1,
  and the code is 0 or the thief's direction plus one, a direction of 0-8;
- a hit dragon's search moving to the next path program (0x541DA) and wrapping past the fifth (0x541E4): a hit
  counts only outside the waking and turning states, where the current step is an odd byte of one of the five
  programs, and every program holds all four odd steps.

**Coverage from tests was under-recorded.** A process can hold several copies of `rom_exec` (test files and tools
each load their own), and every copy wrote the same `run_proc_<pid>.json` as it exited, so the last one to exit
erased the others' blocks. S-280 counted eight tested blocks for that reason: tests already ran six more (0x42CD2,
0x4C7F4, 0x4C98E, 0x4F5FC, 0x4F644, 0x52976). The writer now merges with what is there, and two test files that
loaded a copy of their own now take the one already loaded.

**Tools.** `secret_check.name_entry_cases` takes a stick script and counts the frames it compares;
`level_load_check` compares the treasure rotation's two words after the start screen and has `check_second_hero`.
`doc/`'s name for the jump table at 0x4FE08, `richest_player_tie_jumptbl`, was wrong: it is
`thief_find_aligned_shooter`'s shot-line test, one arm per shot direction, and is now `thief_shot_line_jumptbl`
in `gauntlet.r2`, `doc/05`, `doc/08` and the regenerated loader and CSVs. `doc/04` and `doc/05` also record
the walk marker's handoff, the Super Sorcerer's own-cell relocation and the untested thief cell, and Chapter 4
of the book the own-cell relocation. `doc/`'s `make check` passes.
Both suites pass (4,412; 3,930 passed and 482 skipped without the ROMs), the call-graph and data-flow
checks review all 89 and 114 differences, and `check_all.py --affected` runs 74 checks, all 50 flights among them,
with no differences.

### S-280 · the unreached blocks read, four found unreachable, and the block map filed like the call graph

**Each block read.** Every block no check or flight runs was read in the ROM, and the suite was run with coverage
recording (`GAUNTPY_ROM_COVERAGE`) to see which a test reaches: eight, all under the open item's *tested*. The
item had said a test runs 16, the monster loop's wrap-arounds and `failed_door_post`'s fix-up among them; only the
potion scan's seven and one of the thief's run. Four blocks cannot run, and `rom_coverage.py` now counts them apart
with their proofs:
- `thief_steal_from_player`'s last tie-break (0x4E30C) needs a multiplier of 0, and every one of the ROM's six
  writes to `player_bonusmult` keeps it at 1 or more;
- `maze_checknum`'s skip of an empty entry (0x52F18): run against the ROM, it leaves every candidate 0-0x65 as it
  is;
- two of `secret_name_entry_update`'s repeat clamps (0x5504C, 0x55068): it tests the counter unsigned, with `bcs`
  after `tst`, which never branches, and `bcc` on a value that is always 0xFFFF; the initials editor tests the
  same counter signed (0x49E4A, 0x49E74), so its clamps run.

**The block map.** `rom_coverage.py map` left each root's function in place as it went, so `af` stopped at the
code an earlier root had claimed and 19 routines kept no blocks. It now analyses each root on its own with
`rom_callgraph.analysis_script` and files a shared block by `instruction_owner`, as the call graph and the data
flow do. The map has 5,720 blocks, from 5,725, in all 403 routines; 370 are entered, from 353, and the same 64
blocks are unreached. `monster_loop_core` and `monster_update_anim_tile` now own the walk's blocks laid out after
them.

**Jump-table arms count as referenced.** Nothing calls or jumps to a jump-table destination by itself, so
`instruction_owner` handed an arm that the dispatching routine's analysis reached to that routine: nine arms kept
no blocks. `rom_callgraph.referenced_entries` adds the jump tables' destinations to the call graph's targets, for
all three tools. In the call graph 37 calls, and in the access table 92 accesses, moved into the arms they lie
in; both comparisons still find 89 and 114 differences, all reviewed. `test_a_jump_table_destination_counts_as_referenced`
holds the rule.
Both suites pass (4,236; 3,774 passed and 462 skipped without the graphics ROMs), as do the call-graph and
data-flow checks; the change models no ROM routine, so `check_all.py --affected` has nothing to run.

### S-279 · the EEPROM save timer left as is

The owner's decision: the save timer's start (S-277) stays as it is. It changes only when gauntpy first writes the
image it has just loaded, not play, the screen or what is saved, and the lockstep would have to load the saved
settings to compare it. Its open entry and data-flow review now say so, and HANDOFF lists it with the differences
kept on purpose.

### S-278 · shared code filed by the entry the game uses, and the operator screens left out

**The operator screens stay out.** The owner's decision: the operator-only maintenance screens (self-test, the
operator menus, and the settings-change screen `eeprom_load_config` shows when the OS's settings differ from the
game's saved copy, S-277) are not ported, as sound is not. The open item for the settings-change screen is gone;
its data-flow review says why the comparison it starts is missing.

**The call graph's analysis.** `rom_callgraph.py` ran `af` on each root with the earlier roots' functions still in
place, and `af` stops at code another function owns, so a routine that a register entry runs into kept only what
lay before the shared code: `pf_floor_update` kept 3 of its 117 instructions, and `pf_replace`'s calls went to
`mob_place_tile`, the register entry before it. Both tools now
share `analysis_script`, which deletes each root's function once it is read and puts back the loader's empty entry.
That is not quite S-276's clean slate (`af-*`): the loader's entries are what make a `jmp` to a routine a tail call,
and with them gone the first try lost 241 of them, the OS veneers among them. A call or access belongs to
`instruction_owner`: the nearest root at or before its instruction whose analysis reaches it, unless no code
references that root and an earlier one reaches the instruction too. Both rules are needed: `pf_floor_draw_xy`
branches over `pf_floor_update`'s argument loads into the body, as `refresh_tile_visual` branches over the legacy
entry at 0x5F644 into the redraw they share, and only the references tell the routine the game calls (0x5E892) from
the entry nothing does (0x5F644). `ROM_CALL_GRAPH.csv` now holds 2,534 references, 119 fewer: 128 jumps the old analysis took for tail jumps
lead into code the jumping root's own analysis now reaches, most of them between the arms of one routine, and 8
calls in the OS's memory test and the jump at 0x414FA are new. Of the reviewed differences, four now belong to the routine that owns the code
(`pf_floor_update`, `pf_replace`), `death_potion_score` does call `moblist_remove_and_clear` once its arm is read
whole, and `monster_update_anim_tile` ends by branching back to `monster_loop_core`'s head, the loop gauntpy calls
it from; 89 are reviewed. `--order` now also lists `pf_replace`, whose body it could not see before.

**The data flow** files accesses the same way. `main_handle_dragon`'s fire and lock gates are its own again
(0x545FA is an entry nothing references), as is the wall-visibility test in `pf_wall_draw` (0x5EAB8), which
`pf_wall_draw_stack` had held; three reviews fell away with them. `thief_remove_and_drop_loot` reads
`thief_tport_timer` and `thief_tport_dest` as attributes, not through `getattr`, so the comparison sees its test.
114 differences, all reviewed, from 4,226 accesses. `test_rom_callgraph.py` checks the filing rule on both cases.
Both suites (4,235 passed; 3,772 passed and 463 skipped without the graphics ROMs), both tools' checks, and the 32
flights and 8 checks `check_all.py --affected` picks for the thief change pass.

### S-276 · what each routine does to RAM, against gauntpy's

**The comparison.** `tools/rom_dataflow.py` compares, for each game routine, the `ram_map` fields its code writes
and tests with those its Python functions write and test, as `rom_callgraph.py` compares calls (S-268). The ROM's
side takes from radare2 only which bytes are code in each of the 403 roots and decodes them with capstone, since
radare2 prints `movea.l #address` and `movea.l address` alike (doc/03 section 4.6). Address registers are followed
from a `movea.l #` or `lea`, data registers and the condition codes from what set them, a long access narrowed to
the bytes its mask or bit names, all in address order; an indexed access names the table whose first element
holds its base. `ROM_DATA_ACCESS.csv` keeps the 4,261 accesses, so the comparison and its test run without
radare2. Two things radare2 does would have misled it: `af` stops at code another function already owns, so
`pf_floor_update`, which `pf_floor_draw_xy` runs into, kept 3 of its 117 instructions; each root is now analysed
from a clean slate and an access filed by the roots whose analysis reaches its instruction.

**The trace.** A pointer the static pass cannot follow, an argument or a pointer read from memory, is resolved
from `ROM_DATA_TRACE.csv`: 4,450 reads and writes, by instruction, that a Unicorn memory hook saw over check_all's
50 flights where they land on a field (`--trace`, about ten minutes). An operand takes the trace's addresses only
when the static pass knows nothing of its register, and only its own kind, a read or a write: so the shot test at
0x40A44, which runs past the link table into 0x904000-0x90403F on a tagged top-row hit (doc/08), is not taken for
the routine testing those words.

**The Python side** reads each `gauntpy.game` function's source: a field read off the record that holds it (not a
saved EEPROM image's or the info panel's), written by assignment or through a local bound to it, and tested where
a branch decides on it, through arithmetic, conversions, properties and what a helper returns, but not through an
index or a call's arguments.

**The review.** 118 differences in 61 routines, each with its reason in `DATA_FLOW_REVIEW.csv`: 82 extra (35
writes, 47 tests) and 36 missing (12 writes, 24 tests). Most are one of a few shapes: gauntpy keeps in a local
what the ROM stores and tests in RAM, or the reverse; an inline ROM step gauntpy does in a part of another routine
(the trick hooks, the box writer, the mirror block); a guard of gauntpy's before an index the ROM takes on trust (a
winner, a dragon segment, a thief); gauntpy's one level loader storing the level and maze the ROM's callers store;
and boot clears of words the OS has already zeroed (doc/02 section 5.4). Twelve are what the tool cannot follow,
and say so: ten on the ROM's side (a value through a stack local or into a called routine's register, a register
loaded on two paths that meet at its test, a table indexed from a base other than its first element) and two on
gauntpy's (a field read through `getattr`, a local's fields taken whatever the order). None is a difference in play the lockstep can see; two are differences
it cannot, now open (S-277). `tests/test_rom_dataflow.py` fails on a new difference until it has a reason, and on
a reason whose difference has gone, and holds an example of each rule the review leans on.

`check_all.py --affected` no longer fails when a change models no ROM routine: it has nothing to run, and said so
before raising on an empty pool. Both suites (4,234 passed; 3,771 passed and 463 skipped without the graphics
ROMs), the call-graph and data-flow checks pass; the change models no ROM routine, so no flight is affected.

### S-275 · the tally's total gone

**`bonus_amount` is gone.** It was gauntpy's own word, with no ROM word behind it: the tally's total, set by the
treasure-room and secret-room arms and cleared at session start and level end, and read only by the diagnostics
panel and tests. The ROM draws each sum as it computes it and adds it to the hero's score, and keeps no total
(0x4D5AA, 0x4D788); since S-274 gauntpy's tally does the same, so nothing needed it. The diagnostics panel's line
now shows only the delay timer, old state dumps that carry the field still load, and the tests check the scores and,
for a secret-room win, the seven digits drawn on the winner's row. Both suites, the call-graph check and the affected
flights pass.

### S-274 · the level-start latch gone, and four routines' bodies laid out as the ROM's

**`level_start_pending` is gone.** The ROM keeps no word for a level waiting behind its start screen.
`main_start_game` runs the hand-off every frame while no hero is on the level and one is waiting for the next; with
`global_delay_timer` at zero on entry it commits the next level and loads it behind the start screen, and when the
countdown reaches zero it places the heroes, or, during a treasure tally, shows the next level's start screen
(0x481E8, 0x48232). The countdown and the game mode are the whole state, and gauntpy now decides from them.
`_finish_level_end` returns whether the maze loaded; the host's level restart and the debug level skip ask
`level_players_active`, which is zero behind a start screen. (S-273 said the ROM spends this phase inside one pass;
it counts it down over many.)

**The OS text services, named as the ROM names them.** `display_text` (0x2E36), `display_large_text_at` (0x332A) and
`display_large_decimal_value` (0x32DA) are ported as adapters, with a `TextDescriptor` chain for the first: the
game's descriptors are column, row, string pointer and repeat byte, the string straight after, and a repeat count
above one (plus the OS bias at 0x904F00, zero in play) chains to the next. `level_splash`, `show_level_start_screen`,
the secret-room start screen, `setup_infopanel`'s header and price lines, `secret_getname`'s prompt,
`main_treasure_timer` and the tally's countdown now draw through the service the ROM calls at each site, with its
descriptors transcribed; the dungeon header is one five-descriptor chain (0x57628-0x575FC). The alpha words are the
same, and the lockstep compares them every frame. `eeprom_load_config`'s large countdown has no gauntpy counterpart
and is a reviewed call-graph difference.

**The legend** is laid out as the ROM's: the attract arm hides the maze and redraws the panel, `load_legend_page`
draws its curtain inline, loads the legend maze and calls one routine per page, and each page
(`draw_legend_overview_page`, `draw_legend_rules_page`, `draw_legend_monsters_page`) sets its own scroll, writes its
own records and text in the ROM's order, the rules and credits as their five descriptor chains. Paging on from one
legend screen to the next no longer hides the maze and redraws the panel, which the ROM does not do there.

**The tally** (`show_level_end_bonus_screen`) is one loop over the players, as the ROM's: each player's arm computes
its sums, draws them and sends its hero off the level as it goes, the secret room's winner opens name entry in its
own turn (0x4D7E0), and `secret_check` follows the loop (0x4D8DC). The deferred drawing call is gone.

**`main_move_players`** services a player with a record first and runs the no-record timer arm after the body, as the
ROM lays it out (0x4A7D0 branches to 0x4ACA2). The exit sequence's panel redraw stays in its arm: the ROM shares that
call by a branch, the compiler merging identical tails.

`rom_callgraph.py --order` now lists two routines, down from seven, and the call graph holds 89 reviewed differences,
down from 97. Both suites and all 50 flights and 23 checks with the screens check pass.

### S-273 · the rest of S-268's Python-only structure, and arms in the ROM's order

**Gone.**
- `thief_level_setup_done` and `random_pickups_setup_done`: the host's level restart read them to know a level's
  set-up had run. A level's pickups and thief are set up in the same call that places its heroes (the splash's end,
  0x48358-0x4835E, or a continue), so an active, placed hero on a new MOB table with no splash pending is already a
  finished set-up, and the restart asks only that. Saved states that carry the flags drop them on load.
- `movable_wall_hits`: a dictionary that mirrored the hit count `_handle_wall` already keeps in the wall's state word,
  as the ROM does (0x4B448). Nothing in the game read it.
- `_is_player_cell`'s live-hero test. The ROM takes a blocking record for a hero's by its palette nibble alone
  (0x4129E, 0x413A2), charges the player its state word names (0x495CA), and turns toward the blocked cell's own H and
  V words (0x41B7E). gauntpy now does the same, and drops the slot lookup that stood in for all three. A hero-coloured
  record whose state names no hero would make the ROM index past its player arrays; gauntpy stops there with an
  error, and no flight reaches it.

**Arms in the ROM's order.** Of the 12 routines `rom_callgraph.py --order` listed, five now follow the ROM:
- `main_handle_potions`: the use path, then the no-potion arm (0x47076 branches to 0x4712A);
- the monster handler: the attack arm and the idle arm share the `monster_find_and_shoot` call at 0x41252, after the
  idle arm's acid roll (0x41242), as the ROM lays them out;
- `tport_player_move`: the landing path, then the no-landing arm (0x50A82);
- `start_attract_screen`: title, scores, demo, legend (0x44502-0x4452C);
- `thief_move_engine` was the tool's mistake: it read helper closures where they are defined, not where they are
  called. It now walks a nested helper at its call.

The two type dispatches follow the ROM's case layout now: `player_tile_interact` from traps (0x5124C) to the doors
(0x51DE8), and `mob_collision_test` from the player start (0x5227A) to the dragon (0x52864), with the fight code its
own arm for the five types that reach it (0x523CE). Each move was checked first: every arm returns, and no two arms
share a type. Their inversions fell from 27 to 5 and 33 to 4; the rest are explained in the open issues.

Both suites, the call-graph check and all 50 flights and 23 checks pass, before the reorders and after them.
 · the last screen difference: one creature drawn from two records on one line

The two pixels S-271 left open at frame 12,840 of `--pilot 3 --tricks --seed 803` are IT, not a sparkle ring. During
pass 12,839 IT moved from slot 0x23F to 0x21F and one pixel up. MAME shows its old record's top row at screen row 127
(the orange of palette 8) and its new record from row 128 down: the beam crossed the move. `screen_check.py` had not
tried slot 0x23F, because once IT left, that slot held another record (picture 0x1ACF) whose sprite lies lower down,
and a changed slot was a candidate only if its *new* sprite was near the difference. A changed slot is now a
candidate when its old sprite or its new one is near, and with both of IT's slots split at row 128 one pixel is left:
at (54,127) MAME shows the new record's shadow pixel over the old record's orange. So on that line MAME drew IT from
both records, the new one written first and the old one cleared a moment later, with the beam between them. The check
splits by pasting rows of whole renders and cannot layer two records of one creature in chain order, so the frame
stays in `KNOWN`, at 1 pixel, with that explanation. Nothing in gauntpy is wrong there.

`KNOWN` was also tightened: a recorded frame now fails if its count changes either way, including to no difference,
so a stale entry shows. Of the 99 frames, 42 match exactly, 39 with timing allowed for (the explained frame among them)
and 18 are skipped. All eight flights pass.

### S-271 · a screen check against MAME, and what a MAME screenshot shows

`tools/screen_check.py` compares gauntpy's screen with MAME's pixel for pixel. `capture` replays a flight on MAME once
per machine and keeps its screenshots and trace under `traces/mame/screens/` (not committed); `compare` flies the
same flight in the harness alone and renders the state MAME drew. `check_all.py` runs it as "screens" when captures
exist, and `affected.py` now chooses it for a change to render code or to the screen tools, which used to choose
nothing. Eight flights cover character select, levels 1 and 2, the dragon, forcefields, the thief, IT and Death on
a trick level, crowded deep mazes, and the high scores, legend and title after a game. Each starts MAME from the
harness's RAM just before what it is there to show (`mame_replay.py --from`), because on a crowded level a late pass
soon throttles the generators and MAME plays another game; a frame is compared only while MAME's records and seed are
still the harness's. Of 99 frames, 42 match exactly, 38 match with MAME's timing allowed for, 1 kept a difference this check could not
yet explain (S-272 explains it), and 18 are skipped (a late pass, or MAME's game already parted).

What a screenshot after pass F is, found on the way:
- Video memory as pass F-1 left it, scrolled by the registers VBLANK loaded from pass F-2's shadows (S-270).
- In the colours colour RAM holds at the end of pass F: MAME turns the pens into colours when it saves.
- *Except where the beam got there first.* The hardware reads MOB and alpha RAM as it scans, so on a long pass a
  sprite or a panel digit shows as it was before the pass changed it, or split where the beam was when the pass
  wrote it: the ghost at frame 1,200 that S-270 could not explain is one, drawn from the V word pass 1,199 had not yet
  changed; a health digit one point behind, a sparkle the pass had already taken off, and a sprite split at row 64
  are others. gauntpy does not model where the beam is during a pass (rule 110), so the check allows each such item,
  one row split per item, and names it, and accepts the frame only if no pixel then differs.
- After a late pass the colour pulse runs a phase apart (S-263), so differing colour words are taken from MAME's
  and counted. Colour RAM itself is the lockstep's to compare; this check is about the drawing.

`mame_replay.py` now names screenshots by the pass its trace says each was taken after (a missed one used to shift
the names of the rest), prints the colour RAM with each, gives `fly` an `observe` hook and its parser to other tools,
and says in its help what a screenshot shows.

### S-270 · the renderer scrolls by the hardware's registers, not by the pass's shadows

**What MAME showed.** MAME's screenshots (`mame_replay.py --snaps`) were compared with gauntpy's renders of
`--pilot 2 --seed 142` every 250 frames to 3,000. The screen saved at the end of pass F is gauntpy's render after
pass F-1, pixel for pixel, in all but one thing: whenever the camera moved (4 of the 12 frames), the playfield and
every MOB sat a pass ahead, and 37,000 to 44,000 of the playfield's pixels differed. Drawn with the previous
pass's scroll, all 12 match exactly, the panel too, with no tolerance.

**Why.** A pass writes the scroll *shadows*, `pf_hscroll` (0x904008) and `pf_vscroll_lo` (0x90400A), which are
gauntpy's `scroll_x` and `scroll_y`. The hardware scrolls by its registers, 0x930000 and 0x905F6E, which
`game_vblank` copies from the shadows (0x4018E-0x401A2) after the screen for that VBLANK is drawn. So every frame
shows the scroll one pass older than the rest of video memory. gauntpy modelled the vertical copy
(`vblank_scroll_word`) but not the horizontal one, and the renderer read the shadows.

**The change.**
- `vblank_hscroll_word` is the register at 0x930000, which `tick` writes at 0x401A2, after the vertical copy, as
  `game_vblank` does. The lockstep compares it with the ROM's every frame ("hscroll register"); it lies outside the
  game RAM `ram_map.py` covers, so it is read from the machine directly.
- `viewport_scroll` returns the two registers, so the playfield, its shadow source and the MOB layer all scroll by
  what the hardware holds. The game's own state and logic are unchanged; only the render moves.
- Saved states from before take the register from `scroll_x`, the value the next VBLANK writes.

The tests that framed the camera and then read `viewport_scroll` now make the VBLANK copy first, and two new
tests hold the order: a pass's shadows do not move the screen until VBLANK copies them. With the change, all 12
frames match MAME with no adjustment.

**What a MAME screenshot is, for any later comparison.** Three things found on a second flight
(`--pilot 3 --seed 143`) are not gauntpy's:
- *The snapshot's colours are a pass later than its pixels.* gaunt2's screen is an indexed bitmap, and MAME turns
  it into colours with the palette as it stands when the snapshot is saved, at the end of pass F. A hero's palette
  that changed during pass F (frame 2,800) shows in the new colours on pass F-1's pixels; rendered with gauntpy's
  colour RAM after pass F, the frame matches exactly. A comparison has to take colours from pass F.
- *The colour pulse runs a phase apart after an overrun*, as S-263 says: MAME ran late on pass 20 (level 1's load),
  and from then on six playfield colour words (0x910520, 0x910532, 0x910536, 0x910540, 0x910552, 0x910556) differ
  from the harness's. With MAME's values for them, frames 3,200 and 3,600 match exactly.
- *The MOB layer is drawn band by band on the hardware.* MAME's `atarimo` (Gauntlet's configuration: linked, 8-line
  SLIP bands, SLIP offset 1, no limit per band, not reversed) walks the links from each band's SLIP entry until it
  meets a record already visited, and draws each record clipped to that band, later on top. gauntpy walks the
  chain once and draws each sprite whole. Drawing it MAME's way changed nothing on the frames compared, so no
  difference has been seen from it, but it is not the same procedure.

### S-269 · the ROM's own chain routines, tail word and band table, and the rest of S-268's Python-only structure

**The chain.** `MobTable` now runs the ROM's chain routines as the ROM writes them, and keeps the ROM's two words:
- The band table is the ROM's 64 entries at 0x905F80, a record filed under entry `(row + 1) * 2` of its key (63 from
  row 31 on); `slip_heads[i]` used to be the ROM's entry i + 2. Entries 0 and 1 are the chain's first record and
  there is no other head: `depth_list_head` reads entry 0.
- `depth_list_tail` is `mob_depth_list_head` (0x9049DE), which despite its name is the chain's *tail*. A frame-by-frame
  probe over 6,000 frames found it naming the chain's last record, and entries 0 and 1 its first, on every frame.
- `moblist_insert`, `insert_mob_depth_sorted`, `moblist_remove`, `moblist_remove_and_clear`, `mob_depth_remove` and
  `move_mob_slot` are ported instruction by instruction: an insert walks from its band entry, appends after the tail
  word, and updates the entries from its band down; a removal does the same from the raw slot, or from the depth key
  in `mob_depth_remove`. The wholesale rebuild is gone, and with it the "immune to the ROM's raw-slot quirk"
  caveat: the quirk is now gauntpy's too, and `test_mob.py` holds it.
- The lockstep compares all 64 entries and the tail word every frame. Doing so found one difference straight
  away: `handle_tport` removed an old arrival sparkle with `moblist_remove_and_clear`, which walks a managed slot's
  band from row 0, where 0x47D2E uses `mob_depth_remove`; band entries past that row kept naming the removed
  sparkle (flight 143, frame 10,064). It now removes it as the ROM does. `player_exit_sequence` no longer removes
  the exit animation's slot before placing it, which the ROM does not do either (0x52D26-0x52D38).
- `mob_create` links before it writes the record, as 0x5DC58 does, since `moblist_insert` writes the link and state
  words whole. Tests that built a record and then linked it now link first.

**S-268's other Python-only structure.**
- The lazy set-ups are gone: the forcefield segments, the cyclic and random walls, the dragon's identity repair
  (the ROM's `main_handle_dragon` tests only the first segment word, 0x54468; `dragon_mob_slot` was an alias of it)
  and `main_start_thief`'s `thief_setup` fallback. Level set-up runs each, as in the ROM; tests that build a level by
  hand now call the set-up themselves.
- `player_start_inner` no longer snaps the camera: `maze_new_level_setup` frames PLAYERSTART (0x43974), as gauntpy
  already did. `attract_demo_init` no longer drops a coin for the demo's Elf: `player_join_finalize` credits a
  removed player in the demo (0x48A6A), which is what the ROM's own demo relies on.
- `shot_dx`/`shot_dy` are gone; a shot's direction is its direction word, which the reflection reads as 0x53842
  does (bit 0 only). The shot creators place without unlinking first (`mob_place_shot`, 0x492B0), and a moving shot
  is re-keyed with `mob_depth_remove` and the placement wrapper (0x47AFA, 0x47B0C). `shot_lifetime`, a frame
  count every shot kept and nothing read, is gone too.

**The order of calls.** `rom_callgraph.py --order` compares the order of each routine's calls, by address in the
compiled C, with the order its direct Python function makes them. Of 16 routines it named, four were straight-line
code in another order and now follow the ROM: the join finalize draws the panel before the welcome (0x48B3A,
0x48B46); the exit sound comes last (0x52EAE); both dialog routines position the box before clearing the buffer;
the bonus screen checks the secret-room winner between its two sounds (0x4D4B0). One was a behaviour difference:
`dialog_first_encounter` retires a box still on screen (0x4C49A-0x4C4AA) before it marks the encounter or looks
its message up, so an encounter with no message still clears the old box, where gauntpy cleared it only when a
message followed. `start_attract_screen` clears the palettes, resets the players and then clears the display
(0x44468-0x44474), through `pf_palette_clear` and `display_state_clear`, which gauntpy had merged. The rest are arms
laid out in another order, left in the open issues.

doc/04, doc/05 and the book had called 0x9049DE the chain's head; they now give it as the tail and band entry 0 as
the head. Both suites and all 50 flights and 23 checks pass (`check_all.py --flights 50`, 709 s), and four
end-state digests match the previous commit's.

### S-268 · the notes on gauntpy's own forms, and the ROM's call graph against gauntpy's

**The notes.** 116 `# ROM:` notes on game functions say the function holds or does something in a form of its
own. Each was read against the code. Most still hold; these did not:
- `_walk_band_head`'s comment said the ROM's band table is screen-relative and gauntpy's playfield-relative.
  Both are the same playfield bands: the lockstep compares the table every frame. The function now reads as
  0x49076 and 0x490AC do, from the scroll word less 8 and plus 0x118, and its note names the one real
  difference, that `slip_heads[k]` is the ROM's entry k + 2 (an odd entry k + 1, which the ROM reads, always
  names the same record as the even one after it).
- `_is_player_cell`'s note said it uses gauntpy's identity instead of the palette nibble; it tests the nibble
  first (S-257). `main_move_players`' note named synthetic-record clean-up and demo accommodations it no
  longer has. `_pixel_to_slot`, whose docstring said the probes use it, had no callers and is gone.
- The death sequence kept "the port's own death animation": an unranked hero in status 4 was parked in status
  8 to spin and dissolve, told apart from an exiting hero by `Player.exit_pending`. `highscore_check` puts
  only a ranked hero in status 4 (an unranked one keeps its status and gets the GAME OVER dwell), so that arm
  could not run. It is gone, with `exit_pending`, the `RESPAWN_WAIT` name for 0x08 (now `EXITING`, its only
  meaning, written only by `player_exit_sequence`) and `player_death_anim_frame`: the spin reads and writes
  the facing word itself, as 0x4A666-0x4A67C do. `player_death_sequence` runs the editor and its finish for
  every status-4 hero, as 0x49DE6 does. doc/04 and doc/05 had described status 8 as "dead/respawn wait"; they
  now give the exit animation.
- `GameState.getrandom` and gex's `intn` were tagged as `getrandom` itself; they delegate to
  `GameRandom.getrandom`, which carries all four of the ROM's entries, and are now helpers.

**The call graph.** `tools/rom_callgraph.py` compares, for each game routine, the routines the ROM calls with
those its Python functions reach. The ROM's side comes from radare2 over every game root and OS routine, plus
two kinds of call radare2 does not report: `jsr (An)` after a `movea.l #routine,An` (the compiler keeps
`sound_play` in a2, for one: 258 calls), and a routine's address pushed as an argument (the thief's axis probe
is handed `mob_probe_up` and its siblings). It is kept in `ROM_CALL_GRAPH.csv`, 2,653 references. The Python
side follows calls and functions named as values through helpers; a function tagged `part` is a piece of a
routine's body, so reaching it is not a call; a routine gauntpy has no function for is looked through.

Of 114 differences, two were behaviour gauntpy did not share:
- `main_treasure_timer` ended a treasure room at the timer's end when `player_activecount` (statuses 1, 2, 8,
  0x10) was nonzero. 0x4D45E tests `level_players_active`: once every hero has left, the exits have already
  ended the level and the timer's end does nothing more. It now tests the word.
- The initials editor redrew its whole panel twice a frame. 0x49DE6 draws one initial at a time through
  `name_entry_draw_large_char` (0x4A44A): the stepped one in the cursor's palette (0x49F14), and on a commit
  the committed one in the player's text palette (0x49FF2), then the new cursor (0x4A05C). The panel is
  `setup_infopanel`'s, drawn as the dwell begins. It now draws as the ROM does, through `draw_initial`, which
  the panel's own loop (0x4A418) uses too; the secret-name editor had the same fault (S-214).

The other 112 are recorded with their reasons in `CALL_GRAPH_REVIEW.csv`, by class: the record-chain plumbing
(MobTable's methods for the ROM's placement wrappers and register variants), the alpha text services
(gauntpy's writers take a cell, not an address), screen set-up done in gauntpy's loaders, the EEPROM model,
gex's maze decoding, the playfield writers split by what they write, a shared tail the ROM enters by branches,
and the Python-only structure now listed among the open issues. 90 more calls go to routines the crosswalk
records as unported. `test_rom_callgraph.py` fails on a new difference until it has a reason, and on a reason
whose difference has gone.

### S-267 · where a flight's time goes, and a quarter of it saved

S-266 put gauntpy's own tick at about half of a flight. Timed without a profiler, it was a quarter: of a
30,000-frame flight (pilot 3, warp, seed 143, 35.6 s), the comparison took 10.4 s, gauntpy's tick 9.1 s, the
pilot 8.3 s and the ROM 7.5 s; the other flights split the same way, the comparison always the largest. All
three Python parts were made cheaper, none of them changing what runs:

- **The tick.** The monster walk decodes each record's type itself and only dispatches the types 0x40FB4 acts
  on (treasure, generators and monsters), so walls and floor items no longer cost a call each. On a level with
  no dragon, `_dragon_slot` walked the whole chain through the iterator every frame; it now walks the link
  words inline. A record move (`move_slot`) rebuilds the band entries once, after both its halves, instead of
  after each; and `_commit_move` lost an import it never used, which ran on every monster step. The monster
  walk went from 4.4 s to 3.7 s of that flight, and the dragon from 0.66 s to 0.26 s.
- **The comparison.** The four record tables come in one read, every table is compared as a list of words
  without being copied first, and the 114 single-word fields `ram_map.py` mirrors are compared at once, with one
  unpack and one `attrgetter`, masked as the loop masks them; the loop then walks only the other fields, or all
  of them when one of those differs. A frame's comparison went from 308 to 208 µs.
- **The pilot.** The route search takes each cell's neighbours from a table built once, in the same order, and
  the target scan skips empty cells in C.

That flight now takes 29.4 s. Four wide end-state digests (every record word, the band entries, the playfield,
the alpha layer and the route grid, after 20,000 to 30,000 frames) are the same as before, and differences
planted in each kind of compared word are each still reported. All 50 flights and the checks pass. That run took
576 s, against S-266's 537, but on a slower machine: the checks this left alone ran about a quarter slower too
(level loads 157 s against 124), while the flights' own time came to 1,740 process-seconds against 1,769. A full
run's wall time moves with the laptop's heat as much as with the code; timing one flight alone is the fair
comparison.

### S-266 · the title screen's chain and band heads, and the plain run's floor

**The title.** S-264 and S-265 left the title screen out of the band-head and chain comparisons, on a reading that
the ROM's title had no chain head and no band heads. Half of that was wrong. `title_logo_init` writes its records'
link words itself (from 0x4DAE2): the logo's records and the "II" records (pictures 0x2700-0x2727) each link on to
the next record of their own group, the logo's last (0xB7) to the slot after it, the "II"'s last (0xBE) to itself,
and nothing is the chain head. But `scroll_apply` (0x4D956), which moves the title, writes the band heads too: from
the band of record 0x20's V word it points them at 0x20 (when the logo moved), at the first record of each of the
nine rows, and at 0x75 to the end of the table; and a move of zero links rows 4-8's last logo records on to 0x75. A
write hook on the ROM's link table over the title found those five writes, all from 0x4D97C. gauntpy's title now
links its records that way (`_link_title_records`) instead of inserting them, and its `scroll_apply` port writes
the band heads and does the zero-move relink, and moves records while their link words are nonzero, as the ROM
does. The renderer draws the title's records in slot order while the chain has no head, which is the order the
chain used to give them. Pointers and band heads then match the ROM on every frame of untouched attract, and the
lockstep compares both on the title too. `test_the_title_links_its_records_as_title_logo_init_does` holds the
layout.

**The plain run.** `check_all.py --flights 50`, every flight and check without recording coverage, takes 537 s.
That is at the budget's floor: its jobs need about 3,200 process-seconds, 540 s at six processes, with level loads
the longest single job at 124 s. Going further means less work per flight (S-267 measures where it goes); the
comparison names a hero's words only when one differs, which trims a little more.

### S-265 · the record chain compared, and the smaller checks on one machine

**The chain.** The lockstep compared each record's type and state bits, the top six of its link and state words,
but not the low ten: the next and previous records in the depth chain, which order the monster walk and the
drawing. A probe of every pointer found them equal on every frame of a warp, a thief and a game-over flight and of
untouched attract, a level change included, except on the title screen, where the ROM's title links its records in
its own order (0x4DAE2: record 0x74 goes on to 0x7C, gauntpy's to 0x75) while gauntpy chains them for its renderer.
The lockstep now compares both pointers of every record on every frame but the title's, and all 50 flights pass.
(S-266 mirrors the title too.)

**The smaller checks.** The thief and dragon walks, the secret-room, name-entry and forcefield checks build their
machines with `reuse=True` too, as S-264's level loads and sweeps do. `rom_coverage.py all` took 635 s, from 785,
with the same 5,440 blocks.

**The secret name.** The ROM keeps the secret winner's name in its dialog text buffer (0x904AA4), where gauntpy
keeps the two apart. No play runs during the entry, so nothing opens a box over the name; `ram_map.py` says so.

### S-264 · cheaper flights, the band heads compared, and every record compared

**Cheaper flights.** A 30,000-frame flight takes 38 s, from 52. In the lockstep, `_ram_differences` reads each
field in one unpack and walks only one that differs, and the record checks compare the raw link and state words
before shifting them. The pilot's target scan reads the link and picture lists directly, a goal's object types
built once, and its walk binds its lookups. `MobTable.rebuild_slips`, which runs on every insert and unlink, walks
the chain inline. A flight ends in the same state as before to the bit.

Under `rom_coverage.py fly` a flight took about 68 s: its block hook called Python for every block the ROM ran. A
block that starts where one already ran covers the same instructions, so the flight now replaces its hook at
frames 30, 100, 300, 1000 and then every 2000 with hooks over the gaps between the starts seen so far, and flushes
the translation cache: only a new start calls Python, about 40 a frame. A coverage flight takes about 50 s. The
blocks recorded are the same, block for block, as with the one hook over the whole ROM
(`GAUNTPY_COVERAGE_FULL_HOOK=1`) on a warp, a thief and a game-over flight, and
`test_the_narrowed_hook_records_what_the_full_one_does` holds them to it. `rom_coverage.py all` took 1,033 s, from
1,143, with the same 5,440 blocks. The rest is the checks: each `rom_exec` machine they create hooks the whole ROM,
and they create thousands, so recording doubles the level-load check (46 s to 100 s on two mazes) and adds a fifth to
the reflect sweep.

So the checks reuse their CPU. `RomMachine(reuse=True)` hands each process one CPU, reset to a new machine's state for
each case: RAM zeroed, the ROM area rewritten only if a routine changed it (a write there would flush the
translations), the plain maze ROM back where a Slapstic was, the hooks the last case added removed, the registers
as a new CPU's; the machine that had it loses it, so a stale one fails at once
(`test_a_reused_machine_starts_as_a_new_one`). A reused CPU keeps its translated code, and under coverage it narrows
its hook every 200 cases as a flight does. `level_load_check.py` and `rom_sweeps.py` use it: two mazes' level
loads take 36 s instead of 46 plain and 51 instead of 100 recording; a slice of the reflect sweep 10 s instead of
15 plain and 9.5 instead of 18 recording. The blocks recorded are the same with reuse as without
(`GAUNTPY_ROM_REUSE=0`), 1,595 of them over those runs, and the loads still agree. `rom_coverage.py all` took 785 s,
from 1,033, with the same 5,440 blocks.

**The band heads.** `priority_bucket_heads` (0x905F80) pick the stretch of the chain the monster walk covers
(0x49076), and only the level-load check compared them. The lockstep now compares them every frame. gauntpy
rebuilds them whole where the ROM updates them as it inserts and removes (0x5DD5E, 0x5DE90), taking a removed
low slot's band from its raw slot; the two agree on every frame of all 50 flights. On the title screen the ROM's
are all 0, because the title links its records directly (0x4DAE2), while gauntpy chains them for its renderer,
so the title is left out. (S-266: they are not all 0; `scroll_apply` writes them, and the title now mirrors it.)

**Every record compared.** The lockstep compared only records with a picture, since the ROM leaves old words in
empty ones. They now match gauntpy's, and every record is compared:
- an effect that runs out keeps its H and V words (S-261);
- `pf_replace` floors a tile marker (0x8000 or 0x8001) by clearing only its picture and link (0x5F37E-0x5F384),
  where gauntpy also cleared its state; and the level setup's own removals go that way, which gauntpy did with a
  full clear: the unchosen exits (0x43EBC), the unchosen player starts (0x43E7E) and the deletable trap walls
  (through 0x5E7A6). Write hooks on the ROM's record tables over a level load showed each such cell given a
  marker and a position, then floored at 0x5F380.
The level change itself clears the old records on both sides. A probe that compares empty records' H, V, link and
state words found nothing left over 12,000 frames of a warp flight and of a thief flight, and all 50 flights pass
with every record compared. `level_load_check.py` compares empty records too, and its 14,663 loads agree.

### S-263 · the newly compared words on MAME

S-261 and S-262 compare their words between gauntpy and the harness every frame, and `--follow` compares the
harness with MAME, but only by records and the seed. So MAME's own RAM was dumped after chosen passes and
compared with the harness's. `mame_replay.py --dump N` now does that in full: it names every differing word from
`ram_map.py` and the words `game_run.py` compares beside it, groups the record states, alpha cells and colour RAM,
sets the sound board's words apart, and says when MAME ran late before the pass, or that the flight ends before it
(`tests/test_mame_dump_report.py`). The dumps:
- seed 142, `--pilot 2 --warp`: frame 570, a box up (row cursor 9, its bottom row, under a box five rows high), and
  frame 795, after it went (`ptr_dialog_pos` moved down exactly five rows, size and place kept);
- attract with no pilot, frame 300: the logo pointers;
- seed 516, `--pilot 2 --thief`, each from `--from` a few passes before: frame 2333, a hero mid-transport
  (destination 0x2FE); frame 2773, a demon's shot (owner 0x3A2); and frame 14186, the thief's transport timer at 5.
Every word agreed: the dialog box's five words and pointer, the logo and exit pointers, the colour latch and base,
the saved supershot, the transport destinations and phases, the shot owners, the thief's transport timer and the
exit table. Past the sound board's idle timer (0x9049F2), which the harness answers for, the dumps differed only
where MAME's timing does: the thief dump's pass ran late on MAME (frame_overflow 8), which moved the seed and one
record (`--follow` over frames 14,100-14,400 then agrees for 300 passes, 35 late), and the two level-1 dumps held
six playfield colours a pulse phase apart, from the extra VBLANKs of the level load (open issues).

### S-262 · a full run in sixteen minutes, and the rest of the uncompared words

**Faster at the same budget.** The process budget, not idle time, sets the floor: 50 flights and 23 checks need
about 6,400 process-seconds, 18 minutes at six processes, so running the flights beside the checks could save
only the idle tail of each half. The work inside the checks was the larger lever:
- `level_load_check.py` read the record tables and the playfield one word at a time, about 8,300 Unicorn reads a
  case, and deep-copied each state before loading it into the ROM. `RomMachine.read_words` reads a table at once,
  and the copies are gone: `load_state` only reads the state, which
  `test_loading_a_state_into_the_rom_leaves_it_unchanged` holds it to. The check takes 136 s on its three
  processes instead of 304, with every planted difference still reported.
- The reflect sweep spent 85% of its time deep-copying an empty state for each of its 110,592 cases; the other
  sweeps, the thief and dragon walks, the forcefield and name-entry checks did the same. All load the state as it
  is now.
- `rom_coverage.py all` runs everything through `check_all.py --coverage`, one budget with the longest jobs
  first: flights record through `rom_coverage.py fly` (which now exits 1 on a difference), the other checks
  through `GAUNTPY_ROM_COVERAGE`. The whole run took 991 s, from about 20 minutes.

**The uncompared words.** Of the 17 left in `tools/ram_map.py`:
- Compared as they are: the playfield colour latch (0x90401E) and its base (0x904020), whose note had named the
  wrong word, and `secret_saved_supershot` (0x905F6D), which demon shooter 5 reads and nothing compared.
- The dialog box, now in the ROM's form and compared: `dialog_clear_message` (0x4C70A) only fills the buffer,
  the expiry (0x4CCBC) only erases the box, and nothing resets the geometry, where gauntpy had done all three in
  one function and marked "no box" with zeros and -1. The row word is a cursor that each line drawn but the last
  moves on (0x4C5D8): compared, it differed the frame the first box was drawn, by the box's height. The expiry
  erases through `ptr_dialog_pos` (0x904A96), which gauntpy now keeps and compares.
- Compared as pointers: the logo colour table (0x904A20 = 0x5AC20 + 2 x index), the logo motion program
  (0x904A10, four bytes a record), and the exit script (0x90489C, set once a level from the floor pattern). The
  colour step now tests the word after the one it read, as 0x4DDBC does, so the index is always the pointer's.
- Left, each with the reason in `ram_map.py`: `secret_saved_keys` and `secret_saved_potions`, copies of compared
  words; `last_coin_state`, a copy of the OS's coin bytes, which gauntpy does not run; the secret name buffer,
  which the ROM shares with the dialog text (whether a box can open during the entry is not checked);
  `level_start_pending`, gauntpy's own flag where the ROM has only its place in `main_start_game`; and the VBLANK
  semaphore.

### S-261 · faster lockstep checks, gauntpy's own guards, and four words moved to the ROM's form

**Why the checks were slow.** A flight spent 45% of its time in `Lockstep.differences`: about 170 words a frame
read from Unicorn one call each, and every array (records, playfield, alpha, colour RAM, the thief's grid) walked
element by element even when it matched. It now reads game RAM once a frame, and each array is compared whole
first, walking only to say what differs: a 30,000-frame flight takes 52 s instead of 60. Planted differences in each
compared area are all still reported. The rest is the budget: `tools/jobs.py` keeps every tool to a quarter of the
logical CPUs (6 of 24 here; S-224 ran the checks and 8 flights on all of them in about 2.5 minutes), there are now 50 flights of
about a minute each, and `rom_coverage.py all` runs the flights and then the checks. The checks take 9.5 minutes,
led by level loads (304 s) and the reflect sweep (248 s), each on half the budget.

**gauntpy's own guards.** S-260's bug was a guard the ROM does not have. A pass over the guards, clamps and
fallbacks in game code that a ROM note or a comment admits changed these:
- `main_treasure_timer` tests both timers as the ROM does (`tst.w`, 0x4D2B2 and 0x4D2BC) and counts the treasure
  timer as a word, so only zero stops it.
- The spawn chance with no hero on the level reads the byte before its table (0x40E45, 0x00), as 0x40F7E does,
  rather than clamping to the first entry.
- The thief's arrival delay has no floor on `level - 6` and no guard on the random range (0x4E59A-0x4E5A2); the
  delay is only drawn from level 8, where neither mattered.
These cannot be reached, each for the reason given, and stay: the moving exit's no-exit and same-exit returns
(only mazes 3, 16, 18, 25, 74, 94 and 106 move their exits, with 2 to 11 each); the thief grid's bounds check, which
raises rather than carrying on; the shot-victim index check, which the ROM lacks but a hero palette only ever
carries a player index; the `max(0, ...)` floors on `level_players_active` and on the hurt cooldown (always 0x12, a
multiple of the 6 it loses); and the score-per-coin division's coin guard, where a victim always has a coin.

**Four words in the ROM's form, and compared.**
- `active_mob_ids` (0x9048C8): gauntpy marked a free shot channel -1 and filled in its owner, depth key, counter and
  arc on the first move, for channels armed by hand. The creators set all of them, so the words now keep the last
  shooter as the ROM's do, and words 4-11 are compared.
- `thief_tport_timer` (0x904BD6): `thief_setup` parked it at -1 every level, which the ROM never does; only a
  deployment (0x4DFA4), a departure (0x4F6A2) and a transport's end (0x4725A) park it, and a transport starts it at
  0 (0x4FC24). It boots 0 and is compared. Comparing it found the difference on frame 60 of the four flights tried.
- `player_tile_or_tport_dest` (0x904BD8): gauntpy copied each hero's cell into it every frame, and at a join. Only
  the transport routines write it (0x50224, 0x50662), and every reader waits on a transport. Compared.
- The exit table: `game_run.py` compares the count (0x904A06) and the cells (0x910740) every frame, which would have
  caught S-260 in any flight.
Measuring the speed-up showed one more: when an effect runs out the ROM calls `mob_depth_remove` and clears only its
picture (0x4741A-0x4742A), and its H and V words stay, where gauntpy cleared all five. Those are the words the thief
reads for cells 0x40D-0x410 from past row 31. gauntpy keeps them now. At a level change the ROM also keeps old H and
V words under empty cells from 0x20 on; nothing reads them, so that is left. `monster_iter_ptr` is compared doubled,
and the exit script pointer, the dialog box marks, the logo indices and the coin edge state stay as they are.

**On MAME.** `mame_replay.py --pilot 4 --it --seed 1603 --follow`: frames 5,400-5,900, a second IT tag while a hero
holds IT (frame 5694), 500 passes, 31 overrunning; and frames 7,000-7,400, the holder tagged again (7131 and 7304),
400 passes, 39 overrunning. gauntpy, the harness and MAME agree throughout, with the new comparisons on.

### S-260 · the IT pair, a moving exit left unpicked, and two door edges that cannot happen

`game_run.py --it` sends each level to a maze with two or more IT monsters (18, 50 or 69), gives the heroes
six keys, since most of those IT monsters wait behind doors, and walks them into IT without firing (a shot
only phases IT out). A second IT monster then tags a hero while another holds IT (0x49690), and sometimes the
holder itself, whose label set returns at once (0x4587A). All nine seeds tried match the ROM for 30,000
frames. `--pilot 4 --it --seed 1603` stands (50 flights).

**The same maze twice skipped the exit pick.** `exit_scan_level` had a guard so it could be called twice for
one level: it left the table alone when the fresh scan fitted inside the old `exit_slots` and the old
`exit_open_id` was still among them. Two callers, game start (`session.py`) and the attract demo
(`attract.py`), scanned again after `reset_and_load_level` had already scanned. But a level that reloads the
maze before has the same exits, so the guard took it for the old level: no pick, no `getrandom`, the losing
exits left in place and the old countdown running on. The ROM picks again (0x43D8C) and re-arms the timer
(0x43B90). With three mazes to warp between, `--it` met this on three seeds in nine, between frames 15,745 and
27,796. The pre-compass code (S-259) stops at the same frames. The random warps of the other flights rarely
load one maze twice running. The guard and the two extra calls are
gone, and the scan runs once per level load, as maze_new_level_setup does.

**Two door edges are unreachable.** `main_open_doors` steps a door's opening right (0x45CBC) or left (0x45DAC)
with the column masked to 0x1F inside its row, then repeats the up and down arms' edge tests. Right stops at
cell 0x400 or more, which a row-masked cell never is (0x45CE4). Left stops below 0x20 (0x45DD4), which needs a
door on row 0, whose cells hold the heroes' and shots' records. The queue starts at a touched door cell
(0x51F9E), and the up arm stops short of row 0 (0x45C5A). `tools/rom_coverage.py` lists both as "door rows".

### S-259 · one compass: monsters and heroes keep the ROM's directions

gauntpy kept a monster's direction (the state word's low three bits) and a hero's facing
(`player.direction`) two steps round from the ROM, with 0 = right, and converted wherever they met the
ROM's tables. Shots, the thief and the dragon already used the ROM's compass (0 = up, 2 = right,
... 7 = up-left). Now everything does. S-258 found no live bug in the conversions and called the change
churn. That was the wrong test: the goal is to mirror the ROM, and a second compass is a place to part
from it. The change showed that the old compass did cost something:
- `tools/rom_exec.py` copies state words raw into the ROM test machine. A test that set up a monster
  and called a ROM routine had handed it gauntpy's directions, unless the test converted them itself
  (`test_rom_execution._rom_compass`, now gone). The machine's fighting latch (0x9049AC) was written
  with a +2 for the same reason.
- The lockstep converted the state field for monster types only, and skipped state words on the title
  screen, where no type was left to say which compass they were in. It now compares every state word
  as it is. It also compares each hero's facing (0x9049A4) and fighting latch (0x9049AC) through
  `tools/ram_map.py`, in place of two hand-written checks. All 49 flights match with the wider comparison.

Some crossings had no ±2 to find. The demon's range gate (0x41ACA) picks its horizontal check with bit 1
of the direction, set for right (2) and left (6). gauntpy tested `direction in (0, 4)`, right and left on
the old compass, and would have checked the wrong axis on the new one. The Super Sorcerer's touch
(0x52782, 0x52830), the Death prize's state (0x4B5FC), level placement (facing down, 4) and the IT
fold (0x4BC92) wrote old-compass values directly. The tests caught all of them before any flight ran.

`tests/test_coordinate_boundaries.py::test_game_logic_keeps_one_compass` replaces S-258's guard. It
fails on any quarter turn of a direction (`(x ± 2) & 7`, `(x ± 6) & 7`), or any table that is one, in
game code.

### S-258 · the monsters' compass: an audit, and nothing to fix

*Superseded by S-259, which moved monsters and heroes onto the ROM's compass.*

gauntpy keeps a monster's direction in its state word on its own compass, the ROM's less two. Like the hero
type (S-257) and screen rows (S-256), that is a private convention, so an audit asked where the two meet
and whether any crossing could part from the ROM. None does:
- The direction bits are read and written only through `monster_state._get_direction`, `_set_direction`
  and `monster_movement._write_direction`. No other code reads them.
- Every crossing converts: the four probes (0x41272), the post-probe write (0x4133E), the turn from a
  delta (0x41B7E), the random roll (0x41242), the animation tables (`_monster_animation_index`),
  monster shots (`monster_create_shot`), generator spawns, level placement (ROM down, 4, stored as 2),
  the locked treasure's Death prize (ROM 0, stored as 6), and the acid's windup (0x49948-0x49988, which
  keeps the low 10 bits as the ROM does).
- No record keeps its state word across a change between a monster type and another: the potion blast
  swaps generator types only, and the other type changes are traps, exits and generator tiers.
- The lockstep compares every record's state word every frame, converting the direction for monster
  types, so a mismatch in any state the flights reach would already show.

`tests/test_coordinate_boundaries.py::test_state_word_directions_are_read_only_through_the_monster_helpers`
fails if a state word's direction bits are read anywhere but the helpers and two audited reads of a hero's
player index. Storing the ROM's compass instead, as S-257 did for the type, would remove the conversions;
with nothing parting, it would be churn for no gain.

### S-257 · how gauntpy knows a hero: an audit

The lost-hero work found the same mismatch five times. The ROM knows a hero by its record: the palette
nibble of its H word (0x0C-0x0F), type 0 in its link word, and the player in its state word. gauntpy
often asked whose slot a cell is, and gave hero records type 0x0F. An audit of every such place found
four more that part from the ROM for a hero with no hero palette:
- `_player_fight_collision` (0x52192). A palette-0 type-0x0F record was taken for the thief, and a
  hero walking into a lost hero fought it or robbed it of the thief's loot. The ROM finds type 0, below
  its table, and is blocked (0x521EC -> 0x5286E).
- `thief_handle_tile_collision`. Type 0 is in the remove table (0x4F8EA), so the thief clears a lost
  hero's record. gauntpy read 0x0F and only blocked.
- The two corner squeezes (`corner_squeeze_geometry`, `squeeze_through_check`). These blocked on
  0x0F, where type 0 lets the squeeze go on.
- `main_exit_move` (0x52918-0x5296E). An exit moving onto a hero walks out the player its palette
  names (nibble & 3), and removes any other record. gauntpy walked out whichever live player's slot it
  was.

The fixes first relied on `low_ram.rom_object_type` to read a palette-0 hero record as type 0. The
standing flight `--pilot 3 --shove --seed 923` then stopped at frame 17,139. That is the grey Warrior: the
thief's transport placeholder has taken the Warrior's record, so the hero drives a record of the thief's
type, 0x0F, palette 0. gauntpy, giving every hero record 0x0F, could not tell it from a lost hero's,
whose ROM type is 0. So gauntpy now stores what the ROM stores. A hero's record is created with type 0,
at a level start (`player_start_inner`, as `mob_create` is passed at 0x48DB6), at a transport landing
(0x5098A), by the dev scenarios and by the host's fallback start, and only the thief's records carry
0x0F. `_player_fight_collision` now asks the palette nibble first, as 0x41D80 does, before dispatching
on type, and `rom_object_type` is simply the stored type, past cell 0x3FF included. Seeds 923, 1305,
1502 and 1505 fly 30,000 frames with no difference. The tests that asserted the old type now expect 0,
and the tools' fixtures build hero records with type 0. The thief walk's had built 0x0F and handed the
ROM 0, and once gauntpy read the stored type, seven `moving` walks parted on the thief's route test.
All 49 flights, the 23 checks and the suite pass.

The remaining cell-to-slot comparisons are all the mover's own record or sit behind the palette test.
`tests/test_coordinate_boundaries.py::test_cells_are_matched_to_heroes_only_where_audited` lists them,
and fails on a new one until it is audited. `tests/test_lost_hero.py` and `tests/test_exits.py` have the
cases. The thief and the moving exit removing a lost hero come from reading the ROM; no flight has met
them yet.

### S-256 · native positions in game logic: the dragon's aim, and a guard

S-255's fix raised a question: where else does gauntpy's game logic read a position as a screen row?
A screen row folds a V word into the playfield and turns it over. The ROM subtracts the words
themselves, so the two part as soon as a position wraps through 0. Outside `coords.py` there were five
such reads, four of them in the dragon:
- `_choose_move_direction` (0x53E4A). The head is at `(V + 0x800) >> 7` and a hero at `(V + 0x400) >> 7`,
  native, and the V difference is never wrapped (0x53E66-0x53F28). A head record with its V word just
  under 0 would be below every hero, where screen rows put it a maze height above them.
- `_dragon_die`'s loot cells. They are taken from the head's words, less 0x400, plus a ±0x800 step by
  facing, with the ROM's own column and row arithmetic (0x54248-0x54318). This was equivalent for real
  positions and is now exact.
- `_player_cell`, which nothing called, is gone.

The new `rom_sweeps.py dragonaim` sweep runs `dragon_choose_move_direction` for a head anywhere, half the
time on the bottom row with V just under 0, among one to four heroes. 0 of 20,000 cases differ; the old
code differs in 4,743. Those cases need a head record whose V word is under 0, and play never makes
one: the head's record keeps the V word it was placed with (0x001B on row 31, in mazes 13 and 41, just
above 0), and its sway goes into `dragon_head_vpos` instead. So the old code was right in every state
the game reaches. The change removes a fragility, not a difference anyone could see, and the sweep and
the guard keep it that way. On its open floor the sweep also turns a dragon between up and left, so
it runs the two "dragon compass" blocks (0x540A6, 0x540B0) that no shipped dragon reaches (S-253), and
the report now counts them as run.

`tests/test_coordinate_boundaries.py::test_game_logic_reads_positions_as_native_words` now fails on any
`vpos_y`, `screen_y` or `decode_vpos_at_y` call in `src/gauntpy/game`, but for two display uses it names:
`MobTable.position`, which no game routine calls, and a text box's cell in `score.py`, which is taken
modulo the screen. It flags all four old dragon reads.

### S-255 · the thief's dodge from below the edge, and the lost hero on MAME

Seed 1502 differed at frame 12,515. The lost hero fired down from (0, 0), and its shot stood at
V 0xFF09, just below the maze's bottom edge, with the thief two rows up the left edge, walking up. The
ROM's `thief_find_aligned_shooter` (0x4FCF0) found it on the thief's ray and started a dodge.
It subtracts the two V words shifted down to 9 bits (0x4FD14-0x4FDCA), corrects for wrap only when the
maze wraps vertically, and divides with `divs`. gauntpy subtracted screen rows, each folded into the
playfield, which put the shot a maze height away on the other side. It now takes the V words as the ROM
does and turns the sign for its screen-row ray tests. Seed 1502 then flies 40,000 frames past the loss
with no difference. `tests/test_lost_hero.py` has the case.

`game_run.py --lose`, once every hero is in play after frame 3,000, leaves hero 2 with no position on
both sides, as the thief can, and turns off forced exits. Its first frames match the scratch runs of
S-254, and seeds 1501, 1502, 1503, 1505 and 1506 fly 30,000 frames with no difference. The poke is only
H and V words, so `mame_replay.py --follow` now makes such pokes on its side too and follows on,
instead of stopping as it does at a warp. On MAME:
- seed 1505, frames 2,900-3,600: the lost hero's record moves to the open corner and the hero plays on.
  700 passes, all three agree. The hero is off screen there, since the camera stays at the top of a maze
  that does not wrap vertically.
- seed 1502, frames 4,600-7,200: the landing on the lost hero's cell, the traded records and the blow
  charged to the lost hero. 2,600 passes, all three agree.
- seed 1502, frames 12,000-12,700: the dodge. 700 passes, all three agree.

The hero who walks out and waits (seed 1501) uses the pilot's forced exit, which follow cannot carry, so
it stays a harness observation. Seeds 1502 and 1505 with `--lose` are standing flights (49 in all).

### S-254 · free play's attract, the theft and death floors, and the lost hero with other heroes

Free play never returns to attract, and the pilot's first press used to start the game before attract
reached the title and demo windows its button tests need. With `--pricing 0`, `--edges` now holds the
heroes back for 15,000 frames, and its presses then walk the title, the demo and the legend's pages
(0x44646-0x446E0, 0x44826-0x4485C) and cut a message box short with a start (0x4422A). It also changes
two other things, in free play only, so the older `--edges` flights fly as before:
- now and then a hero leaves character select alone until it times out, and the game starts all the
  same (0x448A4-0x448CE);
- while a message box is up, the last hero is sometimes left 1 point, whose death cuts the box short
  (0x46B30-0x46B48).

Seeds 1403 and 1405 each reach all of these, with no differences, and are standing flights (47 in all).
`thief_walk.py`'s `poor` scenario gives the hero 37 health, which a mugger's 100-point theft floors at 0
(0x4E244). All 204 walks match.

A hero lost with no position (S-253), with a second hero playing: two-hero flights, with hero 2 put in
exactly that state on both sides once both are in play (H and V words zeroed). They found five
differences, each fixed:
1. `player_try_move_core` ends at the cell test (0x424CA) on every call, moved or not. A record whose
   words name another cell migrates there, and a lost hero's (0, 0) names the bottom-left corner, 0x3E0.
   gauntpy returned early when nothing moved, and skipped the test when the stick was centred.
2. Its palette nibble gone, a lost hero's record reads as the ROM's hero type, 0. In the shot dispatch,
   type 0 takes the bounds check (0x4B31E); gauntpy's own hero type, 0x0F, sent its own reflected shot
   to the PLAYERSTART arm.
3. At a transport landing, the tile scan removes a type-0 record outright (0x50CFE). gauntpy took the
   lost hero for the thief (type 0x0F) and dropped and scored the thief's loot. `low_ram.rom_object_type`
   now gives the ROM's type: 0 for a hero's own record, but not for the thief's, nor for a record a
   landing hero already names.
4. A landing creates the hero's record with that player's index as its state (0x50984-0x509C8). gauntpy
   copied the old record's state, which after two heroes shared one record named the other hero.
5. A creature's contact charges the player the record's state word names (0x495CA), not whoever stands
   there.

`tests/test_lost_hero.py` pins all five.

In the flights:
- the other hero's pickups and fights keep restarting the escape clock, so the lost hero waits longer;
- a hero who takes an exit does not end the level, but waits outside until the clock frees the lost one
  (seed 1501, with hero 1 sent out through `player_exit_sequence`);
- in seed 1505 the corner was open, and the lost hero played on from it;
- in seed 1502 hero 1 transported onto the lost hero's cell, and the two traded records more than once.

Seed 1502's difference at frame 12,515 is fixed in S-255, and these cases are replayed on MAME there.

### S-253 · the dragon's potions, health floors, a thief across the seam on MAME, and a hero with no position

`dragon_walk.py` has a `potion` scenario. The hero wakes the dragon, leaves, and drinks potions from afar
(`main_handle_potions`, 0x46FEA): the first stuns the dragon and the second sends it back to sleep with its
counter at -0x31 (0x470D2-0x47128). Each time, the hero steps back into the box, which reaches the proximity
test's arms for a dragon falling asleep (0x54AC2, 0x54AC6) and a stunned one (0x54ADA). All 60 runs match.
The turn across the compass wrap (0x540A6, 0x540B0) cannot happen. A dragon's head never leaves its cell,
it starts facing down, and it turns only to a direction its cell leaves open. In all 16 placements (mazes
13, 41, 67 and 78 under the four mirrors), regular walls close either up or left. `rom_coverage.py` lists
the two blocks as unreachable ("dragon compass").

`rom_sweeps.py floors` charges a hero with a few points left. It covers three cases, 9,000 in all:
- standing in a lit forcefield of a real level (`main_move_players`);
- touched by each kind of monster at each strength, now and then in the demo, where acid's first touch
  hurts at once (`monster_playerhit`, 0x49934);
- `player_damage_sample_update` with random sample words.

The ROM decides a forcefield from the playfield itself, a cell whose top-left tile has palette 3 (0x5337A),
so `rom_exec.load_state` now copies `playfield_ram` to 0x900000. The sweep found one difference in gauntpy.
The damage total is a word add clamped by a signed compare (0x50EF0-0x50F04), so a total past 0x7FFF goes
negative instead of stopping at 0x7D00. Its average is a `divs.w`, which rounds toward zero (0x50F22).
gauntpy now does both. It takes about 32,000 damage without a quiet second, so play does not reach it.
All 9,000 cases now match, and the three floors run (0x49A04, 0x4AAAE, 0x50F00).

`game_run.py --seam` (with `--thief`) flies to levels from 104, whose mazes wrap. When the thief chases a
hero, the pilot walks that hero up over the row seam and leaves it there, logging where the thief goes.
In seeds 1302 and 1304 the thief stops on row 1, heading for a cell in row 0, as S-252's walk showed. On
seed 1304 (level 329), it waits at 0x2B heading for 0x0B from frame 23,939. `mame_replay.py --follow`
replays that on MAME: 900 passes, all three agree. Seed 1305 found a difference at frame 5,199:
1. A hero's transport landed on the cell the thief had just walked into (0x387).
2. When the thief transported on, the record left at 0x387, now the hero's, kept its picture with H and
   V both zero.
3. The ROM's probes compare those words as they are, so the record stands at (0, 0) and overlaps nothing
   near it.

gauntpy's probes placed any record with both words zero at its cell's anchor. That fallback was a
convenience for test fixtures, and it made the thief's next step hit the hero and remove it. The fallback
has moved to `tests/conftest.py`, where it gives picture-only test records their cell's position, as
`rom_exec.load_state` does for the ROM. A test marked `real_positions` opts out. The same fix cleared seed
1303's phantom corner squeeze at frame 19,978. On MAME the hero of seed 1305 vanishes from the screen and
the stick no longer moves it: 600 passes, all three agree. It is out of play only until the escape clock
reaches 0x5208. With the pilot's forced exit and coin feeding off, that is frame 26,171, when the walls
become exits, and the hero starts its exit on the next frame and plays on from level 250. That run reaches
attract at frame 29,939 with no difference. With the pilot's interventions left on, the same seed
differed at frame 42,406: record 0x3A0's H word had bit 0x20 set in gauntpy and clear in the ROM (0xFE22
against 0xFE02). It is the lost hero again. On level 191 a second hero record had been left with no
position, at 0x3C0, and a grunt walked into that cell. When a creature steps into an occupied cell, the
ROM asks the occupant's palette nibble (0x413A2, `hpos & 0xF >= 0xC`). The lost hero's is 0, so the grunt
is only blocked. gauntpy asked which hero's record the cell is, so the grunt wound up an attack (the bit)
on a hero it could not reach. That test now asks `_is_player_cell`, the nibble and the identity, as the
probe's contact test (0x4129E) already did. `tests/test_monsters.py` has both cases, and seed 1305 now
flies 100,000 frames with no difference. Flights 1304 and 1305 are now standing flights
(45 in all). The book's bug appendix has both cases, with MAME frames.

### S-252 · the thief over the seams and round corners, and the ray marches among close neighbours

`thief_walk.py` has a `seam` scenario: in a maze that wraps both ways, the hero's trail crosses the column
seam either way or the row seam either way, as its record does (row 1 to row 31, since row 0 is the low
slots). It found a crash in gauntpy. Cutting a corner on row 31 heading down, `thief_compute_path` tests
the side cell below the row, cell 0x400 + column, by its link word (0x4FA40-0x4FA78), and gauntpy indexed
past its table. The ROM reads on into game RAM at 0x904000 + 2 x column. `game/low_ram.py` now gives that
word: the maze and level numbers, the frame counter, the scroll, the separations and the colour-set pointers
level setup leaves at 0x904036-0x904041 (0x44BB0-0x44BEC), which `rom_exec` now writes too. The shot test
that read the same RAM for a tagged top-row hit (0x40A44) uses it as well. With that, all 174 seam walks
match. Going up over the row seam, the thief's next cell is in row 0 (0x00-0x1F), and it stands on row 1
stepping for it for the whole run, on both sides.

After the walks, `thief_walk.py` runs 2,120 corner squeezes: a thief about to squeeze round a corner onto
the victim's cell, with the four heroes' transport words aimed at the cells it may land on, through
`thief_test_move_tile` (0x4E7FC). All match, and each hero's copy of the landing test runs (0x501A6-0x501EA).
The thief arm tests the record in D4, which `thief_probe_axis`, the only way in, leaves holding the
candidate (0x4EE30), so the sweep sets D4 for its direct call.

`rom_sweeps.py marches` calls the four ray marches (0x5E10C, 0x5E1D8, 0x5E2A2, 0x5E35E) for a creature
among neighbours that each stand anywhere in their own cells, by the maze's edges and the column seam or
away from them: 20,000 cases, all the same as `_ray_march`. That reaches four of the far-side arms, where
a record ahead stands past the probe once the probe steps (0x5E20E, 0x5E240, 0x5E272, 0x5E380). The other
three test the far flanking cell, across the march (0x5E19A, 0x5E264, 0x5E330), and need a probe standing
past its own cell's edge at right angles to the march, which no creature does: a monster keeps its old
position when the cell it enters is occupied (0x4142E), and a hero's record follows it or its step is
undone, except over row 0. `rom_coverage.py` lists them as unreachable ("march drift").

The three blocks of the thief's centring step left (0x4EAAE, 0x4EACC, 0x4EADC) need a thief whose position
is two cells from its own record, or one below row 31's anchor while centring on it. The anchors put the
column seam's wrap inside column 0 and the row seam's inside row 31, so a thief within its own cell
reaches only the arm the seam walks run (0x4EABE). The first two need the original game's fall off the
bottom (the open issue above), which files the thief's words in the wrong tables. The third also needs a dodge right after
the thief steps down off row 31. All three are left as not worth steering.

### S-251 · the camera across the seams, two transports bound for one cell, and r2 that waited for input

`rom_sweeps.py camera` runs `main_scroll_playfield` (0x46CAA) for three frames on 6,000 random parties of one
to four heroes, gathered by a seam, spread wide or caught in a transport, in mazes wrapping either way or not:
all the same. Two of its blocks cannot run (122 unreachable): a hero more than 0x140 below the party's high
edge is pulled 0xC8 toward it, so it can never pass that edge and raise it (0x46E8A-0x46E9A, 0x46EAE-0x46EBE).
`landings` adds transports with another hero already bound for the landing cell, by pad and by corner, which
reaches the pads' refusal of such a cell (0x50412-0x5045E). It now compares the stored landing word whole: a
pad on the last row names a landing 0x400 up, below the maze (maze 87's pad 0x3EC gives 0x40D), on both sides,
and `tport_player_move` ignores it and searches the pad's neighbours again (0x50662), so nothing moves there.
Its masking had shown that as a difference. The corner check it was aimed at, 0x501C0-0x501E4, is a second
copy taken only by the thief (0x5009A), so the thief sweeps are where it can be reached. 1,625 transports match.

`doc/` `make check` had hung for over half an hour twice in `generate_ram_operand_report.py`, with its r2
children idle. Every doc generator ran r2 with stdin inherited, and r2 opens a console on it ("Second cons!"),
so an open pipe on stdin could leave it waiting. All 41 calls now close stdin and time out after 180 s; one r2
call takes about half a second, the slowest step 31 s, and the whole check 3.5 minutes.

### S-250 · steering to the gaps worth reaching, and three differences they found

The sweeps reach most of what S-249 listed as worth reaching:
- `rom_sweeps.py shots` now also runs the trick hooks (tricks 5, 6, 0x52 and 0x5A, with a joined hero's 0xFF),
  super shot charges, a monster shot's top tier, a shot at another hero at 1 health (the damage floors and
  "don't hurt friends"), a larger party for the secret wall's prize roll, and potions burst with every first
  message already shown, for the super shot's speech;
- `walk` has pickup cases (poison at low health, random food on the diet, the food run below, hidden potions
  with full pockets, Repulse in a secret room, fake exits), and every object again with Transportability.
  The sweep had never set gauntpy's stick, which `corner_squeeze_geometry` reads (0x4FEE8), so squeezes past an
  object were never compared; with it, all 244 match;
- `scan` checks tricks 1 and 2 landing beside acid and Death; `reflect` puts the wall on the column seam
  (36,864 more cases, all the same); `pushes` adds a ghost beside the wall's path, mid-maze and on the seams;
- `level_load_check.py` loads every ordinary maze with its trick armed, the dragon's trick below level 12
  included, and draws the start screen with a secret hint owed.

Level 1's splash text is one record with no second line or link, so three more blocks are unreachable (120).
A new pilot mode, `--edges`, leaves a hero a few points among IT, forcefields and thieves now and then; with
`--coins` it lets attract run 4,000 frames, presses buttons and directions on all four sticks there, and starts
the games counter at 2,000. Seeds 1201 and 1202 stand, and a speech-off warp flight (seed 1203, settings 0x6890)
reaches the treasure countdown's silent arm (43 flights).

They found three differences, all fixed:
- **gauntpy did not count foods eaten in a row.** On every food the ROM bumps the eater's run (0x904AF6) or,
  for a hero not on one, clears everyone's and starts its own at 1 (0x51ADC-0x51B76); the tenth in a row with
  a party speaks the hero's name and line 0x9F (0x51B0C-0x51B4E). A join clears every run when it makes a
  party of two, and otherwise the joiner's (0x48B06-0x48B30). gauntpy had neither, and the harness could not
  see it, since nothing mirrored the word; `player_eatcount` now does, and `ram_map` compares it.
- **Attract's operator refresh restored too much.** Every 13th title, 0x444A4-0x444C2 re-reads the pricing
  and the settings word. gauntpy reloaded the whole saved image, which put back the last saved games counter
  (seed 1201, frame 7020: 2 in the ROM, 0 in gauntpy) and would have dropped unsaved high scores. It now reads
  those two words alone.
- **The demo cleared the last game's thief.** `main_start_thief`'s fallback for directly loaded levels ran
  `thief_setup` in the attract demo, which the ROM never does (seed 1201, frame 11878: `thief_mode` 0x81 in
  the ROM, 0 in gauntpy). It no longer runs in attract modes.

### S-249 · sorting what no comparison runs

Each of the 162 blocks no check or flight ran was read in the disassembly: the branches into it, the instruction
before it, and what it does. Fourteen cannot run in the shipped game, and `rom_coverage.py` now counts them apart
with their proofs:
- `ascii_to_alpha_glyph`'s backspace and punctuation arms (8): its one caller draws the backspace and dash
  itself, and is passed only initials and the secret code's digits and letters;
- `maze_new_level_setup`'s reset on a 33rd transporter (0x43A14): no maze has more than 17;
- `refresh_tile_visual`'s arms for types 0x3E, 0x11 and 0x3F (4): its callers pass only 0, 2 and 0x10;
- `pf_isblankfloor_stack` (0x5EA26): nothing references it, and a `bra` precedes it.

That makes 117 unreachable, and 97.3% of the rest run. The other 148 are grouped in the open item, with which are
worth steering to. `rom_coverage.py report --show N` had been ignoring `--show`, which the catch-all for `fly`'s
options swallowed, so the report listed at most 60 routines and one gap (0x5F936) was missing from it.

### S-248 · a hero left in the thief's marker, on MAME

`mame_replay.py --snaps F,F,... --snapdir DIR` saves MAME's screen after those flight frames, as `frame_F.png`
(`REPLAY_SNAPS` in `mame_replay.lua`, which calls `video:snapshot()` at the end of the pass). With it, the case S-236
and S-243 found in lockstep was looked at on the real machine. In `game_run.py --pilot 3 --shove --seed 923` the
thief transports into the cell the Warrior stands in at frame 17139 (level 202, maze 95), and its marker (picture
0x1709, palette 0, type 0x0F) takes the Warrior's record. The animation goes on writing the Warrior's pictures, but
the H palette nibble stays 0 until the Warrior leaves the level at frame 18409. MAME, handed the harness's RAM at frame
17100 and run on its own timing (it overruns from the first pass, so its course soon differs), did the same at pass
38, and the Warrior was still in palette 0 when the recording ended 1,350 passes later. The screenshots show it drawn
grey; two are in the book's appendix of bugs (`book/img/appendix_thief_marker_*.png`). gauntpy already matched.

### S-247 · the pad task, transports onto exits and walls pushed into them

`--rooms` now plays task 0x56 ("use 5 transporters") in maze 115. Its pads lie behind doors and secret walls, so
the heroes get six keys once they are in (entering the room stashed the winner's), walk through doors while they
hold a key, and walk to the secret walls and shoot them open. The pilot also squares a hero up with its cell
before it turns, pressing the diagonal: a hero is a cell wide but moves by pixels, sits square at H
`(column << 11) - 0x200` (0x50984), and one a few pixels off catches the wall beside the opening it wants. That is
for `--rooms` only, so the other flights keep their courses.

It found one difference. **gauntpy marked both pads as a transport began.** On task 0x56 the ROM sets the source
pad's bit when the hero steps on (0x5025E-0x5027E) and the destination's when it lands (0x509E4). gauntpy did both
of those, and also ran an older bridge in `main_cycle_tport_and_ffield` that set the progress byte to both pads' bits
on the first frame of the transport (seed 1001, frame 10704: `secret_tricks_flags[0]` 0x20 in the ROM, 0x30 in
gauntpy). The bridge, its two latches in the state and the tests that pinned it are gone; the two ROM hooks
remain, with their own tests.

Two cases no flight managed now have sweeps instead (`check_all.py` runs both). **`rom_sweeps.py landings`**
transports a hero onto an exit in every ordinary maze: from a pad whose partner has an exit beside it, with the
stick toward the exit and centred, and with Transportability from every empty cell within two of an exit, in all
eight directions, kept where gauntpy lands on the exit. 377 transports match the ROM, 235 of them onto an exit
that the hero then leaves by (0x508DE-0x50962). **`rom_sweeps.py pushes`** walks a hero into a movable wall with
an exit, an exit to 6 or a transporter beyond it, each way, with and without trick 10 ("push a wall into the
exit"); all 24 match, the winner included. Steering a flight there was tried first: heroes with Transportability
sent to the mazes where an exit lies across a wall corner wandered for 30,000 frames without one landing, and a
sweep reaches the same code deterministically and in a minute.

### S-246 · playing the secret tricks

`--tricks` now plays the trick it is on: a corner into a secret wall on trick 4 (from wall corners whose diagonal
cell is a secret wall, with Transportability), supershots at the invulnerable food on 5, the dragon on 9, potions
on 12. Once the exit has judged a trick it clears it on both sides, since `secret_check` (0x486FE) would otherwise
reload the countdown at the level's end and keep the next maze's trick off. `--rooms` wins a secret room each
level, as `--secret` does, sets its task to one no flight had reached (0x56 in maze 115, 0x5A or 0x5D in 116), and
plays it, with supershots for 0x5A once the heroes are in, since entering stashes their charges. Two findings
from the ROM: trick 5 and task 0x5A count a shot only while the shooter holds a supershot charge (0x4B81E), trick 5
counting invulnerable food (type 0x32) and 0x5A treasure (0x2E).

Reached: the trick 4 win, trick 5's shot, both dragon-trick arms, potions on trick 12, and tasks 0x5A and 0x5D.
Seeds 818 and 1001 join the standing flights (40), and the trick flights were flown again for the new pilot. Task
0x56 is not reached: room 115's pads lie behind locked doors. Seed 815 reaches the thief's step past row 31 (open
issue above), the first time a flight has.

### S-245 · the last steering gaps, and a dead hero's Death count

`--hoard` now gives the Wizard Repulse at each level start (608 frames, its entry at 0x5B72C), so VBLANK cycles the
Wizard's power palette (`palette_power_wizard`, 0x404E4). `--tricks` mostly picks tricks 4, 5, 8, 9, 12 and 13,
whose arms no flight had reached, and gives invulnerability on trick 8; that reaches the trick-8 hooks (0x49892,
0x4B306) and random food on the diet level (0x51C1A). `--shove` fires down the line while pushing. Seeds 814 and 905
join the standing flights (38); 802, 803, 808, 809, 903 and 923 were flown again, since their pilot changed.

Still unreached: no flight has pushed a movable wall all the way into an exit or transporter on mazes 51, 59 or 95;
the dragon trick's arms (0x4B2AC, 0x5442E) need a dragon killed on a trick-9 level; the trick 4 win (0x507D4) a
corner transport into a secret wall; keys on trick 12 (0x517AA); and the secret rooms' challenge tasks 0x56, 0x5A
and 0x5D (0x50268, 0x4B830, 0x51912), plus trick 5's treasure-shot arm (0x4B84A).

**A dead hero keeps its Death count.** `death_damage_counter` (0x904B3A) is written only by `player_start_inner`
(0x48E52) and by `death_damage_accumulate` when it dismisses Death (0x49A50). gauntpy also cleared it when the hero
died, so a hero who died with Death damage counted, and the ROM's count stood (seed 905: 0x74 against 0).

### S-244 · whether lateness can be predicted, and the decision not to model it

Measured with throwaway scripts, not tools. Following MAME's flags (`mame_replay.py --follow`) keeps the harness
in step with MAME for every pass of two windows: potions 605 from frame 8000 (1,265 passes, level 64) and dragon
314 from frame 20000 (1,469 passes, level 81). A block hook counted what the ROM executes each pass, with a rough
68000 cycle cost per instruction, for the VBLANK handler and the loop body.

* Late passes cost more: a median of 93,119 body cycles against 82,620 on time (potions), 96,420 against 74,232
  (dragon). A single cost threshold calls 99.4% of the dragon window right but only 82.7% of the potions one: after
  a late pass the next starts at once, mid-frame.
* A frame-timing model (VBLANK every 119,476 cycles, 7.159 MHz at 59.92 Hz, each taking the handler's measured 1,200
  to 1,700 cycles; a late pass lets the next start at once), with one scale on the rough cycle estimate as its only
  parameter, calls 94.8% of the potions passes right (scale 1.30) and 99.3% of the dragon ones (1.26), and 92.7% and
  98.6% at a shared 1.28. It holds the generators off on 90% and 16% of passes, against MAME's 87% and 17%.
* gauntpy runs without the ROM, so it would need its own cost estimate. A count of live objects is not one: it
  correlates 0.43 in one window and -0.38 in the other, and driven by it the model drops to 65.1% and 95.0%.

Only a per-routine cost model, summing calibrated costs of the routines gauntpy models each pass, could stand in,
and even the measured cost misses about one crowded pass in twenty. That was judged not worth building: crowded
frames stay unthrottled (rule 110), and `--follow` remains the check that gauntpy's response to the flag is right.

### S-243 · full pockets, shoved walls, and two differences they found

`game_run.py --hoard` tops each hero up to eleven keys and potions of the twelve allowed, which reaches the full
and nearly-full inventory arms (0x514C2, 0x51558-0x515FA). `--shove` walks heroes to the far side of a movable wall
with an exit or transporter in line beyond it, and pushes. Only mazes 51, 59 and 95 have one, each past items or
monsters, and no flight has yet pushed one in (door_traverse_*'s exit and transporter arms). Six more `--tricks`
seeds reach two more trick arms (0x4B90E, 0x518C0). Seeds 808, 809, 903 and 923 stand (36 flights).

**A hero is another hero by palette, not by slot.** When a hero's probe meets a record, the ROM tests its H palette
nibble (0x41D80-0x41D8C): 0x0C or more is a hero, and the nibble less 0x0C is which one; anything else goes to the
object collision, where type 0x0F is the thief (0x5227A). gauntpy asked whose slot the cell was. A thief that
transports onto a hero's cell leaves its placeholder there (palette 0, type 0x0F) while that hero's slot still
names the cell, so gauntpy shoved the hero where the ROM fought the thief (seed 923, maze 95). `_player_index_at`
and the type-0x0F arm now read the palette.

**Poisoned food does not count against the diet.** On trick 0x0D the ROM bumps the eater's progress after random
food (0x51C0C) and wholesome food (0x51CEE); the poisoned path (0x51C3E-0x51CBE) goes to the shared tail without
it, as book chapter 13 already said. gauntpy counted every food (seed 809, maze 76).

`random_seeded` is now listed unreachable: nothing references it and a table of four RAM pointers precedes it.

### S-242 · MAME replays from partway through a flight, following the real machine's timing

`mame_replay.py --from N` flies the harness alone to frame N and starts MAME from its RAM there, so a replay reaches
deep levels, dragons and secret rooms (it used to start at boot and stop at the first overrun, S-228). In deep play
MAME overruns within a few passes, and a replay alone still parts there: the flag zeroes the generators' chance
(0x40F96), so MAME draws fewer random numbers.

`--follow` hands the real machine's timing back: it flies MAME's input again with MAME's frame_overflow written
into the harness and gauntpy after every pass, and compares gauntpy with the harness, and the harness with MAME,
each pass, up to the flight's first warp. Six windows agree throughout: potions 605 (1,265 passes, 148 of them
overrunning by a whole field), dragon 314 (1,469, 72), thief 514 (447, 64), secret rooms 316 (528, 3), tricks 803
(2,000, 4) and shoot 705 (326, 0). So gauntpy's handling of the flag matches the ROM, and in these windows the flag
was the only way the real machine's timing reached the game.

The windows also measure how often the arcade is late: the flag is set, and the generators held off, on 87% of the
potions window's passes (level 64, two heroes, potions and a dragon) and 17% of the dragon window's (level 81).

### S-241 · code only the real machine runs, counted apart

The coverage report now has a second category beside "unreachable": blocks the arcade runs that the lockstep
harness, by its construction, never reaches. They are not steering gaps, and only a MAME replay can check them.
96 blocks, each with its reason in `tools/rom_coverage.py` (`_HARNESS_ONLY`, `_HARNESS_ROUTINES`):

* The OS's entries into the game: its reset, interrupt and exception vectors (watchdog IRQs, the sound IRQ,
  `game_exception_abort`) and its self-test, options and ROM-verify calls (`game_playfield_init`,
  `game_options_display`, `slapstic_verify`). The harness runs no OS.
* `eeprom_load_config` and `highscore_table_init`, which the harness stubs and skips.
* The main loop's entry, VBLANK wait, overrun arm (0x42B4E) and jump back: the harness runs only its body.
* `init_display`'s VBLANK wait, VBLANK's self-test hand-off, and `sound_response`'s handling of a sound board that
  answers, faults or stays silent.

Reading the never-entered routines also found more code no play reaches, now listed as unreachable: five jump
veneers (0x400DE-0x400F6) and five routines (`name_entry_step_char_copy`, `name_entry_draw_char_copy`,
`moblist_remove`, `refresh_tile_visual_legacy`, `pf_isff`) that nothing references and nothing falls into, and
`moblist_unlink_regs`, whose only caller is `moblist_remove`. 102 blocks are unreachable in all.

### S-240 · the wall-drawing gaps are code no play reaches

The largest pool of unrun blocks was wall and tile drawing, about 60 blocks. Read through, none of it can run in
the shipped game, so there is nothing to steer toward and nothing for gauntpy to differ on:

* `pf_wall_draw` 0x5EB7C-0x5EBB8 and `maze_tile_write_at` 0x463CC run only on the sentinel level 9999.
* `pf_wall_draw_stack`, `refresh_tile_visual_stack`, `pf_door_update_surrounding` and `pf_door_draw`'s stack
  entries: nothing in the game ROM calls them or holds their address.
* `wall_place_playfield_update`'s arms for wall patterns 6 and up: only cycling walls reach them, and the 13 mazes
  whose headers turn cycling walls on all have pattern 3 or lower; the random level flags never add the bit.
* `mob_place_tile`'s wall, stun, EXITTO6 and object arms: every `pf_replace` caller passes type 0, or 0x10.
* `maze_tile_write_at`'s 0x8003, invulnerable-food and Super Sorcerer arms: no shipped maze encodes those objects
  in its runs. The level-load check decodes all 117 mazes without reaching them, and maze 79 (pattern 6) loaded
  under all four mirrors uses `maze_place_object` instead, with no difference.

`tools/rom_coverage.py` now lists such blocks (`_UNREACHABLE`, each with its reason) and reports them apart: 52
blocks, with the always-taken branch of S-238.

### S-239 · trick levels, a harness change set aside, and an IT label left blank

`check_all.py --affected --game-only` sets a harness change aside, for one known to leave the existing flights as
they were (a new pilot mode): only game code chooses, and a flight with no recorded run always flies.

`game_run.py --tricks` warps each level to a maze whose header names a trick, from 1 to 0x11, on level 12 or
later so the dragon trick stands, and runs the secret-room countdown out so the trick is live. Heroes collect and
shoot items by turns. That reaches the diet, no-keys and multiplayer tricks' arms, trick 9's setup and challenge
0x5B. Seeds 802 and 803 stand (32 flights).

**IT tagging its own holder leaves no label.** The IT monster's contact arm clears the old holder's label
(0x4590E) and calls `player_it_label_set` (0x45866), which returns at once for the hero who already holds IT
(0x45872-0x4587A). So a holder tagged again keeps IT with a blank label. gauntpy redrew every label from the
holder afterwards, putting it back (seed 803: alpha row 13 column 36).

### S-238 · checks chosen by coverage, shooting what heroes pick up, and a wall left drawn

`check_all.py --affected` now chooses the other checks the way it chooses flights. Each check's processes record
their coverage under the check's name (`GAUNTPY_CHECK`, which pool workers inherit), and a check runs when it ran
a block of a routine the change models. Checks with no recorded coverage (the MAME demo comparisons, the RAM-width
check) run whenever game code changed, and a change outside game code runs none. For the dragon-probe fix of S-234
that is 6 of 17 checks and 11 of 28 flights, about four minutes instead of twelve.

`game_run.py --shoot` heroes fire while heading for items and movable walls too, and half their levels are wall
mazes. Seeds 701 and 705 stand (30 flights). What remains of `resolve_shot_hit` is secret-trick bookkeeping
(tricks 5, 8 and 9), a 1-in-N roll, and an arm that cannot run: 0x4B7BA-0x4B7BE ANDs with zero, so the branch is
always taken.

**A wall that goes at the first shot is left drawn.** With `level_flags` bit 23, `wall_crumble`'s first branch
(0x5305C-0x53098) zeroes the cell's four MOB words and returns. It writes nothing to the playfield. gauntpy also
stamped floor there, which drew three random floor tiles and moved the seed (seed 701: the seed differed, and a
generator's next roll with it).

### S-237 · potions in a fight, low health, and two differences they found

`game_run.py --potions` heroes look for potions and drink one when a monster, generator or dragon is within three
cells; they are fed only below 150 health, so the spoken warnings play; they carry one to four permanent powers;
half their levels are dragon mazes, where each is handed three potions. Seeds 605 and 603 now stand (28 flights).
Every arm of `main_handle_potions` runs, the dragon stunned, woken and stunned again included (0x470D2-0x47128), and
15 of `player_lowhealth`'s 16 blocks ("ALL YOUR POWERS WILL BE LOST!"). 5,284 of 5,725 blocks run.

**`calc_direction` does not mask the row.** It takes the columns `& 0x1F` but the rows as a plain `lsr.w #5`
(0x51144), so a thief escaping down from row 31 toward cell 0x417 heads down, to row 32. gauntpy masked the row
to 0 and, on a maze that does not wrap vertically, sent the thief up, into a hero (seed 605).

**The way out of a tally clears the mode first.** `main_start_game` clears `game_mode` (0x481F2) before the start
screen and the maze load (0x44DB4, 0x438AE). gauntpy cleared it after the load, so the maze after a treasure room
was placed with the mode still 1, which skips the level-12 rule (0x45E6A): a dragon appeared on level 7 that the
ROM left out (seed 602). The host's level skip, which skips the tally hold, now ends that mode itself.

### S-236 · transports with the stick let go, trick mazes, and four differences they found

`--thief` heroes now let go of the stick for half their transports, from a random stream of their own, so the
ROM picks the side of the pad (0x506C4-0x506E8) and sometimes keeps the hero on it. Half the levels go to a maze
whose trick is 1-4 ("try transportability"), with the secret-room countdown (0x904878) run out on both sides as
the hero exits so the trick applies (0x43930), and the heroes are given Transportability there. The standing thief
flights are now seeds 516, 508, 511 and 514, and `--frames 60000` stands too: attract left alone, which reaches the
demo's messages and the legend page (26 flights). That is 5,265 of 5,725 blocks with every check recorded.

**The thief files its escape route at the cell it leaves.** `thief_start_tport_anim` ends by writing the escape
nibble of `thief_current_pos`, pointing back to `thief_previous_pos` (0x4FCA2-0x4FCD4). gauntpy wrote it at the
destination pad, pointing from there (seed 506: grid byte 0x4A6 was 0x72 in the ROM and 0x02 in gauntpy).

**The thief's corner cell is not masked.** `thief_test_move_tile` builds the cell beyond the next one without
`& 0x3FF` (0x4E860-0x4E886), so a step up from row 0 is a word below zero. The grid read (0x5103E) divides that
word unsigned, and its 16-bit row offset sends the read 0x1780 or 0x1800 bytes below the grid, into the MOB link
table at 0x903854-0x9038FF. The thief arm of `corner_squeeze_geometry` likewise leaves its first step unmasked
(0x5001C-0x50044): the word below zero fails the signed `< 0x20` test, and the second step, built from that word,
reads its row bits as row 31 (0x50058-0x50094). gauntpy masked both and found an empty cell in row 31 at the first
step (seed 514: a thief transport the ROM never started).

**A creature reads a hero by its palette nibble.** The march's contact test (0x4129E) charges a hit only when the
blocking record's H palette is 0x0C or more. gauntpy asked which record is the hero. A thief transporting onto a
hero's cell replaces the hero's record with its placeholder (picture 0x1709, palette 0) on both sides, and a ghost
running into that only stops; in gauntpy it hit the hero and died (seed 508).

**The landing record is written afresh.** When a hero lands, the ROM builds the record's words itself: picture
0x1709, H `(cell << 11) - 0x200 + 0x0C + player`, V with size bits 0x12 (0x50984-0x509C8). gauntpy copied the old
record's palette and size bits, which were the thief placeholder's in seed 508. gauntpy keeps its own type and
state for a hero's record (type 0x0F), which the harness does not compare.

### S-235 · the thief's dodge and transports, and a landing beside the seam

`game_run.py --thief` warps to levels from 64 on, where every level has a thief (0x4E480-0x4E494: `level >> 3` against
`getrandom(8)`), in the mazes with two or more transporters. Heroes chase and shoot a thief that is about, and
otherwise take the pads, which lays the trail it follows. Three thief flights now stand in `check_all.py` (24
flights): seed 504 reaches `thief_begin_dodge` and `thief_end_dodge`, seed 508 `thief_enter_tport` and
`thief_start_tport_anim`, and seed 506 the difference below. With every check recorded, 5,179 of 5,725 blocks
now run (90.5%).

**The landing clearance test takes a plain distance, and wraps only the column.** `nearby_mob_clearance_test`
(0x50D14) rejects a landing cell when another hero's record in one of its eight neighbours stands within 0x7C0 of
the cell in both axes. The ROM subtracts the two unsigned 16-bit words without wrapping (0x50DD2-0x50DEE), and
skips a neighbour cell at or below 0x20 or at or past 0x400 (0x50DA0-0x50DAC), so only the column wraps. gauntpy
took the distance modulo 0x10000 and wrapped the row too. At column 0 the reference is 0xFE00 (4 px left of the
cell), so a hero standing at H 0 is 0x200 away in gauntpy and 0xFDF3 away in the ROM. With seed 506 the ROM landed
a hero on cell 0x3A0 and gauntpy refused it and took 0x3BF, across the seam.

### S-234 · the dragon's probe below the bottom row, and the fire gate's turn

The two differences S-233 found are fixed, and both flights now stand in `check_all.py` (21 flights; 314 replaces
311, which no longer lands a hit on the dragon).

**The dragon's footprint probe reads past the picture table.** `dragon_choose_move_direction` tests its two
leading cells as `0x902000 + 2 × cell` (0x53FEC, 0x54000). Moving down from the bottom row the cell is 0x400 or
more, which lands in the H-position table at 0x902800, whose words are almost never the 0x8000 wall marker, so the
ROM finds the way open and can target a hero there. gauntpy treated such a cell as blocked and published no
target (seed 314: `dragon_move_state` 0x1044 against the ROM's 0x441).

**The fire gate runs at each player channel's turn.** `main_handle_shots` reaches its held-Fire gate inside the
channel loop, from a free player channel (0x4754A -> 0x47B1A), after the channels before it. gauntpy ran all four
gates before any channel, so when hero 0's shot stunned hero 3 (channel 0) while hero 3 pressed Fire, gauntpy
had already armed hero 3's throw, where the ROM's gate saw the stun and refused it (0x47B7E). A live, consumed or
removed shot skips the gate on both sides.

### S-233 · which ROM code the flights run

`tools/rom_coverage.py` measures it. radare2 lists the basic blocks of every routine in the function index and
every jump-table destination: 5,725 blocks in 403 routines. Each flight runs with one Unicorn block hook over the
game ROM, installed before boot, recording the translated blocks the CPU executes; a mapped block counts as run
when its first instruction falls inside one. (Thousands of per-address code hooks cost time in proportion to their
number, and a block hook added after code is translated needs the translation cache flushed, or that code runs on
unseen.) `all` flies `check_all.py`'s twenty flights and merges them; the report lands in
`check_all_out/coverage/report.txt`.

The twenty flights run 4,913 of the 5,725 blocks (86%) and enter 335 of the 403 routines. Of the 49 never
entered, most cannot be: 16 vectors and veneers the OS or hardware enters, boot routines the harness replaces with
gauntpy's own (`eeprom_load_config`, `highscore_table_init`, `slapstic_verify`), the operator screens, and code with
no caller in the ROM (`name_entry_step_char_copy`, `moblist_remove`, `random_seeded` and others). The rest are the
blind spots listed under open issues.

Measuring it found one flight that tested almost nothing: with operator settings 0x6390 a start needs four coins,
the pilot stopped coining once health reached 500, and all four heroes sat in character select for 30,000 frames
on both sides. The pilot now coins a hero held there for two seconds, and that flight plays. Six dragon seeds then
showed that only one lands shots on the dragon, and that flight, and one other, found differences no standing
flight reaches; they are listed under open issues.

### S-232 · the ROM's boot values, and the logo's stop bit

Nine of the ten fields S-230 found booting set in gauntpy now boot as one_time_init's RAM clear leaves them, at 0:
`reflect_count`, `shot_direction`, `attract_legend`, `exit_move_timer`, `monster_generation_retry_timer`,
`highscore_rank`, `damage_sample_timer`, `player_respawn_speech_timer` and the secret name buffer. The ROM sets each
when it is first needed, and gauntpy already did the same at the same points, so play is unchanged. Two of gauntpy's
own writes went with them, by rule 114: **a free player channel re-armed its bounce count every frame**, where the
ROM loads 4 only on a fire press (0x47BBE-0x47BC8); and **finishing initials reset the rank to 10**, where
0x4A07A-0x4A116 read it and leave it, since `highscore_check` (0x49D48) writes it afresh at every death. Tests
and synthetic setups that leaned on the old values now do what the ROM's own path would have: a hand-armed shot
gets its four bounces, an active hero has the coin's speech timer, and a GAME OVER dwell has rank 10.

All but the name buffer join the RAM comparison. That buffer shares 0x904AA4 with the dialog text, which gauntpy
keeps apart, and `thief_tport_timer` stays at -1 because the scenario builders and thief tests rely on it.

**Every attract-screen expiry stops the logo's colour cycle**: 0x44866 writes 0xFFFF to `logo_cycle_timer`, whose
bit 15 holds `main_logo_updcolors` until the title's setup reloads it. gauntpy wrote 0, which would have let the
cycle take one more step; the title's reload kept it from showing. The counter is compared now too.

### S-231 · loose ends, and the tracking files

`check_all_out/` and the plugin's `rom_xcheck.txt` are ignored now. `start_attract_to_game`'s clear of
`bonus_amount` is gauntpy's own bookkeeping, with no ROM word behind it, and every bonus screen sets it before
showing it, so it stays, marked as such. The plugin rerun gives the counts above, and S-228's one unexplained run
(flight 406 under the coverage probe) no longer differs with or without the probe's code hooks. The open items
above were scattered through resolved entries and are gathered here. `GAUNTPY_HANDOFF.md`, `PLAN.md`'s status,
`FIDELITY.md`'s workflow and `doc/08_known_issues.md` had not followed the lockstep work and now do.

### S-230 · RAM widths from the ROM's own instructions

S-229 inferred each field's width and stride from the values flights wrote, which cannot tell a word from a long
when the word beside it stays zero; four fields came out 4 bytes wide that way and had to be narrowed by hand.
`tools/ram_widths.py` now reads them from the code. For every verified site in
`doc/generated/ram_linear_reconciliation.csv` it disassembles the instruction: a direct access gives its size, and
a `movea`/`lea` of the address is followed to the register's uses, each giving a size at its displacement and, when
indexed, a stride from how the index was scaled. `--check` compares `tools/ram_map.py` with that and is part of
`check_all.py`; it found one wrong width (`thief_pursuit_direction` is a byte, 0x904060).

With the widths settled, every field S-229 left unverified is explained from the ROM, and `ram_map.py` says why for
each. Most are values the ROM sets only when first used and gauntpy boots already set (a new shot's four bounces at
0x47BC8, the attract legend, the exit-move timer, the demo's generator retry timer); some are different encodings
(the ROM keeps `monster_iter_ptr` doubled, and pointers at 0x904A10, 0x904A20 and 0x90489C where gauntpy keeps
indexes); and some are notes in `state.py` naming the wrong word, which `doc/05_data_reference.md` already had right.
`monster_iter_ptr` is compared doubled. Two counters, `eeprom_write_timer` and `sound_idle_timer`, ran a frame
ahead in gauntpy for the whole game: the ROM's RAM clear leaves both at 0, so its first pass reloads them (0x43204,
0x42D96), where gauntpy booted them already loaded. They now boot at 0 and match. The harness's level warp also
mirrors the EEPROM check that `maze_checknum` forces past maze 101 onto the ROM side.

`doc/` and the book had not followed S-224 to S-229. `doc/04` and `doc/05` now give the potion scan's order, the
dragon's impact sparks, the nine inventory redraws and the places that make none, what `start_attract_to_game` clears
and keeps, the exit pick a secret maze skips, the low-health latch's resets, the treasure countdown's ten-second
clears, a good potion's cure for dizziness, the free-play join's wait, the transporter cycle's first step, the stun
pulse's wrap, the reflection corners' row bound, the route tables' place in alpha RAM and the level-entry overrun.
Chapter 14 no longer says a death clears the low-health warning, and Chapter 18 describes the whole-game comparison.

### S-229 · the harness compares game RAM, and what that found

The lockstep harness compared what its checks named, so a word it did not name could drift for thousands of frames
and show only later (S-228's secret hint). It now also compares `tools/ram_map.py`: 144 fields that `state.py` ties
to a ROM address, at the width and stride that held on every frame from frame 60 of six calibration flights
(dragon, secret rooms, stalls, powers, walls, warps, deaths and initials). The rest of the annotated fields are listed
there, each with why it is left out: a different encoding (gauntpy's compass, the exit script pointer), a wrong note
(`playfield_color_latch` is 0x90401E, not 0x904020), a no-box or boot default, or not yet worked out (18 marked
unverified). `test_ram_map.py` keeps the table to real fields inside game RAM with no overlaps.

Calibrating found gauntpy changing RAM the ROM leaves alone, or changing it at another time:

* **The secret objective is set as a maze loads**, by `maze_new_level_setup` (0x438AE from 0x48156 and 0x4820A),
  not when the heroes spawn after the splash. gauntpy carried a secret room's challenge id and winner through it.
* **The random walls walk as the ROM's do** (0x5E41A-0x5E534): the frame the timer runs out does no walking; a walk
  that finds no wall before its target pulls the target back, or stops the level's random walls once at the low
  mark; and a cycle's first wall above the low mark raises it. A maze with none leaves the cursor as it was.
* **A cyclic-wall level resets its phase and timer**, through `maze_forcefield_setup` (0x52F96-0x52FA0, called only
  when the level flags say so at 0x44C32); gauntpy reset them on every level.
* **Nothing clears `exit_close_id`**: its one reference is 0x5288A's pointer load. gauntpy cleared it after an exit's
  move and on every level load. **`exit_open_id` keeps its value through a level's exit pick** too; only 0x43B9A
  clears it, where the exits stay put. **A secret maze skips the exit pick altogether** (0x43AEC branches to the
  secret-maze setup at 0x43C20), so it keeps the last level's open exit; gauntpy picked and cleared there.
* **A hero's treasure count is cleared as that hero spawns** (0x48E86), not for everyone at each load and game start.
* **The low-health latch and speech timer survive a death**, and are reset by the coin (0x48972-0x4898E in
  `player_coindrop`), not again when the hero joins.
* **The treasure countdown's delay and voice set** are cleared at ten seconds (0x4D336), not when a treasure or secret
  room is set up.
* **A transport's saved picture stays saved** after 0x50B88 restores it.

The comparison starts once the first hero is placed, since boot leaves some words at power-on values gauntpy's
defaults do not share until then (`player_it`, for one, at 0x48C08). It also caught the harness: `--settings` set the operator word on both sides but not
gauntpy's copy of the EEPROM cache (0x904B94), which the ROM's boot takes from it. The harness flights and checks
all pass with the comparison on.

### S-228 · rare paths in lockstep, and panel redraws the ROM never makes

`tools/game_run.py` (and `mame_replay.py`) take three more steering options. `--stall` brings each level's escape
timer (0x9048C6) to a few frames from 0x5208, so its walls become exits (0x5E80C); `--powers` gives the heroes
two to four permanent powers (the low byte of 0x9048E0) on each level; `--walls` warps only to the 26 mazes with a
movable wall and sends the heroes into them. Without new options, a secret-room winner on a `--secret` flight now
walks out through the ROM's own exit routine after a while, so won challenges reach the winner's name entry and the
`XXX-XXX` secret code, and a hero entering initials sometimes steps back over one with the backspace glyph.
`check_all.py --flights 20` flies all three. Between them the flights now reach the paths no flight had reached:
walls turned to exits, the low-health warning's "all your powers will be lost" roll (0x48812-0x48850),
movable-wall pushes in all four directions, and the backspace and dash characters (0x4A474, 0x4A4B6).

They found one fault, in four places: **gauntpy redrew the inventory panel where the ROM does not**. The ROM
calls `player_inv_update` (0x45ACA) from nine places, and gauntpy's port added four more: at an exit (0x52D88
only clears reflect and transport), when invisibility, repulsiveness or invulnerability runs out (0x4A7FE-0x4A890
only clear the bits), and on every power-up pickup (0x517BA-0x518B0 join the shared tail at 0x51626, past the keys
arm's redraw). In ordinary play the panel was already current there, so nothing showed until a flight's powers
were poked in without a redraw; each extra redraw then drew icons the ROM's panel did not have. All four are gone,
and gauntpy's callers now match the ROM's nine.

The pilot's new random draw for the secret-room wait shifted every flight's stream, so all twenty flew new courses,
and three more faults turned up. **A new game forgets the last game's secret hint**: `start_attract_to_game` clears
`secret_need_hint` at 0x44374, which gauntpy did not, so a dragon killed in one game made gauntpy show "TO ENTER
SECRET ROOM" in the next where the ROM shows a gameplay tip, and draw a different random number for it. The
harness now compares that word. **A new game keeps the treasure timer**: gauntpy zeroed it there (0x9049E8), but
the ROM leaves a finished game's count for the next treasure room to reload. And **a reflected diagonal off a wall on
row 1 counts row 0 as open**: the down-left and down-right corners (0x53B42, 0x53BEC) bound the cell above at 0x20,
not 0, so they never read row 0's pictures, which are shot and effect records rather than maze. gauntpy read them,
and a shot bouncing in the top corridor left the wall the other way. `rom_sweeps.py reflect` now sweeps a row-1 wall
as well as a mid-maze one, 73,728 cases, and the old code got 576 of the new ones wrong.

The MAME replays of dragon and secret flights stop on timing, not on game logic. Flight 311 matched 2,714
passes, until a crowded pass on level 1 overran on MAME. A one-hero dragon flight (313) matched 1,540 passes,
to level 90's entry, where the pass after the modelled entry overran too (`frame_overflow` 8 on MAME, 4 in the
harness). A one-hero secret flight (317) matched 1,930 passes before a crowded overrun. FIDELITY.md rule 110
leaves these unmodelled, so neither the dragon nor a secret room has been reached on MAME yet.

### S-227 · the dragon and secret rooms in lockstep

`tools/game_run.py --dragon` warps only to the eighteen mazes the dragon lives in and sends the heroes after it;
`--secret` makes a hero on each level past 6 the secret-room winner, as `debug_force_secret_room` does, on both sides,
so the exit opens a challenge room. The harness now compares the four score pop-up timers (0x90493A) too.
`tools/check_all.py --flights 17` flies one of each (seeds 311 and 316), and nine other dragon and secret flights of
30,000 frames ran clean.

They found three faults. **A shot at the dragon always bursts**: 0x54162-0x5416E spawns the shot's impact sparkle
when it misses the head or finds it waking, turning or closed, and a hit that does not kill branches back to the same
spawn at 0x5422E; gauntpy spawned neither. **Paying out a secret room draws nothing**: 0x4D86E-0x4D8A0 hands the
stash back without redrawing the inventory, which gauntpy did, so its panel showed the returned keys and potions before
the ROM's did. And **a potion scans the monster band in the ROM's order**, not the whole chain from its head: 0x41532
starts at the band head the ordinary walk would use, wraps to the chain head at the end, and stops short of the
band's far marker (0x904A60). When it destroys the marker itself, which it can only do when it starts there,
0x416CA-0x416E6 hands the marker to its predecessor and 0x4170E takes that one last. Death's score pop-ups take the
first free slot, so where the band wraps the maze's top and bottom rows, two Deaths' pop-ups landed in each other's
slots. `test_a_potion_blast_matches_the_rom` runs 40 random blasts through 0x49034 under Unicorn and compares every
target and pop-up; the head-first order fails five of them. Its layouts keep the hero's record in the chain: a scan
that destroys the chain's last record spins on slot 0 for ever, which play cannot reach.

### S-226 · piloted games replayed on MAME

`tools/mame_replay.py` flies a lockstep flight, then has MAME boot normally and take the harness ROM's RAM while
its main loop waits for VBLANK, leaving it its own stack, OS words and sound handshake. Each pass's input goes in
through a read tap on the stick ports, keyed to the loop counter, and a warp's or score poke's RAM changes go in
after the same pass. Each pass is sampled exactly where it ends, at its write of `frame_overflow`, and compared with
the harness: the records, the seed and the overflow word. `--dump N` diffs all game RAM after a pass, and
`--timing` lists every pass whose overflow differs.

Three flights matched MAME pass for pass, through level loads, warps to level 305, deaths and initials, until a frame
outlasted a field. Level setup is modelled; **the pass that enters a level overran every time too** (level 1's first
hero, and each later level once its splash ends), and `_mark_level_entry_overrun` now models it, so overflow words
and the generators they throttle match through those. What stops a replay now is a crowded frame: on level 305 a
pass ran a third more ROM code than its neighbours, overran, and kept the generators still where gauntpy spawned.
FIDELITY.md rule 110 accepts that, as it does the colour pulses VBLANK advances per field, not per pass. One lead is
open: `ptr_maze_data` (0x904B88) holds 0x3E4B7 in the harness and 0x384B7 on MAME, the same offset in another
Slapstic bank, and is read by the secret-room hint (0x4C086). No difference has followed from it yet.

Modelling the entry overrun sent two standard flights down new paths, and they found two more faults. A good potion
cures dizziness at 0x516E0, before the inventory check, which gauntpy never did. And the transporter routes
(0x905C54/0x905D54) live in alpha rows 24-27's off-screen columns, so every alpha clear that reaches them, from
`maze_show` (0x4526A) to the clear when a game ends, empties them. gauntpy mirrored the route grid there but not
these, kept a level's routes into the next, and sent a thief through a transporter the ROM had forgotten.
`alpha_memory` now mirrors them too, and the harness compares them.

### S-225 · operator settings and free play

`tools/game_run.py` takes `--settings` and `--pricing`, and `tools/check_all.py --flights 15` flies difficulty 0 and
7, the lowest and highest health per coin, reduced text with speech off, four coins to start, music and the secret
name entry off, and free play.

**The debounce boots at 0.** One_time_init's RAM clear leaves `debounce_shift_magic` and `debounce_shift_fire`
(0x905F58/0x905F60) at 0, and the press edge is 0x1C, so a button held since power-up is no press until it is let
go. gauntpy booted them at 0xFFFF, so in free play a Magic held from the first frame started a game the ROM ignored.
The harness compares both words now.

**A free-play join can wait for the next level.** `player_join_finalize` (0x48AC2-0x48AEE) gives status 1 only on
level 1 or once the splash delay has run out, and only outside a secret room; otherwise the hero waits with status
2. gauntpy always gave 1.

**A budget for the checks.** Running every tool at once, each with a pool the size of the machine, kept well over
a hundred processes busy and overheated a laptop. `tools/jobs.py` now sets one budget, `GAUNTPY_JOBS`, a quarter of
the logical CPUs unless set. The suite's xdist workers (through `pytest_xdist_auto_num_workers` in `conftest.py`),
each tool's own pool and `tools/check_all.py`'s total all stay inside it, and the runner hands its heavy tools a share
in turn rather than starting everything together.

### S-224 · colour RAM, and checks that take minutes rather than half an hour

`tools/game_run.py` now compares all four colour RAM banks each frame, and three faults came out at once.
VBLANK reads the frame counter before the loop body advances it (0x42A86), but `tick` advanced it first, so the IT
label flash and the logo gradient ran a frame early. Boot leaves the transporter cycle's direction at 0, so its
first step only sets it (0x4055E), where gauntpy started at 1 and ran a step ahead for the whole game. And the
stun and trap pulses are word arithmetic with unsigned compares (0x403DE-0x40446): after a palette load leaves a
colour at 0, the ROM wraps to 0xEEF0, where gauntpy clamped. The transporter cycle words are compared too.

**Faster checks, with every case still run.** The suite runs on every core through pytest-xdist (about 20 s, from
70). `RomMachine.load_state` copies the record tables in five writes instead of 5,120, and
`RomMachine.write_words` does the same for the tools. `test_shared_rom_routines.py` no longer starts a Python
process per test, since `conftest.py` already keeps Unicorn's start-up probe from faulthandler; that now covers
`emu_start` too, which grows the same buffer. The slow tools share their cases between processes:
`level_load_check` (54 s, from about 10 minutes), the reflect sweep (18 s, from 7 minutes), the shots sweep,
`thief_walk`, `secret_check` and `name_entry_check`, each giving the same results. `tools/check_all.py` runs them all
at once, with `--flights 8` for lockstep flights, in about two and a half minutes. `rom_sweeps.py` now exits 1 on
a difference. A pygame test that relied on another test having opened a display now opens its own.

### S-223 · a thief off the bottom row, GAME OVER's dwell and the generators' bonus

`tools/game_run.py --coins N --rich` lets heroes die, enter initials and play a second game, none of
which earlier flights reached, since the pilot bought more health first. Coverage of the ROM's blocks
found the gap.

**A crash.** A thief heading down from the bottom row asks the route grid about cells 0x400-0x41F.
0x5103E just reads them, and row 23 of the grid has room, but `_path_grid_offset` raised `ValueError`, which
ended the game. It now allows them.

**GAME OVER's dwell.** With no record, a hero's `player_state_timer` counts down and redraws the panel when
it goes negative (0x4ACA2-0x4ACC8). gauntpy never counted it, so a dead hero's panel kept GAME OVER rather
than going back to INSERT COIN.

**Wall damage carried between levels.** gauntpy kept a destructible wall's stage in a dictionary that nothing
cleared on a level load, so a wall in a cell damaged on an earlier level went down too soon. A later monster shot
then destroyed a wall the ROM still had. `wall_crumble` now reads the stage from playfield VRAM, as 0x5303A does,
and the dictionary and its two readers are gone.

**Traps and a second game.** With TrapsLocal, 0x5E7DA counts a matching wall before asking if it is near the
screen, so the trap's sound plays even when no wall falls. gauntpy counted only walls it removed. And a new
game's first frames ran the dev-load fallback in `main_start_thief`, resetting the thief's mode before anyone was
placed, where the ROM waits for the hand-off.

The per-hero loop also runs on the tally screen (0x4A548 takes every `game_mode >= 0`), where a hero who left with
low health still counts that word down. gauntpy returned early there.

**Doors and a move that touches nothing.** The pilot now walks to keys, doors and movable walls, and the harness
compares the fight latch. 0x4AA36 clears that latch after the whole move call when nothing was touched, so a squeeze,
which leaves early, clears it too. gauntpy tested only on its main way out.

**A neighbour's floor and an effect's first frame.** Refreshing a cell repaints the floor to its north, north-east
and east unless the picture test says wall (0x5EA44), so a random wall that is off gets floor even though its type
says wall. gauntpy tested the type, and so skipped a draw and a tile. And 0x4715E's second and third loops are one
pass, a hero's transition and then the effect of the same index, so an effect that hero 1's landing starts in channel
0 sits out the frame.

**A squeeze's direction.** 0x4FEE8 takes the corner squeeze's direction from the raw stick word (0x904920), so a
shove folded into the move's word does not steer it. gauntpy used the move's word, and squeezed through a wall the
hero was only being shoved towards.

**A record gauntpy deleted and the ROM kept.** `main_move_players` cleared any untyped picture with no position or
depth link, as a remnant only Python could produce. The ROM holds such a thief record while it is in the middle of a
move, and deleting it split the two. The cleanup is gone, and flights show nothing else depended on it.

**The generators' bonus.** The probability is a byte add to a sign-extended word, compared unsigned against
the level cap (0x40F7E-0x40F90). A negative bonus therefore gives the level's maximum, or a negative word on
level 1 that never spawns, and gauntpy read it as a low or zero probability, which also skipped the ROM's
draw. `doc/08_known_issues.md` has the quirk.

**A second game's first picture.** `player_start_inner` drew the hero through the action tables, so a fight
latch left over from the last game gave the first frame a fight picture. 0x48DF6 places the idle picture, and
the fight table waits for the next move.

The harness tells the ROM about `frame_overflow`, since a level setup overruns its frame on the real machine
and one pass of the loop never does. It also now compares the character, the state timer and the spawn bonus.
Measured before the last few flights, these were still unrun in flight: `maze_convert_walls_to_exits`, the
branch at 0x48812 in `player_lowhealth`, and parts of `name_entry_draw_large_char`.

### S-222 · the whole game in lockstep with the ROM

`tools/game_run.py` boots the ROM under Unicorn and gauntpy side by side from a cold start, gives both
the same coins and sticks, and compares every record, hero word, thief word, level word, the route grid and
each sound request after every frame. `Pilot` walks up to four heroes to exits, items and monsters, and
`--warp` sends each exit to a random deep level. `tests/test_game_run.py` keeps a short flight. No flight has
reached a secret room, so `tools/secret_check.py` remains that room's comparison.

Everything below was a difference it found, and each fix is the ROM's behaviour.

**Moving.** The tile is offered inside the move, from the words before it, and only when the hero moved
(0x424EC), and so before the forcefield charge. `_wall_collision_response` reads the separations the probe
stored, including stale ones at the top and bottom gates, and the movable-wall arm asks which side the last
ray march's hit lies on, with the ROM's borrow across the column seam in its row test. A hero's record gives
a nudge no pass. A fight direction is cleared on the early return, and a fight anywhere in the call marks
`player_fight_contact` (0x904A0E). The dragon's proximity test runs only when the record migrated. Squeezes
and shoves tell the thief of a change of cell, not of a refused step.

**Transport.** The thief hears of a jump before the hero's record moves. An exit landed on keeps its record,
and the dissolve wears the picture saved at the sparkle's start (0x52CDE, 0x52D5C).

**Hero bookkeeping.** The death spin steps the real facing word (0x4A67C), which the Super Sorcerer's placement
reads later. Reset, join and death leave the fight, shoot and animation words alone. Hurt timers count down on
the pass that negates them. The exit tile and a power-up pickup clear the escape clock (0x5142A, 0x5198C).
Poison does not mark the health dirty. The per-hero sprite update, the shooting gate, the forcefield dialog and
the shot counter clear (0x536B6) moved to where the ROM has them.

**Monsters.** The acid's walking animation is the real table at 0x593B6. `_find_target_player` asks for a slot
word, and asks IT for nothing more. A Sorcerer's contact clears its attack bit. `tile_occupancy_test` does not
wrap. The Super Sorcerer's crowding test does not exempt its own record, and its target goes by slot. Fight
rewards and prizes from Death use state 6.

**Shots and potions.** The supershot read runs off its table (`doc/08_known_issues.md`). IT's phase-out folds the
ROM's compass. A potion scores before its matrix runs and clears the score flag after the scan, and the tier
table is complete, with the byte subtract the ROM uses. The speech table's third row was off by one, so record 18
does speak.

**Two reads of memory nothing wrote for them.** A tagged top-row shot hit has no record, but 0x40A44 reads its type
from RAM past the table all the same, so a separation word that happens to read as 0x3C sends it through the
dragon's hitbox, which clears the escape and idle clocks (0x54B68) and can tag the hit. `_dragon_hitbox_retry`
models the three words that can do so. With no hero in sight, `monster_find_and_shoot` still aims from locals
nothing wrote (0x417AA). They hold what the last call at that stack depth left, and four different leftovers have
been seen. gauntpy always uses the commonest, and the harness pins the ROM's locals to the same value, so
**this is the one place the port is knowingly approximate.** It needs every hero invisible or gone, and it changes
which way a monster faces.

**Level flow.** `main_start_game` is the level's hand-off (`_level_handoff`): the tally's clock and its sound run
there, and `_status8_complete` no longer commits the level. An escaping thief's loot carries over from where the ROM
does it (`carry_thief_loot_over`). The attract loop tests its timer with `<`, each block excludes its own screen,
and `clear_attract_display_memory` clears only the chain heads and record 0. A cyclic wall's V word and draw order,
the wall refresh's literal test (0x5EA2E) and the dragon head's clear on load also follow the ROM.

**Host.** `demo_skip_stick` lets a one-player keyboard walk the demo hero past the demo. It lives in the host layer
and changes nothing on the game side.

**Harness facts worth keeping.** The ROM's EEPROM refresh, coin overflow and sound board replies must be answered
(`Lockstep`). The Slapstic's alternate select is triggered by the 68000's prefetch of the word after 0x56E54, so
`rom_exec` hooks it. A hero's record has type 0 on the ROM's side and 0x0F in gauntpy, so `thief_walk` writes 0 back
after `load_depth_chain`. `Lockstep.close()` hands back `sound_play`, which it otherwise leaves wrapped.

### S-221 · the info panel, the start arms, name entry, the tally's teardown and the attract screens

Every part of the game below ran on the ROM and in gauntpy from the same RAM, and these differed.
`tools/level_load_check.py`, `tools/name_entry_check.py` and `tools/rom_sweeps.py` now keep the
comparisons, and `tests/test_level_load_rom.py` a sample. The harness now loads the depth chain's
bookmarks, as a placement otherwise appends to the chain.

**The info panel (`setup_infopanel`, 0x452D0).** It has no arm for a player who has not joined: the
name, labels, score, health and inventory are always drawn, as attract's four panels show. The
`1 COIN = n HEALTH` lines at the bottom (0x4539A-0x4546A) were never drawn. The power icons start at
column 30, since 0x45B8C steps past column 29, so gauntpy's overwrote the last of a hero's name. A
rebuild erases the IT label, which only 0x45866 draws. `maze_hide` is its callers' (five sites), and
the level transition has no alpha clear at all, so the rows between the blocks stay opaque.

**A Magic press (`main_start_game`, 0x484A8-0x486E2).** gauntpy had one arm; the ROM has these:

- A continue after game over (0x484D4) reloads the level, so the monsters come back, with a new
  mirror draw and floor, then joins, runs the spawn bonus and pickups(0). Free play from the game
  state (0x485FE) does the same with pickups(1).
- A paid new game (0x4867E) only joins. `start_attract_to_game` runs the start screen and level
  setup, with no pickups, spawn bonus or thief, and gauntpy had added all three and skipped the
  screen's draws. The same routine draws the select screen's corners (0x442F6-0x4432A).
- A press needs the coins to start (0x4841A-0x484A4). A join in a secret room only finalizes, and
  one while the splash is up finalizes too. `_cancel_solo_only_trick` belongs to the next-level arm
  (0x48294), not to joining.

**High scores.** The large initials go two rows under the prompt, not on it, and `#5` has a leading
space (0x4A398, 0x4A418). The initials start from what that slot last typed; only boot sets `AAA`
(0x49CEE). A ranked hero caps `games_played_counter` at 0x708 (0x49DAC), which delays S-204's reset.
A score above 24 bits does not rank (0x3FAC).

**The tally's teardown (0x4D692-0x4D8C4).** S-215 called this the exit path's. It is the tally's: a
hero still on the level or in the exit loses their sprites and becomes status 2, every hero's slot
word and the active count clear, and `remove_dying_player_sprites` (0x489B8) is ported. gauntpy's
survivor list leaves out status 8, so a hero mid-exit when a bonus room's clock ran out was lost.
A secret room's winner is only moved on from status 1 or 8, where gauntpy revived a removed one,
and with no winner the arm writes no text.

**At an exit (0x52B40).** The trick 5/6 test is signed (`bgt` at 0x52BCA), and a hero who has joined
holds 0xFF, so gauntpy credited a hero who had done nothing. The winner is `current_player` (0x52C46,
0x4A60A), not always the hero leaving: a moving exit lands on someone else.

**Redraws and screens.** Floors treat row zero as joined by number (0x5EA6A), so bottom-row floors
redrawn in play lost their shadow, and all shadows stop under `level_flags_2` bit 7 (0x5E96C). The
legend's headings are two-row capitals and DRAGON is on row 15. The high-score page has no opaque
boxes: the ROM leaves those cells 0 and the maze shows through. The demo's `mazenum_current` stays 0,
since 0x449FC selects its maze by bank alone.

Now compared and found the same: `tport_route_connect` and its if-empty form (4,000 cases),
`shot_reflect_calc` (36,864), `resolve_shot_hit` across every object type (1,488), `player_exit_sequence`
(1,500), `maze_convert_walls_to_exits`, the colours `init_display` loads (39 mazes), and the speech
after `thief_setup`. Not compared: the title's depth chain, where the ROM keeps the II group apart;
its records and alpha match. `eeprom_load_config`, the monster and shot branches the demo does not
reach, and `main_move_players`'s arms have still only run in the demo comparisons.

### S-220 · level loads, the level-end tally and a coin during name entry

`tools/level_load_check.py` runs the ROM's own level load under Unicorn, with a port of MAME's
Slapstic 106 in front of the real maze data, and compares every record, the seed, the flags, the
setup tables and all 4,096 playfield words: every maze at six levels and four seeds, then the
start screen first, then the party, pickups and thief. The demo compares records only, so none of
this was visible to it, and a final seed that matches says nothing about who got which draw. All
sweeps now match. What they found:

- The start cell's draw came before the floors and walls (0x43964, after `maze_setupnew`), so
  every cell had the art of the one before it, on every level.
- The header's mirror draw came after the splash's draws (0x4521C before 0x45222), so a level's
  mirroring differed from the arcade's for the same seed, on every level. The splash's notices
  also read the flags before this level's were loaded, so they described the previous level.
- The level-6 countdown draw came before the mirror draw (0x438F2 follows both).
- Maze 52 has 201 exits. `maze_pick_one_exit` used the 32-entry exit table where the ROM walks the
  records, so it drew from the wrong range and 169 exits that should be decoys were real.
- A destructible wall on patterns 6 and 11 holds 0x8003 through floor and wall drawing (0x4603A,
  0x5E868), so nothing draws as joined to it. The audit had called `maze_special_floor` obviated.
- A vertical run writes upward over cells already decoded. Food it covers still spent its picture
  draw (0x46154, mazes 7 and 65), so objects are now placed in the decoder's write order.
- `pf_replace` to floor redraws only a marker. A sprite loses its record and updates the doors, and
  an empty cell is untouched (0x5F362-0x5F376). gauntpy redrew all three, spending draws.
- The same mistake was in a movable wall's dissolve (0x4B484-0x4B490), which spent floor draws in
  play, and in a secret room's replacements (0x43CDA, 0x43D08).
- A dragon has no head pose until it wakes: its record holds 0xA740 and the head words stay zero.

The level-end tally (`0x4D516-0x4D5AA`) had three differences. `_treasure_shares` paid "unattributed"
treasure to the first exiter, which a hero's rejoin (0x48E86) could produce, so it and
`level_treasures`, which nothing else read, are gone. `mulu.w` at 0x4D58E keeps only the low 16 bits
of 100 x players x coins, so four heroes wrap from 164 coins each. And coins have no floor of one,
and the redraw bit is set even for a bonus of zero.

A coin for a hero entering initials ends the entry and runs the continue prompt before the join
(0x42CC2-0x42CDE); `coincheck` had no such arm, though S-215 took the call-graph edge as read.

Tests: `tests/test_level_load_rom.py`, `tests/test_rom_tally_and_coins.py`.

### S-219 · the dragon's fireballs in flight, and the secret winner's editor

The dragon comparison now runs `main_handle_shots` (0x474F6) too, so its fireballs fly, hit the
hero and expire on both sides; all 48 runs still match. The only difference was that gauntpy reset
a freed channel's direction word to 8, where the ROM's channel clear leaves 0x9049C4 alone.

`tools/secret_check.py` now also runs `secret_code_build` (0x54BE0) on 3,000 random names and
contest fields, and drives `secret_getname` (0x54EC6) and `secret_name_entry_update` (0x54FE8)
frame by frame with the same inputs, through stepping, commits, a backspace, the timeout and the
code page. The code already matched. The editor did not:

- Its velocity is updated in unsigned arithmetic (0x5502A-0x55078). Up or right builds speed, and a
  negative velocity jumps to the cap. Down or left alternates 0 and -1, so stepping backwards
  never speeds up. gauntpy treated both directions alike.
- It redraws only what changes, through `name_entry_draw_char` (0x554B6): the cursor cell in
  `0xB000 + player<<10`, and on a commit the committed cell in the player's text palette before
  the new cursor cell. That routine leaves a space as the raw 0x20 glyph outside the
  0xD000-0xDC00 palettes and shows a backspace as 0x3B. gauntpy redrew every cell each frame from
  the cursor position, in the wrong palette after a commit.
- On completion it writes the code over the name in the shared buffer at 0x904AA4, blanks the
  name row and the row two below, and draws the three contest lines in palette 0x8000.

`tests/test_level_setup_rom.py` covers both, and undoing any of these fixes fails it.

### S-215 · routines no comparison had reached

Comparing the ROM's call graph with Python's through the crosswalk found S-206 to S-212. Of 270
mapped game routines, 62 had never run in a ROM comparison; the thief (S-216), the dragon
(S-217), the forcefield setup, secret rooms and attract boxes (S-218), the fireballs and the
secret winner's editor (S-219) and a reflection sweep have reached the groups that matter, and
every call-graph mismatch has been read.

Those not fixed are not differences. Maze decoding comes from gex; `pf_floor_draw_xy` and its
wrappers are rendering internals; `init_display` and the high-score table's maze are screens; the
level-end tally's record teardown is done on the exit path; and `main_start_game`'s joins use
`player_start_inner` and `player_join_finalize` exactly as `player_join` would.
`shot_reflect_calc` (0x53818) matches the ROM in all 5,760 swept cases with a direction of 0-7;
only direction 8, which a live shot never carries, differs, through gauntpy's `_live_direction`
fallback. `_update_forcefield_color` was never a mismatch: 0x904006 is one word the OS calls
`pf_vscroll_hi` and the game uses as `frame_counter`.

A routine that has run in a comparison may still have branches no comparison has reached.

### S-218 · forcefield beams, the secret-room verdict and boxes left over from attract

`tools/forcefield_check.py` intercepts level setup on every maze and runs the ROM's
`forcefield_segments_setup` (0x53398) and `maze_forcefield_setup` (0x52F26) on the same state;
`tools/secret_check.py` sweeps the secret-room bookkeeping and the name-entry ring. All match now.
The thief walk gained two scenarios, a transporter trip on the trail and a hero blocking the
getaway, and all 1,230 runs match. What changed:

- A horizontal forcefield beam wraps within its row whatever the level's wrap flags
  (0x53436-0x5344A), and a vertical one never wraps. gauntpy did both only on wrapping levels, so
  maze 64 lost a beam. Only a wall or exit marker picture ends a scan; gauntpy also stopped at a
  list of object types. The hubs now carry the ROM's direction bits in their state words, and the
  floor renderer reads them as `pf_floor_update` does instead of rebuilding them.
- `secret_check_winner` (0x4D1A4) compares the progress byte signed, reads it with no winner
  check (no winner reads the byte before the table), and passes the unconditional challenges
  whoever holds it. gauntpy compared unsigned and refused when there was no winner.
- Starting a game from attract (0x44220-0x44232) and changing attract screen (0x44438-0x44448)
  retire any open message box at once. gauntpy left it, so a game started over a demo tip held
  its gameplay band still until the tip's timer ran out.
- The walker had started thieves with mode 0, where a real scheduled thief pursues
  (`thief_timer_set`, 0x4E4D8). With pursuit set the transporter route is followed as the ROM
  follows it; the earlier scenarios still match.

`name_entry_step_char` (0x55440) and `secret_check` (0x486FE) already matched. Tests:
`tests/test_level_setup_rom.py`, and the new thief scenarios in `tools/thief_walk.py`.

### S-217 · the dragon's transitions, path index and death were not the ROM's

`tools/dragon_walk.py` runs a dragon in the four dragon mazes at level 13 (dragons are only placed
from level 12, 0x45E6A), frame by frame in gauntpy and the ROM: a hero wakes it, walks around it or
out of its box, and in one scenario shoots it to death. All 48 runs match on every dragon word, its
segment records, its fireball channels, its loot and the RNG seed. Getting there found these:

- The wake, the return to sleep and the turn change the head's picture (0x5D508, 0x5D568); gauntpy
  never did, as the crosswalk note on `_advance_wake_or_turn` had warned. The wake's end clears
  the whole state word (0x5451E), not just bit 0.
- A sleeping dragon does not count down its fire cooldown (0x54472-0x5447E).
- The path byte is read with a signed index into one flat table (0x53D3C). gauntpy wrapped the
  counter with `& 0x7F`, so on the frame a turn starts, when the counter is negative, its flame
  lock tested a different pose from the ROM's.
- Death clears only the first segment id (0x5440A). gauntpy cleared all four, the head words and
  the state; nothing reads them afterwards, but they are now as the ROM leaves them.
- Placing a managed low slot writes its link and state words whole (0x5E052-0x5E056), so a
  projectile or effect there has no type or state bits. gauntpy kept the bits already there,
  which in slots 1-29 are the row-zero fill's wall type. The demo comparison checks only the low
  link bits of those slots, so it could not see this.

`tests/test_dragon_walk.py` runs a sample of the walks and compares a sleeping dragon's cooldown
directly. Undoing any of these fixes fails it.

### S-216 · the thief's movement was not the ROM's

`tools/thief_walk.py` runs a thief through real levels frame by frame in gauntpy and in the ROM:
a hero leaves a trail, the thief arrives, follows it, steals and runs back, with a ghost on the
route, an arrow aimed at it, or a hero still walking. All 816 runs across ten mazes now match on
every thief word, its record, the route grid, the victim and the RNG seed. Getting there found
these:

- `thief_move_engine` (0x4EE7A) was a reconstruction, and it added one to its result when
  the thief was blocked, where the ROM adds one when it got somewhere. It is now a direct port: right
  or left, then down or up, each probed through 0x4EE0A, with the ROM's wall-corner nudges, its
  uneven undo (a blocked right or up step keeps one pixel) and the even-pixel rounding of
  `andi #$FF3F`. A hero is found by palette nibble and its theft tried as the probe reaches it.
- `thief_handle_tile_collision` (0x4F742) returns -1 to let a step stand and 0 to block it.
  gauntpy blocked on pickups it had just eaten and walked through objects the ROM blocks on.
- On reaching its next route cell the thief first walks to the cell's centre, each axis clamped
  to the distance left (0x4EA4A-0x4EB66). gauntpy took the next route step at once, and checked
  the getaway before the dodge.
- After a theft the thief keeps running for 0x1C frames before it stops to jump (0x4E916);
  gauntpy stood still for the whole jump.
- The dodge check is skipped while 0x904060 is negative (0x4E9AC). gauntpy started that latch at
  -1 and reset it every level, which with the ROM's gate would mean a thief that never dodges.
  Nothing in the game resets it, and a cold-booted cabinet in MAME holds zero there.
- `thief_test_move_tile` (0x4E7FC) gave up when the route direction was 8, as it is just after a
  dodge begins. The ROM carries on, and squeezes the thief through if that cell is the victim's.
  Its hero test was also off by one (nibble 0xC or more, 0x4FFC6).
- A shot's direction is read as it is (0x4FD44); the fallback that rebuilt it from the shot's
  velocity was gauntpy's own.
- `thief_exit` (0x4E122) also parks `thief_enter_time` when the thief is already escaping.

Thirteen thief tests had encoded the old behaviour. Each was run through the ROM on the same
state: most fixtures lacked the hero palette nibble or stood off the cell anchor, and the ROM
decided every expectation. One test placed the thief and its victim in the same record slot,
which a real maze cannot do, and is gone; `tests/test_thief_walk.py` runs a sample of the walks
instead.

### S-206 · an IT change never announced the new holder

`player_it_label_set` (0x45866) plays the hero's name from table 0x596F6 and then 0xD4 if nobody held
IT, or 0xD3 if someone did (0x458E0, 0x458FE). It does nothing if that hero already holds IT, and both
tests read the old holder, so the announcement has to come before `player_it` changes. gauntpy
played only 0x35. Tagging the IT monster and passing IT to another hero now both match the ROM's
sound order.

### S-207 · the thief's three message boxes never appeared

`thief_steal_from_player` shows "KILL THIEF TO RECOVER STOLEN ITEM" (0x4E40A, with its speech) or
"KILL MUGGER TO RECOVER FOOD" (0x4E274). A thief leaving with loot at its start cell shows "FIND
STOLEN ITEM ON NEXT LEVEL" (0x4EBFA-0x4EC0A): a thief unless it carries nothing, a mugger only
with food and a victim still in the maze. gauntpy had the text but nothing called it.

### S-208 · a power-up showed no message box

0x4C7BC-0x4C98E retires any open box and draws "ELF NOW HAS / EXTRA ARMOR", 22 cells wide, in the
unshifted player palette. A comment had left this to "WP-14", which never did it. Players will notice this one: its
`dialog_timer` freezes the gameplay band for 150 frames, or 120 with Reduced Text, like every box.
Every item, character and text setting matches the ROM cell for cell, including retiring an open
box and the once-only powers that show nothing the second time.

### S-209 · the thief did not flee when its victim left through an exit

0x52C50-0x52C58 calls `thief_exit`, which turns an arrived thief back toward its start, or cancels one
still waiting to arrive. gauntpy called it only on theft and on death.

### S-210 · a moving exit landing on the thief deleted only its record

0x52976-0x5297E runs `thief_remove_and_drop_loot(-1, 0)`. gauntpy unlinked the record and left
`thief_current_pos` and the loot behind.

### S-211 · a mid-level join skipped the screen and occupancy tests

0x48C62 and 0x48C76 require a candidate cell to be on screen and to pass `tile_occupancy_test`, which goes by
pixel distance to the eight neighbours. gauntpy required only an empty record. On static real levels that
changed the cell rarely (1 of 450), but a monster nearby or a hero at the screen edge is where it matters. All
real-level cases now match the ROM, and the join also tries each hero's neighbours exactly as the ROM does,
including its own record if it has one.

### S-212 · thief arrival used a tile-type test and could retarget

0x4DEFA calls `tile_occupancy_test`; gauntpy used the thief's route table, so a monster just across a cell boundary
did not delay arrival. 0x4DEB8 also never chooses a new victim, because `thief_exit` cancels a thief
whose victim has gone (S-209), so the fallback in `_thief_deploy` is gone. The arrival also resets
`thief_tport_timer` (0x4DFA2), and starts its sparkle before computing its path, as the ROM does.

### S-213 · a corner squeeze could land where another hero was arriving

0x500F0-0x50134 refuses a cell that is any hero's in-flight destination. gauntpy had no such test.

The other lead here, `test_transport_skips_an_item_instead_of_collecting_it`, was the harness. 0x4FEE8
reads the stick from 0x904920, not from its argument, and `rom_exec.player_try_move` left that word
empty. With it loaded, the ROM and gauntpy agree, and the `rom_xcheck` plugin reports 243 of 252
calls identical. Of the other nine, seven are tests whose RNG stub the harness cannot load, and two
place a hero in a slot that does not match its position, which the ROM re-files.

### S-214 · message boxes were one column right and two cells too wide

0x4C5E6 draws each line at the box column, and 0x4CCD8-0x4CD10 erases exactly width by height. gauntpy drew at
column + 1 and filled and erased width + 2, on every first-encounter and demo box. The number in "PLAYER LOSES nn
HEALTH" is also drawn in the unshifted palette (0x4C63C-0x4C67A), and 0x4CB7E-0x4CBBA places a
transporting hero's box from its destination. The alpha cells now match the ROM throughout.

### S-205 · trap tiles, the transporter's landing and most of a harness

`tests/test_rom_execution.py` now compares trap and stun tiles in real levels, and full
transports, with the ROM. Most of the differences S-205 first recorded (46 of 186 trigger cases) were the
harness: it did not load the wall and floor patterns, the other level flags, the level number,
`pf_hscroll` or the pad count. With those loaded, three real differences remained, and all 186 now match on seed and records.

A destructible wall on a shrub pattern draws no art variant, but 0x5ED46 rolls one before 0x5ED70
tests the type, so the ROM spends a draw that gauntpy did not. And `mob_place_tile` removes the
record (0x5F36C) before redrawing adjacent doors (0x5F376); gauntpy did it the other way round,
so doors beside a removed wall or trigger kept their old picture.

The third was the transporter, and players would notice it. gauntpy landed a hero on the first
clear cell, except when a direction was held. The ROM ignores the cell `player_tport` chose:
`tport_player_move` searches the destination pad's neighbours from the stick direction, or
from `getrandom(8)` with the stick centred, and if nothing is usable the hero stays put
(0x50A82). It also tests that a candidate is on screen, which gauntpy skipped for corner
transports, and has no `route_state` guard on replacing a corner's wall with floor. All 149 pad, approach
and stick cases across the real mazes match on position and seed, and the shipped demo's teleport still
matches MAME.

The cell `player_tport` stores is ported too, though only the camera sees it for a pad transport.
Its docstring called the choice unreproducible, because 0x50578 reads A1 and A4 without
loading them. They are not random: on the only call path they held 0x905F80 (from the sparkle's
depth insert) and 0x903000 (from `player_try_move`) in all 149 cases. The choice is now
exact, and depends only on the camera.

The transporter "kept on a landed hero" was a fixture. A real pad's marker picture ends the arrival scan
at 0x50C02 on both sides, so `rom_sweeps scan` now agrees on every type.

### S-204 · the death block's games counter resets the high scores

0x46A4C-0x46A9E counts a game when every player's health is zero. Past 2000 it sets bit 15 of
`game_settings`, clears itself and forces a save. doc/05 listed no game code reading that bit, but
`highscore_table_init` does (0x49BEE): at the next boot it blanks each ladder's top entry, so all
ten refill from the factory list, and clears the bit (0x49CC0). So a cabinet's high scores return to factory
every 2000 games. gauntpy now has `games_played_counter`, keeps it in the EEPROM image and does
all of this. The factory word 0xE090 carries the bit, so a first boot ends with 0x6090.

Older save files hold bit 15 with real scores, because nothing used to clear it, and reading
one literally would wipe them. A file without `games_played` has the bit dropped on read.

The rest is deliberately not modelled (FIDELITY.md rule 111): the OS session histogram, the OS coin bytes
and the boot check at 0x430B0. Nothing in the game reads the first, and gauntpy has neither partial
credits nor a second settings word for the others to act on.

### S-201 · hand contact left out the timers, the dragon and the toucher

The two leads from the walk sweep were both fixtures. A hero who destroys a generator by hand
did not step a frame late: on a missed swing gauntpy ends the fight inside `player_try_move`, and
the ROM ends it in `main_move_players` (0x4AA12, 0x4AA36-0x4AA3E), which the sweep did not run. It
does now, and generators no longer differ. The type-0x0F neighbour was not a thief; with real loot
and a real slot the thief arm matches the ROM's record, seed and timers.

Comparing every arm of `mob_collision_test` directly, with seeds and timers, found what the
walk could not see:

- Hand contact never touched `idle_timer` or `escape_timer`. On the ROM, starting a fight, landing
  a blow and killing all clear both (0x52360, 0x5249A), and so does taking a locked treasure, so a
  long fight no longer runs down the idle doors or the escape exits.
- Taking a tile never cleared `idle_timer` or ran the dragon check. Every pickup and keyed door
  leaves through 0x51E36-0x51E6A, which does both.
- Hand blows never reached `dragon_player_proximity` (0x523E2, 0x524F2, 0x5252E, 0x5275A), so
  fighting beside a sleeping dragon could not wake it. A blow on the dragon itself now reaches it
  too (0x52864).
- Touching a super sorcerer sent it behind a random hero. 0x5FDB8 passes the toucher to 0x5FDE0;
  only its own blink draws a random start (0x4108E). The contact also sets the state word's frame
  to 7 rather than adding to it, and if there is nowhere to go it faces the toucher (0x52806).
  The "re-aim at the nearest player" fallback in `supersorc_place` was not on the ROM (0x5FF8C).
- A generator blow restamped the floor, which drew extra floor variants. The ROM leaves the
  floor alone, so these now only note the cell's new type.

The demo cannot show any of this: its timers are gated off and it has no such contact, so the
evidence is the ROM executed under Unicorn. The harness also now loads the transport phase,
fight latch and all of `level_flags_4`, whose absence had caused false differences of its own.

### S-202 · once-per-cell gate on the occupied-cell tail did nothing

`resolve_entered_cell` skipped a cell equal to last frame's
`player_tile_or_tport_dest`; the ROM has no such test (0x424E6 compares the entered cell with
the hero's slot and 0x424EC goes straight to the occupied check). Walking a hero into every
object type in four directions, with and without keys, gave identical results with the gate
disabled, and its interaction counts already matched the ROM's (a keyless door: 17 calls in 24
steps on both). A refused step rolls the hero back, so the entered cell never equalled last
frame's. The gate is gone.

### S-200 · the death block ran before the monsters, and lacked four of its writes

Poking the demo Elf's health to zero at iteration 1500 gave the same run in MAME and
gauntpy until 1609, the first frame after a dialog releases the gameplay band, where two acid
blobs stepped on the arcade and stood still in gauntpy. The ROM's death block is in
`main_health_countdown` (0x467E0), after `main_move_monsters`, so the monsters still see the
hero on the frame it dies. gauntpy ran it at the top of the hero's turn in `main_move_players`.
It is now `_player_dies`, called from the same place as on the ROM, and the `death` run matches
MAME through the end of its capture at 2208. A hero killed by a monster now also dies on that
frame, rather than the next one after shots and the player loop had run.

Reading the block against the ROM found what gauntpy's copy had left out:

- After any death, each survivor's `player_bonusmult` is capped (0x46C04-0x46C52): at or above
  twice the active count it becomes that figure, or 1 with one hero left.
- Once nobody is left, `secret_player` is cleared (0x469E0) and the maze rotation's resume
  position is recorded (0x469E8-0x46A16). doc/06 §3.3 already described this, but
  `maze_number` was never written in play, so a new game resumed wherever the EEPROM had it.
- `attract_timer` is reloaded on every death rather than only the last (0x46B4E). `main_attract`
  ignores it while anyone plays and the continue prompt has its own gates, so this has no
  visible effect.

The whole block now runs under Unicorn against the same inputs; it stopped short before because a
coinless fixture faulted at 0x40632. That comparison caught a mistake in the first version of
the bonus cap. Still not modelled: the OS coin bytes (0x469A0-0x469B6), the session
histogram (0x46AB8) and the completed-games statistic (0x46A4C-0x46A9E); see S-204.

### S-203 · turning from a hand fight and the impact effect's depth key

Poking the demo's generators into lobbers (`tools/demo_compare.py`, mode `lobbers`) gave the
first hand fights in any capture, and two differences. Both are fixed, and that run now
matches MAME for all 7200 iterations, including 4421 live lobber samples.

Turning from a fight ended it on the arcade but not in gauntpy. 0x4A9A4-0x4A9BC clears the
latch when `(fighting_dir - direction) & 7 >= 3`, which is any turn of more than one step
from the facing the fight began with. That frame's move call can then start a new fight with
the animation counter at 0. At iteration 5496 the demo stream turned the Elf, and gauntpy
carried on at count 19 and landed a blow at 5500 that the arcade did not.

The impact effect took the wrong depth key when a shot slot was its target, as when a rock
lands. 0x47F12 branches past the `LSR.W #7,D4` at 0x47F36, so the column at 0x47F5E comes from
the raw H word rather than pixels: a rock at H 0x8C81 gets key 776 where the real cell is 786.
gauntpy computed the real cell, so a passing rock sorted before the effect instead of after it.
This changes draw order only. The ROM also leaves a column-zero target's key as the target
itself, which gauntpy now does too.

`demo_compare` now checks every slot's links rather than only the shot slots, which found
one more. A finished exit animation is released by `mob_depth_remove` (0x4A6C0), which leaves
its picture and position in RAM, and gauntpy zeroed them. It is out of the chain either way,
so it is never drawn. The shipped demo and the `families` and `lobbers` pokes now show no
link differences in about 1.2 million samples each.

### S-199 · monster_create_shot kept the animation frame

0x49114-0x4913E rebuilds the shooter's state word as
`(state & 0x3FF) + (direction << 10)`, which zeroes the frame field; gauntpy only set the
direction, so a shooter firing mid-cycle wound up from the wrong frame. In the demo with
its ghosts and grunts poked into other families, slot 850's picture differed at iteration
5315 (gauntpy frame 6, arcade 0). That run now matches MAME for all 7200 iterations: 3598
live demon and 309 live sorcerer samples, every picture, and 631 shot-slot link samples.
It produces no lobbers, so `tools/demo_compare.py` has a `lobbers` mode as well, which
found S-203. The poke tooling moved from scratch files to `tools/`, and comparison now
includes hero pictures; leaving them out had hidden S-203's first symptom.


### S-198 · player_tile_interact had acid and IT arms the ROM lacks

The ROM dispatches only type 1, 0x0A-0x11 and 0x2E-0x3E (0x511DC-0x51226); acid (0x19)
and IT (0x1B) go to the unhandled exit at 0x51E60. gauntpy's "acid puddle" arm armed
0x905F40 for 180 frames and its "IT tile" arm played a sound, and both reported the tile
handled. Both are gone. 0x905F40 was also misnamed: its only arming write is the
POWER_INVULN pickup (0x5189E), and it blocks contact, shot, forcefield and stun-floor harm,
so walking into an acid blob gave about three seconds of invulnerability. It is now
`invuln_timer`, with `PlayerPower.INVULN` and `ram.invuln_timer`. A landed-on acid blob or
IT is now deleted as on the ROM (0x50CFE), so the arrival scan's guard can no longer fire
with real records.

### S-195 · frame_overflow was never set

Level setup now leaves `frame_overflow` at 8, decaying 4/2/1/0 over the next four
iterations as the MAME demo capture shows. Nothing else sets it, intentionally:
which frames run late on the arcade depends on 68000 cycle counts gauntpy has no
way to know (FIDELITY.md rule 110). So crowded frames never throttle generators
or the sound queue here. That the same happens at level starts in normal play is
inferred from the demo's setup; it has not been captured.

### S-191 · monster pictures refreshed after every walked dispatch

The refresh after each dispatch is gone, and pictures are written only at the
ROM's sites, each with its own bank (doc/04 §3.3). `monster_update_anim_tile`
is now just 0x414A4, the idle bank; `monster_show_moving`, `monster_show_attack`
and IT's special bank cover the other sites, and the Super Sorcerer gained its
fade bank at 0x59636. Both contact paths now join at 0x413B0 without running
the animation tail, which the occupied-destination path used to do. Against
the MAME demo capture, all 27,396 monster picture samples match (613 differed
in 55 slots). That capture shows acid, Death, IT, Super Sorcerer, ghosts and
both grunts; ordinary sorcerers, demons and lobbers were ported from the
disassembly alone.

### S-194 · projectile depth links differed from the ROM

`player_create_shot` now links the shot when it creates it, keyed with the
re-key formula (0x5378E-0x537D0), and records the hero's cell as its last wall
contact. `shot_cell` computes the ROM key on the shot's own words,
`col = ((H + 8) >> 4) & 0x1F`, `row = 31 - (((V + 8) >> 4) & 0x1F)`, instead
of going through downward screen Y, which was a row off whenever the V pixel
was 8 mod 16. Monster shots and dragon breath are placed with
`shot_create_cell`, which biases H by 12 as 0x49280 and 0x5492E do. Against
the MAME demo capture, every live sample of shot slots 1-12 now has the
arcade's next/previous links (33 of 187 differed before).

### S-187 · movement-core arms not yet ported

- **Movable walls.** The four core arms push along the move and, when that is
  blocked by anything but an exit or transporter, across it away from the
  hero; only when both fail does the axis take its wall arm (even-pixel retry
  and nudge). A pushed wall keeps its new position even when it cannot
  migrate, and carries `monster_iter_ptr` when it does. Eight push cases match
  ROM 0x41BF0 under Unicorn.
- **Shoves into occupied cells.** The occupied-cell tail (0x424EC-0x42588) is
  now `resolve_entered_cell`, run by `main_move_players` and by
  `_shove_player` for the shoved hero, which picks up a key it is shoved onto
  and is refused by a wall-like object, matching the ROM.
- **Public probes.** `mob_probe_*` return the first overlapping record
  whatever it is, wrap flank columns within the row as `andi.w #$3E` does, and
  no longer have a deferral mode. Their second ROM caller, the transporter
  landing scan, now runs where the ROM runs it: after the hero lands, in
  `tport_player_move`, from the hero's record, through a port of
  `resolve_move_tile_interaction` (0x50C7A) that removes what
  `player_tile_interact` leaves unhandled. The landing cell itself now tests
  tricks 1-3 and stops after an exit as 0x50934-0x50968 does, and the arrival
  pad is recorded at the move milestone.
- `player_in_maze`, which nothing read, is gone.

### S-196 · demo inventory row was drawn

`write_player_inventory` now skips the key/potion row in DEMO, as 0x45AD6
does, and still refreshes the power icons. A MAME capture of that row showed
it holds the status line instead, so `write_player_panel_status` now follows
setup_infopanel's chain at 0x4554E-0x457AE: ON LEVEL, GAME OVER, INSERT
COIN for any hero with no health or in the demo (unless `game_settings` bit
10 is set), ADD n COIN(S) while coins-to-start is unmet, SELECT HERO and
PRESS START, with the ROM's attributes. The demo Elf's row now matches the
capture word for word.

### S-197 · dead heroes left nothing behind, and key piles gave one key

The death block now does what 0x467E8-0x46992 does before
`player_resetcounters`: `mob_create` rewrites the hero's own slot as the
strongest ghost generator (type 0x1E, picture 0x09BD, master-table H/V
addends) at the hero's position when it carried no keys, or as a KEY record at
its cell with state = the key count (0x0AFC with size code 9 for one key;
0x1D76, size code 0x11 and H 0x200 less for several). The sparkle starts on
that record, and the hero's shot (slot 1+p) and transport animation (slot
25+p) are released. The key arm reads `state` as a pile size
(0x51504-0x515FA): below 2 one key, otherwise every key that fits; a partial
take shrinks the pile in place, turns a one-key remainder back into the single
key picture, clears a positive idle timer and returns 0. Five pickup cases and
three deaths match ROM 0x511AC and 0x466F6 executed under Unicorn. A MAME capture with
the demo Elf's health poked to zero confirms the keyless drop on the arcade: slot 201
becomes picture 0x09BD, type 0x1E, H 0x4605, V 0xC812, as gauntpy does.

### S-193 · heroes appear and die without the poof

`player_start_inner` now starts the transporter sparkle on the new hero's slot
as 0x48DFC-0x48E26 does: skipped for a next-level survivor (`player_status`
bit 1, a byte test at 0x48E04) and on LEGEND. The death block starts it on the
dead hero's cell (0x4690C-0x4691C) before clearing the slot. The marker the
ROM anchors it on is not yet created; see S-197.

### S-192 / S-190 · managed MOB slots kept the row-zero wall fill

`_setup_decoded_level` ends with the ROM's 0x43D16-0x43D7E step: the picture
words of slots 1-29 are cleared after the row-zero fill, leaving links and
positions alone, and slot 0 and slots 30-31 keep the wall marker. The phantom
lobber rocks and their impact pictures at every level start are gone.

### S-189 · doors blocked at the full probe overlap

Doors now go through `mob_collision_test`'s door arm (0x522D8). The shared
probe overlap test records the signed and absolute separations at
0x904024-0x90402A as 0x407A6 and 0x42648 do, and `shot_onscreen_check`
(0x4AEA0) compares them with the 0x5C0 x 0x4C0 box on the door's open sides.
Inside the box the tile interaction opens it or blocks; outside, the hero
passes. `_door_try_traverse` is gone. Stepping a hero into a door with and
without a key matches ROM 0x41BF0 under Unicorn step for step.

### S-188 · treasure-room treasure played sound and scored

Treasure (type 0x2E, 0x519C2) now branches in mazes 0x68-0x72 straight to the
shared tail, skipping the multiplier, sound 0x26, score, redraw bit and the
escape-timer clear at 0x51882. Two related differences in the same arms were
fixed: plain treasure shows no score popup, and the treasure bag (type 0x30,
0x51998) is not counted as treasure, has no treasure-room branch, and clears
the escape timer.

### S-133 · demo workarounds and the HUD latch hid fourteen ROM differences

The callable audit listed four non-ROM compensations; the source had three more
demo-only branches (generator pass-through, the offscreen gate bypass and the
locked-treasure reward). A fresh MAME 0.289 capture of the attract demo
(`traces/mame/demo-state/20261031`: every MOB word, the RNG seed, random-wall
cursors and SLIP heads per frame, plus a seed-write tap naming each RNG
caller) was compared with gauntpy iteration by iteration. The arcade demo
starts with seed 0xBFE6, transporter cycle 4/1/2 and forcefield timer/step
5/6, which the ROM never reinitializes; with those seeded, Python's demo init
makes exactly the ROM's 1022 RNG draws.

Each first divergence was traced to the ROM and fixed:

- `main_walls_random_move` (0x5E41A) skips the frame its timer expires, and
  its missing-wall and low-mark arms differ; now transcribed.
- The idle acid roll at 0x4123A is a ROM-compass heading; Python stored it
  unconverted.
- The camera target (0x46CAA) widens a current-camera extent with each
  transporter destination while `player_tport_phase` is not negative, gates the
  live pass on `active_mob_ids`, and averages before inverting V. The old
  screen-space version lagged a pixel, which moved the monster culling edge.
- The monster walk shimmers treasure (0x40FBA).
- Food and poison share the 0x51D06 tail: low-health reset, redraw bit, a
  `getrandom(0x20)` roll that can speak a character line (0x5B7C0/0x5B7D0)
  and an escape-timer clear.
- Fire is armed only in `main_handle_shots`; the extra pass in
  `main_move_players` armed a new demo record a frame early.
- `player_try_move` returns the core's result word: an axis clears its bit
  only when its probe resolves clear, passing an object leftward does not
  (0x41F9A), and a squeeze returns the word rather than zero.
- `player_tile_interact` returns -2 for a started teleport, and the tail at
  0x42570 then keeps the pre-move words.
- The private horizontal probes (0x426D4/0x4270C) test three cells, centre
  then upper flank (row 2 or lower) then lower flank, and every private probe
  stops at the first overlapping record even when it is a pass-through object.
- Walking into another hero shoves it one pixel through a recursive core call
  (0x41DF6, 0x41FFE, 0x42232, 0x4243E), with the class table at 0x41BD0 and
  `player_deferred_move_flags` (0x9048B4).
- A wall arm always keeps the even-pixel retry; once it tries a nudge it skips
  the remaining axis and keeps the nudge only if it is clear.
- `apply_direction_from_delta` (0x41B7E) uses full position words and an
  eight-pixel alignment window, not the aim picker's high-byte units.
- The acid wind-up seeds the animation counter (0x49960-0x49988), so a second
  contact in the same frame does nothing.

With those fixes all five demo-only branches were removed; the locked-treasure
bag is genuine ROM behavior (0x52688) and now cites it. Gauntpy matches the
capture for the whole demo: seed, cursors, demo pointer, IT, potions and every
playfield MOB's position, type and state through iteration 7167.
`test_demo_follows_the_mame_capture` pins milestones at each former divergence.

The HUD fallback was independent. `main_score_display` (0x457C0) reads only
`player_redraw`: 0x904007 bit 2 is `frame_counter` bit 2, not a display enable,
so a score bit is honoured in alternate four-frame windows, a score draw ends
the call, and health draws on its bit or below 0xC8. The draw routines clear
their own bits. Every producer was checked against the 20 ROM writers of
0x904908: the treasure collector's bit (0x51ACE) was missing and is added; the
thief and secret-room score bits had no ROM counterpart and are removed; and
`player_inv_update` no longer redraws health, which hid the missing bit.

ROM 0x41BF0 was also executed under Unicorn on every `player_try_move` call in
the movement and migration tests; all calls whose fixtures the ROM can
represent agree. This supersedes two S-137 statements: the private horizontal
probes do test both flanks, and a blocked axis is not all-or-nothing when a
wall arm applies its even-pixel retry.

### S-186 · callable coverage did not describe Python function boundaries

The older game-only audit classified caller-visible behavior but did not inventory
Python-only definitions or distinguish exact boundaries from merged and extracted
bodies. Several prose owner descriptions also retained pre-extraction names.
Source-local `# ROM:` comments now record the correspondence at each named Python
definition, with explicit helper, infrastructure, and unresolved classifications
instead of guessed addresses. `FUNCTION_CROSSWALK.md` and its two CSV views cover
the documented game and OS callable inventories in both directions, keeping host
infrastructure separate. The generator rejects missing annotations, unknown
callable addresses, duplicate references, and stale reports. This inventory does
not change routine bodies or promote structural matches to fidelity claims.

Ten old `complete` entries have no established source-local mapping in this pass;
the generated report lists those claims separately for reconciliation rather than
silently counting them as exact matches or declaring their behavior absent.

### S-185 · divergent implementations of shared ROM leaves

`player_add_score_with_mult` (0x5214C) had separate player and projectile
bodies, plus an inline thief bounty. The player version lacked 32-bit wrap;
both ignored the callee's unsigned word-sized operands, and the projectile
version combined caller and callee multiplications. The shared owner is now
`game/subsystems/score.py`. Shots prepare damage times target factor before
the call; thief removal retains its bounty sentinel and uses the same owner.
Direct ROM instructions 0x52154-0x52182 and M68000 execution establish operand
widths, wrapping addition, zero-award redraw, and preservation of other redraw
bits (the port models health and score as separate latches).

`tport_find_id` (0x4E7C0) also differed between maze objects and thief routing:
the ROM returns `level_tport_count + 1`, not zero, on a miss. Both now use
`game/subsystems/player_transport.py`; successful IDs and caller-specific
route/progress guards remain intact. Player pad visits use the same helper,
matching the shared calls at 0x50278 and 0x509FE. This does not change the port's existing
live-MOB-derived position-table representation or establish its lifecycle
equivalence with the ROM's stored table.

These are explicit ROM-backed corrections, separate from the mechanical move
of game modules into `gauntpy.game` and their routine-family extraction.
The 28-call sequence and unrelated routine bodies remain unchanged. Host
benchmark/stress accounting moved to `host/run_policy.py` without changing
input/update/presentation order, ROM acquisition, startup/resume, or EEPROM
policies. See `test_shared_rom_routines.py` for numerical and side-effect
regressions, including optional execution of the owner's local ROM image.

### S-184 · no repeatable host level restart

F11 now restores a host-owned checkpoint of the current level's completed
starting state: players and inventory, random placements, RNG, all modeled
video RAM, timers, synthetic event progress/provenance, and the EEPROM device
image. Each new MOB-table instance replaces the checkpoint after the setup
tails finish, including bonus rooms and returns to a repeated maze. Direct
startup now completes its normal thief-setup tail before capture rather than
leaving it to the first gameplay frame.

Restoration uses independent copies, never initialization or maze regeneration.
The host displays the restored frame before ticking, preserves P pause, clears
F8's room-timer hold and diagnostics/render caches, and stops playback while
skipping historical sound commands. The restored EEPROM device remains in
isolated memory so later writes cannot roll back the local file. F11 is
unavailable during attract/new-level splashes and after a mid-level resume
until a new level starts; F4 does not embed this host-only checkpoint.

### S-183 · maze-39 spiral opening and door geometry audit

The partial spiral opening is original behavior. ROM `main_open_doors`
0x45C00–0x45E3E always turns left after removing a junction; it never searches
the remaining connections. Direct M68000 execution of setup, unlock, touched
cell removal, and repeated opening passes agrees with the straight-down
gauntpy reproduction in all four mirror orientations. From maze 39's 167 door
cells, the first key removes 52/31/12/67 for mirror bits 0x00/0x04/0x08/0x0C.
The vertically mirrored layout therefore really does open only a short
section. No flood-fill or renderer workaround was added.

The investigation did find coupled state errors. `pf_door_draw_xy` tested
isolated-door wall geometry across the door rather than along its axis,
inverted the positive-end predicate, and miscopied three V-correction entries.
It also kept former junctions as junction pictures after their neighbors
became a straight line. `pf_isdoor` now uses the literal live-picture classes
instead of maze/type labels; the initial endpoint scanners share it and retain
unwritten channels as the ROM does. The upward animation boundary now rejects
reserved row zero. The touched-cell removal comment was corrected: that clear
is the original shared interaction tail at 0x51E64, not a Python compensation.

All 18 isolated selectors and all 48 class/neighbor-mask combinations match
ROM-executed picture/H/V/state words. Regressions protect those combinations,
the four left turns, picture-class bounds, endpoint preservation, and complete
maze-39 downward-contact runs with unchanged floor VRAM. The subsystem/data
references and living-maze chapter now explain why connected does not mean
fully opened.

### S-182 · monster shots break potions without activating magic

A deterministic demon-fire path reproduced the report: the projectile can
cross a clear muzzle cell and destroy a destructible potion farther downrange,
but a visible Wizard-vulnerable Ghost remains at full tier. This is original
behavior, not a missing gauntpy blast.

ROM `resolve_shot_hit` 0x4B9CE removes the potion and sends break command 0x1D
for every projectile class. It then compares shooter ID D3 with 4 at
0x4BA32. Monster and dragon channels 4–11 branch directly to the shared finish;
only player channels continue through the dialog, one-field palette flash, and
`potion_player = shooter + 4` write at 0x4BA88. Consequently the later
`monsters_everything` alternate potion scan has no activation to consume.
Regression coverage now protects the complete demon-shot path, including the
surviving visible monster.

### S-181 · unchanged display state repeated host raster work

Profiling the raster/presentation boundary showed that alpha rendering dominated
host CPU time: every visible nonblank cell rebuilt and colored the same 8x8 ROM
glyph pixel by pixel on every frame. The alpha renderer now caches immutable
glyph rasters by glyph, live four-color palette, and opacity, while continuing
to read alpha/color RAM every frame. Animated palette writes naturally select a
different cache entry, so this changes no modeled memory or display semantics.
On the same headless macOS/Python 3.14 run, the 300-frame scale-4
`benchmark-mobs` mean raster interval fell from 6.121 ms to 4.456 ms (27%);
`rom-title` fell from 2.816 ms to 2.702 ms (4%).

The playfield cache also rebuilt 4,096-word descriptor and 256-word palette
signatures before discovering that both generation counters were unchanged.
It now keys the fast path by the `GameState` object's identity and those
generation counters, preserving safe cache replacement between benchmark
workloads while computing a descriptor signature only when descriptor RAM
actually changes.

The interactive host now also supplies a persistent pygame-backed framebuffer.
MOB tiles and alpha glyphs are cached as SDL surfaces and composited with
whole-surface blits; only special shadow pixels retain the exact per-pixel
playfield-shadow lookup. The PIL framebuffer remains the ROM-free reference
backend. Across 120 evolving `benchmark-mobs` frames, both backends produced
byte-identical RGBA output. On the same 600-frame scale-4 workload, the pygame
backend reduced mean raster time from 4.338 ms to 2.779 ms (36%).

### S-180 · escape-timeout exits corrupted the MOB depth chain

The exact default `gauntpy-play --scale 4 --reduce-text` state (level 1, maze
0, Elf, seed 0) failed at frame 21,008. The first divergent write was eight
frames earlier: when `escape_timer` reached 0x5208, Python
`maze_convert_walls_to_exits` unlinked each eligible wall and called
`mob_create` with picture zero. That inserted 128 converted exits into the MOB
depth chain. At frame 21,008 monster slot 298 moved toward converted slot 297;
the zero picture made `moblist_insert` treat that already-linked destination as
linkable, splicing slot 297 into the chain a second time and creating the
reported cycle.

ROM 0x5E80C instead calls `mob_place_tile(slot, 0x10)` at 0x5E852. The
type-0x10 arm at 0x5F45E-0x5F4AE writes the `0x8001` floor/exit marker directly
and never calls `mob_create`; a prior live movable-wall MOB is removed first.
The `0x8001` marker remains outside the depth chain and is visibly occupied to
movement. Python now uses that existing marker-placement path. Unit coverage
pins both solid and movable-wall replacement, and a ROM-backed regression runs
the exact idle state through frame 21,008.

### S-179 · performance work had no stable benchmark or varied stress workload

The F1 panel exposed only a rolling render sample from interactive play. It
could not run a fixed measurement batch, separate simulation from host work,
or exercise several representative display states without manual input.

`gauntpy-play --benchmark [FRAMES]` now runs uncapped after up to 30 warm-up
frames and reports mean, median, nearest-rank p95, minimum, and maximum for five
explicit boundaries: host event/input sampling, one complete `tick`, the
existing game-raster interval inside `HostShell.present`, display-flip
synchronization alone, and the complete host iteration. The flip boundary is
measured directly around `pygame.display.flip()` rather than as the cumulative
`HostShell.present` duration, so it no longer includes game raster work. Host
sound and external EEPROM writes are disabled so wall-time media and
persistence I/O cannot contaminate the batch; modeled sound production and every
game-frame call remain intact.

`--stresstest SECONDS` adds a timed graphical workload that cycles through six
normal ROM-backed setup paths: TITLE, DEMO, level 12 / maze 11 (dragon),
level 16 / maze 15 (moving/fake exits), SCORES, and LEGEND. It advances one
ordinary game update and presentation per uncapped iteration and rebuilds each
phase through `start_attract_screen` or `build_state`, rather than injecting
renderer-only stress art or changing modeled timer units.

### S-178 · an untracked mugger record survived into level 114

The frame-11998 level-114/maze-38 dump contains a linked dynamic MOB at slot
0x215, `(332,253)`, with object type 15 (`PLAYERSTART`) and mugger animation
picture 0x24C6. Maze 38 authors only one player start, at 0x1EF, and the dump's
live visitor identity is already retired: both `thief_current_pos` and
`thief_mob_slot` are zero while `thief_enter_time = 607` schedules the next
visitor. Replaying a frame previously left 0x215 intact.

This was not a legitimate early arrival. Only 713 active frames had elapsed on
the level, while the captured player score/coin ratio gives `W = 0`; ROM
`thief_timer_set` 0x4E568–0x4E620 therefore cannot choose less than 1,200
frames on an ordinary level. The historical 0x2D command in the persistent
sound log does not timestamp an arrival on the current maze.

ROM escape completion removes the current MOB at 0x4EC2C before calling
`thief_timer_set` at 0x4EC50, and the kill path likewise owns removal before
rescheduling. The divergence began earlier instead: ROM
`maze_new_level_setup` clears `monster_slowmo_timer` at 0x438C2, then writes
-1 to `thief_enter_time` and `thief_victim` and zero to `thief_current_pos` at
0x438CA-0x438D6 before maze setup. Python's consolidated `maze.load_level`
omitted those writes.

That omission gives a stale zero arrival timer and prior victim one frame in
the new maze. It can deploy a mugger at the old `thief_start_location`, run its
60-frame entrance pause, and then reach the port's lazy `thief_setup`, which
clears the two tracked ids without removing the already-created MOB. A
deterministic maze-38 reproduction produces the captured 0x215/type-15/0x24C6
shape through that sequence. Level loading now performs the literal ROM
prologue and clears the Python `thief_mob_slot` alias with the canonical current
word. The differing-collision-slot removal workaround has been removed. The
captured dump remains unchanged debugging evidence and receives no repair path.

### S-177 · host audio and frame limiting had no explicit runtime policy

The pygame runner previously enabled static-WAV playback whenever its sound
directory existed and always called `pygame.time.Clock.tick(60)`. Playback is
now muted by default and requires `gauntpy-play --sound`; muted launches do not
inspect or initialize the local sound library. `--uncapped` skips only the host
clock wait and forces playback off, so each loop still samples input, executes
one complete game frame, and presents once, but can advance modeled frame-based
time faster than wall time. Neither option changes `GameState.sound_log`,
sound-latch behavior, gameplay timer values, or modeled video RAM.

### S-176 · F5 bypassed the level splash; potion audio and demon muzzle clarified

F5 computed and loaded the correct rotation maze but then immediately called
`maze_show` and spawned the survivors, explicitly zeroing the splash timer. It
now enters the same post-tally transition stage as the game: survivors move to
status 2, `show_level_start_screen` writes the `LEVEL n` alpha curtain, the maze
loads without players, and `main_start_game` reveals it and places the party
only after the normal 150/180-frame hold. The shortcut runs the ordinary
level-end countdown bookkeeping first, neutralizes any exit dissolve already in
flight, settles treasure-room rewards, and treats a skipped secret challenge as
a timeout so its stashed inventory is restored before loading the next maze.

Using a potion in a treasure room stopping the music is original behavior.
`main_handle_potions` 0x470A8 sends command 0x1D for every successful inventory
potion use. Like the poison-potion break path, that sound has equal priority on
all eight channels occupied by treasure music 0x3D–0x40 and replaces them
immediately; no slow-motion expiry is involved.

The reported demon/potion line is conditional rather than a missing line-of-
sight path. ROM 0x41A42–0x41AAE checks only the demon's adjacent muzzle cell.
Potion types 51/52 block shot creation there. With one clear cell after the
demon, a potion farther downrange does not suppress firing and the resulting
fireball destroys it through ordinary shot collision only when it is the
destructible potion type; an invulnerable potion survives. Regressions preserve
both muzzle geometries; a farther-than-adjacent live failure requires an F4
state dump because potion occupancy alone cannot produce it.

### S-175 · thief transition cleanup, damage commentary, and diagnostic semantics

The two supplied level-112/maze-32 snapshots both had no live thief MOB but
retained `thief_tport_active = 1`, destination 0x079, and a linked fixed
transition MOB at slot 29. ROM `thief_remove_and_drop_loot`
0x4F662–0x4F6A0 explicitly removes a distinct destination placeholder, removes
slot 29 from the depth list, clears its picture, and parks the transition
counter before continuing with the new death poof. The port stopped at the
counter. It now performs the complete game-side teardown; killing a visitor
during a second quick teleport cannot leave the old sparkles behind.

The same audit completed `player_damage_sample_update` 0x50E34–0x50FD0.
High-damage samples (>20) accumulate; a later quiet sample divides cumulative
damage by the sample count. Strict average >80 after strict count >3 draws ROM
table 0x5B724: 0x60 “THAT WAS A HEROIC EFFORT!” or 0x5F “I'VE NOT SEEN SUCH
BRAVERY!”, then starts a signed -600-frame cooldown. There are no maze, level,
kill, or survival gates. The modeled sample count, cooldown phase, low-health
predicate, state-dump migration, RNG draw, and both voice outcomes are restored.

Level 119 reaches maze 53 on the fresh-cabinet stride-2 rotation. Its header
does contain trick 0x11, but the live task is first gated by the pacing counter
and then cancelled in solo play by 0x48294–0x482B2, which clears tricks
0x0F–0x11 for one active player.

Finally, shooting poison potion in a treasure room was confirmed as original
sound-ROM behavior, not fixed away. Slow-motion 0x37 suppresses only channel 8
of the eight-member music command, but potion break 0x1D has equal priority on
channels 4–11 and replaces every treasure-music member. Poison food emits no
0x1D and leaves seven members audible. Regressions preserve both cases.

### S-174 · partial unlinked thief picture blocked frame 7908

The supplied level-111/maze-29 dump placed the Elf at slot 0x2E3, `(51,368)`.
The cell immediately right, 0x2E4, contained thief picture 0x0DF3 with H=0,
V=0xFE00, both link/state words zero, no object type/state, and no depth-list
membership. It was invisible at that geometry but still looked occupied to the
player probe, so Right left the hero at `(51,368)`.

No ROM MOB producer can publish that shape: create/move transactions establish
identity, both axes, and list membership together. The earlier S-166 cleanup
recognized only the special case where both axes were zero and missed this
partial thief remnant. It now clears an untyped/stateless dynamic picture when
either position axis is absent or the record is unlinked. Replaying the dump
clears 0x2E4 and Right moves the hero to `(53,368)`, migrating the real player
record into 0x2E4. The snapshot identifies the stale thief-table picture but
does not retain enough history to identify which earlier Python write sequence
left the partial record.

### S-173 · Reduce Text mode polarity was reversed

S-172 correctly replaced the bespoke host switch with game-settings bit 10,
but its transcription inverted the signed mode branch. At 0x4C4D0 the ROM tests
0x0400; when set, `tst.w game_mode` / `bge 0x4C4F4` selects the short 0x5A300
bank for normal nonnegative mode. Negative attract modes fall through to the
full 0x5A200 bank. MAME confirms that most normal-play first encounters vanish.

The condition now uses `game_mode >= 0`. Because only short-bank record zero is
populated, first damage (records 8-15), potion use (19), destructible wall (22),
and nearly every other normal-play encounter hit a null pointer and return
before the speech table, alpha writes, chime 0x1C, or dialog timer. The encounter
seen bit is still set. The food record survives with its short text and
120-frame hold. DEMO retains the full records and its timing-critical
transporter pause.

### S-172 · bespoke first-encounter suppression duplicated a ROM option

`--no-first-encounter-messages` stored a host-only `GameState` flag and returned
from `dialog_first_encounter` after its encounter bit and speech write but
before alpha RAM, chime 0x1C, and the gameplay pause. The cabinet has no such
mode. Its `Reduce Text?` setting is game-settings bit 10 (0x0400). **Corrected
by S-173:** the short 0x5A300 bank is selected for nonnegative normal play, not
negative attract mode. Retained records use the 120-frame timer; speech remains
independently gated by bit 11.

The bespoke state and branch are removed. `--reduce-text` now sets the genuine
bit after direct, attract, or loaded-state construction, and `play.bat` uses
that option. Old schema-1 state dumps may contain the retired host field; the
loader discards that one known field while continuing to reject other unknown
shapes. Under `--reduce-text`, normal-play encounter 22 selects a null short
record and stops after marking it seen; 0xB7, the box, chime, and pause are all
absent. DEMO uses the full bank and retains its transporter timing pause.

### S-171 · exhaustive game/sound-ROM command audit

All 97 gameplay sound/speech producers plus their three forwarding seams were
checked against `row76.bin`, direct disassembly, literal command tables, and the
companion sound-ROM command/channel catalogs. Every previously implemented
pickup, shot, monster, dragon, thief, door, wall, exit, countdown, dialog,
coin, attract, and control command uses the correct ID and index after S-170.
The audit found eight remaining lifecycle families rather than another isolated
wrong number.

Welcome and low-health sentences used ordinary `sound_play`, as did the spoken
suffix of the thief escape taunt. They now use `sound_speech_play`, honoring the
operator speech-disable bit while preserving the thief's ungated laugh.
Power-up grants now reproduce the ROM's name → `NOW HAS` (0x8D) → power-name
sequence; reduced text omits the first two phrases, speech-disable gates all
three, and the high-byte one-shot latch prevents a timed power from repeating
its announcement later in the same level.

Poisoned food/potions and player death now draw from the literal per-character
voice groups at 0x5791A through the 0x578DA/0x578EA pointer/count tables.
Player death plays that voice before transition effect 0x14-0x17. Real joins
restore character effect 0x09-0x0C, and an exhausted spawn search emits 0x43.
The level-start lifecycle restores slow-motion stop 0x39, mixer preset 0xD7,
ordinary level music 0x42, the secret-room theme at delay 0x14A, treasure music
0x3D-0x40 by active-player count, and the early/later speech tables and gates.

The host audit also replaced the one-off slow-motion rule with all 62 type-7
command chain records. Each active static recording now tracks its physical
channels and priorities: equal priority replaces an old member, higher priority
suppresses lower playback, and a lower sequence can resume when the winner
ends. For 0x37/0x38 the corrected sound-ROM fact is priority 8 versus 9 on YM
channel 8—not equal priority as S-170 originally stated. Mixed whole-command
WAVs cannot isolate stems when only part of a multi-channel sequence is
suppressed, but the host preserves the verified ownership and complete-command
audibility decisions. The allocator also models the 30 logical slots
record-by-record: on exhaustion it can reclaim only the requested physical
channel's lowest-priority member, and a rejected record abandons its chain
suffix. Fade commands leave their members in arbitration until the host ramp
ends, and explicit pygame channels 1-31 keep effects out of speech channel 0.

Fresh-session ordering was rechecked separately. `start_attract_to_game`
0x4425A-0x442AC emits 0x3C, 0x02, then reaches
`show_level_start_screen`'s 0xD7; transition-only 0x39/0x42 belong to
`main_start_game` 0x4812E-0x4814E and are not fabricated on that path.

### S-170 · potion/slow-motion audio and survivor greetings diverged

Three audible reports had separate causes. The ordinary good-potion arm in
`player_tile_interact` sent 0x0E, the red-player exit command. ROM
0x5176C-0x51786 increments the potion byte and sends 0x26, the shared
treasure/potion pickup sound, before refreshing inventory; the port now does
the same.

The slow-motion producer was already exact: `monsters_everything`
0x40EB0-0x40EDE decrements the timer, sends 0x38 with 30 frames left, and sends
0x39 at zero. The host-side mistake was treating every accepted type-7 WAV as
independent. Sound-ROM command 0x38 has priority 9 on the same physical YM
channel where loop 0x37 has priority 8, so it suppresses 0x37 immediately;
command 0x39 is the later explicit stop. Static playback performs that arbitration and
also replaces an older instance when the same looping command is restarted.

Ordinary level handoff also called `player_join_finalize` after placing each
survivor. The ROM's 0x4823C-0x4828A survivor loop never reaches that join
routine: it calls `player_start_inner`, restores status 1, redraws the panel,
and clears trick progress. Removing the false finalizer stops repeated join
sounds and `WELCOME <hero>` speech and preserves join-owned counters across
levels.

The host AUDIO diagnostics page now lists the latest twelve accepted commands
chronologically, one per line with both hexadecimal ID and description. Names
come from the local command-named WAV library plus explicit control-command
semantics, and remain immutable host snapshot data.

### S-169 · playable host emitted sound commands but played no audio

The game-side port already reproduced `sound_play` 0x4AD76, the busy-latch
fallback ring, the eight-attempt `main_update_sound` drain, recovery holdoff,
speech option, and every producer. Accepted bytes ended only in the persistent
`sound_log` oracle, so the pygame harness was silent.

The host now consumes newly accepted bytes and plays local command-named WAVs
without changing `GameState` or emulating the sound CPU. Ordinary effects can
overlap; Death, forcefield, and slow-motion recordings loop until the exact
type-5 stop mappings 0x21→0x20, 0x2F→0x2E, and 0x39→0x37. Commands 0x3C and
0x41 fade the theme and active treasure music. Speech follows the verified
TMS5220 admission contract: one current phrase, seven pending entries, lower
priority rejection, equal-priority append, and higher-priority pending-queue
flush without interrupting the current phrase. Global filter 0x01/0x02 and
mixer presets 0xD6-0xD9 affect host channels while the accepted command log
remains untouched. Loaded state dumps start at the end of their historical log
rather than replaying old audio.

The WAV library remains local and ignored as ROM-derived data. The runner uses
`gauntpy/sounds` by default, accepts `GAUNTPY_SOUND_DIR`, and reports when it
must continue without recordings.

### S-168 · playable host had no gamepad input adapter

The playable wrapper sampled only keyboard state even though pygame already
exposes connected controllers. `HostShell` now opens the first gamepad at
startup or hot-plug, maps its left stick and D-pad to the four verified
active-low direction bits, and maps buttons 0/1 to Fire/Magic. Buttons 6/7 are
edge-triggered coin/pause controls, matching the existing keyboard host actions.

This remains entirely on the host side. Keyboard and controller state are
composed into the same `player_input_raw` word, after which the existing
`input_debounce`, direction table, character-select, shooting, and potion paths
run unchanged. Regressions cover diagonal stick/D-pad composition, active-low
button polarity, and controller coin/pause edges without requiring physical
hardware.

### S-167 · thief deployment anchor and stunned potion behavior

Thief/mugger deployment placed the 3x3 actor at `cell_x * 16`, four pixels
right of the ROM. The `mob_create` argument at 0x4DF54-0x4DF64 is
`slot * 0x800 - 0x200 + palette`, which reduces to `cell_x * 16 - 4` in the
modeled H word. The transport destination path already used that correction.
Initial deployment now uses the same anchor, so the visitor follows one side of
its route cell through a two-cell corridor instead of appearing centered between
the two lanes.

Potion use while stunned was confirmed as original behavior. The main loop calls
`main_handle_potions` before `main_move_players`; ROM 0x46FEA checks only the
active MOB, Magic edge, maze gate, and potion count. It never reads
`player_stundelay`. A stunned player therefore cannot move but may drink a
potion, and the stun timer remains intact.

### S-166 · phantom player records, inventory caps, and thief boundary/effects

Frames 18687 and 43851 contained Python-only dynamic MOB remnants beside the
Elf. The former slot `0x0B1` held hero picture `0x1612` with every other word
zero; the latter slot `0x3E0` held the same picture and depth links but zero H/V,
object type, and state. Both violate `move_mob_slot` 0x5DE0A's five-word
transaction and were treated as occupied collision cells, producing the
invisible right block and the corrupt left obstacle. `main_move_players` now
removes this impossible modeled-MOB state before collision. Replaying both dumps
makes the requested move proceed without a renderer exception.

Frame 29864 exposed a separate thief seam bug. The thief at slot `0x3E0`,
`(508,492)`, needed the right-move flank response to nudge downward around wall
`0x3C1`. Python's generic `mob_probe_down` returned the boundary sentinel for
every row-31 record. ROM 0x40732 instead reads the proposed live V word and
returns clear while it remains nonnegative. The paired top probe likewise uses
its literal V comparison. Restoring both tests lets the thief reach Y=496, wrap,
and continue right into slot `0x3E1`.

ROM 0x4DF7E also calls `tport_cycle_start` when a thief/mugger deploys, and the
successful escape arm at 0x4EC10 does the same before clearing the visitor.
Those two missing game-side effect writes now produce the intended appearance
and disappearance poofs. Ordinary key and potion collection now enforces the
ROM's combined 12-item capacity at 0x51458/0x516E4, so the overfull frame-27506
player cannot increase either counter.

The F1 LEVEL labels were clarified rather than changing gameplay:
`MAZE SOURCE: CABINET ROTATION` says that levels above five select layouts from
the EEPROM-persisted cabinet rotation, while `TREASURE >30` describes only the
post-level-30 treasure-room prank voice gate. Thus level 111 / maze 29 correctly
shows `OFF (NOT TREASURE)`. The contest name editor also matches the ROM: its
0x0A8D-frame timeout is deliberately invisible, Fire or Magic commits each
character, reaching 29 characters finishes immediately, and timeout fills the
rest with spaces. The original screen supplies no explicit control legend or
countdown.

### S-165 · tagged wall impacts, incremental playfield cache, and diagnostics clarity

The frame-53450 level-112/maze-32 capture places the Elf at `(92,496)`. A
down-left shot reaches `(87,505)` and reports tagged playfield target `0x405`.
Gauntpy stripped the `0x400` tag before calling `shot_impact_spawn`, so the
effect copied H/V from fixed MOB slot 5, whose stale coordinates were
`(496,83)`. ROM 0x47E6A-0x47F80 keeps the tag: for any playfield target it
normalizes the depth key but copies position from shooter MOB `shooter+1`.
The game-side effect writer now preserves that identity and produces the
sparkle at `(87,505)` with depth key `0x025`. The same port now includes the
ROM's ordinary-target H correction and low-slot depth-key reconstruction.

The regular 30 ms render spikes in the frame-14495 capture were host cache
rebuilds, not scrolling or game timing. Living maze updates changed only a few
of the 4096 authoritative descriptor words, but any generation change decoded
the complete 512x512 indexed playfield again. The cache now retains a descriptor
signature and restamps only changed 8x8 words before recoloring through live
color RAM. A 300-frame replay of the capture went from 63 frames above 30 ms
(43.2 ms maximum) to none above 20 ms (16.5 ms maximum) on the same host.

F1 now has a separate FLAGS page showing the four raw bytes and their decoded
odd-angle/mirror/invisibility, speed, food/wall/exit, shot/trap/wrap/fake-exit
settings. LEVEL remains focused on timers and depth gates. The ROUTES page moves
its marker key below the text rows, so its boxes no longer overwrite
`DIRECTIONS`.

### S-164 · exhaustive LFLAG audit restored level-splash consumers

Every bit in the four-byte level-flags longword was traced from its ROM readers
to setup, simulation, modeled video RAM, and presentation. The gameplay paths
were complete after S-163: odd-angle and fast families; the two mirror bits;
trap/all-wall invisibility and one-hit invisible destructible walls; random
food; cyclic and one-/two-group setup walls; moving/choose-one/fake exits;
friendly-fire stun/damage; local/random traps; both wrap axes; and the
player-offscreen gates. Regressions now exercise every family selector, all
eight random-food field values, both deletable-wall forms, TrapsLocal culling,
both invisibility modes and the level-9999 override, wrap direction on both
axes, and friendly-fire priority.

One real omission remained. `level_splash` 0x4BE24–0x4C1B2 reads six LFLAG
conditions but gauntpy's merged start-screen implementation wrote only the
large level field and secret hint. It now writes the exact alpha records for
ShotStun, ShotHurt, PlayerOffscreen, InvisibleAllWalls,
InvisibleTrapWalls, and ExitMoves, plus the adjacent hidden-potion notice.
Their shared one-speech latch and one-in-four draws follow ROM order, so these
presentation branches also restore the correct global RNG stream. The same
routine now writes level 1's fixed `FIND EXIT TO NEXT LEVEL` line and the
ordinary `getrandom(9)` two-line gameplay tip, with the original bonus-room and
reduced-text gates. Literal strings live in `romtext.py`; rendering remains a
pure alpha-RAM consumer.

### S-163 · thief combat, seam monster scheduling, and maze-26 setup

The frame-2676 capture had the thief at slot `0x319` pursuing through a Demon
at `0x31A`. ROM `thief_handle_tile_collision` 0x4F89A–0x4F8D6 treats every
object type 18–45 as a fight: first contact stores `direction+1` and clears the
shared counter; the normal collision-animation arm increments it each frame;
after it passes 15 the routine spawns an impact, removes the blocking MOB, and
clears the latch. Gauntpy classified the monster as non-solid but neither
advanced the counter nor removed it, so the thief stayed in place forever.
The complete fight transaction and animation-counter increments are restored.

In the frame-21664 capture the camera crossed the vertical seam at
`scroll_y=492`. The unsigned culling rectangle correctly included the visible
row-1 monsters, but the separate SLIP-chain endpoint helper clamped its
`scroll+280` lookup to band 63. ROM `main_move_monsters`
0x49076–0x490CA masks both endpoints with `0x1F0` and indexes the biased table
at 0x905F82, making the walk wrap from the bottom of the depth chain through
row zero. Gauntpy now performs that exact masked lookup; the reported monsters
above and lower-right of the player resume movement and animation.

Maze 26 also had a genuine setup omission. Its LFLAG3 byte is `0x92`, including
`WallsDeletable1`. At 0x43BA0–0x43BCC the ROM draws one of the three trap
groups and calls `maze_place_object_types`; the companion bit-5 arm removes
the selected group plus its next cyclic neighbor. Gauntpy never ran either
arm, leaving all nine type-7/8/9 walls and closing the intended route to the
chosen exit. Level setup now removes the selected wall/trigger records through
the shared game-side helper and updates logical maze and playfield RAM. With
seed zero, maze 26 removes all three type-7 walls, retains the other six, and
the selected exit at slot `0x1A0` is reachable from the saved start at `0x230`.

### S-162 · RAM-alias audit found secret-room stash divergence

The exhaustive modeled-RAM overlap audit classified eight live groups. Six were
already faithful representation/lifetime views: OS/game reuse at 0x904006 and
0x904012–0x904015; popup timer 3 over reserved `mob_depth_key[0]`; effect
counters over unused row-zero depth keys 30/31; and the biased
`priority_bucket_heads_tail` view. Transporter-route cells and portrait padding
are spatially disjoint in every reachable index. S-160/S-162 complete the two
simultaneous aliases that required coupled writes.

The additional behavioral miss was secret inventory. Direct M68000 execution
of ROM 0x482D0–0x48334 confirms that entry writes winner keys to
`monster_spawn_probability_bonus` (0x90405F), winner potions to player 0's key
byte (0x90405A), and supershots to 0x905F6D, then clears the winner's indexed
inventory. The immediately following 0x48B58 call adds score-per-coin pressure
to the saved-key byte. Payout 0x4D86E–0x4D8A0 reads those same aliases in
instruction order. For winner zero, clearing their keys destroys the potion
stash; payout first restores keys, then reads that newly updated key byte as the
potion addend. For other winners, player 0's key byte holds their potion stash.

Gauntpy's dedicated stash fields had hidden all of those effects. Gameplay now
uses the canonical aliased fields, so secret-room generator pressure and return
inventory match the ROM. Tests cover winner zero, a nonzero winner, and mutation
of the saved-key byte by the post-spawn bonus update.

### S-161 · thief routing state had no live visualization

The F1 panel now includes a host-only ROUTES page. It captures the complete
route-grid byte view in the immutable post-frame snapshot and draws side-by-side
32x32 maps for the low pursuit and high escape nibbles. Eight colors identify
the compass directions; outlined cells mark the current, next, scheduled-start,
and victim positions. The page never reads mutable state during rendering and
does not write alpha RAM or the route grid.

### S-160 · thief route grid survived the alpha-RAM level clear

The two supplied stalls shared a deeper cause. In both captures the visitor was
escaping at cell `0x38D`; its high route nibble explicitly pointed east through
fixed maze-3 wall `0x38E`. Following the complete high-nibble chain showed that
this was not a newly computed route ending at an unset cell: it was an old
reverse path extending through `0x38E` to `0x3FF`.

The ROM cannot carry that path across a level. `ram.path_direction_grid` begins
at byte address 0x905054, exactly hidden alpha column 42. Its 24 rows each use
the 44 bytes in hidden columns 42-63. `maze_show` 0x4526A and `maze_hide`
0x4529A clear all 22 hidden words on every alpha row, implicitly erasing both
route nibbles. Gauntpy modeled `alpha_ram` and `path_direction_grid` separately
but applied the clear only to the former. The first visitor wrote routes over
whatever stale high nibbles happened to be empty; later escape consumed an old
eastward chain that was geometrically impossible in maze 3 and stopped at its
real wall.

Both display routines now apply the one physical-memory write to the modeled
route-grid view too, and `maze_hide` also performs its previously omitted
non-panel alpha clear. A regression plants the captured `0x38D -> 0x38E`
escape direction and proves the level handoff removes it.

### S-159 · F1 level page did not expose active depth gates

The LEVEL diagnostics page now derives a host-only summary from the immutable
snapshot: fixed/rotation maze selection, level-3 special pickups, level-6
hidden-potion/thief scheduling and current thief odds, post-6 adaptive-food and
bonus-room eligibility, level-12 dragon/trick-9 activation, post-30 treasure
countdown pranks, the generator cap, forcefield profile, and the current
modulo-400/modulo-160 hazard tier. Maze-specific exclusions are shown rather
than presenting every threshold as active in secret or non-treasure layouts.

### S-158 · contest-code hyphen rendered as a zero

The reported screenshot literally displayed `W1YOGNO`: its fourth apparent
`O` was the zero-shaped glyph produced when gauntpy sent `'-'` through the
generic OS large-font ASCII map. That table maps hyphen to index zero, the same
quad used by digit zero.

ROM `name_entry_draw_large_char` 0x4A44A has dedicated arms before the generic
mapping call. Hyphen writes the raw alpha-glyph quad
`0x7C/0xFE/0xFC/0x7E`; backspace similarly writes
`0x1C/0x1E/0xFC/0x7E`. The secret-code and initials writers now use this
game-specific routine, while ordinary OS large text retains its literal map.
Thus the underlying `W1Y-GN0` buffer is now displayed with the required dash;
the final zero still looks like an O in the arcade font.

### S-157 · verifier incorrectly required separately supplied game state

The first verifier reproduced code generation but asked for maze, trick, and
challenge as inputs. The contest form did not need those fields. ROM
`secret_code_build` 0x54C14–0x54C96 interleaves three name-CRC symbols at
positions 0/2/5 with three directly encoded state symbols at 1/4/6 and writes a
literal dash at position 3. Atari could recompute the name symbols and decode
the state symbols from the submitted `XXX-XXX` code itself.

The verifier and batch wrapper now accept only name and code, report whether
the name symbols match, and decode the previous maze, trick nibble, and
challenge. The generated buffer always has `-` at position 3 and never contains
letter O; S-158 records why the gauntpy screenshot nevertheless showed an
O-shaped glyph there.

### S-156 · direct level/maze selection and secret-code result teardown

`gauntpy-play --level N` treated every depth above five as though it selected
maze `N-1`. The ROM has no such mapping: levels 1-5 alone select mazes 0-4;
level 6 enters the EEPROM-backed rotation and later levels advance that
rotation. Direct play now follows the same rotation. The new independent
`--maze 0..116` pins a stored layout without changing level-gated behavior, and
the options may be combined for exact reproductions.

At frames 13028 and 15637 the mugger/thief occupied maze-3 cell `0x38D`,
targeted `0x38E`, and found its live type-2 `0x8000` wall marker.
`thief_move_engine` 0x4EE7A correctly restored the blocked axis. S-160
supersedes the original frozen-state conclusion: the selected route nibble was
not unset, but an impossible stale eastward escape route left behind because
the modeled hidden-alpha clear did not also clear its route-grid alias.

The reported lower-wall shadow gaps likewise are not missing modeled VRAM. In
the supplied state the horizontal run is continuous descriptor `0x723A`; the
visible notches are pixels authored into that ROM tile, with `0x724B` at real
junctions. No renderer mask was added.

The secret result page did contain a real omission. ROM 0x5528A-0x552DA first
clears all 29 editor cells before drawing `REMEMBER YOUR SECRET CODE`; gauntpy
layered the result over the entered name, producing the screenshot's surviving
`ALINSA` fragment. The game-side writer now clears that alpha-RAM row first.
The initial joystick pause is original: `secret_getname` loads
`name_entry_repeat_delay` with 0xA0, after which held input accelerates to one
step every 8-13 frames. A runnable `python -m gauntpy.secret_code_verifier`
checks an entered name/code and decodes the saved maze, trick, and challenge.

### S-155 · documentation/Python naming contract had drifted

A whole-codebase comparison now applies the approved semantic naming policy to
35 one-to-one `GameState` rows: 25 explicit policy names and ten prior
alignments retained. The same pass checks 36 direct Python routine rows and the
40 prior literal-table changes. Source, tests, `doc/`, the book, loader symbols,
generated contracts, and both naming audits now agree.

The two disputed routines were re-audited rather than inherited from prose.
`door_open_start` 0x51E80 is called after key-gated door interactions, builds
the two front records, and always calls `main_open_doors` at 0x51F9E.
`demo_message_show` 0x4C9A2 is called for a 0xFF demo record, draws one to three
lines through OS `draw_string`, and sets the dialog timer; its body contains no
sound or speech call. `secret_check_winner` remains the direct name for
0x4D1A4's objective predicate.

Persisted names are intentionally not compatible. The schema-1 renamed-field
migration and EEPROM renamed-rotation-key lookup have been removed; malformed
or stale shapes follow the existing rejection/default paths. The scripted-run
golden contains no affected field keys.

The audit deliberately retained representation names where there is no
one-to-one object: `MobTable` methods encapsulate several ROM leaves;
player-record fields omit a redundant `player_` prefix; `player_in_maze` is a
polarity-normalized view of `player_tport_phase`; Python lists replace the
sound-ring head/tail words; and merged/decomposed renderer, maze, probe, palette,
and dispatch helpers remain explicitly classified in `ROM_FUNCTION_AUDIT.csv`.
The complete human-readable rename and exception report is
[`NAMING_AUDIT.md`](NAMING_AUDIT.md).
Regressions join the crosswalk to `doc/07`, bind direct Python ports to their
selected symbol/module, bind modeled RAM fields and literal tables to `doc/05`,
reject stale persisted names, and scan all tracked audit surfaces for stale
policy identifiers. The exhaustive totals remain 322 callable rows: 272
complete equivalents, 50 intentional platform/ABI/representation omissions,
and no partial or missing gameplay rows.

### S-154 · complete level/maze setup audit closed four residual gaps

The complete `maze_new_level_setup` body (0x438AE–0x43D8A) and every Python
entry path were audited after the secret-exit and PLAYERSTART fixes. Four net
state differences remained.

LFLAG4 `TrapsRandom` drew no setup value, so type-10/11/12 trap identities never
rotated together as 0x439B0–0x43A8E requires. The 0x43AF0–0x43B5A authored-food
pass was absent, so levels above six never changed one non-secret-maze food to
adaptive picture 0x277B. Random-wall low/current/target fields were initialized
lazily on the first gameplay call rather than during the setup scan. Finally,
the secondary word at 0x90487E was not modeled: level setup could not clear its
bit 0, and an already-seen fake exit could not play repeat taunt 0xA6 once per
level.

All four now run in ROM order after playfield texture generation. Trap markers
and logical types rotate by one shared draw; one uniformly selected type-49/50
food becomes type 49/picture 0x277B; random-wall cursors are ready before play;
and `dialog_once_flags` is reset at level, game, and demo setup and consumed by
the fake-exit dialog path. Schema-1 state dumps default the newly modeled word
to zero. Restoring the authored-food draw also advances the shared RNG before
choose-one/fake-exit selection, correcting the deterministic level-16 outcomes.

The audit also corrected the secret-exit order from S-152: the ordinary
position-table scan precedes challenge generation, so generated secret exits
are live markers but do not enter that table. The caller-side duplicate scan
was removed. Apparent low-slot and transporter-array omissions were
representation differences with equivalent reachable state: transitions
install a fresh `MobTable`, and transporter consumers derive the same ordered
packed slots from live records.

### S-153 · treasure rooms retained solid PLAYERSTART records

Treasure layouts store one to five candidate PLAYERSTART cells. Gauntpy's
`select_player_start_slot` chose one, saved it, and cleared only that record,
leaving every loser as a visible `0x1E0D` MOB and an impassable type-15
collision target.

ROM `maze_scan_objects(-1)` 0x43D8C–0x43EC4 shares its post-selection loser
arm with exit scanning. The chosen start is saved to 0x9049E0 and replaced with
floor; each non-selected start is marked with hpos bit 4 only when LFLAG4 bit 6
is set, and otherwise is also replaced with floor. Treasure rooms do not set
that flag, so none of their stored start records remains live.

The setup helper now processes every candidate and updates both the MOB table
and logical maze before playfield initialization. A ROM-backed regression loads
all eleven treasure rooms and verifies that the saved spawn identity remains
while no PLAYERSTART survives in collision or logical maze state.

### S-152 · secret challenge mazes loaded without generated exits

Mazes 115 and 116 correctly decode with no stored `EXIT`, but gauntpy stopped
after loading that compressed data. The missing `maze_new_level_setup` arm at
0x43C20–0x43D10 indexes the literal 14-word table at 0x57056 by challenge code,
turns each matching type-0x28–0x2D generator into an exit, clears the other
generators in that range, and replaces ordinary types 0x13–0x18 with hidden
potions whose power picture derives from the former monster type.

That game-side setup now runs after playfield initialization and after the
exit-position scan. Every challenge code 0x50–0x5D produces at least one real
logical/MOB/playfield exit in its assigned secret maze, and the round-trip
regression now consumes one of those generated exits instead of calling
`player_exit_sequence` against the player's own slot.

The reported winner-name spacing is not another divergence. A direct MAME
0.289 capture made by calling `show_level_start_screen` 0x44DB4 with a red Elf
matches gauntpy: the ROM deliberately draws padded color and class records as
separate large-text fields at columns 0 and 13.

### S-151 · secret invitation stripped padded large winner labels

The invitation rendered `RED` as small text at alpha column 0, visibly pinning
it to the left edge while `ELF` appeared separately near the center. ROM
0x44FB8 and 0x44FE4 follow fixed-width string pointers and both call OS
large-text API 0x26C. The records are significantly padded: `" RED  "`,
`" BLUE "`, `"YELLOW"`, `"GREEN "` and `"WARRIOR "`, `"VALKYRIE"`,
`" WIZARD "`, `"  ELF   "`. Because the large space quad advances two cells,
those bytes are positioning data rather than cosmetic whitespace.

The game-side invitation writer now sends the literal padded records through
the modeled large-font writer at the ROM's columns 0 and 13. A regression
checks the first visible RED/ELF glyphs at columns 2 and 17 and verifies the
second glyph row, so a small-font or stripped-string reversion fails.

F8 now pauses and resumes only the current treasure/secret-room countdown. The
flag lives on the host, and `tick` gates only `main_treasure_timer`; player and
monster movement, combat, input, and the other main-loop calls continue. The
toggle is accepted only while a bonus-room timer exists and clears
automatically when that room ends.

### S-150 · F1 secret hints hid distinct objectives

The F1 LEVEL page initially reused the cabinet's deliberately vague hint
strings. That made tricks 1–4, 5–6, and 12/14 indistinguishable even though
their ROM consumers are different. It also exposed a stale prose label:
0x50C30–0x50C52 compares trick 1's transporter landing against object type
0x19 (Acid), not a Demon, while trick 4 is the separate corner-transport path
through a secret wall at 0x507B8.

The host page now gives an objective-specific instruction for all seventeen
maze-header IDs, including two food versus two secret-wall shots and separate
no-keys-or-potions, no-food, and no-treasure variants. The data reference,
subsystem reference, maze chapter, and fidelity rules now preserve the
many-to-one hint distinction.

The complete mapping review also rejected two tempting paraphrases. Trick 9
does not test for a hitless dragon kill: 0x52BF0 masks the progress byte with 3,
dragon fire increments it, and dragon death writes 2 unless it is already 1.
F1 therefore reports the literal low-two-bits predicate. Trick 17 is failed by
player-shot contact at 0x4B046 before damage/stun eligibility or the later
shooter/victim comparison, so F1 explicitly forbids every player hit, including
a reflected self-hit.

The adjacent challenge-room audit found no missing completion gate.
`secret_check_winner` 0x4D1A4 implements every 0x50–0x5D predicate, including
the exact counts, five-transporter bitmask, empty-monster scan, and five tasks
with no extra qualifier. The payout additionally requires the winning player
to have reached exit status 2/8; only a completed challenge awards 5,000 points
per coin and reaches `secret_getname`, whose contest-code editor remains gated
by game-settings bit 13.

### S-149 · secret-room testing required waiting through the pacing interval

The live objective is not derived continuously from
`secret_possible_counter`. ROM `maze_new_level_setup` 0x43930–0x43958 samples
that counter once and copies the current maze-header trick into
`secret_trick_id`; changing only the counter after the maze has loaded leaves the
current level unarmed. At the other end, `player_exit_sequence` 0x52B40 checks
the live task and writes `secret_player` before status 8, while
`show_level_start_screen` 0x44DD6–0x44E00 waits for that winner to reach status
2 before selecting secret maze 115/116.

F9 now opens the pacing gate, reruns that exact objective setup for the current
ordinary maze, and applies the normal solo-party cancellation, so entry still
requires performing its real trick and then exiting. From level 6 onward, F10
clears the ordinary task so later player exits cannot replace its selected
`secret_player`, then relies on the same exit animation and transition pipeline
for unconditional entry. Both reject bonus rooms and non-play states. The F1
LEVEL page names the current ordinary maze-header objective even while it is
unarmed, and explicitly suppresses bonus-room or stale tally-transition header
bytes; the README lists both host-only controls.

### S-148 · complete 72-hour behavior documentation audit

All 40 current-branch commits from the preceding 72 hours were compared against
their diffs, issue entries, `FIDELITY.md`, technical references, and narrative
chapters. Movement/probe ownership, narrow-lane response, fake-exit VRAM,
treasure entry, dragon proximity/stun, potion paths, secret-room flow,
demo/legend timing, save-state behavior, stat selectors, and host diagnostics
were already covered or correctly confined to host documentation.

Five residual gaps were corrected. Chapter 9's old random-stocking summary now
matches `maze_addrandompickups`' post-party ordering, signed add/remove behavior,
deferred loot, and level-three special draws; it no longer misattributes
`getrandom(32)` generator spawning to ordinary monster movement. Chapter 10 now
records `player_hurt_speech_timer`'s party-sized reload, acid silence gate, and
per-character second draw. Chapter 13 and `doc/04` now state that movable-wall
destination checks share monster `ray_march_*` geometry. The SCORES color cycle
is corrected from eleven shifts to the ROM's twelve moves over one 16-word
palette, in both `doc/04` and Chapter 15. Chapter 14 now gives the exact host
render-timing boundary: game raster composition/conversion/scale/blit only,
excluding diagnostics, display flip, input/event work, and the limiter wait.

### S-147 · recent corrected behavior documentation audit

The S-142 ROM findings were already present at the appropriate levels:
`doc/04`, `doc/05`, `doc/07`, and Chapters 10/12/14/15 cover poison direction
remapping, the full 0x7000 edge window, thief/mugger wall response, deterministic
host seeding, and render timing/scale. The synthetic evidence boundary and
self-contained fixture provenance were likewise present in `doc/INDEX`,
`FIDELITY.md`, and Chapter 17.

The audit found one substantive omission behind S-146. The references said
that victim movement writes breadcrumbs, but did not state the scheduling
order that makes those writes possible: `thief_setup` chooses the victim and
saves its start/current cell before `thief_timer_set` loads the arrival delay,
so movement during the whole countdown extends the route; deployment uses the
saved old cell and reloads a 0x3C entrance pause. They also omitted
`thief_compute_path`'s unset-nibble behavior: it preserves the prior direction,
which is reset to upward, rather than finding another route. These details now
appear in `doc/04`, the RAM rows in `doc/05`, and Chapter 12.

The host-only S-143–S-145 details remain explicitly synthetic rather than being
mixed into ROM subsystem claims. `doc/INDEX` and Chapter 17 now summarize their
operational guarantees—live-input default, early event arming, F1 queue/timers,
and self-contained F4 provenance—while directing the full format contract to
`gauntpy/scenarios/README.md`.

### S-146 · synthetic mugger spawned with no pursuit breadcrumbs

The `activate_thief` event set an explicit spawn cell and invoked the normal
deployment routine, but normal gameplay schedules that cell at the victim's old
position and spends the arrival delay recording every subsequent victim move
into the low route-grid nibbles. The synthetic shortcut supplied none. At frame
1200 the mugger spawned at slot `0x03C`, `path_grid_get_direction` returned
unset, and `thief_compute_path` retained reset direction zero, targeting row-zero
slot `0x01C` and stopping against its wall.

Scenario construction now arms the victim and arrival countdown immediately,
matching normal scheduling ownership. It finds a cardinal traversable bridge
from the explicit live spawn cell to the player's initial cell and writes that
route through `path_grid_set_low_direction`; ordinary player movement during
the countdown then extends the same route through
`thief_track_victim_move`. The normal deployment, diagonal optimization,
movement probes, cell handoff, and reverse escape-route production remain the
game's implementations. An unreachable requested spawn fails explicitly rather
than creating another inert visitor. The example disables mirroring and places
the mugger at row 1, column 16 above a complete wall row whose sole opening is
column 16, with the player below it. After its 60-frame arrival pause the mugger
advances downward through that forced lane.

### S-145 · synthetic event queue was invisible during interactive play

The F1 panel now has a `SCENARIO` page. For a loaded `.gsc` fixture it captures
host-only immutable rows for the scenario name, source filename, content hash,
live/scripted input mode, and fired/total count. Every scripted event remains
listed: pending entries show their absolute 16-bit target frame and `T-` frames
remaining, fired entries retain their target and action, and an anomalous
unfired event already behind the current frame is labeled `MISSED`. Ordinary
ROM-backed play reports that no synthetic fixture is loaded. The page reads the
attached host runtime and does not add fields to or mutate modeled arcade RAM.

### S-144 · example synthetic maze suppressed all interactive input

The committed `narrow-lane-thief.gsc` declared `input = idle`. The synthetic
controller correctly treated that as a persistent script and rewrote player
one's sampled keyboard word to idle before every tick, making the displayed
maze appear completely non-interactive. The example now uses `input = live`,
and omitted `input` fields default to live host control. Explicit `idle` and
direction values remain available for deterministic scripted runs; the headless
runner is still idle naturally because a fresh `GameState` starts with no
buttons pressed.

### S-143 · declarative synthetic maze fixtures and readable graph scale

`gauntpy-scenario run PATH.gsc` and `gauntpy-play --scenario PATH.gsc` now load
a versioned declarative fixture: manifest fields for the ordinary level-flags
longword, seed, hero, health, maze graphics selectors, and default frame count;
an exact 32x32 one-character grid; optional symbol bindings to any object ID;
and allowlisted absolute-frame events. The initial event vocabulary changes
scripted input or deploys a thief/mugger from a named empty cell through the
normal game-side routine. It cannot execute arbitrary code.

Construction uses the existing maze placement, MOB creation, forcefield, door,
exit, playfield/color-RAM, player-spawn, and info-panel writers. Synthetic
provenance remains host metadata rather than a modeled RAM field. F4 embeds the
normalized complete `.gsc` content, SHA-256, source filename, persistent input,
and fired-event indices at the dump root; resume verifies the hash and restores
pending events without needing the source file.

These fixtures are explicitly non-evidence. They can minimize a reproduction
and motivate a ROM/MAME trace, but a result observed only in one cannot become
a fidelity invariant, technical-document fact, or book claim. The committed
format guide and methodology chapter carry that boundary.

The PERFORMANCE graph now also reserves a left axis and labels zero, midpoint,
and ceiling in milliseconds. Its ceiling rounds upward in ten-millisecond
steps, so both the values and the 16.67 ms budget line have a readable scale.

### S-142 · captured mugger/edge stalls, poison wobble, seed controls, and timing graph

Frame 3876 on level 16 / maze 15 captured a mugger at `(241,127)` trying to
enter slot `0x12F` between the wall flanks at `0x12E`/`0x130`. The shared
three-cell probe correctly returned the right flank, but gauntpy stopped there.
`thief_move_engine` 0x4F1C4-0x4F2C2 tests that high-bit collision, compares the
perpendicular distance, and moves H one pixel away from the flank before probing
again. The mugger now centers to X=240 and proceeds down the lane instead of
remaining in its compact blocked pose indefinitely.

Frame 51368 on level 20 / maze 19 captured the Elf at `(491,320)`, slot `0x29F`,
beside the non-wrapping right edge. Down correctly hit left wall flank `0x2BE`,
but the automatic response from S-139 tried to center at X=492 and was rejected
by gauntpy's port-only 208-pixel screen span. The ROM compares the MOB anchor,
not its full 24-pixel box, against literal H window 0x7000 (224 pixels). Restoring
that gate permits the response and the following Down input enters the opening.

Poison food/potions already loaded and decremented the 0x4B0-frame word at
0x905F48, but its only gameplay consumer was missing. In normal play,
0x4A8B8-0x4A8EA uses `(frame_counter & 0x30) + input_direction_nibble` to read
the literal 64-byte table at 0x4A4FA and replaces only the active-low direction
nibble. Holding Up therefore alternates Up+Right, Up, Up+Left, Up across the four
phases while Fire/Magic remain untouched; the timer's final decrement disables
the remap immediately.

The playable host again defaults to seed zero for reproducible runs.
`--seed 1234` chooses an explicit 16-bit stream and `--seed random` requests one
host-random power-on word; neither path reseeds later. The F1 diagnostics also
keeps 120 host-only render samples, reports a rolling ten-frame average, and
adds a PERFORMANCE graph with the 16.67 ms budget line. This supersedes S-141's
host-random default while preserving its finding that the ROM never initializes
the seed itself.

### S-141 · forcefield hurt flash, fresh-run RNG, and render timing

Forcefield contact subtracted the correct health and armed its looping sound,
but did not flash the hero. The missing instruction was at the end of the same
ROM branch: after damage, dialog, and sound-timer work,
0x4AAFC-0x4AB06 writes 0x12 to `hurt_cooldown`. VBLANK
0x401DE-0x40304 then steps 0x12→0x0C→0x06→0 and copies the
player-position/character-specific hurt words into live MOB color RAM. The
Python branch now writes that game-side timer, so continuous forcefield contact
holds the first hurt color and leaving the beam completes the flash cycle.

Fake-exit selection itself was already the ROM path: `maze_scan_objects(0)`
calls `getrandom(exit_count)` at 0x43E2E, keeps that indexed exit real, and sets
hpos bit 4 on every loser when LFLAG4 bit 6 is active. Fresh gauntpy processes,
however, always initialized the ROM's otherwise-uninitialized `random_seed`
word to zero, so the complete pre-selection draw stream and its result repeated
on every launch. The playable host now supplies one random 16-bit power-on
value, then leaves the ROM LCG to free-run without reseeding. Explicit
`build_state(..., rng_seed=...)` remains deterministic for tests and replay;
level-16 regressions prove different initial words choose opposite real exits.

The F1 value was pygame Clock cadence (`get_time()`), so a healthy 60 Hz host
could report only 16/17 ms regardless of rendering cost. `HostShell.present`
now times the game raster's composition, conversion, scale, and window blit
directly with `perf_counter`, before drawing the diagnostics panel. The field is
named `RENDER` and excludes the frame limiter, input wait, diagnostics panel,
and display swap.

### S-140 · dragon stun never cleared on proximity-entry events

Frame 52867 correctly captured `dragon_state = 2`, but gauntpy treated that bit
as permanent until another potion. The main handler does freeze path, pose, and
fire while stunned, and there is no stun countdown. The missing owner was
`dragon_player_proximity` (0x549EA): after confirming that current entered the
wrapped head-column -4..+5 / row -5..+4 rectangle from a zero or outside
previous cell, its 0x54AD0 arm clears state bit 1 and plays sound 0xD5.

The Python helper had collapsed the two-cell contract to one point, used an
incorrect ±9/±5 box, handled only sleeping wake, and was not called from
ordinary player movement. It now preserves previous/current geometry, receives
every player move, starts/reverses sleep-wake state, and clears stun. Shot
handlers already call proximity before `dragon_shot_hit`; with the missing arm
restored, the first shot at the captured stunned dragon changes state 2→0 before
hits 6→7. The dragon therefore resumes posing, locking, and firing instead of
remaining harmless through the rest of the fight.

A second potion is a separate control path: it clears stun, sets bit 0, and
writes -49, reversing toward sleep. That count stops at zero until another
proximity entry starts +49; it does not automatically complete a two-part wake.
Regressions cover rectangle edges/wrap, outside→inside versus inside→inside
movement, direct player-move wiring, first-shot unstun-before-damage, and both
potion transitions.

### S-139 · narrow-lane response, treasure entry, dragon stun, and frame time

Three complete F4 captures exposed a missing movement path. Frame
8945 in level 16 / maze 15 blocks Down at `(365,223)` between wall-marker slots
`0x1F6`/`0x1F8`; frame 15793 in level 17 / maze 16 blocks Down at `(299,463)`
between `0x3D2`/`0x3D4`; and frame 24137 blocks Up at `(235,352)` between
`0x2AE`/`0x2B0`. In every case the center cell is empty and the two flanking
walls are 32 pixels apart.

`probe_up`/`probe_down` call `tile_lookup_core` for the center and both flanks;
its high-bit wall arm at 0x42688 rounds each marker's live H word and subtracts
four pixels before applying the strict `< 0x7C0` comparison. Consequently each
lane has one clear hero anchor: X=364, 300, and 236 respectively. The prior
analysis stopped there. The blocked-wall arms at 0x42108-0x421B8 and
0x4233C onward round the requested axis to a one-pixel response and nudge away
from the obstructing flank. Gauntpy omitted that response and forced manual
alignment. Holding the requested vertical direction now automatically centers
all three captured heroes and enters the gap on the next frame. The older
frame-10310 X=41 case likewise centers to X=44 in three frames.

The pre-room tally conclusion was also wrong. Although the image has an
already-zero branch from 0x4A77A to the tally routine, the live scheduler reaches
zero by decrementing `1 -> 0` and immediately calls `show_level_start_screen`,
which interleaves the room without a tally. An ordinary level cannot start with
zero through that path. Direct starts and historical snapshots can expose the
residual state, so gauntpy now preserves the reachable outcome and reserves the
visible tally for the treasure room's exit/timeout.

Super Sorcerer `STUN` remains a reveal rather than a persistent freeze:
0x415AC-0x415DC clears the phase flags/high animation state, and later dispatch
resumes the idle cycle. Dragon potion state is different. Frame 52867 has
`dragon_state = 2`, so the main handler gates animation, breath, and shots.
S-140 supersedes the former conclusion that only another potion releases it:
proximity-entry events, including the first shot at the dragon, clear stun.

The F1 overview also gained a host timing field beside the arcade frame number.
S-141 supersedes its original whole-frame cadence measurement with the actual
game-raster render duration. The measurement stays in the immutable host
snapshot and never enters `GameState` or modeled video RAM.

### S-138 · fake-exit VRAM removal and disputed ROM behaviors

On level 16 / maze 15, stepping on a fake exit made its artwork disappear.
The collision branch at 0x513DA-0x51424 calls
`moblist_remove_and_clear` at 0x51404 but never calls `pf_replace`; gauntpy
incorrectly coupled that MOB removal to `clear_cell_descriptor`. Fake-exit
contact now removes only the collision record, preserving the exit descriptor
and visible illusion while still showing first-encounter record 30 and
assigning the Don't Be Fooled objective byte.

One related report was verified as original behavior. Potion `STUN` is not a
persistent Super Sorcerer freeze:
0x415AC-0x415DC reveals every phasing target in the on-screen cull rectangle,
clears its flags/high animation state, and skips its remaining potion-frame
work; later passes resume the idle cycle at 0x4112C and may fire at 0x41142.
Off-screen phasing Super Sorcerers remain invisible. Regressions cover the
fake-exit descriptor, multi-target reveal/culling, and resumed firing. S-139
supersedes this entry's former pre-room-tally conclusion.

### S-137 · player movement integrated multi-pixel axes one pixel at a time

Gauntpy split every ordinary 1–3 pixel player axis into one-pixel probes and
kept any clear prefix before a later substep blocked. The ROM never does this:
`player_try_move_core` adds the complete D6 speed word once, probes the proposed
endpoint, and either retains or rolls back that whole axis before processing
the next one. Its only `D6=0x80` moves are explicit recursive collision-response
calls with separately constructed direction flags.

*Corrected by S-133: 0x426D4/0x4270C test the adjacent cell and both vertical
flanks, and wall arms keep an even-pixel retry.* The workaround also concealed
a probe-family conflation. The private
`probe_left`/`probe_right` at 0x426D4/0x4270C inspect one adjacent cell, while
private `probe_up`/`probe_down` inspect a three-cell forward row. They share
`tile_lookup_core` geometry with, but are not aliases of, the public generic
`mob_probe_*` leaves used by actors such as the thief. The private Down boundary
also tests the proposed signed V word in row 31, allowing Y=496 before rejecting
the wrap; it does not return the generic `0x0400` sentinel.

The mover now retains `active_mob_ids[player]` as probe origin, resolves the
complete H word before V, commits both words at the common migration tail, and
keeps ordinary blocked axes all-or-nothing. Horizontal and vertical rollback,
private horizontal flank ownership, the signed bottom boundary, the reported
maze-16 lane, cell migration, movable-wall cadence, and all three recorded demo
actors have regressions. A fresh MAME 0.289 all-actor trace confirms the third
demo actor reaches the exit from `(310,45)` and retires with the same stream
positions after the private-probe split.

### S-136 · complete state dumps could not resume play

F4 wrote all modeled fields to JSON, but the host had no inverse operation and
serialized the thief path grid as an opaque `bytearray(...)` repr. The runner
now accepts `--load-state PATH`, reconstructs `GameState`, `Player`,
`InfoPanel`, `MobTable`, RNG, decoded maze, tuple-keyed maps, sets, tuples, and
the path-grid bytearray, then enters the ordinary frame loop without running
boot or level setup. New dumps encode bytearrays as hex; the loader safely
accepts the earlier schema-1 repr form so already captured troubleshooting
states remain usable, and explicitly migrates the four game fields added since
schema 1 first shipped. It rejects unknown schemas and other mismatched state
shapes instead of manufacturing defaults.

Two independent loads of a real level-1 snapshot advance identically under the
same input, including player/MOB positions, RNG, playfield RAM, and alpha RAM.
Direct-start options are mutually exclusive with `--load-state`; host scale and
first-encounter suppression remain presentation/testing choices. A resumed
snapshot also disables external EEPROM writes, preventing a historical timer,
high-score table, or rotation value from rolling back a newer local EEPROM.

### S-135 · maze-16 narrow wall lane matches the ROM

The frame-10310 capture reproduces at level 17 / maze 16 with the Elf at
`(41,288)`, slot 579. Up probes the empty cell 547 plus wall flanks 546 and 548;
the corrected anchor of wall 546 is within the strict `0x7C0` H/V window, so
gauntpy blocks the move.

This is not a stale MOB or widened Python collision. Direct execution of
`probe_up` (0x425D0) and `tile_lookup_core` (0x42648) against the captured
picture/H/V arrays returns doubled wall slot 1092 with carry set, exactly as
gauntpy does. The two wall collision anchors are 32 pixels apart, leaving one
integer hero anchor, X=44, that clears both strict comparisons. The captured
powered Elf reaches it through the ROM speed cadence with Right, Right, Left,
then moves Up from `(44,288)` to `(44,285)`. No collision widening was made; a
regression preserves both the reported block and the reachable escape.

### S-134 · ROM/Python callable implementation gaps are closed

The exhaustive 322-entry crosswalk now classifies 272 callable entries as
complete Python equivalents and 50 as intentionally omitted hardware, ABI,
dead-code, C-runtime, or representation boundaries. No live entry remains
missing or partial.

`player_hurt_speech_timer` now follows 0x49A98's predecrement, randomized
active-party reload, acid silence gate, and literal per-character sound banks.
`maze_addrandompickups` now consumes the guaranteed hidden-potion countdown,
applies the solo-character/multiplayer/difficulty and spawn-bonus adjustments,
performs the ROM's forward-only random food-removal sweep, restores escaped
loot, and runs the level-three special-pickup draws after party placement.

The thief's 0x4E7FC route test now handles learned transporters and its
player-index-4 corner transition. Movable walls share the ROM ray-march
geometry instead of player probes. Level setup calls the new arbitrary-slot
`scroll_to_slot`. The SCORES cycle was rechecked and its existing full
16-word rotation was already exact: `moveq #0xB` plus the signed loop executes
twelve moves, not eleven.

### S-132 · secret-room invitations, hints, and direct triggers were incomplete

The secret challenge lifecycle selected maze 115/116 and could complete its
round trip, but `show_level_start_screen` left the 600-frame invitation curtain
blank. ROM 0x44F7E-0x450F8 writes `SECRET ROOM`, the winning player's color and
character, the two-line achievement message, both countdown fields, and the
task-specific qualifier from the 14 records at 0x573D4. Those are now literal
game-side alpha-RAM writes.

The separate `secret_need_hint` latch was produced by secret-wall and dragon
rewards but never consumed. `level_splash` 0x4C04E-0x4C108 writes `TO ENTER
SECRET ROOM:` between levels, uses the selected upcoming maze header's trick
when it is currently eligible (including the level-12 dragon gate), otherwise
chooses one of the 17 ROM hint strings, then clears the latch. It does not infer
the hint from the level just left.

The trigger audit also restored three direct `secret_player` writes: ordinary
transport into an exit (trick 3, 0x50916), corner transport through a secret
wall (trick 4, 0x507B8), and pushing a movable wall into an exit (trick 10,
0x42846-0x42A1A). Tricks 1-4 and 10 are completion-only producers and do not
increment `secret_tricks_flags`; the five-transporter challenge 0x56 remains
the distinct pad-bitmask consumer. Clearing the corner-transport wall now
unlinks its marker while retaining H/V geometry, preventing a stale depth-chain
link when the player occupies that cell.

### S-131 · character stat-table selector audit

Direct disassembly and raw ROM reads verified all five requested stat families
against their gauntpy consumers. No behavioral selector was wrong:

- Shot Power is low-byte bit 4. `resolve_shot_hit` reads
  `shot_damage_base_tbl`/`shot_damage_rand_tbl` at 0x596B6/0x596C2 using
  character 0-3 or character+8 when powered; supershots override damage with 3.
- Shot Speed is bit 3. `main_handle_shots` reads the signed X/Y tables at
  0x576E2/0x57792 using `character*8 + direction`, plus 0x28 entries when
  powered. A misleading `_VEL_SHOTPOWER` name and test title were corrected to
  Shot Speed; the implemented bit and values were already right.
- movement Speed is bit 0. `main_move_players` selects character or character+4
  from parallel tables 0x580A8/0x580B8, including their per-frame +0x80 cadence;
  mazes 0x73+ intentionally bypass them with fixed 0x100.
- Armor is bit 1 and selects the protected rows of each applicable incoming
  damage table: +0x20 entries in contact table 0x57A2E, +4 entries in monster
  shot table 0x596CE, and +4 longwords in forcefield table 0x5813C. Death's
  accumulator likewise selects its protected 3-point entry instead of 4.
- Fight Power is bit 2. `mob_collision_test` indexes hand power 0x5B7D4 and
  generator power 0x5B7EC by `character + 4*powered`. Its separate random range
  at 0x5B7E4 is indexed by cabinet player position, not character.

Cross-character regressions now protect the damage/velocity independence and
all eight normal/powered melee base selections.

### S-130 · potion flash and special-target magic paths were absent

`main_handle_potions` consumed inventory and ran the 28x16 effect matrix
immediately, but omitted several parts of the ROM path. At 0x47084-0x47098, drinking
or shooting a potion loads color 3 of the triggering player-position palette
into the 0x90401E latch. VBLANK copies that word to playfield color RAM 0x910510;
the next main-loop pass restores 0x90401E from the ordinary floor-color word at
0x904020. Gauntpy now models both RAM words and the one-field color-RAM write, so
the screen flash comes from authoritative playfield color state.

The same handler calls `dragon_any_segment_near_screen` before the ordinary MOB
scan. A visible active dragon gains stun bit 1; a second potion clears stun,
sets wake bit 0, and loads animation counter -49; a potion during wake starts or
reverses the 49-frame wake animation and plays sound 0xD5. Direct Unicorn
execution of ROM 0x46FEA confirmed those exact state/animation results and the
player-0 flash word 0xFF00.

The scan is an alternate `monsters_everything` pass, not an extra call before
ordinary monster updates; survivors therefore cannot act again on the potion
frame. It also has pre-matrix arms: magic sets an idle Acid puddle's
attack/stun phase and reveals a phasing Super Sorcerer, clearing their animation
state rather than removing them. A subsequent eligible Acid hit reaches its
zero matrix entry and destroys it. These paths now run before the literal
matrix. The matrix selector now also keeps `potion_player` as player/shot
provenance and reads the character separately, as 0x41588-0x41662 does. The
per-character outcomes were otherwise already correct: normal
Warrior/Valkyrie magic only weakens a full-tier Ghost, Wizard and Elf destroy
ordinary monster rows outright, and Elf demotes rather than clears a top-tier
generator.

### S-129 · F5 left the level-start splash permanently opaque

The immediate skip loaded and spawned the next level, then zeroed the shared
UI timer without running the timer-expiry teardown. The `LEVEL:` alpha words
therefore had no remaining owner that could clear them. F5 now mirrors the
normal expiry order: load the maze without players, run `maze_show`, then
spawn the surviving party and clear the host-side pending marker.
**Superseded by S-176:** F5 now leaves the normal splash timer running and
reaches that expiry order only after the visible hold.

### S-128 · live troubleshooting required replaying whole levels

The host now provides three explicit non-arcade shortcuts. F5 computes the next
level/maze through the cabinet rotation and preserves inventory. **Superseded
by S-176:** it now loads behind the ordinary `LEVEL n` curtain and respawns the
active party when the normal hold expires. F6 and F7 add
one key or potion to the selected host player and call `player_inv_update`, so
the authoritative counters and modeled alpha-RAM display remain synchronized.
Inactive players and non-gameplay level skips are rejected with a terminal
message rather than silently mutating partial state.

### S-127 · troubleshooting had no complete live-state capture

The F1 panel deliberately presents compact immutable projections, but that is
not enough to reconstruct a one-frame collision divergence. F4 now atomically
writes every modeled `GameState` field to a timestamped JSON file in the
Git-ignored `traces/state-dumps/` directory and prints its path. The serializer
includes slot-backed `MobTable` arrays, dataclass state, non-string-keyed maze
maps, RNG state, and all modeled display memory. It is host-only and read-only.

### S-125 · thief collision waited for its sprite origin to enter a wall

On level 16 / maze 15, a player at `(12,304)` can draw the thief east through
the one-cell pocket beside the wall at packed slot `0x262`. Gauntpy derived the
thief's candidate cell from its uncorrected sprite origin and did no collision
work until that point crossed X=32. The 24-pixel thief therefore advanced to
X=28, visibly buried itself in the wall, retained the stale open-cell MOB slot,
and became difficult or impossible to hit while blocking the pocket.

Direct ROM execution of `thief_move_engine` (0x4EE7A) with the maze-15 records
keeps the thief at X=12. Each axis first writes the proposed native H/V word,
then calls `thief_probe_axis` (0x4EE0A) with the generic three-cell
`mob_probe_*` callback. The live-anchor overlap detects slot `0x262` before the
sprite origin crosses the cell boundary. Clear space keeps the full 3/4-pixel
step; an overlapping occupied candidate consumes that axis, with its object
handler deciding player/item/transporter effects. The final 0x4F4A2 tail
computes the record's new slot with the same +12 H / +8 V body bias used by the
other dynamic MOB movers.

The thief/mugger mover now follows those rules, shares the generic probe without
the player's deferred-item policy, and migrates its MOB record from the biased
live anchor. A ROM-backed maze-15 regression protects the reported coordinate.
The host diagnostics font also increased from 11 to 12 pixels (heading 13 to
14), with an 11-pixel row pitch that still fits the complete overview at native
panel height.

### S-124 · level-1 top wall used transient row-zero MOB contents

The first live frame reassigns reserved MOB slots 1-16 from their setup-time
wall markers to the fixed shot/effect channels. The upward player probe then
treated those cleared slots as open floor, letting the hero rise from the ROM's
Y=16 limit to Y=10. At that depth, up-right movement could target reserved row
zero and become stuck instead of sliding along the wall.

The ROM does not inspect row-zero occupancy from a row-one player.
`player_try_move`'s internal `probe_up` (0x425D0-0x425DE) detects every doubled
row-one slot with `D2 <= 0x007E` and compares the proposed full V word against
`0xF080`; the hero's encoded 3x3 size bits make the next step above Y=16 block.
Gauntpy now models that coordinate boundary independently of the transient
fixed-channel pictures. A full-frame level-1 regression holds Up into the wall,
then Up+Right, and verifies the Y=16 stop and lateral slide.

### S-123 · diagnostics navigation order and game-panel frame overlay

Diagnostics page navigation now follows F2 = previous and F3 = next, matching
the panel legend. The decimal host frame counter has moved entirely to the F1
overview and is no longer composited over the arcade player-status area.
`PAUSED` remains the sole host marker on the game raster.

### S-122 · diagnostics exposed only one fixed overview

The F1 panel now has nine host-owned pages: overview, player input/runtime,
decoded demo records, level flags and timers, actor counts plus a raw selected
MOB inspector, thief/dragon AI, display-memory state, audio queues, and events.
F2/F3 page through them and brackets select occupied MOBs. The rolling event
history is derived from consecutive immutable snapshots while the panel is
open; no game-loop call or simulation producer was added.

### S-121 · diagnostics used Pillow's tiny bitmap font

The host panel now uses an anti-aliased system monospace face (Consolas on
Windows, DejaVu Sans Mono or Menlo elsewhere, with Pillow's scalable default as
a final fallback). The native panel is 320 pixels wide and player state is
compacted to two rows each, preserving the complete display at scale 1 without
scaling the glyph raster.

### S-120 · completed demo actors started playable level 2

When the third recorded actor finished its exit animation,
`players._status8_complete` ran gauntpy's normal immediate level-handoff helper.
That committed the demo's computed `level_next = 2`, loaded the next maze, and
respawned the three attract actors under keyboard control. The ROM instead
leaves the non-bonus transition to `main_start_game`: its 0x480B6 DEMO arm
waits for shared effect slots 13-16 to clear, calls `player_resetall`, closes
the dialog, and clears `attract_timer`. `main_attract` then advances from DEMO
to LEGEND later in the same frame. The port now preserves that ownership and
the completed puppet party cannot enter normal play.

### S-119 · playable host defaulted to 2x scale

The `gauntpy-play` CLI and `HostShell` now default to 4x game scaling.
`--scale` continues to override it, and the diagnostics panel remains unscaled.

### S-118 · diagnostics text inherited the game scale

The host initially scaled the complete 240x240 diagnostics raster by
`--scale`, making its small text blocky and consuming unnecessary width. The
game remains scaled normally, but the panel now keeps a fixed 240-pixel host
width and renders its font at native resolution; only its background height
extends to match the scaled game window.

### S-117 · host diagnostics shared the arcade alpha panel

The requested `MAZE nnn` and `P# x,y` diagnostics had been written into rows
27-28 of modeled alpha RAM, making host inspection modify arcade-visible state.
A toggleable F1 side panel now captures an immutable post-frame snapshot and
renders it with a host-owned PIL surface. It exposes mode, level/maze, camera,
RNG, IT owner, timers, demo pointers, MOB counts, and all four player records
without touching simulation or video RAM. The old alpha diagnostics were
removed; the game compositor remains the original 336x240 raster.

### S-114 … S-116 · demo potion, IT state, and movable-wall cadence

- **S-114:** `main_handle_potions` always read `debounce_shift_magic`, so the
  demo's active-low Magic bit at the current `demo_ptr` was never seen. The ROM
  branches at 0x47012: normal play matches the debounced `0x1C` edge, while any
  nonzero game mode tests bit 0 of the current demo record directly. The Elf now
  spends the potion, clears the on-screen monsters through the ordinary potion
  matrix, observes the resulting dialog pause, and reaches the exit.
- **S-115:** two independent IT paths were missing. `game_vblank`
  0x40328-0x4037A alternates alpha-color palettes 12-15 every 16 frames, flattening
  their three visible colors to color 0 and then restoring the ROM ramps; those
  modeled color-RAM writes now make the `0xB000 | player<<10` label flash. Player
  collision at 0x41DAC-0x41DEC also transfers `player_it` when the current holder
  runs into another hero and stuns the recipient for 0x40 frames. The recorded
  tag therefore moves the label from the red Wizard to the blue Elf.
- **S-116:** no movement change was made. Direct ROM execution and a fresh MAME
  0.289 RAM trace agree that the opening movable wall advances one pixel on a
  blocked push frame while the base Elf advances two pixels only when the
  collision gap permits it. The resulting 0/2-pixel hero cadence is original
  game state, not a Python interpolation defect; a regression protects the
  paired player/wall sequence.

### S-112 … S-113 · demo transporter timing and incomplete attract pages

- **S-112:** `tport_player_move` omitted the first-encounter dialog call at
  0x50840-0x5084C after selecting an ordinary transporter landing. In the
  attract demo that 150-frame dialog freezes `main_move_players` and the ROM
  script while the transporter animation continues outside the dialog-gated
  world band. Without it, the remaining LEFT record expired during the
  dissolve, leaving the Elf at `(92,256)` and preventing the recorded route
  from reaching the exit. The game-side dialog write is restored. A follow-up
  found that the runner's former `--no-first-encounter-messages` option could
  suppress this timing-critical dialog. S-172 removes that non-ROM option
  entirely. The actual `play.bat --attract` configuration follows the fresh
  MAME 0.289 command boundaries from the `(92,240)` landing through the exit.
- **S-113:** the rules legend transposed five of six `alpha_clear_rect`
  arguments, erasing labels and the first status-panel column instead of
  revealing maze-103 item art. It also omitted the centered LEGEND heading,
  used normalized spellings instead of ROM `DESTRUCTABLE`/`MOVEABLE`, and
  flattened the three text palettes. The monster page omitted the complete
  42-cell table at 0x5A56E: duplicated creature labels plus the Fight/Shoot/
  Magic `NO`/`YES`/`STUN` matrix. Those modeled alpha-RAM writes now follow
  0x4CDB8/0x4CFDA exactly. The SCORES page's top opaque boxes also began one
  row too high; rows 1-13 are opaque while row 0 remains maze-103 scenery,
  matching MAME 0.289.

### S-111 · maze-17 `(16,10)` seam report matches the ROM

No behavior change was made. With the live wrapped camera, gauntpy and direct
ROM execution agree at pixel `(16,10)`: left/right move to X=14/18, down moves
to Y=12, and up remains at Y=10 because the top wall blocks it. Interpreting
the reported Y as native/upward (screen Y=486) also matches for all cardinal
and diagonal inputs. Moving toward a wall may leave the sprite visibly closer
before the next frame blocks because collision compares corrected MOB anchors
with a strict 0x7C0 overlap and applies horizontal motion before vertical; that
is not evidence of a separate L/R seam defect at this coordinate.

### S-107 … S-110 · top-edge movement, Super Sorcerers, and special potions

- **S-107:** maze 17 at player pixel `(268,15)` reproduced a Python-only
  lateral block against the reserved row-zero wall. The original repair
  suppressed the generic probe's upper flank near rows 0–1. **Superseded by
  S-137 and S-133:** the private player horizontal probe applies the same
  row-2 upper-flank threshold as the public family and retains the live record
  slot as its origin.
- **S-108:** the same investigation found the narrow-passage boundary mismatch:
  `player_try_move_core` keeps `active_mob_ids[player]` in D2, while the port's
  one-pixel integration re-quantized the corrected sprite origin into reserved
  row zero. Intermediate probes now fall back to the live record for slots
  0–31, preserving both ROM boundary behavior and the established one-pixel
  integration that prevents high-speed wall skipping. The shipped demo retains
  its prior port-side top-flank behavior because that is required to preserve
  the independently captured MAME maze-102 route and transporter landing.
  **Superseded by S-137:** primary probes no longer derive intermediate cells;
  private probe ownership and the full-axis transaction match the ROM directly.
- **S-109:** Super Sorcerer placement derived its start cell from the player's
  `x>>4`, shifting a correctly placed hero one cell left, then materialized the
  sorcerer without the ROM's four-pixel H correction. It now starts from
  `active_mob_ids`, writes destination H as `column*16-4`, preserves only the
  low six H/V bits at 0x5FF2C, and performs the literal eight-neighbour crowd
  scan. Cardinal and diagonal placements now match ROM execution and face their
  shots back along the chosen line.
- **S-110:** hidden potion type 61 was always converted into an inventory
  potion. The ROM decodes `(picture-0xA728)>>2` and first offers permanent power
  ID 0–5; only an already-owned power falls through to a potion (when inventory
  has room) or a solo 100-point award. The six stat powers and their sounds now
  apply, and `player_inv_update` writes the matching icon at the exact ROM
  columns 40, 39, 32, 31, 30, and 29.

### S-101 … S-106 · transportability, dragon/IT presentation, and maze diagnostics

- **S-101:** corner transport had stored the landing cell as
  `player_tport_type`, but the ROM clears that word at 0x5015C. The zero selects
  0x5078E's `pf_replace(landing, floor)` branch for ordinary 0x8000 wall
  markers. Transportability can now land on and erase those walls while leaving
  forcefield hubs and boundary cases protected; logical maze state, the MOB
  marker, and descriptor VRAM change together.
- **S-102:** `_probe_candidate_blocks` had bypassed collectible cells before
  `squeeze_through_check`. The ROM tests transport first, so a transportable
  player skips most adjacent items instead of collecting them. An item in the
  actual landing cell still goes through the relocation interaction and is
  collected.
- **S-103:** counted dragon hits changed paths but omitted 0x541E8-0x5422A's
  primary-segment hpos rewrite. Hits 1-2, 3-5, and 6-8 now select live MOB
  palettes 8, 7, and 6 before the ninth hit kills the dragon.
- **S-104:** maze 18, used by the direct level-19 runner start, genuinely
  decodes four IT creatures at slots 239, 327, 451, and 840. This is ROM maze
  content, not duplicate spawning. The separate display bug was real:
  `player_it_label_set` writes `0xB000 | player<<10`, not the ordinary
  player-text attribute, restoring the bright label.
- **S-105:** tight passages on the reported level-20 and level-22 areas exposed
  a collision-model shortcut: pictures with bit 15 set were rounded from their
  packed slot rather than their live H/V words. The 0x407EA-0x40820 and
  0x42688-0x426CE branches round the live words, which retain deliberate door
  and item placement corrections. The modeled probes now do the same.
- **S-106:** the bottom of the status panel now receives `MAZE nnn` and the
  first active player's `P# x,y` pixel coordinates. These requested diagnostics
  are explicit non-arcade content, but are written through modeled alpha RAM
  rather than composited as gameplay-looking renderer text. **Superseded by
  S-117:** they now live in the separate read-only host panel and no longer
  modify alpha RAM.

### S-100 · treasure rooms retained the ordinary panel header

`setup_infopanel` now follows its maze-number branch at 0x45314. It always
clears the first seven rows of the 13-column status panel, but only mazes below
0x68 rebuild the GAUNTLET II dungeon glyphs and `LEVEL n` field. Treasure and
secret rooms instead write the ROM 0x5758E descriptor: `TIME:` at alpha column
34, row 1, above the existing large countdown. This removes the stale logo and
level number shown by gauntpy while preserving the player blocks below.

### S-95 … S-99 · continue, dragon, thief-return, runner, and reported nonbugs

- **S-95:** the continue prompt drew its literal `WITHIN    SECONDS` line but
  omitted `main_attract`'s 0x44984-0x449B6 full-second writer. The live
  `attract_timer / 60` value now updates alpha column 13, row 14 as a two-digit
  field.
- **S-96:** the dragon collision retry discarded
  `dragon_shot_hitbox_adjust`'s tagged result after testing the moving head.
  Successful head overlaps now retain the post-shift `0x0800` tag consumed by
  `dragon_shot_hit`, so open-mouth hits increment `dragon_hits`. The close-range
  breath also honors its live `mob_vpos = 0x12` 3x3 size instead of being forced
  through the ordinary projectile 2x2 asset geometry.
- **S-97:** deterministic mugger/thief escape reaches the recorded start cell,
  clears the MOB, and resets both current-slot fields; the reported frozen
  actor was not reproducible through that ROM path. The related real omission
  was `maze_addrandompickups`' 0x44166-0x441A6 next-level return: escaped mugger
  food and thief loot are now placed through the ROM's random empty-cell walk,
  including encoded multiplier-bag value restoration.
- **S-98:** direct `gauntpy-play` now defaults to the Elf. `--character` remains
  available for selecting any of the four classes during testing.
- **S-99:** the treasure countdown position itself was verified: setup and the
  live timer both call OS large decimal at alpha column 34, row 2; a
  space-padded one-digit value begins two cells later by design. S-100 records
  the separate surrounding-header omission. Holding Fire against a wall still
  selects and advances the shooting table before each shot; a regression uses
  the hero's real `cell_x - 4` geometry and protects those visible frames.

### S-93 · death/continue lost the player spawn record

`maze_scan_objects(-1)` now selects and stores `maze_player_start_slot`
(0x9049E0), removes that marker just as `pf_replace` does, and
`player_start_inner` reuses the saved cell for first starts and post-death
continues. A failed loaded-maze placement is no longer finalized into an active
player with MOB slot zero. Successful continues rebuild the hero picture,
tracking words, and snap the camera so the player is immediately visible.

### S-94 · dragon wall/flame report confirmed as ROM behavior

No behavior change was made. `dragon_choose_move_direction` 0x53E4A tests both
leading footprint cells and skips the candidate at 0x53FE0-0x54044 when either
picture is the `0x8000` wall marker. Because target/distance publication happens
after those probes, a player approached through that wall does not establish the
close-range flame lock. A regression now protects this ROM ordering.

### S-88 … S-92 · exit, treasure, idle-door, and thief-route regressions

- **S-88:** moving exits now rebuild their 0x8001 marker H/V/link words from the
  destination slot (0x52984-0x52A32), so a later exit dissolve uses the new
  location rather than copied coordinates from the old slot.
- **S-89:** treasure-room entry now writes the ROM 0x572C6-0x57325 title and
  instruction page, including both initial countdown fields.
- **S-90:** `main_treasure_timer` writes the live large countdown at alpha
  column 34, row 2 on every full second (0x4D2FC-0x4D32A).
- **S-91:** the common post-spawn level tail now calls `thief_setup` and clears
  `idle_timer` at the ROM's 0x4835E/0x4836A sites, so timed doors are re-armed
  on every level.
- **S-92:** player transport now records the victim's forward/reverse transporter
  route; `thief_enter_tport` follows the two-stage route lookup at 0x4FAD4,
  creates the destination placeholder, and the transition completion repairs
  the reverse path before recomputing the next cell. `main_thief_anim` also
  honors the 0x4E900 transition-timer gate, so the thief cannot move while its
  dissolve is in flight.

### S-87 · half-width large glyphs were forced to two cells

`render_large_glyph_register` tests the right-hand quad word at 0x3280 and
returns an advance of one cell when it is zero. The alpha writer now does the
same instead of always writing and advancing two cells. In the level splash,
the colon's ROM quad `(0x6D, 0x6D, 0, 0)` therefore occupies only column 14;
column 15 remains the intended blank before the large decimal at column 16.

### S-86 · corrected large-font base and level-splash teardown

The OS `LEA 0x2C6(PC),A4` in `display_large_text` resolves to 0x34A2, not
0x34A6 or 0x34A4. The exact 128-byte ASCII map is now transcribed from that
effective address. On expiry, the level splash now also performs `maze_show`
(0x4526A): alpha columns 0–28 and hidden 42–63 are cleared while the opaque
13-column status panel is preserved, before waiting players are spawned.

### S-85 · remaining reconstructed large-font and HUD table shortcuts

The ROM-free large-font renderer now assigns digit/letter quadrant images through
the same OS 0x34A2 index map as the live alpha writer rather than enumerating
`0-9A-Z` against the quadrant table. The five glyph rows of the word DUNGEON are also
literal transcriptions of ROM 0x574B8 rather than generated contiguous ranges.

### S-84 · level splash glyphs were corrupt and its hold never expired

The large-character writer now indexes the literal OS ROM map at 0x34A2 instead
of assuming digits begin at glyph quad zero; `LEVEL: 2` and other large text now
use the same alpha words as OS `display_large_text`/`display_large_decimal_value`.
The shared UI delay at 0x904A4E is now decremented by `main_start_game`, outside
the dialog-gated gameplay band, matching 0x4817C. The splash therefore expires
and places waiting players even when a message box is active.

### S-83 · boundary walls and gameplay presentation regressed after VRAM migration

- The reserved row-zero boundary now participates in the ROM's wall-adjacency
  predicate, so its horizontal neighbours (and the opposite vertical seam) use
  continuous wall stamps instead of isolated segments.
- Whole-panel setup now performs `maze_hide`'s opaque 13-column alpha fill before
  writing the header and player blocks, preventing playfield pixels from showing
  through the status area.
- `game_vblank`'s 32-word gradient at ROM 0x405E8 now drives alpha color RAM
  0x91002E, restoring the color cycle in the GAUNTLET II panel logo.
- The 0x4A748 transition gate now sends ordinary levels directly to the ROM's
  `LEVEL:` splash and reserves `show_level_end_bonus_screen` for bonus-room
  transitions. The 150/180/600-frame level-start hold now delays player placement.

### S-82 · MOB/front-end rendering bypassed modeled video memory

`GameState.mob_color_ram` now owns the complete 256-word MOB palette region.
`init_display`, player setup, hurt/power VBLANK effects, title cycling, and
SCORES cycling write the modeled color banks; the MOB compositor resolves every
sprite solely from its hpos palette nibble and that RAM. TITLE now writes the
ROM's fixed playfield tilemap/palette and procedurally builds all 159 MOB records
used by `title_logo_init`, including its two-group motion program. SCORES and all
three LEGEND pages reload maze 103 through normal display initialization.

The audit also completed the display-memory side of OS large text, ordinary
initials entry, the continue prompt, the secret-room 29-character editor and its
ROM-matched CRC secret code, plus the rules-page reveal windows/decorative MOB
writes. Temporary front-end/bonus alpha content is cleared at the same lifecycle
boundaries as the ROM. Direct game-content compositing has been removed; the only
host overlay left is the PAUSED indicator, plus ROM-free glyph
fallbacks.

### S-81 · playfield color RAM remained a palette snapshot

`GameState.playfield_color_ram` and `playfield_shadow_color_ram` now model all
128 IRGB words at 0x910500 and 0x910400. Level setup follows `init_display`:
palettes 0–3 clone the level floor palette, palette 4 receives the transporter
palette, palettes 5–7 are the exact staged wall fades, and the shadow bank is
derived by `palette_fade_copy`. Trap/stun VBLANK pulses, forcefield color steps,
and transporter records write the live banks; descriptor-only wall/exit changes
remain descriptor writes. The cached renderer resolves both normal and shadow
colors solely from these arrays.

### S-80 · playfield pixels bypassed modeled descriptor VRAM

`GameState.playfield_ram` now owns all 4096 column-first descriptor words.
Level setup commits random floor/wall texture choices once; shared ROM-shaped
writers update doors, exits, transporters, forcefields, traps, and living walls.
The compositor derives and generation-caches its normal/shadow rasters solely
from VRAM; `maze.data` remains logical state and per-effect draw overlays are no
longer on the live render path.

### S-79 · game alpha content bypassed modeled alpha VRAM

HUD fields, dialogs, high scores, legend/select text, and bonus tallies were
reconstructed directly in `render/hud.py` and `render/screens.py`. Their ROM
call sites now write complete attribute/glyph words into `GameState.alpha_ram`;
one generic alpha pass resolves opacity, bank/palette, glyph, and live
`alpha_color_ram` each frame. Only the host PAUSED overlay and
ROM-free glyph fallbacks bypass that layer.

### Twelfth-pass attract/HUD/wall presentation (S-76 … S-78)

- **S-76 · damaged destructible walls jumped to unrelated static palettes.**
  The ROM's `7-stage` value indexes live color RAM, not gex's wall-palette list.
  The overlay now keeps the level wall palette instead of turning pink/green
  after the first hit; the exact damage stage remains in simulation state.
- **S-77 · player status blocks lacked their alpha-palette backgrounds.**
  `init_display`'s two 0x20-longword copies from ROM 0x5AD1E now populate alpha
  color RAM 0x910000/0x910100. `setup_infopanel` writes opaque space cells with
  attributes 0xD000–0xDC00 into alpha RAM, and the renderer resolves color 0
  through that live RAM. The resulting dark red/blue/yellow/green values match
  MAME 0.289 without sampled RGBA constants.
- **S-78 · the SCORES overlay erased its maze scenery.** MAME shows score boxes
  over maze 103. Both SCORES and LEGEND now independently load maze 103 through
  their ROM setup paths. MAME also confirms LEGEND's 29-column opaque
  alpha curtain is intentionally black; its maze remains loaded as scenery
  behind that curtain rather than visibly filling the text area.

### Eleventh-pass presentation/attract regressions (S-71 … S-75)

- **S-71 · bounded right edges lost the repeated left-wall strip.** The S-70
  clamp was made symmetric. Updated MAME 0.289 comparison then exposed the
  deeper error: visible playfield cropping uses `pf_hscroll`, while
  `(pf_hscroll - 8) << 7` is only the collision-window origin. At the ROM's
  clamps, X=5 cuts the left edge correctly and X=292 wraps twelve pixels of the
  left boundary wall onto the right; MOBs remain non-wrapping.
- **S-72 · shootable secret walls used the special preview palette.** Secret
  walls must be visually indistinguishable from their level's regular walls.
  They now retain the level wall palette, as destructible walls already do.
- **S-73 · the IT label was absent from the host HUD.** The compositor now draws
  the ROM's literal `I`/`T` glyphs at alpha column 0x24 on the tracked player's
  SCORE/HEALTH row.
- **S-74 · demo transport used a hand-tuned landing and one sparkle.** A retained
  MAME 0.179 trace proves maze 102 moves player 1 from slot 492 `(180,240)` to
  slot 486 `(92,240)`: source dissolve through phase 21, destination effect from
  phase 22. The ROM direction-rotation search and second `handle_tport` call are
  now ported; the demo-only four-cell offset is gone.
- **S-75 · position-0 joystick input restarted the demo attract screen.** On the
  single-keyboard host, pressing a direction during DEMO now advances to LEGEND
  instead of reinitializing maze 102.

### Tenth-pass rendering regressions (S-69 … S-70)

- **S-69 · horizontal doors had a lower protrusion.** The playfield renderer
  treated `door_gfx_by_neighbors` picture words as four sequential tiles and
  baked a 2×2 stamp. The ROM writes a live MOB picture/H/V record per door
  cell. Doors now remain dynamic MOBs, and level setup ports the connected and
  isolated-door picture/position tables at 0x5F9CE–0x5FC11; removing a door
  refreshes its surviving neighbours.
- **S-70 · bounded left edges exposed wrapped world pixels.** The hardware
  scroll conversion subtracts eight pixels; masking that origin unconditionally
  turned the bounded left clamp into world X=509. The renderer now clamps that
  negative origin and disables opposite-edge MOB candidates on non-wrapping
  horizontal axes while preserving the hardware seam on wrapping levels.

### Ninth-pass live-play regressions (S-65 … S-68)

- **S-65 · forcefield visuals were frozen in the cached level raster.** The
  cycle state and repeated damage phases were live, but the compositor never
  applied `forcefield_color` after level setup. Runtime segment cells are now
  re-stamped through that color each frame, including wrapped beams.
- **S-66 · the top playfield boundary was discarded by shot collision.** The
  row-zero branch at 0x40A9A returns a `0x400`-tagged playfield target when an
  ordinary shot enters the top boundary. The port returned no hit, so reflective
  shots escaped instead of reaching `shot_reflect_calc`.
- **S-67 · transporter landings incorrectly rejected occupied cells.** The ROM
  removes the old player record, resolves or clears a destination occupant, and
  creates the player at that slot (0x508BA–0x509C8). The port now replaces
  permitted monsters and handles collectible landings while preserving the
  exact `tport_check_dest` blockers.
- **S-68 · corner-squeeze transport omitted the destination screen gate.**
  The 0x500A2 `level_flags_4`/`tile_on_screen_test` gate now rejects an
  off-screen wrapped destination, preventing transport through the left edge of
  non-scrolling levels such as level 8.

### S-64 · death reset orphaned the migrated player record

The death path used to call `player_resetcounters`, which cleared the player's
slot pointer before the live record was unlinked. The record therefore remained
in the cell and depth chain as an invisible blocker. Death now releases the
remembered live slot before resetting the per-player RAM.

### ROM-faithful live player record migration (S-63)

- **S-63 · a live player's MOB record now migrates by maze cell.** Every hero
  used to stay in the PLAYERSTART slot it spawned in while its H/V words roamed
  the maze, so "identity is location" — the rule the whole MOB table is built
  on — held for every object except the four that matter most. That single
  divergence needed a port-only overlay in each consumer: shot probes carried
  the player record as an extra candidate, `monsters._player_in_cell` resolved
  an "empty" cell to whichever hero was standing in it, the renderer widened
  its SLIP band window to keep an off-row hero visible, and the tile pass
  interacted with two cells per frame because the record's own centred cell
  handoff was missing.

  `player_try_move_core`'s tail (0x424CA-0x42526) is now ported literally.
  `coords.mob_cell_of` is the ROM's cell rule — `(V + 0x400) & 0xF800 ^ 0xF800`
  plus `(H + 0x600) >> 5`, the same arithmetic `monster_loop_core` uses at
  0x41358 — and `players.migrate_player_record` relocates the record with
  `MobTable.move_slot` (`move_mob_slot`, 0x5DE0A) whenever the hero crosses into
  a free cell. Picture, both position words with their live low fields, the
  PLAYERSTART object type and the state word carrying the player index all
  travel with it; the vacated cell is cleared; the depth chain and the SLIP
  bands follow. It refuses the managed low slots 0-0x1F and never overwrites an
  occupied cell — an occupied destination goes to `player_tile_interact` first,
  exactly as 0x42542 does, and the record follows the hero in on the same frame
  once the tile is consumed.

  Consumers lost their overlays: `shots.shot_collision_candidate_core` evaluates the probed
  cell's own occupant, `monsters` resolves contact and rendered occupancy from
  the cell, `render.mobs` walks one geometric band window, `player_tile_pos`
  and the forcefield query read the record's cell, `nearby_mob_clearance_test`
  is the ROM's eight-neighbour palette scan again, and the demo join scan starts
  from `active_mob_ids` instead of a re-derived pixel cell. The transporter,
  corner squeeze, exit and death paths all relocate or release the same record.
  `_push_movable_wall` also takes the ROM cell rule, matching `failed_door_post`
  (0x427B4) instruction for instruction.

  Monsters can no longer step into the square a hero occupies — they hit it
  instead (0x413A2) — which restores hand-to-hand contact that the fixed record
  had silently suppressed, because a monster in the hero's cell *was* the
  probe's own origin cell. The attract actor uses the same ordinary-monster
  melee path. Gauntpy's monster step order puts two port-only Grunts across the
  terminal recorded run; those divergent records are removed when they obstruct
  that final pair, rather than disabling collision globally or letting the Elf
  pass through a live MOB. Covered by `tests/test_player_record_migration.py`
  and the full demo test.

### Eighth-pass live combat/presentation audit (S-57 … S-62)

- **S-57 · real forcefield hubs produced no beam segments.** Maze placement
  stores hubs with marker picture 0x8000; segment setup tested the marker as a
  blocker before recognizing the partner hub, built an empty table once, and
  froze it for the level. Partner hubs are now recognized first, so every
  later random lit phase damages the same beam cells.
- **S-58 · lobbers led stationary players.** The lead calculation used the
  player's persistent facing rather than the achieved-movement word at
  0x9048F0. Player movement now publishes the active-low per-axis result and a
  stationary 0xF nibble selects the ROM's zero-padded direction row.
- **S-59 · demon fire used a base palette.** Fixed demon channels 5–8 now route
  palette nibble 0xE through player-color slot 2, matching the Wizard palette
  selected by the original projectile word; lobber channels remain base
  palette 1.
- **S-60 · pause was only visible in the window caption.** The host passes its
  pause state into the compositor, which draws `PAUSED` in the lower-right
  panel.
- **S-61 · point-blank shots could skip a monster.** The port-only roaming-player
  overlay replaced a cell's real occupant before the shot hitbox test. Real
  occupants are now evaluated first and player records were additional fallback
  candidates, preserving enemy-shot hits without hiding co-located sorcerers.
  Superseded by S-63: the overlay is gone entirely, because a live hero *is* the
  cell's occupant.
- **S-62 · floating score producers were incomplete.** Potion-killed Death now
  uses the exact eight-entry score/popup tables at 0x579D2/0x579E2. Treasure
  pickups allocate a visible 100-point popup, and popup integration tests cover
  depth placement through the renderer.

### Seventh-pass seam tracking audit (S-55)

- **S-55 · level 7 lost monster tracking across the left seam.** The
  `pixel << 7` position words use unsigned 16-bit overflow as one 512-pixel
  maze. Monster culling and projectile off-screen disposal did not, so the
  camera could show monsters and lobbers that the simulation treated as half a
  word away. Both windows now use the one-maze modulus; the vertical cull uses
  the exact upward-coordinate origin, and the shared tile-visibility helpers
  wrap Super Sorcerer and transporter candidates across either seam.

  Superseded in detail by S-56: the MOB words are now stored in the arcade's
  own encoding, so `512 << 7` *is* 0x10000 and the modulus is plain 16-bit
  arithmetic.

### Native MOB coordinate migration (S-56)

- **S-56 · the MOB H/V words are now the arcade's own.** gauntpy previously
  stored a position field one bit low (`pixel << 6`) with a downward vertical
  axis, and converted at every ROM boundary: correction tables halved on
  import, velocity/hitbox/window constants halved, the vertical axis flipped in
  the cull rectangle, the shot spawn tables, the dragon head deltas and the
  lobber lead. The state is now the hardware's: position in bits 15-7 over a
  seven-bit low field, one pixel per 0x80, and the vertical field counting up
  from the playfield floor exactly as `maze_place_object`'s `slot << 11`
  writes it. `coords` owns the encoding and the two boundary conversions
  (`screen_y`/`native_v` for a downward maze row, `sprite_top_y` for the
  renderer); every ROM table is now transcribed at its literal value, and one
  512-pixel maze wraps at 0x10000 with no explicit masking.

### Sixth-pass live-render/demo audit (S-44 … S-54)

- **S-44 · trap-controlled walls vanished during level setup.** Types 7–9 were
  compacted before the cyclic-wall flag was checked, consuming ordinary trap
  groups. Setup now compacts only cyclic levels; stepping on a trap clears its
  matching wall records and the corresponding maze descriptor cells.
- **S-45 · starts and continues used inconsistent health paths.** The direct
  runner now starts from factory settings, and paid starts/continues restore the
  complete configured starting-health entry. Demo and free-play joins take the
  ROM's 2000-health branch. The finalizer also runs the scripted join credit
  path, so late demo actors are alive rather than zero-health placeholders.
- **S-46 · special playfield stamps were missing or conflated.** EXITTO6 now
  uses its distinct 0x5C8A8 descriptor, transporter markers render as the
  0x49E–0x4A1 playfield stamp, and transporter index zero is transparent over
  the floor rather than an opaque black square.
- **S-47 · live color-RAM effects were frozen.** Trap and stun palettes now
  follow the alternating-field 0x4044↔0xA0AA and 0x2220↔0xEEE0 pulses.
  Transporter palette entries 8–13 consume all six records at 0x5AFAE.
  MOB palettes now live in the 256-word 0x910200 bank: init_display's exact
  0x5AE1E and Wizard-table copies, per-player spawn/hurt/power writes, and the
  title's ten-row shift plus 0x910332 brightness injection all mutate that RAM.
  MOB and title graphics remain indexed until the renderer resolves the live
  entries; title MOB composition itself remains deferred.
- **S-48 · the dragon never reached its flamethrower state.** Direction choice
  now uses the ROM compass, candidate-cell probes, target/distance packing,
  no-target sentinel and signed turn duration. Muzzle alignment updates the
  lock bit, close targets produce the sustained max-tier flame, and projectile
  direction is no longer rotated by 90 degrees.
- **S-49 · wrap-camera targets could remain exactly 512 pixels away.** The
  camera extent now includes the current center, folds each player into the
  register-relative window, and uses the 0x140 outlier threshold plus 200-pixel
  adjustment. This removes the endless left pan near the dragon/world seam.
- **S-50 · score-popup producers were disconnected.** Adaptive food uses the
  parallel 0x5B774 popup table, and special score bags display and award
  `special_bonus_score` rather than an invented fixed 200. Existing popup slots,
  depth placement and 60-frame retirement are now visible from pickup paths.
- **S-51 · the attract recording could not complete.** Hardware player palette
  nibbles 12–15 now select the correct hero color variant; centered interaction
  collects the row-straddling potion exactly once; shot-resistant potions are
  removed after pickup; adjacent-player joins use the four-cell ROM search; and
  the recorded Elf reaches the exit instead of dying or stopping below the
  final wall.
- **S-52 · frame inspection lacked a stable reference.** A host-only decimal
  frame counter is drawn in the lower-right status-panel corner after all game
  layers. It deliberately uses host text and is not presented as original art.
  **Superseded by S-123:** the frame now appears only on the separate F1
  diagnostics overview.
- **S-53 · completing the score-bag read path exposed missing writers.** A fresh
  level now seeds the ordinary 100-point bag value. Dragon death creates the
  score bag and randomized hidden potion at its two facing-dependent offsets,
  raises the hint latch, and changes the bag value to 2000. Previously the
  corrected pickup read could award zero because only the thief-return writer
  existed.
- **S-54 · the dragon loot audit exposed two placement corrections.** Mirroring
  a 2×2 dragon needs a one-cell post-mirror anchor correction before reserving
  its footprint. Dragon death now centers the dissolve by eight pixels, applies
  the two loot-offset records cumulatively, and keeps both prizes inside the
  cells just released by the four segments.

### Fifth-pass live-play and host-control audit (S-36 … S-43)

- **S-36 · ordinary exit markers had no render owner.** Exits were excluded
  from the cached terrain and only `exit_open_id` was overlaid, so normal static
  exits disappeared. The playfield overlay now stamps every live EXIT/EXITTO6
  marker and layers the moving-exit animation over its selected cell.
- **S-37 · two-pixel movement could cross a cell boundary before probing it.**
  Certain approach alignments stopped the hero one pixel inside a wall, which
  then made tangential movement look blocked. Each axis is now probed one pixel
  at a time while retaining the ROM's horizontal-before-vertical order; movable
  wall and fight contacts still cancel the entire axis for that frame. The
  first-level wall and attract push sequence both have exact regressions.
  **Superseded by S-137:** the root error was using pixel-derived/generic probe
  ownership. Primary movement now uses the ROM's full-axis private probes.
- **S-38 · projectile palettes were discarded.** `AssetStore.sprite` forced
  every 2x2 projectile through base palette 0. Lobber rocks now use live base
  palette 1; palette slots 12-15 resolve through the character/player colour
  bank, restoring Warrior arrows and the palette-14 demon/Super-Sorcerer shots.
- **S-39 · inventory keys used player-text colours.** Alpha keys and potions now
  use their own IRGB ramps from the ROM, rather than the
  score/health palette. The exact 0xE000/0xF000 attribute families are recorded.
- **S-40 · enemy shots could not find roaming player records.** The Python port
  kept each hero in its PLAYERSTART record while changing H/V; the ROM migrates
  the record between cells. Shot probes substituted the live player record for
  the logical cell. Player spawn also writes the player index into
  `mob_state_link`, so damage is charged to the actual victim rather than
  player 0. Superseded by S-63, which migrates the record and retires the
  substitution.
- **S-41 · host pause was missing.** P toggles a host-only pause that keeps the
  event/render loop responsive while freezing the 60 Hz simulation.
- **S-42 · first-encounter boxes could not be disabled for testing.**
  **Superseded by S-172:** the bespoke suppression was removed. The host now
  exposes the ROM's `Reduce Text?` setting instead.
- **S-43 · structural audit.** The 28-call main loop, RAM-shaped `GameState`,
  five-array MOB model, depth chain/SLIPs and subsystem boundaries still map
  closely to the original. The reviewed shared `mob_depth_remove` primitive now
  lives on `MobTable`, maze placement helpers are public bridge APIs, and
  subsystem logic no longer imports gex directly. Python deliberately
  consolidates small C files and renders after simulation rather than writing
  VRAM inline.

### Fourth-pass source/MAME fidelity audit (S-28 … S-35)

- **S-28 · fixed-point scale and camera conversion.** The ROM and MAME
  confirm that hardware positions and velocities are `<<7`.
  Player, monster, thief, straight-shot and lobber vectors were converted once
  on import at the time; vertical camera, culling and shot windows use the
  ROM's inverted-V algebra. (S-56 later removed the conversion entirely by
  storing the hardware words themselves.)
- **S-29 · food identities were reversed.** Ordinary food heals 100,
  the picture 0x277B uses the exact 20-entry adaptive table, and only the
  picture 0x25ED poisons for 50. Both destructible and shot-resistant food disappear
  when eaten.
- **S-30 · player collision dispatch was incomplete.** Movement now applies the
  horizontal axis before probing vertical, uses the hero-centre cell bias, and
  preserves `mob_collision_test`'s pass/block/fight contract. Pickups trigger
  once on cell entry; generators and ordinary monsters use the source fight
  tables; locked chests spend a key and reveal their ROM reward; traps remove
  their matching walls; stun floors use the character delay/sound tables.
  Death cannot be meleed, invisible sorcerers reveal before taking damage,
  Super Sorcerers relocate, and thieves are fightable.
- **S-31 · toroidal hardware rendering was clipped.** The playfield and shadow
  rasters wrap at both 512px seams, bottom clamp includes row 31 followed by row
  0, MOB band traversal covers both top and bottom wraps, and the full 336x240
  playfield/MOB raster exists beneath the alpha HUD. The 24px hero's right edge
  is hard-limited to the score-panel boundary.
- **S-32 · the attract recording outran and missed its scripted interactions.**
  Push frames now move only the wall, demo 0xFF records display their 120/150
  frame ROM message boxes, shooting cannot restart while its fixed projectile
  channel is occupied, and the demo follows the key/chest/trap/food/wall,
  transporter, stun-square and exit sequence end to end. Command-boundary
  positions through the opening half were checked directly against MAME RAM.
- **S-33 · maze-placed monsters started with the wrong compass state.** Their
  source direction 4 is converted to gauntpy direction 2 (down), and Super
  Sorcerers begin with the shipped invisible picture/flag outside legend mode.
- **S-34 · dragon footprint reservation was lazy.** Placement now writes the
  three 0x8002 reservation records and initializes the four segment IDs before
  the primary dragon becomes active.
- **S-35 · half the first-encounter text bank was absent.** All 32 message
  records and all 32 speech IDs are now present, including traps, stun floors,
  locked treasure, thief, Death, fake exits and forcefields.

### Third-pass live-play regressions (S-18 … S-27)

- **S-18 · player collision was cell-coarse.** The four movement probes named
  three neighbouring cells but skipped `mob_probe_candidate`'s 0x7C0 per-axis
  position test. A wall in a flank cell therefore blocked an entire row or
  column while the visible hero was still clear. Probes now test the proposed
  H/V anchor, including the software-marker rounding at 0x407EA-0x40834.
- **S-19 · hero geometry used its sprite origin as its logical cell.**
  `player_start_inner` stores a 3x3 hero four pixels left of its 16px cell, so
  tile interaction, thief tracking and monster contact now undo that correction.
  Transport/corner-squeeze landings use the same `cell_x-4, cell_y` origin.
  The renderer also restores the hardware's vertical convention: extra MOB
  rows draw upward, fixing the 8px player/monster collision offset.
- **S-20 · player screen gates were absent.** The exact
  `scroll_hpos_origin`/0x7000 and `scroll_vpos_origin`/0x7400 comparisons now
  prevent entry beneath the HUD and past the bottom edge unless
  `LFLAG4_PLAYER_OFFSCREEN` explicitly permits it. First-player placement snaps
  the camera before input, so level starts and the attract demo are not pinned
  by an uninitialized viewport.
- **S-21 · monster state changed without changing art.** The complete 64-word
  idle/moving/special animation banks at 0x58C0A-0x59635 are literal ROM
  tables. `monster_update_anim_tile` now writes the frame selected by the live
  animation counter and converted compass direction, so monsters turn and
  animate while walking. Contact facing resolves the hero's real MOB record
  (S-63 makes that the cell itself).
- **S-22 · opened doors survived in the terrain cache.** Door logic cleared MOB
  RAM, but the renderer rebuilds static door stamps from `maze.data`. Every
  living-maze clear now replaces that descriptor with `TILE_FLOOR`, which also
  invalidates the content-keyed playfield cache.
- **S-23 · 0x40E66 was assigned to the score multiplier.** Disassembly at
  0x48EE2-0x48F06 proves `{3,0,4,0}` initializes
  `monster_spawn_probability_bonus` for the first active player's class and is
  cleared by later joins. `player_bonusmult` remains at the reset value 1;
  credit initialization also reasserts the 1x/starting-health HUD baseline.
- **S-24 · living terrain updates were incomplete.** The renderer reads
  `maze.data`, not marker MOBs, so the descriptor API now covers doors,
  cyclic/random walls, destructible/secret/movable walls and the escape-timeout
  exit conversion. Removed terrain becomes floor and newly active cyclic/random
  walls are written back, preventing both phantom visible walls and invisible
  solid walls.
- **S-25 · live monster attack art was absent from gex.** The exact demon
  attack, Lobber throw and IT special banks at 0x594B6-0x59635 are now named
  actions in `monsters.jsonc`; every frame resolves through `AssetStore` instead
  of disappearing. A monster that crosses into a new MOB slot also writes its
  current facing/frame there immediately.
- **S-26 · VBLANK hurt feedback and join defaults.** The 0x905F30 timers now
  step 0x12→0x0C→0x06→0 and write the class-specific palette entries from
  0x5B20E+ into live player MOB color RAM, rather than invoking a renderer
  overlay. Paid and free-play joins both
  preserve `player_resetall`'s per-slot character default; `coincheck` had an
  invented Warrior assignment absent from 0x42B6A.
- **S-27 · living-terrain redraws were too expensive and level state leaked.**
  Content changes now restamp only the changed cell and its wrapped adjacency
  ring, reusing the original per-cell floor/wall random choices. A measured
  cyclic/random-wall toggle fell from a 138-198 ms full 512x512 rebuild to a
  2.7 ms median local update (under 4 ms worst observed), without retexturing
  shrub cells elsewhere or clipping the 24x16 movable-wall overhang.
  `select_forcefield_delay_profile` also clears the packed cyclic assignment,
  phase and timer so a prior level's wall map cannot corrupt the next maze.
  (The ROM clears none of them, and gauntpy no longer does: S-309.)

### Second-pass audit · player and transition lifecycle (S-1 … S-9)

Nine concrete divergences found by re-reading the ROM against the port, all
closed and regression-tested.

- **S-1 · `player_stundelay` was dead state.** Every stun source wrote
  `0x904A54` and nothing read it. `main_move_players` now decrements it and,
  while it is still non-zero, branches to the forcefield check exactly as
  0x4A908-0x4A91C does: no speed lookup, no facing update, no
  `player_try_move`, no tile interaction. The forcefield charge also **moved
  after** the movement call (0x4AA42 follows 0x4AA1E), so walking into a live
  segment is billed on the frame the hero arrives.
- **S-2 · `highscore_check` (0x49D0E) and the death flow (0x46AC4) did not
  exist.** The death path now computes `player_scorepercoin`
  (`calc_score_per_coin`, 0x40628), wipes the slot through
  `player_resetcounters`, ranks the score-per-coin and either opens initials
  entry (rank 0-9, 0x0A8C dwell) or loads the 0x0258 GAME OVER dwell.
  `player_death_sequence` (0x49DE6) is the complete editor: the ±0xA0 velocity
  accumulator, the accelerating repeat delay, `name_entry_step_char` (0x55440),
  the Magic/Fire commit with its 0x78-frame arming gate and the backspace
  glyph, and the `write_high_score_entry` insertion at 0x4A0CA.
- **S-3 · `update_monster_spawn_bonus_from_score_per_coin` (0x48B58) was
  missing.** `monster_spawn_probability_bonus` (0x90405F) now gains
  `(party score >> 14) / party coins` at the level handoff (0x4834E) and a
  re-coin walks a positive value back one step (0x42C30).
- **S-4 · session resets leaked.** `player_resetcounters` (0x43360) and
  `player_resetall` (0x4341E) are implemented, called unconditionally from
  `start_attract_screen` (0x4446E) and from the DEMO arm of
  `start_attract_to_game` (0x4424A), so no inventory, power, timer or status
  survives into an attract screen or a fresh session.
- **S-5 · the status-8 exit animation delay was dropped.**
  `player_exit_sequence` sets status 8 (0x52C66), stands the exit-animation MOB
  up in `SLOT_EXIT_ANIMS`, and the level only ends when the last dissolve
  finishes (0x4A646-0x4A6E6 → 0x4A748-0x4A78C). The port's own death animation
  shares the byte, so `Player.exit_pending` keeps the two tails apart.
- **S-6 · locked treasure was a walk-in pickup.** Type 0x2F goes to the
  unhandled tail (jump table at 0x511CE), so a chest costs no key and pays
  nothing on contact; the supershot arm in `shots.py` owns its destruction.
- **S-7 · `dialog_first_encounter` dropped its numeric value.** Records 8-15
  share ROM line 0x59D80, and the value is now drawn into its gap as a
  two-digit right-aligned field (0x4C63C-0x4C67A): "PLAYER LOSES nn HEALTH".
- **S-8 · a fresh/absent/corrupt EEPROM booted on `game_settings = 0`.** It now
  installs `game_default_settings` (ROM 0x40070 = 0xE090) and synchronises
  `eeprom_settings_cache`, matching `one_time_init`'s bit-12 arm — which also
  means a factory cabinet has attract sound on, as the hardware does.
- **S-9 · the post-loop ran during the attract demo.** The "processed player"
  local is bumped at 0x4A8B4, which sits inside the `game_mode == 0` arm of the
  branch at 0x4A8A2 — the demo arm at 0x4A8F2 reads its joystick through
  `demo_ptr` and rejoins the common path at the stun gate without touching it.
  0x4ACD4 gates the **whole** post-loop on that local, so the port counted
  every active player unconditionally and let `idle_timer` and `escape_timer`
  run on the attract screen: timed doors could open and, after 0x5208 frames,
  the demo maze's walls would have been converted into exits. The counter is
  now written exactly where the ROM writes it, and the key accumulation moved
  to the active tail at 0x4AC8C, so a transporting player no longer counts and
  a stunned key holder still does.

### Second-pass audit · combat, rendering and integration (S-10 … S-17)

- **S-10 · sound fast path:** `sound_play` now sends immediately when the latch
  accepts, queues only on busy/holdoff, and logs each accepted command once.
- **S-11 · marker/MOB fidelity:** exact 0x8000/0x8001 marker words, live-slot
  chain-pointer preservation, solid forcefield hubs, hero spawn geometry and
  hardware-size clipping are implemented.
- **S-12 · player/session tails:** paid/free coin gating, full 32-word health
  table, ADD.L wrap, preserved commit health, high-score/continue lifecycle,
  forcefield clamp/cadence, welcome timing, spawn resets and late-join secret
  eligibility now match the ROM.
- **S-13 · rendering:** Wizard/Sorcerer picture ambiguity, SLIP top-edge culling,
  deterministic playfield RNG, effect/transition dispatch and all hero dissolve
  frames are fixed.
- **S-14 · combat data:** the thief collision table is 64-byte exact; potion
  blasts use the screen cull; generators use all eight wrapped candidates,
  proximity clearance, facing, size and initial art.
- **S-15 · projectile motion:** lobber accumulators, monster shot low-word
  geometry/art/depth and dragon breath channel/tier/counter/picture state are
  implemented.
- **S-16 · dragon pose:** the distinct 32-entry head-table index/sign and the
  16-entry fire-table index are both transcribed and contract-checked.
- **S-17 · core hero animation:** all four players select ROM idle/walk/fight/
  shoot/invisible pictures in the simulation core rather than the host runner.

### Final completion audit · all prior residuals

- **I-05/I-06 effects:** the four shared effect MOBs now have ROM allocation,
  picture cycles, byte aging and release. Kill sparkles and transporter/wall/
  Death dissolves no longer leak channels.
- **I-13/I-15 monsters:** exact contact, aim, culling, ray-march movement,
  animation, Super Sorcerer phases, traversal, lobber arcs and shot cadence are
  implemented and differentially checked against the ROM.
- **I-18 thief:** the route grid, movement/collision/animation engine, escape
  retracing, transporter handling, live-shot dodge, loot drop and rescheduling
  are implemented.
- **Transitions:** treasure rotation/return, moving exits, demo joins, attract
  expiry, bonuses and the complete secret-room challenge loop are implemented.
- **World/render/persistence:** forcefield segments, living walls/doors, dragon,
  exact camera clamps, ROM HUD/dialog/front-end rendering, high scores and both
  maze rotations are implemented.
- **Cleanup:** dead stub infrastructure and duplicated sound helpers were
  removed.

### I-02 · WP-5 · full corner-squeeze geometry

`squeeze_through_check` (0x42744) and the player branch of
`corner_squeeze_geometry` (0x4FEB2) are ported from the ROM. The gate now uses
the real transportability power (word bit 11), `movement_type` recursion guard,
candidate palette/shape exclusions, the `joystick_nibble_to_direction` table at
0x580FC, and the packed neighbour deltas at 0x5B64A/0x5B65C. An invulnerable
player can squeeze past a blocking flank or phase through a one-cell permitted
object; monster, player-start, exit, dragon, treasure-lock, and transporter
shapes reject exactly as in the ROM, including the top-border wrapped-row case.
The successful move uses the asynchronous transporter phase machine (dissolve,
relocate, restore and cleanup). Unicorn probes of the ROM confirmed the
empty-neighbour, one-cell-wall, monster-rejection, and transporter-rejection
outcomes. The directly coupled pickup bug was also fixed: the six temporary
power-ups occupy `player_powers` bits 8–13 rather than overwriting the six
character-upgrade bits 0–5.

### I-08 · WP-16/WP-20 · positioned player spawn

`player_start_inner` (0x48BEC) only recorded a spawn slot; the actual hero
placement lived in the runner. **Fixed:** `player_start_inner` now turns a
PLAYERSTART cell into the hero MOB (the marker MOB `maze.py` placed with the
hero base picture *becomes* the hero — obj_type stays PLAYERSTART so the monster
loop does not move/hurt it), sets facing/`player_in_maze`/`player_tile_pos`, and
skips a start another player already claimed. `main_start_game` now calls it so
a credited player spawns into a loaded maze, unifying the two former
`level_players_active` increment sites (resolves the I-R5 follow-up). Tested in
`test_level_transition.py`.

### I-12 · WP-15/WP-20 · level-transition orchestration

The exit path only set `game_mode = TREAS_EXIT`. **Fixed:** `exits.py` now
implements `player_exit_sequence` (0x52B40), `maze_checknum` (0x52ECA), and
`compute_next_level` (the 0x52DB2 tail) — the next-level/maze arithmetic and
cabinet rotation of doc/06 §3.2/§3.4 — and `show_level_end_bonus_screen`
(0x4D476) commits the computed level/maze, reloads the maze, and re-places the
survivors (via I-08). Tile interaction is wired into `main_move_players`, so
reaching an exit actually advances the level in the runner. Treasure-room
interleaving/rotation and per-player bonus rendering are included and verified
through real maze round trips.

### Front-end session flow · WP-16/WP-20 · attract → coin → select → play

`start_attract_to_game` (0x44204) was a stub that only flipped `game_mode` to
NORMAL, so a coin during attract left the player with no maze to spawn into.
**Fixed:** it now starts a fresh game — clears leftover per-player state (so a
demo hero cannot leak in) and loads **level 1 (maze 0)** via
`maze.reset_and_load_level`, guarded so a ROM-less environment still transitions
mode. `coincheck` falls through after it so the triggering coin also enters that
player into character select (one coin to play). With the maze loaded,
`character_select_input_update` and `main_start_game` (→ `player_start_inner`,
I-08) carry the player from a coin insert through class selection to a spawned
hero. Verified end-to-end through the real `tick()` loop
(`test_level_transition.py::TestFrontEndFlow`). The runner exposes it via
`gauntpy-play --attract` (coin key `5`); `render/host.py` gained the coin-key
edge handler. The title, high-score, legend, and character-select game routines
now write the same alpha VRAM consumed by the compositor's generic alpha pass.
They and the HUD use the **real ROM alpha font** (`gex.alphafont` decodes
`136043-1104.6p`'s 8x8 glyphs; `render/text.py` retains a PIL fallback), so the
text is the cabinet's own characters, not a placeholder. The **DEMO attract
screen** now loads maze 102's MOBs and drops the scripted Elf in
(`attract_demo_init`), so the demo rotation shows a real world; and the
**level-end bonus screen** renders the ROM's per-player
`100 x COINS / TREASURES x / BONUS =` rows (`100 x players x coins x treasures`,
§16; treasures counted by `player_tile_interact`, the world frozen on the
TREAS_EXIT phase) before the next maze loads.

**Resolved (title-logo tiles).** The extracted 96-MOB layout was correct, but
the first reconstruction placed rows by raw packed Y. MAME renders motion
objects at negated Y, so normalizing with `dest_y = max_raw_y - raw_y` restores
the six bands in top-to-bottom order. MAME's `ROM_RELOAD` also confirms gex's
existing 0x2000+ bank mapping already accounts for the rendered-code `^ 0x800`;
no decoder change was needed. `gex/data/title_logo.jsonc` now stores only the
reverse-engineered segment layout, `gex.title_logo` decodes its pixels from the
user's ROMs, and `AssetStore.title_logo` supplies the native 328x48 image to the
full-screen title renderer. The attract-timer-expiry caller at 0x448CE is wired.

### I-23 · WP-13/WP-2 · camera vs renderer scroll convention reconciled

`main_scroll_playfield` writes the ROM's *hardware* scroll registers (X shifted
by the 0x68 centering, Y the *inverted* `0x1E8 − midY − 0x6C`), while the
renderer wants a plain viewport top-left; feeding one to the other put the hero
off-screen, and the runner papered over it with its own `_center_camera`.
**Fixed:** the camera stays ROM-faithful (its tests unchanged), and a single
`camera.viewport_scroll(state, w, h)` recovers the party midpoint the registers
encode and re-centres it for the renderer's viewport, clamped to the 512px maze.
`render_frame` calls it once and hands the result to the playfield and MOB
layers; the runner's `_center_camera` is gone (spawn framing now uses the real
`camera.snap_camera`, and `main_scroll_playfield` inside `tick()` drives the
follow). The exact asymmetric ROM clamps, including bottom geometry, are
covered by tests.

### I-24 · WP-3 · placed-object pictures written at level setup

`maze.py` left every placed object's `mob_picture` at 0, so the runner had to
stamp wall markers and base pictures in two after-load passes. **Fixed:**
`maze._create_generic` now writes each object's picture from the master
`mazeobj_base_picture_tbl` (0x5868C, via gex `objparams.base_picture`) at
placement. That one table already encodes the collision-wall marker (`0x8000`
for solid walls, which `players._slot_is_blocking` reads), real sprites for
movable walls / doors / monsters / items, and the `0x8001` "own-MOB" markers
(left at picture 0). The runner's two passes are gone. **Collision follow-up
done:** `players._slot_is_blocking` now blocks on obj_type too, so movable walls
(real sprite `0x20F6`, not the `0x8000` marker) are solid again; static/trap/
random walls still block via the `0x8000` marker. Forcefield contact uses the
packed segment table rather than treating hubs as beam cells.

### I-R1 · WP-6/WP-11 · `forcefield_live_color` / `forcefield_color` conflict

WP-6 added `forcefield_live_color` to state.py's WP-11 block before WP-11
landed; WP-11 independently added `forcefield_color` for the same RAM address
(0x904046). **Fixed:** removed `forcefield_live_color`; kept `forcefield_color`.

### I-03 · WP-7 · Monster kill condition (resolved from the docs)

Was implemented as `new_health ≤ 0` (4 damage-1 hits for a ghost) per an
erroneous task brief. §26, PLAN §26, and book §11 all specify the live window
`[base-2, base]`, and potions.py already implemented it. **Fixed:** shots.py now
destroys a monster when the hpos nibble drops below `base-2` (a ghost spawned at
base 4 dies in 3 hits); `test_shots.py` updated. Ground rule 8 (doc wins).

### I-07 · WP-5/WP-13 · `player_tile_pos` / `player_in_maze` ownership

The camera was deriving these arrays itself. **Fixed:** `main_move_players`
(WP-5/6) now maintains them each frame from the player's pixel-derived current
cell, and `main_scroll_playfield` only reads them. The isolated camera tests set
the arrays directly.

### I-14 · WP-8 · Super Sorcerer placement

Was re-aim only. **Fixed:** `supersorc_place` now performs the documented
relocation — all four players cyclically, three directions behind facing (biases
{0,−1,+1}, clear runs {4,3,3}), rows 1–31, with an eight-cell proximity
rejection — relocating the MOB via `move_slot`. Covered by a new test.

### I-16 · WP-14 · `mob_effect_anim_counter` byte wrap

**Fixed:** `main_score_update` now masks the increment with `& 0xFF`.

### I-R2 · scan · Player current-cell contact used the stale spawn slot

Players kept a fixed record `mob_slot` and roamed via `hpos`/`vpos`. Monster and
thief contact checks compared against `player.mob_slot`, so a moved player could
only be hit at their **spawn** cell. **Fixed:** `monsters._player_in_cell` and
`thief._overlaps` derived the player's current cell from pixel position.
Regression test added (`test_contact_uses_current_cell_not_spawn_slot`).
Superseded by S-63: the record migrates, so `player.mob_slot` *is* the current
cell and both helpers ask the cell directly.

### I-R3 · scan · Players never died

`main_health_countdown` drained health into negative values but nothing
transitioned a player to `DYING` at zero, so a dead player kept playing forever.
**Fixed:** `main_move_players` now transitions an active player with
`health ≤ 0` to `DYING` (clamps health to 0, resets timers, decrements the
active count, plays the low-health cue). Two regression tests added.

### I-R4 · scan · Joystick direction bits were wrong (input.py / WP-5)

`input.py` and the inlined constants in `players.py` placed the four directions
at bits 2–5, which read the unconnected spare lines (bits 2–3) for UP/DOWN and
swapped LEFT/RIGHT. `05_data_reference.md` §3.11 (and §6.2 demo format, §22
character select) put directions at bits 4–7: RIGHT=4, LEFT=5, DOWN=6, UP=7.
**Fixed:** corrected `JOY_UP/DOWN/LEFT/RIGHT` (and `JOY_DIRECTIONS = 0xF0`) in
`input.py` and the inlined `_JOY_*` in `players.py`. The movement tests passed
before only because both sides shared the same wrong constants; new tests drive
the raw-word → `direction_bits` → `player_try_move` path directly. This
supersedes the former note N-01, which wrongly called both layouts correct —
`session.py` and `attract.py` had the right bits all along; `input.py` was buggy.

### I-R5 · scan · `level_players_active` was never decremented

The active-player count was incremented only in `player_start_inner` and never
decreased. **Fixed:** the death transition (I-R3) decrements it (guarded at 0),
and `main_start_game` increments it on join so the live join/die paths balance.
The two increment sites are unified when I-09's full spawn path lands.

### I-R6 · WP-10 · Thief wealth power-bit constants were wrong

`thief._player_wealth` had `_POWER_SPEED`, `_POWER_MAGIC`, and `_POWER_FIGHT`
pointing at the wrong bits (FIGHT, REFLECT, and MAGIC respectively). The
Character Powers enum (`05_data_reference.md` §3, 0x9048E0) is
SPEED=0, ARMOR=1, FIGHT=2, SHOTSPEED=3, SHOTPOWER=4, MAGIC=5. **Fixed:**
corrected all six masks and added a targeting regression test. (Resolves the
former Q-2 — the layout was documented after all.)

### I-R7 · WP-6 · forcefield damage was charged to every player unconditionally

`main_move_players` applied forcefield contact damage to every active player on
every frame the field colour was lit, with no check that the player was
actually on a forcefield — so a hero standing still in any maze with a lit field
lost ~1 HP/frame and died in seconds. The disassembly of the call site
(0x4AA42-0x4AA68) shows the damage is gated on a zero `invuln_timer` **and** a
non-zero `check_forcefield_collision` (0x53346). **Fixed:** added a minimal
`_check_forcefield_collision` (player's current cell holds a `FORCEFIELDHUB`)
and the acid gate; the forcefield test now stands the player on a field cell,
and a new test asserts a lit field off the field deals nothing. Surfaced by the
playable runner (a level-1 hero was dying while idle).

### I-04/I-11/I-13/I-17/I-19/I-20 · ROM tables transcribed from row76.bin

The six blocked ROM tables were transcribed directly from the game ROM
(`row76.bin`, which maps game address `A` to file offset `A − 0x40000`,
big-endian; verified against the known `forcefield_damage_table` at 0x5813C and
the `maze_checknum` prologue probe). Each table is now a literal in the code
with its ROM address in a comment, verified byte-for-byte against the ROM:

- **I-19 `potion_effect_matrix` (0x5DA98, 448 B)** — real 28×16 matrix in
  `potions.py`. It confirmed every documented invariant *and* replaced the
  "always kills" placeholder with real per-character damage: a Warrior potion
  weakens a Ghost 4→2 (survives); Wizard/Elf/enhanced destroy it; an Elf potion
  demotes GEN_GHOST3→GEN_GHOST1. Tests updated to the real outcomes.
- **I-17 dragon path programs (0x5D578, 5×16 B)** plus `dragon_fire_segment_tbl`
  (0x5D4B8) and `dragon_head_pics` (0x5D528) — real programs in `dragon.py`,
  selected by `dragon_path_num`. Tests updated to program 0's fire positions.
- **I-13 `monster_contact_damage_table` (0x57A2E, 64 words) — tier-exact for the
  melee families.** Disassembly of `monster_playerhit` (0x495A6) + its 10-way
  jump table (0x49620) gave the exact recipe: `row = (hpos & 0xF) −
  mazeobj_hsize_tier_tbl[type] + 2 + per_type_offset`, then
  `damage = table[row*4 + character (+0x20 armored)]`. **Implemented** for the
  types whose behaviour is unambiguous: Grunt/Demon/Sorcerer/Aux-Grunt (offset
  +3, `_CONTACT_ROW`) now scale contact damage with the monster's live strength
  tier; **Ghost** (offset +0) additionally removes itself on contact (the kill
  path — ghosts explode); **Lobber** deals **no** contact damage (its handler is
  the empty epilogue 0x49A32 — only its thrown shots hurt). Acid, Super
  Sorcerer, Death, windup and kill scores are all implemented and verified
  against ROM execution.
- **I-04 `shot_damage_base_tbl` (0x596B6), `shot_damage_rand_tbl` (0x596C2),
  `monstshot_damage_tbl` (0x596CE)** — real bytes and exact row selection in
  `shots.py`. The
  transcription also surfaced two bugs, fixed here: the rand classes are {2, 8}
  (the code had {2, 10}), and the shot-power upgrade bit is 0x10 / POWER_SHOTPOWER
  (the code had 0x1000).
- **I-11 treasure countdown speech (0x5AB64, 11 longwords)** — real speech IDs
  in `exits.py`; `_countdown_speech` now speaks the number each second.
- **I-20 demo streams (0x5818C/0x581C4/0x5825A/0x5825C)** — real recorded input
  streams in `attract.py`; `attract_demo_init` installs them and selects the
  player-1 Elf. Full 0xFE joins/stream switching and the attract-sound option
  are implemented.

### I-01 · WP-5 · Player speed — resolved by disassembly

Was a flat 2 px/frame guess. Disassembly of `main_move_players` (0x4A92C-0x4A942)
showed the speed is read from `player_speed_normal` (ROM 0x580A8, transcribed
into `players.py`) at index `character + 4 × extra-speed-power`: base
Warrior/Valkyrie/Wizard = 0x80 (**2 px**), Elf = 0x100 (**4 px**), and the
extra-speed power (POWER_SPEED_BIT 0) raises everyone to 0x100 (4 px). **Fixed:**
`player_try_move` now uses per-character speed and the `player_anim_rate`
0x580B8 boost; regression tests cover both.

### I-10 · WP-15 · Moving-exit timer — resolved by disassembly

Was 0x78 ("approximate"). Disassembly of `main_exit_move` showed the game's
`exit_move_timer` (0x904A08) is loaded with **#0x12C (300 frames)** both at level
setup (0x43B90) and on reload (`move.w #0x12c,(a0)` at 0x52A74). The
disassembly also confirmed the ExitMoves gate is `level_flags & 0x4000`
(= `level_flags_3 & 0x40`, as implemented) and the relocation plays sound 0x31.
**Fixed:** `_EXIT_MOVE_TIMER_RELOAD` and the state default are now 0x12C; the
reload-value test updated.

### I-09 / I-21 / I-22 · subsystem-isolation rule lifted, cross-imports wired

The subsystem-isolation rule (subsystems never import each other) existed only
to keep parallel subagents from colliding; with that constraint removed, the
three issues that were purely a missing cross-import are fixed:

- **I-09 · WP-16** — `main_start_game` now calls the real
  `players.player_join_finalize` (setting `ALIVE_HERE` and running the join
  speech / HUD hook) instead of a bare status assignment. The first-player bonus
  and `level_players_active` accounting are preserved; the MOB spawn
  (`player_start_inner`) still needs a maze (I-08).
- **I-21 · WP-20** — `one_time_init` now calls `eeprom.eeprom_load_settings`
  (config load, §5 step 6) and hands off through the real
  `attract.start_attract_screen(TITLE)`, dropping the duplicated timer constant.
- **I-22 · WP-8/WP-7** — `monster_playerhit` now calls
  `shots.death_damage_accumulate` (made public) on Death contact, adding 4 (or 3
  with the armor power) to the per-player counter and dismissing the Death MOB
  past 200 — so Death is killable by contact, not only by supershots. Two
  regression tests added.

---

## Notes (not bugs, but worth remembering)

### N-02 · WP-7 · `player_create_shot` — implemented (firing)

**Resolved.** `player_create_shot` now spawns a shot in the firing player's
fixed channel (slot `player_index + 1`, in `SLOT_PLAYER_SHOTS`), seeding
`shot_dx/dy` from facing and gating on a free channel so a held Fire button
fires one shot at a time; the shot-speed power (bit 3) raises the speed. It
mirrors `monsters.monster_create_shot`. Tested in `test_level_transition.py`.
**Velocities now exact:** `_SHOT_VELOCITY` is transcribed from the ROM
`shot_velocity_x/y` tables (0x576E2/0x57792) — base rows 0-7 and the
shot-speed-power rows 8-15 — mapped by `_DIR_TO_SHOT_ROW`. This corrected the
diagonal speed: the ROM moves diagonals 0x100 (4 px/axis) vs cardinals 0x180
(6 px), where the old delta×speed model moved diagonals 6 px/axis (too fast).
The character shot sounds (Axe/Sword/Fireball/Arrow), projectile animation,
monster velocities and lobber arcs are implemented.

### N-03 · players.py · shadowed `@stub player_try_move` placeholder

**Resolved.** The isolation-era `@stub def player_try_move` and its now-unused
stub import were removed; only the real WP-5 implementation remains.

### N-04 · isolation-era duplication cleanup

**Resolved.** Subsystems now share `sound.sound_play`; the duplicated local
queue helpers and dead isolation-era stub marker are gone.

### N-05 · `play.py` · the playable runner and its remaining gaps

`gauntpy.play` (`uv run gauntpy-play`) is a minimum playable runner: it loads a
maze, drops a hero in (via the real spawn path, I-08), and drives the real
`game_frame` at 60 Hz in a pygame window with keyboard movement, genuine wall
collision, HUD, and health drain. The hero renders with its **real class
sprite** (gex's `heroes.jsonc`; see N-06); pictures come from `maze.py` now
(I-24) and the camera is the real `main_scroll_playfield`, converted to the
viewport by the compositor (I-23 — the old `_center_camera` workaround is gone).
Item pickup, firing (N-02),
and **level-to-level exits (I-12)** all work — walk into an exit and the next
level loads, so the runner now spans multiple levels. The **front-end flow**
works too: by default the runner drops mid-level, but `--attract` boots through
`one_time_init` → attract and lets you insert a coin (key `5`), pick a class,
and press Magic to start, driving the genuine `coincheck` →
`character_select_input_update` → `main_start_game` → spawn path (see the
"Resolved · front-end session flow" entry). The attract, high-score, legend,
and character-select routines write alpha VRAM rendered in the **real ROM alpha
font**, so `--attract` shows arcade-faithful text throughout, not a dark
window; the DEMO attract screen shows a real maze, each exit plays a "LEVEL
COMPLETE" bonus tally, and the title uses the ROM-native pixel wordmark. It is
the integration harness that surfaced I-R7, I-23, and I-24 — all now resolved.

### N-06 · gex sprite-data coverage (complete)

gex's `data/` now carries every table gauntpy needs to render the game world,
all extracted from the ROM (doc/04 §8, doc/05 §5–§8) and consumed by
`assets.py`. An audit confirms **every placed maze object type (0–63) resolves
a sprite** (the two `0x8001` marker types, EXIT/TRANSPORTER, render via their
own animated MOBs by design):

- **Monsters** — all ten families, **walk + idle** (`monsters.jsonc`; idle from
  the 0x40DB2 pointer table, equals walk for the four NULL-moving families).
- **Heroes** — four player classes, walk/idle/fight/shoot (`heroes.jsonc` +
  `heroes.py`, per-class palette).
- **Thief** (mugger reuses it) — walk/idle/walkcompact (`npcs.jsonc` +
  `npcs.py`).
- **Projectiles** — three shot tables, 2×2 sprites (`projectiles.jsonc` +
  `projectiles.py`, tile set + `projectile_stamp`).
- **Dragon** — head/body/pose/delta tables and runtime four-segment composition
  (`dragon.jsonc` + `dragon.py`).
- **Effects** — score-popup / floating-star picture tables (`effects.jsonc` +
  `effects.py`, 3×3 `star_stamp`).
- **Object parameter tables** — the four master 64-entry tables
  (`objparams.jsonc` + `objparams.py`: `base_picture`, `hpos_correction`,
  `vpos_offset`, `hsize_tier`, 0x5858C–0x5870B). **`base_picture` is the key
  addition**: it maps each object type to its picture, which is what lets
  gauntpy set `mob_picture` on decoded maze objects (previously always 0) so
  items, treasure, keys, potions, power-ups, and generators all render.
- **Items** — full pickup stamps already present; `items.py` now also exposes
  `item_stamp_for_picture` / `ITEM_PICTURE_INDEX` so a placed object's picture
  resolves straight to its stamp.

gauntpy's `assets.sprite()` dispatches pictures across projectiles, dragon
segments, effects, typed creatures/heroes/NPCs, items and sized raw ROM blocks.
The base-picture pass now lives in its proper
home — `maze._create_generic` writes each object's picture at placement (I-24) —
so decoded objects render end to end without any runner-side stamping. The
picture→sprite index uses explicit entity-kind disambiguation where art is
shared (notably Wizard/Sorcerer), so each MOB keeps the correct palette bank.

### Q-1 · Environment · pytest tmp-dir permission errors — RESOLVED

`test_eeprom.py` and `test_render.py` used to error with
`PermissionError: [WinError 5]` when pytest built its default `tmp_path` base on
`W:\zTEMP\TEMP` — an environment ACL quirk, not a code defect. **Fixed by the
environment owner;** the suite now runs clean with no `--basetemp` workaround.

### Q-2 · WP-6 · Distinct player-death sound

**Resolved.** Death uses the character-specific ROM commands 0x14–0x17
(Warrior/Valkyrie/Wizard/Elf).
