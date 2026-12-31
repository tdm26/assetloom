"""Put an animation of the DAZ library on its plain character and save that as a Blender scene, for AssetLoom's Animation tab."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import traceback

import bpy

_PREFIX = "ASSETLOOM_ANIMATION "


def say(kind, message=""):
    print(_PREFIX + json.dumps({"kind": kind, "message": message}), flush=True)


def _transfer():
    file = Path(__file__).resolve().parent / "assetloom_bridge" / "daztransfer.py"
    spec = importlib.util.spec_from_file_location("assetloom_daztransfer", file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _save(path):
    """Under its own name only when it is complete."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = f"{path[:-6]}.{os.getpid()}.part.blend"
    bpy.context.preferences.filepaths.save_version = 0
    try:
        bpy.ops.wm.save_as_mainfile(filepath=part, compress=True, copy=True)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)


def make(job):
    daz = _transfer()
    if os.path.isfile(job["stand"]):
        bpy.ops.wm.open_mainfile(filepath=job["stand"], load_ui=False, use_scripts=True)
        os.utime(job["stand"])          # used now: others are cleared away first
        daz.set_content_dirs(job["dirs"])
    else:
        say("progress", f"Loading {job['figure']}. This is only slow the first time…")
        bpy.ops.wm.read_homefile(use_empty=True)
        daz.set_content_dirs(job["dirs"])
        bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = 30, 1.0       # as in DAZ Studio
        daz.send(job["character"], bpy.context, job["dirs"])
        if daz.find_rig(bpy.context) is None:
            raise RuntimeError(f"{job['figure']} could not be loaded.")
        _save(job["stand"])
    say("progress", "Putting the animation on the character…")
    rig = daz.find_rig(bpy.context)
    done = daz.apply_mod({"kind": "animation", "path": job["animation"], "dirs": job["dirs"]}, bpy.context, rig)
    if not done["ok"]:
        raise RuntimeError(done["message"])
    _save(job["scene"])


if __name__ == "__main__":
    try:
        make(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8")))
        say("done")
    except Exception as exc:
        traceback.print_exc()
        say("error", str(exc) or repr(exc))
