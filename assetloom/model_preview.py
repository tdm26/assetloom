"""Model thumbnails without Blender.

Loads the mesh with trimesh and draws it with a small renderer in numpy: the
nearest triangle for each pixel, flat shaded with a key and a fill light, with
its texture. Good enough for a card and needs no GPU or OpenGL context, so it
can run in background threads while the user browses.

Formats: glTF/GLB, OBJ, STL, PLY, OFF, 3MF (whatever trimesh reads). A
.blend file shows the picture it holds, if it has one; the others and FBX need
Blender (Tools > Render thumbnails).
"""
from __future__ import annotations

import os
import struct
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .nearfiles import near_file

PREVIEWABLE = {".glb", ".gltf", ".obj", ".stl", ".ply", ".off", ".3mf"}


def can_preview(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in PREVIEWABLE


def _base_color(mat) -> np.ndarray | None:
    base = getattr(mat, "baseColorFactor", None)
    if base is None:
        base = getattr(mat, "diffuse", None)
    if base is None:
        return None
    c = np.asarray(base, np.float32)[:3]
    return c * 255 if c.max() <= 1.0 else c


def _mesh_look(mesh):
    """(one RGB colour per face, texture or None, the UVs of each corner or None)."""
    n = len(mesh.faces)
    color = np.tile(np.array([[190, 190, 195]], np.float32), (n, 1))
    vis = getattr(mesh, "visual", None)
    try:
        if vis is not None and vis.kind == "texture":
            mat = getattr(vis, "material", None)
            img = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
            uv = getattr(vis, "uv", None)
            if img is not None and uv is not None and len(uv) == len(mesh.vertices):
                tex = np.asarray(img.convert("RGB").resize((512, 512)), np.float32)
                return color, tex, np.nan_to_num(np.asarray(uv, np.float32))[mesh.faces]
            base = _base_color(mat)
            if base is not None:
                color[:] = base
        elif vis is not None and vis.kind in ("vertex", "face"):
            fc = np.asarray(vis.face_colors, np.float32)[:, :3]
            if len(fc) == n:
                color = fc
    except Exception:
        pass
    return color, None, None


def load_scene(path: str):
    """The model as a trimesh scene. An OBJ also gets the pictures that are near it, not where it says."""
    import trimesh

    if not path.lower().endswith(".obj"):
        return trimesh.load(path, force="scene", process=False)
    from trimesh.resolvers import FilePathResolver

    class Near(FilePathResolver):
        def get(self, name):
            found = near_file(os.path.dirname(os.path.abspath(path)), name)
            if not found:
                return super().get(name)
            with open(found, "rb") as fh:
                return fh.read()

    return trimesh.load(path, force="scene", process=False, resolver=Near(path))


def _gather(path: str):
    """(corners of every triangle (n, 3, 3), colour per triangle, texture number per triangle or -1,
    UVs per corner, the textures), or None when there is nothing to draw."""
    scene = load_scene(path)
    tris, cols, which, uvs, textures = [], [], [], [], []
    for node in scene.graph.nodes_geometry:     # not scene.dump(): its copies need scipy for coloured triangles
        place, name = scene.graph[node]
        g = scene.geometry.get(name)
        if g is None or not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        place = np.asarray(place, np.float64)
        points = np.asarray(g.vertices, np.float64) @ place[:3, :3].T + place[:3, 3]
        tri = points.astype(np.float32)[np.asarray(g.faces, np.int64)]
        color, tex, uv = _mesh_look(g)
        good = np.isfinite(tri).all(axis=(1, 2))        # a damaged file can have points that are no numbers
        tris.append(tri[good])
        cols.append(color[good])
        which.append(np.full(int(good.sum()), len(textures) if tex is not None else -1, np.int32))
        uvs.append(uv[good] if uv is not None else np.zeros((int(good.sum()), 3, 2), np.float32))
        if tex is not None:
            textures.append(tex)
    if not tris or not sum(map(len, tris)):
        return None
    return np.concatenate(tris), np.concatenate(cols), np.concatenate(which), np.concatenate(uvs), textures


def _nearest(xy, z, S: int):
    """For each of the S x S pixels: the number of the triangle nearest to the eye there, -1 for none."""
    depth = np.full(S * S, -np.inf, np.float32)
    face = np.full(S * S, -1, np.int64)
    lo = np.clip(np.floor(xy.min(1)), 0, S - 1).astype(np.int32)
    hi = np.clip(np.ceil(xy.max(1)), 0, S - 1).astype(np.int32)
    side = (hi - lo).max(1) + 1
    a, b, c = xy[:, 0], xy[:, 1], xy[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    flat = np.abs(area) < 1e-6
    box, below = 2, 0
    while below < S:                            # triangles of about the same size together
        ids = np.nonzero((side > below) & (side <= box) & ~flat)[0]
        gy, gx = (g.reshape(-1).astype(np.int32) for g in np.mgrid[0:box, 0:box])
        step = max(1, 3_000_000 // (box * box))
        for i in range(0, len(ids), step):
            t = ids[i:i + step]
            px, py = lo[t, 0, None] + gx, lo[t, 1, None] + gy
            wx, wy = px + 0.5, py + 0.5
            w1 = ((wx - a[t, 0, None]) * (c[t, 1] - a[t, 1])[:, None] - (wy - a[t, 1, None]) * (c[t, 0] - a[t, 0])[:, None]) / area[t, None]
            w2 = ((wy - a[t, 1, None]) * (b[t, 0] - a[t, 0])[:, None] - (wx - a[t, 0, None]) * (b[t, 1] - a[t, 1])[:, None]) / area[t, None]
            slack = 0.25 if box == 2 else 0.02      # tiny triangles between two pixels must not leave holes
            hit = (w1 >= -slack) & (w2 >= -slack) & (w1 + w2 <= 1 + slack) & (px < S) & (py < S)
            zz = (z[t, 0, None] + w1 * (z[t, 1] - z[t, 0])[:, None] + w2 * (z[t, 2] - z[t, 0])[:, None])[hit].astype(np.float32)
            at = (py * S + px)[hit]
            np.maximum.at(depth, at, zz)
            top = zz == depth[at]
            face[at[top]] = np.broadcast_to(t[:, None], hit.shape)[hit][top]
        below, box = box, box * 2
    return face


def render(path: str, size: int = 256, bg=(40, 40, 40)) -> Image.Image | None:
    data = _gather(path)
    if data is None:
        return None
    tri, col, which, uv, textures = data
    # 3/4 view: turn 35 degrees around Y, tilt 22 degrees down
    ay, ax = np.radians(-35), np.radians(22)
    ry = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]], np.float32)
    rx = np.array([[1, 0, 0], [0, np.cos(ax), -np.sin(ax)], [0, np.sin(ax), np.cos(ax)]], np.float32)
    corners = tri.reshape(-1, 3)
    tri = ((corners - (corners.min(0) + corners.max(0)) / 2) @ ry.T @ rx.T).reshape(-1, 3, 3)

    ss = 2                                             # supersample, then shrink
    S = size * ss
    lo, hi = tri[:, :, :2].min((0, 1)), tri[:, :, :2].max((0, 1))
    scale = S * 0.88 / max(float((hi - lo).max()), 1e-9)          # it fills the card, whatever its shape
    xy = (tri[:, :, :2] - (lo + hi) / 2) * np.array([scale, -scale], np.float32) + S / 2
    face = _nearest(xy, tri[:, :, 2] * scale, S)

    img = Image.new("RGB", (S, S), bg)
    # soft ground shadow
    foot = min(S * 0.95, S / 2 + float(hi[1] - lo[1]) * scale / 2)
    sh = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sh).ellipse((S * 0.22, foot - S * 0.06, S * 0.78, foot + S * 0.04), fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.03))
    img.paste((18, 18, 18), (0, 0), sh)
    at = np.nonzero(face >= 0)[0]
    if not len(at):
        return None
    f = face[at]

    t = tri[f]
    nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
    # two-sided lighting: many downloaded models have flipped faces
    key = np.array([0.45, 0.65, 0.62], np.float32)
    key /= np.linalg.norm(key)
    fill = np.array([-0.6, 0.2, 0.4], np.float32)
    fill /= np.linalg.norm(fill)
    shade = 0.28 + 0.62 * np.abs(nrm @ key) + 0.18 * np.clip(nrm @ fill, 0, 1)
    rgb = col[f].copy()
    if textures:
        p = np.stack([at % S, at // S], 1) + 0.5
        a, b, c = xy[f, 0], xy[f, 1], xy[f, 2]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        w1 = np.clip(((p[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (p[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) / area, 0, 1)
        w2 = np.clip(((p[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0]) - (p[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / area, 0, 1)
        q = uv[f, 0] + w1[:, None] * (uv[f, 1] - uv[f, 0]) + w2[:, None] * (uv[f, 2] - uv[f, 0])
        q = q % 1.0
        x, y = np.minimum((q[:, 0] * 512).astype(int), 511), np.minimum(((1 - q[:, 1]) * 512).astype(int), 511)
        for n, tex in enumerate(textures):
            on = which[f] == n
            rgb[on] = tex[y[on], x[on]]
    rgb = rgb * shade[:, None]
    bright = float(np.percentile(rgb.max(1), 90))
    if bright < 150:                                   # dark materials on a dark card can hardly be seen
        more = min(3.0, 150 / max(bright, 1.0))
        rgb = rgb * more + max(0.0, 130 - bright * more) * shade[:, None]
    out = np.asarray(img).reshape(-1, 3).copy()
    out[at] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(out.reshape(S, S, 3)).resize((size, size), Image.LANCZOS)


def blend_picture(path: str) -> Image.Image | None:
    """The small picture that Blender keeps in a .blend file (when it was saved with one)."""
    with open(path, "rb") as fh:
        head = fh.read(4)
        fh.seek(0)
        if head[:2] == b"\x1f\x8b":
            data = zlib.decompressobj(31).decompress(fh.read(2 << 20), 1 << 20)
        elif head == b"\x28\xb5\x2f\xfd":
            data = _zstd_start(fh)
        else:
            data = fh.read(1 << 20)
    if not data.startswith(b"BLENDER"):
        return None
    late = data[7:9].isdigit()                  # Blender 5 has longer headers
    at, big = (17, True) if late else (12, data[7:8] == b"-")
    order = "<" if late or data[8:9] == b"v" else ">"
    while at + 40 < len(data):
        code = data[at:at + 4]
        size = struct.unpack_from(order + "q", data, at + 16)[0] if late else struct.unpack_from(order + "i", data, at + 4)[0]
        at += 32 if late else 24 if big else 20
        if code == b"TEST":
            w, h = struct.unpack_from(order + "ii", data, at)
            if not (0 < w <= 1024 and 0 < h <= 1024) or at + 8 + w * h * 4 > len(data):
                return None
            img = Image.frombytes("RGBA", (w, h), data[at + 8:at + 8 + w * h * 4]).transpose(Image.FLIP_TOP_BOTTOM)
            return img if img.getextrema()[3][1] > 0 else None         # an empty one
        if code != b"REND" or size < 0:         # the picture comes before everything else
            return None
        at += size
    return None


def _zstd_start(fh, most: int = 1 << 20) -> bytes:
    """Python 3.14 reads this by itself; before that it takes a package that may not be there."""
    try:
        from compression import zstd
        return zstd.ZstdFile(fh).read(most)
    except ImportError:
        pass
    try:
        import zstandard
        return zstandard.ZstdDecompressor().stream_reader(fh, read_across_frames=True).read(most)
    except ImportError:
        return b""


def preview_for(row, size: int = 256) -> Image.Image | None:
    """Render the first previewable file of a model asset."""
    files = [row.primary_path] + list(row.files)
    for fpath in files:
        if can_preview(fpath) and os.path.isfile(fpath):
            try:
                return render(fpath, size)
            except Exception:
                continue
    for fpath in files:
        if fpath.lower().endswith(".blend") and os.path.isfile(fpath):
            try:
                img = blend_picture(fpath)
            except Exception:
                continue
            if img is not None:
                return img
    return None
