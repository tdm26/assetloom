"""Find duplicate files across libraries.

Files are grouped by size first (free: sizes come from the scan), then by a
hash of the first and last 64 KB, then by a full SHA-1 for the survivors.
Only files that are byte-for-byte identical end up in a group.

DAZ Studio finds everything by its path, and products often bring the same picture or preset in several folders.
Removing one of those breaks an item, so in a DAZ library only the copies Windows makes count: "Shirt (2).duf"
beside the same "Shirt.duf".
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .classify import daz_library_root

CHUNK = 64 * 1024
MIN_SIZE = 16 * 1024        # ignore tiny files (thumbnails, .dsf stubs)
_COPY = re.compile(r"^(.+?)(?: \(\d+\)| - Copy(?: \(\d+\))?)((?:\.\w+){1,2})$", re.I)


@dataclass
class DupGroup:
    size: int
    paths: list[str] = field(default_factory=list)

    @property
    def wasted(self) -> int:
        return self.size * (len(self.paths) - 1)


def _partial(path: str, size: int) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            h = hashlib.sha1(fh.read(CHUNK))
            if size > 2 * CHUNK:
                fh.seek(-CHUNK, os.SEEK_END)
                h.update(fh.read(CHUNK))
        return h.digest()
    except OSError:
        return None


def _full(path: str) -> bytes | None:
    h = hashlib.sha1()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(block)
    except OSError:
        return None
    return h.digest()


def original_of(path: str) -> str | None:
    """"Shirt.duf" for the "Shirt (2).duf" or "Shirt - Copy.duf" that Windows makes of it."""
    m = _COPY.match(path)
    return m.group(1) + m.group(2) if m and not m.group(1).endswith(("/", "\\")) else None


def file_list_from_index(index) -> tuple[list[str], list[str]]:
    """(the files outside DAZ libraries, the copies Windows made inside them with their originals). A folder that is
    a copy of another library is a backup: its files are left out."""
    paths, daz, seen, of_dir = set(), set(), {}, {}
    for kind, files in index.conn.execute(
            "SELECT type, files FROM assets WHERE library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL)"):
        for p in json.loads(files):
            inside = kind in ("daz", "poser")
            if not inside:
                d = os.path.dirname(p)
                if d not in of_dir:
                    of_dir[d] = daz_library_root(p, seen) is not None
                inside = of_dir[d]
            if not inside:
                paths.add(p)
            elif (first := original_of(p)) and os.path.isfile(first):
                daz.update((p, first))
    return sorted(paths), sorted(daz)


def find_duplicates(paths, min_size: int = MIN_SIZE, progress=None, cancelled=None, beside=()) -> list[DupGroup]:
    """Groups of identical files. Those in ``beside`` only count as copies of their original in the same folder."""
    by_size: dict[tuple, list[str]] = defaultdict(list)
    seen = set()
    for p, place in [(p, "") for p in paths] + [(p, os.path.normcase(original_of(p) or p)) for p in beside]:
        if cancelled and cancelled():
            return []
        rp = os.path.normcase(os.path.realpath(p))
        if rp in seen:
            continue
        seen.add(rp)
        try:
            s = os.path.getsize(p)
        except OSError:
            continue
        if s >= (1 if place else min_size):
            by_size[s, place].append(p)
    cands = {s: ps for s, ps in by_size.items() if len(ps) > 1}
    total = sum(len(v) for v in cands.values())
    done = 0
    groups: list[DupGroup] = []
    for (size, _place), ps in cands.items():
        if cancelled and cancelled():
            break
        by_part: dict[bytes, list[str]] = defaultdict(list)
        for p in ps:
            k = _partial(p, size)
            done += 1
            if progress:
                progress(done, total)
            if k:
                by_part[k].append(p)
        for same in by_part.values():
            if len(same) < 2:
                continue
            if size <= 2 * CHUNK:
                groups.append(DupGroup(size, sorted(same)))
                continue
            by_full: dict[bytes, list[str]] = defaultdict(list)
            for p in same:
                k = _full(p)
                if k:
                    by_full[k].append(p)
            groups += [DupGroup(size, sorted(v)) for v in by_full.values() if len(v) > 1]
    groups.sort(key=lambda g: -g.wasted)
    return groups


def sure_copies(group: DupGroup) -> set[str]:
    """Those that Windows made beside their original. The others may belong to another model or material, which
    needs its own."""
    have = {os.path.normcase(p) for p in group.paths}
    return {p for p in group.paths if os.path.normcase(original_of(p) or "") in have}


def suggest_keep(group: DupGroup) -> str:
    """Keep the copy with the shortest path that is not in a Downloads/temp folder."""
    sure = sure_copies(group)

    def score(p):
        low = p.lower().replace("\\", "/")
        bad = any(w in low for w in ("/downloads/", "/temp/", "/tmp/", " copy", "(1)", "(2)"))
        return (p in sure, bad, len(p), low)
    return min(group.paths, key=score)


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (n, unit)
        n /= 1024
