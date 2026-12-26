"""The Design tab of the main window: pick a piece of clothing, then the Design Studio (designer.py) for it."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import applog, config, design, thumbs
from ..db import Index
from .tools import _Task

MANY = 120                          # items shown at once
CLOTHES = ("Wardrobe", "Accessory")


class StudioPage(QWidget):
    PAGE = 3                                # its number in the main window
    TITLE, FOLDER = "Design Studio", design.FOLDER
    SAY = ("Pick a piece of clothing. Then draw your own design or add pictures and text, put them anywhere on the item, "
           "and look at it from all sides before you send it to DAZ Studio.")
    MINE = "Only my designs", "Designs you saved, to go on with", "You have no saved designs yet."
    LOST = "The design on %s is not saved. Go on without it?"

    def offered(self, row) -> bool:
        """Belongs in the list before anything is typed."""
        return True

    def can(self, row) -> bool:
        from .designer import can_design
        return can_design(row)

    def start(self, row=None) -> None:
        self.win.open_designer(row)

    def __init__(self, win):
        super().__init__(win)
        self.win, self.dlg = win, None
        self._turn, self._rows = 0, []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        pick = QWidget()
        v = QVBoxLayout(pick)
        v.setContentsMargins(16, 12, 16, 12)
        title = QLabel(self.TITLE)
        title.setStyleSheet("font-size:18px; font-weight:600")
        v.addWidget(title)
        say = QLabel(self.SAY)
        say.setWordWrap(True)
        say.setStyleSheet("color:#a8adb5")
        v.addWidget(say)
        row = QHBoxLayout()
        self.find = QLineEdit(placeholderText="Find clothing in your library: shirt, hoodie, cap...")
        self.find.setClearButtonEnabled(True)
        self.this = QPushButton()
        self.mine = QPushButton(self.MINE[0], checkable=True)
        self.mine.setToolTip(self.MINE[1])
        row.addWidget(self.find, 1)
        row.addWidget(self.mine)
        row.addWidget(self.this)
        v.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(140, 140))
        self.list.setGridSize(QSize(160, 190))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        v.addWidget(self.list, 1)
        self.note = QLabel("")
        self.note.setStyleSheet("color:#8a8f98")
        v.addWidget(self.note)
        self.stack.addWidget(pick)
        self.wait = QTimer(self, singleShot=True, interval=300, timeout=self.fill)
        self.find.textChanged.connect(lambda _t: self.wait.start())
        self.mine.toggled.connect(lambda _c: self.fill())
        self.this.clicked.connect(lambda: self.start())
        self.list.itemActivated.connect(self._open)
        self.list.itemClicked.connect(self._open)

    # ------------------------------------------------------------ picking an item
    def entered(self) -> None:
        if self.dlg is None:
            self.fill()

    def fill(self) -> None:
        cur, can, offered = self.win.current, self.can, self.offered
        self.this.setVisible(can(cur))
        if can(cur):
            self.this.setText("Use %s" % (cur.name if len(cur.name) < 34 else cur.name[:32] + "\u2026"))
        self._turn += 1
        turn, text, mine = self._turn, self.find.text().strip(), self.mine.isChecked()
        self.note.setText("Looking\u2026")

        def look(_t):
            index = Index(config.DB_PATH)
            try:
                got, seen = [], set()
                kinds = [None] if text or mine else [k for k in CLOTHES if k in index_kinds(index)] or [None]
                for k in kinds:
                    for r in index.search(text, types=["daz"], subtype=k, sort="newest", lazy=True):
                        own = os.sep + self.FOLDER + os.sep in r.dir + os.sep
                        if r.id in seen or not can(r) or not (text or mine or offered(r)) or own != mine or (r.subtype == "Material Preset" and not own):
                            continue
                        seen.add(r.id)
                        got.append(r)
                        if len(got) >= MANY:
                            return got
                return got
            finally:
                index.conn.close()

        def done(res):
            if turn != self._turn:
                return
            if isinstance(res, Exception):
                applog.log("design studio: %r" % res)
                res = []
            self._rows = res
            self.list.clear()
            for r in res:
                it = QListWidgetItem(r.name)
                it.setToolTip(r.primary_path)
                it.setSizeHint(QSize(156, 186))
                self.list.addItem(it)
            self.note.setText("" if len(res) < MANY and res else "The first %d are shown. Type a name to find others." % MANY if res else
                              self.MINE[2] if mine and not text else "Nothing found.")
            self._pictures(turn)
        self._run(look, done)

    def _pictures(self, turn: int, at: int = 0) -> None:
        rows = self._rows[at:at + 8]
        if not rows or turn != self._turn:
            return

        def make(_t):
            out = []
            for r in rows:
                try:
                    out.append(thumbs.make_thumbnail(r, config.THUMB_DIR, 256))
                except Exception:           # an item without a picture is still listed
                    out.append("")
            return out

        def done(res):
            if turn != self._turn or isinstance(res, Exception):
                return
            for i, p in enumerate(res):
                if p and self.list.item(at + i):
                    self.list.item(at + i).setIcon(QIcon(p))
            self._pictures(turn, at + 8)
        self._run(make, done)

    def _run(self, fn, done) -> None:
        t = _Task(fn)
        self._tasks = [x for x in getattr(self, "_tasks", []) if x[1]] + [[t, True]]
        mine = self._tasks[-1]

        def end(res):
            mine[1] = False
            done(res)
        t.sig.done.connect(end)
        QThreadPool.globalInstance().start(t)

    def _open(self, item) -> None:
        i = self.list.row(item)
        if self.dlg is None and 0 <= i < len(self._rows):
            self.start(self._rows[i])

    # ------------------------------------------------------------ the item that is worked on
    def put(self, dlg: QDialog) -> None:
        """Shows the studio of an item in this tab, in place of the one before."""
        self.close_design()
        dlg.setWindowFlags(Qt.Widget)
        self.dlg = dlg
        page = self.page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(6, 4, 6, 0)
        v.setSpacing(2)
        row = QHBoxLayout()
        back = QPushButton("\u2039 Other item")
        back.setToolTip("Closes this and lets you pick another item")
        back.clicked.connect(dlg.reject)
        name = QLabel("<b>%s</b>" % dlg.title.replace("&", "&amp;").replace("<", "&lt;"))
        self.shown = QLabel("")
        self.shown.linkActivated.connect(lambda _h: self._show_saved())
        row.addWidget(back)
        row.addSpacing(8)
        row.addWidget(name)
        row.addStretch(1)
        row.addWidget(self.shown)
        v.addLayout(row)
        v.addWidget(dlg, 1)
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        dlg.finished.connect(lambda _r: self._gone(dlg))
        dlg.saved.connect(lambda _p, _s: self.shown.setText('Saved. <a href="show" style="color:#8ab4f8">Show it in the library</a>'))
        dlg.show()
        self.win.show_page(self.PAGE)

    def _show_saved(self) -> None:
        from . import itempage
        item, new = getattr(self.dlg, "found", None) or (None, None)
        if item is None:
            self.dlg.status.setText("The library is still being read. Try again in a moment.")
            return
        self.win.show_page(0)
        itempage.open_item(self.win, item, select=new)

    def _gone(self, dlg) -> None:
        if self.dlg is dlg:
            self.dlg = None
            self.stack.setCurrentIndex(0)
            self.stack.removeWidget(self.page)
            self.page.deleteLater()
            self.fill()

    def unsaved(self) -> bool:
        return self.dlg is not None and self.dlg.unsaved()

    def may_leave(self) -> bool:
        """Asks when there is a design that would be lost."""
        return not self.unsaved() or QMessageBox.question(
            self, self.TITLE, self.LOST % self.dlg.title) == QMessageBox.Yes

    def close_design(self) -> None:
        """Without asking."""
        if self.dlg is not None:
            self.dlg._kept = True
            self.dlg.reject()


def index_kinds(index) -> set:
    return {r[0] for r in index.conn.execute("SELECT DISTINCT subtype FROM assets WHERE type = 'daz'")}
