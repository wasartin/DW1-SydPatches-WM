"""Decode and view Digimon model animations (CHDAT/MMD*/<name>.MMD) from the original game files in extract/.

    python3 tools/scripts/dw1anim.py list TENT                  # animation slots of a model, with what the code uses
    python3 tools/scripts/dw1anim.py gif out.gif TENT:0 AGUM:8  # render one or more animations side by side
    python3 tools/scripts/dw1anim.py sheet out.png AGUM:8       # contact sheet of the frames
    python3 tools/scripts/dw1anim.py dump AGUM:8 > eat.json     # poses per frame, as the game computes them

A Digimon is given by id (111) or model file name (TENT). Animations replay exactly like the game: startAnimation and
tickAnimation in src/Model.cpp, including the integer momentum math, loops, sounds and texture swaps.

Format of one animation (offset table at mmd[1], offsets relative to the table, 0 = missing):
- u16 frameCount (bit 15: the start pose has scale), then per bone 1..n-1: [scale xyz], rotation xyz, location xyz
- instructions, each starting with a u16 whose top nibble is the opcode and low 12 bits the frame it runs on:
  0x0 keyframe: then per bone record while bit 15 is set: u16 (0x8000 | channels << 6 | bone), u16 frames,
       one i16 per set channel (bit 0x100 >> i, i = 0-2 scale, 3-5 rotation, 6-8 location): the change over that many
       frames. It sets a per-frame velocity that lasts until a later keyframe changes it.
  0x1 loop start (low byte: count, 0xFF = forever), 0x2 loop end (u16 frame to jump back to),
  0x3 texture copy (u16 src x/y, u16 width/height, u16 dest x/y, in VRAM units), 0x4 sound (u16 vab << 8 | sound).
"""
import json
import math
import os
import struct
import sys
import zlib


FPS = 20  # the game waits 3 vsyncs per frame
MAX_FRAMES = 2000

# what the C++ code starts these animations for (see docs-dev/tentomon-partner.md)
USES = {
    0: "idle", 1: "tired/sick idle", 2: "walk", 3: "tired walk", 4: "run", 5: "happy idle", 7: "unhappy idle",
    8: "eat (waits for end)", 9: "sleeping (waits)", 10: "toilet squat (waits)", 11: "lie down / praised",
    12: "scolded, after poop (waits)", 13: "refuse item (waits)", 14: "sick/injured loop", 15: "hungry loop",
    16: "poopy loop", 17: "sleepy loop", 18: "tired loop", 19: "unhappy loop", 21: "scripts", 22: "scripts",
    23: "scripts", 24: "scripts", 25: "scolded variant", 27: "scripts", 33: "battle idle", 34: "battle idle, slowed",
    35: "battle", 36: "battle start", 37: "battle", 40: "battle", 41: "battle", 42: "victory (VS)", 43: "battle",
    44: "knocked out", 46: "tech 1", 47: "tech 2", 48: "tech 3", 49: "tech 4", 50: "tech 5", 51: "tech 6",
    52: "tech 7", 53: "tech 8",
}


def s16(v):
    return (v + 0x8000 & 0xFFFF) - 0x8000


def cdiv(a, b):
    """C integer division and remainder (truncates towards zero)."""
    q = abs(a) // abs(b)
    q = q if (a >= 0) == (b > 0) else -q
    return q, a - q * b


# ---------------------------------------------------------------------------------------------------------------------
# game files and rendering, the same as tools/scripts/dw1sprites.py (copied so this tool runs on its own)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")
SLUS_PATH = os.path.join(EXTRACT, "SLUS_010.32")

DIGIMON_DATA, DIGIMON_DATA_SIZE = 0x8012CEB4, 52
DIGIMON_SKELETONS = 0x8011CE60
DIGIMON_FILE_NAMES = 0x80133B44
CLUT_Y = 488

LIGHT = (-0.5, -0.8, -0.6)  # towards the light, in view space (x right, y down, z into the screen)
BANDS = (0.72, 0.94, 1.14)  # shading levels: shadow, mid, lit
CULL = 1                    # which screen winding is a front face (1 or -1, 0 draws both sides)
UNLIT = [0, 0, 0]           # normal of polygons the game draws without lighting


class Slus:
    def __init__(self):
        self.data = open(SLUS_PATH, "rb").read()
        self.load = struct.unpack_from("<I", self.data, 0x18)[0]

    def off(self, addr):
        return addr - self.load + 0x800

    def u32(self, addr):
        return struct.unpack_from("<I", self.data, self.off(addr))[0]

    def file_name(self, digimon):
        o = self.off(DIGIMON_FILE_NAMES) + digimon * 8
        return self.data[o:o + 8].split(b"\0")[0].decode("ascii")

    def bone_count(self, digimon):
        return struct.unpack_from("<i", self.data, self.off(DIGIMON_DATA) + digimon * DIGIMON_DATA_SIZE + 20)[0]

    def skeleton(self, digimon):
        o = self.off(self.u32(DIGIMON_SKELETONS + digimon * 4))
        return [struct.unpack_from("<bb", self.data, o + i * 2) for i in range(self.bone_count(digimon))]


def rot_matrix(rx, ry, rz):
    """libgte RotMatrix: angles in 4096ths of a turn, M = Rx * Ry * Rz."""
    ax, ay, az = (a * 2 * math.pi / 4096 for a in (rx, ry, rz))
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    rxm = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    rym = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rzm = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    return mul(mul(rxm, rym), rzm)


def mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def apply(m, v):
    return [m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3)]


def load_texture(digimon):
    """(indices[128][256], palettes[16][16] of RGBA or None for transparent)."""
    with open(os.path.join(EXTRACT, "CHDAT", "ALLTIM.TIM"), "rb") as f:
        f.seek(digimon * 9 * 2048)
        data = f.read(9 * 2048)
    p = 8
    length, _, _, cw, ch = struct.unpack_from("<IHHHH", data, p)
    raw = struct.unpack_from(f"<{cw * ch}H", data, p + 12)
    palettes = [[_color(raw[r * cw + i]) for i in range(16)] for r in range(ch)]
    p += length
    _, _, _, w, h = struct.unpack_from("<IHHHH", data, p)
    pixels = data[p + 12:p + 12 + w * 2 * h]
    width = w * 4
    rows = [[(pixels[y * w * 2 + x // 2] >> (4 * (x & 1))) & 15 for x in range(width)] for y in range(h)]
    return rows, palettes


def _color(c):
    """(r, g, b, stp) or None for the transparent color 0. stp: drawn see-through on semi-transparent polygons."""
    if c == 0:
        return None
    return ((c & 31) * 255 // 31, (c >> 5 & 31) * 255 // 31, (c >> 10 & 31) * 255 // 31, bool(c & 0x8000))


def _indices(m, pos, mode, flag, n):
    """[(normal index or None, vertex index)] of a textured TMD polygon, after its n UV words.

    Partner models only use gouraud polygons (mode 0x34/0x3C: normal, vertex per corner). Some NPC models also use
    flat ones (0x24/0x2C: one normal, then the vertices two per word) and unlit ones (flag 1: a color word, then the
    vertices two per word)."""
    if flag & 1:
        packed = struct.unpack_from(f"<{n + (n & 1)}H", m, pos + 4)
        return [(None, v) for v in packed[:n]]
    if mode & 0x10:
        return [struct.unpack_from("<HH", m, pos + i * 4) for i in range(n)]
    normal, first = struct.unpack_from("<HH", m, pos)
    rest = struct.unpack_from(f"<{(n - 1) + ((n - 1) & 1)}H", m, pos + 4)
    return [(normal, first)] + [(normal, v) for v in rest[:n - 1]]


class _Table:
    """SVECTOR array in a file, indexed without bounds like the game does."""
    def __init__(self, data, offset):
        self.data, self.offset = data, offset

    def __getitem__(self, i):
        return struct.unpack_from("<hhh", self.data, self.offset + i * 8)


def model_path(slus, digimon):
    return os.path.join(EXTRACT, "CHDAT", f"MMD{digimon // 30}", slus.file_name(digimon) + ".MMD")


def has_model(slus, digimon):
    return os.path.exists(model_path(slus, digimon))


def view(tris, yaw, pitch):
    """Turn the model to the camera: x right, y down, z away from the viewer."""
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    turn = mul([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    m = turn  # the models face the camera as they are
    return [([apply(m, v) for v in vs], [apply(m, n) for n in ns], *rest) for vs, ns, *rest in tris]


def rasterize(tris, size, texture, shade=True):
    """Orthographic z-buffered render to rows of (r, g, b, a) or None, fitted into size x size.

    Like the PS1, texels whose color has the STP bit are drawn at 50% over what is behind them when the polygon is
    semi-transparent (blend mode 0). Opaque fragments are drawn first, then the see-through ones back to front."""
    rows, palettes = texture
    xs = [v[0] for t in tris for v in t[0]]
    ys = [v[1] for t in tris for v in t[0]]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
    scale = size * 0.9 / span
    ox = size / 2 - (min(xs) + max(xs)) / 2 * scale
    oy = size * 0.95 - max(ys) * scale  # stand on the bottom edge
    light = [c / math.sqrt(sum(x * x for x in LIGHT)) for c in LIGHT]

    color = [[None] * size for _ in range(size)]
    depth = [[1e30] * size for _ in range(size)]
    glass = {}  # (x, y): [(z, rgb)] of see-through fragments

    def fragments(vs, ns, uvs, clut, double):
        p = [(v[0] * scale + ox, v[1] * scale + oy, v[2]) for v in vs]
        area = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1])
        if abs(area) < 1e-9 or (CULL and not double and area * CULL < 0):  # back face, the PS1 skips it
            return
        lum = []
        for n in ns:
            ln = math.sqrt(sum(c * c for c in n))
            lum.append(max(0.0, -sum(a / ln * b for a, b in zip(n, light))) if ln else 0.5)
        x0, x1 = max(0, int(min(q[0] for q in p))), min(size - 1, int(max(q[0] for q in p)) + 1)
        y0, y1 = max(0, int(min(q[1] for q in p))), min(size - 1, int(max(q[1] for q in p)) + 1)
        if uvs is None:
            plain = (*clut, False)
        else:
            palette = palettes[clut] if 0 <= clut < len(palettes) else palettes[0]
        for y in range(y0, y1 + 1):
            py = y + 0.5
            for x in range(x0, x1 + 1):
                px = x + 0.5
                w0 = ((p[1][0] - px) * (p[2][1] - py) - (p[2][0] - px) * (p[1][1] - py)) / area
                w1 = ((p[2][0] - px) * (p[0][1] - py) - (p[0][0] - px) * (p[2][1] - py)) / area
                w2 = 1 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * p[0][2] + w1 * p[1][2] + w2 * p[2][2]
                if z >= depth[y][x]:
                    continue
                if uvs is None:
                    c = plain
                else:
                    u = int(w0 * uvs[0][0] + w1 * uvs[1][0] + w2 * uvs[2][0]) & 255
                    v = int(w0 * uvs[0][1] + w1 * uvs[1][1] + w2 * uvs[2][1]) % len(rows)
                    c = palette[rows[v][u]]
                if c is None:
                    continue
                rgb = c[:3]
                if shade:
                    l = w0 * lum[0] + w1 * lum[1] + w2 * lum[2]
                    k = BANDS[0] if l < 0.25 else BANDS[1] if l < 0.65 else BANDS[2]
                    rgb = tuple(min(255, int(ch * k)) for ch in rgb)
                yield x, y, z, rgb, c[3]

    for vs, ns, uvs, clut, semi, double in tris:  # opaque pass
        for x, y, z, rgb, stp in fragments(vs, ns, uvs, clut, double):
            if semi and stp:
                continue
            depth[y][x] = z
            color[y][x] = (*rgb, 255)
    for vs, ns, uvs, clut, semi, double in tris:  # see-through pass, against the finished depth buffer
        if semi:
            for x, y, z, rgb, stp in fragments(vs, ns, uvs, clut, double):
                if stp:
                    glass.setdefault((x, y), []).append((z, rgb))
    for (x, y), layers in glass.items():
        base = color[y][x]
        alpha = 1.0 if base else 0.0
        acc = [ch * alpha for ch in base[:3]] if base else [0.0, 0.0, 0.0]  # premultiplied
        for _, rgb in sorted(layers, key=lambda f: -f[0]):  # far to near
            acc = [0.5 * c + 0.5 * a for c, a in zip(rgb, acc)]
            alpha = 0.5 + 0.5 * alpha
        color[y][x] = (*(round(a / alpha) for a in acc), round(alpha * 255))
    return color


def png(img):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    h, w = len(img), len(img[0])
    raw = b"".join(b"\0" + bytes(v for c in row for v in (c if c else (0, 0, 0, 0))) for row in img)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ---------------------------------------------------------------------------------------------------------------------
# files

def resolve(slus, name):
    if name.isdigit():
        return int(name)
    for i in range(180):
        if slus.file_name(i).upper() == name.upper():
            return i
    raise SystemExit(f"no Digimon with model file {name}")


def read_mmd(slus, digimon):
    m = open(model_path(slus, digimon), "rb").read()
    tmd, table = struct.unpack_from("<II", m, 0)
    offsets, first = [], None
    while first is None or table + len(offsets) * 4 < table + first:
        o = struct.unpack_from("<i", m, table + len(offsets) * 4)[0]
        offsets.append(o)
        if o and (first is None or o < first):
            first = o
    return m, tmd, table, offsets


def load_objects(m, tmd):
    """TMD objects as [(vertices, normals, primitives)], parsed like dw1sprites.load_model."""
    nobj = struct.unpack_from("<I", m, tmd + 8)[0]
    base = tmd + 12
    objects = []
    for o in range(nobj):
        vt, _, nt, _, pt, npr, _ = struct.unpack_from("<IIIIIIi", m, base + o * 28)
        prims, p = [], base + pt
        for _ in range(npr):
            ilen, mode = m[p + 1], m[p + 3]
            n = 4 if mode & 8 else 3
            if mode & 4:
                uvs = [(m[p + 4 + i * 4], m[p + 5 + i * 4]) for i in range(n)]
                clut = (struct.unpack_from("<H", m, p + 6)[0] >> 6) - CLUT_Y
                pairs = _indices(m, p + 4 + n * 4, mode, m[p + 2], n)
            else:
                uvs, clut = None, tuple(m[p + 4:p + 7])
                pairs = _indices(m, p + 8, mode, m[p + 2], n)
            prims.append((uvs, clut, pairs, bool(mode & 2), bool(m[p + 2] & 2)))
            p += 4 + ilen * 4
        objects.append((_Table(m, base + vt), _Table(m, base + nt), prims))
    return objects


# ---------------------------------------------------------------------------------------------------------------------
# replay

class Animation:
    """One animation replayed frame by frame. frames[i] = pose after tick i + 1: per bone (scale, rotation, location),
    bone 0 being the entity itself (its location is the root motion)."""

    def __init__(self, m, table, offset, bones, loops=1, anim_id=0):
        self.anim_id = anim_id
        self.events = []      # (frame index, text)
        self.copies = {}      # frame index -> [(src x, y, w, h, dest x, y)] texture copies, in VRAM units
        self.opcodes = {}     # opcode -> count
        self.loops = []       # loop counts as written
        p = table + offset
        count = struct.unpack_from("<H", m, p)[0]
        has_scale = bool(count & 0x8000)
        self.frame_count = count & 0x7FFF
        p += 2
        pose = [[[4096] * 3, [0] * 3, [0] * 3] for _ in range(bones)]
        for b in range(1, bones):
            if has_scale:
                pose[b][0] = list(struct.unpack_from("<hhh", m, p))
                p += 6
            pose[b][1] = list(struct.unpack_from("<hhh", m, p))
            pose[b][2] = list(struct.unpack_from("<hhh", m, p + 6))
            p += 12
        self.m, self.ptr = m, p
        self.start = [[c[:] for c in b] for b in pose]
        self.frames = self._run(pose, bones, loops)

    def word(self, at):
        return struct.unpack_from("<h", self.m, at)[0]

    def _run(self, pose, bones, loops):
        # momentum per bone and channel: [scale1, subDelta, delta, subScale, subValue]
        mom = [[[0, 0, 0, 0, 0] for _ in range(9)] for _ in range(bones)]
        root = [0, 0, 0]
        ptr, frame, loop_end, loop_count, loop_start = self.ptr, 1, 1, 0, None
        frames = []
        passes = 0
        while len(frames) < MAX_FRAMES:
            # tickMomentum
            for b in range(bones):
                for j in range(9):
                    c = mom[b][j]
                    scale1, sub_delta, delta, sub_scale, sub_value = c
                    if delta == 0 and sub_delta == 0:
                        continue
                    value = delta
                    if sub_delta != 0:
                        sub_scale = s16(sub_scale - sub_delta)
                        if sub_scale < 1:
                            sub_scale = s16(sub_scale + scale1)
                            value += sub_value
                        c[3] = sub_scale
                    if b == 0 and j >= 6:
                        continue  # root motion: applyRootMomentum below
                    else:
                        group = pose[b][j // 3]
                        group[j % 3] = s16(group[j % 3] + value)
            # applyRootMomentum, after tickMomentum already stepped the root's subScale once (the game does both).
            # The game turns this by the entity's facing; here the entity faces the camera unturned.
            for i in range(3):
                c = mom[0][6 + i]
                if i == 0 and self.anim_id in (0x23, 0x24):
                    continue
                c[3] = s16(c[3] - c[1])
                if c[1] == 0 or c[3] > 0:
                    root[i] += c[2]
                else:
                    root[i] += c[2] + c[4]
                    c[3] = s16(c[3] + c[0])
            pose[0][2] = root[:]

            if (self.word(ptr) & 0xF000) == 0x1000:
                loop_count = self.word(ptr) & 0xFF
                self.loops.append(loop_count)
                ptr += 2
                loop_start = ptr
                loop_end = self.word(ptr) & 0xFFF

            index = len(frames)
            while frame == loop_end:
                op = self.word(ptr) & 0xF000
                self.opcodes[op >> 12] = self.opcodes.get(op >> 12, 0) + 1
                if op == 0x4000:
                    arg = self.word(ptr + 2) & 0xFFFF
                    self.events.append((index, f"sound vab {arg >> 8} id {arg & 0xFF}"))
                    ptr += 4
                elif op == 0x3000:
                    a, b_, c = (self.word(ptr + 2 + i * 2) & 0xFFFF for i in range(3))
                    self.copies.setdefault(index, []).append((a >> 8, a & 0xFF, b_ >> 8, b_ & 0xFF, c >> 8, c & 0xFF))
                    self.events.append((index, f"texture copy {a >> 8},{a & 0xFF} {b_ >> 8}x{b_ & 0xFF}"
                                               f" -> {c >> 8},{c & 0xFF}"))
                    ptr += 8
                elif op == 0x2000:
                    if loop_count == 0xFF:  # forever in the game: play it `loops` times here
                        passes += 1
                        count = 0 if passes >= loops else 0xFF
                    else:
                        loop_count = (loop_count - 1) & 0xFF  # a byte in the game: a count of 0 plays 256 times
                        count = loop_count
                    if count == 0:
                        ptr += 4
                    else:
                        self.events.append((index, f"loop back to frame {self.word(ptr + 2)}"))
                        frame = self.word(ptr + 2)
                        ptr = loop_start
                elif op == 0x1000:
                    loop_count = self.word(ptr) & 0xFF
                    self.loops.append(loop_count)
                    ptr += 2
                    loop_start = ptr
                elif op == 0x0000:
                    ptr += 2
                    while self.word(ptr) & 0x8000:
                        head = self.word(ptr) & 0xFFFF
                        bone, mask, scale = head & 0x3F, (head >> 6) & 0x1FF, self.word(ptr + 2)
                        ptr += 4
                        for i in range(9):
                            if mask & (0x100 >> i):
                                value = self.word(ptr)
                                ptr += 2
                                if bone >= bones:
                                    continue
                                c = mom[bone][i]
                                delta, sub = cdiv(value, scale)
                                c[2] = delta
                                if sub != 0:
                                    c[4] = -1 if sub < 1 else 1
                                    c[0] = scale
                                    c[3] = scale
                                c[1] = abs(sub)
                else:
                    raise ValueError(f"unknown opcode {op:#x} at {ptr:#x}")
                loop_end = self.word(ptr) & 0xFFF

            frames.append([[c[:] for c in b] for b in pose])
            if frame == self.frame_count:
                break
            frame += 1
        return frames


def world_matrices(skeleton, pose, root_motion):
    out = [None] * len(skeleton)
    for b in range(len(skeleton)):
        scale, rot, loc = pose[b]
        r = rot_matrix(*rot)
        r = [[r[i][j] * scale[j] / 4096 for j in range(3)] for i in range(3)]
        if b == 0:
            loc = loc if root_motion else [0, loc[1], 0]  # in place, but keep hops
            out[0] = (r, list(loc))
            continue
        parent = skeleton[b][1]
        pm, pt = out[parent] if parent >= 0 else out[0]
        out[b] = (mul(pm, r), [a + c for a, c in zip(apply(pm, loc), pt)])
    return out


def triangles(objects, skeleton, pose, root_motion=False):
    world = world_matrices(skeleton, pose, root_motion)
    tris = []
    for b, (obj, _) in enumerate(skeleton):
        if obj < 0 or obj >= len(objects):
            continue
        mat, trans = world[b]
        verts, norms, prims = objects[obj]
        for uvs, clut, pairs, semi, double in prims:
            pts = [[a + c for a, c in zip(apply(mat, verts[v]), trans)] for _, v in pairs]
            nrm = [apply(mat, norms[n]) if n is not None else UNLIT for n, _ in pairs]
            for a, b_, c in ((0, 1, 2), (1, 3, 2)) if len(pts) == 4 else ((0, 1, 2),):
                uv = [uvs[a], uvs[b_], uvs[c]] if uvs else None
                tris.append(([pts[a], pts[b_], pts[c]], [nrm[a], nrm[b_], nrm[c]], uv, clut, semi, double))
    return tris


def copy_texture(texture, copies):
    """Apply 0x3000 texture copies to the model's 256x128 4bpp page (VRAM x units are 4 texels)."""
    rows, palettes = texture
    rows = [r[:] for r in rows]
    for sx, sy, w, h, dx, dy in copies:
        block = [rows[(sy + y) % len(rows)][sx * 4:(sx + w) * 4] for y in range(h)]
        for y, line in enumerate(block):
            r = rows[(dy + y) % len(rows)]
            r[dx * 4:dx * 4 + len(line)] = line
    return rows, palettes


# ---------------------------------------------------------------------------------------------------------------------
# a model with its animations

class Model:
    def __init__(self, slus, name):
        self.digimon = resolve(slus, name)
        self.name = slus.file_name(self.digimon)
        self.m, tmd, self.table, self.offsets = read_mmd(slus, self.digimon)
        self.skeleton = slus.skeleton(self.digimon)
        self.objects = load_objects(self.m, tmd)
        self.texture = load_texture(self.digimon)

    def animation(self, anim, loops=1):
        if anim >= len(self.offsets) or not self.offsets[anim]:
            raise SystemExit(f"{self.name} has no animation {anim}")
        return Animation(self.m, self.table, self.offsets[anim], len(self.skeleton), loops, anim)

    def frame_tris(self, animation, yaw, pitch, root_motion=False):
        """Per frame: (triangles turned to the camera, texture with the swaps made so far)."""
        texture, out = self.texture, []
        for i, pose in enumerate(animation.frames):
            if i in animation.copies:
                texture = copy_texture(texture, animation.copies[i])
            out.append((view(triangles(self.objects, self.skeleton, pose, root_motion), yaw, pitch), texture))
        return out


def parse_spec(spec):
    name, _, anim = spec.partition(":")
    return name, int(anim or 0)


def render(specs, size, yaw, pitch, loops, step, root_motion, shade):
    """Frames as rows of RGBA, the animations side by side, each framed by its bounds over the whole animation."""
    slus = Slus()
    panels = []
    for spec in specs:
        name, anim = parse_spec(spec)
        model = Model(slus, name)
        animation = model.animation(anim, loops)
        frames = model.frame_tris(animation, yaw, pitch, root_motion)
        pts = [v for tris, _ in frames for t in tris for v in t[0]]
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        # zero-area triangles at the corners: rasterize then fits every frame to the same box, so nothing jitters
        frame_box = [([lo, lo, lo], [UNLIT] * 3, None, (0, 0, 0), False, False),
                     ([hi, hi, hi], [UNLIT] * 3, None, (0, 0, 0), False, False)]
        images = [rasterize(tris + frame_box, size, texture, shade) for tris, texture in frames[::step]]
        panels.append((f"{model.name}:{anim}", images))
        print(f"{model.name}:{anim}: {len(animation.frames)} frames", file=sys.stderr)
    count = max(len(images) for _, images in panels)
    out = []
    for i in range(count):
        rows = [[] for _ in range(size)]
        for _, images in panels:
            img = images[min(i, len(images) - 1)]
            for y in range(size):
                rows[y] += img[y]
        out.append(rows)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# output

BACKGROUND = (44, 48, 58)


def flatten(img):
    def over(c):
        if c is None:
            return BACKGROUND
        a = c[3] / 255
        return tuple(round(c[i] * a + BACKGROUND[i] * (1 - a)) for i in range(3))
    return [[over(c) for c in row] for row in img]


def gif(frames, delay):
    """Animated GIF (looping) of RGB frames, one global palette of at most 256 colors."""
    frames = [flatten(f) for f in frames]
    colors = {c for f in frames for row in f for c in row}
    shift = 0
    while len(colors) > 256:  # drop low bits until the colors fit
        shift += 1
        colors = {tuple(v >> shift << shift for v in c) for c in colors}
    palette = sorted(colors)
    index = {c: i for i, c in enumerate(palette)}
    bits = max(1, (len(palette) - 1).bit_length())
    table = palette + [(0, 0, 0)] * ((1 << bits) - len(palette))
    h, w = len(frames[0]), len(frames[0][0])
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", w, h, 0xF0 | (bits - 1), 0, 0))
    out += bytes(v for c in table for v in c)
    out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00"
    for f in frames:
        pixels = [index[tuple(v >> shift << shift for v in c)] for row in f for c in row]
        out += b"\x21\xF9\x04\x00" + struct.pack("<H", delay) + b"\x00\x00"
        out += b"\x2C" + struct.pack("<HHHHB", 0, 0, w, h, 0)
        min_size = max(2, bits)
        data = lzw(pixels, min_size)
        out.append(min_size)
        for i in range(0, len(data), 255):
            chunk = data[i:i + 255]
            out.append(len(chunk))
            out += chunk
        out.append(0)
    out.append(0x3B)
    return bytes(out)


def lzw(pixels, min_size):
    clear, end = 1 << min_size, (1 << min_size) + 1
    out, acc, nbits = bytearray(), 0, 0
    size = min_size + 1

    def emit(code):
        nonlocal acc, nbits
        acc |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    table = {(i,): i for i in range(clear)}
    nxt = end + 1
    emit(clear)
    cur = ()
    for p in pixels:
        key = cur + (p,)
        if key in table:
            cur = key
            continue
        emit(table[cur])
        if nxt < 4096:
            table[key] = nxt
            if nxt == 1 << size and size < 12:
                size += 1
            nxt += 1
        else:
            emit(clear)
            table = {(i,): i for i in range(clear)}
            nxt, size = end + 1, min_size + 1
        cur = (p,)
    if cur:
        emit(table[cur])
    emit(end)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def sheet(frames, columns):
    h, w = len(frames[0]), len(frames[0][0])
    rows_n = math.ceil(len(frames) / columns)
    img = [[BACKGROUND] * (w * columns) for _ in range(h * rows_n)]
    for i, f in enumerate(frames):
        ox, oy = (i % columns) * w, (i // columns) * h
        for y in range(h):
            img[oy + y][ox:ox + w] = flatten([f[y]])[0]
    return png([[(*c, 255) if c else None for c in row] for row in img])


# ---------------------------------------------------------------------------------------------------------------------
# commands

def cmd_list(name):
    slus = Slus()
    model = Model(slus, name)
    present = [i for i, o in enumerate(model.offsets) if o]
    print(f"{model.name} (#{model.digimon}): {len(model.skeleton)} bones, {len(model.offsets)} slots, "
          f"{len(present)} animations, {len(model.m)} bytes")
    print(f"{'id':>3}  {'frames':>6}  {'loops':<8} {'sounds':>6} {'tex':>3}  used for")
    for i, o in enumerate(model.offsets):
        use = USES.get(i, "")
        if not o:
            if use:
                print(f"{i:>3}  {'-':>6}  {'MISSING':<8} {'':>6} {'':>3}  {use}")
            continue
        a = model.animation(i)
        loops = ",".join("forever" if c == 0xFF else str(c) for c in a.loops) or "-"
        print(f"{i:>3}  {a.frame_count:>6}  {loops:<8} {a.opcodes.get(4, 0):>6} {a.opcodes.get(3, 0):>3}  {use}")


def cmd_dump(spec, loops):
    slus = Slus()
    name, anim = parse_spec(spec)
    model = Model(slus, name)
    a = model.animation(anim, loops)
    json.dump({
        "digimon": model.digimon, "model": model.name, "animation": anim, "frameCount": a.frame_count,
        "skeleton": [{"object": o, "parent": p} for o, p in model.skeleton],
        "events": [{"frame": f, "event": e} for f, e in a.events],
        "frames": [[{"scale": s, "rotation": r, "location": l} for s, r, l in pose] for pose in a.frames],
    }, sys.stdout)
    print()


def options(args):
    opts = {"size": 160, "yaw": 28, "pitch": 12, "loops": 1, "step": 1, "root": False, "flat": False, "columns": 8}
    rest = []
    it = iter(args)
    for a in it:
        if a == "--root-motion":
            opts["root"] = True
        elif a == "--flat":
            opts["flat"] = True
        elif a.startswith("--") and a[2:] in opts:
            opts[a[2:]] = int(next(it))
        else:
            rest.append(a)
    return opts, rest


USAGE = """usage:
  dw1anim.py list <digimon>
  dw1anim.py gif <out.gif> <digimon:anim>... [options]
  dw1anim.py sheet <out.png> <digimon:anim>... [options]
  dw1anim.py dump <digimon:anim> [--loops N]
<digimon> is an id or model file name (TENT, AGUM). Options:
  --size N      pixels per animation (160)        --yaw D --pitch D  camera angles in degrees (28, 12)
  --loops N     plays of a forever loop (1)       --step N           render every Nth frame (1)
  --columns N   frames per row on a sheet (8)     --root-motion      let walks and runs move across the frame
  --flat        no shading, texture colors only"""


def main():
    opts, args = options(sys.argv[1:])
    if not args:
        raise SystemExit(USAGE)
    cmd = args[0]
    if cmd == "list" and len(args) == 2:
        cmd_list(args[1])
    elif cmd == "dump" and len(args) == 2:
        cmd_dump(args[1], opts["loops"])
    elif cmd in ("gif", "sheet") and len(args) >= 3:
        frames = render(args[2:], opts["size"], opts["yaw"], opts["pitch"], opts["loops"], opts["step"],
                        opts["root"], not opts["flat"])
        with open(args[1], "wb") as f:
            if cmd == "gif":
                f.write(gif(frames, round(100 * opts["step"] / FPS)))
            else:
                f.write(sheet(frames, opts["columns"]))
        print(f"Wrote {args[1]} ({len(frames)} frames)", file=sys.stderr)
    else:
        raise SystemExit(USAGE)


if __name__ == "__main__":
    main()
