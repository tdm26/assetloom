"""Draping: a cloth over a beam that is turned by a bone. Run with Blender's Python."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                "hosts", "blender"))
import bpy  # noqa: E402
import numpy as np  # noqa: E402

from assetloom_bridge import dazdrape as dd  # noqa: E402

C = bpy.context


def mesh(name, points, faces, rig):
    me = bpy.data.meshes.new(name)
    me.from_pydata(points, [], faces)
    ob = bpy.data.objects.new(name, me)
    C.scene.collection.objects.link(ob)
    ob.parent = rig
    ob.vertex_groups.new(name="arm").add(range(len(points)), 1.0, "REPLACE")
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob


def grid(w, h, at, around=False):
    points = [at(i, j) for i in range(w) for j in range(h)]
    faces = [(i * h + j, i * h + (j + 1) % h, (i + 1) * h + (j + 1) % h, (i + 1) * h + j)
             for i in range(w - 1) for j in range(h if around else h - 1)]
    return points, faces


arm = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", arm)
C.scene.collection.objects.link(rig)
C.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
bone = arm.edit_bones.new("arm")
bone.head, bone.tail = (0, 0, 1), (0.3, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
R, turn = 0.1, 2 * math.pi / 24
beam = mesh("Beam", *grid(21, 24, lambda i, j: (i * 0.1 - 1, R * math.cos(j * turn), 1 + R * math.sin(j * turn)), True), rig)
size = 25
cloth = mesh("Cloth", *grid(size, size, lambda i, j: ((i - 12) / 25, (j - 12) / 25, 1.13)), rig)
button = mesh("Button", [(x, y, z) for z in (1.131, 1.14) for x, y in ((.2, .2), (.22, .2), (.21, .22))],
              [(0, 1, 2), (5, 4, 3)], rig)
bpy.ops.object.select_all(action="DESELECT")         # a loose part of the same mesh
button.select_set(True)
cloth.select_set(True)
C.view_layer.objects.active = cloth
bpy.ops.object.join()
assert dd.pieces(rig, beam) == ([], [cloth]) and dd.pieces(rig, beam, cloth) == ([cloth], [])
cloth.vertex_groups.new(name="dForce Pin")
lash = mesh("Lashes", *grid(2, 2, lambda i, j: (i, j, 0)), rig)
assert dd.pieces(rig, beam) == ([cloth], [])
cloth.modifiers.new("Subdivision", "SUBSURF")
rig.location, rig.rotation_euler = (3, 1, 0.5), (0, 0, 0.7)
rig.pose.bones["arm"].rotation_mode = "XYZ"


def run():
    work, seen = dd.drape(C, rig, beam, [cloth]), []
    while True:
        try:
            seen.append(next(work))
        except StopIteration as e:
            assert seen == sorted(seen) and 0 < seen[0] < seen[-1] <= 1
            return e.value


def check():
    """In the beam's own space: outside of it, fallen down at both sides, and not stretched."""
    with dd._Bare([cloth]):
        co = dd._shapes(C, [cloth])[0]
    m = np.array((rig.matrix_world @ rig.pose.bones["arm"].matrix @ arm.bones["arm"].matrix_local.inverted()).inverted())
    own = co @ m[:3, :3].T + m[:3, 3]
    assert np.hypot(own[:, 1], own[:, 2] - 1).min() > R * math.cos(turn / 2) - 1e-3, "it cuts the beam"
    drop = 1.13 - own[:size * size, 2].reshape(size, size)
    assert drop[:, 0].min() > 0.15 and drop[:, -1].min() > 0.15 and drop[:, 12].max() < 0.06, drop[12]
    edges, _ = dd._pairs(cloth)
    rest = dd._co(cloth.data.shape_keys.reference_key.data)
    long = np.linalg.norm(co[edges[:, 0]] - co[edges[:, 1]], axis=1) / np.linalg.norm(
        rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    assert np.percentile(long, 95) < 1.12 and long.max() < 1.5, (np.percentile(long, 95), long.max())
    assert np.linalg.norm(co[size * size:].mean(0) - co[:size * size], axis=1).min() < 0.03, "the button fell off"


assert run() == [cloth]
check()
rig.pose.bones["arm"].rotation_euler.y = 0.6
rig.pose.bones["arm"].keyframe_insert("rotation_euler", frame=1)
action = rig.animation_data.action
assert run() == [cloth]
check()
assert [k.name for k in cloth.data.shape_keys.key_blocks] == ["Basis", "Draped"]
assert rig.animation_data.action == action and abs(rig.pose.bones["arm"].rotation_euler.y - 0.6) < 1e-5
assert cloth.modifiers["Subdivision"].show_viewport
assert dd.undo(rig) == 1 and dd.undo(rig) == 0 and cloth.data.shape_keys is None

# a whole animation: the beam turns back and the character walks off; the cloth stays on it, and lags behind
import tempfile  # noqa: E402

S = C.scene
S.frame_start, S.frame_end = 5, 24
bone = rig.pose.bones["arm"]
bone.rotation_euler.y = 0
bone.keyframe_insert("rotation_euler", frame=20)
for f, x in ((5, 3), (10, 3), (16, 3.4), (24, 3.4)):
    rig.location.x = x
    rig.keyframe_insert("location", index=0, frame=f)
S.frame_set(7)
folder = tempfile.mkdtemp()
assert dd.moves(rig)
work, seen = dd.drape_all(C, rig, beam, [cloth], [], folder), []
while True:
    try:
        seen.append(next(work))
    except StopIteration as e:
        assert e.value == [cloth]
        break
assert seen == sorted(seen) and seen[-1] == 1 and S.frame_current == 7
assert [m.name for m in cloth.modifiers] == ["Armature", "Draped", "Subdivision"] and cloth.data.shape_keys is None
assert cloth.modifiers["Subdivision"].show_viewport and len(os.listdir(folder)) == 1


def sizes(frame):
    S.frame_set(frame)
    sub = cloth.modifiers["Subdivision"]
    sub.show_viewport = False
    co = dd._shapes(C, [cloth])[0]
    cloth.modifiers["Draped"].show_viewport = False
    follows = dd._shapes(C, [cloth])[0]
    cloth.modifiers["Draped"].show_viewport = sub.show_viewport = True
    m = np.array((rig.matrix_world @ bone.matrix @ arm.bones["arm"].matrix_local.inverted()).inverted())
    own = co @ m[:3, :3].T + m[:3, 3]
    return own, co - follows


lag = []
for f in range(5, 25):
    own, off = sizes(f)
    assert np.hypot(own[:, 1], own[:, 2] - 1).min() > R * math.cos(turn / 2) - 2e-3, "it cuts the beam in %d" % f
    drop = 1.13 - own[:size * size, 2].reshape(size, size)
    assert drop[:, 0].min() > 0.12 and drop[:, 12].max() < 0.09, (f, drop[:, 0].min(), drop[:, 12].max())
    lag.append(off[:size * size].reshape(size, size, 3)[:, 0, 0].mean())
assert min(lag[6:10]) < lag[5] - 0.01, lag
work = dd.drape_all(C, rig, beam, [cloth], [], folder)       # stopped half way: nothing is left behind
for _ in range(90):
    next(work)
work.close()
assert len(os.listdir(folder)) == 1 and "Draped" not in cloth.modifiers and cloth.modifiers["Subdivision"].show_viewport
print("DRAPE PASSED")
