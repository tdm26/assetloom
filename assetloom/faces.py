"""How many faces a DAZ item has. A hair can have more than the whole figure, and that is what makes posing slow
in Blender. Counted from the item's geometry files, before subdivision."""
from __future__ import annotations

import os
import re
import zlib
from urllib.parse import unquote

from . import dazfile

HEAVY = 250_000                      # a Genesis 9 figure has 25,000
_LIST = re.compile(rb'"polylist"\s*:\s*\{\s*"count"\s*:\s*(\d+)')
_OVERLAP = 200                       # a match can lie across two blocks
_counted: dict[tuple, int] = {}


def _blocks(path: str):
    with open(path, "rb") as f:
        packed = f.read(2) == b"\x1f\x8b"
        f.seek(0)
        d = zlib.decompressobj(31) if packed else None
        while data := f.read(1 << 18):
            while data:
                yield d.decompress(data, 1 << 20) if d else data
                data = d.unconsumed_tail if d else b""


def in_file(path: str) -> int:
    """The faces of all meshes in one .dsf or .duf. Read in blocks: a hair can be hundreds of MB."""
    st = os.stat(path)
    key = (path, st.st_mtime, st.st_size)
    if key not in _counted:
        total, rest = 0, b""
        for block in _blocks(path):
            text, end = rest + block, 0
            for m in _LIST.finditer(text):
                if m.end() == len(text):         # the number may go on in the next block
                    break
                total, end = total + int(m[1]), m.end()
            rest = text[max(end, len(text) - _OVERLAP):]
        for m in _LIST.finditer(rest):
            total += int(m[1])
        _counted[key] = total
    return _counted[key]


def of_item(path: str, roots) -> int:
    """The faces of everything a .duf loads; 0 when it loads no mesh, or one can't be found."""
    if not path.lower().endswith(".duf") or os.path.getsize(path) > 60_000_000:
        return 0
    scene = (dazfile.load_json(path) or {}).get("scene") or {}
    urls = [g.get("url") or "" for n in scene.get("nodes") or [] for g in n.get("geometries") or []]
    total = 0
    for url in urls:
        rel = unquote(url.split("#")[0]).strip("/")
        if not rel:                              # the mesh is in the file itself
            return in_file(path)
        here = next((p for p in (os.path.join(r, *rel.split("/")) for r in roots) if os.path.isfile(p)), "")
        if not here:
            return 0
        total += in_file(here)
    return total


def text(count: int) -> str:
    if not count:
        return ""
    shown = "{:,}".format(count if count < 10_000 else round(count, -3))
    return ("about %s faces" % shown if count >= 10_000 else "%s faces" % shown) + (
        ", heavy for Blender" if count >= HEAVY else "")
