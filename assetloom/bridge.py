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


def make_job(row, host: str, options: dict | None = None) -> dict:
    return {
        "version": JOB_VERSION,
        "id": uuid.uuid4().hex,
        "created": time.time(),
        "host": host,
        "action": "import",
        "asset": {
            "id": row.id,
            "type": row.type,
            "subtype": row.subtype,
            "name": row.name,
            "primary": row.primary_path,
            "files": row.files,
            "maps": row.maps,
            "formats": row.formats,
            "materials": row.meta.get("materials", []),
            "dir": row.dir,
        },
        "options": options or {},
    }


def send(row, host: str, options: dict | None = None, queue_dir: str | None = None) -> str:
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    os.makedirs(qdir, exist_ok=True)
    job = make_job(row, host, options)
    # sortable name keeps jobs in the order they were sent
    name = "%020d-%04d-%s.json" % (time.time_ns(), next(_seq) % 10000, job["id"][:8])
    path = os.path.join(qdir, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    os.replace(tmp, path)
    return path


def pending(host: str, queue_dir: str | None = None) -> int:
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    try:
        return sum(1 for n in os.listdir(qdir) if n.endswith(".json"))
    except OSError:
        return 0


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
