"""Lets clothing fall and fold in the pose a DAZ character has, as dForce does in DAZ Studio. Blender's own cloth
lets a leg cut through a skirt when it moves fast, so this has a solver of its own. What it makes is a shape key,
"Draped", on the clothing; for a whole animation it is a file with the points of every frame, and a Mesh Cache
modifier that plays it."""
import os
import re
import struct
import uuid

import bpy
import numpy as np

KEY = "Draped"
POSES, STEPS, REST = 12, 4, 30       # poses on the way from the rest pose, steps for each, steps to come to rest
PULLS, LOSS = 30, 0.985               # small steps in each, and the speed that is left after one
AIR = 0.002                          # meters between body and cloth
GRAVITY, DT = 9.8, 1 / 30
SWAY = 0.995                         # as LOSS, in an animation: it keeps swinging a little
FAR = 0.03                           # meters the body may move in one step of an animation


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
    """Take the draping away. Returns from how many pieces. The files of animations stay: another scene can use them."""
    return sum(_undrape(o, True) for o in rig.children_recursive if o.type == "MESH")


def _undrape(ob, clean=False):
    keys, played = ob.data.shape_keys, ob.modifiers.get(KEY)
    draped = keys and keys.key_blocks.get(KEY)
    if draped:
        ob.shape_key_remove(draped)
        if clean and len(keys.key_blocks) == 1:     # only the base is left
            ob.shape_key_clear()
    if played:
        ob.modifiers.remove(played)
    return bool(draped or played)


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
    nla = bool(anim and anim.use_nla)
    out = []
    try:
        if nla:
            anim.use_nla = False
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
        if nla:
            anim.use_nla = True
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


class _Cloth:
    """A piece of clothing that falls. It is moved along with the shape it has when it only follows the bones, keeps
    its size, and stays outside of the body and of the clothing below it."""

    def __init__(self, ob, start, skin, layer=None):
        """``start``: its points in the rest pose; ``skin``, ``layer``: the body and the clothing below it then."""
        self.x = start.astype(np.float64)
        self.v, self.before, self.speed = np.zeros_like(self.x), self.x.copy(), np.zeros_like(self.x)
        self.edges, sides = _pairs(ob)
        self.pull = _Pull(len(self.x), self.x, (self.edges, 1.0, 0.6), (_sewn(self.x, self.edges), 1.0, 1.0))
        self.smooth = _Pull(len(self.x), self.x, (sides, 0.4, 0.4))
        self.held = _held(ob, self.x, skin).astype(np.float64)[:, None]
        if layer:                              # only where it starts outside of it: a collar can go below a scarf
            spot, out, self.outside = _nearest(layer, self.x, 0.12)
            self.outside &= ((self.x - spot) * out).sum(1) > 0

    def step(self, goal, skin, layer=None, dt=DT, pulls=PULLS, loss=LOSS, swing=False):
        """On to ``goal``, where the bones alone would bring it in ``dt`` seconds. With ``swing`` it lags behind when
        the body speeds up or slows down."""
        x, v, h = self.x, self.v, dt / pulls
        speed = (goal - self.before) / dt
        if swing:                              # v is how fast it moves beside the bones
            v -= speed - self.speed
        self.speed = speed
        ahead = x + goal - self.before + v * dt * 0.5
        spot, out, near = _nearest(skin, ahead, 0.12)
        if layer:
            spot2, out2, near2 = _nearest(layer, ahead, 0.05)
            near2 &= self.outside
        move, self.before = (goal - self.before) / pulls, goal
        for turn in range(pulls):                                 # small steps keep it from stretching
            x += move
            old = x.copy()
            v[:, 2] -= GRAVITY * h
            x += v * h
            self.pull(x)
            if turn % 3 == 0:
                self.smooth(x)
            x += (goal - move * (pulls - 1 - turn) - x) * self.held * 0.2
            deep = np.where(near, np.einsum("ij,ij->i", x - spot, out) - AIR, 1)
            on = deep < 0
            x[on] -= out[on] * deep[on, None]
            if layer:
                deep = np.where(near2, np.einsum("ij,ij->i", x - spot2, out2) - AIR, 1)
                x[deep < 0] -= out2[deep < 0] * deep[deep < 0, None]
            v = (x - old) / h * loss
            v[on] *= 0.3                                          # it rubs on the skin
        self.v = v

    def clear(self, skin, times=8):
        """Its points, moved out where it still cuts the skin between them."""
        x, edges = self.x.copy(), self.edges
        for _ in range(times):
            middle = (x[edges[:, 0]] + x[edges[:, 1]]) / 2
            push, count = np.zeros_like(x), np.zeros(len(x))
            for (a, b), co in zip(edges.tolist(), middle.tolist()):
                c, normal, _i, _d = skin.find_nearest(co, 0.05)
                if c is not None:
                    deep = AIR - (normal.x * (co[0] - c.x) + normal.y * (co[1] - c.y) + normal.z * (co[2] - c.z))
                    if deep > 0:
                        for p in (a, b):
                            push[p] += np.array(normal) * deep
                            count[p] += 1
            if not count.any():
                break
            x += push / np.maximum(count, 1)[:, None]
        return x


def _fall(ob, way, skins, faces, under=()):
    """Where the points of the clothing end up. ``way``: its shapes when it only follows the bones, from the rest pose
    on; ``skins``: the body's; ``under``: (shapes, faces, how it ends) of the clothing below it.
    Yields how far it is, 0 to 1, and returns the points."""
    from mathutils.bvhtree import BVHTree
    layer = BVHTree.FromPolygons(*_one([(u[0][0], u[1]) for u in under])) if under else None
    cloth = _Cloth(ob, way[0], BVHTree.FromPolygons(skins[0].tolist(), faces), layer)
    total = POSES * STEPS + REST
    for step in range(1, total + 1):
        at = min(step / STEPS, POSES)
        i = min(int(at), POSES - 1)
        part = at - i
        if step <= POSES * STEPS:
            tree = BVHTree.FromPolygons(_between(skins, i, part).tolist(), faces)
        if under and step <= POSES * STEPS + 1:
            layer = BVHTree.FromPolygons(*_one([
                (_between(u[0], i, part) if step <= POSES * STEPS or u[2] is None else u[2], u[1]) for u in under]))
        cloth.step(_between(way, i, part), tree, layer)
        yield step / total
    return cloth.clear(tree)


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
        _undrape(o)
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


def moves(rig):
    """Can the character be in motion?"""
    anim = rig.animation_data
    return bool(anim and (anim.action or anim.nla_tracks) or rig.parent or rig.constraints
                or any(getattr(c, "target", None) not in (None, rig) for b in rig.pose.bones for c in b.constraints))


def drape_all(context, rig, body, clothes, others, folder):
    """Drape the clothes in every frame of the scene, so that they swing with the motion. A generator like ``drape``.
    ``folder``: where the files with their points go."""
    from mathutils.bvhtree import BVHTree
    scene, faces = context.scene, _faces(body)
    first, last, now = scene.frame_start, scene.frame_end, scene.frame_current
    second = scene.render.fps / scene.render.fps_base
    for o in clothes:
        _undrape(o)
    os.makedirs(folder, exist_ok=True)
    worn, files, done = [*clothes, *others], {}, False
    try:
        with _Bare([body, *worn]):
            scene.frame_set(first)
            way = _on_the_way(context, rig, [body, *worn])
            order = _by_layer(way, faces, worn)
            for n in order:
                if worn[n] in clothes:
                    path = os.path.join(folder, "%s-%s.pc2" % (re.sub(r"[^\w-]+", "_", worn[n].name), uuid.uuid4().hex[:8]))
                    files[n] = open(path, "wb")
                    files[n].write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, len(way[0][n + 1]), first, 1.0,
                                               last - first + 1))
            falls = {}

            def step(shapes, *how):
                """All pieces, from the skin outwards, on to these shapes."""
                skin, under = BVHTree.FromPolygons(shapes[0].tolist(), faces), []
                for n in order:
                    layer = BVHTree.FromPolygons(*_one(under)) if under and n in files else None
                    if n not in files:
                        under.append((shapes[n + 1], skins[n]))
                        continue
                    if n not in falls:
                        falls[n] = _Cloth(worn[n], shapes[n + 1], skin, layer)
                    else:
                        falls[n].step(shapes[n + 1], skin, layer, *how)
                    under.append((falls[n].x, skins[n]))
                return skin

            skins = [_faces(o) for o in worn]
            start, count = POSES * STEPS + REST, 0
            total = start + (last - first) * 2
            step(way[0])
            for i in range(1, start + 1):
                at = min(i / STEPS, POSES)
                k = min(int(at), POSES - 1)
                skin = step([_between([w[j] for w in (way[k], way[k + 1])], 0, at - k) for j in range(len(worn) + 1)])
                yield i / total
            before = way[-1]
            for frame in range(first, last + 1):
                if frame > first:
                    scene.frame_set(frame)
                    shapes = _shapes(context, [body, *worn])
                    far = np.abs(shapes[0] - before[0]).max()
                    parts = min(max(int(np.ceil(far / FAR)), 1), 4)
                    dt = 1 / second / parts
                    pulls = max(int(np.ceil(dt / DT * PULLS)), 8)
                    for i in range(1, parts + 1):
                        skin = step([a + (b - a) * (i / parts) for a, b in zip(before, shapes)], dt, pulls, SWAY, True)
                    before = shapes
                for n, f in files.items():
                    end = falls[n].clear(skin, 3)
                    if not np.isfinite(end).all() or np.abs(end - before[n + 1]).max() > 3:
                        raise ValueError("%s falls apart in frame %d" % (worn[n].name, frame))
                    m = np.linalg.inv(np.array(worn[n].evaluated_get(context.evaluated_depsgraph_get()).matrix_world))
                    f.write((end @ m[:3, :3].T + m[:3, 3]).astype("<f4").tobytes())
                count += 2
                yield min((start + count) / total, 1.0)
        done = True
    finally:
        scene.frame_set(now)
        for f in files.values():
            f.close()
            if not done:
                os.remove(f.name)
    for n, f in files.items():
        _play(worn[n], f.name, first)
    context.view_layer.update()
    return [worn[n] for n in files]


def _play(ob, path, first):
    """Have the clothing take its points from the file, in place of what the bones make of it."""
    mod = ob.modifiers.new(KEY, "MESH_CACHE")
    mod.cache_format = "PC2"
    mod.filepath = bpy.path.relpath(path) if bpy.data.is_saved and _beside(path) else path
    mod.frame_start = first
    ob.modifiers.move(len(ob.modifiers) - 1, 1 + max(i for i, m in enumerate(ob.modifiers) if m.type == "ARMATURE"))


def _beside(path):
    here = os.path.dirname(os.path.abspath(bpy.data.filepath))
    return os.path.abspath(path).startswith(here + os.sep)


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
