# Appendix: Bugs in the original game

Every program of this size ships with mistakes, and reading this one
closely turns up several. They are collected here because they are
easy to mistake for rules: a player who notices one of them is seeing
the shipped game behave exactly as its code says, not a fault in their
own memory or in a particular machine.

Each entry says what a player can see, what in the program causes it,
and whether gauntpy, the Python reconstruction of Chapter 17,
reproduces it. gauntpy reproduces the original's behaviour by default,
bugs included, because a faithful reconstruction is the point; the
exceptions say why.

Calling something a bug is a judgement about intent, which the code
alone cannot settle (Chapter 18). The entries below are ones where the
code contradicts itself, reaches past the data it means to use, or
gives a result no player could be expected to want. A short list of
oddities that may well be deliberate follows them.

## The fourth player's extra punch

Close combat deals a base amount of damage taken from a table by the
hero's class and the Extra Fight power: two for the Warrior and
Valkyrie, one for the Wizard and Elf, a point more with Extra Fight.
To that the game adds a small random amount, from a second four-entry
table. That second table is looked up by the hero's *player position*,
not by class. Its only nonzero entry belongs to the fourth position,
so whoever plays from the fourth set of controls gets up to one extra
point of hand damage, whichever class they chose, and an Elf played
from any other position never does.

In the original Gauntlet each position was a fixed class, the fourth
being the Elf, so a table indexed by position and one indexed by class
were the same thing. Gauntlet II lets any position choose any class,
and this one lookup was not changed to match. That reading of its
history is an inference from the table's shape and the earlier game,
not something the code records.

gauntpy reproduces it.

## Inventory borrowed in a secret room

When a hero wins a secret room, the game sends that hero in
empty-handed and gives the keys, potions and super shots back on the
way out. It has nowhere set aside for the keys and potions, so it
borrows two bytes that already have jobs. The keys go into the
generators' spawn bonus, the value every generator adds to its chance
of producing a monster. The potions go into the first player's key
count. Both choices have consequences.

While the winner is in the room, the generators there spawn faster by
the number of keys the winner brought in. A coin dropped into the
machine during the room, which ordinarily lowers that bonus by one,
lowers the winner's stashed keys instead: each coin costs a key.

The first player's key count, the red player's, is overwritten with
the winner's potion count. If someone else won the room, red's own
keys are lost, and when the winner comes out red is left holding the
winner's potion count as keys. If red won the room, it is worse: the
game stashes red's potions in red's own key count and then empties
that same count to send red in empty-handed, so red comes out with no
potions at all.

On the way out the panel is not redrawn, so it goes on showing the
room's counts until something else redraws it.

gauntpy reproduces all of this.

## The thief that falls off the bottom of the maze

On a maze that does not wrap vertically, a thief escaping along the
bottom row can try to squeeze round a corner downward, one row below
the last. The game works out that cell without folding it back into
the maze, and if the memory it reads there happens to be empty, it
files the thief's transport marker in a cell that does not exist.
Every part of the thief's record then lands one table further along
than intended: an unrelated sprite takes the thief's picture and
position, the number that picks the next treasure room is overwritten,
and so are the flags that remember which first-time messages have
already been shown. The thief then carries on from that impossible
cell.

This is rare: it needs the escape route, the maze and the empty word
to line up. One of the reconstruction's scripted games found it.

gauntpy does not reproduce it. It keeps the cell inside the maze, and
from that moment the two programs differ. Reproducing it would mean
letting the reconstruction's tables spill into one another and into
unrelated variables, as the original's memory does; the reconstruction
records the case instead.

## Looking past the edges of the maze

Several routines compute a cell one or two steps away without
checking that it is still inside the maze, and read whatever memory
lies there.

- The dragon tests the cells in front of it before it moves. Below the
  bottom row those cells lie past the table of pictures, in the table
  of positions, whose values are almost never the wall marker, so the
  dragon finds its way open and can head off the bottom of the maze
  toward a hero.
- Deciding whether to squeeze round a corner, the thief reads the
  route arrow two cells ahead. Above the top row that cell number is
  negative, the arrow it reads comes from an unrelated table, and the
  thief's decision depends on it (Chapter 11).

gauntpy reproduces both: it reads the same unrelated memory the
original does.

## The IT label that disappears

When the IT monster touches a hero, the curse passes to that hero and
the panel shows "IT" against them. The game first wipes the old
holder's label, then writes the new holder's, but skips the writing
when the new holder is already IT. A hero tagged a second time keeps
the curse and loses the label, and the panel says nothing until IT
passes to someone else.

gauntpy reproduces it.

## Walls that vanish but stay drawn

On levels whose walls give way at the first shot, the shot removes the
wall from play but nothing repaints its square. The wall stays on the
screen, and heroes and monsters walk through what still looks like
brick until something redraws that spot (Chapter 10).

This could be intended as a hazard of those levels, but the ordinary
destruction of a wall does repaint the floor, so it reads more like an
omission. gauntpy reproduces it.

## Oddities that may be deliberate

- Poisoned food does not count against the "Go On a Diet" objective,
  so a hero can eat it and still qualify. The game counts ordinary and
  random food but not poisoned (Chapter 13).
- After level 999 the level number goes back to six, not one, and the
  rules that depend on the level start again from there (Chapter 9).
- The maze and drawing code test for a level 9999 that nothing can
  reach, which reads like a leftover preview mode (Chapter 18).

### Source notes

- Hand combat: base damage from `0x5B7D4` by class and Extra Fight;
  the random term from `0x5B7E4`, `{0, 0, 0, 2}`, indexed by player
  number at `0x523E4–0x523F6`; see
  [game subsystems](../doc/04_game_subsystems.md), §4.2.1, and the
  [data reference](../doc/05_data_reference.md).
- Secret-room stash: `main_start_game` at `0x482E6–0x4832C` copies the
  winner's keys to `0x90405F` (the spawn bonus), potions to `0x90405A`
  (player 0's keys) and super shots to `0x905F6D`, then clears the
  winner's counts; `show_level_end_bonus_screen` adds them back at
  `0x4D86E–0x4D8A0` without redrawing the panel. The generators read
  the bonus at `0x40F76`, and `coincheck` lowers it at `0x42C30–0x42C38`.
- The thief past row 31: `corner_squeeze_geometry`'s thief arm at
  `0x5001C–0x50094` and the record writes that follow; the corrupted
  words are `0x904018` (`treas_mazerand_num`) and `0x90487E`
  (`dialog_once_flags`). Reproduced by `game_run.py --pilot 2 --tricks
  --seed 815` at frame 27261; see the
  [reconstruction's issue log](../gauntpy/ISSUES.md), S-236 and S-246.
- Reads past the edges: the dragon's probe at `0x53FEC` and `0x54000`;
  the thief's look-ahead at `0x4E860–0x4E886`, read through
  `0x5103E`. Issue log S-234 and S-236.
- The IT label: `0x4967A–0x496C2`, with `player_it_label_set`
  returning early at `0x45872–0x4587A`. Issue log S-239.
- Vanishing walls: `wall_crumble`'s first branch at `0x5305C–0x53098`.
  Issue log S-238.

[Previous: Reading the ROMs](18_reading_the_roms.md) |
[Contents](README.md) |
[Next: Glossary and source map](appendix_glossary.md)
