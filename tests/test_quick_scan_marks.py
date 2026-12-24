"""After a scan of a few folders, 18+ marks are worked out near the changes only, with the same result."""
import os
import random

from assetloom.db import Index
from assetloom.scanner import scan_root


def put(root, rel):
    p = root / (rel + ".duf")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"asset_info":{"type":"preset_material"}}')
    return p


def marks(ix):
    return {r[0]: r[1] or 0 for r in ix.conn.execute("SELECT primary_path, adult FROM assets")}


def test_quick_marks_equal_full_marks(tmp_path):
    root = tmp_path / "lib"
    rnd = random.Random(4)
    makers = ["AF", "Nude Works", "Mada", "Lone"]
    names = ["Red", "Nude Pose", "Blue", "Erotic Look", "Green", "Topless"]

    def some():
        depth = ["People", "People/Genesis 9", "People/Genesis 9/Clothing"][rnd.randrange(3)]
        d = depth if rnd.random() < .2 else "People/Genesis 9/Clothing/%s/Set %d%s" % (
            rnd.choice(makers), rnd.randrange(3), rnd.choice(["", "/Mats", "/Mats/Iray"]))
        return "%s/%s %d" % (d, rnd.choice(names), rnd.randrange(40))
    files = [put(root, some()) for _ in range(60)]
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    flips = 0
    for _round in range(25):
        for _ in range(rnd.randrange(1, 5)):
            if rnd.random() < .5 and files:
                p = files.pop(rnd.randrange(len(files)))
                if p.exists():
                    os.remove(p)
            else:
                files.append(put(root, some()))
        before = marks(ix)
        ix.replace_library_assets(lib, scan_root(str(root)), quick=True)
        quick = marks(ix)
        flips += sum(before[k] != quick[k] for k in before.keys() & quick.keys())
        ix.mark_adult(lib)
        assert quick == marks(ix)
    assert flips                    # items that did not change themselves got another mark too


def test_words_for_corrections_do_not_wait_for_a_scan(tmp_path):
    root = tmp_path / "lib"
    put(root, "Props/Lantern")
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    ix.warm_counts()
    put(root, "Props/Windmill")
    ix.replace_library_assets(lib, scan_root(str(root)), quick=True)
    ix.warm_counts(rest=False)
    assert "windmill" not in dict(ix.vocabulary()) and "lantern" in dict(ix.vocabulary())
    ix.warm_counts(rest=True)
    assert "windmill" in dict(ix.vocabulary())


def test_a_running_look_is_never_replaced(monkeypatch):
    from types import SimpleNamespace as NS
    from assetloom.ui import main_window as mw
    later, stopped = [], []
    monkeypatch.setattr(mw.QTimer, "singleShot", lambda ms, fn: later.append(fn))
    old = NS(isRunning=lambda: True, stop=lambda: stopped.append(1))
    win = NS(analyze_worker=old, scan_worker=None)
    win.start_analyze = lambda: mw.MainWindow.start_analyze(win)
    win.start_analyze()
    assert win.analyze_worker is old and stopped and later      # asked to stop, tried again later
    old.isRunning = lambda: False
    win.scan_worker = NS(isRunning=lambda: True)
    later.pop()()
    assert win.analyze_worker is old and win._analyzed_once is False    # the scan's end starts it


def test_the_rest_is_made_ready_after_the_scan(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from assetloom import config
    from assetloom.ui import main_window as mw
    QApplication.instance() or QApplication([])
    root = tmp_path / "lib"
    put(root, "Props/Lantern")
    db = str(tmp_path / "db.sqlite")
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "THUMB_DIR", str(tmp_path / "thumbs"))
    ix = Index(db)
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    mw.AnalyzeWorker(True).run()
    keys = {r[0] for r in ix.conn.execute("SELECT key FROM count_cache")}
    assert {"cards|1", "counts|0", "words|1"} <= keys


def test_the_sort_orders_are_ready_after_a_scan(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "Chair.obj").write_text("v 0 0 0\n")
    ix = Index(str(tmp_path / "x.sqlite"))
    ix.replace_library_assets(ix.add_library(str(lib)), scan_root(str(lib)))
    orders = ("name", "newest", "size", "type", "product")
    ix.warm_counts(rest=False)
    assert [ix._known("ids|%s|%d" % (o, bool(ix.hide_copies))) is not None for o in orders] == [True] + [False] * 4
    ix.warm_counts(rest=True)
    assert all(ix._known("ids|%s|%d" % (o, bool(ix.hide_copies))) for o in orders)
