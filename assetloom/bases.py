"""Which item a DAZ material or style preset belongs to, and what to send with it.

A material preset only recolours something that is already in the scene. To send "Pants Red"
usefully, DAZ Studio also needs the pants. This module works out the item a preset was made
for (its *base*) from what the files say, in this order:

1. the UV set or mesh the preset names: ``/data/<vendor>/<product>/<item>/UV Sets/...``
2. the scene item a hierarchical preset names: ``name://@selection/<node name>:``
3. the vendor's own product file ("made for", ``fits_item``)
4. the surfaces the preset changes, compared with the items of the same product

and finds the library item that loads it. Nothing here changes a DAZ file; it only reads.
What each loadable item contains is kept in the library database (``daz_loads``), filled in
by a background pass and on demand, so a texture add-on finds its base in another product.
"""
from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import subprocess
import sys

from dataclasses import dataclass, field
from urllib.parse import unquote

from . import dazfile, dazmeta, missing, scanner

SCHEMA = """
CREATE TABLE IF NOT EXISTS daz_loads (        -- what each loadable DAZ item puts in the scene
    asset_id TEXT PRIMARY KEY,
    mtime REAL NOT NULL,
    items TEXT NOT NULL,                      -- JSON: [{dir, node, surfaces}]
    seen REAL                                 -- the library's time for the item then (its picture can be newer)
);
CREATE TABLE IF NOT EXISTS daz_load_keys (    -- "d:/data/v/p/item" or "n:node name"
    key TEXT NOT NULL, asset_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_load_keys ON daz_load_keys(key);
CREATE INDEX IF NOT EXISTS ix_load_keys_id ON daz_load_keys(asset_id);
CREATE TABLE IF NOT EXISTS daz_needs (        -- what each preset says about the item it is for, once it was read
    asset_id TEXT PRIMARY KEY,
    stamp TEXT NOT NULL,                      -- NEEDS_REV, size and time of the file then
    need TEXT NOT NULL                        -- JSON, without the channels; "null" when it changes no item
);
"""

# library categories that only change something; everything else can put an item in the scene
NOT_LOADERS = ("Material Preset", "Shader Preset", "Layered Image", "Shape Preset", "Properties Preset",
               "Pose", "Expression", "Morph", "Render Settings", "Camera", "Light", "Animation", "Script",
               "Simulation", "dForce", "Support", "UV Set", "Scene")
VARIATIONS = ("Material Preset", "Shader Preset", "Layered Image", "Shape Preset", "Properties Preset",
              "Visibility Preset", "UV Set")
MATERIAL_TYPES = ("preset_material", "preset_hierarchical_material")
VARIATION_TYPES = MATERIAL_TYPES + ("preset_shader", "preset_layered_image", "preset_shape",
                                    "preset_properties", "preset_visibility", "preset_uv")
_FIGURE_DIR = re.compile(r"^/data/daz 3d/genesis[^/]*/", re.I)
_FIGURE_NODE = re.compile(r"^genesis\d*([._]\d)?((fe)?male|eyes|mouth|tears?|eyelashes)?$", re.I)
_BONE = re.compile(r"^(hip|pelvis|spine\d?|abdomen\w*|chest\w*|neck\w*|head|[lr]_?(thigh|shin|foot|toe|metatarsal|"
                   r"heel|collar|shoulder|shldr|upperarm|forearm|hand|index|mid|ring|pinky|thumb|carpal|pectoral|"
                   r"eye|bigtoe|smalltoe|ear)\w*)$", re.I)
_BODY_DIR = re.compile(r"^/data/daz 3d/genesis( \d)?/(base|(fe)?male[^/]*)$", re.I)
_PLAIN_FIGURE = re.compile(r"^genesis[ \d.]*(( basic)? (fe)?male)?( 8\.1)?( basic)?$", re.I)
_CHARACTERS = re.compile(r"[\\/]characters?[\\/]", re.I)
_TAKES_OFF = re.compile(r"(?i)(\b|_)(remove|reset|zero|delete|off)(\b|_)")
_WORN = re.compile(r"[\\/](clothing|clothes|hair|accessories|footwear|props|anatomy|wardrobe)[\\/]", re.I)
# what DAZ Studio calls a new shell or primitive: in a scene that name can be anything
_NO_NAME = re.compile(r"(?i)^(geometry shell|shell|geograft|plane|cube|sphere|cylinder|cone|torus|group|instance|primitive)"
                      r"[ _\-]*\d*( \(\d+\))?$")
_PART = re.compile(r"(?i)doors?(?![a-z])|wheel|tires?(?![a-z])|trunk|bonnet|(?<![a-z])(hood|lid|window|drawer|lever|handle|seat)")
_SKIN = {"torso", "legs", "arms", "body", "face", "head"}
_NODE = re.compile(r"^name://@selection/([^:#?/]+)")
_PEOPLE = ("genesis 9/base", "genesis 8/female", "genesis 8/male", "genesis 8/female 8_1", "genesis 8/male 8_1",
           "genesis 3/female", "genesis 3/male", "genesis 2/female", "genesis 2/male")
_SLIDER = re.compile(r"^name://@selection[^#]*#([^/:?]+):\?value/")
_CHANNEL = re.compile(r"^name://@selection[^#]*#materials/([^:]+):\?(.*)$")


# ------------------------------------------------------------------ reading files
def node_key(name: str) -> str:
    """The same item can be 'Pants', 'Pants_6076' (its file number) or 'Pants-1' (its place in
    a saved scene)."""
    return re.sub(r"([_\-]\d+)+$", "", unquote(name or "")).strip().lower()


def item_dir(rel: str) -> str:
    """'/data/AF/Club Wear/Panty/UV Sets/AF/Base/default.dsf' -> '/data/af/club wear/panty'.
    '' for files that do not belong to an item (DAZ Studio's own shader definitions)."""
    p = "/" + unquote(rel).replace("\\", "/").strip("/").lower()
    if not p.startswith("/data/") or p.startswith("/data/daz 3d/built-in content/"):
        return ""
    for part in ("/uv sets/", "/morphs/"):
        if part in p:
            return p.split(part, 1)[0]
    return p.rsplit("/", 1)[0] if p.endswith((".dsf", ".duf")) else ""


def _body_key(key: str) -> str:
    """The key of the person a figure's part belongs to ('genesis 9/genesis 9 eyes' -> base)."""
    m = re.match(r"^(d:/data/daz 3d/genesis 9)/", key)
    if m:
        return m.group(1) + "/base"
    return re.sub(r"^(n:genesis9)(eyes|mouth|tears?|eyelashes)$", r"\1", key)


def is_figure_dir(d: str) -> bool:
    return bool(_FIGURE_DIR.match(d + "/"))


def read_loader(path: str, big: bool = True) -> list[dict]:
    """The items (figures, clothing, props) a .duf puts in the scene, bones left out:
    [{'dir', 'node', 'surfaces'}]. Empty for presets and scripts. ``big``: also read files that carry their meshes
    with them, which takes a second or two each."""
    try:
        large = os.path.getsize(path) > dazfile.MAX_DUF_BYTES
    except OSError:
        return []
    if large and not big:
        return []
    data = dazfile.load_scene(path) if large else dazfile.load_json(path)
    if not isinstance(data, dict):
        return []
    if str((data.get("asset_info") or {}).get("type") or "").startswith("preset"):
        return []
    scene = data.get("scene") or {}
    items, by_file, by_geo = [], {}, {}
    for n in scene.get("nodes") or []:
        url = n.get("url") or ""
        if url.startswith("name:"):
            continue
        f, frag, _ = dazfile.split_url(url)
        own = ""
        if not f and _NO_NAME.match(frag or "") and n.get("geometries"):
            # every new shell is a "Geometry Shell 1": what its maker called it is the label
            frag = str(n.get("label") or "").strip()
        if not f and frag and n.get("geometries") and not _NO_NAME.match(frag):
            # a mesh kept in this file itself. It has no folder in data/: the file stands for it
            f = own = "#%s#%s" % (re.split(r"[\\/]", path)[-1].lower(), frag.lower())
        elif not f.startswith("/data/"):
            continue
        it = by_file.get(f)
        if it is None:
            it = by_file[f] = {"dir": own or item_dir(f), "node": frag or n.get("id", ""), "surfaces": []}
            items.append(it)
        for g in n.get("geometries") or []:
            by_geo[g.get("id")] = it
    for m in scene.get("materials") or []:
        it = by_geo.get(unquote((m.get("geometry") or "").lstrip("#")))
        if it is not None:
            it["surfaces"] += [g for g in m.get("groups") or [] if g not in it["surfaces"]]
    return [i for i in items if i["dir"]]


@dataclass
class Need:
    """What a preset says about the item it is for."""
    type: str = ""
    files: list = field(default_factory=list)      # library paths of its UV sets and meshes
    dirs: set = field(default_factory=set)
    names: list = field(default_factory=list)      # scene items it names, figures left out
    figures: list = field(default_factory=list)
    surfaces: set = field(default_factory=set)
    channels: set = field(default_factory=set)     # (surface, channel) it sets
    morphs: set = field(default_factory=set)       # sliders a shape or properties preset sets, lower case


def read_need(path: str) -> Need | None:
    """None when the file is not a preset that changes an item."""
    if not path.lower().endswith(".duf"):
        return None
    try:
        if os.path.getsize(path) > dazfile.MAX_DUF_BYTES * 4:
            return None
    except OSError:
        return None
    data = dazfile.load_json(path)
    if not isinstance(data, dict):
        return None
    n = Need(type=str((data.get("asset_info") or {}).get("type") or "").lower())
    if n.type not in VARIATION_TYPES:
        return None
    scene = data.get("scene") or {}

    def look(v):
        if isinstance(v, dict):
            for x in v.values():
                look(x)
        elif isinstance(v, list):
            for x in v:
                look(x)
        elif isinstance(v, str) and "/data/" in v[:80]:
            f = unquote(v[v.index("/data/"):].split("#")[0].split("?")[0])     # keeps upper and lower case
            d = item_dir(f)
            # a shader preset may still name the UV set of whatever it was saved from
            if d and f.lower().endswith(".dsf") and f not in n.files:
                n.files.append(f)
                n.dirs.add(d)
    if n.type != "preset_shader":
        look(data)
    for nd in scene.get("nodes") or []:
        m = _NODE.match(nd.get("url") or "")
        if m:
            name = unquote(m.group(1))
            if _BONE.match(name):
                continue
            to = n.figures if _FIGURE_NODE.match(node_key(name)) else n.names
            if name not in to:
                to.append(name)
    for m in scene.get("materials") or []:
        n.surfaces.update(m.get("groups") or [])
    moved = set()
    for a in scene.get("animations") or []:
        m = _CHANNEL.match(a.get("url") or "")
        if m:
            ch = m.group(2)
            for tail in ("/image_modification", "/image_file", "/image", "/value", "/current_value"):
                ch = ch.split(tail)[0]
            n.channels.add((unquote(m.group(1)), ch))
            n.surfaces.add(unquote(m.group(1)))       # many presets name their surfaces only here
        m = _SLIDER.match(a.get("url") or "") if n.type in ("preset_shape", "preset_properties") else None
        if m:
            n.morphs.add(unquote(m.group(1)).lower())
            if any(isinstance(k, list) and len(k) > 1 and k[1] for k in a.get("keys") or []):
                moved.add(unquote(m.group(1)).lower())
    if n.type == "preset_properties" and moved:
        # it is often saved with every slider of everything on the figure: only what it moves says whose it is
        n.morphs = moved
    if len(n.dirs) > 1 and any(not is_figure_dir(d) for d in n.dirs) and n.names:
        # a clothing preset saved with its figure around it: the figure is not what it recolours
        n.dirs = {d for d in n.dirs if not is_figure_dir(d)}
    return n


NEEDS_REV = 2           # raise when read_need() learns to read more
_KEPT = ("files", "dirs", "names", "figures", "surfaces", "morphs")


class Needs:
    """read_need() for the many presets of a product, remembered in the library database: a product can have
    hundreds, and opening them all takes seconds. Without the channels, which a list does not need."""

    def __init__(self, index):
        self.index, self.new = index, []
        ensure_tables(index)

    def read(self, row) -> Need | None:
        try:
            st = os.stat(row.primary_path)
        except OSError:
            return None
        stamp = "%d %d %.3f" % (NEEDS_REV, st.st_size, st.st_mtime)
        r = self.index.conn.execute("SELECT stamp, need FROM daz_needs WHERE asset_id=?", (row.id,)).fetchone()
        if r and r[0] == stamp:
            d = json.loads(r[1])
            return d and Need(type=d["type"], **{k: set(d[k]) if k in ("dirs", "surfaces", "morphs") else d[k] for k in _KEPT})
        need = read_need(row.primary_path)
        self.new.append((row.id, stamp, json.dumps(need and dict(
            {k: sorted(v) if isinstance(v, set) else v for k in _KEPT for v in [getattr(need, k)]}, type=need.type))))
        return need

    def save(self) -> None:
        """Only to be faster next time: when a scan is writing, the list does not wait for it."""
        if not self.new:
            return
        wait = self.index.conn.execute("PRAGMA busy_timeout").fetchone()[0]
        self.index.conn.execute("PRAGMA busy_timeout=200")
        try:
            with self.index.conn:
                self.index.conn.executemany("INSERT OR REPLACE INTO daz_needs VALUES (?,?,?)", self.new)
            self.new = []
        except sqlite3.OperationalError:
            pass
        finally:
            self.index.conn.execute("PRAGMA busy_timeout=%d" % wait)


_POSED = re.compile(r"^name://@selection(?:/([^:#?/]+))?[^:#?]*:")


def read_pose(path: str) -> Need | None:
    """What a pose of a thing (an open door, a skirt that spreads, a folded chair) says about it. None for the pose
    of a person or an animal with a person's bones: that goes on whoever is selected."""
    data = dazfile.load_json(path) if path.lower().endswith(".duf") else None
    if not isinstance(data, dict):
        return None
    n = Need(type=str((data.get("asset_info") or {}).get("type") or "").lower())
    scene, moved = data.get("scene") or {}, False
    if n.type != "preset_pose" or not isinstance(scene, dict):
        return None
    for x in list(scene.get("animations") or []) + list(scene.get("nodes") or []):
        m = _POSED.match(x.get("url") or "") if isinstance(x, dict) else None
        if m is None:
            continue
        moved = True
        name = unquote(m.group(1) or "")
        if _BONE.match(name) or _FIGURE_NODE.match(node_key(name)):
            return None
        if name and name not in n.names:
            n.names.append(name)
    return n if moved else None


# ------------------------------------------------------------------ what each item loads
LOADS_REV = 2           # raise when read_loader() learns to read more. 1: meshes in the .duf (0.11.20), 2: named by label


def ensure_tables(index) -> None:
    index.conn.executescript(SCHEMA)
    if "seen" not in [r[1] for r in index.conn.execute("PRAGMA table_info(daz_loads)")]:
        index.conn.execute("ALTER TABLE daz_loads ADD COLUMN seen REAL")      # databases from 0.8.17/0.8.18
    if getattr(index, "_loads_rev", None) == LOADS_REV:
        return
    try:
        with index.conn:
            if "rev" not in [r[1] for r in index.conn.execute("PRAGMA table_info(daz_loads)")]:
                index.conn.execute("ALTER TABLE daz_loads ADD COLUMN rev INTEGER")
            # items that looked empty to an older version are read again
            index.conn.execute("DELETE FROM daz_loads WHERE items = '[]' AND COALESCE(rev, 0) < ?", (LOADS_REV,))
        index._loads_rev = LOADS_REV
    except sqlite3.OperationalError as e:
        if "duplicate" not in str(e) and "locked" not in str(e):    # another thread was first, or it is for later
            raise


_LOADER_SQL = ("a.type = 'daz' AND a.subtype NOT IN (%s) AND lower(substr(a.primary_path, -4)) = '.duf' "
               "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) "
               % ",".join("'%s'" % s for s in NOT_LOADERS))


def unread(index) -> list[tuple[str, str]]:
    """(id, path) of loadable items whose contents are not in the database yet, or changed."""
    ensure_tables(index)
    return [(r[0], r[1]) for r in index.conn.execute(
        "SELECT a.id, a.primary_path FROM assets a LEFT JOIN daz_loads l ON l.asset_id = a.id "
        "WHERE " + _LOADER_SQL + "AND (l.asset_id IS NULL OR COALESCE(l.seen, l.mtime) < a.mtime - 1)")]


def store_loads(index, results) -> None:
    """``results``: (asset_id, read_loader() result, file mtime)."""
    ensure_tables(index)
    results = list(results)
    with index.conn:
        index.conn.executemany("DELETE FROM daz_load_keys WHERE asset_id=?", [(a,) for a, _i, _m in results])
        index.conn.executemany(
            "INSERT OR REPLACE INTO daz_loads (asset_id, mtime, items, seen, rev) "
            "VALUES (?,?,?,(SELECT mtime FROM assets WHERE id=?),?)", [(a, m, json.dumps(i), a, LOADS_REV) for a, i, m in results])
        index.conn.executemany("INSERT INTO daz_load_keys VALUES (?,?)", [
            (k, a) for a, items, _m in results
            for k in sorted({"d:" + i["dir"] for i in items} | {"n:" + node_key(i["node"]) for i in items})])


# ------------------------------------------------------------------ finding the base
@dataclass
class Variation:
    row: object
    need: Need
    nodes: list = field(default_factory=list)      # names of the scene item it goes on
    root: bool = False                             # saved from the whole figure: select that
    joined: bool = False                           # changes a body part through the person that wears it
    file: str = ""                                 # sent in its place: the same color with smaller pictures
    light: dict = field(default_factory=dict)      # "2K" -> that color, for when a lighter copy is in the scene


@dataclass
class Group:
    """One base item with the presets that go on it."""
    status: str                                    # ready | missing | unknown
    bases: list = field(default_factory=list)      # library items to load
    chosen: bool = False                           # the user selected the base too
    variations: list = field(default_factory=list)
    why: str = ""
    nodes: list = field(default_factory=list)      # scene names of the base
    dirs: list = field(default_factory=list)       # their data folders, same order
    figure: bool = False                           # the base is a person, not something worn
    products: list = field(default_factory=list)   # missing.needs() groups to get
    options: list = field(default_factory=list)    # other items that could be the base
    hints: list = field(default_factory=list)      # names to show when the base is not known
    sides: bool = False                            # ``bases`` are the left and the right one of a pair
    other: list = field(default_factory=list)      # the one for the other side: not loaded, but it will do when it is there
    part: bool = False                             # picked on the base's page: a piece of an outfit in the scene will do


_LIGHTER = re.compile(r"(?i) lighter [124]k(?: \d+)?$")       # lighter.py: a color goes on the original


def _file_name(row) -> str:
    """The name the item came with; the shown one can have its product in front (naming.py)."""
    return (row.meta or {}).get("own_name") or row.name


class Finder:
    """Finds the base of presets, remembering what it read."""

    def __init__(self, index, resolver=None, selected=()):
        self.index, self.resolver = index, resolver
        self.selected = {r.id for r in selected}
        self._items: dict[str, list] = {}
        self._morphs: dict[str, set] = {}
        self._near: dict[str, list] = {}
        self._rows = {r.id: r for r in selected}
        ensure_tables(index)

    def row(self, aid):
        if aid not in self._rows:
            self._rows[aid] = self.index.get(aid)
        return self._rows[aid]

    def items(self, row) -> list[dict]:
        got = self._items.get(row.id)
        if got is None:
            r = self.index.conn.execute("SELECT mtime, items FROM daz_loads WHERE asset_id=?", (row.id,)).fetchone()
            try:
                mt = os.path.getmtime(row.primary_path)
            except OSError:
                mt = None
            if mt is None:
                got = []                           # the file is gone: it can't be loaded
            elif r and abs(r[0] - mt) < 1:
                got = json.loads(r[1])
            else:
                got = read_loader(row.primary_path)
                store_loads(self.index, [(row.id, got, mt)])
            self._items[row.id] = got
        return got

    def _loaders(self, where: str, args) -> list:
        ids = [r[0] for r in self.index.conn.execute(
            "SELECT a.id FROM assets a WHERE " + _LOADER_SQL
            + "AND a.id NOT IN (SELECT asset_id FROM asset_copies) AND " + where + " LIMIT 250", args)]
        return [r for r in (self.row(i) for i in ids) if r is not None and self.items(r)]

    def near(self, row) -> list:
        """Loadable items of the same product, or in the folders above the preset."""
        m = row.meta or {}
        key = "%s|%s" % (m.get("product") or "", row.dir)
        if key in self._near:
            return self._near[key]
        out = {}
        if m.get("product"):
            for r in self._loaders("json_extract(a.meta, '$.product') = ?", (m["product"],)):
                out[r.id] = r
        d = row.dir
        for _hop in range(6):
            if not d or os.path.basename(d).lower() in _SHELVES:
                break
            for r in self._loaders("a.library_id = ? AND a.dir = ?", (row.library_id, d)):
                out[r.id] = r
            d = os.path.dirname(d)
        self._near[key] = list(out.values())
        return self._near[key]

    def by_keys(self, keys) -> list:
        ids = {r[0] for k in keys for r in self.index.conn.execute(
            "SELECT k.asset_id FROM daz_load_keys k JOIN assets a ON a.id = k.asset_id WHERE k.key=? "
            "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) "
            "AND a.id NOT IN (SELECT asset_id FROM asset_copies) LIMIT 2000", (k,))}
        return [r for r in (self.row(i) for i in ids) if r is not None and self.items(r)]

    @staticmethod
    def _likeness(c, path: str) -> float:
        """How many of the words in an item's name stand in the preset's folders and name:
        '.../Twisted Hoops/Bronze' is for 'SHE Twisted Hoops', not for 'SHE Chunky Hoops'."""
        words = set(re.findall(r"[a-z0-9]+", _file_name(c).lower()))
        there = set(re.findall(r"[a-z0-9]+", path.lower()))
        return len(words & there) / len(words) if words else 0.0

    def _rank(self, row, want_figure: bool):
        prod = (row.meta or {}).get("product")
        fits = (row.meta or {}).get("fits_item")
        own = (row.meta or {}).get("fits_path")          # its twin for this preset's figure (scanner.name_made_for)
        fig = (row.meta or {}).get("figure")
        folder = row.dir
        path = "/".join(re.split(r"[\\/]", row.primary_path)[-4:])

        def key(c):
            m = c.meta or {}
            sub = c.subtype
            plain = bool(_PLAIN_FIGURE.match(_file_name(c).strip()))
            return (c.id not in self.selected, bool(_LIGHTER.search(_file_name(c))), not (c.primary_path == own if own else fits and m.get("item_id") == fits),
                    want_figure and not self._has_body(c),
                    # the maker's own "Wendy PRELOAD" is fine, a body part that brings a figure along is not
                    want_figure and not plain and sub not in ("Character", "Figure") and not (
                        prod and m.get("product") == prod and sub not in ("Anatomy", "Wardrobe", "Hair", "Accessory", "Prop")),
                    not (prod and m.get("product") == prod),
                    # a whole-scene file is the last choice; for skins the plain figure is the first
                    sub == "Scene Subset", want_figure and not plain,
                    bool(m.get("figure") and fig and m["figure"] != fig),
                    sub in ("Prop", "Accessory", "") and bool(_WORN.search(folder)),
                    0 if want_figure else -round(self._likeness(c, path), 1),
                    len(self.items(c)), -len(os.path.commonprefix([c.dir, folder])), len(_file_name(c)), _file_name(c))
        return key

    def _is_shell(self, c) -> bool:
        items = self.items(c)
        return c.id not in self.selected and bool(items) and all(
            i["dir"].startswith("#") and "shell" in i["node"].lower() for i in items)

    def _not_a_skin(self, c, row) -> bool:
        """Blood, tape and bandages are shells around the whole figure, so they have its surfaces ("Legs", "Torso").
        The skins of the same product have those too: only what lies below the shell's own folder is for the shell."""
        items = self.items(c)
        if c.id in self.selected or not items or not all(i["dir"].startswith("#") for i in items) \
                or not any(s.lower() in _SKIN for i in items for s in i["surfaces"]):
            return True
        return bool(_WORN.search(row.dir + "/")) and (row.dir + os.sep).startswith(c.dir + os.sep)

    def _has_body(self, row) -> bool:
        return any(_BODY_DIR.match(i["dir"]) for i in self.items(row))

    def find(self, row, need: Need) -> tuple[str, list, str, list]:
        """(status, bases, why, other possible bases)."""
        near = [c for c in self.near(row) if self._not_a_skin(c, row)]
        fits = (row.meta or {}).get("fits_item")
        chosen = [self._rows[i] for i in self.selected if self._rows[i] is not None and self._rows[i].type == "daz"
                  and self._rows[i].subtype not in NOT_LOADERS and self.items(self._rows[i])]
        own = (row.meta or {}).get("fits_path")
        made = self._loaders("a.library_id = ? AND a.dir = ? AND a.primary_path = ?",
                             (row.library_id, os.path.dirname(own), own)) if own else []
        if fits and not made:
            made = self._loaders("json_extract(a.meta, '$.item_id') = ?", (fits,))

        def pool(*lists):
            return list({r.id: r for ls in lists for r in ls}.values())

        # 1 and 2: the item's own data folder, or its name in the scene
        for keys, why in ((["d:" + d for d in sorted(need.dirs)], "Its UV map or mesh belongs to this item"),
                          (["n:" + node_key(x) for x in need.names], "The preset names this item"),
                          (["n:" + node_key(x) for x in need.figures] if not need.names else [],
                           "The preset names this figure")):
            if not keys:
                continue
            figure = all(is_figure_dir(k[2:]) or _FIGURE_NODE.match(k[2:]) for k in keys)
            if figure:           # eyes and mouths are loaded by the person they belong to
                keys = sorted({_body_key(k) for k in keys})
            left, bases, first = set(keys), [], []
            anywhere = self.by_keys(keys)
            if keys[0].startswith("n:") and not figure:
                # names such as "button 1" are used by many vendors: outside the preset's own
                # product, only an item for the same figure that has all of them counts
                fig = (row.meta or {}).get("figure")
                anywhere = [c for c in anywhere if set(keys) <= self._keys(c)
                            and (c.meta or {}).get("figure") == fig] if len("".join(keys)) > 12 else []
            cand = pool(chosen, near, made, anywhere)
            rank = self._rank(row, figure)
            while left:
                have = [(c, left & self._keys(c)) for c in cand]
                have = [(c, k) for c, k in have if k]
                if figure and any(self._has_body(c) for c, _k in have):
                    # eyes and mouths come with the person; a file with only those is no base
                    have = [(c, k) for c, k in have if self._has_body(c)]
                if not have:
                    break
                # someone's own character can name more of the figure's files than the plain figure does: that says nothing
                have.sort(key=lambda ck: (ck[0].id not in self.selected, 0 if figure else -len(ck[1]), rank(ck[0]), -len(ck[1])))
                if not bases:
                    first = [c for c, k in have if figure or len(k) == len(have[0][1])][:12]
                bases.append(have[0][0])
                left -= have[0][1]
                if figure or keys[0].startswith("n:"):       # one person, or one named item, is enough
                    break
            if bases:
                rest = [c for c in first if c.id != bases[0].id]
                own = None if figure else self._own_version(row, need, bases, near)
                if own is not None:
                    return "ready", [own], "Same product, made for the same figure", bases + rest
                return "ready", bases, why, rest
            if keys[0].startswith("d:") and self.resolver is not None \
                    and not any(self.resolver.exists(f.strip("/")) for f in need.files):
                old = self._renamed(row, need, near)
                if old:
                    return "ready", old[:1], "Same folder, same maker, and it has these surfaces", old[1:12]
                return "missing", [], "", []
        # a shape sets sliders, and the files of those lie with the item that has them
        if need.morphs and not need.dirs:
            dirs, hit = self._has_sliders(row, need, near)
            if need.type == "preset_properties" and len(made) == 1 and dirs & {i["dir"] for i in self.items(made[0])}:
                hit = []                         # "Zero Morphs" is for the whole outfit, as its maker says
            if hit:
                need.dirs = dirs                 # tells the pieces of an outfit apart, see _targets
                return "ready", hit[:1], "It sets sliders this item has", hit[1:12]
        # 3: the vendor's product file
        rank = self._rank(row, False)
        if made:
            # an outfit's pieces can share one entry: the surfaces tell which piece it is
            made.sort(key=lambda c: (c.id not in self.selected, not self._covers(c, need), rank(c)))
            if need.surfaces and need.type != "preset_shader" and not self._covers(made[0], need):
                # one entry for eight pieces names only the first: a color for "cloth2" is for a piece that has it
                hit = sorted((c for c in pool(near, chosen) if self._covers(c, need)), key=rank)
                if hit:
                    return "ready", hit[:1], "Same product, and it has these surfaces", hit[1:12]
            if self._is_shell(made[0]) and "shell" not in "/".join(re.split(r"[\\/]", row.primary_path)[-3:]).lower():
                # a dress and the shell over it share one entry and all surfaces: a plain color is for the dress
                worn = sorted((c for c in pool(near, chosen) if not self._is_shell(c) and self._covers(c, need)), key=rank)
                if worn:
                    return "ready", worn[:1], "Same product, and it has these surfaces", made[:1] + worn[1:12]
            return "ready", made[:1], "The product file says it was made for this item", made[1:12]
        # 4: surfaces, only within the same product, where the names mean something
        near = sorted(pool(near, chosen), key=rank)
        if need.surfaces and need.type != "preset_shader":
            hit = [c for c in near if self._covers(c, need)]
            hit = hit or [c for c in near if _joined(need, self.items(c))]
            if hit:
                return "ready", hit[:1], "It changes surfaces this item has", hit[1:12]
        # a product with a single thing to wear or place: its presets can only be for that,
        # unless the surface names say otherwise
        only = [c for c in near if c.subtype != "Scene Subset" and not self._has_body(c)]
        if _WORN.search(row.dir + "/") and len({tuple(sorted(i["dir"] for i in self.items(c))) for c in only}) == 1 \
                and need.type != "preset_shape" and (need.type == "preset_shader" or not need.surfaces or not any(
                    i["surfaces"] for i in self.items(only[0]))):
            return "ready", only[:1], "This is the only item in the same product", only[1:12]
        # 5: a hair calls its surfaces "Base" and "Hairline", its colours "FE Base" and "FE Hairline"
        if len(need.surfaces) > 1:
            hit = [c for c in only if self._ends_alike(c, need)]
            if not hit:              # colours for all sweaters of an outfit: the one with most of the surfaces
                own = {c.id: {s for i in self.items(c) for s in i["surfaces"]} for c in only}
                hit = sorted((c for c in only if len(own[c.id]) > 1 and own[c.id] <= need.surfaces),
                             key=lambda c: -len(own[c.id]))
            if hit:
                return "ready", hit[:1], "Same product, and it has these surfaces", hit[1:12]
        # one hair, made for each figure: its strands have surfaces the hair's file does not list
        if only and all(c.subtype == "Hair" and (c.meta or {}).get("product") == (row.meta or {}).get("product")
                        for c in only) and len({scanner.plain_name(_file_name(c)) for c in only}) == 1:
            return "ready", only[:1], "This is the only hair in the same product", only[1:12]
        # 6: skin
        body = self._body_for(row, need, only) if need.type in MATERIAL_TYPES and not fits else []
        if body:
            return "ready", body[:1], "It changes the skin of this figure", body[1:12]
        # 7: a character that is only a shape for the Genesis figure ("Buffy Apply")
        if need.type in ("preset_shape", "preset_properties") and need.morphs and not need.surfaces and not need.names \
                and not fits and _CHARACTERS.search(row.dir + "/") and not _WORN.search(row.dir + "/") \
                and not _TAKES_OFF.search(_file_name(row)):
            body = self._plain_figures(row)
            if body:
                return "ready", body[:1], "This character is a shape for this figure", body[1:12]
        return "unknown", [], "", near[:30]

    def other_side(self, row, need: Need, bases) -> tuple[bool, list]:
        """A color for "Earrings" was saved from the left one, and is for the right one too; so is a shape. (load both, [the item for
        the other side]). Nothing for a preset that says its side, or when only one side was selected with it."""
        moves = need.type in ("preset_shape", "preset_properties") and need.morphs     # need.dirs: see _has_sliders
        if len(bases) != 1 or not (moves or need.type in MATERIAL_TYPES and need.surfaces):
            return False, []
        one = bases[0]
        name, side = _sideless(_file_name(one))
        if not side or _SIDE.search(_file_name(row)) or _SIDE.search(os.path.basename(row.dir)):
            return False, []
        mine = need.surfaces & {s for i in self.items(one) for s in i["surfaces"]}
        for c in self._loaders("a.library_id = ? AND a.dir = ?", (one.library_id, one.dir)):
            if c.id == one.id or _sideless(_file_name(c)) != (name, "r" if side == "l" else "l"):
                continue
            if not any(i["dir"] in need.dirs for i in self.items(c)) if moves else \
                    not mine or mine - {s for i in self.items(c) for s in i["surfaces"]}:
                continue
            if one.id in self.selected:
                return (True, [c]) if c.id in self.selected else (False, [])
            return bool(_BOTH.search(_file_name(one))), [c]
        return False, []

    def find_pose(self, row, need: Need) -> tuple[str, list, str, list]:
        """The thing a pose is for: only what the product file names, or what has the name the pose uses and stands in
        the same product. Everything else is posed as it always was, on what is selected."""
        fits, own = (row.meta or {}).get("fits_item"), (row.meta or {}).get("fits_path")
        made = self._loaders("a.library_id = ? AND a.primary_path = ?", (row.library_id, own)) if own else []
        if fits and not made:
            made = self._loaders("json_extract(a.meta, '$.item_id') = ?", (fits,))
        rank = self._rank(row, False)
        for cand, why in ((made, "The product file says it was made for this item"),
                          ([c for c in self.near(row) if {"n:" + node_key(x) for x in need.names} & self._keys(c)],
                           "The pose names this item")):
            cand = sorted((c for c in cand if c.subtype != "Scene Subset" and not any(
                is_figure_dir(i["dir"]) for i in self.items(c))), key=rank)
            if cand and self._the_one(cand[0], row, need):
                return "ready", cand[:1], why, cand[1:12]
        return "unknown", [], "", []

    def _sliders(self, item) -> dict:
        """{data folder: names of the sliders in it} of an item, figures left out."""
        out = {}
        for i in self.items(item):
            d = i["dir"]
            if not d.startswith("/") or is_figure_dir(d):
                continue
            if d not in self._morphs:
                self._morphs[d] = self._slider_files(item, d + "/morphs")
            out[d] = self._morphs[d]
        return out

    def _slider_files(self, item, folder: str, kinds=(".dsf",)) -> set:
        lib = self.index.conn.execute("SELECT path FROM libraries WHERE id = ?", (item.library_id,)).fetchone()
        top = os.path.join(dazmeta.daz_root_of(item.primary_path, lib[0]), *folder.strip("/").split("/"))
        return {os.path.splitext(f)[0].lower() for _d, _s, files in os.walk(top) for f in files if f.lower().endswith(kinds)}

    def _on_people(self, item, d: str) -> set:
        """The sliders the maker of an item put on the figures: clothing that presses into the skin has a slider of
        the same name on the body, and that is the one to set."""
        maker = d.split("/")[2]
        key = "people of " + maker
        if key not in self._morphs:
            self._morphs[key] = set().union(*(self._slider_files(       # .dhdm: its fine detail, named after the slider
                item, "/data/daz 3d/%s/morphs/%s" % (f, maker), (".dsf", ".dhdm")) for f in _PEOPLE))
        return self._morphs[key]

    def _has_sliders(self, row, need: Need, near) -> tuple[set, list]:
        """(data folder, items) with most of the sliders a shape sets. Nothing when several different pieces have
        them (one bow on six kinds of panties), or when they are sliders of the person."""
        fig, best, found = dazmeta.figure_key(row.meta or {}), 0, []
        for c in near:
            its = dazmeta.figure_key(c.meta or {})
            other = bool(fig[0] and its[0]) and not dazmeta.same_figure(fig, its)
            for d, have in self._sliders(c).items():
                hit = need.morphs & have
                n = len(hit)
                if n and not hit <= self._on_people(c, d):
                    found.append((n, not other, c, d))
        if any(ok for _n, ok, _c, _d in found):
            found = [x for x in found if x[1]]
        best = max((x[0] for x in found), default=0)
        found = [x for x in found if x[0] == best]
        dirs = {x[3] for x in found}
        if len(dirs) > 1:                # "Top Longer" is for "Dress G8F Top", not for "Dress G8F Skirt" or "Dress G9F Top"
            there = set(re.findall(r"[a-z0-9]+", "/".join(re.split(r"[\\/]", row.primary_path)[-5:]).lower()))
            like = {}
            for d in dirs:
                words = set(re.findall(r"[a-z0-9]+", d.rsplit("/", 1)[-1]))
                like[d] = len(words & there) / max(len(words), 1)
            dirs = {d for d in dirs if like[d] == max(like.values())}
            found = [x for x in found if x[3] in dirs]
        if len({scanner.plain_name(_sideless(d.rsplit("/", 1)[-1])[0]) for d in dirs}) != 1:    # both earrings have them
            return set(), []
        rank = self._rank(row, False)
        return dirs, sorted({x[2].id: x[2] for x in found}.values(), key=lambda c: (c.id not in self.selected, len(
            self.items(c)), rank(c)))

    def _the_one(self, item, row, need: Need) -> bool:
        """Is this surely the thing? "Left Ear Position 5" is for any of forty earrings, and its product file names
        just one of them: bringing that one would be wrong. And a pose of a car's door names no part, because the door
        has to be selected: it would turn the car."""
        stem = _file_name(row)
        if not need.names and _PART.search(stem):
            return False
        path = "/".join(re.split(r"[\\/]", row.primary_path)[-4:])
        me, like = scanner.plain_name(_file_name(item)), self._likeness(item, path)

        def close(c):                    # "Hair/Clips/Poses" is for what lies in "Clips", not for the hair
            return len(c.dir) if (row.dir + os.sep).startswith(c.dir + os.sep) else 0
        others = [c for c in self.near(row) if scanner.plain_name(_file_name(c)) != me and c.subtype != "Scene Subset"
                  and not self._has_body(c)]
        said = set(re.findall(r"[a-z0-9]+", path.lower()))
        words = re.findall(r"[a-z0-9]+", scanner._FIGURE_WORDS.sub(" ", _file_name(item).replace("_", " ")).lower())
        return not others or (all(w in said for w in words) and all(
            self._likeness(c, path) < like and close(c) <= close(item) for c in others))

    def _own_version(self, row, need: Need, bases, near):
        """Vendors ship one outfit for several figures and reuse the style files as they are, so
        the Genesis 9 style still names the Genesis 8 pants. The piece next to the style, for the
        style's own figure and with the same surfaces, is the one it goes on."""
        fig = dazmeta.figure_key(row.meta or {})
        theirs = [dazmeta.figure_key(b.meta or {}) for b in bases]
        if not fig[0] or not need.surfaces or any(b.id in self.selected for b in bases) \
                or any(not k[0] or dazmeta.same_figure(k, fig) for k in theirs):
            return None
        kinds = {b.subtype for b in bases}
        own = [c for c in near if dazmeta.same_figure(dazmeta.figure_key(c.meta or {}), fig) and self._covers(c, need)
               and (c.subtype != "Prop" or "Prop" in kinds)]        # a loose shoe is not the worn pair
        rank = self._rank(row, False)
        return min(own, key=lambda c: (c.subtype not in kinds, rank(c))) if own else None

    def _renamed(self, row, need: Need, near) -> list:
        """Items for a preset that names a data folder its maker renamed later (see missing.renamed_uv): from the
        same product, by the same maker, with the same surfaces. The part of the outfit is told by its folder:
        ".../Hx Micro Bikini/Top" is now ".../Hx Micro Bikini/Hx Top"."""
        def words(d):
            return set(re.findall(r"[a-z]+", d.rsplit("/", 1)[-1]))
        makers = {d.split("/")[2] for d in need.dirs if d.count("/") > 2}
        want = set().union(*(words(d) for d in need.dirs)) if need.dirs else set()
        own = [c for c in near if self._covers(c, need) and any(i["dir"].split("/")[2] in makers for i in self.items(c)
                                                                 if i["dir"].count("/") > 2)]
        rank = self._rank(row, False)
        return sorted(own, key=lambda c: (c.id not in self.selected, -max(
            len(want & words(i["dir"])) for i in self.items(c)), rank(c)))

    def _ends_alike(self, row, need: Need) -> bool:
        def words(x):
            return tuple(re.findall(r"[a-z0-9]+", x.lower()))
        have = {words(s) for i in self.items(row) for s in i["surfaces"]} - {()}
        return all(any(w[-len(h):] == h for h in have) for w in map(words, need.surfaces))

    def _body_for(self, row, need: Need, worn) -> list:
        """The plain figure, for makeup and skin that names only surfaces such as "Head" and "Legs". Not
        when something of the same product has such a surface too: a bandage can have "Legs" as well."""
        gen, sex = dazmeta.figure_key(row.meta or {})
        if not need.surfaces or not gen or (_WORN.search(row.dir + "/") and len(need.surfaces) < (5 if worn else 2)) \
                or any(need.surfaces & set(i["surfaces"]) for c in worn for i in self.items(c)):
            return []
        return self._plain_figures(row, lambda c: self._covers(c, need))

    def _plain_figures(self, row, also=lambda c: True) -> list:
        """The Genesis figures this preset can be for, the one it was made for first. One that is sent along wins."""
        gen, sex = dazmeta.figure_key(row.meta or {})
        if not gen:
            return []
        people = [n for x, n in (("f", "female"), ("m", "male")) if sex in ("", x)]
        keys = ["d:/data/daz 3d/genesis 9/base"] if gen == "9" else [
            "d:/data/daz 3d/genesis %s/%s%s" % (gen, n, v) for n in people for v in ("", " 8_1")]
        got = [c for c in self.by_keys(keys) if (_PLAIN_FIGURE.match(_file_name(c).strip()) or c.id in self.selected) and also(c)]
        same = (row.meta or {}).get("figure")
        return sorted(got, key=lambda c: (c.id not in self.selected, (c.meta or {}).get("figure") != same,
                                          len(_file_name(c)), _file_name(c)))

    def goes_on(self, page, row, need: Need, bases) -> bool:
        """Is this for the item whose page is open, or for a piece of it, though ``bases`` were found? A color that
        only says "cloth 2" fits every top of a wardrobe: then the one the user is looking at is meant."""
        if page is None or not bases or page.id in {b.id for b in bases} or not self.items(page) or self._has_body(page) \
                or any(self._has_body(b) for b in bases):
            return False
        dirs = {i["dir"] for i in self.items(page)}
        if need.dirs or need.names:             # colors for a whole set stay with the set, also on the page of its shorts
            return need.dirs <= dirs if need.dirs else all({i["dir"] for i in self.items(b)} <= dirs for b in bases)
        if not self._covers(page, need):
            return False
        # "Bag Red" stays with the bag; the names of an outfit's pieces count for the outfit (as in styles_of)
        path = "/".join(re.split(r"[\\/]", row.primary_path)[-3:])
        same = [page] + [r for r in self.near(page) if {i["dir"] for i in self.items(r)} <= dirs]
        return max(self._likeness(r, path) for r in same) >= max(self._likeness(b, path) for b in bases)

    def _covers(self, row, need: Need) -> bool:
        return bool(need.surfaces) and need.surfaces <= {s for i in self.items(row) for s in i["surfaces"]}

    def _keys(self, row) -> set:
        return {"d:" + i["dir"] for i in self.items(row)} | {"n:" + node_key(i["node"]) for i in self.items(row)}


_SHELVES = {"people", "props", "environments", "clothing", "hair", "characters", "accessories", "anatomy",
            "vehicles", "figures", "wardrobe", "architecture", "shader presets", "genesis 9",
            "genesis 8 female", "genesis 8 male", "genesis 3 female", "genesis 3 male", "genesis 2 female",
            "genesis 2 male", "genesis", "animals", "my library", "footwear"}


# ------------------------------------------------------------------ the other way: an item's styles
STYLES = ("Material Preset", "Shader Preset", "Layered Image", "Shape Preset", "Properties Preset")


def _tree(row) -> tuple[str, list]:
    """SQL for the folder of an item and everything below it. '' for a shelf such as "Clothing"."""
    d = row.dir.rstrip("\\/")
    if not d or os.path.basename(d).lower() in _SHELVES:
        return "", []
    sep = "\\" if "\\" in d else "/"
    # one range, so that the (library, folder) index is used; "Dress 2" next to "Dress" is not below it
    return ("a.library_id = ? AND a.dir >= ? AND a.dir < ? AND substr(a.dir || ?, ?, 1) = ? AND a.id NOT IN (SELECT "
            "asset_id FROM asset_copies) AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1)",
            [row.library_id, d, d + chr(ord(sep) + 1), sep, len(d) + 1, sep])


def _styles_below(index, row, limit: int, order="ORDER BY a.dir, a.name COLLATE NOCASE") -> list[str]:
    where, args = _tree(row)
    return [r[0] for r in index.conn.execute(
        "SELECT a.id FROM assets a WHERE %s AND a.type = 'daz' AND a.subtype IN (%s) "
        "%s LIMIT ?" % (where, ",".join("?" * len(STYLES)), order),
        args + list(STYLES) + [limit])] if where else []


def _styles_of_product(index, row, limit: int) -> list[str]:
    """The presets of an item's product, wherever their folder is ("Outfit Presets" next to "Materials")."""
    product = (row.meta or {}).get("product")
    if not product:
        return []
    mine = dazmeta.figure_key(row.meta)
    got = index.conn.execute(
        "SELECT a.id, json_extract(a.meta, '$.figure') FROM assets a WHERE json_extract(a.meta, '$.product') = ? "
        # the + keeps SQLite from going through the whole library instead of the product
        "AND +a.library_id = ? AND +a.type = 'daz' AND +a.subtype IN (%s) AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
        "AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) ORDER BY a.dir, a.name COLLATE NOCASE LIMIT ?"
        % ",".join("?" * len(STYLES)), [product, row.library_id] + list(STYLES) + [limit])
    return [i for i, fig in got if not (fig and mine[0]) or dazmeta.same_figure(mine, dazmeta.figure_key({"figure": fig}))]


def style_hint(row, index=None) -> bool | None:
    """A style answer from the row or nearby indexed styles. None needs a deeper lookup."""
    if row is None or row.type != "daz":
        return False
    if row.subtype in STYLES and row.subtype != "Shader Preset":
        return row.primary_path.lower().endswith(".duf")
    if row.subtype in NOT_LOADERS:
        return False
    if index is not None:
        from .design import own_folder
        if index.conn.execute("SELECT 1 FROM assets WHERE library_id = ? AND dir = ? LIMIT 1",
                              (row.library_id, own_folder(row.primary_path))).fetchone() or _styles_below(index, row, 1, ""):
            return True
    return None


def may_have_styles(index, row) -> bool:
    """Is there anything styles_of() or family_of() could find? May read the DAZ file."""
    answer = style_hint(row, index)
    if answer is not None:
        return answer
    from . import addons
    return any(r.subtype in STYLES for r in index.made_for(row, 5)) \
        or bool(_styles_of_product(index, row, 1500)) or bool(addons.for_item(index, {
            i["dir"] for i in Finder(index).items(row)}, 1))


def styles_of(index, row, limit: int = 1500, stop=lambda: False) -> list[str]:
    """Ids of the materials and other presets for an item: the ones made for it by DAZ's product data, those in
    its folder and the folders below, and those elsewhere in its product. When other items share that folder, each
    preset is read to see whose it is."""
    out = {r.id: 1 for r in index.made_for(row, limit) if r.subtype in STYLES
           and (r.meta or {}).get("fits_path") in (None, row.primary_path)}     # else: for its Genesis 9 twin
    ids = [i for i in _styles_below(index, row, limit) if i not in out]
    finder = Finder(index, None, [row])
    body = finder._has_body(row)                 # all in a character's folder is for that character
    below = set(ids)
    if not body:
        ids += [i for i in _styles_of_product(index, row, limit) if i not in out and i not in below]
    where, args = _tree(row)
    others = {r.id: r for r in finder._loaders(where, args)} if below else {}
    alone = not body and not set(others) - {row.id}      # nothing else loads from this folder: all in it is for the item
    if len(ids) > len(below):
        others.update((r.id, r) for r in finder.near(row))
    mine = finder._keys(row)
    my_dirs = {i["dir"] for i in finder.items(row)}
    others = [] if body else [r for r in others.values() if r.id != row.id]
    # the pieces of a whole outfit in one file, and the same thing in another place ("Towel On Floor"): what is for
    # one of them is for this item too
    same = [r for r in others if {i["dir"] for i in finder.items(r)} <= my_dirs]
    others = [r for r in others if r not in same]
    parts = {s for i in finder.items(row) for s in i["surfaces"]}
    has = [(r, {s for i in finder.items(r) for s in i["surfaces"]}) for r in others]
    theirs = set().union(*(x for _r, x in has))
    their_keys = set().union(*(finder._keys(r) for r in others))
    needs = Needs(index)
    for i in ids:
        if stop():
            break
        if i not in below or (others and not alone):
            r = index.get(i)
            need = needs.read(r) if r is not None else None
            keys = need and ({"d:" + d for d in need.dirs} or {"n:" + node_key(x) for x in need.names})
            if need and need.morphs and not keys:       # a shape: for the item that has its sliders
                dirs, _hit = finder._has_sliders(r, need, [row] + others)
                if dirs:
                    if dirs & my_dirs:
                        out[i] = 1
                    continue
                shared = {d for d, have in finder._sliders(row).items() if have & need.morphs - finder._on_people(row, d)}
                if shared:                              # a bow that several pieces have
                    out[i] = 1
                    continue
            if keys and not keys & mine:
                # for another item, or for the figure. But a Genesis 9 style often still names the Genesis 8
                # item: when nothing here has that name and the surfaces are this item's, it is for this one
                if keys & their_keys or not need.surfaces or not need.surfaces <= parts:
                    continue
            if not keys and need and need.surfaces and not need.surfaces & parts and need.surfaces & theirs:
                continue                         # it only names surfaces, and this item has none of them
            if i not in below and not keys:      # from another folder: only what is clearly for this item
                if not need or not need.surfaces & parts:
                    continue
                path = "/".join(re.split(r"[\\/]", r.primary_path)[-3:])     # "Ring 01 Gold" is not for the necklace
                like = max(finder._likeness(o, path) for o in [row] + same)
                if any(x & need.surfaces and finder._likeness(o, path) > like for o, x in has):
                    continue
        out[i] = 1
    needs.save()
    if not body:                         # colors sold separately, in a folder and a product of their own
        from . import addons
        out.update(dict.fromkeys(addons.for_item(index, my_dirs, limit)))
    # designs made in AssetLoom for this item (design.py), also when it lies loose on a shelf like "Clothing"
    from .design import own_folder
    out.update(dict.fromkeys(r[0] for r in index.conn.execute(
        "SELECT id FROM assets WHERE library_id = ? AND dir = ? AND type = 'daz' AND id NOT IN (SELECT asset_id FROM user_data "
        "WHERE hidden = 1)", (row.library_id, own_folder(row.primary_path)))))
    return list(out)


_NO_COLOR = re.compile(r"(?i)(\b|_)(remove|reset|hide|show|on|off|opacity|cutout|transparen\w*|wet|tiling|shell|base|default|start|generate|thickness|strands|roughness|gloss\w*)(\b|_)")


def colors_of(index, row, also=(), most: int = 14, rng=random, stop=lambda: False) -> list:
    """Some of the looks that color the whole item, not only its buttons or how it shines: ``most`` of them, taken
    at random, and at most three times as many files are read for it. The ones in ``also`` (ids) are read in any case, when they are for this item."""
    rows = [r for r in index.rows_of(styles_of(index, row, stop=stop)) if r.subtype == "Material Preset"]
    finder, known, hits = Finder(index, None, [row]), Needs(index), {}

    def parts_of(r):
        return {s for i in finder.items(r) for s in i["surfaces"]}
    mine, dirs = parts_of(row), {i["dir"] for i in finder.items(row)}
    # the pieces of this outfit and its left and right side are no others
    others = [(o, parts_of(o)) for o in finder.near(row) if o.id != row.id and not dirs & {i["dir"] for i in finder.items(o)}]
    for r in rows:
        need = None if stop() or (r.id not in also and _NO_COLOR.search(_file_name(r))) else known.read(r)
        hit = len(need.surfaces & mine if mine else need.surfaces) if need else 0
        # the number of a color is not the number of a piece: "Mat 05" is for dress 1 too
        path = "/".join(re.split(r"[\\/]", r.primary_path)[-3:-1] + [re.sub(r"\b\d+\b", "", _file_name(r))])
        like = finder._likeness(row, path)
        if hit and not any(x & need.surfaces and finder._likeness(o, path) > like for o, x in others):
            hits[r.id] = hit                                                 # "Scarf 03 Red" is not for scarf 2
    known.save()
    whole = max(hits.values(), default=0)
    fit = [r for r in rows if hits.get(r.id, 0) >= 0.75 * whole and r.id in hits]
    first = [r for r in fit if r.id in also]
    rest = [r for r in fit if r.id not in also]
    out = []
    for r in first + rng.sample(rest, min(3 * most, len(rest))):
        if len(out) >= len(first) + most:
            break
        need = None if stop() else read_need(r.primary_path)
        # a look that lists whole materials instead of single settings has their color in it too
        if need is not None and (not need.channels or any(
                ch.split("/")[-1].lower() in ("diffuse", "base color", "diffuse color") for _s, ch in need.channels)):
            out.append(r)
    return out


def family_of(index, row, stop=lambda: False) -> tuple[object, list[str]]:
    """(the item, ids of it and its styles) for an item or for one of its styles. The item is None when it is not
    in the library, or only the plain figure (a skin or make-up): then the presets in the style's own folder are
    the family."""
    if row.subtype not in STYLES:
        return row, styles_of(index, row, stop=stop)
    need = read_need(row.primary_path)
    finder = Finder(index)
    status, found, _why, _others = finder.find(row, need) if need is not None else ("", [], "", [])
    item = found[0] if status == "ready" and found else None
    if item is not None and finder._has_body(item) and not (
            _tree(item)[0] and row.dir.startswith((item.dir + "\\", item.dir + "/"))):
        item = None
    if item is not None:
        ids = styles_of(index, item, stop=stop)
        return item, [item.id] + [row.id] * (row.id not in ids) + ids
    return None, [r[0] for r in index.conn.execute(
        "SELECT a.id FROM assets a WHERE a.library_id = ? AND a.dir = ? AND a.type = 'daz' AND a.subtype IN (%s) "
        "AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) ORDER BY a.name COLLATE NOCASE LIMIT 1500"
        % ",".join("?" * len(STYLES)), [row.library_id, row.dir] + list(STYLES))]


def is_variation(row) -> bool:
    return row.type == "daz" and row.subtype in VARIATIONS


def pose_of_a_thing(row) -> bool:
    """A pose that needs its item in the scene, as materials do. Reads the file."""
    return row.type == "daz" and row.subtype == "Pose" and read_pose(row.primary_path) is not None


def _joined(need: Need, items) -> bool:
    """A preset saved from a person with a body part joined on calls that part's surfaces "Real Ears_Skin": the part's
    name in the scene, then its own surface. It needs the part, and goes on the person."""
    parts = {(node_key(i["node"]) + "_" + s).lower() for i in items for s in i["surfaces"]}
    return any(s.lower() in parts for s in need.surfaces)


# "Earring L", "AppleWatchLeft", "Left Hand Cup": an item for one side
_SIDE = re.compile(r"(?<![A-Za-z])(?i:left|right|l|r)(?![A-Za-z])|(?<=[a-z])(?:Left|Right)(?![a-z])|"
                   r"(?<![A-Za-z])(?:Left|Right)(?=[A-Z])")
# worn on both sides. Bracelets, rings and cups come for either hand, and one is enough
_BOTH = re.compile(r"(?<![a-z])ear(?!th)|earring|shoe|sneaker|boots?(?![a-z])|heel|slipper|sandal|sock|stocking|glove|gauntlet|"
                   r"sleeve|bracer|arm ?band|warmer|legging|garter|leg ?strap|eyes?(?![a-z])|sabaton|greave|knee|elbow|"
                   r"skate|skis?(?![a-z])|airpod", re.I)


def _sideless(name: str) -> tuple[str, str]:
    """("Earring # G9", "l") for "Earring Left G9"; the side is "" when the name has none, or both."""
    sides = {m.group(0)[0].lower() for m in _SIDE.finditer(name)}
    return _SIDE.sub("#", name).lower(), sides.pop() if len(sides) == 1 else ""


def _targets(need: Need, base_items) -> list[str]:
    """Names of the scene items (among those the base loads) a preset goes on."""
    out = []
    for i in base_items:
        if i["dir"] in need.dirs or (not need.dirs and node_key(i["node"]) in {node_key(x) for x in need.names}):
            out.append(i["node"])
    if not out and need.dirs and all(is_figure_dir(d) for d in need.dirs):
        out = [d.rsplit("/", 1)[1].title().replace(" ", "") for d in sorted(need.dirs)
               if d.rsplit("/", 1)[1].startswith("genesis")][:1]
    if not out and need.surfaces:
        out = [i["node"] for i in base_items if need.surfaces <= set(i["surfaces"])][:1]
    return out


def _pieces(v: Variation, items) -> list[str]:
    """The pieces of an outfit that a color without a name in it goes on: the ones its file name speaks of ("Coat
    Red"), else all that have its surfaces ("Cloth 1 Red")."""
    if v.need.dirs or v.need.names or not v.need.surfaces:
        return []
    fit = [i for i in items if v.need.surfaces <= set(i["surfaces"])]

    def words(text):
        return set(re.findall(r"[a-z]{3,}", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()))
    named = [words(i["node"]) for i in fit]
    shared = set.intersection(*named) if len(named) > 1 else set()
    there = words(" ".join(re.split(r"[\\/]", v.row.primary_path)[-2:]))
    said = [i for i, w in zip(fit, named) if (w - shared) & there]
    return list(dict.fromkeys(i["node"] for i in said or fit))


def plan(index, rows, resolver=None, page=None) -> tuple[list[Group], list]:
    """(groups to show and send, items that need no base). Items keep the order of ``rows``. ``page``: the item whose
    page they were picked on."""
    return plan_with_finder(index, rows, resolver, page)[:2]


def plan_with_finder(index, rows, resolver=None, page=None) -> tuple[list[Group], list, "Finder"]:
    rows = list({r.id: r for r in rows}.values())
    finder = Finder(index, resolver, rows)
    groups: dict[tuple, Group] = {}
    plain = []
    people: dict[tuple, list] = {}
    for r in rows:
        pose = read_pose(r.primary_path) if r.type == "daz" and r.subtype == "Pose" else None
        need = pose or (read_need(r.primary_path) if is_variation(r) else None)
        if need is None:
            plain.append(r)
            continue
        status, bases, why, options = (finder.find_pose if pose else finder.find)(r, need)
        if pose and status != "ready":
            plain.append(r)              # goes on whatever is selected
            continue
        if status == "unknown" and not options and (need.type not in MATERIAL_TYPES or not need.surfaces):
            plain.append(r)              # a shader, a figure's shape: goes on whatever is selected
            continue
        if status == "unknown" and need.type in ("preset_shader", "preset_shape", "preset_properties",
                                                 "preset_layered_image"):
            plain.append(r)
            continue
        on_page = status == "ready" and not pose and finder.goes_on(page, r, need, bases)
        if on_page:
            options = [o for o in list(bases) + options if o.id != page.id]
            bases, why = [page], "You picked it on this item's page"
        if status == "ready" and not on_page and finder._has_body(bases[0]):
            # a shape and a skin sent together are for one person, not each for the figure it happens to find
            who = dazmeta.figure_key(r.meta or {})
            one = people.setdefault(who, bases) if who[0] else bases
            if one[0].id != bases[0].id and not (bases[0].id in finder.selected):
                options = [b for b in list(bases) + options if b.id != one[0].id]
                bases = one
        sides, other = finder.other_side(r, need, bases) if status == "ready" and not pose and not on_page else (False, [])
        if sides:
            bases = list(bases) + other
            other = []
        if sides or other:
            options = [o for o in options if o.id not in {b.id for b in bases}]
        if status == "ready":
            key = ("ready",) + tuple(b.id for b in bases) + tuple("other " + b.id for b in other)
        elif status == "missing":
            key = ("missing",) + tuple(sorted(need.dirs))
        else:
            key = ("unknown", (r.meta or {}).get("product") or r.dir, tuple(sorted(need.surfaces)))
        g = groups.get(key)
        if g is None:
            g = groups[key] = Group(status, list(bases), why=why, options=options)
            if status == "missing":
                g.products = missing.needs([f.strip("/") for f in need.files])
            g.hints = need.names or sorted(need.surfaces)[:4]
            set_base(finder, g, bases, sides, other)
        g.part = g.part or on_page or bool(page and bases and bases[0].id == page.id and len(finder.items(page)) > 1)
        g.variations.append(Variation(r, need, []))
        aim(finder, g, g.variations[-1])
    used = {b.id for g in groups.values() for b in g.bases}
    for g in groups.values():
        g.chosen = any(b.id in finder.selected for b in g.bases)
        incomplete(finder, g, resolver)
    return list(groups.values()), [r for r in plain if r.id not in used], finder


FOR_BLENDER = MATERIAL_TYPES + ("preset_layered_image", "preset_shape", "preset_properties")


def for_blender(index, rows, page=None) -> dict:
    """{row id: options for its job} for the materials and shapes among ``rows`` whose item is in the library:
    the Blender add-on brings that item along when neither it nor another one it could be for ("others":
    the pieces of a wardrobe that share a color) is in the scene yet."""
    rows = [r for r in rows if is_variation(r)]
    out = {}
    for g in plan(index, rows, None, page)[0] if rows else ():
        if g.status == "ready":
            opts = {"bases": [b.primary_path for b in g.bases], "base_person": g.figure,
                    "others": [] if g.figure else [o.primary_path for o in g.other + [
                        o for o in g.options if o.id not in {x.id for x in g.other}]]}
            out.update((v.row.id, opts) for v in g.variations if v.need.type in FOR_BLENDER)
    return out


def set_base(finder: Finder, g: Group, bases, sides: bool = False, other=()) -> None:
    """Use ``bases`` for this group (also when the user picks another one)."""
    g.bases, g.sides, g.other = list(bases), sides, list(other)
    items = [i for b in g.bases + g.other for i in finder.items(b)]
    g.nodes = [i["node"] for i in items]
    g.dirs = [i["dir"] for i in items if i["dir"].startswith("/")]
    g.figure = bool(items) and is_figure_dir(items[0]["dir"])
    if g.bases:
        g.status = "ready"
        g.chosen = any(b.id in finder.selected for b in g.bases)
    for v in g.variations:
        aim(finder, g, v)


def aim(finder: Finder, g: Group, v: Variation) -> None:
    items = [i for b in g.bases for i in finder.items(b)]
    v.joined = not g.figure and _joined(v.need, items)
    v.root = v.joined or bool(v.need.figures) and "hierarchical" in v.need.type
    v.nodes = g.part and _pieces(v, items) or _targets(v.need, items) or \
        (list(v.need.names) if not g.bases else [])
    if g.sides or g.other:               # the preset names one side, and goes on the other as well
        v.nodes = []
        for b in g.bases + g.other:
            mine = finder.items(b)
            v.nodes += [n for n in _targets(v.need, mine) or [i["node"] for i in mine[:1]] if n not in v.nodes]


def incomplete(finder: Finder, g: Group, resolver) -> None:
    """A base whose own mesh is not installed can't be loaded: that is a missing product."""
    if g.status != "ready" or resolver is None:
        return
    for b in g.bases:
        try:
            refs = missing.references(b.primary_path)
        except OSError:
            continue
        # only the pieces the chosen presets go on: a missing extra (a hair's fitting doll) is
        # not a reason to hold everything back
        aimed = {n for v in g.variations for n in v.nodes}
        own = {i["dir"] for i in finder.items(b) if not aimed or i["node"] in aimed}
        lost = [f for f in refs if item_dir(f) in own
                and "/uv sets/" not in f.lower() and "/morphs/" not in f.lower()
                and f.lower().endswith(".dsf") and not resolver.exists(f)]
        if lost and g.sides and b is not g.bases[0]:
            set_base(finder, g, g.bases[:1])           # one side is better than none
            return
        if lost:
            g.status, g.products = "missing", missing.needs(lost)
            g.why = "%s is in your library, but its own files are not installed" % b.name
            return


# ------------------------------------------------------------------ several styles on one item
def _clash(a: Need, b: Need) -> bool:
    """Would one hide the other on the same item? Two colours do; a colour and an opacity
    setting do not (the small one goes on top of the big one)."""
    if a.type not in MATERIAL_TYPES or b.type not in MATERIAL_TYPES:
        return False
    x, y = a.channels, b.channels
    if not x or not y:
        return bool(a.surfaces & b.surfaces)
    small, big = sorted((len(x), len(y)))
    return len(x & y) > 0.5 * small and small > 0.5 * big


def alternatives(variations) -> list:
    """The variations that replace each other, so they can't all be seen on one item."""
    best: list = []
    if any(v.joined for v in variations):          # a person has one of each part, so no copies
        return best
    for v in variations:
        same = [w for w in variations if w is v or _clash(v.need, w.need)]
        if len(same) > len(best):
            best = same
    return best if len(best) > 1 else []


def styles(variations) -> list[list]:
    """What to put on each copy of the item: one entry per copy, big presets first so a small
    one (an opacity setting) is not overwritten."""
    alts = alternatives(variations)
    common = [v for v in variations if v not in alts]
    size = {id(v): -len(v.need.channels or v.need.surfaces) for v in variations}
    return [sorted(common + ([a] if a else []), key=lambda v: size[id(v)]) for a in (alts or [None])]


def job_set(g: Group, variations, copies: bool = False) -> dict:
    """What alLoadSet in the DAZ scripts needs: the items to load, the names to look for in the
    scene first, and which presets go on each copy, in order."""
    from .bridge import daz_asset, job_asset
    looks = styles(variations) if copies and not g.figure else [
        sorted(variations, key=lambda v: -len(v.need.channels or v.need.surfaces))]

    def asset(v):
        return {**job_asset(v.row), **({"primary": v.file, "files": [v.file]} if v.file else {})}
    return {
        "bases": [daz_asset(b) for b in g.bases],
        "nodes": g.nodes[:40], "dirs": g.dirs[:40], "figure": g.figure,
        "add": g.chosen,                      # the user picked the item itself: add it in any case
        # one side of a pair, or one piece of the outfit, in the scene is enough: nothing is added then
        "any": bool(g.sides or g.other or g.part),
        "looks": [[{"asset": asset(v), "nodes": v.nodes[:40], "root": v.root,
                    "surfaces": sorted(v.need.surfaces)[:200], "pose": v.need.type in ("preset_pose", "preset_shape")
                     or v.need.type == "preset_properties" and not v.need.surfaces,
                     **({"light": v.light} if v.light else {})} for v in look]
                  for look in looks],
    }


def send(g: Group, variations, copies: bool, options: dict, queue_dir: str | None = None) -> str:
    """Queue one group for DAZ Studio as a single job, so the item always comes first."""
    from . import bridge
    first = g.bases[0] if g.bases else variations[0].row
    return bridge.send(first, "daz", options, queue_dir, action="import_set",
                       extra={"set": job_set(g, variations, copies)})


# ------------------------------------------------------------------ reading in a separate process
class Reader:
    """read_loader() in a helper process, one file at a time. Large files take seconds to parse,
    and in the app itself the window would stand still for that long."""

    def __init__(self):
        flags = 0x08000000 | 0x00004000 if sys.platform.startswith("win") else 0   # no window, low priority
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "assetloom.bases"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="ascii", creationflags=flags,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def read(self, path: str) -> list[dict]:
        """Raises OSError when the helper died on this file."""
        self.proc.stdin.write(json.dumps(path) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise OSError("the reader stopped (code %s)" % self.proc.wait(5))
        return json.loads(line)

    def close(self) -> None:
        try:
            self.proc.stdin.close()          # the helper ends when its input does
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def main() -> int:
    """Paths in, their contents out, one JSON line each."""
    for line in sys.stdin:
        try:
            got = read_loader(json.loads(line))
        except Exception:
            got = []
        sys.stdout.write(json.dumps(got) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
