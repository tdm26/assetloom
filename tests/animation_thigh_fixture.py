"""Run inside Blender by test_animation_thigh: a figure with two thigh bones and no joint corrections (Genesis 8)."""
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import numpy as np
from mathutils import Quaternion
import animation_thigh  # noqa: E402
bpy.ops.wm.read_factory_settings(use_empty=True)
data = bpy.data.armatures.new("G8")
rig = bpy.data.objects.new("G8", data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for side, x in (("l", 0.1), ("r", -0.1)):
    bend = data.edit_bones.new(side + "ThighBend")
    bend.head, bend.tail = (x, 0.0, 0.95), (x, 0.0, 0.75)
    twist = data.edit_bones.new(side + "ThighTwist")
    twist.head, twist.tail, twist.parent = (x, 0.0, 0.75), (x, 0.0, 0.5), bend
    shin = data.edit_bones.new(side + "Shin")
    shin.head, shin.tail, shin.parent = (x, 0.0, 0.5), (x, 0.0, 0.1), twist
bpy.ops.object.mode_set(mode="OBJECT")
rings = [(x + r * math.cos(a), r * math.sin(a), z) for x in (0.1, -0.1)            # a thigh: thicker towards the hip
         for z in np.linspace(0.5, 0.95, 24) for r in (0.055 + 0.09 * (z - 0.5),) for a in np.linspace(0, math.tau, 24, endpoint=False)]
mesh = bpy.data.meshes.new("Body")
mesh.from_pydata(rings, [], [])
body = bpy.data.objects.new("Body", mesh)
bpy.context.scene.collection.objects.link(body)
body.parent = rig
animation_thigh.install(rig, body)
keys = body.data.shape_keys.key_blocks
assert {"AssetLoom Thigh Flex l", "AssetLoom Thigh Flex r"} <= set(keys.keys())
moved = np.array([tuple(keys["AssetLoom Thigh Flex l"].data[i].co - keys["Basis"].data[i].co) for i in range(len(rings))])
far = np.linalg.norm(moved, axis=1)
points = np.array(rings)
assert 0.001 < far.max() < 0.03                                 # a little, never a dent
assert far[points[:, 0] < 0].max() == 0.0                       # the other leg stays
assert far[(points[:, 0] > 0) & (points[:, 1] > 0.02)].max() < 1e-6     # and so does the back of the thigh
# standing it is off, sitting it is on, each side by its own hip
rig.pose.bones["lThighBend"].rotation_mode = "QUATERNION"
bpy.context.view_layer.update()
assert keys["AssetLoom Thigh Flex l"].value == 0.0
rig.pose.bones["lThighBend"].rotation_quaternion = Quaternion((1, 0, 0), math.radians(-90))
bpy.context.view_layer.update()
bpy.context.evaluated_depsgraph_get().update()
assert keys["AssetLoom Thigh Flex l"].value > 0.999 and keys["AssetLoom Thigh Flex r"].value == 0.0
animation_thigh.install(rig, body)                              # twice changes nothing
assert len(keys) == 3
