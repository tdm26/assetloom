"""The Tailor tab: changes the shape of a piece of clothing on the figure it was made for (tailor.py does the work)."""
from __future__ import annotations

import os
import re

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QToolButton,
                               QVBoxLayout, QWidget)

from .. import applog, bases, config, design, tailor, tailor_parts, tailor_save
from . import viewer
from .designer import ItemView, _folders, _redo
from .dialogs import ColorButton
from .studio import StudioPage
from .tools import _Task

SKIN = (.80, .64, .55)
TIP = ("Pull an orange ring to make that part longer or shorter. Drag beside the clothing to turn the view, with the right button to move "
       "it. Wheel: zoom.")
GREY = "color:#8a8f98"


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
    dropped = Signal(object, object)        # the chosen pocket: its place, which way it faces

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frame.deleteLater()
        self.rings: dict = {}               # {edge: (its End, where it is, how wide it is around)}
        self.words: dict = {}
        self.hover = ""
        self.moves_pocket = lambda: None    # the pocket that can be dragged
        self.old: list = []
        self.setMouseTracking(True)
        self.frame = _Rings(self)
        self.frame.setGeometry(self.rect())

    def show_built(self, mesh, sheets, pictures, colors, body, first=False) -> None:
        """``sheets``: [the triangles of each]; ``pictures``: a picture or None for each, ``colors``: used without one."""
        parts = []
        keep = [p.tex for p in self.parts]
        same = pictures is None and len(keep) == len(sheets) + (body is not None)
        at = self.yaw, self.pitch, self.dist, self.target, self.radius
        for i, t in enumerate(sheets):
            v = mesh.tri[t].reshape(-1)
            nor, pos, uv, n = mesh.normal[v], mesh.pos[v], mesh.uv[t].reshape(-1, 2), len(v)
            idx = np.arange(n)
            inner = idx.reshape(-1, 3)[:, ::-1].reshape(-1) + n
            part = viewer.Part(np.concatenate([pos, pos - nor * .02]), np.concatenate([nor, -nor]), np.concatenate([uv, uv]),
                               np.concatenate([idx, inner]), None, colors[i])
            if same:
                part.tex = keep[i]
            parts.append(part)
        if body is not None:
            b = viewer.Part(body.pos, body.normal, None, body.tri.reshape(-1), None, SKIN)
            parts.append(b)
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
        viewer.GLView.paintGL(self)
        if again and self.ready:
            self.update()

    # ------------------------------------------------------------ the rings
    def ring(self, key: str) -> np.ndarray:
        e, at, size = self.rings[key]
        a = np.linspace(-np.pi, np.pi, len(size), endpoint=False)
        return e.line.place(at - tailor._around(e.fix, a), a, size)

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

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        viewer.GLView.mousePressEvent(self, e)
        self.setFocus()
        self.holds = ""
        if e.button() != Qt.LeftButton:
            return
        pos = np.array([e.position().x(), e.position().y()])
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
            if got and np.linalg.norm(got[0] - np.array(p["at"])) < max(p["width"], p["height"]) * .7:
                self.holds = "pocket"

    def mouseMoveEvent(self, e):
        pos = np.array([e.position().x(), e.position().y()])
        if self.holds == "pocket":
            got = self.under(e.position())
            if got:
                f = self.mesh.face[got[1]] * [1, .2, 1]
                self.dropped.emit(got[0], f / max(np.linalg.norm(f), 1e-9))
        elif self.holds:
            start, at, way = self.grip
            self.pulled.emit(self.holds, float(at + (pos - start) @ way))
        elif e.buttons():
            viewer.GLView.mouseMoveEvent(self, e)
        else:
            key = self._ring_at(pos)
            if key != self.hover:
                self.hover = key
                self.setCursor(Qt.SizeVerCursor if key else Qt.ArrowCursor)
                self.frame.update()

    def mouseReleaseEvent(self, _e):
        if self.holds:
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
    saved = Signal(str, bool)

    def __init__(self, title: str, open_it, settings: dict, parent=None):
        super().__init__(parent)
        self.title, self.settings, self.open_it = title, settings, open_it
        self.setWindowTitle("Shape and fit - %s" % title)
        self.closed, self.busy, self._kept = False, True, True
        self._tasks: list = []
        self.g = self.look = self.built = self.shown = None
        self.shape = tailor.Shape()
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
        self.poses = QComboBox()
        self.poses.addItems(list(tailor.POSES))
        self.poses.setToolTip("Try whether the clothing moves with the body. Only for looking: it is saved as it was made")
        self.body = QCheckBox("Figure", checked=True)
        self.body.setToolTip("Shows the figure this item was made for")
        self.before = QPushButton("Before", autoDefault=False, checkable=True)
        self.before.setToolTip("The item as its maker made it")
        self.undo_btn, self.redo_btn = QPushButton("Undo", autoDefault=False), QPushButton("Redo", autoDefault=False)
        self.reset = QPushButton("Start over", autoDefault=False)
        self.reset.setToolTip("Takes back all changes")
        top.addWidget(self.piece)
        top.addWidget(QLabel("Try a pose"))
        top.addWidget(self.poses)
        top.addWidget(self.body)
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
        self.poses.currentTextChanged.connect(lambda _t: self._draw())
        self.body.toggled.connect(lambda _c: self._draw())
        self.before.toggled.connect(lambda _c: self._draw())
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
        self.save_btn.clicked.connect(lambda: self.save(False))
        self.send_btn.clicked.connect(lambda: self.save(True))
        row.addWidget(self.save_btn)
        row.addWidget(self.send_btn, 1)
        v.addLayout(row)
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
        for w in (self.scroll, self.view, self.save_btn, self.send_btn, self.reset, self.undo_btn, self.redo_btn, self.piece):
            w.setEnabled(False)
        self.status.setText(text)

    def _free(self, text: str = "") -> None:
        self.busy = False
        for w in (self.scroll, self.view, self.piece):
            w.setEnabled(True)
        self._buttons()
        self.status.setText(text or self._notes())

    def _notes(self) -> str:
        if self.g is None:
            return ""
        out = list(dict.fromkeys(self.built.notes)) if self.built else []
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
        self._rebuild()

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
        for w in (self.save_btn, self.send_btn, self.reset, self.before):
            w.setEnabled(bool(some))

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

    def _dropped(self, at, facing) -> None:
        p = self._part()
        if p is not None and p["kind"] == "pocket":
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
        g, shape = self.g, self.shape.copy()

        def make(_t):
            b = tailor.build(g, shape)
            return b, b.mesh(), _sizes(b, shape)

        def done(res):
            self._running = False
            if g is not self.g:
                return
            if isinstance(res, Exception):
                if not isinstance(res, design.CantDo):
                    applog.log("tailor: %r with %r" % (res, shape))
                self.status.setText(str(res) if isinstance(res, design.CantDo) else "That did not work here: %s" % res)
            else:
                self.built, self.mesh_, self.sizes = res
                self.built.shape = shape
                if not self.busy:
                    self.status.setText(self._notes())
                self._draw()
            if self._want:
                self._rebuild()
        self._run(make, done)

    def _plain(self) -> bool:
        return self.poses.currentIndex() == 0 and not self.before.isChecked()

    def _draw(self) -> None:
        if self.built is None:
            return
        g, b = self.g, self.built
        old = self.before.isChecked()
        c = g.cloth if old else b.cloth
        joints = g.joints if old else b.joints
        surfaces = g.surfaces if old else b.surfaces
        pose = self.poses.currentText()
        mesh = (g.mesh() if old else self.mesh_) if pose == "As it is" else None
        fig = g.figure if self.body.isChecked() else None
        body = fig
        if mesh is None:
            import copy
            k = copy.copy(c)
            k.pos = tailor.posed(g, c.pos, c.skin, joints, pose)
            mesh = k.mesh(surfaces)
            if fig is not None:
                body = tailor.meshview.Mesh(tailor.posed(g, fig.pos, fig.skin, fig.joints, pose), fig.tri, np.zeros((len(fig.tri), 3, 2)),
                                            np.zeros(len(fig.tri), int), ["skin"])
        sheets, pics, colors, key = [], [], [], [id(g), old, body is not None]
        for names, im in self.look:
            t = mesh.of(names)
            if len(t):
                sheets.append(t)
                pics.append(im if isinstance(im, Image.Image) else None)
                colors.append(tuple(v / 255 for v in im) if isinstance(im, tuple) else (.8, .8, .8))
                key.append(names[0])
        for s, m in ({} if old else b.materials).items():
            t = mesh.of([s])
            if len(t):
                sheets.append(t)
                pics.append(None)
                colors.append(m["color"])
                key.append(s)
        known = {s for names, _i in self.look for s in names} | set(b.materials)
        rest = mesh.of([s for s in surfaces if s not in known])
        if len(rest):
            sheets.append(rest)
            pics.append(None)
            colors.append((.7, .7, .7))
            key.append("")
        first = self.shown is None
        self.view.show_built(mesh, sheets, None if key == self.shown else pics, colors, body, first)
        self.shown = key
        self.view.rings = {k: (g.end(k), self.shape.length.get(k, g.end(k).length), r) for k, r in self.sizes.items()} if self._plain() else {}
        self.view.words = {k: "%s %s" % (g.end(k).label, _cm(v[1] - g.end(k).length)) for k, v in self.view.rings.items()}
        self.view.update()

    def _look_from(self, yaw: float) -> None:
        self.view.yaw, self.view.pitch = yaw, .04
        if self.view.mesh is not None:
            self.view.look_whole()

    # -------------------------------------------------------------- saving, closing, keys
    def save(self, send: bool) -> None:
        if self.busy or not self.shape.changed():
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
        elif e.key() != Qt.Key_Escape:                      # Escape would close it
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
                look.append((s.surfaces, w.base_picture(s, 1024)))
            else:
                look.append((s.surfaces, tuple(int(v * 255) for v in s.tint)))
    except (design.CantDo, OSError, ValueError) as e:       # it can be fitted without its colours
        applog.log("tailor: no look for %s: %r" % (path, e))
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
                win.send_rows([new], "daz")
        win.rescan(only=lib["id"], then=then, quick=_folders(lib["path"], os.path.dirname(path)))
    dlg.saved.connect(saved)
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
