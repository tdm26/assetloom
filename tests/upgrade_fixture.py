"""Two made-up figures: the one of tailor_fixture in the folder of Genesis 9, and one that is a bit bigger, holds its arms
higher and has other names for its bones, in the folder of Genesis 8 Female; with the "clone" files that DAZ ships."""
import json
import os

import numpy as np

import tailor_fixture as T
from assetloom import tailor, upgrade

BIG, UP = 1.06, 20.0
F8 = "/data/DAZ 3D/" + tailor.FIGURES["Genesis 8 Female"]
NAMES = {"hip": "hip", "pelvis": "pelvis", "spine1": "abdomenLower", "spine3": "chestLower", "neck1": "neckLower", "head": "head"}
for _a, _b in (("shoulder", "Collar"), ("upperarm", "ShldrBend"), ("forearm", "ForearmBend"), ("hand", "Hand"), ("thigh", "ThighBend"),
               ("shin", "Shin"), ("foot", "Foot")):
    NAMES["l_" + _a], NAMES["r_" + _a] = "l" + _b, "r" + _b


def _arms(way=1):
    """{bone: how the arms are lifted}, in the size of the second figure"""
    out = {}
    for b, (par, a, _e) in T.BONES.items():
        s = 1 if b.startswith("l_") else -1
        m = upgrade.about(upgrade.turn((0, 0, way * s * UP)), BIG * np.array(a, float)) if b.endswith("_upperarm") else np.eye(4)
        out[b] = out.get(par, np.eye(4)) @ m
    return out


def figures(root):
    """Writes both; returns the points of (the first, the second)."""
    root = str(root)
    T.figure(root)
    pos, f = T.surface(T.SUIT)
    w = T.weights(pos, T.SUIT)
    lift = _arms()
    big = upgrade.move(pos * BIG, upgrade.blend(lift, T.SUIT, w))
    at = {b: ((lift[b] @ [*(BIG * np.array(a, float)), 1])[:3], (lift[b] @ [*(BIG * np.array(e, float)), 1])[:3]) for b, (_p, a, e) in T.BONES.items()}
    nodes = T._nodes("Genesis8Female", T.SUIT)
    clone = []
    for n in nodes[1:]:
        old = n["id"]
        n["id"] = n["name"] = n["label"] = NAMES[old]
        par = n["parent"][1:]
        n["parent"] = "#" + NAMES.get(par, par)
        n["center_point"], n["end_point"] = T._xyz(at[old][0]), T._xyz(at[old][1])
        s = 1 if old.startswith("l_") else -1
        clone.append({"id": NAMES[old], "parent": NAMES.get(par, "ROOT_SKELETON"), "center_point": list(map(float, at[old][0])),
                      "orientation": [0, 0, 0], "translation": [0, 0, 0], "rotation": [0, 0, -s * UP if old.endswith("_upperarm") else 0]})
    sk = T._skin(w, T.SUIT, "Genesis8Female", "g8", len(pos))
    for j in sk["skin"]["joints"]:
        j["id"] = NAMES[j["id"]]
        j["node"] = "#" + j["id"]
    T._write(root, F8, {
        "file_version": "0.6.0.0", "asset_info": {"id": F8.replace(" ", "%20"), "type": "figure"},
        "geometry_library": [{"id": "g8", "name": "g8", "type": "subdivision_surface", "vertices": {"count": len(big), "values": big.round(5).tolist()},
                              "polygon_groups": {"count": 1, "values": ["body"]}, "polygon_material_groups": {"count": 1, "values": ["Body"]},
                              "polylist": {"count": len(f), "values": [[0, 0, *map(int, q)] for q in f]}}],
        "node_library": nodes, "modifier_library": [sk]})
    hub = "/data/DAZ 3D/Genesis 9/Base/"
    T._write(root, hub + "Tools/Clones/CloneGenesis8Female.dsj", {"file_type": "template_clone", "nodes": clone})
    d = pos * (BIG - 1)
    T._write(root, hub + "Morphs/Daz 3D/Clones/CloneGenesis8Female.dsf", {
        "file_version": "0.6.0.0", "modifier_library": [{"id": "CloneGenesis8Female", "morph": {
            "vertex_count": len(pos), "deltas": {"count": len(pos), "values": [[i, *map(float, v)] for i, v in enumerate(d)]}}}]})
    return pos, big


def pose(root, figure, turns, folder="Poses"):
    """A pose preset. ``turns``: {bone: (x, y, z)}"""
    keys = [{"url": "name://@selection/%s:?rotation/%s/value" % (b, k), "keys": [[0, float(v)]]}
            for b, xyz in turns.items() for k, v in zip("xyz", xyz)]
    rel = "/People/%s/%s/Loom/Loom Pose.duf" % (figure, folder)
    return T._write(root, rel, {"file_version": "0.6.0.0", "asset_info": {"id": rel.replace(" ", "%20"), "type": "preset_pose"},
                                "scene": {"animations": keys}})


def load(p):
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def before(root):
    """Every file with its content: what an upgrade must not change."""
    return {os.path.join(d, f): open(os.path.join(d, f), "rb").read() for d, _s, fs in os.walk(root) for f in fs}
