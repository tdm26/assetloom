"""Soften a pronounced front thigh crest in deep flexion using the figure's bend driver."""
import numpy as np


def _smooth(value):
    t = np.clip(value, 0, 1)
    return t * t * (3 - 2 * t)


def _offset(points, bone, knee=None):
    """Measure the front of the thigh relative to its own hip-to-knee axis. `knee`: where the knee is, for a figure
    whose thigh is two bones (Genesis 8: the bend and the twist)."""
    axis = np.array((knee if knee is not None else bone.tail_local) - bone.head_local)
    length = np.linalg.norm(axis)
    if length <= 0:
        return None
    axis /= length
    front = np.cross(axis, [1, 0, 0])
    if front[1] >= 0:
        return None
    front /= np.linalg.norm(front)
    relative = (points - np.array(bone.head_local)) / length
    along = relative @ axis
    depth = relative @ front
    lateral = relative @ np.cross(front, axis)
    # Compare the crown with the middle shaft. Exclude the pelvis and opposite leg.
    strip = (abs(lateral) < .09) & (depth > 0) & (depth < .35)
    crown = depth[strip & (along > .30) & (along < .48)]
    shaft = depth[strip & (along > .63) & (along < .72)]
    if min(len(crown), len(shaft)) < 5:
        return None
    peak, middle = np.percentile(crown, 95), np.percentile(shaft, 95)
    reduction = min(peak - middle, peak * .12)
    if reduction <= 0:
        return None
    # Feather out before the hip crease, sides, back and knee.
    weight = _smooth((along - .17) / .20) * _smooth((.74 - along) / .37)
    weight *= _smooth(depth / peak) * _smooth(1 - (lateral / peak) ** 2)
    return -(length * reduction * weight[:, None]) * front


_THIGHS = ("{}_thigh", "{}ThighBend")             # Genesis 9, then Genesis 8 and 3
_SHINS = ("{}Shin",)
_BENDS = ("body_cbs_thigh_x90n_{}", "pJCMThighFwd_57_{}")


def _find(names, side, have):
    for name in names:
        for letter in (side, side.upper()):
            found = have.get(name.format(letter))
            if found is not None:
                return found
    return None


def _drive(key, rig, bone):
    """Without the figure's own bend driver (a Genesis 8 with no joint corrections installed): follow the hip's bend
    itself, from a third of the way to a right angle."""
    curve = key.driver_add("value")
    driver = curve.driver
    driver.type = "SCRIPTED"
    bend = driver.variables.new()
    bend.name, bend.type = "bend", "TRANSFORMS"
    target = bend.targets[0]
    target.id, target.bone_target = rig, bone.name
    target.transform_type, target.transform_space, target.rotation_mode = "ROT_X", "LOCAL_SPACE", "SWING_TWIST_Y"
    driver.expression = "min(1.0, max(0.0, (-bend - 0.5) / 1.07))"


def install(rig, body):
    """Augment the hip bend of a newly imported Genesis body: with the figure's own driven bend (Genesis 9 with its
    joint corrections), or from the thigh bone itself where the figure has none."""
    if body is None or rig is None:
        return
    if body.data.shape_keys is None:
        body.shape_key_add(name="Basis", from_mix=False)
    keys = body.data.shape_keys
    if not keys.use_relative:
        return
    transform = np.array(rig.matrix_world.inverted_safe() @ body.matrix_world)
    basis = keys.reference_key
    coords = np.empty(len(basis.data) * 3, dtype=np.float32)
    basis.data.foreach_get("co", coords)
    points = coords.reshape(-1, 3) @ transform[:3, :3].T + transform[:3, 3]
    for side in ("l", "r"):
        name = "AssetLoom Thigh Flex " + side
        bone = _find(_THIGHS, side, rig.data.bones)
        if bone is None or name in keys.key_blocks:
            continue
        bend = _find(_BENDS, side, keys.key_blocks)
        driver = None
        if bend is not None and keys.animation_data:
            driver = keys.animation_data.drivers.find(bend.path_from_id("value"))
            if driver is not None and driver.mute:
                continue
        shin = _find(_SHINS, side, rig.data.bones) if bone.name.endswith("ThighBend") else None
        delta = _offset(points, bone, shin.head_local if shin is not None else None)
        if delta is None:
            continue
        key = body.shape_key_add(name=name, from_mix=False)
        local = delta @ np.linalg.inv(transform[:3, :3]).T
        key.data.foreach_set("co", (coords + local.astype(np.float32).ravel()))
        if driver is not None:
            curve = keys.animation_data.drivers.from_existing(src_driver=driver)
            curve.data_path = key.path_from_id("value")
        else:
            _drive(key, rig, bone)
    keys.update_tag()
