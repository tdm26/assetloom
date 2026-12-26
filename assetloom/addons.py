"""Colors that are sold separately for an item: "Trends for dForce Micro Shorty" lies in a folder and a product of its
own, and only its files say which item it is for (they name the item's UV map). Read once per file in the background after
a scan, and only where no item is near; the item's page then lists them too (bases.styles_of)."""
from __future__ import annotations

import os
import re
import time
import zlib
from urllib.parse import unquote

from . import applog, bases, dazfile

SCHEMA = """
CREATE TABLE IF NOT EXISTS daz_addons (       -- the data folder of the item a color is for, '' when it names none
    asset_id TEXT NOT NULL, mtime REAL, dir TEXT NOT NULL, PRIMARY KEY (asset_id, dir)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_daz_addons_dir ON daz_addons(dir);
"""
_FILE = re.compile(r'(/data/[^"#?]+\.dsf)', re.I)
_TYPE = re.compile(r'"type"\s*:\s*"(preset_\w+)"')
_DONE = ""                  # the row with this id says that everything was read


def dirs_of(path: str) -> set[str]:
    """The items a color names. OSError when it can't be read now."""
    try:
        text = dazfile.read_text(path)[0]
    except (ValueError, EOFError, zlib.error):
        return set()
    kind = _TYPE.search(text)
    if not kind or kind.group(1) not in bases.MATERIAL_TYPES:
        return set()
    dirs = {bases.item_dir(unquote(f)) for f in set(_FILE.findall(text))}
    if any(bases.is_figure_dir(d) for d in dirs):       # a skin that also colors the eyebrows is no color for the eyebrows
        return set()
    return dirs - {""}


def left(index) -> bool:
    index.conn.executescript(SCHEMA)
    return index.conn.execute("SELECT 1 FROM daz_addons WHERE asset_id = ?", (_DONE,)).fetchone() is None


def _todo(index) -> list:
    """(id, path, time) of the colors with no item in their folder or above it that were not read yet."""
    with_item = {r[0] for r in index.conn.execute(
        "SELECT DISTINCT a.dir FROM assets a JOIN daz_loads l ON l.asset_id = a.id WHERE l.items != '[]' AND " + bases._LOADER_SQL)}
    known: dict[str, bool] = {}

    def near(d):
        if d not in known:
            up = os.path.dirname(d)
            known[d] = bool(d) and up != d and os.path.basename(d).lower() not in bases._SHELVES and (d in with_item or near(up))
        return known[d]
    return [(r[0], r[1], r[2] or 0) for r in index.conn.execute(
        "SELECT a.id, a.primary_path, a.mtime, a.dir FROM assets a WHERE a.type = 'daz' AND a.subtype = 'Material Preset' "
        "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) "
        "AND NOT EXISTS (SELECT 1 FROM daz_addons d WHERE d.asset_id = a.id AND ABS(d.mtime - COALESCE(a.mtime, 0)) <= 1)")
        if not near(r[3])]


def look(index, stopped=lambda: False) -> int:
    """Reads what was not read yet. Returns how many colors name an item."""
    bases.ensure_tables(index)
    index.conn.executescript(SCHEMA)
    todo = _todo(index)
    if todo:
        with index.conn:
            index.conn.execute("DELETE FROM daz_addons WHERE asset_id = ?", (_DONE,))
        applog.log("add-ons: %d files to look at" % len(todo))
    t0, found, in_a_row, unread = time.time(), 0, 0, 0
    for start in range(0, len(todo), 200):
        got = []
        for aid, path, mtime in todo[start:start + 200]:
            if stopped() or in_a_row > 50:      # a drive that is away: the next start goes on
                break
            try:
                got.append((aid, mtime, dirs_of(path)))
                in_a_row = 0
            except OSError:
                in_a_row += 1
                unread += 1
            time.sleep(.001)                    # the window comes first
        found += sum(1 for g in got if g[2])
        with index.conn:
            index.conn.executemany("DELETE FROM daz_addons WHERE asset_id = ?", [(g[0],) for g in got])
            index.conn.executemany("INSERT INTO daz_addons VALUES (?,?,?)",
                                   [(a, m, d) for a, m, ds in got for d in sorted(ds) or [""]])
        if stopped() or in_a_row > 50:
            return found
    if todo:
        applog.log("add-ons: %d colors name an item, %d could not be read (%.0fs)" % (found, unread, time.time() - t0))
    if todo or left(index):
        with index.conn:
            index.conn.execute("INSERT OR REPLACE INTO daz_addons VALUES (?, 0, '')", (_DONE,))
    return found


def for_item(index, dirs, limit: int = 1500) -> list[str]:
    """Ids of the colors from elsewhere for an item that has these data folders."""
    dirs = [d for d in dirs if d.startswith("/") and not bases.is_figure_dir(d)][:200]
    if not dirs:
        return []
    index.conn.executescript(SCHEMA)
    return [r[0] for r in index.conn.execute(
        "SELECT DISTINCT a.id FROM daz_addons d JOIN assets a ON a.id = d.asset_id WHERE d.dir IN (%s) "
        "AND a.id NOT IN (SELECT asset_id FROM asset_copies) AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) "
        "ORDER BY a.dir, a.name COLLATE NOCASE LIMIT ?" % ",".join("?" * len(dirs)), [*dirs, limit])]


def with_item(index) -> set[str]:
    """Ids of the colors from elsewhere that show on the page of an item in the library."""
    bases.ensure_tables(index)
    index.conn.executescript(SCHEMA)
    skip = bases.NOT_LOADERS + bases.STYLES + ("Visibility Preset",)
    people = {r[0] for r in index.conn.execute("SELECT asset_id, key FROM daz_load_keys WHERE key LIKE 'd:/data/daz 3d/genesis%'")
              if bases._BODY_DIR.match(r[1][2:])}               # their pages don't list these colors
    return {r[0] for r in index.conn.execute(
        "SELECT DISTINCT d.asset_id, k.asset_id FROM daz_addons d JOIN daz_load_keys k ON k.key = 'd:' || d.dir "
        "JOIN assets a ON a.id = k.asset_id WHERE d.dir != '' AND a.subtype NOT IN (%s) "
        "AND a.id NOT IN (SELECT asset_id FROM asset_copies) AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1)"
        % ",".join("?" * len(skip)), skip) if r[1] not in people}
