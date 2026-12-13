"""Create PBR texture sets: from a photo, or procedurally.

Everything is numpy + Pillow so it runs anywhere. Output is a folder of
``<Name>_BaseColor.png``, ``_Normal.png``, ``_Roughness.png``, ``_Height.png``,
``_AO.png`` (and ``_Metallic.png``) that AssetLoom picks up as one material.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFilter

PROCEDURAL = ("noise", "bricks", "tiles", "wood", "scratched metal", "fabric", "concrete")
# sensible starting colours per preset (colour A, colour B)
PRESET_COLORS = {
    "noise": ("#7a6a5a", "#c8bca8"), "bricks": ("#8a4a32", "#c9c0b0"),
    "tiles": ("#e8e4dc", "#9a948a"), "wood": ("#6b3f1f", "#b07a45"),
    "scratched metal": ("#9aa0a6", "#c0c4c8"), "fabric": ("#3a5a8a", "#2a3a5a"),
    "concrete": ("#8c8a86", "#b4b1ab"),
}


@dataclass
class PBRSet:
    basecolor: np.ndarray          # HxWx3 float 0..1
    height: np.ndarray             # HxW float 0..1
    roughness: np.ndarray          # HxW
    normal: np.ndarray = None      # HxWx3 0..1
    ao: np.ndarray = None
    metallic: np.ndarray = None
    extras: dict = field(default_factory=dict)


# ------------------------------------------------------------------ helpers
def _blur_wrap(a: np.ndarray, radius: float) -> np.ndarray:
    """Gaussian blur via FFT. FFT convolution wraps around the edges, which is
    exactly what tileable texture maps need."""
    if radius <= 0:
        return a
    h, w = a.shape
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.rfftfreq(w)[None, :]
    kernel = np.exp(-2 * (np.pi * radius) ** 2 * (fx * fx + fy * fy))
    return np.fft.irfft2(np.fft.rfft2(a) * kernel, s=(h, w)).astype(np.float32)


def _norm(a: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1)


def luminance(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def normal_from_height(h: np.ndarray, strength: float = 4.0, directx: bool = False) -> np.ndarray:
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5
    nx, ny = -dx * strength * h.shape[1] / 256, -dy * strength * h.shape[0] / 256
    if not directx:          # OpenGL convention (Blender): green up
        ny = -ny
    nz = np.ones_like(h)
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    return np.dstack([nx / ln, ny / ln, nz / ln]) * 0.5 + 0.5


def ao_from_height(h: np.ndarray, strength: float = 1.0) -> np.ndarray:
    cavity = np.zeros_like(h)
    for r, wgt in ((2, 0.5), (8, 0.3), (24, 0.2)):
        cavity += np.clip(_blur_wrap(h, r) - h, 0, None) * wgt
    return np.clip(1 - _norm(cavity) * 0.85 * strength, 0, 1)


def make_seamless(rgb: np.ndarray, blend: float = 0.25) -> np.ndarray:
    """Cross-fade the image with a half-offset copy so its edges tile."""
    h, w = rgb.shape[:2]
    shifted = np.roll(np.roll(rgb, h // 2, 0), w // 2, 1)
    y = np.abs(np.linspace(-1, 1, h))[:, None]
    x = np.abs(np.linspace(-1, 1, w))[None, :]
    edge = np.maximum(x, y)                               # 0 centre .. 1 edge
    t = np.clip((edge - (1 - blend * 2)) / (blend * 2), 0, 1)
    t = t * t * (3 - 2 * t)
    t = t[..., None] if rgb.ndim == 3 else t
    return rgb * (1 - t) + shifted * t


# ------------------------------------------------------------------ from photo
def from_photo(path: str, size: int = 1024, seamless: bool = True, delight: float = 0.7,
               height_detail: float = 0.5, normal_strength: float = 4.0,
               roughness_base: float = 0.65, roughness_contrast: float = 0.4,
               metallic: float = 0.0, invert_height: bool = False) -> PBRSet:
    img = Image.open(path).convert("RGB")
    # centre crop to square, then resize
    w, h = img.size
    s = min(w, h)
    img = img.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    img = img.resize((size, size), Image.LANCZOS)
    rgb = np.asarray(img, dtype=np.float32) / 255.0
    if seamless:
        rgb = make_seamless(rgb)
    # delight: remove large-scale shading so the colour map is flat-lit
    lum = luminance(rgb)
    low = _blur_wrap(lum, size / 16)
    if delight > 0:
        mean = float(lum.mean())
        factor = (mean / np.clip(low, 0.02, None)) ** delight
        rgb = np.clip(rgb * factor[..., None], 0, 1)
        lum = luminance(rgb)
    # height: mix of fine and medium detail from luminance
    fine = lum - _blur_wrap(lum, max(1.0, size / 256))
    med = _blur_wrap(lum, max(1.0, size / 256)) - _blur_wrap(lum, size / 32)
    height = _norm(fine * height_detail + med * (1 - height_detail) + lum * 0.15)
    if invert_height:
        height = 1 - height
    height = _blur_wrap(height, 0.6)
    rough = np.clip(roughness_base + (0.5 - _norm(lum)) * roughness_contrast, 0.02, 1)
    out = PBRSet(basecolor=rgb, height=height, roughness=rough)
    out.normal = normal_from_height(height, normal_strength)
    out.ao = ao_from_height(height)
    out.metallic = np.full_like(height, metallic) if metallic > 0 else None
    return out


# ------------------------------------------------------------------ procedural
def _fbm(size: int, scale: float, octaves: int, rng: np.random.Generator) -> np.ndarray:
    """Tileable fractal value noise."""
    out = np.zeros((size, size), np.float32)
    amp, total = 1.0, 0.0
    cells = max(2, int(scale))
    for _ in range(octaves):
        grid = rng.random((cells, cells)).astype(np.float32)
        img = Image.fromarray(np.tile(grid, (3, 3)), "F").resize(
            (size * 3, size * 3), Image.BICUBIC)
        layer = np.asarray(img)[size:2 * size, size:2 * size]
        out += layer * amp
        total += amp
        amp *= 0.5
        cells *= 2
        if cells > size:
            break
    return _norm(out / total)


def _hex(c: str) -> np.ndarray:
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0


def procedural(kind: str, size: int = 1024, seed: int = 1, scale: float = 8.0,
               color_a: str = "#8a4a32", color_b: str = "#c9c0b0", roughness_base: float = 0.7,
               normal_strength: float = 4.0, rows: int = 8, cols: int = 4,
               mortar: float = 0.06) -> PBRSet:
    rng = np.random.default_rng(seed)
    a, b = _hex(color_a), _hex(color_b)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size
    n = _fbm(size, scale, 6, rng)
    metallic = None
    if kind in ("bricks", "tiles"):
        r = max(1, rows)
        c = max(1, cols if kind == "bricks" else rows)
        row = np.floor(yy * r)
        offset = (row % 2) * 0.5 if kind == "bricks" else 0
        u = (xx * c + offset) % 1.0
        v = (yy * r) % 1.0
        cell_id = (np.floor(xx * c + offset) % c) + row * c
        gu, gv = mortar * c, mortar * r
        du = np.minimum(u, 1 - u) / max(gu, 1e-4)
        dv = np.minimum(v, 1 - v) / max(gv, 1e-4)
        edge = np.clip(np.minimum(du, dv), 0, 1)
        bevel = edge ** 0.5
        tint = rng.random(int(r * c) + 1)[cell_id.astype(int) % (int(r * c) + 1)]
        height = bevel * (0.85 + 0.15 * n)
        brick = a * (0.75 + 0.5 * tint[..., None]) * (0.8 + 0.4 * n[..., None])
        base = np.where((edge < 1)[..., None] & (bevel < 0.6)[..., None],
                        b * (0.85 + 0.3 * n[..., None]), brick)
        rough = np.where(bevel < 0.6, 0.95, roughness_base + 0.2 * (n - 0.5))
    elif kind == "wood":
        warp = _fbm(size, scale / 2, 4, rng)
        rings = np.sin((xx * scale * 2 + warp * 3) * np.pi * 2 + n * 2) * 0.5 + 0.5
        grain = _fbm(size, scale * 8, 3, rng)
        t = np.clip(rings * 0.7 + grain * 0.3, 0, 1)
        base = a[None, None, :] * (1 - t[..., None]) + b[None, None, :] * t[..., None]
        height = _norm(t * 0.6 + grain * 0.4)
        rough = roughness_base + (0.5 - t) * 0.2
    elif kind == "scratched metal":
        scratches = np.zeros((size, size), np.float32)
        for _ in range(int(60 * scale / 8)):
            y0 = rng.integers(0, size)
            x0, length = rng.integers(0, size), rng.integers(size // 10, size // 2)
            ang = rng.normal(0.2, 0.3)
            xs = (x0 + np.arange(length) * np.cos(ang)).astype(int) % size
            ys = (y0 + np.arange(length) * np.sin(ang)).astype(int) % size
            scratches[ys, xs] = rng.uniform(0.4, 1.0)
        scratches = _blur_wrap(scratches, 0.7)
        base = a[None, None, :] * (0.85 + 0.15 * n[..., None])
        height = _norm(1 - scratches * 0.6 + n * 0.1)
        rough = np.clip(roughness_base * 0.5 + n * 0.25 - scratches * 0.3, 0.05, 1)
        metallic = np.ones((size, size), np.float32)
    elif kind == "fabric":
        weave = (np.sin(xx * np.pi * 2 * scale * 8) * np.sin(yy * np.pi * 2 * scale * 8))
        threads = np.where(((np.floor(xx * scale * 8) + np.floor(yy * scale * 8)) % 2) == 0,
                           np.abs(np.sin(yy * np.pi * scale * 8)),
                           np.abs(np.sin(xx * np.pi * scale * 8)))
        height = _norm(threads * 0.8 + n * 0.2 + weave * 0.05)
        base = a[None, None, :] * (0.7 + 0.3 * height[..., None])
        rough = np.full_like(height, max(roughness_base, 0.8))
    elif kind == "concrete":
        pores = (_fbm(size, scale * 16, 2, rng) > 0.82).astype(np.float32)
        height = _norm(n * 0.7 + _fbm(size, scale * 4, 4, rng) * 0.3 - pores * 0.4)
        base = b[None, None, :] * (0.75 + 0.35 * height[..., None])
        rough = np.clip(roughness_base + 0.2 * (0.5 - height), 0, 1)
    else:  # noise
        height = n
        base = a[None, None, :] * (1 - n[..., None]) + b[None, None, :] * n[..., None]
        rough = np.clip(roughness_base + 0.3 * (n - 0.5), 0, 1)
    base = np.clip(base, 0, 1).astype(np.float32)
    out = PBRSet(basecolor=base, height=np.clip(height, 0, 1).astype(np.float32),
                 roughness=np.clip(rough, 0, 1).astype(np.float32))
    out.normal = normal_from_height(out.height, normal_strength)
    out.ao = ao_from_height(out.height)
    out.metallic = metallic
    return out


# ------------------------------------------------------------------ output
def _to_img(a: np.ndarray, bits16: bool = False) -> Image.Image:
    if a.ndim == 2:
        if bits16:
            return Image.fromarray((np.clip(a, 0, 1) * 65535).astype(np.uint16))
        return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L")
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "RGB")


def save(pbr: PBRSet, folder: str, name: str, fmt: str = "png", size_tag: str = "") -> dict:
    """Write the set; returns {map: path}."""
    os.makedirs(folder, exist_ok=True)
    tag = ("_" + size_tag) if size_tag else ""
    ext = "." + fmt.lower().lstrip(".")
    files = {}
    maps = {"BaseColor": pbr.basecolor, "Normal": pbr.normal, "Roughness": pbr.roughness,
            "Height": pbr.height, "AO": pbr.ao, "Metallic": pbr.metallic}
    for label, arr in maps.items():
        if arr is None:
            continue
        p = os.path.join(folder, "%s%s_%s%s" % (name, tag, label, ext))
        img = _to_img(arr, bits16=(label == "Height" and ext in (".png", ".tif", ".tiff")))
        if ext in (".jpg", ".jpeg") and img.mode not in ("RGB", "L"):
            img = img.convert("L")
        img.save(p, quality=95) if ext in (".jpg", ".jpeg") else img.save(p)
        files[label.lower()] = p
    prev = preview_sphere(pbr, 384)
    pp = os.path.join(folder, "%s%s_preview.jpg" % (name, tag))
    prev.save(pp, quality=90)
    files["preview"] = pp
    return files


def preview_sphere(pbr: PBRSet, size: int = 256, light=(-0.5, -0.6, 0.65)) -> Image.Image:
    """Quick shaded sphere using basecolor, normal and roughness (for the dialog)."""
    yy, xx = np.mgrid[-1:1:complex(size), -1:1:complex(size)].astype(np.float32)
    r2 = xx ** 2 + yy ** 2
    mask = r2 <= 0.94 ** 2
    z = np.sqrt(np.clip(0.94 ** 2 - r2, 0, None)) / 0.94
    nx, ny, nz = xx / 0.94, yy / 0.94, z
    # spherical UVs
    u = (np.arctan2(nx, nz) / (2 * np.pi) + 0.5) * 2 % 1.0
    v = np.arccos(np.clip(-ny, -1, 1)) / np.pi
    H, W = pbr.height.shape
    iu = (u * (W - 1)).astype(int)
    iv = (v * (H - 1)).astype(int)
    col = pbr.basecolor[iv, iu]
    rough = pbr.roughness[iv, iu]
    if pbr.normal is not None:
        tn = pbr.normal[iv, iu] * 2 - 1
        # perturb (approximate tangent frame)
        nx2 = nx + tn[..., 0] * 0.6
        ny2 = ny - tn[..., 1] * 0.6
        nz2 = nz
        ln = np.sqrt(nx2 ** 2 + ny2 ** 2 + nz2 ** 2) + 1e-6
        nx, ny, nz = nx2 / ln, ny2 / ln, nz2 / ln
    L = np.array(light, np.float32)
    L /= np.linalg.norm(L)
    ndl = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1)
    hx, hy, hz = L[0], L[1], L[2] + 1
    hl = np.sqrt(hx * hx + hy * hy + hz * hz)
    ndh = np.clip((nx * hx + ny * hy + nz * hz) / hl, 0, 1)
    shin = 2 + (1 - rough) ** 2 * 200
    spec = ndh ** shin * (1 - rough) * 0.8
    metal = pbr.metallic[iv, iu] if pbr.metallic is not None else 0
    diffuse = col * (0.12 + 0.88 * ndl[..., None]) * (1 - 0.7 * np.asarray(metal)[..., None])
    specc = spec[..., None] * (col * np.asarray(metal)[..., None] + (1 - np.asarray(metal))[..., None])
    shaded = np.clip(diffuse + specc, 0, 1) ** (1 / 1.1)
    bg = np.full((size, size, 3), 0.16, np.float32)
    out = np.where(mask[..., None], shaded, bg)
    return Image.fromarray((out * 255).astype(np.uint8), "RGB")
