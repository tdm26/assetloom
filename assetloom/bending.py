"""How the skin of a figure bends at its joints, as DAZ Studio does it.

Turning each point by the mean of its bones pinches a hip or a knee that is bent far. DAZ Studio has two answers, and both are
in the figure's own files: Genesis 9 mixes that way half and half with dual quaternions, which keep a limb as thick as it is,
and small shapes ("corrective" morphs) come in as a joint turns and put the flesh where it belongs."""
from __future__ import annotations

import os
import re

import numpy as np

from . import dazfile

BY_JOINT = re.compile(r"^(body_cbs_|p?JCM|.*_CTRLMD_)", re.I)
_KEPT: dict = {}                    # figures are large: one is kept


def mix_of(doc: dict) -> float:
    """How much of the bending is done with dual quaternions, 0 to 1."""
    for m in (doc or {}).get("modifier_library") or []:
        for e in m.get("extra") or [] if m.get("skin") else ():
            if isinstance(e, dict) and e.get("type") == "skin_settings":
                if e.get("blend_mode") == "BlendLinearDualQuat":
                    v = [x[1] for x in (e.get("blend_weights") or {}).get("values") or [] if isinstance(x, list) and len(x) > 1]
                    return float(np.clip(np.mean(v), 0, 1)) if v else .5
                return 1.0 if e.get("general_map_mode") == "DualQuat" and e.get("binding_mode") == "General" else 0.0
    return 0.0


def _quats(m: np.ndarray) -> np.ndarray:
    """(w x y z) of each of these turns"""
    d = np.einsum("nii->ni", m)
    q = np.sqrt(np.maximum(np.stack([1 + d.sum(1), 1 + 2 * d[:, 0] - d.sum(1), 1 + 2 * d[:, 1] - d.sum(1), 1 + 2 * d[:, 2] - d.sum(1)], 1), 0)) / 2
    a, b, c = m[:, 2, 1] - m[:, 1, 2], m[:, 0, 2] - m[:, 2, 0], m[:, 1, 0] - m[:, 0, 1]
    xy, xz, yz = m[:, 0, 1] + m[:, 1, 0], m[:, 0, 2] + m[:, 2, 0], m[:, 1, 2] + m[:, 2, 1]
    ways = np.stack([np.stack([4 * q[:, 0] ** 2, a, b, c], 1), np.stack([a, 4 * q[:, 1] ** 2, xy, xz], 1),
                     np.stack([b, xy, 4 * q[:, 2] ** 2, yz], 1), np.stack([c, xz, yz, 4 * q[:, 3] ** 2], 1)], 1)
    out = ways[np.arange(len(m)), q.argmax(1)]                  # the largest one is the safe one to divide by
    return out / np.linalg.norm(out, axis=1, keepdims=True)


def _times(a, b) -> np.ndarray:
    w, x, y, z = np.moveaxis(a, -1, 0)
    k, l, m, n = np.moveaxis(b, -1, 0)
    return np.stack([w * k - x * l - y * m - z * n, w * l + x * k + y * n - z * m, w * m - x * n + y * k + z * l, w * n + x * m - y * l + z * k], -1)


def blend(turned: dict, joints, skin, mix: float) -> np.ndarray:
    """The matrix of each point, like upgrade.blend. ``turned``: {bone: its matrix, only turned and moved}"""
    from . import upgrade
    out = upgrade.blend(turned, joints, skin)
    if mix <= 0 or not len(joints):
        return out
    m = np.stack([turned.get(j, np.eye(4)) for j in joints] + [np.eye(4)])
    skin = np.asarray(skin, float)
    w = np.concatenate([skin, np.maximum(1 - skin.sum(1, keepdims=True), 0)], 1)
    q = _quats(m[:, :3, :3])
    t = np.concatenate([np.zeros((len(m), 1)), m[:, :3, 3]], 1)
    dual = _times(t, q) / 2
    w = w * np.where((q @ q.T)[w.argmax(1)] < 0, -1, 1)         # q and -q are the same turn: all on the side of the main bone
    a, b = w @ q, w @ dual
    n = np.linalg.norm(a, axis=1, keepdims=True)
    a, b = a / n, b / n
    x, y, z = a[:, 1], a[:, 2], a[:, 3]
    r = np.empty((len(a), 3, 4))
    r[:, 0, 0], r[:, 1, 1], r[:, 2, 2] = 1 - 2 * (y * y + z * z), 1 - 2 * (x * x + z * z), 1 - 2 * (x * x + y * y)
    for i, j, u, v in ((0, 1, x * y, z), (1, 2, y * z, x), (2, 0, x * z, y)):
        r[:, i, j], r[:, j, i] = 2 * (u - a[:, 0] * v), 2 * (u + a[:, 0] * v)
    r[:, :, 3] = 2 * _times(b, a * [1, -1, -1, -1])[:, 1:]
    return out * (1 - mix) + r * mix


class Joints:
    """The shapes that come in when the joints of a figure turn."""

    def __init__(self, path: str, doc: dict, n: int):
        """``path``: the figure's own file"""
        from . import upgrade
        self.n, self.bones, self.mods = n, {}, {}
        for b in doc.get("node_library") or []:
            o = upgrade.turn(upgrade.vec(b, "orientation"), "XYZ")
            self.bones[str(b.get("name") or b.get("id"))] = o, str(b.get("rotation_order") or "XYZ")
        top = os.path.join(os.path.dirname(path), "Morphs")
        for maker in self._list(top):
            if maker.lower() != "daz 3d":
                continue
            for pack in self._list(os.path.join(top, maker)):
                here = os.path.join(top, maker, pack)
                for f in self._list(here):
                    if f.lower().endswith(".dsf") and BY_JOINT.match(f):
                        for m in (dazfile.load_json(os.path.join(here, f)) or {}).get("modifier_library") or []:
                            if m.get("formulas"):
                                self.mods[f.lower(), str(m.get("id"))] = m
        self.moves = {}
        for k, m in self.mods.items():
            mo = m.get("morph") or {}
            d = (mo.get("deltas") or {}).get("values") or []
            if d and mo.get("vertex_count", -1) in (-1, n):
                d = np.asarray(d, float)
                i = d[:, 0].astype(int)
                self.moves[k] = i[i < n], d[i < n, 1:4]

    @staticmethod
    def _list(folder) -> list:
        try:
            return sorted(os.listdir(folder))
        except OSError:
            return []

    def values(self, turned: dict, up: dict) -> dict:
        """{shape: how much of it}. ``up``: {bone: the bone above it}"""
        from . import upgrade, upgrade_shape
        turns, done = {}, {}

        def degrees(bone):
            if bone not in turns:
                o, order = self.bones.get(bone) or (np.eye(3), "XYZ")
                m = turned.get(up.get(bone), np.eye(4))[:3, :3].T @ turned.get(bone, np.eye(4))[:3, :3]
                r = upgrade.angles(o.T @ m @ o, order)
                a, b, c = ("XYZ".index(x) for x in order)       # the other way to write the same turn
                q = r.copy()
                q[a], q[b], q[c] = r[a] + 180, 180 - r[b], r[c] + 180
                q = (q + 180) % 360 - 180
                turns[bone] = r if np.abs(r).sum() <= np.abs(q).sum() else q
            return turns[bone]

        def of(url):
            p, name, prop = upgrade_shape.split(url)
            if prop.startswith("rotation/"):
                return float(degrees(name)["xyz".index(prop[-1])]) if turned else 0.0
            k = os.path.basename(p).lower(), name
            if k in self.mods:
                return value(k)
            return 1.0 if "basejointcorrectives" in k[0] else 0.0   # DAZ Studio's switch for all of them is on

        def value(k):
            if k not in done:
                done[k] = 0.0                                   # two that ask for each other
                add, times = 0.0, 1.0
                for f in self.mods[k]["formulas"]:
                    if upgrade_shape.split(f.get("output"))[1:] != (k[1], "value"):
                        continue
                    x = upgrade_shape._work_out(f.get("operations"), of)
                    if x is not None and f.get("stage") == "mult":
                        times *= x
                    elif x is not None:
                        add += x
                c = self.mods[k].get("channel") or {}
                x = add * times
                done[k] = float(np.clip(x, c.get("min", 0), c.get("max", 1))) if c.get("clamped") else x
            return done[k]
        return {k: v for k in self.moves if abs(v := value(k)) > 1e-4}

    def shape(self, turned: dict, up: dict) -> np.ndarray:
        """How far each point of the figure goes before it is turned."""
        out = np.zeros((self.n, 3))
        for k, v in self.values(turned, up).items():
            i, d = self.moves[k]
            np.add.at(out, i, d * v)
        return out


def shape(fig, turned: dict, bones: dict) -> np.ndarray:
    """``fig``: a tailor.Figure, ``bones``: {name: (.., .., the bone above it)}"""
    j = _KEPT.get(fig.path)
    if j is None:
        j = Joints(fig.path, dazfile.load_json(fig.path) or {}, len(fig.pos))
        _KEPT.clear()
        _KEPT[fig.path] = j
    return j.shape(turned, {k: v[2] for k, v in bones.items()})


def bent(fig, turned: dict, bones: dict) -> tuple:
    """(the matrix of each point of the figure, with what its joints do to it; how far that moves the point at rest)"""
    m, d = blend(turned, fig.joints, fig.skin, fig.mix), shape(fig, turned, bones)
    m[:, :, 3] += np.einsum("nij,nj->ni", m[:, :, :3], d)
    return m, d
