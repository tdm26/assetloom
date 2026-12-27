"""Which DAZ items need the most graphics memory in a render (texmem.py measures one). Every item is measured once in the
background after a scan, about 20 a second, and that is kept in the library, so that the list can be sorted by it."""
from __future__ import annotations

import os
import time

from . import applog, texmem

# what is put in a scene; colors, poses and shapes are measured with the item they are for
KINDS = ("Wardrobe", "dForce", "Hair", "Accessory", "Anatomy", "Prop", "Character", "Figure", "Environment", "Scene",
         "Scene Subset", "DAZ Asset")
_TODO = ("FROM assets a LEFT JOIN asset_memory m ON m.asset_id = a.id WHERE a.type = 'daz' AND a.subtype IN (%s) "
         "AND a.primary_path LIKE '%%.duf' AND (m.asset_id IS NULL OR ABS(m.mtime - a.mtime) > 1) "
         "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL)" % ",".join("?" * len(KINDS)))


REV = "2"                           # 2: .hdr skies are counted, since 0.12.9


def _renew(index) -> None:
    """What an older version measured wrongly is measured again, once."""
    if index.get_state("memory_rev") != REV:
        with index.conn:
            index.conn.execute("DELETE FROM asset_memory WHERE asset_id IN (SELECT id FROM assets WHERE subtype IN "
                               "('Environment', 'Scene', 'Scene Subset', 'DAZ Asset'))")
        index.set_state("memory_rev", REV)


def left(index) -> int:
    """How many items were not measured yet."""
    _renew(index)
    return index.conn.execute("SELECT COUNT(*) %s" % _TODO, KINDS).fetchone()[0]


def look(index, resolver, stopped=lambda: False) -> int:
    """Measures what was not measured yet. Returns how many items that were."""
    _renew(index)
    todo = index.conn.execute("SELECT a.id, a.primary_path, a.mtime %s" % _TODO, KINDS).fetchall()
    if not todo:
        return 0
    t0, n, unread, in_a_row = time.time(), 0, 0, 0
    applog.log("graphics memory: %d items to measure" % len(todo))
    for start in range(0, len(todo), 100):
        got = []
        for aid, path, mtime in todo[start:start + 100]:
            if stopped() or in_a_row > 50:      # a drive that is away: the next start goes on
                break
            try:
                size = texmem.of_item(path, resolver)["bytes"] if os.path.getsize(path) else 0
                got.append((aid, mtime or 0, size))
                in_a_row = 0
            except OSError:
                unread += 1
                in_a_row += 1
            except Exception:                   # a damaged file
                got.append((aid, mtime or 0, 0))
            time.sleep(.005)                    # the window comes first
        n += len(got)
        with index.conn:
            index.conn.executemany("INSERT OR REPLACE INTO asset_memory VALUES (?,?,?)", got)
        if stopped() or in_a_row > 50:
            break
    applog.log("graphics memory: %d items measured, %d could not be read (%.0fs)" % (n, unread, time.time() - t0))
    return n


def keep(index, row, size: int) -> None:
    """An item was just measured again: its pictures may have come in since."""
    if row.subtype in KINDS and row.primary_path.lower().endswith(".duf"):
        with index.conn:
            index.conn.execute("INSERT OR REPLACE INTO asset_memory VALUES (?,?,?)", (row.id, row.mtime or 0, size))


def sizes(index) -> dict[str, int]:
    return dict(index.conn.execute("SELECT asset_id, bytes FROM asset_memory WHERE bytes > 0").fetchall())
