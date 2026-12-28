"""The list "Try a pose" in the Tailor tab: a few poses of its own, and any pose of the library."""
from __future__ import annotations

import os
import random

from PySide6.QtCore import QThreadPool, Signal
from PySide6.QtWidgets import QComboBox, QFileDialog

from .. import applog, config, design, stance, suggest, tailor
from ..db import Index
from .tools import _Task

ANY, FILE = "Another pose from my library", "Choose a pose\u2026"
KNOWN = 5                       # so many of the library's poses stay in the list


def standing_in(win):
    """For PoseBox.standing: some poses of the window's library."""
    adult = "hide" if win.adult_combo.currentData() == "hide" else None

    def standing(figure):
        index = Index(config.DB_PATH)
        try:                                                    # thousands are found: only the files of those that are taken are opened
            return [r.primary_path for r in suggest.some_poses(index.search(suggest.POSES % figure, adult=adult), "", 40)]
        finally:
            index.conn.close()
    return standing


class PoseBox(QComboBox):
    changed = Signal()
    says = Signal(str)

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings, self.figure, self.roots = settings, "", []
        self.standing = lambda figure: []       # files of poses in which one stands or walks; asked beside the window
        self.setMaxVisibleItems(20)
        self.setMinimumContentsLength(14)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setToolTip("Try whether the clothing moves with the body. Only for looking: it is saved as it was made")
        self._last, self._task, self._pool = 0, None, {}
        self._fill()
        self.currentIndexChanged.connect(self._picked)

    @property
    def pose(self):
        """The name of one of tailor.POSES, or a stance.Stance."""
        return self.itemData(self._last) or "As it is"

    def show_for(self, figure: str, roots) -> None:
        if figure != self.figure:
            self.figure, self.roots = figure, list(roots)
            self._fill()

    def _fill(self, now=None) -> None:
        """``now``: a Stance that was just read"""
        old = now or self.pose if self.count() else "As it is"
        self.blockSignals(True)
        self.clear()
        for n in tailor.POSES:
            self.addItem(n, n)
        if self.figure:
            mine = [p for p in (self.settings.get("tailor_poses") or {}).get(self.figure, []) if os.path.isfile(p)]
            if mine:
                self.insertSeparator(self.count())
                for p in mine:
                    self.addItem(os.path.splitext(os.path.basename(p))[0], now if now is not None and now.path == p else p)
            self.insertSeparator(self.count())
            self.addItem(ANY, ANY)
            self.addItem(FILE, FILE)
        at = next((i for i in range(self.count()) if self.itemData(i) is old or isinstance(old, str) and self.itemData(i) == old), 0)
        self.setCurrentIndex(at)
        self._last = at
        self.blockSignals(False)

    def _picked(self, i: int) -> None:
        what = self.itemData(i)
        if what is None:
            return
        if isinstance(what, stance.Stance) or what in tailor.POSES:
            self._task = None                                   # one that is still being read comes too late
            self._last = i
            self.changed.emit()
            return
        self.blockSignals(True)                                 # it stays as it is until the pose is there
        self.setCurrentIndex(self._last)
        self.blockSignals(False)
        if what == FILE:
            self.choose()
        elif what == ANY:
            self.surprise()
        else:
            self.take(what)

    def choose(self) -> None:
        mine = (self.settings.get("tailor_poses") or {}).get(self.figure) or [""]
        start = os.path.dirname(mine[0]) or next((d for r in self.roots for d in (
            os.path.join(r, "People", self.figure, "Poses"), os.path.join(r, "People", self.figure)) if os.path.isdir(d)), "")
        p, _f = QFileDialog.getOpenFileName(self, "Choose a pose for %s" % self.figure, start, "DAZ poses (*.duf)")
        if p:
            self.take(os.path.normpath(p))

    def take(self, path: str) -> None:
        figure, roots = self.figure, self.roots
        self._run(lambda: stance.read(path, figure, roots))

    def surprise(self) -> None:
        figure, roots = self.figure, self.roots

        def one():
            if figure not in self._pool:
                self._pool[figure] = list(self.standing(figure))
            some = self._pool[figure]
            for p in random.sample(some, min(6, len(some))):
                try:
                    return stance.read(p, figure, roots)
                except (design.CantDo, OSError, ValueError, KeyError):
                    continue
            raise design.CantDo("No pose for %s was found in your library in which one stands or walks. Use \u201c%s\u201d for others." % (figure, FILE))
        self._run(one)

    def _run(self, fn) -> None:
        self.says.emit("Reading the pose\u2026")
        figure = self.figure
        t = self._task = _Task(lambda _t: fn())

        def done(res):
            if t is not self._task or figure != self.figure:
                return
            self._task = None
            if isinstance(res, Exception):
                if not isinstance(res, design.CantDo):
                    applog.log("pose: %r" % res)
                self.says.emit(str(res) if isinstance(res, design.CantDo) else "This pose can't be read: %s" % res)
                return
            known = dict(self.settings.get("tailor_poses") or {})
            known[figure] = [res.path] + [p for p in known.get(figure, []) if p != res.path][:KNOWN - 1]
            self.settings["tailor_poses"] = known
            config.save(self.settings)
            self._fill(res)
            self.says.emit("")
            self.changed.emit()
        t.sig.done.connect(done)
        QThreadPool.globalInstance().start(t)
