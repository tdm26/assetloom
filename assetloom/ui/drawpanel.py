"""The tools beside the drawing board: what to draw with, the parts of the drawing, how they are arranged and their effects."""
from __future__ import annotations

import copy

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QSlider, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from . import draw
from .dialogs import ColorButton

SWATCHES = ("#ffffff", "#111111", "#d8262c", "#f28c1e", "#f7d21e", "#2ea44f", "#1f8fd6", "#1f3a93", "#7b3fa0", "#e85fa2")
TOOLS = (("Select", "select", "V", "Move, size and turn. Shift: more than one. Alt: move a copy. Ctrl: one thing out of a group"),
         ("Brush", "brush", "B", "Hold still at the end of a line for a clean shape. Shift: a straight line from the last one"),
         ("Eraser", "erase", "E", "Rubs away what is below"),
         ("Pen", "pen", "P", "Click for corners, drag for curves. Click the first point to close it, Enter to end it"),
         ("Shape", "shape", "U", "Drag to draw it. Shift: equal sides"),
         ("Text", "text", "T", "Click where the text should be"),
         ("Fill", "fill", "G", "Click a part to give it the color or gradient"),
         ("Color pick", "pick", "I", "Takes a color from the drawing. Alt does the same while you draw"))
GRADIENTS = (("One color", ""), ("Fade down", "down"), ("Fade across", "across"), ("Fade from the middle", "round"))
KEYS = (("Tools", ""), ("V  B  E  P", "Select, brush, eraser, pen"), ("U  T  G  I", "Shape, text, fill, color picker"),
        ("[   ]", "Brush smaller or bigger"), ("1 to 9, 0", "Opacity 10% to 90%, 100%"), ("X", "Swap the two colors"),
        ("Alt + click", "Pick up a color"), ("Shift + click", "Brush: a straight line from the last one"),
        ("Hold still", "Brush: the line becomes a clean circle, box, triangle or line"),
        ("Arranging", ""), ("Shift + click", "Choose more than one; or drag a box around them"), ("Alt + drag", "Move a copy"),
        ("Ctrl + drag", "Move without snapping"), ("Shift + turn", "Steps of 15 degrees"), ("Shift + H, Shift + V", "Mirror it"),
        ("Arrow keys", "Move a little; with Shift more"), ("Ctrl + G, Ctrl + Shift + G", "Group, ungroup"),
        ("Ctrl + ]  Ctrl + [", "Further to the front or back; with Shift all the way"), ("Ctrl + D", "Copy it beside"),
        ("Ctrl + C, X, V", "Copy, cut, paste; also a picture from another program"), ("Ctrl + A", "Choose everything"),
        ("View", ""), ("Wheel", "Zoom"), ("Space + drag, right button", "Move the board"), ("Ctrl + 0", "The whole board"),
        ("Ctrl + Z, Ctrl + Y", "Undo, redo"))


# ------------------------------------------------------------------ ready layouts
def _text(text, y, high, color="#ffffff", x=500, wide=0, **more) -> dict:
    t = {"text": text, "font": "Arial", "bold": True, "color": color, **more}
    w, h = draw.picture_size({"text": t})
    k = min(high / h, wide / w) if wide else high / h
    return {"k": "text", "text": t, "x": x, "y": y, "a": 0, "w": w * k, "h": h * k}


def _shape(shape, x, y, w, h, c, **more) -> dict:
    return {"k": "shape", "shape": shape, "x": x, "y": y, "w": w, "h": h, "a": 0, "c": c, "filled": True, "line": 0, "lc": "#000000", **more}


def templates() -> dict:
    """Layouts to start from. Everything in them can be changed."""
    def star(x, y, s, c):
        return _shape("Star", x, y, s, s, c)
    return {
        "Team name and number": lambda: [_text("YOUR TEAM", 240, 150, arc=35, outline=4, outline_color="#111111", wide=820),
                                         _text("23", 600, 430, outline=5, outline_color="#111111")],
        "Round badge": lambda: [_shape("Ellipse", 500, 500, 800, 800, "#1f3a93", line=22, lc="#f7d21e"),
                                _shape("Ellipse", 500, 500, 650, 650, "#ffffff", filled=False, line=6, lc="#ffffff"),
                                star(500, 330, 130, "#f7d21e"), _text("BRAND", 510, 150, wide=540),
                                _text("SINCE 2026", 660, 60, "#f7d21e", space=20, wide=440)],
        "Retro sunset": lambda: [_shape("Ellipse", 500, 420, 620, 620, "#f7d21e", c2="#d8262c", grad="down")] + [
            {"k": "erase", "pts": [[-400, 0], [400, 0]], "x": 500, "y": y, "a": 0, "w": 800, "h": 1, "w0": 800, "h0": 1, "size": s}
            for y, s in ((470, 14), (540, 22), (615, 30), (690, 38))] + [_text("SUMMER", 830, 130, "#f28c1e", space=15, wide=800)],
        "Boxed slogan": lambda: [_shape("Rounded", 500, 500, 860, 400, "#d8262c"),
                                 _shape("Rounded", 500, 500, 810, 350, "#ffffff", filled=False, line=6, lc="#ffffff"),
                                 _text("STAY", 420, 130, wide=700), _text("POSITIVE", 580, 130, wide=700)],
        "Sport stripes": lambda: [_shape("Rectangle", 500, y, 940, h, c) for y, h, c in (
            (400, 60, "#1f3a93"), (500, 100, "#ffffff"), (600, 60, "#d8262c"))] + [_text("SPORT", 500, 80, "#1f3a93", space=30)],
        "Small chest logo": lambda: [star(500, 420, 260, "#f7d21e"), _text("LOGO", 640, 90, space=25)],
    }


def thumbnail(o: dict, size=QSize(34, 26)) -> QIcon:
    im = QImage(size, QImage.Format_ARGB32_Premultiplied)
    im.fill(0x6e737b | 0xff000000)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    b = draw.bounds([o])
    k = min((size.width() - 4) / (b[2] - b[0]), (size.height() - 4) / (b[3] - b[1]))
    p.translate(size.width() / 2, size.height() / 2)
    p.scale(k, k)
    p.translate(-(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2)
    draw.paint(p, o)
    p.end()
    return QIcon(QPixmap.fromImage(im))


def title(o: dict) -> str:
    """What a part is called in the list."""
    if o["k"] == "text":
        name = '"%s"' % " ".join(str(o["text"].get("text")).split())[:22]
    else:
        name = {"stroke": "Line", "erase": "Eraser", "path": "Pen shape", "picture": o.get("example") or "Picture"}.get(o["k"]) or o["shape"]
    marks = [t for k, t in (("lock", "locked"), ("clip", "inside the one below")) if o.get(k)]
    if o.get("g"):
        marks.insert(0, "group %d" % o["g"])
    return name + (" (%s)" % ", ".join(marks) if marks else "")


class PartsList(QListWidget):
    """The parts of the drawing, the front one on top."""
    moved = Signal()

    def __init__(self):
        super().__init__()
        self.setIconSize(QSize(34, 26))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)

    def dropEvent(self, e):
        super().dropEvent(e)
        self.moved.emit()


class DrawPanel(QWidget):
    text = Signal(object)
    picture, example, new, finished, keep = Signal(), Signal(), Signal(), Signal(), Signal()

    def __init__(self, board: draw.Board, parent=None):
        super().__init__(parent)
        self.board, self._quiet = board, False
        s = QVBoxLayout(self)
        s.setSpacing(5)
        self._top(s)
        self.tabs = QTabWidget()
        for name, make in (("Draw", self._draw_tab), ("Parts", self._parts_tab), ("Arrange", self._arrange_tab), ("Effects", self._effects_tab)):
            self.tabs.addTab(make(), name)
        s.addWidget(self.tabs, 1)
        self._bottom(s)
        for w in self.findChildren(QPushButton) + self.findChildren(QSlider) + self.findChildren(QCheckBox) + self.findChildren(QComboBox):
            w.setFocusPolicy(Qt.NoFocus)                # the keys stay with the board
        for w in self.findChildren(QPushButton):
            w.setAutoDefault(False)
        b = board
        b.picked.connect(self.show_chosen)
        b.edited.connect(lambda still: still and self.show_chosen())
        b.tooled.connect(self.tool)
        b.colored.connect(lambda c: (self.ink.set_color(c), self._recent(c), self._inked()))
        b.swapped.connect(self._swap)
        b.sized.connect(self.pen_size.setValue)
        b.solid.connect(self.opacity.setValue)
        b.help.connect(self.show_keys)
        self.show_chosen()

    # -------------------------------------------------------------- building
    @staticmethod
    def _button(name, fn, tip="", check=False) -> QPushButton:
        t = QPushButton(name, checkable=check)
        t.setStyleSheet("QPushButton{padding:4px 3px; min-width:20px}")
        t.setToolTip(tip)
        t.clicked.connect(lambda _c=False: fn())
        return t

    def _row(self, *what) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        for w in what:
            row.addWidget(w if isinstance(w, QWidget) else self._button(*w), 1)
        return row

    def _top(self, s):
        grid = QGridLayout()
        grid.setSpacing(4)
        self.tool_btns = QButtonGroup(self)
        for i, (name, key, k, tip) in enumerate(TOOLS):
            t = self._button(name, lambda key=key: self.tool(key), "%s (%s)\n%s" % (name, k, tip), True)
            t.setProperty("tool", key)
            t.setChecked(key == self.board.tool)
            self.tool_btns.addButton(t, i)
            grid.addWidget(t, i // 4, i % 4)
        s.addLayout(grid)
        self.ink, self.ink2 = ColorButton(self.board.color), ColorButton(self.board.color2)
        self.ink2.setToolTip("The second color, for gradients")
        self.gradient = QComboBox()
        for name, key in GRADIENTS:
            self.gradient.addItem(name, key)
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(self.ink)
        row.addWidget(self._button("Swap", self._swap, "Swaps the two colors (X)"))
        row.addWidget(self.ink2)
        row.addWidget(self.gradient, 1)
        s.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(3)
        for c in SWATCHES:
            row.addWidget(self._swatch(c))
        row.addStretch(1)
        s.addLayout(row)
        row = QHBoxLayout()
        self.used_row = QHBoxLayout()
        self.used_row.setSpacing(3)
        used = QLabel("Used:")
        used.setMinimumHeight(24)               # nothing jumps when the first color comes
        row.addWidget(used)
        row.addLayout(self.used_row)
        row.addStretch(1)
        s.addLayout(row)
        self.recent: list = []
        self.ink.changed.connect(lambda: (self._recent(self.ink.color), self._inked()))
        self.ink2.changed.connect(self._inked)
        self.gradient.activated.connect(lambda _i: self._inked())

    def _swatch(self, c, used=False) -> QPushButton:
        t = QPushButton()
        t.setFocusPolicy(Qt.NoFocus)
        t.setAutoDefault(False)
        t.setFixedSize(26, 22)
        t.setStyleSheet("QPushButton{background:%s; border:1px solid #555; padding:0; min-width:0}" % c)
        t.setToolTip(c + ("\nRight-click: change this color everywhere in the drawing" if used else ""))
        t.clicked.connect(lambda _c=False: (self.ink.set_color(c), self._inked()))
        if used:
            t.setContextMenuPolicy(Qt.CustomContextMenu)
            t.customContextMenuRequested.connect(lambda _p: self._recolor(c))
        return t

    def _recent(self, c: str) -> None:
        self.recent = [c] + [x for x in self.recent if x != c][:9]
        self._show_used()

    def _show_used(self) -> None:
        used = self.board.colors()
        want = (used + [c for c in self.recent if c not in used])[:9]
        if want == getattr(self, "_used", None):
            return
        self._used = want
        while self.used_row.count():
            old = self.used_row.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for c in want:
            self.used_row.addWidget(self._swatch(c, True))

    def _recolor(self, old: str) -> None:
        pick = ColorButton(old, self)
        pick.hide()
        pick.changed.connect(lambda: self.board.recolor(old, pick.color))
        pick._pick()
        pick.deleteLater()

    def _draw_tab(self) -> QWidget:
        b, w = self.board, QWidget()
        f = QFormLayout(w)
        f.setVerticalSpacing(6)
        self.brush = QComboBox()
        self.brush.addItems(draw.BRUSHES)
        self.pen_size = QSlider(Qt.Horizontal, minimum=2, maximum=200, value=b.size)
        self.pen_size.setToolTip("[ and ] change it too. A pen tablet draws thicker when you press harder.")
        self.smooth = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=int(b.smooth * 100))
        self.smooth.setToolTip("Further right: a shaky hand still draws a calm line")
        self.symmetry = QComboBox()
        for name, key in draw.SYMMETRY:
            self.symmetry.addItem(name, key)
        self.symmetry.setToolTip("What you draw is repeated on the other side, or in a circle")
        self.shape_box = QComboBox()
        self.shape_box.addItems(draw.SHAPES)
        self.shape_box.setCurrentText(b.shape)
        self.filled = QCheckBox("Filled", checked=True)
        self.edge, self.edge_ink = QSlider(Qt.Horizontal, minimum=0, maximum=60, value=0), ColorButton(b.line_color)
        f.addRow("Brush", self.brush)
        f.addRow("Size", self.pen_size)
        f.addRow("Smooth", self.smooth)
        f.addRow("Mirror", self.symmetry)
        row = QHBoxLayout()
        row.addWidget(self.shape_box, 1)
        row.addWidget(self.filled)
        f.addRow("Shape", row)
        row = QHBoxLayout()
        row.addWidget(self.edge, 1)
        row.addWidget(self.edge_ink)
        f.addRow("Outline", row)
        self.ready = QPushButton("Start from a layout")
        m = QMenu(self.ready)
        for name, make in templates().items():
            m.addAction(name, lambda make=make: self.add_template(make))
        self.ready.setMenu(m)
        f.addRow(self._row(("Text...", lambda: self.text.emit(None)), ("Picture...", self.picture.emit),
                           ("Examples...", self.example.emit, "Ready designs, and the ones you kept")))
        f.addRow(self.ready)
        self.brush.activated.connect(lambda _i: (setattr(b, "brush", dict(draw.BRUSHES[self.brush.currentText()])), self.tool("brush")))
        self.pen_size.valueChanged.connect(self._sized)
        self.smooth.valueChanged.connect(lambda n: setattr(b, "smooth", n / 100))
        self.symmetry.activated.connect(lambda _i: (setattr(b, "symmetry", self.symmetry.currentData()), b.update()))
        self.shape_box.activated.connect(lambda _i: (setattr(b, "shape", self.shape_box.currentText()), self.tool("shape")))
        self.filled.toggled.connect(lambda _c: self._inked())
        self.edge.valueChanged.connect(lambda _n: self._inked())
        self.edge_ink.changed.connect(self._inked)
        return w

    def _parts_tab(self) -> QWidget:
        b, w = self.board, QWidget()
        s = QVBoxLayout(w)
        self.parts = PartsList()
        self.parts.setToolTip("The front part is on top. Drag to change the order; the box hides a part.")
        s.addWidget(self.parts, 1)
        s.addLayout(self._row(("Group", b.group, "Ctrl+G"), ("Ungroup", lambda: b.group(False), "Ctrl+Shift+G"),
                              ("Lock", self._lock, "A locked part stays where it is"), ("Copy", b.double, "Ctrl+D")))
        s.addLayout(self._row(("To the front", lambda: b.shift(2), "Ctrl+Shift+]"), ("To the back", lambda: b.shift(-2), "Ctrl+Shift+["),
                              ("Delete", b.remove, "Del")))
        self.parts.itemSelectionChanged.connect(self._part_chosen)
        self.parts.itemChanged.connect(self._part_hidden)
        self.parts.moved.connect(self._part_moved)
        return w

    def _arrange_tab(self) -> QWidget:
        b, w = self.board, QWidget()
        s = QVBoxLayout(w)
        s.setSpacing(5)
        self.arrange_note = QLabel("")
        self.arrange_note.setWordWrap(True)
        self.arrange_note.setStyleSheet("color:#8a8f98")
        s.addWidget(self.arrange_note)
        s.addLayout(self._row(*((n.capitalize(), lambda n=n: b.align(n), "Lines them up") for n in draw.ALIGN[:3])))
        s.addLayout(self._row(*((n.capitalize(), lambda n=n: b.align(n), "Lines them up") for n in draw.ALIGN[3:])))
        s.addLayout(self._row(("Space across", lambda: b.distribute(True), "The same gap between three or more"),
                              ("Space down", lambda: b.distribute(False), "The same gap between three or more")))
        s.addLayout(self._row(("Mirror across", lambda: b.flip(True), "Shift+H"), ("Mirror down", lambda: b.flip(False), "Shift+V")))
        grid = QGridLayout()
        self.at = {}
        for i, (name, k, lo, hi) in enumerate((("X", "x", -2000, 3000), ("Y", "y", -2000, 3000), ("Turn", "a", -180, 180),
                                               ("Wide", "w", 1, 5000), ("High", "h", 1, 5000))):
            n = self.at[k] = QDoubleSpinBox(minimum=lo, maximum=hi, decimals=0, singleStep=5, wrapping=k == "a")
            n.setButtonSymbols(QDoubleSpinBox.NoButtons)
            n.setKeyboardTracking(False)
            n.valueChanged.connect(lambda v, k=k: self._placed(k, v))
            grid.addWidget(QLabel(name), i // 3, i % 3 * 2)
            grid.addWidget(n, i // 3, i % 3 * 2 + 1)
        s.addLayout(grid)
        row = QHBoxLayout()
        self.repeat = QComboBox()
        for name, key in (("Circle", "circle"), ("Rows", "grid"), ("Bricks", "brick")):
            self.repeat.addItem(name, key)
        self.count, self.rows = QSpinBox(minimum=2, maximum=36, value=8), QSpinBox(minimum=1, maximum=20, value=4)
        self.count.setToolTip("How many, or how many in a row")
        self.rows.setToolTip("How many rows")
        for x in (self.count, self.rows):
            x.setButtonSymbols(QSpinBox.NoButtons)
        self.rows.setEnabled(False)
        self.repeat.currentIndexChanged.connect(lambda _i: self.rows.setEnabled(self.repeat.currentData() != "circle"))
        for x in (self.repeat, self.count, QLabel("\u00d7"), self.rows):
            row.addWidget(x)
        row.addWidget(self._button("Repeat", lambda: b.repeat(self.repeat.currentData(), self.count.value(), self.rows.value()),
                                   "Makes a pattern of what is chosen"), 1)
        s.addLayout(row)
        row = QHBoxLayout()
        self.snap, self.grid = QCheckBox("Snap", checked=b.snap), QCheckBox("Grid", checked=b.grid)
        self.snap.setToolTip("Things hold on to the edges and middles of others. Ctrl while you drag: they don't")
        self.snap.toggled.connect(lambda on: setattr(b, "snap", on))
        self.grid.toggled.connect(lambda on: (setattr(b, "grid", on), b.update()))
        row.addWidget(self.snap)
        row.addWidget(self.grid)
        row.addStretch(1)
        s.addLayout(row)
        s.addStretch(1)
        return w

    def _effects_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.opacity = QSlider(Qt.Horizontal, minimum=5, maximum=100, value=100)
        self.opacity.setToolTip("For what is chosen, or for what you draw next. The number keys set it too")
        self.blend = QComboBox()
        self.blend.addItems(draw.BLENDS)
        self.blend.setToolTip("How it mixes with the parts below it")
        self.shadow, self.worn = (QSlider(Qt.Horizontal, minimum=0, maximum=100, value=0) for _ in range(2))
        self.worn.setToolTip("Like a print that was washed many times")
        self.inside = QCheckBox("Only inside the part below")
        self.inside.setToolTip("Shows it only where the part below it is: a picture in letters, stripes in a star")
        f.addRow("Opacity", self.opacity)
        f.addRow("Mixing", self.blend)
        f.addRow("Shadow", self.shadow)
        f.addRow("Worn print", self.worn)
        f.addRow(self.inside)
        self.effect_note = QLabel("")
        self.effect_note.setWordWrap(True)
        self.effect_note.setStyleSheet("color:#8a8f98")
        f.addRow(self.effect_note)
        self.opacity.valueChanged.connect(self._see_through)
        self.blend.activated.connect(lambda _i: self._effect(b=None if self.blend.currentIndex() == 0 else self.blend.currentText()))
        self.shadow.valueChanged.connect(lambda n: self._effect(shadow=n / 100 or None))
        self.worn.valueChanged.connect(lambda n: self._effect(worn=n / 100 or None))
        self.inside.toggled.connect(lambda on: self._effect(clip=on or None))
        return w

    def _bottom(self, s):
        s.addLayout(self._row(("Keep for later...", self.keep.emit, "Saves the drawing to your designs, to use it on other items"),
                              ("Shortcuts", self.show_keys, "?")))
        s.addLayout(self._row(("Clear all", self.board.clear), ("New design", self.new.emit, "Another design on the same item")))
        self.done_btn = self._button("Done", self.finished.emit)
        s.addWidget(self.done_btn)

    # -------------------------------------------------------------- tools and colors
    def tool(self, key: str) -> None:
        b = self.board
        if b.nodes and key != "pen":
            b.finish_path()
        b.tool = key
        for t in self.tool_btns.buttons():
            t.setChecked(t.property("tool") == key)
        o = b.chosen()
        if key != "select" and not (key == "pen" and o is not None and o["k"] == "path"):
            b.choose(None)
        b.setCursor(Qt.ArrowCursor if key == "select" else Qt.OpenHandCursor if key == "hand" else Qt.CrossCursor)
        b.update()

    def _swap(self) -> None:
        a = self.ink.color
        self.ink.set_color(self.ink2.color)
        self.ink2.set_color(a)
        self._inked()

    def _sized(self, n: int) -> None:
        b = self.board
        b.size = n
        if not self._quiet and any(o["k"] == "stroke" for o in b.chosen_all()):
            b.keep("size")
            for o in b.chosen_all():
                if o["k"] == "stroke":
                    o["size"] = n
            b._changed()
        b.update()

    def _inked(self) -> None:
        """Another color or outline: for what is drawn next, and for what is chosen."""
        b = self.board
        b.color, b.color2, b.grad = self.ink.color, self.ink2.color, self.gradient.currentData()
        b.line_color, b.line, b.filled = self.edge_ink.color, self.edge.value(), self.filled.isChecked()
        sel = [o for o in b.chosen_all() if o["k"] != "picture"]
        if self._quiet or not sel:
            return
        b.keep("ink")
        for o in sel:
            if o["k"] in ("shape", "path"):
                can = o["k"] == "shape" or o["closed"]
                o.update(line=b.line if can else o["line"], lc=b.line_color, filled=can and (b.filled or not b.line))
            b.paint_with(o, b.color, b.color2, b.grad)
        b._changed()

    def _see_through(self, n: int) -> None:
        if self._quiet:
            return
        if self.board.sel:
            self._effect(o=n / 100 if n < 100 else None)
        else:
            self.board.opacity = n / 100

    def _effect(self, **k) -> None:
        if not self._quiet:
            self.board.change(**k)

    # -------------------------------------------------------------- what is chosen
    def show_chosen(self) -> None:
        """The fields say how the chosen part is."""
        b, o = self.board, self.board.chosen()
        if o is not None and b.tool != "select" and not b.holds and not (b.tool == "pen" and o["k"] == "path"):
            b.tool = "select"                           # what was added can be moved at once
            for t in self.tool_btns.buttons():
                t.setChecked(t.property("tool") == "select")
            b.setCursor(Qt.ArrowCursor)
        self._quiet = True
        try:
            if o is not None:
                self._fields(o)
            else:
                self.opacity.setValue(round(b.opacity * 100))
            for w in (self.blend, self.shadow, self.worn, self.inside, *self.at.values()):
                w.setEnabled(o is not None)
            for k in ("x", "y", "a", "w", "h"):
                self.at[k].setEnabled(o is not None and len(b.sel) == 1)
            n = len(b._units())
            self.arrange_note.setText("Choose something with Select first." if not n else "Lines it up with the middle and edges of the board."
                                      if n == 1 else "Lines %d parts up with each other." % n)
            self.effect_note.setText("" if o else "Choose a part to give it these effects.")
            self._show_parts()
            self._show_used()
        finally:
            self._quiet = False

    def _fields(self, o: dict) -> None:
        look = o["text"] if o["k"] == "text" else o
        c = look.get("color") if o["k"] == "text" else o.get("c")
        if o["k"] in ("shape", "path"):
            self.edge.setValue(int(o.get("line") or 0))
            self.filled.setChecked(bool(o.get("filled", True)))
            self.edge_ink.set_color(o.get("lc") or "#000000")
        if o["k"] == "stroke":
            self.pen_size.setValue(int(o["size"]))
        if o["k"] != "picture" and c:
            self.ink.set_color(c)
            second = look.get("color2") if o["k"] == "text" else o.get("c2")
            if look.get("grad") and second:
                self.ink2.set_color(second)
            self.gradient.setCurrentIndex(max(0, self.gradient.findData(look.get("grad") or "")))
            self.board.color, self.board.color2, self.board.grad = self.ink.color, self.ink2.color, self.gradient.currentData()
        self.opacity.setValue(round(o.get("o", 1) * 100))
        self.blend.setCurrentText(o.get("b") or "Normal")
        self.shadow.setValue(round((o.get("shadow") or 0) * 100))
        self.worn.setValue(round((o.get("worn") or 0) * 100))
        self.inside.setChecked(bool(o.get("clip")))
        for k, w in self.at.items():
            w.setValue(o.get(k, 0))

    def _placed(self, k: str, v: float) -> None:
        o = self.board.chosen()
        if self._quiet or o is None:
            return
        self.board.keep("place " + k)
        if k in "wh" and o["k"] in ("text", "picture"):         # they keep their proportions
            f = v / o[k]
            o["w"], o["h"] = o["w"] * f, o["h"] * f
        else:
            o[k] = v
        self.board._changed()

    # -------------------------------------------------------------- the parts
    def _show_parts(self) -> None:
        b, sel = self.board, set(self.board.sel)
        self.parts.blockSignals(True)
        self.parts.clear()
        for i in range(len(b.objects) - 1, -1, -1):
            o = b.objects[i]
            it = QListWidgetItem(thumbnail(o), title(o))
            it.setData(Qt.UserRole, i)
            it.setFlags((it.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsDropEnabled)
            it.setCheckState(Qt.Unchecked if o.get("hide") else Qt.Checked)
            self.parts.addItem(it)
            it.setSelected(i in sel)
        self.parts.blockSignals(False)

    def _part_chosen(self) -> None:
        got = sorted(it.data(Qt.UserRole) for it in self.parts.selectedItems())
        self.board.sel = got                            # not choose(): the list would be made anew under the mouse
        b = self.board
        if b.tool != "select":
            b.tool = "select"
            for t in self.tool_btns.buttons():
                t.setChecked(t.property("tool") == "select")
            b.setCursor(Qt.ArrowCursor)
        shown, self._show_parts = self._show_parts, lambda: None
        try:
            self.show_chosen()
        finally:
            self._show_parts = shown
        b.update()

    def _part_hidden(self, it) -> None:
        i = it.data(Qt.UserRole)
        hide = it.checkState() == Qt.Unchecked
        if bool(self.board.objects[i].get("hide")) != hide:
            self.board.set_flag(i, "hide", hide)

    def _part_moved(self) -> None:
        self.board.order([self.parts.item(r).data(Qt.UserRole) for r in range(self.parts.count())][::-1])

    def _lock(self) -> None:
        b = self.board
        if b.sel:
            on = not b.objects[b.sel[-1]].get("lock")
            b.change(lock=on or None)
            b.picked.emit()

    # -------------------------------------------------------------- the rest
    def add_objects(self, objects: list) -> None:
        """Parts from a layout or a kept drawing, on top of what is there."""
        self.board.keep()
        self.board._put_in(self.board._fresh_groups(copy.deepcopy(objects)))

    def add_template(self, make) -> None:
        self.add_objects(make())

    def show_keys(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Shortcuts of the drawing board")
        f = QGridLayout(dlg)
        col, r = 0, 0
        for key, what in KEYS:
            if key == "Arranging":
                col, r = 2, 0
            if key == "View":
                col, r = 0, sum(1 for _ in KEYS[:9])
            f.addWidget(QLabel("<b>%s</b>" % key), r, col)
            f.addWidget(QLabel(what), r, col + 1)
            r += 1
        f.setHorizontalSpacing(18)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        f.addWidget(bb, 40, 0, 1, 4)
        dlg.exec()
