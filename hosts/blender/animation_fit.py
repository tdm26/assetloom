"""Check how the clothes of a character sit once they are on, and repair what can be repaired without asking.

Where two pieces lie over each other, the one nearer to the skin is the inner one. A patch of it that shows through
the outer piece, with covered cloth all around it, is a fault: it is moved under the outer piece, as a shape key of its
own. Cloth that comes out at an opening (a collar, a sleeve, a hem) is joined to cloth that nothing covers, and stays."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

NEAR = 0.03             # pieces closer than this lie over each other, in metres
KEY = "AssetLoom under "
_MOST = 0.04            # a point is never moved further than this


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
            many = int(patch.sum())
            if not many or many > 0.45 * max(1, covered + many):       # mostly outside: it is worn that way
                continue
            move = np.clip(inner.far[patch] - room[patch], 0.0, _MOST)
            ob = inner.ob
            if ob.data.shape_keys is None:
                ob.shape_key_add(name="Basis", from_mix=False)
            key = ob.shape_key_add(name=(KEY + outer.ob.name)[:60], from_mix=False)
            back = np.array(ob.matrix_world.inverted())[:3, :3]
            shift = -(inner.way[patch] * move[:, None]) @ back.T
            for index, by in zip(np.nonzero(patch)[0], shift):
                key.data[index].co = key.data[index].co + Vector(by)
            key.value = 1.0
            inner.points[patch] -= inner.way[patch] * move[:, None]
            inner.far[patch] -= move
            done.append({"inner": ob.name, "outer": outer.ob.name, "points": many, "deepest": round(float(move.max()) * 1000, 1)})
    return done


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
