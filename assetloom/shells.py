"""Geometry shells: tattoos, cuts, bites, bruises and blood.

A shell has no mesh of its own. Its file says which body or item it copies ("Shell Node"), which surfaces and which parts
of the body it shows, and which UV set each surface uses; DAZ Studio makes the copy when it loads the file. AssetLoom doesn't
make a second mesh: a shell is painted on the pictures of what it lies on (wearer.py), or, when the shell itself is the item
that is worked on, it is seen on the figure's own mesh (``mesh``)."""
from __future__ import annotations

import os
from urllib.parse import quote, unquote

import numpy as np

from . import dazfile, meshview

SELECTED = "name://@selection"      # "what is selected": a shell that was saved to be loaded on any figure
ABOVE = .03                         # cm, a shell that is worked on lies so far above the skin


def _name(x) -> str:
    return unquote(str(x or ""))


class Shell:
    """What a node of a scene says about its shell. ``doc``: the file the node is in."""

    def __init__(self, node: dict, own: dict):
        self.node = node
        extra = [*(own.get("extra") or ()), *(node.get("extra") or ())]
        self.channels = {str(c["channel"].get("id")): c["channel"] for x in extra for c in x.get("channels") or ()
                         if isinstance(c.get("channel"), dict)}
        # {surface: the name of its UV set}, as (surface, UV set) in the file
        self.uvs = {str(p[0]): str(p[1]) for x in extra if x.get("type") == "studio/node/shell"
                    for p in x.get("material_uvs") or () if isinstance(p, (list, tuple)) and len(p) == 2}
        self.on = _name((self.channels.get("Shell Node") or {}).get("node") or node.get("parent"))
        self.hidden = {k[12:-4] for k in self.channels if k.startswith("facet_group_") and k.endswith("_vis") and self._off(k)}

    def _off(self, key) -> bool:
        c = self.channels.get(key) or {}
        return c.get("current_value", c.get("value", True)) in (False, 0)

    def seen(self) -> bool:
        return not any(self._off(k) for k in ("Visible", "Visible in Render", "Renderable"))

    def shows(self, surface: str) -> bool:
        return not self._off("material_group_%s_vis" % surface)

    def on_selected(self) -> bool:
        return self.on.startswith(SELECTED)


def of(node: dict, doc: dict, roots) -> Shell | None:
    """The shell that a node is, None for everything else. Some files say it in the scene, some only where the node comes from."""
    if not node.get("geometries"):                              # a bone: a figure has hundreds, and each would read a file
        return None
    f, _h, i = _name(node.get("url")).partition("#")
    p = meshview.find(f, roots) if f else None
    lib = (dazfile.load_json(p) if p else None) if f else doc
    own = next((x for x in (lib or {}).get("node_library") or () if _name(x.get("id")) == i), {})
    if not any(x.get("type") == "studio/node/shell" for n in (node, own) for x in n.get("extra") or ()):
        return None
    return Shell(node, own)


def uv_file(geo: dict, name: str, roots) -> str:
    """The address of a mesh's UV set, from the name that a shell gives. "" when it is not in the library"""
    usual = str(geo.get("default_uv_set") or "")
    f, _h, i = usual.partition("#")
    if _name(i).lower() == name.lower():
        return usual
    f = _name(f)
    tries = [quote(f.rsplit("/", 1)[0]) + "/" + quote(name, safe="") + ".dsf"] if f else []
    low = f.lower().find("/uv sets/")
    if low >= 0:                                                # a set of another maker: UV Sets/<maker>/<product>/<name>.dsf
        top = f[:low + 8]
        for r in roots:
            d = os.path.join(r, *top.strip("/").split("/"))
            for at, _dirs, files in os.walk(d) if os.path.isdir(d) else ():
                if any(x.lower() == name.lower() + ".dsf" for x in files):
                    rel = os.path.relpath(at, d).replace(os.sep, "/")
                    tries.append("%s/%s/%s.dsf" % (quote(top), quote(rel), quote(name, safe="")))
    for t in tries:
        p = meshview.find(t, roots)
        for u in ((dazfile.load_json(p) if p else None) or {}).get("uv_set_library") or ():
            if name.lower() in (_name(u.get("id")).lower(), str(u.get("name") or "").lower()):
                return t + "#" + str(u["id"])
    return ""


def mesh(shell: Shell, figure_path: str, roots) -> tuple | None:
    """(the part of a figure's mesh that a shell shows, the figure's numbers of its points), for a shell that is worked on itself."""
    doc = dazfile.load_json(figure_path)
    geo = ((doc or {}).get("geometry_library") or [None])[0]
    if not geo:
        return None
    names = (geo.get("polygon_material_groups") or {}).get("values") or []
    parts = (geo.get("polygon_groups") or {}).get("values") or []
    whole = meshview.read(doc, "#" + str(geo["id"]), "", roots)
    if whole is None:
        return None
    part = np.array([p[0] for p in geo["polylist"]["values"] for _k in range(len(p) - 4)])
    away = np.array([n in shell.hidden for n in parts] or [False])
    keep = ~away[np.minimum(part, len(away) - 1)] & np.array([shell.shows(n) for n in names])[whole.surf]
    uv = whole.uv.copy()
    for u in {shell.uvs[n] for n in names if n in shell.uvs}:
        url = uv_file(geo, u, roots)
        if url and url != geo.get("default_uv_set"):
            other = meshview.read(doc, "#" + str(geo["id"]), url, roots)
            if other is not None:
                k = np.array([shell.uvs.get(n) == u for n in names])[whole.surf]
                uv[k] = other.uv[k]
    if not keep.any():
        return None
    tri = whole.tri[keep]
    used, to = np.unique(tri, return_inverse=True)
    return meshview.Mesh((whole.pos + whole.normal * ABOVE)[used], to.reshape(-1, 3), uv[keep], whole.surf[keep], list(whole.surfaces)), used
