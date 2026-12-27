"""What the last scan saw in each folder of a library, so the next one can be quick.

A full scan opens every folder of the library. After a change in a few of them, the others don't
have to be opened again: a folder's own date changes when something in it is added, renamed or
removed, and the folder watcher names the files that were rewritten in place. ``Listing.walk``
gives the same (folder, files) pairs as ``scanner.walk``, opening only those folders. Everything
after it (products, "Made for" names, copies) still looks at the whole library, so a quick scan
and a full scan give the same result.
"""
from __future__ import annotations

import marshal
import os
import zlib

from . import scanner

VERSION = 1
CHUNK = 64             # folders a thread looks at in one go


def _support_dirs(root: str) -> list[str]:
    """Where DAZ keeps its product files. A scan reads them, but doesn't list them as content."""
    return [os.path.join(root, "Runtime", "Support"), os.path.join(root, "runtime", "support")]


def _mtime(d: str) -> float:
    try:
        return os.stat(d).st_mtime
    except OSError:
        return -1.0


class Listing:
    def __init__(self, root: str, include_dsf: bool = False):
        self.root = os.path.abspath(root)
        self.include_dsf = bool(include_dsf)
        self.dirs: dict[str, tuple] = {}      # folder -> (its date, names, sizes, dates, subfolders)
        self.support: list[float] = []
        self.opened = 0                       # folders the last walk had to open
        self.changed = 0                      # those that were really different
        self.fresh: list[tuple] = []          # their (folder, files), when there was a listing before

    # ---------------------------------------------------------------- file
    def save(self, path: str) -> None:
        data = zlib.compress(marshal.dumps(
            (VERSION, scanner.SCAN_REV, self.root, self.include_dsf, self.support, self.dirs)), 1)
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str, root: str, include_dsf: bool = False) -> "Listing | None":
        """The saved listing, or None when there is none for this folder and these settings."""
        try:
            with open(path, "rb") as fh:
                got = marshal.loads(zlib.decompress(fh.read()))
            version, rev, was_root, was_dsf, support, dirs = got
        except Exception:            # missing, cut off or from another version: scan everything
            return None
        out = cls(root, include_dsf)
        if (version, rev, was_root, was_dsf) != (VERSION, scanner.SCAN_REV, out.root, out.include_dsf):
            return None
        out.support, out.dirs = support, dirs
        return out

    # ---------------------------------------------------------------- walk
    def _visit(self, d: str, named: set[str]):
        date = _mtime(d)             # before opening it: a change while it is read shows next time
        old = self.dirs.get(d)
        if old is not None and old[0] == date and date > 0 and os.path.normcase(d) not in named:
            return d, old, False
        _d, files, stats, subdirs = scanner._list_dir(d, self.include_dsf)
        sizes, dates = [], []
        for n in files:
            s = stats.get(os.path.join(d, n)) or (None, None)
            sizes.append(s[0])
            dates.append(s[1])
        if not files and not subdirs:
            date = -1.0              # empty, or it could not be read: look again next time
        return d, (date, files, sizes, dates, subdirs), True

    def walk(self, named=(), progress=None, cancelled=None, stats_out: dict | None = None, workers: int = 4):
        """Yield (folder, [file names]) for the whole library. ``named``: folders to open whatever
        their date says."""
        from concurrent.futures import ThreadPoolExecutor
        top = os.path.normcase(self.root)
        named = {os.path.normcase(os.path.abspath(d)) for d in named}
        for d in list(named):        # and the way to it: a folder that was skipped may count now
            while d.startswith(top) and len(d) > len(top):
                d = os.path.dirname(d)
                named.add(d)
        support = [_mtime(d) for d in _support_dirs(self.root)]
        self.opened, self.fresh = 0, []
        self.changed = int(bool(self.dirs) and support != self.support)
        if any("%ssupport" % os.sep in d + os.sep and "%sruntime%s" % (os.sep, os.sep) in d for d in named):
            self.changed += 1        # a product file was rewritten
        seen: dict[str, tuple] = {}
        if self.dirs:                # which folders are DAZ libraries is found by the walk itself
            for d, (_t, _f, _s, _m, subs) in self.dirs.items():
                self._mark_library(d, subs)
        # many folders go to a thread at once: waiting on a job for each of the tens of thousands of folders
        # took far longer than looking at them, and left no time for the window
        todo, step = [self.root], CHUNK if self.dirs else 4      # opening a folder takes longer than its date
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while todo:
                some, todo = todo[:workers * step * 4], todo[workers * step * 4:]
                parts = [some[i:i + step] for i in range(0, len(some), step)]
                for part in pool.map(lambda ds: [self._visit(d, named) for d in ds], parts):
                    if cancelled and cancelled():
                        return
                    for d, entry, opened in part:
                        if opened:
                            self.opened += 1
                            old = self.dirs.get(d)
                            if old is None or not _same(old, entry):
                                self.changed += 1
                                if self.dirs:
                                    self.fresh.append((d, entry[1]))
                            if progress:
                                progress(d)
                        seen[d] = entry
                        _t, files, sizes, dates, subdirs = entry
                        if stats_out is not None:
                            at = os.path.join(d, "")
                            for n, size, date in zip(files, sizes, dates):
                                if size is not None:
                                    stats_out[at + n] = (size, date)
                        yield d, files
                        todo.extend(subdirs)
        self.changed += len(self.dirs.keys() - seen.keys())      # folders that are gone
        self.dirs, self.support = seen, support

    def _mark_library(self, d: str, subdirs) -> None:
        lows = {os.path.basename(x).lower() for x in subdirs}
        if "runtime" in lows and lows & {"people", "props", "environments"}:
            scanner.DAZ_LIBRARY_ROOTS.add(os.path.normcase(d))


def _same(a: tuple, b: tuple) -> bool:
    """The same files and subfolders, in whatever order the disk gave them."""
    return sorted(zip(a[1], a[2], a[3]), key=lambda x: x[0]) == sorted(zip(b[1], b[2], b[3]), key=lambda x: x[0]) \
        and sorted(a[4]) == sorted(b[4])
