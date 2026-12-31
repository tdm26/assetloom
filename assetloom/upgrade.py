"""Makes an item that was made for one Genesis figure fit another one, older or newer.

Genesis 9 comes with a "clone" of every figure before it: its own body in that figure's shape, and how that figure's
joints are turned to stand like it. DAZ Studio uses them to fit older clothing. Here they serve every way: a place on one
figure is found on the body of Genesis 9 in that figure's shape, and the same place of that body in the shape of the other
figure is where it belongs there. So Genesis 9 clothing goes on Genesis 8, and Genesis 3 clothing on Genesis 2, too.

This file knows the bodies and moves things from one to the other; upgrade_save.py writes the new items."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import numpy as np

from . import dazfile, design, meshview, tailor
from .design import CantDo

HUB = "Genesis 9"
HUB_DIR = "/data/DAZ 3D/Genesis 9/Base/"
FIGURES = ("Genesis 9", "Genesis 8.1 Female", "Genesis 8.1 Male", "Genesis 8 Female", "Genesis 8 Male", "Genesis 3 Female",
           "Genesis 3 Male", "Genesis 2 Female", "Genesis 2 Male", "Genesis")
BASE = {"Genesis 9": "/Genesis 9/Base", "Genesis 8.1 Female": "/Genesis 8/Female 8_1", "Genesis 8.1 Male": "/Genesis 8/Male 8_1",
        "Genesis": "/Genesis/Base"}
NEAR = 3.0                      # cm: further away from the skin, cloth hangs loose
MANY, CELL = 20000, .5          # hair can have half a million points
SMALL = 8.0                     # cm: a separate piece up to this size (a button, a buckle) keeps its shape

# ------------------------------------------------------------------ the same bones by their names
# what a bone moves: (part, names in Genesis 9, in Genesis 3 and 8, in Genesis and Genesis 2); "l" stands for both sides
_BONES = [
    ("hips", "hip pelvis", "hip pelvis", "hip pelvis"), ("belly", "spine1 spine2", "abdomenLower abdomenUpper", "abdomen abdomen2"),
    ("chest", "spine3 spine4 l_pectoral", "chestLower chestUpper lPectoral", "chest chest lPectoral"),
    ("neck", "neck1 neck2", "neckLower neckUpper", "neck neck"), ("head", "head", "head", "head"),
    ("l shoulder", "l_shoulder", "lCollar", "lCollar"),
    ("l arm", "l_upperarm l_upperarmtwist1 l_upperarmtwist2", "lShldrBend lShldrTwist lShldrTwist", "lShldr lShldr lShldr"),
    ("l forearm", "l_forearm l_forearmtwist1 l_forearmtwist2", "lForearmBend lForearmTwist lForearmTwist", "lForeArm lForeArm lForeArm"),
    ("l hand", "l_hand l_indexmetacarpal l_midmetacarpal l_ringmetacarpal l_pinkymetacarpal l_hand_anchor",
     "lHand lCarpal1 lCarpal2 lCarpal3 lCarpal4 lHand", "lHand lCarpal1 lCarpal1 lCarpal2 lCarpal2 lHand"),
    *[("l %s" % f, " ".join("l_%s%d" % (f, i) for i in (1, 2, 3)), *[" ".join("l%s%d" % (f.title(), i) for i in (1, 2, 3))] * 2)
      for f in ("thumb", "index", "mid", "ring", "pinky")],
    ("l thigh", "l_thigh l_thightwist1 l_thightwist2", "lThighBend lThighTwist lThighTwist", "lThigh lThigh lThigh"),
    ("l shin", "l_shin", "lShin", "lShin"), ("l foot", "l_foot l_metatarsal", "lFoot lMetatarsals", "lFoot lMetatarsals"),
    ("l toes", "l_toes", "lToe", "lToe"),
    ("l toes", "l_bigtoe1 l_indextoe1 l_midtoe1 l_ringtoe1 l_pinkytoe1", "lBigToe lSmallToe1 lSmallToe2 lSmallToe3 lSmallToe4",) +
    ("lBigToe lSmallToe1 lSmallToe2 lSmallToe3 lSmallToe4",),
    ("l toes", "l_bigtoe2 l_indextoe2 l_midtoe2 l_ringtoe2 l_pinkytoe2",
     "lBigToe_2 lSmallToe1_2 lSmallToe2_2 lSmallToe3_2 lSmallToe4_2", "lBigToe lSmallToe1 lSmallToe2 lSmallToe3 lSmallToe4"),
    ("head", "l_eye l_ear lowerjaw", "lEye lEar lowerJaw", "lEye lEar lowerJaw")]


def _table():
    rows = []
    for part, *names in _BONES:
        for three in zip(*(n.split() for n in names)):
            both = part.startswith("l ") or three[0].startswith("l_")
            rows.append((part, *three))
            if both:
                rows.append(("r" + part[1:] if part.startswith("l ") else part,
                             *("r" + x[1:] if re.match(r"l_|l[A-Z]", x) else x for x in three)))
    return rows


ROWS = _table()
_KIND = {"9": 1, "8": 2, "3": 2, "2": 3, "": 3}


def generation(figure: str) -> str:
    m = re.match(r"Genesis ?(\d?)", figure or "")
    return m[1] if m else "?"


# a part and the ones next to it: what is worn there can lie on them too
_BESIDE = {"hips": "belly l_thigh r_thigh chest", "belly": "hips chest l_thigh r_thigh", "chest": "belly neck l_shoulder r_shoulder l_arm r_arm hips",
           "neck": "head chest l_shoulder r_shoulder", "head": "neck chest l_shoulder r_shoulder belly hips"}
for _s in "lr":
    _BESIDE.update({_s + "_shoulder": "chest neck %s_arm" % _s, _s + "_arm": "%s_shoulder %s_forearm chest" % (_s, _s),
                    _s + "_forearm": "%s_arm %s_hand" % (_s, _s),
                    _s + "_hand": " ".join([_s + "_forearm"] + [_s + "_" + f for f in ("thumb", "index", "mid", "ring", "pinky")]),
                    _s + "_thigh": "hips belly %s_shin" % _s, _s + "_shin": "%s_thigh %s_foot" % (_s, _s),
                    _s + "_foot": "%s_shin %s_toes" % (_s, _s), _s + "_toes": "%s_foot" % _s})
    for _f in ("thumb", "index", "mid", "ring", "pinky"):
        _BESIDE["%s_%s" % (_s, _f)] = _s + "_hand"
PARTS = sorted({r[0] for r in ROWS})
BESIDE = {p: {p, *(x.replace("_", " ", 1) for x in _BESIDE[p.replace(" ", "_")].split())} for p in PARTS}


# ------------------------------------------------------------------ turning
def turn(degrees, order="XYZ") -> np.ndarray:
    """The matrix of a DAZ rotation (columns). The first letter of the order is turned first."""
    m = np.eye(3)
    for k in order:
        i = "XYZ".index(k)
        a = np.radians(degrees[i])
        c, s = np.cos(a), np.sin(a)
        r = np.eye(3)
        j, l = (i + 1) % 3, (i + 2) % 3
        r[j, j] = r[l, l] = c
        r[l, j], r[j, l] = s, -s
        m = r @ m
    return m


def angles(m: np.ndarray, order="XYZ") -> np.ndarray:
    """The degrees about x, y, z that give this matrix with ``turn``."""
    i, j, k = ("XYZ".index(c) for c in order)
    sign = 1 if (j - i) % 3 == 1 else -1
    out = np.zeros(3)
    s = np.clip(-sign * m[k, i], -1, 1)
    out[j] = np.arcsin(s)
    if abs(s) < .99999:
        out[i] = np.arctan2(sign * m[k, j], m[k, k])
        out[k] = np.arctan2(sign * m[j, i], m[i, i])
    else:
        out[i] = np.arctan2(-sign * m[j, k], m[j, j])
    return np.degrees(out)


def about(m3: np.ndarray, centre, move=(0, 0, 0)) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = m3
    m[:3, 3] = np.asarray(centre) - m3 @ np.asarray(centre) + np.asarray(move)
    return m


def nearest_turn(m: np.ndarray) -> np.ndarray:
    """The rotation closest to each of these 3x3 matrices."""
    u, _s, v = np.linalg.svd(m)
    d = np.linalg.det(u @ v)
    u = u.copy()
    u[..., :, -1] *= np.where(d < 0, -1, 1)[..., None]
    return u @ v


# ------------------------------------------------------------------ the figures
def _number(x):
    return float(x.get("current_value", x.get("value")) or 0) if isinstance(x, dict) else float(x or 0)


def vec(node: dict, what: str, default=0.0) -> np.ndarray:
    v = {str(c.get("id")): _number(c) for c in node.get(what) or [] if isinstance(c, dict)}
    return np.array([v.get(k, default) for k in "xyz"])


class Body:
    """A Genesis figure: its mesh and bones, and the body of Genesis 9 in its shape (``hub``), which stands as Genesis 9 does."""

    def __init__(self, name: str, roots):
        path = meshview.find("/data/DAZ 3D/" + tailor.FIGURES[name], roots)
        if not path:
            raise CantDo("%s is not in your library, so AssetLoom can't see its shape." % name)
        self.name, self.path, self.roots = name, path, list(roots)
        self.kind = _KIND[generation(name)]
        doc = dazfile.load_json(path)
        geo = ((doc or {}).get("geometry_library") or [None])[0]
        if not geo:
            raise CantDo("%s can't be read." % os.path.basename(path))
        self.geo, self.url = geo, "/" + "data/DAZ 3D/" + tailor.FIGURES[name]
        self.pos = np.array(geo["vertices"]["values"], float)
        self.polys = geo["polylist"]["values"]
        self.root = next(n for n in doc["node_library"] if n.get("type") == "figure")
        self.nodes = {str(n["id"]): n for n in doc["node_library"] if n.get("type") == "bone"}
        self.names = {str(n.get("name") or i): i for i, n in self.nodes.items()}
        self.up = {i: design._id(n.get("parent")) for i, n in self.nodes.items()}
        self.skin_doc = next(m for m in doc.get("modifier_library") or [] if m.get("skin"))
        self._weights()
        self.part = {}
        for r in ROWS:
            b = self.bone(r[self.kind])
            if b:
                self.part.setdefault(b, r[0])
        for b in self.nodes:
            self.part[b] = self._part_of(b)
        self._stand()

    def bone(self, name: str) -> str:
        """The id of a bone. Genesis 3 and 8 have an id that differs from the name for some."""
        return name if name in self.nodes else self.names.get(name, "")

    def _part_of(self, b) -> str:
        """A bone that is in no table (of the face) belongs to the one above it."""
        for _ in range(40):
            if b in self.part:
                return self.part[b]
            b = self.up.get(b, "")
        return "hips"

    def _weights(self) -> None:
        n = len(self.pos)
        sk = self.skin_doc["skin"]
        self.joints = [design._id(j.get("node")) for j in sk["joints"]]
        self.maps = {}                      # {map: (points, bones)}; the older figures have one for each axis
        three = any(isinstance((j.get("local_weights") or {}).get("x"), dict) for j in sk["joints"])
        self.three = three
        for m in ("x", "y", "z", "scale") if three else ("node",):
            w = np.zeros((n, len(self.joints)), np.float32)
            for k, j in enumerate(sk["joints"]):
                v = j.get("node_weights") if m == "node" else j.get("scale_weights") if m == "scale" else (j.get("local_weights") or {}).get(m)
                v = (v or {}).get("values") if isinstance(v, dict) else None
                if v:
                    a = np.asarray(v, float)
                    w[a[:, 0].astype(int), k] = a[:, 1]
            self.maps[m] = w / np.maximum(w.sum(1, keepdims=True), 1e-6)
        self.skin = sum(self.maps[m] for m in ("x", "y", "z")) / 3 if three else self.maps["node"]

    def _stand(self) -> None:
        """How its joints are turned to stand like Genesis 9, and the body of Genesis 9 in its shape."""
        if self.name == HUB:
            self.turned = {b: np.eye(4) for b in self.nodes}
            self.posed = self.hub = self.pos
            self.hub_maps, self.hub_skin = self.maps, self.skin
            return
        key = "Clone" + self.name.replace(" ", "").replace("8.1", "8")
        self.turned = {}
        p = meshview.find(HUB_DIR + "Tools/Clones/%s.dsj" % key, self.roots)
        q = next((x for f in ("Daz 3D", "DAZ 3D") if (x := meshview.find(HUB_DIR + "Morphs/%s/Clones/%s.dsf" % (f, key), self.roots))), None)
        hub = body(HUB, self.roots)
        if not p or not q:
            raise CantDo("Genesis 9 has no shape of %s in your library (%s). It comes with \"Genesis 9 Starter Essentials\", "
                         "which is free with DAZ Studio." % (self.name, key))
        for b in (dazfile.load_json(p) or {}).get("nodes") or []:       # parents come first
            o = turn(b.get("orientation") or (0, 0, 0))
            m = about(o @ turn(b.get("rotation") or (0, 0, 0)) @ o.T, b["center_point"], b.get("translation") or (0, 0, 0))
            self.turned[str(b["id"])] = self.turned.get(b.get("parent"), np.eye(4)) @ m
        for i, n in self.nodes.items():
            if i not in self.turned:
                self.turned[i] = self.turned.get(str(n.get("name")), self.turned.get(self.up.get(i), np.eye(4)))
        self.posed = move(self.pos, blend(self.turned, self.joints, self.skin))
        d = np.array(dazfile.load_json(q)["modifier_library"][0]["morph"]["deltas"]["values"], float)
        self.hub = hub.pos.copy()
        self.hub[d[:, 0].astype(int)] += d[:, 1:4]
        i, w = _mix(tailor.Near(self.posed, .8), self.posed, self.hub, 4)
        self.hub_maps = {m: np.einsum("nk,nkj->nj", w, v[i]).astype(np.float32) for m, v in self.maps.items()}
        self.hub_skin = sum(self.hub_maps[m] for m in ("x", "y", "z")) / 3 if self.three else self.hub_maps["node"]

    # -------------------------------------------------------------- for others
    def upwards(self, b) -> str:
        """The bone itself or the nearest one above it that the figure's table names."""
        while b and b not in self.nodes:
            b = self.up.get(b, "")
        return b

    def triangles(self) -> np.ndarray:
        if not hasattr(self, "_tri"):
            self._tri = np.array([(p[2], p[k], p[k + 1]) for p in self.polys for k in range(3, len(p) - 1)])
        return self._tri

    def surface(self):
        if not hasattr(self, "_near"):
            self.normal = normals(self.pos, self.triangles())
            self._near = tailor.Near(self.pos, .8)
        return self._near


_BODIES: dict = {}


def body(name: str, roots) -> Body:
    """The figures are large: a few are kept."""
    key = name, tuple(roots)
    if key not in _BODIES:
        b = Body(name, roots)
        while len(_BODIES) > 3:
            _BODIES.pop(next(k for k in _BODIES if k[0] != HUB))
        _BODIES[key] = b
    return _BODIES[key]


def normals(pos, tri) -> np.ndarray:
    t = pos[tri]
    f = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    v = np.stack([np.bincount(tri.reshape(-1), np.repeat(f[:, k], 3), len(pos)) for k in range(3)], 1)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def _mix(near, pts, q, k):
    """(the k nearest of ``pts`` to each of q, how much each counts)"""
    _d, i = near.query(q, k)
    i = np.asarray(i).reshape(len(q), -1)
    d = np.linalg.norm(q[:, None] - pts[i], axis=2)
    w = 1 / (d ** 2 + 1e-3)
    return i, w / w.sum(1, keepdims=True)


def blend(turned: dict, joints, skin) -> np.ndarray:
    """The matrix of each point."""
    m = np.stack([turned.get(j, np.eye(4))[:3] for j in joints]).reshape(len(joints), 12)
    out = np.asarray(skin, float) @ m
    rest = 1 - skin.sum(1, keepdims=True)
    return (out + rest * np.eye(4)[:3].reshape(1, 12)).reshape(-1, 3, 4)


def move(p, m) -> np.ndarray:
    return np.einsum("nij,nj->ni", m[:, :, :3], p) + m[:, :, 3]


def back(p, m) -> np.ndarray:
    """The other way round."""
    return np.linalg.solve(m[:, :, :3], (p - m[:, :, 3])[..., None])[..., 0]


# ------------------------------------------------------------------ one figure to another
class Way:
    """From one figure to another."""

    def __init__(self, a: Body, b: Body):
        self.a, self.b, self.hub = a, b, body(HUB, a.roots)
        self.shift = b.hub - a.hub
        # which part of the body each point of the hub belongs to
        part = [self.hub.part[j] for j in self.hub.joints]
        mass = np.stack([self.hub.skin[:, [i for i, p in enumerate(part) if p == q]].sum(1) for q in PARTS], 1)
        self.home = np.array(PARTS)[mass.argmax(1)]
        self._near: dict = {}
        self.names = {}                 # {bone of a: the bone of b that does the same}
        for r in ROWS:
            x, y = a.bone(r[a.kind]), b.bone(r[b.kind])
            if x and y:
                self.names.setdefault(x, y)
        for x in a.nodes:
            if x not in self.names:
                self.names[x] = self._same_part(x)

    def _same_part(self, x) -> str:
        """For a bone the other figure does not have (an ear, a twist bone): the one that does its work."""
        a, b, kind = self.a, self.b, self.a.part[x]
        n = str(a.nodes[x].get("name") or x)
        if b.bone(n):
            return b.bone(n)
        for r in ROWS:
            if r[0] == kind and b.bone(r[b.kind]):
                return b.bone(r[b.kind])
        return next(iter(b.nodes))

    def near(self, part: str):
        """(the hub's points on this part of the body and the ones beside it, a search over them)"""
        if part not in self._near:
            ids = np.arange(len(self.home)) if not part else np.flatnonzero(np.isin(self.home, list(BESIDE[part])))
            self._near[part] = ids, tailor.Near(self.a.hub[ids], .8)
        return self._near[part]

    def attach(self, q, parts=None, k=6):
        """Where points around the first figure (standing like Genesis 9) are on its body: (points of the hub, how much each
        counts, how far away). ``parts``: the part of the body each belongs to; without it a finger could hold the one beside it"""
        if len(q) > MANY:                           # points close together hold on to the same place
            key = np.floor(q / CELL).astype(np.int64)
            key = np.concatenate([key, np.searchsorted(PARTS, parts)[:, None]], 1) if parts is not None else key
            _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
            if len(first) < len(q) * .7:
                inv = inv.reshape(-1)
                n = np.bincount(inv)
                mid = np.stack([np.bincount(inv, c) / n for c in q.T], 1)
                i, w, _f = self.attach(mid, parts[first] if parts is not None else None, k)
                i, w = i[inv], w[inv]
                return i, w, np.linalg.norm(q - (self.a.hub[i] * w[..., None]).sum(1), axis=1)
        i, w = np.zeros((len(q), k), int), np.zeros((len(q), k))
        for part in sorted(set(parts)) if parts is not None else [""]:
            on = np.flatnonzero(parts == part) if parts is not None else np.arange(len(q))
            ids, near = self.near(part)
            j, x = _mix(near, self.a.hub[ids], q[on], k)
            i[on], w[on] = ids[j], x
        at = (self.a.hub[i] * w[..., None]).sum(1)
        return i, w, np.linalg.norm(q - at, axis=1)

    def point(self, p, bone: str = "") -> tuple[np.ndarray, np.ndarray]:
        """A single place (a ring, the middle of a joint): (where it is on the other figure, how it is turned there)"""
        p = np.asarray(p, float)
        m = self.a.turned.get(bone, np.eye(4))
        q = (m @ [*p, 1])[:3]
        i, w, far = self.attach(q[None], np.array([self.a.part[bone]]) if bone in self.a.part else None, 24)
        near, to = self.a.hub[i[0]], self.b.hub[i[0]]
        ww = w[0] if far[0] < NEAR else np.full(24, 1 / 24)
        # an earring hangs straight down, whichever way the ear is turned; a ring goes with its finger
        r = np.eye(3) if self.a.part.get(bone, "head") in ("head", "neck", "hips", "belly", "chest") else fit_turn(near, to, ww)
        q2 = q + (self.shift[i[0]] * ww[:, None]).sum(0)
        m2 = self.b.turned.get(self.names.get(bone, ""), np.eye(4))
        back_ = np.linalg.inv(m2)
        return (back_ @ [*q2, 1])[:3], back_[:3, :3] @ r @ m[:3, :3]


def fit_turn(a, b, w=None) -> np.ndarray:
    """The rotation that takes the points a to b best."""
    w = np.full(len(a), 1 / len(a)) if w is None else w / w.sum()
    x, y = a - (a * w[:, None]).sum(0), b - (b * w[:, None]).sum(0)
    return nearest_turn((y * w[:, None]).T @ x)


_WAYS: dict = {}


def way(a: str, b: str, roots) -> Way:
    key = a, b, tuple(roots)
    if key not in _WAYS:
        if len(_WAYS) > 1:
            _WAYS.clear()
        _WAYS[key] = Way(body(a, roots), body(b, roots))
    return _WAYS[key]


# ------------------------------------------------------------------ a mesh that is worn
def edges_of(polys) -> np.ndarray:
    by = {}
    for p in polys:
        by.setdefault(len(p), []).append(p[2:])
    out = [np.zeros((0, 2), int)]
    for n, v in by.items():
        if n > 3:
            v = np.array(v)
            out += [np.stack([v[:, k], v[:, (k + 1) % v.shape[1]]], 1) for k in range(v.shape[1])]
    e = np.concatenate(out)
    return np.unique(np.sort(e, 1), axis=0) if len(e) else e


def islands(n: int, edges) -> np.ndarray:
    """The number of the separate piece each point is in."""
    lab = np.arange(n)
    while len(edges):
        m = np.minimum(lab[edges[:, 0]], lab[edges[:, 1]])
        new = lab.copy()
        np.minimum.at(new, lab[edges[:, 0]], m)
        np.minimum.at(new, lab[edges[:, 1]], m)
        new = new[new]
        while True:
            nn = new[new]
            if (nn == new).all():
                break
            new = nn
        if (new == lab).all():
            break
        lab = new
    return np.unique(lab, return_inverse=True)[1].reshape(-1)


def smooth(v, edges, loose, rounds):
    """Evens values out along the edges, where ``loose`` is high."""
    if not len(edges) or not rounds:
        return v
    n = len(v)
    count = np.bincount(edges.reshape(-1), minlength=n)[:, None]
    a, b = edges.T
    loose = np.where(count > 0, np.asarray(loose, float)[:, None], 0)
    for _ in range(rounds):
        t = np.stack([np.bincount(a, c[b], n) + np.bincount(b, c[a], n) for c in v.T], 1)
        v = v + loose * (t / np.maximum(count, 1) - v)
    return v


@dataclass
class Worn:
    """What is needed of a piece that is worn on a figure."""
    pos: np.ndarray
    polys: list
    joints: list = field(default_factory=list)      # ids in the item's own file
    skin: np.ndarray | None = None
    nodes: dict = field(default_factory=dict)       # {id: node}
    up: dict = field(default_factory=dict)
    hair: bool = False


@dataclass
class Fitted:
    pos: np.ndarray
    joints: list                                    # bones of the new figure, then the item's own
    maps: dict                                      # {map: (points, bones)}
    own: dict                                       # {own bone: (parent, matrix of its new place)}
    turns: np.ndarray                               # how each point is turned (for its morphs)
    gap: float = 0.0


def read_worn(dsf: dict, geo: dict) -> Worn:
    pos = np.array((geo.get("vertices") or {}).get("values") or [], float).reshape(-1, 3)
    polys = (geo.get("polylist") or {}).get("values") or []
    if not len(pos):
        raise CantDo("The shape of this item can't be read.")
    nodes = {str(n["id"]): n for n in dsf.get("node_library") or [] if n.get("type") == "bone"}
    w = Worn(pos, polys, nodes=nodes, up={i: design._id(n.get("parent")) for i, n in nodes.items()})
    got = tailor._skin({**dsf, "node_library": []}, len(pos), str(geo.get("id")))
    if got:
        w.joints, w.skin = got
    kind = str(((dsf.get("node_library") or [{}])[0].get("presentation") or {}).get("type") or "")
    w.hair = "/hair" in kind.lower()
    return w


def _figure_bone(w: Worn, b: str, a: Body) -> str:
    """The figure's bone that a bone of the item is or hangs on."""
    for _ in range(60):
        n = a.bone(b) or a.bone(str((w.nodes.get(b) or {}).get("name") or ""))
        if n:
            return n
        if b not in w.nodes:
            return ""
        b = w.up.get(b, "")
    return ""


def fit(w: Worn, go: Way, keep_shape=False, close=True) -> Fitted:
    """Clothing, shoes, hair: the points on the other figure, and its bones."""
    a, b = go.a, go.b
    n, edges = len(w.pos), edges_of(w.polys)
    home = {j: _figure_bone(w, j, a) for j in w.joints}
    skin = w.skin if w.skin is not None else np.zeros((n, 0), np.float32)
    own = [i for i, j in enumerate(w.joints) if home[j] and not (a.bone(j) or a.bone(str((w.nodes.get(j) or {}).get("name") or "")))]
    turned = {j: a.turned.get(home[j], np.eye(4)) for j in w.joints}
    ma = blend(turned, w.joints, skin) if w.joints else np.tile(np.eye(4)[:3], (n, 1, 1))
    q = move(w.pos, ma)
    # the part of the body that holds each point
    parts = None
    mass = np.zeros((n, len(PARTS)))
    if w.joints:
        for i, j in enumerate(w.joints):
            if home[j]:
                mass[:, PARTS.index(a.part[home[j]])] += skin[:, i]
        parts = np.where(mass.sum(1) > .05, np.array(PARTS)[mass.argmax(1)], "")
    i, x, far = go.attach(q, parts)
    step = go.shift[i]
    shift = (step * x[..., None]).sum(1)
    isle = islands(n, edges)
    size = np.stack([np.maximum.reduceat(q[o, k], s) - np.minimum.reduceat(q[o, k], s) for o, s in [_runs(isle)] for k in range(3)], 1)
    big = np.linalg.norm(size, axis=1)
    if len(edges):
        ln = np.linalg.norm(q[edges[:, 0]] - q[edges[:, 1]], axis=1)
        long = np.bincount(edges.reshape(-1), np.repeat(ln, 2), n) / np.maximum(np.bincount(edges.reshape(-1), minlength=n), 1)
        loose = np.clip(far / NEAR, .08, 1) * np.clip(((NEAR + far) / np.maximum(long, 1e-6)) ** 2 / 30, 0, 1)
        shift = smooth(shift, edges, loose, 30)
    q2 = q + shift
    q2 = _stiff(q, q2, isle, big, keep_shape)
    # bones: close to the skin as the body has them there, further off as the maker had them
    maps, joints = _bones(w, go, skin, home, own, mass, i, x, far, edges)
    mean = sum(maps[m] for m in ("x", "y", "z")) / 3 if b.three else maps["node"]
    tb = {j: b.turned[j] for j in b.joints}
    for k in own:
        tb[w.joints[k]] = b.turned[go.names[home[w.joints[k]]]]
    mb = blend(tb, joints, mean)
    pos = back(q2, mb)
    gap = 0.0
    if close:
        pos, gap = _outside(w, a, b, pos, edges, isle, big, far)
    turns = np.einsum("nji,njk->nik", nearest_turn(mb[:, :, :3]), ma[:, :, :3])
    used = [k for k in range(len(joints)) if any(m[:, k].any() for m in maps.values())]
    places = {}
    for k in own:
        j = w.joints[k]
        at, r = go.point(vec(w.nodes[j], "center_point"), home[j])
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = r, at - r @ vec(w.nodes[j], "center_point")
        up = w.up.get(j, "")
        places[j] = (up if up in w.nodes and not (a.bone(up) or a.bone(str(w.nodes[up].get("name") or ""))) else go.names[home[j]], m)
    return Fitted(pos, [joints[k] for k in used], {m: v[:, used] for m, v in maps.items()}, places, turns, gap)


def _runs(isle):
    o = np.argsort(isle, kind="stable")
    s = np.flatnonzero(np.append(True, isle[o][1:] != isle[o][:-1]))
    return o, s


def _stiff(q, q2, isle, big, whole) -> np.ndarray:
    """Buttons, buckles and stones are moved and turned, but keep their shape."""
    todo = np.flatnonzero((big < SMALL) | whole)
    if not len(todo):
        return q2
    moved = np.zeros(len(big), bool)            # a piece that nothing moved stays as it is
    moved[isle[(q != q2).any(1)]] = True
    todo = todo[moved[todo]]
    if not len(todo):
        return q2
    new = np.full(len(big), -1)
    new[todo] = np.arange(len(todo))
    at = np.flatnonzero(new[isle] >= 0)
    q, whole_q2, q2, isle = q[at], q2, q2[at], new[isle[at]]
    n = np.bincount(isle)
    # all at once: the turn of each piece from the sums over its points
    c1 = np.stack([np.bincount(isle, q[:, k]) for k in range(3)], 1) / n[:, None]
    c2 = np.stack([np.bincount(isle, q2[:, k]) for k in range(3)], 1) / n[:, None]
    x, y = q - c1[isle], q2 - c2[isle]
    h = np.stack([np.bincount(isle, y[:, i] * x[:, j]) for i in range(3) for j in range(3)], 1).reshape(-1, 3, 3)
    flat = np.linalg.svd(h, compute_uv=False)
    r = nearest_turn(h)
    r[(n < 3) | (flat[:, 1] < 1e-9)] = np.eye(3)            # a line or a point says nothing about its turn
    out = whole_q2.copy()
    out[at] = np.einsum("nij,nj->ni", r[isle], x) + c2[isle]
    return out


def _bones(w, go, skin, home, own, mass, i, x, far, edges):
    a, b = go.a, go.b
    n = len(w.pos)
    # hair can have two million points: only the bones that can get a share of them
    spots, main = np.unique(i), {}
    for r in ROWS:
        y = b.bone(r[b.kind])
        if y in b.joints:
            main.setdefault(PARTS.index(r[0]), y)
    some = {b.joints[k] for v in b.hub_maps.values() for k in np.flatnonzero(v[spots].any(0))} | set(main.values()) | {b.bone("head")}
    cols = [k for k, j in enumerate(b.joints) if j in some]
    kept = [b.joints[k] for k in cols]
    main = {p: kept.index(y) for p, y in main.items()}
    joints = kept + [w.joints[k] for k in own]
    part = np.array([PARTS.index(b.part[j]) for j in kept])
    face = [k for k, j in enumerate(kept) if b.part[j] == "head" and j != b.bone("head")]
    wants_face = any(home[j] and a.part[home[j]] == "head" and home[j] != a.bone("head") and skin[:, k].any() for k, j in enumerate(w.joints))
    mine = np.zeros((n, len(PARTS)))                # how much of each part the maker gave this point, own bones left out
    for k, j in enumerate(w.joints):
        if k not in own and home[j]:
            mine[:, PARTS.index(a.part[home[j]])] += skin[:, k]
    rest = skin[:, own].sum(1) if own else np.zeros(n)
    tot = mine.sum(1)
    t = np.clip((far - 1) / (NEAR + 2), 0, 1) if w.joints else np.zeros(n)
    t = np.where(tot < 1e-3, 0, t * t * (3 - 2 * t))[:, None]
    if w.hair:                                      # long hair on the shoulders must not follow the arms
        t[:] = np.where(tot[:, None] < 1e-3, 0, 1)
    maps = {}
    for m, v in b.hub_maps.items():
        v = v[:, cols]
        here = np.zeros((n, v.shape[1]), np.float32)
        for k in range(i.shape[1]):
            here += x[:, k, None] * v[i[:, k]]
        if not wants_face and face:
            h = kept.index(b.bone("head"))
            here[:, h] += here[:, face].sum(1)
            here[:, face] = 0
        if len(edges):
            on = np.flatnonzero(here.any(0))
            here[:, on] = smooth(here[:, on], edges, np.clip(far / NEAR, .1, .8), 6)
        got = np.stack([here[:, part == p].sum(1) for p in range(len(PARTS))], 1)
        share = here / np.maximum(got[:, part], 1e-9)       # within a part (a thigh and its twist bones) as the body has it
        for p in range(len(PARTS)):
            no = got[:, p] < 1e-3
            if no.any() and p in main:
                share[np.ix_(no, part == p)] = 0
                share[no, main[p]] = 1
        theirs = share * (mine / np.maximum(tot, 1e-9)[:, None])[:, part]
        del share
        both = here * (1 - t) + theirs * t
        del here, theirs
        both[both < .004] = 0
        both = both / np.maximum(both.sum(1, keepdims=True), 1e-9) * (1 - rest[:, None])
        maps[m] = np.concatenate([both, skin[:, own]], 1).astype(np.float32)
    return maps, joints


def _outside(w, a, b, pos, edges, isle, big, far):
    """Moves what ended up under the skin out again, as far off as it was on its own figure."""
    on = np.flatnonzero(far < NEAR + 1)
    if not len(on):
        return pos, 0.0
    up, nrm = _above(b, pos[on], True)
    ia, known = np.full(len(on), np.inf), np.zeros(len(on), bool)
    first = moved = None
    for last in (False, False, True):
        if moved is not None:                       # the others are where they were
            up[moved], nrm[moved] = _above(b, pos[on[moved]], True)
        ask = np.flatnonzero((up < .36) & ~known)   # further out than any point has to be: how far it was does not matter
        if len(ask):
            ia[ask], known[ask] = _above(a, w.pos[on[ask]]), True
        want = np.maximum(np.minimum(ia, .35), .02)
        lack = np.where((ia > -.05) & (up > -4), want - up, 0)
        lack = np.where(lack > .01, lack, 0)
        if first is None:
            first = float((lack > .3).sum() / len(pos))
        if not lack.any():
            break
        push = np.zeros_like(pos)
        push[on] = nrm * lack[:, None]
        if len(edges) and not last:
            size = np.linalg.norm(push, axis=1)
            for _ in range(5):                      # the cloth around it comes along
                s = smooth(push, edges, np.ones(len(push)), 1)
                push = np.where((np.linalg.norm(s, axis=1) > size)[:, None], s, push)
                size = np.linalg.norm(push, axis=1)
        new = pos + push
        new = _stiff(pos, new, isle, big, False) if (big < SMALL).any() else new
        moved = np.flatnonzero((new[on] != pos[on]).any(1))
        pos = new
    return pos, first or 0.0


def _above(f: Body, p, way_=False):
    near = f.surface()
    _d, i = near.query(p, 4)
    d = np.linalg.norm(p[:, None] - f.pos[i], axis=2)
    x = 1 / (d + .05) ** 2
    x /= x.sum(1, keepdims=True)
    c = (f.pos[i] * x[..., None]).sum(1)
    n = (f.normal[i] * x[..., None]).sum(1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    up = ((p - c) * n).sum(1)
    return (up, n) if way_ else up
