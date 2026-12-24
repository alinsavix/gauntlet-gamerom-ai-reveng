# 11. The thief's trail

The warning arrives after the important decision. Before a thief appears,
the game has selected a victim, remembered where that player stood, and
begun recording where they went next. The little figure entering behind
the party is not surveying the dungeon and deciding which route looks best.
It is reading a route that a player has been writing.

Imagine leaving a room, turning down a corridor, and taking a transporter.
You have put walls and a considerable distance between yourself and the
place where you started. A visitor arriving there later nevertheless follows
you. When it catches you, it turns around and leaves with something valuable.
The apparent intelligence includes both finding you and knowing how to get
away.

Those journeys have different authors. You supply directions for the
pursuit; the pursuer supplies directions for its escape. The game packs
both into the same bytes.

## Who is worth robbing?

The thief's idea of wealth is not the number on the score display. Its
target calculation adds up carried advantages:

| Possession | Contribution to target wealth |
|------------|-------------------------------|
| Extra shot power | 1,000 |
| Extra speed | 700 |
| Extra shot speed | 500 |
| Extra magic power | 300 |
| Extra armor | 200 |
| Extra fight power | 100 |
| Each potion | 3 |
| Each key | 2 |
| Current score multiplier | Its numerical value |

The first six entries are present-or-absent powers. Extra speed contributes
700 once, not 700 for each frame it helps you move. A multiplier of three
contributes three, including the ordinary baseline of one.

Consider this invented party, with all three heroes active:

| Player | Carried possessions | Wealth |
|--------|---------------------|--------|
| Red | Speed, three potions, two keys, multiplier 3 | 700 + 9 + 4 + 3 = **716** |
| Blue | Shot power, one potion, no keys, multiplier 2 | 1,000 + 3 + 2 = **1,005** |
| Yellow | Speed, armor, two potions, four keys, multiplier 1 | 700 + 200 + 6 + 8 + 1 = **915** |

Blue is the target. Red could have the highest score and Yellow the most
health without changing that result. Health matters to whether someone is
an eligible living player, but its amount is not another term in this
valuation. Character class is not a term either.

The large separation between powers and supplies has a practical effect.
A handful of extra keys cannot compensate for the difference between
having shot power and having no upgrade. The inventory that makes Blue
effective against strong monsters also makes Blue interesting to the thief.

Selection fixes a player number and an old location. It does not continually
transfer the pursuit to whoever happens to become richest while the visitor
is on its way. The game can now watch one person's movement and build one
useful trail.

## The delay is time to leave a trail

First the level has to qualify for a visit. The scheduling roll compares
the level number divided by eight, discarding the fraction, against a random
integer from zero through seven. Levels six and seven cannot win; levels
eight through fifteen win one time in eight; sixteen through twenty-three
win two times in eight. From level sixty-four, the roll always succeeds.
Treasure rooms are eligible. Secret challenge rooms are not.

Winning this roll does not put the thief beside you immediately. The game
saves the target's cell, then calculates an arrival delay using the target's
score and coin count. This is a second meaning of wealth, distinct from
the inventory sum that chose Blue.

For an ordinary maze, the calculation can be written as:

```text
W = min(15, (score >> 13) / recorded_coins)
D = 50 - (min(level - 6, 100) >> 1)
arrival frames = (20 - W + random_integer_below(W + 10 + D)) * 60
```

*Explanatory notation for the ROM's integer arithmetic. Division discards
the remainder; shifting right by thirteen divides by 8,192.*

Give our Blue player a score of 196,608, earned on three recorded coins,
at level 38. The score first becomes 24, then the division by three gives
`W = 8`. Depth contributes `D = 50 - 16 = 34`. The random bound is therefore
`8 + 10 + 34 = 52`, allowing values zero through 51.

Suppose the draw is 17. The resulting delay is
`(20 - 8 + 17) × 60 = 1,740` frames, about 29 seconds at the nominal frame
rate. Across all possible draws, this example ranges from 720 to 3,780
frames: about twelve to sixty-three seconds. These are calculated examples,
not timings from a captured game.

At level 106, the depth term reaches zero. With the same score and coins,
the range narrows to twelve through twenty-nine seconds. Depth removes
some possible waiting time; it does not remove the base wait. A player
whose scaled score is zero still has a twenty-second minimum on an ordinary
maze.

Treasure rooms use a shorter branch: the score term is capped at five,
the base is ten, and both the depth term and random range are smaller.
The visitor can be part of a hurried collection run rather than something
that invariably arrives after it is over.

Throughout the countdown, the victim is already writing directions.
Deployment uses the saved *old* cell, not the player's current cell.
If something occupies that cell, or stands within about a cell's width of
it, the visitor waits another five seconds and tries again. An arrival
effect then accompanies a further sixty-frame entrance pause.
By the time pursuit starts moving, it has a journey to read.

Leaving the level ends the hunt. If the victim walks out through an exit,
a visitor still counting down never arrives, and one already in the maze
turns for home.

## Two drawings of the same corridor

Here is a small invented route. It is a schematic, not a stored maze or
an original-game capture. Rows increase downward; A is the saved start.
P and Q are transporter pads. D is the clear landing cell to the right
of Q, and the victim finishes at E.

```text
PLAYER-WRITTEN PURSUIT

      A → B                 Q → D
          ↓                     ↓
          C → P                 E

      Transporter link: P ==> Q

VISITOR-WRITTEN ESCAPE

      A ← B                 Q ← D
          ↑                     ↑
          C ← P                 E

      Transporter link: Q ==> P
```

*The two patches of floor are spatially separate. Ordinary arrows belong
to cell routes. Transporter
connections and landing directions also need separate pad records.*

When the player leaves A for B, the movement handoff writes “east” at A.
Leaving B for C writes “south” at B. Leaving C for P writes “east” at C.
These instructions live at the places being left. They answer the
pursuer's question on arrival: which way did the victim go from here?

Now let the thief follow. When it reaches B from A, it records “west”
at B in the escape route. When it reaches C from B, it records “north”
at C. These instructions live at the places being reached. They answer
the later question: which way takes me back?

Neither write has to destroy the other. A byte contains eight bits,
and half a byte—a *nibble*—is enough for one of eight directions plus
an empty marker. The pursuit occupies the low nibble. Escape occupies
the high nibble.

The direction numbers go clockwise: north is zero, east two, south four,
west six, with diagonals between them. Storage adds one, reserving zero
for an unwritten entry. Once the thief has followed our player through
B and C, their bytes can look like this:

| Cell | High nibble: escape | Low nibble: pursuit | Packed byte |
|------|---------------------|---------------------|-------------|
| B | West: 6 + 1 = 7 | South: 4 + 1 = 5 | `0x75` |
| C | North: 0 + 1 = 1 | East: 2 + 1 = 3 | `0x13` |

Reading B during pursuit selects the five, subtracts one, and obtains
south. Reading exactly the same byte during escape selects the seven
and obtains west. Changing a mode bit changes which route is visible to
the movement code. It does not launch a search for an exit.

The two writers also have different overwrite rules. A player's later
departure replaces the low nibble. The visitor fills the high nibble
only if it is empty and it is not already escaping. Revisiting a junction
can therefore change the pursuit instruction without erasing the earlier
way back. This is local memory, not a chronological recording of every
step everyone has taken.

## Directions in the invisible columns

Where would you put those two maps? The game uses memory belonging to the
text display.

The text layer has storage for sixty-four character columns, but only
forty-two are visible. Each character descriptor is a two-byte word.
The remaining twenty-two words provide forty-four bytes per row that can
hold information without printing it over the maze.

The route starts in those hidden columns. Twenty-four rows supply 1,056
bytes, enough for a byte for each of the world's 1,024 packed cell numbers.
The storage rows are forty-four route bytes wide even though the maze is
thirty-two cells wide. These are two different arrangements of the same
numbered entries, not a forty-four-column dungeon.

For example, assign B above the maze coordinates row four, column five.
Its packed cell number is `4 × 32 + 5 = 133`. Divide 133 by 44: the quotient
is three and the remainder one. Its route byte is thus in storage row
three, one byte after that row's hidden-column start. Adjacent maze cells
usually occupy adjacent bytes, but crossing a storage-row boundary has
no visible significance in the dungeon.

The display's level-show and level-hide operations clear the hidden words.
That also clears both route nibbles. A new maze does not inherit directions
through walls that belonged to its predecessor.

One look-ahead reaches past the edge of the grid. Deciding whether to
squeeze around a corner, the thief reads the arrow two cells ahead, and the
game computes that cell without folding it back into the maze. Above the
top row the cell number is negative, and the reader, treating it as a large
positive number, fetches a byte from an unrelated table elsewhere in
memory. The thief's decision then depends on that byte.

The bottom edge has its own version. A route step down from the last row
names a cell past the end of the maze, and the routine that turns two
cells into a heading counts that cell as one row further down rather
than folding it back to the top. On a maze that does not wrap vertically,
a thief escaping along the bottom edge therefore keeps heading down into
the edge, where it is simply stopped, instead of turning back up the screen.

A maze that does wrap from top to bottom has the opposite trouble. A hero
who walks up off the top row reappears on the bottom row, but the trail
records that crossing as a step up from the top row, toward cells that
belong to the game's shots and animations rather than to the maze. The
thief cannot step there, so it waits on the top row for as long as the hero
stays away. The [appendix of bugs](appendix_bugs.md#the-thief-that-cannot-follow-over-the-top)
shows it on MAME, together with a stranger accident of the thief's: a hero
whose transport lands in the thief's cell
[loses its place in the maze](appendix_bugs.md#a-hero-lost-where-the-thief-stood).

The memory reuse is compact, but the stronger economy is in the work being
done. Player movement already knows the old and new cells. Recording one
direction there is cheap. Pursuit later reads one direction instead of
reconstructing how those cells were connected.

An absent instruction does not cause the thief to search the maze.
The route reader keeps its previous direction when an entry is empty or
invalid. A useful pursuit therefore depends on the earlier scheduling
and trail-writing sequence. Its apparent knowledge was accumulated before
the warning, not invented when an obstacle appeared.

## Carrying the route through a transporter

An ordinary arrow cannot describe the jump from P to Q. Pointing northeast
would merely send the thief into whatever lies between them.

When the victim transports, the game records the destination pad's identity
and the direction from that pad to the landing cell. In our example, the
forward link says P leads to Q, and the landing information says to step
east from Q into D. The pursuit byte at D then supplies the next ordinary
move, south toward E.

The thief checks the learned connection when it reaches P. A valid pad
link and usable landing space let it enter the shared transporter animation.
This is still movement through the actual world: a remembered destination
is not permission to overlap an obstructing occupant.

Its approach supplies another piece of information. The thief came to P
from C, so the return-side step-off points west from P. On escape it can
reach Q from D, use the reverse pad connection to P, and emerge toward C.
That step-off side at P is written only by the thief's own trip through
P. A thief whose own chase did not go through P is sent there all the
same, and the original then misreads the blank side; the
[appendix of bugs](appendix_bugs.md) tells where it comes out.
The high-nibble arrows then take it north to B and west to A. The arrow at
C is the last one the outbound thief writes, at the moment it leaves C for
the pad, pointing back the way it came; the pad itself gets none.

Arriving, the thief puts its own placeholder on the landing cell,
replacing whatever was there. That includes a hero standing on it: until
the hero moves or transports, the hero's cell shows the thief's blank
marker. A monster that runs into it is stopped rather than counted as
touching a hero, and another hero who walks into it starts a fight with
the thief instead of shoving a friend: the game tells heroes apart by the
colour their records carry, and the marker carries none of theirs.

That division explains why there are both cell directions and pad records.
The cell map tells a walker what to do next on continuous floor. The pad
record tells the transporter which discontinuity belongs to the journey
and which adjacent cell continues it. Together they connect a route that
neither representation could express alone.

Reaching the recorded start on the return journey provides the normal
successful getaway. The visitor disappears with a transporter-style
effect. It need not find the exit the players are using. The first time
it gets away with something, the victim sees `FIND STOLEN ITEM ON NEXT
LEVEL`.

## Fast does not mean unstoppable

![Thief and mugger artwork side by side](img/ch12_thief_mugger.png)

*ROM-derived downward-facing artwork, rendered side by side for comparison.
This is an illustration of the variants, not a captured encounter.*

The ordinary thief's speed is `0x200` in the game's position units; the
mugger's is `0x180`. There are 128 such units per pixel:

| Walker | Straight-line request before movement restrictions |
|--------|----------------------------------------------------|
| Ordinary Warrior or Wizard | 1, 2, 1, 2 pixels over four updates |
| Ordinary Valkyrie | 1, 2, 2, 2 pixels over four updates |
| Ordinary Elf | 2 pixels per update |
| Mugger | 3 pixels per update |
| Thief | 4 pixels per update |

The heroes alternate whole-pixel steps as described in
[Chapter 3](03_four_players.md). The visitor's movement can shorten its
nominal step to reach a cell-centering position rather than overshooting.
These requests exclude speed powers, pauses, collisions, and diagonal
components; they are not measured average speeds through a maze.

Even so, simply running away along a straight passage is not much of a
plan. In an idealized constant-speed comparison, ignoring centering and
other restrictions, a thief gains two pixels per update on an ordinary
Elf. A 32-pixel gap would close in sixteen updates. The mugger's nominal
one-pixel gain would take thirty-two.

Those calculations isolate the speed advantage, not guaranteed contact
times. Actual steps can be shortened; the route may turn; the bodies may
meet before their reference positions coincide; an obstacle may consume
updates. Being slower than the thief does not make the mugger's nominal
step slower than an unenhanced hero's.

An ordinary monster or generator blocking the visitor can start a short
fight. A shared animation counter advances, and after it passes fifteen
the contact path removes the blocker. A crowded corridor can delay the
thief without reliably imprisoning it.

Shooting brings a different response. The dodge check looks for a hero's
shot coming straight at the thief: in flight, heading opposite to the
thief's direction, and within fifteen pixels of its line. It is not a
simulation of every projectile's future path. Finding that particular
threat starts a dodge and temporarily switches which route the thief
follows; the routine remembers the shooter and direction so it can end
the dodge when the shot is gone or changes direction. A mugger never
dodges.

The escape information is therefore useful even before a successful
theft. It gives the visitor somewhere to retreat from an aligned attack.
An arrow down the corridor remains dangerous, but the target need not
continue obligingly toward it.

When a shot does land, it kills a thief at once. A mugger survives the
first ordinary shot, and that shot makes it faster: it runs at the
thief's four pixels per update from then on. The second kills it. A
supershot needs only one.

## What the loot actually contains

Contact turns pursuit into escape and chooses the loss. The first theft
in a game shows `KILL THIEF TO RECOVER STOLEN ITEM`, and the first
mugging `KILL MUGGER TO RECOVER FOOD`. Permanent powers
take priority, in the same descending order used by their wealth weights.
Our Blue player loses extra shot power.

The carried reward is important: stealing a power gives the thief an
ordinary potion pickup, not a hidden potion encoding that particular
upgrade. Killing it does not automatically restore Blue's shot power.
The loss and the recoverable object are different things.

Without a permanent power, the thief compares three times the potion
count, twice the key count, and the current multiplier. A strictly largest
category wins. If those comparisons leave a tie, it prefers potions when
any are present, then the multiplier, then keys. It takes one potion or
one key, not the entire inventory of the winning category.

For example, two potions, one key, and multiplier three produce weights
six, two, and three. One potion is stolen; the multiplier stays three.
With no potions, one key, and multiplier three, the multiplier wins
instead. It becomes one, and the carried object becomes a score bag with
a base value of `3 × 500 = 1,500`.

That bag is compensation in points, not a multiplier-restoring power.
Someone collecting it with multiplier two receives 3,000 points through
the ordinary score-addition rule. A different hero can collect it.

The game keeps only one bag value for the whole level, and killing the
thief overwrites it whatever the thief was carrying. With Blue's potion in
its sack, the value becomes zero, and any other bag on the level is then
worth nothing. [Bugs in the original game](appendix_bugs.md) follows that
through.

Kill the visitor and its carried object drops at the death location.
The killer also receives a separate base 500-point bounty through their
current multiplier. A moving exit that lands on the visitor removes it
too, but pays no bounty, and the exit claims the cell where the loot
would have dropped, so that loot is simply gone. If the visitor escapes, the game saves the loot for
placement on the next eligible level instead. It chooses a candidate
cell and steps through alternatives until it finds empty, non-reserved
space; secret rooms are excluded. The returned potion, key, food, or bag
is a floor object that still has to be reached.

The mugger makes the distinction especially plain. It removes 100 health,
clamping the victim at zero, and carries wholesome food. Someone else
can eat that food. Even successful recovery does not rewind time, undo
intervening damage, or reserve the meal for its original victim.

Each variant has one successful-theft allowance per level. The allowance
is spent when it steals, not when it finishes escaping. Killing a thief
after the loss prevents that getaway but does not undo the used allowance.
Killing one before theft leaves the allowance unused and permits another
scheduled visit. Once both thief and mugger have stolen, scheduling stops.

The trail, the loss, and the reward thus belong to different stages of
the encounter. You can interrupt one stage without reversing the others.
The useful question on hearing the warning is not just where the thief
is now. It is what route you have already supplied, what it stands to
take, and where you might intercept its return.

### Source notes

- [Game subsystems](../doc/04_game_subsystems.md), §§4.7 and 9:
  wealth, scheduling, trail ownership, movement, dodge, and returned loot.
  Numerical checks here follow `thief_target_calc` (`0x4DFF6`),
  `thief_timer_set` (`0x4E4D8`), and `thief_steal_from_player` (`0x4E1FE`)
  in the game ROM. The theft priority masks are at `0x5B62E`.
- [Game subsystems](../doc/04_game_subsystems.md), §23.4, and
  [data reference](../doc/05_data_reference.md), §1.16: nibble storage,
  saved positions, and carried-item fields. The setters/readers at
  `0x50FD2–0x51078` divide cell numbers by 44; transporter route writers
  are at `0x4E684` and `0x4E73A`.
- The look-ahead cell is built unmasked at `0x4E860–0x4E886`; the reader's
  `divu.w`/`adda.w` at `0x5104A–0x51054` then lands 0x1780 or 0x1800 bytes
  below the grid, in the MOB link table. The arrow at the cell the thief
  leaves is written at `0x4FCA2–0x4FCD4`, and the placeholder at `0x4FC40–0x4FC9C`.
  The contact test that reads a hero by palette is at `0x4129A–0x412A6`.
  `calc_direction` (`0x510FC`) masks columns but takes rows as a plain
  shift at `0x51144`; seed 605 of `game_run.py --potions` found it.
  Lockstep flights `game_run.py --thief` with seeds 506, 508 and 514 found
  each of these where gauntpy had differed.
- The ROM theft arms store pickup `0x34` for a stolen upgrade or potion,
  `0x35` for a key, and `multiplier × 500 × 64 + 0x30` for a score bag.
  Speed and allowance checks are at `0x4E516–0x4E560`; movement consumes
  the speed at `0x4EA36` and clamps centering steps at `0x4EB28–0x4EB68`.
  A hero's shot is resolved at `0x4B784–0x4B80A`, with the mugger's extra
  speed added at `0x4B7F0`.
  Arrival tests the start cell at `0x4DEFA`; the victim's exit calls
  `thief_exit` at `0x52C58`, and a moving exit removes the visitor at
  `0x5297E`. The three messages are shown from `0x4E40A`, `0x4E274` and
  `0x4EC0A`.
  Escaped-loot
  placement is at `0x44166–0x441A6`.
- [`thief.py`](../gauntpy/src/gauntpy/game/subsystems/thief.py) provides a
  readable reconstruction of these mechanisms, not independent
  confirmation of them. Diagrams and numerical situations above are
  illustrative; no new execution capture is implied.

[Previous: The living maze](10_the_living_maze.md) |
[Contents](README.md) |
[Next: Fighting the dragon](12_fighting_the_dragon.md)
