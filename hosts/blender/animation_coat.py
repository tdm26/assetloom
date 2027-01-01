"""A jacket that a character takes off and puts on again.

It is shown by a copy on a few bones of its own: eight along each sleeve, two for the back, two for the fronts. The copy is
bound in the pose in which the jacket begins to come off, so nothing jumps. Then the fronts swing open around the armholes,
the sleeves slide down the arms while these go back, and one hand brings the jacket to the front, folded in half. Putting
it on is the same the other way round. Only jackets that are open in front, and only over something that covers the trunk.
"""
from contextlib import contextmanager
import math
import re

import bmesh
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


POINT = "assetloom_point"
CHANGES = ("MASK", "NODES", "SOLIDIFY", "WELD", "DECIMATE", "TRIANGULATE", "REMESH", "MIRROR", "ARRAY")     # which points there are


@contextmanager
def _unsmoothed(objects, whole=True):
    """With the points that the cloth itself has: smoothing is done after the bones. Without `whole`, as what hides or adds some of them leaves it."""
    off = [m for obj in objects for m in obj.modifiers if m.show_viewport and (m.type == "SUBSURF" or whole and m.type in CHANGES)]
    for one in off:
        one.show_viewport = False
    bpy.context.view_layer.update()
    try:
        yield bpy.context.evaluated_depsgraph_get()
    finally:
        for one in off:
            one.show_viewport = True


def frame_of(rig, bones):
    """(the middle between the shoulders, to the left, ahead) of the figure as it was made."""
    place = np.array(rig.matrix_world)
    one, other = (_put(place, np.array(rig.data.bones[bones[f"upper_arm_{side}"]].head_local)[None])[0] for side, _ in SIDES)
    left = (one - other) * (1.0, 1.0, 0.0)
    left /= np.linalg.norm(left)
    return (one + other) / 2, left, np.cross(left, UP)


def made_at(obj):
    return _put(np.array(obj.matrix_world), np.array([v.co for v in obj.data.vertices]).reshape(-1, 3))


def faces(cloth, left, ahead, face, points):
    """How far points lie in front (`face` 1) or in the back (-1) of a piece. The small of the back is ahead of the shoulders
    for many a body: there it is how far they lie behind the middle of the piece at their height."""
    if face > 0:
        return points @ ahead
    strip = cloth[np.abs(cloth @ left) < 0.06]
    levels = np.arange(strip[:, 2].min(), strip[:, 2].max() + 0.02, 0.02)
    line = [(level, (near.min() + near.max()) / 2) for level in levels if len(near := (strip @ ahead)[np.abs(strip[:, 2] - level) < 0.03]) > 1 and np.ptp(near) > 0.08]
    if not line:
        return -(points @ ahead)
    return np.interp(points[:, 2], *np.array(line).T) - points @ ahead


def zipper(rig, objects, bones, face=1):
    """Where a zipper runs down the front of something, or with `face` -1 down its back, or None: {"z", "x": its line, "top",
    "low", "points": of the first object, "neck": where the cloth ends above it, "whole": it opens it from the neck to the hem,
    "face"}. By the names of materials and meshes and by `_zippers` of animation_library, as the cloth was made."""
    middle, left, ahead = frame_of(rig, bones)
    found, mine, whole = [], np.zeros(0, int), made_at(objects[0]) - middle
    for obj in objects:
        slots = {number for number, slot in enumerate(obj.material_slots) if re.search(r"zip", slot.name, re.I)}
        known = obj.vertex_groups.get("AssetLoom zipper")
        picked = [v.index for v in obj.data.vertices if any(g.group == known.index for g in v.groups)] if known else sorted(
            {v for one in obj.data.polygons if one.material_index in slots for v in one.vertices})
        picked = np.array(picked, int)
        if re.search(r"zip", obj.name, re.I) and obj is not objects[0]:
            picked = np.arange(len(obj.data.vertices))
        if len(picked):
            points = made_at(obj)[picked] - middle
            near = (faces(whole, left, ahead, face, points) > (0.03 if face > 0 else 0.0)) & (np.abs(points @ left) < 0.03)
            found.append(points[near])
            if obj is objects[0]:
                mine = picked[near]
    points = np.concatenate(found) if found else np.zeros((0, 3))
    if len(points) < 8 or np.ptp(points[:, 2]) < 0.08:
        return None
    levels = np.arange(points[:, 2].min(), points[:, 2].max() + 0.02, 0.02)
    line = [(level, (near.min() + near.max()) / 2) for level in levels if len(near := (points @ left)[np.abs(points[:, 2] - level) < 0.015])]
    z, x = np.array(line).T
    cloth = whole
    front = cloth[(faces(cloth, left, ahead, face, cloth) > 0.02) & (np.abs(cloth @ left - np.interp(cloth[:, 2], z, x)) < 0.02) & (cloth[:, 2] < (0.06 if face > 0 else 0.20))]
    if not len(front):
        return None
    low, high, hem, neck = points[:, 2].min(), points[:, 2].max(), front[:, 2].min(), front[:, 2].max()
    return {"z": z, "x": x, "low": low, "top": high, "points": mine, "neck": neck, "face": face, "whole": low < hem + 0.07 and high > neck - 0.10}


def parted(mesh, rest, beside, region):
    """The mesh cut open where `beside` changes its sign, among the faces that lie in the region. Returns (which point each
    of its points was, on which side of the cut: 1, -1 or 0 for those that do not lie there)."""
    solid = bmesh.new()
    solid.from_mesh(mesh)
    was = solid.verts.layers.int.new("assetloom_was")
    solid.verts.ensure_lookup_table()
    for vertex in solid.verts:
        vertex[was] = vertex.index
    side = {}
    for face in solid.faces:
        points = [vertex.index for vertex in face.verts]
        if region[points].all():
            side[face.index] = 1 if beside[points].mean() > 0.0 else -1
    solid.faces.ensure_lookup_table()
    left = set(side)
    while left:                                 # where the halves are apart already, each keeps its own edge
        island, alone = [left.pop()], True
        for number in island:
            for edge in solid.faces[number].edges:
                near = {face.index for face in edge.link_faces}
                alone, near = alone and near <= side.keys(), near & left
                left -= near
                island += near
        ahead = sum(solid.faces[number].calc_area() * (side[number] > 0) for number in island) / max(1e-12, sum(solid.faces[number].calc_area() for number in island))
        if alone or ahead > 0.8 or ahead < 0.2:     # and a bow or a knot stays in one piece
            side.update(dict.fromkeys(island, 1 if ahead > 0.5 else -1))
    cut = [edge for edge in solid.edges if len({side.get(face.index, 0) for face in edge.link_faces} & {1, -1}) == 2]
    bmesh.ops.split_edges(solid, edges=cut)
    solid.verts.index_update()
    origin = np.array([vertex[was] for vertex in solid.verts])
    sides = np.array([next((side[face.index] for face in vertex.link_faces if face.index in side), 0) for vertex in solid.verts])
    solid.verts.layers.int.remove(was)
    solid.to_mesh(mesh)
    solid.free()
    return origin, sides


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
    GAP = 0.020                                 # between the skin and cloth that comes off
    anchor, flat = "back_l", FLAT               # the bone with the place that a hand holds, and how thick it is when it lies

    opens = True                                # in front, and comes off over the arms; what goes over the head does not
    later = 0.0                                 # seconds in which the hands go to it and the piece itself is still worn
    way, ZIP = "over", 1.5                      # with a zipper that has to be opened first: "zip", and the seconds for it

    def __init__(self, rig, name, objects, bones, zipped=None, kind="jacket"):
        """`bones`: role -> name of a bone, for "chest" and the joints of both arms. `zipped`: see `zipper`."""
        if self.opens:
            self.kind, self.way = kind, "zip" if zipped else "over" if kind == "jacket" else "open"
        self.zipped, self.comes_by_itself = zipped, self.way
        if self.way == "zip":
            self.later = 0.4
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
        self.names, self.cuts = self._names(), []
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
            known = obj.data.attributes.new(POINT, "INT", "POINT")
            known.data.foreach_set("value", np.arange(len(obj.data.vertices)))
            with _unsmoothed([obj], False) as graph:
                mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
            obj.data.attributes.remove(obj.data.attributes[POINT])
            self._cut(obj, mesh)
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
        # skin that isn't drawn while this is worn, see daztransfer. What shoes hide comes back as a part of its own, see Layer
        self.hides = [m for obj in rig.children_recursive if obj.type == "MESH" and obj not in objects and self.kind not in ("shoes", "socks") for m in obj.modifiers
                      if m.type == "MASK" and m.show_viewport and m.name in {f"Hidden under {one.name}"[:63] for one in objects}]
        self.points = np.zeros((1, 3))

    def _cut(self, obj, mesh):
        """Opens the cloth of the copy where it can be opened. Keeps which point each of its points was, and its side of the cut."""
        cut, was = self._opens(obj), np.arange(len(mesh.vertices))
        if POINT in mesh.attributes:            # which point of the cloth each one is: something can hide or double some
            mesh.attributes[POINT].data.foreach_get("value", was)
            mesh.attributes.remove(mesh.attributes[POINT])
        was = np.clip(was, 0, len(obj.data.vertices) - 1)
        origin, sides = parted(mesh, *(one[was] for one in cut)) if cut is not None else (np.arange(len(was)), np.zeros(len(was), int))
        self.cuts.append((was[origin], sides))

    def _opens(self, obj):
        """(the points as they were made, how far beside the cut, which of them lie near it), or None."""
        if self.zipped is None:
            return None
        middle, left, ahead = frame_of(self.rig, self.bones)
        rest = made_at(obj) - middle
        beside = rest @ left - np.interp(rest[:, 2], self.zipped["z"], self.zipped["x"])
        if obj is self.objects[0]:
            self.beside = np.where(beside > 0.0, 1, -1)
        return rest, beside, (np.abs(beside) < 0.06) & (faces(made_at(self.objects[0]) - middle, left, ahead, self.zipped["face"], rest) > 0.0) & (rest[:, 2] < self.zipped["top"] + 0.08)

    def _own_side(self, share, sides):
        """What lies on one side of the cut does not go with the bones of the other side."""
        for one, sign in SIDES:
            other = "r" if one == "l" else "l"
            for number, name in enumerate(self.names):
                if name.startswith(("front", "tie", "part")) and name.endswith(f"_{other}"):
                    mine, to = sides == sign, self.names.index(f"{name[:-1]}{one}")
                    share[mine, to] += share[mine, number]
                    share[mine, number] = 0.0
        return share

    def keep_out(self, body):
        """The cloth goes around the body on its way, not through it."""
        for copy in self.copies:
            keep = copy.modifiers.new("Around the body", "SHRINKWRAP")
            keep.target, keep.wrap_method, keep.wrap_mode, keep.offset = body, "TARGET_PROJECT", "OUTSIDE", 0.0
            copy.modifiers.move(len(copy.modifiers) - 1, 1)
            self.keeps.append(keep)

    def _names(self):
        return [f"{part}_{side}" for side, _ in SIDES for part in ("back", "front", "hood", *(("frontlow",) if self.zipped else ()), *(f"sleeve{k}" for k in range(SLEEVE)))]

    # ------------------------------------------------------------ how it is made
    def _joint(self, role, tail=False):
        bone = self.rig.pose.bones[self.bones[role]]
        return np.array(self.rig.matrix_world @ (bone.tail if tail else bone.head))

    def _line(self, side):
        arm = self.bones[f"upper_arm_{side}"]
        turn = (self.rig.matrix_world.to_3x3() @ self.rig.pose.bones[arm].matrix.to_3x3()) @ self.rest[arm].inverted()
        return Line([self._joint(f"{role}_{side}") for role in ("upper_arm", "forearm", "hand")] + [self._joint(f"hand_{side}", True)],
                    turn @ Vector(self.rolls[side]))

    def with_chest(self, point, chest, ahead):
        """Where a point of it is that goes with the chest: `chest` and `ahead` of the body now."""
        bound = self.bound
        turn = math.atan2(ahead[1], ahead[0]) - math.atan2(bound["ahead"][1], bound["ahead"][0])
        return chest + _about(np.zeros(3), turn)[:3, :3] @ (point - bound["chest"][:3, 3])

    def unzips(self, side, chest, ahead, right, H):
        """What each hand does first: this one runs the zipper down, the other one holds the cloth below."""
        top, low = (self.with_chest(end, chest, ahead) for end in self.bound["zip"])
        found = {}
        for one in "lr":
            out = right if one == "r" else -right
            hold = low + out * 0.045 * H + ahead * 0.015 * H, -out * 0.7 + ahead * 0.5 - UP * 0.3, ahead * 0.7 + out * 0.7
            pull = [(spot + out * 0.01 * H + ahead * 0.015 * H, -out * 0.8 + UP * 0.25 + ahead * 0.2, ahead) for spot in (top, low)]
            found[one] = [(0.0, 0.1, pull[0]), (0.45, 0.85, pull[1])] if one == side else [(0.0, 0.1, hold)]
        return found

    def unzips_behind(self, side, chest, ahead, right, H):
        """The same in the back: one hand runs it down from the neck as far as an arm gets over the shoulder, and the other
        one goes on from below. A zipper that begins lower is for one hand, while the other one holds the cloth."""
        top, low = (self.with_chest(end, chest, ahead) for end in self.bound["zip"])
        other, found = "l" if side == "r" else "r", {}
        high = top[2] > chest[2] + 0.06 * H             # within reach over the shoulder
        between = top + (low - top) * min(1.0, 0.10 * H / max(1e-6, top[2] - low[2]))

        def above(spot, one):
            out = right if one == "r" else -right
            return spot + out * 0.030 * H - ahead * 0.020 * H + UP * 0.01 * H, -UP * 0.45 - out * 0.85, -ahead * 0.9 + out * 0.3

        def below(spot, one, aside=0.030):
            out = right if one == "r" else -right
            return spot + out * aside * H - ahead * 0.025 * H, UP * 0.35 - out * 0.9, -ahead * 0.95 - UP * 0.2

        for one in "lr":
            out = right if one == "r" else -right
            around = low + out * 0.17 * H - ahead * 0.03 * H, -UP * 0.5 - ahead * 0.7, out
            if high and one == side:
                found[one] = [(0.0, 0.1, above(top, one)), (0.45, 0.5, above(between, one))]
            elif high:
                found[one] = [(0.0, 0.1, around), (0.35, 0.5, below(between, one)), (0.95, 0.7, below(low, one))]
            elif one == side:
                found[one] = [(0.0, 0.1, around), (0.1, 0.5, below(top, one)), (0.75, 0.8, below(low, one))]
            else:
                found[one] = [(0.0, 0.1, around), (0.1, 0.5, below(top, one, 0.05))]
        return found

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
        weights = np.pad(weights, ((0, 0), (0, len(self.names) - weights.shape[1])))      # a way that has no use for some of them
        for copy, points, obj, (origin, sides) in zip(self.copies, parts, self.objects, self.cuts):
            points = points[origin]
            copy.data.vertices.foreach_set("co", _put(np.linalg.inv(self.turn), points).ravel())
            if obj is self.objects[0]:
                own = self._own_side(weights[origin], sides)
                whole = own
            else:                               # a button goes with the cloth under it, as one
                near = np.argsort(((parts[0] - points.mean(0)) ** 2).sum(1))[:1 if self.zipped else 6]
                own = np.repeat(weights[near].mean(0)[None], len(points), 0)
                if np.ptp(points, axis=0).max() > 0.15:         # lace, a lining, a belt: every point with the cloth next to it
                    tree = KDTree(len(parts[0]))
                    for number, point in enumerate(parts[0]):
                        tree.insert(point, number)
                    tree.balance()
                    own = self._own_side(weights[[tree.find(point)[1] for point in points]], sides)
            for group, share in zip(copy.vertex_groups, own.T):
                group.remove(range(len(points)))
                for value in np.unique(np.round(share, 2)):
                    if value > 0.0:
                        group.add(np.flatnonzero(np.round(share, 2) == value).tolist(), float(value), "REPLACE")
            copy.data.update()
        cloth = parts[0]
        collar = self._grip_point(cloth, middle, ahead, left, weights)
        self.bound = {"middle": middle, "ahead": ahead, "left": left, "joints": joints, "collar": collar, "chest": self._chest(), "lines": lines,
                      "wide": float(np.linalg.norm(joints["l"] - joints["r"])), "points": cloth[self.cuts[0][0]]}
        if self.zipped is not None:
            teeth = cloth[self.zipped["points"]] if len(self.zipped["points"]) else cloth[np.abs((cloth - middle) @ left) < 0.02]
            there = (teeth - middle) @ ahead * self.zipped["face"] > 0.0
            teeth = teeth[there] if there.any() else teeth
            self.bound["zip"] = [teeth[teeth[:, 2] >= np.percentile(teeth[:, 2], 95)].mean(0), teeth[teeth[:, 2] <= np.percentile(teeth[:, 2], 5)].mean(0)]
        self.sleeve = {side: [lines[side].frame(along).copy() for along in self.stops[side]] for side, _ in SIDES} if "sleeve0_l" in self.names else {}
        self.copy_side = whole.argmax(1)
        self._bound_more()
        self.points = np.array([collar])
        self.lain = self._flat()

    def _bound_more(self):
        pass

    def _grip_point(self, cloth, middle, ahead, left, weights):
        """The collar, in the middle of the back."""
        below = cloth[:, 2] < middle[2] + 0.13 if self.hooded else np.ones(len(cloth), bool)
        trunk = below & (weights[:, [n for n, one in enumerate(self.names) if "sleeve" not in one]].sum(1) > 0.9)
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
        self.stops, self.hooded = {}, cloth[:, 2].max() > middle[2] + 0.22
        hood = ease((cloth[:, 2] - middle[2] - 0.11) / 0.07) * self.hooded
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
            half = half * (1.0 - front) + (sign * (across if self.zipped is None else self.beside) > 0.0) * front
            found[:, place[f"back_{side}"]] = trunk * half * (1.0 - front)
            found[:, place[f"front_{side}"]] = trunk * half * front
            if self.zipped is not None:         # it opens from the top down
                low = np.clip(np.interp((cloth - middle)[:, 2], (self.zipped["low"], self.zipped["top"]), (1.0, 0.0)), 0.0, 1.0)
                found[:, place[f"frontlow_{side}"]] = trunk * half * front * low
                found[:, place[f"front_{side}"]] *= 1.0 - low
            for part in ("back", "front", *(("frontlow",) if self.zipped else ())):
                found[:, place[f"{part}_{side}"]] *= 1.0 - hood
            found[:, place[f"hood_{side}"]] = trunk * ease(0.5 + sign * across / 0.08) * hood
        return found / np.maximum(1e-9, found.sum(1))[:, None]

    # ------------------------------------------------------------ where its bones are
    def _folded(self, fold, open_, low=None, hood=1.4):
        """The trunk in the pose of binding, folded in half around the middle of the back and with open fronts. Its hood falls back."""
        made, neck, falls = {}, np.eye(4), np.eye(4)
        neck[:3, 3] = self.bound["collar"]
        falls[:3, :3] = np.array(Matrix.Rotation(-1.9 * hood, 3, Vector(self.bound["left"])))
        for side, sign in SIDES:
            back = _about(self.bound["collar"], -sign * fold)
            made[f"back_{side}"] = back
            made[f"hood_{side}"] = back @ neck @ falls @ np.linalg.inv(neck)
            made[f"front_{side}"] = back @ _about(self.bound["joints"][side], sign * open_)
            if self.zipped is not None:
                made[f"frontlow_{side}"] = back @ _about(self.bound["joints"][side], sign * (open_ if low is None else low))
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
        place = {group.index: made[group.name] for group in copy.vertex_groups if group.name in made}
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
        first, bound, tau = tau, self.bound, tau - (self.ZIP if self.way == "zip" else 0.0)
        open_, slid = ease((tau - 0.55) / 0.8) * 1.15 + ease((tau - 1.5) / 0.9) * 0.35, ease((tau - 1.35) / 1.15)
        opened = [max(float(open_), 0.30 * float(ease((first - begins) / 0.5))) for begins in (0.5, 1.15)] if self.way == "zip" else [open_]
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
        for name, one in self._folded(0.0, *opened, hood=1.2 * float(ease((first - 0.3) / 0.9))).items():
            made[name] = place @ worn @ one
        share = float(ease((tau - 2.55) / 1.2))
        if share > 0.0:
            held = self._hanging(hand, face)
            made = {name: _mix(one, held[name], share, bound["collar"]) for name, one in made.items()}
        self.near = float(ease((first - self.later) / 0.5)) * (1.0 - share)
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
        for mask in self.hides:
            mask.show_viewport = mask.show_render = not used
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
        for block in (coat.frame, *coat.objects, *coat.copies, *{key.id_data for key in coat.under}, *{mask.id_data for mask in coat.hides}):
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
        for mask in coat.hides:
            for frame, used in self.changes:
                mask.show_viewport = mask.show_render = not used
                mask.keyframe_insert("show_viewport", frame=frame)
                mask.keyframe_insert("show_render", frame=frame)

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
