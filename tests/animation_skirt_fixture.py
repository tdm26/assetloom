"""Run inside Blender by test_animation_skirt: a simple person with a pleated skirt, and one with trousers."""
import math
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender" / "assetloom_bridge"))
import dazskirt  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
HIP = 0.90


def mesh(name, rings, closed=()):
    """Tubes made of rings of points [(ring, ring, ...), ...]. `closed`: nothing, a skirt is open."""
    points, faces = [], []
    for tube in rings:
        start, around = len(points), len(tube[0])
        points += [p for ring in tube for p in ring]
        for row in range(len(tube) - 1):
            for n in range(around):
                a, b = start + row * around + n, start + row * around + (n + 1) % around
                faces.append((a, a + around, b + around, b))
    data = bpy.data.meshes.new(name)
    data.from_pydata(points, [], faces)
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def ring(x, z, wide, deep, count=24):
    return [(x + wide * math.sin(a), -deep * math.cos(a), z) for a in (math.tau * n / count for n in range(count))]


bones = bpy.data.objects.new("Person", bpy.data.armatures.new("Person"))
bpy.context.scene.collection.objects.link(bones)
bpy.context.view_layer.objects.active = bones
bpy.ops.object.mode_set(mode="EDIT")
for name, parent, head, tail in (("pelvis", None, (0, 0, HIP), (0, 0, 1.6)), ("l_thigh", "pelvis", (0.08, 0, HIP), (0.08, 0, 0.48)),
                                 ("r_thigh", "pelvis", (-0.08, 0, HIP), (-0.08, 0, 0.48)), ("l_shin", "l_thigh", (0.08, 0, 0.48), (0.08, 0, 0.0)),
                                 ("r_shin", "r_thigh", (-0.08, 0, 0.48), (-0.08, 0, 0.0))):
    bone = bones.data.edit_bones.new(name)
    bone.head, bone.tail = head, tail
    bone.parent = bones.data.edit_bones[parent] if parent else None
bpy.ops.object.mode_set(mode="OBJECT")


def wear(ob, sharp=0.0):
    """Follows the bones. `sharp`: every other column follows them differently, as the layers of a pleat do."""
    ob.parent = bones
    groups = {name: ob.vertex_groups.new(name=name) for name in ("pelvis", "l_thigh", "r_thigh", "l_shin", "r_shin")}
    for v in ob.data.vertices:
        x, _y, z = v.co
        down = min(1.0, max(0.0, (HIP + 0.04 - z) / 0.12)) * (1 - sharp * (v.index % 2))
        side = min(1.0, max(0.0, 0.5 + x / 0.06))
        knee = min(1.0, max(0.0, (0.52 - z) / 0.08))
        for name, share in (("pelvis", 1 - down), ("l_thigh", down * side * (1 - knee)), ("r_thigh", down * (1 - side) * (1 - knee)),
                            ("l_shin", down * side * knee), ("r_shin", down * (1 - side) * knee)):
            if share > 0:
                groups[name].add([v.index], share, "REPLACE")
    ob.modifiers.new("Armature", "ARMATURE").object = bones
    return ob


down = np.linspace(0.82, 0.02, 24)
body = wear(mesh("Body", [[ring(0, z, 0.15, 0.10) for z in np.linspace(1.7, 0.84, 24)],
                          *([ring(x, z, 0.065, 0.075) for z in down] for x in (0.08, -0.08))]))
trousers = wear(mesh("Trousers", [[ring(0, z, 0.157, 0.107) for z in np.linspace(1.0, 0.84, 6)],
                                  *([ring(x, z, 0.072, 0.082) for z in down[:20]] for x in (0.08, -0.08))]))


def pleats(z, folds=36):
    """Each fold ends over the beginning of the next one: three layers of cloth there."""
    wide, points = 1 + 0.5 * (1.0 - z), []
    for n in range(folds):
        for part, out in ((0.0, 0.0), (0.65, 0.007), (1.3, 0.014)):
            a = math.tau * (n + part) / folds
            points.append(((0.165 + out) * wide * math.sin(a), -(0.115 + out) * wide * math.cos(a), z))
    return points


skirt = wear(mesh("Skirt", [[pleats(z) for z in np.linspace(1.0, 0.62, 16)]]), sharp=0.25)
bpy.context.view_layer.update()
size = dazskirt._form(bones, body).size


def faults():
    with dazskirt._Trial(bones, body, skirt, size) as trial:
        return trial.faults()


bones.pose.bones["pelvis"].location = (0.0, 0.1, 0.0)               # the character stays as it is posed
alone = faults()
assert alone > 100, alone
assert dazskirt.hang(bones, body, [skirt, trousers]) == ["Skirt"]   # trousers go around each leg: left alone
assert tuple(round(v, 4) for v in bones.pose.bones["pelvis"].location) == (0.0, 0.1, 0.0)
assert not [m for m in trousers.modifiers if m.type == "SURFACE_DEFORM"]
hung = faults()
assert hung < 0.5 * alone, (hung, alone)
sleeves = [o for o in bpy.data.objects if o.get("assetloom_sleeve")]
assert len(sleeves) == 1 and sleeves[0].hide_viewport and sleeves[0].hide_render        # never seen

# the view turns subdivision off while it plays; the skirt must go along all the same
bpy.context.scene.render.use_simplify, bpy.context.scene.render.simplify_subdivision = True, 0
assert abs(faults() - hung) <= 0.2 * hung + 5
bpy.context.scene.render.use_simplify = False

assert dazskirt.hang(bones, body, [skirt, trousers]) == ["Skirt"]   # again, when more is put on: still one sleeve
assert len([o for o in bpy.data.objects if o.get("assetloom_sleeve")]) == 1 and len(bpy.data.node_groups) == 1

# fitted to a body point by point, the layers are pressed together: they get their distances back
made = dazskirt.remember([skirt])
was = made["Skirt"]
flat = was.copy()
hips = (was[:, 2] < 0.93) & (was[:, 2] > 0.75)
flat[hips, :2] *= (0.19 / np.hypot(was[hips, 0] / 1.0, was[hips, 1] / 0.7))[:, None]
skirt.data.vertices.foreach_set("co", flat.astype(np.float32).ravel())
with dazskirt._Trial(bones, body, skirt, size) as trial:
    pressed = len(trial._cuts(flat))
    assert dazskirt.refit(bones, body, [skirt], made) == ["Skirt"]
    assert len(trial._cuts(dazskirt._points(skirt))) < 0.2 * pressed, pressed
