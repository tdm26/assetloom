"""Run inside Blender by test_animation_rig: where things are held by their shape, and that a held thing goes into the
hand, the fingers close onto it without going through it, and it follows the hand."""
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_hold  # noqa: E402
import animation_rig_controls  # noqa: E402

source = (HERE.parent / "animation_rig_fixture.py").read_text(encoding="utf-8")
exec(source[source.index("NAMES = "):source.index("def check(")])         # build(kind, lowered)

rng = np.random.default_rng(1)


def box(low, high, count=1500):
    return rng.uniform(low, high, (count, 3))


def tube(radius, length, axis=2, count=1500, at=(0, 0, 0)):
    angle, along = rng.uniform(0, math.tau, count), rng.uniform(-length / 2, length / 2, count)
    points = np.stack([radius * np.cos(angle), radius * np.sin(angle), along], 1)
    return np.roll(points, axis - 2, 1) + np.array(at)


# by shape alone
pistol = animation_hold.grip(np.concatenate([box((-.12, -.02, 0), (.13, .02, .05)), box((-.11, -.018, -.11), (-.06, .018, 0))]))
assert pistol["kind"] == "pistol" and pistol["up"] @ (0, 0, 1) > 0.99 and pistol["out"] @ (1, 0, 0) > 0.99, pistol
assert -0.11 < pistol["origin"][0] < -0.06 and -0.09 < pistol["origin"][2] < -0.02, pistol      # on the grip, under the barrel
bottle = animation_hold.grip(tube(.035, .25))
assert bottle["kind"] == "handle" and np.abs(bottle["origin"]).max() < 0.01 and bottle["up"][2] > 0.99, bottle
hammer = animation_hold.grip(np.concatenate([tube(.014, .30, 0), box((.15, -.05, -.02), (.19, .05, .02))]))
assert hammer["kind"] == "handle" and hammer["origin"][0] < -0.03 and hammer["up"][0] > 0.99 and hammer["radius"] < 0.02, hammer
sword = animation_hold.grip(np.concatenate([tube(.015, .14, 2, at=(0, 0, -.45)), box((-.02, -.003, -.38), (.02, .003, .5)),
                                            box((-.08, -.01, -.39), (.08, .01, -.37))]), "handle")
assert sword["origin"][2] < -0.4 and sword["up"][2] > 0.99, sword                               # the hilt, blade at the thumb
hook = np.concatenate([box((-.08, -.012, .243), (.065, .012, .262), 500), box((-.05, -.012, .26), (-.03, .012, .345), 500),
                       box((.015, -.012, .26), (.035, .012, .345), 500), box((-.05, -.012, .325), (.035, .012, .345), 400)])
umbrella = animation_hold.grip(np.concatenate([tube(.034, .24, 2, at=(0, 0, .12)), hook]), "handle")
assert umbrella["radius"] < 0.04 and 0.1 < umbrella["origin"][2] < 0.22 and umbrella["up"][2] > 0.99, umbrella  # the body, hook up
wine = animation_hold.grip(np.concatenate([tube(.036, .18, 2, at=(0, 0, -.05)), tube(.013, .10, 2, at=(0, 0, .09))]), "handle")
assert wine["kind"] == "handle" and wine["radius"] > 0.03 and -0.09 < wine["origin"][2] < -0.01 and wine["up"][2] > 0.99, wine  # body, neck up
cup = animation_hold.grip(np.concatenate([tube(.045, .07, 2, at=(0, 0, .04)), box((-.08, -.08, 0), (.08, .08, .005))]), "handle")
assert cup["kind"] == "ball" and cup["radius"] < 0.06 and abs(np.cross(cup["up"], cup["out"])[2]) > 0.99, cup    # it lies on the palm
ball = rng.normal(size=(2000, 3))
assert animation_hold.grip(ball / np.linalg.norm(ball, axis=1)[:, None] * .105)["kind"] == "ball"
assert animation_hold.grip(box((-.075, -.035, -.004), (.075, .035, .004)))["kind"] == "panel"
try:
    animation_hold.grip(box((-1, -1, -1), (1, 1, 1)))
    raise AssertionError("a crate of two metres is not held in a hand")
except ValueError:
    pass
assert [animation_hold.named(name) for name in ("Water Gun", "iPhone 15", "Volleyball", "Beer Bottle", "Gothic Chair")] == \
    ["pistol", "panel", "ball", "handle", None]


class Preview:
    meshes = ()

    def __init__(self, rig):
        self.rig, self.scene, self.layer = rig, bpy.context.scene, bpy.context.view_layer
        self.forward, self._dials = Vector((0, -1, 0)), None


def thing(name, radius, length):
    root = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(root)
    made = bmesh.new()
    bmesh.ops.create_cone(made, cap_ends=True, segments=24, radius1=radius, radius2=radius, depth=length)
    mesh = bpy.data.meshes.new(name)
    made.to_mesh(mesh)
    made.free()
    part = bpy.data.objects.new(name + " part", mesh)
    bpy.context.scene.collection.objects.link(part)
    part.parent = root
    root.location = (2.0, 1.0, 0.1)
    bpy.context.view_layer.update()
    return root


for kind, lowered in (("g9", 0.0), ("g8", math.radians(45))):
    rig = build(kind, lowered)
    bpy.ops.object.mode_set(mode="EDIT")            # a head: ears and the corners of the mouth
    skull = rig.data.edit_bones.new("head")
    skull.head, skull.tail, skull.parent = (0.0, 0.0, 1.6), (0.0, 0.0, 1.78), rig.data.edit_bones["hip"]
    for side, x in (("l", 1.0), ("r", -1.0)):
        for name, head in ((("{s}_ear", "{s}Ear")[kind == "g8"], (x * 0.075, 0.0, 1.72)),
                           (("{s}_lipcorner", "{s}LipCorner")[kind == "g8"], (x * 0.025, -0.09, 1.66))):
            made = rig.data.edit_bones.new(name.format(s=side))
            made.head, made.tail, made.parent = head, (head[0], head[1] - 0.01, head[2]), skull
    bpy.ops.object.mode_set(mode="OBJECT")
    preview = Preview(rig)
    root = thing("Water Bottle", 0.02, 0.2)
    for side in "lr":
        hold, dials = animation_hold.take_hold(preview, root.name, side, None, {})
        controls = preview._dials
        assert all(bone.matrix_basis.to_quaternion().angle < 1e-5 for bone in rig.pose.bones), "the pose is left as it was"
        assert hold["kind"] == "handle" and hold["hand"] == side and len(hold["grip"]) == 16, hold
        assert dials[f"hands.own.{side}"] == 1.0 and all(0.1 < dials[f"hands.{finger}.{side}"] <= 1.0
                                                           for finger in ("index", "middle", "ring", "pinky")), (kind, side, dials)
        controls.apply(dials, lambda bone: None)
        bpy.context.view_layer.update()
        assert animation_hold.follow(preview, {root.name: hold})
        hand = animation_hold.Hand(rig, controls, side)
        middle = root.matrix_world.translation.copy()
        off = middle - hand.middle
        axis = (root.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
        assert 0.015 < off.dot(hand.palm) < 0.05, (kind, side, "in front of the palm", off.dot(hand.palm))
        assert abs(axis.dot(hand.across)) > 0.99, (kind, side, "across the palm")
        for finger in ("index", "mid", "ring", "pinky"):                # closed around it, and not through it
            tip = rig.matrix_world @ controls.bone(finger + "3", side).tail - middle
            away = (tip - axis * tip.dot(axis)).length
            assert 0.02 - 1e-3 < away < 0.05, (kind, side, finger, away)
        # the hand moves: the thing goes along
        arm = controls.bone("forearm", side)
        arm.rotation_mode = "XYZ"
        arm.rotation_euler = (0.4, 0.3, -0.5)
        bpy.context.view_layer.update()
        assert animation_hold.follow(preview, {root.name: hold})
        again = animation_hold.Hand(rig, controls, side)
        assert ((root.matrix_world.translation - again.middle) - (again.matrix.to_3x3() @ hand.matrix.to_3x3().inverted() @ off)).length < 1e-4
        for bone in rig.pose.bones:
            bone.matrix_basis.identity()
        bpy.context.view_layer.update()
        # held up to look at: its middle comes in front of the face, below the chin, and out of the head
        preview.undialled = {name: rig.pose.bones[name].matrix_basis.copy() for name in controls.bones(dials)}
        controls.apply(dials, lambda bone: None)
        bpy.context.view_layer.update()
        seen, away, stay, top = animation_hold.lift(preview, root.name, hold, "eyes", dials)
        for bone in rig.pose.bones:
            bone.matrix_basis.identity()
        controls.apply({**dials, **seen}, lambda bone: None)
        bpy.context.view_layer.update()
        assert animation_hold.follow(preview, {root.name: hold})
        ear, mouth, middle, radius = animation_hold._head(preview, controls, side)
        spot = animation_hold._head(preview, controls, side, "eyes")
        assert away < 0.09 and (root.matrix_world @ Vector(top[:3]) - spot).length < 0.1, (kind, side, "eyes", away)
        assert (spot - middle).length > 1.5 * radius and spot.z < mouth.z, (kind, side, "eyes")
        # it goes with where the head is, turned like the neck: the head itself turns to the thing
        bone = rig.pose.bones["head"]
        frame = animation_hold._sees(bone, "eyes")
        assert len(top) == 19 and (frame.translation - bone.matrix.translation).length < 1e-6
        assert bone.parent is None or (frame.to_3x3() - bone.parent.matrix.to_3x3()).row[0].length < 1e-6
        assert animation_hold._sees(bone, "ear") == bone.matrix
        for bone in rig.pose.bones:
            bone.matrix_basis.identity()
        bpy.context.view_layer.update()
        # it goes to the mouth and to the ear: the dials are found from the arm without its dials, not on top of them
        for where in ("mouth", "ear"):
            preview.undialled = {name: rig.pose.bones[name].matrix_basis.copy() for name in controls.bones(dials)}
            controls.apply(dials, lambda bone: None)
            bpy.context.view_layer.update()
            posed = {bone.name: bone.matrix_basis.copy() for bone in rig.pose.bones}
            lifted, away, stay, top = animation_hold.lift(preview, root.name, hold, where, dials)
            assert animation_hold.stays({"x": {**hold, "at": where, "arm": stay}}).keys() == stay.keys() and stay, stay
            sips = {"x": {**hold, "sips": [[1.0, 3.2]], "sip": {"dials": lifted, "arm": stay}}}
            assert not animation_hold.stays(sips, 0.9) and not animation_hold.stays(sips) and not animation_hold.stays(sips, 3.3)
            assert all(part == 1.0 for _, part in animation_hold.stays(sips, 2.0).values())
            assert all(abs(part - 0.5) < 1e-6 for _, part in animation_hold.stays(sips, 1.3).values())
            assert all(max(abs(v) for row in (bone.matrix_basis - posed[bone.name]) for v in row) < 1e-5
                       for bone in rig.pose.bones), "the pose is left as it was"
            assert away < 0.09 and set(lifted) <= {f"{dial}.{side}" for dial, _, _ in animation_hold._LIFT_DIALS}, (kind, side, where, away)
            for bone in rig.pose.bones:
                bone.matrix_basis.identity()
            controls.apply({**dials, **lifted}, lambda bone: None)
            bpy.context.view_layer.update()
            assert animation_hold.follow(preview, {root.name: hold})
            ear, mouth, middle, radius = animation_hold._head(preview, controls, side)
            ends = [root.matrix_world @ Vector((0, 0, z)) for z in (-0.1, 0.1)]
            assert min((end - (mouth if where == "mouth" else ear)).length for end in ends) < 0.12, (kind, side, where)
            assert min((end - middle).length for end in ends) > radius - 0.025, (kind, side, where, "not in the head")
            # the head moves: the upper arm turns after it, by how much of a sip it is
            found = animation_hold.stays({root.name: {**hold, "at": where, "arm": stay, "aim": top}})
            assert len(found.aims) == 1 and found.aims[0][3] == where
            for name in [bone.name for bone in rig.pose.bones if "ear" in bone.name.lower() or "lip" in bone.name.lower()]:
                rig.pose.bones[name].location = rig.pose.bones[name].bone.matrix_local.to_3x3().inverted() @ Vector((0.03, -0.04, 0.06))
            bpy.context.view_layer.update()
            grip_ = found.aims[0][1]

            def off():
                ear, mouth, _, _ = animation_hold._head(preview, controls, side)
                at = rig.matrix_world @ controls.bone("hand", side).matrix @ grip_ @ Vector(top[:3])
                return (at - (mouth if where == "mouth" else ear)).length
            before = off()
            preview._remember_pose = lambda bone: None
            assert animation_hold.aim(preview, found.aims) and off() < before - 0.03, (kind, side, where, before, off())
            assert off() < 0.02, (kind, side, where, off())
            for bone in rig.pose.bones:
                bone.matrix_basis.identity()
            controls.apply({**dials, **lifted}, lambda bone: None)
            bpy.context.view_layer.update()
            assert not animation_hold.aim(preview, [(*found.aims[0][:4], 0.0)])          # no sip now: nothing turns
            # with joints that have limits, as Genesis has them, the hand goes with the head itself: the head leans and
            # turns over a chest that stays, and the thing's end is at the ear or the mouth all the same
            assert len(top) == 19 and found.aims[0][5] is not None, top
            limits = []
            for joint, low, high in (("upperarm", -3.1, 3.1), ("forearm", -3.1, 3.1), ("hand", -3.1, 3.1)):
                limit = controls.bone(joint, side).constraints.new("LIMIT_ROTATION")
                limit.owner_space = "LOCAL"
                limit.use_limit_x = limit.use_limit_y = limit.use_limit_z = True
                limit.min_x = limit.min_y = limit.min_z = low
                limit.max_x = limit.max_y = limit.max_z = high
                limits.append((controls.bone(joint, side), limit))
            head = rig.pose.bones["head"]
            head.rotation_mode = "XYZ"
            for lean, turn, moved in ((0.0, 0.0, (0.0, 0.0, 0.0)), (0.45, 0.3, (0.04, 0.05, -0.06)), (-0.3, -0.4, (-0.03, 0.02, 0.05))):
                for bone in rig.pose.bones:
                    bone.matrix_basis.identity()
                controls.apply({**dials, **lifted}, lambda bone: None)
                head.rotation_euler, head.location = (lean, turn, 0.0), moved
                bpy.context.view_layer.update()
                before = off()
                assert lean or before < 0.02, (kind, side, where, lean, before)
                assert animation_hold.aim(preview, found.aims) and off() < 0.03, (kind, side, where, lean, before, off())
            half = [(*found.aims[0][:4], 0.5, found.aims[0][5])]       # half of a sip: half of the way
            for bone in rig.pose.bones:
                bone.matrix_basis.identity()
            controls.apply({**dials, **lifted}, lambda bone: None)
            head.rotation_euler, head.location = (0.45, 0.3, 0.0), (0.04, 0.05, -0.06)
            bpy.context.view_layer.update()
            before = off()
            assert animation_hold.aim(preview, half) and 0.25 * before < off() < 0.75 * before, (kind, side, where, before, off())
            for bone, limit in limits:
                bone.constraints.remove(limit)
            head.rotation_euler, head.location = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
            for bone in rig.pose.bones:
                bone.matrix_basis.identity()
            bpy.context.view_layer.update()
    # picked up by a cue: it comes into the hand by the same grip, as much as it is in the hand
    class Live:
        doll = True
        grips = {root.name: (Matrix([hold["grip"][i:i + 4] for i in (0, 4, 8, 12)]), {}, hold["hand"])}

        def __init__(self, part):
            self.part = part

        def in_hand(self, time):
            return [(root.name, self.part)] if self.part else []

        def hand_of(self, name, time=None):     # the hand that picked it up
            return hold["hand"]
    preview.meshes = ()
    there = rig.matrix_world @ controls.bone("hand", hold["hand"]).matrix @ Live.grips[root.name][0]
    root.matrix_world = Matrix.Translation((3.0, 0.0, 0.0))
    assert animation_hold.carried(preview, Live(0.0), 1.0) == [] and root.matrix_world.translation.x == 3.0
    assert animation_hold.carried(preview, Live(0.5), 1.0) == [root]
    assert abs((root.matrix_world.translation - there.translation.lerp(Vector((3.0, 0.0, 0.0)), 0.5)).length) < 1e-4
    assert animation_hold.carried(preview, Live(1.0), 1.0) == [root] and (root.matrix_world.translation - there.translation).length < 1e-5
    assert not animation_hold.follow(preview, {root.name: {**hold, "carried": True}})      # not held for good
    assert animation_hold.carried(preview, None, 1.0) == []
    try:
        animation_hold.lift(preview, root.name, {**hold, "hand": "x"}, "ear", {})
        raise AssertionError("no hand, no lift")
    except ValueError:
        pass
# two dials that turn one bone: the pose is the same whatever order they come in (a set's order changes from one start
# of AssetLoom to the next, and an arm that was set by a search must come out as it was found)
several = {"arms.elbow.r": 0.6, "arms.forearm.r": 0.8, "arms.forward.r": 0.4, "arms.twist.r": -0.5, "arms.raise.r": 0.3}
found = []
for order in (list(several), list(reversed(several))):
    for bone in rig.pose.bones:
        bone.matrix_basis.identity()
    controls.apply({dial: several[dial] for dial in order}, lambda bone: None)
    found.append({bone.name: bone.matrix_basis.copy() for bone in rig.pose.bones})
assert any(max(abs(v) for row in found[0][name] for v in row) > 0.1 for name in found[0])
assert all(max(abs(v) for row in found[0][name] - found[1][name] for v in row) < 1e-6 for name in found[0]), "the order of the dials"
# a joint's limit: inside it nothing changes, outside the nearer end counts, the short way round
free = Matrix.Rotation(0.5, 4, "X")
assert max(abs(v) for row in animation_hold._within(free, ("XYZ", [(-1.0, 1.0), None, None])) - free for v in row) < 1e-6
assert abs(animation_hold._within(Matrix.Rotation(1.4, 4, "X"), ("XYZ", [(-1.0, 1.0), None, None])).to_euler("XYZ").x - 1.0) < 1e-5
assert abs(animation_hold._within(Matrix.Rotation(-2.9, 4, "X"), ("XYZ", [(-0.7, 1.9), None, None])).to_euler("XYZ").x - 1.9) < 1e-5
# a thing that is thrown to somebody ends in the hand that is free
import animation_doll_rig  # noqa: E402
from types import SimpleNamespace  # noqa: E402
for carried, hand in (([], "r"), ([("Cup", 1.0)], "l"), ([("Cup", 0.2)], "r"), ([("Cup", 1.0), ("Left", 1.0)], "r")):
    catcher = SimpleNamespace(in_hand=lambda when, carried=carried: carried, hand_of=lambda name, when=None: "l" if name == "Left" else "r")
    assert animation_doll_rig.Performance.catches_with(catcher, 1.0) == hand, (carried, hand)
# a thing that is too big for one hand is picked up and carried between both
rigged, figure = animation_doll_rig.Performance, animation_doll_rig.doll


def picks(size, **more):
    return SimpleNamespace(id=f"pick{size}{more}", enabled=True, kind="rock",
                           live={"carry": True, "size": size, "place": [0.3, 0.0, 0.0], "thing": "Ball", **more})


ball, phone, left = picks(0.22), picks(0.07), picks(0.22, side="l")
me = SimpleNamespace(preview=SimpleNamespace(height=1.7), take=SimpleNamespace(cues=[ball]), meetings={},
                     _lets_go_at=lambda *asked: None, _wide=lambda name: None, raised=lambda name, time: 0.0)
assert rigged._both(me, ball)
me._wide = lambda name: (0.07, 0.07)                    # long, but thin where the hand goes around it: a bottle is for one hand
assert not rigged._both(me, picks(0.3))
me._wide = lambda name: (0.3, 0.3)                     # and a box that is wide both ways is for two, whatever its size says
assert rigged._both(me, ball)
# the shape says how wide: the second of the three sizes
stick = bpy.data.objects.new("StickRoot", None)
bpy.context.scene.collection.objects.link(stick)
shape = bpy.data.meshes.new("Stick")
shape.from_pydata([(x, y, z) for x in (-0.15, 0.15) for y in (-0.04, 0.04) for z in (-0.02, 0.02)], [],
                  [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)])
part = bpy.data.objects.new("Stick", shape)
bpy.context.scene.collection.objects.link(part)
part.parent = stick
bpy.context.view_layer.update()
sees = SimpleNamespace(_wides={}, preview=SimpleNamespace(scene=bpy.context.scene))
assert abs(rigged._wide(sees, "StickRoot")[1] - 0.08) < 1e-4 and abs(rigged._wide(sees, "StickRoot")[0] - 0.04) < 1e-4 and rigged._wide(sees, "Nothing there") is None
me._wide = lambda name: (0.074, 0.166)          # a cup on its saucer: thin enough to take at the rim
assert not rigged._both(me, ball)
me._wide = lambda name: (0.02, 0.45)            # a tray: both hands
assert rigged._both(me, ball)
me._wide = lambda name: None
for cues, cue in (([phone], phone), ([left], left), ([ball, phone], ball)):     # small, a named hand, the other hand busy
    me.take.cues = cues
    assert not rigged._both(me, cue), cue.live
me.take.cues = [ball]
stands = SimpleNamespace(joints=np.zeros((len(figure.INDEX), 3)))
stands.joints[figure.INDEX["upper_arm_r"]], stands.joints[figure.INDEX["upper_arm_l"]] = (0.0, -0.2, 1.4), (0.0, 0.2, 1.4)
ahead, grasp = np.array((1.0, 0.0, 0.0)), animation_doll_rig.GRASP
assert rigged._between(me, ball, 0.2, stands, None, 0.0, ahead) == {}            # not down at it yet
bends = SimpleNamespace(joints=stands.joints - (0.0, 0.0, 0.8))
down, carries = (rigged._between(me, ball, when, pose, None, 0.0, ahead) for when, pose in ((grasp, bends), (grasp + 2.0, stands)))
for hands, height in ((down, 0.11), (carries, 1.4 - 0.17 * 1.7)):
    assert set(hands) == {"r", "l"} and all(hands[side][4] == 1.0 for side in "rl")
    right, other = hands["r"][0], hands["l"][0]
    assert right[1] < 0.0 < other[1] and abs(right[1] + other[1]) < 1e-6          # one at each side of it
    assert abs((other[1] - right[1]) - (0.22 + 2 * 0.022 * 1.7)) < 1e-6 and abs(right[2] - height) < 1e-6, (right, other)
assert carries["r"][0][0] > 0.2                                                   # in front of the body
stands.tips = np.zeros((len(figure.TIPS), 3))
stands.tips[figure.TIPS.index("head")] = (0.0, 0.0, 1.7)
me.raised = lambda name, time: 1.0                                                # "holds it over the head": both arms take it up
over = rigged._between(me, ball, grasp + 2.0, stands, None, 0.0, ahead)
assert set(over) == {"r", "l"} and over["r"][0][1] < 0.0 < over["l"][0][1]        # still one hand at each side
assert all(over[side][0][2] > 1.7 for side in "rl") and abs(over["r"][0][0]) < 0.2, over["r"][0]   # above the head, not before the chest
assert over["r"][1][2] > 0.9                                                      # and the fingers point up
me.raised = lambda name, time: 0.0
me._lets_go_at = lambda *asked: grasp + 1.0
assert rigged._between(me, ball, grasp + 2.0, stands, None, 0.0, ahead) == {}    # dropped: the hands are free again
held = SimpleNamespace(joints=np.zeros((len(figure.INDEX), 3)), tips=np.zeros((len(figure.TIPS), 3)))
for side, y in (("r", -0.15), ("l", 0.15)):
    held.joints[figure.INDEX[f"hand_{side}"]] = (0.3, y, 1.1)
    held.tips[figure.TIPS.index(f"hand_{side}")] = (0.4, y, 1.1)
assert np.allclose(rigged._held_between(me, held, 0.22), (0.35, 0.0, 1.1))
# a big thing that is given: the other one takes it with both hands, under it first, then in front of its own body
giver = SimpleNamespace(duration=20.0, posed=lambda time: held, _held_between=lambda pose, size: rigged._held_between(None, pose, size),
                        _both=lambda cue: True)
meeting = SimpleNamespace(begin=5.0, partner=giver)
taker = SimpleNamespace(preview=SimpleNamespace(height=1.7), duration=20.0, _given=lambda: [(meeting, ball)], _both=lambda cue: True,
                        body=lambda time: (stands, SimpleNamespace(heading=math.pi)), _lets_go_at=lambda *asked: None)
taker.takes_big = lambda meeting, cue: rigged.takes_big(taker, meeting, cue)
taker.raised = lambda name, time: 0.0
assert rigged._taking(taker, 5.1) == {}                                         # they only just came together
reach, carry = (rigged._taking(taker, when) for when in (5.0 + animation_doll_rig.together.HAND_OVER, 8.0))
for hands in (reach, carry):
    assert set(hands) == {"r", "l"} and all(hands[side][4] == 1.0 for side in "rl")
assert all(np.linalg.norm(reach[side][0] - (0.35, 0.0, 1.1)) < 0.25 and reach[side][0][2] < 1.1 for side in "rl"), reach   # under it
assert abs(carry["r"][0][1] + carry["l"][0][1]) < 1e-6 and carry["r"][0][1] > 0.0 > carry["l"][0][1]   # it looks the other way
assert carry["r"][0][0] < -0.2 and abs(carry["r"][0][2] - (1.4 - 0.17 * 1.7)) < 1e-6                   # in front of its own chest
taker.raised = lambda name, time: 1.0                                             # and it can take it up over the head
high = rigged._taking(taker, 8.0)
assert all(high[side][0][2] > 1.7 for side in "rl") and high["r"][1][2] > 0.9 and abs(high["r"][0][0]) < 0.2, high["r"]
taker.raised = lambda name, time: 0.0
giver._both = lambda cue: False
assert rigged._taking(taker, 8.0) == {}                                         # a small thing goes from hand to hand as before
taker._lets_go_at = lambda *asked: 7.0
giver._both = lambda cue: True
assert rigged._taking(taker, 8.0) == {}                                         # thrown or put down: the hands are free
# the saved copy: a thing that rolls keeps its own keys for how it is turned
roller = bpy.data.objects.new("Roller", None)
bpy.context.scene.collection.objects.link(roller)
for frame in range(1, 6):
    roller.rotation_euler = (0.3 * frame, 0.0, 0.0)
    roller.keyframe_insert("rotation_euler", frame=frame)
nobody = SimpleNamespace(doll=object(), in_hand=lambda time: [], take=SimpleNamespace(cues=[picks(0.22, thing="Roller")]))
animation_hold.carried_keyed(bpy.context.scene, [(None, nobody)], 1, 5, 30, turning={"Roller"})
bpy.context.scene.frame_set(4)
assert abs(roller.rotation_euler.x - 1.2) < 1e-5, roller.rotation_euler.x
print("HOLD OK")
