"""lighten.py in a real Blender: small textures, back to the originals, subdivision, heavy meshes."""
import hashlib
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hosts", "blender"))
tmp = tempfile.mkdtemp()
os.environ["ASSETLOOM_HOME"] = os.path.join(tmp, "home")
import assetloom_bridge as bridge  # noqa: E402
from assetloom_bridge import lighten as li  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
bridge.register()


def picture(name, w, h, fmt):
    i = bpy.data.images.new("tmp", w, h)
    i.pixels.foreach_set([0.25, 0.5, 0.75, 1.0] * (w * h))
    i.filepath_raw, i.file_format = os.path.join(tmp, name), fmt
    i.save()
    bpy.data.images.remove(i)
    return os.path.join(tmp, name)


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


big, wide, tiny = picture("big.jpg", 512, 512, "JPEG"), picture("wide.png", 600, 300, "PNG"), picture("tiny.png", 32, 32, "PNG")
assert li.image_size(big) == (512, 512) and li.image_size(wide) == (600, 300)
before = {p: md5(p) for p in (big, wide, tiny)}
mat = bpy.data.materials.new("M")
mat.use_nodes = True
img = {}
for p in before:
    n = mat.node_tree.nodes.new("ShaderNodeTexImage")
    n.image = img[p] = bpy.data.images.load(p)
img[wide].colorspace_settings.name = "Non-Color"
full = li.memory()
assert len(li.to_shrink(128)) == 2

assert bpy.ops.assetloom.small_textures(limit=128) == {"FINISHED"}
assert tuple(img[big].size) == (128, 128) and tuple(img[wide].size) == (128, 64) and tuple(img[tiny].size) == (32, 32)
assert img[wide].colorspace_settings.name == "Non-Color" and not li.is_small(img[tiny])
assert li.memory() < full / 5
px = img[big].pixels[:3]
assert all(abs(a - b) < 0.05 for a, b in zip(px, (0.25, 0.5, 0.75))), px

# another size starts from the original, not from the small copy
bpy.ops.assetloom.small_textures(limit=256)
assert tuple(img[big].size) == (256, 256) and li.full_path(img[big]) == big

# a saved scene still knows its originals
blend = os.path.join(tmp, "s.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)
bpy.ops.wm.open_mainfile(filepath=blend)
get = lambda n: next(i for i in bpy.data.images if n in i.name)  # noqa: E731
assert li.is_small(get("big")) and li.is_small(get("wide"))
os.rename(wide, wide + ".away")
bpy.ops.assetloom.full_textures()
assert tuple(get("big").size) == (512, 512) and not li.is_small(get("big"))
assert li.is_small(get("wide")) and get("wide").size[0] == 256        # original gone: the copy stays
os.rename(wide + ".away", wide)
bpy.ops.assetloom.full_textures()
assert tuple(get("wide").size) == (600, 300) and get("wide").colorspace_settings.name == "Non-Color"
assert before == {p: md5(p) for p in before}, "an original was changed"

# subdivision and heavy meshes
scene = bpy.context.scene
bpy.ops.mesh.primitive_grid_add(x_subdivisions=100, y_subdivisions=100)
ob = bpy.context.object
m = ob.modifiers.new("s", "SUBSURF")
m.levels = 2
n = len(ob.data.polygons)
assert li.heaviest(scene) == [(ob, n * 16)]
scene.render.use_simplify, scene.render.simplify_subdivision = False, 5
bpy.ops.assetloom.low_subdivision(on=True)
assert li.faces(ob, scene) == n and li.heaviest(scene) == [] and scene.render.simplify_subdivision_render == 6
bpy.ops.assetloom.low_subdivision(on=False)
assert li.faces(ob, scene) == n * 16 and scene.render.simplify_subdivision == 5 and not scene.render.use_simplify

# normal maps off and back: straight, through a node group, and with one end used by something else later
mat = bpy.data.materials.new("Skin")
mat.use_nodes = True
tree = mat.node_tree
shader, bump = tree.nodes["Principled BSDF"], tree.nodes.new("ShaderNodeBump")
tex, nm = tree.nodes.new("ShaderNodeTexImage"), tree.nodes.new("ShaderNodeNormalMap")
tilt = bpy.data.images.new("tilt", 4, 4)
tilt.pixels.foreach_set([0.9, 0.5, 0.6, 1.0] * 16)
tilt.colorspace_settings.name = "Non-Color"
tilt.pack()
tex.image = tilt
tree.links.new(tex.outputs["Color"], nm.inputs["Color"])
group = bpy.data.node_groups.new("Lobe", "ShaderNodeTree")
group.interface.new_socket("Normal", in_out="INPUT", socket_type="NodeSocketVector")
group.interface.new_socket("Out", in_out="OUTPUT", socket_type="NodeSocketShader")
a, z, gloss = (group.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "ShaderNodeBsdfDiffuse"))
group.links.new(a.outputs[0], gloss.inputs["Normal"])
group.links.new(gloss.outputs[0], z.inputs[0])
lobe, mix = tree.nodes.new("ShaderNodeGroup"), tree.nodes.new("ShaderNodeMixShader")
lobe.node_tree = group
tree.links.new(nm.outputs[0], shader.inputs["Normal"])
tree.links.new(nm.outputs[0], lobe.inputs["Normal"])
tree.links.new(shader.outputs[0], mix.inputs[1])
tree.links.new(lobe.outputs[0], mix.inputs[2])
tree.links.new(mix.outputs[0], tree.nodes["Material Output"].inputs["Surface"])
ob.modifiers.clear()
ob.data.materials.append(mat)
scene.collection.objects.link(bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")))
bpy.data.lights["sun"].energy = 3
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.location = (0, 0, 2)
scene.collection.objects.link(cam)
scene.camera = cam
scene.render.engine, scene.cycles.samples, scene.cycles.device = "CYCLES", 4, "CPU"
scene.render.resolution_x = scene.render.resolution_y = 8


def look():
    scene.render.filepath = os.path.join(tmp, "r.png")
    bpy.ops.render.render(write_still=True)
    i = bpy.data.images.load(scene.render.filepath)
    out = i.pixels[4 * 27]
    bpy.data.images.remove(i)
    return out


def ends(node):
    return sorted((x.to_node.name, x.to_socket.name) for x in node.outputs[0].links)


wired, with_map = ends(nm), look()
assert len(wired) == 2 and not li.normals_off()
bpy.ops.assetloom.normal_maps(on=False)
flat = look()
assert li.normals_off() and ends(nm) == [] and flat > with_map + 0.02, (flat, with_map)
assert flat > 0.3, "black: a socket was left without a normal"
assert li.switch_normals(False) == 0                                    # twice changes nothing
bpy.ops.wm.save_as_mainfile(filepath=blend)
bpy.ops.wm.open_mainfile(filepath=blend)
scene, tree = bpy.context.scene, bpy.data.materials["Skin"].node_tree
nm = next(n for n in tree.nodes if n.type == "NORMAL_MAP")
bpy.ops.assetloom.normal_maps(on=True)
assert not li.normals_off() and ends(nm) == wired and abs(look() - with_map) < 0.005
bpy.ops.assetloom.normal_maps(on=False)
bump = next(n for n in tree.nodes if n.type == "BUMP")
tree.links.new(bump.outputs[0], tree.nodes["Principled BSDF"].inputs["Normal"])
bpy.ops.assetloom.normal_maps(on=True)
assert ends(nm) == wired[:1] and len(ends(bump)) == 1, (ends(nm), wired)
bridge.unregister()
print("LIGHTEN PASSED")
