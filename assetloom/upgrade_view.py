"""Pictures of an item on its Genesis figure, to compare it before and after an upgrade."""
from __future__ import annotations

import os
import re
from urllib.parse import quote, unquote

import numpy as np
from PIL import Image

from . import dazfile, design, meshview, upgrade, upgrade_eyes, upgrade_pose, upgrade_save, upgrade_shape, upgrade_skin
from .design import CantDo

CLAY, EYE, IRIS, PUPIL = (172, 160, 150), (225, 225, 222), (110, 84, 62), (24, 22, 22)
GAP = 6


def _mesh(parts) -> meshview.Mesh:
    """One mesh of several: [(points, triangles, texture places, surfaces, names)]"""
    n, s, pos, tri, uv, surf, names = 0, 0, [], [], [], [], []
    for p, t, u, q, m in parts:
        pos.append(p)
        tri.append(t + n)
        uv.append(u)
        surf.append(q + s)
        names += m
        n, s = n + len(p), s + len(m)
    return meshview.Mesh(np.concatenate(pos), np.concatenate(tri), np.concatenate(uv), np.concatenate(surf), names)


def _body(b: upgrade.Body, pos, keep=None, uv_url=""):
    m = upgrade_skin._flat(b, uv_url)
    on = np.ones(len(m.tri), bool)
    lash = [i for i, n in enumerate(m.surfaces) if upgrade_shape._LASH.search(n) or n in ("Tear", "EyeReflection", "EyeMoisture", "Cornea",
                                                                                          "7_Tear", "5_Cornea")]
    on &= ~np.isin(m.surf, lash)
    if keep is not None:
        on &= keep[m.tri].all(1)
    return pos, m.tri[on], m.uv[on], m.surf[on], ["body " + n for n in m.surfaces]


def _clay(b) -> dict:
    names = (b.geo.get("polygon_material_groups") or {}).get("values") or []
    return {"body " + n: IRIS if re.search("iris", n, re.I) else PUPIL if re.search("pupil", n, re.I) else EYE if upgrade_shape._EYES.search(n) else CLAY for n in names}


def _color(ch: dict, pics) -> Image.Image | tuple:
    v = ch.get("current_value", ch.get("value"))
    tint = tuple(int(max(0, min(1, float(x))) * 255) for x in v[:3]) if isinstance(v, list) and len(v) > 2 else (190, 190, 190)
    w = pics.of(ch)
    if w:
        try:
            im = pics.open(w)
            if im is not None:
                im.thumbnail((1024, 1024))
                return im.convert("RGB")
        except (OSError, ValueError):
            pass
    return tint


def _pair(images) -> Image.Image:
    h = max(i.height for i in images)
    out = Image.new("RGB", (sum(i.width for i in images) + GAP * (len(images) - 1), h), (30, 31, 34))
    x = 0
    for i in images:
        out.paste(i, (x, 0))
        x += i.width + GAP
    return out


def _worn(doc, b, roots, size):
    parts, look, lo, hi = [], {}, [], []
    mats = (doc.get("scene") or {}).get("materials") or []
    pics = upgrade_skin.Pictures(doc, roots)
    lib = {str(m.get("id")): m for m in doc.get("material_library") or []}
    for k, p in enumerate(upgrade_save.pieces(doc, roots)):
        gs = p.node["geometries"][0]
        mine = [m for m in mats if design._id(m.get("geometry")) == str(gs.get("id"))]
        uv = next((str(m["uv_set"]) for m in mine if m.get("uv_set")), "")
        url = "#" + quote(str(p.geo.get("id")))
        m = meshview.read(p.dsf, url, uv, roots) or meshview.read(p.dsf, url, "", roots)
        if m is None or not len(m.tri):
            continue
        pos = m.pos if p.worn else upgrade_save.standing(p, m.pos)
        parts.append((pos, m.tri, m.uv, m.surf, ["%d %s" % (k, n) for n in m.surfaces]))
        used = pos[np.unique(m.tri)]
        lo.append(used.min(0))
        hi.append(used.max(0))
        for x in mine:
            ch = (x.get("diffuse") or {}).get("channel") or (lib.get(unquote(str(x.get("url") or ""))[1:], {}).get("diffuse") or {}).get("channel")
            for g in x.get("groups") or []:
                look["%d %s" % (k, g)] = _color(ch, pics) if ch else (190, 190, 190)
    if not parts:
        return None
    lo, hi = np.min(lo, 0), np.max(hi, 0)
    more = max(6.0, (hi - lo).max() * .12)
    keep = ((b.pos > lo - more) & (b.pos < hi + more)).all(1)
    if keep.any():
        parts.append(_body(b, b.pos, keep))
    mesh = _mesh(parts)
    look.update(_clay(b))
    return _pair([meshview.picture(mesh, look, size), meshview.picture(mesh, look, size, back=True)])


def _eyes(b, look, roots, doc, colors):
    """The eyes of Genesis 9, which are a figure of their own, as a part of the picture. Their
    picture goes into ``colors``."""
    if b.name != upgrade.HUB:
        return None
    try:
        t = upgrade_shape.Things(upgrade_shape.EYES, roots)
    except CantDo:
        return None
    p, made = t.pos.copy(), False
    for (path, _n), v in (look.values if look else {}).items():
        q = path.replace("\\", "/").rsplit("/Morphs/AssetLoom/", 1)
        f = meshview.find("%s/Morphs/AssetLoom/%s" % (os.path.dirname(t.url), quote(q[1])), roots) if len(q) == 2 else ""
        if f:
            made = True
            d = np.array(dazfile.load_json(f)["modifier_library"][0]["morph"]["deltas"]["values"], float).reshape(-1, 4)
            p[d[:, 0].astype(int)] += d[:, 1:] * v
    if look and not made:
        look.posed()
        for s, j in ((1, "l_eye"), (-1, "r_eye")):
            k = t.pos[:, 0] * s > 0
            m = look.stands[j]
            p[k] = (p[k] + look.bones.get((j, "center_point"), 0)) @ m[:3, :3].T + m[:3, 3]
    try:
        pics, _tint, uv = upgrade_eyes.look(doc, t, roots)
    except (OSError, ValueError):
        pics = {}
    if pics:
        m = upgrade_eyes.Eyes(t, uv)
        im = next(iter(pics.values())).convert("RGB")
        im.thumbnail((1024, 1024))
        colors["eyes"] = im
        return p, m.mesh.tri[m.tri], m.mesh.uv[m.tri], np.zeros(len(m.tri), int), ["eyes"]
    names = (t.geo.get("polygon_material_groups") or {}).get("values") or []
    tri = np.array([(q[2], q[k], q[k + 1]) for q in t.polys if "oist" not in names[q[1]] for k in range(3, len(q) - 1)])
    mid, surf = t.pos[tri].mean(1), np.zeros(len(tri), int)
    for s, (m, _r) in upgrade_shape.eyeballs(t).items():        # how far from the middle of the front
        d = mid - m
        off = np.degrees(np.arccos(np.clip(d[:, 2] / np.maximum(np.linalg.norm(d, axis=1), 1e-9), -1, 1)))
        on = mid[:, 0] * s > 0
        surf[on & (off < 28)] = 1
    return p, tri, np.zeros((len(tri), 3, 2)), surf, ["eyes", "iris"]


def _head(b, pos, look, uv_url, size, eyes=None):
    """The face, straight and from the side"""
    top = pos[:, 1].max()
    chin = upgrade.vec(b.nodes[b.bone("head")], "center_point")[1] - upgrade.vec(b.nodes[b.bone("hip")], "center_point")[1]
    keep = (pos[:, 1] > top - 31) & (np.abs(pos[:, 0]) < 11 + 0 * chin)
    m = _mesh([_body(b, pos, keep, uv_url)] + ([eyes] if eyes else []))
    look = {"eyes": EYE, "iris": IRIS, **look}
    return [meshview.picture(m, look, size, turn=.05), meshview.picture(m, look, size, turn=.7)]


def _skin(doc, b, roots, geometry=""):
    """({surface: its picture}, the texture layout)"""
    pics, look, uv = upgrade_skin.Pictures(doc, roots), _clay(b), ""
    names = set((b.geo.get("polygon_material_groups") or {}).get("values") or [])
    done: dict = {}
    for m in (doc.get("scene") or {}).get("materials") or []:
        ch = (m.get("diffuse") or {}).get("channel")
        for g in m.get("groups") or []:
            if ch and g in names and not upgrade_shape._INNER.search(g) and (g in ("Face", "Head", "Lips", "Ears", "Torso", "Body", "Neck", "Nostrils", "EyeSocket")
                                                                             or upgrade_shape._EYES.search(g) or "Skin" in g or "Lip" in g):
                w = pics.of(ch)
                if w not in done or w is None:
                    done[w] = _color(ch, pics)
                look["body " + g] = done[w]
                uv = uv or str(m.get("uv_set") or "")
    return look, uv


def picture(item: str, figure: str, kind: str, roots, size: int = 420) -> Image.Image | None:
    """The item on the figure from two sides; None when there is nothing to see."""
    doc = dazfile.load_json(item) or {}
    b = upgrade.body(figure, roots)
    if kind == "wear":
        return _worn(doc, b, roots, size)
    if kind == "pose":
        frames, _d, _o = upgrade_pose.read(doc, b)
        given, moved = frames[min(frames)]
        rig = upgrade_pose.Rig(b)
        st = rig.stand({i: rig.local(i, rig.clamp(i, r)) for i, r in given.items()}, moved)
        m = _mesh([_body(b, upgrade_pose.skinned(b, st))])
        return _pair([meshview.picture(m, _clay(b), size), meshview.picture(m, _clay(b), size, turn=1.5)])
    pos, shape = b.pos, None
    if kind != "skin":
        shape = upgrade_shape.Look(b, upgrade_shape.scene_dials(doc), roots)
        pos = shape.posed()
    colors: dict = {}
    eyes = _eyes(b, shape, roots, doc, colors)
    if kind == "expression":
        return _pair(_head(b, pos, {**_clay(b), **colors}, "", size, eyes))
    if kind == "shape":
        m = _mesh([_body(b, pos)])
        return _pair([meshview.picture(m, _clay(b), size), meshview.picture(m, _clay(b), size, turn=1.5)])
    look, uv = _skin(doc, b, roots)
    faces = _head(b, pos, {**look, **colors}, uv, size, eyes)
    if kind == "skin":
        return _pair(faces)
    return _pair([meshview.picture(_mesh([_body(b, pos)]), _clay(b), size), faces[1]])


def save(item, figure, kind, roots, path) -> str:
    try:
        im = picture(item, figure, kind, roots)
    except (CantDo, OSError, ValueError, KeyError, IndexError):
        return ""                       # an item without a picture can still be upgraded
    if im is None:
        return ""
    im.save(path)
    return path


