"""The window that takes a print off a piece of clothing and puts own designs on it (design.py does the work)."""
from __future__ import annotations

import os

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
                           QShortcut, QTransform)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFontComboBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import applog, bases, config, design, design_art, meshview
from ..db import Index
from . import viewer
from .dialogs import ColorButton, pil_to_pixmap
from .tools import _Task

DRAG, STILL = 768, 2048             # texture sizes shown while something moves, and when it rests
SPOTS = (("Front, upper", "front upper"), ("Front, middle", "front middle"), ("Front, lower", "front lower"),
         ("Left chest", "left chest"), ("Right chest", "right chest"), ("Back, upper", "back upper"),
         ("Back, middle", "back middle"))
TIP_3D = ("Drag a design to move it, a corner of its frame to make it smaller or bigger, the round handle to turn it. Arrow keys "
          "move it a little, + and - change its size. Drag beside the clothing (or with the right button) to turn the view. "
          "Wheel: zoom.")
TIP_2D = "Draw a box around the text or logo that should go. Wheel: zoom. Right button: move the picture. Del: take a box away."


# ------------------------------------------------------------------ text as a picture
def text_picture(s: dict) -> Image.Image:
    """The picture of a text design. s: text, font, bold, italic, color, outline, outline_color, arc"""
    lines = [t for t in str(s.get("text") or "").splitlines()] or [""]
    font = QFont(s.get("font") or "Arial")
    font.setPixelSize(260)
    font.setBold(bool(s.get("bold", True)))
    font.setItalic(bool(s.get("italic")))
    fm = QFontMetricsF(font)
    path = QPainterPath()
    arc = float(s.get("arc") or 0)
    for i, t in enumerate(lines):
        wide = fm.horizontalAdvance(t)
        y = i * fm.lineSpacing()
        if abs(arc) < 1 or not t.strip():
            path.addText(QPointF(-wide / 2, y), font, t)
            continue
        # the letters stand on a circle; at 100 the text goes half around it
        r = wide / np.radians(180 * abs(arc) / 100)
        side = 1 if arc > 0 else -1
        x = -wide / 2
        for ch in t:
            w = fm.horizontalAdvance(ch)
            a = (x + w / 2) / r
            letter = QPainterPath()
            letter.addText(QPointF(-w / 2, 0), font, ch)
            tr = QTransform()
            tr.translate(r * np.sin(a), y + side * (r - r * np.cos(a)))
            tr.rotateRadians(side * a)
            path.addPath(tr.map(letter))
            x += w
    edge = float(s.get("outline") or 0) * 2.6
    box = path.boundingRect().adjusted(-edge - 6, -edge - 6, edge + 6, edge + 6)
    if box.width() < 13 or path.isEmpty():
        return Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    k = min(1.0, 4000 / max(box.width(), box.height()))
    im = QImage(max(1, int(box.width() * k)), max(1, int(box.height() * k)), QImage.Format_RGBA8888)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(k, k)
    p.translate(-box.topLeft())
    if edge:
        p.strokePath(path, QPen(QColor(s.get("outline_color") or "#000000"), edge * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    path.setFillRule(Qt.WindingFill)
    p.fillPath(path, QColor(s.get("color") or "#ffffff"))
    p.end()
    a = np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine())[:, :im.width() * 4]
    out = Image.fromarray(a.reshape(im.height(), im.width(), 4).copy(), "RGBA")
    return out.crop(out.getbbox()) if out.getbbox() else out


# ------------------------------------------------------------------ the texture with the boxes
class SheetView(QWidget):
    boxed = Signal(tuple)           # x0, y0, x1, y1 from 0 to 1
    picked = Signal(int)
    remove = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 300)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.pix, self.boxes, self.current = None, [], -1
        self.zoom, self.shift = 1.0, QPointF(0, 0)
        self.start = self.now = self.pan = None

    def show_picture(self, pix: QPixmap | None) -> None:
        self.pix = pix
        self.update()

    def look_at(self, box=None) -> None:
        """All of the sheet, or one part of it."""
        self.zoom, self.shift = 1.0, QPointF(0, 0)
        if box is not None and self.pix is not None:
            w, h = max(box[2] - box[0], .02), max(box[3] - box[1], .02)
            r = self._frame()
            self.zoom = float(np.clip(min(self.width() / (w * r.width()), self.height() / (h * r.height())) * .45, 1, 12))
            r = self._frame()
            c = QPointF(r.x() + (box[0] + box[2]) / 2 * r.width(), r.y() + (box[1] + box[3]) / 2 * r.height())
            self.shift = QPointF(self.rect().center()) - c
        self.update()

    def _frame(self) -> QRectF:
        w, h = (self.pix.width(), self.pix.height()) if self.pix is not None else (1, 1)
        k = min(self.width() / w, self.height() / h) * .97 * self.zoom
        return QRectF((self.width() - w * k) / 2 + self.shift.x(), (self.height() - h * k) / 2 + self.shift.y(), w * k, h * k)

    def _at(self, pos) -> tuple[float, float]:
        r = self._frame()
        return (min(1.0, max(0.0, (pos.x() - r.x()) / r.width())), min(1.0, max(0.0, (pos.y() - r.y()) / r.height())))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#222428"))
        if self.pix is None:
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self._frame()
        p.drawPixmap(r, self.pix, QRectF(self.pix.rect()))
        for i, b in enumerate(self.boxes):
            q = QRectF(r.x() + b[0] * r.width(), r.y() + b[1] * r.height(), (b[2] - b[0]) * r.width(), (b[3] - b[1]) * r.height())
            p.setPen(QPen(QColor("#ff9d2e" if i == self.current else "#49b3ff"), 2))
            p.drawRect(q)
        if self.start is not None and self.now is not None:
            p.setPen(QPen(QColor("#ffffff"), 1.5, Qt.DashLine))
            p.drawRect(QRectF(self.start, self.now).normalized())

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.LeftButton and self.pix is not None:
            self.start = self.now = e.position()
        else:
            self.pan = e.position()

    def mouseMoveEvent(self, e):
        if self.pan is not None:
            self.shift += e.position() - self.pan
            self.pan = e.position()
        elif self.start is not None:
            self.now = e.position()
        else:
            return
        self.update()

    def mouseReleaseEvent(self, e):
        self.pan = None
        if self.start is None:
            return
        a, b = self.start, e.position()
        self.start = self.now = None
        if abs(a.x() - b.x()) > 5 and abs(a.y() - b.y()) > 5:
            (x0, y0), (x1, y1) = self._at(a), self._at(b)
            self.boxed.emit((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
        else:
            x, y = self._at(b)
            self.picked.emit(next((i for i, q in enumerate(self.boxes) if q[0] <= x <= q[2] and q[1] <= y <= q[3]), -1))
        self.update()

    def wheelEvent(self, e):
        old, pos = self.zoom, e.position()
        self.zoom = float(np.clip(self.zoom * 1.2 ** (e.angleDelta().y() / 120), 1, 24))
        k = self.zoom / old
        c = QPointF(self.width() / 2, self.height() / 2)
        self.shift = (pos - c) * (1 - k) + self.shift * k if self.zoom > 1 else QPointF(0, 0)
        self.update()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove.emit()
        else:
            super().keyPressEvent(e)


# ------------------------------------------------------------------ the item in 3D
class _Frame(QWidget):
    """The frame of the chosen design with its handles, drawn over the 3D view."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def paintEvent(self, _e):
        got = self.view.handles()
        if got is None:
            return
        corners, top, knob = got
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for pen in (QPen(QColor(0, 0, 0, 130), 3), QPen(QColor("#ffb14a"), 1.4)):
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPolygon([QPointF(*c) for c in corners])
            p.drawLine(QPointF(*top), QPointF(*knob))
        p.setPen(QPen(QColor(0, 0, 0, 160), 1.2))
        p.setBrush(QColor("#ffb14a"))
        for c in corners:
            p.drawRect(QRectF(c[0] - 5, c[1] - 5, 10, 10))
        p.drawEllipse(QPointF(*knob), 6, 6)
        p.end()


class ItemView(viewer.GLView):
    placed = Signal(object, int)    # where on the item, which triangle
    sized = Signal(float)           # so many times as wide
    turned = Signal(float)          # the new angle
    picked = Signal(int)            # which of the designs
    remove = Signal()
    settled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mesh, self.grid, self.holds = None, False, ""
        self.waiting = None
        self.designs = lambda: ([], None)       # all designs, and the one that is chosen
        self.setFocusPolicy(Qt.StrongFocus)
        self.frame = _Frame(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.frame.setGeometry(self.rect())

    def update(self, *a):
        super().update(*a)
        if getattr(self, "frame", None) is not None:
            self.frame.update()

    def on_screen(self, points) -> np.ndarray:
        """Places in space as places in the window."""
        proj, view, _eye = self._matrices()
        q = np.concatenate([np.asarray(points, float), np.ones((len(points), 1))], 1) @ (proj @ view).astype(float).T
        q = q[:, :2] / np.maximum(q[:, 3:], 1e-6)
        return np.stack([(q[:, 0] + 1) / 2 * self.width(), (1 - q[:, 1]) / 2 * self.height()], 1)

    def handles(self):
        """(the corners of the chosen design, the middle of its top, the handle to turn it) in the window, or None"""
        la = self.designs()[1]
        if la is None or self.mesh is None:
            return None
        if (self._matrices()[2] - np.asarray(la.at)) @ np.asarray(la.facing) <= 0:
            return None                         # it is on the other side
        q = self.on_screen(la.corners())
        out = q[4] - q[[2, 3]].mean(0)
        return q[:4], q[4], q[4] + out / max(1e-6, np.linalg.norm(out)) * 26

    def show_mesh(self, mesh, sheets) -> None:
        """``sheets``: [the triangles of each]"""
        parts = []
        for t in sheets:
            v = mesh.tri[t].reshape(-1)
            nor = mesh.normal[v]
            # cloth is one layer seen from both sides: the inside gets its own faces
            pos, uv, n = mesh.pos[v], mesh.uv[t].reshape(-1, 2), len(v)
            idx = np.arange(n)
            inner = np.arange(n).reshape(-1, 3)[:, ::-1].reshape(-1) + n
            shrink = pos - nor * .02
            parts.append(viewer.Part(np.concatenate([pos, shrink]), np.concatenate([nor, -nor]), np.concatenate([uv, uv]),
                                     np.concatenate([idx, inner])))
        self.mesh = mesh
        self.set_content(parts)
        self.yaw, self.pitch = 0.0, .08
        self.dist = self.radius * 2.3

    def show_pictures(self, pictures) -> None:
        self.waiting = pictures
        self.update()

    def paintGL(self):
        if self.ready and self.waiting is not None and not self.dirty_upload:
            for part, im in zip(self.parts, self.waiting):
                if part.tex is not None:
                    viewer.GL.glDeleteTextures([part.tex])
                part.tex = viewer._image_to_tex(im)
            self.waiting = None
        super().paintGL()
        if self.waiting is not None and self.ready:
            self.update()                   # the mesh was only just sent to the graphics card

    def face(self, facing) -> None:
        """Turns the view to look at a place from the front."""
        self.yaw = float(np.arctan2(facing[0], facing[2]))
        self.pitch = float(np.clip(np.arcsin(np.clip(facing[1], -1, 1)) * .5, -.6, .6))
        self.update()

    def under(self, pos):
        """What is on the item at a place of the window."""
        if self.mesh is None:
            return None
        proj, view, eye = self._matrices()
        x, y = 2 * pos.x() / max(1, self.width()) - 1, 1 - 2 * pos.y() / max(1, self.height())
        d = np.linalg.inv((proj @ view).astype(float)) @ np.array([x, y, 1, 1.0])
        d = d[:3] / d[3] - eye
        return meshview.hit(self.mesh, eye, d / np.linalg.norm(d))

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.setFocus()
        self.holds = ""
        if e.button() != Qt.LeftButton:
            return
        pos = np.array([e.position().x(), e.position().y()])
        got = self.handles()
        if got is not None:
            corners, _top, knob = got
            la = self.designs()[1]
            self.mid = self.on_screen([la.at])[0]
            if np.linalg.norm(knob - pos) < 11:
                self.holds, self.start = "turn", la.angle - self._angle(pos)
                return
            if np.linalg.norm(corners - pos, axis=1).min() < 11:
                self.holds, self.far = "size", max(4.0, np.linalg.norm(pos - self.mid))
                return
        there = self.under(e.position())
        layers, la = self.designs()
        if there is None or not layers:
            return
        # the one that is chosen first, then the others from the top
        for x in ([la] if la is not None else []) + layers[::-1]:
            if x.holds(there[0]) and np.asarray(x.facing) @ self.mesh.face[there[1]] > 0:
                if x is not la:
                    self.picked.emit(next(i for i, y in enumerate(layers) if y is x))
                self.holds, self.grip = "move", self.on_screen([x.at])[0] - pos      # it does not jump to the pointer
                return
        if la is not None:
            self.holds, self.grip = "move", np.zeros(2)
            self.placed.emit(there[0], there[1])

    def _angle(self, pos) -> float:
        return float(np.degrees(np.arctan2(self.mid[1] - pos[1], pos[0] - self.mid[0])))

    def _move_to(self, pos) -> None:
        got = self.under(QPointF(*pos))
        if got:
            self.placed.emit(got[0], got[1])

    def mouseMoveEvent(self, e):
        pos = np.array([e.position().x(), e.position().y()])
        if self.holds == "move":
            self._move_to(pos + self.grip)
        elif self.holds == "size":
            far = max(4.0, np.linalg.norm(pos - self.mid))
            self.sized.emit(far / self.far)
            self.far = far
        elif self.holds == "turn":
            a = (self.start + self._angle(pos) + 180) % 360 - 180
            straight = round(a / 90) * 90
            self.turned.emit(float(straight if abs(a - straight) < 3 else a))
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, _e):
        if self.holds:
            self.holds = ""
            self.settled.emit()

    def keyPressEvent(self, e):
        la = self.designs()[1]
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if la is None:
            super().keyPressEvent(e)
        elif step:
            self._move_to(self.on_screen([la.at])[0] + np.array(step) * (2 if e.modifiers() & Qt.ShiftModifier else 8))
        elif e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.sized.emit(1.05)
        elif e.key() in (Qt.Key_Minus, Qt.Key_Underscore):
            self.sized.emit(1 / 1.05)
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove.emit()
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)             # the viewer would jump back to its first view

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.sized.emit(1.08 ** (e.angleDelta().y() / 120))
        else:
            super().wheelEvent(e)


# ------------------------------------------------------------------ taking parts of a design away
class ArtView(QWidget):
    """The picture of a design; what is erased is kept as a mask, so that all of it can come back."""
    changed = Signal()

    def __init__(self, art: Image.Image, gone, parent=None):
        super().__init__(parent)
        self.art = art.convert("RGBA")
        self.gone = gone.copy() if gone is not None else Image.new("L", art.size, 0)
        self.tool, self.size, self.back = "brush", 30, False
        self.undo: list = []
        self.last = self.start = self.here = None
        k = min(1.0, 1400 / max(art.size))
        self.small = self.art.resize((max(1, round(art.width * k)), max(1, round(art.height * k))), Image.LANCZOS)
        self.setMinimumSize(520, 420)
        self.setMouseTracking(True)
        self._draw()

    def _draw(self):
        g = self.gone.resize(self.small.size, Image.BILINEAR)
        im = self.small.copy()
        # what is gone stays visible as a hint
        im.putalpha(ImageChops.multiply(im.getchannel("A"), g.point(lambda v: 255 - int(v * .88))))
        self.pix = QPixmap.fromImage(QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format_RGBA8888).copy())
        self.update()

    def _frame(self) -> QRectF:
        k = min((self.width() - 20) / self.art.width, (self.height() - 20) / self.art.height)
        w, h = self.art.width * k, self.art.height * k
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _at(self, pos) -> tuple[float, float]:
        f = self._frame()
        return (pos.x() - f.x()) / f.width() * self.art.width, (pos.y() - f.y()) / f.height() * self.art.height

    def _radius(self) -> float:
        return self.size / 2 / self._frame().width() * self.art.width

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#6e737b"))
        p.fillRect(self._frame(), QColor("#8a9099"))
        p.drawPixmap(self._frame(), self.pix, QRectF(self.pix.rect()))
        p.setPen(QPen(QColor("#ffb14a"), 1.6))
        if self.tool == "brush" and self.here is not None:
            p.drawEllipse(self.here, self.size / 2, self.size / 2)
        elif self.tool == "box" and self.start is not None and self.here is not None:
            p.drawRect(QRectF(self.start, self.here).normalized())
        p.end()

    def _keep(self):
        self.undo = self.undo[-30:] + [self.gone.copy()]

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self._keep()
        self.start = self.last = e.position()
        if self.tool == "brush":
            self._stroke(e.position())
        elif self.tool in ("color", "part"):
            if not self.take(*self._at(e.position()), self.tool == "color"):
                self.undo.pop()
            self.start = None

    def mouseMoveEvent(self, e):
        self.here = e.position()
        if e.buttons() & Qt.LeftButton and self.tool == "brush" and self.last is not None:
            self._stroke(e.position())
        self.update()

    def mouseReleaseEvent(self, e):
        if self.tool == "box" and self.start is not None:
            self.box(*self._at(self.start), *self._at(e.position()))
        self.start = self.last = None

    def leaveEvent(self, _e):
        self.here = None
        self.update()

    def _stroke(self, pos):
        (x0, y0), (x1, y1), r = self._at(self.last), self._at(pos), max(1.0, self._radius())
        d, v = ImageDraw.Draw(self.gone), 0 if self.back else 255
        d.line((x0, y0, x1, y1), fill=v, width=max(1, round(2 * r)))
        for x, y in ((x0, y0), (x1, y1)):
            d.ellipse((x - r, y - r, x + r, y + r), fill=v)
        self.last = pos
        self._draw()
        self.changed.emit()

    def box(self, x0, y0, x1, y1) -> None:
        ImageDraw.Draw(self.gone).rectangle((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), fill=0 if self.back else 255)
        self._draw()
        self.changed.emit()

    def take(self, x: float, y: float, same_color: bool) -> bool:
        """All that hangs together with a place: of one colour, or a whole letter or shape."""
        if not (0 <= x < self.art.width and 0 <= y < self.art.height):
            return False
        m = design_art.part_at(self.art, int(x), int(y), same_color)
        if m is None:
            return False
        self.gone.paste(0 if self.back else 255, mask=m)
        self._draw()
        self.changed.emit()
        return True

    def step_back(self):
        if self.undo:
            self.gone = self.undo.pop()
            self._draw()
            self.changed.emit()


class EraseDialog(QDialog):
    TOOLS = (("Brush", "brush", "Paint over what should go"), ("Box", "box", "Draw a box: everything in it goes"),
             ("One color", "color", "Click on a color: the part of the design in that color goes"),
             ("Whole shape", "part", "Click on a letter or shape: all of it goes"))

    def __init__(self, layer, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Remove parts of the design")
        self.resize(820, 680)
        v = QVBoxLayout(self)
        self.view = ArtView(layer.art, layer.gone)
        row = QHBoxLayout()
        self.tools = QButtonGroup(self)
        for i, (name, key, tip) in enumerate(self.TOOLS):
            b = QPushButton(name, checkable=True, checked=i == 0, autoDefault=False)
            b.setToolTip(tip)
            self.tools.addButton(b, i)
            row.addWidget(b)
        self.size_box = QSlider(Qt.Horizontal, minimum=4, maximum=160, value=30)
        self.size_box.setToolTip("Size of the brush")
        row.addWidget(QLabel("Size"))
        row.addWidget(self.size_box, 1)
        v.addLayout(row)
        v.addWidget(self.view, 1)
        self.tip = QLabel(self.TOOLS[0][2])
        self.tip.setStyleSheet("color:#8a8f98")
        v.addWidget(self.tip)
        row = QHBoxLayout()
        self.back = QCheckBox("Bring back instead of removing")
        self.undo_btn, self.all_btn = QPushButton("Undo", autoDefault=False), QPushButton("Bring all back", autoDefault=False)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        row.addWidget(self.back)
        row.addWidget(self.undo_btn)
        row.addWidget(self.all_btn)
        row.addStretch(1)
        row.addWidget(buttons)
        v.addLayout(row)
        self.tools.idClicked.connect(self._tool)
        self.size_box.valueChanged.connect(lambda n: setattr(self.view, "size", n))
        self.back.toggled.connect(lambda on: setattr(self.view, "back", on))
        self.undo_btn.clicked.connect(lambda: self.view.step_back())
        self.all_btn.clicked.connect(lambda: self._all())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        QShortcut(QKeySequence.Undo, self, self.view.step_back)

    def _tool(self, i):
        self.view.tool = self.TOOLS[i][1]
        self.tip.setText(self.TOOLS[i][2])
        self.size_box.setEnabled(self.view.tool == "brush")

    def _all(self):
        self.view._keep()
        self.view.gone = Image.new("L", self.view.art.size, 0)
        self.view._draw()

    def gone(self):
        """The mask, None when nothing is erased."""
        return self.view.gone if self.view.gone.getbbox() else None


# ------------------------------------------------------------------ asking for a design
class TextDialog(QDialog):
    def __init__(self, source: dict | None = None, parent=None):
        super().__init__(parent)
        s = source or {}
        self.setWindowTitle("Text design")
        f = QFormLayout(self)
        self.text = QPlainTextEdit(s.get("text") or "")
        self.text.setPlaceholderText("Your text (more than one line is fine)")
        self.text.setFixedHeight(80)
        self.font_box = QFontComboBox()
        if s.get("font"):
            self.font_box.setCurrentFont(QFont(s["font"]))
        self.bold = QCheckBox("Bold", checked=s.get("bold", True))
        self.italic = QCheckBox("Italic", checked=s.get("italic", False))
        self.color = ColorButton(s.get("color") or "#ffffff")
        self.outline = QSlider(Qt.Horizontal, minimum=0, maximum=20, value=int(s.get("outline") or 0))
        self.outline_color = ColorButton(s.get("outline_color") or "#000000")
        self.arc = QSlider(Qt.Horizontal, minimum=-100, maximum=100, value=int(s.get("arc") or 0))
        style, line = QHBoxLayout(), QHBoxLayout()
        for w in (self.bold, self.italic):
            style.addWidget(w)
        style.addStretch(1)
        line.addWidget(self.outline, 1)
        line.addWidget(self.outline_color)
        f.addRow("Text", self.text)
        f.addRow("Font", self.font_box)
        f.addRow("", style)
        f.addRow("Color", self.color)
        f.addRow("Outline", line)
        f.addRow("Curve", self.arc)
        self.show_it = QLabel(alignment=Qt.AlignCenter)
        self.show_it.setFixedSize(420, 170)
        self.show_it.setStyleSheet("background:#6b7078")
        f.addRow(self.show_it)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ok = bb.button(QDialogButtonBox.Ok)
        f.addRow(bb)
        self.text.textChanged.connect(self._show)
        self.font_box.currentFontChanged.connect(self._show)
        for w in (self.bold, self.italic):
            w.toggled.connect(self._show)
        for w in (self.color, self.outline_color):
            w.changed.connect(self._show)
        for w in (self.outline, self.arc):
            w.valueChanged.connect(self._show)
        self._show()

    def source(self) -> dict:
        return {"text": self.text.toPlainText(), "font": self.font_box.currentFont().family(), "bold": self.bold.isChecked(),
                "italic": self.italic.isChecked(), "color": self.color.color, "outline": self.outline.value(),
                "outline_color": self.outline_color.color, "arc": self.arc.value()}

    def _show(self, *_a):
        s = self.source()
        self.ok.setEnabled(bool(s["text"].strip()))
        if not s["text"].strip():
            s["text"] = "Your text"
        im = text_picture(s)
        im.thumbnail((400, 150), Image.LANCZOS)
        self.show_it.setPixmap(pil_to_pixmap(_on(im, (107, 112, 120))))


def _on(im: Image.Image, color) -> Image.Image:
    out = Image.new("RGB", im.size, color)
    out.paste(im, mask=im.getchannel("A") if im.mode == "RGBA" else None)
    return out


class GalleryDialog(QDialog):
    """The ready-made designs, and the pictures in the user's own designs folder."""

    def __init__(self, folder: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pick a design")
        self.resize(700, 540)
        self.folder, self.chosen = folder, None
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(110, 110))
        self.list.setGridSize(QSize(130, 145))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        for name, _f in design_art.EXAMPLES:
            self._add(name, design_art.example(name), ("example", name))
        for p in design_art.own_designs(folder)[:300]:
            try:
                self._add(os.path.splitext(os.path.basename(p))[0], design_art.open_art(p, 256), ("file", p))
            except (OSError, ValueError):
                continue
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        lay.addWidget(self.list, 1)
        note = QLabel('Pictures you put in <a href="open">your designs folder</a> are listed here too.')
        note.linkActivated.connect(lambda _h: self._open())
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.list.setCurrentRow(0)

    def _add(self, name, im, what):
        im.thumbnail((110, 110), Image.LANCZOS)
        it = QListWidgetItem(QIcon(pil_to_pixmap(_on(im, (120, 126, 134)))), name)
        it.setData(Qt.UserRole, what)
        self.list.addItem(it)

    def _open(self):
        from .. import bridge
        os.makedirs(self.folder, exist_ok=True)
        bridge.open_with_system(self.folder)

    def accept(self):
        it = self.list.currentItem()
        self.chosen = it.data(Qt.UserRole) if it else None
        super().accept()


# ------------------------------------------------------------------ the window
class DesignerDialog(QDialog):
    """``open_it``: () -> design.Work, called beside the window. ``styles``: () -> [(name, file)] to start from."""
    saved = Signal(str, bool)       # the new style, and whether to send it to DAZ Studio

    def __init__(self, title: str, open_it, styles, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Text and designs on %s" % title)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(1240, 800)
        self.settings, self.work, self.title = settings, None, title
        self.busy, self.again, self.closed = False, False, False
        self._bases: dict = {}
        self._tasks: list = []
        self._quiet = False
        self._build()
        self._lock("Reading the item\u2026")

        def read(_task):
            work = open_it()
            return work, styles(work)
        self._run(read, self._opened)

    # -------------------------------------------------------------- layout
    def _build(self):
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.tabs = QTabWidget()
        two, three = QWidget(), QWidget()
        self.sheet_view, self.item_view = SheetView(), ItemView()
        v = QVBoxLayout(two)
        top = QHBoxLayout()
        self.sheet_box = QComboBox()
        self.sheet_box.setToolTip("The textures of this item")
        self.before = QCheckBox("Show the original")
        top.addWidget(self.sheet_box, 1)
        top.addWidget(self.before)
        v.addLayout(top)
        v.addWidget(self.sheet_view, 1)
        v.addWidget(self._note(TIP_2D))
        v = QVBoxLayout(three)
        v.addWidget(self.item_view, 1)
        v.addWidget(self._note(TIP_3D))
        self.tabs.addTab(three, "On the clothing (3D)")
        self.tabs.addTab(two, "Texture (mark text to remove)")
        left.addWidget(self.tabs, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        left.addWidget(self.status)
        lay.addLayout(left, 1)

        side = self.side = QWidget()
        s = QVBoxLayout(side)
        box = QGroupBox("Start from")
        f = QFormLayout(box)
        self.piece_box, self.style_box = QComboBox(), QComboBox()
        for c in (self.piece_box, self.style_box):
            c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(18)
        f.addRow("Piece", self.piece_box)
        f.addRow("Style", self.style_box)
        self.piece_label = f.labelForField(self.piece_box)
        s.addWidget(box)

        box = QGroupBox("1. Remove text or a logo")
        g = QVBoxLayout(box)
        row = QHBoxLayout()
        self.find_btn = QPushButton("Find it for me")
        self.find_btn.setToolTip("Looks for writing and logos on the textures and takes them off")
        self.mark_btn = QPushButton("Mark it myself")
        row.addWidget(self.find_btn)
        row.addWidget(self.mark_btn)
        g.addLayout(row)
        self.clean_list = QListWidget()
        self.clean_list.setFixedHeight(74)
        g.addWidget(self.clean_list)
        self.clean_box = QWidget()
        f = QFormLayout(self.clean_box)
        f.setContentsMargins(0, 0, 0, 0)
        self.strength = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=50)
        self.strength.setToolTip("Further right: fainter parts of the print are taken off too")
        self.whole = QCheckBox("Everything in the box")
        self.whole.setToolTip("For large pictures that fill the box: all of it is made fabric")
        self.clean_del = QPushButton("Bring back")
        self.clean_del.setToolTip("Puts the print back as it was")
        self.lift_btn = QPushButton("Move or resize this logo")
        self.lift_btn.setToolTip("Makes the maker's logo a design of its own: move it, change its size, turn it or remove parts of it")
        f.addRow("How much", self.strength)
        row = QHBoxLayout()
        row.addWidget(self.whole, 1)
        row.addWidget(self.clean_del)
        f.addRow(row)
        f.addRow(self.lift_btn)
        g.addWidget(self.clean_box)
        s.addWidget(box)

        box = QGroupBox("2. Designs on the item")
        g = QVBoxLayout(box)
        row = QHBoxLayout()
        self.pic_btn, self.text_btn, self.example_btn = QPushButton("Picture..."), QPushButton("Text..."), QPushButton("Examples...")
        for b in (self.pic_btn, self.text_btn, self.example_btn):
            row.addWidget(b)
        g.addLayout(row)
        self.layer_list = QListWidget()
        self.layer_list.setFixedHeight(74)
        g.addWidget(self.layer_list)
        self.layer_box = QWidget()
        f = QFormLayout(self.layer_box)
        f.setContentsMargins(0, 0, 0, 0)
        self.spot = QComboBox()
        self.spot.addItem("Choose a place...", "")
        for name, key in SPOTS:
            self.spot.addItem(name, key)
        self.width_box = QDoubleSpinBox(minimum=.5, maximum=300, decimals=1, singleStep=.5, suffix=" cm")
        self.angle = QDoubleSpinBox(minimum=-180, maximum=180, decimals=0, singleStep=5, suffix="\u00b0", wrapping=True)
        self.opacity = QSlider(Qt.Horizontal, minimum=5, maximum=100, value=100)
        self.weave = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=50)
        self.weave.setToolTip("How much of the threads shows through the print")
        self.mirror = QCheckBox("Mirror")
        self.ground = QPushButton("Remove background")
        self.ground.setToolTip("Takes away the plain color around the design")
        self.edit_text = QPushButton("Edit text...")
        self.erase_btn = QPushButton("Remove parts...")
        self.erase_btn.setToolTip("Erase parts of this design: with a brush, a box, or by clicking on a color or shape")
        self.less_btn, self.more_btn = QPushButton("Smaller"), QPushButton("Bigger")
        self.up_btn = QPushButton("On top")
        self.layer_del = QPushButton("Delete")
        size = QHBoxLayout()
        size.addWidget(self.width_box)
        size.addWidget(QLabel("Turn"))
        size.addWidget(self.angle)
        f.addRow("Place", self.spot)
        f.addRow("Width", size)
        size = QHBoxLayout()
        size.addWidget(self.less_btn)
        size.addWidget(self.more_btn)
        f.addRow("", size)
        f.addRow("Opacity", self.opacity)
        f.addRow("Fabric", self.weave)
        g.addWidget(self.layer_box)
        grid = QGridLayout()
        for i, b in enumerate((self.erase_btn, self.up_btn, self.layer_del, self.mirror, self.edit_text, self.ground)):
            grid.addWidget(b, i // 3, i % 3)
        f.addRow(grid)
        self.solid = QCheckBox("Close lace and mesh under the design", checked=True)
        self.solid.setToolTip("Otherwise the holes of the fabric are also in the design")
        g.addWidget(self.solid)
        s.addWidget(box)

        box = QGroupBox("3. Save as a new style of this item")
        g = QVBoxLayout(box)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the style")
        g.addWidget(self.name)
        self.where = QLabel("")
        self.where.setWordWrap(True)
        self.where.setStyleSheet("color:#8a8f98")
        g.addWidget(self.where)
        row = QHBoxLayout()
        self.save_btn, self.send_btn = QPushButton("Save"), QPushButton("Save and send to DAZ")
        row.addWidget(self.save_btn)
        row.addWidget(self.send_btn)
        g.addLayout(row)
        s.addWidget(box)
        s.addStretch(1)
        area = QScrollArea()
        area.setWidget(side)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedWidth(400)
        area.setFrameShape(QScrollArea.NoFrame)
        lay.addWidget(area)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)

        self.quick = QTimer(self, singleShot=True, interval=15, timeout=lambda: self._show(DRAG))
        self.slow = QTimer(self, singleShot=True, interval=250, timeout=lambda: self._show(STILL))
        self.clean_timer = QTimer(self, singleShot=True, interval=300, timeout=self._clean)
        self.sheet_view.boxed.connect(self._boxed)
        self.sheet_view.picked.connect(self.clean_list.setCurrentRow)
        self.sheet_view.remove.connect(self._drop_clean)
        self.sheet_box.currentIndexChanged.connect(lambda _i: self._show_sheet())
        self.before.toggled.connect(lambda _c: self._show_sheet())
        self.find_btn.clicked.connect(lambda: self.find_prints())
        self.mark_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        self.clean_list.currentRowChanged.connect(self._clean_chosen)
        self.strength.valueChanged.connect(self._clean_changed)
        self.whole.toggled.connect(self._clean_changed)
        self.clean_del.clicked.connect(lambda: self._drop_clean())
        self.item_view.designs = lambda: (self.work.layers if self.work and not self.busy else [], self._layer())
        self.item_view.picked.connect(self.layer_list.setCurrentRow)
        self.item_view.turned.connect(self.angle.setValue)
        self.item_view.remove.connect(self._drop_layer)
        self.less_btn.clicked.connect(lambda: self.width_box.setValue(self.width_box.value() / 1.1))
        self.more_btn.clicked.connect(lambda: self.width_box.setValue(self.width_box.value() * 1.1))
        self.erase_btn.clicked.connect(lambda: self.erase_parts())
        self.lift_btn.clicked.connect(lambda: self.lift_logo())
        self.item_view.placed.connect(self._placed)
        self.item_view.sized.connect(lambda k: self.width_box.setValue(self.width_box.value() * k))
        self.item_view.settled.connect(self.slow.start)
        self.pic_btn.clicked.connect(lambda: self.pick_picture())
        self.text_btn.clicked.connect(lambda: self.pick_text())
        self.example_btn.clicked.connect(lambda: self.pick_example())
        self.layer_list.currentRowChanged.connect(self._layer_chosen)
        self.spot.activated.connect(lambda _i: self._to_spot())
        for w in (self.width_box, self.angle, self.opacity, self.weave):
            w.valueChanged.connect(self._layer_changed)
        self.mirror.toggled.connect(self._layer_changed)
        self.ground.clicked.connect(lambda: self._cut_out())
        self.edit_text.clicked.connect(lambda: self.pick_text(self._layer()))
        self.up_btn.clicked.connect(lambda: self._on_top())
        self.layer_del.clicked.connect(lambda: self._drop_layer())
        self.piece_box.activated.connect(lambda _i: self._other_start())
        self.style_box.activated.connect(lambda _i: self._other_start())
        self.name.textChanged.connect(lambda _t: self._say_where())
        self.save_btn.clicked.connect(lambda: self.save(False))
        self.send_btn.clicked.connect(lambda: self.save(True))
        QShortcut(QKeySequence(Qt.Key_Delete), self.layer_list, lambda: self._drop_layer(), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Delete), self.clean_list, lambda: self._drop_clean(), context=Qt.WidgetShortcut)

    @staticmethod
    def _note(text):
        n = QLabel(text)
        n.setWordWrap(True)
        n.setStyleSheet("color:#8a8f98")
        return n

    # -------------------------------------------------------------- work beside the window
    def _run(self, fn, done):
        t = _Task(fn)
        self._tasks.append(t)

        def end(res):
            self._tasks.remove(t)
            if not self.closed:
                done(res)
        t.sig.done.connect(end)
        QThreadPool.globalInstance().start(t)

    def _lock(self, text: str) -> None:
        self.busy = True
        self.side.setEnabled(False)
        self.sheet_view.setEnabled(False)
        self.item_view.setEnabled(False)
        self.status.setText(text)

    def _free(self, text: str = "") -> None:
        self.busy = False
        for w in (self.side, self.sheet_view, self.item_view):
            w.setEnabled(True)
        self.status.setText(text or " ".join(self.work.notes() if self.work else []))

    def _failed(self, res, what: str) -> bool:
        if not isinstance(res, Exception):
            return False
        if not isinstance(res, design.CantDo):
            applog.log("designer: %s: %r" % (what, res))
        text = str(res) if isinstance(res, design.CantDo) else "%s did not work: %s" % (what, res)
        self._free(text)
        QMessageBox.warning(self, "Text and designs", text)
        return True

    def done(self, code):
        self.closed = True
        super().done(code)

    def reject(self):
        if self.work and (self.work.layers or self.work.cleans) and not getattr(self, "_kept", True) and QMessageBox.question(
                self, "Text and designs", "Close without saving this design?") != QMessageBox.Yes:
            return
        super().reject()

    # -------------------------------------------------------------- the item
    def _opened(self, res):
        if self._failed(res, "Reading this item"):
            self._kept = True
            super().reject()
            return
        self.work, styles = res
        self._quiet = True
        self.piece_box.clear()
        for p in self.work.pieces:
            self.piece_box.addItem(p.label)
        self.piece_box.setCurrentIndex(self.work.pieces.index(self.work.piece))
        for w in (self.piece_box, self.piece_label):
            w.setVisible(len(self.work.pieces) > 1)
        self.style_box.clear()
        self.style_box.addItem("As it comes", "")
        for name, path in styles:
            self.style_box.addItem(name, path)
        here = next((i for i in range(self.style_box.count()) if self.work.style_path and os.path.normcase(
            self.style_box.itemData(i)) == os.path.normcase(self.work.style_path)), 0)
        if self.work.style_path and not here:
            self.style_box.addItem(os.path.splitext(os.path.basename(self.work.style_path))[0], self.work.style_path)
            here = self.style_box.count() - 1
        self.style_box.setCurrentIndex(here)
        self._quiet = False
        self._kept = True
        self.name.setText(design.free_name(self.work.item_path, "My design"))
        self._new_shape()

    def _new_shape(self):
        self._new_sheets()
        self.item_view.show_mesh(self.work.mesh, [self.work.triangles(s) for s in self.work.sheets])
        self._fill_lists()
        self._clean()

    def _new_sheets(self):
        self._bases.clear()
        self._quiet = True
        self.sheet_box.clear()
        for s in self.work.sheets:
            self.sheet_box.addItem("%s  (%s)" % (os.path.basename(s.image) or "Plain color", ", ".join(s.surfaces[:4])))
        self.sheet_box.setCurrentIndex(self.work.sheets.index(self.work.main_sheet()))
        self._quiet = False

    def _other_start(self):
        """Another piece or style: the marked places and the designs stay."""
        w = self.work
        piece, style = self.piece_box.currentIndex(), self.style_box.currentData() or ""
        if self.busy or (w.pieces.index(w.piece) == piece and w.style_path == style):
            return
        same = w.pieces.index(w.piece) == piece
        self._lock("Reading the style\u2026")

        def read(_t):
            new = design.Work(w.item_path, w.roots, piece, style)
            if same:
                new.layers = w.layers
                new.cleans = [c for c in w.cleans if new.sheet_of(c.sheet)]
            return new

        def done(res):
            if self._failed(res, "Reading this style"):
                self._quiet = True
                self.style_box.setCurrentIndex(max(0, self.style_box.findData(w.style_path)))
                self.piece_box.setCurrentIndex(w.pieces.index(w.piece))
                self._quiet = False
                return
            self.work = res
            self._new_shape()
        self._run(read, done)

    # -------------------------------------------------------------- showing it
    def _base(self, sheet, size: int) -> Image.Image:
        """The clean texture without designs, kept: a design that is moved does not touch it."""
        key = sheet.surfaces[0], size
        if key not in self._bases:
            self._bases[key] = self.work.base_picture(sheet, size)
        return self._bases[key]

    def _show(self, size: int) -> None:
        if self.busy or self.work is None:
            return
        if size == DRAG:
            self.slow.start()
        # a sheet a tiny part of the item uses needs no large picture
        size = size if len(self.work.sheets) < 5 else min(size, 1024)
        self.item_view.show_pictures([self.work.picture_with(s, size, self._base(s, size))[0] for s in self.work.sheets])
        if size != DRAG and self.tabs.currentIndex() == 1:
            self._show_sheet()

    def _sheet(self):
        i = self.sheet_box.currentIndex()
        return self.work.sheets[i] if self.work and 0 <= i < len(self.work.sheets) else None

    def _show_sheet(self):
        s = self._sheet()
        if self._quiet or self.busy or s is None:
            return
        if self.before.isChecked() and s.file:
            im = design.open_rgb(s.file)
            im.thumbnail((STILL, STILL))
        else:
            im = self.work.picture_with(s, STILL, self._base(s, STILL))[0]
        cloth = self.work.cloth(s, 512, max(1, round(512 * im.height / im.width)))
        dim = Image.fromarray(np.where(cloth, 0, 150).astype(np.uint8)).resize(im.size, Image.BILINEAR)
        im = im.copy()
        im.paste((34, 36, 40), mask=dim)
        self.sheet_view.show_picture(pil_to_pixmap(im))
        self._boxes()

    def _boxes(self):
        s = self._sheet()
        mine = [c for c in self.work.cleans if s and c.sheet in s.surfaces]
        self.sheet_view.boxes = [c.box for c in mine]
        c = self._chosen_clean()
        self.sheet_view.current = next((i for i, x in enumerate(mine) if x is c), -1)
        self.sheet_view.update()

    # -------------------------------------------------------------- removing text
    def _fill_lists(self, clean=0, layer=0):
        self._quiet = True
        self.clean_list.clear()
        for i, c in enumerate(self.work.cleans, 1):
            self.clean_list.addItem("Text or logo %d  (%s)" % (i, os.path.basename(getattr(self.work.sheet_of(c.sheet), "image", "")) or c.sheet))
        self.layer_list.clear()
        for la in self.work.layers:
            s = la.source
            self.layer_list.addItem('"%s"' % " ".join(s["text"].split())[:40] if s.get("text") else
                                    s.get("example") or os.path.basename(s.get("file") or "")
                                    or (s.get("lifted") and "Logo from %s" % s["lifted"]) or "Design")
        self._quiet = False
        self.clean_list.setCurrentRow(min(clean, self.clean_list.count() - 1))
        self.layer_list.setCurrentRow(min(layer, self.layer_list.count() - 1))
        self._clean_chosen()
        self._layer_chosen()

    def _chosen_clean(self):
        i = self.clean_list.currentRow()
        return self.work.cleans[i] if self.work and 0 <= i < len(self.work.cleans) else None

    def _clean_chosen(self, _i=0):
        if self._quiet or self.work is None:
            return
        c = self._chosen_clean()
        self.clean_box.setEnabled(c is not None)
        if c is not None:
            self._quiet = True
            self.strength.setValue(int(c.strength * 100))
            self.whole.setChecked(c.whole)
            self._quiet = False
        self._boxes()

    def _clean_changed(self, *_a):
        c = self._chosen_clean()
        if self._quiet or c is None:
            return
        c.strength, c.whole = self.strength.value() / 100, self.whole.isChecked()
        self.strength.setEnabled(not c.whole)
        self._kept = False
        self.clean_timer.start()

    def _boxed(self, box):
        s = self._sheet()
        if self.busy or s is None:
            return
        if not s.file:
            self.status.setText("This part has only a color, no texture: there is no print to remove.")
            return
        if s.tiles != (1.0, 1.0):
            self.status.setText("This texture is repeated all over the item, so a print on it can't be taken off at one place.")
            return
        self.work.cleans.append(design.Clean(s.surfaces[0], box))
        self._kept = False
        self._fill_lists(len(self.work.cleans) - 1, self.layer_list.currentRow())
        self._clean()

    def _drop_clean(self):
        c = self._chosen_clean()
        if c is not None and not self.busy:
            self.work.cleans.remove(c)
            moved = self._lifted(c)
            if moved is not None:               # not twice on the item
                self.work.layers.remove(moved)
            self._fill_lists(self.clean_list.currentRow(), self.layer_list.currentRow())
            self._clean()

    def _clean(self, said: str = ""):
        """Takes the marked prints off (a second or two for a large texture)."""
        if self.busy and self.side.isEnabled():
            return
        work = self.work
        self._lock("Removing the text\u2026" if work.cleans else "Reading the textures\u2026")

        def do(_t):
            return {(s.surfaces[0], n): work.base_picture(s, n) for s in work.sheets for n in (STILL, DRAG)}

        def done(res):
            if self._failed(res, "Removing the text"):
                return
            self._bases = res
            self._free(said)
            self._show(STILL)
            self._show_sheet()
        self._run(do, done)

    def find_prints(self):
        if self.busy:
            return
        work = self.work
        self._lock("Looking for writing and logos\u2026")

        def done(res):
            if self._failed(res, "Looking for text"):
                return

            def overlaps(a, b):
                return a.sheet == b.sheet and a.box[0] < b.box[2] and b.box[0] < a.box[2] and a.box[1] < b.box[3] and b.box[1] < a.box[3]
            new = [c for c in res if not any(overlaps(c, o) for o in work.cleans)]
            work.cleans += new
            if new:
                self._kept = False
            self._fill_lists(len(work.cleans) - 1, self.layer_list.currentRow())
            if not new:
                self._free("Nothing that looks like writing was found. Draw a box around it on the texture."
                           if not work.cleans else "Nothing more was found.")
                self.tabs.setCurrentIndex(1)
                self._show_sheet()
                return
            s = work.sheet_of(new[0].sheet)
            self.sheet_box.setCurrentIndex(work.sheets.index(s))
            self.sheet_view.look_at(new[0].box if len(new) == 1 else None)
            said = "%d %s taken off. If something is wrong, choose it in the list and press Bring back." % (
                len(new), "place was" if len(new) == 1 else "places were")
            if len(new) > 4:                # shoes and the like: parts in another colour look like logos
                said = ("%d places were taken off. That is a lot: colored parts can look like logos. Check the list and "
                        "press Bring back for those that should stay, or mark only the logo yourself." % len(new))
            self._clean(said)
        self._run(lambda _t: work.find_prints(), done)

    # -------------------------------------------------------------- the maker's logo as a design
    def _lifted(self, c):
        return next((la for la in self.work.layers if la.source.get("lifted") and la.source.get("sheet") == c.sheet
                     and tuple(la.source.get("box") or ()) == tuple(c.box)), None)

    def lift_logo(self):
        c = self._chosen_clean()
        if c is None or self.busy:
            return
        work, there = self.work, self._lifted(c)
        if there is not None:
            self.layer_list.setCurrentRow(next(i for i, la in enumerate(work.layers) if la is there))
            self.tabs.setCurrentIndex(0)
            return
        self._lock("Picking up the logo\u2026")

        def done(la):
            if self._failed(la, "Picking up the logo"):
                return
            if la is None:
                self._free("This logo can't be picked up. Try a box that fits closer around it.")
                return
            work.layers.append(la)
            self._kept = False
            self._free("The logo is a design now: drag it to move it, drag a corner to change its size.")
            self._fill_lists(self.clean_list.currentRow(), len(work.layers) - 1)
            self.tabs.setCurrentIndex(0)
            self.item_view.face(la.facing)
            self.item_view.setFocus()
            self._show(STILL)
        self._run(lambda _t: work.lift(c), done)

    def erase_parts(self):
        la = self._layer()
        if la is None or self.busy:
            return
        dlg = EraseDialog(la, self)
        if dlg.exec() == QDialog.Accepted:
            la.gone = dlg.gone()
            self._changed()

    # -------------------------------------------------------------- own designs
    def _layer(self):
        i = self.layer_list.currentRow()
        return self.work.layers[i] if self.work and 0 <= i < len(self.work.layers) else None

    def _layer_chosen(self, _i=0):
        if self._quiet or self.work is None:
            return
        la = self._layer()
        self.layer_box.setEnabled(la is not None)
        self.item_view.update()
        self.edit_text.setVisible(la is not None and "text" in la.source)
        self.ground.setVisible(la is not None and bool(la.source.get("ground")))
        if la is None:
            return
        self._quiet = True
        self.width_box.setValue(la.width)
        self.angle.setValue(la.angle)
        self.opacity.setValue(int(la.opacity * 100))
        self.weave.setValue(int(la.weave * 100))
        self.mirror.setChecked(la.mirror)
        self.spot.setCurrentIndex(0)
        self._quiet = False

    def _layer_changed(self, *_a):
        la = self._layer()
        if self._quiet or la is None:
            return
        la.width, la.angle = self.width_box.value(), self.angle.value()
        la.opacity, la.weave, la.mirror = self.opacity.value() / 100, self.weave.value() / 100, self.mirror.isChecked()
        self._changed()

    def _changed(self):
        self._kept = False
        if not self.quick.isActive():
            self.quick.start()

    def add_art(self, art: Image.Image, source: dict, spot: str = "") -> None:
        """A new design, at the front or, when there is one already, just below it."""
        width = self.work.usual_width()
        width = min(width, width * 1.1 * art.width / max(1, art.height))
        high = width * art.height / max(1, art.width)
        place = self.work.spot(spot or ("front upper" if not self.work.layers else "front lower"), high)
        if place is None:
            self.status.setText("There is no place for a design on this piece.")
            return
        self.work.layers.append(design.Layer(art, place[0], place[1], round(width, 1), source=source))
        self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
        self.tabs.setCurrentIndex(0)
        self.item_view.face(place[1])
        self._changed()

    def designs_dir(self) -> str:
        return os.path.join(self.settings.get("created_dir") or config.DEFAULTS["created_dir"], "Designs")

    def pick_picture(self):
        path, _f = QFileDialog.getOpenFileName(self, "Picture for the design", self.settings.get("designs_from") or self.designs_dir(),
                                               "Pictures (%s)" % " ".join("*" + e for e in design_art.PICTURES))
        if path:
            self.settings["designs_from"] = os.path.dirname(path)
            self.add_picture(path)

    def add_picture(self, path: str) -> None:
        try:
            art = design_art.open_art(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Picture", "This picture can't be opened: %s" % e)
            return
        ground = design_art.has_ground(art)
        self.add_art(art, {"file": path, "ground": ground})
        if ground:
            self.status.setText('The picture has a plain background. "Remove background" cuts the design out.')

    def pick_text(self, layer=None):
        dlg = TextDialog(layer.source if layer else self.settings.get("design_text"), self)
        if dlg.exec() != QDialog.Accepted:
            return
        s = dlg.source()
        self.settings["design_text"] = {k: v for k, v in s.items() if k != "text"}
        art = text_picture(s)
        if layer is None:
            self.add_art(art, s)
            return
        layer.width = round(layer.width * art.width / art.height * layer.art.height / layer.art.width, 1)    # letters keep their height
        layer.art, layer.source, layer.gone = art, s, None
        self._fill_lists(self.clean_list.currentRow(), self.layer_list.currentRow())
        self._changed()

    def pick_example(self):
        dlg = GalleryDialog(self.designs_dir(), self)
        if dlg.exec() == QDialog.Accepted and dlg.chosen:
            kind, what = dlg.chosen
            if kind == "file":
                self.add_picture(what)
            else:
                self.add_art(design_art.example(what), {"example": what})

    def _cut_out(self):
        la = self._layer()
        if la is None:
            return
        w = la.art.width
        la.art, la.gone = design_art.without_ground(la.shown()), None
        la.width = round(la.width * la.art.width / w, 1)
        la.source = {**la.source, "ground": False}
        self._layer_chosen()
        self._changed()

    def _placed(self, point, triangle):
        la = self._layer()
        if la is not None and not self.busy:
            la.at, la.facing = self.work.facing_at(point, triangle, max(3.0, la.width * .35))
            self._changed()

    def _to_spot(self):
        la, key = self._layer(), self.spot.currentData()
        if la is None or not key:
            return
        if key.endswith("chest"):
            self.width_box.setValue(min(la.width, max(4.0, self.work.usual_width() * .4)))
        place = self.work.spot(key, la.width * la.art.height / max(1, la.art.width))
        if place:
            la.at, la.facing = place
            self.item_view.face(place[1])
            self._changed()

    def _on_top(self):
        la = self._layer()
        if la is not None:
            self.work.layers.remove(la)
            self.work.layers.append(la)
            self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
            self._changed()

    def _drop_layer(self):
        la = self._layer()
        if la is not None and not self.busy:
            self.work.layers.remove(la)
            self._fill_lists(self.clean_list.currentRow(), self.layer_list.currentRow())
            self._changed()

    # -------------------------------------------------------------- saving
    def _say_where(self):
        try:
            _root, path, _f = design.places(self.work.item_path, self.name.text())
            self.where.setText("New files only, in %s. The maker's files are not changed." % os.path.dirname(path))
        except design.CantDo as e:
            self.where.setText(str(e))

    def save(self, send: bool):
        if self.busy:
            return
        if not self.work.layers and not self.work.cleans:
            self.status.setText("Remove a text or add a design first.")
            return
        name = design.free_name(self.work.item_path, self.name.text() or "My design")
        work, solid = self.work, self.solid.isChecked()
        self._lock("Saving\u2026")

        def done(res):
            if self._failed(res, "Saving"):
                return
            self._kept = True
            applog.log("designer: saved %s" % res)
            self._free('Saved as "%s".' % name)
            self.name.setText(design.free_name(work.item_path, name))
            self.saved.emit(res, send)
        self._run(lambda _t: design.save(work, name, solid), done)


# ------------------------------------------------------------------ from the main window
def can_design(row) -> bool:
    """Items with a mesh, and their materials."""
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf") and (
        row.subtype == "Material Preset" or row.subtype not in bases.NOT_LOADERS + bases.VARIATIONS + ("Character", "Figure"))


def open_designer(win, row) -> DesignerDialog:
    """For an item, for one of its styles (it is the look to start from), or for a design made here (goes on with it)."""
    found: dict = {}
    roots = win.daz_library_roots()

    def at_path(index, path):
        r = index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
        return index.get(r[0]) if r else None

    def start():
        index = Index(config.DB_PATH)
        try:
            path = row.primary_path
            if row.subtype == "Material Preset":
                if design.recipe_of(path):
                    found["row"] = at_path(index, design.item_of(path))
                    return design.reopen(path, roots)
                item, _ids = bases.family_of(index, row)
                if item is None:
                    raise design.CantDo("The item this style is for is not in your library, or it is a skin or make-up.")
                found["row"] = item
                return design.Work(item.primary_path, roots, style_path=path)
            found["row"] = row
            return design.Work(path, roots)
        finally:
            index.conn.close()

    def styles(work):
        item = found.get("row")
        if item is None:
            return []
        index = Index(config.DB_PATH)
        try:
            out = [index.get(i) for i in bases.styles_of(index, item)]
        finally:
            index.conn.close()
        up = os.path.dirname(item.primary_path)
        got = []
        for r in out:
            if r is not None and r.subtype == "Material Preset" and r.primary_path.lower().endswith(".duf"):
                d = os.path.relpath(r.dir, up).replace("\\", "/") if r.dir.startswith(up) else os.path.basename(r.dir)
                got.append(("%s / %s" % (d, r.name) if d != "." else r.name, r.primary_path))
        return got

    dlg = DesignerDialog(row.name, start, styles, win.settings, win)
    dlg.setAttribute(Qt.WA_DeleteOnClose)

    def saved(path, send):
        lib = win.index.library_for_path(path)
        config.save(win.settings)
        if lib is None:
            return

        def then():
            new = at_path(win.index, path)
            if new is None:
                applog.log("designer: the scan did not list %s" % path)
                return
            from . import itempage
            item = found.get("row")
            if item is not None:
                itempage.open_item(win, item, select=new)
            if send:
                win.send_rows([new], "daz")
        win.rescan(only=lib["id"], then=then, quick=_folders(lib["path"], os.path.dirname(path)))
    dlg.saved.connect(saved)
    dlg.show()
    return dlg


def _folders(top: str, d: str) -> set:
    """The new folder and those above it up to the item's: they are new as well."""
    out = set()
    for _ in range(3):
        out.add(d)
        d = os.path.dirname(d)
    return {x for x in out if os.path.normcase(x).startswith(os.path.normcase(top.rstrip("\\/")))}
