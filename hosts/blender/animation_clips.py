"""Slot-aware playback of compatible Actions as continuations and temporary reactions."""
from __future__ import annotations

from dataclasses import dataclass
import math

import bpy
from mathutils import Euler, Quaternion, Vector


_TRANSFORMS = {"location", "scale", "rotation_euler", "rotation_quaternion", "rotation_axis_angle"}
ROTATION_PROPERTY = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}
TURN = "@turn"          # in the offsets of a continuation: ((location path, rotation path), turn around the vertical)


def transform_state(owner):
    rotation = ROTATION_PROPERTY.get(owner.rotation_mode, "rotation_euler")
    return tuple((name, tuple(getattr(owner, name))) for name in ("location", rotation, "scale"))


def restore_transform(owner, state):
    for name, value in state:
        setattr(owner, name, value)


def action_curves(action, slot):
    if action is None or slot is None:
        return
    for layer in action.layers:
        for strip in layer.strips:
            if strip.type == "KEYFRAME":
                bag = strip.channelbag(slot)
                if bag is not None:
                    yield from bag.fcurves


def _mode_property(owner, prop):
    if not prop.startswith("rotation_"):
        return True
    return prop == ROTATION_PROPERTY.get(owner.rotation_mode, "rotation_euler")


def _ease(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3.0 - 2.0 * value)


def _position(spec, time):
    elapsed = max(0.0, time - spec["clock_start"])
    mix = _ease(elapsed / min(0.28, spec["duration"] / 2.0))
    fraction = min(1.0, elapsed / spec["duration"])
    return spec["first"] + (spec["last"] - spec["first"]) * fraction, mix


@dataclass
class TransformChannel:
    owner: object
    prop: str
    curves: dict
    root_location: bool
    carrier: bool
    upper_body: bool

    def values(self, frame, base, offsets=(), turn=None):
        """`turn`: the clip is turned by this much around the vertical, where it goes on from somebody who faces another way."""
        values = list(base)
        for index, curve in self.curves.items():
            values[index] = curve.evaluate(frame)
        if turn is not None and self.prop == "location" and len(self.curves) == 3:
            values = list(turn @ Vector(values))
        if offsets:
            for index in self.curves:
                values[index] += offsets[index]
        return values

    def orientation(self, value):
        if self.prop == "rotation_quaternion":
            return Quaternion(value).normalized()
        if self.prop == "rotation_axis_angle":
            return Quaternion(value[1:], value[0])
        return Euler(value, self.owner.rotation_mode).to_quaternion()

    def apply(self, frame, mix, offsets=(), relative_to=None, turn=None):
        base = getattr(self.owner, self.prop)
        initial, reference = relative_to if relative_to is not None else (None, base)
        target = self.values(frame, reference, offsets, turn)
        if not self.prop.startswith("rotation_"):
            setattr(self.owner, self.prop, [a + (b - a) * mix for a, b in zip(base, target)])
            return
        current = self.orientation(base)
        destination = self.orientation(target)
        if turn is not None:
            destination = turn @ destination
        if initial is not None:
            destination = current @ initial.inverted() @ destination
        value = current.slerp(destination, mix)
        if self.prop == "rotation_euler":
            value = value.to_euler(base.order, base)
        elif self.prop == "rotation_axis_angle":
            direction, angle = value.to_axis_angle()
            value = (angle, *direction)
        setattr(self.owner, self.prop, value)


@dataclass
class MotionSource:
    action: str
    slot: str
    first: float
    last: float
    channels: dict[str, TransformChannel]

    def description(self):
        return {"action": self.action, "slot": self.slot, "first": self.first, "last": self.last}


@dataclass
class ReactionAnchor:
    spaces: dict
    rotations: dict
    travel: dict


class ClipPlayer:
    def __init__(self, rig, root, pelvis, upper_controls):
        self.rig = rig
        self.sources = {}
        self.anchors = {}
        self.reaction_anchors = {}
        animated = rig.animation_data
        current = (animated.action, animated.action_slot) if animated else (None, None)
        driven = {(item.data_path, item.array_index) for item in animated.drivers} if animated else set()
        root_locations = {"location", *(bone.path_from_id("location") for bone in (root, pelvis) if bone)}
        carriers = {"", root.path_from_id()} if root else {""}
        for action in sorted(bpy.data.actions, key=lambda candidate: candidate.name.casefold()):
            if action.get("ams_temporary"):
                continue
            for slot in action.slots:
                if slot.target_id_type != "OBJECT":
                    continue
                named_for_rig = slot.name_display == rig.name or (action, slot) == current or rig in slot.users()
                if len(action.slots) > 1 and not named_for_rig:
                    continue
                channels = {}
                first, last = float("inf"), float("-inf")
                paired_bone = False
                for curve in action_curves(action, slot):
                    path = curve.data_path
                    owner_path, separator, prop = path.rpartition(".")
                    if (prop not in _TRANSFORMS or curve.mute or (path, curve.array_index) in driven
                            or (separator and not owner_path.startswith('pose.bones['))):
                        continue
                    try:
                        owner = rig.path_resolve(owner_path) if owner_path else rig
                    except (ValueError, KeyError):
                        continue
                    if not _mode_property(owner, prop) or not 0 <= curve.array_index < len(getattr(owner, prop)):
                        continue
                    upper = bool(owner_path) and owner.name in upper_controls
                    pair = channels.setdefault(path, TransformChannel(owner, prop, {}, path in root_locations,
                                                                      owner_path in carriers, upper))
                    pair.curves[curve.array_index] = curve
                    start, end = curve.range()
                    first, last = min(first, start), max(last, end)
                    paired_bone |= bool(owner_path)
                if paired_bone and last > first:
                    entry = MotionSource(action.name, slot.identifier, first, last, channels)
                    self.sources[(entry.action, entry.slot)] = entry

    def available(self):
        return [item.description() for item in self.sources.values()]

    @staticmethod
    def _key(spec):
        return tuple(spec[name] for name in ("id", "action", "slot", "first", "last", "clock_start", "duration", "anchor"))

    @staticmethod
    def _turn_of(offsets, path):
        turned = offsets.get(TURN) if offsets else None
        return turned[1] if turned and path in turned[0] else None

    def _facing(self, source, spec, prepared):
        """((location path, rotation path), turn): what moves the character over the ground in this clip, and by how much
        the clip has to be turned around the vertical so that it goes on the way the character faces at that moment."""
        best = None
        for path, channel in source.channels.items():
            if not channel.root_location or len(channel.curves) != 3:
                continue
            rotation = channel.owner.path_from_id(ROTATION_PROPERTY.get(channel.owner.rotation_mode, "rotation_euler"))
            if rotation not in source.channels:
                continue
            zero = (0.0, 0.0, 0.0)
            far = (Vector(channel.values(spec["last"], zero)) - Vector(channel.values(spec["first"], zero))).length
            if best is None or far > best[0]:
                best = far, path, rotation
        if best is None:
            return None
        _, path, rotation = best
        turning = source.channels[rotation]
        base = tuple(getattr(turning.owner, turning.prop))
        current = turning.orientation(base)
        for previous, active, previous_offsets in prepared:
            if rotation in active.channels:
                frame, mix = _position(previous, spec["clock_start"])
                channel = active.channels[rotation]
                target = channel.orientation(channel.values(frame, base))
                earlier = self._turn_of(previous_offsets, rotation)
                current = current.slerp(earlier @ target if earlier is not None else target, mix)
        first = turning.orientation(turning.values(spec["first"], base))
        up = self._translation_space(turning.owner).inverted_safe() @ Vector((0.0, 0.0, 1.0))
        if up.length_squared < 1e-12:
            return None
        up.normalize()
        between = current @ first.inverted()
        along = Vector(between[1:]).dot(up)
        size = math.hypot(between.w, along)
        if size < 1e-6:
            return None
        turn = Quaternion((between.w / size, *(up * (along / size))))
        return ((path, rotation), turn) if abs(turn.angle) > 0.01 else None

    def _prepare_continuations(self, specifications, set_source_frame):
        prepared = []
        signature = []
        for spec in specifications:
            source = self.sources.get((spec["action"], spec["slot"]))
            if source is None:
                continue
            signature.append(self._key(spec))
            identity = tuple(signature)
            if identity not in self.anchors:
                set_source_frame(spec["anchor"])
                offsets = {}
                facing = self._facing(source, spec, prepared)
                if facing is not None:
                    offsets[TURN] = facing
                for path, channel in source.channels.items():
                    if not channel.root_location:
                        continue
                    base = list(getattr(channel.owner, channel.prop))
                    for previous, active, previous_offsets in prepared:
                        if path in active.channels:
                            frame, mix = _position(previous, spec["clock_start"])
                            target = active.channels[path].values(frame, base, previous_offsets.get(path, ()),
                                                                  self._turn_of(previous_offsets, path))
                            base = [a + (b - a) * mix for a, b in zip(base, target)]
                    offsets[path] = tuple(a - b for a, b in zip(base, channel.values(spec["first"], base, (), self._turn_of(offsets, path))))
                if len(self.anchors) >= 256:
                    self.anchors.clear()
                self.anchors[identity] = offsets
            prepared.append((spec, source, self.anchors[identity]))
        return prepared

    def _translation_space(self, owner):
        if owner == self.rig:
            rest = owner.matrix_world @ owner.matrix_basis.inverted_safe()
        else:
            rest = self.rig.matrix_world @ owner.matrix @ owner.matrix_basis.inverted_safe()
        return rest.to_3x3()

    def _reaction_anchor(self, spec, source, earlier, set_source_frame, refresh):
        identity = self._key(spec), tuple(self._key(item[0]) for item in earlier)
        cached = self.reaction_anchors.get(identity)
        if cached is not None:
            return cached
        set_source_frame(spec["anchor"])
        saved = {}

        def remember(owner):
            if owner not in saved:
                saved[owner] = transform_state(owner)

        try:
            if self._apply_continuations(earlier, spec["clock_start"], remember):
                refresh()
            spaces, rotations, travel = {}, {}, {}
            for path, channel in source.channels.items():
                if channel.carrier and channel.prop.startswith("rotation_"):
                    reference = tuple(getattr(channel.owner, channel.prop))
                    initial = channel.orientation(channel.values(spec["first"], reference))
                    rotations[path] = initial, reference
            for path, channel in source.channels.items():
                if not channel.root_location:
                    continue
                owner = channel.owner
                space = self._translation_space(owner)
                rotation = ROTATION_PROPERTY.get(owner.rotation_mode, "rotation_euler")
                start = rotations.get(owner.path_from_id(rotation))
                if start is not None:
                    current = source.channels[owner.path_from_id(rotation)].orientation(start[1])
                    space = space @ (current @ start[0].inverted()).to_matrix()
                spaces[path] = space
                if channel.carrier:
                    base = (0.0, 0.0, 0.0)
                    delta = space @ (Vector(channel.values(spec["last"], base)) - Vector(channel.values(spec["first"], base)))
                    delta.z = 0.0
                    if delta.length_squared > 1e-18:
                        travel[path] = delta
        finally:
            for owner, state in saved.items():
                restore_transform(owner, state)
            if saved:
                refresh()
        if len(self.reaction_anchors) >= 256:
            self.reaction_anchors.clear()
        anchor = ReactionAnchor(spaces, rotations, travel)
        self.reaction_anchors[identity] = anchor
        return anchor

    def prepare(self, specifications, set_source_frame, refresh):
        continuations = self._prepare_continuations((spec for spec in specifications if "reaction" not in spec), set_source_frame)
        reactions = []
        for spec in specifications:
            if "reaction" not in spec:
                continue
            source = self.sources.get((spec["action"], spec["slot"]))
            if source is None:
                continue
            if spec["reaction"].get("upper_body"):
                reactions.append((spec, source, ReactionAnchor({}, {}, {})))
                continue
            earlier = [entry for entry in continuations if entry[0]["start"] <= spec["start"]]
            anchor = self._reaction_anchor(spec, source, earlier, set_source_frame, refresh)
            reactions.append((spec, source, anchor))
        return continuations, reactions

    @staticmethod
    def _apply_continuations(prepared, time, remember):
        changed = False
        for spec, source, offsets in prepared:
            frame, mix = _position(spec, time)
            if mix <= 0.0:
                continue
            for path, channel in source.channels.items():
                remember(channel.owner)
                channel.apply(frame, mix, offsets.get(path, ()), turn=ClipPlayer._turn_of(offsets, path))
            changed = True
        return changed

    def _apply_reaction(self, spec, source, anchor, remember):
        elapsed = spec["reaction"]["elapsed"]
        duration = spec["duration"]
        transition = min(0.28, duration / 3.0)
        enter, remain = _ease(elapsed / transition), _ease((duration - elapsed) / transition)
        weight = enter * remain
        frame = spec["first"] + (spec["last"] - spec["first"]) * min(1.0, elapsed / duration)
        keep = spec["reaction"]["keep_travel"]
        upper = spec["reaction"].get("upper_body", False)
        changed = False
        for path, channel in source.channels.items():
            if upper and not channel.upper_body:
                continue
            if channel.root_location:
                travel = Vector()
                if weight > 0.0:
                    initial = Vector(channel.values(spec["first"], (0.0, 0.0, 0.0)))
                    travel = (anchor.spaces[path] @ (Vector(channel.values(frame, initial)) - initial)) * weight
                if keep and path in anchor.travel and remain < 1.0:
                    travel += anchor.travel[path] * (enter * (1.0 - remain))
                if travel.length_squared > 1e-18:
                    self._move_in_world(channel.owner, travel, remember)
                    changed = True
            elif weight > 0.0:
                remember(channel.owner)
                channel.apply(frame, weight, relative_to=anchor.rotations.get(path))
                changed = True
        return changed

    def _move_in_world(self, owner, travel, remember):
        remember(owner)
        owner.location = owner.location + self._translation_space(owner).inverted_safe() @ travel

    def apply(self, prepared, time, remember, refresh):
        continuations, reactions = prepared
        changed = self._apply_continuations(continuations, time, remember)
        pending = changed
        live, carried = [], {}
        for spec, source, anchor in reactions:
            if spec["reaction"]["elapsed"] < spec["duration"]:
                live.append((spec, source, anchor))
            elif spec["reaction"]["keep_travel"]:
                for path, travel in anchor.travel.items():
                    owner = source.channels[path].owner
                    carried.setdefault(owner, Vector())
                    carried[owner] += travel
        if carried:
            if pending:
                refresh()
            for owner, travel in carried.items():
                self._move_in_world(owner, travel, remember)
            pending = changed = True
        for spec, source, anchor in live:
            if pending:
                refresh()
            pending = self._apply_reaction(spec, source, anchor, remember)
            changed |= pending
        return changed
