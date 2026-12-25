"""Finds morph files that make DAZ Studio say "Duplicate Formulas Found", and repairs them (see formulas.py): some
minutes after the start, after every scan that brought something new, and from Tools > DAZ Studio."""
import html
import os

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QLabel, QMessageBox

from .. import APP_NAME, applog, formulas


WAIT = "Checking the morph files of your Genesis figures. The first time takes some minutes, and you can go on working..."


class FormulaWorker(QThread):
    def __init__(self, roots, fix):
        super().__init__()
        self.roots, self.fix, self._stop, self.result, self.error = roots, fix, False, {}, ""

    def stop(self):
        self._stop = True

    def run(self):
        try:
            self.result = formulas.run(self.roots, self.fix, lambda: self._stop)
        except (OSError, ValueError) as e:
            self.error = str(e)


def names(paths, limit=8) -> str:
    out = [os.path.splitext(os.path.basename(p))[0] for p in paths]
    return "\n".join(out[:limit]) + ("\n... and %d more" % (len(out) - limit) if len(out) > limit else "")


def summary(res: dict) -> str:
    """What one check did, in words."""
    fixed, failed = res.get("fixed") or [], res.get("failed") or []
    done = {os.path.normcase(p) for p in fixed} | {os.path.normcase(p) for p, _why in failed}
    rest = [f for f in res.get("found") or [] if os.path.normcase(f[0]) not in done]
    out = []
    if fixed:
        out.append("Repaired %d morph file%s that made DAZ Studio say \"Duplicate Formulas Found\":\n\n%s\n\nThe "
                   "original%s kept, and Tools > DAZ Studio can put %s back. In a scene that is open now, the change "
                   "shows after you load the figure again." % (
                       len(fixed), "" if len(fixed) == 1 else "s", names(fixed),
                       " is" if len(fixed) == 1 else "s are", "it" if len(fixed) == 1 else "them"))
    if rest:
        out.append("%d file%s set the same thing twice and %s left as %s:\n\n%s" % (
            len(rest), "" if len(rest) == 1 else "s", "was" if len(rest) == 1 else "were",
            "it is" if len(rest) == 1 else "they are", names([f[0] for f in rest])))
    if failed:
        out.append("Could not repair:\n\n" + "\n".join("%s: %s" % (os.path.basename(p), why) for p, why in failed[:8]))
    if res.get("pairs"):
        out.append("DAZ Studio's log also names files of two products that set the same thing. Only one of each two "
                   "can work, so these are for you to decide:\n\n" + "\n".join(
                       "%s\n   and %s" % tuple(os.path.basename(p) for p in pair) for pair in res["pairs"][:6]))
    return "\n\n".join(out) or "No morph file sets the same thing twice."


def start(win, asked=False) -> bool:
    """Check now. ``asked``: from the menu, so repair in any case and say what came out."""
    w = getattr(win, "formula_worker", None)
    if w is not None and w.isRunning():
        if asked:
            win.formula_asked = True
            win.statusBar().showMessage(WAIT)
        return False
    if not asked and (not win.settings.get("fix_formulas", True) or win.scan_worker and win.scan_worker.isRunning()):
        return False
    roots = win.install_libraries()
    if not roots:
        return False
    win.formula_asked = asked
    win.formula_worker = w = FormulaWorker(roots, "all" if asked else True)
    w.finished.connect(lambda: _done(win, w))
    w.start()
    if asked:
        win.statusBar().showMessage(WAIT)
    return True


def later(win, seconds: int) -> None:
    QTimer.singleShot(seconds * 1000, win, lambda: start(win))


def _done(win, w):
    asked, win.formula_asked = win.formula_asked, False
    if w.error:
        applog.log("formulas: %s" % w.error)
        if asked:
            QMessageBox.warning(win, APP_NAME, "The morph files could not be checked: %s" % w.error)
        return
    r = w.result
    if r.get("looked") or r.get("fixed") or r.get("failed"):
        applog.log("formulas: %d files read, %d set something twice, %d repaired %s%s" % (
            r["looked"], len(r["found"]), len(r["fixed"]), "; ".join(map(os.path.basename, r["fixed"][:5])),
            "".join(", failed %s: %s" % (os.path.basename(p), why) for p, why in r["failed"][:3])))
    if asked:
        win.statusBar().clearMessage()
        QMessageBox.information(win, APP_NAME, summary(r))
    elif r.get("fixed"):
        label = getattr(win, "formula_label", None)
        if label is None:
            label = win.formula_label = QLabel("")
            label.setStyleSheet("padding:0 8px")
            label.linkActivated.connect(lambda _h: (label.hide(), QMessageBox.information(win, APP_NAME, label.says)))
            win.statusBar().addPermanentWidget(label)
        label.says = summary(r)
        n = len(r["fixed"])
        label.setText('<a style="color:#7ec87e" href="x">%s</a>' % (
            html.escape("%s repaired for DAZ Studio" % (names(r["fixed"]) if n == 1 else "%d morphs" % n))))
        label.show()


def put_back(win) -> None:
    kept = formulas.repaired()
    if not kept:
        QMessageBox.information(win, APP_NAME, "AssetLoom has not repaired any morph file.")
        return
    if QMessageBox.question(win, APP_NAME, "Put the original of %s back?\n\n%s\n\nDAZ Studio will say \"Duplicate "
                            "Formulas Found\" again." % (
                                "this morph file" if len(kept) == 1 else "these %d morph files" % len(kept),
                                names([r["path"] for r in kept]))) != QMessageBox.Yes:
        return
    back, left = formulas.undo()
    applog.log("formulas: %d originals put back, %d left" % (len(back), len(left)))
    QMessageBox.information(win, APP_NAME, "%d original%s put back.%s" % (
        len(back), " is" if len(back) == 1 else "s are",
        "\n\nLeft alone, because the file changed since or could not be written:\n" + names(left) if left else ""))
