"""The window that updates AssetLoom from the user's own zip."""
from __future__ import annotations

import os
import sys
import time

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import APP_NAME, __version__, applog, codehistory, config, zipupdate
from .tools import _Task


def dropped_zip(mime) -> str:
    """The zip in a drag, when it is exactly one file."""
    urls = mime.urls() if mime.hasUrls() else []
    path = urls[0].toLocalFile() if len(urls) == 1 else ""
    return path if path.lower().endswith(".zip") else ""


class DropBox(QLabel):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__("Drop your zip here\nor click to choose it", parent)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumHeight(110)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("QLabel{background:#2e2e2e;border:2px dashed #666;border-radius:10px;color:#ddd;padding:8px}")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


def _versions(names: list[str]) -> str:
    if len(names) > 4:
        return "%s and %d older versions" % (", ".join(names[:3]), len(names) - 3)
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _day(when: float) -> str:
    t, today = time.localtime(when), time.localtime()
    day = "Today" if t[:3] == today[:3] else "Yesterday" if t[:3] == time.localtime(time.time() - 86400)[:3] else \
        time.strftime("%a %b ", t) + str(t.tm_mday)
    return "%s, %d:%02d %s" % (day, (t.tm_hour + 11) % 12 + 1, t.tm_min, "AM" if t.tm_hour < 12 else "PM")


def _short(files: list[str]) -> str:
    names = [f[len("assetloom/"):] if f.startswith("assetloom/") else f for f in files]
    return ", ".join(names[:4]) + (" and %d more" % (len(names) - 4) if len(names) > 4 else "")


class HistoryDialog(QDialog):
    """The copies AssetLoom kept of its own files; ``chosen`` is the zip to put back."""

    def __init__(self, parent):
        super().__init__(parent)
        self.chosen = ""
        self.setWindowTitle("Earlier program files")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("AssetLoom keeps a copy when its program files change, by an update or by your own coding. "
                             "The newest %d stay." % codehistory.KEEP, wordWrap=True))
        self.list = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self.list.setHeaderLabels(["Kept", "Version", "Files that changed"])
        for c in codehistory.copies():
            what = "the first copy" if c["first"] else _short(c["changed"])
            it = QTreeWidgetItem([_day(c["when"]), c["version"], what])
            it.setData(0, Qt.UserRole, c["path"])
            it.setToolTip(2, "\n".join(c["changed"][:40]))
            self.list.addTopLevelItem(it)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.list.itemDoubleClicked.connect(lambda *_a: self.take())
        self.list.itemSelectionChanged.connect(lambda: self.b_take.setEnabled(bool(self.list.selectedItems())))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_take = QPushButton("Go back to this one...")
        self.b_take.setToolTip("Shows first what would change")
        self.b_take.setEnabled(False)
        self.b_take.clicked.connect(self.take)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(self.b_take)
        row.addWidget(close)
        lay.addLayout(row)
        self.resize(640, 380)

    def take(self):
        got = self.list.selectedItems()
        if got:
            self.chosen = got[0].data(0, Qt.UserRole)
            self.accept()


class ZipUpdateDialog(QDialog):
    def __init__(self, main, zip_path: str = "", folder: str = ""):
        super().__init__(main)
        self.main, self.folder = main, folder or zipupdate.updates.app_folder()
        self.plan, self.task = None, None
        self.setWindowTitle("Update AssetLoom from a zip")
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        t = QLabel("Update AssetLoom with your own changes")
        t.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(t, 0, Qt.AlignCenter)
        lay.addWidget(QLabel("You have version %s." % __version__), 0, Qt.AlignCenter)
        self.box = DropBox(self)
        self.box.clicked.connect(self.choose)
        lay.addWidget(self.box)
        self.state = QLabel("The zip can hold all of AssetLoom, or only the files you changed in their folders.",
                            wordWrap=True)
        self.state.setTextFormat(Qt.PlainText)
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.state)
        self.b_update = QPushButton("Update")
        self.b_update.setMinimumHeight(34)
        self.b_update.setMinimumWidth(200)
        self.b_update.setEnabled(False)
        self.b_update.clicked.connect(self.update_now)
        lay.addWidget(self.b_update, 0, Qt.AlignCenter)
        self.b_files = QPushButton("Show what changes", checkable=True)
        self.b_files.setFlat(True)
        self.b_files.hide()
        lay.addWidget(self.b_files, 0, Qt.AlignCenter)
        self.files = QPlainTextEdit(readOnly=True)
        self.files.setMinimumHeight(130)
        self.files.hide()
        self.b_files.toggled.connect(self.files.setVisible)
        lay.addWidget(self.files, 1)
        lay.addStretch(0)
        row = QHBoxLayout()
        self.b_pack = QPushButton("Save my AssetLoom as a zip...")
        self.b_pack.setToolTip("A zip of the version you have now. Start your changes from this one")
        self.b_pack.clicked.connect(self.save_copy)
        self.b_undo = QPushButton("Go back")
        self.b_undo.clicked.connect(self.go_back)
        self.b_history = QPushButton("Earlier files...")
        self.b_history.setToolTip("Copies AssetLoom kept of its program files, also of what you changed in its folder")
        self.b_history.clicked.connect(self.show_history)
        self.b_history.setVisible(bool(codehistory._names()))
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(self.b_pack)
        row.addWidget(self.b_history)
        row.addWidget(self.b_undo)
        row.addStretch(1)
        row.addWidget(close)
        for b in (self.b_pack, self.b_history, self.b_undo, close, self.b_files):
            b.setAutoDefault(False)
        lay.addLayout(row)
        self.resize(560, 400)
        if getattr(sys, "frozen", False):
            self.box.setEnabled(False)
            self.b_pack.setEnabled(False)
            self.b_undo.hide()
            self.b_history.hide()
            self.state.setText("This AssetLoom was installed with the setup program, which can't be changed with a zip. "
                               "Use the AssetLoom folder with run.bat for that.")
            return
        self._show_undo()
        if zip_path:
            self.check(zip_path)

    def _show_undo(self):
        got = zipupdate.last(self.folder)
        self.b_undo.setVisible(bool(got and got["can"]))
        if got and got["can"]:
            self.b_undo.setText("Go back to %s" % got["from"] if got["from"] != got["to"] else "Undo the last zip")
            self.b_undo.setToolTip("Takes back %s" % os.path.basename(got["zip"]))

    def show_history(self):
        dlg = HistoryDialog(self)
        if self.task is None and dlg.exec() and dlg.chosen:
            self.check(dlg.chosen)

    def dragEnterEvent(self, e):
        if dropped_zip(e.mimeData()) and self.box.isEnabled():
            e.acceptProposedAction()

    def dropEvent(self, e):
        path = dropped_zip(e.mimeData())
        if path and self.box.isEnabled():
            e.acceptProposedAction()
            self.check(path)

    def choose(self):
        start = self.main.settings.get("own_zip_dir") if self.main else ""
        if not start or not os.path.isdir(start):
            start = os.path.join(os.path.expanduser("~"), "Downloads")
        path, _ = QFileDialog.getOpenFileName(self, "Choose the zip with your AssetLoom", start, "Zip (*.zip)")
        if path:
            if self.main:
                self.main.settings["own_zip_dir"] = os.path.dirname(path)
                config.save(self.main.settings)
            self.check(path)

    # ---- check it, then try it, both in the background
    def check(self, path: str):
        if self.task is not None:
            return
        self.plan = None
        self.b_update.setEnabled(False)
        self.b_update.setText("Update")
        self.b_files.setChecked(False)
        self.b_files.hide()
        self.box.setEnabled(False)
        self.b_undo.setEnabled(False)
        self.box.setText(os.path.basename(path))
        self.state.setText("Checking the zip and starting the new version once, out of sight. This can take a minute...")
        folder = self.folder

        def work(task):
            plan = zipupdate.look(path, folder)
            if plan.files:
                zipupdate.try_out(plan, lambda: task.stop)
            return plan
        self.task = t = _Task(work)
        t.setAutoDelete(False)
        t.sig.done.connect(self._checked)
        QThreadPool.globalInstance().start(t)

    def _checked(self, got):
        self.task = None
        self.box.setEnabled(True)
        self.b_undo.setEnabled(True)
        if isinstance(got, Exception):
            applog.log("own zip: refused: %s" % got)
            self.state.setText("%s\n\nNothing was changed." % (got if isinstance(got, zipupdate.Refused) else
                                                              "That didn't work: %r" % got))
            return
        if not got.files:
            self.state.setText("Everything in this zip is already in your AssetLoom. Nothing to do.")
            return
        self.plan = p = got
        n, new = len(p.files), len(p.new)
        text = "%s It changes %d file%s%s. The version you have now is kept, so you can go back." % (
            "This is version %s." % p.version if p.version != p.now else
            "Its version number is the same as yours (%s)." % p.now, n - new, "" if n - new == 1 else "s",
            " and adds %d" % new if new else "")
        back = codehistory.is_copy(p.zip_path)
        if p.outdated and back:
            text += "\n\nWhat came in %s goes away with it." % _versions(p.lacks) if p.lacks else ""
        elif p.outdated:
            what = "It doesn't have what came in %s" % _versions(p.lacks) if p.lacks else \
                "It is older than the version you have"
            text = "Careful: this zip was made from an older AssetLoom. %s, so you would lose that.\n\n" \
                   "Better: save your AssetLoom as a zip below and make your changes in that one.\n\n%s" % (what, text)
        where = "this copy" if back else "the zip"
        if p.absent:
            p.notes.append("%d file%s of your AssetLoom %s not in %s and stay%s as they are." % (
                len(p.absent), *(("", "is", where, "s") if len(p.absent) == 1 else ("s", "are", where, ""))))
        self.state.setText("\n\n".join([text] + p.notes))
        self.files.setPlainText("\n".join(["%s  %s" % ("new    " if r in p.new else "changed", r) for r in p.files] +
                                          ["not in %s  %s" % (where, r) for r in p.absent]))
        self.b_files.show()
        self.b_update.setText("Go back to this one" if back else "Update anyway" if p.outdated else "Update to %s" % p.version if p.version != p.now else
                              "Update")
        self.b_update.setEnabled(True)
        self.b_update.setDefault(not p.outdated)

    def update_now(self):
        if self.plan is None:
            return
        plan, self.plan = self.plan, None
        self.b_update.setEnabled(False)
        try:
            zipupdate.apply(plan)
        except zipupdate.Refused as exc:
            applog.log("own zip: %s" % exc)
            self.state.setText(str(exc))
            return
        applog.log("own zip: %s put in place, %s -> %s, %d files" % (plan.zip_path, plan.now, plan.version, len(plan.files)))
        self._restart(plan.version)

    def go_back(self):
        got = zipupdate.last(self.folder)
        if not got or QMessageBox.question(
                self, APP_NAME, "Go back to the AssetLoom from before %s?\n\nYour library, tags and settings stay as they "
                "are. AssetLoom starts again." % os.path.basename(got["zip"])) != QMessageBox.Yes:
            return
        try:
            version = zipupdate.undo(self.folder)
        except zipupdate.Refused as exc:
            self.state.setText(str(exc))
            return
        applog.log("own zip: gone back to %s" % version)
        self._restart(version)

    def _restart(self, version: str):
        self.accept()
        if self.main:
            self.main.restart_when_free(version)

    def save_copy(self):
        dest, _ = QFileDialog.getSaveFileName(self, "Save my AssetLoom", os.path.join(
            os.path.expanduser("~"), "Downloads", "AssetLoom-%s.zip" % __version__), "Zip (*.zip)")
        if not dest:
            return
        try:
            n = zipupdate.pack(dest, self.folder)
        except OSError as exc:
            self.state.setText("The zip could not be saved: %s" % exc)
            return
        self.state.setText("Saved %d files in %s. Unzip it, make your changes, zip the folder again and drop it here." %
                           (n, dest))

    def done(self, r):
        if self.task is not None:
            self.task.stop = True
        super().done(r)
