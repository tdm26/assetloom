"""Builds each of AssetLoom's own worlds for somebody of a given height and prints what it measures. Run by Blender."""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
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
    door = parts.get("door")
    found[key] = {
        "name": root.name, "second": again.name, "world": root.get("assetloom_world"), "thing": root.get("assetloom_thing"),
        "at": [root.location.x, root.location.y], "parts": len(parts),
        "colours": all(child.data.materials and child.data.materials[0].diffuse_color[3] == 1.0 for child in root.children),
        "low": min(corner.z for corner in corners), "high": max(corner.z for corner in corners),
        "wide": max(corner.x for corner in corners) - min(corner.x for corner in corners),
        "door": max((door.matrix_world @ Vector(corner)).z for corner in door.bound_box) if door else None,
        "polygons": sum(len(child.data.polygons) for child in root.children)}
print("WORLDS " + json.dumps(found))
