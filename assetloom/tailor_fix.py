"""Keeps clothing outside the body it is on, whatever its shape and pose, and shapes it by hand.

How far cloth has to be lifted is worked out for every spot of the body and evened out there, not on the cloth. So all
layers over a spot are lifted alike: a pocket stays on its shirt, and the lining stays under it. Not only the points of the
cloth are looked at but also places inside its larger faces, where a body can come through between points that are fine.

``Skin`` is a body in one shape and pose, ``lift`` moves cloth out of it, ``carry`` takes cloth from the figure it was made
for to a model with another shape. ``pull`` does what the user does with the mouse (Shape.pulls)."""
from __future__ import annotations

import numpy as np

ROOM = .15                      # cm between the skin and the cloth
DEEP = 7.0                      # what is deeper in the body than this belongs there (the inside of a collar, a hook)
FINE = 1.0                      # cm: larger faces are looked at in between, too
TOOLS = ("pull", "smooth", "looser", "tighter", "back")


def normals(pos, tri) -> np.ndarray:
    t = pos[tri]
    f = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    v = np.stack([np.bincount(tri.reshape(-1), np.repeat(f[:, k], 3), len(pos)) for k in range(3)], 1)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


class Skin:
    def __init__(self, pos, tri, rest=None):
        """``rest``: where the points are when the body stands, for one in a pose"""
        self.pos, self.tri, self.rest = np.asarray(pos, float), tri, rest
        self.normal = normals(self.pos, tri)
        self._edges = self._near = None
        self._fold = np.full(len(self.pos), -1, np.int8)

    @property
    def near(self):
        if self._near is None:
            from .tailor import Near
            self._near = Near(self.pos, 1.6)
        return self._near

    def folded(self, i) -> np.ndarray:
        """Which spots lie against another part of the body, or in it: the arm on the chest, the thigh on the belly. No cloth
        fits in between, and nobody sees whether skin comes through there."""
        i = np.asarray(i)
        if self.rest is None:
            return np.zeros(i.shape, bool)
        new = np.unique(i)
        new = new[self._fold[new] < 0]
        if len(new):
            q = self.pos[new] + self.normal[new] * .4
            far, j = self.near.query(q, 24)
            other = (np.linalg.norm(self.rest[j] - self.rest[new][:, None], axis=2) > 5) & (far < 5)
            into = np.einsum("nkc,nkc->nk", q[:, None] - self.pos[j], self.normal[j]) < .2
            self._fold[new] = (other & into).any(1)
        return self._fold[i] > 0

    def inside(self, q) -> np.ndarray:
        """Which places are in the body."""
        _far, i = self.near.query(q, 1)
        i = i[:, 0]
        return np.einsum("nc,nc->n", q - self.pos[i], self.normal[i]) < -.3

    def edges(self):
        if self._edges is None:
            t = self.tri
            e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
            e = np.unique(np.sort(e, 1), axis=0)
            self._edges = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
        return self._edges

    def spread(self, v, times, keep=.86):
        """A height over the skin fades out around where it is needed."""
        a, b = self.edges()
        n = len(self.pos)
        deg = np.maximum(np.bincount(a, minlength=n), 1)
        for _ in range(times):
            high = np.zeros(n)
            np.maximum.at(high, a, v[b])
            v = np.maximum(v, .5 * keep * high + .5 * keep * np.bincount(a, v[b], n) / deg)
        for _ in range(3):
            v = np.maximum(v, .5 * v + .5 * np.bincount(a, v[b], n) / deg)
        return v


class Bound:
    """Which spots of the skin each point of the cloth lies over, found once where the clothes are put on. In a pose these
    stay the same: the arm beside the chest is not what the shirt over the chest has to stay out of."""
    MANY = 12

    def __init__(self, pos, tri, skin: Skin):
        self.i = skin.near.query(pos, self.MANY)[1]
        self.at = skin.pos
        self.who, self.much = between(tri, pos)
        if len(self.who):                                       # a place in a face: the nearest four of each of its corners
            self.j = self.i[self.who][:, :, :4].reshape(len(self.who), -1)
        else:
            self.j = np.zeros((0, self.MANY), int)
        self.all = np.concatenate([self.i, self.j])

    def places(self, p):
        return np.concatenate([p, (p[self.who] * self.much[..., None]).sum(1)]) if len(self.who) else p


def over(q, i, skin: Skin):
    """(how far each place is above the skin, how much each spot of ``i`` counts, which way is out). A place that has none
    of its spots right below it (in the fold of a groin or an armpit, when it closes) is 99 cm away: nothing can be said"""
    d = q[:, None] - skin.pos[i]
    ni = skin.normal[i]
    high = np.einsum("nkc,nkc->nk", d, ni)
    far = (d * d).sum(2)
    aside = np.maximum(far - high * high, 0)
    w = 1 / ((far + aside + .02) ** 1.5 * (1 + (aside / 4) ** 2))
    w /= w.sum(1, keepdims=True)
    n = (ni * w[..., None]).sum(1)
    size = np.linalg.norm(n, axis=1)
    n /= np.maximum(size, 1e-9)[:, None]
    high = (high * w).sum(1)
    lost = ((aside * w).sum(1) > 4) | (size < .5)               # the spots look in all directions: a fold
    return np.where(lost, 99.0, high), w, n


def between(tri, pos, fine=FINE):
    """Places inside the larger faces: (their three points, how much each counts)"""
    t = pos[tri]
    long = np.linalg.norm(t - np.roll(t, 1, 1), axis=2).max(1)
    out, much = [], []
    for lo, hi, n in ((fine, 2 * fine, 2), (2 * fine, 4 * fine, 4), (4 * fine, np.inf, 7)):
        k = np.flatnonzero((long > lo) & (long <= hi))
        if not len(k):
            continue
        b = np.array([(i, j, n - i - j) for i in range(n + 1) for j in range(n + 1 - i) if max(i, j, n - i - j) < n], float) / n
        out.append(np.repeat(tri[k], len(b), 0))
        much.append(np.tile(b, (len(k), 1)))
    if not out:
        return np.zeros((0, 3), int), np.zeros((0, 3))
    return np.concatenate(out), np.concatenate(much)


def lift(pos, bound: Bound, skin: Skin, room=ROOM, rounds=5, most=3.0, small=None):
    """Moves cloth out of the body. Gives (its points, how far each was moved). ``small``: the number of the small piece
    (a button) each point belongs to, -1 for cloth: such a piece moves as a whole."""
    p = np.asarray(pos, float).copy()
    start, m = p.copy(), len(p)
    for turn in range(rounds):
        high, w, n = over(bound.places(p), bound.all, skin)
        need = np.where(high > -DEEP, np.clip(room - high, 0, None), 0)
        need[_hidden(need, bound, w, skin)] = 0
        if need.max(initial=0) < .015:
            break
        up = np.zeros(len(skin.pos))
        k = np.flatnonzero(need > 0)
        np.maximum.at(up, bound.all[k].reshape(-1), np.where(w[k] > .08, need[k][:, None], 0).reshape(-1))
        up = skin.spread(up, 7)
        if (skin._fold > 0).any():                              # beside a fold there is little room: less and less, or it crumples
            up *= 1 - np.clip(skin.spread((skin._fold > 0).astype(float), 6) * 1.3, 0, 1)
        near = np.clip(1 - (high[:m] - 1.0) / 3.5, 0, 1)                # cloth far above the skin has no need to move
        by = (up[bound.i] * w[:m]).sum(1) * near
        by = np.where(high[:m] < -DEEP, 0, by * 1.04)
        move = n[:m] * by[:, None]
        if small is not None and (small >= 0).any():
            s = small >= 0
            c = np.maximum(np.bincount(small[s]), 1)
            mean = np.stack([np.bincount(small[s], move[s, x]) / c for x in range(3)], 1)
            move[s] = mean[small[s]]
        p += move
        gone = np.linalg.norm(p - start, axis=1, keepdims=True)
        p = np.where(gone > most, start + (p - start) * most / np.maximum(gone, 1e-9), p)
    return p, np.linalg.norm(p - start, axis=1)


def poking(pos, bound: Bound, skin: Skin) -> np.ndarray:
    """How deep the body is outside the cloth, at all places that are looked at (cm, only where it is)."""
    high, w, _n = over(bound.places(pos), bound.all, skin)
    bad = (high < 0) & (high > -DEEP)
    bad[_hidden(bad, bound, w, skin)] = False
    return -high[bad]


def _hidden(need, bound: Bound, w, skin: Skin) -> np.ndarray:
    """The places (of those with a need) that are over a fold of the body."""
    k = np.flatnonzero(need)
    if skin.rest is None or not len(k):
        return k[:0]
    return k[(w[k] * skin.folded(bound.all[k])).sum(1) > .5]


def under(pos, tri, skin: Skin, room=ROOM, b: Bound | None = None) -> np.ndarray:
    """How far each spot of the skin has to go in so that it stays under cloth that is not to move."""
    b = b or Bound(pos, tri, skin)
    high, w, _n = over(b.places(pos), b.all, skin)
    need = np.where(high > -DEEP, np.clip(room - high, 0, 3.5), 0)
    up = np.zeros(len(skin.pos))
    k = np.flatnonzero(need > 0)
    np.maximum.at(up, b.all[k].reshape(-1), np.where(w[k] > .05, need[k][:, None], 0).reshape(-1))
    return skin.spread(up, 4) * 1.05


def carry(pos, made_on: Skin, moves) -> np.ndarray:
    """Cloth goes with the body it is on into another shape. ``moves``: how each point of the body moves"""
    far, i = made_on.near.query(pos, 14)
    w = 1 / (far + .5 + .5 * far[:, :1]) ** 2
    w /= w.sum(1, keepdims=True)
    return pos + (moves[i] * w[..., None]).sum(1)


class Worn:
    """A garment on a model, in a pose."""

    def __init__(self, g, cloth, joints, model=None, pose="As it is", guard=True, room=ROOM):
        """``model``: a wearer.Wearer for the garment's figure, None: the figure itself"""
        from . import bending, tailor, upgrade
        fig = g.figure
        self.pos, self.body, self.turned, self.model, self.fig = cloth.pos, None, None, model, fig
        self.tri, self.cloth = cloth.tris()[0], g.cloth.pos
        self.into = None                        # how the skin was taken in, None: not at all
        if fig is None:
            self.pos = tailor.posed(g, cloth.pos, cloth.skin, joints, pose)
            return
        rest = fig.as_skin()
        tri = self.tri
        moves = tailor.moves(pose)
        bound = Bound(cloth.pos, tri, rest) if guard and (moves or model is not None) else None
        small = _rigid(cloth) if bound else None
        body, bones, p = fig.pos, g.bones, cloth.pos
        if model is not None:
            body, bones = model.pos, {**g.bones, **model.bones(fig)}
            p = carry(p, rest, model.pos - fig.pos)
            # neighbours can lie on different parts of the body, one on the chest and one on the arm: no folds from that
            go = cloth.spread(p - cloth.pos, 12)
            p = cloth.pos + (go if small is None else np.where((small >= 0)[:, None], p - cloth.pos, go))
            if bound:
                if model.skin is None:
                    model.skin = Skin(model.pos, fig.tri, fig.pos)      # thighs that touch have no room for cloth between them
                p = lift(p, bound, model.skin, room, small=small)[0]
        if moves:
            m, before = tailor.turns(bones, pose), p
            self.turned, d = bending.bent(fig, m, bones)
            if d.any():                         # the cloth goes along with what the joints do to the skin
                p = carry(p, rest if model is None else model.skin or Skin(model.pos, fig.tri, fig.pos), d)
            p = tailor.posed(g, p, cloth.skin, joints, pose, bones)
            body = upgrade.move(body, self.turned)
            if bound:
                now = Skin(body, fig.tri, fig.pos)
                p = _along(cloth, before, p, bound, now, self.turned, small)
                p = lift(p, bound, now, room, small=small)[0]
                p = _calm(cloth, p, bound, now, small)
                # what is left is beside the folds of the body, where cloth has no room: there the skin gives way
                was = body
                best, least = body, poking(p, bound, now).sum()
                for _ in range(5):
                    if least < .1:
                        break
                    into = under(p, tri, now, .05, bound)
                    gone = np.linalg.norm(was - body, axis=1)
                    body = body - now.normal * np.clip(into, 0, np.maximum(3.5 - gone, 0))[:, None]
                    now = Skin(body, fig.tri, fig.pos)
                    left = poking(p, bound, now).sum()          # too much of it turns the skin over: the best is kept
                    if left < least:
                        best, least = body, left
                body = best
                if body is not was:
                    self.into = body - was
        self.pos, self.body = p, body

    def shown(self, p) -> np.ndarray:
        """Where places beside the garment are on the model, when it stands."""
        if self.fig is None or self.model is None:
            return np.asarray(p, float)
        return carry(np.asarray(p, float), self.fig.as_skin(), self.model.pos - self.fig.pos)

    def back(self, g, at, by) -> list:
        """A way in the shown pose as it is at rest. ``at``: the place at rest"""
        if self.turned is None:
            return [float(v) for v in by]
        i = int(np.argmin(np.linalg.norm(g.figure.pos - np.asarray(at), axis=1)))
        return [float(v) for v in np.linalg.solve(self.turned[i][:, :3], np.asarray(by, float))]


def _along(cloth, rest, p, bound: Bound, now: Skin, turned, small) -> np.ndarray:
    """A leg that is lifted takes the skirt with it. Makers often have it follow the hips more than the leg, which then comes
    through far too much to push the cloth off it: there the cloth goes along with the skin it lay on."""
    from . import upgrade
    d = np.linalg.norm(rest[:, None] - bound.at[bound.i], axis=2)
    w = 1 / (d + 1 + .5 * d[:, :1]) ** 2
    w /= w.sum(1, keepdims=True)
    to = np.zeros((len(p), 3))
    for k in range(bound.i.shape[1]):
        to += upgrade.move(rest, turned[bound.i[:, k]]) * w[:, k:k + 1]
    high = over(p, bound.i, now)[0]
    deep = np.clip((-high - .5) / 1.5, 0, 1)
    # hanging behind the leg it lay on: the leg is on the way back
    k = np.flatnonzero((np.linalg.norm(p - to, axis=1) > 3) & (deep < 1))
    if len(k):
        way = np.zeros(len(k), bool)
        for t in (0, .25, .5, .75):
            way |= now.inside(p[k] + (to[k] - p[k]) * t)
        deep[k[way]] = 1
    if deep.max(initial=0) < .3:
        return p
    much = deep
    for _ in range(4):                                          # and the cloth around it, less and less
        much = np.maximum(much, cloth.spread(much, 6))
    much = np.clip(np.maximum(cloth.spread(much, 6) * 1.6, deep), 0, 1)
    by = cloth.spread((to - p) * much[:, None], 5)
    if small is not None and (small >= 0).any():
        s = small >= 0
        c = np.maximum(np.bincount(small[s]), 1)
        by[s] = np.stack([np.bincount(small[s], by[s, x]) / c for x in range(3)], 1)[small[s]]
    return p + by


def _calm(cloth, p, bound: Bound, now: Skin, small) -> np.ndarray:
    """Cloth that is squeezed in a fold of the body lies in soft waves, not in a knot."""
    fold = now._fold > 0
    if not fold.any():
        return p
    much = np.clip(now.spread(fold.astype(float), 6)[bound.i[:, :4]].mean(1) * 1.4, 0, 1)
    much[_open_edge(cloth)] = 0
    if small is not None:
        much[small >= 0] = 0
    return p + (cloth.spread(p, 14) - p) * cloth.spread(much, 3)[:, None] * (much > 0)[:, None]


# ------------------------------------------------------------------ by hand
def anchor(cloth, i: int) -> int:
    """The point of the maker's mesh that a point is made of most."""
    return int(cloth.src[i, int(np.argmax(cloth.w[i]))])


def _where(cloth, one: dict, at) -> int:
    """The point of the cloth as it is now that was held then, -1 when that cloth is gone."""
    at = np.asarray(at, float)
    d = np.linalg.norm(cloth.pos - at, axis=1)
    if one.get("on") is not None:
        same = ((cloth.src == int(one["on"])) & (cloth.w > .2)).any(1)
        if same.any():
            return int(np.argmin(np.where(same, d, np.inf)))
    i = int(np.argmin(d))
    return i if d[i] < 4 else -1


def reach(pos, normal, i: int, size: float) -> np.ndarray:
    """How much each point goes along when the point i is held."""
    d = pos - pos[i]
    x = np.clip(1 - np.linalg.norm(d, axis=1) / max(size, .1), 0, 1)
    w = x * x * (3 - 2 * x)
    other = (normal @ normal[i] < -.1) & (np.abs(d @ normal[i]) > 1.5)     # the far side of a sleeve; not the lining
    return np.where(other, 0, w)


def mirror(at):
    return [-float(at[0]), *map(float, at[1:])]


def pull(cloth, pulls, before=None, rigid=None) -> None:
    """Does all that was done by hand. ``pulls``: [{"tool", "on" (a point of the maker's mesh), "at", "size", "both",
    "by" (pull) or "path" and "much" (the brushes)}]"""
    if not pulls:
        return
    before = cloth.pos.copy() if before is None else before
    rigid = _rigid(cloth) if rigid is None else rigid
    for one in pulls:
        for side in (False, True) if one.get("both") else (False,):
            _one(cloth, one, side, before, rigid)


def _one(cloth, one, side, before, rigid) -> None:
    turn = mirror if side else lambda v: v
    size = float(one.get("size") or 6)
    if one["tool"] == "pull":
        i = _where(cloth, {} if side else one, turn(one["at"]))
        if i < 0:
            return
        w = reach(cloth.pos, cloth.normals(), i, size)
        by = np.asarray(turn(one["by"]), float)
        if one.get("both"):                                     # in the middle, both sides pull at the same cloth
            c = np.linalg.norm(cloth.pos - np.asarray(mirror(cloth.pos[i])), axis=1)
            o = np.clip(1 - c / max(size, .1), 0, 1)
            w = w / np.maximum(1, w + o * o * (3 - 2 * o))
        _go(cloth, w[:, None] * by, rigid)
        return
    path = np.asarray([turn(p) for p in one.get("path") or [one["at"]]], float)
    much = float(one.get("much") or .5)
    dab(cloth, one["tool"], path, size, much, before, rigid)


def dab(cloth, tool, path, size, much, before, rigid=None) -> None:
    """A brush that goes over some places."""
    rigid = _rigid(cloth) if rigid is None else rigid
    nor = cloth.normals()
    w = np.zeros(len(cloth.pos))
    for at in path:
        d = np.linalg.norm(cloth.pos - at, axis=1)
        i = int(np.argmin(d))
        if d[i] < 4:
            w = 1 - (1 - w) * (1 - reach(cloth.pos, nor, i, size) * min(1, .55 * much + .1))
    if not w.any():
        return
    if tool == "smooth":
        e = cloth.edges()
        k = (w[e[:, 0]] > 0) | (w[e[:, 1]] > 0)
        e = np.unique(np.sort(e[k, :2], 1), axis=0)
        n = len(cloth.pos)
        a, b = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
        deg = np.bincount(a, minlength=n)
        rim = _open_edge(cloth)                                 # hems keep their line: they only even out along it
        ok = ~(rim[a] & ~rim[b])
        a, b = a[ok], b[ok]
        deg = np.maximum(np.bincount(a, minlength=n), 1)[:, None]
        p = cloth.pos.copy()
        for turn in range(12):
            m = np.stack([np.bincount(a, p[b, c], n) for c in range(3)], 1) / deg
            m = np.where(np.bincount(a, minlength=n)[:, None] > 0, m, p)
            p += (m - p) * (w * .6)[:, None]
        _go(cloth, p - cloth.pos, rigid)
    elif tool == "back":
        cloth.pos += (before - cloth.pos) * w[:, None]
    else:
        soft = cloth.spread(nor, 4)
        soft /= np.maximum(np.linalg.norm(soft, axis=1, keepdims=True), 1e-9)
        # the lining looks inwards: it goes the way of the cloth it lines
        i = int(np.argmax(w))
        soft = np.where((soft @ nor[i] < 0)[:, None], -soft, soft)
        _go(cloth, soft * (w * (1.2 if tool == "looser" else -1.2) * (.3 + much))[:, None], rigid)


def _open_edge(cloth):
    e = cloth.edges()
    key = np.sort(e[:, :2], 1)
    _u, inv, n = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    on = np.zeros(len(cloth.pos), bool)
    on[key[n[inv.reshape(-1)] == 1].reshape(-1)] = True
    return on


def _rigid(cloth):
    """The number of the button or other small piece each point is of, -1 for cloth."""
    from .tailor import small_pieces
    small, inv = small_pieces(cloth.pieces(), cloth.pos)
    return np.where(small[inv], inv, -1)


def _go(cloth, d, rigid) -> None:
    s = rigid >= 0
    if s.any():
        c = np.maximum(np.bincount(rigid[s]), 1)
        mean = np.stack([np.bincount(rigid[s], d[s, x]) / c for x in range(3)], 1)
        d = d.copy()
        d[s] = mean[rigid[s]]
    cloth.new |= np.linalg.norm(d, axis=1) > .02
    cloth.pos = cloth.pos + d
