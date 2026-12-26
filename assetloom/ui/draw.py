"""The drawing board of the Design Studio: brushes, pen, shapes, text and pictures. Everything on it stays an object that can
be moved, sized and turned; ``to_art`` makes the picture that goes on the clothing.

An object is a dict: k (stroke, erase, path, shape, text, picture), x, y, w, h (its middle and size on the board), a (angle),
fx (mirrored). Optional: c, c2 and grad (colors), o (opacity), b (blending), soft, worn, shadow, clip (only inside the one
below), hide, lock, name and g (its group)."""
from __future__ import annotations

import base64
import copy
import io
import time

import numpy as np
from PIL import Image, ImageFilter
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

from .. import design_art

BOARD = 1000.0                      # the board is this wide and high
SHAPES = ("Rectangle", "Rounded", "Ellipse", "Triangle", "Star", "Heart", "Line", "Arrow")
BLENDS = {"Normal": QPainter.CompositionMode_SourceOver, "Multiply": QPainter.CompositionMode_Multiply,
          "Screen": QPainter.CompositionMode_Screen, "Overlay": QPainter.CompositionMode_Overlay,
          "Darken": QPainter.CompositionMode_Darken, "Lighten": QPainter.CompositionMode_Lighten,
          "Color dodge": QPainter.CompositionMode_ColorDodge, "Color burn": QPainter.CompositionMode_ColorBurn,
          "Soft light": QPainter.CompositionMode_SoftLight, "Difference": QPainter.CompositionMode_Difference}
# what a brush does beside its size and color
BRUSHES = {"Pen": {}, "Ink (thin ends)": {"taper": .35}, "Marker (see-through)": {"o": .55}, "Soft airbrush": {"soft": 1.0, "o": .8},
           "Chalk": {"worn": .5, "soft": .15}, "Dry brush": {"worn": .75, "taper": .2}}
SYMMETRY = (("Off", ""), ("Left and right", "v"), ("Top and bottom", "h"), ("Four parts", "q"), ("Circle of 6", "r6"),
            ("Circle of 8", "r8"), ("Circle of 12", "r12"), ("Mirrored circle of 8", "m4"))
MOST = 1600                         # pixels of a picture that is kept in a drawing


def _star(n=5, inner=.42):
    a = np.radians(-90 + 180 / n * np.arange(2 * n))
    r = np.where(np.arange(2 * n) % 2 == 0, 1, inner)
    return np.stack([np.cos(a) * r, np.sin(a) * r], 1)


def _heart():
    t = np.linspace(0, 2 * np.pi, 90)
    return np.stack([16 * np.sin(t) ** 3, -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))], 1)


def shape_path(name: str, w: float, h: float) -> QPainterPath:
    """A shape around the middle, exactly as large as asked."""
    p, box = QPainterPath(), QRectF(-w / 2, -h / 2, w, h)
    if name == "Rectangle":
        p.addRect(box)
    elif name == "Rounded":
        r = min(w, h) * .22
        p.addRoundedRect(box, r, r)
    elif name == "Ellipse":
        p.addEllipse(box)
    elif name == "Line":
        p.addRoundedRect(box, h / 2, h / 2)
    else:
        a = {"Triangle": np.array([[0, -1], [1, 1], [-1, 1.0]]), "Star": _star(), "Heart": _heart(),
             "Arrow": np.array([[-1, -.35], [.2, -.35], [.2, -1], [1, 0], [.2, 1], [.2, .35], [-1, .35]])}[name]
        lo, hi = a.min(0), a.max(0)
        a = ((a - lo) / (hi - lo) - .5) * [w, h]
        p.addPolygon(QPolygonF([QPointF(*q) for q in a]))
        p.closeSubpath()
    return p


def to_qimage(im: Image.Image) -> QImage:
    im = im.convert("RGBA")
    return QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format_RGBA8888).copy()


def from_qimage(im: QImage) -> Image.Image:
    im = im.convertToFormat(QImage.Format_RGBA8888)
    a = np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine())[:, :im.width() * 4]
    return Image.fromarray(a.reshape(im.height(), im.width(), 4).copy(), "RGBA")


def packed(im: Image.Image) -> str:
    """A picture as text: a saved drawing must not depend on a file that may be moved."""
    im = im.convert("RGBA")
    im.thumbnail((MOST, MOST), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode("ascii")


_pictures: dict = {}


def _picture(o: dict) -> QImage:
    key = o.get("example") or o.get("png") or repr(sorted((k, v) for k, v in o["text"].items()))
    if key not in _pictures:
        if len(_pictures) > 40:
            _pictures.clear()
        if o.get("example"):
            im = design_art.example(o["example"])
        elif o.get("png"):
            im = Image.open(io.BytesIO(base64.b64decode(o["png"])))
        else:
            from .designer import text_picture
            im = text_picture(o["text"])
        im = im.convert("RGBA")
        im.thumbnail((MOST, MOST), Image.LANCZOS)
        _pictures[key] = to_qimage(im)
    return _pictures[key]


def picture_size(o: dict) -> tuple[int, int]:
    q = _picture(o)
    return q.width(), q.height()


def _place(o: dict) -> QTransform:
    t = QTransform()
    t.translate(o["x"], o["y"])
    t.rotate(o.get("a", 0))
    if o.get("fx"):
        t.scale(-1, 1)
    return t


def mirrored(o: dict, x=None, y=None) -> dict:
    """The object seen in a mirror that stands upright at x, or lies at y."""
    n = dict(o, fx=not o.get("fx"), a=(-o.get("a", 0) if y is None else 180 - o.get("a", 0)))
    if y is None:
        n["x"] = 2 * x - o["x"]
    else:
        n["y"] = 2 * y - o["y"]
    return n


def turned(o: dict, degrees: float, x: float, y: float) -> dict:
    """The object turned around a place."""
    t = np.radians(degrees)
    dx, dy = o["x"] - x, o["y"] - y
    return dict(o, a=(o.get("a", 0) + degrees + 180) % 360 - 180, x=float(x + dx * np.cos(t) - dy * np.sin(t)),
                y=float(y + dx * np.sin(t) + dy * np.cos(t)))


def copies(o: dict, symmetry: str) -> list:
    """The object and what the symmetry makes of it, around the middle of the board."""
    m = BOARD / 2
    if symmetry == "v":
        return [o, mirrored(o, x=m)]
    if symmetry == "h":
        return [o, mirrored(o, y=m)]
    if symmetry == "q":
        a = mirrored(o, x=m)
        return [o, a, mirrored(o, y=m), mirrored(a, y=m)]
    if symmetry[:1] in ("r", "m"):
        n = int(symmetry[1:])
        out = [o] + [turned(o, 360 / n * i, m, m) for i in range(1, n)]
        return out if symmetry[0] == "r" else [x for q in out for x in (q, mirrored(q, x=m))]
    return [o]


def ink(o: dict, w: float, h: float) -> QBrush:
    """Its color, or its gradient over the size it has."""
    c, c2 = QColor(o.get("c") or "#000000"), o.get("c2")
    if not o.get("grad") or not c2:
        return QBrush(c)
    if o["grad"] == "round":
        g = QRadialGradient(QPointF(0, 0), max(w, h, 1) / 2)
    else:
        g = QLinearGradient(QPointF(-w / 2, 0), QPointF(w / 2, 0)) if o["grad"] == "across" else QLinearGradient(
            QPointF(0, -h / 2), QPointF(0, h / 2))
    g.setColorAt(0, c)
    g.setColorAt(1, QColor(c2))
    return QBrush(g)


def node_path(nodes, closed: bool, kx=1.0, ky=1.0) -> QPainterPath:
    """nodes: [x, y, handle before (x, y), handle after (x, y)], the handles measured from the node."""
    def q(n, i=None):
        return QPointF((n[0] + (n[i] if i else 0)) * kx, (n[1] + (n[i + 1] if i else 0)) * ky)
    p = QPainterPath(q(nodes[0]))
    for a, b in zip(nodes, nodes[1:] + (nodes[:1] if closed else [])):
        p.cubicTo(q(a, 4), q(b, 2), q(b))
    if closed:
        p.closeSubpath()
    return p


def _stroke_widths(o: dict):
    """How wide the line is at each of its places, or None when it is the same all along."""
    n, press, taper = len(o["pts"]), o.get("press"), o.get("taper") or 0
    if not press and not taper or n < 3:
        return None
    w = np.array(press if press and len(press) == n else [1.0] * n, float)
    if taper:
        a = np.array(o["pts"], float)
        d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(a, axis=0).T))])
        d /= max(d[-1], 1e-6)
        w *= np.clip(np.minimum(d, 1 - d) / taper, .06, 1) ** .7
    return w


def paint(p: QPainter, o: dict) -> None:
    """One object as it is, without opacity and effects."""
    p.save()
    p.setTransform(_place(o), True)
    if o["k"] in ("stroke", "erase"):
        kx, ky = o["w"] / o["w0"], o["h"] / o["h0"]
        size = o["size"] * (kx * ky) ** .5 * (1 - .5 * (o.get("soft") or 0))
        pts = [QPointF(x * kx, y * ky) for x, y in o["pts"]]
        brush = ink(o, o["w"] + size, o["h"] + size)
        widths = _stroke_widths(o)
        p.setBrush(Qt.NoBrush)
        if widths is not None:
            for a, b, w0, w1 in zip(pts, pts[1:], widths, widths[1:]):
                p.setPen(QPen(brush, max(.5, size * (w0 + w1) / 2), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawLine(a, b)
        else:
            path = QPainterPath(pts[0])
            for a, b in zip(pts[1:], pts[2:]):              # rounded between the places the mouse was seen at
                path.quadTo(a, (a + b) / 2)
            path.lineTo(pts[-1] if len(pts) > 1 else pts[0] + QPointF(.01, 0))
            p.strokePath(path, QPen(brush, size, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    elif o["k"] in ("shape", "path"):
        if o["k"] == "shape":
            path, closed = shape_path(o["shape"], o["w"], o["h"]), True
        else:
            path, closed = node_path(o["nodes"], o["closed"], o["w"] / o["w0"], o["h"] / o["h0"]), o["closed"]
        if o.get("filled", True) and closed:
            p.fillPath(path, ink(o, o["w"], o["h"]))
        if o.get("line"):
            p.strokePath(path, QPen(QColor(o.get("lc") or "#000000"), o["line"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    else:
        im = _picture(o)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(-o["w"] / 2, -o["h"] / 2, o["w"], o["h"]), im, QRectF(im.rect()))
    p.restore()


# ------------------------------------------------------------------ effects
def _bytes(im: QImage) -> np.ndarray:
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine() // 4, 4)


def _image(a: np.ndarray) -> QImage:
    a = np.ascontiguousarray(a)
    return QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 4, QImage.Format_ARGB32_Premultiplied).copy()


def _blurred(im: QImage, r: float) -> QImage:
    k = max(1, int(r / 6))                          # a wide blur does not need all the pixels
    q = Image.fromarray(_bytes(im))
    small = q.resize((max(1, q.width // k), max(1, q.height // k)), Image.BOX) if k > 1 else q
    small = small.filter(ImageFilter.GaussianBlur(r / k))
    return _image(np.asarray(small.resize(q.size, Image.BILINEAR) if k > 1 else small))


_grain: dict = {}


def _worn_mask(size: int, much: float) -> np.ndarray:
    """What is left of a print that was washed often, from 0 to 1. Always the same places."""
    if size not in _grain:
        if len(_grain) > 3:
            _grain.clear()
        if 0 not in _grain:
            n = np.random.default_rng(7).integers(0, 256, (800, 800)).astype(np.uint8)

            def layer(r):
                a = np.asarray(Image.fromarray(n).filter(ImageFilter.GaussianBlur(r)), float)
                return (a - a.mean()) / a.std()
            a = layer(1) * .75 + layer(6) * .65
            _grain[0] = (a.ravel().argsort().argsort().reshape(a.shape) / a.size * 255).astype(np.uint8)
        _grain[size] = np.asarray(Image.fromarray(_grain[0]).resize((size, size), Image.BICUBIC), np.float32) / 255
    return np.clip((_grain[size] - much * .8) / .1, 0, 1)


def _solo(o: dict, size: int) -> tuple[QImage, int, int]:
    """One object alone, with what changes itself: (the part of the picture it is in, left, top)."""
    k = size / BOARD
    b = bounds([o])
    room = (o.get("size", 0) * (.5 + (o.get("soft") or 0)) + (o.get("line") or 0) + (o.get("shadow") or 0) * 75) * k + 4
    x0, y0 = (int(np.clip(v * k - room, 0, size - 1)) for v in b[:2])
    x1, y1 = (int(np.clip(v * k + room, m + 1, size)) for v, m in zip(b[2:], (x0, y0)))
    im = QImage(x1 - x0, y1 - y0, QImage.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    p.translate(-x0, -y0)
    p.scale(k, k)
    paint(p, o)
    p.end()
    if o.get("soft") and o["k"] in ("stroke", "erase"):
        im = _blurred(im, max(.3, o["size"] * o["soft"] * .22 * k))
    if o.get("worn"):
        im = _image((_bytes(im) * _worn_mask(size, o["worn"])[y0:y1, x0:x1, None]).astype(np.uint8))
    return im, x0, y0


def _plain(o: dict) -> bool:
    return o.get("o", 1) >= 1 and not (o.get("soft") or o.get("worn") or o.get("shadow") or o.get("b"))


def compose(p: QPainter, objects: list, size: int) -> None:
    """Paints objects on a picture of ``size`` pixels, from the back to the front."""
    seen = [o for o in objects if not o.get("hide")]
    i = 0
    while i < len(seen):
        o = seen[i]
        i += 1
        inside = []
        while i < len(seen) and seen[i].get("clip") and o["k"] != "erase":
            inside.append(seen[i])
            i += 1
        if o["k"] == "erase":
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        if _plain(o) and not inside:
            p.save()
            p.scale(size / BOARD, size / BOARD)
            paint(p, o)
            p.restore()
        else:
            im, x0, y0 = _solo(o, size)
            if inside:
                q = QPainter(im)
                for x in inside:
                    q.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                    q.setOpacity(x.get("o", 1))
                    one, x1, y1 = _solo(x, size)
                    q.drawImage(x1 - x0, y1 - y0, one)
                q.end()
            k = size / BOARD
            if o.get("shadow"):
                dark = _bytes(im).copy()
                dark[..., :3] = 0
                p.setOpacity(o.get("o", 1) * .75)
                d = o["shadow"] * 30 * k
                p.drawImage(QPointF(x0 + d, y0 + d), _blurred(_image(dark), max(.5, o["shadow"] * 14 * k)))
            p.setOpacity(o.get("o", 1))
            if o.get("b"):
                p.setCompositionMode(BLENDS.get(o["b"], QPainter.CompositionMode_SourceOver))
            p.drawImage(x0, y0, im)
        p.setOpacity(1)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)


def draw_all(objects: list, size: int) -> QImage:
    """All objects on a clear picture."""
    im = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    compose(p, objects, size)
    p.end()
    return im


def to_art(objects: list, size: int = 2000):
    """(picture cut to what is on it, its box on the board) or None for an empty board."""
    im = from_qimage(draw_all(objects, size))
    box = im.getchannel("A").point(lambda v: 255 if v > 2 else 0).getbbox()
    if box is None:
        return None
    k = BOARD / size
    return im.crop(box), tuple(v * k for v in box)


def corners(o: dict) -> list:
    t = _place(o)
    m = o.get("size", 0) / 2 if o["k"] == "stroke" else (o.get("line") or 0) / 2 if o["k"] == "path" else 0
    w, h = max(o["w"] / 2 + m, 6), max(o["h"] / 2 + m, 6)
    return [t.map(QPointF(x * w, y * h)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def bounds(objects) -> tuple:
    """x0, y0, x1, y1 around objects."""
    a = np.array([(q.x(), q.y()) for o in objects for q in corners(o)])
    return tuple(float(v) for v in (*a.min(0), *a.max(0)))


# ------------------------------------------------------------------ lines that become clean shapes
def _fitted(o: dict, points: np.ndarray) -> None:
    """Gives a stroke its middle and size: its points are kept around the middle."""
    lo, hi = points.min(0), points.max(0)
    mid = (lo + hi) / 2
    w, h = np.maximum(hi - lo, 1)
    o.update(x=float(mid[0]), y=float(mid[1]), w=float(w), h=float(h), w0=float(w), h0=float(h),
             pts=[[round(float(x), 1), round(float(y), 1)] for x, y in points - mid])


def path_object(nodes, closed: bool, **more) -> dict:
    """A pen path from nodes on the board."""
    box = node_path(nodes, closed).boundingRect()
    mx, my = box.center().x(), box.center().y()
    w, h = max(1.0, box.width()), max(1.0, box.height())
    return {"k": "path", "x": mx, "y": my, "a": 0, "w": w, "h": h, "w0": w, "h0": h, "closed": closed,
            "nodes": [[round(n[0] - mx, 1), round(n[1] - my, 1)] + [round(v, 1) for v in n[2:]] for n in nodes], **more}


def board_nodes(o: dict) -> list:
    """The nodes of a path where they are on the board."""
    t, kx, ky = _place(o), o["w"] / o["w0"], o["h"] / o["h0"]
    out = []
    for n in o["nodes"]:
        q = [t.map(QPointF((n[0] + dx) * kx, (n[1] + dy) * ky)) for dx, dy in ((0, 0), (n[2], n[3]), (n[4], n[5]))]
        out.append([q[0].x(), q[0].y(), q[1].x() - q[0].x(), q[1].y() - q[0].y(), q[2].x() - q[0].x(), q[2].y() - q[0].y()])
    return out


def clean_shape(points, size: float, color: str, straight=False) -> dict | None:
    """The line, circle, box or triangle that was meant by a line drawn by hand; None when it is none of them."""
    a = np.array(points, float)
    if len(a) < 2:
        return None
    long = np.hypot(*np.diff(a, axis=0).T).sum()
    d = a[-1] - a[0]
    span = np.hypot(*d)
    look = {"c": color, "lc": color, "line": size, "filled": False}
    if long < 25:
        return None
    if span > .6 * long:
        off = np.abs((a[:, 0] - a[0, 0]) * d[1] - (a[:, 1] - a[0, 1]) * d[0]) / span
        if off.max() > .1 * span:
            return None
        angle = float(np.degrees(np.arctan2(d[1], d[0])))
        step = 15 if straight else 90
        if straight or abs(angle - round(angle / step) * step) < 4:
            angle = round(angle / step) * step
        mid = (a[0] + a[-1]) / 2
        return {"k": "shape", "shape": "Line", "x": float(mid[0]), "y": float(mid[1]), "w": float(span + size), "h": float(size), "a": angle,
                "c": color, "filled": True, "line": 0}
    if span > .25 * long:
        return None
    x, y = a.T
    area = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    best = None
    for t in range(0, 90, 3):                       # the smallest box around it, at any angle
        c, s = np.cos(np.radians(t)), np.sin(np.radians(t))
        q = a @ np.array([[c, -s], [s, c]])
        lo, hi = q.min(0), q.max(0)
        if best is None or np.prod(hi - lo) < best[0] * .985:
            best = np.prod(hi - lo), t, (np.array([[c, -s], [s, c]]) @ ((lo + hi) / 2)), hi - lo
    full, t, mid, wh = best
    if full < 100:
        return None
    if area / full < .66:                           # three corners: the largest triangle in it
        q = a[np.linspace(0, len(a) - 1, min(len(a), 40)).astype(int)]
        top, three = 0, None
        for i in range(len(q)):
            for j in range(i + 1, len(q)):
                r = np.abs((q[j, 0] - q[i, 0]) * (q[:, 1] - q[i, 1]) - (q[j, 1] - q[i, 1]) * (q[:, 0] - q[i, 0]))
                if r.max() > top:
                    top, three = r.max(), (q[i], q[j], q[r.argmax()])
        if top / 2 > area * 1.25 or top / 2 < area * .7:
            return None
        return path_object([[float(v[0]), float(v[1]), 0, 0, 0, 0] for v in three], True, **look)
    w, h = (float(v) for v in wh)
    kind = "Rectangle" if area / full > .88 else "Ellipse"
    if abs(w - h) < .14 * max(w, h) or straight:    # nearly round or square was meant to be so
        w = h = (w + h) / 2
        if kind == "Ellipse":
            t = 0
    if t > 81:
        t, w, h = t - 90, h, w
    return {"k": "shape", "shape": kind, "x": float(mid[0]), "y": float(mid[1]), "w": w, "h": h, "a": 0 if abs(t) < 9 else float(t), **look}


# ------------------------------------------------------------------ the board
PLAIN_KEYS = {Qt.Key_V: "select", Qt.Key_B: "brush", Qt.Key_E: "erase", Qt.Key_P: "pen", Qt.Key_U: "shape", Qt.Key_T: "text",
              Qt.Key_G: "fill", Qt.Key_I: "pick", Qt.Key_H: "hand"}
OTHER_KEYS = {Qt.Key_X, Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Delete, Qt.Key_Backspace, Qt.Key_BracketLeft,
              Qt.Key_BracketRight, Qt.Key_BraceLeft, Qt.Key_BraceRight, Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape,
              Qt.Key_Question} | set(range(Qt.Key_0, Qt.Key_9 + 1))
CTRL_KEYS = {Qt.Key_A, Qt.Key_C, Qt.Key_X, Qt.Key_V, Qt.Key_D, Qt.Key_J, Qt.Key_G, Qt.Key_0, Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus,
             Qt.Key_BracketLeft, Qt.Key_BracketRight, Qt.Key_BraceLeft, Qt.Key_BraceRight}
ALIGN = ("left", "center", "right", "top", "middle", "bottom")


class Board(QWidget):
    """``edited``: something is different (while the mouse is down too). ``picked``: other objects are chosen."""
    edited = Signal(bool)           # True when the hand is off it
    picked = Signal()
    wants_text = Signal(object)     # a text was double-clicked, or None and a place for a new one is in ``text_at``
    tooled = Signal(str)            # another tool, by a key
    colored = Signal(str)           # a color was picked up
    swapped = Signal()
    sized = Signal(int)
    solid = Signal(int)             # the opacity by a number key, in percent
    help = Signal()
    dropped = Signal(str)           # a picture file
    clip: list = []                 # what was copied, for every board

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 260)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.objects: list = []
        self.tool, self.shape = "brush", "Star"
        self.color, self.size, self.line, self.line_color, self.filled = "#ffffff", 26, 0, "#000000", True
        self.color2, self.grad, self.brush, self.opacity = "#1f8fd6", "", dict(BRUSHES["Pen"]), 1.0
        self.smooth, self.symmetry, self.grid, self.snap = .35, "", False, True
        self.ground = "#6e737b"
        self.sel: list = []
        self.undone: list = []
        self.done: list = []
        self.holds, self.here, self.text_at, self.pressure = "", None, None, None
        self.zoom, self.shift_by = 1.0, QPointF(0, 0)
        self.nodes: list = []           # of the path that is being drawn
        self.lines: list = []           # what it is in line with now: ("x" or "y", where)
        self.last_end = None
        self._still = None              # the picture of all that does not move now
        self._pix = None
        self._tag = ("", 0.0)
        self._space = False
        self._fresh_objects: list = []
        self.wait = QTimer(self, singleShot=True, interval=550, timeout=self._make_clean)

    # ------------------------------------------------------------ contents
    def load(self, objects) -> None:
        self.objects = copy.deepcopy(list(objects or []))
        self.sel, self.done, self.undone, self.holds, self.nodes, self.last_end = [], [], [], "", [], None
        self.fit()
        self._fresh()
        self.picked.emit()

    def _fresh(self):
        self._pix = None
        self.update()

    def keep(self, tag: str = ""):
        """Remembers how it is now, before a change. A slider that is moved (``tag``) makes one step, not a hundred."""
        now = time.monotonic()
        same = tag and self._tag[0] == tag and now - self._tag[1] < 1.0
        self._tag = tag, now
        if not same:
            self.done = self.done[-60:] + [copy.deepcopy(self.objects)]
            self.undone = []

    def _changed(self, still=True):
        self._fresh()
        self.edited.emit(still)

    def _back(self, a, b):
        if not a or self.holds:
            return
        b.append(self.objects)
        self.objects = a.pop()
        self.sel, self._tag = [], ("", 0.0)
        self.picked.emit()
        self._changed()

    def undo(self):
        if self.nodes and not self.holds:               # one step back in the path that is being drawn
            self.nodes.pop()
            self.update()
            return
        self._back(self.done, self.undone)

    def redo(self):
        self._back(self.undone, self.done)

    # ------------------------------------------------------------ what is chosen
    @property
    def current(self):
        return self.sel[-1] if self.sel and self.sel[-1] < len(self.objects) else None

    def chosen(self):
        return self.objects[self.current] if self.current is not None else None

    def chosen_all(self) -> list:
        return [self.objects[i] for i in sorted(self.sel) if i < len(self.objects)]

    def with_group(self, i: int) -> list:
        g = self.objects[i].get("g")
        return [i] if not g else [k for k, o in enumerate(self.objects) if o.get("g") == g and not o.get("lock")]

    def choose(self, i) -> None:
        """An index, several, or None."""
        self.sel = [] if i is None else list(i) if isinstance(i, (list, tuple, set)) else self.with_group(i)
        self.picked.emit()
        self.update()

    def choose_all(self) -> None:
        self.choose([i for i, o in enumerate(self.objects) if o["k"] != "erase" and not o.get("lock") and not o.get("hide")])

    def _new_group(self) -> int:
        return max([o.get("g") or 0 for o in self.objects] + [0]) + 1

    def _put_in(self, new: list, grouped=False) -> None:
        if grouped and len(new) > 1:
            g = self._new_group()
            for o in new:
                o["g"] = g
        n = len(self.objects)
        self.objects += new
        self.sel = list(range(n, n + len(new)))
        self.picked.emit()
        self._changed()

    def add(self, o: dict) -> None:
        self.keep()
        at = self.text_at or (BOARD / 2, BOARD / 2)
        self.text_at = None
        self._put_in([copy.deepcopy(x) for x in copies({"x": at[0], "y": at[1], "a": 0, **o}, self.symmetry)], True)

    def add_picture(self, o: dict, wide: float = 520) -> None:
        w, h = picture_size(o)
        k = wide / max(w, h)
        self.add({"k": "picture", "w": w * k, "h": h * k, **o})

    def set_text(self, text: dict, o=None) -> None:
        """A new text, or other words in one that is there: its letters keep their height."""
        if o is None:
            w, h = picture_size({"text": text})
            k = min(700 / w, 400 / h)
            self.add({"k": "text", "text": text, "w": w * k, "h": h * k})
            return
        self.keep()
        self._retext(o, text)
        self._changed()

    @staticmethod
    def _retext(o: dict, text: dict) -> None:
        w0, h0 = picture_size(o)
        o["text"] = text
        w, h = picture_size(o)
        o["w"], o["h"] = w * o["w"] / w0, h * o["h"] / h0

    def change(self, **k) -> None:
        """Another look for all that is chosen. None takes a property away."""
        if not self.sel:
            return
        self.keep("change " + " ".join(sorted(k)))
        for o in self.chosen_all():
            for name, v in k.items():
                if v is None:
                    o.pop(name, None)
                else:
                    o[name] = v
        self._changed()

    def paint_with(self, o: dict, c: str, c2: str = "", grad: str = "") -> None:
        """Gives one object other colors, without remembering a step."""
        more = {"c2": c2, "grad": grad} if grad else {}
        if o["k"] == "text":
            t = {k: v for k, v in o["text"].items() if k not in ("color2", "grad")}
            self._retext(o, {**t, "color": c, **({"color2": c2, "grad": grad} if grad else {})})
        elif o["k"] != "picture":
            outline = o["k"] in ("shape", "path") and not o.get("filled", True) or o["k"] == "path" and not o["closed"]
            for name in ("c2", "grad"):
                o.pop(name, None)
            o.update(c=c, **more)
            if outline:
                o["lc"] = c

    def colors(self) -> list:
        """All colors on the board, the most used first."""
        n: dict = {}
        for o in self.objects:
            got = {o["text"].get("color"), o["text"].get("color2"), o["text"].get("outline_color") if o["text"].get("outline") else None} \
                if o["k"] == "text" else {o.get("c") if o.get("filled", True) else None, o.get("c2") if o.get("grad") else None,
                                          o.get("lc") if o.get("line") else None} if o["k"] not in ("picture", "erase") else set()
            for c in got - {None, ""}:
                n[c.lower()] = n.get(c.lower(), 0) + 1
        return sorted(n, key=lambda c: -n[c])

    def recolor(self, old: str, new: str) -> None:
        """One color becomes another everywhere."""
        self.keep()
        for o in self.objects:
            if o["k"] == "text":
                self._retext(o, {k: new if k in ("color", "color2", "outline_color") and str(v).lower() == old.lower() else v
                                 for k, v in o["text"].items()})
            else:
                for k in ("c", "c2", "lc"):
                    if str(o.get(k)).lower() == old.lower():
                        o[k] = new
        self._changed()

    def remove(self):
        gone = {i for i in self.sel if not self.objects[i].get("lock")}
        if gone:
            self.keep()
            self.objects = [o for i, o in enumerate(self.objects) if i not in gone]
            self.choose(None)
            self._changed()

    def _fresh_groups(self, new: list) -> list:
        """Copies are not in the group of what they were made from."""
        to: dict = {}
        for o in new:
            if o.get("g"):
                o["g"] = to.setdefault(o["g"], self._new_group() + len(to))
        return new

    def double(self, by: float = 40):
        if self.sel:
            new = self._fresh_groups(copy.deepcopy(self.chosen_all()))
            for o in new:
                o["x"], o["y"] = o["x"] + by, o["y"] + by
            self.keep()
            self._put_in(new)

    def copy(self, cut=False):
        if self.sel:
            Board.clip = copy.deepcopy(self.chosen_all())
            QGuiApplication.clipboard().clear()         # what is copied last is what is pasted
            if cut:
                self.remove()

    def paste(self):
        im = QGuiApplication.clipboard().image()
        if not im.isNull():                             # a picture from another program
            self.add_picture({"png": packed(from_qimage(im))})
        elif Board.clip:
            new = self._fresh_groups(copy.deepcopy(Board.clip))
            for o in new:
                o["x"], o["y"] = o["x"] + 30, o["y"] + 30
            self.keep()
            self._put_in(new)

    def shift(self, step: int) -> None:
        """One further to the front (1) or back (-1), or all the way (2, -2)."""
        if not self.sel:
            return
        mine, sel = [self.objects[i] for i in sorted(self.sel)], set(self.sel)
        rest = [o for i, o in enumerate(self.objects) if i not in sel]
        at = {2: len(rest), -2: 0}.get(step)
        if at is None:
            below = sum(i not in sel for i in range(min(sel) if step < 0 else max(sel)))
            at = max(0, min(len(rest), below + step))
        self.keep()
        self.objects = rest[:at] + mine + rest[at:]
        self.sel = list(range(at, at + len(mine)))
        self.picked.emit()
        self._changed()

    def order(self, indices: list) -> None:
        """Another order, from the back to the front."""
        if sorted(indices) == list(range(len(self.objects))) and indices != sorted(indices):
            self.keep()
            sel = {id(self.objects[i]) for i in self.sel}
            self.objects = [self.objects[i] for i in indices]
            self.sel = [i for i, o in enumerate(self.objects) if id(o) in sel]
            self._changed()
            self.picked.emit()

    def set_flag(self, i: int, name: str, on: bool) -> None:
        """Hides or locks one object."""
        self.keep()
        if on:
            self.objects[i][name] = True
            self.sel = [k for k in self.sel if k != i]
        else:
            self.objects[i].pop(name, None)
        self._changed()
        self.picked.emit()

    def group(self, on=True) -> None:
        if len(self.sel) > 1 or not on and self.sel:
            self.keep()
            g = self._new_group()
            for o in self.chosen_all():
                if on:
                    o["g"] = g
                else:
                    o.pop("g", None)
            self._changed()
            self.picked.emit()

    def clear(self):
        if self.objects:
            self.keep()
            self.objects = []
            self.choose(None)
            self._changed()

    # ------------------------------------------------------------ arranging
    def _units(self) -> list:
        """What is chosen, a group as one thing."""
        out: dict = {}
        for i in sorted(self.sel):
            o = self.objects[i]
            out.setdefault(o.get("g") or "one %d" % i, []).append(o)
        return list(out.values())

    def align(self, how: str) -> None:
        """Several things with each other, a single one with the board."""
        units = self._units()
        if not units:
            return
        self.keep()
        box = bounds(self.chosen_all()) if len(units) > 1 else (0, 0, BOARD, BOARD)
        k = 0 if how in ("left", "center", "right") else 1
        f = {"left": 0, "top": 0, "center": .5, "middle": .5}.get(how, 1)
        for u in units:
            b = bounds(u)
            d = box[k] + (box[k + 2] - box[k]) * f - b[k] - (b[k + 2] - b[k]) * f
            for o in u:
                o["xy"[k]] += d
        self._changed()

    def distribute(self, across=True) -> None:
        """The same gap between all of them; the outer ones stay."""
        k = 0 if across else 1
        units = sorted(self._units(), key=lambda u: sum(bounds(u)[k::2]))
        if len(units) < 3:
            return
        self.keep()
        b = [bounds(u) for u in units]
        gap = (max(x[k + 2] for x in b) - b[0][k] - sum(x[k + 2] - x[k] for x in b)) / (len(b) - 1)
        at = b[0][k]
        for u, x in zip(units, b):
            for o in u:
                o["xy"[k]] += at - x[k]
            at += x[k + 2] - x[k] + gap
        self._changed()

    def flip(self, across=True) -> None:
        if self.sel:
            self.keep()
            b = bounds(self.chosen_all())
            for i in self.sel:
                self.objects[i] = mirrored(self.objects[i], x=(b[0] + b[2]) / 2) if across else mirrored(
                    self.objects[i], y=(b[1] + b[3]) / 2)
            self._changed()

    def repeat(self, how: str, count: int, rows: int = 1, gap: float = 20) -> None:
        """What is chosen again and again: "circle" around the middle of the board, "grid" or "brick" in rows."""
        src = copy.deepcopy(self.chosen_all())
        if not src or count * rows < 2:
            return
        self.keep()
        sel = set(self.sel)
        self.objects = [o for i, o in enumerate(self.objects) if i not in sel]
        new = []
        b = bounds(src)
        w, h, m = b[2] - b[0], b[3] - b[1], BOARD / 2
        if how == "circle":
            if abs((b[0] + b[2]) / 2 - m) + abs((b[1] + b[3]) / 2 - m) < .5 * max(w, h):         # in the middle: out to the edge
                k = min(1.0, 300 / max(w, h))
                for o in src:
                    self._scale(o, k, m, m)
                    o["y"] -= 330
            new = [turned(o, 360 / count * i, m, m) for i in range(count) for o in src]
        else:
            wide, high = count * (w + gap) - gap + ((w + gap) / 2 if how == "brick" and rows > 1 else 0), rows * (h + gap) - gap
            k = min(1.0, 960 / wide, 960 / high)
            for r in range(rows):
                for c in range(count):
                    for o in src:
                        n = copy.deepcopy(o)
                        n["x"] += c * (w + gap) - b[0] + ((w + gap) / 2 if how == "brick" and r % 2 else 0) - wide / 2
                        n["y"] += r * (h + gap) - b[1] - high / 2
                        self._scale(n, k, 0, 0)
                        n["x"], n["y"] = n["x"] + m, n["y"] + m
                        new.append(n)
        self._put_in([copy.deepcopy(o) for o in new], True)

    @staticmethod
    def _scale(o: dict, k: float, x: float, y: float) -> None:
        o.update(w=o["w"] * k, h=o["h"] * k, x=x + (o["x"] - x) * k, y=y + (o["y"] - y) * k)
        if o["k"] in ("shape", "path") and o.get("line"):
            o["line"] = o["line"] * k

    # ------------------------------------------------------------ showing it
    def fit(self) -> None:
        self.zoom, self.shift_by = 1.0, QPointF(0, 0)
        self.update()

    def zoom_to(self, zoom: float, at=None) -> None:
        at = at if at is not None else QPointF(self.width() / 2, self.height() / 2)
        q = self._at(at)
        self.zoom = float(np.clip(zoom, .4, 16))
        self.shift_by += at - self._on(q)
        self._fresh()

    def _frame(self) -> QRectF:
        n = max(20.0, min(self.width(), self.height()) - 24.0) * self.zoom
        return QRectF((self.width() - n) / 2 + self.shift_by.x(), (self.height() - n) / 2 + self.shift_by.y(), n, n)

    def _at(self, pos) -> QPointF:
        f = self._frame()
        return QPointF((pos.x() - f.x()) / f.width() * BOARD, (pos.y() - f.y()) / f.height() * BOARD)

    def _on(self, q) -> QPointF:
        f = self._frame()
        return QPointF(f.x() + q.x() / BOARD * f.width(), f.y() + q.y() / BOARD * f.height())

    def _corners(self) -> list:
        """Of the frame around what is chosen, on the board."""
        sel = self.chosen_all()
        if len(sel) == 1:
            return corners(sel[0])
        x0, y0, x1, y1 = bounds(sel)
        return [QPointF(x0, y0), QPointF(x1, y0), QPointF(x1, y1), QPointF(x0, y1)]

    def _handles(self):
        if not self.sel or self.tool != "select" or not self.chosen_all() or any(o.get("lock") for o in self.chosen_all()):
            return None
        c = [self._on(q) for q in self._corners()]
        top, mid = (c[0] + c[1]) / 2, (c[0] + c[2]) / 2
        d = top - mid
        n = max(1e-6, (d.x() ** 2 + d.y() ** 2) ** .5)
        return c, top, top + d / n * 24, mid

    def _pixels(self) -> int:
        return int(min(2600, max(64, self._frame().width() * self.devicePixelRatioF())))

    def picture(self) -> QImage:
        n = self._pixels()
        if self._pix is None or self._pix.width() != n:
            if self._still is not None and self._still.width() == n:
                self._pix = self._still.copy()          # only what is under the hand is new
                q = QPainter(self._pix)
                q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                compose(q, self._fresh_objects, n)
                q.end()
            else:
                self._pix = draw_all(self.objects, n)
        return self._pix

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#26282c"))
        f = self._frame()
        p.fillRect(f, QColor(self.ground))
        faint = QPen(QColor(255, 255, 255, 40), 1, Qt.DashLine)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        for i in range(1, 20) if self.grid else ():
            p.drawLine(self._on(QPointF(i * 50, 0)), self._on(QPointF(i * 50, BOARD)))
            p.drawLine(self._on(QPointF(0, i * 50)), self._on(QPointF(BOARD, i * 50)))
        im = self.picture()
        p.drawImage(f, im, QRectF(im.rect()))
        self._guides(p, faint)
        if not self.objects and not self.nodes:
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(self.rect(), Qt.AlignCenter, "Draw here, or add a shape, text or picture.\nYou see it on the clothing at once.\n"
                                                    "Hold still at the end of a line for a clean shape.")
        amber = QPen(QColor("#ffb14a"), 1.4)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#ff4fa0"), 1.2))
        for kind, v in self.lines:
            a, b = (QPointF(v, 0), QPointF(v, BOARD)) if kind == "x" else (QPointF(0, v), QPointF(BOARD, v))
            p.drawLine(self._on(a), self._on(b))
        got = self._handles()
        if got:
            c, top, knob, _mid = got
            if len(self.sel) > 1:
                p.setPen(QPen(QColor(255, 177, 74, 120), 1))
                for o in self.chosen_all():
                    p.drawPolygon(QPolygonF([self._on(q) for q in corners(o)]))
            for pen in (QPen(QColor(0, 0, 0, 130), 3), amber):
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(QPolygonF(c))
                p.drawLine(top, knob)
            p.setPen(QPen(QColor(0, 0, 0, 160), 1.2))
            p.setBrush(QColor("#ffb14a"))
            for q in c:
                p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))
            p.drawEllipse(knob, 6, 6)
        elif self.tool in ("brush", "erase") and self.here is not None and not self._space:
            r = self.size / 2 / BOARD * f.width()
            p.setPen(amber)
            p.drawEllipse(self.here, r, r)
        if self.holds == "box":
            p.setPen(QPen(QColor("#ffb14a"), 1, Qt.DashLine))
            p.setBrush(QColor(255, 177, 74, 30))
            p.drawRect(QRectF(self._on(self.from_), self.here).normalized())
        if self.tool == "pen":
            self._paint_nodes(p, amber)
        p.end()

    def _guides(self, p, faint):
        p.setPen(faint)
        m, s = BOARD / 2, self.symmetry
        if s:
            p.setPen(QPen(QColor(90, 200, 255, 150), 1.2))
        if s[:1] in ("r", "m"):
            n = int(s[1:])
            for i in range(n):
                t = 2 * np.pi * i / n - np.pi / 2
                p.drawLine(self._on(QPointF(m, m)), self._on(QPointF(m + 700 * np.cos(t), m + 700 * np.sin(t))))
            return
        if s != "h":
            p.drawLine(self._on(QPointF(m, 0)), self._on(QPointF(m, BOARD)))
        if s != "v":
            p.drawLine(self._on(QPointF(0, m)), self._on(QPointF(BOARD, m)))

    # ------------------------------------------------------------ the pen
    def _path_nodes(self) -> list:
        """Of the path that is being drawn, or of the one that is chosen."""
        if self.nodes:
            return self.nodes
        o = self.chosen()
        return board_nodes(o) if o is not None and o["k"] == "path" and len(self.sel) == 1 else []

    def _paint_nodes(self, p, pen):
        nodes = self._path_nodes()
        if not nodes:
            return
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if self.nodes:
            t = QTransform()
            f = self._frame()
            t.translate(f.x(), f.y())
            t.scale(f.width() / BOARD, f.height() / BOARD)
            more = [[self._at(self.here).x(), self._at(self.here).y(), 0, 0, 0, 0]] if self.here is not None and not self.holds else []
            p.drawPath(t.map(node_path(nodes + more, False)))
        for n in nodes:
            q = self._on(QPointF(n[0], n[1]))
            for i in (2, 4):
                if n[i] or n[i + 1]:
                    h = self._on(QPointF(n[0] + n[i], n[1] + n[i + 1]))
                    p.drawLine(q, h)
                    p.setBrush(QColor("#ffffff"))
                    p.drawEllipse(h, 3.5, 3.5)
            p.setBrush(QColor("#ffb14a"))
            p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))

    def finish_path(self, closed=False) -> None:
        nodes, self.nodes = self.nodes, []
        self.holds = ""
        if len(nodes) > 1:
            o = path_object(nodes, closed, c=self.color, filled=self.filled and closed, line=self.line, lc=self.line_color,
                            **self._gradient(), **({"o": self.opacity} if self.opacity < 1 else {}))
            if not o["filled"] and not o["line"]:
                o.update(line=self.size, lc=self.color)
            self.keep()
            self._put_in([copy.deepcopy(x) for x in copies(o, self.symmetry)], True)
        self.update()

    def _press_pen(self, pos, q, e) -> None:
        nodes = self._path_nodes()
        for i, n in enumerate(nodes):
            if _far(pos, self._on(QPointF(n[0], n[1]))) < 9:
                if self.nodes and i == 0 and len(nodes) > 2:
                    self.finish_path(True)
                    return
                if not self.nodes:
                    self._grab_node(nodes, i, 0)
                    return
            for h in (2, 4):
                if not self.nodes and (n[h] or n[h + 1]) and _far(pos, self._on(QPointF(n[0] + n[h], n[1] + n[h + 1]))) < 8:
                    self._grab_node(nodes, i, h)
                    return
        if not self.nodes and self.sel:
            self.choose(None)
        if e.modifiers() & Qt.ShiftModifier and self.nodes:
            q = _straight(QPointF(*self.nodes[-1][:2]), q)
        self.nodes.append([q.x(), q.y(), 0, 0, 0, 0])
        self.holds = "node"

    def _grab_node(self, nodes, i, h):
        self.keep()
        self.holds, self.was = "bend", (nodes, i, h)

    # ------------------------------------------------------------ the hand
    def _under(self, pos):
        q = self._at(pos)
        im = self.picture()
        for i in range(len(self.objects) - 1, -1, -1):
            o = self.objects[i]
            if o["k"] == "erase" or o.get("lock") or o.get("hide") or not QPolygonF(corners(o)).containsPoint(q, Qt.OddEvenFill):
                continue
            if o["k"] in ("stroke", "path", "shape") and o["w"] * o["h"] > 900:        # only where there is something of it
                t, ok = _place(o).inverted()
                near = max(12.0, 9 / im.width() * BOARD)
                if ok and not _touches(o, t.map(q), near):
                    continue
            return i
        return None

    def _gradient(self) -> dict:
        return {"c2": self.color2, "grad": self.grad} if self.grad else {}

    def begin(self, q, shift=False) -> None:
        """The brush or eraser goes down at a place of the board."""
        n = self._pixels()
        self._still = self._pix.copy() if self._pix is not None and self._pix.width() == n else draw_all(self.objects, n)
        look = {k: v for k, v in self.brush.items() if k != "o"}
        o = {"k": "stroke" if self.tool == "brush" else "erase", "pts": [[q.x(), q.y()]], "x": 0, "y": 0, "a": 0,
             "w": 1, "h": 1, "w0": 1, "h0": 1, "c": self.color, "size": self.size, **look, **self._gradient()}
        o["o"] = self.opacity * self.brush.get("o", 1)
        if o["k"] == "erase":
            o = {k: v for k, v in o.items() if k not in ("c", "c2", "grad", "taper")}
        if self.pressure is not None:
            o["press"] = [self.pressure]
        if shift and self.last_end is not None:         # a straight line from where the last one ended
            o["pts"] = [list(self.last_end), [q.x(), q.y()]]
            o.pop("press", None)
        self._stroke, self.sel, self.holds, self._smooth_at = o, [], "draw", np.array([q.x(), q.y()])
        self._raw = [[q.x(), q.y()]]
        self._ink_changed(False)

    def _ink_changed(self, still):
        o = self._stroke
        if o.get("grad") and "pts" in o:                # a gradient runs over the size it has so far
            o = dict(o)
            _fitted(o, np.array(o["pts"], float))
        self._fresh_objects = copies(o, self.symmetry)
        self._fresh()
        if not still:
            self.edited.emit(False)

    def live(self) -> list:
        """All objects, with what is under the hand."""
        return self.objects + (self._fresh_objects if self.holds in ("draw", "clean") else [])

    def go(self, q, shift=False) -> None:
        if self.holds != "draw":
            return
        raw = np.array([q.x(), q.y()])
        if np.abs(raw - self._raw[-1]).sum() > 3:
            self.wait.start()                           # it moves: not a clean shape yet
        self._raw.append([q.x(), q.y()])
        self._shift = shift
        self._smooth_at = self._smooth_at + (raw - self._smooth_at) * (1 - .92 * self.smooth)
        pts = self._stroke["pts"]
        if np.abs(self._smooth_at - pts[-1]).sum() > 2:
            pts.append([float(v) for v in self._smooth_at])
            if "press" in self._stroke:
                self._stroke["press"].append(self.pressure if self.pressure is not None else self._stroke["press"][-1])
            self._ink_changed(False)

    def _make_clean(self) -> None:
        """The hand rests at the end of a line: it becomes the shape that was meant."""
        if self.holds != "draw" or self._stroke["k"] != "stroke":
            return
        o = clean_shape(self._raw, self.size, self.color, getattr(self, "_shift", False))
        if o is not None:
            for k in ("o", "worn"):
                if self._stroke.get(k) and self._stroke[k] != 1:
                    o[k] = self._stroke[k]
            self._stroke, self.holds = o, "clean"
            self._ink_changed(False)

    def end(self) -> None:
        self.wait.stop()
        held, self.holds, self._still, self._fresh_objects = self.holds, "", None, []
        if held not in ("draw", "clean"):
            return
        o = self._stroke
        if held == "draw":
            last = self._raw[-1]                        # smoothing lags behind: the line still ends where the hand did
            if np.abs(np.array(last) - o["pts"][-1]).sum() > 1:
                o["pts"].append([float(v) for v in last])
                if "press" in o:
                    o["press"].append(o["press"][-1])
            self.last_end = tuple(last)
            _fitted(o, np.array(o["pts"], float))
        if o.get("o") == 1:
            o.pop("o")
        self.keep()
        new = [copy.deepcopy(x) for x in copies(o, self.symmetry)]
        if len(new) > 1:
            g = self._new_group()
            for x in new:
                x["g"] = g
        self.objects += new
        self._changed()

    def _pick(self, pos) -> None:
        im, f = self.picture(), self._frame()
        x, y = int((pos.x() - f.x()) / f.width() * im.width()), int((pos.y() - f.y()) / f.height() * im.height())
        c = im.pixelColor(x, y) if 0 <= x < im.width() and 0 <= y < im.height() else QColor(0, 0, 0, 0)
        self.color = c.name() if c.alpha() > 60 else self.ground
        self.colored.emit(self.color)

    def tabletEvent(self, e):
        # the mouse events that follow draw the line: here only how hard the pen is pressed is noted
        self.pressure = None if e.type() == QEvent.TabletRelease else max(.08, float(e.pressure())) if e.pressure() > 0 else None
        e.ignore()

    def mousePressEvent(self, e):
        self.setFocus()
        pos, q = e.position(), self._at(e.position())
        if e.button() in (Qt.MiddleButton, Qt.RightButton) or e.button() == Qt.LeftButton and (self._space or self.tool == "hand"):
            self.holds, self.grip = "pan", pos
            return
        if e.button() != Qt.LeftButton:
            return
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        self.from_, self.here = q, pos
        if self.tool == "pick" or e.modifiers() & Qt.AltModifier and self.tool != "select":
            self._pick(pos)
        elif self.tool in ("brush", "erase"):
            self.begin(q, shift)
        elif self.tool == "pen":
            self._press_pen(pos, q, e)
            self.update()
        elif self.tool == "text":
            self.text_at = q.x(), q.y()
            self.wants_text.emit(None)
            self.text_at = None
        elif self.tool == "fill":
            i = self._under(pos)
            if i is not None and self.objects[i]["k"] != "picture":
                self.keep()
                self.paint_with(self.objects[i], self.color, self.color2, self.grad)
                self._changed()
        elif self.tool == "shape":
            self.keep()
            if self.snap:
                q = self.from_ = self._snapped_point(q)
            o = {"k": "shape", "shape": self.shape, "x": q.x(), "y": q.y(), "w": 1, "h": 1, "a": 0, "c": self.color,
                 "filled": self.filled or self.shape == "Line", "line": self.line, "lc": self.line_color, **self._gradient()}
            if self.opacity < 1:
                o["o"] = self.opacity
            if not o["filled"] and not o["line"]:
                o["line"] = max(4, self.size)
                o["lc"] = self.color
            n = len(self.objects)
            self.objects += copies(o, self.symmetry)
            self.sel, self.holds = [n], "span"
        else:
            self._press_select(pos, q, e)

    def _press_select(self, pos, q, e):
        got = self._handles()
        if got:
            c, _top, knob, mid = got
            near = min(range(4), key=lambda i: _far(pos, c[i]))
            if _far(pos, knob) < 11 or _far(pos, c[near]) < 11:
                self.keep()
                self.holds = "turn" if _far(pos, knob) < 11 else "size"
                self.was = copy.deepcopy(self.chosen_all()), self._at(mid), q, self._at(c[(near + 2) % 4])
                return
        i = self._under(pos)
        add = e.modifiers() & Qt.ShiftModifier
        if i is None:
            if not add:
                self.choose(None)
            self.holds, self.was = "box", list(self.sel)
            return
        mine = [i] if e.modifiers() & Qt.ControlModifier else self.with_group(i)       # Ctrl: one thing out of a group
        if add:
            self.choose([k for k in self.sel if k not in mine] if i in self.sel else self.sel + mine)
        elif i not in self.sel or e.modifiers() & Qt.ControlModifier:
            self.choose(mine)
        if self.sel:
            self.holds = "wait"

    def _snap_lines(self) -> tuple[list, list]:
        """Where things can be in line: the board, and all that is not chosen."""
        sel = set(self.sel)
        xs, ys = [0, BOARD / 2, BOARD], [0, BOARD / 2, BOARD]
        for i, o in enumerate(self.objects):
            if i not in sel and o["k"] != "erase" and not o.get("hide"):
                b = bounds([o])
                xs += [b[0], (b[0] + b[2]) / 2, b[2]]
                ys += [b[1], (b[1] + b[3]) / 2, b[3]]
        if self.grid:
            xs, ys = xs + list(range(0, 1001, 50)), ys + list(range(0, 1001, 50))
        return xs, ys

    def _snapped(self, b) -> tuple[float, float]:
        """How far to move a box so that it is in line with something near."""
        near, out, self.lines = 6 / self._frame().width() * BOARD, [], []
        for k, lines in enumerate(self._snap_lines()):
            best = min(((abs(v - at), v - at, v) for v in lines for at in (b[k], (b[k] + b[k + 2]) / 2, b[k + 2])), key=lambda t: t[0])
            out.append(best[1] if best[0] < near else 0.0)
            if best[0] < near:
                self.lines.append(("xy"[k], best[2]))
        return out[0], out[1]

    def _snapped_point(self, q):
        d = self._snapped((q.x(), q.y(), q.x(), q.y()))
        return QPointF(q.x() + d[0], q.y() + d[1])

    def mouseMoveEvent(self, e):
        self.here = pos = e.position()
        q, shift, free = self._at(pos), bool(e.modifiers() & Qt.ShiftModifier), bool(e.modifiers() & Qt.ControlModifier)
        if self.holds == "pan":
            self.shift_by += pos - self.grip
            self.grip = pos
        elif self.holds in ("draw", "clean"):
            self.go(q, shift)
        elif self.holds == "node":
            n = self.nodes[-1]
            if _far(pos, self._on(QPointF(n[0], n[1]))) > 4:
                n[2:] = [n[0] - q.x(), n[1] - q.y(), q.x() - n[0], q.y() - n[1]]
        elif self.holds == "bend":
            self._bend(q, bool(e.modifiers() & Qt.AltModifier))
        elif self.holds == "span":
            self._span(q, shift, free)
        elif self.holds in ("wait", "move"):
            if self.holds == "wait":
                if _far(pos, self._on(self.from_)) < 3:
                    return
                self.keep()
                if e.modifiers() & Qt.AltModifier:      # a copy is moved, the thing itself stays
                    new = self._fresh_groups(copy.deepcopy(self.chosen_all()))
                    n = len(self.objects)
                    self.objects += new
                    self.sel = list(range(n, n + len(new)))
                    self.picked.emit()
                self.holds, self.was = "move", copy.deepcopy(self.chosen_all())
            dx, dy = q.x() - self.from_.x(), q.y() - self.from_.y()
            if shift:
                dx, dy = (dx, 0) if abs(dx) > abs(dy) else (0, dy)
            self.lines = []
            if self.snap and not free:
                b = bounds(self.was)
                sx, sy = self._snapped((b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy))
                dx, dy = dx + sx, dy + sy
            for o, w in zip(self.chosen_all(), self.was):
                o["x"], o["y"] = w["x"] + dx, w["y"] + dy
            self._changed(False)
        elif self.holds == "turn":
            was, mid, start, _far_corner = self.was
            a = _angle(q, mid) - _angle(start, mid)
            first = was[0].get("a", 0) if len(was) == 1 else 0
            whole = (first + a + 180) % 360 - 180
            step = 15 if shift else 90
            if shift or abs(whole - round(whole / 90) * 90) < 3:
                a += round(whole / step) * step - whole
            for i, w in zip(sorted(self.sel), was):
                self.objects[i].update({k: v for k, v in turned(w, a, mid.x(), mid.y()).items() if k in ("x", "y", "a")})
            self._changed(False)
        elif self.holds == "size":
            self._resize(q, shift, bool(e.modifiers() & Qt.AltModifier))
        self.update()

    def _resize(self, q, shift, middle):
        """From the far corner, or with Alt from the middle. A single shape can be made wider or higher only."""
        was, mid, start, fixed = self.was
        if middle:
            fixed = mid
        sel = self.chosen_all()
        if len(was) == 1 and was[0]["k"] == "shape" and not shift:
            o, w = sel[0], was[0]
            back = QTransform()
            back.rotate(-w.get("a", 0))
            a, b = back.map(start - fixed), back.map(q - fixed)
            kx, ky = (max(.01, b.x() / a.x()) if abs(a.x()) > 1 else 1), (max(.01, b.y() / a.y()) if abs(a.y()) > 1 else 1)
            o["w"], o["h"] = max(4, w["w"] * kx), max(4, w["h"] * ky)
            m = back.map(QPointF(w["x"], w["y"]) - fixed)
            m = back.inverted()[0].map(QPointF(m.x() * o["w"] / w["w"], m.y() * o["h"] / w["h"])) + fixed
            o["x"], o["y"] = m.x(), m.y()
        else:
            k = max(.03, _far(q, fixed) / max(1, _far(start, fixed)))
            for o, w in zip(sel, was):
                o.update(copy.deepcopy(w))
                self._scale(o, k, fixed.x(), fixed.y())
        self._changed(False)

    def _bend(self, q, alone):
        nodes, i, h = self.was
        n = nodes[i]
        if h == 0:
            n[0], n[1] = q.x(), q.y()
        else:
            n[h], n[h + 1] = q.x() - n[0], q.y() - n[1]
            o = 6 - h
            if not alone and (n[o] or n[o + 1]):        # the other side stays in line, so that the curve has no corner
                k = (n[o] ** 2 + n[o + 1] ** 2) ** .5 / max(1e-6, (n[h] ** 2 + n[h + 1] ** 2) ** .5)
                n[o], n[o + 1] = -n[h] * k, -n[h + 1] * k
        old = self.chosen()
        self.objects[self.current] = {**{k: v for k, v in old.items() if k != "fx"},
                                      **path_object(nodes, old["closed"])}
        self._changed(False)

    def _span(self, q, shift, free):
        o, a = self.objects[self.sel[0]], self.from_
        if self.snap and not free and self.shape != "Line":
            q = self._snapped_point(q)
        w, h = abs(q.x() - a.x()), abs(q.y() - a.y())
        if self.shape == "Line":
            if shift:
                q = _straight(a, q)
            o.update(w=max(1, _far(a, q)), h=max(3, self.size), a=_angle(q, a))
        else:
            if shift:
                w = h = max(w, h)
                q = QPointF(a.x() + w * (1 if q.x() > a.x() else -1), a.y() + h * (1 if q.y() > a.y() else -1))
            o.update(w=max(1, w), h=max(1, h))
        o.update(x=(a.x() + q.x()) / 2, y=(a.y() + q.y()) / 2)
        self.objects[self.sel[0]:] = copies(o, self.symmetry)
        self._changed(False)

    def mouseReleaseEvent(self, _e):
        if self.holds in ("draw", "clean"):
            self.end()
            return
        held, self.holds, self.lines = self.holds, "", []
        if held == "span":
            i = self.sel[0]
            o = self.objects[i]
            if o["w"] < 5 and o["h"] < 5 or self.shape == "Line" and o["w"] < 5:       # only a click: one of a usual size
                o.update(w=260, h=260 if self.shape != "Line" else max(3, self.size), a=0)
            new = [copy.deepcopy(x) for x in copies(o, self.symmetry)]
            if len(new) > 1:
                g = self._new_group()
                for x in new:
                    x["g"] = g
            self.objects[i:] = new
            self.sel = list(range(i, i + len(new)))
            self.picked.emit()
        elif held == "box":
            b = QRectF(self.from_, self._at(self.here)).normalized()
            if b.width() > 4 or b.height() > 4:
                got = set(self.was)
                for i, o in enumerate(self.objects):
                    x = bounds([o])
                    if o["k"] != "erase" and not o.get("lock") and not o.get("hide") and b.intersects(QRectF(x[0], x[1], x[2] - x[0], x[3] - x[1])):
                        got |= set(self.with_group(i))
                self.choose(sorted(got))
        if held in ("span", "move", "turn", "size", "bend"):
            self._changed()
        self.update()

    def mouseDoubleClickEvent(self, e):
        i = self._under(e.position()) if self.tool == "select" else None
        if self.tool == "pen" and self.nodes:
            self.finish_path()
        elif i is not None and self.objects[i]["k"] == "text":
            self.wants_text.emit(self.objects[i])
        elif i is not None and self.objects[i]["k"] == "path":
            self.choose([i])
            self.tooled.emit("pen")
        else:
            self.mousePressEvent(e)

    def wheelEvent(self, e):
        self.zoom_to(self.zoom * 1.15 ** (e.angleDelta().y() / 120), e.position())

    def leaveEvent(self, _e):
        self.here = None
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasImage() or any(u.toLocalFile().lower().endswith(design_art.PICTURES) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        q = self._at(e.position())
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(design_art.PICTURES):
                self.text_at = q.x(), q.y()
                self.dropped.emit(u.toLocalFile())
                e.acceptProposedAction()

    # ------------------------------------------------------------ keys
    @staticmethod
    def wants(e) -> bool:
        """Keys that belong to the board and not to the main window."""
        if e.modifiers() & Qt.ControlModifier:
            return e.key() in CTRL_KEYS
        return e.key() in PLAIN_KEYS or e.key() in OTHER_KEYS

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and self.wants(e):
            e.accept()
            return True
        return super().event(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.unsetCursor() if self.tool == "select" else self.setCursor(Qt.CrossCursor)
        else:
            super().keyReleaseEvent(e)

    def keyPressEvent(self, e):
        k, ctrl, shift = e.key(), bool(e.modifiers() & Qt.ControlModifier), bool(e.modifiers() & Qt.ShiftModifier)
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(k)
        if self.holds and k != Qt.Key_Escape:
            return
        if ctrl:
            do = {Qt.Key_A: self.choose_all, Qt.Key_C: self.copy, Qt.Key_X: lambda: self.copy(True), Qt.Key_V: self.paste,
                  Qt.Key_D: self.double, Qt.Key_J: lambda: self.double(0), Qt.Key_G: lambda: self.group(not shift), Qt.Key_0: self._fit_key,
                  Qt.Key_Plus: lambda: self.zoom_to(self.zoom * 1.25), Qt.Key_Equal: lambda: self.zoom_to(self.zoom * 1.25),
                  Qt.Key_Minus: lambda: self.zoom_to(self.zoom / 1.25),
                  Qt.Key_BracketRight: lambda: self.shift(2 if shift else 1), Qt.Key_BracketLeft: lambda: self.shift(-2 if shift else -1),
                  Qt.Key_BraceRight: lambda: self.shift(2), Qt.Key_BraceLeft: lambda: self.shift(-2)}.get(k)
            do() if do else super().keyPressEvent(e)
        elif step and self.sel and self._handles():
            n = 1 if not shift else 10
            self.keep("nudge")
            for o in self.chosen_all():
                o["x"], o["y"] = o["x"] + step[0] * n, o["y"] + step[1] * n
            self._changed()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.nodes.pop() if self.nodes else self.remove()
            self.update()
        elif k in (Qt.Key_H, Qt.Key_V) and shift:
            self.flip(k == Qt.Key_H)
        elif k in PLAIN_KEYS:
            self.tooled.emit(PLAIN_KEYS[k])
        elif k == Qt.Key_X:
            self.swapped.emit()
        elif k in (Qt.Key_BracketLeft, Qt.Key_BracketRight):
            self.sized.emit(int(np.clip(round(self.size * (1.15 if k == Qt.Key_BracketRight else 1 / 1.15)
                                              + (1 if k == Qt.Key_BracketRight else -1)), 2, 200)))
        elif Qt.Key_0 <= k <= Qt.Key_9:
            self.solid.emit((k - Qt.Key_0) * 10 or 100)
        elif k == Qt.Key_Space:
            if not e.isAutoRepeat():
                self._space = True
                self.setCursor(Qt.OpenHandCursor)
                self.update()
        elif k in (Qt.Key_Return, Qt.Key_Enter) and self.nodes:
            self.finish_path()
        elif k == Qt.Key_Escape:
            if self.nodes:
                self.nodes, self.holds = [], ""
                self.update()
            elif not self.holds:
                self.choose(None)
        elif k == Qt.Key_Question:
            self.help.emit()
        else:
            super().keyPressEvent(e)

    def _fit_key(self):
        self.fit()
        self._fresh()


def _touches(o: dict, q, near: float) -> bool:
    """Whether a place (in the object's own measure) is on the line or in the filled shape."""
    if o["k"] == "stroke":
        a = np.array(o["pts"], float) * [o["w"] / o["w0"], o["h"] / o["h0"]]
        p = np.array([q.x(), q.y()])
        if len(a) > 1:
            d = np.diff(a, axis=0)
            t = np.clip(((p - a[:-1]) * d).sum(1) / np.maximum((d ** 2).sum(1), 1e-9), 0, 1)
            a = a[:-1] + d * t[:, None]
        return bool(np.hypot(*(a - p).T).min() < o["size"] / 2 + near)
    path = shape_path(o["shape"], o["w"], o["h"]) if o["k"] == "shape" else node_path(
        o["nodes"], o["closed"], o["w"] / o["w0"], o["h"] / o["h0"])
    if o.get("filled", True) and (o["k"] == "shape" or o["closed"]) and path.contains(q):
        return True
    r = QRectF(q.x() - near, q.y() - near, 2 * near, 2 * near)
    return path.intersects(r) and not path.contains(r) if o["k"] == "shape" or o["closed"] else path.intersects(r)


def _far(a, b) -> float:
    return ((a.x() - b.x()) ** 2 + (a.y() - b.y()) ** 2) ** .5


def _angle(pos, mid) -> float:
    return float(np.degrees(np.arctan2(pos.y() - mid.y(), pos.x() - mid.x())))


def _straight(a, b) -> QPointF:
    """The end of a line in steps of 15 degrees."""
    t, r = np.radians(round(_angle(b, a) / 15) * 15), _far(a, b)
    return QPointF(a.x() + r * np.cos(t), a.y() + r * np.sin(t))
