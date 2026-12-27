"""Library tools: bulk tags, auto-tags, duplicate finder, missing-texture fixer."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from .. import autotag, config, duplicates, texfix, thumbs


class _Sig(QObject):
    progress = Signal(int, int)
    item = Signal(object)
    done = Signal(object)


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.sig = _Sig()
        self.stop, self.running = False, True

    def run(self):
        try:
            res = self.fn(self)
        except Exception as exc:   # reported in the dialog
            res = exc
        self.running = False
        try:
            self.sig.done.emit(res)
        except RuntimeError:       # dialog closed
            pass


# ------------------------------------------------------------------ bulk tags
class BulkTagDialog(QDialog):
    def __init__(self, index, rows, parent=None):
        super().__init__(parent)
        self.index, self.rows = index, rows
        self.setWindowTitle("Tag %d assets" % len(rows))
        f = QFormLayout(self)
        self.add = QLineEdit(placeholderText="hero, winter, outdoor")
        self.rem = QLineEdit(placeholderText="tags to remove")
        common = {}
        for r in rows:
            for t in (x.strip() for x in r.tags.split(",")):
                if t:
                    common[t] = common.get(t, 0) + 1
        f.addRow("Add tags", self.add)
        f.addRow("Remove tags", self.rem)
        if common:
            f.addRow("Already used", QLabel(", ".join("%s (%d)" % kv for kv in
                                                      sorted(common.items(), key=lambda x: -x[1])[:15]),
                                            wordWrap=True))
        self.rating = QComboBox()
        self.rating.addItem("Keep ratings", None)
        for n in range(6):
            self.rating.addItem("★" * n + "☆" * (5 - n) if n else "No rating", n)
        f.addRow("Rating", self.rating)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def apply(self) -> int:
        ids = [r.id for r in self.rows]
        n = self.index.bulk_tags(ids, self.add.text().split(","), self.rem.text().split(","))
        if self.rating.currentData() is not None:
            self.index.set_rating(ids, self.rating.currentData())
        return n


# ------------------------------------------------------------------ auto tags
class AutoTagDialog(QDialog):
    """Offline tags always; AI tags (Claude) only when ticked."""

    def __init__(self, index, rows, settings, parent=None):
        super().__init__(parent)
        self.index, self.rows, self.settings = index, rows, settings
        self.setWindowTitle("Auto-tag %d assets" % len(rows))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Offline tags come from color, maps, resolution, tiling, DAZ figure and the name.\n"
            "AI tags send each 256 px thumbnail to Claude (Anthropic) for 5-10 descriptive tags.\n"
            "AI tags need an Anthropic sign-in: run  ant auth login  once, or add an API key\n"
            "in Settings > AI and updates. Usage is billed to that Anthropic account."))
        self.ai = QCheckBox("Also add AI tags (sends thumbnails to Anthropic)")
        self.ai.setChecked(False)
        lay.addWidget(self.ai)
        self.bar = QProgressBar()
        self.bar.setRange(0, len(rows))
        lay.addWidget(self.bar)
        self.status = QLabel("")
        lay.addWidget(self.status)
        bb = QDialogButtonBox()
        self.go = bb.addButton("Tag", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Close)
        self.go.clicked.connect(self.start)
        bb.rejected.connect(self.close)
        lay.addWidget(bb)
        self.task = None
        self.changed = 0

    def start(self):
        self.go.setEnabled(False)
        self.ai.setEnabled(False)
        use_ai = self.ai.isChecked()
        model = self.settings.get("ai_tags_model") or "claude-opus-5-5"
        key = self.settings.get("anthropic_api_key", "")
        rows = self.rows
        db_path = self.index.path

        def work(task):
            from ..db import Index
            idx = Index(db_path)
            client = autotag.make_client(key) if use_ai else None
            errors, changed = [], 0
            for i, r in enumerate(rows):
                if task.stop:
                    break
                c = idx.conn.execute("SELECT r, g, b FROM asset_colors WHERE asset_id=?", (r.id,)).fetchone()
                tags = autotag.offline_tags(r, tuple(c) if c else None, idx.tileable(r.id))
                if client is not None:
                    try:
                        th = thumbs.make_thumbnail(r, config.THUMB_DIR, 256)
                        tags += autotag.ai_tags(client, th, r.name, r.subtype or r.type, model)
                    except Exception as e:
                        errors.append("%s: %s" % (r.name, e))
                        if len(errors) >= 3 and not changed:
                            break           # likely a credential problem: stop early
                changed += idx.bulk_tags([r.id], tags)
                task.sig.progress.emit(i + 1, len(rows))
            idx.conn.close()
            return changed, errors
        self.task = _Task(work)
        self.task.sig.progress.connect(lambda i, n: (self.bar.setValue(i),
                                                     self.status.setText("%d / %d" % (i, n))))
        self.task.sig.done.connect(self._done)
        QThreadPool.globalInstance().start(self.task)

    def _done(self, res):
        if isinstance(res, Exception):
            self.status.setText("Failed: %s" % res)
            return
        self.changed, errors = res
        msg = "Tagged %d assets." % self.changed
        if errors:
            msg += "\n%d AI errors, first: %s" % (len(errors), errors[0])
        self.status.setText(msg)

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)


# ------------------------------------------------------------------ duplicates
class DuplicatesDialog(QDialog):
    def __init__(self, index, parent=None):
        super().__init__(parent)
        self.index = index
        self.setWindowTitle("Duplicate finder")
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        self.info = QLabel(
            "Looks for files that are exactly the same. Only the copies Windows makes, such as \"Shirt (2)\" beside "
            "\"Shirt\", are ticked for you. In a DAZ library only those are listed: products often have the same picture "
            "or preset in several folders, and each item needs its own. Nothing is moved until you click the button.")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File", "Size"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.scan_btn = QPushButton("Find duplicates")
        self.del_btn = QPushButton("Move ticked copies to Recycle Bin")
        self.del_btn.setEnabled(False)
        self.scan_btn.clicked.connect(self.scan)
        self.del_btn.clicked.connect(self.delete)
        row.addWidget(self.scan_btn)
        row.addStretch(1)
        row.addWidget(self.del_btn)
        lay.addLayout(row)
        self.task = None
        self.removed: list[str] = []

    def scan(self):
        self.scan_btn.setEnabled(False)
        self.tree.clear()
        self.del_btn.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        db_path = self.index.path

        def work(task):
            from ..db import Index
            index = Index(db_path)              # its own: reading the list takes seconds in a big library
            try:
                paths, beside = duplicates.file_list_from_index(index)
            finally:
                index.conn.close()
            return duplicates.find_duplicates(
                paths, progress=lambda i, n: task.sig.progress.emit(i, n),
                cancelled=lambda: task.stop, beside=beside)
        self.task = _Task(work)
        self.task.sig.progress.connect(lambda i, n: (self.bar.setRange(0, n), self.bar.setValue(i)))
        self.task.sig.done.connect(self._found)
        QThreadPool.globalInstance().start(self.task)

    def _found(self, groups):
        self.scan_btn.setEnabled(True)
        self.bar.hide()
        if isinstance(groups, Exception):
            self.info.setText("Failed: %s" % groups)
            return
        wasted = sum(g.wasted for g in groups)
        ticked = 0
        for g in groups:
            top = QTreeWidgetItem(self.tree, ["%d copies of %s" % (len(g.paths), os.path.basename(g.paths[0])),
                                              duplicates.human(g.size)])
            keep, sure = duplicates.suggest_keep(g), duplicates.sure_copies(g)
            for p in g.paths:
                it = QTreeWidgetItem(top, [p, "keep" if p == keep else ""])
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if p in sure and p != keep else Qt.Unchecked)
                ticked += it.checkState(0) == Qt.Checked
            top.setExpanded(len(groups) < 40)
        if groups:
            self.info.setText(
                "%d groups of files that are the same, %s in copies. %d copies that Windows made are ticked. Tick another "
                "one only when no model or material needs it: one in the same folder may."
                % (len(groups), duplicates.human(wasted), ticked))
        else:
            self.info.setText("No duplicate files found.")
        self.del_btn.setEnabled(bool(groups))

    def delete(self):
        todo = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            kids = [top.child(j) for j in range(top.childCount())]
            ticked = [k for k in kids if k.checkState(0) == Qt.Checked]
            if len(ticked) == len(kids):
                QMessageBox.warning(self, "Duplicate finder",
                                    "Every copy of '%s' is ticked. Leave at least one." % top.text(0))
                return
            todo += [k.text(0) for k in ticked]
        if not todo:
            return
        if QMessageBox.question(self, "Duplicate finder",
                                "Move %d files to the Recycle Bin?" % len(todo)) != QMessageBox.Yes:
            return
        self.del_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        before = len(self.removed)
        self.bar.setRange(0, len(todo))
        self.bar.setValue(0)
        self.bar.show()

        def work(task):                         # thousands of files take minutes
            from ..fileops import trash         # stops when Windows would delete a file for good
            failed = 0
            for i, p in enumerate(todo):
                if task.stop:
                    break
                try:
                    trash([p])
                    self.removed.append(p)
                except Exception:
                    failed += 1
                task.sig.progress.emit(i + 1, len(todo))
            return failed
        self.task = _Task(work)
        self.task.sig.progress.connect(lambda i, n: self.bar.setValue(i))
        self.task.sig.done.connect(lambda failed: self._moved(failed, len(self.removed) - before))
        QThreadPool.globalInstance().start(self.task)

    def _moved(self, failed, moved):
        self.scan_btn.setEnabled(True)
        self.bar.hide()
        self.tree.clear()
        if isinstance(failed, Exception):
            self.info.setText("Failed: %s" % failed)
            return
        self.info.setText("Moved %d files to the Recycle Bin.%s" % (
            moved, (" %d failed." % failed) if failed else ""))

    def closeEvent(self, e):
        if self.task:
            self.task.stop = True
        super().closeEvent(e)


# ------------------------------------------------------------------ missing textures
class MissingTexturesDialog(QDialog):
    def __init__(self, index, daz_roots, settings, rows=None, parent=None):
        super().__init__(parent)
        self.index, self.daz_roots, self.settings = index, daz_roots, settings
        self.rows = rows
        self.setWindowTitle("Missing textures")
        self.resize(950, 560)
        lay = QVBoxLayout(self)
        self.info = QLabel("Checks DAZ .duf files and OBJ .mtl files for texture paths that no longer exist, "
                           "and finds files with the same name in your libraries. Each changed file is "
                           "backed up as <name>.bak first.")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        lay.addWidget(self.bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Missing texture", "Found replacement"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.scan_btn = QPushButton("Check" + (" selection" if rows else " all libraries"))
        self.fix_btn = QPushButton("Relink found textures")
        self.blend_btn = QPushButton("Fix .blend files (Blender)...")
        self.fix_btn.setEnabled(False)
        self.scan_btn.clicked.connect(self.scan)
        self.fix_btn.clicked.connect(self.fix)
        self.blend_btn.clicked.connect(self.fix_blends)
        row.addWidget(self.scan_btn)
        row.addWidget(self.blend_btn)
        row.addStretch(1)
        row.addWidget(self.fix_btn)
        lay.addLayout(row)
        self.refs = []

    def _files(self, exts):
        rows = self.rows or self.index.search(limit=10 ** 8)
        out = set()
        for r in rows:
            for f in r.files:
                if f.lower().endswith(exts):
                    out.add(f)
                    if f.lower().endswith(".obj"):
                        mtl = os.path.splitext(f)[0] + ".mtl"
                        if os.path.isfile(mtl):
                            out.add(mtl)
        return sorted(out)

    def _search_dirs(self):
        return [l["path"] for l in self.index.libraries() if os.path.isdir(l["path"])]

    def scan(self):
        self.scan_btn.setEnabled(False)
        self.tree.clear()
        files = self._files((".duf", ".mtl", ".obj"))
        files = [f for f in files if not f.lower().endswith(".obj")]
        roots, dirs = self.daz_roots, self._search_dirs()

        def work(task):
            finder = texfix.FileFinder(dirs)
            return texfix.scan_files(files, roots, finder,
                                     progress=lambda i, n: task.sig.progress.emit(i, n))
        t = _Task(work)
        t.sig.progress.connect(lambda i, n: (self.bar.setRange(0, n), self.bar.setValue(i)))
        t.sig.done.connect(self._found)
        self.bar.setRange(0, 0)
        QThreadPool.globalInstance().start(t)
        self._t = t

    def _found(self, refs):
        self.scan_btn.setEnabled(True)
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        if isinstance(refs, Exception):
            self.info.setText("Failed: %s" % refs)
            return
        self.refs = refs
        missing = [r for r in refs if r.missing]
        by_file = {}
        for r in missing:
            by_file.setdefault(r.file, []).append(r)
        for f, items in sorted(by_file.items()):
            top = QTreeWidgetItem(self.tree, [f, "%d missing" % len(items)])
            for r in items:
                QTreeWidgetItem(top, [r.ref, r.found or "not found"])
            top.setExpanded(len(by_file) < 30)
        found = sum(1 for r in missing if r.found)
        self.info.setText("Checked %d texture links: %d missing, %d can be relinked." % (
            len(refs), len(missing), found))
        self.fix_btn.setEnabled(found > 0)

    def fix(self):
        done = texfix.apply_fixes(self.refs, self.daz_roots)
        self.info.setText("Relinked %d textures in %d files (backups saved as .bak)." % (
            sum(done.values()), len(done)))
        self.fix_btn.setEnabled(False)

    def fix_blends(self):
        from .. import render
        exe = render.find_blender(self.settings.get("blender_exe", ""))
        if not exe:
            QMessageBox.information(self, "Missing textures", "Set blender.exe in Settings > Blender first.")
            return
        blends = self._files((".blend",))
        if not blends:
            QMessageBox.information(self, "Missing textures", "No .blend files in these assets.")
            return
        if QMessageBox.question(self, "Missing textures",
                                "Open %d .blend files in background Blender, relink missing images "
                                "and save them? Blender keeps the old version as .blend1." % len(blends)
                                ) != QMessageBox.Yes:
            return
        from .main_window import resource_dir
        script = os.path.join(resource_dir(), "hosts", "blender", "fix_textures.py")
        dirs = self._search_dirs()

        def work(task):
            out = []
            for i, b in enumerate(blends):
                rep = tempfile.mktemp(suffix=".json")
                flags = 0x08000000 if sys.platform.startswith("win") else 0
                subprocess.run([render.blender_for(b, exe), "-b", b, "--factory-startup", "--python", script, "--", rep] + dirs,
                               capture_output=True, timeout=600, creationflags=flags)
                try:
                    with open(rep, encoding="utf-8") as fh:
                        out.append(json.load(fh))
                    os.remove(rep)
                except (OSError, ValueError):
                    out.append({"file": b, "error": True})
                task.sig.progress.emit(i + 1, len(blends))
            return out
        t = _Task(work)
        t.sig.progress.connect(lambda i, n: (self.bar.setRange(0, n), self.bar.setValue(i)))
        t.sig.done.connect(self._blends_done)
        self._t = t
        QThreadPool.globalInstance().start(t)

    def _blends_done(self, res):
        if isinstance(res, Exception):
            self.info.setText("Failed: %s" % res)
            return
        fixed = sum(r.get("fixed", 0) for r in res)
        still = sum(len(r.get("still_missing", [])) for r in res)
        self.info.setText("Blender relinked %d images in %d .blend files; %d still missing." % (
            fixed, len(res), still))
