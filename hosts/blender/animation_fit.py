"""Check how the clothes of a character sit once they are on, and repair what can be repaired without asking.

Where two pieces lie over each other, the one nearer to the skin is the inner one. A patch of it that shows through
the outer piece, with covered cloth all around it, is a fault: it is moved under the outer piece, as a shape key of its
own. Cloth that comes out at an opening (a collar, a sleeve, a hem) is joined to cloth that nothing covers, and stays.

Under a jacket a wide shirt may stand out so far, and down to the hem, that this finds nothing. There `_pierced` looks
along the line from the skin to each point: cloth that goes straight through the jacket is tucked in, a hood that lies
on its back came out at the neck and stays."""
import re

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from animation_coat import is_jacket

NEAR = 0.03             # pieces closer than this lie over each other, in metres
KEY = "AssetLoom under "
_MOST = 0.04            # a point is never moved further than this
_ARM = re.compile(r"(?i)shldr(?!.*collar)|upper_?arm|fore_?arm|hand|thumb|index|mid\d|ring\d|pinky|carpal")
_LOOSE = 0.07           # the same for a wide shirt under a jacket


def _rest(ob):
    """The points of a mesh as its shape keys leave them, in the world, while its character stands as it was loaded."""
    count = len(ob.data.vertices)
    flat = np.empty(count * 3, np.float32)
    keys = ob.data.shape_keys
    if keys is not None and len(keys.key_blocks) > 1:
        mix = ob.shape_key_add(name="AssetLoom mix", from_mix=True)
        mix.data.foreach_get("co", flat)
        ob.shape_key_remove(mix)
    else:
        ob.data.vertices.foreach_get("co", flat)
    world = np.array(ob.matrix_world)
    return flat.reshape(-1, 3).astype(np.float64) @ world[:3, :3].T + world[:3, 3]


def _skin(body):
    points = _rest(body)
    polygons = [tuple(p.vertices) for p in body.data.polygons]
    return BVHTree.FromPolygons([Vector(p) for p in points], polygons)


def _off_skin(tree, points):
    """How far each point is from the skin (below it counts as 0), and the way from the skin to it."""
    far = np.zeros(len(points))
    way = np.zeros((len(points), 3))
    for index, point in enumerate(points):
        spot, normal, _face, distance = tree.find_nearest(Vector(point))
        if spot is None:
            far[index] = 1.0
            continue
        out = np.array(point) - np.array(spot)
        inside = float(out @ np.array(normal)) < 0.0
        far[index] = 0.0 if inside else distance
        way[index] = np.array(normal) if inside or distance < 1e-6 else out / distance
    return far, way


class _Piece:
    def __init__(self, ob, tree):
        self.ob = ob
        self.points = _rest(ob)
        self.far, self.way = _off_skin(tree, self.points)
        self.low, self.high = self.points.min(axis=0) - NEAR, self.points.max(axis=0) + NEAR
        self.kd = KDTree(len(self.points))
        for index, point in enumerate(self.points):
            self.kd.insert(point, index)
        self.kd.balance()
        edges = np.empty(len(ob.data.edges) * 2, np.int32)
        ob.data.edges.foreach_get("vertices", edges)
        self.edges = edges.reshape(-1, 2)

    def surface(self):
        """Its surface as it is now, for rays."""
        return BVHTree.FromPolygons([Vector(p) for p in self.points], [tuple(p.vertices) for p in self.ob.data.polygons])


def _under(inner, outer):
    """(points of `inner` that show through `outer` as a patch, how far from the skin each may be at most)."""
    count = len(inner.points)
    covered = np.zeros(count, bool)         # the outer piece lies over it
    shows = np.zeros(count, bool)           # the outer piece is around it, and it is further out
    room = np.zeros(count)
    box = np.all((inner.points > outer.low) & (inner.points < outer.high), axis=1)
    for index in np.nonzero(box)[0]:
        near = [hit[1] for hit in outer.kd.find_range(inner.points[index], NEAR)]
        if len(near) < 3:
            continue
        far = outer.far[near]
        if inner.far[index] < far.max() - 0.0002:
            covered[index] = True
        else:
            shows[index] = True
            room[index] = max(0.0003, min(far.min() - 0.001, far.max() - 0.002))
    free = ~covered & ~shows
    # what shows and is joined to free cloth comes out at an opening
    out = free.copy()
    a, b = inner.edges[:, 0], inner.edges[:, 1]
    for _round in range(400):
        grow = np.zeros(count, bool)
        grow[b[out[a] & shows[b] & ~out[b]]] = True
        grow[a[out[b] & shows[a] & ~out[a]]] = True
        if not grow.any():
            break
        out |= grow
    return shows & ~out, room, int(covered.sum())


def _arms(ob):
    """Which points of a mesh follow an arm or a hand more than anything else."""
    arm = {group.index for group in ob.vertex_groups if _ARM.search(group.name)}
    return np.array([sum(one.weight for one in v.groups if one.group in arm) > 0.5 * sum(one.weight for one in v.groups)
                     for v in ob.data.vertices], bool) if arm else np.zeros(len(ob.data.vertices), bool)


def _trunk(body, piece):
    """(far, way) of a piece, where the cloth of the trunk is measured from the trunk, however near an arm hangs."""
    arm, cloth = _arms(body), ~_arms(piece.ob)
    faces = [tuple(p.vertices) for p in body.data.polygons if not arm[list(p.vertices)].any()] if arm.any() else []
    far, way = piece.far.copy(), piece.way.copy()
    if faces and cloth.any():
        tree = BVHTree.FromPolygons([Vector(p) for p in _rest(body)], faces)
        far[cloth], way[cloth] = _off_skin(tree, piece.points[cloth])
    return far, way


def _pierced(inner, outer):
    """(points of `inner` that stand through the jacket `outer`, how far from the skin each may be, how many it covers)."""
    count = len(inner.points)
    covered, shows, room = np.zeros(count, bool), np.zeros(count, bool), np.zeros(count)
    surface = outer.surface()
    box = np.all((inner.points > outer.low - _LOOSE) & (inner.points < outer.high + _LOOSE), axis=1)
    for index in np.nonzero(box)[0]:
        far, way = inner.far[index], Vector(inner.way[index])
        if way.length < 0.5:
            continue
        skin, at, hits = Vector(inner.points[index]) - way * far, 0.0, []
        while len(hits) < 8:                                        # a lining and the cloth are two
            hit = surface.ray_cast(skin + way * at, way, far + NEAR - at)
            if hit[0] is None:
                break
            at += hit[3]
            hits.append(at)
            at += 0.0005
            if at >= far + NEAR:
                break
        if hits and hits[-1] > far:
            covered[index] = True
        elif hits:
            shows[index], room[index] = True, max(0.0003, hits[0] - 0.003)
    # each patch: does it go over into cloth under the jacket, or into cloth that nothing covers?
    label = np.arange(count)
    a, b = inner.edges[:, 0], inner.edges[:, 1]
    inside = shows[a] & shows[b]
    one, two = a[inside], b[inside]
    for _round in range(2000):
        low = np.minimum(label[one], label[two])
        if np.array_equal(label[one], label[two]):
            break
        np.minimum.at(label, one, low)
        np.minimum.at(label, two, low)
    under, free = np.zeros(count, int), np.zeros(count, int)
    for here, there in ((a, b), (b, a)):
        edge = shows[here] & ~shows[there]
        np.add.at(under, label[here[edge & covered[there]]], 1)
        np.add.at(free, label[here[edge & ~covered[there]]], 1)
    return shows & (under > free)[label], room, int(covered.sum())


def _agree(piece):
    """Points whose way off the skin is that of the cloth around them. In an armpit some point to the arm, some to the chest."""
    a, b = piece.edges[:, 0], piece.edges[:, 1]
    total = piece.way.copy()
    for _round in range(3):
        next_ = total.copy()
        np.add.at(next_, a, total[b])
        np.add.at(next_, b, total[a])
        total = next_ / np.maximum(1e-9, np.linalg.norm(next_, axis=1))[:, None]
    return np.einsum("ij,ij->i", total, piece.way) > 0.8


def _smooth(piece, shift, patch):
    """The cloth beside a patch goes along a little, so that no step is left where it ends."""
    a, b = piece.edges[:, 0], piece.edges[:, 1]
    many = np.maximum(1, np.bincount(np.concatenate((a, b)), minlength=len(shift)))[:, None]
    for _round in range(12):
        total = np.zeros_like(shift)
        np.add.at(total, a, shift[b])
        np.add.at(total, b, shift[a])
        shift = np.where(patch[:, None], shift, total / many)
    return shift


def repair(body, garments):
    """Look at every pair of these pieces and move what shows through under what covers it. Returns what was done:
    [{"inner", "outer", "points", "deepest"}], the deepest in millimetres."""
    garments = [ob for ob in garments if ob is not None and ob.type == "MESH" and len(ob.data.vertices) > 2]
    if body is None or len(garments) < 2:
        return []
    tree = _skin(body)
    pieces = [_Piece(ob, tree) for ob in garments]
    done = []
    for first in range(len(pieces)):
        for second in range(first + 1, len(pieces)):
            a, b = pieces[first], pieces[second]
            if np.any(a.low > b.high) or np.any(b.low > a.high):
                continue
            # the inner one: nearer to the skin where the two lie over each other
            over_a = [i for i in np.nonzero(np.all((a.points > b.low) & (a.points < b.high), axis=1))[0][::7]
                      if b.kd.find(a.points[i])[2] < NEAR]
            if len(over_a) < 8:
                continue
            near_b = [b.kd.find(a.points[i])[1] for i in over_a]
            inner, outer = (a, b) if np.median(a.far[over_a]) <= np.median(b.far[near_b]) else (b, a)
            patch, room, covered = _under(inner, outer)
            most = _MOST
            if is_jacket(outer.ob.name):
                nearest = inner.far, inner.way
                inner.far, inner.way = _trunk(body, inner)
                wide, space, lies = _pierced(inner, outer)
                if wide.sum() > patch.sum():
                    patch, room, covered, most = wide, space, lies, _LOOSE
                else:
                    inner.far, inner.way = nearest
            many = int(patch.sum())
            if not many or many > 0.45 * max(1, covered + many):       # mostly outside: it is worn that way
                continue
            move = np.clip(inner.far[patch] - room[patch], 0.0, most)
            ob = inner.ob
            if ob.data.shape_keys is None:
                ob.shape_key_add(name="Basis", from_mix=False)
            key = ob.shape_key_add(name=(KEY + outer.ob.name)[:60], from_mix=False)
            back = np.array(ob.matrix_world.inverted())[:3, :3]
            shift = np.zeros((len(inner.points), 3))
            shift[patch] = -inner.way[patch] * move[:, None]
            if most == _LOOSE:
                shift = _smooth(inner, shift, patch & _agree(inner))
            for index in np.nonzero(np.abs(shift).max(axis=1) > 1e-6)[0]:
                key.data[index].co = key.data[index].co + Vector(back @ shift[index])
            key.value = 1.0
            inner.points += shift
            inner.far[patch] -= move
            done.append({"inner": ob.name, "outer": outer.ob.name, "points": many, "deepest": round(float(move.max()) * 1000, 1)})
    return done


def loosen(pressed):
    """What the bridge pressed under other clothes (daztransfer.PRESSED) becomes a shape key like those of repair(), so
    that it can spring back when the piece on top is taken off. It looks the same as before."""
    import bpy
    for (inner, outer), by in pressed.items():
        ob = bpy.data.objects.get(inner)
        by = {index: shift for index, shift in by.items() if shift.length > 1e-6}
        if ob is None or not by or max(by) >= len(ob.data.vertices):
            continue
        if ob.data.shape_keys is None:
            ob.shape_key_add(name="Basis", from_mix=False)
        for data in [ob.data.vertices] + [key.data for key in ob.data.shape_keys.key_blocks]:
            for index, shift in by.items():
                data[index].co -= shift
        key = ob.shape_key_add(name=(KEY + outer)[:60], from_mix=False)
        for index, shift in by.items():
            key.data[index].co += shift
        key.value = 1.0
        ob.data.update()
    pressed.clear()


def worn(rig):
    """The pieces this character wears: meshes that follow its bones and are not its body."""
    import bpy
    found = []
    for ob in bpy.data.objects:
        if ob.type == "MESH" and ob.get("assetloom_worn") and ob.find_armature() == rig:
            found.append(ob)
    return found


def said(done):
    """What was repaired, for the person."""
    if not done:
        return ""
    points = sum(one["points"] for one in done)
    def plain(name):
        return name[:-5] if name.endswith(" Mesh") else name
    pairs = ", ".join(sorted({f"{plain(one['inner'])} under {plain(one['outer'])}" for one in done}))
    return f"Fit checked: {points} point{'' if points == 1 else 's'} that showed through were tucked in ({pairs})"
