"""Takes a shape, a character or an expression of one Genesis figure to another one, as a new dial of that figure.

The dials of a preset are followed through the files of the figure (one dial turns others, moves points, and turns, moves
or makes bones larger). What the body looks like then is carried over the body of Genesis 9 (upgrade.py)."""
from __future__ import annotations

import os
import re
from urllib.parse import unquote

import numpy as np

from . import dazfile, morphpacks, upgrade, upgrade_pose
from .design import CantDo

GROUP = "AssetLoom"
_EYES = re.compile(r"cornea|sclera|iris|pupil|eyemoist|eyerefl|tear|lacrimal|eyesurf", re.I)
_INNER = re.compile(r"teeth|tooth|tongue|gum|mouth", re.I)
_LASH = re.compile(r"lash", re.I)


# ------------------------------------------------------------------ the dials of a figure
def split(url) -> tuple[str, str, str]:
    """"Genesis9:/data/x.dsf#Id?value": ("/data/x.dsf", "Id", "value")"""
    m = re.match(r"(?:[^/#?:]*:)?([^#?]*)(?:#([^?]*))?(?:\?(.*))?$", str(url or ""))
    return tuple(unquote(x or "") for x in m.groups()) if m else ("", "", "")


def places(roots) -> list[str]:
    """The libraries, and where AssetLoom parks the morph packs of each."""
    out = list(roots)
    for r in roots:
        out += [b for b in morphpacks.vault_bases(morphpacks.default_vault(r)) if b not in out]
    return out


_LISTS: dict = {}


def dial_files(b: upgrade.Body, roots) -> dict:
    """{name in small letters: file} of all morph files of the figure"""
    key = b.name, tuple(roots)
    if key not in _LISTS:
        out, rel = {}, os.path.dirname(b.url).strip("/").split("/")
        for r in places(roots):
            for d, _s, names in os.walk(os.path.join(r, *rel, "Morphs")):
                for n in names:
                    if n.lower().endswith(".dsf"):
                        out.setdefault(n[:-4].lower(), os.path.join(d, n))
                        if os.path.basename(os.path.dirname(d)) == GROUP:       # the dials made here have a longer name than their file
                            out.setdefault("%s %s" % (GROUP.lower(), n[:-4].lower()), os.path.join(d, n))
        _LISTS[key] = out
    return _LISTS[key]


def _work_out(ops, value_of):
    st = []
    for op in ops or ():
        k = op.get("op")
        if k == "push":
            x = op["val"] if "val" in op else value_of(op.get("url"))
            if isinstance(x, bool) or not isinstance(x, (int, float, list)):
                return None
            st.append(x)
        elif k in ("add", "sub", "mult", "div") and len(st) > 1:
            y, x = st.pop(), st.pop()
            if isinstance(x, list) or isinstance(y, list) or k == "div" and not y:
                return None
            st.append(x + y if k == "add" else x - y if k == "sub" else x * y if k == "mult" else x / y)
        elif k in ("spline_linear", "spline_tcb") and st:       # value, the points, how many of them
            n = st.pop()
            n = int(n) if isinstance(n, (int, float)) else 0
            pts, st = st[-n:], st[:-n]
            if not n or not st or not all(isinstance(p, list) and len(p) > 1 for p in pts):
                return None
            pts = sorted(p[:2] for p in pts)
            st.append(float(np.interp(st.pop(), [p[0] for p in pts], [p[1] for p in pts])))
        else:
            return None
    return st[0] if len(st) == 1 and not isinstance(st[0], list) else None


class Look:
    """What a figure looks like with some dials turned."""

    def __init__(self, b: upgrade.Body, dials: dict, roots):
        """``dials``: {(library address of the file or "", id): value}"""
        self.b, self.roots = b, places(roots)
        self.missing, self.fine, self._mods, self._where = [], [], {}, {}
        base = {self._home(f, n): v for (f, n), v in dials.items() if v}
        base = {k: v for k, v in base.items() if k}
        values = dict(base)
        other = {}
        for _ in range(14):
            sums, times, other = dict(base), {}, {}
            for (path, name), v in list(values.items()):
                for f in (self._file(path).get(name) or {}).get("formulas") or ():
                    to, to_name, prop = split(f.get("output"))

                    def value_of(url, here=path):
                        p, n, q = split(url)
                        k = self._home(p, n, here, quiet=True) if q == "value" else None
                        return values.get(k, 0) if k else (0 if q else None)
                    x = _work_out(f.get("operations"), value_of)
                    if x is None:
                        continue
                    if prop == "value":
                        k = self._home(to, to_name, path)
                        if not k:
                            continue
                        if f.get("stage") == "mult":
                            times[k] = times.get(k, 1) * x
                        else:
                            sums[k] = sums.get(k, 0) + x
                    elif f.get("stage") != "mult":
                        other[(to_name, prop)] = other.get((to_name, prop), 0) + x
            new = {k: v * times.get(k, 1) for k, v in sums.items()}
            if new == values:
                break
            values = new
        self.values = values
        self.moves = np.zeros_like(b.pos)
        for (path, name), v in values.items():
            mo = (self._file(path).get(name) or {}).get("morph") or {}
            d = (mo.get("deltas") or {}).get("values") or []
            if mo.get("hd_url") and v:
                self.fine.append(name)
            if v and d and mo.get("vertex_count", -1) in (-1, len(b.pos)):
                d = np.asarray(d, float)
                i = d[:, 0].astype(int)
                np.add.at(self.moves, i[i < len(b.pos)], d[i < len(b.pos), 1:4] * v)
        self.bones = {}                     # {(bone or "" for the figure, "center_point" and so on): x y z, or a number for the size}
        root = str(b.root["id"]).lower()
        for (name, prop), x in other.items():
            what, _s, ax = prop.partition("/")
            bone = "" if name.lower() == root else b.bone(name)
            if name.lower() != root and not bone:
                continue
            if ax in ("x", "y", "z"):
                v = self.bones.setdefault((bone, what), np.zeros(3))
                v["xyz".index(ax)] += x
            elif prop == "scale/general":
                self.bones[(bone, "size")] = self.bones.get((bone, "size"), 0) + x

    # -------------------------------------------------------------- files
    def _file(self, path) -> dict:
        if path not in self._mods:
            doc = dazfile.load_json(path) if path else None
            self._mods[path] = {str(m.get("id")): m for m in (doc or {}).get("modifier_library") or ()}
        return self._mods[path]

    def _home(self, file, name, here="", quiet=False):
        """(file, id) of a dial"""
        key = file, name, here if not file else ""
        if key in self._where:
            return self._where[key]
        out = None
        if file:
            p = upgrade.meshview.find(file, self.roots)
            if p and name not in self._file(p) and len(self._file(p)) == 1:
                name = next(iter(self._file(p)))
            out = (p, name) if p and name in self._file(p) else None
        elif here and name in self._file(here):
            out = here, name
        else:
            stem = re.sub(r"-0x[0-9a-f]+$", "", name).lower()
            p = next((x for x in (os.path.join(os.path.dirname(here), stem + ".dsf") if here else "", dial_files(self.b, self.roots).get(stem, ""),
                                  dial_files(self.b, self.roots).get(name.lower(), "")) if x and os.path.isfile(x)), "")
            if p:
                m = self._file(p)
                n = next((i for i in m if i.lower() == name.lower()), next(iter(m)) if len(m) == 1 else "")
                out = (p, n) if n else None
        if out is None and not quiet and (file or name) not in self.missing:
            self.missing.append(file or name)
        self._where[key] = out
        return out

    # -------------------------------------------------------------- the body
    def posed(self, without=()) -> np.ndarray:
        """All points as they are with the dials turned. ``without``: bones whose own turn is left out (they are told apart)."""
        b, rig = self.b, upgrade_pose.Rig(self.b)
        zero = np.zeros(3)
        c = {i: rig.c[i] + self.bones.get((i, "center_point"), zero) for i in b.nodes}
        out, size = {"": np.eye(4)}, {"": 1 + self.bones.get(("", "size"), 0)}
        s = size[""]
        out[""] = np.diag([s, s, s, 1.0])
        out[""][:3, 3] = self.bones.get(("", "translation"), zero)
        plain = True
        for i in rig.sorted:
            up = b.up[i] if b.up[i] in out else ""
            r = self.bones.get((i, "rotation"), zero) if i not in without else zero
            t = self.bones.get((i, "translation"), zero)
            size[i] = (1 + self.bones[(i, "size")]) * size[""] if (i, "size") in self.bones else size[up]
            k = size[i] / size[up]
            if not (r.any() or t.any() or k != 1):
                out[i] = out[up]
                continue
            plain = False
            m = np.eye(4)
            m[:3, :3] = rig.local(i, r) * k
            m[:3, 3] = c[i] + t - m[:3, :3] @ c[i]
            out[i] = out[up] @ m
        self.stands = out                   # {bone: where it takes what hangs on it}
        p = b.pos + self.moves
        if plain:
            return p @ out[""][:3, :3].T + out[""][:3, 3]
        return upgrade.move(p, upgrade.blend(out, b.joints, b.skin))


# ------------------------------------------------------------------ from body to body
class Closest:
    """The nearest place on a surface: (corners of the triangle there, how much each counts, how far away)."""

    def __init__(self, pos, tri):
        self.pos, self.tri = pos, tri
        self.near = upgrade.tailor.Near(pos, .8)
        o = np.argsort(tri.reshape(-1), kind="stable")
        who = tri.reshape(-1)[o]
        n = np.bincount(who, minlength=len(pos))
        self.used = np.flatnonzero(n)
        if len(self.used) < len(pos):
            self.near = upgrade.tailor.Near(pos[self.used], .8)
        m = min(int(n.max()), 12)
        start = np.cumsum(n) - n
        k = np.minimum(np.arange(m)[None], np.maximum(n - 1, 0)[:, None])
        self.around = (o // 3)[np.minimum(start[:, None] + k, len(o) - 1)]

    def __call__(self, q, k=5):
        w, far, tri = np.zeros((len(q), 3)), np.zeros(len(q)), np.zeros(len(q), int)
        for s in range(0, len(q), 40000):
            x = q[s:s + 40000]
            _d, i = self.near.query(x, k)
            t = self.around[self.used[np.asarray(i).reshape(len(x), -1)]].reshape(len(x), -1)
            c = self.pos[self.tri[t]]
            b = _nearest_in(x[:, None], c)
            d = np.linalg.norm((c * b[..., None]).sum(2) - x[:, None], axis=2)
            best = d.argmin(1)
            r = np.arange(len(x))
            tri[s:s + 40000], w[s:s + 40000], far[s:s + 40000] = t[r, best], b[r, best], d[r, best]
        return self.tri[tri], w, far, tri


def _nearest_in(p, t):
    """The weights of the corners at the place in each triangle that is nearest to p."""
    a, b, c = t[..., 0, :], t[..., 1, :], t[..., 2, :]
    ab, ac, ap = b - a, c - a, p - a

    def dot(x, y):
        return (x * y).sum(-1)
    d00, d01, d11, d20, d21 = dot(ab, ab), dot(ab, ac), dot(ac, ac), dot(ap, ab), dot(ap, ac)
    den = np.maximum(d00 * d11 - d01 * d01, 1e-18)
    v, w = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    out = np.stack([1 - v - w, v, w], -1)
    bad = (out < 0).any(-1)
    if bad.any():
        best = np.full(bad.shape, np.inf)
        res = np.zeros_like(out)
        for i, j in ((0, 1), (1, 2), (0, 2)):
            x, y = t[..., i, :], t[..., j, :]
            s = np.clip(dot(p - x, y - x) / np.maximum(dot(y - x, y - x), 1e-18), 0, 1)
            d = ((x + (y - x) * s[..., None] - p) ** 2).sum(-1)
            k = d < best
            best = np.where(k, d, best)
            z = np.zeros_like(out)
            z[..., i], z[..., j] = 1 - s, s
            res = np.where(k[..., None], z, res)
        out = np.where(bad[..., None], res, out)
    return out


def surfaces(b: upgrade.Body, what) -> np.ndarray:
    """The points that belong to surfaces with such a name and to no other one."""
    names = (b.geo.get("polygon_material_groups") or {}).get("values") or []
    yes, no = np.zeros(len(b.pos), bool), np.zeros(len(b.pos), bool)
    for p in b.polys:
        (yes if what.search(names[p[1]]) else no)[p[2:]] = True
    return yes & ~no


def skin_tri(b: upgrade.Body) -> np.ndarray:
    """Triangles of the skin: without eyes, teeth and lashes."""
    if not hasattr(b, "_skin_tri"):
        names = (b.geo.get("polygon_material_groups") or {}).get("values") or []
        bad = {i for i, n in enumerate(names) if _EYES.search(n) or _INNER.search(n) or _LASH.search(n) or n in ("EyeSocket", "InnerMouth")}
        b._skin_tri = np.array([(p[2], p[k], p[k + 1]) for p in b.polys if p[1] not in bad for k in range(3, len(p) - 1)])
    return b._skin_tri


class Carry:
    """Where every point of the figure b is on the figure a, by way of Genesis 9."""

    def __init__(self, go: upgrade.Way):
        self.go = go
        a, b, hub = go.a, go.b, go.hub
        tri = hub.triangles()
        if b is hub:
            q = a.hub
        else:
            i, w, _f, _t = Closest(b.hub, tri)(b.posed)
            q = (a.hub[i] * w[..., None]).sum(1)
        self.place = q                      # each point of b, on Genesis 9 in the shape of a
        self.i, self.w, self.far, self.t = Closest(a.posed, skin_tri(a))(q)
        self.eyes, self.inner, self.lash = (surfaces(b, x) for x in (_EYES, _INNER, _LASH))
        self.rot_a = upgrade.blend({k: m for k, m in a.turned.items()}, a.joints, a.skin)
        self.rot_b = upgrade.blend({k: m for k, m in b.turned.items()}, b.joints, b.skin)

    def moves(self, d, whole=False, still=False) -> np.ndarray:
        """The moves of the points of b that do what ``d`` does to a. ``whole``: b takes on the shape of a itself, too.
        ``still``: eyes and teeth stay where they are (an expression)."""
        h = np.einsum("nij,nj->ni", self.rot_a[:, :, :3], d)
        h = (h[self.i] * self.w[..., None]).sum(1)
        if whole:                           # the shape of a, on the body that stands like Genesis 9
            b = self.go.b
            h = h + self.place - b.posed
        for on in (self.eyes, self.inner):
            if on.any():
                h[on] = 0 if still else self._along(h, on)
        return np.linalg.solve(self.rot_b[:, :, :3], h[..., None])[..., 0]

    def _along(self, h, on):
        """Eyes and teeth keep their shape and go with the skin around them."""
        b = self.go.b
        skin = np.zeros(len(b.pos), bool)
        skin[skin_tri(b)] = True
        ids = np.flatnonzero(skin)
        out = np.zeros((on.sum(), 3))
        p = b.pos[on]
        side = np.sign(p[:, 0]) if on is self.eyes else np.zeros(len(p))
        for s in np.unique(side):
            k = side == s
            mid = p[k].mean(0)
            d = np.linalg.norm(b.pos[ids] - mid, axis=1)
            near = ids[np.argsort(d)[:160]]
            out[k] = h[near].mean(0)
        return out

    def centres(self, d) -> dict:
        """{bone of b: how its joint moves with these moves of the points}"""
        b, out = self.go.b, {}
        col = {j: k for k, j in enumerate(b.joints)}
        near = upgrade.tailor.Near(b.pos, .8)
        for i, n in b.nodes.items():
            c = upgrade.vec(n, "center_point")
            k, u = col.get(i), col.get(b.up[i])
            w = b.skin[:, k] * b.skin[:, u] if k is not None and u is not None else np.zeros(len(b.pos))
            part = str(n.get("name") or i)
            if re.search(r"(^|_)[lr]?_?eye$|^[lr]Eye$", part, re.I) and self.eyes.any():
                on = self.eyes & (np.sign(b.pos[:, 0]) == np.sign(c[0]))
                w = on.astype(float)
            if w.sum() < .5:                # a bone that shares no points with the one above: what lies around it
                q = np.asarray(near.query(c[None], 24)[1]).reshape(-1)
                w = np.zeros(len(b.pos))
                w[q] = 1
            else:                           # the ring around the joint, not what is far along the limb
                far = np.linalg.norm(b.pos - c, axis=1)
                w = w / (1 + (far / 6) ** 4)
            out[i] = (d * w[:, None]).sum(0) / w.sum()
        return out


# ------------------------------------------------------------------ eyeballs
# The eyes of the older figures are half as large again as those of Genesis 9, which are a figure of their own. A face that comes
# over with its wide eyes must bring them along: with the small ones there are holes in the corners.
EYES = "/data/DAZ 3D/Genesis 9/Genesis 9 Eyes/Genesis9Eyes.dsf"
_WHITE = re.compile(r"sclera|^eye (left|right)$", re.I)


class Things:
    """A figure of its own that Genesis 9 wears (its eyes), as far as a dial needs it."""

    def __init__(self, url, roots):
        self.path = upgrade.meshview.find(url, roots)
        doc = (dazfile.load_json(self.path) if self.path else None) or {}
        if not doc.get("geometry_library"):
            raise CantDo("The eyes of Genesis 9 are not in your library.")
        self.url, self.geo, self.roots = url, doc["geometry_library"][0], roots
        self.pos, self.polys = np.array(self.geo["vertices"]["values"], float), self.geo["polylist"]["values"]
        self.root = next(n for n in doc["node_library"] if n.get("type") == "figure")
        self.nodes = {str(n["id"]): n for n in doc["node_library"] if n.get("type") == "bone"}
        self.up = {i: upgrade.design._id(n.get("parent")) for i, n in self.nodes.items()}


def _ball(p) -> tuple[np.ndarray, float]:
    """(middle, radius) of the ball that these points lie on"""
    keep = np.ones(len(p), bool)
    for _ in range(3):                      # the cornea and the inside of the eye are not on it
        a = np.c_[2 * p[keep], np.ones(keep.sum())]
        x = np.linalg.lstsq(a, (p[keep] ** 2).sum(1), rcond=None)[0]
        r = float(np.sqrt(max(x[3] + x[:3] @ x[:3], 1e-9)))
        off = np.abs(np.linalg.norm(p - x[:3], axis=1) - r)
        keep = off <= max(np.median(off) * 3, .01)
        if keep.sum() < 12:
            break
    # across, the ball is as wide as its points
    return x[:3], float(max(np.ptp(p[:, 0]), np.ptp(p[:, 1])) / 2)


def eyeballs(b, pos=None) -> dict:
    """{1 (its left) or -1: (middle, radius)} of a figure's eyes"""
    on, out = surfaces(b, _WHITE), {}
    p = b.pos if pos is None else pos
    for s in (1, -1):
        k = on & (np.sign(b.pos[:, 0]) == s)
        if k.sum() > 20:
            out[s] = _ball(p[k])
    return out


def iris(b, pos=None) -> dict:
    """{1 or -1: (the angle from the middle of the eye to the edge of the iris, how wide the iris is from there)}, the angle to the
    edge of the pupil third"""
    p, balls, out = b.pos if pos is None else pos, eyeballs(b, pos), {}
    hub = isinstance(b, Things)             # one surface; its iris lies in a hollow of the ball that ends at this angle
    on, hole = (surfaces(b, re.compile(x, re.I)) for x in (("^eye", "^$") if hub else ("iris", "pupil")))
    for s, (m, _r) in balls.items():
        def angles(k):
            q = p[k & (np.sign(b.pos[:, 0]) == s)] - m
            return np.hypot(q[:, 0], q[:, 1]), np.arctan2(np.hypot(q[:, 0], q[:, 1]), q[:, 2])
        w, t = angles(on)
        k = t < np.radians(29.5) if hub else t < 1.2
        if not k.any():
            continue
        h = angles(hole)[1] if hole.any() else np.array([])
        out[s] = float(t[k].max()), float(w[k].max()), float(np.radians(9)) if hub else float(h.max()) if len(h) else float(t[k].min())
    return out


def _rim(b) -> np.ndarray:
    """The points where the lids end and the inside of the eye socket begins (not on Genesis 9, Genesis 2 and Genesis)"""
    names = (b.geo.get("polygon_material_groups") or {}).get("values") or []
    a, c = set(), set()
    for p in b.polys:
        n = names[p[1]]
        (a if n == "EyeSocket" else c if n in ("Face", "Head") else set()).update(p[2:])
    return np.array(sorted(a & c), int)


def _behind(rim, was, m0, r0, m, r) -> tuple[np.ndarray, float]:
    """The ball (middle, radius) that lies behind these lids as the figure's own one does behind its lids. ``was``: the lids of
    the figure itself, ``m0``, ``r0`` its ball; ``m``, ``r``: about where the new one belongs"""
    gap = (np.linalg.norm(was - m0, axis=1) - r0) / r0
    x = np.array([*m, r], float)
    first, hold = x.copy(), np.array([.6, .6, .15, .6])       # the lids tell how deep it lies; the maker's shape the rest
    for _ in range(12):
        v = rim - x[:3]
        n = np.linalg.norm(v, axis=1)
        e = np.r_[n - x[3] * (1 + gap), hold * (x - first)]
        j = np.r_[np.c_[-v / n[:, None], -(1 + gap)], np.diag(hold)]
        x = x - np.linalg.lstsq(j, e, rcond=None)[0]
    return x[:3], float(np.clip(x[3], .75 * r0, 1.35 * r0))


# ------------------------------------------------------------------ a new dial
def dial(b: upgrade.Body, name: str, label: str, d: np.ndarray, centres: dict, turns: dict, url: str, region: str, group: str) -> dict:
    """The file of a new dial of the figure. ``turns``: {bone: degrees}"""
    from urllib.parse import quote
    base = quote(b.url)
    root = str(b.root["id"])
    fs = []

    def add(bone, prop, v):
        if abs(v) < 1e-5:
            return
        fs.append({"output": "%s:%s#%s?%s" % (quote(str(b.nodes[bone].get("name") or bone)), base, quote(bone), prop),
                   "operations": [{"op": "push", "url": "%s:#%s?value" % (quote(root), quote(name))}, {"op": "push", "val": round(float(v), 7)},
                                  {"op": "mult"}]})
    for i, c in centres.items():
        n = b.nodes[i]
        # a bone ends where the next one begins
        end = upgrade.vec(n, "end_point")
        below = [j for j in b.nodes if b.up[j] == i and np.linalg.norm(upgrade.vec(b.nodes[j], "center_point") - end) < 1.5]
        e = centres[below[0]] if below else c
        for k, ax in enumerate("xyz"):
            add(i, "center_point/" + ax, c[k])
        for k, ax in enumerate("xyz"):
            add(i, "end_point/" + ax, e[k])
    for i, r in turns.items():
        for k, ax in enumerate("xyz"):
            add(i, "rotation/" + ax, r[k])
    on = np.flatnonzero(np.linalg.norm(d, axis=1) > 1e-4)
    m = {"id": name, "name": name, "parent": "%s#%s" % (base, quote(str(b.geo.get("id") or "geometry"))),
         "presentation": {"type": "Modifier/Shape" if not turns and region != "Head" or centres else "Modifier/Pose", "label": label, "description": "",
                          "icon_large": "", "colors": [[.3529412, .3529412, .3529412], [1, 1, 1]]},
         "channel": {"id": "value", "type": "float", "name": "Value", "label": label, "auto_follow": True, "value": 0, "min": 0, "max": 1,
                     "clamped": True, "display_as_percent": True, "step_size": .01},
         "region": region, "group": group}
    if fs:
        m["formulas"] = fs
    m["morph"] = {"vertex_count": len(b.pos), "deltas": {"count": len(on), "values": [
        [int(i), *(round(float(x), 6) for x in d[i])] for i in on]}}
    return {"file_version": "0.6.0.0", "asset_info": upgrade_info("modifier", url), "modifier_library": [m],
            "scene": {"modifiers": [{"id": name + "-1", "url": "#" + quote(name)}]}}


def upgrade_info(kind, url):
    from .tailor_save import _info
    return _info(kind, url)


_JAW = ("lowerjaw", "lowerJaw")



class Shaped:
    """A shape on the other figure."""

    def __init__(self, go: upgrade.Way, look: Look, kind: str):
        """``kind``: "shape", "character" (the other figure becomes that person as a whole) or "expression"."""
        self.look, self.go = look, go
        a, b, c = go.a, go.b, carry(go)
        self.turns, self.eye_bones, self.eyes = {}, {}, None        # eyes: (the eyes of Genesis 9, the moves of their points)
        if kind == "expression":
            # the jaw and the eyes turn as bones, so that teeth and eyes go with them; the rest are moves of the skin
            face = [i for i in a.nodes if str(a.nodes[i].get("name")) in (*_JAW, "lEye", "rEye", "l_eye", "r_eye")]
            for i in face:
                r = look.bones.get((i, "rotation"))
                y = go.names.get(i)
                if r is not None and np.abs(r).max() > .01 and y:
                    self.turns[y] = r
            d = look.posed(without=face) - a.pos
            self.moves = c.moves(d, still=True)
            self.centres = {}
        else:
            d = look.posed() - a.pos
            self.moves = c.moves(d, whole=kind == "character")
            if kind == "character":         # it stands on the floor
                self.floor = b.pos[:, 1].min() - (b.pos + self.moves)[:, 1].min()
                self.moves[:, 1] += self.floor
            self._eyes(kind == "character", c.eyes)
            self.centres = c.centres(self.moves)
            for i, m in self.eye_bones.items():
                self.centres[i] = m
        if np.linalg.norm(self.moves, axis=1).max() < 1e-3 and not self.turns:
            raise CantDo("This does not change the shape of %s: %s" % (a.name, "its dials were not found in your library (%s)." % ", ".join(
                os.path.basename(m) for m in look.missing[:3]) if look.missing else "its dials do nothing that shows on the body."))

    def _eyes(self, whole, on) -> None:
        """The eyeballs get the place and the size they have in the shape."""
        a, b, look = self.go.a, self.go.b, self.look

        def head(f):
            return f.turned.get(f.bone("head"), np.eye(4))

        def eye(f, s):
            return f.bone(("l" if s > 0 else "r") + ("_eye" if f.name == upgrade.HUB else "Eye"))

        def apart(f):
            try:
                return Things(EYES, f.roots) if f.name == upgrade.HUB else f
            except CantDo:
                return None
        own, to = apart(a), apart(b)
        if own is None or to is None:
            return
        was = eyeballs(own)
        if own is a:
            now = eyeballs(a, look.posed())
        else:                               # the eyes are apart: their bones tell where they go
            look.posed()
            now = {}
            for s, (m, r) in was.items():
                e = look.stands[eye(a, s)]
                now[s] = (e @ [*(m + look.bones.get((eye(a, s), "center_point"), 0)), 1])[:3], r * np.cbrt(np.linalg.det(e[:3, :3]))
        mine = eyeballs(to)
        if not all(set(x) == {1, -1} for x in (was, now, mine)):
            return
        ta, back = head(a), np.linalg.inv(head(b))
        floor = getattr(self, "floor", 0.0)
        d = np.zeros_like(to.pos)
        side = np.where(to.pos[:, 0] > 0, 1, -1)
        part = np.ones(len(to.pos), bool) if to is not b else on
        rim, ring, seen = _rim(b), iris(to), iris(own)
        for s, (m, r) in mine.items():
            m1 = (ta @ [*now[s][0], 1])[:3]
            if whole:
                m2, r2 = (back @ [*m1, 1])[:3] + [0, floor, 0], now[s][1]
                k3 = rim[np.sign(b.pos[rim, 0]) == s]
                if len(k3) > 8:
                    m2, r2 = _behind(b.pos[k3] + self.moves[k3], b.pos[k3], m, r, m2, r * now[s][1] / was[s][1])
                else:                       # a little larger, further back: no gap in the corners where the lids differ
                    m2, r2 = m2 - [0, 0, .04 * r2], 1.04 * r2
                k = r2 / r
            else:
                m2, k = m + back[:3, :3] @ (m1 - (ta @ [*was[s][0], 1])[:3]), now[s][1] / was[s][1]
            i = part & (side == s)
            q = to.pos[i] - m
            if whole and s in ring and s in seen:       # the iris keeps the size it has on the maker's figure
                t0, w0, _p = ring[s]
                t1 = np.arcsin(np.clip(np.sin(t0) * seen[s][1] * now[s][1] / was[s][1] / (w0 * k), .1, .9))
                flat, far = np.hypot(q[:, 0], q[:, 1]), np.linalg.norm(q, axis=1)
                t = np.arctan2(flat, q[:, 2])
                t2 = np.interp(t, [0, t0, np.pi / 2, np.pi], [0, t1, np.pi / 2, np.pi])
                q = np.c_[q[:, :2] / np.maximum(flat, 1e-9)[:, None] * (far * np.sin(t2))[:, None], far * np.cos(t2)]
            d[i] = q * k + m2 - to.pos[i]
            j = eye(b, s)
            if j:
                c = upgrade.vec(b.nodes[j], "center_point")
                self.eye_bones[j] = (c - m) * k + m2 - c
        if to is b:
            self.moves[on] = d[on]
        else:
            self.eyes = to, d


_CARRY: list = []


def carry(go) -> Carry:
    if not _CARRY or _CARRY[0].go is not go:
        _CARRY[:] = [Carry(go)]
    return _CARRY[0]


def scene_dials(doc: dict) -> dict:
    """{(file, id): value} of the dials of a character or a preset"""
    out = {}
    sc = doc.get("scene") or {}
    for m in sc.get("modifiers") or ():
        f, n, _p = split(m.get("url"))
        ch = m.get("channel") or {}
        v = ch.get("current_value", ch.get("value"))
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v and "/morphs/" in f.lower():
            out[(f, n)] = float(v)
    for a in sc.get("animations") or ():
        s = upgrade_pose.split(a.get("url"))
        v = [k[1] for k in a.get("keys") or () if isinstance(k, list) and len(k) > 1 and isinstance(k[1], (int, float))]
        if s and s[1] and s[2].startswith("value") and any(v):
            out[("", s[1])] = float(max(v, key=abs))
    return out
