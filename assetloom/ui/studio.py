"""The Design tab of the main window: pick a piece of clothing, then the Design Studio (designer.py) for it."""
from __future__ import annotations

import json
import os

from types import SimpleNamespace

from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import applog, bases, bridge, config, design, thumbs
from ..db import Index
from .tools import _Task

MANY = 120                          # items on a page
CLOTHES = ("Wardrobe", "Accessory")


class StudioPage(QWidget):
    PAGE = 3                                # its number in the main window
    TITLE, FOLDER = "Design Studio", design.FOLDER
    SAY = ("Pick a piece of clothing. Then draw your own design or add pictures and text, put them anywhere on the item, "
           "and look at it from all sides before you send it to DAZ Studio.")
    MINE = "Only my designs", "Designs you saved, to go on with", "You have no saved designs yet."
    LOST = "The design on %s is not saved. Go on without it?"

    LIST, NAME = "in_design", "Design"      # its column in the database, and what the list is called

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
        self._ids, self._key, self._page_no = [], None, 0       # everything the list holds, what was asked for, the page
        self._edit, self._done = "", {}                         # "add" or "remove", and what was clicked: {id: True}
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
        self.add_btn = QPushButton("Add items...", checkable=True)
        self.add_btn.setToolTip("Shows what is not in this list, to put it in")
        self.off_btn = QPushButton("Remove items...", checkable=True)
        self.off_btn.setToolTip("Takes items out of this list. They stay in your library and on your drive.")
        for b in (self.mine, self.add_btn, self.off_btn):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addWidget(self.this)
        v.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(140, 140))
        self.list.setGridSize(QSize(160, 190))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.how = QLabel("")
        self.how.setWordWrap(True)
        self.how.setStyleSheet("color:#d9822b; font-weight:600")
        self.how.hide()
        v.addWidget(self.how)
        v.addWidget(self.list, 1)
        foot = QHBoxLayout()
        self.note = QLabel("")
        self.note.setStyleSheet("color:#8a8f98")
        self.note.linkActivated.connect(lambda _h: self._undo())
        foot.addWidget(self.note, 1)
        self.prev, self.next = QPushButton("\u2039 Previous"), QPushButton("Next \u203a")
        self.page_no = QSpinBox(minimum=1, prefix="Page ", keyboardTracking=False)
        self.page_no.setToolTip("Type a number to go to that page")
        for b in (self.prev, self.page_no, self.next):
            foot.addWidget(b)
        v.addLayout(foot)
        self.stack.addWidget(pick)
        self.wait = QTimer(self, singleShot=True, interval=300, timeout=self.fill)
        self.find.textChanged.connect(lambda _t: self.wait.start())
        self.mine.toggled.connect(lambda _c: self.fill())
        self.add_btn.clicked.connect(lambda on: self.edit("add" if on else ""))
        self.off_btn.clicked.connect(lambda on: self.edit("remove" if on else ""))
        self.prev.clicked.connect(lambda: self.go(self._page_no - 1))
        self.next.clicked.connect(lambda: self.go(self._page_no + 1))
        self.page_no.valueChanged.connect(lambda n: self.go(n - 1))
        self.this.clicked.connect(lambda: self.start())
        self.list.itemActivated.connect(lambda it: self._edit or self._open(it))
        self.list.itemClicked.connect(lambda it: self._toggle(it) if self._edit else self._open(it))
        self.list.customContextMenuRequested.connect(self._menu)

    # ------------------------------------------------------------ picking an item
    def entered(self) -> None:
        if self.dlg is None:
            self.fill()

    def usual(self, row, any_kind=False) -> bool:
        """In the list as long as the user says nothing else about it."""
        return bool((any_kind or row.subtype in CLOTHES) and row.subtype != "Material Preset" and self.can(row)
                    and not self._own(row) and self.offered(row))

    def _own(self, row) -> bool:
        return os.sep + self.FOLDER + os.sep in row.dir + os.sep

    def openable(self, row) -> bool:
        """Can be worked on here: what fits this tab, and what the user put in the list."""
        return row is not None and (self.can(row) or self.win.index.listed(self.LIST).get(row.id, False))

    def holds(self, *rows) -> bool:
        """Are all of these in the list?"""
        said = self.win.index.listed(self.LIST)
        return all(self.usual(r) if said.get(r.id) is None else said[r.id] for r in rows)

    def edit(self, how: str) -> None:
        """"add": shows what is not in the list, and a click puts it in. "remove": a click takes it out."""
        self._edit, self._done = how, {}
        self.add_btn.setChecked(how == "add")
        self.off_btn.setChecked(how == "remove")
        self.add_btn.setText("Done" if how == "add" else "Add items...")
        self.off_btn.setText("Done" if how == "remove" else "Remove items...")
        self.add_btn.setVisible(how != "remove")
        self.off_btn.setVisible(how != "add")
        self.mine.setVisible(how != "add")
        self.how.setVisible(bool(how))
        self.how.setText({"add": "These items are not in the %s list. Click one to put it in, and click it again to undo that. Items you "
                                 "removed come first." % self.NAME,
                          "remove": "Click an item to take it out of the %s list, and click it again to undo that. It stays in your library "
                                    "and on your drive." % self.NAME}.get(how, ""))
        self.fill()

    def fill(self, say: str = "") -> None:
        """Works out what the list holds, and shows the page the user is on."""
        self.wait.stop()                        # this is the search that was waiting
        cur = self.win.current
        use = not self._edit and self.openable(cur)
        self.this.setVisible(use)
        if use:
            self.this.setText("Use %s" % (cur.name if len(cur.name) < 34 else cur.name[:32] + "\u2026"))
        text, mine, how = self.find.text().strip(), self.mine.isChecked() and self._edit != "add", self._edit
        key = text, mine, how
        page, self._key = self._page_no if key == self._key else 0, key
        self._load(lambda index: self._look(index, text, mine, how), page, say)

    def _look(self, index, text: str, mine: bool, how: str) -> list:
        """The ids of everything in the list, the newest first."""
        said = index.listed(self.LIST)
        never = bases.NOT_LOADERS + bases.VARIATIONS        # most of a library: left out here, only what the user made or put in counts
        rows = {r[0]: SimpleNamespace(id=r[0], type="daz", subtype=r[1] or "", name=r[2], dir=r[3], primary_path=r[4],
                                      meta={"category": r[5], "smart": r[6]})
                for r in index.conn.execute(
                    "SELECT id, subtype, name, dir, primary_path, json_extract(meta, '$.category'), json_extract(meta, '$.smart') "
                    "FROM assets WHERE type = 'daz' AND primary_path LIKE '%%.duf' AND (COALESCE(subtype, '') NOT IN (%s) OR instr(dir, ?) "
                    "OR id IN (SELECT value FROM json_each(?)))" % ",".join("?" * len(never)),
                    (*never, self.FOLDER, json.dumps(list(said))))}
        any_kind = not any(r.subtype in CLOTHES for r in rows.values())
        first, rest = [], []
        for i in index.search(text, types=["daz"], sort="newest", lazy=True).ids:
            r, own = rows.get(i), said.get(i)
            if r is None:
                continue
            if how == "add":
                if own is False:
                    first.append(i)
                elif own is None and addable(r) and not self._own(r) and not self.usual(r, any_kind):
                    rest.append(i)
            elif own is False:
                continue
            elif mine:
                if self._own(r) and self.can(r):
                    rest.append(i)
            elif own or self.usual(r, any_kind) or (
                    text and self.can(r) and r.subtype != "Material Preset" and not self._own(r)):
                rest.append(i)
        return first + rest

    def go(self, page: int) -> None:
        """Another page of what is there."""
        if page != self._page_no and 0 <= page * MANY < len(self._ids):
            ids = self._ids
            self._load(lambda _index: ids, page)

    def _load(self, ids_of, page: int, say: str = "") -> None:
        self._turn += 1
        turn = self._turn
        self.note.setText("Looking\u2026")

        def look(_t):
            index = Index(config.DB_PATH)
            try:
                ids = ids_of(index)
                n = min(page, max(0, len(ids) - 1) // MANY)
                return ids, n, index.get_many(ids[n * MANY:(n + 1) * MANY])
            finally:
                index.conn.close()

        def done(res):
            if turn != self._turn:
                return
            if isinstance(res, Exception):
                applog.log("design studio: %r" % res)
                res = [], 0, []
            self._ids, self._page_no, self._rows = res
            self.list.clear()
            for r in self._rows:
                it = QListWidgetItem(r.name)
                it.setToolTip(r.primary_path)
                it.setSizeHint(QSize(156, 186))
                self.list.addItem(it)
                if r.id in self._done:
                    self._paint(it, r)
            self._foot(say)
            self._pictures(turn)
        self._run(look, done)

    def _foot(self, say: str = "") -> None:
        n, at = len(self._ids), self._page_no * MANY
        pages = max(1, -(-n // MANY))
        self.page_no.blockSignals(True)
        self.page_no.setMaximum(pages)
        self.page_no.setSuffix(" of {:,}".format(pages))
        self.page_no.setValue(self._page_no + 1)
        self.page_no.blockSignals(False)
        self.prev.setEnabled(self._page_no > 0)
        self.next.setEnabled(self._page_no + 1 < pages)
        for b in (self.prev, self.page_no, self.next):
            b.setVisible(pages > 1)
        text, mine, how = self._key or ("", False, "")
        if n:
            say += "{:,} to {:,} of {:,} items".format(at + 1, at + len(self._rows), n) if pages > 1 else "%d item%s" % (n, "" if n == 1 else "s")
        else:
            say += (self.MINE[2] if mine and not text else "Everything is in the list already." if how == "add" and not text else "Nothing found.")
        self.note.setText(say)

    # ------------------------------------------------------------ what the list holds
    def _set(self, rows, on: bool) -> None:
        ids = [r.id for r in rows]
        self.win._remember("%s the %s list" % ("add to" if on else "remove from", self.NAME), ids)
        self.win.index.set_listed(ids, self.LIST, on)

    def put_in(self, rows, on: bool) -> None:
        """Puts items in the list or takes them out, from the menu of an item."""
        self._set(rows, on)
        what = _short(rows[0].name) if len(rows) == 1 else "{:,} items".format(len(rows))
        if self.isVisible() and self.dlg is None:
            self.fill("%s %s. <a href='undo' style='color:#8ab4f8'>Undo</a> &nbsp; " % (
                "Added" if on else "Removed", what.replace("&", "&amp;").replace("<", "&lt;")))
        else:
            self.win.statusBar().showMessage("%s %s the %s list. Ctrl+Z undoes it." % (
                what, "is now in" if on else "is no longer in", self.NAME), 8000)

    def _undo(self) -> None:
        self.win.undo()                 # it fills the list again

    def _toggle(self, item) -> None:
        i = self.list.row(item)
        if not 0 <= i < len(self._rows):
            return
        r, on = self._rows[i], self._edit == "add"
        undo = r.id in self._done
        self._set([r], on != undo)
        if undo:
            del self._done[r.id]
        else:
            self._done[r.id] = True
        self._paint(item, r)
        self.list.clearSelection()

    def _paint(self, item, r) -> None:
        on = r.id in self._done
        item.setText(("\u2713 Added: " if self._edit == "add" else "\u2715 Removed: ") + r.name if on else r.name)
        item.setForeground(QColor("#d9822b") if on else self.palette().text().color())

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        i = self.list.row(item) if item is not None else -1
        if not 0 <= i < len(self._rows):
            return
        r, m = self._rows[i], QMenu(self)
        if self._edit:
            on = (self._edit == "add") == (r.id not in self._done)
            m.addAction("%s the %s list" % ("Add to" if on else "Remove from", self.NAME), lambda: self._toggle(item))
        else:
            m.addAction("Open", lambda: self._open(item))
            m.addAction("Remove from the %s list" % self.NAME, lambda: self.put_in([r], False))
            if self._key and self._key[0] and not self._key[1] and not self.holds(r):        # found by its name only
                m.addAction("Add to the %s list" % self.NAME, lambda: self.put_in([r], True))
        m.addAction("Show in Explorer", lambda: bridge.reveal(r.primary_path))
        m.exec(self.list.viewport().mapToGlobal(pos))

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


def addable(row) -> bool:
    """What can be put in the list by hand: DAZ items that load something of their own."""
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf") and (
        row.subtype not in bases.NOT_LOADERS + bases.VARIATIONS)


def _short(name: str) -> str:
    return name if len(name) < 44 else name[:42] + "\u2026"
