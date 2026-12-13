"""Model thumbnails without Blender.

Loads the mesh with trimesh and draws it with a small painter's-algorithm
renderer (Pillow polygons, sorted back to front, flat shaded with a key and a
fill light). Good enough for a 256 px tile and needs no GPU or OpenGL context,
so it can run in background threads while the user browses.

Formats: glTF/GLB, OBJ, STL, PLY, OFF, 3MF (whatever trimesh reads). FBX and
.blend still need Blender (Tools > Render thumbnails).
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

PREVIEWABLE = {".glb", ".gltf", ".obj", ".stl", ".ply", ".off", ".3mf"}
MAX_FACES = 60000


def can_preview(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in PREVIEWABLE


def _mesh_colors(mesh) -> np.ndarray:
    """One RGB colour per face, from vertex colours, a texture or the material."""
    n = len(mesh.faces)
    default = np.tile(np.array([[190, 190, 195]], np.float32), (n, 1))
    vis = getattr(mesh, "visual", None)
    if vis is None:
        return default
    try:
        if vis.kind == "texture":
            mat = getattr(vis, "material", None)
            img = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
            uv = getattr(vis, "uv", None)
            if img is not None and uv is not None and len(uv) == len(mesh.vertices):
                im = np.asarray(img.convert("RGB").resize((256, 256)), np.float32)
                fuv = uv[mesh.faces].mean(axis=1) % 1.0
                xs = np.clip((fuv[:, 0] * 255).astype(int), 0, 255)
                ys = np.clip(((1 - fuv[:, 1]) * 255).astype(int), 0, 255)
                return im[ys, xs]
            base = getattr(mat, "baseColorFactor", None)
            if base is None:
                base = getattr(mat, "diffuse", None)
            if base is not None:
                c = np.asarray(base, np.float32)[:3]
                if c.max() <= 1.0:
                    c = c * 255
                return np.tile(c[None], (n, 1))
        if vis.kind in ("vertex", "face"):
            fc = np.asarray(vis.face_colors, np.float32)[:, :3]
            if len(fc) == n:
                return fc
    except Exception:
        pass
    return default


def _gather(path: str):
    import trimesh

    loaded = trimesh.load(path, force="scene", process=False)
    verts, faces, cols = [], [], []
    offset = 0
    geoms = loaded.dump(concatenate=False) if hasattr(loaded, "dump") else [loaded]
    for g in geoms:
        if not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        v = np.asarray(g.vertices, np.float32)
        f = np.asarray(g.faces, np.int64)
        verts.append(v)
        faces.append(f + offset)
        cols.append(_mesh_colors(g))
        offset += len(v)
    if not verts:
        return None
    return np.concatenate(verts), np.concatenate(faces), np.concatenate(cols)


def render(path: str, size: int = 256, bg=(40, 40, 40)) -> Image.Image | None:
    data = _gather(path)
    if data is None:
        return None
    v, f, col = data
    if len(f) > MAX_FACES:     # a thumbnail does not need every triangle
        keep = np.random.default_rng(0).choice(len(f), MAX_FACES, replace=False)
        f, col = f[keep], col[keep]
    lo, hi = v.min(0), v.max(0)
    center = (lo + hi) / 2
    radius = float(np.linalg.norm(hi - lo)) / 2 or 1.0
    p = (v - center) / radius

    # 3/4 view: turn 35 degrees around Y, tilt 22 degrees down
    ay, ax = np.radians(-35), np.radians(22)
    ry = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]], np.float32)
    rx = np.array([[1, 0, 0], [0, np.cos(ax), -np.sin(ax)], [0, np.sin(ax), np.cos(ax)]], np.float32)
    p = p @ ry.T @ rx.T

    tri = p[f]                                         # (n, 3, 3)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
    # two-sided lighting: many downloaded models have flipped faces
    key = np.array([0.45, 0.65, 0.62], np.float32)
    key /= np.linalg.norm(key)
    fill = np.array([-0.6, 0.2, 0.4], np.float32)
    fill /= np.linalg.norm(fill)
    shade = 0.28 + 0.62 * np.abs(nrm @ key) + 0.18 * np.clip(nrm @ fill, 0, 1)
    rgb = np.clip(col * shade[:, None], 0, 255).astype(np.uint8)

    ss = 2                                             # supersample, then shrink
    S = size * ss
    scale = S * 0.42
    xy = tri[:, :, :2] * np.array([scale, -scale], np.float32) + S / 2
    depth = tri[:, :, 2].mean(axis=1)
    order = np.argsort(depth)                          # far (negative z) first

    img = Image.new("RGB", (S, S), bg)
    # soft ground shadow
    sh = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sh).ellipse((S * 0.22, S * 0.80, S * 0.78, S * 0.90), fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.03))
    img.paste((18, 18, 18), (0, 0), sh)
    draw = ImageDraw.Draw(img)
    for i in order:
        pts = xy[i]
        c = tuple(int(x) for x in rgb[i])
        draw.polygon([(pts[0, 0], pts[0, 1]), (pts[1, 0], pts[1, 1]), (pts[2, 0], pts[2, 1])],
                     fill=c, outline=c)
    return img.resize((size, size), Image.LANCZOS)


def preview_for(row, size: int = 256) -> Image.Image | None:
    """Render the first previewable file of a model asset."""
    files = [row.primary_path] + list(row.files)
    for fpath in files:
        if can_preview(fpath) and os.path.isfile(fpath):
            try:
                return render(fpath, size)
            except Exception:
                continue
    return None
