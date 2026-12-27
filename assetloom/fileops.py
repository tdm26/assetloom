"""Folder management: create, rename, move and delete assets and folders.

Deletes go to the Recycle Bin / Trash (send2trash), never straight to oblivion.
DAZ content is moved carefully: only the user-facing .duf and its thumbnails
move, because DAZ scenes reference support files in data/ by path.
"""
from __future__ import annotations

import os
import sys
import re
import shutil

from . import applog
from .classify import daz_library_root

try:
    from send2trash import send2trash
except ImportError:  # pragma: no cover
    send2trash = None

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class FileOpError(Exception):
    pass


def safe_name(name: str) -> str:
    name = _BAD.sub("_", name).strip().rstrip(".")
    if not name:
        raise FileOpError("Please enter a name.")
    return name


def new_folder(parent: str, name: str) -> str:
    path = os.path.join(parent, safe_name(name))
    if os.path.exists(path):
        raise FileOpError("'%s' already exists." % name)
    os.makedirs(path)
    return path


def rename_folder(path: str, new_name: str) -> str:
    dest = os.path.join(os.path.dirname(path), safe_name(new_name))
    if os.path.exists(dest):
        raise FileOpError("'%s' already exists." % new_name)
    os.rename(path, dest)
    applog.log("folder renamed: %s to %s" % (path, os.path.basename(dest)))
    return dest


def trash(paths: list[str]) -> None:
    if send2trash is None:
        raise FileOpError("Install the send2trash package to delete files safely.")
    why = next(filter(None, (can_recycle(p) for p in paths if os.path.exists(p))), "")
    if why:                                 # checked before the first one goes
        raise FileOpError("Nothing was deleted: %s, so Windows would delete this for good. If you want that, delete it "
                          "in File Explorer." % why)
    for p in paths:
        if os.path.exists(p):
            send2trash(os.path.normpath(p))
            applog.log("moved to the Recycle Bin: %s" % p)


def _common_stem(files: list[str]) -> str:
    stems = [os.path.basename(f) for f in files]
    if len(stems) == 1:
        s = stems[0]
        return s[:-len(".duf.png")] if s.lower().endswith(".duf.png") else os.path.splitext(s)[0]
    prefix = os.path.commonprefix(stems)
    return prefix.rstrip("_- .")


def plan_rename(row, new_name: str) -> list[tuple[str, str]]:
    """Return [(old, new)] renames. Files that start with the asset's common
    filename stem get the new name; others are left alone."""
    new_name = safe_name(new_name)
    files = [f for f in row.files if os.path.dirname(f) == row.dir] or row.files
    stem = _common_stem([row.primary_path] if row.type in ("daz", "poser", "hdri") else files)
    if not stem:
        raise FileOpError("Can't work out a common file name for this asset.")
    plan = []
    for f in row.files:
        base = os.path.basename(f)
        if base.startswith(stem):
            plan.append((f, os.path.join(os.path.dirname(f), new_name + base[len(stem):])))
    for _, new in plan:
        if os.path.exists(new):
            raise FileOpError("%s already exists." % os.path.basename(new))
    return plan


def rename_asset(row, new_name: str) -> list[tuple[str, str]]:
    plan = plan_rename(row, new_name)
    done = []
    try:
        for old, new in plan:
            os.rename(old, new)
            done.append((old, new))
    except OSError as exc:
        for old, new in reversed(done):   # roll back
            try:
                os.rename(new, old)
            except OSError:
                pass
        raise FileOpError(str(exc))
    return plan


def plan_move(row, dest_dir: str) -> list[tuple[str, str]]:
    plan = []
    for f in dict.fromkeys(row.files):
        try:
            rel = os.path.relpath(f, row.dir)
        except ValueError:            # different drive
            rel = os.path.basename(f)
        if rel.startswith(".."):
            rel = os.path.basename(f)
        plan.append((f, os.path.join(dest_dir, rel)))
    for old, new in plan:
        if os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(new)):
            raise FileOpError("The asset is already in that folder.")
        if os.path.exists(new):
            raise FileOpError("%s already exists in the destination." % os.path.basename(new))
    return plan


def move_asset(row, dest_dir: str, copy: bool = False) -> list[tuple[str, str]]:
    plan = plan_move(row, dest_dir)
    done = []
    try:
        for old, new in plan:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            done.append((old, new))
            if copy:
                shutil.copy2(old, new)
            else:
                shutil.move(old, new)
    except OSError as exc:              # a full drive, a file in use: all of it goes back
        for old, new in reversed(done):
            try:
                if os.path.exists(old):             # copied, or only half moved
                    os.remove(new)
                else:
                    shutil.move(new, old)
            except OSError:
                pass
        raise FileOpError(str(exc))
    # remove empty texture subfolders left behind
    if not copy:
        for old, _ in plan:
            d = os.path.dirname(old)
            if d != row.dir:
                try:
                    os.rmdir(d)
                except OSError:
                    pass
    return plan


def move_back(pairs: list[tuple[str, str]]) -> None:
    """Undo a move or a rename: ``pairs`` are the (old, new) paths it made, files or a folder. All of them or none."""
    for old, new in pairs:
        if not os.path.exists(new):
            raise FileOpError("This can't be undone, %s is no longer there:\n%s" % (os.path.basename(new), os.path.dirname(new)))
        if os.path.exists(old):
            raise FileOpError("This can't be undone, there is another %s now:\n%s" % (os.path.basename(old), os.path.dirname(old)))
    done = []
    try:
        for old, new in reversed(pairs):
            os.makedirs(os.path.dirname(old), exist_ok=True)
            done.append((old, new))
            shutil.move(new, old)
    except OSError as exc:
        for old, new in reversed(done):
            try:
                if os.path.exists(new):             # only half moved: the whole one is still there
                    if os.path.isfile(old):
                        os.remove(old)
                else:
                    shutil.move(old, new)
            except OSError:
                pass
        raise FileOpError(str(exc))
    main = {os.path.dirname(new) for _old, new in pairs[:1]}
    for d in {os.path.dirname(new) for _old, new in pairs} - main:       # texture subfolders that the move had made
        try:
            os.rmdir(d)
        except OSError:
            pass
    applog.log("moved back: %s%s" % (pairs[0][1], " and %d more" % (len(pairs) - 1) if len(pairs) > 1 else ""))


def delete_asset(row) -> list[str]:
    trash(list(row.files))
    return list(row.files)


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists("%s (%d)%s" % (base, i, ext)):
        i += 1
    return "%s (%d)%s" % (base, i, ext)


def paste_folder(src: str, dest_parent: str, cut: bool = False) -> str:
    """Copy (or move, when cut) a whole folder into dest_parent. Never overwrites:
    a clash gets a ' (2)' suffix."""
    src = os.path.abspath(src)
    dest_parent = os.path.abspath(dest_parent)
    if not os.path.isdir(src):
        raise FileOpError("The folder no longer exists: %s" % src)
    if os.path.normcase(dest_parent + os.sep).startswith(os.path.normcase(src + os.sep)):
        raise FileOpError("Can't paste a folder into itself.")
    dest = _unique(os.path.join(dest_parent, os.path.basename(src.rstrip("\\/"))))
    if cut:
        shutil.move(src, dest)
        applog.log("folder moved: %s to %s" % (src, dest))
    else:
        shutil.copytree(src, dest)
    return dest


def folder_size(path: str) -> tuple[int, int]:
    """(files, bytes) of a file or a folder with everything in it."""
    if not os.path.isdir(path):
        return 1, os.path.getsize(path)
    n = size = 0
    for d, _subs, names in os.walk(path):
        for name in names:
            n += 1
            try:
                size += os.path.getsize(os.path.join(d, name))
            except OSError:
                pass
    return n, size


def needed_by_daz(path: str) -> bool:
    """Is this a folder that DAZ Studio and other items look for by its name: "data" or "Runtime" of a DAZ library, a
    folder in them, one that holds them, or a main folder such as "People"?"""
    root = daz_library_root(os.path.join(path, "x"))
    if root is None:
        try:
            return any(daz_library_root(os.path.join(path, n, "x")) for n in os.listdir(path)
                       if os.path.isdir(os.path.join(path, n)))
        except OSError:
            return False
    parts = [p for p in os.path.relpath(path, root).lower().split(os.sep) if p != "."]
    return len(parts) < 2 or parts[0] in ("data", "runtime")


def can_recycle(path: str) -> str:
    """'' when Windows would put this file in the Recycle Bin, else why not. Windows deletes a file for
    good, without asking, on drives that have no bin and when the file is too big for it."""
    if not sys.platform.startswith("win"):
        return ""
    import ctypes
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    try:
        if not drive or ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") != 3:       # 3: a fixed drive
            return "this drive has no Recycle Bin"
        if folder_size(path)[1] > 0.04 * shutil.disk_usage(drive + "\\").total:       # the bin holds about 5%
            return "it is too big for the Recycle Bin"
    except OSError as exc:
        return str(exc)
    return ""
