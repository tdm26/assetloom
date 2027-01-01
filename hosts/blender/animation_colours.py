"""The colour of a thing in AssetLoom's picture: what its texture looks like where the thing uses it.

The picture in the Animation tab has no textures, one colour for each mesh. A set of DAZ often has one texture for
many things (a bench, a hoop and the ground on one sheet), so the colour of the material says nothing. This reads the
texture at the places the mesh uses and keeps the average on the object, as `assetloom_colour`."""
import json
import os
import time

import bpy
import numpy as np

KEY = "assetloom_colour"
SMALL = 64          # the texture is read this small
MOST = 4000         # faces of one mesh that are looked at


def _base(material):
    """(colour, image or None) of a material: what its surface is painted with."""
    plain = np.array(material.diffuse_color[:3], float)
    tree = material.node_tree if material.use_nodes else None
    shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None) if tree else None
    if shader is None:
        return plain, None
    socket = shader.inputs.get("Base Color")
    if socket is None:
        return plain, None
    tint = np.ones(3)
    for _step in range(4):
        if not socket.is_linked:
            return tint * np.array(socket.default_value[:3], float), None
        node = socket.links[0].from_node
        if node.type == "TEX_IMAGE":
            return (tint, node.image) if node.image is not None else (plain, None)
        colours = [item for item in node.inputs if item.type == "RGBA"]
        linked = [item for item in colours if item.is_linked]
        if not linked:
            return plain, None
        if node.type in {"MIX", "MIX_RGB"} and getattr(node, "blend_type", "") == "MULTIPLY":
            for item in colours:
                if not item.is_linked:
                    tint = tint * np.array(item.default_value[:3], float)
        socket = linked[0]
    return plain, None


def _file(image):
    """The file of a texture, or "" when there is none to read."""
    if image is None or image.source != "FILE":
        return ""
    path = bpy.path.abspath(image.filepath, library=image.library)
    return path if os.path.isfile(path) else ""


def _see_through(material):
    """The file of the picture that says where a surface is not there (the gaps between leaves), or ""."""
    tree = material.node_tree if material.use_nodes else None
    shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None) if tree else None
    socket = shader.inputs.get("Alpha") if shader else None
    for _step in range(4):
        if socket is None or not socket.is_linked:
            return ""
        node = socket.links[0].from_node
        if node.type == "TEX_IMAGE":
            return _file(node.image)
        socket = next((item for item in node.inputs if item.is_linked), None)
    return ""


def picture(obj):
    """(file of the texture, file of its gaps or "") when the whole mesh is painted from one texture, else None."""
    mesh = obj.data
    if not len(mesh.polygons) or mesh.uv_layers.active is None:
        return None
    used = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", used)
    slots = [slot.material for slot in obj.material_slots]
    found = set()
    design = json.loads(obj.get("assetloom_design", "[]"))
    for index in np.unique(used):
        material = slots[index] if 0 <= index < len(slots) else None
        if material is None:
            return None
        _tint, image = _base(material)
        found.add((_file(image), _see_through(material)))
        if len(found) > 1:
            return None
    file, gaps = found.pop()
    return (file, gaps) if file else None


def pictures(obj):
    """(for each face the number of its texture, [(file of the texture, file of its gaps, its tint), …]) of a mesh,
    ("", "", white) for faces that have none. The tint is what the surface multiplies its texture with, as Blender has it. None when nothing of it has a texture that can be read."""
    mesh = obj.data
    if not len(mesh.polygons) or mesh.uv_layers.active is None:
        return None
    used = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", used)
    slots = [slot.material for slot in obj.material_slots]
    keys, number = [], np.zeros(max(len(slots), int(used.max()) + 1), np.int32)
    design = json.loads(obj.get("assetloom_design", "[]"))
    for index in np.unique(used):
        material = slots[index] if 0 <= index < len(slots) else None
        key = ("", "", (1.0, 1.0, 1.0))
        if material is not None:
            tint, image = _base(material)
            file = _file(image)
            if file:
                key = (file, _see_through(material), tuple(round(float(min(max(one, 0.0), 1.0)), 3) for one in tint))
        if index < len(design) and design[index]:
            base, cut, colour, kind = design[index]
            if kind == "clear":
                number[index] = -1
                continue
            if base and os.path.isfile(base) and (not cut or os.path.isfile(cut)):
                key = (base, cut, tuple(colour))
        if key not in keys:
            keys.append(key)
        number[index] = keys.index(key)
    if not any(one[0] for one in keys):
        return None
    return number[used], keys


def _small(image, seen):
    """The picture of a texture, small, as (rows, columns, 3) in the measure Blender's colours have. None: no file."""
    if image is None:
        return None
    if image.name in seen:
        return seen[image.name]
    pixels = None
    try:
        if image.size[0] and image.size[1]:
            copy = image.copy()
            try:
                copy.scale(SMALL, SMALL)
                pixels = np.empty(SMALL * SMALL * 4, np.float32)
                copy.pixels.foreach_get(pixels)
                pixels = pixels.reshape(SMALL, SMALL, 4)[:, :, :3].astype(float)
                if image.colorspace_settings.name == "sRGB":          # as the colours of materials are
                    pixels = np.where(pixels <= 0.04045, pixels / 12.92, ((pixels + 0.055) / 1.055) ** 2.4)
            finally:
                bpy.data.images.remove(copy)
    except (RuntimeError, ValueError, TypeError):
        pixels = None
    seen[image.name] = pixels
    return pixels


def colour(obj, seen):
    """The colour of a mesh as its textures show it, or None when it has no materials."""
    mesh = obj.data
    slots = [slot.material for slot in obj.material_slots]
    if not any(slots) or not len(mesh.polygons):
        return None
    count, faces = len(mesh.loops), len(mesh.polygons)
    step = max(1, faces // MOST)
    of = np.empty(faces, np.int32)
    mesh.polygons.foreach_get("material_index", of)
    area = np.empty(faces, np.float32)
    mesh.polygons.foreach_get("area", area)
    places = None
    if mesh.uv_layers.active is not None and len(mesh.uv_layers.active.data) == count:
        corners = np.empty(count * 2, np.float32)
        mesh.uv_layers.active.data.foreach_get("uv", corners)
        start = np.empty(faces, np.int32)
        mesh.polygons.foreach_get("loop_start", start)
        total = np.empty(faces, np.int32)
        mesh.polygons.foreach_get("loop_total", total)
        # the middle of each face in the texture; a big face counts for more than a small one
        places = (np.add.reduceat(corners.reshape(-1, 2), start, axis=0) / np.maximum(total, 1)[:, None])[::step]
    of, area = of[::step], np.maximum(area[::step].astype(float), 1e-12)
    summed, weight = np.zeros(3), 0.0
    for index in np.unique(of):
        material = slots[index] if 0 <= index < len(slots) else None
        if material is None:
            continue
        here = of == index
        tint, image = _base(material)
        picture = _small(image, seen) if places is not None else None
        if picture is None:
            if image is not None:               # painted, and the file is not there: the material's own colour
                tint = np.array(material.diffuse_color[:3], float)
            summed += tint * area[here].sum()
        else:
            at = places[here]
            column = np.floor((at[:, 0] % 1.0) * SMALL).astype(int).clip(0, SMALL - 1)
            row = np.floor((at[:, 1] % 1.0) * SMALL).astype(int).clip(0, SMALL - 1)
            summed += tint * (picture[row, column] * area[here][:, None]).sum(axis=0)
        weight += area[here].sum()
    if not weight:
        return None
    mean = np.clip(summed / weight, 0.0, 1.0)
    # AssetLoom's picture takes a colour as a screen shows it, not as light adds up
    mean = np.where(mean <= 0.0031308, mean * 12.92, 1.055 * mean ** (1 / 2.4) - 0.055)
    return [float(value) for value in mean]


def paint(objects, seconds=25.0):
    """Every mesh of `objects` gets its colour for the picture. Stops after `seconds`; the rest keep their material's.
    Returns how many got one."""
    seen, done, end = {}, 0, time.monotonic() + seconds
    meshes = [obj for obj in objects if obj.type == "MESH"]
    for obj in sorted(meshes, key=lambda item: -max(item.dimensions)):          # the big ones first
        if time.monotonic() > end:
            break
        found = colour(obj, seen)
        if found is not None:
            obj[KEY] = found
            done += 1
    return done
