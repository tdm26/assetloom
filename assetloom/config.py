"""App folders and settings (stored as JSON in ~/.assetloom)."""
from __future__ import annotations

import json
import os
import shutil
import time

HOME = os.environ.get("ASSETLOOM_HOME") or os.path.join(os.path.expanduser("~"), ".assetloom")
DB_PATH = os.path.join(HOME, "library.sqlite")
PC_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "this-pc.json")
THUMB_DIR = os.path.join(HOME, "thumbs")
QUEUE_DIR = os.path.join(HOME, "queue")
SETTINGS_PATH = os.path.join(HOME, "settings.json")

DOCS = os.path.join(os.path.expanduser("~"), "Documents", "AssetLoom")

DEFAULTS = {
    "news_seen": "",         # the version whose "What's new" the user has looked at
    "created_dir": os.path.join(DOCS, "Created"),
    "downloads_dir": os.path.join(DOCS, "Online Downloads"),
    "install_copy_to": "",   # an installed download is copied here before it leaves the downloads folder
    "saved_auto": True,      # and that by itself, once a day
    "saved_dirs": [],        # where the user keeps downloads: looked through for missing files (see saved.py)
    "sync_dir": "",          # a OneDrive / Dropbox / Google Drive folder
    "team_dir": "",          # shared team folder (NAS, network drive, shared Dropbox)
    "user_name": os.environ.get("USERNAME") or os.environ.get("USER") or "me",
    "render_engine": "auto",
    "render_size": 384,
    "auto_sync": True,
    "thumb_size": 160,
    "include_dsf": False,
    "daz_exe": "",
    "blender_exe": "",
    "addon_auto": True,      # bring the installed Blender add-on to this version while Blender is closed
    "sort": "name",
    "outfit": [],                  # ids of what is in the outfit bar
    "outfit_sent": {},             # and of those that were sent already: {"daz": [...], "blender": [...]}
    "daz_heavy_window": True,      # offer the lighter copy of a very heavy item before Send to DAZ
    "daz_transfer_window": True,   # show the base item and its styles before Send to DAZ
    "ui_scale": 100,         # size of text, buttons and cards in percent, read at start
    "scroll_rows": 0.5,      # rows of cards one mouse-wheel step moves the grid
    "blender_material_assign": "selected",   # selected | new_plane | none
    # DAZ Studio material / model options (sent with every DAZ job)
    "daz_target": "selected",        # selected surfaces (or all) | all
    "daz_convert_uber": True,
    "daz_height": "bump",            # bump | displacement | none
    "daz_tiles": 1.0,
    "daz_units": "m",                # OBJ units: m (Blender) | cm (DAZ) | in (Poser)
    "daz_place_at_selection": False,
    "drag_target": "blender",        # where dragged tiles go: blender | daz
    # 0.5
    "watch_folders": True,           # rescan libraries when files change
    "restart_when_idle": False,      # start a new version by itself when AssetLoom isn't being used
    "watch_poll_network": True,      # poll network drives instead of OS events
    "ai_tags_model": "claude-opus-5-5",
    "anthropic_api_key": "",         # optional; `ant auth login` also works
    "diffeomorphic_mode": "easy",    # easy | manual (Diffeomorphic import operator)
    "check_updates": True,
    "update_repo": "tdm26/assetloom",  # owner/name on GitHub for release checks
    "auto_fix_pictures": True,       # start on flagged pictures at once
    "preview_shape": "sphere",       # sphere | cube | plane | figure
}


def ensure_dirs() -> None:
    for d in (HOME, THUMB_DIR, os.path.join(QUEUE_DIR, "blender"), os.path.join(QUEUE_DIR, "daz")):
        os.makedirs(d, exist_ok=True)


def _read(path: str) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None


def load() -> dict:
    s = dict(DEFAULTS)
    s.update(_read(PC_PATH) or {})       # defaults for this PC only; what the user chose goes before them
    got = _read(SETTINGS_PATH)
    if got is None:                      # damaged or gone: the copy from before today's first change
        if os.path.exists(SETTINGS_PATH):
            try:
                shutil.copyfile(SETTINGS_PATH, SETTINGS_PATH + ".damaged")
            except OSError:
                pass
        got = _read(SETTINGS_PATH + ".bak")
    s.update(got or {})
    return s


def write_safely(path: str, text: str) -> None:
    """All of the text or nothing: a crash or power cut in the middle leaves the old file."""
    ensure_dirs()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    for wait in (0.05, 0.2, 0.5, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # a virus scanner or backup has it open for a moment
            if wait is None:
                raise
            time.sleep(wait)


def save(settings: dict) -> None:
    ensure_dirs()
    if not all(k in settings for k in ("created_dir", "downloads_dir", "sort")):
        # not the app's whole settings: add to what is saved, never replace it
        settings = {**load(), **settings}
    try:                                 # the settings as they were before today's first change
        bak = SETTINGS_PATH + ".bak"
        if _read(SETTINGS_PATH) is not None and (
                not os.path.exists(bak) or time.time() - os.path.getmtime(bak) > 86400):
            shutil.copyfile(SETTINGS_PATH, bak)
    except OSError:
        pass
    write_safely(SETTINGS_PATH, json.dumps(settings, indent=2))
