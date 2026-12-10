"""Local web editor for the dialogue files in dialogue/ and the evolution tables in asm/Evo*.asm.

    python3 tools/dialogue-editor/server.py [--port 8765]

Then open http://localhost:8765. Saving writes dialogue/<script>.txt; run `bash rebuild.sh` afterwards to build the
disc. Only listens on 127.0.0.1.
"""
import argparse
import json
import os
import sys
import time
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools", "scripts"))
import dw1context  # noqa: E402
import dw1digimon  # noqa: E402
import dw1npcs  # noqa: E402
import dw1evolution  # noqa: E402
import dw1script as d  # noqa: E402
import dw1sprites  # noqa: E402

EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")
DIALOGUE = os.path.join(ROOT, "dialogue")


class Project:
    """Original scripts (from extract/) plus the context of every text."""

    def __init__(self):
        t = time.time()
        dg, maphead, blocks = d.load(os.path.join(EXTRACT, "SCN"))
        self.scripts = {"maphead": (d.Script(maphead, True), "SCN/MAPHEAD.SCN: dialogue shared by all maps",
                                    d.MAX_MAPHEAD)}
        for i, block in enumerate(blocks):
            if i and d.is_script(block):
                self.scripts[d.dg_name(i)[:-4]] = (d.Script(block), f"SCN/DG.SCN script {i}", d.MAX_DG_SCRIPT)
        self.context = dw1context.build(EXTRACT, ROOT)
        self.maps = self.context["maps"]
        print(f"loaded {len(self.scripts)} scripts in {time.time() - t:.1f}s")

    def path(self, name):
        return os.path.join(DIALOGUE, name + ".txt")

    def current(self, name):
        """{pos: lines} as saved in the dialogue file (missing entries fall back to the original)."""
        path = self.path(name)
        return d.read_dialogue(path) if os.path.exists(path) else {}

    def size(self, name, edits):
        script, _, limit = self.scripts[name]
        encoded = {}
        for pos, start, end in script.texts():
            if pos in edits:
                data = d.encode_text(edits[pos])
                if data != script.data[start:end]:
                    encoded[pos] = data
        data = script.rebuild(encoded) if encoded else script.data
        return len(data.rstrip(b"\0")) if name != "maphead" else len(data), limit

    def area(self, ctx):
        names = []
        for screen in ctx["screens"]:
            m = self.maps[screen]
            label = m["name"] or m["file"]
            if label not in names:
                names.append(label)
        return names

    def index(self):
        out = []
        for name, (script, _, _) in self.scripts.items():
            ctx = self.context["scripts"][name]
            current = self.current(name)
            originals = d.original_entries(script)
            edited = sum(1 for pos, _, lines in originals if pos in current and current[pos] != lines)
            preview = next((" ".join(lines) for _, _, lines in originals if any(lines)), "")
            out.append({
                "name": name,
                "areas": self.area(ctx) if name != "maphead" else ["Shared by all maps"],
                "files": [self.maps[s]["file"] for s in ctx["screens"]],
                "count": len(originals),
                "edited": edited,
                "preview": preview[:80],
            })
        return out

    def script(self, name):
        script, title, limit = self.scripts[name]
        ctx = self.context["scripts"][name]
        current = self.current(name)
        entries = []
        for pos, kind, lines in d.original_entries(script):
            key = f"{pos:#06x}"
            info = ctx["texts"].get(key, {"sections": [], "speakers": []})
            entries.append({
                "pos": key,
                "kind": kind,
                "original": lines,
                "lines": current.get(pos, lines),
                "sections": info["sections"],
                "speakers": info["speakers"],
            })
        used, _ = self.size(name, current)
        return {
            "name": name,
            "title": title,
            "maps": [self.maps[s] for s in ctx["screens"]],
            "sections": ctx["sections"],
            "calledFrom": ctx["calledFrom"],
            "entries": entries,
            "size": used,
            "limit": limit,
        }

    def save(self, name, changes):
        """changes: {"0x0050": [lines]}. Validates everything before writing."""
        script, title, limit = self.scripts[name]
        current = self.current(name)
        entries = []
        errors = {}
        for pos, kind, lines in d.original_entries(script):
            key = f"{pos:#06x}"
            new = changes.get(key, current.get(pos, lines))
            new = [str(line) for line in new]
            try:
                if any("\n" in line for line in new):
                    raise d.ScriptError("line breaks must be separate lines")
                d.encode_text(new)
            except (d.ScriptError, ValueError) as e:
                errors[key] = str(e)
            entries.append((pos, kind, new))
        if errors:
            return {"ok": False, "errors": errors}
        used, _ = self.size(name, {pos: lines for pos, _, lines in entries})
        if used > limit:
            return {"ok": False, "errors": {"": f"the script would be {used} bytes, the limit is {limit}"}}
        d.write_entries(self.path(name), title, entries)
        return {"ok": True, "size": used, "limit": limit}

    def check(self, lines):
        try:
            d.encode_text([str(line) for line in lines])
            return None
        except (d.ScriptError, ValueError) as e:
            return str(e)

    def search(self, query):
        q = query.lower()
        out = []
        for name, (script, _, _) in self.scripts.items():
            current = self.current(name)
            for pos, _, lines in d.original_entries(script):
                text = current.get(pos, lines)
                joined = "\n".join(text)
                if q in joined.lower() or q in "\n".join(lines).lower():
                    out.append({"name": name, "pos": f"{pos:#06x}", "lines": text})
                    if len(out) >= 300:
                        return out
        return out


def save_evolution(digimon_id, body):
    """body: {"reqs": {field: value}, "gains": {field: value}}, written to asm/EvoReqs.asm and asm/EvoGains.asm."""
    try:
        for kind in ("reqs", "gains"):
            if body.get(kind):
                dw1evolution.save_block(kind, digimon_id, body[kind])
    except (ValueError, TypeError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


class Handler(SimpleHTTPRequestHandler):
    project = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.join(HERE, "static"), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if not self.path.startswith("/api/"):
            return
        super().log_message(fmt, *args)

    def send_json(self, data, status=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def name_from(self, path):
        name = path.rsplit("/", 1)[-1]
        if name not in self.project.scripts:
            raise KeyError(name)
        return name

    def do_GET(self):
        url = urlparse(self.path)
        try:
            if url.path == "/api/index":
                return self.send_json(self.project.index())
            if url.path.startswith("/api/script/"):
                return self.send_json(self.project.script(self.name_from(url.path)))
            if url.path == "/api/evolution":
                return self.send_json(dw1evolution.build())
            if url.path == "/api/digimon":
                return self.send_json(dw1digimon.build())
            if url.path == "/api/npcs":
                return self.send_json(dw1npcs.build())
            if url.path == "/api/search":
                q = parse_qs(url.query).get("q", [""])[0]
                return self.send_json(self.project.search(q) if len(q) >= 2 else [])
        except KeyError:
            return self.send_json({"error": "no such script"}, 404)
        except Exception as e:  # keep the server running, report to the page
            traceback.print_exc()
            return self.send_json({"error": str(e)}, 500)
        return super().do_GET()

    def do_POST(self):
        url = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            if url.path.startswith("/api/script/"):
                return self.send_json(self.project.save(self.name_from(url.path), body.get("changes", {})))
            if url.path.startswith("/api/evolution/"):
                return self.send_json(save_evolution(int(url.path.rsplit("/", 1)[-1]), body))
            if url.path == "/api/check":
                return self.send_json({"error": self.project.check(body.get("lines", []))})
        except KeyError:
            return self.send_json({"error": "no such script"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"ok": False, "errors": {"": str(e)}}, 500)
        self.send_json({"error": "not found"}, 404)


def main():
    parser = argparse.ArgumentParser(description="Dialogue editor")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--dialogue", help="dialogue directory (default: dialogue/ in the repo)")
    args = parser.parse_args()
    global DIALOGUE
    if args.dialogue:
        DIALOGUE = os.path.abspath(args.dialogue)
    if not os.path.exists(os.path.join(EXTRACT, "SCN", "DG.SCN")):
        sys.exit("Extract a US Digimon World disc with bash extract.sh <disc.bin> first.")
    Handler.project = Project()
    # pixel sprites for the evolution page, rendered from the game's models (only new or outdated ones)
    ids = [e["id"] for e in dw1digimon.build()["digimon"]]  # every Digimon, the evolution tree ones included
    dw1sprites.export(os.path.join(HERE, "static", "sprites"), ids, keep_fresh=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        sys.exit(f"Port {args.port} is in use. The editor may already be running at http://localhost:{args.port}, "
                 f"or pick another port: make editor PORT={args.port + 1}")
    url = f"http://localhost:{args.port}"
    print(f"Dialogue editor running at {url} editing {DIALOGUE} (Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
