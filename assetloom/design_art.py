"""Ready-made designs to put on clothing, drawn here (so they are free to use), and help with the user's own pictures."""
from __future__ import annotations

import math
import os

import numpy as np
from PIL import Image, ImageDraw

SIZE = 1200
_S = 2                              # drawn larger, then made smaller for smooth edges
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def _sheet():
    im = Image.new("RGBA", (SIZE * _S, SIZE * _S), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _done(im):
    box = im.getbbox()
    return im.crop(box).resize(((box[2] - box[0]) // _S, (box[3] - box[1]) // _S), Image.LANCZOS)


def _p(*xy):
    """Points given on a sheet of 100 by 100."""
    k = SIZE * _S / 100
    return [(x * k, y * k) for x, y in xy]


def _star(cx, cy, r, inner=.42, n=5, turn=-90):
    return [(cx + (r if i % 2 == 0 else r * inner) * math.cos(math.radians(turn + i * 180 / n)),
             cy + (r if i % 2 == 0 else r * inner) * math.sin(math.radians(turn + i * 180 / n))) for i in range(2 * n)]


def _curve(f, a, b, n=200):
    return [f(a + (b - a) * i / n) for i in range(n + 1)]


def star():
    im, d = _sheet()
    d.polygon(_p(*_star(50, 53, 48)), fill="#15233f")
    d.polygon(_p(*_star(50, 53, 41)), fill="#f6c945")
    d.polygon(_p(*_star(50, 53, 22)), fill="#fff3c4")
    return _done(im)


def lightning():
    im, d = _sheet()
    d.ellipse(_p((6, 6), (94, 94)), fill="#151515")
    d.ellipse(_p((10, 10), (90, 90)), outline="#ffd42a", width=int(1.6 * SIZE * _S / 100))
    d.polygon(_p((60, 14), (28, 54), (47, 54), (38, 87), (73, 42), (53, 42)), fill="#ffd42a")
    return _done(im)


def sunset():
    """A sun in stripes over hills."""
    im, d = _sheet()
    top, low = np.array([255, 204, 77]), np.array([232, 67, 92])
    k = SIZE * _S / 100
    for y in range(int(8 * k), int(78 * k)):
        t = (y / k - 8) / 70
        half = math.sqrt(max(0, 35 ** 2 - (y / k - 43) ** 2))
        if t > .45 and ((y / k - 40) % 6) < (t - .4) * 6:
            continue
        d.line([((50 - half) * k, y), ((50 + half) * k, y)], fill=tuple(int(v) for v in top + (low - top) * t))
    d.polygon(_p((3, 80), (22, 55), (34, 68), (52, 46), (70, 70), (80, 60), (97, 80)), fill="#22304d")
    d.polygon(_p((52, 46), (45.5, 54), (50, 57), (53, 53.5), (58, 58), (60.2, 57)), fill="#eef2f8")
    return _done(im)


def heart():
    im, d = _sheet()

    def f(s):
        return lambda t: (50 + s * 16 * math.sin(t) ** 3, 48 - s * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)))
    d.polygon(_p(*_curve(f(2.9), 0, 2 * math.pi)), fill="#ffffff")
    d.polygon(_p(*_curve(f(2.6), 0, 2 * math.pi)), fill="#e0294a")
    d.ellipse(_p((22, 24), (36, 36)), fill="#f58a9c")
    return _done(im)


def flame():
    im, d = _sheet()
    for s, c in ((1, "#d7261e"), (.72, "#f57c1f"), (.44, "#ffd23f")):
        pts = [(50, 4), (62, 24), (78, 40), (82, 62), (72, 84), (50, 96), (28, 84), (18, 62), (24, 44), (34, 52), (38, 30)]
        q = [(50 + (x - 50) * s, 96 + (y - 96) * s) for x, y in pts]
        d.polygon(_p(*_round(q)), fill=c)
    return _done(im)


def _round(pts, steps=14):
    """A soft closed line through the points."""
    out = []
    n = len(pts)
    for i in range(n):
        a, b, c, e = (np.array(pts[(i + k - 1) % n], float) for k in range(4))
        for s in range(steps):
            t = s / steps
            out.append(tuple(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - e) * t * t + (3 * b - a - 3 * c + e) * t ** 3)))
    return out


def paw():
    im, d = _sheet()
    for x, y, w, h in ((17, 40, 9, 12.5), (37, 20, 10, 14), (63, 20, 10, 14), (83, 40, 9, 12.5)):
        d.ellipse(_p((x - w, y - h), (x + w, y + h)), fill="#2b2b2b")
    d.polygon(_p(*_round([(50, 44), (66, 52), (78, 70), (74, 86), (60, 84), (50, 81), (40, 84), (26, 86), (22, 70), (34, 52)])),
              fill="#2b2b2b")
    return _done(im)


def flower():
    im, d = _sheet()
    k = SIZE * _S / 100
    for ring, c, r, n, w in ((0, "#f08fb1", 27, 8, 14), (22.5, "#ffd1e0", 19, 8, 9)):
        for i in range(n):
            a = math.radians(ring + i * 360 / n)
            leaf = Image.new("L", im.size, 0)
            ImageDraw.Draw(leaf).ellipse(_p((50 - w, 50 - r - 20), (50 + w, 50 + 2)), fill=255)
            im.paste(Image.new("RGBA", im.size, c), mask=leaf.rotate(math.degrees(a), center=(50 * k, 50 * k)))
    d = ImageDraw.Draw(im)
    d.ellipse(_p((39, 39), (61, 61)), fill="#f3b61f")
    d.ellipse(_p((44, 44), (56, 56)), fill="#c97b12")
    return _done(im)


def wave():
    im, d = _sheet()
    for i, c in enumerate(("#0b3c5d", "#1f7a8c", "#7fc8c2", "#e6f4f1")):
        y = 30 + i * 13

        def f(t, y=y, i=i):
            return t, y + 7 * math.sin(t / 100 * 4 * math.pi + i * .9)
        up = _curve(f, 2, 98)
        d.polygon(_p(*(up + [(x, v + 9.5) for x, v in reversed(up)])), fill=c)
    return _done(im)


def stripes():
    im, d = _sheet()
    for i, c in enumerate(("#e2711d", "#f7ecd9", "#1f6f78")):
        d.rectangle(_p((2, 36 + i * 9), (98, 45 + i * 9 - .3)), fill=c)
    return _done(im)


def shield():
    im, d = _sheet()
    for g, c in ((0, "#0f2a4a"), (3.2, "#e9e4d4"), (5, "#0f2a4a")):
        side = [(8 + g, 10 + g), (92 - g, 10 + g), (92 - g, 48), (84 - g * .8, 68 - g * .4), (50, 95 - g * 1.4), (16 + g * .8, 68 - g * .4), (8 + g, 48)]
        d.polygon(_p(*side), fill=c)
    d.polygon(_p((13, 58), (13, 48), (50, 34), (87, 48), (87, 58), (50, 44)), fill="#d9a441")
    for x in (28, 50, 72):
        d.polygon(_p(*_star(x, 24, 6.5)), fill="#e9e4d4")
    d.polygon(_p(*_star(50, 66, 13)), fill="#e9e4d4")
    return _done(im)


EXAMPLES = (("Star", star), ("Lightning", lightning), ("Sunset", sunset), ("Heart", heart), ("Flame", flame), ("Paw", paw),
            ("Flower", flower), ("Waves", wave), ("Stripes", stripes), ("Shield", shield))
_made: dict = {}


def example(name: str) -> Image.Image:
    if name not in _made:
        _made[name] = dict(EXAMPLES)[name]()
    return _made[name].copy()


# ------------------------------------------------------------------ the user's own pictures
def open_art(path: str, most: int = 4096) -> Image.Image:
    from PIL import ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
    im.thumbnail((most, most), Image.LANCZOS)
    return im


def has_ground(im: Image.Image) -> bool:
    """Is the design on a plain sheet, as most pictures without transparency are?"""
    a = np.asarray(im.convert("RGBA"))
    if (a[..., 3] < 250).mean() > .01:
        return False
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])[:, :3].astype(int)
    return bool((np.abs(edge - np.median(edge, 0)).max(1) < 18).mean() > .9)


def without_ground(im: Image.Image) -> Image.Image:
    """Takes away the plain colour around a design: only what is connected with the edge, so that white eyes stay."""
    from . import fabric
    a = np.asarray(im.convert("RGBA")).copy()
    rgb = a[..., :3].astype(np.float32)
    edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    ground = np.median(edge, 0)
    d = np.abs(rgb - ground).max(-1)
    lab, n = fabric.pieces(d < 40)
    out = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    gone = np.isin(lab, out[out > 0])
    # the soft edge of the design is part ground, part design
    rim = fabric.grow(gone, 2) & ~gone
    al = np.ones(d.shape, np.float32)
    al[gone] = np.clip((d[gone] - 12) / 100, 0, 1)
    al[rim] = np.clip(d[rim] / 90, 0, 1)
    soft = (al > .02) & (al < 1)
    rgb[soft] = np.clip((rgb[soft] - ground * (1 - al[soft])[:, None]) / al[soft][:, None], 0, 255)
    a[..., :3], a[..., 3] = rgb.astype(np.uint8), (a[..., 3] * al).astype(np.uint8)
    out = Image.fromarray(a)
    box = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    return out.crop(box) if box else out


def part_at(im: Image.Image, x: int, y: int, same_color: bool) -> Image.Image | None:
    """A mask of what hangs together with a place of a design: of the same colour, or all of a letter or shape."""
    from . import fabric
    k = max(1, round(max(im.size) / 900))
    small = np.asarray(im.convert("RGBA").resize((-(-im.width // k), -(-im.height // k)), Image.BOX)).astype(int)
    sx, sy = min(x // k, small.shape[1] - 1), min(y // k, small.shape[0] - 1)
    solid = small[..., 3] > 40
    if not solid[sy, sx]:
        return None
    if same_color:
        solid &= np.abs(small[..., :3] - small[sy, sx, :3]).max(-1) < 48
    lab, _n = fabric.pieces(solid)
    m = fabric.grow(lab == lab[sy, sx], 1)                  # with its soft edge
    return Image.fromarray(m).convert("L").resize((small.shape[1] * k, small.shape[0] * k), Image.NEAREST).crop((0, 0) + im.size)


def own_designs(folder: str) -> list[str]:
    try:
        return sorted((os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(PICTURES)), key=str.lower)
    except OSError:
        return []
