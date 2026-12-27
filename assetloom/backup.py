"""Backups of what you added to the library yourself: favorites, ratings, tags, notes, adult marks,
collections and saved searches. Asset files are not in it; the list of assets can always be
scanned again, but these can't.

Assets are remembered by library folder name and path inside it (see sync.portable_key), so
a backup also fits after a library moved to another drive or computer."""
from __future__ import annotations

import gzip
import json
import os
import re
import time

from . import config, sync

VERSION = 1
KEEP = 14                      # newest automatic backups kept
EVERY = 20 * 3600              # at most one automatic backup in this many seconds
_NAME = re.compile(r"^assetloom-(auto|manual|before-restore)-\d{8}-\d{6}(-\d+)?\.json\.gz$")


def folder() -> str:
    return os.path.join(config.HOME, "backups")


def snapshot(index) -> dict:
    _, id_to_key = sync._key_maps(index, used_only=True)
    assets = {}
    for u in index.all_user_data():
        k = id_to_key.get(u["asset_id"])
        if not k:
            continue
        d = {}
        if u["favorite"]:
            d["favorite"] = True
        if u["tags"]:
            d["tags"] = u["tags"]
        if u["note"]:
            d["note"] = u["note"]
        if u["rating"]:
            d["rating"] = u["rating"]
        if u["adult"] is not None:
            d["adult"] = bool(u["adult"])
        for mark in ("miss_ok", "hidden"):
            if u[mark]:
                d[mark] = True
        for mark in index.LISTS:
            if u[mark] is not None:
                d[mark] = bool(u[mark])
        if u["last_used"]:
            d["used"] = u["last_used"]
        if d:
            assets[k] = d
    colls = {c["name"]: {"color": c["color"], "items": sorted(
        id_to_key[a] for a in index.collection_assets(c["id"]) if a in id_to_key)}
        for c in index.collections()}
    return {"assetloom_backup": VERSION, "written": time.time(), "assets": assets, "collections": colls,
            "hidden_dirs": index.hidden_dirs(),
            "libraries": [{"path": r["path"], "name": r["name"], "kind": r["kind"]} for r in index.libraries()],
            "searches": {r["name"]: r["query"] for r in index.saved_searches()},
            "search_views": {r["name"]: r["view"] for r in index.saved_searches() if r["view"]}}


def summary(state: dict) -> dict:
    a = (state.get("assets") or {}).values()
    return {"written": state.get("written") or 0,
            "favorites": sum(1 for d in a if d.get("favorite")), "tagged": sum(1 for d in a if d.get("tags")),
            "rated": sum(1 for d in a if d.get("rating")), "collections": len(state.get("collections") or {}),
            "searches": len(state.get("searches") or {})}


def _content(state: dict) -> str:
    return json.dumps({k: v for k, v in state.items() if k != "written"}, sort_keys=True)


def is_empty(state: dict) -> bool:
    return not (state["assets"] or state["collections"] or state["searches"])


def write(index, kind: str = "manual", state: dict | None = None) -> str:
    state = state or snapshot(index)
    os.makedirs(folder(), exist_ok=True)
    stem = os.path.join(folder(), "assetloom-%s-%s" % (kind, time.strftime("%Y%m%d-%H%M%S")))
    path, n = stem + ".json.gz", 1
    while os.path.exists(path):
        path, n = "%s-%d.json.gz" % (stem, n), n + 1
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)
    os.replace(tmp, path)
    return path


def read(path: str) -> dict:
    """Raises ValueError when the file is not an AssetLoom backup or is damaged."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, EOFError, ValueError) as exc:
        raise ValueError("This backup can't be read: %s" % exc) from exc
    if not isinstance(state, dict) or not state.get("assetloom_backup"):
        raise ValueError("This is not an AssetLoom backup.")
    if state["assetloom_backup"] > VERSION:
        raise ValueError("This backup was made by a newer version of AssetLoom.")
    return state


def files() -> list[str]:
    """Backups in the backup folder, newest first."""
    try:
        got = [os.path.join(folder(), n) for n in os.listdir(folder()) if _NAME.match(n)]
    except OSError:
        return []
    return sorted(got, key=os.path.getmtime, reverse=True)


def automatic(index) -> str:
    """Make the daily backup when it is due and something changed. Returns its path or ''.
    Only automatic backups beyond the newest KEEP are removed, never the ones made by hand."""
    old = [f for f in files() if "-auto-" in os.path.basename(f)]
    if old and time.time() - os.path.getmtime(old[0]) < EVERY:
        return ""
    state = snapshot(index)
    if is_empty(state):
        return ""              # an emptied or brand-new library must not push out good backups
    if old:
        try:
            if _content(read(old[0])) == _content(state):
                return ""
        except ValueError:
            pass
    path = write(index, "auto", state)
    for f in old[KEEP - 1:]:
        try:
            os.remove(f)
        except OSError:
            pass
    return path


def restore(index, state: dict, replace: bool = False) -> dict:
    """Put a backup back. Normally it only adds: what you have now stays. With ``replace`` the
    library ends up exactly as in the backup. Assets that are not in the library now are counted
    in 'unmatched' (scan the library first, then restore again)."""
    key_to_id, _ = sync._key_maps(index)
    out = {"assets": 0, "collections": 0, "searches": 0, "unmatched": 0}
    tags, rows, notes = [], [], []
    known = {}
    for k, d in state["assets"].items():
        aid = key_to_id.get(k)
        if aid:
            known[aid] = d
        else:
            out["unmatched"] += 1
    now = {u["asset_id"]: u for u in index.all_user_data()}
    if replace:
        tags += [("", a) for a, u in now.items() if u["tags"] and a not in known]
        notes += [("", a) for a, u in now.items() if u["note"] and a not in known]
        with index.conn:
            index.conn.execute("UPDATE user_data SET favorite=0, rating=0, adult=NULL, miss_ok=0, hidden=0, in_design=NULL, in_tailor=NULL")
            index.conn.execute("DELETE FROM collections")
            index.conn.execute("DELETE FROM saved_searches")
    for aid, d in known.items():
        u = now.get(aid)
        mine = [t.strip() for t in ((u["tags"] if u else "") or "").split(",") if t.strip()]
        theirs = [t.strip() for t in (d.get("tags") or "").split(",") if t.strip()]
        low = {t.lower() for t in mine}
        new = theirs if replace else mine + [t for t in theirs if t.lower() not in low]
        if new != mine:
            tags.append((", ".join(new), aid))
        fav = bool(d.get("favorite")) or (not replace and bool(u and u["favorite"]))
        rating = d.get("rating") or 0
        adult = d.get("adult")
        if not replace and u:
            rating = u["rating"] or rating
            adult = u["adult"] if u["adult"] is not None else adult
        used = max(d.get("used") or 0, (u["last_used"] if u else 0) or 0) or None
        note = d.get("note") or ""
        if not replace and u and u["note"]:
            note = u["note"]
        notes.append((note, aid))
        marks = [int(bool(d.get(m)) or (not replace and bool(u and u[m]))) for m in ("miss_ok", "hidden")]
        for m in index.LISTS:
            v = u[m] if not replace and u and u[m] is not None else d.get(m)
            marks.append(None if v is None else int(bool(v)))
        rows.append((int(fav), int(rating), None if adult is None else int(adult), used, *marks, aid))
    with index.conn:
        for r in rows:
            index._ensure_user(r[-1])
        index.conn.executemany(
            "UPDATE user_data SET favorite=?, rating=?, adult=?, last_used=?, miss_ok=?, hidden=?, in_design=?, in_tailor=? "
            "WHERE asset_id=?", rows)
    index.set_many_tags(tags)
    for note, aid in notes:
        index.set_note(aid, note)
    out["assets"] = len(rows)
    for name, c in state["collections"].items():
        cid = index.add_collection(name, c.get("color") or "#d9822b")
        index.add_to_collection(cid, [key_to_id[k] for k in c.get("items", []) if k in key_to_id])
        out["collections"] += 1
    with index.conn:
        if replace:
            index.conn.execute("DELETE FROM hidden_dirs")
        index.conn.executemany("INSERT OR IGNORE INTO hidden_dirs VALUES (?)",
                               [(d,) for d in state.get("hidden_dirs") or []])
    have = {r["name"] for r in index.saved_searches()}
    for name, q in state["searches"].items():
        if name not in have:
            index.save_search(name, q, (state.get("search_views") or {}).get(name))
            out["searches"] += 1
    return out
