"""Rendered thumbnails: drive a background Blender to render models and materials."""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

from . import config


def rendered_path(asset_id: str) -> str:
    return os.path.join(config.THUMB_DIR, "rendered", asset_id + ".png")


def _registered_blender() -> list[str]:
    """The Blender that opens .blend files, wherever it was installed (any drive or folder)."""
    try:
        import winreg
        kind = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, ".blend")
        cmd = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, kind + r"\shell\open\command")
    except (ImportError, OSError):
        return []
    exe = cmd.split('"')[1] if cmd.startswith('"') else cmd.split(" %")[0]
    # Windows starts the launcher, which can't run hidden jobs
    return [os.path.join(os.path.dirname(exe), "blender.exe")]


def find_blender(configured: str = "") -> str | None:
    found = find_blenders(configured)
    return found[0] if found else None


def find_blenders(configured: str = "") -> list[str]:
    """Every Blender on this PC, the one from Settings first."""
    cands = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            cands += sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender*",
                                                   "blender.exe")), reverse=True)
        cands += sorted(glob.glob(os.path.expanduser(
            r"~\AppData\Local\Programs\Blender Foundation\Blender*\blender.exe")), reverse=True)
        steam = r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
        cands.append(steam)
    elif sys.platform == "darwin":
        cands += ["/Applications/Blender.app/Contents/MacOS/Blender"]
    w = shutil.which("blender")
    if sys.platform.startswith("win"):
        cands += _registered_blender()
    if w:
        cands.insert(0, w)
    if configured:
        cands.insert(0, configured)
    return [c for c in dict.fromkeys(cands) if os.path.isfile(c)]


def script_path(resource_dir: str) -> str:
    return os.path.join(resource_dir, "hosts", "blender", "render_thumbs.py")


def render(rows, blender: str, resource_dir: str, size: int = 384, engine: str = "auto",
           on_line=None, cancelled=None, shape: str = "sphere") -> dict[str, bool]:
    """Render thumbnails for rows (models, materials, HDRIs) in one Blender run."""
    from .bridge import make_job
    jobs = []
    for r in rows:
        if r.type not in ("model", "material", "hdri"):
            continue
        jobs.append({"asset": make_job(r, "render")["asset"], "out": rendered_path(r.id),
                     "size": size, "samples": 32,
                     "shape": shape if r.type == "material" else "sphere"})
    if not jobs:
        return {}
    fd, jobfile = tempfile.mkstemp(suffix=".json", prefix="assetloom-render-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(jobs, fh)
    cmd = [blender, "-b", "--factory-startup", "--python", script_path(resource_dir), "--",
           jobfile, engine]
    flags = 0x08000000 if sys.platform.startswith("win") else 0   # CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", creationflags=flags)
    ok: dict[str, bool] = {}
    for line in proc.stdout:
        if cancelled and cancelled():
            proc.kill()
            break
        if line.startswith("ASSETLOOM_RENDERED"):
            out = line.split(" ", 1)[1].strip()
            ok[os.path.splitext(os.path.basename(out))[0]] = True
            if on_line:
                on_line(line.strip())
        elif line.startswith("ASSETLOOM_FAILED"):
            parts = line.split(" ", 2)
            ok[parts[1] if len(parts) > 1 else "?"] = False
            if on_line:
                on_line(line.strip())
    proc.wait()
    for f in (jobfile, jobfile + ".result.json"):
        try:
            os.remove(f)
        except OSError:
            pass
    return ok


def convert_to_glb(row, blender: str, resource_dir: str, timeout: int = 180) -> str | None:
    """Convert FBX/.blend/USD/Alembic to a cached GLB for the 3D viewer."""
    out = os.path.join(config.THUMB_DIR, "glb", row.id + ".glb")
    src = row.primary_path
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return out
    script = os.path.join(resource_dir, "hosts", "blender", "convert_glb.py")
    flags = 0x08000000 if sys.platform.startswith("win") else 0
    try:
        subprocess.run([blender, "-b", "--factory-startup", "--python", script, "--", src, out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                       creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out if os.path.exists(out) else None
