# Gauntlet II — Game Subsystems

*In-depth analysis of all major game subsystems in the Game ROM (row76.bin).*

---

## 1. MOB ID System & Maze Position Abstractions

**Confidence: Verified** for ranges, fixed assignments, and position encodings.

### 1.1 MOB Hardware Arrays

The hardware supports 1024 MOB slots (IDs 0–1023). Each MOB has 4 words of hardware state in parallel VRAM arrays:

| Array | Base Address | Per-MOB offset | Contents |
|-------|-------------|---------------|----------|
| `mob_picture` | `0x902000` | id × 2 | Tile number (bits 14-0), software flag (bit 15) |
| `mob_hpos` | `0x902800` | id × 2 | X position (bits 15-7), flags (bits 6-4), palette (bits 3-0) |
| `mob_vpos` | `0x903000` | id × 2 | Y position (bits 15-7), spare (bit 6), width-1 (bits 5-3), height-1 (bits 2-0) |
| `mob_link` | `0x903800` | id × 2 | Maze object type (bits 15-10), next link (bits 9-0) |

Plus one software-only parallel array:

| Array | Base Address | Per-MOB offset | Contents |
|-------|-------------|---------------|----------|
| `mob_state_link` (`mob_anim`) | `0x904066` | id × 2 | Object-specific auxiliary state (bits 15–10) plus universal backward link (bits 9–0) |

### 1.2 MOB ID Assignments

**Fixed IDs (0–29):**

| ID Range | Purpose |
|----------|---------|
| 0 | Linked-list null terminator |
| 1–4 | Player shots |
| 5–8 | Demon and Super Sorcerer shots — also where `dragon_fire_setup` puts the dragon's fire |
| 9–12 | Lobber shots (the only channels that use the 0x479C2 arc accumulator) |
| 13–16 | Shot explosions, and the sparkles `tport_cycle_start` makes (§7.1) |
| 17–20 | Floating score popups |
| 21–24 | Player exit animations |
| 25–29 | Transporter animations: 25–28 for the heroes, 29 for the thief |

**Dynamic IDs (32–1023):** maze objects — monsters, generators, items, doors, exits, transporters, forcefields.
A maze object's ID is its cell, and cells 0–31 are the reserved top row, so no maze object
is placed in slots 30 and 31. They hold that row's wall markers (§5.3).

### 1.3 Two Levels of Position Abstraction

**Slot positions** (maze grid): A 10-bit value encoding row (bits 9:5) and column (bits 4:0) in the 32×32 tile maze grid. Used in `mob_link`, the tport/exit position tables, and slot-based collision detection.

**Pixel positions**: The actual pixel X/Y stored in `mob_hpos`/`mob_vpos`
(bits 15–7 = pixel coordinate, so one pixel is 0x80 field units). For an
unadjusted maze slot, `pixel_x = column × 16` and the vertical field is
`(31 − row) × 16` — it counts up from the playfield floor. The words are built
as `slot << 11` and `((slot & 0x3E0) ^ 0x3E0) << 6`. Individual object
constructors may then apply
sprite-origin corrections.

---

## 2. MOB Animation System

**Confidence: Verified** for state fields, lookup indexing, and live animation
paths unless an individual legacy entry is labeled otherwise.

### 2.1 Multiplexed MOB State/Back-Link (`0x904066`)

Each slot has a word at `0x904066 + mob_id × 2`. The old name `mob_anim` describes ordinary monsters but not the array's general role:

| Object/use | Bits 15–10 |
|------------|------------|
| Ordinary monster | Bits 15–13 animation counter; bits 12–10 direction |
| Player MOB | Player number, recovered with `state >> 10` by shot-hit handling |
| Door tile | Four-bit adjacent-door/shape mask in bits 13–10 |
| Forcefield hub (type 0x3F) | Segment/graphic variant; `pf_floor_update` selects table 0x5BA70 from the upper state bits |
| Movable wall | Hit accumulator in units of 0x400; dissolves at 0x6400 (25 hits) |

Bits 9–0 always hold the previous MOB ID in the software depth-sorted list. A precise general name is therefore `mob_state_link`; documentation retains `mob_anim` as a historical alias where discussing monster animation.

### 2.2 Player Animation Modes

Players have four animation modes, selected by `main_move_players` at
0x4AB08–0x4AC2A after movement/forcefield processing. `direction` below is the
ROM-facing value (up, up-right, right, ... up-left), and every table is indexed
by character first:

1. **Standing/idle:** Tile from `anim_table_idle` (0x58A4A), indexed by
   `(direction, char_type × 8)`. The counter does not advance.

2. **Walking:** Tile from `anim_table_walking` (0x58A8A), indexed by
   `(anim_counter/4 & 3, direction, char_type × 32)`. The branch is taken,
   and the counter increments after the lookup, only when the movement result
   saved at `-6(A6)` (0x4AA28) differs from 0xF0. That local starts each
   player at 0xF0 (0x4A7F0) and receives `player_try_move`'s result word,
   which reports axis *steps* rather than displacement (§4.2). A hero sliding
   one pixel along a wall, or walking left through a pickup, therefore shows the
   idle or shooting picture while it moves, and a hero shoving another hero walks
   in place. A hero pushing a movable wall stands still, in the idle picture, on
   the frames that move the wall, and shows a walking picture on the frames when
   it steps up to it.

3. **Fighting:** A nonzero `player_fighting_dir` selects
   `anim_table_fighting` (0x5884A), indexed by
   `(anim_counter/2 & 7, direction, char_type × 64)`, then increments the
   counter. The fighting-direction word is the active-combat latch; the picture
   table uses the current facing. The latch holds the direction the fight began
   with plus one, and 0x4A9A4-0x4A9BC clears it when
   `(player_fighting_dir - direction) & 7 >= 3`, so a hero may turn one step either
   way and keep fighting. A wider turn ends the fight, and with the latch clear
   that frame's move call runs and can start a new one at counter 0. A stunned
   hero skips this test (0x4A91C). A MAME capture of the demo poked to make lobbers
   shows it: the Elf turns at iteration 5496 and the picture restarts on the new
   facing's first fighting frame.

4. **Shooting:** `player_shooting` selects `anim_table_shooting` (0x5874A),
   indexed by `(anim_counter/4 & 3, direction, char_type × 32)`. The
   held-Fire gate in `main_handle_shots` (0x47B1A–0x47BF6) resets the counter
   and arms this state. The gate runs inside the channel loop, at each free
   player channel's turn (0x4754A): a shot in an earlier channel that stuns the
   hero first makes the gate refuse the press (0x47B7E), and a channel whose
   shot is live, consumed or removed this frame skips the gate; `main_move_players` increments it and calls
   `player_create_shot` when the prior counter equals that player's
   `fighting_anim_end` word (the shipped values are all 3). The branch then
   ends the throw (0x4ABF4-0x4AC0A): it clears `player_shooting` once the
   prior counter exceeds 15, or exceeds 8 with Fire released. Because the
   walking branch has priority, a hero that walks away mid-throw keeps the
   flag until a later non-walking frame clears it. `main_handle_shots` runs
   before `main_move_players` advances the demo stream, so a newly loaded
   recorded Fire starts its throw on the following frame.

**Invisibility flickering:** All the time the invisibility power-up is active, the frame counter is ANDed with a mask from `invisibility_flash_masks` (0x58070), chosen by the time left (`timer >> 7`). When the result is zero, the player's MOB picture is set to `0x1709` (blank). The mask is 1 until 384 frames are left, then 2, and 4 for the last 128, so the blink slows as the power runs out.

### 2.3 Monster Animation

A monster's animation counter is bits 15–13 of its state word (§2.1). It steps
by 0x2000 and, with the direction in bits 12–10, indexes the family's 64-entry
picture bank (`05_data_reference.md` §7). The monster pass steps it only on its
own cadence (§2.5). In normal play a walking monster steps every fourth frame, and
a Lobber, Acid or IT every other frame. When the counter wraps,
the family's bytes in `monster_oddangle_table` (0x40E1E) preload it, which sets
how many steps the next action lasts. §3.3 gives the states, the bank each
picture write selects, and the per-family special cases.

### 2.4 Player Palette Handler Stubs

**Confidence: Verified.** Player setup selects one power-cycle and one
hurt-cycle handler from the character-indexed pointer tables at 0x57842 and
0x57852, then writes those addresses into the eight RAM JMP stubs at
0x905F00–0x905F2F. VBLANK calls the installed stubs with the cycle byte offset
in D0 and source/destination palette pointers in A1/A2. The eight ROM leaves at
0x404A0–0x40527 are therefore live callable code even though no static direct
call targets them; each preserves registers and copies the character-specific
palette words for its power or hurt effect.

### 2.5 How Animation Is Timed

**Confidence: Verified** by disassembly of every instruction in the game ROM
that reads `frame_counter` (0x904006, or its low byte 0x904007), and by
gauntpy's frame-by-frame lockstep against the ROM.

Two clocks drive what moves on screen.

**Counters of their own.** A hero's picture steps with that player's animation
counter, which advances on each frame the hero walks, fights or throws (§2.2).
Sparkle effects keep a byte counter each (§7.1), and the thief keeps its own
in `thief_anim_counter` (§9.1). The dragon (`dragon_anim_ctr`), the transport flashes
(`player_tport_phase`, `tport_frame_counter`), an exit that moves (`exit_move_timer`)
and the pads' colour cycle (`tport_cycle_divider`) have counters too. An action's
animation starts when the action starts,
so two heroes who set off on different frames walk out of step. A monster mixes
the two: its picture comes from the counter in its state word (§2.3), but the
frame counter decides on which frames that counter moves.

**The frame counter.** The effects in the table below read `frame_counter`. Only the
main loop
advances it, once per pass (0x42A86), and the attract demo's start clears it
(0x44524). A mask on it chooses the frames an effect acts on, so every instance
of the effect shares one phase, and a pass that runs late holds them all back
together. Under the OS the same word is a scroll shadow (`01_hardware.md` §10);
the game never reads it as one.

The monster pass reads the counter once (0x40EAA) and works from a word derived
from it. In normal play the word is twice the counter (0x40EEC), so a mask of 6
passes every fourth frame and 0x1E every sixteenth. While
`monster_slowmo_timer` (0x9048B2) runs, the pass is skipped on even frames and
the word is the undoubled, odd counter, so the same masks pass every eighth and
every thirty-second frame. Slow motion halves every monster cadence in real time
and leaves it unchanged per monster pass.

| Site | Routine | Test | What it times |
|------|---------|------|---------------|
| 0x40304 | `game_vblank` | `frame & 0xFC`, mirrored at 0x80 | The panel logo's colour (alpha colour 23, 0x91002E) fades from blue to black and up to red through the 32 words at 0x405E8, and back again: a step every 4 frames, a cycle every 256 frames (about 4.3 s) |
| 0x40328 | `game_vblank` | `frame & 0xF`, then bit 4 | The IT label: alpha palettes 12–15 go dark or lit every 16 frames (§4.5) |
| 0x403C4 | `game_vblank` | `frame & 1` | The trap and stun floor pulse steps on VBLANKs that find the counter even (§7.4) |
| 0x4059C | `main_cycle_tport_and_ffield` | `(frame & 0xC) >> 1` | The forcefield's lit colour, one of four, a new one every 4 frames (§7.4) |
| 0x40EAA | `monsters_everything` | derived word `& 6` | Treasure glints through its three pictures, and winding-up monsters step their animation: every 4th frame |
| | | `((slot·2 \| 2) ^ word) & 0x1E` | Each monster re-aims, and each generator gets its turn, once every 16 frames: when `frame & 0xF` equals `(slot \| 1) & 0xF`. Only the eight odd frames are used. An even slot shares its frame with the odd slot after it, and a cell with the one below it |
| | | `word &` the family's second byte at 0x40E1E | A walking monster steps its animation: every 4th frame (mask 6), or every other frame for a Lobber, Acid or IT (mask 2). IT's wind-up uses the same byte. A ghost standing still steps every 8th frame, by its first byte (0x0E) |
| | | `word & 0x1E` | Acid's wind-up steps every 16th frame |
| 0x457DE, 0x4580C | `main_score_display` | `frame & 3`; bit 2 | One player's panel each frame, in turn; score digits in alternate 4-frame halves |
| 0x4670C | `main_health_countdown` | `frame & 0x3F` | The flat health drain, every 64 frames (§4.3) |
| 0x475BC | `main_handle_shots` | `(frame ^ channel) & 1` | Each projectile channel's counter steps down on alternate frames and picks the shot's picture, so the picture can change every 2 frames. Below 0 it restarts from `shot_counter_reload` (0x578C2), which sets how many table entries the shot cycles through: 16 for the Warrior's axe, 2 for most shots, 1 for the Elf's arrow. At 0 a Lobber's rock lands and the dragon's breath ends |
| 0x478CE | `main_handle_shots` | `frame & 1` | The dragon's breath, the only shot with both strength bits (0x30), moves only on even frames |
| 0x4A838 | `main_move_players` | `frame & 7`; bit 3 | Invulnerability costs 2 and 1 health on alternate eighth frames |
| 0x4A8CC | `main_move_players` | `frame & 0x30` | A dizzy hero's stick remap (`dizzy_direction_remap`, 0x4A4FA) moves to its next row every 16 frames |
| 0x4A950 | `main_move_players` | `player_anim_rate & frame` | A hero's speed gains 0x80 on frames where `mask & frame` is nonzero: a fractional average speed, not a picture |
| 0x4AC5E | `main_move_players` | `invisibility_flash_masks[timer >> 7] & frame` | An invisible hero's picture is blanked (0x1709) where the result is 0: on alternate frames with plenty of time left, then 2 and 4 frames at a time as it runs out, so the blink slows |
| 0x4DE80 | `score_screen_color_cycle` | `frame & 0xF` | The high-score screen's colour rain moves one step every 16 frames |

The table at 0x405E8 is named `vscroll_alpha_gradient` for continuity, but the
word it is indexed by is the frame counter, not a scroll value: `game_vblank`
runs only while the game is in charge, attract mode included, not under the OS.

---

## 3. Monster System

**Confidence: Verified** for dispatch, movement/combat contracts, type ranges,
and table consumers.

### 3.1 Main Entry Point (`monsters_everything`, 0x40E6A)

Called once per frame while a hero is on the level (0x49048) and no dialog is up (0x42AAA). It walks
the on-screen arc of the depth chain, not every MOB slot, and moves, animates and spawns what it
finds there. On a potion's frame, when 0x90401E and 0x904020 differ (0x40E9A), it runs the potion
scan at 0x41532 instead (§4.6).

Before dispatch, `main_move_monsters` builds the two culling origins at
0x904A62/0x904A64. The tests at 0x40FF6–0x4101A are unsigned 16-bit
subtractions over the `pixel << 7` position words, so overflow is the
horizontal or vertical seam of one 512-pixel maze, not an error: `512 << 7` is
exactly 0x10000, so plain 16-bit arithmetic wraps at the seam on its own.
Horizontally the accepted span is 0x7F80 units (255 pixels); vertically it is
0x8380 (263 pixels) in the upward coordinate frame. A port that rescales the
position field has to rescale this modulus with it, or seam-visible monsters
freeze as soon as the camera register wraps from 0 to 511.

The preceding SLIP-chain window wraps independently. At 0x49076 and 0x490AC
the ROM computes its stop/start lookups from `(pf_vscroll_lo + 0x118) & 0x1F0`
and `(pf_vscroll_lo - 8) & 0x1F0`, then indexes the word table through its
biased `priority_bucket_heads_tail` base at 0x905F82. Both the culling
predicate and this chain arc must wrap. Clamping either lookup at band 63
omits the row-zero side of the arc when the camera crosses the vertical seam,
leaving visible monsters neither moving nor animating.

The walk processes the start entry itself and ends on reaching the stop entry,
without processing it (0x414CE-0x414DC). Both the culling origins
and the SLIP lookups read the scroll registers that `main_scroll_playfield`
has already advanced this frame, so the camera decides which creatures act:
a one-pixel difference in its target is enough to move a creature across the
0x8380 culling edge (§17).

The stop marker is `monster_iter_ptr` (0x904A60, a doubled slot), and it can move
while the walk runs. A creature that is the marker and steps or teleports into a
free cell takes it along (0x41386, 0x410AC). One that removes itself, exploding on a
hero for instance, hands it to the chain's tail (0x9049DE), and clears the walk's
finish flag, a stack local that starts at 1
(0x414FE–0x4151A). With the flag clear, reaching the marker does not end the walk: it
processes the new marker, steps the marker on to the record after it, sets the flag
again and stops there (0x414D8–0x414FA). The link of each record is read before it
is processed and a zero link wraps to the chain's first record, re-read at that
moment, so a removal cannot strand the walk. Both cases arise only when the walk
starts on the marker, which it does when the band heads either side of the screen
name the same record; then the whole chain is walked. Stuffed-RAM runs of the ROM
under Unicorn confirm both (gauntpy S-281).

### 3.2 Monster Dispatch

`monsters_everything` does NOT use a jump table. Instead, it uses a single shared handler with conditional branches:

```
0. Is type treasure (0x2E, tested at 0x40FBA before culling)?
   YES → on frames where (frame_word & 6) == 0, add 9 to the picture,
         wrapping 0x99A back to 0x987 (the chest shimmer); next entry
1. Extract type from mob_link bits 15-10; skip types outside 0x12–0x2D
2. Is type a generator (types 28–45)?
   YES → generator spawning code (0x41026)
3. Is type a super sorcerer (26)?
   YES → special sorcerer placement/teleport handler (0x4106A)
4. ALL other monster types (18-25, 27) → shared handler at 0x4119A
```

### 3.3 Shared Monster Handler (0x4119A)

Uses `mob_hpos` flag bits to determine monster state:

| Bit 5 | Bit 4 | State | Behavior |
|-------|-------|-------|----------|
| 1 | x | Striking a hero | Every fourth frame, add 0x2000 to the state word and show the bank at 0x40DDA. Only when that wraps, preload the counter with the family's byte 3 and try a step at 0x4126A: a hero still in the way takes the damage (§3.7), a free cell clears the bit |
| 0 | 1 | Attacking | Advance the attack animation by 0x2000 per step; on carry, clear bit 4 and call `monster_find_and_shoot`, otherwise select the attack animation bank |
| 0 | 0 | Walking | Apply the `((slot \| 2) ^ frame) & 0x1E` turn stagger, call `monster_find_and_shoot`, then fall into the movement body |

The bit-4 state is an *attack-animation* state rather than a separate pursuit
mode; both it and the walking state reach `monster_find_and_shoot`. If that call
started a shot, which sets bit 4, the creature shows its wind-up and does not step
that frame (0x41264). Otherwise both fall
through to the same movement/collision body, which writes the H/V words and
calls `move_mob_slot` on a clear destination or `monster_playerhit` when the
destination holds a player (0x41336–0x413C2). After the hit,
`apply_direction_from_delta` (0x41B7E) turns the creature toward the hero.
It is not the aiming picker: it subtracts full 16-bit position words, starts
from up-right, treats a horizontal gap under 0x400 (8 pixels) as aligned
(up), then a vertical gap under 0x400 as aligned (right, which wins when both
are), and folds the signs arithmetically, `(0x20 - d3) & 0x1C` for a hero to
the left and `(0x30 - d3) & 0x1C` for one below. A hero seven pixels lower
is therefore "level" here although the aiming code would face diagonally, except
for demons and lobbers, whose own aiming threshold is 8 pixels.

The picture is not refreshed on every path. A move into a free cell jumps to
the tail at 0x41454 with the old picture, and gated arms continue at 0x414BE
without touching it. Each write names its bank:

| Site | Bank | When |
|------|------|------|
| 0x414A4 `monster_update_anim_tile` | Walking, 0x40DB2 | The tail's frame mask passed and the creature is not in its attack state (0x4149E); an attack or blink ended (0x4141C, 0x41492); a refused step after an action (0x41430); contact without bit 5, as when a lobber touches a hero (0x413D8) |
| 0x411B0, 0x413DC | Striking, 0x40DDA | A striking frame that did not wrap; contact with bit 5 set |
| 0x41208 | Throw 0x595B6 for lobbers, otherwise 0x59536 | A wind-up frame that did not wrap, or an action that just set the attack flag (0x41264) |
| 0x41412 | IT special, 0x594B6 | IT's frames after a shot hits it; acid's bit-4 frames leave the picture alone |
| 0x410CA | Idle, 0x58C0A | Super Sorcerer after it teleports |
| 0x410E4, 0x41190 | Super Sorcerer fade, 0x59636 | Its fade-out frames, and when it fires |
| 0x4148A, 0x410FA | Blank, 0x1709 | A sorcerer blinks out; the Super Sorcerer finishes fading |

Both contact paths (a blocked probe and an occupied destination) join at 0x413B0
and end at that write, without running the animation tail. The probe path takes
the blocker as a hero only by its H palette nibble, 0x0C or more (0x4129A-0x412A6),
so a hero's cell holding a transport placeholder (palette 0) only blocks. Ghost, lobber,
Super Sorcerer and IT have null entries at 0x40DDA.

**The `D6` monster-index offset. Confidence: Verified** by disassembly at
0x40FAE–0x41022 and 0x411BA–0x41460. Throughout the loop body `D6` is **not**
an object type. `monster_loop_core` loads the `mob_link` high byte and masks
0xFC, giving `object_type × 4`, then subtracts 0x48 (`18 × 4`), leaving

```
D6 = (object_type − MAZEOBJ_MONST_GHOST) × 4 = monster_index × 4
```

a byte offset with a four-byte stride into the ten-record monster-index tables
(`monster_anim_walk_ptrs` 0x40DB2, `monster_anim_strike_ptrs` 0x40DDA,
`monster_oddangle_table` 0x40E1E) and into the per-family stack configuration
read at `0xA(A7,D6.w)`. The surrounding bounds tests use the same scale:
`bcs` after the subtraction rejects types below 18, `cmpi.w 0x6C` (`27 × 4`)
rejects types above 45, and `cmpi.w 0x24` (`9 × 4`) is the creature/generator
split at type 27.

The former text quoted these offsets as "type" values, which contradicted the
Maze Object IDs enum and §3.2 (the latter correctly names Super Sorcerer 26).
The correspondence is:

| `D6` offset | Monster index | Object type | Name |
|-------------|---------------|-------------|------|
| 0x0C | 3 | 21 (0x15) | Lobber |
| 0x10 | 4 | 22 (0x16) | Sorcerer |
| 0x1C | 7 | 25 (0x19) | Acid |
| 0x20 | 8 | 26 (0x1A) | Super Sorcerer |
| 0x24 | 9 | 27 (0x1B) | IT |

**Special-case handling within the attack (bit 4) state. Confidence:
Verified** at 0x411D2–0x4121E and 0x413E6–0x41428:

- **Sorcerer** (offset 0x10, type 22): branches straight to the shared
  movement/collision body at 0x4126A, bypassing the frame gate, the
  attack-animation advance, and `monster_find_and_shoot`. The former claim that
  it "skips physical movement; only animates and shoots from distance" was
  **Contradicted**; it is the shooting path that is skipped. For a sorcerer bit 4
  means blinked out: 0x4148A blanks its picture, and it goes on walking unseen until
  the counter wraps again and 0x41492 clears the bit.
- **Acid** (offset 0x1C, type 25): loads the literal 0x1E and ANDs it with the
  frame byte at 0x413FA, so the puddle acts only when that byte `& 0x1E` is zero.
  The byte is the monster pass's doubled word (§2.5), so that is once every 16
  frames, or every 32 under slow motion; "every 32 frames" was the slow-motion
  rate. The former "fixed direction advance value"
  description was **Contradicted**: 0x1E is a rate mask, not a direction. The
  acid path also substitutes this literal for its own
  `monster_oddangle_table` +1 byte (which is 0x02).
- **IT** (offset 0x24, type 27): takes its rate mask from
  `monster_oddangle_table[D6+1]` (0x02, every other frame) through the same gate and
  shows `anim_tiles_it_special`. This is not its chase, which is the walking state.
  Only a shot puts IT here (0x4BC48-0x4BCAE): it stands still for eight steps, 16
  frames in normal play, then walks on in the direction its animation counter held
  when it was hit.
- **Lobber** (offset 0x0C, type 21): selects `anim_tiles_lobber_throw` where
  every other family selects `anim_tiles_monster_special_attack`
  (0x41208–0x4121E). This fourth special case was absent from the former list.

In the walking (neither bit) state the handler first applies a per-monster turn
stagger, `((slot | 2) ^ frame) & 0x1E`, and only then calls
`monster_find_and_shoot`; acid instead rolls a fresh random direction
(0x41222–0x41250). The roll is written straight into the state word's
direction field (`andi.w #$E3FF`, then `add.b` of `random(8) << 2` into the
high byte), so it is a ROM-compass heading, 0 = up.

**Monster speeds:** **Confidence: Verified** by disassembly at
0x40EEE–0x40F58. `monsters_everything` builds a seven-longword per-family
configuration on its own stack before walking the chain. All families start at
speed 0x80. The `level_flags_2` fast bits raise a family to 0x100, but only on
frames where bit 1 of the working frame word is set, so a "fast" family
averages roughly 1.5× the base rate rather than 2×. The separate override table
at 0x40E02 is then applied from the `level_flags` odd-angle bits under mask
0x73, patching the high byte of the same stack records for ghosts, grunts,
sorcerers, auxiliary grunts, and Death; the demon and lobber odd-angle bits are
outside the mask and have no record to install. The former claim that each
monster's movement is gated per frame by `random(32)` against its speed was
**Contradicted**: that comparison belongs to `handle_generate` (§3.4).
While `monster_slowmo_timer` (0x9048B2, historically `poison_timer`) is
non-zero the entire monster pass is skipped on even frames, halving every
monster's update rate. **Confidence: Verified** at 0x40EB0–0x40EE8: the timer
is decremented, sound 0x39 fires as it reaches zero and 0x38 at 0x1E, and
`btst #0,d6` / `beq 0x4152C` drops the whole walk on even frames. Its only
other accesses are `maze_new_level_setup`, which clears it (0x438C2), and the two
shot arms that start it (0x4B8B0, 0x4B9EA, §26); **no player-movement
code reads it**, so this is a global slow-motion effect on monsters rather
than a player debuff.

#### Super Sorcerer placement

**Confidence: Verified.** `supersorc_place` (0x5FDE0) relocates an existing
Super Sorcerer MOB rather than allocating one. It starts with the player index
in D0, tries all four players cyclically, and skips inactive players. For each
active player it tests three directions behind that player's facing direction:
straight back, then the two adjacent directions. The parallel tables at
0x5FDAC/0x5FDB2 supply direction biases `{0,-1,+1}` and required clear runs
`{4,3,3}`. Candidate cells must stay within rows 1–31, be visible, and be
empty except that the target Super Sorcerer's own slot is allowed. Empty means a picture word
of 0 (0x5FE80), so a random or cyclic wall that is out, which keeps its type, does not block. The walk
starts from `active_mob_ids[player]` itself, not a cell re-derived from the
player sprite's corrected H position. A second
eight-cell proximity scan rejects a destination if any MOB is within 0x7C0
in both rendered axes. On success the routine writes H as
`column*16-4`, V at the row anchor, preserves only low bits 0–5 of both words,
faces back along the chosen probe direction, and returns the packed destination
tile in D0.w. Those writes (0x5FF2C) go into the record where the creature
stands, before its caller moves it, so a destination that is its own cell (which
the emptiness test allows) still snaps it to that cell's anchor and turns it,
with no move;
after exhausting every player/direction it returns zero. The normal-stack
`supersorc_place_helper(target_mob_slot, starting_player_index)` at 0x5FDB8
loads the fixed MOB-array bases and converts the physical slot to the doubled
byte offset required by the register body. The creature's own blink draws a random
starting player (0x4108E-0x41094). Its only other caller is hand contact (0x527B4),
which passes the hero who touched it and draws nothing. There, 0x52782-0x52792 first
sets the state word to frame 7, rather than adding to it as the blink does. If the
search fails the routine changes nothing, and the contact arm itself turns the creature
toward that hero through `calc_direction` (0x52826).

### 3.4 Generator Spawning (inline in `monster_loop_core`)

**Confidence: Verified** by disassembly at 0x40F5C–0x41056 and
0x492C0–0x4930E. When the loop encounters a generator type (28–45) it first
applies a turn stagger: the generator acts only on the frame where low bits of
its doubled MOB slot match low bits of the working frame word (mask 0x1E), so
every generator in a level gets one turn per sixteen frames.

The number computed before the walk is a **spawn probability out of 32**, not a
live population count. It is `monster_spawn_probability_table[((game_settings & 0xE0) >> 3)
+ players_active − 1]` plus the signed `monster_spawn_probability_bonus` byte (0x90405F),
clamped to `level × 2` on every level except level 1, and forced to zero when
`frame_overflow` (0x904916) is set. `handle_generate` compares it against
`getrandom(32)` and returns without spawning when the random value wins. A negative
bonus does not lower the result. It is sign-extended to a word and the table entry is
added as a byte (0x40F7E), so the high byte stays set. The clamp's unsigned compare
(0x40F90) then gives `level × 2`, the level's maximum. On level 1, which has no clamp,
the word stays negative and the signed compare at 0x4930A never lets a monster through. The
former description referenced a `ram.monster_count` variable and a
max-monsters-per-type cap; neither exists in the shipped image
(**Contradicted**).

`handle_generate` (0x492C0) is the generator spawn routine called from the branch of `monster_loop_core` for a `D6` offset above 0x24 (0x41026). Its arguments are the generator's maze/MOB slot, generated monster type index, and spawn probability. On success it chooses a random starting cardinal direction, scans as many as eight neighboring cells using the padded tables at 0x57B50/0x57B68/0x57B80, requires a traversable empty cell, and creates the appropriate tiered monster there. In the special negative game state, `monster_generation_retry_timer` replaces the random probability gate.

### 3.5 Monster Find and Shoot (`monster_find_and_shoot`, 0x41750)

Picks a target, turns the creature toward it, and for demons and lobbers calls `find_unused_shot` and `monster_create_shot` if the attack conditions are met. A hero who is IT (0x9049DC) and not invisible is always the target, however far away (0x41762–0x417A6). Otherwise it is the visible hero with the smallest sum of the two absolute axis distances (0x417B4–0x4180E), with no limit on range; on a tie the higher-numbered player wins. Distances are taken between the high bytes of the position words, so they count in steps of 2 pixels and wrap at the maze's seams. Ordinary directional shooters resolve the aim to one of eight compass directions by comparing the two absolute player-axis deltas against per-class thresholds in `monster_shoot_axis_thresholds` (0x40D8A).

**Confidence: Verified.** **Lobber target leading (0x41946–0x41A22).** The lobber is the one shooter that predicts the target's future position rather than aiming at its current cell. Its branch:

- **Range gate (0x41946–0x41960).** Throw only when at least one absolute axis delta is ≥0x14 *and* both are <0x2C — a mid-range annulus. Too close reverses direction and bails (0x41876); too far bails outright.
- **Lead vector (0x41980–0x419CA).** For the chosen target (offset in `-0xC(a6)`), read `player_character` (0x9048E8→`d1`) and the target's **achieved movement word** (0x9048F0→`d6`). Each axis actually moved clears its active-low direction bit; 0xF0 means stationary. The neutral nibble maps to direction 8, whose padded entries at 0x580E8/0x580FA are zero, so a still or blocked player contributes no velocity lead. A power bit (`btst #0,0x19(a1,d0)` at 0x4198A) adds 8 to the byte offset, four entries, selecting the powered half of `lobber_lead_distance` (0x580C8). The scalar is multiplied by the direction's entries, which are 0 or ±2, and added to four times the current separation, in the 2-pixel units above; the horizontal separation first has 2 added (0x419BA).
- **Velocity store (0x419E4–0x41A10).** After `monster_create_shot`, the per-direction seed `lobber_shot_spawn_h_offset`/`_v_offset` (0x57BB8/0x57BC8) is scaled and subtracted from the aim to yield the launch velocity, written to `lobber_shot_vec_h`/`_v` (0x9048F8/0x904900) for the chosen shot slot. A lobber-throw sound (0x49) is played at 0x41A14.
- **Flight (0x479C2–0x47A58).** A lobber channel is the one projectile class that never reads `shot_velocity_x/y`. `monster_create_shot` seeds `lobber_shot_h_accum`/`_v_accum` (0x904A66/0x904A6E, indexed by `shot_slot - 9`) with the masked spawn position at 0x49216/0x4922A, and every frame `main_handle_shots` does `accum += vec`, then rebuilds the MOB word as `(accum & 0xFF80) + (word & 0x7F)` — position field from the accumulator, palette/flags (H) and packed sprite size (V) left exactly as they were. The seven bits under the position field are the sub-pixel remainder, which is what lets a lead of, say, 0xC0 per frame advance 1.5 pixels a frame instead of rounding to 1 or 2.

**With no target.** When every hero is invisible or gone, the hero offset in `-0xC(a6)` stays -1.
The aim then comes from locals nothing wrote (`08_known_issues.md`), and the Repulse test that
follows (`btst.b #1,0x18(a1,d1.w)` at 0x4185C, 0x418A8, 0x418DE, 0x41930 and 0x41ADA) reads 0x9048DF
in place of a hero's powers. That is the low byte of `active_mob_ids[11]`, the cell of the last monster
to throw from the fourth lobber channel. While its bit 1 is set, every creature but a lobber turns
the opposite way.

The demon branch (0x41A2E) uses `monster_shooter_in_view` but no full
line-of-fire walk or character/facing lead; it fires along `d3`'s compass
direction. Before the range test, 0x41A42–0x41AAE inspects only the immediately
adjacent muzzle cell. Empty cells pass, as do packed types 1, 10–12, 16, 25,
53–57, and 62. Destructible/invulnerable potions (types 51/52) do not, so a
potion directly beside the demon prevents creation of the shot. A potion two
or more cells away is not consulted by this gate: the demon creates its
fireball. Ordinary projectile collision later destroys a destructible potion;
an invulnerable potion survives the hit. The monster projectile does not
activate potion magic: `resolve_shot_hit` branches at 0x4BA32-0x4BA36 for
shot IDs 4-11, before the player-only flash and `potion_player` writes.

**The shooter restarts its animation (`monster_create_shot`, 0x4910E–0x4913E).** Firing sets the attack flag in the shooter's `mob_hpos` (0x4910E) and rebuilds its state word as `(state & 0x3FF) + (direction << 10)`. The shooter turns to face its shot, and the frame field becomes 0, so its wind-up always starts at the first frame however far through a walk cycle it was. A MAME capture of the demo with its monsters poked into demons shows this: slot 850 fires on walk frame 6 and its state word drops from 0xDF12 to 0x0312.

**Shot spawn geometry (`monster_create_shot`, 0x49192–0x49270).** The projectile inherits only the shooter's *position*: 0x49192/0x491A2 mask `mob_hpos`/`mob_vpos` with 0xFF80 before anything else, so the shooter's palette (which for a monster is its health nibble) and its 3×3 packed sprite size are discarded. The per-direction muzzle offset is added on top, and then three small constants land **under** the position field, replacing the low byte:

| constant | site | branch | meaning |
|---|---|---|---|
| `+0xD` | 0x491BA | demon only | palette bits 3–0, combined with the shared `+1` below |
| `+1` | 0x49258 | both | H low byte becomes 0xE for a demon shot and 1 for a lobbed rock; strength bits 0x30 stay clear, except that the Super Sorcerer sets bit 4 on its shot after the call (0x41178) |
| `+9` | 0x4926E | both | V low byte = packed sprite size, width−1 = height−1 = 1, i.e. a 2×2-tile 16×16 px projectile |

They are not pixel offsets — reading `+0xD`/`+9` as a 13 px right and 9 px up displacement misplaces every demon fireball by most of a cell and gives it the shooter's palette instead of its own.

### 3.6 Death (`death_potion_score`, 0x49446 and `death_damage_accumulate`, 0x49A3C)

**Confidence: Verified.** The former potion-AOE description was
**Contradicted**. `death_potion_score(uint16 doubled_death_mob_offset)` does
not scan or damage any object. It indexes the parallel tables at 0x579E2 and
0x579D2 with `death_hits & 7`, displays the selected floating-score variant at
the Death MOB, and returns the corresponding score in D0.l; its caller adds
that value to the player score.

`death_damage_accumulate(uint16 player_index, uint16 death_mob_slot, uint32
damage)` adds the low damage word to that player's counter at 0x904B3A. When
the total becomes greater than 200, it clears the counter, starts a
transporter-cycle effect on the supplied Death slot, and removes that MOB.
The monster/player contact path adds 4 normally or 3 when `player_powers` byte
1 bit 1 is set; a player supershot adds a fixed 25. Thus eight supershots leave
the counter at 200 and the ninth dismisses Death. Ordinary shots increment the
separate global `death_hits` word but do not add to this counter. The counter
belongs to the player rather than a Death MOB, so it can accumulate across
multiple Death MOBs within one level. Successful `player_start_inner`
placement clears it; `main_start_game` uses that path for active players on a
normal level transition, and `player_join` uses it for a mid-level join. Nothing
else writes it (the only references to 0x904B3A are 0x48E52 and 0x49A50), so a
hero's death leaves the count standing until that hero is placed again. There
is no all-monster or player AOE loop in either helper.

Every contact that reaches the damage step also calls `player_hurt_speech_timer` (0x49A98). Its
per-player word at 0x904AFA is predecremented; a negative value reloads with
`getrandom(8) + {0,8,12,14,20}[active_players]`. Invulnerable players stop
after that first draw. Others draw once from their character's 4/10/10/9-entry
voice bank at 0x57AAE and submit the selected sound through `sound_play`.

### 3.7 Player Hit (`monster_playerhit`, 0x495A6)

Called from monster/player collision dispatch when a monster overlaps a player. It selects contact damage from the 64-word `monster_contact_damage_table` at 0x57A2E, using the contact class and player character and selecting the powered-player half when applicable. It then applies the type-specific collision behavior, including invulnerability checks and hurt sounds. The `shothit_dist_H/V` words at 0x904028/0x90402A are collision-distance scratch values used by shot and MOB probes; they are not damage tables.

Contact first puts a walking creature into its striking state (0x498EE-0x49926:
bit 5 of the H word) and deals nothing that frame. Damage follows each time the
striking animation wraps with the hero still in the way, and the family's byte 3 in
`monster_oddangle_table` sets how soon: every 24 frames for grunts, auxiliary grunts
and demons, 32 for sorcerers, and 4 for Death. Three families never strike. A ghost explodes on its first
contact, a lobber's touch does nothing, and IT passes on its tag. An acid puddle does more
on that first contact. In normal play (0x4993E-0x499B8) it rewrites its own
state word as `calc_direction(puddle, hero) << 10` plus the back-link plus
0x2000 -- facing the hero with its animation counter already running -- stuns
the hero for 0x20 frames and plays 0x36 unless the hero is invulnerable. A
later contact deals acid damage only once those animation bits (`& 0xE000`)
are zero again (0x49904-0x4991E), so a second contact in the same frame, from
the other axis of a diagonal move, does nothing. In attract mode the puddle is
instead removed and its damage charged immediately (0x499BC).

### 3.8 Monster / Combat Calling Contracts

**Confidence: Verified.** `monsters_everything(uint16 first_mob_offset)` is a
frameless wrapper: after saving `D2-D7/A2-A6`, it reads the low word of its
normal first stack argument at 0x32(A7). The caller supplies the MOB slot at the head
of a priority bucket, and the routine doubles it (0x40FA2). Zero means the chain's
first record. It returns no value.

The entries at `monster_loop_core` (0x40FAE), `monster_special_handler`
(0x4119A), and `monster_update_anim_tile` (0x414A4) are not ordinary callable
functions. They are branch targets inside the saved-register/local-stack frame
of `monsters_everything` and continue to its iteration or epilogue. The BSR-only
`monster_find_and_shoot` additionally consumes the caller-pushed monster-type
word at 8(A6) after creating its own frame. `find_unused_shot` returns the
selected doubled shot offset in `D4.w` with Z set only for a free slot;
`monster_shooter_in_view` returns `D4.l=-1` in view and zero outside.

The standard stack contracts are:

- `monster_create_shot(monster_slot, direction, shot_slot)` → void
- `handle_generate(generator_slot, generated_type, spawn_probability)` → void
- `monster_playerhit(player_slot, monster_slot)` → void
- `shot_mob_collision(shot_cell, shooter_id)` → target slot or `-1` in `D0.w`. The first argument is the
  maze cell the shot is over, its depth key, not its MOB slot
- `resolve_shot_hit(target, shooter_id)` → `D0.l`, zero survives and `-1` is consumed
- `shot_onscreen_check(target, horizontal_limit, vertical_limit)` → `-1` in range, zero outside
- `shot_reflect_calc(target, shooter_id)` → reflected direction in `D0.w`. A diagonal shot's corner
  handlers test the cell beside the wall and the cell one row over; the down-left and down-right
  handlers bound that row at 0x20 (0x53B42, 0x53BEC) and the up handlers at 0x400 (0x539E0, 0x53A94),
  so a wall on row 1 counts row 0, the shot and effect records, as open whatever it holds.
- `wall_crumble(packed_slot, damage)` → `-1` destroyed, zero remains
- `dragon_shot_hit(target, shooter_id)` and `shot_impact_spawn(target, shooter)` → void

`shot_collision_candidate_core` and `dragon_shot_hitbox_adjust` are register
leaves. The candidate helper retains/tags the candidate in `D0.w`, returns the
candidate type/result or `-1` in `D2.w`, and exposes rejection through N. The
dragon helper adds 0x1000 to `D0.w` only when the shot overlaps the moving head
hitbox. Complete register inputs and control-transfer sites are in
[`generated/monster_combat_contracts.csv`](generated/monster_combat_contracts.csv).

gauntpy resolves a probed cell to its own occupant. A live hero is one of those
occupants, because its record migrates into the cell it stands in (§4.2), so
the shooter's own hero can never displace a co-located sorcerer.

---

## 4. Player System

**Confidence: Verified** for state transitions, inputs, movement, damage, and
the callable contracts summarized here.

### 4.1 Per-Frame Player Processing (`main_move_players`, 0x4A53A)

Processes all 4 player slots each frame. Four main sections:

1. **Game mode gate:** If `game_mode ≥ 0` (normal gameplay): skip demo section. If `0xFFFD` (DEMO): use demo playback. If TITLE/SCORES/LEGEND: skip entirely.

2. **Demo playback:** Reads 2-byte entries from per-player demo streams. Entry format: `[timer_byte, joystick_byte]`. Special values: `0xFF` = dialog-message command, `0xFE` = another hero joins (class in the high nibble, slot in the low, §6.2).

3. **Per-player loop:** For each player, dispatches on `player_status`:
   - Status `0x20` (secret winner name entry): run `secret_name_entry_update` (0x4A616-0x4A624, its only call) in that hero's turn; the other heroes are served as usual, so one entering initials alongside it counts down (seed 11259 of `game_run.py --pilot 2 --secret --warp --coins 2`)
   - Status `0x04` (a ranked hero's initials dwell): run `player_death_sequence` (0x49DE6), which ends by clearing the status (0x4A0D8)
   - Status `0x08` (exiting, written only by `player_exit_sequence` at 0x52C66): spin the facing word down to 4 on the idle pictures, one step per four frames (0x4A646-0x4A696), then step the exit dissolve (0x5870A); when the counter reaches 0x20, set status 2, release the exit-animation record, drop the IT label and count the hero off the level, running the end-of-level countdowns when it was the last (0x4A6AA-0x4A78C); the tally (0x4D476) follows only in mazes 0x68 and up, or when the next level is above 6 and the treasure countdown is already zero (0x4A756-0x4A78C). The record released is slot 0x15 + player (`mob_depth_remove(0x14 + player)`, 0x4A6B8-0x4A6C0), whatever `active_mob_ids` names. A hero that steps into an exit while its own transport is in flight is landed by `tport_player_move` anyway (0x508D0), which recreates its record at the landing and points `active_mob_ids` there; the rest of the dissolve is drawn on that record (0x4A796 writes the picture through `active_mob_ids`), and it is left in the maze, drawn and in the chain on the dissolve's last picture, with the hero's palette and state word, when the hero has gone (seed 11435 of `game_run.py --pilot 4 --tricks`, frames 5059-5270; `mame_replay.py --from 5071` and `--from 5082` agree with MAME to frame 5400)
   - Active gameplay: update the 60-frame damage sample, power-up timers,
     input, movement, tile interactions, shooting, and the per-player ROM
     picture selection in §2.2. This happens for every active slot, not in a
     host-only presentation pass.

Poison dizziness is part of that input step, not a speed reduction. Poison
food/potions load 0x4B0 into the per-player word at 0x905F48, and an ordinary
potion clears it (0x516E0), before the inventory check, as does any food but the
poisoned kind (0x51BF8, 0x51CDA). At
0x4A892-0x4A8EA the loop decrements it, and while it remains nonzero in normal
play replaces the active-low joystick direction nibble through the 4x16 byte
table at 0x4A4FA. The row is `frame_counter & 0x30`; Fire and Magic bits are
preserved. Holding Up maps to Up+Right, Up, Up+Left, Up over the four phases.
The DEMO arm bypasses this remap, and a timer that decrements to zero no longer
affects that frame's input.

4. **Post-loop:** In normal play, if any hero was served, `idle_timer` counts up. Past
   1,200 frames, or 2,700 if any of those heroes holds a key (0x4ACE6-0x4ACF2),
   `open_timed_doors` removes every type-0x0D/0x0E door object and plays
   sound 0x12 ("Doors Open") if there was one, and the timer goes to -1, which
   stops it. Independently, `escape_timer` counts up, and at 21,000 frames
   `maze_convert_walls_to_exits` turns the walls into exits (0x4AD06-0x4AD3C).

### 4.2 Player Movement (`player_try_move`, 0x41BF0)

**Confidence: Verified**: each routine below was run under Unicorn on hundreds
of crowded random surroundings and compared with gauntpy's
(`gauntpy/tests/test_rom_movement.py`).

The core collision-checked movement function takes three normal stack
arguments, `uint16 player_index, int16 delta, uint16 movement_flags` (the
hero's speed in position units, and its raw active-low joystick word), and
returns a result word in `D0.w`. It is a frameless wrapper, but saves
`D2-D7/A2-A6` before reading the arguments at their resulting stack offsets.
Before entering the core it ORs `player_deferred_move_flags[player]`
(0x9048B4) into the active-low joystick and clears that word (0x41C02-0x41C0C);
a shove by another hero uses it to cancel one direction for one call.

The result word is pushed as 0xF0 at 0x41C46 and each axis clears its own
active-low bit (0x10 right, 0x20 left, 0x40 down, 0x80 up) at 0x41E7E,
0x42086, 0x422BA and 0x424C6. It reports *steps*, not displacement:

- a clear probe clears the bit, as does `mob_collision_test` passing the hero
  through an object on the right, down and up axes;
- on the left axis that pass branches to 0x4208A, after the clear at 0x42086,
  so walking left through a pickup or transporter reports no step;
- shoving another hero clears the bit although the mover stays put;
- a wall's even-pixel retry or nudge moves the hero without clearing anything,
  and a movable-wall push moves only the wall and clears nothing;
- a squeeze (0x42560-0x42580) and a started teleport (0x42570) return the
  word as it stands, and a refused tile interaction returns 0xF0.

`main_move_players` reads any value other than 0xF0 as walking (§2.2). The
function handles:

- Orthogonal and diagonal movement with wall collision
- Squeeze-through corner geometry check (`squeeze_through_check`, 0x42744)
- Movable walls (calls `push_wall_right/left/up/down`, which push them, and
  through those the `ray_march_*` functions for each direction)
- Shoving other heroes, and passing IT to them

The internal movement graph does not use the normal stack ABI. The reentry at
`player_try_move_core` receives the doubled player index in `D0.w`, delta in
`D6.w`, flags in `D7.w`, and the MOB arrays in `A2-A4`. Directional tile probes
receive the current doubled slot in `D2.w` and coordinates in `D3/D4`; they
return the candidate in `D1.w` and collision status in carry. The squeeze
helper receives candidate/current/player offsets in `D1/D2/D5`, returning a
boolean in `D0.l` with Z set from that result.

The primary move is transactional by axis. The core adds the complete `D6`
speed word (1–3 pixels) to H once and probes that endpoint. A clear probe keeps
it; a blocking one reverts it and hands the axis to a collision arm, which may
keep part of the motion (wall retry) or move someone else (shove). It then does
the same for V using the resolved H, unless a horizontal wall arm tried a nudge
and jumped straight to the commit tail. It does not probe ordinary movement one
pixel at a time. The `D6=0x80` calls inside the player-contact arms are
recursive core calls for the *other* hero.

The four `mob_probe_*` stack leaves take `uint16 mob_slot` and return the first
blocking slot in `D0.w`, or `-1` when clear. The up/down probes can instead
return `0x0400` at the vertical boundary; callers therefore must not treat all
nonnegative values as actual MOB slots. Their shared candidate helper is a
BSR-only register entry and returns its blocking predicate in carry. A named
neighbour is not automatically blocking: `mob_probe_candidate` (0x407A6)
requires the candidate and proposed player anchors to be less than 0x7C0 apart
on **both** axes. Software wall markers first pass through the rounded
`((H+0x280)&0xF800)-0x200` / `(V+0x100)&0xF800` anchor conversion. Omitting
that distance gate turns each three-cell probe into a coarse whole-row/column
barrier. The words are compared as they are: a record whose H and V are both 0
stands at the maze's bottom-left corner as far as a probe is concerned, and
overlaps nothing near it. That happens in play: a hero whose transport lands
on the cell the thief has just entered shares the thief's record, and when the
thief moves on it clears that record's position, so the hero is left with its
picture and no position, the stick no longer moves it, and it drops off the screen
(`game_run.py --pilot 1 --seam --seed 1305`, frame 5,163; MAME agrees). It stays so
until the escape clock reaches 0x5208 and the walls become exits: in that flight,
with the pilot's forced exit and feeding off, frame 26,171, and the hero starts its
exit on the next frame and plays on from the next level. No creature can touch it
meanwhile. A creature whose step carries it into an occupied cell asks the
occupant's palette nibble (0x413A2, `hpos & 0xF >= 0xC`) before it calls
`monster_playerhit`, and the lost hero's nibble is 0, so the creature is only
blocked (the same flight, frame 42,406).

The ROM recognises a hero in three ways that gauntpy had replaced with "which hero
stands here", and the lost hero is where they part:
- by the palette nibble (`hpos & 0xF >= 0xC`) in the shot dispatch (0x4AF50), the
  thief's contact, the monsters' contact tests, a hero's probe (0x41D80) and a moving
  exit landing on a cell (0x52936, which takes the player as nibble & 3); failing it, a
  hero's record has
  type 0, as the ROM creates it at a level start (0x48DB6) and a transport landing
  (0x5098A), and gauntpy now stores it so. Type 0 ends the shot dispatch's bounds
  check (0x4B31E), is ignored by `player_tile_interact`, is removed outright by a
  transport landing's tile scan (0x50CFE) and by a moving exit (0x5296E), blocks a
  hero's step in `mob_collision_test` (0x521EC -> 0x5286E), is in the thief's remove
  table (0x4F8EA), and lets a corner squeeze pass on (0x4FF5E-0x4FFB2; the thief's own
  squeeze tests at 0x4FFCC-0x4FFF4). Type 0x0F is the thief's, and that of a start marker left
  standing on a fake-exit level (§7.2), and a hero can be left driving the thief's: the grey Warrior's, after
  the thief's transport placeholder takes its record, still has the thief's type;
- by the record's state word, which names the player a blow is charged to (0x495CA).
  That holds from both sides: a creature's blow (0x413B0) and a hero walking into a
  ghost, acid or IT, where `mob_collision_test` hands `monster_playerhit` the mover's
  record from `active_mob_ids` (0x52314), not the mover's index. After two heroes have
  traded records, the hero who walks into a ghost leaves the other with the damage and
  the points (seed 11049 of `game_run.py --pilot 2 --warp --lose`, frame 9549);
- by the cell its H and V words name: `player_try_move_core` ends at the cell test
  (0x424CA) on every call but a squeeze, moved or not, so a record whose words name another cell
  migrates there if it is empty. For a lost hero that is the bottom-left corner,
  0x3E0, and a hero in a maze whose corner is open plays on from there. The move
  tells the thief like any step (`thief_track_victim_move`, 0x42526), with the stick
  centred too: the victim's position becomes 0x3E0 and the trail gets an arrow from the
  cell left (seeds 12001 and 12124 of `game_run.py --pilot 1 --seam`);
A transport landing, except on an exit (0x5097E), creates the arriving hero's record with type 0 and that
player's index as its state (0x50984-0x509C8). When a hero transports onto a lost
hero's cell, the landing's tile scan removes the lost record, both heroes name the new
one, and the two can trade records, each still marked with the other's index.
`game_run.py --lose` makes that state in a flight, and `mame_replay.py --follow` shows
the open corner (seed 1505) and the trading (seed 1502) the same on MAME. The thief's
dodge scan (`thief_find_aligned_shooter`, 0x4FCF0) subtracts the records' V words
shifted to 9 bits, not screen rows, so a lost hero's shot fired down from (0, 0), at
V 0xFF09, is far below a thief near the bottom of the maze and on its ray.

The movement core retains the live player record slot from
`active_mob_ids[player]` in D2 for that complete transaction. Its private
probes test three cells each through `tile_lookup_core` (0x42648):
`probe_left`/`probe_right` (0x426D4/0x4270C) test the adjacent column in the
hero's row, then the row above when the doubled slot is at least 0x80 (row 2
or lower), then the row below unless the hero is in row 31; `probe_up`/
`probe_down` test the forward row's cell and then its left and right
neighbours. Each stops at the **first** overlapping record of any kind
(`bcs`). If that record is a pickup or other pass-through object, the move is
resolved by `mob_collision_test` and the remaining candidates -- even a wall on
the flank -- are never examined. These are not aliases of the four public
`mob_probe_*` stack leaves, though the horizontal pair shares their row-2
upper-flank threshold. Direct ROM execution at maze 17 pixel `(268,15)` moves
left/right by two pixels because a hero in row 1 never probes row zero
horizontally.

The vertical top edge has a separate coordinate gate at
`probe_up` 0x425D0-0x425DE. When D2 is at most 0x007E -- every doubled row-one
slot -- the routine does not read row-zero MOB pictures. It loads `0xF080` and
compares that with the proposed full D4 V word, including its encoded sprite
size bits. This matters after the frame loop assigns reserved slots 1-16 to
shots and effects, overwriting the wall markers installed during maze setup.
For a live 3x3 hero, direct ROM execution stops upward movement at screen Y=16
and Up+Right continues horizontally there. Treating those transient slot
pictures as the ceiling instead lets the hero reach Y=10 and eventually target
the reserved row during diagonal movement.

The bottom edge is likewise private coordinate state. In row 31, `probe_down`
does not return the public probe's `0x0400` sentinel. It permits the proposed V
word while it remains nonnegative, allowing a 3x3 hero to reach screen Y=496,
and blocks once the next subtraction would enter the signed half of the word.
This behavior is required by all three actors in the shipped demo and agrees
with MAME 0.289.

Three complete gauntpy state captures also confirm the ordinary vertical
triplet's narrowest case. Down at `(365,223)` between slots `0x1F6`/`0x1F8`,
Down at `(299,463)` between `0x3D2`/`0x3D4`, and Up at `(235,352)` between
`0x2AE`/`0x2B0` all find an empty center but collide with a flank. The high-bit
arm of `tile_lookup_core` at 0x42688 rounds the wall's live H word and subtracts
`0x200` (four pixels) before the strict `< 0x7C0` test. With the flanking wall
records 32 pixels apart, the only clear hero anchors are therefore X=364, 300,
and 236, not the uncorrected visual midpoints.

The wall arms (`picture == 0x8000` exactly: right 0x41CC8, left 0x41F00, down
0x42108, up 0x4233C) do not merely reject the full-speed move:

1. **Even-pixel retry, always.** The arm reverts the step and then rounds that
   axis to the next even pixel toward the wall (`addi.w #$80` for right/up,
   then `andi.w #$FF7F`). A two-pixel step into a wall with a one-pixel gap
   still closes the gap.
2. **Nudge, sometimes.** Only when the cross-axis overlap from the probe
   (0x904026 for a horizontal block, 0x904024 for a vertical one) exceeds
   0x540, the wall is the diagonal flank cell, the stick is not pressing toward
   that flank, and the nudged coordinate passes the screen-window gate, the arm
   moves the other axis one pixel away and probes there. It keeps the nudge if
   the probe is clear or `mob_collision_test` passes the hero, and otherwise
   takes back only the nudge. Either way it jumps to the commit tail at
   0x424CA, skipping any remaining axis; without a nudge attempt the rounded
   position carries on to the next axis.

Every record the probe core examines leaves its separations behind:
`tile_lookup_core` (0x42648) and `mob_probe_candidate` (0x407A6) store the
signed dH at 0x904028 and, once |dH| is under 0x7C0, |dH| at 0x904024, the
signed dV at 0x90402A and |dV| at 0x904026. A door that blocks a probe goes to
`mob_collision_test`, whose door arm (0x522D8, both door types) calls
`shot_onscreen_check(door, 0x5C0, 0x4C0)` (0x4AEA0) on those values. The door's
state word names the sides on which the door runs on (`pf_door_draw_xy`: 10 for
a horizontal run, left 0x2000 and right 0x0800; 5 for a vertical one, down 0x1000
and up 0x0400; a junction its neighbour mask). The limits belong to the screen's
axes, not the door's: 0x5C0 is always horizontal and 0x4C0 always vertical. With
|dV| under 0x4C0 the check succeeds if the door runs on to the left, unless the
hero is 0x5C0 or more to its right, and the same mirrored. With |dH| under 0x5C0
it succeeds if the door runs on downward, unless the hero is 0x4C0 or more above
it, and the same mirrored. A straight run has both bits of its axis, so only the
distance across it counts: 0x4C0 (9.5 pixels) for a horizontal door and 0x5C0
(11.5 pixels) for a vertical one. Inside, `player_tile_interact`
opens the door with a key or blocks; outside, 0x52600 returns -1 and the hero
keeps walking. A keyless hero approaching a horizontal door from below
therefore stops with |dV| just under 0x4C0 (9.5 pixels), not at the 0x7C0
probe overlap, and a key is spent only at that distance.

Holding the vertical direction automatically moves the three captured heroes
onto X=364, 300, and 236, then enters on the next frame; no manual left/right
alignment is required. All of these cases were confirmed by executing ROM
0x41BF0 under Unicorn on the same MOB words.

A fourth capture at level 20 / maze 19 `(491,320)` exercises the same response
against the non-wrapping right edge. Down finds left flank `0x2BE`; the response
must move the hero anchor to X=492 before the next frame enters. This is inside
the ROM's literal 0x7000 H-anchor window from a `scroll_hpos_origin` of 284.
Shrinking that gate by the 24-pixel sprite width rejects a valid game-side
response and recreates the stuck narrow entrance only at the level edge.

#### 4.2.1 Character stat selectors

The permanent stat bits do not select one combined character record. Each
consumer builds its own index:

- Movement speed (0x4A92C-0x4A95C) tests Speed bit 0 and indexes the parallel
  eight-word tables at 0x580A8/0x580B8 by `character + 4*powered`.
- Player-shot damage (0x4AFA6-0x4B00E) tests Shot Power bit 4 and indexes the
  twelve-byte base/random tables at 0x596B6/0x596C2 by character or
  character+8. A supershot replaces the result with 3.
- Player-shot velocity (0x47846-0x478A6) separately tests Shot Speed bit 3 and
  indexes the signed X/Y tables at 0x576E2/0x57792 by
  `character*8 + direction + (0x28 if powered)`.
- Incoming contact damage (0x497CE-0x49824) tests Armor bit 1 and adds 0x20
  entries to the character/contact-class index into 0x57A2E. Monster shots add
  4 to their 0x596CE character index; forcefields add 4 longword records into
  0x5813C. These are distinct armor tables with the same power-bit selector.
- Hand combat (0x521AE-0x52438) tests Fight bit 2 and adds 4 to the character
  index for hand power 0x5B7D4 and generator power 0x5B7EC. The random hand
  addend is deliberately different: 0x5B7E4 is indexed by cabinet player
  position and contains `{0,0,0,2}`.

`mob_collision_test` (0x52192) is deliberately tri-state. Collectible and floor
types return -1 so movement proceeds and `player_tile_interact` handles them only
after the player record enters the new cell, except a treasure bag (type 0x30),
which is handed to it at contact (0x525FC); zero blocks; a live melee branch
also blocks while it advances the fight animation. Ghost, acid and IT contact
calls `monster_playerhit` and then passes. Horizontal motion is applied before
vertical motion, so a diagonal collision slides along the same axis as the
original. Movable-wall collision advances only the wall on that frame; the
hero stays put and retries on later frames.

Hand contact counts as activity. Starting a fight, landing a blow, killing, and taking
a locked treasure all clear `escape_timer` and a positive `idle_timer` (0x52360,
0x5249A). A missed swing at a generator does not (0x524AE). Each blow also calls
`dragon_player_proximity` on the target (0x5229E for the thief, 0x523E2, 0x524F2, 0x5252E, 0x5275A), so
fighting beside a sleeping dragon can wake it. Neither a blow nor a kill touches the
playfield: the floor under a generator was drawn at level start and is left alone, so
no floor variant is drawn. A tile that `player_tile_interact` takes leaves through
0x51E36-0x51E6A, which runs the same dragon check on the hero, clears a positive
`idle_timer` and deletes the record. All of this was compared with the ROM under
Unicorn; the demo's timers are gated off, so no capture covers it.

#### Heroes shove each other

The nibble decides, not whose slot the cell is: only palettes 0x0C-0x0F are heroes, numbered by the nibble less 0x0C (0x41D80-0x41D8C), and lower palettes go to `mob_collision_test`, where type 0x0F is the thief's arm (0x5227A). The thief's transport placeholder (palette 0, type 0x0F) over a hero's cell is therefore the thief, not the hero, to someone walking into it.

Nothing asks whether the hero the nibble names is the mover. A record in the mover's own palette is the mover: it
shoves itself, the recursive call (0x41E76) moves its own record against the same record and, with `movement_type` now
lower, stops, and the outer call reports the step (0x41E7E) without moving. The thief can come to carry a hero's
palette. On seed 12545 of `game_run.py --pilot 1 --thief` the hero's transport landing created its record (picture
0x1709, palette 0xC, 0x509C8) at frame 28532 on the cell the thief's own transport had reached at 28527, and the thief walked
off with that record, leaving the hero's `active_mob_ids` on the cell; on seed 12437 of `--pilot 1 --seam` the thief
walked up into the reserved top row, through effect slot 1, and came back down at 0x155 with H 0xA30C (frame 12747).
In both, hero 0 walking into the thief shoved itself rather than fighting it. On 12545 the cell the hero's slot names
is empty once the thief leaves (28551); a ghost moves into it and the hero draws and moves the ghost's record
(28555-28559); when that record is removed the hero has H and V 0, a lost hero. MAME agrees
(`mame_replay.py --from 28480 --frames 28800 --follow`).

A probe that stops on another hero (palette nibble 0xC-0xF) takes the
player-contact arm instead (right 0x41D9C, left 0x41FA4, down 0x421D8, up
0x423E4). The mover's step on that axis is reverted. When `movement_type`
(0x904BF2) is nonzero -- the first pass, not a recursive retry -- an IT mover
first transfers the curse (§4.5). Then the arm decides whether to shove:

- the target is shoved unconditionally if it is not pressing back toward the
  mover (its raw `player_input_raw` bit for that direction, 0x904920, is
  released) or it is stunned (0x904A54);
- otherwise the word table at 0x41BD0, indexed `[target class][mover class]`,
  decides. Its rows are Warrior `0,0,0,0`, Valkyrie `0,0,0,0`, Wizard
  `2,2,0,1` and Elf `1,1,0,0`: a Warrior, Valkyrie or Elf can push an
  opposing Wizard, a Warrior or Valkyrie an opposing Elf, and nobody an
  opposing Warrior or Valkyrie. An allowed shove also ORs the opposing
  direction into the target's `player_deferred_move_flags`, cancelling it for
  the target's next movement call.

A shove decrements `movement_type` and calls the core for the **target** with
`D6=0x80` (one pixel) and a synthesized joystick: the push direction, plus a
sideways component, away from the mover's side, when the cross-axis distance is
at least 0x3C0 and the mover is not pressing the opposite way. The mover's
result bit is then cleared (it "walks" in place) and the mover's next axis
follows, with `movement_type` now 0, so it can shove nobody else in that call.
A refused shove simply blocks that axis.

This anchor geometry can look like a one- or two-pixel nudge into wall artwork:
the sprite is 24 pixels wide, while blocking is the strict `< 0x7C0` comparison
between corrected MOB anchors, not a host sprite-box intersection. Horizontal
motion is also committed before a blocked vertical axis. A direct probe of maze
17 pixel `(16,10)` confirms left/right/down movement and an up-only top-wall
block on both gauntpy and the ROM; the wrapped L/R seam is not a separate
failure there.

A maze-16 capture at `(41,288)` demonstrates the narrowest consequence. The
walls flanking cell 547 have corrected collision anchors 32 pixels apart. Since
each strict window extends just under 16 pixels, only hero H anchor 44 clears
both flanks at once. Direct ROM execution of `probe_up`/`tile_lookup_core`
returns wall 546 with carry set at X=41, matching gauntpy. The powered Elf's
2/3-pixel cadence can still reach X=44 (from the capture: Right, Right, Left),
after which Up succeeds. This is original alignment geometry, not a reason to
widen the collision window.

A reported maze-16 block at player coordinate `(396,176)` is not part of the
static collision geometry. With the live camera snapped to that player,
gauntpy advances Down to `(396,178)`; direct execution of `player_try_move`
against maze 16's nearby wall records agrees. The failing live session
therefore needs its transient MOB table and camera/RAM origins captured before
the responsible producer can be identified.

Unless `LFLAG4_PLAYER_OFFSCREEN` is set, each proposed axis also has to remain
inside the hardware window. The H anchor minus `scroll_hpos_origin` must be
below 0x7000; the V anchor minus `scroll_vpos_origin` must be below 0x7400
(0x41C52-0x41C6A, 0x42092-0x420AA, and their other-direction twins). These are
the gates that keep a hero out of the alpha/HUD region and prevent walking past
the bottom of the visible playfield.

#### The record migrates by cell (0x424CA-0x42526)

**Confidence: Verified** by disassembly of the `player_try_move_core` tail.

A hero is not exempt from "identity is location". Once the axes have been
resolved, the tail derives the cell the new H/V words name with the same
arithmetic `monster_loop_core` uses (0x41358-0x41374): add 0x400 to V, keep
the row bits with `andi.w #0xF800`, invert them (`eori.w #0xF800`, because V
counts up from the playfield floor while rows count down), then add the H
column taken as `(H + 0x600) >> 5`. The result is a packed slot, and because
both axes are 16-bit it wraps at either maze seam for free. In whole pixels the
column hands over half a cell along and the row at `y % 16 == 9`.

Three outcomes, in the ROM's order:

- **same cell** (0x424E8): only the two position words are written;
- **different cell, destination empty** (0x424EC): the position words are
  written into the source record, `active_mob_ids[player]` takes the new slot
  and `move_mob_slot` (0x5DE0A) relocates the five words -- picture, H, V, the
  object type, and the state word carrying the player index -- linking the
  destination first and clearing the source afterwards. `thief_track_victim_move`
  and `dragon_player_proximity` are then told about the new cell;
- **different cell, destination occupied** (0x42542): `player_tile_interact` is
  offered the cell first. A zero return abandons the move entirely and returns
  `0x00F0` *without* writing the position words; `-2` (a started teleport)
  returns the result word after the thief-route update, also without writing
  them, so the hero teleports from where it stood; anything else falls back
  into the migration path now that the tile has been consumed.

A shoved hero runs this tail too: the shove arms call the core for the target,
so a shove that carries a hero into an occupied cell offers that cell to
`player_tile_interact` (a key is picked up and the record follows; a wall-like
object refuses the step).

The same migration exists for a pushed movable wall at `settle_pushed_wall`
(0x427B4-0x42808), with one difference: the wall's new H/V words are kept even
when the cell they now name is occupied, and only the record's migration is
skipped. A migrating wall that is the monster walk's stop slot carries
`monster_iter_ptr` (0x904A60) with it.

A probe that meets picture 0x20F6 reverts the hero's step and pushes the wall.
Each axis tries two pushes: first along the move (right 0x4280E, left 0x428A4,
down 0x4293A, up 0x429D0); if that ray march meets anything other than an exit
or transporter, a second push across the move, away from the hero (for a
vertical move right when the wall's H is not left of the hero record's,
otherwise left; for a horizontal move up when its V is not below, otherwise
down). A push into an exit or transporter dissolves the wall through
`tport_cycle_start` and counts as success. Success ends the axis with the hero
where it was; only when both pushes fail does the core fall into that axis's
wall arm (0x41CD2, 0x41F0A, 0x42112, 0x42346), with its even-pixel retry and
nudge. The arm takes the side to nudge away from out of D1, which the failed push
left holding the cell its ray march hit. A push stopped by the maze's top or bottom edge
leaves 0 there (0x5E11A, 0x5E1E4), and the arm's row test then works on cell 0. Pushing left, a hero
on row 1 or 31 counts as beside the edge and may be nudged away from it, and one a row further in is
not nudged. Pushing right, the subtraction runs the other way and borrows from the column: outside
column 0 only a hero on row 30 is nudged, up, and one on rows 1, 2 or 31 is not.

The four push routines at 0x4280E-0x42A64 advance the wall by exactly
`0x80`, one native pixel, and return zero to the current movement axis. A base
Elf's requested step is `0x100`, so while pushing it has two blocked frames,
each moving only the wall one pixel, for every clear frame that moves the hero
two. Direct
destination testing stays on the shared `ray_march_*` family used by monster
movement. It does not call the similarly shaped private player probes; changing
probe families changes boundary ownership and corner geometry.
ROM execution and MAME 0.289 show the same 0/2-pixel hero cadence; smoothing it
in the renderer or forcing the hero forward on every push frame would change
the game-side MOB words.

gauntpy's `player_movement` has one function for each of these routines, with
the ROM's arguments, results and order: `player_try_move`,
`player_try_move_core`, `probe_up/down/left/right`, `push_wall_right/left/down/up`
(0x4280E-0x429D0), `settle_pushed_wall` (0x427B4) and `mob_collision_test`.
The core's tail at 0x424CA, which its nudges jump to, is `_finish_move`.

The four wall pushes are a register/shared-stack convention: `D2.w` is the wall's doubled slot, `A2-A4` are MOB arrays, and the
helper reads the pushing hero's doubled index out of the caller's saved `D5` on
the stack, for the poof and for the secret trick of pushing a wall into an exit.
The callers branch on the Z flag, not on `D0.w`: Z set means the wall moved or
dissolved, and otherwise `D1.w` holds the cell that stopped it. A push stopped by a
record of type 0 leaves 0 in `D0.w` with Z clear. The four ray marchers receive current
offset, clearance, coordinates, and arrays in `D2-D5/A2-A4`; they return
the blocking cell's doubled offset in `D1.w`, or `-1` with N set when the way is clear, and set
bit 31 of `D2` when it is clear. The top and bottom edges of the maze block as offset 0.

The complete checked contracts and direct control-transfer sites are in
[`generated/player_collision_contracts.csv`](generated/player_collision_contracts.csv).

### 4.3 Player Health

> **Correction:** Player health is a **32-bit longword** at `0x904980` (stride 4, 4 players), not a 16-bit word as REPORT.md claimed (verified — e.g., the acid damage path reads/writes `0x904980 + player*4` as longwords).

Health drain is handled by `main_health_countdown` (0x466F6). **Confidence: Verified** for the rate: it gates on `frame_counter & 0x3F` at 0x4670C and, for each active player, executes `subq.l #1,(a3,d0.w)` at 0x4675E — a flat **one point per player per 64 frames in every game mode**, with no character, armor, or difficulty term. The hero must have status 1 (0x46730), a MOB (0x46744) and no invulnerability running (0x46754). While `invuln_timer` (0x905F40) is nonzero this drain stops, and `main_move_players` takes 2 points and 1 point on alternate eighth frames instead (0x4A838-0x4A864), 12 per 64 frames. The former claim that the drain reads a per-class table was **Contradicted**; the table at 0x5813C is `forcefield_damage_table` and has a single consumer in §7.4. The routine also runs the low-health warning cadence: below 200 health, it increments `player_state_timer` (`0x904A26[player]`) modulo 0x8000 at 0x46BAC — once per frame, at a constant rate. A seven-word mask table at 0x576A8, selected by `health >> 5`, makes the heartbeat *sound* progressively more frequent as health falls (0x46BC0–0x46BE2); the health-number renderer uses the timer's low nibble for an 8-frames-dim/8-frames-normal pulse, whose cadence therefore does **not** change with health. This routine only skips the timer at 200 health or above (0x46B8E). What sets it to `0xFFFF`, disabled, is food that leaves the hero at 200 or more (0x51D10-0x51D24), or a coin at any health (0x42C64). The same RAM words are reused as death/name-entry countdowns when the player is no longer active; see §10.3. The spoken warning's one-shot latch (0x904ACA) and its spacing timer (0x904ACE) survive a death: `player_coindrop` resets the cadence word, the latch and the timer as the coin goes in (0x48972–0x4898E), `coincheck` does the same for a coin added to a living hero (0x42C46–0x42C64), and food at 200 health or more clears the latch alone (0x51D2C). Joining (0x48A36) does not repeat them.

Low-health name/warning phrases call `sound_speech_play` and honor the speech
disable setting. Poisoned food/potions and the death arm deliberately do not:
both select an ungated character voice through `random_item_group_ptrs`,
`random_item_group_counts`, and `random_item_group_values`
(0x578DA/0x578EA/0x5791A). The groups are Warrior `{0xBB,0x87}`, Valkyrie
`{0xB5}`, Wizard `{0xBA}`, and Elf `{0xB9,0xBC}`. Death then plays the
character transition effect 0x14-0x17.

**Confidence: Verified** from disassembly. A dead hero leaves an object in its
own slot. When the per-frame pass finds health zero (0x467E0), it calls
`mob_create` on the hero's slot before `player_resetcounters` (0x4699A):

- With no keys (`player_keysnum` zero, 0x467F2) it creates type 0x1E, the
  strongest ghost generator, from that type's master-table entries: picture
  0x09BD (0x586C8), H `(hero H & 0xFF80) + 5` (0x5866A) and V
  `(hero V & 0xFF80) + 0x12` (0x5862A), state 0 (0x467FA-0x46854).
- With keys it creates a KEY record at the hero's cell with state = the key
  count: picture 0x0AFC and V offset 9 for one key, picture 0x1D76, V offset
  0x11 and H 0x200 further left for several (0x4685E-0x46906). §4.6 describes
  how such a pile is picked up. Both drops, and five pile pickups, were
  checked by executing 0x466F6 and 0x511AC under Unicorn.

It then starts the transporter sparkle on that record (0x4691C), removes the
hero's live shot (slot 1+p) and transport animation (slot 25+p) through
`mob_depth_remove` and clears their pictures (0x46922-0x46992), and only then
resets the player's counters. If every player's health is now zero, it counts a
completed game (0x46A64). Past 2000 games it requests a high-score reset through
`game_settings` bit 15, which takes effect at the next boot.

This pass runs after `main_move_monsters`, so a hero whose health reached zero
anywhere in the frame is still there for that frame's monsters, and for that frame's
player loop if the damage came earlier. A MAME capture of the demo with the Elf's
health poked to zero shows it: acid blobs still step on the frame the last hero dies,
and stop from the next one. The pass tests only for a MOB and zero health, not
`player_status`.

In the pass where a hero dies, and only then, 0x46C04-0x46C52 caps the survivors' `player_bonusmult`: a value
at or above twice `level_players_active` becomes that figure, or 1 if one hero remains.
Treasure pickup applies the same ceiling (0x51A46) but holds a lone hero at 2.

**Confidence: Verified.** `player_damage_sample_update(uint16 player_index)`
(0x50E34), formerly misidentified as a pickup detector, advances a signed
60-frame window. At expiry it increments the sample count. Health below 500 plus
`pending_damage * 4 > health` calls the low-health dialog/voice path. Pending
damage above 20 is added to the cumulative word and saturated at 0x7D00; that
sample does not test commentary. The add is a word add and the saturation a signed
compare (0x50EF0-0x50F04), so a total that passes 0x7FFF goes negative instead,
escapes the clamp, and makes the next quiet sample's signed average (`divs.w`,
0x50F22) negative, which clears the window. Reaching it takes about 32,000 damage
in an unbroken run of busy samples. A sample of 20 or less divides cumulative
damage by the sample count. An average strictly above 80 after strictly more
than three samples draws `getrandom(2)` from ROM table 0x5B724: index 0 sends
0x60, “THAT WAS A HEROIC EFFORT!”, and index 1 sends 0x5F, “I'VE NOT SEEN SUCH
BRAVERY!” It clears cumulative damage and writes -600 to the signed timer.
Negative values count upward; when the cooldown reaches zero it clears the
sample count and resumes 60-frame sampling. An average below 60 clears the
window, while 60–80 retains it. There is no level, maze, or kill-count gate.
Tile pickup handling instead occurs through the movement/collision dispatch in
§4.6.

When coins are inserted for an active player (`coincheck`): adds health from table at 0x57862 indexed by `(game_settings & 0x1F)`.

### 4.4 Player Joining

**Confidence: Verified.** `player_join(uint8 player_index)` (0x48BB6) is the
outer wrapper. It calls `player_start_inner(uint16 player_index)` (0x48BEC),
which finds a usable spawn tile, creates the player MOB, installs the two
character-specific RAM jump stubs, initializes per-player movement/effect
state, increments `level_players_active`, and returns -1 on success or 0 when
no usable spawn position exists. After creating the MOB it calls
`tport_cycle_start(player_slot, player_index)` (0x48E26), so an arriving hero
appears inside the picture-0x0924 sparkle in an effect slot (13–16). Two
cases skip it: a hero whose `player_status` byte has bit 1 set (status 2,
alive-next: a survivor being placed in the next maze; byte test at 0x48E04)
and LEGEND mode (0x48E10). `main_health_countdown` starts the same sparkle on
the record it leaves where a hero died (0x4690C–0x4691C, §4.3). Only after
success does the wrapper call
`player_join_finalize(uint16 player_index)` (0x48A36). The finalizer performs
coin initialization when necessary, starts the player's play-time tracking through OS 0x1CC
in normal play only (0x48A72-0x48A80),
sets the player's status/on-level state, plays the character join sound,
redraws the HUD, and calls `speech_welcome`. The status is 1 (in the maze) only
on level 1 or once the level splash's delay has run out, and only below maze 115
(0x48AC2-0x48AEE); otherwise the hero waits with status 2 for the next level.

When the cabinet is in DEMO or free-play mode and the chosen position is still
empty, the finalizer first runs the full player-credit initialization
(0x48A48–0x48A70). DEMO therefore starts and joins players with 2000 health.
Paid starts, post-death continues and coins added by a living hero all use the same entry
of the table at 0x57862, selected by `game_settings & 0x1F`. A start or continue sets health
to that entry (0x4892E-0x48946). A coin for a living hero adds it to what is left
(0x42C14-0x42C2C).

The ordinary next-level survivor loop is deliberately not this join wrapper.
At 0x4823C-0x4828A it calls `player_start_inner` directly, restores player
status 1, redraws the info panel through `setup_infopanel`, and clears that
player's trick byte. It never calls `player_join_finalize`, so a surviving
player does not replay the join sound, `WELCOME`/character speech, or the
finalizer's join-time field resets at every maze.

A join into a level already in progress (0x48C1A-0x48C92) walks `active_mob_ids`
and, around each hero with a record, tries the cells to the left, right, above
and below, using the offsets at 0x578A2 and 0x578B2. A candidate must pass
`tile_on_screen_test` (0x48C62) and `tile_occupancy_test` (0x48C76); the first
that does becomes the new hero's cell.

**What a new hero inherits. Confidence: Verified** on the ROM (routines alone, and whole games beside
gauntpy). A death runs `player_resetcounters` (0x43360: keys, potions, multiplier, powers and their timers, the
stun and a transport), and `player_start_inner` clears
the treasure count, the damage sample and the forcefield and Death counters, and sets the trick byte to 0xFF
(0x48EDC).
Neither touches these, nor does anything between games, so the next hero in the same position starts with them:

| RAM | What it does to the next hero |
|-----|-------------------------------|
| `dizzy_timer` 0x905F48 | Up to 1,200 frames of poison dizziness left. It runs only while a hero is in that position (0x4A892), so it waits, through a game over too. A demo hero uses it up without being steered by it (0x4A8A2). |
| `player_shooting` 0x9049B4 | A throw in progress is finished: one shot nobody asked for (§6.3). |
| `player_fighting_dir` 0x9049AC | A blow in progress is finished if it points down or to either side of down (down-right, down-left), since every hero starts facing down (0x4A9A4-0x4A9BC); until it ends, up to fifteen frames, the hero cannot walk. Any other direction is dropped at once. |
| `player_anim_counter` 0x9049BC | Where that throw or blow had got to; otherwise only the step the walk begins on. |
| `hurt_speech_timer` 0x904AFA | The first few hurts pass without a cry. |
| `hurt_cooldown` 0x905F30 | The last frames of the red flash. |
| `player_deferred_move_flags` 0x9048B4 | One frame's movement at most. |

They were looked for by flying 62 flights in gauntpy, undoing each leftover value in turn at every join and every
demo, and playing the same input again; then by forcing each per-hero value before a join. A leftover count of
bounces never matters, because starting a throw reloads it (0x47BC8).

These belong to the cabinet rather than the game, and carry from one game to the
next: `level_next_potion` (§5.6), `secret_possible_counter` and
`secret_possible_start` (§10.6), and the maze and treasure rotations (doc/06 §3).
`level_next_treasure` does not carry in effect, since level 6 always reloads it.

An actual finalizer sends `player_coin_sound_ids[character]` (0x57952:
0x09-0x0C) before the gated welcome sentence. If `player_start_inner` exhausts
all four directions around all active players, 0x48C94 sends command 0x43
(`Unable to Join In`) and returns zero without finalizing.

The first player uses `maze_player_start_slot`. Later players do not need another
PLAYERSTART marker: 0x48C1A–0x48C92 tries left, right, up, and down around each
existing player's current cell, accepting the first empty on-screen candidate.
`maze_scan_objects(-1)` chooses that first-player slot randomly from the decoded
PLAYERSTART records, stores it at 0x9049E0, and replaces the selected marker with
floor. Every non-selected start then takes the scanner's shared loser arm:
LFLAG4 bit 6 marks it with hpos bit 4, otherwise `pf_replace(..., floor)` removes
it too. Treasure rooms never set that fake-exit bit, so all of their one-to-five
stored start records become ordinary floor before play. The saved word therefore
remains authoritative after death; a continue must not search the live MOB table
for a marker that setup deliberately removed.

### 4.5 IT Mechanic

**Confidence: Verified.** `player_it_label_set(uint16 player_index)` (0x45866)
is the presentation half of an IT transfer. If the requested player is not
already the tracked IT player, it draws the letters "IT" (chars 0x49/0x54,
attribute `0xB000 | p<<10`, distinct from the ordinary player-text family) into
that player's HUD column at `0x905048 +
(p*5+8)*128`, speaks the hero's name ("RED WARRIOR" and so on) from
`speech_charname_tbl` (0x596F6), then 0xD4, "IS NOW IT", when nobody was IT, or
0xD3, "IS IT", for a transfer. Both go through `sound_play`, so Speech Disable does
not silence them.

`player_it_label_clear(uint16 player_index)` (0x4590E) erases the two-tile
label. Neither helper writes the IT player variable: the transfer caller
clears the old label, draws/announces the new one, and then stores the new
player in 0x9049DC. When the IT monster tags the hero who already holds IT
(0x4967A-0x496C2), the clear blanks that hero's label and the set returns at
once (0x45872-0x4587A), so the holder is left with no label until IT passes.
Both need a second IT monster on the level, since the one that tags is
removed: mazes 18, 50 and 69 have two or more, most of them behind doors.
When a hero who is IT dies, 0x469C4-0x469D2 sets 0x9049DC to 0xFFFF and clears
that hero's label; at the end of an exit (0x4A6D6-0x4A6E6) only the variable is
reset.

The IT player variable is at `0x9049DC` (0xFFFF = nobody is IT).

The label flashes without rewriting either glyph. Every 16 frames,
`game_vblank` 0x40328-0x4037A selects phase bit 0x10 and rewrites colors 1-3 of
alpha palettes 12-15 at 0x910062-0x91007E. One phase copies each palette's dark
color 0 over all three entries; the other restores the corresponding
`alpha_palette_init` ramp from ROM 0x5AD80. Alpha RAM remains authoritative for
the label, and live alpha color RAM supplies the animation.

There is also a player-to-player transfer inside `player_try_move_core`
0x41DAC-0x41DEC. Only a mover who is already `player_it` can tag the collided
hero: the old label is cleared, the new one is drawn and announced, the global
word changes to the recipient, sound 0x35 plays, and the recipient receives a
0x40-frame stun. The whole arm is gated on nonzero `movement_type`, so recursive
collision retries cannot transfer it. The same contact then shoves the new IT
hero, which is stunned and so always movable (§4.2). Touching the IT creature
is the separate first-assignment path.

### 4.6 Tile Interaction (`player_tile_interact` / `tile_occupant_interact`, 0x511AC)

Large dispatch by tile type (from `mob_link >> 10`). Handles:
- Food: ordinary food adds 100, the picture 0x277B indexes the
  20-entry adaptive-health table and displays its matching +25…+200 popup,
  and the picture 0x25ED poisons for 50 and starts 1,200 frames of dizziness. Good food
  ends any dizziness (0x51BF8, 0x51CDA). All three join one tail at 0x51D06: health
  back at 200 or more disables the low-health pulse and re-arms its spoken
  warning; `player_redraw` bit 1 is set; `getrandom(0x20)` above 29 speaks one
  of the character's food lines (counts 0x5B7D0, pointers 0x5B7C0: Warrior
  0x88/0x82/0x81, Valkyrie 0x8A/0xA9, Wizard 0x69/0x6F/0x71, Elf 0x77/0x76),
  otherwise the eating sound 0x0D plays; and the escape timer is cleared.
  Poison therefore also rolls that draw and can speak a food line after its
  own character voice.
  Before any of that, every food (poisoned too) counts toward a run of foods
  one hero eats in a row, `player_eatcount` (0x904AF6, a byte each). An eater
  whose count is nonzero adds one (0x51B00); at exactly ten, with
  `level_players_active` above 1, the game speaks the hero's name from
  `speech_charname_tbl` (indexed `character + player × 4`) and then speech
  command 0x9F (0x51B0C-0x51B4E). An eater whose count is zero clears every
  hero's and starts its own at 1 (0x51B58-0x51B76), so another hero's meal
  ends the run. `player_join_finalize` clears every count when the join makes a
  party of two, and otherwise only the joiner's (0x48B06-0x48B30). Solo play
  counts but never speaks.
- Keys (type 0x35, 0x51458): sound 0x13, and 100 points with the multiplier per record, however
  many keys it holds (0x514F4-0x514FE). Capacity and piles are described below
- Treasure (type 0x2E, 0x519C2): advances tricks 0x0E/0x50/0x5A, counts the
  treasure in `player_treascount` (0x519F8) and shows no score popup. In the
  treasure rooms (mazes 0x68-0x72) it then branches from 0x51A12 to the
  shared tail at 0x51E36 and pays on the bonus screen instead. Elsewhere it
  takes the award at 0x51A16: the collector's multiplier rises by 2 when more
  than one hero is on the level, is capped at twice that count, every other
  living hero above 1 loses one, sound 0x26 plays, 100 points are awarded with
  the multiplier, the collector's health-redraw bit is set (0x51ACC) and the
  escape timer is cleared (0x51882)
- Treasure bag (type 0x30, 0x51998): popup `special_bonus_score / 1000 + 1`,
  then the same award at 0x51A16 with `special_bonus_score`. It is not counted
  as treasure, advances no trick and has no treasure-room branch. What a bag is
  worth is under "The value of a bag" below
- Doors (check key count). Walking into a door reaches this arm only through
  `mob_collision_test`'s door gate (§4.2)
- Transporter (calls `player_tport`)
- Exit (calls `player_exit_sequence`)
- Trap triggers: the trigger becomes floor and `maze_place_object_types`
  removes its matching type-7/8/9 wall group
- Stun floors (type 1, 0x512BC): the tile becomes ordinary floor. Unless the hero is
  invulnerable (0x512D4), the character table adds 120/45/120/60 frames and selects
  sounds 0x32/0x34/0x32/0x33. From maze 115 up every hero gets the Wizard's entry
  (0x51334-0x51350)

Monsters are not on this list. The dispatch handles only type 1, 0x0A-0x11 and
0x2E-0x3E (0x511DC-0x51226); acid (0x19), IT (0x1B) and the other creatures go to
the unhandled exit at 0x51E60 and return 0, and their contact effects belong to
`monster_playerhit`.

Keys and ordinary potions share a 12-item capacity. The key arm at
0x51458-0x514CE and good-potion arm at 0x516E4-0x5176C add only while
`player_keysnum + player_potionsnum <= 11`; otherwise they show first-encounter
record 25. What then happens to the item depends on keys alone (0x51492-0x514CC,
0x51726-0x51760). While any hero with status 1, the full one included, holds fewer than
12 keys, the item stays and blocks, whatever potions they carry. When every such hero holds
12 keys, it is removed and lost. The ordinary potion (type 0x33) skips that test and always
stays (0x5171C). No full player receives another inventory byte.

A KEY record can hold a pile. The arm reads `count = state >> 10`
(0x51504-0x51516): below 2 it adds one key; otherwise it adds
`min(count, 12 - keys - potions)` keys. When the pile is larger than the free
room, the record stays, its state drops by the keys taken, and when one key is
left it switches to the single-key picture 0x0AFC with H += 0x200 and V's low
six bits set to 9 (0x51566-0x515DA); that path leaves the hero blocked by the
record. Piles come from heroes who die holding keys (§4.3).
On successful ordinary-potion collection, 0x51778 sends command 0x26—the same
treasure/potion pickup sound used by the related item arms—before
`player_inv_update`; 0x0E belongs to the red player's exit sequence.

Shot resistance does not make an item permanent after collection: both potion
types and both food types are removed when picked up.

**The value of a bag. Confidence: Verified** on the ROM for each row. A bag
holds no value of its own. Every bag on the level, whether from a chest, a
secret wall, the thief or the dragon, pays the one word `special_bonus_score`
(0x904B56) as it stands when the bag is picked up:

| Written at | When | Value |
|------------|------|-------|
| 0x44166 | A level's random pickups are placed | 100 |
| 0x44192 | Just after, if the thief escaped the level before with loot | the loot longword shifted right six: multiplier × 500 for a stolen multiplier, 0 for a potion, a key or a power |
| 0x4F628 | The thief is killed (not the mugger) | the same shift of what it carried; 500 if it had stolen nothing (0x7D30) |
| 0x54418 | The dragon dies | 2000 |

So killing a thief who carries a potion or a key makes every other bag on that
level worth nothing, a dragon's uncollected bag included, and one who got away
with a potion or a key does it to the whole next level. The first level of a game
places no random pickups and keeps the last value, but its maze has no chest,
secret wall or thief to make a bag.

The popup is `special_bonus_score / 1000 + 1` in the picture table at 0x579F2,
whose first entries read 100, 500, 1000, 2000, 3000 and so on. Entry 0 is never
reached, so an ordinary bag shows 500 and pays 100, and a bag worth nothing also
shows 500. MAME shows the same: the demo's first bag after power-on puts up 500
(picture 0x1DB4) and adds no points.

The award goes through the current multiplier. Dragon death writes its 2000 after creating a score bag and a randomized hidden potion
at the two facing-dependent offsets around the removed dragon. The second
offset is cumulative from the first, leaving both prizes inside the released
2×2 footprint; the preceding dissolve is centered by an eight-pixel H/V
adjustment.

Hidden potion type 61 is a picture-indexed permanent upgrade before it is an
inventory potion. At 0x518D2 the ROM computes
`item_id = (mob_picture-0xA728)>>2`, yielding IDs 0–5 (armor, speed, magic,
shot power, shot speed, fight), and calls `player_give_item_with_message`.
Only when that bit is already owned does it fall through: it adds a potion when
keys plus potions are below 12, otherwise awards 100 points in solo play, and
otherwise leaves the object unhandled.

For a newly granted item whose `powerup_speech_ids` entry is nonzero,
`player_give_item_with_message` composes a three-command sentence through
`sound_speech_play`: player color/class name, 0x8D (`NOW HAS`), then the power
name. Reduced-text bit 0x0400 skips the first two but retains the power name;
speech-disable bit 0x0800 suppresses every spoken command. High-byte temporary
powers also use their mask in `dialog_once_flags`, so a power that expires and
is collected again on the same level does not repeat the dialog/sentence.

The routine also opens a message box, 22 cells wide, after retiring any open one
(0x4C7BC-0x4C7CC). It holds the character line from `powerup_name_ptrs` (`ELF NOW
HAS`), which Reduced Text omits, and the item line, between two blank rows, in the
player's text palette. It plays sound 0x1C, which Speech Disable does not affect, and
sets `dialog_timer` to 150 frames, or 120 with Reduced Text. As with every box, that
timer holds the gameplay band still until it runs out.

The collision machinery identifies the player's logical cell from the
sprite-center horizontal anchor (`x + 12`) and the ROM vertical handoff. A
fixed-record port must offer the center cell to this dispatch as well as the
top-left pixel cell; otherwise a hero straddling two rows walks across potions,
transporters, and other pickups without touching them.

**Confidence: Verified.** Its checked contract is
`player_tile_interact(uint16 tile_mob_slot, uint16 player_index)`. It returns
D0.l=-1 when the dispatch handled or consumed the interaction and zero when
the tile is unhandled, except that the transporter arm returns
`player_tport`'s D0 unchanged: -2 for a started teleport, which the movement
tail treats specially (§4.2). Sound calls use a fixed `sound_play` pointer in
A2.

Locked treasure (type 0x2F) is intentionally unhandled by this function's jump
table. Its branch belongs to `mob_collision_test` at 0x52606: no key blocks and
shows first-encounter record 27; a key is spent, the player is stunned for 30
frames, and getrandom(8 + 2*players) selects Death, a key, coins, potion, or food
(the demo forces coins).

#### 4.6.1 Potion magic (`main_handle_potions`, 0x46FEA)

Normal play requires the debounced Magic edge; demo play reads active-low bit 0
of the current recording directly. A successful use stores the player index in
`potion_player`, consumes inventory, and writes alpha-palette color
`7 + player*4` into `playfield_color_latch` (0x90401E). VBLANK publishes that
word at playfield color RAM 0x910510. The next main-loop pass restores the
ordinary floor color from 0x904020, so the flash is a game-side, one-field
palette write rather than a renderer effect. Potions triggered by a **player
shot** perform the same write and store `player + 4`. A monster or dragon
projectile still breaks a destructible potion and plays sound 0x1D, but the
`d3 >= 4` branch at 0x4BA32 skips the magic activation.

`main_handle_potions` runs before `main_move_players` in the gameplay band and
does not read `player_stundelay`. Its gates at 0x47000-0x4707A are only active
MOB, Magic input, maze number below 115, and a nonzero potion byte. A stunned
player may therefore drink a potion; movement remains suppressed later in the
frame and the stun timer is not cleared.

The handler then calls `dragon_any_segment_near_screen` (0x54AF8), which applies
`tile_near_screen_test` to all four packed segment cells. An on-screen active
dragon gains state bit 1 and remains frozen in `main_handle_dragon`. A second
potion clears that bit, sets sleeping/wake bit 0, and writes -49 to
`dragon_anim_ctr`, reversing the dragon toward sleep. During an existing
sleep/wake transition, magic starts a +49 count from zero or negates a negative
count and plays sound 0xD5.

Stun has no countdown, but it is not a permanent safe state.
`dragon_player_proximity` (0x549EA) clears bit 1 when an event enters the
dragon's wrapped 10x10 proximity rectangle. Player movement supplies its
previous/current cells; shot and interaction events pass zero/current. In
particular, the dragon shot handler calls this routine before
`dragon_shot_hit`, so the first shot at a stunned dragon clears stun before the
hit is evaluated. The reversed -49 sleep transition likewise stops at zero
until a new entry event starts the positive 49-frame wake.

The later `monsters_everything` call compares 0x90401E with 0x904020 and branches
to the potion scan instead of running the ordinary monster update pass. It scans
only the cull rectangle, so surviving targets do not also move or attack on the
potion frame. It walks the depth chain in the ordinary pass's order: from the
band head `main_move_monsters` pushed (0x41532; zero means the chain head), wrapping
to the chain head at the end (0x416F4), and stopping short of the far-band marker
0x904A60 (0x41702), which it does not scan. Each entry's link is read before the
entry is processed (0x41542), so a kill cannot cut the walk short. When the scan
destroys the marker itself, which it can only do when it starts there,
0x416CA-0x416E6 hand the marker to its predecessor (the tail cache 0x9049DE when it
was the head) and clear the flag word, and 0x4170E then takes that predecessor last.
The order decides which pop-up slot each Death's score takes. A scan that destroys
the last record in the chain spins on slot 0 for ever; play keeps a hero's record
in the chain, so it cannot happen there. IT is immune. Before the 28x16 table lookup, a phasing Super
Sorcerer has its movement/attack
flags and high animation state cleared and receives visible Sorcerer art; an
idle Acid puddle receives its first Acid frame, attack/stun flag, and cleared
high animation state. Other eligible states use
`potion_effect_matrix` (0x5DA98): character columns 0-3, shot columns 4-7,
enhanced-magic columns 8-11, and shot-plus-enhanced columns 12-15. Zero removes
the target; nonzero monster entries subtract tier strength, while generator
entries replace the generator type and picture.

For the Super Sorcerer, the legend's `STUN` result is a hold of about two
seconds, and only for one that is hidden. A visible one reaches the table and is
destroyed. The potion scan at 0x415AC-0x415DC reveals every phasing
Super Sorcerer inside the cull rectangle, then skips that target for the rest of
the potion frame. On later monster passes its cleared flags select the ordinary
visible phase at 0x4112C. Its animation counter starts again from zero and steps
once every 16 frames, so it stands still for 113-128 frames before it fires at
0x41142. After its own blink the counter starts at 7 (0x410B8) and it fires within
16. Acid is held for the same 113-128 frames (0x413E6-0x41420), and a second potion
in that time destroys it (0x415E6). Off-screen phasing Super Sorcerers are not scanned and remain hidden.

### 4.7 Score With Multiplier (`player_add_score_with_mult`, 0x5214C)

**Confidence: Verified.**
`player_add_score_with_mult(uint16 player_index, uint16 base_score) -> void`
adds `base_score × ram.player_bonusmult[player]` to the player's 32-bit score
accumulator at `0x904990` and sets score-redraw bit 0. It does **not** call
`highscore_check`; the former claim was contradicted by its complete body.

At 0x52158 the callee loads only the base argument's low word; 0x52172-0x52178
loads the bonus word, performs unsigned `mulu.w`, and adds with 32-bit wrap.
The `ori.b #1` at 0x52182 preserves other redraw bits and executes even for a
zero award. The shot tail prepares a signed-word damage-times-target-factor
product at 0x4BD7A-0x4BD80 before calling this routine at 0x4BD88; only that
product's low word reaches the unsigned bonus multiplication. The thief bounty
at 0x4F5F4 passes 500 to the same routine.

**Thief wealth calculation** (for thief targeting, `thief_target_calc`, 0x4DFF6):
- Shot power: +0x3E8
- Extra speed: +0x2BC
- Extra shot speed: +0x1F4
- Extra magic power: +0x12C
- Extra armor: +0xC8
- Extra fight power: +0x64
- Potions: +0x3 each
- Bonus multiplier: +0x1 each
- Keys: +0x2 each

---

## 5. Maze / Level System

**Confidence: Verified** for record selection/decompression, setup order,
flags, and maze-object scans.

### 5.1 Maze Lookup (`find_maze`, 0x40C78)

Maps maze number → data pointer + slapstic bank. See `06_maze_catalog.md` for complete maze table.

### 5.2 New Level Setup (`maze_new_level_setup`, 0x438AE)

Called when transitioning to a new level:
1. Clears `monster_slowmo_timer` (0x438C2), sets the thief's entry timer and victim to 0xFFFF (0x438C8-0x438D0) and clears `thief_current_pos` (0x438D6)
2. Clears bit 0 of `dialog_once_flags` (the per-level fake-exit repeat-taunt latch)
3. At level 6, sets the treasure-room interval (`0x904B80`) to `getrandom(3)+3`
4. Calls `slapstic_cmd_bitwise` to switch ROM banks
5. Calls `maze_setupnew` with `ram.cur_maze_ptr`
6. Sets up secret room state from maze byte 0 (0x43916-0x43958). The attract screens load their
   mazes through this routine too, the demo (0x44A06), the high scores (0x4A146) and the legend
   (0x4CD60), so a trick left from the last game is cleared there and the attract maze's own
   byte taken (seed 11752 of `game_run.py --pilot 2 --stall --powers --coins 2`)
7. Calls `maze_scan_objects(0xFFFF)` to choose `maze_player_start_slot` and process every PLAYERSTART loser
8. Calls `scroll_to_slot` to center the view at level start
9. Clears the transporter and exit position tables (`0x910700` and `ram.exit_pos_table` at `0x910740`)
10. If LFLAG4 `TrapsRandom` is set, draws `getrandom(3)` once and rotates every type-10/11/12 trap identity by that common offset modulo three.
11. Scans the `mob_link` slots 0x20-0x3FF, counting food (types 0x31 and 0x32) as it goes, to repopulate transporter/exit tables and initialize the random-wall low/current/target cursors.
12. Below maze 115 and above level 6, chooses one authored type-49/50 food uniformly, changes its picture to adaptive food `0x277B`, and normalizes its type to 49.
13. Below maze 115 (secret mazes branch from 0x43AEC straight to step 14), runs exit selection: ExitMoves or Exit1of (0x43B62) picks one exit, ExitMoves then loads `exit_move_timer` with 0x12C (0x43B90), and otherwise `exit_open_id` is cleared (0x43B9A). It is never cleared before the pick, so a pick that finds nothing keeps the previous level's id, and `exit_close_id` is never cleared anywhere. The pick runs on every level load, so a level that reloads the maze before it draws again among the same exits and re-arms the timer. LFLAG3 `WallsDeletable1` then draws one trap group and
    calls `maze_place_object_types` for its type-10/11/12 trigger; `WallsDeletable2`
    removes the drawn group and the next cyclic group. Each call replaces both
    that trigger type and its corresponding type-7/8/9 wall family with floor,
    subject to the LFLAG4 `TrapsLocal` near-screen gate.
14. On secret mazes, runs the challenge-target transformation described in §10.6 after the position-table scan.
15. On every path (the ordinary path branches there from 0x43C1C), clears the pictures of the managed MOB slots 1–29 at 0x43D16–0x43D7E: one four-slot group each for player shots (1–4), demon shots (5–8), lobber shots (9–12), effects (13–16), popups (17–20), exit animations (21–24) and transporter animations (25–28), then slot 29 through `clr.w $3A(a3)`. This removes the 0x8000 wall markers that `maze_setupnew`'s row-0 fill (§5.3) left in those slots, so the shot service starts the level with every channel empty. Slot 0 and slots 30–31 keep their markers.

The Python representation initializes random-wall cursors eagerly during this
setup. It derives the transporter table as an ordered live-MOB scan because the
stored values are the packed slots themselves.

Like the other whole-maze passes, this routine clears the VBLANK semaphore as
it scans (every 32 slots at 0x439EE, and again at 0x43C58); see §18's note on
`main_walls_cyclic_move` for the effect on `frame_overflow`.

Dynamic slots 32-1023 cannot contain a standalone picture. ROM MOB creation and
`move_mob_slot` publish picture, H/V, object identity/state, and depth links as
one transaction. A modeled record with a picture but no type/state plus a
missing axis or no depth membership is a Python-only remnant and must be cleared
on the game side before collision. This includes the captured slot 0x2E4 shape
`picture=0x0DF3, H=0, V=0xFE00, link=state=0`; rendering must not hide it while
leaving its collision occupancy live.

### 5.3 Maze Decode (`maze_decode`, 0x4C1BC)

Decompresses maze data from the slapstic ROM into the MOB tables, one record per occupied cell; `maze_setupnew` draws the playfield from them afterwards. See `05_data_reference.md` §3.19 for the verified bytecode encoding (note: 0xC0–0xDF skip *without* adding a wall; only 0xE0–0xFF add one).

Verified decoder mechanics: header bytes 7/8/9/0xA (HT1/HT2/VT1/VT2) are copied to 0x904866/68/6A/6C; the "last type" register initializes to **HT2**; the tile cursor starts at slot 0x20 (row 0 is not emitted by this function); compressed data begins at maze+0xB and game decoding loops until the cursor reaches 0x400. Immediately after the decoder returns, `maze_setupnew` calls `maze_place_object(0, 2, 0x20)` at 0x44C18, synthesizing row 0 as 32 solid-wall markers. MAME write watches observed all 32 picture/H/V/link records and no row-0 write inside `maze_decode`. The game does not test a terminator byte. The stored records of mazes 0-115 nevertheless end in a zero delimiter after the final consumed byte; offline extraction uses adjacent pointer-table entries for record length and verifies this delimiter. Maze 116 has none: its last bytes run into the bank lookup table (`06_maze_catalog.md`). For bytecodes 0x40–0x7F, `(b>>4)&3` selects HT1/VT1/HT2/VT2 via the pointer table at 0x59B54; the run count always comes from the bytecode's low nibble (+1); the H/V type byte contributes the mode (top 2 bits, §3.20) and the element (low 6 bits). Horizontal runs use `maze_place_object` (0x45E40, consecutive increasing slots, returns next cursor); vertical runs use `maze_tile_write_at` (0x4631C), which writes successive elements at decreasing slots, always `-0x20` (0x46628), while advancing the main cursor by 1. Both routines mirror each slot as they write it: LFLAG1 bit 2 turns column `c` into `(0x20 - c) & 0x1F`, or `0x1F - c` when LFLAG4 WrapH is set (0x46360-0x46394), and LFLAG1 bit 3 turns row `r` into `0x20 - r` (0x46396-0x463C0). A VT byte runs vertically only in mode 0. In the other three modes it is drawn as a horizontal run (0x4C2A6-0x4C37A). **Confidence: Verified.**

**Reserved row-0 alias and shot-boundary behavior.** Maze row 0 would occupy
MOB slots 0–31, but the same low slots are reserved at runtime: slot 0 is the
null link, slots 1–12 are the player/demon/lobber shots, and slots 13–29 hold
shot explosions, score popups, exit animations, and transporter effects. The
row-0 wall fill above writes static-wall markers into all 32 records, and
`maze_new_level_setup` then clears slots 1–29 (§5.2 step 15), leaving slot 0
and slots 30–31 as wall markers until something reuses them. The shot collision code therefore cannot use row 0 as
an ordinary MOB collision row. `shot_collision_candidate_core` (0x40A78)
never reads a record for a doubled candidate offset below 0x40. If the shot's own V
word is 0xF3FF or less it rejects the probe. If V is higher and the shot is not a
large one (bit 31 of D6), it adds 0x800 to the offset and returns it as a hit at once
(0x40A9A, 0x40A90–0x40A98), so the caller gets a slot number of 0x400–0x41F. A probe
that has left the maze (offset 0x800 or more, unsigned) gets the same 0x800 added when
V is 0x8000–0xF3FF. For the reachable top-edge case that gives slots 0x3E0–0x3FF, maze
row 31, and it too counts as a hit at once: neither the distance nor whether the cell
holds anything is tested. This is a collision/probe alias, not duplicate
maze data: rows 0 and 31 are not stored as identical rows. **Confidence:
Verified** from 0x40A78–0x40AA6, the fixed low-slot assignments, and the
setup-time row-0 writes.

### 5.4 Maze Object Placement (`maze_place_object`, 0x45E40)

Central dispatcher called by `maze_decode` for each single object and horizontal run. Vertical runs go through
`maze_tile_write_at` (0x4631C), which has its own copy of the marker, food and standard arms and no dragon arm.
Creates MOBs for:

Its ABI is `maze_place_object(uint16 start_slot, uint16 object_type,
uint16 count)`, returning the next slot (`start_slot + count`) in `D0.l`.
Besides decoder tokens, `maze_setupnew` uses this counted form to create the
32-cell wall row described above.

- **Marker types**: writes `mob_picture` = 0x8000 for walls and forcefield hubs (types 2, 4-9, 0x3F), 0x8003 for
  destructible walls (type 5) under wall patterns 6 and 0xB, and 0x8001 for things on the floor (stun tiles 1, trap
  triggers 0xA-0xC, exits 0x10 and 0x11, transporters 0x3E). Post-decode scan renders actual playfield tiles.
  This arm (0x46012–0x46100) writes the four words over whatever is there and does not take an old record out of
  the depth chain; `maze_tile_write_at` does so first (0x46414, 0x464E6). It shows only at level 9999, on some mazes
  with the vertical mirror, where a dragon's anchor moves a row down onto a cell a later wall token fills
  (gauntpy S-310, by running both under Unicorn).
- **Dragon (type 0x3C):** Special multi-slot handling — occupies 2×2 maze
  cells. After ordinary mirroring, 0x46104–0x46144 moves a horizontally mirrored
  anchor one column left and a vertically mirrored anchor one row down, keeping
  the same 2×2 footprint. Calls dragon setup at 0x5496E. **Suppressed** (written
  as empty) when `game_mode` == 0 and `levelnum_current` < 12 (and level ≠
  9999) — dragons never spawn from maze data before level 12 in a normal game.
- **Invulnerable food (type 0x32):** Random variant selection via `getrandom(3)` from the three-word table at 0x58F20.
- **All other types:** Standard placement using master parameter tables (0x5858C–0x5868C):
  1. Look up the base picture from `mazeobj_base_picture_tbl[type]`
  2. Load the low-nibble horizontal size/monster tier from `mazeobj_hsize_tier_tbl[type]`
  3. Compute H/V positions using `mazeobj_hpos_correction_tbl[type]` and `mazeobj_vpos_offset_tbl[type]`
  4. Call `mob_create(slot, tile, hpos, vpos, type, object_state)`

### 5.5 Level Flags Load & Randomization (`maze_load_pickup_config`, 0x436FE)

Assembles maze header bytes 1–4 (`level_flags_1..4`) big-endian into the **level-flags longword at 0x90491C** — the variable historically called `ram.maze_pickup_config` *is* this long (byte 0 = LFLAG1 at 0x90491C, byte 1 = LFLAG2, byte 2 = LFLAG3, byte 3 = LFLAG4; see the §3.12 enums in `05_data_reference.md`, all verified reader-by-reader).

No play reaches level 9999: `levelnum_current` is written only with 1 or 0 and from `level_next`, which is the current level plus one, folded back past 999 (0x52DD0-0x52DE0), or 6 (0x52E38). Its thirteen tests (0x401B2 to 0x5F2CA) disable randomization, the level-12 dragon rule, Super Sorcerer hiding and invisible walls, and draw walls as plain tiles by type (0x5EB7C-0x5EBCC), which reads like a maze-preview mode set from outside the program. The entire randomization below is skipped when `levelnum_current` == 9999 (0x270F) or `game_mode` < 0 (attract mode) — ROM 0x4374C–0x43760, `cmpi.w #0x270F` then `tst.w`/`bge`. In those cases the base header flags are the final value.

Otherwise: LFLAG1 bits 2–3 (long bits 26–27) are XOR'd with `getrandom(4)` every level. On deep levels the game ORs in extra hazards.

**Mazes 5–101** (`level%400`): > 297 → `get_random_maze_flags()`, then + 0x30 (WrapV|WrapH) unless LFLAG4 bit 2 (TrapsLocal); > 200 → random flags only; > 103 → 0x30 (WrapV|WrapH) **unless TrapsLocal** — the >103 tier is gated by the same `btst #2,LFLAG4`/`bne` at 0x437C8 as the >297 tier, not an unconditional OR.

**Treasure mazes 104–114** (`level%160`) — a graduated three-tier threshold, parallel to the mazes-5–101 rule, **not** an unconditional OR: > 120 → 0xB0 (PLAYER_OFFSCREEN | WrapV | WrapH); > 80 → 0x80 (PLAYER_OFFSCREEN only); > 40 → 0x30 (WrapV | WrapH); ≤ 40 → nothing.

**Confidence: Verified** by disassembly (capstone, `row76.bin` @ 0x43774–0x4381A). *Contradicted and corrected:* the former one-line summary gave the treasure rule as unconditional "0xB0 (wraps + offscreen)" and omitted both the level==9999/attract skip guard and the TrapsLocal gate on the mazes-5–101 >103 tier.

### 5.6 Level-number gates

`levelnum_current` is independent of the selected maze after level 5. The
main direct level-dependent behavior is:

| Level condition | ROM owner | Effect |
|---|---|---|
| level 1 | 0x40F82, 0x44C7E, 0x46B58 | Generator probability is not capped by `2*level`; no continue prompt; all-dead attract dwell is 600 rather than 1501 frames |
| level ≥3 | 0x441A8–0x441F2 | Two random draws may add either the special potion or poisoned food |
| level 6 | 0x438E4, 0x44DCA | Seeds the treasure-room interval; secret/treasure substitution still waits for a later transition |
| level ≥6 | 0x43F96, 0x4E474 | Enables the three-level hidden-potion cadence and thief scheduling; the thief probability is still zero on levels 6-7 |
| level >6 | 0x43AF0, 0x44DCA | Converts one authored food to adaptive food below maze 115 and allows secret/treasure substitution |
| level ≥12 | 0x45E7C, 0x4394E | Maze-authored dragons survive placement and trick 9 may arm. The placement test also needs `game_mode == 0`, which holds after a treasure room too: the way out of its tally clears the mode (0x481F2) before the start screen and the load (0x44DB4, 0x438AE) |
| level 1 | 0x48AC2, 0x4BFAE | A joining hero starts at once even while the splash delay runs; the splash shows FIND EXIT TO NEXT LEVEL |
| level ≥6 | 0x46A00, 0x483BA | The maze the last hero dies in is saved as the rotation's resume maze (0x46A0E); below maze 104 two loads in sixteen speak one of three lines |
| level >30 | 0x4D352 | Treasure rooms may select a 1-in-16 fake spoken countdown |
| level >999 | 0x52DD6–0x52DE0 | Never played: an ordinary exit past 999 subtracts 994, so the party arrives on level 6 and every rule above applies as at level 6 again (the generator cap drops to 12, authored dragons leave, the thief stops, the treasure interval is reseeded); the maze rotation carries on |
| every level | 0x40F82, 0x4E568, table 0x571DA | Generator chance is capped at `2*level` except level 1; thief delay scales through level 106; forcefield delay profile uses `level & 3`; ordinary/treasure hazards use the modulo-400/modulo-160 tiers above |

Maze-number gates remain separate: thief setup excludes only mazes 115-116,
random pickups skip mazes 115+, and treasure/secret branches use their own
104/115 boundaries.

`get_random_maze_flags` (0x436CC): selects a random entry from a 13-entry ROM table at 0x57012. If LFLAG4 bit 2 (TrapsLocal) is set and the result is 0x80, overrides to 0x2.

`level_splash` (0x4BE24–0x4C1B2) is another level-flag consumer, not merely the
large `LEVEL:` heading. It writes game-side alpha-RAM notices for hidden-potion
cadence and LFLAG4 ShotStun, ShotHurt, and PlayerOffscreen; LFLAG2
InvisibleAllWalls; LFLAG1 InvisibleTrapWalls; and LFLAG3 ExitMoves. The
all-walls notice suppresses the narrower trap-walls notice. One shared local
allows at most one speech command: hidden potion, invisible trap walls, and
moving exit each roll one chance in four only while no earlier notice spoke,
while ShotStun/ShotHurt speak immediately in that order. The routine then
writes fixed `FIND EXIT TO NEXT LEVEL` text on level 1 (a chain of text records at 0x59B2E,
each with a colour, a first line, an optional second line and a link, walked at 0x4BFBA-0x4C046;
the shipped chain is that one record, with no second line and no link), otherwise consumes
`secret_need_hint` or selects one of nine two-line gameplay tips with
`getrandom(9)` on ordinary mazes. Reduced-text mode suppresses that final
ordinary tip, not the flag notices. The literal records are at
0x598B8–0x5999B and the two random-tip pointer tables at 0x59736/0x5975E.

#### Random pickup setup (`maze_addrandompickups`, 0x43F68)

This routine runs after the new level's party is placed. It first consumes
`level_next_potion`: from level 6 onward, zero places type 0x3D and reloads the
counter to 3. Only power-on clears the counter (0x43320), so a new game takes it up
where the last one left it, and the first of these potions can come on any of levels 6 to 9. The low three bits of LFLAG3 (0 to 7) are then the start of a signed pickup
delta. On ordinary mazes, a nonzero caller flag adjusts that delta using the
active-player count, the sole active character in solo play, operator
difficulty bits 5–7, and the signed spawn-probability bonus minus class bytes
`{3,0,4,0}` at 0x40E66.

A positive delta places type-0x31 food. A negative delta calls
`maze_scan_objects` to remove food through a forward-only randomized sweep:
the scan pointer never rewinds, so food passed before one selection cannot be
selected later. This pointer ownership is part of the RNG contract.

The common tail restores escaped mugger/thief loot and, from level 3 onward,
uses two bounded draws to optionally place either type 0x33 with picture 0x20FC
or type 0x31 with picture 0x25ED. The two secret mazes skip the routine entirely (0x43F80,
`mazenum_current` 0x73 and up); treasure rooms run it.

### 5.7 Slapstic Bank Switching (`slapstic_cmd_bitwise`, 0x43826)

Issues the bank-switch command sequence to the Slapstic chip. Reads current bank from `0x904B8C`, uses ROM tables at 0x57046 and 0x5704E to compute access addresses, performs the required read-write sequence to latch the bank.

---

## 6. Attract Mode & Demo Playback

### 6.1 Attract State Machine

**Confidence: Verified.**

Four attract screens cycle in sequence:
1. **SCORES** (0xFFFF): Timer 0x258 (~10 sec). Calls `attract_highscores` (0x4A124): shows 4-way-split high-score-per-coin display.
2. **TITLE** (0xFFFE): Timer 0x5DD (~25 sec). Power-on starts here (0x4334A). Sets up title screen; manages logo color cycling and scroll animation. Every 13th cycle (0x4449E-0x444C2): re-reads the operator's pricing through OS `get_coin_multiplier` (API 0x236) into `coin_multiplier`, and the settings word through `read_config_word(0xC)` (API 0x1A8) into `game_settings`, after OS `update_active_player_time_stats` (API 0x1BA). Nothing else is reloaded: the high scores, the maze rotation, `games_played_counter` and the settings cache at 0x904B94 keep their RAM values. If attract sounds are enabled, the theme 0x3B plays on every third title: `title_intro_state` (0x904B82) must be 0, playing sets it to 2, and each other title takes one off (0x444E8-0x444FE).
3. **DEMO** (0xFFFD): Timer 0x1C20 (120 sec; a clean demo ends a little sooner, when the last hero has left). Calls `attract_demo_init` (0x449D4): loads demo level (maze 102) and resets frame counter. It starts with player 1 alone; players 0 and 3 join from their own streams near the end (§6.2).
4. **LEGEND** (0xFFFC): Timer 0x258 for each of its three pages (rules, monsters, overview). Hides the maze, clears the panel, and calls `load_legend_page` (0x4CD1C). That routine always loads maze 103 and dispatches selector 0 to the overview page, selector 2 to the rules page, and other values to the monsters page.

The DEMO and LEGEND setup paths are distinct. `attract_demo_init` (0x449D4)
loads maze 102 and installs the player-1 Elf input stream at 0x581C4;
`load_legend_page` (0x4CD1C) loads maze 103 as the background for one of the
three explanatory pages. The former `load_demo_level` name at 0x4CD1C was
therefore **Contradicted**.

MAME 0.289 confirms the alpha-layer distinction: LEGEND's 29×30 opaque blank
curtain intentionally hides maze 103 behind black text space, while the
following SCORES screen loads maze 103 again and uses opaque boxes only for its
four ladders. The cyan maze remains visible between those boxes, including the
complete one-cell row above the two upper ladders; their opaque spans begin on
alpha row 1, not row 0.

`draw_legend_rules_page` uses `alpha_clear_rect(column, width, row, height)`;
the six calls at 0x4D088-0x4D0EC reveal `(0,5,2,5)`, `(0,5,10,9)`,
`(0,5,22,7)`, `(22,7,2,5)`, `(24,5,11,6)`, and `(24,5,20,9)`. The last two
remain left of the status panel. `draw_legend_monsters_page` separately clears
`(16,10,3,14)` and expands the 42 records at 0x5A56E into ten creature names
and the lower Fight/Shoot/Magic matrix.

### 6.2 Demo Data Format

Demo input streams are stored at ROM 0x5818C+. Format: 2-byte entries.

| Byte 1 | Byte 2 | Meaning |
|--------|--------|---------|
| ≤ 0xFD | — | Normal timer value (countdown between events) |
| 0xFF | argument | Dialog-message command; argument indexes `dialog_tip_ptrs` at 0x5815C |
| 0xFE | packed | Join command: hi nibble = **character class**, lo nibble = player slot. Writes the class to `player_character` (0x9048E8 + slot × 2), calls `player_join` (0x48BB6) on that slot, sets its timer to 1, and reloads its pointer from the ROM table at 0x58098. |

**Contradicted and corrected:** the 0xFE payload's high nibble was previously
described as a direction. The 0xFE arm at 0x4A5B2–0x4A5DE shifts it right four
bits and stores it with `move.w d1,(a4,d0.w)` where A4 = `player_character`
(0x9048E8), then calls `player_join`. It is a character class (0 = Warrior,
1 = Valkyrie, 2 = Wizard, 3 = Elf), matching `attract_demo_init`'s own
`move.w #3, 0x9048EA` for the Elf. The record is also not an end-of-sequence
marker: a stream ends with an ordinary record whose duration byte is 0, which
parks the timer at zero so the pointer never advances again while the input
consumers keep reading that record's second byte.

In the shipped streams the two 0xFE records are `FE 20` (slot 0 as Wizard) and
`FE 03` (slot 3 as Warrior), both in the player-1 stream at 0x58234/0x58236.

The demo data pointer for each player is at `0x904B66[player × 4]` (longword). The frame timer is at `0x904B76[player]` (byte).

The second byte is an active-low joystick value for normal input records:

| Bit | Function | 0 = Pressed |
|-----|----------|-------------|
| 7 | UP | Moving up |
| 6 | DOWN | Moving down |
| 5 | LEFT | Moving left |
| 4 | RIGHT | Moving right |
| 3 | (spare) | Not connected |
| 2 | (spare) | Not connected |
| 1 | FIRE | Attacking |
| 0 | MAGIC | Using potion |

For example, `0xB3` presses DOWN; `0xF3` supplies no input.

The four input consumers select the source independently. In
`main_handle_potions`, 0x47012-0x4704A reads the debounced `0x1C` Magic edge only
when `game_mode == 0`; otherwise it tests active-low bit 0 directly in the
current record at `demo_ptr[player]`. Feeding only the hardware debounce
register cannot reproduce the recorded potion use.

| Player | ROM Address | Exact size | Notes |
|--------|-------------|------------|-------|
| Player 0 | 0x5818C | 56 B | 28 command pairs; the Wizard, joined by the player-1 stream's `FE 20` near the end |
| Player 1 | 0x581C4 | 150 B | 75 command pairs; active Elf stream in the standard demo |
| Player 2 | 0x5825A | 2 B | One minimal command pair |
| Player 3 | 0x5825C | 48 B | 24 command pairs through 0x5828B; the Warrior, joined by `FE 03` at the same moment |

The initial pointer table is at ROM 0x58098 (four longwords).

### 6.3 Demo Setup (`attract_demo_init`, 0x449D4)

When transitioning to DEMO mode, the routine hides the maze, rebuilds the
information panel, clears dialog flags, loads maze 102, and runs new-level
setup. It selects player 1 as the Elf, joins that player, installs pointer
0x581C4 and its first timer byte, and clears the pointers and timers for
players 0, 2, and 3.

The join call takes the DEMO branch of player credit initialization and assigns
2000 health. The two later `FE` records use the ordinary adjacent-player spawn
search. The recorded Elf collects the row-straddling potion, uses it near the
end, and reaches the exit; treating the hero's fixed host record as its logical
cell, or clipping the scripted hero to a camera held by lagging joined actors,
breaks that sequence. The late Magic record must also reach the potion
consumer directly: it spends the inventory byte, clears the on-screen monsters,
and raises the ordinary potion-use dialog before the final run to the exit.

The ordinary transporter landing also calls `dialog_first_encounter` with mask
0x01000000 at 0x50840-0x5084C. Its 150-frame message freezes
`main_move_players`, including `demo_ptr` and `demo_timer`, while the
transporter phase animation continues in the score/effect loop outside the
dialog-gated world band. A fresh MAME 0.289 trace therefore lands at slot 486
`(92,240)` during the still-live `32 D3` record, then resumes enough LEFT input
to reach slot 483 `(44,242)` before the next record. Omitting the dialog consumes
that input during the dissolve and strands the Elf against the wall below.
No host option may bypass this game-side timing event. The ROM's Reduce Text
setting keeps the full pointer bank in negative attract modes, so the timing-
critical transporter record remains present.

The demo is deterministic only given RAM the ROM never reinitializes. The
RNG seed (0x904BFC), the forcefield step timer and step (0x904048/0x904049) and
the transporter bounce (0x904030/32/34) all carry over from the attract screens
before it. A MAME 0.289 capture entered the demo with seed 0xBFE6, transporter
cycle 4/1/2 and forcefield 5/6; from there `attract_demo_init` and its maze
setup make exactly 1022 RNG draws, leaving 0x30C4. The forcefield timer matters
because `main_cycle_tport_and_ffield` draws `getrandom(8)` whenever it expires,
interleaving with the random walls' draws. Different carried values give a
different run, but not a different ending: 3,000 demos in gauntpy, each from a random seed,
transporter position and forcefield step, all took the Elf to the exit, between iterations 6,910
and 7,066. What does spoil the recording is a throw or a blow the last game left unfinished:

**A throw left over from the last game spoils the demo. Confidence: Verified** by
playing it on the ROM under Unicorn beside gauntpy, and on MAME 0.289 for the Elf's
position. `player_shooting` (0x9049B4) and `player_anim_counter` (0x9049BC) hold a
hero's throw in progress. Nothing resets them when a hero dies, a game ends, a hero
joins or the demo is set up; only the throw itself does. So if the hero in position 1
dies in the first frames of a throw, the demo's Elf, who takes that position, starts by
finishing it. The shot appears as soon as the opening message clears, at about frame 151 of a
demo whose Elf first fires at 1454. Until it does the hero cannot walk (0x4A9C0-0x4A9DA),
so the first recorded steps are partly lost and the rest of the recording is played from
the wrong place. In every run made this way the Elf never reached the exit, and the demo
ended on its timer. That throw clears the flag, so the next demo is normal.

What matters is the count the throw had reached. At 0, 1 or 2 the demo goes wrong; at 3
the shot appears at once but costs no steps, and the demo still finished; from 4 up
the shot had already left. Positions 0 and 3 carry it too: the Wizard and Warrior who
join late in the demo throw on arrival, and with a count of 0 to 2 (0 to 3 for the
Warrior) the Elf again missed the exit. Position 2 has no hero in the demo. In a game, the next hero to join
in that position throws one shot on arrival without Fire being pressed.

**A blow left over does the same. Confidence: Verified** the same way.
`player_fighting_dir` (0x9049AC) is not reset either (§4.4). If the hero in position 1
died striking down, down-right or down-left, the demo's Elf finishes the blow before
walking, loses up to fifteen frames of the recording, and never reaches the exit; only two
of the sixteen counts it can be left at are late enough to do no harm. Position 3 spoils
the Elf's exit the same way, and position 0 did not in any case tried. The next demo is
normal.

**The demo's bag pays whatever the last game left. Confidence: Verified** on MAME 0.289.
The Elf opens a chest, which in the demo always holds a bag (0x52688), and picks the bag up
at iteration 1024. The demo never calls `maze_addrandompickups`, so `special_bonus_score`
still holds the last level's value: 0 after power-on, usually 100, 2000 if a dragon died on
it. The run is otherwise the same, and only the Elf's score differs: it leaves with 500,
600 or 2,500.

The whole setup runs inside one loop iteration lasting about 27 fields. The
frame counter (incremented by the loop on entry, 0x42A86) stands still while
the vblank semaphore counts up, and the first overflow check afterwards sets
`frame_overflow` to 8, which decays to zero over the next four iterations.
Generators in attract mode run off their retry countdown rather than the
spawn probability, so that throttle has no effect on the demo.

When every recorded actor has finished the status-8 exit animation,
`level_players_active` reaches zero but the normal level transition is not
committed. `main_start_game` 0x48026-0x480E2 sees the status-2 players, waits
for shared effect pictures 13-16 to clear, and takes its explicit DEMO arm at
0x480B6: `player_resetall`, `attract_timer = 0`, and immediate dialog teardown.
The later `main_attract` call decrements that timer below zero and rotates DEMO
to LEGEND. The actors and their computed `level_next` never become a playable
level.

### 6.4 Attract-Mode Interruption

During attract mode, the game checks the raw input words at
`player_input_raw` (0x904920) for **all four** positions, tested in pairs.
With paid pricing (`coin_multiplier` 0x9049E2 nonzero) it masks with `0x03`,
so either FIRE or MAGIC qualifies; in free play (multiplier 0) it masks with
`0x02`, so only FIRE does. The words are active low, so a masked value equal
to the mask means nothing is pressed.

**Contradicted and corrected:** the former note named only 0x904922/0x904924
and described the input as transferring to gameplay. Neither holds. There are
five separate test blocks, and each one restarts an *attract screen* rather
than starting a session. A block is skipped while its own screen is showing:

| Block | Positions | Input | `start_attract_screen` argument |
|-------|-----------|-------|--------------------------------|
| 0x4460E | 1, 2 (blue, yellow) | FIRE/MAGIC | −1 (SCORES) |
| 0x44694 | 0, 3 (red, green) | FIRE/MAGIC | −2 (TITLE) |
| 0x44716 | 0, 3 (red, green) | joystick direction | −3 (DEMO) |
| 0x4477E | 1, 2 (blue, yellow) | joystick direction | −4 (LEGEND), with `attract_legend` reset to 2 |
| 0x447F8 | 1, 2 (blue, yellow) | joystick direction, LEGEND only | next legend page, or −1 when the last page has shown |

Entering gameplay is a separate path that runs every frame regardless of mode.
`start_attract_to_game` (0x44204) clears the word at 0x904918 (0x44266),
`global_delay_timer` (0x44366), `secret_need_hint` (0x44374) and
`welcome_elapsed_frames` (0x4437A), and parks `attract_timer` at 0xFFFF
(0x4436C). It does not touch `treasure_timer` (0x9049E8) or the per-hero
treasure counts: a game that ended in a treasure room leaves its count for the
next room to reload, and each hero's count clears as that hero spawns (0x48E86).

It has exactly three callers: `coincheck` at
0x42BE2 (a coin arriving while `game_mode` < 0 and either no player has health
or the mode is DEMO), `main_start_game` at 0x484B8 (free play only, on a
debounced **Magic** press edge), and `main_attract` at 0x448CE (attract timer
expiring in mode 0 with a player still holding health).

**Contradicted and corrected:** that edge was previously labelled FIRE. The
pattern `main_start_game` matches is `(debounce_A[player] & 0x1F) == 0x1C` at
0x48402–0x48416 over `debounce_shift_magic` (0x905F58), and §15 shows
`input_debounce` filling that register from raw input **bit 0**, which
`05_data_reference.md` §3.11 names `JOY_MAGIC_BIT`. Two independent readings
confirm the assignment: `main_handle_potions` — the Magic/potion handler —
tests the same register with the same mask at 0x4701E and, in demo mode,
`btst #0` of the demo record byte (§6.2 labels bit 0 MAGIC); while shooting is
gated on bit 1 at 0x4A9DE and 0x4ABFA. The start/join/character-commit press
therefore sits on the Magic line. `0x1C` is three frames released followed by
two frames held, because `roxl.w` shifts the newest sample into bit 0 and the
switches are active low.

The screen-switch tests tabulated above are a *different*, genuinely FIRE-only
comparison: they mask the raw input words with `0x02` at 0x4463E under free
play (`0x03` — either button — with paid pricing at 0x44616). The two must not
be merged.

The input thresholds are exactly 60 frames below each screen's loaded timer,
creating a one-second input lockout rather than changing screen duration:

| Mode | Threshold | Loaded timer |
|------|-----------|--------------|
| SCORES (0xFFFF) | 0x21C | 0x258 |
| TITLE (0xFFFE) | 0x5A1 | 0x5DD |
| DEMO (0xFFFD) | 0x1BE4 | 0x1C20 |
| LEGEND (0xFFFC) | 0x21C | 0x258 |

LEGEND has multiple sub-screens tracked by `attract_legend` (0x90491A),
initially 2 and counting down.

That one-second lockout gates **screen switching only**. `start_attract_to_game`
is reached from `coincheck` and `main_start_game`, both of which run every
frame in every mode and consult neither threshold, so a coin or a qualifying
press can begin a session at any point in an attract screen's life.
**Confidence: Verified.**

---

## 7. Transporter & Forcefield Systems

### 7.1 Transporter Animation

**Confidence: Verified.** The sparkle that `tport_cycle_start` makes uses pictures
0x924–0x95A. The effect of a pad ride or a corner transport is a different one: `handle_tport`
(§7.2) puts it in slots 25–28 (29 for the thief) with pictures 0x1DCF–0x1E00 from
`tport_transition_pictures` (0x578F2).
`tport_cycle_start` (0x47C0E) chooses an effect MOB in slots 0x0D–0x10 — the
shot-explosion block of `01_hardware.md` §8.7, reused as the four sparkle
channels for joining and dead heroes, the thief's arrival, exit and death, a dying Death or
dragon, opened chests and dissolving walls; the separate pad-animation block is slots 25–29 —
initializes its picture to 0x924, copies the source MOB's pixel position with new low bits,
inserts it into the depth list, and initializes one of the four byte animation
counters at 0x90497C–0x90497F to 0xFF. With all four in use it takes slot
`0x0D + channel` (0x47C4E), the channel unmasked. The thief's callers pass
`thief_victim`, so a thief with no victim (-1) would take slot 0x0C, a monster's
shot, and set the byte before the counters, the low half of the last depth key.  Part 3 of `main_score_update`
(0x4715E), not a separate function at 0x47DAE, increments those counters every
frame; on even counter values it indexes `score_star_picture_cycle` (0x576B6)
and removes the effect after counter/2 reaches 0x0E.  Address 0x47DAE is the
unrelated, checked `shot_impact_spawn(target_slot, shooter_slot)` routine.

The four byte counters deliberately overlap the last two words of the broader
`mob_depth_key` storage view.  They are animation-channel state, not
"transporter active flags."

Transporter position table: `tport_pos_table` at `0x910700` (word array[32]), populated during level setup.

### 7.2 Teleportation Sequence

When a player touches a transporter:
1. `player_tport` (0x50224) chooses the destination pad: the nearest other pad on screen, counting columns plus rows (0x502BA-0x50398). On a tie, a later pad in `tport_pos_table` replaces an earlier one only while the pad glow's direction word is negative (0x50374). With no other pad on screen, or with Transportability, the destination is the pad just touched (0x50252-0x5025A, 0x503A4-0x503AA). It then counts the usable cells around that pad. There must be one for this hero and one for each hero already bound for the same pad (0x503AE-0x504E8), or it returns 0 and nothing happens. Otherwise it starts the effect with `handle_tport`, sets `player_tport_phase` to 0 and plays sound 0x28. Part 2 of `main_score_update` then adds one to the phase every frame (0x472E6). At phase 10 `tport_player_flash` (0x50616) saves the player MOB's picture and sets it to 0x1709. The move is at phase 22, the picture returns at phase 32 and the effect goes at phase 46
2. `tport_player_move` (0x50662): for a pad transport, ignores the cell `player_tport` stored (which need not lie in the maze: 0x50578-0x505AA add the diagonal's row step to the pad's row without a mask, so a pad on row 31 can store a landing 0x400 up, as maze 87's pad 0x3EC stores 0x40D) and searches the destination pad's neighbours in the `tport_direction_rotation` order (0x5B71C), starting from the stick direction, or from `getrandom(8)` with the stick centred (0x506BC-0x506F6). With the stick centred and the destination being the source pad, or if nothing is usable, or if the first usable cell is the one the hero stands on (0x50820-0x5082A), the hero stays put and the arrival sparkle plays there (0x50A82). A corner transport has one candidate, the stored cell. Each candidate must be on screen, then pass `tport_check_dest` (0x50ADE) and `nearby_mob_clearance_test` (0x50D14). That test refuses the cell when a neighbour (offsets 0x578A2/0x578B2) holds another hero's record (hpos palette nibble 0x0C or more, not this player's) within 0x7C0 of the cell's reference in both axes. Only the column wraps: a neighbour cell at or below 0x20 or at or past 0x400 is skipped (0x50DA0-0x50DAC). The distance is a plain difference of the unsigned words (0x50DD2-0x50E18), so at column 0, whose H reference is 0xFE00, a hero at H 0 is 0xFDF3 away. If this hero is the thief's victim it then passes the jump to the thief's trail (0x50852-0x508B8). It removes the old player record, and resolves a permitted occupant at the landing cell (tricks 1/2/3 win on acid, Death or an exit there, 0x508FA-0x50922; then `resolve_move_tile_interaction`). If that started an exit (status 8) it puts the saved picture on the slot and stops (0x50940-0x50968). Otherwise it recreates the player there unless the cell is an exit, writing the record afresh (0x50984-0x509C8): picture 0x1709, H `(cell << 11) - 0x200 + 0x0C + player`, V `((cell & 0x3E0) ^ 0x3E0) << 6` plus size bits 0x12, type 0 and the player as its state, whatever the old record held. It then calls `handle_tport` (0x509DE), records the arrival pad for trick 0x56 (0x509E4), and runs `0x50BB8` once per public probe (0x50A18-0x50A66)
3. `handle_tport` (0x47CFE): copies player position to an animation slot and creates the `tport_create_splodey` effect
4. `tport_restore_player_picture` (0x50B88), the one-argument completion leaf called at phase 32, maps the player index through `active_mob_ids` and restores that MOB's picture from `tport_saved_picture[player]`

`resolve_move_tile_interaction(slot, player)` (0x50C7A) offers a record to
`player_tile_interact` and returns -1 when that handles it or the record is an
exit (type 0x10, which stays). Otherwise the record is removed: the thief
(type 0x0F) through `thief_remove_and_drop_loot(player, slot)` (0x4F5C8), with
its dropped loot resolved in turn, and anything else -- monsters, generators,
doors without a key -- through `moblist_remove_and_clear` (0x50CFE).

`thief_remove_and_drop_loot` trusts its caller that the record is the thief. It dissolves the
cell it was given (0x4F650) and removes the record `thief_current_pos` (0x904BA4) names (0x4F65C),
with no test of either. A start marker no hero took is also type 0x0F, and on a level with the
fake-exit flag the unused markers stay in the maze. A hero who fights one is paid the 500-point
bounty and leaves a dissolve on its cell, and with no thief out the record removed is slot 0's, the
top-left wall marker; the start marker stays, so every blow pays again. Hand contact under Unicorn
shows this (gauntpy S-289); no MAME capture covers it.

`0x50BB8(probe, hero_slot, player)` repeats one public probe from the landed
hero's record and resolves the first overlapping record until the probe
returns nothing, a hero (H palette nibble 0x0C-0x0F, 0x50BF2) or a wall marker
(0x8000/0x8001). Tricks 1 and 2 (acid, Death) are tested on each record first
(0x50C30-0x50C52). The reach is narrow, not the four neighbouring cells. The hero
is cell-aligned, four pixels left of its cell. A record with bit 15 in its picture
rounds to a cell anchor 16 pixels away, past the 0x7C0 overlap, and items and monsters
with the four-pixel H correction are 16 pixels away too. Executing the scan on every
object type as `maze_place_object` writes it, only the five power-ups 0x37-0x3B overlap,
in the cell to the left. Otherwise it finds live creatures that have walked close, and a
single-key pile a dead hero left. Those it collects or deletes.

The loop cannot hang on the ROM. It would need a record that survives
`resolve_move_tile_interaction` and still overlaps with a usable picture. Only a
transporter (a started teleport) and an exit survive, and both have bit 15 pictures;
exits are also rejected by picture at 0x50C02. A sweep of every other type under Unicorn,
forced to overlap with 0, 1 and 12 keys and with all powers, hit no instruction limit and
left no record behind. Exits and hidden potions need RAM the harness lacks, and a
transporter with a real destination was not exercised, so those rest on the picture argument.

`tport_check_dest(destination_mob_slot, player_index)` (0x50ADE) returns 1
for a blocked destination and 0 for a usable one.  The blocking cases are a
wall marker picture (0x8000) or picture 1, another hero's record, locked treasure (type 0x2F),
a dragon cell (0x3C), a transporter (0x3E), and door types 0x0D/0x0E when the player has no
key. An empty cell (picture 0) is usable.

A non-blocking occupied landing is intentional. At 0x508BA–0x509C8 the old
player MOB is removed first, `resolve_move_tile_interaction` handles the
destination, any surviving ordinary occupant is cleared, and `mob_create`
installs the player in that slot. This is why Transportability can land on and
replace monsters (including the acid and the Death of tricks 1 and 2), as well as
collect or clear other object types accepted by `tport_check_dest`.

Corner-squeeze transport has a separate landing exception. The player arm at
0x5015C clears `player_tport_type` instead of storing a destination pad. When
`tport_player_move` sees that zero at 0x50788 and the selected landing contains
picture 0x8000, it calls `pf_replace(landing, 0)` unless the object type is the
0x3F forcefield hub. The later destination check therefore accepts the cell and
the player replaces it. This is why Transportability can erase most wall tiles
when it lands on them, while protected hubs and edge/boundary cases remain.

The pre-landing path scan at 0x42744 also precedes ordinary tile interaction.
With Transportability, keys, food, potions, treasure, and power-ups encountered
as the blocking cell initiate the corner transition instead of being collected.
If the selected landing cell itself contains an accepted item, the normal
0x50934 interaction still collects it during relocation.

The move milestone is iterative, not an instantaneous jump to a preselected
cell. `tport_player_move` rotates the live joystick direction through the
eight-entry table at 0x5B71C until a usable neighbour of the destination pad is
found. It removes/recreates the player there and calls `handle_tport` again at
0x509DE, moving the reappearance sparkle from the source to the destination.
MAME 0.179 confirms the shipped demo moves player 1 from slot 492 `(180,240)`
to slot 486 `(92,240)`; the effect changes to the destination on phase 22.
For an ordinary pad (`player_tport_type != 0`), the successful candidate path
first calls `dialog_first_encounter(player, 0x01000000)` at 0x50840-0x5084C.
Corner transport skips this call.

**Display-origin clarification.** `scroll_hpos_origin` at 0x904AC2 remains
`(pf_hscroll - 8) << 7` for player/shot boundary arithmetic. It is not the
tilemap crop origin. Updated MAME 0.289 screenshots and RAM traces align visible
playfield pixels directly at `pf_hscroll`: demo value 5 has zero pixel offset
against gauntpy only when the renderer also starts at world X=5.

### 7.3 Forcefield Segment Format

Each entry in the forcefield segment table at `0x910780` is a 16-bit word (terminated by 0):

| Bits | Field | Description |
|------|-------|-------------|
| 15 | direction | 1 = horizontal, 0 = vertical |
| 14 | wrap | 1 = wraps around maze edge |
| 13–10 | length_m1 | Distance to the far hub minus 1, which is the number of field cells between the hubs (at least 1) |
| 9–0 | hub_slot | Slot position of forcefield hub (row × 32 + col) |

`forcefield_segments_setup` (0x53398) builds the table at level setup, scanning hubs in
slot order, and takes no new hub once it has 0x3E segments. From each hub it looks right for another hub, up to 15
cells (16 from column 0), and **wraps within the row whatever the level's wrap flags say**:
reaching column 0 sets bit 14 and carries on, as far as 17 cells from the hub (0x53436-0x5344A). Then it looks down up to 15
rows, never wrapping; the scan stops at the bottom of the maze. Only a marker
picture ends a scan: 0x8000 (a wall) or 0x8001 (an exit, a transporter, a trap trigger or a stun floor), and a hub in the very next cell makes no segment. Each
segment found ORs bits into the hubs' state words: 0x800 (across) or 0x1000 (down) on the near
hub, 0x2000 or 0x400 on the far one. `pf_floor_update` reads those bits back to pick the hub's
picture from table 0x5BA70.

`pf_isff` (0x5FC5E): iterates the segment table. For each entry:
1. Extract hub_slot from bits 9-0; compute delta = query_slot - hub_slot
2. If bit 14 (wrap): adjust delta for maze edge wrapping
3. If delta ≤ 0: no hit
4. If bit 15 (horizontal): hit if delta < length
5. If vertical: check same column, then check delta/32 < length

### 7.4 Forcefield Color Cycling (`main_cycle_tport_and_ffield`, 0x40528)

Part 1 (transporter): 2-bit sub-frame divider at `0x904034` ticks every 4th frame. Position counter at `0x904030` bounces 0→5→0 via direction word at `0x904032` (±1). Power-on leaves the direction 0, so the cycle's first step only sets it (0x4055E) and the counter starts moving a step later.

The resulting `tport_cycle_pos` selects one of the six 16-byte palette blocks
at 0x5AFAE for the VBLANK color copy.  This is palette animation and is
independent of the effect-MOB picture sequence in §7.1.

The pad itself is a live 2×2 **playfield stamp**, tiles 0x49E–0x4A1, rendered
through playfield palette 4; marker picture 0x8001 does not name a MOB sprite.
VBLANK copies six words from the selected 16-byte record into palette entries
8–13, producing the moving highlight.

The same VBLANK block pulses special-floor palettes on alternating fields.
Playfield palette 1 (traps) moves by 0x1011 between 0x4044 and 0xA0AA;
palette 2 (stun) moves by 0x1110 between 0x2220 and 0xEEE0. The steps are word
arithmetic with unsigned compares (0x403DE-0x40446): when a palette load has left
a colour at 0, the stun pulse's first step down wraps it to 0xEEF0 rather than
stopping at the floor. The selected floor-pattern color indices come from the
byte tables at 0x405C8 and 0x405D8.

"Alternating fields" is the frame counter's parity, not the fields' own: the
steps run only when `frame_counter` (0x904006) is even (0x403C4-0x403CE), and the
main loop, not the interrupt, adds one to that counter once per pass (0x42A86).
A pass that spans several fields leaves the counter standing, so every field
inside it sees the same parity. On an even count the pulse steps at each of
them and races ahead; on an odd one it stands still. Level setup is such a pass
(level 1's load spans 28 fields on MAME), so on the board the pulse's phase
after a load depends on how long the load ran and on the counter's parity when
it began. The stun ramp is 24 steps long, there and back, and the trap ramp 12,
so the phase is the extra steps modulo those. A model that gives every pass one
field steps the pulse once every two passes and keeps a constant number of steps
from the board's for the rest of the level. Under MAME 0.289 the six pulsing
words (entries 0, 9 and 11 of playfield palettes 1 and 2 in those games) differed from the
harness's on every frame after level 1's load, until the next long pass moved
the phase again. **Confidence: Verified** by disassembly and MAME 0.289 dumps
(gauntpy `ISSUES.md` S-263, S-271).

Part 2 (forcefield): Step counter at `0x904049` cycles 0→7. Each step's duration = ROM table value + random(8). On even steps: reads one of 4 color words from ROM table at 0x405C0, writes to `forcefield_color` at `0x904046`. On odd steps: writes 0 (blink off). Game VBLANK copies that live word into the three selected playfield palettes at offset 0x40 (0x403B2–0x403C0), so a host renderer must re-palette the segment cells each frame rather than leaving the level-load raster cached.

Segment setup recognizes a partner hub before treating its 0x8000 marker
picture as a blocker. Real FORCEFIELDHUB records use that marker; testing it
first builds an empty one-shot table and leaves later lit phases harmless.

**Forcefield contact damage. Confidence: Verified** by disassembly at
0x4AA42–0x4AAB8 inside `main_move_players`. The check begins with
`tst.w 0x904046` and skips the whole damage branch while the live field colour
is zero, so a blinked-off field is harmless. An invulnerable hero is skipped too (0x4AA56). While the field is lit, each
frame of contact charges the player a per-character amount read from
`forcefield_damage_table` (0x5813C) as a longword at index
`character + 4 × armor-power` (`btst #1,1(a0,d0.w)` on `player_powers` at
0x4AA82 selects the armoured half): `{2, 2, 6, 4}` for Warrior, Valkyrie,
Wizard, Elf, and `{1, 1, 5, 3}` with extra armour. A byte scan of the whole
128 KB image for the 32-bit literal 0x0005813C finds exactly one reference,
the `lea` at 0x4AA96, so this is the table's sole consumer; the former
`health_drain_table` name and its "per tick, indexed by difficulty" gloss were
**Contradicted** — the time-based drain is the flat `subq.l #1` in §4.3.
Contact also arms the looping hurt/silencer sound timers in §21.
The branch then writes 0x12 to `hurt_cooldown[player]` at 0x4AAFC-0x4AB02.
On the following VBLANK, 0x401DE-0x40304 subtracts six and copies the
player-position/character-specific hurt colors into that hero's live MOB
palette. Continued contact reloads 0x12 after every VBLANK; after the hero
leaves, the remaining 0x0C→0x06→0 sequence completes.

---

## 8. Dragon System

**Confidence: Verified** for state-machine entries, segment rendering, shot
allocation, and proximity/fire contracts.

### 8.1 Dragon State (`main_handle_dragon`, 0x54454)

Dragon state is encoded in `ram.dragon_state` (`0x904890`) as a bitmask:

| Bit | Meaning |
|-----|---------|
| 0 | Sleeping / wake transition (normal active state is 0) |
| 1 | Stunned |
| 2 | Turning |
| 3 | Locked firing pose (sustained close-range flame) |

**Wakeup:** `dragon_player_proximity` (0x549EA) receives previous/current packed
cells. It reacts when current enters the wrapped rectangle from head column
-4..+5 and row -5..+4 while previous is zero or outside. Sleeping state with a
zero counter starts the 49-frame wake. With a negative one, a dragon settling back to
sleep, the count changes sign, so -20 becomes a 20-frame wake. With the head on rows
1-4 or 28-31 the rectangle wraps, and its top row, -5, is then missed. The routine
takes the previous cell first: callers push `(previous, current)`, as 0x512AC does.

While the dragon sleeps (bit 0 set, counter zero), `main_handle_dragon` returns at
0x54472-0x5447E, before it counts down `dragon_fire_cooldown`. During the wake the
counter falls by one per frame; every sixteen counts the head takes a picture from
0x5D508 at `(counter >> 4) + facing * 2`, and when it reaches zero 0x5451E clears the
whole state word, not just bit 0, and picks a path with `getrandom(5)`. A dragon
put back to sleep by a second potion (0x4710E-0x4711E, §4.6.1) starts at -49 and
climbs to zero with the pictures at `((counter + 0x31) >> 4) + facing * 2`, and then
stays asleep. A turn steps its counter toward zero and
every eight counts shows 0x5D568 at `((counter >> 3) + facing) & 7`.

**Active:** Every eight counts it redraws the head, tests the current path byte's fire
trigger, allocates a shot with `dragon_find_free_shot_slot`, calls `dragon_fire_setup`
when possible, and only then chooses a new target with `dragon_choose_move_direction`,
so a shot uses the target chosen at the update before. The other three segments are never
redrawn. Every frame, while a target within three cells lies the way the dragon faces,
`dragon_update_fire_lock` tests the sustained flame; otherwise 0x5473A clears bit 3.

**Stunned:** a potion used near an awake dragon sets bit 1 (0x47124, §4.6.1).
`main_handle_dragon` freezes path/pose/fire work while it is set, but a turn already
begun still finishes. 0x90487C remains the independent fire cooldown. A proximity-entry event clears
stun immediately and plays sound 0xD5. Because shot collision invokes proximity
first, the dragon cannot remain harmless while the player shoots it.

### 8.2 Dragon Movement and Attacks

`dragon_choose_move_direction` (0x53E4A) picks a hero to face; the dragon never moves.
For each hero with a record, health and status 1 it takes the larger of the two axis
distances, and the direction along that axis (the current facing when they are equal).
The nearest hero under 240 pixels wins, the higher-numbered player on a tie, unless a
wall stands before the dragon that way. It then updates the packed state, the facing and
the signed turn counter.
The low nibble selects the player (4 means none), bits 4–7 hold the cardinal
facing, and the high byte is the selected player's forward-axis distance in
16-pixel cells. Directly above/right/below/left maps to compass 0/2/4/6.
The distances are taken in native units (0x53E66-0x53F28): the head at
`(H + 0x800) >> 7`, `(V + 0x800) >> 7` and a hero at `(H + 0x600) >> 7`,
`(V + 0x400) >> 7`, the H difference wrapped by ±0x200 whatever the maze, the V
difference never. A head record with its V word just under 0 would be above
every hero, where screen rows folded into the playfield put it below them
(`rom_sweeps.py dragonaim`, S-256); play never makes one, since the head's record
keeps the V word it was placed with (0x001B on row 31) and its sway goes into
`dragon_head_vpos`. The death loot's two cells come
from the head's own words (0x400 is added for the poof and taken off again,
0x54242-0x542BA) plus ±0x800 steps by facing (0x5D408-0x5D427), the potion's step
counted from the bag's cell. One of the two always lands on the head's cell and the
other on the cell above it (facing 0 and 4) or to its right (2 and 6). Each position gives column `((H >> 7) + 8) >> 4` and row from `((V >> 7) + 8) &
0x1F0`, turned over (0x54248-0x54318).

The obstruction test is also a target-publication gate, not merely a later
movement veto. At 0x53FE0-0x5400C either leading footprint cell containing
picture 0x8000 skips that player before its index, direction, or distance can be
selected. Consequently a close aligned player behind that leading wall does not
activate sustained flame lock. The test reads `0x902000 + 2 × cell`, so a probe
past slot 0x3FF (moving down from the bottom row) reads the H-position table
that follows the picture table; its words are almost never 0x8000, so such a
cell counts as open. Directly above/right/below/left maps to compass 0/2/4/6.
No-target state is `4 | facing<<4 | 0x1000`.

The routine at 0x53D10, `dragon_update_fire_lock`, tests the muzzle's alignment:
it is the muzzle-alignment test described below, setting or clearing state bit 3.

`dragon_fire_setup` (0x54748, formerly `_x100`/`dragon_fire_attack`): fires one projectile into the monster-shot channel `dragon_find_free_shot_slot` handed it. Sets `dragon_fire_cooldown` (0x90487C) = 8; the *owner* recorded in `active_mob_ids` (0x9048C8) is `dragon_seg_mob_ids[tbl_0x5D4B8[pose + facing*2]]` (a signed-byte index into the 4-word segment MOB-id array at 0x904894), while the spawn position is masked (`& 0xFF80`) out of `dragon_seg_mob_ids[0]` at 0x547DC/0x547EE. Every per-channel word is indexed by `shot_slot - 1`, not by the MOB slot: `active_mob_ids[shot_slot-1]` (0x547CA), `shot_direction[shot_slot-1] = dragon_facing` (0x9049C4, 0x547D8) and `shot_anim_lifetime_counter[shot_slot-1]` (0x904B02, 0x54816/0x548AE).

**Two branches, chosen by the caller (0x546D6–0x546E2).** The caller sign-extends `dragon_move_state`'s high byte — the winning candidate's forward-axis distance in cells, stored as `dist << 4` at 0x5406A — and passes 1 when it is ≤ 3:

| | close-range breath (0x5480A) | long-range fireball (0x54894) |
|---|---|---|
| `shot_anim_lifetime_counter` | 0x13 | `shot_counter_reload[shot_slot-1]` |
| picture table | `special_projectile_picture_table` (0x58E3E) at `(facing & 6)*10 + counter` | `projectile_picture_table` (0x58B8A) at `facing*2 + 0x20 + counter` |
| H word low byte | `0x30 + 8` = 0x38 — the **max-tier** strength bits plus palette 8 | `0x20 + 0xE` = 0x2E — tier-2 bits plus palette 0xE |
| V word low byte | 0x12 (3×3 tiles) | 0x09 (2×2 tiles) |
| H muzzle offset | `tbl_0x5D428[facing>>1] + tbl_0x5D4C8[pose]` | `tbl_0x5D4C8[pose]` |
| V muzzle offset | `tbl_0x5D430[facing>>1] + tbl_0x5D4E8[pose]` | `tbl_0x5D4E8[pose]` |

Because the breath's H word carries 0x30, `main_handle_shots` treats it exactly as a max-tier monster shot: the fixed large collision box (0x4094C), the 0x50 velocity block, motion only on even frames (0x478CE), the `special_projectile_picture_table` animation, removal when the counter reaches zero (0x477E8), and the last row of `monstshot_damage_tbl` (+0x20). The fireball uses the row before it (+0x18), which holds the same eight numbers. A hit by either raises the "shoot the dragon's head" dialog and, when the level's trick is number 9, adds one to the victim's *Don't Get Hit* count (0x4B288–0x4B2AE). The setup finishes by depth-placing the channel from the words it has just written (0x54952).

The `0x12` V low byte is also authoritative display geometry: width and height
are both three tiles. Although the picture comes from a projectile table, it is
not an ordinary 2x2 projectile and must be decoded as the live 3x3 MOB.

After target selection, the muzzle-alignment check runs. Within three cells,
a vertical-facing dragon locks when the horizontal error, muzzle minus hero, is
−16 to +17 pixels; a horizontal-facing dragon locks when the vertical error is
−16 to +16 pixels. The locked bit holds a fire phase instead of advancing the path, which
creates the sustained flamethrower rather than a single puff.

`dragon_find_free_shot_slot` (0x540E8) scans the **ordinary monster-shot** MOB slots
8 down to 5 and returns the corresponding logical subslot 4 down to 1, or zero
when all four are occupied; the caller adds 4 back to recover the MOB slot. The
dragon therefore has no projectile channels of its own — its fire shares slots
5–8 with demon fireballs, and never uses the lobber channels 9–12. It is called
when the current path byte's fire bit is set, `dragon_fire_cooldown` == 0, and
`(dragon_move_state & 0xF) < 4`.

### 8.3 Dragon Path System (fully decoded)

The path table at 0x5D578 is **5 path programs × 16 bytes** (0x5D578–0x5D5C7), *not* 128×16. The current program is `dragon_path_num` (0x904886, 0–4); the byte index is `dragon_anim_ctr` (0x904892) >> 3, so the path phase advances every 8 frames and wraps at 128.

The ROM reads it as one flat table with a signed index, `0x5D578 + (counter asr 3) + path * 16` (0x53D3C-0x53D5C, 0x5412E). A turn or a return to sleep can leave the counter negative (a turn starts at ±17 or ±33). Only the lock test on the frame a turn starts reads with it: 3 or 5 bytes back, in the turn pictures at 0x5D568 for path 0 and in the program before for the others. A hit during a turn or a return to sleep is refused (0x54142–0x54146) before the byte is read.

**Path byte format:** bit 0 = fire trigger; the **pose is `byte >> 1`** (0–3). The ROM builds *two different indices* out of that byte, and they are not interchangeable:

| index | formula | width | tables | disassembly |
|---|---|---|---|---|
| pose index | `(byte >> 1) + facing*2` | 16 | `dragon_fire_segment_tbl` 0x5D4B8, `dragon_pose_hdelta/vdelta` 0x5D4C8/0x5D4E8 | 0x53D5C–0x53D70, 0x54790–0x5479E |
| head index | `byte + facing*4` | 32 | `dragon_head_pics` 0x5D528, `dragon_head_hdelta/vdelta` 0x5D438/0x5D478 | 0x54616–0x54626 |

The head index is exactly `2 × pose index + fire bit`, so each (pose, facing) owns an adjacent **mouth-closed / mouth-open** pair, and the delta tables differ within each pair along the facing axis: the head lengthens in the direction the dragon is facing when it opens its mouth (facing 0/4, the vertical pair, move in V; facing 2/6 move in H). Reading the head tables with the 16-entry pose index therefore both picks the wrong frame and can never reach the second half of the table.

Head rendering per phase boundary writes `mob_picture[dragon_seg_mob_ids[0]]` from 0x5D528 and produces `dragon_head_hpos/vpos` (0x904882/84) as `(delta + segment word) & 0xFF80` — position field only, no palette and no sprite size (0x5466C/0x5469E). **Contradicted and corrected (twice):** an early note gave `byte + facing*4` for *everything*, which is wrong for the fire/segment tables; the correction then applied `(byte >> 1) + facing*2` to everything, which is wrong for the head tables — it was verified against 0x53D5C–0x53D70, the *fire* path, and never against 0x54616.

**Sustained fire:** while locked-in (state bit 3), a fire byte at a phase boundary holds the counter for as long as the lock lasts. The cooldown does not end the hold: it spaces the breaths, one every 8 frames while a shot slot is free. Otherwise the counter advances mod 128, and each advance clears the cooldown (0x545E8), so an unlocked dragon's rate of fire comes from its path alone.

**Death.** The ninth hit (0x54232-0x5444A) starts the poof on the head, removes all four segment records, and drops a score bag and a hidden potion (`getrandom(6)` picks its picture) at offsets from the head chosen by facing. It then clears only `dragon_seg_mob_ids[0]` (0x5440A); the other three ids, the head words and `dragon_state` keep their values. The dragon's own routines stop at the zero id, but `dragon_shot_hitbox_adjust` (0x54B84, 0x54BAA) and `dragon_shot_hit` (0x5413C) do not test it, so a shot at the top edge that mistakes a stray word for the dragon still reads them. It also sets `secret_need_hint` and a 2000-point special bonus, and, on a level whose trick is number 9, writes 2 to the shooter's *Don't Get Hit* byte unless it is 1 (0x54420–0x54444); either value fails that trick at the exit (§10.6).

**Damage rules** (`dragon_shot_hit`, 0x54112, called from `resolve_shot_hit`): hits only count when the fire bit is active (mouth open) and the dragon is not sleeping/turning; each hit plays sound 0x3A, increments `dragon_hits` (0x904880) — the 9th kills the dragon — and switches to a new random path (getrandom(5)), fast-forwarded to the first byte matching the current pose so the animation stays continuous. Before the impact tail, 0x541E8–0x5422A rewrites the primary segment's hpos palette nibble as `5 + (11-hits)/3`: hits 1–2 use palette 8, hits 3–5 palette 7, and hits 6–8 palette 6, visibly darkening the dragon in three bands. Every shot that reaches the routine bursts: a miss, or a hit on a waking, turning or closed head, spawns the shot's impact sparkle through `shot_impact_spawn` (0x54162–0x5416E), and a hit that does not kill branches back to that spawn at 0x5422E.

`dragon_shot_hitbox_adjust` (0x54B68) compares the shot against the separately
tracked moving-head coordinates and adds `0x1000` to the doubled candidate index
on overlap. `shot_mob_collision` then shifts right once, so
`resolve_shot_hit`/`dragon_shot_hit` receive the packed slot tagged with
`0x0800`. The damage handler's `target >= 0x400` gate depends on that tag;
returning only the bare segment slot makes every player shot look like a miss.

The box's width and span come from `dragon_shot_collision_width` (0x40BC8,
0x40BD0) by the shooter's character (0x40A50–0x40A66), with no test that a hero
fired. For a monster's shot the index reads past `player_character`: channels 4–7
take the `player_joystick` words (0x9048F0) and channels 8–11 the
`lobber_shot_vec_h` words (0x9048F8), and whatever ROM words those select are the
box. Nothing shows for it: `resolve_shot_hit` ends a monster's shot at the dragon
the same way with or without the tag, so only the separation words 0x904024 and
0x904026 differ.

### 8.4 Dragon ROM Data

| ROM Address | Content |
|-------------|---------|
| 0x5D438 | `dragon_head_hdelta` — 32 head hpos delta words, indexed by `path byte + facing*4` |
| 0x5D478 | `dragon_head_vdelta` — 32 head vpos delta words, same index. The V axis grows upward, so a positive entry walks the head *up* the screen |
| 0x5D4B8 | `dragon_fire_segment_tbl` — 16 signed bytes: which segment MOB the fireball spawns from, indexed by `(path byte >> 1) + facing*2` |
| 0x5D4C8/0x5D4E8 | `dragon_pose_hdelta` / `dragon_pose_vdelta` — 16 pose/facing muzzle-offset words per axis, same 16-entry index |
| 0x5D428/0x5D430 | `dragon_breath_hdelta` / `dragon_breath_vdelta` — 4 words each, indexed by `facing >> 1`; only the close-range breath branch adds them |
| 0x5D508 | `dragon_body_pics` — 16 animation/facing picture words |
| 0x5D528 | `dragon_head_pics` — 32 head picture words, indexed by `path byte + facing*4`; values run 0xA100–0xA2F0 |
| 0x5D568 | 8 further picture words, selected outside the per-phase head update |
| 0x5D578 | `dragon_path_programs` — 5 × 16-byte path programs (see 8.3) |
| 0x54BD6 | `dragon_head_hitbox_offsets` — five padded words forming four overlapping H/V pairs for the cardinal head hitbox |

The dragon data ends at 0x5D5C7. The region 0x5D5C8–0x5DA15, formerly misattributed to the dragon path table, contains the 16-entry playfield palette table, special palettes/color ramps, and the "SECRET CODE" contest strings — see `05_data_reference.md` §5.

---

## 9. Thief / Mugger System

**Confidence: Verified** for state transitions, targeting inputs, collision
callbacks, transport behavior, and route-table effects.

### 9.1 Thief State Machine (`main_thief_anim`, 0x4E8DC)

States (in `ram.thief_mode`, `0x904BA0`):

| Mode | Behavior |
|------|----------|
| THIEF_DEAD (0) | Not deployed |
| THIEF_PURSUE (1) | Approaching target player |
| THIEF_ESCAPE (2) | Fleeing after stealing |
| THIEF_JUMPJUMP (4) | After a theft, until the jump and taunt are over; never set for a mugger (0x4E230, 0x4E284) |
| THIEF_DODGE (8) | Dodging a hero's shot; the mugger never does (0x4E9A2) |
| THIEF_ENTER_OK (16) | The thief has stolen on this level, so only a mugger may come |
| THIEF_ENTER_OK_MUGGER (32) | The mugger has stolen on this level, so only a thief may come |
| THIEF_IS_MUGGER (128) | Mugger variant |

It robs the first hero it runs into, whether or not that is the one it is chasing: `thief_move_engine` passes
the blocking record's own player to `thief_steal_from_player` (0x4E1FE). A hero in a transport is spared, and a
visitor whose escape bit is set, a dodging thief included, takes nothing (0x4E216).

`thief_exit` (0x4E122) turns a visitor that is present and not yet escaping toward its start: it clears the
pursue and dodge bits, sets escape, and heads for `thief_previous_pos`, recomputing the path if it is
standing there. With no visitor present, or one already escaping, it sets `thief_enter_time` to -1 instead,
which cancels a scheduled arrival. It has three callers: the theft itself (0x4E224), the victim's death
(0x46B78), and the victim leaving through an exit (0x52C50-0x52C58).

Three first-encounter records belong to the visitor. A theft shows record 20, "KILL THIEF TO RECOVER
STOLEN ITEM" (0x4E40A), and a mugging record 29, "KILL MUGGER TO RECOVER FOOD" (0x4E274). A getaway at
the start cell shows record 21, "FIND STOLEN ITEM ON NEXT LEVEL", to the victim (0x4EBFA-0x4EC0A): for a
thief unless it carries nothing (0x7D30), and for a mugger only when it carries food and the victim
still has a record in the maze.

Deployment waits for room. If `thief_start_location` holds a record, or fails
`tile_occupancy_test` (0x4DEFA), `main_start_thief` reloads `thief_enter_time`
with 0x12C and tries again later (0x4DFE0). It never chooses a new victim.

Deployment is visible state, not an instantaneous sprite write. After
`mob_create`, 0x4DF84 calls `tport_cycle_start(start, victim)`, placing the
shared 3x3 transporter effect in the first free effect slot of 13-16 (the victim's own,
13 + player, when all four are busy) while the visitor begins its 0x3C-frame entrance
pause. The successful escape-at-start arm similarly
calls `tport_cycle_start` at 0x4EC20 before `moblist_remove_and_clear`, so both
arrival and departure use the same poof animation.

The deployment H argument is not the raw cell origin. At 0x4DF54-0x4DF64 the
ROM computes `slot * 0x800 - 0x200 + palette`, whose 16-bit position field is
`cell_x * 16 - 4`. This matches the thief transporter destination anchor. The
common movement handoff's +12-pixel body bias assumes that correction; omitting
it shifts the visitor four pixels right and makes a two-cell corridor look like
one centered path instead of two cell-owned lanes.

**Post-theft jump. Confidence: Verified** at 0x4E90C–0x4E99C. This is the ordinary
thief's alone. After a theft it keeps running until `thief_anim_counter` reaches 0x1C.
The walk cycle counts in the same word (0x4ED76), so on open floor that takes 14 frames, not 28.
From then on it stands while the jump frames from 0x58C8A play, one every
four frames, until the counter passes 0x3B.

**Escape taunt. Confidence: Verified** at 0x4E960–0x4E992. When the escape
animation counter passes 0x3B, `getrandom(2)` selects one of two *pitch*
variants, not a player. Index 0 plays sound 0x62 plus speech 0x63 and index 1
plays sound 0x64 plus speech 0x65, i.e. the high-pitched “HEE HEE HEE” or the low-pitched “HA HA HA HA”, each with
“YOU CAN'T CATCH ME!” at the same pitch, in `refs/soundcmds.csv`. The tables at
0x5B6FA and 0x5B702 are therefore pitch pairs; their `thief_`/`mugger_` names
are historical and do not reflect the selector.

**Mugger selection. Confidence: Verified** at 0x4E516–0x4E568 inside
`thief_timer_set`. The routine returns without scheduling when both
`THIEF_ENTER_OK` (bit 4) and `THIEF_ENTER_OK_MUGGER` (bit 5) are already set.
Otherwise, with bit 5 clear, `getrandom(32) < 16` makes the next visitor a
mugger; if that roll fails, bit 4 (thief already used) forces a mugger anyway.
`ram.thief_speed` (0x9048BC) is then loaded with **0x180 for the mugger and
0x200 for the ordinary thief**, so the mugger is the *slower* of the two. These
are the same per-frame movement units as the player speed table (Elf 0x100;
the others 0x80, with another 0x80 on some frames).

**Shooting the visitor. Confidence: Verified** at 0x4B784–0x4B80A inside
`resolve_shot_hit`. A hero's shot kills the ordinary thief. A mugger whose
speed is not yet 0x200 survives an ordinary shot, which adds 0x80 to
`ram.thief_speed` (0x4B7F0) and so brings it to the thief's 0x200; at that speed the
next shot kills it. A supershot kills it at either speed.

The two bit-4/bit-5 latches count successful theft variants, not deployments.
Once both are set, `thief_timer_set` refuses another schedule. Therefore at
most one ordinary thief and one mugger can successfully steal on a level, but
there is no fixed deployment limit: killing a visitor before it steals leaves
its variant latch clear, and the removal tail schedules again.

**Escape cleanup and returned loot. Confidence: Verified** at
0x4EB9A-0x4EC50 and 0x44166-0x441A6. On the escape route's first return to the
recorded start cell (with a different predecessor), the live thief/mugger MOB
is removed (0x4EC2C) and `thief_current_pos` is cleared (0x4E4EC). Carried loot is copied to
the next-level longwords. `maze_addrandompickups` later restores mugger food
and thief loot with `maze_randomplace`'s `getrandom(0x3E0)+0x20`, then `+0x51`
modulo 0x400 until it finds an empty non-reserved cell. Any thief
loot also sets `special_bonus_score` to the longword shifted right six: the bag's value
for a stolen multiplier, 0 for a potion or key. The
routine's opening `mazenum_current < 0x73` gate excludes secret rooms.

The ordering establishes a useful state invariant. At 0x4EC2C the escape path
calls `moblist_remove_and_clear` on `thief_current_pos`, then 0x4EC50 calls
`thief_timer_set`, whose first action clears that word. The kill path
through `thief_remove_and_drop_loot` has the same remove-before-reschedule
contract. Level replacement has a separate earlier owner:
`maze_new_level_setup` clears `monster_slowmo_timer` at 0x438C2, stores 0xFFFF
in `thief_enter_time` and `thief_victim` at 0x438CA/0x438D0, and clears
`thief_current_pos` at 0x438D6 before `maze_setupnew`. A port that postpones
those writes until `thief_setup` can let a stale zero timer deploy at the old
start location in the new MOB table, then clear its identity while leaving the
record behind. The reset must precede maze construction; kill cleanup still
uses the ROM's single canonical current record.

### 9.2 Thief Targeting (`thief_target_calc`, 0x4DFF6)

Calculates player "wealth" using weighted sum of: shot power, extra speed/shot speed/magic power/armor/fight power, potions, bonus multiplier, keys. Selects the wealthiest player as target, the first of equals. A player counts with any nonzero status, health and a record (0x4E018–0x4E03C), so one on the way out of an exit does too. Stores in `ram.thief_victim` (`0x904B9A`), -1 with nobody to choose.

Scheduling establishes route ownership before the delay begins. Only
`main_start_game`'s level hand-off runs `thief_setup` (0x4835E); the attract demo
never does, so `thief_mode`, `thief_speed` and the route words keep whatever the last
game left in them until the next game's first level. The timer, victim and position do
not: `maze_new_level_setup` resets those for the demo's maze too.
`thief_setup` (0x4E432) calls `thief_target_calc`, copies that player's current
packed cell into both `thief_start_location` and `thief_victim_pos`, and only
then calls `thief_timer_set` (0x4E4D8) to load `thief_enter_time`. Consequently
every victim cell handoff during the entire arrival countdown reaches
`thief_track_victim_move` and extends the low-nibble pursuit trail. Deployment
at 0x4DEDC creates the visitor at the saved old player cell, not at the
victim's then-current position; the accumulated trail is what connects the two.
After creation the same timer is reused for the 0x3C-frame entrance pause before
`main_thief_anim` begins moving the MOB.

**Confidence: Contradicted.** The former name was corrected: the distinct routine at 0x4FCF0
does not calculate wealth. `thief_find_aligned_shooter()` scans the four heroes' shots,
MOB slots 1–4, not the heroes: a shot must be in flight, its direction must be opposite
`thief_direction`, and the shot's own position, wrapped where the maze wraps, must lie on
the thief's ray by the eight-direction dispatch table at 0x4FE08. The offsets are first
divided by 16 toward zero, so a shot up to 15 pixels off a straight line still counts. It
returns the first matching player in D0.l or -1. `main_thief_anim` then calls
`thief_begin_dodge` (0x4E1B8), latches that player/direction in
0x904060–0x904062, and later calls `thief_end_dodge` (0x4E172) when that shot is gone
(0x4E9D2) or its direction changes (0x4E9F2). Those two helpers set/clear thief-mode bit 3, toggle
the low pursue/escape bits with XOR 3, and repair `thief_next_pos`; they do not
mark an item stolen or abort a theft transaction.

`thief_track_victim_move(new_packed_pos, player_index)` (0x4E630) is called
from player movement and transporter paths. If the player is the current
`thief_victim` and the position changed, it records the direction from the old
position in the low path-grid nibble and updates `thief_victim_pos`. It does
not erase a MOB or write a blank tile.

The high nibble is built while the visitor follows that low-nibble trail.
Whenever it reaches its selected next cell, `thief_move_engine` writes the
opposite of the pursuit direction there, but only if that high nibble is still
empty and the visitor is not already escaping. The result is a reverse route
from the victim back toward `thief_start_location`; transporter completion
writes the same kind of reverse edge at its destination. Switching to escape
mode therefore changes which nibble `path_grid_get_direction` reads rather than
running a new path search.

Killing the visitor during that transition has an explicit cancellation tail at
0x4F662–0x4F6A0. It removes a distinct destination placeholder when present,
removes physical animation slot 29 from the depth list and clears its picture,
then writes -1 to `tport_frame_counter`. The earlier 0x4F650 call has already
started the separate death poof in the ordinary effect pool, so cancellation
must not erase that replacement effect.

`thief_compute_path` (0x4F912) is a route consumer, not a fallback pathfinder.
It saves `thief_path_direction`, reads the selected grid nibble at the current
cell, and replaces the saved direction only when that nibble decodes to 0–7.
An unset nibble (decoded value 8) therefore continues the previous direction;
on freshly reset state that direction is zero, upward. Any caller that invents
a spawn without the scheduling/breadcrumb phase can send the visitor straight
into the top boundary even though open floor exists elsewhere.

Its corner shortcut tests the two side cells of the diagonal against
`maze_object_traversability_flags` (0x5B66E) by their link words' type bits
(0x4FA40–0x4FA78). The row side is `thief_current_pos` plus the row delta,
unmasked, so on row 31 heading down it is cell 0x400 + column, and the word read
is game RAM at 0x904000 + 2 × column: column 3 reads `frame_counter`, column 20
`shothit_dist_H`, and columns 27–31 the colour-set pointers level setup writes
at 0x44BB0–0x44BEC (0x910520 plus a floor-pattern byte from 0x405C8/0x405D8).
Their low words, at columns 28 and 30, are type 1, which is not traversable.
`tools/thief_walk.py`'s `seam` scenario reaches it, with a trail down over the
row seam. The same scenario shows that a thief cannot follow a hero *up* over
the row seam: the hero's record goes from row 1 straight to row 31, since row 0
is the low slots, so the trail on row 1 points up, and
the thief's next cell is in row 0, 0x00–0x1F. It stands on row 1 stepping for
it. Both sides do the same for the whole 2,000-frame run, and so does a whole
game: `game_run.py --pilot 1 --seam --seed 1304` leads a hero up over the seam
on level 329, and the thief waits at 0x2B, heading for 0x0B, from frame 23,939
on; `mame_replay.py --follow` shows the same on MAME, with all three agreeing
for 900 passes.

The grid is reset by display memory ownership rather than `thief_setup`.
`path_direction_grid` starts at 0x905054, the byte view of hidden alpha columns
42-63. The 22 hidden words cleared on each row by `maze_show` 0x4526A and
`maze_hide` 0x4529A cover all 44 route bytes for each of the grid's 24 rows.
Thus no pursuit or escape nibble survives a normal level handoff.

`thief_handle_tile_collision` does not merely wait behind another creature.
For object types 18–45 (ordinary monsters through generators), first contact
stores `thief_direction + 1` in `thief_collision_direction_code` and clears
the shared `thief_anim_counter` counter. The collision animation increments
that counter once per thief frame. Once it is greater than 15, the next
contact calls `shot_impact_spawn` with the selected victim as effect owner,
removes the blocking MOB, clears the collision code, and returns -1, so the
step that found it stands and the visitor walks on through the vacated cell.

Its return value decides each probed step. It returns -1, letting the step
stand, when `thief_test_move_tile` (0x4E7FC) takes the cell, after the monster
fight above, and after removing an object whose flag at 0x5B6AE is set (every
pickup, and a random wall, type 6, so the thief eats it and walks on in the same frame).
Everything else returns 0 and blocks: other walls, doors, exits, the dragon, forcefield
hubs, a transporter that is not the next
route cell, and heroes. A hero is recognized by palette nibble 0xC or more
(0x4F77C), and is only fought while the visitor is escaping.

The ordinary movement engine is anchor-based rather than cell-coarse.
`thief_move_engine` (0x4EE7A) writes each proposed H or V word, then calls
`thief_probe_axis` (0x4EE0A) with one of the generic `mob_probe_*` callbacks.
Those callbacks test the three cells ahead against the proposed live anchor.
If no candidate overlaps, the full thief/mugger speed is retained. An occupied
candidate goes through `thief_handle_tile_collision`, and only a 0 result
undoes the step (0x4EE44-0x4EE66). The undo is uneven: a blocked right or up
step gives back only the speed beyond one pixel, a blocked left or down step
gives back all of it, and either way `andi #$FF3F` then clears the position's
lowest pixel bit. The result is `thief_collision_direction_code` plus one if
any probe let its step stand or the thief reached a hero who is not
transporting; that hero's theft is tried at once. The common tail at
0x4F4A2 derives the destination MOB slot from `(H + 0x600) >> 11` and the
corresponding `V + 0x400` row arithmetic, then calls `moblist_replace` only when
that biased destination is empty.

High-bit wall candidates have an earlier special response inside each
directional arm. When the collision is a horizontal flank more than 0x200 from
the thief/mugger anchor, the engine nudges H one pixel away and calls the
opposite horizontal probe; horizontal travel has the symmetric one-pixel V
response. Frame 3876 on maze 15 captures the down arm at `(241,127)`: right
flank `0x130` blocks the full three-pixel mugger step, so 0x4F278-0x4F2C2 moves
left to X=240. Repeating the requested direction then clears the one-cell lane.
Stopping after the shared probe leaves the actor permanently compact and idle.

The public probes return the first record whose anchor overlaps the mover,
whatever it is; their callers (`thief_move_engine` and the landing scan above)
decide what it means. Flank columns always wrap within their row
(`andi.w #$3E`). The left and right probes skip the row above for a mover in a slot
under 0x40, and the row below from slot 0x3E0. The generic vertical probes keep their ROM boundary tests. `mob_probe_down`
0x40732 reads the proposed live V word for a row-31 actor and returns clear while
it is nonnegative, only returning `0x400` after the sign changes.
`mob_probe_up` 0x406B6 similarly compares the live word with `0xF080` in the
top two slot rows. These tests allow a flank response at the vertical seam; an
unconditional row check traps the frame-29864 thief at `(508,492)`.

This ordering is observable in maze 15. With a thief at native screen
coordinate `(12,304)` in slot `0x261`, moving east toward the wall marker at
`0x262`, direct ROM execution leaves H at 12. Waiting for the uncorrected sprite
origin to reach X=32 instead lets the 24-pixel actor sink to X=28 while its MOB
identity remains in the open cell.

### 9.3 Thief Timer (`thief_timer_set`, 0x4E4D8)

Calculates the delay before the next visitor from the target's score per coin and the level number: a lower score per coin or a lower level makes it longer. The wealth of §9.2 plays no part. Stored at `ram.thief_enter_time` (`0x904B9E`).

**Confidence: Verified** for the delay arithmetic at 0x4E568–0x4E620. Let
`W = (player_score >> 13) / inserted_coins` and
`D = 50 − (min(level − 6, 100) >> 1)`, so `D` falls from 50 at level 6 to 0 at
level 106. On an ordinary maze, with `W` clamped to 15, the delay is
`((20 − W) + getrandom(W + 10 + D)) × 60` frames; the final `× 60` is the
`asl.l #2` / `asl.l #4` / `sub.l` sequence at 0x4E618–0x4E61E. Treasure rooms
(`mazenum_current >= 0x68`) take the tighter branch at 0x4E5D4: `W` clamped to
5, `D = 3 − (min(level − 6, 100) >> 5)`, and the delay is
`((10 − W) + getrandom(W + 5 + D)) × 60` frames.
Thus an ordinary level with `W = 0` cannot deploy a visitor before 1,200 frames
(20 seconds), even at depths where the setup probability itself is certain.

### 9.4 Thief Scheduling (`thief_setup`, 0x4E432)

**Confidence: Verified** by disassembly at 0x4E43A–0x4E498. A level gets a
thief only when `game_mode >= 0`, `mazenum_current < 0x73`, and
`levelnum_current >= 6`; the roll is then `(level >> 3) > getrandom(8)`, so the
probability is `(level >> 3) / 8` — nothing on levels 6–7, 1/8 on levels 8–15,
2/8 on 16–23, and certain from level 64. **Contradicted and corrected:** the
maze gate is not "a normal maze". `0x73` is 115, so treasure rooms 104–114
qualify and only the two secret-room layouts, 115 and 116, are excluded.

---

## 10. Scoring, Coin & Dialog Systems

**Confidence: Verified** for callable contracts, score/coin arithmetic, dialog
record selection, and observed OS service use.

### 10.1 Coin Detection (`coincheck`, 0x42B6A)

Called every frame. Change-detection pattern: compares `ram.coin_counters` (`0x904FEC`) against cached `ram.last_coin_state` (`0x9049EA`). If they differ, it goes through all 4 player slots, and for each one spends coins through API 0x166 (0x42B96), one credit at a time, until that slot has none left (0x42CF2). With free play set (`coin_multiplier` 0, 0x42BA4) it does nothing more for the slot.

Per-player logic:
- If all players have zero health OR `game_mode` is DEMO, AND `game_mode` < 0: call `start_attract_to_game` (0x42BE2). The extra DEMO test at 0x42BD0 exists because the demo's scripted heroes do hold health.
- If player HAS health (active re-coining): add one to `player_coincount`, add health from the `0x57862` table (index `game_settings` bits 0-4), take one off the generators' spawn bonus (0x90405F) if it is above zero, set the health redraw flag, and play the slot's coin sound (0x57002)
- If player has NO health (new player joining): call `player_coindrop` (0x488CA)

**Where the coin counters come from (Verified).** `coincheck` only polls
`0x904FEC`; it never reads a coin port. Coins reach that
long only through OS `process_coins` (0x35C4, API 0x16C). Spending takes them off it
again: API 0x166, called by `coincheck` itself, subtracts the price of a credit (0x37F6)
after API 0x160 has moved any bonus coins in (0x378C, 0x379C). The sole caller of
`process_coins` in the whole OS ROM is
`process_sound` (0x41FA, API 0x15A) at 0x4216. The **coin switches are wired
to the sound board**, and the game learns about them as the reply to a sound
command:

1. The tail of `game_vblank` calls API 0x15A at 0x40496, using the 16-bit
   absolute form `4EB8 015A` (which is why 32-bit `jsr.l` scans miss it).
2. `process_sound` submits command **0x03** through the shared
   `send_sound_command` body at 0x4198 with a one-byte reply directed at its
   status block base 0x904F8E.
3. The sound CPU's write of its response latch raises IRQ6. The game's hook at
   0x4001E is `jmp 0x17E`, tail-entering OS `sound_receive_irq_body` (0x427A),
   which stores the byte at the installed destination.
4. Next frame, `process_sound` compares the new byte at 0x904F8E against the
   saved previous byte at 0x904F8F and calls
   `process_coins(current, previous)` on any difference. Each byte packs four
   two-bit per-channel coin counters; `process_coins` computes
   `(current + 4 - previous) & 3` per channel and rejects deltas above one.
   **Contradicted and corrected:** the operand order was formerly given as
   `previous + 4 - current`, which inverts the sense of the delta.

`refs/soundcmds.csv` labels command 0x03 "Stop playing? (used during idle)".
That entry is a guess in the supplied labels; the OS uses it as a status and
coin poll.

### 10.2 Floating Score Display (`playfield_showscore`, 0x49498)

**Confidence: Verified.**
`playfield_showscore(uint16 source_mob_slot, uint16 popup_type_index) -> void`
scans `ram.score_display_timer` (`0x90493A`, 4 slots) for a free slot. It
copies the source MOB position, selects a picture from the 15-longword table
at 0x579F2, offsets the popup by type, and sets its timer to 60. `main_score_update` runs later in the same pass and takes one off at
once, so a popup from a shot, a pickup or a potion stays up for 59 frames. Only a transporter
landing, which happens inside `main_score_update`, can raise one in a channel already aged
in that pass, and that popup lasts 60 (section 25). If all
four popup channels are occupied it returns without replacing one.
The adaptive food path calls it with the parallel byte table at 0x5B774; the
special score-bag path derives the popup index from the value at 0x904B56, and
what it shows is often not what it pays (§4.6).

### 10.3 High Score Check (`highscore_check`, 0x49D0E)

**Confidence: Verified.**
`highscore_check(uint16 player_index) -> void` calls OS `rank_high_score`
(0x1C6) with the player's character class and 24-bit **score-per-coin** value
from `0x904B1A`, not the raw score and not OS 0x1AE. The result always goes into
`ram.player_highscore_rank` (`0x904A4A`): 0-9, 10 for no place, or -1 for a value over
24 bits. If it is 0-9, the routine sets `ram.player_status = 0x04` (name entry mode).

It also initializes `player_state_timer` (`0x904A26[player]`): a qualifying score gets 0x0A8C (2700 frames, 45 seconds) for initials entry, while a non-qualifying score gets 0x0258 (600 frames, 10 seconds) for the GAME OVER display. `player_death_sequence` and the per-player loop decrement this timer. This is the death-state reuse of the live player's low-health warning counter. For a hero with no record, the per-player loop counts it down (0x4ACA2-0x4ACB6), and when it goes negative in normal play it redraws that hero's panel (0x4ACC2), which is how GAME OVER gives way to INSERT COIN.

### 10.4 First-Encounter Dialogs (`dialog_first_encounter`, 0x4C440)

**Confidence: Verified.** The checked contract is
`dialog_first_encounter(player_index, encounter_mask, [numeric_value])`.
The third word is consumed only by the numeric-message record; ordinary
callers deliberately pass only player and mask. The function returns 1 in
`D0.l` when the selected dialog has a speech entry and 0 otherwise, including
already-seen/no-record paths. It uses `ram.dialog_first_encounter_flags`
(`0x9049E4`) as a 32-bit bitmask, chooses message records through the pointer
tables at 0x5A200/0x5A300, and plays sound 0x1C when it displays the box.

With Reduce Text bit 0x0400 clear, or with negative `game_mode`, the routine
uses full bank 0x5A200. With the bit set and `game_mode >= 0`, the signed
`tst.w`/`bge` at 0x4C4E0-0x4C4F4 selects short bank 0x5A300. Only short record
zero is non-null. Every other normal-play encounter therefore sets its seen
flag and returns before speech lookup, alpha writes, sound 0x1C, or
`dialog_timer`; record zero displays its short text for 120 frames. Negative
DEMO/attract modes retain the full records (also with the 120-frame timer).

The box is as wide as its first line (`string_length`, 0x4C558) and three rows
tall plus one per further line (0x4C550). `dialog_position_box` (0x4CB50) places
it near the player, or near a transporting player's destination cell while
`player_tport_phase` is not negative (0x4CB7E-0x4CBBA). Every row, including the
blank rows above and below the text, is drawn starting at the box column, with
no margin. Drawing starts `ptr_dialog_pos` (0x904A96) at the box's first cell
(0x4C59E) and moves the row word on one after each line but the closing blank
row (0x4C5D8), so the row word ends on the box's bottom row.
`main_msgbox_countdown` (0x4CCBC) erases exactly that width and height through
`ptr_dialog_pos` when the timer runs out, and touches nothing else: the message
buffer and the box's size and position words keep their values.
`dialog_clear_message` (0x4C70A) only fills the buffer with spaces. In the
numeric record, the two-digit field is drawn over the line in the unshifted
player palette (0x4C63C-0x4C67A).

### 10.5 Continue Prompt (`show_continue_prompt`, 0x44C7E)

**Confidence: Verified.** This is the routine that conditionally draws the
continue prompt: four lines of text between two blank ones. It first requires `level_players_active == 0`, a
level other than 1, an enabled display timer, and every player status to be
either zero or character-select (`0x10`). It does not decrement
`level_players_active`; the former `update_maze_player_count` description was
**Contradicted**.

Text is drawn through the fixed OS `draw_string` service in `A2=0x25A`:
```
PRESS START
WITHIN    SECONDS
TO CONTINUE GAME
AT THIS LEVEL
```

Sound 0x00 (stop all) goes out first (0x44D06), sound 0x3B ("Gauntlet II Theme Song") plays when the lines are up, and
`title_intro_state` is set to 1. The shared attract/display timer `0x904B7C`
must not contain its disabled sentinel (`0xFFFF`).

The four spaces in `WITHIN    SECONDS` are a live field, not final text.
`main_attract` decrements `attract_timer` at 0x445D4-0x445DA and, on each full
second in this NORMAL/no-player state, writes `attract_timer / 60` through OS
small decimal 0x260 at alpha column 13, row 14, width 2 (0x44984-0x449B6).
Leaving that separate writer out produces a permanently blank countdown.

`show_level_end_bonus_screen` (0x4D476) is a separate no-argument routine.
It clears the alpha display and renders the end-of-level treasure calculation
using the strings at 0x5AB1A–0x5AB63: ordinary treasure rooms award the
displayed `100 × players × coins × treasures` result, while the secret-room
path can award `5,000 × coins`. It removes departing player sprites, gives
a secret-room entrant the stored keys, potions and supershots back, sets `game_mode` 1, and
loads the saved next maze/level. After a treasure room it runs `secret_check` (0x4D8DC).
After a secret room it does not, and only clears `secret_need_hint` (0x4D8CA-0x4D8D4).

The reachable countdown transition produces only the post-room tally. At an
ordinary level end, a value of one is decremented to zero and the transition
continues without calling the tally; `show_level_start_screen` then sees zero
and interleaves the room immediately. When the last hero leaves a treasure
room, the `mazenum_current >= 104` branch at 0x4A756 calls the tally for the collected
treasure. When time runs out, `main_treasure_timer` calls it directly (0x4D466). The ROM also contains an already-zero ordinary-state
branch from 0x4A77A to 0x4A78C, but normal setup cannot begin an ordinary level
in that state. Direct-start/resumed hosts must not turn that unreachable residue
into a visible pre-room screen.

For an ordinary transition, `main_start_game` decrements
`global_delay_timer` at 0x4817C outside the dialog-gated gameplay band. At
zero it resumes the level and calls `maze_show` (0x4526A), which clears alpha
columns 0–28 and 42–63 on every row while preserving the opaque status-panel
columns 29–41. Omitting that teardown leaves the level splash covering live play.
The ordinary `LEVEL:` descriptor starts at alpha column 4; its colon uses the
OS large font's one-cell quad `(0x6D, 0x6D, 0, 0)`, leaving column 15 blank
before `display_large_decimal_value` begins its three-character field at 16.

The same state machine owns the level audio transaction. Initial setup sends
0x39 before `show_level_start_screen`, whose curtain setup sends mixer preset
0xD7; ordinary mazes below 104 then start command 0x42. A secret-room delay
crossing 0x014A starts theme 0x3B. When placement completes, treasure rooms
104-114 select music 0x40/0x3F/0x3E/0x3D for one through four active players
and one of the early phrases at 0x57962. Ordinary levels six and later have the
ROM's `getrandom(16) > 13` chance to select one phrase from 0x5796E.

`secret_check_winner` (0x4D1A4) supplies the secret-room award predicate. It
checks the active challenge code and the entrant's progress (and scans the
playfield for challenge 0x53), returning -1 when the 5,000-per-coin bonus is
earned and 0 otherwise. It never checks that there is a winner: the progress byte
is read from 0x904872 indexed by the signed `secret_player` byte (so -1 reads the
low byte of `secret_prev_maze`), every comparison is signed, and the challenges
with no progress condition (0x54, 0x55, 0x57-0x59) pass whoever holds the byte.

### 10.6 Secret Room (verified by disassembly)

Secret-room availability is paced by a pair of level counters:

- `secret_possible_counter` (0x904878) counts down by one when the last hero leaves a maze through an exit, treasure rooms included (its only decrement, 0x4A748-0x4A750, comes before the maze test at 0x4A756). A treasure room that runs out of time, or a level whose last remaining hero dies, does not count; both it and `secret_possible_start` (0x90487A) initialize to 20 at game init (0x43312). When the countdown reaches 0, `maze_new_level_setup` may activate a secret room by loading the maze's secret-room config byte into `0x904065` (the ordinary 0x01–0x11 trick ID; see §3.17 in `05_data_reference.md`).
- `secret_check` (0x486FE) runs at level transitions (from `main_start_game` at 0x480EC, when an ordinary level's last hero is gone and `0x904A4E` is still zero, before the next start screen loads it, and from the `show_level_end_bonus_screen` epilogue at 0x4D8DC after a treasure room). If a secret room was active (`0x904065` ≠ 0): when a valid player (0–3) is in `0x904063`, it records the maze number into `secret_prev_maze` (0x904870) and adds 15 to the start value (clamped at 40) — secret rooms become rarer after a win; when nobody entered, it subtracts 2 (floor 4) — they come sooner. Either way the countdown reloads from the start value.
- `secret_getname` (0x54EC6) handles the winner: with EEPROM settings bit 13 set it opens the name-entry screen (buffer 0x904AA4 = 'A' + spaces, `player_status` = 0x20, "ENTER YOUR" / "'LAST-NAME FIRST-NAME'" prompts); otherwise `player_status` = 2, `secret_player` = -1, and the between-level delay becomes 0x385 (901 frames, 15 seconds) in place of the tally's 300.
- Secret-room entry stores inventory through reused bytes, not a private
  structure: keys replace `monster_spawn_probability_bonus` at 0x90405F,
  potions replace player 0's key byte at 0x90405A, and supershots use 0x905F6D.
  The entrant's indexed inventory is then cleared and
  `update_monster_spawn_bonus_from_score_per_coin` immediately adds into
  0x90405F. Payout reads those same bytes after adding restored keys first,
  without calling `player_inv_update` (0x4D86E-0x4D8A0). The old counts do not stay up:
  on the exit path `setup_infopanel` rebuilds the winner's panel in the same pass (0x4A792,
  0x4ACC2), with `ON LEVEL:` over the inventory row, and it runs for every panel again at the
  next start screen (0x44F3E) and the next entry (0x48278). When time runs out instead, the
  old row stays until that start screen.
  This produces a shipped winner-zero quirk: its potion scratch is cleared with
  its keys, and the subsequently restored key total becomes the potion addend.
- `secret_name_entry_update` (0x54FE8), selected only by status 0x20, edits
  that winner's name using `ram.secret_player`, calls the live character-step
  and small-character draw helpers at 0x55440/0x554B6, and invokes
  `secret_code_build` when entry completes. `secret_getname` initializes the
  byte repeat delay to 0xA0, so nothing steps before the screen's 160th frame. The
  delay runs down whether or not a direction is held. After that an idle stick reloads it to 13,
  and a held one steps every 12 frames, down to 8 as the velocity grows.
  The velocity word is updated in unsigned arithmetic (0x5502A-0x55078), and the
  two directions are not mirror images. Up or right adds one, up to 0xA0, so the only
  negative value the other direction leaves, -1, goes to 0. Down or left zeroes any
  nonzero velocity (`tst` then `bhi`) and otherwise stores -1, so it alternates
  0 and -1 and never speeds up: stepping backwards stays at the slowest repeat.
  The editor redraws only what changes, through `name_entry_draw_char` (0x554B6):
  a stepped character at the cursor in `0xB000 + player<<10`, and on a commit the
  committed cell in the player's text palette (0x57350) and then the new cursor
  cell. That routine shows a space as glyph 0 only in the 0xD000-0xDC00 palettes,
  so the cursor's space shows the raw 0x20 glyph, and a backspace as glyph 0x3B.
  On completion the cursor cell becomes a space, the name row and the row two
  below are blanked in palette 0x8000, and `secret_code_build` writes the code
  over the name in the same buffer.
  Fire or Magic commits the current character. No press counts for the first two seconds
  (0x5518E). Each non-backspace commit advances the cursor and reloads the timer
  (0x904A4E, loaded with 0x0A8D) to 0x0385. Reaching byte 29 completes immediately. When
  the timer drops below five, the character at the cursor becomes a space and entry completes.
  The screen has no completion instruction or control legend, but the seconds left do show:
  `main_start_game` draws `0x904A4E / 60` in large digits at column 34, row 2, under the
  panel's `TIME:` (0x48198-0x481D8), from 45.
- After name entry, `secret_code_build` (0x54BE0) replaces the same buffer with a six-symbol `XXX-XXX` code. It CRC-CCITT-hashes the entered name while ignoring spaces, derives three symbols from that hash, derives three more from the packed previous-maze/trick/challenge state, and interleaves the groups through the 32-character alphabet at 0x54CA6. Atari can therefore verify positions 0/2/5 from the submitted name and decode the other three positions without asking the player for those state fields. The 256-word CRC table occupies exactly 0x54CC6–0x54EC5.
- Before that result is displayed, 0x5528A-0x552DA writes 29 opaque blank
  small glyphs across the winner's editor row. The result page replaces the
  name-entry page; it does not intentionally retain a prefix or trailing text.
- The seven result characters use game helper `name_entry_draw_large_char`
  0x4A44A rather than generic OS large ASCII text. Its hyphen arm writes raw
  glyphs `0x7C/0xFE/0xFC/0x7E`; the OS ASCII map would turn `'-'` into the
  zero-shaped index-0 quad.
- After a player earns the secret challenge, `show_level_start_screen` (0x44DB4) saves the maze trick in `0x904064`, replaces `0x904065` with a random task code 0x50–0x5D, selects a time limit from tables at 0x57360/0x5737C, and displays the optional task qualifier from the 14-record table at 0x573D4. It initializes the secret maze number to 115, compares the task against 0x57, and increments the maze number for tasks 0x57–0x5D before calling `maze_select_bank_special`; tasks 0x50–0x56 therefore use maze 115 and tasks 0x57–0x5D use maze 116. Code 0x5A is valid: its qualifier is “AFTER REMOVING ALL TREASURE,” and a supershot hit on ordinary treasure increments the player's progress.
- Neither stored secret maze contains an exit. During `maze_new_level_setup`, 0x43C20–0x43D10 selects one generator type from the 14-word table at 0x57056, indexed by challenge code minus 0x50. The scan converts every matching type-0x28–0x2D generator into an exit and removes the other generators in that range. It also replaces monster types 0x13–0x18 (grunt to Death) with hidden potions whose pictures are `0xA728 + 4 * (type - 0x13)`. The generated exit is therefore part of challenge setup, not compressed maze data or a renderer overlay.
- The ordinary exit/transporter scan occurs before that secret transformation. Generated challenge exits are live collision/playfield markers but are not entered into the cleared ordinary exit-position table; no moving/choose-one logic applies to them.
- The same routine's 0x44F7E–0x450F8 display arm writes the complete 600-frame invitation into alpha RAM: `SECRET ROOM`, the winner's color and character, `YOU HAVE PERFORMED` / `A SECRET TRICK`, the small and large countdowns, and the optional qualifier descriptor. This is game-side video state, not renderer-composed text.
- The winner labels are OS large text, not ordinary alpha strings. At 0x44FB8/0x44FE4 the routine follows pointers to fixed-width ROM records (`" RED  "`, `" BLUE "`, `"YELLOW"`, `"GREEN "` and `"WARRIOR "`, `"VALKYRIE"`, `" WIZARD "`, `"  ELF   "`), then calls API 0x26C at columns 0 and 13 on row 7. Their leading/trailing spaces are positioning data: the large space glyph advances two alpha cells, so stripping the padding or using the small-font writer moves `RED` to the physical left edge. A direct MAME 0.289 call to 0x44DB4 confirms that the arcade intentionally presents the color and class as two widely separated fields; `RED` and `ELF` are not a single adjacent phrase.
- `secret_need_hint` (0x90486E) is a separate discovery latch, set when a secret wall opens (0x4B6AC) or the dragon drops its hidden reward (0x54410). `level_splash` consumes it at 0x4C04E–0x4C108: it writes `TO ENTER SECRET ROOM:`, then uses the selected upcoming maze header's objective when that byte is nonzero, the availability counter is zero and the level-12 gate for trick 9 passes; otherwise it chooses one of the 17 hint strings randomly. The latch is cleared after the alpha writes.
- Trick progress/violations are recorded per player in `secret_tricks_flags` (0x904872). Ordinary-maze hooks in `resolve_shot_hit` include trick 5 (shoot food), trick 9 (get hit), and trick 17 (hurt another player); the same array is reused for challenge codes 0x50–0x5D. Tricks 1–4 and 10 are different: their successful movement paths write `secret_player` directly—transport beside Acid/Death (0x50C30), transport into an exit (0x50916), corner transport through a secret wall (0x507B8), or push a movable wall into an exit (0x42846–0x42A1A)—without incrementing the progress bytes. For tricks 1 and 2 the ROM tests the object in the landing cell itself (0x508FA–0x50912) and then, once the hero has landed, whatever live creature the hero overlaps there (`scan_move_path_interactions`, called at 0x50A1E–0x50A66 and testing at 0x50C30–0x50C52; §7.2 gives its narrow reach). Either stores that player in `secret_player`, and no progress byte is consulted. The complete list of conditions is `05_data_reference.md` §3.17.
- The seventeen pointers at 0x597D8, to twelve strings, are hints, not unique specifications: tricks 1–4 all say `TRY TRANSPORTABILITY`, 5–6 both say `WATCH WHAT YOU SHOOT`, and 12/14 both say `DON'T BE GREEDY`. Their consumers distinguish them. In particular, trick 1 requires landing on or touching object type 0x19 (Acid), not a Demon; trick 4 is corner transport through a secret wall; tricks 5/6 require two food/secret-wall shots; and tricks 12/13/14 forbid keys-or-potions, food, and treasure respectively.
- Two English names are looser than their predicates. Trick 9 (hint `DON'T GET HIT`) accepts when `secret_tricks_flags[player] & 3 == 0` at 0x52BF0–0x52BFC. Each hit by dragon fire increments the victim's byte at 0x4B2A2 (only the dragon's two rows of `monstshot_damage_tbl` reach it), and the killing shot writes 2 to the *shooter's* byte at 0x54420–0x54444 unless that byte is exactly 1, which it leaves. A survivor's byte starts the level at 0 (0x48280). So a hero passes by never being hit and not killing the dragon (0), or by being hit exactly four times (4) and not killing it; being hit one to three times fails, and killing the dragon fails (the byte is set to 2, or stays 1), but only for the killer, so another hero can still qualify. There is one way back: the death removes no shot already in flight, and each that then hits the killer still adds one, so two more after a 2, or three more after a 1, bring the byte to 4 and pass. **Verified** by running 0x54112 and then 0x4AF50 twice on the ROM. A hero who joined during the level starts at 0xFF (0x48EDC) and passes only when hit once (or five times) without killing it. `maze_new_level_setup` cancels trick 9 below level 12 (0x43944–0x43958). Consequently “kill the dragon without getting hit” is not an accurate specification of the shipped code; the book's appendix of bugs tabulates the outcomes. Trick 17 writes 1 as soon as a player shot resolves any player at 0x4B046–0x4B052, before the damage/stun gates and before the later shooter/victim comparison; a harmless hit, including a reflected self-hit, still fails it.
- `secret_check_winner` 0x4D1A4 gates the secret-room reward independently of finding the exit. Codes 0x50/0x51/0x5D require exact counts of six treasures/potions, 0x52/0x5B require three secret walls, 0x53 requires no remaining monster or generator, 0x56 requires the five-pad bitmask 0x3E, 0x5A requires all nineteen treasure removals, and 0x5C requires at least one IT event. Codes 0x54/0x55/0x57/0x58/0x59 have no extra progress predicate. The payout at 0x4D720 additionally requires the entrant to have reached exit status 2 or 8; only then does it award 5,000 points per coin and call `secret_getname`. The contest code editor opens only when game-settings bit 13 is enabled.
- Availability is sampled, not continuously consulted. `maze_new_level_setup` 0x43930–0x43958 tests `secret_possible_counter` and copies the current maze-header byte into `secret_trick_id` once; changing only the counter after setup cannot arm the maze already in progress. At exit, `player_exit_sequence` 0x52B40 checks the live task and may write `secret_player` before status becomes 8. After the dissolve changes that player to status 2, `show_level_start_screen` 0x44DD6–0x44E00 requires exactly that valid player/status pair before substituting maze 115/116.
- The common player-start tail at 0x48294–0x482B2 then cancels header trick
  0x0F, 0x10, or 0x11 when `level_players_active == 1`. Maze 53's header is
  0x11 (“Don't Hurt Friends”), so level 119 / maze 53 correctly has no live
  objective in solo play even when the pacing counter reaches zero.

---

## 11. Sound System

### 11.1 Sound Queue (`sound_play`, 0x4AD76)

Enqueues an 8-bit sound ID into a circular ring buffer (8 slots at `0x90404B`). Write head at `0x904053`, read head at `0x904054`. Drops silently if queue is full.

**Confidence: Verified.** `sound_play(uint8 sound_id) -> void`. When
`sound_holdoff` is zero it first calls OS `try_send_sound_command` (0x242):
an immediately accepted command is not queued; a busy result falls back to
the ring. While sound-board recovery is active it skips the immediate attempt
and queues directly.

### 11.2 Sound Dispatch (`main_update_sound`, 0x4AE20)

Called every frame. It skips work entirely when `frame_overflow` (0x904916) or
the recovery holdoff at 0x9049EE is nonzero. Otherwise it makes **at most
eight attempts**, exiting when the ring is empty or the attempt count reaches
eight. Each accepted byte is replaced with 0xFF and the read head advances
modulo eight; a short register delay loop separates commands.

**Contradicted and corrected:** a busy result from OS
`try_send_sound_command` (0x242) does not end the drain. At 0x4AE6E the
failure branch targets the delay at 0x4AE8E and falls through to
`addq.w #1,d2` / `bra 0x4AE40`, so the read head is left alone and the same
byte is offered again on the next attempt. A busy latch therefore costs one of
the eight attempts rather than the rest of the frame's drain.

The physical ring has eight byte slots but reserves one state to distinguish
full from empty, so usable capacity is seven. A full ring drops the new byte
without moving either index. `sound_queue_reset` fills all eight slots with
0xFF and zeroes both indices.

### 11.3 Sound Responses and Recovery (`sound_response`, 0x42D0A)

Called every frame. It polls OS 0x178; no response is reported as 0xFFFF.

**Contradicted and corrected: 0x9049EE is a sound-board recovery holdoff, not
a speech-in-progress counter.** The only site that stores a nonzero value into
it is 0x42DD6 inside `sound_system_reset`, which loads 0xB4 (180 frames). A
byte-level scan of `row76.bin` for the 32-bit address finds references only at
0x42D12 (the `lea` in this routine), 0x42DD6, 0x4AD7C (`sound_play`) and
0x4AE34 (`main_update_sound`); nothing in the speech path touches it. The
0xFF test at 0x42D30 is therefore the post-reset acknowledgement from a sound
CPU that has finished booting, not a speech-completion signal. The
`sound_holdoff` name records that recovery role.

Response handling:
- A byte arrives while the holdoff is nonzero: 0xFF clears the holdoff (the
  board is back) and the routine goes on into the idle handling below
  (0x42D36–0x42D40), so the acknowledged frame still tests the fault bits and
  counts the idle timer down; any other value invokes `sound_system_reset`.
- A byte arrives while the holdoff is zero: unexpected traffic, so
  `sound_system_reset`.

Idle handling, when no byte arrived or the board acknowledged its reset:
- Nonzero low three bits in `sound_queue_state` (0x9049F0) force a reset. This
  word receives the one-byte reply to the status query below, so those bits
  are the sound board's own error report.
- Otherwise, if the holdoff is nonzero it is decremented, and reaching zero
  without the 0xFF acknowledgement triggers another reset.
- Otherwise the idle timer (0x9049F2) is decremented, and on going negative
  the routine clears `sound_queue_state` and sends status command 0x07 through
  OS 0x172 with a one-byte reply directed at 0x9049F1. A successful send
  reloads the timer to 0xF0 (240 frames) and clears retry count 0x9049F4. A
  failed send clears the timer so the next frame retries immediately and
  increments the retry count; above 0xB4 (180) it performs a full reset.

Targeted MAME tracing through the 6502 NMI dispatcher identifies command 0x07
more precisely: it replies with an eight-bit sound-board fault bitmap, then
sets foreground-loop and IRQ liveness sentinels that normal execution must
clear before the next diagnostic poll. The OS sound test decodes bits 0–7 as
speech, music, interrupt, two RAM, and three ROM failures. Command 0x06 is the
companion command-count query; it replies 0xDB, the exclusive upper bound for
the 219 command IDs 0x00–0xDA. Command 0x00 follows the ordinary queue path but
dispatches to a full engine reinitialization that clears the queue, voice
links, and all 30 active voice records—its operative result is stop-all.

`sound_system_reset` (0x42DC8) calls OS 0x254 with (0, 0), sets the 180-frame
holdoff, clears `sound_queue_state` and the retry count, and resets the ring.

### 11.4 Speech (`sound_speech_play`, 0x4AD4E)

**Confidence: Verified.** `sound_speech_play(uint8 sound_id) -> void` calls
`sound_play` only when bit 11 of `game_settings` (`0x904A24`) is clear. Used
for speech samples that should be silenced by the "Disable Speech" setting.

### 11.5 Sound IDs Used by the Main Loop

**Confidence: Verified** for command values and ROM call sites. Human-readable
descriptions inherit the supplied `generated/soundcmds.csv` labels.

| ID | Sound |
|----|-------|
| 0x01 | Silence |
| 0x02 | "Noisy": lifts the mute that 0x01 set. Sent once, when a game starts from attract (0x442A0) |
| 0x09–0x0C | Player join sounds (by character) |
| 0x0D | Food pickup |
| 0x0E–0x11 | Level exit sounds |
| 0x13 | Key pickup |
| 0x18–0x1B | Heartbeat (low health, by player index) |
| 0x1C | Message appears on screen |
| 0x1D | Potion use |
| 0x20 | Death Touches Player (start loop) |
| 0x21 | Death Silencer (stop loop) |
| 0x26 | Treasure pickup |
| 0x27 | Trap/walls turn to exits |
| 0x28 | Teleport |
| 0x29 | Thief arrival warning |
| 0x2B | Cyclic Walls |
| 0x2D | Mugger arrival warning |
| 0x2E | Player Touches Force Field (start loop) |
| 0x2F | Force Field Silencer (stop loop) |
| 0x31 | Exit moving |
| 0x35 | IT sound |
| 0x3B | Gauntlet II Theme Song (secret room theme) |
| 0x3C | Music fade-out |
| 0x44 | No potion |
| 0x62–0x65 | Thief's laugh and taunt, a high-pitched pair and a low-pitched pair (§9.1) |
| 0xBD–0xCC | Character announcement speech ("RED WARRIOR" through "GREEN ELF") |

**Contradicted and corrected:** 0x29 and 0x2D were previously labelled
"Super-thief spawn" and "Normal thief spawn". They share a single call site at
0x4DFC0–0x4DFD8 in `main_start_thief`, which does
`btst.b #7, 0x904BA1` on `thief_mode` and pushes 0x2D when the bit is set and
0x29 when it is clear. §9 and `thief_timer_set` establish that bit as the
mugger-variant selector, so the supplied `refs/soundcmds.csv` labels ("Thief
Warning" and "Mugger Warning") are the ones the code supports.

The table is not complete. **0x12** ("Doors Open") is pushed at 0x47FF4 when
`open_timed_doors` has removed at least one door of either kind (types 0x0D and 0x0E) from
the 0x400 slots, and at 0x51DDE and 0x51E2A when a key opens one. **0x2A** ("Treasure Chest
Opens") is pushed at 0x52644. Other literal pushes of effect and control commands are 0x00, 0x1E,
0x1F, 0x2C, 0x30, 0x36-0x3A, 0x41-0x43, 0x49, 0xD5 and 0xD7.

### 11.6 Static host playback boundary

`gauntpy` preserves the complete game-side transaction through the accepted
command byte. `sound_play` and `main_update_sound` append each byte accepted by
the modeled latch to `GameState.sound_log`; the pygame harness consumes only
new entries from that stream. It does not rewrite a producer, bypass the
main-CPU ring, or report playback completion into game RAM.

Static playback is an opt-in host policy. `gauntpy-play --sound` constructs the
WAV consumer; the default muted runner still produces the same latch traffic,
queue state, and `sound_log` bytes and does not inspect the local recording
directory. The accelerated `--uncapped` host mode also forces playback off
because recorded audio is wall-time media, while modeled command production
continues once per game frame.

The host does not emulate the 6502 or synthesize YM2151, POKEY, or TMS5220
output. It maps accepted bytes to local `0xNN_*.wav` recordings while preserving
the sound-ROM command semantics needed at that boundary:

- Type-5 commands 0x21, 0x2F, and 0x39 stop active recordings for target
  type-7 commands 0x20, 0x2E, and 0x37.
- Type-9 command 0x3C fades target command 0x3B. Type-10 command 0x41 fades
  the status-2 treasure-music family 0x3D-0x40.
- Type-11 speech uses one current phrase and seven usable pending entries. A
  full ring rejects every arrival; otherwise lower priority is rejected, equal
  priority appends, and higher priority flushes pending phrases without
  interrupting the current phrase.
- Filter commands 0x01/0x02 and mixer commands 0xD6-0xD9 change host playback
  levels but never alter the accepted game-side stream.
- Accepted type-7 commands are not independent sounds. Allocation is per
  physical channel and priority across all 62 configured commands. Equal
  priority replaces the old member; higher priority suppresses lower members,
  which continue to advance and can resume. Command 0x37 uses priority 8 on YM
  channel 8, while 0x38 uses priority 9 there, so the end cue at
  `monster_slowmo_timer == 0x1E` suppresses the loop before command 0x39 removes
  its target at zero.
- Treasure music 0x3D–0x40 owns priority-2 members on channels 4–11. Slow-motion
  0x37 adds a priority-8 member only on channel 8, so it suppresses one stem but
  leaves the music logically audible. Shooting poison food emits only 0x37.
  Shooting poison potion emits 0x37 and then potion-break 0x1D; 0x1D has
  priority 2 on all channels 4–11 and equal-priority insertion removes every
  treasure member. The resulting music stop is original sound-ROM behavior,
  and the later 0x39 can stop 0x37 but cannot recreate the removed music.
  Drinking any inventory potion also sends 0x1D directly at
  `main_handle_potions` 0x470A8, so it removes treasure music immediately even
  though no slow-motion command is involved.
- The pool contains 30 logical members, not 30 whole commands. Multipart chains
  are admitted in record order. At capacity, allocation examines only the
  requested physical channel and may reclaim its lowest-priority member when
  the incoming priority is at least as high; rejection keeps already inserted
  prefix records and abandons the remaining suffix. Type-9/10 fades mark their
  logical members and ramp them in place, so they retain priority ownership
  until the fade completes.

This is a representation boundary, not evidence for sound-ROM synthesis or
waveform timing. The command types, targets, priorities, and queue behavior are
verified in the companion sound-ROM project's `docs/04_subsystems.md`,
`docs/08_command_reference.md`, and generated command/control catalogs.

---

## 12. Exit System

**Confidence: Verified** for lookup/index semantics, movement, animation, and
level-transition contracts.

### 12.1 Player Exit Sequence (`player_exit_sequence`, 0x52B40)

The checked call contract is
`player_exit_sequence(player_index, exit_mob_slot, exit_type) -> void`.

It runs once, when a hero leaves, in this order:
1. Settle the level's secret trick for this hero (0x52B54–0x52C46), and call `thief_exit` if he is the
   thief's victim (0x52C50)
2. Set the player's status to 8, exiting (0x52C60)
3. Build the exit animation in MOB slot 0x15 + player, link it with `exit_create_player_anim` (0x5DF80),
   and remove the hero's own record (0x52C6C–0x52DA0)
4. Choose the next level, except in a treasure room: `level_next` is one more than this level, or 6 for
   EXITTO6, and `maze_checknum` (0x52ECA) settles the maze number (0x52DB2–0x52E50)
5. Play the exit sound (0x0E–0x11 by player, 0x52EA4), and clear ExitMoves (0x52EB4), so the exit stops
   moving

It does not change the level. `main_start_game` loads `level_next` later (0x480F2), once no hero is
active and the impact effects have ended (0x48026–0x480B2).

The tile-interaction caller has a separate fake-exit arm at
0x513DA-0x51424. H-position bit 4 selects it; the ROM displays first-encounter
record 30 and calls only `moblist_remove_and_clear` at 0x51404. It does not call
`pf_replace` or another descriptor writer, so the collision marker disappears
but the exit-shaped playfield cell remains visible.

### 12.2 Moving Exit (`main_exit_move`, 0x5287C)

When the maze has the ExitMoves flag, the routine walks the exit slots collected
during setup, using the stride table at 0x5B7FC; it does **not** call the random
pickup placer. The old and new cells run complementary eight-step descriptor
animations, then the selected exit rests for 0x12C frames. Plays sound 0x31.
At relocation, 0x52984-0x529D0 writes a new 0x8001 marker and derives its H/V
words from the destination slot before clearing the old marker. This is not a
record move: preserving the old H/V words would anchor a later player-exit
animation at the vacated cell.

Something already in the destination cell is dealt with first (0x52918-0x5297E). A hero, recognized
by palette nibble 0xC or more, leaves through the exit (`player_exit_sequence`, 0x52958). The thief
or mugger is removed through `thief_remove_and_drop_loot(-1, 0)`, so no one earns its bounty, and
the loot it recreates in that cell is overwritten at once by the new exit marker. Anything else is
removed with `moblist_remove_and_clear` (0x5296E). Only a nonzero picture counts as something in
the cell (0x52918).

The marker's link word is stored whole, as 0x4000 (0x529DE), and its state word is left alone. That is
harmless for a cell out of the chain. But the loot has just been linked into it, so the store cuts
the chain there: the records after it, which are those lower in the maze, are reached only from the
band heads below. The next record is the thief's dissolve effect, which still names the exit as its
predecessor, so the chain is joined again when the effect is removed, 29 frames later. Running 0x5287C
and then 0x4715E under Unicorn shows both (gauntpy S-289); no MAME capture covers it.

The order is: the occupant (0x52918-0x5297E), the new marker's words (0x52984-0x529DE), its exit
descriptor (0x529F6), the old marker's words zeroed (0x529FC-0x52A32), the first stage of its closing
animation (0x52A46), and only then sound 0x31 (0x52A4C). The old cell gets its floor when the
animation ends, 32 frames later (0x52AA4). A hero on the new cell therefore sounds its exit
(0x0E-0x11) before the exit's move is heard (seed 11655 of `game_run.py --pilot 2 --coins 2 --rich`).

Ordinary EXIT rests as descriptor `(0x039E, 0x039F, 0x0006, 0x0006)` at
0x5C8A0. EXITTO6 is visibly distinct:
`(0x039E, 0x039F, 0x03A0, 0x03A1)` at 0x5C8A8.

### 12.3 Exit Position Table

The exit position table (`ram.exit_pos_table`) begins at `0x910740`, immediately
after the 32-word transporter table at 0x910700. It is populated during level
setup by scanning `mob_link` slots 0x20-0x3FF for object type 0x10, up to 32 of them. EXITTO6 is not
recorded. `exit_get_id(packed_exit_pos)` returns a
zero-based index into this table; a miss returns `level_exit_count`.

---

## 13. Tile Rendering Pipeline

**Confidence: Verified** for the live wrapper/core chain, descriptor formats,
and neighbor updates; the explicitly named legacy entry remains **Strong
inference**.

A logical maze-tile change selects and writes one 2×2 playfield descriptor,
then redraws the cells around it whose graphics depend on it: doors, walls,
and the floors that carry a wall's shadow.

```mermaid
flowchart TD
    change["Logical tile change<br/>pf_replace or mob_place_tile"] --> refresh["refresh_tile_visual<br/>(0x5F5A0)"]
    refresh --> select["Choose by type:<br/>floor: pf_floor_draw_xy (0x5E888)<br/>wall: pf_wall_draw (0x5EAB8)<br/>exit, transporter, forcefield hub:<br/>pf_stamp_update_regs (0x5E542)"]
    select --> write["Write the cell's descriptor"]

    subgraph block["One 8-byte descriptor → four playfield words"]
        direction LR
        tl["word 0<br/>+0x000<br/>top-left"] --> tr["word 1<br/>+0x080<br/>top-right"] --> bl["word 2<br/>+0x002<br/>bottom-left"] --> br["word 3<br/>+0x082<br/>bottom-right"]
    end
    write --> tl

    refresh --> doors["Doors beside the cell<br/>pf_door_update_surrounding_xy (0x5F7F0)"]
    doors --> doordraw["pf_door_draw_xy (0x5F876)<br/>new MOB picture for each"]
    refresh --> ring["Each of the eight cells around it"]
    ring --> wall{"Wall marker?<br/>pf_isblankfloor (0x5EA2E)"}
    wall -- "Yes" --> walldraw["pf_wall_draw (0x5EAB8)"]
    wall -- "No, and above, right<br/>or above-right" --> floordraw["pf_floor_draw_xy (0x5E888)"]
    wall -- "No, elsewhere" --> leave["Left alone"]
```

### 13.1 Tile Visual Update Chain

When a tile changes (a wall placed or removed, a wall turned into an exit). A moving exit does
not come this way: `main_exit_move` stamps both cells itself with `pf_stamp_update` (0x529F6,
0x52A46, 0x52A8A, 0x52AF6), repaints the old one with `pf_floor_update` (0x52AA4), and redraws
no neighbour. Opening a door does not come
this way: `main_open_doors` only deletes the door's MOB (§18).

In the shipped game every caller of `pf_replace`/`mob_place_tile` passes type 0 (floor), except
two with 0x10: `maze_convert_walls_to_exits` (0x5E84A) and the secret maze setup, which turns the
challenge's objects into exits (0x43CEA): the routine's wall arm (types 2, 4-9, 0x3F, 0x5F3C6), its
stun and EXITTO6 tests (0x5F466, 0x5F46E) and its whole object arm (0x5F4B2-0x5F58A) never run.
Likewise `wall_place_playfield_update`'s arms for wall patterns 6 and up (0x5F22E-0x5F27A) are reached
only through cycling walls, and every maze whose header turns cycling walls on (level-flags bit 11:
mazes 4, 10, 14, 18, 20, 23, 64, 77, 91, 104, 105, 112, 116) has pattern 3 or lower; the random level
flags (0x57012) never add the bit.

```
pf_replace (0x5F31E) or mob_place_tile (0x5F310), when the cell held a marker (0x8000 or 0x8001),
or main_walls_random_move (0x5E4D2)
    └→ refresh_tile_visual (0x5F5A0)
        ├→ one of these writes the cell's 2×2 tiles:
        │   ├→ pf_floor_draw_xy (0x5E888)  [types 0, 1, 0xA-0xC]
        │   ├→ pf_wall_draw (0x5EAB8)  [any other type but those below]
        │   └→ pf_stamp_update_regs (0x5E542)  [0x10, 0x11, 0x3E, 0x3F]
        ├→ pf_door_update_surrounding_xy (0x5F7F0)
        │   └→ pf_door_draw_xy (0x5F876)  [for each of the four neighbours that is a door]
        └→ pf_wall_draw (0x5EAB8) or pf_floor_draw_xy (0x5E888)  [the eight cells around]
            └→ pf_door_update_surrounding_xy again round the cells above and to the right,
               and round those to the left and below if they are walls

For any other record, `pf_replace` with type 0 deletes it and redraws only the doors beside it
(0x5F36A-0x5F376). For an empty cell it does nothing (0x5F362).
```

**Confidence: Verified** for the normal entries. `refresh_tile_visual_stack`
(0x5F598) is the shipped two-word stack wrapper and falls through to the
D0/D1 register core at 0x5F5A0. **Confidence: Strong inference** for
`refresh_tile_visual_legacy` (0x5F644): it is a complete but unreferenced
register entry that distinguishes type-2 wall from floor and shares the live
redraw epilogue, consistent with a retained legacy implementation.

The neighbour redraw asks each record, not the maze as decoded: 0x5EA2E tests the picture for a wall
marker, and the floor draw (0x5E888) reads the type from the link word (0x5E8BC). A cell whose exit
has moved on, or a fake exit that was touched, is drawn as plain floor.

### 13.2 Tile Descriptor Format

Each tile descriptor is 8 bytes = 4 words, written to VRAM positions for a 2×2 tile block:

| Word | VRAM Offset | Position |
|------|------------|----------|
| Word 0 | +0x000 | Top-left |
| Word 1 | +0x080 | Top-right (one playfield column right) |
| Word 2 | +0x002 | Bottom-left (one playfield row down) |
| Word 3 | +0x082 | Bottom-right |

The offsets follow from the column-first playfield grid of §7 in
`doc/01_hardware.md`: word index is `column × 64 + row`, so one word (+2
bytes) advances the row and moves **down**, while 64 words (+0x80 bytes)
advance the column and move **right**.

**Contradicted and corrected:** words 1 and 2 were previously labelled
bottom-left and top-right, which implied a row-first grid and contradicted
the verified column-first layout. **Confidence: Verified** from the address
arithmetic in `pf_stamp_update_regs` (0x5E542), which forms `0x900000 +
(column << 8) + (row << 2)`, and independently from `python-gex`, whose
validated wall stamps store the four tiles in top-left, top-right,
bottom-left, bottom-right order.

### 13.3 Connected Graphics

**Contradicted and corrected:** 0x5F876 was described here as `update_wall_connection`, a wall
routine. It is `pf_door_draw_xy`, and the routines and tables around it are the doors': 0x5F77A is
`pf_isdoor` and 0x5F7F0 `pf_door_update_surrounding_xy`. Its tables are `door_gfx_by_neighbors`
(0x5F9CE, 16 words by a four-bit mask of adjoining doors), `door_gfx_type2` (0x5FACA) and
`door_gfx_type3` (0x5FBDC), nine words each for a horizontal and a vertical door that no other door crosses.
It writes a door's MOB words (0x902000, 0x902800, 0x903000) and keeps the mask in 0x904066; it
writes no playfield tiles. §18 gives the rules.

Walls are joined by `pf_wall_draw` (0x5EAB8), from an eight-neighbour mask and the wall pattern's own
descriptor table (`05_data_reference.md` §5).

---

## 14. Score Display & Info Panel

### 14.1 Info Panel (`setup_infopanel`, 0x452D0)

**Confidence: Verified.** `setup_infopanel(int16 player_selector) -> void`.
A nonnegative selector redraws one player's alpha-panel state; `-1` clears
and rebuilds the whole panel/screen presentation. The body dispatches on
player status and shares the numeric score/health renderers at 0x45940 and
0x459A2 plus inventory and GAME OVER rendering. It caches fixed OS text
services in A2/A3 for its many calls.

The four player positions use opaque dark red, blue, yellow, and green alpha
backgrounds even while inactive. `init_display` copies ROM 0x5AD1E into alpha
color RAM 0x910000 and 0x910100; `setup_infopanel` fills alpha RAM with opaque
spaces carrying attributes 0xD000/0xD400/0xD800/0xDC00. Resolving color zero
through those live palettes yields `(50,0,0)`, `(0,0,50)`, `(33,33,0)`, and
`(0,50,0)` under the hardware/MAME IRGB conversion. The name row uses the
central six cells and the following three rows fill all thirteen panel cells.
`player_inv_update` also writes the six low-byte permanent-power bits on the
name row. It blanks column 29 first and steps on, so the byte offsets at 0x5732E
`{11,10,3,2,1,0}` count from column 30 and select columns `{41,40,33,32,31,30}`; the corresponding
complete words at 0x57334 are written when bits 0–5 are set. In DEMO
(`game_mode == 0xFFFD`, tested at 0x45AD6) the routine skips the twelve-cell
key/potion row (0x45AE4–0x45B76) and still refreshes the power icons from
0x45B78, so a demo hero's collected potions never appear in its panel.

Nine call sites redraw the inventory: `setup_infopanel` (0x45522), the potion
drink (0x470BA), the key-pile and single-key arms (0x515E4, 0x51610), the
ordinary potion (0x51786), the hidden pot (0x5197E), both door unlocks
(0x51DC2, 0x51E0E) and the locked-treasure chest (0x5263E). Nothing else does: a
power-up pickup (0x517BA–0x518B0 leave through 0x51626, past the keys
arm's call, or straight to 0x51E36), the expiry of invisibility, repulsiveness or invulnerability
(0x4A7FC–0x4A88C only clear the bit, the last also marking health for redraw), an
exit (0x52D88 clears reflect and transport) and a secret-room payout all leave
the panel as it was last drawn, until the next `setup_infopanel`. For an exit that is the
end of the exit animation (0x4ACC2).

That row (alpha row `5p + 10`) also carries the player's status line. Each
per-player rebuild fills the four rows with the player's text word, draws the
name, labels, score, health and `player_inv_update`, sends status 4 to
`draw_player_initials_entry` (0x4A2CA), and otherwise takes the first match in
0x4554E–0x457AE (attribute `A` is the player's word from 0x57350):

| Condition | Text at column 29 | Attribute |
|-----------|-------------------|-----------|
| No MOB, `game_mode >= 0`, status 2 or 0x20 | `ON LEVEL:` at column 30, `level_next` in three digits at 39 | `A-0x1000`, digits `A` |
| No MOB, `game_mode >= 0`, health 0, state timer not 0xFFFF | `GAME OVER` (0x57564) | `A-0x1000` |
| Health 0 or DEMO, and `coin_multiplier` set | `INSERT COIN` (0x57556) unless `game_settings` bit 10 is set; the row is left alone either way | `A-0x1000` |
| (No MOB and status not 2, or DEMO), `coin_multiplier` set, coins-to-start − `player_coincount` > 0 | `ADD   COIN`/`ADD   COINS` (0x5753A/0x57548), count in one digit at column 35 | `A-0x2000` |
| Status 0x10 | `SELECT HERO` (0x5751E) | `A-0x2000` |
| No MOB and status not 2, or DEMO | `PRESS START` (0x5752C) | `A-0x2000` |

The third row is why the demo's playing heroes read `INSERT COIN` throughout:
a MAME 0.289 capture of the attract demo shows the Elf's row holding it in
attribute 0xC4 from the first frame to the last, unchanged by its potion
pickup.

The header is conditional. A whole-panel rebuild first fills alpha columns
29–41, rows 0–6 with opaque spaces (0x452F2–0x45312). For
`mazenum_current < 0x68`, it then writes the five-row dungeon-logo glyph block
and `LEVEL n`. At 0x68 or above, it leaves that region blank except for the
0x5758E descriptor, `TIME:` at column 34, row 1 (0x45314–0x4537C). The large
bonus-room countdown occupies row 2 below it.

### 14.2 Score Display (`main_score_display`, 0x457C0)

Called every frame, but skips TITLE (0xFFFE) and SCORES (0xFFFF). It selects
one player per frame using `frame_counter & 3`, skips one who is entering initials (status 4)
or has no health, and redraws only fields whose update conditions require it:

- Score redraw requires bit 2 of 0x904007 — the low byte of `frame_counter`,
  so alternate four-frame windows — and update bit 0, then uses
  `draw_player_score` (0x45940) to render the seven-digit `player_score` at
  0x904990 through OS `display_decimal_value` (0x260), with the player's text
  attribute from table 0x57350. It clears update bit 0 afterward, and a score
  draw ends the call (0x45830).
- Otherwise health redraw uses update bit 1 or health below 0xC8 and
  `draw_player_health` (0x459A2). It renders the bonus multiplier when greater
  than one and the five-digit health value at 0x904980. During the dim half of
  a low-health pulse it shifts the palette by −0x1000; invulnerable players use
  −0x2000. It clears update bit 1 afterward.
- `player_it_label_set` (0x45866) draws and announces the IT label, but its
  caller owns the tracked IT state. Its two cells use `0xB000 | player<<10`,
  not the ordinary player-text attribute.

gauntpy's host diagnostics do not enter this path. The optional F1 side panel
captures a read-only snapshot after the game frame and renders it with a
host-owned PIL surface. Mode, maze, camera, RNG, demo pointers, MOB counts, and
player coordinates therefore remain inspectable without changing alpha RAM or
other modeled memory, or claiming an arcade call site. Its `RENDER` duration directly times game-raster
composition, surface conversion/scaling, and the game-window blit. It excludes
the 60 Hz wait, diagnostics-panel rendering, and display swap, so it is render
cost rather than presentation cadence.
F4's complete JSON snapshot is likewise host owned. Loading one reconstructs
the typed modeled RAM, MOB tables, decoded
maze, path grids, display memory, and RNG seed, then resumes at the repeated
frame body. It deliberately does not call `one_time_init` (0x4327A), level
setup, or any display rebuilder; those would overwrite the captured state.
F11 is a separate, explicitly non-arcade host rewind: it restores an in-memory
checkpoint after completed level setup, including the device image and synthetic
event state. It never regenerates the maze or reconnects the restored device to
writable external EEPROM. Usage and availability are documented in
`gauntpy/README.md` and the book's gauntpy chapter, not as a ROM routine.

### 14.3 Logo Color Cycling (`main_logo_updcolors`, 0x4DCBA)

`title_logo_init` (0x4DA3E) is the separate no-argument initializer called only by the TITLE branch of `start_attract_screen`. It initializes the brightness sequence and timers, sets word 14 of the first ten MOB palettes to 0xBFFF, then constructs the multi-row logo from MOB slots beginning at 0x20 by writing picture, H/V position, and link arrays. It writes the link words itself (from 0x4DAE2), never through `moblist_insert`, and nothing becomes the chain head: the logo's records and the "II" records (pictures 0x2700–0x2727) each link on to the next record of their own group, the logo's last (0xB7) to the slot after it, and the "II"'s last (0xBE) to itself. It selects the full or short four-byte motion program at 0x5AC2E/0x5AC4E from `title_intro_state`, backs the pointer up one record for the update routine's pre-increment convention, and calls `scroll_apply(-128, 0)`, which takes one pixel off the logo's V and writes the band heads. The routine has its own frame and returns at 0x4DCB8; it is not a tail of `scroll_apply`.

**SCORES mode:** Calls `score_screen_color_cycle` (0x4DE76): every 16th frame,
saves the final four words of alpha color-RAM block 144–159, shifts the
preceding twelve words forward by four, and restores the saved group at the
front. The signed loop seeded with `moveq #0xB` executes twelve moves, not
eleven, rotating the complete 16-word palette and creating a scrolling rainbow
on the high-score text.

**TITLE mode:** Two nested timers:
1. **Outer timer** (`0x904A18`): When negative, resets from ROM value at 0x5BA68. Moves words 3–9 of each of the ten MOB palettes from `0x910200` down one place (first copy `0x910206` to `0x910204`), then puts word 2 of the next palette in word 9 (0x4DD2E-0x4DD32), so the scrolling rainbow on the logo runs on from palette to palette.
2. **Inner timer** (`0x904A1A`): When negative, resets from ROM 0x5BA6A. Adds `color_direction` to brightness accumulator, clamps between ROM bounds, negates direction on bounds (pulsing). At the low bound it also takes the next color from the sequence at 0x5AC20 (0x4DDAC-0x4DDC6). Updates color RAM at `0x910332`.

The title artwork must remain palette-indexed until this step. Caching a final
RGBA raster freezes the logo even if the counters advance; each rendered frame
must apply the live ten-palette shift and the injected brightness/color word.

Also: scroll animation driven by 4-byte records at ROM pointer `0x904A10`: `[timer, logo V delta, "II" V delta, playfield V scroll delta]`, the last three signed. Calls `scroll_apply` (0x4D956) with the first two in position units.

`scroll_apply(logo_delta, ii_delta)` moves the title's records and points the band heads at them. With both deltas zero (0x4D96C–0x4D98E) it moves nothing: it links the last logo record of rows 4–8 (0x6F, 0x81, 0x93, 0xA5, 0xB7) on to the "II" (0x75) and returns −1. Otherwise it adds the deltas to the V word of every record from 0x20 on while the record's link word is nonzero (0x4D9A0), the "II" pictures by `ii_delta`, so a stale link past the title's records would carry the move on. It then takes the band of record 0x20's V word, `((0x1FF − (V >> 7)) >> 3) − 1`, and writes `priority_bucket_heads` from that entry down: 0x20 when the logo moved, the first record of each of the nine rows (0x20, 0x30, 0x40, 0x50, 0x60, 0x70, 0x82, 0x94, 0xA6), and 0x75 to the end of the table (0x4D9BE–0x4DA30). The entries above keep what they held. This is how the hardware finds the title's sprites, since the title has no chain head.

---

## 15. Input Debouncing (`input_debounce`, 0x40644)

**Confidence: Verified** from the hand-written rotate/shift implementation and
all four hardware-word reads.

Hand-written assembly (telltale `roxl` instruction — no C compiler would generate this).

For each of 4 players:
1. Read raw input word from hardware port (`0x803000 + player × 2`)
2. Store raw value to `player_input_raw` (`0x904920 + player × 2`)
3. Shift bit 0 of raw input into debounce shift register A (`0x905F58 + player × 2`) via `lsr.w #1, d0; roxl.w addr`
4. Shift bit 1 into debounce shift register B (`0x905F60 + player × 2`)

The shift registers accumulate 16 consecutive frames of each input bit. ANDing multiple bits in the shift register requires N frames of consistent input (eliminates switch bounce).

The Python playable host preserves this boundary. Keyboard keys and the first
connected gamepad's D-pad/left stick and Fire/Magic buttons are composed into
the same active-low raw word before `input_debounce` runs; controller support
does not bypass or duplicate the game routine. Gamepad coin and pause controls
remain host edge actions, just like their keyboard equivalents.

---

## 16. Treasure Room System (`main_treasure_timer`, 0x4D29E)

**Confidence: Verified** for timer thresholds, speech selection, timeout, and
bonus-screen transition.

Handles the treasure room countdown. When the player enters a treasure room:
- `show_level_start_screen` selects its d3=1 branch and displays the large
  `TREASURE ROOM` title plus `YOU HAVE X SECONDS TO COLLECT TREASURES` and
  `YOU MUST EXIT TO RECEIVE BONUS POINTS` from ROM 0x572C6–0x57325
- Counts down the timer (stored at `ram.treasure_timer`, `0x9049E8`)
- The entry page writes the initial small value at column 14,row 11 and the large
  status-panel value at column 34,row 2. On each full second,
  `main_treasure_timer` refreshes the latter through OS 0x272 and normally speaks
  the matching ZERO–TEN sound from the 11-longword table at 0x5AB64. Both ROM
  call sites use `(column=34,row=2,width=2,space-pad,attribute=0x8000)`; for a
  one-digit count the leading large-space glyph consumes two cells, so the
  visible digit begins at column 36 by design
- `setup_infopanel` clears the ordinary dungeon logo and level field from the
  first seven status-panel rows and writes `TIME:` at column 34,row 1
- At 10 seconds the countdown clears its announcement delay (0x904BC0) and voice set (0x904BC2) at 0x4D336–0x4D33C; neither treasure-room nor secret-room setup touches them, and the tally (`show_level_end_bonus_screen`, 0x4D476) writes only the delay, so they hold their last values until then: a room left during a fake countdown keeps its voice set into the next treasure room. If the room ended in a tally, the delay the tally parks at 0xFFFF (0x4D4D6) holds off all speech until the ten-second mark clears both (seed 12051 of `game_run.py --pilot 3 --coins 2 --rich --warp`). If the last hero died there is no tally, and the next game's first treasure room reads the stale set from its first second: 0x4D378-0x4D3A0 test only for six seconds or more, so the index `seconds - 6` runs past the five numbers into the other sequences, their pointers (0x5ABE0) and the speech tables after them, up to the long at 0x5AC1C for set 4 at 26 seconds (seed 14328 of the same pilot: set at frame 9915, the last hero dead at 10019, read at 25603). The treasure timer (0x9049E8) is likewise cleared only when the last hero leaves through an exit (0x52E88).
- At 10 seconds on levels above 30, a 1-in-16 gate may choose one of four fake spoken countdowns. The pointer table at 0x5ABE0 selects a five-number sequence at 0x5AB90–0x5ABDF for displayed seconds 10–6; at 6 it follows with JUST KIDDING or FOOLED YOU from 0x5ABF0
- Without a fake countdown, displayed second 6 has a 1-in-4 chance to play one of four warning lines from 0x5AC08, with a parallel 1/2-second suppression count from 0x5AC18
- At 0, selects a timeout line from 0x5ABF8 (settings bit 11 forces ZERO; otherwise random among ZERO, BETTER LUCK NEXT TIME, ZERO, and LOOKS LIKE YOU LOSE)
- When the timer reaches zero and `level_players_active` (0x904928) is nonzero, calls `show_level_end_bonus_screen` (0x4D476) (0x4D456-0x4D466); once every hero has left by an exit, the last exit has already ended the level, and the timer's end does nothing

Sub-function 0x4D900 (`player_activecount`): counts players with status 1/2/8/0x10.

Treasure room mazes are indexed 104–114 (T1–T11) in the maze catalog.

---

## 17. Camera Scroll System (`main_scroll_playfield`, 0x46CAA)

**Confidence: Verified** for anchors, deltas, bounds, and scroll-register
shadow writes.

Level setup uses the separate `scroll_to_slot` entry (0x46C5E) immediately
after selecting `maze_player_start_slot`. For packed row/column `(r,c)`, its
unclamped register target is `x = c*16 - 4 - 0x68`,
`y = 0x1E8 - ((r<<5 XOR 0x3E0)>>1) - 0x6C`, then
`scroll_set_position` applies the ordinary wrap/clamp rules. This is a
single-cell snap, not the party-extent algorithm below.

Computes the ideal scroll position based on all active players' positions, then smoothly scrolls toward that target. Only runs during GAMEMODE_NORMAL or GAMEMODE_DEMO, and only when `level_players_active > 0`.

**Algorithm:**

1. **Compute player extent** in MOB coordinates (H pixels, and V pixels that
   grow up the screen). Seed min/max with the current camera center:
   `hscroll + 0x68` and `0x17C - vscroll`. This seed is what gives the camera
   its half-rate approach. Each player then contributes in two passes, each
   point first folded by ±0x200 into the 512-pixel window
   `[hscroll - 0x98, hscroll + 0x168)` horizontally and
   `[0x7C - vscroll, 0x27C - vscroll)` vertically:
   - **Transport destination** (0x46D2A-0x46DC4): while
     `player_tport_phase` is not negative and the player has a record, the
     cell in `player_tile_or_tport_dest` contributes
     `(col << 4) - 4` / `((row << 5) ^ 0x3E0) >> 1` directly, with no
     outlier test, so the camera starts toward a teleport's destination.
   - **Live position** (0x46DC6-0x46EC2), for every player with a record:
     `H >> 7` and `V >> 7`. A hero more than 0x140 (320) pixels
     beyond the opposite extreme found so far does not count on that axis. The
     ROM moves such a point 200 (0xC8) pixels toward the party, but the moved
     point can never pass either extreme, so the shift changes nothing.

2. **Compute target scroll:** `target_x = (min_x + max_x)/2 - 0x68` and
   `target_y = 0x1E8 - (min_v + max_v)/2 - 0x6C`. The average is taken in the
   upward V coordinate *before* inverting; averaging in downward screen Y
   rounds an odd extent the other way and puts the camera a pixel off, which
   is enough to move creatures across the monster culling edge (§3.1).

3. **Smooth scroll:** On each axis, delta is the current register (`0x904008` / `0x90400A`) less the target. If delta ≥ 3 the register goes down by 2, if delta ≤ -3 it goes up by 2, otherwise it takes the target.

4. **`scroll_set_position` (0x46F56):** Without edge scrolling, horizontal
   register bounds are 0x005–0x124 and vertical bounds are 0x001–0x118.
   Both results are finally masked to nine bits. Camera-relative seam folding
   is essential: comparing a target such as −72 directly with register 440
   leaves a permanent −512 delta and produces endless leftward scrolling.

**RAM used:**
- `0x904BD8` `player_tile_or_tport_dest`: per-player destination slot of a
  transport; only `player_tport` (0x50606), `tport_player_move` (0x5083C, 0x50A96)
  and the corner squeeze (0x50188) write it, and the camera reads it only while `player_tport_phase` is not negative
- `0x904BCE` `player_tport_phase`: transport phase; its sign also supplies the
  camera's in-maze eligibility view
- `0x9048C8`: per-player MOB slot
- `0x90491F` bit 5: X-wrap flag; bit 4: Y-wrap flag

---

## 18. Cyclic Wall System (`main_walls_cyclic_move`, 0x5E62A)

**Confidence: Verified** for tile selection, timing, replacement, and redraw
paths.

Manages walls that cycle through open/closed states on a two-second timer. Only active when `level_flags` bit 3 (`0x90491E`) = CyclicWalls.

**Gate:** Also checks that at least one player has a non-zero MOB slot. The timer at `0x90401A` is read before it is decremented (0x5E64E–0x5E654); when it reads zero it is reloaded with 0x78 and the walls change, so changes are 121 calls apart.

**Cycle phases (0x90401C):** 3 phases (1, 2, 3 cycling). Plays sound 0x2B ("Cyclic Walls") when triggered, except in mazes 0x73 and up (0x5E660–0x5E66A).

**Tile iteration:** For each tile 32–1023, reads a cycle-assignment byte from Color RAM Spare (`0x910600 + tile/4`). Each byte encodes which cycle phase a group of 4 tiles belongs to (2 bits each). Zero = not a cyclic wall.

- **Match old phase AND tile has wall (mob_picture = 0x8000):** REMOVE wall — zero all 4 VRAM arrays for this slot.
- **Match new phase AND tile is empty (mob_picture = 0) AND tile is not `thief_current_pos` (0x5E71A):** PLACE wall — write wall type code `(6 + phase) << 10` to link array, compute pixel X/Y from tile position.

Every 64th tile: clears the VBLANK semaphore at `0x904002` (0x5E6BC). The code gives no reason. The effect is that a field which arrives during the scan is consumed, so the main loop's overflow check after call 28 does not see it and `frame_overflow` is not set. The same periodic clear appears in `maze_place_object_types` (every 64 slots, 0x5E7C6), `maze_convert_walls_to_exits` (every 64 slots, 0x5E828), `forcefield_segments_setup` (every 32, 0x53652) and `maze_new_level_setup` (every 32 slots at 0x439EE, plus 0x43C58). `eeprom_load_config` (0x430DA), `init_display` (0x434B0) and `highscore_table_init` (0x49C1E, 0x49CA4) clear it too. In a MAME 0.289 recording of the attract demo, the trap-triggered `maze_place_object_types` at demo iterations 470 and 1200 each spanned two fields and left `frame_overflow` at zero.

Post-processing: calls `pf_floor_draw_xy` (0x5E888) or `wall_place_playfield_update` (0x5F024) for each modified tile, from the last back to the first (0x5E770–0x5E79E).

Two independent leaf routines follow this function in ROM and must not be treated as cyclic-wall tail blocks:

- `maze_place_object_types` (0x5E7A6) takes one longword stack argument whose low byte is an object type. It scans MOB slots 0x20–0x3FF, accepts `mob_link >> 10` equal to either that type or `type - 3`, optionally rejects off-screen tiles when level-flags byte 4 bit 2 is set, and calls `mob_place_tile(slot, 0)` for each match. **Corrected:** it reports a match only for the `type - 3` arm — it returns 1 when at least one type-3-relative slot was found, even if the on-screen test then left it standing, and otherwise 0, so a run that only matched the literal type still returns 0. During level setup LFLAG3 bit 4 selects one random type 0x0A–0x0C; bit 5 selects one and then its next cyclic neighbor, removing one or two wall families before play. `player_tile_interact` calls the same routine after replacing a stepped-on trap.
- `maze_convert_walls_to_exits` (0x5E80C) takes no arguments and scans the same MOB-slot range. It converts picture 0x20F6 and generic wall markers (`mob_picture == 0x8000`) other than forcefields (type 0x3F) by calling `mob_place_tile(slot, 0x10)`. Type 0x10 takes `mob_place_tile`'s marker arm at 0x5F45E-0x5F4AE: it removes a prior live movable-wall record when necessary, then writes picture 0x8001, cell H/V, and the EXIT type directly, without `mob_create` or depth-chain insertion. That nonzero unlinked marker remains occupied to movement probes. It returns 1 if it converted at least one slot. `main_move_players` calls it when `escape_timer` reaches 0x5208 (21,000 frames), producing the documented all-walls-become-exits escape behavior.

**Confidence: Verified.** The two visibility pairs use exact -1/0
predicates. `tile_on_screen_d4` and stack wrapper `tile_on_screen_test` return
-1 inside the tighter render window; `tile_near_screen_d4` and
`tile_near_screen_test` return -1 inside the wider cyclic-wall/dragon window.
All four return zero outside. The D4 entries save registers and branch into
the corresponding stack wrapper's shared body; dragon code reaches the wider
stack entry indirectly through A2.

Their H/V comparisons are unsigned word arithmetic too. Consequently a camera
near column 31 considers a cell near column 0 to be a small positive distance
ahead. The same applies vertically. This wrap is required by Super Sorcerer
candidate placement and by the transporter destination screening call sites;
plain signed host subtraction incorrectly rejects valid cells across the seam.

The floor renderer likewise has two entries: `pf_floor_draw_xy` receives the row
in D0 and the column in D1 and skips the normal argument loads, while
`pf_floor_update(row,column)` reads two stack words. Exits, transporters and
forcefield hubs go through the register stamper `pf_stamp_update_regs`
(0x5E920). Ordinary floor and the special floors pick a random descriptor and
write its four words themselves (0x5E956-0x5E9F6).
`pf_stamp_update(position, descriptor4, addend)` is the normal frameless form;
both forms write the four descriptor words to the corresponding 2×2
playfield cells after adding the same palette/base value.

`pf_isblankfloor` was previously documented with inverted polarity and object
type. It returns -1 when the picture is 0x8000 and the object type is **not**
0x3F, with packed row 0 accepted through an OR rather than reading the arrays;
otherwise it returns zero. The stack wrapper at
0x5EA26 is retained but has no discovered direct site. The related
`pf_is_connectable_floor_xy` applies the same base test plus the level-flag and
object-types 7–9 exclusions used to choose neighboring floor connectivity.
This correction is **Verified**.

**Confidence: Verified.** `pf_wall_draw` (0x5EAB8) receives the row in D0 and the column in D1; the newly indexed
`pf_wall_draw_stack(uint16 row, uint16 column)` at 0x5EAC2 loads the same values from
the normal stack and falls into the shared body. The stack entry is present in
the shipped ROM but has no discovered direct control site. Both compute an
eight-neighbor connectivity mask and select the pattern-specific four-word
descriptor documented in `05_data_reference.md`.

`mob_place_tile` (0x5F310) is the register form with packed slot in D0 and new
object type in D1. `pf_replace(uint16 packed_slot, uint16 new_object_type)`
(0x5F31E) is the normal-stack form. They share all replacement logic:
unlink/clear an old dynamic MOB where required, update picture/link fields,
redraw the changed cell, update adjacent doors, create special multi-cell
objects, and reserve the dragon footprint for type 0x3C. Both return void.
Replacing with floor takes three branches (0x5F352): a tile marker (picture
0x8000 or 0x8001) loses only its picture and link words (0x5F37E–0x5F384),
so its H, V and state words stay; any other record goes through
`moblist_remove_and_clear` (0x5F36C), which zeroes all five; an empty cell
is left alone. The level setup removes its unchosen exits and unchosen player
starts (both 0x43EBC, unless the level has fake exits, when they stay), the player
start it chose (0x43E7E) and its deletable trap walls (through
0x5E7A6) this way, so those cells keep the positions of the markers that
were there.

Door classification is exact: `pf_isdoor` and `pf_isdoor_stack` return class 1
for pictures 0x9D18–0x9D3B, class 2 for 0x9D3C–0x9D7B, class 3 for
0x9D7C–0x9DAC inclusive, and zero otherwise. The surrounding-door register
and stack entries wrap coordinates to 0–31 and redraw each of the four
neighbors only when this predicate is nonzero. `pf_door_draw_xy` takes the row in
A0, the column in A1 and the class in D0; `pf_door_draw(row,column,class)` is its normal-stack form.
Both derive orientation/connectivity, write the selected **MOB picture** and
its H/V words for that door cell, and store the four-bit neighbor mask in
`mob_state_link` bits 13–10. Doors are therefore rendered by the MOB layer,
not baked as 2×2 playfield stamps. Treating `door_gfx_by_neighbors` as a
playfield descriptor creates extra artwork below horizontal runs because its
words are picture numbers, not four sequential tile numbers.

The isolated orientation selectors inspect **along** the door axis: left/right
for class 2 and above/below for class 3. Each end contributes a digit 0–2.
Digit 2 means the immediate cell fails `pf_isblankfloor`; digit 1 means that
cell and the next cell pass while the immediate cell's two perpendicular
flanks fail; otherwise the digit is 0. The word index is
`3 * negative_end + positive_end`. Here `pf_isblankfloor` recognizes the
`0x8000` wall marker except forcefield hubs (and treats reserved row zero as
passing), not ordinary empty floor. Both open ends therefore choose index 8:
horizontal picture 0x9D48 or vertical picture 0x9D94.

A class-1 picture is reconsidered from live picture neighbors, not its stored
DOOR_HORIZ/DOOR_VERT object type. Only horizontal neighbors select the class-2
writer; only vertical neighbors select class 3; mixed or absent neighbors use
the four-bit junction table. This redraw belongs to setup/replacement:
`main_open_doors` removes MOBs directly and does **not** redraw survivors.

---

## 19. Random Wall System (`main_walls_random_move`, 0x5E41A)

**Confidence: Verified** for scan criteria, RNG threshold, picture toggling,
and refresh call.

Manages randomly appearing/disappearing walls (WALL_RANDOM type = 6). It runs
only in normal play and DEMO, and handles at most **one** wall per frame,
resuming a slot-order scan from a cursor, so a sweep of the level's random
walls spans as many frames as there are walls.

**Timer (`0x9048A6`):** Negative = disabled. Otherwise a nonzero timer is
decremented every frame. On the frame it reaches zero nothing else happens:
if the scan has finished (`current == target`) the cycle restarts -- timer
0x78 in normal play, 0x3C when `game_mode` is negative, and `current =
low - 1` -- and otherwise the routine just returns. On every other frame with
`current != target` it advances the scan by one wall.

**Toggle logic:** The scan steps the cursor through `mob_link` looking for type
6 (it can examine `target + 1` before stopping). For the wall it finds it calls
`random(32)`; above 15 (half the time) it XORs `0x8000` into `mob_picture` --
zero means the wall vanished, nonzero that it appeared -- and calls
`refresh_tile_visual` (0x5F5A0), whose floor redraw makes further draws. On
the first wall of a cycle, a found slot above `low` raises `low`. Reaching
`target` sets `current = target` and restarts at once if the timer is already
zero. If no type-6 slot remains up to the target, the target shrinks to the
cursor and the timer is disabled when nothing remains above `low`.

**Tracking state:**
- `0x9048A2`: random wall target index
- `0x9048A4`: random wall current index
- `0x9048A0`: random wall low water mark

Maze setup establishes these bounds while scanning `mob_link` (0x439CC-0x43AE4):
object type `0x06` is `MAZEOBJ_WALL_RANDOM`; the first such slot sets `0x9048A0`,
every one overwrites `0x9048A2` (leaving the last), and when any exist the timer
is cleared to zero and the cursor set to `low - 1`. It is not a player-start or
trapped-area marker.

---

## 20. EEPROM Persistence (`eeprom_timer`, 0x431EE)

**Confidence: Verified** for timer value, comparison set, write buffer, and OS
calls.

Called every frame. Uses a countdown timer to write game settings to EEPROM approximately every 10 minutes (36,000 frames).

**Timer:** The longword at `0x904012` is the timer itself. Decrements each frame. When zero: resets to 0x8CA0 (36,000 frames). Code that wants a save at once sets it to 1 (0x430FC, 0x4317E, 0x46A98, 0x52F10).

**Change detection:** Compares 6 RAM values against cached "last written" copies:

| RAM value | Cache | Description |
|-----------|-------|-------------|
| 0x904010 (word) | 0x904B8E (byte) | `maze_number`, where the maze rotation resumes |
| 0x90400E (word) | 0x904B8F (byte) | `maze_stride` |
| 0x904018 (word) | 0x904B90 (byte) | `treas_mazerand_num`, the next treasure room |
| 0x904016 (word) | 0x904B91 (byte) | `treas_mazerand_adder`, the treasure stride |
| 0x904B86 `games_played_counter` (word) | 0x904B92 (word) | Persistent completed-game/statistics counter |
| 0x904A24 (word) | 0x904B94 (word) | Game settings |

If ALL match: no write. If ANY differ: calls `eeprom_write` (0x43192) to copy all 6 values to write buffer at `0x904B8E` and flush via OS 0x24E.

### 20.1 Operator Options Hook

**Confidence: Verified.** The OS calls the game header veneer at 0x40048,
which tail-jumps to `game_options_display` (0x5317C). That body passes the
442-byte tagged descriptor/text stream at 0x5318C–0x53345 to OS API 0x248.
The stream describes reset/default choices, attract sound, difficulty, health
per coin, coins to start, secret codes, speech, and reduced-text settings.

---

## 21. Forcefield and Death Sound Timers (`main_handle_death`, 0x4664C)

**Confidence: Verified** for timer state and emitted command IDs.

Manages two per-player **looping sound** timer systems:

**Forcefield hurt timer** (`0x904B4A[player*2]`): If negative, new contact — plays sound 0x2E ("Player Touches Force Field"), negates to start countdown. Decrements each frame. When reaches 0: plays sound 0x2F ("Force Field Silencer").

**Death touch timer** (`0x904B42[player*2]`): If negative, new contact — plays sound 0x20 ("Death Touches Player"), negates. When reaches 0: plays sound 0x21 ("Death Silencer").

Pattern: contact code sets these to a negative value when contact starts, −16 for a forcefield (0x4AACE) and for Death (0x49730). While contact lasts it lifts a count below 16 back to 16 (0x4AADE, 0x49746), so the sound stops 16 frames after the last contact. A stun tile uses Death's timer too, set to minus the hero's whole stun delay (0x51356–0x51364), so Death's sound runs for as long as the stun. This function detects the negative, plays start sound, flips to positive, counts down, then plays stop sound. Creates timed looping sound effects that automatically end.

---

## 22. Character Selection (`character_select_input_update`, 0x42DF4)

**Confidence: Verified** for input gates, state transitions, and player setup
calls.

Per-frame character selection handler. Iterates 4 player slots. For each slot with status = `0x10` (selecting character):
- Reads joystick from `0x904920[player*2]+1`
- Tests directional bits in priority order: bit 7 clear → Warrior (0), bit 5 → Valkyrie (1), bit 6 → Wizard (2), bit 4 → Elf (3)
- If selection changed from stored value at `0x9048E8[player*2]`: writes new selection and calls `setup_infopanel(player)` (0x452D0) to redraw that player's HUD

The routine does not search for an unused character and there is no separate
`player_cleanup_slot` entry at 0x452D0. Those earlier descriptions were
**Contradicted**.

---

## 23. Slot vs. Pixel Position Abstraction

**Confidence: Verified** for bit layouts, coordinate conversion, playfield
mapping, path-grid semantics, and MOB-creation stack layout.

One packed maze slot feeds two parallel coordinate representations. MOBs use
16-pixel world coordinates packed into their H/V words, while static maze
graphics expand to a 2×2 block of 8-pixel cells in column-first playfield RAM.

```mermaid
flowchart TD
    rc["Maze coordinates<br/>row 0–31 · column 0–31"] --> slot["Packed slot<br/>(row << 5) | column<br/>0–1023"]

    slot --> split["Extract row = bits 9–5<br/>column = bits 4–0"]
    split --> world["World pixels<br/>x = column × 16<br/>y = row × 16"]
    world --> hword["mob_hpos word<br/>(x << 7) | palette/flags"]
    world --> vword["mob_vpos word<br/>((31 − row) × 16 << 7) | width/height"]

    split --> pfcoords["Playfield-cell origin<br/>PF column = column × 2<br/>PF row = row × 2"]
    pfcoords --> pfindex["Column-first word index<br/>(PF column × 64) + PF row"]
    pfindex --> pfaddr["Top-left address<br/>0x900000 + 2 × word index"]
    pfaddr --> quad["2×2 descriptor writes<br/>+0x000 · +0x080 · +0x002 · +0x082"]

    slot --> object["For dynamic maze objects,<br/>the same slot selects MOB ID 32–1023"]
```

### 23.1 Slot Positions (Maze Grid Coordinates)

The maze is a 32×32 tile grid. A **slot index** is:

```
slot_index = row × 32 + column    (range 0–1023)
encoded_pos = (row << 5) | column  (bits 9-5 = row, bits 4-0 = column)
```

Used by `calc_direction` (0x510FC) and position comparison functions. The slot index directly corresponds to a MOB ID in the dynamic range. `calc_direction` masks the columns with `& 0x1F` but takes the rows as a plain `lsr.w #5` (0x51144), so a cell 0x400-0x41F, a step below row 31, is row 32, one row down.

### 23.2 Pixel Positions (Playfield Coordinates)

MOBs are positioned in pixel coordinates on the 512×512 playfield:
```
pixel_x   = column × 16          (stored in mob_hpos bits 15-7)
vertical  = (31 − row) × 16      (stored in mob_vpos bits 15-7)
```

Values are pre-shifted left by 7 bits in VRAM (with size/palette in the low
seven bits), so one screen pixel is 0x80 field units. `maze_place_object`
builds the words as `slot << 11` and `((slot & 0x3E0) ^ 0x3E0) << 6`. The vertical
field counts **up** from the
playfield floor to the bottom edge of the object's 16-pixel maze cell, not
down to the top edge of an arbitrarily tall stamp; the downward screen row is
`496 − vertical`. The motion-object hardware draws extra tile rows upward from
that anchor: the top of a sprite `h` pixels tall is at downward `512 −
vertical − h`, so a 3×3 hero or monster begins at `pixel_y - 8` and a 4×4
dragon at `pixel_y - 16`. Horizontally the ROM applies the separate
`mazeobj_hpos_correction_tbl`; 3×3 heroes and monsters begin four pixels left
of the cell. Simulation cell lookup must undo that `-4` H correction, while
rendering must undo the vertical overhang.

### 23.3 Playfield RAM Mapping

The playfield RAM (0x900000) uses a 64×64 tile grid of 8×8 pixel tiles, stored column-first. Each maze tile (16×16 pixels) maps to a 2×2 block:
```
pf_offset = (col × 2) × 64 + (row × 2)   ; top-left 8×8 tile
```

### 23.4 Movement, path-grid, and door records

**Confidence: Verified.** `tile_occupancy_test(candidate_packed_slot)` accepts
only slots strictly greater than 0x20 and below 0x400. The candidate picture
must be empty, and none of its eight neighboring cells may contain a rendered
MOB within 0x7C0 units on both axes. It returns D0.l=-1 when usable and zero
when rejected.

The direction grid at 0x905054 uses 44 logical columns with a 0x80-byte row
stride. Each byte packs two `direction+1` values. Normal mode reads the low
nibble; thief-mode bit 1 reads the high nibble. An unset or invalid nibble
returns direction 8. The low-nibble setter always replaces its nibble. The
high-nibble setter is disabled while thief-mode bit 1 is set and otherwise
writes only when that nibble is empty. `calc_direction(from_slot,to_slot)`
honors the horizontal/vertical wrap flags and returns 0–7, or 8 when the
positions are equal.

The reader takes the cell word unsigned (`divu.w #44`) and adds the row offset
as a signed 16-bit word (`asl.w #7`, `adda.w`), so a cell just above row 0 reads
far outside the grid. `thief_test_move_tile` builds the cell beyond the thief's
next one without `& 0x3FF` (0x4E860-0x4E886); a step up from row 0 makes it
0xFFE0-0xFFFF, and the grid row it lands in starts 0x1800 or 0x1780 bytes below 0x905054.
The bytes read are 0x903874-0x90387F and 0x9038D4-0x9038E7, in the MOB link table. The
thief arm of `corner_squeeze_geometry`
leaves its first step unmasked too (0x5001C-0x50044): a word below zero fails
the signed `< 0x20` test, and the second step, built from that word, reads its
row bits as row 31 before the `& 0x3FF` at 0x50088. A first step down from row
31 is cell 0x400-0x41F, whose picture read is the H-position table at 0x902800.
If that word is 0 the placeholder is filed there, its link word at 0x904000 + 2c and
its state word at 0x904866 + 2c for cell 0x400 + c: at column 0 the link word is
`mazenum_current`, which seed 13746 of `game_run.py --pilot 4 --thief` turns from 9
into 15360 at frame 29765. At column 1 it is the VBLANK semaphore 0x904002, which would
make the next VBLANK reset the board (0x401BE) if the main loop did not clear it first.

Such a record can lock the game up. The list keeps ten bits of a slot, so 0x400 + c is
read as slot c. Seed 11647 (`--pilot 1 --seam`) files one at 0x40A on frame 14813; slot
0x0A is a monster's shot further up the chain, so the chain loops, and the monster walk
(0x40E6A) never ends on frame 14833. Seed 17822 (`--pilot 1 --thief`, cell 0x40C, frames
29449 and 29451) loops through slot 0x0C the same way. In seeds 815 (`--pilot 2 --tricks`,
cell 0x40C, frames 27261 and 27308), 17606 (`--pilot 1 --seam`, cell 0x401, frames 14445 and
14492) and 17821 (`--pilot 2 --thief`, cell 0x40C, frames 17582 and 17629) the thief steps
from that cell to cell c; removing the old record leaves the first band entry 0, and the walk
never meets its end marker. MAME freezes on the same frames and resets.

At 0x400 the stray number reads as 0, the end of the chain. If the thief then goes round to
cell 0, unlinking it leaves the first band entry 0 (0x5DD68) and the whole chain is lost. The
walk copes with that: its start and its end are both 0 (0x40FA2-0x40FAC, 0x414C0-0x414D4).
The next insert into the empty chain gives the walk a start but not its end marker, and it
never ends: in seed 17944 (`--pilot 2 --thief`, squeeze at frame 5610, chain lost at 5659) a
Lobber's shot in slot 0x0B at 5697, on MAME too; in 15233 (`--pilot 4 --thief`, 5481, lost at
5569) slot 0x0E at 5662, in the ROM alone, with the pilot's input. In 14631 the chain was lost
at 6253 and a monster's step (0x5DEB4) put a first entry back at 6451, with the old chain
behind it. 13746, 14336, 14631 and 16283 ran on for 4,000 frames.

`thief_start_tport_anim` (0x4FBFC) ends, when `thief_previous_pos` differs from
`thief_current_pos`, by writing the escape nibble of the cell the thief leaves,
`thief_current_pos`, pointing back to `thief_previous_pos` (0x4FCA2-0x4FCD4).
It first replaces whatever holds the destination with its placeholder (picture
0x1709, type 0x0F, palette 0, or 1 for a mugger), a hero's record included.

`thief_enter_tport` (0x4FAD4) takes the route from the pad the thief is entering,
forward while pursuing and reverse while escaping, and the step-off direction from
the far pad's word in the other table, with no test of either. A jump by the thief's
victim (0x50852) writes the forward word's destination and the reverse word's step-off
(0x4E684), but the
forward word's step-off nibble is filled only by the thief's own trip through that
pad (0x4E73A, called here). The reverse word names the pad the victim first came from to this one:
a later jump from another pad changes only the step-off (0x4E6E8-0x4E6F6). That holds
whether or not the thief's chase went that way, so a thief fleeing back over a jump it
never took reads nibble 0 as direction -1, and
0x4FB66/0x4FB7A read the words before the two delta tables: a column step of 5 (the
last word of the table at 0x5B640) and a row step of 0 (the column table's
direction 8). The landing is five columns right of the far pad, wrapping in its row,
and the thief goes there if that cell is open and clear of records (0x4FB9A,
0x50D14). A route never learned is worse: its destination ID is 0, and 0x4FB30 reads the
word before the pad table, the last two bytes of `cyclic_wall_assignments` (0x9106FE), as
the far pad. Only a level with cyclic walls writes that table (0x52F84), so the word is
whatever the last such level left, which may have been many levels ago. With that word 0 and the nibble 0 the thief lands at cell 5, on the reserved
top row (seed 13069 of `game_run.py --pilot 2 --tricks`, frame 5568), and walks down
to cell 0x26 by frame 5616; MAME agrees (`mame_replay.py --from 5500 --frames 5900 --follow`). `tport_find_id`
gives the pad count plus one for a cell that is no pad (0x4E7E6-0x4E7F0), but it is only
asked about pads. Seed 10877 of `game_run.py --pilot 3 --hoard` does the first at frame 8927, and
`mame_replay.py --from 8800 --frames 9200 --follow` on the same flight shows MAME doing
the same.

`door_open_start(packed_door_slot, player_index, door_object_type)`
populates that player's two words in `door_endpoint_pos`/`door_endpoint_dir`.
Door pictures at or above 0x9D7C use direction pair 0/2; pictures at or above
0x9D3C use 3/1. For the remaining door class, object type 0x0E scans vertical
then horizontal and 0x0D scans horizontal then vertical. The scanners inspect
only the immediate above/below or left/right cells, append at most two
endpoints, and return the next endpoint index. Vertical direction codes are
0/2 and horizontal codes are 3/1. The common tail then calls
`main_open_doors`, so this routine starts the opening rather than merely
recording endpoints.

The scanner predicate is `pf_isdoor`: wrapped coordinates, reserved-row
rejection, and the **live picture class**, not the object-type field.
Scanners overwrite only the endpoint words they find; an unused channel is
not explicitly cleared. After the immediate opening pass, the shared
`player_tile_interact` tail at 0x51E64–0x51E6A removes the touched MOB itself.

**Opening is not a connectivity flood fill.** Direct M68000 execution of
0x45C00–0x45E3E confirms one next-cell probe per active channel per invocation.
Up/down accept pictures 0x9D7C–0x9DAC; left/right accept 0x9D3C–0x9D6E.
All four directions also accept junction pictures 0x9D18–0x9D38, remove that
cell, and unconditionally turn **left**: 0→3, 1→0, 2→1, 3→2. The routine
never examines the junction's shape mask or searches for another surviving
branch. A nonmatching next picture clears the position word. Horizontal
steps wrap within the row; upward steps reject row zero and downward steps
reject positions at or beyond 0x400. The right and left arms repeat those
two tests (0x45CDE, 0x45DCE), which a step inside the row never meets: right
cannot reach 0x400, and left falls below 0x20 only on row zero, where no
door can be. Their stop branches (0x45CE4, 0x45DD4) never run.

Consequently a key need not open an entire connected spiral, and mirroring
changes how far its fronts travel. Executing `maze_doors_setup`,
`door_open_start`, the touched-cell removal, and repeated `main_open_doors`
against maze 39's 167-door layout gives the following first downward-contact
results from the center start (row 16, column 16):

| Placement mirror bits (`LFLAG1 & 0x0C`) | Touched cell (row, column) | Doors removed | Doors remaining |
|---|---|---|---|
| 0x00 | (19, 16) | 52 | 115 |
| 0x04, horizontal | (19, 16) | 31 | 136 |
| 0x08, vertical | (20, 16) | 12 | 155 |
| 0x0C, both | (20, 16) | 67 | 100 |

These are original-ROM routine results, not an inferred rule that every
adjoining door must disappear. Removal clears the MOB's five words and depth
membership, leaving its existing floor playfield descriptors unchanged.

### 23.5 `mob_create` Argument Layout (0x5DC58)

| Stack Offset | Argument | Description |
|-------------|----------|-------------|
| +0x06 | mob_id | Slot number (0–1023) |
| +0x0A | tile_number | Base tile for mob_picture |
| +0x0E | hpos_palette | Horizontal position with palette in low bits |
| +0x12 | vpos_size | Vertical position with tile dimensions in low bits |
| +0x16 | maze_obj_type | MAZEOBJ_* type stored in mob_link bits 15-10 |
| +0x1A | object_state | Initial upper state stored in `mob_state_link` bits 15-10 (direction/animation for ordinary monsters, but another object-specific value for players, doors, and effects) |

---

## 24. MOB Linked List Details

**Confidence: Verified.** MOBs form one doubly linked depth/priority chain:
`mob_link` bits 9–0 hold the next slot and `mob_state_link` bits 9–0 hold the
previous slot. The 64-word table at 0x905F80 stores the entry points used to
enter that same chain at a vertical/priority band; 0x905F82 is its 63-word tail
view, not a second independent 64-word array. A record is filed under entry
`(row + 1) * 2` of its ordering key (the slot, or a managed slot's depth key at
0x904940), entry 63 for rows 31 and on, so entries 0 and 1 name the chain's first
record: there is no other head. `mob_depth_list_tail` at 0x9049DE is, despite its
name, the chain's *tail*.

The chain routines keep both in step:
- `moblist_insert` (0x5DCBC) and `insert_mob_depth_sorted` (0x5DFA6) start at
  the key's band entry and walk on while each record's raw slot is not above the
  key, stopping at a managed slot whose depth key is at or above it (0x5DD1A;
  `moblist_insert` counts slot 0x20 as managed, 0x5DFFC does not). Running off the
  end takes the tail word as the new record's predecessor and makes it the tail
  (0x5DD06, 0x5DFEE). Every entry from the key's band down that was empty or named
  the record now following the new one names it instead (0x5DD5E–0x5DD6E).
- `moblist_unlink_regs` (0x5DED4) and `moblist_remove_and_clear_regs` (0x5DE44) take the
  band from the *raw slot*, `mob_depth_remove` (0x5E064) from the depth key; each
  hands a removed tail's place to its predecessor, and turns every entry from that
  band down that was empty or named the record to its successor. A managed slot is
  row 0 to the first two, so a further entry it headed keeps naming it.

None of the walks is bounded, and the guard in `moblist_insert` reads only the
picture: 0 or 0x8000 means the slot is free. A record that is linked but has
picture 0 is therefore linked again. Its walk stops after the record itself, so the
record becomes its own predecessor and its own successor, and unless the mover was
the next record in the chain (whose removal repairs the link) any later walk past it
never ends. The thief's transport can make such a record: 0x471F6 saves the picture
of `thief_current_pos`, which is 0 if the thief has lost its record, and 0x4723A
writes it to the destination eleven steps later, whatever is there by then. Seed
16227 of `game_run.py --pilot 1 --thief` does it to a Death at cell 0xD7 at frame
6105, and a ghost steps there at 6114. The ROM then stays in 0x5DCFE–0x5DD2E until
VBLANK has counted 0x40 unanswered frames (0x401BE) and jumps to the watchdog abort
at 0x40146. The watchdog alone would not do: VBLANK itself services it (0x40182).
MAME stops on the same pass and resets 1.2 seconds later. Until the ghost steps in,
the Death is drawn as tiles 0-8, since the MOB hardware does not test the picture; on
the frozen screen MAME draws the looped ghost and none of the records after it.

The way there starts with an off-by-one test. `corner_squeeze_geometry`'s thief arm
refuses a probed cell with a hero's palette, 0x0C or more (0x4FFC4-0x4FFC8, `ble`), but a
landing cell only above 0x0C (0x5019E-0x501A2, `blt`), so the first player's hero does not
stop it; the heroes' arm has the same test at 0x500CC-0x500D0. The thief's placeholder then
takes that hero's record, and a hero already in a squeeze carries it off, which leaves the
thief at a cell with no record (seed 16227, frames 6024-6042; the thief's second squeeze,
6074-6088, repeats it). With 0x501A2 patched to `ble` and gauntpy changed to match, the
flight runs 30,000 frames with no differences.

A hero can be blanked the same way. `tport_player_flash` saves its picture from its cell
(0x50642) and `tport_restore_player_picture` writes it back where it landed (0x50BAE),
with no test of either. In seed 16663 (`--pilot 1 --thief`) the thief squeezes onto the
standing Warrior at 0x240 (frame 23731) and they share the placeholder's record; the
Warrior starts a squeeze (23771), the thief walks off with the record (23778), and the
Warrior saves 0 (23780), lands at 0x29E (23792) and restores 0 (23802). A Grunt steps up
from 0x2BE at 23814, and the next pass's monster walk (0x40E6A) goes round the Grunt's
record for ever. MAME agrees on frames 23600-23814 and resets 1.2 seconds later. The
same patch at 0x501A2 lets this flight run 30,000 frames too.

Every MOB ID indexes five parallel word arrays. The low ten bits of the two
link/state words make the shared chain doubly linked; the 64 vertical-band
heads enter that same ordered chain at different positions.

```mermaid
flowchart TB
    id["MOB ID n<br/>0–1023"] --> pic["0x902000 + 2n<br/>picture / software flag"]
    id --> xpos["0x902800 + 2n<br/>X position / flags / palette"]
    id --> ypos["0x903000 + 2n<br/>Y position / width / height"]
    id --> fwd["0x903800 + 2n<br/>object type 15–10 · next ID 9–0"]
    id --> back["0x904066 + 2n<br/>object state 15–10 · previous ID 9–0"]

    global["band entry 0<br/>0x905F80"] --> nprev["Previous MOB"]
    nprev -- "next" --> ncur["MOB n"]
    ncur -- "next" --> nnext["Next MOB"]
    nnext -- "next" --> terminal["ID 0 / end"]
    tail["mob_depth_list_tail (the tail)<br/>0x9049DE"] -.-> nnext
    ncur -- "previous" --> nprev
    nnext -- "previous" --> ncur

    bands["64 cumulative vertical-band heads<br/>0x905F80"] -. band entry .-> nprev
    bands -. later band entry .-> ncur
    bands -. later band entry .-> nnext

    id -. same record .-> ncur
    fwd -. low 10 bits .-> nnext
    back -. low 10 bits .-> nprev
    keys["32 managed-slot depth keys<br/>0x904940<br/>their place in the order, not links"] -.-> id
```

The 32 words at 0x904940 are `mob_depth_key` values for the managed low MOB
slots. A managed slot's number says nothing about where it stands, so its key, supplied to
the 0x5DF5A–0x5DF9C placement wrappers, is its place in the order. The keys are not a
second backward-link table.
The former description was **Contradicted**.

Only the placement and removal routines write the keys. Loading a level clears the
band entries (0x44B00-0x44B0A) but not the keys, so a shot still in flight as a level ends
leaves its key in its slot. It matters when something else is put in that slot: a
thief on the top row stands in a shot's slot (cells 1-12), `main_handle_shots`
takes its record for a shot off the screen and removes it with `mob_depth_remove`, and the
walk down the band entries starts from the old key (seed 16395 of `game_run.py
--pilot 1 --shoot`, frame 18419). Entries 0-2 then go on naming the removed record, and
`main_move_monsters` takes its first record from them (0x49094-0x490AA).

The removal APIs intentionally differ:

- `moblist_remove` / `moblist_unlink_regs` repairs links and heads but
  preserves picture/H/V plus the upper object type/state bits.
- `moblist_remove_and_clear` / `moblist_remove_and_clear_regs` repairs the
  same structures and zeros all five slot words.
- `move_mob_slot` (formerly `copy_mob_slot`) inserts the destination, copies
  the source fields, then falls through into unlink-and-clear for the source.
- `mob_depth_remove(physical_slot_minus_one)` is the companion for temporary
  depth-placed effects. It adds one to the argument, removes that physical
  slot, and clears only its depth key and link/state words; picture/H/V remain
  for the caller to clear or replace.

`moblist_insert`'s picture guard is not a general membership test. It admits
only picture 0 or 0x8000 because its two callers run before publishing a normal
MOB over an empty cell or wall marker. Floor-level markers such as EXIT use
picture 0x8001 and stay outside the chain. Replacing that marker producer with
picture-zero `mob_create` creates a linked record that later movement mistakes
for an empty destination and can insert a second time.

---

## 25. Score Update System (`main_score_update`, 0x4715E)

**Confidence: Verified** for loop partitions, timers, and effect transitions.

One loop (0x47174–0x474E8) runs over the four indices `d4` each frame. Each pass
does all of its index's work, in the order below, before the next index starts;
part 1b runs only in the first pass (0x471B4).

**Part 1 (temporary popup timers):** Decrements timers at `0x90493A[d4*2]`. When zero, clears the picture for physical animation slot `d4+0x11` and removes its depth entry via `mob_depth_remove(d4+0x10)`.

**Part 1b (shared thief/effect transition):** Animates the shared effect MOB, slot 0x1D (picture word at byte 0x3A of `0x902000`). The milestones are in halves of `tport_frame_counter` (0x904BD6) and are acted on every second pass (0x471D6-0x471E2). At 5 it saves the thief's picture, unlinks it and moves its position to the landing cell (0x904BE0). At 0x0B it starts the effect again at the landing cell through 0x47CFE. At 0x10 it restores the picture, and at 0x17 (counter 46) it removes the effect and recomputes the thief's path.

**Part 2 (per-player transitions):** Uses the same milestones, in halves of `player_tport_phase` (0x904BCE), for the per-player transporter MOBs in slots 0x19-0x1C: 0x50616 at 5 (flash), 0x50662 at 0x0B (move) and 0x50B88 at 0x10 (restore the picture).

**Part 3 (effect MOB animations):** Updates the four `mob_effect_anim_counter` bytes at `0x90497C` and selects pictures from tables at 0x576B6, 0x576D2, and 0x576DA. The effect's current picture picks the table: 0x0924–0x095A the first, 0x0EFC–0x10FC the second, anything else the third. Half the counter is the index, and an effect ends at 14 in the first table and at 4 in the others. An effect that has run its course is unlinked with `mob_depth_remove` (0x4741A) and only its picture word is cleared (0x4742A); its H and V words stay, and the thief reads them as cells 0x40D–0x410 from past row 31.

The order shows when part 2 lands a hero on a tile that starts something. A
treasure bag raises a score popup in the first free channel: a channel after the
hero's own index is aged later in the same call, so its popup starts at 59
frames, while one at or before it starts at 60. An effect
the landing starts is aged in that call too if its channel is the hero's own index
or later, since part 3 follows part 2.

Projectile movement is separate: `main_handle_shots` (0x474F6) is an
independent top-level main-loop call, not a `main_score_update` sub-function.
It processes the 12 projectile slots and advances their class-specific motion,
animation/lifetime, collision, and removal state.

After moving a shot it re-keys the shot's depth-chain cell from the new
upward pixel words (0x47A54–0x47A7C): `col = ((H + 8) >> 4) & 0x1F` and
`row = 31 - (((V + 8) >> 4) & 0x1F)`, compared with the cached cell in
0x904942 before the shot is relinked. Shots are linked when they are created,
with a key computed from the words just written: `player_create_shot` uses the
same `+8` formula (0x5378E–0x537AE) and inserts through `mob_place_explosion`
(0x537D0), after setting `player_shot_last_wall_pos` to the hero's cell;
`monster_create_shot` (0x49280–0x492A2) and `dragon_fire_setup`
(0x5492E–0x54950) bias H by 12 instead of 8 and insert through
`mob_place_shot`. So a monster shot's first re-key can move it one column.
With these formulas gauntpy's twelve shot slots match the chain links of a
MAME 0.289 demo capture in every live sample.

---

## 26. Shot Hit Resolution (`resolve_shot_hit`, 0x4AF50)

**Confidence: Verified** for the computed dispatch, damage tables, object
handlers, reflection, and wall/item effects.

`resolve_shot_hit(target, shooter) → d0`: 0 = the shot survives (pierce/reflect/no effect), −1 = the shot is consumed (`mob_unlink(shooter)` + paired picture cleared). `target` is a MOB slot, or 0x400–0x7FF for a playfield tile (generic wall path). `shooter` is 0–3 for players, ≥ 4 for monster shot classes.

**Which shots fit through a diagonal gap. Confidence: Verified** by firing each hero's shot on the ROM under Unicorn. Two walls that touch only at their corners leave a gap that every hero's shot can pass except the Warrior's. This is not a special case in the code: it follows from the sizes in `shot_collision_width` (0x40B98) and `shot_collision_height` (0x40BB0). `shot_collision_candidate_core` (0x40A78) takes the shot's distance from the target across and up, and reports a hit when each is under the first size and the two added together are no more than the second (0x40ACC, 0x40AEC, 0x40AFC). The second size is therefore a limit on the sum, not a height.

| Hero | Limit on each distance | Limit on the sum |
|---|---|---|
| Warrior | 11 px (0x580) | 16 px (0x800) |
| Valkyrie, Elf | 8 px (0x400) | 12 px (0x600) |
| Wizard | 9 px (0x480) | 14 px (0x700) |

A shot moving exactly along the diagonal through such a gap is 16 pixels from each wall by that sum the whole way, since it gains across what it loses up. For the Warrior 16 is a hit, and a shot to one side of the line is nearer one of the walls, so no aim gets it through. The other limits leave room on both sides of the line: a pixel at most for the Wizard, at least two for the Valkyrie and Elf. Shot Speed changes the velocity and not these sizes, so it does not help the Warrior.

**Player shot damage:** base = `shot_damage_base_tbl` (0x596B6)[class] where class = `player_character` (+8 with the shot-power upgrade, `player_powers` byte 1 bit 4): Warrior 2, others 1, upgraded 2; classes 2 and 8 add getrandom(2) (`shot_damage_rand_tbl` 0x596C2). Supershot (`player_supershot` 0x905F68) forces damage 3.

**Monster shot damage, and the supershot read that runs off its table. Confidence: Verified** by disassembly at 0x4AFBC-0x4B00E, by running the ROM and gauntpy in lockstep (`gauntpy/tools/game_run.py`), and by reading the register back under MAME. A monster's shooter number is its shot slot minus one: demon shots 4-7 (slots 5-8), lobber shots 8-11 (slots 9-12). Those numbers index `shot_damage_base_tbl` directly, which gives 1 for 4-7 and 2 for 8-11, and shooter 8 also adds getrandom(2). Then 0x4B000-0x4B00E tests `player_supershot[shooter]` with no check that the shooter is a player, so a monster shot reads the bytes past that four-byte array:

| Shooter | Slot | Byte read | What is there |
|---|---|---|---|
| 4 | 5 | 0x905F6C | No ROM code addresses it |
| 5 | 6 | 0x905F6D | `secret_saved_supershot`, the last secret-room entrant's saved supershots; nothing clears it |
| 6 | 7 | 0x905F6E | High byte of the V-scroll register word |
| 7 | 8 | 0x905F6F | Low byte of that word |
| 8-11 | 9-12 | 0x905F70-0x905F73 | No ROM code addresses them |

`game_vblank` stores `(0x90400A << 7) | 0x90400C` into the scroll word each field (0x4018E-0x4019C), and 0x90400C stays zero after boot, so the high byte is the V scroll shifted right by one and the low byte is 0x80 when the scroll is odd. When the byte read is nonzero the damage becomes 3. Shooter 6 therefore hits for 3 at any V scroll except 0 or 1 (modulo 512), shooter 7 hits for 3 at odd V scrolls, and shooter 5 hits for 3 once a secret-room entrant has saved supershots. The value comes from the start of the frame, before `main_scroll_playfield` moves the camera. A monster's three-value strength window means a hit of 3 always destroys it, so one demon's fireball can kill a full-strength grunt where another only weakens it. The same number feeds the generator and destructible-wall arms. It does not reach player victims, who use `monstshot_damage_tbl`. Every other supershot read in `resolve_shot_hit` is behind `cmpi.w #4,d3` or the shooter-below-4 branch at 0x4B03E, so this read is the only one a monster shot can reach.

**Dispatch:** target object type = `mob_link >> 10`. The computed JMP is at 0x4B334; its 62-entry signed-word displacement table `resolve_shot_hit_jumptbl` occupies 0x4B338–0x4B3B3 (124 bytes) and uses 0x4B338 as the branch base. The companion `mob_collision_test` (0x52192) dispatches through `mob_collision_object_jumptbl` at 0x52210, a **53-entry** displacement table of 106 bytes. Across the whole game ROM the twelve computed dispatches reach **81 distinct destinations**, of which `generated/control_targets.csv` names the 49 that contain calls or jumps of their own, in its `source_entries` column.

**Player victims** (target hpos & 0xF ≥ 0xC; victim = `0x904066[slot] >> 10`): for a hero's shot the first of these that applies is the only one (0x4B046–0x4B1A8): an invulnerable victim takes nothing; LFLAG4 bit 0 (ShotStun) → `player_stundelay` += 0x28 (clamp 0x5A), fighting dir cleared; LFLAG4 bit 1 (ShotHurt) → −2 HP, whatever the shot; a supershot → −10 HP, on any level with neither flag. Each of the three sets `hurt_cooldown` = 0x12. An ordinary shot on a level with neither flag, and any shot at an invulnerable hero, only shows the shooter the first-encounter message, unless the hero shot themself. Monster shots use `monstshot_damage_tbl` (0x596CE)[character + 4×armor + row], where the row is +0x10 for shot hpos bit 4, +0x18 for bit 5, +0x20 for both, and with neither bit +8 for a lobber's rock (shooter ≥ 8) or 0. Defense is per character (Valkyrie best, Wizard worst), except that a rock does 3 to every hero, or 2 with armor.

**Monsters:** health/tier = the target's own **hpos low nibble**; per-type horizontal-size/tier bases are in `mazeobj_hsize_tier_tbl` (0x5864C: ghost/grunt/aux 4, demon 8, lobber/sorc/supersorc 0xB, generators 5). Damage is subtracted from hpos; if the nibble leaves [base−2, base] the monster is destroyed (`shot_impact_spawn` 0x47DAE sparkle + `moblist_remove_and_clear`), otherwise it survives as a weaker tier. Score = damage × class multiplier (ghost 10, grunt-class 5, Death/IT 1) via `player_add_score_with_mult`, on every hit by a hero whether or not it kills. Sorcerers and Super Sorcerers are immune while their hpos phase flag (bit 4) is set unless hit by a supershot: other shots fly on through them. The Super Sorcerer has no tiers. Any ordinary hero's shot kills a visible one for damage × 100, a supershot kills it for nothing, since the multiplier is still 0 there (0x4BBB6), and monster shots do not hurt it. No shot affects an acid puddle, and all fly over it (0x4B890). Supershot pierces monsters (returns 0) except Death and IT.

**Death:** every player shot increments the separate global `death_hits`
(0x904A5C), but an ordinary shot does not add to the per-player Death-damage
counter. A supershot adds a fixed 25 through `death_damage_accumulate`; Death
contact adds 4 normally or 3 when `player_powers` byte 1 bit 1 is set. The
supplied Death MOB is dismissed only when the counter becomes **greater than**
200, so from zero the ninth supershot crosses the threshold. The counter can
span Death MOBs within the current level, but successful `player_start_inner`
placement resets it on normal level entry or player join. This implements the
"DEATH DIES AFTER TAKING UP TO 200 HEALTH" tip with a strict `> 200` test.

**Generators:** a hero's shot destroys tier 1 with any hit, and tiers 2/3 with damage ≥ 2/3. Less degrades them: `mob_link -= damage << 10` (one generator tier weaker per point of damage) with a picture update. Score is damage × 10 either way. Monster shots degrade generators by the same rule, but destroy only ghost generators. For the other families 0x4BCCA–0x4BCF2 lets the removal happen only for types 0x1C–0x1E and 0x12–0x1B, so a hit that should destroy one leaves it as it was, tier and all, with only the impact effect.

**Walls:** movable walls (type 3) accumulate 0x400 per player hit in `0x904066[slot]`; at 0x6400 (25 hits) they dissolve via `tport_cycle_start`. Secret walls use the ordinary level wall palette until hit, then play sound 0x30, are revealed (`pf_replace`) and roll a prize: d6 = getrandom(16), spawned only if d6 < players×2+2 — 0–1 Death(!), 2–3 treasure bag, 4/8 invulnerable potion, 5/7 invulnerable food, else hidden potion (random pic 0xA728+rand(6)*4); spawn pictures come from `mazeobj_base_picture_tbl` at 0x5868C. Destructible walls crumble via `wall_crumble` (0x5303A), at the third point of damage. On levels whose wall pattern is below 6 they are drawn as pattern 5 in the level's wall color, and each point lowers the palette by one. On patterns 6 and up they have three pictures of their own (`wall_desc_destructible`, 0x5D3D0), and each point moves to the next. With `level_flags` bit 23 a wall goes at the first hit, and that branch (0x5305C-0x53098) only zeroes the cell's four MOB words: it stamps no floor and draws no random floor tile, so the wall stays drawn until something repaints the cell. On patterns below 6, the palette, 7 minus the damage taken, addresses live playfield color RAM; it is not a wall-theme index, so a static host palette must retain the wall's level color rather than selecting unrelated theme 6 after one hit. Max-tier shots (shot hpos & 0x30 == 0x30) pass through walls. With the reflect power (`player_powers` bit 10), the new direction is computed by `shot_reflect_calc` (0x53818) and the shot bounces. The row-zero branch at 0x40A9A returns `0x400 + cell` for a shot entering the top boundary (rather than indexing the reserved MOB slots 0–31); that tagged playfield hit is what sends the top wall through the same reflection path.

`shot_impact_spawn` (0x47DAE) also distinguishes those tagged playfield hits.
For a target at or above `0x400`, 0x47E6A-0x47F80 normalizes the tagged cell for
depth placement but copies H/V from the live projectile MOB at `shooter+1`.
Ordinary MOB targets copy the target's coordinates, moved four pixels right when
the target's H word has bit 4 or 5 set (0x47EE2-0x47F2A). Stripping the tag before this call
can index a reserved shot channel and place the sparkle at unrelated stale H/V.

A target below 0x20 is a shot slot, as when a lobber's rock lands, and needs a
computed depth key (0x47F5E-0x47F7E). The computation expects D4 to hold H in
pixels, but only the four-pixel path shifts it (`LSR.W #7,D4` at 0x47F36); 0x47F12
branches past that. On the usual path the column therefore comes from the raw H word,
`((H + 8) >> 4) & 0x1F`, which is not the cell's column: a rock at H 0x8C81, V 0x3809
gets key 776 where its cell is 786. Only draw order depends on it. A MAME capture
confirms the result: a second rock at key 785 sorts behind the effect. A target whose
column is zero, with `level_flags_4` bit 5 clear, instead goes to 0x47E8A and keeps the
target itself as its key.

**Doors:** stop a shot only when it is close enough to one of the door's open sides: `shot_onscreen_check` (0x4AEA0) with 0x2C0 (5.5 pixels) for both limits, on the separations the shot's probe left at 0x904024–0x90402A (§4.2). Otherwise the shot flies on.

**Food/potions:** destroyed, with one-time dialogs (ids 2/0x40/0x80). When ordinary food is shot and its dialog did not speak, as on every shot after the first, one time in three the game speaks anyway (0x4B964–0x4B9C4): one time in five phrase 0x61, otherwise "<name> … shot the food" (table 0x596F6 + suffix 0x9A). For a potion that needs a supershot too, and happens one time in four (0x4BA8E–0x4BAFE). Slow-motion food and potions never speak. Those secondary effects are player-shot-only: after removing the item, `d3 >= 4` branches to the shared finish at 0x4BA32, so a monster shot can break a destructible potion but cannot activate its magic. For player shots, slow-motion variants are identified **by picture**: food pic 0x25ED sets `monster_slowmo_timer` (0x9048B2) = 0x258 at 0x4B8B0; potion pic 0x20FC sets it to 0x4B0 at 0x4B9EA; both play sound 0x37, catalogued in `refs/soundcmds.csv` as "Slow Motion" (0x38 "End of Slow Motion", 0x39 "Slow Motion Silencer"). The effect is on the monsters, not the shooter — see §3. Treasure and invulnerable food/potions break only with supershot.

**Dragon:** player shots route to `dragon_shot_hit` (0x54112, see §8.3); monster shots just despawn.

**Secret-objective hooks** (`0x904065`, progress in `secret_tricks_flags` 0x904872): ordinary trick 5 = shoot food, 6 = shoot a secret wall, 9 = get hit by the dragon's fire, and 0x11 = shoot another player. A monster shot that hits an invulnerable hero clears the progress of trick 8 (0x4B306). Challenge codes 0x52 and 0x5B also count secret walls (0x4B672–0x4B6A6). Challenge code 0x5A (“AFTER REMOVING ALL TREASURE”) increments progress when a player's supershot hits ordinary treasure (type 0x2E). The 0x50–0x5D challenge namespace is installed by `show_level_start_screen`, so 0x5A is not an out-of-range maze trick.

`idle_timer` (0x90490C), when positive, resets on any hero's hit on a monster or generator, and on a hero's shot that hits a secret wall or a destructible wall or destroys food, a potion or treasure. `escape_timer` (0x9048C6) resets on the same targets except ordinary monsters, Death and IT, which leave it running. A Super Sorcerer's death resets it only when the shot was an ordinary one (0x4BBD6), and a generator resets it for a monster's shot too (0x4BCB0, 0x4BD04, 0x4BD14).
