"""What an item of the library needs to work on another Genesis figure, and making the new item.

``look`` reads a file and says what it is and which figure it is for; ``make`` writes the new item with the part of
AssetLoom that knows that kind: upgrade_save.py (worn things), upgrade_pose.py, upgrade_shape.py, upgrade_skin.py.
As a program it works through a list, so that the window stays free: python -m assetloom.upgrade_item < jobs.json"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import traceback
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

import numpy as np

from . import classify, dazfile, design, meshview, tailor, upgrade, upgrade_eyes, upgrade_pose, upgrade_save, upgrade_shape, upgrade_skin
from .design import CantDo
from .tailor_save import _info

KINDS = {"wear": "Worn on the figure", "pose": "Pose", "expression": "Expression", "shape": "Shape", "character": "Character", "skin": "Skin or make-up"}
MORPHS = "Morphs/AssetLoom/Upgrades"
_SHELF = re.compile(r"[\\/]people[\\/](genesis(?: ?(?:9|8[._]1|8|3|2))?(?: (?:fe)?male)?|genesis 9 (?:toon|feminine|masculine))[\\/]", re.I)
_CLOTHES = re.compile(r"[\\/](clothing|wardrobe|hair|accessories|props|outfits?|shoes|footwear)[\\/]", re.I)
_FACE = re.compile(r"eye|jaw|brow|lip|cheek|nas|nose|mouth|tongue|squint|face|chin|ear$|teeth", re.I)
_STYLE = "This is a style for an item, not for the figure. It works on the upgraded item, too."
_FREE = "This is not made for one Genesis figure. It works with all of them as it is."


@dataclass
class Plan:
    item: str
    kind: str = ""                  # one of KINDS; "" when there is nothing to do
    source: str = ""                # the figure it was made for
    targets: list = field(default_factory=list)
    text: str = ""                  # why there is nothing to do


def figure_name(text: str) -> str:
    """"genesis 8 female", "Genesis 8.1 Female": the name in upgrade.FIGURES, or "" """
    t = re.sub(r"\s+", " ", (text or "").replace("8_1", "8.1")).strip().lower()
    return next((f for f in upgrade.FIGURES if f.lower() == t), "")


def shelf(item: str) -> str:
    """The figure of the folder in "People" the item is in"""
    m = _SHELF.search(item)
    if m and m[1].lower().startswith("genesis 9"):
        return "Genesis 9"          # one body for all: "Genesis 9 Female", "Genesis 9 Toon"
    return (figure_name(m[1]) or figure_name(m[1] + " Female")) if m else ""


_CHOSEN = re.compile(r"^name://@selection/([^/:]+):$")


def own_skin(doc: dict) -> dict:
    """Some skins come in one file with the eyes, the lashes and more that the figure wears. What is for the figure itself, as in a
    plain skin; the same file when it is none of these. "apart" in it: the names of the rest."""
    scene = doc.get("scene") or {}
    nodes = scene.get("nodes") or []
    if (doc.get("asset_info") or {}).get("type") != "preset_hierarchical_material" or not nodes:
        return doc
    names = {re.sub(r"\W", "", os.path.splitext(os.path.basename(rel))[0]).lower() for rel in tailor.FIGURES.values()}
    fig = next((n for n in nodes if (m := _CHOSEN.match(unquote(str(n.get("url") or "")))) and re.sub(r"\W", "", m[1]).lower() in names), None)
    if not fig:
        return doc
    ids = {str(g.get("id")) for g in fig.get("geometries") or []}
    mats = [m for m in scene.get("materials") or [] if design._id(m.get("geometry")) in ids]
    if not mats:
        return doc
    name = _CHOSEN.match(unquote(str(fig["url"])))[1]
    keys = [a for a in scene.get("animations") or [] if unquote(str(a.get("url") or "")).split("#")[0].replace("name://@selection/", "").rstrip(":") in (name, str(fig.get("id")))]
    worn = {design._id(m.get("geometry")) for m in scene["materials"]} - ids
    return {**{k: v for k, v in doc.items() if k != "scene"}, "asset_info": {**doc["asset_info"], "type": "preset_material"}, "apart": sorted(
        re.sub(r"^Genesis ?[\d_. ]+(?:fe)?male|^Genesis ?[\d_. ]+(?=[A-Z])", "", str(n.get("label") or n.get("name") or n.get("id")), flags=re.I).strip() for n in nodes if any(str(g.get("id")) in worn for g in n.get("geometries") or [])),
        "scene": {"materials": mats, **({"animations": keys} if keys else {})}}


def of_file(url: str) -> str:
    """The figure whose own file this is"""
    u = unquote(str(url or "")).split("#")[0].lower()
    return next((f for f, rel in tailor.FIGURES.items() if u.endswith("/" + rel.lower())), "")


_HAVE: dict = {}


def installed(roots) -> list[str]:
    """The figures that are in the library; and Genesis 9, which knows the shapes of all of them."""
    k = tuple(roots)
    if k not in _HAVE:
        _HAVE[k] = [f for f in upgrade.FIGURES if meshview.find("/data/DAZ 3D/" + tailor.FIGURES[f], roots)]
    return _HAVE[k]


def _kinds_of_bones(bones: set) -> set:
    """Which kinds of figure (columns of upgrade.ROWS) have these bones"""
    return {k for k in (1, 2, 3) if any(r[k] in bones and all(r[k] != r[j] for j in (1, 2, 3) if j != k) for r in upgrade.ROWS)}


def look(item: str, roots, doc: dict | None = None) -> Plan:
    p = Plan(item)
    if not item.lower().endswith(".duf"):
        p.text = "Only items of DAZ Studio can be upgraded."
        return p
    doc = doc or dazfile.load_json(item)
    if not isinstance(doc, dict):
        p.text = "This file can't be read."
        return p
    if _made_here(item, doc):
        p.text = "AssetLoom made this one for %s. Upgrade the maker's own item instead." % (_target_in(item) or "another figure")
        return p
    doc = own_skin(doc)
    scene, kind = doc.get("scene") or {}, str((doc.get("asset_info") or {}).get("type") or "")
    nodes = scene.get("nodes") or []
    figure = next((of_file(n.get("url")) for n in nodes if n.get("geometries") and of_file(n.get("url"))), "")
    if figure and kind != "scene":
        p.kind, p.source = "character", figure
    elif scene.get("materials") and scene.get("animations") and all("#materials/" in str(a.get("url")) for a in scene["animations"]) and not any(
            n.get("geometries") for n in nodes):        # a skin with the settings among the "animations"
        p.kind, p.source = _of_surfaces(doc, item, roots)
    elif kind == "preset_layered_image":
        p.text = _STYLE if _CLOTHES.search(item) else "This lays a picture over the maker's skin, and it fits only that skin's own layout. Upgrade the skin or make-up itself instead."
        return p
    elif scene.get("animations") and not any(n.get("geometries") for n in nodes) or kind.startswith(("preset_pose", "preset_hier", "preset_shape")):
        p.kind, p.source = _of_keys(doc, kind, item)
    elif scene.get("materials") and not any(n.get("geometries") for n in nodes):
        p.kind, p.source = _of_surfaces(doc, item, roots)
    elif kind != "scene" or shelf(item):
        worn = upgrade_save.pieces(doc, roots)
        if worn and not any((w.geo.get("vertices") or {}).get("values") for w in worn):
            p.text = "This is a second skin (a \"geometry shell\") that lies over the maker's figure and has no shape of its own, so it can't be changed for another one."
            return p
        if worn:
            p.kind = "wear"
            p.source = next((f for w in worn if (f := _made_for(w))), "") or shelf(item) or _said(item, worn) or _nearest(worn, roots)
            if not p.source and not any(w.worn or w.bone for w in worn):
                p.kind, p.text = "", _FREE          # lies at the figure, on no part of it
    if not p.kind:
        p.text = p.text or _why_not(item, doc, roots)
        return p
    if not p.source:
        p.kind, p.text = "", "The file does not say which Genesis figure it was made for, so AssetLoom can't tell how to change it."
        return p
    have = installed(roots)
    if upgrade.HUB not in have:
        p.kind, p.text = "", ("AssetLoom needs Genesis 9 in your library for this, because it comes with the shapes of all older figures. "
                              "It is in \"Genesis 9 Starter Essentials\", which is free with DAZ Studio.")
        return p
    if p.source not in have:
        p.kind, p.text = "", "%s is not in your library, so AssetLoom can't see how this sits on it." % p.source
        return p
    p.targets = [f for f in have if not _same(p.source, f)]
    return p


def _why_not(item, doc, roots) -> str:
    sc = doc.get("scene") or {}
    lost = [u for n in sc.get("nodes") or [] if n.get("geometries") and n.get("url") and "@selection" not in str(n["url"]) and not meshview.find(u := str(n["url"]), roots)]
    if lost and shelf(item):
        return "The file %s that holds its shape is not in your library, so there is nothing to change." % os.path.basename(unquote(lost[0]).split("#")[0])
    if any(n.get("geometries") and "@selection" not in str(n.get("url")) for n in sc.get("nodes") or []):
        return _FREE
    if sc.get("materials") and (doc.get("asset_info") or {}).get("type") == "preset_hierarchical_material":
        return "This is a style for things that the figure wears, such as clothes, hair or eyes. It is not for its skin."
    if sc.get("materials") and _CLOTHES.search(item):
        return _STYLE
    return "There is nothing in this file that belongs to one Genesis figure only." if shelf(item) else _FREE


def _same(a: str, b: str) -> bool:
    """Genesis 8 and 8.1 of one sex: DAZ Studio takes one for the other."""
    return a.replace("8.1", "8") == b.replace("8.1", "8")


def _made_here(item, doc) -> bool:
    return os.path.basename(os.path.dirname(item)) == upgrade_save.FOLDER and bool(recipe_of(item))


def _target_in(item) -> str:
    return (recipe_of(item) or {}).get("to", "")


def recipe_of(path: str) -> dict | None:
    """How AssetLoom made this item"""
    root = classify.daz_library_root(path)
    if not root:
        return None
    base = os.path.join(root, *upgrade_save.DATA.split("/"), design.safe_name(os.path.splitext(os.path.basename(path))[0]))
    rel = os.path.relpath(path, root).replace("\\", "/").lower()
    found = None
    for n in range(1, 30):
        f = os.path.join(base if n == 1 else "%s %d" % (base, n), upgrade_save.RECIPE)
        if not os.path.isfile(f):
            if not os.path.isdir(os.path.dirname(f)):
                break
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                r = json.load(fh)
        except (OSError, ValueError):
            continue
        if str(r.get("new", "")).lower() == rel:
            found = r
    return found


def _made_for(piece) -> str:
    for n in piece.dsf.get("node_library") or []:
        base = str((n.get("presentation") or {}).get("preferred_base") or "").strip("/")
        if base:
            f = figure_name(base.replace("Female 8_1", "8.1 Female").replace("Male 8_1", "8.1 Male").replace("8/8.1", "8.1").replace("/Base", "").replace("/", " "))
            if f:
                return f
    return ""


_SAID = re.compile(r"(?<![a-z0-9])(?:genesis ?|g)([2389])((?:[._ ]?1)?)[ _]?(female|male|f|m)?(?![a-z0-9])", re.I)


def _has(figure: str, piece) -> bool:
    """Does the figure have the bone this thing hangs on? Genesis 9 writes l_hand, the older ones lHand."""
    return "_" not in piece.bone if figure != "Genesis 9" else not re.match(r"[lr][A-Z]", piece.bone)


def _said(item: str, worn) -> str:
    """The figure in the name of the file ("Bow G8F"), or else of the closest folder that names one. Two of them there say nothing."""
    for part in reversed(re.split(r"[\\/]", os.path.splitext(item)[0])):
        found = set()
        for number, point, sex in _SAID.findall(part):
            if number == "9":
                found.add("Genesis 9")
            elif sex:
                found.add("Genesis %s%s %s" % (number, ".1" if point and number == "8" else "", "Female" if sex[0] in "fF" else "Male"))
        if found:
            f = found.pop()
            return f if not found and f in upgrade.FIGURES and all(_has(f, w) for w in worn) else ""
    return ""


def _nearest(worn, roots) -> str:
    """A thing that is not fitted lies where the hand (or other bone) of its own figure is."""
    best = None
    held = [w for w in worn if not w.worn and w.bone]
    for f in installed(roots) if held else ():
        try:
            bones = tailor._bones(dazfile.load_json(meshview.find("/data/DAZ 3D/" + tailor.FIGURES[f], roots)))
        except (AttributeError, TypeError, OSError, ValueError):
            continue
        if any(w.bone not in bones for w in held):
            continue
        far = 0.0
        for w in held:
            v = np.array((w.geo.get("vertices") or {}).get("values") or [[0, 0, 0]], float)
            far = max(far, float(np.linalg.norm(upgrade_save.standing(w, v) - bones[w.bone][0], axis=1).min()))
        if best is None or far < best[0] - .5:          # Genesis 8 and 8.1 have the same hands: the first one is as good
            best = far, f
    return best[1] if best and best[0] < 15 else ""


def _of_keys(doc, kind, item) -> tuple[str, str]:
    bones, dials = set(), 0
    for a in (doc.get("scene") or {}).get("animations") or []:
        s = upgrade_pose.split(a.get("url"))
        if not s or "#materials/" in str(a.get("url")):
            continue
        if s[1]:
            dials += any(k[1] for k in a.get("keys") or [] if isinstance(k, list) and len(k) > 1 and isinstance(k[1], (int, float)))
        elif s[0]:
            bones.add(s[0])
    where = shelf(item)
    body = {b for b in bones if not _FACE.search(b)}
    if body & {b for r in upgrade.ROWS for b in r[1:]}:
        ks = _kinds_of_bones(body)
        if where and (not ks or upgrade._KIND[upgrade.generation(where)] in ks):
            return "pose", where
        k = min(ks) if ks else 0        # a pose that lies on the shelf of another figure
        return "pose", {1: "Genesis 9", 2: "Genesis 8 Female", 3: "Genesis 2 Female"}.get(k, where)
    if not dials and not bones:
        return "", ""
    return ("shape" if kind == "preset_shape" else "expression"), where


def _of_surfaces(doc, item, roots) -> tuple[str, str]:
    where = shelf(item)
    if not where or _CLOTHES.search(item):
        return "", ""
    mats = [m for m in doc["scene"]["materials"] if m.get("groups")]
    f = next((x for m in mats if (x := next((g for g, rel in tailor.FIGURES.items() if ("/" + rel.lower()).rsplit("/", 1)[0] + "/" in unquote(
        str(m.get("uv_set") or "")).lower()), ""))), "")
    if where not in installed(roots):
        return "skin", where
    names = set((upgrade.body(where, roots).geo.get("polygon_material_groups") or {}).get("values") or [])
    groups = {g for m in mats for g in m["groups"]}
    if len(groups & names) < .6 * len(groups):
        return "", ""
    # the layout of another figure of the same kind (Genesis 3 skins are used on Genesis 8) is fine
    return "skin", f if f and not upgrade_skin.same_layout(f, where) and f in installed(roots) else where


# ------------------------------------------------------------------ making it
def make(item: str, target: str, roots, progress=lambda text: None) -> tuple[str, list]:
    """(the new item's file, what to know about it)"""
    doc = dazfile.load_json(item)
    p = look(item, roots, doc)
    if p.kind in ("skin", "character"):
        doc = upgrade_skin.settled(own_skin(doc))
    if not p.kind:
        raise CantDo(p.text)
    if _same(p.source, target):
        raise CantDo("This was made for %s, so it works on %s as it is." % (p.source, target))
    root, path = upgrade_save.place(item, target)
    r = recipe_of(path) if os.path.exists(path) else None
    if os.path.exists(path) and (r is None or r.get("version", 0) >= upgrade_save.VERSION):
        return path, list((r or {}).get("notes") or [])
    with upgrade_save.Again(path):
        return _make(p, doc, target, root, path, roots, progress)


def _make(p, doc, target, root, path, roots, progress) -> tuple[str, list]:
    item = p.item
    if p.kind == "wear":
        upgrade_save.wear(item, p.source, target, roots, progress)
        return path, list((recipe_of(path) or {}).get("notes") or [])
    progress("Reading %s and %s" % (p.source, target))
    go = upgrade.way(p.source, target, roots)
    name = os.path.splitext(os.path.basename(path))[0]
    with upgrade_save.Writer() as w:
        new, notes = {"pose": _pose, "expression": _dial, "shape": _dial, "character": _character, "skin": _skin}[p.kind](
            p, doc, go, w, root, name, progress)
        kind = str((new.get("asset_info") or {}).get("type") or "preset")
        new["asset_info"] = _info(kind, upgrade_save._url(root, path))
        progress("Writing the new item")
        w.json(path, new)
        upgrade_save.pictures(w, item, path, target)
        w.bytes(os.path.join(upgrade_save.data_folder(root, name), upgrade_save.RECIPE), json.dumps({
            "version": upgrade_save.VERSION, "item": os.path.relpath(item, root).replace("\\", "/"), "from": p.source, "to": target,
            "kind": p.kind, "new": os.path.relpath(path, root).replace("\\", "/"), "notes": notes}, indent=1).encode("utf-8"))
    return path, notes


def _preset(kind: str, scene: dict, **more) -> dict:
    return {"file_version": "0.6.0.0", "asset_info": {"type": kind}, **{k: v for k, v in more.items() if v}, "scene": scene}


def _new_dial(go, w, look_, kind, root, name, label) -> tuple[str, str, upgrade_shape.Shaped]:
    """Writes the shape as a dial of the other figure: (its id, its address)"""
    sh = upgrade_shape.Shaped(go, look_, kind)
    b = go.b
    # in the library of the item, which need not be the one of the figure: DAZ Studio looks in all of them
    folder = os.path.join(root, *os.path.dirname(b.url).strip("/").split("/"), *MORPHS.split("/"))
    stem, n = design.safe_name(name), 1
    p = os.path.join(folder, stem + ".dsf")
    while os.path.exists(p):
        n += 1
        p = os.path.join(folder, "%s %d.dsf" % (stem, n))
    url = quote("%s/%s/%s" % (os.path.dirname(b.url), MORPHS, os.path.basename(p)))
    upgrade_shape._LISTS.clear()
    i = "AssetLoom " + os.path.splitext(os.path.basename(p))[0]
    region, group = {"expression": ("Head", "/Pose Controls/Head/Expressions/AssetLoom"), "character": ("Actor", "/People/AssetLoom")}.get(
        kind, ("Actor", "/Shapes/AssetLoom"))
    w.json(p, upgrade_shape.dial(b, i, label, sh.moves, sh.centres, sh.turns, url, region, group))
    if sh.eyes:                             # DAZ Studio turns the dial of the same name on what the figure wears
        e, d = sh.eyes
        q = os.path.join(root, *os.path.dirname(e.url).strip("/").split("/"), *MORPHS.split("/"), os.path.basename(p))
        if not os.path.exists(q):
            u = quote("%s/%s/%s" % (os.path.dirname(e.url), MORPHS, os.path.basename(q)))
            w.json(q, upgrade_shape.dial(e, i, label, d, {}, {}, u, region, group))
    return i, url, sh


def _key(dial: str, v) -> dict:
    return {"url": "name://@selection#%s:?value/value" % quote(dial), "keys": [[0, v]]}


def _known(i, url, label) -> dict:
    """A figure that is already in the scene does not know a dial that was written since. It learns it from the file that
    turns it, when that names the dial's file among its modifiers."""
    return {"id": i, "url": "%s#%s" % (url, quote(i)), "parent": "name://@selection:", "channel": {
        "id": "value", "type": "float", "name": "Value", "label": label, "value": 0, "current_value": 1}}


def _about(look_, a) -> list:
    out = []
    if look_.missing:
        out.append("%d dials of the maker were not found in your library: %s" % (len(look_.missing), ", ".join(
            os.path.splitext(os.path.basename(m))[0] for m in look_.missing[:3])))
    if look_.fine:
        out.append("The finest HD details of the shape (pores, small wrinkles) can only be read by %s and stay behind." % a.name)
    return out


def _pose(p, doc, go, w, root, name, progress):
    _frames, dials, _other = upgrade_pose.read(doc, go.a)
    more, extra, known, notes = {}, [], [], []
    if dials:
        progress("Following the dials of the pose")
        lk = upgrade_shape.Look(go.a, {("", d): v for d, v in dials.items()}, go.a.roots)
        face = {i for i in go.a.nodes if _FACE.search(str(go.a.nodes[i].get("name") or i))}
        more = {b: v for (b, what), v in lk.bones.items() if what == "rotation" and b and b not in face}
        lk.bones = {k: v for k, v in lk.bones.items() if k[0] in face}
        try:
            i, url, _s = _new_dial(go, w, lk, "expression", root, name + " Face", name + " Face")
            extra.append(_key(i, 1))
            known.append(_known(i, url, name + " Face"))
        except CantDo:                  # dials that only turn bones
            pass
        notes += _about(lk, go.a)
    progress("Turning the pose")
    keys = upgrade_pose.convert(doc, go, more)
    if any(n.get("geometries") for n in (doc.get("scene") or {}).get("nodes") or []):
        notes.append("The pose comes without the things the maker put into the scene with it.")
    return _preset("preset_pose", {"animations": keys + extra, **({"modifiers": known} if known else {})}), notes


def _dial(p, doc, go, w, root, name, progress):
    progress("Following the dials")
    lk = upgrade_shape.Look(go.a, upgrade_shape.scene_dials(doc), go.a.roots)
    label = re.sub(r" for Genesis.*$", "", name)
    # the other upgraded expressions go back, or two of them would add up
    off = []
    if p.kind == "expression":
        for r in go.a.roots:
            d = os.path.join(r, *os.path.dirname(go.b.url).strip("/").split("/"), *MORPHS.split("/"))
            for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                t = dazfile.read_text(os.path.join(d, n))[0][:200000] if n.endswith(".dsf") else ""
                if "/Pose Controls/Head/Expressions/AssetLoom" in t:
                    off.append(_key("AssetLoom " + n[:-4], 0))
    i, url, _s = _new_dial(go, w, lk, p.kind, root, name, label)
    return _preset("preset_shape", {"modifiers": [_known(i, url, label)], "animations": off + [_key(i, 1)]}), _about(lk, go.a)


def _skin(p, doc, go, w, root, name, progress):
    mats, libs, notes = upgrade_skin.convert(doc, go, w, root, name, "name://@selection:", progress)
    if doc.get("apart"):
        notes = [*notes, "Only the skin was taken over. The file also has colors for other parts (%s), which %s has in another way." % (", ".join(doc["apart"][:4]), go.b.name)]
    return _preset("preset_material", {"materials": mats}, **libs), notes


BASES = {"Genesis 9": "Genesis 9", "Genesis 8.1 Female": "Genesis 8.1 Basic Female", "Genesis 8.1 Male": "Genesis 8.1 Basic Male",
         "Genesis 8 Female": "Genesis 8 Basic Female", "Genesis 8 Male": "Genesis 8 Basic Male", "Genesis 3 Female": "Genesis 3 Female",
         "Genesis 3 Male": "Genesis 3 Male", "Genesis 2 Female": "Genesis 2 Base Female", "Genesis 2 Male": "Genesis 2 Base Male", "Genesis": "Genesis"}


def base_scene(target: str, roots) -> tuple[dict, str]:
    """The plain figure as DAZ Studio loads it: (the file, the id of the figure in it)"""
    found = []
    for r in roots:
        d = os.path.join(r, "People", target)
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if n.lower().endswith(".duf"):
                found.append((n[:-4].lower() != BASES[target].lower(), "basic" not in n.lower() and "base" not in n.lower(), len(n), os.path.join(d, n)))
    for *_x, p in sorted(found)[:12]:
        doc = dazfile.load_json(p) or {}
        sc = doc.get("scene") or {}
        fig = next((n for n in sc.get("nodes") or [] if of_file(n.get("url")) == target and n.get("geometries")), None)
        if fig and (doc.get("asset_info") or {}).get("type") == "character":
            return doc, str(fig["id"])
    raise CantDo("The file that loads the plain %s was not found in People/%s of your library." % (target, target))


def _character(p, doc, go, w, root, name, progress):
    new, fig = base_scene(go.b.name, go.a.roots)
    new = copy.deepcopy(new)
    sc, notes = new["scene"], []
    label = re.sub(r" for Genesis.*$", "", name)
    dials, node = upgrade_shape.scene_dials(doc), next(n for n in sc["nodes"] if str(n["id"]) == fig)
    progress("Following the dials of the character")
    lk = upgrade_shape.Look(go.a, dials, go.a.roots)
    shape = None
    if np.linalg.norm(lk.moves, axis=1).max() > 1e-3 or lk.bones:
        progress("Bringing the shape over")
        i, url, sh = _new_dial(go, w, lk, "character", root, name, label)
        sc.setdefault("modifiers", []).append({"id": i, "url": "%s#%s" % (url, quote(i)), "parent": "#" + quote(fig), "channel": {
            "id": "value", "type": "float", "name": "Value", "label": label, "value": 0, "current_value": 1, "min": 0, "max": 1, "clamped": True}})
        shape = i, label, sh.moves
    notes += _about(lk, go.a)
    geo = "#" + quote(str(node["geometries"][0]["id"]))
    try:
        mats, libs, more = upgrade_skin.convert(doc, go, w, root, name, geo, progress)
    except CantDo as e:
        if not shape:
            raise
        mats, libs, more = [], {}, [str(e)]
    notes += more
    # both files can have a material called "Torso": the maker's get names of their own
    for k, items in libs.items():
        ids = {str(x["id"]): "AL " + str(x["id"]) for x in items}
        for x in items:
            x["id"] = ids[str(x["id"])]
        for m in mats:
            u = unquote(str(m.get("url") or ""))
            if k == "material_library" and u.startswith("#") and u[1:] in ids:
                m["url"] = "#" + quote(ids[u[1:]])
        if k == "image_library":
            for x in [*mats, *libs.get("material_library", [])]:
                for _n, ch in upgrade_skin.channels(x):
                    r = unquote(str(ch.get("image") or ""))
                    if r[1:] in ids:
                        ch["image"] = "#" + quote(ids[r[1:]])
        new.setdefault(k, []).extend(items)
    done = {g for m in mats for g in m["groups"]}
    keep = []
    for m in sc.get("materials") or []:
        if str(m.get("geometry")) == geo or unquote(str(m.get("geometry"))) == unquote(geo):
            m["groups"] = [g for g in m.get("groups") or [] if g not in done]
            if not m["groups"]:
                continue
        keep.append(m)
    taken = {str(m.get("id")) for m in keep}
    for m in mats:
        i, n = str(m.get("id")), 1
        while i in taken:
            n += 1
            i = "%s-AL%d" % (m.get("id"), n)
        m["id"] = i
        taken.add(i)
    sc["materials"] = keep + mats
    if not upgrade_skin.same_layout(go.a.name, go.b.name):
        progress("Bringing the eyes over")
        try:
            seen = upgrade_eyes.colors(doc, new, go, w, root, name)
        except CantDo:
            seen = False
        said = "Eyes, teeth and lashes keep the look they have on %s." % go.b.name
        if seen:
            notes = [n for n in notes if n != said]
            notes.append("Teeth and lashes keep the look they have on %s." % go.b.name)
        elif said not in notes:
            notes.append(said)
    progress("Bringing the eyebrows over")
    t = upgrade_eyes.brows(doc, new, go, make, w, shape)
    if t:
        notes.append(t)
    node["label"] = label
    if len([n for n in (doc.get("scene") or {}).get("nodes") or [] if n.get("geometries")]) > 1:
        notes.append("Hair and clothes that load with the character are left out. Upgrade them on their own.")
    new["asset_info"] = {"type": "character"}
    return new, notes


# ------------------------------------------------------------------ as a program
class _Stopped(CantDo):
    pass


def main() -> int:
    """Reads a line of JSON for each thing to do, writes lines of JSON about it:
    {"do": "look", "n": 1, "item": ..., "roots": [...], "picture": file} what an item is, and a picture of it on its figure
    {"do": "make", "n": 1, "item": ..., "to": figure, "roots": [...], "picture": file} the new item, and a picture of it
    {"do": "stop"} leaves out all that was asked for before it"""
    import queue
    import threading
    todo: queue.Queue = queue.Queue()
    count = {"asked": 0, "stop": 0}

    def say(**x):
        print(json.dumps(x), flush=True)

    def hear():
        for line in sys.stdin:
            if not line.strip():
                continue
            j = json.loads(line)
            if j["do"] == "stop":
                count["stop"] = count["asked"]
                continue
            count["asked"] += 1
            todo.put((count["asked"], j))
        count["stop"] = count["asked"]          # the window is gone
        todo.put(None)
    threading.Thread(target=hear, daemon=True).start()
    while (got := todo.get()) is not None:
        turn, j = got
        n, item, roots = j["n"], j["item"], j["roots"]

        def tell(text, turn=turn, n=n):
            if turn <= count["stop"]:
                raise _Stopped("Stopped.")
            say(n=n, text=text)
        try:
            tell("Reading")
            if j["do"] == "look":
                p = look(item, roots)
                say(n=n, plan={k: getattr(p, k) for k in ("kind", "source", "targets", "text")})
                if j.get("picture") and p.kind:
                    tell("Drawing it")
                    say(n=n, before=_draw(item, p.source, p.kind, roots, j["picture"]))
            else:
                path, notes = make(item, j["to"], roots, tell)
                kind = look(item, roots).kind
                say(n=n, done=path, notes=notes)
                if j.get("picture"):
                    say(n=n, after=_draw(path, j["to"], kind, roots, j["picture"]))
        except _Stopped as e:
            say(n=n, stopped=str(e))
        except CantDo as e:
            say(n=n, failed=str(e))
        except MemoryError:
            say(n=n, failed="There was not enough free memory for this item.")
        except Exception as e:           # one odd file must not stop the others
            traceback.print_exc()
            say(n=n, failed="Something in this item is not as expected (%s: %s)." % (type(e).__name__, e))
    return 0


def _draw(item, figure, kind, roots, path) -> str:
    from . import upgrade_view
    return upgrade_view.save(item, figure, kind, roots, path)


if __name__ == "__main__":
    raise SystemExit(main())
