"""Which model the clothes are shown on in the Tailor and Design tabs. Each Genesis figure has its own."""
from __future__ import annotations

import os

from PySide6.QtCore import QThreadPool, Signal
from PySide6.QtWidgets import QFileDialog, QMenu, QToolButton

from .. import applog, config, design, meshview, wearer
from .tools import _Task

PLAIN = "plain"
# characters that come with the figures, for a figure the user chose none for
USUAL = {"Genesis 9": ("/People/Genesis 9/Genesis 9.duf",),
         "Genesis 8 Female": ("/People/Genesis 8 Female/Genesis 8 Basic Female.duf", "/People/Genesis 8 Female/Genesis 8 Female.duf"),
         "Genesis 8 Male": ("/People/Genesis 8 Male/Genesis 8 Basic Male.duf", "/People/Genesis 8 Male/Genesis 8 Male.duf"),
         "Genesis 8.1 Female": ("/People/Genesis 8 Female/Genesis 8.1 Basic Female.duf", "/People/Genesis 8 Female/Genesis 8.1 Female.duf"),
         "Genesis 8.1 Male": ("/People/Genesis 8 Male/Genesis 8.1 Basic Male.duf", "/People/Genesis 8 Male/Genesis 8.1 Male.duf"),
         "Genesis 3 Female": ("/People/Genesis 3 Female/Genesis 3 Female.duf",), "Genesis 3 Male": ("/People/Genesis 3 Male/Genesis 3 Male.duf",)}


def chosen(settings: dict, figure: str, roots) -> str:
    """The file of the model, "" for the plain figure."""
    p = (settings.get("models") or {}).get(figure)
    if p == PLAIN:
        return ""
    if p and os.path.isfile(p):
        return p
    return next((x for u in USUAL.get(figure, ()) if (x := meshview.find(u, roots))), "")


def name_of(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


class ModelButton(QToolButton):
    """Shows who wears the clothes, and lets one choose."""
    changed = Signal(object)        # the Wearer, or None for the plain figure
    says = Signal(str)

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings, self.figure, self.roots, self.w, self.path = settings, "", [], None, ""
        self.setPopupMode(QToolButton.InstantPopup)
        self.setMenu(QMenu(self))
        self.menu().aboutToShow.connect(self._fill)
        self.setToolTip("Who wears the clothes. You can take any of your own characters")
        self._name("")
        self._task = None

    def _name(self, text) -> None:
        self.setText("Model: %s" % (text or "plain"))

    def show_for(self, figure: str, roots) -> None:
        """The garment is made for this figure: its model comes by itself."""
        roots = list(roots)
        if figure == self.figure and roots == self.roots and (self.w is not None or not self.path):
            self.changed.emit(self.w)
            return
        self.figure, self.roots = figure, roots
        self._load(chosen(self.settings, figure, roots) if figure else "")

    def _load(self, path: str, by_hand=False) -> None:
        self.path = path
        if not path:
            self.w = None
            self._name("")
            self.changed.emit(None)
            return
        self._name("%s\u2026" % name_of(path))
        figure, roots = self.figure, self.roots
        self.says.emit("Getting %s ready. The first time takes up to a minute\u2026" % name_of(path))

        def work(_t):
            w = wearer.load(path, roots)
            if w.figure != figure:
                raise design.CantDo("%s is a %s character. These clothes are made for %s." % (name_of(path), w.figure, figure))
            return w
        t = self._task = _Task(work)

        def done(res):
            if t is not self._task:                             # another one was chosen meanwhile
                return
            self._task = None
            if isinstance(res, Exception):
                applog.log("model %s: %r" % (path, res))
                self.path = ""
                self.w = None
                self._name("")
                self.says.emit(str(res) if isinstance(res, design.CantDo) else "%s can't be shown: %s" % (name_of(path), res))
            else:
                self.w = res
                self._name(name_of(path))
                self.says.emit("")
                if by_hand:
                    self._keep(path)
            self.changed.emit(self.w)
        t.sig.done.connect(done)
        QThreadPool.globalInstance().start(t)

    def _keep(self, what: str) -> None:
        self.settings["models"] = {**(self.settings.get("models") or {}), self.figure: what}
        if what != PLAIN:
            old = [p for p in self.settings.get("models_known") or [] if p != what]
            self.settings["models_known"] = [what] + old[:7]
        config.save(self.settings)

    def _fill(self) -> None:
        m = self.menu()
        m.clear()
        known = [p for p in dict.fromkeys([self.path, *(self.settings.get("models_known") or []), *(self.settings.get("models") or {}).values()])
                 if p and p != PLAIN]
        for p in known:
            a = m.addAction(name_of(p), lambda p=p: self._load(p, True))
            a.setToolTip(p)
            a.setCheckable(True)
            a.setChecked(p == self.path)
        a = m.addAction("Plain figure", self.plain)
        a.setCheckable(True)
        a.setChecked(not self.path)
        m.addSeparator()
        m.addAction("Choose a character\u2026", self.choose).setEnabled(bool(self.figure))

    def plain(self) -> None:
        self._task = None
        self._keep(PLAIN)
        self._load("")

    def choose(self) -> None:
        start = os.path.dirname(self.path) if self.path else next((d for r in self.roots if os.path.isdir(d := os.path.join(r, "People"))), "")
        p, _f = QFileDialog.getOpenFileName(self, "Choose a character for %s" % self.figure, start, "DAZ characters and scenes (*.duf)")
        if p:
            self._load(os.path.normpath(p), True)
