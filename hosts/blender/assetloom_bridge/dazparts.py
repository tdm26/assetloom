"""Presets that show or hide parts of an item: a car's windows, a helicopter's still or turning blades, the heel types of a
boot, the feet of a character inside a shoe. Diffeomorphic hides what an item's own file hides, but takes no such preset."""
import glob
import os
import re
import sys
from urllib.parse import unquote

HIDE = "AssetLoom hide "        # a face attribute and the modifier that reads it
THEIRS = "Mask FG "             # Diffeomorphic's modifier for the same
_NODE = re.compile(r"^name://@selection(?:/([^:#?]+))?:\?extra/studio_node_channels/channels/"
                   r"(Visible|Visible in Viewport|Renderable)/value$")
_FACES = re.compile(r"^name://@selection(?:/[^:#?]+)?#([^:?/]+):\?extra/studio_modifier_channels/channels/Enable/value$")


def read(doc):
    """[(part, "Visible" | "Visible in Viewport" | "Renderable" | "Enable", on)] of a parsed preset. The part "" is the whole
    item. "Enable" is for a list of faces that is left out while it is on."""
    out = []
    for a in (doc.get("scene") or {}).get("animations") or ():
        url, keys = unquote(a.get("url") or ""), a.get("keys") or ()
        if not keys or len(keys[0]) < 2:
            continue
        m = _NODE.match(url)
        if m:
            out.append(((m.group(1) or "").split("/")[-1], m.group(2), bool(keys[-1][1])))
            continue
        m = _FACES.match(url)
        if m:
            out.append((m.group(1), "Enable", bool(keys[-1][1])))
    # DAZ Studio saves both for a part: it is seen when it is visible and renderable
    unseen = {(p, w) for p, w, on in out if not on}
    both = {p for p, w, _on in out if w == "Visible"} & {p for p, w, _on in out if w == "Renderable"}
    return [(p, w, on) for p, w, on in out if p not in both or w not in ("Visible", "Renderable")
            or w == ("Renderable" if (p, "Renderable") in unseen and (p, "Visible") not in unseen else "Visible")]


def _their(diffeo, name):
    return sys.modules.get("%s.%s" % (diffeo.__name__, name))


def _groups(diffeo, ob, kind):
    return {g.name: g.a for g in getattr(_their(diffeo, "utils").dazRna(ob.data), kind, ())}


def _left_out(ob, name, folder, load):
    """The faces that "Enable" of ``name`` leaves out of this mesh, from the item's folder in the library. None: unknown."""
    for f in sorted(glob.glob(os.path.join(glob.escape(folder), "Morphs", "**", glob.escape(name) + ".dsf"), recursive=True)) \
            if folder else ():
        try:
            for m in load(f).get("modifier_library") or ():
                for e in m.get("extra") or ():
                    faces = ((e.get("graft") or {}).get("self_cull_polys") or {}).get("values")
                    if faces and e.get("self_cull_target_poly_count") == len(ob.data.polygons) and max(faces) < len(ob.data.polygons):
                        return faces
        except (OSError, EOFError, ValueError, AttributeError, TypeError):
            continue
    return None


def _mask(diffeo, ob, name, faces):
    nodes, store = _their(diffeo, "geonodes"), _their(diffeo, "store")
    attr = ob.data.attributes.get(HIDE + name) or ob.data.attributes.new(HIDE + name, "INT", "FACE")
    values = [0] * len(ob.data.polygons)
    for f in faces:
        values[f] = 1
    attr.data.foreach_set("value", values)
    mod = store.addModifierFirst(ob, HIDE + name, "NODES")
    mod.node_group = nodes.addNodeGroup(nodes.MaskFacesGroup, "DAZ Mask Faces", [])
    nodes.setModSocket(mod, 1, attr.name)
    nodes.setModSocket(mod, 2, 1)


def _unmask(ob, name):
    for n in (HIDE + name, THEIRS + name):
        for m in [m for m in ob.modifiers if m.name[:60] == n[:60]]:
            ob.modifiers.remove(m)
    attr = ob.data.attributes.get(HIDE + name)
    if attr:
        ob.data.attributes.remove(attr)


def _hidden(ob, name):
    return any(m.name[:60] in ((HIDE + name)[:60], (THEIRS + name)[:60]) for m in ob.modifiers)


def _own_masks(diffeo, ob, folder, load):
    """Diffeomorphic keeps one number for each face, so of two lists that share faces the last one wins, and showing that one
    would bring back faces that the other leaves out. Each gets its own list instead."""
    for name in _groups(diffeo, ob, "DazCondGraftGroup"):
        if any(m.name == THEIRS + name for m in ob.modifiers):
            faces = _left_out(ob, name, folder, load)
            if faces:
                _unmask(ob, name)
                _mask(diffeo, ob, name, faces)


def knows(diffeo, ob, part, what, folder, load):
    """Does this mesh have the part?"""
    if what == "Enable":
        return part in _groups(diffeo, ob, "DazCondGraftGroup") or bool(_left_out(ob, part, folder, load))
    return bool(part) and part in _groups(diffeo, ob, "DazPolygonGroup")


def put_on(diffeo, ob, changes, folder, load):
    """Shows and hides parts of one mesh. Returns ({parts found}, {parts that look different now})."""
    found, new = set(), set()
    for part, what, on in changes:
        if what == "Visible in Viewport" or not knows(diffeo, ob, part, what, folder, load):
            continue
        found.add(part)
        hide = on if what == "Enable" else not on
        if hide == _hidden(ob, part):
            continue
        if what == "Enable":
            _own_masks(diffeo, ob, folder, load)
            faces = _left_out(ob, part, folder, load) or []
        else:
            number, values = _groups(diffeo, ob, "DazPolygonGroup")[part], [0] * len(ob.data.polygons)
            ob.data.attributes["DazPolygonGroup"].data.foreach_get("value", values)
            faces = [i for i, v in enumerate(values) if v == number]
        if hide and not faces:
            continue
        if hide:
            _mask(diffeo, ob, part, faces)
        else:
            _unmask(ob, part)
        new.add(part)
    return found, new
