"""Takes a skin or a make-up of one Genesis figure to another one.

The figures have their pictures laid out in other ways. So new pictures are made: for every spot of the picture of the other
figure, the same spot of the body is found on the maker's figure (over the body of Genesis 9, see upgrade.py), and the
maker's picture is read there. The maker's settings of the skin stay as they are."""
from __future__ import annotations

import copy
import os
import re
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.parse import quote, unquote

import numpy as np
from PIL import Image

from . import meshview, upgrade, upgrade_shape
from .design import CantDo

GRID = 512                      # spots looked up along each side; what lies between follows from the triangles
LARGEST = 4096
FOLDER = "Runtime/Textures/AssetLoom Upgrades"
_PICTURE = re.compile(r"\.(jpe?g|png|tiff?|bmp|webp)$", re.I)
_HEAD = re.compile(r"^(face|head|\d_SkinFace|\d_SkinHead)$", re.I)
_NORMAL = re.compile(r"normal", re.I)
Image.MAX_IMAGE_PIXELS = None


def same_layout(a: str, b: str) -> bool:
    """Genesis 3, 8 and 8.1 of one sex use the same pictures."""
    def key(n):
        return upgrade.generation(n) in "38" and upgrade.generation(n) and n.rsplit(" ", 1)[-1]
    return bool(key(a)) and key(a) == key(b)


# ------------------------------------------------------------------ the settings of a surface
def channels(m: dict):
    """(name, channel) of all settings of a surface"""
    for k, v in m.items():
        if isinstance(v, dict) and isinstance(v.get("channel"), dict):
            yield k, v["channel"]
    for e in m.get("extra") or ():
        if isinstance(e, dict) and e.get("type") == "studio_material_channels":
            for c in e.get("channels") or ():
                if isinstance(c.get("channel"), dict):
                    yield str(c["channel"].get("id")), c["channel"]


_KEY = re.compile(r"#materials/([^:]+):\?(?:extra/studio_material_channels/channels/)?(.+)/(value|image|image_file)$")


def key_of(a) -> tuple[str, str, str] | None:
    """(surface, setting, what of it) of an entry of the "animations", where presets keep settings, too"""
    m = _KEY.search(str(a.get("url") or "")) if isinstance(a, dict) else None
    return (unquote(m[1]), unquote(m[2]), m[3]) if m else None


def settled(doc: dict) -> dict:
    """The file with these settings at its materials, where the rest is; the same file when there are none."""
    keys = [(k, a["keys"][0][1]) for a in (doc.get("scene") or {}).get("animations") or () if a.get("keys") and (k := key_of(a))]
    if not keys:
        return doc
    doc = {**doc, "scene": {**doc["scene"], "materials": copy.deepcopy(doc["scene"].get("materials") or [])}}
    at: dict = {}
    for m in doc["scene"]["materials"]:
        have = dict(channels(m))
        for g in m.get("groups") or ():
            at.setdefault(g, []).append((m, have))
    for (g, name, what), v in keys:
        for m, have in at.get(g, ()):
            ch = have.get(name)
            if ch is None:
                if v is None or what == "value":
                    continue
                ch = have[name] = {"id": name}
                if "/" not in name and name[:1].islower():
                    m[name] = {"channel": ch}
                else:
                    x = next((e for e in m.setdefault("extra", []) if e.get("type") == "studio_material_channels"), None)
                    if x is None:
                        x = {"type": "studio_material_channels", "channels": []}
                        m["extra"].append(x)
                    x.setdefault("channels", []).append({"channel": ch})
            if what == "value":
                ch["current_value"] = v
            elif v:
                ch.pop("image", None)
                ch.pop("image_file", None)
                ch[what] = v
            elif ch.get(what):
                ch.pop(what)
    return doc


class Pictures:
    """The pictures that the surfaces of a file use."""

    def __init__(self, doc, roots):
        self.lib = {str(i.get("id")): i for i in doc.get("image_library") or ()}
        self.roots = roots

    def of(self, ch: dict):
        """What a setting shows: the address of a picture, or the layers of one; None without."""
        if ch.get("image_file"):
            return unquote(str(ch["image_file"]))
        ref = str(ch.get("image") or "")
        im = self.lib.get(unquote(ref[1:])) if ref.startswith("#") else None
        if not im:
            return None
        layers = [x for x in im.get("map") or () if (x.get("url") or x.get("color")) and x.get("active", True) is not False]
        if not layers:
            return None
        if not any(x.get("url") for x in layers):
            return None
        plain = len(layers) == 1 and not any(layers[0].get(k) for k in ("rotation", "xoffset", "yoffset", "xmirror", "ymirror", "invert"))
        return unquote(layers[0]["url"]) if plain else ref

    def path(self, what: str):
        return meshview.find(what, self.roots)

    def open(self, what: str) -> Image.Image | None:
        if not what.startswith("#"):
            p = self.path(what)
            if not p:
                return None
            im = Image.open(p)
            if im.mode in ("I;16", "I", "F", "I;16B"):
                im = Image.fromarray((np.asarray(im).astype(np.float32) / 257).clip(0, 255).astype(np.uint8))
            return im if im.mode in ("L", "RGB", "RGBA") else im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "PA") else "RGB")
        return self._layers(self.lib[unquote(what[1:])])

    def _layers(self, im) -> Image.Image | None:
        out, size = None, None
        for x in im["map"]:
            if x.get("active", True) is False:
                continue
            c, a = x.get("color"), None
            if x.get("url"):
                try:
                    a = self.open(unquote(x["url"]))
                except (OSError, ValueError):
                    pass
                if c and not any(c[:3]):        # black is what DAZ Studio writes for "no tint"
                    c = None
            elif isinstance(c, list) and len(c) > 2 and im.get("map_size"):     # a layer of one color, often the lowest one
                a = Image.new("RGB", tuple(min(int(v), LARGEST) for v in im["map_size"]), tuple(int(v * 255 + .5) for v in c[:3]))
                c = None
            if a is None:
                continue
            a = a.convert("RGBA")
            size = size or (tuple(int(v) for v in im["map_size"]) if im.get("map_size") else a.size)
            size = tuple(min(v, LARGEST) for v in size)
            if x.get("invert"):
                r = np.asarray(a).copy()
                r[..., :3] = 255 - r[..., :3]
                a = Image.fromarray(r)
            for k, how in (("xmirror", Image.Transpose.FLIP_LEFT_RIGHT), ("ymirror", Image.Transpose.FLIP_TOP_BOTTOM)):
                if x.get(k):
                    a = a.transpose(how)
            if x.get("rotation"):
                a = a.rotate(-float(x["rotation"]), expand=True)
            full = tuple(im["map_size"]) if im.get("map_size") else size
            sx, sy = size[0] / full[0], size[1] / full[1]
            w, h = (size if not (x.get("xoffset") or x.get("yoffset") or x.get("xscale", 1) != 1 or x.get("yscale", 1) != 1) else
                    (max(1, round(a.width * float(x.get("xscale", 1)) * sx)), max(1, round(a.height * float(x.get("yscale", 1)) * sy))))
            if a.size != (w, h):
                a = a.resize((w, h), Image.Resampling.LANCZOS)
            t = float(x.get("transparency", 1) if x.get("transparency") is not None else 1)
            r = np.asarray(a).astype(np.float32) / 255
            if isinstance(c, list) and len(c) > 2 and tuple(c[:3]) != (1, 1, 1):
                r = r * [*c[:3], 1]
            r[..., 3] *= t
            top = np.zeros((size[1], size[0], 4), np.float32)
            ox, oy = round(float(x.get("xoffset") or 0) * sx), round(float(x.get("yoffset") or 0) * sy)
            y0, x0, y1, x1 = max(oy, 0), max(ox, 0), min(oy + h, size[1]), min(ox + w, size[0])
            if y1 > y0 and x1 > x0:
                top[y0:y1, x0:x1] = r[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
            if out is None:
                out = top
                continue
            al, op = top[..., 3:], str(x.get("operation") or "blend_source_over")
            mix = out[..., :3] * top[..., :3] if "mult" in op else np.minimum(out[..., :3] + top[..., :3], 1) if "add" in op else top[..., :3]
            rest = out[..., 3:]
            alpha = al + rest * (1 - al)
            out = np.concatenate([(mix * al + out[..., :3] * rest * (1 - al)) / np.maximum(alpha, 1e-6), alpha], 2)
        if out is None:
            return None
        r = (out * 255 + .5).astype(np.uint8)
        return Image.fromarray(r if (r[..., 3] < 255).any() else r[..., :3])


# ------------------------------------------------------------------ where each spot is
def _flat(b: upgrade.Body, uv_url: str):
    """The mesh with the texture places of each triangle"""
    url = "%s#%s" % (quote(b.url), quote(str(b.geo.get("id"))))
    cache = b.__dict__.setdefault("_flats", {})
    if uv_url not in cache:
        m = meshview.read({}, url, uv_url, b.roots) if uv_url else None
        cache[uv_url] = m or meshview.read({}, url, "", b.roots)
        if cache[uv_url] is None:
            raise CantDo("The texture layout of %s was not found in your library." % b.name)
    return cache[uv_url]


class Sheet:
    """One new picture: some surfaces of the figure, and where their spots are on the maker's."""

    def __init__(self, names, x, y, uv, turn, surf):
        self.names = names
        self.x, self.y, self.uv, self.turn, self.surf = x, y, uv, turn, surf      # of each spot


def _skin(mesh, inside=False):
    bad = [i for i, n in enumerate(mesh.surfaces) if upgrade_shape._EYES.search(n) or upgrade_shape._INNER.search(n) or upgrade_shape._LASH.search(n)
           or not inside and n == "EyeSocket"]
    return np.flatnonzero(~np.isin(mesh.surf, bad))


def sheet(mb, t, q3, ma, ta, pos, find=None, near=3) -> Sheet:
    """The picture for the triangles ``t`` of the mesh ``mb``, whose corners lie at ``q3`` on the maker's figure: the triangles
    ``ta`` of the mesh ``ma`` with the points ``pos``"""
    find = find or upgrade_shape.Closest(pos, ma.tri[ta])
    e1, e2 = (pos[ma.tri[ta][:, k]] - pos[ma.tri[ta][:, 0]] for k in (1, 2))
    u1, u2 = (ma.uv[ta][:, k] - ma.uv[ta][:, 0] for k in (1, 2))
    have = np.full((GRID, GRID), 9.0)
    tri_at, w_at = np.zeros((GRID, GRID), int), np.zeros((GRID, GRID, 3))
    for i, x, y, w in meshview.raster(meshview.to_pixels(mb.uv[t], GRID, GRID), 0, 0, GRID, GRID, 1.6):
        miss = np.maximum(-w.min(1), 0)         # inside a triangle wins over beside one
        o = np.argsort(-miss, kind="stable")
        i, x, y, w, miss = i[o], x[o], y[o], w[o], miss[o]
        k = miss < have[y, x]
        i, x, y, w, miss = i[k], x[k], y[k], w[k], miss[k]
        have[y, x], tri_at[y, x], w_at[y, x] = miss, i, w
    y, x = np.nonzero(have < 9)
    i, w = tri_at[y, x], w_at[y, x]
    w = np.clip(w, 0, None)
    w /= w.sum(1, keepdims=True)
    q = (q3[i] * w[..., None]).sum(1)
    _ids, wa, _far, s = find(q, near)
    uv = (ma.uv[ta][s] * wa[..., None]).sum(1)
    # how the place in the maker's picture changes from one spot to the next
    du = np.stack([mb.uv[t][:, k] - mb.uv[t][:, 0] for k in (1, 2)], 2)
    det = du[:, 0, 0] * du[:, 1, 1] - du[:, 0, 1] * du[:, 1, 0]
    inv = np.stack([np.stack([du[:, 1, 1], -du[:, 0, 1]], 1), np.stack([-du[:, 1, 0], du[:, 0, 0]], 1)], 1) / np.where(np.abs(det) < 1e-12, 1e-12, det)[:, None, None]
    d3 = np.stack([q3[:, 1] - q3[:, 0], q3[:, 2] - q3[:, 0]], 2) @ inv       # 3D for each step in the picture
    g11, g12, g22 = (e1 * e1).sum(1), (e1 * e2).sum(1), (e2 * e2).sum(1)
    dg = np.maximum(g11 * g22 - g12 ** 2, 1e-12)
    dd = d3[i]
    p1, p2 = np.einsum("nk,nkj->nj", e1[s], dd), np.einsum("nk,nkj->nj", e2[s], dd)
    al, be = (g22[s, None] * p1 - g12[s, None] * p2) / dg[s, None], (g11[s, None] * p2 - g12[s, None] * p1) / dg[s, None]
    j = u1[s][:, :, None] * al[:, None, :] + u2[s][:, :, None] * be[:, None, :]
    size = np.linalg.norm(j, axis=(1, 2))
    j *= np.minimum(1, 6 / np.maximum(size, 1e-9))[:, None, None]           # a sliver of a triangle says nothing
    out = Sheet([mb.surfaces[k] for k in sorted(set(mb.surf[t].tolist()))], x, y, uv, j, ma.surf[ta][s])
    out.source_names, out.tri, out.there = ma.surfaces, i, s
    return out


def sheets(go: upgrade.Way, uv_a: str, progress=lambda text: None) -> list[Sheet]:
    a, b = go.a, go.b
    ma, mb = _flat(a, uv_a), _flat(b, "")
    ta, tb = _skin(ma), _skin(mb, True)
    # surfaces that don't lie on each other in the layout share a picture, as the makers do it
    groups: list = []
    for s in sorted(set(mb.surf[tb].tolist()), key=lambda s: -(mb.surf[tb] == s).sum()):
        t = tb[mb.surf[tb] == s]
        on = np.zeros((128, 128), bool)
        for _t, x, y, _w in meshview.raster(meshview.to_pixels(mb.uv[t], 128, 128), 0, 0, 128, 128):
            on[y, x] = True
        for g in groups:
            if (g[1] & on).sum() <= .06 * max(on.sum(), 1) + 3 and (_tile(b, mb, t) == g[2]):
                g[0].append(t)
                g[1] |= on
                break
        else:
            groups.append([[t], on.copy(), _tile(b, mb, t)])
    c = upgrade_shape.carry(go)
    find = upgrade_shape.Closest(a.posed, ma.tri[ta])
    out = []
    for n, (parts, _on, _k) in enumerate(groups):
        progress("Finding the same places on both figures (%d of %d)" % (n + 1, len(groups)))
        t = np.concatenate(parts)
        out.append(sheet(mb, t, c.place[mb.tri[t]], ma, ta, a.posed, find))
        i, s = out[-1].tri, out[-1].there
        out[-1].main = {mb.surfaces[int(mb.surf[p[0]])]: np.bincount(ma.surf[ta][s][np.isin(t[i], p)], minlength=len(ma.surfaces)) for p in parts}
        out[-1].main = {k: [ma.surfaces[z] for z in np.argsort(-v) if v[z]] for k, v in out[-1].main.items()}
    return out


def _tile(b, mesh, t):
    """The square of the layout the maker of the figure put it in (the mesh holds all in the first one)."""
    if not hasattr(b, "_squares"):
        from . import dazfile
        url = str(b.geo.get("default_uv_set") or "")
        p = meshview.find(url, b.roots)
        us = meshview._pick((dazfile.load_json(p) or {}).get("uv_set_library"), url.partition("#")[2]) if p else None
        uv = np.array(((us or {}).get("uvs") or {}).get("values") or [[0, 0]], float)
        b._squares = np.floor(uv)
    v = mesh.tri[t].reshape(-1)
    v = v[v < len(b._squares)]
    return tuple(np.median(b._squares[v], 0).astype(int)) if len(v) else (0, 0)


def bake(sheet: Sheet, pics: dict, normal=False) -> Image.Image | None:
    """The new picture. ``pics``: {surface of the maker's figure: its picture}"""
    known = [n for n in sheet.source_names if pics.get(n) is not None]
    if not known:
        return None
    size = min(LARGEST, max(max(pics[n].size) for n in known))
    size = max(GRID, 2 ** int(np.ceil(np.log2(size))))
    many = max((4 if pics[n].mode == "RGBA" else 3 if pics[n].mode == "RGB" else 1) for n in known)
    if normal:
        many = 3
    f = size // GRID
    out = np.zeros((size, size, many), np.uint8)
    done = np.zeros((GRID, GRID), bool)
    gy, gx = np.mgrid[0:f, 0:f]
    dx, dy = ((gx.ravel() + .5) / f - .5) / GRID, -((gy.ravel() + .5) / f - .5) / GRID
    by: dict = {}
    for n in known:
        by.setdefault(id(pics[n]), (pics[n], []))[1].append(n)
    for im, names in by.values():
        ids = [sheet.source_names.index(n) for n in names]
        on = np.flatnonzero(np.isin(sheet.surf, ids))
        if not len(on):
            continue
        im = im.convert({1: "L", 3: "RGB", 4: "RGBA"}[many])
        a = np.asarray(im).reshape(im.height, im.width, many)
        h, w = a.shape[:2]
        step = max(1, 1_000_000 // f ** 2)
        for s in range(0, len(on), step):
            k = on[s:s + step]
            j = sheet.turn[k].astype(np.float32)
            u = (sheet.uv[k, 0, None] + j[:, 0, 0, None] * dx + j[:, 0, 1, None] * dy) % 1 * w - .5
            v = (1 - (sheet.uv[k, 1, None] + j[:, 1, 0, None] * dx + j[:, 1, 1, None] * dy)) % 1 * h - .5
            u, v = u.clip(0, w - 1.001).astype(np.float32), v.clip(0, h - 1.001).astype(np.float32)
            x0, y0 = u.astype(np.int32), v.astype(np.int32)
            fu, fv = (u - x0)[..., None], (v - y0)[..., None]
            x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
            c = (a[y0, x0] * (1 - fu) + a[y0, x1] * fu) * (1 - fv) + (a[y1, x0] * (1 - fu) + a[y1, x1] * fu) * fv
            if normal:
                c = _turn_normals(c, j)
            yy = (sheet.y[k, None] * f + gy.ravel()).ravel()
            xx = (sheet.x[k, None] * f + gx.ravel()).ravel()
            out[yy, xx] = (c + .5).astype(np.uint8).reshape(-1, many)
            done[sheet.y[k], sheet.x[k]] = True
    if not done.any():
        return None
    _fill(out, done, f, many == 4)
    return Image.fromarray(out[..., 0] if many == 1 else out)


def _turn_normals(c, j):
    """The slopes in a normal map belong to the directions of the picture: they turn with it."""
    u, _s, vt = np.linalg.svd(np.linalg.inv(j + np.eye(2, dtype=np.float32) * 1e-9))
    r = (u @ vt).astype(np.float32)
    n = c / 127.5 - 1
    xy = np.einsum("nij,nkj->nki", r, n[..., :2])
    return np.concatenate([(xy + 1) * 127.5, c[..., 2:]], 2)


def _fill(out, done, f, clear) -> None:
    """The gaps around the skin: the colors beside them, so that no seam shows."""
    if clear:
        return
    n = out.shape[2]
    small = np.zeros((GRID, GRID, n), np.float32)
    small[done] = out.reshape(GRID, f, GRID, f, n)[:, f // 2, :, f // 2][done]
    levels, w = [(small, done.astype(np.float32))], None
    while levels[-1][0].shape[0] > 1:
        s, w = levels[-1]
        m = s.shape[0] // 2
        ww = w.reshape(m, 2, m, 2).sum((1, 3))
        ss = (s * w[..., None]).reshape(m, 2, m, 2, n).sum((1, 3)) / np.maximum(ww, 1e-6)[..., None]
        levels.append((ss, np.minimum(ww, 1)))
    full = levels[-1][0]
    for s, w in reversed(levels[:-1]):
        up = full.repeat(2, 0).repeat(2, 1)
        full = s * w[..., None] + up * (1 - w[..., None])
    y, x = np.nonzero(~done)
    out.reshape(GRID, f, GRID, f, n).transpose(0, 2, 1, 3, 4)
    view = out.reshape(GRID, f, GRID, f, n)
    view[y, :, x] = (full[y, x] + .5).astype(np.uint8)[:, None, None]


# ------------------------------------------------------------------ the surfaces of the other figure
def convert(doc: dict, go: upgrade.Way, writer, root: str, name: str, geometry: str, progress=lambda text: None) -> tuple[list, dict, list]:
    """(the surfaces for the other figure, {library name: entries} that they need, notes). ``geometry``: what they are for
    in the new file (a preset: "name://@selection:")"""
    mats = [m for m in (doc.get("scene") or {}).get("materials") or () if m.get("groups")]
    if not mats:
        raise CantDo("There are no materials in this file.")
    from urllib.parse import quote as q
    names_b = (go.b.geo.get("polygon_material_groups") or {}).get("values") or []
    uv_b = str(go.b.geo.get("default_uv_set") or "")
    keep = {k: copy.deepcopy(doc.get(k) or []) for k in ("material_library", "image_library")}
    notes = []
    if same_layout(go.a.name, go.b.name):
        out, other = [], {"Torso": "Body", "Face": "Head"} if "Body" in names_b else {"Body": "Torso", "Head": "Face"}
        for m in mats:
            gs = [other.get(g, g) if g not in names_b else g for g in m["groups"]]
            gs = [g for g in gs if g in names_b]
            if gs:
                m = copy.deepcopy(m)
                m["groups"], m["geometry"] = gs, geometry
                out.append(m)           # the maker's layout, which the figure must know
                if m.get("uv_set"):
                    m["uv_set"] = uv_b
        if out:
            return out, keep, notes
    by: dict = {}
    for m in mats:
        for g in m["groups"]:
            by.setdefault(g, m)
    names_a = (go.a.geo.get("polygon_material_groups") or {}).get("values") or []
    here = [n for n in names_a if n in by]
    skin = [n for n in here if not (upgrade_shape._EYES.search(n) or upgrade_shape._INNER.search(n) or upgrade_shape._LASH.search(n) or n == "EyeSocket")]
    if not skin:
        raise CantDo("This file only changes the %s. The %s of %s are made in another way, so they can't be taken over." % (
            ", ".join(here[:4]).lower() or "surfaces of something else", "eyes, mouth and lashes", go.b.name))
    pics = Pictures(doc, go.a.roots)
    uv_a = next((str(by[n]["uv_set"]) for n in skin if by[n].get("uv_set")), "")
    todo = sheets(go, uv_a, progress)
    # a picture that surfaces of several sheets of the maker share is a pattern that repeats (pores): it stays
    use: dict = {}
    for n in skin:
        for _k, ch in channels(by[n]):
            w = pics.of(ch)
            if w:
                use.setdefault(w, set()).add(n)
    base = {n: pics.of((by[n].get("diffuse") or {}).get("channel") or {}) or n for n in skin}
    pattern = {w for w, ns in use.items() if len({base[n] for n in ns}) > 1}
    jobs, out = {}, []                  # {(sheet, setting, what the maker's surfaces show there): the new address}
    folder, n = os.path.join(root, *FOLDER.split("/"), name), 1
    while os.path.exists(folder):
        n += 1
        folder = os.path.join(root, *FOLDER.split("/"), "%s %d" % (name, n))
    taken: set = set()
    for si, s in enumerate(todo):
        for g in s.names:
            src = next((n for n in s.main[g] if n in skin and _HEAD.search(g) and _HEAD.search(n)), None) or next((n for n in s.main[g] if n in skin), None)
            if not src:
                continue
            if s.main[g][0] not in skin:
                share = [n for n in s.main[g] if n in skin]
                if s.main[g].index(share[0]) > 1:       # a preset for the face leaves the arms alone
                    continue
            m = copy.deepcopy(by[src])
            m["id"] = "%s-1" % g
            m["groups"], m["geometry"], m["uv_set"] = [g], geometry, uv_b
            for key, ch in channels(m):
                w = pics.of(ch)
                if not w or w in pattern:
                    continue
                # the same setting of the maker's other surfaces that this sheet shows, too
                there = tuple((n, x) for n in skin if any(n in v for v in s.main.values()) for k2, c2 in channels(by[n])
                              if k2 == key and (x := pics.of(c2)) and x not in pattern)
                k = si, bool(_NORMAL.search(key)), tuple(sorted(there))
                if k not in jobs:
                    stem = re.sub(r"[^\w .\-]", "", os.path.splitext(os.path.basename(w.lstrip("#").replace("\\", "/")))[0]).strip() or "skin"
                    label = "%s %s" % (stem, s.names[0])
                    i = 1
                    while label.lower() in taken:
                        i += 1
                        label = "%s %s %d" % (stem, s.names[0], i)
                    taken.add(label.lower())
                    jobs[k] = [label, None]
                ch.pop("image", None)
                ch["image_file"] = k
            out.append(m)
    if not out:
        raise CantDo("%s has no surfaces for what this file changes." % go.b.name)
    cache, lost = {}, []
    order = sorted(jobs)
    # the maker's pictures are large: those of one sheet at a time
    n = 0
    for si in sorted({k[0] for k in order}):
        mine = [k for k in order if k[0] == si]
        want = {w for k in mine for _s, w in k[2]}
        cache = {w: v for w, v in cache.items() if w in want}

        def load(w):
            try:
                im = pics.open(w)
                if im is not None:
                    im.load()
                return w, im
            except (OSError, ValueError):
                return w, None
        with ThreadPoolExecutor(3) as pool:
            cache.update(pool.map(load, [w for w in want if w not in cache]))

            def one(k):
                im = bake(todo[si], {s: cache.get(w) for s, w in k[2]}, k[1])
                if im is None:
                    return k, None, ""
                buf, ext = BytesIO(), "png" if im.mode == "RGBA" else "jpg"
                im.save(buf, "PNG", compress_level=3) if ext == "png" else im.save(buf, "JPEG", quality=94, subsampling=0)
                return k, buf.getvalue(), ext
            for k, data, ext in pool.map(one, mine):
                n += 1
                progress("Making picture %d of %d" % (n, len(jobs)))
                if data:
                    p = os.path.join(folder, "%s.%s" % (jobs[k][0], ext))
                    writer.bytes(p, data)
                    jobs[k][1] = "/" + q(os.path.relpath(p, root).replace("\\", "/"))
        lost += [w for w in want if cache.get(w) is None and w not in lost]
    for m in out:
        for _k, ch in channels(m):
            if isinstance(ch.get("image_file"), tuple):
                url = jobs[ch["image_file"]][1]
                ch.pop("image_file")
                if url:
                    ch["image_file"] = url
    if lost:
        notes.append("%d of the maker's pictures are not in your library and were left out: %s" % (
            len(lost), ", ".join(os.path.basename(w) for w in lost[:3])))
    if any(upgrade_shape._EYES.search(n) for n in here) and generation_apart(go):
        notes.append("Eyes, teeth and lashes keep the look they have on %s." % go.b.name)
    # only what the surfaces still point to
    used = set()
    for m in out:
        used.add(unquote(str(m.get("url") or "")).lstrip("#"))
        for _k, ch in channels(m):
            if str(ch.get("image") or "").startswith("#"):
                used.add(unquote(ch["image"][1:]))
    keep = {k: [x for x in v if str(x.get("id")) in used] for k, v in keep.items()}
    return out, keep, notes


def generation_apart(go) -> bool:
    return not same_layout(go.a.name, go.b.name)
