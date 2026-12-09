"""Pixel-art sprites of Digimon, rendered from the game's own 3D models.

    python3 tools/scripts/dw1sprites.py <out_dir> [ids...]        write <id>-<size>.png for the given (default: all)
    python3 tools/scripts/dw1sprites.py --big <out_dir> <id>      a large, unstylized render to check the geometry

Every Digimon in the game is a 3D model, there are no 2D sprites of them. This renders the model in the pose of its
first animation frame, at sprite size, with the model's own texture, and then gives it a 1990s handheld look: nearest
texel sampling, a few shading bands, a small palette and a dark outline.

The data, as the game reads it (src/Model.cpp loadMMD, initializeDigimonObject, startAnimation):
- CHDAT/MMD<id / 30>/<DIGIMON_FILE_NAMES[id]>.MMD: u32 offset of a TMD model, u32 offset of the animation table.
  Every TMD object is one part of the body; all primitives are textured gouraud triangles and quads.
- CHDAT/ALLTIM.TIM: 9 sectors per Digimon, a 4bpp 256x128 TIM with 16 palettes (CLUT rows from y 488).
- DIGIMON_SKELETONS[id]: per bone (object, parent). DigimonData.boneCount bones.
- Animation 0 starts with the pose of bones 1..n: [scale xyz if frameCount & 0x8000], rotation xyz, location xyz.
"""
import math
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")
SLUS_PATH = os.path.join(EXTRACT, "SLUS_010.32")

DIGIMON_DATA, DIGIMON_DATA_SIZE = 0x8012CEB4, 52
DIGIMON_SKELETONS = 0x8011CE60
DIGIMON_FILE_NAMES = 0x80133B44
CLUT_Y = 488

# look: sprite size, view and style
SIZES = (24, 32, 48)  # sprite sizes written, square: small enough to read as pixel art, each its own render
SUPER = 4             # rendered at size * SUPER, then reduced by majority vote per block
YAW, PITCH = 28, 12   # degrees: turned a bit to the side, seen a bit from above
LIGHT = (-0.5, -0.8, -0.6)  # towards the light, in view space (x right, y down, z into the screen)
BANDS = (0.72, 0.94, 1.14)  # shading levels: shadow, mid, lit
CULL = 1              # which screen winding is a front face (1 or -1, 0 draws both sides)
COLORS = 14           # palette size per sprite (plus outline and transparent)
OUTLINE = (24, 20, 32)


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


# ---------------------------------------------------------------------------------------------------------------------
# matrices: 3x3 lists plus a translation, the way libgte builds them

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


# ---------------------------------------------------------------------------------------------------------------------
# loading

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


UNLIT = [0, 0, 0]  # normal of polygons the game draws without lighting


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


def load_model(slus, digimon):
    """List of triangles: [(3 vertices, 3 normals, 3 uvs or None, clut row or RGB, semi-transparent, double-sided)]."""
    m = open(model_path(slus, digimon), "rb").read()
    tmd_off, anim_off = struct.unpack_from("<II", m, 0)
    nobj = struct.unpack_from("<I", m, tmd_off + 8)[0]
    obj_base = tmd_off + 12

    objects = []
    for o in range(nobj):
        vt, nv, nt, nn, pt, npr, _ = struct.unpack_from("<IIIIIIi", m, obj_base + o * 28)
        # read by index without the counts: like the GPU code, some models (Tanemon) index past their own list
        # into the next object's
        verts = _Table(m, obj_base + vt)
        norms = _Table(m, obj_base + nt)
        prims, p = [], obj_base + pt
        for _ in range(npr):
            ilen, mode = m[p + 1], m[p + 3]
            quad = mode & 8
            n = 4 if quad else 3
            if mode & 4:  # textured
                uvs = [(m[p + 4 + i * 4], m[p + 5 + i * 4]) for i in range(n)]
                clut = (struct.unpack_from("<H", m, p + 6)[0] >> 6) - CLUT_Y
                nv_pairs = _indices(m, p + 4 + n * 4, mode, m[p + 2], n)
            else:  # plain color (ShogunGekomon): one RGB word instead of the UVs; clut holds the color
                uvs, clut = None, tuple(m[p + 4:p + 7])
                nv_pairs = _indices(m, p + 8, mode, m[p + 2], n)
            # mode bit 1: semi-transparent (ClearAgumon); flag bit 1: drawn from both sides
            prims.append((uvs, clut, nv_pairs, bool(mode & 2), bool(m[p + 2] & 2)))
            p += 4 + ilen * 4
        objects.append((verts, norms, prims))

    # pose: animation 0, first frame
    skeleton = slus.skeleton(digimon)
    anim = anim_off + struct.unpack_from("<i", m, anim_off)[0]
    frame_count = struct.unpack_from("<H", m, anim)[0]
    p = anim + 2
    world = [None] * len(skeleton)
    world[0] = ([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0, 0, 0])
    for bone in range(1, len(skeleton)):
        scale = (4096, 4096, 4096)
        if frame_count & 0x8000:
            scale = struct.unpack_from("<hhh", m, p)
            p += 6
        rot = struct.unpack_from("<hhh", m, p)
        loc = struct.unpack_from("<hhh", m, p + 6)
        p += 12
        r = rot_matrix(*rot)
        r = [[r[i][j] * scale[j] / 4096 for j in range(3)] for i in range(3)]
        parent = skeleton[bone][1]
        pm, pt_ = world[parent] if parent >= 0 else world[0]
        world[bone] = (mul(pm, r), [a + b for a, b in zip(apply(pm, loc), pt_)])

    tris = []
    for bone, (obj, _) in enumerate(skeleton):
        if obj < 0 or obj >= len(objects):
            continue
        mat, trans = world[bone]
        verts, norms, prims = objects[obj]
        for uvs, clut, nv_pairs, semi, double in prims:
            pts = [[a + b for a, b in zip(apply(mat, verts[v]), trans)] for _, v in nv_pairs]
            nrm = [apply(mat, norms[n]) if n is not None else UNLIT for n, _ in nv_pairs]
            for a, b, c in ((0, 1, 2), (1, 3, 2)) if len(pts) == 4 else ((0, 1, 2),):
                uv = [uvs[a], uvs[b], uvs[c]] if uvs else None
                tris.append(([pts[a], pts[b], pts[c]], [nrm[a], nrm[b], nrm[c]], uv, clut, semi, double))
    return tris


# ---------------------------------------------------------------------------------------------------------------------
# rendering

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


def reduce(img, factor):
    """Block-wise average of the covered pixels (small details like eyes survive), empty if mostly uncovered.
    The palette step afterwards snaps the averages back to a few crisp colors."""
    n = len(img) // factor
    out = [[None] * n for _ in range(n)]
    for y in range(n):
        for x in range(n):
            block = [img[yy][xx] for yy in range(y * factor, y * factor + factor)
                     for xx in range(x * factor, x * factor + factor) if img[yy][xx] is not None]
            if len(block) * 2 < factor * factor:  # mostly empty
                continue
            weight = sum(c[3] for c in block)
            rgb = tuple(round(sum(c[i] * c[3] for c in block) / weight) for i in range(3))
            alpha = weight / len(block)
            out[y][x] = (*rgb, 255 if alpha > 225 else 190 if alpha > 150 else 130)  # a few glass levels
    return out


def quantize(img, count):
    """Median cut down to count colors (alpha counts as a fourth channel)."""
    pixels = [c for row in img for c in row if c is not None]
    if not pixels:
        return img
    boxes = [pixels]
    while len(boxes) < count:
        boxes.sort(key=lambda b: max(max(c[i] for c in b) - min(c[i] for c in b) for i in range(4)) * (len(b) > 1))
        box = boxes.pop()
        if len(box) < 2:
            boxes.append(box)
            break
        ch = max(range(4), key=lambda i: max(c[i] for c in box) - min(c[i] for c in box))
        box.sort(key=lambda c: c[ch])
        boxes += [box[:len(box) // 2], box[len(box) // 2:]]
    palette = [tuple(sum(c[i] for c in b) // len(b) for i in range(4)) for b in boxes if b]
    cache = {}

    def nearest(c):
        if c not in cache:
            cache[c] = min(palette, key=lambda p: sum((a - b) ** 2 for a, b in zip(p, c)))
        return cache[c]
    return [[nearest(c) if c is not None else None for c in row] for row in img]


def outline(img):
    """Selective outline: a dark shade of the color it borders, so dark Digimon keep a visible edge."""
    n = len(img)
    out = [row[:] for row in img]
    for y in range(n):
        for x in range(n):
            if img[y][x] is not None:
                continue
            near = [img[y + dy][x + dx] for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if 0 <= x + dx < n and 0 <= y + dy < n and img[y + dy][x + dx] is not None]
            if near:
                c = max(near, key=lambda c: sum(c[:3]))
                rgb = tuple(int(o * 0.6 + v * 0.3) for o, v in zip(OUTLINE, c)) if sum(c[:3]) > 150 else \
                    tuple(min(255, v + 46) for v in OUTLINE)
                out[y][x] = (*rgb, 255)
    return out


def lift(img):
    """Lift the shadows a little: PS1 textures are made for a TV, they look murky at icon size."""
    curve = [round(255 * (v / 255) ** 0.8) for v in range(256)]
    return [[(*(curve[v] for v in c[:3]), c[3]) if c else None for c in row] for row in img]


def png(img):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    h, w = len(img), len(img[0])
    raw = b"".join(b"\0" + bytes(v for c in row for v in (c if c else (0, 0, 0, 0))) for row in img)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def model_path(slus, digimon):
    return os.path.join(EXTRACT, "CHDAT", f"MMD{digimon // 30}", slus.file_name(digimon) + ".MMD")


def has_model(slus, digimon):
    return os.path.exists(model_path(slus, digimon))


def sprite(slus, digimon, size):
    tris = view(load_model(slus, digimon), YAW, PITCH)
    # one pixel border for the outline
    img = reduce(rasterize(tris, (size - 2) * SUPER, load_texture(digimon)), SUPER)
    img = quantize(lift(img), COLORS)
    img = [[None] * size] + [[None] + row + [None] for row in img] + [[None] * size]
    return outline(img)


def export(out_dir, ids, keep_fresh=False):
    """Write <id>-<size>.png for each Digimon id that has a model. Returns the ids written.

    keep_fresh: skip sprites that are newer than this script (the editor uses it to start quickly)."""
    os.makedirs(out_dir, exist_ok=True)
    slus = Slus()
    script_time = os.path.getmtime(os.path.abspath(__file__))
    written = []
    for digimon in ids:
        if not has_model(slus, digimon):
            continue
        for size in SIZES:
            path = os.path.join(out_dir, f"{digimon}-{size}.png")
            if keep_fresh and os.path.exists(path) and os.path.getmtime(path) > script_time:
                continue
            with open(path, "wb") as f:
                f.write(png(sprite(slus, digimon, size)))
        written.append(digimon)
    return written


def main():
    args = sys.argv[1:]
    if args and args[0] == "--big":
        out, digimon = args[1], int(args[2])
        slus = Slus()
        tris = view(load_model(slus, digimon), YAW, PITCH)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"{digimon}-big.png"), "wb") as f:
            f.write(png(rasterize(tris, 256, load_texture(digimon), shade=False)))
        return
    out = args[0] if args else "sprites"
    ids = [int(a) for a in args[1:]] or list(range(1, 66))
    print(f"Wrote {len(export(out, ids))} sprites to {out}/")


if __name__ == "__main__":
    main()
