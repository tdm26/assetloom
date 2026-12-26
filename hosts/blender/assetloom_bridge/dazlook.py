"""Materials that say only a part of a look. Many DAZ presets change one thing ("Cloth 2 Color Navy" sets a
color) and shaders name no surface at all. DAZ Studio lays them over what the item wears. Diffeomorphic
builds a new material from such a file, and the fabric's pictures are lost. So the add-on remembers what an
item was given, and writes one full material file: the look so far with the change on top.

Plain Python: works on the parsed .duf files."""
import json
import re
from urllib.parse import quote, unquote

_ANIM = re.compile(r"^(.*?)#materials(?:/([^:]*))?:\?(.+)$")


def plain(name):
    """A surface name without the "-1" DAZ or the ".001" Blender adds to it, in small letters."""
    return re.sub(r"(-\d+|\.\d+)+$", "", unquote(name or "").lstrip("/")).lower()


def _scene(doc):
    return (doc or {}).get("scene") or {}


def _changes(doc):
    """[(surface or "", what, keys)] of the single values a file sets."""
    out = []
    for a in _scene(doc).get("animations") or ():
        m = _ANIM.match(a.get("url") or "")
        if m and a.get("keys"):
            out.append((plain(m.group(2)), m.group(3), a["keys"]))
    return out


def _materials(doc):
    """{surface: material}; "" for the one of a shader, which names no surface."""
    out = {}
    for m in _scene(doc).get("materials") or ():
        for g in m.get("groups") or [m.get("id") or ""]:
            out[plain(g)] = m
    return out


def is_shader(doc):
    return ((doc or {}).get("asset_info") or {}).get("type") == "preset_shader"


def partial(doc):
    """The surfaces this file only changes a part of."""
    full = _materials(doc)
    return {s for s, _w, _k in _changes(doc) if s not in full}


def _own_names(value, names, tag):
    """The same data with the pictures and materials of its file (#name) renamed, so that several files fit in one."""
    if isinstance(value, dict):
        return {k: _own_names(v, names, tag) for k, v in value.items()}
    if isinstance(value, list):
        return [_own_names(v, names, tag) for v in value]
    if isinstance(value, str) and value.startswith("#") and unquote(value[1:]) in names:
        return "#" + quote(tag + unquote(value[1:]))
    return value


def is_layered(doc):
    return ((doc or {}).get("asset_info") or {}).get("type") == "preset_layered_image"


def _picture(what, mat, said, library):
    """The picture a surface has now for ``what`` ("diffuse/image"): "#name" or a path, or ""."""
    for w, keys in reversed(said):
        if w == what:
            return keys[-1][1] or ""
    parts = [unquote(p) for p in what.split("/")]
    for m in (mat, library.get(unquote((mat.get("url") or "").lstrip("#")))):
        if not m:
            continue
        if parts[0] == "extra" and len(parts) > 3:
            found = [c.get("channel") or {} for e in m.get("extra") or () for c in e.get("channels") or ()]
            found = [c for c in found if c.get("id") == parts[3]]
        else:
            found = [(m.get(parts[0]) or {}).get("channel") or {}]
        for c in found:
            if c.get("image") or c.get("image_file"):
                return c.get("image") or c["image_file"]
    return ""


def _stacked(changes, mat, said, library, pictures):
    """Make-up, tattoos and wounds are saved as a skin with layers on it. DAZ Studio leaves out that skin,
    often only a placeholder, and puts the other layers on the picture the character has."""
    out = []
    for w, keys in changes:
        new = pictures.get(unquote(str(keys[-1][1] or "")).lstrip("#")) if w.endswith("/image") else None
        now = _picture(w, mat, said, library) if new and len(new.get("map") or ()) > 1 else ""
        if now:
            under = pictures.get(unquote(now[1:])) if now.startswith("#") else \
                {"map": [{"url": now, "label": unquote(now).split("/")[-1]}]}
            if under and under.get("map"):
                name = "Layers %dx %s" % (len(pictures), new["id"])
                pictures[name] = {**new, "id": name, "name": name, "map": under["map"] + new["map"][1:]}
                keys = [[0, "#" + quote(name)]]
        out.append((w, keys))
    return out


def merged(layers, surfaces):
    """One material file for ``surfaces`` ({plain name: the mesh's own name}).

    ``layers``: [(parsed file, {plain names it was put on} or None for all)], the oldest first.
    Returns (file, [surfaces nothing full is known about])."""
    mats, anims, library, images, unknown = [], [], [], [], []
    prepared = []
    for n, (doc, on) in enumerate(layers):
        tag = "L%d " % n
        lib, img = doc.get("material_library") or [], doc.get("image_library") or []
        names = {x.get("id") for x in lib + img if x.get("id")}
        here = _own_names({"m": _scene(doc).get("materials") or [], "a": _scene(doc).get("animations") or []}, names, tag)
        doc2 = {"scene": {"materials": here["m"], "animations": here["a"]}}
        for src, dst in ((lib, library), (img, images)):
            dst += [{**_own_names(x, names, tag), "id": tag + x["id"]} for x in src if x.get("id")]
        prepared.append((_materials(doc2), _changes(doc2), on, is_shader(doc), is_layered(doc)))
    known, pictures = {x["id"]: x for x in library}, {x["id"]: x for x in images}
    for s, own in sorted(surfaces.items()):
        mat, said = None, []
        for full, changes, on, shader, layered in prepared:
            if on is not None and s not in on:
                continue
            key = "" if shader else s
            if key in full:
                mat, said = full[key], []
            new = [(w, k) for name, w, k in changes if name == key]
            said += _stacked(new, mat, said, known, pictures) if layered and mat is not None else new
        if mat is None:
            unknown.append(own)
            continue
        mats.append({**mat, "id": own, "groups": [own]})
        anims += [{"url": "name://@selection#materials/%s:?%s" % (quote(own), w), "keys": k} for w, k in said]
    return ({"file_version": "0.6.0.0", "asset_info": {"id": "/AssetLoom/look.duf", "type": "preset_material"},
             "image_library": list(pictures.values()), "material_library": library,
             "scene": {"materials": mats, "animations": anims}}, unknown)


def remembered(text):
    """[(file, {surfaces} or None)] from the note on a mesh."""
    try:
        return [(p, None if on is None else set(on)) for p, on in json.loads(text or "[]")]
    except (ValueError, TypeError):
        return []


def own_surfaces(doc, parts, has):
    """A preset saved from a person with a body part joined on calls that part's surfaces "Real Ears_Skin". The file with
    the part's own names ("Skin") for the mesh of that part, else the same file. ``parts``: what the mesh can be called,
    ``has``: its surfaces, both in small letters."""
    def own(name):
        key = plain(name)
        return next((key[len(p) + 1:] for p in parts if p and key.startswith(p + "_") and key not in has
                     and key[len(p) + 1:] in has), "")

    mats, anims, changed = [], [], False
    for m in _scene(doc).get("materials") or ():
        groups = m.get("groups") or [m.get("id") or ""]
        if any(map(own, groups)):
            m, changed = {**m, "groups": [own(g) or g for g in groups]}, True
        mats.append(m)
    for a in _scene(doc).get("animations") or ():
        m = _ANIM.match(a.get("url") or "")
        if m and own(m.group(2)):
            a, changed = {**a, "url": "%s#materials/%s:?%s" % (m.group(1), quote(own(m.group(2))), m.group(3))}, True
        anims.append(a)
    return {**doc, "scene": {**_scene(doc), "materials": mats, "animations": anims}} if changed else doc


def note(layers):
    return json.dumps([[p, None if on is None else sorted(on)] for p, on in layers][-40:])


def loads(doc):
    """The files (.dsf in the library, small letters) of the meshes a .duf puts in the scene."""
    nodes = _scene(doc).get("nodes") or []
    return {unquote(n.get("url") or "").split("#")[0].lower() for n in nodes if n.get("geometries")} - {""}


def for_mesh(doc, file):
    """The file with only the materials of the mesh from ``file`` (its .dsf in the library, small letters): in an
    outfit, two pieces can both have a surface "Cloth"."""
    nodes = _scene(doc).get("nodes") or []
    mine = {g.get("id") for n in nodes for g in n.get("geometries") or ()
            if unquote(g.get("url") or n.get("url") or "").split("#")[0].lower() == file}
    if not file or not mine:
        return doc
    mats = [m for m in _scene(doc).get("materials") or ()
            if not m.get("geometry") or unquote(m["geometry"].lstrip("#")) in mine]
    return {**doc, "scene": {**_scene(doc), "materials": mats}}
