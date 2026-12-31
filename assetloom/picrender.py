"""New pictures of DAZ items, rendered in DAZ Studio.

A tiny picture can't be enlarged to 4K without the AI inventing the detail. Rendering the item
again uses its real mesh and full-size textures, so the detail is real. DAZ Studio is started
in the background (its own instance, so an open DAZ Studio is not disturbed) with the
"AssetLoom Render Picture" script. A material or style preset brings the item it belongs to
(found by :mod:`bases`), and worn items are fitted to their figure, which is then hidden so the
picture shows the item itself. Nothing in the library is written to.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid

from . import bases, config
from .bridge import job_asset

SIZES = {1024: "1K", 2048: "2K", 4096: "4K"}
SECONDS = {1024: 60, 2048: 120, 4096: 240}          # Iray's time limit for one picture
# what a picture can't show: it changes nothing you would see on its own
NOT_RENDERED = ("Pose", "Expression", "Morph", "Animation", "Script", "Camera", "Light", "Render Settings",
                "Support", "Simulation", "dForce", "UV Set", "Shape Preset", "Properties Preset")
_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0
WORN_TYPES = ("Wardrobe", "Hair", "Anatomy")


def render_dir() -> str:
    return os.path.join(config.HOME, "render")


def _row_figure(row) -> str:
    return ((row.meta or {}).get("figure") or "").strip()


def figure_file(index, figure: str, _cache: dict = {}) -> str:
    """The plain figure that loads ``figure`` ("Genesis 8 Female" -> its Basic Female .duf)."""
    if not figure:
        return ""
    key = (getattr(index, "path", None) or id(index), figure.lower())      # not id() alone: a later index can get the same one
    if key in _cache:
        return _cache[key]
    want = figure.lower()
    if want in ("genesis 8", "genesis 8.1", "genesis 3", "genesis 2"):
        want += " female"
    best = ""
    for name, path, fig in index.conn.execute(
            "SELECT name, primary_path, json_extract(meta, '$.figure') FROM assets "
            "WHERE type='daz' AND subtype='Character' AND name LIKE 'Genesis%' AND primary_path LIKE '%.duf'"):
        if not bases._PLAIN_FIGURE.match(name or "") or (fig or "").lower() != want:
            continue
        if not os.path.isfile(path):
            continue
        if not best or (len(name), len(path)) < (len(os.path.basename(best)), len(best)):
            best = path
    _cache[key] = best
    return best


def _worn(row) -> bool:
    return row.subtype in WORN_TYPES or bool(bases._WORN.search(row.primary_path or ""))


def job_item(index, row, out: str, size: int, seconds: int | None = None) -> tuple[dict | None, str]:
    """(what the DAZ script needs for this item, '') or (None, why it can't be rendered)."""
    if row.type != "daz":
        return None, "Only DAZ items can be rendered again."
    if row.subtype in NOT_RENDERED:
        return None, "A %s changes nothing you can see on its own, so it can't be rendered." % row.subtype.lower()
    if not os.path.isfile(row.primary_path or ""):
        return None, "The item's file is missing."
    it = {"id": row.id, "out": out.replace("\\", "/"), "size": int(size),
          "seconds": int(seconds or SECONDS.get(int(size), 240)), "figure": "", "portrait": False}
    worn_by = ""
    if bases.is_variation(row):
        groups, _plain = bases.plan(index, [row])
        if groups:
            g = groups[0]
            if g.status != "ready" or not g.bases:
                if g.status == "missing":
                    return None, (g.why or "The item it belongs to is not installed") + \
                        ", so it can't be rendered."
                return None, "AssetLoom can't tell which item this belongs to, so it can't be rendered."
            it["set"] = bases.job_set(g, g.variations)
            if g.figure:
                it["portrait"] = True
            elif any(_worn(b) for b in g.bases):
                worn_by = _row_figure(g.bases[0]) or _row_figure(row)
        else:
            it["asset"] = job_asset(row)
            worn_by = _row_figure(row)        # a shader or skin: shown on its figure
            it["portrait"] = True
    else:
        it["asset"] = job_asset(row)
        if row.subtype == "Character" or bases.is_figure_dir(
                bases.item_dir((row.meta or {}).get("item_id") or "")):
            it["portrait"] = True
        elif _worn(row):
            worn_by = _row_figure(row)
    if worn_by or (it["portrait"] and "asset" in it and row.subtype != "Character"):
        it["figure"] = figure_file(index, worn_by or _row_figure(row)).replace("\\", "/")
        if not it["figure"]:
            return None, "Its figure (%s) is not in your library, so it can't be rendered." % \
                (worn_by or _row_figure(row) or "unknown")
    return it, ""


def library_root(path: str) -> str:
    """The DAZ library a file is in: the folder above it that holds 'data' or 'Runtime'."""
    d = os.path.dirname(os.path.abspath(path or ""))
    while d and os.path.dirname(d) != d:
        if os.path.isdir(os.path.join(d, "data")) or os.path.isdir(os.path.join(d, "Runtime")):
            return d
        d = os.path.dirname(d)
    return ""


def content_dirs(items: list[dict]) -> list[str]:
    """Every DAZ library the items and their figures come from, then DAZ Studio's own."""
    from . import dazmeta
    paths = []
    for it in items:
        paths.append(it.get("figure"))
        if it.get("asset"):
            paths.append(it["asset"].get("primary"))
        for b in (it.get("set") or {}).get("bases", []):
            paths.append(b.get("primary"))
        for look in (it.get("set") or {}).get("looks", []):
            paths += [v["asset"].get("primary") for v in look]
    out, seen = [], set()
    for d in [library_root(p) for p in paths if p] + dazmeta.find_daz_content_dirs():
        k = os.path.normcase(os.path.normpath(d)) if d else ""
        if k and k not in seen:
            seen.add(k)
            out.append(d.replace("\\", "/"))
    return out


def build_script(resource_dir: str) -> str:
    from . import services
    dest = os.path.join(render_dir(), "daz_scripts")
    services.build_daz_scripts(os.path.join(resource_dir, "hosts", "daz"), dest)
    return os.path.join(dest, "AssetLoom Render Picture.dsa")


def start(items: list[dict], daz_exe: str, resource_dir: str):
    """DAZ Studio in the background with one job for ``items``. Returns (process, job)."""
    os.makedirs(render_dir(), exist_ok=True)
    jid = uuid.uuid4().hex[:8]
    job = {"id": jid, "items": items, "quit": True, "started": time.time(), "content_dirs": content_dirs(items),
           "result": os.path.join(render_dir(), "render_%s_result.json" % jid).replace("\\", "/")}
    jp = os.path.join(render_dir(), "render_%s.json" % jid)
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    args = [daz_exe, "-instanceName", "AssetLoomRender", "-noPrompt", "-noDefaultScene", "-headless",
            "-scriptArg", jp.replace("\\", "/"), build_script(resource_dir)]
    os.makedirs(os.path.join(config.HOME, "logs"), exist_ok=True)
    log = open(os.path.join(config.HOME, "logs", "render-daz.log"), "w", encoding="utf-8", errors="replace")
    kw = {"stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
    if _NO_WINDOW:
        kw["creationflags"] = _NO_WINDOW
    try:
        proc = subprocess.Popen(args, **kw)
    finally:
        log.close()
    return proc, job


def results(job: dict) -> dict[str, dict]:
    """What the script reported so far, by item id."""
    try:
        with open(job["result"], encoding="utf-8") as fh:
            res = json.load(fh)
    except (OSError, ValueError):
        return {}
    return {r.get("id"): r for r in res.get("items", [])}


def run(items: list[dict], daz_exe: str, resource_dir: str, cancelled=None, on_item=None) -> dict[str, dict]:
    """Render ``items`` and wait. ``on_item(id, result)`` is called as each one finishes."""
    cancelled = cancelled or (lambda: False)
    proc, job = start(items, daz_exe, resource_dir)
    seen: dict[str, dict] = {}
    limit = time.time() + 180 + sum(it["seconds"] + 90 for it in items)
    try:
        while True:
            done = proc.poll() is not None
            for k, r in results(job).items():
                if k not in seen:
                    seen[k] = r
                    if on_item:
                        on_item(k, r)
            if done or len(seen) >= len(items):
                break
            if cancelled() or time.time() > limit:
                proc.kill()
                break
            time.sleep(1)
    finally:
        if proc.poll() is None and len(seen) >= len(items):
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
    return seen
