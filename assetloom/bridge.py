"""Send assets to host apps through a file-based job queue.

The app writes one JSON file per job into ``~/.assetloom/queue/<host>/``.
The Blender add-on and the DAZ Studio script pick jobs up, import them and
delete the file. Writing is atomic (write to .tmp, then rename) so a host never
reads a half-written job.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import itertools
import uuid

from . import config

JOB_VERSION = 1
_seq = itertools.count()


def job_asset(row) -> dict:
    return {
        "id": row.id,
        "type": row.type,
        "subtype": row.subtype,
        "name": row.name,
        "own_name": row.meta.get("own_name") or row.name,     # without the product in front: its name in a scene
        "primary": row.primary_path,
        "files": row.files,
        "maps": row.maps,
        "formats": row.formats,
        "materials": row.meta.get("materials", []),
        "res_maps": row.meta.get("res_maps", {}),
        "dir": row.dir,
        # DAZ content: which figure it fits, and the one item a preset was made for
        "figure": row.meta.get("figure") or "",
        "made_for": row.meta.get("fits_name")
        or (row.meta.get("fits_item") or "").rstrip("/").rsplit("/", 1)[-1],
    }


FITTED = ("Wardrobe", "Hair", "Anatomy")


def daz_asset(row) -> dict:
    """job_asset for DAZ Studio. It asks which figure clothing was made for when that is another one than the person
    in the scene, and waits for the answer; the scripts choose it themselves, so they have to know."""
    a = job_asset(row)
    if row.type == "daz" and row.subtype in FITTED:
        from . import classify, dazfile
        # the folder it is in can say another figure than the item itself does
        own = dazfile.made_on(row.primary_path, classify.daz_library_root(row.primary_path) or "")
        if own and not a["figure"].startswith(own):         # "Genesis 8" says less than "Genesis 8 Female"
            a["figure"] = own
    if row.type == "daz" and row.subtype == "Pose":
        from . import dazfile, footpose
        shape = footpose.clothes_for(row.primary_path)
        made = footpose.clothes_beside(row.primary_path, dazfile.load_json) if shape else ()
        if made:                 # the outfit it comes with has a shape for this pose
            a["shape"] = {"file": shape, "on": sorted(made)}
    return a


def make_job(row, host: str, options: dict | None = None, action: str = "import",
             extra: dict | None = None) -> dict:
    return {
        "version": JOB_VERSION,
        "id": uuid.uuid4().hex,
        "created": time.time(),
        "host": host,
        "action": action,
        "asset": daz_asset(row) if host == "daz" else job_asset(row),
        "options": options or {},
        **(extra or {}),
    }


PERSON = ("Figure", "Character")
ON_PERSON = ("Shape Preset", "Material Preset", "Layered Image", "Properties Preset", "Pose", "Expression")


def send_order(rows, host: str) -> tuple[list, list]:
    """(what goes first, what goes after the clothing that is sent with its styles). A preset goes on what is
    selected in DAZ Studio, and a prop that was just added is selected: so the person comes first, then the skin,
    shape, pose and expression, then what is worn or stands around, and what is made for that comes last. (Looks
    of clothing are sent with their clothing, see bases.py.) In Blender the character is found in the scene, and
    is posed when it is dressed."""
    def step(r):
        if r.type != "daz":
            return 2
        if r.subtype in PERSON:
            return 0
        if r.subtype in ON_PERSON:
            made_for = (r.meta or {}).get("fits_name") or ""         # a chair's own poses need the chair
            made_for = made_for and not made_for.startswith(("Genesis", "Victoria", "Michael"))
            return (4 if host == "blender" or made_for else 1) + ON_PERSON.index(r.subtype) / 10
        return 3 if r.subtype == "Shader Preset" else 2
    rows = sorted(rows, key=step)       # keeps the order the user sees within one step
    n = sum(step(r) < 2 for r in rows)
    return rows[:n], rows[n:]


def send(row, host: str, options: dict | None = None, queue_dir: str | None = None,
         action: str = "import", extra: dict | None = None) -> str:
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    os.makedirs(qdir, exist_ok=True)
    job = make_job(row, host, options, action, extra)
    # sortable name keeps jobs in the order they were sent
    name = "%020d-%04d-%s.json" % (time.time_ns(), next(_seq) % 10000, job["id"][:8])
    path = os.path.join(qdir, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    os.replace(tmp, path)
    return path


def drag_file(row, resolution: str = "", drag_dir: str | None = None, options: dict | None = None,
              taken: set | None = None) -> str:
    """Write a small .alasset file describing the asset, for drag and drop into Blender.

    The Blender add-on registers a file handler for .alasset: dropping one on the
    viewport applies the material to the object under the mouse or places the model
    where it lands. The file is rewritten on every drag, so it is always current. ``taken``: the files of this drag
    so far, for two items that are both called "01".
    """
    import re
    ddir = drag_dir or os.path.join(config.HOME, "drag")
    os.makedirs(ddir, exist_ok=True)
    job = make_job(row, "blender", options)
    job["resolution"] = resolution
    safe = re.sub(r"[^\w\-. ]+", "_", row.name).strip() or row.id
    path, n = os.path.join(ddir, "%s.alasset" % safe[:80]), 1
    while taken is not None and path.lower() in taken:
        n += 1
        path = os.path.join(ddir, "%s %d.alasset" % (safe[:80], n))
    if taken is not None:
        taken.add(path.lower())
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    os.replace(tmp, path)
    return path


def asked(queue_dir: str | None = None) -> list[str]:
    """Ids of the materials picked in Blender's AssetLoom panel. The add-on doesn't know which item
    a material is made for, so the app sends them. Each is given once."""
    folder = os.path.join(queue_dir or config.QUEUE_DIR, "ask")
    out = []
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return []
    for n in names:
        path = os.path.join(folder, n)
        try:
            with open(path, encoding="utf-8") as fh:
                aid = json.load(fh).get("id")
            old = time.time() - os.path.getmtime(path) > 60         # Blender was closed meanwhile
            os.remove(path)                 # fails when the add-on took it back
        except (OSError, ValueError, AttributeError):
            continue
        if aid and not old:
            out.append(str(aid))
    return out


def pending(host: str, queue_dir: str | None = None) -> int:
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    try:
        return sum(1 for n in os.listdir(qdir) if n.endswith(".json"))
    except OSError:
        return 0


def waiting(host: str, queue_dir: str | None = None) -> list[dict]:
    """What was sent and not taken yet, oldest first: {"file", "name", "sent": when, "working": it is being loaded}."""
    root = queue_dir or config.QUEUE_DIR
    qdir = os.path.join(root, host)
    try:
        names = sorted(n for n in os.listdir(qdir) if n.endswith(".json"))
    except OSError:
        return []
    try:
        with open(os.path.join(root, host + ".working"), encoding="utf-8") as fh:
            now = (fh.read().splitlines() or [""])[0].strip()
    except (OSError, ValueError):
        now = ""
    out = []
    for n in names:
        path = os.path.join(qdir, n)
        try:
            with open(path, encoding="utf-8") as fh:
                job = json.load(fh)
            name = str(job["asset"]["name"])
        except (OSError, ValueError, KeyError, TypeError):
            job, name = {}, ""
        try:
            sent = float(job.get("created") or os.path.getmtime(path))
        except (OSError, TypeError, ValueError, AttributeError):
            continue                    # taken this moment
        out.append({"file": path, "name": name or "An item", "sent": sent, "working": n == now})
    return out


def call_off(jobs) -> int:
    """Take sends back that were not begun yet. Returns how many."""
    n = 0
    for j in jobs:
        if not j["working"]:
            try:
                os.remove(j["file"])
                n += 1
            except OSError:             # it was taken meanwhile
                pass
    return n


def sending(host: str, queue_dir: str | None = None, within: int = 600) -> bool:
    """Is something on its way that was sent a moment ago? What waits longer is kept in the queue anyway: the program is
    closed, or it hangs."""
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    try:
        return any(time.time() - os.path.getmtime(os.path.join(qdir, n)) < within
                   for n in os.listdir(qdir) if n.endswith(".json"))
    except OSError:
        return False


def open_with_system(path: str) -> None:
    """Open a file with its associated program (e.g. .duf -> DAZ Studio)."""
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def reveal(path: str) -> None:
    """Show a file in Explorer / Finder."""
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)])
