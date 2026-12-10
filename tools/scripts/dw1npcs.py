#!/usr/bin/env python3
"""Battle stats and moves of the Digimon placed on each map, for the NPC Battles page of the dialogue editor.

Every Digimon placed on a map has its own stats in the map file (MapDigimon in src/extern/dw1.hpp, loaded by
loadMapDigimon in src/Map.cpp): HP, MP, Offense, Defense, Speed, Brains, the bits it gives and four moves, each with
a priority, the chance the AI picks it. The moves are stored as animation ids: 46 + an index into the Digimon's own
move list (DigimonData.moves), like entityGetTechFromAnim in src/Entity.cpp.

Usage: dw1npcs.py [out.json]
"""

import json
import os
import struct
import sys

import dw1context
import dw1evolution
import dw1sprites

ROOT = dw1evolution.ROOT
EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")

MAP_ENTRIES = 0x801292D4   # MapEntry[255], 16 bytes
HAS_DIGIMON = 0x80         # MapEntry.flags: the map file has a Digimon list
MOVE_NAMES = 0x80126054    # char*[122]
MOVE_DATA = 0x8012623C     # Move[122], 16 bytes
MOVE_COUNT = 122
TECH_ANIM_START = 46
MAP_DIGIMON_SIZE = 84      # without the waypoints, 6 bytes each

SPECIALS = {0: "Fire", 1: "Combat", 2: "Air", 3: "Nature", 4: "Ice", 5: "Machine", 6: "Filth"}
STATUSES = {1: "Poison", 2: "Confuse", 3: "Stun", 4: "Flatten"}
RANGES = {1: "Short", 2: "Long", 3: "Wide", 4: "Self"}


def map_digimon(game, slus, m):
    """The MapDigimon records of a map as tuples of 42 int16, [] if the map has none."""
    if not m["file"] or not slus.data[slus.off(MAP_ENTRIES) + m["id"] * 16 + 12] & HAS_DIGIMON:
        return []  # the map file has something else where the list would be (Grey Lord's Mansion)
    path = os.path.join(game.dir, "MAP", f"MAP{m['id'] // 15 + 1}", m["file"] + ".MAP")
    if not os.path.exists(path):
        return []
    data = open(path, "rb").read()
    header = 1 + (m["n8"] + m["n4"] + 1 if m["n8"] or m["n4"] else 0)
    out = []
    try:
        pos = struct.unpack_from("<I", data, header * 4)[0] + 60 * 2  # skip MapWarps
        count = struct.unpack_from("<h", data, pos)[0]
        pos += 2
        for _ in range(count):
            record = struct.unpack_from("<42h", data, pos)
            out.append(record)
            pos += MAP_DIGIMON_SIZE + 6 * record[33]
    except struct.error:
        pass
    return out


def placements(game, slus=None):
    """{Digimon id: [map names]} of the Digimon placed in the map files."""
    slus = slus or dw1sprites.Slus()
    out = {}
    for m in game.maps:
        for record in map_digimon(game, slus, m):
            names = out.setdefault(record[0], [])
            if m["name"] and m["name"] not in names:
                names.append(m["name"])
    return out


def moves(slus):
    """[{name, power, mp, range, special, status, statusChance, accuracy}] by move id."""
    data = slus.data
    out = []
    for i in range(MOVE_COUNT):
        name_at = slus.off(struct.unpack_from("<I", data, slus.off(MOVE_NAMES) + i * 4)[0])
        name = data[name_at:data.index(b"\0", name_at)].decode("latin-1")
        _, power, mp, _, rng, special, status, accuracy, status_chance = \
            struct.unpack_from("<ihBBBBBBB", data, slus.off(MOVE_DATA) + i * 16)
        out.append({"name": name, "power": power, "mp": mp * 3,  # the game shows the cost times 3 (TechView.cpp)
                    "range": RANGES.get(rng, ""), "special": SPECIALS.get(special, ""),
                    "status": STATUSES.get(status, ""), "statusChance": status_chance if status else 0,
                    "accuracy": accuracy})
    return out


def build():
    slus = dw1sprites.Slus()
    data = slus.data
    base = slus.off(dw1evolution.DIGIMON_DATA)
    size = dw1evolution.DIGIMON_DATA_SIZE
    game = dw1context.Game(EXTRACT, ROOT)

    def name(t):
        return data[base + t * size:base + t * size + 20].split(b"\0")[0].decode("latin-1").strip()

    # sprite: the Digimon's own model, else another entry with the same name that has one (the second Vegiemon)
    sprite_of = {}
    for t in range(180):
        if dw1sprites.has_model(slus, t):
            sprite_of.setdefault(name(t), t)

    def tech(t, anim):
        if anim < TECH_ANIM_START or anim >= TECH_ANIM_START + 16:
            return None
        if t == 60 and anim == 60:  # HerculesKabuterimon's finisher fix in entityGetTechFromAnim
            return 112
        move = data[base + t * size + 35 + anim - TECH_ANIM_START]
        return move if move < MOVE_COUNT else None

    npcs, seen = [], {}
    for m in game.maps:
        for r in map_digimon(game, slus, m):
            t = r[0]
            if not 0 < t < 180 or not name(t):
                continue
            hp, mp, off, dfn, speed, brains, bits = r[11], r[12], r[15], r[16], r[17], r[18], r[19]
            picks = [{"move": tech(t, anim), "chance": prio} for anim, prio in zip(r[22:26], r[26:30])]
            picks = [p for p in picks if p["move"] is not None]
            key = (m["name"], t, r[11:30])
            if key in seen:  # the same Digimon twice on one screen, or on two screens of one area
                seen[key]["count"] += 1
                continue
            entry = seen[key] = {
                "key": len(npcs), "map": m["name"] or m["file"], "mapId": m["id"],
                "id": sprite_of.get(name(t), t), "name": name(t), "sprite": name(t) in sprite_of,
                "hp": hp, "mp": mp, "off": off, "def": dfn, "speed": speed, "brains": brains, "bits": bits,
                "moves": picks, "count": 1,
            }
            npcs.append(entry)
    return {"npcs": npcs, "moves": moves(slus)}


def main():
    text = json.dumps(build(), indent=1)
    if len(sys.argv) > 1:
        open(sys.argv[1], "w", encoding="utf-8").write(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
