"""The Upgrade tab of the main window: pick items that were made for one Genesis model and make them work on another one.

The work is done by a helper process (upgrade_item.py), so the window stays smooth and an item can be stopped."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import applog, bridge
from ..upgrade import FIGURES
from ..upgrade_save import FOLDER
from .studio import StudioPage

SKIN_STYLES = ("Material Preset", "Layered Image")
LEFT_OUT = ("Shader Preset", "Properties Preset", "Visibility Preset", "UV Set", "Morph", "Render Settings", "Camera", "Light", "Script",
            "Simulation", "dForce", "Support", "Scene", "Prop", "Environment", "Preset", "Figure")
SHOWN = (("Everything", ()), ("Clothing", ("Wardrobe",)), ("Hair", ("Hair",)), ("Accessories", ("Accessory",)), ("Anatomy", ("Anatomy",)),
         ("Characters", ("Character",)), ("Skins and make-up", SKIN_STYLES), ("Shapes", ("Shape Preset",)), ("Poses", ("Pose", "Animation")),
         ("Expressions", ("Expression",)))
_PEOPLE = re.compile(r"[\\/]people[\\/]genesis", re.I)
_ITEMS = re.compile(r"[\\/](clothing|wardrobe|hair|accessories|props|outfits?|shoes|footwear)[\\/]", re.I)
MANY = 200                              # items at once: more would take a day


def can_upgrade(row) -> bool:
    """Something that is made for a Genesis model. What exactly is seen when its file is read."""
    if row is None or row.type != "daz" or not row.primary_path.lower().endswith(".duf") or row.subtype in LEFT_OUT:
        return False
    if row.subtype in SKIN_STYLES:          # a style of clothing goes with the clothing
        return bool(_PEOPLE.search(row.primary_path)) and not _ITEMS.search(row.primary_path)
    return bool(_PEOPLE.search(row.primary_path)) or row.subtype in ("Wardrobe", "Hair", "Accessory", "Anatomy", "Character")


# ------------------------------------------------------------------ the helper
class _Helper(QObject):
    """The process that reads and makes the items."""
    said = Signal(dict)
    gone = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc, self._closed = None, False

    def ask(self, **job) -> bool:
        if self.proc is None or self.proc.poll() is not None:
            flags = 0x08000000 | 0x00004000 if sys.platform.startswith("win") else 0        # no window, low priority
            try:
                self.proc = subprocess.Popen(
                    [sys.executable, "-m", "assetloom.upgrade_item"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=flags,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                    cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            except OSError as e:
                applog.log("upgrade: no helper: %r" % e)
                return False
            threading.Thread(target=self._hear, args=(self.proc,), daemon=True).start()
            threading.Thread(target=self._errors, args=(self.proc,), daemon=True).start()
        return self._write(job)

    def _write(self, job) -> bool:
        try:
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError, AttributeError):
            return False

    def stop(self) -> None:
        self._write({"do": "stop"})

    def _emit(self, signal, *a) -> None:
        if not self._closed:
            try:
                signal.emit(*a)
            except RuntimeError:            # the window is gone
                pass

    def _hear(self, proc) -> None:
        for line in proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            self._emit(self.said, d)
        self._emit(self.gone)

    @staticmethod
    def _errors(proc) -> None:
        text = proc.stderr.read()
        if text.strip():
            applog.log("upgrade: " + text.strip()[-1500:])

    def close(self) -> None:
        """It leaves by itself after what it is doing, and takes back a half-made item."""
        self._closed = True
        try:
            if self.proc is not None:
                self.proc.stdin.close()
        except (OSError, ValueError):
            pass


class _Picture(QLabel):
    """A picture that fits its place."""

    def __init__(self, text=""):
        super().__init__(text)
        self.pic = None
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(200, 160)
        self.setWordWrap(True)
        self.setStyleSheet("background:#26282c; color:#8a8f98; border-radius:6px; padding:4px")

    def put(self, path="", text="") -> None:
        self.pic = QPixmap(path) if path else None
        self.setText(text)
        self.fit()

    def fit(self) -> None:
        if self.pic and not self.pic.isNull():
            self.setPixmap(self.pic.scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            pm = self.pixmap()
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            self.setPixmap(pm)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()


# ------------------------------------------------------------------ the items that are worked on
KIND_WORDS = {"wear": "Worn item", "pose": "Pose", "expression": "Expression", "shape": "Shape", "character": "Character", "skin": "Skin or make-up"}
WHAT = {"wear": "It is fitted to the other body, bends with it and keeps its look, its materials and its own dials.",
        "pose": "The body stands, sits or lies the same way on the other model.",
        "expression": "The face does the same on the other model, with one new dial.",
        "shape": "The shape becomes a new dial of the other model.",
        "character": "The other model gets this character's face, body and skin.",
        "skin": "New pictures are made that fit the other model."}


class UpgradeDialog(QDialog):
    saved = Signal(str, bool)
    made = Signal(list, bool)           # the new files, and should they go to DAZ Studio

    def __init__(self, rows, roots, settings: dict, parent=None):
        super().__init__(parent)
        self.rows, self.roots, self.settings = list(rows), list(roots), settings
        self.title = rows[0].name if len(rows) == 1 else "%d items" % len(rows)
        self.setWindowTitle("Upgrade")
        self.found = self._kept = None
        self.plans, self.state, self.new = {}, {}, {}      # {number of the item: ...}
        self.busy, self._send, self._left = False, False, set()
        self.tmp = tempfile.TemporaryDirectory(prefix="assetloom-upgrade-", ignore_cleanup_errors=True)
        self.helper = _Helper(self)
        self.helper.said.connect(self._said)
        self.helper.gone.connect(self._lost)
        self._build()
        one = len(self.rows) == 1
        for n, r in enumerate(self.rows):
            if not self.helper.ask(do="look", n=n, item=r.primary_path, roots=self.roots, picture=self._pic(n, "a") if one else ""):
                self.status.setText("AssetLoom could not start its helper. Restart AssetLoom and try again.")
                break
        else:
            self.status.setText("Reading\u2026")

    def _pic(self, n, which) -> str:
        return os.path.join(self.tmp.name, "%d%s.png" % (n, which))

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 6)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        lay.addWidget(self.about)
        row = QHBoxLayout()
        row.addWidget(QLabel("Make it work on" if len(self.rows) == 1 else "Make them work on"))
        self.to = QComboBox()
        self.to.setMinimumWidth(190)
        self.to.currentTextChanged.connect(self._picked)
        row.addWidget(self.to)
        self.go = QPushButton("Upgrade")
        self.go.setToolTip("Makes a new item for this model. The item you have stays as it is.")
        self.go.clicked.connect(lambda: self.start(False))
        self.go_send = QPushButton("Upgrade and send to DAZ Studio")
        self.go_send.clicked.connect(lambda: self.start(True))
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self._stop)
        for b in (self.go, self.go_send, self.stop):
            b.setAutoDefault(False)
            row.addWidget(b)
        self.go.setStyleSheet("QPushButton:enabled{background:#b5651d; color:white; font-weight:600; padding:5px 16px}")
        row.addStretch(1)
        lay.addLayout(row)
        self.table = None
        if len(self.rows) == 1:
            pics = QHBoxLayout()
            self.before, self.after = _Picture("Reading\u2026"), _Picture("")
            for head, pic in (("before_t", self.before), ("after_t", self.after)):
                v, t = QVBoxLayout(), QLabel("")
                t.setStyleSheet("color:#a8adb5; font-weight:600")
                setattr(self, head, t)
                v.addWidget(t)
                v.addWidget(pic, 1)
                pics.addLayout(v, 1)
            self.before_t.setText("Now")
            lay.addLayout(pics, 1)
        else:
            t = self.table = QTableWidget(len(self.rows), 4)
            t.setHorizontalHeaderLabels(["Item", "What it is", "Made for", "What happens"])
            t.verticalHeader().hide()
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectRows)
            t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
            t.setColumnWidth(1, 120)
            t.setColumnWidth(2, 140)
            for n, r in enumerate(self.rows):
                for c, text in enumerate((r.name, "", "", "Reading\u2026")):
                    it = QTableWidgetItem(text)
                    it.setToolTip(r.primary_path if c == 0 else text)
                    t.setItem(n, c, it)
            lay.addWidget(t, 1)
        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet("color:#d9b36b")
        self.notes.hide()
        lay.addWidget(self.notes)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#a8adb5")
        lay.addWidget(self.status)
        self._buttons()

    # ------------------------------------------------------------ what the helper says
    def _cell(self, n, col, text, color="") -> None:
        if self.table is None:
            return
        it = self.table.item(n, col)
        it.setText(text)
        it.setToolTip(text)
        if color:
            it.setForeground(QColor(color))

    def _said(self, d: dict) -> None:
        n = d.get("n")
        if n is None or not 0 <= n < len(self.rows):
            return
        one = self.table is None
        if "plan" in d:
            self.plans[n] = d["plan"]
            self._cell(n, 1, KIND_WORDS.get(d["plan"]["kind"], "Nothing to do"))
            self._cell(n, 2, d["plan"]["source"])
            self._cell(n, 3, "" if d["plan"]["kind"] else d["plan"]["text"], "" if d["plan"]["kind"] else "#8a8f98")
            if one:
                self._tell_plan(d["plan"])
            if len(self.plans) + len([k for k in self.state if k not in self.plans]) >= len(self.rows):
                self._targets()
        elif "before" in d:
            if one:
                self.before.put(d["before"], "" if d["before"] else "There is no picture of this one. It can still be upgraded.")
                if not self.busy:
                    self.status.setText("")
        elif "after" in d:
            if one:
                self.after.put(d["after"], "" if d["after"] else "There is no picture of the new one.")
                self.status.setText(self._done_text())
        elif "done" in d:
            self.new[n], self.state[n] = d["done"], "done"
            self._cell(n, 3, "Done" + (". " + " ".join(d["notes"]) if d.get("notes") else ""), "#7c7")
            if one:
                self.notes.setText("\n".join(d.get("notes") or []))
                self.notes.setVisible(bool(d.get("notes")))
                self.after.put("", "Drawing it\u2026")
            self._one_less(n)
        elif "failed" in d or "stopped" in d:
            text = d.get("failed") or d["stopped"]
            self.state[n] = "stopped" if "stopped" in d else "failed"
            self._cell(n, 3, text, "#e07a6a")
            if n not in self.plans and not self.busy:
                self.plans[n] = {"kind": "", "source": "", "targets": [], "text": text}
                if one:
                    self._tell_plan(self.plans[n])
                if len(self.plans) >= len(self.rows):
                    self._targets()
            if one and self.busy:
                self.after.put("", text)
            self._one_less(n)
        elif "text" in d:
            if self.busy:
                self.status.setText(d["text"] + "\u2026" if one else "%s: %s\u2026" % (self.rows[n].name, d["text"]))
                self._cell(n, 3, d["text"] + "\u2026")

    def _tell_plan(self, p) -> None:
        if p["kind"]:
            self.about.setText("Made for <b>%s</b>. %s Your own item stays as it is." % (p["source"], WHAT[p["kind"]]))
            self.before_t.setText("Now, on %s" % p["source"])
        else:
            self.about.setText(p["text"])
            self.before.put("", "Nothing to upgrade here.")
            self.status.setText("")

    def _targets(self) -> None:
        """The models that something can be made for, the likeliest one chosen."""
        plans = [p for p in self.plans.values() if p["kind"]]
        can = [f for f in FIGURES if any(f in p["targets"] for p in plans)]
        want = self.settings.get("upgrade_to") or ""
        if want not in can or len(plans) == 1 and want not in plans[0]["targets"]:
            want = "Genesis 9" if "Genesis 9" in can else "Genesis 8 Female" if "Genesis 8 Female" in can else (can or [""])[0]
        self.to.blockSignals(True)
        self.to.clear()
        self.to.addItems(can)
        self.to.setCurrentIndex(max(0, self.to.findText(want)))
        self.to.blockSignals(False)
        if self.table is not None:
            none = len(self.rows) - len(plans)
            self.about.setText("%d of %d items can be upgraded.%s Your own items stay as they are." % (
                len(plans), len(self.rows), " The others say why not." if none else "") if plans else "None of these items needs an upgrade.")
            self.status.setText("")
        self._picked(self.to.currentText())

    def _picked(self, name: str) -> None:
        if self.table is None:
            self.after_t.setText("On %s" % name if name else "")
            if name and not self.busy:
                self.after.put("", "Press Upgrade to see it on %s." % name)
                self.notes.hide()
        else:
            for n, p in self.plans.items():
                if p["kind"]:
                    self._cell(n, 3, "Will be made for %s" % name if name in p["targets"] else "Works on %s as it is" % name, "#c8c8c8")
        self._buttons()

    def _buttons(self) -> None:
        on = bool(self.to.currentText()) and not self.busy
        self.to.setEnabled(on)
        self.go.setEnabled(on)
        self.go_send.setEnabled(on)
        self.stop.setVisible(self.busy)
        self.bar.setVisible(self.busy)

    # ------------------------------------------------------------ making them
    def start(self, send: bool) -> None:
        to = self.to.currentText()
        todo = [n for n, p in sorted(self.plans.items()) if p["kind"] and to in p["targets"]]
        if self.busy or not to:
            return
        if not todo:
            self.status.setText("There is nothing to upgrade: these work on %s as they are." % to)
            return
        self.settings["upgrade_to"] = to
        self.busy, self._send, self._left, self.found = True, send, set(todo), None
        self.new, self.state = {}, {}
        self.notes.hide()
        self.bar.setRange(0, 0 if len(todo) == 1 else len(todo))
        self.bar.setValue(0)
        if self.table is None:
            self.after.put("", "Working on it\u2026")
        self._buttons()
        for n in todo:
            self._cell(n, 3, "Waiting", "#8a8f98")
            if not self.helper.ask(do="make", n=n, item=self.rows[n].primary_path, to=to, roots=self.roots,
                                   picture=self._pic(n, "b") if self.table is None else ""):
                self._lost()
                return

    def _one_less(self, n) -> None:
        if not self.busy:
            return
        self._left.discard(n)
        self.bar.setValue(self.bar.maximum() - len(self._left))
        if self._left:
            return
        self.busy = False
        self._buttons()
        self.status.setText(self._done_text())
        paths = [self.new[k] for k in sorted(self.new)]
        if paths:
            self.saved.emit(paths[0], self._send)
            self.made.emit(paths, self._send)

    def _done_text(self) -> str:
        bad = sum(v == "failed" for v in self.state.values())
        n = len(self.new)
        if not n:
            return "Stopped. Nothing was changed." if "stopped" in self.state.values() else "This could not be done. Nothing was changed."
        text = "Done. The new item is in your library%s." % (", on the shelf of %s" % self.to.currentText()) if n == 1 and not bad else (
            "Done: %d new item%s in your library%s." % (n, "" if n == 1 else "s", ", %d could not be made" % bad if bad else ""))
        return text + (" It goes to DAZ Studio now." if self._send and n == 1 else " They go to DAZ Studio now." if self._send else "")

    def _stop(self) -> None:
        self.status.setText("Stopping\u2026")
        self.helper.stop()

    def _lost(self) -> None:
        """The helper ended by itself."""
        if self.busy:
            for n in list(self._left):
                self.state[n] = "failed"
                self._cell(n, 3, "AssetLoom's helper stopped while it worked on this.", "#e07a6a")
                self._one_less(n)
            if self.table is None:
                self.after.put("", "AssetLoom's helper stopped while it worked on this. Try again.")

    # ------------------------------------------------------------ closing
    def unsaved(self) -> bool:
        return self.busy

    def done(self, code):
        self.helper.close()
        super().done(code)

    def reject(self):
        if self.busy and not self._kept and QMessageBox.question(
                self, "Upgrade", "The upgrade is not done yet. Stop it?") != QMessageBox.Yes:
            return
        super().reject()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):      # Escape must not close the tab's page
            e.accept()
            return
        super().keyPressEvent(e)


def _folders(top: str, d: str) -> set:
    """The folder of the new item and those above it, up to the shelf of the model: they can all be new."""
    out, top = set(), os.path.normcase(os.path.normpath(top))
    while len(d) > 3 and os.path.normcase(os.path.normpath(d)) != top:
        if os.path.basename(d).lower() == "people":
            break
        out.add(d)
        d = os.path.dirname(d)
    return out


def open_upgrade(win, rows) -> UpgradeDialog:
    dlg = UpgradeDialog(rows, win.daz_library_roots(), win.settings, win)
    dlg.setAttribute(Qt.WA_DeleteOnClose)

    def made(paths, send):
        by: dict = {}
        for p in paths:
            lib = win.index.library_for_path(p)
            if lib is not None:
                by.setdefault(lib["id"], (lib["path"], []))[1].append(p)
        for i, (root, mine) in by.items():
            folders = set()
            for p in mine:
                folders |= _folders(root, os.path.dirname(p))

            def then(mine=mine):
                new = []
                for p in mine:
                    r = win.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(p),)).fetchone()
                    if r:
                        new.append(win.index.get(r[0]))
                    else:
                        applog.log("upgrade: the scan did not list %s" % p)
                if not new:
                    return
                try:
                    dlg.found = new[0], None
                except RuntimeError:            # closed meanwhile
                    pass
                if send:
                    win.send_rows(new, "daz")
            win.rescan(only=i, then=then, quick=folders)
    dlg.made.connect(made)
    win.upgrade.put(dlg)
    return dlg


# ------------------------------------------------------------------ the tab
class UpgradePage(StudioPage):
    PAGE = 5
    TITLE, FOLDER = "Upgrade for another Genesis model", FOLDER
    LIST, NAME = "", "Upgrade"
    SAY = ("Pick something you like that was made for an older or a newer Genesis model, and AssetLoom makes a new one that fits the model you use. "
           "This works for clothing, hair, accessories, anatomy, characters, skins, make-up, shapes, poses and expressions.")
    MINE = "Only my upgrades", "Items AssetLoom made for another model", "You have not upgraded anything yet."
    LOST = "The upgrade of %s is not done yet. Stop it?"

    def __init__(self, win):
        super().__init__(win)
        self.find.setPlaceholderText("Find an item in your library: dress, sneakers, ponytail, sitting pose...")
        self.add_btn.hide()
        self.off_btn.hide()
        row = QHBoxLayout()
        self.kind, self.fig = QComboBox(), QComboBox()
        for name, kinds in SHOWN:
            self.kind.addItem(name, kinds)
        self.fig.addItem("Any model", "")
        for f in ("Genesis 9", "Genesis 8", "Genesis 3", "Genesis 2", "Genesis"):
            self.fig.addItem(f if f != "Genesis" else "Genesis 1", f)
        self.several = QPushButton("Upgrade the selected items")
        self.several.setAutoDefault(False)
        self.several.clicked.connect(lambda: self.win.open_upgrade(self.selected()))
        hint = QLabel("Hold Ctrl or Shift to select several.")
        hint.setStyleSheet("color:#8a8f98")
        for w in (QLabel("Show"), self.kind, QLabel("made for"), self.fig):
            row.addWidget(w)
        row.addSpacing(10)
        row.addWidget(hint)
        row.addStretch(1)
        row.addWidget(self.several)
        self.several.hide()
        lay = self.stack.widget(0).layout()
        lay.insertLayout(lay.indexOf(self.how), row)
        self.kind.currentIndexChanged.connect(lambda _i: self.fill())
        self.fig.currentIndexChanged.connect(lambda _i: self.fill())
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self._selected)

    def can(self, row) -> bool:
        return can_upgrade(row)

    def openable(self, row) -> bool:
        return can_upgrade(row) and not self._own(row)

    def start(self, row=None) -> None:
        self.win.open_upgrade([row] if row is not None else None)

    def selected(self) -> list:
        return [self._rows[i.row()] for i in sorted(self.list.selectedIndexes(), key=lambda i: i.row()) if i.row() < len(self._rows)]

    def _selected(self) -> None:
        n = len(self.list.selectedIndexes())
        self.several.setVisible(n > 1)
        self.several.setText("Upgrade the %d selected items" % n)

    def _open(self, item) -> None:
        from PySide6.QtWidgets import QApplication
        if QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier) or len(self.list.selectedIndexes()) > 1:
            return
        i = self.list.row(item)
        if self.dlg is None and 0 <= i < len(self._rows):
            r = self._rows[i]
            if self._own(r):                # one that was made here: show it
                self._show(r)
            else:
                self.start(r)

    def _show(self, row) -> None:
        from . import itempage
        self.win.show_page(0)
        itempage.open_item(self.win, row)

    def fill(self, say: str = "") -> None:
        cur = self.win.current
        use = self.openable(cur)
        self.this.setVisible(use)
        if use:
            self.this.setText("Use %s" % (cur.name if len(cur.name) < 34 else cur.name[:32] + "\u2026"))
        text, mine = self.find.text().strip(), self.mine.isChecked()
        kinds, fig = tuple(self.kind.currentData() or ()), self.fig.currentData()
        key = text, mine, "", kinds, fig
        page = self._page_no if key == self._key_full else 0
        self._key, self._key_full = key[:3], key
        self._load(lambda index: self._look_for(index, text, mine, kinds, fig), page, say)

    _key_full = None

    def _look_for(self, index, text, mine, kinds, fig) -> list:
        from types import SimpleNamespace
        all_kinds = kinds or tuple(k for _n, ks in SHOWN for k in ks)
        rows = {}
        for i, sub, d, p, f in index.conn.execute(
                "SELECT id, subtype, dir, primary_path, json_extract(meta, '$.figure') FROM assets WHERE type = 'daz' "
                "AND primary_path LIKE '%%.duf' AND subtype IN (%s)" % ",".join("?" * len(all_kinds)), all_kinds):
            r = SimpleNamespace(id=i, type="daz", subtype=sub or "", dir=d, primary_path=p)
            if self._own(r) != mine or not can_upgrade(r):
                continue
            if fig and not _is_for(f, fig):
                continue
            rows[i] = True
        return [i for i in index.search(text, types=["daz"], sort="newest", lazy=True).ids if i in rows]

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        i = self.list.row(item) if item is not None else -1
        if not 0 <= i < len(self._rows):
            return
        rows = self.selected()
        r, m = self._rows[i], QMenu(self)
        if len(rows) > 1 and r in rows:
            m.addAction("Upgrade the %d selected items" % len(rows), lambda: self.win.open_upgrade(rows))
        elif not self._own(r):
            m.addAction("Upgrade", lambda: self.start(r))
        m.addAction("Show in the library", lambda: self._show(r))
        m.addAction("Show in Explorer", lambda: bridge.reveal(r.primary_path))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def put(self, dlg) -> None:
        super().put(dlg)
        self.shown.setText("")


def _is_for(figure, want: str) -> bool:
    f = re.match(r"Genesis\s*(\d?)", str(figure or ""), re.I)
    return bool(f) and f[1] == want.replace("Genesis", "").strip()

