"""A jacket that a character takes off and puts on again.

It is shown by a copy on a few bones of its own: eight along each sleeve, two for the back, two for the fronts. The copy is
bound in the pose in which the jacket begins to come off, so nothing jumps. Then the fronts swing open around the armholes,
the sleeves slide down the arms while these go back, and one hand brings the jacket to the front, folded in half. Putting
it on is the same the other way round. Only jackets that are open in front, and only over something that covers the trunk.
"""
from contextlib import contextmanager
import math
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

NAMES = re.compile(r"\b(?:\w*jacket|blazer|cardigan|\w*coat|parka|anorak|puffer|windbreaker|bolero)\d*\b")
NOT = re.compile(r"\b(?:petticoat|waistcoat|button\w*|zip\w*|waistcoats?)\b")
COPY = "assetloom_worn_copy"
LONG = 4.2                                  # seconds: from worn to held in front
SLEEVE = 8
FLAT = 0.35                                 # cloth that lies somewhere falls together to this much
SIDES = (("l", 1.0), ("r", -1.0))           # and which way around the front of this side opens
UP = np.array((0.0, 0.0, 1.0))


def ease(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def is_jacket(*names):
    words = " ".join(re.sub(r"[_\W]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)) for name in names if name).lower()
    return bool(NAMES.search(words)) and not NOT.search(words)


def _presses(key, name):
    """Whether this shape key of animation_fit presses cloth under that piece. A second look at the fit makes a ".001"."""
    name = ("AssetLoom under " + name)[:60]
    return key == name or bool(re.fullmatch(re.escape(name) + r"\.\d{3}", key))


def _about(point, angle, axis=UP):
    """A turn around a line through a point, as 4x4."""
    made = np.eye(4)
    made[:3, :3] = np.array(Matrix.Rotation(angle, 3, Vector(axis)))
    made[:3, 3] = point - made[:3, :3] @ point
    return made


def _put(matrix, points):
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def _mix(a, b, share, about):
    """Between two placings: the turn on the short way, and the point `about` (as it was bound) in a line. Without such a
    point it would turn around the middle of the scene, and swing out wide for who stands far from there."""
    if share <= 0.0:
        return a
    if share >= 1.0:
        return b
    made = np.array(Matrix(a.tolist()).lerp(Matrix(b.tolist()), share))
    about = np.asarray(about, float)
    made[:3, 3] = (a[:3, :3] @ about + a[:3, 3]) * (1.0 - share) + (b[:3, :3] @ about + b[:3, 3]) * share - made[:3, :3] @ about
    return made


def _places(obj, graph):
    seen = obj.evaluated_get(graph)
    mesh = seen.data
    flat = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", flat)
    return _put(np.array(seen.matrix_world), flat.reshape(-1, 3))


@contextmanager
def _unsmoothed(objects):
    """With the points that the cloth itself has: smoothing is done after the bones."""
    off = [m for obj in objects for m in obj.modifiers if m.type == "SUBSURF" and m.show_viewport]
    for one in off:
        one.show_viewport = False
    bpy.context.view_layer.update()
    try:
        yield bpy.context.evaluated_depsgraph_get()
    finally:
        for one in off:
            one.show_viewport = True


class Line:
    """A line along an arm, rounded at the joints, that goes on ahead of the shoulder and, past the hand, downwards."""
    COUNT = 160

    def __init__(self, joints, roll):
        joints = [np.asarray(one, float) for one in joints]
        last = joints[-1] - joints[-2]
        joints.append(joints[-1] + last / np.linalg.norm(last) * 0.15 - UP * 1.1)
        long = [np.linalg.norm(b - a) for a, b in zip(joints, joints[1:])]
        knots = np.concatenate([[0.0], np.cumsum(long)])
        self.at, self.hand = np.linspace(-0.25, knots[-1], self.COUNT), float(knots[3])
        points = np.stack([np.interp(self.at, knots, [one[axis] for one in joints]) for axis in range(3)], 1)
        ahead = self.at < 0.0
        points[ahead] = joints[0] + self.at[ahead, None] * (joints[1] - joints[0]) / long[0]
        kernel = np.hanning(13)
        kernel /= kernel.sum()
        points[6:-6] = np.stack([np.convolve(points[:, axis], kernel, "valid") for axis in range(3)], 1)
        way = np.gradient(points, axis=0)
        way /= np.linalg.norm(way, axis=1)[:, None]
        over = np.empty_like(points)
        now = np.asarray(roll, float)
        for index, one in enumerate(way):
            now = now - one * (now @ one)
            now = now / max(1e-9, np.linalg.norm(now))
            over[index] = now
        self.points, self.way, self.over = points, way, over

    def frame(self, along):
        index = float(np.interp(along, self.at, np.arange(self.COUNT)))
        low = min(self.COUNT - 2, int(index))
        share = index - low
        point, way, over = ((one[low] * (1 - share) + one[low + 1] * share) for one in (self.points, self.way, self.over))
        way = way / np.linalg.norm(way)
        over = over - way * (over @ way)
        over /= np.linalg.norm(over)
        made = np.eye(4)
        made[:3, 0], made[:3, 1], made[:3, 2], made[:3, 3] = way, over, np.cross(way, over), point
        return made


class Coat:
    kind, long = "jacket", LONG
    soft = True                                 # cloth, see animation_wear.Piece for what is stiff
    GAP = 0.016                                 # between the skin and cloth that comes off
    anchor, flat = "back_l", FLAT               # the bone with the place that a hand holds, and how thick it is when it lies

    def __init__(self, rig, name, objects, bones):
        """`bones`: role -> name of a bone, for "chest" and the joints of both arms."""
        self.rig, self.name, self.objects, self.bones = rig, name, objects, bones
        self.bone, self.shown, self.bound, self.key, self.off = bones["head"], False, None, None, 0.0
        self.turn = np.eye(4)
        scene = bpy.context.scene
        data = bpy.data.armatures.new(f"{name} in the hand")
        self.frame = bpy.data.objects.new(f"{name} in the hand", data)
        self.frame[COPY] = name
        scene.collection.objects.link(self.frame)
        layer = bpy.context.view_layer
        before, chosen = layer.objects.active, [obj for obj in layer.objects if obj.select_get()]
        for obj in chosen:
            obj.select_set(False)
        layer.objects.active = self.frame
        bpy.ops.object.mode_set(mode="EDIT")
        self.names = self._names()
        for one in self.names:
            bone = data.edit_bones.new(one)
            bone.head, bone.tail = (0, 0, 0), (0, 0.05, 0)
        bpy.ops.object.mode_set(mode="OBJECT")
        self.frame.select_set(False)
        for obj in chosen:
            obj.select_set(True)
        layer.objects.active = before
        self.copies, self.filmed, self.keeps, self.near, self.film = [], False, [], 0.0, None
        for obj in objects:
            with _unsmoothed([obj]) as graph:
                mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
            copy = bpy.data.objects.new(f"{obj.name} in the hand", mesh)
            for key in obj.keys():
                if key.startswith("assetloom") and not isinstance(obj[key], bpy.types.ID) and key != "assetloom_pairs":
                    copy[key] = obj[key]
            copy[COPY] = obj.name
            copy.parent = self.frame            # so that it is pressed flat with it
            scene.collection.objects.link(copy)
            copy.vertex_groups.clear()
            for one in self.names:
                copy.vertex_groups.new(name=one)
            copy.modifiers.new("Armature", "ARMATURE").object = self.frame
            for smooth in [m for m in obj.modifiers if m.type == "SUBSURF" and m.show_viewport]:
                again = copy.modifiers.new("Subsurf", "SUBSURF")
                again.levels, again.render_levels = smooth.levels, smooth.render_levels
            self.copies.append(copy)
        self.rest = {bone: rig.matrix_world.to_3x3() @ rig.data.bones[bone].matrix_local.to_3x3() for bone in bones.values()}
        self.under = [key for obj in rig.children_recursive if obj.type == "MESH" and obj.data.shape_keys and obj not in objects
                      for key in obj.data.shape_keys.key_blocks if any(_presses(key.name, one.name) for one in objects)]
        self.pressed = [key.value for key in self.under]
        self.points = np.zeros((1, 3))

    def keep_out(self, body):
        """The cloth goes around the body on its way, not through it."""
        for copy in self.copies:
            keep = copy.modifiers.new("Around the body", "SHRINKWRAP")
            keep.target, keep.wrap_method, keep.wrap_mode, keep.offset = body, "NEAREST_SURFACEPOINT", "OUTSIDE", 0.0
            copy.modifiers.move(len(copy.modifiers) - 1, 1)
            self.keeps.append(keep)

    def _names(self):
        return [f"{part}_{side}" for side, _ in SIDES for part in ("back", "front", *(f"sleeve{k}" for k in range(SLEEVE)))]

    # ------------------------------------------------------------ how it is made
    def _joint(self, role, tail=False):
        bone = self.rig.pose.bones[self.bones[role]]
        return np.array(self.rig.matrix_world @ (bone.tail if tail else bone.head))

    def _line(self, side):
        arm = self.bones[f"upper_arm_{side}"]
        turn = (self.rig.matrix_world.to_3x3() @ self.rig.pose.bones[arm].matrix.to_3x3()) @ self.rest[arm].inverted()
        return Line([self._joint(f"{role}_{side}") for role in ("upper_arm", "forearm", "hand")] + [self._joint(f"hand_{side}", True)],
                    turn @ Vector(self.rolls[side]))

    def _chest(self):
        return np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones["chest"]].matrix)

    def bind(self, ahead):
        """In the pose of the rig as it is now."""
        hidden = [obj for obj in self.objects if obj.hide_viewport]
        for obj in hidden:
            obj.hide_viewport = False
        with _unsmoothed(self.objects) as graph:
            parts = [_places(obj, graph) for obj in self.objects]
        for obj in hidden:
            obj.hide_viewport = True
        ahead = np.array((ahead[0], ahead[1], 0.0)) / math.hypot(ahead[0], ahead[1])
        left = np.cross(UP, ahead)
        self.turn = _about(np.zeros(3), math.atan2(ahead[1], ahead[0]))        # so that cloth can get thinner from front to back
        joints = {side: self._joint(f"upper_arm_{side}") for side, _ in SIDES}
        self.rolls = {}
        for side, _ in SIDES:                   # the way ahead, in the directions of the arm as it was made
            arm = self.bones[f"upper_arm_{side}"]
            turn = (self.rig.matrix_world.to_3x3() @ self.rig.pose.bones[arm].matrix.to_3x3()) @ self.rest[arm].inverted()
            self.rolls[side] = tuple(turn.inverted() @ Vector(ahead))
        lines = {side: self._line(side) for side, _ in SIDES}
        middle = (joints["l"] + joints["r"]) / 2
        weights = self._weights(parts[0], middle, ahead, left, joints, lines)
        for copy, points, obj in zip(self.copies, parts, self.objects):
            copy.data.vertices.foreach_set("co", _put(np.linalg.inv(self.turn), points).ravel())
            if obj is self.objects[0]:
                own = weights
            else:                               # a button goes with the cloth under it, as one
                near = np.argsort(((parts[0] - points.mean(0)) ** 2).sum(1))[:6]
                own = np.repeat(weights[near].mean(0)[None], len(points), 0)
                if np.ptp(points, axis=0).max() > 0.15:         # lace, a lining, a belt: every point with the cloth next to it
                    tree = KDTree(len(parts[0]))
                    for number, point in enumerate(parts[0]):
                        tree.insert(point, number)
                    tree.balance()
                    own = weights[[tree.find(point)[1] for point in points]]
            for group, share in zip(copy.vertex_groups, own.T):
                group.remove(range(len(points)))
                for value in np.unique(np.round(share, 2)):
                    if value > 0.0:
                        group.add(np.flatnonzero(np.round(share, 2) == value).tolist(), float(value), "REPLACE")
            copy.data.update()
        cloth = parts[0]
        collar = self._grip_point(cloth, middle, ahead, left, weights)
        self.bound = {"middle": middle, "ahead": ahead, "left": left, "joints": joints, "collar": collar, "chest": self._chest(), "lines": lines,
                      "wide": float(np.linalg.norm(joints["l"] - joints["r"])), "points": cloth}
        self.sleeve = {side: [lines[side].frame(along).copy() for along in self.stops[side]] for side, _ in SIDES} if "sleeve0_l" in self.names else {}
        self.copy_side = weights.argmax(1)
        self._bound_more()
        self.points = np.array([collar])
        self.lain = self._flat()

    def _bound_more(self):
        pass

    def _grip_point(self, cloth, middle, ahead, left, weights):
        """The collar, in the middle of the back."""
        trunk = weights[:, [n for n, one in enumerate(self.names) if "sleeve" not in one]].sum(1) > 0.9
        back = trunk & (np.abs((cloth - middle) @ left) < 0.03) & ((cloth - middle) @ ahead < 0.03)
        spine = cloth[back] if back.any() else cloth[trunk]
        return spine[np.argmax(spine[:, 2])]

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        obj = self.objects[0]
        arms = {side: np.zeros(len(cloth)) for side, _ in SIDES}
        bones = {}
        for side, _ in SIDES:
            top = self.rig.data.bones[self.bones[f"upper_arm_{side}"]]
            for bone in (top, *top.children_recursive):
                bones[bone.name] = side
        index = {group.index: bones[group.name] for group in obj.vertex_groups if group.name in bones}
        for vertex in obj.data.vertices:
            for group in vertex.groups:
                if group.group in index:
                    arms[index[group.group]][vertex.index] += group.weight
        found = np.zeros((len(cloth), len(self.names)))
        place = {one: number for number, one in enumerate(self.names)}
        self.stops = {}
        across = (cloth - middle) @ left
        for side, sign in SIDES:
            share, line = np.clip(arms[side], 0.0, 1.0), lines[side]
            mine = share > 0.02
            away = ((cloth[mine][:, None, :] - line.points[None, ::2, :]) ** 2).sum(2)
            along = line.at[::2][np.argmin(np.where(line.at[::2] < line.hand + 0.1, away, 9.0), 1)]
            stops = np.linspace(0.0, max(0.2, float(np.percentile(along, 99)) if mine.any() else 0.5), SLEEVE)
            self.stops[side] = stops
            at = np.interp(along, stops, np.arange(SLEEVE))
            for k in range(SLEEVE):
                found[mine, place[f"sleeve{k}_{side}"]] = share[mine] * np.clip(1.0 - np.abs(at - k), 0.0, 1.0)
            trunk = np.clip(1.0 - arms["l"] - arms["r"], 0.0, 1.0)
            half = ease(0.5 + sign * across / 0.08)
            hinge = ((cloth - joints[side]) @ ahead)
            front = ease(hinge / 0.08)
            # the fronts do not meet: each goes wholly with its own side
            half = half * (1.0 - front) + (sign * across > 0.0) * front
            found[:, place[f"back_{side}"]] = trunk * half * (1.0 - front)
            found[:, place[f"front_{side}"]] = trunk * half * front
        return found / np.maximum(1e-9, found.sum(1))[:, None]

    # ------------------------------------------------------------ where its bones are
    def _folded(self, fold, open_):
        """The trunk in the pose of binding, folded in half around the middle of the back and with open fronts."""
        made = {}
        for side, sign in SIDES:
            back = _about(self.bound["collar"], -sign * fold)
            made[f"back_{side}"] = back
            made[f"front_{side}"] = back @ _about(self.bound["joints"][side], sign * open_)
        return made

    def _hanging(self, hand, face):
        """Held at the collar by a hand that is there, the fold towards `face` turned a little."""
        bound = self.bound
        turn = face - math.atan2(bound["ahead"][1], bound["ahead"][0])
        place = np.eye(4)
        place[:3, 3] = np.asarray(hand, float) - bound["collar"]
        place = place @ _about(bound["collar"], turn)
        made = {name: place @ one for name, one in self._folded(1.35, 0.25).items()}
        for side, _ in SIDES:
            top = _put(made[f"back_{side}"], bound["joints"][side][None])[0]
            roll = made[f"back_{side}"][:3, :3] @ bound["ahead"]
            stops = self.stops[side]
            line = Line([top, top - UP * 0.2, top - UP * 0.4, top - UP * 0.5], roll)
            for k in range(SLEEVE):
                made[f"sleeve{k}_{side}"] = line.frame(stops[k]) @ np.linalg.inv(self.sleeve[side][k])
        return made

    def _flat(self):
        """How it lies: as it hangs, laid over on its side. Its lowest point is at 0 and its middle above 0, 0; it looks along x."""
        hang = self._hanging((0.0, 0.0, 0.0), 0.0)
        over = np.array(Matrix.Rotation(math.pi / 2, 4, "X"))
        made = {name: over @ one for name, one in hang.items()}
        cloth = self.bent(made)
        move = np.eye(4)
        move[:3, 3] = (-(cloth[:, 0].max() + cloth[:, 0].min()) / 2, -(cloth[:, 1].max() + cloth[:, 1].min()) / 2, -cloth[:, 2].min())
        return {name: move @ one for name, one in made.items()}

    def bent(self, made):
        """The cloth with its bones there."""
        copy, found = self.copies[0], np.zeros_like(self.bound["points"])
        place = {group.index: made[group.name] for group in copy.vertex_groups}
        rows, bones, shares = [], [], []
        for vertex in copy.data.vertices:
            for group in vertex.groups:
                rows.append(vertex.index)
                bones.append(group.group)
                shares.append(group.weight)
        rows, bones, shares = np.array(rows), np.array(bones), np.array(shares)
        whole = np.bincount(rows, shares, len(found))
        for index, matrix in place.items():
            mine = bones == index
            found[rows[mine]] += _put(matrix, self.bound["points"][rows[mine]]) * (shares[mine] / whole[rows[mine]])[:, None]
        return found

    def lies(self, place, face):
        move = np.eye(4)
        move[:3, :3] = _about(np.zeros(3), face)[:3, :3]
        move[:3, 3] = place
        return {name: move @ one for name, one in self.lain.items()}

    def coming_off(self, tau, hand, face, side="r"):
        """`tau`: seconds from worn to held. `hand`: where the hand that gets it is, the one of this side."""
        bound = self.bound
        open_, slid = ease((tau - 0.55) / 0.8) * 1.15 + ease((tau - 1.5) / 0.9) * 0.35, ease((tau - 1.35) / 1.15)
        worn = self._chest() @ np.linalg.inv(bound["chest"])
        made, moved = {}, []
        for side, _ in SIDES:
            line = self._line(side)
            far = slid * (line.hand + 0.05)
            for k, along in enumerate(self.stops[side]):
                made[f"sleeve{k}_{side}"] = line.frame(along + far) @ np.linalg.inv(self.sleeve[side][k])
            moved.append(line.frame(0.02 + far)[:3, 3] - line.frame(0.02)[:3, 3])
        place = np.eye(4)
        place[:3, 3] = (moved[0] + moved[1]) / 2
        # off the back, so that it does not go through the hips
        place[:3, 3] -= bound["ahead"] @ worn[:3, :3].T * 0.05 * ease(slid * 2.0)
        for name, one in self._folded(0.0, open_).items():
            made[name] = place @ worn @ one
        share = float(ease((tau - 2.55) / 1.2))
        if share > 0.0:
            held = self._hanging(hand, face)
            made = {name: _mix(one, held[name], share, bound["collar"]) for name, one in made.items()}
        grip = float(ease((tau - 2.3) / 0.45))
        if grip > 0.0:                          # the hand that keeps it has it at the shoulder first, then at the collar
            at = bound["joints"][side] * (1.0 - share) + bound["collar"] * share
            move = np.eye(4)
            move[:3, 3] = (np.asarray(hand, float) - _put(made[f"back_{side}"], at[None])[0]) * grip
            made = {name: move @ one for name, one in made.items()}
        return made, float(slid)

    def set(self, made, off, flat=1.0, ground=0.0):
        """`off`: 0 worn, 1 off: what lies under it is no longer pressed. `flat`: pressed together towards this height."""
        self.frame.rotation_euler.z = math.atan2(self.turn[1, 0], self.turn[0, 0])
        self.frame.scale = 1.0, 1.0, flat       # of all bones together: one that is turned can't be pressed flat
        self.frame.location.z = ground * (1.0 - flat)
        rest = {bone.name: np.array(bone.matrix_local) for bone in self.frame.data.bones}
        back = np.linalg.inv(self.turn)
        for name, one in made.items():
            self.frame.pose.bones[name].matrix_basis = Matrix((np.linalg.inv(rest[name]) @ back @ one @ self.turn @ rest[name]).tolist())
        self.off = off
        for keep in self.keeps:
            keep.offset = self.GAP * self.near
        for key, value in zip(self.under, self.pressed):
            key.value = value * (1.0 - off)

    def between(self, made, other, share):
        """On the way from the one to the other, as between the hand and the floor."""
        return {name: _mix(one, other[name], share, self._held_at(name)) for name, one in made.items()}

    def _held_at(self, name):
        return self.bound["collar"]

    def put(self, wears, plan, time):
        made, off, flat, state, at = wears.coat(self, plan, time)
        if made is not None:
            self.set(made, off, *flat)
        return {**state, "at": [float(v) for v in at]}

    def show(self, used, force=False):
        if used == self.shown and not force:
            return False
        self.shown = used
        if not self.filmed:                     # then only the bones are needed, see Film
            for obj in self.objects:
                obj.hide_viewport = obj.hide_render = used
            for copy in self.copies:
                copy.hide_viewport = copy.hide_render = not used
        if not used:
            for key, value in zip(self.under, self.pressed):
                key.value = value
        return True

    def remove(self):
        for copy in self.copies:
            mesh = copy.data
            bpy.data.objects.remove(copy)
            bpy.data.meshes.remove(mesh)
        data = self.frame.data
        bpy.data.objects.remove(self.frame)
        bpy.data.armatures.remove(data)


class Film:
    """The keys of a jacket in the saved copy."""

    def __init__(self, coat):
        self.coat, self.changes, self.turns, self.had = coat, [], {}, {}
        self.cuts, self.begins, self.last = [], None, None      # see `cut`
        coat.film = self
        coat.filmed = True                      # no cloth while the keys are made: that takes most of the time of a frame
        for obj in (*coat.objects, *coat.copies):
            obj.hide_viewport = True
        for block in (coat.frame, *coat.objects, *coat.copies, *{key.id_data for key in coat.under}):
            self.had[block] = block.animation_data.action if block.animation_data else None

    def key(self, frame):
        coat, self.last = self.coat, frame
        self.begins = frame if self.begins is None else self.begins
        if not self.changes or self.changes[-1][1] != coat.shown:
            self.changes.append((frame, coat.shown))
        for bone in coat.frame.pose.bones:
            turn = bone.rotation_quaternion.copy()
            if bone.name in self.turns and turn.dot(self.turns[bone.name]) < 0:
                bone.rotation_quaternion = turn = -turn
            self.turns[bone.name] = turn
            bone.keyframe_insert("location", frame=frame)
            bone.keyframe_insert("rotation_quaternion", frame=frame)
            bone.keyframe_insert("scale", frame=frame)
        coat.frame.keyframe_insert("location", frame=frame)
        coat.frame.keyframe_insert("rotation_euler", frame=frame)
        coat.frame.keyframe_insert("scale", frame=frame)
        for key in coat.under:
            key.keyframe_insert("value", frame=frame)
        for keep in coat.keeps:
            keep.keyframe_insert("offset", frame=frame)

    def _used(self, frame):
        return next((used for when, used in reversed(self.changes) if when <= frame), False)

    def cut(self):
        """It comes off a second time, and is bound to its bones anew: what was filmed until now keeps the cloth as it was."""
        coat = self.coat
        if self.last is None or not any(used for when, used in self.changes if when >= self.begins or self._used(self.begins)):
            return
        frame = coat.frame.copy()               # has the keys from now on
        coat.frame.users_collection[0].objects.link(frame)
        twins = []
        for obj in coat.copies:
            twin = obj.copy()
            twin.data = obj.data.copy()
            twin.parent = frame
            for one in twin.modifiers:
                if one.type == "ARMATURE":
                    one.object = frame
            coat.frame.users_collection[0].objects.link(twin)
            twins.append(twin)
        for block in (coat.frame, *coat.copies):
            if block.animation_data:
                block.animation_data.action = None
        self.cuts.append((frame, twins, self.begins, self.last))
        self.begins, self.turns = self.last + 1, {}

    def finish(self):
        """When it is the jacket that is seen, and when its copy."""
        coat = self.coat
        coat.filmed, coat.film = False, None
        for obj, begins, ends in (*((obj, None, None) for obj in coat.objects), *((obj, self.begins, None) for obj in coat.copies),
                                  *((obj, begins, ends) for _, twins, begins, ends in self.cuts for obj in twins)):
            there = {frame for frame, _ in self.changes} | ({begins} if begins is not None else set()) | ({ends + 1} if ends is not None else set())
            for frame in sorted(there):
                used = self._used(frame)
                mine = begins is None or begins <= frame and (ends is None or frame <= ends)
                obj.hide_viewport = obj.hide_render = used if begins is None else not (used and mine)
                obj.keyframe_insert("hide_viewport", frame=frame)
                obj.keyframe_insert("hide_render", frame=frame)

    def undo(self):
        for frame, twins, _, _ in self.cuts:
            for obj in (*twins, frame):
                made, mesh = obj.animation_data.action if obj.animation_data else None, obj.data
                bpy.data.objects.remove(obj)
                if made is not None and made.users == 0:
                    bpy.data.actions.remove(made)
                if isinstance(mesh, bpy.types.Mesh):
                    bpy.data.meshes.remove(mesh)
        self.cuts = []
        for block, action in self.had.items():
            made = block.animation_data.action if block.animation_data else None
            if made is not None and made != action:
                block.animation_data.action = action
                if made.users == 0:
                    bpy.data.actions.remove(made)


# ------------------------------------------------------------ which ones are offered
def roles(rig):
    """The bones it needs, by name: {"head", "chest", "upper_arm_l", ...}, or None."""
    known = {"head": ("head",), "chest": ("spine4", "chestupper", "spine.003", "chest")}
    for side, long in (("l", "left"), ("r", "right")):
        known[f"upper_arm_{side}"] = (f"{side}_upperarm", f"{side}shldrbend", f"{side}shldr", f"upper_arm.{side}")
        known[f"forearm_{side}"] = (f"{side}_forearm", f"{side}forearmbend", f"{side}forearm", f"forearm.{side}")
        known[f"hand_{side}"] = (f"{side}_hand", f"{side}hand", f"hand.{side}")
    have = {bone.name.lower(): bone.name for bone in rig.data.bones}
    found = {role: next((have[name] for name in names if name in have), None) for role, names in known.items()}
    return None if None in found.values() else found


def why_not(rig, objects, bones, body, others, graph):
    """"" when this jacket can come off, else the reason."""
    cloth = _places(objects[0], graph)
    at = lambda role: np.array(rig.matrix_world @ rig.pose.bones[bones[role]].head)    # noqa: E731
    left = at("upper_arm_l") - at("upper_arm_r")
    left[2] = 0.0
    wide = np.linalg.norm(left)
    left /= wide
    ahead = np.cross(left, UP)
    middle = (at("upper_arm_l") + at("upper_arm_r")) / 2
    mesh = objects[0].evaluated_get(graph).data
    edges = np.empty(len(mesh.edges) * 2, int)
    mesh.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    across, depth = (cloth - middle) @ left, (cloth - middle) @ ahead
    low, high = cloth[:, 2].min() + 0.03, middle[2] - 0.08
    front = edges[(depth[edges].mean(1) > 0.02) & (np.abs(across[edges]).min(1) < 0.14)]
    heights, sides = cloth[front][:, :, 2], across[front]
    closed = levels = 0
    for level in np.arange(low, high, 0.03):    # at each height: is there a gap somewhere near the middle?
        here = (heights.min(1) < level + 0.012) & (heights.max(1) > level - 0.012)
        if not here.any():
            continue
        levels, end, gap = levels + 1, None, 0.0
        for a, b in sorted(zip(sides[here].min(1), sides[here].max(1))):
            if end is not None and a > end and abs((a + end) / 2) < 0.1:
                gap = max(gap, a - end)
            end = b if end is None else max(end, b)
        closed += gap < 0.006 and end is not None and end > 0.0 and sides[here].min() < 0.0
    if not levels or closed > 0.25 * levels:
        return "is closed in front"
    if body is None:
        return "has no body under it that AssetLoom knows"
    skin = body.evaluated_get(graph).data
    trunk = {rig.data.bones[bones["chest"]].name, *(bone.name for bone in rig.data.bones[bones["chest"]].parent_recursive)}
    trunk |= {name for name in (bone.name for bone in rig.data.bones) if "pectoral" in name.lower() or "chest" in name.lower() or "abdomen" in name.lower()}
    groups = {group.index for group in body.vertex_groups if group.name in trunk}
    points, normals = _places(body, graph), np.empty(len(skin.vertices) * 3)
    skin.vertices.foreach_get("normal", normals)
    normals = normals.reshape(-1, 3) @ np.array(body.matrix_world.to_3x3()).T
    hips = at("upper_arm_l")[2] - 1.1 * wide
    picked = [v.index for v in body.data.vertices if v.index < len(points) and hips < points[v.index][2] < middle[2] - 0.10 and
              sum(g.weight for g in v.groups if g.group in groups) > 0.6][::12]
    trees = []
    for obj in others:
        mesh = obj.evaluated_get(graph).data
        trees.append(BVHTree.FromPolygons([Vector(p) for p in _places(obj, graph)], [tuple(p.vertices) for p in mesh.polygons]))
    hit = sum(any(tree.ray_cast(Vector(points[k] - normals[k] * 0.02), Vector(normals[k]), 0.14)[0] is not None for tree in trees) for k in picked)
    if not picked or hit < 0.9 * len(picked):
        return "has nothing under it that covers the body"
    return ""
