"""Install the AssetLoom add-on into Blender with Blender's own command line
(``blender --command extension install-file``, Blender 4.2 and newer)."""
from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
import sys
import zipfile

from . import hostenv, render

MODULE = "assetloom_bridge"
MIN_BLENDER = (4, 2)
RENEWS = (0, 10, 21)        # from this version on, the add-on starts a newer one by itself in an open Blender
_FLAGS = 0x08000000 if sys.platform.startswith("win") else 0     # CREATE_NO_WINDOW


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def blenders(configured: str = "") -> list[tuple[str, str]]:
    """(blender.exe, version) of every Blender that takes extensions, the one from Settings first.
    Two copies of one version share their add-ons, so only the first is listed."""
    out: list[tuple[str, str]] = []
    for exe in render.find_blenders(configured):
        ver = hostenv.blender_version_of(exe)
        if _numbers(ver)[:2] >= MIN_BLENDER and ver not in [v for _e, v in out]:
            out.append((exe, ver))
    return out


def zip_version(zip_path: str) -> str:
    """The add-on version inside the zip."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            m = re.search(r'^version\s*=\s*"([^"]+)"', z.read(MODULE + "/blender_manifest.toml").decode("utf-8"), re.M)
            return m.group(1) if m else ""
    except (OSError, KeyError, zipfile.BadZipFile):
        return ""


def _config_dir(version: str) -> str:
    return next((d for d in hostenv.blender_config_dirs() if os.path.basename(d) == version), "")


def installed_version(blender_version: str) -> str:
    """Version of the add-on in that Blender, '' when it isn't there."""
    d = _config_dir(blender_version)
    return hostenv.find_addon(d, MODULE)[1] if d else ""


def outdated(source: str) -> tuple[str, str] | None:
    """(Blender version, add-on version) when the newest Blender that has the AssetLoom add-on has an older one
    than ``source``, the add-on's folder in this AssetLoom, or other files under the same number. Reads a few small files, starts nothing."""
    have = [(_numbers(os.path.basename(d)), os.path.basename(d), hostenv.find_addon(d, MODULE)[1])
            for d in hostenv.blender_config_dirs()]
    have = [x for x in have if x[2] and x[0][:2] >= MIN_BLENDER]
    if not have:
        return None
    _n, blender, version = max(have)
    mine, theirs = _numbers(hostenv._manifest_version(source)), _numbers(version)
    old = theirs < mine or theirs == mine and _differs(source, hostenv.find_addon(_config_dir(blender), MODULE)[0])
    return (blender, version) if old else None


def _files(source: str) -> list[str]:
    return [n for n in os.listdir(source) if n.endswith((".py", ".toml"))]


def _differs(source: str, folder: str) -> bool:
    def text(path):
        with open(path, "rb") as fh:
            return fh.read().replace(b"\r\n", b"\n")
    try:
        return any(not os.path.isfile(os.path.join(folder, n)) or
                   text(os.path.join(source, n)) != text(os.path.join(folder, n)) for n in _files(source))
    except OSError:
        return False


def refresh(source: str) -> str | None:
    """Bring the add-on that ``outdated`` finds to the version in ``source``: only its files change, not Blender's
    preferences. "" when that was done, "open" when a Blender is running that has to be closed first, None when there is nothing to do."""
    old = outdated(source)
    if old is None:
        return None
    if _numbers(old[1]) < RENEWS and is_running():
        return "open"
    folder = hostenv.find_addon(_config_dir(old[0]), MODULE)[0]
    names = sorted(_files(source),
                   key=lambda n: (n == "blender_manifest.toml", n))         # the version last: it says all is there
    new = [os.path.join(folder, n + ".new") for n in names]
    try:
        for n, tmp in zip(names, new):
            shutil.copyfile(os.path.join(source, n), tmp)
        for n, tmp in zip(names, new):
            os.replace(tmp, os.path.join(folder, n))
    finally:
        for tmp in new:
            if os.path.exists(tmp):
                os.remove(tmp)
    return ""


def old_style_copy(blender_version: str) -> str:
    """The folder of a copy installed the old way (scripts/addons), which clashes with the extension."""
    d = _config_dir(blender_version)
    p = os.path.join(d, "scripts", "addons", MODULE) if d else ""
    return p if p and os.path.isdir(p) else ""


def is_running() -> bool:
    """Whether a Blender is open. An open Blender can write its old preferences over the new ones
    when it closes, and the add-on would be off again."""
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq blender.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, errors="replace", timeout=20,
                                 creationflags=_FLAGS).stdout
            return any(row and row[0].lower() == "blender.exe" for row in csv.reader(out.splitlines()))
        return subprocess.run(["pgrep", "-xi", "blender"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def install(exe: str, zip_path: str, timeout: float = 180) -> tuple[bool, str]:
    """Install and enable the add-on. (True, version) or (False, what went wrong)."""
    try:
        p = subprocess.run([exe, "--command", "extension", "install-file", "--repo", "user_default", "--enable",
                            zip_path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=_FLAGS)
    except subprocess.TimeoutExpired:
        return False, "Blender did not finish within %d minutes." % (timeout // 60)
    except OSError as e:
        return False, "Blender could not be started: %s" % e
    lines = [x.strip() for x in p.stdout.splitlines() if x.strip()]
    errors = [x for x in lines if re.match(r"(error|fatal)\b", x, re.I)]
    if p.returncode or errors:
        return False, "\n".join((errors or lines)[-4:]) or "Blender stopped with code %s." % p.returncode
    want, ver = zip_version(zip_path), hostenv.blender_version_of(exe)
    # A portable Blender keeps its add-ons elsewhere: then only Blender's own answer counts.
    have = installed_version(ver)
    if have and want and _numbers(have) != _numbers(want):
        return False, "Blender still has version %s of the add-on." % have
    return True, want
