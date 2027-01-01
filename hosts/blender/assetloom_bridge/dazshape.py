"""The shape of a DAZ character, worked out from its files.

A bought character is often one dial ("Maddie 9 Full") that turns others: a head shape, a body shape,
the size. Diffeomorphic's direct import takes only the vertices of the dial itself, so such a
character arrives with the plain figure's body. The links are formulas in the morph files:
this follows them and adds up what they do. No Blender here, so it can be tested without it."""

import re
from urllib.parse import unquote

AXES = "xyz"


def split_url(url):
    """'Genesis9:/data/x.dsf#Id?value' -> ('/data/x.dsf' or '', 'Id', 'value')"""
    m = re.match(r"(?:[^/#?:]*:)?([^#?]*)(?:#([^?]*))?(?:\?(.*))?$", url or "")
    return tuple(unquote(x or "") for x in m.groups()) if m else ("", "", "")


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _work_out(operations, value_of):
    """The result of a formula, or None when it uses something else than + - * / and plain values."""
    stack = []
    for op in operations or ():
        kind = op.get("op")
        if kind == "push":
            x = op["val"] if "val" in op else value_of(op.get("url"))
            if not _number(x):
                return None
            stack.append(x)
        elif kind in ("add", "sub", "mult", "div") and len(stack) > 1:
            b, a = stack.pop(), stack.pop()
            if kind == "div" and not b:
                return None
            stack.append(a + b if kind == "add" else a - b if kind == "sub" else a * b if kind == "mult" else a / b)
        else:
            return None                          # splines: only used for poses
    return stack[0] if len(stack) == 1 else None


def scene_dials(doc, figure):
    """{(file, id): value} of the dials a scene or character file sets on a figure. ``figure``: the
    figure's file; its morphs are in the same folder."""
    folder, out = figure.lower().lstrip("/").rsplit("/", 1)[0] + "/", {}
    for m in (doc.get("scene") or {}).get("modifiers") or ():
        file, name, _ = split_url(m.get("url"))
        ch = m.get("channel") or {}
        v = ch.get("current_value", ch.get("value"))
        if _number(v) and v and file.lower().lstrip("/").startswith(folder):
            out[(file, name)] = v
    return out


def preset_dials(doc, zeros=False):
    """{id: value} of the dials a pose, expression or shape preset turns; the ones it sets to zero only with ``zeros``."""
    out = {}
    for a in (doc.get("scene") or {}).get("animations") or ():
        _file, name, prop = split_url(re.sub(r"^name://@selection[^#:]*|:(?=\?)", "", a.get("url") or ""))
        values = [k[1] for k in a.get("keys") or () if len(k) > 1 and _number(k[1])]
        if name and prop == "value/value" and (any(values) or zeros and values):
            out[name] = max(values, key=abs)
    return out


def needs(paths, read_file, find):
    """The morph files ``paths`` and the ones their dials turn, theirs first. ``read_file``: a path's
    content or None; ``find``: the path of a file in the library or ""."""
    out, seen = [], set()

    def add(path):
        if path.lower() in seen:
            return
        seen.add(path.lower())
        for m in (read_file(path) or {}).get("modifier_library") or ():
            for f in m.get("formulas") or ():
                file, _name, prop = split_url(f.get("output"))
                other = find(file) if file and prop == "value" else ""
                if other:
                    add(other)
        out.append(path)
    for p in paths:
        add(p)
    return out


def add_morph(moves, modifier, value, count):
    """Add what a morph does at ``value`` to {vertex: [x, y, z]}. Morphs for another mesh are passed over."""
    morph = (modifier or {}).get("morph") or {}
    if not value or morph.get("vertex_count", -1) not in (-1, count):
        return
    for i, x, y, z in (morph.get("deltas") or {}).get("values") or ():
        if i < count:
            m = moves.setdefault(i, [0.0, 0.0, 0.0])
            m[0] += x * value
            m[1] += y * value
            m[2] += z * value


def part_shape(part, figure, dials, read, count):
    """Makers can give the eyes or the mouth a shape of their own for a character: a morph with the
    same place and name below the part's folder, which DAZ Studio turns along. {vertex: [x, y, z]}"""
    moves, home, own = {}, figure.rsplit("/", 1)[0], part.rsplit("/", 1)[0]
    for (file, name), v in dials.items():
        if v and file.lower().startswith(home.lower() + "/morphs/"):
            for m in (read(own + file[len(home):]) or {}).get("modifier_library") or ():
                add_morph(moves, m, v, count)
    return moves


def is_graft(url, read):
    """Whether the DAZ geometry identified by ``url`` declares vertex binding pairs."""
    doc = read(url) if url else None
    return any(bool(((g.get("graft") or {}).get("vertex_pairs") or {}).get("values"))
               for g in (doc or {}).get("geometry_library") or ())


def character_shape(doc, figure, read, count):
    """What the dials of a character do to its figure. ``read``: gives the content of a DAZ path,
    None when it isn't there. ``count``: vertices of the figure.
    Returns {"dials": {(file, id): value}, "moves": {vertex: [x, y, z]}, "bones": {bone: [x, y, z]}, "scale": s, "place": [x, y, z],
    "missing": [files]} in DAZ's units and axes."""
    base = scene_dials(doc, figure)
    mods, missing = {}, []

    def load(file):
        if file in mods:
            return
        got = read(file)
        mods[file] = {m.get("id"): m for m in (got or {}).get("modifier_library") or ()}
        if got is None:
            missing.append(file)

    def home_of(file, name):
        """The file a dial is in. A link inside a scene can leave the file out; the dial is then a
        neighbour, in a file with its name."""
        load(file)
        if name not in mods[file]:
            near = file.rsplit("/", 1)[0] + "/" + re.sub(r"-0x[0-9a-f]+$", "", name) + ".dsf"
            if near != file and read(near):
                return near
        return file

    values = dict(base)
    for _ in range(12):                          # dial turns dial turns dial: until nothing changes
        sums, factors, other = dict(base), {}, {}
        for (file, name), v in list(values.items()):
            load(file)
            for f in (mods[file].get(name) or {}).get("formulas") or ():
                to_file, to_name, prop = split_url(f.get("output"))

                def value_of(url, here=file):
                    p, n, q = split_url(url)
                    return values.get((p or here, n), 0) if q == "value" else None
                x = _work_out(f.get("operations"), value_of)
                if x is None:
                    continue
                if prop == "value":
                    key = (to_file or home_of(file, to_name), to_name)
                    if f.get("stage") == "mult":
                        factors[key] = factors.get(key, 1) * x
                    else:
                        sums[key] = sums.get(key, 0) + x
                elif f.get("stage") != "mult":
                    other[(to_name, prop)] = other.get((to_name, prop), 0) + x
        new = {k: v * factors.get(k, 1) for k, v in sums.items()}
        if new == values:
            break
        values = new

    out = {"dials": values, "moves": {}, "bones": {}, "scale": 1.0, "place": [0.0, 0.0, 0.0],
           "missing": missing, "preserve": set()}
    for (file, name), v in values.items():
        modifier = mods.get(file, {}).get(name)
        morph = (modifier or {}).get("morph") or {}
        target_count = morph.get("vertex_count", -1)
        if v and (target_count not in (-1, count) or not morph and not (modifier or {}).get("formulas")):
            # This dial belongs to a graft or another mesh. Keep its DAZ property
            # alive so the importer can apply it to that mesh. A controller with
            # no body deltas or formulas is not baked here either (Platinum Palace
            # auto-follow controls are in this category).
            out["preserve"].add((file, name))
        add_morph(out["moves"], modifier, v, count)
    root = figure.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
    for (name, prop), x in other.items():
        what, _, axis = prop.partition("/")
        if what == "center_point" and axis in AXES and axis:
            out["bones"].setdefault(name, [0.0, 0.0, 0.0])[AXES.index(axis)] += x
        elif name.lower() == root and prop == "scale/general":
            out["scale"] += x
        elif name.lower() == root and what == "translation" and axis in AXES and axis:
            out["place"][AXES.index(axis)] += x
    return out
