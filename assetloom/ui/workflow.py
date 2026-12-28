"""Windows for everyday jobs: install downloaded zips, see what a scene uses, check a wishlist
against the library, and go back to a backup of tags, ratings and collections."""
from __future__ import annotations

import html
import os
import re
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter,
                               QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from shiboken6 import isValid

from .. import APP_NAME, applog, backup, blenderassets, catalog, config, diskuse, gone, missing, owned, saved, sceneindex, sceneuse, texmem, zipinstall
from ..db import Index
from .tools import _Task

GOOD, WARN, BAD, DIM = QColor("#7fc97f"), QColor("#e0b050"), QColor("#e07060"), QColor("#999999")


def size_text(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f %s" % (n, unit) if unit in ("B", "KB") else "%.1f %s" % (n, unit)
        n /= 1024
    return ""


def plural(n: int, one: str, many: str = "") -> str:
    return "%s %s" % ("{:,}".format(n), one if n == 1 else (many or one + "s"))


_RUNNING: dict = {}          # background jobs of the windows here


class _Window(QDialog):
    """A dialog with at most one background job; closing it stops the job."""

    def __init__(self, win, title, w, h):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(title)
        self.resize(w, h)
        self.task = None

    def run(self, work, done, progress=None, item=None):
        # ``finished`` must not name the task: the two would keep each other, and this window, alive for good
        mark, t = object(), _Task(work)
        self.task = _RUNNING[mark] = t
        if item:
            t.sig.item.connect(item)
        if progress:
            t.sig.progress.connect(progress)

        def finished(res):
            if self.task is _RUNNING.get(mark):
                self.task = None
            QTimer.singleShot(2000, lambda: _RUNNING.pop(mark, None))     # its thread is done with it by then
            if isValid(self):
                done(res)
        t.sig.done.connect(finished)
        QThreadPool.globalInstance().start(t)

    def busy(self) -> bool:
        return self.task is not None


# ------------------------------------------------------------------ install zips
class InstallDialog(_Window):
    STATE = {zipinstall.NEW: ("Not installed", None), zipinstall.INSTALLED: ("Installed", GOOD),
             zipinstall.PARTLY: ("Partly installed", WARN), zipinstall.CHANGED: ("Another version is installed", WARN)}

    def __init__(self, win, paths=(), roots=None, look=True, ready=False):
        """``ready``: the paths were chosen already, so they are ticked and not unpacked to look at them."""
        super().__init__(win, "Install downloads", 1100, 680)
        self.roots = roots if roots is not None else win.install_libraries()
        self.wanted = win.missing_file_paths()
        win.items_completed.connect(self._completed)
        win.new_checked.connect(self._checked)
        self.packages: list = []
        self.installed: list = []            # records made while this window was open
        self.fresh: set = set()              # what was installed just now stays in the list
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        page = QWidget()
        v = QVBoxLayout(page)
        top = QHBoxLayout()
        self.where = QLabel()
        self.where.setTextFormat(Qt.RichText)
        self.where.linkActivated.connect(lambda _h: self.open_folder())
        self.b_change = QPushButton("Change...")
        self.b_change.setToolTip("Choose the folder you save your downloads to. AssetLoom remembers it.")
        self.b_change.clicked.connect(self.pick_folder)
        line = QHBoxLayout()
        line.addWidget(self.where, 1)
        line.addWidget(self.b_change)
        v.addLayout(line)
        self.b_downloads = QPushButton("Look again")
        self.b_downloads.setToolTip("Lists every download in this folder and shows which are installed already")
        self.b_downloads.clicked.connect(self.look)
        self.b_add = QPushButton("Add files...")
        self.b_add.clicked.connect(self.pick_files)
        top.addWidget(self.b_downloads)
        top.addWidget(self.b_add)
        self.hide_done = QCheckBox("Hide what is installed already")
        self.hide_done.setChecked(True)
        self.hide_done.toggled.connect(self.fill)
        top.addWidget(self.hide_done)
        self.b_clean = QPushButton("Clear out installed downloads")
        self.b_clean.setToolTip("Moves the downloads that are completely in your library already to the Recycle Bin")
        self.b_clean.clicked.connect(self.clean)
        self.b_clean.hide()
        top.addWidget(self.b_clean)
        top.addStretch(1)
        top.addWidget(QLabel("Install into"))
        self.root_combo = QComboBox()
        for r in self.roots:
            self.root_combo.addItem(r, r)
        self.root_combo.setMinimumWidth(240)
        top.addWidget(self.root_combo)
        v.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Product", "Status", "Files", "Size", "Download"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        for i, w in ((0, 270), (2, 60), (3, 80), (4, 150)):
            self.tree.setColumnWidth(i, w)
        self.tree.itemChanged.connect(lambda *_a: self._count())
        v.addWidget(self.tree, 1)
        self.replace = QCheckBox("Also copy over files that another product put there or shares")
        self.replace.setToolTip("Files of the same asset are always copied over, and so are broken ones.\n"
                                "The old files are kept, so Undo brings them back.")
        v.addWidget(self.replace)
        self.tidy = QCheckBox("When a download is completely in the library, move it from the downloads folder to the "
                              "Recycle Bin")
        self.tidy.setToolTip("AssetLoom first checks every file it installed. A download that failed, or that is only "
                             "partly installed, stays where it is.")
        self.tidy.setChecked(bool(win.settings.get("remove_installed", True)))
        self.tidy.toggled.connect(self._tidy_changed)
        v.addWidget(self.tidy)
        line = QHBoxLayout()
        line.setContentsMargins(24, 0, 0, 0)
        self.copy_to = QLabel()
        self.copy_to.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.b_copy_to = QPushButton("Change...")
        self.b_copy_to.setToolTip("Choose a folder, for example on your server")
        self.b_copy_to.clicked.connect(self.pick_copy_folder)
        self.b_no_copy = QPushButton("Don't copy")
        self.b_no_copy.clicked.connect(lambda: self._copy_folder(""))
        for w in (self.copy_to, self.b_copy_to, self.b_no_copy):
            line.addWidget(w)
        line.addStretch(1)
        v.addLayout(line)
        self._show_copy_folder()
        self.result = QTextBrowser()
        self.result.setOpenExternalLinks(True)
        self.result.setMaximumHeight(190)
        self.result.hide()
        v.addWidget(self.result)
        self.info = QLabel("Save your downloads to the folder above, or drop .zip, .rar or .7z files here. Products that you unpacked there yourself are listed too. DAZ products go "
                           "into the library; textures and models go into your AssetLoom downloads folder.")
        self.info.setWordWrap(True)
        self.info.linkActivated.connect(self._info_link)
        v.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.hide()
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.b_show = QPushButton("Show what was added")
        self.b_show.setToolTip("Closes this window and lists the new items")
        self.b_show.clicked.connect(self.show_new)
        self.b_show.hide()
        row.addWidget(self.b_show)
        row.addStretch(1)
        self.b_stop = QPushButton("Stop")
        self.b_stop.clicked.connect(self.stop)
        self.b_stop.hide()
        self.b_go = QPushButton("Install")
        self.b_go.clicked.connect(lambda: self.install())
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.b_stop, self.b_go, close):
            row.addWidget(b)
        v.addLayout(row)
        self.tabs.addTab(page, "Install")
        page = QWidget()
        v = QVBoxLayout(page)
        self.history = QTreeWidget()
        self.history.setHeaderLabels(["Product", "When", "Files added", "Library"])
        self.history.setRootIsDecorated(False)
        self.history.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.history.setColumnWidth(1, 140)
        self.history.setColumnWidth(3, 300)
        v.addWidget(self.history, 1)
        self.b_undo = QPushButton("Undo this install (files go to the Recycle Bin)")
        self.b_undo.clicked.connect(self.undo)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.b_undo)
        v.addLayout(row)
        self.tabs.addTab(page, "Installed with AssetLoom")
        self.setAcceptDrops(True)
        self._fill_history()
        self._count()
        self._show_folder()
        self._ready = {os.path.normcase(p) for p in paths} if ready else set()
        if paths:
            self.load(list(paths), look=not ready)
        elif look:
            self.look()

    # finding zips
    def dragEnterEvent(self, e):
        if dropped_archives(e.mimeData()) and not self.busy():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load(dropped_archives(e.mimeData()))

    def pick_files(self):
        got, _ = QFileDialog.getOpenFileNames(self, "Choose downloads", self._start_dir(),
                                              "Downloads (*.zip *.rar *.7z)")
        if got:
            self.load(got)

    def _tidy_changed(self, on):
        self.win.settings["remove_installed"] = bool(on)
        config.save(self.win.settings)

        self._show_copy_folder()

    def _copy_dir(self):
        return self.win.settings.get("install_copy_to") or ""

    def _show_copy_folder(self):
        to = self._copy_dir()
        self.copy_to.setText("Before that, copy it to %s" % to if to else "No copy is made before that")
        self.copy_to.setToolTip("The download only leaves your downloads folder when its copy there is complete." if to else "")
        for w in (self.copy_to, self.b_copy_to):
            w.setVisible(self.tidy.isChecked())
        self.b_no_copy.setVisible(bool(to) and self.tidy.isChecked())

    def _copy_folder(self, folder):
        self.win.settings["install_copy_to"] = folder
        config.save(self.win.settings)
        self._show_copy_folder()

    def pick_copy_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for the copies", self._copy_dir())
        if d:
            self._copy_folder(os.path.normpath(d))

    def _start_dir(self):
        return zipinstall.downloads_folder(self.win.settings)

    def _show_folder(self):
        d = self._start_dir()
        self.where.setText("Downloads folder: <a style='color:#8ab4f8' href='open'>%s</a>%s" % (
            html.escape(os.path.normpath(d)), "" if os.path.isdir(d) else " <b>(not found)</b>"))
        self.where.setToolTip("Save your DAZ downloads here. Click to open the folder.")

    def open_folder(self):
        if os.path.isdir(self._start_dir()):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._start_dir()))

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with downloads", self._start_dir())
        if not d:
            return
        self.win.settings["install_from"] = d
        config.save(self.win.settings)
        for p in self.packages:
            zipinstall.forget(p)
        self.packages = []
        self.fill()
        self._show_folder()
        self.look()

    def look(self):
        """List what is in the downloads folder now."""
        if self.busy():
            return
        d = self._start_dir()
        gone = [p for p in self.packages if not os.path.exists(p.path)]
        for p in gone:
            zipinstall.forget(p)
        self.packages = [p for p in self.packages if p not in gone]
        got = zipinstall.find_archives(d) + zipinstall.find_folders(d, self.roots) + zipinstall.unfinished(d)
        self.load(got, look=False)
        if not self.busy():
            self.fill()
            if not got:
                self.info.setText("No downloads in this folder yet. Save .zip, .rar or .7z files there, or choose "
                                  "another folder with Change." if os.path.isdir(d) else
                                  "This folder was not found. Choose the folder you save downloads to with Change.")

    def load(self, paths, look=True):
        """Read the downloads in the background and list them with their status. ``look``: also unpack
        .rar and .7z to see what is in them (a whole folder of them would take too long)."""
        if self.busy():
            return
        have = {os.path.normcase(p.path) for p in self.packages}
        paths = [p for p in paths if os.path.normcase(p) not in have]
        if not paths:
            return
        roots = list(self.roots)
        other = self.win.settings.get("downloads_dir") or ""

        def work(task):
            folders, out, before = zipinstall.Folders(), [], zipinstall.installed_files()
            for i, p in enumerate(paths):
                if task.stop:
                    break
                pkg = zipinstall.read_zip(p)
                if pkg.kind == "packed" and look:
                    pkg = zipinstall.open_packed(p)
                if pkg.kind == "packed" and zipinstall.was_installed(p, before):
                    pkg.status = zipinstall.INSTALLED
                elif zipinstall.peek(pkg).entries and pkg.kind != "bad":
                    zipinstall.compare(pkg, [other] if pkg.kind == "other" else roots, folders)
                out.append(pkg)
                task.sig.progress.emit(i + 1, len(paths))
            return out
        self._working("Reading %s..." % plural(len(paths), "download"))
        self.run(work, self._loaded, self._progress)

    def _loaded(self, res):
        self._idle()
        if isinstance(res, Exception):
            self.info.setText("Could not read the downloads: %s" % res)
            return
        self.packages += res
        self.fill()
        tally = {k: sum(1 for p in self.packages if p.kind != "bad" and p.status == k) for k in self.STATE}
        bad = sum(1 for p in self.packages if p.kind == "bad")
        bits = [plural(len(self.packages), "file"), "%d not installed" % tally[zipinstall.NEW],
                "%d installed" % tally[zipinstall.INSTALLED]]
        if tally[zipinstall.PARTLY] + tally[zipinstall.CHANGED]:
            bits.append("%d partly or another version" % (tally[zipinstall.PARTLY] + tally[zipinstall.CHANGED]))
        if bad:
            bits.append("%d can't be used" % bad)
        self.info.setText(", ".join(bits) + ". Tick what you want and press Install.")

    def fill(self):
        ticked = {id(p) for p in self._ticked()}
        shown = {id(it.data(0, Qt.UserRole)) for it in self._rows()}
        self.tree.blockSignals(True)
        self.tree.clear()
        for p in self.packages:
            if p.kind != "bad" and p.status == zipinstall.INSTALLED and self.hide_done.isChecked() \
                    and p.path not in self.fresh:
                continue
            text, color = (p.problem, BAD) if p.kind == "bad" else self.STATE[p.status]
            if p.kind == "packed" and p.entries:
                pass                         # its list of files says as much as that of a zip
            elif p.kind == "packed" and p.status == zipinstall.INSTALLED:
                text = "Installed with AssetLoom"
            elif p.kind == "packed":
                text = "%s: tick it to unpack and install" % os.path.splitext(p.path)[1][1:].upper()
            if (p.broken or p.damaged) and not p.failed:
                bits = [plural(len(p.broken), "product")] if p.broken else []
                bits += [plural(len(p.damaged), "damaged file")] if p.damaged else []
                text = ("Installed" if p.path in self.fresh else text) + ", except " + " and ".join(bits)
                color = WARN
            if p.failed:
                text, color = "Failed: " + p.failed, BAD
            fills = 0 if p.failed else zipinstall.fills(p, self.wanted) if p.status != zipinstall.INSTALLED else 0
            if fills:
                text += ", has %s of your missing files" % "{:,}".format(fills)
            if p.kind != "bad" and p.status == zipinstall.PARTLY and not (p.failed or p.broken or p.damaged):
                text += " (%d of %d files)" % (p.have, len(p.entries))
            it = QTreeWidgetItem([p.name, text, "{:,}".format(len(p.entries)) if p.entries else "",
                                  size_text(p.size) if p.entries else "", os.path.basename(p.path)])
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(4, p.path + ("\nA folder that you unpacked. It stays when the product is installed." if os.path.isdir(p.path) else ""))
            tip = text
            if p.failed:
                tip += "\nTick it and press Install to try again."
            elif p.broken:
                tip = text + "".join("\n%s: %s" % tuple(b) for b in p.broken)
            elif p.kind == "other":
                tip = "Not DAZ content: goes into your AssetLoom downloads folder"
                it.setText(1, text + " (textures / models)")
            elif p.found_in:
                tip += "\nin " + p.found_in
            it.setToolTip(1, tip)
            if len(p.parts) > 1:
                it.setToolTip(0, "%d products in it:\n%s" % (len(p.parts), "\n".join(p.parts)))
            if p.removed:
                text = "Installed, download %smoved to the Recycle Bin" % ("copied and " if p.copied else "")
                it.setText(1, text)
                if p.copied:
                    text += "\nThe copy is in " + p.copied
                it.setToolTip(1, text)
            if color is not None:
                it.setForeground(1, color)
            if p.kind != "bad" and not p.removed:
                on = id(p) in ticked if id(p) in shown else os.path.normcase(p.path) in self._ready or (
                    p.status == zipinstall.NEW and (p.kind != "packed" or p.entries) and len(self.packages) <= 10)
                it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self._count()

    def _rows(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _ticked(self):
        return [it.data(0, Qt.UserRole) for it in self._rows() if it.checkState(0) == Qt.Checked]

    def _count(self):
        n = len(self._ticked())
        old = 0 if self.busy() else len(self._old_ones())
        self.b_clean.setVisible(bool(old))
        self.b_clean.setText("Clear out %s" % plural(old, "installed download"))
        self.b_go.setText("Install %s" % plural(n, "product") if n else "Install")
        self.b_go.setEnabled(bool(n) and not self.busy())

    # working
    def _working(self, text):
        self.info.setText(text)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.b_stop.show()
        for b in (self.b_go, self.b_clean, self.b_add, self.b_downloads, self.b_change, self.b_undo, self.root_combo, self.replace):
            b.setEnabled(False)

    def _idle(self):
        self.bar.hide()
        self.b_stop.hide()
        for b in (self.b_clean, self.b_add, self.b_downloads, self.b_change, self.b_undo, self.root_combo, self.replace):
            b.setEnabled(True)
        self._count()

    def _progress(self, i, n):
        self.bar.setRange(0, n)
        self.bar.setValue(i)

    def stop(self):
        if self.task:
            self.task.stop = True
            self.info.setText("Stopping...")

    def _old_ones(self):
        """Downloads in the downloads folder that were installed before."""
        top = os.path.normcase(os.path.realpath(self._start_dir())).rstrip("\\/") + os.sep
        return [p for p in self.packages if p.status == zipinstall.INSTALLED and p.kind in ("daz", "packed")
                and not p.removed and not p.stays and os.path.isfile(p.path) and os.path.normcase(os.path.realpath(p.path)).startswith(top)]

    def clean(self):
        old = self._old_ones()
        names = "\n".join("\u2022 " + os.path.basename(p.path) for p in old[:12])
        if len(old) > 12:
            names += "\n\u2026 and %d more" % (len(old) - 12)
        if old and QMessageBox.question(
                self, APP_NAME, "Move %s to the Recycle Bin?\n\n%s\n\nEach one is compared with your library first. "
                "One that is not completely in it stays.%s" % (
                    plural(len(old), "installed download"), names,
                    "\n\nBefore that, each one is copied to %s." % self._copy_dir() if self._copy_dir() else "")
                ) == QMessageBox.Yes:
            self.install(old)

    def install(self, again=None):
        """Install what is ticked. ``again``: downloads that were installed before, to be checked and removed."""
        todo = again or self._ticked()
        root = self.root_combo.currentData()
        if any(p.kind in ("daz", "packed") for p in todo) and not root:
            QMessageBox.information(self, APP_NAME, "No DAZ content library is known yet. Use File > Find DAZ "
                                    "content libraries first.")
            return
        if root:
            self.win.settings["install_library"] = root
            config.save(self.win.settings)
        other = self.win.settings["downloads_dir"]
        # clearing out only compares, installing copies over what belongs to the same asset
        replace = False if again else True if self.replace.isChecked() else "own"
        self._rows_of = {id(it.data(0, Qt.UserRole)): it for it in self._rows()}

        def weight(p):
            try:
                return (p.size if os.path.isdir(p.path) else os.path.getsize(p.path)) or 1
            except OSError:
                return 1
        tidy, folder, copy_to = bool(again) or self.tidy.isChecked(), self._start_dir(), self._copy_dir()
        weights = [weight(p) for p in todo]
        total = sum(weights)

        def work(task):
            done, failed, before = [], [], 0
            for i, p in enumerate(todo):
                if task.stop:
                    break
                p.failed, packed, last = "", p.kind == "packed", [-1]

                def step(f, start=0.4 if packed else 0.0, before=before, i=i, p=p, last=last):
                    pct = int(100 * f)
                    if pct != last[0]:       # a signal for every megabyte would only slow it down
                        last[0] = pct
                        task.sig.item.emit((i, len(todo), p, "Installing: %d%%" % pct))
                        task.sig.progress.emit(int(1000 * (before + (start + f * (1 - start)) * weights[i]) / total), 1000)
                try:
                    if packed:
                        task.sig.item.emit((i, len(todo), p, "Unpacking..."))
                        vars(p).update(vars(zipinstall.open_packed(p.path)))
                        if task.stop:
                            raise zipinstall.Cancelled("Cancelled")
                    step(0.0)
                    rec = zipinstall.install(p, root if p.kind == "daz" else other, replace, progress=step,
                                             cancelled=lambda: task.stop)
                    done.append((p, rec))
                    p.broken = rec["broken"]
                    if tidy and zipinstall.in_folder(p.path, folder):     # one from the server stays there
                        task.sig.item.emit((i, len(todo), p, "Checking..."))
                        zipinstall.forget(p)

                        def copy(path, i=i, p=p, last=[-1]):
                            def far(f):
                                if int(100 * f) != last[0]:
                                    last[0] = int(100 * f)
                                    task.sig.item.emit((i, len(todo), p, "Copying to %s: %d%%" % (copy_to, last[0])))
                            return zipinstall.keep_copy(path, copy_to, far, lambda: task.stop)
                        p.stays = zipinstall.all_there(rec, p.skipped) or zipinstall.remove_download(
                            p.path, folder, copy=copy if copy_to else None)
                        p.removed = not p.stays
                        p.copied = copy_to if p.removed else ""
                        applog.log("install: %s: %s" % (os.path.basename(p.path), "download stays, " + p.stays
                                                        if p.stays else ("copied to %s, " % copy_to if copy_to else "")
                                                        + "download moved to the Recycle Bin"))
                    if p.broken:
                        applog.log("install: %s: %s" % (os.path.basename(p.path), zipinstall.all_there(rec)))
                    task.sig.item.emit((i, len(todo), p, "Installed" if not p.broken else
                                        "Installed, except " + plural(len(p.broken), "product")))
                except zipinstall.Cancelled:
                    zipinstall.forget(p)
                    if packed:
                        vars(p).update(vars(zipinstall.read_zip(p.path)))
                    break
                except Exception as exc:     # the others are still installed
                    why = zipinstall.reason(exc)
                    applog.log("install failed: %s: %s" % (os.path.basename(p.path), why))
                    zipinstall.forget(p)
                    if packed:               # so it can be tried again
                        vars(p).update(vars(zipinstall.read_zip(p.path)))
                    p.failed = why
                    failed.append((p, why))
                    task.sig.item.emit((i, len(todo), p, "Failed: " + why))
                before += weights[i]
                task.sig.progress.emit(int(1000 * before / total), 1000)
                zipinstall.forget(p)
            return done, failed, task.stop
        self.result.hide()
        self._working("Installing %s..." % plural(len(todo), "product"))
        for p in todo:
            self._mark(p, "Waiting")
        self.run(work, self._installed, self._progress, item=self._step)

    def _mark(self, p, text):
        it = self._rows_of.get(id(p))
        if it is None:
            return
        self.tree.blockSignals(True)
        it.setText(0, p.name)
        it.setText(1, text)
        it.setToolTip(1, text)
        it.setForeground(1, GOOD if text == "Installed" else BAD if text.startswith("Failed") else
                         DIM if text == "Waiting" else WARN)
        self.tree.blockSignals(False)

    def _step(self, what):
        """One download went a step further: say so on its line, and name it below."""
        i, n, p, text = what
        self._mark(p, text)
        it = self._rows_of.get(id(p))
        if it is not None and text.startswith(("Unpacking", "Installing: 0%")):
            self.tree.scrollToItem(it)
        if text.startswith(("Unpacking", "Installing", "Copying")) and self.task and not self.task.stop:
            self.info.setText("%d of %d: %s. %s" % (i + 1, n, p.name, text))

    def _installed(self, res):
        if isinstance(res, Exception):
            self._idle()
            self.info.setText("Installing failed: %s" % res)
            return
        done, failed, stopped = res
        for p, rec in done:
            self.installed.append(rec)
            self.fresh.add(p.path)
            p.damaged = rec["damaged"]
            p.status = zipinstall.PARTLY if rec["broken"] or rec["damaged"] else \
                zipinstall.CHANGED if zipinstall.really_kept(rec) else zipinstall.INSTALLED
            p.have, p.found_in = len(p.entries), rec["root"]
        self._idle()
        self.fill()
        self._fill_history()
        binned = sum(1 for p, _rec in done if p.removed)
        text = "%s installed%s." % (plural(len(done), "download"), ", %d not" % len(failed) if failed else "")
        if binned:
            text += " %s %smoved to the Recycle Bin." % ("One was" if binned == 1 else "%d were" % binned, "copied to %s and " % self._copy_dir()
                                                         if any(p.copied for p, _rec in done) else "")
        over = sum(len(rec["replaced"]) for _p, rec in done)
        if over:
            text += " %s copied over an older one; Undo brings %s back." % (
                "1 file was" if over == 1 else "%s files were" % "{:,}".format(over), "it" if over == 1 else "them")
        if stopped:
            text += " Stopped; the product that was being installed was taken out again."
        self.info.setText(text)
        notes = [self._note(p, rec) for p, rec in done] + [self._note(p, None, why) for p, why in failed]
        self.result.setHtml("".join(n for n in notes if n))
        self.result.setVisible(any(notes))
        new = [rec for _p, rec in done if rec["created"] or rec["replaced"]]
        if new:
            self.b_show.show()
            self.win.after_install(new)

    def _completed(self, n: int):
        """Items in the library that were waiting for what was just installed."""
        if self.isVisible() and self.installed:
            self.done_items = getattr(self, "done_items", 0) + n
            said = "<span style='color:#7ec87e'>%s in your library that missed files %s complete now.</span>" % (
                plural(self.done_items, "item"), "is" if self.done_items == 1 else "are")
            self._say(done=said)

    def _checked(self, n: int, need: dict):
        """The new items themselves: do they have all they need?"""
        if not (self.isVisible() and self.installed):
            return
        self.new_need, bad = need, len(need["missing"])
        if not bad:
            self._say(new="<span style='color:#7ec87e'>Checked: %s</span>" % (
                "the new item has every file it needs." if n == 1 else
                "all {:,} new items have every file they need.".format(n)))
            return
        text = "%s still miss%s files." % ("The new item" if n == 1 else "{:,} of the {:,} new items".format(bad, n),
                                           "es" if bad == 1 else "")
        names = need["products"]
        if names:
            text += " To get: %s%s." % (", ".join("<b>%s</b>" % html.escape(x) for x, _k in names[:3]),
                                        " and %d more" % (len(names) - 3) if len(names) > 3 else "")
        links = [("show", "Show %s" % ("it" if bad == 1 else "them")), ("wanted", "Find where to get %s" % (
            "it" if len(names) == 1 else "them"))] if names else [("show", "Show %s" % ("it" if bad == 1 else "them"))]
        if need["fixable"]:
            links.append(("fix", "Fix %s without a download" % plural(len(need["fixable"]), "item")))
        self._say(new="<span style='color:#e0a040'>%s</span> %s" % (
            text, " \u00b7 ".join("<a style='color:#6fb1ff' href='%s'>%s</a>" % x for x in links)))

    def _say(self, **lines):
        """Lines under what the install itself said."""
        base = self.info.text().split("<br><span")[0]
        if base != getattr(self, "_said_under", None):   # another install since: its own lines
            self._said_under, self._said = base, {}
        self._said.update(lines)
        self.info.setText("<br>".join([base] + [self._said[k] for k in ("done", "new") if k in self._said]))

    def _info_link(self, href: str):
        from . import viewstate
        if href == "show":
            viewstate.show_picked(self.win, self.new_need["missing"], "New items that still need files")
            self.accept()
        elif href == "wanted":
            self.accept()
            self.win.show_wanted_products()
        elif href == "fix":
            self.win._fix_clicked()

    def _note(self, p, rec, why="") -> str:
        """What to know and do about one download, or '' when all went well."""
        lines, again, e = [], [], html.escape
        if why:
            lines.append("<span style='color:#e07060'>Not installed.</span> " + e(why))
            again.append(why)
        else:
            for name, reason in rec["broken"]:
                lines.append("<b>%s</b> in it was not installed. %s" % (e(name), e(reason)))
                again.append(name)
            if rec["damaged"]:
                n = len(rec["damaged"])
                lines.append("%s broken in the download and left out: %s.<br>Everything else is installed. Download it "
                             "again and install it to get %s." % (
                                 "1 file is" if n == 1 else "%d files are" % n,
                                 e(", ".join(f.rsplit("/", 1)[-1] for f in rec["damaged"][:6])) + (
                                     " and %d more" % (n - 6) if n > 6 else ""), "it" if n == 1 else "them"))
                again += rec["damaged_in"] or [os.path.basename(p.path)]
            if rec.get("mended"):
                n = len(rec["mended"])
                lines.append("%s damaged in the download. AssetLoom repaired %s and checked the result: %s." % (
                    "1 file was" if n == 1 else "%d files were" % n, "it" if n == 1 else "them",
                    e(", ".join(f.rsplit("/", 1)[-1] for f in rec["mended"][:6]))))
            kept = zipinstall.really_kept(rec)
            if kept:
                lines.append("%s different from yours, and yours %s kept: %s.<br>" % (
                                 "1 file is" if len(kept) == 1 else "%d files are" % len(kept),
                                 "was" if len(kept) == 1 else "were",
                                 e(", ".join(k.rsplit("/", 1)[-1] for k in kept[:4])) + (
                                     " and %d more" % (len(kept) - 4) if len(kept) > 4 else "")) + (
                    "Another product put %s there or shares the folder. It works as it is. To take what is in the "
                    "download instead, tick <i>Also copy over</i> above and install it again." % (
                        "it" if len(kept) == 1 else "them") if rec.get("asked") else
                    "Install it again to take what is in the download."))
            if p.stays and not rec["broken"] and not rec["damaged"] and not kept:
                lines.append("Installed. The download stays in the folder: %s." % e(p.stays))
        numbers = {m for t in again for m in re.findall(r"\bIM(\d{8})-", t)}
        for m in sorted(numbers):
            lines.append("If it is yours, get it again from <a href='%s'>your DAZ Product Library</a>." % e(
                gone.from_account({"sku": str(int(m)), "store": "DAZ 3D"})[0][1]))
        if not lines:
            return ""
        return "<p style='margin:0 0 8px 0'><b>%s</b><br>%s</p>" % (e(p.name), "<br>".join(lines))

    def show_new(self):
        from . import viewstate
        viewstate.show_added(self.win)
        self.accept()

    # history
    def _fill_history(self):
        self.history.clear()
        for rec in zipinstall.installs():
            it = QTreeWidgetItem([rec["name"], time.strftime("%Y-%m-%d %H:%M", time.localtime(rec["time"])),
                                  "{:,}".format(len(rec["created"])), rec["root"]])
            it.setData(0, Qt.UserRole, rec)
            it.setToolTip(0, rec["zip"])
            if not rec.get("done"):
                it.setText(1, "interrupted")
                it.setForeground(1, WARN)
            self.history.addTopLevelItem(it)

    def undo(self):
        it = self.history.currentItem()
        if it is None or self.busy():
            return
        rec = it.data(0, Qt.UserRole)
        if QMessageBox.question(self, APP_NAME, "Take \"%s\" out of the library?\n\n%s it added go to the Recycle "
                                "Bin. Files you changed since, or that a later install also uses, stay." % (
                                    rec["name"], plural(len(rec["created"]), "file"))) != QMessageBox.Yes:
            return
        self._working("Removing %s..." % rec["name"])
        self.b_stop.hide()
        self.run(lambda _t: zipinstall.undo(rec), lambda res: self._undone(rec, res))

    def _undone(self, rec, res):
        self._idle()
        self._fill_history()
        if isinstance(res, Exception):
            QMessageBox.warning(self, APP_NAME, "Could not undo it completely: %s" % res)
            return
        text = "%s removed" % plural(res["removed"], "file")
        if res["restored"]:
            text += ", %d older put back" % res["restored"]
        if res["left"]:
            text += ", %d left in place" % len(res["left"])
        self.win.statusBar().showMessage(text, 8000)
        for p in self.packages:
            if os.path.normcase(p.path) == os.path.normcase(rec["zip"]):
                p.status, p.have = zipinstall.NEW, 0
        self.fill()
        self.win.after_install([rec])

    def closeEvent(self, e):
        if self.busy() and self.b_stop.isVisible() and self.tabs.currentIndex() == 0 and self.task:
            self.task.stop = True
        elif not self.busy():
            for p in self.packages:
                zipinstall.forget(p)
        super().closeEvent(e)


def dropped_archives(mime) -> list[str]:
    if not mime.hasUrls():
        return []
    return [u.toLocalFile() for u in mime.urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(zipinstall.ARCHIVES)]


# ------------------------------------------------------------------ what a scene uses
class SceneDialog(_Window):
    def __init__(self, win, paths=()):
        super().__init__(win, "What does this scene use?", 900, 640)
        self.paths: list[str] = []
        self.uses: list = []
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        b = QPushButton("Open scenes...")
        b.clicked.connect(self.pick)
        top.addWidget(b)
        self.scene_label = QLabel("Choose one or more saved DAZ scenes (.duf). They are only read, not changed.")
        self.scene_label.setWordWrap(True)
        top.addWidget(self.scene_label, 1)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Product", "By", "Files used", "Status", "Graphics memory"])
        self.tree.headerItem().setToolTip(4, texmem.HINT)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 170)
        self.tree.setColumnWidth(3, 170)
        self.tree.setColumnWidth(4, 120)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(self._open_item)
        lay.addWidget(self.tree, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.b_coll = QPushButton("Make a collection of these items...")
        self.b_coll.setToolTip("Keeps everything this scene uses together in the sidebar")
        self.b_coll.clicked.connect(self.make_collection)
        self.b_copy = QPushButton("Copy product list")
        self.b_copy.setToolTip("For the credits of a render, or to rebuild the scene on another computer")
        self.b_copy.clicked.connect(self.copy)
        self.b_lighter = QPushButton("Make a lighter copy...")
        self.b_lighter.setToolTip("Makes a copy of this scene with smaller pictures, which takes less graphics memory in a render")
        self.b_lighter.clicked.connect(lambda: self.win.make_lighter(self.paths[0]))
        row.addWidget(self.b_coll)
        row.addWidget(self.b_copy)
        row.addWidget(self.b_lighter)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        self._buttons()
        if paths:
            self.load(list(paths))

    def _buttons(self):
        self.b_copy.setEnabled(bool(self.uses))
        self.b_lighter.setEnabled(len(self.paths) == 1 and any(u.memory.get("largest", (0,))[0] > 1024 for u in self.uses))
        self.b_coll.setEnabled(any(u.items for u in self.uses))

    def pick(self):
        start = self.win.settings.get("scenes_dir") or next(iter(self.win.daz_library_roots()), "")
        got, _ = QFileDialog.getOpenFileNames(self, "Choose DAZ scenes", start, "DAZ files (*.duf)")
        if got:
            self.win.settings["scenes_dir"] = os.path.dirname(got[0])
            config.save(self.win.settings)
            self.load(got)

    def load(self, paths):
        if self.busy():
            return
        self.paths = paths
        self.scene_label.setText("Reading %s..." % plural(len(paths), "scene"))
        roots, vaults = self.win.missing_roots(), self.win.morph_vaults()

        def work(task):
            from ..morphpacks import Parked
            index = Index(config.DB_PATH)
            try:
                res = missing.Resolver(roots)
                parked = Parked(vaults)
                uses = sceneuse.merge([sceneuse.read_scene(index, p, res, parked) for p in paths])
                for u in uses:
                    u.memory = texmem.of_files(u.files, res)
                texmem.card()
                return uses
            finally:
                index.conn.close()
        self.run(work, self._loaded)

    def _loaded(self, res):
        names = ", ".join(os.path.splitext(os.path.basename(p))[0] for p in self.paths[:4])
        if len(self.paths) > 4:
            names += " and %d more" % (len(self.paths) - 4)
        self.scene_label.setText("<b>%s</b>" % html.escape(names))
        if isinstance(res, Exception):
            self.info.setText("Could not read it: %s" % res)
            return
        self.uses = res
        self.tree.clear()
        for u in res:
            state, color = "Installed", GOOD
            if u.missing:
                state, color = "%s missing" % plural(len(u.missing), "file"), BAD
            elif u.parked:
                state, color = "In a parked morph pack", WARN
            it = QTreeWidgetItem([u.product, u.vendor, "{:,}".format(len(u.files)), state,
                                  texmem.size_text(u.memory["bytes"]) if u.memory.get("count") else ""])
            it.setForeground(3, color)
            it.setToolTip(4, texmem.text(u.memory) if u.memory.get("count") else "")
            it.setData(0, Qt.UserRole, u)
            for r in self.win.index.get_many(u.items[:40]):
                c = QTreeWidgetItem([r.name, "", "", r.subtype])
                c.setData(0, Qt.UserRole + 1, r.id)
                c.setToolTip(0, r.primary_path)
                c.setForeground(3, DIM)
                it.addChild(c)
            for f in u.missing[:60]:
                c = QTreeWidgetItem([f, "", "", "missing"])
                c.setForeground(3, BAD)
                it.addChild(c)
            self.tree.addTopLevelItem(it)
        gone = [u for u in res if u.missing]
        n = sum(1 for u in res if u.product != "Other files")
        text = "Uses %s." % plural(n, "product")
        if gone:
            text += (" %s missing files: right-click one to search the stores for it."
                     % ("1 has" if len(gone) == 1 else "%d have" % len(gone)))
        elif res:
            text += " Everything it needs is installed."
        else:
            text = "This file doesn't use any other files."
        self.info.setText(text + self._memory_text(res))
        self._buttons()

    def _memory_text(self, uses) -> str:
        """What the pictures of all products take in a render, next to what the graphics card has."""
        got = [u for u in uses if u.memory.get("count")]
        if not got:
            return ""
        total = sum(u.memory["bytes"] for u in got)
        name, has = texmem.card()
        most = max(got, key=lambda u: u.memory["bytes"])
        text = "\n%s %s of graphics memory in a render, or about %s with DAZ Studio's texture compression%s." % (
            "Its pictures take" if len(self.paths) == 1 else "The pictures of these scenes together take",
            texmem.size_text(total), texmem.size_text(total // texmem.PACKED),
            "; your %s has %s" % (name, texmem.size_text(has)) if has else "")
        if len(got) > 1:
            text += " Most of it is for %s (%s)." % (most.product, texmem.size_text(most.memory["bytes"]))
        return text

    def _open_item(self, it, _col=0):
        aid = it.data(0, Qt.UserRole + 1)
        if aid:
            self.win.reveal_asset(aid)

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        menu = QMenu(self)
        aid = it.data(0, Qt.UserRole + 1)
        u = it.data(0, Qt.UserRole) or (it.parent().data(0, Qt.UserRole) if it.parent() else None)
        if aid:
            menu.addAction("Show in library", lambda: self.win.reveal_asset(aid))
        if u is not None:
            if u.known:
                menu.addAction("Show the whole product", lambda: self.win.search.setText(
                    'product:"%s"' % u.product.replace('"', "")))
            menu.addAction("Copy name", lambda: QApplication.clipboard().setText(u.product))
            if u.missing and u.product != "Other files":
                menu.addAction("Copy missing files", lambda: QApplication.clipboard().setText("\n".join(u.missing)))
                sm = menu.addMenu("Search for it at")
                for name, where in missing.stores(self.win.settings):
                    sm.addAction(name, lambda w=where: QDesktopServices.openUrl(
                        QUrl(missing.search_url(w, u.product, u.vendor))))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def make_collection(self):
        ids = list(dict.fromkeys(i for u in self.uses for i in u.items))
        name = os.path.splitext(os.path.basename(self.paths[0]))[0] if self.paths else ""
        name, ok = QInputDialog.getText(self, "Make a collection", "Collection name:", text=name)
        if not (ok and name.strip()):
            return
        cid = self.win.index.add_collection(name)
        self.win.index.add_to_collection(cid, ids)
        self.win.reload_sidebar()
        self.info.setText("%s are now in the collection \"%s\"." % (plural(len(ids), "item"), name.strip()))

    def copy(self):
        QApplication.clipboard().setText(sceneuse.as_text(self.uses))
        self.info.setText("Product list copied.")


# ------------------------------------------------------------------ do I own this?
class OwnedDialog(_Window):
    TEXT = {owned.OWNED: ("You have it", GOOD), owned.SIMILAR: ("Something like it", WARN),
            owned.NEW: ("Not in your library", DIM)}

    def __init__(self, win, text=""):
        super().__init__(win, "Do I already own this?", 860, 600)
        self.checker = None
        lay = QVBoxLayout(self)
        lab = QLabel("Paste product names or store links, one per line: a single product or a whole wishlist. "
                     "Links are not opened; AssetLoom reads the name in them.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        split = QSplitter(Qt.Vertical)
        self.edit = QPlainTextEdit(text)
        split.addWidget(self.edit)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Product", "Answer", "Store", "Items"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 200)
        self.tree.itemDoubleClicked.connect(self._open)
        split.addWidget(self.tree)
        split.setSizes([170, 380])
        lay.addWidget(split, 1)
        self.info = QLabel("Only products installed in your libraries are known, not purchases you never installed.")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_check = QPushButton("Check")
        self.b_check.setDefault(True)
        self.b_check.clicked.connect(self.check)
        row.addWidget(self.b_check)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        if text.strip():
            self.check()

    def check(self):
        text = self.edit.toPlainText()
        if not text.strip() or self.busy():
            return
        self.b_check.setEnabled(False)
        have = self.checker

        def work(_task):
            chk = have
            if chk is None:
                index = Index(config.DB_PATH)
                try:
                    chk = owned.Checker(index)
                finally:
                    index.conn.close()
            return chk, chk.check_text(text)
        self.run(work, self._done)

    def _done(self, res):
        self.b_check.setEnabled(True)
        if isinstance(res, Exception):
            self.info.setText("Could not check: %s" % res)
            return
        self.checker, answers = res
        self.tree.clear()
        for a in answers:
            text, color = self.TEXT[a.state]
            it = QTreeWidgetItem([a.name, text, "", ""])
            it.setForeground(1, color)
            it.setToolTip(0, a.text)
            for name, store, _sku, n, _score in a.matches:
                c = QTreeWidgetItem([name, "", store, "{:,}".format(n)])
                c.setData(0, Qt.UserRole, name)
                c.setToolTip(0, "Double-click to show it in the library")
                it.addChild(c)
            if a.note:
                it.addChild(QTreeWidgetItem([a.note]))
            self.tree.addTopLevelItem(it)
            it.setExpanded(a.state != owned.NEW)
        n = {k: sum(1 for a in answers if a.state == k) for k in self.TEXT}
        self.info.setText("%d in your library, %d similar, %d not found. Purchases you never installed are not "
                          "known here." % (n[owned.OWNED], n[owned.SIMILAR], n[owned.NEW]))

    def _open(self, it, _col=0):
        name = it.data(0, Qt.UserRole)
        if name:
            self.win.search.setText('product:"%s"' % name.replace('"', ""))


# ------------------------------------------------------------------ missing files in downloads the user keeps
def wanted_names() -> list[str]:
    index = Index(config.DB_PATH)
    try:
        return [n for e in missing.wanted_products(index) for n in (e.get("full") or e["name"], *e.get("also", ())) if n]
    finally:
        index.conn.close()


class SavedDialog(_Window):
    def __init__(self, win):
        super().__init__(win, "Look in my saved downloads", 980, 640)
        lay = QVBoxLayout(self)
        lab = QLabel("AssetLoom looks through the zip, rar and 7z files you keep, for example on your server, and lists "
                     "the ones that have files your library is missing. It only reads them.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        row = QHBoxLayout()
        self.where = QLabel()
        self.where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.where.setWordWrap(True)
        row.addWidget(self.where, 1)
        self.b_add = QPushButton("Add folder...")
        self.b_add.clicked.connect(self.add_folder)
        self.b_change = QPushButton("Choose another...")
        self.b_change.clicked.connect(lambda: self.add_folder(True))
        self.b_again = QPushButton("Look again")
        self.b_again.clicked.connect(self.look)
        for b in (self.b_add, self.b_change, self.b_again):
            row.addWidget(b)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Download", "What it has", "Size", "Folder"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i, w in ((1, 260), (2, 80), (3, 220)):
            self.tree.setColumnWidth(i, w)
        self.tree.itemChanged.connect(lambda *_a: self._count())
        lay.addWidget(self.tree, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_go = QPushButton("Install")
        self.b_go.clicked.connect(self.install)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.b_go, close):
            row.addWidget(b)
        lay.addLayout(row)
        self.auto = QCheckBox("Look for new downloads there by itself, once a day while I'm not using AssetLoom")
        self.auto.setChecked(self.win.settings.get("saved_auto", True))
        self.auto.toggled.connect(self._toggle_auto)
        lay.insertWidget(2, self.auto)
        self.win.stop_saved_look()
        self._show_folders()
        self.look()

    def _toggle_auto(self, on):
        self.win.settings["saved_auto"] = bool(on)
        config.save(self.win.settings)

    def _show_folders(self):
        dirs = saved.folders(self.win.settings)
        self.where.setText("Looking in: " + ", ".join(dirs) if dirs else "Choose the folder you keep your downloads in.")

    def add_folder(self, instead=False):
        dirs = saved.folders(self.win.settings)
        d = QFileDialog.getExistingDirectory(self, "Folder with saved downloads", dirs[0] if dirs else "")
        if not d:
            return
        d = os.path.normpath(d)
        self.win.settings["saved_dirs"] = [d] if instead else list(dict.fromkeys([*dirs, d]))
        config.save(self.win.settings)
        self._show_folders()
        self.look()

    def look(self):
        """Read what is new in the folders, then list what helps."""
        dirs = saved.folders(self.win.settings)
        self._count()
        if self.busy() or not dirs:
            return
        self._list(dirs)

    def _list(self, dirs, scan=True):
        wanted = self.win.missing_file_paths()

        def work(task):
            conn = saved.open_db()
            try:
                got = saved.scan(conn, dirs, lambda i, n: task.sig.progress.emit(i, n), lambda: task.stop) if scan else {}
                return got, saved.with_files(conn, wanted), saved.with_names(conn, wanted_names()), len(wanted)
            finally:
                conn.close()
        self.info.setText("Looking through your downloads. The first time can take a while; you can close this window, "
                          "and it goes on from there the next time.")
        self.bar.setRange(0, 0)
        self.bar.show()
        for b in (self.b_add, self.b_change, self.b_again, self.b_go):
            b.setEnabled(False)
        self.run(work, self._done, self._progress)

    def _progress(self, i, n):
        self.bar.setRange(0, n)
        self.bar.setValue(i)
        self.info.setText("Looking through your downloads: %s of %s new ones read." % (
            "{:,}".format(i), "{:,}".format(n)))

    def _done(self, res):
        self.bar.hide()
        for b in (self.b_add, self.b_change, self.b_again):
            b.setEnabled(True)
        if isinstance(res, Exception):
            self.info.setText("Could not look through them: %s" % res)
            return
        got, found, maybe, n = res
        self.tree.blockSignals(True)
        self.tree.clear()
        sure = {p for p, _n, _s in found}
        rows = [(p, "Has %s" % plural(k, "missing file"), s, True) for p, k, s in found] + [
            (p, "May hold %s (packed inside)" % name, s, False) for p, name, s in maybe if p not in sure]
        for p, text, size, on in rows:
            it = QTreeWidgetItem([os.path.basename(p), text, size_text(size), os.path.dirname(p)])
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(0, p)
            it.setToolTip(1, text)
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        have = sum(k for _p, k, _s in found)
        text = "%s %s %s of your %s missing files." % (
            plural(len(found), "download"), "has" if len(found) == 1 else "have", "{:,}".format(have), "{:,}".format(n)) \
            if found else "None of your %s missing files are in the downloads read so far." % "{:,}".format(n)
        if got.get("away"):
            text += " This folder can't be reached now: %s." % ", ".join(got["away"])
        self.info.setText(text)
        self._count()

    def _ticked(self):
        rows = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        return [it.data(0, Qt.UserRole) for it in rows if it.checkState(0) == Qt.Checked]

    def _count(self):
        n = len(self._ticked())
        self.b_go.setText("Install %s..." % plural(n, "download") if n else "Install")
        self.b_go.setEnabled(bool(n) and not self.busy())

    def install(self):
        self.win.install_zips(self._ticked(), ready=True)
        self._list(saved.folders(self.win.settings), scan=False)

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)


# ------------------------------------------------------------------ a missing product that is no longer sold
class GoneDialog(_Window):
    """What to do about a missing product whose store page is gone."""

    def __init__(self, win, lead):
        super().__init__(win, "Not sold any more?", 760, 620)
        self.lead, self.name = lead, missing.shop_name(lead["name"])
        lay = QVBoxLayout(self)
        self.sold_out = QCheckBox("This product is no longer sold (show this in my lists instead of the store page)")
        self.sold_out.setChecked(gone.is_gone(win.settings, lead["name"]))
        self.sold_out.toggled.connect(self._marked)
        self.page = QTextBrowser()
        self.page.setOpenLinks(False)
        self.page.anchorClicked.connect(self._clicked)
        lay.addWidget(self.page, 1)
        lay.addWidget(self.sold_out)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        self.found: list = []
        self.page.setHtml("<p>Looking at your downloads and your library...</p>")
        folders = [zipinstall.downloads_folder(win.settings), os.path.join(os.path.expanduser("~"), "Downloads")]
        folders += win.settings.get("dim_downloads") or [
            r"C:\Users\Public\Documents\DAZ 3D\InstallManager\Downloads"]
        stores = missing.stores(win.settings)

        def work(_task):
            index = Index(config.DB_PATH)
            try:
                chk = owned.Checker(index)
                who = gone.maker(index, lead)
            finally:
                index.conn.close()
            return (gone.downloads_like(lead, folders), who, gone.by_maker(stores, who),
                    gone.similar(chk, lead["name"]), gone.similar_to_buy(chk, stores, lead["name"]))
        self.run(work, self._show)

    def _marked(self, on):
        gone.mark(self.win.settings, self.lead["name"], on)
        config.save(self.win.settings)

    def _show(self, res):
        if isinstance(res, Exception):
            self.page.setHtml("<p>Could not look: %s</p>" % html.escape(str(res)))
            return
        self.found, who, shops, like, buy = res

        def links(pairs):
            return " \u00b7 ".join('<a href="%s">%s</a>' % (html.escape(u), html.escape(t)) for t, u in pairs)
        out = ["<h3>%s%s</h3>" % (html.escape(self.name), " by " + html.escape(who) if who else "")]
        if self.found:
            out.append("<p><b>You may still have the download.</b><br>%s<br><a href='install'>Look at %s in Install "
                       "downloads</a></p>" % ("<br>".join(html.escape(p) for p in self.found[:6]),
                                              "it" if len(self.found) == 1 else "them"))
        account = gone.from_account(self.lead)
        out.append("<p><b>If you bought it</b>, you can usually still download it. ")
        if account:
            out.append("DAZ keeps products you own in your account after they leave the store, sometimes marked "
                       "(Inactive). Sign in and look in %s, or in DAZ Install Manager under Ready to Download." %
                       links(account))
        else:
            out.append("Sign in at %s and look in your purchases." % html.escape(self.lead["store"]))
        if not self.lead.get("store"):
            out.append(" Bought it somewhere else? Look in your order history there.")
        out.append("</p>")
        if shops:
            out.append("<p><b>If you did not</b>, see if %s sells it somewhere else, or ask them. Makers often move "
                       "their products to another shop.<br>%s</p>" % (html.escape(who), links(shops)))
        out.append("<p><b>Use something else.</b> A material or add-on made for this product only works with this "
                   "product, but these could stand in for the whole piece.</p>")
        if like:
            out.append("<p>In your library: %s</p>" % "".join("<br><a href='lib:%s'>%s</a> <span style='color:#999'>"
                       "(%s)</span>" % (QUrl.toPercentEncoding(n).data().decode(), html.escape(n), plural(k, "item"))
                                                              for n, _s, k in like))
        else:
            out.append("<p>Nothing similar was found in your library.</p>")
        if buy:
            out.append("<p>In the stores: %s</p>" % links(buy))
        self.page.setHtml("".join(out))

    def _clicked(self, url):
        text = url.toString()
        if text == "install":
            self.win.install_zips(self.found)
        elif text.startswith("lib:"):
            name = QUrl.fromPercentEncoding(url.toEncoded().data()[4:])
            self.win.search.setText('product:"%s"' % name.replace('"', ""))
            self.accept()
        else:
            QDesktopServices.openUrl(url)


# ------------------------------------------------------------------ products never used
class _SizeRow(QTreeWidgetItem):
    """Sorts numbers as numbers."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, Qt.UserRole), other.data(col, Qt.UserRole)
        if a is not None or b is not None:
            return (-1 if a is None else a) < (-1 if b is None else b)
        return self.text(col).lower() < other.text(col).lower()


class NeverUsedDialog(_Window):
    SIZE = 4
    def __init__(self, win):
        super().__init__(win, "Products I never use", 860, 620)
        lay = QVBoxLayout(self)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Product", "Kind", "Store", "Items", "On disk", "In the library since"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 130)
        self.tree.setColumnWidth(5, 150)
        self.tree.itemSelectionChanged.connect(self.show_space)
        self.tree.itemDoubleClicked.connect(lambda it, _c: win.search.setText(
            'product:"%s"' % it.text(0).replace('"', "")))
        lay.addWidget(self.tree, 1)
        self.space = QLabel("")
        lay.addWidget(self.space)
        hint = QLabel("Double-click a product to look at it again. Nothing is removed from here. "
                      "Files that other products use too are not counted in \"On disk\".")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#999")
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.b_folder = QPushButton("Add a folder with my scenes...")
        self.b_folder.setToolTip("Scenes saved outside your DAZ libraries are only known when you add their folder")
        self.b_folder.clicked.connect(self.add_folder)
        self.b_coll = QPushButton("Put selected in a \"Try these\" collection")
        self.b_coll.clicked.connect(self.collect)
        self.b_copy = QPushButton("Copy list")
        self.b_copy.clicked.connect(self.copy)
        for b in (self.b_folder, self.b_coll, self.b_copy):
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        self.rows: list = []
        self.items: dict = {}
        self.sizes: dict = {}
        self.sizing = False
        self.load()

    def load(self):
        if self.busy():
            if not self.sizing:
                return
            self.task.stop = True                               # sizes of the old list
            self.task = None
            self.sizing = False
        self.info.setText("Reading your scenes...")
        self.space.setText("")
        folders = self.win.scene_folders()

        def work(task):
            index = Index(config.DB_PATH)
            try:
                sceneindex.update(index, folders, cancelled=lambda: task.stop,
                                  progress=lambda i, n: task.sig.progress.emit(i, n))
                return sceneindex.count(index), sceneindex.never_used(index)
            finally:
                index.conn.close()

        def done(res):
            self._loaded(res)
            if self.rows and not isinstance(res, Exception):
                self.measure()
        self.run(work, done, lambda i, n: self.info.setText("Reading your scenes: %d of %d" % (i, n)))

    def _loaded(self, res):
        if isinstance(res, Exception):
            self.info.setText("Could not read the scenes: %s" % res)
            return
        n, rows = res
        want = self.win.settings.get("adult_filter")           # the same choice as in the main window
        self.rows = [d for d in rows if want not in ("hide", "only") or d["adult"] == (want == "only")]
        left_out = len(rows) - len(self.rows)
        text = ("%s: not in any saved scene (%s read), and never sent, rated, favorited or put in a collection."
                % (plural(len(self.rows), "product"), "{:,}".format(n)))
        if n < 3:
            text += " AssetLoom found hardly any scenes, so add the folder where you save them for a useful answer."
        if left_out:
            text += " %s left out by your adult content filter." % plural(left_out, "product")
        self.info.setText(text)
        self.items = {}
        for d in self.rows:
            it = self.items[d["product"]] = _SizeRow([
                d["product"], d["category"], d["store"], "{:,}".format(d["items"]), "",
                time.strftime("%Y-%m-%d", time.localtime(d["added"])) if d["added"] else ""])
            it.setData(3, Qt.UserRole, d["items"])
            it.setTextAlignment(NeverUsedDialog.SIZE, Qt.AlignRight | Qt.AlignVCenter)
        self.tree.clear()
        self.tree.addTopLevelItems(list(self.items.values()))

    def measure(self):
        """Fill the "On disk" column. The list can be used meanwhile."""
        rows, sizes = list(self.rows), {}
        self.sizes, self.sizing = sizes, True
        self.tree.setSortingEnabled(False)

        def work(task):
            index = Index(config.DB_PATH)
            last = [0.0]

            def on_size(i, n, product, size):
                sizes[product] = size
                if time.monotonic() - last[0] > 0.3:            # not a repaint for every product
                    last[0] = time.monotonic()
                    task.sig.progress.emit(i, n)
            try:
                diskuse.measure(index, rows, cancelled=lambda: task.stop, on_size=on_size)
            finally:
                index.conn.close()

        def progress(i, n):
            if self.sizes is sizes:
                self._show_sizes()
                self.show_space("Measuring disk space: %s of %s products" % ("{:,}".format(i), "{:,}".format(n)))

        def done(res):
            if self.sizes is not sizes:
                return
            self.sizing = False
            self._show_sizes()
            if isinstance(res, Exception):
                self.space.setText("Could not measure the disk space: %s" % res)
                return
            self.tree.header().setSortIndicator(-1, Qt.AscendingOrder)      # keep the order until a header is clicked
            self.tree.setSortingEnabled(True)
            self.show_space()
        self.run(work, done, progress)

    def _show_sizes(self):
        for product, size in list(self.sizes.items()):
            it = self.items.get(product)
            if it is not None and it.data(self.SIZE, Qt.UserRole) is None:
                it.setData(self.SIZE, Qt.UserRole, size)
                it.setText(self.SIZE, size_text(size))

    def show_space(self, measuring: str = ""):
        names = [it.text(0) for it in self.tree.selectedItems()]
        if names and all(n in self.sizes for n in names):
            self.space.setText("%s selected: about %s on disk." % (
                plural(len(names), "product"), size_text(sum(self.sizes[n] for n in names))))
        elif measuring:
            self.space.setText(measuring)
        elif self.sizes and not self.sizing:
            self.space.setText("Together about %s on disk. Click \"On disk\" to sort by size." %
                               size_text(sum(self.sizes.values())))

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with your saved scenes")
        if d:
            have = list(self.win.settings.get("scene_folders") or [])
            if d not in have:
                self.win.settings["scene_folders"] = have + [d]
                config.save(self.win.settings)
            self.load()

    def collect(self):
        names = [it.text(0) for it in self.tree.selectedItems()]
        if not names:
            self.info.setText("Select some products first.")
            return
        ids = []
        for name in names:
            ids += [r[0] for r in self.win.index.conn.execute(
                "SELECT id FROM assets WHERE json_extract(meta, '$.product') = ?", (name,))]
        self.win.index.add_to_collection(self.win.index.add_collection("Try these"), ids)
        self.win.reload_sidebar()
        self.info.setText("%s from %s are now in the collection \"Try these\"." % (
            plural(len(ids), "item"), plural(len(names), "product")))

    def copy(self):
        QApplication.clipboard().setText("\n".join(d["product"] for d in self.rows))

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)


# ------------------------------------------------------------------ catalog
class BlenderAssetsDialog(_Window):
    """Puts materials, models and HDRIs in Blender's own Asset Browser."""

    def __init__(self, win, rows, blender, resources):
        super().__init__(win, "Blender Asset Browser", 640, 300)
        self.rows, self.blender, self.resources = rows, blender, resources
        self.dest = win.settings.get("blender_assets_dir") or blenderassets.default_dir()
        n = {k: sum(r.type == k for r in rows) for k in blenderassets.TYPES}
        lay = QVBoxLayout(self)
        lab = QLabel("Puts %s, %s and %s in Blender's own Asset Browser, with pictures, tags and catalogs. Drag "
                     "them into any scene from there, also when AssetLoom is closed. Textures stay where they are. "
                     "Models are stored again in the folder below. Items that did not change since the last time "
                     "are skipped." % (plural(n["material"], "material"), plural(n["model"], "model"),
                                       plural(n["hdri"], "HDRI")))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        where = QHBoxLayout()
        self.folder = QLabel(self.dest)
        self.folder.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.b_folder = QPushButton("Change...")
        self.b_folder.clicked.connect(self.pick)
        where.addWidget(QLabel("Folder:"))
        where.addWidget(self.folder, 1)
        where.addWidget(self.b_folder)
        lay.addLayout(where)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_go = QPushButton("Add to Blender")
        self.b_go.setEnabled(bool(rows))
        self.b_go.clicked.connect(self.go)
        self.b_stop = QPushButton("Stop")
        self.b_stop.setToolTip("What is done stays; start again later to do the rest")
        self.b_stop.hide()
        self.b_stop.clicked.connect(self.halt)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.b_go, self.b_stop, close):
            row.addWidget(b)
        lay.addLayout(row)

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, "Where should Blender's assets go?", self.dest)
        if d:
            # its own folder, unless an earlier one was picked
            mine = os.path.exists(os.path.join(d, blenderassets.MANIFEST)) or not os.listdir(d)
            self.dest = os.path.normpath(d if mine else os.path.join(d, "AssetLoom for Blender"))
            self.folder.setText(self.dest)
            self.win.settings["blender_assets_dir"] = self.dest
            config.save(self.win.settings)

    def halt(self):
        if self.task:
            self.task.stop = True
            self.b_stop.setEnabled(False)

    def go(self):
        if self.busy():
            return
        for b in (self.b_go, self.b_folder):
            b.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.b_stop.show()
        self.bar.setRange(0, 0)
        self.bar.show()
        self.info.setText("Starting Blender in the background...")

        def step(i, n):
            self.bar.setRange(0, n)
            self.bar.setValue(i)
            self.info.setText("%s of %s" % ("{:,}".format(i), "{:,}".format(n)))
        self.run(lambda task: blenderassets.export(self.rows, self.dest, self.blender, self.resources,
                                                   progress=task.sig.progress.emit, cancelled=lambda: task.stop),
                 self._made, step)

    def _made(self, res):
        self.bar.hide()
        self.b_stop.hide()
        for b in (self.b_go, self.b_folder):
            b.setEnabled(True)
        if isinstance(res, Exception):
            self.info.setText("That did not work: %s" % res)
            return
        text = "Added %s, %s up to date already." % (plural(res["made"], "item"), "{:,}".format(res["same"]))
        if res["stopped"]:
            text = "Stopped. " + text + " Start again to do the rest."
        if res["failed"]:
            few = ["%s (%s)" % kv for kv in list(res["failed"].items())[:5]]
            text += "\n\nBlender could not read %s: %s%s" % (plural(len(res["failed"]), "item"), "; ".join(few),
                                                            "..." if len(res["failed"]) > 5 else "")
        self.info.setText(text + "\n\nIn Blender, open an Asset Browser and pick AssetLoom at the top left. Not in the "
                          "list? Reinstall the AssetLoom add-on (0.5.0 or newer), or add this folder in Blender under "
                          "Preferences > File Paths > Asset Libraries.")

    def closeEvent(self, e):
        self.halt()
        super().closeEvent(e)


class CatalogDialog(_Window):
    def __init__(self, win):
        super().__init__(win, "Catalog for your phone", 600, 220)
        lay = QVBoxLayout(self)
        lab = QLabel("Makes a folder with a web page that shows every product you have, with pictures and search. "
                     "Put the folder in OneDrive, Dropbox or on your phone to check what you own while you shop. "
                     "It holds names and small pictures only.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.adult = QCheckBox("Leave out adult content")
        self.adult.setChecked(True)
        lay.addWidget(self.adult)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_go = QPushButton("Choose a folder and make it...")
        self.b_go.clicked.connect(self.pick)
        self.b_open = QPushButton("Open the catalog")
        self.b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.page)))
        self.b_open.hide()
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.b_open, self.b_go, close):
            row.addWidget(b)
        lay.addLayout(row)
        self.page = ""

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, "Where should the catalog folder go?",
                                             self.win.settings.get("catalog_in") or "")
        if d:
            self.win.settings["catalog_in"] = d
            config.save(self.win.settings)
            # picking an earlier catalog itself updates that one
            self.make(d if os.path.exists(os.path.join(d, "products.js")) else os.path.join(d, "AssetLoom catalog"))

    def make(self, dest):
        if self.busy():
            return
        hide = self.adult.isChecked()
        self.b_go.setEnabled(False)
        self.bar.show()

        def work(task):
            index = Index(config.DB_PATH)
            try:
                return catalog.export(index, dest, hide, cancelled=lambda: task.stop,
                                      progress=lambda i, n: task.sig.progress.emit(i, n))
            finally:
                index.conn.close()

        def step(i, n):
            self.bar.setRange(0, n)
            self.bar.setValue(i)
        self.run(work, self._made, step)

    def _made(self, res):
        self.bar.hide()
        self.b_go.setEnabled(True)
        if isinstance(res, Exception):
            self.info.setText("Could not make the catalog: %s" % res)
            return
        self.page = res["page"]
        self.b_open.show()
        self.info.setText("%s, %s with a picture, in %s" % (
            plural(res["products"], "product"), "{:,}".format(res["pictures"]), os.path.dirname(self.page)))

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)


# ------------------------------------------------------------------ backups
class BackupDialog(_Window):
    def __init__(self, win):
        super().__init__(win, "Backups of tags, ratings and collections", 720, 480)
        lay = QVBoxLayout(self)
        lab = QLabel("AssetLoom saves your favorites, ratings, tags, notes, collections and saved searches once a day "
                     "when they changed. Your asset files are not in these backups.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_a: self._show())
        lay.addWidget(self.list, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        for text, fn in (("Back up now", self.make), ("Save a copy as...", self.save_as),
                         ("Open a backup file...", self.open_file)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        self.b_add = QPushButton("Add what is missing")
        self.b_add.setToolTip("Keeps everything you have now and adds what the backup has on top")
        self.b_add.clicked.connect(lambda: self.restore(False))
        self.b_replace = QPushButton("Go back to this backup")
        self.b_replace.setToolTip("Makes tags, ratings and collections exactly as they were then")
        self.b_replace.clicked.connect(lambda: self.restore(True))
        row.addWidget(self.b_add)
        row.addWidget(self.b_replace)
        lay.addLayout(row)
        self.state = None
        self.fill()

    def fill(self, pick=""):
        self.list.clear()
        kinds = {"auto": "automatic", "manual": "made by you", "before-restore": "made before a restore"}
        for f in backup.files():
            kind = next((v for k, v in kinds.items() if "-%s-" % k in os.path.basename(f)), "")
            it = QListWidgetItem("%s   (%s)" % (time.strftime("%A %d %B %Y, %H:%M", time.localtime(
                os.path.getmtime(f))), kind))
            it.setData(Qt.UserRole, f)
            self.list.addItem(it)
            if f == pick:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self._show()

    def _show(self):
        it = self.list.currentItem()
        self.state = None
        text = "No backups yet."
        if it is not None:
            try:
                self.state = backup.read(it.data(Qt.UserRole))
                s = backup.summary(self.state)
                text = "%d favorites, %d rated, %d tagged, %s, %s" % (
                    s["favorites"], s["rated"], s["tagged"], plural(s["collections"], "collection"),
                    plural(s["searches"], "saved search", "saved searches"))
            except ValueError as exc:
                text = str(exc)
        self.info.setText(text)
        self.b_add.setEnabled(self.state is not None)
        self.b_replace.setEnabled(self.state is not None)

    def make(self):
        self.fill(backup.write(self.win.index))

    def save_as(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save a backup", "AssetLoom backup %s.json.gz" % time.strftime(
            "%Y-%m-%d"), "AssetLoom backup (*.json.gz)")
        if p:
            import shutil
            made = backup.write(self.win.index)
            shutil.copyfile(made, p)
            self.fill(made)

    def open_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open a backup", "", "AssetLoom backup (*.json.gz)")
        if p:
            it = QListWidgetItem(p)
            it.setData(Qt.UserRole, p)
            self.list.insertItem(0, it)
            self.list.setCurrentItem(it)

    def restore(self, replace: bool):
        if self.state is None:
            return
        if replace and QMessageBox.question(
                self, APP_NAME, "Go back to this backup? Tags, ratings, favorites, collections and saved searches "
                "you made since then are removed.\n\nA backup of how it is now is made first.") != QMessageBox.Yes:
            return
        state = self.state
        backup.write(self.win.index, "before-restore")
        res = backup.restore(self.win.index, state, replace)
        self.fill()
        text = "Restored %s and %s." % (plural(res["assets"], "item"), plural(res["collections"], "collection"))
        if res["unmatched"]:
            text += (" %s in the backup are not in the library now. If a folder is missing, add it, let it scan and "
                     "restore again." % plural(res["unmatched"], "item"))
        self.info.setText(text)
        self.win.user_data_changed()
