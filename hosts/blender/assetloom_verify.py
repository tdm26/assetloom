"""AssetLoom background check: does a DAZ item survive the trip into Blender?

Run by AssetLoom as
    blender -b --python assetloom_verify.py -- job.json

job.json: {"figure": ".../Genesis 9.duf", "content_dirs": [...], "items": [{"kind", "path", "id"}],
           "out": "result.json"}

A hidden Blender (with your preferences, so your Diffeomorphic install is used) imports the
figure with Diffeomorphic, applies every item and checks the scene really changed: a morph
must become a slider that moves vertices, a pose must rotate bones, a material must change
the surfaces and find its textures. Results are written after every item, so a crash keeps
what was checked so far.
"""
import importlib.util
import json
import os
import sys
import time
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_transfer():
    spec = importlib.util.spec_from_file_location(
        "assetloom_daztransfer", os.path.join(HERE, "assetloom_bridge", "daztransfer.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _reset(rig, mesh, context):
    """Back to rest: sliders 0, pose cleared, actions removed."""
    if rig is None:
        return
    for k in list(rig.keys()):
        try:
            if isinstance(rig[k], float):
                rig[k] = 0.0
        except Exception:
            pass
    for pb in rig.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
    if rig.animation_data:
        rig.animation_data.action = None
    if mesh is not None and mesh.data.shape_keys:
        for kb in mesh.data.shape_keys.key_blocks[1:]:
            kb.value = 0.0          # driven keys follow their sliders again on the next update
    context.view_layer.update()


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("usage: blender -b --python assetloom_verify.py -- job.json")
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        job = json.load(fh)
    out = job.get("out") or os.path.splitext(argv[0])[0] + "-result.json"
    res = {"started": time.time(), "blender": bpy.app.version_string, "diffeo": "", "figure": job.get("figure"),
           "items": [], "errors": []}

    def save():
        res["finished"] = time.time()
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1)
        os.replace(tmp, out)

    try:
        dt = _load_transfer()
        dt.ensure_diffeo()
        res["diffeo"] = dt.version()
        if job.get("content_dirs"):
            dt.set_content_dirs(job["content_dirs"])
        ctx = bpy.context
        # start from an empty scene
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        fig = dt.import_figure(job["figure"], ctx)
        res["figure_message"] = fig["message"]
        rig = fig["rig"]
        mesh = dt.main_mesh(rig) if rig else (fig["meshes"][0] if fig["meshes"] else None)
        save()
        for it in job.get("items", []):
            t0 = time.time()
            try:
                r = dt.apply_mod(it, ctx, rig=rig)
            except Exception as e:
                r = {"ok": False, "message": "%s: %s" % (type(e).__name__, e)}
                traceback.print_exc()
            r.update(path=it.get("path"), kind=it.get("kind"), seconds=round(time.time() - t0, 2))
            res["items"].append(r)
            try:
                _reset(rig, mesh, ctx)
            except Exception:
                pass
            save()
    except Exception as e:
        res["errors"].append("%s: %s" % (type(e).__name__, e))
        traceback.print_exc()
    save()
    print("[AssetLoom verify] %d items checked, %d passed" % (
        len(res["items"]), sum(1 for r in res["items"] if r.get("ok"))))
    return 0


if __name__ == "__main__":
    main()
