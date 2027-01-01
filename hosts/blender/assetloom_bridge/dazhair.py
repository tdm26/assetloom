"""Hair that is made of single lines: dForce hair, brows, beards, body hair.

DAZ Studio draws each line as a hair of a tenth of a millimeter and, for some, grows more hairs between them while it renders.
Blender gets bare edges from Diffeomorphic, which no renderer shows. Here the lines get their hairs in between, become
curves with the thickness that DAZ gives them, and a hair material with the colors of the root and the tip. The curves are an
object of their own that hangs on the edges and reads them after the bones (Geometry Nodes), so they follow every pose: Blender
only draws curves as hair when they belong to a curves object."""
import json
import os
import re

HAIR = "assetloom_hair"             # on the mesh: how each surface looks, so that another color can be laid over it
NODES = "AssetLoom hair"
WIDTH, ALONG, SURFACE, UV = "al_width", "al_along", "al_surface", "al_uv"
MOST = 1500000                      # points in one hair; more only makes Blender slow

TIP, ROOT = "hair tip color", "hair root color"
KEEP = {TIP, ROOT, "line start width", "line end width", "melanin", "melanin redness", "root to tip bias", "root to tip gain",
        "roughness", "base_roughness", "diffuse", "diffuse strength", "highlight weight",
        "highlight root color", "tip highlight color", "root transmission color", "tip transmission color"}


def is_lines(ob):
    return ob.type == "MESH" and len(ob.data.edges) > 0 and not len(ob.data.polygons)


# ------------------------------------------------------------------ what the files say
def looks(doc, read):
    """{surface: {channel: {"current_value", "image_file", ...}}} of the materials in a file."""
    shell, out = _shell(), {}
    for m in (doc.get("scene") or {}).get("materials") or ():
        c = {k: dict(v) for k, v in shell._channels(shell._base(m, doc, read)).items()}
        for k, v in shell._channels(m).items():
            c[k] = {**c.get(k, {}), **v}
        for g in m.get("groups") or ():
            out[shell._plain(g)] = _short(c, doc)
    return out


def _short(channels, doc):
    shell = _shell()
    images = {shell._name(i.get("id")): i for i in doc.get("image_library") or ()}
    out = {}
    for k, c in channels.items():
        if k in KEEP:
            v, picture = c.get("current_value", c.get("value")), shell._picture(c, images)
            if isinstance(picture, list):
                picture = picture[0][0]
            out[k] = {"v": v, "p": picture}
    return out


def laid_over(now, doc, read):
    """The looks ``now`` with what a material preset changes; None when it changes nothing of these surfaces."""
    shell, new, hit = _shell(), {s: dict(c) for s, c in now.items()}, False
    whole, parts = looks(doc, read), shell.changes(doc)
    for s in new:
        if s in whole:
            said = {k: v for k, v in whole[s].items() if v["v"] is not None}
            # with its shader it is a whole new look, also an ordinary one for hair that had a hair shader
            new[s] = said if TIP in said or "diffuse" in said and TIP not in whole[s] else {**new[s], **said}
            hit = True
        for k, c in parts.get(s, {}).items():
            if k in KEEP:
                old = dict(new[s].get(k) or {"v": None, "p": ""})
                if c.get("current_value", c.get("value")) is not None:
                    old["v"] = c.get("current_value", c.get("value"))
                if "image" in c or "image_file" in c:
                    old["p"] = _short({k: c}, doc)[k]["p"]
                new[s][k], hit = old, True
    return new if hit else None


def _shell():
    try:
        from . import dazshell
    except ImportError:                         # loaded by itself, as the Animation tab does
        import sys
        if (here := os.path.dirname(os.path.abspath(__file__))) not in sys.path:
            sys.path.append(here)
        import dazshell
    return dazshell


def only(doc, file, plain):
    """The part of a file that is about one mesh of it: other hair in it can have surfaces of the same name.
    ``plain``: makes an address comparable."""
    scene, name = doc.get("scene") or {}, _shell()._name
    nodes = [n for n in scene.get("nodes") or () if any(plain(g.get("url")) == file for g in n.get("geometries") or ())]
    ids = {name(g.get("id")) for n in nodes for g in n["geometries"]} | {name(n.get("id")) for n in nodes}

    def mine(x, key):
        return not x.get(key) or name(x[key]).lstrip("#") in ids
    if not nodes:
        return doc
    return {**doc, "scene": {**scene, "materials": [m for m in scene.get("materials") or () if mine(m, "geometry")],
                             "modifiers": [m for m in scene.get("modifiers") or () if mine(m, "parent")]}}


def grown(doc):
    """What DAZ Studio adds when it renders: {surface: (hairs for each square centimeter, hairs for each line, how far
    from the line in centimeters)}"""
    out = {}
    for m in (doc.get("scene") or {}).get("modifiers") or ():
        found = re.match(r"DZ__SPS_(.+)$", str(m.get("id") or ""))
        ch = {str(c["channel"].get("id")): c["channel"].get("current_value", c["channel"].get("value"))
              for e in m.get("extra") or () for c in e.get("channels") or () if isinstance(c.get("channel"), dict)}
        if found and any(k.startswith("PreRender") for k in ch):
            def n(k):
                v = ch.get(k)
                return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
            old = out.get(_shell()._plain(found.group(1)), (0, 0, 0))
            now = (n("PreRender Hairs Density"), n("PreRender Hairs Per Guide"), n("PreRender Hair Distribution Radius") or .1)
            out[_shell()._plain(found.group(1))] = tuple(max(a, b) for a, b in zip(old, now))
    return out


def lines_of(geometry):
    """The lines of a mesh in the library, as [surface name], [[points]]"""
    groups = [_shell()._plain(g) for g in (geometry.get("polygon_material_groups") or {}).get("values") or ()] or [""]
    names, lines = [], []
    for row in (geometry.get("polyline_list") or {}).get("values") or ():
        if len(row) >= 4:
            names.append(groups[row[1] if isinstance(row[1], int) and row[1] < len(groups) else 0])
            lines.append(row[2:])
    return names, lines


# ------------------------------------------------------------------ the hairs in between
def children(co, lines, kinds, rules, scale=100.0, most=MOST, seed=1):
    """More hairs between the lines. ``co``: the places of the points, in meters; ``rules``: see grown().
    Returns [(line it follows, another line, how much of that one, [offset in meters])] and {surface: thicker by}."""
    import numpy as np
    rng = np.random.default_rng(seed)
    points = sum(map(len, lines))
    plan, extra = [], 0
    for s in sorted(set(kinds)):
        density, each, radius = rules.get(s, (0, 0, 0))
        mine = [i for i, k in enumerate(kinds) if k == s]
        if not density and not each:
            continue
        roots = np.array([co[lines[i][0]] for i in mine])
        near, far = _neighbors(roots)
        gap = float(np.median(far[:, 0])) if len(mine) > 1 else radius / scale
        want = each if each >= 1 else density * (gap * scale) ** 2
        plan.append((s, mine, near, far, gap, want, radius / scale, bool(each >= 1)))
        extra += want * sum(len(lines[i]) for i in mine)
    room = max(0.0, most - points)
    less = min(1.0, room / extra) if extra else 1.0
    out, thicker = [], {}
    for s, mine, near, far, gap, want, radius, by_line in plan:
        if less < 1:
            thicker[s] = min(4.0, ((1 + want) / (1 + want * less)) ** .5)
        spread = radius if by_line else gap * .6
        for at, i in enumerate(mine):
            n = want * less
            n = int(n) + (rng.random() < n - int(n))
            for _ in range(n):
                off = rng.normal(size=3)
                off *= spread * rng.random() ** .5 / (np.linalg.norm(off) or 1)
                j, w = i, 0.0
                if not by_line and near.shape[1]:
                    k = int(rng.integers(near.shape[1]))
                    if far[at, k] < gap * 3:
                        j, w = mine[near[at, k]], float(rng.random() * .5)
                        a, b = co[lines[i][-1]], co[lines[j][-1]]
                        if np.linalg.norm(a - b) > max(gap * 3, .3 * np.linalg.norm(a - co[lines[i][0]])):
                            j, w = i, 0.0           # they part ways: a parting, or another lock
                out.append((i, j, w, off))
    return out, thicker


def _neighbors(roots, count=4):
    """For each root the numbers of the next ones and how far they are."""
    import numpy as np
    n = len(roots)
    count = min(count, n - 1)
    if count < 1:
        return np.zeros((n, 0), int), np.zeros((n, 0))
    near, far = np.empty((n, count), int), np.empty((n, count))
    for a in range(0, n, 512):
        d = ((roots[a:a + 512, None] - roots[None]) ** 2).sum(-1)
        d[np.arange(len(d)), np.arange(a, a + len(d))] = np.inf
        k = np.argpartition(d, count - 1, axis=1)[:, :count]
        v = np.take_along_axis(d, k, 1)
        order = np.argsort(v, axis=1)
        near[a:a + 512], far[a:a + 512] = np.take_along_axis(k, order, 1), np.take_along_axis(v, order, 1) ** .5
    return near, far


def _bias(t, b):
    b = min(.99, max(.01, b))
    return t / ((1 / b - 2) * (1 - t) + 1)


def _gain(t, g):
    import numpy as np
    return np.where(t < .5, _bias(2 * t, g) / 2, 1 - _bias(2 - 2 * t, g) / 2)


# ------------------------------------------------------------------ in Blender
def grow(ob, doc, read, geometry, find=None, skin=None):
    """Make the lines of ``ob`` visible. ``doc``: the item's file; ``geometry``: its mesh in the library, or None.
    ``find``: the file of a picture's address. ``skin``: gives the
    bones' weights at places on the character, for hair that only hangs on the skin in DAZ Studio. Returns the number of hairs, 0 when there is nothing to do."""
    import numpy as np
    if not is_lines(ob) or ob.get(HAIR):
        return 0
    me, count = ob.data, len(ob.data.vertices)
    kinds, lines = lines_of(geometry or {})
    if not lines or (geometry.get("vertices") or {}).get("count") != count or max(map(max, lines)) >= count:
        kinds, lines = _from_edges(me)
    look = looks(doc, read)
    kinds = [k if k in look or not look else next(iter(look)) for k in kinds]
    names = sorted(set(kinds))
    co = np.empty(count * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    if skin:
        together = {}
        for line, shares in zip(lines, skin([co[x[0]] for x in lines])):
            for g, w in shares.items():
                together.setdefault((g, round(w, 2)), []).extend(line)
        for (g, w), at in together.items():
            (ob.vertex_groups.get(g) or ob.vertex_groups.new(name=g)).add(at, w, "REPLACE")
    more, thicker = children(co, lines, kinds, grown(doc)) if not me.shape_keys else ([], {})
    sizes = np.array([len(x) for x in lines])
    order = np.concatenate([np.asarray(x) for x in lines])
    start = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    along = np.zeros(count, np.float32)
    kind = np.zeros(count, np.int32)
    along[order] = (np.arange(len(order)) - np.repeat(start, sizes)) / np.maximum(1, np.repeat(sizes, sizes) - 1)
    kind[order] = np.repeat([names.index(k) for k in kinds], sizes)
    uv = _uvs(geometry, read, count)
    if more:
        co2, along2, kind2, from2, edges2, at = [], [], [], [], [], count
        for i, j, w, off in more:
            a, b = np.asarray(lines[i]), np.asarray(lines[j])
            p = co[a]
            if w:
                q = co[b[np.round(np.linspace(0, len(b) - 1, len(a))).astype(int)]]
                p = p * (1 - w) + q * w
            co2.append(p + off)
            along2.append(along[a])
            kind2.append(kind[a])
            from2.append(a)
            edges2.append(np.stack([np.arange(at, at + len(a) - 1), np.arange(at + 1, at + len(a))], 1))
            at += len(a)
        from2 = np.concatenate(from2)
        shares = [{g.group: round(g.weight, 2) for g in v.groups} for v in me.vertices]
        co2, edges2, had = np.concatenate(co2), np.concatenate(edges2), len(me.edges)
        old = np.empty(had * 2, np.int32)
        me.edges.foreach_get("vertices", old)
        me.vertices.add(len(co2))
        me.edges.add(len(edges2))
        me.vertices.foreach_set("co", np.concatenate([co, co2]).astype(np.float32).ravel())
        me.edges.foreach_set("vertices", np.concatenate([old, edges2.ravel()]).astype(np.int32))
        together = {}
        for n, v in enumerate(from2.tolist()):
            for g, w in shares[v].items():
                together.setdefault((g, w), []).append(count + n)
        for (g, w), at in together.items():
            ob.vertex_groups[g].add(at, w, "REPLACE")
        along, kind = np.concatenate([along, *along2]), np.concatenate([kind, *kind2])
        uv = None if uv is None else np.concatenate([uv, uv[from2]])
        me.update()
    _put(me, ALONG, "FLOAT", along)
    _put(me, SURFACE, "INT", kind)
    if uv is not None:
        _put(me, UV, "FLOAT_VECTOR", np.concatenate([uv, np.zeros((len(uv), 1))], 1).astype(np.float32).ravel())
    note = {"names": names, "looks": {n: look.get(n, {}) for n in names}, "thicker": thicker}
    ob[HAIR] = json.dumps(note)
    _dress(ob, note, find)
    return len(lines) + len(more)


def recolor(ob, doc, read, find=None):
    """Lay a material preset over hair made of lines. False when it says nothing about it."""
    note = json.loads(ob[HAIR])
    new = laid_over(note["looks"], doc, read)
    if new is None:
        return False
    note["looks"] = new
    ob[HAIR] = json.dumps(note)
    _dress(ob, note, find)
    return True


def surfaces(ob):
    try:
        return set(json.loads(ob[HAIR])["names"])
    except (KeyError, ValueError, TypeError):
        return set()


def _from_edges(me):
    """The lines, from edges that follow each other."""
    lines = []
    for e in me.edges:
        a, b = e.vertices
        if lines and lines[-1][-1] == a:
            lines[-1].append(b)
        elif lines and lines[-1][-1] == b:
            lines[-1].append(a)
        else:
            lines.append([a, b])
    return [""] * len(lines), lines


def _uvs(geometry, read, count):
    import numpy as np
    doc = read((geometry or {}).get("default_uv_set") or "") if (geometry or {}).get("default_uv_set") else None
    values = (((doc or {}).get("uv_set_library") or [{}])[0].get("uvs") or {}).get("values") or ()
    return np.array(values, np.float32) if len(values) == count else None


def _put(me, name, kind, values):
    old = me.attributes.get(name)
    if old:
        me.attributes.remove(old)
    me.attributes.new(name, kind, "POINT").data.foreach_set("vector" if kind == "FLOAT_VECTOR" else "value", values)


def _number(look, name, usual):
    v = (look.get(name) or {}).get("v")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else usual


def _dress(ob, note, find):
    import bpy
    import numpy as np
    me = ob.data
    n = len(me.vertices)
    along, kind = np.empty(n, np.float32), np.empty(n, np.int32)
    me.attributes[ALONG].data.foreach_get("value", along)
    me.attributes[SURFACE].data.foreach_get("value", kind)
    wide, mats = np.zeros(n, np.float32), []
    for i, name in enumerate(note["names"]):
        look, on = note["looks"].get(name) or {}, kind == i
        a, b = _number(look, "line start width", .1), _number(look, "line end width", .1)
        wide[on] = (a + (b - a) * along[on]) / 2000 * note["thicker"].get(name, 1)          # millimeters across
        mats.append(_material("%s %s" % (ob.name.removesuffix(" Mesh"), name), look, find, UV in me.attributes))
    _put(me, WIDTH, "FLOAT", np.maximum(wide, 1e-6))
    old = [m for m in me.materials if m]
    hair = next((c for c in ob.children if c.type == "CURVES" and NODES in c.modifiers), None)
    if hair is None:
        hair = bpy.data.objects.new(ob.name.removesuffix(" Mesh") + " strands", bpy.data.hair_curves.new(ob.name))
        for c in ob.users_collection:
            c.objects.link(hair)
        hair.parent = ob
        hair.modifiers.new(NODES, "NODES")
    for data in (me, hair.data):
        data.materials.clear()
        for m in mats:
            data.materials.append(m)
    mod = hair.modifiers[NODES]
    was, mod.node_group = mod.node_group, _nodes(mats, ob)
    if was and not was.users:
        bpy.data.node_groups.remove(was)
    for m in old:
        if not m.users:
            bpy.data.materials.remove(m)


def _nodes(mats, ob):
    """The edges of ``ob`` in, curves with a thickness and a material out."""
    import bpy
    t = bpy.data.node_groups.new(NODES, "GeometryNodeTree")
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    x = [0]

    def node(kind, **kw):
        n = t.nodes.new(kind)
        for k, v in kw.items():
            setattr(n, k, v)
        n.location.x = x[0]
        x[0] += 180
        return n

    def value(name, kind):
        n = node("GeometryNodeInputNamedAttribute", data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]
    edges = node("GeometryNodeObjectInfo", transform_space="RELATIVE")
    edges.inputs["Object"].default_value = ob
    now = edges.outputs["Geometry"]
    curve = node("GeometryNodeMeshToCurve")
    t.links.new(now, curve.inputs[0])
    thick = node("GeometryNodeSetCurveRadius")
    t.links.new(curve.outputs[0], thick.inputs[0])
    t.links.new(value(WIDTH, "FLOAT"), thick.inputs["Radius"])
    now = thick.outputs[0]
    for i, m in enumerate(mats):
        put = node("GeometryNodeSetMaterial")
        put.inputs["Material"].default_value = m
        if len(mats) > 1:
            same = node("FunctionNodeCompare", data_type="INT", operation="EQUAL")
            a, b = [s for s in same.inputs if s.type == "INT" and s.enabled][:2]
            t.links.new(value(SURFACE, "INT"), a)
            b.default_value = i
            t.links.new(same.outputs[0], put.inputs["Selection"])
        t.links.new(now, put.inputs[0])
        now = put.outputs[0]
    t.links.new(now, node("NodeGroupOutput").inputs[0])
    return t


def _material(name, look, find, has_uv):
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    end = t.nodes.new("ShaderNodeOutputMaterial")
    melanin = _number(look, "melanin", None)
    share = _share(t, look)
    hair, color = _strand(t, look, find, has_uv, (ROOT, TIP), share, melanin,
                          1 if melanin is None else _number(look, "diffuse strength", .8))
    out, dye = hair.outputs[0], min(1, max(0, _number(look, "highlight weight", 0))) if melanin is not None else 0
    if dye:                                         # the shader with melanin has a second color that dyes the first
        over, color2 = _strand(t, look, find, has_uv, ("highlight root color", "tip highlight color"), share, None, 1)
        both = t.nodes.new("ShaderNodeMixShader")
        both.inputs[0].default_value = dye
        t.links.new(out, both.inputs[1])
        t.links.new(over.outputs[0], both.inputs[2])
        out, both.location.x, over.location = both.outputs[0], 650, (400, -400)
        color = [p * (1 - dye) + q * dye for p, q in zip(color, color2)]
    t.links.new(out, end.inputs["Surface"])
    end.location.x = 850
    m.diffuse_color = (*color, 1)
    return m


def _share(t, look):
    """How much of the tip's color there is, from the root to the tip."""
    import numpy as np
    far = t.nodes.new("ShaderNodeAttribute")
    far.attribute_name, far.location.x = ALONG, -400
    ramp = t.nodes.new("ShaderNodeFloatCurve")
    ramp.location.x = -200
    ts = np.linspace(0, 1, 6)
    ys = _gain(_bias(ts, _number(look, "root to tip bias", .5)), _number(look, "root to tip gain", .5))
    for x, y in list(zip(ts, ys))[1:-1]:
        ramp.mapping.curves[0].points.new(float(x), float(y))
    ramp.mapping.update()
    t.links.new(far.outputs["Fac"], ramp.inputs["Value"])
    return ramp.outputs[0]


def _strand(t, look, find, has_uv, keys, share, melanin, strength):
    """A hair shader with a color for the root and one for the tip: its node, and the color in short."""
    shell = _shell()
    hair = t.nodes.new("ShaderNodeBsdfHairPrincipled")
    hair.location.x = 400
    hair.parametrization = "MELANIN" if melanin is not None else "COLOR"
    into = hair.inputs["Tint" if melanin is not None else "Color"]
    if melanin is not None:
        hair.inputs["Melanin"].default_value = min(1, max(0, melanin))
        hair.inputs["Melanin Redness"].default_value = min(1, max(0, _number(look, "melanin redness", .5)))
        hair.inputs["Random Color"].default_value = 0
    hair.inputs["Roughness"].default_value = min(1, max(.05, _number(look, "roughness", _number(look, "base_roughness", .3))))
    ends, through = [], {ROOT: "root transmission color", TIP: "tip transmission color"}
    for key in keys:
        c = look.get(key) or look.get("diffuse") or {}
        rgb = c.get("v") if isinstance(c.get("v"), (list, tuple)) and len(c["v"]) == 3 else (.3, .2, .1)
        rgb = [1 - strength + strength * shell._linear(float(v)) for v in rgb]
        other = (look.get(through.get(key)) or {}).get("v")         # the light that comes through has a color of its own
        if isinstance(other, (list, tuple)) and len(other) == 3 and key in look:
            rgb = [(2 * a + shell._linear(float(b))) / 3 for a, b in zip(rgb, other)]
        file = find(c["p"]) if c.get("p") and find and has_uv else ""
        ends.append((rgb, file))
    mix = t.nodes.new("ShaderNodeMix")
    mix.data_type, mix.blend_type = "RGBA", "MIX"
    a, b = [s for s in mix.inputs if s.type == "RGBA"][:2]
    for socket, (rgb, file) in zip((a, b), ends):
        socket.default_value = (*rgb, 1)
        if file:
            pic = t.nodes.new("ShaderNodeTexImage")
            pic.image = shell._image(file, False)
            where = t.nodes.new("ShaderNodeAttribute")
            where.attribute_name = UV
            t.links.new(where.outputs["Vector"], pic.inputs["Vector"])
            tint = t.nodes.new("ShaderNodeMix")
            tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
            tint.inputs[0].default_value = 1
            c, d = [s for s in tint.inputs if s.type == "RGBA"][:2]
            t.links.new(pic.outputs["Color"], c)
            d.default_value = (*rgb, 1)
            t.links.new(next(s for s in tint.outputs if s.type == "RGBA"), socket)
    t.links.new(share, mix.inputs[0])
    t.links.new(next(s for s in mix.outputs if s.type == "RGBA"), into)
    mix.location.x = 150
    dark = 1 - .7 * min(1, melanin or 0)
    return hair, [(p + q) / 2 * dark for p, q in zip(ends[0][0], ends[1][0])]
