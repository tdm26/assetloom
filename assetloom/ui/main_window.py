"""AssetLoom main window (PySide6)."""
from __future__ import annotations

import json
import re
import html
import os
from collections import OrderedDict
import shutil
import sqlite3
import sys
import time
import zipfile

from PySide6.QtCore import (QAbstractListModel, QEvent, QItemSelection, QItemSelectionModel, QItemSelectionRange,
                            QMimeData, QModelIndex, QObject, QRect, QPoint, QRunnable, QSize, Qt, QThread, QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QDrag, QFont,
                           QIcon, QImageReader, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QTextDocument)
from PySide6.QtWidgets import (QLayout, QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QTextBrowser,
                               QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QSlider, QSplitter, QStackedWidget, QStyle,
                               QStyledItemDelegate, QTabWidget, QToolBar, QToolButton,
                               QTableWidget, QTableWidgetItem, QHeaderView,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, addons, applog, arrivals, bases, bridge, config, dazfile, faces, fileops, gpumem, kinds, looks, motion, missing, parts, picfix, placing, render, saved, services, spelling, sync, texmem, thumbs, whatsnew
from ..dazmeta import DsxCache
from ..db import DufCache, Index, LazyRows, Row
from ..listing import Listing
from ..query import parse as parse_query
from .. import scanner
from ..scanner import is_network_path, scan_root
from .designer import can_design, open_designer
from .studio import addable
from .tailor import can_tailor, open_tailor
from .upgrade import MANY as UPGRADE_MANY, can_upgrade, open_upgrade
from .dialogs import (CreateModelDialog, CreateTextureDialog, MCPDialog, NewsDialog, SearchHelpDialog,
                      SettingsDialog)
from .tools import AutoTagDialog, BulkTagDialog, DuplicatesDialog, MissingTexturesDialog
from .media import MediaView, fitted, picture
from ..lighter import copies_of, original_of, with_copies
from . import cutoff, formulacheck, itempage, lighter, lockout, look, outfit, room, searches, transfer, viewstate
from ..videothumb import is_clip
from .viewer import ViewerPanel

TYPE_LABELS = {"material": "Materials", "model": "Models", "hdri": "HDRIs",
               "image": "Images", "video": "Clips & video", "daz": "DAZ Studio", "poser": "Poser"}
TYPE_NOUN = {"material": "PBR Material", "model": "Model", "hdri": "HDRI", "image": "Image Map",
             "daz": "DAZ", "poser": "Poser", "video": "Clip"}
MAP_LABELS = {"basecolor": "Color", "normal": "Normal", "roughness": "Roughness",
              "gloss": "Gloss", "metallic": "Metalness", "specular": "Specular",
              "ao": "Ambient Occlusion", "height": "Displacement", "opacity": "Opacity",
              "arm": "Pack Map (ORM/ARM)", "emission": "Emission",
              "translucency": "Translucency"}
SUBTITLE_ROLE = Qt.UserRole + 1
BADGE_ROLE = Qt.UserRole + 2
BLENDER_TYPES = {"material", "model", "hdri", "daz"}   # daz: through Diffeomorphic
DAZ_TYPES = {"daz", "poser", "model", "material", "hdri", "image"}
ASSET_MIME = "application/x-assetloom-ids"
STATUS_STICKY = ("Sent", "Cloud", "Team", "Rendered", "Moved", "Published", "Exported", "Copied",
                 "Added", "Building", "Search", "Created", "Indexed", "Rated", "Tagged",
                 "Watching", "Update", "Picture")


class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps to a new line when out of room."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, rect, test):
        x, y, line = rect.x(), rect.y(), 0
        sp = self.spacing()
        for it in self._items:
            if it.widget() is not None and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            hint = it.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + sp, 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + sp
            line = max(line, hint.height())
        return y + line - rect.y()


def _breakable(path: str) -> str:
    """HTML-escape a path and let it wrap after each slash."""
    import html as _h
    return _h.escape(path).replace("/", "/\u200b").replace("\\", "\\\u200b")


def stars(n: int) -> str:
    return "\u2605" * n if n else ""


def resource_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return base
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def apply_theme(app) -> None:
    """Dark theme used everywhere (tiles draw light text, so the palette must be dark)."""
    from PySide6.QtGui import QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, "#2b2b2b"), (QPalette.WindowText, "#e6e6e6"),
                      (QPalette.Base, "#1f1f1f"), (QPalette.AlternateBase, "#2b2b2b"),
                      (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#3a3a3a"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#d9822b"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#333333"),
                      (QPalette.ToolTipText, "#e6e6e6"), (QPalette.PlaceholderText, "#8a8a8a"),
                      (QPalette.Link, "#d9822b")):
        pal.setColor(role, QColor(col))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#777777"))
    app.setPalette(pal)
    app.setStyleSheet(look.STYLE)
    look.dress(app)


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.0f %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024
    return "%.1f TB" % n


# ---------------------------------------------------------------- workers
class ScanWorker(QThread):
    progress = Signal(str)
    library_done = Signal(int, int)
    first_items = Signal(int)            # so many new items are in the list already, the scan goes on

    def __init__(self, lib_rows, include_dsf: bool, quick: dict | None = None, hide_copies: bool = True):
        """``quick``: library id -> folders that changed. Those libraries get a quick scan (see
        listing.py) when an earlier scan left a listing of their folders."""
        super().__init__()
        self.libs = [(r["id"], r["path"]) for r in lib_rows]
        self.quick = quick or {}
        self.hide_copies = hide_copies       # the counts are made ready for what the window shows
        self.include_dsf = include_dsf
        self.expected: set[str] = set()      # ids of items that were only renamed or moved: they are back at once
        self._stop = False
        self.diffs: dict[int, int] = {}      # library id -> rows added, changed or removed
        self.new_items: list[str] = []       # DAZ items that came in since the scan before
        self.mirrors_found = False
        self.products = False
        self.away: list[str] = []            # libraries that could not be reached
        self.error: Exception | None = None  # what ended the scan early: the list is as it was before

    def stop(self):
        self._stop = True

    def run(self):
        # Python looks through all objects for unused ones each time many are made. A scan makes
        # millions that are all in use: that took a third of its time, and stopped the window meanwhile.
        import gc
        on = gc.isenabled()              # off in the app (see tidy.py): it must stay off then
        gc.disable()
        try:
            self._scan()
        except Exception as exc:
            self.error = exc
            sys.excepthook(type(exc), exc, exc.__traceback__)
        finally:
            if on:
                gc.enable()

    def _scan(self):
        idx = Index(config.DB_PATH)   # own connection for this thread
        cache = DufCache(idx)
        dsx = DsxCache(os.path.join(config.HOME, "products.bin"))
        for lib_id, path in self.libs:
            if self._stop:
                break
            if not os.path.isdir(path):
                self.away.append(path)
                continue
            import time as _t
            t0 = _t.time()
            saved = os.path.join(config.HOME, "listing-%d.bin" % lib_id)
            # a library that was removed and added again has a listing from before, but no items
            filled = idx.conn.execute("SELECT 1 FROM assets WHERE library_id=? LIMIT 1", (lib_id,)).fetchone()
            listing = Listing.load(saved, path, self.include_dsf) if filled and lib_id in self.quick else None
            quick = listing is not None
            listing = listing or Listing(path, self.include_dsf)
            scanner.UNREAD.clear()
            cache.failed.clear()
            assets = scan_root(path, self.include_dsf, progress=self.progress.emit,
                               cancelled=lambda: self._stop, duf_reader=cache,
                               listing=listing, named=self.quick.get(lib_id) or (), dsx_cache=dsx,
                               early=(lambda some, i=lib_id: self._first(idx, i, some)) if quick else None)
            if self._stop:
                break
            if filled and scanner.gone_away(path):      # the drive went off meanwhile: its items are not deleted
                self.away.append(path)
                continue
            # those that were deleted since are really gone
            unread, failed = [d for d in scanner.UNREAD if os.path.lexists(d)], set(cache.failed)
            if unread or failed:
                applog.log("could not open %d folders and %d files, what was known of them stays: %s"
                           % (len(unread), len(failed), "; ".join((unread + sorted(failed))[:3])))
            how = "looked at %d changed folders of" % listing.opened if quick else "scanned"
            if assets is None:
                self.diffs[lib_id] = 0
                applog.log("%s %s in %.0fs: nothing new" % (how, path, _t.time() - t0))
                self._keep(listing, saved)
                continue
            read_took = _t.time() - t0
            cache.flush()
            try:
                dsx.save(path)
            except Exception as exc:
                applog.log("product files not remembered: %r" % exc)
            n = idx.replace_library_assets(lib_id, assets, quick=quick, unread=unread, failed=failed)
            self.diffs[lib_id] = idx.last_diff
            self.new_items += idx.new_daz
            if idx.diff_samples:
                applog.log("changed, for example: " + "; ".join(idx.diff_samples))
                idx.diff_samples.clear()
            if idx.picture_changed:
                dropped = thumbs.drop_for(config.THUMB_DIR, idx.picture_changed)
                applog.log("%d items got a different picture, %d old thumbnails dropped"
                           % (len(idx.picture_changed), dropped))
                idx.picture_changed.clear()
            applog.log("%s %s: %d items in %.0fs (%.0fs reading), %d changed" % (
                how, path, n, _t.time() - t0, read_took, idx.last_diff))
            if not (unread or failed):       # else the next scan looks there again
                self._keep(listing, saved)   # only now: the library holds what the listing says
            self.library_done.emit(lib_id, n)
        try:        # sidebar counts, worked out here so the window does not freeze for them
            if not self._stop:
                self.progress.emit("Updating counts...")
                self.mirrors_found = bool(idx.detect_mirrors())
                idx.hide_copies = self.hide_copies
                idx.warm_counts(rest=False)     # only works out what is not up to date
                parts.part_ids(idx)
                itempage.packs(idx)
                if self.products:               # they are on screen: ready before the window asks for them
                    warm_products(idx)
        except Exception as exc:
            applog.log("warm counts: %r" % exc)
        idx.checkpoint()
        idx.conn.close()

    def _first(self, idx, lib_id, assets):
        """New clothing, hair, props and pictures go in the list at once: the rest of the scan takes half a minute
        on a big library."""
        import time as _t
        t0 = _t.time()
        try:
            n = idx.add_early(lib_id, assets, self.expected)
            if n:                           # what the list asks for, worked out here so the window does not wait
                idx.hide_copies = self.hide_copies
                idx._newest_first()
                parts.part_ids(idx)
                itempage.packs(idx)
                applog.log("%d new items shown first, in %.1fs" % (n, _t.time() - t0))
                self.first_items.emit(n)
        except Exception as exc:            # the scan itself still brings them
            applog.log("new items not shown first: %r" % exc)

    @staticmethod
    def _keep(listing, path):
        try:
            listing.save(path)
        except Exception as exc:         # no room, no rights: the next scan is a full one
            applog.log("folder listing not saved: %r" % exc)
            try:
                os.remove(path)
            except OSError:
                pass


class AnalyzeWorker(QThread):
    """After a scan: pre-build thumbnails (cached locally, so network libraries browse
    fast) and record each asset's dominant colour for color: searches."""
    progress = Signal(int, int)
    found = Signal()                    # animations and add-ons are known; measuring the items goes on for a while

    def __init__(self, hide_copies: bool = True):
        super().__init__()
        self._stop = False
        self.hide_copies = hide_copies
        self._counting = None           # the connection, while a long count runs on it
        self.new_moving = 0             # animations that were found by their movement
        self.new_measured = 0           # items whose graphics memory is known now

    def stop(self):
        self._stop = True
        counting = self._counting
        if counting is not None:
            counting.interrupt()

    def run(self):
        idx = Index(config.DB_PATH)
        idx.hide_copies = self.hide_copies
        self._counting = idx.conn
        try:        # what the window may need later; the scan itself did not wait for this
            for job in (lambda: warm_products(idx), lambda: idx.warm_counts(rest=True)):
                if not self._stop:
                    job()
        except Exception as exc:
            if not self._stop:          # stopped on purpose is no error
                applog.log("warm counts: %r" % exc)
        self._counting = None
        idx.hide_copies = False
        todo = idx.unanalyzed_ids()
        applog.log("analysis: %d items to look at" % len(todo))
        done = 0
        for start in range(0, len(todo), 200):
            if self._stop:
                break
            colors = []
            for r in idx.get_many(todo[start:start + 200]):
                if self._stop:
                    break
                try:
                    if not r.primary_path:
                        continue
                    if r.type in ("daz", "poser"):
                        # DAZ content has its own small picture: read the colour from it and
                        # leave the thumbnail cache alone (238,000 cached copies would be GBs)
                        c = thumbs.dominant_color(r.preview) if r.preview else None
                        if c is None and r.preview and thumbs.out_of_reach(r):
                            continue        # its drive is off: next time
                        colors.append((r.id, c or (-999, -999, -999)))     # no picture: don't retry forever
                        continue
                    if not idx.has_color(r.id):
                        p = thumbs.make_thumbnail(r, config.THUMB_DIR, 256)
                        c = thumbs.dominant_color(p)
                        if c:
                            colors.append((r.id, c))
                    src = thumbs.tile_source(r)
                    if src and not idx.has_props(r.id):
                        t = thumbs.is_tileable(src)
                        if t is not None:          # unreadable now: try again next time
                            idx.set_tileable(r.id, t)
                except Exception:
                    pass
            if colors:
                idx.set_colors(colors)
            done = min(len(todo), start + 200)
            self.progress.emit(done, len(todo))
        self.progress.emit(1, 1)        # the rest takes minutes the first time, and nothing waits for it
        try:
            idx.hide_copies = self.hide_copies
            self.new_moving = motion.look(idx, lambda: self._stop)
            if self.new_moving:         # also when it was stopped halfway: the next start shows these
                kinds.forget(idx)
        except Exception as exc:
            applog.log("movement: %r" % exc)
        try:
            if not self._stop:
                self.new_addons = addons.look(idx, lambda: self._stop)
                if self.new_addons:     # they leave the main list
                    parts.forget(idx)
                    parts.part_ids(idx)
                    itempage.packs(idx)
        except Exception as exc:
            applog.log("add-ons: %r" % exc)
        self.found.emit()
        try:
            if not self._stop:
                self.new_measured = gpumem.look(idx, missing.Resolver(services.daz_roots(idx)), lambda: self._stop)
        except Exception as exc:
            applog.log("graphics memory: %r" % exc)
        idx.conn.close()


class LooksWorker(QThread):
    """Finds items that look like one item, off the UI thread."""
    progress = Signal(int, int)
    found = Signal(object, object)       # the item, ids (None: no picture or stopped) or an error text

    def __init__(self, row):
        super().__init__()
        self.row = row
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        idx = Index(config.DB_PATH)
        try:
            res = looks.find(idx, self.row, lambda: self._stop, self.progress.emit)
        except Exception as exc:
            applog.log("looks: %r" % exc)
            res = str(exc)
        finally:
            idx.conn.close()
        if not self._stop:
            self.found.emit(self.row, res)


class RenderWorker(QThread):
    line = Signal(str)

    def __init__(self, rows, blender, size, engine, shape="sphere"):
        super().__init__()
        self.rows, self.blender, self.size, self.engine = rows, blender, size, engine
        self.shape = shape
        self.result = {}
        self._stop = False

    def run(self):
        self.result = render.render(self.rows, self.blender, resource_dir(), self.size, self.engine,
                                    on_line=self.line.emit, cancelled=lambda: self._stop,
                                    shape=self.shape)


class PackWorker(QThread):
    """Counts morph packs' files, or parks / restores packs, off the UI thread."""
    measured = Signal(object)
    moved = Signal(object, str)          # pack, error text ("" when fine)
    progress = Signal(int, int)

    def __init__(self, packs, vault, mode="measure"):
        super().__init__()
        self.packs, self.vault, self.mode = list(packs), vault, mode
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        from .. import morphpacks
        for i, p in enumerate(self.packs):
            if self._stop:
                break
            try:
                if self.mode == "measure":
                    self.measured.emit(morphpacks.measure(p, self.vault))
                else:
                    (morphpacks.park if self.mode == "park" else morphpacks.restore)(p, self.vault)
                    self.moved.emit(p, "")
            except Exception as e:
                if self.mode != "measure":
                    self.moved.emit(p, str(e))
            self.progress.emit(i + 1, len(self.packs))


class MorphPacksDialog(QDialog):
    """Park the morph packs you are not using so figures load faster; restore them any time."""

    COLS = ("Pack", "By", "Figure", "State", "Files", "Size")

    def __init__(self, win):
        super().__init__(win)
        from .. import morphpacks
        self.mp, self.win = morphpacks, win
        self.setWindowTitle("Morph packs")
        self.resize(940, 640)
        self.packs, self.worker, self.counter = [], None, None
        v = QVBoxLayout(self)
        note = QLabel("DAZ Studio reads every installed morph each time a figure loads. Park the packs you "
                      "are not using and figures load faster. A parked pack is moved to a vault folder "
                      "next to your library, never deleted, and AssetLoom brings it back when you send "
                      "something that needs it.")
        note.setWordWrap(True)
        v.addWidget(note)
        top = QHBoxLayout()
        self.lib = QComboBox()
        for lib, vault in win.morph_vaults():
            self.lib.addItem(lib, (lib, vault))
        self.fig = QComboBox()
        self.state = QComboBox()
        for label, key in (("All packs", ""), ("Installed", "in"), ("Parked", "out")):
            self.state.addItem(label, key)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Search packs and vendors")
        self.find.setClearButtonEnabled(True)
        for wdg, stretch in ((self.lib, 2), (self.fig, 1), (self.state, 0), (self.find, 2)):
            top.addWidget(wdg, stretch)
        v.addLayout(top)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSortingEnabled(True)
        v.addWidget(self.table, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.b_park = QPushButton("Park selected")
        self.b_back = QPushButton("Restore selected")
        self.b_all = QPushButton("Restore everything")
        self.b_sml = QPushButton("Open Smart Morph Loader")
        self.b_sml.setVisible(bool(morphpacks.find_manager(win.settings, win.daz_library_roots())))
        self.auto = QComboBox()
        for label, key in (("Ask before restoring a parked pack", "ask"),
                           ("Restore parked packs without asking", "always"),
                           ("Never restore when sending", "never")):
            self.auto.addItem(label, key)
        self.auto.setCurrentIndex(max(0, self.auto.findData(win.settings.get("morph_auto_restore", "ask"))))
        self.auto.setToolTip("What Send to DAZ does when the item needs a parked pack")
        close = QPushButton("Close")
        for b in (self.b_park, self.b_back, self.b_all, self.b_sml):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.auto)
        row.addWidget(close)
        v.addLayout(row)
        self.b_park.clicked.connect(lambda: self.move_selected("park"))
        self.b_back.clicked.connect(lambda: self.move_selected("restore"))
        self.b_all.clicked.connect(self.restore_all)
        self.b_sml.clicked.connect(self.open_manager)
        close.clicked.connect(self.accept)
        self.auto.currentIndexChanged.connect(self._save_auto)
        self.lib.currentIndexChanged.connect(self.reload)
        for c in (self.fig, self.state):
            c.currentIndexChanged.connect(self.refill)
        self.find.textChanged.connect(self.refill)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.reload()

    # -- data
    def vault(self) -> str:
        d = self.lib.currentData()
        return d[1] if d else ""

    def reload(self):
        self._stop_workers()
        d = self.lib.currentData()
        self.packs = self.mp.list_packs(d[0], d[1]) if d else []
        cur = self.fig.currentData()
        self.fig.blockSignals(True)
        self.fig.clear()
        self.fig.addItem("All figures", "")
        for f in sorted({p.figure for p in self.packs}):
            self.fig.addItem(f, f)
        self.fig.setCurrentIndex(max(0, self.fig.findData(cur)))
        self.fig.blockSignals(False)
        self.refill()
        self.counter = PackWorker(self.packs, self.vault(), "measure")
        self.counter.measured.connect(self._measured)
        self.counter.finished.connect(self._summary)
        self.counter.start()

    def shown(self):
        fig, st, q = self.fig.currentData(), self.state.currentData(), self.find.text().strip().lower()
        return [p for p in self.packs
                if (not fig or p.figure == fig)
                and (not st or p.parked == (st == "out"))
                and (not q or q in p.product.lower() or q in p.vendor.lower())]

    def refill(self):
        rows = self.shown()
        t = self.table
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        self._row = {}
        for i, p in enumerate(rows):
            first = QTableWidgetItem(p.product)
            first.setData(Qt.UserRole, p)
            t.setItem(i, 0, first)
            t.setItem(i, 1, QTableWidgetItem(p.vendor))
            t.setItem(i, 2, QTableWidgetItem(p.figure))
            self._row[p.key] = first
            for c in (3, 4, 5):
                t.setItem(i, c, QTableWidgetItem(""))
            self._paint(p)
        t.setSortingEnabled(True)
        self._summary()
        self._buttons()

    def _paint(self, p):
        first = self._row.get(p.key)
        if first is None:
            return
        r = first.row()
        st = self.table.item(r, 3)
        st.setText("Parked" if p.parked else ("Always installed" if p.protected else "Installed"))
        st.setForeground(QColor("#e0a040" if p.parked else ("#999999" if p.protected else "#77cc77")))
        if p.files >= 0:
            for c, val, text in ((4, p.files, _n(p.files)), (5, p.size, human_size(p.size))):
                it = self.table.item(r, c)
                it.setData(Qt.DisplayRole, text)
                it.setData(Qt.UserRole, val)
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def _measured(self, p):
        self._paint(p)

    def _summary(self):
        ins = [p for p in self.packs if not p.parked]
        out = [p for p in self.packs if p.parked]
        files = sum(max(p.files, 0) for p in ins)
        counting = any(p.files < 0 for p in self.packs)
        self.info.setText(
            "%s packs: %s installed, %s parked. DAZ Studio reads %s morph files from the installed packs%s. "
            "Vault: %s" % (_n(len(self.packs)), _n(len(ins)), _n(len(out)), _n(files),
                           " (still counting)" if counting else "", self.vault()))

    def selected(self):
        return [self.table.item(i.row(), 0).data(Qt.UserRole)
                for i in self.table.selectionModel().selectedRows()]

    def _buttons(self):
        sel = self.selected()
        busy = self.worker is not None
        self.b_park.setEnabled(not busy and any(not p.parked and not p.protected for p in sel))
        self.b_back.setEnabled(not busy and any(p.parked for p in sel))
        self.b_all.setEnabled(not busy and any(p.parked for p in self.packs))

    def _save_auto(self):
        self.win.settings["morph_auto_restore"] = self.auto.currentData()
        config.save(self.win.settings)

    # -- moving
    def move_selected(self, mode):
        sel = self.selected()
        todo = [p for p in sel if (p.parked if mode == "restore" else not p.parked and not p.protected)]
        self.run_move(todo, mode)

    def restore_all(self):
        self.run_move([p for p in self.packs if p.parked], "restore")

    def run_move(self, todo, mode):
        if not todo or self.worker is not None:
            return
        if mode == "park" and len(todo) > 1:
            if QMessageBox.question(
                    self, APP_NAME, "Park %d morph packs?\n\nThey are moved to\n%s\nand can be restored "
                    "any time. Figures already loaded in DAZ Studio keep their morphs until the scene "
                    "is reloaded." % (len(todo), self.vault())) != QMessageBox.Yes:
                return
        self._errors = []
        self.bar.setRange(0, len(todo))
        self.bar.setValue(0)
        self.bar.setVisible(True)
        self.worker = w = PackWorker(todo, self.vault(), mode)
        w.moved.connect(self._moved)
        w.progress.connect(lambda a, b: self.bar.setValue(a))
        w.finished.connect(self._move_done)
        self._buttons()
        w.start()

    def _moved(self, p, err):
        if err:
            self._errors.append("%s: %s" % (p.product, err))
        self._paint(p)

    def _move_done(self):
        self.worker = None
        self.bar.setVisible(False)
        self.refill()
        self.win.morph_packs_changed()
        if self._errors:
            QMessageBox.warning(self, APP_NAME, "Some packs could not be moved:\n\n" + "\n".join(self._errors[:12]))

    def open_manager(self):
        exe = self.mp.find_manager(self.win.settings, self.win.daz_library_roots())
        if exe:
            QDesktopServices.openUrl(QUrl.fromLocalFile(exe))

    def _stop_workers(self):
        for w in (self.counter, self.worker):
            if w is not None:
                w.stop()
                w.wait(4000)
        self.counter = None

    def done(self, r):
        if self.worker is not None:      # a move is running: let it finish first
            self.worker.wait()
        self._stop_workers()
        super().done(r)


class MissingWorker(QThread):
    """Reads DAZ items and looks up the files each one needs (see missing.py)."""
    batch = Signal(list)           # [(asset id, result, file time)]
    progress = Signal(int, int)

    def __init__(self, todo, roots, vaults=(), gentle=False, arrived=False):
        """``arrived``: read only the flagged items of which a missing file is there now."""
        super().__init__()
        self.arrived = arrived
        self.todo, self.roots, self.vaults = list(todo), list(roots), list(vaults)
        self.gentle = gentle             # background check: leave the drive room for other work
        self.away: list[str] = []        # libraries that could not be reached: nothing was called missing then
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        from .. import missing, morphpacks
        res = missing.Resolver(self.roots)
        parked = morphpacks.Parked(self.vaults)
        if self.arrived:
            idx = Index(config.DB_PATH)
            try:
                self.todo = missing.with_arrived_files(idx, res, lambda: self._stop)
            finally:
                idx.conn.close()
        out, last, unread = [], time.time(), []

        def send():
            """What was found, only as far as it is sure: a file on a drive that is off is not missing."""
            if unread or any(r["missing"] for _a, r, _m in out):
                unread.clear()
                idx = Index(config.DB_PATH)
                try:
                    self.away = missing.away(idx) or self.away
                finally:
                    idx.conn.close()
                if self.away:
                    out[:] = [x for x in out if not x[1]["missing"]]
            if out:
                self.batch.emit(list(out))

        for i, (aid, path) in enumerate(self.todo):
            if self._stop:
                break
            try:
                out.append((aid, missing.check_file(path, res, parked), os.path.getmtime(path)))
            except Exception:
                unread.append(aid)       # drive asleep, broken file: left unchecked, tried again later
            if self.gentle:
                time.sleep(0.004)
            if len(out) >= 200 or time.time() - last > 2:
                send()
                self.progress.emit(i + 1, len(self.todo))
                out.clear()
                last = time.time()
        send()
        self.progress.emit(len(self.todo), len(self.todo))


class PlaceWorker(QThread):
    """Copies files that lie in the wrong library folder to the right one (see placing.py)."""
    progress = Signal(int, int)

    def __init__(self, pairs):
        super().__init__()
        self.pairs, self._stop, self.result = pairs, False, (0, [])

    def stop(self):
        self._stop = True

    def run(self):
        from .. import placing
        try:
            self.result = placing.place(self.pairs, self.progress.emit, lambda: self._stop)
        except Exception as e:
            self.result = (0, [str(e)])


class LoadsWorker(QThread):
    """Reads what each loadable DAZ item puts in the scene, so a material can be matched to the
    item it belongs to, also when that is in another product (see bases.py)."""
    batch = Signal(list)           # [(asset id, items, file time)]
    progress = Signal(int, int)

    def __init__(self, todo):
        super().__init__()
        self.todo, self._stop = list(todo), False

    def stop(self):
        self._stop = True

    def run(self):
        out, last, reader, died = [], time.time(), None, 0
        for i, (aid, path) in enumerate(self.todo):
            if self._stop or died > 5:
                break
            try:
                when = os.path.getmtime(path)
                if reader is None and not getattr(sys, "frozen", False):
                    reader = bases.Reader()
                out.append((aid, reader.read(path) if reader else bases.read_loader(path), when))
            except Exception as e:       # drive asleep or file gone: tried again after the next scan
                if reader is not None and reader.proc.poll() is not None:
                    applog.log("base items: %s at %s" % (e, path))
                    reader, died = None, died + 1
            if len(out) >= 200 or time.time() - last > 2:
                self.batch.emit(out)
                self.progress.emit(i + 1, len(self.todo))
                out, last = [], time.time()
        if reader is not None:
            reader.close()
        if out:
            self.batch.emit(out)


class SceneWorker(QThread):
    """Reads new and changed scenes (see sceneindex.py)."""

    def __init__(self, folders):
        super().__init__()
        self.folders, self._stop, self.result = list(folders), False, {}

    def stop(self):
        self._stop = True

    def run(self):
        from .. import sceneindex
        index = Index(config.DB_PATH)
        try:
            self.result = sceneindex.update(index, self.folders, cancelled=lambda: self._stop)
        except Exception as exc:
            applog.log("scenes: %s" % exc)
        finally:
            index.conn.close()


class RemoveWorker(QThread):
    """Takes the items of removed library folders out of the list. No files are touched."""

    def __init__(self):
        super().__init__()
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        index = Index(config.DB_PATH)
        try:
            for lib_id in index.removing():
                index.remove_library(lib_id, cancelled=lambda: self._stop)
        except Exception as exc:                 # tried again at the next start
            applog.log("removing a folder: %r" % exc)
        finally:
            index.conn.close()


class DownloadsWorker(QThread):
    """Looks for downloads that are not installed yet, and how many of the missing files they hold."""
    found = Signal(list, int)

    def __init__(self, folder, roots, since, other):
        super().__init__()
        self.args, self._stop = (folder, roots, since, other), False

    def stop(self):
        self._stop = True

    def run(self):
        from .. import zipinstall
        try:
            got = zipinstall.new_downloads(*self.args, cancelled=lambda: self._stop)
            fills = 0
            if any(p.entries for p in got):
                index = Index(config.DB_PATH)
                try:
                    want = missing.missing_paths(index)
                finally:
                    index.conn.close()
                fills = len({e.rel.lower() for p in got if zipinstall.fills(p, want) for e in p.entries} & want)
        except Exception as exc:
            applog.log("downloads: %s" % exc)
            return
        if not self._stop:
            self.found.emit([p.path for p in got], fills)


class PictureFixWorker(QThread):
    """Works through the pictures flagged with "Fix picture"."""
    started_one = Signal(str, int)      # name, how many are still waiting
    message = Signal(str)
    done_one = Signal(str, str, str)    # asset id, state, what was done

    def __init__(self, blender, size, engine, shape, daz=""):
        super().__init__()
        self.blender, self.size, self.engine, self.shape, self.daz = blender, size, engine, shape, daz
        self.result = (0, 0)
        self._stop = False

    def _render(self, row):
        if not self.blender:
            return None
        render.render([row], self.blender, resource_dir(), max(768, self.size), self.engine,
                      cancelled=lambda: self._stop, shape=self.shape)
        p = render.rendered_path(row.id)
        return p if os.path.isfile(p) else None

    def run(self):
        idx = Index(config.DB_PATH)
        try:
            self.result = picfix.run_queue(
                idx, self.blender, resource_dir(), on_start=self.started_one.emit,
                on_done=self.done_one.emit, on_message=self.message.emit,
                cancelled=lambda: self._stop, render=self._render, daz_exe=self.daz)
        except Exception as exc:
            applog.log("ERROR picture fix: %r" % exc)
        finally:
            idx.conn.close()


class _ThumbSignals(QObject):
    done = Signal(str, str)   # asset id, thumbnail path


class ThumbJob(QRunnable):
    def __init__(self, row: Row, size: int, signals: _ThumbSignals, model=None):
        super().__init__()
        self.row, self.size, self.signals, self.model = row, size, signals, model

    def run(self):
        m = self.model
        i = m.pos.get(self.row.id) if m is not None else 0
        lo, hi = m.window if m is not None else (0, 1 << 30)
        if i is None or not (lo - 300 <= i <= hi + 300):
            # scrolled past / filtered away before we got to it: skip the work
            self.signals.done.emit(self.row.id, "-")
            return
        try:
            p = thumbs.make_thumbnail(self.row, config.THUMB_DIR, self.size)
        except Exception:
            p = ""
        self.signals.done.emit(self.row.id, p)


def blurred_icon(icon: QIcon, size: int = 256) -> QIcon:
    """The picture shrunk to a few pixels and blown up again: shapes and colours only."""
    pm = icon.pixmap(size, size)
    small = pm.scaled(10, 10, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    pm = small.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out = QIcon(pm)
    out.addPixmap(pm, QIcon.Selected)
    return out


def count_text(window: tuple[int, int], total: int, noun: str = "item") -> str:
    """The line under the grid: 'Showing 25 - 36 of 35,056 items'."""
    plural = noun + ("" if total == 1 else "s")
    if total <= 0:
        return "No %ss to show" % noun
    lo, hi = window
    if hi >= total or lo < 0 or lo > hi:        # not known yet: the total alone
        if lo == 0 and hi >= total and total > 400:
            return "%s %s" % (_n(total), plural)
        lo, hi = max(0, lo), total - 1
    if lo == 0 and hi == total - 1:
        return "Showing all %s %s" % (_n(total), plural)
    return "Showing %s \u2013 %s of %s %s" % (_n(lo + 1), _n(hi + 1), _n(total), plural)


def visible_rows(view) -> tuple[int, int]:
    """First and last row on screen. The corners of the grid are often empty (the tiles
    are centred, with gaps between them), so the tiles are looked for across the whole
    width; when none is found nothing is treated as off screen."""
    vp = view.viewport().rect()

    def row_at(y):
        for x in range(vp.left() + 6, vp.right(), 20):
            r = view.indexAt(QPoint(x, y)).row()
            if r >= 0:
                return r
        return -1

    top = bot = -1
    for y in range(vp.top() + 4, vp.bottom(), 24):
        top = row_at(y)
        if top >= 0:
            break
    for y in range(vp.bottom() - 4, vp.top(), -24):
        for x in range(vp.right() - 6, vp.left(), -20):
            bot = view.indexAt(QPoint(x, y)).row()
            if bot >= 0:
                break
        if bot >= 0:
            break
    if top < 0 or bot < 0:
        return (0, 1 << 30)
    return (top, max(top, bot))


# ---------------------------------------------------------------- model
class AssetModel(QAbstractListModel):
    THUMB_RES = 256

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[Row] = []
        self.pos: dict[str, int] = {}
        self.icons: "OrderedDict[str, QIcon]" = OrderedDict()   # LRU, capped (27k icons = GBs)
        self.requested: set[str] = set()
        self._failed: dict[str, int] = {}
        self.blur_ids: set[str] = set()     # adult items shown blurred ("All, blur adult content")
        self.missing_ids: set[str] = set()  # DAZ items that need files which are not installed
        self.memory: dict[str, int] = {}    # what they need in a render, while the list is sorted by it
        self.lighter: dict[str, str] = {}   # and which of them have lighter copies
        self.blurred: dict[str, QIcon] = {}
        self._prod_blur: dict[str, bool] = {}
        self._prio = 0
        self.window = (0, 1 << 30)     # rows on screen, set by the view as it scrolls
        self.pool = QThreadPool.globalInstance()
        # Qt opens clips in the global pool: with a clip's card waiting in each of its threads, none would ever open
        self.clip_pool = QThreadPool(self)
        self.clip_pool.setMaxThreadCount(2)
        self.signals = _ThumbSignals()
        self.signals.done.connect(self._thumb_ready)
        blank = QPixmap(self.THUMB_RES, self.THUMB_RES)
        blank.fill(QColor(45, 45, 45))
        self.blank = QIcon(blank)
        self.drag_resolution = ""
        self.drag_target = "blender"
        self.library = None           # the Index: finds the item a dragged material is made for

    def is_blurred(self, r) -> bool:
        """Shown blurred: an adult item, or a product where at least half the items are,
        while "All, blur adult content" is chosen."""
        if not self.blur_ids or r is None:
            return False
        if r.type != "product":
            return r.id in self.blur_ids
        hit = self._prod_blur.get(r.id)
        if hit is None:
            ids = (r.meta or {}).get("item_ids") or []
            n = sum(1 for i in ids if i in self.blur_ids)
            hit = self._prod_blur[r.id] = bool(ids) and n * 2 >= len(ids)
        return hit

    def set_rows(self, rows: list[Row]):
        self.beginResetModel()
        self.rows = rows
        ids = getattr(rows, "ids", None)     # lazy results already know their ids
        self.pos = {x: i for i, x in enumerate(ids)} if ids is not None else \
            {r.id: i for i, r in enumerate(rows)}
        self.window = (0, 1 << 30)     # until the view says which rows are on screen
        self._prod_blur.clear()
        self._failed.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        if role == Qt.DisplayRole:
            return ("\u2605 " if r.favorite else "") + card_title(r.name, (r.meta or {}).get("product"))
        if role == Qt.DecorationRole:
            icon = self.icons.get(r.id)
            if icon is None:
                if r.id not in self.requested:
                    self.requested.add(r.id)
                    # newest request first: the tiles on screen now beat ones scrolled past
                    self._prio = min(self._prio + 1, 2 ** 30)
                    (self.clip_pool if picfix.clip_for(r) else self.pool).start(
                        ThumbJob(r, self.THUMB_RES, self.signals, self), self._prio)
                return self.blank
            self.icons.move_to_end(r.id)
            if self.is_blurred(r):
                b = self.blurred.get(r.id)
                if b is None:
                    if len(self.blurred) > self.ICON_CACHE:
                        self.blurred.clear()
                    b = self.blurred[r.id] = blurred_icon(icon)
                return b
            return icon
        if role == Qt.ToolTipRole:
            import html as _h
            sub = (" / " + r.subtype) if r.subtype else ""
            m = r.meta or {}
            lines = ["<b>%s</b>" % _h.escape(r.name),
                     _h.escape("%s%s  %s" % (TYPE_LABELS.get(r.type, r.type), sub, human_size(r.size)))]
            if m.get("product"):
                lines.append(_h.escape("Product: " + m["product"]))
            if m.get("figure"):
                lines.append(_h.escape("Fits: " + m["figure"]))
            if m.get("smart"):
                lines.append(_h.escape("Smart Content: " + m["smart"].replace("/", " > ")))
            if r.id in self.missing_ids:
                lines.append("<b style='color:#f08060'>Needs files that are not installed "
                             "(see Missing files on the right)</b>")
            if r.tags:
                lines.append(_h.escape("Tags: " + r.tags))
            img = None if self.is_blurred(r) else big_preview(r)
            pic = ('<img src="%s" width="256"><br>' % QUrl.fromLocalFile(img).toString()) \
                if img and os.path.isfile(img) else ""
            return "<div>%s%s</div>" % (pic, "<br>".join(lines))
        if role == BADGE_ROLE:
            if r.type == "video":
                return "\u25b6"
            badge = short_figure((r.meta or {}).get("figure", "")) if r.type in ("daz", "product") else ""
            if (r.meta or {}).get("clip"):        # has a preview clip to play
                badge = ("\u25b6 " + badge).strip()
            return badge
        if role == Qt.UserRole:
            return r
        if role == SUBTITLE_ROLE:
            size = self.memory.get(r.id)
            has = self.lighter.get(r.primary_path) if size else ""
            return ("%s%s \u00b7 " % (texmem.size_text(size), " (has a %s copy)" % has if has else "") if size else "") + card_subtitle(r)
        return None

    ICON_CACHE = 1500        # about 400 MB; a picture that is needed again is read from the thumbnail folder

    def picture(self, r) -> QIcon:
        """An item's picture for a list next to the grid. Without one yet: the blank one, and signals.done
        tells when it is there."""
        icon = self.icons.get(r.id)
        if icon is None:
            (self.clip_pool if picfix.clip_for(r) else self.pool).start(ThumbJob(r, self.THUMB_RES, self.signals), 2 ** 30)
            return self.blank
        return blurred_icon(icon, 64) if self.is_blurred(r) else icon

    def _thumb_ready(self, asset_id: str, path: str):
        if path == "-":           # skipped: ask again if it comes back into view
            self.requested.discard(asset_id)
            i = self.pos.get(asset_id)
            lo, hi = self.window
            if i is not None and lo - 60 <= i <= hi + 60:
                # it is on screen after all (the view moved back, or the list changed
                # while the job waited): draw the tile again, which asks once more
                ix = self.index(i)
                self.dataChanged.emit(ix, ix, [Qt.DecorationRole])
            return
        if not path:              # could not be made now (drive busy, file locked): one more try later
            self._failed[asset_id] = self._failed.get(asset_id, 0) + 1
            # after that slowly, while it is on screen: the drive may be switched on again
            QTimer.singleShot(4000 if self._failed[asset_id] <= 2 else 30000, lambda a=asset_id: self._retry(a))
            return
        if path:
            self.blurred.pop(asset_id, None)
            pm = QPixmap(path)
            icon = QIcon(pm)
            icon.addPixmap(pm, QIcon.Selected)    # no blue/orange tint on selected tiles
            self.icons[asset_id] = icon
            while len(self.icons) > self.ICON_CACHE:
                old, _ = self.icons.popitem(last=False)
                self.requested.discard(old)
        i = self.pos.get(asset_id)
        if i is not None:
            ix = self.index(i)
            self.dataChanged.emit(ix, ix, [Qt.DecorationRole])

    def _retry(self, asset_id: str):
        self.requested.discard(asset_id)
        i = self.pos.get(asset_id)
        if i is not None:
            ix = self.index(i)
            self.dataChanged.emit(ix, ix, [Qt.DecorationRole])

    def invalidate(self, asset_ids=None):
        if asset_ids is None:
            self.icons.clear()
            self.requested.clear()
        else:
            for a in asset_ids:
                self.icons.pop(a, None)
                self.requested.discard(a)

    # drag and drop: real files for Blender / DAZ / Explorer, ids for our own sidebar
    def flags(self, index):
        f = super().flags(index)
        return f | Qt.ItemIsDragEnabled if index.isValid() else f

    def mimeTypes(self):
        return ["text/uri-list", ASSET_MIME]

    def mimeData(self, indexes):
        """Blender gets a small .alasset file per asset (the add-on applies it to the
        object under the mouse); DAZ, Explorer and other apps get the real files.
        Hold Shift while dragging to always drag the real files."""
        md = QMimeData()
        urls, ids = [], []
        raw = bool(QApplication.keyboardModifiers() & Qt.ShiftModifier)
        daz = self.drag_target == "daz"
        made_for, rows = {}, [self.rows[ix.row()] for ix in indexes]
        by_listener, taken = False, set()
        if self.library is not None and not raw:
            try:
                win = self.parent()
                page = itempage.base(win) if isinstance(win, MainWindow) else None
                whole = with_companions(self.library, rows, lambda: page)
                if daz:
                    # DAZ Studio would take the shape alone, without its person: it gets no files, so AssetView sends all
                    by_listener = len(whole) > len(rows)
                else:
                    if len(whole) > len(rows):
                        rows = [r for part in bridge.send_order(whole, "blender") for r in part]
                    made_for = bases.for_blender(self.library, rows[:12], page)
            except (OSError, ValueError, sqlite3.Error):        # a drag must always start
                applog.log("drag: the item of a material could not be looked up")
        dragged = {self.rows[ix.row()].id for ix in indexes}
        for r in rows:
            if r.type == "product":
                continue
            if r.id in dragged:
                ids.append(r.id)
            if daz and not raw:
                # DAZ loads .duf / Poser files dropped on it by itself; everything else
                # goes through the AssetLoom Listener when the drop lands outside AssetLoom
                if r.type in ("daz", "poser") and not by_listener:
                    urls.append(QUrl.fromLocalFile(r.primary_path))
                continue
            if not raw and r.type in BLENDER_TYPES:
                try:
                    res = self.drag_resolution if (self.drag_resolution and
                                                    self.drag_resolution in
                                                    r.meta.get("res_maps", {})) else ""
                    urls.append(QUrl.fromLocalFile(bridge.drag_file(r, res, options=made_for.get(r.id), taken=taken)))
                    continue
                except OSError:
                    pass
            paths = list(r.maps.values()) if r.type == "material" else [r.primary_path]
            urls += [QUrl.fromLocalFile(p) for p in paths]
        if urls:
            md.setUrls(urls)
        md.setText("\n".join(self.rows[ix.row()].name for ix in indexes))
        md.setData(ASSET_MIME, "\n".join(ids).encode())
        return md


def with_companions(index, rows, page) -> list:
    """``rows``, each character that is only a shape followed by its head and skin: "Ivie Body Apply" stands for Ivie
    in the list, and those are files of their own. On its own page (``page()``) the shape alone can be meant."""
    out = list(rows)
    shapes = [r for r in rows if r.subtype in ("Shape Preset", "Properties Preset")]
    here = page() if shapes else None
    for r in shapes:
        if not (here and here.id == r.id):
            i = out.index(r) + 1
            out[i:i] = [x for x in parts.companions(index, r, [x.id for x in rows]) if x not in out]
    return out


class AssetView(QListView):
    """The grid. Knows where drags go: with 'Drag to: DAZ Studio', a tile dropped outside
    AssetLoom (on the DAZ window) is sent to DAZ through the Listener, unless DAZ already
    took the dropped .duf itself."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        # by pixel, not by row: by row one wheel step jumped three whole rows of cards
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(40)
        self._wheel_left = 0.0

    def wheel_step(self) -> float:
        """Pixels one mouse-wheel step moves the grid (Settings > General > Mouse wheel)."""
        try:
            rows = float(self.main.settings.get("scroll_rows", 0.5))
        except (TypeError, ValueError):
            rows = 0.5
        return max(0.05, min(5.0, rows)) * max(40, self.gridSize().height() or self.iconSize().width() + 62)

    def wheelEvent(self, e):
        if e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return super().wheelEvent(e)
        if not e.pixelDelta().isNull():          # touchpad: already in pixels
            move = float(e.pixelDelta().y())
        else:
            move = e.angleDelta().y() / 120.0 * self.wheel_step()
        if not move:
            return super().wheelEvent(e)
        move += self._wheel_left                  # keep fractions of a pixel for the next step
        self._wheel_left = move - int(move)
        sb = self.verticalScrollBar()
        sb.setValue(sb.value() - int(move))
        e.accept()

    def fit_columns(self):
        """Spread the columns over the full width, so there is no empty strip on the right."""
        base = self.iconSize().width() + 24
        # leave room for the view's own spacing, or the row is a few pixels too wide
        w = self.viewport().width() - 2 * self.spacing() - 6
        cols = max(1, w // base)
        size = QSize(max(base, w // cols), self.iconSize().width() + 62)
        if size != self.gridSize():
            self.setGridSize(size)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_columns()
        t = getattr(self.main, "_win_timer", None)
        if t is not None:
            t.start()

    def keyPressEvent(self, e):
        # Space would otherwise toggle the selection; F would jump to an item starting with F
        if e.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
            if e.key() == Qt.Key_Space:
                self.main.quick_look()
                return
            if e.key() == Qt.Key_F:
                self.main._toggle_fav_selected()
                return
            if e.key() == Qt.Key_O:
                self.main.add_to_outfit()
                return
        super().keyPressEvent(e)

    def startDrag(self, actions):
        indexes = [ix for ix in self.selectedIndexes() if ix.isValid()]
        if not indexes:
            return
        model = self.model()
        model.drag_target = self.main.settings.get("drag_target", "blender")
        md = model.mimeData(indexes)
        drag = QDrag(self)
        drag.setMimeData(md)
        icon = indexes[0].data(Qt.DecorationRole)
        if isinstance(icon, QIcon):
            drag.setPixmap(icon.pixmap(96, 96))
        result = drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.CopyAction)
        if model.drag_target != "daz" or result != Qt.IgnoreAction:
            return
        from PySide6.QtGui import QCursor
        pos = QCursor.pos()
        widget = QApplication.widgetAt(pos)
        if widget is not None and widget.window() is self.window():
            return                      # dropped back inside AssetLoom: nothing to do
        rows = [ix.data(Qt.UserRole) for ix in indexes]
        self.main.send_rows(rows, "daz")


def short_figure(fig: str) -> str:
    """'Genesis 8.1 Female' -> 'G8.1F'."""
    if not fig:
        return ""
    return (fig.replace("Genesis ", "G").replace(" Female", "F").replace(" Male", "M")
            .replace("Victoria ", "V").replace("Michael ", "M"))


def big_preview(r) -> str:
    """The largest picture we have for a hover tooltip (a fixed picture, then DAZ .tip.png)."""
    if picfix.fixed_picture(r.id):
        return picfix.fixed_path(r.id)
    base = os.path.splitext(r.primary_path)[0]
    for cand in (base + ".tip.png", r.primary_path + ".tip.png"):
        if os.path.isfile(cand):
            return cand
    rendered = render.rendered_path(r.id)
    if os.path.isfile(rendered):
        return rendered
    return thumbs.thumb_path(config.THUMB_DIR, r.id, 256)


def quick_look_image(r) -> str:
    """Biggest picture for Quick look: DAZ .tip.png, a render, the asset's own image,
    the DAZ product picture, then the thumbnail."""
    cands = [picfix.fixed_picture(r.id)]
    if r.type != "product":
        base = os.path.splitext(r.primary_path)[0]
        cands += [base + ".tip.png", r.primary_path + ".tip.png", render.rendered_path(r.id)]
        if r.type in ("hdri", "image"):
            cands.append(r.primary_path)
        if r.preview:
            cands.append(r.preview)
    if (r.meta or {}).get("product_image"):
        cands.append(r.meta["product_image"])
    cands.append(thumbs.thumb_path(config.THUMB_DIR, r.id, 256))
    for c in cands:
        if c and os.path.isfile(c) and not c.lower().endswith((".hdr", ".exr")):
            return c
    return ""


class QuickLook(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.Tool | Qt.FramelessWindowHint)
        self.win = win
        self.setStyleSheet("QDialog{background:#1b1b1b;border:1px solid #444}")
        lay = QVBoxLayout(self)
        self.img = MediaView()
        self.cap = QLabel(alignment=Qt.AlignCenter, wordWrap=True)
        self.cap.setStyleSheet("color:#ccc")
        lay.addWidget(self.img, 1)
        lay.addWidget(self.cap)

    def show_row(self, r):
        scr = self.win.screen().availableGeometry()
        box = QSize(int(scr.width() * 0.6), int(scr.height() * 0.7))
        path = quick_look_image(r)
        clip = picfix.clip_for(r)
        pm = picture(path) if path else QPixmap()
        self.img.setMinimumSize(0, 0)
        if self.win.d_preview.is_playing():       # one clip at a time
            self.win.d_preview.toggle()
        if clip and os.path.isfile(clip):
            # a clip plays big; the picture only decides the shape of the box
            shape = pm.size() if not pm.isNull() else QSize(16, 9)
            self.img.setMinimumSize(shape.scaled(box, Qt.KeepAspectRatio))
            self.img.show_clip(clip, box)
        elif pm.isNull():
            self.img.setText("No preview")
        else:
            if pm.width() < 512 and pm.height() < 512:     # small DAZ icons: scale up a bit
                pm = pm.scaled(pm.size() * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.img.setPixmap(fitted(pm, box, self.devicePixelRatioF()))
        self._row = r.id
        if r.type in ("hdri", "image") and not picfix.fixed_picture(r.id) and path == thumbs.thumb_path(config.THUMB_DIR, r.id, 256):
            self._read_big(r, box)
        m = r.meta or {}
        bits = [(m.get("category") or r.subtype or r.type).replace("/", " / "), m.get("figure"), m.get("product")]
        self.cap.setText("<b>%s</b><br>%s" % (html.escape(r.name),
                         html.escape("  \u00b7  ".join(b for b in bits if b))))
        self.adjustSize()
        g = self.frameGeometry()
        g.moveCenter(self.win.frameGeometry().center())
        self.move(g.topLeft())
        self.show()
        self.raise_()

    def _read_big(self, r, box):
        """An EXR or HDR picture takes a moment to read: the small one is shown until then."""
        from .tools import _Task

        def done(path):
            if self._row != r.id or not self.isVisible() or isinstance(path, Exception) or not path:
                return
            pm = picture(path)
            if not pm.isNull():
                self.img.setPixmap(fitted(pm, box, self.devicePixelRatioF()))
                self.adjustSize()
                g = self.frameGeometry()
                g.moveCenter(self.win.frameGeometry().center())
                self.move(g.topLeft())
        self._big_task = _Task(lambda task: thumbs.big_copy(r.primary_path, config.THUMB_DIR, r.id))
        self._big_task.sig.done.connect(done)
        QThreadPool.globalInstance().start(self._big_task)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Space, Qt.Key_Escape):
            self.img.stop()
            self.hide()
        elif k == Qt.Key_M and self.img.clip:      # sound on / off
            self._muted = not getattr(self, "_muted", True)
            self.img.set_muted(self._muted)
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            v = self.win.view
            QApplication.sendEvent(v, e)
            ix = v.currentIndex()
            if ix.isValid():
                self.show_row(self.win.model.rows[ix.row()])
        else:
            super().keyPressEvent(e)


def _tell_twins_apart(cards):
    """The same product installed for two figures gives two cards with one name
    ("Love2", "Love2"): add the figure so they can be told apart."""
    from collections import Counter
    seen = Counter(c.name.lower() for c in cards)
    for c in cards:
        fig = c.meta.get("figure")
        if seen[c.name.lower()] > 1 and fig and fig.lower() not in c.name.lower():
            c.name = "%s (%s)" % (c.name, fig)
    return cards


def group_products_fast(index, ids):
    """Same cards as :func:`group_products`, straight from the database: only the few
    facts a card needs are read, so 250,000 items group in about a second."""
    from collections import Counter, OrderedDict
    import hashlib
    conn = index.conn
    with conn:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _pids(id TEXT PRIMARY KEY)")
        conn.execute("DELETE FROM _pids")
        conn.executemany("INSERT OR IGNORE INTO _pids VALUES (?)", ((i,) for i in ids))
    groups: "OrderedDict[str, dict]" = OrderedDict()
    other_ids = []
    for (aid, typ, sub, d, lib, size, mtime, preview, prod, sku, fig, cover, store, fav, rating, arts, pdir) in conn.execute(
            "SELECT a.id, a.type, a.subtype, a.dir, a.library_id, a.size, a.mtime, a.preview, "
            "json_extract(a.meta, '$.product'), json_extract(a.meta, '$.sku'), "
            "json_extract(a.meta, '$.figure'), json_extract(a.meta, '$.product_image'), "
            "json_extract(a.meta, '$.store'), u.favorite, u.rating, json_extract(a.meta, '$.artists'), "
            "json_extract(a.meta, '$.product_dir') "
            "FROM _pids p JOIN assets a ON a.id = p.id LEFT JOIN user_data u ON u.asset_id = a.id"):
        if typ not in ("daz", "poser"):
            other_ids.append(aid)
            continue
        key = (prod + "\x01" + (sku or pdir or "")) if prod else ("\x00" + d)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"ids": [], "figs": Counter(), "cats": Counter(), "size": 0, "mtime": 0,
                               "fav": False, "rating": 0, "first": aid, "dir": d, "lib": lib,
                               "prod": prod or "", "sku": sku or "", "cover": cover, "store": store or "",
                               "preview": None, "artists": arts, "pdir": pdir}
        g["ids"].append(aid)
        if fig:
            g["figs"][fig] += 1
        if sub:
            g["cats"][sub] += 1
        g["size"] += size or 0
        g["mtime"] = max(g["mtime"], mtime or 0)
        g["fav"] = g["fav"] or bool(fav)
        g["rating"] = max(g["rating"], rating or 0)
        if preview and not g["preview"]:
            g["preview"] = preview
    cards = []
    for key, g in groups.items():
        img = g["cover"] or g["preview"]
        cats = [c for c, _ in g["cats"].most_common()]
        meta = {"is_product": True, "count": len(g["ids"]), "product": g["prod"], "store": g["store"],
                "artists": json.loads(g["artists"]) if g["artists"] else [], "sku": g["sku"],
                "figure": g["figs"].most_common(1)[0][0] if g["figs"] else "",
                "categories": cats, "product_image": g["cover"], "item_ids": g["ids"],
                "folder": g["pdir"] or ("" if g["prod"] else g["dir"])}
        cards.append(Row(
            id="product-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16],
            library_id=g["lib"], type="product", subtype=", ".join(cats[:2]),
            name=g["prod"] or os.path.basename(g["dir"]) or g["dir"], dir=g["dir"],
            primary_path=img or "", files=[], maps={}, formats=[], exts=[], preview=img,
            resolution="", size=g["size"], mtime=g["mtime"], meta=meta,
            favorite=g["fav"], tags="", rating=g["rating"]))
    cards.sort(key=lambda c: (not c.name.strip(' !_-.#@~+*()[]'), c.name.strip(' !_-.#@~+*()[]').lower()))
    _tell_twins_apart(cards)
    return cards + index.get_many(other_ids)


def _all_cards(index, ids):
    """The product cards of the whole library, hidden items included: the same until a scan changes
    something, so they are kept."""
    def make():
        have = set(ids)
        off = index.marked_ids("hidden") - have
        if off and index.hide_copies:
            off -= {r[0] for r in index.conn.execute("SELECT asset_id FROM asset_copies")}
        return group_products_fast(index, list(ids) + sorted(off))
    return index._cached("cards", make)


def warm_products(index) -> None:
    """Make the product cards ahead of time (in the scan's thread), so that the Products view opens at once."""
    _all_cards(index, index.search(lazy=True, hide_copies=index.hide_copies).ids)


def products_of_everything(index, ids):
    """The product cards of the whole library. Favorites, ratings and hidden items can change any time,
    so they are looked up; hiding an item only makes the card of its own product again."""
    from dataclasses import replace
    rows = _all_cards(index, ids)
    hidden = index.marked_ids("hidden")
    if hidden:
        out = []
        for c in rows:
            own = c.meta["item_ids"] if c.type == "product" else (c.id,)
            if hidden.isdisjoint(own):
                out.append(c)
                continue
            left = [i for i in own if i not in hidden]
            if left:
                out += [replace(x, name=c.name) for x in group_products_fast(index, left)]
        rows = out
    marks = {r[0]: (r[1], r[2]) for r in index.conn.execute(
        "SELECT asset_id, favorite, COALESCE(rating, 0) FROM user_data WHERE favorite = 1 OR rating > 0")}
    for c in rows:
        own = [marks[i] for i in (c.meta["item_ids"] if c.type == "product" else (c.id,)) if i in marks] if marks else ()
        c.favorite = any(f for f, _r in own)
        c.rating = max((r for _f, r in own), default=0)
    return list(rows)


def group_products(rows):
    """One synthetic card per DAZ product; items without product info are grouped by
    their folder. Non-DAZ assets pass through unchanged."""
    from collections import Counter, OrderedDict
    groups: "OrderedDict[str, list]" = OrderedDict()
    out = []
    for r in rows:
        if r.type not in ("daz", "poser"):
            out.append(r)
            continue
        m0 = r.meta or {}
        key = (m0.get("product", "") + "\x01" + (m0.get("sku") or m0.get("product_dir", ""))) \
            if m0.get("product") else ("\x00" + r.dir)
        groups.setdefault(key, []).append(r)
    cards = []
    for key, items in groups.items():
        first = items[0]
        m = first.meta or {}
        name = m.get("product") or os.path.basename(first.dir) or first.dir
        figs = Counter((x.meta or {}).get("figure") for x in items if (x.meta or {}).get("figure"))
        cats = Counter(x.subtype for x in items if x.subtype)
        img = m.get("product_image") or next((x.preview for x in items if x.preview), None)
        meta = {"is_product": True, "count": len(items), "product": m.get("product", ""),
                "store": m.get("store", ""), "artists": m.get("artists", []), "sku": m.get("sku", ""),
                "figure": figs.most_common(1)[0][0] if figs else "",
                "categories": [c for c, _ in cats.most_common()], "product_image": m.get("product_image"),
                "item_ids": [x.id for x in items], "folder": first.dir if not m.get("product") else ""}
        cards.append(Row(
            id="product-" + __import__("hashlib").sha1(key.encode("utf-8")).hexdigest()[:16],
            library_id=first.library_id, type="product",
            subtype=", ".join(meta["categories"][:2]), name=name, dir=first.dir,
            primary_path=img or first.primary_path, files=[], maps={}, formats=[], exts=[],
            preview=img, resolution="", size=sum(x.size for x in items),
            mtime=max(x.mtime for x in items), meta=meta,
            favorite=any(x.favorite for x in items), tags="",
            rating=max((x.rating for x in items), default=0)))
    cards.sort(key=lambda c: (not c.name.strip(' !_-.#@~+*()[]'), c.name.strip(' !_-.#@~+*()[]').lower()))
    _tell_twins_apart(cards)
    return cards + out


def card_subtitle(r) -> str:
    if r.type == "product":
        m = r.meta
        bits = ["%d item%s" % (m["count"], "" if m["count"] == 1 else "s")]
        if m.get("categories"):
            bits.append(m["categories"][0])
        if m.get("store"):
            bits.append(m["store"])
        return " \u00b7 ".join(bits)
    s = _card_subtitle(r)
    return ("%s  %s" % (stars(r.rating), s)) if getattr(r, "rating", 0) else s


def _card_subtitle(r) -> str:
    noun = TYPE_NOUN.get(r.type, r.type)
    if r.type in ("daz", "poser"):
        prod = (r.meta or {}).get("product")
        return ("%s \u00b7 %s" % (r.subtype or noun, prod)) if prod else (r.subtype or noun)
    if r.type in ("material",):
        return "%s \u00b7 %d Files" % (noun, len(r.files))
    fmt = (r.formats[0][1:].upper() if r.formats else "")
    return ("%s \u00b7 %s" % (noun, fmt)) if fmt else noun


def _n(count) -> str:
    """244013 -> "244,013": counts are easier to read with separators."""
    return format(int(count or 0), ",")


_NUMBER_NAME = re.compile(r"^[\W_]*\d{1,4}[A-Za-z]?[\W_]*$")


def card_title(name: str, product: str | None) -> str:
    """Name shown on a card. A bare number ('01', '12b') says nothing by itself,
    so the product it belongs to goes in front: 'Stylized Walking Poses 01'."""
    if product and _NUMBER_NAME.match(name or "") and product.lower() not in name.lower():
        return "%s %s" % (product, name.strip())
    return name


class CardDelegate(QStyledItemDelegate):
    """Asset tile: rounded thumbnail, name, and a grey 'PBR Material \u00b7 7 Files' line."""

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        icon_size = option.decorationSize.width()
        rect = option.rect.adjusted(4, 4, -4, -4)
        extra = max(0, rect.width() - (icon_size + 16))
        rect.adjust(extra // 2, 0, -(extra - extra // 2), 0)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            painter.setPen(QPen(QColor("#d9822b") if selected else QColor(90, 90, 90), 2))
            painter.setBrush(QColor(255, 255, 255, 12))
            painter.drawRoundedRect(rect, 8, 8)
        img_rect = QRect(rect.x() + (rect.width() - icon_size) // 2, rect.y() + 4,
                         icon_size, icon_size)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon):
            path = QPainterPath()
            path.addRoundedRect(img_rect, 6, 6)
            painter.setClipPath(path)
            icon.paint(painter, img_rect, Qt.AlignCenter, QIcon.Normal)
            painter.setClipping(False)
        badge = index.data(BADGE_ROLE)
        if badge and icon_size >= 72:
            bf = QFont(option.font)
            bf.setPointSizeF(max(7.0, option.font.pointSizeF() - 2))
            bf.setBold(True)
            painter.setFont(bf)
            bw = painter.fontMetrics().horizontalAdvance(badge) + 10
            br = QRect(img_rect.right() - bw - 4, img_rect.y() + 4, bw, 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(20, 20, 20, 190))
            painter.drawRoundedRect(br, 4, 4)
            painter.setPen(QColor("#f0b060"))
            painter.drawText(br, Qt.AlignCenter, badge)
        row = index.data(Qt.UserRole)
        if row is not None and row.id in getattr(index.model(), "missing_ids", ()):
            mr = QRect(img_rect.x() + 4, img_rect.y() + 4, 22, 22)     # top left: files missing
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(200, 60, 40, 235))
            painter.drawEllipse(mr)
            mf = QFont(option.font)
            mf.setBold(True)
            painter.setFont(mf)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(mr, Qt.AlignCenter, "!")
        name = index.data(Qt.DisplayRole) or ""
        sub = index.data(SUBTITLE_ROLE) or ""
        tx = QRect(img_rect.x(), img_rect.bottom() + 4, img_rect.width(), 18)   # under the picture
        f = QFont(option.font)
        painter.setFont(f)
        painter.setPen(QColor(230, 230, 230))
        fm = painter.fontMetrics()
        # cut long names in the middle: products often differ only at the end
        painter.drawText(tx, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideMiddle, tx.width()))
        f2 = QFont(option.font)
        f2.setPointSizeF(max(7.0, f.pointSizeF() - 1.5))
        painter.setFont(f2)
        painter.setPen(QColor(150, 150, 150))
        sx = QRect(tx.x(), tx.bottom() + 1, tx.width(), 16)
        painter.drawText(sx, Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(sub, Qt.ElideRight, sx.width()))
        painter.restore()

    def sizeHint(self, option, index):
        s = option.decorationSize.width()
        return QSize(s + 24, s + 52)


def clean_copy(text: str) -> str:
    """What was selected in a label, as it should be pasted: real line breaks and spaces, and no invisible
    marks (long paths carry some, so that they can wrap)."""
    for a, b in (("\u2029", "\n"), ("\u2028", "\n"), ("\u00a0", " "), ("\u200b", "")):
        text = text.replace(a, b)
    return "\n".join(line.strip() for line in text.split("\n")).strip("\n")


class CopyLabel(QLabel):
    """A label whose text can be selected with the mouse and copied. Links still open with a click."""

    def __init__(self, text: str = "", **kw):
        super().__init__(text, **kw)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)

    def event(self, e):
        # Ctrl+C belongs to the window (it copies the item), unless text is selected here
        if e.type() == QEvent.ShortcutOverride and e.matches(QKeySequence.Copy) and self.hasSelectedText():
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Copy) and self.hasSelectedText():
            QApplication.clipboard().setText(clean_copy(self.selectedText()))
            e.accept()
            return
        super().keyPressEvent(e)

    def whole_text(self) -> str:
        t = self.text()
        rich = self.textFormat() == Qt.RichText or (self.textFormat() == Qt.AutoText and Qt.mightBeRichText(t))
        if rich:
            doc = QTextDocument()
            doc.setHtml(t)
            t = doc.toPlainText()
        return clean_copy(t)

    def menu(self) -> QMenu:
        m = QMenu(self)
        picked = clean_copy(self.selectedText())
        a = m.addAction("Copy", lambda: QApplication.clipboard().setText(picked))
        a.setEnabled(bool(picked))
        m.addAction("Copy all of this text", lambda: QApplication.clipboard().setText(self.whole_text()))
        return m

    def contextMenuEvent(self, e):
        self.menu().exec(e.globalPos())


class InnerList(QListWidget):
    """A list inside the scrolling details panel. The wheel scrolls this list only while
    the mouse is on its scrollbar or the strip right beside it; over the rest of the list
    the wheel keeps scrolling the panel, so going down the panel never gets stuck here."""
    STRIP = 56      # pixels beside the scrollbar that belong to the list

    def __init__(self):
        super().__init__()
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(16)
        self.setToolTip("Wheel next to this list's scrollbar scrolls the list;\n"
                        "anywhere else it scrolls the panel")

    def wheelEvent(self, e):
        sb = self.verticalScrollBar()
        near_bar = e.position().x() >= self.viewport().width() - self.STRIP
        if near_bar and sb.maximum() > 0:
            super().wheelEvent(e)
            e.accept()          # at its first or last entry the panel stays where it is
        else:
            e.ignore()          # handed to the panel around it


class SideTree(QTreeWidget):
    """Sidebar that accepts asset drops: onto a folder = move, onto a collection = add."""
    assets_dropped = Signal(object, list)   # item data, asset ids

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)

    def _target(self, e):
        it = self.itemAt(e.position().toPoint())
        d = it.data(0, Qt.UserRole) if it else None
        return d if d and d[0] in ("dir", "lib", "coll") else None

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasFormat(ASSET_MIME) else e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(ASSET_MIME) and self._target(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        d = self._target(e)
        if d and e.mimeData().hasFormat(ASSET_MIME):
            ids = bytes(e.mimeData().data(ASSET_MIME)).decode().split("\n")
            e.acceptProposedAction()
            self.assets_dropped.emit(d, ids)


class DragFileLabel(QLabel):
    """A tile you can drag out of the app: drops the file into Blender, Explorer..."""

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.OpenHandCursor)
        self.setFixedSize(150, 130)
        self.setStyleSheet("QLabel{background:#2e2e2e;border:2px dashed #666;border-radius:10px;"
                           "color:#ddd}")
        self.setText("\U0001F4E6\n\n" + os.path.basename(path))

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(self.path)])
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(self.grab())
        drag.exec(Qt.CopyAction)


class AddonInstallWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, exe: str, zip_path: str):
        super().__init__()
        self.exe, self.zip_path = exe, zip_path

    def run(self):
        from .. import blenderaddon
        try:
            ok, text = blenderaddon.install(self.exe, self.zip_path)
        except Exception as e:
            ok, text = False, str(e)
        applog.log("blender add-on: %s in %s: %s" % ("installed" if ok else "not installed", self.exe, text))
        self.done.emit(ok, text)


class AddonInstallDialog(QDialog):
    def __init__(self, zip_path: str, parent=None, blender: str = ""):
        super().__init__(parent)
        from .. import blenderaddon
        self.zip_path, self.worker, self._anyway = zip_path, None, False
        self.setWindowTitle("Install the Blender add-on")
        self.updates_itself = bool(config.load().get("addon_auto", True))
        lay = QVBoxLayout(self)
        t = QLabel("Install AssetLoom into Blender")
        t.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(t, 0, Qt.AlignCenter)
        self.which = QComboBox()
        for exe, ver in blenderaddon.blenders(blender):
            self.which.addItem("Blender " + ver, (exe, ver))
            self.which.setItemData(self.which.count() - 1, exe, Qt.ToolTipRole)
        self.b_install = QPushButton("Install")
        self.b_install.setDefault(True)
        self.b_install.setMinimumHeight(34)
        self.b_install.clicked.connect(self._install)
        self.which.currentIndexChanged.connect(self._show_state)
        self.which.setVisible(self.which.count() > 1)
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(self.which)
        top.addWidget(self.b_install)
        top.addStretch(1)
        lay.addLayout(top)
        self.state = QLabel("", wordWrap=True)
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.state)
        self._show_state()
        lay.addWidget(QLabel("Or drag the zip into your Blender window and say yes when Blender asks (Blender 4.2 "
                             "or newer).", wordWrap=True))
        lay.addWidget(DragFileLabel(zip_path, self), 0, Qt.AlignCenter)
        alt = QLabel("No drag and drop? In Blender: Edit > Preferences > Get Extensions > "
                     "\u2304 > Install from Disk, and pick the zip.", wordWrap=True)
        alt.setStyleSheet("color:#999")
        lay.addWidget(alt)
        row = QHBoxLayout()
        show = QPushButton("Show zip in folder")
        show.clicked.connect(lambda: bridge.reveal(zip_path))
        save = QPushButton("Save a copy...")
        save.clicked.connect(lambda: self._save(zip_path))
        close = QPushButton("Done")
        close.clicked.connect(self.accept)
        for b in (show, save):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.resize(480, 400)

    def _show_state(self, *_):
        from .. import blenderaddon
        self._anyway = False
        got = self.which.currentData()
        self.b_install.setEnabled(got is not None)
        if got is None:
            self.b_install.setText("Install")
            self.state.setText("No Blender 4.2 or newer found. Choose your blender.exe in Settings, or use the zip "
                               "below.")
            return
        have, new = blenderaddon.installed_version(got[1]), blenderaddon.zip_version(self.zip_path)
        self.b_install.setText("%s in Blender %s" % ("Install" if not have else "Reinstall" if have == new else
                                                     "Update", got[1]))
        self.state.setText("Version %s is not installed yet." % new if not have else
                           "Version %s is installed, the newest one. Nothing to do: AssetLoom updates it by itself." % have
                           if have == new and self.updates_itself else "Version %s is installed." % have if have == new else
                           "Version %s is installed, this is %s." % (have, new))

    def _install(self):
        from .. import blenderaddon
        got = self.which.currentData()
        if got is None or self.worker is not None:
            return
        if not self._anyway and blenderaddon.is_running():
            self._anyway = True
            self.b_install.setText("Install anyway")
            self.state.setText("Blender is open. Save your work and close Blender, then click again. If Blender stays "
                               "open, it can switch the add-on off again when it closes.")
            return
        self.b_install.setEnabled(False)
        self.which.setEnabled(False)
        self.state.setText("Installing. Blender runs in the background for a moment...")
        self.worker = w = AddonInstallWorker(got[0], self.zip_path)
        w.done.connect(self._installed)
        w.start()

    def _installed(self, ok: bool, text: str):
        from .. import blenderaddon
        self.worker.wait()
        self.worker = None
        self.which.setEnabled(True)
        self._show_state()
        if not ok:
            self.state.setText("That didn't work. Blender says:\n%s\n\nYou can still use the zip below." % text)
            return
        msg = ("Installed version %s. Start Blender: the AssetLoom tab is in the 3D View sidebar (press N)." % text)
        old = blenderaddon.old_style_copy(self.which.currentData()[1])
        if old:
            msg += "\nAn older copy is in the way. Remove it in Blender's Preferences > Add-ons, or delete " + old
        self.state.setText(msg)

    def done(self, r):
        if self.worker is None:             # not while Blender is writing the add-on
            super().done(r)

    def _save(self, zip_path):
        dest, _ = QFileDialog.getSaveFileName(self, "Save Blender add-on",
                                              os.path.expanduser("~/assetloom_bridge.zip"),
                                              "Zip (*.zip)")
        if dest:
            shutil.copyfile(zip_path, dest)


class DazInstallDialog(QDialog):
    """Puts the AssetLoom scripts into <DAZ library>/Scripts/AssetLoom, where DAZ Studio's
    Content Library shows them (with icons)."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Install the DAZ Studio scripts")
        lay = QVBoxLayout(self)
        t = QLabel("Install AssetLoom into DAZ Studio")
        t.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(t)
        lay.addWidget(QLabel(
            "The scripts go into your DAZ library's Scripts > AssetLoom folder, so they show up "
            "in DAZ Studio's Content Library (Scripts > AssetLoom):\n\n"
            "\u2022 AssetLoom Browser: search your whole AssetLoom library inside DAZ and apply "
            "materials (pick 1K/2K/4K, surfaces, Iray Uber, tiling, bump or displacement), load "
            ".duf content, import models with the right scale, set HDRIs as the environment.\n"
            "\u2022 AssetLoom Listener: double-click once per DAZ session. Then Send to DAZ and "
            "dragging tiles onto the DAZ window load straight into your scene.\n"
            "\u2022 AssetLoom Import Queue: loads whatever is waiting, on demand.\n"
            "\u2022 AssetLoom Send to Blender: sends the saved scene to Blender (Diffeomorphic).\n"
            "\u2022 AssetLoom Self-Test: checks the setup and writes a report (Help menu opens it).",
            wordWrap=True))
        self.roots = QComboBox()
        for r in main.daz_library_roots():
            self.roots.addItem(r, r)
        self.roots.addItem("Choose another folder...", "")
        lay.addWidget(QLabel("DAZ content library"))
        lay.addWidget(self.roots)
        tip = QLabel("Tip: in DAZ, right-click a script in the Content Library and pick "
                     "'Create Custom Action' to get a menu item or toolbar button for it.",
                     wordWrap=True)
        tip.setStyleSheet("color:#999")
        lay.addWidget(tip)
        row = QHBoxLayout()
        go = QPushButton("Install")
        go.setDefault(True)
        go.clicked.connect(self.install)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(go)
        lay.addLayout(row)
        self.resize(560, 380)

    def install(self):
        root = self.roots.currentData()
        if not root:
            root = QFileDialog.getExistingDirectory(self, "Pick your DAZ content library (the "
                                                          "folder that has People, Props...)")
            if not root:
                return
        dest = os.path.join(root, "Scripts", "AssetLoom")
        try:
            files = self.main.install_daz_scripts(dest)
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, "Couldn't write to %s:\n%s" % (dest, exc))
            return
        QMessageBox.information(self, APP_NAME, "Installed %d scripts in\n%s\n\nIn DAZ Studio: "
                                "Content Library > (your library) > Scripts > AssetLoom. "
                                "Double-click AssetLoom Listener once per session, and open "
                                "AssetLoom Browser whenever you want to pick assets inside DAZ."
                                % (len(files), dest))
        self.accept()


# ---------------------------------------------------------------- window
class _WatchSignal(QObject):
    changed = Signal(int)


class _UpdateSignal(QObject):
    found = Signal(object)


class MainWindow(QMainWindow):
    items_completed = Signal(int)        # so many items that missed files have them all now
    cards_came = Signal(int, bool)       # so many cards saved in Brave arrived, and whether they are the first
    new_checked = Signal(int, dict)      # so many items were installed, and missing.what_they_need of them

    def __init__(self):
        super().__init__()
        config.ensure_dirs()
        self.settings = config.load()
        self.index = Index(config.DB_PATH)
        self.scan_worker: ScanWorker | None = None
        self.analyze_worker: AnalyzeWorker | None = None
        self.render_worker: RenderWorker | None = None
        self.fix_worker: PictureFixWorker | None = None
        self._fix_name = ""
        self.online_win = None
        self.brave = None                    # listens for the cards saved in Brave
        self.cards_came.connect(self._cards_came)
        self.brave_timer = QTimer(self, singleShot=True, interval=1500)
        self.brave_timer.timeout.connect(self._listen_to_brave)
        self.brave_timer.start()
        self._online_view: dict = {}         # its search from the last run, until the page is opened
        self.filter = self._blank_filter()
        self.current: Row | None = None
        self.pending_after_scan = []
        self._scan_workers, self._scan_diffs, self._scan_mirrors = [], {}, False
        self._analyzed_once = False
        self._watch_scans: set[int] = set()          # libraries being rescanned because files changed
        self._watch_fruitless: dict[int, int] = {}   # such rescans in a row that found nothing
        self._watch_mute: dict[int, float] = {}      # library id -> ignore its changes until then
        self._watch_deferred: set[int] = set()       # changed during such a pause: check afterwards
        self.remove_worker = None
        self._face_tasks: dict = {}
        self.scan_queue: set[int] = set()
        self._files_busy = ""                            # what _file_job is doing now
        self._syncing, self._sync_again = None, False    # see sync_now
        self._moved_ids: set[str] = set()                # renamed or moved here, until a scan has read them
        self.scan_folders: dict[int, set | None] = {}    # what changed in those, None when it isn't known
        self.clipboard = None
        self.watcher = None
        self._watch_sig = _WatchSignal()
        self._watch_sig.changed.connect(self._library_changed)
        self._update_sig = _UpdateSignal()
        self._update_sig.found.connect(self._update_found)

        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.resize(1500, 900)
        self.setAcceptDrops(True)           # downloads dropped on the window are installed
        self._build_menu()
        self._build_toolbar()
        self._build_body()
        self.statusBar().showMessage("Ready")

        self.search_timer = QTimer(self, singleShot=True, interval=180)
        self.search_timer.timeout.connect(self.refresh)
        self.queue_timer = QTimer(self, interval=2000)
        self.queue_timer.timeout.connect(self._answer_blender)
        self.queue_timer.timeout.connect(self._look_for_arrivals)
        self.queue_timer.timeout.connect(self._update_status)
        self.queue_timer.start()
        self.sync_timer = QTimer(self, interval=10 * 60 * 1000)
        self.sync_timer.timeout.connect(lambda: self.settings.get("auto_sync") and self.sync_now(quiet=True))
        self.sync_timer.start()

        self._ensure_special_libraries()
        self.check_mirrors()        # the same library added from two places: show items once
        self.reload_sidebar()
        view = viewstate.load()             # as it was left, also after an update
        viewstate.restore(self, view)
        self.outfit.put(self.settings.get("outfit") or [], save=False)
        self.refresh()
        viewstate.go_back(self, view)
        self._settings_saved = dict(self.settings)
        self.view_timer = QTimer(self, interval=15000)
        self.view_timer.timeout.connect(self._keep_view)
        self.view_timer.start()
        special = {os.path.normcase(self.settings.get(k) or "") for k in ("created_dir", "downloads_dir")}
        if not [l for l in self.index.libraries() if os.path.normcase(l["path"]) not in special]:
            QTimer.singleShot(300, self.first_run)
            self._news_seen()               # everything is new to a new user
        elif self.settings.get("auto_sync"):
            QTimer.singleShot(1500, lambda: self.sync_now(quiet=True))
        self._offer_news()
        self._add_rating_keys()
        QTimer.singleShot(2500, self.start_watching)
        QTimer.singleShot(3000, self._after_repair)
        QTimer.singleShot(3000, self._tell_own_version)
        QTimer.singleShot(3500, lambda: cutoff.ask(self))
        QTimer.singleShot(8000, self.rescan_after_update)
        QTimer.singleShot(15000, self.resume_analyze)
        QTimer.singleShot(4000, self.refresh_daz_scripts)
        QTimer.singleShot(20000, self._auto_fix)      # flagged earlier and not finished
        self.backup_timer = QTimer(self, interval=60 * 60 * 1000)
        self.backup_timer.timeout.connect(self._auto_backup)
        self.backup_timer.start()
        QTimer.singleShot(40000, self._auto_backup)
        self.scene_worker = self.downloads_worker = self.looks_worker = None
        QTimer.singleShot(3000, self.finish_removing)        # the app was closed halfway
        self._new_zips: list[str] = []
        self._zips_fill = 0                 # how many of the missing files are in them
        QTimer.singleShot(120000, self.read_scenes)
        formulacheck.later(self, 180)
        self.downloads_timer = QTimer(self, interval=30 * 60 * 1000)
        self.downloads_timer.timeout.connect(self.look_in_downloads)
        self.downloads_timer.start()
        QTimer.singleShot(60000, self.look_in_downloads)
        if self.settings.get("check_updates", True) and self.settings.get("update_repo"):
            QTimer.singleShot(5000, lambda: self.check_updates(quiet=True))

    def _keep_view(self):
        """Settings and the view are saved while the app runs, not only when it is closed the normal way."""
        self.settings["group_by"] = self.group_combo.currentData()
        self.settings["sort"] = self.sort_combo.currentData()
        if self.settings != self._settings_saved:
            try:
                config.save(self.settings)
                self._settings_saved = json.loads(json.dumps(self.settings))
            except OSError as exc:
                applog.log("settings not saved: %s" % exc)
        viewstate.save(self)

    @staticmethod
    def _blank_filter():
        return {"types": [], "subtype": None, "library_id": None, "favorites": False,
                "collection_id": None, "dir_prefix": None, "extra": "", "picture_fix": None,
                "whole": False}

    def _ensure_special_libraries(self):
        for key in ("created_dir", "downloads_dir"):
            p = self.settings.get(key)
            if p:
                try:
                    services.ensure_library(self.index, p)
                except OSError:
                    pass
        if self.settings.get("team_dir") and os.path.isdir(self.settings["team_dir"]):
            services.ensure_library(self.index, self.settings["team_dir"], kind="team")

    # ------------------------------------------------------------ building
    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        self._act(m, "Add library folder...", lambda: self.add_library(), QKeySequence("Ctrl+O"))
        self._act(m, "Find DAZ content libraries", self.detect_daz_libraries)
        self._act(m, "Rescan all", lambda: self.rescan(), QKeySequence("F5"))
        m.addSeparator()
        self._act(m, "Install downloads (zip, rar, 7z)...", lambda: self.install_zips(), QKeySequence("Ctrl+I"))
        self.act_dl = m.addAction("Tell me about new zips in my Downloads folder")
        self.act_dl.setCheckable(True)
        self.act_dl.setChecked(bool(self.settings.get("watch_downloads", True)))
        self.act_dl.toggled.connect(self._toggle_downloads)
        m.addSeparator()
        self._act(m, "Import asset pack (.alpack)...", self.import_pack)
        self._act(m, "Export a catalog for my phone...", self.export_catalog)
        self._act(m, "Backups of tags, ratings and collections...", self.show_backups)
        m.addSeparator()
        self._act(m, "Settings...", self.open_settings, QKeySequence("Ctrl+,"))
        m.addSeparator()
        self._act(m, "Quit", self.close, QKeySequence.Quit)
        e = self.edit_menu = self.menuBar().addMenu("&Edit")
        self.undo_action = e.addAction("Undo")
        self.undo_action.setShortcut(QKeySequence.Undo)
        self.undo_action.triggered.connect(lambda _=False: self.undo())
        self.undo_action.setEnabled(False)
        self._undo: list[tuple[str, dict]] = []
        c = self.menuBar().addMenu("&Create")
        self._act(c, "PBR texture...", self.create_texture,
                  QKeySequence("Ctrl+T"))
        self._act(c, "3D model...", self.create_model,
                  QKeySequence("Ctrl+M"))
        self._act(c, "Text and designs on clothing...", lambda: self.open_designer())
        self._act(c, "Shape and fit of clothing...", lambda: self.open_tailor())
        self._act(c, "Upgrade for another Genesis model...", lambda: self.open_upgrade())
        o = self.menuBar().addMenu("&Online")
        self._act(o, "Browse online libraries...", self.open_online,
                  QKeySequence("Ctrl+Shift+L"))      # Ctrl+L is "Show in list"
        t = self.menuBar().addMenu("&Tools")         # what is used every day, then the rest by subject
        self._act(t, "What do I need to get?", lambda: self.show_wanted_products())
        self._act(t, "Look in my saved downloads for missing files...", self.show_saved_downloads)
        self._act(t, "Do I already own this?", self.show_owned, QKeySequence("Ctrl+Shift+O"))
        self._act(t, "Products I never use...", self.show_never_used)
        self._act(t, "What does this scene use?", lambda: self.show_scene_use())
        self._act(t, "Items I removed from my view", self.show_hidden_items)
        self._act(t, "Undo the last install...", self.undo_last_install)
        t.addSeparator()

        def switch(menu, text, on, slot, tip=""):
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(bool(on))
            act.setToolTip(tip)
            act.toggled.connect(slot)
            return act
        m = t.addMenu("Missing files")
        self._act(m, "Check this list", lambda: self.start_missing_check(False))
        self._act(m, "Check the whole library", lambda: self.start_missing_check(True))
        self._act(m, "Stop checking", self.stop_missing_check)
        self._act(m, "Find missing textures...", self.missing_textures)
        m.addSeparator()
        self.act_miss_auto = switch(m, "Check automatically", self.settings.get("missing_auto", True),
                                    self._toggle_missing_auto,
                                    "Checks the whole library in the background and keeps up with new items")
        m = t.addMenu("Pictures")
        self._act(m, "Fix picture of selection", lambda: self.flag_pictures(self.picture_rows()),
                  QKeySequence("Ctrl+Shift+F"))
        self._act(m, "Fix all flagged pictures now", lambda: self.start_picture_fix(retry=True))
        self._act(m, "Stop fixing pictures", self.stop_picture_fix)
        m.addSeparator()
        self._act(m, "Render thumbnails for selection", self.render_selected, QKeySequence("Ctrl+R"))
        self._act(m, "Render thumbnails for all models and materials", self.render_all)
        self._act(m, "Clear thumbnail cache", self.clear_thumbs)
        m.addSeparator()
        self.auto_fix_action = switch(m, "Start fixing as soon as a picture is flagged",
                                      self.settings.get("auto_fix_pictures", True), self._toggle_auto_fix)
        m = t.addMenu("Tags and ratings")
        self._act(m, "Tag / rate selection...", self.bulk_tag, QKeySequence("Ctrl+Shift+T"))
        self._act(m, "Auto-tag selection...", self.auto_tag)
        m = t.addMenu("Library folders")
        self._act(m, "Find duplicate files...", lambda: self._run_tool(DuplicatesDialog(self.index, self)))
        m.addSeparator()
        self.act_copies = switch(m, "Hide duplicate copies (\"Name (2)\")", self.settings.get("hide_copies", True),
                                 self._toggle_copies,
                                 "Files Windows named 'Something (2)' that sit next to the original")
        self.watch_action = switch(m, "Watch library folders for changes", self.settings.get("watch_folders", True),
                                   self._toggle_watch)
        self.dsf_action = switch(m, "Show DAZ support files",
                                 self.settings.get("include_dsf"), self._toggle_dsf)
        t.addSeparator()
        m = t.addMenu("DAZ Studio")
        self._act(m, "DAZ compatibility and Blender transfer...", lambda: self.open_compat(),
                  QKeySequence("Ctrl+Shift+D"))
        self._act(m, "Morph packs (park and restore)...", self.show_morph_packs)
        self._act(m, "DAZ library report...", self.daz_report)
        self._act(m, "What needs the most graphics memory?", self.show_heaviest)
        m.addSeparator()
        self._act(m, "Repair \"Duplicate Formulas Found\" now", lambda: formulacheck.start(self, asked=True))
        self._act(m, "Put repaired morph files back...", lambda: formulacheck.put_back(self))
        switch(m, "Repair duplicate formulas by itself", self.settings.get("fix_formulas", True),
               lambda on: self._save_switch("fix_formulas", on),
               "New morph files are checked after every scan. The original of a repaired file is kept")
        m.addSeparator()
        self._act(m, "Install DAZ Studio scripts...", self.export_daz_scripts)
        m = t.addMenu("Blender")
        self._act(m, "Add my library to Blender's Asset Browser...", lambda: self.to_asset_browser())
        m.addSeparator()
        self._act(m, "Install Blender add-on...", self.export_blender_addon)
        m = t.addMenu("Sync, team and AI")
        self._act(m, "Sync now (cloud and team)", lambda: self.sync_now(quiet=False))
        self._act(m, "Set up team folder...", self.setup_team)
        m.addSeparator()
        self._act(m, "Connect AI assistants (MCP)...", lambda: MCPDialog(resource_dir(), self).exec())
        self._act(m, "Open job queue folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(config.QUEUE_DIR)))
        for sub in t.findChildren(QMenu):
            sub.setToolTipsVisible(True)
        h = self.menuBar().addMenu("&Help")
        self._act(h, "What's new", self.show_news)
        self._act(h, "Pro Search syntax", lambda: SearchHelpDialog(self).show())
        self._act(h, "How to connect Blender and DAZ", self.show_help)
        self._act(h, "Keyboard shortcuts", self.show_shortcuts)
        h.addSeparator()
        self._act(h, "Open DAZ log", lambda: self._open_home_file("logs/daz.log"))
        self._act(h, "Open DAZ self-test report", lambda: self._open_home_file("logs/daz-selftest.txt"))
        h.addSeparator()
        self._act(h, "Update AssetLoom from a zip...", lambda: self.update_from_zip())
        self._act(h, "Check for updates", lambda: self.check_updates(quiet=False))
        self._act(h, "About", lambda: QMessageBox.about(
            self, APP_NAME, "%s %s\nA local 3D asset library for Blender and DAZ Studio.\n\n"
            "Online assets: Poly Haven (CC0, Powered by Poly Haven) and ambientCG (CC0)." %
            (APP_NAME, __version__)))

    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(shortcut)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _build_toolbar(self):
        # left rail: Local / Online / Create, like switching rooms
        rail = QToolBar("Sections", self)
        rail.setMovable(False)
        rail.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        rail.setIconSize(QSize(22, 22))
        rail.setStyleSheet("QToolBar{spacing:6px;padding:6px 2px}"
                           "QToolButton{min-width:56px;padding:6px 2px;border-radius:6px}"
                           "QToolButton:checked{background:#3a3a3a;color:#f0a050}")
        self.addToolBar(Qt.LeftToolBarArea, rail)
        group = QActionGroup(self)
        self.page_actions = []
        for i, (label, icon) in enumerate((("Local", "library"),
                                           ("Online", "online"),
                                           ("Create", "create"), ("Design", "design"), ("Tailor", "tailor"),
                                           ("Upgrade", "upgrade"), ("Animation", "animation"))):
            act = QAction(look.line_icon(icon), label, self, checkable=True)
            act.setChecked(i == 0)
            act.triggered.connect(lambda _c=False, i=i: self.show_page(i))
            group.addAction(act)
            rail.addAction(act)
            self.page_actions.append(act)

        tb = QToolBar("Main", self)
        tb.setMovable(False)
        self.addToolBar(tb)
        add = QPushButton(look.line_icon("add-folder"), " Add folder")
        add.clicked.connect(lambda: self.add_library())
        tb.addWidget(add)
        self.rescan_btn = QPushButton(look.line_icon("rescan"), " Rescan")
        self.rescan_btn.clicked.connect(lambda: self.rescan())
        tb.addWidget(self.rescan_btn)
        tb.addSeparator()
        self.search = QLineEdit(placeholderText="Search all assets...  try: hair figure:g9 rating>=4  "
                                                "or  oak type:material res:4k")
        self.search.setClearButtonEnabled(True)
        esc = QAction(self.search)
        esc.setShortcut(QKeySequence(Qt.Key_Escape))
        esc.setShortcutContext(Qt.WidgetShortcut)
        esc.triggered.connect(self.search.clear)
        self.search.addAction(esc)
        self.search.setMinimumWidth(420)
        self.search.textChanged.connect(self._search_typed)
        tb.addWidget(self.search)
        star = QToolButton(text="\u2606")
        star.setToolTip("Save this search with its filters")
        star.clicked.connect(self.save_search)
        tb.addWidget(star)
        helpb = QToolButton(text="?")
        helpb.setToolTip("Pro Search syntax")
        helpb.clicked.connect(lambda: SearchHelpDialog(self).show())
        tb.addWidget(helpb)
        f = QAction("Find", self)
        f.setShortcut(QKeySequence.Find)
        f.triggered.connect(lambda: (self.show_page(0), self.search.setFocus(),
                                     self.search.selectAll()))
        self.addAction(f)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(f)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addWidget(QLabel(" Size "))
        self.size_slider = QSlider(Qt.Horizontal, minimum=80, maximum=320,
                                   value=int(self.settings["thumb_size"]))
        self.size_slider.setFixedWidth(110)
        self.size_slider.valueChanged.connect(self._set_icon_size)
        tb.addWidget(self.size_slider)
        tb.addWidget(QLabel(" Drag to "))
        self.drag_combo = QComboBox()
        self.drag_combo.addItem("Blender", "blender")
        self.drag_combo.addItem("DAZ Studio", "daz")
        self.drag_combo.setToolTip(
            "Blender: drop tiles onto objects in the viewport.\n"
            "DAZ Studio: drop tiles anywhere on the DAZ window; materials go on the selected "
            "item's surfaces, models and HDRIs load into the scene (needs the AssetLoom "
            "Listener running in DAZ). DAZ content (.duf) always drags straight into DAZ.")
        self.drag_combo.setCurrentIndex(max(0, self.drag_combo.findData(
            self.settings.get("drag_target", "blender"))))
        self.drag_combo.currentIndexChanged.connect(
            lambda: self.settings.__setitem__("drag_target", self.drag_combo.currentData()))
        tb.addWidget(self.drag_combo)
        dz = QToolButton(text=" DAZ scripts ")
        dz.setToolTip("Install the AssetLoom scripts into your DAZ library")
        dz.clicked.connect(self.export_daz_scripts)
        tb.addWidget(dz)
        bl = QToolButton(text=" Blender add-on ")
        bl.setToolTip("Install the AssetLoom add-on in Blender, or update it")
        bl.clicked.connect(self.export_blender_addon)
        self.b_addon = bl
        QTimer.singleShot(5000, self._refresh_addon)
        tb.addWidget(bl)
        up = QToolButton(text=" Update ")
        up.setToolTip("Update AssetLoom with a zip of your own changes, or go back to the version before")
        up.clicked.connect(lambda: self.update_from_zip())
        tb.addWidget(up)
        settings = QToolButton(text="\u2699")
        settings.setToolTip("Settings")
        settings.clicked.connect(self.open_settings)
        tb.addWidget(settings)

    def _build_filter_bar(self) -> QWidget:
        bar = QWidget()
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(6, 4, 6, 2)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.crumbs = QLabel()
        self.crumbs.setTextFormat(Qt.RichText)
        self.crumbs.linkActivated.connect(self._crumb_clicked)
        self.crumbs.setStyleSheet("color:#bbb")
        # a long path must not make the whole window wider
        self.crumbs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.crumbs, 1)
        self.folder_search = QLineEdit(placeholderText="Search folder...")
        self.folder_search.setClearButtonEnabled(True)
        self.folder_search.setFixedWidth(200)
        self.folder_search.textChanged.connect(lambda: self.search_timer.start(180))
        top.addWidget(self.folder_search)
        lay.addLayout(top)
        self.left_out = QLabel()        # what the list does not show, on lines of its own: a narrow window cut it off
        self.left_out.setTextFormat(Qt.RichText)
        self.left_out.setWordWrap(True)
        keep = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        keep.setHeightForWidth(True)
        self.left_out.setSizePolicy(keep)
        self.left_out.linkActivated.connect(self._crumb_clicked)
        self.left_out.hide()
        lay.addWidget(self.left_out)
        self.type_combo = QComboBox()
        for key, label in ((None, "Type: Any"), ("material", "Texture"), ("model", "Model"),
                           ("hdri", "HDRI"), ("image", "Image"), ("video", "Clip / video"), ("daz", "DAZ"),
                           ("poser", "Poser")):
            self.type_combo.addItem(label, key)
        self.type_combo.currentIndexChanged.connect(self.refresh)
        self.ext_combo = QComboBox()
        self.ext_combo.currentIndexChanged.connect(self.refresh)
        self.app_combo = QComboBox()
        for key, label in ((None, "Works with: Any"), ("blender", "Blender"), ("daz", "DAZ Studio"),
                           ("blender_only", "Blender only"), ("daz_only", "DAZ only")):
            self.app_combo.addItem(label, key)
        self.app_combo.setToolTip("Assets each app can load. 'Only' hides what the other app "
                                  "can load too (e.g. DAZ only = .duf/Poser content).")
        self.app_combo.currentIndexChanged.connect(self.refresh)
        self.tile_combo = QComboBox()
        for key, label in ((None, "Tiling: Any"), (True, "Tileable"), (False, "Not tileable")):
            self.tile_combo.addItem(label, key)
        self.tile_combo.setToolTip("Seamless textures, measured from the color map")
        self.tile_combo.currentIndexChanged.connect(self.refresh)
        self.adult_combo = QComboBox()
        for key, label in ((None, "Content: All"), ("blur", "All, blur adult content"),
                           ("hide", "Hide adult content"), ("only", "Only adult content")):
            self.adult_combo.addItem(label, key)
        self.adult_combo.setToolTip("Adult (18+) items are recognised from the words in their name, "
                                    "folder, product and store.\nRight-click an item to mark it "
                                    "yourself when the app gets one wrong.")
        self.adult_combo.setCurrentIndex(max(0, self.adult_combo.findData(self.settings.get("adult_filter"))))
        self.adult_combo.currentIndexChanged.connect(self._adult_changed)
        self.missing_combo = QComboBox()
        for key, label in ((None, "Files: Any"), ("only", "Missing files"), ("complete", "Complete"),
                           ("own", "Taken off by me")):
            self.missing_combo.addItem(label, key)
        self.missing_combo.setToolTip("DAZ items that need files which are not in any of your libraries\n"
                                      "(for example an add-on whose base product is not installed).\n"
                                      "Only items that were checked are listed: Tools > Missing files.")
        self.missing_combo.currentIndexChanged.connect(self.refresh)
        self.group_combo = QComboBox()
        self.group_combo.addItem("Show: Main items", "main")
        self.group_combo.addItem("Show: Everything", "all")
        self.group_combo.addItem("Show: Products", "products")
        self.group_combo.setToolTip("Main items leaves out colors, materials, shapes and poses that belong to an item:\n"
                                    "double-click the item to see them on its own page. A pack of poses, tattoos or shaders is one item.\nProducts shows one card per DAZ product (or folder for "
                                    "content without product info); double-click to open it")
        self.group_combo.setCurrentIndex(max(0, self.group_combo.findData(self.settings.get("group_by", "main"))))
        self.group_combo.currentIndexChanged.connect(self.refresh)
        self.fit_combo = QComboBox()
        self.fit_combo.setToolTip("DAZ content that a figure can wear or use. Genesis 8 and 8.1 share their things, so both are shown")
        self.fit_combo.currentIndexChanged.connect(self.refresh)
        self.cat_combo = QComboBox()
        self.cat_combo.setToolTip("DAZ category: wardrobe, hair, poses, characters, props...")
        self.cat_combo.setMaximumWidth(230)         # its list is wider: it explains DAZ's names
        self.cat_combo.currentIndexChanged.connect(self.refresh)
        self.length_combo = QComboBox()             # shown with the animations only
        for key, label in ((None, "Length: Any"), ("-2", "Up to 2 seconds"), ("2-10", "2 to 10 seconds"),
                           ("10-", "Over 10 seconds")):
            self.length_combo.addItem(label, key)
        self.length_combo.setToolTip("How long the animation lasts, read from its file")
        self.length_combo.currentIndexChanged.connect(self.refresh)
        self.length_combo.hide()
        self.reset_btn = QToolButton(text="Reset filters")
        self.reset_btn.setAutoRaise(True)
        self.reset_btn.clicked.connect(self.reset_filters)
        holder = QWidget()
        row = FlowLayout(holder, spacing=6)   # wraps onto a second line on small screens
        for w in (self.group_combo, self.app_combo, self.type_combo, self.fit_combo, self.cat_combo, self.length_combo,
                  self.ext_combo, self.tile_combo, self.adult_combo, self.missing_combo, self.reset_btn):
            row.addWidget(w)
        self.sort_combo = QComboBox()
        for key, label in (("newest", "\u2191 Modified"), ("added", "Recently added"), ("name", "Name"), ("size", "Size"),
                           ("type", "Type"), ("recent", "Recently used"), ("rating", "Rating"), ("random", "Surprise me"),
                           ("product", "DAZ product"), ("memory", "Graphics memory")):
            self.sort_combo.addItem(label, key)
        self.sort_combo.setCurrentIndex(max(0, self.sort_combo.findData(self.settings["sort"])))
        self.sort_combo.currentIndexChanged.connect(self.refresh)
        # picking "Surprise me" again shuffles again
        self.sort_combo.activated.connect(lambda _i: self.sort_combo.currentData() == "random" and (
            self.index.reshuffle(), self.refresh(), self.view.scrollToTop()))
        self.sort_combo.setToolTip("Sort by")
        row.addWidget(self.sort_combo)
        lay.addWidget(holder)
        lay.addWidget(itempage.build_bar(self))
        return bar

    def _adult_changed(self):
        # kept between sessions and left alone by "Reset filters": it is a preference
        self.settings["adult_filter"] = self.adult_combo.currentData()
        config.save(self.settings)
        self.refresh()

    def mark_adult_rows(self, rows, adult):
        ids = self._ids_of(rows)
        self._remember("18+ mark", ids)
        self.index.set_adult(ids, adult)
        if self.adult_combo.currentData() in ("hide", "only") or not isinstance(self.model.rows, LazyRows):
            self.refresh()
        elif self.adult_combo.currentData() == "blur":       # the list stays the same, some pictures do not
            self.model.blur_ids = self.index.adult_ids()
            self.view.viewport().update()
            if self.current is not None and self.current.id in self.model.pos:
                self._details_of = None
                self.show_details(self.model.index(self.model.pos[self.current.id]))

    # ---- undo of marks, ratings, tags, collections, moves and renames (deleted files have the Recycle Bin)
    def _remember(self, what: str, ids, state: dict | None = None):
        """Call before a change: Ctrl+Z puts these items back as they are now."""
        ids = list(ids)
        text = "%s (%s item%s)" % (what, _n(len(ids)), "" if len(ids) == 1 else "s")
        self._undo.append((text, state or self.index.user_state(ids)))
        del self._undo[:-30]
        # the last step can always be taken back, also one on the whole library; older ones go when it gets too much
        while len(self._undo) > 1 and sum(len(s.get("rows", ())) for _t, s in self._undo) > self.MOST_UNDO:
            del self._undo[0]
        self._show_undo()

    MOST_UNDO = 1000000         # items in all steps together

    def _remember_files(self, what: str, pairs, items):
        """Call after a move or rename. ``pairs``: (old, new) of all that was moved, ``items``: of the main files."""
        self._undo.append((what, {"files": list(pairs), "items": list(items)}))
        del self._undo[:-30]
        self._show_undo()

    def _undo_files(self, text, state):
        def done(_res):
            self._undo.remove((text, state))
            self._show_undo()
            back = [(new, old) for old, new in state["items"]]
            self._after_fileop([p for pair in state["files"] for p in pair], moved=back)
            applog.log("undo: " + text)
            self.statusBar().showMessage("Undone: " + text, 8000)
        self._file_job("Undoing: " + text, lambda tell: fileops.move_back(state["files"]), done)

    def _show_undo(self):
        self.undo_action.setEnabled(bool(self._undo))
        self.undo_action.setText("Undo: " + self._undo[-1][0] if self._undo else "Undo")

    def remember_step(self, what: str, back):
        """Call before a change that is not about marks of items. ``back`` takes it back."""
        self._undo.append((what, {"back": back}))
        del self._undo[:-30]
        self._show_undo()

    def undo(self):
        if not self._undo:
            return
        if "back" in self._undo[-1][1]:
            text, state = self._undo.pop()
            self._show_undo()
            state["back"]()
            applog.log("undo: " + text.split(" (")[0])
            self.reload_sidebar()
            self.refresh()
            self.statusBar().showMessage("Undone: " + text, 8000)
            return
        if "files" in self._undo[-1][1]:
            self._undo_files(*self._undo[-1])
            return
        text, state = self._undo.pop()
        self._show_undo()
        self.index.put_back(state)
        applog.log("undo: " + text)
        self.model.invalidate()
        self._schedule_daz_index()
        self.reload_sidebar()
        viewstate.refresh_in_place(self)
        if self.current is not None and self.current.id in state["rows"]:
            fresh = self.index.get(self.current.id)
            if fresh is not None:
                self.current = fresh
                self._show_marks(fresh)
                self.d_tags.setText(fresh.tags)
                self._show_missing(fresh)
        self._missing_status_done()
        for page in (self.studio, self.tailor):
            if page.isVisible():
                page.edit(page._edit) if page._edit else page.entered()
        self.statusBar().showMessage("Undone: " + text, 8000)

    # ---- items the user does not want to see, or not as missing
    def _marks_menu(self, menu, rows, ids=None):
        """Take items out of every result, or only off the missing files; and back. ``rows``: items, or cards that
        stand for several."""
        every = self._ids_of(rows) if ids is None else ids
        ids = set(every)
        n = "" if len(ids) == 1 else " (%s items)" % _n(len(ids))
        if self.index.marked_ids("hidden", ids):
            menu.addAction("Bring back to my view" + n, lambda: self._mark_ids(every, "hidden", False))
        else:
            menu.addAction("Remove from my view" + n, lambda: self._mark_ids(every, "hidden", True))
        if self.index.marked_ids("miss_ok", ids):
            menu.addAction("Put back on my missing files" + n, lambda: self._mark_ids(every, "miss_ok", False))
        elif ids & self.model.missing_ids:
            menu.addAction("Only take off my missing files" + n, lambda: self._mark_ids(every, "miss_ok", True))

    def hide_rows(self, rows, hide: bool):
        """Items that should not show up in any result. The files on the drive stay as they are."""
        self._mark_ids([r.id for r in rows], "hidden", hide)

    def hide_addons(self, ids, products: int):
        """Extras for clothes and props that the user does not have."""
        if QMessageBox.question(self, APP_NAME, "Remove %s add-on%s from your view?\n\nThey are made for %s that your "
                                "library does not have, so they can't be used now.\n\nNothing is deleted. Ctrl+Z or Tools > "
                                "Items I removed from my view brings them back, for example when you get the product." % (
                                    _n(len(ids)), "" if len(ids) == 1 else "s",
                                    "a product" if products == 1 else "%s products" % _n(products))) == QMessageBox.Yes:
            self._mark_ids(ids, "hidden", True)

    def hide_folder(self, path: str):
        """The same for a whole folder, with everything that is added to it later."""
        n = len(self.index.search(dir_prefix=path, lazy=True))
        if QMessageBox.question(self, APP_NAME, "Remove this folder and its %s item%s from your view?\n\n%s\n\n"
                                "Nothing is deleted. Items that are added to it later stay out of your view too. "
                                "Tools > Items I removed from my view brings them back."
                                % (_n(n), "" if n == 1 else "s", path)) != QMessageBox.Yes:
            return
        before = self.index.user_state(self.index.search(dir_prefix=path, lazy=True, with_hidden=True).ids)
        ids = self.index.hide_dir(path)
        self._remember("remove a folder from my view", ids, before)
        shown = self.filter["dir_prefix"] or ""
        if shown == path or shown.startswith((path + "/", path + "\\")):
            self.filter["dir_prefix"] = None
        self._mark_ids(ids, "hidden", True, undo=False)

    def drop_missing(self, rows, off: bool):
        """The user's own word that nothing is missing: checks that come later leave it alone."""
        self._mark_ids([r.id for r in rows], "miss_ok", off)

    def _mark_ids(self, ids, mark: str, on: bool, undo: bool = True):
        if not ids:
            return
        if undo:
            self._remember({("hidden", True): "remove from my view", ("hidden", False): "bring back to my view",
                            ("miss_ok", True): "take off my missing files",
                            ("miss_ok", False): "put back on my missing files"}[mark, on], ids)
        self.index.set_mark(ids, mark, on)
        n = "%s item%s" % (_n(len(ids)), "" if len(ids) == 1 else "s")
        text = {("hidden", True): "%s removed from your view. The files are still on your drive. Tools > Items I "
                                  "removed from my view brings them back, and so does Ctrl+Z.",
                ("hidden", False): "%s back in your view.",
                ("miss_ok", True): "%s taken off your missing files. Files: Taken off by me lists them.",
                ("miss_ok", False): "%s back on your missing files if something is still not found."}[mark, on] % n
        applog.log("%s: %s %s" % (mark, "set for" if on else "taken from", n))
        if mark == "hidden":
            self.model.invalidate()
            self._schedule_daz_index()       # the AssetLoom window inside DAZ Studio
            self.reload_sidebar()
        viewstate.refresh_in_place(self)
        if self.current is not None and self.current.type != "product":
            self._show_missing(self.current)
        self._missing_status_done()
        self.statusBar().showMessage(text, 12000)

    def show_hidden_items(self):
        if not self.index.marked_ids("hidden"):
            QMessageBox.information(self, APP_NAME, "You have not removed any items from your view.\n\nTo remove one, "
                                    "right-click it and choose Remove from my view. Its files stay on your drive.")
            return
        viewstate.show_added(self, viewstate.HIDDEN)

    def reset_filters(self):
        for c in (self.app_combo, self.type_combo, self.ext_combo, self.tile_combo, self.fit_combo,
                  self.cat_combo, self.length_combo, self.missing_combo):
            c.blockSignals(True)
            c.setCurrentIndex(0)
            c.blockSignals(False)
        self.folder_search.clear()
        itempage.clear_filters(self)
        self.refresh()

    def _build_body(self):
        self.stack = QStackedWidget(self)
        split = self.split = QSplitter()
        self.tree = SideTree()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(220)
        self.tree.itemSelectionChanged.connect(self._sidebar_changed)
        self.tree.itemClicked.connect(self._sidebar_clicked)
        self.tree.itemExpanded.connect(self._fill_node)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._sidebar_menu)
        self.tree.assets_dropped.connect(self._assets_dropped)
        split.addWidget(self.tree)
        try:
            n = thumbs.renew_exr(self.index, config.THUMB_DIR) + thumbs.renew_pictures(self.index, config.THUMB_DIR)
            if n:
                applog.log("more kinds of pictures can be read now: %d cards are made again" % n)
        except Exception as exc:         # a busy database: at the next start
            applog.log("EXR pictures: %r" % exc)
        self.model = AssetModel(self)
        self.model.library = self.index
        self.view = AssetView(self)
        self.view.setModel(self.model)
        self._win_timer = QTimer(self, singleShot=True, interval=30, timeout=self._update_window)
        # straight away, not on a timer: a thumbnail job that starts in the same moment
        # must already see the new rows, or a jump with the scrollbar leaves tiles blank
        self.view.verticalScrollBar().valueChanged.connect(lambda _v: self._update_window())
        self.view.verticalScrollBar().rangeChanged.connect(lambda *_a: self._win_timer.start())
        self.view.setItemDelegate(CardDelegate(self.view))
        self.view.setMouseTracking(True)
        self.view.setViewMode(QListView.IconMode)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setMovement(QListView.Static)
        self.view.setUniformItemSizes(True)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # the grid wraps; it never scrolls sideways
        self.view.setSpacing(2)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setDragEnabled(True)
        self.view.setDragDropMode(QAbstractItemView.DragOnly)
        self.view.setLayoutMode(QListView.Batched)
        self.view.setBatchSize(200)
        self.view.selectionModel().currentChanged.connect(lambda cur, _p: self._open_details(cur))
        self.view.activated.connect(self._default_action)     # double-click or Enter
        self.empty_label = QLabel(self.view.viewport())
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet("color:#888; font-size:14px")
        self.empty_label.setTextFormat(Qt.RichText)
        self.empty_label.linkActivated.connect(self._empty_link)
        self.empty_label.hide()
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._grid_menu)
        self.view.setToolTip("")
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        ml.addWidget(self._build_filter_bar())
        ml.addWidget(self.view, 1)
        self.outfit = outfit.OutfitBar(self)
        ml.addWidget(self.outfit)
        self.count_label = QLabel("")
        self.count_label.setAlignment(Qt.AlignCenter)
        self.count_label.setStyleSheet("color:#aaa; padding:4px; border-top:1px solid #333;")
        self.count_label.setToolTip("The cards on screen now, out of everything the current folder, "
                                    "search and filters show")
        ml.addWidget(self.count_label)
        self._set_icon_size(self.size_slider.value())
        split.addWidget(mid)
        split.addWidget(self._build_details())
        split.setSizes([240, 860, 380])
        split.setStretchFactor(1, 1)
        self.stack.addWidget(split)                   # 0 Local
        self.online_page = QWidget()                  # 1 Online (built on first visit)
        QVBoxLayout(self.online_page).setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.online_page)
        self.stack.addWidget(self._build_create_page())   # 2 Create
        from .studio import StudioPage
        self.studio = StudioPage(self)                    # 3 Design
        self.stack.addWidget(self.studio)
        from .tailor import TailorPage
        self.tailor = TailorPage(self)                    # 4 Tailor
        self.stack.addWidget(self.tailor)
        from .upgrade import UpgradePage
        self.upgrade = UpgradePage(self)                  # 5 Upgrade
        self.stack.addWidget(self.upgrade)
        from .animation_page import AnimationPage
        self.animation = AnimationPage(self, resource_dir())
        self.stack.addWidget(self.animation)               # 6 Animation
        self.setCentralWidget(self._with_restart_bar(self.stack))
        dl = QAction(self)
        dl.setShortcut(QKeySequence.Delete)
        dl.triggered.connect(self.delete_selected)
        self.view.addAction(dl)
        rn = QAction(self)
        rn.setShortcut(QKeySequence("F2"))
        rn.triggered.connect(self.rename_selected)
        self.view.addAction(rn)
        for seq, fn in ((QKeySequence.Copy, lambda: self.clip_rows(False)),
                        (QKeySequence.Cut, lambda: self.clip_rows(True)),
                        (QKeySequence.Paste, self.paste_here)):
            a = QAction(self)
            a.setShortcut(seq)
            a.triggered.connect(fn)
            self.view.addAction(a)

        # status bar: sync / thumbnail progress
        self.sync_label = QLabel("")
        self.sync_bar = QProgressBar()
        self.sync_bar.setFixedWidth(160)
        self.sync_bar.setMaximumHeight(14)
        self.sync_bar.setTextVisible(False)
        self.done_label = QLabel("")
        self.done_label.setStyleSheet("padding:0 8px")
        self.done_label.setToolTip("These items missed files, and now have them all. Click to see them.")
        self.done_label.linkActivated.connect(self._show_completed)
        self.done_label.hide()
        self.statusBar().addPermanentWidget(self.done_label)
        self._need_ids: list[str] = []
        self.need_label = QLabel("")
        self.need_label.setStyleSheet("padding:0 8px")
        self.need_label.setToolTip("These items came in lately and miss files. Click to see them; each one says what it "
                                   "needs and where to get it.")
        self.need_label.linkActivated.connect(self._show_needing)
        self.need_label.hide()
        self.statusBar().addPermanentWidget(self.need_label)
        self.fix_label = QLabel("")
        self.fix_label.setStyleSheet("padding:0 8px")
        self.fix_label.setToolTip("The files they miss are on your drive, in a folder where DAZ Studio does not look.\n"
                                  "Click to copy them to the right folder. AssetLoom asks first.")
        self.fix_label.linkActivated.connect(self._fix_clicked)
        self.fix_label.hide()
        self.statusBar().addPermanentWidget(self.fix_label)
        self.saved_task = None
        self.saved_label = QLabel("")
        self.saved_label.setStyleSheet("padding:0 8px")
        self.saved_label.setToolTip("Click to see which of the downloads you keep have them, and to install those.")
        self.saved_label.linkActivated.connect(lambda _h: (self.saved_label.hide(), self.show_saved_downloads()))
        self.saved_label.hide()
        self.statusBar().addPermanentWidget(self.saved_label)
        self.sent_label = QLabel(textFormat=Qt.RichText, visible=False)      # what became of a "Send to ..."
        self.sent_label.linkActivated.connect(self._show_arrivals)
        self.statusBar().addPermanentWidget(self.sent_label)
        self._sent: dict[str, arrivals.Watch] = {}
        self._sent_shown = None
        self.room = room.Watch(self)
        self.zip_label = QLabel("")
        self.zip_label.setStyleSheet("padding:0 8px")
        self.zip_label.linkActivated.connect(self._zip_link)
        self.statusBar().addPermanentWidget(self.zip_label)
        self.news_label = QLabel(textFormat=Qt.RichText, visible=False)
        self.news_label.setStyleSheet("padding:0 8px")
        self.news_label.linkActivated.connect(lambda _l: self.show_news())
        self.statusBar().addPermanentWidget(self.news_label)
        self.file_label, self.file_bar = QLabel(""), QProgressBar()         # see _file_job
        self.file_bar.setFixedWidth(120)
        self.file_bar.setMaximumHeight(14)
        self.file_bar.setTextVisible(False)
        for x in (self.file_label, self.file_bar):
            x.hide()
            self.statusBar().addPermanentWidget(x)
        self.statusBar().addPermanentWidget(self.sync_label)
        self.statusBar().addPermanentWidget(self.sync_bar)
        self._set_progress(None)

    def _set_progress(self, value, text=""):
        """value None hides the bar, -1 shows a busy bar, 0..100 a percentage."""
        if value is None:
            self.sync_bar.hide()
            self.sync_label.setText("")
            return
        self.sync_bar.show()
        if value < 0:
            self.sync_bar.setRange(0, 0)
        else:
            self.sync_bar.setRange(0, 100)
            self.sync_bar.setValue(int(value))
        self.sync_label.setText(text)

    def _build_create_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(40, 30, 40, 30)
        title = QLabel("Create")
        title.setStyleSheet("font-size:22px;font-weight:600")
        lay.addWidget(title)
        lay.addWidget(QLabel("Make your own assets. They are saved to your Created folder and "
                             "show up in the library right away."))
        row = QHBoxLayout()
        for label, text, fn in (
                ("PBR Texture", "Seamless PBR maps from a photo, or procedural bricks, tiles, "
                                "wood, metal, fabric and concrete.", self.create_texture),
                ("Model", "Primitives with a material, heightmap reliefs and image cards, "
                          "exported as OBJ.", self.create_model)):
            card = QFrame()
            card.setStyleSheet("QFrame{background:#2b2b2b;border-radius:10px}")
            cl = QVBoxLayout(card)
            h = QLabel(label)
            h.setStyleSheet("font-size:17px;font-weight:600")
            d = QLabel(text, wordWrap=True)
            d.setStyleSheet("color:#aaa")
            b = QPushButton("Create " + label)
            b.clicked.connect(fn)
            cl.addWidget(h)
            cl.addWidget(d)
            cl.addStretch(1)
            cl.addWidget(b)
            card.setFixedSize(320, 180)
            row.addWidget(card)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(20)
        lay.addWidget(QLabel("Recently created"))
        self.created_list = QListWidget()
        self.created_list.setViewMode(QListWidget.IconMode)
        self.created_list.setIconSize(QSize(120, 120))
        self.created_list.setGridSize(QSize(140, 160))
        self.created_list.setResizeMode(QListWidget.Adjust)
        self.created_list.setMovement(QListWidget.Static)
        self.created_list.itemDoubleClicked.connect(
            lambda it: self.reveal_asset(it.data(Qt.UserRole)))
        lay.addWidget(self.created_list, 1)
        return w

    def _fill_created(self):
        self.created_list.clear()
        cdir = self.settings.get("created_dir")
        if not cdir:
            return
        rows = self.index.search(dir_prefix=os.path.abspath(cdir), sort="newest", limit=60)
        for r in rows:
            it = QListWidgetItem(r.name)
            try:
                it.setIcon(QIcon(thumbs.make_thumbnail(r, config.THUMB_DIR, 256)))
            except Exception:
                pass
            it.setData(Qt.UserRole, r.id)
            self.created_list.addItem(it)

    def _search_typed(self, text):
        # the toolbar search is for your own library: typing there from Online/Create
        # jumps back to Local so the results are actually visible
        if text and self.stack.currentIndex() != 0:
            self.show_page(0)
        # one letter matches most of a big library and takes seconds to list: give the second
        # letter time to arrive before searching
        self.search_timer.setInterval(900 if len(text.strip()) == 1 else 180)
        self.search_timer.start()

    def show_page(self, i: int):
        if i == 1 and self.online_win is None:
            from .online_window import OnlineWindow
            self.online_win = OnlineWindow(self.settings, self.online_page, self._online_view)
            self.online_win.setWindowFlags(Qt.Widget)
            self.online_win.downloaded.connect(self._online_downloaded)
            self.online_win.find.connect(self._find_in_library)
            self.online_page.layout().addWidget(self.online_win)
            self.online_win.show()
        if i == 2:
            self._fill_created()
        if i == 3:
            self.studio.entered()
        if i == 4:
            self.tailor.entered()
        if i == 5:
            self.upgrade.entered()
        self.stack.setCurrentIndex(i)
        self.page_actions[i].setChecked(True)

    # ------------------------------------------------------------ missing files
    def _missing_html(self, res) -> str:
        import html as _h
        if res is None:
            return "<span style='color:#999'>Checking\u2026</span>"
        studio = missing.studio_files(res.get("needs") or [])
        note = ""
        if studio:
            note = ("<br><span style='color:#999'>Not checked: %s, which comes with DAZ Studio itself and "
                    "is not part of a product.</span>" % _h.escape(", ".join(studio[:3])))
        for g in missing.parked_groups(res.get("needs") or []):
            note += ("<br><span style='color:#e0a040'><b>Parked morph pack:</b> %s by %s (%d file%s).</span> "
                     "<a style='color:#8ab4f8' href='assetloom:restore'>Restore it now</a>"
                     % (_h.escape(g["product"]), _h.escape(g["vendor"]), len(g["files"]),
                        "" if len(g["files"]) == 1 else "s"))
        author = missing.author_files(res.get("needs") or [])
        if author:
            note += ("<br><span style='color:#999'>%d picture%s point%s to a folder on the maker's own computer "
                     "(%s). No product contains %s, so there is nothing to get.</span>"
                     % (len(author), "" if len(author) == 1 else "s", "s" if len(author) == 1 else "",
                        _h.escape(author[0]), "it" if len(author) == 1 else "them"))
        renamed = missing.renamed_files(res.get("needs") or [])
        if renamed:
            note += ("<br><span style='color:#999'>This preset still uses an old folder name of its maker (%s). The item "
                     "it is for is installed, so there is nothing to get.</span>" % _h.escape(renamed[0]))
        real = missing.real_groups(res.get("needs") or [])
        if not res.get("n") or not real:
            n_ok = res.get("refs", 0) - len(studio) - len(author) - len(renamed) - sum(
                len(g["files"]) for g in missing.parked_groups(res.get("needs") or []))
            return (("<span style='color:#7c7'>Complete: all %d product files this item needs are installed.</span>"
                     % n_ok) if n_ok > 0 else
                    ("" if missing.parked_groups(res.get("needs") or []) else
                     "<span style='color:#999'>This item does not need other files.</span>")) + note
        res = dict(res, needs=real, n=sum(len(g["files"]) for g in real))
        found = {f: p for g in real for f, p in (g.get("found") or {}).items()}
        out = []
        if found:
            roots = self.daz_library_roots()
            at = {f: w for f, p in found.items() for w in [placing.library_of(f, p, roots)] if w}
            other = sorted(found[f] for f, w in at.items() if w[0] == w[1])      # there, with "_" for "-"
            places = other or sorted({w[1] for w in at.values()})
            out.append("<span style='color:#e0a040'><b>%d of the %d missing files %s on your drive, %s"
                       ":</b></span><br>%s<br>%s<br><a style='color:#8ab4f8' href='assetloom:place'><b>Put them in place</b></a>"
                       " \u00b7 <a style='color:#8ab4f8' href='assetloom:showfile'>Show the file</a>"
                       % (len(found), res["n"], "is" if len(found) == 1 else "are",
                          "under a slightly different name or folder" if other else "in the wrong folder",
                          "<br>".join("&nbsp;&nbsp;" + _h.escape(p) for p in places[:3]),
                          "DAZ Studio only takes the exact name and folder. AssetLoom can add a copy there." if other else
                          "DAZ Studio only looks in the data and Runtime folders at the top of the library."))
            # what is left to get
            real = [dict(g, files=[f for f in g["files"] if f not in found]) for g in real]
            res = dict(res, needs=[g for g in real if g["files"]])
        if res["needs"]:
            note = self._texture_note(res["needs"], res.get("refs") or 0) + note
            files = {f.lower() for g in res["needs"] for f in g["files"]}
            pack, k = saved.best(files, saved.where(files))
            if pack:
                out.append("%s<span style='color:#7c7'><b>You have this in your saved downloads:</b></span> %s has %s. "
                           "<a style='color:#8ab4f8' href='assetloom:fromsaved'><b>Install it</b></a> \u00b7 "
                           "<a style='color:#8ab4f8' href='assetloom:allsaved'>Install them for all my items</a>" % (
                               "<br><br>" if out else "", _h.escape(os.path.basename(pack)),
                               "the missing file" if len(files) == 1 else "all %d missing files" % k if k == len(files)
                               else "%d of the %d missing files" % (k, len(files))))
            note += ("<br>Downloaded it already? <a style='color:#8ab4f8' href='assetloom:install'>Install a "
                     "download</a>")
            out.append("%s<span style='color:#f08060'><b>%d of %d files this item needs are not installed.</b></span>"
                       "<br>DAZ Studio will report them as missing."
                       % ("<br><br>" if out else "", sum(len(g["files"]) for g in res["needs"]), res["refs"]))
        st = missing.stores(self.settings)
        known: dict[tuple, tuple] = {}       # one entry per product, however many folders it fills
        rest = []
        for g in res["needs"]:
            leads = missing.product_leads(self.index, self.current.id, g) if self.current is not None else []
            if leads:
                known.setdefault(tuple(x["name"] for x in leads), ([], leads))[0].extend(g["files"])
            else:
                rest.append(g)
        out += [self._leads_html({"files": files}, leads) for files, leads in known.values()]
        res = dict(res, needs=rest)
        for g in res["needs"][:6]:
            look = missing.lookup(g)
            if look and self.current is not None:
                look = (missing.better_name(self.current.dir, look[0], look[1]) or look[0],) + tuple(look[1:])
            files = "<br>".join("&nbsp;&nbsp;" + _h.escape(f) for f in g["files"][:4])
            more = ("<br>&nbsp;&nbsp;\u2026 and %d more" % (len(g["files"]) - 4)) if len(g["files"]) > 4 else ""
            where = ""
            if look:
                links = " \u00b7 ".join('<a style="color:#8ab4f8" href="%s">%s</a>' % (
                    _h.escape(missing.search_url(site, look[0], look[1])), _h.escape(label))
                    for label, site in st[:6])
                every = '<a style="color:#8ab4f8" href="%s">all stores</a>' % _h.escape(
                    missing.search_all_url(st, look[0], look[1]))
                where = "Look for it: %s \u00b7 %s<br>" % (links, every) if st else ""
                page = missing.product_page({"name": missing.lookup(g)[0], "vendor": look[1]})
                if page:
                    where = '<a style="color:#8ab4f8" href="%s"><b>Open the product page</b></a><br>' % page + where
                where = self._gone_html({"name": look[0], "vendor": look[1]}, where[:-4] if where else "") + "<br>"
            title = "<b>%s</b>%s" % (_h.escape(look[0]), (" by " + _h.escape(look[1])) if look[1] else "") if look else ""
            if g.get("kind") == "file":
                n = len(g["files"])
                head = ("<b>%d file%s outside any product folder</b><br><span style='color:#999'>The path does "
                        "not say which product %s from.</span> " % (n, "" if n == 1 else "s", "it is" if n == 1 else "they are"))
                if all(f.lower().startswith("resources/") for f in g["files"]):
                    head += ("A <i>resources</i> file normally comes with DAZ Studio itself, not with a product. "
                             "If DAZ Studio is installed and still reports it, it may be part of %s.<br>" % title) if look else \
                        "A <i>resources</i> file normally comes with DAZ Studio itself, not with a product.<br>"
                    where = where if look else ""
                else:
                    head += ("Probably part of %s, which this item's other files belong to.<br>" % title) if look else \
                        "<span style='color:#999'>It may come with DAZ Studio or a shared resource pack.</span><br>"
            else:
                head = "%s <span style='color:#999'>(%s, %d missing)</span><br>" % (
                    title or "<b>(unknown product)</b>", g["kind"], len(g["files"]))
            out.append("<br>%s%s<span style='color:#999'>%s%s</span>" % (head, where, files, more))
        if len(res["needs"]) > 6:
            out.append("<br>\u2026 and %d more products" % (len(res["needs"]) - 6))
        out.append(note)
        out.append("<br>Installed it and still listed here? <a style='color:#8ab4f8' href='assetloom:hide'>Remove from my "
                   "view</a> \u00b7 <a style='color:#8ab4f8' href='assetloom:drop'>Keep it, but take it off my missing "
                   "files</a>")
        return "".join(out)

    def _texture_note(self, groups, refs: int = 0) -> str:
        """Why an item can be there without its textures, which is easy to mix up."""
        import html as _h
        out = ""
        own = os.path.splitext(os.path.basename(self.current.primary_path))[0] if self.current is not None else ""
        twin = next((f for g in groups for f in g["files"]
                     if own and missing.loose_name(os.path.splitext(f.rsplit("/", 1)[-1])[0]) == missing.loose_name(own)), "")
        if twin:
            out += ("<br>You have the preset <b>%s</b> and its small preview. Not there is the file with the same name that "
                    "it uses: <b>%s</b>." % (_h.escape(os.path.basename(self.current.primary_path)),
                                             _h.escape(twin.rsplit("/", 1)[-1])))
        away = [g for g in groups if g.get("no_folder")]
        gone = sum(len(g["files"]) for g in groups)
        if away and refs > 2 * gone:         # nearly all is there: a file borrowed from another product
            n = refs - gone
            out += "<br>The other %s this item needs %s installed. %s from the texture folder <b>%s</b>, which you do not " \
                   "have. It can belong to another product by the same maker." % (
                       "file" if n == 1 else "%s files" % _n(n), "is" if n == 1 else "are",
                       "The missing one comes" if gone == 1 else "The missing ones come",
                       "</b>, <b>".join(sorted({_h.escape(g["product"] or g["files"][0].rsplit("/", 2)[-2]) for g in away})))
        elif away:
            out += ("<br>The whole texture folder is missing. Many makers give the textures as a second download of the "
                    "same product (\"Textures\"). If the product is yours, look for that download first.")
        return out

    def _leads_html(self, g, leads) -> str:
        """A group of missing files whose product is known from the item's own product data."""
        import html as _h
        a = '<a style="color:#8ab4f8" href="%s">%s</a>'
        out = ["<br>"]
        for i, lead in enumerate(leads):
            page = missing.product_page(lead)
            why = ("this item is made for it" if lead["why"] == "base"
                   else "this item's own product: install it again" if i == 0
                   else "this item's own product")
            readme = missing.readme_page(lead)
            links = [a % (page, "<b>Open the product page</b>")] + ([a % (readme, "file list")] if readme else []) \
                if page else [a % (_h.escape(u), _h.escape(label)) for label, u in self._search_links(lead)]
            out.append("%s<b>%s</b> <span style='color:#999'>(%s)</span><br>%s<br>" % (
                "Get: " if i == 0 else "If it is not in there: ", _h.escape(lead["name"]), why,
                self._gone_html(lead, " \u00b7 ".join(links))))
        files = "<br>".join("&nbsp;&nbsp;" + _h.escape(f) for f in g["files"][:4])
        if len(g["files"]) > 4:
            files += "<br>&nbsp;&nbsp;\u2026 and %d more" % (len(g["files"]) - 4)
        out.append("<span style='color:#999'>%s</span>" % files)
        return "".join(out)

    def _search_links(self, lead) -> list:
        """(label, address) that look for a product by name: its own store first."""
        st = missing.stores(self.settings)
        store = (lead.get("store") or "").lower()
        own = [x for x in st if store and store.split(" ")[0] in x[0].lower()]
        return [(label, missing.search_url(site, lead["name"], lead.get("vendor", "")))
                for label, site in (own or st[:6])] + \
            ([("all stores", missing.search_all_url(st, lead["name"], lead.get("vendor", "")))] if st else [])

    # ---- files in the wrong folder
    def put_in_place(self, found: dict, items: int = 0) -> bool:
        """Copy files that are in the wrong library folder to where DAZ Studio looks. False when that did not start.
        ``items``: how many items need these files."""
        w = getattr(self, "place_worker", None)
        if w is not None and w.isRunning():
            self.statusBar().showMessage("Files are being put in place already", 4000)
            return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pairs = placing.plan(found, self.daz_library_roots())
            size = placing.total_size(pairs)
        finally:
            QApplication.restoreOverrideCursor()
        if not pairs:
            QMessageBox.information(self, APP_NAME, "These files are in place already, or no longer where they were. "
                                                    "Use Check again.")
            return False
        ex = "\n".join("%s\n   to  %s" % x for x in pairs[:3])
        if QMessageBox.question(
                self, APP_NAME, "Copy %s file%s (%.1f MB) to the folder where DAZ Studio looks?%s\n\n%s%s\n\n"
                "Nothing is moved, replaced or deleted. Tools > Undo the last install takes it back."
                % (_n(len(pairs)), "" if len(pairs) == 1 else "s", size / 1e6,
                   " %s items of this product need them." % _n(items) if items > 1 else "", ex,
                   "\n..." if len(pairs) > 3 else "")) != QMessageBox.Yes:
            return False
        self.place_worker = w = PlaceWorker(pairs)
        w.progress.connect(lambda i, n: self.statusBar().showMessage(
            "Putting files in place: %s of %s" % (_n(i), _n(n))))
        w.finished.connect(self._placed)
        applog.log("placing: copying %d files" % len(pairs))
        w.start()
        return True

    def _placed(self):
        n, errors = self.place_worker.result
        applog.log("placing: %d files copied, %d errors %s" % (n, len(errors), "; ".join(errors[:3])))
        self.statusBar().showMessage("Put %s file%s in place" % (_n(n), "" if n == 1 else "s"), 8000)
        if errors:
            QMessageBox.warning(self, APP_NAME, "Some files could not be copied:\n\n" + "\n".join(errors[:8]))
        self._check_missing_current(force=True)
        self._recheck_flagged()

    def install_libraries(self) -> list[str]:
        """Content libraries to install into: the one used last, else the one with the most items, first."""
        roots = self.daz_library_roots()
        n = {os.path.normcase(r["path"]): c for r in self.index.libraries() for c in [self.index.conn.execute(
            "SELECT COUNT(*) FROM assets WHERE library_id=?", (r["id"],)).fetchone()[0]]}
        last = os.path.normcase(self.settings.get("install_library") or "")
        return sorted(roots, key=lambda r: (os.path.normcase(r) != last, -n.get(os.path.normcase(r), 0)))

    def missing_file_paths(self) -> set:
        return missing.missing_paths(self.index)

    def undo_placing(self):
        last = placing.last()
        if not last:
            QMessageBox.information(self, APP_NAME, "AssetLoom has not installed anything yet.")
            return
        if QMessageBox.question(
                self, APP_NAME, "Take back the last install?\n\n%s, %s: %s new files are removed from your library. A "
                "file that changed since is kept." % (
                    last.get("what") or "files in the wrong folder",
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(last["at"])),
                    _n(len(last["files"])))) != QMessageBox.Yes:
            return
        gone, kept = placing.undo()
        applog.log("placing: undone, %d copies removed, %d kept" % (gone, kept))
        self.statusBar().showMessage("Removed %s copies%s" % (_n(gone), ", kept %d changed ones" % kept if kept else ""), 8000)
        self._check_missing_current(force=True)

    def _show_missing(self, r):
        """The Missing files part of the details panel, for the selected item."""
        ok = (r is not None and r.type == "daz"
              and r.primary_path.lower().endswith(missing.CHECKABLE))
        for wdg in (self.d_miss_head, self.d_miss, self.b_miss_copy, self.b_miss_again):
            wdg.setVisible(ok)
        self._miss_result = None
        if not ok:
            return
        res = missing.stored(self.index, r.id)
        if self.index.marked_ids("miss_ok", [r.id]):
            self._miss_result = res
            self.d_miss.setText("<span style='color:#7c7'>You took this item off your missing files.</span> "
                                "<a style='color:#8ab4f8' href='assetloom:putback'>Put it back</a>")
            self.b_miss_copy.setEnabled(bool(res and res["n"]))
            return
        if res is None:
            self.d_miss.setText(self._missing_html(None))
            self.b_miss_copy.setEnabled(False)
            self._check_missing_current()
        else:
            self._miss_result = res
            self.d_miss.setText(self._missing_html(res))
            self.b_miss_copy.setEnabled(bool(res["n"] and missing.real_groups(res["needs"])))
            if (res["n"] or missing.parked_groups(res["needs"])) \
                    and self._miss_fresh.get(r.id, 0) < time.time() - 20:
                # look again: the product may have been installed since
                self._miss_fresh[r.id] = time.time()
                if len(self._miss_fresh) > 500:
                    self._miss_fresh.clear()
                self._check_missing_current()

    def _check_missing_current(self, force=False):
        r = self.current
        if r is None or r.id in self._miss_jobs:
            return
        if force:
            self.d_miss.setText(self._missing_html(None))
        w = MissingWorker([(r.id, r.primary_path)], self.missing_roots(), self.morph_vaults())
        self._miss_jobs[r.id] = w
        w.batch.connect(self._missing_batch)
        w.finished.connect(lambda aid=r.id: self._checked_one(aid, w))
        w.start()

    def _checked_one(self, aid, w):
        self._miss_jobs.pop(aid, None)
        if w.away and self.current is not None and self.current.id == aid:
            import html as _h
            was = missing.stored(self.index, aid)
            self.d_miss.setText((self._missing_html(was) + "<br>" if was else "") + "<span style='color:#e0a040'>Can't check "
                                "this now: %s can't be reached. Is the drive connected?</span>" % _h.escape(", ".join(w.away)))

    def _missing_batch(self, results):
        """Save results of a check. While a scan writes its items the database takes nothing else: saving
        then would stop the window for 5 seconds and fail, so the results wait for the scan."""
        waiting = self._miss_waiting = getattr(self, "_miss_waiting", []) + list(results)
        if not waiting:
            return
        try:
            if self.scan_worker and self.scan_worker.isRunning():
                raise sqlite3.OperationalError("a scan is running")
            missing.store(self.index, waiting)
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "scan" not in str(e):
                self._miss_waiting = []
                raise
            if not getattr(self, "_miss_retry", False):
                self._miss_retry = True
                QTimer.singleShot(1000, self._missing_again)
            return
        self._miss_waiting, results = [], waiting
        changed, off = False, missing.off_ids(self.index)
        for aid, res, _m in results:
            had = aid in self.model.missing_ids
            if res["missing"] and not had and aid not in off:
                self.model.missing_ids.add(aid)
                changed = True
            elif not res["missing"] and had:
                self.model.missing_ids.discard(aid)
                changed = True
            if self.current is not None and self.current.id == aid:
                self._show_missing(self.current)
        if changed:
            self.view.viewport().update()

    def _missing_again(self):
        self._miss_retry = False
        self._missing_batch([])

    def _copy_missing(self):
        res, r = self._miss_result, self.current
        if not res or r is None:
            return
        lines = ["%s  (%s)" % (r.name, r.primary_path), ""]
        for g in res["needs"]:
            lines.append(missing.describe(g))
            lines += ["    /" + f for f in g["files"]]
        QApplication.clipboard().setText("\n".join(lines))
        self.statusBar().showMessage("Copied the list of missing files", 4000)

    def _gone_html(self, lead, links: str) -> str:
        """The links for a missing product, with a way on for one that is not sold any more."""
        import html as _h
        from .. import gone
        a = '<a style="color:#8ab4f8" href="%s">%s</a>'
        if gone.is_gone(self.settings, lead["name"]):
            return "<span style='color:#e0a040'>No longer sold.</span> " + a % (
                _h.escape(gone.link(lead)), "<b>What you can do</b>")
        return links + (" \u00b7 " if links else "") + a % (_h.escape(gone.link(lead)), "not sold any more?")

    def show_gone(self, href: str):
        from .. import gone
        from .workflow import GoneDialog
        lead = gone.read_link(href)
        if lead["name"]:
            GoneDialog(self, lead).exec()
            if self.current is not None:
                self._show_missing(self.current)

    def _missing_link(self, href: str):
        if href.startswith("assetloom:gone?"):
            self.show_gone(href)
            return
        if href.startswith("assetloom:restore"):
            r = self.current
            if r is not None and self.restore_parked_for([r], ask=False):
                self._check_missing_current(force=True)
        elif href in ("assetloom:hide", "assetloom:drop", "assetloom:putback"):
            if self.current is not None and href == "assetloom:hide":
                self.hide_rows([self.current], True)
            elif self.current is not None:
                self.drop_missing([self.current], href == "assetloom:drop")
        elif href == "assetloom:install":
            self.install_zips()
        elif href == "assetloom:allsaved":
            self.install_all_saved()
        elif href == "assetloom:fromsaved":
            files = {f.lower() for g in missing.real_groups((self._miss_result or {}).get("needs") or [])
                     for f in g["files"] if f not in (g.get("found") or {})}
            pack = saved.best(files, saved.where(files))[0]
            if pack:
                self.install_zips([pack], ready=True)
        elif href in ("assetloom:place", "assetloom:showfile"):
            found = {f: p for g in (self._miss_result or {}).get("needs", []) for f, p in (g.get("found") or {}).items()}
            if found and href == "assetloom:place":
                items, found = missing.same_product(self.index, found)
                self.put_in_place(found, items)
            elif found:
                bridge.reveal(next(iter(found.values())))
        else:
            QDesktopServices.openUrl(QUrl(href))

    # ---- morph packs
    def morph_vaults(self):
        """(library, vault folder) for each DAZ content library."""
        from .. import morphpacks
        return morphpacks.vaults_for(self.daz_library_roots(), self.settings)

    def show_morph_packs(self):
        if not self.morph_vaults():
            QMessageBox.information(self, APP_NAME, "Add a DAZ content library first.")
            return
        MorphPacksDialog(self).exec()

    def morph_packs_changed(self):
        """Packs were parked or restored: look again at the items flagged as missing files."""
        self._miss_fresh.clear()
        if self.current is not None:
            self._show_missing(self.current)
            self._check_missing_current(force=True)
        try:
            self._recheck_flagged()
        except Exception:
            pass

    def restore_parked_for(self, rows, ask=True) -> bool:
        """Before sending to DAZ Studio: bring back the parked morph packs these items need.
        Returns False when the user cancelled the send."""
        from .. import morphpacks
        mode = self.settings.get("morph_auto_restore", "ask") if ask else "always"
        if mode == "never":
            return True
        parked = morphpacks.Parked(self.morph_vaults())
        if not parked:
            return True
        need = {}
        for r in rows:
            if r is None or not r.primary_path.lower().endswith(missing.CHECKABLE):
                continue
            try:
                for p in morphpacks.parked_for(missing.references(r.primary_path), parked):
                    need.setdefault(p.key, p)
            except Exception:
                pass
        if not need:
            return True
        packs = list(need.values())
        names = "\n".join("  %s by %s" % (p.product, p.vendor) for p in packs[:10])
        if len(packs) > 10:
            names += "\n  ... and %d more" % (len(packs) - 10)
        if mode == "ask":
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Question)
            box.setText("This needs %s that %s parked:\n\n%s\n\nRestore %s now so DAZ Studio can load it?" % (
                "a morph pack" if len(packs) == 1 else "%d morph packs" % len(packs),
                "is" if len(packs) == 1 else "are", names, "it" if len(packs) == 1 else "them"))
            yes = box.addButton("Restore", QMessageBox.AcceptRole)
            always = box.addButton("Always restore", QMessageBox.AcceptRole)
            skip = box.addButton("Send without", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            hit = box.clickedButton()
            if hit is skip:
                return True
            if hit is always:
                self.settings["morph_auto_restore"] = "always"
                config.save(self.settings)
            elif hit is not yes:
                return False
        errors, done = [], 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in packs:
                try:
                    morphpacks.restore(p, parked.vault_for(p))
                    done += 1
                    applog.log("restored parked morph pack %s / %s" % (p.vendor, p.product))
                except Exception as e:
                    errors.append("%s: %s" % (p.product, e))
        finally:
            QApplication.restoreOverrideCursor()
        if errors:
            QMessageBox.warning(self, APP_NAME, "Could not restore:\n\n" + "\n".join(errors[:10]))
        if done:
            self.statusBar().showMessage("Restored %d parked morph pack%s." % (done, "" if done == 1 else "s"), 6000)
            self.morph_packs_changed()
        return True

    def missing_roots(self):
        """Where a DAZ item's files can be: the content libraries, and DAZ Studio's own program
        folder, which holds the files that come with DAZ Studio itself (/resources/...)."""
        roots = list(self.daz_library_roots())
        try:
            from ..hostenv import find_daz
            exe = find_daz(self.settings.get("daz_exe", ""))
            if exe and os.path.isdir(os.path.dirname(exe)):
                roots.append(os.path.dirname(exe))
        except Exception:
            pass
        return roots

    def _recheck_flagged(self):
        """Files came in (an install, a scan, files put in place): which flagged items have theirs now? First
        a quick look for the missing files themselves, which takes seconds. Then every flagged item is read
        again, for what the quick look can't see. A check that began before the files came in is stopped:
        what it says is out of date."""
        if not self.model.missing_ids:
            self._check_new()
            return
        self._miss_before = getattr(self, "_miss_before", set()) | self.model.missing_ids
        self._quick_is_enough = False
        if self.settings.pop("missing_looked", None):    # also when the app closes before the look is done
            config.save(self.settings)
        self._look_again = True
        self._look_when_free()

    def _look_after_start(self):
        """The look at every start. Reading thousands of items again takes minutes, so when the quick look finds
        nothing new, that is done once a day and after an update with better rules."""
        seen = self.settings.get("missing_looked") or {}
        fresh = seen.get("rules") == missing.RULES_REV and 0 <= time.time() - (seen.get("at") or 0) < 86400
        self._recheck_flagged()
        if fresh:
            self.settings["missing_looked"] = seen
            self._quick_is_enough = True

    def _look_when_free(self):
        if not getattr(self, "_look_again", False) or getattr(self, "_look_timer", False):
            return
        w = getattr(self, "missing_worker", None)
        if w is not None and w.isRunning():
            if not getattr(w, "asked", False):
                w.stop()                 # it ends after the file it is at
            self._look_timer = True

            def again():
                self._look_timer = False
                self._look_when_free()
            QTimer.singleShot(200, again)
            return
        self._look_again = False
        self._start_look(quick=True)

    def _start_look(self, quick: bool):
        todo = []
        if not quick:
            ids = list(self.model.missing_ids)
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                todo += [(a, p) for a, p in self.index.conn.execute(
                    "SELECT id, primary_path FROM assets WHERE id IN (%s)" % ",".join("?" * len(part)), part)]
            if not todo:
                return
        self.missing_worker = w = MissingWorker(todo, self.missing_roots(), self.morph_vaults(), arrived=quick)
        w.batch.connect(self._missing_batch)
        w.finished.connect(lambda: self._recheck_done(w))
        w.start()

    def _recheck_done(self, w):
        if w._stop:
            return                       # newer files came in: another look follows
        if getattr(self, "_miss_waiting", None):        # a scan holds the last results back
            QTimer.singleShot(1000, lambda: self._recheck_done(w))
            return
        applog.log("missing files: %s, %d still missing files" % (
            "%d items had files that came in" % len(w.todo) if w.arrived else
            "looked again at %d flagged items" % len(w.todo), missing.counts(self.index)[1]))
        self._missing_status_done()
        self._report_completed()
        self._show_need_label()
        self._report_fixable()
        enough, self._quick_is_enough = getattr(self, "_quick_is_enough", False), False
        if not w.arrived:
            if not getattr(w, "away", None):
                self.settings["missing_looked"] = {"rules": missing.RULES_REV, "at": int(time.time())}
                config.save(self.settings)
        elif not self._look_again and not self.missing_worker_busy():
            if self._check_new():
                self._quick_is_enough = enough and not w.todo
            elif enough and not w.todo:
                config.save(self.settings)
            else:
                self.settings.pop("missing_looked", None)
                self._start_look(quick=False)

    MANY_NEW = 20000                     # a drive full of assets: the background check takes its time with those

    def _note_new(self, paths):
        """Items to check as soon as they are in the library: installed here, copied in by hand or by DAZ's installer."""
        new = {os.path.normcase(os.path.normpath(p)) for p in paths if p.lower().endswith(missing.CHECKABLE)}
        if len(new) <= self.MANY_NEW:
            self._new_files = getattr(self, "_new_files", set()) | new

    def _show_need_label(self):
        """The new items that still need files, until they have them or were looked at."""
        self._need_ids = [i for i in self._need_ids if i in self.model.missing_ids]
        n = len(self._need_ids)
        self.need_label.setVisible(n > 0)
        self.need_label.setText('<a style="color:#e0a040" href="need">%s new item%s files</a>' % (
            _n(n), " needs" if n == 1 else "s need"))

    def _show_needing(self, _href=""):
        ids, self._need_ids = self._need_ids, []
        self.need_label.hide()
        viewstate.show_picked(self, ids, "New items that still need files")

    def _check_new(self) -> bool:
        """Check what was just installed right after the scan that brings it in. True when that began."""
        files = getattr(self, "_new_files", None)
        if not files or self.missing_worker_busy() or (self.scan_worker and self.scan_worker.isRunning()):
            return False
        todo = [(a, p) for a, p in missing.unchecked(self.index) if os.path.normcase(os.path.normpath(p)) in files]
        if not todo:
            return False                 # a scan that brings them in is still to come
        self._new_ids = getattr(self, "_new_ids", set()) | {a for a, _p in todo}
        self.missing_worker = self._new_worker = w = MissingWorker(todo, self.missing_roots(), self.morph_vaults())
        w.batch.connect(self._missing_batch)
        w.finished.connect(lambda: self._new_done(w))
        w.start()
        return True

    def _new_done(self, w):
        if w._stop or w is not self._new_worker:
            return                       # newer files came in: the look after them does the rest
        if getattr(self, "_miss_waiting", None):
            QTimer.singleShot(1000, lambda: self._new_done(w))
            return
        self._new_worker = None
        ids, self._new_ids, self._new_files = self._new_ids, set(), set()
        need = missing.what_they_need(self.index, sorted(ids & self.model.missing_ids))
        applog.log("missing files: %d new items checked, %d of them miss files" % (len(ids), len(need["missing"])))
        self._missing_status_done()
        self._report_fixable()
        self._need_ids = need["missing"] + [i for i in self._need_ids if i not in ids]
        self._show_need_label()
        self.new_checked.emit(len(ids), need)
        enough, self._quick_is_enough = getattr(self, "_quick_is_enough", False), False
        if not enough and not getattr(self, "_look_again", False) and not self.missing_worker_busy():
            self.settings.pop("missing_looked", None)
            self._start_look(quick=False)

    def _report_completed(self):
        """Say which items have everything they need since the last time."""
        now = set(self.model.missing_ids)
        gone = getattr(self, "_miss_before", set()) - now - missing.off_ids(self.index)
        self._miss_before = now
        there = [i for i in gone if self.index.get(i) is not None] if gone else []
        if not there:
            return
        applog.log("missing files: %d items have everything they need now" % len(there))
        # several installs in a row: one list, until it is looked at
        old = self._completed if self.done_label.isVisibleTo(self) else []
        self._completed = there + [i for i in old if i not in now and i not in gone]
        self.done_label.setText('<a style="color:#7ec87e" href="done">%s item%s now complete</a>' % (
            _n(len(self._completed)), " is" if len(self._completed) == 1 else "s are"))
        self.done_label.show()
        self.items_completed.emit(len(there))
        if self.missing_combo.currentData():         # they don't belong in this list any more
            self.refresh()
        self._reopen_wanted()

    def _report_fixable(self):
        """Say when items only miss files that are on the drive in the wrong folder. Once turned down, only when
        there are more of them than then."""
        n, _files = missing.fixable(self.index)
        self.fix_label.setVisible(n > self.settings.get("fixable_seen", 0))
        self.fix_label.setText('<a style="color:#e0a040" href="fix">%s item%s can be fixed without a download</a>' % (
            _n(n), "" if n == 1 else "s"))
        if n < self.settings.get("fixable_seen", 0):
            self.settings["fixable_seen"] = n

    def _fix_clicked(self, _href=""):
        n, files = missing.fixable(self.index)
        self.fix_label.hide()
        self.settings["fixable_seen"] = 0 if n and self.put_in_place(files) else n
        config.save(self.settings)

    def _show_completed(self, _href=""):
        self.done_label.hide()
        viewstate.show_picked(self, self._completed, "Nothing missing any more")

    def _toggle_missing_auto(self, on: bool):
        self.settings["missing_auto"] = bool(on)
        config.save(self.settings)
        self._miss_auto_idle = self._loads_done = False
        self._todo_task = None           # what a look from before finds does not count
        w = getattr(self, "missing_worker", None)
        if on:
            self._auto_missing_tick()
        elif w is not None and w.isRunning() and getattr(w, "gentle", False):
            w.stop()
            self.miss_status.setText("")

    def _read_loads(self, todo):
        """Read the contents of loadable DAZ items in the background."""
        self._loads_before = len(todo)
        self.loads_worker = w = LoadsWorker(todo)
        w.batch.connect(lambda got: bases.store_loads(self.index, got))
        w.progress.connect(lambda i, n: self.miss_status.setText(
            "Matching materials to items: %s of %s" % (_n(i), _n(n))))
        w.finished.connect(self._loads_finished)
        applog.log("base items: reading %d loadable DAZ items" % len(todo))
        w.start()

    def _loads_finished(self):
        applog.log("base items: pass finished, %d still unread" % len(bases.unread(self.index)))
        self.miss_status.setText("")
        self._schedule_daz_index()       # the in-DAZ Browser list names the items too
        QTimer.singleShot(2000, self._auto_missing_tick)

    def _auto_missing_tick(self):
        """The whole library is checked for missing files in the background, a bit at a time:
        after start, after each scan, and whenever new or changed items turn up. What is
        done is saved as it goes, so closing the app loses nothing."""
        if self._checking_or_scanning():
            return
        loads, check = not self._loads_done, bool(self.settings.get("missing_auto", True)) and not self._miss_auto_idle
        if not (loads or check) or self._todo_task:
            return

        def work(task):         # looking what is left takes seconds on a big library when the drive is busy
            index = Index(config.DB_PATH)
            try:
                return bases.unread(index) if loads else [], missing.unchecked(index) if check else None
            finally:
                index.conn.close()
        from .tools import _Task
        self._todo_task = task = _Task(work)
        task.sig.done.connect(lambda res: self._auto_missing_go(res) if self._todo_task is task else None)
        QThreadPool.globalInstance().start(task)

    def _checking_or_scanning(self) -> bool:
        """Is a background check or a scan busy? A scan goes first: what else runs is stopped and picked up again."""
        scanning = bool(self.scan_worker and self.scan_worker.isRunning())
        busy = scanning
        for name in ("loads_worker", "missing_worker"):
            w = getattr(self, name, None)
            if w is not None and w.isRunning():
                busy = True
                if scanning and (name == "loads_worker" or getattr(w, "gentle", False)):
                    w.stop()
        return busy

    def _auto_missing_go(self, res):
        self._todo_task = None
        if isinstance(res, Exception):
            applog.log("missing files: looking what is left: %r" % res)
            return
        if self._checking_or_scanning():        # it started meanwhile; the timer comes back to this
            return
        unread, todo = res
        if unread and len(unread) != getattr(self, "_loads_before", -1):
            self._read_loads(unread)
            return
        self._loads_done = True                 # until the next scan
        if todo is None or not self.settings.get("missing_auto", True):
            return
        if not todo:
            self._miss_auto_idle = True  # until the next scan
            self._missing_status_done()
            return
        self.missing_worker = w = MissingWorker(todo, self.missing_roots(), self.morph_vaults(), gentle=True)
        w.batch.connect(self._missing_batch)
        w.progress.connect(lambda i, n: self.miss_status.setText(
            "Missing-files check: %s of %s \u00b7 %s flagged" % (_n(i), _n(n), _n(len(self.model.missing_ids)))))
        w.finished.connect(self._auto_missing_finished)
        applog.log("missing files: background check of %d items" % len(todo))
        self._miss_auto_before = missing.counts(self.index)[0]
        self.miss_status.setText("Missing-files check: starting, %s items" % _n(len(todo)))
        w.start()

    def _auto_missing_finished(self):
        done, bad = missing.counts(self.index)
        applog.log("missing files: background check paused or done, %d checked so far, %d with missing files"
                   % (done, bad))
        w = getattr(self, "missing_worker", None)
        if done == getattr(self, "_miss_auto_before", -1) and not getattr(w, "_stop", False):
            self._miss_auto_idle = True  # what is left cannot be read now: try again after the next scan
        self._missing_status_done()
        if self.missing_combo.currentData():
            self.refresh()

    def _missing_status_done(self):
        done, bad = missing.counts(self.index)
        self.miss_status.setText("Missing files: %s of %s checked items" % (_n(bad), _n(done)) if done else "")

    def start_missing_check(self, whole_library: bool):
        w = getattr(self, "missing_worker", None)
        if w is not None and w.isRunning() and getattr(w, "gentle", False) and not whole_library:
            w.stop()                     # this list goes first; the background check resumes later
            w.wait(5000)
        if w is not None and w.isRunning():
            self.statusBar().showMessage("Already checking for missing files", 4000)
            return
        ids = None
        if not whole_library:
            rows = self.model.rows
            ids = list(getattr(rows, "ids", None) or [x.id for x in rows])
        todo = missing.unchecked(self.index, ids)
        if not todo:
            done, bad = missing.counts(self.index)
            self.statusBar().showMessage("Everything here is checked already: %s items, %s with missing files"
                                         % (_n(done), _n(bad)), 8000)
            return
        self.missing_worker = w = MissingWorker(todo, self.missing_roots(), self.morph_vaults())
        w.batch.connect(self._missing_batch)
        w.progress.connect(lambda i, n: self.statusBar().showMessage(
            "Checking for missing files: %s of %s" % (_n(i), _n(n))))
        w.asked = True                   # started by hand: it is not stopped for files that come in
        w.finished.connect(self._missing_finished)
        applog.log("missing files: checking %d items" % len(todo))
        w.start()

    def _missing_finished(self):
        done, bad = missing.counts(self.index)
        applog.log("missing files: %d items checked so far, %d with missing files" % (done, bad))
        away = getattr(getattr(self, "missing_worker", None), "away", None)
        self.statusBar().showMessage("Checked %s items: %s need files that are not installed (filter: Missing files)"
                                     % (_n(done), _n(bad)) + (". The rest waits: %s can't be reached" % ", ".join(away) if away else ""),
                                     15000)
        if self.missing_combo.currentData():
            self.refresh()

    def missing_worker_busy(self) -> bool:
        w = getattr(self, "missing_worker", None)
        return w is not None and w.isRunning()

    def stop_missing_check(self):
        w = getattr(self, "missing_worker", None)
        if w is not None and w.isRunning():
            w.stop()

    def _reopen_wanted(self):
        """"What do I need to get?" is open while files came in: show it again without what is there now."""
        dlg = getattr(self, "_wanted_dlg", None)
        if dlg is None or not dlg.isVisible():
            return
        find, tb = dlg.findChild(QLineEdit), dlg.findChild(QTextBrowser)
        typed, at = find.text() if find else "", tb.verticalScrollBar().value()
        dlg.accept()
        QTimer.singleShot(0, lambda: self.show_wanted_products(typed, at))

    def show_wanted_products(self, typed="", at=0):
        import html as _h
        done, bad = missing.counts(self.index)
        old = missing.outdated(self.index)
        want = missing.wanted_products(self.index)
        n_placed, found = missing.misplaced_files(self.index)
        extra, made_for = missing.addons_only(want)
        at_saved = saved.where({f for e in want for f in e["files"]})
        mine = [saved.best(e["files"], at_saved) for e in want]
        dlg = QDialog(self)
        dlg.setWindowTitle("What do I need to get?")
        dlg.resize(760, 600)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setOpenLinks(False)

        def clicked(url):
            if url.toString() == "assetloom:place":
                dlg.accept()
                self.put_in_place(found)
            elif url.toString() == "assetloom:allsaved":
                dlg.accept()
                self.install_all_saved()
            elif url.toString() == "assetloom:saved":
                dlg.accept()
                self.show_saved_downloads()
            elif url.toString().startswith("assetloom:fromsaved:"):
                dlg.accept()
                self.install_zips([mine[int(url.toString().rsplit(":", 1)[1])][0]], ready=True)
                self.show_wanted_products()
            elif url.toString().startswith("assetloom:gone?"):
                dlg.accept()
                self.show_gone(url.toEncoded().data().decode())
                self.show_wanted_products()
            elif url.toString().startswith(("assetloom:hide:", "assetloom:drop:")):
                dlg.accept()
                _scheme, what, i = url.toString().split(":")
                self._mark_ids(want[int(i)]["ids"], "hidden" if what == "hide" else "miss_ok", True)
                self.show_wanted_products()
            elif url.toString().startswith("assetloom:show:"):
                dlg.accept()
                e = want[int(url.toString().rsplit(":", 1)[1])]
                viewstate.show_picked(self, e["ids"], "Items that need " + (e.get("full") or e["name"] or "an unknown product"))
            elif url.toString() == "assetloom:addons":
                dlg.accept()
                viewstate.show_picked(self, extra, "Add-ons for products I don't have")
            elif url.toString() == "assetloom:hideaddons":
                dlg.accept()
                self.hide_addons(extra, len(made_for))
                self.show_wanted_products()
            elif url.toString() == "assetloom:check":
                dlg.accept()
                self.start_missing_check(True)
            else:
                QDesktopServices.openUrl(url)
        tb.anchorClicked.connect(clicked)
        rows = ["<p>%s items checked, %s need files that are not where DAZ Studio looks. Nothing is downloaded "
                "by AssetLoom.</p>" % (_n(done - old), _n(bad - old))]
        if old:
            rows.append("<p><b>%s more item%s must be checked again</b>, because AssetLoom now recognises more false "
                        "alarms. %s not in this list yet. %s</p>" % (
                            _n(old), "" if old == 1 else "s", "It is" if old == 1 else "They are",
                            "The check is running, so look again in a few minutes."
                            if self.missing_worker_busy() else "<a href='assetloom:check'>Check now</a>"))
        if found:
            rows.append("<p><b>You already have %s of the missing files.</b> They are in the "
                        "wrong folder of your library or have a slightly different name, and %s item%s need%s them. <a href='assetloom:place'>Put them "
                        "all in place</a></p>" % (_n(len(found)), _n(n_placed), "" if n_placed == 1 else "s",
                                                  "s" if n_placed == 1 else ""))
        if want:
            n = sum(bool(p) for p, _k in mine)
            rows.append("<p><b>%s of these products %s in your saved downloads.</b> <a href='assetloom:allsaved'><b>Install "
                        "%s</b></a> \u00b7 <a href='assetloom:saved'>Show the downloads</a></p>" % (
                            _n(n), "is" if n == 1 else "are", "it" if n == 1 else "them all") if n else
                        "<p><b>You may have some of these already.</b> <a href='assetloom:saved'>Look in my saved "
                        "downloads</a>, for example on your server.</p>")
            if extra:
                rows.append("<p><b>%s item%s only an add-on</b>, such as materials for %s, and your library has nothing of the "
                            "product %s made for. <a href='assetloom:addons'>Show them</a> \u00b7 <a href='assetloom:hideaddons'>"
                            "Remove them all from my view</a></p>" % (
                                _n(len(extra)), " is" if len(extra) == 1 else "s are", _h.escape(made_for[0]),
                                "it is" if len(extra) == 1 else "they are"))
            rows.append("<h3>%s product%s to get, most needed first</h3>" % (_n(len(want)), "" if len(want) == 1 else "s"))
            top = len({i for e in want[:25] for i in e["ids"]})
            if len(want) > 50:
                rows.append("<p>The first 25 are behind %s of the items, so start at the top.</p>" % _n(top))
        elif not found and not old:
            rows.append("<p>Nothing is missing in the items checked so far. Use Tools &gt; "
                        "Missing files &gt; Check the whole library to check more.</p>")
        head = len(rows)             # what comes before the products
        text = []
        roots = self.missing_roots()
        for i, e in enumerate(want):
            page = missing.product_page(e)
            there = missing.partly_there(e["dirs"], roots) if e["why"] == "folder" else 0
            links = [x for x in (("Open the product page", page), ("file list", missing.readme_page(e)),
                                 # these pages were found by name: keep a way to look further
                                 self._search_links(dict(e, name=e.get("full") or e["name"]))[-1]
                                 if e["vendor"] and missing.stores(self.settings) else ("", "")) if x[1]] if page \
                else self._search_links(dict(e, name=e.get("full") or e["name"]))
            text.append("%s%s\t%d items\t%s" % (e.get("full") or e["name"], " by " + e["vendor"] if e["vendor"] else "", e["items"],
                                               links[0][1] if links else ""))
            rows.append("<p><b>%s</b>%s &nbsp; <span style='color:#999'>needed by</span> <a href='assetloom:show:%d'>%s item%s</a>"
                        "<span style='color:#999'>%s</span><br>%s%s"
                        "<br><span style='color:#999'>Do not want %s?</span> <a href='assetloom:hide:%d'>Remove from my "
                        "view</a> \u00b7 <a href='assetloom:drop:%d'>Only take off this list</a></p>" % (
                _h.escape(e.get("full") or e["name"] or "(unknown product)"), (" by " + _h.escape(e["vendor"])) if e["vendor"] else "",
                i, _n(e["items"]), "" if e["items"] == 1 else "s",
                ", called %s in its files" % _h.escape(e["name"]) if e.get("full") else
                {"own": ", installed but not complete", "folder": ", name taken from the folder"}.get(e["why"], ""),
                "<span style='color:#7c7'>In your saved downloads:</span> %s (%s of %s missing files) "
                "<a href='assetloom:fromsaved:%d'><b>Install it</b></a><br>" % (
                    _h.escape(os.path.basename(mine[i][0])), _n(mine[i][1]), _n(len(e["files"])), i) if mine[i][0] else "",
                ("Its folders are there, with %s other file%s. If you have the product, install it again.<br>" % (
                    _n(there), "" if there == 1 else "s") if there else "") +
                self._gone_html(e, " \u00b7 ".join('<a href="%s">%s</a>' % (_h.escape(u), _h.escape(label))
                                                for label, u in links)),
                "this item" if e["items"] == 1 else "these items", i, i))
        names = [" ".join((e["name"], e.get("full", ""), e["vendor"], *e.get("also", ()))).lower() for e in want]

        def fill(typed=""):
            words = typed.lower().split()
            hits = [r for r, n in zip(rows[head:], names) if all(w in n for w in words)]
            tb.setHtml("".join(hits or ["<p>No product to get has that name.</p>"]) if words else "".join(rows))
        fill()
        if len(want) > 10:
            find = QLineEdit(placeholderText="Find a product or maker in this list")
            find.setClearButtonEnabled(True)
            find.textChanged.connect(fill)
            v.addWidget(find)
        v.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        if text:
            b = bb.addButton("Copy list", QDialogButtonBox.ActionRole)
            b.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(text)))
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if typed and len(want) > 10:
            find.setText(typed)
        if at:
            QTimer.singleShot(0, lambda: tb.verticalScrollBar().setValue(at))
        self._wanted_dlg = dlg
        dlg.exec()
        self._wanted_dlg = None

    def show_in_list(self):
        """Scroll the list back to the selected item's card."""
        r = self.current
        if r is None:
            return
        if r.id in self.model.pos:
            ix = self.model.index(self.model.pos[r.id])
            self.view.setCurrentIndex(ix)
            self.view.scrollTo(ix, QAbstractItemView.PositionAtCenter)
            self.view.setFocus()
        else:
            self.reveal_asset(r.id)

    def go_back(self):
        """Back to the item looked at before this one, and to its place in the list."""
        while self._trail:
            aid = self._trail.pop()
            if self.current is not None and aid == self.current.id:
                continue
            self._trail_skip = True
            try:
                if aid in self.model.pos:
                    ix = self.model.index(self.model.pos[aid])
                    self.view.setCurrentIndex(ix)
                    self.view.scrollTo(ix, QAbstractItemView.PositionAtCenter)
                    self.view.setFocus()
                else:
                    self.reveal_asset(aid)
            finally:
                self._trail_skip = False
            break
        self.b_back.setEnabled(bool(self._trail))

    def reveal_asset(self, asset_id):
        """Jump to an asset in the Local view."""
        self.show_page(0)
        r = self.index.get(asset_id)
        if r is None:
            return
        if r.id not in self.model.pos:
            self.search.clear()
            self.reset_filters()
            self._select_sidebar(("dir", r.dir)) or self._select_sidebar(("all", None))
        if r.id in self.model.pos:
            ix = self.model.index(self.model.pos[r.id])
            self.view.setCurrentIndex(ix)
            self.view.scrollTo(ix, QAbstractItemView.PositionAtCenter)

    def _select_sidebar(self, data) -> bool:
        it = self._find_node(data)
        if it is not None:
            self.tree.setCurrentItem(it)
        return it is not None

    def _build_details(self) -> QWidget:
        from PySide6.QtWidgets import QScrollArea
        outer = QScrollArea()
        outer.setWidgetResizable(True)
        outer.setMinimumWidth(350)
        outer.setFrameShape(QFrame.NoFrame)
        outer.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        w = QWidget()
        outer.setWidget(w)
        lay = QVBoxLayout(w)
        self.d_name = CopyLabel(wordWrap=True)
        self.d_name.setTextFormat(Qt.PlainText)
        self.d_name.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(self.d_name)
        self.d_sub = CopyLabel()
        self.d_sub.setStyleSheet("color:#999")
        lay.addWidget(self.d_sub)
        self.d_tabs = QTabWidget()
        self.d_preview = MediaView()
        self.d_preview.setMinimumSize(300, 300)
        self.d_preview.setStyleSheet("background:#262626;border-radius:6px")
        self.d_tabs.addTab(self.d_preview, "Preview")
        self.viewer = ViewerPanel(convert_fn=self._convert_for_viewer)
        self.d_tabs.addTab(self.viewer, "3D view")
        self.d_tabs.currentChanged.connect(
            lambda i: i == 1 and self.current and self.viewer.show_row(self.current))
        self.d_tabs.setFixedHeight(370)
        lay.addWidget(self.d_tabs)
        prow = QHBoxLayout()
        self.d_prev_btn = QToolButton(text="\u25c0")
        self.d_next_btn = QToolButton(text="\u25b6")
        self.d_prev_label = QLabel()
        self.d_prev_label.setStyleSheet("color:#999")
        self.d_prev_btn.clicked.connect(lambda: self._cycle_preview(-1))
        self.d_next_btn.clicked.connect(lambda: self._cycle_preview(1))
        prow.addWidget(self.d_prev_btn)
        prow.addWidget(self.d_prev_label, 1, Qt.AlignCenter)
        prow.addWidget(self.d_next_btn)
        self.d_unblur = QToolButton(text="Show picture")
        self.d_unblur.setToolTip("This item is adult content and is shown blurred "
                                 "(filter: All, blur adult content)")
        self.d_unblur.setVisible(False)
        self.d_unblur.clicked.connect(self._reveal_preview)
        prow.addWidget(self.d_unblur)
        self._reveal_id = None
        lay.addLayout(prow)

        rrow = QHBoxLayout()
        rrow.addWidget(QLabel("Resolution"))
        self.d_res_combo = QComboBox()
        self.d_res_combo.setToolTip("Which texture set Send to Blender and drag and drop use")
        self.d_res_combo.currentIndexChanged.connect(
            lambda: setattr(self.model, "drag_resolution", self.d_res_combo.currentData() or ""))
        rrow.addWidget(self.d_res_combo, 1)
        self.d_res_row = QWidget()
        self.d_res_row.setLayout(rrow)
        lay.addWidget(self.d_res_row)
        btns = QHBoxLayout()
        self.b_blender = QPushButton("Send to Blender")
        self.b_blender.clicked.connect(lambda: self.send_selected("blender"))
        self.b_daz = QPushButton("Send to DAZ")
        self.b_daz.clicked.connect(lambda: self.send_selected("daz"))
        btns.addWidget(self.b_blender)
        btns.addWidget(self.b_daz)
        self.b_outfit = QPushButton("+ Outfit")
        self.b_outfit.setToolTip("Put it in the outfit bar under the list, together with what you pick from other searches, and send "
                                 "it all at once (O)")
        self.b_outfit.clicked.connect(lambda: self.current and self.outfit.add([self.current]))
        btns.addWidget(self.b_outfit)
        lay.addLayout(btns)
        self.show_transfer = QCheckBox("Show what goes to DAZ before sending")
        self.show_transfer.setToolTip("Before a material or style is sent, a window lists its item and every style.\n"
                                      "Off: it is sent straight away. The window still opens when an item is not\n"
                                      "installed or not recognised.")
        self.show_transfer.setChecked(bool(self.settings.get("daz_transfer_window", True)))
        self.show_transfer.toggled.connect(self.set_transfer_window)
        lay.addWidget(self.show_transfer)
        self.ask_heavy = QCheckBox("Offer the lighter copy of very heavy items")
        self.ask_heavy.setToolTip("Asks before an item goes to DAZ Studio whose pictures take a quarter of your\n"
                                  "graphics card or more. Off: it is sent as it is.")
        self.ask_heavy.setChecked(bool(self.settings.get("daz_heavy_window", True)))
        self.ask_heavy.toggled.connect(self.set_heavy_window)
        lay.addWidget(self.ask_heavy)
        hint = QLabel("Tip: drag tiles onto objects in Blender, or onto the DAZ window "
                      "(pick the app under 'Drag to').", wordWrap=True)
        hint.setStyleSheet("color:#777;font-size:11px")
        lay.addWidget(hint)
        self.d_miss_head = self._heading("Missing files")
        lay.addWidget(self.d_miss_head)
        self.d_miss = CopyLabel("")
        self.d_miss.setWordWrap(True)
        self.d_miss.setTextFormat(Qt.RichText)
        self.d_miss.linkActivated.connect(self._missing_link)
        lay.addWidget(self.d_miss)
        mrow = QHBoxLayout()
        self.b_miss_copy = QPushButton("Copy list")
        self.b_miss_copy.setToolTip("Copy the missing files and the products they belong to")
        self.b_miss_copy.clicked.connect(self._copy_missing)
        self.b_miss_again = QPushButton("Check again")
        self.b_miss_again.setToolTip("Look again, for example after installing the product")
        self.b_miss_again.clicked.connect(lambda: self._check_missing_current(force=True))
        mrow.addWidget(self.b_miss_copy)
        mrow.addWidget(self.b_miss_again)
        mrow.addStretch(1)
        lay.addLayout(mrow)
        self._miss_result = None
        self._miss_jobs: dict[str, MissingWorker] = {}
        self._miss_fresh: dict[str, float] = {}
        QTimer.singleShot(15000, self._look_after_start)   # results from an older version
        self.miss_status = QLabel("")
        self.miss_status.setStyleSheet("color:#999; padding:0 8px")
        self.miss_status.setToolTip("Background check for DAZ items whose files are not installed. "
                                    "See them with the filter Files: Missing files.")
        self.statusBar().addPermanentWidget(self.miss_status)
        self._miss_auto_idle = self._loads_done = False
        self._todo_task = None           # what a look from before finds does not count
        self._miss_auto_timer = QTimer(self)
        self._miss_auto_timer.setInterval(90000)
        self._miss_auto_timer.timeout.connect(self._auto_missing_tick)
        self._miss_auto_timer.start()
        QTimer.singleShot(45000, self._auto_missing_tick)
        row = QHBoxLayout()
        self.d_fav = QCheckBox("Favorite")
        self.d_fav.toggled.connect(self._toggle_fav)
        row.addWidget(self.d_fav)
        self.d_rating = QComboBox()
        self.d_rating.addItem("No rating", 0)
        for n in range(1, 6):
            self.d_rating.addItem("\u2605" * n + "\u2606" * (5 - n), n)
        self.d_rating.setToolTip("Rating (keys 0-5 in the grid)")
        self.d_rating.currentIndexChanged.connect(
            lambda _i: self.current and self.rate_rows([self.current], self.d_rating.currentData()))
        row.addWidget(self.d_rating)
        self.b_light = QPushButton("Use as 3D lighting")
        self.b_light.setToolTip("Light the 3D viewer with this HDRI")
        self.b_light.clicked.connect(lambda: self.current and self.viewer.set_environment(
            self.current.primary_path))
        row.addWidget(self.b_light)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.b_open = QPushButton("Open")
        self.b_open.clicked.connect(lambda: self.current and bridge.open_with_system(
            self.current.primary_path))
        self.b_reveal = QPushButton("Show in folder")
        self.b_reveal.clicked.connect(lambda: self.current and bridge.reveal(self.current.primary_path))
        row.addWidget(self.b_open)
        row.addWidget(self.b_reveal)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.b_locate = QPushButton("Show in list")
        self.b_locate.setToolTip("Scroll the list back to this item's card (Ctrl+L)")
        self.b_locate.setShortcut("Ctrl+L")
        self.b_locate.clicked.connect(self.show_in_list)
        self.b_back = QPushButton("\u25c0 Back")
        self.b_back.setToolTip("Go back to the item you looked at before this one (Alt+Left)")
        self.b_back.setShortcut("Alt+Left")
        self.b_back.clicked.connect(self.go_back)
        self.b_back.setEnabled(False)
        row.addWidget(self.b_locate)
        row.addWidget(self.b_back)
        lay.addLayout(row)
        self._trail: list[str] = []      # items looked at before the current one
        self._trail_skip = False

        lay.addWidget(self._heading("Properties"))
        form = QFormLayout()
        self.d_loc, self.d_maps, self.d_size, self.d_formats, self.d_tile, self.d_src = (
            CopyLabel(wordWrap=True) for _ in range(6))
        self.d_product, self.d_figure, self.d_memory = (CopyLabel(wordWrap=True) for _ in range(3))
        self.d_memory.setToolTip(texmem.HINT)
        self.d_product.setTextFormat(Qt.RichText)
        self.d_figure.setTextFormat(Qt.PlainText)
        self.d_product.linkActivated.connect(self._product_link)
        self.d_loc.setTextFormat(Qt.RichText)
        self.d_loc.linkActivated.connect(lambda p: bridge.reveal(p))
        self.d_src.setOpenExternalLinks(True)
        for label, wid in (("Location", self.d_loc), ("Maps", self.d_maps), ("Size", self.d_size),
                           ("In a render", self.d_memory), ("Formats", self.d_formats), ("Tiling", self.d_tile),
                           ("Source", self.d_src), ("Product", self.d_product),
                           ("Fits", self.d_figure)):
            # long paths must wrap, not widen the panel and push buttons off screen
            wid.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            wid.setMinimumWidth(50)
            form.addRow(label, wid)
        self.d_form = form
        self.d_tags = QLineEdit(placeholderText="tags, comma separated")
        self.d_tags.editingFinished.connect(self._save_tags)
        form.addRow("Tags", self.d_tags)
        self.d_note = QLineEdit(placeholderText="a note to yourself, found by search")
        self.d_note.editingFinished.connect(self._save_note)
        form.addRow("Note", self.d_note)
        self.d_scenes = CopyLabel(wordWrap=True)
        self.d_scenes.setTextFormat(Qt.RichText)
        self.d_scenes.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.d_scenes.setMinimumWidth(50)
        self.d_scenes.linkActivated.connect(lambda p: self.show_scene_use([p]))
        form.addRow("In scenes", self.d_scenes)
        lay.addLayout(form)

        self.d_files_head = self._heading("Files")
        lay.addWidget(self.d_files_head)
        self.d_files = InnerList()
        self.d_files.setIconSize(QSize(36, 36))
        self.d_files.setMinimumHeight(180)
        self.d_files.setDragEnabled(True)
        self.d_files.itemDoubleClicked.connect(lambda it: bridge.reveal(it.data(Qt.UserRole)))
        self.d_files.setContextMenuPolicy(Qt.CustomContextMenu)
        self.d_files.customContextMenuRequested.connect(self._files_menu)
        lay.addWidget(self.d_files)
        self.d_rel_head = self._heading("Related assets")
        lay.addWidget(self.d_rel_head)
        self.d_styles = QLabel("")
        self.d_styles.linkActivated.connect(lambda _href: self.show_styles())
        lay.addWidget(self.d_styles)
        self.d_design = QLabel("<a style='color:#d9822b' href='design'>Remove text or add a design</a>")
        self.d_design.setToolTip("Takes a printed text or logo off the clothing and puts your own picture or text on it")
        self.d_design.linkActivated.connect(lambda _href: self.open_designer())
        lay.addWidget(self.d_design)
        self.d_tailor = QLabel("<a style='color:#d9822b' href='tailor'>Change its shape and fit</a>")
        self.d_tailor.setToolTip("Shorter or longer sleeves, legs and hems, tighter or looser, with a zipper, buttons or pockets")
        self.d_tailor.linkActivated.connect(lambda _href: self.open_tailor())
        lay.addWidget(self.d_tailor)
        self.d_upgrade = QLabel("<a style='color:#d9822b' href='upgrade'>Make it work on another Genesis model</a>")
        self.d_upgrade.setToolTip("Makes a new item that fits an older or a newer Genesis model")
        self.d_upgrade.linkActivated.connect(lambda _href: self.open_upgrade())
        lay.addWidget(self.d_upgrade)
        self.d_lighter = QLabel(wordWrap=True)
        self.d_lighter.setToolTip("A copy with smaller pictures, which takes less graphics memory in a render")
        self.d_lighter.linkActivated.connect(self._lighter_link)
        lay.addWidget(self.d_lighter)
        self._show_memory("")
        self.d_related = InnerList()
        self.d_related.setIconSize(QSize(40, 40))
        self.d_related.setMinimumHeight(140)
        self.d_related.itemClicked.connect(lambda it: self.reveal_asset(it.data(Qt.UserRole)))
        self.model.signals.done.connect(self._related_picture)
        lay.addWidget(self.d_related)
        lay.addStretch(1)
        self.previews: list[str] = []
        self.preview_i = 0
        self.show_details(QModelIndex())
        return outer

    @staticmethod
    def _heading(text):
        h = QLabel(text)
        h.setStyleSheet("font-weight:600;margin-top:8px;border-bottom:1px solid #3a3a3a;"
                        "padding-bottom:3px")
        return h

    def _files_menu(self, pos):
        it = self.d_files.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("Show in Explorer", lambda: bridge.reveal(path))
        m.addAction("Open", lambda: bridge.open_with_system(path))
        m.addAction("Copy path", lambda: QApplication.clipboard().setText(path))
        m.addAction("Copy name", lambda: QApplication.clipboard().setText(it.text().split("\n")[0]))
        m.exec(self.d_files.viewport().mapToGlobal(pos))
        m.deleteLater()

    def _cycle_preview(self, step):
        if not self.previews:
            return
        self.preview_i = (self.preview_i + step) % len(self.previews)
        self._show_preview_image()

    def _reveal_preview(self):
        self._reveal_id = self.current.id if self.current is not None else None
        self._show_preview_image()

    def _show_preview_image(self):
        r = self.current
        if r is None:
            self.d_unblur.setVisible(False)
            return
        hidden = self.model.is_blurred(r) and self._reveal_id != r.id
        self.d_unblur.setVisible(hidden)
        if hidden:
            self.d_prev_btn.setVisible(False)
            self.d_next_btn.setVisible(False)
            self.d_prev_label.setText("Adult content, blurred")
            try:
                p = thumbs.make_thumbnail(r, config.THUMB_DIR, 320, prefer_render=True)
                self.d_preview.setPixmap(blurred_icon(QIcon(QPixmap(p)), 320).pixmap(320, 320))
            except Exception:
                self.d_preview.setText("Adult content")
            return
        n, ratio = len(self.previews), self.devicePixelRatioF()
        self.d_prev_btn.setVisible(n > 1)
        self.d_next_btn.setVisible(n > 1)
        self.d_prev_label.setText(("Preview %d of %d" % (self.preview_i + 1, n)) if n > 1 else "")
        try:
            if n and self.preview_i > 0 and is_clip(self.previews[self.preview_i]):
                self.d_prev_label.setText("Clip %d of %d  (click to pause)" % (self.preview_i + 1, n))
                self.d_preview.show_clip(self.previews[self.preview_i], QSize(320, 320))
            elif n and self.preview_i > 0:
                pm = picture(self.previews[self.preview_i], 1024)
                if pm.isNull():
                    raise ValueError("This picture can't be read: " + os.path.basename(self.previews[self.preview_i]))
                self.d_preview.setPixmap(fitted(pm, QSize(320, 320), ratio) if max(pm.width(), pm.height()) > 320 else
                                         pm.scaled(320, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                p = thumbs.make_thumbnail(r, config.THUMB_DIR, 640 if ratio > 1 else 320, prefer_render=True)
                self.d_preview.setPixmap(fitted(QPixmap(p), QSize(320, 320), ratio))
        except Exception as exc:
            self.d_preview.setText("No preview\n" + str(exc)[:80])

    # ------------------------------------------------------------ sidebar
    def _update_window(self):
        """Tell the thumbnail jobs which rows are on screen, so a fast scroll doesn't
        leave thousands of off-screen thumbnails queued ahead of the visible ones."""
        win = visible_rows(self.view)
        if win != self.model.window:
            self.model.window = win
            self.view.viewport().update()    # tiles skipped under the old window ask again
        if hasattr(self, "count_label"):
            noun = "product" if self.group_combo.currentData() == "products" else "item"
            self.count_label.setText(count_text(win, self.model.rowCount(), noun))

    def _toggle_copies(self, hide: bool):
        self.settings["hide_copies"] = bool(hide)
        config.save(self.settings)
        self.reload_sidebar()
        self.refresh()

    def reload_sidebar(self):
        with applog.timed("reload_sidebar"):
            self.index.hide_copies = bool(self.settings.get("hide_copies", True))
            self.index._stamp_now = self.index._stamp()
            try:
                return self._reload_sidebar()
            finally:
                self.index._stamp_now = ""

    def _reload_sidebar(self):
        self._copy_count = None
        self.index.hide_copies = bool(self.settings.get("hide_copies", True))
        sel = self.tree.selectedItems()
        keep = sel[0].data(0, Qt.UserRole) if sel else ("all", None)
        was_open = [it.data(0, Qt.UserRole) for it in self._iter_tree()
                    if it.isExpanded() and it.data(0, Qt.UserRole)]
        self._later: dict = {}           # what goes under a node that was not opened yet
        self.tree.blockSignals(True)
        self.tree.clear()
        counts = self.index.counts()
        total = sum(counts.values())
        lib = self._section("Library")
        QTreeWidgetItem(lib, ["All assets  (%s)" % _n(total)]).setData(0, Qt.UserRole, ("all", None))
        QTreeWidgetItem(lib, ["\u2605 Favorites"]).setData(0, Qt.UserRole, ("fav", None))
        QTreeWidgetItem(lib, ["Recently used"]).setData(0, Qt.UserRole, ("recent", None))
        fixes = picfix.counts(self.index, listed=True)
        n_open = fixes.get("waiting", 0) + fixes.get("failed", 0)
        if n_open:
            QTreeWidgetItem(lib, ["Flagged for picture fix  (%s)" % _n(n_open)]).setData(
                0, Qt.UserRole, ("picfix", "open"))
        if fixes.get("done"):
            QTreeWidgetItem(lib, ["Fixed pictures  (%s)" % _n(fixes["done"])]).setData(
                0, Qt.UserRole, ("picfix", "done"))
        for t, label in TYPE_LABELS.items():
            if not counts.get(t) and t in ("poser", "video"):
                continue
            it = QTreeWidgetItem(lib, ["%s  (%s)" % (label, _n(counts.get(t, 0)))])
            it.setData(0, Qt.UserRole, ("type", t))
            if t in ("daz", "poser"):
                details = self.index.category_details(t)
                for sub, n in self.index.subtypes(t):
                    si = QTreeWidgetItem(it, ["%s  (%s)" % (sub, _n(n))])
                    si.setData(0, Qt.UserRole, ("sub", (t, sub)))
                    si.setToolTip(0, kinds.HINTS.get(sub, ""))
                    for cat, cn in details.get(sub, []):   # Smart-Content style second level
                        leaf = cat.split("/", 1)[1] if "/" in cat else cat
                        ci = QTreeWidgetItem(si, ["%s  (%s)" % (leaf, _n(cn))])
                        ci.setToolTip(0, cat)
                        ci.setData(0, Qt.UserRole, ("extra", 'cat:"%s"' % cat.replace('"', "")))
        daz_top = None
        figs = self.index.daz_groups("figure")
        prods = self.index.daz_groups("product")
        if figs or prods:
            daz_top = self._section("DAZ content")
            if figs:
                fi = QTreeWidgetItem(daz_top, ["By figure"])
                fi.setData(0, Qt.UserRole, ("noop", None))
                for name, n in figs:
                    QTreeWidgetItem(fi, ["%s  (%s)" % (name, _n(n))]).setData(
                        0, Qt.UserRole, ("extra", 'figure:"%s"' % name))
                self.tree.expandItem(fi)
            if prods:
                pi = QTreeWidgetItem(daz_top, ["By product  (%s)" % _n(len(prods))])
                pi.setData(0, Qt.UserRole, ("noop", "products"))
                self._fill_later(pi, [("%s  (%s)" % (name, _n(n)), ("extra", 'product:"%s"' % name.replace('"', "")),
                                       None) for name, n in prods])
            for st, n in self.index.daz_groups("store"):
                QTreeWidgetItem(daz_top, ["Store: %s  (%s)" % (st, _n(n))]).setData(
                    0, Qt.UserRole, ("extra", 'store:"%s"' % st))
        smart = self.index.smart_paths()
        smart_top = None
        if smart:
            smart_top = self._section("Smart Content")
            self._add_smart_nodes(smart_top, smart)
        colls = self._section("Collections")
        for c in self.index.collections():
            it = QTreeWidgetItem(colls, ["%s  (%s)" % (c["name"], _n(c["n"]))])
            it.setData(0, Qt.UserRole, ("coll", c["id"]))
            it.setIcon(0, self._dot(c["color"]))
        QTreeWidgetItem(colls, ["+ New collection"]).setData(0, Qt.UserRole, ("newcoll", None))
        saved_ones = self.index.saved_searches()
        ss = None
        if saved_ones:
            ss = self._section("Saved searches")
            for s in saved_ones:
                it = QTreeWidgetItem(ss, [s["name"]])
                view = searches._view_of(s)
                it.setToolTip(0, searches.words_for(self, view) if view else s["query"])
                it.setData(0, Qt.UserRole, ("search", (s["id"], s["query"])))
        folders = self._section("Folders")
        for r in self.index.libraries():
            label = r["name"]
            if r["kind"] == "team":
                label = "\U0001F465 " + label
            elif is_network_path(r["path"]):
                label = "\U0001F310 " + label
            mirror = r["mirror_of"] if "mirror_of" in r.keys() else None
            it = QTreeWidgetItem(folders, [label])
            it.setToolTip(0, r["path"] if not mirror else
                          "%s\nSame files as %s, so its items are shown once. Right-click to use "
                          "this copy instead." % (r["path"], self._lib_path(mirror) or "another folder"))
            it.setData(0, Qt.UserRole, ("lib", r["id"]))
            it.setIcon(0, look.line_icon("folder"))
            counts_by_dir = self.index.dir_counts(r["id"])
            self._add_dir_nodes(it, r["path"], counts_by_dir.keys(), counts_by_dir)
            it.setText(0, "%s  (%s)" % (label, _n(sum(counts_by_dir.values()))) if not mirror or not self.index.hide_copies
                       else "%s  (same as %s)" % (label, self._lib_path(mirror) or "another folder"))
        for top in (lib, colls, folders, ss, daz_top, smart_top):
            if top is not None:
                self.tree.expandItem(top)
        for data in was_open:            # a scan does not close the folders you opened
            it = self._find_node(data)
            if it is not None:
                self._fill_node(it)
                it.setExpanded(True)
        self.tree.blockSignals(False)
        it = self._find_node(keep)
        if it is not None:
            self.tree.blockSignals(True)
            it.setSelected(True)
            self.tree.scrollToItem(it)
            self.tree.blockSignals(False)
        else:
            self.tree.blockSignals(True)
            lib.child(0).setSelected(True)
            self.tree.blockSignals(False)
            self.filter = self._blank_filter()
        cur = self.ext_combo.currentData()
        self.ext_combo.blockSignals(True)
        self.ext_combo.clear()
        self.ext_combo.addItem("Extension: Any", None)
        for e in self.index.extensions():
            self.ext_combo.addItem(e, e)
        self.ext_combo.setCurrentIndex(max(0, self.ext_combo.findData(cur)))
        self.ext_combo.blockSignals(False)
        cur = self.fit_combo.currentData()
        self.fit_combo.blockSignals(True)
        self.fit_combo.clear()
        self.fit_combo.addItem("Fits: Any", None)
        genders = {g for g, _ in self.index.daz_groups("gender")}
        for g in ("Female", "Male"):
            if g in genders:
                self.fit_combo.addItem("Any %s figure" % g.lower(), "gender:" + g)
        for name, n in figs:
            also = spelling.wearable_by(name)
            self.fit_combo.addItem("%s  (%s)" % (name, _n(sum(k for x, k in figs if x in also) if also else n)), name)
        self.fit_combo.setCurrentIndex(max(0, self.fit_combo.findData(cur)))
        self.fit_combo.setVisible(self.fit_combo.count() > 1)
        self.fit_combo.blockSignals(False)
        cur = self.cat_combo.currentData()
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        self.cat_combo.addItem("DAZ category: Any", None)
        for sub, n in self.index.subtypes("daz"):
            hint = kinds.HINTS.get(sub, "")
            self.cat_combo.addItem("%s  (%s)%s" % (sub, _n(n), "  \u00b7 " + hint if hint else ""), sub)
        self.cat_combo.view().setMinimumWidth(self.cat_combo.view().sizeHintForColumn(0) + 30)
        self.cat_combo.setCurrentIndex(max(0, self.cat_combo.findData(cur)))
        self.cat_combo.setVisible(self.cat_combo.count() > 1)
        self.cat_combo.blockSignals(False)
        lockout.prepare(self)

    def _section(self, title):
        it = QTreeWidgetItem(self.tree, [title])
        it.setFlags(Qt.ItemIsEnabled)
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        return it

    @staticmethod
    def _dot(color):
        pm = QPixmap(12, 12)
        pm.fill(QColor(color))
        return QIcon(pm)

    def _add_smart_nodes(self, top, paths):
        """DAZ Smart Content categories as a tree ('Wardrobe' > 'Shirts'), counts summed up."""
        totals: dict[str, int] = {}
        for path, n in paths:
            parts = path.split("/")
            for i in range(1, len(parts) + 1):
                key = "/".join(parts[:i])
                totals[key] = totals.get(key, 0) + n
        nodes: dict[str, QTreeWidgetItem] = {}
        for key in sorted(totals, key=str.lower):
            parent_key, _, leaf = key.rpartition("/")
            node = QTreeWidgetItem(nodes.get(parent_key, top), ["%s  (%s)" % (leaf, _n(totals[key]))])
            node.setToolTip(0, key.replace("/", " > "))
            node.setData(0, Qt.UserRole, ("extra", 'smart:"%s"' % key.replace('"', "")))
            nodes[key] = node

    def _add_dir_nodes(self, lib_item, root, dirs, counts=None):
        """Folder tree of a library, built from the folders that hold assets,
        each with the number of assets inside it (subfolders included). A folder's
        subfolders become tree items when it is opened: a library can have 30,000."""
        counts = counts or {}
        root_n = root.rstrip("\\/") or root
        root_key = os.path.normcase(root_n)
        kids: dict[str, list] = {root_key: []}      # folder key -> [(name, path, key)]
        totals: dict[str, int] = {}
        for d in sorted(dirs, key=lambda x: x.lower()):
            # plain string work: os.path.relpath on 90,000 folders takes seconds
            low = os.path.normcase(d)
            if not low.startswith(root_key) or len(d) <= len(root_n) \
                    or d[len(root_n)] not in "\\/":
                continue
            n = counts.get(d, 0)
            cur, parent = root_n, root_key
            for p, k in zip(d[len(root_n):].replace("\\", "/").split("/"),
                            low[len(root_n):].replace("\\", "/").split("/")):
                if not p:
                    continue
                cur = cur + os.sep + p
                key = parent + os.sep + k
                if key not in kids:
                    kids[key] = []
                    kids[parent].append((p, cur, key))
                totals[key] = totals.get(key, 0) + n
                parent = key

        def rows(key):
            return [("%s  (%s)" % (name, _n(totals.get(k, 0))), ("dir", path), (lambda k=k: rows(k)) if kids[k] else None)
                    for name, path, k in kids[key]]
        self._fill_later(lib_item, rows(root_key))

    def _fill_later(self, item, rows):
        """Give a node its children when it is opened. ``rows``: (text, data, None or a function
        that returns the rows below that one)."""
        if rows:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
            self._later[repr(item.data(0, Qt.UserRole))] = rows

    def _fill_node(self, item):
        rows = getattr(self, "_later", {}).pop(repr(item.data(0, Qt.UserRole)), None)
        if rows is None:
            return
        made = []
        for text, data, below in rows() if callable(rows) else rows:
            it = QTreeWidgetItem([text])
            it.setData(0, Qt.UserRole, data)
            if data[0] == "dir":
                it.setToolTip(0, data[1])
            if below:
                it.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
                self._later[repr(data)] = below
            made.append(it)
        item.addChildren(made)
        item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicatorWhenChildless)

    def _find_node(self, data):
        """The sidebar node with this data. Closed folders on the way to it are filled in."""
        if not data:
            return None
        if data[0] == "dir":
            want = os.path.normcase(data[1])
            for it in self._iter_tree():
                d = it.data(0, Qt.UserRole)
                if not d or d[0] != "lib":
                    continue
                root = os.path.normcase((self._lib_path(d[1]) or "").rstrip("\\/"))
                if not root or not want.startswith(root) or want[len(root):len(root) + 1] not in ("/", "\\"):
                    continue
                node = it
                while node is not None:
                    self._fill_node(node)
                    for i in range(node.childCount()):
                        c = os.path.normcase(node.child(i).data(0, Qt.UserRole)[1])
                        if c == want:
                            return node.child(i)
                        if want.startswith(c) and want[len(c):len(c) + 1] in ("/", "\\"):
                            node = node.child(i)
                            break
                    else:
                        node = None
            return None
        for it in self._iter_tree():
            if it.data(0, Qt.UserRole) == data:
                return it
        if data[0] == "extra" and str(data[1]).startswith("product:"):
            node = self._find_node(("noop", "products"))
            if node is not None and repr(node.data(0, Qt.UserRole)) in self._later:
                self._fill_node(node)
                return self._find_node(data)
        return None

    def _sidebar_changed(self):
        items = self.tree.selectedItems()
        if not items:
            return
        kind, val = items[0].data(0, Qt.UserRole) or ("all", None)
        if kind == "newcoll":
            self.new_collection()
            return
        if kind == "noop":
            return
        self.filter = self._blank_filter()
        if kind == "fav":
            self.filter["favorites"] = True
        elif kind == "recent":
            self.sort_combo.setCurrentIndex(self.sort_combo.findData("recent"))
        elif kind == "type":
            self.filter["types"] = [val]
        elif kind == "sub":
            self.filter["types"] = [val[0]]
            self.filter["subtype"] = val[1]
        elif kind == "picfix":
            self.filter["picture_fix"] = val
        elif kind == "lib":
            self.filter["library_id"] = val
        elif kind == "dir":
            self.filter["dir_prefix"] = val
        elif kind == "coll":
            self.filter["collection_id"] = val
        elif kind == "extra":
            self.filter["types"] = ["daz"]
            self.filter["extra"] = val
        elif kind == "search":
            note = searches.open_(self, *val)
        self.refresh()
        if kind == "search" and note:
            self.statusBar().showMessage(note, 10000)

    def _sidebar_clicked(self, it):
        """A saved search that is chosen already brings its filters back when they were changed since."""
        kind, val = it.data(0, Qt.UserRole) or ("", None)
        if kind == "search" and it.isSelected() and searches.again(self, *val):
            self._sidebar_changed()

    def _lib_path(self, lib_id):
        return next((r["path"] for r in self.index.libraries() if r["id"] == lib_id), None)

    def _sidebar_menu(self, pos):
        it = self.tree.itemAt(pos)
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            return
        kind, val = data
        menu = QMenu(self)
        if kind == "lib":
            path = self._lib_path(val)
            menu.addAction("Refresh folder", lambda: self.rescan(only=val))
            menu.addAction("Copy path", lambda: QApplication.clipboard().setText(path))
            menu.addAction("Show in Explorer", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
            menu.addSeparator()
            menu.addAction("New folder...", lambda: self.new_folder(path))
            if getattr(self, "clipboard", None):
                menu.addAction("Paste", lambda: self.paste_here(path))
            menu.addSeparator()
            if self.index.conn.execute("SELECT mirror_of FROM libraries WHERE id=?", (val,)).fetchone()[0]:
                menu.addAction("Use this copy as the main one", lambda: self.use_as_main(val))
            menu.addAction("Remove from library (keeps files)", lambda: self.remove_library(val))
        elif kind == "dir":
            lib = self.index.library_for_path(val)
            menu.addAction("Refresh folder", lambda: lib and self.refresh_folder(lib["id"], val))
            menu.addAction("Copy path", lambda: QApplication.clipboard().setText(val))
            menu.addAction("Show in Explorer", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(val)))
            menu.addSeparator()
            menu.addAction("Cut", lambda: self.clip_folder(val, True))
            menu.addAction("Copy", lambda: self.clip_folder(val, False))
            if getattr(self, "clipboard", None):
                menu.addAction("Paste", lambda: self.paste_here(val))
            menu.addAction("New subfolder...", lambda: self.new_folder(val))
            menu.addAction("Rename folder...", lambda: self.rename_folder(val))
            menu.addSeparator()
            menu.addAction("Remove this folder from my view", lambda: self.hide_folder(val))
            menu.addAction("Delete folder (to Recycle Bin)...", lambda: self.delete_folder(val))
        elif kind == "coll":
            menu.addAction("Rename collection...", lambda: self.rename_collection(val))
            menu.addAction("Send all to Blender", lambda: self.send_rows(self._coll_rows(val), "blender"))
            menu.addAction("Send all to DAZ", lambda: self.send_rows(self._coll_rows(val), "daz"))
            menu.addAction("Open in the outfit bar", lambda: self.outfit.open_saved(val))
            menu.addAction("Export as asset pack...", lambda: self.export_pack(self._coll_rows(val)))
            if self.settings.get("team_dir"):
                menu.addAction("Publish to team folder", lambda: self.publish_team(self._coll_rows(val)))
            if self.settings.get("sync_dir"):
                menu.addAction("Copy files to cloud folder", lambda: self.upload_cloud(self._coll_rows(val)))
            menu.addSeparator()
            menu.addAction("Delete collection (keeps assets)", lambda: self.delete_collection(val))
        elif kind == "search":
            menu.addAction("Change it to what the list shows now", lambda: searches.update(self, val[0]))
            menu.addAction("Rename...", lambda: searches.rename(self, val[0]))
            menu.addSeparator()
            menu.addAction("Delete saved search", lambda: searches.delete(self, val[0]))
        else:
            menu.deleteLater()
            return
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _assets_dropped(self, data, ids):
        rows = self.index.rows_of(ids)
        kind, val = data
        if kind == "coll":
            self.add_to_collection(val, [r.id for r in rows])
            return
        dest = val if kind == "dir" else self._lib_path(val)
        if dest and QMessageBox.question(self, APP_NAME, "Move %d asset(s) to\n%s?" % (len(rows), dest)) \
                == QMessageBox.Yes:
            self.move_rows(rows, dest)

    # ------------------------------------------------------------ grid
    def _set_icon_size(self, v: int):
        self.view.setIconSize(QSize(v, v))
        self.view.fit_columns()
        self.settings["thumb_size"] = v

    def refresh(self):
        self._steps = [("", time.perf_counter())]

        def note():         # what took the time, for the log
            t = self._steps
            return "refresh  %s  (%s)" % (self._view_note(), ", ".join(
                "%s %.1fs" % (b[0], b[1] - a[1]) for a, b in zip(t, t[1:]) if b[1] - a[1] >= 0.1))
        with applog.timed(note):
            return self._refresh()

    def _view_note(self) -> str:
        """What the list was showing, for the log: which filters, not what was typed."""
        bits = ["%d rows" % self.model.rowCount(), "sort " + str(self.sort_combo.currentData())]
        if self.group_combo.currentData() == "products":
            bits.append("products")
        for name, combo in (("works", self.app_combo), ("type", self.type_combo), ("fits", self.fit_combo),
                            ("category", self.cat_combo), ("length", self.length_combo), ("ext", self.ext_combo), ("tiling", self.tile_combo),
                            ("adult", self.adult_combo), ("missing", self.missing_combo)):
            if combo.currentData() is not None:
                bits.append("%s=%s" % (name, combo.currentData()))
        if self.search.text().strip():
            bits.append("search (%d chars)" % len(self.search.text().strip()))
        if self.folder_search.text().strip():
            bits.append("folder search")
        kind = (self.filter or {}).get("kind") if isinstance(self.filter, dict) else None
        if kind:
            bits.append("view " + str(kind))
        return ", ".join(bits)

    def _refresh(self):
        """Top search box searches everything; the folder box searches inside the
        folder / collection / category picked in the sidebar."""
        text_all = self.search.text().strip()
        text_folder = self.folder_search.text().strip()
        q = parse_query(text_all or text_folder)
        if q.errors:
            self.statusBar().showMessage("Search: " + "; ".join(q.errors), 4000)
        f = self._blank_filter() if text_all else self.filter
        types = list(f["types"])
        if self.type_combo.currentData():
            types = [self.type_combo.currentData()]
        query = text_all or (" ".join(x for x in (f.get("extra", ""), text_folder) if x))
        subtype = f["subtype"]
        if self.cat_combo.currentData():
            subtype = self.cat_combo.currentData()
            types = ["daz"]
        self.length_combo.setVisible(subtype == "Animation")
        if subtype != "Animation" and self.length_combo.currentIndex() > 0:     # no filter that can't be seen
            self.length_combo.blockSignals(True)
            self.length_combo.setCurrentIndex(0)
            self.length_combo.blockSignals(False)
        asked = dict(
            types=types, subtype=subtype, figure=self.fit_combo.currentData(),
            ext=self.ext_combo.currentData(), library_id=f["library_id"],
            favorites=f["favorites"], sort=self.sort_combo.currentData() or "name",
            collection_id=f["collection_id"], dir_prefix=f["dir_prefix"], picture_fix=f["picture_fix"],
            tileable=self.tile_combo.currentData(), works_with=self.app_combo.currentData(), adult=self.adult_combo.currentData(), missing=self.missing_combo.currentData(),
            length=self.length_combo.currentData(), lazy=True, hide_copies=bool(self.settings.get("hide_copies", True)))
        find = lambda words: self.index.search(text=words, **asked)       # noqa: E731
        rows = find(query)
        found = len(rows)
        rows, self._parts_out = itempage.arrange(self, rows, q, f, subtype)
        step = lambda name: self._steps.append((name, time.perf_counter()))     # noqa: E731
        step("search")
        self._corrected = ""
        if not rows and query.strip():
            fixed = self.index.corrected(query)
            if fixed:
                again = find(fixed)
                if again:
                    rows, self._corrected, found = again, fixed, len(again)
        lockout.look(self, self._corrected or query, asked, q, found)
        if self.group_combo.currentData() == "products" and not itempage.shown(self):
            ids = getattr(rows, "ids", None)
            rows = products_of_everything(self.index, ids) if getattr(rows, "everything", False) else \
                group_products_fast(self.index, ids) if ids is not None else group_products(rows)
        step("group")
        keep = self.current.id if self.current else None
        # another search or filter starts with nothing selected: a forgotten item must not be sent or deleted along
        showing = (query, tuple(types), subtype, f["library_id"], f["favorites"], f["collection_id"], f["dir_prefix"],
                   f["picture_fix"]) + tuple(c.currentData() for c in (
                       self.fit_combo, self.ext_combo, self.tile_combo, self.app_combo, self.adult_combo, self.missing_combo, self.length_combo))
        picked = self._picked_ids() if showing == getattr(self, "_showing", None) else []
        self._showing = showing
        self.model.blur_ids = self.index.adult_ids() if self.adult_combo.currentData() == "blur" else set()
        self.model.missing_ids = missing.missing_ids(self.index)
        self.model.memory = gpumem.sizes(self.index) if asked["sort"] == "memory" else {}
        self.model.lighter = with_copies(self.index) if asked["sort"] == "memory" else {}
        step("marks")
        if self.outfit.ids:
            self.outfit.say()               # files can have come in, or been measured, since
        self.model.set_rows(rows)
        self._win_timer.start()
        if keep and keep in self.model.pos:
            self._keep_details = True        # the same item stays open: see show_details
            try:
                self.view.setCurrentIndex(self.model.index(self.model.pos[keep]))
            finally:
                self._keep_details = False
        self._pick_again(picked)
        step("details")
        self._update_crumbs(bool(text_all))
        itempage.update_bar(self)
        self._update_status()
        self._update_empty(bool(text_all or text_folder))
        step("rest")

    def _picked_ids(self) -> list[str]:
        """The items selected in the list, when there is more than one."""
        sel = self.view.selectionModel()
        n = sum(x.bottom() - x.top() + 1 for x in sel.selection()) if sel is not None else 0
        ids = getattr(self.model.rows, "ids", None)
        if not 1 < n <= 5000:                    # "select all" on a big list is not worth the time
            return []
        return [ids[i.row()] if ids is not None else self.model.rows[i.row()].id for i in sel.selectedIndexes()]

    def _pick_again(self, picked):
        """Several items stay selected when the list is filled again (tags, an install, a scan)."""
        rows = sorted(self.model.pos[i] for i in picked if i in self.model.pos)
        if len(rows) < 2:
            return
        sel, start = QItemSelection(), rows[0]
        for a, b in zip(rows, rows[1:] + [-1]):
            if b != a + 1:
                sel.append(QItemSelectionRange(self.model.index(start), self.model.index(a)))
                start = b
        self.view.selectionModel().select(sel, QItemSelectionModel.Select)

    def _update_crumbs(self, global_search=False):
        link = '<a style="color:#ccc;text-decoration:none" href="%s">%s</a>'
        parts = [link % ("all", "All")]
        if global_search:
            parts.append("Search results")
        elif viewstate.showing_added(self):
            import html as _h
            picked = self.filter["extra"] == viewstate.PICKED
            link = link.replace("#ccc", "#d9822b")
            parts.append("<b>%s</b> &nbsp; " % (
                _h.escape(self._picked_title) if picked else
                "Removed from my view" if self.filter["extra"] == viewstate.HIDDEN else "Just added")
                + (link % ("wanted", "Back to the products to get") + " &nbsp; "
                   if picked and self._picked_title.startswith("Items that need") else "")
                + ("" if itempage.shown(self) else link % ("back", "Back to your view")))
        else:
            sel = self.tree.selectedItems()
            data = sel[0].data(0, Qt.UserRole) if sel else None
            if data and data[0] == "dir":
                lib = self.index.library_for_path(data[1])
                if lib:
                    parts.append(link % ("lib:%d" % lib["id"], lib["name"]))
                    rel = os.path.relpath(data[1], lib["path"])
                    cur = lib["path"]
                    segs = [x for x in rel.replace("\\", "/").split("/") if x and x != "."]
                    for i, seg in enumerate(segs):
                        cur = os.path.join(cur, seg)
                        parts.append(("<b>%s</b>" % seg) if i == len(segs) - 1 else
                                     link % ("dir:" + cur, seg))
            elif sel and data and data[0] != "all":
                parts.append("<b>%s</b>" % sel[0].text(0).split("  ")[0])
        if getattr(self, "_corrected", ""):
            import html as _h
            parts.append("<span style='color:#e0b050'>Nothing is spelled that way. Showing "
                         "<b>%s</b></span>" % _h.escape(self._corrected))
        self.crumbs.setText(" &nbsp;/&nbsp; ".join(parts) +
                            ' &nbsp; <span style="color:#777">%s item%s</span>' % (_n(self.model.rowCount()), "" if self.model.rowCount() == 1 else "s"))
        notes = [x for x in (lockout.note(self), itempage.note(self)) if x]
        self.left_out.setText(" &nbsp; ".join(notes))
        self.left_out.setVisible(bool(notes))

    def _crumb_clicked(self, href: str):
        if lockout.clicked(self, href):
            return
        if href == "everything":
            self.group_combo.setCurrentIndex(self.group_combo.findData("all"))
            return
        if href == "back":
            viewstate.leave_added(self)
            return
        if href == "wanted":
            viewstate.leave_added(self)
            self.show_wanted_products()
            return
        self.search.clear()
        if href == "all":
            self._select_sidebar(("all", None))
        elif href.startswith("lib:"):
            self._select_sidebar(("lib", int(href[4:])))
        elif href.startswith("dir:"):
            self._select_sidebar(("dir", href[4:]))

    def selected_rows(self) -> list[Row]:
        """Selected assets; a product card stands for all of its items."""
        rows = [ix.data(Qt.UserRole) for ix in self.view.selectionModel().selectedIndexes()]
        rows = rows or ([self.current] if self.current else [])
        out = []
        for r in rows:
            if r is not None and r.type == "product":
                out += self.index.rows_of(r.meta["item_ids"])
            elif r is not None:
                out.append(r)
        return out

    MANY = 2000            # a right-click does not load more items than this; what is chosen then loads them all

    def _chosen(self, cards: bool = False):
        """selected_rows(), or picture_rows() with ``cards``, but a list that loads its items when they are asked for
        when many are selected: with the whole library that takes half a minute."""
        selection, rows = self.view.selectionModel().selection(), self.model.rows
        if not isinstance(rows, LazyRows) or sum(span.height() for span in selection) <= self.MANY:
            return self.picture_rows() if cards else self.selected_rows()
        places = [i for span in sorted(selection, key=lambda span: span.top())
                  for i in range(span.top(), span.bottom() + 1)]
        some = rows.part(places)
        return some if cards or not some.cards else LazyRows(self.index, self._ids_of(some))

    @staticmethod
    def _loaded(rows) -> list[Row]:
        """The items of a list from _chosen(), without those that are gone."""
        return rows if isinstance(rows, list) else [r for r in rows if r.library_id or r.type == "product"]

    @staticmethod
    def _ids_of(rows) -> list[str]:
        """The ids of items, with those of all items that a card stands for."""
        if isinstance(rows, LazyRows):
            cards = rows.cards
            pairs = ((i, cards.get(i)) for i in rows.ids)
        else:
            pairs = ((r.id, r if r.type == "product" else None) for r in rows)
        return list(dict.fromkeys(i for aid, card in pairs for i in (card.meta["item_ids"] if card else (aid,))))

    def _grid_menu(self, pos):
        with applog.timed("build asset context menu", slow=0.1):
            menu = self._grid_menu_at(pos)
        if menu is not None:
            menu.exec(self.view.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def _grid_menu_at(self, pos):
        ix = self.view.indexAt(pos)
        pr = ix.data(Qt.UserRole) if ix.isValid() else None
        if pr is not None and pr.type == "product":
            menu = QMenu(self)
            menu.addAction("Open %s (%d items)" % ("pack" if pr.meta.get("pack") else "product", pr.meta["count"]), lambda: self.open_product(pr))
            menu.addAction("Show in Explorer", lambda: bridge.reveal(pr.dir))
            rm = menu.addMenu("Rate all items")
            for n in range(6):
                rm.addAction(("\u2605" * n + "\u2606" * (5 - n)) if n else "No rating",
                             lambda n=n: self.rate_rows(self._chosen(), n))
            menu.addAction("Tag all items...", self.bulk_tag)
            menu.addAction("Add all items to favorites", lambda: self._set_fav_rows(self._chosen(), True))
            cards = self._chosen(cards=True)
            self._add_fix_menu(menu, cards)
            menu.addSeparator()
            self._marks_menu(menu, cards)
            return menu
        rows = self._chosen()
        return self._items_menu(rows) if rows else None

    def _items_menu(self, rows) -> QMenu:
        """The right-click menu of one or more items: what is done most is on top, Delete is last."""
        r, ids = rows[0], self._ids_of(rows)
        few = rows if len(rows) <= self.MANY else []            # what each single item is asked for
        some = rows if few else rows[:self.MANY]
        every = lambda: self._loaded(rows)       # noqa: E731
        clip = QApplication.clipboard
        menu = QMenu(self)
        menu.addAction("Send to Blender (Diffeomorphic)" if r.type == "daz" else "Send to Blender",
                       lambda: self.send_selected("blender"))
        menu.addAction("Send to DAZ Studio", lambda: self.send_selected("daz"))
        if few and any(outfit.possible(x) for x in few):
            menu.addAction("Add to the outfit  (O)", self.add_to_outfit)
        if len(rows) == 1 and lighter.possible(r):
            for i, size, n in copies_of(self.index, r.primary_path):
                menu.addAction("Send its lighter copy to DAZ Studio (%s)" % ", ".join([size] + [texmem.size_text(n)] * bool(n)),
                               lambda i=i: self._lighter_link("send:" + i))
        menu.addAction("Show in Explorer", lambda: bridge.reveal(r.primary_path))
        change = []
        if len(rows) == 1 and can_design(r):
            change.append(("Remove text or add a design...", lambda: self.open_designer(r)))
        if len(rows) == 1 and can_tailor(r):
            change.append(("Change shape and fit...", lambda: self.open_tailor(r)))
        ups = [x for x in few if self.upgrade.openable(x)]
        if ups:
            change.append(("Upgrade for another Genesis model..." if len(ups) == 1 else
                           "Upgrade %s items for another Genesis model..." % _n(len(ups)), lambda: self.open_upgrade(ups)))
        if len(rows) == 1 and lighter.possible(r):
            change.append(("Make a lighter copy...", lambda: self.make_lighter(r.primary_path)))
        heavy = [x.primary_path for x in few if lighter.possible(x) and x.subtype in gpumem.KINDS] if len(rows) > 1 else []
        if len(heavy) > 1:
            change.append(("Make lighter copies (%s)..." % _n(len(heavy)), lambda: self.make_lighter(paths=heavy)))
        into = menu.addMenu("Change this item") if len(change) > 1 else menu
        for text, do in change:
            into.addAction(text, do)
        menu.addSeparator()
        menu.addAction("Remove favorite" if r.favorite else "Add to favorites",
                       lambda: self._set_fav_rows(rows, not r.favorite))
        rm = menu.addMenu("Rating")
        for n in range(6):
            rm.addAction(("\u2605" * n + "\u2606" * (5 - n)) if n else "No rating  (0)",
                         lambda n=n: self.rate_rows(rows, n))
        tm = menu.addMenu("Tags")
        tm.addAction("Tag / rate... (Ctrl+Shift+T)", self.bulk_tag)
        tm.addAction("Auto-tag...", self.auto_tag)
        cm = menu.addMenu("Add to collection")
        for c in self.index.collections():
            cm.addAction(c["name"], lambda cid=c["id"]: self.add_to_collection(cid, ids))
        cm.addSeparator()
        cm.addAction("New collection...", lambda: self.new_collection(every()))
        fits = [x for x in few if addable(x)]
        if fits:                                # what the Design and Tailor tabs offer
            cm.addSeparator()
            for page in (self.studio, self.tailor):
                on = not page.holds(*fits)
                cm.addAction("%s the %s tab's list" % ("Add to" if on else "Remove from", page.NAME),
                             lambda page=page, on=on: page.put_in(fits, on))
        if self.filter["collection_id"]:
            cid = self.filter["collection_id"]
            menu.addAction("Remove from this collection", lambda: (
                self._remember("remove from a collection", ids),
                self.index.remove_from_collection(cid, ids), self.reload_sidebar(), self.refresh()))
        menu.addSeparator()
        fm = menu.addMenu("Find")
        if len(rows) == 1 and bases.style_hint(r) is not False:
            fm.addAction("Its item and all styles" if r.subtype in bases.STYLES else "All styles for this item", lambda: self.show_styles(r))
        if len(rows) == 1:
            fm.addAction("Items that look like this", lambda: self.find_look_alikes(r))
        if r.type == "daz" and r.primary_path.lower().endswith((".duf", ".dsf")):
            fm.addAction("Compatible morphs and modifications...", lambda: self.open_compat(r))
            fm.addAction("What does it use?...", lambda: self.show_scene_use(
                [x.primary_path for x in every() if x.type == "daz" and x.primary_path.lower().endswith(".duf")]))
        if any(x.type in ("daz", "material", "model") for x in some):
            fm.addAction("Missing textures...", lambda: self.missing_textures(every()))
        fm.menuAction().setVisible(bool(fm.actions()))
        pm = self._add_fix_menu(menu, rows)
        pm.addSeparator()
        pm.addAction("Render thumbnail (Blender)", self.render_selected)
        ym = menu.addMenu("Copy")
        ym.addAction("Name", lambda: clip().setText("\n".join(x.name for x in every())))
        ym.addAction("Path", lambda: clip().setText("\n".join(x.primary_path for x in every())))
        ym.addAction("The files (Ctrl+C)", lambda: self.clip_rows(False))
        em = menu.addMenu("File")
        em.addAction("Open with default app", lambda: bridge.open_with_system(r.primary_path))
        if len(rows) == 1 and r.primary_path.casefold().endswith(".blend"):
            em.addAction("Open in Animation", lambda: self.open_animation(r.primary_path))
        elif len(rows) == 1 and r.type == "daz" and (r.subtype == "Animation" or motion.of_item(self.index, r.id)):
            em.addAction("Open in Animation", lambda: self.play_animation(r))
        em.addAction("Rename... (F2)", self.rename_selected)
        em.addAction("Cut (Ctrl+X)", lambda: self.clip_rows(True))
        em.addAction("Move to folder...", lambda: self.move_rows(every(), None))
        sm = menu.addMenu("Share")
        if any(x.type in ("material", "model", "hdri") for x in some):
            sm.addAction("Add to Blender's Asset Browser...", lambda: self.to_asset_browser(every()))
        sm.addAction("Export as asset pack...", lambda: self.export_pack(every()))
        if self.settings.get("team_dir"):
            sm.addAction("Publish to team folder", lambda: self.publish_team(every()))
        if self.settings.get("sync_dir"):
            sm.addAction("Copy files to cloud folder", lambda: self.upload_cloud(every()))
        menu.addSeparator()
        am = menu.addMenu("Adult content")
        am.addAction("Mark as adult", lambda: self.mark_adult_rows(rows, True))
        am.addAction("Mark as not adult", lambda: self.mark_adult_rows(rows, False))
        am.addAction("Let the app decide", lambda: self.mark_adult_rows(rows, None))
        self._marks_menu(menu, rows, ids)
        menu.addSeparator()
        menu.addAction("Delete (to Recycle Bin)", self.delete_selected)
        return menu

    def open_animation(self, path):
        if self.animation.may_leave():
            self.show_page(self.stack.indexOf(self.animation))
            self.animation.open_source(path)

    def play_animation(self, row):
        self.show_page(self.stack.indexOf(self.animation))
        self.animation.open_card(row)

    # ------------------------------------------------------------ look-alikes
    def find_look_alikes(self, row):
        old = self.looks_worker
        if old and old.isRunning():
            old.stop()
            old.wait(2000)
        w = self.looks_worker = LooksWorker(row)
        w.progress.connect(lambda i, n: self.statusBar().showMessage(
            "Comparing pictures: %s of %s" % (_n(i), _n(n))))
        w.found.connect(self._look_alikes_found)
        self.statusBar().showMessage("Looking for items like \"%s\"..." % row.name)
        w.start()

    def _look_alikes_found(self, row, res):
        if isinstance(res, str):
            self.statusBar().showMessage("Could not compare the pictures: " + res, 8000)
        elif res is None:
            self.statusBar().showMessage("\"%s\" has no picture to compare." % row.name, 8000)
        elif len(res) < 2:
            self.statusBar().showMessage("Nothing else of this kind to compare \"%s\" with." % row.name, 8000)
        else:
            text = 'like:"%s"' % looks.list_name(row.name)
            self.search.setText(text)
            self.search_timer.stop()
            self.refresh()                   # now, also when the same name was asked again
            said = "%s items that look like \"%s\", best first. Its own product is left out." % (
                _n(len(res) - 1), row.name)
            if self.group_combo.currentData() != "products" and self.model.rowCount() < len(res):
                said = "%s items look like \"%s\", but your filters show %s of them. \"Reset filters\" shows all." % (
                    _n(len(res) - 1), row.name, _n(self.model.rowCount()))
            self.statusBar().showMessage(said, 8000)

    # ------------------------------------------------------------ clipboard
    def clip_rows(self, cut: bool):
        rows = [r for r in self.selected_rows() if r]
        if not rows:
            return
        self.clipboard = {"kind": "assets", "ids": [r.id for r in rows], "cut": cut}
        QApplication.clipboard().setText("\n".join(r.primary_path for r in rows))
        self.statusBar().showMessage("%s %d asset(s). Right-click a folder and Paste." % (
            "Cut" if cut else "Copied", len(rows)), 5000)

    def clip_folder(self, path: str, cut: bool):
        self.clipboard = {"kind": "folder", "path": path, "cut": cut}
        QApplication.clipboard().setText(path)
        self.statusBar().showMessage("%s folder %s. Right-click a folder and Paste." % (
            "Cut" if cut else "Copied", os.path.basename(path)), 5000)

    def paste_here(self, dest: str | None = None):
        clip = getattr(self, "clipboard", None)
        if not clip:
            return
        if dest is None:
            sel = self.tree.selectedItems()
            data = sel[0].data(0, Qt.UserRole) if sel else None
            if not data or data[0] not in ("dir", "lib"):
                self.statusBar().showMessage("Pick a folder in the sidebar to paste into.", 4000)
                return
            dest = data[1] if data[0] == "dir" else self._lib_path(data[1])
        said = "Pasted into " + dest
        if clip["kind"] == "folder":
            path, cut = clip["path"], clip["cut"]
            if cut and not self._daz_folder_ok(path, "move"):
                return

            def pasted(out):
                if cut:
                    self.clipboard = None
                items = self._files_moved_along(path, out) if cut else ()
                if cut:
                    self._remember_files("move of the folder " + os.path.basename(path), [(path, out)], items)
                self._after_fileop([path, out], moved=items)
                self.statusBar().showMessage(said, 5000)
            self._file_job("%s the folder %s" % ("Moving" if cut else "Copying", os.path.basename(path)),
                           lambda tell: fileops.paste_folder(path, dest, cut=cut), pasted)
            return
        rows = self.index.rows_of(clip["ids"])
        if clip["cut"]:
            if self.move_rows(rows, dest):
                self.clipboard = None
            return
        self._each_file_job("Copying", rows, lambda r: fileops.move_asset(r, dest, copy=True), lambda got: (
            self._after_fileop([dest] + [new for plan in got for _old, new in plan]),
            self.statusBar().showMessage(said, 5000)))

    def open_product(self, r):
        """Products view: show the items of one product."""
        if r.meta.get("pack"):
            itempage.open_pack(self, r)
            return
        self.group_combo.setCurrentIndex(0)
        if r.meta.get("product") and not r.meta.get("folder"):
            self.search.setText('product:"%s"' % r.meta["product"].replace('"', ""))
        else:       # a folder, or a product worked out from its folder
            self.search.clear()
            self.filter = self._blank_filter()
            self.filter.update(dir_prefix=r.meta.get("folder") or r.dir, whole=True)
            self.refresh()

    def _default_action(self, ix):
        r = ix.data(Qt.UserRole)
        if r.type == "product":
            self.open_product(r)
            return
        if r.type == "video":             # clips open big; Open plays them in your player
            self.quick_look()
            return
        if itempage.opens(self, r):
            itempage.open_item(self, r)
            return
        # follow the 'Drag to' choice, so DAZ users get materials/HDRIs in DAZ too
        want_daz = r.type in ("daz", "poser") or (self.model.drag_target == "daz" and r.type in DAZ_TYPES)
        self.send_rows([r], "daz" if want_daz else "blender")

    # ------------------------------------------------------------ details
    def _open_details(self, ix):
        """show_details, with a line in the log that tells which part was slow."""
        self._laps = laps = [("", time.perf_counter())]
        try:
            self.show_details(ix)
        finally:
            self._laps = None
        laps.append(("rest", time.perf_counter()))
        whole = laps[-1][1] - laps[0][1]
        if whole > 0.5:
            applog.log("slow %.1fs  details  (%s)" % (whole, ", ".join(
                "%s %.1fs" % (b[0], b[1] - a[1]) for a, b in zip(laps, laps[1:]) if b[1] - a[1] >= 0.05)))

    def _lap(self, name: str):
        if getattr(self, "_laps", None):
            self._laps.append((name, time.perf_counter()))

    def show_details(self, ix):
        r = ix.data(Qt.UserRole) if ix and ix.isValid() else None
        prev = getattr(self, "current", None)
        if getattr(self, "_keep_details", False) and r is not None and r.type != "product" and prev == r \
                and getattr(self, "_details_of", None) == r.id:
            # the list was filled again around the open item: its pictures and files are not read again
            self.current = r
            self._show_missing(r)
            return
        self._details_of = r.id if r is not None else None
        if (prev is not None and r is not None and prev.id != r.id and prev.type != "product"
                and not getattr(self, "_trail_skip", False) and hasattr(self, "_trail")):
            if not self._trail or self._trail[-1] != prev.id:
                self._trail.append(prev.id)
                del self._trail[:-50]
            self.b_back.setEnabled(True)
        self.current = r
        self._cancel_detail_reads()
        self._style_available = bases.style_hint(r, self.index)
        if r is not None and getattr(self, "compat_panel", None) is not None and self.compat_panel.isVisible():
            self.compat_panel.set_row(r)
        has = r is not None
        self._show_note_and_scenes(r if has and r.type != "product" else None)
        self._lap("scenes")
        self._show_missing(r if has and r.type != "product" else None)
        self._lap("missing files")
        for wdg in (self.b_blender, self.b_daz, self.b_outfit, self.b_open, self.b_reveal, self.b_locate, self.d_fav, self.d_tags,
                    self.d_rating):
            wdg.setEnabled(has)
        self.b_light.setVisible(bool(has and r.type == "hdri"))
        self.d_files.clear()
        self.d_related.clear()
        self.d_styles.hide()
        self.d_design.hide()
        self.d_res_row.setVisible(False)
        if not has:
            self.d_preview.setText("Select an item in the grid\nto see more detailed information")
            self.d_name.setText("")
            self.d_sub.setText("")
            self._show_memory("")
            for l in (self.d_loc, self.d_maps, self.d_size, self.d_formats, self.d_tile, self.d_src,
                      self.d_product, self.d_figure):
                l.setText("")
            self.d_prev_btn.hide()
            self.d_next_btn.hide()
            self.d_prev_label.setText("")
            self.d_files_head.setText("Files")
            self.d_rel_head.setText("Related assets")
            for wdg in (self.d_product, self.d_figure):
                wdg.setVisible(False)
                lab = self.d_form.labelForField(wdg)
                if lab:
                    lab.setVisible(False)
            self.viewer.clear()
            return
        if r.type == "product":
            self._show_product_details(r)
            return
        self.b_blender.setEnabled(r.type in BLENDER_TYPES)
        self.b_daz.setEnabled(r.type in DAZ_TYPES)
        self.b_outfit.setVisible(outfit.possible(r))
        self.d_name.setText(r.name)
        noun = {"material": "Texture"}.get(r.type, TYPE_NOUN.get(r.type, r.type))
        cat = (r.meta or {}).get("category") or r.subtype
        bits = [noun + ((" / " + cat.replace("/", " / ")) if cat and r.type != "image" else "")]
        too = kinds.of_row(self.index, r)
        if too:
            bits.append("also " + ", ".join(too))
        long = motion.of_item(self.index, r.id) if r.type == "daz" else 0
        if long:
            bits.append("moves for " + motion.words(long))
        self.d_sub.setToolTip("%s: %s" % (r.subtype, kinds.HINTS[r.subtype]) if r.type == "daz" and r.subtype in kinds.HINTS else "")
        if r.resolution:
            bits.append(r.resolution)
        bits.append("%d File%s" % (len(r.files), "" if len(r.files) == 1 else "s"))
        author = r.meta.get("author")
        self.d_sub.setText(" \u00b7 ".join(bits) + (("  by " + author) if author else ""))
        res_maps = r.meta.get("res_maps") or {}
        self.d_res_combo.blockSignals(True)
        self.d_res_combo.clear()
        for k in res_maps:
            if k != "default":
                self.d_res_combo.addItem(k, k)
        default_res = next((k for k, mm in res_maps.items() if mm == r.maps), "")
        self.d_res_combo.setCurrentIndex(max(0, self.d_res_combo.findData(default_res)))
        self.d_res_combo.blockSignals(False)
        self.model.drag_resolution = self.d_res_combo.currentData() or ""
        self.d_res_row.setVisible(self.d_res_combo.count() > 1)
        self.d_loc.setText('<a style="color:#d9822b" href="%s">%s</a>' % (
            r.primary_path, _breakable(r.dir)))
        self.d_maps.setText(", ".join(MAP_LABELS.get(m, m) for m in sorted(r.maps)) or "-")
        self.d_size.setText(human_size(r.size))
        self._show_memory("")
        if r.type == "daz":
            QTimer.singleShot(200, lambda: self._count_faces(r))
        self.d_formats.setText(", ".join(f[1:].upper() for f in r.formats) or "-")
        tile = self.index.tileable(r.id) if r.type in ("material", "image") else None
        self.d_tile.setText({True: "Seamless", False: "Not seamless", None: "-"}[tile])
        self.d_src.setText(self._source_text(r))
        self.d_tags.blockSignals(True)
        self.d_tags.setText(r.tags)
        self.d_tags.blockSignals(False)
        self._show_marks(r)
        m = r.meta or {}
        prod = m.get("product", "")
        if prod:
            bits = [prod] + ([m["store"]] if m.get("store") else []) + (["SKU " + m["sku"]] if m.get("sku") else []) \
                + (["from its folder"] if m.get("product_guess") else [])
            prod = " \u00b7 ".join(bits)
            if m.get("artists"):
                prod += "<br>by " + ", ".join(m["artists"])
        if m.get("product"):
            img = m.get("product_image")
            pic = ('<img src="%s" width="160"><br>' % QUrl.fromLocalFile(img).toString()) \
                if img and os.path.isfile(img) else ""
            prod = pic + prod + '<br><a style="color:#d9822b" href="product">Show every item in this product</a>'
        self.d_product.setText(prod or ("-" if r.type == "daz" else ""))
        fits = m.get("figure") or ("unknown" if r.type == "daz" else "")
        if m.get("fits_item"):       # a preset made for one item, e.g. a shirt's colours
            fits += "\nMade for: " + (m.get("fits_name") or m["fits_item"].strip("/").split("/")[-1]) \
                + "  (Send to DAZ puts it on that item)"
        if m.get("smart"):
            fits += "\nSmart Content: " + m["smart"].replace("/", " > ")
        if m.get("dsx_tags"):
            fits += "\nDAZ tags: " + ", ".join(m["dsx_tags"][:8])
        self.d_figure.setText(fits)
        for w in (self.d_product, self.d_figure):
            w.setVisible(r.type == "daz")
            lab = self.d_form.labelForField(w)
            if lab:
                lab.setVisible(r.type == "daz")
        self._lap("facts")
        self._fill_files(r)
        self._lap("files")
        rel = self.index.related(r)
        made = {x.id for x in self.index.made_for(r, 12)} if r.type == "daz" else set()
        self._lap("related")
        self.d_rel_head.setText(("Made for this item and related (%d)" if made else
                                 "Related assets (%d)") % len(rel))
        self.d_rel_head.setVisible(bool(rel))
        self._styles_link(r)
        self.d_related.setVisible(bool(rel))
        for rr in rel:
            it = QListWidgetItem("%s\n%s%s" % (rr.name, card_subtitle(rr),
                                               "  \u2022 made for this" if rr.id in made else ""))
            it.setIcon(self.model.picture(rr))
            it.setData(Qt.UserRole, rr.id)
            it.setData(Qt.UserRole + 1, rr)
            self.d_related.addItem(it)
        self._lap("their pictures")
        self.previews = [r.preview] if r.preview else []
        img_ext = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp")
        for f in r.files:
            if f != r.preview and f.lower().endswith(img_ext) and \
                    any(w in os.path.basename(f).lower() for w in ("preview", "sphere", "cube",
                                                                    "flat", "thumb", "render")):
                self.previews.append(f)
        clip = picfix.clip_for(r)
        self.previews.insert(0, "")      # 0 = the generated / rendered thumbnail
        if not r.preview and len(self.previews) == 1:
            self.previews = []
        self.preview_i = 0
        if clip:
            if not self.previews:
                self.previews = [""]
            self.previews.append(clip)
            if r.type == "video":         # a clip plays straight away
                self.preview_i = len(self.previews) - 1
        self._show_preview_image()
        if self.d_tabs.currentIndex() == 1:
            self.viewer.show_row(r)

    def make_lighter(self, path: str = "", paths=()):
        """A copy of an item or scene with smaller pictures, or of each of several."""
        path = path or (self.current.primary_path if lighter.possible(self.current) else "")
        if len(paths) > lighter.MOST:
            self.statusBar().showMessage("The first %d of the %s items are taken." % (lighter.MOST, _n(len(paths))), 10000)
        paths = list(paths)[:lighter.MOST] or ([path] if path else [])
        if paths:
            dlg = lighter.LighterDialog(self, paths)
            dlg.setAttribute(Qt.WA_DeleteOnClose)
            dlg.open()

    def _lighter_link(self, href: str):
        """Makes a lighter copy, sends one that is there, or shows what one was made from."""
        what, _, asset_id = href.partition(":")
        if what == "show":
            self.reveal_asset(asset_id)
        elif what == "send":
            r = self.index.get(asset_id)
            if r is None or not os.path.isfile(r.primary_path):
                self.statusBar().showMessage("The lighter copy is not there any more.", 8000)
            else:
                self.send_rows([r], "daz")
        else:
            self.make_lighter()

    def _show_lighter(self, r, large: bool):
        link = "<a style='color:#d9822b' href='%s'>%s</a>"
        lines = []
        if lighter.possible(r):
            first = original_of(self.index, r.primary_path)
            if first:
                lines.append("This is a lighter copy. " + link % ("show:" + first, "Show the original"))
            for i, size, n in copies_of(self.index, r.primary_path):
                lines.append(link % ("send:" + i, "Send its %s copy to DAZ Studio" % size) + (" (%s)" % texmem.size_text(n) if n else ""))
            if large and not first:
                lines.append(link % ("make", "Make another lighter copy" if lines else "Make a lighter copy"))
        self.d_lighter.setText("<br>".join(lines))
        self.d_lighter.setVisible(bool(lines))

    def _show_memory(self, text: str):
        self.d_lighter.hide()
        self.d_memory.setText(text)
        for w in (self.d_memory, self.d_form.labelForField(self.d_memory)):
            w.setVisible(bool(text))

    def _count_faces(self, r):
        """Add how many faces the item has, and what its pictures take in a render. That is read in the background."""
        from .tools import _Task
        still = lambda: self.current is not None and self.current.id == r.id        # noqa: E731
        if not still():                      # only passed by on the way to another item
            return
        roots = self.daz_library_roots()

        def work(_t):
            try:
                count = faces.of_item(r.primary_path, roots)
            except Exception:                # its pictures can still be read
                count = 0
            return count, texmem.of_item(r.primary_path, missing.Resolver(roots))

        def done(res):
            self._face_tasks.pop(r.id, None)
            if not isinstance(res, tuple) or not still():
                return
            if res[0]:
                self.d_size.setText("%s \u00b7 %s" % (human_size(r.size), faces.text(res[0])))
            self._show_memory(texmem.text(res[1]))
            gpumem.keep(self.index, r, res[1]["bytes"])
            self._show_lighter(r, max(res[1]["largest"][:2]) > 1024)
        if r.id not in self._face_tasks:
            self._face_tasks[r.id] = task = _Task(work)
            task.sig.done.connect(done)
            QThreadPool.globalInstance().start(task)

    def _styles_link(self, r, busy=False):
        self.d_design.setVisible(can_design(r))
        self.d_tailor.setVisible(can_tailor(r))
        self.d_upgrade.setVisible(can_upgrade(r) and self.upgrade.openable(r))
        busy = busy or (r is not None and r.id == getattr(self, "_styles_for", None))
        ok = r is not None and (busy or self._style_available is True)
        self.d_styles.setVisible(ok)
        if ok:
            self.d_styles.setText("Looking for its styles\u2026" if busy else
                                  "<a style='color:#d9822b' href='styles'>%s</a>" % (
                                      "Show its item and all styles" if r.subtype in bases.STYLES else
                                      "Show all styles for this item"))

    def show_styles(self, r=None):
        """All materials and other presets for an item, in the big list. Other items can share its folder, so
        presets may have to be read: that is done in the background."""
        from .tools import _Task
        r = r or self.current
        if r is not None and parts.is_main(r, self.index):
            itempage.open_item(self, r)
            return
        if r is None or getattr(getattr(self, "_styles_task", None), "running", False):
            return

        def work(task):
            index = Index(config.DB_PATH)
            try:
                return bases.family_of(index, r, stop=lambda: task.stop)
            finally:
                index.conn.close()

        def done(res):
            self._styles_for = None
            item, ids = res if isinstance(res, tuple) else (None, res)
            if self.current is not None:
                self._styles_link(self.current)
            if isinstance(ids, Exception):
                applog.log("styles: %r" % ids)
                self.statusBar().showMessage("Could not read the styles: %s" % ids, 6000)
            elif not ids:
                self.statusBar().showMessage("No styles found for %s" % r.name, 6000)
            elif self.current is not None and self.current.id == r.id:      # else: went on to something else
                if item is not None:
                    itempage.open_item(self, item, select=r)
                else:
                    viewstate.show_picked(self, ids, "Styles in the folder of " + r.name)
        self._styles_task = _Task(work)
        self._styles_task.sig.done.connect(done)
        self._styles_for = r.id
        self._styles_link(r, busy=True)
        QThreadPool.globalInstance().start(self._styles_task)

    def _related_picture(self, asset_id: str, path: str):
        if not path or path == "-":
            return
        for i in range(self.d_related.count()):
            it = self.d_related.item(i)
            if it.data(Qt.UserRole) == asset_id and asset_id in self.model.icons:
                it.setIcon(self.model.picture(it.data(Qt.UserRole + 1)))

    def _fill_files(self, r):
        """List paths immediately. Sizes, icons and the style lookup arrive from a worker."""
        from .. import classify as C
        self.d_files_head.setText("Files (%d)" % len(r.files))
        items = []
        for f in sorted(r.files, key=lambda x: os.path.basename(x).lower()):
            base = os.path.basename(f)
            stem, ext = os.path.splitext(base)
            desc = ""
            if ext.lower() in C.IMAGE_EXTS or ext.lower() == ".hdr":
                mt, _ = C.detect_map(stem)
                res = C.size_tag(stem)
                if f == r.preview or (not mt and C.is_preview_name(stem)):
                    desc = "Preview"
                elif mt:
                    desc = "%s Map" % MAP_LABELS.get(mt, mt.title())
                elif ext.lower() in (".hdr", ".exr"):
                    desc = "HDRI"
                else:
                    desc = "Image"
                extra = []
                if mt == "normal":
                    extra.append("DirectX" if C.is_directx_normal(base) else "OpenGL")
                if res:
                    extra.append(res)
                if extra:
                    desc += " (%s)" % ", ".join(extra)
            else:
                desc = {".duf": "DAZ Studio file", ".mtl": "OBJ materials", ".bin": "glTF data"}.get(
                    ext.lower(), ext[1:].upper() + " file")
            it = QListWidgetItem("%s\n%s" % (base, desc))
            it.setData(Qt.UserRole, f)
            it.setToolTip(f)
            self.d_files.addItem(it)
            items.append((it, f))
        if items or self._style_available is None:
            self._detail_pending = (r, items, self._style_available is None)
            self._start_detail_reads()

    def _cancel_detail_reads(self):
        self._detail_pending = None
        task = getattr(self, "_detail_task", None)
        if task is not None:
            task.stop = True

    def _start_detail_reads(self):
        from .tools import _Task
        if getattr(self, "_detail_task", None) is not None or self._detail_pending is None:
            return
        row, items, check_styles = self._detail_pending
        self._detail_pending = None
        paths = [path for _item, path in items]
        db_path = self.index.path

        def work(task):
            if not task.stop and check_styles:
                index = None
                try:
                    index = Index(db_path)
                    task.sig.item.emit(bases.may_have_styles(index, row))
                except (OSError, ValueError, sqlite3.Error) as exc:
                    applog.log("could not check style availability: %r" % exc)
                finally:
                    if index is not None:
                        index.conn.close()
            results = []
            for path in paths:
                if task.stop:
                    break
                try:
                    size = human_size(os.path.getsize(path))
                except OSError:
                    results.append(("missing", None))
                    continue
                img = None
                if path.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".webp")):
                    reader = QImageReader(path)
                    reader.setAutoTransform(True)
                    dimensions = reader.size()
                    if dimensions.isValid():
                        reader.setScaledSize(dimensions.scaled(36, 36, Qt.KeepAspectRatio))
                    img = reader.read()
                results.append((size, img))
            return results

        def styles(available):
            if not task.stop:
                self._style_available = available
                self._styles_link(row)

        def done(results):
            self._detail_task = None
            if not task.stop:
                if isinstance(results, Exception):
                    applog.log("could not read file details: %r" % results)
                else:
                    for (item, _path), (size, img) in zip(items, results):
                        item.setText(item.text() + " \u00b7 " + size)
                        if img is not None and not img.isNull():
                            item.setIcon(QIcon(QPixmap.fromImage(img)))
            self._start_detail_reads()

        self._detail_task = task = _Task(work)
        task.sig.item.connect(styles)
        task.sig.done.connect(done)
        QThreadPool.globalInstance().start(task)

    @staticmethod
    def _source_text(r) -> str:
        p = os.path.join(r.dir, "assetloom-source.json")
        if not os.path.exists(p):
            return "Local"
        try:
            with open(p, encoding="utf-8") as fh:
                info = json.load(fh)
            return '<a style="color:#d9822b" href="%s">%s</a> (%s)' % (
                info.get("url", ""), {"polyhaven": "Poly Haven", "ambientcg": "ambientCG"}.get(
                    info.get("source"), info.get("source", "")), info.get("license", ""))
        except (OSError, ValueError):
            return "Local"

    def _toggle_fav(self, on: bool):
        if self.current:
            self._remember("favorite", [self.current.id])
            self.index.set_favorite(self.current.id, on)
            self.current.favorite = on
            self.view.viewport().update()        # the star on the card
            self._schedule_daz_index()

    def _schedule_daz_index(self):
        if not hasattr(self, "_daz_idx_timer"):
            self._daz_idx_timer = QTimer(self, singleShot=True, interval=3000)
            self._daz_idx_timer.timeout.connect(self.export_daz_index)
        self._daz_idx_timer.start()

    def _set_fav_rows(self, rows, on):
        ids = self._ids_of(rows)
        self._remember("favorite", ids)
        self.index.set_favorite(ids, on)
        self._marks_changed(ids, "favorite")
        self._schedule_daz_index()

    def _list_uses(self, mark: str) -> bool:
        """Does the list on screen depend on ratings or favorites (its order, its filter or its cards)?"""
        words = " ".join((self.search.text(), self.folder_search.text(), self.filter.get("extra") or "")).lower()
        return (not isinstance(self.model.rows, LazyRows) or self.sort_combo.currentData() == mark
                or bool(self.filter["favorites"]) or "fav" in words or "rating" in words or "star" in words)

    def _marks_changed(self, ids, mark: str):
        """Show a new rating or favorite star. Searching again takes up to a second and leaves only one item
        selected, so that is done only when the list depends on the mark."""
        if self._list_uses(mark):
            self.refresh()
            return
        need = self.model.rows.in_memory(ids)
        if self.current is not None and self.current.id in ids:
            need.append(self.current.id)
        fresh = {r.id: r for r in self.index.get_many(list(dict.fromkeys(need)))}
        for at in self.model.rows.renew({**fresh, **itempage.new_stars(self.model.rows, ids)}, self.model.pos):
            ix = self.model.index(at)
            self.model.dataChanged.emit(ix, ix)
        r = fresh.get(self.current.id) if self.current is not None else None
        if r is not None:
            self.current = r
            self._show_marks(r)

    def _show_marks(self, r):
        """The favorite box and the rating in the details panel."""
        for w in (self.d_fav, self.d_rating):
            w.blockSignals(True)
        self.d_fav.setChecked(r.favorite)
        self.d_rating.setCurrentIndex(max(0, self.d_rating.findData(r.rating)))
        for w in (self.d_fav, self.d_rating):
            w.blockSignals(False)

    def _save_tags(self):
        if self.current and self.d_tags.text() != (self.current.tags or ""):
            self._remember("tags", [self.current.id])
            self.index.set_tags(self.current.id, self.d_tags.text())
            self.current.tags = self.d_tags.text()
            self._schedule_daz_index()

    def _save_note(self):
        r = self.current
        if r is not None and r.type != "product" and self._note_for == r.id:
            self.index.set_note(r.id, self.d_note.text())

    def _show_note_and_scenes(self, r):
        # a note typed just before another item was clicked still belongs to the first item
        before = getattr(self, "_note_for", None)
        if before and before != (r.id if r else None) and self.d_note.isModified():
            self.index.set_note(before, self.d_note.text())
        self._note_for = r.id if r else None
        self.d_note.setText(self.index.note(r.id) if r else "")
        self.d_note.setEnabled(r is not None)
        from .. import sceneindex
        got = sceneindex.scenes_with_item(self.index, r, 50) if r is not None and r.type == "daz" else []
        text = ", ".join('<a style="color:#d9822b" href="%s">%s</a>' % (html.escape(p, True), html.escape(n))
                         for n, p in got[:6])
        if len(got) > 6:
            text += " and %s more" % ("50 or" if len(got) == 50 else len(got) - 6)
        self.d_scenes.setText(text)
        self.d_scenes.setToolTip("Your saved scenes that load this item. Click one to see everything it uses.")
        self.d_scenes.setVisible(bool(got))
        self.d_form.labelForField(self.d_scenes).setVisible(bool(got))

    def _convert_for_viewer(self, row):
        exe = render.find_blender(self.settings.get("blender_exe", ""))
        return render.convert_to_glb(row, exe, resource_dir()) if exe else None

    # ------------------------------------------------------------ send
    def send_selected(self, host: str):
        sel = [ix.data(Qt.UserRole) for ix in self.view.selectionModel().selectedIndexes()]
        if any(r is not None and r.type == "product" for r in sel):
            QMessageBox.information(self, APP_NAME, "That's a whole pack or product. Double-click it to see "
                                    "its items, then send the ones you want.")
            return
        self.send_rows(self.selected_rows(), host)

    def send_rows(self, rows, host: str, wearer: str = "") -> bool | None:
        """True when they are on their way. ``wearer``: the file of the character that puts them on in Blender when there
        is none in the scene."""
        allowed = BLENDER_TYPES if host == "blender" else DAZ_TYPES
        ok = [r for r in rows if r and r.type in allowed]
        if not ok:
            QMessageBox.information(self, APP_NAME, {
                "blender": "Blender can't open this asset type.",
                "daz": "This asset type can't be sent to DAZ Studio."}[host])
            return
        notes = {r.id: t for r in ok if (t := dazfile.note_text(r.primary_path)) is not None}
        if notes:                       # a maker's tip card: there is nothing in it to load
            cards, ok = [r for r in ok if r.id in notes], [r for r in ok if r.id not in notes]
            if not ok:
                said = next((t for t in notes.values() if t), "")
                QMessageBox.information(self, APP_NAME, (
                    '"%s" is a note from the maker, not an item. There is nothing in it to send: its picture is all '
                    "there is to it." % cards[0].name if len(cards) == 1 else
                    "These %d files are notes from the maker, not items. There is nothing in them to send." % len(cards))
                    + ("\n\nIt says:\n" + said if said and len(cards) == 1 else ""))
                return
        ok = with_companions(self.index, ok, lambda: itempage.base(self))
        groups, copies = [], False
        if host == "daz" and not self._daz_listener_ok():
            return
        if host == "daz":
            ok = lighter.before_send(self, ok)
            if ok is None:
                return
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                need_base = any(bases.is_variation(r) or bases.pose_of_a_thing(r) for r in ok)
                resolver = missing.Resolver(self.missing_roots()) if need_base else None
            finally:
                QApplication.restoreOverrideCursor()
            if need_base:
                got = transfer.confirm(self, ok, resolver)
                if got is None:
                    return
                groups, ok, copies = got
                if not lighter.colors_to_fit(self, groups, resolver):
                    return
            if not self.restore_parked_for(ok + [r for g, vs in groups for r in g.bases + [v.row for v in vs]]):
                return
        opts = {"assign": self.settings.get("blender_material_assign", "selected"),
                "diffeo_mode": self.settings.get("diffeomorphic_mode", "easy")} \
            if host == "blender" else self.daz_options()
        if host == "blender" and wearer:
            opts["wearer"] = wearer
        made_for = {}
        if host == "blender" and any(bases.is_variation(r) for r in ok):
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                made_for = bases.for_blender(self.index, ok, itempage.base(self))
            finally:
                QApplication.restoreOverrideCursor()
        first, rest = bridge.send_order(ok, host)
        sent = len(ok) + sum(len(g.bases) + len(vs) for g, vs in groups)

        # only now: what the program did before belongs to something else
        if host not in self._sent or not self._sent[host].look():
            self._sent[host] = arrivals.Watch(host)

        def send_row(r):
            o = {**opts, **made_for.get(r.id, {})}
            res = self.model.drag_resolution
            if res and res in (r.meta.get("res_maps") or {}):
                o["resolution"] = res
            bridge.send(r, host, o)
            self.index.touch(r.id)
        for r in first:
            send_row(r)
        for g, vs in groups:
            bases.send(g, vs, copies, opts)
            for r in g.bases + [v.row for v in vs]:
                self.index.touch(r.id)
        for r in rest:
            send_row(r)
        self.statusBar().showMessage(
            "Sent %d asset(s) to %s. Waiting for the %s to pick them up..." % (
                sent, "Blender" if host == "blender" else "DAZ Studio",
                "Blender add-on" if host == "blender" else "DAZ listener script"), 6000)
        return True

    def _answer_blender(self):
        """Materials picked in the add-on's panel: sent from here, with the item they are made for."""
        rows = [r for r in map(self.index.get, bridge.asked()) if r is not None and r.type in BLENDER_TYPES]
        if rows:
            self.send_rows(rows, "blender")

    def _look_for_arrivals(self):
        """Every two seconds: is something on its way to DAZ Studio or Blender, also from before this start?"""
        for host in arrivals.HOSTS:
            if host not in self._sent and bridge.pending(host):
                self._sent[host] = arrivals.Watch(host)
        for host, watch in list(self._sent.items()):
            waiting = watch.look()
            kind, text = arrivals.summary(watch, waiting)
            shown = (host, kind, text)
            if shown != self._sent_shown:
                self._sent_shown = shown
                self.sent_label.setText('<a href="%s" style="color:%s; text-decoration:none">%s</a>' % (
                    host, {"good": "#7fc98b", "bad": "#e57373", "wait": "#e0a84e"}[kind],
                    html.escape(text if len(text) < 110 else text[:107] + "...")))
                self.sent_label.setToolTip("Click for details")
                self.sent_label.show()
                self._sent_last = watch
            if not waiting:
                del self._sent[host]
                if watch.results:
                    applog.log("sent to %s: %d arrived, %d did not%s" % (
                        arrivals.HOSTS[host], sum(ok for ok, _t in watch.results),
                        sum(not ok for ok, _t in watch.results),
                        "".join("; " + t[:200] for ok, t in watch.results if not ok)))
                if kind == "good":      # good news goes away by itself
                    QTimer.singleShot(30000, lambda s=shown: self._sent_shown == s and self.sent_label.hide())

    def _show_arrivals(self, host: str):
        watch, name = self._sent.get(host) or self._sent_last, arrivals.HOSTS[host]
        waiting = bridge.waiting(host)
        lines = ["%s  %s" % ("\u2713" if ok else "\u2717", t) for ok, t in watch.results][-20:]
        if waiting:
            lines.append("Still waiting for %s:\n%s" % (name, arrivals.list_waiting(waiting)))
            if not watch.results and not watch.listening():
                lines.append(arrivals.how_to_listen(host))
            box = QMessageBox(QMessageBox.Information, "Sent to " + name, "\n\n".join(lines), parent=self)
            box.addButton("Keep waiting", QMessageBox.RejectRole)
            off = box.addButton("Don't send " + ("it" if len(waiting) == 1 else "these %d" % len(waiting)), QMessageBox.DestructiveRole)
            off.setEnabled(any(not j["working"] for j in waiting))
            box.exec()
            if box.clickedButton() is off:
                n = bridge.call_off(waiting)
                applog.log("sent to %s: %d called off" % (name, n))
                self.statusBar().showMessage("%d item%s will not be sent to %s" % (n, "" if n == 1 else "s", name), 6000)
                if not bridge.pending(host):
                    self._sent.pop(host, None)
                    self._sent_shown = None
                    self.sent_label.hide()
            return
        QMessageBox.information(self, "Sent to " + name, "\n\n".join(lines) or name + " took it and said nothing more.")
        if host not in self._sent:
            self.sent_label.hide()

    def set_transfer_window(self, on: bool):
        """Switch the window before Send to DAZ on or off (right panel, or in the window itself)."""
        if bool(self.settings.get("daz_transfer_window", True)) != bool(on):
            self.settings["daz_transfer_window"] = bool(on)
            config.save(self.settings)
        self.show_transfer.setChecked(bool(on))

    def set_heavy_window(self, on: bool):
        if bool(self.settings.get("daz_heavy_window", True)) != bool(on):
            self.settings["daz_heavy_window"] = bool(on)
            config.save(self.settings)
        self.ask_heavy.setChecked(bool(on))

    def _daz_listener_ok(self) -> bool:
        """A listener started before an update keeps running the old scripts, and those would load
        an item without its styles. Nothing is sent to one that can't do it."""
        old = services.old_daz_listener()
        if not old:
            return True
        applog.log("send to DAZ held: listener %s is still running" % old)
        QMessageBox.information(self, APP_NAME, (
            "DAZ Studio is still running the AssetLoom Listener from version %s, which can't put styles on "
            "clothing correctly.\n\nIn DAZ Studio, run 'AssetLoom Listener (stay running)' once to stop it and "
            "once more to start the new one. Then send this again.") % old)
        return False

    def daz_options(self) -> dict:
        st = self.settings
        return {"target": st.get("daz_target", "selected"),
                "convertUber": bool(st.get("daz_convert_uber", True)),
                "height": st.get("daz_height", "bump"), "tiles": float(st.get("daz_tiles", 1.0)),
                "units": st.get("daz_units", "m"),
                "placeAtSelection": bool(st.get("daz_place_at_selection", False))}

    # ------------------------------------------------------------ search
    def save_search(self):
        searches.save(self)

    # ------------------------------------------------------------ collections
    def new_collection(self, rows=None):
        name, ok = QInputDialog.getText(self, "New collection", "Collection name:")
        if ok and name.strip():
            old = self._collection_called(name)
            cid = old["id"] if old else self.index.add_collection(name)
            if rows:
                self.add_to_collection(cid, self._ids_of(rows))
                return
            if old:
                self.statusBar().showMessage("You already have a collection called \"%s\"" % old["name"], 6000)
        self.reload_sidebar()

    def _collection_called(self, name, but=None):
        return next((c for c in self.index.collections() if c["name"].casefold() == name.strip().casefold() and c["id"] != but), None)

    def add_to_collection(self, cid, ids):
        ids, had = list(ids), set(self.index.collection_assets(cid))
        new = [i for i in ids if i not in had]
        name = next((c["name"] for c in self.index.collections() if c["id"] == cid), "")
        if new:
            self._remember("add to a collection", new)
            self.index.add_to_collection(cid, new)
        self.reload_sidebar()
        if self.filter["collection_id"] == cid:
            self.refresh()
        self.statusBar().showMessage("%s item%s added to \"%s\"%s" % (
            _n(len(new)), "" if len(new) == 1 else "s", name,
            ", %s were in it already" % _n(len(ids) - len(new)) if len(new) < len(ids) else ""), 6000)

    def rename_collection(self, cid):
        now = next((c["name"] for c in self.index.collections() if c["id"] == cid), "")
        name, ok = QInputDialog.getText(self, "Rename collection", "New name:", text=now)
        if ok and name.strip():
            if self._collection_called(name, but=cid):
                QMessageBox.information(self, APP_NAME, "You already have a collection called \"%s\"." % name.strip())
                return
            self.index.rename_collection(cid, name)
            self.reload_sidebar()

    def delete_collection(self, cid):
        if QMessageBox.question(self, APP_NAME, "Delete this collection? The assets stay in "
                                "your library. Ctrl+Z brings it back.") == QMessageBox.Yes:
            state = self.index.collection_state(cid)
            self.remember_step("delete a collection (%s)" % state[0][1], lambda: self.index.put_collection_back(state))
            self.index.remove_collection(cid)
            if self.filter["collection_id"] == cid:         # it would show nothing
                self.filter["collection_id"] = None
            self.reload_sidebar()
            self.refresh()

    def _coll_rows(self, cid):
        return self.index.search(collection_id=cid)

    # ------------------------------------------------------------ folder management
    def _file_job(self, text, work, done):
        """Copy, move or delete files without holding the window. ``work(tell)`` runs in a thread, where tell(i, n)
        shows how far it is; ``done(result)`` runs here afterwards. One at a time."""
        if self._files_busy:
            QMessageBox.information(self, APP_NAME, "AssetLoom is still busy: %s\n\nTry again when that is done."
                                    % self._files_busy)
            return
        from .tools import _Task
        self._files_busy = text
        self.file_bar.setRange(0, 0)
        self.file_label.setText(text)
        self.file_bar.show()
        self.file_label.show()

        def progress(i, n):
            self.file_bar.setRange(0, n)
            self.file_bar.setValue(i)

        def end(res):
            self._files_busy = ""
            self.file_bar.hide()
            self.file_label.hide()
            if isinstance(res, Exception):
                QMessageBox.warning(self, APP_NAME, str(res))
            else:
                done(res)
        self._files_task = task = _Task(lambda t: work(t.sig.progress.emit))
        task.setAutoDelete(False)
        task.sig.progress.connect(progress)
        task.sig.done.connect(end)
        QThreadPool.globalInstance().start(task)

    def refresh_folder(self, lib_id, folder):
        """Look again at one folder and what is below it, not at the whole library."""
        folder = os.path.normpath(folder)
        self.rescan(only=lib_id, quick={folder} | {os.path.dirname(p) for _i, p in self.index.files_in(folder)})

    def _after_fileop(self, paths, gone=(), moved=()):
        """Files were changed here: ``paths`` (files or folders), of which the items ``gone`` were deleted and those in
        ``moved`` (old file, new file) have another place or name. The list shows it at once; the scan that brings
        the rest up to date runs in the background."""
        self.index.gone |= set(gone)
        if moved:
            self._moved_ids |= self.index.files_moved(moved)
        libs: dict[int, set] = {}
        for p in paths:
            lib = self.index.library_for_path(p)
            if lib is not None:
                libs.setdefault(lib["id"], set()).update({p, os.path.dirname(p)} if os.path.isdir(p) else {os.path.dirname(p)})
        for lib_id, folders in libs.items():
            self.rescan(only=lib_id, quick=folders)
        viewstate.refresh_in_place(self)

    def new_folder(self, parent):
        name, ok = QInputDialog.getText(self, "New folder", "Folder name:")
        if ok and name.strip():
            try:
                fileops.new_folder(parent, name)
                self.statusBar().showMessage("Created folder " + name, 4000)
            except (fileops.FileOpError, OSError) as exc:
                QMessageBox.warning(self, APP_NAME, str(exc))

    def rename_folder(self, path):
        name, ok = QInputDialog.getText(self, "Rename folder", "New name:", text=os.path.basename(path))
        if ok and name.strip() and name != os.path.basename(path):
            if not self._daz_folder_ok(path, "rename"):
                return
            try:
                new = fileops.rename_folder(path, name)
            except (fileops.FileOpError, OSError) as exc:
                QMessageBox.warning(self, APP_NAME, str(exc))
                return
            items = self._files_moved_along(path, new)
            self._remember_files("new name of the folder " + os.path.basename(path), [(path, new)], items)
            self._after_fileop([path, new], moved=items)

    def _each_file_job(self, what, rows, work, done):
        """_file_job for several items: those that fail are named at the end, the others go through."""
        errors = []

        def all_of_them(tell):
            got = []
            for i, r in enumerate(rows):
                try:
                    got.append(work(r))
                except (fileops.FileOpError, OSError) as exc:
                    errors.append("%s: %s" % (r.name, exc))
                tell(i + 1, len(rows))
            return got

        def end(got):
            if got:
                done(got)
            if errors:
                QMessageBox.warning(self, APP_NAME, "\n".join(errors[:10]) + (
                    "\n... and %s more" % _n(len(errors) - 10) if len(errors) > 10 else ""))
        self._file_job("%s %s item%s" % (what, _n(len(rows)), "" if len(rows) == 1 else "s"), all_of_them, end)

    def _files_moved_along(self, old, new):
        """(old file, new file) of the items in a folder that got another place."""
        old = old.rstrip("\\/")
        return [(p, new.rstrip("\\/") + p[len(old):]) for _i, p in self.index.files_in(old)]

    def _daz_folder_ok(self, path, what) -> bool:
        """Asks before a folder that DAZ Studio looks for by its name gets another one."""
        return not fileops.needed_by_daz(path) or QMessageBox.warning(
            self, APP_NAME, "DAZ Studio looks for this folder by its name:\n\n%s\n\nIf you %s it, items that use its files "
            "no longer load correctly. Do it anyway?" % (path, what), QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No) == QMessageBox.Yes

    def delete_folder(self, path):
        if not self._daz_folder_ok(path, "delete"):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n, size = fileops.folder_size(path)
        finally:
            QApplication.restoreOverrideCursor()
        if QMessageBox.question(self, APP_NAME, "Move this folder with %s file%s (%s) to the Recycle Bin?\n\n%s" % (
                _n(n), "" if n == 1 else "s", human_size(size), path), QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
        gone = [i for i, _p in self.index.files_in(path)]
        self._file_job("Moving the folder %s to the Recycle Bin" % os.path.basename(path),
                       lambda tell: fileops.trash([path]), lambda _res: self._after_fileop([path], gone=gone))

    def rename_selected(self):
        rows = self.selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        # the file's own name: the name shown can have the product in front
        old = os.path.splitext(os.path.basename(r.primary_path))[0] if r.type in ("daz", "poser") else r.name
        name, ok = QInputDialog.getText(self, "Rename asset", "New name (renames its files):", text=old)
        if not ok or not name.strip() or name == old:
            return
        if r.type in ("daz", "poser") and QMessageBox.question(
                self, APP_NAME, "Renaming DAZ/Poser files can break scenes that use them. "
                "Continue?") != QMessageBox.Yes:
            return
        try:
            plan = fileops.rename_asset(r, name)
        except (fileops.FileOpError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        items = [(old, new) for old, new in plan if old == r.primary_path]
        self._remember_files("new name of " + r.name, plan, items)
        self._after_fileop([r.primary_path], moved=items)

    def move_rows(self, rows, dest) -> bool:
        if not rows:
            return False
        if dest is None:
            dest = QFileDialog.getExistingDirectory(self, "Move to folder", rows[0].dir)
            if not dest:
                return False
        if any(r.type in ("daz", "poser") for r in rows) and QMessageBox.question(
                self, APP_NAME, "Moving DAZ/Poser content can break the paths DAZ Studio expects. "
                "Continue?") != QMessageBox.Yes:
            return False

        main = {r.primary_path for r in rows}

        def done(plans):
            moved = [x for plan in plans for x in plan if x[0] in main]
            self._remember_files("move of %s" % (os.path.basename(moved[0][1]) if len(moved) == 1 else "%s items" % _n(len(moved))),
                                 [x for plan in plans for x in plan], moved)
            if self.index.library_for_path(dest) is None:
                services.ensure_library(self.index, dest)
            self._after_fileop([old for old, _new in moved] + [dest], moved=moved)
            self.statusBar().showMessage("Moved %d asset(s)" % len(moved), 4000)
        self._each_file_job("Moving", rows, lambda r: fileops.move_asset(r, dest), done)
        return True

    def delete_selected(self):
        rows = self.selected_rows()
        if not rows:
            return
        n_files = sum(len(r.files) for r in rows)
        if QMessageBox.question(self, APP_NAME, "Move %d asset(s) (%d files) to the Recycle Bin?"
                                % (len(rows), n_files)) != QMessageBox.Yes:
            return

        def done(gone):
            self.current = None
            self._after_fileop([r.primary_path for r in gone], gone=[r.id for r in gone])
        self._each_file_job("Deleting", rows, lambda r: fileops.delete_asset(r) and r, done)

    # ------------------------------------------------------------ libraries / scan
    def add_library(self, path: str | None = None, kind: str = "general"):
        if not path:
            path = QFileDialog.getExistingDirectory(self, "Choose a folder with 3D assets")
        if not path:
            return
        lib_id = self.index.add_library(path, kind=kind)
        self.reload_sidebar()
        self.rescan(only=lib_id, then=self.restart_watching)

    def use_as_main(self, lib_id: int):
        self.index.set_main_library(lib_id)
        self.model.invalidate()
        self.reload_sidebar()
        self.refresh()

    def check_mirrors(self):
        """Two folders with the same files (a drive and the server it was copied from)."""
        try:
            found = self.index.detect_mirrors()
        except Exception as exc:
            print("mirrors:", exc)
            return
        if found:
            copy, main = found[0]
            self.statusBar().showMessage(
                "%s holds the same files as %s. Items are shown once (right-click the folder to switch)."
                % (copy, main), 20000)

    def remove_library(self, lib_id: int):
        if QMessageBox.question(self, APP_NAME, "Remove this folder from the library?\n"
                                "No files are deleted.") == QMessageBox.Yes:
            path = next((r["path"] for r in self.index.libraries() if r["id"] == lib_id), "")
            f = self.filter
            if f["library_id"] == lib_id or (path and (f["dir_prefix"] or "").startswith(path)):
                self.filter = self._blank_filter()       # the folder on show is the one that goes
            self.index.start_removing(lib_id)
            self.reload_sidebar()
            self.refresh()
            self.finish_removing()

    def finish_removing(self):
        """Take out the items of removed folders, in the background: 10 seconds for a big one."""
        if (self.remove_worker and self.remove_worker.isRunning()) or not self.index.removing():
            return                          # (one that is running looks again when it is done)
        if self.scan_worker and self.scan_worker.isRunning():
            QTimer.singleShot(1000, self.finish_removing)    # it may be writing items of this very folder
            return
        self.statusBar().showMessage("Taking the folder's items out of your library. You can go on working.")
        self.remove_worker = w = RemoveWorker()
        w.finished.connect(self._removed)
        w.start()

    def _removed(self):
        if self.remove_worker is None or self.remove_worker._stop:
            return
        self.statusBar().showMessage("The folder is out of your library. Its files are still on the drive.", 8000)
        self.reload_sidebar()
        self.refresh()
        QTimer.singleShot(1000, self.finish_removing)        # another one removed meanwhile

    def detect_daz_libraries(self):
        from .. import dazmeta
        found = dazmeta.find_daz_content_dirs()
        if not found:
            QMessageBox.information(self, APP_NAME, "No DAZ content library found. AssetLoom looked in "
                                    "DAZ Studio's Content Directory Manager list and the usual places.\n"
                                    "Use File > Add library folder to pick it.")
            return
        known = {os.path.normcase(os.path.normpath(l["path"])) for l in self.index.libraries()}
        new = [c for c in found if os.path.normcase(os.path.normpath(c)) not in known]
        for c in new:
            self.index.add_library(c, kind="daz")
        self.reload_sidebar()
        self.statusBar().showMessage("DAZ libraries: %d found, %d new" % (len(found), len(new)), 8000)
        if new:
            self.rescan()

    def _after_repair(self):
        """The library list was damaged and made again: a scan finds what it lost, then tags and stars come back."""
        from .. import listfix
        if not self.index.get_state(listfix.STATE):
            return

        def done():
            if self.scan_worker is not None and (self.scan_worker._stop or self.scan_worker.error):
                return                          # again at the next start
            got = listfix.finish(self.index)
            if got:
                self.model.invalidate()
                self.reload_sidebar()
                viewstate.refresh_in_place(self)
            self.statusBar().showMessage("Your library list was damaged. It is repaired" + (
                ", with tags, stars and collections from the last backup." if got else "."), 30000)
        self.statusBar().showMessage("Your library list was damaged and has been repaired. Looking for items that were lost...", 15000)
        self.rescan(then=done)

    def rescan_after_update(self):
        """A new version that reads libraries differently rescans them once, so its
        fixes show up without anyone pressing Rescan."""
        from ..scanner import SCAN_REV
        if int(self.settings.get("scan_rev", 0) or 0) >= SCAN_REV:
            return

        def done():
            if self.scan_worker is not None and (self.scan_worker._stop or self.scan_worker.error):
                return                  # stopped half way: do it again next time
            self.settings["scan_rev"] = SCAN_REV
            config.save(self.settings)
            applog.log("library refreshed for scan revision %d" % SCAN_REV)

        has_items = self.index.conn.execute("SELECT 1 FROM assets LIMIT 1").fetchone()
        if not has_items or (self.scan_worker and self.scan_worker.isRunning()):
            if not has_items:
                done()
            return                      # a running scan: try again at the next start
        applog.log("rescan after update (scan revision %d)" % SCAN_REV)
        self.statusBar().showMessage("Refreshing the library for this update (runs once)...", 8000)
        self.rescan(then=done)

    def rescan(self, only: int | None = None, then=None, quick: set | None = None):
        """Scan all libraries, or one. Requests made while a scan runs are queued and
        run right after it, so no folder's scan is ever dropped. ``quick``: the folders that
        changed, when they are known; the others are then not opened again."""
        libs = [r for r in self.index.libraries() if only in (None, False) or r["id"] == only]
        if only in (None, False):
            # a folder that is a copy of another one is not scanned again with "Rescan":
            # its items are hidden anyway (right-click it and Refresh folder to scan it)
            libs = [r for r in libs if not ("mirror_of" in r.keys() and r["mirror_of"])]
        if not libs:
            return
        if then:
            self.pending_after_scan.append(then)
        if self.analyze_worker and self.analyze_worker.isRunning():
            self.analyze_worker.stop()
            self._analyzed_once = False     # not finished: go on after the scan, also when it finds nothing
        if self.scan_worker and self.scan_worker.isRunning():
            for r in libs:              # the folders to look at are kept, or a small change would mean a full scan
                known = self.scan_folders.get(r["id"], set()) if r["id"] in self.scan_queue else set()
                self.scan_folders[r["id"]] = None if quick is None or known is None else known | quick
                self.scan_queue.add(r["id"])
            return
        self._start_scan(libs, {only: quick} if quick is not None else None)

    def _start_scan(self, libs, quick=None):
        import time as _t
        if not getattr(self, "_scan_began", 0):
            self._scan_began = _t.time()
        self.rescan_btn.setEnabled(False)
        self.scan_worker = ScanWorker(libs, bool(self.settings.get("include_dsf")), quick,
                                      bool(self.settings.get("hide_copies", True)))
        self.scan_worker.products = self.group_combo.currentData() == "products"
        self.scan_worker.expected = set(self._moved_ids)
        self._scan_workers.append(self.scan_worker)
        self.scan_worker.progress.connect(lambda d: self.statusBar().showMessage("Scanning " + d))
        self._set_progress(-1, "Assets syncing...")
        self.scan_worker.library_done.connect(
            lambda lib_id, n: self.statusBar().showMessage("Indexed %d assets" % n, 4000))
        self.scan_worker.first_items.connect(self._first_items)
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.start()

    def _first_items(self, n):
        viewstate.refresh_in_place(self)
        self.statusBar().showMessage("%d new item%s added, still syncing..." % (n, "" if n == 1 else "s"), 6000)

    def _scan_finished(self):
        if self.scan_queue:
            ids, self.scan_queue = self.scan_queue, set()
            quick = {k: v for k, v in self.scan_folders.items() if k in ids and v is not None}
            self.scan_folders = {}
            self._start_scan([r for r in self.index.libraries() if r["id"] in ids], quick)
            return
        self.rescan_btn.setEnabled(True)
        self.index.gone.clear()
        self._moved_ids.clear()
        import time as _t
        self._scan_ended = _t.time()
        self._roots_kept = None
        self._note_new([p for w in self._scan_workers for p in w.new_items])
        self._recheck_flagged()
        self._miss_auto_idle = self._loads_done = False
        self._todo_task = None           # what a look from before finds does not count
        QTimer.singleShot(20000, self._auto_missing_tick)
        QTimer.singleShot(60000, self.read_scenes)
        formulacheck.later(self, 30)
        applog.log("scan finished after %.0fs" % (self._scan_ended - (getattr(self, "_scan_began", 0) or self._scan_ended)))
        self._scan_took, self._scan_began = self._scan_ended - (getattr(self, "_scan_began", 0) or self._scan_ended), 0
        for w in self._scan_workers:
            for lib_id, diff in w.diffs.items():
                self._scan_diffs[lib_id] = self._scan_diffs.get(lib_id, 0) + diff
            self._scan_mirrors = self._scan_mirrors or w.mirrors_found
        away = list(dict.fromkeys(p for w in self._scan_workers for p in w.away))
        if away:
            applog.log("not reached, their items stay in the list: " + "; ".join(away))
        error = next((w.error for w in self._scan_workers if w.error), None)
        diffs, self._scan_diffs, self._scan_workers = self._scan_diffs, {}, []
        changed = self._scan_mirrors or any(diffs.values())
        self._scan_mirrors = False
        self._watch_result(diffs)
        todo, self.pending_after_scan = self.pending_after_scan, []
        if changed:
            self._details_of = None         # the open item's related items may have changed
            self._compat_after_scan()
            self.check_mirrors()
            self.model.invalidate()
            self.reload_sidebar()
            viewstate.refresh_in_place(self)
        else:                           # same library as before: leave the window alone
            self.statusBar().showMessage("Library is up to date", 4000)
        if error is not None:
            self.statusBar().showMessage("The scan could not be finished, so new items may not show yet: %s" % (
                "%s is full" % room.drive() if room.is_full(error) else error), 30000)
        if away:
            self.statusBar().showMessage("Can't reach %s. Is the drive connected? Its items stay in your list." % ", ".join(away), 20000)
        for fn in todo:
            try:
                fn()
            except Exception as exc:
                print("after-scan:", exc)
        if not changed and self._analyzed_once:
            self._set_progress(None)
            return
        self.start_analyze()

    def resume_analyze(self):
        """At start: carry on with the colour pass an earlier run did not finish. Whether there is one takes seconds to
        find out in a big library, just when someone begins to use the window: in the background."""
        def busy():
            return self._analyzed_once or bool(self.scan_worker and self.scan_worker.isRunning())

        def look(_task):
            index = Index(config.DB_PATH)
            try:
                return index.conn.execute(
                    "SELECT 1 FROM assets a LEFT JOIN asset_colors c ON c.asset_id = a.id WHERE c.asset_id IS NULL "
                    "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) LIMIT 1"
                ).fetchone() is not None or motion.left(index) or addons.left(index) \
                    or gpumem.left(index) > 0
            finally:
                index.conn.close()

        def looked(left):
            if isinstance(left, Exception):
                applog.log("library analysis: %r" % left)
            elif left and not busy():
                applog.log("resuming library analysis")
                self.start_analyze()
        if busy():
            return
        from .tools import _Task
        self._analysis_look = task = _Task(look)
        task.setAutoDelete(False)
        task.sig.done.connect(looked)
        QThreadPool.globalInstance().start(task)

    def start_analyze(self):
        self._analyzed_once = True
        if self.analyze_worker and self.analyze_worker.isRunning():
            # never replace a running thread, that would end the app; look again shortly
            self.analyze_worker.stop()
            QTimer.singleShot(500, self.start_analyze)
            return
        if self.scan_worker and self.scan_worker.isRunning():
            self._analyzed_once = False
            return                          # it starts again when the scan is done
        self.analyze_worker = AnalyzeWorker(bool(self.settings.get("hide_copies", True)))
        self.analyze_worker.progress.connect(self._analyze_progress)
        self.analyze_worker.found.connect(lambda w=self.analyze_worker: (self._set_progress(None), self._found_moving(w),
                                                                         self.export_daz_index()))
        self.analyze_worker.finished.connect(lambda w=self.analyze_worker: self._measured(w))
        self._set_progress(0, "Analyzing library 0%")
        self.analyze_worker.start()

    def _measured(self, worker):
        self._set_progress(None)
        if worker.new_measured and self.sort_combo.currentData() == "memory":
            viewstate.refresh_in_place(self)

    def show_heaviest(self):
        """The whole library, what needs the most graphics memory first."""
        self.filter = self._blank_filter()
        self.tree.clearSelection()
        self.search.clear()
        self.reset_filters()
        self.sort_combo.setCurrentIndex(self.sort_combo.findData("memory"))
        self.view.scrollToTop()

    def _found_moving(self, worker):
        if getattr(worker, "new_addons", 0):
            parts.forget(self.index, saved=False)       # the next list uses them; this one stays as it is
        if worker.new_moving:
            kinds.forget(self.index)
            if kinds.missing(self.index):
                lockout.prepare(self)       # shows them when it is done
            else:
                self.reload_sidebar()

    def _analyze_progress(self, i, n):
        pct = 100 * i / max(1, n)
        self._set_progress(pct, "Analyzing library %d%%" % pct)
        if i == n:
            self._set_progress(None)

    def _iter_tree(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            yield it
            stack.extend(it.child(i) for i in range(it.childCount()))

    def _toggle_dsf(self, on):
        self.settings["include_dsf"] = on
        config.save(self.settings)
        self.rescan()

    def clear_thumbs(self):
        shutil.rmtree(config.THUMB_DIR, ignore_errors=True)
        os.makedirs(config.THUMB_DIR, exist_ok=True)
        self.index.conn.execute("DELETE FROM asset_colors")
        self.index.conn.commit()
        self.model.invalidate()
        self.refresh()

    # ------------------------------------------------------------ create / online
    def create_texture(self):
        dlg = CreateTextureDialog(self.settings, self)
        dlg.created.connect(self._created)
        dlg.show()

    def open_designer(self, row=None):
        """Takes a print off a piece of clothing and puts own designs on it."""
        row = row or self.current
        if self.studio.openable(row) and self.studio.may_leave():
            open_designer(self, row)
        else:
            self.show_page(3)                             # pick an item there

    def open_tailor(self, row=None):
        """Changes the shape of a piece of clothing: its lengths, how tight it is, zipper, buttons and pockets."""
        row = row or self.current
        if self.tailor.openable(row) and self.tailor.may_leave():
            open_tailor(self, row)
        else:
            self.show_page(4)

    def open_upgrade(self, rows=None):
        """Makes new items that work on another Genesis model than the one they were made for."""
        rows = [r for r in (rows or [self.current]) if self.upgrade.openable(r)]
        if len(rows) > UPGRADE_MANY:
            self.statusBar().showMessage("The first %d of the %s items are taken: upgrading more at once would take very long." % (
                UPGRADE_MANY, _n(len(rows))), 10000)
            rows = rows[:UPGRADE_MANY]
        if rows and self.upgrade.may_leave():
            open_upgrade(self, rows)
        else:
            self.show_page(5)

    def create_model(self):
        mats = self.index.search(types=["material"], limit=2000)
        dlg = CreateModelDialog(self.settings, mats, lambda: ViewerPanel(), self)
        dlg.created.connect(self._created)
        dlg.show()

    def _created(self, folder):
        lib = services.ensure_library(self.index, folder)
        self.rescan(only=lib, then=lambda: self._select_in_folder(folder))

    def _select_in_folder(self, folder):
        rows = self.index.search(dir_prefix=folder)
        if rows and rows[0].id in self.model.pos:
            self.view.setCurrentIndex(self.model.index(self.model.pos[rows[0].id]))
        return rows

    def open_online(self):
        self.show_page(1)

    def _find_in_library(self, words: str):
        self.show_page(0)
        self.search.setText(words)

    def _listen_to_brave(self):
        """The extension in Brave sends its saved cards here (see bravecards.py)."""
        from .. import bravecards
        try:
            self.brave = bravecards.Receiver(self.cards_came.emit)
        except OSError as exc:               # a second AssetLoom listens already
            applog.log("saved cards from Brave: can't listen (%s)" % exc)

    def _cards_came(self, n: int, first: bool):
        applog.log("saved cards from Brave: %d" % n)
        if first:
            self._online_view = dict(self._online_view, source="brave", query="")
            self.statusBar().showMessage("Your %d saved cards from Brave are in the Online tab" % n, 15000)
        if self.online_win is not None:
            if first:
                self.online_win.show_cards()
            else:
                self.online_win.cards_changed()

    def _online_downloaded(self, folder, then):
        lib = services.ensure_library(self.index, folder)

        def after():
            rows = self._select_in_folder(folder)
            if then and rows:
                self.send_rows(rows[:1], then)
        self.rescan(only=lib, then=after)

    # ------------------------------------------------------------ render
    def render_selected(self):
        self._render([r for r in self.selected_rows() if r.type in BLENDER_TYPES])

    # ------------------------------------------------------------ better pictures (AI Motion)
    def picture_rows(self) -> list[Row]:
        """The selected cards themselves: a product card stands for its own cover here."""
        rows = [ix.data(Qt.UserRole) for ix in self.view.selectionModel().selectedIndexes()]
        return [r for r in rows if r is not None] or ([self.current] if self.current else [])

    def _add_fix_menu(self, menu, rows):
        if not rows:
            return None
        some = rows if len(rows) <= self.MANY else rows[:self.MANY]
        every = lambda: self._loaded(rows)       # noqa: E731
        fm = menu.addMenu("Fix picture" if len(rows) == 1 else "Fix pictures (%s)" % _n(len(rows)))
        fm.addAction("Make it sharper and uncut (AI Motion)  Ctrl+Shift+F", lambda: self.flag_pictures(every()))
        if any((r.meta or {}).get("product_image") for r in some if r.type != "product"):
            fm.addAction("Use the product cover instead", lambda: self.flag_pictures(every(), "cover"))
        fm.addAction("Choose a better picture...", lambda: self.choose_picture(every()))
        if any(r.type == "daz" for r in some):
            rm = fm.addMenu("Render it again in DAZ Studio")
            for size, label in ((4096, "4K (best, about 4 minutes each)"), (2048, "2K (about 2 minutes each)"),
                                (1024, "1K (quick, about 1 minute each)")):
                rm.addAction(label, lambda s=size: self.flag_pictures([r for r in every() if r.type == "daz"], "render", str(s)))
        fm.addSeparator()
        known = picfix.fixed_ids(self.index, rows.ids if isinstance(rows, LazyRows) else [r.id for r in rows])
        a = fm.addAction("Restore original picture", lambda: self.restore_pictures(known))
        a.setEnabled(bool(known))
        return fm

    def flag_pictures(self, rows, mode="auto", source=""):
        if not rows:
            return
        n = picfix.flag(self.index, rows, mode, source)
        self.reload_sidebar()
        self.statusBar().showMessage("Picture fix: %s flagged" % _n(n), 5000)
        self._auto_fix()

    def choose_picture(self, rows):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a better picture", rows[0].dir,
                                              "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if path:
            self.flag_pictures(rows, "file", path)

    def restore_pictures(self, ids):
        picfix.restore(self.index, ids)
        self._pictures_changed(ids)
        self.reload_sidebar()
        self.refresh()
        self.statusBar().showMessage("Picture restored: %s" % _n(len(ids)), 5000)

    def _pictures_changed(self, ids):
        self.model.invalidate(ids)
        for a in ids:
            self.model.blurred.pop(a, None)
        self.view.viewport().update()
        if self.current is not None and self.current.id in ids:
            if self.preview_i == 0:
                self._show_preview_image()

    def _save_switch(self, key, on):
        self.settings[key] = bool(on)
        config.save(self.settings)

    def _toggle_auto_fix(self, on):
        self.settings["auto_fix_pictures"] = bool(on)
        config.save(self.settings)
        if on:
            self._auto_fix()

    def _auto_fix(self):
        if self.settings.get("auto_fix_pictures", True):
            self.start_picture_fix()

    def start_picture_fix(self, retry=False):
        if retry:
            picfix.retry_failed(self.index)
        if self.fix_worker and self.fix_worker.isRunning():
            return                      # it picks up newly flagged pictures by itself
        if not picfix.counts(self.index).get("waiting"):
            if retry:
                self.statusBar().showMessage("Picture fix: nothing is flagged. Right-click items > Fix picture.", 6000)
            return
        w = self.fix_worker = PictureFixWorker(
            render.find_blender(self.settings.get("blender_exe", "")) or "",
            int(self.settings.get("render_size", 384)), self.settings.get("render_engine", "auto"),
            self.settings.get("preview_shape", "sphere"), self._daz_exe())
        w.started_one.connect(self._fix_started)
        w.message.connect(lambda t: self.statusBar().showMessage("Picture fix: %s  %s" % (self._fix_name, t)))
        w.done_one.connect(self._fix_one_done)
        w.finished.connect(self._fix_finished)
        w.start()

    def _daz_exe(self) -> str:
        from ..hostenv import find_daz
        return find_daz(self.settings.get("daz_exe", "")) or ""

    def stop_picture_fix(self):
        if self.fix_worker and self.fix_worker.isRunning():
            self.fix_worker._stop = True
            self.statusBar().showMessage("Picture fix: stopping, the rest stays flagged", 5000)

    def _fix_started(self, name, left):
        self._fix_name = name
        self.statusBar().showMessage("Picture fix: %s  (%s to go)" % (name, _n(left)))

    def _fix_one_done(self, asset_id, state, note):
        applog.log("picture fix %s: %s (%s)" % (state, asset_id, note))
        if state == "done":
            self._pictures_changed([asset_id])

    def _fix_finished(self):
        ok, bad = self.fix_worker.result
        self.reload_sidebar()
        if self.filter.get("picture_fix"):
            self.refresh()
        if ok or bad:
            msg = "Picture fix: %s fixed" % _n(ok)
            if bad:
                why = self.index.conn.execute("SELECT note FROM picture_fixes WHERE state='failed' "
                                              "ORDER BY changed DESC LIMIT 1").fetchone()
                msg += ", %s could not be fixed (%s)" % (_n(bad), why[0] if why else "")
            self.statusBar().showMessage(msg, 15000)
        # flagged in the moment the list had just run empty
        if not self.fix_worker._stop and picfix.counts(self.index).get("waiting"):
            QTimer.singleShot(500, self._auto_fix)

    def render_all(self):
        rows = self.index.search(types=["model", "material"], limit=100000)
        rows = [r for r in rows if not os.path.exists(render.rendered_path(r.id))]
        if not rows:
            QMessageBox.information(self, APP_NAME, "Every model and material already has a render.")
            return
        if QMessageBox.question(self, APP_NAME, "Render %d thumbnails with Blender? This can "
                                "take a while." % len(rows)) == QMessageBox.Yes:
            self._render(rows)

    def _render(self, rows):
        if not rows:
            return
        exe = render.find_blender(self.settings.get("blender_exe", ""))
        if not exe:
            QMessageBox.information(self, APP_NAME, "Set the path to blender.exe in Settings > Blender "
                                    "to render thumbnails.")
            return
        if self.render_worker and self.render_worker.isRunning():
            QMessageBox.information(self, APP_NAME, "A render is already running.")
            return
        self.render_worker = RenderWorker(rows, exe, int(self.settings.get("render_size", 384)),
                                          self.settings.get("render_engine", "auto"),
                                          self.settings.get("preview_shape", "sphere"))
        total = len(rows)
        done = [0]

        def line(_text):
            done[0] += 1
            self.statusBar().showMessage("Rendering thumbnails %d/%d" % (done[0], total))
        self.render_worker.line.connect(line)
        self.render_worker.finished.connect(lambda: self._render_done(rows))
        self.render_worker.start()
        self.statusBar().showMessage("Starting Blender to render %d thumbnail(s)..." % total)

    def _render_done(self, rows):
        ok = sum(1 for v in self.render_worker.result.values() if v)
        self.model.invalidate([r.id for r in rows])
        for r in rows:
            self.index.conn.execute("DELETE FROM asset_colors WHERE asset_id=?", (r.id,))
        self.index.conn.commit()
        self.refresh()
        if self.current:
            self.show_details(self.view.currentIndex())
        self.statusBar().showMessage("Rendered %d of %d thumbnails" % (ok, len(rows)), 6000)

    # ------------------------------------------------------------ sync / team / packs
    def sync_now(self, quiet=True):
        """Bring in what other devices and members set, and write down what is set here. In the background: the
        folder can be on a slow or unreachable network drive."""
        if self._syncing:
            self._sync_again |= not quiet
            return
        cloud, team = self.settings.get("sync_dir"), self.settings.get("team_dir")
        name = self.settings.get("user_name", "me")
        if not (cloud or team):
            if not quiet:
                QMessageBox.information(self, APP_NAME, "Set a cloud sync folder or team folder in "
                                        "Settings > Sync and team first.")
            return

        def work(_task):
            index, msgs, changed = Index(config.DB_PATH), [], 0
            try:
                for what, folder, do, others, who in (
                        ("Cloud sync", cloud, sync.cloud_sync, "devices", "other device(s)"),
                        ("Team sync", team, sync.team_sync, "members", "other member(s)")):
                    if not folder:
                        continue
                    if not os.path.isdir(folder):
                        msgs.append("%s: the folder %s can't be reached" % (what, folder))
                        continue
                    try:
                        r = do(index, folder, name)
                    except Exception as exc:                # the other folder still gets its turn
                        applog.log("%s failed: %r" % (what.lower(), exc))
                        msgs.append("%s failed: %s" % (what, exc))
                        continue
                    n = r["assets"] + r["collections"] + r["searches"]
                    changed += n
                    msgs.append("%s: %d %s, %d change(s)" % (what, r[others], who, n))
                return msgs, changed
            finally:
                index.conn.close()

        def done(res):
            self._syncing = None
            msgs, changed = (["Sync failed: %s" % res], 0) if isinstance(res, Exception) else res
            if changed:
                self.reload_sidebar()
                viewstate.refresh_in_place(self)
            self.statusBar().showMessage("   ".join(msgs), 8000)
            asked, self._sync_again = self._sync_again or not quiet, False
            if asked:
                QMessageBox.information(self, APP_NAME, "\n".join(msgs))
        from .tools import _Task
        self._syncing = task = _Task(work)
        task.setAutoDelete(False)
        task.sig.done.connect(done)
        if not quiet:
            self.statusBar().showMessage("Syncing...")
        QThreadPool.globalInstance().start(task)

    def setup_team(self):
        path = QFileDialog.getExistingDirectory(self, "Choose the shared team folder",
                                                self.settings.get("team_dir", ""))
        if not path:
            return
        info = sync.team_info(path)
        if not info:
            name, ok = QInputDialog.getText(self, "New team library", "Team name:",
                                            text=os.path.basename(path))
            if not ok:
                return
            sync.team_init(path, name.strip() or "Team")
            info = sync.team_info(path)
        self.settings["team_dir"] = path
        config.save(self.settings)
        lib = services.ensure_library(self.index, path, kind="team")
        self.index.conn.execute("UPDATE libraries SET kind='team' WHERE id=?", (lib,))
        self.index.conn.commit()
        self.rescan(only=lib, then=lambda: self.sync_now(quiet=True))
        QMessageBox.information(self, APP_NAME, "Joined team '%s' (%d member(s) so far).\nPublish "
                                "assets with right-click > Publish to team folder." %
                                (info.get("name", "Team"), len(info.get("members", []))))

    def publish_team(self, rows):
        folder, name = self.settings["team_dir"], self.settings.get("user_name", "me")

        def done(n):
            lib = services.ensure_library(self.index, folder, kind="team")
            self.rescan(only=lib, then=lambda: self.sync_now(quiet=True))
            self.statusBar().showMessage("Published %d asset(s) to the team folder" % n, 5000)
        self._file_job("Copying to the team folder", lambda tell: sync.publish_to_team(rows, folder, name), done)

    def upload_cloud(self, rows):
        folder = self.settings["sync_dir"]
        self._file_job("Copying to the cloud folder", lambda tell: sync.upload_to_cloud(rows, folder), lambda n:
                       self.statusBar().showMessage("Copied %d asset(s) to the cloud folder" % n, 5000))

    def export_pack(self, rows):
        if not rows:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Export asset pack",
                                              os.path.expanduser("~/assets.alpack"),
                                              "AssetLoom pack (*.alpack)")
        if dest:
            name = self.settings.get("user_name", "")
            self._file_job("Making the asset pack", lambda tell: sync.export_pack(rows, dest, name), lambda n:
                           self.statusBar().showMessage("Exported %d asset(s) to %s" % (n, dest), 6000))

    def import_pack(self):
        src, _ = QFileDialog.getOpenFileName(self, "Import asset pack", "", "AssetLoom pack (*.alpack *.zip)")
        if not src:
            return
        dest = QFileDialog.getExistingDirectory(self, "Extract the pack into which folder?",
                                                os.path.join(config.DOCS, "Imported Packs"))
        if not dest:
            return
        target = os.path.join(dest, os.path.splitext(os.path.basename(src))[0])

        def done(manifest):
            lib = services.ensure_library(self.index, target)
            self.rescan(only=lib, then=lambda: (sync.apply_pack_tags(self.index, manifest, target), self.refresh()))
        self._file_job("Unpacking the asset pack", lambda tell: sync.import_pack(src, target), done)

    def open_settings(self):
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            old_team, old_scale = self.settings.get("team_dir"), self.settings.get("ui_scale") or 100
            self.settings = dlg.result_settings()
            config.save(self.settings)
            if self.settings.get("team_dir") and self.settings["team_dir"] != old_team \
                    and os.path.isdir(self.settings["team_dir"]):
                sync.team_init(self.settings["team_dir"], os.path.basename(self.settings["team_dir"]))
            self._ensure_special_libraries()
            self.reload_sidebar()
            self.restart_watching() if self.settings.get("watch_folders", True) else self.stop_watching()
            self.watch_action.setChecked(bool(self.settings.get("watch_folders", True)))
            if self.online_win:
                self.online_win.settings = self.settings
            if self.settings["ui_scale"] != old_scale:
                self.restart_text.setText("The new text size shows when AssetLoom starts again.")
                self.restart_bar.show()

    # ------------------------------------------------------------ host bridges
    def _addon_hint(self):
        """The toolbar button says when Blender still has an older add-on."""
        from .. import blenderaddon
        try:
            old = blenderaddon.outdated(os.path.join(resource_dir(), "hosts", "blender", "assetloom_bridge"))
        except (OSError, ValueError):
            old = None
        self.b_addon.setText(" Update Blender add-on " if old else " Blender add-on ")
        self.b_addon.setStyleSheet("color:#f0b060" if old else "")
        tip = "Install the AssetLoom add-on in Blender, or update it"
        if old:
            tip = "Blender %s has version %s of the AssetLoom add-on. " % old + (
                "It is updated by itself in a moment, or once Blender is closed." if self.settings.get("addon_auto", True) else
                "Click to update it.")
        self.b_addon.setToolTip(tip)

    def _refresh_addon(self):
        """After an app update: bring the add-on in Blender to the same version, once Blender is closed."""
        from .. import blenderaddon
        from .tools import _Task
        self._addon_hint()
        if not self.settings.get("addon_auto", True) or getattr(self, "_addon_task", None) is not None:
            return
        source = os.path.join(resource_dir(), "hosts", "blender", "assetloom_bridge")
        self._addon_task = task = _Task(lambda _t: blenderaddon.refresh(source))
        task.sig.done.connect(self._addon_refreshed)
        QThreadPool.globalInstance().start(task)

    def _addon_refreshed(self, result):
        self._addon_task = None
        if result != "open" or not getattr(self, "_addon_waits", False):         # once, not every minute
            applog.log("blender add-on: " + {None: "nothing to update", "open": "older, waits until Blender is closed",
                                             "": "updated by itself"}.get(result, "not updated: %s" % result))
        self._addon_waits = result == "open"
        if result == "open":
            QTimer.singleShot(60000, self._refresh_addon)
        elif result == "":
            self.statusBar().showMessage("Updated the AssetLoom add-on in Blender", 8000)
            self._addon_hint()

    def build_blender_zip(self, dest: str) -> str:
        """Package the add-on as a Blender extension zip (works for 4.2+ drag and drop,
        and for Install from Disk)."""
        src = os.path.join(resource_dir(), "hosts", "blender", "assetloom_bridge")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for name in sorted(os.listdir(src)):
                if name.endswith((".py", ".toml")):
                    z.write(os.path.join(src, name), "assetloom_bridge/" + name)
        return dest

    # ------------------------------------------------------------ DAZ compatibility (0.7)
    def open_compat(self, row=None):
        from .compat_panel import CompatPanel
        row = row or (self.current if self.current is not None and self.current.type == "daz" else None)
        if getattr(self, "compat_panel", None) is None:
            self.compat_panel = CompatPanel(self.index, self.settings, resource_dir(), self, row=row,
                                            preview_for=self._compat_preview)
        elif row is not None:
            self.compat_panel.set_row(row)
        self.compat_panel.show()
        self.compat_panel.raise_()
        self.compat_panel.activateWindow()

    def _compat_preview(self, path: str) -> str:
        import hashlib
        r = self.index.get(hashlib.sha1(os.path.normcase(path).encode("utf-8")).hexdigest()[:16])
        return quick_look_image(r) if r is not None else ""

    def _compat_after_scan(self):
        """New or changed DAZ files: let the compatibility index read them, in its own process."""
        if not self.settings.get("compat_auto", True):
            return
        try:
            from .. import compat, compat_jobs
            from ..compat_store import CompatStore
            st = CompatStore()
            try:
                if compat_jobs.index_running(st) or not st.count():
                    return              # never built: it starts when the panel is first opened
                roots = compat.content_roots(self.index)
                if roots:
                    compat_jobs.start_index(roots, resource_dir())
                    applog.log("compatibility index: reading new DAZ files")
            finally:
                st.close()
        except Exception as e:          # compatibility is an extra: never disturb the scan
            applog.log("compatibility index not started: %s" % e)

    def export_blender_addon(self):
        path = self.build_blender_zip(os.path.join(config.HOME, "addon", "assetloom_bridge.zip"))
        AddonInstallDialog(path, self, self.settings.get("blender_exe", "")).exec()
        self._addon_hint()

    def daz_library_roots(self) -> list[str]:
        """Asked several times for each click, and finding them opens hundreds of folders: kept for half an
        hour, or until the library folders change or a scan ends."""
        libs = tuple((r["id"], r["path"]) for r in self.index.libraries())
        kept = getattr(self, "_roots_kept", None)
        if not kept or kept[0] != libs or time.time() > kept[1]:
            # with a drive that is off, what was found is short of it: look again soon
            keep = 1800 if all(os.path.isdir(p) for _i, p in libs) else 30
            kept = self._roots_kept = (libs, time.time() + keep, services.daz_roots(self.index))
        return list(kept[2])

    def export_daz_scripts(self):
        DazInstallDialog(self).exec()

    def install_daz_scripts(self, dest_dir: str) -> list[str]:
        src = os.path.join(resource_dir(), "hosts", "daz")
        files = services.build_daz_scripts(src, dest_dir)
        dirs = list(self.settings.get("daz_script_dirs") or [])
        if dest_dir not in dirs:               # remembered so updates can refresh them
            self.settings["daz_script_dirs"] = dirs + [dest_dir]
            config.save(self.settings)
        self.export_daz_index()
        return files

    def refresh_daz_scripts(self):
        """After an app update: bring installed DAZ scripts to the same version."""
        try:
            dirs = list(self.settings.get("daz_script_dirs") or [])
            dirs += [os.path.join(r, "Scripts", "AssetLoom") for r in self.daz_library_roots()]
            done = services.refresh_daz_scripts(os.path.join(resource_dir(), "hosts", "daz"), dirs)
        except Exception as exc:
            print("daz scripts:", exc)
            return
        if done:
            self.statusBar().showMessage("Updated the AssetLoom scripts in DAZ Studio to version %s"
                                         % __version__, 8000)

    def export_daz_index(self):
        """Refresh the list the in-DAZ browser reads (in the background)."""
        class _Job(QRunnable):
            def run(self_inner):
                try:
                    idx = Index(config.DB_PATH)
                    services.export_daz_index(idx)
                    idx.conn.close()
                except Exception as exc:   # never bother the user with this
                    print("daz index:", exc)
        QThreadPool.globalInstance().start(_Job())

    def show_help(self):
        QMessageBox.information(self, APP_NAME, (
            "Blender\n"
            "1. Click 'Blender add-on' in the toolbar and then Install.\n"
            "2. Drag tiles from AssetLoom onto objects in the 3D viewport: materials go on the "
            "object under the mouse, models land where you drop them. Change mapping, "
            "displacement and scale in the panel that appears bottom left.\n"
            "3. Or browse your library inside Blender: 3D View sidebar (N) > AssetLoom.\n\n"
            "DAZ Studio\n"
            "1. Click 'DAZ scripts' in the toolbar and install them into your DAZ library. They "
            "appear in DAZ's Content Library under Scripts > AssetLoom.\n"
            "   AssetLoom Browser: search and apply your library inside DAZ.\n"
            "   AssetLoom Listener: run once per session so Send to DAZ and drag and drop work.\n"
            "2. In DAZ Studio, run 'AssetLoom Listener.dsa'. Sent .duf files merge into the scene.\n\n"
            "Drag tiles into the DAZ viewport to load .duf files. Hold Shift while dragging to "
            "drag the original files instead (for Explorer or other apps)."))

    # ---- the app updates and restarts by itself: say what is different
    def _offer_news(self):
        news = whatsnew.since(whatsnew.readme_path(resource_dir()), self.settings.get("news_seen") or "")
        head = whatsnew.headline(news)
        if head:
            self.news_label.setText('<a href="news" style="color:#8ab4f8; text-decoration:none">New: %s%s</a>' % (
                html.escape(head if len(head) < 60 else head[:57] + "..."),
                " (+%d)" % (len(news) - 1) if len(news) > 1 else ""))
            self.news_label.setToolTip("AssetLoom %s. Click to see what changed." % __version__)
            self.news_label.show()

    def _news_seen(self):
        self.news_label.hide()
        if self.settings.get("news_seen") != __version__:
            self.settings["news_seen"] = __version__
            config.save(self.settings)

    def show_news(self):
        path = whatsnew.readme_path(resource_dir())
        every = whatsnew.versions(path)
        if not every:
            QMessageBox.information(self, APP_NAME, "The list of changes (README.md) is not there.")
            return
        news = whatsnew.since(path, self.settings.get("news_seen") or "") or every[:whatsnew.FIRST_TIME]
        NewsDialog(whatsnew.as_markdown(news), whatsnew.as_markdown(every), self, whatsnew.in_short(path, news)).show()
        self._news_seen()

    def first_run(self):
        box = QMessageBox(self)
        box.setWindowTitle("Welcome to " + APP_NAME)
        box.setText("Use DAZ Studio? <b>Find DAZ libraries</b> adds every content folder DAZ Studio "
                    "knows about (its Content Directory Manager list), plus the usual places.<br><br>"
                    "Or add any folder with downloaded 3D assets. AssetLoom indexes files in place "
                    "and never moves them. You can also grab free CC0 assets from Online, or make "
                    "your own with Create.")
        daz = box.addButton("Find DAZ libraries", QMessageBox.AcceptRole)
        add = box.addButton("Add folder...", QMessageBox.ActionRole)
        box.setDefaultButton(daz)
        onl = box.addButton("Browse online", QMessageBox.ActionRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is add:
            self.add_library()
        elif box.clickedButton() is daz:
            self.detect_daz_libraries()
        elif box.clickedButton() is onl:
            self.open_online()

    def _show_product_details(self, r):
        m = r.meta
        for wdg in (self.b_blender, self.b_daz, self.d_fav, self.d_tags, self.d_rating):
            wdg.setEnabled(False)
        self.b_outfit.hide()
        self.d_name.setText(r.name)
        self.d_sub.setText("%s \u00b7 %d items%s" % (
            "Pack" if m.get("pack") else "DAZ product", m["count"], ("  by " + ", ".join(m["artists"])) if m.get("artists") else ""))
        self.d_loc.setText('<a style="color:#d9822b" href="%s">%s</a>' % (r.dir, _breakable(r.dir)))
        self.d_maps.setText(", ".join(m.get("categories", [])) or "-")
        self.d_size.setText(human_size(r.size))
        self._show_memory("")
        self.d_formats.setText("DUF")
        self.d_tile.setText("-")
        self.d_src.setText(" \u00b7 ".join(x for x in (m.get("store"), ("SKU " + m["sku"]) if m.get("sku") else "") if x) or "Local")
        self.d_product.setText('<a style="color:#d9822b" href="open">Open this %s</a>' % ("pack" if m.get("pack") else "product"))
        self.d_figure.setText(m.get("figure") or "-")
        for w in (self.d_product, self.d_figure):
            w.setVisible(True)
            lab = self.d_form.labelForField(w)
            if lab:
                lab.setVisible(True)
        self.previews = [r.preview] if r.preview else []
        self.preview_i = 0
        self._show_preview_image()
        self.d_rel_head.setVisible(False)
        self.d_related.setVisible(False)
        self.d_styles.hide()
        self.d_design.hide()
        self.d_files_head.setText("Items (%d)" % m["count"])
        for i in m["item_ids"][:200]:
            x = self.index.get(i)
            if x:
                it = QListWidgetItem("%s   \u00b7 %s" % (x.name, x.subtype))
                it.setData(Qt.UserRole, x.primary_path)
                self.d_files.addItem(it)

    def _update_empty(self, searching=False):
        if self.model.rowCount():
            self.empty_label.hide()
            return
        link = '<a style="color:#d9822b" href="%s">%s</a>'
        if not self.index.counts():
            txt = ("Your library is empty.<br><br>%s &nbsp; \u00b7 &nbsp; %s &nbsp; \u00b7 &nbsp; %s" % (
                link % ("add", "Add a folder"), link % ("daz", "Find DAZ libraries"),
                link % ("online", "Browse online")))
        elif not searching and self.filter.get("extra") in (viewstate.HIDDEN, viewstate.PICKED):
            txt = "%s<br><br>%s" % ("Nothing is removed from your view any more." if self.filter["extra"] == viewstate.HIDDEN
                                    else "These items are not in your view any more.",
                                    link % ("back", "Back to your view"))
        elif not searching and viewstate.showing_added(self) and self.scan_worker and self.scan_worker.isRunning():
            txt = "AssetLoom is reading the new files. They show up here in a moment."
        else:
            txt = "Nothing matches %s.<br><br>%s%s" % (
                "this search" if searching else "these filters", lockout.empty(self),
                link % ("reset", "Clear search and filters"))
        self.empty_label.setText(txt)
        self.empty_label.resize(self.view.viewport().size())
        self.empty_label.show()

    def _empty_link(self, href):
        if lockout.clicked(self, href):
            return
        if href == "add":
            self.add_library()
        elif href == "daz":
            self.detect_daz_libraries()
        elif href == "online":
            self.show_page(1)
        elif href == "back":
            viewstate.leave_added(self)
        else:
            self.search.clear()
            self.filter = self._blank_filter()
            self.reset_filters()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "empty_label") and self.empty_label.isVisible():
            self.empty_label.resize(self.view.viewport().size())

    def _product_link(self, href):
        if href == "open" and self.current is not None and self.current.type == "product":
            self.open_product(self.current)
            return
        if not self.current or not self.current.meta.get("product"):
            return
        self.search.setText('product:"%s"' % self.current.meta["product"].replace('"', ""))

    # ------------------------------------------------------------ 0.9 everyday jobs
    def dragEnterEvent(self, e):
        from .workflow import dropped_archives
        if e.source() is None and dropped_archives(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dropEvent(self, e):
        from .workflow import dropped_archives
        got = dropped_archives(e.mimeData())
        if got:
            e.acceptProposedAction()
            # after the drop is finished: a window opened here would freeze the program it came from
            from .. import zipupdate
            own = len(got) == 1 and zipupdate.is_assetloom(got[0])
            QTimer.singleShot(0, lambda: self.update_from_zip(got[0]) if own else self.install_zips(got))

    def install_zips(self, paths=(), ready=False):
        from .workflow import InstallDialog
        InstallDialog(self, paths, ready=ready).exec()

    def install_all_saved(self):
        """Every saved download that has files some item is missing, ticked in the install window."""
        self.stop_saved_look()
        packs = saved.for_all(missing.paths_to_get(self.index))
        if packs:
            self.install_zips(packs, ready=True)
        else:
            QMessageBox.information(self, APP_NAME, "None of your saved downloads has files that your items are missing.")

    def show_saved_downloads(self):
        from .workflow import SavedDialog
        SavedDialog(self).exec()

    def undo_last_install(self):
        """The newest of: an installed download, or files that were put in their place."""
        from .. import zipinstall
        from .workflow import InstallDialog
        done, copies = zipinstall.installs(), placing.last()
        if done and (not copies or done[0]["time"] > copies["at"]):
            dlg = InstallDialog(self, look=False)
            dlg.tabs.setCurrentIndex(1)
            dlg.history.setCurrentItem(dlg.history.topLevelItem(0))
            dlg.exec()
        else:
            self.undo_placing()

    def after_install(self, records):
        """Read the libraries that got new files. What is on screen stays as it is."""
        libs = {}
        for rec in records:
            lib = self.index.library_for_path(rec["root"])
            lib_id = lib["id"] if lib is not None else self.index.add_library(
                rec["root"], kind="daz" if rec.get("kind") == "daz" else "general")
            files = [f[0] for f in rec.get("created", []) + rec.get("replaced", [])]
            libs.setdefault(lib_id, set()).update(
                os.path.dirname(os.path.join(rec["root"], *f.split("/"))) for f in files)
            self._note_new(os.path.join(rec["root"], *f.split("/")) for f in files)
        self._recheck_flagged()          # now, without waiting for the scan

        for lib_id, folders in libs.items():
            if self.watcher and self.watcher.has_changes(lib_id):     # it saw these files arrive: one scan is enough
                seen = self.watcher.take_folders(lib_id)
                self.watcher.take_samples(lib_id)
                folders = None if seen is None else folders | seen
            self.rescan(only=lib_id, quick=folders)

    def show_scene_use(self, paths=()):
        from .workflow import SceneDialog
        SceneDialog(self, paths).exec()

    def show_owned(self):
        from .workflow import OwnedDialog
        clip = (QApplication.clipboard().text() or "").strip()
        OwnedDialog(self, clip if clip.lower().startswith(("http://", "https://")) and len(clip) < 5000 else "").exec()

    def show_backups(self):
        from .workflow import BackupDialog
        BackupDialog(self).exec()

    def _auto_backup(self):
        from .. import backup
        if self.scan_worker and self.scan_worker.isRunning():
            return                      # the next hourly look does it
        try:
            with applog.timed("backup of tags and collections"):
                path = backup.automatic(self.index)
            if path:
                applog.log("backup made: " + os.path.basename(path))
        except Exception as exc:
            applog.log("backup failed: %s" % exc)

    # scenes: read in the background, so an item can say which scenes use it
    def scene_folders(self) -> list[str]:
        return [f for f in self.settings.get("scene_folders") or [] if os.path.isdir(f)]

    def read_scenes(self, then=None):
        if self.scan_worker and self.scan_worker.isRunning():
            return False                # started again when the scan is done
        if self.scene_worker is not None and self.scene_worker.isRunning():
            return False
        self.scene_worker = w = SceneWorker(self.scene_folders())
        w.finished.connect(lambda: self._scenes_read(w, then))
        w.start()
        return True

    def _scenes_read(self, w, then):
        if w.result.get("read") or w.result.get("forgotten"):
            applog.log("scenes: %(scenes)d known, %(read)d read, %(failed)d failed" % w.result)
        if then:
            then()

    def show_never_used(self):
        from .workflow import NeverUsedDialog
        NeverUsedDialog(self).exec()

    # new zips in the Downloads folder
    def downloads_folder(self) -> str:
        from .. import zipinstall
        return zipinstall.downloads_folder(self.settings)

    def _toggle_downloads(self, on: bool):
        self.settings["watch_downloads"] = bool(on)
        config.save(self.settings)
        if on:
            self.look_in_downloads()
        else:
            self._new_zips = []
            self._show_new_zips()

    def look_in_downloads(self):
        if not self.settings.get("watch_downloads", True) or not os.path.isdir(self.downloads_folder()):
            return
        w = self.downloads_worker
        if (w is not None and w.isRunning()) or (self.scan_worker and self.scan_worker.isRunning()):
            return
        import time as _t
        if not self.settings.get("downloads_seen"):       # the first time: only what came in lately
            self.settings["downloads_seen"] = _t.time() - 7 * 86400
            config.save(self.settings)
        roots = self.daz_library_roots()
        if not roots:
            return
        self.downloads_worker = w = DownloadsWorker(self.downloads_folder(), roots, self.settings["downloads_seen"],
                                                    self.settings.get("downloads_dir") or "")
        w.found.connect(self._zips_found)
        w.start()

    def _zips_found(self, paths, fills=0):
        self._new_zips = paths if self.settings.get("watch_downloads", True) else []
        self._zips_fill = fills
        self._show_new_zips()

    def _show_new_zips(self):
        n = len(self._new_zips)
        self.zip_label.setText('<a style="color:#f0a050" href="zips">%s new download%s to install</a>' % (
            _n(n), "" if n == 1 else "s") + (
                " (%s missing file%s)" % (_n(self._zips_fill), "" if self._zips_fill == 1 else "s")
                if self._zips_fill else "") if n else "")
        self.zip_label.setToolTip("\n".join(os.path.basename(p) for p in self._new_zips[:15]))

    def _zip_link(self, _href):
        import time as _t
        paths, self._new_zips = self._new_zips, []
        self.settings["downloads_seen"] = _t.time()       # shown once; the zips stay in File > Install
        config.save(self.settings)
        self._show_new_zips()
        self.install_zips(paths)

    def to_asset_browser(self, rows=None):
        """The given items, or every material, model and HDRI in the library."""
        from .. import blenderassets
        from .workflow import BlenderAssetsDialog
        if rows is None:
            rows = self.index.search(types=list(blenderassets.TYPES), hide_copies=True)
        rows = [r for r in rows if r.type in blenderassets.TYPES]
        exe = render.find_blender(self.settings.get("blender_exe", ""))
        if not rows:
            QMessageBox.information(self, APP_NAME, "There are no materials, models or HDRIs here. DAZ items go to "
                                    "Blender with Send to Blender.")
        elif not exe:
            QMessageBox.information(self, APP_NAME, "Set the path to blender.exe in Settings > Blender first.")
        else:
            BlenderAssetsDialog(self, rows, exe, resource_dir()).exec()

    def export_catalog(self):
        from .workflow import CatalogDialog
        CatalogDialog(self).exec()

    def user_data_changed(self):
        self.model.invalidate()
        self._schedule_daz_index()
        self.reload_sidebar()
        self.refresh()

    # ------------------------------------------------------------ 0.5 tools
    def rate_rows(self, rows, n: int):
        if not rows:
            return
        ids = self._ids_of(rows)
        self._remember("rating", ids)
        self.index.set_rating(ids, n)
        self.statusBar().showMessage("Rated %s item%s %s" % (_n(len(ids)), "" if len(ids) == 1 else "s", stars(n) or "0"), 3000)
        self._schedule_daz_index()
        self._marks_changed(ids, "rating")

    def _add_rating_keys(self):
        """Keys 0-5 rate the selected tiles while the grid has focus."""
        self.rating_actions = []
        for n in range(6):
            a = QAction("Rate %d" % n, self.view)
            a.setShortcut(QKeySequence(str(n)))
            a.setShortcutContext(Qt.WidgetShortcut)
            a.triggered.connect(lambda _=False, n=n: self.rate_rows(self._chosen(), n))
            self.view.addAction(a)
            self.rating_actions.append(a)

    def show_shortcuts(self):
        rows = [("Ctrl+Z", "Undo the last rating, tag, mark, move, new name or removal from your view"),
                ("Ctrl+F", "Search your library"), ("Esc", "Clear the search"),
                ("Ctrl+I", "Install downloaded zips (or drop them on the window)"),
                ("Ctrl+Shift+O", "Do I already own this? (copy a store link first)"),
                ("Ctrl+L", "Show the selected item in the list"), ("Alt+Left", "Back to the item before"),
                ("Space", "Quick look: big preview (arrows step, Space/Esc close)"),
                ("Enter / double-click", "Open the page of an item with its colors, materials and poses. On that page, and for "
                 "anything without a page: send it to the app picked under 'Drag to' (DAZ content always goes to DAZ)"),
                ("0 - 5", "Rate the selected items"), ("F", "Favorite / unfavorite"),
                ("O", "Add the selected DAZ items to the outfit bar"),
                ("Ctrl+A", "Select everything shown"),
                ("Drag a tile", "Drop onto Blender or the DAZ window"),
                ("Shift + drag", "Drag the raw files instead")]
        QMessageBox.information(self, "Keyboard shortcuts", "<table cellpadding=4>%s</table>" % "".join(
            "<tr><td><b>%s</b></td><td>%s</td></tr>" % (html.escape(k), html.escape(v)) for k, v in rows))

    def add_to_outfit(self):
        rows = self._chosen()
        if len(rows) > outfit.MOST:
            self.statusBar().showMessage("An outfit holds up to %d items" % outfit.MOST, 6000)
        elif rows:
            self.outfit.add(rows)

    def _toggle_fav_selected(self):
        ids = self._ids_of(self._chosen())
        if ids:
            marks = self.index.stars_of(ids)
            self._set_fav_rows(LazyRows(self.index, ids), not all(marks.get(i, (False,))[0] for i in ids))

    def quick_look(self):
        """Space: a big preview of the current tile; arrows step through, Space/Esc close."""
        ix = self.view.currentIndex()
        if not ix.isValid():
            return
        if getattr(self, "_ql", None) is None:
            self._ql = QuickLook(self)
        self._ql.show_row(self.model.rows[ix.row()])

    def _run_tool(self, dlg):
        dlg.exec()
        if getattr(dlg, "removed", None):
            self.rescan()

    def bulk_tag(self):
        rows = self.selected_rows()
        if not rows:
            QMessageBox.information(self, APP_NAME, "Select some assets first.")
            return
        dlg = BulkTagDialog(self.index, rows, self)
        if dlg.exec():
            self._remember("tags and rating", [r.id for r in rows])
            n = dlg.apply()
            self.statusBar().showMessage("Tagged %d asset(s)" % n, 4000)
            self.model.invalidate([r.id for r in rows])
            self._schedule_daz_index()
            self.refresh()

    def auto_tag(self):
        rows = self.selected_rows()
        if not rows:
            if QMessageBox.question(self, APP_NAME, "Nothing selected. Auto-tag every asset shown "
                                    "(%d)?" % self.model.rowCount()) != QMessageBox.Yes:
                return
            rows = list(self.model.rows)
        dlg = AutoTagDialog(self.index, rows, self.settings, self)
        before = self.index.user_state([r.id for r in rows])
        dlg.exec()
        if dlg.changed:
            self._remember("auto-tag", [r.id for r in rows], before)
            self.model.invalidate([r.id for r in rows])
            self._schedule_daz_index()
            self.refresh()

    def missing_textures(self, rows=None):
        rows = rows if isinstance(rows, list) else None
        MissingTexturesDialog(self.index, self.daz_library_roots(), self.settings, rows, self).exec()

    def daz_report(self):
        roots = [l["path"] for l in self.index.libraries()
                 if os.path.isdir(l["path"]) and (l["kind"] == "daz" or self.index.conn.execute(
                     "SELECT 1 FROM assets WHERE library_id=? AND type='daz' LIMIT 1", (l["id"],)).fetchone())]
        if not roots:
            QMessageBox.information(self, APP_NAME, "No DAZ libraries yet. Use File > Find DAZ content libraries.")
            return
        from PySide6.QtWidgets import QTextBrowser
        dlg = QDialog(self)
        dlg.setWindowTitle("DAZ library report")
        dlg.resize(760, 640)
        lay = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.setPlainText("Checking %d DAZ libraries..." % len(roots))
        view.setStyleSheet("font-family: Consolas, monospace")
        lay.addWidget(view)
        sig = _UpdateSignal()
        sig.found.connect(lambda text: view.setPlainText(text))
        dlg._sig = sig

        class J(QRunnable):
            def run(self_inner):
                from ..dazreport import report
                try:
                    text = report(roots)
                except Exception as exc:
                    text = "Report failed: %s" % exc
                try:
                    sig.found.emit(text)
                except RuntimeError:
                    pass
        QThreadPool.globalInstance().start(J())
        dlg.exec()

    def _open_home_file(self, rel):
        p = os.path.join(config.HOME, rel)
        if not os.path.exists(p):
            QMessageBox.information(self, APP_NAME, "%s doesn't exist yet.\nRun one of the AssetLoom "
                                    "scripts in DAZ Studio first (Self-Test writes the report)." % p)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    # folder watching
    def start_watching(self):
        if not self.settings.get("watch_folders", True) or self.watcher:
            return
        from ..watcher import LibraryWatcher
        w = LibraryWatcher(lambda lib_id: self._watch_sig.changed.emit(lib_id),
                           poll_network=bool(self.settings.get("watch_poll_network", True)))
        if not w.available:
            return
        counts = dict(self.index.conn.execute("SELECT library_id, COUNT(*) FROM assets GROUP BY library_id"))
        # a copy of another library is not watched: its main copy is
        n = w.start([(r["id"], r["path"], counts.get(r["id"], 0)) for r in self.index.libraries()
                     if not ("mirror_of" in r.keys() and r["mirror_of"])])
        self.watcher = w
        msg = "Watching %d library folders for new files" % n
        if w.skipped:
            msg += " (%d big network folder%s: press Rescan after adding files there)" % (
                len(w.skipped), "" if len(w.skipped) == 1 else "s")
        self.statusBar().showMessage(msg, 6000)

    def stop_watching(self):
        if self.watcher:
            self.watcher.stop()
            self.watcher = None

    def restart_watching(self):
        self.stop_watching()
        self.start_watching()

    def _toggle_watch(self, on):
        self.settings["watch_folders"] = on
        config.save(self.settings)
        self.start_watching() if on else self.stop_watching()

    WATCH_MUTE = (600, 3600, 6 * 3600, 24 * 3600)

    def _watch_result(self, diffs: dict):
        """A rescan started by "files changed" that finds nothing new was a false alarm
        (something only read the files, or wrote and removed a temp file). Each one in a
        row makes AssetLoom ignore that folder's changes for longer, so it can never
        rescan in a loop. The Rescan button always works."""
        import time as _t
        for lib_id in list(self._watch_scans):
            if lib_id not in diffs:
                continue
            self._watch_scans.discard(lib_id)
            if diffs[lib_id]:
                self._watch_fruitless.pop(lib_id, None)
                continue
            n = self._watch_fruitless[lib_id] = self._watch_fruitless.get(lib_id, 0) + 1
            pause = self.WATCH_MUTE[min(n, len(self.WATCH_MUTE)) - 1]
            if getattr(self, "_scan_took", 60) < 10:      # a quick look costs little: be back sooner
                pause = min(pause, 60 * n)
            self._watch_mute[lib_id] = _t.time() + pause
            applog.log("library %s: rescan found nothing new (%d in a row), next look at its changes in %d min"
                       % (lib_id, n, pause // 60))

    def _library_changed(self, lib_id):
        import time as _t
        if self.watcher and not self.watcher.has_changes(lib_id):
            return                      # a scan that was started since then has looked at it
        what = self.watcher.take_samples(lib_id) if self.watcher else []
        left = self._watch_mute.get(lib_id, 0) - _t.time()
        if left > 0:
            # not now, but not forgotten: look once when the pause is over
            if lib_id not in self._watch_deferred:
                self._watch_deferred.add(lib_id)
                QTimer.singleShot(int(left * 1000) + 1000,
                                  lambda: (self._watch_deferred.discard(lib_id), self._library_changed(lib_id)))
            return
        if what:
            applog.log("files changed in library %s: %s" % (lib_id, "; ".join(what)))
        # never rescan back to back: wait at least five times as long as the last scan took
        wait = max(30.0, 5 * getattr(self, "_scan_took", 0.0)) - (_t.time() - getattr(self, "_scan_ended", 0.0))
        if wait > 0 or (self.scan_worker and self.scan_worker.isRunning()):
            later = getattr(self, "_changed_later", None)
            if later is None:
                later = self._changed_later = set()
            if lib_id not in later:
                later.add(lib_id)
                QTimer.singleShot(int(max(wait, 5.0) * 1000),
                                  lambda: (later.discard(lib_id), self._library_changed(lib_id)))
            return
        self.statusBar().showMessage("Files changed, updating library...", 3000)
        self._watch_scans.add(lib_id)
        self.rescan(lib_id, quick=self.watcher.take_folders(lib_id) if self.watcher else None)

    # a new version put in AssetLoom's folder while it runs
    RESTART_AFTER = 2       # minutes without use
    LEFT_OPEN = 15          # minutes after which a window nobody uses no longer keeps the new version waiting

    def _with_restart_bar(self, page):
        self.restart_wanted, self._new_version, self._idle_minutes = "", "", 0
        self.restart_bar = QFrame()
        self.restart_bar.setStyleSheet("QFrame{background:#2d4a63} QLabel{color:#fff}")
        row = QHBoxLayout(self.restart_bar)
        row.setContentsMargins(12, 6, 12, 6)
        self.restart_text = QLabel("")
        row.addWidget(self.restart_text, 1)
        self.restart_auto = QCheckBox("Do this by itself when I'm not using AssetLoom")
        self.restart_auto.setStyleSheet("color:#fff")
        self.restart_auto.setChecked(bool(self.settings.get("restart_when_idle")))
        self.restart_auto.toggled.connect(self._toggle_restart_auto)
        row.addWidget(self.restart_auto)
        self.b_restart = QPushButton("Restart now")
        self.b_restart.clicked.connect(lambda: self.restart_for_update())
        row.addWidget(self.b_restart)
        later = QPushButton("Later")
        later.clicked.connect(self.restart_bar.hide)
        row.addWidget(later)
        self.restart_bar.hide()
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.restart_bar)
        lay.addWidget(page, 1)
        self._restart_timer = QTimer(self)
        self._restart_timer.setInterval(60000)
        self._restart_timer.timeout.connect(self._look_for_new_version)
        self._restart_timer.start()
        return box

    def _toggle_restart_auto(self, on: bool):
        self.settings["restart_when_idle"] = bool(on)
        config.save(self.settings)

    def _look_for_new_version(self):
        from .. import codehistory, updates
        from .tidy import in_use
        applog.alive()
        codehistory.look()
        used = in_use(QApplication.applicationState() == Qt.ApplicationActive)
        self._idle_minutes = 0 if used else self._idle_minutes + 1
        if used:
            self.stop_saved_look()               # it goes on when nobody uses AssetLoom
        new = updates.version_on_disk()
        if not new:
            if self._idle_minutes >= self.RESTART_AFTER:
                self.look_in_saved()
            return
        if new != self._new_version:          # shown once for each version, "Later" hides it
            self._new_version = new
            self.restart_text.setText("AssetLoom %s is ready. You are still using %s." % (new, __version__))
            self.restart_bar.show()
            applog.log("version %s is in the folder, waiting for a restart" % new)
        if not self.settings.get("restart_when_idle"):
            return
        why = "it is being used" if self._idle_minutes < self.RESTART_AFTER else \
            self.busy_with(left_open=self._idle_minutes >= self.LEFT_OPEN)
        if not why:
            why = self._close_windows()
        if not why:
            self.restart_for_update()
        elif why != getattr(self, "_restart_waits", ""):   # once for each reason
            applog.log("restart waits: " + why)
        self._restart_waits = why

    def _close_windows(self) -> str:
        for d in self.findChildren(QDialog):
            d.close()                                      # each remembers its things when it is closed
        return self.busy_with()                            # one that didn't close has its reasons

    # the user's own version from a zip (see zipupdate.py)
    def update_from_zip(self, path=""):
        from .zipupdate import ZipUpdateDialog
        ZipUpdateDialog(self, path).exec()

    def restart_when_free(self, version: str):
        """The user has just put ``version`` in place: start it now, or as soon as nothing would be interrupted."""
        self._new_version = version              # _look_for_new_version has nothing to add to the bar
        why = self.busy_with(left_open=True) or self._close_windows()
        if not why:
            self.restart_for_update()
            if self.restart_wanted:
                return
        self.restart_text.setText("AssetLoom %s is in place. It starts when AssetLoom is no longer busy with %s." % (
            version, why) if why else "AssetLoom %s is in place and starts next time." % version)
        self.restart_bar.show()
        if why:
            applog.log("restart waits: " + why)
            QTimer.singleShot(3000, lambda: self.restart_bar.isHidden() or self.restart_when_free(version))

    def _tell_own_version(self):
        from .. import zipupdate
        got = zipupdate.just_installed()
        if got:
            applog.log("own zip: %s started" % __version__)
            self.statusBar().showMessage("Your changes from %s are in. This is AssetLoom %s." % (
                os.path.basename(got["zip"]), __version__), 20000)

    def look_in_saved(self):
        """Nobody uses AssetLoom: read what is new in the downloads the user keeps, so that a missing item can name
        the zip that has its files."""
        dirs = [] if self.saved_task and self.saved_task.running else saved.due(self.settings)
        if not dirs or self.busy_with(left_open=True):
            return
        from .tools import _Task
        from .workflow import wanted_names
        wanted = self.missing_file_paths()
        self.saved_task = t = _Task(lambda task: saved.look(dirs, wanted, lambda: task.stop, wanted_names))
        t.setAutoDelete(False)
        t.sig.done.connect(self._saved_looked)
        QThreadPool.globalInstance().start(t)

    def _saved_looked(self, got):
        if isinstance(got, Exception):
            applog.log("saved downloads: %s" % got)
            got = {"dirs": saved.folders(self.settings), "rev": saved.LOOK_REV, "next": time.time() + 3600, "have": 0}
        elif got["away"]:
            applog.log("saved downloads: can't reach %s" % ", ".join(got["away"]))
        n = got["have"]
        seen = (self.settings.get("saved_looked") or {}).get("have", 0)
        self.settings["saved_looked"] = {k: got[k] for k in ("dirs", "rev", "next", "have")}
        config.save(self.settings)
        if n > seen:
            self.saved_label.setText('<a style="color:#7c7" href="saved">Your saved downloads have %s missing file%s</a>' % (
                _n(n), "" if n == 1 else "s"))
            self.saved_label.show()

    def stop_saved_look(self):
        if self.saved_task:
            self.saved_task.stop = True

    def busy_with(self, left_open=False) -> str:
        """What a restart would interrupt, or ''. Background checks don't count: they go on afterwards.
        ``left_open``: neither do open windows that are not working on anything and don't ask something."""
        from .tidy import _working
        for w, what in ((self.scan_worker, "a library scan"), (self.render_worker, "rendering pictures"),
                        (self.fix_worker, "fixing pictures"), (getattr(self, "place_worker", None), "copying files")):
            if w is not None and w.isRunning():
                return what
        if self._files_busy:
            return "copying, moving or deleting files"
        if self._syncing:
            return "a sync"
        if bridge.sending("daz") or bridge.sending("blender"):
            return "a send to DAZ Studio or Blender"
        if any(getattr(p.dlg, "fitting", None) is not None for p in (self.studio, self.tailor)):
            return "clothing that is being converted for another figure"
        if self.studio.unsaved():
            return "a design that is not saved yet"
        if self.tailor.unsaved():
            return "clothing with a new shape that is not saved yet"
        if self.upgrade.unsaved():
            return "an item that is being upgraded"
        if self.animation.unsaved():
            return "an animation that is not saved yet"
        for x in QApplication.topLevelWidgets():
            if isinstance(x, QDialog) and x.isVisible() and (not left_open or x.isModal() or _working(x) or any(
                    t.document().isModified() for t in x.findChildren(QPlainTextEdit))):      # something is typed in
                return "an open window (%s)" % (x.windowTitle() or type(x).__name__)
        return ""

    def restart_for_update(self):
        if not self.animation.may_leave():
            return
        what = self.busy_with()
        if what and QMessageBox.question(
                self, APP_NAME, "AssetLoom is still busy with %s. Restart anyway?" % what) != QMessageBox.Yes:
            return
        self.restart_wanted = "minimized" if self.isMinimized() else "yes"
        self.close()
        if self.restart_wanted:
            QApplication.quit()

    # updates
    def check_updates(self, quiet=True):
        repo = self.settings.get("update_repo", "")
        if not repo:
            if not quiet:
                QMessageBox.information(self, APP_NAME, "Set the GitHub repository (owner/name) in "
                                        "Settings > AI and updates to check for new versions.")
            return
        from .. import updates
        sig = self._update_sig

        class J(QRunnable):
            def run(self_inner):
                try:
                    rel = updates.latest_release(repo)
                    newer = rel if rel and updates.is_newer(rel["version"]) else None
                    sig.found.emit((newer, quiet, rel is not None))
                except RuntimeError:
                    pass
        QThreadPool.globalInstance().start(J())

    def _update_found(self, res):
        rel, quiet, reached = res
        if not rel:
            if not quiet:
                QMessageBox.information(self, APP_NAME, (
                    "You have the latest version (%s)." % __version__) if reached else (
                    "Couldn't reach GitHub releases for %s.\nA private repository needs a "
                    "GITHUB_TOKEN environment variable; or there are no releases yet." %
                    self.settings.get("update_repo", "")))
            return
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setText("AssetLoom %s is available (you have %s)." % (rel["version"], __version__))
        box.setDetailedText(rel.get("notes") or "")
        dl = box.addButton("Open download page", QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is dl:
            QDesktopServices.openUrl(QUrl(rel.get("installer") or rel["url"]))

    def _update_status(self):
        if (self.scan_worker and self.scan_worker.isRunning()) or \
                (self.render_worker and self.render_worker.isRunning()):
            return
        msg = "%s asset%s shown" % (_n(self.model.rowCount()), "" if self.model.rowCount() == 1 else "s")
        if self.settings.get("hide_copies", True):
            n = getattr(self, "_copy_count", None)
            if n is None:
                n = self._copy_count = self.index.copy_count()
            if n:
                msg += "   |   %s duplicate copies hidden (Tools > Library folders to show)" % _n(n)
        if self.sort_combo.currentData() == "memory":
            n = gpumem.left(self.index)
            if n:
                msg += "   |   still measuring in the background: %s items to go" % _n(n)
        pb, pd = bridge.pending("blender"), bridge.pending("daz")
        if (pb or pd) and not self._sent:
            msg += "   |   waiting in queue: Blender %d, DAZ %d" % (pb, pd)
        if not self.statusBar().currentMessage().startswith(STATUS_STICKY):
            self.statusBar().showMessage(msg)

    def closeEvent(self, e):
        if self._files_busy:                    # half a folder would be left behind
            QMessageBox.information(self, APP_NAME, "AssetLoom is still busy: %s\n\nClose it when that is done."
                                    % self._files_busy)
            self.restart_wanted = ""
            e.ignore()
            return
        if not self.restart_wanted and not (self.studio.may_leave() and self.tailor.may_leave() and
                                               self.upgrade.may_leave() and self.animation.may_leave()):
            e.ignore()
            return
        self.studio.close_design()
        self.tailor.close_design()
        self.upgrade.close_design()
        self.animation.close_session()
        self._cancel_detail_reads()
        self._settings_saved = None
        self._keep_view()
        self.view_timer.stop()
        self.stop_saved_look()
        if self.watcher:
            self.watcher.stop()
        self.brave_timer.stop()
        if self.brave is not None:
            self.brave.stop()
            self.brave = None
        for w in [getattr(self, "missing_worker", None), getattr(self, "loads_worker", None), self.looks_worker,
                  getattr(self, "place_worker", None), self.scene_worker, getattr(self, "formula_worker", None),
                  self.downloads_worker, self.remove_worker] + list(getattr(self, "_miss_jobs", {}).values()):
            if w and w.isRunning():
                w.stop()
                w.wait(2000)
        for w in (self.scan_worker, self.analyze_worker):
            if w and w.isRunning():
                w.stop()
                w.wait(10000)
        if self.render_worker and self.render_worker.isRunning():
            self.render_worker._stop = True
            self.render_worker.wait(3000)
        if self.fix_worker and self.fix_worker.isRunning():
            self.fix_worker._stop = True
            self.fix_worker.wait(5000)
        super().closeEvent(e)
