# gauntpy fidelity rules

This is the short, authoritative checklist for changes to gauntpy. Detailed
evidence remains in `../doc/` and generated contracts. The book provides
reader-facing explanations and links to that evidence, not a complete
implementation specification.

## Runtime invariants

1. **Native MOB words.** H/V positions are the arcade's words: position in
   bits 15–7, low field in bits 6–0, one pixel = `0x80`. One 512-pixel maze is
   one 16-bit wrap.
2. **Vertical points up.** Native V counts upward from the playfield floor.
   Convert to downward screen Y only through `coords.py`.
3. **Coordinate boundary.** `coords.py` owns encoding, masks, pixel/slot
   conversion, biased logical cells, position replacement, and deltas. Do not
   introduce literal `0xFF80`, direct H/V `<< 7`/`>> 7`, or hand-packed
   pixel-to-cell formulas elsewhere. `test_coordinate_boundaries.py` enforces
   this.
4. **Identity is location.** Dynamic MOB records, including live players, move
   to the packed maze slot they occupy. Fixed slots 1–29 are the documented
   projectile/effect/score/transition reservations and use explicit depth keys.
5. **Low bits are not coordinates.** H low bits contain software flags and
   palette; V low bits contain sprite size. Position updates preserve them.
6. **Player identity.** A live player record stores the player index in the
   state field. Never infer the victim solely from a picture or color.
7. **Palette routing.** Every MOB hpos nibble resolves directly through the
   authoritative 256-word `GameState.mob_color_ram`; slots 12–15 are the live
   player-color palettes. Hurt, power, effect, and title animation are game-side
   color-RAM writes, never renderer overrides. Alpha/HUD code likewise writes
   complete words to `GameState.alpha_ram` / `alpha_color_ram`; render modules
   must not reconstruct content from gameplay state or sampled UI RGBA constants.
8. **Simulation/render boundary.** Simulation writes native state. Rendering
   reads it and performs screen-coordinate conversion; rendering state never
   feeds gameplay. The playfield's authoritative pixels are the 4096
   column-first words in `GameState.playfield_ram`, resolved through the live
   128-word `playfield_color_ram` and `playfield_shadow_color_ram` banks;
   the maze's record (`ptr_maze_data`) is never a renderer input.
   Gameplay VBLANK effects, including the HUD-logo gradient at alpha color RAM
   `0x91002E`, must likewise mutate modeled color RAM before rendering.
9. **Randomness.** Route every game draw through `state.getrandom()`. Literal
   ROM tables carry their address in a nearby comment.
10. **Evidence order.** Running ROM/MAME and direct ROM disassembly outrank
    prose. Correct stale documentation when stronger evidence disagrees.
11. **Effective table addresses.** For PC-relative ROM operands, transcribe from
    the CPU's resolved effective address (and cross-check the loader/catalog),
    not from the textual address of the following instruction.
12. **Display lifecycle writes.** Screen transitions must port their alpha-RAM
    teardown as well as setup. In particular, `maze_hide` makes columns 29–41
    opaque and `maze_show` clears every other alpha column while preserving them.
13. **Large text is variable-width.** The OS quad record's right-hand word is
    also a width flag: zero means a one-cell glyph. Writers must return and use
    the ROM's one/two-cell advance rather than positioning by character count.
14. **Relocated markers need fresh geometry.** A packed MOB slot is identity and
    location, but copying a marker record does not recompute its H/V words.
    Relocation routines that the ROM rebuilds (such as moving exits) must derive
    coordinates from the destination slot.
15. **Level-start common tails are state resets.** Calls after player placement
    (`thief_setup`, `maze_show`, `idle_timer` clear) apply to every handoff arm;
    do not bury them in only ordinary or secret-room setup.
16. **Transport routes are bidirectional state.** Player transport writes the
    forward source link and reverse destination/landing direction. A thief first
    resolves the linked destination, then reads the opposite table at that ID
    for its arrival direction; one route word cannot substitute for both reads.
    While that shared transition timer is nonnegative, the actor's ordinary
    movement loop must remain gated; only the transition owner moves its record.
17. **Persistent spawn identity outlives its marker.** Maze setup stores the
    randomly selected PLAYERSTART slot before replacing it with floor. Every
    non-selected start also follows `maze_scan_objects`' loser arm: it is marked
    only under the fake-exit flag and otherwise becomes floor. First starts and
    continues use the saved word, not a search for a marker that no longer exists.
18. **Dragon movement probes gate targeting.** In `dragon_choose_move_direction`,
    the two leading `0x8000` wall checks occur before the player/distance is
    published. Flame-lock targeting must not bypass blocked footprint probes.
19. **MOB size outranks asset-family defaults.** A picture's table family does
    not determine its dimensions. Decode the live V-word size; in particular,
    ordinary projectiles are 2x2 but max-tier dragon breath is 3x3.
20. **Collision tags survive representation shifts.** ROM helpers may tag a
    doubled MOB index before the caller shifts it back to a packed cell. Preserve
    the corresponding shifted tag (`0x1000` doubled becomes `0x0800`) through
    dispatch instead of reducing every collision result to a bare slot.
21. **Prompt setup and live fields are separate writes.** Literal OS strings can
    deliberately leave holes for later per-frame writers. Port both owners; the
    continue prompt's seconds come from `main_attract`, not
    `show_continue_prompt`.
22. **Escaped thief loot returns through random placement.** The thief/mugger
    departure clears its live MOB at the recorded start cell and stores carried
    loot for `maze_addrandompickups`; the next level recreates that pickup using
    the ROM's empty-cell walk rather than retaining an actor or renderer overlay.
23. **Info-panel headers are maze-mode state.** A whole-panel rebuild first
    clears rows 0–6. Only maze numbers below 0x68 restore the dungeon logo and
    level field; treasure/secret rooms write `TIME:` over that blank region.
    Do not treat the ordinary header as permanent HUD decoration.
24. **Corner transport has a zero pad identity.** `corner_squeeze_geometry`
    stores zero in `player_tport_type`; at the move milestone that zero enables
    `pf_replace(..., floor)` for an ordinary `0x8000` landing wall. Preserve the
    MOB marker and playfield descriptor write together.
25. **High-bit collision pictures still use live geometry.** The player probe's
    `0x8000` branch rounds the candidate MOB's live H/V words; it does not rebuild
    them from the packed slot. Door and item pictures can have bit 15 set while
    carrying deliberate placement corrections.
26. **Dragon damage is a live MOB palette change.** Counted hits 1–2, 3–5, and
    6–8 rewrite the primary dragon segment's hpos palette nibble to 8, 7, and 6.
    Do not represent this progression as a renderer tint.
27. **Player probes retain the live record identity.** The ROM keeps the current
    `active_mob_ids[player]` slot in D2 for the complete movement transaction.
    Its private horizontal probes test the adjacent cell, then the upper flank
    (row 2 or lower), then the lower flank; its private vertical probes test
    the forward triplet. Every one stops at the first overlapping record, even a
    pass-through pickup. Do not substitute a pixel-derived cell or the public
    four-way `mob_probe_*` family.
28. **Special actors may have actor-specific placement anchors.** Super
    Sorcerer placement begins at the target player's live MOB slot and writes
    its destination H position four pixels left of the cell. A generic
    `pixel>>4` start or cell-origin placement changes its firing line.
29. **Hidden-potion pictures encode permanent powers.** Type 61 picture
    `(picture-0xA728)/4` is power ID 0–5. Only a duplicate grant falls through
    to the inventory-potion/solo-score branches.
30. **Visible sprite overlap is not collision penetration.** Player collision
    compares corrected MOB anchors with a strict 0x7C0 window and resolves H
    before V. A sprite can visibly approach or slide into wall artwork before
    the next anchor comparison blocks; do not tighten this with sprite boxes
    unless ROM/MAME diverges at the same state.
31. **Dialogs are part of recorded-demo timing.** A first-encounter call can
    freeze `main_move_players` and its demo pointer while animation work outside
    the dialog-gated world band continues. Port the producer's dialog write;
    never compensate by retiming or editing the ROM input stream. Host options
    that suppress gameplay hints must not suppress DEMO dialogs.
32. **Resolve stack arguments before porting alpha rectangles.**
    `alpha_clear_rect` consumes `(column, width, row, height)` even though 68000
    callers push those values in reverse order. Transpose the call, not the
    visual result, and regression-test the exact transparent cells.
33. **Demo input is selected at each consumer.** The playback head only advances
    pointers and timers. Movement, shots, potions, and transporter direction read
    the current ROM record themselves; in particular, potion use tests its
    active-low Magic bit directly instead of consulting the hardware debounce
    register.
34. **Alpha labels can animate through color RAM alone.** The IT glyph words stay
    in alpha RAM while VBLANK alternates their player-specific palettes 12-15.
    Port the palette writes; do not blink the glyphs in the renderer.
35. **Only the current IT player tags another hero.** Player-player collision
    transfers `player_it` when the holder moves into a live player, updates the
    old/new alpha labels, and stuns the recipient, but only while
    `movement_type` is nonzero. IT-creature contact is the separate
    first-assignment path.
36. **Host diagnostics never write arcade memory.** Capture immutable,
    read-only snapshots after simulation and render them on a separate host
    surface. Debug values must not occupy alpha/playfield/MOB/color RAM or feed
    back into gameplay. Rolling diagnostic events are differences between host
    snapshots, not new producers in game routines. Complete troubleshooting
    dumps likewise serialize `GameState` without changing it and stay in
    ignored host files. Host performance measurements such as frame duration
    belong in the immutable debug snapshot, never in `GameState`.
37. **Demo completion belongs to the attract state machine.** The last recorded
    exit must not commit `level_next`. `main_start_game` resets the demo actors,
    closes any dialog, and expires the DEMO timer so `main_attract` advances to
    LEGEND.
38. **The top player boundary is coordinate state, not row-zero occupancy.**
    `probe_up` bypasses slots 0-31 while the live record is in row one and
    compares the proposed full V word, including size bits, with `0xF080`.
    Fixed shot/effect channels overwrite those reserved slots during play, so
    their current pictures cannot define the ceiling.
39. **Dynamic actor probes precede cell handoff.** The thief writes a proposed
    native axis word and runs the generic three-cell MOB probe before deciding
    whether its record changes slots. Use the live +12 H / +8 V body bias for
    handoff; an uncorrected sprite-origin cell lets a 24-pixel actor penetrate
    walls while its collision identity remains behind.
40. **Troubleshooting mutations use game-side writers.** Host-only cheats are
    deliberately non-arcade input, but they must update authoritative gameplay
    state and its coupled modeled RAM. Inventory grants call
    `player_inv_update`; level skips use the rotation and ordinary maze/player
    setup rather than swapping renderer content.
41. **Table dispatch includes its guards and special arms.** A literal ROM table
    is not the whole routine. Port type/state branches before its lookup as well:
    potion magic reveals a phasing Super Sorcerer, arms an idle Acid puddle, and
    changes an on-screen dragon's private state before ordinary targets consult
    the per-character effect matrix. Preserve alternate dispatch too: the potion
    scan replaces that frame's normal monster pass rather than preceding it.
42. **Table dimensions keep their original identities.** Character, cabinet
    player position, power bit, projectile tier, and trigger mode are independent
    indices even when one routine combines them. In particular, melee base power
    uses character plus Fight power while its random range uses cabinet position;
    Shot Speed selects velocity rows and Shot Power selects damage rows.
43. **Secret objectives have distinct completion shapes.** Tricks 1-4 and 10
    write the winning player directly at the event that completes them; they do
    not manufacture progress-byte state. Between-level hints consume
    `secret_need_hint` and inspect the already selected upcoming maze header,
    not the objective from the maze just left.
44. **A passing demo is not proof of equivalent state.** Never special-case DEMO
    collision, delete an obstructing actor, or ignore a live wall to keep the
    recorded input moving. Trace and reproduce the earlier RNG, actor, wall, and
    movement state that made the immutable ROM recording succeed.
45. **Random pickup setup follows party placement.** `maze_addrandompickups`
    reads the live active-player count and, in solo play, the active character.
    Preserve its draw order: hidden-potion placement, party/difficulty
    adjustment, spawn-bonus rounding, monotonic food removal, deferred loot,
    then the level-three special pickup pair.
46. **Shared ROM probes stay shared.** Movable-wall traversal uses the same
    `ray_march_*` geometry as monster movement. Do not substitute the similarly
    shaped player `mob_probe_*` family; its boundary ownership is different.
47. **One-cell wall lanes can require exact anchor alignment.** The player probe
    compares corrected wall and live hero words with the ROM's strict `0x7C0`
    window. Between wall anchors 32 pixels apart, only one integer hero H
    position may clear both flanks. High-bit wall markers are rounded and
    corrected four pixels left before that comparison, so the valid hero anchor
    is likewise four pixels left of the visual midpoint. A wall arm always keeps
    the blocked axis's even-pixel retry, and nudges away from the obstructing
    flank only past the 0x540 overlap and when not pressing toward it; holding
    toward the opening must center the hero without manual lateral input. Port
    that response instead of widening the lane.
48. **A resumed state must bypass initialization.** Host save/load is not an
    arcade routine. A complete snapshot reconstructs the typed modeled RAM,
    maze record, MOB links, display memory, path grids, and RNG seed, then
    enters the repeated frame body directly. Do not call `one_time_init`, reload
    the maze, rebuild VRAM, or repair selected fields on load; reject an
    incompatible snapshot rather than blending it with defaults.
49. **Primary player axes are all-or-nothing transactions.** `player_try_move`
    adds the complete 1–3 pixel speed word once on H, probes, and either keeps or
    rolls back all of H before doing the same for V. Only explicit collision
    response recursion retries with `D6=0x80`; never integrate ordinary movement
    one pixel at a time. The private bottom-row Down gate is signed-coordinate
    state and permits Y=496 before rejecting V-word wrap.
50. **Removing a MOB marker does not imply replacing its playfield cell.** Port
    the exact producer called by the ROM. Fake-exit contact calls
    `moblist_remove_and_clear`, so collision identity disappears while the
    exit-shaped logical/playfield illusion remains; only an explicit
    `pf_replace`-family call may turn that cell into floor.
51. **Treasure-room entry has no pre-room tally.** The reachable scheduler
    decrements `level_next_treasure` from one to zero and immediately runs
    `show_level_start_screen`, which substitutes the room. The visible
    `show_level_end_bonus_screen` hold belongs to the room's exit or timeout.
    Do not expose the ROM's already-zero ordinary-state branch from a direct
    start or historical snapshot.
52. **Dragon stun clears on proximity entry, not elapsed time.**
    `dragon_player_proximity` consumes previous/current packed cells and reacts
    only when current is inside its wrapped 10x10 rectangle and previous is zero
    or outside. It starts/reverses sleep-wake state or clears stun. Shot handling
    calls it before `dragon_shot_hit`, preventing a frozen dragon from taking
    nine risk-free hits. Do not invent a stun timer or omit event producers.
53. **Damage feedback is part of the producer.** Subtracting health and marking
    the HUD dirty does not imply a hurt flash. Each ROM damage arm that writes
    `hurt_cooldown` must do so explicitly; VBLANK alone owns the subsequent live
    MOB-color writes. Forcefield contact reloads 0x12 every damaging frame.
54. **The global RNG is seeded once per host power-on.** The ROM never
    initializes `random_seed`; the cabinet inherits a RAM-test residue and then
    free-runs one shared stream across modes and sessions. The playable host uses
    seed zero by default for repeatable testing; `--seed N` selects another
    repeatable stream and `--seed random` supplies one host-random initial word.
    No path may reseed at attract, level, or fake-exit setup.
55. **Performance labels name their measured interval.** A render-duration
    metric times raster composition and host blitting directly; frame cadence
    from a 60 Hz limiter is not render cost. Keep either measurement in the
    immutable host snapshot and outside modeled game/video memory.
56. **Timed input effects transform the consumer word.** Poison dizziness
    decrements its timer, then in normal play remaps only the active-low direction
    nibble through ROM 0x4A4FA using `frame_counter & 0x30`; buttons and stored
    hardware input remain unchanged, and the last timer frame is already clear.
57. **Special movers own their wall responses.** The thief/mugger generic probes
    find the wall, but `thief_move_engine` owns the one-pixel perpendicular
    flank nudge. Player screen gates likewise compare the live MOB anchor against
    the literal 0x7000/0x7400 hardware windows, not a host-side sprite-box inset.
58. **Synthetic scenarios are test inputs, never evidence.** Declarative `.gsc`
    mazes may reproduce a mechanism through normal game-side writers and suggest
    a ROM/MAME investigation, but no behavior observed only in a synthetic layout
    may enter `FIDELITY.md`, `doc/`, or the book as an original-game fact. Label
    synthetic fixtures and results explicitly; promote a conclusion only after
    ROM execution, MAME, or direct disassembly independently establishes it.
59. **Secret eligibility is copied at level setup.** Zeroing
    `secret_possible_counter` during live play does not retroactively arm the
    maze: `maze_new_level_setup` must copy the current header trick into
    `secret_trick_id`, followed by the normal solo-party cancellation. A forced
    invitation needs a stable valid `secret_player`; disable the ordinary task so
    later exit checks cannot replace it, then let the ordinary exit status and
    `show_level_start_screen` consume it.
60. **Secret hint text is many-to-one.** The ROM's invitation hints deliberately
    reuse strings across distinct objectives. Diagnostics and documentation must
    identify the objective from its numeric maze-header ID and consuming
    predicates, not infer behavior from `TRY TRANSPORTABILITY`, `WATCH WHAT YOU
    SHOOT`, `DON'T GET HIT`, or `DON'T BE GREEDY`. Even apparently plain English
    can be weaker or stricter than the actual progress-byte test.
61. **Fixed-width ROM strings retain their spaces.** Leading and trailing spaces
    can be layout data, especially when OS large text gives a space a two-cell
    advance. Transcribe the complete pointed-to record and use the caller's
    actual text routine; do not normalize labels before writing alpha RAM.
62. **Secret exits are generated from challenge targets.** Mazes 115/116 store no
    exit. Their level-setup arm must use task code 0x50–0x5D to select a generator
    type from ROM 0x57056, replace matches with exit markers, clear the other
    eligible generators, and turn ordinary monsters into typed hidden potions
    after the ordinary exit-position scan. Generated exits remain absent from
    that table.
63. **Post-decode setup draws keep ROM order.** Playfield texture RNG is consumed
    inside maze construction before the shared trap rotation and adaptive-food
    draws. `TrapsRandom` rotates all type-10/11/12 identities by one common
    `getrandom(3)` result; above level six, non-secret mazes then designate one
    authored food as picture 0x277B. Initialize random-wall cursors in the same
    setup pass, not on their first gameplay call.
64. **Addressed names are contracts.** A one-to-one Python routine, modeled RAM
    field, or literal ROM table uses the address-associated name from
    `doc/07_function_index.md` or `doc/05_data_reference.md` (with normal
    constant casing). Different names are reserved for explicit representation
    boundaries: merged/decomposed routines, class-scoped fields whose owner
    makes a prefix redundant, and polarity-normalized or host-only views. Record
    those exceptions rather than silently inventing a second name.
65. **Level and maze are independent state.** `levelnum_current` drives depth
    gates, probabilities, and modulo difficulty tiers; `mazenum_current` selects
    a stored layout. Only levels 1-5 have a fixed relationship. Host direct-start
    controls must not silently turn a requested level into `maze = level - 1`;
    an exact-maze reproduction carries its level separately.
66. **Contest result setup erases the editor row.** Before drawing `REMEMBER YOUR
    SECRET CODE`, `secret_name_entry_update` writes 29 opaque blank glyphs over
    the winning player's old name row. The result screen must be a fresh
    alpha-RAM transaction, not text layered over the editor.
67. **Contest codes are self-contained adjudication records.** The fixed dash
    separates six ROM-alphabet symbols. Positions 0/2/5 authenticate the
    space-insensitive submitted name; positions 1/4/6 encode the prior maze,
    low trick nibble, and challenge nibble. Verification needs only name plus
    code, not separately remembered game state.
68. **Name-entry controls bypass the OS ASCII map.**
    `name_entry_draw_large_char` manually writes the four alpha glyph words for
    backspace and hyphen. In particular, ASCII `'-'` maps to large-font index
    zero through the generic OS table and looks like `0`; contest-code output
    must use the dedicated `0x7C/0xFE/0xFC/0x7E` control quad.
69. **Hidden alpha RAM is still shared RAM.** The thief route grid at
    `0x905054` is the byte view of alpha columns 42-63 for 24 rows.
    `maze_show`/`maze_hide` clear those columns and therefore clear both route
    nibbles. A separate Python representation must receive the same game-side
    write or stale escape paths survive across levels.
70. **Scratch aliases retain their side effects.** Secret-room entry stores the
    winner's keys in `monster_spawn_probability_bonus` (0x90405F) and potions
    in player 0's key byte (0x90405A), then performs indexed inventory clears
    and the normal spawn-bonus update. Preserve that instruction order and read
    the same physical bytes on payout; standalone “saved inventory” fields are
    not behaviorally equivalent.
71. **Simulation SLIP windows wrap before lookup.** `main_move_monsters` masks
    both vertical scroll endpoints with `0x1F0` and indexes the biased
    `priority_bucket_heads_tail` view. A wrapped culling rectangle is
    insufficient: the depth-chain start/stop arc must also wrap or visible
    monsters near row zero never receive turns.
72. **The thief fights through ordinary monsters and generators.** Contact with
    object types 18–45 latches `thief_direction + 1`, resets the shared
    animation/contact counter, and advances the fight cycle once per thief
    frame. After the counter passes 15, the ROM spawns an impact and removes the
    blocker. Do not treat a non-solid monster cell as inert occupancy.
73. **Deletable trap walls are level-setup mutations.** LFLAG3 bit 4 removes one
    randomly selected type-7/8/9 wall group and its type-10/11/12 trigger;
    bit 5 removes the selected group and the next cyclic group. These draws run
    after exit selection and use `maze_place_object_types`, including the
    LFLAG4 `TrapsLocal` visibility gate, so MOB records and
    playfield descriptors must change together.
74. **Level flags have every consumer they reach.** A flag can affect setup,
    simulation, video RAM, and presentation independently. In particular,
    `level_splash` writes LFLAG notices and consumes speech/RNG state; LFLAG1
    bits 2–3 mirror placement even though their historical names mention
    monster families; and LFLAG2 bit 7 both hides walls and changes
    destructible-wall damage. An implementation is incomplete until all
    address-proven consumers of the bit are represented.
75. **Tagged playfield hits choose impact geometry.** `shot_impact_spawn` receives
    either a MOB slot or a `0x400`-tagged playfield collision. Preserve that tag:
    the tagged arm positions the sparkle from the live projectile and uses the
    normalized wall cell only as its depth key. Masking it into a MOB identity
    copies unrelated fixed-channel coordinates.
76. **Dynamic picture-only MOBs are invalid state.** For slots 32-1023, a nonzero
    picture with no object type/state plus an incomplete position or no depth
    membership cannot come from a ROM MOB writer. Creation and movement publish
    the complete record transaction. Remove that modeled-RAM remnant before
    collision; never hide its sprite or ignore it only in rendering.
77. **Generic vertical boundaries inspect the proposed V word.** `mob_probe_up`
    and `mob_probe_down` do not reject the top/bottom slot rows unconditionally.
    Their signed/unsigned V tests permit the last pixels and seam response before
    returning `0x400`; actor-specific movers must pass the proposed live V word.
78. **Thief arrivals and successful escapes poof.** Both `main_start_thief`
    deployment and the return-to-start escape arm call `tport_cycle_start` before
    continuing or clearing the live visitor. The actor and the fixed effect MOB
    are separate game-side records.
79. **Thief cell anchors are four pixels left.** Deployment computes H as
    `slot*0x800 - 0x200 + palette`, the same `cell_x*16 - 4` anchor used after
    thief transport. Preserve that offset through movement and cell handoff;
    centering the sprite on the raw cell origin shifts its visible corridor path.
80. **Host controls stop at the cabinet input boundary.** Keyboard, gamepad, or
    another host device may compose the existing active-low
    `player_input_raw` word, but must not bypass the ROM-shaped debounce,
    direction lookup, button-edge handling, or gameplay consumers.
81. **Host audio starts after the sound latch.** The simulation owns
    `sound_play`, its busy/holdoff ring, and the ordered accepted-command stream
    in `sound_log`. A playback harness may consume that stream but must not
    replace producers or feed completion back into game state. Static playback
    still interprets sound-board control bytes: speech is serial and
    priority-queued; commands 0x21/0x2F/0x39 stop 0x20/0x2E/0x37; 0x3C fades
    0x3B; and 0x41 fades treasure music 0x3D-0x40.
82. **Type-7 sounds arbitrate per physical channel.** Preserve every command's
    channel/priority records. Equal priority replaces the old logical member;
    higher priority suppresses lower members, which continue and may resume.
    In particular, slow-motion end cue 0x38 has priority 9 on YM channel 8 and
    suppresses loop 0x37 at priority 8 with 30 frames left; 0x39 removes the
    loop at zero. A mixed static WAV can preserve command ownership and complete
    suppression, but cannot separate a multi-channel recording's stems when
    only some physical channels lose arbitration.
    Admission is record-by-record through 30 logical slots: a full pool may
    reclaim only the lowest-priority member of the requested physical channel,
    and rejection abandons the remaining chain suffix. Fading members retain
    channel ownership until their ramp actually finishes.
83. **Level survivors are not new joins.** Ordinary level handoff
    0x4823C-0x4828A calls `player_start_inner`, restores status, redraws the
    panel, and clears trick progress. It does not call `player_join_finalize`,
    replay join effects/speech, or reset join-owned player fields.
84. **Speech gating belongs to each ROM call site.** Spoken sentences, welcome,
    low-health warnings, power announcements, and the thief's taunt suffix call
    `sound_speech_play` and honor game-settings bit 11. Character grunts used by
    poison, damage, and death deliberately call ordinary `sound_play`; do not
    classify a command as gated merely because the asset contains a voice.
85. **Composite audio phrases keep their producers and order.** A new player
    gets the character join effect before `WELCOME`/name speech. A power grant
    speaks name, `NOW HAS`, and power name; reduced text skips the first two,
    while speech-disable skips all spoken parts. Poison and death draw from the
    character's random voice group before their dialog/transition effects.
86. **Host options use cabinet settings when one exists.** Reduce Text is
    `game_settings` bit 10. With nonnegative `game_mode`, it selects the
    alternate first-encounter bank before speech lookup; only record zero exists,
    so other encounters emit no speech, box, chime, or pause. Negative attract
    modes retain the full bank. Any retained dialog hold is 120 rather than 150
    frames. Follow the signed branch at 0x4C4E0-0x4C4F4; do not infer mode
    polarity from the word “attract.”

87. **Transition cancellation tears down every owned record.** Killing a thief
    during its private transporter transition removes the destination placeholder,
    unlinks the fixed slot-29 sparkle MOB, and parks the shared counter before
    starting the independent death poof. Clearing only the actor or timer leaves
    impossible video-list state behind.
88. **Signed timers can encode a cooldown phase.** `player_damage_sample_update`
    counts positive values down to a sample and negative values up toward zero.
    Damage commentary sets -600; only its later zero crossing resets the sample
    count and resumes 60-frame windows.
89. **A maze-header trick is not necessarily the live objective.** Setup copies
    the header only when the pacing counter is zero, and the common start tail
    then cancels trick IDs 0x0F-0x11 for a solo party. Diagnostics must distinguish
    header metadata from the armed `secret_trick_id`.
90. **Equal-priority type-7 sound insertion is destructive per channel.** A
    higher-priority member merely suppresses a lower one, but an equal-priority
    arrival removes the old member. Thus slow-motion 0x37 alone leaves seven
    treasure-music members, while poison-potion break 0x1D replaces all eight and
    command 0x39 cannot restore them.
91. **Host shortcuts enter the requested lifecycle stage.** A level skip that is
    meant to show `LEVEL n` must commit the next rotation position, park survivors
    in between-level status, load the maze behind the alpha curtain, and leave the
    normal presentation timer to reveal and spawn them. Calling the expiry tail
    immediately is a different shortcut.
92. **Host playback and pacing are outside modeled time.** Muting static WAVs must
    not suppress sound producers or accepted `sound_log` bytes. Removing the host
    60 Hz wait must still execute exactly one complete game update and one
    presentation per loop; it accelerates frame-denominated arcade time relative
    to wall time rather than changing any game timer or cadence constant.
    Uncapped execution disables host playback while preserving sound production.
93. **Level setup resets visitor scheduling before maze construction.**
    `maze_new_level_setup` clears slow motion, writes -1 to
    `thief_enter_time`/`thief_victim`, and clears `thief_current_pos` before
    decoding or placing the next maze. A stale zero timer must never deploy at an
    old start location in the new MOB table. Reset Python's `thief_mob_slot`
    representation alias with the canonical word; do not compensate later with
    divergent-slot cleanup or dump self-healing.
94. **Benchmarks name nested host boundaries and do not perturb the cabinet.**
    A performance batch may time input/event sampling, one complete `tick`,
    game-raster composition/blit, presentation through display flip, and the
    enclosing host iteration, but must state that raster is inside presentation
    and presentation is inside the loop. Run without the wall-time limiter,
    playback, or external EEPROM writes while preserving modeled sound
    production, literal frame counters, and one complete game update per sample.
    Stress phases enter through normal game-side level/display setup; they do
    not manufacture renderer-only content.
95. **Marker placement is not picture-zero MOB creation.** `mob_place_tile`
    handles EXIT and other floor-level marker types by writing picture `0x8001`
    directly, with no depth-chain membership. Preserve that producer distinction:
    a picture-zero `mob_create` call both links a record that the ROM leaves
    unlinked and makes an occupied marker look free to movement callers.
96. **Projectile ownership gates item side effects.** A monster or dragon shot
    can remove a destructible potion and play its break sound, but the
    `d3 >= 4` branch skips slow motion, dialogs, flash, and `potion_player`;
    only player shots activate potion magic. Do not infer a secondary effect
    from item removal or sound alone.
97. **Door fronts are directional, not flood fills.** `main_open_doors` probes
    one next cell per live channel and turns left at every accepted junction
    picture, regardless of its neighbors. Mirroring can therefore change how
    much of a connected door opens. Keep the original fixed turn, picture-range
    gates, and channel order; removing door MOBs does not restamp survivors or
    rewrite the floor underneath them.
98. **Door geometry is live picture state.** `pf_isdoor` classifies picture
    ranges and rejects reserved row zero, not a logical/type label. An isolated
    horizontal door tests wall geometry at its left/right ends; a vertical one
    tests above/below. A redrawn junction can become straight. Preserve the
    parallel picture/H/V selector and the exact per-end predicate rather than
    treating the picture as cosmetic.
99. **A level rewind restores a completed level instance.** Host checkpoints
    capture after player placement, random pickups, and visitor scheduling,
    retaining full modeled memory, RNG, synthetic event progress, and the device
    image. A fresh MOB table distinguishes a new level even when its number or
    layout repeats. Never regenerate the maze, call setup on restore, or treat a
    resumed mid-level dump as a level start. Restore into independent memory and
    keep external EEPROM files isolated from the abandoned timeline.
100. **Shared score awards consume a word, not an unbounded integer.**
     `player_add_score_with_mult` (0x5214C) takes the low unsigned word of the
     prepared base, multiplies by the bonus word, adds with 32-bit wrap, and sets
     only the score redraw latch, even for zero. Shot callers first multiply
     damage by the target factor; narrowing after all three factors is different.
101. **Transporter lookup misses are past-the-end IDs.** `tport_find_id`
     (0x4E7C0) returns the matching one-based index or `count + 1` on exhaustion,
     including one for an empty table. Zero belongs to other callers' corner/no-pad
     state. The ROM searches a stored ordered position table; the port's existing
     live-MOB-derived representation is not independently validated by sharing
     the lookup implementation.
102. **The demo is game code, not a script.** The attract demo replays recorded
     input through the ordinary game. Never add a `game_mode == DEMO` branch the
     ROM does not have; when a recording stops reproducing, compare against the
     MAME capture in `traces/mame/demo-state/` with the carried attract state
     (seed 0xBFE6, transporter cycle 4/1/2, forcefield 5/6) and fix the first
     divergence. `test_demo_follows_the_mame_capture` pins the result.
103. **`player_try_move` returns a step word, not a displacement.** Each axis
     clears its active-low bit only when its probe resolves clear (except a left
     pass-through, 0x41F9A) or it shoves another hero. Wall retries, nudges and
     movable-wall pushes move the hero silently, and the walking picture and
     counter follow the word, not the position.
104. **Doors gate on the probe's separations.** Every probed record leaves its
     signed and absolute dH/dV in 0x904024-0x90402A, and `mob_collision_test`'s
     door arm (0x522D8) passes them to `shot_onscreen_check` with 0x5C0/0x4C0
     against the door's open-side state bits. Outside that box the hero walks
     on; inside, the tile interaction opens or blocks. Do not open or block a
     door at the plain 0x7C0 probe overlap, and give test doors the side bits
     `pf_door_draw_xy` would (10 horizontal, 5 vertical).
105. **Level setup ends by clearing managed slots 1-29.** The row-zero wall
     fill reaches the shot, effect, popup and animation slots; 0x43D16-0x43D7E
     zeroes their picture words (only) on every level load. Channels test the
     picture, so skipping the clear launches phantom lobber rocks.
106. **A dead hero's slot becomes an object.** With no keys it is a
     strongest ghost generator at the hero's position; with keys it is a KEY
     pile whose state is the count. Never just clear the slot, and read a KEY
     record's state as a pile size when it is collected.
107. **A transporting hero resolves what it lands against.** After the
     move milestone the four public probes run from the landed hero and every
     overlapping record is collected or, if unhandled, deleted (0x50BB8,
     0x50C7A). It is positional overlap, not a sweep of the neighbouring
     cells, and it happens at the milestone, not when the transport starts.
108. **Shot depth keys come from the shot's own words.** The re-key and
     `player_create_shot` use `((H+8)>>4, 31-((V+8)>>4))`; monster shots and
     dragon breath are created with H+12. Do not route these through screen Y,
     and link a player shot when it is created.
109. **A monster's picture changes only at the ROM's write sites.** Many paths
     keep the old picture, so never refresh after a dispatch. Each site names
     its bank: `monster_update_anim_tile` is the walking bank alone, whatever
     flags the creature carries. See doc/04 §3.3.
110. **`frame_overflow` is set only by level setup and level entry, on purpose.**
     The arcade sets it whenever a frame outlasts a field, which depends on how
     long the 68000 took. Level setup and the pass that puts heroes into a level's
     start are modelled, because MAME shows both every time: the demo capture, and
     replays of piloted games (``tools/mame_replay.py``), where setup lasts some 34
     fields and entry two. Other late frames are not, and that is a decision, not
     an open bug. They are predictable: counting the cycles each pass executes in
     the harness and running them through a frame-timing model reproduces MAME's
     flags on 94.8% and 99.3% of passes in two deep windows (S-244). But gauntpy
     runs without the ROM, and a cheap stand-in for the cost, such as a count of
     live objects, fails where it matters, in crowded rooms. Only a per-routine cost
     model would do, it would still miss about one crowded pass in twenty, and it was
     judged not worth building. So crowded frames never throttle generators or sound
     here, though on the arcade a busy deep level holds its generators off most of
     the time. gauntpy's response to the flag does match the ROM's (``--follow``,
     S-242). The VBLANK-driven colour pulsing, which counts fields, not passes, is
     the same kind of difference.
111. **The OS's operator statistics are not modelled, on purpose.** Nothing in the
     game reads the session histogram that `_player_dies` skips (OS API 0x19C,
     called only at 0x46AB8): it feeds the operator screens gauntpy does not have.
     The same goes for the coin bytes cleared at 0x469A0-0x469B6, since gauntpy credits
     each coin at once and has no partial credit to lose, and for the boot check at
     0x430B0, which compares the operator's settings word with the game's copy
     when gauntpy holds only one. `games_played_counter` is modelled, because
     it resets the high scores.

112. **A matching seed does not prove a matching level.** Level setup's draws can swap with no
     change in their number, so the final seed agrees while every cell has the wrong art. The
     order is the ROM's: the header's mirror draw, the splash, the level-6 countdown, the decode,
     floors, walls, then the start cell. `tools/level_load_check.py` compares the playfield too.

113. **The first hero to press decides the level, not just the join.** A continue or free play
     reloads the level, a paid new game does not, and neither runs `thief_setup`. See
     `session._handle_start_press`, which follows 0x484A8-0x486E2 arm by arm.

114. **A write needs a ROM writer.** Before gauntpy clears, reloads or redraws something, find the
     instruction in the ROM that does it, at that point. Tidy-looking resets were the commonest drift the RAM
     comparison found (S-228, S-229): an inventory redraw at an exit, a treasure count cleared at every level
     load, a low-health latch cleared at a death. ``tools/ram_widths.py`` and the cross-reference scan in it show
     every instruction that touches an address.

115. **Widths and strides come from the instructions, not from values.** ``move.w`` writes two bytes and the
     index scaling gives an array's stride; a run's values cannot tell a word from a long when the word beside
     it stays zero. ``doc/05_data_reference.md`` records them, ``tools/ram_widths.py --check`` holds
     ``tools/ram_map.py`` to the code, and a note in ``state.py`` is only a pointer to them.

116. **Keep the ROM's encodings, not private ones.** A value gauntpy stores in a different form from the ROM
     has to be converted at every crossing, and a crossing that only tests the value has no conversion to
     find. The monsters' and heroes' old compass, two steps from the ROM's, hid a demon range gate that
     tested the wrong axis once the values changed (S-259). Directions use the ROM's compass, 0 = up
     (``test_game_logic_keeps_one_compass``). Hero records have type 0 (S-257), and positions use the
     native V word (S-256). A word kept in another form cannot be compared either: the thief's transport
     counter hid a per-level reset the ROM never makes until it was kept as the ROM keeps it (S-261), and
     ``tools/ram_map.py``'s UNCOMPARED list is where the rest of such words wait.

## Investigation workflow

1. Reproduce the reported behavior with the smallest deterministic scenario.
2. Fix that behavior and its tightly coupled causes first. Do not start a
   whole-codebase audit unless the user requests one or the work is an explicit
   audit batch.
3. Verify in tiers, matched to what changed. While iterating, run the targeted tests
   and the flights that exercise the change. Before a commit, run the complete gauntpy
   suite (about 30 seconds in parallel through pytest-xdist; ``-n 0`` runs it serially)
   and ``tools/check_all.py --affected``: the ROM comparisons and standing flights that run
   the ROM routines the change models (``tools/affected.py``, from the coverage
   ``tools/rom_coverage.py`` recorded per flight and per check), plus the checks with no
   recorded coverage, such as the MAME demo comparisons. A change to the harness, the
   pilot, or code the map cannot place selects them all; one outside game code selects none,
   but a flight with no recorded run always flies. ``--game-only`` sets a harness change aside
   when it is known to leave the existing flights as they were, such as a new pilot mode.
   After changing the pilot, re-record with ``rom_coverage.py all``. ``--flights 50`` flies every
   standing flight regardless, with the checks, in about nine minutes; ``rom_coverage.py all`` runs the same through
   ``check_all.py --coverage``, recording as it goes, in about eleven minutes. Both keep to the ``GAUNTPY_JOBS``
   budget (``tools/jobs.py``), a quarter of the CPUs by default.
4. Record terse source/ROM findings while working. Update `doc/`, `book/`, and
   `ISSUES.md` once per completed batch instead of repeatedly during iteration.
   For the book, revise the affected explanation as a whole; do not append
   correction histories, captured port failures, or maintenance instructions.
   Keep host usage in its dedicated gauntpy chapter and follow `book/OUTLINE.md`.
5. Commit the completed, verified batch at the end of the turn. Do not include
   ROMs, local EEPROM/NVRAM, other untracked files, or generated traces.
6. To ask what a routine does in one exact situation, run it:
   `tools/rom_exec.py` executes original routines under Unicorn on a `GameState`,
   `tests/test_rom_execution.py` pins the results, `tests/test_rom_movement.py` enters each hero-movement
   routine at its own address, and `tools/rom_xcheck_plugin.py` compares every hero move the suite makes
   (`-n 8`: its workers' results go into one report). Every call should match (S-288, S-311). Treat a mismatch as a
   lead, since it runs a snapshot of RAM, not the machine.
   `tools/rom_sweeps.py` runs every object type through movement and the arrival scan, transports
   onto exits by pad and by Transportability, transports bound for a cell another hero is arriving at,
   movable walls pushed into exits and transporters, the camera following parties across the seams,
   the four ray marches among close neighbours, hits worth more than a hero's health (forcefields,
   monster touches, the damage sample), and the dragon's choice of hero with its head below the edge.
   Game logic takes positions as native words: `tests/test_coordinate_boundaries.py` keeps screen-row
   conversions (`vpos_y`, `screen_y`) out of it, but for the display uses it names. `tools/dragon_walk.py` runs the dragon through waking, hits, stuns
   and potions. `tools/thief_walk.py` walks the thief through real levels, a poor hero's mugging among them,
   over the seams too, and squeezes it round corners onto cells heroes are transporting to.
7. To see behaviour the attract demo does not show, poke it: `tools/demo_compare.py`
   and `tools/mame_demo_trace.lua` write the same RAM change at the same iteration in
   MAME and gauntpy, let both play on, and report the first difference. This is real
   arcade behaviour with no input scripting or new mazes, and a capture takes a minute
   or two. Add a mode for each new question.
8. To see the whole game, fly it: `tools/game_run.py --pilot 3 --warp --frames 40000
   --seed 4` runs the ROM and gauntpy in lockstep from a cold boot, with heroes walked
   to exits, items and monsters, and stops at the first difference. Every difference is
   a lead into the code that made it, and the frames after it are contaminated.
   `--coins 2 --rich` rations the coins, so heroes die, enter initials and play again.
   Heroes also walk to keys, doors and movable walls. `--settings` and `--pricing` set the
   operator's word and free play on both sides from boot. `--dragon`, `--secret`, `--stall`,
   `--powers`, `--walls` and `--thief` steer toward the dragon, secret rooms, walls turning to exits,
   carried powers, movable walls, and the thief in deep mazes with transporters (heroes shoot it, take
   the pads with the stick held or let go, and carry Transportability through the transport tricks).
   `--potions` heroes drink potions in a fight, beside the dragon too, and run low on health.
   `--shoot` heroes shoot items, food and movable walls as well as monsters. `--hoard` heroes carry
   eleven keys and potions of the twelve allowed, the Wizard with Repulse; `--shove` pushes movable walls
   toward exits, firing down the line; `--tricks` favours the tricks with arms no flight had reached and
   plays each (a corner into a secret wall on 4, supershots at food on 5, invulnerability on 8, the
   dragon on 9, potions on 12); `--rooms` wins a secret room each level and plays its task, carrying keys
   through doors and shooting secret walls open; `--edges` now and then leaves a hero a few points among
   IT, forcefields and thieves, and with `--coins` presses buttons and directions in attract and starts the
   games counter at 2,000; with `--pricing 0` (free play) it also holds the heroes back for 15,000 frames,
   so its presses walk attract's screens, leaves a hero in character select now and then until it times
   out, and leaves the last hero 1 point while a message box is up; `--seam` flies to deep levels, which wrap, and walks the hero a thief chases up
   over the row seam, logging where the thief goes; `--lose`, once every hero is in play after frame 3,000,
   leaves hero 2 with no position, as the thief can, and stops forced exits; `--it` flies to the mazes
   with two or more IT monsters, gives the heroes keys for the doors in the way, and walks them into IT.
   `mame_replay.py --follow`
   carries such position pokes across. `--tricks` warps
   each level to a maze whose secret trick is then live, and the heroes collect and shoot by turns.
   With no `--pilot`, attract runs untouched, through the demo, its messages and the legend pages. Besides the records, text, colour and playfield, every frame compares
   the game RAM in `tools/ram_map.py` once the first hero is placed. `tools/mame_replay.py` replays a
   flight on MAME; `--from N` starts MAME from the harness's RAM at frame N, and `--follow` feeds
   MAME's frame_overflow back into the harness and gauntpy after each pass, comparing all three; `--dump N`
   compares MAME's game, alpha and colour RAM with the harness's after pass N, naming each word that
   differs and saying when MAME ran late before it. `tools/check_all.py --flights 50` flies all fifty standing flights.
   `tools/rom_coverage.py all` flies them recording which game-ROM blocks run, with the other checks
   run alongside under `GAUNTPY_ROM_COVERAGE` (every `rom_exec` machine then records too), all in one
   process budget through `check_all.py --coverage`, and reports the
   routines and branches nothing reaches: the places no comparison has looked. Blocks no play can run,
   and blocks only the real machine runs (OS entries, interrupts, the EEPROM, the sound board, the main
   loop's edges), are listed in the tool with the reason for each, and counted apart.
9. `tools/python_coverage.py` asks the same of gauntpy's code (S-312). A `--flights 50` run records which statements
   of `gauntpy.game` run beside the ROM, in the flights, the checks and the tests that execute it, and fails on any
   none ran that `PYTHON_COVERAGE_REVIEW.csv` gives no reason for. Code it names is either code the ROM does not
   have, to be removed, or a branch to compare by writing the state into RAM (`tests/test_rom_unplayed_code.py`).
   A reason is for the rest. It counts statements run, not results compared.

## Implementation boundaries

`gauntpy.game` owns the ROM/game routines, modeled RAM, literal data, and
video-memory writers. Host startup, clocks, diagnostics, persistence backends,
and rasterization remain outside it. Imports and monkeypatch targets use
`gauntpy.game.*`; there are no root game-module aliases or legacy
`gauntpy.subsystems` package. Import defining owners even for cross-subsystem
calls; those calls are normal ROM dependencies, not an architectural violation.

The EEPROM model consumes `EepromStorage`, never host paths or JSON. Bare
states use independent memory devices; the host binds a file device before
cold boot or live stepping. Read-only and isolated policies suppress external
writes, not the ROM countdown or accepted device writes. New state dumps
preserve the exact device image in a separate envelope and restore it to
memory without reading the current external save file.

`game/subsystems` separates player lifecycle/items/transport/movement,
monster movement/shooting/spawning, projectile collision/damage, and
level-transition/treasure/secret-room families. Animation and name entry retain
their own modules. Public generic MOB probes, private player probes, and monster
ray marches remain distinct. Shared routine owners include `player_input`,
`level_state`, `monster_state`, `monster_contact`, `shot_state`, and
`shot_effects`. Extracted families do not import their orchestration facade.
The original subsystem modules retain explicitly listed public identity
reexports; private helpers are not compatibility APIs. The legacy
`players.player_exit_sequence` optional-argument adapter remains separate from
the actual `level_transitions` routine. Individual bodies and calls stay
ROM-shaped. Shared literals have one `*_data` owner where needed.
`game/playfield.py` owns `pf_replace`; `score.py` owns shared score awards;
`player_transport.py` owns transporter ID lookup.
Keep current defining owners in the source-local crosswalk below; retain
behavioral coverage evidence and caveats in `ROM_FUNCTION_AUDIT.csv`.
Never use a file move to rewrite algorithms or merge distinct ROM branches.

Every named Python function has source-local `# ROM:` provenance metadata before
its first decorator or definition. Cite catalogued game/OS callable entries,
not an arbitrary interior instruction, table, or callee. Mark extracted bodies,
merged bodies, and adapters explicitly; Python-only helpers, infrastructure,
and unresolved mappings have no invented address. The bidirectional
`FUNCTION_CROSSWALK.md` and CSV views are generated by
`python tools/rom_crosswalk.py --write`; `--check` rejects missing metadata or
stale output. A one-to-one correspondence is not a new fidelity proof. Imported
reexports and assignment aliases do not create additional implementations.

`test_game_dependencies.py` guards defining-owner imports and prevents reverse
facade dependencies; `test_game_package_architecture.py` fixes the public
compatibility allowlist rather than exporting every future extracted helper.

`tools/rom_callgraph.py` compares the calls each routine makes with the calls its
Python functions make, through the `# ROM:` metadata: the ROM's graph is kept in
`ROM_CALL_GRAPH.csv` (`--write-rom` rebuilds it with radare2), and every call one
side makes and the other does not has its reason in `CALL_GRAPH_REVIEW.csv`.
`test_rom_callgraph.py` fails on a new difference, and on a reason whose
difference has gone. A new difference is a change in shape: bring the code back
to the ROM's, or record why it differs; `--why ROUTINE CALLEE` shows the Python
path behind one. `--order` lists the routines whose direct function makes its
calls in another order than the compiled ROM's, by address: straight-line code
should keep the ROM's order, where arms laid out differently are only shape.

`maze_rom.py` owns ROM acquisition and the gex stamp adapters; `game/maze.py`
owns decoding, setup sequencing, random selection, and native memory writes.
A maze's record stays raw bytes (`ptr_maze_data`) until `maze_decode` unpacks it
straight into the MOB table, as the ROM does: there is no decoded copy to
consult. Acquiring a maze record must succeed before a level reset mutates state. The explicit
ROM-free `reset_and_load_level` failure path returns false without partial
setup; errors during game-side setup are not swallowed.

`game/alpha_memory.py` owns synchronization between alpha words and the live
44-byte route rows. Glyph, rectangle, and thief route writers use that
boundary; the two serialized representations are not independently owned RAM.
Keep unused route-stride padding unchanged, and do not rebuild either view
when restoring an exact historical snapshot.

## Deterministic scenarios

`gauntpy-scenario` provides reusable traces for:

- `level1`
- `level7-seam`
- `forcefields`
- `dragon-range`
- `demo-playback`
- `close-combat`

Use these before writing an ad hoc reproduction. Save disposable output under
`traces/scenarios/`, which Git ignores.

`gauntpy-scenario run path/to/repro.gsc` and
`gauntpy-play --scenario path/to/repro.gsc` load declarative synthetic 32x32
fixtures documented in `scenarios/README.md`. They use normal MOB, maze, and
playfield writers, support a small allowlisted event vocabulary, and carry
their complete normalized source and hash into F4 state dumps. Their
**synthetic** provenance is part of every trace/dump and must remain visible.

## MAME traces

Whenever an investigation needs MAME:

1. Search `traces/mame/` for a reusable capture first.
2. Save the Lua script, raw trace, and local metadata under
   `traces/mame/<scenario>/<timestamp>/`.
3. Metadata must record MAME version, driver, ROM hashes, exact command,
   watched addresses, initial RAM writes, input script, and frame convention.
4. Keep the trace for future comparisons, document conclusions in the normal
   references, and **never commit the trace files**.

See `traces/README.md` for the local workspace convention.
