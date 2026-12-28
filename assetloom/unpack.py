"""Unpack .rar and .7z downloads with a program that is on the PC (7-Zip, WinRAR, Windows' tar)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import config


def unpackers() -> list[str]:
    """Programs that unpack .rar and .7z, best first: 7-Zip, WinRAR's UnRAR, the tar of Windows."""
    env, out = os.environ, []
    if sys.platform.startswith("win"):
        for sub in (r"7-Zip\7z.exe", r"WinRAR\UnRAR.exe"):
            out += [os.path.join(base, sub) for base in dict.fromkeys(
                (env.get("ProgramFiles"), env.get("ProgramW6432"), env.get("ProgramFiles(x86)"))) if base]
        out.append(os.path.join(env.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe"))
        return [p for p in out if os.path.isfile(p)]
    return [p for p in map(shutil.which, ("7z", "7zz", "unrar", "bsdtar")) if p]


_BAD_FILE = re.compile(r"ERROR: (?:CRC Failed|Data Error)(?: in encrypted file\. Wrong password\?)? ?: (.+)")


def _bad_files(text: str) -> list[str] | None:
    """The damaged files 7-Zip names, when they are all that went wrong; it unpacks the others."""
    errors = [x.strip() for x in text.splitlines() if x.strip().startswith("ERROR")]
    names = [m.group(1).strip() for m in map(_BAD_FILE.match, errors) if m]
    return names if names and len(names) == len(errors) and "password" not in text.lower() else None


def listing(path: str) -> list[tuple[str, int]] | None:
    """(name, size) of the files in a .rar or .7z, without unpacking it. None when no program here can tell."""
    kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}
    for prog in unpackers():
        exe = os.path.basename(prog).lower()
        if exe.startswith("7z"):
            cmd, name, folder = [prog, "l", "-slt", "-ba", "-p-", "-sccUTF-8", "--", path], "Path = ", "Folder = +"
        elif exe.startswith("unrar"):
            cmd, name, folder = [prog, "lt", "-p-", "--", path], "Name: ", "Type: Directory"
        else:
            continue
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, **kw)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode:
            continue
        out: list = []                       # [name, size, is a folder]
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line.startswith(name):
                out.append([line[len(name):], -1, False])
            elif out and line.startswith(("Size = ", "Size: ")):
                size = line.split(" ")[-1]
                out[-1][1] = int(size) if size.isdigit() else -1
            elif out and (line == folder or line.startswith("Attributes = D")):
                out[-1][2] = True
        return [(n.replace("\\", "/"), size) for n, size, is_dir in out if not is_dir]
    return None


def checksums(path: str) -> dict[str, int]:
    """{name: CRC-32} of what is in a .rar or .7z, as 7-Zip lists it."""
    kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}
    for prog in unpackers():
        if not os.path.basename(prog).lower().startswith("7z"):
            continue
        try:
            r = subprocess.run([prog, "l", "-slt", "-ba", "-p-", "-sccUTF-8", "--", path],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=120, **kw)
        except (OSError, subprocess.TimeoutExpired):
            continue
        out, name = {}, ""
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            if line.startswith("Path = "):
                name = line[7:].strip().replace("\\", "/")
            elif re.match(r"CRC = [0-9A-Fa-f]{8}\s*$", line):
                out[name] = int(line[6:], 16)
        if out:
            return out
    return {}


def unpack(path: str, dest: str, damaged: list | None = None, stopped=None) -> str:
    """Unpack with an outside program. Returns an error text or ''. With a list for ``damaged``, a few files
    that are broken inside the archive go there, and the rest counts as unpacked. ``stopped``: background work, which
    leaves the PC to others and gives up when that says so."""
    first = ""
    for prog in unpackers():
        err = _unpack_with(prog, path, dest, damaged, stopped)
        if not err:
            return ""
        first = first or err             # another program may know the format (newer .rar files)
        if "password" in err or (stopped and stopped()):
            break
    return first or "To open this file, install 7-Zip (7-zip.org)."


def _run_gently(cmd, stopped, **kw):
    """Like subprocess.run for background work: below normal priority, ended when ``stopped``."""
    if sys.platform.startswith("win"):
        kw["creationflags"] = kw.get("creationflags", 0) | 0x4000
    with tempfile.TemporaryFile() as said:
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT, **kw) as p:
            end = time.time() + 3600
            while p.poll() is None:
                if stopped() or time.time() > end:
                    p.kill()
                    break
                time.sleep(0.1)
        said.seek(0)
        return subprocess.CompletedProcess(cmd, p.returncode or (1 if stopped() else 0), said.read(), b"")


def _unpack_with(prog: str, path: str, dest: str, damaged: list | None = None, stopped=None) -> str:
    exe = os.path.basename(prog).lower()
    if exe.startswith("7z"):
        cmd = [prog, "x", "-y", "-p-", "-bd", "-sccUTF-8", "-o" + dest, "--", path]
    elif exe.startswith("unrar"):
        cmd = [prog, "x", "-y", "-p-", "-idq", "--", path, dest + os.sep]
    else:
        cmd = [prog, "-xf", path, "-C", dest]
    kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}    # no console window
    try:
        r = _run_gently(cmd, stopped, **kw) if stopped else subprocess.run(
            cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3600, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "Could not unpack it: %s" % e
    if r.returncode:
        text = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip()
        if "password" in text.lower() or "encrypted" in text.lower():
            return "It is protected with a password."
        bad = _bad_files(text) if damaged is not None and exe.startswith("7z") else None
        if bad:
            damaged += bad
            return ""
        last = text.splitlines()[-1][:200] if text else "error %d" % r.returncode
        return "Could not unpack it, it may be damaged or incomplete (%s)." % last
    return ""


def temp_dir(near: str = "", size: int = 0) -> str:
    """``size``: how much ``near`` holds, when it is a folder."""
    base = os.path.join(config.HOME, "unpack")
    try:
        os.makedirs(base, exist_ok=True)
        for e in os.scandir(base):           # left behind when AssetLoom was closed in the middle
            if e.name.startswith("assetloom-") and time.time() - e.stat().st_mtime > 2 * 86400:
                shutil.rmtree(e.path, ignore_errors=True)
        if near and shutil.disk_usage(base).free < 4 * (size or os.path.getsize(near)) + (1 << 30):
            base = os.path.dirname(near)         # not enough room: beside the download
    except OSError:
        pass
    return tempfile.mkdtemp(prefix="assetloom-", dir=base)
