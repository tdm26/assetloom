"""Puts a damaged library list (library.sqlite) right.

A power cut, a full or failing drive or bad memory can damage the file. SQLite then answers "database disk image is
malformed" or "file is not a database", and without help the app would not even open. Here everything that can still be
read goes into a new list; the damaged one is kept beside it. A scan finds the items that were lost again, and tags,
stars and collections that were lost come from the newest backup."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import urllib.request

_SIGNS = ("disk image is malformed", "file is not a database", "malformed database schema", "fts5: corrupt")
_YOURS = ("libraries", "user_data", "collections", "collection_items", "saved_searches", "hidden_dirs")   # no scan brings these back
_SKIP = ("count_cache",)        # worked out again
KEEP = 14 * 86400               # seconds that the damaged list is kept
STATE = "list_mended"           # sync_state: what is still to do in the window
EMPTY = 200 << 20               # a list with more unused room than this, and more than a fifth of it, is packed


def is_damage(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.DatabaseError) and any(s in str(exc) for s in _SIGNS)


def _mark(path: str) -> str:
    return path + ".check"


def note(path: str, exc: BaseException) -> None:
    """The running app met damage: the next start looks at the whole file."""
    if not is_damage(exc) or not path or os.path.exists(_mark(path)):
        return
    try:
        with open(_mark(path), "w", encoding="utf-8") as f:
            f.write(str(exc))
    except OSError:
        return
    from . import applog
    applog.log("the library list is damaged (%s); the next start repairs it" % exc)


def damage(path: str) -> str:
    """What is wrong with the list, "" when nothing is. Quick, unless damage was met before: then all of it is read."""
    from .db import Index
    if not os.path.isfile(path):
        return ""
    index = None
    try:
        index = Index(path)
        index.libraries()
        index.conn.execute("SELECT id FROM assets LIMIT 1").fetchone()
        index.conn.execute("SELECT COUNT(*) FROM user_data").fetchone()
        if os.path.exists(_mark(path)):
            said = index.conn.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if said != "ok":
                return said
            index.conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('integrity-check')")
            index.conn.rollback()
            os.remove(_mark(path))
    except sqlite3.DatabaseError as exc:
        if is_damage(exc):
            return str(exc)
        raise
    finally:
        if index is not None:
            index.conn.close()
    return ""


def _rows(old, table: str, keyed: bool):
    """Every row that can be read, as (row number, row...). None stands for a place that can't be read."""
    if not keyed:
        try:
            for r in old.execute('SELECT 0, * FROM "%s"' % table):
                yield r
        except sqlite3.DatabaseError:
            yield None
        return
    last, sql = -1, 'SELECT rowid, * FROM "%s" WHERE rowid ' % table
    while True:
        try:
            for r in old.execute(sql + "> ? ORDER BY rowid", (last,)):
                last = r[0]
                yield r
            return
        except sqlite3.DatabaseError:
            yield None
        # what follows the damaged page: further and further on, then what lies between
        jump, found, row = 1, None, None
        while found is None and jump < 1 << 40:
            try:
                found = old.execute('SELECT MIN(rowid) FROM (SELECT rowid FROM "%s" WHERE rowid >= ? ORDER BY rowid LIMIT 1)' % table,
                                    (last + jump,)).fetchone()[0]
                if found is None:
                    break
                row = old.execute(sql + "= ?", (found,)).fetchone()
            except sqlite3.DatabaseError:
                found, jump = None, jump * 2
        until = found if found is not None else last + min(jump, 4096)
        for n in range(last + 1, min(until, last + 4096)):
            try:
                r = old.execute(sql + "= ?", (n,)).fetchone()
            except sqlite3.DatabaseError:
                continue
            if r is not None:
                yield r
        if found is None:
            return
        yield row
        last = found                    # looking for what follows the one before it would meet the damaged page again


def _copy(old, new, table: str, tell) -> tuple[int, bool]:
    """(rows brought over, was something lost)"""
    have = [r[1] for r in new.execute('PRAGMA table_info("%s")' % table)]
    try:
        keyed, cols = True, [d[0] for d in old.execute('SELECT rowid, * FROM "%s" LIMIT 0' % table).description][1:]
    except sqlite3.DatabaseError as exc:
        if is_damage(exc):
            return 0, True
        keyed, cols = False, [d[0] for d in old.execute('SELECT * FROM "%s" LIMIT 0' % table).description]
    use = [i for i, c in enumerate(cols) if c in have]
    if not use:
        return 0, False
    sql = 'INSERT OR IGNORE INTO "%s" (%s) VALUES (%s)' % (
        table, ", ".join('"%s"' % cols[i] for i in use), ", ".join("?" * len(use)))
    n, lost, part = 0, False, []

    def put():
        nonlocal n, lost
        try:
            with new:
                new.executemany(sql, part)
            n += len(part)
        except sqlite3.Error:           # one with nonsense in it: the others are fine
            for r in part:
                try:
                    with new:
                        new.execute(sql, r)
                    n += 1
                except sqlite3.Error:
                    lost = True
        part.clear()

    for r in _rows(old, table, keyed):
        if r is None:
            lost = True
            continue
        part.append([r[i + 1] for i in use])
        if len(part) >= 2000:
            put()
            tell(table, n)
    put()
    return n, lost


def _drop(path: str) -> None:
    for end in ("", "-wal", "-shm", "-journal"):
        if os.path.exists(path + end):
            os.remove(path + end)


def repair(path: str, tell=lambda table, n: None) -> dict:
    """Make a new list from what can be read. {"items", "lost": tables with gaps, "aside": the damaged file}.
    Raises OSError when there is no room or another program holds the file; then nothing was changed."""
    from . import applog, backup
    from .db import _WORDS_AGAIN, Index
    size = sum(os.path.getsize(path + e) for e in ("", "-wal") if os.path.exists(path + e))
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    if free < size * 1.2:
        raise OSError("%d MB free space is needed on that drive, and %d MB are free." % (size * 1.2 / 1e6 + 1, free / 1e6))
    fresh, lost, done = path + ".new", [], {}
    _drop(fresh)
    index = Index(fresh)
    try:
        new = index.conn
        new.execute("PRAGMA foreign_keys=OFF")
        old = sqlite3.connect(path)
        old.text_factory = lambda b: b.decode("utf-8", "replace")
        try:
            try:
                made = old.execute("SELECT name, type, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
            except sqlite3.DatabaseError as exc:
                if not is_damage(exc):
                    raise
                made, lost = [], list(_YOURS) + ["assets"]
            tables = [m for m in made if m[1] == "table" and not m[0].startswith(("sqlite_", "assets_fts")) and m[0] not in _SKIP
                      and "VIRTUAL" not in m[3][:20].upper()]
            # what can't be had again first
            for name, _type, _tbl, sql in sorted(tables, key=lambda m: _YOURS.index(m[0]) if m[0] in _YOURS else 99):
                if new.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone() is None:
                    new.execute(sql)
                done[name], gap = _copy(old, new, name, tell)
                if gap:
                    lost.append(name)
            kept = {m[2] for m in tables}
            for name, _type, tbl, sql in (m for m in made if m[1] == "index"):
                if tbl in kept and new.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone() is None:
                    try:
                        new.execute(sql)
                    except sqlite3.Error:
                        pass                    # made again when it is needed
        finally:
            old.close()
        if "libraries" in lost:
            _libraries_again(index, backup)
        with new:
            new.execute("DELETE FROM assets WHERE library_id NOT IN (SELECT id FROM libraries)")
            new.execute("DELETE FROM collection_items WHERE collection_id NOT IN (SELECT id FROM collections)")
            tell("search words", done.get("assets", 0))
            new.execute("DELETE FROM assets_fts")
            new.execute(_WORDS_AGAIN)
        out = {"items": new.execute("SELECT COUNT(*) FROM assets").fetchone()[0], "lost": lost}
        newest = next(iter(backup.files()), "")
        index.set_state(STATE, json.dumps({"backup": newest if any(t in _YOURS for t in lost) else ""}))
        new.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    except BaseException:
        index.conn.close()
        _drop(fresh)
        raise
    index.conn.close()
    aside = "%s.damaged" % path
    _drop(aside)                    # from an earlier time
    for n in range(20):
        try:
            os.replace(path, aside)
            break
        except PermissionError:     # Windows: somebody has it open, maybe only for a moment (a virus scanner)
            if n == 19:
                _drop(fresh)
                raise
            time.sleep(.25)
    os.utime(aside)
    for end in ("-wal", "-shm"):
        if os.path.exists(path + end):
            os.replace(path + end, aside + end)
    os.replace(fresh, path)
    if os.path.exists(_mark(path)):
        os.remove(_mark(path))
    out["aside"] = aside
    applog.log("library list repaired: %d items kept, gaps in: %s; the damaged one is %s"
               % (out["items"], ", ".join(lost) or "none", os.path.basename(aside)))
    return out


def _libraries_again(index, backup) -> None:
    """The folders of the library, as the newest backup knows them."""
    for f in backup.files():
        try:
            libs = backup.read(f).get("libraries")
        except ValueError:
            continue
        if libs:
            for r in libs:
                index.add_library(r["path"], r.get("name"), r.get("kind") or "general")
            return


def finish(index) -> dict | None:
    """After the scan that follows a repair: tags, stars and collections that were lost come from the backup."""
    from . import applog, backup
    try:
        todo = json.loads(index.get_state(STATE) or "{}")
    except ValueError:
        todo = {}
    index.set_state(STATE, "")
    if not todo.get("backup"):
        return None
    try:
        got = backup.restore(index, backup.read(todo["backup"]))
    except ValueError as exc:
        applog.log("after the repair: %s" % exc)
        return None
    applog.log("after the repair, from %s: %d items with tags or stars, %d collections"
               % (os.path.basename(todo["backup"]), got["assets"], got["collections"]))
    return got


def unused(path: str) -> tuple[int, int]:
    """(bytes that nothing uses any more, bytes in use) in the list. What was deleted leaves room that SQLite only
    fills again: after big scans a third of the file was empty."""
    conn = sqlite3.connect("file:%s?mode=ro" % urllib.request.pathname2url(os.path.abspath(path)), uri=True, timeout=1)
    try:
        pages, empty, size = (conn.execute("PRAGMA " + p).fetchone()[0] for p in ("page_count", "freelist_count", "page_size"))
    finally:
        conn.close()
    return empty * size, (pages - empty) * size


def worth_packing(path: str) -> bool:
    if not os.path.exists(path):
        return False
    empty, used = unused(path)
    if empty < EMPTY or empty * 5 < empty + used:
        return False
    # the new copy is written to the temp folder first, then beside the list
    return all(shutil.disk_usage(d).free > 2.5 * used + (2 << 30)
               for d in (os.path.dirname(os.path.abspath(path)), tempfile.gettempdir()))


def pack(path: str) -> int:
    """Give the unused room back to the drive. All or nothing: when it is cut off, the list is as it was. Returns the
    bytes that came free."""
    before = os.path.getsize(path)
    conn = sqlite3.connect(path, timeout=2, isolation_level=None)
    try:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        conn.close()
    return before - os.path.getsize(path)


def at_start(app, path: str) -> bool:
    """Before the window opens: look at the list, and repair it when it is damaged. False: the app can't go on."""
    from . import applog
    from PySide6.QtCore import QEventLoop, Qt, QThread
    from PySide6.QtWidgets import QLabel, QMessageBox

    class Job(QThread):
        out, error, says = None, "", ""

        def __init__(self, what):
            super().__init__()
            self.what = what

        def run(self):
            try:
                self.out = self.what(self)
            except Exception as exc:
                self.error = str(exc) or repr(exc)

    def wait(what, text):
        label = QLabel(text)
        label.setWindowTitle("AssetLoom")
        label.setMargin(28)
        label.setAlignment(Qt.AlignCenter)
        label.setWindowFlag(Qt.WindowCloseButtonHint, False)
        label.show()
        job, loop = Job(what), QEventLoop()
        job.finished.connect(loop.quit)
        timer = label.startTimer(300)
        label.timerEvent = lambda _e: label.setText(text + ("<br><br>" + job.says if job.says else ""))
        job.start()
        loop.exec()
        label.killTimer(timer)
        job.wait()
        label.close()
        return job

    if os.path.exists(_mark(path)):
        job = wait(lambda _job: damage(path), "<b>Checking your library list</b><br>This can take a minute.")
        wrong = job.out or job.error
    else:
        try:
            wrong = damage(path)
        except sqlite3.Error as exc:            # busy or no access: the window says what it always said
            applog.log("library list not checked: %s" % exc)
            return True
    if not wrong:
        try:
            if time.time() - os.path.getmtime(path + ".damaged") > KEEP:
                _drop(path + ".damaged")
        except OSError:
            pass
        try:
            if worth_packing(path):
                t0 = time.time()
                job = wait(lambda _job: pack(path), "<b>Making your library list smaller</b><br>This takes less than a minute, "
                                                    "and is needed only now and then.")
                applog.log("library list not made smaller: %s" % job.error if job.error else
                           "library list made %d MB smaller in %.0fs" % (job.out >> 20, time.time() - t0))
        except (OSError, sqlite3.Error) as exc:         # another program uses it, no room: next time
            applog.log("library list not made smaller: %s" % exc)
        return True
    applog.log("the library list is damaged: %s" % wrong.splitlines()[0])

    def work(job):
        def tell(table, n):
            job.says = "%s: %s" % ({"assets": "items"}.get(table, table.replace("_", " ")), format(n, ","))
        return repair(path, tell)
    job = wait(work, "<b>Repairing your library list</b><br>It was damaged. Your asset files are fine. This can take a few minutes.")
    if job.error:
        applog.log("library list not repaired: %s" % job.error)
        QMessageBox.critical(None, "AssetLoom", "The library list is damaged and could not be repaired:\n\n%s\n\nYour asset "
                             "files are not affected. Close other AssetLoom windows and start it again.\n\n%s" % (job.error, path))
        return False
    return True
