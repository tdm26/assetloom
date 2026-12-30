"""Which model the clothes are shown on in the Tailor and Design tabs. Each Genesis figure has its own."""
from __future__ import annotations

import copy
import os

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)
from shiboken6 import isValid

from .. import applog, config, design, meshview, refit, wearer
from ..upgrade_item import _same
from .tools import _Task

TO_BLENDER = ("Puts it on the character in the Blender scene. When there is none, the character chosen here is sent along, with "
              "its bones, skin and body shapes. Needs the AssetLoom add-on and Diffeomorphic in Blender")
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
    p = next((x for f, x in (settings.get("models") or {}).items() if f != figure and _same(f, figure)), "")
    if p and p != PLAIN and os.path.isfile(p):      # who wears Genesis 8 clothes also wears those for 8.1
        return p
    return next((x for u in USUAL.get(figure, ()) if (x := meshview.find(u, roots))), "")


def name_of(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def keep(settings: dict, figure: str, what: str) -> None:
    """Who wears the clothes for this figure from now on"""
    settings["models"] = {**(settings.get("models") or {}), figure: what}
    if what != PLAIN:
        old = [p for p in settings.get("models_known") or [] if p != what]
        settings["models_known"] = [what] + old[:7]
    config.save(settings)


class _Another(Exception):
    """The character is of another figure than the clothes."""

    def __init__(self, figure):
        super().__init__(figure)
        self.figure = figure


class Fitting(QObject):
    """Gets clothing for another figure, with the Upgrade tool: the new item, or the one that was made before."""
    says = Signal(str)
    done = Signal(object)           # the file, or what went wrong

    def __init__(self, item: str, figure: str, roots, parent=None):
        super().__init__(parent)
        self.item, self.figure, self.roots = item, figure, list(roots)
        self.helper, self._over = None, False

    def start(self) -> None:
        try:
            path, ready = refit.start_from(self.item, self.figure)
        except (design.CantDo, OSError) as e:
            self._end(e if isinstance(e, design.CantDo) else design.CantDo(str(e)))
            return
        if ready:
            self._end(path)
            return
        from .upgrade import _Helper
        self.helper = _Helper(self)
        self.helper.said.connect(self._said)
        self.helper.gone.connect(lambda: self._end(design.CantDo("AssetLoom's helper stopped while it worked on this. Try again.")))
        if not self.helper.ask(do="make", n=0, item=path, to=self.figure, roots=self.roots):
            self._end(design.CantDo("AssetLoom's helper could not be started. Try again."))

    def _said(self, d: dict) -> None:
        if "text" in d:
            self.says.emit(d["text"])
        elif d.get("done"):
            self._end(d["done"])
        elif "failed" in d or "stopped" in d:
            self._end(design.CantDo(d.get("failed") or d["stopped"]))

    def _end(self, what) -> None:
        if not self._over:
            self._over = True
            self.close()
            self.done.emit(what)

    def close(self) -> None:
        self._over = True
        if self.helper is not None:
            self.helper.close()


def put_in_list(win, path: str, then=lambda row: None) -> None:
    """A new item shows up in the library."""
    from .upgrade import _folders
    lib = win.index.library_for_path(path)

    def found():
        r = win.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
        return win.index.get(r[0]) if r else None
    if lib is None or found() is not None:
        then(found())
        return

    def listed():
        row = found()
        if row is None:
            applog.log("the scan did not list %s" % path)
        then(row)
    win.rescan(only=lib["id"], then=listed, quick=_folders(lib["path"], os.path.dirname(path)))


GROUPS = {"cloth": "Clothes and shoes", "thing": "Accessories", "part": "Accessories"}
ITS_OWN = {"hair": "Hair", "lashes": "Eyelashes and brows", "eyes": "Eyes", "mouth": "Mouth and teeth"}


def hidden_parts(settings: dict, path: str) -> set:
    """The parts of a character that the user switched off."""
    key = os.path.normcase(os.path.abspath(path))
    return set((settings.get("model_parts_hidden") or {}).get(key) or ())


class PartsDialog(QDialog):
    """Switches off single things the model wears, or its hair. The body always stays."""

    def __init__(self, w: wearer.Wearer, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Character parts")
        self.setMinimumSize(420, 460)
        lay = QVBoxLayout(self)
        t = QLabel("Choose what is shown on %s in the Tailor and Design tabs. It is remembered for this character, and its file "
                   "is not changed." % (w.name or "the model"))
        t.setWordWrap(True)
        lay.addWidget(t)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        lay.addWidget(self.tree, 1)
        self.items, tops = {}, {}

        def under(title):
            if title not in tops:
                tops[title] = top = QTreeWidgetItem(self.tree, [title])
                top.setFlags(top.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
            return tops[title]
        for t in w.things:
            if t.name == "body":
                continue
            if t.name.startswith(wearer.WORN):
                kind, _, name = t.name[len(wearer.WORN):].partition(" ")
                top = under(GROUPS.get(kind, "Accessories"))
            else:
                name, top = ITS_OWN.get(t.name, t.name.capitalize()), under("Character")
            it = self.items[t.name] = QTreeWidgetItem(top, [name])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked if t.name in w.hidden else Qt.Checked)
        self.tree.expandAll()
        row = QHBoxLayout()
        for text, state in (("Show all", Qt.Checked), ("Hide all", Qt.Unchecked)):
            b = QPushButton(text, autoDefault=False)
            b.clicked.connect(lambda _c=False, s=state: [i.setCheckState(0, s) for i in self.items.values()])
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        ok = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        lay.addWidget(ok)

    def hidden(self) -> set:
        return {n for n, i in self.items.items() if i.checkState(0) == Qt.Unchecked}


class ModelButton(QToolButton):
    """Shows who wears the clothes, and lets one choose."""
    another = Signal(str, str)      # a character of another figure was chosen: its file, its figure
    changed = Signal(object)        # the Wearer, or None for the plain figure
    says = Signal(str)

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings, self.figure, self.roots, self.w, self.path = settings, "", [], None, ""
        self.setPopupMode(QToolButton.InstantPopup)
        self.setMenu(QMenu(self))
        self.menu().aboutToShow.connect(self._fill)
        self.setToolTip("Who wears the clothes. You can take any of your own characters. For one of another Genesis figure the clothes are "
                        "converted: a new item, the original stays as it is")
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
        before = self.path, self.w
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
            if _same(w.figure, figure):             # Genesis 8 and 8.1: the same body, point for point
                w = copy.copy(w)
                w.figure = figure
            if w.figure != figure and by_hand:
                raise _Another(w.figure)
            if w.figure != figure:
                raise design.CantDo("%s is a %s character. These clothes are made for %s." % (name_of(path), w.figure, figure))
            return w
        t = self._task = _Task(work)

        def done(res):
            if not isValid(self) or t is not self._task:        # the item was closed, or another one was chosen meanwhile
                return
            self._task = None
            if isinstance(res, _Another):
                self.path, self.w = before
                self._name(name_of(self.path) if self.path else "")
                self.another.emit(path, res.figure)
                return
            if isinstance(res, Exception) and by_hand and before[1] is not None:       # the one before stays
                applog.log("model %s: %r" % (path, res))
                self.path, self.w = before
                self._name(name_of(self.path))
                self.says.emit(str(res) if isinstance(res, design.CantDo) else "%s can't be shown: %s" % (name_of(path), res))
                return
            if isinstance(res, Exception):
                applog.log("model %s: %r" % (path, res))
                self.path = ""
                self.w = None
                self._name("")
                self.says.emit(str(res) if isinstance(res, design.CantDo) else "%s can't be shown: %s" % (name_of(path), res))
            else:
                self.w = res
                res.hide(hidden_parts(self.settings, path))
                self._name(name_of(path))
                self.says.emit("")
                if by_hand:
                    self._keep(path)
            self.changed.emit(self.w)
        t.sig.done.connect(done)
        QThreadPool.globalInstance().start(t)

    def _keep(self, what: str) -> None:
        keep(self.settings, self.figure, what)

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
        m.addAction("Character parts\u2026", self.parts).setEnabled(self.w is not None and len(self.w.things) > 1)
        m.addAction("Choose a character\u2026", self.choose).setEnabled(bool(self.figure))

    def parts(self) -> None:
        """Which of its things the model shows."""
        w, path = self.w, self.path
        if w is None:
            return
        d = PartsDialog(w, self)
        if d.exec() == QDialog.Accepted and self.w is w:
            w.hide(d.hidden())
            have = dict(self.settings.get("model_parts_hidden") or {})
            have[os.path.normcase(os.path.abspath(path))] = sorted(w.hidden)
            self.settings["model_parts_hidden"] = have
            config.save(self.settings)
            self.changed.emit(w)

    def plain(self) -> None:
        self._task = None
        self._keep(PLAIN)
        self._load("")

    def choose(self) -> None:
        start = os.path.dirname(self.path) if self.path else next((d for r in self.roots if os.path.isdir(d := os.path.join(r, "People"))), "")
        p, _f = QFileDialog.getOpenFileName(self, "Choose a character", start, "DAZ characters and scenes (*.duf)")
        if p:
            self._load(os.path.normpath(p), True)
