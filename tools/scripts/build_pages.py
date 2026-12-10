"""Write a static, read-only copy of the evolution and Other Digimon pages for GitHub Pages.

    python3 tools/scripts/build_pages.py [out_dir]     (default: docs)

The editor's pages normally read /api/evolution and /api/digimon from tools/dialogue-editor/server.py. This writes
the same data to evolution.json and digimon.json and copies the pages next to them, so any static host can serve
them. Editing is hidden there. The evolution page becomes index.html.

The dialogue page is left out on purpose: it would publish the game's script.
"""
import json
import os
import re
import shutil
import sys

import dw1digimon
import dw1npcs
import dw1evolution
import dw1sprites

ROOT = dw1evolution.ROOT
STATIC = os.path.join(ROOT, "tools", "dialogue-editor", "static")

ABOUT = ('<div class="hint evo-about">Read-only copy. Data from Digimon World (USA) and the '
         'DW1-SydPatches tables, sprites rendered from the game\'s models. '
         'Fan project, not affiliated with Bandai Namco.</div>')


# static page name for each editor page
PAGES = {"evolution.html": "index.html", "others.html": "others.html", "npcs.html": "npcs.html"}


def static_text(text):
    """Point the links between pages at their static names."""
    for page, static in PAGES.items():
        text = text.replace(f'href="{page}', f'href="{static}').replace(f"href: `{page}", f"href: `{static}")
    return text


def page_html(page, insert_before):
    html = open(os.path.join(STATIC, page), encoding="utf-8").read()
    html = re.sub(r'\s*<a href="index.html">Dialogue</a>', "", html)  # no dialogue page on the static site
    html = static_text(html)
    html = html.replace("<body>", "<body data-static>")
    html = html.replace('<div class="brand">Digimon World <span>Editor</span></div>',
                        '<div class="brand">Digimon World <span>Digimon</span></div>')
    at = html.index(insert_before)
    return html[:at] + ABOUT + "\n      " + html[at:]


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def build(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    evolution = dw1evolution.build()
    evolution["digimon"] = [d for d in evolution["digimon"] if d["inTree"]]  # leave out NPC-only entries
    digimon = dw1digimon.build()
    write(os.path.join(out_dir, "evolution.json"), json.dumps(evolution, separators=(",", ":")))
    write(os.path.join(out_dir, "digimon.json"), json.dumps(digimon, separators=(",", ":")))
    write(os.path.join(out_dir, "index.html"), page_html("evolution.html", '<div class="evo-tree"'))
    write(os.path.join(out_dir, "others.html"), page_html("others.html", '<div id="gallery"'))
    write(os.path.join(out_dir, "npcs.json"), json.dumps(dw1npcs.build(), separators=(",", ":")))
    write(os.path.join(out_dir, "npcs.html"), page_html("npcs.html", '<table class="npc-table"'))
    for name in ("evolution.js", "others.js", "npcs.js", "style.css"):
        write(os.path.join(out_dir, name), static_text(open(os.path.join(STATIC, name), encoding="utf-8").read()))
    shutil.rmtree(os.path.join(out_dir, "pictures"), ignore_errors=True)  # the old card art
    sprites = os.path.join(out_dir, "sprites")
    shutil.rmtree(sprites, ignore_errors=True)
    dw1sprites.export(sprites, sorted({d["id"] for d in evolution["digimon"] + digimon["digimon"]}))
    open(os.path.join(out_dir, ".nojekyll"), "w").close()  # serve the files as they are
    return evolution, digimon


def main():
    out_dir = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs"))
    evolution, digimon = build(out_dir)
    print(f"Wrote {len(evolution['digimon'])} Digimon in the evolution tree and {len(digimon['digimon'])} in all "
          f"to {os.path.relpath(out_dir, os.getcwd())}/")


if __name__ == "__main__":
    main()
