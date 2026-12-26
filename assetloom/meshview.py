"""The mesh of a DAZ item with its texture coordinates, and what can be worked out with it in numpy alone: which part of
a texture is cloth, where a ray meets the item, a small picture of it. No window and no graphics card needed."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

import numpy as np

from . import dazfile


@dataclass
class Mesh:
    pos: np.ndarray                     # (vertices, 3) in cm: x to its left, y up, z to the front
    tri: np.ndarray                     # (triangles, 3) vertex numbers
    uv: np.ndarray                      # (triangles, 3, 2), v counts from the bottom
    surf: np.ndarray                    # (triangles,) number of the surface
    surfaces: list = field(default_factory=list)
    flat: bool = False                  # not the item itself: a flat sheet that shows its texture

    def __post_init__(self):
        p = self.pos[self.tri]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        self.area = np.linalg.norm(n, axis=1)
        self.face = n / np.maximum(self.area, 1e-12)[:, None]
        v = np.zeros_like(self.pos)
        for k in range(3):
            np.add.at(v, self.tri[:, k], n)
        self.normal = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)

    def of(self, names) -> np.ndarray:
        """Numbers of the triangles with one of these surfaces."""
        want = [i for i, s in enumerate(self.surfaces) if s in set(names)]
        return np.flatnonzero(np.isin(self.surf, want))

    def box(self) -> tuple[np.ndarray, np.ndarray]:
        p = self.pos[np.unique(self.tri)]
        return p.min(0), p.max(0)


def sheet_mesh(surfaces) -> Mesh:
    """Stands in for an item whose mesh can't be read: its texture as a flat sheet of 100 cm."""
    pos = np.array([[-50, 0, 0], [50, 0, 0], [50, 100, 0], [-50, 100, 0]], float)
    uv = np.array([[[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 1], [0, 1]]], float)
    n = max(1, len(surfaces))
    return Mesh(np.concatenate([pos + [110 * i, 0, 0] for i in range(n)]),
                np.concatenate([np.array([[0, 1, 2], [0, 2, 3]]) + 4 * i for i in range(n)]),
                np.tile(uv, (n, 1, 1)), np.repeat(np.arange(n), 2), list(surfaces) or ["default"], True)


# ------------------------------------------------------------------ reading
def find(url: str, roots) -> str | None:
    """The file a library path like /data/Maker/Item/item.dsf stands for."""
    rel = unquote(url.split("#")[0]).replace("\\", "/")
    if not rel:
        return None
    if os.path.splitdrive(rel.lstrip("/"))[0] and os.path.isfile(rel.lstrip("/")):
        return rel.lstrip("/")
    for r in roots:
        p = os.path.join(r, *rel.strip("/").split("/"))
        if os.path.isfile(p):
            return p
    # Windows does not care about upper and lower case; elsewhere a library may be a copy
    for r in roots if os.name != "nt" else ():
        p = r
        for part in rel.strip("/").split("/"):
            try:
                got = next((n for n in os.listdir(p) if n.lower() == part.lower()), None)
            except OSError:
                got = None
            if got is None:
                break
            p = os.path.join(p, got)
        else:
            if os.path.isfile(p):
                return p
    return None


def _pick(items, wanted: str):
    items = items or []
    return next((g for g in items if quote(str(g.get("id"))) == quote(unquote(wanted))), items[0] if items else None)


def read(doc: dict, geometry_url: str, uv_url: str, roots) -> Mesh | None:
    """The mesh a scene names. ``doc``: the item's own file, which can hold the mesh itself."""
    cache: dict = {}

    def load(url):
        f = url.split("#")[0]
        if not f:
            return doc
        if f not in cache:
            p = find(f, roots)
            cache[f] = dazfile.load_json(p) if p else None
        return cache[f]

    g = load(geometry_url)
    geo = _pick((g or {}).get("geometry_library"), geometry_url.partition("#")[2])
    if not geo:
        return None
    pos = np.array((geo.get("vertices") or {}).get("values") or [], float)
    polys = (geo.get("polylist") or {}).get("values") or []
    if not len(pos) or not polys:
        return None
    names = (geo.get("polygon_material_groups") or {}).get("values") or ["default"]
    uv_url = uv_url or geo.get("default_uv_set") or ""
    u = load(uv_url) if uv_url else None
    if uv_url and not uv_url.split("#")[0]:        # "#default": in the same file as the mesh
        u = g if (g or {}).get("uv_set_library") else doc
    us = _pick((u or {}).get("uv_set_library"), uv_url.partition("#")[2])
    uvs = np.array(((us or {}).get("uvs") or {}).get("values") or [], float)
    if len(uvs) < len(pos):
        return None
    other = {(p, v): i for p, v, i in (us.get("polygon_vertex_indices") or [])}
    tri, tuv, surf = [], [], []
    for i, p in enumerate(polys):
        c = p[2:]
        t = [other.get((i, v), v) for v in c]
        for k in range(1, len(c) - 1):
            tri.append((c[0], c[k], c[k + 1]))
            tuv.append((t[0], t[k], t[k + 1]))
            surf.append(p[1])
    uv = uvs[np.array(tuv)]
    uv -= np.floor(uv.mean(1) + 1e-9)[:, None]        # the same picture is repeated in every square of the UV space
    return Mesh(pos, np.array(tri), uv, np.array(surf), list(names))


# ------------------------------------------------------------------ drawing triangles
def raster(pts: np.ndarray, x0: int, y0: int, x1: int, y1: int, pad: float = 0.0):
    """Which pixels the triangles (n, 3, 2) cover inside a window. Gives (triangle numbers, x, y, weights of the three
    corners) in lots. ``pad``: also what lies this many pixels outside a triangle's edge."""
    p = np.asarray(pts, np.float64)
    if not len(p):
        return
    lo = np.floor(np.maximum(p.min(1) - pad, [x0, y0])).astype(int)
    hi = np.ceil(np.minimum(p.max(1) + pad, [x1 - 1, y1 - 1])).astype(int)
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    ok = (hi >= lo).all(1) & (np.abs(det) > 1e-9)
    side = np.where(ok, (hi - lo).max(1) + 1, 0)
    big = np.maximum(np.linalg.norm(p[:, 2] - p[:, 1], axis=1), np.maximum(
        np.linalg.norm(e1, axis=1), np.linalg.norm(e2, axis=1)))
    slack = pad * big / np.maximum(np.abs(det), 1e-9)            # the same distance as a share of the corner weights

    def cover(t, xs, ys):
        px, py = xs - p[t, 0, 0], ys - p[t, 0, 1]
        b = (px * e2[t, 1] - py * e2[t, 0]) / det[t]
        c = (py * e1[t, 0] - px * e1[t, 1]) / det[t]
        a = 1 - b - c
        s = -slack[t] - 1e-9
        k = (a >= s) & (b >= s) & (c >= s)
        return t[k], xs[k], ys[k], np.stack([a[k], b[k], c[k]], 1)

    size = 2
    while size <= 32:
        these = np.flatnonzero((side > size // 2 if size > 2 else side > 0) & (side <= size))
        gy, gx = np.mgrid[0:size, 0:size]
        gx, gy = gx.ravel(), gy.ravel()
        for s in range(0, len(these), max(1, 2_000_000 // size ** 2)):
            t = these[s:s + max(1, 2_000_000 // size ** 2)]
            xs, ys = (lo[t, 0, None] + gx).ravel(), (lo[t, 1, None] + gy).ravel()
            t = np.repeat(t, size * size)
            k = (xs <= hi[t, 0]) & (ys <= hi[t, 1])
            yield cover(t[k], xs[k], ys[k])
        size *= 2
    for t in np.flatnonzero(side > 32):
        w = hi[t, 0] - lo[t, 0] + 1
        rows = max(1, 1_000_000 // w)
        for y in range(lo[t, 1], hi[t, 1] + 1, rows):
            ys, xs = np.mgrid[y:min(y + rows, hi[t, 1] + 1), lo[t, 0]:hi[t, 0] + 1]
            yield cover(np.full(xs.size, t), xs.ravel(), ys.ravel())


def to_pixels(uv: np.ndarray, w: int, h: int) -> np.ndarray:
    """Texture coordinates as places in a picture; whole numbers are the middles of pixels."""
    return np.stack([uv[..., 0] * w - 0.5, (1 - uv[..., 1]) * h - 0.5], -1)


def cloth_mask(mesh: Mesh, tris, w: int, h: int, pad: float = 0.0) -> np.ndarray:
    """True where the picture is seen on the item."""
    out = np.zeros((h, w), bool)
    for _t, x, y, _b in raster(to_pixels(mesh.uv[tris], w, h), 0, 0, w, h, pad):
        out[y, x] = True
    return out


# ------------------------------------------------------------------ rays
def hit(mesh: Mesh, origin, direction, both_sides=False, inside=False):
    """(where a ray first meets the item, the triangle, weights of its corners) or None. ``inside``: it comes from the inside."""
    o, d = np.asarray(origin, float), np.asarray(direction, float)
    p0, p1, p2 = (mesh.pos[mesh.tri[:, k]] for k in range(3))
    e1, e2 = p1 - p0, p2 - p0
    q = np.cross(d, e2)
    det = (e1 * q).sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        s = o - p0
        u = (s * q).sum(1) / det
        r = np.cross(s, e1)
        v = (r @ d) / det
        t = (e2 * r).sum(1) / det
        ok = (np.abs(det) > 1e-12) & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t > 1e-6)
    if inside:
        ok &= mesh.face @ d > .05
    elif not both_sides:
        ok &= mesh.face @ d < 0
    if not ok.any():
        return None
    i = int(np.argmin(np.where(ok, t, np.inf)))
    return o + d * t[i], i, np.array([1 - u[i] - v[i], u[i], v[i]])


# ------------------------------------------------------------------ a small picture
def picture(mesh: Mesh, textures: dict, size: int = 256, back: bool = False, turn: float = 0.35, look_at=None,
            background=(58, 60, 64)):
    """The item as a picture. ``textures``: {surface: PIL image or (r, g, b)}. ``look_at``: turn it so that this
    direction faces the viewer."""
    from PIL import Image
    big = size * 2
    if mesh.flat:
        yaw = 0.0
    elif look_at is not None and np.hypot(look_at[0], look_at[2]) > 0.2:
        yaw = float(np.arctan2(look_at[0], look_at[2])) - turn / 2
    else:
        yaw = (np.pi if back else 0) + turn
    c, s = np.cos(yaw), np.sin(yaw)
    right, front = np.array([c, 0, -s]), np.array([s, 0, c])
    up = np.array([0.0, 1, 0])
    if not mesh.flat:
        front = front * np.cos(.12) + up * np.sin(.12)
        up = np.cross(front, right)
    cam = np.stack([right, up, front])
    q = mesh.pos @ cam.T
    used = q[np.unique(mesh.tri)]
    lo, hi = used.min(0), used.max(0)
    scale = big * .92 / max(hi[0] - lo[0], hi[1] - lo[1], 1e-6)
    mid = (lo + hi) / 2
    x = (q[:, 0] - mid[0]) * scale + big / 2
    y = big / 2 - (q[:, 1] - mid[1]) * scale
    pts = np.stack([x, y], -1)[mesh.tri]
    depth, light = q[:, 2][mesh.tri], (mesh.normal @ cam.T)[mesh.tri]
    zbuf = np.full(big * big, -np.inf)
    who = np.full(big * big, -1)
    wgt = np.zeros((big * big, 3))
    for t, px, py, b in raster(pts, 0, 0, big, big, .5):
        z = (depth[t] * b).sum(1)
        at = py * big + px
        order = np.argsort(z, kind="stable")          # the last one written to a pixel is the nearest
        t, at, b, z = t[order], at[order], b[order], z[order]
        win = z > zbuf[at]
        t, at, b, z = t[win], at[win], b[win], z[win]
        zbuf[at], who[at], wgt[at] = z, t, b
    out = np.empty((big * big, 3))
    out[:] = background
    seen = np.flatnonzero(who >= 0)
    t, b = who[seen], wgt[seen]
    uv = (mesh.uv[t] * b[..., None]).sum(1) % 1.0
    nor = (light[t] * b[..., None]).sum(1)
    nor /= np.maximum(np.linalg.norm(nor, axis=1, keepdims=True), 1e-9)
    nor *= np.where(nor[:, 2:] < 0, -1, 1)
    shade = .38 + .5 * np.clip(nor @ np.array([-.35, .45, .82]), 0, 1) + .16 * np.clip(nor @ np.array([.8, .1, .3]), 0, 1)
    color = np.full((len(seen), 3), 170.0)
    for i, name in enumerate(mesh.surfaces):
        tex = textures.get(name)
        k = mesh.surf[t] == i
        if tex is None or not k.any():
            continue
        if isinstance(tex, tuple):
            color[k] = tex
            continue
        a = np.asarray(tex.convert("RGB"))
        h, w = a.shape[:2]
        color[k] = a[np.clip(((1 - uv[k, 1]) * h).astype(int), 0, h - 1), np.clip((uv[k, 0] * w).astype(int), 0, w - 1)]
    out[seen] = np.clip(color * shade[:, None], 0, 255)
    return Image.fromarray(out.reshape(big, big, 3).astype(np.uint8)).resize((size, size), Image.LANCZOS)
