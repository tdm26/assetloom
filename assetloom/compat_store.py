"""Persistent compatibility database (``~/.assetloom/compat.sqlite``).

Kept apart from the main library database so the background checker (a separate
process) never competes with the window for the library tables.

Tables
  files     one row per DAZ file that was read: its facts (see dazfile.py), keyed by
            path and invalidated by size + mtime, so unchanged files are never re-read.
  results   compatibility verdicts per (target figure, file), stamped with the rules and
            program versions they were made with, so updates trigger rechecks.
  verify    what DAZ Studio and Blender reported when they actually loaded a file
            (host = 'daz' or 'blender'), including failure messages.
  env       detected program versions and indexing progress.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    root TEXT NOT NULL,
    url TEXT NOT NULL,           -- /data/daz 3d/... relative to its content root, lower case
    size INTEGER, mtime REAL,
    kind TEXT NOT NULL,          -- morph | modifier | figure | material | pose | wearable | ...
    parent TEXT DEFAULT '',      -- morphs: canonical figure url they attach to
    facts TEXT NOT NULL,
    read_at REAL
);
CREATE INDEX IF NOT EXISTS files_kind ON files(kind);
CREATE INDEX IF NOT EXISTS files_parent ON files(parent);
CREATE INDEX IF NOT EXISTS files_url ON files(url);
CREATE TABLE IF NOT EXISTS results (
    target TEXT NOT NULL,        -- canonical figure url ("/data/.../genesis9.dsf#genesis9")
    path TEXT NOT NULL,
    status TEXT NOT NULL,        -- compatible | needs_dependency | partial | not_transferable | incompatible
    transfer TEXT NOT NULL,      -- full | partial | none
    grp TEXT, sub TEXT, label TEXT, kind TEXT,
    evidence TEXT,               -- file | daz | blender
    reasons TEXT, deps TEXT,
    extra TEXT,                  -- hidden dial, morph id, which of the target's meshes
    stamp TEXT, checked_at REAL,
    PRIMARY KEY (target, path)
);
CREATE TABLE IF NOT EXISTS verify (
    path TEXT NOT NULL, target TEXT NOT NULL, host TEXT NOT NULL,
    ok INTEGER NOT NULL, message TEXT, stamp TEXT, at REAL,
    PRIMARY KEY (path, target, host)
);
CREATE TABLE IF NOT EXISTS env (key TEXT PRIMARY KEY, value TEXT);
"""

DEFAULT_PATH = os.path.join(config.HOME, "compat.sqlite")


class CompatStore:
    def __init__(self, path: str | None = None):
        self.path = path or DEFAULT_PATH
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ------------------------------------------------------------ env
    def get_env(self, key: str, default=None):
        r = self.conn.execute("SELECT value FROM env WHERE key=?", (key,)).fetchone()
        if not r:
            return default
        try:
            return json.loads(r[0])
        except ValueError:
            return r[0]

    def set_env(self, key: str, value) -> None:
        self.conn.execute("INSERT OR REPLACE INTO env(key, value) VALUES (?, ?)", (key, json.dumps(value)))
        self.conn.commit()

    # ------------------------------------------------------------ files
    def known(self, root: str) -> dict[str, tuple[int, float]]:
        return {r[0]: (r[1], r[2]) for r in self.conn.execute(
            "SELECT path, size, mtime FROM files WHERE root=?", (root,))}

    def put_files(self, rows) -> None:
        """rows: (path, root, url, size, mtime, facts dict)"""
        now = time.time()
        self.conn.executemany(
            "INSERT OR REPLACE INTO files(path, root, url, size, mtime, kind, parent, facts, read_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [(p, root, url, size, mtime, f.get("kind", "other"), f.get("parent", "") or "",
              json.dumps(f, separators=(",", ":")), now) for p, root, url, size, mtime, f in rows])
        self.conn.commit()

    def drop_files(self, paths) -> None:
        paths = list(paths)
        for i in range(0, len(paths), 500):
            chunk = paths[i:i + 500]
            q = ",".join("?" * len(chunk))
            self.conn.execute("DELETE FROM files WHERE path IN (%s)" % q, chunk)
            self.conn.execute("DELETE FROM results WHERE path IN (%s)" % q, chunk)
        self.conn.commit()

    def file(self, path: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
        return self._file_row(r) if r else None

    def _file_row(self, r) -> dict:
        f = json.loads(r["facts"])
        f["path"], f["root"], f["url"] = r["path"], r["root"], r["url"]
        return f

    def files_by_kind(self, *kinds) -> list[dict]:
        q = ",".join("?" * len(kinds))
        return [self._file_row(r) for r in self.conn.execute(
            "SELECT * FROM files WHERE kind IN (%s)" % q, kinds)]

    def files_by_url(self, url: str) -> list[dict]:
        return [self._file_row(r) for r in self.conn.execute("SELECT * FROM files WHERE url=?", (url,))]

    def morphs_for(self, parents) -> list[dict]:
        parents = list(parents)
        if not parents:
            return []
        q = ",".join("?" * len(parents))
        return [self._file_row(r) for r in self.conn.execute(
            "SELECT * FROM files WHERE kind IN ('morph','modifier') AND parent IN (%s)" % q, parents)]

    def urls(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT url FROM files")}

    def count(self, kind: str | None = None) -> int:
        if kind:
            return self.conn.execute("SELECT COUNT(*) FROM files WHERE kind=?", (kind,)).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]

    # ------------------------------------------------------------ results
    def put_results(self, target: str, results, stamp: str) -> None:
        now = time.time()
        self.conn.execute("DELETE FROM results WHERE target=?", (target,))
        self.conn.executemany(
            "INSERT OR REPLACE INTO results(target, path, status, transfer, grp, sub, label, kind, evidence, "
            "reasons, deps, extra, stamp, checked_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(target, r["path"], r["status"], r["transfer"], r["group"], r["sub"], r["label"], r["kind"],
              r["evidence"], json.dumps(r["reasons"]), json.dumps(r["deps"]),
              json.dumps({k: r[k] for k in ("hidden", "id", "target") if k in r}), stamp, now) for r in results])
        self.conn.commit()

    def results(self, target: str, stamp: str | None = None) -> list[dict] | None:
        rows = self.conn.execute("SELECT * FROM results WHERE target=?", (target,)).fetchall()
        if not rows or (stamp and any(r["stamp"] != stamp for r in rows[:1])):
            return None
        out = []
        for r in rows:
            out.append({"path": r["path"], "status": r["status"], "transfer": r["transfer"], "group": r["grp"],
                        "sub": r["sub"], "label": r["label"], "kind": r["kind"], "evidence": r["evidence"],
                        "reasons": json.loads(r["reasons"] or "[]"), "deps": json.loads(r["deps"] or "[]"),
                        **json.loads(r["extra"] or "{}")})
        return out

    def checked_at(self, target: str) -> float | None:
        r = self.conn.execute("SELECT MAX(checked_at) FROM results WHERE target=?", (target,)).fetchone()
        return r[0] if r else None

    # ------------------------------------------------------------ verification by DAZ / Blender
    def put_verify(self, host: str, target: str, items, stamp: str) -> None:
        """items: (path, ok, message)"""
        now = time.time()
        self.conn.executemany(
            "INSERT OR REPLACE INTO verify(path, target, host, ok, message, stamp, at) VALUES (?,?,?,?,?,?,?)",
            [(p, target, host, 1 if ok else 0, msg or "", stamp, now) for p, ok, msg in items])
        self.conn.commit()

    def verifications(self, target: str) -> dict[str, dict[str, dict]]:
        """path -> host -> {ok, message, stamp, at}"""
        out: dict[str, dict[str, dict]] = {}
        for r in self.conn.execute("SELECT * FROM verify WHERE target=?", (target,)):
            out.setdefault(r["path"], {})[r["host"]] = {"ok": bool(r["ok"]), "message": r["message"],
                                                        "stamp": r["stamp"], "at": r["at"]}
        return out

    def failures(self, limit: int = 200) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM verify WHERE ok=0 ORDER BY at DESC LIMIT ?", (limit,)).fetchall()
