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
