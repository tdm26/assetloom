"""Run inside Blender by test_animation_joints: two legs under a pelvis, skinned so that a hip swells when it bends and
a knee gets thinner."""
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import numpy as np
from mathutils import Quaternion
import animation_joints  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
data = bpy.data.armatures.new("G8")
rig = bpy.data.objects.new("G8", data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
pelvis = data.edit_bones.new("pelvis")
pelvis.head, pelvis.tail = (0, 0, 0.95), (0, 0, 1.2)
for side, x in (("l", 0.1), ("r", -0.1)):               # the hip turns behind the middle of the leg, as a real one does
    bend = data.edit_bones.new(side + "ThighBend")
    bend.head, bend.tail, bend.parent = (x, -0.06, 0.95), (x, -0.06, 0.55), pelvis
    shin = data.edit_bones.new(side + "Shin")
    shin.head, shin.tail, shin.parent = (x, -0.06, 0.55), (x, -0.06, 0.1), bend
bpy.ops.object.mode_set(mode="OBJECT")

ROWS, AROUND = 40, 24
heights = np.linspace(0.15, 1.2, ROWS)
points, faces = [], []
for x in (0.1, -0.1):
    start = len(points)
    for z in heights:
        points += [(x + 0.08 * math.cos(a), 0.08 * math.sin(a), z) for a in np.linspace(0, math.tau, AROUND, endpoint=False)]
    for row in range(ROWS - 1):
        for a in range(AROUND):
            i, j = start + row * AROUND + a, start + row * AROUND + (a + 1) % AROUND
            faces.append((i, j, j + AROUND, i + AROUND))
    points += [(x, 0, heights[0]), (x, 0, heights[-1])]
    faces += [(start + (a + 1) % AROUND, start + a, len(points) - 2) for a in range(AROUND)]
    top = start + (ROWS - 1) * AROUND
    faces += [(top + a, top + (a + 1) % AROUND, len(points) - 1) for a in range(AROUND)]
mesh = bpy.data.meshes.new("Body")
mesh.from_pydata(points, [], faces)
mesh.update()
body = bpy.data.objects.new("Body", mesh)
bpy.context.scene.collection.objects.link(body)
body.parent = rig
body.modifiers.new("Armature", "ARMATURE").object = rig
groups = {name: body.vertex_groups.new(name=name) for name in ("pelvis", "lThighBend", "rThighBend", "lShin", "rShin")}
for index, (x, _, z) in enumerate(points):
    side = "l" if x > 0 else "r"
    thigh = min(1.0, max(0.0, (1.0 - z) / 0.1))         # the thigh's share of the skin, from the hip down
    knee = min(1.0, max(0.0, (0.62 - z) / 0.14))        # and the shin's
    for name, weight in (("pelvis", 1 - thigh), (side + "ThighBend", thigh * (1 - knee)), (side + "Shin", thigh * knee)):
        if weight > 0:
            groups[name].add([index], weight, "REPLACE")
bpy.context.view_layer.update()
points = np.array(points)


def size():
    return animation_joints._size(body, animation_joints._shape(body))


def bent(bone, degrees):
    """The body's size and shape with one bone bent, and the bones straight again after."""
    posed = rig.pose.bones[bone]
    posed.rotation_mode = "QUATERNION"
    posed.rotation_quaternion = Quaternion((1, 0, 0), math.radians(degrees))
    bpy.context.view_layer.update()
    found = size(), animation_joints._shape(body).copy(), [np.array(b.matrix) for b in rig.pose.bones]
    posed.rotation_quaternion = (1, 0, 0, 0)
    bpy.context.view_layer.update()
    return found


standing, still = size(), animation_joints._shape(body).copy()
before = {(bone, angle): bent(bone, angle) for bone, angle in (("lThighBend", -90), ("lThighBend", -45), ("lShin", 120))}
assert before["lThighBend", -90][0] > standing * 1.01           # the hip swells
assert before["lShin", 120][0] < standing                       # the knee does not

made = animation_joints.install(rig, body)
assert made == ["AssetLoom Joint hip l", "AssetLoom Joint hip r"], made       # only what swells gets a shape
assert animation_joints.install(rig, body) == []                # and only once
assert [m.type for m in body.modifiers] == ["ARMATURE"] and "AssetLoom Joint measure" not in body.vertex_groups
assert abs(size() - standing) < 1e-9 and np.abs(animation_joints._shape(body) - still).max() < 1e-7     # standing: as it was

after = {key: bent(*key) for key in before}
gain, left = before["lThighBend", -90][0] - standing, after["lThighBend", -90][0] - standing
assert abs(left) < 0.15 * gain, (gain, left)                    # sitting: its size again
half, half_left = before["lThighBend", -45][0] - standing, after["lThighBend", -45][0] - standing
assert -0.2 * half < half_left < 0.8 * half, (half, half_left)  # half way: less, and never too little
moved = np.linalg.norm(after["lThighBend", -90][1] - before["lThighBend", -90][1], axis=1)
assert 0.001 < moved.max() < 0.05                               # a little, never a dent
assert moved[points[:, 0] < 0].max() == 0.0                     # the other leg stays
assert np.abs(after["lShin", 120][1] - before["lShin", 120][1]).max() < 1e-7          # the knee stays
for key in before:                                              # and no bone moves differently
    assert all(np.array_equal(a, b) for a, b in zip(before[key][2], after[key][2]))
print("JOINTS OK")
