"""Your materials, models and HDRIs in Blender's own Asset Browser.

A hidden Blender writes one small .blend per item into an asset library folder, sorted in
catalogs, with the picture and tags from AssetLoom. Items that did not change are skipped, so
running it again is quick. The Blender add-on reads ``blender_assets.json`` and adds the folder
to Blender's asset libraries.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid

from . import config, thumbs
from .autotag import offline_tags
from .bridge import job_asset
from .picfix import fixed_picture
from .render import rendered_path

TYPES = ("material", "model", "hdri")
GROUPS = {"material": "Materials", "model": "Models", "hdri": "HDRIs"}
LIBRARY_NAME = "AssetLoom"
CATALOGS = "blender_assets.cats.txt"
MANIFEST = "assetloom-assets.json"
BUILD = 1               # raise it when the .blend files have to be written again
KINDS = {               # the first group with a word from the name wins, so say what it is before what it is like
    "material": {
        "Wood": "wood wooden plank planks oak pine walnut bark parquet plywood timber birch maple laminate",
        "Brick and tile": "brick bricks tile tiles tiling mosaic paving pavement cobblestone cobble shingles",
        "Fabric": "fabric cloth cotton denim wool silk linen velvet knit knitted canvas carpet lace satin rug",
        "Leather": "leather hide suede",
        "Metal": "metal steel iron copper brass bronze aluminium aluminum gold silver chrome rust rusty titanium",
        "Concrete and plaster": "concrete cement plaster stucco asphalt tarmac road",
        "Stone": "stone rock rocks marble granite slate travertine cliff limestone sandstone onyx",
        "Ground": "ground soil dirt sand mud gravel grass moss snow forest leaves terrain",
        "Plastic and paint": "plastic rubber paint painted vinyl foam",
        "Glass and liquid": "glass water ice liquid lava",
        "Skin and organic": "skin fur scales organic flesh food",
        "Wallpaper and paper": "wallpaper paper cardboard"},
    "hdri": {
        "Studio": "studio softbox photostudio",
        "Night": "night moon moonlit stars",
        "Sunrise and sunset": "sunset sunrise dusk dawn evening golden",
        "Indoor": "indoor interior room hall church garage warehouse office apartment",
        "Outdoor": "outdoor sky field forest park street city beach mountain road garden sun sunny cloudy overcast"},
}
_SPACE = uuid.UUID("6f6a1b0e-6b0c-4c39-9a55-0a5e77100a55")


def default_dir() -> str:
    return os.path.join(config.HOME, "blender_assets")


def catalog_path(row) -> str:
    sub = re.sub(r"[:\\/\r\n]+", " ", row.subtype or "").strip()
    group = GROUPS[row.type]
    if not sub:
        words = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", row.name).lower())
        sub = next((k for k, v in KINDS.get(row.type, {}).items() if set(words) & set(v.split())), "")
    return group if not sub or sub.lower() in (row.type, group.lower()) else "%s/%s" % (group, sub[:1].upper() + sub[1:])


def catalog_id(path: str) -> str:
    return str(uuid.uuid5(_SPACE, path))


def write_catalogs(dest: str, paths) -> None:
    """Add catalogs that are not in the file yet; yours, and names you changed, stay."""
    path = os.path.join(dest, CATALOGS)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        text = "# This is an Asset Catalog Definition file for Blender.\n\nVERSION 1\n\n"
    every = set(paths) | {p.split("/")[0] for p in paths}
    new = ["%s:%s:%s" % (catalog_id(p), p, p.replace("/", "-")) for p in sorted(every) if catalog_id(p) not in text]
    if new:
        _write(path, text.rstrip("\n") + ("\n\n" if text.rstrip().endswith("VERSION 1") else "\n")
               + "\n".join(new) + "\n")


def _write(path, text):
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)


def _tags(row) -> list[str]:
    """Your tags first, then what AssetLoom knows about the item."""
    mine = [t.strip() for t in (row.tags or "").split(",")]
    return [t for t in dict.fromkeys(mine + offline_tags(row) + (["favorite"] if row.favorite else [])) if t][:30]


def _signature(row) -> str:
    asset = job_asset(row)
    stamps = []
    pictures = {fixed_picture(row.id), rendered_path(row.id)} - {None, ""}
    for f in sorted(set(row.files) | set(asset["maps"].values()) | pictures):
        try:
            st = os.stat(f)
            stamps.append((f, st.st_size, int(st.st_mtime)))
        except OSError:
            stamps.append((f, 0, 0))
    return hashlib.sha1(json.dumps([BUILD, row.name, row.subtype, _tags(row), asset["maps"], stamps],
                                   sort_keys=True).encode("utf-8")).hexdigest()


def read_manifest(dest: str) -> dict:
    try:
        with open(os.path.join(dest, MANIFEST), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _out(row) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", row.name).strip(" .")[:60] or "item"
    return "%s/%s %s.blend" % (GROUPS[row.type], name, re.sub(r"\W", "", row.id)[:10])


def plan(rows, dest: str) -> tuple[list, int]:
    """([(row, signature)] to write, number that is up to date)."""
    have = read_manifest(dest)
    todo, same = [], 0
    for r in rows:
        if r.type not in TYPES:
            continue
        sig = _signature(r)
        e = have.get(r.id)
        if e and e["sig"] == sig and os.path.isfile(os.path.join(dest, e["file"])):
            same += 1
        else:
            todo.append((r, sig))
    return todo, same


def script_path(resource_dir: str) -> str:
    return os.path.join(resource_dir, "hosts", "blender", "build_assets.py")


def register(dest: str) -> None:
    """Tell the Blender add-on where the asset library is."""
    os.makedirs(config.HOME, exist_ok=True)
    _write(os.path.join(config.HOME, "blender_assets.json"),
           json.dumps({"name": LIBRARY_NAME, "directory": os.path.abspath(dest)}))


def export(rows, dest: str, blender: str, resource_dir: str, progress=None, cancelled=None) -> dict:
    """Write the items as assets. {"made", "same", "failed": {name: why}, "stopped"}"""
    stop = cancelled or (lambda: False)
    os.makedirs(dest, exist_ok=True)
    todo, same = plan(rows, dest)
    have = read_manifest(dest)
    write_catalogs(dest, {catalog_path(r) for r in rows if r.type in TYPES})
    res = {"made": 0, "same": same, "failed": {}, "stopped": False, "dir": dest}
    by_id = {r.id: (r, sig) for r, sig in todo}
    left = [r.id for r, _sig in todo]
    total, saved = len(left), 0

    def save():
        _write(os.path.join(dest, MANIFEST), json.dumps(have, indent=0))

    def finished(aid, why=None):
        nonlocal saved
        row, sig = by_id[aid]
        left.remove(aid)
        if why is None:
            res["made"] += 1
            old = have.get(aid, {}).get("file")
            have[aid] = {"file": _out(row), "sig": sig}
            if old and old != _out(row) and os.path.isfile(os.path.join(dest, old)):
                os.remove(os.path.join(dest, old))      # the item was renamed
            saved += 1
            if saved % 25 == 0:
                save()
        else:
            res["failed"][row.name] = why
        if progress:
            progress(total - len(left), total)

    try:
        while left and not stop():
            before = len(left)
            _run([by_id[i][0] for i in left[:200]], dest, blender, resource_dir, finished, stop)
            if len(left) == before and not stop():
                raise RuntimeError("Blender did not start. Check the path in Settings > Blender.")
    finally:
        save()
    res["stopped"] = bool(left)
    register(dest)
    return res


def _run(rows, dest, blender, resource_dir, finished, stop):
    """One hidden Blender for a batch. A file that crashes it is reported, the rest goes on."""
    jobs = []
    for r in rows:
        if stop():
            return
        try:
            pic = thumbs.make_thumbnail(r, config.THUMB_DIR, 256)
        except Exception:
            pic = ""
        path = catalog_path(r)
        jobs.append({"asset": job_asset(r), "out": os.path.join(dest, *_out(r).split("/")),
                     "catalog": catalog_id(path), "tags": _tags(r), "preview": pic or "",
                     "description": "From AssetLoom: %s" % r.primary_path})
    fd, jobfile = tempfile.mkstemp(suffix=".json", prefix="assetloom-assets-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(jobs, fh)
    flags = 0x08000000 if sys.platform.startswith("win") else 0     # CREATE_NO_WINDOW
    current = None
    try:
        proc = subprocess.Popen([blender, "-b", "--factory-startup", "--python", script_path(resource_dir),
                                 "--", jobfile], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", creationflags=flags)
        for line in proc.stdout:
            if stop():
                proc.kill()
                break
            word, _, rest = line.strip().partition(" ")
            if word == "ASSETLOOM_START":
                current = rest
            elif word == "ASSETLOOM_DONE":
                finished(rest)
                current = None
            elif word == "ASSETLOOM_FAILED":
                aid, _, why = rest.partition(" ")
                finished(aid, why or "unknown reason")
                current = None
        proc.stdout.close()
        proc.wait()
        if current and not stop():
            finished(current, "Blender crashed on this file")
    finally:
        os.remove(jobfile)
