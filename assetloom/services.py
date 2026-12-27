"""Operations shared by the UI and the MCP server."""
from __future__ import annotations

import os

from . import config
from .db import DufCache, Index
from . import scanner
from .scanner import scan_root


def ensure_library(index: Index, path: str, kind: str = "general") -> int:
    lib = index.library_for_path(path)
    if lib is not None:
        return lib["id"]
    os.makedirs(path, exist_ok=True)
    return index.add_library(path, kind=kind)


def rescan_library(index: Index, lib_id: int, include_dsf: bool = False, progress=None,
                   cancelled=None) -> int:
    row = next((r for r in index.libraries() if r["id"] == lib_id), None)
    if row is None or not os.path.isdir(row["path"]):
        return 0
    cache = DufCache(index)
    scanner.UNREAD.clear()
    assets = scan_root(row["path"], include_dsf, progress=progress, cancelled=cancelled,
                       duf_reader=cache)
    if cancelled and cancelled():
        return 0
    if scanner.gone_away(row["path"]) and index.conn.execute(
            "SELECT 1 FROM assets WHERE library_id=? LIMIT 1", (lib_id,)).fetchone():
        return 0                        # its drive went off: the items are not deleted
    cache.flush()
    return index.replace_library_assets(lib_id, assets, unread=[d for d in scanner.UNREAD if os.path.lexists(d)],
                                        failed=set(cache.failed))


def rescan_path(index: Index, path: str, include_dsf: bool = False) -> int:
    """Rescan the library that contains ``path`` (adding the folder if needed)."""
    return rescan_library(index, ensure_library(index, path), include_dsf)


def open_index() -> Index:
    config.ensure_dirs()
    return Index(config.DB_PATH)


def row_dict(r) -> dict:
    return {"id": r.id, "name": r.name, "type": r.type, "category": r.subtype,
            "formats": r.formats, "maps": sorted(r.maps), "resolution": r.resolution,
            "folder": r.dir, "main_file": r.primary_path, "size_mb": round(r.size / 1048576, 2),
            "tags": r.tags, "favorite": r.favorite,
            "author": r.meta.get("author", "")}


def daz_roots(index) -> list[str]:
    """Every DAZ content library folder the app knows about."""
    from . import classify, dazmeta
    def is_library(d):
        try:
            return {"data", "runtime"} <= {n.lower() for n in os.listdir(d)}
        except OSError:
            return False

    libs = index.libraries()
    cands = [r["path"] for r in libs if r["kind"] == "daz" or is_library(r["path"])]
    # Added folders that are no content library themselves can hold one further down. (One that is needs no
    # look inside: what lies in it is left out below. This ran for each click on an item, for two seconds.)
    seen: dict = {}
    for lib in libs:
        if is_library(lib["path"]):
            continue
        for (pp,) in index.conn.execute(
                "SELECT primary_path FROM assets WHERE library_id=? AND type='daz' GROUP BY dir LIMIT 300", (lib["id"],)):
            root = classify.daz_library_root(pp, seen)
            if root:
                cands.append(root)
    cands += dazmeta.find_daz_content_dirs()
    cands = list(dict.fromkeys(cands))      # each folder is looked at once, not once per item in it
    out, have = [], set()
    whole = [os.path.normcase(os.path.normpath(c)) for c in cands if is_library(c)]
    for c in cands:
        # "<library>/Props" with a data folder in it is a product unpacked in the wrong place:
        # DAZ Studio does not look there, so it is no library of its own
        n = os.path.normcase(os.path.normpath(c))
        if any(n != w and n.startswith(w.rstrip("\\/") + os.sep) for w in whole):
            continue
        if n not in have and os.path.isdir(c):  # "E:/Lib/" and "E:\\Lib" are one library
            have.add(n)
            out.append(c)
    return out


def export_daz_index(index, path: str | None = None, thumb_dir: str | None = None) -> str:
    """Write the library list the in-DAZ AssetLoom Browser reads (DAZ Script can't open
    SQLite). Only assets DAZ Studio can use are listed.

    Format 4 is compact so DAZ Script can load a 250,000-item library: folders,
    categories, figures and products are stored once in tables, and each asset is a
    short row of ``[name, dir, file, type, subtype, figure, category, product, library,
    thumb, flags, tags, id]`` that points into them (see :func:`read_daz_index`)."""
    import json as _json
    from . import config as _config
    path = path or os.path.join(_config.HOME, "daz_index.json")
    thumb_dir = thumb_dir or _config.THUMB_DIR
    libs = {r["id"]: r["name"] for r in index.libraries()}
    try:        # one listing each instead of two disk checks per asset
        cached = set(os.listdir(thumb_dir))
    except OSError:
        cached = set()
    try:
        rendered = set(os.listdir(os.path.join(thumb_dir, "rendered")))
    except OSError:
        rendered = set()

    tables: dict[str, dict[str, int]] = {k: {"": 0} for k in ("dirs", "subs", "figs", "cats", "prods", "libs")}
    types = ["daz", "poser", "material", "model", "hdri", "image"]

    def ref(table: str, value: str) -> int:
        t = tables[table]
        i = t.get(value)
        if i is None:
            i = t[value] = len(t)
        return i

    from . import bases
    bases.ensure_tables(index)
    rows, extra = [], {}
    wants, made = {}, {}        # preset row -> (path, id) of the item it is for; path or id -> its row
    from types import SimpleNamespace
    from .db import WORKS_WITH_SQL
    # only the columns the Browser needs: 250,000 full rows take 20 s, this takes 3
    sql = ("SELECT a.id, a.library_id, a.type, a.subtype, a.name, a.dir, a.primary_path, a.preview, "
           "CASE WHEN a.type IN ('daz','poser') THEN NULL ELSE a.files END, "
           "CASE WHEN a.type IN ('daz','poser') THEN NULL ELSE a.maps END, "
           "json_extract(a.meta, '$.figure'), json_extract(a.meta, '$.category'), "
           "json_extract(a.meta, '$.product'), "
           "CASE WHEN a.type IN ('daz','poser') THEN NULL ELSE json_extract(a.meta, '$.res_maps') END, "
           "COALESCE(json_extract(a.meta, '$.fits_name'), json_extract(a.meta, '$.fits_item')), "
           "u.favorite, u.rating, u.tags, json_extract(a.meta, '$.item_id'), "
           "json_extract(a.meta, '$.fits_item'), json_extract(a.meta, '$.fits_path') "
           "FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id "
           "WHERE %s AND a.id NOT IN (SELECT asset_id FROM asset_copies) AND COALESCE(u.hidden, 0) = 0 "
           "ORDER BY a.name COLLATE NOCASE" % WORKS_WITH_SQL["daz"])
    for (aid, lib_id, typ, sub, name, adir, primary, preview, files, maps, fig, cat, prod, resm,
         fits, fav, rating, tags, item_id, fits_item, fits_path) in index.conn.execute(sql):
        if typ not in types:
            continue
        r = SimpleNamespace(
            id=aid, library_id=lib_id, type=typ, subtype=sub or "", name=name, dir=adir,
            primary_path=primary, preview=preview, files=_json.loads(files) if files else [],
            maps=_json.loads(maps) if maps else {}, favorite=bool(fav), rating=rating or 0, tags=tags or "",
            meta={"figure": fig, "category": cat, "product": prod,
                  "res_maps": _json.loads(resm) if resm else {}})
        d = r.dir.replace("\\", "/")
        primary = r.primary_path.replace("\\", "/")
        fname = primary.rsplit("/", 1)[-1]
        stem = fname.rsplit(".", 1)[0]
        prev = (r.preview or "").replace("\\", "/")
        rid = 0
        if r.id + ".png" in rendered:
            thumb, rid = 5, r.id
        elif r.type in ("daz", "poser") and prev:       # DAZ's own picture, no cache needed
            pd, _, pn = prev.rpartition("/")
            thumb = ({fname + ".png": 1, stem + ".tip.png": 2, stem + ".png": 3}.get(pn) or "./" + pn) \
                if pd == d else prev
        elif "%s_256.jpg" % r.id in cached:
            thumb, rid = 4, r.id
        else:
            thumb = prev or 0
        m = r.meta or {}
        row = [r.name, ref("dirs", d), 0 if fname == r.name + ".duf" else fname, types.index(r.type),
               ref("subs", r.subtype or ""), ref("figs", m.get("figure") or ""),
               ref("cats", m.get("category") or ""), ref("prods", m.get("product") or ""),
               ref("libs", libs.get(r.library_id, "")), thumb,
               (1 if r.favorite else 0) + 2 * (r.rating or 0), r.tags or 0, rid]
        while row and row[-1] == 0:                 # trailing zeros are implied
            row.pop()
        res_maps = m.get("res_maps") or {}
        if r.maps or res_maps or r.type == "model":
            extra[str(len(rows))] = {k: v for k, v in {
                "files": [f.replace("\\", "/") for f in r.files] if r.type == "model" else [],
                "maps": {k: v.replace("\\", "/") for k, v in r.maps.items()},
                "res_maps": {res: {k: v.replace("\\", "/") for k, v in mm.items()}
                             for res, mm in res_maps.items()},
                "default_res": next((k for k, mm in res_maps.items() if mm == r.maps), ""),
            }.items() if v}
        if fits:        # the one item a preset was made for: the Browser applies it there
            extra[str(len(rows))] = {"made_for": fits.rstrip("/").rsplit("/", 1)[-1]}
            if fits_item and typ == "daz" and sub in bases.VARIATIONS:
                wants[len(rows)] = (fits_path, fits_item)
        if typ == "daz" and sub not in bases.NOT_LOADERS:
            made[r.primary_path] = (len(rows), aid)
            if item_id and not fits:
                made.setdefault(item_id, (len(rows), aid))
        rows.append(row)

    # the Browser loads the item a preset was made for together with it
    named = set()
    for i, (own, item_id) in wants.items():
        if own in made or item_id in made:
            at, base_id = made[own if own in made else item_id]
            extra[str(i)]["base"] = at
            if at not in named:
                named.add(at)
                got = index.conn.execute("SELECT items FROM daz_loads WHERE asset_id=?", (base_id,)).fetchone()
                nodes = [x["node"] for x in _json.loads(got[0])][:12] if got else []
                if nodes:
                    extra.setdefault(str(at), {})["nodes"] = nodes

    def table(name: str) -> list[str]:
        return [k for k, _ in sorted(tables[name].items(), key=lambda kv: kv[1])]

    subs, cats_t = table("subs"), table("cats")
    cats: dict[str, set] = {}
    for row in rows:
        row = row + [0] * (7 - len(row))
        if row[3] < 2 and row[4]:
            cats.setdefault(subs[row[4]], set())
            if "/" in cats_t[row[6]]:
                cats[subs[row[4]]].add(cats_t[row[6]])
    data = {"version": 4, "libraries": sorted(set(libs.values())),
            "figures": sorted(x for x in tables["figs"] if x),
            "categories": [[sub, sorted(cats[sub], key=str.lower)] for sub in sorted(cats, key=str.lower)],
            "types": types, "thumb_dir": thumb_dir.replace("\\", "/"),
            "dirs": table("dirs"), "subs": subs, "figs": table("figs"), "cats": cats_t,
            "prods": table("prods"), "libs": table("libs"), "rows": rows, "extra": extra}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        _json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return path


def read_daz_index(path: str) -> dict:
    """Load ``daz_index.json`` and expand its rows into plain dicts under ``assets``
    (what the DAZ Browser script does row by row; used by tests and tools)."""
    import json as _json
    with open(path, encoding="utf-8") as fh:
        data = _json.load(fh)
    td = data["thumb_dir"]
    out = []
    for i, row in enumerate(data["rows"]):
        row = row + [0] * (13 - len(row))
        name, d, fname, t, s, f, c, p, lib, thumb, flags, tags, rid = row
        folder = data["dirs"][d]
        fname = fname or name + ".duf"
        stem = fname.rsplit(".", 1)[0]
        if isinstance(thumb, int):
            thumb = {0: "", 1: "%s/%s.png" % (folder, fname), 2: "%s/%s.tip.png" % (folder, stem),
                     3: "%s/%s.png" % (folder, stem), 4: "%s/%s_256.jpg" % (td, rid),
                     5: "%s/rendered/%s.png" % (td, rid)}[thumb]
        elif thumb.startswith("./"):
            thumb = folder + thumb[1:]
        a = {"type": data["types"][t], "subtype": data["subs"][s], "name": name,
             "primary": folder + "/" + fname, "dir": folder, "thumb": thumb, "fav": bool(flags & 1),
             "rating": flags >> 1, "tags": tags or "", "lib": data["libs"][lib],
             "product": data["prods"][p], "figure": data["figs"][f], "category": data["cats"][c]}
        a.update(data["extra"].get(str(i), {}))
        out.append(a)
    data["assets"] = out
    return data


def installed_daz_script_version(dest_dir: str) -> str | None:
    """Version of the AssetLoom scripts installed in ``dest_dir`` (None if not installed)."""
    import re as _re
    try:
        with open(os.path.join(dest_dir, "AssetLoom Browser.dsa"), encoding="utf-8", errors="ignore") as fh:
            m = _re.search(r'AL_VERSION = "([^"]*)"', fh.read(20000))
    except OSError:
        return None
    return m.group(1) if m else "0"


# the first scripts that put styles on the right piece of clothing (import_set, on every copy)
DAZ_LISTENER_NEEDED = (0, 8, 20)


def old_daz_listener(home: str | None = None) -> str:
    """Version of the 'stay running' listener that is running in DAZ Studio now, when it is too
    old for the jobs this app sends. '' when it is new enough, or none is running."""
    import re as _re
    import time as _time
    home = home or config.HOME
    try:
        # the listener writes this file every 1.5 seconds; it is busy while it loads something
        if _time.time() - os.path.getmtime(os.path.join(home, "queue", "daz.listening")) > 30:
            return ""
        with open(os.path.join(home, "logs", "daz.log"), "rb") as fh:
            fh.seek(max(0, os.path.getsize(fh.name) - 400_000))
            text = fh.read().decode("utf-8", "ignore")
    except OSError:
        return ""
    found = _re.findall(r"Listener \(stay running\) (\d+(?:\.\d+)+) started", text)
    if found and tuple(int(x) for x in found[-1].split(".")) < DAZ_LISTENER_NEEDED:
        return found[-1]
    return ""


def refresh_daz_scripts(src_dir: str, dest_dirs) -> list[str]:
    """Bring already-installed DAZ scripts up to this app's version (they must match the
    library list the app writes). Folders without the scripts are left alone."""
    from . import __version__ as _v
    done = []
    seen = set()
    for d in dest_dirs:
        key = os.path.normcase(os.path.abspath(d))
        if key in seen:
            continue
        seen.add(key)
        have = installed_daz_script_version(d)
        if have is not None and have != _v:
            try:
                build_daz_scripts(src_dir, d)
                done.append(d)
            except OSError:
                pass            # read-only or unplugged drive: the user can reinstall later
    return done


def build_daz_scripts(src_dir: str, dest_dir: str, home: str | None = None) -> list[str]:
    """Write the DAZ scripts with the shared core pasted in and the AssetLoom data folder
    filled in. Returns the files written."""
    from . import config as _config
    home = (home or _config.HOME).replace("\\", "/")
    with open(os.path.join(src_dir, "assetloom_core.dsi"), encoding="utf-8") as fh:
        from . import __version__ as _v
        core = fh.read().replace("%%ASSETLOOM_HOME%%", home).replace("%%ASSETLOOM_VERSION%%", _v)
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    for name in sorted(os.listdir(src_dir)):
        if not name.endswith(".dsa"):
            continue
        with open(os.path.join(src_dir, name), encoding="utf-8") as fh:
            text = fh.read().replace("// %%ASSETLOOM_CORE%%", core)
        out = os.path.join(dest_dir, name)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(out)
        icon = os.path.join(src_dir, os.path.splitext(name)[0] + ".png")
        if os.path.exists(icon):
            import shutil as _sh
            _sh.copyfile(icon, os.path.splitext(out)[0] + ".png")
    return written
