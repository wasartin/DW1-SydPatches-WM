"""Digimon pictures from the game's card collection (CARD/CARD.ALL).

    python3 tools/scripts/dw1cards.py <out_dir>

CARD.ALL holds 66 cards of 14 sectors each, one 8bpp TIM per card (150x180, with a frame and the Japanese name at the
bottom). CARD_DATA in the SLUS says which Digimon each card shows. Only Champions, Ultimates and a few others have a
card: Fresh, In-Training and most Rookies have none.

export() writes the art of each card, without the frame and name, as <digimon id>.png.
"""
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTRACT = os.path.join(ROOT, "extract", "DIGIMON")
CARD_ALL = os.path.join(EXTRACT, "CARD", "CARD.ALL")
SLUS = os.path.join(EXTRACT, "SLUS_010.32")
CARD_DATA, CARD_COUNT, CARD_SIZE = 0x8012FFD8, 66, 14 * 2048
CARD_FIXES = {65: 115}  # asm/GameData.asm: vanilla gives Machinedramon's card the wrong Digimon
CROP = (6, 6, 134, 144)  # left, top, right, bottom: the art inside the frame, above the name


def card_digimon():
    """{digimon id: card number}, first card wins."""
    slus = open(SLUS, "rb").read()
    load = struct.unpack_from("<I", slus, 0x18)[0]
    base = CARD_DATA - load + 0x800
    out = {}
    for card in range(CARD_COUNT):
        digimon = CARD_FIXES.get(card, slus[base + card * 4])
        out.setdefault(digimon, card)
    return out


def _rgba(c):
    if c == 0:  # fully transparent on the PS1
        return (0, 0, 0, 0)
    return ((c & 31) * 255 // 31, (c >> 5 & 31) * 255 // 31, (c >> 10 & 31) * 255 // 31, 255)


def card_image(data, card):
    """(width, height, rows of RGBA bytes) for one card, cropped to its art."""
    p = card * CARD_SIZE + 8
    length = struct.unpack_from("<I", data, p)[0]
    clut = [_rgba(c) for c in struct.unpack_from("<256H", data, p + 12)]
    p += length
    _, _, _, w, h = struct.unpack_from("<IHHHH", data, p)
    width, pixels = w * 2, data[p + 12:p + 12 + w * 2 * h]
    left, top, right, bottom = CROP
    rows = [bytes(v for x in range(left, right) for v in clut[pixels[y * width + x]]) for y in range(top, bottom)]
    return right - left, bottom - top, rows


def png(width, height, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def export(out_dir, ids=None):
    """Write <id>.png for every Digimon with a card (or only those in ids). Returns the ids written."""
    os.makedirs(out_dir, exist_ok=True)
    data = open(CARD_ALL, "rb").read()
    written = []
    for digimon, card in sorted(card_digimon().items()):
        if ids is not None and digimon not in ids:
            continue
        with open(os.path.join(out_dir, f"{digimon}.png"), "wb") as f:
            f.write(png(*card_image(data, card)))
        written.append(digimon)
    return written


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "sprites"
    print(f"Wrote {len(export(out))} pictures to {out}/")
