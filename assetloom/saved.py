"""Looks through the downloads the user keeps, on a server for example, for the library's missing files.

What each zip, rar or 7z holds is written down once, in ``saved.sqlite``; later only new and changed ones are read.
Nothing in those folders is ever changed."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import applog, config, unpack, zipinstall
from .zipinstall import ARCHIVES

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs (id INTEGER PRIMARY KEY, path TEXT UNIQUE, size INTEGER, mtime REAL, known INTEGER);
CREATE TABLE IF NOT EXISTS files (low TEXT, pack INTEGER, PRIMARY KEY (low, pack)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS inner (pack INTEGER, name TEXT);
CREATE TABLE IF NOT EXISTS opened (pack INTEGER PRIMARY KEY);
CREATE INDEX IF NOT EXISTS ix_files_pack ON files(pack);
CREATE INDEX IF NOT EXISTS ix_inner_pack ON inner(pack);
"""
_ONE = threading.Lock()
LOOK_REV = 3              # raise it when look() finds more than before: it then looks at once, not the next day
READERS = 4               # at once: a server answers slowly, but answers several


def folders(settings: dict) -> list[str]:
    """Where the user keeps downloads: the folders they chose, else the one installed downloads are copied to."""
    return [f for f in settings.get("saved_dirs") or [settings.get("install_copy_to")] if f]


def open_db(path: str = "") -> sqlite3.Connection:
    conn = sqlite3.connect(path or os.path.join(config.HOME, "saved.sqlite"), timeout=30)
    conn.executescript(SCHEMA)
    return conn


def contents(path: str) -> tuple[list[str], list[str], bool]:
    """(library paths in lower case, archives inside it that could not be looked into, whether it could be read).
    Reads only the lists of names, so that it is quick over a network."""
    rels, inner = [], []

    def sort(infos):
        infos = [i for i in infos if not zipinstall._JUNK.search(i.filename)]
        pkg = zipinstall.Package(path)
        try:
            zipinstall._sort_files(infos, "", pkg)
        except zipinstall.InstallError:
            return []
        rels.extend(e.rel.lower() for e in pkg.entries)
        return [i for i in infos if i.filename.lower().endswith(ARCHIVES)]

    def look(z: zipfile.ZipFile, depth: int):
        for i in sort([i for i in z.infolist() if not i.is_dir()]):
            # a zip that is packed again would have to be read from start to end
            if i.filename.lower().endswith(".zip") and i.compress_type == zipfile.ZIP_STORED and depth < 5:
                try:
                    with z.open(i) as fh, zipfile.ZipFile(fh) as sub:
                        look(sub, depth + 1)
                    continue
                except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, ValueError):
                    pass
            inner.append(os.path.basename(i.filename.replace("\\", "/")))
    try:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                look(z, 1)
        else:
            got = unpack.listing(path)
            if got is None:
                return [], [], False
            inner += [os.path.basename(i.filename) for i in sort(
                [SimpleNamespace(filename=n, file_size=size, CRC=0) for n, size in got])]
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error, ValueError):
        return [], [], False
    return sorted(set(rels)), inner, True


def _walk(root: str, stopped) -> dict[str, tuple[int, float]]:
    out = {}
    for d, dirs, names in os.walk(root):
        if stopped():
            break
        dirs.sort()
        names = [n for n in names if n.lower().endswith(ARCHIVES)]
        split = {n for n in names if zipinstall._PART.match(n)}
        for n in names:
            if split and zipinstall._later_part(n, split):
                continue
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
                out[p] = (st.st_size, st.st_mtime)
            except OSError:
                pass
    return out


def scan(conn: sqlite3.Connection, roots, progress=lambda i, n: None, stopped=lambda: False) -> dict:
    """Bring the lists up to date. What was read stays when it is stopped, and it goes on there next time.
    Returns {'read', 'unread', 'away'}: ``away`` are the folders that can't be reached."""
    with _ONE:                                       # AssetLoom's own look and the window's one after the other
        return _scan(conn, roots, progress, stopped)


def _scan(conn, roots, progress, stopped) -> dict:
    away, now = [r for r in roots if not os.path.isdir(r)], {}
    here = [r for r in roots if r not in away]
    for r in here:
        now.update(_walk(r, stopped))
    if stopped():
        return {"read": 0, "unread": 0, "away": away}
    had = {p: (i, size, mtime) for i, p, size, mtime in conn.execute("SELECT id, path, size, mtime FROM packs")}
    kept = tuple(os.path.normcase(r.rstrip("\\/")) + os.sep for r in away)
    old = [had[p][0] for p in had if p not in now and not os.path.normcase(p).startswith(kept or ("\0",))]
    todo = [p for p, st in now.items() if p not in had or had[p][1:] != st]
    old += [had[p][0] for p in todo if p in had]
    with conn:
        for i in old:
            for table, col in (("files", "pack"), ("inner", "pack"), ("opened", "pack"), ("packs", "id")):
                conn.execute("DELETE FROM %s WHERE %s = ?" % (table, col), (i,))
    read = 0
    with ThreadPoolExecutor(READERS) as pool:
        for start in range(0, len(todo), READERS * 4):
            if stopped():
                break
            batch = todo[start:start + READERS * 4]
            with conn:
                for p, got in zip(batch, pool.map(lambda p: None if stopped() else contents(p), batch)):
                    if got is None:              # stopped: AssetLoom closes and should not wait for these
                        continue
                    rels, inner, ok = got
                    i = conn.execute("INSERT INTO packs (path, size, mtime, known) VALUES (?, ?, ?, ?)",
                                     (p, *now[p], int(ok))).lastrowid
                    conn.executemany("INSERT OR IGNORE INTO files VALUES (?, ?)", ((f, i) for f in rels))
                    conn.executemany("INSERT INTO inner VALUES (?, ?)", ((i, n) for n in inner))
                    read += 1
            progress(read, len(todo))
    bad = conn.execute("SELECT COUNT(*) FROM packs WHERE known = 0").fetchone()[0]
    applog.log("saved downloads: read %d of %d new ones, %d in the list, %d can't be read" % (read, len(todo), len(now), bad))
    return {"read": read, "unread": len(todo) - read, "away": away}


def due(settings: dict) -> list[str]:
    """The folders to look through now without being asked: once a day, and an hour after they could not be reached."""
    dirs, last = folders(settings), settings.get("saved_looked") or {}
    if not settings.get("saved_auto", True) or (
            last.get("dirs") == dirs and last.get("rev") == LOOK_REV and time.time() < last.get("next", 0)):
        return []
    return dirs


def look(dirs, wanted: set[str], stopped=lambda: False, products=lambda: []) -> dict:
    """scan(), and how many of the ``wanted`` files are in the saved downloads: {..., 'dirs', 'next', 'have'}.
    ``products``: names of the missing ones, most needed first; see open_likely()."""
    conn = open_db()
    try:
        got = scan(conn, dirs, stopped=stopped)
        if not stopped():
            open_likely(conn, products(), stopped)
        have = sum(k for _p, k, _s in with_files(conn, wanted))
    finally:
        conn.close()
    wait = 0 if stopped() or got["unread"] else 3600 if got["away"] else 86400
    return dict(got, dirs=dirs, rev=LOOK_REV, next=time.time() + wait, have=have)


def open_likely(conn: sqlite3.Connection, products: list[str], stopped=lambda: False) -> int:
    """Most downloads are a zip in a rar, and what is in that zip shows only when the rar is unpacked. That is too
    much for thousands of them, so only the ones whose name fits a missing product are, one after the other, in
    AssetLoom's own folder, and deleted again there. Each only once. Returns how many."""
    if conn.execute("PRAGMA user_version").fetchone()[0] < LOOK_REV:       # try those again that could not be opened
        with conn:
            conn.execute("DELETE FROM opened WHERE pack IN (SELECT pack FROM inner)")
            conn.execute("PRAGMA user_version = %d" % LOOK_REV)
    n, seen = 0, set()
    for path, _product, size in likely(conn, products):
        if stopped():
            break
        i, names = conn.execute("SELECT id FROM packs WHERE path = ?", (path,)).fetchone()[0], []
        names = sorted(x for (x,) in conn.execute("SELECT name FROM inner WHERE pack = ?", (i,)))
        if (size, *names) in seen or not os.path.isfile(path):
            continue                                 # "Shirt (2).rar" is "Shirt.rar" once more
        seen.add((size, *names))
        rels = _unpacked(path, stopped)
        if stopped() or (rels is None and not os.path.isfile(path)):      # the server went away
            break
        with conn:
            conn.execute("INSERT OR IGNORE INTO opened VALUES (?)", (i,))
            if rels is not None:
                conn.executemany("INSERT OR IGNORE INTO files VALUES (?, ?)", ((f, i) for f in rels))
                conn.execute("DELETE FROM inner WHERE pack = ?", (i,))
        n += 1
    if n:
        applog.log("saved downloads: unpacked %d to see what is in them" % n)
    return n


def likely(conn: sqlite3.Connection, products: list[str], each: int = 6) -> list[tuple[str, str, int]]:
    """with_names() without those opened before: per product the ones with the closest name, in order of need."""
    from . import gone
    done = {p for (p,) in conn.execute("SELECT p.path FROM packs p JOIN opened o ON o.pack = p.id")}
    by: dict[str, list] = {}
    for path, product, size in with_names(conn, products):
        more = gone._core(zipinstall.pretty_name(os.path.basename(path))) - gone._core(product)
        by.setdefault(product, []).append((len(more), size, path))
    out = []
    for product in dict.fromkeys(products):
        out += [(path, product, size) for _more, size, path in sorted(by.get(product, ()))[:each] if path not in done]
    return out


def _unpacked(path: str, stopped) -> list[str] | None:
    """The library paths in a download, and in the archives in it."""
    base = os.path.join(config.HOME, "unpack")
    temp = unpack.temp_dir()
    rels: set[str] = set()
    try:
        if shutil.disk_usage(base).free < 4 * os.path.getsize(path) + (5 << 30):
            return None
        todo = [(path, 1)]
        while todo:
            p, depth = todo.pop()
            dest = tempfile.mkdtemp(dir=temp)
            err = "" if stopped() else unpack.unpack(p, dest, [], stopped)
            if stopped():
                return None
            if err:
                applog.log("saved downloads: %s in %s: %s" % (os.path.basename(p), os.path.basename(path), err))
                if depth == 1:
                    return None
                continue                         # one that can't be opened, for example with a password: keep the rest
            for d, _dirs, names in os.walk(dest):
                for n in names:
                    if n.lower().endswith(ARCHIVES):
                        got, inner, ok = contents(os.path.join(d, n))
                        rels.update(got)
                        if inner and ok and depth < 4:
                            todo.append((os.path.join(d, n), depth + 1))
        return sorted(rels)
    except OSError as exc:
        applog.log("saved downloads: %s" % exc)
        return None
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def with_files(conn: sqlite3.Connection, wanted: set[str]) -> list[tuple[str, int, int]]:
    """(download, how many of the wanted files it adds, its size), most first. A file that several downloads have
    counts for one of them, so that nothing needs to be installed twice."""
    has: dict[int, set] = {}
    want = list(wanted)
    for k in range(0, len(want), 500):
        part = want[k:k + 500]
        for low, i in conn.execute("SELECT low, pack FROM files WHERE low IN (%s)" % ",".join("?" * len(part)), part):
            has.setdefault(i, set()).add(low)
    info = {i: (p, size) for i, p, size in conn.execute("SELECT id, path, size FROM packs")}
    out = []
    while has:
        # the same number: the smaller one, which is the product and not a bundle around it
        best = max(has, key=lambda i: (len(has[i]), -info[i][1]))
        got = has.pop(best)
        out.append((info[best][0], len(got), info[best][1]))
        has = {i: left for i, files in has.items() if (left := files - got)}
    return out


def where(files) -> dict[str, list[tuple[str, int]]]:
    """{file: [(download, its size)]} for the files that a download read earlier has. Nothing is read now."""
    if not os.path.isfile(os.path.join(config.HOME, "saved.sqlite")):
        return {}
    conn = open_db()
    try:
        out: dict[str, list] = {}
        want = list(files)
        for k in range(0, len(want), 500):
            part = want[k:k + 500]
            for low, path, size in conn.execute("SELECT f.low, p.path, p.size FROM files f JOIN packs p ON p.id = f.pack "
                                                "WHERE f.low IN (%s)" % ",".join("?" * len(part)), part):
                out.setdefault(low, []).append((path, size))
        return out
    except sqlite3.Error as exc:                    # being written, or damaged: the rest works without it
        applog.log("saved downloads: %s" % exc)
        return {}
    finally:
        conn.close()


def for_all(wanted: set[str]) -> list[str]:
    """The fewest saved downloads that together have all of these files that any of them has. Nothing is read now."""
    if not wanted or not os.path.isfile(os.path.join(config.HOME, "saved.sqlite")):
        return []
    conn = open_db()
    try:
        return [p for p, _n, _size in with_files(conn, wanted)]
    except sqlite3.Error as exc:
        applog.log("saved downloads: %s" % exc)
        return []
    finally:
        conn.close()


def best(files, at: dict) -> tuple[str, int]:
    """(the download with the most of these files, how many). The smaller of two that have the same."""
    tally: dict[tuple, int] = {}
    for f in files:
        for d in at.get(f, ()):
            tally[d] = tally.get(d, 0) + 1
    if not tally:
        return "", 0
    d = max(tally, key=lambda d: (tally[d], -d[1], d[0]))
    return d[0], tally[d]


def with_names(conn: sqlite3.Connection, products: list[str]) -> list[tuple[str, str, int]]:
    """(download, product, its size) for downloads that can't be looked into without unpacking them, by their name
    or the name of an archive inside: they may hold that product."""
    from . import gone
    names: dict[int, list] = {}
    for i, n in conn.execute("SELECT pack, name FROM inner"):
        names.setdefault(i, []).append(n)
    want = [(p, core) for p in dict.fromkeys(products) if len(core := gone._core(p)) > 1]
    out = []
    for i, path, size, known in conn.execute("SELECT id, path, size, known FROM packs").fetchall():
        if known and i not in names:
            continue
        cores = [gone._core(zipinstall.pretty_name(n)) for n in [os.path.basename(path)] + names.get(i, [])]
        hit = next((p for p, core in want if any(core <= c for c in cores)), None)
        if hit:
            out.append((path, hit, size))
    return sorted(out, key=lambda t: t[1].lower())
