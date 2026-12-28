"""What a character wears on its face from the start: the colors of its eyes, and its eyebrows.

The eyes of Genesis 9 are a figure of their own, which a script of the figure loads after it ("post load"), together with
the lashes and the eyebrows, and gives the maker's materials. On the older figures the eyes are surfaces of the body."""
from __future__ import annotations

import copy
import os
import re
from io import BytesIO
from urllib.parse import quote, unquote

import numpy as np

from . import dazfile, meshview, upgrade, upgrade_save, upgrade_shape, upgrade_skin
from .design import CantDo

_BALL = re.compile(r"^eye (left|right)$|sclera|iris|pupil", re.I)
_LOOK = re.compile(r"^(diffuse|Diffuse Color)$", re.I)
_UNDER = "Translucency Color"               # below the surface the figures show the same picture


# ------------------------------------------------------------------ what the script loads
def addons(doc: dict) -> dict:
    """{"Follower/Attachment/Head/Face/Eyes": {"AssetName", "AssetFile", "Presets"}} of a character; changes in it count"""
    for e in (doc.get("scene") or {}).get("extra") or ():
        v = ((e.get("settings") or {}).get("PostLoadAddons") or {}).get("value") if isinstance(e, dict) else None
        if isinstance(v, dict):
            return v
    return {}


def addon(doc: dict, what: str):
    """(the settings of the thing, the value of its material preset) or (None, None)"""
    for k, v in addons(doc).items():
        s = v.get("value") if isinstance(v, dict) else None
        if k.lower().endswith("/" + what) and isinstance(s, dict):
            m = (((s.get("Presets") or {}).get("value") or {}).get("Mat") or {}).get("value")
            return s, m if isinstance(m, dict) else None
    return None, None


def _load(url, roots):
    p = meshview.find("/" + str(url).replace("\\", "/").lstrip("/"), roots) if url else None
    d = dazfile.load_json(p) if p else None
    return d if isinstance(d, dict) else None


# ------------------------------------------------------------------ the picture of the eyes
class Eyes:
    """The surfaces of a figure's eyes, laid on balls around x = 10 and -10."""

    def __init__(self, f, layout=""):
        self.f, self.mesh = f, meshview.read({}, "%s#%s" % (quote(f.url), quote(str(f.geo["id"]))), layout, f.roots)
        if self.mesh is None:
            self.mesh = meshview.read({}, "%s#%s" % (quote(f.url), quote(str(f.geo["id"]))), str(f.geo.get("default_uv_set") or ""), f.roots)
        balls, self.ring = upgrade_shape.eyeballs(f), upgrade_shape.iris(f)
        if self.mesh is None or set(balls) != {1, -1} or set(self.ring) != {1, -1}:
            raise CantDo("The eyes of this figure can't be read.")
        m = self.mesh
        self.tri = np.flatnonzero(np.isin(m.surf, [i for i, n in enumerate(m.surfaces) if _BALL.search(n)]))
        self.place, self.turn, self.far = np.zeros_like(f.pos), np.zeros(len(f.pos)), np.zeros(len(f.pos))
        self.side = np.where(f.pos[:, 0] > 0, 1, -1)
        self.round = np.zeros((len(f.pos), 2))
        for s, (c, r) in balls.items():
            k = self.side == s
            q = f.pos[k] - c
            flat = np.hypot(q[:, 0], q[:, 1])
            self.turn[k], self.far[k] = np.arctan2(flat, q[:, 2]), np.linalg.norm(q, axis=1) / r
            self.round[k] = q[:, :2] / np.maximum(flat, 1e-9)[:, None]
            if isinstance(f, upgrade_shape.Things):     # one sees the back of the hollow behind the iris through the pupil
                t = self.turn[k]
                self.turn[k] = np.where(self.far[k] < .82, self.ring[s][2] * np.minimum(1, (np.pi - t) / (np.pi - .9)), t)
        self.place = self.at(self.turn)

    def at(self, turn):
        return np.c_[self.round * np.sin(turn)[:, None], np.cos(turn)] + np.c_[self.side * 10., np.zeros((len(turn), 2))]


def picture(a, b, pics: dict, layout=""):
    """The maker's picture of the eyes in the layout of the figure b. ``pics``: {surface of a: picture}"""
    ea, eb = Eyes(a, layout), Eyes(b)
    # pupil on pupil, iris on iris, white on white
    turn = eb.turn.copy()
    for s in (1, -1):
        ia, pa, ib, pb = *ea.ring[s][::2], *eb.ring[s][::2]
        k = eb.side == s
        turn[k] = np.interp(eb.turn[k], [0, pb, ib, np.pi], [0, pa, ia, np.pi])
    sheet = upgrade_skin.sheet(eb.mesh, eb.tri, eb.at(turn)[eb.mesh.tri[eb.tri]], ea.mesh, ea.tri, ea.place, near=12)
    return upgrade_skin.bake(sheet, pics)


def look(doc, a, roots):
    """({surface: picture}, the tint, the layout) of the eyes of the maker's character"""
    of = doc
    if isinstance(a, upgrade_shape.Things):
        _s, m = addon(doc, "eyes")
        of = _load((m or {}).get("PresetFile"), roots)
        if of is None:
            return {}, None, ""
    of = upgrade_skin.settled(of)
    images, pics, tint, layout, seen = upgrade_skin.Pictures(of, roots), {}, None, "", {}
    for m in (of.get("scene") or {}).get("materials") or ():
        for g in m.get("groups") or ():
            if not _BALL.search(g):
                continue
            for k, ch in upgrade_skin.channels(m):
                w = images.of(ch) if _LOOK.search(k) else None
                if w:
                    if w not in seen:
                        seen[w] = images.open(w)
                    if seen[w] is not None:
                        pics[g], layout = seen[w], str(m.get("uv_set") or layout)
                        tint = ch.get("current_value", ch.get("value"))
    return pics, tint, layout


def _apart(f):
    return upgrade_shape.Things(upgrade_shape.EYES, f.roots) if f.name == upgrade.HUB else f


def _paint(scene, url, tint) -> int:
    """Shows the picture on the eyes in the materials of a file, and in what its "animations" set there"""
    n, keys = 0, []
    for m in scene.get("materials") or ():
        gs = [g for g in m.get("groups") or () if _BALL.search(g)]
        for k, ch in upgrade_skin.channels(m) if gs else ():
            set_ = [a for a in scene.get("animations") or () if (x := upgrade_skin.key_of(a)) and x[0] in gs and x[1] == k]
            if not (_LOOK.search(k) or k == _UNDER and (ch.get("image") or ch.get("image_file") or any(
                    upgrade_skin.key_of(a)[2] != "value" and a["keys"][0][1] for a in set_))):
                continue
            ch.pop("image", None)
            ch["image_file"] = url
            if _LOOK.search(k) and isinstance(tint, list):
                ch["value" if "current_value" not in ch else "current_value"] = list(tint)
            for a in set_:
                what = upgrade_skin.key_of(a)[2]
                if what == "value":
                    if _LOOK.search(k) and isinstance(tint, list):
                        a["keys"] = [[0, list(tint)]]
                    continue
                scene["animations"].remove(a)
                u = a["url"].rpartition("/")[0] + "/image_file"
                if u not in keys:
                    keys.append(u)
            n += 1
    if keys:
        scene["animations"] += [{"url": u, "keys": [[0, url]]} for u in keys]
    return n


def colors(doc: dict, new: dict, go: upgrade.Way, w, root: str, name: str) -> bool:
    """Gives the new character ``new`` the eyes of the maker's one; False when they could not be found."""
    a, b = _apart(go.a), _apart(go.b)
    pics, tint, layout = look(doc, a, go.a.roots)
    if not pics:
        return False
    preset = None
    if b is not go.b:
        _s, m = addon(new, "eyes")
        preset = _load((m or {}).get("PresetFile"), go.a.roots)
        if preset is None:
            return False
        preset = copy.deepcopy(preset)
    im = picture(a, b, pics, layout)
    if im is None or max(b for _a, b in im.convert("RGB").getextrema()) < 24:      # nothing but black: something was not read
        return False
    folder, n = os.path.join(root, *upgrade_skin.FOLDER.split("/"), name), 1
    p = os.path.join(folder, "Eyes.jpg")
    while os.path.exists(p):
        n += 1
        p = os.path.join(folder, "Eyes %d.jpg" % n)
    url = upgrade_save._url(root, p)
    if not _paint((preset or new)["scene"], url, tint):
        return False
    if preset is not None:
        q = os.path.join(upgrade_save.data_folder(root, name), "%s Eyes.duf" % name)
        preset["asset_info"] = upgrade_save._info("preset_material", upgrade_save._url(root, q))
        w.json(q, preset)
        m["PresetFile"] = "/" + os.path.relpath(q, root).replace("\\", "/")
    buf = BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=94, subsampling=0)
    w.bytes(p, buf.getvalue())
    return True


# ------------------------------------------------------------------ the eyebrows
def _follow(doc, item: dict, b, moves, w, name: str, label: str, roots) -> None:
    """Gives the eyebrows ``item`` a dial with the name of the one that shapes the character. DAZ Studio turns it with that, and
    has nothing to work out by itself: with eyebrows of very many points it left them where the plain figure has them."""
    fig = next(n for n in item["scene"]["nodes"] if n.get("geometries"))
    t = upgrade_shape.Things(unquote(str(fig["url"])).partition("#")[0], roots)
    folder = os.path.join(os.path.dirname(t.path), "Morphs", "AssetLoom", "Upgrades")
    p = os.path.join(folder, name.replace("AssetLoom ", "", 1) + ".dsf")
    if os.path.exists(p):
        return
    tri = upgrade_shape.skin_tri(b)
    _ids, share, _far, s = upgrade_shape.Closest(b.pos, tri)(t.pos, 3)
    d = (moves[tri[s]] * share[..., None]).sum(1)
    # dials of the maker for the eyebrows alone, which the maker's character turns: they do nothing on the figure
    on = {}
    for (f, n), v in upgrade_shape.scene_dials(doc).items():
        mods = (_load(f, roots) or {}).get("modifier_library") or [{}]
        if f and not any(((m.get("morph") or {}).get("deltas") or {}).get("values") or m.get("formulas") for m in mods):
            on[n] = v
    for at, _dirs, files in os.walk(os.path.join(os.path.dirname(t.path), "Morphs")):
        for f in files:
            if f.lower().endswith(".dsf") and "AssetLoom" not in at:
                for m in (dazfile.load_json(os.path.join(at, f)) or {}).get("modifier_library") or ():
                    v = np.array(((m.get("morph") or {}).get("deltas") or {}).get("values") or [], float).reshape(-1, 4)
                    if on.get(str(m.get("id"))) and len(v) and v[:, 0].max() < len(d):
                        d[v[:, 0].astype(int)] += v[:, 1:] * on[str(m["id"])]
    url = "%s/Morphs/AssetLoom/Upgrades/%s" % (quote(os.path.dirname(t.url)), quote(os.path.basename(p)))
    w.json(p, upgrade_shape.dial(t, name, label, d, {}, {}, url, "Actor", "/People/AssetLoom"))


def brows(doc: dict, new: dict, go: upgrade.Way, make, w=None, shape=None) -> str:
    """Makes the eyebrows of the maker's character for the other figure, and lets the new character load them: what went wrong,
    or nothing. ``make``: upgrade_item.make, ``shape``: (name, label, moves of the points) of the dial of the character"""
    target, roots = go.b.name, go.a.roots
    old = next((v for k, v in addons(doc).items() if k.lower().endswith("/eyebrows")), None)
    s = (old or {}).get("value")
    if not isinstance(s, dict) or not s.get("AssetFile"):
        return ""
    file, to = meshview.find("/" + str(s["AssetFile"]).replace("\\", "/").lstrip("/"), roots), addons(new)
    if not file:
        return "The eyebrows of the character were not found in your library, so they are left out."
    if not to:
        return "The eyebrows of the character are an item of their own. Upgrade them, too: %s" % os.path.basename(file)
    try:
        path, _notes = make(file, target, roots)
    except CantDo as e:
        return "The eyebrows stay behind. %s" % e
    root = upgrade_save.place(file, target)[0]
    item = dazfile.load_json(path)
    fig = next((n for n in item["scene"].get("nodes") or () if n.get("geometries")), {})
    if shape and fig.get("url"):
        _follow(doc, item, go.b, shape[2], w, shape[0], shape[1], roots)
    s = copy.deepcopy(s)
    s["AssetName"], s["AssetFile"] = str(fig.get("name") or fig.get("id") or s.get("AssetName")), "/" + os.path.relpath(path, root).replace("\\", "/")
    for k in [k for k in to if k.lower().endswith("/eyebrows")]:
        del to[k]
    to["Follower/Attachment/Head/Forehead/Eyebrows"] = {**old, "value": s}
    return ""
