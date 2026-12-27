"""Make a copy of an item or scene with smaller pictures: choose the size, see what it saves."""
from __future__ import annotations

import base64
import io
import os

from PySide6.QtCore import QEventLoop, Qt, QThreadPool
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QProgressDialog, QPushButton,
                               QRadioButton, QVBoxLayout)

from .. import APP_NAME, applog, bases, lighter, missing, texmem
from . import viewstate
from .workflow import _Window, plural

NEAR = {4096: "4K: hardly any difference, also close up", 2048: "2K: fine for a whole person or a room in the picture",
        1024: "1K: for things in the background"}


def _png(im) -> str:
    out = io.BytesIO()
    im.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def _why(left) -> str:
    """The items that were left out, with the reason."""
    lines = ["%s: %s" % (os.path.splitext(os.path.basename(p))[0], why) for p, why in left[:12]]
    return "\n".join(lines + (["and %d more" % (len(left) - 12)] if len(left) > 12 else []))


def possible(row) -> bool:
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf")


MOST = 200               # items at once


HEAVY = 4                # an item is very heavy when it takes a quarter of the graphics card
UNKNOWN = 4 * 1024 ** 3  # or this much, when the card is not known


def before_send(win, rows) -> list | None:
    """Offers the lighter copies of very heavy items that go to DAZ Studio. Returns what to send, or None to send nothing."""
    if not win.settings.get("daz_heavy_window", True):
        return rows
    sizes = {r.id: win.index.memory_of(r.id) for r in rows if possible(r) and not lighter.MARK.search(os.path.splitext(r.primary_path)[0])}
    if max(sizes.values(), default=0) < 1024 ** 3:      # the card is only asked for when it matters
        return rows
    name, has = texmem.card()
    limit = has // HEAVY or UNKNOWN
    heavy = [r for r in rows if sizes.get(r.id, 0) >= limit]
    if not heavy:
        return rows
    swap = {}
    for r in heavy:
        copies = [c for c in lighter.copies_of(win.index, r.primary_path) if c[2] and c[2] < sizes[r.id]]
        fits = [c for c in copies if c[2] < limit] or copies[-1:]
        new = win.index.get(fits[0][0]) if fits else None
        if new is not None and os.path.isfile(new.primary_path):
            swap[r.id] = (new, fits[0])
    if len(heavy) == 1:
        r = heavy[0]
        text = "\"%s\" takes %s of graphics memory in a render%s." % (
            r.name, texmem.size_text(sizes[r.id]), ", and your graphics card has %s" % texmem.size_text(has) if has else "")
    else:
        text = "%d of these items are very heavy for a render:\n%s" % (len(heavy), "\n".join(
            ["%s: %s" % (r.name, texmem.size_text(sizes[r.id])) for r in heavy[:8]]
            + (["and %d more" % (len(heavy) - 8)] if len(heavy) > 8 else [])))
    if swap:
        text += "\n\n" + ("Its lighter copy (%s) takes %s." % (swap[heavy[0].id][1][1], texmem.size_text(swap[heavy[0].id][1][2]))
                          if len(heavy) == 1 else "%d of them %s a lighter copy." % (len(swap), "has" if len(swap) == 1 else "have"))
    else:
        text += "\n\nA lighter copy with smaller pictures takes less. The original stays as it is."
    box = QMessageBox(QMessageBox.Question, APP_NAME, text, QMessageBox.Cancel, win)
    box.setTextFormat(Qt.PlainText)
    light = box.addButton(("Send the lighter copy" if len(swap) == 1 else "Send the lighter copies") if swap else
                          "Make a lighter copy..." if len(heavy) == 1 else "Make lighter copies...", QMessageBox.AcceptRole)
    as_is = box.addButton("Send as it is" if len(rows) == 1 else "Send as they are", QMessageBox.AcceptRole)
    box.setDefaultButton(light)
    never = QCheckBox("Don't ask again")
    box.setCheckBox(never)
    box.exec()
    chosen = box.clickedButton()
    if chosen not in (light, as_is):
        return None
    if never.isChecked():
        win.set_heavy_window(False)
    if chosen is as_is:
        return rows
    if not swap:
        win.make_lighter(paths=[r.primary_path for r in heavy])
        return None
    applog.log("send to DAZ: %d lighter copies instead" % len(swap))
    return [swap[r.id][0] if r.id in swap else r for r in rows]


def colors_to_fit(win, groups, resolver) -> bool:
    """Colors that go on a lighter copy get smaller pictures as well, or they would bring back what the copy saved.
    When an item has lighter copies, one of them can be in the scene, which only DAZ Studio sees: its colors get smaller
    pictures too, and the script there takes the right ones. False when the user cancelled."""
    from .tools import _Task
    todo = []
    for g, vs in groups:
        sizes = [lighter.size_of(b.primary_path) for b in g.bases]
        colors = [v for v in vs if v.need.type in bases.MATERIAL_TYPES]
        if sizes and all(sizes):
            todo += [(v, max(sizes), False) for v in colors]
        elif colors and not g.chosen:                # chosen: the item itself is added
            there = {s for b in g.bases for _i, s, _n in lighter.copies_of(win.index, b.primary_path)}
            todo += [(v, n, True) for n, s in lighter.SIZES.items() if s in there for v in colors]
    if not todo:
        return True
    roots = win.daz_library_roots()
    wait = QProgressDialog("Making the pictures of the color as small as those of the lighter copy..." if len(todo) == 1 else
                           "Making the pictures of %d colors as small as those of the lighter copy..." % len({id(v) for v, _s, _m in todo}),
                           "Cancel", 0, len(todo) * 100, win)
    wait.setWindowTitle(APP_NAME)
    wait.setWindowModality(Qt.WindowModal)
    wait.setAutoClose(False)
    wait.setAutoReset(False)
    wait.setMinimumDuration(400)

    def work(task):
        files, failed = [], []
        for n, (v, size, maybe) in enumerate(todo):
            if task.stop:
                break
            try:
                files.append((v, maybe and lighter.SIZES[size], lighter.for_copy(v.row.primary_path, size, roots, resolver, lambda i, t: task.sig.progress.emit(
                    n * 100 + 100 * i // max(1, t), 0), lambda: task.stop)))
            except Exception as e:                   # it still goes, with its own pictures
                if not task.stop:
                    if not maybe:
                        failed.append((v.row.primary_path, str(e)))
                    applog.log("color for a lighter copy: %s: %r" % (v.row.primary_path, e))
            task.sig.progress.emit((n + 1) * 100, 0)
        return files, failed
    task, got, loop = _Task(work), [], QEventLoop()

    def done(res):
        got.append(res)
        loop.quit()
    task.sig.progress.connect(lambda i, _n: got or wait.setValue(i))
    task.sig.done.connect(done)
    wait.canceled.connect(lambda: setattr(task, "stop", True))
    QThreadPool.globalInstance().start(task)
    if not got:
        loop.exec()
    wait.hide()
    wait.deleteLater()
    if task.stop:
        return False
    if isinstance(got[0], Exception):
        applog.log("colors for a lighter copy: %r" % got[0])
        return True
    files, failed = got[0]
    for v, size, path in files:
        if path != v.row.primary_path:
            if size:
                v.light[size] = path
            else:
                v.file = path
    if failed:
        QMessageBox.information(win, APP_NAME, "%s with full-size pictures, because smaller ones could not be made:\n\n%s" % (
            "This color is sent" if len(failed) == 1 else "These colors are sent", _why(failed)))
    return True


class LighterDialog(_Window):
    """For one item, or for several with one size for all."""

    def __init__(self, win, paths: list[str]):
        many = len(paths) > 1
        super().__init__(win, "Make lighter copies" if many else "Make a lighter copy", 560, 300)
        path = paths[0]
        self.many, self.plan, self.making = many, None, False
        lay = QVBoxLayout(self)
        name = os.path.splitext(os.path.basename(path))[0]
        head = QLabel("<b></b>", wordWrap=True)
        head.setText("Makes a copy of \"%s\" with smaller pictures, so that it takes less graphics memory in a render. "
                     "The original stays as it is." % name)
        if many:
            head.setText("Makes a copy of each of these %d items with smaller pictures, so that they take less graphics memory "
                         "in a render. The originals stay as they are." % len(paths))
        head.setTextFormat(Qt.PlainText)
        lay.addWidget(head)
        self.info = QLabel("Reading its pictures...", wordWrap=True)
        lay.addWidget(self.info)
        self.group = QButtonGroup(self)
        self.sizes = {}
        for size in lighter.SIZES:
            b = self.sizes[size] = QRadioButton(NEAR[size])
            b.hide()
            self.group.addButton(b, size)
            lay.addWidget(b)
        self.near, self.views = {}, QHBoxLayout()
        self.v_now, self.v_then = QLabel(), QLabel()
        for v in (self.v_now, self.v_then):
            v.setTextFormat(Qt.RichText)
            v.hide()
            self.views.addWidget(v)
        self.views.addStretch(1)
        lay.addLayout(self.views)
        self.group.idToggled.connect(lambda _i, on: on and self._show_near())
        self.note = QLabel(("The copies are saved beside the originals, their pictures in \"%s\" of your library." if many else
                           "The copy is saved beside the original, its pictures in \"%s\" of your library. A color "
                           "that you put on it later gets smaller pictures too.") % lighter.FOLDER, wordWrap=True)
        self.note.setStyleSheet("color:#999")
        lay.addWidget(self.note)
        lay.addStretch(1)
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_make = QPushButton("Make the copies" if many else "Make the copy")
        self.b_make.setEnabled(False)
        self.b_make.clicked.connect(self.make)
        self.b_close = QPushButton("Cancel")
        self.b_close.clicked.connect(self.close)
        row.addWidget(self.b_make)
        row.addWidget(self.b_close)
        lay.addLayout(row)
        roots = win.missing_roots()
        if many:
            self.bar.show()
            self.run(lambda t: lighter.look_all(paths, missing.Resolver(roots), t.sig.progress.emit, lambda: t.stop),
                     self._looked, progress=self._progress)
        else:
            self.run(lambda _t: lighter.look(path, missing.Resolver(roots)), self._looked)

    def _looked(self, plan):
        if isinstance(plan, Exception):
            self._failed(plan)
            return
        self.plan = plan
        self.bar.hide()
        text = "%s pictures take %s of graphics memory now." % (
            "The" if self.many else "Its", texmem.size_text(plan.now)) if plan.now else ""
        if self.many:
            text = "%s can be made lighter. %s" % (plural(len(plan.plans), "item"), text)
            if plan.skipped:
                text += "\n%s left out: they have no large pictures, or they are lighter copies themselves." % (
                    plural(len(plan.skipped), "item") + (" is" if len(plan.skipped) == 1 else " are"))
                self.info.setToolTip(_why(plan.skipped))
        if plan.kept:
            text += " %s as they are: they are missing, made of several layers, or of a kind that is not made smaller." % (
                "1 picture stays" if plan.kept == 1 else "%d pictures stay" % plan.kept)
        self.info.setText(text)
        for size, b in self.sizes.items():
            n = len(plan.larger(size))
            b.setVisible(bool(n))
            if n:
                b.setText("%s\n%s, instead of %s (%s smaller)" % (
                    NEAR[size], texmem.size_text(plan.after(size)), texmem.size_text(plan.now), plural(n, "picture")))
        there = [s for s, b in self.sizes.items() if not b.isHidden()]
        if not there:
            self.info.setText("The pictures of these items are small already, or can't be made smaller." if self.many else
                              "Its pictures are small already: none is larger than 1024 pixels." if plan.now else
                              "This file has no pictures of its own that could be made smaller.")
            self.note.hide()
            return
        self.sizes[2048 if 2048 in there else there[-1]].setChecked(True)
        self.b_make.setEnabled(True)
        # of several items: the one that needs the most
        plan = max(plan.plans, key=lambda p: p.now) if self.many else plan
        self.run(lambda _t: lighter.close_up(plan), self._close_up)

    def _close_up(self, near):
        if isinstance(near, Exception):              # the copy can be made without it
            applog.log("lighter copy, close-up: %r" % near)
            return
        self.near = near
        self._show_near()

    def _show_near(self):
        """A piece of one of its pictures now, and with the chosen size."""
        size = self.group.checkedId()
        for v, key, title in ((self.v_now, 0, "Close up now"), (self.v_then, size, "With %s" % lighter.SIZES.get(size, ""))):
            im = self.near.get(key) if size in self.near else None
            v.setVisible(im is not None)
            if im is not None:
                v.setText("%s<br><img src='data:image/png;base64,%s'>" % (title, _png(im)))
        if self.near:                               # room for the pieces, without making a larger window small
            self.layout().activate()
            self.resize(self.size().expandedTo(self.sizeHint()).expandedTo(self.layout().totalMinimumSize()))

    def make(self):
        size, plan, roots = self.group.checkedId(), self.plan, self.win.daz_library_roots()
        self.b_make.setEnabled(False)
        for b in self.sizes.values():
            b.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()

        self.making = True
        if self.many:
            roots_too = self.win.missing_roots()
            self.b_close.setText("Stop")
            self.run(lambda t: lighter.make_all(plan, size, roots, missing.Resolver(roots_too), t.sig.progress.emit, lambda: t.stop),
                     self._made_all, progress=self._progress)
            return

        def work(task):
            return lighter.make(plan, size, roots, lambda i, n: task.sig.progress.emit(i, n), lambda: task.stop)
        self.run(work, self._made, progress=self._progress)

    def _progress(self, i, n):
        self.bar.setRange(0, n)
        self.bar.setValue(i)

    def _failed(self, exc):
        self.bar.hide()
        self.making = False
        if not isinstance(exc, lighter.CantDo):
            applog.log("lighter copy: %r" % exc)
        self.info.setText(str(exc))
        for b in self.sizes.values():
            b.setEnabled(True)
        self.b_make.setEnabled(self.plan is not None)

    def _made(self, path):
        if isinstance(path, Exception):
            self._failed(path)
            return
        applog.log("lighter copy: %s" % path)
        win, name = self.win, os.path.splitext(os.path.basename(path))[0]
        self.close()
        lib = win.index.library_for_path(path)
        if lib is None:
            QMessageBox.information(win, APP_NAME, "The lighter copy is saved:\n%s" % path)
            return

        def then():
            r = win.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
            if r:
                win.reveal_asset(r[0])
            win.statusBar().showMessage("\"%s\" is in your library, ready to send." % name, 15000)
        win.rescan(only=lib["id"], then=then, quick={os.path.dirname(path)})

    def _made_all(self, res):
        if isinstance(res, Exception):
            self._failed(res)
            return
        made, left = res
        self.making = False
        applog.log("lighter copies: %d made, %d not" % (len(made), len(left)))
        win = self.win
        self.close()
        if made:
            text = "%s made. The originals are as they were." % plural(len(made), "lighter copy", "lighter copies")
        else:
            text = "No lighter copy was made."
        if left:
            text += "\n\nNot made: %s\n%s" % (plural(len(left), "item"), _why(left))
        box = QMessageBox(QMessageBox.Information, APP_NAME, text, QMessageBox.Ok, win)
        box.setAttribute(Qt.WA_DeleteOnClose)
        libs = {}
        for p in made:
            lib = win.index.library_for_path(p)
            if lib is not None:
                libs.setdefault(lib["id"], set()).add(os.path.dirname(p))
        if libs:
            def show():
                if win.scan_worker and win.scan_worker.isRunning():     # they are not in the list before that
                    win.pending_after_scan.append(show)
                    return
                marks = {os.path.normpath(p) for p in made}
                viewstate.show_picked(win, [r[0] for r in win.index.conn.execute(
                    "SELECT id FROM assets WHERE primary_path IN (%s)" % ",".join("?" * len(marks)), sorted(marks))],
                    "Lighter copies")
            box.addButton("Show them", QMessageBox.ActionRole).clicked.connect(show)
        for lib, dirs in libs.items():
            win.rescan(only=lib, quick=dirs)
        box.open()

    def reject(self):                   # Esc
        self.close()

    def closeEvent(self, e):
        if self.many and self.making and self.task:         # the copies that are whole stay, and get into the list
            self.task.stop = True
            self.b_close.setEnabled(False)
            self.info.setText("Stopping...")
            e.ignore()
            return
        if self.task:
            self.task.stop = True
        super().closeEvent(e)
