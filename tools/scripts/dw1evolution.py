"""Evolution data: who evolves into whom and what it takes.

    python3 tools/scripts/dw1evolution.py [out.json]

Sources:
- asm/EvoPaths.asm, asm/EvoReqs.asm, asm/EvoGains.asm: the editable tables, built into the game by GameData.asm
- extract/DIGIMON/SLUS_010.32: Digimon names, levels and types, item names
- src/ItemFunctions.cpp getEvoItemTarget: evolution items
- the rules themselves follow src/Evolution.cpp and src/Partner.cpp (see RULES and SPECIAL below)

save_block() rewrites the values of one Digimon in EvoReqs.asm or EvoGains.asm in place.
"""
import json
import os
import re
import struct
import sys

import dw1sprites

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASM = os.path.join(ROOT, "asm")
SLUS = os.path.join(ROOT, "extract", "DIGIMON", "SLUS_010.32")
DIGIMON_DATA, DIGIMON_DATA_SIZE, DIGIMON_COUNT = 0x8012CEB4, 52, 180
ITEM_PARA, ITEM_SIZE, ITEM_COUNT = 0x801269DC, 32, 128
LEVELS = ["Undefined", "Fresh", "In-Training", "Rookie", "Champion", "Ultimate"]
TYPES = ["Undefined", "Data", "Vaccine", "Virus"]

# hours since the last evolution before the next one is checked (src/Partner.cpp)
EVOLUTION_HOURS = {"Fresh": 6, "In-Training": 24, "Rookie": 72, "Champion": 96}

# EvoReqs field keys in file order
REQ_FIELDS = ["bonusDigimon", "hp", "mp", "offense", "defense", "speed", "brains", "care", "weight", "discipline",
              "happiness", "battles", "techs", "flags", "padding"]
GAIN_FIELDS = ["hp", "mp", "offense", "defense", "speed", "brains", "target"]
PATH_FIELDS = ["from1", "from2", "from3", "from4", "from5", "to1", "to2", "to3", "to4", "to5", "to6"]

# Special evolutions outside the normal tables, from src/Evolution.cpp and src/Partner.cpp.
# from: list of Digimon names, or a level name, or "any"
SPECIAL = [
    {"to": "Sukamon", "from": "any", "how": "The virus bar reaches 16. It goes up by 1 every time the partner poops "
     "on the ground instead of a toilet (also when it wets the bed while sleeping). Happens right away, at any "
     "level.", "source": "src/Partner.cpp tickConditions, createPoopPile"},
    {"to": "Numemon", "from": "Rookie", "how": "A Rookie that reaches 96 hours without any Champion meeting its "
     "requirements (3 points).", "source": "src/Evolution.cpp getRegularEvolutionTarget"},
    {"to": "Vademon", "from": "Champion", "how": "Praise or scold a Champion that has gone 240 hours or more without "
     "evolving: 50% chance each time. At exactly 360 hours the game also rolls the 50% once by itself.",
     "source": "src/Evolution.cpp handleSpecialEvolutionPraise"},
    {"to": "Nanimon", "from": "Rookie", "how": "Scold a Rookie until its happiness is at the minimum (-100). It "
     "evolves right after the scold that gets it there.", "source": "src/Partner.cpp handleScold, "
     "src/Evolution.cpp handleSpecialEvolutionPraise"},
    {"to": "Coelamon", "from": ["Whamon", "Shellmon"], "how": "Praise or scold it during the hour its evolution "
     "timer reads exactly 200 hours: 30% chance each time.", "source": "src/Evolution.cpp "
     "handleSpecialEvolutionPraise"},
    {"to": "Airdramon", "from": ["Birdramon", "Seadramon"], "how": "On waking up from a night's sleep with "
     "discipline 100, happiness 100 and tiredness 0: 30% chance.", "source": "src/Evolution.cpp "
     "handleSpecialEvolutionSleep"},
    {"to": "Ninjamon", "from": ["Vegiemon"], "how": "On waking up with 50 or more battles and discipline 100: 30% "
     "chance.", "source": "src/Evolution.cpp handleSpecialEvolutionSleep"},
    {"to": "Monochromon", "from": ["Drimogemon"], "how": "On waking up with Defense 500 or more and discipline "
     "100: 30% chance.", "source": "src/Evolution.cpp handleSpecialEvolutionSleep"},
    {"to": "Kunemon", "from": "In-Training", "how": "Sleep in Kunemon's Bed (map MAYO02, in Native Forest) as an "
     "In-Training Digimon: 50% chance on waking up.", "source": "src/Evolution.cpp handleSpecialEvolutionSleep"},
]

RULES = {
    "timing": "From then on it is checked whenever the partner is idle (not in the hour after waking up), so it can "
              "still evolve later once it meets the requirements.",
    "points": "Each possible target gets up to 4 points, one for each row: care mistakes, weight, stats and bonus. "
              "It needs 3 of the 4.",
    "always": "always scores",
    "never": "never scores",
    "statsRookie": "The partner's highest stat must be one of these. HP and MP count as a tenth of their value. On "
                   "a draw the first stat in the order HP, MP, Offense, Defense, Speed, Brains counts.",
    "stats": "Every listed stat must be at least the value.",
    "bonus": "Any one of these is enough.",
    "raised": "Digimon you have not raised yet are preferred: once one of those qualifies, any later target you "
              "have already raised is skipped.",
    "tieRookie": "If several Rookies qualify, the one with the most points wins; on a draw, the last one in the "
                 "list wins.",
    "tie": "If several Digimon qualify, the winner is the one where the partner's average of the stats this "
           "Digimon lists is highest (HP and MP as a tenth). On a draw the first in the list wins. A Digimon that "
           "lists no stats can never win this way.",
    "items": "Evolution items only work on a Digimon exactly one level below the target. They skip the stat changes "
             "and the Ultimate lifespan bonus.",
    "gains": "Stat changes when evolving (without an item): for each stat, if the partner is below the value it moves "
             "halfway to it, otherwise it grows by a tenth of the value. The partner's weight is also set to the "
             "new Digimon's weight.",
    "ultimateLifespan": "Evolving into an Ultimate (without an item) adds 96 hours of lifespan.",
}


def parse_blocks(path):
    """[{"id", "name", "lines": [(line index, directive, value, label)]}] in file order."""
    lines = open(path, encoding="utf-8").read().split("\n")
    blocks, cur = [], None
    for i, line in enumerate(lines):
        m = re.match(r"^;;; #(\d+) (.*)$", line)
        if m:
            cur = {"id": int(m.group(1)), "name": m.group(2).strip(), "lines": []}
            blocks.append(cur)
            continue
        m = re.match(r"^\.(halfword|byte)\s+(-?\d+)\s*;\s*(.*)$", line)
        if m and cur is not None:
            cur["lines"].append((i, m.group(1), int(m.group(2)), m.group(3)))
    return blocks, lines


def block_values(path, fields):
    blocks, _ = parse_blocks(path)
    out = {}
    for b in blocks:
        if len(b["lines"]) != len(fields):
            raise ValueError(f"{os.path.basename(path)} #{b['id']}: expected {len(fields)} values")
        out[b["id"]] = {f: v for f, (_, _, v, _) in zip(fields, b["lines"])}
    return out


def format_line(directive, value, label):
    width = 9 if directive == "halfword" else 13
    return f".{directive}{value:>{width}} ; {label}"


def save_block(kind, digimon_id, values):
    """kind: "reqs" or "gains". values: {field: int}. Unknown fields are ignored."""
    path, fields = {"reqs": ("EvoReqs.asm", REQ_FIELDS), "gains": ("EvoGains.asm", GAIN_FIELDS)}[kind]
    path = os.path.join(ASM, path)
    blocks, lines = parse_blocks(path)
    block = next((b for b in blocks if b["id"] == digimon_id), None)
    if block is None:
        raise ValueError(f"no entry #{digimon_id} in {os.path.basename(path)}")
    for field, (i, directive, old, label) in zip(fields, block["lines"]):
        if field not in values:
            continue
        v = int(values[field])
        lo, hi = (-32768, 32767) if directive == "halfword" else (0, 255)
        if not lo <= v <= hi:
            raise ValueError(f"{field} must be between {lo} and {hi}")
        lines[i] = format_line(directive, v, label)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def enum_values(name):
    src = open(os.path.join(ROOT, "src", "extern", "dw1.hpp"), encoding="utf-8").read()
    body = re.search(r"enum class " + name + r"\b[^{]*\{(.*?)\};", src, re.S).group(1)
    out, value = {}, -1
    for entry in body.split(","):
        entry = re.sub(r"//.*", "", entry).strip()
        if not entry:
            continue
        key, _, val = entry.partition("=")
        value = int(val.strip(), 0) if val.strip() else value + 1
        out[key.strip()] = value
    return out


def game_tables():
    slus = open(SLUS, "rb").read()
    load = struct.unpack_from("<I", slus, 0x18)[0]
    addr = lambda a: a - load + 0x800  # noqa: E731
    digimon = []
    for i in range(DIGIMON_COUNT):
        o = addr(DIGIMON_DATA) + i * DIGIMON_DATA_SIZE
        name = slus[o:o + 20].split(b"\0")[0].decode("ascii", "replace")
        typ, level = slus[o + 28], slus[o + 29]
        digimon.append({"id": i, "name": name, "level": LEVELS[level] if level < len(LEVELS) else "Undefined",
                        "type": TYPES[typ] if typ < len(TYPES) else ""})
    items = []
    for i in range(ITEM_COUNT):
        o = addr(ITEM_PARA) + i * ITEM_SIZE
        items.append(slus[o:o + 20].split(b"\0")[0].decode("ascii", "replace"))
    return digimon, items


def evo_items(items):
    """{Digimon id: [item names]} from getEvoItemTarget."""
    src = open(os.path.join(ROOT, "src", "ItemFunctions.cpp"), encoding="utf-8").read()
    body = re.search(r"DigimonType getEvoItemTarget\(ItemType item\)\s*\{(.*?)\n    \}", src, re.S).group(1)
    item_ids, digimon_ids = enum_values("ItemType"), enum_values("DigimonType")
    out = {}
    for item, target in re.findall(r"ItemType::(\w+): return DigimonType::(\w+);", body):
        if target in digimon_ids and item in item_ids:
            out.setdefault(digimon_ids[target], []).append(items[item_ids[item]])
    return out


def build():
    digimon, items = game_tables()
    paths = block_values(os.path.join(ASM, "EvoPaths.asm"), PATH_FIELDS)
    reqs = block_values(os.path.join(ASM, "EvoReqs.asm"), REQ_FIELDS)
    gains = block_values(os.path.join(ASM, "EvoGains.asm"), GAIN_FIELDS)
    by_name = {}
    for d in digimon:  # NPC copies of some Digimon come later, prefer the partner one
        by_name.setdefault(d["name"].lower(), d["id"])
    item_map = evo_items(items)
    slus = dw1sprites.Slus()

    out = []
    for d in digimon:
        i = d["id"]
        p = paths.get(i)
        entry = dict(d)
        # 255 = empty; vanilla Phoenixmon also lists 254 and 0 as targets, which the game never reads for Ultimates
        valid = lambda v: 0 < v < len(digimon) and digimon[v]["level"] != "Undefined"  # noqa: E731
        entry["from"] = [p[f] for f in PATH_FIELDS[:5] if valid(p[f])] if p else []
        entry["to"] = [p[f] for f in PATH_FIELDS[5:] if valid(p[f])] if p else []
        entry["reqs"] = reqs.get(i)
        entry["gains"] = gains.get(i)
        entry["items"] = item_map.get(i, [])
        entry["special"] = []
        entry["sprite"] = dw1sprites.has_model(slus, i)  # dw1sprites.export writes sprites/<id>-<size>.png
        out.append(entry)

    for s in SPECIAL:
        target = by_name.get(s["to"].lower())
        if target is None:
            continue
        rule = dict(s)
        if isinstance(s["from"], list):
            rule["fromIds"] = [by_name[n.lower()] for n in s["from"] if n.lower() in by_name]
        out[target]["special"].append(rule)

    # who takes part in evolution at all: partner Digimon with a level
    used = set()
    for e in out:
        if e["to"] or e["from"] or e["items"] or e["special"]:
            used.add(e["id"])
            used.update(e["to"])
            used.update(e["from"])
    for e in out:
        e["inTree"] = e["id"] in used and e["level"] != "Undefined" and e["id"] != 0
    return {"digimon": out, "rules": RULES, "hours": EVOLUTION_HOURS, "special": SPECIAL}


def main():
    data = build()
    text = json.dumps(data, indent=1)
    if len(sys.argv) > 1:
        open(sys.argv[1], "w", encoding="utf-8").write(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
