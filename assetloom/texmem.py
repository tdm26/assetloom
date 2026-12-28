"""How much graphics memory the pictures of a DAZ item or scene take in a render. Pictures are opened up there:
a JPG of 5 MB with 8192 x 8192 pixels takes 200 MB. When they do not fit, DAZ Studio renders without the card."""
from __future__ import annotations

import functools
import os
import subprocess
import sys

from PIL import Image

from . import missing
from .classify import exr_size, hdr_size

PICTURES = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".tga", ".webp", ".exr", ".hdr")
_BYTES = {"1": 1, "L": 1, "P": 3, "LA": 2, "RGB": 3, "RGBA": 4, "CMYK": 3, "YCbCr": 3, "I;16": 2, "I;16B": 2, "I": 4, "F": 4}
PACKED = 4                           # DAZ Studio's texture compression makes a picture about this much smaller


@functools.lru_cache(maxsize=50000)
def _in_file(path: str, _mtime: float) -> tuple[int, int, int]:
    """(width, height, bytes when opened up), read from the head of the file."""
    if path.lower().endswith(".exr"):
        w, h = exr_size(path) or (0, 0)
        return w, h, w * h * 6
    if path.lower().endswith(".hdr"):
        w, h = hdr_size(path) or (0, 0)
        return w, h, w * h * 12
    try:
        with Image.open(path) as im:
            w, h = im.size
            deep = 2 if im.mode == "RGB" and getattr(im, "tag_v2", {}).get(258, (8,))[0] == 16 else 1
            return w, h, w * h * _BYTES.get(im.mode, 4) * deep
    except Exception:                # damaged, or a kind that Pillow does not know
        return 0, 0, 0


def of_files(rels, resolver, stopped=lambda: False) -> dict:
    """{'count', 'bytes', 'largest': (width, height, name)} for the pictures among these library paths, each once."""
    out, seen = {"count": 0, "bytes": 0, "largest": (0, 0, "")}, set()
    for rel in rels:
        if not rel.lower().endswith(PICTURES) or rel.lower() in seen or stopped():
            continue
        seen.add(rel.lower())
        for root in resolver.roots:
            p = os.path.join(root, *rel.split("/"))
            if not os.path.isfile(p):
                p = "" if os.path.normcase("A") == "a" else resolver.locate(root, rel)
            if p:
                break
        else:
            continue
        w, h, size = _in_file(p, os.path.getmtime(p))
        if size:
            out["count"] += 1
            out["bytes"] += size
            if w * h > out["largest"][0] * out["largest"][1]:
                out["largest"] = (w, h, os.path.basename(p))
    return out


def of_item(path: str, resolver) -> dict:
    return of_files(missing.references(path) if path.lower().endswith(".duf") else [], resolver)


def size_text(n: int) -> str:
    return "%.1f GB" % (n / 1024 ** 3) if n >= 1000 * 1024 ** 2 else "%d MB" % max(1, round(n / 1024 ** 2))


def text(got: dict) -> str:
    """'31 pictures, up to 8192 x 8192: 1.9 GB of graphics memory, or about 480 MB with compression'"""
    if not got["count"]:
        return ""
    w, h, _n = got["largest"]
    return "%s, %s%d x %d: %s of graphics memory, or about %s with compression" % (
        "1 picture" if got["count"] == 1 else "%d pictures" % got["count"], "" if got["count"] == 1 else "up to ",
        w, h, size_text(got["bytes"]), size_text(got["bytes"] // PACKED))


@functools.lru_cache(maxsize=1)
def card() -> tuple[str, int]:
    """(name, bytes) of the largest NVIDIA graphics card, or ("", 0). Asks its driver, which takes a moment."""
    flags = 0x08000000 if sys.platform.startswith("win") else 0        # no black window
    try:
        got = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15, creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return "", 0
    cards = [("", 0)]
    for line in got.splitlines():
        name, _c, mb = line.rpartition(",")
        if mb.strip().isdigit():
            cards.append((name.strip(), int(mb) * 1024 ** 2))
    return max(cards, key=lambda c: c[1])


HINT = ("The pictures (textures) of an item are opened up in the memory of your graphics card for a render, whatever the "
        "size of their files. When a whole scene does not fit, DAZ Studio renders without the card and is much slower.\n"
        "Compression: in DAZ Studio's Render Settings, under Optimization, pictures above a size you choose are packed.\n"
        "This is an estimate. The shapes of the items need memory too.")
