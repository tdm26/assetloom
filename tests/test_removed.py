"""Items taken out of the view, or off the missing files, stay away until they are brought back."""
import json
import os
import subprocess
import sys

from assetloom import backup, missing
from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make(tmp_path, n=4):
    root = tmp_path / "lib"
    d = root / "People" / "Genesis 9" / "Clothing" / "V" / "Dress"
    d.mkdir(parents=True)
    (root / "data").mkdir()
    for i in range(n):
        (d / ("Dress %d.duf" % i)).write_text(json.dumps({
            "asset_info": {"type": "wearable"},
            "scene": {"nodes": [{"url": "/data/V/Gone/gone.dsf#a"}]}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    check(ix, root)
    return ix, lib, root, {r.name: r.id for r in ix.search()}


def check(ix, root):
    res = missing.Resolver([str(root)])
    missing.store(ix, [(a, missing.check_file(p, res), os.path.getmtime(p))
                       for a, p in ix.conn.execute("SELECT id, primary_path FROM assets").fetchall()])


def everywhere(ix, lib):
    """Every place an item can turn up in: the ids each of them shows."""
    from assetloom.ui.main_window import group_products_fast, products_of_everything
    rows = ix.search(lazy=True)
    first = rows[0]
    out = {"all": set(rows.ids), "full rows": {r.id for r in ix.search()},
           "words": set(ix.search("dress", lazy=True).ids), "type": set(ix.search(types=["daz"], lazy=True).ids),
           "added": set(ix.search(lazy=True, sort="added").ids), "18+": set(ix.search(lazy=True, adult="hide").ids),
           "missing": set(ix.search(missing="only", lazy=True).ids),
           "related": {r.id for r in ix.related(first)} | {first.id},
           "cards": {i for c in products_of_everything(ix, rows.ids) for i in c.meta["item_ids"]},
           "some cards": {i for c in group_products_fast(ix, rows.ids) for i in c.meta["item_ids"]}}
    assert ix.counts() == {"daz": len(rows)} and sum(ix.dir_counts(lib).values()) == len(rows)
    assert sum(n for _s, n in ix.subtypes("daz")) == len(rows)
    return out


def test_a_removed_item_is_in_no_result(tmp_path):
    ix, lib, root, ids = make(tmp_path)
    every = set(ids.values())
    assert all(v == every for v in everywhere(ix, lib).values())
    gone = {ids["Dress 1"], ids["Dress 2"]}
    ix.set_mark(gone, "hidden", True)
    for where, got in everywhere(ix, lib).items():
        assert got == every - gone, where
    assert missing.missing_ids(ix) == every - gone and missing.counts(ix) == (4, 2)
    assert [e["items"] for e in missing.wanted_products(ix)] == [2]
    assert set(ix.search("is:hidden", lazy=True).ids) == gone
    # a new scan, a new check and a restart leave it alone, and the files are untouched
    ix.replace_library_assets(lib, scan_root(str(root)))
    check(ix, root)
    ix = Index(str(tmp_path / "db.sqlite"))
    assert everywhere(ix, lib)["all"] == every - gone and len(list(root.rglob("*.duf"))) == 4
    ix.set_mark(gone, "hidden", False)
    assert all(v == every for v in everywhere(ix, lib).values())


def test_deleted_items_do_not_count(tmp_path):
    ix, lib, root, ids = make(tmp_path)
    assert missing.counts(ix)[1] == 4
    (next(root.rglob("Dress 1.duf"))).unlink()
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert missing.counts(ix)[1] == 3
    ix.conn.execute("UPDATE missing_files SET rev = 0")
    assert missing.outdated(ix) == 3


def test_an_item_can_only_leave_the_missing_files(tmp_path):
    ix, lib, root, ids = make(tmp_path)
    one = ids["Dress 1"]
    ix.set_mark([one], "miss_ok", True)
    check(ix, root)
    assert one not in missing.missing_ids(ix) and missing.counts(ix) == (4, 3)
    assert one not in {r.id for r in ix.search(missing="only")} and len(ix.search()) == 4
    assert [r.id for r in ix.search(missing="own")] == [r.id for r in ix.search(missing="complete")] == [one]
    assert one not in missing.wanted_products(ix)[0]["ids"]
    ix.set_mark([one], "miss_ok", False)
    assert len(missing.missing_ids(ix)) == 4


def test_marks_are_in_the_backup(tmp_path):
    ix, _lib, _root, ids = make(tmp_path)
    ix.set_mark([ids["Dress 1"]], "hidden", True)
    ix.set_mark([ids["Dress 2"]], "miss_ok", True)
    state = json.loads(json.dumps(backup.snapshot(ix)))
    ix.set_mark(ids.values(), "hidden", False)
    ix.set_mark(ids.values(), "miss_ok", False)
    ix.set_mark([ids["Dress 3"]], "hidden", True)
    backup.restore(ix, state)
    assert ix.marked_ids("hidden") == {ids["Dress 1"], ids["Dress 3"]} and ix.marked_ids("miss_ok") == {ids["Dress 2"]}
    backup.restore(ix, state, replace=True)
    assert ix.marked_ids("hidden") == {ids["Dress 1"]}


RUN = r'''
import json, os, sys, time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QTextBrowser
from PySide6.QtCore import QUrl
app = QApplication([])
sys.path.insert(0, sys.argv[2])
from test_removed import make
from pathlib import Path
from assetloom import config
from assetloom.ui import main_window as M, viewstate
config.ensure_dirs()
ix, lib, root, ids = make(Path(sys.argv[1]))
config.DB_PATH = str(Path(sys.argv[1]) / "db.sqlite")
recheck = M.MainWindow._recheck_flagged
for n in ("sync_now", "resume_analyze", "refresh_daz_scripts", "_auto_fix", "_auto_backup", "check_updates",
          "start_watching", "rescan_after_update", "start_analyze", "_check_missing_current", "_recheck_flagged"):
    if hasattr(M.MainWindow, n):
        setattr(M.MainWindow, n, lambda s, *a, **k: None)
M.MainWindow.first_run = lambda s: None     # the welcome window would wait for a click
w = M.MainWindow()
w.show()
def wait(s=0.2):
    end = time.time() + s
    while time.time() < end:
        app.processEvents(); time.sleep(0.005)
def shown():
    return sorted(w.model.index(i).data(Qt.UserRole).name for i in range(w.model.rowCount()))
def labels(rows):
    m = QMenu(); w._marks_menu(m, rows); return [a.text() for a in m.actions()]
wait(0.5)
w.missing_combo.setCurrentIndex(w.missing_combo.findData("only")); wait()
assert len(shown()) == 4, shown()
w.view.setCurrentIndex(w.model.index(0)); wait()
name = w.current.name
assert "assetloom:hide" in w.d_miss.text() and "assetloom:drop" in w.d_miss.text(), w.d_miss.text()
assert labels([w.current]) == ["Remove from my view", "Only take off my missing files"]
w._missing_link("assetloom:hide"); wait()
assert name not in shown() and len(shown()) == 3
w.missing_combo.setCurrentIndex(0); wait()
assert name not in shown() and len(shown()) == 3
w.show_hidden_items(); wait()
assert shown() == [name] and "Removed from my view" in w.crumbs.text()
rows = [w.model.index(0).data(Qt.UserRole)]
assert labels(rows)[0] == "Bring back to my view"
w.hide_rows(rows, False); wait()
assert shown() == [] and "Nothing is removed" in w.empty_label.text()
w._empty_link("back"); wait(0.5)
assert len(shown()) == 4
# only off the missing files, and back
w.view.setCurrentIndex(w.model.index(1)); wait()
w._missing_link("assetloom:drop"); wait()
assert len(shown()) == 4 and w.current.id not in w.model.missing_ids and "putback" in w.d_miss.text()
w._missing_batch([(w.current.id, {"missing": ["/data/V/Gone/gone.dsf"], "refs": 1,
                    "needs": M.missing.stored(ix, w.current.id)["needs"]}, 1)]); wait()
assert w.current.id not in w.model.missing_ids
w._missing_link("assetloom:putback"); wait()
assert w.current.id in w.model.missing_ids
# results that arrive during a scan wait for it, and so do those that meet a locked database
class Busy:
    on = True
    def isRunning(self): return Busy.on
one = w.current.id
good = [(one, {"missing": [], "refs": 1, "needs": []}, 1)]
bad = [(one, {"missing": ["/data/V/Gone/gone.dsf"], "refs": 1, "needs": M.missing.stored(ix, one)["needs"]}, 1)]
w.scan_worker = Busy()
w._missing_batch(good); wait()
assert M.missing.stored(ix, one)["n"] == 1 and one in w.model.missing_ids
Busy.on = False
wait(1.3)
assert M.missing.stored(ix, one)["n"] == 0 and one not in w.model.missing_ids
import sqlite3
other = sqlite3.connect(config.DB_PATH)
other.execute("BEGIN IMMEDIATE")
w.index.conn.execute("PRAGMA busy_timeout=50")
w._missing_batch(bad)
assert M.missing.stored(ix, one)["n"] == 0
other.rollback()
wait(1.3)
assert M.missing.stored(ix, one)["n"] == 1 and one in w.model.missing_ids
w.scan_worker = None
# filling the list again does not read the open item's files again, another item does
reads = []
fill = M.MainWindow._fill_files
M.MainWindow._fill_files = lambda s, r: (reads.append(r.id), fill(s, r))
w.refresh(); wait()
assert reads == [] and w.d_files.count() == 1 and w.current is not None
w.view.setCurrentIndex(w.model.index(0)); wait()
assert reads == [w.current.id]
# related items: their pictures come in later, and adult ones are blurred
w.model.icons.clear(); w._details_of = None
w._open_details(w.view.currentIndex())
first = w.d_related.item(0)
assert first.icon().cacheKey() == w.model.blank.cacheKey()
wait(1.5)
rid = first.data(Qt.UserRole)
assert rid in w.model.icons and first.icon().cacheKey() == w.model.icons[rid].cacheKey()
w.model.blur_ids = {rid}
w._related_picture(rid, "x")
sharp, seen = (i.pixmap(40, 40).toImage() for i in (w.model.icons[rid], first.icon()))
assert sharp != seen
w.model.blur_ids = set()
# the items a product is needed for, and back to the view from before
def look(dlg):
    dlg.findChild(QTextBrowser).anchorClicked.emit(QUrl("assetloom:show:0"))
QDialog.exec = look
before, all_names = dict(w.filter), shown()
w.show_wanted_products(); wait()
want = M.missing.wanted_products(w.index)[0]
assert {w.model.index(i).data(Qt.UserRole).id for i in range(w.model.rowCount())} == set(want["ids"])
assert viewstate.showing_added(w) and want["name"] in w._picked_title
again = []
QDialog.exec = lambda dlg: again.append(dlg.windowTitle())
w._crumb_clicked("wanted"); wait()
assert again and w.filter == before and shown() == all_names
# files that came in: the items that are complete now are offered
viewstate.leave_added(w); wait()
flagged = set(w.model.missing_ids)
need = {f for i in flagged for g in M.missing.stored(w.index, i)["needs"] for f in g["files"]}
for f in need:
    (root / f).parent.mkdir(parents=True, exist_ok=True); (root / f).write_bytes(b"x")
w.missing_roots = lambda: [str(root)]
recheck(w); wait(1.5)
assert flagged and not w.model.missing_ids and w.done_label.isVisible(), (flagged, w.model.missing_ids)
w._show_completed(); wait()
assert {w.model.index(i).data(Qt.UserRole).id for i in range(w.model.rowCount())} == flagged
assert not w.done_label.isVisible() and "wanted" not in w.crumbs.text()
viewstate.leave_added(w); wait()
for f in need:
    (root / f).unlink()
for i in flagged:
    w.model.missing_ids.add(i)
recheck(w); wait(1.5)
assert w.model.missing_ids == flagged and not w.done_label.isVisible()
# only some files came in: the quick look reads just the items that wait for them, others stay flagged
M.missing.store(ix, [(i, {"missing": ["data/V/P%d/x.dsf" % n], "refs": 1, "needs": [
    {"vendor": "V", "product": "P%d" % n, "kind": "product files", "files": ["data/V/P%d/x.dsf" % n]}]}, 1)
    for n, i in enumerate(sorted(flagged))])
(root / "data/V/P1").mkdir(parents=True, exist_ok=True); (root / "data/V/P1/x.dsf").write_bytes(b"x")
res = M.missing.Resolver([str(root)])
assert [i for i, _p in M.missing.with_arrived_files(w.index, res)] == [sorted(flagged)[1]]
# just installed: the new items are checked by themselves, right after the scan
told = []
w.new_checked.connect(lambda n, need: told.append((n, need)))
new = sorted(flagged)[:2]
w.index.conn.execute("DELETE FROM missing_files WHERE asset_id IN (?,?)", new); w.index.conn.commit()
w._new_files = {os.path.normcase(os.path.normpath(w.index.get(i).primary_path)) for i in new}
w._miss_auto_idle = True
recheck(w)
end = time.time() + 40
while not told and time.time() < end:
    wait(.2)
assert [n for n, _x in told] == [2] and w._new_files == set(), told
assert set(told[0][1]["missing"]) == {i for i in new if i in w.model.missing_ids} and told[0][1]["missing"]
assert told[0][1]["products"], told
assert w.need_label.isVisible() and w._need_ids == told[0][1]["missing"]
# copied in by hand: the scan that finds it has it checked too
M.MainWindow._recheck_flagged = recheck
old = next(w.index.get(i).primary_path for i in flagged)
late = os.path.join(os.path.dirname(old), "Copied In.duf")
Path(late).write_text(json.dumps({"scene": {"nodes": [{"url": "/data/V/Copied/c.dsf#x"}]}}))
os.utime(late, (time.time() - 60,) * 2)
w.rescan()
end = time.time() + 40                      # the scan and the check of what it found: as long as the machine needs
while (len(told) < 2 or w.missing_worker_busy()) and time.time() < end:
    wait(.2)
wait(1.5)                                   # and the longer look that follows it
while w.missing_worker_busy() and time.time() < end:
    wait(.2)
assert [n for n, _x in told] == [2, 1], told
one = told[1][1]["missing"]
assert len(one) == 1 and w.index.get(one[0]).name == "Copied In" and one[0] in w._need_ids
# its file comes in: it leaves the list by itself
c = root / "data/V/Copied/c.dsf"
c.parent.mkdir(parents=True); c.write_text("{}")
w._recheck_flagged(); wait(1.5)
assert one[0] not in w._need_ids and w._need_ids
w._show_needing(); wait()
assert not w.need_label.isVisible() and viewstate.showing_added(w)
assert M.missing.with_arrived_files(w.index, res, lambda: True) == []
# files that come in while a check runs: that check is stopped, and a new look follows
class Slow(M.MissingWorker):
    def run(self):
        while not self._stop:
            time.sleep(0.01)
w.missing_worker = slow = Slow([], []); slow.start()
kinds = []
begin = M.MainWindow._start_look
M.MainWindow._start_look = lambda s, quick: (kinds.append(quick), begin(s, quick))
recheck(w); recheck(w); wait(1.5)
assert slow._stop and kinds == [True, False], kinds
M.MainWindow._start_look = begin
# a check the user asked for is not stopped
w.missing_worker = slow = Slow([], []); slow.asked = True; slow.start()
recheck(w); wait(0.5)
assert not slow._stop and w._look_again
slow.stop(); wait(1.5)
assert not w._look_again
# the open list of products is shown again without what came in
calls = []
show = M.MainWindow.show_wanted_products
M.MainWindow.show_wanted_products = lambda s, typed="", at=0: calls.append((typed, at))
class Open(QDialog):
    def isVisible(self): return True
w._wanted_dlg = Open(); QTextBrowser(w._wanted_dlg)
w._reopen_wanted(); wait()
assert calls == [("", 0)]
M.MainWindow.show_wanted_products = show
w._wanted_dlg = None
(root / "data/V/P1/x.dsf").unlink()
M.missing.store(ix, [(i, M.missing.check_file(ix.get(i).primary_path, M.missing.Resolver([str(root)])), 1) for i in flagged])
w.model.missing_ids |= flagged
w.done_label.hide()
# what they miss is on the drive in the wrong folder: said in the status line, until it is turned down
def with_found(ids):
    M.missing.store(ix, [(i, {"missing": ["Runtime/%s.jpg" % i], "refs": 1, "needs": [
        {"vendor": "V", "product": "P", "kind": "textures", "files": ["Runtime/%s.jpg" % i],
         "found": {"Runtime/%s.jpg" % i: str(root / "Props" / "x.jpg")}}]}, 1) for i in ids])
real_put, asked = w.put_in_place, []
w.put_in_place = lambda found: asked.append(len(found)) or False
some = sorted(flagged)
with_found(some[:1]); w._report_fixable()
assert w.fix_label.isVisibleTo(w) and "1 item can be fixed" in w.fix_label.text(), w.fix_label.text()
w._fix_clicked()
assert asked == [1] and not w.fix_label.isVisibleTo(w)
w._report_fixable()
assert not w.fix_label.isVisibleTo(w)
with_found(some); w._report_fixable()
assert w.fix_label.isVisibleTo(w) == (len(some) > 1)
w.put_in_place = lambda found: True
w._fix_clicked()
assert w.settings["fixable_seen"] == 0
w.put_in_place = real_put
M.missing.store(ix, [(i, M.missing.check_file(ix.get(i).primary_path, M.missing.Resolver([str(root)])), 1) for i in flagged])
# a download the user kept has what is missing: it is offered by the item and by the product
import zipfile
from assetloom import saved
(root / "server").mkdir()
with zipfile.ZipFile(root / "server" / "Kept.zip", "w") as z:
    for f in need:
        z.writestr("Content/" + f, "x")
conn = saved.open_db(); saved.scan(conn, [str(root / "server")]); conn.close()
got = []
w.install_zips = lambda paths=(), ready=False: got.append(([os.path.basename(p) for p in paths], ready))
w._open_details(w.model.index(0)); wait()
assert "Kept.zip" in w.d_miss.text(), w.d_miss.text()
w._missing_link("assetloom:fromsaved")
# and all saved downloads that help any item, not only the one looked at
assert "Install them for all my items" in w.d_miss.text()
for name, f in (("Other.zip", "data/V/Other/a.dsf"), ("Unneeded.zip", "data/V/None/a.dsf")):
    with zipfile.ZipFile(root / "server" / name, "w") as z:
        z.writestr("Content/" + f, "x")
conn = saved.open_db(); saved.scan(conn, [str(root / "server")]); conn.close()
paths = M.missing.paths_to_get
M.missing.paths_to_get = lambda index: paths(index) | {"data/v/other/a.dsf"}
w._missing_link("assetloom:allsaved")
names, ready = got.pop()
assert sorted(names) == ["Kept.zip", "Other.zip"] and ready, names
M.missing.paths_to_get = paths
texts = []
def take(dlg):
    tb = dlg.findChild(QTextBrowser)
    texts.append(tb.toPlainText())
    if len(texts) == 1:
        tb.anchorClicked.emit(QUrl("assetloom:fromsaved:0"))
QDialog.exec = take
w.show_wanted_products(); wait()
assert got == [(["Kept.zip"], True)] * 2 and "In your saved downloads: Kept.zip" in texts[0], (got, texts)
os.remove(os.path.join(M.config.HOME, "saved.sqlite"))
# all items of one product at once, from "What do I need to get?"
opened = []
def run(dlg):
    tb = dlg.findChild(QTextBrowser)
    opened.append(tb.toPlainText())
    if len(opened) == 1:
        tb.anchorClicked.emit(QUrl("assetloom:hide:0"))
QDialog.exec = run
w.show_wanted_products(); wait()
assert len(opened) == 2 and "Remove from my view" in opened[0] and "Nothing is missing" in opened[1], opened
assert shown() == []
w.close()
print("DONE")
'''


def test_the_window(tmp_path):
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT,
               HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    r = subprocess.run([sys.executable, "-c", RUN, str(tmp_path), os.path.join(ROOT, "tests")], env=env, cwd=ROOT,
                       capture_output=True, text=True, timeout=90)
    assert "DONE" in r.stdout, r.stderr[-3000:]


def test_product_cards_are_ready_before_the_products_view_opens(tmp_path, monkeypatch):
    from assetloom.ui import main_window as mw
    ix, lib, root, ids = make(tmp_path)
    mw.warm_products(ix)
    made = []
    real = mw.group_products_fast
    monkeypatch.setattr(mw, "group_products_fast", lambda index, i: made.append(len(i)) or real(index, i))
    shown = lambda: mw.products_of_everything(ix, ix.search(lazy=True).ids)      # noqa: E731
    (card,) = shown()
    assert made == [] and card.meta["count"] == 4
    ix.set_mark({ids["Dress 1"]}, "hidden", True)
    (less,) = shown()                          # only that product's card is made again
    assert made == [3] and less.meta["count"] == 3 and less.name == card.name and less.id == card.id
    ix.set_mark(set(ids.values()), "hidden", True)
    assert shown() == []
    mw.warm_products(ix)
    ix.set_mark(set(ids.values()), "hidden", False)
    assert shown()[0].meta["count"] == 4 and made == [3]


def test_a_folder_stays_away_with_what_is_added_to_it(tmp_path):
    ix, lib, root, ids = make(tmp_path)
    folder = root / "People" / "Genesis 9" / "Clothing" / "V"
    other = root / "People" / "Genesis 9" / "Clothing" / "V2"        # the name starts the same
    other.mkdir()
    (other / "Poncho.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))

    def scan():
        ix.replace_library_assets(lib, scan_root(str(root)))
        return {r.name for r in ix.search()}

    scan()
    assert set(ix.hide_dir(str(folder))) == set(ids.values()) and ix.hide_dir(str(folder)) == []
    assert scan() == {"Poncho"}
    for where, got in everywhere(ix, lib).items():
        assert not got & set(ids.values()), (where, got)
    (folder / "Dress" / "Dress 9.duf").write_text((folder / "Dress" / "Dress 1.duf").read_text())
    assert scan() == {"Poncho"}
    state = backup.snapshot(ix)
    ix.set_mark([ids["Dress 1"]], "hidden", False)                  # one is back: the rule is gone
    (folder / "Dress" / "Dress 8.duf").write_text((folder / "Dress" / "Dress 1.duf").read_text())
    assert ix.hidden_dirs() == [] and scan() == {"Poncho", "Dress 1", "Dress 8"}
    backup.restore(ix, state)
    assert ix.hidden_dirs() == [str(folder)]


WINDOW = r'''
import os, sys
from PySide6.QtWidgets import QApplication, QMessageBox
from assetloom import config
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()
root = sys.argv[1]
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show(); w.reload_sidebar()
folder = os.path.join(root, "A")
w.filter["dir_prefix"] = os.path.join(folder, "Deep"); w.refresh()
assert len(w.model.rows) == 1
asked = []
QMessageBox.question = lambda *a: (asked.append(a[2]), QMessageBox.Yes)[1]
w.hide_folder(folder)
assert "its 2 items" in asked[0], asked
assert w.filter["dir_prefix"] is None and [r.name for r in w.model.rows] == ["Three"], [r.name for r in w.model.rows]
print("fine", flush=True)
os._exit(0)
'''


def test_removing_a_folder_in_the_window(tmp_path):
    lib = tmp_path / "lib"
    for d, n in (("A", "One"), ("A/Deep", "Two"), ("B", "Three")):
        (lib / d).mkdir(parents=True, exist_ok=True)
        (lib / d / (n + ".obj")).write_text("v 0 0 0\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", WINDOW, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
