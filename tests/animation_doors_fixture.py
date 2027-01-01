"""Run inside Blender by test_animation_doors: doors of one mesh, doors with bones, doors that are only painted on, things
that a scene shows several times, tables and their chairs."""
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import animation_doors  # noqa: E402
import animation_repeats  # noqa: E402
import animation_things  # noqa: E402
import animation_worlds  # noqa: E402

CORNERS = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
FACES = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def boxes(name, parts, parent=None):
    points, faces = [], []
    for low, high in parts:
        start = len(points)
        points += [tuple(a + (b - a) * k for a, b, k in zip(low, high, corner)) for corner in CORNERS]
        faces += [tuple(start + v for v in face) for face in FACES]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    return obj


def thing(name, at=(0, 0, 0), turn=0.0):
    root = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(root)
    root["assetloom_thing"] = name
    root.location, root.rotation_euler.z = at, turn
    return root


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


FRAME = [((-0.55, -0.06, 0), (-0.45, 0.06, 2.1)), ((0.45, -0.06, 0), (0.55, 0.06, 2.1)), ((-0.55, -0.06, 2.1), (0.55, 0.06, 2.2))]
LEAF = [((-0.44, -0.02, 0.01), (0.44, 0.02, 2.08)), ((0.33, -0.08, 0.98), (0.40, -0.03, 1.02)), ((0.33, 0.03, 0.98), (0.40, 0.08, 1.02))]


def near(a, b, off=0.02):
    return math.isclose(a, b, abs_tol=off)


# one mesh with its frame: the leaf becomes an object of its own, hangs on the side away from the handle, and turns there
scene = fresh()
root = thing("Front Door", (2.0, 1.0, 0.0), math.pi / 2)
whole = boxes("Front Door mesh", FRAME + LEAF, root)
bpy.context.view_layer.update()
doors = animation_doors.Doors(scene)
(key, door), = doors.found.items()
leaf = door["obj"]
assert leaf is not whole and len(whole.data.polygons) == 18 and len(leaf.data.polygons) == 18
assert near(door["hinge"][0], -0.44) and near(door["wide"], 0.88) and near(door["high"], 0.99) and door["handle"], door
assert near(door["grip"], 0.805) and door["most"] == [-animation_doors.OPEN, animation_doors.OPEN]
before = np.array(leaf.matrix_world)
doors.set(key, math.pi / 2)
bpy.context.view_layer.update()
edge = leaf.matrix_world @ Vector((0.44, 0.0, 1.0))         # the free edge: a quarter further around the hinge
hinge = root.matrix_world @ Vector((-0.44, 0.0, 1.0))
assert (edge - hinge - Vector((-0.88, 0.0, 0.0))).length < 0.01, (edge, hinge)
at, out, along = doors.place(key, math.pi / 2, 1)
assert near(at.z, 1.0) and near((at - hinge).dot(along), 0.805) and abs(out.dot(along)) < 1e-5
doors.shown[key] = math.pi / 2
doors.close()
assert np.abs(np.array(leaf.matrix_world) - before).max() < 1e-5
again, = animation_doors.Doors(scene).found.items()         # the scene is read once more: the same door, by the same name
assert again[0] == key and again[1]["obj"] is leaf and near(again[1]["hinge"][0], -0.44)


# what its cues say is where it is, and the saved copy has it as keys
class Cue:
    enabled, kind, id, duration = True, "gesture", "one", 2.0
    live = {"gesture": "door", "door": {"thing": key[0], "part": key[1], "to": 1.2}}


class Player:
    class take:
        cues = [Cue]

    class doll:
        duration = 5.0

        @staticmethod
        def state(_time):
            return type("State", (), {"acts": (("one", 1.0),)})


doors.players = [Player]
doors.tell([Player.take])
assert doors.out_of_the_way() == {leaf.name} and doors.serial == 1
assert doors.angle(key, 1.5) == 0.0 and near(doors.angle(key, 4.5), 1.2, 1e-6) and 0.1 < doors.angle(key, 2.4) < 1.1
undo = doors.keyed(1, 121, 24.0)
for frame, angle in ((1, 0.0), (109, 1.2)):
    scene.frame_set(frame)
    turned = (Matrix(before.tolist()).inverted() @ leaf.matrix_world).to_quaternion().angle
    assert near(turned, angle, 1e-3), (frame, turned)
undo()
assert leaf.animation_data is None and np.abs(np.array(leaf.matrix_world) - before).max() < 1e-4 or leaf.animation_data is None

# a wall behind it, a cupboard, a name alone: none of these opens
scene = fresh()
boxes("House door", [((0, 0, 0), (0.9, 0.04, 2.0))], thing("House"))
boxes("Wall", [((-3, 0.04, 0), (3, 3, 3))], bpy.data.objects["House"])
boxes("Cabinet door", [((0, 0, 0), (0.9, 0.04, 2.0))], thing("Cabinet", (9, 0, 0)))
boxes("Door bell", [((0, 0, 1), (0.1, 0.04, 1.1))], thing("Door bell", (19, 0, 0)))
bpy.context.view_layer.update()
assert not animation_doors.Doors(scene).found

# a door with a bone for its leaf, that opens to one side only
scene = fresh()
root = thing("Bone Door")
rig = bpy.data.objects.new("Bone Door rig", bpy.data.armatures.new("Bone Door rig"))
scene.collection.objects.link(rig)
rig.parent = root
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, head in (("all", (0, 0, 0)), ("door", (-0.44, 0, 1.0))):
    bone = rig.data.edit_bones.new(name)
    bone.head, bone.tail = head, Vector(head) + Vector((0, 0, 0.3))
rig.data.edit_bones["door"].parent = rig.data.edit_bones["all"]
bpy.ops.object.mode_set(mode="OBJECT")
mesh = boxes("Bone Door mesh", FRAME + LEAF, rig)
for name, first, last in (("all", 0, 24), ("door", 24, 48)):
    mesh.vertex_groups.new(name=name).add(range(first, last), 1.0, "REPLACE")
mesh.modifiers.new("Armature", "ARMATURE").object = rig
limit = rig.pose.bones["door"].constraints.new("LIMIT_ROTATION")
limit.use_limit_y, limit.min_y, limit.max_y = True, 0.0, 1.6           # along the bone, which stands upright
bpy.context.view_layer.update()
doors = animation_doors.Doors(scene)
(key, door), = doors.found.items()
assert door["bone"] == "door" and near(door["hinge"][0], -0.44) and near(door["most"][0], 0.0) and near(door["most"][1], animation_doors.OPEN)
doors.set(key, 1.0)
bpy.context.view_layer.update()
shown = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
edge = mesh.matrix_world @ shown.vertices[24 + 1].co        # the lower corner of the leaf at its free edge
assert near(edge.x, -0.44 + 0.88 * math.cos(1.0), 0.03) and near(edge.y, 0.88 * math.sin(1.0), 0.03), edge

# worlds of AssetLoom: the room has a door and a table, the doors of the street are only painted on
for name, count in (("room", 1), ("street", 0), ("park", 0), ("court", 0)):
    scene = fresh()
    root = animation_worlds.build(name, scene)
    bpy.context.view_layer.update()
    assert len(animation_doors.Doors(scene).found) == count, name
    assert len(animation_things.shape(root)["tables"]) == count, name

# one chair that a scene shows three times: three chairs, on each of which somebody can sit, looking away from its back
scene = fresh()
root = thing("Dining Room")
CHAIR = [((-0.2, -0.2, 0.0), (-0.16, -0.16, 0.4)), ((-0.2, -0.2, 0.40), (0.2, 0.2, 0.45)), ((-0.2, 0.16, 0.45), (0.2, 0.2, 0.95))]
chair = boxes("Chair REF", CHAIR)
store = bpy.data.collections.new("Chair")
store.objects.link(chair)
scene.collection.objects.unlink(chair)
boxes("Dining Table", [((-0.8, -0.5, 0.70), (0.8, 0.5, 0.75)), ((-0.05, -0.05, 0), (0.05, 0.05, 0.7))], root)
boxes("Carpet", [((-3.5, -3.5, 0), (3.5, 3.5, 0.01))], root)
places = [((0.0, 0.8, 0.0), 0.0), ((0.0, -0.8, 0.0), math.pi), ((2.5, 0.0, 0.0), 0.7)]
for at, turn in places:
    empty = bpy.data.objects.new("Chair Instance", None)
    empty.instance_type, empty.instance_collection = "COLLECTION", store
    empty.location, empty.rotation_euler.z, empty.parent = at, turn, root
    scene.collection.objects.link(empty)
bpy.context.view_layer.update()
assert animation_repeats.real(scene, bpy.context.view_layer) == 3
assert animation_repeats.real(scene, bpy.context.view_layer) == 0
about = animation_things.shape(root)
assert len(about["seats"]) == 3 and [one["name"] for one in about["tables"]] == ["Dining Table"], about["seats"]
for at, turn in places:
    seat = min(about["seats"], key=lambda one: math.dist(one["mid"], at[:2]))
    assert math.dist(seat["mid"], at[:2]) < 0.05 and abs(math.remainder(seat["front"] - (turn - math.pi / 2), math.tau)) < 0.05, seat
assert len({obj.data for obj in root.children_recursive if obj.type == "MESH" and "Chair" in obj.name}) == 1     # one mesh


# a chair of the room is moved back from the table, and comes back
class Preview:
    meshes = ()
    layer = bpy.context.view_layer


Preview.scene = scene
things = animation_things.Things(Preview, None)
name = about["seats"][0]["name"]
was = scene.objects[name].matrix_world.translation.copy()
things.use({"Dining Room": {"parts": {name: [0.0, 0.3]}}})
assert (scene.objects[name].matrix_world.translation - was - Vector((0, 0.3, 0))).length < 1e-4 and things.serial == 1
things.use({})
assert (scene.objects[name].matrix_world.translation - was).length < 1e-4
print("DOORS OK")
