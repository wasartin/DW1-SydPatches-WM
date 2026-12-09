"""Write a static, read-only copy of the evolution page for GitHub Pages.

    python3 tools/scripts/build_pages.py [out_dir]     (default: docs)

The editor's evolution page normally reads /api/evolution from tools/dialogue-editor/server.py. This writes the same
data to evolution.json and copies the page next to it, so any static host can serve it. Editing is hidden there.

Only the evolution page is exported. The dialogue page is left out on purpose: it would publish the game's script.
"""
import json
import os
import re
import shutil
import sys

import dw1sprites
import dw1evolution

ROOT = dw1evolution.ROOT
STATIC = os.path.join(ROOT, "tools", "dialogue-editor", "static")

ABOUT = ('<div class="hint evo-about">Read-only copy. Data from Digimon World (USA) and the '
         'DW1-SydPatches evolution tables. '
         'Fan project, not affiliated with Bandai Namco.</div>')


def page_html():
    html = open(os.path.join(STATIC, "evolution.html"), encoding="utf-8").read()
    html = re.sub(r'\s*<a href="index.html">Dialogue</a>', "", html)  # no dialogue page on the static site
    html = html.replace('<a href="evolution.html" class="active">', '<a href="index.html" class="active">')
    html = html.replace("<body>", "<body data-static>")
    html = html.replace('<div class="brand">Digimon World <span>Editor</span></div>',
                        '<div class="brand">Digimon World <span>Evolution</span></div>')
    tree = html.index('<div class="evo-tree"')
    return html[:tree] + ABOUT + "\n      " + html[tree:]


def build(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    data = dw1evolution.build()
    data["digimon"] = [d for d in data["digimon"] if d["inTree"]]  # leave out NPC-only entries
    with open(os.path.join(out_dir, "evolution.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page_html())
    for name in ("evolution.js", "style.css"):
        shutil.copyfile(os.path.join(STATIC, name), os.path.join(out_dir, name))
    shutil.rmtree(os.path.join(out_dir, "pictures"), ignore_errors=True)  # the old card art
    sprites = os.path.join(out_dir, "sprites")
    shutil.rmtree(sprites, ignore_errors=True)
    dw1sprites.export(sprites, [d["id"] for d in data["digimon"]])
    open(os.path.join(out_dir, ".nojekyll"), "w").close()  # serve the files as they are
    return data


def main():
    out_dir = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs"))
    data = build(out_dir)
    print(f"Wrote {len(data['digimon'])} Digimon to {os.path.relpath(out_dir, os.getcwd())}/")


if __name__ == "__main__":
    main()
