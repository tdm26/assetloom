"""The cards saved with the Brave extension, in the Online tab: each card in full, with its buttons."""
from __future__ import annotations

import sqlite3
import time

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import bravecards, cardsowned, config, missing
from .media import fitted

WIDE, PICTURE = 300, 220        # smallest width of a card, height of its picture
MINE = (("Already in my library", "mine"), ("Not in my library", "not-mine"))
AT_ONCE = 36                    # cards are built as they are scrolled to


class _Sig(QObject):
    picture = Signal(str, str)          # picture id, file or ""
    owned = Signal(object, object)      # the cards that were looked up, {card id: its name in the library} or None


class _Owned(QRunnable):
    def __init__(self, cards: list[dict], sig: _Sig):
        super().__init__()
        self.cards, self.sig = cards, sig

    def run(self):
        try:
            have = cardsowned.in_library(config.DB_PATH, self.cards)
        except (sqlite3.Error, OSError):            # no library yet, or it is being rebuilt
            have = None
        try:
            self.sig.owned.emit({c["id"] for c in self.cards}, have)
        except RuntimeError:                        # the window was closed meanwhile
            pass


class _Load(QRunnable):
    def __init__(self, card: dict, sig: _Sig):
        super().__init__()
        self.card, self.sig = card, sig

    def run(self):
        path = bravecards.picture(self.card)
        try:
            self.sig.picture.emit(bravecards.picture_id(self.card), path)
        except RuntimeError:             # the window was closed meanwhile
            pass


def _label(style: str = "", wrap: bool = True) -> QLabel:
    lb = QLabel(wordWrap=wrap)
    lb.setTextFormat(Qt.PlainText)       # names come from websites and could hold HTML
    lb.setStyleSheet(style)
    if wrap:
        lb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lb


def _fitting(site: str, after: str = "") -> QPushButton:
    """A button for half a card. A long name is shortened: wide buttons pushed the last column out of the window."""
    b = QPushButton()
    m = b.fontMetrics()
    b.setText((m.elidedText(site, Qt.ElideRight, WIDE // 2 - 34 - m.horizontalAdvance(after)) + after).replace("&", "&&"))
    b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    return b


class Card(QFrame):
    def __init__(self, page: "SavedCards"):
        super().__init__()
        self.page, self.card = page, None
        self.setObjectName("savedCard")
        self.setStyleSheet("#savedCard { border:1px solid #454545; border-radius:6px; }")
        self.picture = QLabel(alignment=Qt.AlignCenter)
        self.picture.setFixedHeight(PICTURE)
        self.picture.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.picture.setStyleSheet("background:#262626; color:#999")
        self.site = _label("color:#d9822b; font-weight:600")
        self.remove = QPushButton("Remove")
        self.remove.setToolTip("Remove this saved card, in Brave too")
        self.remove.clicked.connect(lambda: page.remove(self.card))
        top = QHBoxLayout()
        top.addWidget(self.site, 1)
        top.addWidget(self.remove)
        self.name = _label("font-size:15px; font-weight:600")
        self.owned = _label("color:#6fbf73; font-weight:600")
        self.facts = _label()
        self.where = _label("color:#8a8a8a")
        self.shops = QWidget()
        self.shop_row = QGridLayout(self.shops)
        self.shop_row.setContentsMargins(0, 0, 0, 0)
        self.others = _label("color:#8a8a8a")
        self.match_heading = _label("font-weight:600; color:#6fbf73")
        self.matches = QWidget()
        self.match_row = QGridLayout(self.matches)
        self.match_row.setContentsMargins(0, 0, 0, 0)
        self.similar_heading = _label("font-weight:600; color:#d9a441")
        self.similar = QWidget()
        self.similar_row = QGridLayout(self.similar)
        self.similar_row.setContentsMargins(0, 0, 0, 0)
        self.scan_note = _label("color:#8a8a8a")
        self.date = _label("color:#8a8a8a")
        self.badge = _label("color:#6fbf73; font-weight:600", wrap=False)
        dates = QHBoxLayout()
        dates.addWidget(self.date, 1)
        dates.addWidget(self.badge)
        self.open = QPushButton("Open Asset")
        self.open.clicked.connect(lambda: page.open(self.card["page"]))
        self.show_there = QPushButton("Show in Brave")
        self.show_there.setToolTip("Open Saved Assets in Brave at this card")
        self.show_there.clicked.connect(lambda: page.show_in_brave(self.card))
        self.mark = QPushButton()
        self.mark.clicked.connect(lambda: page.mark(self.card))
        self.look = QPushButton("Look in shops")
        self.look.setToolTip("Search the shops for this name")
        self.look.clicked.connect(lambda: page.look(self.card))
        self.mine = QPushButton("Find in my library")
        self.mine.clicked.connect(lambda: page.find.emit(bravecards.library_words(
            page.have.get(self.card["id"]) or self.card["name"])))
        buttons = QGridLayout()
        for i, b in enumerate((self.open, self.show_there, self.look, self.mine)):
            buttons.addWidget(b, i // 2, i % 2)
        buttons.addWidget(self.mark, 2, 0, 1, 2)
        lay = QVBoxLayout(self)
        lay.addWidget(self.picture)
        lay.addLayout(top)
        for w in (self.name, self.owned, self.facts, self.where, self.match_heading, self.matches,
                  self.similar_heading, self.similar, self.shops, self.others, self.scan_note):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addLayout(dates)
        lay.addLayout(buttons)

    def show_card(self, c: dict):
        old, self.card = self.card, c
        mine = self.page.have.get(c["id"], "")
        self.owned.setText("Already in your library")
        self.owned.setToolTip(mine and "You have: " + mine)
        self.owned.setVisible(bool(mine))
        if old == c:
            return
        shop = bravecards.is_shop(c["page"])
        self.site.setText(bravecards.site_of(c["page"]) or "Saved card")
        self.name.setText(c["name"])
        facts = [("Artist: " + c["artist"]) if c["artist"] else c["brand"], c["sku"] and "SKU " + c["sku"], c["compatible"]]
        self.facts.setText("\n".join(f for f in facts if f))
        self.facts.setVisible(any(facts))
        self.where.setText(c["page"])
        self.where.setVisible(bool(c["page"]))
        self.date.setText(bravecards.saved_on(c))
        self.badge.setText(bravecards.STATUS.get(c["status"], ""))
        self.mark.setText("Clear download status" if c["status"] else "Mark downloaded")
        self.open.setEnabled(shop)
        self.open.setToolTip("" if shop else "This page is not at a shop AssetLoom knows. Use Look in shops, or "
                                             "Show in Brave.")
        def fill_sources(widget, grid, rows, limit=15):
            while grid.count():
                item = grid.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            for i, result in enumerate(rows[:limit]):
                site = result.get("site") or bravecards.site_of(result.get("url", ""))
                title = result.get("title") or site
                confidence = result.get("confidence", 0)
                b = _fitting(site, " · %s%%" % confidence if confidence else "")
                b.setToolTip((title + "\n" if title != site else "") + result.get("url", ""))
                b.clicked.connect(lambda _=False, url=result["url"]: self.page.open(url))
                grid.addWidget(b, i // 2, i % 2)
            widget.setVisible(bool(rows))
        matches = c.get("matches") or []
        similar = c.get("similar") or []
        self.match_heading.setText("Likely matches (%d)%s" % (len(matches), " · showing top 15" if len(matches) > 15 else ""))
        self.match_heading.setVisible(bool(matches))
        fill_sources(self.matches, self.match_row, matches)
        self.similar_heading.setText("Similar results — verify before downloading (%d)%s" % (len(similar), " · showing top 15" if len(similar) > 15 else ""))
        self.similar_heading.setVisible(bool(similar))
        fill_sources(self.similar, self.similar_row, similar)
        # Keep the compact shop summary for older backups and for recognized stores.
        while self.shop_row.count():
            item = self.shop_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, shop in enumerate(c["shops"][:6]):
            b = _fitting(shop["site"])
            b.setToolTip(shop["url"])
            b.clicked.connect(lambda _=False, url=shop["url"]: self.page.open(url))
            self.shop_row.addWidget(b, i // 2, i % 2)
        self.shops.setVisible(bool(c["shops"]) and not matches)
        n = c["others"]
        self.others.setText("%d additional non-store website%s found" % (n, "" if n == 1 else "s"))
        self.others.setVisible(n > 0 and not matches)
        errors = c.get("scan_errors") or []
        self.scan_note.setText(("Scan completed" if c.get("scan_complete") else "Scan data available") +
                               (" · %d issue%s: %s" % (len(errors), "" if len(errors) == 1 else "s",
                                "; ".join(errors[:2])) if errors else ""))
        self.scan_note.setVisible(bool(c.get("scan_complete") or errors or matches or similar))
        if old is None or bravecards.picture_id(old) != bravecards.picture_id(c):
            self.picture.setPixmap(QPixmap())
            self.picture.setText("Loading the picture...")
            self.page.load(c)

    def show_picture(self, path: str):
        pm = QPixmap(path) if path else QPixmap()
        if pm.isNull():
            self.picture.setText("No picture yet")
        else:
            self.picture.setPixmap(fitted(pm, QSize(WIDE - 20, PICTURE), self.devicePixelRatioF(), grow=True))


class SavedCards(QWidget):
    find = Signal(str)                  # look for these words in the library

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.words = ""
        self.view: list[dict] = []      # all that match, the first len(self.built) of them are on the page
        self.built: list[Card] = []
        self.removed: list[list[dict]] = []         # what each "Remove" took away
        self.have: dict[str, str] = {}  # card id: the name it has in the library
        self.looked: set[str] = set()   # the cards that were looked up
        self.looking, self.looked_at = False, 0.0
        self.sig = _Sig()
        self.sig.picture.connect(self._picture)
        self.sig.owned.connect(self._owned)
        bravecards.on_picture(lambda uid: self.sig.picture.emit(uid, bravecards.picture_path(uid)))
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(6)

        self.only, self.sort = QComboBox(), QComboBox()
        for box, entries in ((self.only, bravecards.FILTERS + MINE), (self.sort, bravecards.SORTS)):
            for text, key in entries:
                box.addItem(text, key)
            box.currentIndexChanged.connect(lambda _i: self.fill(top=True))
        self.count = QLabel()
        self.link = QLabel()
        self.link.setStyleSheet("color:#8a8a8a")
        self.undo = QPushButton("Undo remove")
        self.undo.clicked.connect(self.bring_back)
        self.undo.setVisible(False)
        self.remove_all = QPushButton()
        self.remove_all.setToolTip("Remove all cards that the filter or your search shows, in Brave too")
        self.remove_all.clicked.connect(self.remove_shown)
        self.from_file = QPushButton("Load from a file...")
        self.from_file.setToolTip('Takes over the file that "Backup Favorites" in the extension saves')
        self.from_file.clicked.connect(self.load_file)
        bar = QHBoxLayout()
        for w in (self.only, self.sort, self.count, self.remove_all, self.undo):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.link)
        bar.addWidget(self.from_file)

        self.area = QScrollArea(widgetResizable=True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.grid = QGridLayout(self.inner)
        self.grid.setSpacing(10)
        self.area.setWidget(self.inner)
        self.area.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.area.verticalScrollBar().rangeChanged.connect(lambda *_: self._scrolled())
        self.note = _label("color:#999; font-size:14px; padding:30px")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addWidget(self.note)
        lay.addWidget(self.area, 1)
        self.columns = 0
        self.tick = QTimer(self, interval=3000)
        self.tick.timeout.connect(self._connection)

    # ---------------------------------------------------------- the list
    def showEvent(self, e):
        super().showEvent(e)
        self._connection()
        self.tick.start()
        self._look_up(again=True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.tick.stop()

    def _connection(self):
        self.link.setText("Connected to Brave" if bravecards.connected() else
                          "Not connected to Brave: what you press is done there later" if bravecards.todo.all() else
                          "Not connected to Brave")

    def search(self, words: str):
        self.words = words
        self.fill(top=True)

    def fill(self, top: bool = False):
        """Shows the list as it is now. What stays the same is not built again."""
        bar = self.area.verticalScrollBar()
        only = self.only.currentData()
        mine = only in ("mine", "not-mine")
        self.view = [c for c in bravecards.find(self.words, "" if mine else only, self.sort.currentData())
                     if not mine or (c["id"] in self.have) == (only == "mine")]
        self._look_up()
        if top:
            bar.setValue(0)
        want = min(len(self.view), max(AT_ONCE, 0 if top else len(self.built)))
        while len(self.built) > want:
            self._drop(self.built.pop())
        for w, c in zip(self.built, self.view):
            w.show_card(c)
        self._build(want)
        n = len(self.view)
        self.count.setText("%d saved card%s" % (n, "" if n == 1 else "s"))
        self.note.setText("" if n else
                          "Looking in your library..." if mine and self.looking else
                          "Nothing found. Try a shorter word, or another filter." if bravecards.cards() else
                          "You have no saved cards in Brave." if bravecards.known() else
                          "No cards have arrived from Brave yet.\n\nUpdate Cross Reference Finder to 0.19.24 or newer "
                          "and reload it at brave://extensions. Your cards then come here by themselves.")
        self.note.setVisible(not n)
        self.area.setVisible(bool(n))
        self.undo.setVisible(bool(self.removed))
        last = len(self.removed[-1]) if self.removed else 0
        self.undo.setText("Undo remove" if last < 2 else "Undo remove (%d)" % last)
        self.remove_all.setText("Remove these %d..." % n)
        self.remove_all.setVisible(n > 1 and bool(only or self.words.strip()))      # never for the whole list

    def _look_up(self, again: bool = False):
        """Which cards are in the library already: in the background, for new cards and when the page is opened again."""
        cards = bravecards.cards()
        if self.looking or not cards or not self.isVisible():
            return
        if any(c["id"] not in self.looked for c in cards) or (again and time.monotonic() - self.looked_at > 60):
            self.looking = True
            self.pool.start(_Owned(cards, self.sig), 1)

    def _owned(self, looked: set, have: dict | None):
        self.looking, self.looked, self.looked_at = False, looked, time.monotonic()
        if have is not None and have != self.have:
            self.have = have
        self.fill()

    def _drop(self, w: Card):
        self.grid.removeWidget(w)
        w.hide()
        w.deleteLater()

    def _build(self, want: int):
        while len(self.built) < want:
            w = Card(self)
            w.show_card(self.view[len(self.built)])
            self.built.append(w)
            self._place(len(self.built) - 1)

    def _place(self, i: int):
        cols = max(1, self.columns)
        self.grid.addWidget(self.built[i], i // cols, i % cols)

    def _scrolled(self, _v=0):
        bar = self.area.verticalScrollBar()
        if len(self.built) < len(self.view) and bar.maximum() - bar.value() < 2 * self.area.height():
            self._build(min(len(self.view), len(self.built) + AT_ONCE))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cols = max(1, (self.width() - 30) // (WIDE + 10))
        if cols != self.columns:
            for c in range(max(cols, self.columns)):
                self.grid.setColumnStretch(c, 1 if c < cols else 0)
            self.columns = cols
            for w in self.built:
                self.grid.removeWidget(w)
            for i in range(len(self.built)):
                self._place(i)

    # ---------------------------------------------------------- pictures
    def load(self, c: dict):
        self.pool.start(_Load(c, self.sig))

    def _picture(self, uid: str, path: str):
        for w in self.built:
            if bravecards.picture_id(w.card) == uid:
                w.show_picture(path)

    # ---------------------------------------------------------- the buttons
    def open(self, url: str):
        why = bravecards.open_url(url)
        if why and bravecards.is_shop(url):          # a shop's page opens without the extension too
            QDesktopServices.openUrl(QUrl(url))
        elif why:
            QMessageBox.information(self, "Open scan result in Brave", why)

    def show_in_brave(self, c: dict):
        why = bravecards.show(c)
        if why:
            QMessageBox.information(self, "Saved cards", why)

    def look(self, c: dict):
        QDesktopServices.openUrl(QUrl(missing.search_all_url(missing.stores(self.settings), c["name"], c["artist"])))

    def mark(self, c: dict):
        self._press("clear" if c["status"] else "mark", c)

    def remove(self, c: dict):
        ask = QMessageBox(QMessageBox.Question, "Saved cards", "Remove this card? It goes from Brave too. "
                          "You can undo this afterward.", QMessageBox.Yes | QMessageBox.No, self)
        ask.setTextFormat(Qt.PlainText)
        ask.setInformativeText(c["name"])
        if ask.exec() == QMessageBox.Yes:
            self.removed.append([c])
            self._press("remove", c)

    def remove_shown(self):
        cards = list(self.view)              # the list can change while the question is open
        ask = QMessageBox(QMessageBox.Question, "Saved cards", "Remove these %d cards? They go from Brave too. "
                          "You can undo this afterward." % len(cards),
                          QMessageBox.Yes | QMessageBox.No, self)
        ask.setTextFormat(Qt.PlainText)
        ask.setDefaultButton(QMessageBox.No)
        more = len(cards) - 10
        ask.setInformativeText("\n".join([c["name"] for c in cards[:10]] + ["and %d more" % more] * (more > 0)))
        if ask.exec() == QMessageBox.Yes:
            self.removed.append(cards)
            self._press("remove", *cards)

    def bring_back(self):
        if self.removed:
            self._press("restore", *self.removed.pop())

    def _press(self, do: str, *cards: dict):
        bravecards.press(do, *cards)
        self.fill()
        self._connection()

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load saved cards", "", "Saved cards (*.json)")
        if not path:
            return
        try:
            bravecards.load_file(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Saved cards", "This file can't be loaded.\n\n%s" % exc)
            return
        self.fill(top=True)
