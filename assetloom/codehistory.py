"""Copies of AssetLoom's own program files, made whenever they changed: for users who write their own changes in the
folder. Each is a zip like "Save my AssetLoom as a zip" makes, so the Update window can put it back."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
import zipfile

from . import config, onewindow, updates, zipupdate

KEEP = 40
SETTLE = 120                    # seconds: files that were saved just now are probably still being worked on
LIST = "files.json"             # in the zip, next to AssetLoom's folder: {path: hash}
_NAME = re.compile(r"\d{8}-\d{6}(-\d+)?\.zip")
_busy = threading.Lock()
_seen = ""                      # the program files as they were when they were last looked at


def folder() -> str:
    return os.path.join(config.HOME, "code-history")


def _names() -> list[str]:
    try:
        return sorted((n for n in os.listdir(folder()) if _NAME.fullmatch(n)), key=lambda n: n[:-4], reverse=True)
    except OSError:
        return []


def is_copy(path: str) -> bool:
    return os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(folder()))


def _read(path: str) -> dict:
    try:
        with zipfile.ZipFile(path) as z:
            return json.loads(z.read(LIST))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return {}


def changes(old: dict, new: dict) -> list[str]:
    return sorted(r for r in {**old, **new} if old.get(r) != new.get(r))


def copies() -> list[dict]:
    """Newest first: {"path", "when", "version", "changed": files that differ from the copy before it, "first"}"""
    got = [(n, _read(os.path.join(folder(), n))) for n in _names()]
    got = [(n, d) for n, d in got if d.get("files")]
    out = []
    for i, (n, d) in enumerate(got):
        before = got[i + 1][1]["files"] if i + 1 < len(got) else None
        out.append({"path": os.path.join(folder(), n), "when": d.get("when", 0), "version": d.get("version", ""),
                    "changed": changes(before, d["files"]) if before is not None else [], "first": before is None})
    return out


def keep(app: str = "", now: float = 0.0) -> str:
    """Copy the program files when they differ from the newest copy. Returns the new zip, or ""."""
    app, now = app or updates.app_folder(), now or time.time()
    data = {}
    for r in sorted(zipupdate.installed(app)):
        if "/" in r or r.lower().endswith(zipupdate.LOOSE):
            try:
                with open(os.path.join(app, *r.split("/")), "rb") as fh:
                    data[r] = fh.read()
            except OSError:                     # being written, or deleted a moment ago: the next look gets it
                return ""
    files = {r: hashlib.sha1(d if b"\0" in d else d.replace(b"\r\n", b"\n")).hexdigest() for r, d in data.items()}
    names = _names()
    if not files or names and _read(os.path.join(folder(), names[0])).get("files") == files:
        return ""
    os.makedirs(folder(), exist_ok=True)
    stem = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    dest, n = os.path.join(folder(), stem + ".zip"), 1
    while os.path.exists(dest):
        dest, n = os.path.join(folder(), "%s-%d.zip" % (stem, n)), n + 1
    tmp = dest + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(LIST, json.dumps({"when": now, "files": files,
                                         "version": zipupdate.version_in(data.get("assetloom/__init__.py", b""))}))
            for r, d in data.items():
                z.writestr("AssetLoom/" + r, d)
        os.replace(tmp, dest)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    for old in _names()[KEEP:]:
        try:
            os.remove(os.path.join(folder(), old))
        except OSError:
            pass
    return dest


def look() -> None:
    """Called every minute: copy the files in the background once they changed and were left alone for a while."""
    global _seen
    if getattr(sys, "frozen", False) or onewindow.files() == _seen or not _busy.acquire(blocking=False):
        return

    def work():
        global _seen
        from . import applog
        try:
            files, pkg = onewindow.files(), os.path.join(updates.app_folder(), "assetloom")
            newest = max(e.stat().st_mtime for d in (pkg, os.path.join(pkg, "ui")) for e in os.scandir(d)
                         if e.name.endswith(".py"))
            if 0 <= time.time() - newest < SETTLE:
                return
            dest = keep()
            _seen = files
            if dest:
                applog.log("program files changed: kept a copy, %s" % os.path.basename(dest))
        except (OSError, ValueError) as exc:
            applog.log("program files: no copy made: %s" % exc)
            _seen = files                       # not again every minute
        finally:
            _busy.release()
    threading.Thread(target=work, daemon=True).start()
