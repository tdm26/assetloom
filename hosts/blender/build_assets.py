"""Write library items as Blender assets, one small .blend per item.

Run by the AssetLoom app:
    blender -b --factory-startup --python build_assets.py -- jobs.json

jobs.json is a list of {"asset": {...same as a bridge job...}, "out": "x.blend",
"catalog": uuid, "tags": [...], "preview": "x.jpg"}. Textures stay where they are and are
linked by their full path, so nothing is copied.
"""
import json
import os
import sys
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import assetloom_bridge as AB  # noqa: E402  (shares the importers and material builder)

core = AB.core


def make_block(asset):
    """The data-block that becomes the asset."""
    kind = asset["type"]
    if kind == "material":
        return core.build_material(asset["name"], core.maps_for(asset), disp_mode="NORMAL")
    if kind == "hdri":
        core.set_world_hdri(asset, bpy.context)
        return bpy.context.scene.world
    # a collection, so a model of many parts is placed as one
    core.import_model(asset, bpy.context, location=(0, 0, 0))
    objs = list(bpy.context.scene.collection.all_objects)
    if not any(o.type in {"MESH", "CURVE", "CURVES", "SURFACE", "FONT", "META", "VOLUME"} for o in objs):
        raise RuntimeError("the file holds no model")
    coll = bpy.data.collections.new(asset["name"])
    for o in objs:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    bpy.context.scene.collection.children.link(coll)
    return coll


def build(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    asset = job["asset"]
    block = make_block(asset)
    block.asset_mark()
    block.use_fake_user = True
    data = block.asset_data
    data.catalog_id = job["catalog"]
    data.description = job.get("description", "")
    for t in job.get("tags", []):
        data.tags.new(t, skip_if_exists=True)
    if job.get("preview") and os.path.isfile(job["preview"]):
        try:
            with bpy.context.temp_override(id=block):
                bpy.ops.ed.lib_id_load_custom_preview(filepath=job["preview"])
        except Exception:
            traceback.print_exc()           # an asset without a picture still works
    os.makedirs(os.path.dirname(job["out"]), exist_ok=True)
    tmp = job["out"] + ".new.blend"
    bpy.ops.wm.save_as_mainfile(filepath=tmp, compress=True, relative_remap=False, check_existing=False)
    os.replace(tmp, job["out"])


def main():
    with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as fh:
        jobs = json.load(fh)
    for job in jobs:
        aid = job["asset"]["id"]
        print("ASSETLOOM_START", aid, flush=True)
        try:
            build(job)
            print("ASSETLOOM_DONE", aid, flush=True)
        except Exception as e:
            traceback.print_exc()
            print("ASSETLOOM_FAILED", aid, " ".join(str(e).split()) or type(e).__name__, flush=True)


if __name__ == "__main__":
    main()
