# Dialogue

Every line of map dialogue in the game, extracted from `SCN/DG.SCN` (one `dg_NNN.txt` per map script) and
`SCN/MAPHEAD.SCN` (`maphead.txt`, dialogue shared by all maps). `rebuild.sh` compiles these files back into the disc,
so editing a file and rebuilding is all it takes. Lines may get longer or shorter; jumps inside the scripts are
rewritten automatically.

## Editor

```sh
make editor     # or: python3 tools/dialogue-editor/server.py
```

opens a local web page (http://localhost:8765) to browse and edit these files:

- left: every script grouped by map, plus a search over all dialogue
- middle: the text boxes of a script, grouped by scene (talking to a Digimon, stepping on a spot, entering the map...)
- right: where the selected line appears (map, scene, speaker, line in the file), the lines around it, an in-game
  style preview and the original text

Save with the button or Cmd+S, it writes the `dialogue/*.txt` file. Then run `bash rebuild.sh` to build the disc.
The context comes from `tools/scripts/dw1context.py`, which reads the original game files in `extract/`.

## Format

```
[0x0170 textbox]
Welcome to Digimon World!
```

- The header names the text's position in the original script. Don't change it.
- Each line under it is one line in the in-game text box. `{empty}` is an empty line.
- `[... choice]` entries are the question shown with a Yes/No style choice.

Tags:

| Tag | Meaning |
|---|---|
| `{tamer}` / `{partner}` | the player's / partner's name |
| `{color:N}` | text colour (1 = normal, 6 = player name, 7 = speaker, 10 = partner) |
| `{digimon:N}` `{item:N}` `{move:N}` `{cup:N}` `{music:N}` | a name taken from the given stat slot |
| `{money}` `{merit}` `{shopvalue}` `{pstat:N}` `{wins}` `{losses}` `{cupswon}` | numbers |
| `{triangle}` `{circle}` `{square}` `{cross}` | button symbols |
| `{raw:hex}` | bytes the tool doesn't know, kept as they are |

`{raw:0000}` in the middle of a line ends that line early in the original game; whatever follows it is never shown.

Only the printable ASCII characters `!` to `~` and spaces can be used.

## Limits

- Keep lines about as long as the original ones: text boxes have a fixed width and longer lines may be cut off or
  overflow the box.
- A map script can grow to 16384 bytes (most are well below 13000). `MAPHEAD.SCN` has only ~300 bytes to spare, so
  keep `maphead.txt` edits close to the original length.

The build stops with an error when a limit is exceeded.

## Tools

```sh
python3 tools/scripts/dw1script.py verify  extract/DIGIMON/SCN             # self-check against the original files
python3 tools/scripts/dw1script.py extract extract/DIGIMON/SCN dialogue    # re-extract (overwrites your edits!)
```
