"""Find and replay bounded two-foot recovery poses against an evaluated scene surface."""
from __future__ import annotations

import math

import bpy
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree

from animation_clips import restore_transform, transform_state


_FEET = ("foot_l", "foot_r")
_SUPPORT_GAP = 0.034          # joint-to-surface allowance, in character heights
_MAX_DESCENT = 0.065          # largest extra step down that may come from IK
_MAX_ROOT_SHIFT = 0.045       # preserve the source's root path around the hold
_MAX_ANCHOR_DISTANCE = 0.085  # refuse plans after incompatible upstream changes
_POSE_ERROR = 0.012           # maximum evaluated ankle error, in character heights
_MAX_KNEE_REFINEMENT = math.radians(18.0)
_IMPACT_SETTLE = 0.42         # search after the onset of the catch, in seconds
_SEARCH_WINDOW = 1.15
PAUSE_DURATION = 1.15


class Surface:
    def __init__(self, obj):
        self.obj = obj
        self.changes_shape = bool(obj.modifiers or obj.data.shape_keys)
        self.tree = None

    def update(self, depsgraph):
        if self.tree is None or self.changes_shape:
            self.tree = BVHTree.FromObject(self.obj, depsgraph)
        self.world = self.obj.evaluated_get(depsgraph).matrix_world.copy()
        self.inverse = self.world.inverted_safe()

    def floor_gap(self, point, height):
        rise = Vector((0.0, 0.0, height * 0.18))
        start = self.inverse @ (point + rise)
        end = self.inverse @ (point - rise)
        ray = end - start
        hit, normal, _, _ = self.tree.ray_cast(start, ray.normalized(), ray.length)
        if hit is None:
            return None
        world_normal = (self.inverse.to_3x3().transposed() @ normal).normalized()
        if world_normal.z < 0.7:
            return None
        return point.z - (self.world @ hit).z

    def distance(self, point):
        hit, _, _, _ = self.tree.find_nearest(self.inverse @ point)
        return (self.world @ hit - point).length if hit is not None else math.inf


def _closest_on_segment(point, first, second):
    axis = second - first
    if axis.length_squared <= 1e-10:
        return first
    fraction = max(0.0, min(1.0, (point - first).dot(axis) / axis.length_squared))
    return first + axis * fraction


def _foot_points(preview, evaluated, role):
    bone = preview.physical_bone(evaluated, role, preview.roles[role])
    world = evaluated.matrix_world
    ankle = world @ bone.head
    markers = [world @ bone.tail]
    toe_role = f"toe_{role[-1]}"
    if toe_role in preview.roles:
        toe = preview.physical_bone(evaluated, toe_role, preview.roles[toe_role])
        markers.extend((world @ toe.head, world @ toe.tail))
    lowest = min(markers, key=lambda point: point.z)
    mid = ankle.lerp(markers[-1], 0.5).to_2d()
    size = (markers[-1] - ankle).to_2d().length
    return ankle, lowest, mid, size


def _candidate(preview, ground, obstacle, evaluated, torso, drift):
    height = preview.height
    feet = [_foot_points(preview, evaluated, role) for role in _FEET]
    gaps = [ground.floor_gap(foot[1], height) for foot in feet]
    if any(gap is None or gap < -_SUPPORT_GAP * height for gap in gaps):
        return None
    contact_gap = min(gaps)
    if contact_gap > _SUPPORT_GAP * height:
        return None
    descent = [max(0.0, gap - max(contact_gap, 0.0)) if gap > _SUPPORT_GAP * height else 0.0 for gap in gaps]
    if max(descent) > _MAX_DESCENT * height:
        return None
    for (_, marker, _, _), lower in zip(feet, descent):
        if obstacle is not None and obstacle.distance(marker - Vector((0, 0, lower))) < 0.025 * height:
            return None
    first, second = feet[0][2], feet[1][2]
    half_width = min(feet[0][3], feet[1][3]) * 0.28
    margin = _closest_on_segment(torso, first, second) - torso
    shift_length = max(0.0, margin.length - half_width)
    if shift_length > _MAX_ROOT_SHIFT * height:
        return None
    shift = margin.normalized() * shift_length
    at_brake = torso + drift
    dynamic_error = (at_brake - _closest_on_segment(at_brake, first, second)).length
    anchors = [foot[0] - Vector((0, 0, lower)) for foot, lower in zip(feet, descent)]
    score = (max(descent) + shift_length + dynamic_error * 0.4) / height
    return score, {"surface": ground.obj.name, "left": tuple(anchors[0]), "right": tuple(anchors[1]),
                   "shift": (shift.x, shift.y, 0.0)}


def plan_recovery(preview, take, impact, ground_obj, obstacle_obj, cancelled, model):
    if not preview.root or not all(role in preview.roles for role in (*_FEET, "pelvis")):
        return None
    if not all(role in preview.chains or role in preview.ik_controls for role in _FEET):
        return None
    ground = Surface(ground_obj)
    obstacle = Surface(obstacle_obj) if obstacle_obj is not None else None
    start = impact + _IMPACT_SETTLE
    finish = min(take.duration, impact + _SEARCH_WINDOW)
    steps = min(64, math.ceil((finish - start) * take.fps))
    if steps <= 0:
        return None
    prior_torso = None
    options = []
    for index in range(steps + 1):
        if cancelled():
            raise ValueError("Contact search cancelled.")
        seconds = start + (finish - start) * index / steps
        if not take.can_place_recovery(seconds, PAUSE_DURATION):
            continue
        frame, controls = take.sample(seconds)
        preview.evaluate(frame, controls, take.clip_plan(seconds), take.playback_time(seconds))
        depsgraph = bpy.context.evaluated_depsgraph_get()
        ground.update(depsgraph)
        if obstacle:
            obstacle.update(depsgraph)
        evaluated = preview.rig.evaluated_get(depsgraph)
        pelvis = evaluated.pose.bones[preview.roles["pelvis"].name].head
        chest_source = preview.roles.get("chest")
        chest = evaluated.pose.bones[chest_source.name].head if chest_source else pelvis
        torso = (evaluated.matrix_world @ pelvis.lerp(chest, 0.34)).to_2d()
        if prior_torso is not None:
            previous, previous_time = prior_torso
            lead = seconds - take.recovery_span(seconds, PAUSE_DURATION)[0]
            candidate = _candidate(preview, ground, obstacle, evaluated, torso, (torso - previous) * (lead / (seconds - previous_time)))
            if candidate:
                score, spec = candidate
                options.append((score + 0.06 * (seconds - start), seconds, spec))
        prior_torso = torso, seconds
    for _score, seconds, spec in sorted(options, key=lambda item: item[0]):
        if cancelled():
            raise ValueError("Contact search cancelled.")
        trial = model.Cue("recovery", seconds, PAUSE_DURATION, "Braced pause", recovery=model.Recovery(**spec))
        begin, end = take.recovery_span(seconds, PAUSE_DURATION)
        take.cues.append(trial)
        try:
            still = (begin + model.HOLD_RAMP, (begin + end) / 2.0, end - model.HOLD_RAMP)
            for position in still:
                frame, controls = take.sample(position)
                preview.evaluate(frame, controls, take.clip_plan(position), take.playback_time(position))
                if preview.recovery_status != "applied":
                    break
            else:
                return {"time": seconds, "duration": PAUSE_DURATION, **spec}
        finally:
            take.cues.pop()
    return None


def _refine_knee(preview, thigh, shin, world, inverse, ankle, target):
    """Match leg length using the dominant axis of the rig's local knee limit."""
    constraint = next((item for item in shin.constraints if item.type == "LIMIT_ROTATION"
                       and (not item.mute or shin.get("assetloom_limit_off"))     # the doll turned it off: it still says the axis
                       and item.influence >= 0.999 and item.owner_space == "LOCAL"), None)
    if constraint is None:
        return False
    ranges = [getattr(constraint, f"max_{axis}") - getattr(constraint, f"min_{axis}")
              if getattr(constraint, f"use_limit_{axis}") else math.tau for axis in "xyz"]
    index = max(range(3), key=ranges.__getitem__)
    local_axis = Vector((0.0, 0.0, 0.0))
    local_axis[index] = 1.0
    axis = shin.matrix.to_quaternion() @ local_axis
    hip, knee = world @ thigh.head, world @ shin.head
    first, second = inverse @ (knee - hip), inverse @ (ankle - knee)
    goal = inverse @ (target - hip)
    parallel = axis * second.dot(axis)
    normal = second - parallel
    cosine = first.dot(normal)
    sine = first.dot(axis.cross(normal))
    amplitude = math.hypot(cosine, sine)
    if amplitude <= 1e-10:
        return False
    constant = first.length_squared + second.length_squared + 2.0 * first.dot(parallel)
    measured = (goal.length_squared - constant) / (2.0 * amplitude)
    phase = math.atan2(sine, cosine)
    angle = math.acos(max(-1.0, min(1.0, measured)))
    signed = min((math.remainder(phase + angle, math.tau), math.remainder(phase - angle, math.tau)), key=abs)
    if not 1e-6 < abs(signed) <= _MAX_KNEE_REFINEMENT:
        return False
    preview._turn(shin, Quaternion(axis, signed))
    return True


def apply_recovery(preview, spec):
    """Preserve other edits and roll back this proposal when the rig cannot reach it."""
    surface = preview.layer.objects.get(spec["surface"])
    if not preview.root or surface is None or surface.type != "MESH":
        return False
    world = preview.rig.matrix_world
    inverse = world.to_3x3().inverted_safe()
    height = preview.height
    weight = max(0.0, min(1.0, spec["weight"]))
    evaluated = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    before = [_foot_points(preview, evaluated, role)[0] for role in _FEET]
    orientations = {role: preview.physical_bone(evaluated, role, preview.roles[role]).matrix.to_quaternion()
                    for role in _FEET}
    anchors = [Vector(spec["left"]), Vector(spec["right"])]
    shift = Vector(spec["shift"])
    if shift.length > height * _MAX_ROOT_SHIFT or any((a - b).length > height * _MAX_ANCHOR_DISTANCE for a, b in zip(anchors, before)):
        return False
    owners = {preview.root.name: preview.root}
    for role in _FEET:
        ik = preview._active_ik(role)
        chain = (ik,) if ik else preview.chains.get(role)
        if not chain:
            return False
        owners.update((bone.name, bone) for bone in chain)
    saved = [(bone, transform_state(bone)) for bone in owners.values()]
    targets = [position.lerp(anchor, weight) for position, anchor in zip(before, anchors)]
    if shift.length_squared > 1e-12:
        preview._shift(preview.root, (inverse @ shift) * weight)
        preview.layer.update()
    evaluated = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    positions = [_foot_points(preview, evaluated, role)[0] for role in _FEET]
    for role, target, position in zip(_FEET, targets, positions):
        delta = target - position
        if delta.length_squared > 1e-12:
            preview._reach(role, inverse @ delta)
    preview.layer.update()

    def errors():
        evaluated = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        for role, target, initial in zip(_FEET, targets, before):
            position = _foot_points(preview, evaluated, role)[0]
            limit = min(height * _POSE_ERROR, max(height * 0.001, (target - initial).length * 0.40))
            if (position - target).length > limit:
                yield role, position, target

    failures = list(errors())
    if failures:
        refined = {role for role, _, _ in failures}
        # The rig can clamp the general reach's bend plane. Fit leg length
        # around its permitted knee axis, then aim from the measured ankle.
        changed = False
        for role, position, target in failures:
            chain = preview.chains.get(role)
            if chain and not preview._active_ik(role):
                changed |= _refine_knee(preview, chain[0], chain[1], world, inverse, position, target)
        if changed:
            preview.layer.update()
            failures = list(errors())
        for role, position, target in failures:
            chain = preview.chains.get(role)
            if chain and not preview._active_ik(role):
                thigh = chain[0]
                hip = world @ thigh.head
                before_aim, after_aim = inverse @ (position - hip), inverse @ (target - hip)
                if min(before_aim.length, after_aim.length) > 1e-6:
                    preview._turn(thigh, before_aim.rotation_difference(after_aim))
        preview.layer.update()
        evaluated = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        for role in refined:
            chain = preview.chains.get(role)
            if chain and not preview._active_ik(role):
                actual = preview.physical_bone(evaluated, role, preview.roles[role]).matrix.to_quaternion()
                preview._turn(chain[-1], orientations[role] @ actual.inverted())
        preview.layer.update()
        failures = list(errors())
    unsupported = False
    if not failures and weight >= 1.0 - 1e-6:
        support = preview.recovery_surfaces.get(surface.name)
        if support is None:
            support = preview.recovery_surfaces[surface.name] = Surface(surface)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        support.update(depsgraph)
        evaluated = preview.rig.evaluated_get(depsgraph)
        gaps = [support.floor_gap(_foot_points(preview, evaluated, role)[1], height) for role in _FEET]
        unsupported = any(gap is None or abs(gap) > _SUPPORT_GAP * height for gap in gaps)
    if failures or unsupported:
        for bone, state in saved:
            restore_transform(bone, state)
        preview.layer.update()
        return False
    return True
