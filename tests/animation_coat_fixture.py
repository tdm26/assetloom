"""Run inside Blender by test_animation_wear: which jackets can come off, and where a jacket is while it does."""
import math
import sys
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_coat as coat  # noqa: E402

assert [coat.is_jacket(name) for name in ("FB DC Jacket Mesh", "G8FS_Jacket", "MG Knit Cardigan", "RainCoat", "dForce Petticoat", "Jacket Button", "Shirt")] == \
    [True, True, True, True, False, False, False]

assert coat._presses("AssetLoom under Jacket", "Jacket") and coat._presses("AssetLoom under Jacket.001", "Jacket")
assert not coat._presses("AssetLoom under Jacket Two", "Jacket") and coat._presses(("AssetLoom under " + "J" * 60)[:60], "J" * 60)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene, layer = bpy.context.scene, bpy.context.view_layer
rig = bpy.data.objects.new("April", bpy.data.armatures.new("April"))
scene.collection.objects.link(rig)
layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
BONES = {"hip": ((0, 0, 1.0), (0, 0, 1.2), None), "chestUpper": ((0, 0, 1.2), (0, 0, 1.45), "hip"), "head": ((0, 0, 1.5), (0, 0, 1.7), "chestUpper")}
for s, x in (("l", 1), ("r", -1)):
    BONES |= {f"{s}ShldrBend": ((.16 * x, 0, 1.4), (.2 * x, 0, 1.15), "chestUpper"), f"{s}ForearmBend": ((.2 * x, 0, 1.15), (.24 * x, 0, .92), f"{s}ShldrBend"),
              f"{s}Hand": ((.24 * x, 0, .92), (.25 * x, 0, .84), f"{s}ForearmBend")}
for name, (head, tail, parent) in BONES.items():
    bone = rig.data.edit_bones.new(name)
    bone.head, bone.tail = head, tail
    if parent:
        bone.parent = rig.data.edit_bones[parent]
bpy.ops.object.mode_set(mode="OBJECT")


def tube(points, faces, groups, a, b, wide, deep, bone, start=0.0, end=math.tau, rings=12, steps=24):
    """A tube from a to b, or only the part of it between two angles (0 is ahead)."""
    first, whole = len(points), end - start > 6.28
    count = steps if whole else steps + 1
    for ring in range(rings + 1):
        middle = np.array(a) + (np.array(b) - np.array(a)) * ring / rings
        for step in range(count):
            angle = start + (end - start) * step / steps
            points.append(middle + (wide * math.sin(angle), -deep * math.cos(angle), 0))
            groups.append(bone)
    for ring in range(rings):
        for step in range(steps):
            one, two = first + ring * count + step, first + ring * count + (step + 1) % count
            faces.append((one, two, two + count, one + count))


def worn(name, trunk, arms, gap=0.0):
    points, faces, groups = [], [], []
    tube(points, faces, groups, (0, 0, .95), (0, 0, 1.45), 0.15 + trunk, 0.10 + trunk, "chestUpper", gap, math.tau - gap)
    for s in "lr" if arms else "":
        for bone in (f"{s}ShldrBend", f"{s}ForearmBend"):
            tube(points, faces, groups, *BONES[bone][:2], arms, arms, bone, rings=6, steps=10)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(p) for p in points], [], faces)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    for bone in BONES:
        mine = [number for number, one in enumerate(groups) if one == bone]
        if mine:
            obj.vertex_groups.new(name=bone).add(mine, 1.0, "REPLACE")
    obj.parent = rig
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


body = worn("Genesis 8 Female Mesh", 0.0, 0.03)
shirt, jacket, closed = worn("Shirt", 0.01, 0.04), worn("Jacket", 0.03, 0.05, 0.35), worn("Zipped Jacket", 0.03, 0.05)
layer.update()
graph, bones = bpy.context.evaluated_depsgraph_get(), coat.roles(rig)
assert bones["chest"] == "chestUpper" and bones["hand_l"] == "lHand", bones
why = lambda obj, others: coat.why_not(rig, [obj], bones, body, others, graph)    # noqa: E731
assert why(jacket, [shirt]) == ""
assert "covers" in why(jacket, []), "never from a body that nothing else covers"
assert "closed" in why(closed, [shirt])
bpy.data.objects.remove(closed)

shirt.shape_key_add(name="Basis")
for _ in range(2):
    shirt.shape_key_add(name="AssetLoom under Jacket").value = 1.0
pressed = shirt.data.shape_keys.key_blocks[1:]
one = coat.Coat(rig, "Jacket", [jacket], bones)
one.show(False, True)
one.bind((0.0, -1.0))
one.show(True)
assert jacket.hide_viewport and not one.copies[0].hide_viewport
hand, face = np.array((-.3, -.3, 1.05)), -math.pi / 2


def cloth(made, off=1.0, *flat):
    one.set(made, off, *flat)
    layer.update()
    return coat._places(one.copies[0], bpy.context.evaluated_depsgraph_get())


home = one.bound["points"]
assert np.abs(cloth(one.coming_off(0.0, hand, face)[0]) - home).max() < 1e-4, "it begins as it was worn"
before = None
for step in range(int(coat.LONG * 50) + 1):     # nothing jumps on the way
    now = cloth(one.coming_off(step / 50, hand, face)[0])
    assert before is None or np.abs(now - before).max() < 0.09, (step / 50, np.abs(now - before).max())
    before = now
collar = np.argmin(((home - one.bound["collar"]) ** 2).sum(1))
assert np.linalg.norm(before[collar] - hand) < 0.02, "the hand has it at the collar"
assert np.ptp(before[:, 2]) < 0.9 and before[:, 2].max() < hand[2] + 0.1, "and it hangs"
assert [key.value for key in pressed] == [0.0, 0.0], "the shirt has its own shape again"
made = one.lies((1.0, 2.0, 0.75), 0.0)
flat = cloth(made, 1.0, coat.FLAT, 0.75)
assert abs(flat[:, 2].min() - 0.75) < 0.01 and flat[:, 2].max() < 0.95 and np.abs(flat[:, :2].mean(0) - (1, 2)).max() < 0.12, (flat.min(0), flat.max(0))
assert np.ptp(flat[:, 0]) < 0.9 and np.ptp(flat[:, 1]) < 0.9, "pressed down, not pulled apart"

film = coat.Film(one)
for frame, used in ((1, False), (2, True), (3, True)):
    one.show(used)
    film.key(frame)
film.finish()
scene.frame_set(1)
assert not jacket.hide_render and one.copies[0].hide_render
scene.frame_set(3)
assert jacket.hide_render and not one.copies[0].hide_render
film.undo()
one.show(False, True)
assert not jacket.hide_viewport and not (jacket.animation_data and jacket.animation_data.action)
assert [key.value for key in pressed] == [1.0, 1.0]
one.remove()
print("COAT OK")
