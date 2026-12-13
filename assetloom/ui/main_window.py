"""AssetLoom main window (PySide6)."""
from __future__ import annotations

import os
import shutil
import sys
import zipfile

from PySide6.QtCore import (QAbstractListModel, QMimeData, QModelIndex, QObject, QRunnable,
                            QSize, Qt, QThread, QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSlider, QSplitter, QStyle, QToolBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, bridge, config, thumbs
from ..db import Index, Row
from ..scanner import scan_root

TYPE_LABELS = {"material": "Materials", "model": "Models", "hdri": "HDRIs",
               "daz": "DAZ Studio", "poser": "Poser"}
BLENDER_TYPES = {"material", "model", "hdri"}
DAZ_TYPES = {"daz", "poser", "model", "material"}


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
        for lib_id, path in self.libs:
            if self._stop:
                break
            if not os.path.isdir(path):
                self.progress.emit("Missing folder: " + path)
                continue
            assets = scan_root(path, self.include_dsf, progress=self.progress.emit,
                               cancelled=lambda: self._stop)
            if self._stop:
                break
            n = idx.replace_library_assets(lib_id, assets)
            self.library_done.emit(lib_id, n)
        idx.conn.close()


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
            return r.name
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
            return "%s\n%s%s  %s\n%s" % (r.name, TYPE_LABELS.get(r.type, r.type), sub,
                                         human_size(r.size), r.dir)
        if role == Qt.UserRole:
            return r
        return None

    def _thumb_ready(self, asset_id: str, path: str):
        if path:
            self.icons[asset_id] = QIcon(QPixmap(path))
        i = self.pos.get(asset_id)
        if i is not None:
            ix = self.index(i)
            self.dataChanged.emit(ix, ix, [Qt.DecorationRole])

    def invalidate_thumbs(self):
        self.icons.clear()
        self.requested.clear()

    # drag and drop: hand the real files to Blender / DAZ / Explorer
    def flags(self, index):
        f = super().flags(index)
        return f | Qt.ItemIsDragEnabled if index.isValid() else f

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        md = QMimeData()
        urls = []
        for ix in indexes:
            r = self.rows[ix.row()]
            paths = list(r.maps.values()) if r.type == "material" else [r.primary_path]
            urls += [QUrl.fromLocalFile(p) for p in paths]
        md.setUrls(urls)
        return md


# ---------------------------------------------------------------- window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        config.ensure_dirs()
        self.settings = config.load()
        self.index = Index(config.DB_PATH)
        self.scan_worker: ScanWorker | None = None
        self.filter = {"types": [], "subtype": None, "library_id": None, "favorites": False}
        self.current: Row | None = None

        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.resize(1400, 860)
        self._build_menu()
        self._build_toolbar()
        self._build_body()
        self.statusBar().showMessage("Ready")

        self.search_timer = QTimer(self, singleShot=True, interval=180)
        self.search_timer.timeout.connect(self.refresh)
        self.queue_timer = QTimer(self, interval=2000)
        self.queue_timer.timeout.connect(self._update_status)
        self.queue_timer.start()

        self.reload_sidebar()
        self.refresh()
        if not self.index.libraries():
            QTimer.singleShot(300, self.first_run)

    # ------------------------------------------------------------ building
    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        self._act(m, "Add library folder...", self.add_library, QKeySequence("Ctrl+O"))
        self._act(m, "Find DAZ content libraries", self.detect_daz_libraries)
        self._act(m, "Rescan all", self.rescan, QKeySequence("F5"))
        m.addSeparator()
        self._act(m, "Quit", self.close, QKeySequence.Quit)
        t = self.menuBar().addMenu("&Tools")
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
        self._act(h, "How to connect Blender and DAZ", self.show_help)
        self._act(h, "About", lambda: QMessageBox.about(
            self, APP_NAME, "%s %s\nA local 3D asset library for Blender and DAZ Studio." %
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
        add.clicked.connect(self.add_library)
        tb.addWidget(add)
        self.rescan_btn = QPushButton(self.style().standardIcon(QStyle.SP_BrowserReload), " Rescan")
        self.rescan_btn.clicked.connect(self.rescan)
        tb.addWidget(self.rescan_btn)
        tb.addSeparator()
        self.search = QLineEdit(placeholderText="Search assets, folders, tags...  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(320)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        tb.addWidget(self.search)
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
        self.size_slider.setFixedWidth(120)
        self.size_slider.valueChanged.connect(self._set_icon_size)
        tb.addWidget(self.size_slider)

    def _build_body(self):
        split = QSplitter(self)
        # sidebar
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(200)
        self.tree.itemSelectionChanged.connect(self._sidebar_changed)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._sidebar_menu)
        split.addWidget(self.tree)
        # grid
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
        # details
        split.addWidget(self._build_details())
        split.setSizes([220, 860, 340])
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)

    def _build_details(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(300)
        lay = QVBoxLayout(w)
        self.d_preview = QLabel(alignment=Qt.AlignCenter)
        self.d_preview.setFixedSize(300, 300)
        self.d_preview.setStyleSheet("background:#262626;border-radius:6px")
        lay.addWidget(self.d_preview, alignment=Qt.AlignHCenter)
        self.d_name = QLabel(wordWrap=True)
        self.d_name.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(self.d_name)
        form = QFormLayout()
        self.d_type, self.d_size, self.d_res, self.d_formats, self.d_loc = (
            QLabel(wordWrap=True) for _ in range(5))
        self.d_loc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        for label, wid in (("Type", self.d_type), ("Size", self.d_size), ("Resolution", self.d_res),
                           ("Formats", self.d_formats), ("Location", self.d_loc)):
            form.addRow(label, wid)
        self.d_tags = QLineEdit(placeholderText="tags, comma separated")
        self.d_tags.editingFinished.connect(self._save_tags)
        form.addRow("Tags", self.d_tags)
        lay.addLayout(form)
        self.d_fav = QCheckBox("Favorite")
        self.d_fav.toggled.connect(self._toggle_fav)
        lay.addWidget(self.d_fav)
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
        self.tree.blockSignals(True)
        self.tree.clear()
        counts = self.index.counts()
        total = sum(counts.values())
        lib = QTreeWidgetItem(self.tree, ["Library"])
        lib.setFlags(Qt.ItemIsEnabled)
        all_item = QTreeWidgetItem(lib, ["All assets  (%d)" % total])
        all_item.setData(0, Qt.UserRole, ("all", None))
        QTreeWidgetItem(lib, ["Favorites"]).setData(0, Qt.UserRole, ("fav", None))
        for t, label in TYPE_LABELS.items():
            if not counts.get(t) and t == "poser":
                continue
            it = QTreeWidgetItem(lib, ["%s  (%d)" % (label, counts.get(t, 0))])
            it.setData(0, Qt.UserRole, ("type", t))
            if t in ("daz", "poser"):
                for sub, n in self.index.subtypes(t):
                    s = QTreeWidgetItem(it, ["%s  (%d)" % (sub, n)])
                    s.setData(0, Qt.UserRole, ("sub", (t, sub)))
        folders = QTreeWidgetItem(self.tree, ["Folders"])
        folders.setFlags(Qt.ItemIsEnabled)
        for r in self.index.libraries():
            it = QTreeWidgetItem(folders, [r["name"]])
            it.setToolTip(0, r["path"])
            it.setData(0, Qt.UserRole, ("lib", r["id"]))
            it.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon))
        self.tree.expandAll()
        self.tree.blockSignals(False)
        all_item.setSelected(True)
        # extension combo
        cur = self.ext_combo.currentData()
        self.ext_combo.blockSignals(True)
        self.ext_combo.clear()
        self.ext_combo.addItem("Any", None)
        for e in self.index.extensions():
            self.ext_combo.addItem(e, e)
        i = self.ext_combo.findData(cur)
        self.ext_combo.setCurrentIndex(max(0, i))
        self.ext_combo.blockSignals(False)

    def _sidebar_changed(self):
        items = self.tree.selectedItems()
        if not items:
            return
        kind, val = items[0].data(0, Qt.UserRole) or ("all", None)
        self.filter = {"types": [], "subtype": None, "library_id": None, "favorites": False}
        if kind == "fav":
            self.filter["favorites"] = True
        elif kind == "type":
            self.filter["types"] = [val]
        elif kind == "sub":
            self.filter["types"] = [val[0]]
            self.filter["subtype"] = val[1]
        elif kind == "lib":
            self.filter["library_id"] = val
        self.refresh()

    def _sidebar_menu(self, pos):
        it = self.tree.itemAt(pos)
        data = it.data(0, Qt.UserRole) if it else None
        if not data or data[0] != "lib":
            return
        menu = QMenu(self)
        menu.addAction("Rescan this folder", lambda: self.rescan(only=data[1]))
        menu.addAction("Remove from library", lambda: self.remove_library(data[1]))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ grid
    def _set_icon_size(self, v: int):
        self.view.setIconSize(QSize(v, v))
        self.view.setGridSize(QSize(v + 24, v + 44))
        self.settings["thumb_size"] = v

    def refresh(self):
        rows = self.index.search(
            text=self.search.text(), types=self.filter["types"], subtype=self.filter["subtype"],
            ext=self.ext_combo.currentData(), library_id=self.filter["library_id"],
            favorites=self.filter["favorites"], sort=self.sort_combo.currentData() or "name")
        keep = self.current.id if self.current else None
        self.model.set_rows(rows)
        if keep and keep in self.model.pos:
            ix = self.model.index(self.model.pos[keep])
            self.view.setCurrentIndex(ix)
        self._update_status()

    def selected_rows(self) -> list[Row]:
        return [ix.data(Qt.UserRole) for ix in self.view.selectionModel().selectedIndexes()]

    def _grid_menu(self, pos):
        rows = self.selected_rows()
        if not rows:
            return
        r = rows[0]
        menu = QMenu(self)
        menu.addAction("Send to Blender", lambda: self.send_selected("blender"))
        menu.addAction("Send to DAZ Studio", lambda: self.send_selected("daz"))
        menu.addSeparator()
        menu.addAction("Open with default app", lambda: bridge.open_with_system(r.primary_path))
        menu.addAction("Show in folder", lambda: bridge.reveal(r.primary_path))
        menu.addAction("Copy path", lambda: QApplication.clipboard().setText(r.primary_path))
        menu.addSeparator()
        menu.addAction("Remove favorite" if r.favorite else "Add to favorites",
                       lambda: self._set_fav_rows(rows, not r.favorite))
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
        self.d_files.clear()
        if not has:
            self.d_preview.setText("Select an asset")
            self.d_name.setText("")
            for l in (self.d_type, self.d_size, self.d_res, self.d_formats, self.d_loc):
                l.setText("")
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
        self.d_tags.blockSignals(True)
        self.d_tags.setText(r.tags)
        self.d_tags.blockSignals(False)
        self.d_fav.blockSignals(True)
        self.d_fav.setChecked(r.favorite)
        self.d_fav.blockSignals(False)
        for f in r.files:
            self.d_files.addItem(os.path.basename(f))
            self.d_files.item(self.d_files.count() - 1).setData(Qt.UserRole, f)
            self.d_files.item(self.d_files.count() - 1).setToolTip(f)
        try:
            p = thumbs.make_thumbnail(r, config.THUMB_DIR, 300)
            self.d_preview.setPixmap(QPixmap(p))
        except Exception as exc:
            self.d_preview.setText("No preview\n" + str(exc)[:80])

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

    # ------------------------------------------------------------ actions
    def send_selected(self, host: str):
        rows = self.selected_rows() or ([self.current] if self.current else [])
        self.send_rows(rows, host)

    def send_rows(self, rows, host: str):
        allowed = BLENDER_TYPES if host == "blender" else DAZ_TYPES
        ok = [r for r in rows if r and r.type in allowed]
        if not ok:
            QMessageBox.information(self, APP_NAME, {
                "blender": "Blender can't open DAZ .duf files directly.\nUse 'Send to DAZ' or "
                           "export with the Daz to Blender Bridge.",
                "daz": "This asset type can't be sent to DAZ Studio."}[host])
            return
        opts = {}
        if host == "blender":
            opts["assign"] = self.settings.get("blender_material_assign", "selected")
        for r in ok:
            bridge.send(r, host, opts)
            self.index.touch(r.id)
        self.statusBar().showMessage(
            "Sent %d asset(s) to %s. Waiting for the %s bridge to pick them up..." % (
                len(ok), "Blender" if host == "blender" else "DAZ Studio",
                "Blender add-on" if host == "blender" else "DAZ script"), 6000)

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

    def rescan(self, only: int | None = None):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.stop()
            self.scan_worker.wait(3000)
        libs = [r for r in self.index.libraries() if only in (None, False) or r["id"] == only]
        if not libs:
            return
        self.rescan_btn.setEnabled(False)
        self.scan_worker = ScanWorker(libs, bool(self.settings.get("include_dsf")))
        self.scan_worker.progress.connect(
            lambda d: self.statusBar().showMessage("Scanning " + d))
        self.scan_worker.library_done.connect(self._scan_lib_done)
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.start()

    def _scan_lib_done(self, lib_id, n):
        self.statusBar().showMessage("Indexed %d assets" % n, 4000)

    def _scan_finished(self):
        self.rescan_btn.setEnabled(True)
        self.model.invalidate_thumbs()
        sel = self.tree.selectedItems()
        data = sel[0].data(0, Qt.UserRole) if sel else None
        self.reload_sidebar()
        if data:   # restore sidebar selection
            for it in self._iter_tree():
                if it.data(0, Qt.UserRole) == data:
                    self.tree.clearSelection()
                    it.setSelected(True)
                    break
        self.refresh()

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
        self.model.invalidate_thumbs()
        self.refresh()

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
                                "run 'AssetLoom Listener.dsa' once per session (File > Open or "
                                "double-click it in the Content Library). Assets you send will "
                                "load automatically. 'AssetLoom Import Queue.dsa' imports pending "
                                "jobs on demand." % dest)

    def show_help(self):
        QMessageBox.information(self, APP_NAME, (
            "Blender\n"
            "1. Tools > Save Blender add-on, then install it in Blender (Preferences > Add-ons > "
            "Install from Disk).\n"
            "2. The add-on watches for assets automatically while Blender is open. Toggle it in "
            "the 3D View sidebar (N) > AssetLoom tab.\n\n"
            "DAZ Studio\n"
            "1. Tools > Save DAZ Studio scripts into a folder in your DAZ library.\n"
            "2. In DAZ Studio, run 'AssetLoom Listener.dsa'. Sent .duf files merge into the "
            "scene.\n\n"
            "You can also drag tiles straight into Blender or the DAZ viewport, or use "
            "'Open with app'."))

    def first_run(self):
        box = QMessageBox(self)
        box.setWindowTitle("Welcome to " + APP_NAME)
        box.setText("Add a folder with downloaded 3D assets to build your library.\n"
                    "AssetLoom indexes files in place and never moves them.")
        add = box.addButton("Add folder...", QMessageBox.AcceptRole)
        daz = box.addButton("Find DAZ libraries", QMessageBox.ActionRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is add:
            self.add_library()
        elif box.clickedButton() is daz:
            self.detect_daz_libraries()

    def _update_status(self):
        if self.scan_worker and self.scan_worker.isRunning():
            return
        msg = "%d assets shown" % self.model.rowCount()
        pb, pd = bridge.pending("blender"), bridge.pending("daz")
        if pb or pd:
            msg += "   |   waiting in queue: Blender %d, DAZ %d" % (pb, pd)
        if not self.statusBar().currentMessage().startswith("Sent"):
            self.statusBar().showMessage(msg)

    def closeEvent(self, e):
        self.settings["sort"] = self.sort_combo.currentData()
        config.save(self.settings)
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.stop()
            self.scan_worker.wait(3000)
        super().closeEvent(e)
