"""Extract and rebuild the dialogue in Digimon World's map scripts (SCN/DG.SCN and SCN/MAPHEAD.SCN).

    python3 tools/scripts/dw1script.py extract <extract/DIGIMON/SCN> <dialogue dir>
    python3 tools/scripts/dw1script.py build   <extract/DIGIMON/SCN> <dialogue dir> <output SCN dir>
    python3 tools/scripts/dw1script.py verify  <extract/DIGIMON/SCN>

Script layout (offsets are bytes from the start of the script):
    u16  offset of the first section
    (u16 sectionId, u16 offset)*  terminated by sectionId 0xFFFF
    instructions, text and data

Jumps, switches, ifs and choices store absolute u16 offsets into their script. When a text gets longer or shorter,
everything behind it moves and every such offset is rewritten. Instruction sizes follow the C++ interpreter in
src/ScriptEngine.cpp and src/Script.cpp.
"""
import os
import re
import struct
import sys

# ---------------------------------------------------------------------------------------------------------------------
# instruction decoding

# opcode -> total size in bytes (including the opcode) for fixed-size instructions
FIXED = {
    op: reads + 1
    for op, reads in {
        0x14: 5, 0x15: 1, 0x17: 5, 0x1B: 1, 0x1C: 3, 0x1D: 3, 0x1E: 3, 0x1F: 3, 0x20: 3, 0x21: 1, 0x22: 1, 0x23: 1,
        0x24: 3, 0x25: 1, 0x26: 3, 0x27: 1, 0x28: 3, 0x29: 3, 0x2A: 5, 0x2B: 5, 0x2C: 9, 0x2D: 1, 0x2E: 1, 0x2F: 1,
        0x30: 1, 0x31: 3, 0x32: 3, 0x33: 3, 0x34: 3, 0x35: 3, 0x36: 3, 0x37: 1, 0x38: 5, 0x39: 5, 0x3A: 3, 0x3B: 3,
        0x3C: 3, 0x3D: 1, 0x3E: 1, 0x3F: 3, 0x46: 1, 0x47: 3, 0x48: 1, 0x49: 1, 0x4A: 1, 0x4B: 3, 0x4C: 3, 0x4D: 3,
        0x4E: 7, 0x4F: 5, 0x50: 3, 0x51: 3, 0x52: 7, 0x53: 3, 0x54: 1, 0x55: 7, 0x56: 3, 0x57: 3, 0x58: 1, 0x5A: 3,
        0x5B: 1, 0x5C: 1, 0x5D: 1, 0x5E: 1, 0x5F: 1, 0x64: 1, 0x65: 1, 0x66: 1, 0x67: 3, 0x68: 3, 0x69: 1, 0x6A: 3,
        0x6C: 7, 0x6D: 3, 0x6E: 7, 0x6F: 3, 0x70: 3, 0x71: 9, 0x72: 5, 0x73: 5, 0x74: 5, 0x75: 11, 0x76: 1, 0x77: 5,
        0x78: 1, 0x79: 1, 0x7A: 3, 0x7B: 1, 0x7C: 7, 0x7D: 9, 0x7E: 3, 0xFB: 5,
    }.items()
}
OP_JUMP_LINK, OP_JUMP, OP_SWITCH, OP_IF, OP_TEXTBOX, OP_CHOICE = 0x13, 0x16, 0x18, 0x19, 0x1A, 0x10
# execution never falls through these (0x1A pauses and resumes at the next instruction, so it is not listed)
TERMINATORS = {0x15, OP_JUMP, 0x17, OP_SWITCH, 0xFB, 0xFE, 0xFF, OP_CHOICE}
IF_SPECIAL_SIZE = {0: 4, 1: 4, 2: 2, 3: 2, 4: 4, 5: 6}  # payload of 0x20-0x25 compares
MAX_DG_SCRIPT = 16384  # map script buffer 0x801B9ED8..0x801BE6B4 holds 18396 bytes, loaded in whole sectors
MAX_MAPHEAD = 25000  # MAPHEAD buffer 0x801B1D30..0x801B7ED8
SECTOR = 0x800


class ScriptError(Exception):
    pass


def u16(data, pos):
    return struct.unpack_from("<H", data, pos)[0]


def read_sections(script):
    sections = []
    pos = 2
    while True:
        sid = u16(script, pos)
        if sid == 0xFFFF:
            return sections, pos + 2
        sections.append((sid, u16(script, pos + 2)))
        pos += 4


def text_end(script, pos):
    """End of a text starting at pos; texts end with a line break followed by a 0x00 unit."""
    start = pos
    while True:
        if pos + 2 > len(script):
            raise ScriptError(f"text at {start:#x} runs off the end")
        if script[pos] == 0x03:
            pos += 4
        elif script[pos] == 0x0D:
            pos += 2
            if script[pos] == 0:
                return pos + 2
        else:
            pos += 2


def text_start(script, pos):
    """Start of the text inside a textbox or choice instruction."""
    if script[pos] == OP_TEXTBOX:
        return pos + 2
    return pos + 2 + 2 * (script[pos + 1] + 1)  # choice: count targets plus an embedded 0x1A 0x00


def decode(script, pos):
    """Returns (size, [positions of u16 offset fields], falls through)."""
    op = script[pos]
    refs = []
    if op in FIXED:
        size = FIXED[op]
    elif op in (OP_JUMP_LINK, OP_JUMP):
        size = 4
        refs.append(pos + 2)
    elif op == OP_SWITCH:
        count = u16(script, pos + 2)
        size = 4 + 2 * count
        refs += [pos + 4 + 2 * i for i in range(count)]
    elif op == OP_IF:
        p = pos + 2
        while True:
            clause = script[p]
            p += 2
            if clause == OP_IF:
                break
            kind = (clause & 0x38) >> 3
            if kind in (0, 1):
                p += 2
            elif kind in (2, 3):
                refs.append(p)
                p += 2
            elif kind == 4 and (clause & 7) in IF_SPECIAL_SIZE:
                p += IF_SPECIAL_SIZE[clause & 7]
            else:
                raise ScriptError(f"bad if clause {clause:#x} at {p - 2:#x}")
        size = p - pos
    elif op == OP_TEXTBOX:
        size = text_end(script, pos + 2) - pos
    elif op == OP_CHOICE:
        # the interpreter skips 2 more bytes afterwards, but always continues at an option target
        refs += [pos + 2 + 2 * i for i in range(script[pos + 1])]
        size = text_end(script, text_start(script, pos)) - pos
    elif op in (0xFE, 0xFF):
        size = 2
    else:
        raise ScriptError(f"invalid opcode {op:#x} at {pos:#x}")

    falls = op not in TERMINATORS
    # consecutive jumps form a jump table (cups, MAPHEAD dialogue lines), keep reading them
    if op == OP_JUMP and pos + size + 1 < len(script) and script[pos + size] == OP_JUMP and script[pos + size + 1] == 0:
        falls = True
    return size, refs, falls


def jump_run(script, pos):
    """Positions of the consecutive jumpTo instructions starting at pos."""
    out = []
    while pos + 4 <= len(script) and script[pos] == OP_JUMP and script[pos + 1] == 0:
        out.append(pos)
        pos += 4
    return out


def arena_data(script, sections):
    """Arena scripts keep cup data in section 10 (a jump table of cups, each a 5 entry jump table whose entries
    1-4 point at lists of Digimon) and a list of Digimon in section 11. Returns the data starts."""
    table = dict(sections)
    if 10 not in table or 11 not in table:
        return set()
    run = jump_run(script, table[10])
    if not run:
        return set()
    # the first cup's own table directly follows the cup list
    first_cup = min(u16(script, j + 2) for j in run)
    cups = [j for j in run if j < first_cup]
    data = {table[11]}
    for cup in cups:
        entries = jump_run(script, u16(script, cup + 2))
        if len(entries) < 5:
            return set()
        data.update(u16(script, e + 2) for e in entries[1:5])
    return data


class Script:
    def __init__(self, data, is_maphead=False):
        self.data = data
        self.is_maphead = is_maphead
        self.sections, self.table_end = read_sections(data)
        self.data_starts = arena_data(data, self.sections)
        self.instructions = {}  # pos -> (size, refs)
        for _, start in self.sections:
            self._trace(start)

    def _trace(self, start):
        work = [start]
        while work:
            pos = work.pop()
            while pos not in self.instructions and pos not in self.data_starts:
                size, refs, falls = decode(self.data, pos)
                self.instructions[pos] = (size, refs)
                work += [u16(self.data, r) for r in refs]
                if not falls:
                    break
                pos += size

    def texts(self):
        """[(instruction pos, text start, text end)] in file order."""
        out = []
        for pos in sorted(self.instructions):
            if self.data[pos] in (OP_TEXTBOX, OP_CHOICE):
                size, _ = self.instructions[pos]
                out.append((pos, text_start(self.data, pos), pos + size))
        return out

    def rebuild(self, new_texts):
        """new_texts: {instruction pos: encoded text bytes}. Returns the relocated script."""
        data = self.data
        ends = {pos + size for pos, (size, _) in self.instructions.items()}
        cuts = sorted({0, self.table_end, len(data)} | set(self.instructions) | ends | self.data_starts)
        text_at = {pos: (start, end) for pos, start, end in self.texts()}

        # lay out every segment, replacing texts
        pieces, new_start = [], {}
        out_len = 0
        for a, b in zip(cuts, cuts[1:]):
            new_start[a] = out_len
            if a in text_at and a in new_texts:
                start, end = text_at[a]
                if end != b:
                    raise ScriptError(f"text instruction at {a:#x} overlaps other code")
                piece = data[a:start] + new_texts[a]
            else:
                piece = data[a:b]
            pieces.append(piece)
            out_len += len(piece)
        new_start[len(data)] = out_len
        out = bytearray(b"".join(pieces))

        def move(old):
            if old in new_start:
                return new_start[old]
            seg = max(c for c in cuts if c <= old)
            # inside an edited text instruction only the part before the text (e.g. choice targets) keeps its place
            if seg in text_at and seg in new_texts and old >= text_at[seg][0]:
                raise ScriptError(f"offset {old:#x} points into an edited text")
            return new_start[seg] + (old - seg)

        def patch(old_field):
            value = u16(data, old_field)
            struct.pack_into("<H", out, move(old_field), move(value))

        patch(0)
        for i in range(len(self.sections)):
            patch(2 + 4 * i + 2)
        for pos, (size, refs) in self.instructions.items():
            for r in refs:
                patch(r)
        return bytes(out)


# ---------------------------------------------------------------------------------------------------------------------
# text encoding

GLYPHS = {"　": " ", "。": ".", "，": ",", "！": "!", "？": "?", "：": ":", "−": "-", "「": "'"}
SYMBOLS = {"△": "triangle", "○": "circle", "□": "square", "×": "cross"}
CODES = {  # control code -> (name, has a parameter)
    0x01: ("color", True), 0x04: ("pstat", True), 0x05: ("tamer", False), 0x06: ("partner", False),
    0x07: ("digimon", True), 0x08: ("move", True), 0x09: ("item", True), 0x0A: ("money", False),
    0x0B: ("merit", False), 0x10: ("shopvalue", False), 0x11: ("music", True), 0x12: ("cup", True),
    0x13: ("cupswon", False), 0x14: ("wins", False), 0x15: ("losses", False),
}
CODE_BY_NAME = {name: (code, param) for code, (name, param) in CODES.items()}


def to_sjis_char(ch):
    for k, v in GLYPHS.items():
        if v == ch:
            return k.encode("shift_jis")
    if "!" <= ch <= "~":
        return chr(ord(ch) + 0xFEE0).encode("shift_jis")  # full-width form
    raise ScriptError(f"character {ch!r} has no in-game glyph")


def decode_text(raw):
    """Bytes of a text (including its final terminator) -> list of lines."""
    lines, cur, p = [], "", 0
    while p < len(raw):
        c = raw[p]
        if c == 0x0D:
            lines.append(cur)
            cur = ""
            p += 2
            if p < len(raw) and raw[p] == 0:
                return lines if p + 2 == len(raw) else lines + [f"{{rest:{raw[p:].hex()}}}"]
        elif c == 0x03:
            cur += f"{{raw:{raw[p:p + 4].hex()}}}"
            p += 4
        elif c < 0x20:
            name, param = CODES.get(c, (None, None))
            if name and (param or raw[p + 1] == 0):
                cur += f"{{{name}:{raw[p + 1]}}}" if param else f"{{{name}}}"
            else:
                cur += f"{{raw:{raw[p:p + 2].hex()}}}"
            p += 2
        else:
            unit = raw[p:p + 2]
            try:
                ch = unit.decode("shift_jis")
            except UnicodeDecodeError:
                ch = None
            if ch in GLYPHS:
                cur += GLYPHS[ch]
            elif ch in SYMBOLS:
                cur += f"{{{SYMBOLS[ch]}}}"
            elif ch and "！" <= ch <= "～" and ch not in "｛｝":
                cur += chr(ord(ch) - 0xFEE0)
            else:
                cur += f"{{raw:{unit.hex()}}}"
            p += 2
    raise ScriptError("unterminated text")


def encode_text(lines):
    out = bytearray()
    for line in lines:
        pos = 0
        while pos < len(line):
            if line[pos] == "{":
                end = line.index("}", pos)
                tag = line[pos + 1:end]
                name, _, arg = tag.partition(":")
                if name == "raw":
                    out += bytes.fromhex(arg)
                elif name in CODE_BY_NAME:
                    code, param = CODE_BY_NAME[name]
                    out += bytes([code, int(arg) if param else 0])
                elif name in SYMBOLS.values():
                    out += next(k for k, v in SYMBOLS.items() if v == name).encode("shift_jis")
                elif name == "rest":
                    out += bytes.fromhex(arg)
                    return bytes(out)
                else:
                    raise ScriptError(f"unknown tag {{{tag}}}")
                pos = end + 1
            else:
                out += to_sjis_char(line[pos])
                pos += 1
        out += b"\x0D\x00"
    return bytes(out + b"\x00\x00")


# ---------------------------------------------------------------------------------------------------------------------
# DG.SCN container


def split_dg(data):
    offsets = []
    for i in range(0, SECTOR, 4):
        v = struct.unpack_from("<I", data, i)[0]
        if v == 0 or v > len(data) or (offsets and v <= offsets[-1]):
            break
        offsets.append(v)
    ends = offsets[1:] + [len(data)]
    return [data[a:b] for a, b in zip(offsets, ends)], offsets


def join_dg(original, blocks):
    header = bytearray(original[:SECTOR])
    out = bytearray()
    pos = SECTOR
    for i, block in enumerate(blocks):
        struct.pack_into("<I", header, 4 * i, pos)
        padded = block + b"\0" * (-len(block) % SECTOR)
        out += padded
        pos += len(padded)
    return bytes(header + out)


# ---------------------------------------------------------------------------------------------------------------------
# dialogue files

HEADER = re.compile(r"^\[(0x[0-9a-f]+) (textbox|choice)\]$")


def kind(script, pos):
    return "choice" if script.data[pos] == OP_CHOICE else "textbox"


def original_entries(script):
    """[(instruction pos, kind, lines)] of the texts in a script."""
    return [(pos, kind(script, pos), decode_text(script.data[start:end])) for pos, start, end in script.texts()]


def write_entries(path, title, entries):
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n")
        f.write("# Edit the lines under each [offset kind] header; every line is one line in the text box.\n")
        f.write("# Tags: {tamer} {partner} {color:N} {item:N} {digimon:N} {money} ... {raw:hex} keeps unknown bytes.\n")
        for pos, kind_, lines in entries:
            f.write(f"\n[{pos:#06x} {kind_}]\n")
            for line in lines:
                f.write((line if line != "" else "{empty}") + "\n")


def write_dialogue(path, title, script):
    write_entries(path, title, original_entries(script))


def read_dialogue(path):
    entries, cur = {}, None
    with open(path, encoding="utf-8") as f:
        for raw in f.read().split("\n"):
            m = HEADER.match(raw)
            if m:
                cur = int(m.group(1), 16)
                entries[cur] = []
            elif cur is not None and not raw.startswith("#"):
                entries[cur].append(raw)
    for k, lines in entries.items():
        while lines and lines[-1] == "":
            lines.pop()
        entries[k] = ["" if line == "{empty}" else line for line in lines]
    return entries


def edited_texts(script, path):
    """Encoded texts that differ from the original, keyed by instruction position."""
    entries = read_dialogue(path)
    out = {}
    for pos, start, end in script.texts():
        if pos not in entries:
            continue
        encoded = encode_text(entries[pos])
        if encoded != script.data[start:end]:
            out[pos] = encoded
    return out


def dg_name(i):
    return f"dg_{i:03d}.txt"


def load(scn_dir):
    dg = open(os.path.join(scn_dir, "DG.SCN"), "rb").read()
    maphead = open(os.path.join(scn_dir, "MAPHEAD.SCN"), "rb").read()
    blocks, _ = split_dg(dg)
    return dg, maphead, blocks


def is_script(block):
    return len(block) >= 8


def cmd_extract(scn_dir, out_dir):
    dg, maphead, blocks = load(scn_dir)
    os.makedirs(out_dir, exist_ok=True)
    write_dialogue(os.path.join(out_dir, "maphead.txt"), "SCN/MAPHEAD.SCN: dialogue shared by all maps",
                   Script(maphead, True))
    for i, block in enumerate(blocks):
        if i == 0 or not is_script(block):
            continue  # script 0 is never loaded from DG.SCN, MAPHEAD.SCN is used instead
        write_dialogue(os.path.join(out_dir, dg_name(i)), f"SCN/DG.SCN script {i}", Script(block))
    print(f"extracted dialogue of {len(blocks) - 1} map scripts and MAPHEAD into {out_dir}")


def cmd_build(scn_dir, dialogue_dir, out_dir):
    dg, maphead, blocks = load(scn_dir)
    changed = 0
    new_blocks = list(blocks)
    for i, block in enumerate(blocks):
        path = os.path.join(dialogue_dir, dg_name(i))
        if i == 0 or not is_script(block) or not os.path.exists(path):
            continue
        script = Script(block)
        edits = edited_texts(script, path)
        if not edits:
            continue
        rebuilt = script.rebuild(edits)
        if len(rebuilt.rstrip(b"\0")) > MAX_DG_SCRIPT:
            raise ScriptError(f"{dg_name(i)}: script grew to {len(rebuilt)} bytes, the limit is {MAX_DG_SCRIPT}")
        new_blocks[i] = rebuilt
        changed += len(edits)

    new_maphead = maphead
    path = os.path.join(dialogue_dir, "maphead.txt")
    if os.path.exists(path):
        script = Script(maphead, True)
        edits = edited_texts(script, path)
        if edits:
            new_maphead = script.rebuild(edits)
            if len(new_maphead) > MAX_MAPHEAD:
                raise ScriptError(f"maphead.txt: MAPHEAD grew to {len(new_maphead)} bytes, the limit is {MAX_MAPHEAD}")
            changed += len(edits)

    os.makedirs(out_dir, exist_ok=True)
    new_dg = dg if new_blocks == blocks else join_dg(dg, new_blocks)
    open(os.path.join(out_dir, "DG.SCN"), "wb").write(new_dg)
    open(os.path.join(out_dir, "MAPHEAD.SCN"), "wb").write(new_maphead)
    print(f"dialogue: {changed} edited texts")


def cmd_verify(scn_dir):
    """Self-checks: every text round-trips through the text format, and growing every text keeps all scripts
    structurally identical once traced again."""
    dg, maphead, blocks = load(scn_dir)
    scripts = [(f"dg {i}", Script(b)) for i, b in enumerate(blocks) if i and is_script(b)]
    scripts.append(("maphead", Script(maphead, True)))
    total = 0
    for name, script in scripts:
        for pos, start, end in script.texts():
            raw = script.data[start:end]
            if encode_text(decode_text(raw)) != raw:
                raise ScriptError(f"{name}: text at {pos:#x} does not round-trip")
            total += 1
        for variant in ("grow", "shrink"):
            check_relocation(name, script, variant)
    # an unedited build must reproduce the original files exactly
    if join_dg(dg, blocks) != dg:
        raise ScriptError("DG.SCN does not repack identically")
    print(f"verified {len(scripts)} scripts, {total} texts")


def check_relocation(name, script, variant):
    """Rewrites every text (one extra line, or a single short line) and checks the rebuilt script traces to the same
    structure with every section and jump still pointing at the same instruction or data."""
    texts = {}
    for pos, s, e in script.texts():
        lines = decode_text(script.data[s:e])
        texts[pos] = encode_text(lines + ["Extra line"] if variant == "grow" else ["x"])
    rebuilt = Script(script.rebuild(texts), script.is_maphead)
    if len(rebuilt.instructions) != len(script.instructions):
        raise ScriptError(f"{name} ({variant}): instruction count changed after relocation")
    old, new = sorted(script.instructions), sorted(rebuilt.instructions)
    old_map = dict(zip(old, new))
    for a, b in old_map.items():
        op = script.data[a]
        if op != rebuilt.data[b]:
            raise ScriptError(f"{name} ({variant}): opcode mismatch {a:#x} -> {b:#x}")
        size_a, refs_a = script.instructions[a]
        size_b, refs_b = rebuilt.instructions[b]
        if op in (OP_TEXTBOX, OP_CHOICE):
            start = text_start(rebuilt.data, b)
            if rebuilt.data[start:b + size_b] != texts[a]:
                raise ScriptError(f"{name} ({variant}): text at {a:#x} not written")
        elif not refs_a and script.data[a:a + size_a] != rebuilt.data[b:b + size_b]:
            raise ScriptError(f"{name} ({variant}): instruction at {a:#x} changed")
        for ra, rb in zip(refs_a, refs_b):
            target, new_target = u16(script.data, ra), u16(rebuilt.data, rb)
            if target in old_map:
                ok = old_map[target] == new_target
            else:  # jump into data (cup lists)
                ok = script.data[target:target + 16] == rebuilt.data[new_target:new_target + 16]
            if not ok:
                raise ScriptError(f"{name} ({variant}): jump at {a:#x} -> {target:#x} not relocated correctly")
    for (sid, off), (sid2, off2) in zip(script.sections, rebuilt.sections):
        if off in old_map:
            ok = old_map[off] == off2
        else:  # data section: its bytes must have moved along
            ok = script.data[off:off + 16] == rebuilt.data[off2:off2 + 16]
        if sid != sid2 or not ok:
            raise ScriptError(f"{name} ({variant}): section {sid:#x} not relocated correctly")


if __name__ == "__main__":
    try:
        cmd = sys.argv[1]
        if cmd == "extract":
            cmd_extract(sys.argv[2], sys.argv[3])
        elif cmd == "build":
            cmd_build(sys.argv[2], sys.argv[3], sys.argv[4])
        elif cmd == "verify":
            cmd_verify(sys.argv[2])
        else:
            raise IndexError
    except IndexError:
        print(__doc__)
        sys.exit(2)
    except ScriptError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
