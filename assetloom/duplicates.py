"""Find duplicate files across libraries.

Files are grouped by size first (free: sizes come from the scan), then by a
hash of the first and last 64 KB, then by a full SHA-1 for the survivors.
Only files that are byte-for-byte identical end up in a group.
"""
from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from dataclasses import dataclass, field

CHUNK = 64 * 1024
MIN_SIZE = 16 * 1024        # ignore tiny files (thumbnails, .dsf stubs)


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


def file_list_from_index(index) -> list[str]:
    paths = set()
    for r in index.search(limit=10 ** 8):
        for p in r.files:
            paths.add(p)
    return sorted(paths)


def find_duplicates(paths, min_size: int = MIN_SIZE, progress=None, cancelled=None) -> list[DupGroup]:
    by_size: dict[int, list[str]] = defaultdict(list)
    seen = set()
    for p in paths:
        rp = os.path.normcase(os.path.realpath(p))
        if rp in seen:
            continue
        seen.add(rp)
        try:
            s = os.path.getsize(p)
        except OSError:
            continue
        if s >= min_size:
            by_size[s].append(p)
    cands = {s: ps for s, ps in by_size.items() if len(ps) > 1}
    total = sum(len(v) for v in cands.values())
    done = 0
    groups: list[DupGroup] = []
    for size, ps in cands.items():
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


def suggest_keep(group: DupGroup) -> str:
    """Keep the copy with the shortest path that is not in a Downloads/temp folder."""
    def score(p):
        low = p.lower().replace("\\", "/")
        bad = any(w in low for w in ("/downloads/", "/temp/", "/tmp/", " copy", "(1)", "(2)"))
        return (bad, len(p), low)
    return min(group.paths, key=score)


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (n, unit)
        n /= 1024
