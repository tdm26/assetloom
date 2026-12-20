"""Read the thumbnail out of an old Poser ``.rsr`` file.

Poser 4 and earlier kept each library item's picture in a Mac resource file
(``Pose.rsr`` beside ``Pose.pz2``) holding one QuickDraw PICT. Only the pixel
formats Poser wrote are handled: packed 32/24-bit, 16-bit and 8-bit bitmaps."""
from __future__ import annotations

import struct

from PIL import Image

_MAX = 2048          # thumbnails are 91x91; anything huge is not one


def _unpack_bits(data: bytes, pos: int, end: int, want: int, unit: int = 1) -> bytes:
    out = bytearray()
    while pos < end and len(out) < want:
        n = data[pos]
        pos += 1
        if n < 128:
            out += data[pos:pos + (n + 1) * unit]
            pos += (n + 1) * unit
        elif n > 128:
            out += data[pos:pos + unit] * (257 - n)
            pos += unit
    return bytes(out[:want]) + b"\0" * max(0, want - len(out))


def _rows(data: bytes, pos: int, row_bytes: int, height: int, pack_type: int, pixel_size: int):
    """The packed pixel rows that follow a pixmap header; returns (rows, pos)."""
    rows = []
    packed = row_bytes >= 8 and pack_type != 1
    unit = 2 if (pixel_size == 16 and pack_type == 3) else 1
    for _ in range(height):
        if not packed:
            rows.append(data[pos:pos + row_bytes])
            pos += row_bytes
            continue
        if row_bytes > 250:
            n = struct.unpack_from(">H", data, pos)[0]
            pos += 2
        else:
            n = data[pos]
            pos += 1
        rows.append(_unpack_bits(data, pos, pos + n, row_bytes, unit))
        pos += n
    return rows, pos


def _bitmap(data: bytes, pos: int, direct: bool) -> Image.Image | None:
    if direct:
        pos += 4                                   # baseAddr
    row_bytes = struct.unpack_from(">H", data, pos)[0] & 0x3FFF
    top, left, bottom, right = struct.unpack_from(">4h", data, pos + 2)
    w, h = right - left, bottom - top
    if not (0 < w <= _MAX and 0 < h <= _MAX):
        return None
    pack_type = struct.unpack_from(">H", data, pos + 12)[0]
    pixel_size, cmp_count = struct.unpack_from(">HH", data, pos + 28)[0], struct.unpack_from(">H", data, pos + 30)[0]
    pos += 46                                      # past the PixMap record
    palette = None
    if not direct:                                 # colour table
        count = struct.unpack_from(">H", data, pos + 6)[0] + 1
        pos += 8
        palette = [0] * 768
        for i in range(count):
            idx, r, g, b = struct.unpack_from(">4H", data, pos + i * 8)
            j = i if idx > 255 else idx
            palette[j * 3:j * 3 + 3] = [r >> 8, g >> 8, b >> 8]
        pos += count * 8
    pos += 18                                      # srcRect, dstRect, mode
    rows, _ = _rows(data, pos, row_bytes, h, pack_type, pixel_size)
    if direct and pixel_size == 32:
        if pack_type == 4:                         # planes per row: [A]RGB
            skip = w if cmp_count == 4 else 0
            raw = b"".join(bytes(v for i in range(w) for v in
                                 (r[skip + i], r[skip + w + i], r[skip + 2 * w + i])) for r in rows)
            return Image.frombytes("RGB", (w, h), raw)
        raw = b"".join(r[:w * 4] for r in rows)    # xRGB
        return Image.frombytes("RGBX", (w, h), raw, "raw", "XRGB").convert("RGB")
    if direct and pixel_size == 16:
        raw = b"".join(r[:w * 2] for r in rows)
        return _rgb555(raw, w, h)
    if not direct and pixel_size == 8 and palette:
        img = Image.frombytes("P", (w, h), b"".join(r[:w] for r in rows))
        img.putpalette(palette)
        return img.convert("RGB")
    return None


def _rgb555(raw: bytes, w: int, h: int) -> Image.Image:
    out = bytearray(w * h * 3)
    for i in range(w * h):
        v = (raw[2 * i] << 8) | raw[2 * i + 1]
        out[3 * i] = ((v >> 10) & 31) * 255 // 31
        out[3 * i + 1] = ((v >> 5) & 31) * 255 // 31
        out[3 * i + 2] = (v & 31) * 255 // 31
    return Image.frombytes("RGB", (w, h), bytes(out))


def _pict(data: bytes, start: int) -> Image.Image | None:
    """Walk a version 2 PICT from its size word to the first bitmap."""
    pos = start + 10
    if data[pos:pos + 4] != b"\x00\x11\x02\xff":
        return None
    pos += 4
    for _ in range(64):
        if pos % 2 != start % 2:
            pos += 1                               # opcodes are word aligned
        op = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        if op == 0x0C00:
            pos += 24
        elif op == 0x0001:                         # clip region
            pos += struct.unpack_from(">H", data, pos)[0]
        elif op in (0x001E, 0x0000):
            pass
        elif op in (0x0003, 0x0004, 0x0005, 0x0008, 0x000D, 0x0015, 0x0016):
            pos += 1 if op == 0x0004 else 2
        elif op in (0x0006, 0x0007, 0x000B, 0x000C, 0x000E, 0x000F):
            pos += 4
        elif op in (0x001A, 0x001B, 0x001D, 0x001F):
            pos += 6
        elif op == 0x00A0:
            pos += 2
        elif op == 0x00A1:
            pos += 4 + struct.unpack_from(">H", data, pos + 2)[0]
        elif op == 0x0098:
            return _bitmap(data, pos, False)
        elif op == 0x009A:
            return _bitmap(data, pos, True)
        else:
            return None
    return None


def read_rsr(path: str) -> Image.Image | None:
    try:
        with open(path, "rb") as f:
            data = f.read(4 * 1024 * 1024)
        if len(data) < 300:
            return None
        starts = []
        off = struct.unpack_from(">I", data, 0)[0]
        if 16 <= off < len(data) - 16:
            starts.append(off + 4)                 # resource data: length, then the PICT
        starts += [0x104, 0x200, 0]                # the usual place; a bare .pict; no header
        for s in starts:
            try:
                img = _pict(data, s)
            except (struct.error, IndexError, ValueError):
                img = None
            if img is not None:
                return img
    except OSError:
        pass
    return None
