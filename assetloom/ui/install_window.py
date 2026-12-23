"""The window that installs downloaded DAZ products (see dazinstall.py)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import APP_NAME, applog, dazinstall


def archives_in(mime) -> list[str]:
    """The .zip/.rar/.7z files of a drag from Explorer."""
    return [u.toLocalFile() for u in mime.urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(dazinstall.ARCHIVES)] if mime.hasUrls() else []


class ReadWorker(QThread):
    looking = Signal(str)
    found = Signal(object)

    def __init__(self, paths):
        super().__init__()
        self.paths, self._stop = list(paths), False

    def stop(self):
        self._stop = True

    def run(self):
        for p in self.paths:
            if self._stop:
                break
            self.looking.emit(p)
            try:
                d = dazinstall.read(p)
            except Exception as e:
                d = dazinstall.Download(p, error=str(e))
            self.found.emit(d)


class InstallWorker(QThread):
    progress = Signal(str, int, int)
    installed = Signal(object, int, int, list)

    def __init__(self, downloads, library):
        super().__init__()
        self.downloads, self.library, self._stop = list(downloads), library, False

    def stop(self):
        self._stop = True

    def run(self):
        for d in self.downloads:
            if self._stop:
                break
            try:
                new, old, errors = dazinstall.install(
                    d, self.library, lambda i, n, name=d.name: self.progress.emit(name, i, n), lambda: self._stop)
            except Exception as e:
                new, old, errors = 0, 0, [str(e)]
            self.installed.emit(d, new, old, errors)


class InstallDialog(QDialog):
    """Pick or drop downloads, see what is in them, install them into a content library."""

    def __init__(self, main, paths=()):
        super().__init__(main)
        self.main = main
        self.downloads: list = []
        self.reader = self.installer = None
        self.wanted = main.missing_file_paths()
        self.queue: list[str] = []
        self.changed = False
        self.setAcceptDrops(True)
        self.setWindowTitle("Install DAZ downloads")
        self.resize(820, 480)
        lay = QVBoxLayout(self)
        t = QLabel("Install DAZ downloads")
        t.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(t)
        lay.addWidget(QLabel(
            "Drop .zip, .rar or .7z files here. Every file goes to the folder where DAZ Studio looks for it, whatever "
            "way the download was packed. Files you have already are never replaced, and Tools > Undo the last "
            "install takes it back.", wordWrap=True))
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Download", "Files", "Size", "What it does"])
        self.list.setRootIsDecorated(False)
        h = self.list.header()
        h.setStretchLastSection(True)
        h.setSectionResizeMode(0, QHeaderView.Interactive)
        self.list.setColumnWidth(0, 320)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Into"))
        self.roots = QComboBox()
        for r in main.install_libraries():
            self.roots.addItem(r, r)
        self.roots.currentIndexChanged.connect(self._describe_all)
        row.addWidget(self.roots, 1)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setStyleSheet("color:#999")
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add files...")
        self.b_add.clicked.connect(self.pick)
        self.b_go = QPushButton("Install")
        self.b_go.setDefault(True)
        self.b_go.setEnabled(False)
        self.b_go.clicked.connect(self.install)
        self.b_close = QPushButton("Close")
        self.b_close.clicked.connect(self.reject)
        row.addWidget(self.b_add)
        row.addStretch(1)
        row.addWidget(self.b_close)
        row.addWidget(self.b_go)
        lay.addLayout(row)
        self.add(paths)

    # ---- adding
    def dragEnterEvent(self, e):
        e.acceptProposedAction() if archives_in(e.mimeData()) else e.ignore()

    def dropEvent(self, e):
        e.acceptProposedAction()
        self.add(archives_in(e.mimeData()))

    def pick(self):
        start = self.main.settings.get("install_from") or os.path.join(os.path.expanduser("~"), "Downloads")
        files, _f = QFileDialog.getOpenFileNames(self, "Pick downloads", start, "Downloads (*.zip *.rar *.7z)")
        if files:
            self.main.settings["install_from"] = os.path.dirname(files[0])
            self.add(files)

    def add(self, paths):
        have = {os.path.normcase(d.path) for d in self.downloads} | {os.path.normcase(p) for p in self.queue}
        self.queue += [p for p in paths if os.path.normcase(p) not in have]
        self._next()

    def _next(self):
        if not self.queue or (self.reader is not None and self.reader.isRunning()):
            return
        self.reader = ReadWorker(self.queue)
        self.queue = []
        self.reader.looking.connect(lambda p: self.note.setText("Looking into %s ..." % os.path.basename(p)))
        self.reader.found.connect(self._found)
        self.reader.finished.connect(self._read_done)
        self._buttons()
        self.reader.start()

    def _read_done(self):
        self.note.setText("")
        self._next()
        self._buttons()

    def _found(self, d):
        self.downloads.append(d)
        it = QTreeWidgetItem([d.name, "", "", ""])
        it.setToolTip(0, d.path)
        self.list.addTopLevelItem(it)
        self._describe(d, it)

    def _describe_all(self):
        for i, d in enumerate(self.downloads):
            if not getattr(d, "done", False):
                self._describe(d, self.list.topLevelItem(i))

    def _describe(self, d, it):
        if d.error:
            it.setText(3, d.error)
            it.setForeground(3, Qt.red)
            return
        files = d.all_files()
        it.setText(1, "{:,}".format(len(files)))
        it.setText(2, "%.0f MB" % (d.size / 1e6) if d.size > 1e6 else "%.0f KB" % (d.size / 1e3))
        lib = self.roots.currentData()
        have = dazinstall.already_there(d, lib) if lib else 0
        fills = dazinstall.fills(d, self.wanted)
        what = ["installed already" if have == len(files) else
                "ready to install" + (", %s files you have already" % "{:,}".format(have) if have else "")]
        if fills and have < len(files):
            what.append("has %s of your missing files" % "{:,}".format(fills))
        it.setText(3, "; ".join(what))
        folders = sorted({"/".join(t.split("/")[:3]) for _s, t, _n in files})
        it.setToolTip(3, "Goes to:\n" + "\n".join(folders[:15]) + ("\n..." if len(folders) > 15 else "")
                      + ("\n\nLeft out, not DAZ content:\n" + "\n".join(d.skipped[:8]) if d.skipped else ""))

    # ---- installing
    def _ready(self):
        return [d for d in self.downloads if not d.error and not getattr(d, "done", False)]

    def _busy(self):
        return any(w is not None and w.isRunning() for w in (self.reader, self.installer))

    def _buttons(self):
        busy = self._busy()
        self.b_go.setEnabled(bool(self._ready()) and not busy and bool(self.roots.currentData()))
        self.b_add.setEnabled(not (self.installer is not None and self.installer.isRunning()))
        self.roots.setEnabled(not busy)
        self.b_close.setText("Stop" if self.installer is not None and self.installer.isRunning() else "Close")

    def install(self):
        todo, lib = self._ready(), self.roots.currentData()
        if not todo or not lib or self._busy():
            return
        self.main.settings["install_library"] = lib
        applog.log("install: %s into %s" % (", ".join(d.name for d in todo), lib))
        self.installer = w = InstallWorker(todo, lib)
        w.progress.connect(lambda name, i, n: self.note.setText("Installing %s: %s of %s files" % (
            name, "{:,}".format(i), "{:,}".format(n))))
        w.installed.connect(self._installed)
        w.finished.connect(self._install_done)
        w.start()
        self._buttons()

    def _installed(self, d, new, old, errors):
        it = self.list.topLevelItem(self.downloads.index(d))
        d.done = not errors
        self.changed = self.changed or bool(new)
        text = "Installed: %s new files" % "{:,}".format(new)
        if old:
            text += ", %s were there already" % "{:,}".format(old)
        if errors:
            text += "; %d could not be written (%s)" % (len(errors), errors[0])
        it.setText(3, text)
        applog.log("install: %s: %d new, %d there already, %d errors %s" % (d.name, new, old, len(errors), errors[:2]))

    def _install_done(self):
        self.note.setText("Done. The new items appear after a short scan." if self.changed else "Done.")
        self._buttons()

    def reject(self):
        if self.installer is not None and self.installer.isRunning():
            self.installer.stop()          # what is copied so far stays, and can be taken back
            return
        if self.reader is not None and self.reader.isRunning():
            self.reader.stop()
            self.note.setText("Stopping after this file ...")
            self.queue = []
            self.reader.finished.connect(self.reject)
            return
        for d in self.downloads:
            dazinstall.forget(d)
        super().reject()


def ask_undo(parent, last: dict) -> bool:
    import time
    return QMessageBox.question(
        parent, APP_NAME, "Take back the last install?\n\n%s, %s: %s new files are removed from your library. A file that "
        "changed since is kept." % (last.get("what") or "files in the wrong folder",
                                    time.strftime("%Y-%m-%d %H:%M", time.localtime(last["at"])),
                                    "{:,}".format(len(last["files"])))) == QMessageBox.Yes
