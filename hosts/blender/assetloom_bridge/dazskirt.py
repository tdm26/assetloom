"""Keeps a skirt, or the lower part of a dress, whole when its character moves.

A pleated skirt has several layers of cloth that nearly touch. When each of its points follows the bones and the skin for
itself, the layers go through each other: holes and torn pleats in a walk, and worse when the character sits down. So
all layers hang on one smooth sleeve around both legs: the sleeve follows the legs, keeps its lengths, stays outside of
the body and stays round, and the cloth goes along with it in one piece. The sleeve is a hidden mesh with Blender's own
modifiers, so it works in every pose, in an animation that is still being changed, and in a saved copy. Each frame is
worked out from its pose alone: nothing is simulated or baked."""
import re

import bpy
import numpy as np

NAME = "AssetLoom skirt"             # the sleeve, and the modifier that hangs the cloth on it
HANGS = "AssetLoom hangs"            # the group of the points that hang on it
OUT = "AssetLoom keeps skin out"     # the modifier of daztransfer that moves each point for itself
AROUND = 72                          # columns of the sleeve
_ROW = 0.024                         # its rows, in meters for a person of 1.7 m, like all lengths here
_TALL = 1.7
_GAP = 0.025                         # between skin and sleeve: this keeps it round where the body folds, at the lap
_HIGH = 0.16                         # the sleeve begins this far above the hip joints
_ROUNDS = 20                         # steps of `_keeps`
_LOOSE = 0.05                        # the cloth goes over from the waist to the sleeve within this
_NOT = re.compile(r"hair|lash|brow|beard|fur|scalp|eye|tear|mouth|ponytail|braid", re.I)
_THIGH = ("{s}_thigh", "{s}ThighBend", "{s}Thigh", "thigh.{S}", "thigh.fk.{S}", "DEF-thigh.01.{S}")
_SHIN = ("{s}_shin", "{s}Shin", "shin.{S}", "shin.fk.{S}", "DEF-shin.01.{S}")
# what a skirt is tried in: how far the left and the right thigh go forward, in degrees, and how much it counts
_TRIES = ((32, -22, 4), (-22, 32, 4), (62, -30, 2), (70, 70, 2), (90, 90, 1))


def _points(ob):
    """The points of a mesh at rest, with the shape keys that are on."""
    flat = np.empty(len(ob.data.vertices) * 3, np.float32)
    keys = ob.data.shape_keys
    if keys is not None and len(keys.key_blocks) > 1:
        mix = ob.shape_key_add(name="AssetLoom mix", from_mix=True)
        mix.data.foreach_get("co", flat)
        ob.shape_key_remove(mix)
    else:
        (keys.reference_key.data if keys else ob.data.vertices).foreach_get("co", flat)
    return flat.reshape(-1, 3).astype(np.float64)


def _edges(ob):
    edges = np.empty(len(ob.data.edges) * 2, np.int64)
    ob.data.edges.foreach_get("vertices", edges)
    return edges.reshape(-1, 2)


def _through(matrix, points):
    m = np.array(matrix)
    return points @ m[:3, :3].T + m[:3, 3]


def _smooth(grid, around, down, times=1):
    """Even out a grid [row, column, ...]: around it is a ring, down it ends. The two are widths in cells."""
    for _ in range(times):
        for axis, width in ((1, around), (0, down)):
            if width <= 0:
                continue
            reach = int(np.ceil(width * 2.5))
            share = np.exp(-0.5 * (np.arange(-reach, reach + 1) / width) ** 2)
            share /= share.sum()
            pad = [(0, 0)] * grid.ndim
            pad[axis] = (reach, reach)
            wide = np.pad(grid, pad, mode="wrap" if axis == 1 else "edge")
            grid = sum(part * np.take(wide, np.arange(i, i + grid.shape[axis]), axis=axis) for i, part in enumerate(share))
    return grid


def _filled(total, count):
    """The mean of each cell [row, column, ...]; empty ones get what is around them."""
    total, count = total.astype(np.float64), count.astype(np.float64)
    extra = (None,) * (total.ndim - 2)
    mean = total / np.maximum(count, 1)[(..., *extra)]
    wide = 1.0
    empty = count == 0
    while empty.any() and wide < 60:
        near = _smooth(count, wide, wide * 0.5)
        value = _smooth(total, wide, wide * 0.5) / np.maximum(near, 1e-12)[(..., *extra)]
        now = empty & (near > 1e-4)
        mean[now] = value[now]
        empty &= ~now
        wide *= 1.7
    return mean


def _bone(rig, side, names):
    return next((rig.data.bones[n] for n in (t.format(s=side, S=side.upper()) for t in names) if n in rig.data.bones), None)


class _Form:
    """Where the legs begin, and the round coordinates around both legs: (column, how far down) of every point."""

    def __init__(self, rig, body, size):
        self.size = size
        points = _through(rig.matrix_world.inverted() @ body.matrix_world, _points(body))
        thighs = []
        for side in "lr":
            bone = _bone(rig, side, _THIGH)
            if bone is None:
                raise LookupError("no thighs")
            thighs.append(np.array(bone.head_local))
        self.hip = float(np.mean([t[2] for t in thighs]))
        self.x = float(np.mean([t[0] for t in thighs]))
        self.leg = abs(thighs[0][0] - thighs[1][0]) / 2
        # where a row through the middle is no longer as deep as the legs beside it: from there on there are two legs
        self.crotch, step = self.hip - 0.2 * size, 0.01 * size
        for z in np.arange(self.hip - 0.02 * size, self.crotch, -step):
            row = points[np.abs(points[:, 2] - z) < step]
            x, y = np.abs(row[:, 0] - self.x), row[:, 1]
            middle, leg = y[x < 0.02 * size], y[np.abs(x - self.leg) < 0.03 * size]
            if len(leg) > 3 and (len(middle) < 2 or np.ptp(middle) < 0.6 * np.ptp(leg)):
                self.crotch = float(z)
                break
        around = points[np.abs(points[:, 2] - self.crotch) < 0.03 * size]
        around = around[np.abs(around[:, 0] - self.x) < 0.3 * size]        # not the hands
        self.y = float((around[:, 1].min() + around[:, 1].max()) / 2) if len(around) else float(thighs[0][1])

    def round(self, points):
        x, y = points[:, 0] - self.x, points[:, 1] - self.y
        return (np.arctan2(x, -y) / (2 * np.pi) * AROUND) % AROUND, np.hypot(x, y)

    def is_skirt(self, points, edges):
        """Does this go around both legs at once, below the crotch? Trousers go around each leg."""
        points = np.concatenate([points, points[edges].mean(1)])
        below = points[points[:, 2] < self.crotch - 0.015 * self.size]
        below = below[below[:, 2] > self.hip - 0.75 * self.size]
        if len(below) < 40:
            return False
        good = rows = 0
        step = 0.02 * self.size
        for z in np.arange(below[:, 2].max(), below[:, 2].min(), -step):
            row = below[(below[:, 2] <= z) & (below[:, 2] > z - step)]
            x, y = np.abs(row[:, 0] - self.x), row[:, 1] - self.y
            for way in (-y, y):             # in front and behind; a hem is not equally long in both
                out = way > 0
                leg, middle = way[out & (np.abs(x - self.leg) < 0.03 * self.size)], way[out & (x < 0.02 * self.size)]
                if len(leg) > 1:
                    rows += 1
                    good += bool(len(middle) and middle.max() > 0.72 * leg.max())
        return rows > 1 and good >= 0.6 * rows


class _Grid:
    """Rows from the hips to the hem, which may be longer in some places than in others."""

    def __init__(self, form, points, edges, high=0.06):
        self.form, size = form, form.size
        many = np.concatenate([points, points[edges].mean(1)])
        self.top = min(float(points[:, 2].max()), form.hip + high * size)
        below = many[many[:, 2] < form.hip]
        column, _far = form.round(below)
        hem = np.full(AROUND, np.inf)
        np.minimum.at(hem, column.astype(int) % AROUND, below[:, 2])
        have = np.isfinite(hem)
        hem = np.interp(np.arange(AROUND), np.flatnonzero(have), hem[have], period=AROUND)
        wide = np.minimum.reduce([np.roll(hem, n) for n in range(-2, 3)])
        self.hem = _smooth(wide[None], 2.5, 0)[0] - 0.008 * size
        self.rows = int(np.clip(np.ceil((self.top - self.hem.min()) / (_ROW * size)), 6, 60)) // 2 * 2 + 1

    def place(self, points):
        """(row, column) of points, with fractions. Row 0 is the top."""
        column, far = self.form.round(points)
        low = np.floor(column).astype(int) % AROUND
        part = column - np.floor(column)
        hem = self.hem[low] * (1 - part) + self.hem[(low + 1) % AROUND] * part
        return (self.top - points[:, 2]) / (self.top - hem) * (self.rows - 1), column, far

    def gather(self, points, values):
        """The mean of values of the points, for each cell, and how many there were."""
        row, column, _far = self.place(points)
        r, c = np.clip(np.round(row).astype(int), 0, self.rows - 1), np.round(column).astype(int) % AROUND
        total, count = np.zeros((self.rows, AROUND, *values.shape[1:])), np.zeros((self.rows, AROUND))
        np.add.at(total, (r, c), values)
        np.add.at(count, (r, c), 1)
        return total, count

    def read(self, grid, points):
        """The grid at points, evenly between its cells."""
        row, column, _far = self.place(points)
        row = np.clip(row, 0, self.rows - 1)
        r, c = np.minimum(np.floor(row).astype(int), self.rows - 2), np.floor(column).astype(int)
        extra = (slice(None), *(None,) * (grid.ndim - 2))
        a, b = (row - r)[extra], (column - c)[extra]
        c, d = c % AROUND, (c + 1) % AROUND
        return (grid[r, c] * (1 - a) + grid[r + 1, c] * a) * (1 - b) + (grid[r, d] * (1 - a) + grid[r + 1, d] * a) * b

    def spots(self, far):
        """The points of the sleeve [row, column, 3] with these distances from the middle."""
        angle = np.arange(AROUND) / AROUND * 2 * np.pi
        down = np.linspace(0, 1, self.rows)[:, None]
        return np.stack([self.form.x + np.sin(angle) * far, self.form.y - np.cos(angle) * far,
                         self.top + (self.hem - self.top) * down], axis=2)

    def hangs(self, points):
        """How much each point goes with the sleeve: 0 at the waist, 1 from a little below the hip on."""
        start = self.top - 0.005 * self.form.size
        part = np.clip((start - points[:, 2]) / (_LOOSE * self.form.size), 0, 1)
        return part * part * (3 - 2 * part)


def _skin(points, body):
    from mathutils.bvhtree import BVHTree
    return BVHTree.FromPolygons(points.tolist(), [tuple(p.vertices) for p in body.data.polygons])


def _high(tree, points):
    """How high each point is above the skin; below it is less than 0."""
    out = np.empty(len(points))
    for i, co in enumerate(points.tolist()):
        at, normal, _face, _far = tree.find_nearest(co)
        out[i] = 1.0 if at is None else (co[0] - at.x) * normal.x + (co[1] - at.y) * normal.y + (co[2] - at.z) * normal.z
    return out


def _skin_of(rig, body):
    return _skin(_through(rig.matrix_world.inverted() @ body.matrix_world, _points(body)), body)


def _most(grid, r, c, values):
    """A smooth grid that is nowhere less than these values of points in the cells (r, c), or only a little."""
    most = np.zeros((grid.rows, AROUND))
    np.maximum.at(most, (r, c), values)
    wide = np.maximum.reduce([np.roll(most, n, 1) for n in range(-3, 4)])
    wide = np.maximum.reduce([wide, np.vstack([wide[1:], wide[-1:]]), np.vstack([wide[:1], wide[:-1]])])
    return _smooth(wide, 1.5, 0.7)


def _off_skin(form, grid, tree, points, part):
    points = points.copy()
    for _ in range(4):
        need = np.clip(0.002 * form.size - _high(tree, points), 0, 0.05 * form.size) * (part > 0)
        if need.max() <= 0.0003 * form.size:
            break
        row, column, _far = grid.place(points)
        r, c = np.clip(np.round(row).astype(int), 0, grid.rows - 1), np.round(column).astype(int) % AROUND
        push = grid.read(_most(grid, r, c, need), points)
        out = points[:, :2] - (form.x, form.y)
        points[:, :2] += out / np.maximum(np.linalg.norm(out, axis=1), 1e-9)[:, None] * push[:, None]
    return points


def _form(rig, body):
    points = _points(body)
    return _Form(rig, body, max(1e-6, float(np.ptp(points[:, 2]))) / _TALL)


def _move(ob, by):
    """Move the points of a mesh, in all of its shapes."""
    by, keys = by.astype(np.float32).ravel(), ob.data.shape_keys
    for data in ([k.data for k in keys.key_blocks] if keys else []) + [ob.data.vertices]:
        flat = np.empty(len(by), np.float32)
        data.foreach_get("co", flat)
        data.foreach_set("co", flat + by)
    ob.data.update()


def remember(meshes):
    """The points of clothes as their maker made them, before they are fitted to a body. For `refit`."""
    return {ob.name: _points(ob) for ob in meshes if ob.data.polygons and not _NOT.search(ob.name)}


def refit(rig, body, meshes, made):
    """The clothes were just fitted to the body, each point for itself, and that presses the layers of a pleat into each
    other. A skirt gets its maker's form back, moved and widened evenly to the same place. Returns the names."""
    done = []
    try:
        form = _form(rig, body)
    except LookupError:
        return done
    tree = None
    for ob in meshes:
        was = made.get(ob.name)
        now, edges = _points(ob), _edges(ob)
        if was is None or len(was) != len(now) or not len(edges) or np.abs(now - was).max() < 1e-6 * form.size:
            continue
        # (the clothing lies in the space of the character by now)
        if not form.is_skirt(now, edges):
            continue
        grid = _Grid(form, was, edges)
        low = was[:, 2] < grid.top
        move = _filled(*grid.gather(was[low], (now - was)[low]))
        move = _smooth(move, 4.0, 2.5)
        new = was + grid.read(move, was)
        part = grid.hangs(was)[:, None]
        if tree is None:
            tree = _skin_of(rig, body)
        # where the body is wider than the cloth, all layers go out together
        new = _off_skin(form, grid, tree, new, part[:, 0])
        _move(ob, (new - now) * part)
        done.append(ob.name)
    return done


def even(rig, body, meshes, before):
    """Something just moved single points of the clothes, to set them apart from other clothes. In a skirt the layers that
    lie over each other go together instead: as far out as the one that had to go furthest. Returns the names."""
    done = []
    try:
        form = _form(rig, body)
    except LookupError:
        return done
    for ob in meshes:
        was = before.get(ob.name)
        now, edges = _points(ob), _edges(ob)
        if was is None or len(was) != len(now) or not len(edges) or np.abs(now - was).max() < 1e-6 * form.size:
            continue
        if not form.is_skirt(now, edges):
            continue
        grid = _Grid(form, was, edges, 0.25)
        out = was[:, :2] - (form.x, form.y)
        out /= np.maximum(np.linalg.norm(out, axis=1), 1e-9)[:, None]
        by = ((now - was)[:, :2] * out).sum(1)
        row, column, _far = grid.place(was)
        r, c = np.clip(np.round(row).astype(int), 0, grid.rows - 1), np.round(column).astype(int) % AROUND
        inward = _smooth(_filled(*grid.gather(was, np.minimum(by, 0))), 2.0, 1.0)
        push, outward = grid.read(inward, was), by > 0
        for _ in range(4):
            need = np.where(outward, by - push, 0).clip(0)
            if need.max() <= 0.0003 * form.size:
                break
            push += grid.read(_most(grid, r, c, need), was)
        new = was.copy()
        new[:, :2] += out * push[:, None]
        new = _off_skin(form, grid, _skin_of(rig, body), new, np.ones(len(new)))
        _move(ob, new - now)
        done.append(ob.name)
    return done


def _clear(ob):
    """Without the sleeve, as it was before."""
    for modifier in [m for m in ob.modifiers if m.type == "SURFACE_DEFORM" and m.name == NAME]:
        sleeve = modifier.target
        ob.modifiers.remove(modifier)
        if sleeve is not None and sleeve.get("assetloom_sleeve"):
            mesh, trees = sleeve.data, [m.node_group for m in sleeve.modifiers if m.type == "NODES"]
            bpy.data.objects.remove(sleeve)
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
            for tree in trees:
                if tree is not None and not tree.users:
                    bpy.data.node_groups.remove(tree)


def _weights(ob, rig):
    names = [g.name for g in ob.vertex_groups]
    used = [i for i, n in enumerate(names) if n in rig.data.bones and rig.data.bones[n].use_deform]
    where = {g: n for n, g in enumerate(used)}
    out = np.zeros((len(ob.data.vertices), len(used)))
    for v in ob.data.vertices:
        for g in v.groups:
            if g.group in where:
                out[v.index, where[g.group]] = g.weight
    return [names[i] for i in used], out


def _sleeve(rig, body, ob, grid, points, edges):
    """The sleeve, inside of all layers of the cloth."""
    form, size = grid.form, grid.form.size
    many = np.concatenate([points, points[edges].mean(1)])
    many = many[many[:, 2] < grid.top + 0.01 * size]
    row, column, far = grid.place(many)
    r, c = np.clip(np.round(row).astype(int), 0, grid.rows - 1), np.round(column).astype(int) % AROUND
    least = np.full((grid.rows, AROUND), np.inf)
    np.minimum.at(least, (r, c), far)
    have = np.isfinite(least)
    least = _filled(np.where(have, least, 0), have)
    for _ in range(3):                      # smooth, and still inside of the cloth
        least = np.minimum(least, _smooth(least, 2.0, 1.0))
    spots = grid.spots(_smooth(least, 2.0, 1.0))
    names, weight = _weights(ob, rig)
    low = points[:, 2] < grid.top + 0.01 * size
    share = _smooth(_filled(*grid.gather(points[low], weight[low])), 5.0, 2.0)
    share /= np.maximum(share.sum(2), 1e-9)[:, :, None]

    spots, share = spots[::2, ::2], share[::2, ::2]         # as coarse as it can be: `_keeps` makes it finer in the end
    rows, around = spots.shape[:2]
    place = np.arange(rows * around).reshape(rows, around)
    beside = np.roll(place, -1, 1)
    mesh = bpy.data.meshes.new(NAME)
    mesh.from_pydata(spots.reshape(-1, 3).tolist(), [], np.stack(
        [place[:-1], place[1:], beside[1:], beside[:-1]], axis=2).reshape(-1, 4).tolist())
    flat = spots.reshape(-1, 3)
    for n, near in enumerate((beside, np.roll(place, 1, 1), np.vstack([place[1:], place[-1:]]), np.vstack([place[:1], place[:-1]]))):
        near = near.ravel()
        mesh.attributes.new(f"near{n}", "INT", "POINT").data.foreach_set("value", near.astype(np.int32))
        mesh.attributes.new(f"far{n}", "FLOAT", "POINT").data.foreach_set(
            "value", np.linalg.norm(flat[near] - flat, axis=1).astype(np.float32))
    free = np.clip((np.arange(rows) * 2 - 1) / 3, 0, 1).repeat(around)      # the waist stays where the body has it
    mesh.attributes.new("free", "FLOAT", "POINT").data.foreach_set("value", free.astype(np.float32))

    sleeve = bpy.data.objects.new(f"{NAME} {ob.name}"[:60], mesh)
    for collection in ob.users_collection or [bpy.context.scene.collection]:
        collection.objects.link(sleeve)
    sleeve["assetloom_sleeve"] = ob.name
    sleeve.parent = rig
    sleeve.hide_render = True
    flat = share.reshape(-1, len(names))
    for n, name in enumerate(names):
        if flat[:, n].max() < 0.004:
            continue
        group = sleeve.vertex_groups.new(name=name)
        for v in np.flatnonzero(flat[:, n] > 0.002).tolist():
            group.add([v], float(flat[v, n]), "REPLACE")
    sleeve.modifiers.new("Armature", "ARMATURE").object = rig
    sleeve.modifiers.new("Keeps its lengths", "NODES").node_group = _keeps(body, size)
    wrap = sleeve.modifiers.new("Outside", "SHRINKWRAP")
    wrap.target, wrap.wrap_method, wrap.wrap_mode = body, "NEAREST_SURFACEPOINT", "OUTSIDE"
    wrap.offset = 0.005 * size * rig.matrix_world.to_scale().z
    return sleeve


def _keeps(body, size):
    """Nodes for the sleeve. Over and over: what is stretched pulls its neighbours near again, everything evens out a
    little, and what is too near to the skin goes out. So its front slides along the lap when the character sits down."""
    tree = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    for way in ("INPUT", "OUTPUT"):
        tree.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")

    def put(value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, socket)
        elif value is not None:
            socket.default_value = value

    def node(kind, _in=(), _out=0, **settings):
        new = tree.nodes.new(kind)
        for key, value in settings.items():
            setattr(new, key, value)
        for key, value in (_in.items() if isinstance(_in, dict) else enumerate(_in)):
            put(value, [s for s in new.inputs if s.enabled][key] if isinstance(key, int) else new.inputs[key])
        return [s for s in new.outputs if s.enabled][_out]

    def math(operation, a, b=None):
        return node("ShaderNodeMath", (a, b), operation=operation)

    def vector(operation, a, b=None):
        if operation == "SCALE":
            return node("ShaderNodeVectorMath", {0: a, "Scale": b}, operation=operation)
        return node("ShaderNodeVectorMath", (a, b) if b is not None else (a,), operation=operation)

    def own(name, kind):
        return node("GeometryNodeInputNamedAttribute", {"Name": name}, data_type=kind)

    def moved(geometry, by):
        return node("GeometryNodeSetPosition", {"Geometry": geometry, "Offset": by})

    start, end = tree.nodes.new("NodeGroupInput"), tree.nodes.new("NodeGroupOutput")
    skin = node("GeometryNodeObjectInfo", {"Object": body}, -1, transform_space="RELATIVE")
    again, until = tree.nodes.new("GeometryNodeRepeatInput"), tree.nodes.new("GeometryNodeRepeatOutput")
    again.pair_with_output(until)
    again.inputs["Iterations"].default_value = _ROUNDS
    put(start.outputs[0], again.inputs["Geometry"])
    at, free = node("GeometryNodeInputPosition"), own("free", "FLOAT")
    pull = None
    for n in range(4):
        other = node("GeometryNodeFieldAtIndex", {"Value": at, "Index": own(f"near{n}", "INT")}, data_type="FLOAT_VECTOR", domain="POINT")
        way = vector("SUBTRACT", other, at)
        far = vector("LENGTH", way)
        more = math("DIVIDE", math("SUBTRACT", far, own(f"far{n}", "FLOAT")), math("MAXIMUM", far, 1e-6))
        one = vector("SCALE", way, math("MULTIPLY", math("MAXIMUM", more, 0.0), 0.25))
        pull = one if pull is None else vector("ADD", pull, one)
    geometry = moved(again.outputs["Geometry"], vector("SCALE", pull, free))
    even = node("GeometryNodeBlurAttribute", {"Value": at, "Iterations": 1}, data_type="FLOAT_VECTOR")
    geometry = moved(geometry, vector("SCALE", vector("SUBTRACT", even, at), free))
    out = node("GeometryNodeSampleNearestSurface", {"Mesh": skin, "Value": node("GeometryNodeInputNormal")}, data_type="FLOAT_VECTOR")
    on = node("GeometryNodeSampleNearestSurface", {"Mesh": skin, "Value": at}, data_type="FLOAT_VECTOR")
    off = vector("SUBTRACT", at, on)
    need = math("MAXIMUM", math("SUBTRACT", _GAP * size, vector("DOT_PRODUCT", off, out)), 0.0)
    need = math("MULTIPLY", need, math("LESS_THAN", vector("LENGTH", off), 0.15 * size))       # there is skin near it
    now = math("LESS_THAN", math("MODULO", math("SUBTRACT", _ROUNDS - 1.0, again.outputs["Iteration"]), 2.0), 0.5)
    put(node("GeometryNodeSwitch", {"Switch": now, "False": geometry, "True": moved(
        geometry, vector("SCALE", out, math("MULTIPLY", need, free)))}, input_type="GEOMETRY"), until.inputs["Geometry"])
    # (not a modifier: the view turns subdivision off while it plays, and the cloth needs all points it was hung on)
    put(node("GeometryNodeSubdivisionSurface", {"Mesh": until.outputs["Geometry"], "Level": 1}), end.inputs[0])
    return tree


class _Trial:
    """The character bends its legs, and it is counted where a skirt goes through itself and into the skin. Afterwards it
    stands as before."""

    def __init__(self, rig, body, ob, size):
        self.rig, self.body, self.ob, self.size = rig, body, ob, size

    def __enter__(self):
        from mathutils import Matrix
        rig, data = self.rig, self.rig.animation_data
        self.was = (data.action, data.action_slot, data.use_nla) if data else None
        if data:
            data.action, data.use_nla = None, False
        self.pose = {b.name: b.matrix_basis.copy() for b in rig.pose.bones}
        for bone in rig.pose.bones:
            bone.matrix_basis = Matrix()
        self.off = [m for o in (self.ob, self.body) for m in o.modifiers if m.type in ("SUBSURF", "MULTIRES") and m.show_viewport]
        for modifier in self.off:
            modifier.show_viewport = False
        return self

    def __exit__(self, *_error):
        for modifier in self.off:
            modifier.show_viewport = True
        for name, matrix in self.pose.items():
            self.rig.pose.bones[name].matrix_basis = matrix
        if self.was:
            data = self.rig.animation_data
            data.action, data.use_nla = self.was[0], self.was[2]
            if self.was[0] is not None and self.was[1] is not None:
                data.action_slot = self.was[1]
        bpy.context.view_layer.update()

    def _bend(self, left, right):
        from mathutils import Matrix
        for side, angle in (("l", left), ("r", right)):
            for names, turn in ((_THIGH, -angle), (_SHIN, abs(angle))):
                bone = _bone(self.rig, side, names)
                if bone is None:
                    continue
                bone = self.rig.pose.bones[bone.name]
                bone.matrix_basis = Matrix()
                bpy.context.view_layer.update()
                at = Matrix.Translation(bone.matrix.translation)
                bone.matrix = at @ Matrix.Rotation(np.radians(turn), 4, "X") @ at.inverted() @ bone.matrix
        bpy.context.view_layer.update()

    def _now(self, ob):
        shown = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        flat = np.empty(len(shown.data.vertices) * 3, np.float32)
        shown.data.vertices.foreach_get("co", flat)
        return _through(self.rig.matrix_world.inverted() @ ob.matrix_world, flat.reshape(-1, 3).astype(np.float64))

    def _cuts(self, points):
        from mathutils.bvhtree import BVHTree
        faces = [tuple(p.vertices) for p in self.ob.data.polygons]
        tree = BVHTree.FromPolygons(points.tolist(), faces)
        return {(a, b) for a, b in tree.overlap(tree) if a < b and not set(faces[a]) & set(faces[b])}

    def faults(self):
        """A number: the lower, the better it goes along. None when that can't be told."""
        self._bend(0, 0)
        stands = self._now(self.ob)
        if len(stands) != len(self.ob.data.vertices):
            return None
        always, total, moved = self._cuts(stands), 0, False
        for left, right, weight in _TRIES:
            self._bend(left, right)
            points, skin = self._now(self.ob), self._now(self.body)
            moved = moved or np.abs(points - stands).max() > 0.02 * self.size
            under = 0
            if len(skin) == len(self.body.data.vertices):       # no part of it is hidden
                under = int((_high(_skin(skin, self.body), points) < -0.001 * self.size).sum())
            total += weight * (len(self._cuts(points) - always) + 3 * under)
        return total if moved else None


def hang(rig, body, meshes):
    """Hang every skirt among the clothes on a sleeve of its own, where it goes along better that way: each is tried in a
    few steps and sitting. Can be done again at any time. Returns the names of the clothes that hang."""
    done = []
    if rig is None or body is None:
        return done
    try:
        form = _form(rig, body)
    except LookupError:
        return done
    context = bpy.context
    for ob in meshes:
        if ob is None or ob.type != "MESH" or not ob.data.polygons or _NOT.search(ob.name) or ob.get("assetloom_sleeve"):
            continue
        arms = [m for m in ob.modifiers if m.type == "ARMATURE" and m.object == rig]
        if not arms or any(m.type in ("CLOTH", "MESH_CACHE") for m in ob.modifiers):
            continue
        local = _points(ob)
        points, edges = _through(rig.matrix_world.inverted() @ ob.matrix_world, local), _edges(ob)
        if not len(edges) or not form.is_skirt(points, edges):
            continue
        _clear(ob)
        with _Trial(rig, body, ob, form.size) as trial:
            free = trial.faults()
        if free == 0:
            continue                        # it is good as it is
        grid = _Grid(form, points, edges, _HIGH)
        sleeve = _sleeve(rig, body, ob, grid, points, edges)
        hangs = grid.hangs(points)
        old = ob.vertex_groups.get(HANGS)
        if old:
            ob.vertex_groups.remove(old)
        group = ob.vertex_groups.new(name=HANGS)
        for v in np.flatnonzero(hangs > 0.001).tolist():
            group.add([v], float(hangs[v]), "REPLACE")
        modifier = ob.modifiers.new(NAME, "SURFACE_DEFORM")
        modifier.target, modifier.vertex_group, modifier.falloff = sleeve, HANGS, 4.0
        ob.modifiers.move(len(ob.modifiers) - 1, list(ob.modifiers).index(arms[-1]) + 1)
        before, rig.data.pose_position = rig.data.pose_position, "REST"
        try:
            context.view_layer.update()
            with context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
                bpy.ops.object.surfacedeform_bind(modifier=NAME)
        except RuntimeError as error:
            print("AssetLoom: %s could not be hung: %s" % (ob.name, error))
        finally:
            rig.data.pose_position = before
        if not modifier.is_bound:
            _clear(ob)
            continue
        sleeve.hide_viewport = True
        with _Trial(rig, body, ob, form.size) as trial:
            hung = trial.faults()
        print("AssetLoom: %s in motion: %s faults by itself, %s when it hangs" % (ob.name, free, hung))
        if free is not None and hung is not None and hung >= free:
            _clear(ob)
            continue
        done.append(ob.name)
    context.view_layer.update()
    return done
