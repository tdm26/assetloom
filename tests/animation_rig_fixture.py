"""Run inside Blender by test_animation_rig: two arms with hands, named like Genesis 9 and like Genesis 8, with bone
rolls that differ from bone to bone. The rig controls must do the same on both whatever the local axes are."""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import animation_rig_controls  # noqa: E402

NAMES = {"g9": {"upperarm": "{s}_upperarm", "forearm": "{s}_forearm", "hand": "{s}_hand", "finger": "{s}_{f}{n}"},
         "g8": {"upperarm": "{s}ShldrBend", "forearm": "{s}ForearmBend", "hand": "{s}Hand", "finger": "{s}{F}{n}"}}


def build(kind, lowered):
    """Arms out to the sides, lowered by this angle (Genesis 8 stands with them lower), palms down."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    data = bpy.data.armatures.new(kind)
    rig = bpy.data.objects.new(kind, data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    names, roll = NAMES[kind], 0.0

    def bone(name, head, tail, parent=None):
        nonlocal roll
        made = data.edit_bones.new(name)
        made.head, made.tail, made.parent = head, tail, parent
        roll += 0.9
        made.roll = roll                    # every bone has other local axes
        return made

    root = bone("hip", (0, 0, 1.0), (0, 0, 1.2))
    for side, x in (("l", 1.0), ("r", -1.0)):
        out = Vector((x * math.cos(lowered), 0.0, -math.sin(lowered)))
        front = Vector((0, -1, 0))
        shoulder = Vector((x * 0.2, 0, 1.5))
        upper = bone(names["upperarm"].format(s=side), shoulder, shoulder + out * 0.3, root)
        fore = bone(names["forearm"].format(s=side), upper.tail, upper.tail + out * 0.25, upper)
        hand = bone(names["hand"].format(s=side), fore.tail, fore.tail + out * 0.08, fore)
        for index, finger in enumerate(("index", "mid", "ring", "pinky")):
            base = hand.tail + front * (0.03 - 0.02 * index)
            parent = hand
            for n in (1, 2, 3):
                parent = bone(names["finger"].format(s=side, f=finger, F=finger.title(), n=n),
                              base + out * 0.03 * (n - 1), base + out * 0.03 * n, parent)
        base = hand.head + front * 0.03
        parent = hand
        for n in (1, 2, 3):
            parent = bone(names["finger"].format(s=side, f="thumb", F="Thumb", n=n),
                          base + (out + front).normalized() * 0.025 * (n - 1), base + (out + front).normalized() * 0.025 * n, parent)
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def check(kind, lowered):
    rig = build(kind, lowered)
    controls = animation_rig_controls.Controls(rig, (0, -1, 0))
    layer = bpy.context.view_layer
    touched = []

    def pose(values):
        for bone in rig.pose.bones:
            bone.matrix_basis.identity()
        touched.clear()
        changed = controls.apply(values, lambda bone: touched.append(bone.name))
        layer.update()
        return changed

    def tip(joint, side):
        return controls.bone(joint, side).tail.copy()

    assert not pose({}) and not pose({"hands.grip.l": 0.0}) and not touched, kind
    for side in "lr":
        other = "r" if side == "l" else "l"
        pose({})
        open_tips = {f: tip(f + "3", side) for f in ("thumb", "index", "mid", "ring", "pinky")}
        far, wrist, hand_tip = tip("index3", other), controls.bone("hand", side).head.copy(), tip("hand", side)
        x = 1.0 if side == "l" else -1.0
        palm = Vector((-x * math.sin(lowered), 0.0, -math.cos(lowered)))       # the way the palm faces
        assert pose({f"hands.grip.{side}": 0.4}), kind
        for finger, before in open_tips.items():
            after = tip(finger + "3", side)
            assert (after - before).dot(palm) > 0.008, (kind, side, finger, "closes toward the palm", before, after)
        pose({f"hands.grip.{side}": 1.0})
        for finger, before in open_tips.items():
            assert (tip(finger + "3", side) - wrist).length < (before - wrist).length, (kind, side, finger)
        assert (tip("index3", other) - far).length < 1e-6, (kind, side, "the other hand stays")
        assert (tip("hand", side) - hand_tip).length < 1e-6, (kind, side, "only fingers move")
        assert all(name[0] == side for name in touched), (kind, side, touched)
        pose({f"hands.index.{side}": 1.0})
        assert (tip("index3", side) - open_tips["index"]).length > 0.03 and (tip("mid3", side) - open_tips["mid"]).length < 1e-6, kind
        pose({f"hands.spread.{side}": 1.0})
        wide = (tip("index3", side) - tip("pinky3", side)).length
        assert wide > (open_tips["index"] - open_tips["pinky"]).length + 0.005, (kind, side, "spread")
        pose({f"arms.elbow.{side}": 0.5})
        assert tip("hand", side).y < hand_tip.y - 0.1, (kind, side, "the elbow bends forward")
        pose({f"arms.raise.{side}": 0.5})
        assert tip("hand", side).z > hand_tip.z + 0.1, (kind, side, "the arm goes up")
        pose({f"arms.wrist.{side}": 1.0})
        assert (tip("hand", side) - hand_tip).dot(palm) > 0.02, (kind, side, "the wrist bends toward the palm")
    # a dial is added to what the animation does, and twice the value is twice the angle
    elbow = controls.bone("forearm", "l")
    pose({"arms.elbow.l": 0.25})
    quarter = elbow.matrix_basis.to_quaternion().angle
    pose({"arms.elbow.l": 0.5})
    assert abs(elbow.matrix_basis.to_quaternion().angle - 2 * quarter) < 1e-4 and abs(quarter - math.radians(35)) < 1e-4, kind
    # T-pose: arms level, whatever the animation had and however the rig stands at rest
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
    pose({})
    controls.bone("upperarm", "l").rotation_quaternion = (0.9, 0.3, 0.2, 0.1)
    controls.apply({"body.t_pose": 1.0}, lambda bone: None)
    layer.update()
    for side, x in (("l", 1.0), ("r", -1.0)):
        arm = controls.bone("upperarm", side)
        way = (arm.tail - arm.head).normalized()
        assert abs(way.z) < 1e-3 and way.x * x > 0.999, (kind, side, "level", way)
    assert controls.bones({"hands.index.l": 1.0}) == {controls.bone(f"index{n}", "l").name for n in (1, 2, 3)}, kind


check("g9", 0.0)
check("g8", math.radians(45))
print("RIG CONTROLS OK")
