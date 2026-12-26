"""A made-up figure in the folder of Genesis 9 and clothing on it (a long shirt with cuffs, shorts, a skirt), in real DSON.
The shapes are drawn from rounded limbs, so they have the topology of clothing: sleeves that grow out of a body."""
import json
import os

import numpy as np
from PIL import Image, ImageDraw

FIG = "/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf"
BONES = {  # name: (parent, joint, end)
    "hip": ("", (0, 100, 0), (0, 95, 0)), "pelvis": ("hip", (0, 100, 0), (0, 88, 0)), "spine1": ("hip", (0, 104, 0), (0, 120, 0)),
    "spine3": ("spine1", (0, 120, 0), (0, 146, 0)), "neck1": ("spine3", (0, 148, 0), (0, 156, 0)), "head": ("neck1", (0, 156, 0), (0, 172, 0)),
    "l_shoulder": ("spine3", (3, 143, 0), (15, 143, 0)), "l_upperarm": ("l_shoulder", (16, 142, 0), (35, 123, 0)),
    "l_forearm": ("l_upperarm", (35, 123, 0), (53, 105, 2)), "l_hand": ("l_forearm", (53, 105, 2), (64, 94, 3)),
    "l_thigh": ("pelvis", (9, 94, 0), (9.5, 52, 1)), "l_shin": ("l_thigh", (9.5, 52, 1), (10, 9, -1)), "l_foot": ("l_shin", (10, 9, -1), (10, 3, 14))}
for _n, (_p, _a, _b) in list(BONES.items()):
    if _n.startswith("l_"):
        BONES["r_" + _n[2:]] = (_p.replace("l_", "r_", 1) if _p.startswith("l_") else _p, (-_a[0], *_a[1:]), (-_b[0], *_b[1:]))
SIZE = {"pelvis": (13, 11), "spine1": (12, 12), "spine3": (13.5, 12), "neck1": (5, 5), "head": (8, 8), "shoulder": (6, 6), "upperarm": (5, 4),
        "forearm": (4, 3), "hand": (3, 2), "thigh": (7.4, 5.2), "shin": (5.0, 3.6), "foot": (3.8, 3)}
SUIT = list(BONES)
STEP = 1.6


def _limb(p, name):
    """Distance from a bone's rounded limb; bodies are flatter than wide."""
    _q, a, b = BONES[name]
    a, b = np.array(a, float), np.array(b, float)
    r0, r1 = SIZE.get(name) or SIZE.get(name[2:]) or (10, 10)
    q = p.copy()
    if name in ("pelvis", "spine1", "spine3"):
        q[..., 2] *= 1.45
    d = b - a
    t = np.clip(((q - a) @ d) / (d @ d), 0, 1)
    return np.linalg.norm(q - a - t[..., None] * d, axis=-1) - (r0 + (r1 - r0) * t)


def _field(p, names, soft=2.0):
    out = None
    for n in names:
        d = _limb(p, n)
        if out is None:
            out = d
            continue
        h = np.clip(.5 + .5 * (d - out) / soft, 0, 1)
        out = d * (1 - h) + out * h - soft * h * (1 - h)
    return out


def surface(names, away=0.0, step=STEP):
    """The skin of some limbs as quads (surface nets), ``away`` cm bigger."""
    lo, hi = np.array([-72, -6, -22.0]), np.array([72, 186, 24.0])
    n = np.ceil((hi - lo) / step).astype(int)
    ax = [lo[k] + step * np.arange(n[k]) for k in range(3)]
    g = np.stack(np.meshgrid(*ax, indexing="ij"), -1)
    v = _field(g, [x for x in names if x != "hip"]) - away
    s = v < 0
    acc, cnt = np.zeros((*(n - 1), 3)), np.zeros(n - 1)
    sl = lambda k, on: tuple(slice(1, None) if (j == k and on) else slice(None, -1) if j == k else slice(None) for j in range(3))
    faces = []
    for k in range(3):
        a, b = v[sl(k, 0)], v[sl(k, 1)]
        cross = (a < 0) != (b < 0)
        i = np.argwhere(cross)
        t = a[cross] / (a[cross] - b[cross])
        p = lo + i * step
        p[:, k] += t * step
        o1, o2 = (k + 1) % 3, (k + 2) % 3
        cells = []
        for d1, d2 in ((0, 0), (-1, 0), (-1, -1), (0, -1)):
            c = i.copy()
            c[:, o1] += d1
            c[:, o2] += d2
            np.add.at(acc, tuple(c.T), p)
            np.add.at(cnt, tuple(c.T), 1)
            cells.append(c)
        q = np.stack(cells, 1)
        flip = ~s[sl(k, 0)][cross]
        q[flip] = q[flip][:, ::-1]
        faces.append(q)
    ids = np.full(cnt.shape, -1)
    ids[cnt > 0] = np.arange((cnt > 0).sum())
    pos = acc[cnt > 0] / cnt[cnt > 0][:, None]
    q = np.concatenate(faces)
    f = ids[q[..., 0], q[..., 1], q[..., 2]]
    n1 = np.cross(pos[f[:, 1]] - pos[f[:, 0]], pos[f[:, 2]] - pos[f[:, 0]])
    mid = pos[f].mean(1)
    e = 1e-2 * n1 / np.maximum(np.linalg.norm(n1, axis=1, keepdims=True), 1e-9)
    wrong = _field(mid + e, [x for x in names if x != "hip"]) < _field(mid - e, [x for x in names if x != "hip"])
    f[wrong] = f[wrong][:, ::-1]
    return pos, f


def weights(pos, names):
    d = np.stack([np.maximum(_limb(pos, n) + 3, .05) if n != "hip" else np.full(len(pos), 1e3) for n in names], 1)
    w = 1 / d ** 4
    w /= w.sum(1, keepdims=True)
    w[w < .02] = 0
    return w / w.sum(1, keepdims=True)


def _xyz(v):
    return [{"id": k, "type": "float", "name": k, "value": float(x)} for k, x in zip("xyz", v)]


def _write(root, url, doc):
    p = os.path.join(root, *url.strip("/").split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    return p


def _skin(w, names, fig, geo, n):
    return {"id": "SkinBinding", "name": "SkinBinding", "parent": "#" + fig, "skin": {
        "node": "#" + fig, "geometry": "#" + geo, "vertex_count": n,
        "joints": [{"id": b, "node": "#" + b, "node_weights": {
            "count": int((w[:, i] > 0).sum()), "values": [[int(j), float(w[j, i])] for j in np.flatnonzero(w[:, i])]}}
            for i, b in enumerate(names)]}}


def _nodes(fig, names, base=""):
    out = [{"id": fig, "name": fig, "type": "figure", "label": fig, "rotation_order": "YZX", "center_point": _xyz((0, 0, 0)),
            "end_point": _xyz((0, 180, 0)), "orientation": _xyz((0, 0, 0)),
            "presentation": {"type": "Follower/Wardrobe" if base else "Actor", "preferred_base": base}}]
    for b in names:
        par, a, e = BONES[b]
        out.append({"id": b, "name": b, "type": "bone", "label": b, "parent": "#" + (par or fig), "rotation_order": "YZX",
                    "center_point": _xyz(a), "end_point": _xyz(e), "orientation": _xyz((0, 0, 0)), "rotation": _xyz((0, 0, 0)),
                    "translation": _xyz((0, 0, 0)), "scale": _xyz((1, 1, 1))})
    return out


def texture():
    """Stripes and a print, so that it shows when the texture slips or is torn."""
    im = Image.new("RGB", (1024, 1024), (70, 110, 170))
    d = ImageDraw.Draw(im)
    for i in range(0, 1024, 32):
        d.line((0, i, 1024, i), fill=(230, 230, 235), width=6)
        d.line((i, 0, i, 1024), fill=(50, 80, 130), width=3)
    d.rectangle((200, 330, 310, 400), fill=(210, 50, 40))
    return im


def _straight(pos, f, planes):
    """The open edges lie on planes, as if cut with scissors."""
    e = np.concatenate([f[:, [k, (k + 1) % 4]] for k in range(4)])
    u, n = np.unique(np.sort(e, 1), axis=0, return_counts=True)
    v = np.unique(u[n == 1])
    for at, way in planes:
        d = (pos[v] - at) @ way
        k = np.abs(d) < 1.6 * STEP
        pos[v[k]] -= d[k, None] * way


def item(root, name, limbs, away, keep, cuff=None, skeleton=None, label=None, planes=()):
    """``keep(middle of the faces)``: which faces the item has. ``cuff(middle)``: faces of a second surface.
    ``planes``: [(place, direction)] of its edges."""
    pos, f = surface(limbs, away)
    f = f[keep(pos[f].mean(1))]
    used = np.unique(f)
    to = np.full(len(pos), -1)
    to[used] = np.arange(len(used))
    pos, f = pos[used], to[f]
    _straight(pos, f, planes)
    n = len(pos)
    names = skeleton or SUIT
    w = weights(pos, names)
    mid = pos[f].mean(1)
    mat = cuff(mid).astype(int) if cuff else np.zeros(len(f), int)
    nor = np.cross(pos[f[:, 2]] - pos[f[:, 0]], pos[f[:, 3]] - pos[f[:, 1]])
    back = nor[:, 2] < 0
    # front on the left half of the picture, back on the right half: the points of the seam have two places
    flat = np.stack([(pos[:, 0] + 75) / 310 + .008, pos[:, 1] / 200 + .02], 1)
    uvs = np.concatenate([flat, flat + [.5, 0]])
    front = np.zeros(n, bool)
    front[np.unique(f[~back])] = True
    poly = [[0, int(m), *map(int, q)] for m, q in zip(mat, f)]
    first = np.where(front, 0, n)
    uv = uvs[np.arange(n) + first]
    more = [[int(i), int(v), int(v + n)] for i in np.flatnonzero(back) for v in f[i] if front[v]]
    uvl = np.concatenate([uv, flat + [.5, 0]])
    url, u = "/data/Loom/%s/%s.dsf" % (name, name), name.replace(" ", "%20")
    enc = "/data/Loom/%s/%s.dsf" % (u, u)
    surf = ["Cloth", "Cuffs"] if cuff else ["Cloth"]
    _write(root, url, {
        "file_version": "0.6.0.0", "asset_info": {"id": enc, "type": "figure", "contributor": {"author": "Loom"}},
        "geometry_library": [{"id": "geo", "name": "geo", "type": "subdivision_surface", "edge_interpolation_mode": "edges_only",
                              "vertices": {"count": n, "values": pos.round(5).tolist()}, "polygon_groups": {"count": 1, "values": ["all"]},
                              # as in G9 Base Shorts: the outer region names only faces that are not there
                              "root_region": {"id": "Actor", "label": "Actor", "display_hint": "cards_on", "map": {"count": 1, "values": [9999999]},
                                              "children": [{"id": "Hip", "label": "Hip", "display_hint": "cards_off", "map": {"count": 2, "values": [0, 1]}}]},
                              "polygon_material_groups": {"count": len(surf), "values": surf}, "polylist": {"count": len(poly), "values": poly},
                              "default_uv_set": "/data/Loom/%s/UV%%20Sets/Loom/Base/default.dsf#default" % u, "extra": []}],
        "node_library": _nodes(name.replace(" ", ""), names, "/Genesis 9"),
        "modifier_library": [_skin(w, names, name.replace(" ", ""), "geo", n)]})
    _write(root, "/data/Loom/%s/UV Sets/Loom/Base/default.dsf" % name, {
        "file_version": "0.6.0.0", "asset_info": {"id": "/data/Loom/%s/UV%%20Sets/Loom/Base/default.dsf" % u, "type": "uv_set"},
        "uv_set_library": [{"id": "default", "name": "default", "label": "Default UVs", "vertex_count": n,
                            "uvs": {"count": len(uvl), "values": uvl.round(6).tolist()}, "polygon_vertex_indices": more}]})
    grow = np.flatnonzero(pos[:, 1] > 60)
    _write(root, "/data/Loom/%s/Morphs/Loom/Base/Puffy.dsf" % name, {
        "file_version": "0.6.0.0", "asset_info": {"id": "/data/Loom/%s/Morphs/Loom/Base/Puffy.dsf" % u, "type": "modifier"},
        "modifier_library": [{"id": "Puffy", "name": "Puffy", "parent": enc + "#geo", "channel": {"id": "value", "type": "float", "value": 0},
                              "formulas": [{"output": name.replace(" ", "") + ":" + enc + "#Puffy?value", "operations": []}],
                              "morph": {"vertex_count": n, "deltas": {"count": len(grow), "values": [[int(i), 0, 0, 1.5] for i in grow]}}}],
        "scene": {"modifiers": [{"id": "Puffy-1", "url": "#Puffy"}]}})
    tex = os.path.join(root, "Runtime", "Textures", "Loom")
    os.makedirs(tex, exist_ok=True)
    texture().save(os.path.join(tex, "cloth.png"))
    fig = name.replace(" ", "")
    duf = "/People/Genesis 9/Clothing/Loom/%s/%s.duf" % (name, name)
    return _write(root, duf, {
        "file_version": "0.6.0.0", "asset_info": {"id": duf.replace(" ", "%20"), "type": "wearable"},
        "scene": {"nodes": [{"id": fig + "-1", "url": enc + "#" + fig, "name": fig, "label": label or name, "conform_target": "#Genesis9",
                             "geometries": [{"id": "geo-1", "url": enc + "#geo", "name": "geo", "label": "Object", "type": "subdivision_surface"}]}]
                  + [{"id": b + "-1", "url": enc + "#" + b, "name": b, "label": b, "parent": "#%s-1" % (BONES[b][0] or fig)} for b in names],
                  "modifiers": [{"id": "SkinBinding-1", "url": enc + "#SkinBinding", "parent": "#geo-1"}],
                  "uvs": [{"id": "default-1", "url": "/data/Loom/%s/UV%%20Sets/Loom/Base/default.dsf#default" % u, "parent": "#geo-1"}],
                  "materials": [{"id": s + "-1", "url": "#" + s, "geometry": "#geo-1", "groups": [s],
                                 "uv_set": "/data/Loom/%s/UV%%20Sets/Loom/Base/default.dsf#default" % u,
                                 "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": [1, 1, 1] if s == "Cloth" else [.25, .25, .3],
                                                         "current_value": [1, 1, 1] if s == "Cloth" else [.25, .25, .3],
                                                         **({"image_file": "/Runtime/Textures/Loom/cloth.png"} if s == "Cloth" else {})}},
                                 "extra": [{"type": "studio/material/uber_iray"}, {"type": "studio_material_channels", "channels": [
                                     {"channel": {"id": "Metallic Weight", "type": "float", "value": 0, "current_value": 0}}]}]} for s in surf]},
        "material_library": [{"id": s} for s in surf]})


def _along(m, a, b):
    """How far places are along a bone on either side, from 0 to 1 between its joints; nothing for the rest of the body."""
    p = m.copy()
    p[:, 0] = np.abs(p[:, 0])
    a, b = np.array(BONES[a][1], float), np.array(BONES[b][1], float)
    d = b - a
    t = (p - a) @ d / (d @ d)
    return np.where(np.linalg.norm(p - a - t[:, None] * d, axis=1) < 9, t, -9)


SHIRT = [n for n in BONES if n.endswith(("spine1", "spine3", "pelvis", "thigh", "neck1", "shoulder", "upperarm", "forearm", "hand"))]
PANTS = [n for n in BONES if n.endswith(("spine1", "pelvis", "thigh", "shin"))]


def figure(root):
    pos, f = surface(SUIT)
    n = len(pos)
    w = weights(pos, SUIT)
    poly = [[0, 0, *map(int, q)] for q in f]
    _write(root, FIG, {
        "file_version": "0.6.0.0", "asset_info": {"id": FIG.replace(" ", "%20"), "type": "figure"},
        "geometry_library": [{"id": "g9", "name": "g9", "type": "subdivision_surface", "vertices": {"count": n, "values": pos.round(5).tolist()},
                              "polygon_groups": {"count": 1, "values": ["body"]}, "polygon_material_groups": {"count": 1, "values": ["Body"]},
                              "polylist": {"count": len(poly), "values": poly}}],
        "node_library": _nodes("Genesis9", SUIT), "modifier_library": [_skin(w, SUIT, "Genesis9", "g9", n)]})


def make(root, which=("shirt", "shorts", "hotpants", "skirt")):
    """{name: the item's file}"""
    root = str(root)
    figure(root)
    out = {}
    up = np.array([0, 1.0, 0])
    flat = lambda *ys: [(np.array([0, y, 0.0]), up) for y in ys]
    if "shirt" in which:
        arm = np.array(BONES["l_hand"][1], float) - BONES["l_forearm"][1]
        wrist, arm = np.array(BONES["l_forearm"][1]) + .96 * arm, arm / np.linalg.norm(arm)
        other = np.array([-1, 1, 1.0])
        out["shirt"] = item(root, "Loom Shirt", SHIRT, 1.5, lambda m: (m[:, 1] < 149) & (_along(m, "l_forearm", "l_hand") < .96)
                            & ((m[:, 1] > 90) | (np.abs(m[:, 0]) > 24)), lambda m: _along(m, "l_forearm", "l_hand") > .74,
                            planes=flat(90, 149) + [(wrist, arm), (wrist * other, arm * other)])
    few = [n for n in BONES if not n.endswith(("shin", "foot"))]
    if "shorts" in which:
        out["shorts"] = item(root, "Loom Shorts", PANTS, 1.2, lambda m: (m[:, 1] < 106) & (m[:, 1] > 64), None, few, planes=flat(64, 106))
    if "hotpants" in which:                                             # hardly any leg, and lace at the edge
        out["hotpants"] = item(root, "Loom Hotpants", PANTS, 1.2, lambda m: (m[:, 1] < 106) & (m[:, 1] > 74),
                               lambda m: m[:, 1] < 76, few, planes=flat(74, 106))
    if "skirt" in which:
        out["skirt"] = _skirt(root, few, flat(60, 107))
    return out


def _skirt(root, names, planes):
    """A tube around both legs."""
    old = dict(SIZE), dict(BONES)
    try:
        BONES["pelvis"] = ("hip", (0, 104, 0), (0, 40, 0))
        SIZE["pelvis"] = (17, 25)
        return item(root, "Loom Skirt", ["pelvis"], 1.0, lambda m: (m[:, 1] < 107) & (m[:, 1] > 60), None, names, planes=planes)
    finally:
        SIZE.update(old[0])
        BONES.update(old[1])
