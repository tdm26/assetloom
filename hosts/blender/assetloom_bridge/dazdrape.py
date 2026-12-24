"""Lets clothing fall and fold in the pose a DAZ character has, as dForce does in DAZ Studio. Blender's own cloth
lets a leg cut through a skirt when it moves fast, so this has a solver of its own. What it makes is a shape key,
"Draped", on the clothing."""
import re

import bpy
import numpy as np

KEY = "Draped"
POSES, STEPS, REST = 12, 4, 30       # poses on the way from the rest pose, steps for each, steps to come to rest
PULLS, LOSS = 30, 0.985               # small steps in each, and the speed that is left after one
AIR = 0.002                          # meters between body and cloth
GRAVITY, DT = 9.8, 1 / 30


def is_cloth(ob):
    """Did DAZ Studio have it as dForce clothing? Diffeomorphic makes a pin group for that."""
    return ob.type == "MESH" and "dForce Pin" in ob.vertex_groups


def pieces(rig, body, active=None):
    """(what to drape, what else is worn): the character's dForce clothing, or the piece that is active when it has
    none."""
    worn = [o for o in rig.children_recursive if o.type == "MESH" and o != body and o.data.polygons
            and not o.hide_get() and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)
            and not re.search(r"hair|lash|brow|tear|eye|mouth", o.name, re.I)]
    cloth = [o for o in worn if is_cloth(o)] or [o for o in worn if o == active]
    return cloth, [o for o in worn if o not in cloth and len(o.data.vertices) < 60000]


def undo(rig):
    """Take the draping away. Returns from how many pieces."""
    n = 0
    for o in rig.children_recursive:
        keys = o.type == "MESH" and o.data.shape_keys
        if keys and KEY in keys.key_blocks:
            o.shape_key_remove(keys.key_blocks[KEY])
            if len(keys.key_blocks) == 1:           # only the base is left
                o.shape_key_clear()
            n += 1
    return n


def _co(points):
    out = np.empty(len(points) * 3, dtype=np.float32)
    points.foreach_get("co", out)
    return out.reshape(-1, 3)


class _Bare:
    """The objects without the modifiers that change the number of points, for as long as it lasts."""

    def __init__(self, obs):
        self.off = [m for o in obs for m in o.modifiers if m.type != "ARMATURE" and m.show_viewport]

    def __enter__(self):
        for m in self.off:
            m.show_viewport = False

    def __exit__(self, *_):
        for m in self.off:
            m.show_viewport = True


def _shapes(context, obs):
    """Where the points of the objects are now, in the world."""
    context.view_layer.update()
    graph, out = context.evaluated_depsgraph_get(), []
    for o in obs:
        ev = o.evaluated_get(graph)
        m = np.array(ev.matrix_world, dtype=np.float32)
        co = _co(ev.data.vertices)
        if len(co) != len(o.data.vertices):
            raise ValueError("%s changes its number of points" % o.name)
        out.append(co @ m[:3, :3].T + m[:3, 3])
    return out


def _on_the_way(context, rig, obs):
    """The shapes of the objects from the rest pose to the present one. The pose is the same afterwards."""
    from mathutils import Matrix, Quaternion
    bones = [(b, b.matrix_basis.copy()) for b in rig.pose.bones]
    bones = [(b, m) for b, m in bones if m != Matrix()]
    anim = rig.animation_data
    action, slot = (anim.action, getattr(anim, "action_slot", None)) if anim else (None, None)
    out = []
    try:
        if action:
            anim.action = None                 # it would put the bones back
        for i in range(POSES + 1):
            for b, m in bones:
                loc, rot, scale = m.decompose()
                b.matrix_basis = Matrix.LocRotScale(loc * (i / POSES), Quaternion().slerp(rot, i / POSES), scale)
            out.append(_shapes(context, obs))
    finally:
        for b, m in bones:
            b.matrix_basis = m
        if action:
            anim.action = action
            if slot is not None:
                anim.action_slot = slot
        context.view_layer.update()
    return out


def _faces(ob):
    return [tuple(p.vertices) for p in ob.data.polygons]


def _held(ob, start, tree):
    """How firmly each point follows the body, 0 to 1: as dForce says, and where the clothing lies close to the skin."""
    held = np.zeros(len(start), dtype=np.float32)
    group = ob.vertex_groups.get("dForce Pin")
    if group:
        for v in ob.data.vertices:
            for g in v.groups:
                if g.group == group.index:
                    held[v.index] = g.weight
    far = np.array([tree.find_nearest(co)[3] or 0.0 for co in start.tolist()], dtype=np.float32)
    return np.maximum(held, np.clip((0.010 - far) / 0.007, 0, 1) * 0.9)


def _pairs(ob):
    """(edges, the two points across each edge): what keeps the cloth's size, and what keeps it from creasing."""
    me = ob.data
    edges = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    across, sides = {}, []
    for p in me.polygons:
        v = list(p.vertices)
        if len(v) == 4:
            sides += [(v[0], v[2]), (v[1], v[3])]
        for i, key in enumerate(p.edge_keys):
            others = [x for x in v if x not in key]
            if key in across:
                # in a grid of squares the point straight on, in triangles the tip
                for x, y in zip(across[key], others if len(others) == 1 else reversed(others)):
                    sides.append((x, y))
            else:
                across[key] = others
    return edges, np.array(sides or np.zeros((0, 2)), dtype=np.int64)


def _islands(n, edges):
    """A number for each point, the same for all that hang together."""
    name = np.arange(n)
    while True:
        low = np.minimum(name[edges[:, 0]], name[edges[:, 1]])
        new = name.copy()
        np.minimum.at(new, edges[:, 0], low)
        np.minimum.at(new, edges[:, 1], low)
        new = new[new]
        if (new == name).all():
            return name
        name = new


def _sewn(co, edges):
    """Edges that hold loose parts (buttons, a belt, a frill) to the piece they lie on."""
    from mathutils.kdtree import KDTree
    name = _islands(len(co), edges)
    names, size = np.unique(name, return_counts=True)
    out, rest = [], [int(x) for x in names[np.argsort(-size)]]
    for i, part in enumerate(rest[1:], 1):
        bigger = np.flatnonzero(np.isin(name, rest[:i]))
        tree = KDTree(len(bigger))
        for v in bigger.tolist():
            tree.insert(co[v], v)
        tree.balance()
        mine = np.flatnonzero(name == part)
        near = sorted((d, v, w) for v in mine.tolist() for _c, w, d in tree.find_n(co[v], 3))
        out += [(v, w) for d, v, w in near if d < max(0.004, near[min(8, len(near) - 1)][0])]
    return np.array(out or np.zeros((0, 2)), dtype=np.int64)


class _Pull:
    """Moves pairs of points towards the distance they had."""

    def __init__(self, n, co, *kinds):
        self.a = np.concatenate([k[0][:, 0] for k in kinds])
        self.b = np.concatenate([k[0][:, 1] for k in kinds])
        self.long = np.concatenate([np.full(len(k[0]), k[1]) for k in kinds])
        self.short = np.concatenate([np.full(len(k[0]), k[2]) for k in kinds])
        self.rest = np.linalg.norm(co[self.a] - co[self.b], axis=1)
        count = np.bincount(self.a, self.long, n) + np.bincount(self.b, self.long, n)
        self.share, self.n = 1.6 / np.maximum(count, 1), n

    def __call__(self, x):
        d = [c.take(self.b) - c.take(self.a) for c in x.T]
        far = np.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) + 1e-9
        off = 1 - self.rest / far
        off *= np.where(off > 0, self.long, self.short) * 0.5
        for k in range(3):
            d[k] *= off
            x[:, k] += (np.bincount(self.a, d[k], self.n) - np.bincount(self.b, d[k], self.n)) * self.share


def _nearest(tree, points, reach):
    """For each point the nearest spot on a surface, the way out of it there, and whether there is one in reach."""
    spot, out, near = np.zeros_like(points), np.zeros_like(points), np.zeros(len(points), dtype=bool)
    for n, co in enumerate(points.tolist()):
        c, normal, _i, _d = tree.find_nearest(co, reach)
        if c is not None:
            spot[n], out[n], near[n] = c, normal, True
    return spot, out, near


def _between(shapes, i, part):
    return shapes[i] * (1 - part) + shapes[min(i + 1, len(shapes) - 1)] * part


def _one(meshes):
    """Several (points, faces) as one."""
    points, faces, n = [], [], 0
    for co, fs in meshes:
        points.append(co)
        faces += [tuple(v + n for v in f) for f in fs]
        n += len(co)
    return np.concatenate(points).tolist(), faces


def _fall(ob, way, skins, faces, under=()):
    """Where the points of the clothing end up. ``way``: its shapes when it only follows the bones, from the rest pose
    on; ``skins``: the body's; ``under``: (shapes, faces, how it ends) of the clothing below it. It is moved along with
    them, and falls, keeps its size and stays outside of what is below it.
    Yields how far it is, 0 to 1, and returns the points."""
    from mathutils.bvhtree import BVHTree
    start = way[0].astype(np.float64)
    edges, sides = _pairs(ob)
    pull = _Pull(len(start), start, (edges, 1.0, 0.6), (_sewn(start, edges), 1.0, 1.0))
    smooth = _Pull(len(start), start, (sides, 0.4, 0.4))
    held = _held(ob, start, BVHTree.FromPolygons(skins[0].tolist(), faces)).astype(np.float64)[:, None]
    x, v, before = start.copy(), np.zeros_like(start), start
    layer = None
    if under:                                  # only where it starts outside of them: a collar can go below a scarf
        layer = BVHTree.FromPolygons(*_one([(u[0][0], u[1]) for u in under]))
        spot2, out2, outside = _nearest(layer, start, 0.12)
        outside &= ((start - spot2) * out2).sum(1) > 0
    total, h = POSES * STEPS + REST, DT / PULLS
    for step in range(1, total + 1):
        at = min(step / STEPS, POSES)
        i = min(int(at), POSES - 1)
        part = at - i
        goal = _between(way, i, part)
        if step <= POSES * STEPS:
            tree = BVHTree.FromPolygons(_between(skins, i, part).tolist(), faces)
        if under and step <= POSES * STEPS + 1:
            layer = BVHTree.FromPolygons(*_one([
                (_between(u[0], i, part) if step <= POSES * STEPS or u[2] is None else u[2], u[1]) for u in under]))
        ahead = x + goal - before + v * DT * 0.5
        spot, out, near = _nearest(tree, ahead, 0.12)
        if under:
            spot2, out2, near2 = _nearest(layer, ahead, 0.05)
            near2 &= outside
        move, before = (goal - before) / PULLS, goal
        for turn in range(PULLS):                                 # small steps keep it from stretching
            x += move
            old = x.copy()
            v[:, 2] -= GRAVITY * h
            x += v * h
            pull(x)
            if turn % 3 == 0:
                smooth(x)
            x += (goal - move * (PULLS - 1 - turn) - x) * held * 0.2
            deep = np.where(near, np.einsum("ij,ij->i", x - spot, out) - AIR, 1)
            on = deep < 0
            x[on] -= out[on] * deep[on, None]
            if under:
                deep = np.where(near2, np.einsum("ij,ij->i", x - spot2, out2) - AIR, 1)
                x[deep < 0] -= out2[deep < 0] * deep[deep < 0, None]
            v = (x - old) / h * LOSS
            v[on] *= 0.3                                          # it rubs on the skin
        yield step / total
    for _ in range(8):                                           # between its points it can still cut the skin
        middle = (x[edges[:, 0]] + x[edges[:, 1]]) / 2
        push, times = np.zeros_like(x), np.zeros(len(x))
        for (a, b), co in zip(edges.tolist(), middle.tolist()):
            c, normal, _i, _d = tree.find_nearest(co, 0.05)
            if c is not None:
                deep = AIR - (normal.x * (co[0] - c.x) + normal.y * (co[1] - c.y) + normal.z * (co[2] - c.z))
                if deep > 0:
                    for p in (a, b):
                        push[p] += np.array(normal) * deep
                        times[p] += 1
        if not times.any():
            break
        x += push / np.maximum(times, 1)[:, None]
    return x


def _by_layer(way, faces, clothes):
    """The numbers of the clothes from the skin outwards."""
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons(way[0][0].tolist(), faces)
    far = [np.median([tree.find_nearest(co)[3] or 0.0 for co in way[0][n + 1][::7].tolist()]) for n in range(len(clothes))]
    return sorted(range(len(clothes)), key=lambda n: far[n])


def drape(context, rig, body, clothes, others=()):
    """Drape the clothes in the character's present pose. A generator: yields how far it is, 0 to 1, and returns the
    objects that were draped. ``others``: what else it wears, which stays as it is. The scene only changes at its start and when a piece is done."""
    for o in clothes:
        old = o.data.shape_keys and o.data.shape_keys.key_blocks.get(KEY)
        if old:
            o.shape_key_remove(old)
    done = []
    worn = [*clothes, *others]
    with _Bare([body, *worn]):
        way = _on_the_way(context, rig, [body, *worn])
    skins, faces, under, count = [w[0] for w in way], _faces(body), [], 0
    for n in _by_layer(way, faces, worn):
        o, shapes = worn[n], [w[n + 1] for w in way]
        if o not in clothes:
            under.append((shapes, _faces(o), None))
            continue
        fall = _fall(o, shapes, skins, faces, under)
        while True:
            try:
                yield (count + next(fall)) / len(clothes)
            except StopIteration as last:
                end = last.value
                break
        count += 1
        good = np.isfinite(end).all() and np.abs(end - shapes[-1]).max() < 3
        under.append((shapes, _faces(o), end if good else None))
        if good:
            with _Bare([o]):
                _keep(context, o, end)
            done.append(o)
    return done


def _keep(context, ob, end):
    """A shape key that brings the clothing to ``end`` (in the world) in this pose."""
    if not ob.data.shape_keys:
        ob.shape_key_add(name="Basis", from_mix=False)
    key = ob.shape_key_add(name=KEY, from_mix=False)
    key.slider_min, key.slider_max = 0.0, 1.0
    key.value = 1.0
    co, turn = _co(key.data), _turns(ob)
    for _ in range(3):                      # the bones' weights give the way back; what they don't tell comes closer
        now = _shapes(context, [ob])[0]
        co += np.einsum("nij,nj->ni", turn, end - now)
        key.data.foreach_set("co", co.ravel())
        ob.data.update()


def _turns(ob):
    """For each point, the matrix from a move in the world to one of the unposed mesh."""
    n = len(ob.data.vertices)
    total, m = np.zeros((n, 3, 3), dtype=np.float64), np.zeros(n)
    here = np.array(ob.matrix_world.to_3x3())
    for mod in ob.modifiers:
        if mod.type != "ARMATURE" or not mod.object:
            continue
        rig = mod.object
        to_rig = np.array((rig.matrix_world.inverted() @ ob.matrix_world).to_3x3())
        bones = {}
        for g in ob.vertex_groups:
            b = rig.pose.bones.get(g.name)
            if b and b.bone.use_deform:
                t = np.array((rig.matrix_world @ b.matrix @ b.bone.matrix_local.inverted()).to_3x3())
                bones[g.index] = t @ to_rig
        for v in ob.data.vertices:
            for g in v.groups:
                if g.group in bones:
                    total[v.index] += bones[g.group] * g.weight
                    m[v.index] += g.weight
        break
    total[m < 1e-4] = here
    m[m < 1e-4] = 1
    return np.linalg.inv(total / m[:, None, None])
