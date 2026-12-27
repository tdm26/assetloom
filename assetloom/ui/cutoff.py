"""An install that AssetLoom or the PC stopped in the middle of: finish it, take it back or leave it."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from .. import APP_NAME, applog, zipinstall
from .tools import _Task


def ask(win) -> QMessageBox | None:
    """At the start: one question about the newest cut-off install. The window stays usable."""
    recs = [r for r in zipinstall.cut_off() if not r.get("left") and os.path.isdir(r["root"])]
    if not recs:
        return None
    rec = recs[0]
    n = len(rec["created"]) + len(rec["replaced"])
    here = os.path.exists(rec["zip"])
    applog.log("install cut off: %s, %d files came in" % (os.path.basename(rec["zip"]), n))
    box = QMessageBox(QMessageBox.Warning, APP_NAME, "Installing \"%s\" was cut off." % rec["name"], parent=win)
    box.setInformativeText(
        "AssetLoom or the PC stopped before it was done. %s in your library so far, so the item may not work yet.%s" % (
            "1 file is" if n == 1 else "%s files are" % "{:,}".format(n),
            "" if here else "\n\nThe download is no longer at %s." % rec["zip"]))
    finish = box.addButton("Finish installing...", QMessageBox.AcceptRole) if here else None
    back = box.addButton("Take it out again", QMessageBox.DestructiveRole)
    leave = box.addButton("Leave it as it is", QMessageBox.RejectRole)
    box.setDefaultButton(finish or leave)
    box.setAttribute(Qt.WA_DeleteOnClose)

    def chosen(b):
        if b is finish and finish is not None:
            win.install_zips([rec["zip"]], ready=True)
        elif b is back:
            take_back(win, rec)
        elif b is leave:
            zipinstall.leave_cut_off(rec)
    box.buttonClicked.connect(chosen)
    box.open()
    return box


def take_back(win, rec) -> None:
    def done(res):
        if isinstance(res, Exception):
            QMessageBox.warning(win, APP_NAME, "Could not take it out completely: %s" % res)
            return
        win.statusBar().showMessage("\"%s\" is out of your library again. Its files are in the Recycle Bin." % rec["name"], 15000)
        win.after_install([rec])

    win.statusBar().showMessage("Taking \"%s\" out of your library..." % rec["name"])
    win._cutoff_task = task = _Task(lambda _t: zipinstall.undo(rec))
    task.sig.done.connect(done)
    win.pool.start(task)
