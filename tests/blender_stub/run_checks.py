"""Run inside Blender (bpy): AssetLoom's daztransfer + assetloom_verify against the stand-in."""
import importlib.util
import json
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import import_daz  # noqa: E402  the stand-in
import_daz.register()

spec = importlib.util.spec_from_file_location("dt", os.path.join(REPO, "hosts", "blender", "assetloom_bridge", "daztransfer.py"))
dt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dt)
tmp = tempfile.mkdtemp()


def touch(name):
    p = os.path.join(tmp, name)
    open(p, "w").write("{}")
    return p


ctx = bpy.context
fig = dt.import_figure(touch("Genesis 9.duf"), ctx)
assert fig["fit"] == "MORPHED" and fig["rig"] is not None, fig      # no .dbz next to it
rig = fig["rig"]
r = dt.apply_mod({"kind": "morph", "path": touch("body_Muscular.dsf"), "id": "body_Muscular"}, ctx, rig=rig, value=0.5)
assert r["ok"] and r["detail"]["moved"] == 1 and r["detail"]["slider"] == "body_Muscular", r
r = dt.apply_mod({"kind": "morph", "path": touch("mismatch.dsf")}, ctx, rig=rig)
assert not r["ok"] and "Vertex count mismatch" in r["message"], r
r = dt.apply_mod({"kind": "morph", "path": touch("flat.dsf")}, ctx, rig=rig)
assert not r["ok"] and "changed no vertices" in r["message"], r
r = dt.apply_mod({"kind": "pose", "path": touch("pose.duf")}, ctx, rig=rig)
assert r["ok"] and r["detail"]["bones"] == ["l_upperarm"], r
for pb in rig.pose.bones:
    pb.rotation_quaternion = (1, 0, 0, 0)
r = dt.apply_mod({"kind": "pose", "path": touch("nobones.duf")}, ctx, rig=rig)
assert r["ok"] is False and "no bone or vertex moved" in r["message"], r
open(os.path.join(tmp, "skin.jpg"), "wb").write(b"x")
r = dt.apply_mod({"kind": "material", "path": touch("skin.duf")}, ctx, rig=rig)
assert r["ok"] and "Materials changed" in r["message"], r
r = dt.apply_mod({"kind": "material", "path": touch("gone.duf")}, ctx, rig=rig)
assert not r["ok"] and "missing" in r["message"], r
r = dt.apply_mod({"kind": "script", "path": touch("x.dsa")}, ctx, rig=rig)
assert not r["ok"]
try:
    dt.import_figure(touch("broken.duf"), ctx)
    raise AssertionError("broken figure should fail")
except dt.TransferError as e:
    assert "Missing asset" in str(e)

# the background check script, end to end
job = {"figure": touch("Genesis 9.duf"), "content_dirs": [tmp], "out": os.path.join(tmp, "res.json"),
       "items": [{"kind": "morph", "path": touch("head_Long.dsf"), "id": "head_Long"},
                 {"kind": "morph", "path": touch("mismatch.dsf")},
                 {"kind": "pose", "path": touch("pose.duf")}]}
jp = os.path.join(tmp, "job.json")
json.dump(job, open(jp, "w"))
sys.argv = ["blender", "--", jp]
spec = importlib.util.spec_from_file_location("verify", os.path.join(REPO, "hosts", "blender", "assetloom_verify.py"))
ver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ver)
ver._load_transfer = lambda: dt
ver.main()
res = json.load(open(job["out"]))
oks = [i["ok"] for i in res["items"]]
assert oks == [True, False, True], res
assert import_daz._state["settings"]["contentDirs"] == [tmp.replace("\\", "/")]
print("BLENDER SIDE PASSED")
