# Choose your starting Rookie in the new-game intro

## Context

A new game always gives you Agumon. The vanilla intro has a hidden quiz: Jijimon asks "Do you have a Digivice?" and "day or night?". The answers set PStat `0xFE`, and `src/Main.cpp` (`newGame`, around line 719) maps it to a partner: `0xFE == 0 ? AGUMON : GABUMON`. In practice almost everyone ends up with Agumon.

The goal is to let the trainer pick any of the 9 vanilla Rookies. Right after the partner is named (Jijimon's "Good Name."), Jijimon asks whether the trainer remembers what their Rookie is.
- **Yes:** pick from the Rookies, in paged choice boxes with "More…", then confirm.
- **No:** keep the vanilla quiz result (Agumon or Gabumon).

**Branch:** a new branch `dev/choose-rookie` from `origin/main`. Main already has the dialogue tools and the C++ ports of the ending (ENDI), Machinedramon's arrival (EAB) and the tournament schedule (DGET).

**Separate folder:** this folder is on `dev/add-digimon`, with uncommitted work from the Tentomon session, so the work goes in its own folder `../DW1-SydPatches-rookie`. It's a git worktree with symlinks to `extract/` and `.macos-toolchain/`. That's how the PR #1 merge was built and checked.

## How the intro works today

- **The intro is native code, not a map script.** `newGameScene()` (`src/Main.cpp:427`) calls the vanilla `newGameStateMachine()` (0x8010c7ac, not decompiled) every frame until it returns true. Then the NEWGAME movie plays, and `initializePartner(starter, …)` and `setDigimonRaised(starter)` run.
- **Its text** is in MAPHEAD.SCN section `0x4D6` (1238), lines 16–32. They're the `[0x56e2]`…`[0x5a6a]` entries in `dialogue/maphead.txt`.
- **The intro's states** that matter:
  - 8 and 9 write `0xFE` = 0 (Agumon) or 1 (Gabumon).
  - 17–27: naming the tamer, then the partner.
  - 28: "Good Name.", then 30.
  - 30: "That's all the questions I have. See ya later!", then 31.
  - 31: closes the box and returns 1.
  - States 1 (waiting for the textbox) and next-state work like `SCRIPT_STATE_2` / `SCRIPT_NEXT_STATE_2`. The textbox code sets `state = next + selection` after a choice (`src/VanillaTextbox.cpp:276-315`).
- **Reusable helpers** in `src/Script.cpp`:
  - `showMapheadTextbox` and `showMapheadSelection`, at lines 599–655.
  - Both point `SCRIPT_POINTER` at a text and call `showTextboxReady`.
  - The DGET port points `SCRIPT_POINTER` at its own data the same way (`src/DGET/TournamentSchedule.cpp:440-460`).
- **No room for new text in MAPHEAD:** it has only 314 bytes free, and `dw1script.py` can only replace texts, not add them. The new lines need their own storage.

## Approach

### 1. Run the new question from `newGameScene`, between "Good Name." and "That's all…"

- **Where it hooks in:** in the `newGameScene()` loop, before calling `newGameStateMachine()`. When the vanilla intro is about to enter state 30 and the Rookie question hasn't run yet, run our own C++ step function instead of the vanilla one.
- **After the question:** our function sets the state back to 30, so the vanilla "That's all…" and the close/return run unchanged.
- **Check first:** confirm from the disassembly which global holds the intro state (the search found `gp-27442`). If it is `SCRIPT_STATE_2` (0x80134ffa), use that name; otherwise add a label in `asm/SLUS_labels.asm` and `src/extern/dw1.hpp`.
- **Why this way:** no asm patch to the vanilla jump table. The rename path in Jijimon's house (script routine 32, which also runs `newGameStateMachine`) is untouched, because the hook only lives in `newGameScene`.
- **New file:** `src/NewGameRookie.cpp/.hpp`, with:
  - `bool tickRookieQuestion()`, which returns true when done;
  - a small state enum;
  - the Rookie list `{AGUMON, GABUMON, PATAMON, ELECMON, BIYOMON, KUNEMON, PALMON, BETAMON, PENGUINMON}` (same order as `src/PlayerChartView.cpp:170-178`).
- **Add it to the build** in `src/compile.sh`, next to the other SLUS C++ files.

### 2. The dialogue flow

Jijimon speaks each line, like the rest of the intro.

1. "Can you remember what your Rookie is?" → Yes / No.
2. **No:** "That's alright. I'll remember for you." Keep `0xFE` from the quiz, then go to state 30.
3. **Yes:** "Which one was it?" → pages of choices, two Rookies plus "More…" each:
   - Agumon / Gabumon / More…
   - Patamon / Elecmon / More…
   - Biyomon / Kunemon / More…
   - Palmon / Betamon / More…
   - Penguinmon / More… (back to the first page)
4. Picking a Rookie → "{that Rookie}, right?" → Yes / No.
   - **Yes:** store its index and go to state 30.
   - **No:** back to the first page.

Exact wording can be tuned later in the text file below.

### 3. Storing the new text

- **The text file:** `dialogue/newgame.txt`, in the same `[name]` + lines format as the other dialogue files, with tags such as `{partner}` and `{digimon:N}`.
- **The generator:** `tools/scripts/dw1newgame.py`. It encodes each entry with `dw1script.encode_text()` and writes `src/generated/NewGameText.hpp` (byte arrays plus a `const uint8_t*` table).
- **Wiring:**
  - `rebuild.sh` runs the generator before `src/compile.sh`.
  - `.gitignore` gets `src/generated/`.
  - The Makefile `verify` target gets a check that the file encodes.
- **Showing the text:** `NewGameRookie.cpp` uses a helper, `showText(const uint8_t* text, bool selection, count)`. It mirrors `showMapheadTextbox` / `showMapheadSelection` (save `SCRIPT_POINTER`, point it at our text, `showTextboxReady(0, JIJIMON speaker)`, set `SELECTION_COUNT` / cursor and `ACTIVE_INSTRUCTION = 100`, restore). It also sets the same waiting state and next state as the vanilla intro, so `VanillaTextbox.cpp` advances us.
- **The confirm line:** "{Rookie}, right?" uses `{digimon:254}`, which shows the name of the type stored in PStat 0xFE.

### 4. Turning the answer into the partner (`src/Main.cpp`, `newGame`)

- **What 0xFE holds:** the quiz writes 0 (Agumon) or 1 (Gabumon). The question writes the picked Rookie's `DigimonType` instead (3, 17, 31…), which never collides with 0 or 1. That way the confirm line can show the name with `{digimon:254}`.
- **Saying No at the confirm** puts the quiz value back.
- **Mapping:** `getStarterRookie()` in `NewGameRookie.cpp` replaces the ternary. 1 gives Gabumon, a Rookie's type gives that Rookie, anything else gives Agumon.

### 5. Starting moves for every Rookie (`src/Partner.cpp`, `initializePartner`, about line 1929)

- **Today:** only Agumon gets `moves[0] = 0x2E` + `learnMove(2)` (Spit Fire), and only Gabumon gets `0x30` + `learnMove(0x2B)` (Sonic Jab). The finisher in `moves[3]` is already generic.
- **The change:** a table of {Rookie, move-list index} that sets `moves[0] = 46 + index` and `learnMove(getDigimonData(type)->moves[index])`. Agumon (index 0) and Gabumon (index 2) give exactly the vanilla values. Proposed starting moves, each a weak move the Rookie already learns:

| Rookie | Starting move |
|---|---|
| Patamon | Sonic Jab (index 0) |
| Elecmon | Static Elect (index 3) |
| Biyomon | Spit Fire (index 0) |
| Kunemon | Static Elect (index 0) |
| Palmon | Poison Claw (index 0) |
| Betamon | Static Elect (index 0) |
| Penguinmon | Ice Needle (index 3) |

### 6. Docs

- **README:** add a short "Choose your starting Rookie" note to the changes list.
- **Plan copy:** put a copy of this plan in `docs-dev/choose-rookie.md` on the branch.

## Files

- `src/Main.cpp`: `newGameScene` hook, starter lookup.
- `src/NewGameRookie.cpp/.hpp` (new): the question state machine, the text helper, the Rookie list.
- `src/Partner.cpp`: starting moves for all Rookies.
- `src/compile.sh`, `rebuild.sh`, `Makefile`, `.gitignore`: build wiring.
- `dialogue/newgame.txt` (new) and `tools/scripts/dw1newgame.py` (new): the text and its encoder.
- Possibly `asm/SLUS_labels.asm` and `src/extern/dw1.hpp`: a label for the intro state, if it isn't `SCRIPT_STATE_2`.

## Verification

1. **Build:** `make build` in the worktree passes, with the armips "space left" notices still positive, and `make verify` passes, including the new text-file check.
2. **OpenEmu** (`make play`, then re-import the disc), starting a new game each time:
   - Answer the quiz for Agumon, name both, say **No**: the partner is Agumon.
   - Quiz for Gabumon (No Digivice, then No friends), say **No**: the partner is Gabumon.
   - Say **Yes**, page through all five pages (check "More…" wraps from Penguinmon back to Agumon), pick Penguinmon, say No at the confirm, then pick Kunemon and say Yes: the partner is Kunemon with Static Elect and its finisher. Check the Digimon's name, the stats screen, the first meal and the first battle.
   - Spot-check two more Rookies, for example Palmon and Elecmon. Their models, raise data and sleep times come from `initializePartner(type)`.
   - Press △ during the new question: it must not skip or soft-lock, since trigger 49 blocks cancel in the intro.
3. **Regressions:**
   - Rename at Jijimon's house ("Enter Name") still works.
   - Continue on an old save still loads its partner.
   - The ending/credits partner reload still works (`Main.cpp:734/751` use `SAVED_PARTNER_TYPE`).
