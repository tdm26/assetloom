"""Thumbnail generation with Pillow (and numpy for HDR/EXR tonemapping)."""
from __future__ import annotations

import os
import re
import threading

from PIL import Image, ImageDraw, ImageFont

try:
    import numpy as np
except ImportError:  # numpy is optional; HDRIs then get a placeholder
    np = None

TYPE_COLORS = {
    "material": (70, 130, 180), "model": (120, 90, 170), "hdri": (210, 150, 50),
    "daz": (60, 150, 110), "poser": (160, 80, 80), "video": (190, 90, 120),
}


def thumb_path(thumb_dir: str, asset_id: str, size: int) -> str:
    return os.path.join(thumb_dir, "%s_%d.jpg" % (asset_id, size))


def drop_for(thumb_dir: str, ids) -> int:
    """Delete the cached thumbnails (every size) of these assets, so they are made again."""
    ids = set(ids)
    if not ids or not os.path.isdir(thumb_dir):
        return 0
    n = 0
    with os.scandir(thumb_dir) as it:
        for e in it:
            if e.name.endswith(".jpg") and e.name.rsplit("_", 1)[0] in ids:
                try:
                    os.remove(e.path)
                    n += 1
                except OSError:
                    pass
    return n


def read_radiance_hdr(path: str, max_width: int = 1024):
    """Minimal Radiance RGBE (.hdr) reader -> float32 HxWx3 numpy array."""
    with open(path, "rb") as fh:
        data = fh.read()
    pos = 0
    # header ends with an empty line
    while True:
        nl = data.index(b"\n", pos)
        line = data[pos:nl]
        pos = nl + 1
        if line.strip() == b"":
            break
    nl = data.index(b"\n", pos)
    res = data[pos:nl].decode("ascii")
    pos = nl + 1
    m = re.match(r"([+-])Y\s+(\d+)\s+([+-])X\s+(\d+)", res.strip())
    if not m:
        raise ValueError("unsupported HDR orientation")
    h, w = int(m.group(2)), int(m.group(4))
    buf = np.frombuffer(data, dtype=np.uint8, offset=pos)
    img = np.zeros((h, w, 4), dtype=np.uint8)
    i = 0
    for y in range(h):
        if w < 8 or w > 0x7FFF or buf[i] != 2 or buf[i + 1] != 2 or buf[i + 2] & 0x80:
            # flat (non-RLE) file
            flat = buf[i:i + w * h * 4]
            img = flat.reshape(h, w, 4).copy()
            break
        i += 4
        for c in range(4):
            x = 0
            row = img[y, :, c]
            while x < w:
                count = int(buf[i])
                i += 1
                if count > 128:
                    count -= 128
                    row[x:x + count] = buf[i]
                    i += 1
                else:
                    row[x:x + count] = buf[i:i + count]
                    i += count
                x += count
    e = img[..., 3].astype(np.int32)
    scale = np.where(e > 0, np.ldexp(1.0, e - 136), 0.0).astype(np.float32)
    rgb = img[..., :3].astype(np.float32) * scale[..., None]
    step = max(1, w // max_width)
    return rgb[::step, ::step]


def tonemap(rgb) -> Image.Image:
    # simple Reinhard + gamma, exposure from the median luminance
    lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    key = float(np.median(lum)) or 1.0
    x = rgb * (0.25 / key)
    x = x / (1.0 + x)
    x = np.clip(x, 0, 1) ** (1 / 2.2)
    return Image.fromarray((x * 255).astype(np.uint8), "RGB")


_one_exr = threading.Lock()          # an 8K panorama takes a few hundred MB while it is read


def read_exr(path: str, most: int = 1024) -> Image.Image | None:
    """An EXR texture or panorama as a normal picture, at most about ``most`` pixels wide."""
    import OpenEXR
    with _one_exr, OpenEXR.File(path, separate_channels=True) as f:
        chans = f.channels()
        # layered files name them "beauty.R"; a height or roughness map can have one channel only
        by_end = {}
        for name in chans:
            by_end.setdefault(name.rsplit(".", 1)[-1].upper(), name)
        names = [by_end[c] for c in "RGB"] if all(c in by_end for c in "RGB") else \
            [next((by_end[c] for c in "YRVXZ" if c in by_end), next(iter(chans)))] * 3
        planes = []
        for n in names:
            a = chans[n].pixels
            k = max(1, max(a.shape[:2]) // most)
            planes.append(np.nan_to_num(a[::k, ::k].astype(np.float32), nan=0.0, posinf=65504.0, neginf=0.0))
    rgb = np.stack(planes, -1)
    if rgb.min() < 0:                # displacement goes below zero: show its whole range
        lo, hi = np.percentile(rgb, (0.5, 99.5))
        return Image.fromarray((np.clip((rgb - lo) / max(hi - lo, 1e-9), 0, 1) * 255).astype(np.uint8), "RGB")
    return tonemap(rgb)


def renew_exr(index, thumb_dir: str) -> int:
    """Once: forget the stand-in pictures of EXR files, made while AssetLoom could not read them."""
    mark = os.path.join(thumb_dir, "exr-read-2")
    if os.path.exists(mark):
        return 0
    try:
        import OpenEXR  # noqa: F401
    except ImportError:
        return 0
    ids = [r[0] for r in index.conn.execute("SELECT id FROM assets WHERE type IN ('hdri', 'image', 'material') "
                                            "AND exts LIKE '%.exr%' AND (COALESCE(preview, '') = '' OR preview LIKE '%.exr')")]
    for i in ids:
        try:
            os.remove(thumb_path(thumb_dir, i, 256))
        except OSError:
            pass
    index.conn.executemany("DELETE FROM asset_colors WHERE asset_id = ?", [(i,) for i in ids])
    index.conn.commit()
    os.makedirs(thumb_dir, exist_ok=True)
    open(mark, "w").close()
    return len(ids)


def _open_any(path: str) -> Image.Image | None:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".rsr":               # old Poser thumbnail
        from .rsr import read_rsr
        return read_rsr(path)
    if ext == ".hdr":
        if np is None:
            return None
        return tonemap(read_radiance_hdr(path))
    if ext == ".exr":
        try:
            return read_exr(path)
        except Exception:
            return None
    try:
        img = Image.open(path)
        img.draft("RGB", (512, 512))  # fast JPEG downscale
        if img.mode in ("I;16", "I;16B", "I"):
            img = img.point(lambda v: v * (1 / 256)).convert("L")
        if img.mode not in ("RGB", "RGBA", "L"):
            img = img.convert("RGBA")
        return img
    except Exception:
        return None


def placeholder(asset_type: str, label: str, size: int) -> Image.Image:
    col = TYPE_COLORS.get(asset_type, (110, 110, 110))
    img = Image.new("RGB", (size, size), tuple(int(c * 0.35) for c in col))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([size * .2, size * .2, size * .8, size * .8], radius=size // 10,
                        outline=col, width=max(2, size // 40))
    text = label.upper()
    fsize = max(9, int(size * 0.5 / max(4, len(text))))
    try:
        font = ImageFont.load_default(size=fsize)
    except TypeError:
        font = ImageFont.load_default()
    d.text((size / 2, size / 2), text, fill=col, font=font, anchor="mm")
    return img


def material_swatch(maps: dict, size: int) -> Image.Image | None:
    """Fake-lit sphere from basecolor + normal, so materials look like materials."""
    src = maps.get("basecolor") or maps.get("normal")
    if not src:
        return None
    base = _open_any(src)
    if base is None:
        return None
    base = base.convert("RGB").resize((size, size))
    if np is None:
        return base
    tex = np.asarray(base, dtype=np.float32) / 255.0
    yy, xx = np.mgrid[-1:1:complex(size), -1:1:complex(size)]
    r2 = xx ** 2 + yy ** 2
    mask = r2 <= 0.92 ** 2
    z = np.sqrt(np.clip(0.92 ** 2 - r2, 0, None)) / 0.92
    light = np.clip(0.25 + 0.85 * (-0.45 * xx / 0.92 - 0.55 * yy / 0.92 + 0.7 * z), 0, 1.15)
    shaded = np.clip(tex * light[..., None], 0, 1)
    bg = np.full_like(tex, 0.16)
    out = np.where(mask[..., None], shaded, bg)
    return Image.fromarray((out * 255).astype(np.uint8), "RGB")


def make_thumbnail(row, thumb_dir: str, size: int = 256, prefer_render: bool = False) -> str:
    """Create (or reuse) the cached thumbnail for an index row; returns its path."""
    out = thumb_path(thumb_dir, row.id, size)
    from .picfix import fixed_picture
    fixed = fixed_picture(row.id)          # a better picture made by "Fix picture" always wins
    if fixed and os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(fixed):
        return out
    rendered = os.path.join(thumb_dir, "rendered", row.id + ".png")
    has_render = os.path.exists(rendered)
    src_mtime = max(row.mtime or 0, os.path.getmtime(rendered) if has_render else 0)
    if not fixed and os.path.exists(out) and os.path.getmtime(out) >= src_mtime:
        return out
    img = _open_any(fixed) if fixed else None
    if img is None and has_render and (prefer_render or not row.preview):
        img = _open_any(rendered)
    if img is None and row.preview:
        img = _open_any(row.preview)
    if img is None and row.type in ("daz", "poser"):
        # no picture of its own (or it would not open): use the product's cover
        cover = (getattr(row, "meta", None) or {}).get("product_image")
        if cover and os.path.isfile(cover):
            img = _open_any(cover)
    if img is None and (row.type == "video" or (getattr(row, "meta", None) or {}).get("clip")):
        from .videothumb import first_frame
        clip = row.primary_path if row.type == "video" else row.meta["clip"]
        if os.path.isfile(clip):
            img = first_frame(clip)
    if img is None and row.type == "material":
        img = material_swatch(row.maps, size)
    if img is None and row.type == "hdri":
        img = _open_any(row.primary_path)
    if img is None and row.type == "model":
        try:
            from .model_preview import preview_for
            img = preview_for(row, max(size, 256))
        except Exception:
            img = None
    if img is None and row.type == "model" and row.maps:
        img = material_swatch(row.maps, size)
    if img is None and row.type == "image":
        img = _open_any(row.primary_path)
    if img is None:
        label = row.subtype if row.type in ("daz", "poser") and row.subtype else \
            (row.formats[0][1:] if row.formats else row.type)
        img = placeholder(row.type, label, size)
    img = img.convert("RGBA") if img.mode != "RGBA" else img
    canvas = Image.new("RGB", (size, size), (40, 40, 40))
    if row.type in ("daz", "poser", "product") and max(img.size) < size:
        # DAZ icons are 91x91 (tooltips 256): fill the tile instead of a postage stamp
        k = size / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    img.thumbnail((size, size), Image.LANCZOS)
    canvas.paste(img, ((size - img.width) // 2, (size - img.height) // 2), img)
    os.makedirs(thumb_dir, exist_ok=True)
    tmp = out + ".tmp.jpg"
    canvas.save(tmp, "JPEG", quality=88)
    os.replace(tmp, out)
    return out


def dominant_color(thumb_file: str) -> tuple[int, int, int] | None:
    """Average colour of the thumbnail's central area (skips the dark background)."""
    try:
        if thumb_file.lower().endswith(".rsr"):
            img = _open_any(thumb_file).convert("RGB")
        else:
            img = Image.open(thumb_file).convert("RGB")
    except Exception:
        return None
    w, h = img.size
    img = img.crop((w // 4, h // 4, w * 3 // 4, h * 3 // 4)).resize((24, 24))
    if np is None:
        return img.resize((1, 1)).getpixel((0, 0))
    a = np.asarray(img, dtype=np.float32).reshape(-1, 3)
    keep = a[np.abs(a - 40).sum(1) > 12]       # drop the canvas grey
    if len(keep) < 10:
        keep = a
    # median is robust against highlights and shadows
    return tuple(int(v) for v in np.median(keep, axis=0))


def is_tileable(path: str) -> bool | None:
    """Guess whether a texture repeats without a seam.

    Compares the jump across the wrap-around edge (last column -> first column,
    last row -> first row) with the typical jump between neighbouring pixels
    inside the image. On a seamless texture they are about the same size.
    """
    try:
        with (read_exr(path) if path.lower().endswith(".exr") else Image.open(path)) as im:
            im.draft("L", (512, 512))
            g = np.asarray(im.convert("L").resize((256, 256), Image.BILINEAR), dtype=np.float32)
    except Exception:
        return None
    inner_x = np.abs(np.diff(g, axis=1)).mean()
    inner_y = np.abs(np.diff(g, axis=0)).mean()
    edge_x = np.abs(g[:, 0] - g[:, -1]).mean()
    edge_y = np.abs(g[0, :] - g[-1, :]).mean()
    if inner_x < 0.5 and inner_y < 0.5:          # flat colour: tiles trivially
        return True
    return bool(edge_x <= inner_x * 1.8 + 1.0 and edge_y <= inner_y * 1.8 + 1.0)


def tile_source(row) -> str | None:
    """The image to test for tiling: colour map, else height/normal, else the image itself."""
    if row.type == "material":
        for k in ("basecolor", "height", "roughness", "normal"):
            if row.maps.get(k):
                return row.maps[k]
        return row.primary_path
    if row.type == "image":
        return row.primary_path
    return None
