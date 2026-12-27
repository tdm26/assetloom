"""A small but complete DAZ figure ("MiniGen") in real DSON: mesh, UVs, bones with
centre/end points, skin binding with weights, materials, plus a morph, a pose preset and a
material preset. Real enough for the actual Diffeomorphic importer to load."""
import json
import math
import os
import struct
import zlib

ROOT_URL = "/data/AssetLoom Test/MiniGen/MiniGen.dsf"
RINGS, SIDES, STEP, RADIUS = 19, 8, 10.0, 12.0          # cm, Y up like DAZ
BONES = [  # id, parent, centre, end
    ("hip", None, (0, 90, 0), (0, 100, 0)),
    ("pelvis", "hip", (0, 90, 0), (0, 80, 0)),
    ("spine1", "hip", (0, 100, 0), (0, 140, 0)),
    ("head", "spine1", (0, 150, 0), (0, 180, 0)),
    ("l_thigh", "pelvis", (6, 80, 0), (6, 40, 0)),
    ("r_thigh", "pelvis", (-6, 80, 0), (-6, 40, 0)),
    ("l_foot", "l_thigh", (0, 30, 0), (0, 5, 10)),
    ("l_toes", "l_foot", (0, 5, 10), (0, 5, 20)),
]


def enc(u):
    return u.replace(" ", "%20")


def _ch(vals):
    return [{"id": a, "type": "float", "name": a, "value": v} for a, v in zip("xyz", vals)]


def verts():
    out = []
    for r in range(RINGS):
        y = r * STEP
        for s in range(SIDES):
            a = 2 * math.pi * s / SIDES
            out.append([RADIUS * math.cos(a), y, RADIUS * math.sin(a)])
    return out


def faces():
    out = []
    for r in range(RINGS - 1):
        mat = 1 if r >= 15 else 0
        for s in range(SIDES):
            a, b = r * SIDES + s, r * SIDES + (s + 1) % SIDES
            out.append([0, mat, a, b, b + SIDES, a + SIDES])
    return out


def bone_of(y):
    if y >= 150:
        return "head"
    if y >= 100:
        return "spine1"
    if y >= 80:
        return "hip"
    return "l_thigh"


def write_json(root, url, doc):
    p = os.path.join(root, *url.strip("/").split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    return p


def png(path, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * 4 for _ in range(4))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(data)


def build(root):
    V, F = verts(), faces()
    n = len(V)
    weights = {}
    for i, v in enumerate(V):
        weights.setdefault(bone_of(v[1]), []).append([i, 1.0])
    figure = {
        "file_version": "0.6.0.0",
        "asset_info": {"id": enc(ROOT_URL), "type": "figure", "contributor": {"author": "AssetLoom tests"}},
        "geometry_library": [{
            "id": "MiniGen-1", "name": "MiniGen", "type": "polygon_mesh",
            "vertices": {"count": n, "values": V},
            "polygon_groups": {"count": 1, "values": ["body"]},
            "polygon_material_groups": {"count": 2, "values": ["Body", "Head"]},
            "polylist": {"count": len(F), "values": F},
            "default_uv_set": enc(ROOT_URL + "#default")}],
        "uv_set_library": [{"id": "default", "name": "default", "label": "Default UVs", "vertex_count": n,
                            "uvs": {"count": n, "values": [[(i % SIDES) / SIDES, (i // SIDES) / RINGS] for i in range(n)]},
                            "polygon_vertex_indices": []}],
        "node_library": [{"id": "MiniGen", "name": "MiniGen", "type": "figure", "label": "MiniGen",
                          "rotation_order": "YZX", "center_point": _ch((0, 0, 0)), "end_point": _ch((0, 180, 0)),
                          "orientation": _ch((0, 0, 0))}] +
        [{"id": b, "name": b, "type": "bone", "label": b, "parent": "#" + (p or "MiniGen"), "rotation_order": "YZX",
          "center_point": _ch(c), "end_point": _ch(e), "orientation": _ch((0, 0, 0)),
          "rotation": _ch((0, 0, 0)), "translation": _ch((0, 0, 0)), "scale": _ch((1, 1, 1))}
         for b, p, c, e in BONES],
        "modifier_library": [{"id": "SkinBinding", "name": "SkinBinding", "parent": "#MiniGen",
                              "skin": {"node": "#MiniGen", "geometry": "#MiniGen-1", "vertex_count": n,
                                       "joints": [{"id": b, "node": "#" + b,
                                                   "node_weights": {"count": len(weights.get(b, [])),
                                                                    "values": weights.get(b, [])}}
                                                  for b, _p, _c, _e in BONES]}}],
        "material_library": [{"id": m, "name": m, "type": "studio/material/uber_iray",
                              "diffuse": {"channel": {"id": "color", "type": "color", "value": [0.8, 0.6, 0.5]}}}
                             for m in ("Body", "Head")],
    }
    P = {"figure_dsf": write_json(root, ROOT_URL, figure)}
    u = enc(ROOT_URL)
    scene_nodes = [{"id": "MiniGen", "url": u + "#MiniGen", "name": "MiniGen", "label": "MiniGen",
                    "geometries": [{"id": "MiniGen-1", "url": u + "#MiniGen-1"}]}]
    scene_nodes += [{"id": b, "url": u + "#" + b, "name": b, "parent": "#" + (p or "MiniGen")} for b, p, _c, _e in BONES]
    P["figure_duf"] = write_json(root, "/People/AssetLoom Test/MiniGen.duf", {
        "file_version": "0.6.0.0", "asset_info": {"id": enc("/People/AssetLoom Test/MiniGen.duf"), "type": "figure"},
        "scene": {"nodes": scene_nodes,
                  "modifiers": [{"id": "SkinBinding", "url": u + "#SkinBinding", "parent": "#MiniGen"}],
                  "materials": [{"id": m, "url": u + "#" + m, "geometry": "#MiniGen-1", "groups": [m]}
                                for m in ("Body", "Head")]}})
    # a morph: widen the head
    murl = "/data/AssetLoom Test/MiniGen/Morphs/Test/head_Wide.dsf"
    deltas = [[i, V[i][0] * 0.3, 0, V[i][2] * 0.3] for i in range(n) if V[i][1] >= 150]
    P["morph"] = write_json(root, murl, {
        "file_version": "0.6.0.0", "asset_info": {"id": enc(murl), "type": "modifier"},
        "modifier_library": [{"id": "head_Wide", "name": "head_Wide", "parent": u + "#MiniGen",
                              "presentation": {"type": "Modifier/Shape"},
                              "channel": {"id": "value", "type": "float", "name": "head_Wide", "label": "Head Wide",
                                          "visible": True, "value": 0, "min": 0, "max": 1},
                              "region": "Head", "group": "/Morphs/Head",
                              "morph": {"vertex_count": n, "deltas": {"count": len(deltas), "values": deltas}}}],
        "scene": {"modifiers": [{"id": "head_Wide-1", "url": enc(murl) + "#head_Wide"}]}})
    curl = "/data/AssetLoom Test/MiniGen/Morphs/Test/body_Big.dsf"
    deltas = [[i, V[i][0] * 0.5, 0, V[i][2] * 0.5] for i in range(n) if 80 <= V[i][1] < 150]
    P["body_morph"] = write_json(root, curl, {
        "file_version": "0.6.0.0", "asset_info": {"id": enc(curl), "type": "modifier"},
        "modifier_library": [{"id": "body_Big", "name": "body_Big", "parent": u + "#MiniGen",
                              "presentation": {"type": "Modifier/Shape"},
                              "channel": {"id": "value", "type": "float", "name": "body_Big", "label": "Body Big",
                                          "visible": True, "value": 0, "min": 0, "max": 1},
                              "region": "Torso", "group": "/Morphs/Body",
                              "morph": {"vertex_count": n, "deltas": {"count": len(deltas), "values": deltas}}}],
        "scene": {"modifiers": [{"id": "body_Big-1", "url": enc(curl) + "#body_Big"}]}})
    # a morph made for another mesh (vertex count mismatch)
    burl = "/data/AssetLoom Test/MiniGen/Morphs/Test/wrong_Mesh.dsf"
    P["bad_morph"] = write_json(root, burl, {
        "file_version": "0.6.0.0", "asset_info": {"id": enc(burl), "type": "modifier"},
        "modifier_library": [{"id": "wrong_Mesh", "name": "wrong_Mesh", "parent": u + "#MiniGen",
                              "presentation": {"type": "Modifier/Shape"},
                              "channel": {"id": "value", "type": "float", "name": "wrong_Mesh", "label": "Wrong Mesh",
                                          "visible": True, "value": 0, "min": 0, "max": 1},
                              "morph": {"vertex_count": 16556, "deltas": {"count": 1, "values": [[0, 1, 0, 0]]}}}],
        "scene": {"modifiers": [{"id": "wrong_Mesh-1", "url": enc(burl) + "#wrong_Mesh"}]}})
    # a pose preset
    P["pose"] = write_json(root, "/People/AssetLoom Test/Poses/Bend.duf", {
        "file_version": "0.6.0.0", "asset_info": {"id": enc("/People/AssetLoom Test/Poses/Bend.duf"), "type": "preset_pose"},
        "scene": {"animations": [{"url": "name://@selection/spine1:?rotation/x/value", "keys": [[0, 30]]},
                                 {"url": "name://@selection/head:?rotation/y/value", "keys": [[0, 20]]}]}})
    # a material preset with a texture
    tex = "/Runtime/Textures/AssetLoom Test/skin_red.png"
    png(os.path.join(root, *tex.strip("/").split("/")), (200, 40, 40))
    P["material"] = write_json(root, "/People/AssetLoom Test/Materials/Red Skin.duf", {
        "file_version": "0.6.0.0",
        "asset_info": {"id": enc("/People/AssetLoom Test/Materials/Red Skin.duf"), "type": "preset_material"},
        "scene": {"materials": [{"id": "Body", "url": "#Body", "geometry": "#MiniGen-1", "groups": ["Body"],
                                 "diffuse": {"channel": {"id": "color", "type": "color", "value": [1, 1, 1],
                                                         "image_file": enc(tex)}},
                                 "extra": [{"type": "studio/material/uber_iray", "channels": [
                                     {"channel": {"id": "Diffuse Color", "type": "color", "value": [1, 1, 1],
                                                  "image_file": enc(tex)}}]}]}]}})
    # both surfaces, in the other order than the figure has them
    P["both"] = write_json(root, "/People/AssetLoom Test/Materials/Two Colors.duf", {
        "file_version": "0.6.0.0",
        "asset_info": {"id": enc("/People/AssetLoom Test/Materials/Two Colors.duf"), "type": "preset_material"},
        "scene": {"materials": [{"id": m, "url": "#" + m, "geometry": "#MiniGen-1", "groups": [m],
                                 "diffuse": {"channel": {"id": "color", "type": "color", "value": rgb}}}
                                for m, rgb in (("Head", [0, 1, 0]), ("Body", [0, 0, 1]))]}})
    P["shirt"] = _shirt(root)
    return P


def bend(p, angle):
    """A point turned about x at the foot's joint."""
    a = math.radians(angle)
    y, z = p[1] - 30, p[2]
    return [p[0], 30 + y * math.cos(a) - z * math.sin(a), y * math.sin(a) + z * math.cos(a)]


def _shirt(root, name="Mini Shirt", prefix="", base="", bent=0, hides=()):
    """A conforming shirt around rings 9 to 14, with an extra bone of its own. ``prefix`` renames
    its bones: then it is made for another figure, ``base`` ("/Old/Female"). ``bent``: a shoe around rings 0 to 3
    instead, modelled for a foot that is turned that many degrees already. ``hides``: the faces of the
    body that are not seen while it is worn."""
    url = "/data/AssetLoom Test/%s/%s.dsf" % (name, name)
    u, (first, last) = enc(url), (0, 3) if bent else (9, 14)
    V = [[v[0] * 1.1, v[1], v[2] * 1.1] for v in verts()[first * SIDES:(last + 1) * SIDES]]
    F = [[0, 0] + [i - first * SIDES for i in f[2:]] for f in faces()[first * SIDES:last * SIDES]]
    bones = [(prefix + b, (prefix + p) if p else None, c, e) for b, p, c, e in BONES[:4]] + \
        [("shirt_tag", prefix + "spine1", (0, 140, -13), (0, 145, -13))]
    if bent:
        V = [bend(v, bent) for v in V]
        bones = [(b, p, bend(c, bent), bend(e, bent)) if b in ("l_foot", "l_toes") else (b, p, c, e)
                 for b, p, c, e in BONES]
    n = len(V)
    weights = {}
    for i, v in enumerate(V):
        weights.setdefault("l_foot" if bent else prefix + bone_of(v[1]), []).append([i, 1.0])
    write_json(root, url, {
        "file_version": "0.6.0.0", "asset_info": {"id": u, "type": "figure"},
        "geometry_library": [{
            "id": "Shirt-1", "name": "Shirt", "type": "polygon_mesh", "vertices": {"count": n, "values": V},
            "polygon_groups": {"count": 1, "values": ["shirt"]},
            "polygon_material_groups": {"count": 1, "values": ["Cloth"]},
            "polylist": {"count": len(F), "values": F}, "default_uv_set": u + "#default",
            "graft": {"vertex_count": len(verts()), "poly_count": len(faces()), "vertex_pairs": {"count": 0, "values": []},
                      "hidden_polys": {"count": len(hides), "values": list(hides)}} if hides else {}}],
        "uv_set_library": [{"id": "default", "name": "default", "label": "Default UVs", "vertex_count": n,
                            "uvs": {"count": n, "values": [[(i % SIDES) / SIDES, (i // SIDES) / 6] for i in range(n)]},
                            "polygon_vertex_indices": []}],
        "node_library": [{"id": name, "name": name, "type": "figure", "label": name, "rotation_order": "YZX",
                          "center_point": _ch((0, 0, 0)), "end_point": _ch((0, 180, 0)), "orientation": _ch((0, 0, 0)),
                          "presentation": {"type": "Follower/Wardrobe", "preferred_base": base}}] +
        [{"id": b, "name": b, "type": "bone", "label": b, "parent": "#" + enc(p or name), "rotation_order": "YZX",
          "center_point": _ch(c), "end_point": _ch(e), "orientation": _ch((bent if b in ("l_foot", "l_toes") else 0, 0, 0)),
          "rotation": _ch((0, 0, 0)), "translation": _ch((0, 0, 0)), "scale": _ch((1, 1, 1))} for b, p, c, e in bones],
        "modifier_library": [{"id": "SkinBinding", "name": "SkinBinding", "parent": "#" + enc(name),
                              "skin": {"node": "#" + enc(name), "geometry": "#Shirt-1", "vertex_count": n,
                                       "joints": [{"id": b, "node": "#" + b,
                                                   "node_weights": {"count": len(weights.get(b, [])),
                                                                    "values": weights.get(b, [])}}
                                                  for b, _p, _c, _e in bones]}}],
        "material_library": [{"id": "Cloth", "name": "Cloth", "type": "studio/material/uber_iray",
                              "diffuse": {"channel": {"id": "color", "type": "color", "value": [0.1, 0.2, 0.8]}}}]})
    nodes = [{"id": name, "url": u + "#" + enc(name), "name": name, "label": name,
              "conform_target": "name://@selection:",
              "geometries": [{"id": "Shirt-1", "url": u + "#Shirt-1"}]}]
    nodes += [{"id": b, "url": u + "#" + b, "name": b, "parent": "#" + enc(p or name)} for b, p, _c, _e in bones]
    duf = "/People/AssetLoom Test/Clothing/%s.duf" % name
    return write_json(root, duf, {
        "file_version": "0.6.0.0", "asset_info": {"id": enc(duf), "type": "wearable"},
        "scene": {"nodes": nodes,
                  "modifiers": [{"id": "SkinBinding", "url": u + "#SkinBinding", "parent": "#" + enc(name)}],
                  "materials": [{"id": "Cloth", "url": u + "#Cloth", "geometry": "#Shirt-1", "groups": ["Cloth"]}]}})


def clone(root, figure="OldFemale", wider=1.2, turned="g8_spine1", angle=0):
    """What DAZ Studio fits another figure's clothing with: MiniGen in that figure's shape, and how its joints turn."""
    home = ROOT_URL.rsplit("/", 1)[0]
    moves = [[i, v[0] * (wider - 1), 0, v[2] * (wider - 1)] for i, v in enumerate(verts())]
    write_json(root, home + "/Morphs/AssetLoom/Clones/Clone%s.dsf" % figure, {"modifier_library": [{
        "id": "Clone" + figure, "parent": enc(ROOT_URL) + "#MiniGen-1",
        "morph": {"vertex_count": len(moves), "deltas": {"count": len(moves), "values": moves}}}]})
    write_json(root, home + "/Tools/Clones/Clone%s.dsj" % figure, {"file_type": "template_clone", "nodes": [
        {"id": turned, "center_point": [0, 100, 0], "end_point": [0, 140, 0], "orientation": [0, 0, 0],
         "translation": [0, 0, 0], "rotation": [0, 0, angle], "scale": [1, 1, 1, 1]}]})


if __name__ == "__main__":
    import sys
    print(json.dumps(build(sys.argv[1]), indent=1))
