"""SQLite index of libraries and assets, with FTS5 search."""
from __future__ import annotations

import copy
import json
from collections import OrderedDict
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from typing import Iterable

from . import spelling
from .query import fts_terms, parse as parse_query
from .scanner import Asset, item_id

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
CREATE INDEX IF NOT EXISTS ix_assets_name ON assets(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS ix_assets_sortname ON assets((ltrim(name, ' !_-.#@~+*()[]') = ''), ltrim(name, ' !_-.#@~+*()[]') COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS ix_assets_libdir ON assets(library_id, dir);
CREATE INDEX IF NOT EXISTS ix_assets_typesub ON assets(type, subtype);
-- DAZ facts live in the meta JSON; these make the sidebar counts instant on huge libraries
CREATE INDEX IF NOT EXISTS ix_m_product ON assets(json_extract(meta, '$.product'));
CREATE INDEX IF NOT EXISTS ix_m_figure ON assets(json_extract(meta, '$.figure'));
CREATE INDEX IF NOT EXISTS ix_m_store ON assets(json_extract(meta, '$.store'));
CREATE INDEX IF NOT EXISTS ix_m_gender ON assets(json_extract(meta, '$.gender'));
CREATE INDEX IF NOT EXISTS ix_m_smart ON assets(json_extract(meta, '$.smart'));
CREATE INDEX IF NOT EXISTS ix_m_category ON assets(type, subtype, json_extract(meta, '$.category'));
CREATE INDEX IF NOT EXISTS ix_m_fits_item ON assets(json_extract(meta, '$.fits_item'));
CREATE INDEX IF NOT EXISTS ix_m_item_id ON assets(json_extract(meta, '$.item_id'));
CREATE INDEX IF NOT EXISTS ix_assets_mtime ON assets(mtime);
CREATE INDEX IF NOT EXISTS ix_assets_added ON assets(added, id);
CREATE TABLE IF NOT EXISTS user_data (       -- survives rescans
    asset_id TEXT PRIMARY KEY,
    favorite INTEGER DEFAULT 0,
    tags TEXT DEFAULT '',
    last_used REAL
);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    color TEXT DEFAULT '#d9822b',
    shared INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS collection_items (
    collection_id INTEGER REFERENCES collections(id) ON DELETE CASCADE,
    asset_id TEXT,
    added REAL,
    PRIMARY KEY (collection_id, asset_id)
);
CREATE TABLE IF NOT EXISTS saved_searches (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    query TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_colors (     -- dominant colour, filled by thumbnailer
    asset_id TEXT PRIMARY KEY,
    r INTEGER, g INTEGER, b INTEGER
);
CREATE TABLE IF NOT EXISTS asset_props (      -- facts measured from the images
    asset_id TEXT PRIMARY KEY,
    tileable INTEGER                              -- 1 seamless, 0 not, NULL unknown
);
CREATE TABLE IF NOT EXISTS asset_motion (     -- how long a preset moves (motion.py); 0: it does not
    asset_id TEXT PRIMARY KEY, mtime REAL, seconds REAL
);
CREATE TABLE IF NOT EXISTS asset_memory (     -- bytes of graphics memory an item's pictures take (gpumem.py)
    asset_id TEXT PRIMARY KEY, mtime REAL, bytes INTEGER
);
CREATE TABLE IF NOT EXISTS asset_copies (     -- "Name (2).duf" next to "Name.duf"
    asset_id TEXT PRIMARY KEY, library_id INTEGER
);
CREATE TABLE IF NOT EXISTS duf_cache (        -- avoids re-reading .duf over the network
    path TEXT PRIMARY KEY,
    size INTEGER, mtime REAL, info TEXT
);
CREATE TABLE IF NOT EXISTS count_cache (      -- sidebar counts, valid while "stamp" matches
    key TEXT PRIMARY KEY, stamp TEXT, value BLOB
);
CREATE TABLE IF NOT EXISTS hidden_dirs (      -- folders the user took out of the view: new items too
    dir TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS sync_state (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    id UNINDEXED, name, subtype, dir, tags, tokenize='unicode61 remove_diacritics 2'
);
"""


class _Connection(sqlite3.Connection):
    """When another connection adds a table or an index at the very moment that this one opens the table of words,
    SQLite gives up with "vtable constructor failed". Nothing was read or changed then, so it is asked again."""
    path = ""

    def _again(self, run, *args):
        try:
            return self._ask(run, *args)
        except sqlite3.DatabaseError as exc:
            from . import listfix
            listfix.note(self.path, exc)
            raise

    def _ask(self, run, *args):
        for wait in (0, .01, .05, .2, .5):
            try:
                return run(*args)
            except sqlite3.OperationalError as exc:
                if "vtable constructor failed" not in str(exc):
                    raise
                time.sleep(wait)
        return run(*args)

    def execute(self, *args):
        return self._again(super().execute, *args)

    def executemany(self, sql, rows):
        return self._again(super().executemany, sql, rows if isinstance(rows, (list, tuple)) else list(rows))


def _fmt_any(exts) -> str:
    return "(" + " OR ".join("a.formats LIKE '%%\"%s\"%%'" % e for e in exts) + ")"


BLENDER_MODEL_EXTS = (".blend", ".fbx", ".obj", ".glb", ".gltf", ".usd", ".usda", ".usdc",
                      ".usdz", ".abc", ".dae", ".stl", ".ply", ".x3d")
DAZ_MODEL_EXTS = (".obj", ".fbx", ".dae", ".abc", ".duf")
_BL = "(a.type IN ('material','hdri','image') OR (a.type = 'model' AND %s))" % _fmt_any(BLENDER_MODEL_EXTS)
_DZ = "(a.type IN ('daz','poser','material','hdri','image') OR (a.type = 'model' AND %s))" % \
    _fmt_any(DAZ_MODEL_EXTS)
# "Works with" filter: what each app can load. "only" = can't go to the other app.
WORKS_WITH_SQL = {
    "blender": _BL,
    "daz": _DZ,
    "blender_only": "(%s AND NOT %s)" % (_BL, _DZ),
    "daz_only": "(%s AND NOT %s)" % (_DZ, _BL),
}


# "!Read Me" and "_Start Here" sort by their letters; a name that is only "!" goes last
NAME_ORDER = ("(ltrim(a.name, ' !_-.#@~+*()[]') = ''), ltrim(a.name, ' !_-.#@~+*()[]') COLLATE NOCASE")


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
    rating: int = 0


# Words a plain search should find besides the name: product, Smart Content path, DAZ tags
_FTS_KEYS = ("product", "smart", "dsx_tags", "artists", "sku")
FTS_WORDS_SQL = "a.subtype" + "".join(
    " || ' ' || COALESCE(json_extract(a.meta, '$.%s'), '')" % k for k in _FTS_KEYS)


def _fts_words(subtype: str, meta: dict, name: str = "", folder: str = "") -> str:
    parts = [subtype or "", spelling.apart(name, folder)]
    for k in _FTS_KEYS:
        v = (meta or {}).get(k)
        if v:
            parts.append(" ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v))
    return " ".join(p for p in parts if p)


def _fts_tags(tags, note) -> str:
    """Your own tags and note, as the search sees them."""
    return ((tags or "") + "\n" + note) if note else (tags or "")


FTS_TAGS_SQL = "COALESCE(u.tags, '') || CASE WHEN COALESCE(u.note, '') = '' THEN '' ELSE char(10) || u.note END"
_WORDS_AGAIN = ("INSERT INTO assets_fts SELECT a.id, a.name, " + FTS_WORDS_SQL + " || ' ' || apart(a.name, a.dir), a.dir, "
                + FTS_TAGS_SQL + " FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id ")


_scan_json = json.JSONDecoder().scan_once


def _decoded(text: str):
    """json.loads for what AssetLoom wrote itself: half the time, which counts for a list of 100,000 items."""
    try:
        return _scan_json(text, 0)[0]
    except StopIteration:            # a space in front, or no JSON
        return json.loads(text)


class LazyRows:
    """A read-only list of search results that loads rows a page at a time."""
    PAGE = 256
    KEEP = 40          # pages kept in memory (about 10,000 rows)

    def __init__(self, index: "Index", ids: list[str]):
        self.index, self.ids = index, ids
        self.everything = False        # the whole library, no filter
        self.cards: dict[str, Row] = {}            # a card that stands for several items, by the id in its place
        self._pages: "OrderedDict[int, list[Row]]" = OrderedDict()

    def __len__(self) -> int:
        return len(self.ids)

    def __bool__(self) -> bool:
        return bool(self.ids)

    def _page(self, n: int) -> list[Row]:
        page = self._pages.get(n)
        if page is None:
            page = self.index.get_many(self.ids[n * self.PAGE:(n + 1) * self.PAGE])
            self._pages[n] = page
            while len(self._pages) > self.KEEP:
                self._pages.popitem(last=False)
        else:
            self._pages.move_to_end(n)
        return page

    def __getitem__(self, i):
        if isinstance(i, slice):
            return [self[j] for j in range(*i.indices(len(self.ids)))]
        if i < 0:
            i += len(self.ids)
        if not 0 <= i < len(self.ids):
            raise IndexError(i)
        return self._page(i // self.PAGE)[i % self.PAGE]

    def part(self, places: list[int]) -> "LazyRows":
        """The rows at these places, as a list that is not loaded yet either."""
        out = copy.copy(self)
        out.ids, out.everything, out._pages = [self.ids[n] for n in places], False, OrderedDict()
        return out

    def in_memory(self, ids) -> list[str]:
        """Those of ``ids`` whose rows are loaded; the others are read when they come into view."""
        ids = set(ids)
        return [i for n in self._pages for i in self.ids[n * self.PAGE:(n + 1) * self.PAGE] if i in ids]

    def renew(self, rows: dict, pos: dict) -> list[int]:
        """Put changed rows ({id: Row}) in place of the loaded ones; pos is {id: place in the list}.
        Returns the places that changed."""
        out = []
        for i, r in rows.items():
            at = pos.get(i)
            if at is not None:
                out.append(at)
                page = self._pages.get(at // self.PAGE)
                if page is not None:
                    page[at % self.PAGE] = r
        return out

    def __iter__(self):
        for n in range(0, len(self.ids), 2000):
            yield from self.index.get_many(self.ids[n:n + 2000])


def _chunks(items: list, n: int):
    return (items[i:i + n] for i in range(0, len(items), n))


def _body(a: Asset, formats: str) -> tuple:
    """An item as it is written in the table, from "type" to "meta"."""
    return (a.type, a.subtype, a.name, a.dir, a.primary, json.dumps(a.files), json.dumps(a.maps) if a.maps else "{}",
            formats, " ".join(a.exts), a.preview, a.resolution, a.size, a.mtime, json.dumps(a.meta))


class Index:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self._json_cache: dict = {}
        self._count_mem: dict = {}
        self.last_diff = 0
        self.diff_samples: list[str] = []
        self.new_daz: list[str] = []
        self.picture_changed: set[str] = set()    # filled by scans, emptied by whoever drops the thumbnails
        self._stamp_now = ""       # set while one sidebar reload runs, to check the stamp once
        self._early: dict[str, tuple] = {}      # what add_early put in since the last whole scan
        self.gone: set[str] = set()             # deleted, renamed or moved in this window; until the scan after it
        self.conn = sqlite3.connect(path, check_same_thread=False, factory=_Connection)
        self.conn.row_factory = sqlite3.Row
        self.conn.path = path
        try:
            self._prepare(path)
        except BaseException:
            self.conn.close()           # Windows does not let go of the file before, and a damaged one must be moved
            raise

    def _prepare(self, path: str) -> None:
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        # SQLite keeps only 2 MB in memory unless told otherwise; a big library's lists are read again
        # and again, and from the drive that takes a second
        self.conn.execute("PRAGMA cache_size=-65536")
        # without a limit the write-ahead file only ever grows (it reached 700 MB on a
        # 480,000-item library), which slows every read
        self.conn.execute("PRAGMA journal_size_limit=%d" % (64 * 1024 * 1024))
        try:        # left over from an older version: fold it in once
            if os.path.getsize(path + "-wal") > 64 * 1024 * 1024:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except (OSError, sqlite3.Error):
            pass
        self.conn.create_function("apart", 2, lambda name, folder: spelling.apart(name or "", folder or ""), deterministic=True)
        self.conn.executescript(SCHEMA)
        from .picfix import ensure_table
        ensure_table(self)
        from . import missing as _missing
        _missing.ensure_table(self)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(user_data)")}
        if "rating" not in cols:      # added in 0.5
            self.conn.execute("ALTER TABLE user_data ADD COLUMN rating INTEGER DEFAULT 0")
        # a library that holds the same files as another one (a backup, a server copy)
        if "mirror_of" not in {r[1] for r in self.conn.execute("PRAGMA table_info(libraries)")}:
            self.conn.execute("ALTER TABLE libraries ADD COLUMN mirror_of INTEGER")
        # adult (18+) content: a guess from words (assets.adult), overruled per item (user_data.adult)
        if "view" not in {r[1] for r in self.conn.execute("PRAGMA table_info(saved_searches)")}:
            self.conn.execute("ALTER TABLE saved_searches ADD COLUMN view TEXT")      # its filters: ui/searches.py
        if "adult" not in {r[1] for r in self.conn.execute("PRAGMA table_info(assets)")}:
            self.conn.execute("ALTER TABLE assets ADD COLUMN adult INTEGER DEFAULT 0")
        if "note" not in cols:        # added in 0.10
            self.conn.execute("ALTER TABLE user_data ADD COLUMN note TEXT DEFAULT ''")
        if "adult" not in cols:
            self.conn.execute("ALTER TABLE user_data ADD COLUMN adult INTEGER")
        # 0.10.25: items the user took off the missing files, and items hidden from the library
        for mark in ("miss_ok", "hidden"):
            if mark not in cols:
                self.conn.execute("ALTER TABLE user_data ADD COLUMN %s INTEGER DEFAULT 0" % mark)
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_user_%s ON user_data(asset_id) WHERE %s = 1" % (mark, mark))
        # the lists of the Design and Tailor tabs: 1 = put in by the user, 0 = taken out, NULL = the tab decides
        for mark in self.LISTS:
            if mark not in cols:
                self.conn.execute("ALTER TABLE user_data ADD COLUMN %s INTEGER" % mark)
        # asked for each time the list is filled: without this, every item of the library is read for it
        self.conn.execute("CREATE INDEX IF NOT EXISTS ix_assets_adult ON assets(id) WHERE adult = 1")
        if self.conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            self._name_expressions()
            self.conn.execute("PRAGMA user_version=1")
        self.conn.commit()

    def _name_expressions(self) -> None:
        """Once: expressions were listed as poses until 0.10.7, and a scan skips files that didn't change."""
        from .classify import is_expression
        roots = {r[0]: len(r[1].rstrip("\\/")) for r in self.conn.execute("SELECT id, path FROM libraries")}
        found = [(aid,) for aid, lib, path in self.conn.execute(
            "SELECT id, library_id, primary_path FROM assets WHERE type='daz' AND subtype='Pose' "
            "AND primary_path LIKE '%expression%'") if is_expression((path or "")[roots.get(lib, 0):])]
        if not found:
            return
        self.conn.executemany("UPDATE assets SET subtype='Expression' WHERE id=?", found)
        self._index_again(found)
        self.conn.execute("DELETE FROM count_cache")

    def checkpoint(self) -> None:
        """Fold the write-ahead file back into the database and shrink it."""
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------ libraries
    def add_library(self, path: str, name: str | None = None, kind: str = "general") -> int:
        path = os.path.abspath(path)
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO libraries(path, name, kind) VALUES (?,?,?)",
            (path, name or os.path.basename(path.rstrip("\\/")) or path, kind))
        self.conn.commit()
        if cur.lastrowid and cur.rowcount:
            return cur.lastrowid
        lib_id = self.conn.execute("SELECT id FROM libraries WHERE path=?", (path,)).fetchone()[0]
        if lib_id in self.removing():           # changed their mind: the scan brings the items back
            with self.conn:
                self._set_removing(set(self.removing()) - {lib_id})
        return lib_id

    def removing(self) -> list[int]:
        """Libraries that are on their way out: not listed any more, their items are still being taken out."""
        return json.loads(self.get_state("removing", "[]"))

    def _set_removing(self, ids) -> None:
        self.conn.execute("INSERT OR REPLACE INTO sync_state VALUES ('removing', ?)", (json.dumps(sorted(ids)),))

    def start_removing(self, lib_id: int) -> None:
        with self.conn:
            self._set_removing({lib_id, *self.removing()})

    def remove_library(self, lib_id: int, cancelled=None) -> bool:
        """Take a library and its items out (no files are deleted). Takes 10 s for a big one: call
        ``start_removing`` in the window and this in the background. If the app closes halfway, the
        library stays in ``removing()``. False: stopped, or it was added again meanwhile."""
        self.start_removing(lib_id)
        ids = [r[0] for r in self.conn.execute("SELECT id FROM assets WHERE library_id=?", (lib_id,))]
        words = self._word_rows([(i,) for i in ids])
        for _first, part in self._short_writes([ids[i:i + 500] for i in range(0, len(ids), 500)]):
            if (cancelled and cancelled()) or lib_id not in self.removing():
                return False
            self.conn.executemany("DELETE FROM assets_fts WHERE rowid=? AND id=?",
                                  [(words[i], i) for i in part if i in words])
            self.conn.executemany("DELETE FROM assets WHERE id=?", [(i,) for i in part])
        with self.conn:
            left = self.removing()
            if lib_id not in left:
                return False
            self._set_removing(set(left) - {lib_id})
            self.conn.execute("DELETE FROM assets_fts WHERE id IN "        # anything that came in meanwhile
                              "(SELECT id FROM assets WHERE library_id=?)", (lib_id,))
            self.conn.execute("DELETE FROM assets WHERE library_id=?", (lib_id,))
            self.conn.execute("DELETE FROM asset_copies WHERE library_id=?", (lib_id,))
            self.conn.execute("DELETE FROM libraries WHERE id=?", (lib_id,))
            # copies of the removed folder stand on their own again
            for (mid,) in self.conn.execute("SELECT id FROM libraries WHERE mirror_of=?", (lib_id,)).fetchall():
                self._set_mirror(mid, None)
        return True

    # ------------------------------------------------------------ same library in two places
    def _set_mirror(self, lib_id: int, main_id: int | None) -> None:
        """Mark a library as a copy of another: its items are hidden like "(2)" copies."""
        self.conn.execute("UPDATE libraries SET mirror_of=? WHERE id=?", (main_id, lib_id))
        self.conn.execute("DELETE FROM asset_copies WHERE library_id=?", (lib_id,))
        self.conn.execute(
            "INSERT OR REPLACE INTO asset_copies SELECT id, library_id FROM assets WHERE library_id=? %s"
            % ("" if main_id else "AND json_extract(meta, '$.copy_of') IS NOT NULL"), (lib_id,))

    def _rel_paths(self, lib) -> set:
        n = len(lib["path"].rstrip("\\/")) + 1
        return {r[0][n:].replace("\\", "/").lower() for r in self.conn.execute(
            "SELECT primary_path FROM assets WHERE library_id=?", (lib["id"],))}

    def detect_mirrors(self) -> list[tuple[str, str]]:
        """Find libraries that hold the same files (a new drive and the server it was
        copied from) and show their items once. The copy on a local drive is kept as the
        main one, else the folder added first. Returns [(copy path, main path)] newly found."""
        from .scanner import is_network_path
        libs = [dict(r) for r in self.libraries()]
        counts = dict(self.conn.execute("SELECT library_id, COUNT(*) FROM assets GROUP BY library_id"))
        found = []
        with self.conn:
            for lib in libs:        # a copy whose main one is gone or was emptied
                if lib.get("mirror_of") and not counts.get(lib["mirror_of"]):
                    self._set_mirror(lib["id"], None)
                    lib["mirror_of"] = None
            free = [l for l in libs if not l.get("mirror_of") and counts.get(l["id"], 0) >= 20]
            free.sort(key=lambda l: (is_network_path(l["path"]), l["id"]))
            paths: dict[int, set] = {}
            mains: list[dict] = []
            for lib in free:
                n = counts[lib["id"]]
                hit = None
                for m in mains:
                    if abs(counts[m["id"]] - n) > 0.05 * max(n, counts[m["id"]]):
                        continue
                    a = paths.get(m["id"]) or paths.setdefault(m["id"], self._rel_paths(m))
                    b = paths.get(lib["id"]) or paths.setdefault(lib["id"], self._rel_paths(lib))
                    if len(a & b) >= 0.95 * min(len(a), len(b)):
                        hit = m
                        break
                if hit is None:
                    mains.append(lib)
                    continue
                self._set_mirror(lib["id"], hit["id"])
                found.append((lib["path"], hit["path"]))
        return found

    def set_main_library(self, lib_id: int) -> None:
        """Show this copy and hide the one that was the main copy until now."""
        row = self.conn.execute("SELECT mirror_of FROM libraries WHERE id=?", (lib_id,)).fetchone()
        if not row or not row[0]:
            return
        old = row[0]
        with self.conn:
            others = [r[0] for r in self.conn.execute(
                "SELECT id FROM libraries WHERE mirror_of=? AND id<>?", (old, lib_id))]
            self._set_mirror(lib_id, None)
            for o in others + [old]:
                self._set_mirror(o, lib_id)

    def files_moved(self, pairs) -> set[str]:
        """The user's marks, tags and collections go along with files that got another place or name: an item is known
        by its file. ``pairs``: (old file, new file). Returns the new ids."""
        ids = [(item_id(new), item_id(old)) for old, new in pairs]
        with self.conn:
            for table in ("user_data", "collection_items"):
                self.conn.executemany("UPDATE OR REPLACE %s SET asset_id=? WHERE asset_id=?" % table, ids)
        self.gone |= {old for _new, old in ids}
        self.gone -= {new for new, _old in ids}
        return {new for new, _old in ids}

    def files_in(self, folder: str) -> list[tuple[str, str]]:
        """(id, main file) of all items in a folder and below it."""
        cond, args = self._inside(folder.rstrip("\\/"))
        return [tuple(r) for r in self.conn.execute("SELECT id, primary_path FROM assets WHERE " + cond, args)]

    def mirror_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM assets WHERE library_id IN "
                                 "(SELECT id FROM libraries WHERE mirror_of IS NOT NULL)").fetchone()[0]

    def libraries(self) -> list[sqlite3.Row]:
        gone = self.removing()
        return [r for r in self.conn.execute("SELECT * FROM libraries ORDER BY name COLLATE NOCASE")
                if r["id"] not in gone]

    # ------------------------------------------------------------ assets
    def add_early(self, lib_id: int, assets: Iterable[Asset], expected=()) -> int:
        """Put new main items (clothing, hair, props, pictures...) in the library while the scan still goes through
        the rest; replace_library_assets gives them their final name and product afterwards. Styles and poses wait
        for that: which item they belong to is not known yet, except those in ``expected`` (ids of items that were
        only renamed or moved). Returns how many were added."""
        from . import bases, parts
        from .adult import mark
        self._early = {}
        assets = list(assets)
        lib = self.conn.execute("SELECT path, mirror_of FROM libraries WHERE id=?", (lib_id,)).fetchone()
        if not lib or lib["mirror_of"]:         # a copy of another library is hidden as a whole
            return 0
        waits = set(bases.NOT_LOADERS + parts.STYLES + parts.POSES + parts.HELPERS)
        new = {}
        for a in assets:
            if a.id in expected or not a.meta.get("copy_of") and a.type != "material" and not (
                    a.type == "daz" and a.subtype in waits):
                new.setdefault(a.id, a)
        for part in _chunks(list(new), 500):
            for r in self.conn.execute("SELECT id FROM assets WHERE id IN (%s)" % ",".join("?" * len(part)), part):
                del new[r[0]]
        if not new:
            return 0
        # 18+ is known before they show: from everything in the changed folders and what was around them already
        places = self._adult_places(lib_id, lib["path"], {a.dir for a in new.values()})
        if places is None:
            return 0
        n = len(lib["path"].rstrip("\\/")) + 1
        around = {r[0]: (r[0], (r[1] or "")[n:]) + tuple(r)[2:8] for r in self._adult_rows(lib_id, places)}
        for a in assets:
            around[a.id] = (a.id, a.primary[n:], a.name, a.subtype) + tuple(
                a.meta.get(k) for k in ("product", "store", "smart", "category"))
        adult = mark(list(around.values()))
        now = time.time()
        with self.conn:
            self.conn.executemany(
                "INSERT INTO assets (id, library_id, type, subtype, name, dir, primary_path, files, maps, formats, "
                "exts, preview, resolution, size, mtime, meta, added, adult) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(i, lib_id) + _body(a, json.dumps(a.formats)) + (now, 1 if i in adult else 0) for i, a in new.items()])
            tags = {r[0]: _fts_tags(r[1], r[2]) for r in self.conn.execute(
                "SELECT asset_id, tags, note FROM user_data") if r[0] in new}
            self.conn.executemany("INSERT INTO assets_fts VALUES (?,?,?,?,?)", [
                (i, a.name, _fts_words(a.subtype, a.meta, a.name, a.dir), a.dir, tags.get(i, "")) for i, a in new.items()])
            self._hide_new(set(new))
            self.conn.execute("UPDATE libraries SET last_scan=? WHERE id=?", (now, lib_id))
        self._early = {i: (a.primary, a.type) for i, a in new.items()}
        return len(new)

    def replace_library_assets(self, lib_id: int, assets: Iterable[Asset], quick: bool = False,
                               unread: Iterable[str] = (), failed=frozenset()) -> int:
        """Swap a library's assets for a fresh scan result (user data is kept).

        Only rows that really changed are written, so rescanning a 250,000-item
        library that barely changed takes a few seconds instead of a minute. ``quick``: after a scan of a few
        folders, look for adult content only near the items that changed. ``unread``: folders and ``failed``: files
        that could not be opened; what was known of them stays."""
        now = time.time()
        old: dict[str, tuple] = {}
        for r in self.conn.execute(
                "SELECT id, type, subtype, name, dir, primary_path, files, maps, formats, exts, "
                "preview, resolution, size, mtime, meta, added FROM assets WHERE library_id=?", (lib_id,)):
            old[r[0]] = tuple(r)[1:]
        tags = None
        rows, fts, changed = [], [], []
        seen = set()
        copies = []
        kinds: dict[tuple, str] = {}             # few different lists of formats: written out once each
        for a in assets:
            aid = a.id
            if aid in seen:
                continue
            seen.add(aid)
            if a.meta.get("copy_of"):
                copies.append(aid)
            formats = kinds.get(tuple(a.formats))
            if formats is None:
                formats = kinds[tuple(a.formats)] = json.dumps(a.formats)
            prev = old.get(aid)
            if failed and prev is not None and a.primary in failed:
                continue
            body = _body(a, formats)
            if prev is not None and prev[:-1] == body:
                continue
            if tags is None:
                tags = {r[0]: _fts_tags(r[1], r[2]) for r in self.conn.execute(
                    "SELECT asset_id, tags, note FROM user_data")}
            if prev is not None:
                changed.append((aid,))
                if len(self.diff_samples) < 3 and aid not in self._early:      # for the log: what a rescan saw differently
                    cols = ("type", "subtype", "name", "dir", "primary", "files", "maps", "formats",
                            "exts", "preview", "resolution", "size", "mtime", "meta")
                    self.diff_samples.append("%s (%s)" % (a.primary, ", ".join(
                        c for c, x, y in zip(cols, prev, body) if x != y)))
                if prev[9] != a.preview:
                    self.picture_changed.add(aid)      # its cached thumbnail is out of date
            rows.append((aid, lib_id) + body + (prev[-1] if prev is not None else now,))
            fts.append((aid, a.name, _fts_words(a.subtype, a.meta, a.name, a.dir), a.dir, tags.get(aid, "")))
        gone = [(i,) for i in old if i not in seen]
        if unread and gone:
            below = tuple(os.path.normcase(os.path.join(d, "")) for d in unread)
            kept_back = {i for i, in gone if os.path.normcase(os.path.join(old[i][3], "")).startswith(below)}
            gone = [g for g in gone if g[0] not in kept_back]
            seen |= kept_back
            copies += [r[0] for r in self.conn.execute("SELECT asset_id FROM asset_copies WHERE library_id=?", (lib_id,))
                       if r[0] in kept_back]
        # In short steps: a star or a tag set in the window meanwhile gets its turn. In one go a big scan
        # held the database for longer than the window waits (5 s), and that change was lost.
        # Each step leaves its items complete, so if the app closes halfway the next scan writes the rest.
        words = self._word_rows(gone + changed)
        steps = [(gone[i:i + 500], ()) for i in range(0, len(gone), 500)]
        steps += [((), range(i, min(i + 500, len(rows)))) for i in range(0, len(rows), 500)]
        for first, (out, part) in self._short_writes(steps):
            if first:
                self.conn.execute("UPDATE libraries SET last_scan=? WHERE id=?", (now, lib_id))
            self.conn.executemany("DELETE FROM assets_fts WHERE rowid=? AND id=?", [
                (words[i], i) for i in [x[0] for x in out] + [rows[k][0] for k in part] if i in words])
            self.conn.executemany("DELETE FROM assets WHERE id=?", out)
            self.conn.executemany(
                "INSERT OR REPLACE INTO assets (id, library_id, type, subtype, name, dir, primary_path, "
                "files, maps, formats, exts, preview, resolution, size, mtime, meta, added) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rows[k] for k in part])
            self.conn.executemany("INSERT INTO assets_fts VALUES (?,?,?,?,?)", [fts[k] for k in part])
            self._hide_new({rows[k][0] for k in part if rows[k][0] not in old})
        with self.conn:
            if tags is not None:       # tagged while this was being written: the words above are the old ones
                mine = {x[0] for x in rows}
                self._index_again([(r[0],) for r in self.conn.execute(
                    "SELECT asset_id, tags, note FROM user_data").fetchall()
                    if r[0] in mine and _fts_tags(r[1], r[2]) != tags.get(r[0], "")])
            had = {r[0] for r in self.conn.execute(
                "SELECT asset_id FROM asset_copies WHERE library_id=?", (lib_id,))}
            if self.conn.execute("SELECT mirror_of FROM libraries WHERE id=?", (lib_id,)).fetchone()[0]:
                copies = list(seen)             # a copy of another library stays hidden as a whole
            # The saved counts and sort orders are good until this date moves (_stamp): leave it
            # after a scan that found nothing, or the window works them all out again (seconds).
            self.conn.execute("UPDATE libraries SET last_scan=? WHERE id=? AND (? OR last_scan IS NULL)",
                              (now, lib_id, bool(rows or gone or had != set(copies))))
            if had != set(copies):
                self.conn.execute("DELETE FROM asset_copies WHERE library_id=?", (lib_id,))
                self.conn.executemany("INSERT OR REPLACE INTO asset_copies VALUES (?,?)",
                                      [(i, lib_id) for i in copies])
        for i, in gone + changed:
            self._json_cache.pop(i, None)
        early, self._early = self._early, {}
        written = {r[0] for r in rows}
        kept = [(i, p, t) for i, (p, t) in early.items() if i in seen and i not in written]     # right at once
        self.last_diff = len(rows) + len(gone) + len(kept)      # 0: the scan found nothing new
        # DAZ items that came in since the last scan; a library that is read for the first time has none
        self.new_daz = [r[6] for r in rows if (r[0] not in old or r[0] in early) and r[2] == "daz"] if old else []
        self.new_daz += [p for _i, p, t in kept if t == "daz"]
        self.mark_adult(lib_id, {x[5] for x in rows} | {old[i][3] for i, in gone + changed} | {old[k[0]][3] for k in kept} if quick else None)
        return len(seen)

    def _word_rows(self, ids) -> dict[str, int]:
        """Where the search words of these items are: looked up once, as each look goes through all of them."""
        if not ids:
            return {}
        with self.conn:
            self.conn.execute("CREATE TEMP TABLE IF NOT EXISTS _gone(id TEXT PRIMARY KEY)")
            self.conn.execute("DELETE FROM _gone")
            self.conn.executemany("INSERT OR IGNORE INTO _gone VALUES (?)", ids)
        return {i: n for n, i in self.conn.execute(
            "SELECT rowid, id FROM assets_fts WHERE id IN (SELECT id FROM _gone)")}

    def _short_writes(self, steps, hold: float = 0.4, pause: float = 0.12):
        """Go through ``steps`` and save every ``hold`` seconds. SQLite looks again every 0.1 s when somebody
        waits, so the pause has to be a little longer than that."""
        since, first = time.time(), True
        try:
            for n, step in enumerate(steps):
                yield first, step
                first = False
                if time.time() - since > hold and n + 1 < len(steps):
                    self.conn.commit()
                    time.sleep(pause)
                    since = time.time()
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def _adult_places(self, lib_id: int, root: str, dirs) -> list[tuple[str, list]] | None:
        """Conditions for all items that share a product or vendor folder with these folders (adult.mark()
        starts at four levels down). None: too many, look at the whole library."""
        out = set()
        for d in dirs:
            parts = [x for x in re.split(r"[\\/]", d[len(root.rstrip("\\/")):]) if x]
            end = len(d)
            for _x in parts[4:]:
                end = max(d.rfind("\\", 0, end), d.rfind("/", 0, end))
            out.add((d[:end], len(parts) >= 4))
        if len(out) > 40:
            return None
        ranges = []
        for d, deep in sorted(out):
            sep = "\\" if "\\" in d else "/"
            if not deep:
                ranges.append((" AND dir = ?", [d]))
                continue
            ranges.append((" AND (dir = ? OR (dir > ? AND dir < ?))", [d, d + sep, d + chr(ord(sep) + 1)]))
        return ranges

    def _adult_rows(self, lib_id: int, places):
        """What adult.mark() wants to know of the items in these places, and their mark now."""
        for where, args in places:
            yield from self.conn.execute(
                "SELECT id, primary_path, name, subtype, json_extract(meta, '$.product'), "
                "json_extract(meta, '$.store'), json_extract(meta, '$.smart'), "
                "json_extract(meta, '$.category'), adult FROM assets WHERE library_id=?" + where, [lib_id] + args)

    def mark_adult(self, lib_id: int, dirs=None) -> int:
        """Work out which items of a library are adult content (see adult.py). Kept apart
        from the scan result, so it never counts as a change. Returns how many are.
        ``dirs``: only items in these folders changed, so only their surroundings are looked at."""
        from .adult import mark
        lib = self.conn.execute("SELECT path FROM libraries WHERE id=?", (lib_id,)).fetchone()
        n = len((lib["path"] if lib else "").rstrip("\\/")) + 1
        items, was = [], {}
        places = self._adult_places(lib_id, lib["path"], dirs) if lib and dirs is not None else None
        for r in self._adult_rows(lib_id, [("", [])] if places is None else places):
            if r[0] not in was:
                items.append((r[0], (r[1] or "")[n:]) + tuple(r)[2:8])
                was[r[0]] = 1 if r[8] else 0
        adult = mark(items)
        diff = [(1 if i in adult else 0, i) for i, w in was.items() if w != (1 if i in adult else 0)]
        if diff:
            with self.conn:
                self.conn.executemany("UPDATE assets SET adult=? WHERE id=?", diff)
                self.conn.execute("UPDATE libraries SET last_scan=? WHERE id=?", (time.time(), lib_id))
            self._stamp_now = ""
        # a copy of this library (same files on a server) is not scanned again: mark it here
        for (mid,) in self.conn.execute("SELECT id FROM libraries WHERE mirror_of=?", (lib_id,)).fetchall():
            self.mark_adult(mid)
        return len(adult)

    # ---- undo: what the user had set on some items, to put it back
    LISTS = ("in_design", "in_tailor")
    _OWN = ("favorite", "tags", "rating", "adult", "miss_ok", "hidden") + LISTS

    def user_state(self, asset_ids) -> dict:
        """The user's marks, tags and collections of these items as they are now."""
        asset_ids = list(asset_ids)
        ids = json.dumps(asset_ids)
        inside = "asset_id IN (SELECT value FROM json_each(?))"
        same: dict = {}         # most items have the same marks: those are kept once, also for a whole library
        rows = {r[0]: same.setdefault(tuple(r)[1:], tuple(r)[1:]) for r in self.conn.execute(
            "SELECT asset_id, %s FROM user_data WHERE %s" % (", ".join(self._OWN), inside), (ids,))}
        new = (0, "", 0, None, 0, 0, None, None)
        return {"rows": {i: rows.get(i, new) for i in asset_ids}, "dirs": self.hidden_dirs(),
                "colls": [tuple(r) for r in self.conn.execute(
                    "SELECT collection_id, asset_id, added FROM collection_items WHERE " + inside, (ids,))]}

    def put_back(self, state: dict) -> None:
        """Set everything back to a user_state(). Notes and the date of the last use are left alone."""
        ids = [(i,) for i in state["rows"]]
        now = self.user_state(state["rows"])["rows"]
        tags, hidden = self._OWN.index("tags"), self._OWN.index("hidden")
        words = [(i,) for i, v in state["rows"].items() if (v[tags] or "") != (now[i][tags] or "")]
        changed = {i: v for i, v in state["rows"].items() if v != now[i]}
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO user_data(asset_id) VALUES (?)", [(i,) for i in changed])
            self.conn.executemany("UPDATE user_data SET %s WHERE asset_id=?" % ", ".join(c + "=?" for c in self._OWN),
                                  [(*v, i) for i, v in changed.items()])
            self.conn.executemany("DELETE FROM collection_items WHERE asset_id=?", ids)
            self.conn.executemany("INSERT OR IGNORE INTO collection_items SELECT ?,?,? "
                                  "WHERE EXISTS (SELECT 1 FROM collections WHERE id=?)",
                                  [(*c, c[0]) for c in state["colls"]])
            self.conn.execute("DELETE FROM hidden_dirs")
            self.conn.executemany("INSERT INTO hidden_dirs VALUES (?)", [(d,) for d in state["dirs"]])
            if any(bool(v[hidden]) != bool(now[i][hidden]) for i, v in state["rows"].items()):
                self.conn.execute("DELETE FROM count_cache WHERE key LIKE 'cards-%'")
            if words:                       # finding them in the search index takes a second
                self._index_again(words)

    def set_adult(self, asset_ids, adult: bool | None) -> None:
        """The user's own word on an item: adult, not adult, or None for the app's guess."""
        with self.conn:
            self._set_own("adult", asset_ids, None if adult is None else int(bool(adult)))

    def set_mark(self, asset_ids, mark: str, on: bool) -> None:
        """"miss_ok": the user says nothing is missing. "hidden": kept out of the library view."""
        if mark not in ("miss_ok", "hidden"):
            raise ValueError(mark)
        with self.conn:
            self._set_own(mark, asset_ids, int(on))
            if mark == "hidden" and not on:
                self._forget_hidden_dirs(asset_ids)
            if mark == "hidden":            # product cards without the items hidden before
                self.conn.execute("DELETE FROM count_cache WHERE key LIKE 'cards-%'")

    @staticmethod
    def _inside(d: str) -> tuple[str, list]:
        """The condition for a folder with everything below it."""
        sep = "\\" if "\\" in d else "/"
        return "(dir = ? OR (dir > ? AND dir < ?))", [d, d + sep, d + chr(ord(sep) + 1)]

    def hidden_dirs(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT dir FROM hidden_dirs ORDER BY dir")]

    def hide_dir(self, d: str) -> list[str]:
        """Take a folder out of the view, with what gets added to it later. Returns the items it hid."""
        cond, args = self._inside(d)
        had = self.marked_ids("hidden")
        ids = [r[0] for r in self.conn.execute("SELECT id FROM assets WHERE " + cond, args) if r[0] not in had]
        self.set_mark(ids, "hidden", True)
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO hidden_dirs VALUES (?)", (d,))
        return ids

    def _forget_hidden_dirs(self, asset_ids) -> None:
        """An item is back in the view: the folders around it no longer hide what is added."""
        dirs = self.hidden_dirs()
        for aid in asset_ids if dirs else ():
            r = self.conn.execute("SELECT dir FROM assets WHERE id=?", (aid,)).fetchone()
            for d in [d for d in dirs if r and (r[0] == d or r[0].startswith((d + "/", d + "\\")))]:
                self.conn.execute("DELETE FROM hidden_dirs WHERE dir=?", (d,))
                dirs.remove(d)

    def _hide_new(self, ids) -> None:
        """Items a scan found for the first time, in a folder the user took out of the view."""
        for d in self.hidden_dirs() if ids else ():
            cond, args = self._inside(d)
            for (aid,) in self.conn.execute("SELECT id FROM assets WHERE " + cond, args).fetchall():
                if aid in ids:
                    self._ensure_user(aid)
                    self.conn.execute("UPDATE user_data SET hidden=1 WHERE asset_id=?", (aid,))

    def marked_ids(self, mark: str, asset_ids=None) -> set:
        """Items with a mark of set_mark()."""
        if mark not in ("miss_ok", "hidden"):
            raise ValueError(mark)
        sql = "SELECT asset_id FROM user_data WHERE %s = 1" % mark
        if asset_ids is not None and len(asset_ids) <= 2000:
            return {r[0] for r in self.conn.execute(sql + " AND asset_id IN (SELECT value FROM json_each(?))",
                                                   (json.dumps(list(asset_ids)),))}
        ids = {r[0] for r in self.conn.execute(sql)}
        return ids if asset_ids is None else ids.intersection(asset_ids)

    def set_listed(self, asset_ids, which: str, on: bool) -> None:
        """Put items in the list of the Design or Tailor tab (``which``: one of LISTS), or take them out of it."""
        if which not in self.LISTS:
            raise ValueError(which)
        with self.conn:
            for aid in asset_ids:
                self._ensure_user(aid)
                self.conn.execute("UPDATE user_data SET %s=? WHERE asset_id=?" % which, (int(on), aid))

    def listed(self, which: str) -> dict:
        """{id: True for put in, False for taken out} of what the user changed with set_listed()."""
        if which not in self.LISTS:
            raise ValueError(which)
        return {r[0]: bool(r[1]) for r in self.conn.execute(
            "SELECT asset_id, %s FROM user_data WHERE %s IS NOT NULL" % (which, which))}

    def adult_ids(self) -> set:
        """Ids of all adult items (the app's guess, overruled by the user's own marks)."""
        ids = {r[0] for r in self.conn.execute("SELECT id FROM assets WHERE adult = 1")}
        for i, own in self.conn.execute("SELECT u.asset_id, u.adult FROM user_data u JOIN assets a ON a.id = u.asset_id "
                                        "WHERE u.adult IS NOT NULL").fetchall():
            (ids.add if own == 1 else ids.discard)(i)
        return ids

    def adult_count(self) -> int:
        return len(self.adult_ids())

    def _parsed(self, r: sqlite3.Row):
        """JSON columns, decoded once per asset version (refreshes re-use them)."""
        key = (r["files"], r["maps"], r["formats"], r["meta"])
        hit = self._json_cache.get(r["id"])
        if hit is not None and hit[0] == key:
            return hit[1]
        val = (_decoded(key[0]) if key[0] else [], _decoded(key[1]) if key[1] else {},
               _decoded(key[2]) if key[2] else [], _decoded(key[3]) if key[3] else {})
        if len(self._json_cache) > 60000:      # huge libraries: don't keep every row forever
            self._json_cache.clear()
        self._json_cache[r["id"]] = (key, val)
        return val

    def _row(self, r: sqlite3.Row) -> Row:
        files, maps, formats, meta = self._parsed(r)
        return Row(
            id=r["id"], library_id=r["library_id"], type=r["type"], subtype=r["subtype"] or "",
            name=r["name"], dir=r["dir"], primary_path=r["primary_path"],
            files=files, maps=maps,
            formats=formats, exts=(r["exts"] or "").split(),
            preview=r["preview"], resolution=r["resolution"] or "", size=r["size"] or 0,
            mtime=r["mtime"] or 0, meta=meta,
            favorite=bool(r["favorite"]), tags=r["tags"] or "",
            rating=(r["rating"] if "rating" in r.keys() else 0) or 0)

    def search(self, text: str = "", types: Iterable[str] | None = None,
               subtype: str | None = None, ext: str | None = None,
               library_id: int | None = None, favorites: bool = False,
               sort: str = "name", limit: int = 1000000, collection_id: int | None = None,
               dir_prefix: str | None = None, tileable: bool | None = None,
               works_with: str | None = None, figure: str | None = None,
               lazy: bool = False, hide_copies: bool = False,
               adult: str | None = None, picture_fix: str | None = None,
               missing: str | None = None, with_hidden: bool = False, length: str | None = None) -> list[Row]:
        """Search the index. ``text`` understands the Pro Search syntax (see query.py).

        ``length``: "2-10", "-2" or "10-", the seconds that an animation lasts.
        ``lazy=True`` returns a list-like :class:`LazyRows` that only loads the rows
        that are looked at, which keeps a 250,000-item library instant to browse."""
        q = parse_query(text)
        # taken out at the end, so the sorted list of the whole library stays usable
        hidden = set() if with_hidden else set(self.gone) if q.hidden else self.marked_ids("hidden") | self.gone
        sql = ["SELECT a.*, u.favorite, u.tags, u.rating FROM assets a "
               "LEFT JOIN user_data u ON u.asset_id = a.id"]
        where, args = [], []
        sets = []           # for conditions that are a plain list of ids: what makes it. With only such conditions
        #                     the lists are laid over each other, which is much faster than looking up each item
        nots = []           # the same for what must not be in the list
        match = "SELECT group_concat(id, ' ') FROM assets_fts WHERE assets_fts MATCH ?"
        plain = q.words
        named = spelling.figure(plain) if self.fuzzy else None
        if named:                               # "g9 hair", "genesis 8 female dress"
            where.append(self._FOR_FIGURE)
            args += self._of_figure(named)
            sets.append(lambda: self._ids_of_figure(named))
            plain = named[2]
        words = spelling.expand(plain, self.fuzzy)
        typed = self._typed_kinds(plain)
        if typed:
            where.append("a.id IN (%s)" % typed[0])
            args += typed[1]
            sets.append(lambda: self._ids_from("SELECT group_concat(id, ' ') FROM (%s)" % typed[0], typed[1]))
            words = ""
        terms = ([words] if words else []) + ['"%s"' % p.replace('"', "") for p in q.phrases]
        for group in q.either:                  # "bikini or swimsuit"
            some = [t for t in ('"%s"' % w.replace('"', "") if " " in w else spelling.expand([w], self.fuzzy)
                                for w in group) if t]
            figs = [f for f in map(spelling.figure, ([w] for w in group)) if f and not f[2]] if self.fuzzy else []
            if figs:                            # "g8f or g9"
                where.append("(a.id IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?) OR %s)" % " OR ".join([self._FOR_FIGURE] * len(figs)))
                args.append(" OR ".join("(%s)" % t for t in some))
                for f in figs:
                    args += self._of_figure(f)
            elif some:
                terms.append("(%s)" % " OR ".join("(%s)" % t for t in some))
        if terms:
            where.append("a.id IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?)")
            args.append(" AND ".join(terms))
            sets.append(lambda: self._ids_from(match, [" AND ".join(terms)]))
        no = {w: spelling.figure([w]) for w in q.exclude} if self.fuzzy else {}
        ex = fts_terms([w for w in q.exclude if not no.get(w)])
        for f in no.values():                   # -g9
            if f:
                where.append("NOT " + self._FOR_FIGURE)
                args += self._of_figure(f)
                nots.append(lambda f=f: self._ids_of_figure(f))
        if ex:
            where.append("a.id NOT IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?)")
            args.append(" OR ".join(ex))
            nots.append(lambda: self._ids_from(match, [" OR ".join(ex)]))
        for x in q.without:                     # -cat:pose, -in:Downloads: whatever that finds stays out
            out = self.search(x, sort=sort if sort in ("name", "added") else "name", lazy=True, hide_copies=hide_copies, with_hidden=True).ids
            where.append("a.id NOT IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(out))
            nots.append(lambda out=out: set(out))
        adult, missing = q.adult or adult, q.missing or missing
        types = list(types or []) + q.types
        if types:
            where.append("a.type IN (%s)" % ",".join("?" * len(types)))
            args += types
            sets.append(lambda: self._ids_where("type", types))
        subs = ([subtype] if subtype else []) + q.subtypes
        if subs:
            from . import kinds
            some = []
            for x in subs:              # with what other makers filed elsewhere: an animation saved as "properties"
                name, more = kinds.full_name(x), json.dumps(kinds.ids_for(self, x))
                if name:                # exactly that one: "Prop" is not "Properties Preset"
                    some.append("a.id IN (SELECT id FROM assets WHERE subtype = ? UNION ALL SELECT value FROM json_each(?))")
                    args += [name, more]
                else:
                    some.append("a.subtype LIKE ? OR json_extract(a.meta, '$.category') LIKE ? "
                                "OR a.id IN (SELECT value FROM json_each(?))")
                    args += ["%" + x + "%"] * 2 + [more]
            where.append("(" + " OR ".join(some) + ")")
            names = [kinds.full_name(x) for x in subs]
            if all(names):
                sets.append(lambda: self._ids_where("subtype", names).union(*(kinds.ids_for(self, x) for x in names)))
        exts = ([ext] if ext else []) + q.exts
        if exts:
            where.append("(" + " OR ".join("(' ' || a.exts || ' ') LIKE ?" for _ in exts) + ")")
            args += ["% " + e.lower() + " %" for e in exts]
        if q.resolutions:   # an asset can hold several sets: "1K, 2K, 4K"
            where.append("(" + " OR ".join(
                "(',' || REPLACE(UPPER(a.resolution), ' ', '') || ',') LIKE ?"
                for _ in q.resolutions) + ")")
            args += ["%," + r.upper() + ",%" for r in q.resolutions]
        ww = q.works_with or works_with
        if ww:
            where.append(WORKS_WITH_SQL[ww])
        if adult in ("hide", "only"):     # None shows everything
            # the user's own mark counts first. By id, so no item has to be read for it
            where.append("a.id %s (SELECT asset_id FROM user_data WHERE adult = 1 UNION ALL SELECT id FROM assets WHERE "
                         "adult = 1 AND id NOT IN (SELECT asset_id FROM user_data WHERE adult = 0))"
                         % ("IN" if adult == "only" else "NOT IN"))
            sets.append(None)           # done below: it can leave items out as well
        tile = q.tileable if q.tileable is not None else tileable
        if tile is not None:
            where.append("a.id IN (SELECT asset_id FROM asset_props WHERE tileable = ?)")
            args.append(1 if tile else 0)
        for t in q.tags:
            any_of = [x.strip().lower() for x in t.split(",") if x.strip()]     # tag:hero,villain
            if any_of:
                where.append("(%s)" % " OR ".join(
                    ["(',' || REPLACE(LOWER(u.tags), ', ', ',') || ',') LIKE ?"] * len(any_of)))
                args += ["%," + x + "%" for x in any_of]
        for au in q.authors:
            where.append(self._AUTHOR + " LIKE ?")
            args.append("%" + au.lower() + "%")
        for x in q.makers:              # as its files say, or by the folder that makers put their things in
            where.append("(%s LIKE ? OR LOWER(json_extract(a.meta, '$.store')) LIKE ? "
                         "OR REPLACE(LOWER(a.dir), '\\', '/') LIKE ?)" % self._AUTHOR)
            args += ["%" + x.lower() + "%"] * 2 + ["%/" + x.lower() + "%"]
        for pth in q.paths:
            where.append("LOWER(a.dir) LIKE ?")
            args.append("%" + pth.lower() + "%")
        for m in q.has_maps:
            where.append("a.maps LIKE ?")
            args.append('%"' + m + '":%')
        for c in q.collections:
            where.append("a.id IN (SELECT ci.asset_id FROM collection_items ci JOIN collections c "
                         "ON c.id = ci.collection_id WHERE LOWER(c.name) LIKE ?)")
            args.append("%" + c.lower() + "%")
        if q.min_size is not None:
            where.append("a.size >= ?")
            args.append(q.min_size)
        if q.max_size is not None:
            where.append("a.size <= ?")
            args.append(q.max_size)
        if (q.min_memory, q.max_memory) != (None, None):
            where.append("a.id IN (SELECT asset_id FROM asset_memory WHERE bytes > 0 AND bytes >= ? AND bytes <= ?)")
            args += [q.min_memory or 0, 2 ** 62 if q.max_memory is None else q.max_memory]
        spans = [(q.min_length, q.max_length)] if (q.min_length, q.max_length) != (None, None) else []
        if length:
            spans.append(tuple(float(x) if x else None for x in length.split("-")))
        for low, high in spans:
            where.append("a.id IN (SELECT asset_id FROM asset_motion WHERE seconds > 0 AND seconds >= ? AND seconds <= ?)")
            args += [low or 0, 1e9 if high is None else high]
        if q.newer_than is not None:
            where.append("a.mtime >= ?")
            args.append(time.time() - q.newer_than)
        if q.added_within is not None:
            where.append("a.added >= ?")
            args.append(time.time() - q.added_within)
        if q.used_within is not None:
            where.append("u.last_used >= ?")
            args.append(time.time() - q.used_within)
        if q.unused:
            where.append("COALESCE(u.last_used, 0) = 0")
        for nt in q.notes:
            where.append("COALESCE(u.note, '') != '' AND instr(LOWER(u.note), ?) > 0" if nt
                         else "COALESCE(u.note, '') != ''")
            args += [nt.lower()] if nt else []
        if q.older_than is not None:
            where.append("a.mtime <= ?")
            args.append(time.time() - q.older_than)
        if library_id:
            where.append("a.library_id = ?")
            args.append(library_id)
        if dir_prefix:
            # Everything below a folder starts with its name and a slash, so it lies between that and the next character.
            # In parts, not with OR: only then SQLite goes straight to them with ix_assets_bydir.
            below = "SELECT id FROM assets WHERE dir COLLATE NOCASE > ? AND dir COLLATE NOCASE < ?"
            in_folder = "SELECT id FROM assets WHERE dir = ? COLLATE NOCASE UNION ALL %s UNION ALL %s" % (below, below)
            folder_args = [dir_prefix] + [dir_prefix + c for c in ("/", "0", "\\", "]")]
            where.append("a.id IN (" + in_folder + ")")
            args += folder_args
            sets.append(lambda: self._ids_from("SELECT group_concat(id, ' ') FROM (" + in_folder + ")", folder_args))
        if collection_id:
            where.append("a.id IN (SELECT asset_id FROM collection_items WHERE collection_id=?)")
            args.append(collection_id)
        own = "(SELECT asset_id FROM user_data WHERE miss_ok = 1)"
        if missing == "only":                   # checked DAZ items with / without missing files
            where.append("a.id IN (SELECT asset_id FROM missing_files WHERE n > 0) AND a.id NOT IN " + own)
            sets.append(lambda: self._ids_from("SELECT group_concat(asset_id, ' ') FROM missing_files WHERE n > 0 AND asset_id NOT IN " + own))
        elif missing == "complete":
            where.append("(a.id IN (SELECT asset_id FROM missing_files WHERE n = 0) OR a.id IN %s)" % own)
            sets.append(lambda: self._ids_from("SELECT group_concat(asset_id, ' ') FROM (SELECT asset_id FROM missing_files WHERE n = 0 UNION ALL %s)" % own[1:-1]))
        elif missing == "own":                  # taken off the missing files by the user
            where.append("a.id IN " + own)
        if q.hidden:
            where.append("a.id IN (SELECT asset_id FROM user_data WHERE hidden = 1)")
        if q.picked:
            where.append("a.id IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(list(self.picked)))
        if picture_fix:        # "open": still to do or failed, "done": has a fixed picture
            where.append("a.id IN (SELECT asset_id FROM picture_fixes WHERE state %s 'done')"
                         % ("=" if picture_fix == "done" else "<>"))
        if q.min_rating:
            where.append("COALESCE(u.rating, 0) >= ?")
            args.append(q.min_rating)
        figs = list(q.figures)
        if figure and figure.startswith("gender:"):
            q.genders.append(figure[7:])
        elif figure and spelling.wearable_by(figure):        # "Fits" above the list: with what it can wear of others
            q.fits.append(spelling.wearable_by(figure))
        elif figure:
            where.append("json_extract(a.meta, '$.figure') = ?")
            args.append(figure)
            sets.append(lambda: self._ids_where("json_extract(meta, '$.figure')", [figure]))
        for gd in q.genders:
            where.append("LOWER(json_extract(a.meta, '$.gender')) = ?")
            args.append(gd.lower())
            sets.append(lambda gd=gd: self._ids_with("gender", lambda x: x.lower() == gd.lower()))
        for worn in q.fits:
            where.append("json_extract(a.meta, '$.figure') IN (%s)" % ",".join("?" * len(worn)))
            args += worn
            sets.append(lambda worn=worn: self._ids_where("json_extract(meta, '$.figure')", worn))
        from .dazmeta import figure_from_text
        for f in figs:
            canon = figure_from_text(f)          # g9, g8f, genesis9, "genesis 8 female"...
            if canon and (canon.endswith(("Female", "Male")) or canon == "Genesis 9"):
                where.append("json_extract(a.meta, '$.figure') = ?")
                args.append(canon)
                sets.append(lambda canon=canon: self._ids_where("json_extract(meta, '$.figure')", [canon]))
            elif canon:                          # "genesis 8": both genders and 8.1
                where.append("json_extract(a.meta, '$.figure') LIKE ?")
                args.append(canon + "%")
                sets.append(lambda canon=canon: self._ids_with("figure", lambda x: x.lower().startswith(canon.lower())))
            else:
                where.append("LOWER(json_extract(a.meta, '$.figure')) LIKE ?")
                args.append("%" + f.lower() + "%")
        for pr in q.products:
            where.append("(LOWER(json_extract(a.meta, '$.product')) LIKE ? OR json_extract(a.meta, '$.sku') = ?)")
            args += ["%" + pr.lower() + "%", pr]
        for sm in q.smarts:
            where.append("(json_extract(a.meta, '$.smart') = ? COLLATE NOCASE "
                         "OR json_extract(a.meta, '$.smart') LIKE ? ESCAPE '\\')")
            args += [sm, sm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"]
        for st in q.stores:
            where.append("LOWER(json_extract(a.meta, '$.store')) LIKE ?")
            args.append("%" + st.lower() + "%")
        if favorites or q.favorite:
            where.append("u.favorite = 1")
        if q.copies is True:
            where.append("a.id IN (SELECT asset_id FROM asset_copies)")
        elif q.copies is False or (hide_copies and q.copies is None and not q.picked):
            where.append("a.id NOT IN (SELECT asset_id FROM asset_copies)")
        order = {"name": NAME_ORDER, "newest": "a.mtime DESC", "added": "a.added DESC, " + NAME_ORDER,
                 "random": "(a.rowid * %d + %d) %% 1000003" % self.shuffle,
                 "size": "a.size DESC", "type": "a.type, a.subtype, a.name COLLATE NOCASE",
                 "recent": "u.last_used DESC NULLS LAST, a.name",
                 "rating": "COALESCE(u.rating, 0) DESC, a.name COLLATE NOCASE",
                 "memory": "COALESCE((SELECT bytes FROM asset_memory m WHERE m.asset_id = a.id), 0) DESC, " + NAME_ORDER,
                 "product": "json_extract(a.meta, '$.product') IS NULL, "
                            "json_extract(a.meta, '$.product') COLLATE NOCASE, a.name COLLATE NOCASE"}.get(sort, "a.name")
        if q.color:
            sql = ["SELECT a.*, u.favorite, u.tags, u.rating, "
                   "((c.r-?)*(c.r-?)*2 + (c.g-?)*(c.g-?)*4 + (c.b-?)*(c.b-?)*3) AS cdist "
                   "FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id "
                   "JOIN asset_colors c ON c.asset_id = a.id"]
            r, g, b = q.color
            args = [r, r, g, g, b, b] + args
            where.append("cdist < 40000")
            order = "cdist"
        if q.like:
            from . import looks
            looks.ensure_tables(self)
            key = looks.list_name(q.like)
            where.append("a.id IN (SELECT asset_id FROM look_results WHERE name = ?)")
            args.append(key)
            order = "(SELECT pos FROM look_results k WHERE k.name = ? AND k.asset_id = a.id)"
            sort = "like"
        if not q.color and sort != "product":
            order += ", a.id"        # equal names, sizes or times: always in the same order
        if where:
            sql.append("WHERE " + " AND ".join(where))
        sql.append("ORDER BY " + order + " LIMIT ?")
        if q.like:
            args.append(key)
        args.append(limit)
        if lazy and not q.color:
            sql[0] = "SELECT a.id FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id"

            def run():
                # One result row for the whole list. Fetching row by row hands the
                # interpreter to a running scan after every row, and a search that takes
                # two seconds then took a minute.
                got = self.conn.execute("SELECT group_concat(id, ' ') FROM (%s)" % " ".join(sql),
                                        args).fetchone()[0]
                return got.split(" ") if got else []
            # The start view (everything, by name) is the same list until a scan writes
            # something, so it is kept like the sidebar counts instead of sorted again.
            by_adult = adult in ("hide", "only")
            plain = (len(where) == (1 if hide_copies and q.copies is None else 0) + by_adult
                     and len(args) == 1 and limit >= 1000000
                     and sort in ("name", "newest", "size", "type", "product"))
            key = "ids|%s|%d" % (sort, len(where) > by_adult)
            if by_adult:     # the user's own marks change this list without a scan
                key += "|%s|%s" % (adult, "-".join(str(x) for x in self.conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(adult), 0), COALESCE(SUM(rowid * (adult + 1)), 0) "
                    "FROM user_data WHERE adult IS NOT NULL").fetchone()))
            if plain:
                ids = self._cached(key, run)
                rows = LazyRows(self, [i for i in ids if i not in hidden] if hidden else ids)
                rows.everything = not by_adult
                return rows
            ids = None
            copies = int(hide_copies and q.copies is None and not q.picked)     # the list is without them already
            if sort != "like" and limit >= 1000000 and len(where) == len(sets) + len(nots) + copies and hide_copies == self.hide_copies \
                    and not self._stamp_now:
                full = self._newest_first() if sort == "added" else self._known("ids|%s|%d" % (sort, bool(hide_copies)))
                if full is not None:
                    keep = [make() for make in sets if make]
                    ids = [i for i in full if i in keep[0]] if keep else full
                    for more in keep[1:]:
                        ids = [i for i in ids if i in more]
                    for make in nots:
                        out = make()
                        ids = [i for i in ids if i not in out]
                    if by_adult:
                        marked = self.adult_ids()
                        ids = [i for i in ids if (i in marked) == (adult == "only")]
            if ids is None:
                ids = self._in_known_order(sort, where, args[:-1], limit)
            if ids is None:
                ids = run()
            return LazyRows(self, [i for i in ids if i not in hidden] if hidden else ids)
        return [self._row(r) for r in self.conn.execute(" ".join(sql), args) if r["id"] not in hidden]

    _AUTHOR = "LOWER(COALESCE(json_extract(a.meta, '$.author'), '') || ' ' || COALESCE(json_extract(a.meta, '$.artists'), ''))"

    # An item is for a figure, or its name or your tags say so. What its product is called only counts when the figure is
    # not known: "Curled Up Poses for Genesis 9 and 8 Female" holds both, and each pose is for one of them.
    _FOR_FIGURE = ("a.id IN (SELECT id FROM assets WHERE json_extract(meta, '$.figure') IN (SELECT value FROM json_each(?)) "
                   "UNION ALL SELECT id FROM assets_fts WHERE assets_fts MATCH ? "
                   "UNION ALL SELECT id FROM assets_fts WHERE assets_fts MATCH ? AND id IN "
                   "(SELECT id FROM assets WHERE json_extract(meta, '$.figure') IS NULL))")

    @staticmethod
    def _of_figure(named: tuple) -> list:
        """The arguments of _FOR_FIGURE for a spelling.figure()."""
        return [json.dumps(named[0]), "{name tags} : (%s)" % named[1], named[1]]

    def _ids_of_figure(self, named: tuple) -> set[str]:
        """What _FOR_FIGURE finds. In parts: SQLite looks each of 180,000 finds up again in the table. Kept until
        something is written, here or by another connection: while you type, each letter asks for it again."""
        state = (self.conn.execute("PRAGMA data_version").fetchone()[0], self.conn.total_changes)
        key = (tuple(named[0]), named[1])
        if self._figure_mem[0] != state:
            self._figure_mem = (state, {})
        kept = self._figure_mem[1]
        if key not in kept:
            kept[key] = self._read_figure(named)
        return kept[key]

    def _read_figure(self, named: tuple) -> set[str]:
        _names, words, all_ = self._of_figure(named)
        match = "SELECT group_concat(id, ' ') FROM assets_fts WHERE assets_fts MATCH ?"
        figure = "json_extract(meta, '$.figure')"
        unknown = self._ids_from("SELECT group_concat(id, ' ') FROM assets WHERE %s IS NULL" % figure)
        return self._ids_where(figure, named[0]) | self._ids_from(match, [words]) | (
            unknown & self._ids_from(match, [all_]) if unknown else set())

    def _ids_with(self, field: str, fits) -> set[str]:
        """Items whose 'figure' or 'gender' passes ``fits``."""
        column = "json_extract(meta, '$.%s')" % field
        names = [r[0] for r in self.conn.execute("SELECT DISTINCT %s FROM assets" % column) if r[0] and fits(r[0])]
        return self._ids_where(column, names) if names else set()

    def _ids_from(self, sql: str, args=()) -> set[str]:
        got = self.conn.execute(sql, args).fetchone()[0]
        return set(got.split(" ")) if got else set()

    def _typed_kinds(self, words: list[str]) -> tuple[str, list] | None:
        """For typed words that name a category: "red clothes" finds what has both words, and all clothing that is red.
        Makers rarely write the category in a name or folder the way people type it."""
        from . import kinds
        named = [i for i, w in enumerate(words) if kinds.of_word(w)][:2]
        if not named:
            return None
        by_words = "SELECT id FROM assets_fts WHERE assets_fts MATCH ?"
        sql, args = [by_words], [spelling.expand(words, self.fuzzy)]
        for some in [[i] for i in named] + ([named] if len(named) == 2 else []):
            rest = spelling.expand([w for i, w in enumerate(words) if i not in some], self.fuzzy)
            both = [by_words] if rest else []
            args += [rest] if rest else []
            for i in some:
                both.append("SELECT id FROM (SELECT id FROM assets WHERE subtype = ? UNION ALL SELECT value FROM json_each(?))")
                kind = kinds.of_word(words[i])
                args += [kind, json.dumps(kinds.ids_for(self, kind))]
            sql.append("SELECT id FROM (%s)" % " INTERSECT ".join(both))
        return " UNION ALL ".join(sql), args

    def _ids_where(self, column: str, values: list) -> set[str]:
        """Read from an index alone (speed_up)."""
        return self._ids_from("SELECT group_concat(id, ' ') FROM assets WHERE %s IN (%s)"
                              % (column, ",".join("?" * len(values))), values)

    def _in_known_order(self, sort: str, where: list, args: list, limit: int) -> list[str] | None:
        """A filtered list, put in order by a list of the whole library that is known already:
        sorting 250,000 names again for each filter takes seconds. None: sort it the usual way
        (no such list yet, or a scan is changing the library)."""
        base = sort if sort in ("name", "newest", "size", "type", "product") else "name"
        if limit < 1000000 or sort not in (base, "recent", "rating", "added", "memory"):
            return None
        full = self._newest_first() if sort == "added" else self._known("ids|%s|%d" % (base, bool(self.hide_copies)))
        if full is None:
            return None
        if where:
            cond = " AND ".join(where)
            got = self.conn.execute(
                "SELECT group_concat(a.id, ' ') FROM assets a %s WHERE %s"
                % ("LEFT JOIN user_data u ON u.asset_id = a.id" if "u." in cond else "", cond), args).fetchone()[0]
            keep = set(got.split(" ")) if got else set()
            out = [i for i in full if i in keep]
            if len(out) != len(keep):        # "Name (2)" copies are not in the whole list
                return None
        else:
            out = full
        if sort not in (base, "added"):      # the items that were used, rated or measured go first
            table, rank = {"recent": ("user_data", "last_used"), "rating": ("user_data", "rating"),
                           "memory": ("asset_memory", "bytes")}[sort]
            marks = dict(self.conn.execute(
                "SELECT asset_id, %s FROM %s WHERE COALESCE(%s, 0) > 0" % (rank, table, rank)))
            first = sorted((i for i in out if i in marks), key=lambda i: -marks[i])
            out = first + [i for i in out if i not in marks]
        return out

    def _newest_first(self) -> list[str] | None:
        """The whole library, what was added last first and then by name. Made from the list by name: letting the
        database put everything in order by both takes far longer."""
        if self._stamp_now:
            return self._known("ids|added|%d" % bool(self.hide_copies))

        def make():
            by_name = self.search(lazy=True, hide_copies=self.hide_copies, with_hidden=True).ids
            got = self.conn.execute("SELECT group_concat(id || ' ' || COALESCE(added, 0), ' ') FROM assets").fetchone()[0]
            got = got.split(" ") if got else []
            when = dict(zip(got[::2], map(float, got[1::2])))
            return sorted(by_name, key=lambda i: -when.get(i, 0))
        return self._cached("ids|added|%d" % bool(self.hide_copies), make)

    def speed_up(self) -> None:
        """Indexes that a list needs; without them every item is read from the drive. Takes seconds on a big library."""
        with self.conn:
            for name, cols in (("newest", "mtime DESC, id"), ("bysize", "size DESC, id"), ("subtype_id", "subtype, id"),
                               ("type_id", "type, id"), ("byname", NAME_ORDER.replace("a.name", "name") + ", id"),
                               ("bydir", "dir COLLATE NOCASE, id")):
                self.conn.execute("CREATE INDEX IF NOT EXISTS ix_assets_%s ON assets(%s)" % (name, cols))
        if self.get_state("words_apart", "") != "1":        # an older version wrote the search words without them
            ids = [r[0] for r in self.conn.execute("SELECT id FROM assets WHERE apart(name, dir) != ''")]
            rows = self._word_rows([(i,) for i in ids])
            for _first, part in self._short_writes([ids[i:i + 200] for i in range(0, len(ids), 200)]):
                self.conn.executemany("DELETE FROM assets_fts WHERE rowid=? AND id=?", [(rows[i], i) for i in part if i in rows])
                self.conn.executemany(_WORDS_AGAIN + "WHERE a.id = ?", [(i,) for i in part if i in rows])
            self.set_state("words_apart", "1")

    def sped_up(self) -> bool:
        return self.get_state("words_apart", "") == "1" and self.conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name IN ('ix_assets_byname', 'ix_assets_bydir')").fetchone()[0] == 2

    def _known(self, key: str):
        """A cached value when it still holds, else None."""
        class Unknown(Exception):
            pass

        def no():
            raise Unknown
        try:
            return self._cached(key, no)
        except Unknown:
            return None

    picked: list[str] = []          # what is:picked shows, set by the window
    shuffle = (7919, 1)   # the "Surprise me" order; the same until reshuffle() is called

    def reshuffle(self) -> None:
        import random
        self.shuffle = (random.randrange(1000, 1000003), random.randrange(1000003))

    _figure_mem: tuple = (None, {})     # see _ids_of_figure
    fuzzy = True          # accept other spellings of the typed words (see spelling.py)

    def vocabulary(self, renew: bool = False) -> list[tuple[str, int]]:
        """Every word in the library with the number of items that have it. It serves to correct typing
        mistakes, so the words from before the last scan are good enough until ``renew``."""
        def run():
            self.conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.assets_words "
                              "USING fts5vocab('main', 'assets_fts', 'row')")
            return [(r[0], r[1]) for r in self.conn.execute(
                "SELECT term, doc FROM temp.assets_words WHERE length(term) BETWEEN 4 AND 24 "
                "AND term NOT GLOB '*[0-9]*'")]
        if not renew:
            mem = self._count_mem.get("words")
            if mem:
                return mem[1]
            try:
                import pickle
                r = self.conn.execute("SELECT value FROM count_cache WHERE key='words|%d'" % bool(self.hide_copies)).fetchone()
                if r:
                    self._count_mem["words"] = ("", pickle.loads(r[0]))
                    return self._count_mem["words"][1]
            except Exception:
                pass
        return self._cached("words", run)

    def corrected(self, text: str) -> str:
        """The search text with words the library doesn't have replaced by the closest ones it
        has, or '' when there is nothing to correct. Filters (type:, tag:...) are left alone."""
        q = parse_query(text)
        swap = {}
        for w in q.words + [x for g in q.either for x in g if " " not in x]:
            expr = spelling.expand([w], True)
            if not expr:
                continue
            # product files have typing mistakes too: a word only a few items have still counts as
            # one when the word next to it is far more common
            n = len(self.conn.execute(
                "SELECT 1 FROM assets_fts WHERE assets_fts MATCH ? LIMIT 6", (expr,)).fetchall())
            if n > 5:
                continue
            near = spelling.closest(w, self.vocabulary())
            if n and (not near or dict(self.vocabulary())[near] < 50 * n):
                continue
            if not near:
                return ""
            swap[w] = near
        swap = self._fitting(q.words, swap)
        if not swap:
            return ""
        return re.sub(r"[^\s\"]+", lambda m: swap.get(m.group(0), m.group(0)), text)

    def _fitting(self, words: list[str], swap: dict[str, str]) -> dict[str, str]:
        """The corrections, chosen so that something has all the words: "dark princess boos" is about boots although
        "boos" is a word too, and "plss bech" is a bench when that maker has no beach."""
        def found(some):
            expr = spelling.expand([some.get(w, w) for w in words])
            return bool(expr) and self.conn.execute("SELECT 1 FROM assets_fts WHERE assets_fts MATCH ? LIMIT 1", (expr,)).fetchone()
        if len(words) < 2 or found(swap):
            return swap
        vocab = self.vocabulary()
        often = dict(vocab)
        for w in sorted(words, key=lambda w: (w not in swap, often.get(w.lower(), 0)))[:4]:     # the rarest words first
            for near in spelling.closest_few(w, vocab):
                # a word that exists is only taken for a mistake when the other one is far more common
                if near != swap.get(w) and (w in swap or often[near] >= 10 * often.get(w.lower(), 0)) and found({**swap, w: near}):
                    return {**swap, w: near}
        return swap

    def get_many(self, ids: list[str]) -> list[Row]:
        """Rows for these ids, in the same order (ids that are gone give a stub)."""
        got: dict[str, Row] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in self.conn.execute(
                    "SELECT a.*, u.favorite, u.tags, u.rating FROM assets a LEFT JOIN user_data u "
                    "ON u.asset_id=a.id WHERE a.id IN (%s)" % ",".join("?" * len(part)), part):
                got[r["id"]] = self._row(r)
        return [got.get(i) or Row(id=i, library_id=0, type="image", subtype="", name="(removed)",
                                  dir="", primary_path="", files=[], maps={}, formats=[], exts=[],
                                  preview=None, resolution="", size=0, mtime=0, meta={},
                                  favorite=False, tags="") for i in ids]

    def rows_of(self, ids) -> list[Row]:
        """The items with these ids that are still there."""
        return [r for r in self.get_many(list(ids)) if r.library_id]

    def memory_of(self, asset_id: str) -> int:
        """The graphics memory that an item's pictures take in a render, or 0 when it was not measured."""
        r = self.conn.execute("SELECT bytes FROM asset_memory WHERE asset_id = ?", (asset_id,)).fetchone()
        return r[0] or 0 if r else 0

    def get(self, asset_id: str) -> Row | None:
        r = self.conn.execute("SELECT a.*, u.favorite, u.tags, u.rating FROM assets a LEFT JOIN user_data u "
                              "ON u.asset_id=a.id WHERE a.id=?", (asset_id,)).fetchone()
        return self._row(r) if r else None

    # ---- counts for the sidebar. With ``hide_copies`` set they leave out duplicate
    # copies, by subtracting the (few) copies from the fast indexed totals.
    hide_copies = False

    def _copies(self, exprs: str, where: str = "", args: tuple = (), n: int = 1) -> dict:
        if not self.hide_copies:
            return {}
        out = {}
        for r in self.conn.execute(
                "SELECT %s, COUNT(*) FROM assets WHERE id IN (SELECT asset_id FROM asset_copies) %s "
                "GROUP BY %s" % (exprs, where, ",".join(str(i + 1) for i in range(n))), args):
            out[tuple(r)[:n] if n > 1 else r[0]] = r[n]
        return out

    # what the sidebar counts by, of an item's details
    _COUNTED = ("category", "smart", "figure", "product", "store", "gender", "vendor")
    _hidden_at = None

    def _hidden_items(self) -> str:
        """The table with the hidden items, for counting. One sidebar asks ten times; with many hidden items finding
        them takes a while, so that is done once until something changes."""
        now = lambda: (self.conn.execute("PRAGMA data_version").fetchone()[0], self.conn.total_changes,     # noqa: E731
                       self.hide_copies)
        if self._hidden_at != now():
            self.conn.execute("DROP TABLE IF EXISTS temp._hidden")
            self.conn.execute(
                # CROSS JOIN: SQLite starts at the few hidden items, not at all items of a type
                "CREATE TEMP TABLE _hidden AS SELECT type, subtype, dir, library_id, json_object(%s) AS meta "
                "FROM (SELECT asset_id AS hid FROM user_data WHERE hidden = 1) CROSS JOIN assets ON id = hid %s" % (
                    ", ".join("'%s', json_extract(meta, '$.%s')" % (k, k) for k in self._COUNTED),
                    "WHERE id NOT IN (SELECT asset_id FROM asset_copies)" if self.hide_copies else ""))
            self._hidden_at = now()
        return "temp._hidden"

    def _less_hidden(self, rows, exprs: str, where: str = "", args: tuple = (), n: int = 1) -> list:
        """[(value..., count)] without the items the user hid. Those few are looked up each time, so
        hiding one does not mean counting the whole library again."""
        if self.conn.execute("SELECT 1 FROM user_data WHERE hidden = 1 LIMIT 1").fetchone() is None:
            return rows
        off = {tuple(x)[:n]: x[n] for x in self.conn.execute(
            "SELECT %s, COUNT(*) FROM %s WHERE 1 %s GROUP BY %s" % (
                exprs, self._hidden_items(), where, ",".join(str(i + 1) for i in range(n))), args)}
        return [y for x in rows for y in [(*x[:n], x[n] - off.get(tuple(x[:n]), 0))] if y[n] > 0]

    # ------------------------------------------------------------ cached sidebar counts
    # On a 480,000-item library the sidebar's counts take 10-20 seconds to work out.
    # They only change when a scan writes something, so they are kept (also across
    # restarts) and the scan refreshes them in the background.
    def _stamp(self) -> str:
        r = self.conn.execute(
            "SELECT (SELECT COALESCE(MAX(last_scan), 0) FROM libraries), (SELECT COUNT(*) FROM libraries), "
            "(SELECT COUNT(*) FROM assets), (SELECT COUNT(*) FROM asset_copies), "
            "(SELECT COALESCE(SUM(mirror_of), 0) FROM libraries)").fetchone()
        return "|".join(str(x) for x in r) + "|%d" % bool(self.hide_copies)

    def _cached(self, key: str, fn):
        import pickle
        stamp = self._stamp_now or self._stamp()
        mem = self._count_mem.get(key)
        if mem and mem[0] == stamp:
            return mem[1]
        full = "%s|%d" % (key, bool(self.hide_copies))
        try:
            r = self.conn.execute("SELECT stamp, value FROM count_cache WHERE key=?", (full,)).fetchone()
            if r and r[0] == stamp:
                val = pickle.loads(r[1])
                self._count_mem[key] = (stamp, val)
                return val
        except Exception:
            pass
        val = fn()
        self._count_mem[key] = (stamp, val)
        try:
            with self.conn:
                self.conn.execute("INSERT OR REPLACE INTO count_cache VALUES (?,?,?)",
                                  (full, stamp, pickle.dumps(val, protocol=4)))
        except sqlite3.Error:
            pass
        return val

    def warm_counts(self, rest: bool | None = None) -> None:
        """Work out everything the sidebar shows, called in a thread so the window never waits for it.
        ``rest`` False: what the window shows now, with the present setting of "hide copies". True: what it
        may need later, with the other setting and the words for corrections. None: both."""
        self.speed_up()
        from . import kinds
        keep = self.hide_copies
        try:
            if rest is not False:
                self.vocabulary(renew=True)
            for hide in {None: (not keep, keep), False: (keep,), True: (not keep,)}[rest]:
                self.hide_copies = hide
                self.search(lazy=True, hide_copies=hide)
                types = list(self.counts())
                if "daz" in types:
                    kinds.all_ids(self)
                for t in types:
                    self.subtypes(t)
                    self.category_details(t)
                for k in ("figure", "product", "store"):
                    self.daz_groups(k)
                self.smart_paths()
                self.extensions()
                for lib in self.libraries():
                    self.dir_counts(lib["id"])
        finally:
            self.hide_copies = keep
        if rest is not True:
            self._newest_first()
        if rest is not False:               # the first look at these orders after a scan takes seconds
            for order in ("newest", "size", "type", "product"):
                self.search(lazy=True, sort=order, hide_copies=keep)

    def counts(self) -> dict[str, int]:
        return dict(self._less_hidden(list(self._cached("counts", lambda: self._counts()).items()), "type"))

    def _counts(self) -> dict[str, int]:
        cp = self._copies("type")
        return {r[0]: r[1] - cp.get(r[0], 0)
                for r in self.conn.execute("SELECT type, COUNT(*) FROM assets GROUP BY type")}

    def subtypes(self, type_: str) -> list[tuple[str, int]]:
        own = self._less_hidden(self._cached("subtypes|%s" % type_, lambda: self._subtypes(type_)), "subtype",
                                "AND type=?", (type_,))
        if type_ != "daz":
            return own
        from . import kinds
        more = kinds.counts(self)           # items of another category that belong here too
        n = dict(own)
        return sorted((k, n.get(k, 0) + more.get(k, 0)) for k in {*n, *more})

    def _subtypes(self, type_: str) -> list[tuple[str, int]]:
        cp = self._copies("subtype", "AND type=?", (type_,))
        rows = [(r[0], r[1] - cp.get(r[0], 0)) for r in self.conn.execute(
            "SELECT subtype, COUNT(*) FROM assets WHERE type=? AND subtype != '' "
            "GROUP BY subtype ORDER BY subtype", (type_,))]
        return [x for x in rows if x[1] > 0]

    def category_details(self, type_: str) -> dict[str, list[tuple[str, int]]]:
        got = self._cached("catdet|%s" % type_, lambda: self._category_details(type_))
        out: dict[str, list[tuple[str, int]]] = {}
        for sub, cat, n in self._less_hidden([(s, c, n) for s, v in got.items() for c, n in v],
                                             "subtype, json_extract(meta, '$.category')", "AND type=?", (type_,), n=2):
            out.setdefault(sub, []).append((cat, n))
        return out

    def _category_details(self, type_: str) -> dict[str, list[tuple[str, int]]]:
        """DAZ product categories under each subtype: {'Wardrobe': [('Wardrobe/Outerwear', 12)]}."""
        cp = self._copies("subtype, json_extract(meta, '$.category')", "AND type=?", (type_,), n=2)
        out: dict[str, list[tuple[str, int]]] = {}
        for sub, cat, n in self.conn.execute(
                "SELECT subtype, json_extract(meta, '$.category') AS c, COUNT(*) FROM assets "
                "WHERE type=? AND c LIKE '%/%' GROUP BY subtype, c ORDER BY c COLLATE NOCASE", (type_,)):
            n -= cp.get((sub, cat), 0)
            if n > 0:
                out.setdefault(sub, []).append((cat, n))
        return out

    def extensions(self) -> list[str]:
        return self._cached("exts", self._extensions)

    def _extensions(self) -> list[str]:
        exts: set[str] = set()
        for (e,) in self.conn.execute("SELECT DISTINCT exts FROM assets"):
            exts.update((e or "").split())
        return sorted(exts)

    # ------------------------------------------------------------ user data
    def _ensure_user(self, asset_id: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO user_data(asset_id) VALUES (?)", (asset_id,))

    def _set_own(self, column: str, asset_ids, value) -> None:
        """The same mark for one item or for many, in one go."""
        ids = [asset_ids] if isinstance(asset_ids, str) else asset_ids
        self.conn.executemany("INSERT INTO user_data(asset_id, %s) VALUES (?, ?) ON CONFLICT(asset_id) DO UPDATE SET %s = "
                              "excluded.%s" % (column, column, column), [(i, value) for i in ids])

    def set_favorite(self, asset_ids, fav: bool) -> None:
        with self.conn:
            self._set_own("favorite", asset_ids, int(fav))

    def stars_of(self, asset_ids) -> dict:
        """{id: (favorite, rating)} of those items that have either."""
        return {r[0]: (bool(r[1]), r[2]) for r in self.conn.execute(
            "SELECT asset_id, favorite, COALESCE(rating, 0) FROM user_data WHERE (favorite = 1 OR rating > 0) AND "
            "asset_id IN (SELECT value FROM json_each(?))", (json.dumps(list(asset_ids)),))}

    def set_tags(self, asset_id: str, tags: str) -> None:
        tags = ", ".join(t.strip() for t in tags.split(",") if t.strip())
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET tags=? WHERE asset_id=?", (tags, asset_id))
            note = self.conn.execute("SELECT note FROM user_data WHERE asset_id=?", (asset_id,)).fetchone()[0]
            self.conn.execute("UPDATE assets_fts SET tags=? WHERE id=?", (_fts_tags(tags, note), asset_id))

    def note(self, asset_id: str) -> str:
        r = self.conn.execute("SELECT note FROM user_data WHERE asset_id=?", (asset_id,)).fetchone()
        return (r[0] if r else "") or ""

    def set_note(self, asset_id: str, note: str) -> None:
        """Your own remark on an item ("needs the boots morph"); plain searches find its words."""
        note = (note or "").strip()
        if note == self.note(asset_id):
            return
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET note=? WHERE asset_id=?", (note, asset_id))
            tags = self.conn.execute("SELECT tags FROM user_data WHERE asset_id=?", (asset_id,)).fetchone()[0]
            self.conn.execute("UPDATE assets_fts SET tags=? WHERE id=?", (_fts_tags(tags, note), asset_id))

    def set_rating(self, asset_ids, rating: int) -> None:
        with self.conn:
            self._set_own("rating", asset_ids, max(0, min(5, int(rating))))

    def bulk_tags(self, asset_ids, add=(), remove=()) -> int:
        """Add and/or remove tags on many assets at once. Returns how many changed."""
        add = [t.strip() for t in add if t.strip()]
        rem = {t.strip().lower() for t in remove if t.strip()}
        n = 0
        changed: list[tuple[str, str]] = []
        for aid in asset_ids:
            r = self.conn.execute("SELECT tags FROM user_data WHERE asset_id=?", (aid,)).fetchone()
            cur = [t.strip() for t in ((r[0] if r else "") or "").split(",") if t.strip()]
            new = [t for t in cur if t.lower() not in rem]
            low = {t.lower() for t in new}
            for t in add:
                if t.lower() not in low:
                    new.append(t)
                    low.add(t.lower())
            if new != cur:
                changed.append((", ".join(new), aid))
                n += 1
        self.set_many_tags(changed)
        return n

    def set_many_tags(self, pairs) -> None:
        """[(tags, asset_id), ...] in one transaction and one search-index pass."""
        pairs = [(", ".join(t.strip() for t in tags.split(",") if t.strip()), aid) for tags, aid in pairs]
        if not pairs:
            return
        with self.conn:
            for _t, aid in pairs:
                self._ensure_user(aid)
            self.conn.executemany("UPDATE user_data SET tags=? WHERE asset_id=?", pairs)
            self._index_again([(a,) for _t, a in pairs])

    def _index_again(self, ids: list[tuple[str]]) -> None:
        """Write the search words of these items again, in one pass."""
        self.conn.execute("CREATE TEMP TABLE IF NOT EXISTS _ids(id TEXT PRIMARY KEY)")
        self.conn.execute("DELETE FROM _ids")
        self.conn.executemany("INSERT OR IGNORE INTO _ids VALUES (?)", ids)
        self.conn.execute("DELETE FROM assets_fts WHERE id IN (SELECT id FROM _ids)")
        self.conn.execute(_WORDS_AGAIN + "WHERE a.id IN (SELECT id FROM _ids)")

    def all_tags(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for (t,) in self.conn.execute("SELECT tags FROM user_data WHERE tags != ''"):
            for x in t.split(","):
                x = x.strip()
                if x:
                    counts[x] = counts.get(x, 0) + 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))

    def smart_paths(self) -> list[tuple[str, int]]:
        return self._less_hidden(self._cached("smart", lambda: self._smart_paths()), "json_extract(meta, '$.smart')")

    def _smart_paths(self) -> list[tuple[str, int]]:
        """Smart Content category paths ('Wardrobe/Shirts') with item counts."""
        cp = self._copies("json_extract(meta, '$.smart')")
        rows = [(r[0], r[1] - cp.get(r[0], 0)) for r in self.conn.execute(
            "SELECT json_extract(meta, '$.smart') AS k, COUNT(*) FROM assets "
            "WHERE k IS NOT NULL AND k != '' GROUP BY k ORDER BY k COLLATE NOCASE")]
        return [x for x in rows if x[1] > 0]

    def made_for(self, row: "Row", limit: int = 200) -> list["Row"]:
        """DAZ items that belong to this exact item: the materials, poses and fits made
        for it, or (for such a preset) the item it was made for plus its siblings."""
        m = row.meta or {}
        ids: list[str] = []
        if m.get("fits_path"):      # the item for this preset's own figure comes first
            ids += [r[0] for r in self.conn.execute(
                "SELECT id FROM assets WHERE library_id = ? AND dir = ? AND primary_path = ?",
                (row.library_id, os.path.dirname(m["fits_path"]), m["fits_path"]))]
        for key, other in (("item_id", "fits_item"), ("fits_item", "item_id"), ("fits_item", "fits_item")):
            v = m.get(key)
            if v:
                ids += [r[0] for r in self.conn.execute(
                    "SELECT id FROM assets WHERE json_extract(meta, '$.%s') = ? AND id != ? "
                    "ORDER BY subtype, name COLLATE NOCASE LIMIT ?" % other, (v, row.id, limit))]
        seen: set[str] = self.marked_ids("hidden") | self.gone
        ids = [i for i in ids if not (i in seen or seen.add(i))][:limit]
        return self.get_many(ids)

    def copy_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM asset_copies c JOIN assets a "
                                 "ON a.id = c.asset_id").fetchone()[0]

    def daz_groups(self, key: str) -> list[tuple[str, int]]:
        return self._less_hidden(self._cached("groups|%s" % key, lambda: self._daz_groups(key)),
                                 "json_extract(meta, '$.%s')" % key)

    def _daz_groups(self, key: str) -> list[tuple[str, int]]:
        """Counts of DAZ items by 'figure', 'product' or 'store'."""
        cp = self._copies("json_extract(meta, '$.%s')" % key)
        rows = [(r[0], r[1] - cp.get(r[0], 0)) for r in self.conn.execute(
            "SELECT json_extract(meta, '$.%s') AS k, COUNT(*) FROM assets "
            "WHERE k IS NOT NULL AND k != '' GROUP BY k ORDER BY k COLLATE NOCASE" % key)]
        return [x for x in rows if x[1] > 0]

    def touch(self, asset_id: str) -> None:
        with self.conn:
            self._ensure_user(asset_id)
            self.conn.execute("UPDATE user_data SET last_used=? WHERE asset_id=?", (time.time(), asset_id))

    # ------------------------------------------------------------ collections
    def collections(self) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM collection_items i WHERE i.collection_id=c.id) AS n "
            "FROM collections c ORDER BY name COLLATE NOCASE"))

    def add_collection(self, name: str, color: str = "#d9822b") -> int:
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO collections(name, color) VALUES (?,?)",
                              (name.strip(), color))
        return self.conn.execute("SELECT id FROM collections WHERE name=?", (name.strip(),)).fetchone()[0]

    def rename_collection(self, cid: int, name: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE collections SET name=? WHERE id=?", (name.strip(), cid))

    def remove_collection(self, cid: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM collections WHERE id=?", (cid,))

    def collection_state(self, cid: int) -> tuple:
        return (tuple(self.conn.execute("SELECT id, name, color, shared FROM collections WHERE id=?", (cid,)).fetchone()),
                [tuple(r) for r in self.conn.execute("SELECT * FROM collection_items WHERE collection_id=?", (cid,))])

    def put_collection_back(self, state: tuple) -> None:
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO collections(id, name, color, shared) VALUES (?,?,?,?)", state[0])
            cid = self.conn.execute("SELECT id FROM collections WHERE name=?", (state[0][1],)).fetchone()[0]
            self.conn.executemany("INSERT OR IGNORE INTO collection_items VALUES (?,?,?)", [(cid, *r[1:]) for r in state[1]])

    def add_to_collection(self, cid: int, asset_ids: Iterable[str]) -> None:
        now = time.time()
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO collection_items VALUES (?,?,?)",
                                  [(cid, a, now) for a in asset_ids])

    def remove_from_collection(self, cid: int, asset_ids: Iterable[str]) -> None:
        with self.conn:
            self.conn.executemany("DELETE FROM collection_items WHERE collection_id=? AND asset_id=?",
                                  [(cid, a) for a in asset_ids])

    def collection_assets(self, cid: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT asset_id FROM collection_items WHERE collection_id=?", (cid,))]

    # ------------------------------------------------------------ saved searches
    def saved_searches(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM saved_searches ORDER BY name COLLATE NOCASE"))

    def save_search(self, name: str, query: str, view: str | None = None) -> None:
        """``view``: the filters that go with the words, as JSON (ui/searches.py)."""
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO saved_searches(name, query, view) VALUES (?,?,?)",
                              (name.strip(), query, view))

    def delete_search(self, sid: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM saved_searches WHERE id=?", (sid,))

    # ------------------------------------------------------------ colours
    def set_color(self, asset_id: str, rgb: tuple[int, int, int]) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO asset_colors VALUES (?,?,?,?)",
                              (asset_id, *rgb))

    def set_colors(self, pairs) -> None:
        """Many (asset_id, (r, g, b)) at once: one disk write instead of one per asset."""
        with self.conn:
            self.conn.executemany("INSERT OR REPLACE INTO asset_colors VALUES (?,?,?,?)",
                                  [(a, *rgb) for a, rgb in pairs])

    def unanalyzed_ids(self) -> list[str]:
        """Assets that still need their colour (and, for textures, the seamless check).
        Everything that isn't DAZ content comes first: there is far less of it."""
        return [r[0] for r in self.conn.execute(
            "SELECT a.id FROM assets a LEFT JOIN asset_colors c ON c.asset_id = a.id "
            "LEFT JOIN asset_props p ON p.asset_id = a.id "
            "WHERE (c.asset_id IS NULL OR (a.type IN ('material','image') AND p.asset_id IS NULL)) "
            # a hidden copy of another library has the same pictures: don't read them twice
            "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) "
            "ORDER BY a.type IN ('daz','poser'), a.name COLLATE NOCASE")]

    def set_tileable(self, asset_id: str, tileable: bool | None) -> None:
        self.conn.execute("INSERT OR REPLACE INTO asset_props(asset_id, tileable) VALUES (?,?)",
                          (asset_id, None if tileable is None else int(tileable)))
        self.conn.commit()

    def has_props(self, asset_id: str) -> bool:
        return self.conn.execute("SELECT 1 FROM asset_props WHERE asset_id=?",
                                 (asset_id,)).fetchone() is not None

    def tileable(self, asset_id: str) -> bool | None:
        r = self.conn.execute("SELECT tileable FROM asset_props WHERE asset_id=?",
                              (asset_id,)).fetchone()
        return None if r is None or r[0] is None else bool(r[0])

    def dir_counts(self, library_id: int) -> dict[str, int]:
        return dict(self._less_hidden(list(self._cached(
            "dirs|%s" % library_id, lambda: self._dir_counts(library_id)).items()), "dir", "AND library_id=?", (library_id,)))

    def _dir_counts(self, library_id: int) -> dict[str, int]:
        """Assets per folder of a library (only direct children; the UI sums up)."""
        cp = self._copies("dir", "AND library_id=?", (library_id,))
        return {r[0]: r[1] - cp.get(r[0], 0) for r in self.conn.execute(
            "SELECT dir, COUNT(*) FROM assets WHERE library_id=? GROUP BY dir", (library_id,))}

    def related(self, row: "Row", limit: int = 12) -> list["Row"]:
        """Assets that belong with this one: same base name (a model and its material,
        other resolutions or variants), or the other assets in a single-asset folder."""
        import re as _re
        base = _re.split(r"[_\-\s]+", row.name.strip())
        stem = base[0] if base else row.name
        if len(stem) < 4 and len(base) > 1:
            stem = " ".join(base[:2])
        out = self.made_for(row, limit)     # DAZ: presets made for this very item
        if len(out) >= limit:
            return out
        prod = (row.meta or {}).get("product")
        if prod:     # DAZ: everything else in the same product comes next
            for r in self.conn.execute(
                    "SELECT a.*, u.favorite, u.tags, u.rating FROM assets a LEFT JOIN user_data u "
                    "ON u.asset_id=a.id WHERE a.id != ? AND COALESCE(u.hidden, 0) = 0 AND json_extract(a.meta, '$.product') = ? "
                    "ORDER BY a.subtype, a.name LIMIT ?", (row.id, prod, limit)):
                if all(x.id != r["id"] for x in out):
                    out.append(self._row(r))
            if len(out) >= limit:
                return out
        if not stem:
            return out
        seen = {x.id for x in out}
        # the same first word, this folder first. Two questions that each have an index: asked as one, every item
        # of the library was read (seconds, for each click on an item of a small product)
        begins = "a.name >= ? COLLATE NOCASE AND a.name < ? COLLATE NOCASE"
        span = (stem, stem + "\U0010ffff")
        for where, args in (("a.library_id IN (SELECT id FROM libraries) AND a.dir = ? AND +" + begins, (row.dir,) + span),
                            (begins, span)):
            for r in self.conn.execute(
                    "SELECT a.*, u.favorite, u.tags, u.rating FROM assets a LEFT JOIN user_data u ON u.asset_id=a.id "
                    "WHERE %s AND a.id != ? AND COALESCE(u.hidden, 0) = 0 ORDER BY a.name COLLATE NOCASE LIMIT ?" % where,
                    args + (row.id, limit * 4)):
                if r["id"] not in seen and len(out) < limit:
                    seen.add(r["id"])
                    out.append(self._row(r))
        return out

    def has_color(self, asset_id: str) -> bool:
        return self.conn.execute("SELECT 1 FROM asset_colors WHERE asset_id=?",
                                 (asset_id,)).fetchone() is not None

    # ------------------------------------------------------------ misc
    def get_state(self, key: str, default: str = "") -> str:
        r = self.conn.execute("SELECT value FROM sync_state WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set_state(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?)", (key, value))

    def library_for_path(self, path: str) -> sqlite3.Row | None:
        path = os.path.normcase(os.path.abspath(path))
        best = None
        for r in self.libraries():
            lp = os.path.normcase(r["path"])
            if path == lp or path.startswith(lp.rstrip("\\/") + os.sep):
                if best is None or len(lp) > len(best["path"]):
                    best = r
        return best

    def all_user_data(self) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT u.*, a.primary_path, a.library_id FROM user_data u "
            "LEFT JOIN assets a ON a.id = u.asset_id"))


class DufCache:
    """Cache of .duf metadata keyed by path + size + mtime.

    Passed to scanner.scan_root as ``duf_reader``; with network libraries this
    turns thousands of remote file reads into a local database lookup.
    """
    wants_stat = True

    def __init__(self, index: "Index"):
        self.conn = index.conn
        self.mem = {r[0]: (r[1], r[2], r[3]) for r in
                    self.conn.execute("SELECT path, size, mtime, info FROM duf_cache")}
        self.new: list[tuple] = []
        self.failed: set[str] = set()       # could not be opened: what they are is not known, and not remembered

    def __call__(self, path: str, stat: tuple | None = None) -> dict:
        from .classify import read_duf_info
        hit = self.mem.get(path)
        if hit and stat and hit[0] == stat[0] and abs(hit[1] - stat[1]) < 1:
            return json.loads(hit[2])
        try:
            info = read_duf_info(path, strict=True)
        except OSError:
            self.failed.add(path)
            return {}
        if stat:
            self.new.append((path, stat[0], stat[1], json.dumps(info)))
        return info

    def flush(self) -> None:
        if self.new:
            with self.conn:
                self.conn.executemany("INSERT OR REPLACE INTO duf_cache VALUES (?,?,?,?)", self.new)
            self.new = []
