"""Tattoos, cuts, bruises and other DAZ shells, put on the skin of a character that is in the scene.

A shell has no mesh of its own: its file only says which surfaces and body parts it shows, with which pictures. DAZ Studio
copies the figure's skin for it. Diffeomorphic takes a shell only when it comes together with its figure, so a shell that is
sent by itself is laid over the character's own materials here: one more layer before each material's output."""
import re

SHELL = "studio/node/shell"
BARE = re.compile(r"nipple|areola|genital|golden ?palace|platinum ?palace|labia|vagin|penis|anus|anatom", re.I)      # stay out
LAYER = "AssetLoom shell "          # so begin the names of the nodes


def _name(x):
    from urllib.parse import unquote
    return unquote(str(x or ""))


def _on(c):
    return (c or {}).get("current_value", (c or {}).get("value", True)) not in (False, 0)


def _own(node, doc, read):
    """What the file says that a node comes from: this one, or one in the library."""
    file, _hash, ident = _name(node.get("url")).partition("#")
    lib = read(file) if file else doc
    return next((n for n in (lib or {}).get("node_library") or () if _name(n.get("id")) == ident), {})


def _channels(material):
    out = {}
    for k, v in material.items():
        if isinstance(v, dict) and isinstance(v.get("channel"), dict):
            out[str(v["channel"].get("id") or k).lower()] = v["channel"]
    for x in material.get("extra") or ():
        for c in x.get("channels") or ():
            if isinstance(c.get("channel"), dict):
                out[str(c["channel"].get("id")).lower()] = c["channel"]
    return out


def _value(c, usual):
    v = (c or {}).get("current_value", (c or {}).get("value", usual))
    return usual if v is None or isinstance(v, bool) else v


def _picture(c):
    """The picture of a channel, "" for none. ``image``: a layered picture, which can't be put together here"""
    return _name((c or {}).get("image_file"))


def read(doc, read_file):
    """The shells of a file, [] when it holds anything else too: [{"name", "hidden": parts of the body that are not covered,
    "uvs": {surface: name of its UV set}, "looks": {surface: {"color", "picture", "opacity", "mask", "rough", "normal"}}}]"""
    scene = doc.get("scene") or {}
    out = []
    for node in scene.get("nodes") or ():
        if not node.get("geometries"):
            continue
        own = _own(node, doc, read_file)
        extra = [*(own.get("extra") or ()), *(node.get("extra") or ())]
        if not any(x.get("type") == SHELL for x in extra):
            return []
        ch = {str(c["channel"].get("id")): c["channel"] for x in extra for c in x.get("channels") or ()
              if isinstance(c.get("channel"), dict)}
        ids, looks = {str(g.get("id")) for g in node["geometries"]}, {}
        for m in scene.get("materials") or ():
            if _name(m.get("geometry")).lstrip("#") not in ids:
                continue
            c = _channels({**_base(m, doc, read_file), **m})
            if m.get("extra"):
                c = {**_channels(_base(m, doc, read_file)), **c}
            opacity = _value(c.get("cutout opacity") or c.get("transparency"), 1.0)
            color = _value(c.get("diffuse"), [1, 1, 1])
            look = {"color": tuple(float(v) for v in color)[:3] if isinstance(color, (list, tuple)) else (float(color),) * 3,
                    "picture": _picture(c.get("diffuse")),
                    "opacity": max(0.0, min(1.0, float(opacity))) if isinstance(opacity, (int, float)) else 1.0,
                    "mask": _picture(c.get("cutout opacity") or c.get("transparency")),
                    "rough": float(_value(c.get("glossy roughness"), .5)), "normal": _picture(c.get("normal map"))}
            if look["opacity"] <= 0:
                continue
            for g in m.get("groups") or ():
                if _on(ch.get("material_group_%s_vis" % g)):
                    looks[g] = look
        if looks:
            out.append({"name": str(node.get("label") or node.get("name") or "Shell"), "looks": looks,
                        "hidden": {k[12:-4] for k in ch if k.startswith("facet_group_") and k.endswith("_vis") and not _on(ch[k])},
                        "uvs": {str(p[0]): str(p[1]) for x in extra if x.get("type") == SHELL
                                for p in x.get("material_uvs") or () if isinstance(p, (list, tuple)) and len(p) == 2}})
    return out


def _base(material, doc, read_file):
    file, _hash, ident = _name(material.get("url")).partition("#")
    lib = read_file(file) if file else doc
    return next((m for m in (lib or {}).get("material_library") or () if _name(m.get("id")) == ident), {})


def _linear(v):
    return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4


def _image(file, data):
    import bpy
    im = bpy.data.images.load(file, check_existing=True)
    if data and im.colorspace_settings.name != "Non-Color":
        if im.users:                                            # it is a color somewhere else
            im = bpy.data.images.load(file)
        im.colorspace_settings.name = "Non-Color"
    return im


def put_on(shell, ob, numbers, find, surface):
    """Lays a shell over the materials of a mesh. ``numbers``: {surface: its number in the mesh}; ``find``: a DAZ path as a
    file; ``surface``: how names are compared. Returns (how many materials have it now, what is missing)."""
    looks = {surface(k): (k, v) for k, v in shell["looks"].items()}
    by_number = {numbers[s]: looks[s] for s in looks if s in numbers}
    if not by_number:
        return 0, []
    me, missing, done = ob.data, [], 0
    attr = me.attributes.get("DazMaterialGroup")
    count = {}
    for p, a in zip(me.polygons, attr.data if attr else ()):
        if a.value in by_number:
            at = count.setdefault(p.material_index, {})
            at[a.value] = at.get(a.value, 0) + 1
    label = LAYER + shell["name"]
    part = _parts(ob, shell, label)
    for slot, found in count.items():
        mat = me.materials[slot] if slot < len(me.materials) else None
        if mat is None or mat.node_tree is None:
            continue
        name, look = by_number[max(found, key=found.get)]
        if _layer(mat, label, look, _uv_map(me, shell["uvs"].get(name, "")), part, find, missing):
            done += 1
    return done, sorted(set(missing))


def _uv_map(me, name):
    """The UV map of a shell's surface; the mesh's usual one when it has none of that name."""
    return next((u.name for u in me.uv_layers if u.name.lower() == name.lower()), "")


def _parts(ob, shell, label):
    """Where only some parts of the body are covered: the name of an attribute that says so, "" when all are."""
    me = ob.data
    if not shell["hidden"]:
        return ""
    import sys
    groups, attr = {}, me.attributes.get("DazPolygonGroup")
    utils = next((m for k, m in list(sys.modules.items()) if k.endswith("import_daz.utils")), None)
    try:
        groups = {g.a: k for k, g in utils.dazRna(me).DazPolygonGroup.items()}
    except AttributeError:
        pass
    if attr is None or not groups:
        return ""
    new = me.attributes.get(label) or me.attributes.new(label, "FLOAT", "FACE")
    attr = me.attributes["DazPolygonGroup"]                     # a new one moves the others
    new = me.attributes[label]
    new.data.foreach_set("value", [0.0 if groups.get(a.value) in shell["hidden"] else 1.0 for a in attr.data])
    return label


def _layer(mat, label, look, uv, part, find, missing):
    tree = mat.node_tree
    files = {}
    for k in ("picture", "mask", "normal"):
        files[k] = find(look[k]) if look[k] else ""
        if look[k] and not files[k]:
            missing.append(re.split(r"[/\\]", look[k])[-1])
    if look["mask"] and not files["mask"] or look["picture"] and not files["picture"]:
        return False                                            # it would cover the skin with one color
    for n in [n for n in tree.nodes if n.name.startswith(label + " |")]:        # sent once more: the new one takes its place
        if n.type == "MIX_SHADER":
            under = n.inputs[1].links[0].from_socket if n.inputs[1].links else None
            for link in list(n.outputs[0].links):
                if under is not None:
                    tree.links.new(under, link.to_socket)
    for n in [n for n in tree.nodes if n.name.startswith(label + " |")]:
        tree.nodes.remove(n)
    ends = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.inputs["Surface"].links]
    if not ends:
        return False
    x, y = min(n.location.x for n in ends), max(n.location.y for n in ends) + 400

    def node(kind, what, dx, dy):
        n = tree.nodes.new(kind)
        n.name, n.label = "%s | %s" % (label, what), "%s: %s" % (label[len(LAYER):], what)
        n.location = x + dx, y + dy
        return n

    where = None
    if uv:
        where = node("ShaderNodeUVMap", "UV", -1100, 0)
        where.uv_map = uv

    def picture(k, dy):
        n = node("ShaderNodeTexImage", k, -850, dy)
        n.image = _image(files[k], k != "picture")
        if where is not None:
            tree.links.new(where.outputs[0], n.inputs[0])
        return n.outputs[0]

    skin = node("ShaderNodeBsdfPrincipled", "look", -250, 0)
    color = tuple(_linear(max(0.0, min(1.0, v))) for v in look["color"]) + (1.0,)
    skin.inputs["Base Color"].default_value = color
    skin.inputs["Roughness"].default_value = max(0.0, min(1.0, look["rough"]))
    if files["picture"]:
        out = picture("picture", 300)
        if min(color[:3]) < .999:
            mix = node("ShaderNodeMix", "color", -500, 300)
            mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
            mix.inputs[0].default_value = 1.0
            mix.inputs[7].default_value = color
            tree.links.new(out, mix.inputs[6])
            out = mix.outputs[2]
        tree.links.new(out, skin.inputs["Base Color"])
    if files["normal"]:
        n = node("ShaderNodeNormalMap", "relief", -500, -300)
        if uv:
            n.uv_map = uv
        tree.links.new(picture("normal", -300), n.inputs["Color"])
        tree.links.new(n.outputs[0], skin.inputs["Normal"])

    much, out = look["opacity"], None
    if files["mask"]:
        out = picture("mask", 0)
    if part:
        a = node("ShaderNodeAttribute", "parts", -850, 550)
        a.attribute_name = part
        if out is None:
            out = a.outputs["Fac"]
        else:
            m = node("ShaderNodeMath", "where", -500, 550)
            m.operation = "MULTIPLY"
            tree.links.new(out, m.inputs[0])
            tree.links.new(a.outputs["Fac"], m.inputs[1])
            out = m.outputs[0]
    if out is not None and much < 1:
        m = node("ShaderNodeMath", "opacity", -500, 700)
        m.operation = "MULTIPLY"
        m.inputs[1].default_value = much
        tree.links.new(out, m.inputs[0])
        out = m.outputs[0]
    mixed = {}
    for end in ends:
        under = end.inputs["Surface"].links[0].from_socket
        key = under.node.name, under.name
        if key not in mixed:
            mix = mixed[key] = node("ShaderNodeMixShader", "over the skin %d" % len(mixed), 0, 200 * len(mixed))
            if out is None:
                mix.inputs[0].default_value = much
            else:
                tree.links.new(out, mix.inputs[0])
            tree.links.new(under, mix.inputs[1])
            tree.links.new(skin.outputs[0], mix.inputs[2])
        tree.links.new(mixed[key].outputs[0], end.inputs["Surface"])
        end.location.x = max(end.location.x, x + 250)
    return True
