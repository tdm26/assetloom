"""Things that AssetLoom builds itself because they can do something: an umbrella that opens and closes.

Such a thing hangs under an empty object with "assetloom_thing", like one from the library (see animation_things).
What it can do is a shape of its mesh that goes from closed to open. `set_open` finds it on a thing of the library as
well, when one of its morphs is called open or closed.
"""
import math
import re

import bpy
import numpy as np
from mathutils import Vector

PROPS = {"umbrella": "Umbrella"}
KEY = "assetloom_prop"                      # on the root of one that AssetLoom built: which
PERSON = 1.72
BUILT = "assetloom_open"                    # on a root: how far open it is when nobody does anything with it
OPEN, HALF = "Open", "Half open"            # the shapes of one that AssetLoom built
OPENS = re.compile(r"\b(open(?:ed|s)?|unfold(?:ed|s)?|spread)\b", re.I)
CLOSES = re.compile(r"\b(clos(?:e|ed|es)|fold(?:ed|s)?|shut|collaps(?:e|ed))\b", re.I)
RIBS, RINGS = 8, 5
COLOURS = {"cloth": (0.09, 0.16, 0.34), "metal": (0.62, 0.63, 0.65), "handle": (0.20, 0.13, 0.08)}


def _canopy(angle, size):
    """Where the corners of the cloth and of the ribs are when the ribs stand this far (radians) from the stick.
    The ribs hang from the top of the stick. Between two ribs the cloth sags in, and folds in when it is closed."""
    top, long = 0.84 * size, 0.52 * size
    shut = 1.0 - min(1.0, max(0.0, (angle - math.radians(4)) / math.radians(68)))
    points = [(0.0, 0.0, top + 0.004 * size)]
    for ring in range(1, RINGS + 1):
        far = long * ring / RINGS
        for k in range(2 * RIBS):
            between = k % 2 == 1
            out = far * math.sin(angle) * ((0.93 - 0.40 * shut) if between else 1.0) + 0.008 * size
            low = far * math.cos(angle) + (0.05 * size * far / long * (1.0 - shut) if between else 0.0)
            turn = math.tau * k / (2 * RIBS)
            points.append((out * math.cos(turn), out * math.sin(turn), top - low))
    return points


def _faces():
    faces = [(0, 1 + k, 1 + (k + 1) % (2 * RIBS)) for k in range(2 * RIBS)]
    for ring in range(1, RINGS):
        a, b = 1 + (ring - 1) * 2 * RIBS, 1 + ring * 2 * RIBS
        for k in range(2 * RIBS):
            n = (k + 1) % (2 * RIBS)
            faces.append((a + k, b + k, b + n, a + n))
    return faces


def _tube(points, faces, colours, colour, low, high, wide, sides=8, top=None):
    """A round stick from one height to the other."""
    first = len(points)
    for z, radius in ((low, wide), (high, wide if top is None else top)):
        for k in range(sides):
            turn = math.tau * k / sides
            points.append((radius * math.cos(turn), radius * math.sin(turn), z))
    for k in range(sides):
        n = (k + 1) % sides
        faces.append((first + k, first + n, first + sides + n, first + sides + k))
        colours.append(colour)
    faces.append(tuple(first + k for k in reversed(range(sides))))
    faces.append(tuple(first + sides + k for k in range(sides)))
    colours += [colour, colour]


def umbrella(scene, height=PERSON, at=(0.0, 0.0), name=None):
    """An umbrella of 0.9 m that stands on its handle, closed. Its shapes "Half open" and "Open" bring the ribs out."""
    size = min(1.6, max(0.4, float(height) / PERSON))
    closed, half, opened = (math.radians(degrees) for degrees in (4.0, 38.0, 72.0))
    points, faces = _canopy(closed, size), _faces()
    colours = ["cloth"] * len(faces)
    cloth = len(points)
    _tube(points, faces, colours, "metal", 0.12 * size, 0.86 * size, 0.006 * size)
    _tube(points, faces, colours, "metal", 0.86 * size, 0.90 * size, 0.006 * size, top=0.002 * size)
    _tube(points, faces, colours, "handle", 0.0, 0.13 * size, 0.016 * size, sides=10)
    mesh = bpy.data.meshes.new("AssetLoom umbrella")
    mesh.from_pydata(points, [], faces)
    order = list(COLOURS)
    for colour in order:
        material = bpy.data.materials.new(f"AssetLoom umbrella {colour}")
        material.diffuse_color = (*COLOURS[colour], 1.0)
        material.use_nodes = True
        shader = material.node_tree.nodes.get("Principled BSDF")
        if shader is not None:
            shader.inputs["Base Color"].default_value = (*COLOURS[colour], 1.0)
            shader.inputs["Roughness"].default_value = 0.6
        material.use_backface_culling = False
        mesh.materials.append(material)
    for polygon, colour in zip(mesh.polygons, colours):
        polygon.material_index = order.index(colour)
    mesh.update()
    taken = {obj.name for obj in bpy.data.objects}
    name = wanted = name or PROPS["umbrella"]
    number = 2
    while name in taken:
        name, number = f"{wanted} {number}", number + 1
    body = bpy.data.objects.new(f"{name} body", mesh)
    body.shape_key_add(name="Basis")
    for key, angle in ((HALF, half), (OPEN, opened)):
        block = body.shape_key_add(name=key)
        for index, point in enumerate(_canopy(angle, size)[:cloth]):
            block.data[index].co = point
        block.value = 0.0
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.1
    root["assetloom_thing"] = wanted
    root[KEY] = "umbrella"
    root["assetloom_size"] = size
    scene.collection.objects.link(root)
    scene.collection.objects.link(body)
    body.parent = root
    root.location.x, root.location.y = float(at[0]), float(at[1])
    body.rotation_euler = (math.radians(90.0), 0.0, 0.0)    # it lies on the ground, to be picked up
    body.location = (0.0, 0.45 * size, 0.03 * size)
    return root


BUILD = {"umbrella": umbrella}


def over(root):
    """The place on an umbrella that goes above the head: on its stick, under the open cloth. None for another thing."""
    if root.get(KEY) != "umbrella":
        return None
    body = next((child for child in root.children if child.type == "MESH"), None)
    if body is None:
        return None
    return np.array(body.matrix_local @ Vector((0.0, 0.0, 0.60 * float(root.get("assetloom_size", 1.0)))))


def hold(root):
    """How a thing built here is held, as animation_hold.grip gives it: at its handle, the rest standing out of the
    hand at the thumb. None for a thing that was not built here."""
    if root.get(KEY) != "umbrella":
        return None
    body = next((child for child in root.children if child.type == "MESH"), None)
    if body is None:
        return None
    size = float(root.get("assetloom_size", 1.0))
    own = body.matrix_local
    turn = own.to_3x3()
    return {"kind": "handle", "origin": np.array(own @ Vector((0.0, 0.0, 0.07 * size))),
            "up": np.array((turn @ Vector((0.0, 0.0, 1.0))).normalized()),
            "out": np.array((turn @ Vector((1.0, 0.0, 0.0))).normalized()), "radius": 0.016 * size}


def build(key, scene, height=PERSON, at=(0.0, 0.0), name=None):
    if key not in BUILD:
        raise ValueError("There is no such thing.")
    return BUILD[key](scene, height, at, name)


def controls(root):
    """[(shape key block, what it does)] of a thing that opens: "half", "open" for one of AssetLoom's own, else
    "open" or "closed" for a morph of that name. Empty when nothing of it opens."""
    found = []
    for obj in (root, *root.children_recursive):
        keys = obj.data.shape_keys if obj.type == "MESH" and obj.data is not None else None
        if keys is None:
            continue
        blocks = keys.key_blocks
        if root.get(KEY) and OPEN in blocks and HALF in blocks:
            found += [(blocks[HALF], "half"), (blocks[OPEN], "open")]
            continue
        for block in blocks[1:]:
            if OPENS.search(block.name) and not CLOSES.search(block.name):
                found.append((block, "open"))
            elif CLOSES.search(block.name) and not OPENS.search(block.name):
                found.append((block, "closed"))
    return found


def opens(root):
    return bool(controls(root))


def values(root, amount):
    """[(shape key block, value)] that show the thing this far open, 0 to 1."""
    amount = min(1.0, max(0.0, float(amount)))
    found = []
    for block, does in controls(root):
        if does == "half":
            value = 2.0 * amount if amount < 0.5 else 2.0 - 2.0 * amount
        elif does == "open":
            value = max(0.0, 2.0 * amount - 1.0) if root.get(KEY) else amount
        else:
            value = 1.0 - amount
        found.append((block, value))
    return found


def amount(performers, name, time):
    """How far open the characters have this thing at a moment: the one who did something with it last says."""
    said = [value for value in (one.opened(name, time) for one in performers if getattr(one, "doll", None) is not None
                                and hasattr(one, "opened")) if value is not None]
    return said[-1] if said else None


def play(preview, performers, time):
    """Shows every thing that opens as far open as it is at this moment. Returns whether one changed."""
    changed = False
    for root in preview.scene.objects:
        if "assetloom_thing" in root.keys() and opens(root):
            value = amount(performers, root.name, time)
            changed = set_open(root, root.get(BUILT, 0.0) if value is None else value) or changed
    return changed


def keyed(scene, performers, first, last, fps):
    """For the saved copy: the shapes of a thing that opens get a key at every frame. Returns what undoes that."""
    roots = [root for root in scene.objects if "assetloom_thing" in root.keys() and opens(root)
             and any(amount(performers, root.name, index / fps) is not None for index in (0, last - first))]
    blocks = []
    for root in roots:
        for index in range(last - first + 1):
            for block, value in values(root, amount(performers, root.name, index / fps) or 0.0):
                block.value = value
                block.keyframe_insert("value", frame=first + index)
                if block not in blocks:
                    blocks.append(block)

    def undo():
        for keys in {block.id_data for block in blocks}:
            action = keys.animation_data.action if keys.animation_data else None
            keys.animation_data_clear()
            if action is not None and action.users == 0:
                bpy.data.actions.remove(action)
        for root in roots:
            set_open(root, root.get(BUILT, 0.0))
    return undo


def set_open(root, amount):
    """Shows it this far open. Returns whether anything changed."""
    changed = False
    for block, value in values(root, amount):
        if abs(block.value - value) > 1e-5:
            block.value, changed = value, True
    return changed
