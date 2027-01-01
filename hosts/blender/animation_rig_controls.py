"""Turns the bones of a rig as the rig controls of the Animation tab say (assetloom/animation_rig.py).

Every motion is worked out from the rest pose of the rig itself: which way a finger points, where the palm faces,
what is forward and up for the character. Nothing is assumed about the local axes of a bone, so the same dial does
the same on Genesis 3, 8, 8.1 and 9. A dial is added to what the animation does to the joint; zero leaves it alone.
"""
import importlib.util
import math
from pathlib import Path

from mathutils import Matrix, Quaternion, Vector

_library = None


def library():
    global _library
    if _library is None:
        path = Path(__file__).resolve().parents[2] / "assetloom" / "animation_rig.py"
        spec = importlib.util.spec_from_file_location("assetloom_animation_rig", path)
        _library = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_library)
    return _library


def _unit(vector):
    return vector.normalized() if vector.length > 1e-6 else None


class Controls:
    def __init__(self, rig, forward):
        self.rig = rig
        self.lower = {bone.name.lower(): bone.name for bone in rig.pose.bones}
        self.up = Vector((0, 0, 1))
        self.forward = _unit(Vector((forward[0], forward[1], 0.0))) or Vector((0, -1, 0))
        self.left = self.up.cross(self.forward)            # the character's own left
        self._axes, self._hands, self._driven = {}, {}, None

    def bone(self, joint, side):
        name = library().bone(self.lower, joint, side)
        return self.rig.pose.bones.get(name) if name else None

    def _hand(self, side):
        """(the way the palm faces, the way from the little finger to the index finger), in the rest pose."""
        if side not in self._hands:
            hand, index, pinky = (self.bone(joint, side) for joint in ("hand", "index1", "pinky1"))
            found = None
            if hand and index and pinky:
                base = hand.bone.head_local
                palm = _unit((index.bone.head_local - base).cross(pinky.bone.head_local - base))
                across = _unit(index.bone.head_local - pinky.bone.head_local)
                if palm and across:
                    found = (-palm if palm.z > 0 else palm, across)
            self._hands[side] = found
        return self._hands[side]

    def axis(self, joint, side, motion):
        """The axis this joint turns about for a motion, in its own rest frame, or None when it cannot be told."""
        key = (joint, side, motion)
        if key not in self._axes:
            self._axes[key] = self._axis(joint, side, motion)
        return self._axes[key]

    def _axis(self, joint, side, motion):
        bone = self.bone(joint, side)
        if bone is None:
            return None
        rest = bone.bone
        along = _unit(rest.tail_local - rest.head_local)
        mirror = -1.0 if side == "r" else 1.0
        out = self.left * mirror
        if motion in ("curl", "thumb", "spread", "palm", "side"):
            hand = self._hand(side)
            if hand is None:
                return None
            palm, across = hand
            if motion == "thumb":
                pinky = self.bone("pinky1", side)
                to = _unit(palm * 0.45 + (pinky.bone.head_local - rest.head_local).normalized() * 0.9)
            else:
                to = across if motion in ("spread", "side") else palm
            axis = along.cross(to)
        elif motion == "nod":
            axis = self.left
        elif motion == "turn":
            axis = self.up * mirror
        elif motion == "tilt":
            axis = self.forward * mirror
        elif motion == "twist":
            axis = along
        else:
            axis = along.cross({"up": self.up, "forward": self.forward, "back": -self.forward, "out": out}[motion])
        axis = _unit(axis)
        return (rest.matrix_local.to_3x3().inverted() @ axis).normalized() if axis else None

    def bones(self, values):
        """Names of the bones these dials turn."""
        lib, names = library(), set()
        for ident, value in values.items():
            if abs(value) < 1e-6:
                continue
            for joint, side, motion, _ in lib.joints(ident):
                if motion == "t":
                    names.update(bone.name for bone in self._free())
                elif motion == "own" and self.bone(joint, side) is None:
                    continue
                elif (bone := self.bone(joint, side)) is not None:
                    names.add(bone.name)
        return names

    def _free(self):
        """The bones a pose can set: not those that something else drives."""
        if self._driven is None:
            driven = set()
            data = self.rig.animation_data
            for curve in data.drivers if data else ():
                if curve.data_path.startswith('pose.bones["') and "rotation" in curve.data_path:
                    driven.add(curve.data_path[12:].split('"]', 1)[0])
            self._driven = [bone for bone in self.rig.pose.bones
                            if bone.name not in driven and "(" not in bone.name
                            and all(constraint.type.startswith("LIMIT_") for constraint in bone.constraints)]
        return self._driven

    def apply(self, values, remember):
        """Adds the dials to the pose the rig has now. `remember(bone)` is called before a bone is changed.
        Returns whether anything changed."""
        lib, turns, rest, own, moves = library(), {}, 0.0, {}, {}
        scale = max(self.rig.matrix_world.to_scale().x, 1e-6)
        for ident, value in sorted(values.items()):    # always in one order: two turns of one bone don't commute, and
            value = min(2.0, max(-2.0, float(value)))  # a pose that was found with these dials must come out the same
            if abs(value) < 1e-6:
                continue
            for joint, side, motion, degrees in lib.joints(ident):
                if motion == "t":
                    rest = max(rest, min(1.0, value))
                    continue
                if motion == "own":
                    if (bone := self.bone(joint, side)) is not None:
                        own[bone.name] = min(1.0, max(0.0, value))
                    continue
                if motion in ("lift", "wide", "fore"):  # the small bones of the face are moved, in millimetres
                    if (bone := self.bone(joint, side)) is not None:
                        way = {"lift": self.up, "fore": self.forward, "wide": self.left * (-1.0 if side == "r" else 1.0)}[motion]
                        moves[bone.name] = moves.get(bone.name, Vector()) + way * (degrees * value / 1000.0 / scale)
                    continue
                axis = self.axis(joint, side, motion)
                if axis is not None:
                    turns.setdefault(self.bone(joint, side).name, []).append((axis, math.radians(degrees * value)))
        if rest:
            self._t_pose(rest, remember)
        level = Quaternion()
        for name, weight in own.items():        # first: the other dials of a finger count from the open hand then
            bone = self.rig.pose.bones[name]
            remember(bone)
            place, turn, size = bone.matrix_basis.decompose()
            bone.matrix_basis = Matrix.LocRotScale(place, turn.slerp(level, weight), size)
        for name, parts in turns.items():
            bone = self.rig.pose.bones[name]
            remember(bone)
            place, turn, size = bone.matrix_basis.decompose()
            for axis, angle in parts:
                turn = turn @ Quaternion(axis, angle)
            bone.matrix_basis = Matrix.LocRotScale(place, turn, size)
        for name, move in moves.items():
            bone = self.rig.pose.bones[name]
            remember(bone)
            place, turn, size = bone.matrix_basis.decompose()
            bone.matrix_basis = Matrix.LocRotScale(place + bone.bone.matrix_local.to_3x3().inverted() @ move, turn, size)
        return bool(turns or rest or own or moves)

    def _t_pose(self, weight, remember):
        level = Quaternion()
        for bone in self._free():
            place, turn, size = bone.matrix_basis.decompose()
            if abs(turn.angle) > 1e-5:
                remember(bone)
                bone.matrix_basis = Matrix.LocRotScale(place, turn.slerp(level, weight), size)
        for side, out in (("l", self.left), ("r", -self.left)):
            bone = self.bone("upperarm", side)
            if bone is None:
                continue
            rest = bone.bone
            along = _unit(rest.tail_local - rest.head_local)
            axis = _unit(along.cross(out))
            if axis is None:
                continue
            remember(bone)
            place, turn, size = bone.matrix_basis.decompose()
            local = rest.matrix_local.to_3x3().inverted() @ axis
            bone.matrix_basis = Matrix.LocRotScale(place, turn @ Quaternion(local, along.angle(out) * weight), size)
