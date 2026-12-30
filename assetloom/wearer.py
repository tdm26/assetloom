"""The model that clothing is tried on in the Tailor and Design tabs: one of the user's own characters, with its shape, skin,
eyes, brows and hair, read from its DAZ file without DAZ Studio.

What it can't take over is what DAZ Studio adds only when it renders (HD details, hair made of strands). It wears plain
underwear, which is drawn on it: clothes are cut and fitted on top of that. What the character wears in its file comes along,
except where the garment goes that is worked on. Parts that are only for undressed scenes are left out on purpose, also
those added later: body parts are taken only at the head. A model is worked out once and then kept in AssetLoom's folder,
so it opens fast."""
from __future__ import annotations

import functools
import hashlib
import json
import os
import re
from dataclasses import dataclass, field, replace
from urllib.parse import unquote

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from . import applog, bending, config, dazfile, design, meshview, shells, tailor, tailor_fix, upgrade, upgrade_eyes, upgrade_pose, upgrade_shape, upgrade_skin
from .design import CantDo

VERSION = 7
SKIN, FINE = 4096, 2048             # how large the pictures of the skin and its relief are at most
KEEP = 6                            # so many models are kept
SHOE = re.compile(r"shoe|heel|boot(?!y|leg|cut)|sandal|pump(?!kin)|stiletto|sneaker|slipper|loafer|flip ?flop|footwear|platform|mule|clog|espadrille", re.I)
WORN = "on: "                       # so begin the names of the things that a model wears
# parts and dials that have nothing to do with how clothes sit
BARE = re.compile(r"nipple|areola|genital|golden ?palace|platinum ?palace|cameltoe|labia|vagin|penis|\banus|rectum|lickalic|meipex|"
                  r"genesis ?tool|futa|dicktator|\bdick|\bcock\b|clitor|pubic|breastac|dildo|strap ?on|sex ?toy|butt ?plug|sperm|\bcum\b", re.I)
# Full-body shape packs can include ordinary body morph dials; allow those dials while
# continuing to exclude their add-on meshes and anatomical controls.
DIAL_BARE = re.compile(BARE.pattern.replace("golden ?palace|platinum ?palace|", ""), re.I)
FACE = {"Eyes": "Genesis 9 Eyes/Genesis9Eyes", "Mouth": "Genesis 9 Mouth/Genesis9Mouth",
        "Eyelashes": "Genesis 9 Eyelashes/Genesis9Eyelashes"}


# ------------------------------------------------------------------ a rounder mesh
class Smooth:
    """Every face in four, and the points where a smooth surface has them (as DAZ Studio's SubDivision Level 1)."""

    def __init__(self, n: int, face: np.ndarray):
        """``face``: (m, 4), -1 as the fourth corner of a triangle"""
        self.n, self.face = n, face
        m = len(face)
        four = face[:, 3] >= 0
        self.corners = np.where(four, 4, 3)
        a, b, f, k = [], [], [], []
        for i in range(4):
            j = np.where((i == 3) | ((i == 2) & ~four), 0, (i + 1) % 4)
            ok = np.flatnonzero(face[:, i] >= 0)
            a.append(face[ok, i])
            b.append(face[ok, j[ok]])
            f.append(ok)
            k.append(np.full(len(ok), i))
        a, b, f, k = (np.concatenate(x) for x in (a, b, f, k))
        key = np.minimum(a, b).astype(np.int64) * n + np.maximum(a, b)
        u, inv = np.unique(key, return_inverse=True)
        self.e = np.stack([u // n, u % n], 1)
        self.side = np.full((m, 4), -1)                 # the edge after each corner
        self.side[f, k] = inv
        self.used = np.bincount(inv, minlength=len(u))
        self.inv, self.of = inv, f
        self.rim = self.used == 1
        E, F = len(u), m
        fc = n + E + np.arange(F)
        quads, at, src = [], [], []
        for i in range(4):
            ok = np.flatnonzero(face[:, i] >= 0)
            before = np.where(i > 0, i - 1, self.corners[ok] - 1)
            quads.append(np.stack([face[ok, i], n + self.side[ok, i], fc[ok], n + self.side[ok, before]], 1))
            at.append(np.full(len(ok), i))
            src.append(ok)
        self.quads, self.at, self.src = np.concatenate(quads), np.concatenate(at), np.concatenate(src)
        self.count = n + E + F

    def _middle(self, v):
        f = self.face
        s = v[f[:, 0]] + v[f[:, 1]] + v[f[:, 2]]
        s[f[:, 3] >= 0] += v[f[f[:, 3] >= 0, 3]]
        return s / self.corners[:, None]

    def points(self, p: np.ndarray, plain=False) -> np.ndarray:
        """``plain``: only between the points, for weights and other values"""
        p = np.asarray(p, float)
        fp, mid = self._middle(p), p[self.e].mean(1)
        if plain:
            return np.concatenate([p, mid, fp])
        n, E = self.n, len(self.e)

        def add(i, v, size):
            return np.stack([np.bincount(i, v[:, c], size) for c in range(v.shape[1])], 1)
        ep = np.where(self.rim[:, None], mid, (2 * mid + add(self.inv, fp[self.of], E) / np.maximum(self.used, 1)[:, None] * 2) / 4)
        ends = self.e.reshape(-1)
        deg = np.maximum(np.bincount(ends, minlength=n), 1)[:, None]
        R = add(ends, np.repeat(mid, 2, 0), n) / deg
        c = self.face.reshape(-1)
        ok = c >= 0
        faces = np.maximum(np.bincount(c[ok], minlength=n), 1)[:, None]
        Q = add(c[ok], np.repeat(fp, 4, 0)[ok], n) / faces
        vp = (Q + 2 * R + (deg - 3) * p) / deg
        re_ = self.e[self.rim].reshape(-1)
        on = np.bincount(re_, minlength=n)
        rim = add(re_, np.repeat(mid[self.rim], 2, 0), n) / np.maximum(on, 1)[:, None]
        vp = np.where((on > 0)[:, None], np.where((on == 2)[:, None], (p + rim) / 2, p), vp)
        return np.concatenate([np.where((np.bincount(ends, minlength=n) > 0)[:, None], vp, p), ep, fp])

    def uv(self, uv: np.ndarray) -> np.ndarray:
        """The texture places (m, 4, 2) of the new faces."""
        c = self.corners
        nxt = np.stack([uv[:, 1], uv[:, 2], np.where((c == 4)[:, None], uv[:, 3], uv[:, 0]), uv[:, 0]], 1)
        mid = (uv + nxt) / 2
        s = uv[:, 0] + uv[:, 1] + uv[:, 2] + np.where((c == 4)[:, None], uv[:, 3], 0)
        s = s / c[:, None]
        i, f = self.at, self.src
        before = np.where(i > 0, i - 1, c[f] - 1)
        return np.stack([uv[f, i], mid[f, i], s[f], mid[f, before]], 1)


# ------------------------------------------------------------------ what is shown
@dataclass
class Sheet:
    """A part of the model with one look."""
    kind: str                       # skin, eye, clear, hair, plain
    idx: np.ndarray                 # triangles, of the corners of its Thing
    color: tuple = (1.0, 1.0, 1.0)
    base: str = ""                  # files of its pictures
    relief: str = ""
    rough: str = ""
    cut: str = ""
    shine: float = .5


@dataclass
class Thing:
    """The body, or something that goes with it. The corners are the points once for each texture place they have."""
    name: str
    pos: np.ndarray                 # (n, 3) in the model's own shape
    base: np.ndarray                # (n, 3) in the shape of the figure as DAZ made it
    tri: np.ndarray                 # (m, 3) of the points, for the shading
    pick: np.ndarray                # (c,) the point of each corner
    uv: np.ndarray                  # (c, 2)
    who: np.ndarray                 # (n, 4) points of the figure's own mesh each point goes with
    much: np.ndarray                # (n, 4)
    dress: np.ndarray               # (n,) over 0: under the underwear
    sheets: list = field(default_factory=list)
    give: np.ndarray | None = None  # (n, 3) how the feet go in, so that they are in the shoes the model wears


class Wearer:
    """A character that clothes are tried on."""

    def __init__(self, name: str, figure: str, pos: np.ndarray, centres: dict, things: list):
        self.name, self.figure, self.pos, self.centres, self.things = name, figure, pos, centres, things
        self.skin = None                        # for tailor_fix
        self.hidden = frozenset()               # the names of the parts that are switched off
        self._beside = self._below = None

    def bones(self, fig: tailor.Figure) -> dict:
        """The figure's bones, where they are in this model."""
        return {k: (v[0] + self.centres.get(k, 0), *v[1:]) for k, v in fig.bones.items()}

    def turned(self, fig: tailor.Figure, pose: str):
        """How every point of the figure's own mesh is moved by a pose, None when it is not."""
        bones = self.bones(fig)
        m = tailor.turns(bones, pose)
        return bending.bent(fig, m, bones)[0] if m else None

    def hide(self, names) -> None:
        """Switches parts off, never the body."""
        self.hidden = frozenset(names) - {"body"}
        self._beside = self._below = None

    def beside(self, cloth, hair=True) -> list:
        """The parts to show with a garment (the places of its points, None: no garment): of what the model wears, not what
        is worn at the same place."""
        out = [t for t in self.things if (hair or t.name != "hair") and t.name not in self.hidden]
        if any(SHOE.search(n) for n in self.hidden if n.startswith(WORN)):      # without its shoes the feet are as they were
            out = [replace(t, give=None) if t.give is not None else t for t in out]
        if cloth is None or not len(cloth) or not any(t.name.startswith(WORN) for t in out):
            return out
        if self._beside is None or self._beside[0] is not cloth:
            gone, at = set(), tailor.Near(cloth, 2)
            for t in out:
                if t.name.startswith(WORN):
                    near = tailor.Near(t.base, 2).query(cloth, 1)[0] < 4
                    mine = at.query(t.base, 1)[0] < 4
                    if near.mean() > .6 or t.name.startswith(WORN + "cloth ") and mine.mean() > .35:
                        gone.add(t.name)
            # a zipper pull goes with its jacket
            gone |= {t.name for t in out if t.name.startswith(WORN + "part ") and any(
                t.name[len(WORN) + 5:].startswith(g[len(WORN) + 6:] + " > ") for g in gone if g.startswith(WORN + "cloth "))}
            self._beside = cloth, gone
        gone = self._beside[1]
        if any(SHOE.search(g) for g in gone):                   # the feet are as they are again
            out = [replace(t, give=None) if t.give is not None else t for t in out]
        return [t for t in out if t.name not in gone]

    def below(self, fig: tailor.Figure, cloth) -> set:
        """The names of the clothes that are worn under a garment where the two meet."""
        if self._below is None or self._below[0] is not cloth:
            out = set()
            for t in self.beside(cloth):
                if t.name.startswith(WORN + "cloth "):
                    d, i = tailor.Near(cloth, 2).query(t.base, 1)
                    k = np.flatnonzero(d[:, 0] < 4)
                    if len(k):
                        high = [np.median(fig.above(p)[2]) for p in (t.base[k], cloth[np.unique(i[k, 0])])]
                        if high[0] <= high[1]:
                            out.add(t.name)
            self._below = cloth, out
        return self._below[1]

    def with_shell(self, fig: tailor.Figure, points, tri, pose: str) -> tuple:
        """A tattoo, cut or the like that is worked on: it lies on this model's own skin, in every shape and pose.
        ``points``: which points of the figure it has, ``tri``: its triangles. (where a thing's points are, where its own are)"""
        if self.skin is None:
            self.skin = tailor_fix.Skin(self.pos, fig.tri, fig.pos)
        m = self.turned(fig, pose)
        at = (self.pos + self.skin.normal * shells.ABOVE)[points]
        into = self.skin.normal * -tailor_fix.under(at, tri, self.skin, .06)[:, None]     # the rounder skin would come through

        def where(t):
            if t.name == "body":
                t = replace(t, pos=t.pos + (into[t.who] * t.much[..., None]).sum(1))
            return self.moved(t, m)
        return where, at if m is None else upgrade.move(at, m[points])

    @staticmethod
    def moved(t: Thing, m, base=False) -> np.ndarray:
        """The points of a thing in a pose."""
        p = (t.base if base else t.pos).astype(float)
        if t.give is not None and not base:
            p = p + t.give
        if m is None:
            return p
        return upgrade.move(p, np.einsum("nk,nkij->nij", t.much, m[t.who]))


    def as_made(self, fig: tailor.Figure, cloth=None, hair=True) -> tuple:
        """For clothes that have to stay just where their maker put them: the figure's own body with this model's head.
        ``cloth``: a mesh; the body is taken in where it would come through. (the things, where their points are)"""
        d = self.pos - fig.pos
        top = [i for i, j in enumerate(fig.joints) if tailor._is_below(fig.bones, j, ["head"])]
        neck = [i for i, j in enumerate(fig.joints) if re.match("neck", j, re.I)]
        n = len(fig.pos)
        much = np.clip((fig.skin[:, top].sum(1) if top else np.zeros(n)) + .5 * (fig.skin[:, neck].sum(1) if neck else 0), 0, 1)
        joint = (much > .2) & (much < .8)
        shift = d[joint].mean(0) if joint.any() else np.zeros(3)
        by = (d - shift) * much[:, None]
        into = np.zeros((n, 3))
        if cloth is not None and len(cloth.tri):
            skin = fig.as_skin()
            deep = tailor_fix.under(cloth.pos, cloth.tri, skin)
            into = skin.normal * -deep[:, None]
        things = self.beside(None if cloth is None else cloth.pos, hair)

        def where(t):
            w, k = t.much, np.clip((much[t.who] * t.much).sum(1), 0, 1)[:, None]
            if t.name == "body":
                return t.base + (by[t.who] * w[..., None]).sum(1) + (into[t.who] * w[..., None]).sum(1)
            if t.name.startswith(WORN) and SHOE.search(t.name):         # made for the figure's own feet
                return t.base
            return t.base + (t.pos - t.base - shift) * k
        return things, where


# ------------------------------------------------------------------ the underwear
def dress_line(fig: tailor.Figure) -> np.ndarray:
    """How far inside the plain underwear each point of a figure is, in cm (below 0: outside)."""
    p = fig.pos
    x, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
    arm = [i for i, j in enumerate(fig.joints) if tailor._is_below(fig.bones, j, [
        n for n in fig.bones if tailor.UPPER_ARM.match(n)])]
    arms = fig.skin[:, arm].sum(1) if arm else np.zeros(len(p))
    tall = np.ptp(y)
    mid = (x < .05) & (y > .35 * tall) & (y < .62 * tall)       # not further out: thighs can be as close to the middle
    crotch = y[mid].min() if mid.any() else .47 * tall
    size = tall / 170.0
    chest = (x < 14 * size) & (y > crotch + 26 * size) & (y < crotch + 60 * size) & (arms < .3)
    k = np.flatnonzero(chest)
    bust = y[k[np.argmax(z[k])]] if len(k) else crotch + 43 * size
    # the legs of it: in front up along the groin, behind over the seat, and one line where the two meet at the hip
    out = np.logaddexp(0, (x / size - 3) / .8) * .8
    hip = np.abs(y - crotch - 8 * size) < 3 * size
    wide = hip & (x > .8 * x[hip & (arms < .3)].max(initial=1))
    front = z - (np.median(z[wide]) if wide.any() else 0)
    front = np.clip(front / (6 * size) + .5, 0, 1)
    leg = size * (front * 10.5 * (1 - np.exp(-out / 7)) + (1 - front) * .68 * out)
    pants = _less(crotch + 14 * size - y, y - crotch + 1.2 * size - leg, size)
    pants = np.minimum(pants, (.5 - arms) * 40)
    if fig.name.endswith("Male") and "Female" not in fig.name:
        return pants
    top = np.minimum(np.minimum(bust + 6.5 * size + .12 * x - y, y - bust + 8.5 * size), (.22 - arms) * 30)
    return np.maximum(pants, top)


def _less(a, b, soft):
    """The smaller of two, with a round corner where they are the same"""
    return np.minimum(a, b) - np.maximum(soft - np.abs(a - b), 0) ** 2 / (4 * soft)


def _even(p, face, much, times):
    """Smooths points as much as ``much`` says: under the underwear there are no details."""
    n = len(p)
    s = Smooth(n, face)
    a, b = np.concatenate([s.e[:, 0], s.e[:, 1]]), np.concatenate([s.e[:, 1], s.e[:, 0]])
    deg = np.maximum(np.bincount(a, minlength=n), 1)[:, None]
    p = p.copy()
    for i in range(times * 2):
        m = np.stack([np.bincount(a, p[b, c], n) for c in range(3)], 1) / deg
        p += (m - p) * (much * (.5 if i % 2 == 0 else -.52))[:, None]      # there and back: it does not shrink
    return p


# ------------------------------------------------------------------ reading a character
def _faces(geo) -> tuple:
    polys = (geo.get("polylist") or {}).get("values") or []
    face, mat, pid = [], [], []
    for i, p in enumerate(polys):
        c = p[2:]
        for q in ([c] if len(c) in (3, 4) else [[c[0], c[k], c[k + 1]] for k in range(1, len(c) - 1)]):
            face.append(list(q) + [-1] * (4 - len(q)))
            mat.append(p[1])
            pid.append(i)
    return np.array(face, int).reshape(-1, 4), np.array(mat, int), np.array(pid, int)


def _uvs(url, geo, own, roots, face, pid):
    f, _h, i = str(url or geo.get("default_uv_set") or "").partition("#")
    doc = own
    if f:
        p = meshview.find(f, roots)
        doc = dazfile.load_json(p) if p else None
    us = meshview._pick((doc or {}).get("uv_set_library"), i)
    v = np.array(((us or {}).get("uvs") or {}).get("values") or [], float).reshape(-1, 2)
    if not len(v):
        return None
    out = np.where(face >= 0, np.minimum(face, len(v) - 1), 0)
    other = np.array(us.get("polygon_vertex_indices") or [], int).reshape(-1, 3)
    if len(other):                                              # (face, point) -> place
        first = np.unique(pid, return_index=True)
        n = int(max(face.max(), other[:, 1].max())) + 1
        keys = pid[:, None].astype(np.int64) * n + np.maximum(face, 0)
        want = other[:, 0].astype(np.int64) * n + other[:, 1]
        o = np.argsort(want)
        at = np.clip(np.searchsorted(want[o], keys), 0, len(o) - 1)
        hit = (want[o][at] == keys) & (face >= 0)
        out = np.where(hit, other[o][at, 2], out)
        del first
    return v[out]


def _tris(face):
    q = np.flatnonzero(face[:, 3] >= 0)
    return np.concatenate([face[:, :3], face[q][:, [0, 2, 3]]]), np.concatenate([np.arange(len(face)), q])


def _chain(order, up, how, centre, names) -> dict:
    """{name of a bone: what takes it from the rest to where ``how`` turns it (as a whole, not on top of the bone above)}"""
    out = {}
    for i in order:
        if i in how and i in centre:
            m, c = np.eye(4), centre[i]
            m[:3, :3] = how[i]
            m[:3, 3] = (out.get(up.get(i), np.eye(4)) @ np.append(c, 1))[:3] - how[i] @ c
            out[i] = m
        elif up.get(i) in out:
            out[i] = out[up[i]]
    return {names[i]: m for i, m in out.items()}


def _stiff(a, b, w):
    """``a`` moved and made larger or smaller as a whole, to be where ``b`` is as well as it can. ``w``: how much each counts"""
    ma, mb = (a * w).sum(0) / w.sum(), (b * w).sum(0) / w.sum()
    size = np.clip(((b - mb) * (a - ma) * w).sum(0) / np.maximum(((a - ma) ** 2 * w).sum(0), 1e-9), .8, 1.25)
    return (a - ma) * size + mb


def _corners(face, uv):
    """(the point of each corner, its texture place, the corners of each face)"""
    f, k = np.nonzero(face >= 0)
    v, t = face[f, k], uv[f, k]
    key = np.concatenate([v[:, None], np.rint(t * 1e5).astype(np.int64)], 1)
    order = np.lexsort(key.T[::-1])
    s = key[order]
    new = np.append(True, (s[1:] != s[:-1]).any(1))
    num = np.empty(len(order), int)
    num[order] = np.cumsum(new) - 1
    first = order[new]
    out = np.full(face.shape, -1)
    out[f, k] = num
    return v[first], t[first], out


def _round(pos, base, dress, uv, mat, n, face) -> tuple:
    """A body or face with four times the faces. Each new point goes with those it lies between."""
    s = Smooth(len(pos), face)
    f = np.where(s.face >= 0, s.face, s.face[:, :1])
    four = np.where(s.face >= 0, 1.0, 0) / s.corners[:, None]
    who = np.concatenate([np.repeat(np.arange(n)[:, None], 4, 1), s.e[:, [0, 1, 0, 0]], f])
    much = np.concatenate([np.tile([1.0, 0, 0, 0], (n, 1)), np.tile([.5, .5, 0, 0], (len(s.e), 1)), four])
    return s.points(pos), s.points(base), s.points(dress[:, None], True)[:, 0], s.uv(uv), mat[s.src], who, much, s.quads


class _Reader:
    def __init__(self, path: str, roots, folder: str, progress=lambda text: None):
        self.path, self.roots, self.folder, self.say = path, list(roots), folder, progress
        doc = dazfile.load_json(path)
        if not isinstance(doc, dict) or not (doc.get("scene") or {}).get("nodes"):
            raise CantDo("%s is not a character that DAZ Studio can load." % os.path.basename(path))
        self.doc = upgrade_skin.settled(doc)
        self.pics = upgrade_skin.Pictures(self.doc, self.roots)
        self.saved: dict = {}
        self._skin, self._maps, self._shells = None, {}, None
        self.home = {}
        for n in self.doc["scene"]["nodes"]:
            for g in n.get("geometries") or ():
                self.home[str(g.get("id"))] = n, g
        rel = {v.lower(): k for k, v in tailor.FIGURES.items()}
        self.figure = ""
        for _i, (n, g) in self.home.items():
            u = unquote(str(n.get("url") or "")).split("#")[0].lower()
            for r, name in rel.items():
                if u.endswith("/" + r):
                    self.figure, self.body = name, (n, g)
        if not self.figure:
            raise CantDo("There is no Genesis figure in %s." % os.path.basename(path))

    # -------------------------------------------------------------- pictures
    def picture(self, ch, most: int, grey=False) -> str:
        """Copies the picture of a setting, not larger than needed. Gives its file."""
        w = self.pics.of(ch) if ch else None
        if not w:
            return ""
        key = w, most, grey
        if key not in self.saved:
            self.saved[key] = ""
            try:
                im = self.pics.open(w)
                if im is not None:
                    im = im.convert("L" if grey else "RGB")
                    if max(im.size) > most:
                        im = im.resize([max(1, round(v * most / max(im.size))) for v in im.size], Image.Resampling.LANCZOS)
                    n = "%s.jpg" % hashlib.sha1(repr(key).encode()).hexdigest()[:14]
                    im.save(os.path.join(self.folder, n), quality=93, subsampling=0)
                    self.saved[key] = n
            except (OSError, ValueError, KeyError) as e:
                applog.log("model: picture %s: %r" % (w, e))
        return self.saved[key]

    def look(self, m: dict, kind: str, pics=None) -> dict:
        ch = {k: c for k, c in upgrade_skin.channels(m)}
        old, self.pics = self.pics, pics or self.pics
        try:
            low = {k.lower(): c for k, c in ch.items()}

            def first(*names):
                return next((low[n] for n in names if n in low), None)

            def value(c, usual):
                v = (c or {}).get("current_value", (c or {}).get("value"))
                return v if isinstance(v, (int, float, list)) else usual
            c = first("diffuse", "diffuse color", "base color")
            v = value(c, [1, 1, 1])
            rough = first("specular lobe 1 roughness", "glossy roughness")
            cut = first("cutout opacity", "opacity strength")
            cut_v = value(cut, 1)
            out = {"kind": kind, "color": tuple(float(x) for x in v[:3]) if isinstance(v, list) else (1.0,) * 3,
                   "base": self.picture(c, SKIN if kind == "skin" else FINE),
                   "relief": self.picture(first("normal map") if self.pics.of(first("normal map") or {}) else first("detail normal map"), FINE)
                   if kind in ("skin", "cloth") else "",
                   "rough": self.picture(rough, FINE, True) if kind == "skin" else "",
                   "cut": self.picture(cut, FINE, True), "shine": float(value(rough, .5)) if not isinstance(value(rough, .5), list) else .5}
            if not isinstance(cut_v, list) and cut_v < .05 and not out["cut"]:
                out["kind"] = "none"
            if kind in ("cloth", "plain"):
                many = [value(first(n), 1) for n in ("horizontal tiles", "vertical tiles")]
                if many != [1, 1]:
                    out["tiles"] = [float(v) if isinstance(v, (int, float)) and v else 1.0 for v in many]
                glass = value(first("refraction weight"), 0)
                if kind == "plain" and not out["base"] and isinstance(glass, (int, float)) and glass > .5:
                    out["kind"] = "clear"
            return out
        finally:
            self.pics = old

    # -------------------------------------------------------------- shape
    def shape(self) -> None:
        self.say("Shape")
        self.fig = tailor.figure_for(self.figure, self.roots)
        if self.fig is None:
            raise CantDo("%s is not in your library." % self.figure)
        body = upgrade.body(self.figure, self.roots)
        dials = {k: v for k, v in upgrade_shape.scene_dials(self.doc).items() if not DIAL_BARE.search("%s %s" % k)}
        look = upgrade_shape.Look(body, dials, self.roots)
        self.dress = dress_line(self.fig)
        self._feet(body, look)
        self.pos = look.posed()
        face = _faces(body.geo)[0]
        self.pos = _even(self.pos, face, np.clip(self.dress / 1.5, 0, 1), 5)
        self.base = _even(self.fig.pos, face, np.clip(self.dress / 1.5, 0, 1), 5)
        self.give = np.zeros_like(self.pos)
        self.centres = {}
        for (b, what), v in look.bones.items():
            if b and what == "center_point":
                self.centres[str(body.nodes[b].get("name") or b)] = np.asarray(v, float)

    def _feet(self, body, look) -> None:
        """High heels: the feet are turned as in the file, by a dial or by hand, and shoes go along with the bones."""
        names = {i: str(n.get("name") or i) for i, n in body.nodes.items()}
        foot = [i for i, n in names.items() if re.fullmatch(r"[lr]_?foot", n, re.I)]
        low = {i for i in body.nodes if any(self._under(body, i, f) for f in foot)}
        self.feet = {names[i] for i in low}
        if not any(n.get("conform_target") and SHOE.search("%s %s" % (n.get("label"), n.get("url"))) for n in self.doc["scene"]["nodes"]):
            low = set()
        by_name: dict = {}
        for n in self.doc["scene"]["nodes"]:
            name = unquote(str(n.get("url") or "")).split("#")[-1]
            if name and unquote(str(n.get("url"))).split("#")[0].lower() == unquote(str(self.body[0].get("url"))).split("#")[0].lower():
                by_name.setdefault(name, upgrade.vec(n, "rotation"))
                size = upgrade._number(n["general_scale"]) if n.get("general_scale") else 1.0
                i = next((i for i in low if names[i] == name), None)
                if i is not None and .2 < size < .98 and (i, "size") not in look.bones:     # toes made small, for a closed shoe
                    look.bones[(i, "size")] = size - 1
        for a in low:                                           # only up and down, and only when both feet do the same: no step
            b = next((x for x in low if names[x][1:] == names[a][1:] and names[x][:1].lower() != names[a][:1].lower()), None)
            if b is None:
                continue
            x, y = (float(by_name.get(i, np.zeros(3))[0]) for i in (a, b))
            if abs(x - y) < 12 and x * y > 0:
                v = look.bones.get((a, "rotation"), np.zeros(3)).copy()
                v[0] += (x + y) / 2
                look.bones[(a, "rotation")] = v
        self.flat = look.posed(without=low)
        before = look.stands
        rig = upgrade_pose.Rig(body)
        self.raised = {}                                        # {id of a shoe: how the foot stood when it was made}
        if low:
            rest = {i: rig.c[i] for i in rig.sorted}
            now = {i: (before[i] @ np.append(c + look.bones.get((i, "center_point"), np.zeros(3)), 1))[:3] for i, c in rest.items() if i in before}
            for shoe, how in self._made(body, names, low).items():
                self.raised[shoe] = [_chain(rig.sorted, body.up, how, c, names) for c in (rest, now)]
                look.posed()
                turned = look.stands
                for f in (i for i in low if names[i].lower().endswith("foot")):
                    x = upgrade.angles(how.get(f, np.eye(3)))[0]
                    if abs(x) < 5 or abs(upgrade.angles((turned[f] @ np.linalg.inv(before[f]))[:3, :3])[0]) > 5:
                        continue                                # the file says how the foot stands
                    toes = next((i for i in low if re.fullmatch(r"[lr]_?toes?", names[i], re.I) and self._under(body, i, f)), None)
                    for i, v in ((f, x), (toes, (upgrade.angles(how.get(toes, np.eye(3)))[0] if toes else 0) - x)):
                        if i:
                            look.bones[(i, "rotation")] = look.bones.get((i, "rotation"), np.zeros(3)) + (v, 0, 0)
        look.posed()
        self.turned = {names[i]: look.stands[i] @ np.linalg.inv(before[i]) for i in body.nodes if i in look.stands}

    def _made(self, body, names, low) -> dict:
        """Some shoes are made on a foot that is raised already: their bones say so. {id: {bone of the figure: its turn}}"""
        out, nodes = {}, self.doc["scene"]["nodes"]
        for top in nodes:
            if not (top.get("conform_target") and SHOE.search("%s %s" % (top.get("label"), top.get("url")))):
                continue
            file = unquote(str(top.get("url") or "")).split("#")[0].lower()
            path = meshview.find(str(top.get("url") or "").split("#")[0], self.roots)
            doc = dazfile.load_json(path) if path else None
            own = {str(n.get("name") or n.get("id")): n for n in (doc or {}).get("node_library") or ()}
            here = {str(n.get("name") or unquote(str(n.get("url"))).split("#")[-1]): n for n in nodes
                    if unquote(str(n.get("url") or "")).split("#")[0].lower() == file}
            how = {}
            for i in low:
                n = own.get(names[i])
                if not n:
                    continue
                o = upgrade.vec(n, "orientation")
                for c in (here.get(names[i]) or {}).get("orientation") or ():
                    if c.get("id") in ("x", "y", "z") and "current_value" in c:
                        o["xyz".index(c["id"])] = upgrade._number(c)
                how[i] = upgrade.turn(o) @ upgrade.turn(upgrade.vec(body.nodes[i], "orientation")).T
            if any(abs(upgrade.angles(m)[0]) > 5 for i, m in how.items() if names[i].lower().endswith("foot")):
                out[str(top.get("id"))] = how
        return out

    @staticmethod
    def _under(body, i, top) -> bool:
        k = 0
        while i and i != top and k < 60:
            i, k = body.up.get(i), k + 1
        return i == top

    def _shoe(self, base, pos, joints, weights, tri, shoe=""):
        """Shoes keep their shape: they turn with the foot. The skin goes in where it would come through."""
        rest, now = self.raised.get(shoe) or ({}, {})           # it was made on a raised foot: look for the skin there
        plain = upgrade.move(self.fig.pos, upgrade.blend(rest, self.fig.joints, self.fig.skin)) if rest else self.fig.pos
        flat = upgrade.move(self.flat, upgrade.blend(now, self.fig.joints, self.fig.skin)) if rest else self.flat
        far, i = (tailor.Near(plain, 1.5) if rest else self.fig.near).query(base, 12)
        w = 1 / (far + 1 + .5 * far[:, :1]) ** 2
        w /= w.sum(1, keepdims=True)
        out = base + ((flat - plain)[i] * w[..., None]).sum(1)
        size = np.ptp(self.fig.pos[:, 1]) / 170
        much = np.clip((15 * size - base[:, 1]) / (5 * size), 0, 1)[:, None]    # all but the shaft of a boot stays as stiff as it is
        for side in (base[:, 0] >= 0, base[:, 0] < 0):
            k = np.flatnonzero(side & (much[:, 0] > 0))
            if len(k) > 3:
                out[k] += (_stiff(base[k], out[k], much[k]) - out[k]) * much[k]
        if joints:
            out = upgrade.move(out, upgrade.blend({k: m @ np.linalg.inv(now[k]) if k in now else m for k, m in self.turned.items()}, joints, weights))
        else:
            out = pos
        # where it is now: at rest the front of a high heel looks up, and the toes are not in it
        # a lid inside the shaft of a boot is made to be in the leg: the leg stays as it is
        k = [i for i, j in enumerate(self.fig.joints) if j in self.feet]
        foot = np.clip(self.fig.skin[:, k].sum(1) * 2, 0, 1)
        skin = tailor_fix.Skin(plain, self.fig.tri)
        near = skin.near.query(base, tailor_fix.Bound.MANY)[1]
        lid = (tailor_fix.over(base, near, skin)[0] < -.8 * size) & (foot[near[:, 0]] < 1)
        to = np.cumsum(~lid) - 1
        all_of_it, out, tri = out, out[~lid], to[tri[~lid[tri].any(1)]]
        most = 1 + 2.5 * foot
        b = tailor_fix.Bound(out, tri, tailor_fix.Skin(self.pos, self.fig.tri))
        best = self.pos + self.give
        least = tailor_fix.poking(out, b, tailor_fix.Skin(best, self.fig.tri)).sum()
        low = np.flatnonzero(self.pos[:, 1] < self.pos[:, 1].min() + 30 * size)
        middle = np.zeros_like(self.pos)                        # toes are thin: they go in towards their middle, not through each other
        middle[low] = self.pos[low[tailor.Near(self.pos[low], 1.5).query(self.pos[low], 60)[1]]].mean(1) - self.pos[low]
        middle /= np.maximum(np.linalg.norm(middle, axis=1, keepdims=True), 1e-9)
        for inner in (False, True):
            body, now = best, tailor_fix.Skin(best, self.fig.tri)
            for _ in range(5):
                if least < .1:
                    break
                into = tailor_fix.under(out, tri, now, .05, b)
                gone = np.linalg.norm(body - self.pos, axis=1)
                way = middle if inner else -now.normal
                body = body + way * np.clip(into, 0, np.maximum(most - gone, 0))[:, None]
                now = tailor_fix.Skin(body, self.fig.tri)
                left = tailor_fix.poking(out, b, now).sum()
                if left < least:
                    best, least = body, left
        self.give = best - self.pos
        return all_of_it

    def carried(self, p, stiff=False):
        """Points beside the body go with it. (where they are on this model, which points of the body they go with, how much)"""
        d = self.pos - self.fig.pos
        if stiff:                                               # eyes and teeth move and grow as a whole
            out = p.copy()
            for side in ([p[:, 0] >= 0, p[:, 0] < 0] if stiff == "two" else [np.ones(len(p), bool)]):
                q = p[side]
                k = np.unique(self.fig.near.query(q, 1)[1])
                a, b = self.fig.pos[k], self.pos[k]
                ma, mb = a.mean(0), b.mean(0)
                s = np.linalg.norm(b - mb) / max(np.linalg.norm(a - ma), 1e-9)
                out[side] = (q - ma) * s + mb
            _d, i = self.fig.near.query(p, 1)
            return out, np.repeat(i, 4, 1), np.tile([1.0, 0, 0, 0], (len(p), 1))
        far, i = self.fig.near.query(p, 12)
        w = 1 / (far + .4 + .3 * far[:, :1]) ** 2
        w /= w.sum(1, keepdims=True)
        return p + (d[i] * w[..., None]).sum(1), i[:, :4], w[:, :4] / w[:, :4].sum(1, keepdims=True)

    # -------------------------------------------------------------- things
    def thing(self, name, dsf_url, mats, uv_url="", kind_of=None, stiff=False, round_=False, geo=None, put=None, own=None, shoe="") -> Thing | None:
        """``mats``: {surface: look}. ``geo``: its mesh when the scene itself has it. ``put``: a matrix that places it"""
        doc = own or self.doc
        if geo is None:
            p = meshview.find(dsf_url.split("#")[0], self.roots)
            doc = dazfile.load_json(p) if p else None
            geo = ((doc or {}).get("geometry_library") or [None])[0]
        if not geo:
            return None
        pts = np.array((geo.get("vertices") or {}).get("values") or [], float).reshape(-1, 3)
        if put is not None and len(pts):
            pts = pts @ put[:3, :3].T + put[:3, 3]
        face, mat, pid = _faces(geo)
        if not len(pts) or not len(face):
            return None
        uv = _uvs(uv_url, geo, doc, self.roots, face, pid)
        if uv is None:
            uv = np.zeros((len(face), 4, 2))
        names = (geo.get("polygon_material_groups") or {}).get("values") or ["default"]
        kinds = [(mats.get(n) or {"kind": "none"})["kind"] for n in names]
        keep = np.array([kinds[m] != "none" for m in mat])
        if not keep.any():
            return None
        face, mat, uv = face[keep], mat[keep], uv[keep]
        for k, n in enumerate(names):                           # a weave that is repeated
            if (mats.get(n) or {}).get("tiles"):
                uv[mat == k] *= mats[n]["tiles"]
        if name == "body":
            pos, base, who = self.pos, self.base, np.repeat(np.arange(len(pts))[:, None], 4, 1)
            much, dress = np.tile([1.0, 0, 0, 0], (len(pts), 1)), self.dress
        else:
            used = np.unique(face[face >= 0])
            to = np.full(len(pts) + 1, -1)
            to[used] = np.arange(len(used))
            face, base = to[face], pts[used]
            pos, who, much = self.carried(base, stiff)
            if name.startswith(WORN + "cloth") and SHOE.search(name) and self._on_foot(base):
                got = tailor._skin(doc, len(pts), str(geo.get("id")))
                joints, weights = self._bones_of(doc, got[0]) if got else [], got[1][used] if got else None
                pos = self._shoe(base, pos, joints, weights, _tris(face)[0], shoe)
            elif name.startswith(WORN + "cloth"):
                pos = self._over_skin(base, pos, _tris(face)[0])
                if pos is None:
                    applog.log("model: %s does not fit the way the model stands, left out" % name[len(WORN):])
                    return None
            dress = np.full(len(used), -50.0)
        if round_:
            pos, base, dress, uv, mat, who, much, face = _round(pos, base, dress, uv, mat, len(who), face)
        uv = uv - np.floor(uv[:, :3].mean(1) + 1e-9)[:, None]       # each surface has its own picture
        pick, tuv, cf = _corners(face, uv)
        tri = _tris(face)[0]
        ct, cm = _tris(cf)
        sheets, done = [], {}
        for k, n in enumerate(names):
            t = ct[mat[cm] == k]
            lo = {a: b for a, b in (mats.get(n) or {}).items() if a != "tiles"}
            if not len(t) or not lo or lo["kind"] == "none":
                continue
            key = json.dumps(lo, sort_keys=True)
            if key in done:
                done[key].idx = np.concatenate([done[key].idx, t])
            else:
                done[key] = Sheet(idx=t, **lo)
                sheets.append(done[key])
        return Thing(name, pos, base, tri, pick, tuv, who, much, dress, sheets)

    def scene_looks(self, gid, kind_of) -> tuple[dict, str]:
        out, uv = {}, ""
        for m in self.doc["scene"].get("materials") or ():
            if design._id(m.get("geometry")) != gid:
                continue
            for g in m.get("groups") or ():
                out[g] = self.look(m, kind_of(g))
                uv = uv or str(m.get("uv_set") or "")
        return out, uv

    def _full(self, m) -> dict:
        """The settings of a material with those its file has it from."""
        f, _h, i = unquote(str(m.get("url") or "")).partition("#")
        p = meshview.find(f, self.roots) if f else None
        doc = (dazfile.load_json(p) if p else None) if f else self.doc
        own = next((x for x in (doc or {}).get("material_library") or () if unquote(str(x.get("id") or "")) == i), None)
        if not own:
            return m
        have = {k for k, _c in upgrade_skin.channels(m)}
        more = [{"channel": dict(c, id=k)} for k, c in upgrade_skin.channels(own) if k not in have]
        return {**m, "extra": [*(m.get("extra") or ()), {"type": "studio_material_channels", "channels": more}]}

    def coats(self, node) -> list:
        """Tattoos, cuts, blood and paint that lie on a part as a shell: [{surface: its material}], the lowest first."""
        out = []
        if self._shells is None:                                # looked for once: every node that has to be asked reads a file
            self._shells = [(n, shells.of(n, self.doc, self.roots)) for n in self.doc["scene"]["nodes"]]
        for n, shell in self._shells:
            if shell is None or not shell.seen() or BARE.search("%s %s" % (n.get("url"), n.get("label"))):
                continue
            if (self.body[0] if shell.on_selected() else self._node(shell.on)) is not node:
                continue
            ids, one = {str(g.get("id")) for g in n.get("geometries") or ()}, {}
            for m in self.doc["scene"].get("materials") or ():
                if design._id(m.get("geometry")) in ids:
                    full = self._full(m)
                    low = {k.lower(): c for k, c in upgrade_skin.channels(full)}
                    glass = (low.get("refraction weight") or {}).get("current_value", 0)
                    if m.get("uv_set") or isinstance(glass, (int, float)) and glass > .5:       # water, or it has other places
                        continue
                    for g in m.get("groups") or ():
                        if shell.shows(g):
                            one[g] = {**full, "_hidden": shell.hidden, "_uv": shell.uvs.get(g, "")}
            if one:
                self.say(str(n.get("label") or "Tattoo"))
                out.append(one)
        return out

    def with_coats(self, looks: dict, node) -> dict:
        """The looks of a part with everything that lies on it as a shell: one mesh, one picture."""
        coats = self.coats(node)
        return self.painted(looks, coats, node) if coats else looks

    def painted(self, looks: dict, coats: list, node=None) -> dict:
        """The looks of a part with its shells painted on: their color, and the relief of cuts and scars."""
        node = node or self.body[0]
        out = dict(looks)
        for g, lo in looks.items():
            if lo["kind"] in ("none", "clear", "hair") or lo.get("tiles"):      # a weave that is repeated would repeat the tattoo
                continue
            im = relief = None
            for c in coats:
                if g not in c:
                    continue
                try:
                    im, relief = self._paint(im, relief, lo, c[g], g, node)
                except (OSError, ValueError, KeyError) as e:
                    applog.log("model: a shell on %s: %r" % (g, e))
            key = repr((g, lo, [(design._id(c.get(g, {}).get("geometry")), design._id(c.get(g, {}).get("id"))) for c in coats]))
            for what, x in (("base", im), ("relief", relief)):
                if x is not None:
                    n = "%s.jpg" % hashlib.sha1((what + key).encode()).hexdigest()[:14]
                    x.save(os.path.join(self.folder, n), quality=93, subsampling=0)
                    out[g] = {**out[g], what: n, **({"color": (1.0, 1.0, 1.0)} if what == "base" else {})}
        return out

    def _paint(self, im, relief, lo, m, surface, node) -> tuple:
        """``im``, ``relief``: what was painted so far, None: nothing. Gives them with one more coat, or as they were when that
        shows nothing"""
        low = {k.lower(): c for k, c in upgrade_skin.channels(m)}
        c = next((low[k] for k in ("diffuse", "diffuse color", "base color") if k in low), {})
        cut = next((low[k] for k in ("cutout opacity", "opacity strength") if k in low), {})
        same = im, relief

        def value(x, usual):
            v = x.get("current_value", x.get("value", usual))
            return v if v is not None else usual
        much = value(cut, 1)
        w = self.pics.of(cut)
        if isinstance(much, list) or much < .02:
            return same
        mask = self.pics.open(w) if w else None
        if w and mask is None:
            return same                                         # its picture is missing: all of the skin would be covered
        if mask is not None:
            mask = mask.convert("L")
            if mask.getextrema()[1] < 6:
                return same
        if m.get("_uv") and self._to_uv(node, surface, m["_uv"]) is None:
            applog.log("model: a shell on %s uses the UV set %s, which is not in the library" % (surface, m["_uv"]))
            return same
        if im is None:
            if lo["base"]:
                with Image.open(os.path.join(self.folder, lo["base"])) as f:
                    im = f.convert("RGB")
                if tuple(lo["color"]) != (1.0, 1.0, 1.0):
                    im = im.point([min(255, round(i * lo["color"][b])) for b in range(3) for i in range(256)])
            else:
                im = Image.new("RGB", (SKIN // 2,) * 2, tuple(round(255 * v) for v in lo["color"]))
        else:
            im = im.copy()
        size = im.size

        def place(x):
            return self._placed(x, node, surface, m.get("_uv"), size)
        v = value(c, [1, 1, 1])
        v = [float(x) for x in v[:3]] if isinstance(v, list) else [1.0] * 3
        w = self.pics.of(c)
        top = self.pics.open(w) if w else None
        if top is not None:
            top = place(top.convert("RGB"))
            if v != [1.0] * 3:
                top = top.point([min(255, round(i * v[b])) for b in range(3) for i in range(256)])
        else:
            top = Image.new("RGB", size, tuple(round(255 * x) for x in v))
        mask = Image.new("L", size, 255) if mask is None else place(mask)
        if m.get("_hidden"):
            mask = ImageChops.multiply(mask, self._shown_part(node, surface, m["_hidden"], size))
        mask = mask.point([min(255, round(i * much)) for i in range(256)])
        im.paste(top, (0, 0), mask)

        bump = low.get("normal map") or {}
        w, much = self.pics.of(bump), value(bump, 1)
        top = self.pics.open(w) if w and isinstance(much, (int, float)) and much > .02 else None
        if top is not None:                                     # the edges of a cut, a scar that stands out
            flat = (128, 128, 255)
            if relief is None and lo["relief"]:
                with Image.open(os.path.join(self.folder, lo["relief"])) as f:
                    relief = f.convert("RGB")
            relief = Image.new("RGB", tuple(min(x, FINE) for x in size), flat) if relief is None else relief.copy()
            top = place(top.convert("RGB")).resize(relief.size, Image.Resampling.LANCZOS)
            top = Image.blend(Image.new("RGB", relief.size, flat), top, min(1.0, float(much)))
            relief.paste(top, (0, 0), mask.resize(relief.size, Image.Resampling.LANCZOS))
        return im, relief

    def _layout(self, node) -> tuple:
        """How a part's surfaces lie on their pictures: its mesh, faces, surfaces, places and the numbers of its polygons."""
        k = str(node.get("id"))
        if k not in self._maps:
            g = next(g for g in node["geometries"])
            f = unquote(str(node.get("url") or "")).split("#")[0]
            p = self.fig.path if node is self.body[0] else meshview.find(f, self.roots) if f else None
            doc = dazfile.load_json(p) if p else self.doc
            i = unquote(str(g.get("url") or "")).split("#")[-1]
            lib = doc.get("geometry_library") or ()
            geo = next((x for x in lib if unquote(str(x.get("id") or "")) == i), lib[0])
            face, mat, pid = _faces(geo)
            uv = next((str(m["uv_set"]) for m in self.doc["scene"].get("materials") or ()
                       if design._id(m.get("geometry")) == str(g.get("id")) and m.get("uv_set")), "")
            self._maps[k] = geo, doc, face, mat, pid, _uvs(uv, geo, doc, self.roots, face, pid), uv
        return self._maps[k]

    def _to_uv(self, node, surface, name) -> str | None:
        """The UV set that a shell uses on a surface: "" when it is the part's own, None when it can't be found."""
        geo, *_x, uv = self._layout(node)
        own = unquote((uv or str(geo.get("default_uv_set") or "")).split("#")[-1])
        if not name or name.lower() == own.lower():
            return ""
        return shells.uv_file(geo, name, self.roots) or None

    def _placed(self, im, node, surface, name, size) -> Image.Image:
        """A picture of a shell as it has to lie on the picture of the part below. They only differ with another UV set."""
        url = self._to_uv(node, surface, name)
        if not url:
            return im.resize(size, Image.Resampling.LANCZOS)
        geo, doc, face, mat, pid, uv, _u = self._layout(node)
        names = (geo.get("polygon_material_groups") or {}).get("values") or []
        there = _uvs(url, geo, doc, self.roots, face, pid)
        if uv is None or there is None or surface not in names:
            return im.resize(size, Image.Resampling.LANCZOS)
        of = np.flatnonzero(mat == names.index(surface))
        a = np.asarray(im)
        out = np.zeros((size[1], size[0]) + a.shape[2:], a.dtype)
        for corners in ((0, 1, 2), (0, 2, 3)):
            k = of[face[of][:, corners[-1]] >= 0]
            if not len(k):
                continue
            here, src = uv[k][:, corners], there[k][:, corners]
            here, src = here - np.floor(uv[k][:, :3].mean(1))[:, None], src - np.floor(there[k][:, :3].mean(1))[:, None]
            src = meshview.to_pixels(src, im.width, im.height)
            for t, x, y, b in meshview.raster(meshview.to_pixels(here, *size), 0, 0, *size, 1.0):
                q = np.rint((src[t] * b[..., None]).sum(1)).astype(int)
                out[y, x] = a[np.clip(q[:, 1], 0, im.height - 1), np.clip(q[:, 0], 0, im.width - 1)]
        return Image.fromarray(out)

    def _shown_part(self, node, surface, hidden, size) -> Image.Image:
        """Where on the picture of a surface the parts of the body are that a shell shows. ``hidden``: the names of the others"""
        geo, _d, face, mat, pid, uv, _u = self._layout(node)
        part = np.array([p[0] for p in geo["polylist"]["values"]])[pid]
        parts, names = ((geo.get(k) or {}).get("values") or [] for k in ("polygon_groups", "polygon_material_groups"))
        if uv is None or surface not in names:
            return Image.new("L", size, 255)
        of = mat == names.index(surface)
        no = np.array([n in hidden for n in parts] or [False])
        out = Image.new("L", size, 0)
        pen = ImageDraw.Draw(out)
        for k in np.flatnonzero(of & ~no[np.minimum(part, len(no) - 1)]):
            q = uv[k][face[k] >= 0]
            q = q - np.floor(q[:3].mean(0))
            pen.polygon([(x * size[0], (1 - y) * size[1]) for x, y in q], fill=255, outline=255)
        return out

    def all(self) -> Wearer:
        self.shape()
        self.say("Skin")
        n, g = self.body

        def of_body(s):
            low = s.lower()
            return ("clear" if re.search("moisture|cornea|tear", low) else "eye" if re.search("iris|sclera|pupil|^eye(?!lash|sock)", low) else
                    "hair" if re.search("lash|brow", low) else "skin")
        looks, uv = self.scene_looks(str(g["id"]), of_body)
        if not looks:
            raise CantDo("%s has no skin of its own." % os.path.basename(self.path))
        skin = {k: v for k, v in looks.items() if v["kind"] == "skin"}
        looks = {**looks, **self.with_coats(skin, n)}
        things = [self.thing("body", unquote(str(n["url"])), looks, uv, round_=True)]
        if things[0] is None:
            raise CantDo("%s has no skin that can be shown." % os.path.basename(self.path))
        have = set()
        for gid, (node, _g) in self.home.items():
            if node is n:
                continue
            u = unquote(str(node.get("url") or ""))
            text = "%s %s" % (u, node.get("label") or "")
            if BARE.search(text):
                continue
            p = meshview.find(u.split("#")[0], self.roots) if u.split("#")[0] else None
            doc = dazfile.load_json(p) if p else None
            kind = " ".join(str((x.get("presentation") or {}).get("type") or "") for x in (doc or {}).get("node_library") or ()
                            if x.get("type") == "figure")
            t = self._add(text, kind, u, gid, have, node)
            if t is None and "/tear" not in kind.lower():
                try:
                    t = self._worn(node, _g, doc, gid)
                except (ValueError, IndexError, KeyError, TypeError, AttributeError) as e:
                    applog.log("model: %s was left out: %r" % (text, e))
            if t is not None:
                things.append(t)
        if self.figure == "Genesis 9":
            things += [t for t in (self._usual(w) for w in FACE if w not in have) if t is not None]
        if np.abs(self.give).max() > .01:
            b = things[0]
            b.give = (self.give[b.who] * b.much[..., None]).sum(1)
        return Wearer(os.path.splitext(os.path.basename(self.path))[0], self.figure, self.pos, self.centres, things)

    def _add(self, text, kind, url, gid, have, node):
        def one(k):
            return lambda s: k

        def looks_of(kind_of):
            looks, uv = self.scene_looks(gid, kind_of)
            return self.with_coats(looks, node), uv
        low = (kind + " " + text).lower()
        if "/tear" in kind.lower():
            return None
        if "face/eyes" in low:
            have.add("Eyes")
            looks, uv = looks_of(lambda s: "clear" if "moisture" in s.lower() else "eye")
            return self.thing("eyes", url, looks, uv, stiff="two")
        if "face/mouth" in low:
            have.add("Mouth")
            return self.thing("mouth", url, *looks_of(one("plain")), stiff="one")
        if "lash" in low or "brow" in low or "beard" in low:
            if "lash" in low:
                have.add("Eyelashes")
            return self.thing("lashes", url, *looks_of(one("hair")))
        if "follower/hair" in low or " hair" in low:
            self.say("Hair")
            return self.thing("hair", url, *looks_of(one("hair")))
        return None

    # -------------------------------------------------------------- what it wears
    def _node(self, ref) -> dict | None:
        ref = unquote(str(ref or "")).lstrip("#")
        return next((x for x in self.doc["scene"]["nodes"] if unquote(str(x.get("id") or "")) == ref), None) if ref else None

    def _centre(self, node, doc=None) -> np.ndarray:
        """Where a node turns, as its file has it."""
        if node.get("center_point"):
            return upgrade.vec(node, "center_point")
        f, _h, i = unquote(str(node.get("url") or "")).partition("#")
        if doc is None:
            p = meshview.find(f, self.roots) if f else None
            doc = dazfile.load_json(p) if p else self.doc
        own = next((x for x in (doc or {}).get("node_library") or () if unquote(str(x.get("id") or "")) == i), None)
        return upgrade.vec(own, "center_point") if own else np.zeros(3)

    def _put(self, node, doc=None, deep=0) -> np.ndarray | None:
        """The matrix that places a prop that hangs on the figure, or on something it wears. None: it does not hang on it"""
        up = self._node(node.get("parent"))
        if up is None or deep > 40:
            return None
        c, up_c = self._centre(node, doc), self._centre(up)
        out = np.eye(4)
        if up is not self.body[0]:
            if up.get("geometries") and not up.get("conform_target"):
                out = self._put(up, None, deep + 1)
            else:                                               # a bone, or something that follows the body: has it the figure above?
                x, k = up, 0
                while x is not None and x is not self.body[0] and k < 80:
                    x, k = self._node(x.get("conform_target") or x.get("parent")), k + 1
                out = out if x is self.body[0] else None
            if out is None:
                return None
        size = upgrade.vec(node, "scale", 1.0) * (upgrade._number(node["general_scale"]) if node.get("general_scale") else 1.0)
        o = upgrade.turn(upgrade.vec(node, "orientation"))
        order = str(node.get("rotation_order") or "XYZ")
        r = o @ upgrade.turn(upgrade.vec(node, "rotation"), order) @ np.diag(size) @ o.T
        return out @ upgrade.about(r, c, upgrade.vec(node, "translation") + up_c)

    def _worn(self, node, g, doc, gid) -> Thing | None:
        """Clothes, shoes, jewelry and other things that are on the figure."""
        if any(n is node and x is not None for n, x in self._shells or ()):       # never a mesh of its own: it is painted on what it lies on
            return None
        geo = None
        if doc is None:
            i = unquote(str(g.get("url") or "")).split("#")[-1]
            geo = next((x for x in self.doc.get("geometry_library") or () if unquote(str(x.get("id") or "")) == i), None)
        else:
            geo = (doc.get("geometry_library") or [None])[0]
        if not geo or BARE.search("%s %s" % (geo.get("id"), geo.get("name"))):
            return None
        put = follows = None
        if not node.get("conform_target"):
            put = self._put(node, doc)
            if put is None:
                return None
            up = self._node(node.get("parent"))
            if up is not self.body[0] and str(up.get("url") or "").startswith("#") and not up.get("geometries"):
                follows = np.eye(4)                             # hangs on a spot of the cloth that only DAZ Studio finds
        elif self._node(node.get("conform_target")) is not self.body[0]:
            return None                                         # goes with the eyes, the mouth or the hair
        label = str(node.get("label") or node.get("name") or "")
        first = next(iter((doc or {}).get("node_library") or ()), {})
        kind = str((first.get("presentation") or {}).get("type") or "").lower()
        pts = np.array((geo.get("vertices") or {}).get("values") or [], float).reshape(-1, 3)
        if not len(pts):
            return None
        if follows is not None:                                 # makers model such things where they belong
            put = follows
            if np.median(self.fig.near.query(pts, 1)[0]) > 12:
                return None
        if put is not None:
            pts = pts @ put[:3, :3].T + put[:3, 3]
        far, i = (x[:, 0] for x in self.fig.near.query(pts, 1))
        if np.median(far) > 30:
            return None
        part = "anatomy" in (kind + " " + str(node.get("url"))).lower() or bool((geo.get("graft") or {}).get("vertex_count"))
        if part:                                                # ears and horns; nothing of the body below
            top = [k for k, j in enumerate(self.fig.joints) if tailor._is_below(self.fig.bones, j, ["head"])]
            if not top or (self.fig.skin[:, top].sum(1)[i] < .5).any():
                return None
        what = "skin" if part else "cloth" if put is None and re.search("wardrobe|^$|^follower$", kind) else "plain"
        self.say(label)
        looks, uv = self.scene_looks(gid, lambda s: "plain" if part else what)
        looks = self.with_coats(looks, node)
        what = "cloth " if what == "cloth" else "thing "
        if put is not None:
            x = self._node(node.get("parent"))
            while x is not None and not x.get("conform_target"):
                x = self._node(x.get("parent"))
            if x is not None:
                what = "part %s > " % (x.get("label") or x.get("name") or "")
        return self.thing(WORN + what + label, "", looks, uv, geo=geo, put=put,
                          stiff="one" if put is not None else False, own=doc, shoe=str(node.get("id")))

    def _on_foot(self, base) -> bool:
        """Whether something goes down to the feet, and a good part of it is there."""
        k = [i for i, j in enumerate(self.fig.joints) if j in self.feet]
        i = self.fig.near.query(base, 1)[1][:, 0]
        return bool(k) and (self.fig.skin[:, k].sum(1)[i] > .5).mean() > .25

    def _bones_of(self, doc, joints) -> list:
        """For each bone of a shoe the figure's one it follows: its own name, or the next one above it."""
        up = {}
        nodes = doc.get("node_library") or ()
        names = {str(n.get("id")): str(n.get("name") or n.get("id")) for n in nodes}
        for n in nodes:
            u = design._id(n.get("parent"))
            up[str(n.get("name") or n.get("id"))] = names.get(u, u)
        out = []
        for j in joints:
            k = 0
            while j not in self.turned and j in up and k < 30:
                j, k = up[j], k + 1
            out.append(j)
        return out

    def _over_skin(self, base, pos, tri):
        """Clothes the model wears, kept off its skin. None: they are made for feet that stand on heels, or the like"""
        rest = self.fig.as_skin()
        if self._skin is None:
            self._skin = tailor_fix.Skin(self.pos, self.fig.tri)
        b = tailor_fix.Bound(base, tri, rest)
        deep = tailor_fix.poking(base, b, rest)
        if len(deep) > .06 * len(base) and np.percentile(deep, 80) > 1:
            return None
        return tailor_fix.lift(pos, b, self._skin, .12)[0]

    def _usual(self, what) -> Thing | None:
        """Eyes, teeth and lashes that DAZ Studio only adds when it loads the character."""
        url = "/data/Daz 3D/Genesis 9/%s.dsf" % FACE[what]
        p = meshview.find(url, self.roots)
        own = dazfile.load_json(p) if p else None
        if not own:
            return None
        _s, m = upgrade_eyes.addon(self.doc, {"Eyelashes": "eyelashes"}.get(what, what.lower()))
        of = upgrade_eyes._load((m or {}).get("PresetFile"), self.roots)
        mats, pics = own.get("material_library") or [], upgrade_skin.Pictures(own, self.roots)
        if of:
            of = upgrade_skin.settled(of)
            mats, pics = (of.get("scene") or {}).get("materials") or mats, upgrade_skin.Pictures(of, self.roots)
        looks = {}
        kind = {"Eyes": "eye", "Mouth": "plain", "Eyelashes": "hair"}[what]
        for x in mats:
            for g in x.get("groups") or [unquote(str(x.get("id") or ""))]:
                looks[g] = self.look(x, "clear" if "moisture" in g.lower() else kind, pics)
        return self.thing(what.lower(), url, looks, stiff={"Eyes": "two", "Mouth": "one"}.get(what, False))


def plain(fig: tailor.Figure) -> Wearer:
    """The figure as DAZ made it, for clothes nobody has a model for."""
    if getattr(fig, "_plain", None) is None:
        face = _faces(dazfile.load_json(fig.path)["geometry_library"][0])[0]
        dress = dress_line(fig)
        base = _even(fig.pos, face, np.clip(dress / 1.5, 0, 1), 5)
        pos, base, dress, uv, _mat, who, much, face = _round(
            base, base, dress, np.zeros((len(face), 4, 2)), np.zeros(len(face), int), len(base), face)
        pick, uv, cf = _corners(face, uv)
        fig._plain = Wearer("", fig.name, fig.pos, {}, [
            Thing("body", pos, base, _tris(face)[0], pick, uv, who, much, dress,
                  [Sheet("skin", _tris(cf)[0], (.80, .64, .55), shine=.62)])])
    return fig._plain


# ------------------------------------------------------------------ keeping it
def _home() -> str:
    return os.path.join(config.HOME, "models")


@functools.lru_cache(None)
def _made_by() -> str:
    """What stands for the code that reads a model. With the user's own changes in it the kept models are read again, too:
    who changes this file wouldn't think of VERSION, and would see no difference."""
    out = hashlib.sha1(b"%d" % VERSION)
    for m in (__file__, shells.__file__, upgrade_shape.__file__, upgrade_skin.__file__, upgrade_eyes.__file__):
        try:
            with open(m, "rb") as fh:
                out.update(fh.read().replace(b"\r\n", b"\n"))
        except OSError:                 # the installed program has no such files
            pass
    return out.hexdigest()


def _key(path: str) -> str:
    s = os.stat(path)
    return hashlib.sha1(("%s|%s|%d|%d" % (_made_by(), os.path.normcase(os.path.abspath(path)), s.st_size, int(s.st_mtime))).encode()).hexdigest()[:16]


def _write(folder: str, w: Wearer) -> None:
    arrays, info = {"pos": w.pos.astype(np.float32)}, {"name": w.name, "figure": w.figure, "things": []}
    info["centres"] = {k: v.tolist() for k, v in w.centres.items()}
    for i, t in enumerate(w.things):
        for k in ("pos", "base", "tri", "pick", "uv", "who", "much", "dress", "give"):
            v = getattr(t, k)
            if v is not None:
                arrays["%d_%s" % (i, k)] = v.astype(np.float32 if v.dtype.kind == "f" else np.int32)
        sheets = []
        for j, s in enumerate(t.sheets):
            arrays["%d_s%d" % (i, j)] = s.idx.astype(np.int32)
            sheets.append({k: v for k, v in vars(s).items() if k != "idx"})
        info["things"].append({"name": t.name, "sheets": sheets})
    np.savez(os.path.join(folder, "mesh.npz"), **arrays)
    with open(os.path.join(folder, "model.json"), "w", encoding="utf-8") as fh:         # last: with it the folder counts as done
        json.dump(info, fh)


def _read(folder: str) -> Wearer | None:
    try:
        with open(os.path.join(folder, "model.json"), encoding="utf-8") as fh:
            info = json.load(fh)
        things = []
        with np.load(os.path.join(folder, "mesh.npz")) as z:
            for i, t in enumerate(info["things"]):
                a = {k: z["%d_%s" % (i, k)] if "%d_%s" % (i, k) in z else None for k in ("pos", "base", "tri", "pick", "uv", "who", "much", "dress", "give")}
                sheets = []
                for j, s in enumerate(t["sheets"]):
                    s["color"] = tuple(s["color"])
                    for k in ("base", "relief", "rough", "cut"):
                        s[k] = os.path.join(folder, s[k]) if s[k] else ""
                    sheets.append(Sheet(idx=z["%d_s%d" % (i, j)], **s))
                things.append(Thing(t["name"], sheets=sheets, **a))
            return Wearer(info["name"], info["figure"], z["pos"].astype(float), {k: np.array(v) for k, v in info["centres"].items()}, things)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _forget_old(keep: str) -> None:
    import shutil
    try:
        d = [os.path.join(_home(), n) for n in os.listdir(_home())]
        d = sorted((p for p in d if os.path.isdir(p) and p != keep and os.path.basename(p) != "cloth"), key=os.path.getmtime, reverse=True)
        for p in d[KEEP - 1:]:
            shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


_SHOWN: dict = {}


def load(path: str, roots, progress=lambda text: None) -> Wearer:
    """The model of a character's file; the last one stays in memory."""
    if not os.path.isfile(path):
        raise CantDo("The file of the model was not found:\n%s" % path)
    key = _key(path)
    if key in _SHOWN:
        return _SHOWN[key]
    folder = os.path.join(_home(), key)
    w = _read(folder)
    if w is None:
        os.makedirs(folder, exist_ok=True)
        r = _Reader(path, roots, folder, progress)
        _write(folder, r.all())
        w = _read(folder)
        if w is None:
            raise CantDo("The model could not be kept in %s." % folder)
        _forget_old(folder)
    _SHOWN.clear()
    _SHOWN[key] = w
    return w


def figure_of(path: str) -> str:
    """Which figure a character's file is for, "" when it is none. Reads the whole file."""
    try:
        return _Reader(path, [], "").figure
    except CantDo:
        return ""


def cloth_pictures(path: str, roots, most=120) -> dict:
    """{surface: (file of its weave, file of its cut-outs)} for a garment, "" for what it has none of."""
    doc = dazfile.load_json(path)
    folder = os.path.join(_home(), "cloth")
    os.makedirs(folder, exist_ok=True)
    r = _Reader.__new__(_Reader)
    r.folder, r.saved, r.doc = folder, {}, upgrade_skin.settled(doc)
    r.pics = upgrade_skin.Pictures(r.doc, list(roots))
    out = {}
    for m in (r.doc.get("scene") or {}).get("materials") or ():
        ch = {k.lower(): c for k, c in upgrade_skin.channels(m)}

        def value(n):
            v = (ch.get(n) or {}).get("current_value", (ch.get(n) or {}).get("value"))
            return v if isinstance(v, (int, float)) else 1
        if value("horizontal tiles") != 1 or value("vertical tiles") != 1:
            continue
        relief = r.picture(ch.get("normal map"), FINE)
        cut = r.picture(ch.get("cutout opacity") or ch.get("opacity strength"), FINE, True)
        for g in m.get("groups") or ():
            out[g] = tuple(os.path.join(folder, n) if n else "" for n in (relief, cut))
    try:                                                        # the oldest leave
        have = sorted((os.path.join(folder, n) for n in os.listdir(folder)), key=os.path.getmtime, reverse=True)
        now = {f for two in out.values() for f in two}
        for f in have[most:]:
            if f not in now:
                os.remove(f)
    except OSError:
        pass
    return out
