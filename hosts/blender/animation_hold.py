"""A character holds a thing of the scene in its hand: where the hand takes it, how the fingers close around it,
and how it goes along with the hand afterwards.

The place to hold is worked out from the shape of the thing itself: the handle of a tool, the grip under a water
pistol, the middle of a bottle, the back of a phone, the underside of a ball. Its name only says which of these to
look for first. The thing then keeps its place in the hand's own frame, so it follows whatever the hand does.
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

import animation_props
import animation_rig_controls

KINDS = ("handle", "pistol", "ball", "panel")
# words in a name that say what to look for first; the shape has the last word
WORDS = {
    "pistol": ("gun", "pistol", "blaster", "revolver", "drill", "dryer", "hairdryer", "soaker", "squirt", "raygun", "phaser",
               "sprayer", "spray"),
    "panel": ("phone", "smartphone", "iphone", "tablet", "ipad", "book", "notebook", "card", "clipboard", "remote", "plate",
              "tray", "photo", "letter", "envelope", "magazine", "newspaper"),
    "ball": ("ball", "volleyball", "football", "basketball", "baseball", "apple", "orange", "globe", "orb", "snowball"),
    "handle": ("bottle", "can", "cup", "mug", "glass", "bat", "sword", "stick", "torch", "flashlight", "racket", "hammer",
               "umbrella", "wand", "microphone", "mic", "knife", "wrench", "axe", "cane", "staff", "broom", "pen", "brush",
               "lightsaber", "baton", "club", "shovel", "spoon", "fork", "candle", "lantern"),
}
MOST = 1.6                  # metres: nothing bigger is held in one hand
FINGERS = ("index", "middle", "ring", "pinky", "thumb")
_JOINT = {"index": "index", "middle": "mid", "ring": "ring", "pinky": "pinky", "thumb": "thumb"}


def named(name):
    """What a thing of this name is most likely held like, or None."""
    words = set("".join(c if c.isalpha() else " " for c in name.lower()).split())
    for kind, known in WORDS.items():
        if words & set(known) or any(word.endswith(one) and len(one) > 3 for word in words for one in known):
            return kind
    return None


def cloud(root):
    """(points in the root's own frame, triangles) of everything that hangs under it."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    back = root.matrix_world.inverted()
    points, faces, start = [], [], 0
    for obj in root.children_recursive:
        if obj.type != "MESH" or not 0 < len(obj.data.polygons) < 400_000:
            continue
        mesh = obj.evaluated_get(depsgraph)
        data = mesh.data
        own = np.empty(len(data.vertices) * 3)
        data.vertices.foreach_get("co", own)
        to = np.array(back @ mesh.matrix_world)
        points.append(own.reshape(-1, 3) @ to[:3, :3].T + to[:3, 3])
        data.calc_loop_triangles()
        corners = np.empty(len(data.loop_triangles) * 3, np.int32)
        data.loop_triangles.foreach_get("vertices", corners)
        faces.append(corners.reshape(-1, 3) + start)
        start += len(points[-1])
    if not points:
        raise ValueError("This thing has no shape to hold.")
    return np.concatenate(points), np.concatenate(faces)


def _axes(points):
    """The middle of the tightest box around the points, its directions (longest first), and its size. Most things
    are modelled along their own axes, so those are tried next to the main directions of the points."""
    mean = points.mean(0)
    _, main = np.linalg.eigh(np.cov((points - mean).T))
    best = None
    for vectors in (np.eye(3), main):
        along = (points - mean) @ vectors
        low, high = along.min(0), along.max(0)
        volume = float(np.prod(high - low + 1e-6))
        if best is None or volume < best[0] * 0.8:      # the thing's own axes unless the others are clearly tighter
            best = (volume, vectors, low, high)
    _, vectors, low, high = best
    order = np.argsort(low - high)
    vectors, low, high = vectors[:, order], low[order], high[order]
    return mean + vectors @ ((low + high) / 2), vectors.T.copy(), high - low


def _pistol(points, middle, axes, size, known=False):
    """A grip that hangs under a barrel: (origin, up the grip to the barrel, the way the barrel points, radius) or None."""
    if size[0] < 0.08 or size[1] < (0.2 if known else 0.35) * size[0]:     # `known`: its name says it is one, so a long
        return None                                                         # barrel counts too
    t = (points - middle) @ axes[0]
    best = None
    for axis in (axes[1], axes[2]):
        u = (points - middle) @ axis
        bins = np.clip(((t / size[0] + 0.5) * 10).astype(int), 0, 9)
        for sign in (1.0, -1.0):
            reach = np.array([(sign * u[bins == b]).max() if (bins == b).any() else 0.0 for b in range(10)])
            body = np.median(reach)
            far = reach > max(body * 1.8, body + 0.03)
            if not far.any() or far.sum() > 5:
                continue
            where = np.flatnonzero(far)
            if where.max() - where.min() + 1 != len(where):         # one grip, not two fins
                continue
            if best is None or reach[far].max() - body > best[0]:
                best = (reach[far].max() - body, axis * sign, where, body, reach[far].max())
    if best is None:
        return None
    _, down, where, body, end = best
    at = ((where.min() + where.max() + 1) / 2 / 10 - 0.5) * size[0]
    inside = (np.abs(t - at) < (len(where) / 20 + 0.02) * size[0]) & ((points - middle) @ down > body)
    if inside.sum() < 8:
        return None
    grip = points[inside]
    wide = np.cross(axes[0], down)
    thick = min(np.ptp(grip @ axes[0]), np.ptp(grip @ wide))
    out = axes[0] * (-1.0 if at > 0 else 1.0)           # the muzzle is at the end that is further from the grip
    origin = middle + axes[0] * at + down * (body + (end - body) * 0.45)
    origin = origin + wide * (((grip @ wide).max() + (grip @ wide).min()) / 2 - origin @ wide)
    return origin, -down, out, max(0.008, thick / 2)


def _handle(points, middle, axes, size):
    """Where a long thing is taken. One that is as thick all along, like a bottle or a stick, in its middle. One
    with a thick part, like a hammer, a bat or a sword with its guard: on the thin stretch that runs from an end to
    that part, a hand's width from the end."""
    t = (points - middle) @ axes[0]
    count = max(8, min(32, int(size[0] / 0.02)))
    bins = np.clip(((t / size[0] + 0.5) * count).astype(int), 0, count - 1)
    side = points - middle - np.outer(t, axes[0])
    radius = np.array([np.linalg.norm(side[bins == b] - side[bins == b].mean(0), axis=1).max() if (bins == b).sum() > 2 else 0.0
                       for b in range(count)])
    known = radius[radius > 0]
    thin = float(np.percentile(known, 15)) if len(known) else float(size[1]) / 2
    thick = np.flatnonzero(radius > max(thin * 1.8, thin + 0.012))
    at, up = 0.0, axes[0].copy()
    body = len(thick) >= 0.4 * count and float(np.median(radius[thick])) <= 0.055
    if body and len(thick) < 0.95 * count:              # a bottle: around its body, the neck at the thumb
        at = ((thick.min() + thick.max() + 1) / 2 / count - 0.5) * size[0]
        rest = np.setdiff1d(np.arange(count), thick)
        if (rest.mean() + 0.5) / count * size[0] - 0.5 * size[0] < at:
            up = -up
    elif len(thick) and len(thick) < 0.8 * count:
        ends = [(thick.min(), 0, 1.0), (count - 1 - thick.max(), count, -1.0)]     # free stretch at each end
        fit = [end for end in ends if end[0] * size[0] / count > 0.07]      # a handle is the shorter of them
        free, edge, toward = min(fit) if fit else (0, 0, 1.0)
        if fit:
            length = free * size[0] / count
            from_end = min(length / 2, 0.10)
            at = (-0.5 * size[0] + from_end) if edge == 0 else (0.5 * size[0] - from_end)
            up = up * toward                            # the thick part stands out of the hand at the thumb
    if (at == 0.0 or body) and abs(up[2]) > 0.5 and up[2] < 0 and not (body and len(thick) < 0.95 * count):
        up = -up                                        # a bottle stays upright
    across = np.stack([side @ axes[1], side @ axes[2]], axis=1)

    def loop(chosen):
        """A hook, a loop or a strap: too wide for a hand to close around, and flat."""
        if chosen.sum() < 3:
            return False
        wide, narrow = sorted(np.ptp(across[chosen], axis=0), reverse=True)
        return wide > 0.07 and narrow < 0.45 * wide

    if loop(np.abs(t - at) < 0.02):                     # a folded umbrella's hook: the hand goes around its body,
        fine = np.array([0.0 < radius[b] <= 0.055 and not loop(bins == b) for b in range(count)])      # the hook at the thumb
        runs, start = [], None
        for b in range(count + 1):
            if b < count and fine[b]:
                start = b if start is None else start
            elif start is not None:
                runs.append((b - start, start, b))
                start = None
        if runs and max(runs)[0] * size[0] / count >= 0.08:
            _, first, last = max(runs)
            low, high = (first / count - 0.5) * size[0], (last / count - 0.5) * size[0]
            inward = min(0.06, (high - low) / 2)
            was, at = at, (high - inward if at > (low + high) / 2 else low + inward)
            up = axes[0] * (1.0 if was > at else -1.0)
    near = np.abs(t - at) < max(0.045, size[0] / count)
    centre = side[near].mean(0) if near.any() else np.zeros(3)
    held = float(np.linalg.norm(side[near] - centre, axis=1).max()) if near.any() else thin
    return middle + axes[0] * at + centre, up, axes[1], held


def surface(points, faces, count=6000):
    """Points spread evenly over the faces. A long smooth part has corners only at its ends: its shape is in between."""
    if not len(faces):
        return points
    a, b, c = (points[faces[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return points
    rng = np.random.default_rng(7)
    chosen = rng.choice(len(faces), count, p=area / area.sum())
    u, v = rng.random(count), rng.random(count)
    over = u + v > 1
    u[over], v[over] = 1 - u[over], 1 - v[over]
    spread = a[chosen] + (b[chosen] - a[chosen]) * u[:, None] + (c[chosen] - a[chosen]) * v[:, None]
    return np.concatenate([points, spread])


def grip(points, kind=None):
    """How a thing is held: kind, origin, `up` (goes to the index finger's side of the hand), `out` (goes the way the
    fingers point), radius (how far its surface is from the origin, toward the palm). In the thing's own frame."""
    middle, axes, size = _axes(points)
    if size[0] > MOST:
        raise ValueError("This is too big to hold in a hand.")
    round_ = size[2] > 0.72 * size[0]
    flat = size[2] < 0.3 * size[1] and size[1] > 0.04 and size[0] < 4 * size[1]
    found = None
    if kind in (None, "pistol") and not round_:
        found = _pistol(points, middle, axes, size, kind == "pistol")
        if found is not None:
            kind = "pistol"
    squat = size[0] < 1.5 * size[1] and size[1] > 0.11         # a cup on its saucer, a bowl: it lies on the open hand
    if found is None and (kind == "ball" or (kind in (None, "handle") and (round_ or squat))):
        lying = axes[2] if abs(axes[2][2]) > 0.5 else None      # what stood upright stays upright on the palm
        if squat and not round_ and lying is not None:
            kind, found = "ball", (middle, axes[0] * (1.0 if lying[2] > 0 else -1.0), axes[1], float(size[2] / 2))
        else:
            kind, found = "ball", (middle, axes[0], axes[1], float(size.max() / 2))
    if found is None and (kind == "panel" or (kind is None and flat)) and not round_:
        normal = axes[2]
        kind, found = "panel", (middle - axes[0] * size[0] * 0.12, np.cross(axes[0], normal), axes[0], float(size[2] / 2))
    if found is None:
        kind, found = "handle", _handle(points, middle, axes, size)
    origin, up, out, radius = found
    up = up / np.linalg.norm(up)
    out = out - up * (out @ up)
    out = out / np.linalg.norm(out)
    return {"kind": kind, "origin": origin, "up": up, "out": out, "radius": float(radius)}


class Hand:
    """The frame of a hand as it is posed now, in the world."""

    def __init__(self, rig, controls, side):
        bones = {joint: controls.bone(joint, side) for joint in ("hand", "index1", "mid1", "pinky1")}
        if any(bone is None for bone in bones.values()):
            raise ValueError("This character has no hand bones to hold with.")
        self.bone, world = bones["hand"], rig.matrix_world
        wrist, index, mid, pinky = (world @ bones[joint].head for joint in ("hand", "index1", "mid1", "pinky1"))
        self.fingers = (mid - wrist).normalized()
        across = index - pinky
        self.across = (across - self.fingers * across.dot(self.fingers)).normalized()
        palm = self.fingers.cross(self.across)
        rest_palm, rest_across = controls._hand(side)
        rest = bones["hand"].bone
        rest_fingers = (bones["mid1"].bone.head_local - rest.head_local).normalized()
        if rest_fingers.cross(rest_across).dot(rest_palm) < 0:
            palm = -palm
        self.palm = palm
        self.middle = wrist.lerp(mid, 0.78)
        self.width = (index - pinky).length
        self.matrix = world @ self.bone.matrix


def place(root, hand, found):
    """The world matrix that puts the thing into the hand."""
    now = root.matrix_world
    scale = now.to_scale().x
    up, out = Vector(found["up"]), Vector(found["out"])
    own = Matrix((up, out, up.cross(out))).transposed()
    if found["kind"] == "ball":
        turn = now.to_3x3().normalized()
    elif found["kind"] == "panel":                      # its back lies on the palm and fingers
        x, y = hand.across, hand.fingers
        turn = Matrix((x, y, x.cross(y))).transposed() @ own.transposed()
        if (turn @ up.cross(out)).dot(hand.palm) < 0:   # always the same side of it
            x = -x
            turn = Matrix((x, y, x.cross(y))).transposed() @ own.transposed()
    else:
        x, y = hand.across, hand.fingers
        turn = Matrix((x, y, x.cross(y))).transposed() @ own.transposed()
    pad = 0.004 * scale + 0.004
    radius = found["radius"] * scale
    target = hand.middle + hand.palm * (radius + pad)
    if found["kind"] in ("handle", "pistol"):
        target = target + hand.fingers * min(radius, 0.02) * 0.4       # into the crease of the fingers
    elif found["kind"] == "ball":
        target = target + hand.fingers * hand.width * 0.25
    full = turn.to_4x4() @ Matrix.Diagonal((scale, scale, scale, 1.0))
    full.translation = target - (turn @ Vector(found["origin"])) * scale
    return full


def fit(rig, controls, side, root, kind, before, update):
    """Closes each finger until it lies on the thing. `before`: what the finger dials are now. Returns dial -> value."""
    points, faces = cloud(root)
    world = np.array(root.matrix_world)
    points = points @ world[:3, :3].T + world[:3, 3]
    tree = BVHTree.FromPolygons([Vector(p) for p in points.tolist()], faces.tolist())
    height = max(bone.head.z for bone in rig.pose.bones) - min(bone.head.z for bone in rig.pose.bones)
    thick = 0.0052 * max(height, 0.5)
    chains = {}
    for finger in FINGERS:
        bones = [controls.bone(f"{_JOINT[finger]}{n}", side) for n in (1, 2, 3)]
        if all(bones):
            chains[finger] = bones
    start = {finger: {bone.name: bone.matrix_basis.copy() for bone in bones} for finger, bones in chains.items()}
    value = {finger: 0.0 for finger in chains}         # from the open hand: see "hands.own" in animation_rig
    most = {finger: 1.0 for finger in chains}
    if kind == "pistol":
        most["index"] = 0.45                            # it lies along the side, not around the grip
    if kind in ("ball", "panel"):
        most = {finger: 0.6 for finger in chains}
    done, early = {}, set()

    def touches(finger):
        for bone in chains[finger][1:]:
            for part in (0.5, 1.0):
                spot = rig.matrix_world @ bone.head.lerp(bone.tail, part)
                near = tree.find_nearest(spot, thick * 3)
                if near[0] is not None and near[3] < thick:
                    return True
        return False

    def pose(finger, amount):
        for bone in chains[finger]:
            place_, _, size = start[finger][bone.name].decompose()
            bone.matrix_basis = Matrix.LocRotScale(place_, None, size)
        controls.apply({f"hands.{finger}.{side}": amount}, lambda bone: None)

    step = 0.04
    for count in range(1, 40):
        waiting = [finger for finger in chains if finger not in done]
        if not waiting:
            break
        for finger in waiting:
            pose(finger, min(most[finger], value[finger] + step * count))
        update()
        for finger in waiting:
            now = min(most[finger], value[finger] + step * count)
            if touches(finger):
                done[finger] = max(0.0, now - step * 0.5)
                if count == 1:
                    early.add(finger)
            elif now >= most[finger]:
                done[finger] = most[finger] if kind in ("handle", "pistol") and finger != "index" or kind == "handle" else now
    found = [done[finger] for finger in done if finger not in early and finger != "thumb"]
    for finger in early:                                # it lay against the thing with the hand still open: it closes
        if found and kind in ("handle", "pistol"):      # with the others, as a hand does, and not through the thing
            done[finger] = round(min(most[finger], sum(found) / len(found) * (0.6 if finger == "thumb" else 0.9)), 3)
    for finger in chains:                               # as it was: the take says what the fingers do from now on
        for bone in chains[finger]:
            bone.matrix_basis = start[finger][bone.name]
    update()
    return {f"hands.own.{side}": 1.0, **{f"hands.{finger}.{side}": round(done.get(finger, 0.0), 3) for finger in chains}}


# where the arm goes for each kind of hold: (forearm, upper arm), as parts of (forward, up, out to the side)
ARMS = {"pistol": ((0.95, 0.2, 0.1), (0.25, -0.95, 0.15)), "panel": ((0.8, 0.4, -0.15), (0.2, -0.95, 0.1)),
        "handle": ((0.85, -0.35, 0.1), (0.1, -1.0, 0.1)), "ball": ((0.95, 0.0, 0.1), (0.15, -0.95, 0.15)),
        "both": ((0.9, 0.1, -0.25), (0.3, -0.9, 0.2))}         # a big thing between both hands, in front of the body
_ARM_DIALS = (("arms.forward", -0.5, 0.9), ("arms.raise", -0.7, 0.4), ("arms.elbow", 0.0, 1.0))
_TURN_DIALS = (("arms.forearm", -1.0, 1.0), ("arms.twist", -0.6, 0.6))
# where the palm looks for a thing that lies on it, as parts of (forward, up, out to the side)
PALMS = {"ball": (0.0, 1.0, 0.0), "panel": (-0.55, 0.8, 0.0), "both": (0.0, 0.1, -1.0)}


def arm(preview, controls, side, kind, before, update):
    """Arm dials that bring the arm to where this kind of thing is held, from the pose it has now. None when the arm
    is set already."""
    upper, fore, hand = (controls.bone(joint, side) for joint in ("upperarm", "forearm", "hand"))
    if kind not in ARMS or not (upper and fore and hand) or any(abs(before.get(f"{dial}.{side}", 0.0)) > 1e-6
                                                                 for dial in ("arms.forward", "arms.raise", "arms.elbow", "arms.twist", "arms.forearm")):
        return None
    out = controls.left * (1.0 if side == "l" else -1.0)
    turn = preview.rig.matrix_world.to_3x3()

    def way(parts):
        return (turn @ (controls.forward * parts[0] + controls.up * parts[1] + out * parts[2])).normalized()
    want_fore, want_upper = (way(parts) for parts in ARMS[kind])
    bones = [controls.bone(joint, side) for joint in ("collar", "upperarm", "upperarm_twist", "forearm", "forearm_twist")]
    start = {bone.name: bone.matrix_basis.copy() for bone in bones if bone}
    dials = _ARM_DIALS + (_TURN_DIALS if kind in PALMS else ())
    values = {dial: 0.0 for dial, _, _ in dials}
    want_palm = way(PALMS[kind]) if kind in PALMS else None

    def cost(trial):
        for name, basis in start.items():
            preview.rig.pose.bones[name].matrix_basis = basis
        controls.apply({f"{dial}.{side}": value for dial, value in trial.items()}, lambda bone: None)
        update()
        world = preview.rig.matrix_world
        a, b, c = world @ upper.head, world @ fore.head, world @ hand.head
        found = (c - b).normalized().angle(want_fore) + 0.6 * (b - a).normalized().angle(want_upper)
        if want_palm is not None:
            found += 0.7 * Hand(preview.rig, controls, side).palm.angle(want_palm)
        return found

    best = cost(values)
    for width in (1.0, 0.5, 0.25):
        for dial, low, high in dials:
            for step in np.linspace(-0.4, 0.4, 5) * width:
                trial = {**values, dial: float(min(high, max(low, values[dial] + step)))}
                found = cost(trial)
                if found < best - 1e-4:
                    best, values = found, trial
    for name, basis in start.items():
        preview.rig.pose.bones[name].matrix_basis = basis
    controls.apply({f"{dial}.{side}": value for dial, value in values.items()}, lambda bone: None)      # stays for the fit
    update()
    return {f"{dial}.{side}": round(value, 3) for dial, value in values.items() if abs(value) > 1e-6 or dial in dict((d, 0) for d, _, _ in _ARM_DIALS)}


def reach(preview, controls, side, target, want):
    """The other hand goes to a thing: its palm's middle to `target`, looking along `want`. Returns how far it stays
    away. On top of the pose the rig has now, like the doll's own reaching."""
    role = f"hand_{side}"
    for _ in range(3):
        hand = Hand(preview.rig, controls, side)
        preview._reach(role, preview.rig.matrix_world.inverted().to_3x3() @ (Vector(target) - hand.middle))
        preview.layer.update()
        hand = Hand(preview.rig, controls, side)
        preview._turn(hand.bone, preview.rig.matrix_world.to_quaternion().inverted() @ hand.palm.rotation_difference(Vector(want))
                      @ preview.rig.matrix_world.to_quaternion())
        preview.layer.update()
    return (Hand(preview.rig, controls, side).middle - Vector(target)).length


def _second(root, found, hand, world_points):
    """Where the other hand takes a thing that the first one holds: (middle of its palm, where the palm looks), or None
    when one hand is all it needs."""
    turn, scale = root.matrix_world.to_3x3(), root.matrix_world.to_scale().x
    origin = root.matrix_world @ Vector(found["origin"])
    pad = 0.004 * scale + 0.004
    if found["kind"] in ("handle", "pistol"):
        axis = (turn @ Vector(found["up" if found["kind"] == "handle" else "out"])).normalized()
        along = (world_points - np.array(origin)) @ np.array(axis)
        best = None
        for way, free in ((1.0, float(along.max())), (-1.0, float(-along.min()))):
            if free >= 0.24 and (best is None or free > best[1]):
                best = way, free
        if best is None:
            return None
        at = origin + axis * best[0] * min(0.32, best[1] - 0.08)
        near = np.abs(along - (Vector(at) - origin).dot(axis)) < 0.04
        side = world_points[near] - np.array(origin) - np.outer(along[near], np.array(axis))
        radius = float(np.linalg.norm(side - side.mean(0), axis=1).max()) if near.any() else found["radius"] * scale
        at = at + Vector(side.mean(0)) if near.any() else at
        return at + hand.palm * (radius + pad), -hand.palm       # from the other side of it
    far = float(((world_points - np.array(origin)) @ np.array(hand.palm)).max())         # how far it goes on, past the palm
    if far + found["radius"] * scale < 0.2:             # narrow enough for one hand
        return None
    return Vector(origin) + hand.palm * (far + pad), -hand.palm


def take_hold(preview, name, side, kind, before, both=False):
    """Works out how this character holds this thing with the pose it has now. Returns what the take keeps:
    {"hand", "kind", "grip": the thing's matrix in the hand's frame} and the finger dials. `both`: the other hand
    takes it as well where the thing is long or big enough; the hold then has "other"."""
    root = preview.scene.objects.get(name)
    if root is None or side not in ("l", "r"):
        raise ValueError("This thing is not in the scene.")
    if preview._dials is None:
        preview._dials = animation_rig_controls.Controls(preview.rig, preview.forward)
    controls = preview._dials
    found = animation_props.hold(root) or grip(surface(*cloud(root)), kind if kind in KINDS else named(name))
    was = {bone.name: bone.matrix_basis.copy() for bone in preview.rig.pose.bones}
    wide = both and found["kind"] in ("ball", "panel")
    posed = arm(preview, controls, side, "both" if wide else found["kind"], before, preview.layer.update) or {}
    hand = Hand(preview.rig, controls, side)
    root.matrix_world = place(root, hand, found)
    preview.layer.update()
    inside = hand.matrix.inverted() @ root.matrix_world
    dials = {**posed, **fit(preview.rig, controls, side, root, found["kind"], before, preview.layer.update)}
    hold = {"hand": side, "kind": found["kind"], "grip": [round(v, 6) for row in inside for v in row]}
    if both:
        controls.apply(dials, lambda bone: None)        # the first hand as it will be
        preview.layer.update()
        points, _ = cloud(root)
        world = np.array(root.matrix_world)
        second = _second(root, found, Hand(preview.rig, controls, side), points @ world[:3, :3].T + world[:3, 3])
        other = "l" if side == "r" else "r"
        if second is not None and reach(preview, controls, other, *second) < 0.05:
            back = root.matrix_world.inverted()
            hold["other"] = {"hand": other, "at": [round(v, 5) for v in back @ second[0]],
                             "palm": [round(v, 5) for v in (back.to_3x3() @ second[1]).normalized()]}
            dials.update(fit(preview.rig, controls, other, root, "ball" if wide else "handle", before, preview.layer.update))
    for bone in preview.rig.pose.bones:         # the pose is as it was: the dials say what arm and fingers do from now on
        if bone.matrix_basis != was[bone.name]:
            bone.matrix_basis = was[bone.name]
    preview.layer.update()
    if both and "other" not in hold:            # one hand after all: then the way one hand holds it
        return take_hold(preview, name, side, kind, before)
    return hold, dials


PLACES = ("ear", "mouth", "eyes", "up")     # "eyes": in front of the face, to look at it. "up": over the head
_LIFT_DIALS = (("arms.forward", -1.0, 1.0), ("arms.raise", -1.0, 1.0), ("arms.elbow", 0.0, 1.0), ("arms.twist", -1.0, 1.0),
               ("arms.forearm", -1.0, 1.0), ("arms.wrist", -1.0, 1.0), ("arms.wrist_side", -1.0, 1.0))


def _head(preview, controls, side, where=None):
    """Where this character's ear and mouth are now, and the ball its head fills: (ear, mouth, middle, radius).
    With `where`: only the place a thing goes to, "eyes" being a forearm's width in front of the chin."""
    world = preview.rig.matrix_world
    ears = [controls.bone("ear", s) for s in ("l", "r")]
    lips = [controls.bone("lip_corner", s) for s in ("l", "r")]
    if not all(ears) or not all(lips):
        raise ValueError("This character has no ear and mouth bones to find its head by.")
    left, right = (world @ bone.head for bone in ears)
    mouth = (world @ lips[0].head).lerp(world @ lips[1].head, 0.5)
    between = left.lerp(right, 0.5)
    across = (left - right).normalized()
    ahead = mouth - between
    ahead = (ahead - across * ahead.dot(across)).normalized()
    above = across.cross(ahead) * (1.0 if across.cross(ahead).z > 0 else -1.0)
    wide = (left - right).length
    ear = (left if side == "l" else right) + across * (0.25 * wide if side == "l" else -0.25 * wide)
    if where is not None:
        return {"ear": ear, "mouth": mouth + ahead * 0.2 * wide,
                "eyes": between + ahead * 2.1 * wide - above * 1.1 * wide + across * (0.35 * wide if side == "l" else -0.35 * wide),
                "up": between + Vector((0.0, 0.0, 2.0 * wide)) + Vector((ahead.x, ahead.y, 0.0)) * 0.8 * wide    # over it, however it leans
                + across * (0.9 * wide if side == "l" else -0.9 * wide)}[where]
    return ear, mouth + ahead * 0.2 * wide, between + above * 0.25 * wide + ahead * 0.1 * wide, 0.72 * wide


def _over_head(preview, controls, side, hand, grip_, top, upright, target, values, start, was, before, sample, middle, radius):
    """A thing goes over the head: upright, its upper end above the head, with the arm as far up as its joints let
    it. The dials can't put an arm there, so the hand is placed itself, as it is when it goes with the head
    (_with_head). The shoulder goes up with it: an upper arm can't get that high alone. Returns what `lift` returns."""
    world, head = preview.rig.matrix_world, controls.bone("head", side)
    shrug = f"arms.shrug.{side}"
    arm_dials = {**{dial: value for dial, value in before.items() if dial.startswith("arms.") and dial.endswith(f".{side}")
                    and abs(value) > 1e-6 and controls.bones({dial: value}) & set(start)}, shrug: 1.0}
    stands = upright.rotation_difference(Vector((0.0, 0.0, 1.0))).to_matrix().to_4x4()
    best = None
    aside = world @ controls.bone("upperarm", side).head - middle
    aside = Vector((aside.x, aside.y, 0.0)).normalized() * radius
    over = target
    try:
        for out, yaw in ((out, yaw) for out in (0.0, 0.7, 1.4) for yaw in np.linspace(-math.pi, math.pi, 16, endpoint=False)
                         ) if head is not None else ():
            if out and best is not None and best[3] <= 0.01 and best[1] <= 0.12:
                break                           # it is out of the head already: no need to go further to the side
            target = over + aside * out         # a long thing would hang into the head: then it goes over the shoulder
            turned = Matrix.Rotation(float(yaw), 4, "Z") @ stands
            thing = Matrix.Translation(target - turned @ top) @ turned        # the thing in the world, its end at the place
            seen = _sees(head, "up").inverted() @ world.inverted() @ thing @ grip_.inverted()
            for bone_name, basis in start.items():
                preview.rig.pose.bones[bone_name].matrix_basis = basis
            controls.apply(arm_dials, lambda bone: None)
            preview.layer.update()
            if not _with_head(preview, controls, side, seen, 1.0, grip_ @ top, "up"):
                continue
            now = world @ hand.matrix @ grip_
            away = (now @ top - target).length
            lean = (now.to_3x3() @ upright).normalized().angle(Vector((0.0, 0.0, 1.0)))
            placed_ = np.array(now)
            spread = np.linalg.norm(sample @ placed_[:3, :3].T + placed_[:3, 3] - np.array(middle), axis=1)
            inside = max(0.0, radius - float(spread.min()))
            if best is None or away + 0.1 * lean + 3.0 * inside < best[0]:
                best = away + 0.1 * lean + 3.0 * inside, away, seen, inside
    finally:
        for bone in preview.rig.pose.bones:
            if bone.matrix_basis != was[bone.name]:
                bone.matrix_basis = was[bone.name]
        preview.layer.update()
    if best is None or best[1] > 0.12:
        raise ValueError("The arm can't bring it over the head from here.")
    arm_ = {name: [round(v, 6) for row in basis for v in row] for name, basis in start.items()}
    return ({**{f"{dial}.{side}": round(value, 3) for dial, value in values.items()}, shrug: 1.0}, best[1], arm_,
            [round(float(v), 5) for v in top] + [round(v, 6) for row in best[2] for v in row])


def lift(preview, name, hold, where, before):
    """Arm dials that bring a thing this character holds to its ear or to its mouth, from the pose it has now. The
    thing's upper end goes there: a phone's earpiece, a cup's rim. It stays out of the head. ValueError: the arm
    can't bring it there."""
    root = preview.scene.objects.get(name)
    side = hold.get("hand")
    if root is None or side not in ("l", "r") or where not in PLACES:
        raise ValueError("This thing is not in a hand.")
    if preview._dials is None:
        preview._dials = animation_rig_controls.Controls(preview.rig, preview.forward)
    controls = preview._dials
    hand = controls.bone("hand", side)
    grip_ = Matrix([hold["grip"][i:i + 4] for i in (0, 4, 8, 12)])
    world = preview.rig.matrix_world
    points, _ = cloud(root)
    rng = np.random.default_rng(7)
    sample = points[rng.choice(len(points), min(len(points), 160), replace=False)]
    held = np.array(world @ hand.matrix @ grip_)           # the thing as it is held now: which end of it is up
    height = (points @ held[:3, :3].T)[:, 2]
    top = points[height >= np.percentile(height, 92)].mean(0) if where in ("mouth", "up") else (
        points[height >= np.percentile(height, 70)].mean(0) if where == "ear" else points.mean(0))
    upright = Vector(np.linalg.inv(held[:3, :3]) @ np.array((0.0, 0.0, 1.0))).normalized()     # the thing's own "up"
    under = animation_props.over(root) if where == "up" else None
    if under is not None:                       # an umbrella: the head goes under its cloth, the stick stands upright
        top = under
        upright = Vector(animation_props.hold(root)["up"])     # also when it hangs from the hand now
    was = {bone.name: bone.matrix_basis.copy() for bone in preview.rig.pose.bones}
    undialled = {**(getattr(preview, "undialled", None) or {}),
                 **({bone: basis for bone, (basis, _) in stays({name: hold}).items()} if hold.get("at") else {})}
    start = {bone.name: undialled.get(bone.name, bone.matrix_basis).copy() for bone in
             (controls.bone(joint, side) for joint in ("collar", "upperarm", "upperarm_twist", "forearm", "forearm_twist", "hand"))
             if bone}                               # the arm without the dials: the tries are put on that, not on top of them
    lifting = {f"{dial}.{side}" for dial, _, _ in _LIFT_DIALS}
    other = {dial: value for dial, value in before.items() if dial not in lifting and abs(value) > 1e-6
             and controls.bones({dial: value}) & set(start)}        # other dials of this arm stay as they are
    values = {dial: float(before.get(f"{dial}.{side}", 0.0)) for dial, _, _ in _LIFT_DIALS}
    ear, mouth, middle, radius = _head(preview, controls, side)
    target = _head(preview, controls, side, where)
    if where == "up":
        return _over_head(preview, controls, side, hand, grip_, Vector(top), upright, target, values, start, was, before,
                          sample, middle, radius)
    flat = None
    if where == "eyes":                         # a flat thing, a phone or a book, turns its face to the eyes
        spread_, axes = np.linalg.eigh(np.cov((points - points.mean(0)).T))
        if spread_[0] < 0.12 * spread_[1]:      # much thinner one way than the two others
            flat = Vector(axes[:, 0])
            palm = Vector(points.mean(0)) - grip_.inverted().translation       # from the hand to the thing, in its frame
            flat = -flat if flat.dot(palm) < 0.0 else flat                    # the side that the hand doesn't cover
    found = {}

    def cost(trial):
        for bone_name, basis in start.items():
            preview.rig.pose.bones[bone_name].matrix_basis = basis
        controls.apply({**other, **{f"{dial}.{side}": value for dial, value in trial.items()}}, lambda bone: None)
        preview.layer.update()
        matrix = world @ hand.matrix @ grip_
        now = np.array(matrix)
        away = float((matrix @ Vector(top) - target).length)
        spread = np.linalg.norm(sample @ now[:3, :3].T + now[:3, 3] - np.array(middle), axis=1)
        inside = max(0.0, radius - float(spread.min()), radius + 0.02 - float((world @ hand.head - middle).length))
        lean = (matrix.to_3x3() @ upright).normalized().angle(Vector((0, 0, 1)))
        if flat is not None:                    # how far its face looks past the eyes, whichever side is the face
            sees = (middle - matrix @ Vector(top)).normalized()
            lean = 2.0 * (matrix.to_3x3() @ flat).normalized().angle(sees)
        found["away"], found["inside"] = away, inside
        return away + 3.0 * inside + (0.015 if where == "ear" else 0.04) * lean

    def search(values):
        best = cost(values)
        for width in (1.0, 0.5, 1.0, 0.5, 0.25, 0.12, 0.06):
            for dial, low, high in _LIFT_DIALS:
                for step in np.linspace(-0.5, 0.5, 5) * width:
                    trial = {**values, dial: float(min(high, max(low, values[dial] + step)))}
                    tried = cost(trial)
                    if tried < best - 1e-4:
                        best, values = tried, trial
        return best, values

    raised = {**{dial: 0.0 for dial, _, _ in _LIFT_DIALS}, "arms.forward": 0.7, "arms.elbow": 0.9}
    starts = [values, raised] + [{**raised, "arms.twist": twist, "arms.forearm": turn}
                                 for twist in (-0.5, 0.5) for turn in (-0.5, 0.5)]
    skins = [modifier for obj in preview.scene.objects if obj.type == "MESH" for modifier in obj.modifiers
             if modifier.type == "ARMATURE" and modifier.object == preview.rig and modifier.show_viewport]
    for modifier in skins:                      # only the bones are asked here: the skin need not follow every try
        modifier.show_viewport = False
    try:
        _, values = min((search(start_) for start_ in starts), key=lambda tried: tried[0])
        cost(values)
        head = controls.bone("head", side)      # the hand as the head sees it: it goes with the head from now on
        seen = _sees(head, where).inverted() @ hand.matrix if head is not None else None
    finally:
        for modifier in skins:
            modifier.show_viewport = True
    away, inside = found["away"], found["inside"]
    for bone in preview.rig.pose.bones:         # the pose is as it was: the dials say what the arm does from now on
        if bone.matrix_basis != was[bone.name]:
            bone.matrix_basis = was[bone.name]
    preview.layer.update()
    if away > 0.09 or inside > 0.02:
        raise ValueError("The arm can't bring it " + {"eyes": "in front of the face", "up": "over the head"}.get(where, f"to the {where}")
                         + " from here.")
    arm_ = {name: [round(v, 6) for row in basis for v in row] for name, basis in start.items()}
    return ({f"{dial}.{side}": round(value, 3) for dial, value in values.items()}, away, arm_,
            [round(float(v), 5) for v in top] + ([round(v, 6) for row in seen for v in row] if seen is not None else []))


SIP_BLEND = 0.6            # as in assetloom/animation_take.py


def sip_part(hold, time):
    """How far a held thing is at the mouth for a sip at this moment, 0 to 1 (as animation_take.sip_part)."""
    if time is None or not hold.get("sips") or not isinstance(hold.get("sip"), dict):
        return 0.0
    part = max(min((time - start) / SIP_BLEND, (end - time) / SIP_BLEND) for start, end in hold["sips"])
    part = max(0.0, min(1.0, part))
    return part * part * (3.0 - 2.0 * part)


def stays(holds, time=None):
    """What the arms that hold a thing at the ear or the mouth do before their dials: bone -> (matrix, how much of
    it, 0 to 1). Such an arm doesn't swing with the animation any more, or the thing would leave the ear with every
    step. For a sip it comes in and goes out again."""
    found = Stays()
    for hold in (holds or {}).values():
        if not isinstance(hold, dict):
            continue
        ups = [(hold.get("arm"), 1.0 if hold.get("at") in PLACES else 0.0, hold.get("at"), hold.get("aim"), {})]
        for way in (*reversed([one for one in hold.get("also") or () if isinstance(one, dict)]), hold):    # the latest place last
            sip = way.get("sip") or {}
            ups.append((sip.get("arm"), sip_part(way, time), sip.get("where", "mouth"), sip.get("aim"), sip))    # sip: its hand, when not the first
        for arm_, part, where, top, sided in ups:
            if part > 0.0 and isinstance(arm_, dict):
                for name, basis in arm_.items():
                    if len(basis) == 16:
                        there = Matrix([basis[i:i + 4] for i in (0, 4, 8, 12)])
                        if str(name) in found:  # from one place to the next: straight over, not down in between
                            before, had = found[str(name)]
                            there, part_ = before.lerp(there, part / (had + part)), min(1.0, had + part)
                        else:
                            part_ = part
                        found[str(name)] = (there, part_)
                side, grip_ = (sided.get("hand"), sided.get("grip")) if sided.get("hand") in ("l", "r") else (hold.get("hand"), hold.get("grip"))
                if top and len(top) in (3, 19) and len(grip_ or ()) == 16 and side in ("l", "r"):
                    seen = Matrix([top[i:i + 4] for i in (3, 7, 11, 15)]) if len(top) == 19 else None
                    found.aims.append((side, Matrix([grip_[i:i + 4] for i in (0, 4, 8, 12)]), Vector(top[:3]), where, part, seen))
    return found


class Stays(dict):
    """bone -> (matrix, part), and `aims`: (hand, grip, the thing's upper end in its own frame, "ear" or "mouth", part,
    the hand as the head saw it when the arm was set, or None)."""

    def __init__(self):
        super().__init__()
        self.aims = []


_NOD = math.radians(32.0)   # the most the head turns to a thing that is held up to look at
_AIM = math.radians(40.0)   # the most the upper arm turns after the head


FREED = "assetloom_limit_off"               # on a pose bone: AssetLoom turned its limit off, it still says what the joint can do


def _limits(bone):
    """The turns this joint's limit allows, as DAZ gave them: (euler order, [(low, high) or None for x, y, z]). Also
    from a limit that the doll turned off (animation_doll_rig._free_joints): an arm that is placed stays inside it."""
    for limit in bone.constraints:
        if limit.type == "LIMIT_ROTATION" and (not limit.mute or bone.get(FREED)) and limit.influence > 0.99:
            order = limit.euler_order if limit.euler_order != "AUTO" else (
                bone.rotation_mode if bone.rotation_mode not in ("QUATERNION", "AXIS_ANGLE") else "XYZ")
            return order, [(low, high) if use else None for use, low, high in (
                (limit.use_limit_x, limit.min_x, limit.max_x), (limit.use_limit_y, limit.min_y, limit.max_y),
                (limit.use_limit_z, limit.min_z, limit.max_z))]
    return None


def _within(basis, limits):
    """This pose of a joint, kept inside its limits as Blender will keep it."""
    order, ranges = limits
    place, turn, size = basis.decompose()
    angles = turn.to_euler(order)
    for index, span in enumerate(ranges):
        if span is not None and span[1] - span[0] < 2.0 * math.pi:
            low, high = (_wrapped(span[0] - angles[index]), _wrapped(span[1] - angles[index]))     # as Blender does it
            if low <= high:                     # seen from the angle, the range doesn't go over the half turn
                if low > 0.0:
                    angles[index] = span[0]
                elif high < 0.0:
                    angles[index] = span[1]
            elif high < 0.0 < low:              # outside: the nearer end, the short way round
                angles[index] = span[1] if abs(high) < abs(low) else span[0]
    return Matrix.LocRotScale(place, angles.to_quaternion(), size)


def _wrapped(angle):
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


def _sees(head, where):
    """The frame a lifted hand goes with. At the ear and the mouth it is the head itself. In front of the face it
    is where the head is, turned like the neck: the head turns to the thing by itself, and the thing must not run
    away from that."""
    if where not in ("eyes", "up") or head.parent is None:
        return head.matrix
    frame = head.parent.matrix.copy()
    frame.translation = head.matrix.translation
    return frame


def _with_head(preview, controls, side, seen, part, held=None, where="ear"):
    """The hand goes where the head has it: the chest may lean and turn under a head that stays up, as in a run, and
    an arm that only keeps its own pose would take the thing far from the ear. The elbow bends until the wrist is
    as far from the shoulder as it must be, the upper arm turns it there, inside what the joints allow, and the hand
    turns as the head saw it. Returns whether it could."""
    upper, fore, hand, head = (controls.bone(joint, side) for joint in ("upperarm", "forearm", "hand", "head"))
    if fore is None or head is None or upper.parent is None or part <= 1e-4:
        return False
    chain, bone = [hand], hand
    while bone.name != upper.name and bone.parent is not None:
        bone = bone.parent
        chain.insert(0, bone)
    shoulder, elbow = _limits(upper), _limits(fore)
    names = [bone.name for bone in chain]
    if names[0] != upper.name or fore.name not in names or shoulder is None or elbow is None:
        return False
    before = upper.parent.matrix @ upper.parent.bone.matrix_local.inverted() @ upper.bone.matrix_local
    links = [chain[i - 1].bone.matrix_local.inverted() @ chain[i].bone.matrix_local for i in range(1, len(chain))]
    poses = [bone.matrix_basis.copy() for bone in chain]
    at = names.index(fore.name)
    poses[0], poses[at] = _within(poses[0], shoulder), _within(poses[at], elbow)

    wrist_limits = _limits(hand)

    def placed(poses):
        found = [before @ poses[0]]
        for link, pose in zip(links, poses[1:]):
            found.append(found[-1] @ link @ pose)
        return found

    placed.hand = wrist_limits
    now = placed(poses)
    goal = _sees(head, where) @ seen
    a, c = now[0].translation.copy(), now[-1].translation.copy()
    order, ranges = elbow                       # the elbow is a hinge: the axis it may turn the most about
    hinge = max((0, 2), key=lambda index: ranges[index][1] - ranges[index][0] if ranges[index] else 0.0)
    if ranges[hinge] is None or ranges[hinge][1] - ranges[hinge][0] < 0.5:
        return False
    first = [pose.copy() for pose in poses]
    wrist = c.lerp(goal.translation, part)
    end = (now[-1] @ held).lerp(goal @ held, part) if held is not None else None       # where the thing's end is to be
    for again in range(3):
        poses = _arm_to(wrist, goal, part, [pose.copy() for pose in first], placed, before, at, a, shoulder, elbow, hinge)
        if poses is None:
            return False
        if held is None:
            break
        # A wrist that can't turn all the way leaves the thing's end beside its place: the wrist makes up for it.
        miss = end - placed(poses)[-1] @ held
        if miss.length < 0.004:
            break
        wrist = wrist + miss
    for bone, pose in ((upper, poses[0]), (fore, poses[at]), (hand, poses[-1])):
        preview._remember_pose(bone)
        bone.matrix_basis = pose
    preview.layer.update()
    return True


def _arm_to(wrist, goal, part, poses, placed, before, at, a, shoulder, elbow, hinge):
    """The poses of the arm's bones with the wrist at this place, or None."""
    far = (wrist - a).length
    if far < 1e-4:
        return None
    order, ranges = elbow
    place, turn, size = poses[at].decompose()
    angles = turn.to_euler(order)

    def bent(angle):
        tried = angles.copy()
        tried[hinge] = angle
        return Matrix.LocRotScale(place, tried.to_quaternion(), size)

    def off(angle):                             # of two bends that are as good, the one nearer to what the elbow does
        return (abs((placed([*poses[:at], bent(angle), *poses[at + 1:]])[-1].translation - a).length - far)
                + 0.002 * abs(angle - angles[hinge]))

    low, high = ranges[hinge]
    best = min([angles[hinge], *np.linspace(low, high, 41)], key=off)
    step = (high - low) / 40.0
    best = min([best, *np.linspace(max(low, best - step), min(high, best + step), 21)], key=off)
    poses[at] = bent(float(best))
    now = placed(poses)
    reach, want = now[-1].translation - a, wrist - a
    if reach.length < 1e-4:
        return None
    straight = reach.rotation_difference(want)
    along = want.normalized()

    easy = poses[-1].to_quaternion()            # how the hand sat on the forearm: the wrist was at ease so
    want_turn = goal.to_quaternion()
    twist = ranges[1] if hinge != 1 else None   # the forearm may turn about itself too
    place, turn, size = poses[at].decompose()
    angles = turn.to_euler(order)
    twists = [angles[1]] + ([float(v) for v in np.linspace(twist[0], twist[1], 9)] if twist and twist[1] - twist[0] > 0.3 else [])

    def twisted(angle):
        tried = angles.copy()
        tried[1] = angle
        return Matrix.LocRotScale(place, tried.to_quaternion(), size)

    def turned(swivel):                         # the wrist is on the line to its place: what is left is the elbow's side
        matrix = (Quaternion(along, swivel) @ straight).to_matrix().to_4x4() @ now[0]
        matrix.translation = a
        pose = _within(before.inverted() @ matrix, shoulder)
        best = None
        for angle in twists:                    # and how far the wrist must bend for the hand to be as the head saw it
            tried = [pose, *poses[1:at], twisted(angle), *poses[at + 1:]]
            there = placed(tried)
            wrist_ = ((there[-1] @ tried[-1].inverted()).to_quaternion().inverted() @ want_turn).rotation_difference(easy).angle
            wrist_ += 0.1 * abs(_wrapped(angle - angles[1]))       # a forearm that need not turn stays as it is
            if best is None or wrist_ < best[0]:
                best = (wrist_, tried, (there[-1].translation - wrist).length)
        return best[2] + 0.01 * abs(swivel) + 0.03 * part * best[0], best[1]

    around = min(np.linspace(-math.pi, math.pi, 49), key=lambda swivel: turned(float(swivel))[0])
    poses = min((turned(float(swivel)) for swivel in np.linspace(around - 0.13, around + 0.13, 13)), key=lambda tried: tried[0])[1]
    now = placed(poses)
    place, _, size = poses[-1].decompose()
    there = now[-1].to_quaternion().slerp(goal.to_quaternion(), part)
    ahead = now[-1] @ poses[-1].inverted()      # the hand before its own turn
    poses[-1] = Matrix.LocRotScale(place, ahead.to_quaternion().inverted() @ there, size)
    if getattr(placed, "hand", None):
        poses[-1] = _within(poses[-1], placed.hand)
    return poses


def _nod(preview, controls, world, side, hand, held, part):
    """The head turns to what is held up to look at."""
    head = controls.bone("head", side)
    if head is None:
        return
    preview.layer.update()
    ear, mouth, middle, _ = _head(preview, controls, side)
    faces, wanted = mouth - middle, world @ hand.matrix @ held - middle
    if faces.length > 1e-4 and wanted.length > 1e-4:
        turn = faces.rotation_difference(wanted)
        nod = min(turn.angle * 0.8, _NOD) * part
        if nod > 1e-4:
            matrix = Matrix.Rotation(nod, 4, (world.to_3x3().inverted() @ Vector(turn.axis)).normalized()) @ head.matrix
            matrix.translation = head.head
            preview._remember_pose(head)
            head.matrix = matrix


def aim(preview, aims):
    """The head has moved since the arm was set: the elbow bends or opens until the thing's upper end is as far from
    the shoulder as the ear or the mouth of this moment, and the upper arm turns it there. Returns whether a bone
    was turned."""
    if not aims:
        return False
    if preview._dials is None:
        preview._dials = animation_rig_controls.Controls(preview.rig, preview.forward)
    controls, world, turned = preview._dials, preview.rig.matrix_world, False
    for side, grip_, top, where, part, *more in aims:
        upper, hand = controls.bone("upperarm", side), controls.bone("hand", side)
        if upper is None or hand is None:
            continue
        if more and more[0] is not None and _with_head(preview, controls, side, more[0], part, grip_ @ top, where):
            turned = True
            if where == "eyes":
                _nod(preview, controls, world, side, hand, grip_ @ top, part)
            continue
        try:
            target = _head(preview, controls, side, where if where in PLACES else "mouth")
        except ValueError:
            continue
        shoulder = world @ upper.head
        fore = controls.bone("forearm", side)
        if fore is not None:                    # first how far from the shoulder it is: the elbow bends or opens
            elbow, at = world @ fore.head, world @ hand.matrix @ grip_ @ top
            normal = (elbow - shoulder).cross(at - elbow)
            if normal.length > 1e-6:
                far = (target - shoulder).length
                bend = min(np.linspace(-0.5, 0.5, 41), key=lambda angle: abs(
                    (elbow + Matrix.Rotation(angle, 3, normal) @ (at - elbow) - shoulder).length - far)) * part
                if abs(bend) > 1e-4:
                    matrix = Matrix.Rotation(bend, 4, (world.to_3x3().inverted() @ normal).normalized()) @ fore.matrix
                    matrix.translation = fore.head
                    preview._remember_pose(fore)
                    fore.matrix = matrix
                    preview.layer.update()
                    turned = True
        now, want = world @ hand.matrix @ grip_ @ top - shoulder, target - shoulder
        if now.length < 1e-4 or want.length < 1e-4:
            continue
        turn = now.rotation_difference(want)
        angle = min(turn.angle, _AIM) * part
        if angle < 1e-4:
            continue
        axis = (world.to_3x3().inverted() @ Vector(turn.axis)).normalized()     # in the rig's own frame
        matrix = Matrix.Rotation(angle, 4, axis) @ upper.matrix
        matrix.translation = upper.head
        preview._remember_pose(upper)
        upper.matrix = matrix
        turned = True
        if where == "eyes":
            _nod(preview, controls, world, side, hand, grip_ @ top, part)
    if turned:
        preview.layer.update()
    return turned


def follow(preview, holds, things=None):
    """Puts every thing this character holds into its hand as the hand is now. Returns whether one moved."""
    if not holds:
        return False
    if preview._dials is None:
        preview._dials = animation_rig_controls.Controls(preview.rig, preview.forward)
    moved = False
    for name, hold in holds.items():
        root = preview.scene.objects.get(name)
        bone = preview._dials.bone("hand", hold.get("hand", ""))
        if root is None or bone is None or root.hide_viewport or hold.get("carried"):  # that one: see carried()
            continue
        grip_ = hold["grip"]
        root.matrix_world = preview.rig.matrix_world @ bone.matrix @ Matrix([grip_[i:i + 4] for i in (0, 4, 8, 12)])
        if other := hold.get("other"):                  # the other hand stays on it, whatever the first one does
            preview.layer.update()
            reach(preview, preview._dials, other["hand"], root.matrix_world @ Vector(other["at"]),
                  (root.matrix_world.to_3x3() @ Vector(other["palm"])).normalized())
        if things is not None:
            things._shown.pop(name, None)
        for mesh in preview.meshes:
            if mesh.obj is root or mesh.obj in root.children_recursive:
                mesh.dirty = True
        moved = True
    if moved:
        preview.layer.update()
    return moved


def carried(preview, performance, time, things=None):
    """A thing of the scene that a cue made this character pick up lies in its hand by its shape, like a held thing,
    for as long as it is in the hand (Performance.in_hand). Before and after it is where Things has it. Returns the
    things that were moved."""
    moved = []
    if performance is None or getattr(performance, "doll", None) is None:
        return moved
    for name, part in performance.in_hand(time):
        found = performance.grips.get(name)
        root = preview.scene.objects.get(name)
        if not found or root is None or root.hide_viewport:
            continue
        side = performance.hand_of(name, time)
        if found[2] != side:                    # it changed hands: as that hand holds it
            found = performance.grip_in(name, side) or found
        if preview._dials is None:
            preview._dials = animation_rig_controls.Controls(preview.rig, preview.forward)
        bone = preview._dials.bone("hand", found[2])         # the hand this grip is of: see Performance._with_carried
        if bone is None:
            continue
        there = preview.rig.matrix_world @ bone.matrix @ found[0]
        over = performance.handing(name, time) if hasattr(performance, "handing") else None
        if over is not None:                    # between the two hands: from the one grip to the other, not at once
            grips = [performance.grip_in(name, one) for one in over[:2]]
            bones = [preview._dials.bone("hand", one) for one in over[:2]]
            if all(grips) and all(bones):
                a, b = (preview.rig.matrix_world @ bone_.matrix @ grip_[0] for bone_, grip_ in zip(bones, grips))
                there = _between(performance, name, time, a, b, over[2])
        root.matrix_world = there if part >= 1.0 else root.matrix_world.lerp(there, part)
        if things is not None:
            things._shown.pop(name, None)       # Things puts it anew next time: this is on top of that
        for mesh in preview.meshes:
            if mesh.obj is root or mesh.obj in root.children_recursive:
                mesh.dirty = True
        moved.append(root)
    if moved:
        preview.layer.update()
    return moved


def _between(performance, name, time, a, b, part):
    """From one grip to the other: it turns around one axis all the way. Two grips can be half a turn apart, and the
    shorter way around would then change sides from one frame to the next."""
    turn = (a.to_quaternion().inverted() @ b.to_quaternion()).normalized()
    axis, angle = turn.to_axis_angle()
    last = getattr(performance, "_turning", None)
    if last is None:
        last = performance._turning = {}
    before = last.get(name)
    if before is not None and abs(before[0] - time) < 0.25 and axis.dot(before[1]) < 0.0:
        axis, angle = -axis, 2.0 * math.pi - angle
    last[name] = (time, axis.copy())
    rotation = a.to_quaternion() @ Quaternion(axis, angle * part)
    return Matrix.LocRotScale(a.translation.lerp(b.translation, part), rotation, a.to_scale().lerp(b.to_scale(), part))


def carried_keyed(scene, actors, first, last, fps, turning=()):
    """For the saved copy, with the baked actions and the things' own keys playing: a thing that is picked up gets
    keys that put it into the hand. `actors`: (preview, performance). Things.keyed undoes them with its own.
    `turning`: the things that already have a key for how they are turned at every frame (they roll)."""
    names = {cue.live["thing"] for _, live in actors if live is not None and getattr(live, "doll", None) is not None
             for cue in live.take.cues if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")}
    roots = [scene.objects[name] for name in sorted(names) if name in scene.objects]
    if not roots:
        return
    now = scene.frame_current
    scene.frame_set(first)
    for root in roots:                          # it turns in the hand: every frame says how it is turned
        if root.name in turning:                # it has that: as it stands now would take its rolling away, and with
            continue                            # that put it somewhere else, because it rolls around its middle
        for frame in range(first, last + 1):
            root.keyframe_insert("rotation_euler", frame=frame)
    for frame in range(first, last + 1):
        scene.frame_set(frame)
        for preview, live in actors:
            for root in carried(preview, live, (frame - first) / fps):
                root.keyframe_insert("location", frame=frame)
                root.keyframe_insert("rotation_euler", frame=frame)
    scene.frame_set(now)


def keyed(scene, actors, first, last):
    """For the saved copy, with the baked actions playing: every held thing gets keys. `actors`: (preview, holds).
    Returns what undoes that."""
    roots = {}
    for preview, holds in actors:
        for name, hold in (holds or {}).items():
            root = scene.objects.get(name)
            if root is not None and not hold.get("carried"):
                roots[name] = (root, root.matrix_world.copy())
    if not roots:
        return lambda: None
    for root, _ in roots.values():
        root.animation_data_clear()
    now = scene.frame_current
    for frame in range(first, last + 1):
        scene.frame_set(frame)
        for preview, holds in actors:
            follow(preview, holds)
        for root, _ in roots.values():
            root.keyframe_insert("location", frame=frame)
            root.keyframe_insert("rotation_euler", frame=frame)
    scene.frame_set(now)

    def undo():
        for root, before in roots.values():
            action = root.animation_data.action if root.animation_data else None
            root.animation_data_clear()
            if action is not None and action.users == 0:
                bpy.data.actions.remove(action)
            root.matrix_world = before
    return undo
