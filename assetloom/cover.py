"""The plain underwear of the model as a layer of cloth: it follows the hips, the waist, the seat and the legs of whoever
wears it, lies taut over hollows as cloth does, and has soft edges. The skin below it is painted in the same color
(``ui/stage.py``), so nothing shows where the two are close.

It is worked out from the body as it is shown, in every pose. The front stays plain and smooth."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import tailor
from .tailor_fix import normals

THICK = .2                      # cm from the skin to the cloth
HEM = .06                       # and at its edges
MOST = 2.5                      # so far from the skin it can lie over a hollow
TURNS = 150                     # how often the cloth is pulled taut
NEAR = .9                       # cm: other clothes closer than this lie right on it, and it is not drawn there


@dataclass
class Layer:
    pos: np.ndarray             # (n, 3)
    normal: np.ndarray
    tri: np.ndarray             # (m, 3)
    dress: np.ndarray           # (n,) how far inside the edge each point is, in cm


class _Cut:
    """The part of a body that is covered. Found once: it is the same in every pose."""

    def __init__(self, body):
        d = np.asarray(body.dress, float)
        tri = body.tri[(d[body.tri] > -1.5).any(1) & (d[body.tri] > -4).all(1)]
        self.used, t = np.unique(tri, return_inverse=True)
        self.tri, n = t.reshape(-1, 3), len(self.used)
        e = np.concatenate([self.tri[:, [0, 1]], self.tri[:, [1, 2]], self.tri[:, [2, 0]]])
        e, inv = np.unique(np.sort(e, 1), axis=0, return_inverse=True) if len(e) else (np.zeros((0, 2), int), np.zeros(0, int))
        if len(e):                              # not the lines across the squares: a pull along those makes ripples
            at = np.asarray(body.base, float)[self.used]
            long = np.linalg.norm(at[e[:, 0]] - at[e[:, 1]], axis=1)
            side = inv.reshape(3, -1)
            most = np.zeros(len(e), int)
            np.add.at(most, side[np.argmax(long[side], 0), np.arange(side.shape[1])], 1)
            e = e[most < 2]
        self.a, self.b = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
        self.many = np.maximum(np.bincount(self.a, minlength=n), 1)[:, None]
        self.dress = d[self.used]
        for _ in range(6):                      # corners of its outline become round
            self.dress = .5 * self.dress + .5 * self.mean(self.dress[:, None])[:, 0]

    def mean(self, v):
        n = len(self.used)
        return np.stack([np.bincount(self.a, v[self.b, k], n) for k in range(v.shape[1])], 1) / self.many


def cut(body) -> _Cut:
    have = getattr(body, "_cut", None)
    if have is None or have[0] is not body.dress:
        have = body._cut = body.dress, _Cut(body)
    return have[1]


def line(body) -> np.ndarray:
    """How far inside the underwear each point of a body is, with the same outline as the cloth."""
    c = cut(body)
    d = np.array(body.dress, float)
    d[c.used] = c.dress
    return d


def layer(body, pos, over=()) -> Layer | None:
    """The cloth on a body. ``body``: the wearer.Thing, ``pos``: where its points are, ``over``: the points of the clothes
    that are worn over it."""
    c = cut(body)
    if not len(c.tri):
        return None
    skin = np.asarray(pos, float)[c.used]
    out = normals(np.asarray(pos, float), body.tri)[c.used]
    way = out                                           # in a hollow it lies across, so the ways out are evened out far around
    for _ in range(80):
        way = c.mean(way)
        way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
    least = (HEM + (THICK - HEM) * np.clip(c.dress / 1.2, 0, 1)) / np.clip((out * way).sum(1), .4, 1)
    most = least + MOST * np.clip(c.dress / 1.5, 0, 1)
    up, go = least.copy(), np.zeros(len(skin))
    for _ in range(TURNS):                              # with a run-up: it gets as far as with many times the turns
        p = skin + way * up[:, None]
        go = go * .93 + ((c.mean(p) - p) * way).sum(1) * .5
        new = np.clip(up + go, least, most)
        go, up = new - up, new
    p = skin + way * up[:, None]
    tri = c.tri
    near = [np.asarray(o, float) for o in over if o is not None and len(o)]
    if near:
        q = np.concatenate(near)
        q = q[((q > p.min(0) - NEAR) & (q < p.max(0) + NEAR)).all(1)]
        if len(q):
            far = tailor.Near(q, 1.0).query(p, 1)[0][:, 0]
            tri = tri[(far[tri] > NEAR).all(1)]
    return Layer(p, normals(p, c.tri), tri, c.dress)
