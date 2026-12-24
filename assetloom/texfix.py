"""Find and fix missing texture paths.

* DAZ ``.duf`` (plain or gzipped JSON): ``image_library[].map[].url`` and any
  ``"url"``/``"image_file"`` strings ending in an image extension. URLs are
  relative to a DAZ library root, e.g. ``/Runtime/Textures/Vendor/x.jpg``.
* Wavefront ``.mtl``: ``map_* <file>`` lines.
* Blender ``.blend``: handled by the Blender add-on (``bpy.ops.file.find_missing_files``),
  started from the app in background mode.

A missing file is relinked when a file with the same name is found in the
search folders (all libraries by default). The original is always kept as
``<file>.bak`` before writing.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import urllib.parse
from dataclasses import dataclass

from .classify import gunzip

IMG_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".tga", ".bmp", ".exr", ".hdr", ".webp")


@dataclass
class Ref:
    file: str          # the .duf / .mtl that points at the texture
    ref: str           # the path as written
    resolved: str | None
    found: str | None = None   # replacement found by search

    @property
    def missing(self) -> bool:
        return self.resolved is None


def _read_duf(path: str) -> tuple[str, bool]:
    with open(path, "rb") as fh:
        raw = fh.read()
    gz = raw[:2] == b"\x1f\x8b"
    if gz:
        raw = gunzip(raw)
    return raw.decode("utf-8", errors="replace"), gz


def _write_duf(path: str, text: str, gz: bool) -> None:
    data = text.encode("utf-8")
    if gz:
        data = gzip.compress(data)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def duf_texture_refs(text: str) -> list[str]:
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    out: list[str] = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and k in ("url", "image_file", "file") and \
                        urllib.parse.unquote(v).lower().endswith(IMG_EXTS):
                    out.append(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    if data is not None:
        walk(data)
    else:
        out = re.findall(r'"(?:url|image_file)"\s*:\s*"([^"]+\.(?:jpe?g|png|tiff?|tga|bmp|exr|hdr|webp))"',
                         text, re.I)
    seen, uniq = set(), []
    for r in out:
        if r not in seen:
            seen.add(r)
            uniq.append(r)
    return uniq


def resolve_daz(ref: str, roots: list[str], here: str) -> str | None:
    p = urllib.parse.unquote(ref)
    if os.path.isabs(p) and os.path.isfile(p) and not p.startswith("/Runtime") and not p.startswith("/runtime"):
        return p
    rel = p.lstrip("/\\")
    for r in roots:
        cand = os.path.join(r, rel)
        if os.path.isfile(cand):
            return cand
    cand = os.path.join(os.path.dirname(here), rel)
    return cand if os.path.isfile(cand) else None


def mtl_texture_refs(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^(map_\w+|bump|disp|decal|refl|norm)\s", s, re.I):
            parts = s.split()
            # skip options like -bm 1.0 -s 1 1 1
            toks, i = parts[1:], 0
            while i < len(toks) and toks[i].startswith("-"):
                i += 1
                while i < len(toks) and re.fullmatch(r"-?\d+(\.\d+)?", toks[i]):
                    i += 1
            name = " ".join(toks[i:])
            if name:
                out.append(name)
    return out


class FileFinder:
    """Index of file names under the search folders (built once)."""

    def __init__(self, folders: list[str]):
        self.names: dict[str, list[str]] = {}
        for f in folders:
            for d, _, files in os.walk(f):
                for n in files:
                    if n.lower().endswith(IMG_EXTS):
                        self.names.setdefault(n.lower(), []).append(os.path.join(d, n))

    def find(self, ref: str, near: str = "") -> str | None:
        name = os.path.basename(urllib.parse.unquote(ref).replace("\\", "/")).lower()
        hits = self.names.get(name) or []
        if not hits:
            return None
        if near:      # prefer the copy closest to the file that uses it
            near = os.path.dirname(near)
            hits = sorted(hits, key=lambda h: -len(os.path.commonpath([h, near])) if
                          os.path.splitdrive(h)[0] == os.path.splitdrive(near)[0] else 0)
        return hits[0]


def scan_files(files: list[str], daz_roots: list[str], finder: FileFinder | None = None,
               progress=None) -> list[Ref]:
    refs: list[Ref] = []
    for i, f in enumerate(files):
        if progress:
            progress(i + 1, len(files))
        low = f.lower()
        try:
            if low.endswith(".duf"):
                text, _ = _read_duf(f)
                for r in duf_texture_refs(text):
                    refs.append(Ref(f, r, resolve_daz(r, daz_roots, f)))
            elif low.endswith(".mtl"):
                with open(f, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                for r in mtl_texture_refs(text):
                    p = r if os.path.isabs(r) else os.path.join(os.path.dirname(f), r)
                    refs.append(Ref(f, r, p if os.path.isfile(p) else None))
        except OSError:
            continue
    if finder:
        for r in refs:
            if r.missing:
                r.found = finder.find(r.ref, r.file)
    return refs


def _daz_url_for(path: str, roots: list[str]) -> str:
    """Write a DAZ-style /Runtime/... URL when the file is inside a library root."""
    np = os.path.normcase(os.path.abspath(path))
    for r in roots:
        nr = os.path.normcase(os.path.abspath(r)).rstrip("\\/") + os.sep
        if np.startswith(nr):
            rel = os.path.abspath(path)[len(nr):].replace("\\", "/")
            return "/" + urllib.parse.quote(rel, safe="/")
    return os.path.abspath(path).replace("\\", "/")


def apply_fixes(refs: list[Ref], daz_roots: list[str]) -> dict[str, int]:
    """Rewrite each file once with all its found replacements. Returns {file: count}."""
    by_file: dict[str, list[Ref]] = {}
    for r in refs:
        if r.missing and r.found:
            by_file.setdefault(r.file, []).append(r)
    done: dict[str, int] = {}
    for f, items in by_file.items():
        bak = f + ".bak"
        if not os.path.exists(bak):
            shutil.copy2(f, bak)
        if f.lower().endswith(".duf"):
            text, gz = _read_duf(f)
            for r in items:
                new = _daz_url_for(r.found, daz_roots)
                text = text.replace('"%s"' % r.ref, json.dumps(new))
            _write_duf(f, text, gz)
        else:
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            for r in items:
                try:
                    new = os.path.relpath(r.found, os.path.dirname(f))
                except ValueError:
                    new = r.found
                text = text.replace(r.ref, new.replace("\\", "/"))
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(text)
        done[f] = len(items)
    return done
