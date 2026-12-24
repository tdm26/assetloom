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
bridge.unregister()
print("LIGHTEN PASSED")
