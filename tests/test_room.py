"""The drive with AssetLoom's own data runs full: it says so, and nothing that was saved is lost."""
import errno
import json
import os
import sqlite3
import sys
import time
from types import SimpleNamespace as NS

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMainWindow

from assetloom import applog, config
from assetloom.ui import room

GB = 1 << 30


@pytest.fixture
def win(monkeypatch):
    app = QApplication.instance() or QApplication([])
    left = {"n": 500 * GB}
    monkeypatch.setattr(room.shutil, "disk_usage", lambda p: NS(free=left["n"]))
    monkeypatch.setattr(applog, "on_error", None)
    w = QMainWindow()
    w.app, w.left, w.room = app, left, room.Watch(w)
    w.show()
    yield w
    if w.room.box:
        w.room.box.close()
    w.close()


def test_it_says_when_little_is_left(win):
    r = win.room
    assert not r.label.isVisible()
    win.left["n"] = int(8.8 * GB)
    r.look()
    assert r.label.isVisible() and "8.8 GB" in r.label.text()
    r.label.linkActivated.emit("room")
    assert r.box.isVisible() and "8.8 GB" in r.box.text()
    win.left["n"] = 300 * GB
    r.look()
    assert not r.label.isVisible()


def test_one_box_when_something_was_not_saved(win, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    applog.install_excepthook()
    win.left["n"] = 0
    for exc in (ValueError("something else"), sqlite3.OperationalError("database is locked")):
        sys.excepthook(type(exc), exc, None)
    win.app.processEvents()
    assert win.room.box is None
    for exc in (sqlite3.OperationalError("database or disk is full"), OSError(errno.ENOSPC, "No space left on device")):
        sys.excepthook(type(exc), exc, None)
    win.app.processEvents()
    first = win.room.box
    assert first.isVisible() and "could not be saved" in first.text() and win.room.label.isVisible()
    first.close()
    sys.excepthook(OSError, OSError(errno.ENOSPC, "No space"), None)
    win.app.processEvents()
    assert win.room.box is first and not first.isVisible()          # not again for each star


def test_a_scan_that_can_not_be_saved_says_so(tmp_path, monkeypatch):
    from assetloom.db import Index
    from assetloom.ui import main_window as M
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "home" / "l.sqlite"))
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "home" / "settings.json"))
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None)
    config.ensure_dirs()
    f = tmp_path / "Lib/People/Dress.duf"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    ix = Index(config.DB_PATH)
    ix.add_library(str(tmp_path / "Lib"))
    ix.conn.close()
    w = M.MainWindow()

    def wait(until):
        end = time.time() + 20
        while not until() and time.time() < end:
            QApplication.processEvents()
            time.sleep(.01)
        assert until(), w.statusBar().currentMessage()
    free = lambda: not (w.scan_worker and w.scan_worker.isRunning()) and w.rescan_btn.isEnabled()
    wait(free)

    def full(*a, **k):
        raise sqlite3.OperationalError("database or disk is full")
    real = Index.replace_library_assets
    monkeypatch.setattr(Index, "replace_library_assets", full)
    w.settings["scan_rev"] = 0
    w.index.replace_library_assets = lambda *a, **k: 0
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    w.rescan()
    wait(lambda: free() and w.scan_worker.error)
    assert "could not be finished" in w.statusBar().currentMessage() and "is full" in w.statusBar().currentMessage()
    monkeypatch.setattr(Index, "replace_library_assets", real)
    f.with_name("Coat.duf").write_text(f.read_text())
    w.rescan()
    wait(lambda: free() and not w.scan_worker.error and len(w.index.search("")) == 2)
    w.close()
