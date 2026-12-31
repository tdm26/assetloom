"""Online libraries browser: Poly Haven, ambientCG (APIs), Poliigon (website), the user's own websites and the cards
saved in Brave."""
from __future__ import annotations

import html
import os
import sys

from PIL import Image
from PySide6.QtCore import (QObject, QProcess, QProcessEnvironment, QRunnable, QSize, Qt, QThreadPool, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressBar, QPushButton, QSplitter, QVBoxLayout, QWidget)

from .. import bravecards, catalogs, config, missing, online, shoppages, sites, sitewindow
from .media import fitted
from .savedcards import SavedCards


class _Sig(QObject):
    results = Signal(int, object)          # token, list | Exception
    thumb = Signal(str, str)               # key, path
    progress = Signal(int, int)
    downloaded = Signal(str, object)       # folder or "", error
    said = Signal(int, str)                # token, what is being done for a catalog
    shop = Signal(str, object)             # card, the page that sells it or None


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.fn()
        except RuntimeError:     # window closed while a request was still running
            pass


class SiteDialog(QDialog):
    """Add a website, or change one. ``site`` is the saved website after OK."""

    def __init__(self, site: dict | None = None, parent=None):
        super().__init__(parent)
        self.old, self.site = site or {}, None
        self.setWindowTitle("Edit website" if site else "Add website")
        self.setMinimumWidth(520)
        self.url = QLineEdit(self.old.get("url", ""), placeholderText="www.example.com or the page of a category")
        self.name = QLineEdit(self.old.get("name", ""), placeholderText="Optional")
        self.look = QLineEdit(self.old.get("search", ""), placeholderText="Optional, e.g. https://www.example.com/search?q={q}")
        self.look.setToolTip("Only needed when Search doesn't find anything on this website.\n"
                             "Search there in your browser, copy the address and put {q} where your words stand.")
        about = QLabel("AssetLoom shows the items of this website as cards: picture, name, price and a button that "
                       "opens the page. It doesn't download anything from there.", wordWrap=True)
        about.setStyleSheet("color:#aaa")
        self.wrong = QLabel(wordWrap=True)
        self.wrong.setTextFormat(Qt.PlainText)
        self.wrong.setStyleSheet("color:#e07a5f")
        self.wrong.hide()
        form = QFormLayout()
        form.addRow("Website address", self.url)
        form.addRow("Name", self.name)
        form.addRow("Search address", self.look)
        self.catalog = QCheckBox("Use as a catalog: show the shops that sell each item, not this website's own pages")
        self.catalog.setChecked(bool(self.old.get("catalog")))
        self.catalog.setToolTip("AssetLoom reads the website's public list of items and matches the names with\n"
                                "the products of the DAZ store, Renderosity and RenderHub.")
        form.addRow("", self.catalog)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("Save" if site else "Add")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for x in (about, self.wrong, box):
            lay.addWidget(x)
        lay.insertLayout(1, form)

    def accept(self):
        try:
            self.site = sites.add(self.url.text(), self.name.text(), self.look.text(), self.old.get("id", ""),
                                  self.catalog.isChecked())
        except (ValueError, OSError) as exc:
            self.wrong.setText(str(exc))
            self.wrong.show()
            return
        super().accept()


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
        self.sig.shop.connect(self._shop_found)
        self.sig.said.connect(lambda token, text: token == self.token and self.status.setText(text + "..."))
        self.leaving = False                    # a long list is still being fetched when AssetLoom closes
        QApplication.instance().aboutToQuit.connect(self._leave)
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
        self.fixed = self.source.count()        # the user's own websites come after these
        self._list_sites()
        self.more = ""                          # where the next page of the website is
        self.elsewhere = ""                     # the page the website window opens at
        self.window_: QProcess | None = None
        self.taken = 0.0                        # when cards were last taken in that window
        self.watch = QTimer(self, interval=1000)
        self.watch.timeout.connect(self._look_for_cards)
        self.type = QComboBox()
        for k, label in (("material", "Textures / materials"), ("hdri", "HDRIs"), ("model", "Models")):
            self.type.addItem(label, k)
        self.query = QLineEdit(placeholderText="Search, e.g. brick, forest, sunset")
        self.query.returnPressed.connect(self.search)
        self.go = go = QPushButton("Search")
        go.clicked.connect(self.search)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.type.currentIndexChanged.connect(self.search)
        self.typing = QTimer(self, singleShot=True, interval=250)      # the saved cards are searched while typing
        self.typing.timeout.connect(self.search)
        self.query.textEdited.connect(lambda _t: self._brave() and self.typing.start())
        self.add = QPushButton("Add website...")
        self.add.setToolTip("Show the items of a website of your choice as cards here")
        self.add.clicked.connect(self.add_site)
        self.edit = QPushButton("Edit...")
        self.edit.clicked.connect(self.edit_site)
        self.drop = QPushButton("Remove")
        self.drop.setToolTip("Take this website out of the list")
        self.drop.clicked.connect(self.remove_site)
        self.only = QComboBox()
        for label, k in (("All items", ""), ("Sold by a shop", "found"), ("Couldn't find", "missing")):
            self.only.addItem(label, k)
        self.only.currentIndexChanged.connect(self.search)
        for w in (self.source, self.add, self.edit, self.drop, self.type, self.only):
            top.addWidget(w)
        top.addWidget(self.query, 1)
        top.addWidget(go)

        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(150, 150))
        self.grid.setGridSize(QSize(170, 190))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setWordWrap(True)
        self.grid.currentItemChanged.connect(self._select)
        self.grid.itemDoubleClicked.connect(lambda _: self.open_seller() if self._site() else self.download(""))

        side = QWidget()
        side.setMinimumWidth(300)
        s = QVBoxLayout(side)
        self.big = QLabel(alignment=Qt.AlignCenter)
        self.big.setFixedSize(280, 280)
        self.big.setStyleSheet("background:#262626")
        self.name = QLabel(wordWrap=True)
        self.name.setTextFormat(Qt.PlainText)       # names come from websites and could hold HTML
        self.name.setStyleSheet("font-size:15px;font-weight:600")
        self.meta = QLabel(wordWrap=True)
        self.meta.setTextFormat(Qt.PlainText)
        self.meta.setStyleSheet("color:#aaa")
        self.res = QComboBox()
        self.dl = QPushButton("Download to library")
        self.dl.clicked.connect(lambda: self.download(""))
        self.dl_b = QPushButton("Download and send to Blender")
        self.dl_b.clicked.connect(lambda: self.download("blender"))
        self.dl_d = QPushButton("Download and send to DAZ")
        self.dl_d.clicked.connect(lambda: self.download("daz"))
        self.page = QPushButton("Open web page")
        self.page.clicked.connect(self.open_page)
        self.sells = QPushButton()
        self.sells.clicked.connect(self.open_shop)
        self.shops: dict[str, dict | None] = {}      # card: the page that sells it, None when no shop has the name
        self.want_shop = ""                          # opened as soon as it is found
        self.ask_shop = QTimer(self, singleShot=True, interval=400)   # not for every card on the way with the arrow keys
        self.ask_shop.timeout.connect(self._ask_shop)
        self.others = [QPushButton() for _ in catalogs.SHOPS[1:]]       # further shops that sell it
        for i, b in enumerate(self.others):
            b.clicked.connect(lambda _c=False, i=i: self._open_seller(i + 1))
        self.mine = QPushButton("Find in my library")
        self.mine.clicked.connect(lambda: self.current and self.find.emit(bravecards.library_words(self.current.name)))
        self.res_label = QLabel("Resolution")
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        for w in (self.big, self.name, self.meta, self.res_label, self.res, self.dl, self.dl_b,
                  self.dl_d, self.sells, *self.others, self.page, self.mine, self.bar):
            s.addWidget(w)
        s.addStretch(1)
        self.credit = QLabel()
        self.credit.setStyleSheet("color:#d9822b;font-weight:600")
        self.credit.setOpenExternalLinks(True)
        s.addWidget(self.credit)
        self.status = QLabel("", wordWrap=True)
        self.next = QPushButton("Show more")
        self.next.clicked.connect(self.show_more)
        self.browse = QPushButton("Open website to take cards")
        self.browse.setToolTip("Opens the website in a window of AssetLoom. Search and browse there,\n"
                               "and press \"Take the cards on this page\" to bring them here.")
        self.browse.clicked.connect(self.open_window)
        self.split = split = QSplitter()
        split.addWidget(self.grid)
        split.addWidget(side)
        split.setSizes([780, 320])
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        self.cards = SavedCards(settings)
        self.cards.find.connect(self.find)
        lay.addWidget(self.cards, 1)
        foot = QHBoxLayout()
        foot.addWidget(self.status, 1)
        foot.addWidget(self.next)
        foot.addWidget(self.browse)
        lay.addLayout(foot)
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

    # ---------------------------------------------------------- cards saved in Brave (see savedcards.py)
    def _brave(self) -> bool:
        return self.source.currentData() == bravecards.KEY

    def show_cards(self):
        """The first cards arrived: show them."""
        self.source.setCurrentIndex(self.source.findData(bravecards.KEY))
        self.cards_changed()

    def cards_changed(self):
        if self._brave():
            self.cards.fill()

    # ---------------------------------------------------------- the user's own websites (see sites.py)
    def _list_sites(self):
        while self.source.count() > self.fixed:
            self.source.removeItem(self.source.count() - 1)
        for i, s in enumerate(sites.all_sites()):
            if not i:
                self.source.insertSeparator(self.source.count())
            self.source.addItem(s["name"], s["id"])

    def _site(self) -> dict | None:
        key = self.source.currentData()
        return sites.get(key) if isinstance(key, str) and key.startswith("site-") else None

    def _show_site(self, key: str):
        self.source.blockSignals(True)
        self._list_sites()
        self.source.setCurrentIndex(max(0, self.source.findData(key)))
        self.source.blockSignals(False)
        self._source_changed(open_site=False)

    def add_site(self):
        dlg = SiteDialog(None, self)
        if dlg.exec() and dlg.site:
            self.query.clear()               # what was looked for elsewhere says nothing about the new website
            self._show_site(dlg.site["id"])

    def edit_site(self):
        dlg = SiteDialog(self._site(), self)
        if dlg.exec() and dlg.site:
            self._show_site(dlg.site["id"])

    def remove_site(self):
        s = self._site()
        if s and QMessageBox.question(self, "Remove website", "Take %s out of the list? The cards you took from it "
                                      "go too. Nothing in your library changes." % s["name"]) == QMessageBox.Yes:
            sites.remove(s["id"])
            catalogs.forget(s["id"])
            self._show_site("polyhaven")

    def open_page(self):
        if self.current and self.current.page_url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(self.current.page_url))

    # a card of a website that isn't a shop leads to the shop that sells the item
    def _elsewhere(self, a) -> bool:
        return a is not None and a.type == "site" and ("sellers" in a.extra or not bravecards.is_shop(a.page_url))

    @staticmethod
    def _sold_by(a) -> str:
        return ", ".join(s["shop"] for s in a.extra["sellers"]) or "Couldn't find"

    def _show_shop(self):
        a = self.current
        self.sells.setVisible(self._elsewhere(a))
        for b in self.others:
            b.hide()
        if not self._elsewhere(a):
            return
        if "sellers" in a.extra:
            got = a.extra["sellers"]
            for b, s in zip([self.sells, *self.others], got):
                b.setText("Open at %s%s" % (s["shop"], "" if s["sure"] else "  (similar name)"))
                b.setToolTip(s["url"])
                b.show()
            if not got:
                self.sells.setText("Search the shops")
                self.sells.setToolTip("Looks for this name in all the shops of your settings")
            return
        if a.id not in self.shops:
            self.sells.setText("Looking for the shop page...")
            self.sells.setToolTip("")
            self.ask_shop.start()
            return
        got = self.shops[a.id]
        self.sells.setText("Open at %s%s" % (got["shop"], "  (%s)" % got["price"] if got["price"] else "") if got
                           else "Search the shops")
        self.sells.setToolTip(got["url"] if got else "No shop page with exactly this name was found.\n"
                              "This looks for it in all the shops of your settings.")

    def _ask_shop(self):
        a = self.current
        if not self._elsewhere(a) or a.id in self.shops:
            return

        def work():
            try:
                got = shoppages.find(a.name)
            except Exception:                # whatever goes wrong, the search is still there
                got = None
            self.sig.shop.emit(a.id, got)
        self.pool.start(_Task(work))

    def _shop_found(self, card: str, got):
        self.shops[card] = got
        if self.current is not None and self.current.id == card:
            self._show_shop()
            if self.want_shop == card:
                self.open_shop()
        if self.want_shop == card:
            self.want_shop = ""

    def open_shop(self):
        a = self.current
        if not self._elsewhere(a):
            return
        if a.extra.get("sellers"):
            self._open_seller(0)
            return
        if "sellers" in a.extra:
            self.shops[a.id] = None
        if a.id not in self.shops:
            self.want_shop = a.id
            return
        got = self.shops[a.id]
        QDesktopServices.openUrl(QUrl(got["url"] if got else missing.search_all_url(
            missing.stores(self.settings), shoppages.plain(a.name), a.extra["by"])))

    def _open_seller(self, i: int):
        got = self.current.extra.get("sellers", []) if self.current is not None else []
        if i < len(got):
            QDesktopServices.openUrl(QUrl(got[i]["url"]))

    def open_seller(self):
        """Double click: the page that sells the item. A website that names a price sells it itself."""
        if self._elsewhere(self.current) and not self.current.extra["price"]:
            self.open_shop()
        else:
            self.open_page()

    def show_more(self):
        if self.more:
            self._read_site(self._site(), self.more)

    def _read_site(self, site: dict, more: str = ""):
        self.token += 1
        token, q = self.token, self.query.text().strip()
        self.status.setText("Reading %s..." % site["name"])
        self.next.setEnabled(False)
        if not more:
            self.grid.clear()
            self.items.clear()
            self.more = ""
            self.next.hide()

        only = self.only.currentData()

        def work():
            try:
                res = self._read_catalog(token, site, q, only, int(more or 0)) if site["catalog"] else \
                    sites.read(site, q, more)
            except catalogs.Stopped:
                return
            except Exception as exc:
                res = exc
            self.sig.results.emit(token, (site, more, res))
        self.pool.start(_Task(work))

    def _leave(self):
        self.leaving = True

    def _read_catalog(self, token: int, site: dict, query: str, only: str, start: int):
        note = catalogs.update(site, lambda text: self.sig.said.emit(token, text), lambda: self.leaving)
        cards, total, found = catalogs.search(site, query, only, start)
        many = {"found": found, "missing": total - found}.get(only, total)
        nxt = start + len(cards)
        said = "%s of %s shown. A shop sells %s, %s couldn't be found. %s" % (
            *("{:,}".format(n) for n in (nxt, many, found, total - found)), note)
        return cards, str(nxt) if nxt < many else "", said

    def _site_results(self, site: dict, more: str, res):
        self.next.setEnabled(True)
        self.elsewhere = site["url"]
        if isinstance(res, Exception):
            self.status.setToolTip(str(res))
            if more:
                self.status.setText("Couldn't get the next page. Press Show more to try again.")
                return
            if site["catalog"]:
                self._say("Couldn't get the list of %s." % site["name"])
                self.status.setText("Couldn't get the list of %s: %s" % (site["name"], res))
                return
            refused = isinstance(res, sites.Refused)
            if refused and res.url:
                self.elsewhere = res.url
            have = sites.matching(sites.kept(site["id"]), self.query.text())
            self._add_cards(have)
            if have:
                self.status.setText("%d cards you took from %s. For others, open the website." % (len(have), site["name"]))
                return
            if refused and sitewindow.possible():
                why = ("%s doesn't let AssetLoom read this page by itself." % site["name"],
                       "Press \"Open website to take cards\" below, and take them from the page you see there.")
            elif refused:
                why = ("%s doesn't let AssetLoom read this page." % site["name"], "It can only be used in your browser.")
            else:
                why = ("Couldn't reach %s." % site["name"], "Check the address and your internet connection.")
            self._say(why[0])
            self.status.setText(" ".join(why))
            return
        self.status.setToolTip("")
        cards, self.more, note = res
        if site["catalog"]:
            self._add_cards(cards)
            self.next.setVisible(bool(self.more))
            if not self.items:
                self._say("Nothing found. Try a shorter word.")
            self.status.setText(note.strip())
            return
        before = len(self.items)
        self._add_cards(cards)
        if not more:                         # what was taken by hand stays in sight
            self._add_cards(sites.matching(sites.kept(site["id"]), self.query.text()))
        if len(self.items) == before:
            self.more = ""                   # the same page again
        self.next.setVisible(bool(self.more))
        if not self.items:
            self._say("Nothing found. Try a shorter word, or open the website to look there.")
        self.status.setText(("%d cards from %s. %s" % (len(self.items), site["name"], note)).strip())

    def _say(self, text: str):
        it = QListWidgetItem(text)
        it.setFlags(Qt.NoItemFlags)
        it.setSizeHint(QSize(520, 90))
        self.grid.addItem(it)

    def open_window(self):
        site = self._site()
        if site is None:
            return
        if self.window_ is not None and self.window_.state() != QProcess.NotRunning:
            self.status.setText("The website window is open already. Close it first to open another one.")
            return
        p = self.window_ = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("ASSETLOOM_HOME", config.HOME)
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyRead.connect(lambda: p.readAll())         # a full pipe would stop it
        p.errorOccurred.connect(lambda _e, p=p: self._window_closed(p, True))
        p.finished.connect(lambda code, _s, p=p: self._window_closed(p, code != 0))
        p.setProperty("site", site["id"])
        self.taken = sites.when_kept(site["id"])
        p.start(sys.executable, ["-m", "assetloom.sitewindow", site["id"], self.elsewhere or site["url"]])
        self.status.setText("Opening %s..." % site["name"])
        self.watch.start()

    def _window_closed(self, p: QProcess, failed: bool):
        if p is not self.window_:
            return
        self._look_for_cards()
        self.watch.stop()
        self.window_ = None
        p.deleteLater()
        site = self._site()
        if failed:
            self.status.setText("The website window couldn't open or stopped. Press the button to try again.")
        elif site and self.status.text().startswith("Opening"):
            self.status.setText("No cards taken from %s." % site["name"])

    def _look_for_cards(self):
        """New cards were taken in the website window: show them."""
        key = self.window_.property("site") if self.window_ is not None else ""
        now = sites.when_kept(key) if key else 0.0
        if now == self.taken:
            return
        self.taken = now
        site = self._site()
        if site is None or site["id"] != key:
            return
        for i in reversed(range(self.grid.count())):
            if self.grid.item(i).data(Qt.UserRole) is None:
                self.grid.takeItem(i)        # "Nothing found"
        have = sites.kept(key)
        self._add_cards(sites.matching(have, self.query.text()))
        self.status.setText("%d cards taken from %s so far." % (len(have), site["name"]))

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
        }
        self.credit.setText(credits.get(key, ""))
        brave = self._brave()
        own = self._site() is not None
        for w in (self.go, self.split, self.status):
            w.setVisible(not brave)
        self.type.setVisible(not brave and not own)
        for w in (self.edit, self.drop, self.mine):
            w.setVisible(own)
        for w in (self.res_label, self.res, self.dl, self.dl_b, self.dl_d):
            w.setVisible(not own)
        catalog = own and self._site()["catalog"]
        self.browse.setVisible(own and not catalog and sitewindow.possible())
        self.page.setVisible(not catalog)
        self.only.setVisible(catalog)
        self.grid.setGridSize(QSize(170, 225) if catalog else QSize(170, 190))      # a line for the shops
        self.next.hide()
        self.cards.setVisible(brave)
        self.query.setPlaceholderText("Search title, artist, SKU, figure or website" if brave else
                                      "Search this website, or leave empty for its first page" if own else
                                      "Search, e.g. brick, forest, sunset")
        self.search(open_site=open_site)

    def search(self, _index=0, open_site=True):
        key = self.source.currentData()
        if key in ("poliigon", bravecards.KEY):
            self.token += 1                  # an answer still on its way belongs to another website
        if key == bravecards.KEY:
            self.cards.search(self.query.text())
            return
        if key == "poliigon":
            self.grid.clear()
            self.status.setText("Poliigon opens in your web browser.")
            if open_site and self.query.text().strip():
                QDesktopServices.openUrl(QUrl(online.Poliigon.search_url(self.query.text().strip(),
                                                                         self.type.currentData())))
            return
        site = self._site()
        if site is not None:
            self._read_site(site)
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
        if isinstance(res, tuple):
            self._site_results(*res)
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
            it = QListWidgetItem("Couldn't reach %s.\n%s" % (name, why))
            it.setFlags(Qt.NoItemFlags)
            self.grid.addItem(it)
            return
        self.status.setToolTip("")
        if not res:
            it = QListWidgetItem("Nothing found. Try a shorter word, or another type.")
            it.setFlags(Qt.NoItemFlags)
            self.grid.addItem(it)
        self.status.setText("%d results" % len(res))
        self._add_cards(res)

    def _add_cards(self, res):
        ph = QPixmap(150, 150)
        ph.fill(QColor(45, 45, 45))
        for a in res:
            key = a.source + ":" + a.id
            if key in self.items:            # on two pages of a website
                continue
            it = QListWidgetItem(QIcon(ph), a.name)
            if "sellers" in a.extra:
                short = a.name if len(a.name) < 44 else a.name[:42].rstrip() + "\u2026"
                it.setText("%s\n%s" % (short, self._sold_by(a)))
                it.setForeground(QColor("#6fbf73" if a.extra["sellers"] else "#d9a441"))
            it.setData(Qt.UserRole, a)
            under = ", ".join(a.tags[:8]) or a.extra.get("price", "")
            it.setToolTip("<qt>%s<br>%s</qt>" % (html.escape(a.name), html.escape(under)))
            self.grid.addItem(it)
            self.items[key] = it
            self.pool.start(_Task(lambda a=a, key=key: self._load_thumb(a, key)))

    def _load_thumb(self, a, key):
        try:
            p = online.fetch_thumb(a)
            png = p + ".png"
            if p and not os.path.exists(png):
                Image.open(p).convert("RGB").save(png)   # webp -> png for Qt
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
        self._show_shop()
        for w in (self.dl, self.dl_b, self.dl_d, self.page, self.mine, self.res):
            w.setEnabled(a is not None and not self.busy)
        if a is None:
            self.name.setText("")
            self.meta.setText("Pick an asset")
            self.big.clear()
            return
        self.name.setText(a.name)
        if a.type == "site":
            self.meta.setText(self._sold_by(a) if "sellers" in a.extra else "\n".join(x for x in (a.extra["by"] and "By " + a.extra["by"], a.extra["price"],
                                                    sites.host_of(a.page_url)) if x))
            p = online.thumb_cache_path(a) + ".png"
            self.big.setPixmap(fitted(QPixmap(p), QSize(280, 280), self.devicePixelRatioF(), grow=True)
                               if os.path.exists(p) else QPixmap())
            return
        self.meta.setText("%s  |  %s licence\n%s" % (a.source, a.license, ", ".join(a.tags[:12])))
        self.res.clear()
        self.res.addItems(a.resolutions)
        default = next((i for i, r in enumerate(a.resolutions) if r.lower().startswith("2k")), 0)
        self.res.setCurrentIndex(default)
        self.dl_b.setEnabled(not self.busy)
        self.dl_d.setEnabled(not self.busy and a.type in ("model", "material"))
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
