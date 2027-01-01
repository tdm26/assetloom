"""Doors among the things of the scene: which part is the leaf, where it hangs, where its handle is, which way it can go,
and how it opens and closes.

A door of the library is one of three things: a prop with a bone for the leaf, an object that is the leaf, or one mesh
with the frame, the leaf and the handles in it. The leaf of the last kind becomes an object of its own, in the scene that
is open only. The names say which meshes are looked at; the shape says whether there is a leaf. What has no leaf of its
own (two leaves in one piece, a picture of a door) is no door that opens."""
from __future__ import annotations

import math
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

NAMED = re.compile(r"door|gate", re.I)
NOT = re.compile(r"doorway|doorbell|doormat|door ?(?:frame|mat|step)|outdoor|indoor|cabinet|cupboard|drawer|fridge|oven|navigat|gateau", re.I)
TALL, WIDE, THICK = (1.70, 2.90), (0.42, 1.40), 0.14            # metres: what a leaf is like
MOST_FACES = 300_000
BEGIN = 0.75                                # seconds into it: the hand has the handle and the leaf starts to move
OPEN = math.radians(88)
LEAF = "assetloom_leaf"                     # on an object that was part of a mesh with its frame


def lasts(angle):
    """Seconds the leaf needs for this angle."""
    return 0.55 + 0.65 * abs(angle)


def eased(part):
    part = max(0.0, min(1.0, part))
    return part * part * part * (part * (6.0 * part - 15.0) + 10.0)


def swung(turns, time):
    """The angle of a leaf at this time. `turns`: (when somebody begins to open or close it, the angle it goes to)."""
    angle = 0.0
    for begin, to in sorted(turns):
        if time <= begin + BEGIN:
            break
        angle += (to - angle) * eased((time - begin - BEGIN) / lasts(to - angle))
    return angle


# ------------------------------------------------------------ reading the shape
class _Shape:
    """A mesh as it stands, in the frame of the thing: points, faces, and which pieces it consists of."""

    def __init__(self, obj, back):
        off = [one for one in obj.modifiers if one.type != "ARMATURE" and one.show_viewport]       # smoother, but other faces
        for one in off:
            one.show_viewport = False
        try:
            self._read(obj, back)
        finally:
            for one in off:
                one.show_viewport = True

    def _read(self, obj, back):
        mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        data = mesh.data
        points = np.empty(len(data.vertices) * 3)
        data.vertices.foreach_get("co", points)
        to = np.array(back @ mesh.matrix_world)
        self.points = points.reshape(-1, 3) @ to[:3, :3].T + to[:3, 3]
        count = len(data.polygons)
        start, total = np.empty(count, np.int64), np.empty(count, np.int64)
        data.polygons.foreach_get("loop_start", start)
        data.polygons.foreach_get("loop_total", total)
        self.corners = np.empty(len(data.loops), np.int64)
        data.loops.foreach_get("vertex_index", self.corners)
        self.face = np.repeat(np.arange(count), total)      # of each corner
        self.start, self.count = start, count
        self.same = len(data.vertices) == len(obj.data.vertices) and count == len(obj.data.polygons)

    def pieces(self):
        """The number of the piece each face belongs to. Points at the same place belong together."""
        _, at = np.unique(np.round(self.points / 2e-4).astype(np.int64), axis=0, return_inverse=True)
        at = at.reshape(-1)
        a, b = at[self.corners[self.start]][self.face], at[self.corners]
        label = np.arange(at.max() + 1)
        while True:
            new = label.copy()
            np.minimum.at(new, a, label[b])
            np.minimum.at(new, b, label[a])
            new = new[new]
            if np.array_equal(new, label):
                break
            label = new
        return np.unique(label[at[self.corners[self.start]]], return_inverse=True)[1].reshape(-1)

    def of(self, faces):
        return self.points[np.unique(self.corners[faces[self.face]])]


def _flat(points):
    """(middle, the direction along it, the direction through it) of something upright and thin, seen from above."""
    low, high = points[:, :2].min(0), points[:, :2].max(0)
    size = high - low
    if min(size) <= 0.25 * max(size):
        along = np.array((1.0, 0.0)) if size[0] >= size[1] else np.array((0.0, 1.0))
    else:
        flat = points[:, :2] - points[:, :2].mean(0)
        along = np.linalg.eigh(flat.T @ flat)[1][:, 1]
    return (low + high) / 2, along, np.array((-along[1], along[0]))


def _leaf(points, floor):
    """Whether these points could be a leaf: None, or (from, to) along it, across it, and how high it is, with its directions."""
    low, high = points[:, 2].min(), points[:, 2].max()
    if not (TALL[0] <= high - low <= TALL[1] and low - floor <= 0.09):
        return None
    _, along, through = _flat(points)
    a, t = points[:, :2] @ along, points[:, :2] @ through
    if not (WIDE[0] <= np.ptp(a) <= WIDE[1] and np.ptp(t) <= THICK):
        return None
    return {"along": along, "through": through, "a": (a.min(), a.max()), "t": (t.min(), t.max()), "z": (low, high)}


def _handle(shape, pieces, chosen, leaf):
    """(where along the leaf, how high, how far it stands out) of its handle, or None. A small piece that stands out of the
    leaf at the height of a hand, nearer to one side than to the other."""
    found = []
    wide, mid = leaf["a"][1] - leaf["a"][0], sum(leaf["a"]) / 2
    for piece in np.unique(pieces[chosen])[:400]:
        points = shape.of((pieces == piece) & chosen)
        size = np.ptp(points, axis=0)
        a, t = points[:, :2] @ leaf["along"], points[:, :2] @ leaf["through"]
        high = (points[:, 2].min() + points[:, 2].max()) / 2 - leaf["z"][0]
        out = max(t.max() - leaf["t"][1], leaf["t"][0] - t.min())
        if size[2] > 1.3 or np.ptp(a) > 0.95 * wide or not 0.65 <= high <= 1.45 or out < 0.012:
            continue
        at = (a.min() + a.max()) / 2
        found.append((out, at, high, np.ptp(a)))
    if not found:
        return None
    most = max(one[0] for one in found)
    near = [one for one in found if one[0] > 0.6 * most and abs(one[1] - mid) > 0.12 * wide] or [
        one for one in found if one[0] > 0.6 * most]
    far = [one for one in near if one[3] < 0.5 * wide] or near
    at = float(np.median([one[1] for one in far]))
    return at, float(np.median([one[2] for one in far])), float(most)


def _in(leaf, points):
    """Whether a piece lies in the leaf or on it, like its glass, its handle and its hinges."""
    a, t = points[:, :2] @ leaf["along"], points[:, :2] @ leaf["through"]
    return (a.min() > leaf["a"][0] - 0.035 and a.max() < leaf["a"][1] + 0.035 and t.min() > leaf["t"][0] - 0.20
            and t.max() < leaf["t"][1] + 0.20 and points[:, 2].min() > leaf["z"][0] - 0.04 and points[:, 2].max() < leaf["z"][1] + 0.04)


def _inside(one, other):
    """Whether the leaf `one` stands in the frame `other`."""
    return (one is not other and abs(one["along"] @ other["along"]) > 0.98 and one["a"][0] >= other["a"][0] - 1e-3
            and one["a"][1] <= other["a"][1] + 1e-3 and one["a"][1] - one["a"][0] < other["a"][1] - other["a"][0] - 0.02
            and abs(sum(one["t"]) - sum(other["t"])) < 0.3)


def _leaves(shape):
    """[(its faces, the leaf, its handle)] among the pieces of a mesh."""
    pieces, floor = shape.pieces(), float(shape.points[:, 2].min())
    many = int(pieces.max()) + 1 if len(pieces) else 0
    if not many:
        return []
    # the box of every piece at once: most are too small to be looked at one by one
    low, high = np.full((many, 3), np.inf), np.full((many, 3), -np.inf)
    of = pieces[shape.face]
    np.minimum.at(low, of, shape.points[shape.corners])
    np.maximum.at(high, of, shape.points[shape.corners])
    found = [leaf for piece in np.flatnonzero((high - low)[:, 2] >= TALL[0])
             if (leaf := _leaf(shape.of(pieces == piece), floor)) is not None]
    found = [leaf for leaf in found if not any(_inside(other, leaf) for other in found)]
    result = []
    for leaf in found:
        middle = (np.array(leaf["along"]) * sum(leaf["a"]) + np.array(leaf["through"]) * sum(leaf["t"])) / 2
        close = np.linalg.norm(((low + high) / 2)[:, :2] - middle, axis=1) < 0.9
        own = [piece for piece in np.flatnonzero(close) if _in(leaf, shape.of(pieces == piece))]
        chosen = np.isin(pieces, own)
        if any((chosen & other[0]).any() for other in result):      # two sheets of one leaf
            continue
        result.append((chosen, leaf, _handle(shape, pieces, chosen, leaf)))
    return result


def _told(leaf, handle, hinge=None):
    """A door as the window and the character need it, in the frame of the thing."""
    a, t = leaf["a"], sum(leaf["t"]) / 2
    wide = a[1] - a[0]
    if hinge is not None:                       # its bone says where it hangs
        at = float(np.dot(hinge[:2], leaf["along"]))
        left = abs(at - a[0]) < abs(at - a[1])
        pivot = np.array(hinge[:2], float)
    else:
        left = handle is None or handle[0] > (a[0] + a[1]) / 2
        pivot = leaf["along"] * a[0 if left else 1] + leaf["through"] * t
        at = a[0 if left else 1]
    way = leaf["along"] * (1.0 if left else -1.0)
    grip = abs(handle[0] - at) if handle else 0.90 * wide
    return {"hinge": [float(v) for v in pivot], "way": float(math.atan2(way[1], way[0])), "wide": float(abs(a[1 if left else 0] - at)),
            "grip": float(grip), "high": float(handle[1] if handle else min(1.05, 0.5 * (leaf["z"][1] - leaf["z"][0]))),
            "out": float((leaf["t"][1] - leaf["t"][0]) / 2 + (handle[2] * 0.6 if handle else 0.0)), "handle": handle is not None,
            "low": float(leaf["z"][0]), "tall": float(leaf["z"][1] - leaf["z"][0]), "most": [-OPEN, OPEN]}


# ------------------------------------------------------------ finding them in the scene
def _cut_out(obj, faces):
    """The faces of a mesh become an object of their own, that hangs where the mesh hangs."""
    leaf = obj.copy()
    leaf.data = obj.data.copy()
    leaf.name = f"{obj.name} leaf"
    for collection in obj.users_collection:
        collection.objects.link(leaf)
    obj.data = obj.data.copy() if obj.data.users > 1 else obj.data
    for one, gone in ((leaf, ~faces), (obj, faces)):
        form = bmesh.new()
        form.from_mesh(one.data)
        form.faces.ensure_lookup_table()
        bmesh.ops.delete(form, geom=[form.faces[i] for i in np.flatnonzero(gone)], context="FACES")
        form.to_mesh(one.data)
        form.free()
        one.data.update()
    leaf[LEAF] = obj.name
    return leaf


def _limits(rig, bone, up):
    """How far the joint lets a leaf turn around the vertical, as (least, most), or None when it doesn't say."""
    for limit in bone.constraints:
        if limit.type != "LIMIT_ROTATION" or limit.mute:
            continue
        axes = (rig.matrix_world.to_3x3() @ bone.bone.matrix_local.to_3x3()).normalized()
        part = [axes.col[i].dot(up) for i in range(3)]
        axis = max(range(3), key=lambda i: abs(part[i]))
        name = "xyz"[axis]
        if not getattr(limit, f"use_limit_{name}"):
            continue
        ends = sorted(getattr(limit, f"{end}_{name}") * math.copysign(1.0, part[axis]) for end in ("min", "max"))
        if ends[1] - ends[0] > 0.5:
            return ends
    return None


def _by_bones(obj, rig, back):
    """[(bone, door)] for the leaves that are bones of a prop."""
    shape = _Shape(obj, back)
    if not shape.same or not obj.vertex_groups:
        return []
    names = [group.name for group in obj.vertex_groups]
    own = np.full(len(obj.data.vertices), -1)
    for vertex in obj.data.vertices:
        most = max(vertex.groups, key=lambda group: group.weight, default=None)
        if most is not None:
            own[vertex.index] = most.group
    of = own[shape.corners[shape.start]]
    pieces, found, floor = None, [], float(shape.points[:, 2].min())
    for bone in rig.pose.bones:
        line = {bone.name, *(child.name for child in bone.children_recursive)}
        faces = np.isin(of, [i for i, name in enumerate(names) if name in line])
        mine = np.isin(of, [i for i, name in enumerate(names) if name == bone.name])
        if not mine.any():
            continue
        leaf = None
        if pieces is None:
            pieces = shape.pieces()
        for piece in np.unique(pieces[mine]):       # the handles stand out of it: the board itself says how it lies
            one = _leaf(shape.of((pieces == piece) & mine), floor)
            if one is not None and (leaf is None or one["a"][1] - one["a"][0] > leaf["a"][1] - leaf["a"][0]):
                leaf = one
        leaf = leaf or _leaf(shape.of(mine), floor)
        if leaf is None and bone.parent is None:
            continue
        if leaf is None:                        # a board with its handle in one piece
            points = shape.of(mine)
            _, _, through = _flat(points)
            t = points[:, :2] @ through
            middle = np.median(t)
            leaf = _leaf(points[np.abs(t - middle) < 0.06], floor)
            if leaf is None:
                continue
        hinge = np.array(back @ rig.matrix_world @ bone.head)
        at, wide = float(hinge[:2] @ leaf["along"]), leaf["a"][1] - leaf["a"][0]
        if min(abs(at - leaf["a"][0]), abs(at - leaf["a"][1])) > 0.18 * wide:       # it doesn't hang there
            continue
        found.append((bone, _told(leaf, _handle(shape, pieces, faces, leaf), hinge), faces))
    return found


def _near(root, back, spot, leave):
    """What stands around a door, without the door itself: to see how far the leaf can go."""
    points, faces, start = [], [], 0
    for obj in root.children_recursive:
        if obj.type != "MESH" or not 0 < len(obj.data.polygons) < 400_000 or obj.hide_viewport:
            continue
        box = np.array([back @ obj.matrix_world @ Vector(corner) for corner in obj.bound_box])
        if ((box.max(0)[:2] < spot - 1.5) | (box.min(0)[:2] > spot + 1.5)).any():
            continue
        shape = _Shape(obj, back)
        flat = shape.points[shape.corners, :2]
        keep = ((np.minimum.reduceat(flat, shape.start) < spot + 1.6) & (np.maximum.reduceat(flat, shape.start) > spot - 1.6)).all(1)
        without = leave.get(obj.name)
        if without is not None:
            if without is True:
                continue
            keep &= ~without if len(without) == shape.count else True
        if keep.sum() > 120_000:
            continue
        ends = np.append(shape.start, len(shape.corners))
        points.append(shape.points)
        faces += [(shape.corners[ends[i]:ends[i + 1]] + start).tolist() for i in np.flatnonzero(keep)]
        start += len(shape.points)
    return BVHTree.FromPolygons(np.concatenate(points).tolist(), faces) if faces else None


def _opens(tree, door):
    """Whether there is an opening behind it, and not a wall that it is only painted on."""
    along = Vector((math.cos(door["way"]), math.sin(door["way"]), 0.0))
    out = Vector((-along.y, along.x, 0.0))
    return all(tree.ray_cast(Vector((*door["hinge"], door["low"] + high * door["tall"])) + along * part * door["wide"] + out * side * 0.3,
                             -out * side, 0.60)[0] is None
               for high in (0.3, 0.7) for part in (0.35, 0.65) for side in (-1.0, 1.0))


def _room(tree, door):
    """How far the leaf goes to each side before it meets something."""
    for side, end in enumerate((-1.0, 1.0)):
        free = 0.0
        for turn in range(15, 89, 8):
            angle = door["way"] + end * math.radians(turn)
            way = Vector((math.cos(angle), math.sin(angle), 0.0))
            begin = 0.15 * door["wide"]
            if any(tree.ray_cast(Vector((*door["hinge"], door["low"] + high * door["tall"])) + way * begin, way,
                                 0.97 * door["wide"] - begin)[0] is not None for high in (0.25, 0.5, 0.8)):
                break
            free = math.radians(turn)
        door["most"][side] = end * min(OPEN, free + (math.radians(3) if free > 1.4 else 0.0))


def find(root):
    """The doors of a thing: [{"part": name, what `_told` says, "obj": the leaf, or "rig" and "bone"}]. A leaf that is one
    mesh with its frame is cut out of it."""
    back = root.matrix_world.inverted()
    found = []
    for obj in list(root.children_recursive):
        if obj.type != "MESH" or not 0 < len(obj.data.polygons) < MOST_FACES:
            continue
        rig = obj.find_armature() or (obj.parent if obj.parent is not None and obj.parent.type == "ARMATURE" else None)
        said = [obj.name, obj.data.name, root.name] + ([rig.name, *(bone.name for bone in rig.data.bones)] if rig else [])
        if not any(NAMED.search(name) and not NOT.search(name) for name in said):
            continue
        if any(high - low < TALL[0] for low, high in [(min(c[i] for c in box), max(c[i] for c in box)) for box in
                                                      [[obj.matrix_world @ Vector(corner) for corner in obj.bound_box]] for i in (2,)]):
            continue
        if rig is not None and obj.vertex_groups:
            for bone, door, faces in _by_bones(obj, rig, back):
                limits = _limits(rig, bone, root.matrix_world.to_3x3() @ Vector((0, 0, 1)))
                found.append({**door, "rig": rig, "bone": bone.name, "mesh": obj, "faces": faces, "limits": limits,
                              "part": f"{obj.name} {bone.name}"})
            if found and found[-1].get("mesh") is obj:
                continue
        shape = _Shape(obj, back)
        if not shape.same:                      # a modifier changes its faces: they can't be told apart here
            continue
        cut = []
        for faces, leaf, handle in _leaves(shape):
            for child in obj.children if handle is None and faces.all() else ():        # the handle is an object of its own on it
                if child.type == "MESH" and len(child.data.polygons):
                    own = _Shape(child, back)
                    handle = handle or _handle(own, np.zeros(own.count, int), np.ones(own.count, bool), leaf)
            cut.append((faces, _told(leaf, handle)))
        gone = np.zeros(shape.count, bool)
        for faces, door in cut:
            own = faces[~gone]                  # the mesh has lost the leaves before this one
            leaf = obj if own.all() else _cut_out(obj, own)
            gone |= faces
            found.append({**door, "obj": leaf, "part": leaf.name, "limits": None})
    bpy.context.view_layer.update()
    for door in found:
        leave = ({one.name: True for one in (door["obj"], *door["obj"].children_recursive)} if "obj" in door
                 else {door["mesh"].name: door["faces"]})
        tree = _near(root, back, np.array(door["hinge"]), leave)
        if tree is not None:
            door["opens"] = _opens(tree, door)
            _room(tree, door)
        if door["limits"]:
            door["most"] = [max(door["most"][0], min(0.0, door["limits"][0])), min(door["most"][1], max(0.0, door["limits"][1]))]
    return [door for door in found if door.get("opens", True) and max(-door["most"][0], door["most"][1]) > math.radians(40)]


KEPT = ("part", "hinge", "way", "wide", "grip", "high", "out", "handle", "low", "tall", "most")


class Doors:
    """The doors of all things in the scene, and where their leaves are."""

    def __init__(self, scene):
        roots = [obj for obj in scene.objects if "assetloom_thing" in obj.keys()]
        self.found = {}                         # (thing, part) -> the door
        for root in roots:
            parent = root.parent
            while parent is not None and parent not in roots:
                parent = parent.parent
            if parent is not None:              # a part of a thing that is there already
                continue
            try:
                doors = find(root)
            except (RuntimeError, ValueError, np.linalg.LinAlgError) as exc:       # one odd prop must not close the tab
                print("Doors of", root.name, exc)
                continue
            back = root.matrix_world.inverted()
            for door in doors:
                door["root"] = root
                if "obj" in door:
                    door["rest"] = back @ door["obj"].matrix_world
                else:
                    door["rest"] = back @ door["rig"].matrix_world @ door["rig"].pose.bones[door["bone"]].matrix
                self.found[root.name, door["part"]] = door
        self.players = []                       # everybody who acts in the scene, see `turns`
        self.shown = {}
        self.used, self.serial = set(), 0       # see `tell`

    def about(self, name):
        return [{key: door[key] for key in KEPT} for (thing, _), door in self.found.items() if thing == name]

    def turns(self, key, players=None):
        """When somebody opens or closes it, and how far: of all who act in the scene, or of these."""
        found = []
        for one in self.players if players is None else players:
            if one.doll is None:
                continue
            begun = None
            for cue in one.take.cues:
                door = cue.live.get("door") if cue.enabled and cue.kind == "gesture" else None
                if door and (door["thing"], door["part"]) == key:
                    begun = begun or dict(one.doll.state(one.doll.duration).acts)
                    if cue.id in begun:
                        found.append((begun[cue.id], float(door["to"])))
        return found

    def angle(self, key, time):
        return swung(self.turns(key), time)

    def place(self, key, angle, side):
        """(where the hand takes it, the way out of the leaf there, the way to its free edge) in the world. `side`: 1 or -1,
        which face of the leaf."""
        door = self.found[key]
        world = door["root"].matrix_world
        way = door["way"] + angle
        along, out = Vector((math.cos(way), math.sin(way), 0.0)), Vector((-math.sin(way), math.cos(way), 0.0)) * side
        at = Vector((*door["hinge"], door["low"] + door["high"])) + along * door["grip"] + out * door["out"]
        turn = world.to_3x3().normalized()
        return world @ at, turn @ out, turn @ along

    def set(self, key, angle):
        """Turns a leaf. Returns the objects whose picture changed."""
        door = self.found[key]
        hinge = Vector((*door["hinge"], 0.0))
        now = (door["root"].matrix_world @ Matrix.Translation(hinge) @ Matrix.Rotation(angle, 4, "Z")
               @ Matrix.Translation(-hinge) @ door["rest"])
        if "obj" in door:
            door["obj"].matrix_world = now
            return [door["obj"], *door["obj"].children_recursive]
        rig = door["rig"]
        rig.pose.bones[door["bone"]].matrix = rig.matrix_world.inverted() @ now
        return [obj for obj in door["root"].children_recursive if obj.type == "MESH" and (obj.find_armature() == rig or obj.parent == rig)]

    def play(self, time):
        """Puts every leaf where it is at this time. Returns the objects that changed."""
        changed = []
        for key in self.found:
            angle = self.angle(key, time)
            if abs(self.shown.get(key, 0.0) - angle) < 1e-5:
                continue
            self.shown[key] = angle
            changed += self.set(key, angle)
        return changed

    def close(self):
        """Every leaf goes back to where it was modelled."""
        for key, angle in self.shown.items():
            if angle:
                self.set(key, 0.0)
        self.shown.clear()

    def tell(self, takes):
        """Which doors somebody opens or closes in these takes."""
        keys = {(door["thing"], door["part"]) for take in takes for cue in take.cues
                if cue.enabled and cue.kind == "gesture" and (door := cue.live.get("door"))} & set(self.found)
        self.used = keys

    def out_of_the_way(self):
        """The objects that are leaves: the ground is read without them, see `leaves`. What has bones is no ground anyway."""
        return {one.name for door in self.found.values() if "obj" in door for one in (door["obj"], *door["obj"].children_recursive)}

    def leaves(self, take, others=()):
        """Every door as a wall for the doll of this take, while it is shut: where it stands in the world, and its `turns`
        [(the cue that turns it, or when it is turned by somebody else, the angle it goes to)]."""
        found = []
        for key, door in self.found.items():
            world = door["root"].matrix_world
            hinge = world @ Vector((*door["hinge"], door["low"]))
            edge = world @ Vector((door["hinge"][0] + door["wide"] * math.cos(door["way"]), door["hinge"][1] + door["wide"] * math.sin(door["way"]),
                                   door["low"] + door["tall"]))
            turns = [(cue.id, float(cue.live["door"]["to"])) for cue in take.cues if cue.enabled and cue.kind == "gesture"
                     and cue.live.get("door") and (cue.live["door"]["thing"], cue.live["door"]["part"]) == key]
            turns += self.turns(key, others)
            found.append({"from": (hinge.x, hinge.y), "to": (edge.x, edge.y), "low": min(hinge.z, edge.z), "high": max(hinge.z, edge.z), "turns": turns})
        return found

    def keyed(self, first, last, fps):
        """For the saved copy: leaves that move get keys. Returns what undoes that."""
        made = []
        for key, door in self.found.items():
            turns = self.turns(key)
            if not turns:
                continue
            owner = door["obj"] if "obj" in door else door["rig"].pose.bones[door["bone"]]
            mode, before = owner.rotation_mode, owner.matrix_basis.copy()
            owner.rotation_mode = "QUATERNION"
            had = owner.id_data.animation_data.action if owner.id_data.animation_data else None
            old = None
            for index in range(last - first + 1):
                self.set(key, swung(turns, index / fps))
                if old is not None and owner.rotation_quaternion.dot(old) < 0:
                    owner.rotation_quaternion = -owner.rotation_quaternion
                old = owner.rotation_quaternion.copy()
                owner.keyframe_insert("rotation_quaternion", frame=first + index)
                owner.keyframe_insert("location", frame=first + index)
            made.append((owner, mode, before, had))

        def undo():
            for owner, mode, before, had in made:
                block = owner.id_data
                action = block.animation_data.action if block.animation_data else None
                if had is None and action is not None:
                    block.animation_data_clear()
                    if action.users == 0:
                        bpy.data.actions.remove(action)
                owner.rotation_mode, owner.matrix_basis = mode, before
            self.shown.clear()
        return undo

