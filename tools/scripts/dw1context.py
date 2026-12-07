"""Where each line of dialogue is used: map, scene (script section) and speaker.

Read from the original game files, used by the dialogue editor (tools/dialogue-editor).

    python3 tools/scripts/dw1context.py <extract/DIGIMON> [out.json]

- MAPHEAD.SCN has one section per map screen that runs setScript (0xFB) with the DG.SCN script the screen uses.
- Map files list the Digimon standing on a map with their script id; talking to one runs that section of the map's
  script (src/Tamer.cpp). Tile triggers 50-79 run when stepped on, 80-109 when examined with X.
- setDialogueOwner (0x1B) picks the speaker of the following text boxes (src/Script.cpp getSpeakerName).
"""
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dw1script as d  # noqa: E402

OP_SET_SCRIPT, OP_SET_OWNER = 0xFB, 0x1B
OP_JUMP_FILE_LINK, OP_JUMP_FILE = 0x14, 0x17  # (script, section) of another script
MAP_ENTRIES, DIGIMON_DATA = 0x801292D4, 0x8012CEB4
MAP_ENTRY_SIZE, DIGIMON_DATA_SIZE = 16, 52
SPECIAL_SPEAKERS = {200: "Sign", 201: "Box", 202: "Betamon", 203: "Coelamon", 204: "Tanemon", 205: "Palmon",
                    0xFC: "Partner", 0xFD: "Tamer"}
MAPHEAD_SHARED = {**{i: "Shop" for i in range(1220, 1231)}, 1241: "Arena tournament", 1242: "Arena tournament", 1245: "Using an item",
                  1246: "Partner", 1250: "Partner needs the toilet", 1252: "Arena"}


def map_names(root):
    src = open(os.path.join(root, "src", "MapData.cpp"), encoding="utf-8").read()
    return re.findall(r'^\s*"([^"]*)",', src, re.M)


class Game:
    def __init__(self, extract_dir, repo_root):
        self.dir = extract_dir
        slus = open(os.path.join(extract_dir, "SLUS_010.32"), "rb").read()
        load = struct.unpack_from("<I", slus, 0x18)[0]
        addr = lambda a: a - load + 0x800  # noqa: E731
        self.digimon = []
        for i in range(180):
            o = addr(DIGIMON_DATA) + i * DIGIMON_DATA_SIZE
            self.digimon.append(slus[o:o + 20].split(b"\0")[0].decode("ascii", "replace"))
        names = map_names(repo_root)
        self.maps = []
        for i in range(255):
            o = addr(MAP_ENTRIES) + i * MAP_ENTRY_SIZE
            file = slus[o:o + 10].split(b"\0")[0].decode("ascii", "replace")
            n8, n4, name = slus[o + 10], slus[o + 11], slus[o + 15]
            self.maps.append({"id": i, "file": file, "n8": n8, "n4": n4,
                              "name": names[name] if name < len(names) else ""})

    def npcs(self, map_id):
        """[(script id, Digimon name)] of the Digimon placed on a map."""
        m = self.maps[map_id]
        path = os.path.join(self.dir, "MAP", f"MAP{map_id // 15 + 1}", m["file"] + ".MAP")
        if not m["file"] or not os.path.exists(path):
            return []
        data = open(path, "rb").read()
        header = 1 + (m["n8"] + m["n4"] + 1 if m["n8"] or m["n4"] else 0)
        try:
            return self._read_npcs(data, struct.unpack_from("<I", data, header * 4)[0] + 60 * 2)  # skip MapWarps
        except (struct.error, IndexError):
            return []

    def _read_npcs(self, data, pos):
        count = struct.unpack_from("<h", data, pos)[0]
        pos += 2
        out = []
        for _ in range(count):
            typ, script_id = struct.unpack_from("<h", data, pos)[0], struct.unpack_from("<h", data, pos + 20)[0]
            waypoints = struct.unpack_from("<h", data, pos + 66)[0]
            out.append((script_id, self.digimon[typ] if 0 <= typ < len(self.digimon) else f"Digimon {typ}"))
            pos += 84 + 6 * waypoints
        return out


def set_scripts(script):
    """[(script id, screen id)] of every setScript instruction."""
    return [struct.unpack_from("<HH", script.data, p + 2) for p in script.instructions if script.data[p] == OP_SET_SCRIPT]


def file_jumps(script):
    """[(instruction pos, target script, target section)] of jumps into other scripts."""
    out = []
    for p in sorted(script.instructions):
        if script.data[p] in (OP_JUMP_FILE_LINK, OP_JUMP_FILE):
            target, section = struct.unpack_from("<HH", script.data, p + 2)
            out.append((p, target, section))
    return out


def sections_reaching(script):
    """{instruction pos: [section ids whose flow reaches it]}."""
    out = {}
    for sid, start in script.sections:
        seen, work = set(), [start]
        while work:
            pos = work.pop()
            while pos in script.instructions and pos not in seen:
                seen.add(pos)
                out.setdefault(pos, []).append(sid)
                size, refs = script.instructions[pos]
                work += [d.u16(script.data, r) for r in refs]
                if not d.decode(script.data, pos)[2]:
                    break
                pos += size
    return out


def section_label(sid, npc_names, maphead=False, maps=None, called=None):
    if called:
        return f"Continued from {called}.txt"
    if maphead:
        if sid < 255 and maps:
            m = maps[sid]
            return f"Entering {m['name'] or m['file']} ({m['file']})"
        return MAPHEAD_SHARED.get(sid, f"Shared script {sid}")
    if 5 <= sid < 50:
        return f"Talking to {' / '.join(npc_names)}" if npc_names else f"Talking to Digimon #{sid}"
    if 50 <= sid < 80:
        return f"Stepping on a spot (trigger {sid})"
    if 80 <= sid < 110:
        return f"Examining something (trigger {sid})"
    if sid == 254:
        return "Entering the map"
    return f"Section {sid}"


def trace_texts(script, speaker_name):
    """{text pos: {"sections": [ids], "speakers": [names]}} following the flow from every section."""
    out = {}
    for sid, start in script.sections:
        initial = sid if 5 <= sid < 50 else None
        seen = set()
        work = [(start, initial)]
        while work:
            pos, speaker = work.pop()
            while pos in script.instructions and (pos, speaker) not in seen:
                seen.add((pos, speaker))
                size, refs = script.instructions[pos]
                op = script.data[pos]
                if op == OP_SET_OWNER:
                    speaker = script.data[pos + 1]
                elif op in (d.OP_TEXTBOX, d.OP_CHOICE):
                    entry = out.setdefault(pos, {"sections": [], "speakers": []})
                    if sid not in entry["sections"]:
                        entry["sections"].append(sid)
                    name = speaker_name(speaker) if op == d.OP_TEXTBOX or speaker is not None else None
                    if name and name not in entry["speakers"]:
                        entry["speakers"].append(name)
                work += [(d.u16(script.data, r), speaker) for r in refs]
                _, _, falls = d.decode(script.data, pos)
                if not falls:
                    break
                pos += size
    return out


def build(extract_dir, repo_root):
    game = Game(extract_dir, repo_root)
    dg, maphead_data, blocks = d.load(os.path.join(extract_dir, "SCN"))
    maphead = d.Script(maphead_data, True)
    scripts = {i: d.Script(b) for i, b in enumerate(blocks) if i and d.is_script(b)}

    screens = {}  # script id -> [screen ids]
    for script in [maphead] + list(scripts.values()):
        for script_id, screen in set_scripts(script):
            if screen < 255 and screen not in screens.setdefault(script_id, []):
                screens[script_id].append(screen)

    # scripts reached by jumping from another script run on the caller's map
    named = {"maphead": maphead, **{d.dg_name(i)[:-4]: s for i, s in scripts.items()}}
    called_from = {}  # script id -> [(caller name, caller section)]
    called_sections = {}  # script id -> {section: caller name}
    for name, script in named.items():
        reach = sections_reaching(script)
        for pos, target, section in file_jumps(script):
            for sid in reach.get(pos, []):
                if (name, sid) not in called_from.setdefault(target, []):
                    called_from[target].append((name, sid))
                called_sections.setdefault(target, {}).setdefault(section, name)
    direct = {k for k, v in screens.items() if v}
    changed = True
    while changed:
        changed = False
        for target, callers in called_from.items():
            if target in direct:
                continue  # has its own map, a call from elsewhere doesn't move it
            for name, sid in callers:
                inherited = ([sid] if sid < 255 else []) if name == "maphead" else screens.get(int(name[3:]), [])
                for screen in inherited:
                    if screen not in screens.setdefault(target, []):
                        screens[target].append(screen)
                        changed = True

    result = {"maps": [{k: m[k] for k in ("id", "file", "name")} for m in game.maps], "scripts": {}}

    for i, script in scripts.items():
        npc = {}
        for screen in screens.get(i, []):
            for script_id, name in game.npcs(screen):
                npc.setdefault(script_id, [])
                if name not in npc[script_id]:
                    npc[script_id].append(name)

        def speaker_name(s, npc=npc):
            if s is None or s == 0xFF:
                return None
            if s in SPECIAL_SPEAKERS:
                return SPECIAL_SPEAKERS[s]
            return " / ".join(npc[s]) if s in npc else f"Digimon #{s}"

        result["scripts"][d.dg_name(i)[:-4]] = {
            "screens": sorted(screens.get(i, [])),
            "sections": {sid: section_label(sid, npc.get(sid, []), called=None if i in direct else called_sections.get(i, {}).get(sid))
                         for sid, _ in script.sections},
            "calledFrom": [{"script": n, "section": sid} for n, sid in called_from.get(i, [])],
            "texts": {f"{p:#06x}": v for p, v in trace_texts(script, speaker_name).items()},
        }

    result["scripts"]["maphead"] = {
        "screens": [],
        "calledFrom": [],
        "sections": {sid: section_label(sid, [], True, game.maps) for sid, _ in maphead.sections},
        "texts": {f"{p:#06x}": v for p, v in
                  trace_texts(maphead, lambda s: SPECIAL_SPEAKERS.get(s) if s not in (None, 0xFF) else None).items()},
    }
    return result


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data = build(sys.argv[1], repo)
    text = json.dumps(data, indent=1)
    if len(sys.argv) > 2:
        open(sys.argv[2], "w", encoding="utf-8").write(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
