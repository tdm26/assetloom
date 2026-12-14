"""Create simple models: primitives, heightmap reliefs and image cards.

Models are written as Wavefront OBJ + MTL with UVs and normals, with their
textures copied into a ``textures/`` subfolder, so AssetLoom picks them up as a
self-contained model asset that imports cleanly into Blender and DAZ Studio.
(DAZ Studio imports OBJ via File > Import; units are metres, Y up.)
"""
from __future__ import annotations

import math
import os
import shutil

import numpy as np
from PIL import Image

PRIMITIVES = ("plane", "cube", "rounded cube", "sphere", "cylinder", "cone", "torus", "figure")

# A neutral, genderless mannequin made of overlapping ellipsoids (Y up, 1.8 units
# tall). Used to preview skin, cloth and DAZ shaders on a body shape instead of
# a ball. (centre xyz, radii xyz)
FIGURE_PARTS = [
    ((0, 1.66, 0), (0.095, 0.12, 0.105)),        # head
    ((0, 1.50, 0), (0.05, 0.07, 0.05)),          # neck
    ((0, 1.30, 0), (0.19, 0.17, 0.11)),          # chest
    ((0, 1.08, 0), (0.15, 0.13, 0.095)),         # waist
    ((0, 0.93, 0), (0.175, 0.10, 0.11)),         # hips
    ((-0.215, 1.38, 0), (0.07, 0.065, 0.065)),   # shoulders
    ((0.215, 1.38, 0), (0.07, 0.065, 0.065)),
    ((-0.25, 1.20, 0), (0.05, 0.15, 0.05)),      # upper arms
    ((0.25, 1.20, 0), (0.05, 0.15, 0.05)),
    ((-0.27, 0.92, 0.02), (0.04, 0.14, 0.04)),   # forearms
    ((0.27, 0.92, 0.02), (0.04, 0.14, 0.04)),
    ((-0.28, 0.74, 0.03), (0.035, 0.06, 0.025)), # hands
    ((0.28, 0.74, 0.03), (0.035, 0.06, 0.025)),
    ((-0.095, 0.66, 0), (0.08, 0.22, 0.08)),     # thighs
    ((0.095, 0.66, 0), (0.08, 0.22, 0.08)),
    ((-0.095, 0.27, 0), (0.055, 0.21, 0.055)),   # shins
    ((0.095, 0.27, 0), (0.055, 0.21, 0.055)),
    ((-0.095, 0.035, 0.05), (0.045, 0.035, 0.11)),  # feet
    ((0.095, 0.035, 0.05), (0.045, 0.035, 0.11)),
]


def figure(height: float = 2.0, detail: int = 32) -> Mesh:
    m = Mesh()
    k = height / 1.8
    for (cx, cy, cz), (rx, ry, rz) in FIGURE_PARTS:
        uvs = max(rx, ry, rz) * 4         # keep texture scale similar across parts

        def fn(u, v, cx=cx, cy=cy, cz=cz, rx=rx, ry=ry, rz=rz):
            th, ph = u * 2 * math.pi, (1 - v) * math.pi
            d = (math.sin(ph) * math.sin(th), math.cos(ph), math.sin(ph) * math.cos(th))
            p = ((cx + d[0] * rx) * k, (cy - 0.9 + d[1] * ry) * k, (cz + d[2] * rz) * k)
            return p, (d[0] / rx, d[1] / ry, d[2] / rz)
        start = len(m.vt)
        _grid(m, fn, detail, max(8, detail // 2))
        for i in range(start, len(m.vt)):
            u, v = m.vt[i]
            m.vt[i] = (u * uvs * 2, v * uvs)
    return m


class Mesh:
    def __init__(self):
        self.v: list[tuple[float, float, float]] = []
        self.vt: list[tuple[float, float]] = []
        self.vn: list[tuple[float, float, float]] = []
        self.f: list[list[tuple[int, int, int]]] = []   # 1-based (v, vt, vn) per corner

    def add_v(self, p, uv, n) -> int:
        self.v.append(tuple(float(x) for x in p))
        self.vt.append((float(uv[0]), float(uv[1])))
        ln = math.sqrt(sum(c * c for c in n)) or 1.0
        self.vn.append(tuple(float(c) / ln for c in n))
        return len(self.v)

    def quad(self, a, b, c, d):
        self.f.append([(i, i, i) for i in (a, b, c, d)])

    def tri(self, a, b, c):
        self.f.append([(i, i, i) for i in (a, b, c)])

    def bounds(self):
        a = np.array(self.v)
        return a.min(0), a.max(0)

    def arrays(self):
        """Triangulated numpy arrays for the 3D viewer: positions, normals, uvs, indices."""
        pos = np.array(self.v, np.float32)
        nor = np.array(self.vn, np.float32)
        uv = np.array(self.vt, np.float32)
        idx = []
        for face in self.f:
            ids = [c[0] - 1 for c in face]
            for i in range(1, len(ids) - 1):
                idx += [ids[0], ids[i], ids[i + 1]]
        return pos, nor, uv, np.array(idx, np.uint32)


# ------------------------------------------------------------------ primitives
def _grid(m: Mesh, fn, nu: int, nv: int, wrap_u=False):
    """Parametric surface: fn(u, v) -> (pos, normal); u, v in 0..1."""
    base = len(m.v)
    for j in range(nv + 1):
        for i in range(nu + 1):
            u, v = i / nu, j / nv
            p, n = fn(u, v)
            m.add_v(p, (u, v), n)
    row = nu + 1
    for j in range(nv):
        for i in range(nu):
            a = base + j * row + i + 1
            m.quad(a, a + 1, a + row + 1, a + row)


def _plane_fn(size):
    return lambda u, v: (((u - 0.5) * size, 0.0, (0.5 - v) * size), (0, 1, 0))


def cube(size=2.0, bevel=0.0, segments=8) -> Mesh:
    m = Mesh()
    h = size / 2
    faces = [((1, 0, 0), (0, 0, -1), (0, 1, 0)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
             ((0, 1, 0), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
             ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0))]
    segs = segments if bevel > 0 else 1
    for n, t, b in faces:
        n, t, b = map(np.array, (n, t, b))

        def fn(u, v, n=n, t=t, b=b):
            p = n * h + t * (u - 0.5) * size + b * (v - 0.5) * size
            if bevel > 0:   # rounded cube: push towards a rounded box
                inner = np.clip(p, -h + bevel, h - bevel)
                d = p - inner
                ln = np.linalg.norm(d)
                nn = d / ln if ln > 1e-9 else n
                return inner + nn * bevel, nn
            return p, n
        _grid(m, fn, segs, segs)
    return m


def sphere(radius=1.0, segments=48, rings=24) -> Mesh:
    m = Mesh()

    def fn(u, v):
        th, ph = u * 2 * math.pi, v * math.pi
        n = (math.sin(ph) * math.sin(th), math.cos(ph), math.sin(ph) * math.cos(th))
        return tuple(c * radius for c in n), n
    _grid(m, lambda u, v: fn(u, 1 - v), segments, rings)
    return m


def cylinder(radius=1.0, height=2.0, segments=48, cone=False) -> Mesh:
    m = Mesh()
    top_r = 0.0 if cone else radius
    slope = (radius - top_r) / height

    def side(u, v):
        th = u * 2 * math.pi
        r = radius + (top_r - radius) * v
        n = (math.sin(th), slope, math.cos(th))
        return (r * math.sin(th), (v - 0.5) * height, r * math.cos(th)), n
    _grid(m, side, segments, 1 if not cone else 8)
    for y, ny, r in ((height / 2, 1, top_r), (-height / 2, -1, radius)):
        if r <= 0:
            continue
        c = m.add_v((0, y, 0), (0.5, 0.5), (0, ny, 0))
        ring = []
        for i in range(segments):
            th = i / segments * 2 * math.pi
            ring.append(m.add_v((r * math.sin(th), y, r * math.cos(th)),
                                (0.5 + 0.5 * math.sin(th), 0.5 + 0.5 * math.cos(th)), (0, ny, 0)))
        for i in range(segments):
            a, b = ring[i], ring[(i + 1) % segments]
            m.tri(c, a, b) if ny > 0 else m.tri(c, b, a)
    return m


def torus(radius=1.0, tube=0.35, segments=64, sides=24) -> Mesh:
    m = Mesh()

    def fn(u, v):
        th, ph = u * 2 * math.pi, v * 2 * math.pi
        n = (math.cos(ph) * math.sin(th), math.sin(ph), math.cos(ph) * math.cos(th))
        c = (radius * math.sin(th), 0, radius * math.cos(th))
        return tuple(c[i] + n[i] * tube for i in range(3)), n
    _grid(m, fn, segments, sides)
    return m


def primitive(kind: str, size: float = 2.0, detail: int = 48) -> Mesh:
    if kind == "plane":
        m = Mesh()
        _grid(m, _plane_fn(size), max(1, detail // 8), max(1, detail // 8))
        return m
    if kind == "cube":
        return cube(size)
    if kind == "rounded cube":
        return cube(size, bevel=size * 0.12, segments=max(4, detail // 6))
    if kind == "sphere":
        return sphere(size / 2, detail, max(8, detail // 2))
    if kind == "cylinder":
        return cylinder(size / 2, size, detail)
    if kind == "cone":
        return cylinder(size / 2, size, detail, cone=True)
    if kind == "figure":
        return figure(size, max(16, detail // 2))
    if kind == "torus":
        return torus(size / 2 * 0.75, size / 2 * 0.25, detail, max(8, detail // 2))
    raise ValueError(kind)


# ------------------------------------------------------------------ from images
def heightmap_relief(image_path: str, width: float = 2.0, depth: float = 0.2,
                     resolution: int = 128, solid: bool = True) -> Mesh:
    """Displaced grid from an image's brightness (logos, terrain, bas-relief)."""
    img = Image.open(image_path).convert("L")
    aspect = img.height / img.width
    nu = resolution
    nv = max(2, int(resolution * aspect))
    h = np.asarray(img.resize((nu + 1, nv + 1), Image.BILINEAR), np.float32) / 255.0
    m = Mesh()
    sx, sz = width / nu, width * aspect / nv
    pos = lambda i, j: ((i * sx) - width / 2, float(h[j, i]) * depth,  # noqa: E731
                        (j * sz) - width * aspect / 2)
    for j in range(nv + 1):
        for i in range(nu + 1):
            dx = float(h[j, min(i + 1, nu)] - h[j, max(i - 1, 0)]) * depth / (2 * sx)
            dz = float(h[min(j + 1, nv), i] - h[max(j - 1, 0), i]) * depth / (2 * sz)
            m.add_v(pos(i, j), (i / nu, 1 - j / nv), (-dx, 1.0, -dz))
    row = nu + 1
    for j in range(nv):
        for i in range(nu):
            a = j * row + i + 1
            m.quad(a, a + row, a + row + 1, a + 1)
    if solid:   # flat bottom so it can be 3D printed or placed on a wall
        bl = m.add_v((-width / 2, -0.001, -width * aspect / 2), (0, 1), (0, -1, 0))
        br = m.add_v((width / 2, -0.001, -width * aspect / 2), (1, 1), (0, -1, 0))
        fr = m.add_v((width / 2, -0.001, width * aspect / 2), (1, 0), (0, -1, 0))
        fl = m.add_v((-width / 2, -0.001, width * aspect / 2), (0, 0), (0, -1, 0))
        m.quad(bl, br, fr, fl)
    return m


def image_card(image_path: str, height: float = 2.0) -> Mesh:
    """Upright plane with the image's aspect ratio (cut-outs, foliage, posters)."""
    img = Image.open(image_path)
    w = height * img.width / img.height
    m = Mesh()
    a = m.add_v((-w / 2, 0, 0), (0, 0), (0, 0, 1))
    b = m.add_v((w / 2, 0, 0), (1, 0), (0, 0, 1))
    c = m.add_v((w / 2, height, 0), (1, 1), (0, 0, 1))
    d = m.add_v((-w / 2, height, 0), (0, 1), (0, 0, 1))
    m.quad(a, b, c, d)
    return m


# ------------------------------------------------------------------ writing
MTL_KEYS = {"basecolor": "map_Kd", "roughness": "map_Pr", "metallic": "map_Pm",
            "normal": "map_Bump", "opacity": "map_d", "emission": "map_Ke", "height": "disp"}


def write_obj(mesh: Mesh, folder: str, name: str, maps: dict | None = None) -> str:
    """Write ``<folder>/<name>.obj`` + ``.mtl``; texture maps are copied into
    ``textures/`` and renamed ``<name>_<Map>`` so the asset stays self-contained."""
    os.makedirs(folder, exist_ok=True)
    maps = dict(maps or {})
    tex_rel = {}
    if maps:
        tdir = os.path.join(folder, "textures")
        os.makedirs(tdir, exist_ok=True)
        for kind, src in maps.items():
            if not src or not os.path.isfile(src):
                continue
            label = {"basecolor": "BaseColor", "ao": "AO"}.get(kind, kind.title())
            dst = os.path.join(tdir, "%s_%s%s" % (name, label, os.path.splitext(src)[1].lower()))
            if os.path.abspath(src) != os.path.abspath(dst):
                shutil.copy2(src, dst)
            tex_rel[kind] = "textures/" + os.path.basename(dst)
    obj = os.path.join(folder, name + ".obj")
    mtl = os.path.join(folder, name + ".mtl")
    with open(mtl, "w", encoding="utf-8") as fh:
        fh.write("# AssetLoom\nnewmtl %s\nKd 0.8 0.8 0.8\nKs 0.2 0.2 0.2\nNs 50\nillum 2\n" % name)
        for kind, rel in tex_rel.items():
            key = MTL_KEYS.get(kind)
            if key:
                fh.write("%s %s\n" % (key, rel))
    with open(obj, "w", encoding="utf-8") as fh:
        fh.write("# AssetLoom\nmtllib %s.mtl\no %s\n" % (name, name))
        fh.writelines("v %.6f %.6f %.6f\n" % p for p in mesh.v)
        fh.writelines("vt %.6f %.6f\n" % t for t in mesh.vt)
        fh.writelines("vn %.5f %.5f %.5f\n" % n for n in mesh.vn)
        fh.write("usemtl %s\ns 1\n" % name)
        for face in mesh.f:
            fh.write("f " + " ".join("%d/%d/%d" % c for c in face) + "\n")
    return obj
