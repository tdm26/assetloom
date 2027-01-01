"""Run inside Blender by test_animation_wear: which pieces are offered, and where a hat is while it is taken off, held,
laid down, taken back and put on."""
import math
import sys
from pathlib import Path
from types import SimpleNamespace as Some

import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_wear  # noqa: E402
from animation_wear_hands import Wears  # noqa: E402

source = (HERE.parent / "animation_doors_fixture.py").read_text(encoding="utf-8")
exec(source[source.index("CORNERS = "):source.index("FRAME = ")])         # boxes(name, parts, parent), fresh()

assert [animation_wear.kind_of(name) for name in ("Hat Fedora", "AviatorGlasses01", "Baseball Cap", "Scalp Cap Hair", "Hoodie", "Shoulder Caps", "Shirt")] == \
    ["hat", "glasses", "hat", None, None, None, None]

scene = fresh()
arm = bpy.data.objects.new("April", bpy.data.armatures.new("April"))
scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
for name, head, tail in (("hip", (0, 0, 1), (0, 0, 1.4)), ("head", (0, 0, 1.5), (0, 0, 1.7)), ("hand.R", (-.3, 0, 1), (-.3, 0, .9))):
    bone = arm.data.edit_bones.new(name)
    bone.head, bone.tail = head, tail
    if name != "hip":
        bone.parent = arm.data.edit_bones["hip"]
bpy.ops.object.mode_set(mode="OBJECT")


def on(name, parts, bone):
    obj = boxes(name, parts, arm)
    bpy.context.view_layer.update()
    obj.parent_type, obj.parent_bone = "BONE", bone
    bpy.context.view_layer.update()
    obj.matrix_world = Matrix()
    return obj


hat = on("Hat", [((-.15, -.17, 1.68), (.15, .17, 1.69)), ((-.09, -.1, 1.69), (.09, .1, 1.8))], "head")
on("Cap on the hand", [((-.35, -.05, .8), (-.25, .05, .9))], "hand.R")                       # not on the head
on("Glasses", [((-.07, -.12, 1.6), (.07, -.1, 1.64)), ((0, 0, -3), (.01, .01, -2.9))], "head")    # a stray part far below
shirt = boxes("Shirt", [((-.2, -.1, 1), (.2, .1, 1.5))], arm)
bpy.context.view_layer.update()
home = [hat.matrix_world @ v.co for v in hat.data.vertices]
wardrobe = animation_wear.Wardrobe(scene, bpy.context.view_layer)
assert [one["name"] for one in wardrobe.about()] == ["Hat"] and wardrobe.about()[0]["kind"] == "hat", wardrobe.about()
assert sum(animation_wear.COPY in obj.keys() for obj in scene.objects) == 1
wardrobe.choose()
piece = wardrobe.pieces["April", "Hat"]
assert hat.hide_viewport is False and piece.copies[0].hide_viewport


def cue(ident, start, do, **more):
    return Some(id=ident, start=start, duration=2.0, enabled=True, kind="gesture", live={"gesture": "wear", "face": -math.pi / 2, "wear": {"piece": "Hat", "do": do, "hand": "r", **more}})


place = [1.0, -1.0, 0.75]
cues = [cue("a", 0.0, "off"), cue("no", 3.0, "off"), cue("b", 4.0, "down", place=place), cue("c", 8.0, "back", place=place), cue("d", 13.0, "on")]
one = Some(preview=Some(rig=arm, height=1.7, roles={"hand_r": arm.pose.bones["hand.R"]}), take=Some(cues=cues, pose={}), doll=Some(serial=1), duration=20.0,
           body=lambda time: (None, Some(acts=tuple((c.id, c.start) for c in cues))), _samples=[None] * 5 + [(0, -1, 0)])
one.wears = Wears(one)
assert [(when, do) for when, do, _ in one.wears.plan("Hat")] == [(0.0, "off"), (4.0, "down"), (8.0, "back")], "only what can be done then"


def pose(_, time):
    arm.pose.bones["hand.R"].location = (0.05 * time, 0.1, 0.03 * time)
    arm.pose.bones["head"].rotation_mode = "XYZ"
    arm.pose.bones["head"].rotation_euler = (0.02 * time, 0, 0)
    bpy.context.view_layer.update()


def at(time):
    pose(one, time)
    if wardrobe.show([one], time, pose):
        pose(one, time)
        assert not wardrobe.show([one], time, pose), "learned once"
    return wardrobe.states["April", "Hat"]["state"], [piece.copies[0].matrix_world @ v.co for v in piece.copies[0].data.vertices]


state, points = at(0.0)
assert state == "worn" and max((a - b).length for a, b in zip(points, home)) < 1e-5 and hat.hide_viewport
worn = arm.pose.bones["head"]
for time, wanted in ((1.0, "hand"), (3.5, "hand"), (6.0, "lies"), (7.9, "lies"), (10.0, "hand"), (12.5, "worn")):
    state, points = at(time)
    assert state == wanted, (time, state)
    if state == "lies":
        low, high = np.min(points, 0), np.max(points, 0)
        assert np.allclose((low[:2] + high[:2]) / 2, place[:2], atol=1e-4) and abs(low[2] - 0.75) < 1e-4, (low, high)
for took, free in ((.851, .849), (9.051, 9.049), (10.951, 10.949)):                         # it never jumps
    assert max((a - b).length for a, b in zip(at(took)[1], at(free)[1])) < 0.01, took
state, points = at(12.5)
turn = arm.matrix_world @ worn.matrix @ worn.bone.matrix_local.inverted()
assert max((a - turn @ b).length for a, b in zip(points, home)) < 1e-4, "on the head again, as it was"

undo = wardrobe.keyed([one], 1, 200, 30.0)
keys = piece.copies[0].animation_data.action
assert keys is not None and piece.copies[0].name in scene.objects
undo()
assert piece.copies[0].animation_data is None and not hat.hide_viewport and piece.copies[0].hide_viewport
print("WEAR OK")
