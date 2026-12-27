"""Settings, Create PBR texture, Create model, MCP setup and Pro Search help dialogs."""
from __future__ import annotations

import json
import os
import sys

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTabWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from .. import config, create_models, create_textures, render, zipinstall


def pil_to_pixmap(img: Image.Image) -> QPixmap:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    q = QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy())


class PathEdit(QWidget):
    def __init__(self, value="", folder=True, filt="", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        b = QPushButton("Browse...")
        b.clicked.connect(lambda: self._pick(folder, filt))
        lay.addWidget(self.edit, 1)
        lay.addWidget(b)

    def _pick(self, folder, filt):
        if folder:
            p = QFileDialog.getExistingDirectory(self, "Choose folder", self.edit.text())
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Choose file", self.edit.text(), filt)
        if p:
            self.edit.setText(p)

    def text(self):
        return self.edit.text().strip()


class ColorButton(QPushButton):
    changed = Signal()

    def __init__(self, color="#888888", parent=None):
        super().__init__(parent)
        self.setFixedWidth(60)
        self.set_color(color)
        self.clicked.connect(self._pick)

    def set_color(self, c):
        self.color = c
        self.setStyleSheet("background:%s; border:1px solid #555; min-height:20px" % c)

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self)
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit()


# ------------------------------------------------------------------ settings
class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(620)
        self.s = dict(settings)
        tabs = QTabWidget()
        # general
        g = QWidget()
        f = QFormLayout(g)
        self.user = QLineEdit(self.s.get("user_name", ""))
        f.addRow("Your name (for team sharing)", self.user)
        self.created = PathEdit(self.s["created_dir"])
        f.addRow("Created assets folder", self.created)
        self.downloads = PathEdit(self.s["downloads_dir"])
        f.addRow("Online downloads folder", self.downloads)
        self.install_from = PathEdit(zipinstall.downloads_folder(self.s))
        self.install_from.setToolTip("Save your DAZ downloads here. File > Install downloads lists what is in it, "
                                     "and AssetLoom tells you when something new arrives.")
        f.addRow("Install downloads from", self.install_from)
        self.install_copy = PathEdit(self.s.get("install_copy_to") or "")
        self.install_copy.setToolTip("A folder on a server or another drive. An installed download is copied there before "
                                     "it leaves the folder above. Leave it empty for no copy.")
        f.addRow("Keep installed downloads in", self.install_copy)
        self.assign = QComboBox()
        for k, label in (("selected", "Selected objects"), ("new_plane", "New plane if nothing selected"),
                         ("none", "Don't assign")):
            self.assign.addItem(label, k)
        self.assign.setCurrentIndex(max(0, self.assign.findData(self.s.get("blender_material_assign"))))
        f.addRow("Blender: put materials on", self.assign)
        self.scale = QComboBox()
        now = int(self.s.get("ui_scale") or 100)
        for p in sorted({90, 100, 110, 125, 150, 175, now}):
            self.scale.addItem("%d%%%s" % (p, " (normal)" if p == 100 else ""), p)
        self.scale.setCurrentIndex(self.scale.findData(now))
        self.scale.setToolTip("Makes everything in AssetLoom larger or smaller, from the next start on.")
        f.addRow("Text and button size", self.scale)
        self.scroll_rows = QDoubleSpinBox(minimum=0.1, maximum=5.0, decimals=2, singleStep=0.25,
                                          value=float(self.s.get("scroll_rows", 0.5)))
        self.scroll_rows.setSuffix(" rows of cards per wheel step")
        self.scroll_rows.setToolTip("How far one step of the mouse wheel moves the grid.\n"
                                    "0.5 = half a row (default), 1 = one row, 3 = the old behaviour.")
        f.addRow("Mouse wheel scrolls", self.scroll_rows)
        tabs.addTab(g, "General")
        # apps
        a = QWidget()
        f = QFormLayout(a)
        found = render.find_blender(self.s.get("blender_exe", "")) or ""
        self.blender = PathEdit(self.s.get("blender_exe") or found, folder=False,
                                filt="Blender (blender.exe Blender blender);;All files (*)")
        f.addRow("Blender executable", self.blender)
        f.addRow("", QLabel("Used for rendered thumbnails and for previewing FBX/.blend/USD in 3D."
                            + ("" if found else "\nBlender wasn't found automatically.")))
        newer, version = render.newer_blender(self.blender.text())
        self.newer_blender = QPushButton("Use Blender %s, the newest on this PC" % version)
        self.newer_blender.setVisible(bool(newer))
        self.newer_blender.clicked.connect(lambda: (self.blender.edit.setText(newer), self.newer_blender.hide()))
        f.addRow("", self.newer_blender)
        self.addon_auto = QCheckBox("Keep the AssetLoom add-on in Blender up to date")
        self.addon_auto.setChecked(bool(self.s.get("addon_auto", True)))
        self.addon_auto.setToolTip("After an update of AssetLoom, an installed add-on gets the same version as soon as "
                                   "Blender is closed.")
        f.addRow("", self.addon_auto)
        self.engine = QComboBox()
        self.engine.addItems(["auto", "eevee", "cycles"])
        self.engine.setCurrentText(self.s.get("render_engine", "auto"))
        f.addRow("Thumbnail render engine", self.engine)
        self.rsize = QSpinBox(minimum=128, maximum=1024, singleStep=64,
                              value=int(self.s.get("render_size", 384)))
        f.addRow("Thumbnail render size", self.rsize)
        tabs.addTab(a, "Blender")
        # DAZ Studio
        dz = QWidget()
        f = QFormLayout(dz)
        self.dz_target = QComboBox()
        for k, label in (("selected", "Selected surfaces (all if none selected)"),
                         ("all", "All surfaces of the selected item")):
            self.dz_target.addItem(label, k)
        self.dz_target.setCurrentIndex(max(0, self.dz_target.findData(self.s.get("daz_target"))))
        f.addRow("Materials go on", self.dz_target)
        self.dz_uber = QCheckBox("Convert surfaces to Iray Uber before applying maps")
        self.dz_uber.setChecked(bool(self.s.get("daz_convert_uber", True)))
        f.addRow("", self.dz_uber)
        self.dz_height = QComboBox()
        for k, label in (("bump", "Bump"), ("displacement", "Displacement"), ("none", "Ignore")):
            self.dz_height.addItem(label, k)
        self.dz_height.setCurrentIndex(max(0, self.dz_height.findData(self.s.get("daz_height"))))
        f.addRow("Height maps as", self.dz_height)
        self.dz_tiles = QDoubleSpinBox(minimum=0.01, maximum=1000, decimals=2, singleStep=0.5,
                                       value=float(self.s.get("daz_tiles", 1.0)))
        f.addRow("Texture tiles", self.dz_tiles)
        self.dz_units = QComboBox()
        for k, label in (("m", "Meters (Blender, most downloads)"), ("cm", "Centimeters (DAZ)"),
                         ("in", "Poser units")):
            self.dz_units.addItem(label, k)
        self.dz_units.setCurrentIndex(max(0, self.dz_units.findData(self.s.get("daz_units"))))
        f.addRow("OBJ model units", self.dz_units)
        self.dz_place = QCheckBox("Place imported models where the selected item is")
        self.dz_place.setChecked(bool(self.s.get("daz_place_at_selection", False)))
        f.addRow("", self.dz_place)
        f.addRow("", QLabel("The AssetLoom Browser inside DAZ Studio has the same options "
                            "and remembers its own choices."))
        tabs.addTab(dz, "DAZ Studio")
        # sync
        sy = QWidget()
        f = QFormLayout(sy)
        self.sync = PathEdit(self.s.get("sync_dir", ""))
        f.addRow("Cloud sync folder", self.sync)
        f.addRow("", QLabel("Pick a folder that OneDrive, Dropbox, Google Drive or iCloud already syncs.\n"
                            "Favorites, tags, collections and saved searches follow you to every\n"
                            "computer that uses the same folder."))
        self.team = PathEdit(self.s.get("team_dir", ""))
        f.addRow("Team folder", self.team)
        f.addRow("", QLabel("A shared folder on a NAS, network drive or shared cloud folder.\n"
                            "It is added as a library; tags and collections are shared with the team."))
        self.auto_sync = QCheckBox("Sync automatically (on start and every 10 minutes)")
        self.auto_sync.setChecked(bool(self.s.get("auto_sync", True)))
        f.addRow("", self.auto_sync)
        tabs.addTab(sy, "Sync and team")
        # library, AI, updates
        ai = QWidget()
        f = QFormLayout(ai)
        self.watch = QCheckBox("Watch library folders and update automatically")
        self.watch.setChecked(bool(self.s.get("watch_folders", True)))
        f.addRow("", self.watch)
        self.watch_poll = QCheckBox("Check network drives every 30 seconds (they don't report changes)")
        self.watch_poll.setChecked(bool(self.s.get("watch_poll_network", True)))
        f.addRow("", self.watch_poll)
        self.shape = QComboBox()
        for k, label in (("sphere", "Sphere"), ("figure", "Figure (mannequin), good for skin and cloth")):
            self.shape.addItem(label, k)
        self.shape.setCurrentIndex(max(0, self.shape.findData(self.s.get("preview_shape", "sphere"))))
        f.addRow("Material thumbnails on", self.shape)
        self.diffeo = QComboBox()
        for k, label in (("easy", "Easy Import (rig, morphs, materials)"),
                         ("manual", "Import DAZ (manual, uses Diffeomorphic's current settings)")):
            self.diffeo.addItem(label, k)
        self.diffeo.setCurrentIndex(max(0, self.diffeo.findData(self.s.get("diffeomorphic_mode", "easy"))))
        f.addRow("DAZ to Blender", self.diffeo)
        self.ai_model = QLineEdit(self.s.get("ai_tags_model", "claude-opus-5-5"))
        f.addRow("AI tag model", self.ai_model)
        self.ai_key = QLineEdit(self.s.get("anthropic_api_key", ""))
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.setPlaceholderText("leave empty to use 'ant auth login' or ANTHROPIC_API_KEY")
        f.addRow("Anthropic API key", self.ai_key)
        f.addRow("", QLabel("AI tags are optional and only run from Tools > Tags and ratings > Auto-tag.\n"
                            "The key is stored in plain text in ~/.assetloom/settings.json."))
        self.upd = QCheckBox("Check for new versions when AssetLoom starts")
        self.upd.setChecked(bool(self.s.get("check_updates", True)))
        f.addRow("", self.upd)
        self.upd_repo = QLineEdit(self.s.get("update_repo", ""))
        self.upd_repo.setPlaceholderText("owner/assetloom")
        f.addRow("GitHub releases from", self.upd_repo)
        tabs.addTab(ai, "AI and updates")
        # where to get missing products
        from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem
        from .. import missing as _missing
        self._missing = _missing
        self._QTableWidgetItem = QTableWidgetItem
        st = QWidget()
        sl = QVBoxLayout(st)
        tip = QLabel("When an item is missing files, AssetLoom offers a search for the product at each of "
                     "these stores. Add your own: type a site such as <b>renderosity.com</b>, or a full "
                     "search address with <b>{query}</b> where the product name goes, for example "
                     "<b>https://www.example.com/search?q={query}</b>. The first six are shown beside "
                     "each missing product.")
        tip.setWordWrap(True)
        sl.addWidget(tip)
        self.stores = QTableWidget(0, 2)
        self.stores.setHorizontalHeaderLabels(["Name", "Site or search address"])
        self.stores.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.stores.horizontalHeader().setStretchLastSection(True)
        self.stores.verticalHeader().setVisible(False)
        for name, where in _missing.stores(self.s):
            self._add_store(name, where)
        sl.addWidget(self.stores, 1)
        row = QHBoxLayout()
        for text, fn in (("Add site", lambda: self._add_store("", "", edit=True)),
                         ("Remove", self._remove_store), ("Move up", lambda: self._move_store(-1)),
                         ("Move down", lambda: self._move_store(1)),
                         ("Restore the built-in list", self._default_stores)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        sl.addLayout(row)
        tabs.addTab(st, "Where to get it")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _add_store(self, name, where, edit=False):
        n = self.stores.rowCount()
        self.stores.insertRow(n)
        self.stores.setItem(n, 0, self._QTableWidgetItem(name))
        self.stores.setItem(n, 1, self._QTableWidgetItem(where))
        if edit:
            self.stores.setCurrentCell(n, 0)
            self.stores.editItem(self.stores.item(n, 0))

    def _remove_store(self):
        n = self.stores.currentRow()
        if n >= 0:
            self.stores.removeRow(n)

    def _move_store(self, step):
        n = self.stores.currentRow()
        m = n + step
        if n < 0 or m < 0 or m >= self.stores.rowCount():
            return
        for c in (0, 1):
            a, b = self.stores.takeItem(n, c), self.stores.takeItem(m, c)
            self.stores.setItem(n, c, b)
            self.stores.setItem(m, c, a)
        self.stores.setCurrentCell(m, 0)

    def _default_stores(self):
        self.stores.setRowCount(0)
        for name, where in self._missing.DEFAULT_STORES:
            self._add_store(name, where)

    def store_rows(self) -> list:
        out = []
        for n in range(self.stores.rowCount()):
            a, b = self.stores.item(n, 0), self.stores.item(n, 1)
            c = self._missing.clean_store(a.text() if a else "", b.text() if b else "")
            if c:
                out.append(c)
        return out

    def result_settings(self) -> dict:
        s = dict(self.s)
        rows = self.store_rows()
        if rows == list(self._missing.DEFAULT_STORES):
            s.pop("store_sites", None)
        else:
            s["store_sites"] = [{"name": n, "url": w} for n, w in rows]
        s["ui_scale"] = self.scale.currentData()
        s["scroll_rows"] = round(self.scroll_rows.value(), 2)
        s.update(user_name=self.user.text().strip() or "me", created_dir=self.created.text(),
                 downloads_dir=self.downloads.text(), install_from=self.install_from.text(),
                 install_copy_to=self.install_copy.text(), blender_material_assign=self.assign.currentData(),
                 blender_exe=self.blender.text(), addon_auto=self.addon_auto.isChecked(),
                 render_engine=self.engine.currentText(),
                 render_size=self.rsize.value(), sync_dir=self.sync.text(), team_dir=self.team.text(),
                 auto_sync=self.auto_sync.isChecked(), daz_target=self.dz_target.currentData(),
                 daz_convert_uber=self.dz_uber.isChecked(), daz_height=self.dz_height.currentData(),
                 daz_tiles=self.dz_tiles.value(), daz_units=self.dz_units.currentData(),
                 daz_place_at_selection=self.dz_place.isChecked(),
                 watch_folders=self.watch.isChecked(), watch_poll_network=self.watch_poll.isChecked(),
                 preview_shape=self.shape.currentData(), diffeomorphic_mode=self.diffeo.currentData(),
                 ai_tags_model=self.ai_model.text().strip() or "claude-opus-5-5",
                 anthropic_api_key=self.ai_key.text().strip(), check_updates=self.upd.isChecked(),
                 update_repo=self.upd_repo.text().strip())
        return s


# ------------------------------------------------------------------ create texture
class _Sig(QObject):
    done = Signal(object, object)


class _Job(QRunnable):
    def __init__(self, fn, sig, token):
        super().__init__()
        self.fn, self.sig, self.token = fn, sig, token

    def run(self):
        try:
            self.sig.done.emit(self.token, self.fn())
        except Exception as exc:
            self.sig.done.emit(self.token, exc)


class CreateTextureDialog(QDialog):
    """Make a PBR material from a photo or from a procedural preset, with live preview."""
    created = Signal(str)          # folder

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create PBR texture")
        self.settings = settings
        self.pbr = None
        self.token = 0
        self.sig = _Sig()
        self.sig.done.connect(self._preview_done)
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self._update_preview)

        self.tabs = QTabWidget()
        # photo tab
        ph = QWidget()
        f = QFormLayout(ph)
        self.photo = PathEdit("", folder=False, filt="Images (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)")
        self.photo.edit.textChanged.connect(self._changed)
        f.addRow("Photo", self.photo)
        self.seamless = QCheckBox("Make seamless (tileable)", checked=True)
        self.delight = self._slider(0, 100, 70)
        self.detail = self._slider(0, 100, 50)
        self.invert = QCheckBox("Invert height (dark = raised)")
        for w in (self.seamless, self.invert):
            w.toggled.connect(self._changed)
        f.addRow("", self.seamless)
        f.addRow("Remove lighting", self.delight)
        f.addRow("Fine vs. broad height", self.detail)
        f.addRow("", self.invert)
        self.tabs.addTab(ph, "From photo")
        # procedural tab
        pr = QWidget()
        f = QFormLayout(pr)
        self.kind = QComboBox()
        self.kind.addItems([k.title() for k in create_textures.PROCEDURAL])
        self.kind.currentIndexChanged.connect(self._kind_changed)
        f.addRow("Preset", self.kind)
        self.color_a = ColorButton()
        self.color_b = ColorButton()
        for c in (self.color_a, self.color_b):
            c.changed.connect(self._changed)
        row = QHBoxLayout()
        row.addWidget(self.color_a)
        row.addWidget(self.color_b)
        row.addStretch(1)
        f.addRow("Colors", row)
        self.scale = QDoubleSpinBox(minimum=1, maximum=64, value=8, singleStep=1)
        self.rows = QSpinBox(minimum=1, maximum=64, value=8)
        self.cols = QSpinBox(minimum=1, maximum=64, value=4)
        self.seed = QSpinBox(minimum=0, maximum=99999, value=1)
        for w in (self.scale, self.rows, self.cols, self.seed):
            w.valueChanged.connect(self._changed)
        f.addRow("Scale", self.scale)
        f.addRow("Rows / columns (bricks, tiles)", self._pair(self.rows, self.cols))
        f.addRow("Seed", self.seed)
        self.tabs.addTab(pr, "Procedural")
        self.tabs.currentChanged.connect(self._changed)
        # shared
        common = QGroupBox("Surface")
        f = QFormLayout(common)
        self.rough = self._slider(0, 100, 65)
        self.normal = self._slider(0, 100, 40)
        self.metal = self._slider(0, 100, 0)
        f.addRow("Roughness", self.rough)
        f.addRow("Normal strength", self.normal)
        f.addRow("Metallic (photo)", self.metal)
        out = QGroupBox("Output")
        f = QFormLayout(out)
        self.name = QLineEdit("My Material")
        self.size = QComboBox()
        self.size.addItems(["512", "1024", "2048", "4096"])
        self.size.setCurrentText("2048")
        self.fmt = QComboBox()
        self.fmt.addItems(["png", "jpg"])
        f.addRow("Name", self.name)
        f.addRow("Resolution", self.size)
        f.addRow("Format", self.fmt)
        left = QVBoxLayout()
        left.addWidget(self.tabs)
        left.addWidget(common)
        left.addWidget(out)
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedSize(320, 320)
        self.preview.setStyleSheet("background:#262626")
        self.maps_preview = QLabel(alignment=Qt.AlignCenter)
        self.maps_preview.setFixedSize(320, 64)
        right = QVBoxLayout()
        right.addWidget(self.preview)
        right.addWidget(self.maps_preview)
        right.addWidget(QLabel("Color, normal, roughness, height, AO", alignment=Qt.AlignCenter))
        right.addStretch(1)
        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(right)
        lay = QVBoxLayout(self)
        lay.addLayout(body)
        bb = QDialogButtonBox()
        self.save_btn = bb.addButton("Create material", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Close)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._kind_changed()
        self.tabs.setCurrentIndex(1)

    def _slider(self, lo, hi, val):
        s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi, value=val)
        s.valueChanged.connect(self._changed)
        return s

    @staticmethod
    def _pair(a, b):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(a)
        l.addWidget(b)
        return w

    def _kind_changed(self):
        k = create_textures.PROCEDURAL[self.kind.currentIndex()]
        a, b = create_textures.PRESET_COLORS[k]
        self.color_a.set_color(a)
        self.color_b.set_color(b)
        self.name.setText(k.title())
        self._changed()

    def _changed(self, *a):
        self.timer.start()

    def _params(self, size):
        rough = self.rough.value() / 100
        nstr = 0.5 + self.normal.value() / 100 * 10
        if self.tabs.currentIndex() == 0:
            path = self.photo.text()
            if not os.path.isfile(path):
                return None
            return lambda: create_textures.from_photo(
                path, size=size, seamless=self.seamless.isChecked(), delight=self.delight.value() / 100,
                height_detail=self.detail.value() / 100, normal_strength=nstr, roughness_base=rough,
                metallic=self.metal.value() / 100, invert_height=self.invert.isChecked())
        k = create_textures.PROCEDURAL[self.kind.currentIndex()]
        return lambda: create_textures.procedural(
            k, size=size, seed=self.seed.value(), scale=self.scale.value(), color_a=self.color_a.color,
            color_b=self.color_b.color, roughness_base=rough, normal_strength=nstr,
            rows=self.rows.value(), cols=self.cols.value())

    def _update_preview(self):
        fn = self._params(256)
        if fn is None:
            self.preview.setText("Choose a photo")
            return
        self.token += 1
        QThreadPool.globalInstance().start(_Job(fn, self.sig, self.token))

    def _preview_done(self, token, result):
        if token != self.token:
            return
        if isinstance(result, Exception):
            self.preview.setText(str(result))
            return
        self.preview.setPixmap(pil_to_pixmap(create_textures.preview_sphere(result, 320)))
        strip = Image.new("RGB", (320, 64))
        maps = [result.basecolor, result.normal, result.roughness, result.height, result.ao]
        for i, m in enumerate(maps):
            arr = (np.clip(m, 0, 1) * 255).astype(np.uint8)
            im = Image.fromarray(arr if arr.ndim == 3 else arr, "RGB" if arr.ndim == 3 else "L")
            strip.paste(im.convert("RGB").resize((64, 64)), (i * 64, 0))
        self.maps_preview.setPixmap(pil_to_pixmap(strip))

    def _save(self):
        size = int(self.size.currentText())
        fn = self._params(size)
        if fn is None:
            QMessageBox.warning(self, "Create", "Choose a photo first.")
            return
        name = "".join(c for c in self.name.text().strip() if c.isalnum() or c in " -_") or "Material"
        folder = os.path.join(self.settings["created_dir"], "Materials", name)
        if os.path.exists(folder) and os.listdir(folder):
            if QMessageBox.question(self, "Create", "'%s' exists. Replace its maps?" % name) != QMessageBox.Yes:
                return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pbr = fn()
            tag = {512: "05K", 1024: "1K", 2048: "2K", 4096: "4K"}[size].replace("05K", "")
            create_textures.save(pbr, folder, name.replace(" ", "_"), self.fmt.currentText(), tag)
        finally:
            QApplication.restoreOverrideCursor()
        self.created.emit(folder)
        QMessageBox.information(self, "Create", "Created %s in\n%s" % (name, folder))


# ------------------------------------------------------------------ create model
class CreateModelDialog(QDialog):
    created = Signal(str)

    def __init__(self, settings: dict, material_rows: list, viewer_factory=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create model")
        self.settings = settings
        self.materials = material_rows
        f = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems(["Primitive", "Heightmap relief (from image)", "Image card (from image)"])
        f.addRow("Type", self.mode)
        self.prim = QComboBox()
        self.prim.addItems([p.title() for p in create_models.PRIMITIVES])
        f.addRow("Shape", self.prim)
        self.image = PathEdit("", folder=False, filt="Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        f.addRow("Image", self.image)
        self.size = QDoubleSpinBox(minimum=0.01, maximum=1000, value=2.0, suffix=" m")
        f.addRow("Size", self.size)
        self.depth = QDoubleSpinBox(minimum=0.0, maximum=100, value=0.2, suffix=" m")
        f.addRow("Relief depth", self.depth)
        self.detail = QSpinBox(minimum=8, maximum=512, value=64)
        f.addRow("Detail", self.detail)
        self.mat = QComboBox()
        self.mat.addItem("(no material)", None)
        for r in material_rows:
            self.mat.addItem(r.name, r.id)
        f.addRow("Material", self.mat)
        self.name = QLineEdit("New Model")
        f.addRow("Name", self.name)
        self.mode.currentIndexChanged.connect(self._mode)
        self.viewer = viewer_factory() if viewer_factory else None
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        left.addLayout(f)
        prev = QPushButton("Preview in 3D")
        prev.clicked.connect(self._preview)
        left.addWidget(prev)
        left.addStretch(1)
        bb = QDialogButtonBox()
        bb.addButton("Create model", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Close)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        left.addWidget(bb)
        lay.addLayout(left)
        if self.viewer is not None:
            self.viewer.setMinimumSize(380, 380)
            lay.addWidget(self.viewer, 1)
        self._mode()
        # live preview: rebuild the mesh a moment after any change (like Create texture)
        self.live = QTimer(self, singleShot=True, interval=300, timeout=lambda: self._preview(quiet=True))
        for sig in (self.mode.currentIndexChanged, self.prim.currentIndexChanged,
                    self.size.valueChanged, self.depth.valueChanged, self.detail.valueChanged,
                    self.mat.currentIndexChanged, self.image.edit.textChanged):
            sig.connect(lambda *_: self.live.start())
        self.live.start()

    def _mode(self):
        m = self.mode.currentIndex()
        self.prim.setEnabled(m == 0)
        self.image.setEnabled(m != 0)
        self.depth.setEnabled(m == 1)

    def _mesh(self):
        m = self.mode.currentIndex()
        if m == 0:
            return create_models.primitive(create_models.PRIMITIVES[self.prim.currentIndex()],
                                           self.size.value(), self.detail.value())
        path = self.image.text()
        if not os.path.isfile(path):
            raise ValueError("Choose an image first.")
        if m == 1:
            return create_models.heightmap_relief(path, self.size.value(), self.depth.value(),
                                                  self.detail.value())
        return create_models.image_card(path, self.size.value())

    def _maps(self):
        maps = {}
        aid = self.mat.currentData()
        if aid:
            r = next((x for x in self.materials if x.id == aid), None)
            if r:
                maps = dict(r.maps)
        if self.mode.currentIndex() == 2 and not maps:
            maps = {"basecolor": self.image.text()}
            img = Image.open(self.image.text())
            if img.mode in ("RGBA", "LA"):
                maps["opacity"] = self.image.text()
        elif self.mode.currentIndex() == 1 and not maps:
            maps = {"basecolor": self.image.text()}
        return maps

    def _preview(self, quiet: bool = False):
        if self.viewer is None or self.viewer.view is None:
            return
        from .viewer import Part
        try:
            pos, nor, uv, idx = self._mesh().arrays()
            maps = self._maps()
        except Exception as exc:
            if not quiet:
                QMessageBox.warning(self, "Create model", str(exc))
            return
        self.viewer.view.set_content([Part(pos, nor, uv, idx)], maps, None)
        if hasattr(self.viewer, "info"):
            self.viewer.info.setText("Preview: %s triangles" % f"{len(idx) // 3:,}")

    def _save(self):
        try:
            mesh = self._mesh()
        except Exception as exc:
            QMessageBox.warning(self, "Create model", str(exc))
            return
        name = "".join(c for c in self.name.text().strip() if c.isalnum() or c in " -_") or "Model"
        safe = name.replace(" ", "_")
        folder = os.path.join(self.settings["created_dir"], "Models", name)
        create_models.write_obj(mesh, folder, safe, self._maps())
        self.created.emit(folder)
        QMessageBox.information(self, "Create model", "Created %s.obj in\n%s" % (safe, folder))


# ------------------------------------------------------------------ MCP + help
def mcp_config_text(resource_dir: str) -> str:
    py = sys.executable
    if os.path.basename(py).lower() == "pythonw.exe":
        py = os.path.join(os.path.dirname(py), "python.exe")
    cfg = {"mcpServers": {"assetloom": {"command": py, "args": ["-m", "assetloom.mcp_server"],
                                        "cwd": resource_dir}}}
    return json.dumps(cfg, indent=2)


class MCPDialog(QDialog):
    def __init__(self, resource_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connect AI assistants (MCP)")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "AssetLoom includes an MCP server, so AI assistants such as Claude Desktop, Claude Code\n"
            "or Cursor can search your library, tag and collect assets, create PBR materials,\n"
            "fetch CC0 assets from Poly Haven / ambientCG and send them into Blender or DAZ Studio.\n\n"
            "Claude Desktop: Settings > Developer > Edit Config, and add this to the file:"))
        self.text = QPlainTextEdit(mcp_config_text(resource_dir))
        self.text.setReadOnly(True)
        self.text.setMinimumHeight(170)
        lay.addWidget(self.text)
        lay.addWidget(QLabel("Claude Code:  claude mcp add assetloom -- \"%s\" -m assetloom.mcp_server"
                             % sys.executable.replace("pythonw", "python")))
        row = QHBoxLayout()
        copy = QPushButton("Copy config")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        row.addWidget(copy)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)


SEARCH_HELP = """
<h3>Pro Search</h3>
<p>Type words to search names, folders and tags. Other spellings are found too: "scifi" finds "Sci-Fi",
"swim suit" finds "Swimsuit", "boots" finds "Boot".
Other words for the same thing are found as well: "sofa" finds couches. Put a word in quotes to find only that one: "sofa".
Combine with filters:</p>
<table cellspacing=6>
<tr><td><b>bikini or swimsuit</b></td><td>has one of the two words (also "bikini|swimsuit")</td></tr>
<tr><td><b>type:material</b> model hdri daz poser</td><td>asset type</td></tr>
<tr><td><b>cat:pose</b> / <b>type:pose</b></td><td>DAZ category (Figure, Wardrobe, Pose, Material Preset...)</td></tr>
<tr><td><b>ext:fbx</b></td><td>has a file of this format</td></tr>
<tr><td><b>res:4k</b></td><td>texture resolution</td></tr>
<tr><td><b>has:normal</b> has:height has:ao</td><td>has this texture map</td></tr>
<tr><td><b>tag:hero</b> / <b>tag:hero,villain</b></td><td>has the tag / has one of the tags</td></tr>
<tr><td><b>author:"DAZ 3D"</b></td><td>DAZ content author</td></tr>
<tr><td><b>maker:meshed</b></td><td>who made it: the author, the store or the folder with that name</td></tr>
<tr><td><b>in:Downloads</b></td><td>folder path contains</td></tr>
<tr><td><b>coll:"Client X"</b></td><td>in a collection</td></tr>
<tr><td><b>color:red</b> or color:#a05030</td><td>dominant color</td></tr>
<tr><td><b>like:"Red Dress"</b></td><td>what "Find items that look like this" (right-click an item) found</td></tr>
<tr><td><b>size&gt;50mb</b> size&lt;1gb</td><td>file size</td></tr>
<tr><td><b>memory&gt;1gb</b> memory&lt;200mb</td><td>graphics memory that a DAZ item needs in a render</td></tr>
<tr><td><b>length&gt;10s</b> length&lt;1m</td><td>how long an animation lasts</td></tr>
<tr><td><b>newer:7d</b> older:1y</td><td>modified date</td></tr>
<tr><td><b>added:7d</b></td><td>new in the library in the last 7 days</td></tr>
<tr><td><b>used:30d</b> / <b>is:unused</b></td><td>sent to Blender or DAZ lately / never</td></tr>
<tr><td><b>note:boots</b> has:note</td><td>words in your own notes</td></tr>
<tr><td><b>is:fav</b></td><td>favorites</td></tr>
<tr><td><b>for:blender</b> / <b>for:daz</b></td><td>what Blender or DAZ Studio can load
(<b>for:blender-only</b>, <b>for:daz-only</b> for what only one of them can)</td></tr>
<tr><td><b>is:missing</b> / <b>is:complete</b></td><td>DAZ items with and without missing files</td></tr>
<tr><td><b>is:adult</b> / <b>-is:adult</b></td><td>only / no adult content</td></tr>
<tr><td><b>is:tileable</b></td><td>seamless textures</td></tr>
<tr><td><b>figure:g9</b> figure:g8f figure:"genesis 8"</td><td>DAZ content made for a figure</td></tr>
<tr><td><b>fits:g8f</b></td><td>DAZ content that a figure can wear or use: for Genesis 8 Female also what is made for 8.1</td></tr>
<tr><td><b>gender:female</b> gender:male</td><td>DAZ content for female / male figures</td></tr>
<tr><td><b>product:"Toon Dino"</b> product:12345</td><td>DAZ product name or SKU</td></tr>
<tr><td><b>store:"daz 3d"</b></td><td>where the product came from</td></tr>
<tr><td><b>rating&gt;=4</b> stars:5</td><td>your star rating</td></tr>
<tr><td><b>type:image</b></td><td>loose images and single maps</td></tr>
<tr><td><b>"red brick"</b></td><td>exact phrase</td></tr>
<tr><td><b>-dirty</b></td><td>exclude a word</td></tr>
<tr><td><b>-cat:pose</b> -in:Downloads -tag:old</td><td>exclude what a filter finds</td></tr>
</table>
<p>Example: <code>oak type:material res:4k has:height -dirty</code></p>
<p>Save any search with the star button to reuse it from the sidebar.</p>
"""


class NewsDialog(QDialog):
    """What changed, for the versions since the user last looked."""

    def __init__(self, text: str, all_of_it: str, parent=None, short: str = ""):
        """``short``: shown first, the rest on request."""
        super().__init__(parent)
        self.setWindowTitle("What's new")
        self.resize(640, 560)
        lay = QVBoxLayout(self)
        self.text = QTextBrowser()
        self.text.setMarkdown(short or text)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.full = QPushButton("Show these updates in full")
        more = QPushButton("Show older versions too")
        self.full.clicked.connect(lambda: (self.text.setMarkdown(text), self.full.hide(), more.setVisible(text != all_of_it)))
        self.full.setVisible(bool(short))
        more.clicked.connect(lambda: (self.text.setMarkdown(all_of_it), more.hide()))
        more.setVisible(text != all_of_it and not short)
        row.addWidget(self.full)
        row.addWidget(more)
        row.addStretch(1)
        b = QPushButton("Close")
        b.clicked.connect(self.accept)
        row.addWidget(b)
        lay.addLayout(row)


class SearchHelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pro Search")
        self.resize(520, 560)
        lay = QVBoxLayout(self)
        t = QTextBrowser()
        t.setHtml(SEARCH_HELP)
        lay.addWidget(t)
        b = QPushButton("Close")
        b.clicked.connect(self.accept)
        lay.addWidget(b)
