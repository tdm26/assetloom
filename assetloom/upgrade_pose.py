"""Makes a pose that was made for one Genesis figure stand the same on another one.

The figures don't stand alike at rest, their bones have other names, and Genesis 3 and 8 have an arm and a thigh in two
bones (one bends, one twists). So the numbers of a pose can't be copied. What is kept is how each part of the body is turned
in the room, seen from the way Genesis 9 stands (see upgrade.py)."""
from __future__ import annotations

import re
from urllib.parse import quote, unquote

import numpy as np

from . import upgrade
from .design import CantDo

_KEY = re.compile(r"^name://@selection/?([^#:?]*)(?:#([^:?]*))?:?\?(.*)$", re.I)
_CHAINS = (("spine1", "spine2"), ("spine3", "spine4"), ("neck1", "neck2"))      # one bone of the older figures does two bones' work
_TWIST = {"lShldrBend": "lShldrTwist", "lForearmBend": "lForearmTwist", "lThighBend": "lThighTwist"}
_TWIST.update({"r" + k[1:]: "r" + v[1:] for k, v in list(_TWIST.items())})


def _joints():
    """[(names of the three kinds of figure)] of the joints that a pose turns; twist bones go with the one above them."""
    return [r[1:] for r in upgrade.ROWS if "twist" not in r[1] and "anchor" not in r[1]]


JOINTS = _joints()


def split(url: str) -> tuple[str, str, str] | None:
    """(bone or "", dial or "", what is set) of an address in a pose"""
    m = _KEY.match(str(url or ""))
    return (unquote(m[1]).rstrip("/").split("/")[-1], unquote(m[2] or ""), m[3]) if m else None


class Rig:
    """The bones of a figure: turns them as DAZ Studio does."""

    def __init__(self, b: upgrade.Body):
        self.b = b
        self.order, self.o, self.c, self.lim = {}, {}, {}, {}
        for i, n in b.nodes.items():
            self.order[i] = str(n.get("rotation_order") or "XYZ")
            self.o[i] = upgrade.turn(upgrade.vec(n, "orientation"))
            self.c[i] = upgrade.vec(n, "center_point")
            lim = np.tile([-1e9, 1e9], (3, 1))
            for ch in n.get("rotation") or []:
                if isinstance(ch, dict) and ch.get("clamped") and str(ch.get("id")) in "xyz":
                    lim["xyz".index(str(ch["id"]))] = ch.get("min", -1e9), ch.get("max", 1e9)
            self.lim[i] = lim
        self.sorted, seen = [], set()

        def add(i):
            if i in b.nodes and i not in seen:
                add(b.up[i])
                seen.add(i)
                self.sorted.append(i)
        for i in b.nodes:
            add(i)

    def clamp(self, i, r) -> np.ndarray:
        return np.clip(r, self.lim[i][:, 0], self.lim[i][:, 1])

    def local(self, i, r) -> np.ndarray:
        return self.o[i] @ upgrade.turn(r, self.order[i]) @ self.o[i].T

    def degrees(self, i, m) -> np.ndarray:
        """The numbers for a turn; of the two ways to write it, the one inside the bone's limits."""
        r = upgrade.angles(self.o[i].T @ m @ self.o[i], self.order[i])
        a, b, c = ("XYZ".index(x) for x in self.order[i])
        q = r.copy()
        q[a], q[b], q[c] = r[a] + 180, 180 - r[b], r[c] + 180
        q = (q + 180) % 360 - 180

        def out(x):
            return np.abs(x - self.clamp(i, x)).sum() + np.abs(x).sum() * 1e-3
        return r if out(r) <= out(q) else q

    def stand(self, turned: dict, moved=None) -> dict:
        """{bone: 4x4 matrix} of the whole figure. ``turned``: {bone: its local turn}, ``moved``: {bone: its translation}"""
        out = {}
        for i in self.sorted:
            m = upgrade.about(turned.get(i, np.eye(3)), self.c[i], (moved or {}).get(i, (0, 0, 0)))
            out[i] = out.get(self.b.up[i], np.eye(4)) @ m
        return out


def slerp(m: np.ndarray, t: float) -> np.ndarray:
    """A part of a turn."""
    a = np.arccos(np.clip((np.trace(m) - 1) / 2, -1, 1))
    if a < 1e-6:
        return np.eye(3)
    if np.pi - a < 1e-4:
        return np.eye(3) if t < .5 else m
    x = np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1]]) / (2 * np.sin(a))
    k = np.array([[0, -x[2], x[1]], [x[2], 0, -x[0]], [-x[1], x[0], 0]])
    return np.eye(3) + np.sin(a * t) * k + (1 - np.cos(a * t)) * k @ k


class Poser:
    """Turns poses of the figure ``a`` into poses of ``b``."""

    def __init__(self, go: upgrade.Way):
        self.go, self.a, self.b = go, Rig(go.a), Rig(go.b)
        ka, kb = go.a.kind, go.b.kind
        self.links = []                     # (bone of b, its twist bone or "", bone of a, share, the joint above in a)
        self.whole = {}                     # {bone of a: the bone whose turn in the room counts for the part}
        used = set()
        for names in JOINTS:
            x, y = go.a.bone(names[ka - 1]), go.b.bone(names[kb - 1])
            if not x or not y:
                continue
            self.whole[x] = go.a.bone(_TWIST.get(names[ka - 1], "")) or x
            share = 1.0
            for first, last in _CHAINS:
                if names[0] == first and ka == 3 and kb != 3:
                    share = .5
                if names[0] == first and kb == 3 and ka != 3:
                    y = ""                  # the second one of the two gives the older figure's bone its turn
            if y and y not in used:
                used.add(y)
                self.links.append((y, go.b.bone(_TWIST.get(names[kb - 1], "")), x, share))
        order = {i: k for k, i in enumerate(self.b.sorted)}
        self.links.sort(key=lambda t: order[t[0]])
        self.kept = {}                      # {bone of a: bones of b it gives a turn to}
        for y, _t, x, _s in self.links:
            for i in {x, self.whole[x]}:
                self.kept.setdefault(i, []).append(y)
        if kb == 3 and ka != 3:             # "spine1" alone has a say in what the older bone does
            for first, last in _CHAINS:
                x1, x2 = (go.a.bone(n[ka - 1]) for f in (first, last) for n in JOINTS if n[0] == f)
                self.kept.setdefault(x1, []).extend(self.kept.get(x2, []))

    def high(self, rig) -> float:
        i = rig.b.bone("hip")
        return float(rig.c[i][1])

    def turn(self, given: dict, moved: dict) -> tuple[dict, dict, dict, dict]:
        """({bone of b: degrees}, {bone of b: its move}, the matrices of a, the matrices of b). ``given``: {bone of a: degrees},
        ``moved``: {bone of a: its move}. A bone the pose says nothing about is taken to stand as Genesis 9 does."""
        ga, gb, A, B = self.go.a, self.go.b, self.a, self.b
        wa = {}
        for i in A.sorted:
            up = wa.get(ga.up[i], np.eye(3))
            wa[i] = up @ A.local(i, A.clamp(i, given[i])) if i in given else (
                up @ ga.turned.get(ga.up[i], np.eye(4))[:3, :3].T @ ga.turned[i][:3, :3])
        room = {x: wa[self.whole[x]] @ ga.turned[self.whole[x]][:3, :3].T for _y, _t, x, _s in self.links}
        say = {y for i in given for y in self.kept.get(i, ())}
        out, wb, seen = {}, {}, {}
        part = {y: (t, x, s) for y, t, x, s in self.links}
        twist = {t: y for y, t, _x, _s in self.links if t}
        for i in B.sorted:
            up, rest = wb.get(gb.up[i], np.eye(3)), gb.turned.get(gb.up[i], np.eye(4))[:3, :3].T @ gb.turned[i][:3, :3]
            if i in twist:
                wb[i] = up @ (B.local(i, out[i]) if i in out else rest)
                continue
            if i not in say:
                wb[i] = up @ rest
                continue
            t, x, share = part[i]
            m = room[x]
            if share < 1:                   # half of the way from the part above to this one
                above = up @ gb.turned.get(gb.up[i], np.eye(4))[:3, :3].T
                m = above @ slerp(above.T @ m, share)
            r = B.degrees(i, up.T @ m @ gb.turned[t or i][:3, :3])
            if t:
                k = "XYZ".index(B.order[i][0])      # the first turn is the one along the bone
                along = np.zeros(3)
                along[k] = r[k]
                r[k] = 0
                out[t] = B.clamp(t, along)
            out[i] = B.clamp(i, r)
            wb[i] = up @ B.local(i, out[i])
        size = self.high(B) / self.high(A)
        go = {}
        for i, t in moved.items():
            for y in self.kept.get(i, ()) if ga.nodes[i].get("name") != "hip" else [gb.bone("hip")]:
                go[y] = np.asarray(t, float) * size
        ta = {i: (A.local(i, A.clamp(i, given[i])) if i in given else ga.turned.get(ga.up[i], np.eye(4))[:3, :3].T @ ga.turned[i][:3, :3])
              for i in A.sorted}
        tb = {i: (B.local(i, out[i]) if i in out else gb.turned.get(gb.up[i], np.eye(4))[:3, :3].T @ gb.turned[i][:3, :3])
              for i in B.sorted}
        return out, go, A.stand(ta, moved), B.stand(tb, go)


def skinned(b: upgrade.Body, stand: dict) -> np.ndarray:
    return upgrade.move(b.pos, upgrade.blend(stand, b.joints, b.skin))


def read(doc: dict, a: upgrade.Body):
    """({time: ({bone: degrees}, {bone: move})}, {dial: value}, [keys that are not of a bone]) of a pose file"""
    keys, dials, other = {}, {}, []
    for an in (doc.get("scene") or {}).get("animations") or []:
        s = split(an.get("url"))
        ks = [k for k in an.get("keys") or [] if isinstance(k, list) and len(k) > 1 and isinstance(k[1], (int, float))]
        if not s or not ks:
            continue
        bone, dial, what = s
        if dial:
            if any(k[1] for k in ks) and what.startswith("value"):
                dials[dial] = max((k[1] for k in ks), key=abs)
            continue
        i = a.bone(bone)
        w = what.split("/")
        if not i:
            if not bone and len(w) > 1 and w[0] in ("translation", "rotation", "scale"):
                other.append(an)
            continue
        if w[0] in ("rotation", "translation") and len(w) > 1 and w[1] in "xyz":
            keys[(i, w[0], "xyz".index(w[1]))] = ks
    times = sorted({k[0] for ks in keys.values() for k in ks})
    frames = {t: ({}, {}) for t in times or [0]}
    for (i, what, ax), ks in keys.items():
        at, v = [k[0] for k in ks], [k[1] for k in ks]
        for t in frames:
            frames[t][what == "translation"].setdefault(i, np.zeros(3))[ax] = np.interp(t, at, v)
    return frames, dials, other


def convert(doc: dict, go: upgrade.Way, more: dict | None = None) -> list[dict]:
    """The "animations" of the pose for the other figure. ``more``: {bone: degrees} that the pose's dials add."""
    frames, _dials, other = read(doc, go.a)
    p = Poser(go)
    got = {}
    for t, (given, moved) in frames.items():
        for i, r in (more or {}).items():
            given[i] = given.get(i, np.zeros(3)) + r
        if not given and not moved:
            continue
        hip = go.a.bone("hip")
        moved = {i: v for i, v in moved.items() if i == hip}
        out, went, sa, sb = p.turn(given, moved)
        y = go.b.bone("hip")
        if y in went and len(given) > 20:       # what touched the floor still does
            la, lb = skinned(go.a, sa)[:, 1].min(), skinned(go.b, sb)[:, 1].min()
            if abs(la) < 6:
                went[y] = went[y] + [0, la - lb, 0]
        for i, r in out.items():
            for k in range(3):
                got.setdefault((i, "rotation", k), []).append([t, round(float(r[k]), 4)])
        for i, r in went.items():
            for k in range(3):
                got.setdefault((i, "translation", k), []).append([t, round(float(r[k]), 4)])
    if not got:
        raise CantDo("This file turns no bones that %s has, too." % go.b.name)
    out = []
    for (i, what, k), keys in got.items():
        lim = p.b.lim[i][k]
        if what == "rotation" and lim[0] == lim[1]:
            continue
        name = quote(str(go.b.nodes[i].get("name") or i))
        out.append({"url": "name://@selection/%s:?%s/%s/value" % (name, what, "xyz"[k]), "keys": keys})
    return other + out
