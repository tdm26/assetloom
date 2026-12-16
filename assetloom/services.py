"""Operations shared by the UI and the MCP server."""
from __future__ import annotations

import os

from . import config
from .db import DufCache, Index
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
    assets = scan_root(row["path"], include_dsf, progress=progress, cancelled=cancelled,
                       duf_reader=cache)
    if cancelled and cancelled():
        return 0
    cache.flush()
    return index.replace_library_assets(lib_id, assets)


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


def export_daz_index(index, path: str | None = None, thumb_dir: str | None = None) -> str:
    """Write the library list the in-DAZ AssetLoom Browser reads (DAZ Script can't open
    SQLite). Only assets DAZ Studio can use are listed."""
    import json as _json
    from . import config as _config
    from .db import WORKS_WITH_SQL
    path = path or os.path.join(_config.HOME, "daz_index.json")
    thumb_dir = thumb_dir or _config.THUMB_DIR
    libs = {r["id"]: r["name"] for r in index.libraries()}
    out = []
    for r in index.search(limit=10 ** 7, works_with="daz", sort="name"):
        thumb = os.path.join(thumb_dir, "rendered", r.id + ".png")
        if not os.path.exists(thumb):
            thumb = os.path.join(thumb_dir, "%s_256.jpg" % r.id)
        if not os.path.exists(thumb):
            thumb = r.preview or ""
        res_maps = r.meta.get("res_maps") or {}
        out.append({
            "id": r.id, "type": r.type, "subtype": r.subtype, "name": r.name,
            "primary": r.primary_path.replace("\\", "/"),
            "files": [f.replace("\\", "/") for f in r.files] if r.type == "model" else [],
            "maps": {k: v.replace("\\", "/") for k, v in r.maps.items()},
            "res_maps": {res: {k: v.replace("\\", "/") for k, v in mm.items()}
                         for res, mm in res_maps.items()},
            "default_res": next((k for k, mm in res_maps.items() if mm == r.maps), ""),
            "thumb": thumb.replace("\\", "/"), "fav": bool(r.favorite), "tags": r.tags,
            "lib": libs.get(r.library_id, ""), "dir": r.dir.replace("\\", "/"),
            "rating": r.rating, "product": r.meta.get("product", ""), "figure": r.meta.get("figure", ""),
            "category": r.meta.get("category", ""),
        })
        # big DAZ libraries: leave out empty fields to keep the file small for DAZ Script
        out[-1] = {k: v for k, v in out[-1].items() if v or k in ("id", "type", "name", "primary", "lib")}
    figures = sorted({a["figure"] for a in out if a.get("figure")})
    cats: dict[str, set] = {}
    for a in out:
        if a.get("type") in ("daz", "poser") and a.get("subtype"):
            cats.setdefault(a["subtype"], set())
            if "/" in a.get("category", ""):
                cats[a["subtype"]].add(a["category"])
    categories = [[sub, sorted(cats[sub], key=str.lower)] for sub in sorted(cats, key=str.lower)]
    data = {"version": 3, "libraries": sorted(set(libs.values())), "figures": figures,
            "categories": categories, "assets": out}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        _json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return path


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
