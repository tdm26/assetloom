"""Worlds that AssetLoom builds itself, around the character and at its size: a street, a park, a room, a court.

Everything is measured in metres for somebody 1.72 m tall and then made as much bigger or smaller as the character
is: a door is 2.03 m high, a seat 0.45 m, a kerb 0.15 m, a storey 3 m. The character stands at the middle (0, 0), on
the ground at height 0, and looks along -Y like the animations of DAZ.

Each colour is one object, so AssetLoom's own picture shows it too (that takes the colour of the first material)."""
from __future__ import annotations

import json
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

WORLDS = {"street": "City street", "park": "Park", "room": "Living room", "court": "Basketball court"}
KEY = "assetloom_world"
TABLES = "assetloom_tables"                 # the same for the tables they stand at
SEATS = "assetloom_seats"                   # on a world: what can be sat on in it, as json
PERSON = 1.72

COLOURS = {
    "asphalt": (0.10, 0.10, 0.11), "paving": (0.52, 0.51, 0.49), "kerb": (0.40, 0.40, 0.39), "line": (0.90, 0.89, 0.84),
    "brick": (0.47, 0.25, 0.19), "plaster": (0.72, 0.68, 0.60), "concrete": (0.56, 0.56, 0.55), "stone": (0.38, 0.36, 0.34),
    "glass": (0.24, 0.36, 0.44), "door": (0.20, 0.13, 0.09), "door leaf": (0.36, 0.23, 0.14), "metal": (0.16, 0.17, 0.18), "lamp": (0.98, 0.93, 0.74),
    "wood": (0.44, 0.29, 0.17), "dark wood": (0.25, 0.16, 0.10), "grass": (0.20, 0.36, 0.14), "gravel": (0.60, 0.55, 0.45),
    "leaves": (0.14, 0.30, 0.11), "bark": (0.24, 0.17, 0.11), "water": (0.14, 0.30, 0.40), "wall": (0.84, 0.82, 0.76),
    "floor": (0.50, 0.36, 0.22), "fabric": (0.30, 0.36, 0.44), "rug": (0.50, 0.20, 0.18), "white": (0.92, 0.92, 0.90),
    "court": (0.20, 0.34, 0.50), "key": (0.62, 0.25, 0.17), "rim": (0.85, 0.30, 0.10), "hedge": (0.11, 0.24, 0.10),
}


class Kit:
    """Boxes, posts and balls, collected by colour."""

    def __init__(self, size):
        self.size, self.parts = size, {}
        self.tables = []
        self.seats = []                         # what can be sat on, as animation_things.shape tells it of a thing

    def seat(self, name, at, front, deep, high, wide):
        """Something to sit on: its middle, the angle to its front, how far it reaches there, how high its seat is."""
        size = self.size
        self.seats.append({"name": name, "mid": [at[0] * size, at[1] * size], "front": front, "deep": deep * size,
                           "seat": high * size, "size": [wide[0] * size, wide[1] * size], "floor": 0.0})

    def table(self, name, low, high, top):
        """Something to sit at, from one corner to the other, and how high its top is."""
        self.tables.append({"name": name, "mid": [(a + b) / 2 * self.size for a, b in zip(low, high)],
                            "size": [(b - a) * self.size for a, b in zip(low, high)], "high": top * self.size})

    def _mesh(self, colour):
        if colour not in self.parts:
            self.parts[colour] = bmesh.new()
        return self.parts[colour]

    def box(self, colour, low, high):
        """From one corner to the other, in metres."""
        low, high = Vector(low) * self.size, Vector(high) * self.size
        made = bmesh.ops.create_cube(self._mesh(colour), size=1.0)
        middle, wide = (low + high) / 2, high - low
        bmesh.ops.transform(self._mesh(colour), verts=made["verts"],
                            matrix=Matrix.Translation(middle) @ Matrix.Diagonal((abs(wide.x), abs(wide.y), abs(wide.z), 1.0)))
        self._sharp(colour, made["verts"])

    def _sharp(self, colour, verts):
        """Every side gets corners of its own, so that it is lit as flat as it is."""
        bmesh.ops.split_edges(self._mesh(colour), edges=list({edge for vert in verts for edge in vert.link_edges}))

    def post(self, colour, at, radius, height, sides=10, top=None):
        """Stands at `at` (its foot). `top`: the radius up there, for a cone."""
        made = bmesh.ops.create_cone(self._mesh(colour), cap_ends=True, segments=sides, radius1=radius * self.size,
                                     radius2=(radius if top is None else top) * self.size, depth=height * self.size)
        bmesh.ops.transform(self._mesh(colour), verts=made["verts"],
                            matrix=Matrix.Translation(Vector(at) * self.size + Vector((0, 0, height * self.size / 2))))

    def ball(self, colour, at, radius, squash=1.0):
        made = bmesh.ops.create_icosphere(self._mesh(colour), subdivisions=2, radius=radius * self.size)
        bmesh.ops.transform(self._mesh(colour), verts=made["verts"],
                            matrix=Matrix.Translation(Vector(at) * self.size) @ Matrix.Diagonal((1.0, 1.0, squash, 1.0)))

    def ring(self, colour, at, radius, thick, parts=24, flat=True, keep=None):
        """A circle of small boxes: a line on the ground, or a rim. `keep`: which of them, by where they are."""
        for k in range(parts):
            a, b = math.tau * k / parts, math.tau * (k + 1) / parts
            p, q = Vector((math.cos(a), math.sin(a), 0)) * radius, Vector((math.cos(b), math.sin(b), 0)) * radius
            mid, along = (p + q) / 2 + Vector(at), (q - p)
            if keep is not None and not keep(mid):
                continue
            made = bmesh.ops.create_cube(self._mesh(colour), size=1.0)
            high = 0.004 if flat else thick
            matrix = (Matrix.Translation(mid * self.size) @ Matrix.Rotation(math.atan2(along.y, along.x), 4, "Z")
                      @ Matrix.Diagonal((along.length * 1.05 * self.size, thick * self.size, high * self.size, 1.0)))
            bmesh.ops.transform(self._mesh(colour), verts=made["verts"], matrix=matrix)
            self._sharp(colour, made["verts"])

    def objects(self, name):
        made = []
        for colour, form in self.parts.items():
            mesh = bpy.data.meshes.new(f"{name} {colour}")
            form.to_mesh(mesh)
            form.free()
            material = bpy.data.materials.new(f"{name} {colour}")
            material.diffuse_color = (*COLOURS[colour], 1.0)
            material.use_nodes = True
            shader = material.node_tree.nodes.get("Principled BSDF")
            if shader is not None:
                shader.inputs["Base Color"].default_value = (*COLOURS[colour], 1.0)
                shader.inputs["Roughness"].default_value = 0.15 if colour in ("glass", "water") else 0.8
            mesh.materials.append(material)
            made.append(bpy.data.objects.new(f"{name} {colour}", mesh))
        return made


def _bench(kit, x, y, along_y=True, seat="wood"):
    """1.6 m long, the seat 0.45 m high, the back to 0.85 m. It looks towards +X (or +Y)."""
    def put(colour, low, high):
        if not along_y:
            low, high = (low[1], low[0], low[2]), (high[1], high[0], high[2])
        kit.box(colour, (x + low[0], y + low[1], low[2]), (x + high[0], y + high[1], high[2]))
    put(seat, (-0.22, -0.8, 0.41), (0.22, 0.8, 0.45))
    put(seat, (-0.26, -0.8, 0.50), (-0.22, 0.8, 0.85))
    for side in (-0.7, 0.7):
        put("metal", (-0.24, side - 0.03, 0.0), (0.20, side + 0.03, 0.41))
    kit.seat("bench", (x, y), 0.0 if along_y else math.pi / 2, 0.24, 0.45, (0.48, 1.6) if along_y else (1.6, 0.48))


def _lamp(kit, x, y, height=5.5, reach=1.2):
    kit.post("metal", (x, y, 0), 0.07, height, top=0.05)
    kit.box("metal", (min(x, x + reach), y - 0.04, height - 0.08), (max(x, x + reach), y + 0.04, height))
    kit.box("lamp", (x + reach - 0.25 * (1 if reach > 0 else -1), y - 0.12, height - 0.16), (x + reach, y + 0.12, height - 0.08))


def _tree(kit, x, y, high=7.0, wide=2.4, rng=None):
    rng = rng or random
    kit.post("bark", (x, y, 0), 0.22, high * 0.45, sides=8, top=0.14)
    kit.ball("leaves", (x, y, high * 0.68), wide, 0.85)
    kit.ball("leaves", (x + rng.uniform(-0.8, 0.8), y + rng.uniform(-0.8, 0.8), high * 0.85), wide * 0.65)


def _house(kit, rng, x_front, y_from, y_to, deep, towards):
    """A house front at x_front that looks towards +X (towards = 1) or -X, from y_from to y_to. Storeys of 3 m, a door of
    2.03 m by 0.95 m, windows 1.2 m wide from 0.9 m up."""
    storeys = rng.randint(3, 6)
    colour = rng.choice(("brick", "plaster", "concrete", "stone"))
    back = x_front - towards * deep
    kit.box(colour, (min(x_front, back), y_from, 0), (max(x_front, back), y_to, storeys * 3.0 + 0.6))
    out = x_front + towards * 0.03

    def flat(what, y_low, y_high, z_low, z_high):
        kit.box(what, (min(x_front, out), y_low, z_low), (max(x_front, out), y_high, z_high))
    door = rng.uniform(y_from + 1.2, y_to - 2.2)
    flat("door", door, door + 0.95, 0.0, 2.03)
    flat("stone", door - 0.12, door + 1.07, 2.03, 2.18)
    width = y_to - y_from
    count = max(1, int((width - 1.0) / 2.4))
    for floor in range(storeys):
        for k in range(count):
            y = y_from + (width - count * 2.4) / 2 + k * 2.4 + 0.6
            if floor == 0 and door - 1.4 < y < door + 1.1:
                continue
            low = 0.9 if floor else 0.7
            flat("glass", y, y + 1.2, floor * 3.0 + low, floor * 3.0 + 2.4)


def street(kit, rng):
    """A pavement 3 m wide under the feet, a kerb of 0.15 m, a road of two lanes of 3.5 m, houses on both sides."""
    long = 60.0
    kit.box("paving", (-1.5, -long, -0.15), (1.5, long, 0.0))
    kit.box("kerb", (1.5, -long, -0.15), (1.65, long, 0.0))
    kit.box("asphalt", (1.65, -long, -0.40), (8.65, long, -0.15))
    kit.box("kerb", (8.65, -long, -0.15), (8.80, long, 0.0))
    kit.box("paving", (8.80, -long, -0.15), (11.8, long, 0.0))
    for k in range(int(-long / 9), int(long / 9) + 1):          # the middle line: 3 m long, 6 m apart
        kit.box("line", (5.09, k * 9.0, -0.15), (5.21, k * 9.0 + 3.0, -0.145))
    for x in (1.95, 8.35):
        kit.box("line", (x - 0.06, -long, -0.15), (x + 0.06, long, -0.145))
    for k in range(8):                                          # a crossing, 12 m ahead
        kit.box("line", (2.0 + k * 0.8, -14.0, -0.15), (2.45 + k * 0.8, -11.0, -0.144))
    for x_front, towards in ((-1.5, 1), (11.8, -1)):
        y = -long
        while y < long - 6.0:
            wide = rng.uniform(8.0, 14.0)
            _house(kit, rng, x_front, y, min(long, y + wide), rng.uniform(9.0, 13.0), towards)
            y += wide
    for k in range(-2, 3):
        _lamp(kit, 1.3, k * 22.0 + 6.0, reach=1.6)
        _lamp(kit, 9.0, k * 22.0 - 5.0, reach=-1.6)
        kit.box("dark wood", (0.75, k * 22.0 - 3.9, 0.0), (1.35, k * 22.0 - 2.9, 0.12))      # a tree in its bed
        _tree(kit, 1.05, k * 22.0 - 3.4, 6.0, 1.7, rng)
    _bench(kit, -1.15, -6.0)
    _bench(kit, -1.15, 9.0)
    kit.post("metal", (1.2, -8.0, 0), 0.22, 0.9, sides=12)       # a bin
    kit.post("rim", (1.25, 3.0, 0), 0.11, 0.6, sides=8)           # a hydrant
    kit.ball("rim", (1.25, 3.0, 0.62), 0.12)


def park(kit, rng):
    """A gravel path 2.4 m wide under the feet, lawn, trees of 6 to 9 m, benches, lamps of 4 m, a pond."""
    wide = 45.0
    kit.box("grass", (-wide, -wide, -0.12), (wide, wide, -0.02))
    kit.box("gravel", (-1.2, -wide, -0.10), (1.2, wide, 0.0))
    kit.box("gravel", (-wide, -9.2, -0.10), (wide, -6.8, 0.0))    # a path that crosses, 8 m ahead
    for side in (-1.26, 1.2):
        kit.box("stone", (side, -wide, -0.10), (side + 0.06, wide, 0.03))
    kit.post("water", (11.0, 6.0, -0.04), 6.0, 0.03, sides=28)
    kit.ring("stone", (11.0, 6.0, 0.02), 6.1, 0.25, parts=28, flat=False)
    placed = []
    while len(placed) < 26:
        x, y = rng.uniform(-wide + 3, wide - 3), rng.uniform(-wide + 3, wide - 3)
        if abs(x) < 3.2 or -11.5 < y < -4.5 or math.hypot(x - 11.0, y - 6.0) < 8.0 or any(math.hypot(x - a, y - b) < 4.5 for a, b in placed):
            continue
        placed.append((x, y))
        _tree(kit, x, y, rng.uniform(6.0, 9.0), rng.uniform(2.0, 3.0), rng)
    for k in range(-2, 3):
        _bench(kit, -1.75, k * 14.0 + 3.0)
        _lamp(kit, 1.55, k * 14.0 - 4.0, height=4.0, reach=-0.5)
    for y in (-30.0, -18.0, 14.0, 26.0):
        kit.box("hedge", (-3.2, y, -0.02), (-2.5, y + 6.0, 0.95))
    kit.post("metal", (1.6, 2.2, 0), 0.2, 0.85, sides=12)


def room(kit, rng):
    """A living room of 6 m by 5 m, walls 2.5 m high on three sides and open towards the viewer. A door of 2.03 m by
    0.82 m, a window from 0.9 m up, a sofa with its seat at 0.42 m, a table of 0.75 m with chairs of 0.45 m."""
    kit.box("floor", (-3.0, -2.5, -0.10), (3.0, 2.5, 0.0))
    kit.box("wall", (-3.12, -2.5, 0.0), (-3.0, 2.62, 2.5))        # left
    kit.box("wall", (3.0, -2.5, 0.0), (3.12, -1.6, 2.5))          # right, with the doorway
    kit.box("wall", (3.0, -0.78, 0.0), (3.12, 2.62, 2.5))
    kit.box("wall", (3.0, -1.6, 2.03), (3.12, -0.78, 2.5))
    kit.box("floor", (3.0, -2.5, -0.10), (5.4, 0.6, 0.0))         # the hall behind it
    kit.box("wall", (5.4, -2.5, 0.0), (5.52, 0.6, 2.5))
    kit.box("wall", (-3.0, 2.5, 0.0), (3.0, 2.62, 2.5))           # back
    for low, high in (((-2.99, -2.5, 0.0), (-2.97, 2.5, 0.09)), ((2.97, -2.5, 0.0), (2.99, -1.68, 0.09)), ((2.97, -0.70, 0.0), (2.99, 2.5, 0.09)), ((-3.0, 2.47, 0.0), (3.0, 2.49, 0.09))):
        kit.box("white", low, high)                               # skirting
    kit.box("door leaf", (3.0, -1.595, 0.008), (3.04, -0.785, 2.025))       # opens, see animation_doors
    kit.box("door leaf", (2.95, -0.90, 0.99), (3.0, -0.88, 1.01))           # its handle, at 1 m, on both sides
    kit.box("door leaf", (2.94, -1.00, 0.985), (2.96, -0.88, 1.015))
    kit.box("door leaf", (3.04, -0.90, 0.99), (3.09, -0.88, 1.01))
    kit.box("door leaf", (3.08, -1.00, 0.985), (3.10, -0.88, 1.015))
    kit.box("white", (2.95, -1.68, 0.0), (3.0, -1.6, 2.11))
    kit.box("white", (2.95, -0.78, 0.0), (3.0, -0.70, 2.11))
    kit.box("white", (2.95, -1.68, 2.03), (3.0, -0.70, 2.11))
    kit.box("glass", (-1.6, 2.46, 0.9), (0.2, 2.5, 2.1))
    kit.box("white", (-1.7, 2.44, 0.82), (0.3, 2.5, 0.9))
    kit.box("white", (-0.73, 2.45, 0.9), (-0.67, 2.5, 2.1))
    # the sofa, 2 m wide, looks towards +X from the left wall
    kit.box("fabric", (-2.95, -0.4, 0.0), (-2.05, 1.6, 0.42))
    kit.box("fabric", (-2.95, -0.4, 0.42), (-2.70, 1.6, 0.85))
    kit.box("fabric", (-2.95, -0.62, 0.0), (-2.05, -0.4, 0.62))
    kit.box("fabric", (-2.95, 1.6, 0.0), (-2.05, 1.82, 0.62))
    kit.seat("sofa", (-2.5, 0.6), 0.0, 0.45, 0.42, (0.9, 2.0))
    kit.box("rug", (-1.9, -0.6, 0.0), (0.3, 1.8, 0.012))
    kit.box("dark wood", (-1.5, 0.2, 0.38), (-0.5, 1.0, 0.42))    # the low table
    for x, y in ((-1.45, 0.25), (-0.55, 0.25), (-1.45, 0.95), (-0.55, 0.95)):
        kit.post("dark wood", (x, y, 0), 0.025, 0.38, sides=6)
    kit.box("wood", (1.0, 0.9, 0.71), (2.4, 1.8, 0.75))           # the table
    kit.table("table", (1.0, 0.9), (2.4, 1.8), 0.75)
    for x, y in ((1.06, 0.96), (2.34, 0.96), (1.06, 1.74), (2.34, 1.74)):
        kit.box("wood", (x - 0.03, y - 0.03, 0.0), (x + 0.03, y + 0.03, 0.71))
    for x, back in ((1.35, -1), (2.05, -1)):                      # two chairs on this side of the table, pulled out to sit down
        kit.box("wood", (x - 0.21, -0.10, 0.41), (x + 0.21, 0.32, 0.45))
        kit.box("wood", (x - 0.21, -0.10, 0.45), (x + 0.21, -0.06, 0.90))
        kit.seat("chair", (x, 0.11), math.pi / 2, 0.21, 0.45, (0.42, 0.42))
        for dx, dy in ((-0.19, -0.08), (0.19, -0.08), (-0.19, 0.30), (0.19, 0.30)):
            kit.box("wood", (x + dx - 0.02, dy - 0.02, 0.0), (x + dx + 0.02, dy + 0.02, 0.41))
    kit.box("dark wood", (0.9, 2.2, 0.0), (2.7, 2.5, 2.0))        # shelves, 2 m high
    for shelf in range(1, 6):
        kit.box("wall", (0.94, 2.18, shelf * 0.36 - 0.14), (2.66, 2.21, shelf * 0.36 + 0.14))
    kit.post("metal", (-2.6, 2.1, 0), 0.02, 1.6, sides=6)         # a lamp, 1.6 m to its shade
    kit.post("lamp", (-2.6, 2.1, 1.45), 0.22, 0.3, sides=12, top=0.14)
    kit.post("metal", (-2.6, 2.1, 0), 0.16, 0.02, sides=12)


def court(kit, rng):
    """A basketball court of 28 m by 15 m, its rims 3.05 m up, boards of 1.8 m by 1.05 m, lines 5 cm wide."""
    kit.box("asphalt", (-10.5, -17.0, -0.10), (10.5, 17.0, -0.004))
    kit.box("court", (-7.5, -14.0, -0.10), (7.5, 14.0, 0.0))

    def line(x1, y1, x2, y2):
        kit.box("line", (min(x1, x2) - 0.025, min(y1, y2) - 0.025, 0.0), (max(x1, x2) + 0.025, max(y1, y2) + 0.025, 0.004))
    for x1, y1, x2, y2 in ((-7.5, -14, 7.5, -14), (-7.5, 14, 7.5, 14), (-7.5, -14, -7.5, 14), (7.5, -14, 7.5, 14), (-7.5, 0, 7.5, 0)):
        line(x1, y1, x2, y2)
    kit.ring("line", (0, 0, 0.002), 1.8, 0.05, parts=32)
    for end in (-1, 1):
        base = end * 14.0
        kit.box("key", (-2.45, min(base, base - end * 5.8), 0.0), (2.45, max(base, base - end * 5.8), 0.003))
        line(-2.45, base, -2.45, base - end * 5.8)
        line(2.45, base, 2.45, base - end * 5.8)
        line(-2.45, base - end * 5.8, 2.45, base - end * 5.8)
        kit.ring("line", (0, base - end * 5.8, 0.002), 1.8, 0.05, parts=32)
        kit.ring("line", (0, base - end * 1.575, 0.002), 6.75, 0.05, parts=48,       # the three-point line
                 keep=lambda mid: abs(mid.x) < 7.4 and abs(mid.y) < 13.95)
        kit.post("metal", (0, base + end * 1.0, 0), 0.09, 3.6, sides=10)
        kit.box("metal", (-0.06, min(base + end * 1.0, base - end * 1.2), 3.30), (0.06, max(base + end * 1.0, base - end * 1.2), 3.42))
        kit.box("white", (-0.9, base - end * 1.2 - 0.025, 2.90), (0.9, base - end * 1.2 + 0.025, 3.95))
        kit.ring("rim", (0, base - end * 1.2 - end * 0.38, 3.05), 0.225, 0.02, parts=16, flat=False)
    for x in (-9.3, 9.3):
        _bench(kit, x, -5.0)
        _bench(kit, x, 5.0)
    for x, y in ((-10.4, -16.9), (10.4, -16.9), (-10.4, 16.9), (10.4, 16.9), (-10.4, 0), (10.4, 0)):
        _lamp(kit, x, y, height=8.0, reach=1.5 if x < 0 else -1.5)


_BUILD = {"street": street, "park": park, "room": room, "court": court}


def build(key, scene, height=PERSON, at=(0.0, 0.0), name=None):
    """Puts the world into the scene, under one object to move it by. `height`: how tall the character is."""
    if key not in _BUILD:
        raise ValueError("There is no such world.")
    size = min(1.6, max(0.4, float(height) / PERSON))
    kit = Kit(size)
    _BUILD[key](kit, random.Random(7))          # the same houses and trees every time
    taken = {obj.name for obj in bpy.data.objects}
    name = wanted = name or WORLDS[key]
    number = 2
    while name in taken:
        name, number = f"{wanted} {number}", number + 1
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.1
    root["assetloom_thing"] = wanted
    root[KEY] = key
    root[SEATS] = json.dumps(kit.seats)
    root[TABLES] = json.dumps(kit.tables)
    scene.collection.objects.link(root)
    for obj in kit.objects(name):
        scene.collection.objects.link(obj)
        obj.parent = root
    root.location.x, root.location.y = float(at[0]), float(at[1])
    return root
