"""Hips and knees keep their size when they bend.

A Genesis body is moved by its bones alone where it has no joint corrections installed, and only partly corrected
where it has. Bent far, a hip then swells: a body of 62 litres gains one and a half sitting down. This measures, once
per character, what a bend does to the skin around the joint, relaxes that skin over its neighbours without touching
its detail, and keeps the difference as a shape that follows the bend. Nothing is added to the pose or to the motion,
and standing still the body is exactly what it was.
"""
import math

import bpy
import numpy as np
from mathutils import Quaternion

NAME = "AssetLoom Joint "
_THIGHS = ("{}_thigh", "{}ThighBend")             # Genesis 9, then Genesis 8 and 3
_SHINS = ("{}_shin", "{}Shin")
# joint: (bones, the bend it is measured at, how the shape follows the bone's own bend)
_JOINTS = {"hip": (_THIGHS, -math.pi / 2, "min(1.25, max(0.0, -bend / 1.5708))"),
           "knee": (_SHINS, math.pi * 2 / 3, "min(1.15, max(0.0, bend / 2.0944))")}
_ROUNDS, _STRENGTH = 40, 0.7


def _bone(names, side, bones):
    for name in names:
        found = bones.get(name.format(side))
        if found is not None:
            return found
    return None


def _shape(body):
    """Where the skin is now: only the bones move it."""
    mesh = body.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    points = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get("co", points)
    return points.reshape(-1, 3)


def _size(body, points):
    """How much room the skin takes up, in the body's own measure."""
    mesh = body.data
    mesh.calc_loop_triangles()
    corners = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", corners)
    a, b, c = (points[corners.reshape(-1, 3)[:, i]] for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def _carried(body, bent):
    """How the bones, as they stand now, carry a small step of each point of the skin: one 3 by 3 turn per point.
    Measured, not worked out from the weights, so it holds however the figure is skinned."""
    keys = body.data.shape_keys
    basis = np.empty(len(keys.reference_key.data) * 3, dtype=np.float32)
    keys.reference_key.data.foreach_get("co", basis)
    step = 0.01
    carried = np.zeros((len(bent), 3, 3))
    for axis in range(3):
        probe = body.shape_key_add(name=NAME + "probe", from_mix=False)
        try:
            shifted = basis.reshape(-1, 3).copy()
            shifted[:, axis] += step
            probe.data.foreach_set("co", shifted.ravel())
            probe.value = 1.0
            bpy.context.view_layer.update()
            carried[:, :, axis] = (_shape(body) - bent) / step
        finally:
            body.shape_key_remove(probe)
    bpy.context.view_layer.update()
    return carried


def _share(body, bones):
    """For each point of the skin, how much of it these bones move."""
    names = {group.index: group.name for group in body.vertex_groups}
    deforming = {bone.name for bone in body.find_armature().data.bones if bone.use_deform}
    mine, everyone = np.zeros(len(body.data.vertices)), np.zeros(len(body.data.vertices))
    for vertex in body.data.vertices:
        for group in vertex.groups:
            name = names.get(group.group)
            if name in deforming:
                everyone[vertex.index] += group.weight
                if name in bones:
                    mine[vertex.index] += group.weight
    return np.divide(mine, everyone, out=np.zeros_like(mine), where=everyone > 0)


def _around(body, share):
    """The skin around the joint: where both sides of it pull, and a little further."""
    weight = np.clip(4 * share * (1 - share), 0, 1)
    edges = np.empty(len(body.data.edges) * 2, dtype=np.int32)
    body.data.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    count = np.zeros(len(weight))
    np.add.at(count, edges[:, 0], 1)
    np.add.at(count, edges[:, 1], 1)
    for _ in range(12):
        total = np.zeros(len(weight))
        np.add.at(total, edges[:, 0], weight[edges[:, 1]])
        np.add.at(total, edges[:, 1], weight[edges[:, 0]])
        weight = np.maximum(weight, total / np.maximum(count, 1))
    return weight


def _measure(rig, body, bone, angle):
    """What the bend should change, as the skin is before the bones move it. None: nothing worth keeping."""
    posed = rig.pose.bones[bone.name]
    moving = {bone.name} | {child.name for child in bone.children_recursive}
    share = _share(body, moving)
    weight = _around(body, share)
    if (weight > 0.01).sum() < 12:
        return None
    was = posed.rotation_mode, tuple(posed.rotation_quaternion)
    group = body.vertex_groups.new(name=NAME + "measure")
    for index in np.flatnonzero(weight > 0.01):
        group.add([int(index)], float(weight[index]), "REPLACE")
    relax = None
    standing = _size(body, _shape(body))
    try:
        posed.rotation_mode = "QUATERNION"
        posed.rotation_quaternion = Quaternion((1, 0, 0), angle)
        bpy.context.view_layer.update()
        bent = _shape(body)
        relax = body.modifiers.new(NAME + "measure", "CORRECTIVE_SMOOTH")
        relax.iterations, relax.factor, relax.smooth_type = _ROUNDS, _STRENGTH, "LENGTH_WEIGHTED"
        relax.rest_source, relax.use_only_smooth, relax.vertex_group = "ORCO", False, group.name
        bpy.context.view_layer.update()
        relaxed = _shape(body)
        change = relaxed - bent
        body.modifiers.remove(relax)
        relax = None
        skin = _carried(body, bent)
    finally:
        if relax is not None:
            body.modifiers.remove(relax)
        body.vertex_groups.remove(group)
        posed.rotation_quaternion = was[1]
        posed.rotation_mode = was[0]
        bpy.context.view_layer.update()
    gained, taken = _size(body, bent) - standing, _size(body, bent) - _size(body, relaxed)
    if gained <= 0 or taken <= 0:                       # the bend makes it no bigger: nothing to take back
        return None
    change *= min(1.0, gained / taken)                  # never more than the bend added
    change[np.linalg.norm(change, axis=1) < 0.0001] = 0.0
    if not change.any():
        return None
    moved = np.flatnonzero(change.any(axis=1))          # the bones turn the shape with the skin: take that out of it
    flat = np.abs(np.linalg.det(skin[moved])) < 0.05    # skin that the bend has folded flat can't be told what to do
    change[moved[flat]] = 0.0
    change[moved[~flat]] = np.einsum("nij,nj->ni", np.linalg.inv(skin[moved[~flat]]), change[moved[~flat]])
    return change


def _drive(key, rig, bone, follow):
    driver = key.driver_add("value").driver
    driver.type = "SCRIPTED"
    bend = driver.variables.new()
    bend.name, bend.type = "bend", "TRANSFORMS"
    target = bend.targets[0]
    target.id, target.bone_target = rig, bone.name
    target.transform_type, target.transform_space, target.rotation_mode = "ROT_X", "LOCAL_SPACE", "SWING_TWIST_Y"
    driver.expression = follow


def install(rig, body):
    """Give a newly loaded Genesis body its hips and knees. Safe to call again: what is there stays."""
    if body is None or rig is None or body.find_armature() != rig or not len(body.data.vertices):
        return []
    if body.data.shape_keys is None:
        body.shape_key_add(name="Basis", from_mix=False)
    keys = body.data.shape_keys
    if not keys.use_relative:
        return []
    hidden = [modifier for modifier in body.modifiers if modifier.type != "ARMATURE" and modifier.show_viewport]
    for modifier in hidden:                             # smoothing and the like change the count of points
        modifier.show_viewport = False
    made = []
    try:
        for joint, (names, angle, follow) in _JOINTS.items():
            for side in ("l", "r"):
                name = f"{NAME}{joint} {side}"
                bone = _bone(names, side, rig.data.bones)
                if bone is None or name in keys.key_blocks:
                    continue
                change = _measure(rig, body, bone, angle)
                if change is None:
                    continue
                basis = np.empty(len(keys.reference_key.data) * 3, dtype=np.float32)
                keys.reference_key.data.foreach_get("co", basis)
                key = body.shape_key_add(name=name, from_mix=False)
                key.slider_max = 1.3
                key.data.foreach_set("co", basis + change.astype(np.float32).ravel())
                _drive(key, rig, bone, follow)
                made.append(name)
    finally:
        for modifier in hidden:
            modifier.show_viewport = True
    keys.update_tag()
    bpy.context.view_layer.update()
    return made
