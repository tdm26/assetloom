"""The Tailor tab: changes the shape of a piece of clothing on the figure it was made for (tailor.py does the work)."""
from __future__ import annotations

import copy
import os
import re

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QToolButton,
                               QVBoxLayout, QWidget)

from .. import applog, bases, config, design, refit, tailor, tailor_fix, tailor_parts, tailor_save, wearer
from . import stage, viewer
from .designer import ItemView, _folders, _redo
from .dialogs import ColorButton
from .model import TO_BLENDER, Fitting, ModelButton, keep, name_of, put_in_list
from .poses import PoseBox, standing_in
from .studio import StudioPage
from .tools import _Task

TIP = ("Pull an orange ring to make that part longer or shorter. Drag beside the clothing to turn the view, with the right button to move "
       "it. Wheel: zoom.")
GREY = "color:#8a8f98"
TOOLS = (("pull", "Pull", "Take the cloth anywhere and pull it"), ("smooth", "Smooth", "Evens out dents, bumps and folds"),
         ("looser", "Looser", "Away from the body"), ("tighter", "Tighter", "Closer to the body"),
         ("back", "Put back", "Takes back what was done by hand there"))
HOW = {"": "", "pull": "Drag the cloth. Beside it, dragging turns the view.", "smooth": "Rub over the cloth. Beside it, dragging turns the view."}


# ------------------------------------------------------------------ the item on the figure
class _Rings(QWidget):
    """The edges that can be pulled, drawn over the 3D view."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def paintEvent(self, _e):
        v = self.view
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if v.spot is not None:
            for w, color in ((3.6, QColor(0, 0, 0, 120)), (1.8, QColor("#ffffff"))):
                p.setPen(QPen(color, w))
                for q in v.circle():
                    p.drawPolyline([QPointF(*x) for x in q])
        for key, q, front in v.rings_on_screen():
            strong = key in (v.hover, v.holds)
            for i in range(len(q)):
                a, b = QPointF(*q[i]), QPointF(*q[(i + 1) % len(q)])
                near = front[i]
                p.setPen(QPen(QColor(255, 177, 74, (255 if near else 60) if strong else (215 if near else 35)), 3.4 if strong else 2.2))
                p.drawLine(a, b)
            if strong:
                p.setPen(QColor("#ffffff"))
                p.drawText(QPointF(float(q[:, 0].max()) + 8, float(q[:, 1].mean()) + 4), v.words.get(key, ""))
        p.end()


class FitView(ItemView):
    pulled = Signal(str, float)     # an edge, where it goes
    let_go = Signal()
    dropped = Signal(int, object)           # the chosen pocket: on which triangle, where in it
    done_by_hand = Signal(object)           # {"tool", "point", "by" or "path" of (triangle, where in it)}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frame.deleteLater()
        self.rings: dict = {}               # {edge: (its End, where it is, how wide it is around)}
        self.words: dict = {}
        self.hover = ""
        self.moves_pocket = lambda: None    # the pocket that can be dragged
        self.old: list = []
        self.place = lambda p: p            # where places beside the garment are shown
        self._ring_places: dict = {}
        self.tool, self.size, self.much, self.both = "", 6.0, .5, True
        self.spot = None                    # (place, which way out) under the mouse, while a tool is used
        self.cloth = None                   # the garment as it is shown, for the tools
        self.setMouseTracking(True)
        self.frame = _Rings(self)
        self.frame.setGeometry(self.rect())

    def show_built(self, mesh, sheets, pictures, colors, first=False, fine=None) -> None:
        """``sheets``: [the triangles of each]; ``pictures``: a picture or None for each, ``colors``: used without one,
        ``fine``: (weave, cut-outs) of each, as files."""
        parts = []
        keep = [p.tex for p in self.parts]
        same = pictures is None and len(keep) == len(sheets)
        at = self.yaw, self.pitch, self.dist, self.target, self.radius
        for i, t in enumerate(sheets):
            v = mesh.tri[t].reshape(-1)
            nor, pos, uv, n = mesh.normal[v], mesh.pos[v], mesh.uv[t].reshape(-1, 2), len(v)
            idx = np.arange(n)
            inner = idx.reshape(-1, 3)[:, ::-1].reshape(-1) + n
            part = viewer.Part(np.concatenate([pos, pos - nor * .02]), np.concatenate([nor, -nor]), np.concatenate([uv, uv]),
                               np.concatenate([idx, inner]), None, colors[i])
            part.points = v
            part.relief, part.cut = fine[i] if fine else ("", "")
            if same:
                part.tex = keep[i]
            parts.append(part)
        self.need(f for p in parts for f in (p.relief, p.cut))
        self.old += [p for p in self.parts if p.vao is not None]
        self.mesh = mesh
        if pictures is not None:
            self.waiting = list(pictures)
        self.set_content(parts, frame=first)
        if first:
            self.yaw, self.pitch = .35, .06
            self.look_whole()
        else:
            self.yaw, self.pitch, self.dist, self.target, self.radius = at

    def follow(self, pos) -> None:
        """The cloth while it is being pulled: only its points move."""
        nor = stage._normals(pos, self.mesh.tri)
        for p in self.parts:
            v = p.points
            p.pos = np.ascontiguousarray(np.concatenate([pos[v], pos[v] - nor[v] * .02]), np.float32)
            p.nor = np.ascontiguousarray(np.concatenate([nor[v], -nor[v]]), np.float32)
            p.fresh = True
        self.update()

    def look_whole(self) -> None:
        lo, hi = self.mesh.box()
        self.target = ((lo + hi) / 2).astype(np.float32)
        self.dist = float(max(self.radius * .6, np.linalg.norm(hi - lo) / 2 * 2.9))
        self.update()

    def paintGL(self):
        if self.ready and self.old:                             # what was shown before leaves the graphics card
            used = {p.tex for p in self.parts}
            for p in self.old:
                viewer.GL.glDeleteVertexArrays(1, [p.vao])
                viewer.GL.glDeleteBuffers(len(p.vbos), p.vbos)
                if p.tex is not None and p.tex not in used:
                    viewer.GL.glDeleteTextures([p.tex])
            self.old = []
        if self.ready and self.waiting is not None and not self.dirty_upload:
            for part, im in zip(self.parts, self.waiting):
                if part.tex is not None:
                    viewer.GL.glDeleteTextures([part.tex])
                part.tex = viewer._image_to_tex(im) if im is not None else None
            self.waiting = None
        again = self.waiting is not None
        self.draw()
        if again and self.ready:
            self.update()

    # ------------------------------------------------------------ the rings
    def ring(self, key: str) -> np.ndarray:
        e, at, size = self.rings[key]
        known = self._ring_places.get(key)
        if known is None or known[0] != at or known[1] is not size or known[2] is not self.place:
            a = np.linspace(-np.pi, np.pi, len(size), endpoint=False)
            known = self._ring_places[key] = at, size, self.place, self.place(e.line.place(at - tailor._around(e.fix, a), a, size))
        return known[3]

    def rings_on_screen(self) -> list:
        """[(edge, its places in the window, which of them are in front)]"""
        out = []
        eye = self._matrices()[2]
        for key in self.rings:
            q = self.ring(key)
            mid = q.mean(0)
            out.append((key, self.on_screen(q), (q - mid) @ (eye - mid) > 0))
        return out

    def _ring_at(self, pos) -> str:
        best, far = "", 10.0
        for key, q, _f in self.rings_on_screen():
            a, b = q, np.roll(q, -1, 0)
            d = b - a
            t = np.clip(((pos - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0, 1)
            m = float(np.linalg.norm(a + d * t[:, None] - pos, axis=1).min())
            if m < far:
                best, far = key, m
        return best

    # ------------------------------------------------------------ by hand
    def set_tool(self, tool: str) -> None:
        self.tool, self.spot, self.hover = tool, None, ""
        self.setCursor(Qt.ArrowCursor)
        self.frame.update()

    def circle(self) -> list:
        """What the tool reaches, on the cloth, as lines in the window."""
        out = []
        for side in (1, -1) if self.both else (1,):
            at, n = (v * [side, 1, 1] for v in self.spot)
            u = np.cross(n, [0, 1.0, 0] if abs(n[1]) < .9 else [1.0, 0, 0])
            u /= np.linalg.norm(u)
            a = np.linspace(0, 2 * np.pi, 41)[:, None]
            for r in (self.size, self.size * .04):
                out.append(self.on_screen(at + r * (np.cos(a) * u + np.sin(a) * np.cross(n, u))))
        return out

    def _see(self, got) -> None:
        self.spot = None if got is None else (got[0], self.mesh.face[got[1]])
        self.frame.update()

    def _take(self, got, pos) -> None:
        """Starts to pull or to rub."""
        i = int(self.mesh.tri[got[1]][int(np.argmax(got[2]))])
        c = copy.copy(self.cloth)
        self.holds = "hand"
        self.hand = {"point": i, "from": pos, "at": got[0], "path": [(int(got[1]), got[2])], "places": [got[0]], "cloth": c,
                     "rigid": tailor_fix._rigid(c), "by": np.zeros(3)}
        if self.tool != "pull":
            self._rub()

    def _drag(self, pos) -> None:
        h = self.hand
        if self.tool == "pull":
            _proj, view, eye = self._matrices()
            far = float(np.linalg.norm(eye - h["at"]))
            cm = 2 * far * np.tan(np.radians(20)) / max(1, self.height())
            d = (pos - h["from"]) * cm
            h["by"] = view[0, :3].astype(float) * d[0] - view[1, :3].astype(float) * d[1]
            c = copy.copy(h["cloth"])
            c.new = c.new.copy()
            tailor_fix.pull(c, [{"tool": "pull", "at": [float(v) for v in c.pos[h["point"]]], "on": None, "size": self.size,
                                 "both": self.both, "by": [float(v) for v in h["by"]]}], h["cloth"].pos, h["rigid"])
            self.follow(c.pos)
            self.spot = h["at"] + h["by"], self.spot[1] if self.spot else np.array([0, 0, 1.0])
            self.frame.update()
            return
        got = self.under(QPointF(*pos))
        self._see(got)
        if got and len(h["path"]) < 90 and np.linalg.norm(got[0] - h["places"][-1]) > max(.4, self.size * .3):
            h["path"].append((int(got[1]), got[2]))
            h["places"].append(got[0])
            self._rub()

    def _rub(self) -> None:
        h = self.hand
        c = copy.copy(h["cloth"])
        c.new = c.new.copy()
        for side in (False, True) if self.both else (False,):
            path = np.asarray([tailor_fix.mirror(p) if side else p for p in h["places"]])
            tailor_fix.dab(c, self.tool, path, self.size, self.much, getattr(h["cloth"], "before", h["cloth"].pos), h["rigid"])
        self.follow(c.pos)

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        viewer.GLView.mousePressEvent(self, e)
        self.setFocus()
        self.holds = ""
        if e.button() != Qt.LeftButton:
            return
        pos = np.array([e.position().x(), e.position().y()])
        if self.tool:
            got = self.under(e.position()) if self.cloth is not None else None
            if got:
                self._see(got)
                self._take(got, pos)
            return
        key = self._ring_at(pos)
        if key:
            end, at, _s = self.rings[key]
            a = end.line.place(np.array([at, at + 1.0]), np.zeros(2), np.zeros(2))
            q = self.on_screen(a)
            way = q[1] - q[0]
            if np.linalg.norm(way) < .6:                    # looked at from the end: up and down pulls it
                way = np.array([0, 3.0])
            self.holds, self.grip = key, (pos, at, way / (way @ way))
            return
        p = self.moves_pocket()
        if p is not None:
            got = self.under(e.position())
            if got and np.linalg.norm(got[0] - self.place(np.array([p["at"]], float))[0]) < max(p["width"], p["height"]) * .7:
                self.holds = "pocket"

    def mouseMoveEvent(self, e):
        pos = np.array([e.position().x(), e.position().y()])
        if self.holds == "pocket":
            got = self.under(e.position())
            if got:
                self.dropped.emit(int(got[1]), got[2])
        elif self.holds == "hand":
            self._drag(pos)
        elif self.holds:
            start, at, way = self.grip
            self.pulled.emit(self.holds, float(at + (pos - start) @ way))
        elif e.buttons():
            viewer.GLView.mouseMoveEvent(self, e)
        elif self.tool:
            self._see(self.under(e.position()) if self.cloth is not None else None)
        else:
            key = self._ring_at(pos)
            if key != self.hover:
                self.hover = key
                self.setCursor(Qt.SizeVerCursor if key else Qt.ArrowCursor)
                self.frame.update()

    def leaveEvent(self, e):
        self.spot = None
        self.frame.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, _e):
        if self.holds == "hand":
            self.holds, h = "", self.hand
            if self.tool != "pull" or np.linalg.norm(h["by"]) > .02:
                self.done_by_hand.emit({"tool": self.tool, "point": h["point"], "path": h["path"], "by": h["by"]})
        elif self.holds:
            self.holds = ""
            self.let_go.emit()

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)

    def wheelEvent(self, e):
        viewer.GLView.wheelEvent(self, e)

    def keyPressEvent(self, e):
        e.ignore()


# ------------------------------------------------------------------ one line of the panel
class _Row(QWidget):
    moved = Signal(int)
    settled = Signal()

    def __init__(self, label, lo, hi, tip="", usual=None, words=lambda v: str(v)):
        super().__init__()
        self.words, self.usual = words, usual
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        n = QLabel(label)
        n.setFixedWidth(74)
        self.bar = QSlider(Qt.Horizontal, minimum=lo, maximum=hi)
        self.bar.setMinimumWidth(80)
        self.bar.setToolTip(tip)
        self.bar.installEventFilter(self)
        self.say = QLabel("")
        self.say.setFixedWidth(62)
        self.say.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.back = QToolButton(text="\u21ba", autoRaise=True)
        self.back.setToolTip("Back to how it was")
        self.back.setVisible(usual is not None)
        h.addWidget(n)
        h.addWidget(self.bar, 1)
        h.addWidget(self.say)
        h.addWidget(self.back)
        self.back.clicked.connect(lambda: (self.bar.setValue(self.usual), self.settled.emit()))
        self.bar.valueChanged.connect(self._moved)
        self.bar.sliderReleased.connect(self.settled)
        self.wait = QTimer(self, singleShot=True, interval=350, timeout=lambda: self.bar.isSliderDown() or self.settled.emit())
        self._say()

    def eventFilter(self, w, e):
        if e.type() == QEvent.Wheel:                        # the wheel scrolls the panel, it does not change the shirt
            e.ignore()
            return True
        return super().eventFilter(w, e)

    def _moved(self, v):
        self._say()
        self.moved.emit(v)
        self.wait.start()

    def _say(self):
        v = self.bar.value()
        self.say.setText(self.words(v))
        self.back.setEnabled(self.usual is not None and v != self.usual)

    def put(self, v) -> None:
        """Without telling anybody."""
        self.bar.blockSignals(True)
        self.bar.setValue(int(round(v)))
        self.bar.blockSignals(False)
        self._say()


def _cm(v, zero="as it is"):
    return zero if abs(v) < .05 else "%+.1f cm" % v


GROUPS = (("sleeve", "Sleeves"), ("leg", "Legs"), ("top", "Top edge"), ("hem", "Hem"), ("waist", "Waistband"))


# ------------------------------------------------------------------ the window
class TailorDialog(QDialog):
    saved = Signal(str, str)        # the new item, and where to send it: "", "daz" or "blender"
    fitted = Signal(str)            # the item was converted for another figure: the new file

    def __init__(self, title: str, open_it, settings: dict, parent=None):
        super().__init__(parent)
        self.title, self.settings, self.open_it = title, settings, open_it
        self.setWindowTitle("Shape and fit - %s" % title)
        self.closed, self.busy, self._kept = False, True, True
        self._tasks: list = []
        self.g = self.look = self.built = self.shown = None
        self.shape = tailor.Shape()
        self.fitting, self._new_for = None, ""
        self.past, self.next_, self.last = [], [], None
        self._want = self._running = False
        self.rows: dict = {}
        self._build()
        self._lock("Reading the item and its figure\u2026")
        self._run(lambda _t: open_it(), self._opened)

    # -------------------------------------------------------------- the panel
    def _build(self) -> None:
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 4)
        top = QHBoxLayout()
        self.piece = QComboBox()
        self.piece.setToolTip("This item has several pieces: which one to change")
        self.piece.hide()
        self.poses = PoseBox(self.settings)
        self.body = QCheckBox("Figure", checked=True)
        self.body.setToolTip("Shows who wears it")
        self.model = ModelButton(self.settings)
        self._pieces: dict = {}                 # the model's parts, for the poses seen last
        self.before = QPushButton("Before", autoDefault=False, checkable=True)
        self.before.setToolTip("The item as its maker made it")
        self.undo_btn, self.redo_btn = QPushButton("Undo", autoDefault=False), QPushButton("Redo", autoDefault=False)
        self.reset = QPushButton("Start over", autoDefault=False)
        self.reset.setToolTip("Takes back all changes")
        top.addWidget(self.piece)
        top.addWidget(QLabel("Try a pose"))
        top.addWidget(self.poses)
        top.addWidget(self.body)
        top.addWidget(self.model)
        under_at = top.count()
        for name, yaw in (("Front", 0.0), ("Back", np.pi), ("Side", np.pi / 2)):
            b = QToolButton(text=name)
            b.clicked.connect(lambda _c=False, y=yaw: self._look_from(y))
            top.addWidget(b)
        top.addStretch(1)
        for w in (self.before, self.undo_btn, self.redo_btn, self.reset):
            top.addWidget(w)
        out.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        v = QVBoxLayout(left)
        v.setContentsMargins(0, 0, 0, 0)
        self.view = FitView()
        self.under = stage.underwear_box(self.settings, self.view)
        top.insertWidget(under_at, self.under)
        self.view.setMinimumWidth(300)
        self.view.grid = False
        v.addWidget(self.view, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(34)
        self.status.setAlignment(Qt.AlignTop)
        self.status.setStyleSheet(GREY)
        v.addWidget(self.status)
        split.addWidget(left)
        side = QWidget()
        self.side = QVBoxLayout(side)
        self.side.setContentsMargins(6, 0, 10, 0)
        self.length_box, self.fit_box = QGroupBox("Length"), QGroupBox("Fit")
        self.lengths, self.fits = QVBoxLayout(self.length_box), QVBoxLayout(self.fit_box)
        self.side.addWidget(self.length_box)
        self.side.addWidget(self.fit_box)
        self.side.addWidget(self._guard_box())
        self.side.addWidget(self._hand_box())
        self.side.addWidget(self._parts_box())
        self.side.addStretch(1)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(side)
        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(0, 0, 4, 0)
        r.addWidget(self.scroll, 1)
        r.addWidget(self._save_box())
        right.setMinimumWidth(340)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([700, 370])
        split.setChildrenCollapsible(False)
        out.addWidget(split, 1)
        self.view.pulled.connect(self._pulled)
        self.view.let_go.connect(self._settle)
        self.view.dropped.connect(self._dropped)
        self.view.moves_pocket = lambda: (p if (p := self._part()) and p["kind"] == "pocket" else None) if self._plain() else None
        self.view.done_by_hand.connect(self._by_hand)
        self.poses.changed.connect(self._rebuild)
        self.poses.says.connect(lambda t: self.busy or self.status.setText(t or self._notes()))
        self.body.toggled.connect(lambda _c: self._figure())
        self.before.toggled.connect(lambda _c: self._rebuild())
        self.model.changed.connect(lambda _w: self._rebuild())
        self.model.another.connect(self._for_another)
        self.model.says.connect(lambda t: self.busy or self.status.setText(t or self._notes()))
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn.clicked.connect(self.redo)
        self.reset.clicked.connect(lambda: self._take(tailor.Shape(piece=self.shape.piece)))
        self.piece.activated.connect(self._other_piece)

    def _parts_box(self) -> QWidget:
        box = QGroupBox("Add")
        v = QVBoxLayout(box)
        row = QGridLayout()
        for i, (name, kind, tip) in enumerate((
                ("Zipper", "zipper", "A zipper down the front, closed or open"), ("Buttons", "buttons", "A row of buttons down the front"),
                ("Open front", "opening", "Cuts the front open, without anything on it"), ("Pocket", "pocket", "A pocket of the same cloth"),
                ("Cords", "cord", "Two cords from the collar or the waistband"))):
            b = QPushButton(name, autoDefault=False)
            b.setToolTip(tip)
            if kind == "pocket":
                m = QMenu(b)
                for n, shape in tailor_parts.POCKETS:
                    m.addAction(n, lambda s=shape: self.add_part("pocket", s))
                b.setMenu(m)
            else:
                b.clicked.connect(lambda _c=False, k=kind: self.add_part(k))
            row.addWidget(b, i // 3, i % 3)
        v.addLayout(row)
        self.part_list = QListWidget()
        self.part_list.setFixedHeight(74)
        self.part_list.currentRowChanged.connect(lambda _i: self._part_panel())
        v.addWidget(self.part_list)
        self.part_side = QWidget()
        self.part_lay = QVBoxLayout(self.part_side)
        self.part_lay.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.part_side)
        return box

    def _guard_box(self) -> QWidget:
        box = QGroupBox("Auto fix")
        v = QVBoxLayout(box)
        self.guard = QCheckBox("Keep the body inside", checked=True)
        self.guard.setToolTip("The cloth is moved wherever skin would come through, on every model and in every pose.\n"
                              "DAZ Studio goes on with that by itself for what you save here")
        self.room = _Row("Gap", 5, 100, "How far the cloth stays away from the skin", 15, lambda x: "%.1f mm" % (x / 10))
        self.fixed = QLabel("")
        self.fixed.setWordWrap(True)
        self.fixed.setStyleSheet(GREY)
        for w in (self.guard, self.room, self.fixed):
            v.addWidget(w)
        self.guard.toggled.connect(lambda on: (setattr(self.shape, "guard", on), self._changed(), self._settle()))
        self.room.moved.connect(lambda x: (setattr(self.shape, "room", x / 100), self._changed()))
        self.room.settled.connect(self._settle)
        return box

    def _hand_box(self) -> QWidget:
        box = QGroupBox("By hand")
        v = QVBoxLayout(box)
        row = QGridLayout()
        self.tools = {}
        for i, (key, name, tip) in enumerate(TOOLS):
            b = QPushButton(name, autoDefault=False, checkable=True)
            b.setToolTip(tip)
            b.clicked.connect(lambda on, k=key: self.use_tool(k if on else ""))
            row.addWidget(b, i // 3, i % 3)
            self.tools[key] = b
        v.addLayout(row)
        self.tool_side = QWidget()
        t = QVBoxLayout(self.tool_side)
        t.setContentsMargins(0, 0, 0, 0)
        self.tool_says = QLabel("")
        self.tool_says.setWordWrap(True)
        self.tool_says.setStyleSheet(GREY)
        self.tool_size = _Row("Size", 10, 300, "How much cloth goes along. Keys: [ and ]", 60, lambda x: "%.1f cm" % (x / 10))
        self.tool_much = _Row("Strength", 5, 100, "", 50, lambda x: "%d%%" % x)
        self.tool_both = QCheckBox("Both sides at once", checked=True)
        self.tool_both.setToolTip("Does the same on the other side of the body")
        for w in (self.tool_says, self.tool_size, self.tool_much, self.tool_both):
            t.addWidget(w)
        self.tool_side.hide()
        v.addWidget(self.tool_side)
        self.no_hand = QPushButton("Take back all done by hand", autoDefault=False)
        self.no_hand.clicked.connect(self._no_hand)
        self.no_hand.hide()
        v.addWidget(self.no_hand)
        self.tool_size.moved.connect(lambda x: (setattr(self.view, "size", x / 10), self.view.frame.update()))
        self.tool_much.moved.connect(lambda x: setattr(self.view, "much", x / 100))
        self.tool_both.toggled.connect(lambda on: setattr(self.view, "both", on))
        return box

    def _save_box(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 2, 6, 2)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the new item")
        row.addWidget(QLabel("Name"))
        row.addWidget(self.name, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        self.save_btn = QPushButton("Save", autoDefault=False)
        self.send_btn = QPushButton("Save and send to DAZ Studio", autoDefault=False)
        self.blend_btn = QPushButton("Save and send to Blender", autoDefault=False)
        self.blend_btn.setToolTip(TO_BLENDER)
        self.save_btn.clicked.connect(lambda: self.save())
        self.send_btn.clicked.connect(lambda: self.save("daz"))
        self.blend_btn.clicked.connect(lambda: self.save("blender"))
        row.addWidget(self.save_btn)
        row.addWidget(self.send_btn, 1)
        v.addLayout(row)
        v.addWidget(self.blend_btn)
        self.where = QLabel("It is saved as a new item. The maker's files are not changed.")
        self.where.setWordWrap(True)
        self.where.setStyleSheet(GREY)
        v.addWidget(self.where)
        return w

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
        for w in (self.scroll, self.view, self.save_btn, self.send_btn, self.blend_btn, self.reset, self.undo_btn, self.redo_btn, self.piece, self.model):
            w.setEnabled(False)
        self.status.setText(text)

    def _free(self, text: str = "") -> None:
        self.busy = False
        for w in (self.scroll, self.view, self.piece, self.model):
            w.setEnabled(True)
        self._buttons()
        self.status.setText(text or self._notes())

    def _notes(self) -> str:
        if self.g is None:
            return ""
        out = [self._new_for] if self._new_for else []
        out += list(dict.fromkeys(self.built.notes)) if self.built else []
        if self.g.figure is None:
            out.append("The figure this item was made for (%s) was not found, so nothing shows the body, and Fit is rougher."
                       % (self.g.made_for or "unknown"))
        return " ".join(out) or TIP

    def _failed(self, res, what: str) -> bool:
        if not isinstance(res, Exception):
            return False
        if not isinstance(res, design.CantDo):
            applog.log("tailor: %s: %r" % (what, res))
        text = str(res) if isinstance(res, design.CantDo) else "%s did not work: %s" % (what, res)
        self._free(text)
        QMessageBox.warning(self, "Shape and fit", text)
        return True

    # -------------------------------------------------------------- the item
    def _opened(self, res) -> None:
        if self._failed(res, "Opening"):
            self.scroll.setEnabled(False)
            return
        self.g, self.look, shape, name = res
        self.shape = shape or tailor.Shape(piece=self.g.number)
        self.last = self.shape.copy()
        self.past, self.next_, self._kept = [], [], True
        self.piece.clear()
        self.piece.addItems([p.label for p in self.g.pieces])
        self.piece.setCurrentIndex(self.g.number)
        self.piece.setVisible(len(self.g.pieces) > 1)
        self.name.setText(name or tailor_save.free_name(self.g.item_path, "%s - my fit" % self.title))
        self.shown = None
        self._rows()
        self._fill()
        self._free()
        self.use_tool("")
        fig = self.g.figure
        self.body.setEnabled(fig is not None)
        self.model.setVisible(fig is not None)
        self.under.setVisible(fig is not None)
        self.poses.show_for(fig.name if fig is not None else "", self.g.roots)
        self.model.show_for(fig.name if fig is not None else "", self.g.roots)
        self._rebuild()

    def _for_another(self, model: str, figure: str) -> None:
        """A model of another figure was chosen: the Upgrade tool makes the clothing for it, and the work goes on there."""
        if self.busy or self.g is None:
            return
        self._settle()
        g, shape, kept = self.g, self.shape.copy(), self._kept
        head = "%s is a %s character and this was made for %s, so it is converted. The original stays as it is." % (
            name_of(model), figure, g.made_for or "another figure")
        self._lock(head)
        f = self.fitting = Fitting(g.item_path, figure, g.roots, self)
        f.says.connect(lambda t: self.status.setText("%s %s\u2026" % (head, t)))

        def read(path):
            new, look = load(path, g.roots, g.number)
            more = refit.shape(g, new, shape) if shape.changed() else None
            if more is not None:
                try:
                    tailor.build(new, more)
                except (design.CantDo, ValueError, IndexError, KeyError) as e:
                    applog.log("tailor: the changes did not come along: %r" % e)
                    more = None
            return new, look, more, ""

        def opened(res, path):
            self.fitting = None
            if self._failed(res, "Converting it for %s" % figure):
                return
            keep(self.settings, figure, model)
            lost = shape.changed() and res[2] is None
            self._new_for = 'This is now "%s", a new item in your library.%s' % (
                name_of(path), " Your changes could not come along: please make them again." if lost else "")
            self._opened(res)
            if res[2] is not None:
                self._kept = kept
                self._buttons()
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

    def _other_piece(self, i: int) -> None:
        if self.busy or i == self.g.number:
            return
        if self.unsaved() and QMessageBox.question(
                self, "Shape and fit", "The changes on this piece are not saved. Go to the other piece without them?") != QMessageBox.Yes:
            self.piece.setCurrentIndex(self.g.number)
            return
        self._lock("Reading\u2026")
        g = self.g

        def read(_t):
            return (*load(g.item_path, g.roots, i), None, "")
        self._run(read, self._opened)

    def _rows(self) -> None:
        for lay in (self.lengths, self.fits):
            while lay.count():
                w = lay.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
        self.rows = {}
        g = self.g
        self.pairs = {k: [e for e in g.ends if e.key.split()[0] == k] for k, _n in GROUPS}
        two = any(len(v) == 2 for v in self.pairs.values())
        self.same = QCheckBox("Left and right the same", checked=True)
        self.edge = QCheckBox("Keep the cuff or sewn edge", checked=True)
        self.edge.setToolTip("The finished edge moves to the new place. Without it the cloth is just cut off")
        for k, label in GROUPS:
            for e in self.pairs[k]:
                w = QWidget()
                v = QVBoxLayout(w)
                v.setContentsMargins(0, 0, 0, 4)
                v.setSpacing(1)
                h = QHBoxLayout()
                name = QLabel("<b>%s</b>" % label)
                pick = QComboBox()
                pick.addItem("As it is", e.length)
                for n, at in e.marks:
                    pick.addItem(n, at)
                pick.addItem("Own length", None)
                pick.activated.connect(lambda i, e=e, c=pick: self._picked(e, c.itemData(i)))
                h.addWidget(name, 1)
                h.addWidget(pick)
                v.addLayout(h)
                way = -1 if e.key == "waist" or e.key.startswith("top") else 1
                bar = _Row("Length", int(e.least * 10), int(e.most * 10), "", int(round(e.length * 10)),
                           lambda x, e=e: _cm(x / 10 - e.length if abs(x / 10 - e.length) > .06 else 0))
                bar.moved.connect(lambda x, e=e: self._set_length(e, x / 10))
                bar.settled.connect(self._settle)
                v.addWidget(bar)
                wide = _Row("Opening", -60, 140, "How wide it is at the end", 0, lambda x: _cm(x / 10))
                wide.moved.connect(lambda x, e=e: self._set_width(e, x / 10))
                wide.settled.connect(self._settle)
                v.addWidget(wide)
                self.lengths.addWidget(w)
                self.rows[e.key] = w, name, label, pick, bar, wide, way
        self.lengths.addWidget(self.same)
        self.lengths.addWidget(self.edge)
        self.same.setVisible(two)
        self.edge.setVisible(bool(g.ends))
        self.length_box.setVisible(bool(g.ends))
        self.same.toggled.connect(self._same_changed)
        self.edge.toggled.connect(lambda on: (setattr(self.shape, "keep_edge", on), self._changed(), self._settle()))
        self.fit_rows = {}
        regions = g.regions()

        def words(x):
            return "as it is" if not x else "%d%% tighter" % -x if x < 0 else "%+.1f cm" % (x / 100 * tailor.LOOSE)
        if len(regions) > 1:
            self.all = _Row("All of it", -100, 100, "Left: closer to the body. Right: looser", 0, words)
            self.all.moved.connect(self._all_moved)
            self.all.settled.connect(self._settle)
            self.fits.addWidget(self.all)
        else:
            self.all = None
        for key, label in regions:
            r = _Row(label, -100, 100, "Left: closer to the body. Right: looser", 0, words)
            r.moved.connect(lambda x, k=key: self._set_fit(k, x / 100))
            r.settled.connect(self._settle)
            self.fits.addWidget(r)
            self.fit_rows[key] = r
        self.fit_box.setVisible(bool(regions))

    def _fill(self) -> None:
        """The panel shows what the shape says."""
        s = self.shape
        for k, ends in self.pairs.items():
            if len(ends) == 2:
                a, b = (e.key for e in ends)
                if abs(s.length.get(a, ends[0].length) - s.length.get(b, ends[1].length) - ends[0].length + ends[1].length) > .3 \
                        or abs(s.width.get(a, 0) - s.width.get(b, 0)) > .05:
                    self.same.blockSignals(True)
                    self.same.setChecked(False)
                    self.same.blockSignals(False)
        for key, (w, name, label, pick, bar, wide, _way) in self.rows.items():
            e = self.g.end(key)
            both = self.same.isChecked() and key.endswith((" l", " r"))
            w.setVisible(not (both and key.endswith(" r")))
            name.setText("<b>%s</b>" % (label if both or " " not in key else e.label))
            at = s.length.get(key, e.length)
            bar.put(at * 10)
            wide.put(s.width.get(key, 0) * 10)
            i = next((i for i in range(pick.count() - 1) if abs(pick.itemData(i) - at) < .25), pick.count() - 1)
            pick.setCurrentIndex(i)
        self.edge.blockSignals(True)
        self.edge.setChecked(s.keep_edge)
        self.edge.blockSignals(False)
        for key, r in self.fit_rows.items():
            r.put(s.fit.get(key, 0) * 100)
        self.guard.blockSignals(True)
        self.guard.setChecked(s.guard)
        self.guard.blockSignals(False)
        self.room.put(s.room * 100)
        self.room.setVisible(s.guard)
        self.no_hand.setVisible(bool(s.pulls))
        if self.all is not None:
            v = [s.fit.get(k, 0) for k in self.fit_rows]
            self.all.put(np.mean(v) * 100 if max(v) - min(v) < .01 else 0)
        now = self.part_list.currentRow()
        self.part_list.blockSignals(True)
        self.part_list.clear()
        for p in s.parts:
            n = tailor_parts.NAMES[p["kind"]]
            if p["kind"] == "pocket":
                n = "%s pocket" % next(a for a, b in tailor_parts.POCKETS if b == p["shape"])
            self.part_list.addItem(n)
        self.part_list.setVisible(bool(s.parts))
        self.part_list.setCurrentRow(min(max(now, 0), len(s.parts) - 1))
        self.part_list.blockSignals(False)
        self._part_panel()

    # -------------------------------------------------------------- changes
    def _pair(self, e) -> list:
        k = e.key.split()[0]
        return self.pairs[k] if self.same.isChecked() and " " in e.key else [e]

    def _set_length(self, e, to: float) -> None:
        by = float(np.clip(to, e.least, e.most)) - e.length
        for x in self._pair(e):
            at = float(np.clip(x.length + by, x.least, x.most))
            if abs(at - x.length) < .06:
                self.shape.length.pop(x.key, None)
            else:
                self.shape.length[x.key] = at
        self._sync()
        self._changed()

    def _picked(self, e, at) -> None:
        if at is not None:
            self._set_length(e, at)
            self._settle()
        else:
            self._fill()

    def _pulled(self, key: str, at: float) -> None:
        self._set_length(self.g.end(key), at)

    def _set_width(self, e, v: float) -> None:
        for x in self._pair(e):
            if abs(v) < .05:
                self.shape.width.pop(x.key, None)
            else:
                self.shape.width[x.key] = v
        self._changed()

    def _set_fit(self, key: str, v: float) -> None:
        if abs(v) < .005:
            self.shape.fit.pop(key, None)
        else:
            self.shape.fit[key] = v
        self._changed()

    def _all_moved(self, x: int) -> None:
        for k, r in self.fit_rows.items():
            r.put(x)
            if x:
                self.shape.fit[k] = x / 100
            else:
                self.shape.fit.pop(k, None)
        self._changed()

    def _same_changed(self, on: bool) -> None:
        if on:
            for ends in self.pairs.values():
                if len(ends) == 2:
                    a, b = ends
                    self._set_length(a, self.shape.length.get(a.key, a.length))
                    self._set_width(a, self.shape.width.get(a.key, 0))
        self._fill()
        self._settle()

    def _sync(self) -> None:
        """While something is pulled: the numbers and the rings follow at once, the cloth as soon as it is made."""
        for key, (_w, _n, _l, pick, bar, _wide, _way) in self.rows.items():
            e = self.g.end(key)
            at = self.shape.length.get(key, e.length)
            if not bar.bar.isSliderDown():
                bar.put(at * 10)
            pick.setCurrentIndex(next((i for i in range(pick.count() - 1) if abs(pick.itemData(i) - at) < .25), pick.count() - 1))
            if key in self.view.rings:
                self.view.rings[key] = (e, at, self.view.rings[key][2])
                self.view.words[key] = "%s %s" % (e.label, _cm(at - e.length))
        self.view.frame.update()

    def _changed(self) -> None:
        self._kept = False
        if self.before.isChecked():
            self.before.setChecked(False)
        self._rebuild()

    def _settle(self) -> None:
        """One step for Undo."""
        if self.last is not None and self.shape.to_dict() != self.last.to_dict():
            self.past = self.past[-60:] + [self.last]
            self.next_ = []
            self.last = self.shape.copy()
            self._buttons()

    def _take(self, shape) -> None:
        self.shape = shape
        self._fill()
        self._sync()
        self._changed()
        self._settle()

    def _go(self, a: list, b: list) -> None:
        if a and not self.busy:
            b.append(self.shape.copy())
            self.shape = a.pop()
            self.last = self.shape.copy()
            self._fill()
            self._sync()
            self._changed()
            self._buttons()

    def undo(self) -> None:
        self._settle()
        self._go(self.past, self.next_)

    def redo(self) -> None:
        self._go(self.next_, self.past)

    def _buttons(self) -> None:
        ok = not self.busy and self.g is not None
        self.undo_btn.setEnabled(ok and bool(self.past))
        self.redo_btn.setEnabled(ok and bool(self.next_))
        some = ok and self.shape.changed()
        # with nothing changed by hand, the auto fix alone is worth a new item
        fixes = ok and self.shape.guard and self.g.figure is not None
        for w in (self.save_btn, self.send_btn, self.blend_btn, self.before):
            w.setEnabled(bool(some or fixes))
        self.reset.setEnabled(bool(some))

    # -------------------------------------------------------------- added parts
    def _part(self):
        i = self.part_list.currentRow()
        return self.shape.parts[i] if 0 <= i < len(self.shape.parts) else None

    def add_part(self, kind: str, shape: str = "patch") -> None:
        if self.busy:
            return
        parts = self.shape.parts
        if kind == "pocket":
            new = tailor_parts.usual_pocket(self.g, shape)
        elif kind == "cord":
            new = {"kind": kind, "length": 20.0 if self.g.arms.max() > .3 else 12.0}
            parts[:] = [p for p in parts if p["kind"] != kind]
        else:                                               # one thing down the front at a time
            new = {"kind": kind, "from": 0.0, "to": 1.0, "open": .25 if kind != "opening" else 1.0, "wide": .3}
            old = next((p for p in parts if p["kind"] in tailor_parts.FRONT), None)
            if old is not None:
                new.update({k: old[k] for k in ("from", "to", "open", "wide", "back") if k in old})
                parts.remove(old)
        parts.append(new)
        self._fill()
        self.part_list.setCurrentRow(len(parts) - 1)
        self._changed()
        self._settle()

    def drop_part(self) -> None:
        p = self._part()
        if p is not None:
            self.shape.parts.remove(p)
            self._fill()
            self._changed()
            self._settle()

    def _part_panel(self) -> None:
        while self.part_lay.count():
            w = self.part_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        p = self._part()
        self.part_side.setVisible(p is not None)
        if p is None:
            return

        def bar(label, key, lo, hi, k, words, usual, tip=""):
            r = _Row(label, lo, hi, tip, None, words)
            r.put(float(p.get(key, usual)) * k)

            def moved(x):
                p[key] = x / k
                self._changed()
            r.moved.connect(moved)
            r.settled.connect(self._settle)
            self.part_lay.addWidget(r)
        pc = lambda x: "%d%%" % x

        def color(label, key, usual):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            b = ColorButton(p.get(key) or usual)

            def set_():
                p[key] = b.color
                self._changed()
                self._settle()
            b.changed.connect(set_)
            h.addWidget(QLabel(label), 1)
            h.addWidget(b)
            self.part_lay.addWidget(w)
        if p["kind"] in tailor_parts.FRONT:
            bar("Open", "open", 0, 100, 100, pc, 0, "How far down it stands open")
            bar("Apart", "wide", 0, 100, 100, pc, .35, "How far the two sides are apart")
            bar("Upper end", "to", 5, 100, 100, pc, 1)
            bar("Lower end", "from", 0, 95, 100, pc, 0)
            if p["kind"] == "buttons":
                bar("Size", "size", 6, 30, 10, lambda x: "%.1f cm" % (x / 10), 1.2)
            back = QCheckBox("On the back", checked=bool(p.get("back")))

            def turned(on):
                p["back"] = on
                self._changed()
                self._settle()
            back.toggled.connect(turned)
            self.part_lay.addWidget(back)
            if p["kind"] == "zipper":
                color("Color of the tape", "color", "#1c1c1f")
                color("Color of the metal", "metal", "#c9ccd1")
            elif p["kind"] == "buttons":
                color("Color of the buttons", "color", "#e9e4d8")
                color("Color of the thread", "metal", "#55504a")
        elif p["kind"] == "pocket":
            say = QLabel("Drag the pocket on the item to move it.")
            say.setStyleSheet(GREY)
            self.part_lay.addWidget(say)
            cm = lambda x: "%.1f cm" % (x / 10)
            bar("Width", "width", 40, 400, 10, cm, 11)
            bar("Height", "height", 40, 300, 10, cm, 12)
            two = QCheckBox("One on each side", checked=bool(p.get("pair")))

            def pair(on):
                p["pair"] = on
                self._changed()
                self._settle()
            two.toggled.connect(pair)
            self.part_lay.addWidget(two)
            color("Color of the stitches", "color", "#d9d4c7")
        else:
            bar("Length", "length", 50, 450, 10, lambda x: "%.0f cm" % (x / 10), 20)
            bar("Apart", "apart", 10, 140, 10, lambda x: "%.1f cm" % (x / 10), 5)
            color("Color of the cords", "color", "#f0f0ee")
            color("Color of the ends", "metal", "#c9ccd1")
        gone = QPushButton("Remove it", autoDefault=False)
        gone.clicked.connect(self.drop_part)
        self.part_lay.addWidget(gone)

    # -------------------------------------------------------------- by hand
    def use_tool(self, tool: str) -> None:
        if self.busy:
            tool = ""
        if tool and self.before.isChecked():
            self.before.setChecked(False)
        for k, b in self.tools.items():
            b.setChecked(k == tool)
        self.tool_side.setVisible(bool(tool))
        self.tool_much.setVisible(tool not in ("", "pull"))
        self.tool_says.setText(HOW.get(tool, HOW["smooth"]))
        self.view.set_tool(tool)

    def _rest(self, tri: int, where) -> list:
        """A place of the shown garment as it is on the figure it was made for."""
        return [float(v) for v in (self.mesh_.pos[self.mesh_.tri[tri]] * np.asarray(where)[:, None]).sum(0)]

    def _by_hand(self, did: dict) -> None:
        c, i = self.view.cloth.rest, did["point"]
        one = {"tool": did["tool"], "size": self.view.size, "both": self.view.both}
        if did["tool"] == "pull":
            at = [float(v) for v in c.pos[i]]
            one.update(on=tailor_fix.anchor(c, i), at=at, by=self.worn.back(self.g, at, did["by"]))
        else:
            one.update(path=[self._rest(*p) for p in did["path"]], much=self.view.much)
        self.shape.pulls.append(one)
        self.no_hand.show()
        self._changed()
        self._settle()

    def _no_hand(self) -> None:
        self.shape.pulls.clear()
        self.no_hand.hide()
        self._changed()
        self._settle()

    def _dropped(self, tri, where) -> None:
        p = self._part()
        if p is not None and p["kind"] == "pocket":
            at, facing = self._rest(tri, where), self.mesh_.face[tri] * [1, .2, 1]
            facing = facing / max(np.linalg.norm(facing), 1e-9)
            p["at"], p["facing"] = [float(v) for v in at], [float(v) for v in facing]
            self._changed()

    # -------------------------------------------------------------- making and showing it
    def _rebuild(self) -> None:
        """Beside the window; while one is made, only the newest wish is kept."""
        if self.g is None:
            return
        self._want = True
        self._buttons()
        if self._running:
            return
        self._running, self._want = True, False
        g, shape, old, have = self.g, self.shape.copy(), self.before.isChecked(), self.built
        pose, model = self.poses.pose, self.model.w if g.figure is not None and self.model.figure == g.figure.name else None
        same = have is not None and have.g is g and have.shape.to_dict() == shape.to_dict()
        mesh, sizes, seen = (self.mesh_, self.sizes, self._pieces) if same else (None, None, self._pieces)

        def make(_t):
            b = have if same else tailor.build(g, shape)
            b.shape = shape
            return b, mesh or b.mesh(), sizes or _sizes(b, shape), self._dressed(g, b, model, pose, old, seen)

        def done(res):
            self._running = False
            if g is not self.g:
                if self._want:
                    self._rebuild()
                return
            if isinstance(res, Exception):
                if not isinstance(res, design.CantDo):
                    applog.log("tailor: %r with %r" % (res, shape))
                self.status.setText(str(res) if isinstance(res, design.CantDo) else "That did not work here: %s" % res)
            else:
                self.built, self.mesh_, self.sizes, shown = res
                if not self.busy and self.model._task is None:
                    self.status.setText(self._notes())
                self._say_fixed()
                if self.view.holds != "hand":                   # else the cloth in the hand would jump
                    self._draw(*shown)
                else:
                    self._want = True
                self._buttons()
            if self._want:
                if self.view.holds == "hand":
                    QTimer.singleShot(120, self._rebuild)
                else:
                    self._rebuild()
        self._run(make, done)

    @staticmethod
    def _dressed(g, b, model, pose, old, seen) -> tuple:
        """The garment on the model in a pose: (its mesh, tailor_fix.Worn, the garment as it is shown, the model's parts, old)"""
        c = g.cloth if old else b.cloth
        worn = tailor_fix.Worn(g, c, g.joints if old else b.joints, model, pose, b.shape.guard and not old, b.shape.room)
        k = copy.copy(c)
        k.pos, k.rest = worn.pos, c
        if b.unpulled is not None and not old and len(b.unpulled) <= len(c.pos):
            k.before = k.pos.copy()
            n = len(b.unpulled)                                 # added parts come after the cloth
            k.before[:n] += b.unpulled - c.pos[:n]
        body = []
        if g.figure is not None:
            who = model or wearer.plain(g.figure)
            key = id(who), pose, id(g), who.hidden
            m = worn.turned
            things, low = who.beside(g.cloth.pos), who.below(g.figure, g.cloth.pos)
            skin, rest = [t for t in things if t.name == "body"], [t for t in things if t.name != "body" and t.name not in low]
            if key not in seen:
                while len(seen) > 3:
                    seen.pop(next(iter(seen)))
                seen[key] = [None, stage.pieces(who, lambda t: who.moved(t, m), rest)]
            have = seen[key]
            if worn.into is not None or low:                    # this one is for this garment only
                own = stage.pieces(who, lambda t: stage.place(who, t, worn), skin)
            else:
                own = have[0] = have[0] or stage.pieces(who, lambda t: who.moved(t, m), skin)
            body = own + have[1] + stage.pieces(who, lambda t: stage.place(who, t, worn), [t for t in things if t.name in low])
            body += stage.underwear(who, lambda t: stage.place(who, t, worn), things, worn.pos)
        return k.mesh(g.surfaces if old else b.surfaces), worn, k, body, old

    def _say_fixed(self) -> None:
        b = self.built
        if self.g.figure is None:
            text = "The figure was not found, so this can't be checked here. DAZ Studio still does it for what you save."
        elif not self.shape.guard:
            text = "Off: skin can come through the cloth."
        elif b.poked:
            text = "Skin came through at %d places. %s" % (b.poked, "All are fixed." if not b.left else "%d are left: use Pull or Looser there." % b.left)
        else:
            text = "No skin comes through."
        self.fixed.setText(text)
        self.room.setVisible(self.shape.guard)

    def _plain(self) -> bool:
        return self.poses.pose == "As it is" and not self.before.isChecked()

    def _figure(self) -> None:
        self.view.set_model(self._body if self.body.isChecked() else [])

    def _draw(self, mesh, worn, cloth, body, old) -> None:
        g, b = self.g, self.built
        surfaces = g.surfaces if old else b.surfaces
        self.worn = worn
        sheets, pics, colors, key, fine = [], [], [], [id(g), old], []
        weave = getattr(g, "pictures", {})
        for names, im in self.look:
            t = mesh.of(names)
            if len(t):
                sheets.append(t)
                pics.append(im if isinstance(im, Image.Image) else None)
                colors.append(tuple(v / 255 for v in im) if isinstance(im, tuple) else (.8, .8, .8))
                key.append(names[0])
                fine.append(weave.get(names[0], ("", "")))
        for s, m in ({} if old else b.materials).items():
            t = mesh.of([s])
            if len(t):
                sheets.append(t)
                pics.append(None)
                colors.append(m["color"])
                key.append(s)
                fine.append(("", ""))
        known = {s for names, _i in self.look for s in names} | set(b.materials)
        rest = mesh.of([s for s in surfaces if s not in known])
        if len(rest):
            sheets.append(rest)
            pics.append(None)
            colors.append((.7, .7, .7))
            key.append("")
            fine.append(("", ""))
        first = self.shown is None
        self.view.show_built(mesh, sheets, None if key == self.shown else pics, colors, first, fine)
        self.shown = key
        self.view.cloth = None if old else cloth
        self.view.place = worn.shown
        self._body = body
        if self.view.model != body and self.body.isChecked():
            self.view.set_model(body)
        self.view.rings = {k: (g.end(k), self.shape.length.get(k, g.end(k).length), r) for k, r in self.sizes.items()} if self._plain() else {}
        self.view.words = {k: "%s %s" % (g.end(k).label, _cm(v[1] - g.end(k).length)) for k, v in self.view.rings.items()}
        self.view.update()

    def _look_from(self, yaw: float) -> None:
        self.view.yaw, self.view.pitch = yaw, .04
        if self.view.mesh is not None:
            self.view.look_whole()

    # -------------------------------------------------------------- saving, closing, keys
    def save(self, send: str = "") -> None:
        if self.busy or not self.save_btn.isEnabled():
            return
        self._settle()
        name = tailor_save.free_name(self.g.item_path, self.name.text() or "My fit")
        g, shape, look = self.g, self.shape.copy(), {s: im for names, im in self.look for s in names}
        self._lock("Saving\u2026")

        def done(res):
            if self._failed(res, "Saving"):
                return
            self._kept = True
            applog.log("tailor: saved %s" % res)
            self._free('Saved as "%s".' % name)
            self.name.setText(tailor_save.free_name(g.item_path, name))
            self.saved.emit(res, send)
        self._run(lambda _t: tailor_save.save(g, shape, name, None, look), done)

    def unsaved(self) -> bool:
        return bool(not self.closed and self.g is not None and self.shape.changed() and not self._kept)

    def done(self, code):
        self.closed = True
        if self.fitting is not None:
            self.fitting.close()
        super().done(code)

    def reject(self):
        if self.unsaved() and QMessageBox.question(self, "Shape and fit", "Close without saving the new shape?") != QMessageBox.Yes:
            return
        super().reject()

    def event(self, e):
        # the main window has its own Undo: here the keys belong to the clothing
        if e.type() == QEvent.ShortcutOverride and (e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo) or _redo(e)):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Redo) or _redo(e):
            self.redo()
        elif e.matches(QKeySequence.Undo):
            self.undo()
        elif e.key() == Qt.Key_Escape:                      # it would close the window
            self.use_tool("")
        elif e.key() in (Qt.Key_BracketLeft, Qt.Key_BracketRight) and self.view.tool:
            self.tool_size.bar.setValue(round(self.tool_size.bar.value() * (.85 if e.key() == Qt.Key_BracketLeft else 1.18)))
        else:
            super().keyPressEvent(e)


def _sizes(b, shape) -> dict:
    """{edge: how far its ring is from the middle, all around}"""
    out = {}
    for e in b.g.ends:
        f, s, a, r, on = tailor._measure(b, e)
        at = shape.length.get(e.key, e.length)
        near = on & (f > at - 3) & (f < at + 2)
        if near.sum() < 6:
            near = on & (f > f[on].max() - 4) if on.any() else on
        if near.sum() < 3:
            continue
        size = tailor.Round(s[near], a[near], r[near], s[near].min(), s[near].max() + .1, most=True)
        w = np.linspace(-np.pi, np.pi, 48, endpoint=False)
        out[e.key] = size.at(np.full(48, at), w) + .9
    return out


# ------------------------------------------------------------------ from the main window
def can_tailor(row) -> bool:
    """Clothing: what has a mesh and bends with a figure. Whether it does is seen when it is opened."""
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf") and row.subtype not in (
        bases.NOT_LOADERS + bases.VARIATIONS + ("Character", "Figure", "Material Preset", "Hair", "Prop"))


_CLOTH = re.compile(
    r"^(?:(?:tee|t|over|under|sweat|night|mini|micro|maxi|body|cat|jump|swim|track|leather|lounge|polo|crop|tank|sun|play|pant|room|cheong)?"
    r"(?:shirt|dress|skirt|suit|pant|short|top|coat|jacket|robe|gown|trouser|wear)s?|tees?|tshirts?|sweaters?|jumpers?|hood(?:ie|y|ed)s?|"
    r"cardigans?|blouses?|jeans?|leggings?|tights|stockings?|pantyhose|socks?|kimonos?|yukata|vests?|gloves?|sleeves?|warmers?|bodices?|"
    r"corsets?|bustiers?|bras?|bralettes?|bikinis?|pant(?:y|ies)|briefs?|boxers?|thongs?|knickers|lingerie|babydolls?|negligees?|nightie|"
    r"chemises?|camisoles?|teddy|leotards?|unitards?|rompers?|onesies?|overalls?|dungarees|capris?|joggers?|sweats|parkas?|blazers?|"
    r"tunics?|ponchos?|capes?|cloaks?|kilts?|sar(?:i|ee|ong)s?|uniforms?|hosen?|chaps|apron|abaya|qipao|hanfu|pull|pullover|turtleneck)$")
_NO_CLOTH = re.compile(
    r"^(?:accessor(?:y|ies)|make ?ups?|lipsticks?|eyeliners?|eye ?shadows?|lashes|eyelashes|brows|eyebrows|blush|tattoos?|decals?|cum\w*|"
    r"jewel\w*|(?:ear|nose|nipple|navel|belly|toe|finger|key)?rings?|earings?|studs?|piercings?|necklaces?|pendants?|chains?|chokers?|"
    r"collars?|bracelets?|bangles?|anklets?|armlets?|cuffs?|watch(?:es)?|brooch(?:es)?|braces|tiaras?|crowns?|hair ?pins?|hairclips?|clips?|pins?|"
    r"(?:hand|back|shoulder|fanny|tote)?(?:bag|pack)s?|purses?|clutch|pouch(?:es)?|satchels?|(?:sun)?glasses|goggles|shades|eyepatch|masks?|"
    r"(?:foot|head)wear|shoes?|(?:over|thigh)?(?:boot|bootie)s?|(?:high)?heels?|sandals?|sneakers?|trainers?|slippers?|clogs?|flats|pumps?|"
    r"platforms?|loafers?|oxfords|mules|stiletto\w*|flip|flops?|hats?|caps?|beanies?|berets?|helmets?|head(?:band|phone|piece|dress)s?|headset|"
    r"visors?|veils?|bows?|ribbons?|ties?|necktie|bowtie|belts?|buckles?|harness(?:es)?|straps?|holsters?|garters?|nails?|claws?|wings?|horns?|"
    r"tails?|ears|halo|swords?|guns?|weapons?|shields?|phones?|cigar\w*|leash|gag|cuffs|handcuffs|vibrator|dildo|plug|contacts?|teeth|fangs?)$")
_NO_CLOTH_KINDS = re.compile(r"footwear|shoes|boots|jewel|accessor|makeup|make-up|headwear|\bhats?\b|bags?\b|eyewear|glasses|weapon|earring|necklace|bracelet", re.I)


def _is_cloth(text: str):
    """True or False by the last word that says what a thing is ("Boot Socks" are socks), None when no word does."""
    said = None
    for w in re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text).lower()):
        if w in ("with", "for"):                                # "Dress with Belt", "All Outfit With Collar"
            break
        said = True if _CLOTH.match(w) else False if _NO_CLOTH.match(w) else said
    return said


def worth_offering(row) -> bool:
    """Has it sleeves, legs or a hem, going by its name, its category and its folders? Makeup, jewelry, bags and shoes
    come as clothing too. Only for the list: they are still found by name, and nobody is kept from opening one."""
    own = _is_cloth(os.path.splitext(os.path.basename(row.primary_path))[0])
    if own is not None:
        return own
    m = row.meta or {}
    if _NO_CLOTH_KINDS.search("%s %s" % (m.get("category") or "", m.get("smart") or "")):
        return False
    for folder in reversed(re.split(r"[\\/]", os.path.dirname(row.primary_path))[-3:]):      # the nearest folder that says something
        said = _is_cloth(folder)
        if said is not None:
            return said
    return row.subtype != "Accessory"


def load(path: str, roots, piece: int = 0):
    """(the garment, [(surfaces, their picture or colour)])"""
    g = tailor.Garment(path, roots, piece)
    look = []
    try:
        w = design.Work(path, roots, g.number)
        for s in w.sheets:
            if s.file:
                look.append((s.surfaces, w.base_picture(s, 2048)))
            else:
                look.append((s.surfaces, tuple(int(v * 255) for v in s.tint)))
    except (design.CantDo, OSError, ValueError) as e:       # it can be fitted without its colours
        applog.log("tailor: no look for %s: %r" % (path, e))
    g.pictures = {}
    try:
        g.pictures = wearer.cloth_pictures(path, roots)
    except (OSError, ValueError, KeyError, TypeError) as e:
        applog.log("tailor: no weave for %s: %r" % (path, e))
    return g, look


def open_tailor(win, row) -> TailorDialog:
    """For an item, or for one made here: goes on with the maker's item and what was changed."""
    roots = win.daz_library_roots()

    def start():
        path, shape, name = row.primary_path, None, ""
        got = tailor_save.original(path)
        if got:
            path, shape, name = got
            name = tailor_save.free_name(path, name)
        g, look = load(path, roots, shape.piece if shape else 0)
        return g, look, shape, name

    dlg = TailorDialog(row.name, start, win.settings, win)
    dlg.setAttribute(Qt.WA_DeleteOnClose)
    dlg.poses.standing = standing_in(win)

    def saved(path, send):
        lib = win.index.library_for_path(path)
        if lib is None:
            return

        def then():
            r = win.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
            new = win.index.get(r[0]) if r else None
            if new is None:
                applog.log("tailor: the scan did not list %s" % path)
                return
            dlg.found = new, None
            if send:
                win.send_rows([new], send, dlg.model.path)
        win.rescan(only=lib["id"], then=then, quick=_folders(lib["path"], os.path.dirname(path)))
    dlg.saved.connect(saved)
    dlg.fitted.connect(lambda path: put_in_list(win, path))
    win.tailor.put(dlg)
    return dlg


class TailorPage(StudioPage):
    PAGE = 4
    TITLE, FOLDER = "Tailor", tailor_save.FOLDER
    LIST, NAME = "in_tailor", "Tailor"
    SAY = ("Pick a piece of clothing to change its shape: make sleeves, legs or the hem longer or shorter, make it tighter or looser, or add "
           "a zipper, buttons or pockets. It keeps its look and still moves with the figure.")
    MINE = "Only my fits", "Clothing whose shape you changed", "You have no clothing with a changed shape yet."
    LOST = "The new shape of %s is not saved. Go on without it?"

    def can(self, row) -> bool:
        return can_tailor(row)

    def offered(self, row) -> bool:
        return worth_offering(row)

    def start(self, row=None) -> None:
        self.win.open_tailor(row)
