"""Cloud syncing, team sharing and asset packs, all folder based.

* Cloud sync: pick a folder that OneDrive / Dropbox / Google Drive / iCloud already
  syncs. Each computer writes its own ``devices/<device>.json`` with favorites,
  tags, collections and saved searches, and merges everyone else's. Nothing is
  uploaded to an AssetLoom server, because there isn't one.
* Team sharing: a team folder on a NAS or shared drive. Members publish assets into
  it (it is scanned like any library, with the network-optimised scanner) and share
  tags, notes and collections through ``.assetloom-team/members/<user>.json``.
* Asset packs (.alpack): a zip of an asset selection plus a manifest with its tags,
  to hand to someone outside the team.

Assets are matched across computers by a *portable key*: the library's folder name
plus the path inside it, so ``D:/Assets/Wood/oak.fbx`` on one machine matches
``/Volumes/Assets/Wood/oak.fbx`` on another.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import time
import zipfile

from . import fileops

SYNC_VERSION = 1
TEAM_DIR = ".assetloom-team"


def device_name() -> str:
    return (platform.node() or "this-computer").replace(" ", "-")


def portable_key(lib_path: str, primary: str) -> str:
    lib_name = os.path.basename(lib_path.rstrip("\\/")).lower()
    try:
        rel = os.path.relpath(primary, lib_path)
    except ValueError:
        rel = os.path.basename(primary)
    return lib_name + "|" + rel.replace("\\", "/").lower()


def _key_maps(index, used_only: bool = False):
    """``used_only``: just the items with tags, stars... or in a collection. In a big library that is
    a few of 280,000, and going through all of them takes seconds."""
    libs = {r["id"]: r["path"] for r in index.libraries()}
    key_to_id, id_to_key = {}, {}
    for r in index.conn.execute("SELECT id, library_id, primary_path FROM assets" + (
            " WHERE id IN (SELECT asset_id FROM user_data UNION SELECT asset_id FROM collection_items)"
            if used_only else "")):
        lp = libs.get(r["library_id"])
        if not lp:
            continue
        k = portable_key(lp, r["primary_path"])
        key_to_id[k] = r["id"]
        id_to_key[r["id"]] = k
    return key_to_id, id_to_key


# ------------------------------------------------------------------ export / merge
def export_state(index, author: str) -> dict:
    """Snapshot of this computer's user data, keyed portably."""
    _, id_to_key = _key_maps(index, used_only=True)
    assets = {}
    for u in index.all_user_data():
        k = id_to_key.get(u["asset_id"])
        if not k:
            continue
        if not (u["favorite"] or u["tags"]):
            continue
        assets[k] = {"favorite": bool(u["favorite"]), "tags": u["tags"] or "",
                     "t": u["last_used"] or 0}
    colls = {}
    for c in index.collections():
        colls[c["name"]] = {"color": c["color"],
                            "items": sorted(id_to_key[a] for a in index.collection_assets(c["id"])
                                            if a in id_to_key)}
    saved = index.saved_searches()
    searches = {r["name"]: r["query"] for r in saved}
    return {"version": SYNC_VERSION, "author": author, "device": device_name(),
            "written": time.time(), "assets": assets, "collections": colls,
            "searches": searches, "search_views": {r["name"]: r["view"] for r in saved if r["view"]}}


def merge_state(index, state: dict, key_to_id: dict | None = None) -> dict:
    """Merge another computer's / member's snapshot into this index.

    Favorites and tags are unioned (nothing is ever removed by a sync), collections
    are unioned by name, saved searches are added if missing. ``key_to_id``: from _key_maps, to merge several.
    """
    if key_to_id is None:
        key_to_id, _ = _key_maps(index)
    stats = {"assets": 0, "collections": 0, "searches": 0, "unmatched": 0}
    tag_updates = []
    for k, d in (state.get("assets") or {}).items():
        aid = key_to_id.get(k)
        if not aid:
            stats["unmatched"] += 1
            continue
        cur = index.get(aid)
        if cur is None:             # a scan took it out meanwhile
            continue
        if d.get("favorite") and not cur.favorite:
            index.set_favorite(aid, True)
            stats["assets"] += 1
        theirs = [t.strip() for t in (d.get("tags") or "").split(",") if t.strip()]
        mine = [t.strip() for t in cur.tags.split(",") if t.strip()]
        merged = mine + [t for t in theirs if t.lower() not in {m.lower() for m in mine}]
        if merged != mine:
            tag_updates.append((", ".join(merged), aid))
            stats["assets"] += 1
    index.set_many_tags(tag_updates)
    for name, c in (state.get("collections") or {}).items():
        cid = index.add_collection(name, c.get("color", "#d9822b"))
        ids = [key_to_id[k] for k in c.get("items", []) if k in key_to_id]
        before = set(index.collection_assets(cid))
        index.add_to_collection(cid, ids)
        if set(ids) - before:
            stats["collections"] += 1
    existing = {r["name"] for r in index.saved_searches()}
    for name, q in (state.get("searches") or {}).items():
        if name not in existing:
            index.save_search(name, q, (state.get("search_views") or {}).get(name))
            stats["searches"] += 1
    return stats


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def _read_states(folder: str, skip: str) -> list[dict]:
    out = []
    if not os.path.isdir(folder):
        return out
    for n in sorted(os.listdir(folder)):
        if not n.endswith(".json") or n == skip:
            continue
        try:
            with open(os.path.join(folder, n), encoding="utf-8") as fh:
                st = json.load(fh)
            if isinstance(st, dict):
                out.append(st)
        except (OSError, ValueError):
            continue   # half-synced file; next round will get it
    return out


def cloud_sync(index, sync_folder: str, author: str) -> dict:
    """Two-way sync through a cloud-synced folder. Returns merge statistics."""
    devdir = os.path.join(sync_folder, "AssetLoom Sync", "devices")
    mine = device_name() + ".json"
    total = {"assets": 0, "collections": 0, "searches": 0, "unmatched": 0, "devices": 0}
    states = _read_states(devdir, mine)
    keys = _key_maps(index)[0] if states else {}
    for st in states:
        r = merge_state(index, st, keys)
        total["devices"] += 1
        for k in r:
            total[k] += r[k]
    _write_json(os.path.join(devdir, mine), export_state(index, author))
    index.set_state("last_cloud_sync", str(time.time()))
    return total


def upload_to_cloud(rows, sync_folder: str) -> int:
    """Copy asset files into the sync folder so they reach your other computers."""
    dest_root = os.path.join(sync_folder, "AssetLoom Sync", "Assets")
    n = 0
    for r in rows:
        dest = os.path.join(dest_root, fileops.safe_name(r.name))
        try:
            fileops.move_asset(r, dest, copy=True)
            n += 1
        except fileops.FileOpError:
            continue   # already there
    return n


# ------------------------------------------------------------------ team
def team_init(team_folder: str, team_name: str) -> str:
    meta = os.path.join(team_folder, TEAM_DIR, "team.json")
    if not os.path.exists(meta):
        _write_json(meta, {"name": team_name, "created": time.time(), "version": SYNC_VERSION})
    os.makedirs(os.path.join(team_folder, TEAM_DIR, "members"), exist_ok=True)
    os.makedirs(os.path.join(team_folder, "Published"), exist_ok=True)
    return meta


def team_info(team_folder: str) -> dict:
    try:
        with open(os.path.join(team_folder, TEAM_DIR, "team.json"), encoding="utf-8") as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        return {}
    mdir = os.path.join(team_folder, TEAM_DIR, "members")
    info["members"] = sorted(n[:-5] for n in os.listdir(mdir) if n.endswith(".json")) \
        if os.path.isdir(mdir) else []
    return info


def team_sync(index, team_folder: str, user: str) -> dict:
    """Share tags/favorites/collections with the team (only for assets that live
    in the team folder or are matched by portable key)."""
    mdir = os.path.join(team_folder, TEAM_DIR, "members")
    mine = fileops.safe_name(user) + ".json"
    total = {"assets": 0, "collections": 0, "searches": 0, "unmatched": 0, "members": 0}
    states = _read_states(mdir, mine)
    keys = _key_maps(index)[0] if states else {}
    for st in states:
        st = dict(st)
        st["assets"] = {k: {"tags": v.get("tags", ""), "favorite": False}
                        for k, v in (st.get("assets") or {}).items()}   # favorites stay personal
        r = merge_state(index, st, keys)
        total["members"] += 1
        for k in r:
            total[k] += r[k]
    state = export_state(index, user)
    team_lib = os.path.basename(team_folder.rstrip("\\/")).lower() + "|"
    state["assets"] = {k: v for k, v in state["assets"].items() if k.startswith(team_lib)}
    state["collections"] = {n: c for n, c in state["collections"].items()
                            if any(i.startswith(team_lib) for i in c["items"])}
    _write_json(os.path.join(mdir, mine), state)
    return total


def publish_to_team(rows, team_folder: str, user: str) -> int:
    n = 0
    for r in rows:
        dest = os.path.join(team_folder, "Published", fileops.safe_name(r.type.title() + "s"),
                            fileops.safe_name(r.name))
        try:
            fileops.move_asset(r, dest, copy=True)
            n += 1
        except fileops.FileOpError:
            continue
    return n


# ------------------------------------------------------------------ packs
def export_pack(rows, dest_zip: str, author: str = "") -> int:
    manifest = {"version": SYNC_VERSION, "author": author, "created": time.time(), "assets": []}
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for i, r in enumerate(rows):
            folder = "%03d_%s" % (i, fileops.safe_name(r.name))
            files = []
            for f in r.files:
                try:
                    rel = os.path.relpath(f, r.dir)
                except ValueError:
                    rel = os.path.basename(f)
                if rel.startswith(".."):
                    rel = os.path.basename(f)
                arc = folder + "/" + rel.replace("\\", "/")
                z.write(f, arc)
                files.append(arc)
            manifest["assets"].append({"name": r.name, "type": r.type, "subtype": r.subtype,
                                       "tags": r.tags, "folder": folder, "files": files})
        z.writestr("assetloom-pack.json", json.dumps(manifest, indent=1))
    return len(rows)


def import_pack(zip_path: str, dest_dir: str) -> dict:
    """Extract a pack (safely: no paths outside dest_dir) and return its manifest."""
    dest_dir = os.path.abspath(dest_dir)
    with zipfile.ZipFile(zip_path) as z:
        try:
            manifest = json.loads(z.read("assetloom-pack.json"))
        except KeyError:
            manifest = {"assets": []}
        for info in z.infolist():
            if info.filename == "assetloom-pack.json" or info.is_dir():
                continue
            target = os.path.abspath(os.path.join(dest_dir, info.filename))
            if not target.startswith(dest_dir + os.sep):
                continue    # zip-slip guard
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return manifest


def apply_pack_tags(index, manifest: dict, dest_dir: str) -> int:
    """After the imported folder has been scanned, restore the pack's tags."""
    n = 0
    for a in manifest.get("assets", []):
        if not a.get("tags") or not a.get("files"):
            continue
        primary = os.path.abspath(os.path.join(dest_dir, a["files"][0]))
        folder = os.path.dirname(primary)
        for r in index.search(dir_prefix=folder):
            if r.name == a["name"]:
                index.set_tags(r.id, a["tags"])
                n += 1
    return n
