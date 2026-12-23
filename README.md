# Syd's DW Patches

This is an attempt to re-implement and patch Digimon World 1 C++ in an ship of theseus style approach, where we re-implement an inject more and more parts of the game.

The main goal is to fix bugs and allow more modding of the game, rather than being a full mod on its own.

Special shoutout goes to Vice04, whose work directly and indirectly contributed to some of the patches.

## How to use

For a native macOS build, follow [the macOS setup instructions](tools/macos/README.md).

This project is not ready for public consumption, you'll have to build it from scratch yourself.

The project comes with a [devcontainer](https://containers.dev/) that contains the necessary tools and compiler. 
Tools like VS Code should be able to run and open it.

Once you've setup the devcontainer, run the `extract.sh <pathToDW1ROM>`/`extract.bat <pathToDW1ROM>` from within the project, to extract the US Version of the original game to use a base files.
After that you can run `rebuild.sh` from within the devcontainer and wait for it to build a `DigimonWorldPatched.bin/cue` that contains the patched version.

### Choose your starting Rookie

After you name your partner on a new game, Jijimon asks if you remember your Rookie. Say yes to pick any of the nine
Rookies (Agumon, Gabumon, Patamon, Elecmon, Biyomon, Kunemon, Palmon, Betamon, Penguinmon); say no to get the one his
earlier questions chose, like the original game. Each Rookie starts with one of its own weak moves.
Jijimon's lines are in [dialogue/newgame.txt](dialogue/newgame.txt); the code is in `src/NewGameRookie.cpp`.

### Make shortcuts

Run `make` to list them. The common ones:

```sh
make setup                                   # first time only (macOS): build the toolchain
make extract DISC='/path/to/Digimon World (USA).bin'
make check                                   # tools and extracted files in place?
make build                                   # build DigimonWorldPatched.bin/.cue
make play                                    # build, then open it in OpenEmu
make editor                                  # dialogue + evolution editor at http://localhost:8765
make verify                                  # self-checks
```

Dialogue editing is described in [dialogue/README.md](dialogue/README.md).
The editor's Evolution tab shows the evolution tree, what each evolution needs, and lets you edit the requirements and
stat changes in `asm/EvoReqs.asm` and `asm/EvoGains.asm`.
The Other Digimon tab lists the Digimon you meet but can't raise (Tentomon, Gekomon, Machinedramon and so on), with
the maps they are placed on and what they drop.

### Sharing a build with someone on Windows

`make patch DISC='/path/to/Digimon World (USA).bin'` builds the game and makes `DigimonWorldPatch.zip`. Send them that
zip: they drag their own US disc file onto `patch.bat` and get the patched game, with nothing to install. The zip only
holds the differences, so it needs the same original disc file you built with. Don't share the built `.bin`, it is the
whole game.

### Evolution, Other Digimon and NPC Battles pages on GitHub Pages

- **[Evolution tree](https://wasartin.github.io/DW1-SydPatches-WM/)**: what evolves into what, and what each
  evolution takes.
- **[Other Digimon](https://wasartin.github.io/DW1-SydPatches-WM/others.html)**: the Digimon you meet but can't
  raise, where they are and what they drop.
- **[NPC Battles](https://wasartin.github.io/DW1-SydPatches-WM/npcs.html)**: the HP, stats, bits and moves of every
  Digimon placed on a map, with how often each move is used.

`make pages` writes a read-only copy of the Evolution, Other Digimon and NPC Battles pages to `docs/` (the pages, their
data as `evolution.json`, `digimon.json` and `npcs.json`, the sprites, no editing). `make pages-preview` builds it and serves it at http://localhost:8766 so you can check it first.

To publish it from your own fork:

1. Run `make pages` and commit `docs/`. Run it again whenever the evolution tables change.
2. Push to your fork, then on GitHub open Settings → Pages, pick "Deploy from a branch", your branch and the `/docs`
   folder.
3. The page appears at `https://<your-user>.github.io/<repo>/` after a minute.

The Digimon sprites are rendered from the game's own 3D models by `tools/scripts/dw1sprites.py`: each model in the
pose of its first animation frame, with its own texture, at 24, 32 and 48 pixels, with a small palette, banded shading
and an outline. The look (size, angle, light, colors) is set by the constants at the top of that script.

Only these two pages are exported. The dialogue page is left out because it would publish the game's script text.
