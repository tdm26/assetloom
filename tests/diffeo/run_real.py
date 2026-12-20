"""Run inside Blender's Python with the REAL Diffeomorphic enabled (BLENDER_USER_SCRIPTS
pointing at a folder whose addons/ holds import_daz and assetloom_bridge). Checks AssetLoom's
background check script and the add-on's apply job on the MiniGen figure."""
import json
import os
import runpy
import sys
import tempfile

import bpy  # noqa: I001  (bpy first: it makes addon_utils importable)
import addon_utils

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import minigen  # noqa: E402

tmp = tempfile.mkdtemp()
root = os.path.join(tmp, "lib")
P = minigen.build(root)
home = os.path.join(tmp, "home")
os.environ["ASSETLOOM_HOME"] = home
job = {"figure": P["figure_duf"], "content_dirs": [root], "out": os.path.join(tmp, "res.json"),
       "items": [{"kind": "morph", "path": P["morph"], "id": "head_Wide"},
                 {"kind": "morph", "path": P["bad_morph"], "id": "wrong_Mesh"},
                 {"kind": "pose", "path": P["pose"]}, {"kind": "material", "path": P["material"]}]}
jp = os.path.join(tmp, "job.json")
json.dump(job, open(jp, "w"))
sys.argv = ["blender", "--", jp]
runpy.run_path(os.path.join(REPO, "hosts", "blender", "assetloom_verify.py"), run_name="__main__")
res = json.load(open(job["out"]))
assert not res["errors"], res
ok = [i["ok"] for i in res["items"]]
assert ok == [True, False, True, True], res
assert "moves 32 vertices" in res["items"][0]["message"], res
assert "Genesis 8" in res["items"][1]["message"], res          # Diffeomorphic's own reason
assert addon_utils.enable("assetloom_bridge", default_set=True, persistent=False) is not None
from assetloom_bridge import run_job  # noqa: E402
qd = os.path.join(home, "queue", "blender")
os.makedirs(qd, exist_ok=True)
qj = os.path.join(qd, "1.json")
json.dump({"version": 1, "id": "j1", "action": "apply_mod", "options": {},
           "asset": {"name": "Head Wide", "type": "daz", "primary": P["morph"]},
           "mod": {"kind": "morph", "path": P["morph"], "id": "head_Wide", "label": "Head Wide", "value": 0.5,
                   "target": "t", "content_dirs": [root]}}, open(qj, "w"))
bpy.context.view_layer.objects.active = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
msg = run_job(qj)
assert "at 50%" in msg, msg
r = json.load(open(os.path.join(home, "compat", "results", "j1.json")))
assert r["ok"] and r["diffeo"], r
print("REAL DIFFEOMORPHIC PASSED", res["diffeo"])
