"""App folders and settings (stored as JSON in ~/.assetloom)."""
from __future__ import annotations

import json
import os

HOME = os.environ.get("ASSETLOOM_HOME") or os.path.join(os.path.expanduser("~"), ".assetloom")
DB_PATH = os.path.join(HOME, "library.sqlite")
THUMB_DIR = os.path.join(HOME, "thumbs")
QUEUE_DIR = os.path.join(HOME, "queue")
SETTINGS_PATH = os.path.join(HOME, "settings.json")

DEFAULTS = {
    "thumb_size": 160,
    "include_dsf": False,
    "daz_exe": "",
    "blender_exe": "",
    "sort": "name",
    "blender_material_assign": "selected",   # selected | new_plane | none
}


def ensure_dirs() -> None:
    for d in (HOME, THUMB_DIR, os.path.join(QUEUE_DIR, "blender"), os.path.join(QUEUE_DIR, "daz")):
        os.makedirs(d, exist_ok=True)


def load() -> dict:
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as fh:
            s.update(json.load(fh))
    except (OSError, ValueError):
        pass
    return s


def save(settings: dict) -> None:
    ensure_dirs()
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
    os.replace(tmp, SETTINGS_PATH)
