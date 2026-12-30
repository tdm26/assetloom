"""The window that takes a print off a piece of clothing and puts own designs on it (design.py does the work)."""
from __future__ import annotations

import copy
import json
import os

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
                           QShortcut, QTransform)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFontComboBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import applog, bases, config, dazfile, design, design_art, meshview, refit, tailor, tailor_fix, wearer
from ..db import Index
from . import draw, stage, viewer
from .dialogs import ColorButton, pil_to_pixmap
from .drawpanel import DrawPanel
from .poses import PoseBox, standing_in
from .model import TO_BLENDER, Fitting, ModelButton, keep, name_of, put_in_list
from .tools import _Task

DRAG, STILL = 768, 2048             # texture sizes shown while something moves, and when it rests
SPOTS = (("Front, upper", "front upper"), ("Front, middle", "front middle"), ("Front, lower", "front lower"),
         ("Left chest", "left chest"), ("Right chest", "right chest"), ("Back, upper", "back upper"),
         ("Back, middle", "back middle"), ("Back, lower", "back lower"), ("Left side", "left side"), ("Right side", "right side"),
         ("Left sleeve", "left sleeve"), ("Right sleeve", "right sleeve"))
# the ways to look at the item, and the sides of it: the angle around it and from above
MODES = (("3D", "3d", "The item from all around"), ("2D", "2d", "One side of the item, flat like a drawing"),
         ("2D + 3D", "both", "Both beside each other"), ("All sides", "all", "Front, back, left and right at once"),
         ("Draw", "draw", "Make your own design and see it on the clothing while you draw"),
         ("Remove text", "text", "The texture: mark text or logos that should go"))
SIDES = (("Front", 0.0, 0.0), ("Back", np.pi, 0.0), ("Left", np.pi / 2, 0.0), ("Right", -np.pi / 2, 0.0), ("Top", 0.0, 1.5))
PARTS = ".design.json"              # beside the picture of a kept drawing: what is on it
TIP_3D = ("Drag a design to move it, a corner of its frame to make it smaller or bigger, the round handle to turn it. Arrow keys "
          "move it a little, + and - change its size. Drag beside the clothing (or with the right button) to turn the view. "
          "Wheel: zoom.")
TIP_FLAT = ("Drag a design to move it, a corner of its frame to make it smaller or bigger, the round handle to turn it. It holds on to "
            "the middle of the item. Drag beside a design with the right button to move the view. Wheel: zoom.")
TIP_DRAW = ("Draw on the board, or right on the clothing beside it. Hold still at the end of a line for a clean shape. With Select you "
            "move, size and turn things; double-click a text or pen shape to change it. ? shows all shortcuts.")
TIP_2D = "Draw a box around the text or logo that should go. Wheel: zoom. Right button: move the picture. Del: take a box away."


# ------------------------------------------------------------------ text as a picture
def text_picture(s: dict) -> Image.Image:
    """The picture of a text design. s: text, font, bold, italic, color, outline, outline_color, arc,
    space (between the letters), color2 and grad (down, across, round)"""
    lines = [t for t in str(s.get("text") or "").splitlines()] or [""]
    font = QFont(s.get("font") or "Arial")
    font.setPixelSize(260)
    font.setBold(bool(s.get("bold", True)))
    font.setItalic(bool(s.get("italic")))
    if s.get("space"):
        font.setLetterSpacing(QFont.AbsoluteSpacing, float(s["space"]) * 2.6)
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
    b = path.boundingRect()
    p.translate(b.center())
    p.fillPath(path.translated(-b.center()), draw.ink({"c": s.get("color") or "#ffffff", "c2": s.get("color2"), "grad": s.get("grad")},
                                                      b.width(), b.height()))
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
        v = self.view
        got = None if v.plain else v.handles()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if v.title:
            p.setPen(QColor(255, 255, 255, 150))
            p.drawText(QPointF(10, 20), v.title)
        line = None if v.plain else v.middle_line()
        if line is not None:
            p.setPen(QPen(QColor("#ffb14a") if v.snapped else QColor(255, 255, 255, 60), 1, Qt.DashLine))
            p.drawLine(QPointF(line, 0), QPointF(line, self.height()))
        if got is None:
            p.end()
            return
        corners, top, knob = got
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
        la = v.designs()[1]
        text = "%.1f x %.1f cm" % (la.width, la.width * la.art.height / max(1, la.art.width))
        box = QRectF(p.fontMetrics().boundingRect(text)).adjusted(-6, -3, 6, 3)
        box.moveCenter(QPointF(float(corners[:, 0].mean()), float(min(self.height() - 14, corners[:, 1].max() + 18))))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, Qt.AlignCenter, text)
        p.end()


class ItemView(stage.Stage, viewer.GLView):
    placed = Signal(object, int)    # where on the item, which triangle
    sized = Signal(float)           # so many times as wide
    turned = Signal(float)          # the new angle
    picked = Signal(int)            # which of the designs
    remove = Signal()
    settled = Signal()

    def __init__(self, parent=None, flat=False):
        super().__init__(parent)
        self.mesh, self.grid, self.holds = None, False, ""
        self.flat, self.title, self.plain, self.snapped = flat, "", False, False
        self.shown, self.along = None, None     # the item in the shape of the model it is on, and what goes there
        self.lit = not flat
        if self.lit:
            stage.finer(self)
        self.waiting = None
        self.pen = lambda phase, pos, got: False        # draws on the item, when it wants to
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

    # ------------------------------------------------------------ where it is seen from
    def _matrices(self):
        """A flat view shows sizes as they are, wherever they are on the item."""
        proj, view, eye = super()._matrices()
        if self.flat:
            half, far = self.half_height(), self.dist + self.radius * 6
            proj = np.eye(4, dtype=np.float32)
            proj[0, 0], proj[1, 1] = self.height() / max(1, self.width()) / half, 1 / half
            proj[2, 2], proj[2, 3] = -2 / (2 * far), 0          # also what lies behind the eye
        return proj, view, eye

    def half_height(self) -> float:
        return float(self.dist * np.tan(np.radians(20)))

    def look_from(self, name: str) -> None:
        """One of SIDES, with all of the item in view."""
        self.yaw, self.pitch = next((y, p) for n, y, p in SIDES if n == name)
        self.side = name
        if self.flat:
            self.title = {"Left": "Left (of the wearer)", "Right": "Right (of the wearer)"}.get(name, name)
        self.whole()

    def whole(self) -> None:
        if self.mesh is None:
            return
        lo, hi = (self.shown or self.mesh).box()
        self.target = ((lo + hi) / 2).astype(np.float32)
        wide = max(hi[0] - lo[0], hi[2] - lo[2]) / 2
        self.dist = float(max(self.radius * 2.3, wide * 1.1 / np.tan(np.radians(20)) * self.height() / max(1, self.width()) + wide / 2))
        if self.flat:
            _proj, view, _eye = self._matrices()
            q = np.abs((np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) - self.target)
                       @ view[:3, :3].T.astype(float)).max(0)
            self.dist = float(max(q[1], q[0] * self.height() / max(1, self.width())) * 1.08 / np.tan(np.radians(20)))
        self.update()

    def close_up(self, la) -> None:
        """Looks at one design from near by."""
        la = self._there(la)
        self.target = np.asarray(la.at, np.float32)
        big = max(la.width, la.width * la.art.height / max(1, la.art.width))
        self.dist = float(max(4.0, big) * 1.9)
        if self.flat:                       # the side the design is on
            self.look_side(la.facing)
        else:
            self.face(la.facing)
        self.update()

    def look_side(self, facing) -> None:
        f = np.asarray(facing)
        name = ("Left" if f[0] > 0 else "Right") if abs(f[0]) > abs(f[2]) else "Front" if f[2] > 0 else "Back"
        near = self.target, self.dist
        self.look_from(name)
        self.target, self.dist = near

    def away(self, facing, at) -> bool:
        """Whether a place on the item looks away from here."""
        _proj, view, eye = self._matrices()
        to_eye = view[2, :3] if self.flat else eye - np.asarray(at)
        return bool(to_eye @ np.asarray(facing) <= .3 * np.linalg.norm(to_eye))    # nor from the edge

    def middle_line(self):
        """Where the middle of the item is, in the flat view of its front or back."""
        if not self.flat or self.mesh is None or abs(np.sin(self.yaw)) > .01 or self.mesh.flat:
            return None
        lo, hi = self.mesh.box()
        return float(self.on_screen([(lo + hi) / 2])[0][0])

    def handles(self):
        """(the corners of the chosen design, the middle of its top, the handle to turn it) in the window, or None"""
        la = self.designs()[1]
        if la is None or self.mesh is None:
            return None
        la = self._there(la)
        if self.away(la.facing, la.at):
            return None                         # it is on the other side
        q = self.on_screen(la.corners())
        out = q[4] - q[[2, 3]].mean(0)
        return q[:4], q[4], q[4] + out / max(1e-6, np.linalg.norm(out)) * 26

    def _there(self, la):
        """A design where it is seen: on the item as the model wears it."""
        if self.along is None:
            return la
        x = copy.copy(la)
        x.at, x.facing = tuple(self.along.at(la.at)), tuple(self.along.facing(la.at, la.facing))
        return x

    def put_on(self, pos) -> None:
        """Shows the item in another shape: ``pos``, where its points are on the model. None: as it was made. Designs keep
        their places on the item as it was made, so what is saved does not depend on the model."""
        if self.mesh is None or (pos is None and self.shown is None):
            return
        m = self.mesh
        self.shown = None if pos is None else meshview.Mesh(np.asarray(pos, float), m.tri, m.uv, m.surf, m.surfaces)
        self.along = None if pos is None else refit.Along(m.pos, m.normal, self.shown.pos, self.shown.normal)
        s = self.shown or m
        for p, t in zip(self.parts, self.sheets):
            v = m.tri[t].reshape(-1)
            p.pos = np.ascontiguousarray(np.concatenate([s.pos[v], s.pos[v] - s.normal[v] * .02]), np.float32)
            p.nor = np.ascontiguousarray(np.concatenate([s.normal[v], -s.normal[v]]), np.float32)
            p.lo, p.hi = p.pos.min(0), p.pos.max(0)
            p.fresh = p.vao is not None
        self.update()

    def show_mesh(self, mesh, sheets) -> None:
        """``sheets``: [the triangles of each]"""
        self.shown, self.along, self.sheets = None, None, list(sheets)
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
        if self.flat:
            self.look_from(getattr(self, "side", "Front"))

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
        self.draw()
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
        back = np.linalg.inv((proj @ view).astype(float))
        d = back @ np.array([x, y, 1, 1.0])
        if self.flat:
            eye = (back @ np.array([x, y, -1, 1.0]))[:3]
        d = d[:3] / d[3] - eye
        got = meshview.hit(self.shown or self.mesh, eye, d / np.linalg.norm(d))
        if got is None or self.shown is None:
            return got
        return got[2] @ self.mesh.pos[self.mesh.tri[got[1]]], got[1], got[2]    # the place on the item as it was made

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.setFocus()
        self.holds = ""
        if e.button() != Qt.LeftButton:
            return
        pos = np.array([e.position().x(), e.position().y()])
        there = self.under(e.position())
        if there is not None and self.pen("start", pos, there):
            self.holds = "pen"
            return
        got = self.handles()
        if got is not None:
            corners, _top, knob = got
            la = self.designs()[1]
            self.mid = self.on_screen([self._there(la).at])[0]
            if np.linalg.norm(knob - pos) < 11:
                self.holds, self.start = "turn", la.angle - self._angle(pos)
                return
            if np.linalg.norm(corners - pos, axis=1).min() < 11:
                self.holds, self.far = "size", max(4.0, np.linalg.norm(pos - self.mid))
                return
        layers, la = self.designs()
        if there is None or not layers:
            return
        # the one that is chosen first, then the others from the top
        for x in ([la] if la is not None else []) + layers[::-1]:
            if x.holds(there[0]) and np.asarray(x.facing) @ self.mesh.face[there[1]] > 0:
                if x is not la:
                    self.picked.emit(next(i for i, y in enumerate(layers) if y is x))
                self.holds, self.grip = "move", self.on_screen([self._there(x).at])[0] - pos      # it does not jump to the pointer
                return
        if la is not None:
            self.holds, self.grip = "move", np.zeros(2)
            self.placed.emit(there[0], there[1])

    def _angle(self, pos) -> float:
        return float(np.degrees(np.arctan2(self.mid[1] - pos[1], pos[0] - self.mid[0])))

    def _move_to(self, pos) -> None:
        line = self.middle_line()
        self.snapped = self.holds == "move" and line is not None and abs(pos[0] - line) < 6
        if self.snapped:                                # it stays on the middle of the shirt
            pos = np.array([line, pos[1]])
        got = self.under(QPointF(*pos))
        if got:
            self.placed.emit(got[0], got[1])

    def mouseMoveEvent(self, e):
        pos = np.array([e.position().x(), e.position().y()])
        if self.holds == "pen":
            self.pen("go", pos, self.under(e.position()))
        elif self.holds == "move":
            self._move_to(pos + self.grip)
        elif self.holds == "size":
            far = max(4.0, np.linalg.norm(pos - self.mid))
            self.sized.emit(far / self.far)
            self.far = far
        elif self.holds == "turn":
            a = (self.start + self._angle(pos) + 180) % 360 - 180
            straight = round(a / 90) * 90
            self.turned.emit(float(straight if abs(a - straight) < 3 else a))
        elif self.flat and e.buttons():                 # a flat view is moved, not turned
            p = e.position().toPoint()
            d, self.last = p - self.last, p
            view, k = self._matrices()[1], 2 * self.half_height() / max(1, self.height())
            self.target = self.target - (view[0, :3] * d.x() - view[1, :3] * d.y()) * np.float32(k)
            self.update()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, _e):
        if self.holds == "pen":
            self.holds = ""
            self.pen("end", None, None)
        elif self.holds:
            self.holds, self.snapped = "", False
            self.settled.emit()

    def keyPressEvent(self, e):
        la = self.designs()[1]
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if la is None:
            super().keyPressEvent(e)
        elif step:
            self._move_to(self.on_screen([self._there(la).at])[0] + np.array(step) * (2 if e.modifiers() & Qt.ShiftModifier else 8))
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
        self.space = QSlider(Qt.Horizontal, minimum=-20, maximum=100, value=int(s.get("space") or 0))
        self.more = {k: s.get(k) for k in ("color2", "grad")}          # set on the drawing board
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
        f.addRow("Letter gap", self.space)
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
        for w in (self.outline, self.arc, self.space):
            w.valueChanged.connect(self._show)
        self._show()

    def source(self) -> dict:
        return {"text": self.text.toPlainText(), "font": self.font_box.currentFont().family(), "bold": self.bold.isChecked(),
                "italic": self.italic.isChecked(), "color": self.color.color, "outline": self.outline.value(),
                "outline_color": self.outline_color.color, "arc": self.arc.value(), "space": self.space.value(),
                **{k: v for k, v in self.more.items() if v}}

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
    """The Design Studio for one item. It is shown in the Design tab of the main window (studio.py).

    ``open_it``: () -> design.Work, called beside the window. ``styles``: () -> [(name, file)] to start from."""
    saved = Signal(str, str)        # the new style, and where to send it: "", "daz" or "blender"
    fitted = Signal(str)            # the item was converted for another figure: the new file

    def __init__(self, title: str, open_it, styles, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Text and designs on %s" % title)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(1240, 800)
        self.settings, self.work, self.title = settings, None, title
        self.busy, self.again, self.closed = False, False, False
        self._bases: dict = {}
        self._below = None
        self._tasks: list = []
        self._quiet = False
        self.mode, self.flats, self._was_wide = "", [], 0
        self.past, self.next, self._now = [], [], []        # what the designs were like, to go back to
        self._drawing, self._put, self._anchor = None, None, None
        self.fitting = None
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
        bar = QHBoxLayout()
        bar.setSpacing(3)
        self.mode_btns = QButtonGroup(self)
        for i, (name, _key, tip) in enumerate(MODES):
            b = QPushButton(name, checkable=True)
            b.setToolTip(tip)
            self.mode_btns.addButton(b, i)
            bar.addWidget(b)
        bar.addStretch(1)
        self.undo_btn, self.redo_btn = QPushButton("Undo"), QPushButton("Redo")
        self.undo_btn.setToolTip("Ctrl+Z")
        self.redo_btn.setToolTip("Ctrl+Y")
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.redo_btn)
        left.addLayout(bar)
        self.view_bar = QWidget()
        bar = QHBoxLayout(self.view_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(3)
        self.side_btns = []
        for name, _y, _p in SIDES:
            b = QPushButton(name)
            b.setToolTip("Look at the item from here. Left and right are those of the person who wears it."
                         if name in ("Left", "Right") else "Look at the item from here")
            b.clicked.connect(lambda _c=False, n=name: self.look_from(n))
            self.side_btns.append(b)
            bar.addWidget(b)
        bar.addSpacing(10)
        self.near_btn, self.whole_btn = QPushButton("Close-up"), QPushButton("Whole item")
        self.near_btn.setToolTip("Goes near to the chosen design")
        self.spin_btn = QPushButton("Spin", checkable=True)
        self.spin_btn.setToolTip("Turns the item slowly around")
        self.compare_btn = QPushButton("Before")
        self.compare_btn.setToolTip("Hold it down to see the item as it was")
        self.plain_btn = QPushButton("Preview", checkable=True)
        self.plain_btn.setToolTip("Hides the frame and the lines: the item as it will be sent")
        for b in (self.near_btn, self.whole_btn, self.spin_btn, self.compare_btn, self.plain_btn):
            bar.addWidget(b)
        self.worn = QCheckBox("Worn", checked=bool(self.settings.get("design_worn", True)))
        self.worn.setToolTip("Shows the item on a model")
        self.model = ModelButton(self.settings)
        self.poses = PoseBox(self.settings)
        self.poses.setToolTip("Shows the item and your designs in a pose. Only for looking: nothing of it is saved")
        self.figure, self.pictures_ = None, {}
        bar.addWidget(self.worn)
        bar.addWidget(self.model)
        bar.addWidget(self.poses)
        bar.addStretch(1)
        left.addWidget(self.view_bar)
        for b in self.mode_btns.buttons() + [self.undo_btn, self.redo_btn] + self.view_bar.findChildren(QPushButton) + [
                self.near_btn, self.whole_btn, self.spin_btn, self.compare_btn, self.plain_btn] + self.side_btns:       # they fit beside each other in a small window
            n = b.fontMetrics().horizontalAdvance(b.text()) + 8
            b.setStyleSheet("QPushButton{padding:4px 3px; min-width:%dpx; max-width:%dpx}" % (n, n))

        self.split = QSplitter()
        self.sheet_page, self.sheet_view, self.item_view = QWidget(), SheetView(), ItemView()
        self.under = stage.underwear_box(self.settings, self.item_view)
        bar.insertWidget(bar.indexOf(self.model) + 1, self.under)
        self.under.setVisible(False)
        self.poses.setVisible(False)
        self.board = draw.Board()
        v = QVBoxLayout(self.sheet_page)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.sheet_box = QComboBox()
        self.sheet_box.setToolTip("The textures of this item")
        self.before = QCheckBox("Show the original")
        top.addWidget(self.sheet_box, 1)
        top.addWidget(self.before)
        v.addLayout(top)
        v.addWidget(self.sheet_view, 1)
        self.flat_page = QWidget()
        self.flat_grid = QGridLayout(self.flat_page)
        self.flat_grid.setContentsMargins(0, 0, 0, 0)
        self.flat_grid.setSpacing(3)
        for w in (self.sheet_page, self.board, self.flat_page, self.item_view):
            self.split.addWidget(w)
            self.split.setCollapsible(self.split.count() - 1, False)
            self.split.setStretchFactor(self.split.count() - 1, 1)
        left.addWidget(self.split, 1)
        self.tip = self._note("")
        left.addWidget(self.tip)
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
        self.draw_btn = QPushButton("Draw your own design")
        g.addWidget(self.draw_btn)
        self.pic_btn, self.text_btn, self.example_btn = QPushButton("Picture..."), QPushButton("Text..."), QPushButton("Examples...")
        for b in (self.pic_btn, self.text_btn, self.example_btn):
            row.addWidget(b)
        g.addLayout(row)
        self.layer_list = QListWidget()
        self.layer_list.setFixedHeight(104)
        self.layer_list.setIconSize(QSize(28, 28))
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
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setToolTip("The same design once more: here, on the other side, or all around the item")
        m = QMenu(self.copy_btn)
        for name, turns in (("Beside this one", (None,)), ("On the other side", (180,)), ("On the wearer's left", (90,)),
                            ("On the wearer's right", (-90,)), ("All around, 4 in all", (90, 180, -90)),
                            ("All around, 6 in all", (60, 120, 180, -120, -60))):
            m.addAction(name, lambda t=turns: self.copy_layer(t))
        self.copy_btn.setMenu(m)
        self.board_btn = QPushButton("Edit drawing")
        self.board_btn.setToolTip("Opens this design on the drawing board: draw on it, or change what is on it")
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
        for i, b in enumerate((self.copy_btn, self.up_btn, self.layer_del, self.board_btn, self.erase_btn, self.mirror,
                               self.edit_text, self.ground)):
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
        self.blend_btn = QPushButton("Save and send to Blender")
        self.blend_btn.setToolTip(TO_BLENDER)
        g.addWidget(self.blend_btn)
        s.addWidget(box)
        s.addStretch(1)
        area = QScrollArea()
        area.setWidget(side)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedWidth(350)
        area.setFrameShape(QScrollArea.NoFrame)
        self.panels = QStackedWidget()
        self.panels.addWidget(area)
        self.panels.addWidget(self._draw_panel())
        self.panels.setFixedWidth(350)
        lay.addWidget(self.panels)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)

        self.quick = QTimer(self, singleShot=True, interval=15, timeout=lambda: self._show(DRAG))
        self.slow = QTimer(self, singleShot=True, interval=250, timeout=self._rest)
        self.clean_timer = QTimer(self, singleShot=True, interval=300, timeout=self._clean)
        self.sheet_view.boxed.connect(self._boxed)
        self.sheet_view.picked.connect(self.clean_list.setCurrentRow)
        self.sheet_view.remove.connect(self._drop_clean)
        self.sheet_box.currentIndexChanged.connect(lambda _i: self._show_sheet())
        self.before.toggled.connect(lambda _c: self._show_sheet())
        self.find_btn.clicked.connect(lambda: self.find_prints())
        self.mark_btn.clicked.connect(lambda: self.set_mode("text"))
        self.clean_list.currentRowChanged.connect(self._clean_chosen)
        self.strength.valueChanged.connect(self._clean_changed)
        self.whole.toggled.connect(self._clean_changed)
        self.clean_del.clicked.connect(lambda: self._drop_clean())
        self._listen(self.item_view)
        self.mode_btns.idClicked.connect(lambda i: self._mode_clicked(MODES[i][1]))
        self.undo_btn.clicked.connect(lambda: self.undo())
        self.redo_btn.clicked.connect(lambda: self.redo())
        self.near_btn.clicked.connect(lambda: self._layer() and [v.close_up(self._layer()) for v in self._views()])
        self.whole_btn.clicked.connect(lambda: [v.whole() for v in self._views()])
        self.spin_btn.toggled.connect(self.item_view.toggle_auto)
        self.worn.toggled.connect(self._worn)
        self.model.changed.connect(lambda _w: self._put_on())
        self.model.another.connect(self._for_another)
        self.model.says.connect(lambda t: self.busy or self.status.setText(t))
        self.poses.changed.connect(self._put_on)
        self.poses.says.connect(lambda t: self.busy or self.status.setText(t))
        self.compare_btn.pressed.connect(self._show_before)
        self.compare_btn.released.connect(lambda: self._show(STILL))
        self.plain_btn.toggled.connect(self._plain)
        self.draw_btn.clicked.connect(lambda: self.draw_new())
        self.board_btn.clicked.connect(lambda: self.draw_edit(self._layer()))
        self.less_btn.clicked.connect(lambda: self.width_box.setValue(self.width_box.value() / 1.1))
        self.more_btn.clicked.connect(lambda: self.width_box.setValue(self.width_box.value() * 1.1))
        self.erase_btn.clicked.connect(lambda: self.erase_parts())
        self.lift_btn.clicked.connect(lambda: self.lift_logo())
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
        self.save_btn.clicked.connect(lambda: self.save())
        self.send_btn.clicked.connect(lambda: self.save("daz"))
        self.blend_btn.clicked.connect(lambda: self.save("blender"))
        QShortcut(QKeySequence(Qt.Key_Delete), self.layer_list, lambda: self._drop_layer(), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Delete), self.clean_list, lambda: self._drop_clean(), context=Qt.WidgetShortcut)
        self.set_mode("3d")

    def _listen(self, v: ItemView) -> None:
        v.designs = lambda: (self.work.layers if self.work and not self.busy else [], self._layer())
        v.picked.connect(self.layer_list.setCurrentRow)
        v.turned.connect(self.angle.setValue)
        v.remove.connect(self._drop_layer)
        v.placed.connect(self._placed)
        v.sized.connect(lambda k: self.width_box.setValue(self.width_box.value() * k))
        v.pen = self._pen_on_item
        v.settled.connect(self.slow.start)

    def _draw_panel(self) -> QWidget:
        p = self.draw_panel = DrawPanel(self.board)
        p.text.connect(self._board_text)
        p.picture.connect(self._board_picture)
        p.example.connect(self._board_example)
        p.new.connect(self.draw_new)
        p.keep.connect(self._keep_drawing)
        p.finished.connect(lambda: self.set_mode("3d"))
        self.board.edited.connect(self._board_edited)
        self.board.wants_text.connect(self._board_text)
        self.board.dropped.connect(self._board_file)
        return p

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
        for w in (self.sheet_view, self.board, self.item_view, self.flat_page, self.model):
            w.setEnabled(False)
        self.status.setText(text)

    def _free(self, text: str = "") -> None:
        self.busy = False
        for w in (self.side, self.sheet_view, self.board, self.item_view, self.flat_page, self.model):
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
        if self.fitting is not None:
            self.fitting.close()
        super().done(code)

    def unsaved(self) -> bool:
        return bool(not self.closed and self.work and (self.work.layers or self.work.cleans) and not getattr(self, "_kept", True))

    def reject(self):
        if self.unsaved() and QMessageBox.question(self, "Design Studio", "Close without saving this design?") != QMessageBox.Yes:
            return
        super().reject()

    # -------------------------------------------------------------- keys
    def event(self, e):
        # the main window has its own Undo: here the keys belong to the design
        if e.type() == QEvent.ShortcutOverride and (e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo) or _redo(e)):
            e.accept()
            return True
        if e.type() == QEvent.ShortcutOverride and self._for_board(e):
            e.accept()
            return True
        return super().event(e)

    def _for_board(self, e) -> bool:
        """The keys of the drawing tools also work while the mouse was last used beside the board."""
        return self.mode == "draw" and not self.busy and not self.board.hasFocus() and self.board.wants(e)

    def keyPressEvent(self, e):
        if self._for_board(e):
            self.board.setFocus()
            self.board.keyPressEvent(e)
        elif e.matches(QKeySequence.Redo) or _redo(e):
            self.redo()
        elif e.matches(QKeySequence.Undo):
            self.undo()
        elif e.key() != Qt.Key_Escape:                  # Escape would close it
            super().keyPressEvent(e)

    # -------------------------------------------------------------- the views
    def _mode_clicked(self, key: str) -> None:
        if key == "draw":
            la = self._layer()
            self.draw_edit(la) if la is not None and la.source.get("drawing") else self.draw_new()
        else:
            self.set_mode(key)

    def set_mode(self, key: str) -> None:
        self.mode = key
        self.mode_btns.button([k for _n, k, _t in MODES].index(key)).setChecked(True)
        n = {"2d": 1, "both": 1, "all": 4}.get(key, 0)
        while len(self.flats) < n:                          # made when they are first asked for
            i = len(self.flats)
            v = ItemView(flat=True)
            v.side, v.plain = SIDES[i][0], self.plain_btn.isChecked()
            v.setMinimumSize(120, 120)
            self._listen(v)
            self.flats.append(v)
            self.flat_grid.addWidget(v, i // 2, i % 2)
            if self.work is not None:
                v.show_mesh(self.work.mesh, [self.work.triangles(s) for s in self.work.sheets])
        for i, v in enumerate(self.flats):
            v.setVisible(i < n)
        for i in (0, 1):
            self.flat_grid.setColumnStretch(i, int(n > i))
            self.flat_grid.setRowStretch(i, int(n > i * 2))
        self.sheet_page.setVisible(key == "text")
        self.board.setVisible(key == "draw")
        self.flat_page.setVisible(n > 0)
        self.item_view.setVisible(key in ("3d", "both", "draw"))
        shown = sum(not self.split.widget(i).isHidden() for i in range(self.split.count()))
        self.split.setSizes([1000 // shown] * self.split.count())
        self.view_bar.setVisible(key != "text")
        for b in self.side_btns:
            b.setVisible(key != "all")
        for w in (self.spin_btn, self.worn):
            w.setVisible(key in ("3d", "both", "draw"))
        for x in (self.model, self.under, self.poses):
            x.setVisible(key in ("3d", "both", "draw") and self.worn.isChecked() and self.figure is not None)
        if self.spin_btn.isHidden():
            self.spin_btn.setChecked(False)
        self.panels.setCurrentIndex(int(key == "draw"))
        self.tip.setText({"text": TIP_2D, "draw": TIP_DRAW}.get(key, TIP_3D if key in ("3d", "both") else TIP_FLAT))
        if key == "all":
            for v, (name, _y, _p) in zip(self.flats, SIDES):
                v.side = name
        QTimer.singleShot(0, self, self._fit_flats)
        self._history_buttons()
        if self.work is not None and not self.busy:
            self._show(STILL)
            if key == "text":
                self._show_sheet()

    def _fit_flats(self) -> None:
        """Once the views have their size."""
        for v in self.flats:
            if v.isVisible() and v.mesh is not None:
                v.look_from(v.side)
        if self.item_view.isVisible() and self.item_view.width() != self._was_wide:       # narrower: all of it is still seen
            self._was_wide = self.item_view.width()
            self.item_view.whole()

    def _views(self) -> list:
        return [v for v in [self.item_view] + self.flats if not v.isHidden() and not v.parentWidget().isHidden()]

    def look_from(self, name: str) -> None:
        for v in self._views():
            v.look_from(name)

    def _look_at(self, facing) -> None:
        """Turns the views to the side a design is on."""
        self.item_view.face(facing)
        if self.flats and self.mode in ("2d", "both"):
            v = self.flats[0]
            v.look_side(facing)
            v.whole()

    def _to_designs(self) -> None:
        """Back from the texture or the board to a view of the item."""
        if self.mode in ("text", "draw"):
            self.set_mode("3d")

    def _plain(self, on: bool) -> None:
        for v in [self.item_view] + self.flats:
            v.plain = on
            v.update()

    def _show_before(self) -> None:
        if self.busy or self.work is None:
            return
        if not self._before:
            was = copy.copy(self.work)
            was.cleans, was._cleaned = [], {}
            self._before = [was.base_picture(s, DRAG * 2) for s in was.sheets]
        for v in self._views():
            v.show_pictures(self._before)

    # -------------------------------------------------------------- going back
    def _rest(self) -> None:
        """Nothing moves any more: the sharp picture, and one step to go back to."""
        self._show(STILL)
        self._step()

    def _look_of(self):
        return [copy.copy(la) for la in self.work.layers]

    def _step(self) -> None:
        if self.work is None or self.busy:
            return
        now = self._look_of()
        if now != self._now:
            self.past = self.past[-80:] + [self._now]
            self.next, self._now = [], now
        self._history_buttons()

    def _fresh_history(self) -> None:
        """After a print was taken off or put back: the steps before belong to another look."""
        self.past, self.next, self._now = [], [], self._look_of()
        self._history_buttons()

    def _history_buttons(self) -> None:
        a, b = (self.board.done or self.board.nodes, self.board.undone) if self.mode == "draw" else (self.past, self.next)
        self.undo_btn.setEnabled(bool(a))
        self.redo_btn.setEnabled(bool(b))

    def _go(self, a: list, b: list) -> None:
        if a and not self.busy:
            b.append(self._now)
            self._now = a.pop()
            self.work.layers = [copy.copy(la) for la in self._now]
            self._kept = False
            self._fill_lists(self.clean_list.currentRow(), max(0, self.layer_list.currentRow()))
            self._show(STILL)
            self._history_buttons()

    def undo(self) -> None:
        if self.busy or self.work is None:
            return
        if self.mode == "draw":
            self.board.undo()
            self._history_buttons()
            return
        self._step()                    # what was not at rest yet is a step too
        self._go(self.past, self.next)

    def redo(self) -> None:
        if self.mode == "draw":
            self.board.redo()
            self._history_buttons()
        elif self.work is not None:
            self._go(self.next, self.past)

    # -------------------------------------------------------------- the item
    def _opened(self, res, said=""):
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
        self._new_shape(said)

    def _new_shape(self, said=""):
        self._new_sheets()
        if self.mode == "draw":                 # the board belongs to a design on the item before
            self.set_mode("3d")
        for v in [self.item_view] + self.flats:
            v.show_mesh(self.work.mesh, [self.work.triangles(s) for s in self.work.sheets])
        self._fill_lists()
        self._clean(said)
        self._find_figure()

    # -------------------------------------------------------------- the model
    def _find_figure(self) -> None:
        """Who the item is made for, and its weave."""
        w = self.work
        self.figure, self.pictures_ = None, {}
        self.item_view.set_model([])
        if w.mesh.flat:
            return

        def look(_t):
            weave = {}
            try:
                weave = wearer.cloth_pictures(w.style_path or w.item_path, w.roots)
                if w.style_path:
                    weave = {**wearer.cloth_pictures(w.item_path, w.roots), **weave}
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                applog.log("design: no weave: %r" % e)
            p = meshview.find(w.piece.geometry_url, w.roots)
            return weave, tailor.figure_for(tailor._made_for(dazfile.load_json(p) or {} if p else {}, w.item_path), w.roots)

        def done(res):
            if w is not self.work or isinstance(res, Exception):
                if isinstance(res, Exception):
                    applog.log("design: no figure: %r" % res)
                return
            self.pictures_, self.figure = res
            for part, s in zip(self.item_view.parts, w.sheets):
                part.relief, part.cut = self.pictures_.get(s.surfaces[0], ("", ""))
            self.item_view.need(f for p in self.item_view.parts for f in (p.relief, p.cut))
            self._worn(self.worn.isChecked(), False)
        self._run(look, done)

    def _worn(self, on: bool, keep=True) -> None:
        if keep:
            self.settings["design_worn"] = on
        for x in (self.model, self.under, self.poses):
            x.setVisible(on and self.figure is not None and not self.worn.isHidden())
        if not on or self.figure is None:
            self.item_view.set_model([])
            self.item_view.put_on(None)
        else:
            self.poses.show_for(self.figure.name, self.work.roots)
            self.model.show_for(self.figure.name, self.work.roots)

    def _for_another(self, model: str, figure: str) -> None:
        """A model of another figure was chosen: the Upgrade tool makes the item for it, and the designs come along."""
        w = self.work
        if self.busy or w is None or self.figure is None:
            return
        kept = self._kept
        head = "%s is a %s character and this was made for %s, so it is converted. The original stays as it is." % (
            name_of(model), figure, self.figure.name)
        styles = [(self.style_box.itemText(i), self.style_box.itemData(i)) for i in range(1, self.style_box.count())]
        self._lock(head)
        f = self.fitting = Fitting(w.item_path, figure, w.roots, self)
        f.says.connect(lambda t: self.status.setText("%s %s\u2026" % (head, t)))

        def read(path):
            new = design.Work(path, w.roots, w.pieces.index(w.piece), w.style_path)
            return new, refit.designs(w, new)

        def opened(res, path):
            self.fitting = None
            if self._failed(res, "Converting it for %s" % figure):
                return
            keep(self.settings, figure, model)
            new, came = res
            self._opened((new, styles), 'This is now "%s", a new item in your library.%s' % (
                name_of(path), "" if came else " Your designs could not come along: please put them on again."))
            self._kept = kept or not (new.layers or new.cleans)
            self.fitted.emit(path)

        def made(what):
            if self.closed:
                return
            if isinstance(what, Exception):
                opened(what, "")
            else:
                self.status.setText("%s Opening it\u2026" % head)
                self._run(lambda _t: read(what), lambda res: opened(res, what))
        f.done.connect(made)
        f.start()

    def _put_on(self) -> None:
        w, fig, model, pose = self.work, self.figure, self.model.w, self.poses.pose
        if fig is None or not self.worn.isChecked():
            return

        def make(_t):
            own = model is not None and model.figure == fig.name
            who = model if own else wearer.plain(fig)
            if w.points is not None:                    # a tattoo or a cut lies on the model's skin
                things = who.beside(None)
                at, pos = who.with_shell(fig, w.points, w.mesh.tri, pose)
                return stage.pieces(who, at, things) + stage.underwear(who, at, things, pos), pos
            hair = "/hair/" in w.item_path.replace("\\", "/").lower()
            if (own or tailor.moves(pose)) and not hair and not w.mesh.flat:    # on the model's own body, fitted as in the Tailor tab
                try:
                    g = tailor.Garment(w.item_path, w.roots, w.pieces.index(w.piece))
                    if g.figure is not None and np.array_equal(g.cloth.pos, w.mesh.pos):
                        worn = tailor_fix.Worn(g, g.cloth, g.joints, who if own else None, pose)
                        things, at = who.beside(g.cloth.pos), lambda t: stage.place(who, t, worn)
                        return stage.pieces(who, at, things) + stage.underwear(who, at, things, worn.pos), worn.pos
                except (design.CantDo, OSError, ValueError, KeyError, IndexError) as e:
                    applog.log("design: shown as it was made: %r" % e)
            things, where = who.as_made(fig, w.mesh, not hair)
            return stage.pieces(who, where, things) + stage.underwear(who, where, things, w.mesh.pos), None

        def done(res):
            if isinstance(res, Exception):
                applog.log("design: model: %r" % res)
            elif w is self.work and fig is self.figure and model is self.model.w and pose == self.poses.pose and self.worn.isChecked():
                v = self.item_view
                was = v.shown or v.mesh
                v.set_model(res[0])
                v.put_on(res[1])
                now = v.shown or v.mesh
                if was is not None and now is not None and len(now.pos):    # the view goes along when it bends down or sits
                    v.target = v.target + ((now.pos.max(0) + now.pos.min(0) - was.pos.max(0) - was.pos.min(0)) / 2).astype(np.float32)
                    v.update()
        self._run(make, done)

    def _new_sheets(self):
        self._before, self._below = [], None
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

    def _pictures(self, size: int) -> list:
        """The textures with the designs. While one is moved, those below it are printed only once."""
        i = self.layer_list.currentRow()
        if size != DRAG or i < 1:
            return [self.work.picture_with(s, size, self._base(s, size))[0] for s in self.work.sheets]
        low, high = copy.copy(self.work), copy.copy(self.work)
        low.layers, high.layers = self.work.layers[:i], self.work.layers[i:]
        if self._below is None or self._below[0] != low.layers or self._below[1] is not self._bases:
            self._below = ([copy.copy(la) for la in low.layers], self._bases,
                           [low.picture_with(s, size, self._base(s, size))[0] for s in self.work.sheets])
        return [high.picture_with(s, size, self._base(s, size), b)[0] for s, b in zip(self.work.sheets, self._below[2])]

    def _show(self, size: int) -> None:
        if self.busy or self.work is None:
            return
        if size == DRAG:
            self.slow.start()
        # a sheet a tiny part of the item uses needs no large picture
        size = size if len(self.work.sheets) < 5 else min(size, 1024)
        views = self._views()
        if views:
            pictures = self._pictures(size)
            for v in views:
                v.show_pictures(pictures)
        if size != DRAG and self.mode == "text":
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
            name = ('"%s"' % " ".join(s["text"].split())[:40] if s.get("text") else
                    s.get("example") or os.path.basename(s.get("file") or "")
                    or (s.get("lifted") and "Logo from %s" % s["lifted"]) or (s.get("drawing") and "Your drawing") or "Design")
            small = la.shown().copy()
            small.thumbnail((56, 56))
            self.layer_list.addItem(QListWidgetItem(QIcon(pil_to_pixmap(_on(small, (110, 116, 124)))), "%s, %s" % (name, _side_of(la.facing))))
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
            self._fresh_history()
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
                self.set_mode("text")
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
            self._to_designs()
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
            self._to_designs()
            self._look_at(la.facing)
            self.item_view.setFocus()
            self._rest()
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
        for v in self._views():
            v.update()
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
        self._step()                    # each of these is a step of its own, however fast they follow
        self.work.layers.append(design.Layer(art, place[0], place[1], round(width, 1), source=source))
        self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
        self._to_designs()
        self._look_at(place[1])
        self._changed()

    # -------------------------------------------------------------- copies
    def copy_layer(self, turns) -> None:
        """The chosen design again: beside it (None) or so many degrees around the item."""
        la = self._layer()
        if la is None or self.busy:
            return
        new = []
        for a in turns:
            to = self.work.slide(la.at, la.facing, la.width * .3, -la.width * .3) if a is None else self.work.around(la.at, a)
            if to:
                n = copy.copy(la)
                n.at, n.facing, n.source = to[0], to[1], dict(la.source)
                n.source.pop("sheet", None)             # "Bring back" is about the maker's logo itself
                new.append(n)
        if not new:
            self.status.setText("There is no cloth there for a copy.")
            return
        self._step()
        self.work.layers += new
        self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
        if len(new) == 1:
            self._look_at(new[0].facing)
        self._changed()

    # -------------------------------------------------------------- drawing
    def draw_new(self) -> None:
        if self.busy or self.work is None:
            return
        place = self.work.spot("front upper", self.work.usual_width())
        if place is None:
            self.status.setText("There is no place for a design on this piece.")
            return
        self._drawing, self._put = None, None
        self._anchor = {"at": place[0], "facing": place[1], "unit": self.work.usual_width() * 1.3 / draw.BOARD}
        self._open_board([], place[1])
        self._tool("brush")

    def draw_edit(self, la) -> None:
        """A drawing goes on; any other design becomes the first thing on the board."""
        if la is None or self.busy:
            return
        objects, box = la.source.get("drawing"), la.source.get("box")
        if not objects or la.gone is not None:
            w, h = la.art.size
            k = 760 / max(w, h)
            o = {"x": 500, "y": 500, "a": 0, "w": w * k, "h": h * k}
            o.update({"k": "text", "text": {k: v for k, v in la.source.items() if k != "box"}} if la.source.get("text") and la.gone is None
                     else {"k": "picture", "png": draw.packed(la.shown())})
            objects, box = [o], [500 - w * k / 2, 500 - h * k / 2, 500 + w * k / 2, 500 + h * k / 2]
        self._drawing, self._put, self._box = la, None, box
        self._open_board(objects, la.facing)
        self._tool("select")

    def _open_board(self, objects, facing) -> None:
        s = self.work.main_sheet()
        a = np.asarray(self._base(s, DRAG))[self.work.cloth(s, DRAG, self._base(s, DRAG).height)]
        c = a[:, :3].mean(0) if len(a) else (110, 115, 123)
        self.board.ground = QColor(*(int(v) for v in c)).name()        # about the color of the cloth
        self.board.load(objects)
        self.set_mode("draw")
        self.item_view.face(facing)
        self.board.setFocus()

    def _offset(self, la, box) -> tuple[float, float]:
        """How far the middle of the drawing is from the middle of the board, in cm to the right and up."""
        unit = la.width / max(1e-6, box[2] - box[0])
        x, y = ((box[0] + box[2]) / 2 - 500) * unit * (-1 if la.mirror else 1), ((box[1] + box[3]) / 2 - 500) * unit
        c, s = np.cos(np.radians(la.angle)), np.sin(np.radians(la.angle))
        return x * c + y * s, x * s - y * c

    def _board_edited(self, still: bool) -> None:
        if self.work is None or self.busy:
            return
        got = draw.to_art(self.board.live(), 2000 if still else 700)
        la = self._drawing
        if la is not None and not any(x is la for x in self.work.layers):
            la = self._drawing = None                   # it was deleted, or an Undo has brought a copy of it
        if got is None:
            if la is not None:
                self.work.layers = [x for x in self.work.layers if x is not la]
                self._drawing = None
                self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
                self._changed()
            self._history_buttons()
            return
        art, box = got
        if la is None:
            a = self._anchor
            la = self._drawing = design.Layer(art, a["at"], a["facing"], a["unit"] * (box[2] - box[0]))
            self.work.layers.append(la)
        elif self._put != (la.at, la.width, la.angle, la.mirror):       # moved or sized on the clothing since
            dx, dy = self._offset(la, self._box)
            at, _facing = self.work.slide(la.at, la.facing, -dx, -dy)
            self._anchor = {"at": at, "facing": la.facing, "unit": la.width / max(1e-6, self._box[2] - self._box[0])}
        new = la.art.size != art.size or "drawing" not in la.source
        la.art, la.gone, la.width = art, None, self._anchor["unit"] * (box[2] - box[0])
        # it is printed from one direction however large it gets: what is drawn stays where it was drawn
        la.facing = self._anchor["facing"]
        la.at = self.work.slide(self._anchor["at"], la.facing, *self._offset(la, box))[0]
        self._box = list(box)
        self._put = la.at, la.width, la.angle, la.mirror
        if still:
            la.source = {"drawing": copy.deepcopy(self.board.objects), "box": self._box}
        if new and still or self.layer_list.count() != len(self.work.layers):
            i = next(i for i, x in enumerate(self.work.layers) if x is la)
            self._fill_lists(self.clean_list.currentRow(), i)
        self._history_buttons()
        self._changed()

    def _tool(self, key: str) -> None:
        self.draw_panel.tool(key)

    def _pen_on_item(self, phase: str, pos, got) -> bool:
        """The brush or eraser on the clothing itself. ``got``: (place, triangle) under it. True when it draws."""
        b = self.board
        if self.mode != "draw" or b.tool not in ("brush", "erase") or self.busy or self.work is None:
            return False
        if phase == "end":
            b.end()
            return True
        if got is None:
            return phase != "start"
        out = self.work.mesh.face[got[1]]
        if phase == "start":
            la = self._drawing if any(x is self._drawing for x in self.work.layers) else None
            if la is None and not b.objects and (not b.symmetry or out @ np.asarray(self._anchor["facing"]) < .5):
                at, facing = self.work.facing_at(got[0], got[1])
                self._anchor = {**self._anchor, "at": at, "facing": facing}     # the drawing starts where the pen is
            if la is not None:
                box = self._box
                self._pen = (la.at, la.facing, la.angle, la.width / max(1e-6, box[2] - box[0]), la.mirror,
                             (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            else:
                self._pen = self._anchor["at"], self._anchor["facing"], 0.0, self._anchor["unit"], False, 500.0, 500.0
            if out @ np.asarray(self._pen[1]) < .15:
                self.status.setText('This side of the item is not part of this drawing. "New design" starts another one here.')
                return True
            self.status.setText("")
        elif out @ np.asarray(self._pen[1]) < .15:
            return True                                 # over the edge
        at, facing, angle, unit, mirror, mx, my = self._pen
        right, up, _out = design.up_and_right(facing)
        d, t = np.asarray(got[0], float) - at, np.radians(angle)
        x, y = d @ (right * np.cos(t) + up * np.sin(t)), d @ (up * np.cos(t) - right * np.sin(t))
        q = QPointF(mx + x / unit * (-1 if mirror else 1), my - y / unit)
        shift = bool(QGuiApplication.keyboardModifiers() & Qt.ShiftModifier)
        b.begin(q, shift) if phase == "start" else b.go(q, shift)
        return True

    def _keep_drawing(self) -> None:
        """The drawing as a picture in the user's designs folder, with its parts beside it."""
        got = draw.to_art(self.board.objects, 2400)
        if got is None:
            self.status.setText("There is nothing on the board yet.")
            return
        name, ok = QInputDialog.getText(self, "Keep this design", "Name", text="My design")
        name = "".join(c for c in name if c not in '<>:"/\\|?*').strip(" .")
        if not ok or not name:
            return
        d, n, stem = self.designs_dir(), 2, name
        while os.path.exists(os.path.join(d, stem + ".png")) or os.path.exists(os.path.join(d, stem + PARTS)):
            stem, n = "%s %d" % (name, n), n + 1
        try:
            os.makedirs(d, exist_ok=True)
            got[0].save(os.path.join(d, stem + ".png"))
            with open(os.path.join(d, stem + PARTS), "w", encoding="utf-8") as f:
                json.dump({"drawing": self.board.objects}, f)
        except OSError as e:
            QMessageBox.warning(self, "Keep this design", "It could not be saved: %s" % e)
            return
        self.status.setText('Kept as "%s". You find it under Examples, for every item.' % stem)

    def _board_text(self, o=None) -> None:
        at = self.board.text_at
        dlg = TextDialog(o["text"] if o else {**(self.settings.get("design_text") or {}), "color": self.board.color}, self)
        if dlg.exec() == QDialog.Accepted:
            self.settings["design_text"] = {k: v for k, v in dlg.source().items() if k != "text"}
            self.board.text_at = at
            self.board.set_text(dlg.source(), o)
        self.board.text_at = None

    def _board_picture(self) -> None:
        path = self._ask_picture()
        if path:
            self._board_file(path)

    def _board_file(self, path: str) -> None:
        try:
            art = design_art.open_art(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Picture", "This picture can't be opened: %s" % e)
            return
        self.board.add_picture({"png": draw.packed(art)})

    def _board_example(self) -> None:
        dlg = GalleryDialog(self.designs_dir(), self)
        if dlg.exec() == QDialog.Accepted and dlg.chosen:
            kind, what = dlg.chosen
            parts = kind == "file" and os.path.splitext(what)[0] + PARTS
            if parts and os.path.isfile(parts):
                try:
                    with open(parts, encoding="utf-8") as f:
                        self.draw_panel.add_objects(json.load(f)["drawing"])
                    return
                except (OSError, ValueError, KeyError, TypeError) as e:
                    applog.log("designer: %s: %r" % (parts, e))         # the picture of it is still there
            self._board_file(what) if kind == "file" else self.board.add_picture({"example": what})

    def designs_dir(self) -> str:
        return os.path.join(self.settings.get("created_dir") or config.DEFAULTS["created_dir"], "Designs")

    def _ask_picture(self) -> str:
        path, _f = QFileDialog.getOpenFileName(self, "Picture for the design", self.settings.get("designs_from") or self.designs_dir(),
                                               "Pictures (%s)" % " ".join("*" + e for e in design_art.PICTURES))
        if path:
            self.settings["designs_from"] = os.path.dirname(path)
        return path

    def pick_picture(self):
        path = self._ask_picture()
        if path:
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
            self._look_at(place[1])
            self._changed()
        else:
            self.status.setText("This item has no such place.")

    def _on_top(self):
        la = self._layer()
        if la is not None:
            self._step()
            self.work.layers = [x for x in self.work.layers if x is not la] + [la]
            self._fill_lists(self.clean_list.currentRow(), len(self.work.layers) - 1)
            self._changed()

    def _drop_layer(self):
        la = self._layer()
        if la is not None and not self.busy:
            self._step()
            i = next(i for i, x in enumerate(self.work.layers) if x is la)      # a copy can be just like it
            self.work.layers.pop(i)
            self._fill_lists(self.clean_list.currentRow(), self.layer_list.currentRow())
            self._changed()

    # -------------------------------------------------------------- saving
    def _say_where(self):
        try:
            _root, path, _f = design.places(self.work.item_path, self.name.text())
            self.where.setText("New files only, in %s. The maker's files are not changed." % os.path.dirname(path))
        except design.CantDo as e:
            self.where.setText(str(e))

    def save(self, send: str = ""):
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


def _redo(e) -> bool:
    return e.modifiers() == Qt.ControlModifier and e.key() == Qt.Key_Y


def _side_of(facing) -> str:
    x, _y, z = facing
    return ("left" if x > 0 else "right") if abs(x) > abs(z) * 1.2 else "front" if z > 0 else "back"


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
    dlg.poses.standing = standing_in(win)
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
            dlg.found = found.get("row"), new
            if send:
                win.send_rows([new], send, dlg.model.path)
        win.rescan(only=lib["id"], then=then, quick=_folders(lib["path"], os.path.dirname(path)))
    dlg.saved.connect(saved)
    dlg.fitted.connect(lambda path: put_in_list(win, path, lambda r: r is not None and found.update(row=r)))
    win.studio.put(dlg)
    return dlg


def _folders(top: str, d: str) -> set:
    """The new folder and those above it up to the item's: they are new as well."""
    out = set()
    for _ in range(3):
        out.add(d)
        d = os.path.dirname(d)
    return {x for x in out if os.path.normcase(x).startswith(os.path.normcase(top.rstrip("\\/")))}
