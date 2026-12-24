"""Check GitHub Releases for a newer AssetLoom.

Uses the public GitHub REST endpoint ``/repos/{owner}/{repo}/releases/latest``.
Private repos need a token (``GITHUB_TOKEN`` env var). Nothing is downloaded
automatically: the app shows the release notes and opens the download page,
or runs the downloaded installer only after the user agrees.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

from . import __version__


def _ver(s: str) -> tuple:
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_newer(remote: str, local: str = __version__) -> bool:
    return _ver(remote) > _ver(local)


def latest_release(repo: str, timeout: float = 8.0) -> dict | None:
    if not repo or "/" not in repo:
        return None
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/releases/latest" % repo.strip("/"),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "AssetLoom-updater"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", "Bearer " + tok)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except Exception:
        return None
    setup = next((a for a in data.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
    return {"version": data.get("tag_name", ""), "name": data.get("name", ""),
            "notes": data.get("body", ""), "url": data.get("html_url", ""),
            "installer": setup.get("browser_download_url") if setup else None}


def app_folder() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def version_on_disk(folder: str = "", settle: float = 60.0) -> str:
    """The newer version that was put in AssetLoom's own folder while it runs, or ''. Files that are
    still being copied (the newest is under ``settle`` seconds old) don't count yet."""
    if getattr(sys, "frozen", False):        # the installer replaces the program itself
        return ""
    pkg = os.path.join(folder or app_folder(), "assetloom")
    try:
        with open(os.path.join(pkg, "__init__.py"), encoding="utf-8") as fh:
            m = re.search(r'^__version__\s*=\s*"([^"]+)"', fh.read(), re.M)
        if not m or not is_newer(m.group(1)):
            return ""
        newest = max(e.stat().st_mtime for d in (pkg, os.path.join(pkg, "ui")) for e in os.scandir(d)
                     if e.name.endswith(".py"))
    except (OSError, ValueError):
        return ""
    return m.group(1) if time.time() - newest >= settle else ""


def start_again(minimized: bool = False) -> None:
    """Start the version on disk. Call it when this one has closed. run.bat also installs what a new
    version needs."""
    root = app_folder()
    args = ["--minimized"] if minimized else []
    bat = os.path.join(root, "run.bat")
    if sys.platform.startswith("win") and os.path.isfile(bat):
        os.startfile(bat, arguments=" ".join(args), cwd=root)
    else:
        subprocess.Popen([sys.executable, "-m", "assetloom"] + args, cwd=root, start_new_session=True)


def check(repo: str) -> dict | None:
    """The latest release if it is newer than this build, else None."""
    rel = latest_release(repo)
    return rel if rel and is_newer(rel["version"]) else None
