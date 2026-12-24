# Gauntlet II — Hardware Reference

*Software reverse engineering reference for the Gauntlet II arcade game hardware.*

---

## 1. CPU

**Confidence: Verified** from the board/software reference and ROM decoding.

- **Main CPU:** Motorola 68010 (32-bit, big-endian)
- **Sound CPU:** MOS 6502 (connected through command/response latches; protocol is software-defined)
- **Clock:** ~7.159 MHz (NTSC)
- **SLAPSTIC chip:** Performs bank switching for the level-data ROM (`row10.bin`), triggered by CPU accesses to special address sequences. **Confidence: Verified.**

---

## 2. Memory Map (Main CPU)

**Confidence: Verified** for populated ranges and hardware/RAM windows;
decoded-but-unpopulated ROM apertures are **Strong inference** as qualified
under the table.

### 2.1 Address Space Layout

| Region | Address Range | Size | Description |
|--------|--------------|------|-------------|
| **OS ROM** | `0x000000–0x00FFFF` | 64 KB | Bootstrap, OS, diagnostics, game support |
| **Unpopulated OS-ROM decode** | `0x010000–0x037FFF` | 160 KB | No supplied ROM bytes; included in MAME's schematic-verified ROM decode, not an OS mirror |
| **Slapstic ROM** | `0x038000–0x03FFFF` | 32 KB | Level data (bank-switched, 4 × 8 KB banks) |
| **Game ROM image** | `0x040000–0x05FFFF` | 128 KB | Populated `row76.bin` main-game image |
| **Unpopulated main-ROM decode** | `0x060000–0x07FFFF` | 128 KB | Decoded main-program ROM aperture with no bytes in this Gauntlet II set; not a mirror |
| **Main-RAM decode (unfitted)** | `0x800000–0x801FFF` | 8 KB aperture | Board decode for optional program RAM; no shipped Gauntlet II ROM reference uses it, and surviving-board/FPGA evidence indicates the sockets were populated only for Vindicators II |
| **EEPROM** | `0x802000–0x8023FF` | 1 KB CPU aperture | 28C04A, 4 Kbit (512 × 8); high scores, settings, and statistics occupy the low byte lane (odd byte addresses `0x802001–0x8023FF`) |
| **Hardware I/O** | `0x803000–0x8031FF` | 512 B | Input ports, watchdog, sound, LEDs |
| **Playfield RAM** | `0x900000–0x901FFF` | 8 KB | Playfield tile map |
| **MOB RAM** | `0x902000–0x903FFF` | 8 KB | Motion object (sprite) data |
| **Video RAM Spare** | `0x904000–0x904FFF` | 4 KB | Game + OS working variables |
| **Alpha RAM** | `0x905000–0x905FFF` | 4 KB | Alphanumeric character overlay |
| **Color RAM** | `0x910000–0x9107FF` | 2 KB | Color palettes |
| **PF H-Scroll** | `0x930000–0x930001` | 2 B | Playfield horizontal scroll register |
| **PF V-Scroll** | `0x905F6E–0x905F6F` | 2 B | Playfield vertical scroll register |

**Confidence: Verified** for the populated file ranges. The decoded ROM
apertures are **Strong inference** from Atari's
[hardware/OS memory map](https://arcarc.xmission.com/Web%20Archives/Andys%20Arcade%20%28Sep-09-2003%29/arc/atari/gauntlet/gauntlet_memos.pdf)
and MAME's explicitly
[schematic-verified address map](https://github.com/mamedev/mame/blob/master/src/mame/atari/gauntlet.cpp#L3083-L3096).
Both sources map the full `0x040000–0x07FFFF` main-ROM aperture, while this
set supplies bytes only through `0x05FFFF`; neither describes a mirror.
MAME also decodes `0x000000–0x037FFF` as ROM. Exact electrical
data returned by an empty socket is board-state dependent and is not modeled
as a separate device response.

**Confidence: Strong inference** for the unfitted main-RAM aperture. The
third-party [Gauntlet FPGA investigation](https://github.com/d18c7db/Gauntlet_FPGA/blob/677c12cdb106d3cc057cf36921124d1d144969ec/MiSTer/doc/readme.md#L497-L499)
reports empty sockets at board positions 11A, 11B, 12A, and 12B, while its
[schematic-derived RTL](https://github.com/d18c7db/Gauntlet_FPGA/blob/677c12cdb106d3cc057cf36921124d1d144969ec/MiSTer/rtl/gauntlet/MAIN.vhd#L406-L418)
records that RAM in this aperture was fitted only for Vindicators II. The
independent software evidence agrees: neither shipped ROM has a normal
operand reference in `0x800000–0x801FFF`; the stack and general working
variables instead occupy video spare RAM at `0x904000–0x904FFF`. The decode
can therefore exist even though Gauntlet II has no usable RAM behind it.

### 2.2 Video RAM Sub-Regions

**Confidence: Verified** by the hardware map and game/OS access widths.

| Address Range | Description |
|---------------|-------------|
| `0x900000–0x901FFF` | Playfield RAM |
| `0x902000–0x9027FF` | MOB Picture (tile index) |
| `0x902800–0x902FFF` | MOB Horizontal Position |
| `0x903000–0x9037FF` | MOB Vertical Position |
| `0x903800–0x903FFF` | MOB Link |
| `0x904000–0x904FFF` | Video RAM Spare (OS + game variables) |
| `0x905000–0x905FFF` | Alphanumerics RAM |
| `0x910000–0x9101FF` | Color RAM — Alphanumeric |
| `0x910200–0x9103FF` | Color RAM — MOB |
| `0x910400–0x9104FF` | Color RAM — Playfield Shadow |
| `0x910500–0x9105FF` | Color RAM — Playfield |
| `0x910600–0x9107FF` | Color RAM — Spare |

---

## 3. Hardware I/O Ports

**Confidence: Verified** for the addresses, lanes, and read/write direction
from the OS/game access sites. Names describing higher-level latch purpose are
limited to behavior actually exercised by the software.

> **Note on input addressing:** The hardware data is at odd byte addresses (0x803001, 0x803003 etc.). The `input_debounce` routine (0x40644) reads these as 16-bit words from the corresponding even addresses (`0x803000 + player*2`), giving word-sized results where the meaningful data is in the low byte. Both addressing conventions refer to the same hardware.

| Address | R/W | Description |
|---------|-----|-------------|
| `0x803001` | R | Player 1 inputs (odd byte) |
| `0x803003` | R | Player 2 inputs (odd byte) |
| `0x803005` | R | Player 3 inputs (odd byte) |
| `0x803007` | R | Player 4 inputs (odd byte) |
| `0x803009` | R | VBLANK status / SoundIOFull / Self-test switch |
| `0x80300E` | R | Read from sound processor (OS ROM address) |
| `0x80300F` | R | Read from sound processor (game ROM address) |
| `0x803100` | W | Watchdog reset |
| `0x803120` | W | Hardware latch (bit 0 = LED/board enable) |
| `0x803121` | W | LED 1 |
| `0x803123` | W | LED 2 |
| `0x803125` | W | LED 3 |
| `0x803127` | W | LED 4 |
| `0x80312E` | W | Sound processor reset/control (OS ROM) |
| `0x80312F` | W | Sound processor reset/control (game ROM) |
| `0x803140` | W | VBLANK acknowledge |
| `0x803150` | W | EEPROM unlock |
| `0x803170–0x803171` | W | Sound-command latch, normally written as a word at the even base; the command byte is on the odd lane (`0x803171`) |
| `0x905F6E–0x905F6F` | R/W | Playfield vertical-scroll register (one 16-bit word; `0x905F6F` is its low byte). Reads return the written word under MAME, and `resolve_shot_hit` reads it by accident through an unchecked index (game subsystems) |

### 3.1 Status Register Bits (`0x803009`)

**Confidence: Verified.** Implementations at 0x41C8/0x41CC: both take a command
word, test SoundIOFull, and write that word to 0x803170. The bit assignments
below are verified from every `btst` site in the OS ROM: bits 3, 5, and 6 are
the only ones the software reads.

| Bit | Description |
|-----|-------------|
| 3 | Self-test switch, **active low** (0 = switch engaged, 1 = normal play) |
| 5 | Sound I/O full |
| 6 | VBLANK status (toggles each field) |

**Contradicted and corrected:** earlier revisions gave bit 3 as
"1 = self-test active" and listed a bit 0 "Player 1 start button (active low,
used for boot wait)". Both are wrong.

- Bit 3 is inverted. The boot dispatch at 0x9D8 of `row9.bin` starts the game
  at 0x40000 when bit 3 is *set* and enters the never-returning diagnostic
  loop when it is *clear*, so set is the ordinary running state. MAME's
  schematic-derived `gauntlet.cpp` agrees, declaring the service input as
  `PORT_SERVICE( 0x0008, IP_ACTIVE_LOW )`. `doc/02_os_rom.md` §5.7 lists all
  five dispatch sites.
- There is no bit 0 here. The OS ROM never tests bit 0 of `0x803009`; the
  boot-time acknowledge waits poll bit 0 of `0x803001`, which is the player 1
  Magic input (`doc/05_data_reference.md` §3.11), not a start button. MAME
  marks bits 0–2 of this port unused.

---

## 4. Display Overview

**Confidence: Verified** for dimensions, refresh, scroll registers, and layer
ordering.

- **Resolution:** 336×240, 60 Hz
- **Playfield (maze):** 512×512 pixels; only ~240×240 is visible at once
- **Scroll registers:** vertical at `0x905F6E`, horizontal at `0x930000`

The independent
[FPGA RTL reconstruction](https://github.com/d18c7db/Gauntlet_FPGA/blob/677c12cdb106d3cc057cf36921124d1d144969ec/MiSTer/rtl/gauntlet/VIDEO.vhd#L446-L455)
loads the playfield vertical counter from the vertical-scroll word at VSYNC
and then increments it. Its low nine coordinate bits naturally roll over
every 512 pixels; the same nine-bit coordinate participates in MOB vertical
matching. This corroborates hardware coordinate wraparound. It does **not**
make playfield or maze row 31 the same stored row as row 0.

The display hardware resolves one output pixel by testing the alpha and MOB
layers over the scrolled playfield. MOB pixel value 1 is not an ordinary
sprite color: it selects the half-intensity playfield-shadow palette for the
underlying playfield pixel.

An apparent dark notch along a wall is not necessarily a failed MOB shadow.
Wall descriptors can point at ROM tiles whose own indexed pixels contain dark
notches, and junction cells use distinct descriptors. For example, a continuous
horizontal boundary can be all `0x723A` while still showing the repeated detail;
`0x724B` marks a genuine junction variant. Diagnose continuity from playfield
RAM before changing the shadow compositor.

A host renderer may cache the 512x512 indexed raster, but the 4096 descriptor
words remain authoritative. A generation change does not imply that the whole
table changed: cyclic/random walls and animated exits commonly rewrite only a
few 8x8 entries. The gauntpy cache compares the descriptor snapshot and
restamps those changed entries, then resolves the result through the current
normal and shadow color RAM. This preserves exact VRAM semantics without
turning small game-side writes into periodic full-world decodes.

The off-screen alpha columns are also game workspace. Byte address `0x905054`
is column 42 of row zero and begins the thief's 24-row path grid: each row uses
the 44 bytes occupied by hidden columns 42-63. Consequently whole-alpha
operations such as `maze_show` and `maze_hide` erase the route grid as a side
effect; it is not independent storage merely because it is not displayed.

```mermaid
flowchart LR
    scroll["PF H/V scroll registers"] --> pfsample["Sample playfield tile pixel"]
    pfword["Playfield word<br/>tile 11–0 · palette 14–12"] --> pfsample
    pfgfx["8×8 playfield graphics"] --> pfsample
    pfpal["Playfield palettes<br/>Color RAM 0x910500–0x9105FF"] --> pfcolor["Normal playfield color"]
    shadowpal["Shadow palettes<br/>Color RAM 0x910400–0x9104FF"] --> shadow["Half-intensity underlying<br/>playfield color"]
    pfsample --> pfcolor

    mobram["MOB picture / H / V / link arrays"] --> mobsample["Sample MOB pixel"]
    mobgfx["MOB graphics"] --> mobsample
    mobpal["MOB palettes<br/>Color RAM 0x910200–0x9103FF"] --> mobcolor["MOB color"]

    alpharam["Alpha RAM word<br/>character · palette · opaque bit"] --> alphasample["Sample alpha pixel"]
    alphagfx["Alphanumeric graphics"] --> alphasample
    alphapal["Alpha palettes<br/>Color RAM 0x910000–0x9101FF"] --> alphacolor["Alpha color"]

    alphasample --> alpha{"Visible alpha pixel<br/>or opaque color 0?"}
    alpha -- "Yes" --> alphacolor
    alpha -- "No" --> mobcase{"MOB pixel index"}
    mobsample --> mobcase
    mobcase -- "2–15" --> mobcolor
    mobcase -- "1: shadow" --> shadow
    mobcase -- "0: transparent" --> pfcolor

    alphacolor --> output["Final display pixel"]
    mobcolor --> output
    shadow --> output
    pfcolor --> output
```

### 4.1 Rendering Layers (bottom to top)

1. **Playfield** — the maze (walls, floor, doors, items)
2. **MOBs** (sprites) — players, monsters, shots, animations
3. **Alphanumeric** — text overlay (scores, messages); can be transparent or opaque per-character

### 4.2 Precise Layer Priority (highest to lowest)

1. Alphanumeric with opaque color 0 (bit 15 = 1)
2. Alphanumeric non-transparent pixels (color ≠ 0, or bit 15 = 1)
3. MOBs (non-transparent pixels, color index ≠ 0)
4. Playfield

### 4.3 When a change reaches the screen

**Confidence: Verified** under MAME 0.289, by comparing gauntpy's rendered
frames with MAME's pixel for pixel at 99 frames of eight scripted games
(gauntpy `ISSUES.md` S-270, S-271). That the board reads video memory line by
line as MAME models it is a **Strong inference**: no board capture here shows
it directly.

The video circuitry takes no copy of video memory at VBLANK. It reads the
playfield, MOB and alpha RAM, and colour RAM, as the beam reaches each line,
while the game's next pass is already running. For the field scanned while
the game runs one pass:

- **The scroll is the previous pass's.** The scroll registers are loaded once
  per field, by `game_vblank` at the VBLANK that starts the pass, from the
  shadows the previous pass left (§10). A pass that moves the camera moves the
  shadows only; the screen follows a field later. Playfield and MOBs use the
  same registers, so objects stay in step with the floor: the whole picture is
  one pass late, not the objects against the maze.
- **Everything else is as the beam found it.** A word the pass writes before
  the beam reaches the rows it affects shows in this field; one written after
  shows in the next. Most passes finish well before the beam reaches the rows
  they change, so a field normally shows the pass's finished work. A long pass
  does not. A sprite the pass moves after the beam has gone by shows in its old
  place; one it takes off still shows; a panel digit it rewrites shows its old
  value; and a sprite the beam crosses while the pass changes it shows split,
  its upper rows as they were and its lower rows as they became. A creature
  moved from one record to another can even show from both on one line, when
  the pass writes the new record and clears the old one either side of the
  beam. MAME showed each of these, on crowded levels and on the pass before a
  late one.
- **Colour RAM is read live as well,** so a palette change takes effect from the
  line being scanned when it is written.

A renderer that draws a whole frame from one pass's finished state, as
gauntpy's does, matches the field when the pass was short, and differs where
a long one ran past the beam. Modelling that would need the pass's timing
against the beam, which nothing in the game reads.

---

## 5. Tiles

**Confidence: Verified** by the graphics-ROM exporter and rendered reference
corpus.

- Each tile is **8×8 pixels**, **4 bits per pixel** (16 colors per tile)
- Tile data is stored in graphics ROMs, **four chips per bank** (one chip per
  color bit plane, PLANE 0–3), with **three banks** on the board:
  `{136043-1111.1a, 136043-1113.1l, 136043-1115.2a, 136043-1117.2l}`,
  `{136037-112.1b, 136037-114.1mn, 136037-116.2b, 136037-118.2mn}`, and
  `{136043-1123.1c, 136043-1124.1p, 136043-1125.2c, 136043-1126.2p}`. Five
  tile-bank views index those three banks; `python-gex/src/gex/roms.py`
  (`TILE_ROMS`, `TILE_ROM_SETS`) is the checked mapping. The former "4 ROM
  chips" phrasing described a single bank.
- The alphanumeric character ROM `136043-1104.6p` (8 KB) is a separate part at
  **2 bits per pixel**, not four; see §9 for its two-bitplane layout
- Tile color indices index into palette RAM at `0x910000`

---

## 6. Palette / Color RAM (`0x910000`)

**Confidence: Verified** for entry format, region boundaries, and lookup
formulas. The analog phrase “actual output level” is a model of the intensity
and channel nibbles rather than a calibrated monitor voltage.

Each color entry is **2 bytes** (16-bit word): **4 bits each for I (Intensity), R, G, B**. In the simple nibble-product model, `I × channel` ranges from 0 to 225 before display/emulator scaling.

The 2 KB hardware window contains **1,024 color entries**. Entries 0–767 have assigned layer roles; entries 768–1023 are spare.

| Color Index Range | Type | Layout |
|-------------------|------|--------|
| 0–255 | Alphanumeric (text) | 2 banks × 16 palettes × 4 colors |
| 256–511 | MOBs (sprites) | 16 palettes × 16 colors |
| 512–639 | Playfield Shadow | 8 palettes × 16 colors |
| 640–767 | Playfield | 8 palettes × 16 colors |

> **Note:** The "Playfield Shadow" palette (512–639) mirrors the Playfield palette at reduced intensity. Used when a MOB pixel has color index 1 (shadow behavior). **Exact derivation (Confidence: Verified** by disassembly, capstone `row76.bin`): the game builds all 128 shadow entries from the playfield entries in the copy routine at `0x5FD80` (called from `0x436B8` with `src=0x910500`, `dst=0x910400`, `count=0x80`, `bias=0x7000`). For each 16-bit IRGB entry: `shadow = color − 0x7000` — i.e. subtract 7 from the intensity nibble (bits 15–12), leaving R/G/B untouched; if the subtraction borrows (source intensity ≤ 6), the RGB nibbles are kept and intensity is forced to 1 (`& 0x0FFF | 0x1000`). So a full-intensity color (I=15) drops to I=8 (~half, hence the "half intensity" shorthand), but the operation is a fixed −7 on the intensity nibble with a floor of 1, not an RGB halving or a "subtract 128."

**To get RAM byte offset:** multiply color index by 2.

> **Note:** a MAME screenshot keeps the screen as palette indices and turns them
> into colours when it is saved, with colour RAM as it stands then. A snapshot
> taken at the end of pass F therefore shows the field the pass scanned in the
> colours pass F left, which differ from the ones the beam used wherever the
> pass changed a palette (a hero's hurt flash, for one). Comparisons with MAME's
> screenshots must take the colours from the later pass (S-271).

### 6.1 Color Index Formulas

| Layer | Formula |
|-------|---------|
| Alphanumeric | `(palette_bank × 128) + (palette_number × 4) + pixel_color` |
| MOB | `256 + (palette × 16) + pixel_color` |
| Playfield | `640 + (palette × 16) + pixel_color` |

### 6.2 Color RAM Sub-Regions (byte addresses)

| Byte Address | Entry Count | Type |
|---|---|---|
| `0x910000–0x9101FF` | 256 entries | Alphanumeric palettes |
| `0x910200–0x9103FF` | 256 entries | MOB palettes |
| `0x910400–0x9104FF` | 128 entries | Playfield Shadow palettes |
| `0x910500–0x9105FF` | 128 entries | Playfield palettes |
| `0x910600–0x9107FF` | 256 entries | Spare palette RAM |

---

## 7. Playfield RAM (`0x900000`)

**Confidence: Verified** for geometry, storage order, palette bits, and tile
index. **Confidence: Strong inference** that bit 15 is unused by shipped game
logic; no consumer assigning it a distinct playfield meaning was found.

Layout: **64×64 grid** of 16-bit words, stored **column-first**:
- Index = `column × 64 + row`

Each word:

| Bits | Meaning |
|------|---------|
| 15 | Horizontal flip field; no shipped Gauntlet use found (**Strong inference**) |
| 14–12 | Palette number (0–7, indexes into Playfield palettes starting at color 640) |
| 11–0 | Tile number (must be in first 4096 tiles) |

---

## 8. MOBs (Motion Objects / Sprites) — 1024 total

**Confidence: Verified** for the four hardware arrays, software state/link
overlay, pixel behavior, and shipped fixed-slot assignments.

Each MOB is described by 4 parallel arrays in video RAM. MOB `n` is at offset `n × 2` in each array.

Software maintains a fifth parallel software-only array at `0x904066`.

### 8.1 MOB Picture (`0x902000`)

| Bits | Meaning |
|------|---------|
| 14–0 | Tile number for **upper-left corner** of MOB |
| 15 | Not used by hardware; used as a **software flag** |

Tiles for a W×H MOB starting at tile T are laid out in row-major order:
```
T,   T+1,   ..., T+W-1
T+W, T+W+1, ..., T+2W-1
...
```

### 8.2 MOB Horizontal Position (`0x902800`)

| Bits | Meaning |
|------|---------|
| 15–7 | Horizontal position on playfield (0–511) |
| 6–4 | Software-only flags |
| 3–0 | Palette number (0–15, into MOB palettes at color index 256+) |

### 8.3 MOB Vertical Position (`0x903000`)

| Bits | Meaning |
|------|---------|
| 15–7 | Vertical position on playfield (0–511), measured **up** from the playfield floor to the bottom edge of the object |
| 6 | Not used by the game |
| 5–3 | Horizontal size in tiles minus 1 (0 = 1 tile, 7 = 8 tiles) |
| 2–0 | Vertical size in tiles minus 1 (0 = 1 tile, 7 = 8 tiles) |

The nine-bit position fields are corroborated by the game code itself: every
site that rebuilds one of these words masks with `0xFF80` and keeps `0x7F` of
the old word (for example `main_handle_shots` at 0x479EA/0x479FA and
`monster_create_shot` at 0x49192/0x491A2), and by MAME's schematic-backed
motion-object configuration, whose X and Y position masks are both `0xff80`.
One screen pixel is therefore 0x80 field units, which is what makes
`maze_place_object`'s `slot << 11` land on whole 16-pixel cell boundaries.

### 8.4 MOB Link (`0x903800`)

| Bits | Meaning |
|------|---------|
| 9–0 | MOB ID of next MOB in linked list (0 = end of list) |
| 15–10 | Software-only — **maze object type** (see Maze Object IDs enum in `05_data_reference.md`) |

- Linked list heads: 64 words at `0x905F80`, one per 8-pixel vertical band of
  the playfield. Atari's term for these is **SLIP** (starting link point); the
  symbol name `priority_bucket_heads` is retained in `05_data_reference.md` and
  `gauntlet_loader.r2` for continuity.
- The table occupies `0x905F80–0x905FFF`, exactly the last 64 words of the
  alphanumerics RAM range, which also carries the playfield vertical scroll
  register at `0x905F6E`.
- Each band's list contains MOBs whose Y position falls in that scanline range.
  Bands index the **playfield**, not the screen, so a MOB's band is independent
  of the current scroll position.
- Used by **software** for collision detection and by the motion-object
  hardware for display traversal. MAME draws the layer band by band: for each
  8-line band of the screen it starts at that band's SLIP entry, one line offset,
  and follows the links until it meets a record it has already visited in that
  band, with no limit on how many. Each record is drawn clipped to the band,
  later records over earlier ones (`atarimo` with `gauntlet.cpp`'s configuration:
  linked, split, 8-pixel SLIPs, offset 1, not reversed). Drawing gauntpy's frames
  that way gave the same pixels as drawing the chain once from its head, on every
  frame compared (S-270). They part only when the chain is broken: after a lock-up
  (doc/04 §24) the screen loses the records between the loop and the next band's
  entry, and nothing lower (S-302). **Confidence: Verified** by MAME's
  [schematic-backed Gauntlet motion-object configuration](https://github.com/mamedev/mame/blob/master/src/mame/atari/gauntlet.cpp#L2668-L2707),
  which marks entries linked, selects the fourth word's 10-bit link field, and
  uses one 8-pixel SLIP head per band.
- Independent corroboration of the term and the mechanism: Ed Logg's 2012 GDC
  [Gauntlet Postmortem](https://media.gdcvault.com/gdc2012/slides/Design%20Track/Logg_Ed_Gauntlet_Postmortem.pdf),
  slide 22 ("Starting link pointers 8 scan lines"), slide 35 ("Starting Link
  Points (SLIPs) we created ... Every 8 scan lines we have a linked list ... The
  SLIPs were linked to the playfield not TV"), and slide 44, which lists the
  SLIPs among Gauntlet's five patents. The talk describes the 1985 original,
  whose motion-object hardware Gauntlet II reuses.

### 8.5 MOB Backward Link / Object State (`0x904066`, software only)

| Bits | Meaning |
|------|---------|
| 15–10 | Object-specific auxiliary state. For ordinary monsters: animation counter (15–13) and direction (12–10). Other slot types reuse these bits for player identity, door/forcefield variants, or movable-wall damage. |
| 9–0 | Back-link (previous MOB ID in depth-sorted chain), common to all uses |

### 8.6 MOB Pixel Special Cases

| Pixel color index | Behavior |
|-------------------|----------|
| 0 | **Transparent** — shows layer below |
| 1 | **Shadow** — subtracts 128 from the underlying playfield pixel |
| 2–15 | Normal — looks up color in MOB palette |

### 8.7 Fixed MOB ID Assignments

The first 30 MOB slots (IDs 0–29) are reserved:

| ID | Purpose |
|----|---------|
| 0 | Linked-list null terminator |
| 1–4 | Player shots (one per player) |
| 5–8 | Demon and Super Sorcerer shots, and the dragon's fire |
| 9–12 | Lobber shots |
| 13–16 | Shot explosion animations; also the four sparkle channels `tport_cycle_start` (0x47C0E) reuses for transporter and wall-dissolve effects (`04_game_subsystems.md` §7.1) |
| 17–20 | Floating score popups |
| 21–24 | Player exit animations |
| 25–29 | Transporter pad animations |

Dynamic maze objects use slots 32–1023; 30 and 31 hold wall markers of the maze's top row.

### 8.8 Right-edge MOB clipping

**Confidence: Verified on original hardware** by the external FPGA
investigation's simulation trace and photographed PCB comparison. Horizontal
control PROM 4R deliberately shortens the draw count for wide MOBs as their
starting X coordinate approaches the right edge, then suppresses MOB output
past the drawable region. Large diagnostic squares are consequently clipped
on a real board even though MAME renders them whole. Ordinary gameplay hides
this area beneath the right-side alpha status panel, so the discrepancy is
normally visible only in diagnostics. See the
[PROM analysis and board result](https://github.com/d18c7db/Gauntlet_FPGA/blob/677c12cdb106d3cc057cf36921124d1d144969ec/MiSTer/doc/readme.md#L530-L577).

---

## 9. Alphanumeric (Text) RAM (`0x905000`)

**Confidence: Verified** for geometry, word fields, character-ROM layout, and
the opaque-space blanking behavior.

- Screen grid: **64×30 characters** (only left 42 columns are displayed)
- 1 word per character, 128 bytes per row (64 words)

Each word:

| Bits | Meaning |
|------|---------|
| 15 | **Opaque flag** — if 1, color 0 is solid; if 0, color 0 is transparent |
| 14 | Palette bank (extra palette select bit) |
| 13–10 | Palette number (0–15) |
| 9–0 | Character number (0–1023) |

Character pixel data is stored in a dedicated ROM, not accessible by the main CPU. Each scanline of a character is 2 bytes, deinterlaced into 2 bitplanes:
```
Raw bytes:   byte1=ABCDabcd  byte2=EFGHefgh
Bitplane 0:  abcdefgh
Bitplane 1:  ABCDEFGH
```

> The "black screen" between levels is the text layer filled with **opaque space characters**, not a disabled playfield.

### 9.1 Display Modes

**Confidence: Verified** from the OS address calculation and the game-mode
selection path.

The OS ROM supports two alpha overlay modes (controlled by `ram.display_mode` at `0x904F0E`):

| Mode | Description |
|------|-------------|
| 0 (standard) | 42 columns × 30 rows, sequential row-major addressing. **Gauntlet II ships this mode**: `game_rom_type` at 0x40072 is 0x00 (`02_os_rom.md` §4). |
| 1 (rotated) | Column-major addressing, 128 bytes per column. Selected when the game header's ROM-type byte is non-zero. **Contradicted and corrected:** this mode was formerly described as "Gauntlet scrolling … set when a Gauntlet game ROM is detected"; Gauntlet II never selects it, and the horizontal scrolling of the text overlay does not depend on it. |

---

## 10. Scroll Registers

**Confidence: Verified** from direct game/OS accesses. The vertical register
overlays the last alpha-RAM word by hardware design. The vertical counter
rollover described in §4 is independent of the game-level horizontal and
vertical wrap flags.

| Address | Description |
|---------|-------------|
| `0x905F6E` | Playfield vertical scroll (word) |
| `0x930000` | Playfield horizontal scroll (word) |

The registers are loaded from shadow copies in RAM once per field. While the OS
owns the interrupt, its VBLANK handler (0xE5E) does it from:
- `0x904006` = `pf_vscroll_hi` (during play the same word is the frame counter)
- `0x90400A` = `pf_vscroll_lo`
- `0x904008` = `pf_hscroll`

During play `game_vblank` does it instead (0x4018E–0x401A2): it writes
`(0x90400A << 7) | 0x90400C` to `0x905F6E`, where `0x90400C` stays zero after
boot, and `0x904008` to `0x930000`. The game's own code moves only the shadows
(`main_scroll_playfield`, `scroll_to_slot`); the registers, and so the screen,
follow at the next VBLANK. A field is therefore scrolled by the camera of the
pass before the one running during it (§4.3). MAME takes the scroll the same
way: its playfield and MOB scroll are set from these two registers when they
are written.

---

## 11. Software Notes

- The **SLAPSTIC chip** performs bank switching for the level-data ROM (`row10.bin`). Bank switching is triggered by the CPU performing a specific read-write sequence to special addresses in the 0x38000–0x3FFFF range. Three slapstic helper functions at 0x56E58, 0x56E6E, and 0x56E84 manage this. **Confidence: Verified.**
- **Verified:** the **6502 sound CPU** interface is software-managed: the game
  writes command bytes to `0x803171`, reads responses from `0x80300F` (or the
  OS lane at `0x80300E`), and the OS maintains send/receive queues.
- **Verified:** the **28C04A EEPROM** stores 4 Kbit (512 bytes). It is decoded
  across the 1 KB CPU aperture `0x802000–0x8023FF`, with its 512 data bytes on
  the low byte lane at odd addresses `0x802001–0x8023FF`. Writes use the
  `0x803150` unlock, and the OS queues one byte per VBLANK with XOR checksums
  and retry logic.
