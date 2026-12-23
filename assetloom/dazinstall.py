"""Install downloaded DAZ products (.zip, .rar, .7z) into a content library.

DAZ content is packed in many ways: "Content/data/...", "My Library/Runtime/...", a folder
with the product's name around it, or archives inside an archive. Unpacked as it is, much of
it ends up where DAZ Studio does not look. Here every file is placed by what it is, not by how
it was packed: what follows "data" or "Runtime" goes to the library's data or Runtime folder,
and what follows "People", "Props"... goes there.

Files that exist in the library are never replaced, and an install can be taken back
(placing.undo)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field

from . import config, placing

ARCHIVES = (".zip", ".rar", ".7z")

# what DAZ Studio (and Poser content) keeps below these two; a "data" or "Runtime" folder is only
# taken for the library's own when something like this follows
_RUNTIME = {"textures", "geometries", "libraries", "support", "morphs", "python", "reflection maps",
            "textures maps", "weightmaps", "ui", "prefs", "dynamic", "zeppers"}
# the folders at the top of a content library
_TOP = {"people", "props", "environments", "scenes", "scene builder", "scene subsets", "light presets", "lights",
        "camera presets", "render presets", "render settings", "shader presets", "shaders", "materials", "scripts",
        "animals", "vehicles", "figures", "aniblocks", "general", "presets", "templates",
        "documentation", "readme's", "readmes", "sound", "characters", "poses", "wardrobe", "clothing", "hair",
        "architecture", "accessories", "weapons", "environment"}
# never part of a content library, and nothing AssetLoom should put there
_REFUSED = (".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".lnk", ".dll", ".reg", ".hta", ".jar")
_SKIP_NAMES = {"manifest.dsx", "supplement.dsx", "thumbs.db", ".ds_store", "desktop.ini"}


def _safe(parts: list[str]) -> bool:
    return bool(parts) and all(
        p.strip(". ") and not re.search(r'[<>:"|?*\x00-\x1f]', p) and p == p.rstrip(". ") for p in parts)


def target_of(name: str) -> str | None:
    """Where a file of an archive belongs in a content library, or None when it is not content
    (a read-me at the top, a picture for the store)."""
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not _safe(parts) or len(parts) < 2:
        return None
    low = [p.lower() for p in parts]
    if low[-1] in _SKIP_NAMES or low[0] == "__macosx" or low[-1].endswith(_REFUSED):
        return None
    top = next((i for i, p in enumerate(low[:-1]) if p in _TOP), None)
    for i, p in enumerate(low[:-1]):
        # data/<vendor>/<product>/file
        if p == "data" and len(parts) - i >= 4 and (top is None or i < top or low[-1].endswith(".dsf")):
            return "/".join(["data"] + parts[i + 1:])
        if p == "runtime" and low[i + 1] in _RUNTIME and len(parts) - i >= 3:
            return "/".join(["Runtime"] + parts[i + 1:])
    if top is None:
        return None
    return "/".join(parts[top:])


@dataclass
class Download:
    """One archive and what is in it. Files of archives other than .zip are unpacked to ``temp``."""
    path: str
    files: list = field(default_factory=list)       # (where it is: name in the zip or full path, target, size)
    zips: list = field(default_factory=list)        # unpacked archives that were inside this one
    skipped: list = field(default_factory=list)     # names that are not content
    error: str = ""
    temp: str = ""
    unpacked: bool = False       # files are on the drive (full paths), not names in the zip

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def size(self) -> int:
        return sum(f[2] for f in self.all_files())

    def all_files(self) -> list:
        return self.files + [f for z in self.zips for f in z.all_files()]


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


def _unpack(path: str, dest: str) -> str:
    """Unpack with an outside program. Returns an error text or ''."""
    first = ""
    for prog in unpackers():
        err = _unpack_with(prog, path, dest)
        if not err:
            return ""
        first = first or err             # another program may know the format (newer .rar files)
        if "password" in err:
            break
    return first or "To open this file, install 7-Zip (7-zip.org)."


def _unpack_with(prog: str, path: str, dest: str) -> str:
    exe = os.path.basename(prog).lower()
    if exe.startswith("7z"):
        cmd = [prog, "x", "-y", "-p-", "-bd", "-o" + dest, "--", path]
    elif exe.startswith("unrar"):
        cmd = [prog, "x", "-y", "-p-", "-idq", "--", path, dest + os.sep]
    else:
        cmd = [prog, "-xf", path, "-C", dest]
    kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}    # no console window
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3600, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "Could not unpack it: %s" % e
    if r.returncode:
        text = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip()
        if "password" in text.lower() or "encrypted" in text.lower():
            return "It is protected with a password."
        last = text.splitlines()[-1][:200] if text else "error %d" % r.returncode
        return "Could not unpack it, it may be damaged or incomplete (%s)." % last
    return ""


def _temp(near: str = "") -> str:
    base = os.path.join(config.HOME, "unpack")
    try:
        os.makedirs(base, exist_ok=True)
        if near and shutil.disk_usage(base).free < 4 * os.path.getsize(near) + (1 << 30):
            base = os.path.dirname(near)         # not enough room: beside the download
    except OSError:
        pass
    return tempfile.mkdtemp(prefix="assetloom-", dir=base)


def read(path: str, depth: int = 0) -> Download:
    """Look into a download: which files go where. The library is not touched."""
    d = Download(path)
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                if any(i.flag_bits & 1 for i in infos):
                    d.error = "It is protected with a password."
                    return d
                for i in infos:
                    if i.filename.lower().endswith(ARCHIVES) and depth < 2:
                        d.temp = d.temp or _temp(path)
                        inner = os.path.join(d.temp, "%d-%s" % (len(d.zips), re.sub(
                            r'[<>:"|?*\\/\x00-\x1f]', "_", i.filename.replace("\\", "/").split("/")[-1])))
                        with z.open(i) as src, open(inner, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
                        d.zips.append(read(inner, depth + 1))
                        continue
                    t = target_of(i.filename)
                    if t:
                        d.files.append((i.filename, t, i.file_size))
                    else:
                        d.skipped.append(i.filename)
        elif path.lower().endswith(ARCHIVES):
            d.temp, d.unpacked = _temp(path), True
            d.error = _unpack(path, d.temp)
            if d.error:
                return d
            for base, dirs, names in os.walk(d.temp):
                dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(base, x))]
                for n in names:
                    p = os.path.join(base, n)
                    if os.path.islink(p):
                        continue
                    if n.lower().endswith(ARCHIVES) and depth < 2:
                        d.zips.append(read(p, depth + 1))
                        continue
                    rel = os.path.relpath(p, d.temp).replace(os.sep, "/")
                    t = target_of(rel)
                    if t:
                        d.files.append((p, t, os.path.getsize(p)))
                    else:
                        d.skipped.append(rel)
        else:
            d.error = "This is not a .zip, .rar or .7z file."
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as e:
        d.error = "Could not read it, it may be damaged or incomplete (%s)." % e
    if not d.error and not d.all_files():
        inner = [z.error for z in d.zips if z.error]
        d.error = inner[0] if inner else "There is no DAZ content in it (no data, Runtime, People or Props folder)."
    return d


def forget(d: Download) -> None:
    """Remove what was unpacked for looking."""
    for z in d.zips:
        forget(z)
    if d.temp:
        shutil.rmtree(d.temp, ignore_errors=True)
        d.temp = ""


def _spelling(library: str, target: str, cache: dict) -> str:
    """The target with the folder names as the library spells them ("runtime/textures")."""
    cur, out = library, []
    parts = target.split("/")
    for i, p in enumerate(parts):
        if cur not in cache:
            try:
                cache[cur] = {n.lower(): n for n in os.listdir(cur)}
            except OSError:
                cache[cur] = {}
        real = cache[cur].get(p.lower())
        if real is None:
            out += parts[i:]
            break
        out.append(real)
        cur = os.path.join(cur, real)
    return "/".join(out)


def already_there(d: Download, library: str) -> int:
    cache: dict = {}
    return sum(os.path.exists(os.path.join(library, *_spelling(library, t, cache).split("/")))
               for _s, t, _n in d.all_files())


def install(d: Download, library: str, progress=None, stop=None) -> tuple[int, int, list[str]]:
    """Copy a download's files into the library. Returns (new files, files that were there
    already, errors)."""
    made: list = []
    result = [0, []]
    try:
        _install(d, library, made, result, len(d.all_files()), progress, stop, {})
    finally:
        placing.note(made, d.name)
    return len(made), result[0], result[1]


def _install(d, library, made, result, total, progress, stop, cache):
    z = zipfile.ZipFile(d.path) if d.files and not d.unpacked else None
    try:
        for name, target, _size in d.files:
            if stop and stop():
                return
            dst = os.path.join(library, *_spelling(library, target, cache).split("/"))
            part = dst + ".assetloom-part"
            if progress and (len(made) + result[0]) % 20 == 0:
                progress(len(made) + result[0], total)
            if os.path.exists(dst):
                result[0] += 1
                continue
            try:
                folder = os.path.dirname(dst)
                if not os.path.isdir(folder):
                    os.makedirs(folder, exist_ok=True)
                    cache.clear()
                with (z.open(name) if z else open(name, "rb")) as src, open(part, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                os.rename(part, dst)
                st = os.stat(dst)
                made.append([dst, st.st_size, st.st_mtime])
            except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
                result[1].append("%s: %s" % (os.path.basename(dst), e))
                try:
                    os.remove(part)
                except OSError:
                    pass
                if len(result[1]) > 50:
                    return
    finally:
        if z:
            z.close()
    for inner in d.zips:
        _install(inner, library, made, result, total, progress, stop, cache)


def fills(d: Download, wanted: set[str]) -> int:
    """How many of the missing files (library paths, lower case) this download holds."""
    return len({t.lower() for _s, t, _n in d.all_files()} & wanted)
