"""Changes the shape of a piece of DAZ clothing: longer or shorter sleeves, legs and hems, tighter or looser, an open
front, and added parts (tailor_parts.py). The result is a new item; the maker's files are only read.

What makes it stay clothing, and not just another mesh:
* every new point knows which points of the old mesh it is made of, so textures, bone weights, morphs and all other maps
  of the item come along;
* cloth that is added is a mirrored copy of the cloth beside it, so the weave, the seams and the edge go on as they were;
* cloth that lands on another part of the body gets the bone weights of the figure there, as DAZ's own Transfer Utility
  does it, so it bends with the figure.

Lengths are in cm. ``Garment`` reads an item, ``Shape`` says what to change, ``build`` makes the new mesh,
tailor_save.py writes it."""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field, replace

import numpy as np
from PIL import Image

from . import bending, dazfile, design, meshview, tailor_fix
from .design import CantDo

FIGURES = {"Genesis 9": "Genesis 9/Base/Genesis9.dsf",
           "Genesis 8.1 Female": "Genesis 8/Female 8_1/Genesis8_1Female.dsf", "Genesis 8.1 Male": "Genesis 8/Male 8_1/Genesis8_1Male.dsf",
           "Genesis 8 Female": "Genesis 8/Female/Genesis8Female.dsf", "Genesis 8 Male": "Genesis 8/Male/Genesis8Male.dsf",
           "Genesis 3 Female": "Genesis 3/Female/Genesis3Female.dsf", "Genesis 3 Male": "Genesis 3/Male/Genesis3Male.dsf",
           "Genesis 2 Female": "Genesis 2/Female/Genesis2Female.dsf", "Genesis 2 Male": "Genesis 2/Male/Genesis2Male.dsf",
           "Genesis": "Genesis/Base/Genesis.dsf"}
UPPER_ARM = re.compile(r"^([lr])_?(upperarm|shldrbend|shldr)$", re.I)
FOREARM = re.compile(r"^([lr])_?(forearm|forearmbend)$", re.I)
HAND = re.compile(r"^([lr])_?hand$", re.I)
THIGH = re.compile(r"^([lr])_?(thigh|thighbend)$", re.I)
SHIN = re.compile(r"^([lr])_?shin$", re.I)
PELVIS = re.compile(r"^pelvis$", re.I)
FOOT = re.compile(r"^([lr])_?foot$", re.I)
SMALL = 6.0                         # cm: a separate piece up to this size (a button) is never cut through
GAP = .3                            # cm between the skin and cloth that was moved
SIDES = {"l": "Left", "r": "Right"}


# ------------------------------------------------------------------ small helpers
def smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Near:
    """The nearest of many points, without scipy."""

    def __init__(self, pts: np.ndarray, cell: float = 0.0):
        self.pts = np.asarray(pts, float)
        self.lo = self.pts.min(0) if len(self.pts) else np.zeros(3)
        span = np.ptp(self.pts, axis=0).max() if len(self.pts) else 1.0
        self.first = cell or max(1e-3, span / max(4.0, len(self.pts) ** .5))
        self.grids: dict = {}

    def _grid(self, h):
        if h not in self.grids:
            use = np.arange(len(self.pts))
            if h > self.first * 1.5:                    # far away, one of several points that are close together will do
                v = np.floor((self.pts - self.lo) / (h / 10)).astype(np.int64)
                m = v.max(0) + 1
                use = np.unique((v[:, 0] * m[1] + v[:, 1]) * m[2] + v[:, 2], return_index=True)[1]
            c = np.floor((self.pts[use] - self.lo) / h).astype(np.int64) + 2
            n = c.max(0) + 3
            key = (c[:, 0] * n[1] + c[:, 1]) * n[2] + c[:, 2]
            order = np.argsort(key, kind="stable")
            self.grids[h] = n, key[order], use[order]
        return self.grids[h]

    def query(self, q, k: int = 1):
        """(distances, numbers), each (len(q), k)"""
        q = np.asarray(q, float)
        k = min(k, len(self.pts))
        dist, idx = np.full((len(q), k), np.inf), np.zeros((len(q), k), np.int64)
        todo, h = np.arange(len(q)), self.first
        span = np.ptp(np.concatenate([self.pts, q]), axis=0).max() + 1e-6 if len(q) else 1
        while len(todo):
            whole = h > span
            for s in range(0, len(todo), 1000):
                self._some(q, todo[s:s + 1000], h, k, dist, idx, whole)
            todo = todo[dist[todo, -1] > h] if not whole else todo[:0]
            h *= 2
        return dist, idx

    def _some(self, q, t, h, k, dist, idx, whole):
        if whole:
            for i in range(0, len(t), 200):
                d = np.linalg.norm(q[t[i:i + 200], None] - self.pts[None], axis=2)
                o = np.argpartition(d, k - 1, axis=1)[:, :k]
                v = np.take_along_axis(d, o, 1)
                s = np.argsort(v, axis=1)
                dist[t[i:i + 200]], idx[t[i:i + 200]] = np.take_along_axis(v, s, 1), np.take_along_axis(o, s, 1)
            return
        n, key, order = self._grid(h)
        c = np.floor((q[t] - self.lo) / h).astype(np.int64) + 2
        who, what, far = [], [], []
        rng = np.arange(-1, 2)
        for dx in rng:
            for dy in rng:
                x, y = c[:, 0] + dx, c[:, 1] + dy
                ok = (x >= 0) & (x < n[0]) & (y >= 0) & (y < n[1])
                base = (x * n[1] + y) * n[2]
                a = np.searchsorted(key, base + np.clip(c[:, 2] - 1, 0, n[2] - 1), "left")
                b = np.searchsorted(key, base + np.clip(c[:, 2] + 1, -1, n[2] - 1), "right")
                m = np.where(ok, np.maximum(b - a, 0), 0)
                if not m.any():
                    continue
                w = np.repeat(np.arange(len(t)), m)
                start = np.repeat(a - np.concatenate([[0], np.cumsum(m)[:-1]]), m)
                p = order[start + np.arange(len(w))]
                v = q[t[w]] - self.pts[p]
                d = np.einsum("ij,ij->i", v, v)
                use = np.flatnonzero(d <= h * h)            # farther ones are looked for again with larger cells
                who.append(w[use])
                what.append(p[use])
                far.append(d[use])
        if not who:
            return
        who, what, d = np.concatenate(who), np.concatenate(what), np.sqrt(np.concatenate(far))
        o = np.lexsort((d, who))
        who, what, d = who[o], what[o], d[o]
        at = np.searchsorted(who, np.arange(len(t)))
        have = np.bincount(who, minlength=len(t))
        for j in range(k):
            ok = have > j
            dist[t[ok], j], idx[t[ok], j] = d[at[ok] + j], what[at[ok] + j]


class Line:
    """The middle line of an arm, a leg or the body: a place is given as (how far along it, angle around it, distance)."""

    def __init__(self, points, round_=True, front=(0, 0, 1)):
        p = np.asarray(points, float)
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        at = np.concatenate([[0], np.cumsum(seg)])
        s = np.linspace(0, at[-1], 160)
        c = np.stack([np.interp(s, at, p[:, k]) for k in range(3)], 1)
        if round_ and len(p) > 2:                      # an elbow is a curve, not a corner
            r = 14
            pad = np.concatenate([2 * c[0] - c[r:0:-1], c, 2 * c[-1] - c[-2:-r - 2:-1]])
            ker = np.hanning(2 * r + 3)[1:-1]
            c = np.stack([np.convolve(pad[:, k], ker / ker.sum(), "valid") for k in range(3)], 1)
        self.c = c
        self.s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))])
        t = np.gradient(c, self.s, axis=0)
        self.t = t / np.linalg.norm(t, axis=1, keepdims=True)
        f = np.asarray(front, float) - self.t * (self.t @ np.asarray(front, float))[:, None]
        self.e1 = f / np.linalg.norm(f, axis=1, keepdims=True)
        self.e2 = np.cross(self.t, self.e1)

    def _at(self, s):
        s = np.asarray(s, float)
        x = np.clip(s, 0, self.s[-1])
        i = np.clip(np.searchsorted(self.s, x) - 1, 0, len(self.s) - 2)
        f = ((x - self.s[i]) / (self.s[i + 1] - self.s[i]))[..., None]
        c, t, a, b = (v[i] * (1 - f) + v[i + 1] * f for v in (self.c, self.t, self.e1, self.e2))
        return c + t * (s - x)[..., None], a, b

    def find(self, p):
        """(s, angle, distance) of places"""
        p = np.asarray(p, float)
        s = np.empty(len(p))
        for i in range(0, len(p), 20000):
            q = p[i:i + 20000]
            j = np.argmin(((q[:, None] - self.c[None]) ** 2).sum(2), 1)
            s[i:i + 20000] = self.s[j] + ((q - self.c[j]) * self.t[j]).sum(1)
        c, a, b = self._at(s)
        d = p - c
        x, y = (d * a).sum(1), (d * b).sum(1)
        return s, np.arctan2(y, x), np.hypot(x, y)

    def place(self, s, angle, r):
        c, a, b = self._at(s)
        return c + a * (np.cos(angle) * r)[..., None] + b * (np.sin(angle) * r)[..., None]


class Round:
    """How far something is from a Line, all along and all around it."""
    N = 48

    def __init__(self, s, angle, r, lo, hi, step=1.5, most=False):
        self.lo, self.n = lo, max(2, int(np.ceil((hi - lo) / step)) + 1)
        self.step = max(1e-6, (hi - lo) / (self.n - 1))
        i = np.clip(np.rint((s - lo) / self.step).astype(int), 0, self.n - 1)
        j = np.floor((angle / (2 * np.pi) % 1.0) * self.N).astype(int) % self.N
        ok = (s >= lo - self.step) & (s <= hi + self.step)
        i, j, r = i[ok], j[ok], np.asarray(r)[ok]
        g = np.full((self.n, self.N), -np.inf if most else 0.0)
        if most:
            np.maximum.at(g, (i, j), r)
            have = np.isfinite(g)
        else:
            c = np.zeros_like(g)
            np.add.at(g, (i, j), r)
            np.add.at(c, (i, j), 1)
            have = c > 0
            g /= np.maximum(c, 1)
        if not have.any():
            g[:], have[:] = 1.0, True
        g[~have] = 0
        w = have.astype(float)
        while not have.all():                           # places nothing was seen at get what is beside them
            gs, ws = self._blur(g * w), self._blur(w)
            new = ~have & (ws > 1e-9)
            g[new] = gs[new] / ws[new]
            have |= new
            w = have.astype(float)
        self.g = self._blur(self._blur(g))

    @staticmethod
    def _blur(g):
        p = np.pad(g, ((1, 1), (0, 0)), "edge")
        g = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
        return (np.roll(g, 1, 1) + 2 * g + np.roll(g, -1, 1)) / 4

    def span(self) -> None:
        """As cloth goes around it: straight over hollows, as between the legs."""
        a = (np.arange(self.N) + .5) * 2 * np.pi / self.N
        cos = np.cos(a[:, None] - a[None])
        wide = np.max(self.g[:, :, None] * cos, axis=1)                 # how far the outline reaches in each direction
        self.g = np.min(np.where(cos > .1, wide[:, None, :] / np.maximum(cos, .1), np.inf), axis=2)

    def at(self, s, angle):
        x = np.clip((np.asarray(s, float) - self.lo) / self.step, 0, self.n - 1 - 1e-9)
        y = (np.asarray(angle) / (2 * np.pi) % 1.0) * self.N - .5
        i, j = x.astype(int), np.floor(y).astype(int)
        f, g = x - i, y - j
        a, b = j % self.N, (j + 1) % self.N
        G = self.g
        return (G[i, a] * (1 - g) + G[i, b] * g) * (1 - f) + (G[i + 1, a] * (1 - g) + G[i + 1, b] * g) * f


# ------------------------------------------------------------------ the mesh that is worked on
@dataclass
class Cloth:
    pos: np.ndarray                 # (n, 3)
    face: np.ndarray                # (m, 4), -1 as the fourth corner of a triangle
    uv: np.ndarray                  # (m, 4, 2)
    group: np.ndarray               # (m,)
    mat: np.ndarray                 # (m,) number of the surface
    pid: np.ndarray                 # (m,) the polygon of the maker's mesh it comes from, -1 for added parts
    src: np.ndarray                 # (n, 4) the points of the maker's mesh each point is made of
    w: np.ndarray                   # (n, 4) and how much of each
    skin: np.ndarray                # (n, bones)
    new: np.ndarray                 # (n,) moved or added
    part: np.ndarray                # (m,) 0: cloth, else the number of an added part

    def copy(self) -> "Cloth":
        return Cloth(**{k: v.copy() for k, v in vars(self).items()})

    def take(self, faces) -> "Cloth":
        """Only these faces, without points nobody uses."""
        f = self.face[faces]
        used = np.zeros(len(self.pos), bool)
        used[f[f >= 0]] = True
        to = np.full(len(self.pos) + 1, -1)
        to[:-1][used] = np.arange(used.sum())
        return Cloth(self.pos[used], to[f], self.uv[faces], self.group[faces], self.mat[faces], self.pid[faces], self.src[used],
                     self.w[used], self.skin[used], self.new[used], self.part[faces])

    def add_points(self, like, pos) -> np.ndarray:
        """Copies of points at new places. Gives their numbers."""
        like = np.asarray(like, int)
        n = len(self.pos)
        self.pos = np.concatenate([self.pos, pos])
        for k in ("src", "w", "skin"):
            setattr(self, k, np.concatenate([getattr(self, k), getattr(self, k)[like]]))
        self.new = np.concatenate([self.new, np.ones(len(like), bool)])
        return np.arange(n, n + len(like))

    def add_faces(self, face, uv, group, mat, pid, part=0) -> None:
        m = len(face)
        self.face = np.concatenate([self.face, np.asarray(face, int).reshape(-1, 4)])
        self.uv = np.concatenate([self.uv, np.asarray(uv, float).reshape(-1, 4, 2)])
        for k, v in (("group", group), ("mat", mat), ("pid", pid), ("part", part)):
            setattr(self, k, np.concatenate([getattr(self, k), np.broadcast_to(v, m)]))

    def middle(self) -> np.ndarray:
        """Of every face"""
        return self.mean_of(self.pos)

    def mean_of(self, v) -> np.ndarray:
        """The mean over the corners of every face of a value of the points."""
        f, four = self.face, (self.face[:, 3] >= 0)
        s = v[f[:, 0]] + v[f[:, 1]] + v[f[:, 2]]
        extra = four[:, None] if v.ndim > 1 else four
        return (s + np.where(extra, v[f[:, 3]], 0)) / np.where(extra, 4, 3)

    def tris(self):
        """(triangles, their UVs, the face each comes from)"""
        q = np.flatnonzero(self.face[:, 3] >= 0)
        return (np.concatenate([self.face[:, :3], self.face[q][:, [0, 2, 3]]]),
                np.concatenate([self.uv[:, :3], self.uv[q][:, [0, 2, 3]]]), np.concatenate([np.arange(len(self.face)), q]))

    def mesh(self, surfaces) -> meshview.Mesh:
        t, uv, f = self.tris()
        uv = uv - np.floor(uv.mean(1) + 1e-9)[:, None]
        return meshview.Mesh(self.pos, t, uv, self.mat[f], list(surfaces))

    def edges(self):
        """(from, to, face, corner) of all sides of all faces"""
        out = []
        for k in range(4):
            a, b = self.face[:, k], self.face[:, (k + 1) % 4]
            if k == 2:
                b = np.where(b < 0, self.face[:, 0], b)
            ok = np.flatnonzero(a >= 0)
            out.append(np.stack([a[ok], b[ok], ok, np.full(len(ok), k)], 1))
        return np.concatenate(out)

    def normals(self) -> np.ndarray:
        t = self.tris()[0]
        p = self.pos[t]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        v = np.zeros_like(self.pos)
        for k in range(3):
            np.add.at(v, t[:, k], n)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)

    def spread(self, v: np.ndarray, times: int, hold=None) -> np.ndarray:
        """A value of the points, evened out along the mesh. ``hold``: points that keep theirs."""
        e = self.edges()
        e = np.unique(np.sort(e[:, :2], 1), axis=0)
        a, b = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
        n = len(self.pos)
        deg = np.maximum(np.bincount(a, minlength=n), 1)
        v = np.asarray(v, float)
        flat = v.reshape(n, -1).copy()
        cols = [c for c in range(flat.shape[1]) if flat[:, c].any()]
        for _ in range(times):
            for c in cols:
                m = np.bincount(a, flat[b, c], n) / deg
                m = np.where(np.bincount(a, minlength=n) > 0, .5 * m + .5 * flat[:, c], flat[:, c])
                flat[:, c] = m if hold is None else np.where(hold, flat[:, c], m)
        return flat.reshape(v.shape)

    def pieces(self) -> np.ndarray:
        """The number of the separate piece every point belongs to."""
        lab = np.arange(len(self.pos))
        e = self.edges()[:, :2]
        while True:
            low = np.minimum(lab[e[:, 0]], lab[e[:, 1]])
            new = lab.copy()
            np.minimum.at(new, e[:, 0], low)
            np.minimum.at(new, e[:, 1], low)
            np.minimum.at(new, lab[e[:, 0]], low)
            np.minimum.at(new, lab[e[:, 1]], low)
            new = new[new]
            if (new == lab).all():
                return lab
            lab = new


def split(c: Cloth, f: np.ndarray, faces: np.ndarray, level: float) -> np.ndarray:
    """Cuts the chosen faces along f == level. Afterwards every one of them is on one side. Gives f for all points; those
    on the cut have exactly the level. The points of the cut are shared by both sides."""
    f = np.asarray(f, float).copy()
    idx = np.flatnonzero(faces)
    if not len(idx):
        return f
    F = c.face[idx]
    val = np.where(F >= 0, f[F], np.nan)
    e = c.edges()
    e = e[np.isin(e[:, 2], idx)]
    a, b = e[:, 0], e[:, 1]
    cross = (f[a] - level) * (f[b] - level) < 0
    # a point just beside the cut goes onto it, else there would be needles
    da, db = np.abs(f[a[cross]] - level), np.abs(f[b[cross]] - level)
    t = da / (da + db)
    snap = np.concatenate([a[cross][t < .12], b[cross][t > .88]])
    f[snap] = level
    val = np.where(F >= 0, f[F], np.nan)
    hit = idx[(np.nanmin(val, 1) < level) & (np.nanmax(val, 1) > level)]
    if not len(hit):
        return f
    made: dict = {}
    like, other, share = [], [], []
    n0 = len(c.pos)

    def cut_at(i, j):
        k = (i, j) if i < j else (j, i)
        if k not in made:
            made[k] = n0 + len(made)
            like.append(k[0])
            other.append(k[1])
            share.append((level - f[k[0]]) / (f[k[1]] - f[k[0]]))
        return made[k]
    nf, nu, nk = [], [], []
    for h in hit:
        poly = [(int(v), c.uv[h, k]) for k, v in enumerate(c.face[h]) if v >= 0]
        for side in (-1, 1):
            out = []
            for k, (v, u) in enumerate(poly):
                v2, u2 = poly[(k + 1) % len(poly)]
                d1, d2 = side * (f[v] - level), side * (f[v2] - level)
                if d1 >= 0:
                    out.append((v, u))
                if d1 * d2 < 0:
                    s = d1 / (d1 - d2)
                    out.append((cut_at(v, v2), u + (u2 - u) * s))
            if len(out) < 3:
                continue
            todo = [out] if len(out) <= 4 else [out[:4], [out[0]] + out[3:]]
            for q in todo:
                q = q + [(-1, np.zeros(2))] * (4 - len(q))
                nf.append([v for v, _u in q])
                nu.append([u for _v, u in q])
                nk.append(h)
    if made:
        i, j, s = np.array(like), np.array(other), np.array(share)[:, None]
        c.pos = np.concatenate([c.pos, c.pos[i] * (1 - s) + c.pos[j] * s])
        c.skin = np.concatenate([c.skin, (c.skin[i] * (1 - s) + c.skin[j] * s).astype(c.skin.dtype)])
        src, w = np.concatenate([c.src[i], c.src[j]], 1), np.concatenate([c.w[i] * (1 - s), c.w[j] * s], 1)
        src, w = _best(src, w)
        c.src, c.w = np.concatenate([c.src, src]), np.concatenate([c.w, w])
        c.new = np.concatenate([c.new, c.new[i] | c.new[j]])
        f = np.concatenate([f, np.full(len(i), level)])
    keep = np.ones(len(c.face), bool)
    keep[hit] = False
    nk = np.array(nk)
    old = (c.group[nk], c.mat[nk], c.pid[nk], c.part[nk])
    for k in ("face", "uv", "group", "mat", "pid", "part"):
        setattr(c, k, getattr(c, k)[keep])
    c.add_faces(nf, nu, *old)
    return f


def _best(src, w):
    """The four that count most of eight, each named once."""
    o = np.argsort(src, 1, kind="stable")
    src, w = np.take_along_axis(src, o, 1), np.take_along_axis(w, o, 1).copy()
    for k in range(src.shape[1] - 1, 0, -1):
        same = src[:, k] == src[:, k - 1]
        w[same, k - 1] += w[same, k]
        w[same, k] = 0
    o = np.argsort(-w, 1, kind="stable")[:, :4]
    src, w = np.take_along_axis(src, o, 1), np.take_along_axis(w, o, 1)
    return src, w / np.maximum(w.sum(1, keepdims=True), 1e-12)


# ------------------------------------------------------------------ figure and garment
def _point(node: dict, what: str) -> np.ndarray:
    v = {str(c.get("id")): float(c.get("current_value", c.get("value")) or 0) for c in node.get(what) or []}
    return np.array([v.get(k, 0.0) for k in "xyz"])


def _bones(doc: dict) -> dict:
    """{name: (middle of the joint, its end, the bone above it, the node)}"""
    out = {}
    nodes = doc.get("node_library") or []
    names = {str(n.get("id")): str(n.get("name") or n.get("id")) for n in nodes}      # Genesis 8 calls lShldr lShldrBend
    for n in nodes:
        if n.get("type") == "bone":
            up = design._id(n.get("parent"))
            out[str(n.get("name") or n.get("id"))] = (_point(n, "center_point"), _point(n, "end_point"), names.get(up, up), n)
    return out


def _skin(doc: dict, n: int, geometry: str = ""):
    """(names of the bones, weights (n, bones)) or None. Older figures have a map for each axis: their mean stands for it."""
    names = {str(b.get("id")): str(b.get("name") or b.get("id")) for b in doc.get("node_library") or []}
    for m in doc.get("modifier_library") or []:
        sk = m.get("skin")
        if not sk or (geometry and design._id(sk.get("geometry")) not in ("", geometry)):
            continue
        joints, cols = [], []
        for j in sk.get("joints") or []:
            col = np.zeros(n, np.float32)
            maps = [j["node_weights"]] if (j.get("node_weights") or {}).get("values") else [
                v for v in (j.get("local_weights") or {}).values() if isinstance(v, dict) and v.get("values")]
            for v in maps:
                a = np.asarray(v["values"], float)
                k = a[:, 0].astype(int)
                ok = (k >= 0) & (k < n)
                col[k[ok]] += (a[ok, 1] / len(maps)).astype(np.float32)
            nid = design._id(j.get("node"))
            joints.append(names.get(nid, nid))
            cols.append(col)
        if joints:
            w = np.stack(cols, 1)
            return joints, w / np.maximum(w.sum(1, keepdims=True), 1e-6)
    return None


class Figure:
    """The person the clothing was made on."""

    def __init__(self, name: str, path: str):
        doc = dazfile.load_json(path)
        geo = ((doc or {}).get("geometry_library") or [None])[0]
        if not geo:
            raise CantDo("%s can't be read." % os.path.basename(path))
        self.name, self.path = name, path
        self.pos = np.array(geo["vertices"]["values"], float)
        tri, self.surf = [], []
        for p in geo["polylist"]["values"]:
            for k in range(3, len(p) - 1):
                tri.append((p[2], p[k], p[k + 1]))
        self.tri = np.array(tri)
        t = self.pos[self.tri]
        nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        v = np.zeros_like(self.pos)
        for k in range(3):
            np.add.at(v, self.tri[:, k], nrm)
        self.normal = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        self.bones = _bones(doc)
        got = _skin(doc, len(self.pos))
        self.joints, self.skin = got if got else ([], np.zeros((len(self.pos), 0), np.float32))
        self.near = Near(self.pos, .8)
        self.mix = bending.mix_of(doc)          # how its skin bends
        self._skin = None

    def as_skin(self) -> tailor_fix.Skin:
        if self._skin is None:
            self._skin = tailor_fix.Skin(self.pos, self.tri)
        return self._skin

    def above(self, p):
        """(the nearest place of the skin, which way it faces there, how far above it, the point's number)"""
        _d, i = self.near.query(p, 4)
        d = np.linalg.norm(np.asarray(p)[:, None] - self.pos[i], axis=2)
        w = 1 / (d + .05) ** 2
        w /= w.sum(1, keepdims=True)
        b = (self.pos[i] * w[..., None]).sum(1)
        n = (self.normal[i] * w[..., None]).sum(1)
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        return b, n, ((p - b) * n).sum(1), i[:, 0]


_FIGURES: dict = {}


def figure_for(name: str, roots) -> Figure | None:
    """Figures are large: one is kept."""
    rel = FIGURES.get(name)
    p = meshview.find("/data/DAZ 3D/" + rel, roots) if rel else None
    if not p:
        return None
    if p not in _FIGURES:
        _FIGURES.clear()
        _FIGURES[p] = Figure(name, p)
    return _FIGURES[p]


def _made_for(doc: dict, path: str) -> str:
    """"Genesis 8 Female", from the item's own file, else from the folder it is in."""
    for n in doc.get("node_library") or []:
        m = dazfile._BASE.match('"preferred_base": "%s"' % ((n.get("presentation") or {}).get("preferred_base") or ""))
        if m and m[1]:
            return " ".join(["Genesis", m[1] + (".1" if m[3] else "")] + ([m[2].title()] if m[2] else []))
    m = re.search(r"Genesis ?([2389])(?:[ /\\]+(Female|Male))?( 8_1)?", path, re.I)
    if m:
        return " ".join(["Genesis", m[1] + (".1" if m[3] else "")] + ([(m[2] or "Female").title()] if m[1] != "9" else []))
    return ""


@dataclass
class End:
    """An edge of the clothing that can be moved along the body."""
    key: str                        # "sleeve l", "leg r", "hem", "waist", "top l"
    label: str
    line: Line
    f: np.ndarray                   # how far along the line each point is, with the edge at ``length``
    s: np.ndarray
    angle: np.ndarray
    r: np.ndarray
    on: np.ndarray                  # points that belong to this part
    length: float                   # where the edge is
    least: float                    # where it can go up to
    band: float                     # the finished edge: a cuff or a seam that moves with it
    marks: list = field(default_factory=list)       # [(name, place)]
    most: float = 0.0
    fix: np.ndarray | None = None   # by angle: how much the edge's own shape is ahead of its longest point


class Garment:
    """A piece of an item as it is, and what can be changed on it."""

    def __init__(self, item_path: str, roots, piece: int = 0):
        self.item_path, self.roots = item_path, list(roots)
        self._pictures: dict = {}
        self.pieces = design.pieces(item_path)
        if not self.pieces:
            raise CantDo("There is no clothing in this file whose shape could be changed.")
        self.number = min(piece, len(self.pieces) - 1)
        self.piece = self.pieces[self.number]
        self.doc = dazfile.load_json(item_path)
        if design.shell_of(self.doc, self.piece, self.roots) is not None:
            raise CantDo("%s lies on the skin like paint (DAZ Studio calls it a geometry shell), so it has no cut or fit to change. "
                         "The Design tab shows it on the body. On a character that wears it, it comes along with the model." % self.piece.label)
        url = self.piece.geometry_url
        self.dsf_url = url.split("#")[0]
        self.dsf_path = meshview.find(url, self.roots) if self.dsf_url else None
        self.dsf = dazfile.load_json(self.dsf_path) if self.dsf_path else None
        self.geo = meshview._pick((self.dsf or {}).get("geometry_library"), url.partition("#")[2])
        if not self.geo:
            raise CantDo("The file with the shape of this item was not found in the library.")
        self._read()
        self.made_for = _made_for(self.dsf, item_path)
        self.figure = figure_for(self.made_for, self.roots)
        self.bones = dict(self.figure.bones) if self.figure else {}
        self.bones.update(_bones(self.dsf))
        self._parts_of_body()
        self.ends = self._ends()

    # -------------------------------------------------------------- reading
    def _read(self) -> None:
        geo = self.geo
        pos = np.array((geo.get("vertices") or {}).get("values") or [], float).reshape(-1, 3)
        polys = (geo.get("polylist") or {}).get("values") or []
        uv_url = self.piece.uv or geo.get("default_uv_set") or ""
        doc = self.dsf
        if uv_url.split("#")[0] and uv_url.split("#")[0].lower() != self.dsf_url.lower():
            p = meshview.find(uv_url, self.roots)
            doc = dazfile.load_json(p) if p else None
        us = meshview._pick((doc or {}).get("uv_set_library"), uv_url.partition("#")[2])
        uvs = np.array(((us or {}).get("uvs") or {}).get("values") or [], float).reshape(-1, 2)
        if not len(pos) or not polys or len(uvs) < len(pos):
            raise CantDo("The shape of this item can't be read.")
        got = _skin(self.dsf, len(pos), str(self.geo.get("id")))
        if not got:
            raise CantDo("This item does not bend with a figure (it has no bones), so it can't be fitted again.")
        self.joints, skin = got
        other = {(p, v): i for p, v, i in us.get("polygon_vertex_indices") or []}
        face, uv, group, mat, pid = [], [], [], [], []
        for i, p in enumerate(polys):
            c = p[2:]
            u = [other.get((i, v), v) for v in c]
            todo = [range(len(c))] if len(c) in (3, 4) else [(0, k, k + 1) for k in range(1, len(c) - 1)]
            for q in todo:
                face.append([c[k] for k in q] + [-1] * (4 - len(q)))
                uv.append([u[k] for k in q] + [0] * (4 - len(q)))
                group.append(p[0])
                mat.append(p[1])
                pid.append(i)
        n = len(pos)
        src = np.zeros((n, 4), int)
        src[:, 0] = np.arange(n)
        w = np.zeros((n, 4))
        w[:, 0] = 1
        self.cloth = Cloth(pos, np.array(face), uvs[np.array(uv)], np.array(group), np.array(mat), np.array(pid), src, w, skin,
                           np.zeros(n, bool), np.zeros(len(face), int))
        self.surfaces = list((geo.get("polygon_material_groups") or {}).get("values") or ["default"])
        self.polys = len(polys)

    # -------------------------------------------------------------- where arms, legs and body are
    def _bone(self, rx, side):
        return next((n for n in self.bones if (m := rx.match(n)) and m[1].lower() == side), None)

    def _below(self, bone: str) -> list:
        """The columns of the weights of a bone and all bones that hang on it."""
        def hangs(n):
            seen = 0
            while n and seen < 60:
                if n == bone:
                    return True
                n, seen = self.bones[n][2] if n in self.bones else "", seen + 1
            return False
        return [i for i, j in enumerate(self.joints) if hangs(j)]

    def _parts_of_body(self) -> None:
        self.arm, self.leg, self.lines = {}, {}, {}
        n = len(self.cloth.pos)
        for side in "lr":
            for kind, a, b, c, to in (("arm", UPPER_ARM, FOREARM, HAND, self.arm), ("leg", THIGH, SHIN, FOOT, self.leg)):
                names = [self._bone(rx, side) for rx in (a, b, c)]
                cols = self._below(names[0]) if names[0] else []
                to[side] = self.cloth.skin[:, cols].sum(1) if cols else np.zeros(n)
                if all(names):
                    p = [self.bones[x][0] for x in names]
                    if kind == "leg":               # on to the floor
                        p.append(np.array([p[-1][0], min(0.0, p[-1][1] - 1), p[-1][2]]))
                    self.lines[kind + " " + side] = Line(p)
        self.arms = self.arm["l"] + self.arm["r"]
        hip = [self.bones[self._bone(THIGH, s)][0] for s in "lr" if self._bone(THIGH, s)]
        lo, hi = self.cloth.pos.min(0), self.cloth.pos.max(0)
        self.hip = np.mean(hip, 0) if hip else np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
        self.trunk = Line([[self.hip[0], 200, self.hip[2]], [self.hip[0], 0, self.hip[2]]], False)   # downwards
        neck = max((b[0][1] for n_, b in self.bones.items() if re.match(r"^(neck1?|neckLower)$", n_, re.I)), default=self.hip[1] + 55)
        # shares of the way from the hips to the neck
        self.level = {k: self.hip[1] + v * (neck - self.hip[1]) for k, v in
                      (("crotch", -.13), ("hips", .02), ("low hips", .1), ("navel", .28), ("waist", .38), ("ribs", .53), ("chest", .74))}

    def _crossing(self):
        """The lowest place where cloth goes from the left to the right side: the crotch of trousers, the hem of a skirt."""
        x = self.cloth.pos[:, 0] - self.hip[0]
        legs = self.leg["l"] - self.leg["r"]            # wide trouser legs can reach over the middle
        x = np.where(self.leg["l"] + self.leg["r"] > .5, legs, x)
        f = self.cloth.face
        v = np.where(f >= 0, x[f], np.nan)
        k = (np.nanmin(v, 1) < .02) & (np.nanmax(v, 1) > -.02)      # many items have a row of points right in the middle
        return float(self.cloth.middle()[k, 1].min()) if k.any() else None

    def _two_legs(self) -> bool:
        """Very short shorts: the cloth has an opening around each leg, not one around both."""
        c = self.cloth
        y, x = c.pos[:, 1], c.pos[:, 0] - self.hip[0]
        found = set()
        for pts, _uv, _f, _closed in chains(c, np.ones(len(c.face), bool), y < self.level["low hips"] + 6):
            p = x[pts]
            if np.ptp(p) > 6 and y[pts].min() < self.level["crotch"] + 4:
                found |= {"l"} if p.min() > -1 else {"r"} if p.max() < 1 else set()
        return len(found) == 2

    # -------------------------------------------------------------- the edges
    def _ends(self) -> list:
        c, y = self.cloth, self.cloth.pos[:, 1]
        out = []
        for s in "lr":
            line = self.lines.get("arm " + s)
            if line is not None and (self.arm[s] > .5).sum() > 12:
                e = self._end("sleeve " + s, SIDES[s] + " sleeve", line, self.arm[s] > .35)
                if e and e.length - e.least > 1.5:
                    el, wr = self._joint(line, FOREARM, s), self._joint(line, HAND, s)
                    e.marks = [("No sleeve", e.least), ("Short", e.least + .45 * (el - e.least)), ("Elbow", el),
                               ("Three quarters", el + .55 * (wr - el)), ("Long", wr - .5), ("Over the hand", wr + 6)]
                    e.most = wr + 9
                    out.append(e)
        cross = self._crossing()
        legs = {s: self.leg[s] > .35 for s in "lr"}
        self.skirt = False
        low = y[self.arms < .35].min(initial=y.max())               # sleeves can hang lower than the hem
        if cross is None or cross - low > 3 or cross - low > .3 and self.arms.max() < .3 and self._two_legs():
            only = cross is None and self.arms.max() < .3           # socks, stockings, boots
            for s in "lr":
                line = self.lines.get("leg " + s)
                if line is None or (self.leg[s] > .5).sum() < 12:
                    continue
                kn, an = self._joint(line, SHIN, s), self._joint(line, FOOT, s)
                if only:
                    e = self._end("top " + s, SIDES[s] + " top edge", line, self.leg[s] > .02, True)
                    if e:
                        e.marks = [("Ankle", -an + 4), ("Calf", -(kn + an) / 2), ("Below the knee", -kn - 6), ("Over the knee", -kn + 8),
                                   ("Thigh high", -.35 * kn)]
                        e.most, e.least = -.2 * kn, max(e.least, -an)
                        out.append(e)
                    continue
                e = self._end("leg " + s, SIDES[s] + " leg", line, legs[s])
                if e and e.length > e.least:
                    e.marks = [("Hot pants", e.least + 1), ("Short", e.least + .4 * (kn - e.least)), ("Knee", kn), ("Three quarters", kn + .5 * (an - kn)),
                               ("Ankle", an - 3), ("Long", an + 3)]
                    e.most = an + 7
                    out.append(e)
        elif cross is not None:
            self.skirt = cross < self.level["crotch"] - 2
            e = self._end("hem", "Hem", self.trunk, self.arms < .35)
            if e:
                g = lambda k: 200 - self.level[k]
                kn = self.bones[self._bone(SHIN, "l")][0][1] if self._bone(SHIN, "l") else self.hip[1] * .55
                an = self.bones[self._bone(FOOT, "l")][0][1] if self._bone(FOOT, "l") else 8
                e.marks = [("Under the chest", g("ribs")), ("Belly button", g("navel") - 1), ("Hips", g("hips")), ("Over the hips", g("crotch")),
                           ("Mid thigh", 200 - (self.level["crotch"] + kn) / 2), ("Knee", 200 - kn), ("Calf", 200 - (kn + an) / 2),
                           ("Floor", 198.5)]
                e.most = 199
                out.append(e)
        if self.arms.max() < .3 and y.max() < self.level["chest"] and any(k.key.startswith(("leg", "hem")) for k in out):
            up = Line([[self.hip[0], 0, self.hip[2]], [self.hip[0], 200, self.hip[2]]], False)
            e = self._end("waist", "Waistband", up, np.ones(len(y), bool))
            if e:
                e.least = max(self.level["crotch"] + 6, y.min() + 3)
                e.marks = [("Low", self.level["low hips"]), ("Belly button", self.level["navel"]), ("High", self.level["waist"] + 2)]
                e.most = self.level["ribs"]
                out.append(e)
        for e in out:
            e.marks = [(n, v) for n, v in e.marks if e.least - .1 <= v <= e.most]
        return out

    def _joint(self, line, rx, side) -> float:
        return float(line.find(self.bones[self._bone(rx, side)][0][None])[0][0])

    def _end(self, key, label, line, on, back=False) -> End | None:
        """``back``: the edge is at the beginning of the line, and lengths count towards it."""
        s, a, r = line.find(self.cloth.pos)
        if back:
            line = _Back(line)
            s = -s
        if not on.any():
            return None
        c = self.cloth
        # small separate pieces go where their middle is
        lab = self.lab = getattr(self, "lab", None) if getattr(self, "lab", None) is not None else c.pieces()
        # the edge has its own shape, as a shirt tail or a slanted cuff: it is kept
        n = Round.N
        prof = np.full(n, -np.inf)
        ed = c.edges()[:, :2]
        ed = ed[on[ed].all(1) & (s[ed].max(1) > s[on].max() - 20)]
        turn = (a[ed[:, 1]] - a[ed[:, 0]] + np.pi) % (2 * np.pi) - np.pi
        for t in np.linspace(0, 1, 9):                  # also between the points: large faces leave no angle out
            j = np.floor(((a[ed[:, 0]] + t * turn) / (2 * np.pi) % 1.0) * n).astype(int) % n
            np.maximum.at(prof, j, s[ed[:, 0]] * (1 - t) + s[ed[:, 1]] * t)
        top = float(prof.max())
        ok = prof > top - 14
        x = np.arange(n)
        k = np.flatnonzero(ok)
        prof = np.interp(x, np.concatenate([k - n, k, k + n]), np.tile(prof[k], 3))
        for _ in range(4):
            prof = (np.roll(prof, 1) + 2 * prof + np.roll(prof, -1)) / 4
        fix = top - prof
        f = s + _around(fix, a)
        f = _whole(f, lab, c)
        length = float(np.percentile(f[on & (f > f[on].max() - 1)], 50))
        # where this part meets the rest of the item
        F = c.face
        v = np.where(F >= 0, on[F], True)
        w = np.where(F >= 0, on[F], False)
        mixed = ~v.all(1) & w.any(1)
        g = np.where(F >= 0, f[F], -np.inf).max(1)
        g = g[mixed & (g < length - 1)]
        least = float(g.max()) + .5 if len(g) else float(f[on].min()) + 3
        e = End(key, label, line, f, s, a, r, on, length, min(least, length), 2.5, fix=fix)
        e.band = self._band(e)
        slit = self._slit(e)
        if slit > e.band:
            e.band = slit
        return e

    def _slit(self, e: End) -> float:
        """How high a slit in the edge goes, as at the sides of a polo shirt. It moves with the edge as it is. 0: none."""
        c = self.cloth
        deep = 0.0
        for pts, _uv, _f, _closed in chains(c, _faces_on(c, e.on), e.on):
            d = e.length - e.f[pts]
            if d.min() < 1 and 1.5 < d.max() < min(25.0, .6 * (e.length - e.least)):
                deep = max(deep, float(d.max()) + .4)
        return round(deep, 2)

    def _band(self, e: End) -> float:
        """How wide the cuff or the sewn edge is: a surface or a texture piece of its own at the end."""
        c = self.cloth
        F = c.face
        inside = np.where(F >= 0, e.on[F], True).all(1)
        far = c.mean_of(e.f)
        low = np.where(F >= 0, e.f[F], np.inf).min(1)
        tip = inside & (far > e.length - 1.2)
        if not tip.any():
            return 2.5
        if getattr(self, "_isle", None) is None:
            self._isle = _uv_pieces(c)
        for lab in (c.mat, self._isle):
            at = np.isin(lab, np.unique(lab[tip]))
            b = e.length - float(low[inside & at].min())
            if .8 < b < (7 if e.key == "waist" else 13) and b < .6 * (e.length - e.least):
                return round(b + .15, 2)
        return 2.5

    def end(self, key: str) -> End | None:
        return next((e for e in self.ends if e.key == key), None)

    def mesh(self) -> meshview.Mesh:
        return self.cloth.mesh(self.surfaces)

    def pictures(self, mat: int) -> list:
        """The maps of a surface that show what is on the cloth: [(small picture, how much it counts, tiles, offset)]"""
        if mat in self._pictures:
            return self._pictures[mat]
        out = self._pictures[mat] = []
        try:
            chans = design.read_look(self.item_path, self.piece.geometry_id).surfaces.get(self.surfaces[mat]) or {}
        except (CantDo, OSError, ValueError, KeyError):
            return out
        for name, ch in chans.items():
            n = name.lower()
            much = 1.0 if name == design.COLOR or "opacity" in n else .5 if "normal" in n else 0
            p = meshview.find(ch.image, self.roots) if much and ch.image and not ch.layered else None
            if p:
                try:
                    with Image.open(p) as im:
                        im.draft("RGB", (1024, 1024))
                        im = im.convert("RGB").resize((768, 768))
                    out.append((np.asarray(im, np.float32), much, np.array(ch.tiles, float), np.array(ch.offset, float)))
                except (OSError, ValueError):
                    pass
        return out

    # -------------------------------------------------------------- places that can be wider or tighter
    def regions(self) -> list:
        out = []
        c, y = self.cloth, self.cloth.pos[:, 1]
        body = self.arms < .5
        if (y[body] > self.level["ribs"]).sum() > 20 and self.arms.max() > .3 or y.max() > self.level["chest"]:
            out.append(("chest", "Chest"))
        if ((y > self.level["navel"]) & (y < self.level["ribs"]) & body).sum() > 12:
            out.append(("waist", "Waist"))
        if ((y > self.level["crotch"]) & (y < self.level["navel"]) & body).sum() > 12:
            out.append(("hips", "Hips"))
        if any(e.key.startswith("sleeve") for e in self.ends):
            out.append(("sleeves", "Sleeves"))
        if any(e.key.startswith(("leg", "top")) for e in self.ends):
            out.append(("legs", "Legs"))
        if self.skirt:
            out.append(("skirt", "Skirt"))
        return out


class _Back:
    """A Line walked the other way."""

    def __init__(self, line):
        self.line, self.s = line, line.s

    def find(self, p):
        s, a, r = self.line.find(p)
        return -s, a, r

    def place(self, s, a, r):
        return self.line.place(-np.asarray(s), a, r)


def _around(table, angle):
    x = (np.asarray(angle) / (2 * np.pi) % 1.0) * len(table) - .5
    i = np.floor(x).astype(int)
    f = x - i
    return table[i % len(table)] * (1 - f) + table[(i + 1) % len(table)] * f


def _whole(f, lab, c):
    """Buttons and other small pieces are on one side of a cut as a whole."""
    small, inv = small_pieces(lab, c.pos)
    if small.any():
        n = np.maximum(np.bincount(inv), 1)
        mean = np.bincount(inv, f) / n
        f = np.where(small[inv], mean[inv], f)
    return f


def small_pieces(lab, pos):
    _u, inv = np.unique(lab, return_inverse=True)
    lo, hi = np.full((inv.max() + 1, 3), np.inf), np.full((inv.max() + 1, 3), -np.inf)
    np.minimum.at(lo, inv, pos)
    np.maximum.at(hi, inv, pos)
    size = np.linalg.norm(hi - lo, axis=1)
    return (size < SMALL) & (size < .5 * size.max()), inv


def _uv_pieces(c: Cloth) -> np.ndarray:
    """The texture piece every face belongs to: faces that share an edge in the mesh and in the texture."""
    e = c.edges()
    a, b, f, k = e.T
    n = np.where(c.face[f, (k + 1) % 4] < 0, 0, (k + 1) % 4)
    ua, ub = c.uv[f, k], c.uv[f, n]
    turn = a > b
    lo, hi = np.where(turn, b, a), np.where(turn, a, b)
    u0, u1 = np.where(turn[:, None], ub, ua), np.where(turn[:, None], ua, ub)
    key = np.concatenate([np.stack([lo, hi], 1), np.rint(u0 * 1e5).astype(int), np.rint(u1 * 1e5).astype(int)], 1)
    o = np.lexsort(key.T)
    same = (key[o][1:] == key[o][:-1]).all(1)
    x, y = f[o][1:][same], f[o][:-1][same]
    lab = np.arange(len(c.face))
    while True:
        low = np.minimum(lab[x], lab[y])
        new = lab.copy()
        for t in (x, y, lab[x], lab[y]):
            np.minimum.at(new, t, low)
        new = new[new]
        if (new == lab).all():
            return lab
        lab = new


# ------------------------------------------------------------------ what is to be changed
@dataclass
class Shape:
    length: dict = field(default_factory=dict)      # {edge: where it goes, as End.length counts}
    width: dict = field(default_factory=dict)       # {edge: cm more (or less) around the opening, as a radius}
    fit: dict = field(default_factory=dict)         # {region: -1 (skin tight) to 0 (as it is) to 1 (8 cm away)}
    keep_edge: bool = True                          # a cuff or seam moves along; else the cloth is just cut
    parts: list = field(default_factory=list)       # see tailor_parts.py
    piece: int = 0
    pulls: list = field(default_factory=list)       # what was done by hand, see tailor_fix.pull
    guard: bool = True                              # the body stays inside the cloth
    room: float = .15                               # cm between them

    def changed(self) -> bool:
        return bool(self.length or self.parts or self.pulls or any(self.width.values()) or any(self.fit.values()))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def of(cls, d: dict) -> "Shape":
        return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})

    def copy(self) -> "Shape":
        import copy
        return copy.deepcopy(self)


LOOSE = 8.0


class Built:
    """The new mesh, and which bones it needs."""

    def __init__(self, g: Garment):
        self.g = g
        self.cloth = g.cloth.copy()
        self.joints = list(g.joints)
        self.surfaces = list(g.surfaces)
        self.materials: dict = {}                   # {new surface: what it is made of}
        self.longer = False
        self.notes: list = []
        self.unpulled = None                        # where the cloth was before what was done by hand
        self.poked = self.left = 0                  # places where the body came through, before and after
        self.fixed = self.guarded = False           # cloth was moved for that; it is to stay so

    def mesh(self) -> meshview.Mesh:
        return self.cloth.mesh(self.surfaces)

    def figure_skin(self, idx) -> np.ndarray:
        """The figure's own weights at some of its points, in the columns of this item. Bones it lacks are added."""
        fig = self.g.figure
        w = fig.skin[idx].mean(1) if idx.ndim > 1 else fig.skin[idx]
        used = [i for i in range(len(fig.joints)) if w[:, i].max() > .02]
        for i in used:
            if fig.joints[i] not in self.joints:
                self.joints.append(fig.joints[i])
                c = self.cloth
                c.skin = np.concatenate([c.skin, np.zeros((len(c.pos), 1), c.skin.dtype)], 1)
        out = np.zeros((len(idx), len(self.joints)), np.float32)
        for i in used:
            out[:, self.joints.index(fig.joints[i])] = w[:, i]
        return out / np.maximum(out.sum(1, keepdims=True), 1e-6)


def build(g: Garment, shape: Shape) -> Built:
    b = Built(g)
    for key, to in shape.length.items():
        e = g.end(key)
        if e is not None and abs(to - e.length) > .2:
            _set_length(b, e, float(np.clip(to, e.least, e.most)), shape.keep_edge)
    _fit(b, shape)
    if b.cloth.new.any():
        _off_the_skin(b)
    if shape.pulls:
        b.unpulled = b.cloth.pos.copy()
        tailor_fix.pull(b.cloth, shape.pulls)
    if shape.guard:
        _guard(b, shape.room)
    if shape.parts:
        from . import tailor_parts
        tailor_parts.add(b, shape.parts)
    return b


def _guard(b: Built, room: float) -> None:
    """Takes the cloth out of the body it is made on."""
    c, fig = b.cloth, b.g.figure
    b.guarded = True
    if fig is None:
        return
    skin = fig.as_skin()
    bound = tailor_fix.Bound(c.pos, c.tris()[0], skin)
    b.poked = len(tailor_fix.poking(c.pos, bound, skin))
    p, by = tailor_fix.lift(c.pos, bound, skin, room, 8, 12.0, tailor_fix._rigid(c))
    c.new |= by > .005
    c.pos = p
    b.fixed = bool((by > .005).any())
    b.left = len(tailor_fix.poking(p, bound, skin))


def _measure(b: Built, e: End):
    """The numbers of an edge for the mesh as it is now: other edges may have been changed since it was read."""
    c, g = b.cloth, b.g
    s, a, r = e.line.find(c.pos)
    if e.key.startswith("sleeve"):
        on = _sum(b, _cols_below(b, g._bone(UPPER_ARM, e.key[-1]))) > .35
    elif e.key.startswith("leg"):
        on = _sum(b, _cols_below(b, g._bone(THIGH, e.key[-1]))) > .35
    elif e.key.startswith("top"):
        mine, other = (_sum(b, _cols_below(b, g._bone(THIGH, x))) for x in (e.key[-1], "lr".replace(e.key[-1], "")))
        on = (mine > .02) & (mine > other)
    elif e.key == "hem":
        on = _arms(b) < .35
    else:
        on = np.ones(len(s), bool)
    return _whole(s + _around(e.fix, a), c.pieces(), c), s, a, r, on


def _sum(b, cols):
    return b.cloth.skin[:, cols].sum(1) if cols else np.zeros(len(b.cloth.pos))


def _arms(b):
    g = b.g
    names = [g._bone(UPPER_ARM, s) for s in "lr"]
    return _sum(b, sorted({c for n in names if n for c in _cols_below(b, n)}))


def _faces_on(c: Cloth, on) -> np.ndarray:
    return np.where(c.face >= 0, on[c.face], True).all(1)


def _set_length(b: Built, e: End, to: float, keep_edge: bool) -> None:
    c = b.cloth
    f, s, a, r, on = _measure(b, e)
    band = min(e.band, .8 * (e.length - e.least)) if keep_edge else 0.0
    if to < e.length:
        cut = max(to - band, e.least)
        if cut + band >= e.length - .05:
            return
        band_from = e.length - band
        f = split(c, f, _faces_on(c, on), cut)
        on = _grow(on, c)
        if keep_edge:
            f = split(c, f, _faces_on(c, on), band_from)
            on = _grow(on, c)
        far, mine = c.mean_of(f), _faces_on(c, on)
        edge = mine & (far > band_from) if keep_edge else np.zeros(len(mine), bool)
        gone = mine & (far > cut) & ~edge
        if keep_edge:
            _move_edge(b, e, edge, gone, on, f, cut, band_from)
        else:
            _drop(b, gone)
        return
    _lengthen(b, e, f, on, to - e.length, band)


def _grow(on, c):
    """Points made by a cut belong to the part that was cut."""
    return np.concatenate([on, np.ones(len(c.pos) - len(on), bool)])


def _drop(b, faces) -> None:
    b.cloth = b.cloth.take(~faces)


def chains(c: Cloth, faces: np.ndarray, at: np.ndarray) -> list:
    """The open sides of some faces between points ``at``, as chains: [(points, uv of each side's two ends, face of
    each side, closed)] in the direction the faces go."""
    e = c.edges()
    e = e[faces[e[:, 2]]]
    k = np.sort(e[:, :2], 1)
    _u, inv, n = np.unique(k, axis=0, return_inverse=True, return_counts=True)
    e = e[(n[inv.reshape(-1)] == 1) & at[e[:, 0]] & at[e[:, 1]]]
    nxt = {}
    for i, (p, q, _f, _k) in enumerate(e):
        nxt.setdefault(int(p), []).append(i)
    into = set(int(q) for q in e[:, 1])
    left, out = set(range(len(e))), []
    starts = [i for i in range(len(e)) if int(e[i, 0]) not in into] + list(range(len(e)))
    for st in starts:
        if st not in left:
            continue
        run, i = [], st
        while i is not None:
            left.discard(i)
            run.append(i)
            i = next((j for j in nxt.get(int(e[i, 1]), []) if j in left), None)
        r = e[run]
        closed = r[-1, 1] == r[0, 0]
        pts = list(r[:, 0]) + ([] if closed else [r[-1, 1]])
        q = np.where(c.face[r[:, 2], (r[:, 3] + 1) % 4] < 0, 0, (r[:, 3] + 1) % 4)
        out.append((np.array(pts), np.stack([c.uv[r[:, 2], r[:, 3]], c.uv[r[:, 2], q]], 1), r[:, 2], bool(closed)))
    return out


def _move_edge(b: Built, e: End, edge, gone, on, f, cut, band_from) -> None:
    """The finished edge goes up to the cut, takes the size the sleeve has there, and is sewn on."""
    c = b.cloth
    if not edge.any():
        _drop(b, gone)
        return
    s, a, r = e.line.find(c.pos)
    fv = c.face[edge]
    pts = np.unique(fv[fv >= 0])
    stay = ~edge & ~gone
    fs = c.face[stay]
    shared = np.intersect1d(pts, fs[fs >= 0])           # nothing: the cloth between them goes
    on = on & (f > cut - 6)
    size = Round(s[on], a[on], r[on], min(cut, s[on].min()) - 1, e.length + 1)
    fix = _around(e.fix, a[pts])
    up = band_from - cut
    r2 = r[pts] + size.at(cut - fix, a[pts]) - size.at(band_from - fix, a[pts])
    keep = np.setdiff1d(np.arange(len(c.pos)), shared)
    old = c.pos[keep].copy()
    w_old, src_old, sw_old = c.skin[keep], c.src[keep], c.w[keep]
    c.pos[pts] = e.line.place(s[pts] - up + .0, a[pts], np.maximum(r2, .3))
    # there it bends, and changes with morphs, like the cloth that was there
    d, i = Near(old).query(c.pos[pts], 3)
    w = 1 / (d + .1) ** 2
    w /= w.sum(1, keepdims=True)
    c.skin[pts] = (w_old[i] * w[..., None]).sum(1)
    c.src[pts], c.w[pts] = _best(src_old[i].reshape(len(pts), -1), (sw_old[i] * w[..., None]).reshape(len(pts), -1))
    c.new[pts] = True
    cutp = np.abs(f - cut) < 1e-9
    low = np.abs(f - band_from) < 1e-9
    _meet(c, e, np.flatnonzero(cutp), pts[low[pts]], pts, up, f)
    upper, lower = chains(c, stay, cutp), chains(c, edge, low)
    _sew(b, e, upper, lower)
    n = len(c.face) - len(gone)
    _drop(b, np.concatenate([gone, np.zeros(n, bool)]))


def _meet(c: Cloth, e: End, upper, lower, pts, up, f) -> None:
    """Closes the step that folds leave between the cut and the edge that was moved there."""
    if len(upper) < 3 or len(lower) < 3:
        return
    d, i = Near(c.pos[upper]).query(c.pos[lower], 2)
    w = 1 / (d + .05)
    gap = (c.pos[upper][i] * (w / w.sum(1, keepdims=True))[..., None]).sum(1) - c.pos[lower]
    far = np.linalg.norm(gap, axis=1, keepdims=True)
    gap *= np.minimum(1, 3 / np.maximum(far, 1e-9))
    _d, j = Near(c.pos[lower]).query(c.pos[pts], 3)
    v = 1 / (_d + .3) ** 2
    move = (gap[j] * (v / v.sum(1, keepdims=True))[..., None]).sum(1)
    band = max(e.length - (f[lower].min() if len(lower) else e.length), .1)
    c.pos[pts] += move * (1 - .4 * np.clip(_d[:, :1] / band, 0, 1))


def _sew(b: Built, e: End, upper: list, lower: list) -> None:
    """A narrow strip between two open edges with different points."""
    c = b.cloth

    def size(ch):
        return float(np.linalg.norm(np.diff(c.pos[ch[0]], axis=0), axis=1).sum())
    upper = [u for u in upper if len(u[2]) > 2]
    lower = [u for u in lower if len(u[2]) > 2]
    for lo in sorted(lower, key=size, reverse=True):
        mid = c.pos[lo[0]].mean(0)
        best = min((u for u in upper if u[3] == lo[3]), key=lambda u: np.linalg.norm(c.pos[u[0]].mean(0) - mid)
                   + abs(size(u) - size(lo)) * .2, default=None)
        if best is None:
            continue
        upper = [u for u in upper if u is not best]
        _strip(c, best, lo)


def _strip(c: Cloth, up, lo) -> None:
    """``up`` runs one way around, ``lo`` the other."""
    p, uv, fc, closed = up
    q = lo[0][::-1]
    if closed:
        p = np.append(p, p[0])
        i = int(np.argmin(np.linalg.norm(c.pos[q] - c.pos[p[0]], axis=1)))
        q = np.append(np.roll(q, -i), q[i])
    A, B = c.pos[p], c.pos[q]
    n, m = len(p) - 1, len(q) - 1
    face, fuv, of = [], [], []

    def along(i, x):
        """The texture of the upper cloth beside a place, on its side i."""
        d = A[i + 1] - A[i]
        t = float(np.clip((x - A[i]) @ d / max(d @ d, 1e-12), 0, 1))
        return uv[i, 0] * (1 - t) + uv[i, 1] * t
    i = j = 0
    while i < n or j < m:
        k = min(i, n - 1)
        if j == m or (i < n and np.linalg.norm(A[i + 1] - B[j]) <= np.linalg.norm(B[j + 1] - A[i])):
            face.append([p[i + 1], p[i], q[j], -1])
            fuv.append([uv[k, 1], uv[k, 0], along(k, B[j]), (0, 0)])
            i += 1
        else:
            face.append([p[i], q[j], q[j + 1], -1])
            here = uv[k, 0] if i < n else uv[k, 1]
            fuv.append([here, along(k, B[j]), along(k, B[j + 1]), (0, 0)])
            j += 1
        of.append(fc[k])
    of = np.array(of)
    c.add_faces(face, fuv, c.group[of], c.mat[of], c.pid[of])


class _Weave:
    """The texture for cloth that is made from nothing, below an edge with hardly any cloth above it, as very short
    shorts: a plain piece of the cloth, without pockets, seams or holes, forth and back again."""

    def __init__(self, b: Built, e: End, near):
        c, g = b.cloth, b.g
        F = c.face
        small, inv = small_pieces(c.pieces(), c.pos)
        t = c.pos[F[:, :3]]
        nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        size = np.linalg.norm(nrm, axis=1)
        ok = near & ~small[inv[F[:, 0]]] & (size > 1e-4) & (c.part == 0)
        self.ok = ok.sum() > 12
        if not self.ok:
            return
        self.mat = int(np.argmax(np.bincount(c.mat[ok], size[ok])))     # the cloth, not trims and labels
        k = np.flatnonzero(ok & (c.mat == self.mat))
        # what lies "up" and "across" on every face, and the texture for each cm of it
        n = nrm[k] / size[k][:, None]
        _s, _a, _r = e.line.find(t[k].mean(1))
        up = e.line.place(_s - .5, _a, _r) - e.line.place(_s + .5, _a, _r)
        up -= n * (up * n).sum(1, keepdims=True)
        up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-9)
        across = np.cross(up, n)
        mid = t[k].mean(1)
        d = t[k] - mid[:, None]
        A = np.stack([(d * across[:, None]).sum(2), (d * up[:, None]).sum(2), np.ones(d.shape[:2])], 2)
        plane = np.linalg.solve(A, c.uv[k][:, :3])
        isle = _uv_pieces(c)[k]
        images = g.pictures(self.mat)
        rng = np.random.default_rng(1)
        try_ = rng.choice(len(k), min(500, len(k)), False, size[k] / size[k].sum())
        best = None
        maps: dict = {}
        q = np.linspace(-1, 1, 9)
        q = np.stack(np.meshgrid(q, q), 2).reshape(-1, 2)
        for half in (4.0, 3.0, 2.2, 1.5, .9):
            for i in try_:
                M = plane[i]
                uv = q @ (M[:2] * half) + M[2]
                if isle[i] not in maps:
                    maps[isle[i]] = _Isle(c.uv[k[isle == isle[i]]], F[k[isle == isle[i]], 3] >= 0)
                if not maps[isle[i]].holds(uv):
                    continue
                rough = sum(w * _rough(im, uv * til + off) for im, w, til, off in images)
                if best is None or rough + .6 / half < best[0]:
                    best = rough + .6 / half, half, M, k[i]
        if best is None:
            i = int(np.argmax(size[k]))
            best = 0, .5, plane[i], k[i]
        _q, self.half, self.plane, self.face = best

    def dress(self, c: Cloth, faces, x, y) -> None:
        """Gives faces the texture and the surface of the cloth. ``x``, ``y``: cm across and down of each corner."""
        h = self.half
        fold = lambda v: np.abs((v + h) % (4 * h) - 2 * h) - h
        c.uv[faces] = np.stack([fold(x), fold(y), np.ones(x.shape)], 2) @ self.plane
        c.mat[faces], c.group[faces], c.pid[faces] = self.mat, c.group[self.face], c.pid[self.face]


class _Isle:
    """Which places of a texture belong to one piece of cloth."""
    N = 160

    def __init__(self, uv, four):
        t = np.concatenate([uv[:, :3], uv[four][:, [0, 2, 3]]])
        self.lo = t.min((0, 1))
        self.step = max(1e-9, float((t.max((0, 1)) - self.lo).max()) / (self.N - 2))
        self.map = np.zeros((self.N, self.N), bool)
        m = int(np.clip(np.ceil(np.ptp(t, axis=1).max() / self.step * 1.5), 2, 40))
        for i in range(m + 1):
            for j in range(m + 1 - i):
                p = (t[:, 0] * i + t[:, 1] * j + t[:, 2] * (m - i - j)) / m
                q = ((p - self.lo) / self.step).astype(int)
                self.map[q[:, 0], q[:, 1]] = True

    def holds(self, uv) -> bool:
        q = np.floor((uv - self.lo) / self.step).astype(int)
        return bool((q >= 0).all() and (q < self.N).all() and self.map[q[:, 0], q[:, 1]].all())


def _rough(im: np.ndarray, uv) -> float:
    h, w = im.shape[:2]
    x = np.clip(((uv[:, 0] % 1) * w).astype(int), 0, w - 1)
    y = np.clip(((1 - uv[:, 1] % 1) * h).astype(int), 0, h - 1)
    v = im[y, x]
    return float(np.abs(v - np.median(v, 0)).mean() + .5 * np.abs(v - np.median(v, 0)).max()) / 10


def _turn(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def _new_cloth(b: Built, e: End, f, on, more: float) -> bool:
    """Makes an edge longer where there is hardly any cloth to copy: a tube of new cloth from the opening on. False: this
    edge has no opening that goes all around."""
    c = b.cloth
    s, a, r = e.line.find(c.pos)
    loops = []
    hem = e.key == "hem"
    for q in chains(c, np.ones(len(c.face), bool), np.ones(len(on), bool)):
        p = c.pos[q[0]]
        if q[3] and (hem or on[q[0]].mean() > .8) and np.linalg.norm(np.diff(p, axis=0), axis=1).sum() > 12 and np.percentile(f[q[0]], 20) > e.length - 4 and \
                np.ptp(np.unwrap(a[q[0]])) > 4:
            loops.append(q)
    if not loops:
        return False
    loop = max(loops, key=lambda q: r[q[0]].mean())                     # the outer side of a hem
    ring = loop[0]
    # the finished edge above: it becomes cloth like the rest
    mine = _faces_on(c, on)
    trim = max(1.0, min(e.band, 3.5))
    if e.key.startswith("sleeve"):
        near = _sum(b, _cols_below(b, b.g._bone(UPPER_ARM, e.key[-1]))) > .1
    else:
        near = (hem | (c.pos[:, 1] < b.g.level["waist"])) & (_arms(b) < .3)
    weave = _Weave(b, e, _faces_on(c, near) & (c.mean_of(f) < e.length - trim) & (c.mean_of(f) > e.length - (12 if hem else 60)))
    if not weave.ok:
        return False
    if e.key.startswith("leg"):                                         # the crotch hangs on both legs
        mine |= (np.abs(c.middle()[:, 0] - b.g.hip[0]) < 2) & (c.middle()[:, 1] < b.g.level["crotch"])
    tip = np.flatnonzero(mine & (c.mean_of(f) > e.length - 4) & (c.part == 0))
    old = tip[:0] if hem else tip[c.mat[tip] != weave.mat]
    if e.band != 2.5:
        old = np.union1d(old, tip[c.mean_of(f)[tip] > e.length - trim])
    around = max(24, int(np.ceil(2 * np.pi * r[ring].mean() / 1.3)))
    where = {"s": (0, -5, 0), "h": (0, 0, -9)}.get(e.key[0], (-9 if e.key[-1] == "l" else 9, 0, 0))
    seam = float(e.line.find((c.pos[ring].mean(0) + where)[None])[1][0])
    ang = seam + np.arange(around) * 2 * np.pi / around                 # the ends of the pattern meet at the inside
    o = np.argsort(a[ring])
    start = np.interp(ang, a[ring][o], s[ring][o], period=2 * np.pi)
    r0 = np.interp(ang, a[ring][o], r[ring][o], period=2 * np.pi)
    for _ in range(2):
        start = (np.roll(start, 1) + 2 * start + np.roll(start, -1)) / 4
    end = float(np.median(start)) + more
    size = Round(np.repeat(s[ring], 1), a[ring], r[ring], float(s[ring].min()) - 1, float(s[ring].max()) + 1)
    wide = _new_size(b, e, size, float(s[ring].max()), end + 3)
    rows = max(3, int(np.ceil(more / 1.4)))
    _d, like = Near(c.pos[ring]).query(e.line.place(start, ang, r0), 1)
    like = ring[like[:, 0]]
    ids, far = [], []
    high = 0.0
    if len(old):
        o = np.unique(c.face[old][c.face[old] >= 0])
        so, ao, ro = e.line.find(c.pos[o])
        high = float(np.clip(np.max(np.interp(ao, ang, start, period=2 * np.pi) - so), 0, 4))
    end -= .4 * high
    for j in range(rows + 3):
        t = min((j + .6) / (rows - .4), 1.0) if j < rows else 1.0
        sj = start + (end - start) * t
        rj = wide(sj, ang)
        k = float(smooth01((t * more) / 5.0))
        rj = r0 * (1 - k) + rj * k
        if j >= rows:                                                   # the hem is turned in
            sj, rj = sj - (0.05, .5, 1.0)[j - rows], rj - .12
        ids.append(c.add_points(like, e.line.place(sj, ang, np.maximum(rj, .3))))
        far.append(np.full(around, t * more))
    q = np.array(ids)
    p, n = q[:-1], q[1:]
    quads = np.stack([p, np.roll(p, -1, 1), np.roll(n, -1, 1), n], 2).reshape(-1, 4)
    # it faces outwards, also when it hangs on a hem that is folded in
    t = c.pos[quads[:, :3]]
    way = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    mid = c.pos[quads].mean(1)
    ms, ma, mr = e.line.find(mid)
    if ((mid - e.line.place(ms, ma, np.zeros(len(ms)))) * way).sum(1)[:around * (rows - 1)].mean() < 0:
        quads = quads[:, ::-1]
    fc = loop[2]
    if len(old):                                                        # lace or a cuff goes to the new end
        n0 = len(c.pos)
        to = np.full(n0 + 1, -1)
        s2 = so + (end + .4 * high + .05) - np.interp(ao, ang, start, period=2 * np.pi)
        r2 = ro + wide(s2, ao) - np.interp(ao, ang, r0, period=2 * np.pi) + .1
        to[o] = c.add_points(o, e.line.place(s2, ao, np.maximum(r2, .3)))
        ids.append(to[o])
        far.append(np.full(len(o), more))
        c.add_faces(to[c.face[old]], c.uv[old], c.group[old], c.mat[old], c.pid[old])
    m0 = len(c.face)
    c.add_faces(quads, np.zeros((len(quads), 4, 2)), c.group[fc[0]], weave.mat, c.pid[fc[0]])
    first = chains(c, np.arange(len(c.face)) >= m0, np.isin(np.arange(len(c.pos)), q[0]))
    if first:
        _strip(c, loop, first[0])
    faces = np.concatenate([old, np.arange(m0, len(c.face))])
    F = c.face[faces]
    s, a, _r = e.line.find(c.pos)
    R = float(r[ring].mean())
    mid = np.where(F >= 0, a[F] - seam, 0)
    first_ = mid[:, :1] % (2 * np.pi)                                   # near the seam, corners stay on one side of it
    x = first_ + _turn(mid - mid[:, :1])
    m = np.where(F >= 0, x, 0).sum(1) / (F >= 0).sum(1)
    x -= 2 * np.pi * np.floor(m / (2 * np.pi))[:, None]
    weave.dress(c, faces, x * R, np.where(F >= 0, s[F], 0))
    ids, far = np.concatenate(ids), np.concatenate(far)
    _skin_there(b, ids, smooth01(far / 5.0), 4)
    b.longer = True
    return True


def _lengthen(b: Built, e: End, f, on, more: float, band: float) -> None:
    c, g = b.cloth, b.g
    if e.key.startswith(("leg", "sleeve", "hem")) and e.length - max(band, .6) - e.least < 5 and more > 2 and _new_cloth(b, e, f, on, more):
        return
    cut = e.length - max(band, .6)
    room = cut - e.least
    if room < 1.0:                              # nearly no cloth to go on with: some of what is above it too
        room = min(3.0, max(1.0, cut - f[on].min()))
    k = max(1, int(np.ceil(more / (2 * min(room, 22.0)))))
    step = more / (2 * k)
    f = split(c, f, _faces_on(c, on), cut)
    on = _grow(on, c)
    f = split(c, f, _faces_on(c, on), cut - step)
    on = _grow(on, c)
    far, mine = c.mean_of(f), _faces_on(c, on)
    strip = np.flatnonzero(mine & (far < cut) & (far > cut - step))
    small, inv = small_pieces(c.pieces(), c.pos)
    strip = strip[~small[inv[c.face[strip, 0]]]]                       # no second set of buttons
    edge = mine & (far > cut)
    if not len(strip):
        raise CantDo("%s can't be made longer: there is no cloth to go on with." % e.label)
    s, a, r = e.line.find(c.pos)
    fix = _around(e.fix, a)
    F = c.face[strip]
    used = np.unique(F[F >= 0])
    near = on & (f > cut - max(step, 4) - 1)
    size = Round(s[near], a[near], r[near], s[near].min() - 1, cut + 1)
    end = cut + more
    wide = _new_size(b, e, size, cut, end + band + 2)
    top = np.abs(f - cut) < 1e-9                                      # points on the lower cut
    low = np.abs(f - (cut - step)) < 1e-9
    have = np.full(len(c.pos), -1)                                    # the points the next copy begins with
    have[top] = np.flatnonzero(top)
    edge_pts = np.unique(c.face[edge][c.face[edge] >= 0])
    n0 = len(c.pos)
    made, at_f = [], []
    base = [x.copy() for x in (F, c.uv[strip], c.group[strip], c.mat[strip], c.pid[strip])]
    for j in range(2 * k):
        mirrored = j % 2 == 0
        start, stop = (top, low) if mirrored else (low, top)
        nf = cut + j * step + ((cut - f[used]) if mirrored else (f[used] - (cut - step)))
        # places on the first cut are there already
        fresh = used[~start[used]]
        fn = nf[~start[used]]
        s2 = fn - fix[fresh]
        r2 = r[fresh] + wide(s2, a[fresh]) - size.at(s[fresh], a[fresh])
        no = c.add_points(fresh, e.line.place(s2, a[fresh], np.maximum(r2, .3)))
        to = np.full(n0 + 1, -1)
        to[used] = have[used]
        to[fresh] = no
        q, uv = to[base[0]], base[1]
        if mirrored:                                                    # the other way around
            four = base[0][:, 3] >= 0
            q2 = np.where(four[:, None], q[:, ::-1], q[:, [2, 1, 0, 3]])
            uv = np.where(four[:, None, None], uv[:, ::-1], uv[:, [2, 1, 0, 3]])
            q = q2
        c.add_faces(q, uv, *base[2:])
        made.append(no)
        at_f.append(fn)
        have = np.full(n0, -1)
        k2 = stop[used] & ~start[used]
        have[used[k2]] = to[used[k2]]
    # the finished edge goes to the end
    r2 = r[edge_pts] + wide(s[edge_pts] + more, a[edge_pts]) - size.at(cut - fix[edge_pts], a[edge_pts])
    moved = e.line.place(s[edge_pts] + more, a[edge_pts], np.maximum(r2, .3))
    sewn = top[edge_pts] & (have[edge_pts] >= 0)
    loose = top[edge_pts] & ~sewn
    no = c.add_points(edge_pts[loose], moved[loose])
    to = np.arange(len(c.pos) + 1)
    to[-1] = -1
    to[edge_pts[sewn]] = have[edge_pts[sewn]]
    to[edge_pts[loose]] = no
    ef = np.flatnonzero(edge)
    c.face[ef] = to[c.face[ef]]
    free = edge_pts[~top[edge_pts]]
    c.pos[free] = moved[~top[edge_pts]]
    c.new[free] = True
    ids = np.concatenate(made + [free, no])
    fs = np.concatenate(at_f + [f[free] + more, np.full(len(no), end)])
    _skin_there(b, ids, smooth01((fs - cut) / 5.0), 12 if e.key == "hem" else 4)
    b.longer = True


def _new_size(b: Built, e: End, size: Round, cut: float, far: float):
    """How wide added cloth is: tight cloth follows the body on, loose cloth hangs on as it is."""
    g = b.g
    last = lambda a: size.at(cut, a)
    if g.figure is None:
        return lambda s, a: np.where(s > cut, last(a), size.at(s, a))
    fig = g.figure
    s, a, r = e.line.find(fig.pos)
    cols = [i for i, j in enumerate(fig.joints) if _is_below(fig.bones, j, _root_of(g, e))]
    w = fig.skin[:, cols].sum(1) if cols else np.zeros(len(s))
    mine = w > .3 if not e.key.startswith(("hem", "waist")) else w < .3
    mine &= (s > cut - 6) & (s < far + 4)
    if mine.sum() < 20:
        return lambda s, a: last(a)
    body = Round(s[mine], a[mine], r[mine], cut - 4, max(far, cut + 3), most=True)
    if e.key == "hem":
        body.span()
    ang = np.linspace(-np.pi, np.pi, 48, endpoint=False)
    clear = np.maximum(last(ang) - body.at(np.full(48, cut), ang), 0)
    hang = float(smooth01((clear.mean() - .8) / 3.0))

    def wide(s, a):
        there = body.at(s, a)
        gap = np.maximum(last(a) - body.at(np.full(np.shape(s), cut), a), GAP)
        out = hang * last(a) + (1 - hang) * (there + gap)
        out = np.maximum(out, there + GAP)
        k = smooth01((np.asarray(s) - cut) / (8.0 if e.key == "hem" else 3.0))
        return last(a) * (1 - k) + out * k
    return wide


def _root_of(g, e):
    if e.key.startswith("sleeve"):
        return [g._bone(UPPER_ARM, e.key[-1])]
    if e.key.startswith(("leg", "top")):
        return [g._bone(THIGH, e.key[-1])]
    return [g._bone(UPPER_ARM, s) for s in "lr"]


def _is_below(bones, n, roots) -> bool:
    for _ in range(60):
        if n in roots:
            return True
        if n not in bones:
            return False
        n = bones[n][2]
    return False


def _skin_there(b: Built, ids, much, times) -> None:
    """The bone weights of the figure, where the cloth is now."""
    c, g = b.cloth, b.g
    if g.figure is None or not g.figure.joints:
        b.notes.append("The figure of this item was not found, so added cloth bends like the edge it was added to.")
        return
    _d, i = g.figure.near.query(c.pos[ids], 3)
    new = b.figure_skin(i)
    c = b.cloth
    old = c.skin[ids]
    c.skin[ids] = old * (1 - much[:, None]) + new * much[:, None]
    hold = np.ones(len(c.pos), bool)
    hold[ids[much > 0]] = False
    c.skin = c.spread(c.skin, times, hold).astype(np.float32)
    c.skin /= np.maximum(c.skin.sum(1, keepdims=True), 1e-6)


# ------------------------------------------------------------------ wider and tighter
def _shares(b: Built, regions) -> dict:
    """{region: how much each point belongs to it}"""
    g, c = b.g, b.cloth
    y = c.pos[:, 1]
    lv = g.level
    arms = smooth01((_arms(b) - .15) / .6)
    legs = _sum(b, sorted({k for s in "lr" if g._bone(THIGH, s) for k in _cols_below(b, g._bone(THIGH, s))}))
    legs = smooth01((legs - .3) / .6)
    down = smooth01((lv["hips"] + 2 - y) / 10)
    body = 1 - arms
    chest = smooth01((y - lv["waist"]) / (lv["chest"] - lv["waist"]))
    hips = smooth01((lv["waist"] - y) / (lv["waist"] - lv["low hips"]))
    low = down if g.skirt else legs * smooth01((lv["low hips"] - y) / 8)
    out = {"sleeves": arms, "chest": body * chest, "waist": body * np.clip(1 - chest - hips, 0, 1), "hips": body * hips * (1 - low),
           "legs": body * hips * low, "skirt": body * hips * low}
    return {k: c.spread(v, 6) for k, v in out.items() if k in regions}


def _cols_below(b, bone):
    return [i for i, j in enumerate(b.joints) if _is_below(b.g.bones, j, [bone])]


def _fit(b: Built, shape: Shape) -> None:
    g, c = b.g, b.cloth
    fit = {k: float(np.clip(v, -1, 1)) for k, v in shape.fit.items() if abs(v) > .005}
    width = {k: float(v) for k, v in shape.width.items() if abs(v) > .05 and g.end(k)}
    if not fit and not width:
        return
    n = len(c.pos)
    more, less, flare = np.zeros(n), np.zeros(n), np.zeros(n)
    for k, share in _shares(b, fit).items():
        more += share * max(0, fit[k]) * LOOSE
        less += share * max(0, -fit[k])
    if g.arms.max() > .3 or c.pos[:, 1].max() > g.level["chest"]:       # the collar and straps stay where they sit
        top = c.pos[:, 1][_arms(b) < .3].max() if (_arms(b) < .3).any() else c.pos[:, 1].max()
        hold = smooth01((top - 2 - c.pos[:, 1]) / 9)
        hold = np.maximum(hold, smooth01((_arms(b) - .5) / .4))
        more, less = more * hold, less * hold
    for k, v in width.items():
        e = g.end(k)
        f, _s, _a, _r, on = _measure(b, e)
        to = shape.length.get(k, e.length)
        start = max(e.least, to - max(14.0, .7 * (to - e.least)))
        x = np.clip((f - start) / max(1.0, to - start), 0, 1.05)
        flare += np.where(on, x ** 1.6 * v, 0)
    more += np.maximum(flare, 0)
    pull = np.maximum(-flare, 0)
    way, clear = _outwards(b)
    more *= 1 - .75 * smooth01(way[:, 1] / .8)                          # loose cloth lies on the shoulders and hangs below the arm
    gap = GAP + _layers(b, clear)
    room = np.maximum(clear - gap, 0)
    move = more - np.maximum(np.clip(less, 0, .97) * room, np.minimum(pull, .97 * room))
    move = c.spread(move, 5)
    d = way * move[:, None]
    small, inv = small_pieces(c.pieces(), c.pos)
    if small.any():                                                     # a button moves, it does not grow
        cnt = np.maximum(np.bincount(inv), 1)
        mean = np.stack([np.bincount(inv, d[:, k]) / cnt for k in range(3)], 1)
        d = np.where(small[inv][:, None], mean[inv], d)
    c.new |= np.linalg.norm(d, axis=1) > .02
    c.pos = c.pos + d
    if any(e.key.startswith("leg") for e in g.ends):                    # wide legs stay on their own side
        for side, sg in (("l", 1), ("r", -1)):
            on = _sum(b, _cols_below(b, g._bone(THIGH, side))) > .5
            x = (c.pos[:, 0] - g.hip[0]) * sg
            k = on & (x < .3) & (c.pos[:, 1] < g.level["crotch"] - 1) & c.new
            c.pos[k, 0] = g.hip[0] + sg * (.3 + .03 * np.maximum(x[k], -4))


def _layers(b: Built, clear) -> np.ndarray:
    """How far a point is above other cloth at the same place (cm, to half a centimetre): a pocket stays on top of the
    shirt it is sewn on, however tight it gets."""
    c, g = b.cloth, b.g
    if g.figure is None:
        return np.zeros(len(c.pos))
    lab = np.zeros(len(c.pos), int)                                     # a pocket has a texture piece of its own
    isle = _uv_pieces(c)
    for k in range(4):
        ok = c.face[:, k] >= 0
        lab[c.face[ok, k]] = isle[ok]
    v = np.floor((c.pos - c.pos.min(0)) / .4).astype(np.int64)          # the lowest point of every bit of cloth is enough
    order = np.argsort(clear, kind="stable")
    key = np.concatenate([v, lab[:, None]], 1)[order]
    few = order[np.unique(key, axis=0, return_index=True)[1]]
    d, i = Near(c.pos[few]).query(c.pos, 24)
    i = few[i]
    other = (lab[i] != lab[:, None]) & (d < 2.5)
    under = np.where(other & (clear[i] < clear[:, None]), clear[i], np.inf).min(1)
    return c.spread(np.where(np.isfinite(under), np.clip(clear - under, .12, .5), 0), 2)


def _outwards(b: Built):
    """(the way out of the body at every point, evened out; how far each is above the skin)"""
    c, g = b.cloth, b.g
    if g.figure is not None:
        _p, n, clear, _i = g.figure.above(c.pos)
        way = c.spread(n, 14)
        way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
        return way, clear
    way, clear = np.zeros_like(c.pos), np.full(len(c.pos), 2.0)
    line = g.trunk
    s, a, r = line.find(c.pos)
    way = line.place(s, a, r + 1) - line.place(s, a, r)
    for kind, w in (("arm", _arms(b)),):
        for side in "lr":
            li = g.lines.get("%s %s" % (kind, side))
            if li is None:
                continue
            s, a, r = li.find(c.pos)
            k = _sum(b, _cols_below(b, g._bone(UPPER_ARM, side)))[:, None]
            way = way * (1 - k) + (li.place(s, a, r + 1) - li.place(s, a, r)) * k
    return way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9), clear


def _off_the_skin(b: Built) -> None:
    """Cloth that was moved must not go through the skin. What was that close before may stay so."""
    g, c = b.g, b.cloth
    if g.figure is None:
        return
    before = getattr(g, "_clear", None)
    if before is None:
        before = g._clear = g.figure.above(g.cloth.pos)[2]
    for _ in range(3):
        k = np.flatnonzero(c.new)
        _p, n, clear, _i = g.figure.above(c.pos[k])
        want = np.minimum(GAP, np.maximum((before[c.src[k]] * c.w[k]).sum(1), .08))
        push = np.zeros((len(c.pos), 3))
        push[k] = n * np.where(clear > -6, np.maximum(want - clear, 0), 0)[:, None]
        if np.abs(push).max() < .02:
            break
        soft = c.spread(push, 2)
        push = np.where(np.linalg.norm(push, axis=1, keepdims=True) > np.linalg.norm(soft, axis=1, keepdims=True), push, soft)
        c.pos[k] += push[k]


# ------------------------------------------------------------------ trying it in a pose
# {pose: [(which bone, degrees about x, y, z)]}; the first letter is the side, x turns forwards and z sideways
POSES = {
    "As it is": [],
    "Arms down": [("l", UPPER_ARM, 0, 0, -35), ("r", UPPER_ARM, 0, 0, 35)],
    "Arms up": [("l", UPPER_ARM, 0, 0, 95), ("r", UPPER_ARM, 0, 0, -95)],
    "Elbows bent": [("l", UPPER_ARM, 0, 0, -25), ("r", UPPER_ARM, 0, 0, 25), ("l", FOREARM, -80, -20, 0), ("r", FOREARM, -80, 20, 0)],
    "Walking": [("l", THIGH, -32, 0, 0), ("r", THIGH, 22, 0, 0), ("l", SHIN, 12, 0, 0), ("r", SHIN, 28, 0, 0),
                ("l", UPPER_ARM, 28, 0, -32), ("r", UPPER_ARM, -28, 0, 32), ("l", FOREARM, -18, 0, 0), ("r", FOREARM, -28, 0, 0)],
    # who sits down tilts the pelvis, too: with the thighs alone the skin folds hard at the hips
    "Sitting": [("", PELVIS, -20, 0, 0), ("l", THIGH, -65, 0, 3), ("r", THIGH, -65, 0, -3), ("l", SHIN, 85, 0, 0), ("r", SHIN, 85, 0, 0),
                ("l", UPPER_ARM, -15, 0, -30), ("r", UPPER_ARM, -15, 0, 30), ("l", FOREARM, -45, 0, 0), ("r", FOREARM, -45, 0, 0)]}


def moves(pose) -> bool:
    """``pose``: the name of one of POSES, or a stance.Stance"""
    return bool(POSES.get(pose)) if isinstance(pose, str) else True


def turns(bones: dict, pose) -> dict:
    """{bone: its matrix} for a pose, {} when nothing moves"""
    if not isinstance(pose, str):
        return pose.turns(bones)
    todo = {}
    for side, rx, *deg in POSES.get(pose) or []:
        n = next((n for n in bones if (m := rx.match(n)) and (not side or m[1].lower() == side)), None)
        if n:
            todo[n] = deg
    if not todo:
        return {}
    made: dict = {}

    def matrix(n):
        if n not in bones:
            return np.eye(4)
        if n not in made:
            m = matrix(bones[n][2])
            if n in todo:
                x, y, z = np.radians(todo[n])
                rx = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
                ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
                rz = np.array([[np.cos(z), -np.sin(z), 0], [np.sin(z), np.cos(z), 0], [0, 0, 1]])
                t, c = np.eye(4), bones[n][0]
                t[:3, :3] = rx @ ry @ rz
                t[:3, 3] = c - t[:3, :3] @ c
                m = m @ t
            made[n] = m
        return made[n]
    return {n: matrix(n) for n in bones}


def posed(g: Garment, pos, skin, joints, pose, bones: dict | None = None) -> np.ndarray:
    """Where points go when the figure takes a pose. A rough stand-in for DAZ Studio, to see whether cloth follows."""
    made = turns(bones or g.bones, pose)
    if not made:
        return pos
    if g.figure is not None and g.figure.mix > 0:               # like the skin below it
        m = bending.blend(made, joints, skin / np.maximum(skin.sum(1, keepdims=True), 1e-6), g.figure.mix)
        some = skin.sum(1) > 1e-6
        return np.where(some[:, None], np.einsum("nij,nj->ni", m[:, :, :3], pos) + m[:, :, 3], pos)
    p = np.concatenate([pos, np.ones((len(pos), 1))], 1)
    out, all_ = np.zeros((len(pos), 3)), np.zeros(len(pos))
    for i, j in enumerate(joints):
        w = skin[:, i]
        k = w > 0
        if k.any():
            out[k] += w[k, None] * (p[k] @ made.get(j, np.eye(4)).T)[:, :3]
            all_[k] += w[k]
    return np.where(all_[:, None] > 1e-6, out / np.maximum(all_, 1e-6)[:, None], pos)
