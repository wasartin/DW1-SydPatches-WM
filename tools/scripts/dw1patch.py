#!/usr/bin/env python3
"""Make a zip that turns an original US disc image into this build on Windows, without building anything there.

The patch holds, for every sector of the build, which sector of the original disc it comes from, and the XOR of the
two where they differ. So it is useless without the original disc. The zip also has the scripts that apply it, from
tools/windows/patch (nothing to install: they use the PowerShell that comes with Windows).

Patch file, little endian:
    "DW1PATCH", int32 original sectors, sha256 of the original, int32 new sectors, sha256 of the build
    then raw deflate data: int32 run count, and per run int32 sectors, int32 first original sector, byte differs,
    followed by sectors * 2336 bytes of XOR if differs is 1
A sector is 2352 bytes. The first 16 (sync, address, mode) are not stored, they follow from the sector number.

Usage: dw1patch.py <original.bin> <build.bin> <out.zip>
"""

import hashlib
import os
import struct
import sys
import zipfile
import zlib

SECTOR = 2352
HEAD = 16
BODY = SECTOR - HEAD
MAGIC = b"DW1PATCH"
SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "windows", "patch")


def bcd(value):
    return value // 10 * 16 + value % 10


def sector_head(sector):
    frame = sector + 150
    return b"\0" + b"\xff" * 10 + b"\0" + bytes([bcd(frame // 4500), bcd(frame // 75 % 60), bcd(frame % 75), 2])


def xor(a, b):
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little")


def make(old, new):
    old_count, new_count = len(old) // SECTOR, len(new) // SECTOR
    by_body, by_data = {}, {}
    for i in range(old_count):
        body = old[i * SECTOR + HEAD:(i + 1) * SECTOR]
        by_body.setdefault(body, i)
        by_data.setdefault(body[8:2056], i)

    runs = []  # [sectors, first original sector, differs]
    chunks = []  # XOR data per run
    shift = 0  # distance to the original sector the last one came from
    for i in range(new_count):
        if new[i * SECTOR:i * SECTOR + HEAD] != sector_head(i):
            sys.exit(f"sector {i} of the build has an unexpected header")
        body = new[i * SECTOR + HEAD:(i + 1) * SECTOR]
        near = min(max(i + shift, 0), old_count - 1)
        near_body = old[near * SECTOR + HEAD:(near + 1) * SECTOR]
        if near_body == body:
            source, differs = near, 0
        elif body in by_body:
            source, differs = by_body[body], 0
        else:
            same_data = near_body[8:2056] == body[8:2056]
            source, differs = near if same_data else by_data.get(body[8:2056], near), 1
        shift = source - i
        if runs and runs[-1][2] == differs and runs[-1][1] + runs[-1][0] == source:
            runs[-1][0] += 1
        else:
            runs.append([1, source, differs])
            chunks.append([])
        if differs:
            chunks[-1].append(xor(body, old[source * SECTOR + HEAD:(source + 1) * SECTOR]))

    raw = bytearray(struct.pack("<i", len(runs)))
    for run, chunk in zip(runs, chunks):
        raw += struct.pack("<iiB", *run) + b"".join(chunk)
    deflate = zlib.compressobj(9, zlib.DEFLATED, -15)
    return (MAGIC + struct.pack("<i", old_count) + hashlib.sha256(old).digest() +
            struct.pack("<i", new_count) + hashlib.sha256(new).digest() +
            deflate.compress(bytes(raw)) + deflate.flush())


def apply(old, patch):
    """The same steps as apply-patch.ps1, to check a patch before it is sent to anyone."""
    count = struct.unpack_from("<i", patch, 44)[0]
    raw = zlib.decompress(patch[80:], -15)
    out, pos = bytearray(), 4
    for _ in range(struct.unpack_from("<i", raw, 0)[0]):
        sectors, source, differs = struct.unpack_from("<iiB", raw, pos)
        pos += 9
        for i in range(sectors):
            body = old[(source + i) * SECTOR + HEAD:(source + i + 1) * SECTOR]
            if differs:
                body = xor(body, raw[pos:pos + BODY])
                pos += BODY
            out += sector_head(len(out) // SECTOR) + body
    if len(out) != count * SECTOR:
        sys.exit("the patch gives the wrong size")
    return bytes(out)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    old, new = (open(path, "rb").read() for path in sys.argv[1:3])
    for path, data in zip(sys.argv[1:3], (old, new)):
        if not data or len(data) % SECTOR:
            sys.exit(f"{path} is not a raw .bin disc image (2352 bytes per sector)")
    patch = make(old, new)
    if apply(old, patch) != new:
        sys.exit("the patch does not recreate the build")
    with zipfile.ZipFile(sys.argv[3], "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("DigimonWorld.dw1patch", patch)
        for name in sorted(os.listdir(SCRIPTS)):
            if name.startswith("."):
                continue
            text = open(os.path.join(SCRIPTS, name), encoding="ascii").read()  # cmd wants CRLF
            z.writestr(name, text.replace("\n", "\r\n"))
    print(f"{sys.argv[3]}: {os.path.getsize(sys.argv[3]) / 1e6:.1f} MB, checked: it recreates {sys.argv[2]} exactly")


if __name__ == "__main__":
    main()
