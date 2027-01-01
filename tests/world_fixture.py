"""Builds each of AssetLoom's own worlds for somebody of a given height and prints what it measures. Run by Blender."""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_things  # noqa: E402
import animation_worlds  # noqa: E402

height = float(sys.argv[-1])
found = {}
for key in animation_worlds.WORLDS:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = animation_worlds.build(key, bpy.context.scene, height, (2.0, -3.0))
    again = animation_worlds.build(key, bpy.context.scene, height)
    bpy.context.view_layer.update()
    parts = {child.name.replace(root.name + " ", ""): child for child in root.children}
    corners = [child.matrix_world @ Vector(corner) for child in root.children for corner in child.bound_box]
    door = parts.get("door") or parts.get("door leaf")
    found[key] = {
        "name": root.name, "second": again.name, "world": root.get("assetloom_world"), "thing": root.get("assetloom_thing"),
        "at": [root.location.x, root.location.y], "parts": len(parts),
        "colours": all(child.data.materials and child.data.materials[0].diffuse_color[3] == 1.0 for child in root.children),
        "low": min(corner.z for corner in corners), "high": max(corner.z for corner in corners),
        "wide": max(corner.x for corner in corners) - min(corner.x for corner in corners),
        "door": max((door.matrix_world @ Vector(corner)).z for corner in door.bound_box) if door else None,
        "polygons": sum(len(child.data.polygons) for child in root.children),
        "seats": [[seat["name"], seat["mid"], seat["front"], seat["seat"]] for seat in animation_things.shape(root)["seats"]]}

# a set of the library: a wide ground with a bench (a seat and a back), a box that is no seat, and a bin
bpy.ops.wm.read_factory_settings(use_empty=True)


def box(name, low, high, parent):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=[(a + b) / 2 for a, b in zip(low, high)])
    obj = bpy.context.object
    obj.name, obj.scale, obj.parent = name, [b - a for a, b in zip(low, high)], parent
    bpy.ops.object.transform_apply(scale=True)
    return obj


place = bpy.data.objects.new("Square", None)
place["assetloom_thing"] = "Square"
bpy.context.scene.collection.objects.link(place)
place.location = (3.0, 1.0, 0.0)
box("Ground", (-6, -6, -0.1), (6, 6, 0.0), place)
bench = box("Park Bench", (2.0, -0.8, 0.0), (2.5, 0.8, 0.45), place)
back = box("back", (2.42, -0.8, 0.45), (2.5, 0.8, 0.9), place)
bpy.ops.object.select_all(action="DESELECT")
back.select_set(True)
bench.select_set(True)
bpy.context.view_layer.objects.active = bench
bpy.ops.object.join()                           # the back is at +X, so it looks towards -X
box("Crate", (-3.0, -3.0, 0.0), (-2.2, -2.2, 0.5), place)
box("Trash Bin", (-1.0, 3.0, 0.0), (-0.4, 3.6, 0.8), place)
bpy.context.view_layer.update()
set_ = animation_things.shape(place)
found["set"] = {"world": set_["world"], "seat": set_["seat"],
                "seats": [[seat["name"], seat["mid"], seat["front"], seat["seat"], seat["floor"]] for seat in set_["seats"]]}
print("WORLDS " + json.dumps(found))
