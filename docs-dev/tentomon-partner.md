# Plan: Tentomon as a raisable partner

Goal: make Tentomon (`DigimonType::TENTOMON`, id 111, an NPC-only Rookie) a partner you can raise, evolve into Kabuterimon,
and take into battle. No game code has been changed yet. This is the research and the order of work.

Short version:

- **Keep id 111 and widen the partner tables.** Don't move Tentomon into an existing partner's slot. Every id-based
  table and range check that matters is listed below. There are about a dozen, all small.
- **Model, texture and battle mostly work already.** TENT.MMD fits the partner buffer, the texture slot has a fixed
  size, and all of Tentomon's battle and tech animations exist.
- **The real work is field animations.** Tentomon lacks 31 of the 51 animation slots, and the partner code waits
  for some of them to finish. Without a fallback table, feeding, sleeping or using the toilet can softlock the game.
- **Audio needs one change.** The battle voice already works. Field sounds fall back to Monzaemon's bank and
  should use bank 1, like every other Rookie (section 6).
- **First test:** start a new game with Tentomon as the starter, with Tentomon borrowing Kunemon's table rows, and walk
  around in OpenEmu (milestone at the end).

---

## 1. Partner tables and id assumptions

### Tables in the relocated data block (`asm/GameData.asm`)

| Table | Row size | Rows now | Address (syms.txt) | Read by |
|---|---|---|---|---|
| `RAISE_DATA` (`asm/RaiseData.asm`) | 0x1C | 67 (0–66) | 0x8011D6D0 | `getRaiseData()` in `src/Helper.hpp:235`, plus vanilla overlays TRN_REL, TRN2_REL and EVL_REL through `asm/RaiseDataReloc.asm` (`RAISE_DATA+0x14` training type, `+0x09`, `+0x0A`, `+0x15` default weight) |
| `EVO_REQ_DATA` (`asm/EvoReqs.asm`) | 0x1C | 63 (0–62) | 0x8011DE24 | `src/Evolution.cpp:84,170` |
| `EVO_GAINS_DATA` (`asm/EvoGains.asm`) | 0x0E | 67 (0–66) | 0x8011E508 | vanilla EVL_REL only (`asm/EvoDataReloc.asm`) |
| `EVO_PATHS_DATA` (`asm/EvoPaths.asm`) | 0x0B (5 from + 6 to) | 63 (0–62) | 0x8011E8B2 | `src/Evolution.cpp:143,162`, `src/PlayerChartView.cpp:477` |

None of these accessors check the index. With id 111 every one of them reads past the end of its table into the next
table, the naming data or the fonts.

Space: the data area `0x8011D190–0x8012344C` is full (56 bytes left). Padding all four tables out to row 111 adds
about 3.8 KB (Raise +1260, Reqs +1372, Gains +630, Paths +539), so the widened tables (about 9 KB in all) have to move.
The block was set up to be moved: every user references it by label, including the overlay patches.

The `Empty space left` notices from `make build` (2026-12-09, `main` plus the milestone) show the code caves are
nearly full (Cave3 1,500 bytes, Cave5 4,764), but two data areas in `asm/GameData.asm` are empty:

- `0x80123860–0x80124C0C` ("override some menu data"): 5,036 bytes
- `0x8012A84C–0x8012BBD0` (the vanilla evo reqs and stat gains, now unused): 4,996 bytes

Neither holds all four widened tables, but split in two they fit: Raise + Gains (3,136 + 1,568 = 4,704 bytes) in one,
Reqs + Paths (3,136 + 1,232 = 4,368 bytes) in the other. That also frees the 5.3 KB they use now.

A compact alternative is to append only one row per table (index 67) and map 111 to 67 through one `partnerRow(type)`
function. That saves the 3.8 KB, but the vanilla EVL_REL and TRN_REL code indexes `RAISE_DATA` and `EVO_GAINS_DATA`
with the raw type. Those overlay instructions would need patching too. Full widening is simpler and safer.

### Code that assumes partners have low ids

| Where | What | Needed for Tentomon |
|---|---|---|
| `src/GameState.cpp:8,16` `setDigimonRaised` / `hasDigimonRaised` | raised flag = trigger `0x200 + type`, rejected for `type >= PANJYAMON` (63) | Map Tentomon to one free trigger. Trigger `0x200+63` (0x23F, Panjyamon's slot) is never set by code. `0x200+111` = 0x26F (623) also fits, because the debug menu shows triggers exist up to 800. Before choosing, check that no map script uses that trigger. Without a flag, Tentomon never shows on the chart and the "prefer Digimon you haven't raised" rule in `calculateRequirementScore` never applies to it. |
| `src/Tamer.cpp:672` `hasAllDigimonRaised` | loops `BOTAMON..WEREGARURUMON` | Leave it. The "raised all" medal stays as in vanilla. |
| `src/Tamer.cpp:684` `hasAllCards` | loops 66 **card** ids, not types | Nothing. Card #53 is already Tentomon (`CARD_DATA` holds type 111). |
| `src/DigimonData.hpp:8` `itemTakeDistance[67]` | read with the partner type in `Partner.cpp:1182,1195,1202` (feeding) | **Out of bounds.** Add a guard or a row. Use 10, like the other Rookies. |
| `src/Sound.cpp:155` `getSoundBank`, `:404` `loadVLALL` | field sound bank (`DIGIMON_VLALL_SOUND_ID[66]`), falls back to bank 15 for `type > METALETEMON` / `> 65` | **Wrong bank:** 15 is Monzaemon's. Use bank 1, like every other Rookie. See section 6. |
| `src/DigimonData.cpp` `digimonSprites` | chart and stats sprite | Already has Tentomon (`uvX 0xA0, uvV 0x60, tpage 24`). Nothing. |
| `src/PlayerChartView.cpp` chart | 12 columns × 9 rows. The Rookie column (Agumon … Penguinmon) is full, and a 10th row (y = 43 + 19·9) runs off the 240-line screen | Needs a layout decision: a second Rookie column, or two narrower columns. The detail view (`renderDetail`) only needs `EVO_PATHS_DATA[111]`. The chart can wait until the end. |
| `src/StatsView.cpp:629`, `src/Entity.cpp:745` | 3D view of the partner in the stats screen, uses `RaiseData.viewX/Y/Z` | Covered by the new Raise row. Copy Kunemon's or Agumon's camera values and tune them. |
| `src/Map.cpp:632`, `src/ScriptEngine.cpp:557`, `src/ItemEffects.cpp`, `src/ItemFunctions.cpp:356`, `src/Partner.cpp` (many) | `getRaiseData(PARTNER_ENTITY.type)` | Covered by the new Raise row. |
| `src/Battle.cpp:97` battle music | `type - 67` into a 45-entry table | 111 − 67 = 44, inside the table. Nothing. |
| `src/Helper.hpp:194` `isValidDigimon`, `src/DigimonData.cpp:376` `hasValidSprite` | upper bound is `NPC2_METALGREYMON` | Nothing. |
| Save data | the partner's type is stored as a plain id with the rest of the partner entity. Triggers fit in the saved trigger range. | Nothing. A save with a Tentomon partner won't load correctly in a build without this work. |
| `CARD_DATA`, medals | per card and per medal, not per type | Nothing. |

### Widening vs. swapping into an existing slot

**Swapping** means giving an existing partner id (for example Kunemon, 32, another insect that already evolves into
Kabuterimon) Tentomon's file name (`DIGIMON_FILE_NAMES`), `DigimonData` row (name, bones 28 → 27, moves) and skeleton
(`DIGIMON_SKELETONS`).

- For: every partner table, flag, chart cell, card and evolution link already works.
- Against: ids are shared by the whole game. Every wild, NPC and scripted Kunemon would turn into Tentomon, including
  enemies, cards, the chart cell, map scripts that check for Kunemon, and Kunemon's own evolutions. Kunemon is gone as
  a partner. Battle data per id (moves, finisher) would stop matching Kunemon's behaviour. It is a hidden global
  change that's hard to undo cleanly.

**Widening** keeps id 111 and adds rows for it.

- For: nothing that exists changes. Wild Tentomon stays as it is, Kunemon stays as it is, and the changes are
  additive. If something reads an unwidened table, it shows up quickly as a wrong value for Tentomon only.
- Against: you have to find every id-indexed table (done above), and the data block has to move.

**Recommendation: widen.** It's safer because the risk stays with Tentomon. A swap changes every map and battle where
Kunemon appears, in ways that are hard to see. A slot swap is still useful as a throwaway test (milestone below),
done as a type alias instead of editing Kunemon's data.

## 2. Animations

Animation tables were parsed from the MMD files (offset table at `mmd[1]`, a zero entry means the animation is
missing). Partner Rookies have a 54-entry table with about 44 animations. TENT.MMD has a **51-entry table with 20
animations**:

- Tentomon has: `0 1 2 4 19 33 34 35 36 37 40 41 42 43 44 46 47 48 49 50`
- Agumon has: `0–5 7–19 21–25 27 28 33–37 40–44 46–53`
- Every model lacks 6, 20, 26, 29–32, 38, 39 and 45. Those ids are never needed.

What the code uses (from the `startAnimation` calls) and what Tentomon is missing:

| Id | Used for (where) | Tentomon |
|---|---|---|
| 0 | idle (everywhere) | ✅ |
| 1 | tired or sick idle (`setPartnerIdle`) | ✅ |
| 2 | walk (`setPartnerSlowWalking`, scripts) | ✅ |
| 3 | tired walk | ❌ |
| 4 | run / sprint, wild poop start | ✅ |
| 5 | happy idle (`updateConditionAnimation`) | ❌ |
| 7 | unhappy idle | ❌ |
| 8 | eat (`tickFeedItem`, eating poop) — **waits for the end** | ❌ |
| 9 | sleeping (`tickSleep`) — waits for the end | ❌ |
| 10 | toilet squat (`tickPartnerToilet`, wild poop) — waits for the end | ❌ |
| 11 | sleep transition, praise reaction (`Tamer.cpp:350`) | ❌ |
| 12 | scolded (`Tamer.cpp:365`), after pooping — waits for the end | ❌ |
| 13 | refuses item — waits for the end | ❌ |
| 14–18 | condition loops: sick/injured, hungry, poopy, sleepy, tired | ❌ |
| 19 | unhappy condition | ✅ |
| 21–25, 27 | scripts, scold variant 25 (`ITEM_SCOLD_FLAG`) | ❌ |
| 33, 34 | battle idle, slowed (`Battle.cpp:449`, VS) | ✅ |
| 35–37, 40–44 | battle start (36), hits, VS win (0x2A = 42), KO (0x2C = 44) | ✅ |
| 46–50 | tech `i` = animation `46 + i` (`entityGetTechFromAnim`) | ✅ for all 5 of its moves |

Scripts (`ScriptEngine.cpp:574–595`) and the vanilla evolution overlay (EVL_REL) can also play partner animations by
id. Their ids come from script data, so test those scenes by playing them.

**Why "missing → do nothing" isn't enough:** `startAnimation` (`src/Model.cpp:1080`) returns early when the
table entry is 0, and the previous animation keeps playing. Several partner states then wait for
`frameCount <= animFrame` on the animation they think they started (feeding state 5, sleep, toilet, scold, refuse).
With a looping idle still running, they may never get there, and the game softlocks.

### Options

1. **Fallback table (do this first).** In `startAnimation`, when `animPtr[animId] == 0` and the entity is the partner,
   look the id up in a small per-Digimon remap table and play a substitute that does end, instead of returning. A
   starting point for Tentomon, to be checked by watching it in OpenEmu:
   3 → 2, 5 → 42 (victory), 7/12/13/25 → 19, 8 → 37 or 40, 9 → 44 (KO pose) or 1, 10 → 1, 11 → 36,
   14–18 → 1, other ids → 0. This is cheap and fixes the softlocks, but some scenes look odd (eating looks like
   an attack).
2. **Retarget animations from another model.** No model in the game shares Tentomon's skeleton. Tentomon has 27
   bones: body, a head chain, a wing group under bone 8, and six two-bone limbs on the body. The closest donors are
   Kabuterimon (`KABU`, 28 bones, also has wings and four arms plus legs, 47 animations) and Kunemon (`KUNE`, 28 bones,
   a larva, a poor fit). Retargeting needs an offline tool: decode the donor's keyframe stream (format in
   `tickAnimation`, `src/Model.cpp:1140`), map donor bones to Tentomon bones, copy local rotations, keep Tentomon's own
   bone lengths, and write new entries into TENT.MMD's table. The MMD loads by name (`readFile`/`lookupFileSize`), so
   the file can grow. The partner buffer has about 48 KB to spare.
3. **Author new animations.** Same writer as option 2, with keyframes made by hand (or in a script) per pose. It looks
   best but takes the most work. It is the only way to get a true eating or sleeping animation.

Suggested order: option 1 now, then option 2 with Kabuterimon for 8–18 if the fallbacks look bad, and option 3 only
for the few ids that still look wrong. Before option 2, extend `tools/scripts/dw1sprites.py` to render any animation
and frame, so donor and retarget results can be compared on the Mac without the emulator.

## 3. Model and texture memory

- `PARTNER_MODEL_BUFFER` is declared as `98 * 1024` (`src/extern/dw1.hpp:1849`). In `syms.txt` it spans
  0x801878DC–0x801A1398 = 105,148 bytes. `readFile` rounds up to 2048-byte sectors, so TENT.MMD
  (56,724 bytes) takes 57,344 bytes. **It fits, with about 48 KB to spare.** The largest partner files are
  Kabuterimon at 96,284 and H-Kabuterimon at 95,960, so the buffer is sized for them.
- Texture: `loadDigimonTexture` reads `CHDAT\ALLTIM.TIM` at sector `type * 9`, 9 sectors, which is the same 4bpp
  256×128 image with 16 CLUT rows for every id. Tentomon's entry already exists (it is used when Tentomon is an NPC),
  and the partner slot (`pixelPage 0x15`, `pixelOffsetY 0x80`, CLUT `0x7A01`) has a fixed size. **It fits as is.**
- The model path is `CHDAT\MMD3\TENT.MMD` (111 / 30 = 3), built from `DIGIMON_FILE_NAMES`. Nothing to change.
- An NPC Tentomon and a Tentomon partner on the same map use separate model components (`getEntityModelComponent`
  looks NPCs up by type and returns the partner by entity slot). They don't conflict.

## 4. Evolutions

Evolution reads only the current Digimon's `to` list (`getInTrainingEvolutionTarget`, `getRegularEvolutionTarget`)
and the target's `EVO_REQ_DATA` row. `from` lists are only used by the chart. `EVO_GAINS_DATA[target]` gives the stat
gains during the evolution scene (EVL_REL).

**Into Tentomon** (pick one or two In-Training forms, each has 4 free `to` slots):

- Koromon → [Agumon, Gabumon, **Tentomon**]. Easiest to test, since Koromon is the default start.
- Tsunomon → [Elecmon, Penguinmon, **Tentomon**]
- Tentomon's `from`: the chosen In-Training forms.
- New `EVO_REQ_DATA[111]` row. Rookie requirements use the **highest** stat (`highestStatFulfilled`). Pick a stat
  profile that doesn't take over from Agumon and Gabumon, for example Brains / Speed with a weight around 20, and
  keep care mistakes and weight in line with the other Rookies.
- New `EVO_GAINS_DATA[111]` and `RAISE_DATA[111]` rows. Start from Kunemon's (#32) or Biyomon's (#45) rows: hunger
  times, energy, poop timer and size, favourite food, sleep cycle, training type, default weight, and the stats-view
  camera.

**Out of Tentomon:**

- Tentomon `to`: **Kabuterimon** (19), and optionally Kuwagamon (like Kunemon) as a second branch.
- Kabuterimon `from`: [Biyomon, Kunemon, **Tentomon**]. It has 3 free slots.
- Kabuterimon's requirements (`EvoReqs.asm` #19) have a single bonus Digimon (32 = Kunemon), so Tentomon has to meet
  the other three: care, weight, and all stats. That is acceptable. Alternatively, make Tentomon the bonus and drop
  Kunemon's.
- Kabuterimon → H-Kabuterimon / MetalMamemon then work as they do now.

`tools/scripts/dw1evolution.py` and the dialogue/evolution editor (`make editor`) already read these tables. Check
that they accept a row at id 111 once the tables are widened, so the data can be edited there.

## 5. Battle

- `DigimonData[111]`: Insect type (1), Rookie, special Electric (3), moves `[37, 35, 33, 36, 34]`, 5 techs whose
  animations are 46–50, all present. Learning and equipping techs uses `DigimonData.moves` and works with any id.
- **No finisher.** A partner's finisher is the move in its list with an id from 58 to 112
  (`initializePartner`, `Partner.cpp:1923`). Tentomon has none, so `moves[3]` stays `0xFF`, which battle code
  already handles. Agumon, Kunemon and Kabuterimon each have one. Options: ship without one at first, or later add a
  finisher move id to its list. That also needs animation 51, which TENT.MMD lacks (see the animation options).
- All battle animations are present (33–37, 40–44), because Tentomon is already fought as an enemy. VS-mode and
  tournament code use the same ids.
- Battle voice: Tentomon has its own battle bank (68), so nothing is needed. See section 6.
- Battle music, AI, `entityGetTechFromAnim` and `hasAttackEquipped`: nothing id-limited.
- Not checked: whether the vanilla BTL overlay (not yet reimplemented in `src/`) indexes any per-partner table by
  type. Watch for it during the battle test.

## 6. Audio

Each Digimon's sounds come from two files in `SOUND/VHB/`:

| File | Holds | Bank chosen by | Tentomon |
|---|---|---|---|
| `VBALL.VHB` | battle voice, 71 banks of 7 sectors | `DIGIMON_VBALL_SOUND_ID[180]` (`loadDigimonSounds`, `readVBALLSection`) | **Works.** It has its own bank (68), the one used when you fight it. `loadPartnerSounds` loads it into vab 4 for the partner too. |
| `VLALL.VHB` | field sounds, 16 banks of 15 sectors, shared by groups | `DIGIMON_VLALL_SOUND_ID[66]` | **Wrong.** Ids above 65 fall back to bank 15, which only Monzaemon uses. |

Field banks are grouped by stage and body type. Bank 1 is every Rookie (Agumon, Betamon, Gabumon, Elecmon, Patamon,
Kunemon, Biyomon, Palmon, Penguinmon). Bank 8 is the beetles (Kabuterimon, Kuwagamon, H-Kabuterimon). Bank 15 is
Monzaemon alone.

**Change:** use **bank 1** for Tentomon. It then sounds like the other Rookies, and the step up to bank 8 when it
becomes Kabuterimon matches Kunemon's line. The lookup happens in two places in `src/Sound.cpp`, and both need it:

- `getSoundBank` (line 155): partner load (new game, map change), via `loadPartnerSounds`.
- `loadVLALL` (line 404): the evolution scene (`Partner.cpp:1574`), so evolving *into* Tentomon gets the right bank.

Replace both range checks with one helper, for example `fieldSoundBank(type)`: return 1 for `TENTOMON`, 15 for other
ids out of range, and the table value otherwise.

Nothing else is needed. Battle music already covers id 111 (section 1), technique sound effects come with the move,
not the Digimon, and Kabuterimon already has bank 8.

Check by ear in OpenEmu: feed, praise and scold Tentomon and listen to its cries. If bank 1 sounds wrong for it, bank
8 is the other good choice.

## 7. Work order

1. Milestone 0 (below): Tentomon as a starter, borrowing Kunemon's rows.
2. Fallback table in `startAnimation` for the partner, plus the `itemTakeDistance` guard. Test feeding, sleeping,
   toilet, praise and scold.
3. Move the relocated data block to a cave with space, and pad the four tables to row 111 with "empty" rows (`-1` /
   `255` / zeros, the same as unused ids now). Build, and check that nothing changed for existing partners.
4. Real rows for 111: Raise, Reqs, Gains, Paths. Add Tentomon to an In-Training `to` list and to Kabuterimon's
   `from`. Remove the Kunemon alias.
5. Raised flag (trigger mapping).
6. Chart layout.
7. Better animations (retarget or author), and a finisher.

## First milestone to test in OpenEmu

**Status (2026-12-09, `dev/add-digimon`):** built and waiting to be tested in OpenEmu. Done as listed below, with two
changes: the animation fallback is the real table (`getPartnerFallbackAnimation` in `src/Model.cpp`, mostly 37, a
short flinch that doesn't move, for animations the game waits on), and the starter is forced in `src/Main.cpp` with a
`TEST` comment, to remove later.

Smallest change that puts Tentomon on screen as your partner:

1. Add `constexpr DigimonType partnerDataType(DigimonType t) { return t == DigimonType::TENTOMON ?
   DigimonType::KUNEMON : t; }` and use it in `getRaiseData`, `getItemTakeDistance` and the three `EVO_*` lookups in
   `Evolution.cpp`. That's enough for the field. Training and evolution scenes still go through vanilla overlays, so
   don't test those yet.
2. In `src/Main.cpp:718`, make the new-game starter `DigimonType::TENTOMON`.
3. In `startAnimation`, when the animation is missing and the entity is the partner, play 0 instead of returning.
   This is a crude form of option 1, enough to avoid softlocks while you look around.
4. Field sound bank 1 for Tentomon in `src/Sound.cpp` (section 6). It's two lines, and the real fix, not a stand-in.
5. `make build`, delete the old copy from OpenEmu's library, re-import, start a new game.

What to check: the model and texture load in the partner slot. Tentomon follows you and walks and runs. The stats
screen shows its name, sprite and 3D view. Feeding finishes instead of hanging, and the cries sound like a Rookie, not
Monzaemon. A wild battle starts, Tentomon idles, attacks with its techs, uses its own battle voice, and wins or loses
cleanly. If all of that works, the rest of the plan is data and polish.
