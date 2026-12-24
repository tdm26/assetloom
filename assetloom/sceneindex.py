"""Remembers what every saved scene uses, to answer two questions: which scenes use this item,
and which products are never used at all. Scenes are only read, each once until it changes."""
from __future__ import annotations

import json
import os
import time
import zlib

from . import bases, missing, sceneuse

SCHEMA = """
CREATE TABLE IF NOT EXISTS scenes (
    path TEXT PRIMARY KEY, name TEXT, mtime REAL NOT NULL, size INTEGER NOT NULL, read REAL NOT NULL,
    product TEXT                              -- the product a ready-made scene came with, '' for your own
);
CREATE TABLE IF NOT EXISTS scene_keys (      -- "d:/data/v/p/item" as in daz_load_keys, "t:vendor/product" for textures
    key TEXT NOT NULL, path TEXT NOT NULL REFERENCES scenes(path) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_scene_keys ON scene_keys(key);
CREATE INDEX IF NOT EXISTS ix_scene_keys_path ON scene_keys(path);
"""


def ensure_tables(index) -> None:
    if not getattr(index, "_scene_tables", False):
        index.conn.executescript(SCHEMA)
        bases.ensure_tables(index)
        index._scene_tables = True


def _texture_key(rel: str) -> str:
    p = rel.replace("\\", "/").strip("/").split("/")
    if len(p) >= 5 and p[0].lower() == "runtime" and p[1].lower() == "textures":
        return "t:%s/%s" % (sceneuse._plain(p[2]), sceneuse._plain(p[3]))
    return ""


def read_keys(path: str) -> list[str]:
    """What a scene file points at, as keys."""
    out = set()
    for rel in missing.references(path):
        d = bases.item_dir(rel)
        k = "d:" + d if d else _texture_key(rel)
        if k:
            out.add(k)
    return sorted(out)


def find_scenes(index, folders=()) -> dict[str, tuple]:
    """{path: (name, time, size, product it came with)} of the scenes in the library and in extra folders."""
    out = {}
    for name, path, mtime, size, product in index.conn.execute(
            "SELECT name, primary_path, mtime, size, json_extract(meta, '$.product') FROM assets WHERE type='daz' AND subtype='Scene' "
            "AND id NOT IN (SELECT asset_id FROM asset_copies)"
            " AND id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1)"):
        out[os.path.normpath(path)] = (name, mtime or 0, size or 0, product or "")
    from .classify import read_duf_info
    for f in folders:
        for d, subs, names in os.walk(f):
            subs[:] = [s for s in subs if not s.startswith(".")]
            for n in names:
                if not n.lower().endswith(".duf"):
                    continue
                p = os.path.normpath(os.path.join(d, n))
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if p not in out:
                    known = index.conn.execute("SELECT 1 FROM scenes WHERE path=? AND abs(mtime-?)<1",
                                               (p, st.st_mtime)).fetchone()
                    if known or (read_duf_info(p) or {}).get("type") == "scene":
                        out[p] = (os.path.splitext(n)[0], st.st_mtime, st.st_size, "")
    return out


def update(index, folders=(), progress=None, cancelled=None) -> dict:
    """Read new and changed scenes, forget deleted ones. A drive that is not connected now
    does not make its scenes forgotten."""
    ensure_tables(index)
    now = find_scenes(index, folders)
    had = {r[0]: (r[1], r[2]) for r in index.conn.execute("SELECT path, mtime, size FROM scenes")}
    out = {"scenes": len(now), "read": 0, "failed": 0, "forgotten": 0}
    todo = [p for p, s in now.items() if p not in had or abs(had[p][0] - s[1]) > 1]
    for i, p in enumerate(todo):
        if cancelled and cancelled():
            break
        try:
            keys = read_keys(p)
        except (OSError, ValueError, EOFError, zlib.error):
            out["failed"] += 1
            continue
        name, t, size, product = now[p]
        with index.conn:
            index.conn.execute("DELETE FROM scene_keys WHERE path=?", (p,))
            index.conn.execute("INSERT OR REPLACE INTO scenes VALUES (?,?,?,?,?,?)",
                               (p, name, t, size, time.time(), product))
            index.conn.executemany("INSERT INTO scene_keys VALUES (?,?)", [(k, p) for k in keys])
        out["read"] += 1
        if progress:
            progress(i + 1, len(todo))
    gone = [p for p in had if p not in now and os.path.isdir(os.path.dirname(p)) and not os.path.exists(p)]
    with index.conn:
        for p in gone:
            index.conn.execute("DELETE FROM scene_keys WHERE path=?", (p,))
            index.conn.execute("DELETE FROM scenes WHERE path=?", (p,))
    out["forgotten"] = len(gone)
    return out


def count(index) -> int:
    ensure_tables(index)
    return index.conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]


def _item_keys(index, asset_id: str) -> list[str]:
    """Keys that stand for this very item. A character also loads the plain figure, which says
    nothing about the character, so the figure's own folders only count for a figure."""
    rows = index.conn.execute("SELECT items FROM daz_loads WHERE asset_id=?", (asset_id,)).fetchone()
    dirs = [i["dir"] for i in json.loads(rows[0])] if rows else []
    own = [d for d in dirs if not bases.is_figure_dir(d)]
    return ["d:" + d for d in dict.fromkeys(own)]


def scenes_with_item(index, row, limit: int = 50) -> list[tuple[str, str]]:
    """(name, path) of the scenes that load this item, newest first."""
    ensure_tables(index)
    keys = _item_keys(index, row.id)
    if not keys:
        return []
    return [(r[0], r[1]) for r in index.conn.execute(
        "SELECT DISTINCT s.name, s.path FROM scene_keys k JOIN scenes s ON s.path = k.path WHERE k.key IN (%s) "
        "AND s.path != ? ORDER BY s.mtime DESC LIMIT ?" % ",".join("?" * len(keys)),
        (*keys, os.path.normpath(row.primary_path), limit))]


def used_products(index) -> set[str]:
    """Products with an item or a texture folder in at least one scene. The ready-made scene a
    product came with does not count as using that product."""
    ensure_tables(index)
    figure = "/data/daz 3d/genesis"
    used = {r[0] for r in index.conn.execute(
        "SELECT DISTINCT json_extract(a.meta, '$.product') FROM scene_keys s "
        "JOIN daz_load_keys k ON k.key = s.key JOIN assets a ON a.id = k.asset_id "
        "JOIN scenes c ON c.path = s.path AND c.product != json_extract(a.meta, '$.product') "
        "WHERE substr(s.key, 1, ?) != ?", (len("d:" + figure), "d:" + figure)) if r[0]}
    folders = {r[0].split("/", 1)[1] for r in index.conn.execute(
        "SELECT DISTINCT s.key, c.product FROM scene_keys s JOIN scenes c ON c.path = s.path "
        "WHERE s.key LIKE 't:%'") if r[0].split("/", 1)[1] != sceneuse._plain(r[1])}
    for (p,) in index.conn.execute("SELECT DISTINCT json_extract(meta, '$.product') FROM assets"):
        if p and sceneuse._plain(p) in folders:
            used.add(p)
    return used


def never_used(index) -> list[dict]:
    """Products that are in no scene and of which nothing was ever sent from AssetLoom, favorited,
    rated or put in a collection. Longest in the library first. "adult" is set where any item is adult
    (the app's guess, overruled by the user's own marks)."""
    ensure_tables(index)
    used = used_products(index)
    out = []
    for p, n, store, cat, added, touched, adult in index.conn.execute(
            "SELECT json_extract(a.meta, '$.product') AS p, COUNT(*), MAX(json_extract(a.meta, '$.store')), "
            "MAX(a.subtype), MIN(a.added), "
            "MAX(COALESCE(u.last_used, 0) > 0 OR COALESCE(u.favorite, 0) > 0 OR COALESCE(u.rating, 0) > 0 "
            "OR a.id IN (SELECT asset_id FROM collection_items)), "
            "MAX(COALESCE(u.adult, a.adult, 0)) "
            "FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id "
            "WHERE a.type = 'daz' AND p IS NOT NULL AND p != '' AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
            "AND COALESCE(u.hidden, 0) = 0 GROUP BY p"):
        if not touched and p not in used:
            out.append({"product": p, "items": n, "store": store or "", "category": cat or "", "added": added or 0,
                        "adult": bool(adult)})
    return sorted(out, key=lambda d: (d["added"], d["product"].lower()))
