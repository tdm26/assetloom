"""Put files that are in the wrong folder of a content library where DAZ Studio looks for them.

A product unpacked one folder too deep leaves "<library>/Props/Runtime/Textures/..." instead of
"<library>/Runtime/Textures/...", and DAZ Studio reports its files as missing. The files are
copied to the right place: nothing is moved, replaced or deleted, and each copy is written down
so it can be taken back. Installed downloads are written down here too."""
from __future__ import annotations

import json
import os
import shutil
import time

from . import config
from .missing import loose_name


def journal_path() -> str:
    return os.path.join(config.HOME, "placed.json")


def library_of(rel: str, now_at: str, roots) -> tuple[str, str] | None:
    """(library, the folder in it that wrongly holds the file) for one misplaced file. Both are the same for a
    file that only has another name (missing.Resolver.similar)."""
    parts = rel.split("/")
    # saved as "R_Characters/Runtime/Textures/x", there as "Runtime/Textures/x": the library itself
    tail = os.path.normcase(os.path.normpath(now_at))
    for r in sorted(roots, key=len, reverse=True):
        r = os.path.normpath(r)
        for i in range(1, len(parts) - 1):
            if tail == os.path.normcase(os.path.join(r, *parts[i:])):
                return r, r
        at = os.path.relpath(tail, os.path.normcase(r)).replace("\\", "/").lower() if tail.startswith(os.path.normcase(r)) else ""
        if any(at.startswith(t) and rel.lower().startswith(t) for t in ("runtime/textures/", "data/")):
            return r, r                      # in the right place, but its folder has another name
    nested = os.path.normpath(now_at)
    same = True
    for part in reversed(parts):
        same = same and loose_name(os.path.basename(nested)) == loose_name(part)
        nested = os.path.dirname(nested)
    if not same:                             # only its name is the same, somewhere in the asset's own folder
        nested = os.path.dirname(os.path.normpath(now_at))
    n = os.path.normcase(nested)
    for r in sorted(roots, key=len, reverse=True):
        if (n.rstrip("\\/") + os.sep).startswith(os.path.normcase(os.path.normpath(r)).rstrip("\\/") + os.sep):
            return os.path.normpath(r), nested
    return None


def product_folder(rel: str) -> str:
    """The folder that holds the whole product a file belongs to, or '' when the path does not
    tell. A geometry file needs its neighbours (UV sets, morphs), which the item does not name."""
    parts = rel.split("/")
    low = [p.lower() for p in parts]
    if "morphs" in low[:-1]:
        i = low.index("morphs")          # data/.../Morphs/<vendor>/<product>/x.dsf
        return "/".join(parts[:i + 3]) if len(parts) > i + 3 else ""
    if low[0] == "data" and len(parts) >= 4:
        deep = 4 if low[1] == "daz 3d" and low[2].startswith("genesis") else 3
        return "/".join(parts[:deep]) if len(parts) > deep else ""
    if low[:2] == ["runtime", "textures"] and len(parts) >= 5:
        return "/".join(parts[:4])
    return ""


def plan(found: dict[str, str], roots) -> list[tuple[str, str]]:
    """(from, to) for every file to copy. ``found``: {library path: where the file is now}.
    Files that already exist at the right place are left alone."""
    out: dict[str, tuple[str, str]] = {}
    done = set()

    def add(src, dst):
        if not os.path.exists(dst):
            out.setdefault(os.path.normcase(dst), (src, dst))

    for rel, now_at in found.items():
        where = library_of(rel, now_at, roots)
        if not where or not os.path.isfile(now_at):
            continue
        lib, nested = where
        add(now_at, os.path.join(lib, *rel.split("/")))
        folder = product_folder(rel)
        at = os.path.relpath(now_at, nested).split(os.sep)
        if [loose_name(p) for p in at] != [loose_name(p) for p in rel.split("/")]:
            continue                             # found by its name alone: only this one file
        # the folder as it is spelled on the drive
        src_dir = os.path.join(nested, *os.path.relpath(now_at, nested).split(os.sep)[:folder.count("/") + 1]) \
            if folder else ""
        if not src_dir or src_dir in done:
            continue
        done.add(src_dir)
        for d, _dirs, names in os.walk(src_dir):
            for n in names:
                src = os.path.join(d, n)
                add(src, os.path.join(lib, *folder.split("/"), os.path.relpath(src, src_dir)))
    return list(out.values())


def total_size(pairs) -> int:
    n = 0
    for src, _dst in pairs:
        try:
            n += os.path.getsize(src)
        except OSError:
            pass
    return n


def _load() -> list:
    try:
        with open(journal_path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def _save(rows: list) -> None:
    os.makedirs(config.HOME, exist_ok=True)
    tmp = journal_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rows, fh)
    os.replace(tmp, journal_path())


def place(pairs, progress=None, stop=None) -> tuple[int, list[str]]:
    """Copy the files. Returns (how many were copied, errors)."""
    made, errors = [], []
    for i, (src, dst) in enumerate(pairs):
        if stop and stop():
            break
        part = dst + ".assetloom-part"
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                continue
            shutil.copy2(src, part)
            os.rename(part, dst)
            st = os.stat(dst)
            made.append([dst, st.st_size, st.st_mtime])
        except OSError as e:
            errors.append("%s: %s" % (os.path.basename(dst), e))
            try:
                os.remove(part)          # our own half-written copy
            except OSError:
                pass
            if len(errors) > 50:
                break
        if progress and i % 10 == 0:
            progress(i + 1, len(pairs))
    note(made, "files in the wrong folder")
    return len(made), errors


def note(made: list, what: str) -> None:
    """Write down copies that were made ([path, size, time]), so they can be taken back."""
    if made:
        _save(_load() + [{"at": time.time(), "what": what, "files": made}])


def last() -> dict | None:
    """The newest batch that can be taken back."""
    rows = _load()
    return rows[-1] if rows else None


def undo() -> tuple[int, int]:
    """Take back the newest batch: only copies that did not change since. (removed, kept)."""
    rows = _load()
    if not rows:
        return 0, 0
    gone = kept = 0
    for path, size, mtime in rows[-1]["files"]:
        try:
            st = os.stat(path)
            if st.st_size != size or abs(st.st_mtime - mtime) > 2:
                kept += 1
                continue
            os.remove(path)
            gone += 1
        except FileNotFoundError:
            pass
        except OSError:
            kept += 1
    _save(rows[:-1])
    return gone, kept
