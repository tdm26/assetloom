"""Make a copy of an item or scene with smaller pictures: choose the size, see what it saves."""
from __future__ import annotations

import base64
import io
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QRadioButton,
                               QVBoxLayout)

from .. import APP_NAME, applog, lighter, missing, texmem
from .workflow import _Window, plural

NEAR = {4096: "4K: hardly any difference, also close up", 2048: "2K: fine for a whole person or a room in the picture",
        1024: "1K: for things in the background"}


def _png(im) -> str:
    out = io.BytesIO()
    im.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def possible(row) -> bool:
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf")


class LighterDialog(_Window):
    def __init__(self, win, path: str):
        super().__init__(win, "Make a lighter copy", 560, 300)
        self.path, self.plan = path, None
        lay = QVBoxLayout(self)
        name = os.path.splitext(os.path.basename(path))[0]
        head = QLabel("<b></b>", wordWrap=True)
        head.setText("Makes a copy of \"%s\" with smaller pictures, so that it takes less graphics memory in a render. "
                     "The original stays as it is." % name)
        head.setTextFormat(Qt.PlainText)
        lay.addWidget(head)
        self.info = QLabel("Reading its pictures...", wordWrap=True)
        lay.addWidget(self.info)
        self.group = QButtonGroup(self)
        self.sizes = {}
        for size in lighter.SIZES:
            b = self.sizes[size] = QRadioButton(NEAR[size])
            b.hide()
            self.group.addButton(b, size)
            lay.addWidget(b)
        self.near, self.views = {}, QHBoxLayout()
        self.v_now, self.v_then = QLabel(), QLabel()
        for v in (self.v_now, self.v_then):
            v.setTextFormat(Qt.RichText)
            v.hide()
            self.views.addWidget(v)
        self.views.addStretch(1)
        lay.addLayout(self.views)
        self.group.idToggled.connect(lambda _i, on: on and self._show_near())
        self.note = QLabel("The copy is saved beside the original, its pictures in \"%s\" of your library. A color that you "
                           "put on it later brings its own pictures in full size." % lighter.FOLDER, wordWrap=True)
        self.note.setStyleSheet("color:#999")
        lay.addWidget(self.note)
        lay.addStretch(1)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_make = QPushButton("Make the copy")
        self.b_make.setEnabled(False)
        self.b_make.clicked.connect(self.make)
        self.b_close = QPushButton("Cancel")
        self.b_close.clicked.connect(self.close)
        row.addWidget(self.b_make)
        row.addWidget(self.b_close)
        lay.addLayout(row)
        roots = win.missing_roots()
        self.run(lambda _t: lighter.look(path, missing.Resolver(roots)), self._looked)

    def _looked(self, plan):
        if isinstance(plan, Exception):
            self._failed(plan)
            return
        self.plan = plan
        text = "Its pictures take %s of graphics memory now." % texmem.size_text(plan.now) if plan.now else ""
        if plan.kept:
            text += " %s as they are: they are missing, made of several layers, or of a kind that is not made smaller." % (
                "1 picture stays" if plan.kept == 1 else "%d pictures stay" % plan.kept)
        self.info.setText(text)
        for size, b in self.sizes.items():
            n = len(plan.larger(size))
            b.setVisible(bool(n))
            if n:
                b.setText("%s\n%s, instead of %s (%s smaller)" % (
                    NEAR[size], texmem.size_text(plan.after(size)), texmem.size_text(plan.now), plural(n, "picture")))
        there = [s for s, b in self.sizes.items() if not b.isHidden()]
        if not there:
            self.info.setText("Its pictures are small already: none is larger than 1024 pixels." if plan.now else
                              "This file has no pictures of its own that could be made smaller.")
            self.note.hide()
            return
        self.sizes[2048 if 2048 in there else there[-1]].setChecked(True)
        self.b_make.setEnabled(True)
        self.run(lambda _t: lighter.close_up(plan), self._close_up)

    def _close_up(self, near):
        if isinstance(near, Exception):              # the copy can be made without it
            applog.log("lighter copy, close-up: %r" % near)
            return
        self.near = near
        self._show_near()

    def _show_near(self):
        """A piece of one of its pictures now, and with the chosen size."""
        size = self.group.checkedId()
        for v, key, title in ((self.v_now, 0, "Close up now"), (self.v_then, size, "With %s" % lighter.SIZES.get(size, ""))):
            im = self.near.get(key) if size in self.near else None
            v.setVisible(im is not None)
            if im is not None:
                v.setText("%s<br><img src='data:image/png;base64,%s'>" % (title, _png(im)))
        if self.near:                               # room for the pieces, without making a larger window small
            self.layout().activate()
            self.resize(self.size().expandedTo(self.sizeHint()).expandedTo(self.layout().totalMinimumSize()))

    def make(self):
        size, plan, roots = self.group.checkedId(), self.plan, self.win.daz_library_roots()
        self.b_make.setEnabled(False)
        for b in self.sizes.values():
            b.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()

        def work(task):
            return lighter.make(plan, size, roots, lambda i, n: task.sig.progress.emit(i, n), lambda: task.stop)
        self.run(work, self._made, progress=self._progress)

    def _progress(self, i, n):
        self.bar.setRange(0, n)
        self.bar.setValue(i)

    def _failed(self, exc):
        self.bar.hide()
        if not isinstance(exc, lighter.CantDo):
            applog.log("lighter copy: %r" % exc)
        self.info.setText(str(exc))
        for b in self.sizes.values():
            b.setEnabled(True)
        self.b_make.setEnabled(self.plan is not None)

    def _made(self, path):
        if isinstance(path, Exception):
            self._failed(path)
            return
        applog.log("lighter copy: %s" % path)
        win, name = self.win, os.path.splitext(os.path.basename(path))[0]
        self.close()
        lib = win.index.library_for_path(path)
        if lib is None:
            QMessageBox.information(win, APP_NAME, "The lighter copy is saved:\n%s" % path)
            return

        def then():
            r = win.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
            if r:
                win.reveal_asset(r[0])
            win.statusBar().showMessage("\"%s\" is in your library, ready to send." % name, 15000)
        win.rescan(only=lib["id"], then=then, quick={os.path.dirname(path)})

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)
