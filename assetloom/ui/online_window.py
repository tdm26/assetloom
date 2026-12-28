"""Online libraries browser: Poly Haven, ambientCG (APIs), Poliigon (website) and the cards saved in Brave."""
from __future__ import annotations

import os

from PIL import Image
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QSplitter, QVBoxLayout, QWidget)

from .. import bravecards, missing, online
from .media import fitted


class _Sig(QObject):
    results = Signal(int, object)          # token, list | Exception
    thumb = Signal(str, str)               # key, path
    progress = Signal(int, int)
    downloaded = Signal(str, object)       # folder or "", error


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.fn()
        except RuntimeError:     # window closed while a request was still running
            pass


class OnlineWindow(QDialog):
    """Non-modal window. Emits ``downloaded(folder, then)`` where then is
    "" / "blender" / "daz" so the main window can rescan and send."""
    downloaded = Signal(str, str)
    find = Signal(str)                     # look for these words in the library

    def __init__(self, settings: dict, parent=None, state: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Online libraries")
        self.resize(1100, 720)
        self.settings = settings
        self.sig = _Sig()
        self.sig.results.connect(self._results)
        self.sig.thumb.connect(self._thumb)
        self.sig.progress.connect(self._progress)
        self.sig.downloaded.connect(self._downloaded)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(6)
        self.token = 0
        self.items: dict[str, QListWidgetItem] = {}
        self.current: online.OnlineAsset | None = None
        self.busy = False
        self.cancel = False

        top = QHBoxLayout()
        self.source = QComboBox()
        self.source.addItem("Poly Haven", "polyhaven")
        self.source.addItem("ambientCG", "ambientcg")
        self.source.addItem("Poliigon (opens website)", "poliigon")
        self.source.addItem("My saved cards (Brave)", bravecards.KEY)
        self.type = QComboBox()
        for k, label in (("material", "Textures / materials"), ("hdri", "HDRIs"), ("model", "Models")):
            self.type.addItem(label, k)
        self.query = QLineEdit(placeholderText="Search, e.g. brick, forest, sunset")
        self.query.returnPressed.connect(self.search)
        go = QPushButton("Search")
        go.clicked.connect(self.search)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.type.currentIndexChanged.connect(self.search)
        self.typing = QTimer(self, singleShot=True, interval=250)
        self.typing.timeout.connect(self.search)
        self.query.textEdited.connect(lambda _t: self._brave() and self.typing.start())
        for w in (self.source, self.type):
            top.addWidget(w)
        top.addWidget(self.query, 1)
        top.addWidget(go)
        self.from_file = QPushButton("Load from a file...")
        self.from_file.setToolTip("Takes over the file that \"Backup Favorites\" in the extension saves")
        self.from_file.clicked.connect(self.load_cards_file)
        top.addWidget(self.from_file)

        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(150, 150))
        self.grid.setGridSize(QSize(170, 190))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setWordWrap(True)
        self.grid.currentItemChanged.connect(self._select)
        self.grid.itemDoubleClicked.connect(lambda _: self.open_page() if self._brave() else self.download(""))

        side = QWidget()
        side.setMinimumWidth(300)
        s = QVBoxLayout(side)
        self.big = QLabel(alignment=Qt.AlignCenter)
        self.big.setFixedSize(280, 280)
        self.big.setStyleSheet("background:#262626")
        self.name = QLabel(wordWrap=True)
        self.name.setTextFormat(Qt.PlainText)
        self.name.setStyleSheet("font-size:15px;font-weight:600")
        self.meta = QLabel(wordWrap=True)
        self.meta.setTextFormat(Qt.PlainText)
        self.meta.setStyleSheet("color:#aaa")
        self.res_label = QLabel("Resolution")
        self.res = QComboBox()
        self.dl = QPushButton("Download to library")
        self.dl.clicked.connect(lambda: self.download(""))
        self.dl_b = QPushButton("Download and send to Blender")
        self.dl_b.clicked.connect(lambda: self.download("blender"))
        self.dl_d = QPushButton("Download and send to DAZ")
        self.dl_d.clicked.connect(lambda: self.download("daz"))
        self.page = QPushButton("Open web page")
        self.page.clicked.connect(self.open_page)
        self.shops = QPushButton("Look for it in the shops")
        self.shops.clicked.connect(self.look_in_shops)
        self.mine = QPushButton("Find it in my library")
        self.mine.clicked.connect(lambda: self.current and
                                  self.find.emit(bravecards.library_words(self.current.name)))
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        for w in (self.big, self.name, self.meta, self.res_label, self.res, self.dl, self.dl_b,
                  self.dl_d, self.page, self.shops, self.mine, self.bar):
            s.addWidget(w)
        s.addStretch(1)
        self.credit = QLabel()
        self.credit.setStyleSheet("color:#d9822b;font-weight:600")
        self.credit.setOpenExternalLinks(True)
        s.addWidget(self.credit)
        self.status = QLabel("")
        split = QSplitter()
        split.addWidget(self.grid)
        split.addWidget(side)
        split.setSizes([780, 320])
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        lay.addWidget(self.status)
        self._select(None, None)
        self._come_back(state or {})

    def state(self) -> dict:
        """What is looked for, to come back to after a restart."""
        return {"source": self.source.currentData(), "type": self.type.currentData(), "query": self.query.text()}

    def _come_back(self, state: dict):
        self.query.setText(str(state.get("query") or ""))
        for combo, val in ((self.source, state.get("source")), (self.type, state.get("type"))):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(val)))
            combo.blockSignals(False)
        self._source_changed(open_site=False)

    # ---------------------------------------------------------- cards saved in Brave
    def _brave(self) -> bool:
        return self.source.currentData() == bravecards.KEY

    def show_cards(self):
        """New cards arrived for the first time: show them."""
        self.source.setCurrentIndex(self.source.findData(bravecards.KEY))

    def cards_changed(self):
        if self._brave():
            self.search()

    def _show_brave(self):
        at = self.current.id if self.current is not None and self.current.source == bravecards.KEY else ""
        self.token += 1                      # an answer still on its way belongs to another website
        if not self.busy:
            self.pool.clear()                # pictures of a list that is no longer shown
        cards = bravecards.assets(self.query.text())
        self._fill(cards)
        if not cards:
            text = ("Nothing found. Try a shorter word." if bravecards.load() else
                    "You have no saved cards in Brave." if bravecards.known() else
                    "No cards have arrived from Brave yet.\n\nUpdate Cross Reference Finder to 0.19.22 or "
                    "newer, reload it at brave://extensions and open any page. Your cards then come here by themselves.")
            self._note(text)
        self.status.setText("%d saved card%s" % (len(cards), "" if len(cards) == 1 else "s") if cards else "")
        for i, a in enumerate(cards):
            if a.id == at:
                self.grid.setCurrentRow(i)

    def load_cards_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load saved cards", "", "Saved cards (*.json)")
        if not path:
            return
        try:
            n = bravecards.load_file(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Saved cards", "This file can't be loaded.\n\n%s" % exc)
            return
        self.search()
        self.status.setText("%d saved card%s loaded" % (n, "" if n == 1 else "s"))

    def open_page(self):
        a = self.current
        if a is None:
            return
        if a.page_url:
            QDesktopServices.openUrl(QUrl(a.page_url))
        elif a.source == bravecards.KEY:
            self.look_in_shops()

    def look_in_shops(self):
        a = self.current
        if a is not None:
            url = missing.search_all_url(missing.stores(self.settings), a.name, a.extra.get("artist", ""))
            QDesktopServices.openUrl(QUrl(url))

    # ---------------------------------------------------------- search
    def _src(self):
        return online.SOURCES.get(self.source.currentData())

    def _source_changed(self, _index=0, open_site=True):
        key = self.source.currentData()
        credits = {
            "polyhaven": '<a style="color:#d9822b" href="https://polyhaven.com">Powered by Poly Haven</a>'
                         ' - free CC0 assets',
            "ambientcg": '<a style="color:#d9822b" href="https://ambientcg.com">Assets from ambientCG.com</a>'
                         ' - free CC0 assets',
            "poliigon": "Poliigon has no public API for other apps. Search opens poliigon.com; "
                        "add your Poliigon downloads folder as a library to browse what you own.",
            bravecards.KEY: "The cards you saved with Cross Reference Finder in Brave.",
        }
        self.credit.setText(credits[key])
        brave = key == bravecards.KEY
        self.credit.setWordWrap(brave)
        for w in (self.type, self.res_label, self.res, self.dl, self.dl_b, self.dl_d):
            w.setVisible(not brave)
        for w in (self.from_file, self.shops, self.mine):
            w.setVisible(brave)
        self.search(open_site=open_site)

    def search(self, _index=0, open_site=True):
        key = self.source.currentData()
        if key == bravecards.KEY:
            self._show_brave()
            return
        if key == "poliigon":
            self.token += 1                  # an answer still on its way belongs to another website
            self.grid.clear()
            self.status.setText("Poliigon opens in your web browser.")
            if open_site and self.query.text().strip():
                QDesktopServices.openUrl(QUrl(online.Poliigon.search_url(self.query.text().strip(),
                                                                         self.type.currentData())))
            return
        self.token += 1
        token = self.token
        src, q, t = self._src(), self.query.text().strip(), self.type.currentData()
        self.status.setText("Searching %s..." % src.name)
        self.grid.clear()
        self.items.clear()

        def work():
            try:
                res = src.search(q, t, limit=120)
            except Exception as exc:
                res = exc
            self.sig.results.emit(token, res)
        self.pool.start(_Task(work))

    def _results(self, token, res):
        if token != self.token:
            return
        if isinstance(res, Exception):
            name = self._src().name
            msg = str(res)
            if "403" in msg or "Forbidden" in msg or "proxy" in msg.lower():
                why = "Your network or firewall blocked it."
            elif "timed out" in msg.lower() or "timeout" in msg.lower():
                why = "It took too long to answer."
            elif "getaddrinfo" in msg or "Name or service" in msg or "urlopen error" in msg:
                why = "Check your internet connection."
            else:
                why = "The site may be down for a moment."
            self.status.setText("Couldn't reach %s. %s Press Search to try again." % (name, why))
            self.status.setToolTip(msg)
            self._note("Couldn't reach %s.\n%s" % (name, why))
            return
        self.status.setToolTip("")
        self._fill(res)
        if not res:
            self._note("Nothing found. Try a shorter word, or another type.")
        self.status.setText("%d results" % len(res))

    def _note(self, text: str):
        """Words in place of the cards."""
        it = QListWidgetItem(text)
        it.setFlags(Qt.NoItemFlags)
        self.grid.addItem(it)

    def _fill(self, res):
        self.grid.clear()
        self.items.clear()
        ph = QPixmap(150, 150)
        ph.fill(QColor(45, 45, 45))
        for a in res:
            it = QListWidgetItem(QIcon(ph), a.name)
            it.setData(Qt.UserRole, a)
            if a.source != bravecards.KEY:   # a name from a website could hold HTML, which a tooltip would show
                it.setToolTip("%s\n%s" % (a.name, ", ".join(a.tags[:8])))
            self.grid.addItem(it)
            key = a.source + ":" + a.id
            self.items[key] = it
            self.pool.start(_Task(lambda a=a, key=key: self._load_thumb(a, key)))

    def _load_thumb(self, a, key):
        try:
            p = online.fetch_thumb(a)
            png = p + ".png"
            if p and not os.path.exists(png):
                im = Image.open(p).convert("RGB")        # webp -> png for Qt
                if a.source == bravecards.KEY:           # shops send large pictures, and there can be hundreds
                    im.thumbnail((560, 560))
                im.save(png)
            self.sig.thumb.emit(key, png if p else "")
        except Exception:
            self.sig.thumb.emit(key, "")

    def _thumb(self, key, path):
        it = self.items.get(key)
        if it is not None and path:
            it.setIcon(QIcon(QPixmap(path)))
            if self.current is not None and key == self.current.source + ":" + self.current.id:
                self.big.setPixmap(fitted(QPixmap(path), QSize(280, 280), self.devicePixelRatioF(), grow=True))

    def _select(self, cur, _prev):
        a = cur.data(Qt.UserRole) if cur else None
        self.current = a
        for w in (self.dl, self.dl_b, self.dl_d, self.page, self.res):
            w.setEnabled(a is not None and not self.busy)
        for w in (self.shops, self.mine):
            w.setEnabled(a is not None)
        if a is None:
            self.name.setText("")
            self.meta.setText("Pick an asset")
            self.big.clear()
            return
        self.name.setText(a.name)
        if a.source == bravecards.KEY:
            self.meta.setText(a.extra["about"])
            self.page.setEnabled(bool(a.page_url))
            self._show_big(a)
            return
        self.meta.setText("%s  |  %s licence\n%s" % (a.source, a.license, ", ".join(a.tags[:12])))
        self.res.clear()
        self.res.addItems(a.resolutions)
        default = next((i for i, r in enumerate(a.resolutions) if r.lower().startswith("2k")), 0)
        self.res.setCurrentIndex(default)
        self.dl_b.setEnabled(not self.busy)
        self.dl_d.setEnabled(not self.busy and a.type in ("model", "material"))
        self._show_big(a)

    def _show_big(self, a):
        p = online.thumb_cache_path(a) + ".png"
        if os.path.exists(p):
            self.big.setPixmap(fitted(QPixmap(p), QSize(280, 280), self.devicePixelRatioF(), grow=True))
        else:
            self.big.clear()

    # ---------------------------------------------------------- download
    def download(self, then: str):
        a = self.current
        if a is None or self.busy:
            return
        res = self.res.currentText()
        src = self._src()
        dest = self.settings["downloads_dir"]
        self.busy = True
        self.cancel = False
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.status.setText("Downloading %s (%s)..." % (a.name, res))
        self._select(self.grid.currentItem(), None)
        self._then = then

        def work():
            try:
                folder = src.download(a, res, dest,
                                      progress=lambda i, n, d, t: self.sig.progress.emit(
                                          int((i + (d / t if t else 0)) / max(n, 1) * 100), 100),
                                      cancelled=lambda: self.cancel)
                self.sig.downloaded.emit(folder, None)
            except Exception as exc:
                self.sig.downloaded.emit("", exc)
        self.pool.start(_Task(work))

    def _progress(self, v, total):
        self.bar.setMaximum(total)
        self.bar.setValue(v)

    def _downloaded(self, folder, err):
        self.busy = False
        self.bar.setVisible(False)
        self._select(self.grid.currentItem(), None)
        if err:
            self.status.setText("Download failed: %s" % err)
            QMessageBox.warning(self, "Online libraries", "Download failed:\n%s" % err)
            return
        self.status.setText("Downloaded to %s" % folder)
        self.downloaded.emit(folder, self._then)

    def closeEvent(self, e):
        self.cancel = True
        super().closeEvent(e)
