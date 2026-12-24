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
gives a result no player could be expected to want. Two that no player
can run into come near the end, and a short list of oddities that may
well be deliberate follows them.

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
not something the code records. Chapter 3 meets this table among the
other differences between the classes.

gauntpy reproduces it.

## Fireballs that borrow a hero's super shot

Monsters' shots can hit other monsters, and when one does, the game
works out the damage much as it does for a hero's shot. The last step
asks whether the shooter holds a super shot, which makes any hit worth
three, enough to destroy any monster outright. Super shot charges are
kept as four bytes, one per hero, and the question is asked with the
shooter's number. Heroes are numbers 0 to 3; demons' fireballs are 4 to
7 and lobbers' rocks 8 to 11, and nothing stops them being asked too.
Each reads a byte past the heroes' four.

For the demons' fireballs those bytes are not empty. The second
fireball reads where the last secret room's winner had their super
shots kept during the room, which nothing clears afterwards. The third
and fourth read the screen's vertical scroll position: the third finds
it nonzero almost everywhere in the maze, the fourth whenever the
screen is scrolled an odd number of pixels. Whenever its byte is
nonzero, that fireball hits other monsters, generators and breakable
walls for three. So one demon's fireball can destroy a full-strength
grunt where another demon's only weakens it, depending on which shot
it happens to be and where the screen is scrolled. Damage to heroes
uses a different table and is not affected. Chapter 4 tells this from
the demons' side.

gauntpy reproduces it.

## Inventory borrowed in a secret room

When a hero wins a secret room, the game sends that hero in
empty-handed and gives the keys, potions and super shots back on the
way out (Chapter 13). It has nowhere set aside for the keys and potions, so it
borrows two bytes that already have jobs. The keys go into the
generators' spawn bonus, the value every generator adds to its chance
of producing a monster. The potions go into the first player's key
count. Both choices have consequences.

While the winner is in the room, the generators there spawn faster by
the number of keys the winner brought in. On the way in the game also
makes its usual once-a-level adjustment to that bonus for a party with
a high score per coin (Chapter 8), and the adjustment lands on the
stored keys: the winner comes out with that many extra keys. A coin
dropped into the machine during the room, which ordinarily lowers the
bonus by one, lowers the stored keys instead, so each coin costs the
winner a key. The bonus is not put back afterwards. From then on the
generators work with whatever the winner's keys came to, not the bonus
the party had built up before the room.

The first player's key count, the red player's, is overwritten with
the winner's potion count. If someone else won the room, red's own
keys are lost, and when the winner comes out red is left holding the
winner's potion count as keys. If red won the room, red's potions are
stored in red's own key count, which the game then empties to send red
in empty-handed, so those potions are gone. On the way out the game
hands red's keys back first and then adds red's key count as the
potions, so red comes out with as many potions as keys, plus any
potions found in the room.

The routine that hands the counts back does not redraw the panel. Nobody
sees that when the hero leaves by the exit, because the whole panel is
rebuilt a moment later. When the room's time runs out instead, the room's
counts stay up until the next level's start screen.

gauntpy reproduces all of this.

## Generators that a rich party sends back to normal

At each new level the game raises the generators' spawn bonus by the
party's score per coin, in units of 16,384 points (Chapter 8). The
bonus is a single byte, so it can only count to 255, and the additions
are never limited. A party that keeps a high score per coin pushes it
past that, and it wraps round.

Two quirks decide what that does. Past 127 the byte reads as negative,
but the game adds it in a way that leaves a negative bonus giving the
level's maximum spawn rate, so nothing changes yet: the generators
were already at their limit. Past 255, though, the byte comes back
round to a small number, and the generators drop to their ordinary
rate for that party size and difficulty. They climb again as the bonus
builds up, so a long, rich game sees the generators slacken now and
then for no reason a player could see.

gauntpy reproduces it.

## A shot near the top edge mistaken for the dragon

When a shot near the top edge of the maze strikes a wall, the game
looks up what kind of thing it hit in a table that has no entry for
that spot, and reads whatever lies just past it. Three of the words
there can look like the dragon. Two are distances the shot's own check
has just stored. The third is the frame counter, which looks like the
dragon for about seventeen seconds in every eighteen minutes.

When it does, the hit goes through the dragon's extra check. That
check resets two clocks every time it runs, whoever fired: the one
that eventually opens every door by itself, and the one that
eventually turns every wall into an exit (Chapter 10).
Firing at the top wall at the wrong moment therefore postpones both.
If the shot also overlaps where the dragon's head last was, it is
passed on as a hit on the dragon.

gauntpy reproduces it.

## A bounce in the top corridor

When a shot moving diagonally meets a wall, the game decides which way
it bounces by looking at the cells beside the wall and one row over.
The routines for shots moving down and to the left or right never look
at the row above the maze's top row, which is not maze at all but
holds the game's records of shots and effects; they count it as open.
For a wall on the top row the bounce is therefore worked out as though
there were open space above it, and a shot bouncing in the top
corridor can leave the wall at a different angle from the same bounce
lower down.

gauntpy reproduces it.

## Monsters that aim at nothing

A monster about to shoot works out where its target is and turns that
way. When no hero is in sight, because every hero is invisible or
gone, the routine skips the step that stores the target's position but
still reads it, so it aims at whatever an earlier routine happened to
leave in that memory. Several different leftovers have been seen, the
commonest reading as a target far below and to the right. Only the way
the monster faces is affected.

A second mistake follows from the first. Having chosen a target, the
game asks whether that hero is repulsive, in which case most creatures
turn and run. With no target it asks the question of the memory just
before the first hero's powers, which holds the cell of a monster that
threw a rock some time ago. Depending on where that monster stood, a
whole crowd can turn its back on a hero who is not there.

gauntpy reproduces the second mistake. It does not follow the leftover
memory of the first one exactly: it always uses the commonest, which is
the one place where it knowingly approximates the original.

## Landings that overlook a hero across the edge

A transporter sets a hero down on a free cell beside the destination
pad, and refuses a cell when another hero is standing too close to it,
so that two heroes do not end up on top of each other. The test
measures that distance without allowing for the edges of the maze. It
skips heroes above the top row and below the bottom one altogether.
At the left edge it goes wrong in another way: the position of a cell
in the first column works out below zero and wraps round to a very
large number, so a hero standing right beside the cell is measured as
far away. Near the edges a transported hero can therefore land
overlapping another hero. Chapter 10 describes the same test from the
transporter's side.

gauntpy reproduces it.

## The thief that falls off the bottom of the maze

On a maze that does not wrap vertically, a thief on the bottom row,
chasing or escaping, can end up heading off it. The routine that tells the thief
which way to go keeps columns inside the maze but not rows, so a thief
whose route points below the bottom row is told to go down,
toward a row that does not exist.

From there it can try to squeeze round a corner downward, one row
below the last. The game works out that cell without folding it back
into the maze, and if the memory it reads there happens to be empty,
it files the thief's transport marker in a cell that does not exist.
Every part of the thief's record then lands one table further along
than intended. An unrelated sprite takes the thief's picture and
position, and two of the game's own variables are overwritten. Which
two depends on the column. In the first game that showed this, they
were the number that picks the next treasure room and the flags that
remember which first-time messages have been shown. In others, at the
left edge, one was the number of the maze being played: maze 9 became
maze 15,360.

What happens next varies. Of the eleven games that have shown this, the
original carried on regardless in four, all at the left edge, for the
minute or so it was watched. In the other seven it froze, and restarted
itself in the way told under "The blank Death that stops the game".
There are two ways it can come to that, both through the list that
strings all the game's records together:

- **The list leads back to itself.** The impossible cell goes on the
  end of the list, but the list has room for only ten bits of a cell's
  number, and this one needs eleven. Cell 1,034 is read as 10, and
  record 10 is a monster's shot. With that shot in the air, in the
  middle of the list, the end of the list leads back to the middle. Two
  games did this. One froze a third of a second after the thief set
  off, the other after two frames.
- **The list is lost.** When the thief has landed it walks back over
  the edge, into a cell of the reserved row at the top. Taking the
  impossible cell off the list leaves the game believing that the list
  has nothing on it. The search that moves the monsters is then
  looking for a place to stop that it can never reach. In three games
  this came four-fifths of a second after the thief set off.

At the left edge the list can be lost in a quieter way. The cell the
thief walks back into there is cell 0, and 0 is how the list marks its
own end, so the whole list goes at once. The search copes with a list
that has nothing on it, and the game plays on. It freezes when the next
record is put on the list, because the search now has somewhere to
start but still nowhere to stop. Two games froze this way. In one, the
record was a Lobber's shot, two-thirds of a second after the list was
lost. In a third game a monster taking a step happened to bring the old
list back with it, after more than three seconds, and nothing froze.

In one of the games that lost the list in the first way, the
overwritten variable was the very count of screen refreshes that the
game uses to notice that it is stuck. The marker wrote 15,360 there,
where 64 is enough for a restart. The main program happened to set the
count back to zero before the next refresh looked at it, so the restart
had to wait for the real freeze.

MAME freezes on the same frame as the original program in six of the
seven. The seventh froze only with the original program run on its own,
three seconds on.

All this is rare: it needs the thief's route, the maze and the empty
word to line up. Eleven of the reconstruction's scripted games have
found it, ten of them among 10,000 flown to look for differences.

gauntpy reproduces the thief heading down. It does not reproduce the
marker filed outside the maze, or the freeze. Where the memory is not
empty the game has the thief try one cell further on, which is back
inside the maze, at the top, and gauntpy does that every time. From
that moment the two programs differ. Reproducing the rest would mean
letting the reconstruction's tables spill into one another and into
unrelated variables, as the original's memory does; the reconstruction
records the case instead.

## The thief that cannot follow over the top

On a maze that wraps from top to bottom, a hero can walk up off the
top row and come back in at the bottom. The top line of the maze's
grid is not a row of the maze at all: its cells hold the game's shots,
pop-up scores and animations. A hero crossing it keeps its place in
the row below until it reaches the bottom row, and then moves straight
there, so the trail the thief follows says "up" from the top row
([Chapter 11](11_the_thiefs_trail.md) explains how the trail is
recorded).

The thief takes that literally. Its next cell is one of the reserved
cells above the top row, which it can never enter, and it stands on
the top row stepping toward it for as long as the hero stays away.
A thief chasing a hero who has gone over the top waits there,
directly across the seam, and never follows.

![The Warrior on the bottom row, above the band of the reserved top line; the thief waiting on the top row below it](img/appendix_thief_seam_screen.png)

The picture is MAME, playing level 329 of a scripted game. The Warrior
stands just above the blue band, on the maze's bottom row; the band
is the reserved line, drawn but not walls; the hooded thief stands
just below it, on the top row, and stays there. gauntpy does the same.

## A start marker that pays like a thief

Most levels turn their unused hero start markers into floor, but on
levels that keep fake exits the markers stay. To the routine that
handles a hero bumping into things, a start marker looks exactly like
the thief, and a hero who fights one is treated as having killed it:
the hero is paid the thief's 500-point bounty, multiplied, and a puff
of smoke rises from the marker. The marker itself stays, so the next
blow pays again. With no thief in the maze, the routine also deletes
the record for the wall at the maze's top-left corner, which nothing
reads afterwards. This is what the original's code does when it is
run on such a case; it has not been watched on a whole machine.

gauntpy reproduces it.

## An exit that lands on the thief

On levels where the exit moves about, it can arrive on the very cell
the thief is crossing. The game removes the thief, puts down the item
it was carrying, and at once writes the exit over the item. Putting the
item down also enters it in the list the game keeps of everything in
the maze, ordered from top to bottom, and writing the exit over it
wipes out the entry's pointer to whatever comes next.

Everything lower in the maze than the exit is then cut off from that
list. The game starts moving the monsters near the top of the screen,
so with the exit in view, the ones below it should stand still. They
are still drawn, because the display has its own way into the list for
each strip of the maze; only things further along the exit's own row
should vanish. It does not last. The next thing on
the list is the puff of smoke the thief vanished in, and when that is
cleared away, about half a second later, the list is joined up again.
This follows from what the original's code leaves in memory when it is
run on such a case; it has not been watched on a whole machine.

gauntpy reproduces it.

## A thief that comes out of a transporter in the wrong place

When the thief's victim takes a transporter, the game notes the jump:
which pad leads to which, and on which side of the far pad the hero
stepped off. The side to step off at the near pad, for the way back,
is noted only when the thief itself goes through that pad on the
chase.

The heroes may jump about before the thief comes, and a fleeing thief
can be sent back over a jump that was not on its own chase. In the
game where this turned up, the hero had jumped from one pad to another
long before the thief appeared, and the thief's chase used only the
second pad. Fleeing back from it, the thief looked up the first pad's
side, which was blank. The game does not check, and reads a number
from just before its table of steps. The thief comes out five cells to
the right of the first pad, if that cell is open, whatever lies
between. The same game replayed on MAME, which emulates the whole
machine, puts the thief in that cell on the same frame; the cell was
off the screen, so all the players saw was the thief vanishing beside
the pad.

A pad the hero never jumped from is worse still. Fleeing over it, the
thief looks up the far pad and finds no record of one, and the game
reads a number belonging to the animated walls instead, left behind by
the last maze that had such walls, perhaps many levels ago. In the
game where this turned up, that number was zero, and the mugger came
out in the strip along the top of the maze that the game keeps for its
effects, which is not part of the maze at all. It did not stay there:
it walked down out of the strip and carried on.

![The mugger vanishing in a ring of sparks, and stepping out of the strip at the top of the maze](img/appendix_thief_top_strip.png)

*From MAME, level 362. Left: the ring of sparks where the mugger was.
Right: two-thirds of a second later it has come down out of the
green strip, beside the heroes.*

gauntpy reproduces both.

## A hero who leaves a copy behind

A hero with the Transportability power can squeeze diagonally through
the corner of a wall. Like a ride on a transporter, the squeeze is not
instant: the hero fades out where it stands and appears at the other
side about a third of a second later. In one game a hero went into an
exit beside it during that pause. The game started it on its way out
of the level, and then the squeeze finished anyway and put the hero
back in the maze at the other side of the corner.

From then on the game drew the hero's fade-out on the hero the
squeeze had put down, at the far side of the corner rather than in the
exit. When the fade was over, the game removed the picture it had set
up for the exit, but not that one. It stays for the rest of the level,
frozen on the last picture of the fade, a scrap of the hero a few
pixels across, while the real hero waits for the others outside.

![The Elf fading out beside the exit, and the scrap left a quarter of a second later](img/appendix_copy_left_behind.png)

These are MAME frames from level 266 of a scripted game, a quarter of
a second apart, the same corner of the screen enlarged; the camera has
moved between them. On the left the Elf fades out at the far side of
the corner it squeezed through, beside the exit it took; on the right
its panel says it is out of the level, and the scrap stays. The game
replayed on MAME and the two programs run in step agree on every frame
from just before the squeeze lands to two seconds after the fade.

gauntpy reproduces it.

## A hero lost where the thief stood

A hero who transports can land on the cell the thief has just walked
into. The two then share one record: the hero takes it over, and the
thief still counts it as its own. When the thief moves on, it clears
the position of the record it leaves behind, which is the hero's.

The hero keeps its picture, but its position now reads zero, which is
the maze's bottom-left corner. It also loses its colour: the game keeps
a hero's colour in the low bits of that same position word, and knows a
hero by it. What happens next depends on that corner.

- **The corner is a wall**, as in most mazes. The hero vanishes from the
  screen, and the stick no longer moves it; the camera stays where it
  was. Monsters cannot touch it either: one that walks into its cell is
  only blocked, as if by a wall.
- **The corner is open.** On the next frame the game moves the hero's
  record into that corner, since the position says it belongs there,
  and the hero plays on from the far corner of the maze. It still has
  no colour, so for the rest of the level the game treats it as a plain
  object: monsters and other heroes walk into it as into a wall, and its
  own shot, coming back off a wall, ends on it without harming it.

Being a plain object can also end badly. The program, read rather than
seen in a game, removes such a record outright when the thief walks
into it or when a moving exit lands on it, the same as it clears an
ordinary object out of the way.

A hero lost against a wall is not gone for good. The level's escape
clock runs on, and when it runs out, after about six minutes in which
no hero has picked anything up, been touched by a monster or shot the
dragon, the game turns the walls into exits. The lost hero is carried
out through one at once and plays on from the next level. Its health
counts down all the while, so a hero short of health dies first. In
the scripted game the Warrior was lost for five minutes and fifty
seconds, and came back with 833 of its 1,161 points.

With other heroes in the game, the wait can be longer, because their
pickups and fights keep restarting the escape clock. A hero who takes
an exit does not end the level: it waits outside it, with nothing to
do, until the lost hero is freed, and then both start the next level
together. And a hero who transports onto the lost hero's cell sets off
a tangle. The game removes the lost hero's record and creates the
arrival's there, and both heroes then name that one record. In the
scripted game they traded places more than once: one was left lost in
the cell while the other walked on in a record still marked as the
lost one's, so the blows the walker took were charged to the hero who
could not move. The same holds when the walker is the one who runs
into a ghost or a puddle of acid: the hero left in the lost cell takes
the damage, and the ghost's points too.

![The Warrior before the landing, and the same room afterwards](img/appendix_thief_lost_hero.png)

These are MAME frames from level 233 of a scripted game, eight seconds
apart: on the left the Warrior is in the room, just before it lands;
on the right it is gone, and the thief waits beside the place it
landed. gauntpy does the same. Until these games turned up the case,
gauntpy parted from the original here in several ways: its probes
quietly placed any record with no position at its cell, a shortcut for
its tests, and it told a hero's record apart by which hero stood in it
rather than by the record's colour and type, as the original does. The
open corner and the tangle come from games of two heroes flown in step
with the original program and replayed on MAME, where all three agree
for 700 and 2,600 frames. The hero who walks out and waits was seen
only in step with the original program, not on MAME.

## The blank Death that stops the game

Very rarely, the original freezes solid. The picture stops, about a
second later the screen goes black, and the machine restarts, taking
the dungeon and every hero with it.

It takes a long chain of steps to get there, and no single step is
dangerous. Each leaves something slightly untrue in memory, and the
next one trusts it. It was found in a scripted game, on level 208, with
one Warrior at the first player's controls. What follows is that game,
frame by frame, up to the freeze.

### What the game trusts

Chapter 6 describes the two structures involved. Everything in the maze
has a record, and the record's number is its cell: row times 32, plus
column. So the game never has to search for what is in a cell. It looks
at that cell's record, and if the picture number there is zero, the
cell is empty.

The records are also strung into one list, from the top of the maze to
the bottom. Each names the next and the one before. The display follows
the list to draw the screen, and the monsters are moved by following it
too.

The two agree as long as one thing stays true: every record on the list
has a picture. Nothing in the program checks that it does.

### The thief lands on the Warrior

The Warrior has Transportability, and is squeezing diagonally through
the corners of walls. The thief is close behind and follows the same
way, which it can do without any power.

A squeeze takes about three-quarters of a second from the first spark
to the last, and is done in stages:

1. The thief puts a marker in the cell where it will land.
2. A sixth of a second later it saves the number of its own picture,
   takes itself out of the old cell, and counts the new cell as its own.
3. About a third of a second after that, when the sparks have moved to
   the new cell, it puts the saved picture back there.

Before the first stage the game looks for a hero in the landing cell.
It knows a hero by its colour number: 12 for the first player's, up to
15 for the fourth's. But this test turns the thief away only if the
number is *more than* 12. The first player's hero does not count. The
test just before it, on the cell the thief is passing, gets the same
question right.

So at frame 6,024 the thief sets off for cell 149, where the Warrior is
standing, and its marker takes the place of the Warrior's record. That
alone is the bug in "The Warrior who turned grey". This time the
Warrior is already leaving. At frame 6,042 its own squeeze lands it in
cell 215, and it takes the record along, marker and all. The thief now
counts cell 149 as its own, and nothing is there. The third stage puts
the thief's picture in the empty cell, but a picture is all it has: no
position, and no place on the list.

### The thief that is not anywhere

A position of zero is the bottom left corner of the maze, so that is
where the thief starts walking from. It steps down off the bottom
edge, and, because positions wrap round, into the top row.

The top row is not really maze. Its 32 cells have the same numbers as
the records the game keeps for shots, sparks and other effects, and the
thief has walked into record 1, which belongs to the first player's
shot. The routine that moves the shots sees a picture there, takes it
for a shot that is finished, and clears it away. The thief draws
itself again, and is cleared away again.

At frame 6,074 it draws itself for the last time, because it starts to
squeeze through a corner once more. Where a squeeze lands is worked out from the route
the thief is following, not from where the thief is, so this one is
aimed at cell 215. The Warrior is standing there, and once again is not
noticed. One frame later the shot routine clears record 1 for the last
time.

At frame 6,083 the thief reaches its second stage and saves its own
picture number. Its record is blank. It saves zero.

### Death takes the blame

The Warrior is squeezing away again too. It lands in cell 213 at frame
6,088 and takes its record along as before, which leaves cell 215
empty. By frame 6,097 Death has stepped in.

At frame 6,105 the thief's third stage puts the saved picture back in
cell 215. It does not ask who is there. Death's picture number becomes
zero.

![Death beside the ghosts, and a blue and grey block in its place](img/appendix_blank_death.png)

*From MAME, eight frames apart. The Warrior is in the ring of sparks,
squeezing. On the left, Death is the black figure across the wall from
it. On the right Death is the blue and grey block: the first scraps in
the graphics chips, which is what picture zero looks like.*

Death is still there. It has a type, a position and a place on the
list, and the display draws it, as scraps. But any routine that asks
whether cell 215 is empty is now told that it is.

### A list that leads back to itself

Ghosts are queueing behind Death, in cells 216, 217 and on. Between
Death and the first of them, the list has the sparks of the thief's
squeeze, which are record 29:

```text
... --> 215 --> 29 --> 216 --> 217 --> ...
       Death  sparks  ghost   ghost
```

At frame 6,114 the first ghost steps forward. Cell 215 looks empty, so
it may. To move a record, the game first adds the new cell to the list.
The routine that does so has a guard against adding a cell twice: if
the cell has a picture, it must be on the list already. Cell 215 has no
picture, so in it goes, a second time.

The routine looks for the two records the new one belongs between. It
passes every record up to 215, and 215 itself, and stops at the sparks.
The new record therefore goes between 215 and 29. It writes:

- record 215: the next is 29, the one before is 215;
- record 29: the one before is 215;
- record 215, as the one before: the next is 215.

The last line undoes the first. Record 215 now names itself as the
next, and the rest of the list can be reached only from further down.

```text
... --> 215 --.        29 --> 217 --> ...
         ^    |
         '----'
```

The ghost takes over Death's record, and Death is gone. Then the
ghost's old cell, 216, is taken off the list, quite correctly. If the
sparks had not been there, that would have saved the game: 215 would
have been the record before 216, and taking 216 away would have pointed
215 at 217 and mended the list. The sparks hid the damage from the one
step that would have repaired it.

Then the second ghost moves up into 216. The game looks for the place
where 216 belongs. It comes to 215, which is too early, and asks for the
next. That is 215, which is too early. The program never gets past this
point.

![The ghosts queueing behind the block, and one ghost with nothing behind it](img/appendix_blank_death_frozen.png)

*From MAME. Left: two frames before the freeze. Right: the picture it
froze on. The block is gone, and the first ghost has its place. The
queue behind that ghost has vanished.*

The frozen picture shows the fault itself. The display follows the same
list, reaches the ghost in cell 215, and is sent back to it, so the
ghosts after it on that row are never drawn. Most things lower in the
maze are still there, because the display has a way into the list for
each strip of the maze, and theirs come in below the loop.

### The other way there

Death does not have to be the one. In another scripted game, on level
191, it was the Warrior itself, again the first player's.

There the thief squeezes through to cell 576, where the Warrior is
standing still, and is not turned away. Its marker takes the Warrior's
record, and when it arrives the two of them share that one record. Then
the Warrior starts a squeeze of its own. A hero's goes through the same
stages as the thief's: save the picture, move, put the picture back.
Seven frames in, the thief is ready to walk on, and takes the shared
record with it. Two frames after that, the Warrior saves its picture
from a cell with nothing in it.

It lands in cell 670 as usual, with the sparks round it, and a third of
a second after saving a zero it puts the zero back, on itself.

![The Warrior's ring of sparks, and a block of colour in its place](img/appendix_blank_warrior.png)

*From MAME, level 191, eight frames apart. On the left, the Warrior is
in the ring of sparks, landing. On the right, the pink and brown block
under the last of the sparks is the Warrior: picture zero again, in the
Warrior's own colours.*

Twelve frames later a Grunt steps up from the row below into what looks
like an empty cell, and the list leads back to itself. This time the
search that never ends is the one that moves the monsters. On the next
frame it comes to the Grunt, moves it, asks for the next record, and
gets the Grunt.

### Why the machine restarts

The cabinet has a watchdog: a circuit that resets the machine unless
the program writes to it several times a second. By itself it would not
have helped. That write is made by the interrupt that comes with every
new picture, sixty times a second, and interrupts still get through
while the main program goes round its loop. An alarm that is kept quiet
by one part of a program says nothing about the rest.

The program has a second safeguard for that. The interrupt also counts
pictures, and the main program sets the count back to zero whenever it
starts another round. When the count gets to 64, a little over a
second, the interrupt concludes that the main program is never coming
back. It jumps to a part of memory where there is no program, nothing
writes to the watchdog any more, and an eighth of a second later the
watchdog does its work. On MAME the restart comes 1.2 seconds after the
last frame, in both games.

### How much it takes

Nearly every step is a place where the program trusted something it
could have checked:

- The landing test overlooks the first player's hero.
- A squeeze saves a picture without asking whether there is one.
- The thief puts the picture back without asking who is in the cell.
- The list takes "no picture" to mean "not on the list".
- The search has no limit on how far it will go.

The first is the root. It is one comparison, "more than" where "at
least" was meant. With that one instruction changed in the original
program, and the same change made in gauntpy, both scripted games play
on for all 30,000 of their frames.

It also takes luck. The thief has to be chasing a hero who plays from
the first position and has Transportability. In the first game it had
to catch the Warrior twice in mid-squeeze, Death had to step into one
particular cell in the quarter of a second that counts, and a ghost had
to be waiting behind it before the sparks died down. In the second, the
Warrior had to start its squeeze in the last sixth of a second before
the thief walked on, and a Grunt had to take its cell. It happened
twice in 10,000 scripted games, nearly fourteen hundred hours of play,
and those games seek out corners, transporters and the thief far more than
people do. Nobody may ever have seen it on a real machine. Anyone who
did would have seen a frozen screen and a restart, and might well have
blamed the power supply.

MAME follows the original program frame for frame to the freeze.
gauntpy does too, and then differs on purpose. It does not act out the
restart: it stops with an error that says the game has locked up, names
the record the list leads back to, and saves the state of the game for
anyone who wants to look.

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
- Cutting a corner on the bottom row of a maze that wraps top to
  bottom, the thief checks that the cell below the bottom row is one
  it may cross. That cell lies past the end of the table of objects,
  among the game's own variables, so what the thief finds there
  depends on the column. In column 3 it is the frame counter, and the
  answer changes as the game runs. In columns 28 and 30 it is part of
  the address of a set of colours, which always reads as something the
  thief may not cross, so there it never cuts the corner.

gauntpy reproduces all three: it reads the same unrelated memory the
original does.

## A countdown left over from the last game

Deep in the dungeon, the voice that counts down the last ten seconds
of a treasure room sometimes lies: it calls the numbers from ten to
six in the wrong order, and then owns up with JUST KIDDING or FOOLED
YOU. The game remembers which of its four wrong orders it is using,
and forgets it when it owns up.

If the last hero dies in the room before that, the game is over with
the trick half played, and nothing clears it. The next game begins as
usual, on level 1. But in its first treasure room the voice starts on
the old trick at once, with the whole time still to run, where it
should be silent until ten seconds are left. Each list holds only five
numbers, and the game does not check, so it reads on through the other
lists. In the scripted game that showed this, the voice begins FOUR,
FIVE, SIX, SEVEN, EIGHT, NINE with twenty-five seconds on the clock,
and calls a number every second until the clock reaches eleven. With
some of the lists it can run beyond them all, and call up lines that
are not numbers. At ten seconds the trick is cleared and the real
countdown begins, with TEN.

![A treasure room with 22 seconds on the clock](img/appendix_leftover_countdown.png)

*From MAME, level 53. The clock says 22, and the program has just told
the sound board to say SEVEN.*

MAME agrees with the original program at both ends: the trick is still
set when the last hero dies, and in the next game's treasure room the
sound board is sent these numbers, one a second. It made gauntpy stop
with an error, until it was taught to read past the list as well.

## The demonstration that goes wrong

Between games the cabinet plays a recorded demonstration (Chapter 15).
Nothing about it is filmed. The game reads a list of joystick moves and
plays them through an ordinary Elf in an ordinary maze, so the Elf has
to start from the same place in the same condition every time.

Throwing a weapon takes a moment. The hero winds up for four frames,
standing still, and then the shot leaves. The game keeps a note that a
throw is under way and how far it has got, and only finishing the throw
clears the note. If a hero dies during the wind-up, the note stays. It
stays through the game over, through the title and the high scores, and
into the demonstration, because nothing that sets those up looks at it.

The demonstration's Elf takes the second position, the blue one. If the
last blue hero died winding up, that Elf begins by finishing a throw
that belongs to somebody else. A shot goes off as soon as the opening
message clears, where normally the Elf does not fire for some
twenty-four seconds. The Elf cannot walk until it has gone, and loses
the first step or two of the recording. From then on every recorded
move is made from slightly the wrong place. The Elf strays from the
route and never reaches the exit, and the demonstration goes on until
its time runs out. Finishing the throw clears
the note, so the next showing is normal again.

The red and green positions can do it as well. Their heroes join the
demonstration late, and if one arrives still holding a throw, the last
part goes astray instead. The yellow position has no hero in the
demonstration, so a throw left there does nothing to it.

The moment is easy to miss: the hero has to die in the first few frames
of a throw, a twentieth of a second or so. But a hero in trouble is
usually one holding Fire. The same leftover shows in play, too. A hero
who dies this way and joins again throws one shot on arriving, without
Fire being pressed.

A blow struck by hand is kept the same way, and nothing clears that
either. Every hero arrives facing down the screen, and a blow left over
is dropped if it points some other way. If the last blue hero died
striking down, or diagonally down, the Elf finishes the blow before
taking a step, loses up to a quarter of a second of the recording, and
misses the exit just as surely. The green position can do it too.

gauntpy reproduces both.

## Dizzy on arrival

Poisoned food and drink leave a hero dizzy for twenty seconds: the
joystick's directions swing from side to side (Chapter 3). Dying clears
a hero's keys, potions, powers and stun, but not the dizziness, and
joining does not clear it either. The clock stops with nobody in that
position, so it does not run down in the meantime.

A hero poisoned to death who puts in another coin comes back still
dizzy, for as long as was left. So does a stranger who joins in the same
position in the next game. The demonstration's heroes use the time up in
the red, blue and green positions, without being steered by it, but it
has no yellow hero, so there the dizziness can wait for hours. Eating
wholesome food or picking up an ordinary potion cures it, as always.

gauntpy reproduces it.

## The bag that says 500 and pays 100

A score bag comes out of a chest, a secret wall, a thief or a dragon.
Picking one up floats a number over the spot. The pictures of the
numbers run 100, 500, 1000, 2000, 3000 and up, and the game chooses one
by dividing the bag's value by a thousand and adding one. That is right
for 2,000 and 4,000. An ordinary bag is worth 100, which gives the
second picture, so it says 500 and pays 100. The first picture, the
right one, can never be chosen. A thief's bag worth 1,500 says 1000.

## The thief who empties every bag

The bag itself records no value. The game keeps a single number for the
whole level, and pays it for whichever bag is picked up. Setting out a
level makes it 100. Killing the dragon makes it 2,000, for the bag the
dragon leaves and for any other.

Killing the thief sets it as well, from whatever the thief was carrying.
If that was a stolen multiplier, the thief's bag gets its proper value.
But a potion or a key has no value to give, and a stolen power is
carried as a potion, so then the number becomes zero. From that moment
every bag on the level says 500 and pays nothing. That includes a
dragon's 2,000-point bag still lying on the floor. Killing a thief who
has not stolen anything makes them all worth 500.

If the thief gets away, the loot turns up on the next level, and the same
thing happens there: a potion or a key makes that whole level's bags
worthless from the start.

Killing the mugger changes nothing, since its food is kept separately.
A party that wants its bags to pay should collect them before
shooting a thief who has taken anything but a multiplier.

gauntpy reproduces both bag bugs.

## The IT label that disappears

When the IT monster touches a hero, the curse passes to that hero and
the panel shows "IT" against them. The game first wipes the old
holder's label, then writes the new holder's, but skips the writing
when the new holder is already IT. A hero tagged a second time keeps
the curse and loses the label, and the panel says nothing until IT
passes to someone else (Chapter 4).

gauntpy reproduces it.

## Walls that vanish but stay drawn

On levels whose walls give way at the first shot, the shot removes the
wall from play but nothing repaints its square. The wall stays on the
screen, and heroes and monsters walk through what still looks like
brick until something redraws that spot (Chapter 10).

This could be intended as a hazard of those levels, but the ordinary
destruction of a wall does repaint the floor, so it reads more like an
omission. gauntpy reproduces it.

## Secret tricks that ask for something other than their hint

A level can carry a hidden trick that earns a secret room, and the
game sometimes shows a hint for it (Chapter 13). Each hero has a
progress count for the trick, which particular events add to or set,
and the exit decides from that count. For several tricks the exit's
test does not match what the hint says.

| Hint | What the exit actually accepts |
|------|--------------------------------|
| DON'T GET HIT (the dragon's trick) | Never being hit by the dragon's fire, as the hint says, but also being hit exactly four or eight times; and not killing the dragon, which fails the trick unless its last shots then hit the killer. Below. |
| GO ON A DIET | The same two-bit test on the food a hero eats: none, four, eight. Poisoned food is not counted at all. |
| DON'T BE GREEDY (one trick for keys and potions, one for treasure) | A count whose lowest three bits are clear: none, eight, sixteen. |
| DON'T HURT FRIENDS | No hero's shot having touched any hero. Harmless hits count, and so does a hero's own reflected shot: the test is made before the game checks the damage or who fired. |
| DON'T USE INVULNERABILITY | A hero who picked up an invulnerability power and was not touched by a monster while it lasted. A hero who never picked one up fails. |
| BE PUSHY | A hero who reached the exit while being shoved into it by another hero. The one doing the shoving does not qualify. |
| WATCH WHAT YOU SHOOT | At least two foods destroyed by shooting them. Any shot will do for ordinary food, and a super shot for the tough kind; poisoned food does not count. The other trick with this hint wants two secret walls shot. The hint reads as a warning, but the tricks ask for the shooting. |
| TRY PUSHING A WALL | A movable wall pushed into an exit, but not into an exit to level six. |

The dragon's trick deserves the detail. Each hero's count starts at 0
on the level. Every hit by the dragon's fire adds one; no other
monster's shot counts. When a hero's shot kills the dragon, that
hero's count is set to 2, unless it is exactly 1, in which case it
stays 1. At the exit a hero qualifies when the count's lowest two bits
are both clear, which is to say when it is 0, 4, 8 and so on.

| What happened to the hero | Count at the exit | Result |
|---------------------------|-------------------|--------|
| Never hit, did not kill the dragon | 0 | Passes |
| Never hit, killed the dragon | 2 | Fails |
| Hit one, two or three times | 1 to 3 | Fails |
| Hit exactly four times, did not kill the dragon | 4 | Passes |
| Hit any number of times, then killed the dragon | 1 or 2 | Fails |

The kill changes only the count of the hero whose shot finished the
dragon, so a party can let one hero kill it while another avoids its
fire and qualifies. The game arms this trick only from level 12, the
first level on which the dragon appears. Killing the dragon still pays
its usual reward; it is only the trick that is lost.

Even that has a loophole. The dragon's death does not remove the shots it
has already fired, and each one that hits the killer still adds one. A
clean killer hit twice more ends on 4, and passes.

A hero who joins partway through a level starts with a count of 255
rather than 0, which fails every trick that wants nothing to have
happened, presumably so that a newcomer cannot claim one. One counted
event undoes that, though, because adding one to 255 wraps round to
0. A hero who joined during the level qualifies for GO ON A DIET by
eating exactly one food, for DON'T BE GREEDY by taking exactly one key,
potion or treasure, and for DON'T GET HIT by being hit by the dragon
exactly once (or five times) and not killing it; a joining hero who is
never hit fails.

Chapter 13 discusses the diet, the dragon and DON'T HURT FRIENDS as
hints rather than specifications. Some of the mismatches may be
deliberate riddles; the dragon's, where killing it spoils the trick,
and the joining hero's, where one bite earns what none would not,
read like mistakes. gauntpy reproduces all of them.

## The Warrior who turned grey

When the thief transports, it puts a marker record in the cell it is
arriving at. If a hero is standing there, the marker takes the place
of the hero's own record. The hero carries on, and the game goes on
animating its picture, but the record now carries the marker's colour,
palette 0, and the marker's type. Nothing puts the hero's own back
until the hero transports or leaves the level.

The game does look for a hero before it lets the thief squeeze through
a corner to a cell, but the test is off by one and overlooks the first
player's. "The blank Death that stops the game" tells what else comes
of that.

![The Warrior before and after the thief's marker took its record](img/appendix_thief_marker_warrior.png)

*From MAME, level 202. Left: the Warrior at the top in its own colours,
with the thief beside it. Right: a second and a half after the
thief's transport, the same Warrior drawn in palette 0.*

The game tells heroes from everything else by that colour, so until
then the hero is, to the rest of the game, the thief's marker. A ghost
that runs into it stops instead of hurting it, and another hero who
walks into it fights it as though it were the thief instead of pushing
past it. In the scripted game shown, the Warrior was still grey on MAME
when the recording ended twenty-two seconds later, and in the
reconstruction's run of the same game it stayed grey until it left the
level.

![The whole screen twenty-one seconds later](img/appendix_thief_marker_screen.png)

*Twenty-one seconds on, the Warrior (grey, left of centre, beside the
Valkyrie) is still in the marker's colours. The panel's red Warrior
entry shows it is still the red player.*

gauntpy reproduces it.

It can happen the other way round. If a hero's own transport sets it
down on the cell where the thief has just arrived, before the thief
has stepped away, the two share the record the hero's landing made,
and the thief walks off with it, still in the hero's colour.

![The Warrior, then the thief arriving in the Warrior's red, then the red thief walking off alone](img/appendix_thief_hero_colour.png)

*From MAME, level 242, over one second. The Warrior lands where the
thief has just arrived; the thief takes on the Warrior's red; and it walks
away, leaving no Warrior behind.*

The hero is left with no record of its own. In the game shown, a ghost
stepped into the empty cell a moment later, and for five frames the
Warrior was drawn over the ghost and moved it about. When that ghost
was gone the Warrior had no position at all, and was lost in the way
described under "A hero lost where the thief stood".

In another game the thief wandered up past the top of a maze that
wraps, into the row the game keeps for effects, and came back down in
the hero's colour. Either way, a thief in a hero's colour is that hero
to the game. When the hero walks into it, the game does not start a
fight; it takes the hero to be pushing itself, and nothing moves. Two of the reconstruction's scripted games
found this. The one in the pictures was replayed on MAME, which agrees
with gauntpy on every frame for five seconds; the other was seen only
with gauntpy and the original program run in step.

## Bugs no player can reach

Three mistakes sit in code that ordinary play never drives into them,
and a fourth can happen but would never show.

- **A potion blast that would never end.** A potion's blast walks the
  list of everything on screen and destroys what it reaches. If it
  destroyed the last thing on the list, the walk would wrap round to
  the start of an empty list and go on reading it for ever, freezing
  the game. It cannot happen in play, because the hero who drank the
  potion is always on the list. gauntpy guards against the endless
  walk rather than reproducing it.
- **A power-on memory test that checks one word.** At an ordinary
  power-on the operating system tests each region of memory by filling
  it and then walking patterns through it. In the walking stages the
  loop that should step on to the next word can never repeat: the
  instruction that keeps the watchdog timer from resetting the board
  runs between the comparison and the branch that acts on it, and
  clears the flag the branch tests. Each region is filled, but only its
  first word is checked, so a faulty memory chip can pass. The fuller
  test run with the self-test switch shares the fault in its
  corresponding stages, but its other stages still cover every word.
  The Gauntlet FPGA project found this first, and Chapter 16 walks
  through the loop. gauntpy does not model the power-on tests.
- **Praise that overflows.** Each second the game totals the damage a
  hero has taken, and after a run of hard seconds it compares the
  average with a threshold to decide whether to praise the hero's
  bravery. The running total is meant to stop at 32,000, but the test
  that stops it reads a total past 32,767 as negative, so such a total
  slips past the limit and turns negative, and the hero is not praised.
  It would take about 32,000 points of damage without a quiet second,
  and so that much healing along the way, so it does not happen in
  play. gauntpy reproduces it.
- **A monster's shot measured by somebody's joystick.** A shot that
  reaches the dragon is measured against its head, and how near counts
  as a hit depends on the class of the hero who fired. A monster's shot
  gets the same test, but no hero fired it, so the game looks past the
  four classes and takes the last step a hero made, or the speed of a
  lobbed rock, as if it were one. The answer can be anything. It never
  matters, because a monster's shot does the dragon no harm and ends
  there whatever the test says. gauntpy reproduces it.

## Oddities that may be deliberate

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
- Fireballs: `resolve_shot_hit` tests `player_supershot` (`0x905F68`)
  with the shooter number at `0x4B000–0x4B00E`, with no check that the
  shooter is a hero. Shooter 5 reads `secret_saved_supershot`
  (`0x905F6D`) and shooters 6 and 7 the V-scroll word at `0x905F6E`;
  game subsystems §26 has the full table.
- Secret-room stash: `main_start_game` at `0x482E6–0x4832C` copies the
  winner's keys to `0x90405F` (the spawn bonus), potions to `0x90405A`
  (player 0's keys) and super shots to `0x905F6D`, then clears the
  winner's counts, and `update_monster_spawn_bonus_from_score_per_coin`
  (`0x48B58`) adds to `0x90405F` at the hand-off (`0x4834E`).
  `show_level_end_bonus_screen` adds keys, then potions from
  `0x90405A`, then super shots back at `0x4D86E–0x4D8A0`, without
  redrawing the panel. The generators read the bonus at `0x40F76`, and
  `coincheck` lowers it at `0x42C30–0x42C38`.
- The spawn bonus: the byte add at `0x48BA6`; the generators
  sign-extend it and add the table entry as a byte at `0x40F7E`, and
  the cap's unsigned compare at `0x40F90` gives `level × 2` for a
  negative word. On level 1, which has no cap, a negative bonus would
  stop the generators, but a game starts there with a fresh bonus
  (`0x48EE2–0x48F00`). Game subsystems §3.4.
- The top-edge shot: `0x40A44` reads the hit's type through the link
  table at `0x903800`, which for a hit tagged at `0x40A94` lands on
  `0x904000–0x90403F`; the words that can read as the dragon's type
  `0x3C` are `frame_counter` (`0x904006`) and `shothit_dist_H`/`_V`.
  `dragon_shot_hitbox_adjust` (`0x54B68`) clears `escape_timer` and
  `idle_timer`. See the
  [known issues](../doc/08_known_issues.md).
- The monster's shot at the dragon: `0x40A56` indexes `player_character`
  (`0x9048E8`) by a shooter of 4–11, which lands on `player_joystick`
  (`0x9048F0`) and `lobber_shot_vec_h` (`0x9048F8`). Game subsystems
  §8.3 and issue log S-315.
- The top-corridor bounce: `shot_reflect_calc`'s down-left and
  down-right corners bound the row at `0x20` (`0x53B42`, `0x53BEC`).
  Issue log S-228.
- Aiming at nothing: `monster_find_and_shoot` skips the writes at
  `0x417F2–0x41806` and reads its frame's locals from `0x41826`. The
  repulsion test at `0x4185C` then reads `0x9048DF`, the low byte of the
  fourth lobber channel's owner. Issue log S-289.
- The start marker: `mob_collision_test`'s thief arm (`0x5227A`)
  tests only the type, `0x0F`, and `thief_remove_and_drop_loot`
  (`0x4F5C8`) pays at `0x4F5F4` and removes the record at
  `thief_current_pos` (`0x904BA4`) at `0x4F65C`. Chapter 9 describes
  the markers left on fake-exit levels. Issue log S-289.
- The exit on the thief: `thief_remove_and_drop_loot` is called at
  `0x5297E` and links the item through `mob_create` (`0x5DC58`); the
  exit's link word is stored whole at `0x529DE`. Issue log S-289.
- The thief out of a transporter: `thief_enter_tport` (`0x4FAD4`)
  reads the step-off nibble at `0x4FB5A` with no test and indexes the
  delta tables at `0x5B64A` and `0x5B65C` with it less one; the words
  before them, `5` and `0`, are the step for a blank nibble. The hero's
  jump writes the route at `0x4E684`, and only the thief's own trip
  fills the nibble, at `0x4E73A`. Reproduced by `game_run.py --pilot 3
  --hoard --seed 10877` at frame 8927, and on MAME by `mame_replay.py`
  with the same flight `--from 8800 --frames 9200 --follow`, which
  agrees for all 400 passes. Issue log S-290 and S-291. A route never
  learned: destination ID 0 makes `0x4FB30` read `0x9106FE`, the end of
  `cyclic_wall_assignments`, whose one writer (`0x52F84`) runs only on a
  level with cyclic walls (`0x44C32`; issue log S-309);
  `game_run.py --pilot 2 --tricks --seed 13069`, frame 5,568, and on MAME by `mame_replay.py` with the same
  flight `--from 5500 --frames 5900 --follow`, with `--snaps
  5580,5620`. Issue log S-295 and S-297.
- The copy left behind: `tport_player_move` (`0x50662`) lands the hero
  at `0x508BA–0x508D0` though its exit began at frame 5,070, and the end of the
  exit removes slot `0x15` plus the player at `0x4A6B8–0x4A6C0`, not the
  record `active_mob_ids` names. Reproduced by `game_run.py --pilot 4
  --tricks --seed 11435`, frames 5,059–5,270, and on MAME by
  `mame_replay.py` with the same flight `--from 5071 --frames 5400
  --follow` (10 passes, to the pilot's poke of the next level at frame
  5,081) and `--from 5082` (318 passes), with `--snaps 5265,5280`.
  Issue log S-291 and S-292.
- Landings: `nearby_mob_clearance_test` (`0x50D14`) skips neighbour
  cells at or below `0x20` or at or past `0x400`
  (`0x50DA0–0x50DAC`) and subtracts unwrapped words
  (`0x50DD2–0x50DEE`). Issue log S-235.
- The thief past row 31: `calc_direction` shifts the rows without a
  mask at `0x51144`; `corner_squeeze_geometry`'s thief arm at
  `0x5001C–0x50094` and the record writes that follow; the corrupted
  words are `0x904018` (`treas_mazerand_num`) and `0x90487E`
  (`dialog_once_flags`). Reproduced by `game_run.py --pilot 2 --tricks
  --seed 815` at frame 27261; see the
  [reconstruction's issue log](../gauntpy/ISSUES.md), S-236, S-237 and
  S-246. The maze number (`0x904000`) goes in `--pilot 4 --thief
  --seed 13746` at frame 29765. S-296. Run on past the squeeze, the
  original program locks up in the monster walk (`0x40FAE–0x414D4`) in
  `--pilot 1 --seam --seed 11647` (frames 14,813 and 14,833, cell
  `0x40A`), `--pilot 2 --tricks --seed 815` (27,261 and 27,308, cell
  `0x40C`) and `--pilot 1 --seam --seed 17606` (14,445 and 14,492, cell
  `0x401`, whose link word is the VBLANK count at `0x904002`), and, with
  `--pilot 1 --thief --seed 17822` (29,449 and 29,451, cell `0x40C`),
  `--pilot 2 --thief --seed 17821` (17,582 and 17,629, cell `0x40C`)
  and `--pilot 2 --thief --seed 17944` (5,610 and 5,697, cell `0x400`),
  all six on MAME too, and in `--pilot 4 --thief --seed 15233` (5,481
  and 5,662, cell `0x400`) without it. Seeds 13746, 14336, 14631 and
  16283 ran on for 4,000 frames. The list is lost at frame 5,659 in
  17944, 5,569 in 15233 and 6,253 in 14631, which gets it back at
  6,451. Issue log S-303 and S-304.
- The thief over the top: `migrate_player_record` will not move a
  hero into the low slots (`0x424EC`), so its trail goes from row 1 to
  row 31; `calc_direction` (`0x510FC`) reads that as up, and
  `thief_compute_path` (`0x4F912`) names a cell in row 0. MAME capture:
  `game_run.py --pilot 1 --seam --seed 1304`, frames 23,640–24,300,
  replayed with `mame_replay.py --follow`. Issue log S-253.
- The lost hero: the same flight with `--seed 1305`, frames
  5,100–5,700. The open corner and the tangle: `game_run.py --pilot 2
  --warp --lose` with `--seed 1505` (frames 2,900–3,600) and
  `--seed 1502` (frames 4,600–7,200 and 12,000–12,700), replayed with
  `mame_replay.py --follow`. The probe compares a record's words as they are
  (`0x407B6`). With the pilot's forced exit and feeding turned off, the
  escape clock reaches `0x5208` at frame 26,171 (`0x4AD0C`), the walls
  become exits, and the hero leaves at frame 26,172. Issue log S-253, S-254 and S-255.
  A hero walking into a ghost or acid: `mob_collision_test` passes the
  mover's record at `0x52314`, and `monster_playerhit` reads the player
  from its state word at `0x495CA`; `game_run.py --pilot 2 --warp
  --lose --seed 11049`, frame 9549. Issue log S-290.
- The blank Death: `corner_squeeze_geometry`'s thief arm tests the
  cell it passes at `0x4FFC4–0x4FFC8` (12 or more is a hero) and the
  landing at `0x5019E–0x501A2` (more than 12). The marker is made at
  `0x4FBFC`; the picture is saved at `0x471F6` and restored at
  `0x4723A`, 22 frames later. `resolve_shot_hit` clears record 1 at
  `0x4B6E8`. `moblist_insert` tests only the picture
  (`0x5DCBC–0x5DCC6`), writes the new record's links at
  `0x5DD30–0x5DD34` and the neighbours' at `0x5DD3E–0x5DD5A`, and its
  walk never leaves `0x5DCFE–0x5DD2E`. VBLANK services the watchdog at
  `0x40182` and gives up at 64 unanswered frames (`0x401BE`, to
  `0x40146`). A hero's squeeze saves its picture at `0x50642` and
  restores it at `0x50BAE`. `game_run.py --pilot 1 --thief --seed 16227`, frames
  6,024, 6,042, 6,072–6,075, 6,083, 6,088, 6,097, 6,105 and 6,114. The
  first two pictures are frames 6,104 and 6,112; the second pair is
  6,112 and the last picture before the reset. The change that avoids
  it is `blt` to `ble` at `0x501A2`. The hours are 10,000 games of
  30,000 frames at 60 a second. The other way there is `--pilot 1
  --thief --seed 16663`, frames 23,731, 23,740, 23,771, 23,778, 23,780,
  23,792, 23,802, 23,814 and 23,815, replayed on MAME with
  `mame_replay.py --from 23600 --follow`; its pictures are frames 23,798
  and 23,806. Issue log S-300 to S-302.
- Reads past the edges: the dragon's probe at `0x53FEC` and `0x54000`;
  the thief's look-ahead at `0x4E860–0x4E886`, read through
  `0x5103E`; the thief's corner test at `0x4FA5C`, whose link-table
  read for cell `0x400` and on lands at `0x904000`, with the colour
  pointers set at `0x44BB0–0x44BEC`. Issue log S-234, S-236 and S-252.
- The leftover countdown: `0x4D378–0x4D3A0` index the list
  `treasure_voice_set` (`0x904BC2`) picks by the seconds less six, with
  no upper limit. The tally parks the announcement delay at
  `0x4D4D6`, which holds the voice off until ten seconds; a game over
  has no tally. `game_run.py --pilot 3 --coins 2 --rich --warp --seed
  14328`, frames 9,915, 10,019 and 25,603. MAME capture: the same
  flight under `mame_replay.py --follow`, frames 9,850–10,120 and
  25,430–26,560, with the writes to the sound latch (`0x803170`)
  logged; the picture is frame 25,785. Issue log S-297 and S-299.
- The demonstration: the throw's flag is `player_shooting` (`0x9049B4`)
  and its count `player_anim_counter` (`0x9049BC`). The program writes the
  flag in two places only, where Fire starts a throw (`0x47BE0`) and where
  the throw ends (`0x4AC04`). The hero is held at `0x4A9C0–0x4A9DA` and the
  shot leaves at `0x4ABE0`. Seen in whole games run on the original code
  beside gauntpy, from the coin to the demonstration after the next, and
  on MAME with the leftover written in before the demonstration
  (`demo_compare.py --poke throw`), which matched gauntpy for all 7,200
  frames. Issue log S-318; game subsystems §6.3. The blow is
  `player_fighting_dir` (`0x9049AC`), dropped or kept at
  `0x4A9A4–0x4A9BC`; it was left by a hero killed in a fight on the
  original code beside gauntpy, played on through the next two
  demonstrations, and on MAME with `--poke fight`, 7,200 frames alike.
  Issue log S-319.
- Dizziness: `dizzy_timer` (`0x905F48`) counts only in the hero's own
  turn (`0x4A892`); neither the death's reset (`0x43360`) nor the join
  (`0x48BEC`) writes it. A hero on the original code ate poison, died with
  1,190 of the 1,200 frames left, and rejoined with 1,190, both at once
  and after a trip through the attract screens. Issue log S-319; game
  subsystems §4.4.
- The bags: the shared value is `special_bonus_score` (`0x904B56`), set
  at `0x44166`, `0x44192`, `0x4F628` and `0x54418`, and read at
  `0x51998`, where the picture is chosen. Each case was run on the original
  code. On MAME the demonstration's bag puts up 500 and adds nothing after
  power-on, and 2,000 with a dragon's value left behind (`--poke bag`).
  Issue log S-319; game subsystems §4.6.
- The IT label: `0x4967A–0x496C2`, with `player_it_label_set`
  returning early at `0x45872–0x4587A`. `game_run.py --pilot 4 --it
  --seed 1603` runs both against the ROM in lockstep, on the mazes with
  two or more IT monsters (18, 50 and 69). Issue log S-239 and S-260.
- Vanishing walls: `wall_crumble`'s first branch at `0x5305C–0x53098`.
  Issue log S-238.
- The tricks: `secret_trick_check` at `0x52B60–0x52C46` (the two-bit
  test at `0x52BE0` for 9 and `0x0D`, the three-bit test at `0x52C18`
  for `0x0C` and `0x0E`, equality with 1 for 8 at `0x52BCE`, zero for
  `0x0B` and `0x11` at `0x52C00`, and `movement_type` zero for `0x0F`
  at `0x52C38`). The dragon's fire adds at `0x4B2A2`, reached only for
  the dragon's tier of `monstshot_damage_tbl`; the kill writes 2 to the
  shooter's byte at `0x54420–0x54444`, skipping a byte of exactly 1;
  `maze_new_level_setup` drops trick 9 below level 12 (`0x43944–0x43958`); poisoned food at `0x51C3E–0x51CBE`
  skips the diet's count; the invulnerability pickup sets 1 at
  `0x518C8` and a touch while it lasts clears it at `0x49892`; a shove
  lowers `movement_type` before moving the other hero (`0x424B8`); a
  pushed wall wins trick `0x0A` only for type `0x10` (`0x42846`). A
  joining hero's count is set to `0xFF` at `0x48EDC`, and a survivor's
  to 0 at `0x48280`. Game subsystems §10.6.
- The grey hero: the marker is picture `0x1709`, palette 0, type
  `0x0F`; heroes are recognised by the palette nibble at
  `0x41D80–0x41D8C`, and creatures charge a hit only to a palette of
  `0x0C` or more at `0x4129E`. Reproduced by `game_run.py --pilot 3
  --shove --seed 923` from frame 17139, and on MAME by
  `mame_replay.py` with the same flight `--from 17100 --snaps ...`.
  Issue log S-236, S-243 and S-248. The thief in a hero's colour:
  `0x41D80–0x41D8C` take the hero from the palette with no test that
  it is the mover, and the shove arm recurses at `0x41E76`; the
  shared landing is `0x509C8` on the cell the thief has just reached.
  `game_run.py --pilot 1 --thief --seed 12545` (frame 28,532 on) and
  `--pilot 1 --seam --seed 12437` (frame 12,747 on). On MAME: the first
  with `mame_replay.py --from 28480 --frames 28800 --follow --snaps
  28500,28545,28562`. Issue log S-294 and S-297.
- The potion blast: the walk's zero link wraps to the head at
  `0x416F4`.
- The memory test: `mem_test_short` (`0x0A2C`) in the OS ROM; the
  compare at `0x0B1C`, the watchdog write at `0x0B1E` and the `bcs` at
  `0x0B24`. See the [OS ROM](../doc/02_os_rom.md), §5.3.
- The praise total: `player_damage_sample_update` (`0x50E34`) adds
  with `add.w` at `0x50EF0` and clamps with `cmpi.w #$7D00` and `ble`
  at `0x50EF8–0x50EFE`; the average is a `divs.w` at `0x50F22`. Issue
  log S-253.

[Previous: Reading the ROMs](18_reading_the_roms.md) |
[Contents](README.md) |
[Next: Glossary and source map](appendix_glossary.md)
