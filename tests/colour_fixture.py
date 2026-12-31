"""Things that share one texture get the colour of their own part of it. Run by Blender; prints what was found."""
import json
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_colours  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
folder = Path(tempfile.mkdtemp())
sheet = bpy.data.images.new("Sheet", 32, 32)
pixels = np.zeros((32, 32, 4), np.float32)
pixels[:, :16] = (1.0, 0.0, 0.0, 1.0)           # left half red, right half green
pixels[:, 16:] = (0.0, 1.0, 0.0, 1.0)
sheet.pixels.foreach_set(pixels.ravel())
sheet.filepath_raw, sheet.file_format = str(folder / "sheet.png"), "PNG"
sheet.save()
sheet = bpy.data.images.load(str(folder / "sheet.png"))


def material(name, image=None, colour=(0.0, 0.0, 1.0, 1.0), tint=None):
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    made.diffuse_color = (0.2, 0.3, 0.4, 1.0)
    shader = next(node for node in made.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = colour
    if image is not None or name == "lost":
        texture = made.node_tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        source = texture.outputs["Color"]
        if tint:
            mix = made.node_tree.nodes.new("ShaderNodeMix")
            mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
            mix.inputs["A"].default_value = tint
            made.node_tree.links.new(source, mix.inputs["B"])
            source = mix.outputs["Result"]
        made.node_tree.links.new(source, shader.inputs["Base Color"])
    return made


def plane(name, used, low, high):
    """A square whose picture is the part of the texture from `low` to `high`, left to right."""
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=4, y_subdivisions=4, size=2.0)
    obj = bpy.context.object
    obj.name = name
    for corner in obj.data.uv_layers.active.data:
        corner.uv.x = low + (high - low) * corner.uv.x
    obj.data.materials.append(used)
    return obj


shared = material("shared", sheet)
objects = [plane("both", shared, 0.0, 1.0), plane("left", shared, 0.05, 0.45), plane("right", shared, 0.55, 0.95),
           plane("plain", material("plain"), 0.0, 1.0),
           plane("dark", material("dark", sheet, tint=(0.5, 0.5, 0.5, 1.0)), 0.05, 0.45),
           plane("lost", material("lost"), 0.0, 1.0)]
bpy.ops.object.empty_add()
done = animation_colours.paint([*objects, bpy.context.object])
pictures = {obj.name: animation_colours.picture(obj) for obj in objects}
# as AssetLoom's picture gets it: a point for each place in the texture, and the file of the texture
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_scene  # noqa: E402

bpy.ops.mesh.primitive_cube_add(size=1.0)
cube = bpy.context.object
cube.data.materials.append(shared)
cube.data.materials.append(bpy.data.materials["plain"])
cube.data.polygons[0].material_index = 1            # one side of it has no texture
cube.data.update()
shown = {}
for obj in (cube, objects[3]):
    part = animation_scene.PreviewMesh(obj, False, False)
    about, count, data = part.read(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()), True)
    shown[obj.name] = {"count": count, "uv": about.get("uv", False), "groups": about.get("groups", []), "index": about["index_count"],
                       "bytes": [len(piece) for piece in data]}
    again = part.read(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()), False)
    shown[obj.name]["again"] = [again[0] is None, again[1], [len(piece) for piece in again[2]]]
# a mesh a modifier divides: it is shown with more faces than it has, and each of them still knows its texture
fine = plane("fine", shared, 0.0, 1.0)
fine.modifiers.new("Divide", "SUBSURF").levels = 2
part = animation_scene.PreviewMesh(fine, False, False)
about, count, _data = part.read(fine.evaluated_get(bpy.context.evaluated_depsgraph_get()), True)
shown["fine"] = {"count": count, "faces": sum(one["count"] for one in about["groups"]) // 3, "has": len(fine.data.polygons)}
tints = {obj.name: (animation_colours.pictures(obj) or (None, []))[1] for obj in objects}
print("COLOURS " + json.dumps({"tints": tints, "done": done, "pictures": pictures, "shown": shown, "sheet": str(folder / "sheet.png"), **{obj.name: list(obj.get(animation_colours.KEY, ())) for obj in objects},
                                "images": len(bpy.data.images)}))
