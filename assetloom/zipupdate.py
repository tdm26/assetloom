"""Update AssetLoom from a zip with the user's own changes, and go back when it was no good.

The zip may hold all of AssetLoom (also GitHub's zip, with everything in one top folder) or only the files that
changed. Nothing is written before the new version was tried in a folder of its own. What is replaced is kept in
``before-update/`` in AssetLoom's folder, one folder for each update, with ``update.json`` saying what was done."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from . import updates, whatsnew

PARTS = ("assetloom", "hosts", "tools", "packaging", "tests", ".github")     # folders that belong to AssetLoom
CODE = ("assetloom", "hosts")                                                # and those it can be recognized by
LOOSE = (".py", ".bat", ".sh", ".txt", ".md", ".toml", ".ico")
NEVER = {".git", ".venv", "__pycache__", "before-update", "build", "dist", "this-pc.json", ".pytest_cache"}
KEPT = "before-update"
UNDO_BAT = "undo-last-zip-update.bat"
KEEP = 5                        # updates that can be gone back
MOST = 300 * 1024 * 1024        # a zip with more than this in it is not AssetLoom
TRY_SECONDS = 180


class Refused(Exception):
    """The zip can't be used; the text is for the user."""


@dataclass
class Plan:
    zip_path: str
    folder: str
    files: dict = field(default_factory=dict)       # path in AssetLoom -> its new content, only what differs
    new: list = field(default_factory=list)         # those that are not there yet
    version: str = ""                               # "" when the zip doesn't say
    now: str = ""
    lacks: list = field(default_factory=list)       # versions whose changes are not in the zip
    absent: list = field(default_factory=list)      # files of a complete AssetLoom that are not in the zip
    notes: list = field(default_factory=list)       # worth knowing, but no reason to refuse

    @property
    def older(self) -> bool:
        return bool(self.version) and updates._ver(self.version) < updates._ver(self.now)

    @property
    def outdated(self) -> bool:
        return self.older or bool(self.lacks)


# ---------------------------------------------------------------- reading
def _parts(name: str) -> list[str]:
    return name.replace("\\", "/").split("/")


def _wanted(rel: str, tops: set, have: set) -> bool:
    parts = rel.split("/")
    if any(p in NEVER for p in parts) or rel.endswith((".pyc", ".pyo", "~", ".tmp")) or parts[-1] == ".DS_Store":
        return False
    if len(parts) == 1:
        return rel != UNDO_BAT and (rel in have or rel.lower().endswith(LOOSE))
    return parts[0] in tops


def installed(folder: str) -> set[str]:
    """Paths of AssetLoom's own files, with "/"."""
    out = {n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)) and n not in NEVER and n != UNDO_BAT}
    for part in PARTS:
        for d, dirs, names in os.walk(os.path.join(folder, part)):
            dirs[:] = [x for x in dirs if x not in NEVER]
            rel = os.path.relpath(d, folder).replace(os.sep, "/")
            out.update(rel + "/" + n for n in names if not n.endswith((".pyc", ".pyo", ".tmp")))
    return out


def _root(names: list[str], have: set) -> str | None:
    """The folder inside the zip that is AssetLoom's own, "" for the top; None when there is none."""
    found = Counter()
    for n in names:
        parts = n.split("/")
        for i, p in enumerate(parts[:-1]):
            if p in CODE and "/".join(parts[i:]) in have:
                found["/".join(parts[:i])] += 1
    if not found:
        return None
    return min(found, key=lambda r: (-found[r], r.count("/"), len(r)))


def _plain(data: bytes) -> bytes:
    """Text with Windows and with Unix line ends is the same."""
    return data if b"\0" in data else data.replace(b"\r\n", b"\n")


def _read(folder: str, rel: str) -> bytes | None:
    try:
        with open(os.path.join(folder, *rel.split("/")), "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def version_in(init: bytes) -> str:
    m = re.search(rb'^__version__\s*=\s*["\']([^"\']+)["\']', init, re.M)
    return m.group(1).decode("ascii", "replace") if m else ""


def _lacks(mine: bytes, theirs: bytes, now: str) -> list[str]:
    """Versions that the README here tells about and the one in the zip doesn't, or tells something else about."""
    def told(data):
        return {v: whatsnew.headline([(v, t)]) for v, t in
                whatsnew.versions_in(_plain(data).decode("utf-8", "replace"))}
    a, b = told(mine), told(theirs)
    return [v for v in a if updates._ver(v) <= updates._ver(now) and a[v] != b.get(v)] if b else []


def is_assetloom(zip_path: str) -> bool:
    """Is this AssetLoom itself, and not something for the library?"""
    try:
        with zipfile.ZipFile(zip_path) as z:
            names = [n.replace("\\", "/") for n in z.namelist()]
    except Exception:
        return False
    tops = {n[:-len("assetloom/__init__.py")] for n in names if ("/" + n).endswith("/assetloom/__init__.py")}
    return any(t + "assetloom/ui/main_window.py" in names for t in tops)


def look(zip_path: str, folder: str = "") -> Plan:
    """What the zip would change. Raises Refused. Writes nothing."""
    folder = folder or updates.app_folder()
    if not zipfile.is_zipfile(zip_path):
        raise Refused("This is not a zip file, or it is damaged. Pack your changed AssetLoom folder as .zip, not .rar or .7z.")
    have = installed(folder)
    tops = {p for p in PARTS if any(h.startswith(p + "/") for h in have)}
    try:
        with zipfile.ZipFile(zip_path) as z:
            infos = {"/".join(_parts(i.filename)): i for i in z.infolist() if not i.is_dir()}
            root = _root(list(infos), have)
            if root is None:
                if any("assetloom_bridge" in _parts(n) for n in infos):
                    raise Refused("This is the Blender add-on, not AssetLoom. Install it with the Blender add-on button.")
                raise Refused("There is no AssetLoom in this zip. It needs the folder \"assetloom\" (or \"hosts\") with "
                              "your changed files in it, laid out as in AssetLoom's own folder.")
            start = root + "/" if root else ""
            take = {n[len(start):]: i for n, i in infos.items() if n.startswith(start)}
            take = {r: i for r, i in take.items() if _wanted(r, tops, have)}
            for r in take:
                if any(p in ("", ".", "..") or re.search(r'[:*?"<>|\x00-\x1f]', p) or p != p.rstrip(" .")
                       for p in r.split("/")):
                    raise Refused("The zip has a file name that can't be used: %s" % r)
            if sum(i.file_size for i in take.values()) > MOST:
                raise Refused("This zip is far too big to be AssetLoom.")
            if any(i.flag_bits & 1 for i in take.values()):
                raise Refused("This zip has a password. Pack it again without one.")
            data = {r: z.read(i) for r, i in take.items()}
    except Refused:
        raise
    except Exception as exc:            # zipfile raises many kinds for a damaged or odd zip
        raise Refused("This zip can't be read: %s" % exc) from exc
    now = version_in(_read(folder, "assetloom/__init__.py") or b"")
    init = data.get("assetloom/__init__.py")
    p = Plan(zip_path, folder, version=version_in(init) if init is not None else now, now=now)
    if init is not None and not p.version:
        raise Refused("assetloom/__init__.py in this zip has no __version__ line. AssetLoom can't start without it.")
    for r, new in sorted(data.items()):
        if r.lower().endswith(".bat"):          # cmd.exe trips over Unix line ends, and GitHub's zips have those
            new = _plain(new).replace(b"\n", b"\r\n")
        old = _read(folder, r)
        if old is None:
            p.new.append(r)
        elif _plain(old) == _plain(new):
            continue
        p.files[r] = new
    if "README.md" in data and "README.md" in have:
        p.lacks = _lacks(_read(folder, "README.md"), data["README.md"], now)
    code = {h for h in have if h.startswith("assetloom/") and h.endswith(".py")}
    if len(code & set(data)) > len(code) / 2:   # a complete one, not only the changed files
        p.absent = sorted(code - set(data))
    return p


# ---------------------------------------------------------------- trying it first
_TRY = r'''
import json, os, sys, traceback
out = {"error": "", "missing": "", "failed": {}}
def tell():
    with open(sys.argv[1], "w", encoding="utf-8") as fh:
        json.dump(out, fh)
def short(exc):
    where = [f for f in traceback.extract_tb(exc.__traceback__) if os.getcwd() in os.path.abspath(f.filename)]
    at = ""
    if isinstance(exc, SyntaxError) and exc.filename:
        at = "%s, line %s: " % (os.path.relpath(exc.filename), exc.lineno)
        return at + str(exc.msg)
    if where:
        at = "%s, line %s: " % (os.path.relpath(where[-1].filename), where[-1].lineno)
    return at + "%s: %s" % (type(exc).__name__, exc)
try:
    import importlib, pkgutil
    from PySide6.QtWidgets import QApplication
    app = QApplication(["assetloom"])
    import assetloom, assetloom.ui
    for pkg in (assetloom, assetloom.ui):
        for m in pkgutil.iter_modules(pkg.__path__):
            if not m.name.startswith("__"):
                try:
                    importlib.import_module(pkg.__name__ + "." + m.name)
                except Exception as exc:
                    out["failed"][pkg.__name__ + "." + m.name] = short(exc)
                    out["missing"] = out["missing"] or (getattr(exc, "name", "") or "" if isinstance(exc, ModuleNotFoundError) else "")
    from assetloom.ui.main_window import MainWindow, apply_theme
    apply_theme(app)
    window = MainWindow()
    window.grab()
except BaseException as exc:
    out["error"] = short(exc)
    if isinstance(exc, ModuleNotFoundError):
        out["missing"] = exc.name or ""
tell()
os._exit(0)
'''


def _python() -> str:
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        console = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(console):
            return console
    return exe


def _start_copy(folder: str, files: dict, stop=lambda: False) -> dict:
    """Start AssetLoom from a copy of ``folder`` with ``files`` over it, with an empty library and out of sight."""
    top = tempfile.mkdtemp(prefix="assetloom-try-")
    try:
        app, home, said = os.path.join(top, "app"), os.path.join(top, "home"), os.path.join(top, "said.json")
        os.makedirs(home)
        for rel in installed(folder):
            if rel.split("/")[0] in CODE or "/" not in rel:
                dest = os.path.join(app, *rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(os.path.join(folder, *rel.split("/")), dest)
        for rel, data in files.items():
            _put(app, rel, data)
        with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"created_dir": os.path.join(home, "Created"), "downloads_dir": os.path.join(home, "Downloads"),
                       "check_updates": False, "watch_folders": False}, fh)
        env = dict(os.environ, ASSETLOOM_HOME=home, HOME=home, USERPROFILE=home, QT_QPA_PLATFORM="offscreen",
                   PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=app)
        with open(os.path.join(top, "out.txt"), "wb") as log:
            proc = subprocess.Popen([_python(), "-c", _TRY, said], cwd=app, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            end = time.time() + TRY_SECONDS
            while proc.poll() is None:
                if stop() or time.time() > end:
                    proc.kill()
                    proc.wait()
                    return {"error": "it did not finish starting", "missing": "", "failed": {}}
                time.sleep(0.1)
        try:
            with open(said, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {"error": "it stopped while starting (code %s)" % proc.returncode, "missing": "", "failed": {}}
    finally:
        shutil.rmtree(top, ignore_errors=True)


def try_out(plan: Plan, stop=lambda: False) -> None:
    """Start the new version once. Raises Refused when it doesn't, unless the version here fails the same way."""
    for rel, data in plan.files.items():
        if rel.endswith(".py"):
            try:
                compile(data, rel, "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as exc:
                raise Refused("There is a mistake in %s, line %s: %s" % (
                    rel, getattr(exc, "lineno", None) or "?", getattr(exc, "msg", None) or exc)) from exc
    got = _start_copy(plan.folder, plan.files, stop)
    if stop() or not (got["error"] or got["failed"]):
        return
    if got["missing"] and "requirements.txt" in plan.files:
        plan.notes.append("It needs \"%s\", which is installed at the next start. So it could not be tried first." % got["missing"])
        return
    before = _start_copy(plan.folder, {}, stop)
    if stop():
        return
    if got["error"]:
        if before["error"]:
            plan.notes.append("It could not be tried first on this computer (%s)." % before["error"])
            return
        raise Refused("AssetLoom doesn't start with these changes.\n%s" % got["error"])
    worse = [e for m, e in got["failed"].items() if m not in before["failed"]]
    if worse:
        raise Refused("A part of AssetLoom doesn't load with these changes.\n%s" % "\n".join(worse[:3]))


# ---------------------------------------------------------------- writing
def _put(folder: str, rel: str, data: bytes) -> None:
    dest = os.path.join(folder, *rel.split("/"))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    for left in (3, 2, 1, 0):
        try:
            os.replace(tmp, dest)
            return
        except PermissionError:             # a virus scanner or an editor has it for a moment
            if not left:
                os.remove(tmp)
                raise
            time.sleep(0.3)


def _hash(data: bytes | None) -> str:
    return hashlib.sha256(data).hexdigest() if data is not None else ""


def _save(where: str, info: dict) -> None:
    _put(where, "update.json", json.dumps(info, indent=1).encode("utf-8"))


def apply(plan: Plan) -> str:
    """Put the new files in place and keep the old ones. When a file can't be written, everything is as before."""
    top = os.path.join(plan.folder, KEPT)
    stem = time.strftime("%Y%m%d-%H%M%S")
    where, n = os.path.join(top, stem), 1
    while os.path.exists(where):
        where, n = os.path.join(top, "%s-%d" % (stem, n)), n + 1
    old = {r: _read(plan.folder, r) for r in plan.files}
    try:
        os.makedirs(where)
        for r, data in old.items():
            if data is not None:
                _put(where, "files/" + r, data)
        init = "assetloom/__init__.py"
        _put(where, "before.txt", _read(plan.folder, init))
        _put(where, "after.txt", plan.files.get(init) or _read(plan.folder, init))
        info = {"zip": plan.zip_path, "from": plan.now, "to": plan.version, "when": time.time(), "state": "started",
                "files": {r: [_hash(old[r]), _hash(plan.files[r])] for r in plan.files}}
        _save(where, info)
        _write_bat(plan.folder, where, info)
        for r in sorted(plan.files, key=lambda r: r == init):      # the version number last
            _put(plan.folder, r, plan.files[r])
        info["state"] = "done"
        _save(where, info)
    except OSError as exc:
        stuck = _back(plan.folder, old)
        if not stuck:
            shutil.rmtree(where, ignore_errors=True)
            _bat_for_last(plan.folder)
        raise Refused("A file could not be written: %s\n%s" % (
            exc, "AssetLoom is as it was before." if not stuck else "These could not be put back: %s. The old ones are in %s."
            % (", ".join(stuck), where))) from exc
    for d in _kept(plan.folder)[KEEP:]:
        shutil.rmtree(d, ignore_errors=True)
    return where


def _back(folder: str, old: dict) -> list[str]:
    """Write ``old`` again; None means the file was not there. Returns what didn't work."""
    stuck = []
    for r, data in old.items():
        try:
            if _read(folder, r) == data:
                continue
            if data is None:
                os.remove(os.path.join(folder, *r.split("/")))
            else:
                _put(folder, r, data)
        except OSError:
            stuck.append(r)
    return stuck


def _kept(folder: str) -> list[str]:
    top = os.path.join(folder, KEPT)
    try:
        return sorted((os.path.join(top, n) for n in os.listdir(top)
                       if os.path.isfile(os.path.join(top, n, "update.json"))), reverse=True)
    except OSError:
        return []


def last(folder: str = "") -> dict | None:
    """The newest update from a zip that was not gone back yet, with "dir" and whether that is possible ("can")."""
    folder = folder or updates.app_folder()
    for d in _kept(folder):
        try:
            with open(os.path.join(d, "update.json"), encoding="utf-8") as fh:
                info = json.load(fh)
            files = info["files"]
        except (OSError, ValueError, KeyError):
            continue
        now = {r: _hash(_read(folder, r)) for r in files}
        if info.get("state") == "undone" or all(now[r] == files[r][0] for r in files):
            continue
        # another update came since: putting some of its files back would mix two versions
        info["can"] = all(now[r] in files[r] for r in files) and _read(d, "after.txt") == _read(folder, "assetloom/__init__.py")
        info["dir"] = d
        return info
    return None


def undo(folder: str = "") -> str:
    """Go back to what was there before the last update from a zip. Returns that version."""
    folder = folder or updates.app_folder()
    info = last(folder)
    if not info or not info["can"]:
        raise Refused("AssetLoom was updated in another way since then, so there is nothing to go back to.")
    where = info.pop("dir")
    info.pop("can")
    old = {r: _read(where, "files/" + r) if h[0] else None for r, h in info["files"].items()}
    gone = [r for r, h in info["files"].items() if h[0] and _hash(old[r]) != h[0]]
    if gone:
        raise Refused("The old version is no longer complete: %s" % ", ".join(gone[:5]))
    now = {r: _read(folder, r) for r in old}
    stuck = _back(folder, old)
    if stuck:
        _back(folder, now)
        raise Refused("These files could not be put back: %s" % ", ".join(stuck[:5]))
    info["state"] = "undone"
    _save(where, info)
    _bat_for_last(folder)
    return info["from"]


# When a version doesn't open there is no window to go back in: this one works without AssetLoom.
_BAT = r'''@echo off
rem Puts back the AssetLoom that was there before the last update from a zip. Close AssetLoom first.
cd /d "%~dp0"
set "KEPT=before-update\@@"
fc /b "assetloom\__init__.py" "%KEPT%\after.txt" >nul 2>&1 && goto back
fc /b "assetloom\__init__.py" "%KEPT%\before.txt" >nul 2>&1 && goto back
echo AssetLoom was updated in another way since then. Nothing was changed.
pause
exit /b 1
:back
if exist "%KEPT%\files" xcopy /e /y /i /q "%KEPT%\files" "." >nul
if errorlevel 1 (
    echo The old files could not be put back. They are in %KEPT%\files
    pause
    exit /b 1
)
##echo AssetLoom is back to the version before. Starting it...
call run.bat
'''


def _write_bat(folder: str, where: str, info: dict) -> None:
    new = [r for r, h in info["files"].items() if not h[0] and re.fullmatch(r"[\w./ -]+", r, re.A)]
    text = _BAT.replace("@@", os.path.basename(where)).replace(
        "##", "".join('del /q "%s" 2>nul\n' % r.replace("/", "\\") for r in new))
    _put(folder, UNDO_BAT, text.replace("\n", "\r\n").encode("ascii"))


def _bat_for_last(folder: str) -> None:
    info = last(folder)
    try:
        if info and info["can"]:
            _write_bat(folder, info["dir"], info)
        elif os.path.isfile(os.path.join(folder, UNDO_BAT)):
            os.remove(os.path.join(folder, UNDO_BAT))
    except OSError:
        pass


def just_installed(folder: str = "") -> dict | None:
    """The last update, once: at the first start after it."""
    info = last(folder)
    if not info or info.get("state") != "done" or info.get("told"):
        return None
    out = dict(info)
    where = info.pop("dir")
    info.pop("can")
    try:
        _save(where, dict(info, told=True))
    except OSError:
        return None
    return out


def pack(dest: str, folder: str = "") -> int:
    """A zip of the AssetLoom that is here, to start own changes from. Returns the number of files."""
    folder = folder or updates.app_folder()
    names = sorted(r for r in installed(folder) if "/" in r or r.lower().endswith(LOOSE) or r == ".gitignore")
    names = [r for r in names if os.path.abspath(os.path.join(folder, r)) != os.path.abspath(dest)]
    tmp = dest + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for r in names:
            z.write(os.path.join(folder, *r.split("/")), "AssetLoom/" + r)
    os.replace(tmp, dest)
    return len(names)
