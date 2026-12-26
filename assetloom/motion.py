"""How long the movement in a DAZ preset is. Many animations are saved as an ordinary pose or as "properties", with nothing
in their name or folder that says so; only the file does: its channels have keys at different times. Read once per file in
the background after a scan, and kept in the library."""
from __future__ import annotations

import json
import re
import time
import zlib

from . import applog, dazfile

KINDS = ("Animation", "Pose", "Expression", "Properties Preset", "Preset")
_TWO_KEYS = re.compile(r'"keys"\s*:\s*\[\s*\[[^\]]*\]\s*,\s*\[')
_TODO = ("FROM assets a LEFT JOIN asset_motion m ON m.asset_id = a.id WHERE a.type = 'daz' AND a.subtype IN (%s) "
         "AND (m.asset_id IS NULL OR ABS(m.mtime - a.mtime) > 1) "
         "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL)" % ",".join("?" * len(KINDS)))


def seconds(path: str) -> float:
    """0 for a file that sets one moment. OSError when it can't be read now."""
    try:
        text = dazfile.read_text(path)[0]
        if not _TWO_KEYS.search(text):          # nearly all of them: no need to take the file apart
            return 0.0
        last = 0.0
        for a in (json.loads(text).get("scene") or {}).get("animations") or []:
            keys = a.get("keys") or []
            if len(keys) > 1 and any(k[1] != keys[0][1] for k in keys[1:]):
                last = max(last, float(keys[-1][0]))
        return last
    except (ValueError, TypeError, AttributeError, LookupError, EOFError, zlib.error):
        return 0.0                              # no preset, or a damaged one


def left(index) -> bool:
    return index.conn.execute("SELECT 1 %s LIMIT 1" % _TODO, KINDS).fetchone() is not None


def look(index, stopped=lambda: False) -> int:
    """Reads what was not read yet. Returns how many files that move were found."""
    todo = index.conn.execute("SELECT a.id, a.primary_path, a.mtime %s" % _TODO, KINDS).fetchall()
    if not todo:
        return 0
    t0, found, unread, in_a_row = time.time(), 0, 0, 0
    applog.log("movement: %d files to look at" % len(todo))
    for start in range(0, len(todo), 200):
        got = []
        for aid, path, mtime in todo[start:start + 200]:
            if stopped() or in_a_row > 50:      # a drive that is away: the next start goes on
                break
            try:
                got.append((aid, mtime or 0, seconds(path)))
                in_a_row = 0
            except OSError:
                unread += 1
                in_a_row += 1
            time.sleep(.001)                    # the window comes first
        found += sum(1 for g in got if g[2])
        with index.conn:
            index.conn.executemany("INSERT OR REPLACE INTO asset_motion VALUES (?,?,?)", got)
        if stopped() or in_a_row > 50:
            break
    applog.log("movement: %d files move, %d could not be read (%.0fs)" % (found, unread, time.time() - t0))
    return found


def moving(index) -> set[str]:
    return {r[0] for r in index.conn.execute("SELECT asset_id FROM asset_motion WHERE seconds > 0")}


def of_item(index, asset_id: str) -> float:
    r = index.conn.execute("SELECT seconds FROM asset_motion WHERE asset_id = ?", (asset_id,)).fetchone()
    return r[0] if r else 0.0


def words(sec: float) -> str:
    return "%d:%02d min" % divmod(round(sec), 60) if sec >= 60 else "%.0f s" % sec if sec >= 10 else "%.1f s" % sec
