"""AssetLoom main window (PySide6)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import zipfile

from PySide6.QtCore import (QAbstractListModel, QMimeData, QModelIndex, QObject, QRunnable,
                            QSize, Qt, QThread, QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListView, QListWidget, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSlider, QSplitter, QStyle, QTabWidget,
                               QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .. import APP_NAME, __version__, bridge, config, fileops, render, services, sync, thumbs
from ..db import DufCache, Index, Row
from ..query import parse as parse_query
from ..scanner import is_network_path, scan_root
from .dialogs import (CreateModelDialog, CreateTextureDialog, MCPDialog, SearchHelpDialog,
                      SettingsDialog)
from .viewer import ViewerPanel

TYPE_LABELS = {"material": "Materials", "model": "Models", "hdri": "HDRIs",
               "daz": "DAZ Studio", "poser": "Poser"}
BLENDER_TYPES = {"material", "model", "hdri"}
DAZ_TYPES = {"daz", "poser", "model", "material"}
ASSET_MIME = "application/x-assetloom-ids"
STATUS_STICKY = ("Sent", "Cloud", "Team", "Rendered", "Moved", "Published", "Exported", "Copied",
                 "Added", "Building", "Search", "Created", "Indexed")


def resource_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return base
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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

    def __init__(self, lib_rows, include_dsf: bool):
        super().__init__()
        self.libs = [(r["id"], r["path"]) for r in lib_rows]
        self.include_dsf = include_dsf
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        idx = Index(config.DB_PATH)   # own connection for this thread
        cache = DufCache(idx)
        for lib_id, path in self.libs:
            if self._stop:
                break
            if not os.path.isdir(path):
                self.progress.emit("Missing folder: " + path)
                continue
            assets = scan_root(path, self.include_dsf, progress=self.progress.emit,
                               cancelled=lambda: self._stop, duf_reader=cache)
            if self._stop:
                break
            cache.flush()
            n = idx.replace_library_assets(lib_id, assets)
            self.library_done.emit(lib_id, n)
        idx.conn.close()


class AnalyzeWorker(QThread):
    """After a scan: pre-build thumbnails (cached locally, so network libraries browse
    fast) and record each asset's dominant colour for color: searches."""
    progress = Signal(int, int)

    def __init__(self):
        super().__init__()
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        idx = Index(config.DB_PATH)
        todo = [r for r in idx.search(limit=10 ** 7) if not idx.has_color(r.id)]
        for i, r in enumerate(todo):
            if self._stop:
                break
            try:
                p = thumbs.make_thumbnail(r, config.THUMB_DIR, 256)
                c = thumbs.dominant_color(p)
                if c:
                    idx.set_color(r.id, c)
            except Exception:
                pass
            if i % 20 == 0:
                self.progress.emit(i, len(todo))
        idx.conn.close()


class RenderWorker(QThread):
    line = Signal(str)

    def __init__(self, rows, blender, size, engine):
        super().__init__()
        self.rows, self.blender, self.size, self.engine = rows, blender, size, engine
        self.result = {}
        self._stop = False

    def run(self):
        self.result = render.render(self.rows, self.blender, resource_dir(), self.size, self.engine,
                                    on_line=self.line.emit, cancelled=lambda: self._stop)


class _ThumbSignals(QObject):
    done = Signal(str, str)   # asset id, thumbnail path


class ThumbJob(QRunnable):
    def __init__(self, row: Row, size: int, signals: _ThumbSignals):
        super().__init__()
        self.row, self.size, self.signals = row, size, signals

    def run(self):
        try:
            p = thumbs.make_thumbnail(self.row, config.THUMB_DIR, self.size)
        except Exception:
            p = ""
        self.signals.done.emit(self.row.id, p)


# ---------------------------------------------------------------- model
class AssetModel(QAbstractListModel):
    THUMB_RES = 256

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[Row] = []
        self.pos: dict[str, int] = {}
        self.icons: dict[str, QIcon] = {}
        self.requested: set[str] = set()
        self.pool = QThreadPool.globalInstance()
        self.signals = _ThumbSignals()
        self.signals.done.connect(self._thumb_ready)
        blank = QPixmap(self.THUMB_RES, self.THUMB_RES)
        blank.fill(QColor(45, 45, 45))
        self.blank = QIcon(blank)

    def set_rows(self, rows: list[Row]):
        self.beginResetModel()
        self.rows = rows
        self.pos = {r.id: i for i, r in enumerate(rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        if role == Qt.DisplayRole:
            return ("\u2605 " if r.favorite else "") + r.name
        if role == Qt.DecorationRole:
            icon = self.icons.get(r.id)
            if icon is None:
                if r.id not in self.requested:
                    self.requested.add(r.id)
                    self.pool.start(ThumbJob(r, self.THUMB_RES, self.signals))
                return self.blank
            return icon
        if role == Qt.ToolTipRole:
            sub = (" / " + r.subtype) if r.subtype else ""
            tags = ("\nTags: " + r.tags) if r.tags else ""
            return "%s\n%s%s  %s\n%s%s" % (r.name, TYPE_LABELS.get(r.type, r.type), sub,
                                           human_size(r.size), r.dir, tags)
        if role == Qt.UserRole:
            return r
        return None

    def _thumb_ready(self, asset_id: str, path: str):
        if path:
            pm = QPixmap(path)
            icon = QIcon(pm)
            icon.addPixmap(pm, QIcon.Selected)    # no blue/orange tint on selected tiles
            self.icons[asset_id] = icon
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
        md = QMimeData()
        urls, ids = [], []
        for ix in indexes:
            r = self.rows[ix.row()]
            ids.append(r.id)
            paths = list(r.maps.values()) if r.type == "material" else [r.primary_path]
            urls += [QUrl.fromLocalFile(p) for p in paths]
        md.setUrls(urls)
        md.setData(ASSET_MIME, "\n".join(ids).encode())
        return md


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


# ---------------------------------------------------------------- window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        config.ensure_dirs()
        self.settings = config.load()
        self.index = Index(config.DB_PATH)
        self.scan_worker: ScanWorker | None = None
        self.analyze_worker: AnalyzeWorker | None = None
        self.render_worker: RenderWorker | None = None
        self.online_win = None
        self.filter = self._blank_filter()
        self.current: Row | None = None
        self.pending_after_scan = []
        self.scan_queue: set[int] = set()

        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.resize(1500, 900)
        self._build_menu()
        self._build_toolbar()
        self._build_body()
        self.statusBar().showMessage("Ready")

        self.search_timer = QTimer(self, singleShot=True, interval=180)
        self.search_timer.timeout.connect(self.refresh)
        self.queue_timer = QTimer(self, interval=2000)
        self.queue_timer.timeout.connect(self._update_status)
        self.queue_timer.start()
        self.sync_timer = QTimer(self, interval=10 * 60 * 1000)
        self.sync_timer.timeout.connect(lambda: self.settings.get("auto_sync") and self.sync_now(quiet=True))
        self.sync_timer.start()

        self._ensure_special_libraries()
        self.reload_sidebar()
        self.refresh()
        special = {os.path.normcase(self.settings.get(k) or "") for k in ("created_dir", "downloads_dir")}
        if not [l for l in self.index.libraries() if os.path.normcase(l["path"]) not in special]:
            QTimer.singleShot(300, self.first_run)
        elif self.settings.get("auto_sync"):
            QTimer.singleShot(1500, lambda: self.sync_now(quiet=True))

    @staticmethod
    def _blank_filter():
        return {"types": [], "subtype": None, "library_id": None, "favorites": False,
                "collection_id": None, "dir_prefix": None}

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
        self._act(m, "Import asset pack (.alpack)...", self.import_pack)
        self._act(m, "Settings...", self.open_settings, QKeySequence("Ctrl+,"))
        m.addSeparator()
        self._act(m, "Quit", self.close, QKeySequence.Quit)
        c = self.menuBar().addMenu("&Create")
        self._act(c, "PBR texture (from photo or procedural)...", self.create_texture,
                  QKeySequence("Ctrl+T"))
        self._act(c, "Model (primitive, relief, image card)...", self.create_model,
                  QKeySequence("Ctrl+M"))
        o = self.menuBar().addMenu("&Online")
        self._act(o, "Browse Poly Haven / ambientCG / Poliigon...", self.open_online,
                  QKeySequence("Ctrl+L"))
        t = self.menuBar().addMenu("&Tools")
        self._act(t, "Render thumbnails for selection (Blender)", self.render_selected,
                  QKeySequence("Ctrl+R"))
        self._act(t, "Render thumbnails for all models and materials", self.render_all)
        t.addSeparator()
        self._act(t, "Sync now (cloud and team)", lambda: self.sync_now(quiet=False))
        self._act(t, "Set up team folder...", self.setup_team)
        t.addSeparator()
        self._act(t, "Connect AI assistants (MCP)...", lambda: MCPDialog(resource_dir(), self).exec())
        self._act(t, "Save Blender add-on (.zip)...", self.export_blender_addon)
        self._act(t, "Save DAZ Studio scripts...", self.export_daz_scripts)
        self._act(t, "Open job queue folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(config.QUEUE_DIR)))
        self._act(t, "Clear thumbnail cache", self.clear_thumbs)
        self.dsf_action = QAction("Show DAZ .dsf support files", self, checkable=True,
                                  checked=bool(self.settings.get("include_dsf")))
        self.dsf_action.toggled.connect(self._toggle_dsf)
        t.addAction(self.dsf_action)
        h = self.menuBar().addMenu("&Help")
        self._act(h, "Pro Search syntax", lambda: SearchHelpDialog(self).show())
        self._act(h, "How to connect Blender and DAZ", self.show_help)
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
        tb = QToolBar("Main", self)
        tb.setMovable(False)
        self.addToolBar(tb)
        add = QPushButton(self.style().standardIcon(QStyle.SP_DirOpenIcon), " Add folder")
        add.clicked.connect(lambda: self.add_library())
        tb.addWidget(add)
        self.rescan_btn = QPushButton(self.style().standardIcon(QStyle.SP_BrowserReload), " Rescan")
        self.rescan_btn.clicked.connect(lambda: self.rescan())
        tb.addWidget(self.rescan_btn)
        create = QToolButton()
        create.setText(" Create ")
        create.setPopupMode(QToolButton.InstantPopup)
        cm = QMenu(create)
        cm.addAction("PBR texture...", self.create_texture)
        cm.addAction("Model...", self.create_model)
        create.setMenu(cm)
        tb.addWidget(create)
        onl = QPushButton(" Online ")
        onl.clicked.connect(self.open_online)
        tb.addWidget(onl)
        tb.addSeparator()
        self.search = QLineEdit(placeholderText="Search...  try: oak type:material res:4k has:normal -dirty")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(380)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        tb.addWidget(self.search)
        star = QToolButton(text="\u2606")
        star.setToolTip("Save this search")
        star.clicked.connect(self.save_search)
        tb.addWidget(star)
        helpb = QToolButton(text="?")
        helpb.setToolTip("Pro Search syntax")
        helpb.clicked.connect(lambda: SearchHelpDialog(self).show())
        tb.addWidget(helpb)
        f = QAction(self)
        f.setShortcut(QKeySequence.Find)
        f.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(f)
        tb.addWidget(QLabel("  Ext "))
        self.ext_combo = QComboBox()
        self.ext_combo.currentIndexChanged.connect(self.refresh)
        tb.addWidget(self.ext_combo)
        tb.addWidget(QLabel("  Sort "))
        self.sort_combo = QComboBox()
        for key, label in (("name", "Name"), ("newest", "Newest"), ("size", "Size"),
                           ("type", "Type"), ("recent", "Recently used")):
            self.sort_combo.addItem(label, key)
        self.sort_combo.setCurrentIndex(max(0, self.sort_combo.findData(self.settings["sort"])))
        self.sort_combo.currentIndexChanged.connect(self.refresh)
        tb.addWidget(self.sort_combo)
        tb.addWidget(QLabel("  Size "))
        self.size_slider = QSlider(Qt.Horizontal, minimum=80, maximum=320,
                                   value=int(self.settings["thumb_size"]))
        self.size_slider.setFixedWidth(110)
        self.size_slider.valueChanged.connect(self._set_icon_size)
        tb.addWidget(self.size_slider)
        settings = QToolButton(text="\u2699")
        settings.setToolTip("Settings")
        settings.clicked.connect(self.open_settings)
        tb.addWidget(settings)

    def _build_body(self):
        split = QSplitter(self)
        self.tree = SideTree()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(220)
        self.tree.itemSelectionChanged.connect(self._sidebar_changed)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._sidebar_menu)
        self.tree.assets_dropped.connect(self._assets_dropped)
        split.addWidget(self.tree)
        self.model = AssetModel(self)
        self.view = QListView()
        self.view.setModel(self.model)
        self.view.setViewMode(QListView.IconMode)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setMovement(QListView.Static)
        self.view.setWordWrap(True)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setDragEnabled(True)
        self.view.setDragDropMode(QAbstractItemView.DragOnly)
        self.view.setLayoutMode(QListView.Batched)
        self.view.setBatchSize(200)
        self.view.selectionModel().currentChanged.connect(lambda cur, _p: self.show_details(cur))
        self.view.doubleClicked.connect(self._default_action)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._grid_menu)
        self._set_icon_size(self.size_slider.value())
        split.addWidget(self.view)
        split.addWidget(self._build_details())
        split.setSizes([240, 860, 380])
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)
        dl = QAction(self)
        dl.setShortcut(QKeySequence.Delete)
        dl.triggered.connect(self.delete_selected)
        self.view.addAction(dl)
        rn = QAction(self)
        rn.setShortcut(QKeySequence("F2"))
        rn.triggered.connect(self.rename_selected)
        self.view.addAction(rn)

    def _build_details(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(330)
        lay = QVBoxLayout(w)
        self.d_tabs = QTabWidget()
        self.d_preview = QLabel(alignment=Qt.AlignCenter)
        self.d_preview.setMinimumSize(320, 320)
        self.d_preview.setStyleSheet("background:#262626;border-radius:6px")
        self.d_tabs.addTab(self.d_preview, "Preview")
        self.viewer = ViewerPanel(convert_fn=self._convert_for_viewer)
        self.d_tabs.addTab(self.viewer, "3D view")
        self.d_tabs.currentChanged.connect(
            lambda i: i == 1 and self.current and self.viewer.show_row(self.current))
        self.d_tabs.setFixedHeight(390)
        lay.addWidget(self.d_tabs)
        self.d_name = QLabel(wordWrap=True)
        self.d_name.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(self.d_name)
        form = QFormLayout()
        self.d_type, self.d_size, self.d_res, self.d_formats, self.d_loc, self.d_src = (
            QLabel(wordWrap=True) for _ in range(6))
        self.d_loc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.d_src.setOpenExternalLinks(True)
        for label, wid in (("Type", self.d_type), ("Size", self.d_size), ("Resolution", self.d_res),
                           ("Formats", self.d_formats), ("Location", self.d_loc),
                           ("Source", self.d_src)):
            form.addRow(label, wid)
        self.d_tags = QLineEdit(placeholderText="tags, comma separated")
        self.d_tags.editingFinished.connect(self._save_tags)
        form.addRow("Tags", self.d_tags)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.d_fav = QCheckBox("Favorite")
        self.d_fav.toggled.connect(self._toggle_fav)
        row.addWidget(self.d_fav)
        self.b_light = QPushButton("Use as 3D lighting")
        self.b_light.setToolTip("Light the 3D viewer with this HDRI")
        self.b_light.clicked.connect(lambda: self.current and self.viewer.set_environment(
            self.current.primary_path))
        row.addWidget(self.b_light)
        lay.addLayout(row)
        btns = QHBoxLayout()
        self.b_blender = QPushButton("Send to Blender")
        self.b_blender.clicked.connect(lambda: self.send_selected("blender"))
        self.b_daz = QPushButton("Send to DAZ")
        self.b_daz.clicked.connect(lambda: self.send_selected("daz"))
        btns.addWidget(self.b_blender)
        btns.addWidget(self.b_daz)
        lay.addLayout(btns)
        btns2 = QHBoxLayout()
        self.b_open = QPushButton("Open with app")
        self.b_open.clicked.connect(lambda: self.current and bridge.open_with_system(
            self.current.primary_path))
        self.b_reveal = QPushButton("Show in folder")
        self.b_reveal.clicked.connect(lambda: self.current and bridge.reveal(self.current.primary_path))
        btns2.addWidget(self.b_open)
        btns2.addWidget(self.b_reveal)
        lay.addLayout(btns2)
        lay.addWidget(QLabel("Files"))
        self.d_files = QListWidget()
        self.d_files.itemDoubleClicked.connect(lambda it: bridge.reveal(it.data(Qt.UserRole)))
        lay.addWidget(self.d_files, 1)
        self.show_details(QModelIndex())
        return w

    # ------------------------------------------------------------ sidebar
    def reload_sidebar(self):
        sel = self.tree.selectedItems()
        keep = sel[0].data(0, Qt.UserRole) if sel else ("all", None)
        self.tree.blockSignals(True)
        self.tree.clear()
        counts = self.index.counts()
        total = sum(counts.values())
        lib = self._section("Library")
        QTreeWidgetItem(lib, ["All assets  (%d)" % total]).setData(0, Qt.UserRole, ("all", None))
        QTreeWidgetItem(lib, ["\u2605 Favorites"]).setData(0, Qt.UserRole, ("fav", None))
        QTreeWidgetItem(lib, ["Recently used"]).setData(0, Qt.UserRole, ("recent", None))
        for t, label in TYPE_LABELS.items():
            if not counts.get(t) and t == "poser":
                continue
            it = QTreeWidgetItem(lib, ["%s  (%d)" % (label, counts.get(t, 0))])
            it.setData(0, Qt.UserRole, ("type", t))
            if t in ("daz", "poser"):
                for sub, n in self.index.subtypes(t):
                    QTreeWidgetItem(it, ["%s  (%d)" % (sub, n)]).setData(0, Qt.UserRole, ("sub", (t, sub)))
        colls = self._section("Collections")
        for c in self.index.collections():
            it = QTreeWidgetItem(colls, ["%s  (%d)" % (c["name"], c["n"])])
            it.setData(0, Qt.UserRole, ("coll", c["id"]))
            it.setIcon(0, self._dot(c["color"]))
        QTreeWidgetItem(colls, ["+ New collection"]).setData(0, Qt.UserRole, ("newcoll", None))
        searches = self.index.saved_searches()
        ss = None
        if searches:
            ss = self._section("Saved searches")
            for s in searches:
                it = QTreeWidgetItem(ss, [s["name"]])
                it.setToolTip(0, s["query"])
                it.setData(0, Qt.UserRole, ("search", (s["id"], s["query"])))
        folders = self._section("Folders")
        dirs_by_lib: dict[int, set] = {}
        for lib_id, d in self.index.conn.execute("SELECT DISTINCT library_id, dir FROM assets"):
            dirs_by_lib.setdefault(lib_id, set()).add(d)
        for r in self.index.libraries():
            label = r["name"]
            if r["kind"] == "team":
                label = "\U0001F465 " + label
            elif is_network_path(r["path"]):
                label = "\U0001F310 " + label
            it = QTreeWidgetItem(folders, [label])
            it.setToolTip(0, r["path"])
            it.setData(0, Qt.UserRole, ("lib", r["id"]))
            it.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon))
            self._add_dir_nodes(it, r["path"], dirs_by_lib.get(r["id"], set()))
        for top in (lib, colls, folders, ss):
            if top is not None:
                self.tree.expandItem(top)
        self.tree.blockSignals(False)
        restored = False
        for it in self._iter_tree():
            if it.data(0, Qt.UserRole) == keep:
                self.tree.blockSignals(True)
                it.setSelected(True)
                self.tree.blockSignals(False)
                self.tree.scrollToItem(it)
                restored = True
                break
        if not restored:
            self.tree.blockSignals(True)
            lib.child(0).setSelected(True)
            self.tree.blockSignals(False)
            self.filter = self._blank_filter()
        cur = self.ext_combo.currentData()
        self.ext_combo.blockSignals(True)
        self.ext_combo.clear()
        self.ext_combo.addItem("Any", None)
        for e in self.index.extensions():
            self.ext_combo.addItem(e, e)
        self.ext_combo.setCurrentIndex(max(0, self.ext_combo.findData(cur)))
        self.ext_combo.blockSignals(False)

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

    def _add_dir_nodes(self, lib_item, root, dirs):
        """Folder tree of a library, built from the folders that hold assets."""
        nodes = {os.path.normcase(root): lib_item}
        for d in sorted(dirs, key=lambda x: x.lower()):
            try:
                rel = os.path.relpath(d, root)
            except ValueError:
                continue
            if rel == "." or rel.startswith(".."):
                continue
            parts = rel.replace("\\", "/").split("/")
            cur = root
            parent = lib_item
            for p in parts:
                cur = os.path.join(cur, p)
                key = os.path.normcase(cur)
                if key not in nodes:
                    node = QTreeWidgetItem(parent, [p])
                    node.setData(0, Qt.UserRole, ("dir", cur))
                    node.setToolTip(0, cur)
                    nodes[key] = node
                parent = nodes[key]

    def _sidebar_changed(self):
        items = self.tree.selectedItems()
        if not items:
            return
        kind, val = items[0].data(0, Qt.UserRole) or ("all", None)
        if kind == "newcoll":
            self.new_collection()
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
        elif kind == "lib":
            self.filter["library_id"] = val
        elif kind == "dir":
            self.filter["dir_prefix"] = val
        elif kind == "coll":
            self.filter["collection_id"] = val
        elif kind == "search":
            self.search.blockSignals(True)
            self.search.setText(val[1])
            self.search.blockSignals(False)
        self.refresh()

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
            menu.addAction("New folder...", lambda: self.new_folder(path))
            menu.addAction("Show in Explorer", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
            menu.addAction("Rescan this folder", lambda: self.rescan(only=val))
            menu.addSeparator()
            menu.addAction("Remove from library (keeps files)", lambda: self.remove_library(val))
        elif kind == "dir":
            menu.addAction("New subfolder...", lambda: self.new_folder(val))
            menu.addAction("Rename folder...", lambda: self.rename_folder(val))
            menu.addAction("Show in Explorer", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(val)))
            menu.addSeparator()
            menu.addAction("Delete folder (to Recycle Bin)...", lambda: self.delete_folder(val))
        elif kind == "coll":
            menu.addAction("Rename collection...", lambda: self.rename_collection(val))
            menu.addAction("Send all to Blender", lambda: self.send_rows(self._coll_rows(val), "blender"))
            menu.addAction("Send all to DAZ", lambda: self.send_rows(self._coll_rows(val), "daz"))
            menu.addAction("Export as asset pack...", lambda: self.export_pack(self._coll_rows(val)))
            if self.settings.get("team_dir"):
                menu.addAction("Publish to team folder", lambda: self.publish_team(self._coll_rows(val)))
            if self.settings.get("sync_dir"):
                menu.addAction("Copy files to cloud folder", lambda: self.upload_cloud(self._coll_rows(val)))
            menu.addSeparator()
            menu.addAction("Delete collection (keeps assets)", lambda: self.delete_collection(val))
        elif kind == "search":
            menu.addAction("Delete saved search", lambda: (self.index.delete_search(val[0]),
                                                           self.reload_sidebar()))
        else:
            return
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _assets_dropped(self, data, ids):
        rows = [r for r in (self.index.get(i) for i in ids) if r]
        kind, val = data
        if kind == "coll":
            self.index.add_to_collection(val, [r.id for r in rows])
            self.statusBar().showMessage("Added %d asset(s) to the collection" % len(rows), 4000)
            self.reload_sidebar()
            return
        dest = val if kind == "dir" else self._lib_path(val)
        if dest and QMessageBox.question(self, APP_NAME, "Move %d asset(s) to\n%s?" % (len(rows), dest)) \
                == QMessageBox.Yes:
            self.move_rows(rows, dest)

    # ------------------------------------------------------------ grid
    def _set_icon_size(self, v: int):
        self.view.setIconSize(QSize(v, v))
        self.view.setGridSize(QSize(v + 24, v + 44))
        self.settings["thumb_size"] = v

    def refresh(self):
        q = parse_query(self.search.text())
        if q.errors:
            self.statusBar().showMessage("Search: " + "; ".join(q.errors), 4000)
        rows = self.index.search(
            text=self.search.text(), types=self.filter["types"], subtype=self.filter["subtype"],
            ext=self.ext_combo.currentData(), library_id=self.filter["library_id"],
            favorites=self.filter["favorites"], sort=self.sort_combo.currentData() or "name",
            collection_id=self.filter["collection_id"], dir_prefix=self.filter["dir_prefix"])
        keep = self.current.id if self.current else None
        self.model.set_rows(rows)
        if keep and keep in self.model.pos:
            self.view.setCurrentIndex(self.model.index(self.model.pos[keep]))
        self._update_status()

    def selected_rows(self) -> list[Row]:
        rows = [ix.data(Qt.UserRole) for ix in self.view.selectionModel().selectedIndexes()]
        return rows or ([self.current] if self.current else [])

    def _grid_menu(self, pos):
        rows = self.selected_rows()
        if not rows:
            return
        r = rows[0]
        ids = [x.id for x in rows]
        menu = QMenu(self)
        menu.addAction("Send to Blender", lambda: self.send_selected("blender"))
        menu.addAction("Send to DAZ Studio", lambda: self.send_selected("daz"))
        menu.addSeparator()
        cm = menu.addMenu("Add to collection")
        for c in self.index.collections():
            cm.addAction(c["name"], lambda cid=c["id"]: (self.index.add_to_collection(cid, ids),
                                                         self.reload_sidebar()))
        cm.addSeparator()
        cm.addAction("New collection...", lambda: self.new_collection(rows))
        if self.filter["collection_id"]:
            cid = self.filter["collection_id"]
            menu.addAction("Remove from this collection", lambda: (
                self.index.remove_from_collection(cid, ids), self.reload_sidebar(), self.refresh()))
        menu.addAction("Remove favorite" if r.favorite else "Add to favorites",
                       lambda: self._set_fav_rows(rows, not r.favorite))
        menu.addSeparator()
        menu.addAction("Rename... (F2)", self.rename_selected)
        menu.addAction("Move to folder...", lambda: self.move_rows(rows, None))
        menu.addAction("Delete (to Recycle Bin)", self.delete_selected)
        menu.addSeparator()
        menu.addAction("Render thumbnail (Blender)", self.render_selected)
        menu.addAction("Export as asset pack...", lambda: self.export_pack(rows))
        if self.settings.get("team_dir"):
            menu.addAction("Publish to team folder", lambda: self.publish_team(rows))
        if self.settings.get("sync_dir"):
            menu.addAction("Copy files to cloud folder", lambda: self.upload_cloud(rows))
        menu.addSeparator()
        menu.addAction("Open with default app", lambda: bridge.open_with_system(r.primary_path))
        menu.addAction("Show in folder", lambda: bridge.reveal(r.primary_path))
        menu.addAction("Copy path", lambda: QApplication.clipboard().setText(r.primary_path))
        menu.exec(self.view.viewport().mapToGlobal(pos))

    def _default_action(self, ix):
        r = ix.data(Qt.UserRole)
        self.send_rows([r], "daz" if r.type in ("daz", "poser") else "blender")

    # ------------------------------------------------------------ details
    def show_details(self, ix):
        r = ix.data(Qt.UserRole) if ix and ix.isValid() else None
        self.current = r
        has = r is not None
        for wdg in (self.b_blender, self.b_daz, self.b_open, self.b_reveal, self.d_fav, self.d_tags):
            wdg.setEnabled(has)
        self.b_light.setVisible(bool(has and r.type == "hdri"))
        self.d_files.clear()
        if not has:
            self.d_preview.setText("Select an asset")
            self.d_name.setText("")
            for l in (self.d_type, self.d_size, self.d_res, self.d_formats, self.d_loc, self.d_src):
                l.setText("")
            self.viewer.clear()
            return
        self.b_blender.setEnabled(r.type in BLENDER_TYPES)
        self.b_daz.setEnabled(r.type in DAZ_TYPES)
        self.d_name.setText(r.name)
        sub = (" / " + r.subtype) if r.subtype else ""
        meta = r.meta.get("author")
        self.d_type.setText(TYPE_LABELS.get(r.type, r.type) + sub + (("\nby " + meta) if meta else ""))
        self.d_size.setText("%s in %d file(s)" % (human_size(r.size), len(r.files)))
        self.d_res.setText(r.resolution or "-")
        fm = ", ".join(r.formats)
        if r.maps:
            fm += "\nMaps: " + ", ".join(sorted(r.maps))
        self.d_formats.setText(fm)
        self.d_loc.setText(r.dir)
        self.d_src.setText(self._source_text(r))
        self.d_tags.blockSignals(True)
        self.d_tags.setText(r.tags)
        self.d_tags.blockSignals(False)
        self.d_fav.blockSignals(True)
        self.d_fav.setChecked(r.favorite)
        self.d_fav.blockSignals(False)
        for f in r.files:
            self.d_files.addItem(os.path.basename(f))
            it = self.d_files.item(self.d_files.count() - 1)
            it.setData(Qt.UserRole, f)
            it.setToolTip(f)
        try:
            p = thumbs.make_thumbnail(r, config.THUMB_DIR, 320, prefer_render=True)
            self.d_preview.setPixmap(QPixmap(p))
        except Exception as exc:
            self.d_preview.setText("No preview\n" + str(exc)[:80])
        if self.d_tabs.currentIndex() == 1:
            self.viewer.show_row(r)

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
            self.index.set_favorite(self.current.id, on)
            self.current.favorite = on

    def _set_fav_rows(self, rows, on):
        for r in rows:
            self.index.set_favorite(r.id, on)
        self.refresh()

    def _save_tags(self):
        if self.current:
            self.index.set_tags(self.current.id, self.d_tags.text())
            self.current.tags = self.d_tags.text()

    def _convert_for_viewer(self, row):
        exe = render.find_blender(self.settings.get("blender_exe", ""))
        return render.convert_to_glb(row, exe, resource_dir()) if exe else None

    # ------------------------------------------------------------ send
    def send_selected(self, host: str):
        self.send_rows(self.selected_rows(), host)

    def send_rows(self, rows, host: str):
        allowed = BLENDER_TYPES if host == "blender" else DAZ_TYPES
        ok = [r for r in rows if r and r.type in allowed]
        if not ok:
            QMessageBox.information(self, APP_NAME, {
                "blender": "Blender can't open DAZ .duf files directly.\nUse 'Send to DAZ' or "
                           "export with the Daz to Blender Bridge.",
                "daz": "This asset type can't be sent to DAZ Studio."}[host])
            return
        opts = {"assign": self.settings.get("blender_material_assign", "selected")} if host == "blender" else {}
        for r in ok:
            bridge.send(r, host, opts)
            self.index.touch(r.id)
        self.statusBar().showMessage(
            "Sent %d asset(s) to %s. Waiting for the %s to pick them up..." % (
                len(ok), "Blender" if host == "blender" else "DAZ Studio",
                "Blender add-on" if host == "blender" else "DAZ listener script"), 6000)

    # ------------------------------------------------------------ search
    def save_search(self):
        q = self.search.text().strip()
        if not q:
            QMessageBox.information(self, APP_NAME, "Type a search first, then save it.")
            return
        name, ok = QInputDialog.getText(self, "Save search", "Name:", text=q[:40])
        if ok and name.strip():
            self.index.save_search(name, q)
            self.reload_sidebar()

    # ------------------------------------------------------------ collections
    def new_collection(self, rows=None):
        name, ok = QInputDialog.getText(self, "New collection", "Collection name:")
        if ok and name.strip():
            cid = self.index.add_collection(name)
            if rows:
                self.index.add_to_collection(cid, [r.id for r in rows])
        self.reload_sidebar()

    def rename_collection(self, cid):
        name, ok = QInputDialog.getText(self, "Rename collection", "New name:")
        if ok and name.strip():
            self.index.rename_collection(cid, name)
            self.reload_sidebar()

    def delete_collection(self, cid):
        if QMessageBox.question(self, APP_NAME, "Delete this collection? The assets stay in "
                                "your library.") == QMessageBox.Yes:
            self.index.remove_collection(cid)
            self.reload_sidebar()
            self.refresh()

    def _coll_rows(self, cid):
        return self.index.search(collection_id=cid)

    # ------------------------------------------------------------ folder management
    def _after_fileop(self, paths):
        """Rescan just the libraries touched by a file operation."""
        libs = set()
        for p in paths:
            lib = self.index.library_for_path(p)
            if lib is not None:
                libs.add(lib["id"])
        for lib_id in libs:
            services.rescan_library(self.index, lib_id, bool(self.settings.get("include_dsf")))
        self.model.invalidate()
        self.reload_sidebar()
        self.refresh()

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
            try:
                fileops.rename_folder(path, name)
            except (fileops.FileOpError, OSError) as exc:
                QMessageBox.warning(self, APP_NAME, str(exc))
                return
            self._after_fileop([path])

    def delete_folder(self, path):
        if QMessageBox.question(self, APP_NAME, "Move this folder and everything in it to the "
                                "Recycle Bin?\n\n%s" % path) != QMessageBox.Yes:
            return
        try:
            fileops.trash([path])
        except (fileops.FileOpError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self._after_fileop([path])

    def rename_selected(self):
        rows = self.selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        name, ok = QInputDialog.getText(self, "Rename asset", "New name (renames its files):", text=r.name)
        if not ok or not name.strip() or name == r.name:
            return
        if r.type in ("daz", "poser") and QMessageBox.question(
                self, APP_NAME, "Renaming DAZ/Poser files can break scenes that use them. "
                "Continue?") != QMessageBox.Yes:
            return
        try:
            fileops.rename_asset(r, name)
        except (fileops.FileOpError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self._after_fileop([r.primary_path])

    def move_rows(self, rows, dest):
        if not rows:
            return
        if dest is None:
            dest = QFileDialog.getExistingDirectory(self, "Move to folder", rows[0].dir)
            if not dest:
                return
        if any(r.type in ("daz", "poser") for r in rows) and QMessageBox.question(
                self, APP_NAME, "Moving DAZ/Poser content can break the paths DAZ Studio expects. "
                "Continue?") != QMessageBox.Yes:
            return
        errors, moved = [], []
        for r in rows:
            try:
                fileops.move_asset(r, dest)
                moved.append(r)
            except (fileops.FileOpError, OSError) as exc:
                errors.append("%s: %s" % (r.name, exc))
        if errors:
            QMessageBox.warning(self, APP_NAME, "\n".join(errors[:10]))
        if self.index.library_for_path(dest) is None:
            services.ensure_library(self.index, dest)
        self._after_fileop([r.primary_path for r in moved] + [dest])
        self.statusBar().showMessage("Moved %d asset(s)" % len(moved), 4000)

    def delete_selected(self):
        rows = self.selected_rows()
        if not rows:
            return
        n_files = sum(len(r.files) for r in rows)
        if QMessageBox.question(self, APP_NAME, "Move %d asset(s) (%d files) to the Recycle Bin?"
                                % (len(rows), n_files)) != QMessageBox.Yes:
            return
        try:
            for r in rows:
                fileops.delete_asset(r)
        except (fileops.FileOpError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
        self.current = None
        self._after_fileop([r.primary_path for r in rows])

    # ------------------------------------------------------------ libraries / scan
    def add_library(self, path: str | None = None, kind: str = "general"):
        if not path:
            path = QFileDialog.getExistingDirectory(self, "Choose a folder with 3D assets")
        if not path:
            return
        lib_id = self.index.add_library(path, kind=kind)
        self.reload_sidebar()
        self.rescan(only=lib_id)

    def remove_library(self, lib_id: int):
        if QMessageBox.question(self, APP_NAME, "Remove this folder from the library?\n"
                                "No files are deleted.") == QMessageBox.Yes:
            self.index.remove_library(lib_id)
            self.reload_sidebar()
            self.refresh()

    def detect_daz_libraries(self):
        home = os.path.expanduser("~")
        cands = [
            os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Documents", "My DAZ 3D Library"),
            os.path.join(home, "Documents", "DAZ 3D", "Studio", "My Library"),
            os.path.join(home, "Documents", "My DAZ 3D Library"),
            "/Users/Shared/My DAZ 3D Library",
            os.path.join(home, "Documents", "DAZ 3D", "Studio", "My DAZ Connect Library"),
        ]
        found = [c for c in cands if os.path.isdir(c)]
        if not found:
            QMessageBox.information(self, APP_NAME, "No DAZ content library found in the usual "
                                    "places.\nUse File > Add library folder to pick it.")
            return
        for c in found:
            self.index.add_library(c, kind="daz")
        self.reload_sidebar()
        self.rescan()

    def rescan(self, only: int | None = None, then=None):
        """Scan all libraries, or one. Requests made while a scan runs are queued and
        run right after it, so no folder's scan is ever dropped."""
        libs = [r for r in self.index.libraries() if only in (None, False) or r["id"] == only]
        if not libs:
            return
        if then:
            self.pending_after_scan.append(then)
        if self.analyze_worker and self.analyze_worker.isRunning():
            self.analyze_worker.stop()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_queue.update(r["id"] for r in libs)
            return
        self._start_scan(libs)

    def _start_scan(self, libs):
        self.rescan_btn.setEnabled(False)
        self.scan_worker = ScanWorker(libs, bool(self.settings.get("include_dsf")))
        self.scan_worker.progress.connect(lambda d: self.statusBar().showMessage("Scanning " + d))
        self.scan_worker.library_done.connect(
            lambda lib_id, n: self.statusBar().showMessage("Indexed %d assets" % n, 4000))
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.start()

    def _scan_finished(self):
        if self.scan_queue:
            ids, self.scan_queue = self.scan_queue, set()
            self._start_scan([r for r in self.index.libraries() if r["id"] in ids])
            return
        self.rescan_btn.setEnabled(True)
        self.model.invalidate()
        self.reload_sidebar()
        self.refresh()
        todo, self.pending_after_scan = self.pending_after_scan, []
        for fn in todo:
            try:
                fn()
            except Exception as exc:
                print("after-scan:", exc)
        if self.analyze_worker and self.analyze_worker.isRunning():
            self.analyze_worker.wait(2000)
        self.analyze_worker = AnalyzeWorker()
        self.analyze_worker.progress.connect(
            lambda i, n: self.statusBar().showMessage("Building thumbnails and colours %d/%d" % (i, n), 2000))
        self.analyze_worker.start()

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
        from .online_window import OnlineWindow
        if self.online_win is None:
            self.online_win = OnlineWindow(self.settings, self)
            self.online_win.downloaded.connect(self._online_downloaded)
        self.online_win.show()
        self.online_win.raise_()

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
                                          self.settings.get("render_engine", "auto"))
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
        s = self.settings
        msgs = []
        try:
            if s.get("sync_dir") and os.path.isdir(s["sync_dir"]):
                r = sync.cloud_sync(self.index, s["sync_dir"], s.get("user_name", "me"))
                msgs.append("Cloud sync: %d other device(s), %d change(s)" % (
                    r["devices"], r["assets"] + r["collections"] + r["searches"]))
            if s.get("team_dir") and os.path.isdir(s["team_dir"]):
                r = sync.team_sync(self.index, s["team_dir"], s.get("user_name", "me"))
                msgs.append("Team sync: %d other member(s), %d change(s)" % (
                    r["members"], r["assets"] + r["collections"] + r["searches"]))
        except Exception as exc:
            msgs.append("Sync failed: %s" % exc)
        if not msgs:
            if not quiet:
                QMessageBox.information(self, APP_NAME, "Set a cloud sync folder or team folder in "
                                        "Settings > Sync and team first.")
            return
        self.reload_sidebar()
        self.refresh()
        self.statusBar().showMessage("   ".join(msgs), 8000)
        if not quiet:
            QMessageBox.information(self, APP_NAME, "\n".join(msgs))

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
        n = sync.publish_to_team(rows, self.settings["team_dir"], self.settings.get("user_name", "me"))
        lib = services.ensure_library(self.index, self.settings["team_dir"], kind="team")
        self.rescan(only=lib, then=lambda: self.sync_now(quiet=True))
        self.statusBar().showMessage("Published %d asset(s) to the team folder" % n, 5000)

    def upload_cloud(self, rows):
        n = sync.upload_to_cloud(rows, self.settings["sync_dir"])
        self.statusBar().showMessage("Copied %d asset(s) to the cloud folder" % n, 5000)

    def export_pack(self, rows):
        if not rows:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Export asset pack",
                                              os.path.expanduser("~/assets.alpack"),
                                              "AssetLoom pack (*.alpack)")
        if dest:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                sync.export_pack(rows, dest, self.settings.get("user_name", ""))
            finally:
                QApplication.restoreOverrideCursor()
            self.statusBar().showMessage("Exported %d asset(s) to %s" % (len(rows), dest), 6000)

    def import_pack(self):
        src, _ = QFileDialog.getOpenFileName(self, "Import asset pack", "", "AssetLoom pack (*.alpack *.zip)")
        if not src:
            return
        dest = QFileDialog.getExistingDirectory(self, "Extract the pack into which folder?",
                                                os.path.join(config.DOCS, "Imported Packs"))
        if not dest:
            return
        target = os.path.join(dest, os.path.splitext(os.path.basename(src))[0])
        manifest = sync.import_pack(src, target)
        lib = services.ensure_library(self.index, target)
        self.rescan(only=lib, then=lambda: (sync.apply_pack_tags(self.index, manifest, target),
                                            self.refresh()))

    def open_settings(self):
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            old_team = self.settings.get("team_dir")
            self.settings = dlg.result_settings()
            config.save(self.settings)
            if self.settings.get("team_dir") and self.settings["team_dir"] != old_team \
                    and os.path.isdir(self.settings["team_dir"]):
                sync.team_init(self.settings["team_dir"], os.path.basename(self.settings["team_dir"]))
            self._ensure_special_libraries()
            self.reload_sidebar()
            if self.online_win:
                self.online_win.settings = self.settings

    # ------------------------------------------------------------ host bridges
    def export_blender_addon(self):
        src = os.path.join(resource_dir(), "hosts", "blender", "assetloom_bridge")
        dest, _ = QFileDialog.getSaveFileName(self, "Save Blender add-on",
                                              os.path.expanduser("~/assetloom_bridge.zip"),
                                              "Zip (*.zip)")
        if not dest:
            return
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for name in os.listdir(src):
                if name.endswith(".py") or name.endswith(".toml"):
                    z.write(os.path.join(src, name), "assetloom_bridge/" + name)
        QMessageBox.information(self, APP_NAME, "Saved %s\n\nIn Blender: Edit > Preferences > "
                                "Add-ons > Install from Disk, pick the zip and enable "
                                "'AssetLoom Bridge'." % dest)

    def export_daz_scripts(self):
        src = os.path.join(resource_dir(), "hosts", "daz")
        dest = QFileDialog.getExistingDirectory(
            self, "Choose where to save the DAZ scripts (e.g. your DAZ library's Scripts folder)")
        if not dest:
            return
        qdir = os.path.join(config.QUEUE_DIR, "daz").replace("\\", "/")
        for name in os.listdir(src):
            if name.endswith(".dsa"):
                with open(os.path.join(src, name), encoding="utf-8") as fh:
                    text = fh.read().replace("%%ASSETLOOM_QUEUE%%", qdir)
                with open(os.path.join(dest, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
        QMessageBox.information(self, APP_NAME, "Saved the DAZ scripts to %s.\n\nIn DAZ Studio "
                                "run 'AssetLoom Listener.dsa' once per session. Assets you send will "
                                "load automatically. 'AssetLoom Import Queue.dsa' imports pending "
                                "jobs on demand." % dest)

    def show_help(self):
        QMessageBox.information(self, APP_NAME, (
            "Blender\n"
            "1. Tools > Save Blender add-on, then install it in Blender (Preferences > Add-ons > "
            "Install from Disk).\n"
            "2. The add-on watches for assets while Blender is open (3D View sidebar > AssetLoom).\n\n"
            "DAZ Studio\n"
            "1. Tools > Save DAZ Studio scripts into a folder in your DAZ library.\n"
            "2. In DAZ Studio, run 'AssetLoom Listener.dsa'. Sent .duf files merge into the scene.\n\n"
            "You can also drag tiles straight into Blender or the DAZ viewport."))

    def first_run(self):
        box = QMessageBox(self)
        box.setWindowTitle("Welcome to " + APP_NAME)
        box.setText("Add a folder with downloaded 3D assets to build your library.\n"
                    "AssetLoom indexes files in place and never moves them.\n\n"
                    "You can also grab free CC0 assets from Online, or make your own with Create.")
        add = box.addButton("Add folder...", QMessageBox.AcceptRole)
        daz = box.addButton("Find DAZ libraries", QMessageBox.ActionRole)
        onl = box.addButton("Browse online", QMessageBox.ActionRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is add:
            self.add_library()
        elif box.clickedButton() is daz:
            self.detect_daz_libraries()
        elif box.clickedButton() is onl:
            self.open_online()

    def _update_status(self):
        if (self.scan_worker and self.scan_worker.isRunning()) or \
                (self.render_worker and self.render_worker.isRunning()):
            return
        msg = "%d assets shown" % self.model.rowCount()
        pb, pd = bridge.pending("blender"), bridge.pending("daz")
        if pb or pd:
            msg += "   |   waiting in queue: Blender %d, DAZ %d" % (pb, pd)
        if not self.statusBar().currentMessage().startswith(STATUS_STICKY):
            self.statusBar().showMessage(msg)

    def closeEvent(self, e):
        self.settings["sort"] = self.sort_combo.currentData()
        config.save(self.settings)
        for w in (self.scan_worker, self.analyze_worker):
            if w and w.isRunning():
                w.stop()
                w.wait(3000)
        if self.render_worker and self.render_worker.isRunning():
            self.render_worker._stop = True
            self.render_worker.wait(3000)
        super().closeEvent(e)
