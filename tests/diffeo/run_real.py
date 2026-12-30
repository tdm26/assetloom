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

# Send to Blender: clothing goes on the character in the scene and follows it
from assetloom_bridge import daztransfer as dt  # noqa: E402
C = bpy.context
rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = dt.main_mesh(rig)


def slide(prop, value):
    rig[prop] = value
    rig.update_tag()
    dt._refresh_drivers(rig, *[o.data.shape_keys for o in bpy.data.objects if o.type == "MESH" and o.data.shape_keys])
    C.view_layer.update()


def width(ob):
    return max(v.x for v in dt._mesh_positions(ob, C))


r = dt.apply_mod({"kind": "morph", "path": P["body_morph"], "id": "body_Big"}, C, rig, 1.0)      # big before the shirt
assert r["ok"], r
rig.location = (2, 1, 0)                          # moved, posed, and with another rig below it
extra = bpy.data.objects.new("My Prop Rig", bpy.data.armatures.new("My Prop Rig"))
C.scene.collection.objects.link(extra)
extra.parent = rig
C.view_layer.objects.active = body
shirt_path = minigen._shirt(root)
assert dt.duf_kind(shirt_path) == "wearable" and dt.duf_kind(P["pose"]) == "pose"
assert dt.duf_kind(P["material"]) == "material" and dt.duf_kind(P["figure_duf"]) == ""
msg = dt.send(shirt_path, C)
assert "follows its poses and" in msg, msg
shirt = bpy.data.objects["Mini Shirt Mesh"]
keeps = shirt.modifiers.get(dt.OUT)                # skin stays below it in every pose
assert keeps is None or (keeps.target == body and keeps.wrap_mode == "OUTSIDE"), keeps
assert shirt.parent == rig and "Mini Shirt" not in bpy.data.objects, [o.name for o in bpy.data.objects]
assert "My Prop Rig" in bpy.data.objects and extra.parent == rig and not extra.hide_get()
assert C.view_layer.objects.active == rig and tuple(rig.location) == (2, 1, 0)
assert (shirt.matrix_world.translation - rig.matrix_world.translation).length < 1e-6
big = width(shirt)
slide("body_Big", 0.0)
assert width(shirt) < big * 0.8, (width(shirt), big)            # the slider moves the shirt with the body
before = dt._mesh_positions(shirt, C)
rig.pose.bones["spine1"].rotation_mode = "XYZ"
rig.pose.bones["spine1"].rotation_euler.x += 0.5
C.view_layer.update()
assert dt._moved(before, dt._mesh_positions(shirt, C)) > 0
bones = len(rig.data.bones)
slide("body_Big", 1.0)
r = dt.apply_mod({"kind": "pose", "path": P["pose"]}, C, rig, None)
assert r["ok"] and rig["body_Big"] == 1.0, (r, rig["body_Big"])   # a pose leaves the body's shape alone
slide("body_Big", 0.0)
msg = dt.send(minigen._shirt(root, "Other Shirt", "g8_"), C)       # made for another figure
assert "made for another figure" in msg and len(rig.data.bones) == bones, msg
assert "Other Shirt" in bpy.data.objects and bpy.data.objects["Other Shirt"].parent is None
# unless the figure has the shape of that other one, as Genesis 9 has: then it is fitted
minigen.clone(root)
msg = dt.send(minigen._shirt(root, "Old Shirt", "g8_", "/Old/Female"), C)
assert "was fitted to this one" in msg and "heels" not in msg and len(rig.data.bones) == bones, msg
old = bpy.data.objects["Old Shirt Mesh"]
assert old.parent == rig and "Old Shirt" not in bpy.data.objects
assert {g.name for g in old.vertex_groups} <= {*rig.data.bones.keys(), dt.OUT}
wide = [max(v.co.x for v in o.data.vertices) for o in (body, old)]     # 12 cm, and 13.2 made for a body of 14.4
assert abs(wide[1] / wide[0] - (13.2 - 2.4) / 12) < 0.03, wide
before = dt._mesh_positions(old, C)
rig.pose.bones["spine1"].rotation_euler.x += 0.3
C.view_layer.update()
assert dt._moved(before, dt._mesh_positions(old, C)) > 0
rig.pose.bones["spine1"].rotation_euler.x -= 0.3
assert dt._made_for([old, rig])[0] == "OldFemale"
nameless = bpy.data.objects.new("Nameless", None)                  # its file doesn't say it, its folder does
nameless[dt.LOOK] = '[["E:\\\\Lib\\\\People\\\\Genesis 8.1 Male\\\\Clothing\\\\Shirt.duf", null]]'
assert dt._made_for([nameless]) == ("Genesis8Male", set())
bpy.data.objects.remove(nameless)
bpy.data.objects.remove(old)
# a suit that hides the skin under it: rings 10 to 13 of the body are gone while it is worn, and back after
rows = [i for i, f in enumerate(minigen.faces()) if 80 <= f[2] < 104]
seen = len(dt._mesh_positions(body, C))
msg = dt.send(minigen._shirt(root, "Mini Suit", hides=rows), C)
assert "The skin under Mini Suit is hidden" in msg, msg
C.view_layer.update()
assert len(dt._mesh_positions(body, C)) < seen and len(body.data.vertices) == len(minigen.verts())
kinds = [m.type for m in body.modifiers]
assert "SUBSURF" not in kinds or kinds.index("MASK") < kinds.index("SUBSURF"), kinds
was = width(body)
slide("body_Big", 1.0)
assert width(body) > was * 1.1                                  # the sliders still work on the body
slide("body_Big", 0.0)
bpy.data.objects.remove(bpy.data.objects["Mini Suit Mesh"])
assert dt.hide_under(rig, []) == [] and "MASK" not in [m.type for m in body.modifiers]
assert not any(g.name.startswith(dt.UNDER) for g in body.vertex_groups)
C.view_layer.update()
assert len(dt._mesh_positions(body, C)) == seen
# shoes modelled for a bent foot are straightened, and the foot pose beside them bends foot and shoe together
shoe = minigen._shirt(root, "Mini Heels", bent=35)
msg = dt.send(shoe, C)
heels = bpy.data.objects["Mini Heels Mesh"]
flat = [(body.data.vertices[i].co * 1.1 - v.co) for i, v in enumerate(heels.data.vertices)]
assert max(abs(d.x) + abs(d.y) for d in flat) < 0.05, flat                  # around the leg again, 10% wider
assert "Shoes with heels need their foot pose" in msg, msg
bpy.data.objects.remove(heels)
minigen.write_json(root, "/People/AssetLoom Test/Clothing/Mini Heels Foot Pose.duf", {
    "file_version": "0.6.0.0", "asset_info": {"id": "/Foot.duf", "type": "preset_pose"},
    "scene": {"animations": [{"url": "name://@selection/l_foot:?rotation/x/value", "keys": [[0, 35]]}]}})
msg = dt.send(shoe, C)
assert "The feet are in its foot pose, Mini Heels Foot Pose." in msg, msg
rig.pose.bones["l_foot"].matrix_basis.identity()
bpy.data.objects.remove(bpy.data.objects["Mini Heels Mesh"])


def look(ob):
    """The material each surface shows."""
    return {number: mat.name for number, mat in dt._old_look(ob).items()}


C.view_layer.objects.active = rig
was, cloth = look(body), look(shirt)
assert dt.send(P["material"], C).startswith("Materials changed on MiniGen Mesh;")
now = look(body)
assert now[0].startswith("Body") and now[0] != was[0] and now[1] == was[1], (was, now)     # the head keeps its own
assert look(shirt) == cloth
dt.send(P["both"], C)
now = look(body)
assert now[0].startswith("Body") and now[1].startswith("Head"), now

# a style of clothing brings the clothing along, once, and leaves everything else alone
style = minigen.write_json(root, "/People/AssetLoom Test/Clothing/Materials/01.duf", {
    "file_version": "0.6.0.0", "asset_info": {"id": "01", "type": "preset_material"},
    "scene": {"materials": [{"id": "Cloth", "url": "#Cloth", "geometry": "#Shirt-1", "groups": ["Cloth"],
                             "diffuse": {"channel": {"id": "color", "type": "color", "value": [0.9, 0, 0]}}}]}})
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)
skin = look(body)
try:
    dt.send(style, C)
    raise SystemExit("put on the body")
except dt.TransferError as e:
    assert "send the clothing or hair" in str(e), e
assert look(body) == skin


def style_job(**more):
    json.dump({"version": 1, "id": "j2", "action": "import", "options": {"bases": [shirt_path], **more},
               "asset": {"name": "01", "type": "daz", "primary": style}}, open(qj, "w"))
    return run_job(qj)


C.view_layer.objects.active = rig
msg = style_job()
shirts = [o for o in rig.children if o.type == "MESH" and o != body]
assert len(shirts) == 1 and "follows its poses" in msg and "Materials changed on " + shirts[0].name in msg, msg
assert look(body) == skin
first = look(shirts[0])
msg = style_job()
assert [o for o in rig.children if o.type == "MESH" and o != body] == shirts and "follows" not in msg, msg
assert look(body) == skin and look(shirts[0]) != first

# picked in the add-on's own panel: the app is asked, and when it is closed the add-on does what it can
import assetloom_bridge as panel  # noqa: E402
panel.LIB.results = [{"id": "abc", "name": "01", "type": "daz", "primary": style}]
question = os.path.join(home, "queue", "ask", "abc.json")
first = look(shirts[0])
assert bpy.ops.assetloom.apply_asset(asset_id="abc") == {"FINISHED"} and os.path.isfile(question)
panel.unanswered()
assert os.path.isfile(question) and look(shirts[0]) == first             # still waiting
os.remove(question)
panel.unanswered()
assert not panel._asked and look(shirts[0]) == first                     # the app sends it
bpy.ops.assetloom.apply_asset(asset_id="abc")
panel.PATIENCE = 0
panel.unanswered()
assert not os.path.exists(question) and look(shirts[0]) != first and look(body) == skin

# dropped on one of two characters: that one gets the shirt and its look
other = dt.import_figure(P["figure_duf"], C)["rig"]
bpy.data.objects.remove(shirts[0])
C.view_layer.objects.active = rig
drop = os.path.join(tmp, "01.alasset")
json.dump({"version": 1, "options": {"bases": [shirt_path]},
           "asset": {"name": "01", "type": "daz", "primary": style}}, open(drop, "w"))
assert bpy.ops.assetloom.drop_asset("EXEC_DEFAULT", filepath=drop, target=dt.main_mesh(other).name) == {"FINISHED"}
on = {r.name: sum(o.type == "MESH" for o in r.children) for r in (rig, other)}
assert on == {rig.name: 1, other.name: 2}, on

# an outfit for the second of two characters, with a chair that has bones of its own in between
C.view_layer.objects.active = dt.main_mesh(other)
panel.apply_asset({"type": "daz", "subtype": "Wardrobe", "primary": shirt_path}, C)
panel.apply_asset({"type": "daz", "subtype": "Prop", "primary": P["figure_duf"]}, C)
chair = C.object
assert chair not in (rig, other) and dt.find_rig(C) == other and dt.find_rig(C, thing=True) == chair, chair
panel.apply_asset({"type": "daz", "subtype": "Accessory", "primary": shirt_path}, C)
on = {r.name: sum(o.type == "MESH" for o in r.children) for r in (rig, other, chair)}
assert on == {rig.name: 1, other.name: 4, chair.name: 1}, on

# a note between the items, a ring for a finger, and poses for things the character doesn't have
note = os.path.join(tmp, "note.duf")
def says(doc, **how):
    json.dump(doc, open(note, "w"))
    try:
        return dt.send(note, C, **how)
    except dt.TransferError as e:
        return str(e)
assert "holds nothing to load" in says({"asset_info": {"type": "wearable"}, "scene": {}})
assert "holds nothing to load" in says({"asset_info": {"type": "preset_material"}, "scene": {"materials": []}})
turn = [[0, 30]]
lost = says({"asset_info": {"type": "preset_pose"}, "scene": {"animations": [
    {"url": "name://@selection/GasLift%20Dn:?rotation/x/value", "keys": turn}]}})
assert "GasLift Dn" in lost, lost
lost = says({"asset_info": {"type": "preset_pose"}, "scene": {"animations": [
    {"url": "name://@selection#facs_ctrl_Nowhere:?value/value", "keys": [[0, 1]]}]}})
assert "facs_ctrl_Nowhere" in lost, lost
json.dump({"scene": {"nodes": [{"parent": "name://@selection/r_pinky2:"}, {"parent": "#a"}]}}, open(note, "w"))
assert dt._named_bones(note) == ["r_pinky2"]
for one, other_name in (("lShldrBend", "l_upperarm"), ("neckLower", "neck1"), ("lForeArm", "l_forearm"), ("rHand", "r_hand"), ("rToe", "r_toes")):
    assert dt._joint(one) == dt._joint(other_name), one
assert [dt._said_figure(t) for t in ("Zombie/Bat Wearable G8F.duf", "Genesis 3 Female/Hand R.duf", "Genesis 8 Male/x G9M.duf", "Bat 8.1.duf")] == [
    "genesis8female", "genesis3female", "genesis9", ""]

C.view_layer.objects.active = None
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
msg = style_job()                                                        # nobody in the scene to wear it
assert msg.startswith("Imported Mini Shirt") and "Materials changed on Mini Shirt" in msg, msg

# a style that changes one value keeps the rest of the look, and so does a shader that names no surface
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
CH = "extra/studio_material_channels/channels/"


def preset(name, kind, scene, **more):
    return minigen.write_json(root, "/People/AssetLoom Test/Looks/%s.duf" % name, {
        "file_version": "0.6.0.0", "asset_info": {"id": name, "type": kind}, "scene": scene, **more})


def changes(surface, **channels):
    return [{"url": "name://@selection#materials%s:?%s" % (surface and "/" + surface, CH + k.replace("_", "%20") + "/value"),
             "keys": [[0, v]]} for k, v in channels.items()]


def nodes_of(ob, surface):
    mat = dt._old_look(ob)[dt._surfaces(ob)[surface]]
    return mat, {n.image.name.split(".")[0] for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image}


def rough(ob, surface):
    return [round(i.default_value, 2) for n in nodes_of(ob, surface)[0].node_tree.nodes for i in n.inputs
            if i.name == "Roughness"]


rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)
glossy = preset("Glossy", "preset_material", {"animations": changes("Body", Glossy_Roughness=0.77)})
dt.send(P["material"], C)
assert nodes_of(body, "body")[1] == {"skin_red"}
head = nodes_of(body, "head")[0]
dt.send(glossy, C)
assert nodes_of(body, "body")[1] == {"skin_red"} and 0.77 in rough(body, "body"), (nodes_of(body, "body"), rough(body, "body"))
assert nodes_of(body, "head")[0] == head
# make-up saved on a placeholder skin goes on the skin she has, a second one on top of that
def makeup(name, *pictures):
    for n, p in enumerate(pictures):
        minigen.png(os.path.join(root, "Runtime", "Textures", "AssetLoom Test", p + ".png"), (90 * n, 40, 200))
    return preset(name, "preset_layered_image", {"animations": [
        {"url": "name://@selection#materials/Body:?diffuse/image", "keys": [[0, "#pic%201"]]}]}, image_library=[
            {"id": "pic 1", "name": "pic 1", "map_size": [4, 4], "map_gamma": 0, "map": [
                {"url": "/Runtime/Textures/AssetLoom%20Test/" + p + ".png", "label": p, "active": True, "color": [0, 0, 0],
                 "transparency": 1, "invert": False, "rotation": 0, "xmirror": False, "ymirror": False, "xscale": 1,
                 "yscale": 1, "xoffset": 0, "yoffset": 0, "operation": "blend_source_over"} for p in pictures]}])


def pictures_of(ob, surface):
    trees, out = [nodes_of(ob, surface)[0].node_tree], set()
    while trees:
        for n in trees.pop().nodes:
            if n.type == "GROUP" and n.node_tree:
                trees.append(n.node_tree)
            elif n.type == "TEX_IMAGE" and n.image:
                out.add(n.image.name.split(".")[0])
    return out


skin = preset("Skin", "preset_material", {"materials": [{"id": "Body", "url": "#Body", "groups": ["Body"], "diffuse": {
    "channel": {"id": "diffuse", "type": "color", "value": [1, 1, 1],
                "image_file": "/Runtime/Textures/AssetLoom%20Test/skin_red.png"}}}]})
dt.send(skin, C)
dt.send(makeup("Blush", "placeholder", "blush"), C)
assert pictures_of(body, "body") == {"skin_red", "blush"}, pictures_of(body, "body")
dt.send(makeup("Scar", "placeholder", "scar"), C)
assert pictures_of(body, "body") == {"skin_red", "blush", "scar"}, pictures_of(body, "body")
dt.send(P["material"], C)
dt.send(glossy, C)
assert pictures_of(body, "body") == {"skin_red"}
softer = preset("Softer", "preset_material", {"animations": changes("Body", Glossy_Layered_Weight=0.5)})
dt.send(softer, C)
assert nodes_of(body, "body")[1] == {"skin_red"} and 0.77 in rough(body, "body")       # both changes
del body[dt.LOOK]                                                       # imported without AssetLoom
try:
    dt.send(glossy, C)
    raise SystemExit("the skin's pictures were thrown away")
except dt.TransferError as e:
    assert "only changes a part" in str(e), e
assert nodes_of(body, "body")[1] == {"skin_red"}
# a wardrobe's color: it goes on the piece that is in the scene, over the look that piece has in the library
second = minigen._shirt(root, "Second Shirt")
doc = json.load(open(second, encoding="utf-8"))
doc["scene"]["materials"][0]["diffuse"] = {"channel": {"id": "diffuse", "type": "color", "value": [1, 1, 1],
                                                       "image_file": "/Runtime/Textures/AssetLoom%20Test/skin_red.png"}}
json.dump(doc, open(second, "w"))
dt.send(second, C)
piece = [o for o in rig.children if o.type == "MESH" and o != body][0]
del piece[dt.LOOK]
matte = preset("Matte", "preset_material", {"animations": changes("Cloth", Glossy_Roughness=0.91)})
dt.send(matte, C, bases=[shirt_path], others=[second])
assert [o for o in rig.children if o.type == "MESH" and o != body] == [piece]
assert nodes_of(piece, "cloth")[1] == {"skin_red"} and 0.91 in rough(piece, "cloth"), rough(piece, "cloth")
# saved from a person with this piece joined on: "Second Shirt_Cloth" is the surface "Cloth" of that piece only
blue = preset("Blue", "preset_material", {"materials": [{"id": "x", "url": "#Second%20Shirt_Cloth", "groups": ["Second Shirt_Cloth"], "diffuse": {
    "channel": {"id": "diffuse", "type": "color", "value": [0, 0, 1]}}}], "animations": [
        {**a, "url": a["url"].replace("Cloth", "Second%20Shirt_Cloth")} for a in changes("Cloth", Glossy_Roughness=0.33)]})
skin = nodes_of(body, "body")
C.view_layer.objects.active = rig
print(dt.send(blue, C))
assert 0.33 in rough(piece, "cloth") and nodes_of(piece, "cloth")[1] == set() and nodes_of(body, "body") == skin, rough(piece, "cloth")
dull = preset("Dull", "preset_material", {"animations": [
    {**a, "url": a["url"].replace("Cloth", "Second%20Shirt_Cloth")} for a in changes("Cloth", Glossy_Layered_Weight=0.5)]})
dt.send(dull, C, bases=[second])
assert 0.33 in rough(piece, "cloth") and [o for o in rig.children if o.type == "MESH" and o != body] == [piece]
bpy.data.objects.remove(piece)

tex = "/Runtime/Textures/AssetLoom%20Test/skin_red.png"
wool = preset("Wool", "preset_shader", {"materials": [{"url": "#mat%200"}], "animations": changes("", Glossy_Roughness=0.66)},
              material_library=[{"id": "mat 0", "type": "studio/material/uber_iray", "diffuse": {"channel": {
                  "id": "diffuse", "type": "color", "value": [1, 1, 1], "image_file": tex}}}])
assert dt.duf_kind(wool) == "shader"
dt.send(shirt_path, C)
shirt = [o for o in rig.children if o.type == "MESH" and o != body][0]
C.view_layer.objects.active = body
for ob in (rig, body):
    C.view_layer.objects.active = ob
    try:
        dt.send(wool, C)
        raise SystemExit("the shader covers the body")
    except dt.TransferError as e:
        print(e)
C.view_layer.objects.active = shirt
msg = dt.send(wool, C)
assert nodes_of(shirt, "cloth")[1] == {"skin_red"} and 0.66 in rough(shirt, "cloth"), (msg, nodes_of(shirt, "cloth"))
less = preset("Less", "preset_shader", {"animations": changes("", Glossy_Roughness=0.33)})
dt.send(less, C)
assert nodes_of(shirt, "cloth")[1] == {"skin_red"} and 0.33 in rough(shirt, "cloth"), rough(shirt, "cloth")
was = look(body)
dt.send(wool, C, on=body, slot=[m.name for m in body.data.materials].index(nodes_of(body, "head")[0].name))
now = look(body)
assert nodes_of(body, "head")[1] == {"skin_red"} and now[0] == was[0] and now[1] != was[1], (was, now)
bpy.ops.mesh.primitive_cube_add()
cube = C.object
assert dt.send(wool, C) == "Wool is on Cube." and len(cube.data.materials) == 1, cube.data.materials
assert any(n.type == "TEX_IMAGE" for n in cube.data.materials[0].node_tree.nodes)

# an expression or shape turns dials the character doesn't have yet: they come along, with what those turn
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)


def dialled(name, kind, **values):
    return preset(name, kind, {"animations": [
        {"url": "name://@selection#%s:?value/value" % k, "keys": [[0, v]]} for k, v in values.items()]})


plain = width(body)
msg = dt.send(dialled("Surprise", "preset_pose", head_Wide=0.5, not_there=1, body_Big=0), C, [root])
assert rig["head_Wide"] == 0.5 and "1 morph it needs came along" in msg and "body_Big" not in rig.keys(), msg
msg = dt.send(dialled("Surprise", "preset_pose", head_Wide=1), C, [root])
assert rig["head_Wide"] == 1 and "came along" not in msg, msg
doc = json.load(open(P["body_morph"], encoding="utf-8"))
mod = doc["modifier_library"][0]
del mod["morph"]
mod.update(id="ctrl_Big", name="ctrl_Big", formulas=[{
    "output": "MiniGen:" + doc["asset_info"]["id"] + "#body_Big?value",
    "operations": [{"op": "push", "url": "MiniGen:#ctrl_Big?value"}, {"op": "push", "val": 2}, {"op": "mult"}]}])
mod["channel"].update(name="ctrl_Big", label="Control")
url = os.path.dirname(doc["asset_info"]["id"]) + "/ctrl_Big.dsf"
doc["asset_info"]["id"], doc["scene"]["modifiers"][0] = url, {"id": "ctrl_Big-1", "url": url + "#ctrl_Big"}
json.dump(doc, open(os.path.join(os.path.dirname(P["body_morph"]), "ctrl_Big.dsf"), "w"))
dt._found.clear()
msg = dt.send(dialled("Bigger", "preset_shape", ctrl_Big=0.5), C, [root])
assert "2 morphs it needs came along" in msg and width(body) > plain * 1.2, (msg, width(body), plain)
dt.send(shirt_path, C)
shirt = [o for o in rig.children if o.type == "MESH" and o != body][0]
doc = json.load(open(P["body_morph"], encoding="utf-8"))
mod = doc["modifier_library"][0]
mod.update(id="Longer", name="Longer", parent="/data/AssetLoom%20Test/Mini%20Shirt/Mini%20Shirt.dsf#Mini%20Shirt")
mod["channel"].update(name="Longer", label="Longer")
n = len(shirt.data.vertices)
mod["morph"] = {"vertex_count": n, "deltas": {"count": n, "values": [[i, 0, -9, 0] for i in range(n)]}}
url = "/data/AssetLoom%20Test/Mini%20Shirt/Morphs/Test/Longer.dsf"
doc["asset_info"]["id"], doc["scene"]["modifiers"][0] = url, {"id": "Longer-1", "url": url + "#Longer"}
minigen.write_json(root, "/data/AssetLoom Test/Mini Shirt/Morphs/Test/Longer.dsf", doc)
C.view_layer.objects.active = rig
was, stays = dt._mesh_positions(shirt, C), dt._mesh_positions(body, C)
msg = dt.send(dialled("Longer shirt", "preset_shape", Longer=1), C, [root], bases=[shirt_path])
assert "came along" in msg and dt._moved(was, dt._mesh_positions(shirt, C)) == n, msg
assert dt._moved(stays, dt._mesh_positions(body, C)) == 0

# a character that is only a shape for the Genesis figure: in an empty scene the figure comes along, once
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
for big in (0.3, 0.5):
    msg = dt.send(dialled("Ivie Apply %s" % big, "preset_shape", ctrl_Big=big), C, [root], bases=[P["figure_duf"]], person=True)
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    assert len(rigs) == 1 and width(dt.main_mesh(rigs[0])) > plain * (1 + big / 3), (msg, rigs)

# the same by dropping it: her body, head and skin are three files of one drop, in an empty scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
drops, on_her = [], {"bases": [P["figure_duf"]], "base_person": True}
for name, path in (("Body", dialled("Ivie Body", "preset_shape", ctrl_Big=0.5)),
                   ("Head", dialled("Ivie Head", "preset_shape", head_Wide=1)), ("Skin", P["material"])):
    drops.append({"name": name + ".alasset"})
    json.dump({"version": 1, "options": on_her, "asset": {"name": name, "type": "daz", "primary": path}},
              open(os.path.join(tmp, name + ".alasset"), "w"))
assert bpy.ops.assetloom.drop_asset("EXEC_DEFAULT", directory=tmp, files=drops) == {"FINISHED"}
rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
assert len(rigs) == 1 and rigs[0]["head_Wide"] == 1 and rigs[0]["ctrl_Big"] == 0.5, rigs
assert nodes_of(dt.main_mesh(rigs[0]), "body")[1] == {"skin_red"}

# a character whose body shape was made in DAZ Studio and has no slider in Blender
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)
msg = dt.send(shirt_path, C)
shirt = [o for o in rig.children if o != body][0]
plain = width(shirt)
assert "fitted" not in msg and "compared" not in msg, msg
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)
for v in body.data.vertices:
    v.co.x *= 1.5
msg = dt.send(shirt_path, C)
shirt = [o for o in rig.children if o != body][0]
assert "fitted to the character's own body shape" in msg, msg
assert width(shirt) > width(body) and width(shirt) > plain * 1.4, (width(shirt), width(body), plain)
shirt.data.vertices.add(500)                      # dense hair or clothing is not taken for the body
assert len(shirt.data.vertices) > len(body.data.vertices) and dt.main_mesh(rig) == body

# face sliders and joint corrections: DAZ's own morph folders of the figure's generation
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
body = dt.main_mesh(rig)
from import_daz import finger  # noqa: E402
finger.FingerPrints[finger.getFingerPrint(body)] = "Genesis8-female"     # the test figure plays Genesis 8
import assetloom_bridge as bridge  # noqa: E402
bridge.LIB.daz_roots = lambda: [root]
C.view_layer.objects.active = body
assert bridge.ASSETLOOM_PT_character.poll(C)
try:
    bpy.ops.assetloom.daz_sliders(what="FACE")                           # no such files in the library
except RuntimeError as e:
    print("without files:", e)
vault = os.path.join(os.path.dirname(root), "SmartMorphLoader_Disabled", "Genesis8", "Library_001")
for top, folder, name in ((vault, "Base Pose Head", "eCTRLvAA"), (root, "Expressions", "eCTRLSmile"),
                          (vault, "Base Correctives", "pJCMHeadBend")):        # some are parked
    base = os.path.join(top, "data", "DAZ 3D", "Genesis 8", "Female", "Morphs", "DAZ 3D")
    os.makedirs(os.path.join(base, folder), exist_ok=True)
    text = open(P["morph"], encoding="utf-8").read().replace("head_Wide", name)
    open(os.path.join(base, folder, name + ".dsf"), "w", encoding="utf-8").write(text)
was = dt._morphs_on(rig)
assert bpy.ops.assetloom.daz_sliders(what="FACE") == {"FINISHED"}
got = set.union(*dt._morphs_on(rig)) - set.union(*was)
assert any("vAA" in k for k in got) and any("Smile" in k for k in got) and not any("HeadBend" in k for k in got), got
assert C.view_layer.objects.active == body                               # the selection is as it was
assert bpy.ops.assetloom.daz_sliders(what="JOINTS") == {"FINISHED"}
assert any("HeadBend" in k for k in set.union(*dt._morphs_on(rig)))
assert not any("Disabled" in d for d in dt.diffeo().get_global_setting("contentDirs"))
smile = [k for k in rig.keys() if "Smile" in k][0]
plain = width(body)
slide(smile, 1.0)
assert width(body) > plain, "the slider moves nothing"

# a character sent from AssetLoom gets its joint corrections by itself, unless that is switched off
def fresh(**kw):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    msg = bridge.apply_asset({"type": "daz", "primary": P["figure_duf"]}, C, **kw)
    return msg, any("HeadBend" in k for k in set.union(*dt._morphs_on(dt.find_rig(C))))


msg, joints = fresh()
assert joints and "with joint corrections" in msg, msg
bridge.prefs().joints = False
msg, joints = fresh()
assert not joints and "joint" not in msg, msg
bridge.prefs().joints = True
finger.FingerPrints.pop(finger.getFingerPrint(dt.main_mesh(dt.find_rig(C))))
msg, joints = fresh()                             # a figure Diffeomorphic has no morph list for still arrives
assert msg.startswith("Imported") and not joints, msg

# a bought character: one dial that turns a parked head shape and the size, and a part that a script adds
def daz(rel, **doc):
    p = os.path.join(*rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(doc, open(p, "w", encoding="utf-8"))
    return p


head_url, full_url = "/data/AssetLoom Test/MiniGen/Morphs/M/HeadOf.dsf", "/data/AssetLoom Test/MiniGen/Morphs/M/Full.dsf"
full = json.load(open(P["morph"], encoding="utf-8"))
m = full["modifier_library"][0]
m.update(id="Full-0xab", name="Full")
del m["morph"]
ops = [{"op": "push", "url": "MiniGen:#Full-0xab?value"}, {"op": "push", "val": -0.2}, {"op": "mult"}]
m["formulas"] = [{"output": "MiniGen:%s#head_Wide?value" % minigen.enc(head_url), "operations": ops[:1]},
                 {"output": "MiniGen:%s#MiniGen?scale/general" % minigen.enc(minigen.ROOT_URL), "operations": ops}]
daz((root, *full_url.split("/")[1:]), **full)
daz((vault, *head_url.split("/")[1:]), **json.load(open(P["morph"], encoding="utf-8")))
doc = json.load(open(P["figure_duf"], encoding="utf-8"))
doc["scene"]["modifiers"].append({"id": "Full", "url": minigen.enc(full_url) + "#Full-0xab", "parent": "#MiniGen",
                                  "channel": {"id": "value", "type": "float", "current_value": 1}})
doc["scene"]["extra"] = [{"type": "scene_post_load_script", "settings": {"PostLoadAddons": {"type": "settings", "value": {
    "Follower/Shirt": {"type": "settings", "value": {"AssetFile": os.path.relpath(shirt_path, root).replace(os.sep, "/")}},
    "Follower/Eyes": {"type": "settings", "value": {"AssetFile": "data/nowhere/Eyes.duf"}}}}}}]
maddie = daz((root, "People", "Mini Maddie.duf"), **doc)


def look_of(path):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    msg = bridge.apply_asset({"type": "daz", "primary": path}, C)
    r = dt.find_rig(C)
    b = dt.main_mesh(r)
    return msg, r, b, max(v.co.x for v in b.data.vertices if v.co.z > 1.5)


_m, _r, _b, plain_head = look_of(P["figure_duf"])
msg, rig, body, her_head = look_of(maddie)
assert abs(her_head / plain_head - 1.3) < 0.01, (plain_head, her_head)
assert all(abs(x - 0.8) < 1e-4 for x in rig.scale), tuple(rig.scale)
assert "without eyes" in msg and len([o for o in rig.children if o.type == "MESH"]) == 2, msg

# a leg pose for Genesis 8 on a Genesis 9 character (the test figure has some of its bones)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
rig = dt.import_figure(P["figure_duf"], C)["rig"]
leg = minigen.write_json(root, "/People/AssetLoom Test/Leg G8F.duf", {
    "file_version": "0.6.0.0", "asset_info": {"id": "/Leg.duf", "type": "preset_pose"},
    "scene": {"animations": [{"url": "name://@selection/%s:?rotation/%s/value" % (b, a), "keys": [[0, v]]}
                             for b, turn in (("lThighBend", (-40, 0, 0)), ("lThighTwist", (0, 0, 0)))
                             for a, v in zip("xyz", turn)]}})
assert dt.pose_conversion(leg, rig) == {}         # not a Genesis figure: left alone
dt._daz_props(rig).DazMesh, dt._daz_props(rig).DazRig = "Genesis9", "genesis9"
posed = dt._apply_pose({"path": leg, "kind": "pose"}, C, rig, None)
assert posed["ok"] and "l_thigh" in posed["detail"]["bones"], posed
assert "made for Genesis 8 Female" in posed["message"], posed

# a whole animation at its own speed, and the scene is as long as it
long = minigen.write_json(root, "/People/AssetLoom Test/Walk.duf", {
    "file_version": "0.6.0.0", "asset_info": {"id": "/Walk.duf", "type": "preset_pose"},
    "scene": {"animations": [{"url": "name://@selection/l_thigh:?rotation/x/value", "keys": [[i / 30, i % 40] for i in range(361)]}]}})
C.scene.render.fps, C.scene.frame_end = 24, 100
walked = dt.apply_mod({"path": long, "kind": dt.duf_kind(long)}, C, rig=rig)
assert "frames 1-289" in walked["message"] and (C.scene.frame_start, C.scene.frame_end) == (1, 289), walked
bpy.ops.object.empty_add()                       # something else that moves: the scene does not get shorter
C.object.keyframe_insert("location", frame=1)
C.scene.frame_end = 400
dt.apply_mod({"path": long, "kind": "animation"}, C, rig=rig)
assert C.scene.frame_end == 400

# a camera is looked through at once; one that comes with a set doesn't take over
def camera(name, kind):
    n = {"id": name, "name": name, "type": "camera", "label": name, "rotation_order": "XYZ",
         "center_point": minigen._ch((0, 0, 0)), "end_point": minigen._ch((0, 0, 0)), "orientation": minigen._ch((0, 0, 0)),
         "rotation": minigen._ch((0, 0, 0)), "translation": minigen._ch((0, 0, 0)), "scale": minigen._ch((1, 1, 1)),
         "perspective": {"znear": 5, "zfar": 4000, "yfov": 0.5, "focal_length": 65, "depth_of_field": False,
                         "focal_distance": 700, "fstop": 22}}
    return preset(name, kind, {"nodes": [{"id": name + "-1", "url": "#" + name, "name": name, "label": name,
                                          "translation": minigen._ch((0, 150, 400))}]}, node_library=[n])


C.scene.camera = None
assert "Close is the scene's camera now" in dt.send(camera("Close", "preset_camera"), C) and C.scene.camera.name == "Close"
assert "camera now" not in dt.send(camera("Set", "scene_subset"), C) and C.scene.camera.name == "Close"
dt.send(camera("Wide", "preset_camera"), C)
assert C.scene.camera.name == "Wide"

# HDRI lighting saved as render settings
minigen.png(os.path.join(root, "Runtime", "Textures", "AssetLoom Test", "sky.png"), (90, 120, 200))


def render_settings(name, mode, picture):
    channels = {"Environment Mode": mode, "Environment Intensity": 1.5, "Environment Tint": [1, 0.9, 0.8],
                "Dome Rotation": 40, "Dome Orientation X": 10, "Draw Dome": True}
    return preset(name, "preset_render_settings", {"extra": [{"type": "studio_render_settings", "channels": [
        *({"channel": {"id": k, "current_value": v}} for k, v in channels.items()),
        {"channel": {"id": "Environment Map", "current_value": 2, "image_file": picture}}]}]})


SKY = "/Runtime/Textures/AssetLoom%20Test/"
assert "lights the scene" in dt.send(render_settings("Evening", 0, SKY + "sky.png"), C)
nodes = {n.type: n for n in C.scene.world.node_tree.nodes}
assert nodes["TEX_ENVIRONMENT"].image.name.startswith("sky") and nodes["BACKGROUND"].inputs["Strength"].default_value == 3
ours = nodes["MAPPING"].inputs["Rotation"].default_value.to_matrix()
from math import radians  # noqa: E402
from mathutils import Euler  # noqa: E402
theirs = Euler((0, 0, -radians(40))).to_matrix() @ Euler((radians(10), 0, 0)).to_matrix()      # as in its render.py
assert all(abs(a - b) < 1e-4 for r, q in zip(ours, theirs) for a, b in zip(r, q)), (ours, theirs)
assert nodes["MAPPING"].vector_type == "TEXTURE" and not C.scene.render.film_transparent
try:
    dt.send(render_settings("Gone", 0, SKY + "gone.exr"), C)
    raise SystemExit("no light, no word")
except dt.TransferError as e:
    assert "gone.exr" in str(e), e
studio = os.path.join(root, "Programs")             # DAZ Studio's default HDRI comes with the program
for v in ("DAZStudio4", "DAZStudio6"):
    os.makedirs(os.path.join(studio, "DAZ 3D", v, "resources"))
    minigen.png(os.path.join(studio, "DAZ 3D", v, "resources", "ruins.png"), (90, 120, 200))
os.environ["ProgramFiles"] = studio
assert "lights the scene" in dt.send(render_settings("Ruins", 0, "/resources/ruins.png"), C)
nodes = {n.type: n for n in C.scene.world.node_tree.nodes}
assert "DAZStudio6" in bpy.path.abspath(nodes["TEX_ENVIRONMENT"].image.filepath)
assert "sun and sky" in dt.send(render_settings("Sun", 2, SKY + "sky.png"), C)
nodes = {n.type: n for n in C.scene.world.node_tree.nodes}
assert "TEX_ENVIRONMENT" not in nodes and 0.5 < nodes["TEX_SKY"].sun_elevation < 0.9, nodes["TEX_SKY"].sun_elevation
assert nodes["BACKGROUND"].inputs["Color"].is_linked and nodes["BACKGROUND"].inputs["Strength"].default_value > 0
# from the Design and Tailor tabs: the character comes along when nobody is in the scene, and only then
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob)
msg = dt.send(shirt_path, C, wearer=P["figure_duf"])
assert "Imported" in msg and "follows its poses" in msg, msg
people = [o for o in bpy.data.objects if o.type == "ARMATURE"]
assert len(people) == 1 and bpy.data.objects["Mini Shirt Mesh"].parent == people[0]
assert "Imported" not in dt.send(shirt_path, C, wearer=P["figure_duf"])
assert len([o for o in bpy.data.objects if o.type == "ARMATURE"]) == 1
# a part that isn't there is no failure
gone = "Some assets were not found. Check that all DAZ root paths have been set up correctly.        \n  /data/a b/gone.dsf#x\n"
assert dt.REMARK.match(gone) and dt._not_there(gone) == ". One of its files is not in your DAZ libraries: gone.dsf"
many = gone + "".join("  /data/%d.dsf\n" % i for i in range(9)) + "  ... and 5 more\nTriax approximation used for the following meshes:\n  X\n"
assert dt._not_there(many) == ". 15 of its files are not in your DAZ libraries: gone.dsf, 0.dsf, 1.dsf and 12 more", dt._not_there(many)
assert dt._not_there("Triax approximation used for the following meshes:\n  X\n") == "" and not dt.REMARK.match("KeyError: 1")
# a scene that DAZ Studio's sun and sky light is not dark
doc = json.load(open(second, encoding="utf-8"))
def channel(name, value):
    return {"channel": {"id": name, "type": "float", "name": name, "value": value, "current_value": value}}
doc["node_library"] = doc.get("node_library", []) + [{"id": "Environment Options", "name": "Environment Options", "type": "node", "label": "Environment Options",
    "extra": [{"type": "studio/node/environment"}, {"type": "studio_node_channels", "channels": [
        channel("Environment Mode", 2), channel("Draw Dome", False), channel("SS Time", 43200)]}]}]
doc["scene"]["nodes"].append({"id": "Environment Options-1", "url": "#Environment%20Options", "name": "Environment Options", "label": "Environment Options"})
lit = os.path.join(os.path.dirname(second), "Lit Scene.duf")
json.dump(doc, open(lit, "w"))
C.scene.world = None
msg = dt._import_complete(lit, C, [root], False)
assert "sun and sky" in msg, msg
assert any(n.type == "TEX_SKY" for n in C.scene.world.node_tree.nodes)
mine = C.scene.world = bpy.data.worlds.new("Mine")
doc["node_library"][-1]["extra"][1]["channels"][0] = channel("Environment Mode", 3)
json.dump(doc, open(lit, "w"))
dt._import_complete(lit, C, [root], False)
assert C.scene.world == mine
# clothes over clothes: shorts and a swimsuit that weave through each other. The shorts end up on top, both outside of the skin
import math
rig = people[0]
body = dt.main_mesh(rig)
if body.data.polygons[0].normal.dot(body.data.polygons[0].center) < 0:
    body.data.flip_normals()                    # the mini figure is inside out
unit = body.dimensions.z / 1700
low, high = 0.3 * body.dimensions.z, 0.5 * body.dimensions.z
wide = max(math.hypot(v.co.x, v.co.y) for v in body.data.vertices if low < v.co.z < high)
def tube(name, out):
    points, faces, n = [], [], 48
    for r in range(12):
        for k in range(n):
            t = 2 * math.pi * k / n
            d = wide + out(k, r) * unit
            points.append((d * math.cos(t), d * math.sin(t), low + (high - low) * r / 11))
    for r in range(11):
        faces += [(r * n + k, r * n + (k + 1) % n, (r + 1) * n + (k + 1) % n, (r + 1) * n + k) for k in range(n)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(points, [], faces)
    ob = bpy.data.objects.new(name, me)
    C.collection.objects.link(ob)
    ob.parent = rig
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob
swim, shorts = tube("Test Swimsuit", lambda k, r: 6 + 3 * math.sin(k / 4)), tube("Test Shorts", lambda k, r: 6)
one, two = [b.name for b in rig.data.bones][:2]
for ob, name in (swim, one), (shorts, two):
    ob.vertex_groups.new(name=name).add(range(len(ob.data.vertices)), 1.0, "REPLACE")
C.view_layer.update()
changed = dt._layers(rig, [swim])
assert changed == ["Test Swimsuit"], changed           # room enough for it to go in, so the shorts stay as they are
far = [[math.hypot(v.co.x, v.co.y) for v in o.data.vertices] for o in (swim, shorts)]
assert all(b - a > 0.3 * unit for a, b in zip(*far)), min((b - a) / unit for a, b in zip(*far))
assert min(far[0]) > wide - unit
assert dt._layers(rig, [swim]) == []                     # and once is enough
held = {swim.vertex_groups[g.group].name for v in swim.data.vertices for g in v.groups if g.weight > 0.01}
assert held == {two}, held                                  # under the shorts it bends as they do
# presets that show or hide parts: faces of the skin, all of an item, an object of its own, and a boot's list of faces
from assetloom_bridge import dazparts
def switches(name, *changes):
    at = os.path.join(tmp, name + ".duf")
    json.dump({"asset_info": {"type": "preset_properties"}, "scene": {"animations": [
        {"url": "name://@selection" + u, "keys": [[0, v]]} for u, v in changes]}}, open(at, "w"))
    return at
node = "%s:?extra/studio_node_channels/channels/Visible/value"
body = dt.main_mesh(rig)
bpy.context.view_layer.objects.active = body
faces = lambda ob: len(ob.evaluated_get(C.evaluated_depsgraph_get()).data.polygons)
full = faces(body)
off, on = switches("Hide", (node % "/body", False)), switches("Show", (node % "/body", True))
assert dt.duf_kind(off) == "parts"
assert dt.send(off, C) == "Hidden: body." and faces(body) < full
assert dt.send(off, C).startswith("Nothing to change")
assert dt.send(on, C) == "Shown: body." and faces(body) == full
box = bpy.data.objects.new("Lid.001", bpy.data.meshes.new("Lid"))
C.collection.objects.link(box)
got = dt._show_parts([("Lid", "Visible", False)], [], [box])
assert got == ({"Lid"}, {"Lid"}) and box.hide_render and box.hide_viewport
for wrong in switches("Nobody has it", (node % "/Window", False)), switches("Smoothing 5", ("#S:?extra/x/value", 5)):
    try:
        dt.send(wrong, C)
        raise SystemExit("it should say why not")
    except dt.TransferError as e:
        assert "isn't in the Blender scene" in str(e) or "DAZ Studio uses itself" in str(e), e
home = os.path.join(tmp, "boot")
for heel, left_out in ("Heel0", [0, 1, 2]), ("Zip Per", [2, 3]):       # face 2 is in both lists
    os.makedirs(os.path.join(home, "Morphs", "Me"), exist_ok=True)
    json.dump({"modifier_library": [{"extra": [{"self_cull_target_poly_count": len(body.data.polygons),
                                              "graft": {"self_cull_polys": {"values": left_out}}}]}]},
              open(os.path.join(home, "Morphs", "Me", heel + ".dsf"), "w"))
heels = lambda a, b: dazparts.put_on(dt.diffeo(), body, [("Heel0", "Enable", a), ("Zip Per", "Enable", b)], home, dt._read_duf)
heels(True, True)
both = faces(body)
heels(True, False)
one = faces(body)
heels(False, False)
assert both < one < full == faces(body), (both, one, full)
# a preset with nothing but dForce settings says so; one with a color too is a material
u = "name://@selection#%s:?%s/value"
force = {"url": u % ("Skirt", "extra/studio_modifier_channels/channels/Friction"), "keys": [[0, 1]]}
color = {"url": u % ("materials/Skirt", "diffuse"), "keys": [[0, [1, 0, 0]]]}
sim = os.path.join(home, "Stiff.duf")
json.dump({"asset_info": {"type": "preset_material"}, "scene": {"animations": [force]}}, open(sim, "w"))
said = dt._apply_material({"path": sim}, C, None, body, [body])
assert not said["ok"] and said["message"].startswith("Stiff only holds settings for DAZ Studio's simulation"), said
assert not dt._simulation_only({"scene": {"animations": [force, color]}}) and not dt._simulation_only({})

# a big file that an operation asks for several times is read once, and again for the next operation
JL = sys.modules[dt.diffeo().__name__ + ".load_json"].JL
loads, was = [], type(JL).load
type(JL).load = lambda self, f, *a, **k: loads.append(f) or was(self, f, *a, **k)
big, small = os.path.join(home, "big.duf"), os.path.join(home, "small.duf")
for f, n in (big, 1100000), (small, 10):
    json.dump({"asset_info": {"id": "x" * n}}, open(f, "w"))
with dt._read_once(dt.diffeo()):
    with dt._read_once(dt.diffeo()):                 # an operation inside another
        assert JL.load(big) is JL.load(big) and JL.load(small) == JL.load(small)
    assert JL.load(big) and loads.count(big) == 1 and loads.count(small) == 2, loads
    json.dump({"asset_info": {"id": "y" * 1200000}}, open(big, "w"))
    assert JL.load(big)["asset_info"]["id"][0] == "y"       # changed in the meantime
JL.load(big), JL.load(big)
assert loads.count(big) == 4 and "load" not in vars(JL), loads
type(JL).load = was
print("REAL DIFFEOMORPHIC PASSED", res["diffeo"])
