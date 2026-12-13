"""SQLite index of libraries and assets, with FTS5 search."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from typing import Iterable

from .scanner import Asset

SCHEMA = """
CREATE TABLE IF NOT EXISTS libraries (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT,
    kind TEXT DEFAULT 'general',       -- general | daz
    last_scan REAL
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    library_id INTEGER REFERENCES libraries(id) ON DELETE CASCADE,
    type TEXT, subtype TEXT, name TEXT, dir TEXT, primary_path TEXT,
    files TEXT, maps TEXT, formats TEXT, exts TEXT, preview TEXT,
    resolution TEXT, size INTEGER, mtime REAL, meta TEXT,
    added REAL
);
CREATE INDEX IF NOT EXISTS ix_assets_type ON assets(type);
CREATE INDEX IF NOT EXISTS ix_assets_lib ON assets(library_id);
CREATE TABLE IF NOT EXISTS user_data (       -- survives rescans
    asset_id TEXT PRIMARY KEY,
    favorite INTEGER DEFAULT 0,
    tags TEXT DEFAULT '',
    last_used REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    id UNINDEXED, name, subtype, dir, tags, tokenize='unicode61 remove_diacritics 2'
);
"""


@dataclass
class Row:
    id: str
    library_id: int
    type: str
    subtype: str
    name: str
    dir: str
    primary_path: str
    files: list
    maps: dict
    formats: list
    exts: list
    preview: str | None
    resolution: str
    size: int
    mtime: float
    meta: dict
    favorite: bool
    tags: str


class Index:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------ libraries
    def add_library(self, path: str, name: str | None = None, kind: str = "general") -> int:
        path = os.path.abspath(path)
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO libraries(path, name, kind) VALUES (?,?,?)",
            (path, name or os.path.basename(path.rstrip("\\/")) or path, kind))
        self.conn.commit()
        if cur.lastrowid and cur.rowcount:
            return cur.lastrowid
        return self.conn.execute("SELECT id FROM libraries WHERE path=?", (path,)).fetchone()[0]

    def remove_library(self, lib_id: int) -> None:
        ids = [r[0] for r in self.conn.execute("SELECT id FROM assets WHERE library_id=?", (lib_id,))]
        self.conn.executemany("DELETE FROM assets_fts WHERE id=?", [(i,) for i in ids])
        self.conn.execute("DELETE FROM assets WHERE library_id=?", (lib_id,))
        self.conn.execute("DELETE FROM libraries WHERE id=?", (lib_id,))
        self.conn.commit()

    def libraries(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM libraries ORDER BY name COLLATE NOCASE"))

    # ------------------------------------------------------------ assets
    def replace_library_assets(self, lib_id: int, assets: Iterable[Asset]) -> int:
        """Swap a library's assets for a fresh scan result (user data is kept)."""
        now = time.time()
        old_added = {r[0]: r[1] for r in self.conn.execute(
            "SELECT id, added FROM assets WHERE library_id=?", (lib_id,))}
        tags = {r[0]: r[1] for r in self.conn.execute("SELECT asset_id, tags FROM user_data")}
        rows, fts = [], []
        seen = set()
        for a in assets:
            aid = a.id
            if aid in seen:
                continue
            seen.add(aid)
            rows.append((aid, lib_id, a.type, a.subtype, a.name, a.dir, a.primary,
                         json.dumps(a.files), json.dumps(a.maps), json.dumps(a.formats),
                         " ".join(a.exts), a.preview, a.resolution, a.size, a.mtime,
                         json.dumps(a.meta), old_added.get(aid, now)))
            fts.append((aid, a.name, a.subtype, a.dir, tags.get(aid, "")))
        with self.conn:
            old_ids = list(old_added)
            self.conn.executemany("DELETE FROM assets_fts WHERE id=?", [(i,) for i in old_ids])
            self.conn.execute("DELETE FROM assets WHERE library_id=?", (lib_id,))
            self.conn.executemany(
                "INSERT OR REPLACE INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self.conn.executemany("INSERT INTO assets_fts VALUES (?,?,?,?,?)", fts)
            self.conn.execute("UPDATE libraries SET last_scan=? WHERE id=?", (now, lib_id))
        return len(rows)

    def _row(self, r: sqlite3.Row) -> Row:
        return Row(
            id=r["id"], library_id=r["library_id"], type=r["type"], subtype=r["subtype"] or "",
            name=r["name"], dir=r["dir"], primary_path=r["primary_path"],
            files=json.loads(r["files"] or "[]"), maps=json.loads(r["maps"] or "{}"),
            formats=json.loads(r["formats"] or "[]"), exts=(r["exts"] or "").split(),
            preview=r["preview"], resolution=r["resolution"] or "", size=r["size"] or 0,
            mtime=r["mtime"] or 0, meta=json.loads(r["meta"] or "{}"),
            favorite=bool(r["favorite"]), tags=r["tags"] or "")

    def search(self, text: str = "", types: Iterable[str] | None = None,
               subtype: str | None = None, ext: str | None = None,
               library_id: int | None = None, favorites: bool = False,
               sort: str = "name", limit: int = 20000) -> list[Row]:
        sql = ["SELECT a.*, u.favorite, u.tags FROM assets a "
               "LEFT JOIN user_data u ON u.asset_id = a.id"]
        where, args = [], []
        text = (text or "").strip()
        if text:
            terms = [t for t in re.split(r"[^\w]+", text, flags=re.U) if t]
            if terms:
                q = " ".join('"%s"*' % t.replace('"', "") for t in terms)
                where.append("a.id IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?)")
                args.append(q)
        types = list(types or [])
        if types:
            where.append("a.type IN (%s)" % ",".join("?" * len(types)))
            args += types
        if subtype:
            where.append("a.subtype = ?")
            args.append(subtype)
        if ext:
            where.append("(' ' || a.exts || ' ') LIKE ?")
            args.append("% " + ext.lower() + " %")
        if library_id:
            where.append("a.library_id = ?")
            args.append(library_id)
        if favorites:
            where.append("u.favorite = 1")
        if where:
            sql.append("WHERE " + " AND ".join(where))
        order = {"name": "a.name COLLATE NOCASE", "newest": "a.mtime DESC",
                 "size": "a.size DESC", "type": "a.type, a.subtype, a.name COLLATE NOCASE",
                 "recent": "u.last_used DESC NULLS LAST, a.name"}.get(sort, "a.name")
        sql.append("ORDER BY " + order + " LIMIT ?")
        args.append(limit)
        return [self._row(r) for r in self.conn.execute(" ".join(sql), args)]

    def get(self, asset_id: str) -> Row | None:
        r = self.conn.execute("SELECT a.*, u.favorite, u.tags FROM assets a LEFT JOIN user_data u "
                              "ON u.asset_id=a.id WHERE a.id=?", (asset_id,)).fetchone()
        return self._row(r) if r else None

    def counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.conn.execute("SELECT type, COUNT(*) FROM assets GROUP BY type")}

    def subtypes(self, type_: str) -> list[tuple[str, int]]:
        return [(r[0], r[1]) for r in self.conn.execute(
            "SELECT subtype, COUNT(*) FROM assets WHERE type=? AND subtype != '' "
            "GROUP BY subtype ORDER BY subtype", (type_,))]

    def extensions(self) -> list[str]:
        exts: set[str] = set()
        for (e,) in self.conn.execute("SELECT DISTINCT exts FROM assets"):
            exts.update((e or "").split())
        return sorted(exts)

    # ------------------------------------------------------------ user data
    def _ensure_user(self, asset_id: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO user_data(asset_id) VALUES (?)", (asset_id,))

    def set_favorite(self, asset_id: str, fav: bool) -> None:
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET favorite=? WHERE asset_id=?", (int(fav), asset_id))

    def set_tags(self, asset_id: str, tags: str) -> None:
        tags = ", ".join(t.strip() for t in tags.split(",") if t.strip())
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET tags=? WHERE asset_id=?", (tags, asset_id))
            self.conn.execute("UPDATE assets_fts SET tags=? WHERE id=?", (tags, asset_id))

    def touch(self, asset_id: str) -> None:
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET last_used=? WHERE asset_id=?", (time.time(), asset_id))
