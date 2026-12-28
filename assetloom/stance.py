"""A pose of the library, to try clothes in (the Tailor tab)."""
from __future__ import annotations

import os

import numpy as np

from . import dazfile, upgrade, upgrade_pose
from .design import CantDo

_RIGS: dict = {}


class Stance:
    """How a pose turns the bones. Where it moves the figure to is left out: it stays in view."""

    def __init__(self, name: str, path: str, local: dict):
        self.name, self.path, self.local = name, path, local        # {name of a bone: its turn, 3x3}

    def turns(self, bones: dict) -> dict:
        """{bone: its matrix}. ``bones``: {name: (where its joint is, .., the bone above it)}"""
        made: dict = {}

        def matrix(n):
            if n not in bones:
                return np.eye(4)
            if n not in made:
                m = matrix(bones[n][2])
                made[n] = m @ upgrade.about(self.local[n], bones[n][0]) if n in self.local else m
            return made[n]
        return {n: matrix(n) for n in bones}


def read(path: str, figure: str, roots) -> Stance:
    """``figure``: who takes the pose"""
    name = os.path.splitext(os.path.basename(path))[0]
    doc = dazfile.load_json(path)
    if not isinstance(doc, dict) or not (doc.get("scene") or {}).get("animations"):
        raise CantDo("%s is not a pose." % name)
    if figure not in _RIGS:
        _RIGS.clear()                                           # figures are large: one is kept
        _RIGS[figure] = upgrade_pose.Rig(upgrade.body(figure, roots))
    rig = _RIGS[figure]
    frames, _dials, _other = upgrade_pose.read(doc, rig.b)
    given = frames[min(frames)][0]
    local = {str(rig.b.nodes[i].get("name") or i): rig.local(i, rig.clamp(i, r)) for i, r in given.items() if np.abs(r).max() > 1e-3}
    if not local:
        raise CantDo("%s does not move a %s figure. Choose a pose that is made for it." % (name, figure))
    return Stance(name, path, local)
