"""Writes clothing with a changed shape (tailor.py) as a new item of the library.

The new item is complete in itself: mesh, texture places, bones and weights, and the maker's own morphs and maps for the
new mesh. It uses the maker's textures where they are. Nothing that is there already is touched."""
from __future__ import annotations

import copy
import datetime
import gzip
import json
import os
import re
from urllib.parse import quote, unquote

import numpy as np
from PIL import Image

from . import dazfile, design, meshview, tailor
from .design import CantDo, safe_name

FOLDER = "Custom Fits"              # beside the item
DATA = "data/AssetLoom"
RECIPE = "tailor.json"              # beside the mesh: what was done, to go on with it later
MOST_MORPHS = 3000
ROUNDS = 8                          # so often DAZ Studio takes the cloth out of the body
# shapes DAZ Studio makes itself for clothing that lacks them; on longer cloth its own are right, the maker's end too early
BY_ITSELF = re.compile(r"^(p?[JM]CM|e?JCM|FBM|PBM|FHM|PHM|CTRL|SCL|body_|head_|facs_|base_|BaseJoint|.*_(cbs|bs|ctrl)_|.*_(cbs|bs)$)", re.I)


def places(item_path: str, name: str) -> tuple[str, str, str]:
    """(the library, the new item's file, the folder of its data)"""
    from . import classify
    root = classify.daz_library_root(item_path)
    if not root:
        raise CantDo("This item is not in a DAZ library folder, so DAZ Studio could not find the new one.")
    d, item = os.path.split(item_path)
    if os.path.basename(d) != FOLDER:
        d = os.path.join(d, FOLDER)
    return root, os.path.join(d, safe_name(name) + ".duf"), os.path.join(
        root, *DATA.split("/"), safe_name(os.path.splitext(item)[0]), safe_name(name))


def free_name(item_path: str, name: str) -> str:
    base, n = safe_name(name), 1
    out = base
    while any(os.path.exists(p) for p in places(item_path, out)[1:]):
        n += 1
        out = "%s %d" % (base, n)
    return out


def _url(root: str, path: str) -> str:
    return quote("/" + os.path.relpath(path, root).replace("\\", "/"))


def _plain(url: str) -> str:
    return unquote(url).replace("\\", "/").lower()


# ------------------------------------------------------------------ the maker's maps on the new mesh
class _Maps:
    """Turns what is said about the points and faces of the maker's mesh into the same for the new mesh."""

    def __init__(self, cloth: tailor.Cloth, points: int):
        self.c, self.n = cloth, points
        own = cloth.part.copy()
        self.sewn = np.zeros(len(cloth.pos), bool)
        f = cloth.face[own > 0]
        self.sewn[f[f >= 0]] = True

    def values(self, vals) -> list:
        """[[point, number, ...], ...]"""
        a = np.asarray(vals, float)
        if a.ndim != 2 or a.shape[1] < 2:
            return []
        i = a[:, 0].astype(int)
        ok = (i >= 0) & (i < self.n)
        full = np.zeros((self.n, a.shape[1] - 1))
        full[i[ok]] = a[ok, 1:]
        new = (full[self.c.src] * self.c.w[..., None]).sum(1)
        k = np.flatnonzero(np.abs(new).max(1) > 1e-7)
        return [[int(j), *(round(float(x), 7) for x in new[j])] for j in k]

    def points(self, vals) -> list:
        on = np.zeros(self.n, bool)
        i = np.asarray(vals, int).reshape(-1)
        on[i[(i >= 0) & (i < self.n)]] = True
        return [int(j) for j in np.flatnonzero((on[self.c.src] * self.c.w).sum(1) > .5)]

    def faces(self, vals) -> list:
        on = set(int(v) for v in vals)
        return [i for i, p in enumerate(self.c.pid.tolist()) if p in on]


def _is_map(v) -> bool:
    x = v.get("values") if isinstance(v, dict) else None
    return bool(isinstance(x, list) and x and isinstance(x[0], list) and len(x[0]) in (2, 4) and isinstance(x[0][0], int))


def _carry(obj, maps: _Maps, inside=False) -> None:
    """Every map for the maker's number of points in a part of a file, wherever it is (skin, morphs, dForce weights)."""
    if isinstance(obj, list):
        for v in obj:
            _carry(v, maps, inside)
    elif isinstance(obj, dict):
        for k in ("vertex_count", "blend_vertex_count"):
            if obj.get(k) == maps.n:
                obj[k] = len(maps.c.pos)
                inside = True
        for k, v in obj.items():
            if inside and _is_map(v):
                v["values"] = maps.values(v["values"])
                v["count"] = len(v["values"])
            else:
                _carry(v, maps, inside)


def _rename(obj, names: dict):
    """The same structure with other files named in it. names: {plain old path: new url}"""
    if isinstance(obj, dict):
        return {k: _rename(v, names) for k, v in obj.items()}
    if isinstance(obj, list):
        return obj if obj and isinstance(obj[0], (int, float)) else [_rename(v, names) for v in obj]
    if isinstance(obj, str) and "/data/" in obj.lower():
        m = re.match(r"^([^/]*)(/[^#?]*)(.*)$", obj, re.S)
        if m:
            new = names.get(_plain(m[2]))
            if new:
                return m[1] + new + m[3]
    return obj


# ------------------------------------------------------------------ the files
def _geometry(g: tailor.Garment, b: tailor.Built, maps: _Maps, uv_url: str) -> dict:
    c, old = b.cloth, g.geo
    geo = {k: copy.deepcopy(v) for k, v in old.items() if k not in ("vertices", "polylist", "graft", "edge_weights", "vertex_weights")}
    geo["vertices"] = {"count": len(c.pos), "values": c.pos.round(6).tolist()}
    groups = list((old.get("polygon_groups") or {}).get("values") or ["default"])
    geo["polygon_groups"] = {"count": len(groups), "values": groups}
    geo["polygon_material_groups"] = {"count": len(b.surfaces), "values": list(b.surfaces)}
    geo["polylist"] = {"count": len(c.face), "values": [
        [gr, m, *f[:3]] if f[3] < 0 else [gr, m, *f] for gr, m, f in zip(c.group.tolist(), c.mat.tolist(), c.face.tolist())]}
    geo["default_uv_set"] = uv_url
    whole = np.flatnonzero((c.w[:, 0] > .999) & ~c.new)
    to = {int(c.src[i, 0]): int(i) for i in whole}
    for k, n in (("edge_weights", 2), ("vertex_weights", 1)):
        v = (old.get(k) or {}).get("values")
        if v:
            v = [[*(to[p] for p in x[:n]), *x[n:]] for x in v if all(p in to for p in x[:n])]
            if v:
                geo[k] = {"count": len(v), "values": v}

    # DAZ Studio refuses the whole mesh when one of these lists is there and empty: leave an empty one out
    def regions(r):
        if isinstance(r, dict):
            m = r.get("map")
            if isinstance(m, dict) and isinstance(m.get("values"), list):
                m["values"] = maps.faces(m["values"])
                m["count"] = len(m["values"])
                if not m["values"]:
                    del r["map"]
            for ch in r.get("children") or []:
                regions(ch)
    for k in ("root_region", "region"):
        regions(geo.get(k))
    rig = geo.get("rigidity")
    if isinstance(rig, dict):
        if _is_map(rig.get("weights") or {}):
            rig["weights"]["values"] = maps.values(rig["weights"]["values"])
            rig["weights"]["count"] = len(rig["weights"]["values"])
            if not rig["weights"]["values"]:
                del rig["weights"]
        for gr in rig.get("groups") or []:
            for k in ("reference_vertices", "mask_vertices"):
                if isinstance(gr.get(k), dict) and isinstance(gr[k].get("values"), list):
                    gr[k]["values"] = maps.points(gr[k]["values"])
                    gr[k]["count"] = len(gr[k]["values"])
                    if not gr[k]["values"]:
                        del gr[k]
        if rig.get("groups"):            # a stiff part that was cut off has nothing left to keep stiff
            rig["groups"] = [gr for gr in rig["groups"] if "reference_vertices" in gr]
        if not rig.get("groups") and not rig.get("weights"):
            geo.pop("rigidity")
    return geo


def _uv_set(b: tailor.Built, uid: str) -> dict:
    c = b.cloth
    n = len(c.pos)
    f, k = np.nonzero(c.face >= 0)
    v, uv = c.face[f, k], c.uv[f, k]
    key = np.concatenate([v[:, None], np.rint(uv * 1e6).astype(np.int64)], 1)
    u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    out = np.zeros((n, 2))
    number = np.empty(len(u), int)
    lead = np.append(True, u[1:, 0] != u[:-1, 0])       # the first place of a point has the point's own number
    number[lead] = u[lead, 0]
    number[~lead] = n + np.arange((~lead).sum())
    out = np.concatenate([out, uv[first[~lead]]])
    out[u[lead, 0]] = uv[first[lead]]
    no = number[inv]
    other = np.flatnonzero(no != v)
    return {"id": uid, "name": uid, "label": "Default UVs", "vertex_count": n,
            "uvs": {"count": len(out), "values": out.round(7).tolist()},
            "polygon_vertex_indices": [[int(f[i]), int(v[i]), int(no[i])] for i in other]}


def _weights(g: tailor.Garment, b: tailor.Built, doc: dict, maps: _Maps) -> list:
    """The bones of the new mesh, in the copy of the item's file. Gives the bones that were added."""
    c = b.cloth
    names = {str(x.get("id")): str(x.get("name") or x.get("id")) for x in doc.get("node_library") or []}
    ids = {v: k for k, v in names.items()}
    skin = next((m["skin"] for m in doc.get("modifier_library") or [] if m.get("skin")
                 and design._id(m["skin"].get("geometry")) in ("", str(g.geo.get("id")))), None)
    added = []
    for j in b.joints[len(g.joints):]:                  # with every bone between it and the ones that are there
        todo, n = [], j
        while n in g.bones and n not in ids and len(todo) < 40:
            todo.append(n)
            n = g.bones[n][2]
        root = next((str(x["id"]) for x in doc["node_library"] if x.get("type") == "figure"), "")
        for x in reversed(todo):
            up = g.bones[x][2]
            node = copy.deepcopy(g.bones[x][3])
            node["id"], node["parent"] = x, "#" + quote(ids.get(up, root))
            node.pop("formulas", None)
            doc["node_library"].append(node)
            ids[x] = x
            added.append(x)
    skin["vertex_count"] = len(c.pos)
    have = {}
    for jt in skin.get("joints") or []:
        nid = design._id(jt.get("node"))
        have[names.get(nid, nid)] = jt
    for i, j in enumerate(b.joints):
        jt = have.get(j)
        if jt is None:
            if j not in ids:
                continue
            jt = {"id": ids[j], "node": "#" + quote(ids[j])}
            skin.setdefault("joints", []).append(jt)
        three = not (jt.get("node_weights") or {}).get("values") and any(_is_map(v) for v in (jt.get("local_weights") or {}).values())
        for k in ("local_weights", "scale_weights"):
            for v in (jt.get(k) or {}).values() if isinstance(jt.get(k), dict) else ():
                if _is_map(v):
                    v["values"] = maps.values(v["values"])
                    v["count"] = len(v["values"])
            if _is_map(jt.get(k) or {}):
                jt[k]["values"] = maps.values(jt[k]["values"])
                jt[k]["count"] = len(jt[k]["values"])
        if not three:
            col = c.skin[:, i]
            k = np.flatnonzero(col > 1e-4)
            jt["node_weights"] = {"count": len(k), "values": [[int(q), round(float(col[q]), 6)] for q in k]}
    return added


def _own_files(g: tailor.Garment) -> list:
    """The other files of this item: its morphs and what drives them."""
    top, out = os.path.dirname(g.dsf_path), []
    for d, subs, files in os.walk(top):
        subs[:] = [s for s in subs if s.lower() not in ("uv sets", "uv set")]
        if d == top:
            subs[:] = [s for s in subs if s.lower() in ("morphs", "projection", "tools", "modifiers")]
            continue
        out += [os.path.join(d, f) for f in files if f.lower().endswith(".dsf")]
        if len(out) > MOST_MORPHS:
            break
    return sorted(out)[:MOST_MORPHS]


def _material(name: str, m: dict, geometry: str, uv: str) -> dict:
    def ch(i, v, kind="float"):
        return {"channel": {"id": i, "type": kind, "name": i, "label": i, "value": v, "current_value": v}}
    return {"id": name + "-1", "url": "#" + quote(name), "geometry": geometry, "groups": [name], "uv_set": uv,
            "diffuse": {"channel": {"id": "diffuse", "type": "color", "name": "Diffuse Color", "label": "Base Color",
                                    "value": list(m["color"]), "current_value": list(m["color"])}},
            "extra": [{"type": "studio/material/uber_iray"}, {"type": "studio_material_channels", "channels": [
                ch("Metallic Weight", m["metal"]), ch("Glossy Layered Weight", 1.0), ch("Glossy Roughness", m["rough"])]}]}


def save(g: tailor.Garment, shape: tailor.Shape, name: str, built: tailor.Built | None = None, look: dict | None = None,
         progress=lambda text: None) -> str:
    """Gives the new item's file. ``look``: {surface: picture or colour} for its own picture."""
    name = safe_name(name)
    root, path, folder = places(g.item_path, name)
    if os.path.exists(path) or os.path.exists(folder):
        raise CantDo('There is an item called "%s" already.' % name)
    b = built or tailor.build(g, shape)
    if not shape.changed() and not (b.guarded and g.figure is not None):
        raise CantDo("Nothing is changed yet.")
    new, dirs = [], []

    def write(p, data):
        todo, d = [], os.path.dirname(p)
        while not os.path.isdir(d):
            todo.append(d)
            d = os.path.dirname(d)
        for d in reversed(todo):
            os.mkdir(d)
            dirs.append(d)
        with open(p, "xb") as fh:                       # never over a file that is there
            new.append(p)
            fh.write(data)

    def write_json(p, doc):
        write(p, gzip.compress(json.dumps(doc, ensure_ascii=False).encode("utf-8"), 6))
    try:
        _save(g, b, shape, name, root, path, folder, look or {}, progress, write, write_json)
        return path
    except BaseException as e:
        for p in reversed(new):
            if os.path.isfile(p):
                os.remove(p)
        for d in reversed(dirs):
            try:
                os.rmdir(d)
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise CantDo("Windows does not let AssetLoom write in\n%s" % os.path.dirname(path)) from e
        if isinstance(e, OSError):
            raise CantDo("Could not write the new item: %s" % (e.strerror or e)) from e
        raise


def _info(kind: str, url: str) -> dict:
    return {"id": url, "type": kind, "contributor": {"author": "AssetLoom", "email": "", "website": ""}, "revision": "1.0",
            "modified": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _save(g, b, shape, name, root, path, folder, look, progress, write, write_json) -> None:
    c = b.cloth
    maps = _Maps(c, len(g.cloth.pos))
    dsf = os.path.join(folder, name + ".dsf")
    uv_file = os.path.join(folder, "UV Sets", "AssetLoom", "Base", "default.dsf")
    dsf_url, uv_url = _url(root, dsf), _url(root, uv_file) + "#default"
    top = os.path.dirname(g.dsf_path)
    others, names = [], {_plain(g.dsf_url): dsf_url}
    base = _plain(os.path.dirname(unquote(g.dsf_url)))
    for p in _own_files(g):
        if b.longer and BY_ITSELF.match(os.path.basename(p)):
            continue
        rel = os.path.relpath(p, top)
        to = os.path.join(folder, rel)
        others.append((p, to))
        names[base + "/" + rel.replace("\\", "/").lower()] = _url(root, to)
    # the mesh, its bones and weights
    progress("Shape and bones")
    doc = {k: copy.deepcopy(v) for k, v in g.dsf.items() if k not in ("geometry_library", "uv_set_library")}
    added = _weights(g, b, doc, maps)
    for m in doc.get("modifier_library") or []:
        _carry({k: v for k, v in m.items() if k != "skin"}, maps)
        (m.get("morph") or {}).pop("hd_url", None)
    doc = _rename(doc, names)
    doc["asset_info"] = _info("figure", dsf_url)
    doc["geometry_library"] = [_geometry(g, b, maps, uv_url)]
    for n in doc.get("node_library") or []:
        if n.get("type") == "figure":
            n["label"] = name
    version = g.dsf.get("file_version") or "0.6.0.0"
    write_json(dsf, doc)
    write_json(uv_file, {"file_version": version, "asset_info": _info("uv_set", uv_url.split("#")[0]),
                         "uv_set_library": [_uv_set(b, "default")]})
    # its morphs
    for i, (p, to) in enumerate(others):
        if i % 20 == 0:
            progress("Morph %d of %d" % (i + 1, len(others)))
        d = dazfile.load_json(p)
        if not isinstance(d, dict):
            continue
        _carry(d.get("modifier_library") or [], maps)
        for m in d.get("modifier_library") or []:
            mo = m.get("morph") or {}
            mo.pop("hd_url", None)
        d = _rename(d, names)
        if isinstance(d.get("asset_info"), dict):
            d["asset_info"]["id"] = _url(root, to)
        write_json(to, d)
    # the item that is loaded
    progress("Item and picture")
    item = _item(g, b, name, names, dsf_url, uv_url, added)
    item["asset_info"] = _info(str((g.doc.get("asset_info") or {}).get("type") or "wearable"), _url(root, path))
    maps_of_item = item.get("scene") or {}
    _carry(maps_of_item.get("modifiers") or [], maps)
    write_json(path, item)
    pic = picture(b, look, 256)
    for p, im in ((path + ".png", pic.resize((91, 91), Image.LANCZOS)), (path[:-4] + ".tip.png", pic)):
        from io import BytesIO
        buf = BytesIO()
        im.save(buf, "PNG")
        write(p, buf.getvalue())
    write(os.path.join(folder, RECIPE), json.dumps({
        "version": 1, "name": name, "item": os.path.relpath(g.item_path, root).replace("\\", "/"), "piece": g.number,
        "shape": shape.to_dict()}, indent=1).encode("utf-8"))


def _item(g, b, name, names, dsf_url, uv_url, added) -> dict:
    doc = _rename(copy.deepcopy(g.doc), names)
    scene = doc["scene"]
    gid = g.piece.geometry_id
    old_uv = _plain(g.piece.uv or g.geo.get("default_uv_set") or "")
    node = next(n for n in scene["nodes"] if any(design._id(x.get("id")) == gid for x in n.get("geometries") or []))
    if len(g.pieces) == 1:
        node["label"] = name
    elif str(node.get("label") or "") and not str(node["label"]).endswith("(new shape)"):
        node["label"] = "%s (new shape)" % node["label"]
    ref = "#" + quote(gid)
    for m in scene.get("materials") or []:
        if design._id(m.get("geometry")) == gid:
            ref = m["geometry"]
            m["uv_set"] = uv_url
    for u in scene.get("uvs") or []:
        if design._id(u.get("parent")) == gid or (old_uv and _plain(str(u.get("url") or "")) == old_uv and len(g.pieces) == 1):
            u["url"] = uv_url
    if b.guarded:
        _stay_out(doc, node, "%s#%s" % (dsf_url, quote(design._id(node.get("url")))))
    for s, m in b.materials.items():
        scene.setdefault("materials", []).append(_material(s, m, ref, uv_url))
        doc.setdefault("material_library", []).append({"id": s})
    if added:                                       # bones that this item did not have
        inst = {}
        for n in scene["nodes"]:
            if _plain(str(n.get("url") or "").split("#")[0]) == _plain(dsf_url):
                inst[design._id(n.get("url"))] = n
        kids = [n for n in inst.values() if n is not node]
        if kids:                                    # the file names its bones, so the new ones too
            for x in added:
                up = inst.get(g.bones[x][2], node)
                n = {"id": x + "-new", "url": "%s#%s" % (dsf_url, quote(x)), "name": x,
                     "label": str(g.bones[x][3].get("label") or x), "parent": "#" + quote(str(up["id"]))}
                scene["nodes"].append(n)
                inst[x] = n
    return doc


def _stay_out(doc: dict, node: dict, own_url: str) -> None:
    """DAZ Studio keeps the cloth out of the body in every pose and shape: its own "Smoothing" with the figure to collide
    with. Most makers' clothes have it already, but give up after 2 or 3 rounds."""
    scene, me = doc["scene"], str(node.get("id"))
    lib = {str(m.get("id")): m for m in doc.get("modifier_library") or ()}

    def smooths(m):
        return any(e.get("type") == "studio/modifier/smoothing" for e in m.get("extra") or () if isinstance(e, dict))

    def settings(m):
        return {str(c["channel"].get("id")): c["channel"] for e in m.get("extra") or () if isinstance(e, dict)
                for c in e.get("channels") or () if isinstance(c.get("channel"), dict)}
    for m in scene.get("modifiers") or ():
        if design._id(m.get("parent")) == me and smooths(m):
            of = lib.get(design._id(m.get("url")), {})
            here, there = settings(m), settings(of)
            for k, least in (("Collision Iterations", ROUNDS), ("Smoothing Iterations", 2)):
                c = here.get(k) or there.get(k)
                v = (c or {}).get("current_value", (c or {}).get("value"))
                if c is not None and (not isinstance(v, (int, float)) or v < least):
                    c["current_value"] = least
            c = here.get("Enable Smoothing") or there.get("Enable Smoothing")
            if c is not None:
                c["current_value"] = True
            return
    mid = "AssetLoomSmooth"
    while mid in lib:
        mid += "-1"
    group = "/General/Mesh Smoothing"

    def ch(i, kind, v, where=group, **more):
        c = {"id": i, "type": kind, "label": i, **more}
        if v is not None:
            c.update(value=v, current_value=v)
        return {"channel": c, "group": where}
    doc.setdefault("modifier_library", []).append({"id": mid, "name": "DzMeshSmoothModifier", "parent": own_url, "extra": [
        {"type": "studio/modifier/smoothing"}, {"type": "studio_modifier_channels", "channels": [
            ch("Enable Smoothing", "bool", True),
            ch("Smoothing Type", "enum", 0, enum_values=["Base Shape Matching", "Generic"]),
            ch("Smoothing Iterations", "int", 2, min=0, max=200, clamped=True, step_size=1),
            ch("Collision Item", "node", None, group + "/Collision"),
            ch("Collision Iterations", "int", ROUNDS, group + "/Collision", min=0, max=100, clamped=True, step_size=1)]}]})
    scene.setdefault("modifiers", []).append({"id": mid + "-1", "url": "#" + mid, "parent": "#" + quote(me), "extra": [
        {"type": "studio/modifier/smoothing"}, {"type": "studio_modifier_channels", "channels": [
            {"channel": {"id": "Collision Item", "type": "node", "node": "name://@selection:"}}]}]})


def colors(b: tailor.Built) -> dict:
    return {s: tuple(int(v * 255) for v in m["color"]) for s, m in b.materials.items()}


def picture(b: tailor.Built, look: dict, size: int, back=False):
    return meshview.picture(b.mesh(), {**look, **colors(b)}, size, back)


# ------------------------------------------------------------------ going on with a saved one
def recipe_of(path: str) -> str:
    """The recipe of an item made here, "" for others."""
    if os.path.basename(os.path.dirname(path)) != FOLDER or not path.lower().endswith(".duf"):
        return ""
    from . import classify
    root = classify.daz_library_root(path)
    doc = dazfile.load_json(path) if root else None
    for n in ((doc or {}).get("scene") or {}).get("nodes") or []:
        u = unquote(str(n.get("url") or "")).split("#")[0]
        if u.lower().startswith("/" + DATA.lower() + "/"):
            p = os.path.join(os.path.dirname(meshview.find(u, [root]) or ""), RECIPE)
            if os.path.isfile(p):
                return p
    return ""


def original(path: str) -> tuple[str, tailor.Shape, str] | None:
    """(the maker's item, what was changed, the name) of an item made here, None when that is not known any more"""
    r = recipe_of(path)
    if not r:
        return None
    from . import classify
    try:
        with open(r, encoding="utf-8") as fh:
            d = json.load(fh)
        item = os.path.join(classify.daz_library_root(path), *d["item"].split("/"))
        shape = tailor.Shape.of(d["shape"])
        shape.piece = int(d.get("piece") or 0)
        return (item, shape, str(d.get("name") or "")) if os.path.isfile(item) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
