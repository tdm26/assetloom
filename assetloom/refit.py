"""Clothing goes over to another Genesis figure while it is worked on in the Tailor or Design tab: which file is worn there,
and what was already done to it comes along. The new item itself is made by the Upgrade tool (upgrade_item.py), on the maker's
own mesh: the same points in the same order, at other places."""
from __future__ import annotations

import copy
import os

import numpy as np

from . import classify, upgrade_item
from .design import CantDo


def start_from(item: str, target: str) -> tuple[str, bool]:
    """(the file to begin with, whether it is made for ``target`` already). One that was made for another figure here goes
    back to the maker's item: that is never changed twice."""
    r = upgrade_item.recipe_of(item)
    if not r:
        return item, False
    if upgrade_item._same(r.get("to", ""), target):
        return item, True
    maker = os.path.join(classify.daz_library_root(item), *str(r.get("item", "")).split("/"))
    if not os.path.isfile(maker):
        raise CantDo("The maker's item this one was made from is no longer in your library, so it can't be changed for %s." % target)
    return maker, upgrade_item._same(r.get("from", ""), target)


class Along:
    """Places on the clothing before, on the clothing now."""

    def __init__(self, pos, normal, new, normal2):
        self.pos, self.normal, self.new, self.normal2 = pos, normal, new, normal2

    def _near(self, p) -> tuple[np.ndarray, np.ndarray]:
        d = np.linalg.norm(self.pos - p, axis=1)
        i = np.argsort(d)[:6]
        w = 1 / (d[i] + .05) ** 2
        return i, w / w.sum()

    def at(self, p) -> list:
        p = np.asarray(p, float)
        i, w = self._near(p)
        return [float(v) for v in p + w @ (self.new[i] - self.pos[i])]

    def facing(self, p, f) -> list:
        """Which way it faces there now: turned as much as the cloth is."""
        i, w = self._near(np.asarray(p, float))
        a, b = w @ self.normal[i], w @ self.normal2[i]
        a, b, f = a / max(np.linalg.norm(a), 1e-9), b / max(np.linalg.norm(b), 1e-9), np.asarray(f, float)
        axis, c = np.cross(a, b), float(a @ b)
        if c < -.9:                                     # no telling: a fold, or the lining
            return [float(v) for v in f]
        out = f * c + np.cross(axis, f) + axis * (axis @ f) / (1 + c)
        return [float(v) for v in out]


def _same_points(a, b) -> bool:
    return a is not None and b is not None and len(a) == len(b)


def shape(old, new, s):
    """What was changed on a garment (tailor.Shape), for the same garment on another figure; None when it can't come along."""
    if not _same_points(old.cloth.pos, new.cloth.pos):
        return None
    s = s.copy()
    go = Along(old.cloth.pos, old.cloth.normals(), new.cloth.pos, new.cloth.normals())
    was, now = {e.key: e for e in old.ends}, {e.key: e for e in new.ends}
    if any(k not in now for k in [*s.length, *s.width]):
        return None
    for k, v in s.length.items():                       # arms and legs of another figure are longer or shorter
        a, b = was[k], now[k]
        s.length[k] = float(v * b.length / a.length) if a.length > 1 and b.length > 1 else float(b.length + v - a.length)
    for one in s.pulls:
        if one.get("at") is not None:
            one["at"] = go.at(one["at"])
        if one.get("path"):
            one["path"] = [go.at(p) for p in one["path"]]
    for p in s.parts:
        if p.get("at") is not None and p.get("facing") is not None:
            p["facing"] = go.facing(p["at"], p["facing"])
            p["at"] = go.at(p["at"])
    return s


def designs(old, new) -> bool:
    """Puts the designs of one design.Work on another, and what was taken off; False when they can't come along."""
    new.cleans = [c for c in old.cleans if new.sheet_of(c.sheet)]
    if not old.layers:
        return True
    if old.mesh.flat or new.mesh.flat or not _same_points(old.mesh.pos, new.mesh.pos):
        return False
    go = Along(old.mesh.pos, old.mesh.normal, new.mesh.pos, new.mesh.normal)
    for la in old.layers:
        x = copy.copy(la)
        x.at, x.facing = tuple(go.at(la.at)), tuple(go.facing(la.at, la.facing))
        new.layers.append(x)
    return True
