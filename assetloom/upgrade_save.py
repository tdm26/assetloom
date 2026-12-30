"""Writes an item that was made to fit another Genesis figure (upgrade.py) as a new item of the library.

It goes in the folder "Upgraded" beside the maker's item and uses the maker's textures. Nothing that is there is touched."""
from __future__ import annotations

import copy
import gzip
import json
import os
import pickle
import re
from urllib.parse import quote, unquote

import numpy as np

from . import classify, dazfile, design, meshview, tailor_save, upgrade
from .design import CantDo, safe_name
from .tailor_save import _info, _plain, _rename, _url

FOLDER = "Upgraded"
DATA = "data/AssetLoom/Upgrades"
RECIPE = "upgrade.json"
VERSION = 3                     # goes up when older ones should be made again
# DAZ Studio makes these itself from the shapes of the figure it is put on; the maker's are for another body
OTHERS = re.compile(r"^(p?[JM]CM|e?JCM|FBM|PBM|FHM|PHM|FID_|CTRL|SCL|body_|head_|facs_|base_|BaseJoint|.*_(cbs|bs|ctrl)_|.*_(cbs|bs)$)", re.I)
A_DIAL = re.compile(r"expand|loos|tight|adj|open|close|length|long|short|fix|wind|hide|smooth|style|flare|drap", re.I)
_FOR = re.compile(r"[\s_\-(]*(?:\bfor[\s_]+)?(?:\bgenesis[\s_]*(?:9|8[._]1|8|3|2)?(?:[\s_]*(?:fe)?males?)?(?:\(s\))?|(?<![a-z0-9])(?:g(?:9|8[._]?1|8|3|2)[fm]?|g[fm][2389]))\)?(?![a-z0-9])", re.I)


def new_name(stem: str, target: str) -> str:
    """"Summer Dress G8F" for Genesis 9: "Summer Dress for Genesis 9"."""
    return "%s for %s" % (safe_name(_FOR.sub(" ", stem).strip(" _-") or stem), target)


def place(item: str, target: str) -> tuple[str, str]:
    """(the library, the new item's file)"""
    root = classify.daz_library_root(item)
    if not root:
        raise CantDo("This item is not in a DAZ library folder, so DAZ Studio could not find the new one.")
    d, name = os.path.split(item)
    # on the shelf of the other figure, in folders with the names of the maker's
    rel = os.path.relpath(d, root).split(os.sep)
    if len(rel) > 1 and rel[0].lower() == "people" and rel[1].lower().startswith("genesis"):
        have = os.path.join(root, rel[0])
        rel[1] = next((n for n in os.listdir(have) if n.lower() == target.lower()), target)
        d = os.path.join(root, *rel)
    if os.path.basename(d) != FOLDER:
        d = os.path.join(d, FOLDER)
    return root, os.path.join(d, new_name(os.path.splitext(name)[0], target) + ".duf")


class Writer:
    """New files only, and none of them stays when something goes wrong."""

    def __init__(self):
        self.new, self.dirs = [], []

    def bytes(self, p, data) -> None:
        todo, d = [], os.path.dirname(p)
        while not os.path.isdir(d):
            todo.append(d)
            d = os.path.dirname(d)
        for d in reversed(todo):
            os.mkdir(d)
            self.dirs.append(d)
        with open(p, "xb") as fh:
            self.new.append(p)
            fh.write(data)

    def json(self, p, doc) -> None:
        self.bytes(p, gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 5))

    def __enter__(self):
        return self

    def __exit__(self, kind, e, _tb):
        if kind is None:
            return False
        for p in reversed(self.new):
            if os.path.isfile(p):
                os.remove(p)
        for d in reversed(self.dirs):
            try:
                os.rmdir(d)
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise CantDo("Windows does not let AssetLoom write in\n%s" % os.path.dirname(e.filename or "")) from e
        if isinstance(e, OSError):
            raise CantDo("Could not write the new item: %s" % (e.strerror or e)) from e
        return False


class Again:
    """An item that an older AssetLoom made gets out of the way of the new one, and comes back when that one can't be made."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        if os.path.exists(self.path):
            os.replace(self.path, self.path + ".old")

    def __exit__(self, kind, _e, _tb):
        old = self.path + ".old"
        if os.path.exists(old):
            if os.path.exists(self.path):
                os.remove(old)
            else:
                os.replace(old, self.path)
        return False


def data_folder(root: str, name: str) -> str:
    base, n = os.path.join(root, *DATA.split("/"), safe_name(name)), 1
    out = base
    while os.path.exists(out):
        n += 1
        out = "%s %d" % (base, n)
    return out


def pictures(w: Writer, item: str, path: str, target: str) -> None:
    """The maker's pictures, with the figure's number on them."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    stem = item[:-4]
    for old, new in ((next((p for p in (item + ".png", stem + ".png") if os.path.isfile(p)), ""), path + ".png"),
                     (stem + ".tip.png", path[:-4] + ".tip.png")):
        if not old or not os.path.isfile(old) or os.path.exists(new):
            continue
        try:
            with Image.open(old) as im:
                im = im.convert("RGBA")
            s = min(im.size)
            d = ImageDraw.Draw(im)
            text, f = "G" + (upgrade.generation(target) or "1"), max(9, s // 6)
            try:
                from PIL import ImageFont
                font = ImageFont.load_default(f)
            except (TypeError, OSError):
                font = None
            b = d.textbbox((0, 0), text, font=font)
            p = max(2, s // 40)
            x, y = im.width - (b[2] - b[0]) - 3 * p, im.height - (b[3] - b[1]) - 3 * p
            d.rectangle((x - 2 * p, y - 2 * p, im.width, im.height), fill=(38, 110, 190, 255))
            d.text((x - b[0], y - b[1]), text, fill="white", font=font)
            buf = BytesIO()
            im.save(buf, "PNG")
            w.bytes(new, buf.getvalue())
        except (OSError, ValueError):
            w.bytes(new, open(old, "rb").read())


# ------------------------------------------------------------------ what an item is made of
class Piece:
    """One thing an item loads: ``node`` is its entry in the item's file."""

    def __init__(self, node, dsf, path, geo, worn, bone):
        self.node, self.dsf, self.path, self.geo = node, dsf, path, geo
        self.worn = worn                # fitted to the figure; else it is a thing that hangs on a bone
        self.bone = bone
        self.url = unquote(str(node.get("url") or "")).split("#")[0]
        self.label = str(node.get("label") or node.get("name") or node.get("id"))
        self.graft = bool((geo.get("graft") or {}).get("vertex_pairs"))


_SEL = re.compile(r"^name://@selection(?:/([^:?#]*))?:?", re.I)


_INSIDE = "inside, for AssetLoom"      # not written to a file


def _take_out(doc: dict) -> dict:
    """Some items hold their mesh, bones and weights themselves, in place of a file in "data". {address: what such a file would hold};
    the item is changed to point there."""
    if _INSIDE in doc:
        return doc[_INSIDE]
    out = doc[_INSIDE] = {}
    libs = {k: {str(x.get("id")): x for x in doc.get(k) or []} for k in ("geometry_library", "node_library", "modifier_library")}
    nodes = (doc.get("scene") or {}).get("nodes") or []
    for n in nodes:
        gs = n.get("geometries") or []
        me, geo = unquote(str(n.get("url") or "")), unquote(str(gs[0].get("url") or "")) if gs else ""
        if not me.startswith("#") or me[1:] not in libs["node_library"] or geo[1:] not in libs["geometry_library"]:
            continue
        url = "/data/AssetLoom/Inside/%s.dsf" % safe_name(me[1:])
        below, more = [], [str(n["id"])]
        while more:
            up = more.pop()
            for x in nodes:
                if not x.get("geometries") and str(x.get("parent") or "").startswith("#") and design._id(x["parent"]) == up:
                    below.append(x)
                    more.append(str(x["id"]))
        bones = []
        for x in below:
            i = unquote(str(x.get("url") or "")).partition("#")[2]
            lib = libs["node_library"].get(i)
            if lib is None:                 # this bone is as the maker's file has it: the item says where it is
                pre = x.get("preview") or {}
                lib = {"id": i, "name": x.get("name") or i, "label": x.get("label") or i, "type": "bone", "rotation_order": pre.get("rotation_order", "XYZ")}
                for what in ("center_point", "end_point"):
                    v = x.get(what) or [{"id": k, "value": q} for k, q in zip("xyz", pre.get(what) or (0, 0, 0))]
                    lib[what] = [{"type": "float", "name": k, **c} for k, c in zip("xyz", v)]
                lib["parent"] = "#" + quote(next((unquote(str(y.get("url"))).partition("#")[2] for y in [n, *nodes] if str(y["id"]) == design._id(x["parent"])), ""))
            bones.append(lib)
            x["url"] = url + "#" + quote(i)
        mods = [m for m in libs["modifier_library"].values() if design._id(m.get("parent")) in (me[1:], geo[1:]) or
                (m.get("skin") or {}) and design._id(m["skin"].get("geometry")) == geo[1:]]
        out[url] = {"file_version": doc.get("file_version", "0.6.0.0"), "geometry_library": [libs["geometry_library"][geo[1:]]],
                    "node_library": [libs["node_library"][me[1:]], *bones], "modifier_library": mods}
        n["url"], gs[0]["url"] = url + "#" + quote(me[1:]), url + "#" + quote(geo[1:])
        ids = {str(m["id"]) for m in mods}
        for m in (doc.get("scene") or {}).get("modifiers") or []:
            u = unquote(str(m.get("url") or ""))
            if u.startswith("#") and u[1:] in ids:
                m["url"] = url + "#" + quote(u[1:])
        gone = {"geometry_library": {geo[1:]}, "node_library": {str(b["id"]) for b in bones} | {me[1:]}, "modifier_library": ids}
        for k, v in gone.items():
            if doc.get(k):
                doc[k] = [x for x in doc[k] if str(x.get("id")) not in v]
                if not doc[k]:
                    del doc[k]
    return out


def pieces(doc: dict, roots) -> list[Piece]:
    inside = _take_out(doc)
    nodes = (doc.get("scene") or {}).get("nodes") or []
    by = {str(n.get("id")): n for n in nodes}
    out, files, fitted = [], {}, set()

    def hangs_on(n):
        """(the bone of the figure it hangs on, is it on the figure at all)"""
        for _ in range(60):
            m = _SEL.match(str(n.get("parent") or n.get("conform_target") or ""))
            if m:
                return unquote(m[1] or "").rstrip("/").split("/")[-1], True
            up = by.get(design._id(n.get("parent")))
            if up is None:
                return "", bool(n.get("conform_target"))
            n = up
        return "", False
    for n in nodes:
        gs = n.get("geometries") or []
        if not gs or not n.get("url"):
            continue
        u = unquote(str(n["url"])).split("#")[0]
        p = u if u in inside else meshview.find(str(n["url"]), roots)
        if p and p not in files:
            files[p] = inside.get(p) or dazfile.load_json(p)
        dsf = files.get(p)
        geo = meshview._pick((dsf or {}).get("geometry_library"), str(gs[0].get("url") or "").partition("#")[2])
        if not geo:
            continue
        aim = design._id(n.get("conform_target")) if n.get("conform_target") else ""
        worn = bool(n.get("conform_target")) and (bool(_SEL.match(str(n["conform_target"]))) or aim in fitted or aim not in by)
        bone, on = hangs_on(n)
        if worn:
            fitted.add(str(n["id"]))
        if worn or on:
            out.append(Piece(n, dsf, p, geo, worn, bone))
    return out


# ------------------------------------------------------------------ the files of a fitted piece
def _xyz(node: dict, what: str, values) -> None:
    have = {str(c.get("id")): c for c in node.get(what) or [] if isinstance(c, dict)}
    out = []
    for k, v in zip("xyz", values):
        c = have.get(k) or {"id": k, "type": "float", "name": k, "value": 0}
        c.pop("current_value", None)
        c["value"] = round(float(v), 6)
        out.append(c)
    node[what] = out


def _settings(extra, target: upgrade.Body):
    want = next((x for x in target.skin_doc.get("extra") or [] if isinstance(x, dict) and x.get("type") == "skin_settings"), {})
    out = []
    for x in extra or []:
        if isinstance(x, dict) and x.get("type") == "skin_settings":
            x = {k: v for k, v in x.items() if not k.startswith("blend_")}
            x.update({k: v for k, v in want.items() if k in ("binding_mode", "general_map_mode", "scale_mode")})
        out.append(x)
    return out or [{"type": "skin_settings", "auto_normalize_general": True, "auto_normalize_local": True, "auto_normalize_scale": True,
                    **{k: v for k, v in want.items() if k in ("binding_mode", "general_map_mode", "scale_mode")}}]


def _turned(vals, turns) -> list:
    a = np.asarray(vals, float)
    if a.ndim != 2 or a.shape[1] != 4:
        return vals
    i = a[:, 0].astype(int)
    ok = (i >= 0) & (i < len(turns))
    d = np.einsum("nij,nj->ni", turns[i[ok]], a[ok, 1:])
    return [[int(j), *(round(float(x), 7) for x in v)] for j, v in zip(i[ok], d)]


def _morphs(mods, turns) -> None:
    for m in mods or []:
        mo = m.get("morph")
        if isinstance(mo, dict):
            v = (mo.get("deltas") or {}).get("values")
            if v:
                mo["deltas"]["values"] = _turned(v, turns)
                mo["deltas"]["count"] = len(mo["deltas"]["values"])
            mo.pop("hd_url", None)


def _links(m: dict, gone) -> None:
    """Leaves out what a dial says to files and bones that the new item does not have."""
    if m.get("formulas"):
        m["formulas"] = [f for f in m["formulas"] if not any(gone(u) for u in _urls(f))]
        if not m["formulas"]:
            del m["formulas"]


def _urls(f: dict):
    yield str(f.get("output") or "")
    for o in f.get("operations") or []:
        if o.get("url"):
            yield str(o["url"])


def bones_of(got: upgrade.Fitted, b: upgrade.Body, w: upgrade.Worn, root: str) -> list[dict]:
    """The bones the new piece needs, those above first."""
    want, seen = [], set()

    def add(j):
        if j in seen or (j not in b.nodes and j not in got.own):
            return
        seen.add(j)
        add(got.own[j][0] if j in got.own else b.up.get(j, ""))
        want.append(j)
    for j in got.joints:
        add(j)
    # the bones the maker's piece has, too: a handle of a skirt can move other bones and no points itself
    for j in got.own:
        add(j)
    out = []
    for j in want:
        if j in got.own and j not in b.nodes:
            up, m = got.own[j]
            n = copy.deepcopy(w.nodes[j])
            for what in ("center_point", "end_point"):
                p = upgrade.vec(n, what)
                _xyz(n, what, (m @ [*p, 1])[:3])
            o = upgrade.turn(upgrade.vec(n, "orientation"))
            _xyz(n, "orientation", upgrade.angles(m[:3, :3] @ o))
        else:
            n = copy.deepcopy(b.nodes[j])
            up = b.up.get(j, "")
            n["extra"] = [{"type": "studio_node_channels", "version": 4}]
        n.pop("formulas", None)
        n["parent"] = "#" + quote(up if up in seen else root)
        out.append(n)
    return out


def _copy(v):
    """Hair files hold millions of numbers: this is many times faster than copy.deepcopy."""
    return pickle.loads(pickle.dumps(v, pickle.HIGHEST_PROTOCOL))


def fitted_file(p: Piece, got: upgrade.Fitted, w: upgrade.Worn, b: upgrade.Body, urls: dict, dsf_url: str) -> dict:
    """The new mesh, its bones and weights. ``urls``: {plain path of a file: its new address}"""
    # DAZ Studio reads a file from top to bottom: the mesh must stay before the bones and weights, and its points before
    # what counts on them (it dropped a towel whose "rigidity" came first), so the maker's order is kept
    doc = _copy({k: None if k == "geometry_library" else v for k, v in p.dsf.items()})
    points = {"count": len(got.pos), "values": got.pos.round(5).tolist()}
    geo = {k: points if k == "vertices" else _copy(v) for k, v in p.geo.items() if k != "graft"}
    fig = next((n for n in doc.get("node_library") or [] if n.get("type") != "bone"), None)
    root = str(fig["id"])
    pres = fig.setdefault("presentation", {"type": "Follower/Wardrobe", "label": "", "description": "", "icon_large": "",
                                           "colors": [[.5, .5, .5], [1, 1, 1]]})
    pres["preferred_base"] = upgrade.BASE.get(b.name) or "/" + "/".join(b.name.rsplit(" ", 1))
    fig.pop("formulas", None)
    if got.joints:
        bones = bones_of(got, b, w, root)
        doc["node_library"] = [fig] + bones
    mods, skin = [], None
    ids = {str(n["id"]) for n in doc["node_library"]}
    for m in doc.get("modifier_library") or []:
        if m.get("skin"):
            skin = m
            sk = m["skin"]
            sk["vertex_count"] = len(got.pos)
            joints = []
            follows = not sk.get("joints")          # strands without weights go with the cap they grow on
            for k, j in enumerate([] if follows else got.joints):
                jt = {"id": j, "node": "#" + quote(j)}

                def values(v):
                    on = np.flatnonzero(v[:, k] > 1e-4)
                    return {"count": len(on), "values": [[int(i), round(float(v[i, k]), 6)] for i in on]}
                if "node" in got.maps:
                    jt["node_weights"] = values(got.maps["node"])
                else:
                    jt["scale_weights"] = values(got.maps["scale"])
                    jt["local_weights"] = {a: values(got.maps[a]) for a in "xyz"}
                joints.append(jt)
            sk["joints"] = joints
            groups = list((geo.get("polygon_groups") or {}).get("values") or [])
            sk["selection_map"] = [{"id": root + "_selMap", "mappings": [
                [g, x] for g in groups if (x := _bone_of_group(g, b, ids))]}]
            if not sk["selection_map"][0]["mappings"]:
                sk.pop("selection_map")
            m["extra"] = _settings(m.get("extra"), b)
        mods.append(m)
    _morphs([m for m in mods if m is not skin], got.turns)
    doc["modifier_library"] = mods
    doc = _rename(doc, urls)
    doc["asset_info"] = _info("figure", dsf_url)
    doc["geometry_library"] = [geo]
    return doc


def _bone_of_group(g: str, b: upgrade.Body, ids) -> str:
    n = b.bone(g)
    if not n:
        for r in upgrade.ROWS:
            if g in r[1:]:
                n = b.bone(r[b.kind])
                break
    return n if n in ids else ""


def fitted_dials(p: Piece, got: upgrade.Fitted, folder: str, root: str):
    """[(the maker's file, where it goes)] of its own dials, and the ones that are left out."""
    top, keep, drop = os.path.dirname(p.path), [], []

    class _G:
        dsf_path = p.path
    for f in tailor_save._own_files(_G):
        name = os.path.splitext(os.path.basename(f))[0]
        (drop if OTHERS.match(name) and not (re.match(r"[FP]BM", name, re.I) and A_DIAL.search(name)) else keep).append(f)
    return [(f, os.path.join(folder, os.path.relpath(f, top))) for f in keep], drop


# ------------------------------------------------------------------ the item
def wear(item: str, source: str, target: str, roots, progress=lambda text: None, close=True) -> str:
    """Clothing, shoes, hair, jewelry, anatomy: gives the new item's file."""
    root, path = place(item, target)
    if os.path.exists(path):
        return path
    doc = dazfile.load_json(item)
    if not isinstance(doc, dict):
        raise CantDo("%s can't be read." % os.path.basename(item))
    todo = pieces(doc, roots)
    if not todo:
        raise CantDo("There is nothing in this file that is worn on a figure.")
    progress("Reading %s and %s" % (source, target))
    go = upgrade.way(source, target, roots)
    scene, urls = doc["scene"], {}
    name = os.path.splitext(os.path.basename(path))[0]
    folder = data_folder(root, name)
    made, notes = {}, []
    with Writer() as w:
        for k, p in enumerate(todo):
            if not p.worn or p.path in made:
                continue
            progress("%s (%d of %d)" % (p.label, k + 1, len(todo)))
            worn = upgrade.read_worn(p.dsf, p.geo)
            got = upgrade.fit(worn, go, close=close)
            own = os.path.join(folder, safe_name(os.path.splitext(os.path.basename(p.path))[0]))
            while os.path.exists(own):
                own += " 2"
            dsf = os.path.join(own, os.path.basename(p.path))
            dsf_url = _url(root, dsf)
            keep, drop = fitted_dials(p, got, own, root) if os.path.isfile(p.path) else ([], [])
            base = _plain(os.path.dirname(p.url))
            mine = {_plain(p.url): dsf_url}
            gone = {base + "/" + os.path.relpath(f, os.path.dirname(p.path)).replace("\\", "/").lower() for f in drop}
            for f, to in keep:
                mine[base + "/" + os.path.relpath(f, os.path.dirname(p.path)).replace("\\", "/").lower()] = _url(root, to)
            nodes = {n["id"] for n in worn.nodes.values()}
            d = fitted_file(p, got, worn, go.b, mine, dsf_url)
            ids = {str(n["id"]) for n in d["node_library"]}

            def missing(u, gone=gone, ids=ids, nodes=nodes):
                q = _plain(u)
                m = re.search(r"/data/[^#?]*", q)
                t = unquote(u).partition("#")[2].partition("?")[0]
                return bool(m and (m[0] in gone or "/data/daz 3d/genesis" in m[0])) or (t in nodes and t not in ids)
            for m in d.get("modifier_library") or []:
                _links(m, missing)
            w.json(dsf, d)
            for i, (f, to) in enumerate(keep):
                if i % 20 == 0:
                    progress("%s: dial %d of %d" % (p.label, i + 1, len(keep)))
                x = dazfile.load_json(f)
                if not isinstance(x, dict):
                    continue
                for m in x.get("modifier_library") or []:
                    _links(m, missing)
                _morphs(x.get("modifier_library"), got.turns)
                x = _rename(x, mine)
                if isinstance(x.get("asset_info"), dict):
                    x["asset_info"]["id"] = _url(root, to)
                w.json(to, x)
            made[p.path] = got, worn, dsf_url, d
            urls[_plain(p.url)] = dsf_url
            if p.graft:
                notes.append("%s was welded to the body of %s. On %s it lies on the skin instead." % (p.label, source, target))
        progress("Writing the new item")
        _scene(scene, todo, made, go, root)
        doc.pop(_INSIDE, None)
        doc = _rename_nodes(doc, urls)
        doc["asset_info"] = _info(str((doc.get("asset_info") or {}).get("type") or "wearable"), _url(root, path))
        w.json(path, doc)
        pictures(w, item, path, target)
        w.bytes(os.path.join(folder, RECIPE), json.dumps({
            "version": VERSION, "item": os.path.relpath(item, root).replace("\\", "/"), "from": source, "to": target,
            "new": os.path.relpath(path, root).replace("\\", "/"), "notes": notes}, indent=1).encode("utf-8"))
    return path


def _rename_nodes(doc, urls):
    """The addresses of the fitted pieces; their texture places stay the maker's (the mesh has the same points)."""
    return _rename(doc, urls)


def _scene(scene, todo, made, go: upgrade.Way, root) -> None:
    nodes = scene["nodes"]
    by = {str(n.get("id")): n for n in nodes}
    change = {}                         # {id of a bone in the item's file: the id of the one that took its place}
    dead, fresh = set(), []
    for p in todo:
        if not p.worn or p.path not in made:
            continue
        got, worn, dsf_url, d = made[p.path]
        if not got.joints:
            continue
        # the bones of this piece in the item's file: all below it with the piece's own address
        old, more = {}, [str(p.node["id"])]
        while more:
            up = more.pop()
            for n in nodes:
                if design._id(n.get("parent")) == up and str(n.get("parent") or "").startswith("#") and _plain(
                        str(n.get("url") or "").split("#")[0]) == _plain(p.url) and not n.get("geometries") and str(n["id"]) not in old:
                    old[str(n["id"])] = n
                    more.append(str(n["id"]))
        if not old:                     # a file that leaves its bones to DAZ Studio
            continue
        key = {unquote(str(n.get("url")).partition("#")[2]): i for i, n in old.items()}      # {id in the piece: id in the item}
        name, taken = {}, set(by) | {str(n["id"]) for n in fresh}
        for n in d["node_library"][1:]:
            j = str(n["id"])
            if j in got.own and j in key:
                name[j] = key[j]
                continue
            i, k = j, 1
            while i in taken:
                k += 1
                i = "%s-%d" % (j, k)
            name[j] = i
            taken.add(i)
        for n in d["node_library"][1:]:
            j = str(n["id"])
            up = design._id(n.get("parent"))
            parent = "#" + quote(name.get(up, str(p.node["id"])))
            if j in got.own and j in key:
                o = old[key[j]]
                o["parent"] = parent
                o.pop("preview", None)
                continue
            fresh.append({"id": name[j], "url": "%s#%s" % (dsf_url, quote(j)), "name": str(n.get("name") or j),
                          "label": str(n.get("label") or j), "parent": parent,
                          "extra": [{"type": "studio_node_channels", "version": 4}]})
        for j, i in key.items():
            if j not in got.own:
                dead.add(i)
                b = upgrade._figure_bone(worn, j, go.a)
                change[i] = name.get(go.names.get(b, ""), str(p.node["id"]))
        p.node.pop("preview", None)
    # things that hang on a bone of the figure or of a fitted piece
    for p in todo:
        if p.worn:
            continue
        m = _SEL.match(str(p.node.get("parent") or ""))
        up = design._id(p.node.get("parent"))
        if m:
            bone = go.a.bone(unquote(p.bone)) if p.bone else ""
            _place(p, go, bone)
            if bone:
                p.node["parent"] = "name://@selection/%s:" % quote(str(go.b.nodes[go.names[bone]].get("name") or go.names[bone]))
        elif up in change or up in by and _held(up, by, todo):
            piece = next((q for q in todo if q.worn and _plain(q.url) == _plain(str(by[up].get("url") or "").split("#")[0])), None)
            j = unquote(str(by[up].get("url") or "").partition("#")[2])
            _place(p, go, upgrade._figure_bone(made[piece.path][1], j, go.a) if piece and piece.path in made else "")
            if up in change:
                p.node["parent"] = "#" + quote(change[up])
    for n in nodes:                     # empty nodes and others that hung on a bone that is gone
        up = design._id(n.get("parent"))
        if up in change and str(n.get("parent") or "").startswith("#") and str(n["id"]) not in dead:
            n["parent"] = "#" + quote(change[up])
    keep = [n for n in nodes if str(n.get("id")) not in dead]
    scene["nodes"] = keep + fresh
    # DAZ Studio reads them in this order: what others hang on first
    order, done, left = [], set(), scene["nodes"]
    known = {str(n["id"]) for n in left}
    while left:
        now = [n for n in left if not (str(n.get("parent") or "").startswith("#") and design._id(n["parent"]) in known - done)]
        if not now:
            now = left
        order += now
        done |= {str(n["id"]) for n in now}
        left = [n for n in left if str(n["id"]) not in done]
    scene["nodes"] = order
    for m in scene.get("modifiers") or []:
        if any(isinstance(x, dict) and x.get("type") == "skin_settings" for x in m.get("extra") or []):
            m["extra"] = _settings(m["extra"], go.b)
    if scene.get("animations"):         # turns of bones that are gone
        scene["animations"] = [a for a in scene["animations"] if not any("/%s:" % quote(i) in str(a.get("url")) for i in dead)]


def _held(i, by, todo) -> bool:
    n = by.get(i) or {}
    return any(q.worn and _plain(q.url) == _plain(str(n.get("url") or "").split("#")[0]) for q in todo)


def _stand(p: Piece):
    """How a thing that is not fitted stands in the scene: (its middle, its move, its size, its orientation, order of turning, its turn)"""
    lib = next((n for n in p.dsf.get("node_library") or [] if n.get("type") != "bone"), {})

    def get(what, default=0.0):
        out = upgrade.vec(lib, what, default)
        for c in p.node.get(what) or []:
            if isinstance(c, dict) and str(c.get("id")) in "xyz":
                out["xyz".index(str(c["id"]))] = upgrade._number(c)
        return out
    g = p.node.get("general_scale") or lib.get("general_scale")
    order = str(p.node.get("rotation_order") or lib.get("rotation_order") or "XYZ")
    return (get("center_point"), get("translation"), get("scale", 1.0) * (upgrade._number(g) if g else 1.0),
            upgrade.turn(get("orientation")), order, get("rotation"))


def standing(p: Piece, v) -> np.ndarray:
    """Its points where they are in the scene"""
    o, t, s, f, order, r = _stand(p)
    return ((v - o) * s) @ (f @ upgrade.turn(r, order) @ f.T).T + o + t


def _place(p: Piece, go: upgrade.Way, bone: str) -> None:
    """Moves a thing that is not fitted (a ring, glasses, a bag) to the same place on the other figure."""
    v = np.array((p.geo.get("vertices") or {}).get("values") or [[0, 0, 0]], float)
    o, t, _s, f, order, had = _stand(p)
    r = f @ upgrade.turn(had, order) @ f.T
    pts = standing(p, v[::max(1, len(v) // 1500)])
    m = go.a.turned.get(bone, np.eye(4))
    far = go.attach(pts @ m[:3, :3].T + m[:3, 3], None, 1)[2]
    c = pts[far < far.min() + 1].mean(0)        # where it touches the body: the hook of an earring, not its middle
    to, more = go.point(c, bone)
    t2 = more @ (o + t - c) + to - o
    _xyz(p.node, "translation", t2)
    r2 = upgrade.angles(f.T @ more @ r @ f, order)
    if np.abs(r2 - had).max() > .05:
        _xyz(p.node, "rotation", r2)
    p.node.pop("preview", None)
