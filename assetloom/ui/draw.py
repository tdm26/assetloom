"""The drawing board of the Design Studio: brush, shapes, text and pictures. Everything on it stays an object that can be
moved, sized and turned; ``to_art`` makes the picture that goes on the clothing."""
from __future__ import annotations

import base64
import copy
import io

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from .. import design_art

BOARD = 1000.0                      # the board is this wide and high
SHAPES = ("Rectangle", "Rounded", "Ellipse", "Triangle", "Star", "Heart", "Line", "Arrow")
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
    return t


def paint(p: QPainter, o: dict) -> None:
    """One object. ``p`` must paint on a picture of its own, because the eraser takes away what is below it."""
    p.save()
    p.setTransform(_place(o), True)
    p.setOpacity(o.get("o", 1.0))
    if o["k"] in ("stroke", "erase"):
        if o["k"] == "erase":
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        kx, ky = o["w"] / o["w0"], o["h"] / o["h0"]
        pen = QPen(QColor(o.get("c") or "#000000"), o["size"] * (kx * ky) ** .5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        path = QPainterPath(QPointF(o["pts"][0][0] * kx, o["pts"][0][1] * ky))
        pts = [QPointF(x * kx, y * ky) for x, y in o["pts"]]
        for a, b in zip(pts[1:], pts[2:]):              # rounded between the places the mouse was seen at
            path.quadTo(a, (a + b) / 2)
        path.lineTo(pts[-1] if len(pts) > 1 else pts[0] + QPointF(.01, 0))
        p.setBrush(Qt.NoBrush)
        p.strokePath(path, pen)
    elif o["k"] == "shape":
        path = shape_path(o["shape"], o["w"], o["h"])
        if o.get("filled", True):
            p.fillPath(path, QColor(o["c"]))
        if o.get("line"):
            p.strokePath(path, QPen(QColor(o.get("lc") or "#000000"), o["line"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    else:
        im = _picture(o)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(-o["w"] / 2, -o["h"] / 2, o["w"], o["h"]), im, QRectF(im.rect()))
    p.restore()


def draw_all(objects: list, size: int, room: float = 0.0) -> QImage:
    """All objects on a clear picture. ``room``: also what is beside the board, up to there."""
    im = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    k = size / (BOARD + 2 * room)
    p.scale(k, k)
    p.translate(room, room)
    for o in objects:
        paint(p, o)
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
    m = o.get("size", 0) / 2 if o["k"] == "stroke" else 0
    w, h = max(o["w"] / 2 + m, 6), max(o["h"] / 2 + m, 6)
    return [t.map(QPointF(x * w, y * h)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


class Board(QWidget):
    """``edited``: something is different (while the mouse is down too). ``picked``: another object is chosen."""
    edited = Signal(bool)           # True when the hand is off it
    picked = Signal()
    wants_text = Signal(object)     # a text was double-clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.objects: list = []
        self.tool, self.shape = "brush", "Star"
        self.color, self.size, self.line, self.line_color, self.filled = "#ffffff", 26, 0, "#000000", True
        self.ground = "#6e737b"
        self.current = None
        self.undone: list = []
        self.done: list = []
        self.holds, self.here = "", None
        self._still = None              # the picture of all that does not move now
        self._pix = None

    # ------------------------------------------------------------ contents
    def load(self, objects) -> None:
        self.objects = copy.deepcopy(list(objects or []))
        self.current, self.done, self.undone, self.holds = None, [], [], ""
        self._fresh()
        self.picked.emit()

    def _fresh(self):
        self._pix = None
        self.update()

    def keep(self):
        """Remembers how it is now, before a change."""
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
        self.current = None
        self.picked.emit()
        self._changed()

    def undo(self):
        self._back(self.done, self.undone)

    def redo(self):
        self._back(self.undone, self.done)

    def chosen(self):
        return self.objects[self.current] if self.current is not None and self.current < len(self.objects) else None

    def choose(self, i) -> None:
        self.current = i
        self.picked.emit()
        self.update()

    def add(self, o: dict) -> None:
        self.keep()
        self.objects.append({"x": BOARD / 2, "y": BOARD / 2, "a": 0, **o})
        self.choose(len(self.objects) - 1)
        self._changed()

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
        w0, h0 = picture_size(o)
        o["text"] = text
        w, h = picture_size(o)
        o["w"], o["h"] = w * o["w"] / w0, h * o["h"] / h0
        self._changed()

    def change(self, **k) -> None:
        o = self.chosen()
        if o is not None:
            self.keep()
            o.update(k)
            self._changed()

    def remove(self):
        if self.chosen() is not None:
            self.keep()
            self.objects.pop(self.current)
            self.choose(None)
            self._changed()

    def double(self):
        o = self.chosen()
        if o is not None:
            n = copy.deepcopy(o)
            n["x"], n["y"] = o["x"] + 40, o["y"] + 40
            self.keep()
            self.objects.append(n)
            self.choose(len(self.objects) - 1)
            self._changed()

    def shift(self, step: int) -> None:
        """One further to the front or back."""
        o, i = self.chosen(), self.current
        if o is not None and 0 <= i + step < len(self.objects):
            self.keep()
            self.objects.insert(i + step, self.objects.pop(i))
            self.choose(i + step)
            self._changed()

    def clear(self):
        if self.objects:
            self.keep()
            self.objects = []
            self.choose(None)
            self._changed()

    # ------------------------------------------------------------ showing it
    def _frame(self) -> QRectF:
        n = max(20.0, min(self.width(), self.height()) - 24.0)
        return QRectF((self.width() - n) / 2, (self.height() - n) / 2, n, n)

    def _at(self, pos) -> QPointF:
        f = self._frame()
        return QPointF((pos.x() - f.x()) / f.width() * BOARD, (pos.y() - f.y()) / f.height() * BOARD)

    def _on(self, q) -> QPointF:
        f = self._frame()
        return QPointF(f.x() + q.x() / BOARD * f.width(), f.y() + q.y() / BOARD * f.height())

    def _handles(self):
        o = self.chosen()
        if o is None or self.tool != "select":
            return None
        c = [self._on(q) for q in corners(o)]
        top, mid = (c[0] + c[1]) / 2, self._on(QPointF(o["x"], o["y"]))
        d = top - mid
        n = max(1e-6, (d.x() ** 2 + d.y() ** 2) ** .5)
        return c, top, top + d / n * 24, mid

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#26282c"))
        f = self._frame()
        p.fillRect(f, QColor(self.ground))
        p.setPen(QPen(QColor(255, 255, 255, 40), 1, Qt.DashLine))
        p.drawLine(QPointF(f.center().x(), f.top()), QPointF(f.center().x(), f.bottom()))
        p.drawLine(QPointF(f.left(), f.center().y()), QPointF(f.right(), f.center().y()))
        n = max(64, int(f.width() * self.devicePixelRatioF()))
        if self._pix is None or self._pix.width() != n:
            if self.holds == "draw" and self._still is not None and self._still.width() == n:
                self._pix = self._still.copy()          # only the stroke under the hand is new
                q = QPainter(self._pix)
                q.setRenderHint(QPainter.Antialiasing)
                q.scale(n / BOARD, n / BOARD)
                paint(q, self.objects[-1])
                q.end()
            else:
                self._pix = draw_all(self.objects, n)
        p.drawImage(f, self._pix, QRectF(self._pix.rect()))
        if not self.objects:
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(f, Qt.AlignCenter, "Draw here, or add a shape, text or picture.\nYou see it on the clothing at once.")
        got = self._handles()
        if got:
            c, top, knob, _mid = got
            for pen in (QPen(QColor(0, 0, 0, 130), 3), QPen(QColor("#ffb14a"), 1.4)):
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(QPolygonF(c))
                p.drawLine(top, knob)
            p.setPen(QPen(QColor(0, 0, 0, 160), 1.2))
            p.setBrush(QColor("#ffb14a"))
            for q in c:
                p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))
            p.drawEllipse(knob, 6, 6)
        elif self.tool in ("brush", "erase") and self.here is not None:
            r = self.size / 2 / BOARD * f.width()
            p.setPen(QPen(QColor("#ffb14a"), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(self.here, r, r)
        p.end()

    # ------------------------------------------------------------ the hand
    def _under(self, pos):
        q = self._at(pos)
        for i in range(len(self.objects) - 1, -1, -1):
            o = self.objects[i]
            if o["k"] != "erase" and QPolygonF(corners(o)).containsPoint(q, Qt.OddEvenFill):
                return i
        return None

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        q = self._at(pos)
        self.from_ = q
        if self.tool in ("brush", "erase"):
            f = self._frame()
            n = max(64, int(f.width() * self.devicePixelRatioF()))
            self._still = self._pix.copy() if self._pix is not None and self._pix.width() == n else draw_all(self.objects, n)
            self.keep()
            self.objects.append({"k": "stroke" if self.tool == "brush" else "erase", "pts": [[q.x(), q.y()]], "x": 0, "y": 0, "a": 0,
                                 "w": 1, "h": 1, "w0": 1, "h0": 1, "c": self.color, "size": self.size})
            self.current, self.holds = None, "draw"
            self._changed(False)
        elif self.tool == "shape":
            self.keep()
            o = {"k": "shape", "shape": self.shape, "x": q.x(), "y": q.y(), "w": 1, "h": 1, "a": 0, "c": self.color,
                 "filled": self.filled or self.shape == "Line", "line": self.line, "lc": self.line_color}
            if not o["filled"] and not o["line"]:
                o["line"] = max(4, self.size)
                o["lc"] = self.color
            self.objects.append(o)
            self.current, self.holds = len(self.objects) - 1, "span"
        else:
            got = self._handles()
            if got:
                c, _top, knob, mid = got
                o = self.chosen()
                if _far(pos, knob) < 11:
                    self.keep()
                    self.holds, self.turn0 = "turn", o.get("a", 0) - _angle(pos, mid)
                    return
                if min(_far(pos, x) for x in c) < 11:
                    self.keep()
                    self.holds, self.was = "size", (o["w"], o["h"], pos, mid)
                    return
            self.choose(self._under(pos))
            if self.current is not None:
                self.holds, self.grip = "wait", self._at(pos)

    def mouseMoveEvent(self, e):
        self.here = pos = e.position()
        q, o = self._at(pos), self.chosen()
        if self.holds == "draw":
            pts = self.objects[-1]["pts"]
            if abs(q.x() - pts[-1][0]) + abs(q.y() - pts[-1][1]) > 2:
                pts.append([q.x(), q.y()])
                self._changed(False)
        elif self.holds == "span":
            a, b = self.from_, q
            w, h = abs(b.x() - a.x()), abs(b.y() - a.y())
            if self.shape == "Line":
                o.update(w=max(1, _far(a, b)), h=max(3, self.size), a=float(np.degrees(np.arctan2(b.y() - a.y(), b.x() - a.x()))))
            elif e.modifiers() & Qt.ShiftModifier:
                w = h = max(w, h)
            if self.shape != "Line":
                o.update(w=max(1, w), h=max(1, h))
            o.update(x=(a.x() + b.x()) / 2, y=(a.y() + b.y()) / 2)
            self._changed(False)
        elif self.holds in ("wait", "move"):
            if self.holds == "wait":
                if _far(q, self.grip) < 4:
                    return
                self.keep()
                self.holds = "move"
            o["x"], o["y"] = o["x"] + q.x() - self.grip.x(), o["y"] + q.y() - self.grip.y()
            self.grip = q
            self._changed(False)
        elif self.holds == "turn":
            a = (self.turn0 + _angle(pos, self._handles()[3]) + 180) % 360 - 180
            straight = round(a / 90) * 90
            o["a"] = straight if abs(a - straight) < 3 else a
            self._changed(False)
        elif self.holds == "size":
            w, h, start, mid = self.was
            if o["k"] == "shape" and not e.modifiers() & Qt.ShiftModifier:     # a shape can be made wider or higher only
                back = QTransform()
                back.rotate(-o.get("a", 0))
                a, b = back.map(start - mid), back.map(pos - mid)
                o["w"] = max(4, w * abs(b.x()) / max(1, abs(a.x())))
                o["h"] = max(4, h * abs(b.y()) / max(1, abs(a.y())))
            else:
                k = max(.03, _far(pos, mid) / max(4, _far(start, mid)))
                o["w"], o["h"] = w * k, h * k
            self._changed(False)
        self.update()

    def mouseReleaseEvent(self, _e):
        held, self.holds = self.holds, ""
        self._still = None
        if held == "draw":
            o = self.objects[-1]
            a = np.array(o["pts"])
            lo, hi = a.min(0), a.max(0)
            mid = (lo + hi) / 2
            w, h = np.maximum(hi - lo, 1)
            o.update(x=float(mid[0]), y=float(mid[1]), w=float(w), h=float(h), w0=float(w), h0=float(h),
                     pts=[[round(float(x), 1), round(float(y), 1)] for x, y in a - mid])
        elif held == "span":
            o = self.objects[-1]
            if o["w"] < 5 and o["h"] < 5 or self.shape == "Line" and o["w"] < 5:       # only a click: one of a usual size
                o.update(w=260, h=260 if self.shape != "Line" else max(3, self.size), a=0)
            self.picked.emit()
        if held and held != "wait":
            self._changed()

    def mouseDoubleClickEvent(self, e):
        o = self.objects[self._under(e.position())] if self.tool == "select" and self._under(e.position()) is not None else None
        if o is not None and o["k"] == "text":
            self.wants_text.emit(o)
        else:
            self.mousePressEvent(e)

    def leaveEvent(self, _e):
        self.here = None
        self.update()

    def keyPressEvent(self, e):
        o = self.chosen()
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if o is not None and step:
            n = 2 if e.modifiers() & Qt.ShiftModifier else 10
            self.change(x=o["x"] + step[0] * n, y=o["y"] + step[1] * n)
        elif o is not None and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove()
        else:
            super().keyPressEvent(e)


def _far(a, b) -> float:
    return ((a.x() - b.x()) ** 2 + (a.y() - b.y()) ** 2) ** .5


def _angle(pos, mid) -> float:
    return float(np.degrees(np.arctan2(pos.y() - mid.y(), pos.x() - mid.x())))
