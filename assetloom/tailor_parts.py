"""Things that are sewn on clothing: a zipper or buttons (which can stand open), pockets, cords. Made for tailor.py.

A part is a dict. {"kind": "zipper" | "buttons" | "opening", "from": 0 to 1 (its lower end, as a share of the front),
"to": its upper end, "open": 0 to 1 (how far down it is open), "wide": 0 to 1 (how far apart), "back": bool},
{"kind": "pocket", "shape": "patch" | "pointed" | "kangaroo" | "cargo", "at": (x, y, z), "facing": (x, y, z), "width": cm,
"height": cm, "pair": bool}, {"kind": "cord", "length": cm}. "color" and "metal" are colours as "#rrggbb"."""
from __future__ import annotations

import numpy as np

from . import meshview
from .tailor import Near, Round, _arms, _off_the_skin, smooth01, split

FRONT = ("zipper", "buttons", "opening")
NAMES = {"zipper": "Zipper", "buttons": "Buttons", "opening": "Open front", "pocket": "Pocket", "cord": "Cord"}
POCKETS = (("Patch", "patch"), ("Pointed", "pointed"), ("Kangaroo", "kangaroo"), ("Cargo", "cargo"))
SIZES = {"patch": (11, 12.5), "pointed": (10.5, 12.5), "kangaroo": (30, 19), "cargo": (15, 18)}
PITCH = .34                         # cm from tooth to tooth


def add(b, parts: list) -> None:
    front = next((p for p in parts if p.get("kind") in FRONT), None)
    number = 0
    # pockets first: a hand pocket over the whole front is parted by the zipper like the cloth
    for p in parts:
        number += 1
        if p.get("kind") == "pocket":
            _pocket(b, p, number)
    if front is not None:
        _front(b, front, parts.index(front) + 1)
    for i, p in enumerate(parts, 1):
        if p.get("kind") == "cord":
            _cord(b, p, i)


def _color(p, key, usual):
    v = str(p.get(key) or usual).lstrip("#")
    return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _surface(b, name, color, metal=0.0, rough=.5) -> int:
    n, base = 1, name
    while name in b.surfaces and b.materials.get(name, {}).get("color") != color:
        n += 1
        name = "%s %d" % (base, n)
    if name not in b.surfaces:
        b.surfaces.append(name)
        b.materials[name] = {"color": color, "metal": metal, "rough": rough}
    return b.surfaces.index(name)


class _Solids:
    """Collects small bodies; each hangs on one point of the cloth, so it bends as a whole."""

    def __init__(self, b, part):
        self.b, self.part = b, part
        self.pos, self.like, self.lots = [], [], []
        self.n = 0

    def put(self, pos, face, mat, like, uv=None):
        pos, face = np.asarray(pos, float), np.asarray(face, int)
        self.pos.append(pos)
        self.like.append(np.broadcast_to(like, len(pos)))
        f = np.where(face >= 0, face + self.n, -1)
        if uv is None:
            lo, hi = pos.min(0), pos.max(0)
            uv = ((pos - lo) / np.maximum(hi - lo, 1e-6))[:, :2]
        self.lots.append((f, np.where(face[..., None] >= 0, np.asarray(uv)[face], 0), mat))
        self.n += len(pos)

    def box(self, mid, ax, ay, az, size, mat, like, taper=1.0):
        s = np.array([[x, y, z] for z in (-1, 1) for y in (-1, 1) for x in (-1, 1)]) * .5
        s[s[:, 2] > 0, :2] *= taper
        p = mid + (s * size) @ np.stack([ax, ay, az])
        f = np.array([[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]])
        self.put(p, f if np.linalg.det(np.stack([ax, ay, az])) > 0 else f[:, ::-1], mat, like)

    def lathe(self, mid, ax, ay, az, profile, mat, like, sides=16):
        t = np.arange(sides) / sides * 2 * np.pi
        ring = np.cos(t)[:, None] * ax + np.sin(t)[:, None] * ay
        p = np.concatenate([mid + ring * r + az * h for r, h in profile] + [[mid + az * profile[-1][1]]])
        i, j = np.arange(sides), (np.arange(sides) + 1) % sides
        f = [np.stack([i + k * sides, j + k * sides, j + (k + 1) * sides, i + (k + 1) * sides], 1) for k in range(len(profile) - 1)]
        last = (len(profile) - 1) * sides
        f.append(np.stack([i + last, j + last, np.full(sides, len(p) - 1), np.full(sides, -1)], 1))
        f = np.concatenate(f)
        if np.linalg.det(np.stack([ax, ay, az])) < 0:
            q = f[:, 3] >= 0
            f = np.where(q[:, None], f[:, ::-1], f[:, [2, 1, 0, 3]])
        self.put(p, f, mat, like)

    def done(self):
        if not self.pos:
            return
        c = self.b.cloth
        no = c.add_points(np.concatenate(self.like), np.concatenate(self.pos))
        for f, uv, mat in self.lots:
            c.add_faces(np.where(f >= 0, no[0] + f, -1), uv, 0, mat, -1, self.part)


# ------------------------------------------------------------------ the front
def front_range(b, back=False):
    """(lowest, highest) place of the middle of the front (or back) of the cloth, or None"""
    g, c = b.g, b.cloth
    _s, a, _r = g.trunk.find(c.pos)
    x = c.pos[:, 0] - g.hip[0]
    away = np.abs((a - (np.pi if back else 0) + np.pi) % (2 * np.pi) - np.pi)
    f = c.face
    ok = np.where(f >= 0, (away < 1.0)[f], True).all(1) & (c.part == 0)
    v = np.where(f >= 0, x[f], np.nan)
    ok &= (np.nanmin(v, 1) <= 0) & (np.nanmax(v, 1) >= 0)
    if not ok.any():
        return None
    y = c.pos[f[ok][f[ok] >= 0], 1]
    return float(y.min()), float(y.max())


def _front(b, p, number) -> None:
    g, c = b.g, b.cloth
    back = bool(p.get("back"))
    rng = front_range(b, back)
    if rng is None or rng[1] - rng[0] < 4:
        b.notes.append("There is no closed front where a zipper or buttons could go.")
        return
    lo, hi = rng
    y0 = lo + float(np.clip(p.get("from", 0), 0, .95)) * (hi - lo)
    y1 = lo + float(np.clip(p.get("to", 1), 0, 1)) * (hi - lo)
    if y1 - y0 < 3:
        y0 = max(lo, y1 - 3)
    y_open = y1 - float(np.clip(p.get("open", 0), 0, 1)) * (y1 - y0)
    if y1 < hi - 1.5:                               # in the middle of the cloth it can be there, but not stand open
        y_open = y1
    if p["kind"] == "opening" and y_open >= y1 - .2:
        return
    sg = -1.0 if back else 1.0
    _s, a, _r = g.trunk.find(c.pos)
    turn = np.pi if back else 0.0
    away = np.abs((a - turn + np.pi) % (2 * np.pi) - np.pi)
    x = c.pos[:, 0] - g.hip[0]
    near = np.where(c.face >= 0, (away < 1.05)[c.face], True).all(1)
    my = c.middle()[:, 1]
    x = split(c, x, near & (my > y0 - 2) & (my < y1 + 3), 0.0)
    _s, a, _r = g.trunk.find(c.pos)
    away = np.abs((a - turn + np.pi) % (2 * np.pi) - np.pi)
    line = np.flatnonzero((np.abs(x) < 1e-9) & (away < 1.05) & (c.pos[:, 1] > y0 - .3) & (c.pos[:, 1] < y1 + .3))
    if len(line) < 3:
        b.notes.append("The front of this item can't be opened.")
        return
    c.pos[line, 0] = g.hip[0]
    # the outer layer of the cloth, from below to above
    y, z = c.pos[line, 1], c.pos[line, 2] * sg
    cell = np.floor((y - y.min()) / .7).astype(int)
    best = np.full(cell.max() + 1, -np.inf)
    np.maximum.at(best, cell, z)
    out = line[z > best[cell] - .12]
    out = out[np.argsort(c.pos[out, 1])]
    if p["kind"] != "opening":
        for k in range(1, len(out)):                # nothing folds back
            if c.pos[out[k], 2] * sg < c.pos[out[k - 1], 2] * sg - 6:
                out = out[:k]
                break
    other = np.arange(len(c.pos))
    parted = line[c.pos[line, 1] > y_open + .05]
    if y_open <= y0 + .3 and y0 <= lo + .5:
        parted = line
    if len(parted):
        # the side of a face is where its middle is
        no = c.add_points(parted, c.pos[parted])
        other = np.append(other, no)
        other[parted] = no
        x = np.append(x, x[parted])
        right = c.mean_of(c.pos)[:, 0] < g.hip[0]
        fr = c.face.copy()
        k = right[:, None] & (fr >= 0)
        c.face[k] = other[fr[k]]
        sign = np.where(x > 0, 1.0, -1.0)
        sign[line] = 1.0
        sign[no] = -1.0
        _part_them(b, p, sign, turn, y_open, y1, y0)
    if p["kind"] == "zipper":
        _zipper(b, p, number, out, other[out], sg, y_open, len(parted) > 0)
    elif p["kind"] == "buttons":
        _buttons(b, p, number, out, sg, y0, y1)


def _part_them(b, p, sign, turn, y_open, y1, y0) -> None:
    g, c = b.g, b.cloth
    wide = float(np.clip(p.get("wide", .35), 0, 1)) * 1.15
    s, a, r = g.trunk.find(c.pos)
    rel = (a - turn + np.pi) % (2 * np.pi) - np.pi
    up = np.clip((c.pos[:, 1] - y_open) / max(4.0, y1 - y_open), 0, 1)
    up = up ** .75 if y_open > y0 + 1 else .55 + .45 * up
    body = 1 - smooth01((_arms(b) - .1) / .5)
    # which way around is which side, as the line counts its angles
    probe = g.trunk.find(np.array([[g.hip[0] + 5, 100, g.hip[2] + (-9 if turn else 9)]]))[1][0]
    way = np.sign((probe - turn + np.pi) % (2 * np.pi) - np.pi)
    d = sign * way * wide * up * (1 - smooth01(np.abs(rel) / 2.0)) * body
    r2 = r
    if g.figure is not None:                        # it slides along the body
        fs, fa, fr = g.trunk.find(g.figure.pos)
        cols = [i for i, j in enumerate(g.figure.joints) if j not in _arm_bones(g)]
        k = (g.figure.skin[:, cols].sum(1) > .6) & (fs > s.min() - 4) & (fs < s.max() + 4)
        if k.sum() > 20:
            size = Round(fs[k], fa[k], fr[k], s.min() - 2, s.max() + 2, most=True)
            r2 = r + size.at(s, a + d) - size.at(s, a)
    k = np.abs(d) > 1e-4
    c.pos[k] = g.trunk.place(s[k], a[k] + d[k], r2[k] + .25 * up[k] * (1 - smooth01(np.abs(rel[k]) / 1.2)))
    c.new |= k
    _off_the_skin(b)


def _arm_bones(g):
    from .tailor import UPPER_ARM, _is_below
    roots = [g._bone(UPPER_ARM, s) for s in "lr"]
    return {j for j in (g.figure.joints if g.figure else g.joints) if _is_below(g.bones, j, roots)}


def _track(c, ids, side, sg, step):
    """Places along an edge of the cloth: (place, along, inwards, out, the cloth's point there)"""
    p = c.pos[ids]
    nor = _soft(c.normals()[ids], 3)
    nor[:, 2] = np.where(nor[:, 2] * sg < .15, .15 * sg, nor[:, 2])
    d = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    keep = np.append(True, np.diff(d) > 1e-6)
    p, nor, d, ids = p[keep], nor[keep], d[keep], ids[keep]
    s = np.arange(0, d[-1], step)
    q = np.stack([np.interp(s, d, _soft(p, 2)[:, k]) for k in range(3)], 1)
    n = np.stack([np.interp(s, d, nor[:, k]) for k in range(3)], 1)
    t = np.gradient(_soft(q, 3), axis=0) if len(q) > 1 else np.array([[0, 1.0, 0]])
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    n -= t * (n * t).sum(1, keepdims=True)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    w = np.cross(t, n)
    w *= np.sign((w[:, 0] * side))[:, None] + (w[:, 0] == 0)[:, None]
    return q, t, w, n, ids[np.clip(np.searchsorted(d, s), 0, len(ids) - 1)]


def _soft(v, times):
    v = np.asarray(v, float).copy()
    for _ in range(times):
        if len(v) > 2:
            v[1:-1] = (v[:-2] + 2 * v[1:-1] + v[2:]) / 4
    return v


TAPE = ((-.02, .10), (.0, .17), (.6, .19), (1.15, .16), (1.22, .02))


def _zipper(b, p, number, left, right, sg, y_open, parted) -> None:
    c = b.cloth
    tape = _surface(b, "Zipper Tape", _color(p, "color", "#1c1c1f"), 0, .8)
    metal = _surface(b, "Zipper Metal", _color(p, "metal", "#c9ccd1"), 1, .28)
    so = _Solids(b, number)
    at = None
    for side, ids in ((1.0, left), (-1.0, right)):
        q, t, w, n, like = _track(c, ids, side, sg, PITCH)
        rows = np.arange(0, len(q), 3)
        if rows[-1] != len(q) - 1:
            rows = np.append(rows, len(q) - 1)
        k = len(TAPE)
        pos = np.concatenate([q[rows] + w[rows] * x + n[rows] * h for x, h in TAPE])
        m = len(rows)
        i = np.arange(m - 1)
        f = np.concatenate([np.stack([i + j * m, i + (j + 1) * m, i + 1 + (j + 1) * m, i + 1 + j * m], 1) for j in range(k - 1)])
        a = pos[f[m]]
        if np.cross(a[1] - a[0], a[2] - a[0]) @ n[0] < 0:
            f = f[:, ::-1]
        so.put(pos, f, tape, np.tile(like[rows], k))
        for i in range(0 if side > 0 else 1, len(q) - 1):
            mid = q[i] + (t[i] * PITCH / 2 if side > 0 else 0) + w[i] * .1 + n[i] * .27
            so.box(mid, w[i], t[i], n[i], (.42, PITCH * .52, .17), metal, like[i], .8)
        for i in (0, len(q) - 1):                   # the stops at both ends
            so.box(q[i] + w[i] * .14 + n[i] * .27, w[i], t[i], n[i], (.34, .5, .26), metal, like[i], .85)
        if side > 0:
            i = int(np.clip(np.searchsorted(q[:, 1], y_open), 1, len(q) - 2))
            at = q[i], t[i], w[i], n[i], like[i]
    q, t, w, n, like = at
    if parted:
        q = q - w * .1
    so.box(q + n * .36, w, t, n, (.85, 1.15, .42), metal, like, .82)
    so.box(q + n * .62 + t * .1, w, t, n, (.26, .7, .2), metal, like, .7)
    down = -t + n * .10
    down /= np.linalg.norm(down)
    out = np.cross(w, down)
    out *= np.sign(out @ n)
    so.box(q + n * .72 + down * .55, w, down, out, (.36, .9, .08), metal, like)
    so.box(q + n * .74 + down * 1.75, w, down, out, (.56, 1.6, .11), metal, like, .9)
    so.done()


def _buttons(b, p, number, ids, sg, y0, y1) -> None:
    c = b.cloth
    face = _surface(b, "Buttons", _color(p, "color", "#e9e4d8"), 0, .3)
    thread = _surface(b, "Button Thread", _color(p, "metal", "#55504a"), 0, .8)
    q, t, w, n, like = _track(c, ids, 1.0, sg, .25)
    n_ = max(2, int(p.get("count") or round(len(q) * .25 / 9) + 1))
    r = float(p.get("size") or 1.2) / 2
    so = _Solids(b, number)
    for i in np.linspace(min(6, len(q) - 1), max(0, len(q) - 7), n_).round().astype(int):
        mid = q[i] + w[i] * .75 + n[i] * .06
        h = r * .32
        so.lathe(mid, w[i], t[i], n[i], [(r * .8, 0), (r, h * .35), (r, h * .75), (r * .86, h), (r * .66, h), (r * .6, h * .7), (r * .2, h * .7)],
                 face, like[i])
        for a in (1, -1):
            d = (w[i] + a * t[i]) / 2 ** .5
            so.box(mid + n[i] * h * .85, d, np.cross(n[i], d), n[i], (r * .62, r * .13, h * .3), thread, like[i])
    so.done()


# ------------------------------------------------------------------ pockets
def _outline(shape, v):
    """Half of the width at a height, both from 0 (below) to 1."""
    if shape == "pointed":
        return np.minimum(1.0, .35 + v * 3.2) * .5
    if shape == "kangaroo":
        return np.where(v < .38, 1.0, 1.0 - .42 * smooth01((v - .38) / .55)) * .5
    return np.minimum(1.0, .86 + v * 1.6) * .5


def usual_pocket(g, shape: str) -> dict:
    """Where such a pocket goes on this item."""
    mesh = g.mesh()
    w, h = SIZES[shape]
    lv = g.level
    top = g.cloth.pos[:, 1].max() > lv["chest"]
    if shape == "kangaroo":
        x, y = 0.0, max(lv["hips"] + 6, (g.cloth.pos[g.arms < .3, 1].min() if (g.arms < .3).any() else 0) + h / 2 + 5)
    elif top:
        x, y = 8.5, lv["chest"] - 6
    elif shape == "cargo":
        x, y = 30.0, lv["crotch"] - 14
    else:
        x, y = 9.0, lv["hips"] - 1
    back = not top and shape != "cargo"
    o, d = np.array([g.hip[0] + x, y, g.hip[2] + (-60 if back else 60)]), np.array([0, 0, 1.0 if back else -1.0])
    if shape == "cargo" and not top:                # on the outer side of the leg
        o, d = np.array([g.hip[0] + 70, y, g.hip[2]]), np.array([-1.0, 0, 0])
    hit = meshview.hit(mesh, o, d)
    if hit is None:
        lo, hi = mesh.box()
        o[1] = (lo[1] + hi[1]) / 2
        o[0] = min(o[0], hi[0] * .4) if d[0] == 0 else o[0]
        hit = meshview.hit(mesh, o, d)
    at = hit[0] if hit else o
    f = mesh.face[hit[1]] if hit else -d
    f = f - [0, f[1] * .8, 0]
    f = f / max(np.linalg.norm(f), 1e-9)
    for _ in range(8):                              # small clothes get small pockets
        if hit is None or fits(mesh, at, f, shape, w, h):
            break
        w, h = w * .88, h * .88
    return {"kind": "pocket", "shape": shape, "at": [float(v) for v in at], "facing": [float(v) for v in f],
            "width": float(w), "height": float(h), "pair": shape != "kangaroo"}


def fits(mesh, at, facing, shape, w, h) -> bool:
    """Is there cloth under all of a pocket's edge?"""
    from .design import up_and_right
    right, up, out = up_and_right(facing)
    for v in np.linspace(0, 1, 5):
        for u in (-1, 1):
            o = np.asarray(at, float) + right * u * float(_outline(shape, np.array(v))) * w + up * (v - .5) * h
            got = meshview.hit(mesh, o + out * 14, -out)
            if got is None or np.linalg.norm(got[0] - o) > 9:
                return False
    return True


def _pocket(b, p, number) -> None:
    from .design import up_and_right
    g = b.g
    todo = [(np.array(p["at"], float), np.array(p["facing"], float))]
    if p.get("pair") and abs(todo[0][0][0] - g.hip[0]) > float(p["width"]) / 2:
        at, fa = todo[0]
        todo.append((np.array([2 * g.hip[0] - at[0], *at[1:]]), fa * [-1, 1, 1]))
    c = b.cloth
    mesh = b.mesh()
    from_face = c.tris()[2]
    near = Near(c.pos)
    nx, ny = max(6, int(p["width"] / 1.6)), max(6, int(p["height"] / 1.6))
    v = np.linspace(0, 1, ny + 1)
    half = _outline(p.get("shape"), v)
    flap = p.get("shape") == "cargo"
    for at, facing in todo:
        right, up, out = up_and_right(facing)
        c = b.cloth
        rows, uv, tri = [], [], []
        ok = True
        for j in range(ny + 1):
            for i in range(nx + 1):
                u = (i / nx * 2 - 1) * half[j]
                o = at + right * u * p["width"] + up * (v[j] - .5) * p["height"]
                h = meshview.hit(mesh, o + out * 14, -out)
                if h is None or np.linalg.norm(h[0] - o) > 12:
                    ok = False
                    break
                rows.append((h[0], mesh.normal[mesh.tri[h[1]]].T @ h[2]))
                uv.append((mesh.uv[h[1]] * h[2][:, None]).sum(0))
                tri.append(h[1])
            if not ok:
                break
        if not ok:
            b.notes.append("A pocket reaches over the edge of the cloth and was left out. Move it or make it smaller.")
            continue
        P = np.array([r[0] for r in rows])
        N = np.array([r[1] for r in rows])
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
        ids = np.arange((ny + 1) * (nx + 1)).reshape(ny + 1, nx + 1)
        i, j = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1))
        rim = ((i == 0) | (i == nx) | (j == 0)).ravel()
        lift = np.where(rim, .03, .26)
        lift[ids[-1]] = .30
        lift[ids[-1, [0, -1]]] = .05
        pos = P + N * lift[:, None]
        q = np.stack([ids[:-1, :-1], ids[:-1, 1:], ids[1:, 1:], ids[1:, :-1]], -1).reshape(-1, 4)
        uv, tri = np.array(uv), np.array(tri)
        quv = uv[q]
        wide = np.ptp(quv, axis=1).max(1)
        usual = np.median(wide)
        torn = wide > 4 * usual + 1e-9             # over a seam of the texture: cloth from beside it
        if torn.any():
            step = np.array([[0, 0], [1, 0], [1, 1], [0, 1]]) * usual
            quv[torn] = quv[torn][:, :1] + step
        ft = from_face[tri[q[:, 0]]]
        # the upper edge is turned in, so that the pocket has a thickness
        inner = pos[ids[-1]] - N[ids[-1]] * .2 - up * .6
        pos = np.concatenate([pos, inner])
        k = len(ids.ravel()) + np.arange(nx + 1)
        top = np.stack([ids[-1, :-1], ids[-1, 1:], k[1:], k[:-1]], 1)
        lots = [(q, quv, ft), (top, np.repeat(uv[ids[-1, :-1]][:, None], 4, 1), from_face[tri[ids[-1, :-1]]])]
        if flap:
            r1, r2 = ids[-1], ids[max(0, ny - max(2, ny // 3))]
            n0 = len(pos)
            fl = np.concatenate([P[r1] + N[r1] * .12 + up * .5, P[r1] + N[r1] * .55 + up * .3,
                                 P[r2] + N[r2] * .55, P[r2] + N[r2] * .4 - up * .1])
            pos = np.concatenate([pos, fl])
            m = nx + 1
            a = np.arange(nx)
            fq = np.concatenate([np.stack([a + (z + 1) * m, a + 1 + (z + 1) * m, a + 1 + z * m, a + z * m], 1) for z in range(3)]) + n0
            fuv = np.concatenate([uv[r1], uv[r1], uv[r2], uv[r2]])[fq - n0]
            bad = np.ptp(fuv, axis=1).max(1) > 8 * usual * max(1, ny // 3)
            fuv[bad] = fuv[bad][:, :1]
            lots.append((fq, fuv, from_face[np.tile(tri[r1[:-1]], 3)]))
        _stitches(b, number, mesh, near, at, facing, p)
        c = b.cloth
        like = near.query(pos)[1][:, 0]
        no = c.add_points(like, pos)
        for q_, uv_, ft_ in lots:
            c.add_faces(q_ + no[0], uv_, c.group[ft_], c.mat[ft_], -1, number)


def _stitches(b, number, mesh, near, at, facing, p) -> None:
    """The thread along the sewn sides, else a pocket of the same cloth is hardly seen."""
    from .design import up_and_right
    right, up, out = up_and_right(facing)
    w, h = float(p["width"]), float(p["height"])
    mat = _surface(b, "Stitching", _color(p, "color", "#d9d4c7"), 0, .8)
    v = np.linspace(1, .045, max(8, int(h * 2.2)))
    side = _outline(p.get("shape"), v) * w - .45
    low = np.linspace(-side[-1], side[-1], max(8, int(w * 2.2)))[1:-1]
    x = np.concatenate([-side, low, side[::-1]])
    y = np.concatenate([(v - .5) * h, np.full(len(low), (v[-1] - .5) * h), (v[::-1] - .5) * h])
    pts, nor = [], []
    for a, c in zip(x, y):
        o = np.asarray(at, float) + right * a + up * c
        got = meshview.hit(mesh, o + out * 14, -out)
        if got is None:
            return
        n = mesh.normal[mesh.tri[got[1]]].T @ got[2]
        pts.append(got[0])
        nor.append(n / max(np.linalg.norm(n), 1e-9))
    pts, nor = np.array(pts), np.array(nor)
    pts = pts + nor * .30
    so = _Solids(b, number)
    like = near.query(pts)[1][:, 0]
    for i in range(len(pts) - 1):
        d = pts[i + 1] - pts[i]
        long = np.linalg.norm(d)
        if long < 1e-6:
            continue
        d = d / long
        n = nor[i] - d * (nor[i] @ d)
        n /= max(np.linalg.norm(n), 1e-9)
        so.box((pts[i] + pts[i + 1]) / 2, d, np.cross(n, d), n, (long * .72, .11, .09), mat, like[i])
    so.done()


# ------------------------------------------------------------------ cords
def _cord(b, p, number) -> None:
    """Two cords that hang from the collar, or from the waistband of trousers."""
    g, c = b.g, b.cloth
    rng = front_range(b)
    if rng is None:
        return
    mesh = b.mesh()
    skin = _surface(b, "Cord", _color(p, "color", "#f0f0ee"), 0, .85)
    metal = _surface(b, "Cord Ends", _color(p, "metal", "#c9ccd1"), 1, .3)
    so = _Solids(b, number)
    near = Near(c.pos)
    long = float(p.get("length") or 20)
    for side, much in ((1, 1.0), (-1, .93)):
        x = g.hip[0] + side * float(p.get("apart") or 5) / 2
        path, nor = [], []
        for y in np.arange(rng[1] - 1.5, max(rng[0] + 1, rng[1] - 1.5 - long * much), -1.0):
            h = meshview.hit(mesh, np.array([x + side * .012 * (rng[1] - y) ** 1.2, y, g.hip[2] + 60]), np.array([0, 0, -1.0]))
            if h is None:
                break
            path.append(h[0] + mesh.face[h[1]] * .36)
            nor.append(mesh.face[h[1]])
        if len(path) < 4:
            continue
        q = np.array(path)
        for k in range(1, len(q)):                  # it hangs over a hollow, not into it
            q[k, 2] = max(q[k, 2], q[k - 1, 2] - .35)
        q = _soft(q, 2)
        q[0] -= nor[0] * .34
        t = np.gradient(q, axis=0)
        t /= np.linalg.norm(t, axis=1, keepdims=True)
        e1 = np.cross(t, [0, 0, 1.0])
        e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
        e2 = np.cross(t, e1)
        like = near.query(q)[1][:, 0]
        n = 8
        a = np.arange(n) / n * 2 * np.pi
        for lo, hi, r, mat in ((0, len(q), .24, skin), (len(q) - 3, len(q), .29, metal)):
            i = np.arange(lo, hi)
            ring = np.concatenate([q[i] + (e1[i] * np.cos(w) + e2[i] * np.sin(w)) * r for w in a])
            m = len(i)
            k = np.arange(m - 1)
            f = np.concatenate([np.stack([k + z * m, k + 1 + z * m, k + 1 + (z + 1) % n * m, k + (z + 1) % n * m], 1) for z in range(n)])
            caps = [np.array([[z * m + w for z in (0, 2, 4, 6)] for w in (0, m - 1)])]
            so.put(ring, np.concatenate([f, caps[0]]), mat, np.tile(like[i], n))
    so.done()
