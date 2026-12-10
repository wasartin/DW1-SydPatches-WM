"""Every Digimon in the game, for the editor's "Other Digimon" page.

    python3 tools/scripts/dw1digimon.py [out.json]

The evolution page shows the Digimon you can raise. This lists the rest: Digimon that only appear as characters,
shopkeepers and opponents, such as Tentomon in Beetle Land. For each it gives the level, type, specialties, the item
it drops and the maps it is placed on (the Digimon in the map files; opponents that only appear through scripts or
random battles are not listed there).

The game has several entries for some Digimon (an NPC copy of a partner, a boss version); they are merged by name.
"""
import json
import os
import sys

import dw1context
import dw1evolution
import dw1npcs
import dw1sprites

ROOT = dw1evolution.ROOT
EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")
NO_LEVEL = "No level"  # shown as its own group
SPECIALTIES = {0: "Fire", 1: "Combat", 2: "Air", 3: "Nature", 4: "Ice", 5: "Machine", 6: "Filth"}  # dw1.hpp Special


def build():
    evolution = dw1evolution.build()["digimon"]
    _, items = dw1evolution.game_tables()
    slus = dw1sprites.Slus()
    data = slus.data
    base = slus.off(dw1evolution.DIGIMON_DATA)
    placed = dw1npcs.placements(dw1context.Game(EXTRACT, ROOT), slus)
    in_tree = {d["name"] for d in evolution if d["inTree"]}

    merged = {}
    for d in evolution:
        if d["id"] == 0 or not d["name"]:
            continue
        # some characters have no level in the game data (Cherrymon, Jijimon, ShogunGekomon...): keep those that
        # the game can show, i.e. that have a model
        if d["level"] == "Undefined" and not dw1sprites.has_model(slus, d["id"]):
            continue
        o = base + d["id"] * dw1evolution.DIGIMON_DATA_SIZE
        specials = [SPECIALTIES[s] for s in data[o + 30:o + 33] if s in SPECIALTIES]
        drop_item, drop_chance = data[o + 33], data[o + 34]
        entry = merged.get(d["name"])
        if entry is None:
            entry = merged[d["name"]] = {
                "id": d["id"], "name": d["name"], "level": d["level"] if d["level"] != "Undefined" else NO_LEVEL,
                "type": d["type"],
                "specialties": specials, "inTree": d["name"] in in_tree, "maps": [], "drops": [],
                "sprite": dw1sprites.has_model(slus, d["id"]), "ids": [],
            }
        elif not entry["sprite"] and dw1sprites.has_model(slus, d["id"]):
            entry["id"], entry["sprite"] = d["id"], True
        entry["ids"].append(d["id"])
        for name in placed.get(d["id"], []):
            if name not in entry["maps"]:
                entry["maps"].append(name)
        if drop_chance and drop_item < len(items) and items[drop_item]:
            drop = {"item": items[drop_item], "chance": drop_chance}
            if drop not in entry["drops"]:
                entry["drops"].append(drop)
    return {"digimon": list(merged.values())}


def main():
    text = json.dumps(build(), indent=1)
    if len(sys.argv) > 1:
        open(sys.argv[1], "w", encoding="utf-8").write(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
