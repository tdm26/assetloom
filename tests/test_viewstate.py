"""AssetLoom comes back the way it was left, and settings are never lost."""
import json
import os
import subprocess
import sys

import pytest

from assetloom import config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RUN = r'''
import json, os, sys, time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
app = QApplication([])
from PIL import Image
from assetloom import config, online, services
for src in online.SOURCES.values():
    src.search = lambda *a, **k: []
from assetloom.db import Index
from assetloom.ui import main_window as M
first, lib = sys.argv[1] == "first", sys.argv[2]
for n in ("sync_now", "resume_analyze", "refresh_daz_scripts", "_auto_fix", "_auto_backup", "check_updates",
          "start_watching", "rescan_after_update", "start_analyze"):
    if hasattr(M.MainWindow, n):
        setattr(M.MainWindow, n, lambda s, *a, **k: None)
if first:
    for d in ("Red/Deep", "Blue"):
        os.makedirs(os.path.join(lib, *d.split("/")))
        for i in range(120):
            Image.new("RGB", (8, 8)).save(os.path.join(lib, *d.split("/"), "pic%03d.png" % i))
    config.ensure_dirs()
    services.ensure_library(Index(config.DB_PATH), lib)
M.MainWindow.first_run = lambda s: None     # the welcome window would wait for a click
w = M.MainWindow()
w.show()

def spin(done, most=20):
    end = time.time() + most
    while time.time() < end and not done():
        app.processEvents()
        time.sleep(0.005)
    assert done()

def wait(s):
    end = time.time() + s
    spin(lambda: time.time() > end)

def scanned():
    spin(lambda: not (w.scan_worker and w.scan_worker.isRunning()))
    wait(0.4)

def state():
    sel = w.tree.selectedItems()
    return {"search": w.search.text(), "folder": w.folder_search.text(), "sort": w.sort_combo.currentData(),
            "type": w.type_combo.currentData(), "side": sel[0].data(0, Qt.UserRole)[0] if sel else None,
            "dir": w.filter["dir_prefix"], "item": w.current.name if w.current else None,
            "place": w.view.verticalScrollBar().value(), "rows": w.model.rowCount(), "thumb": w.size_slider.value(),
            "drag": w.drag_combo.currentData()}
if first:
    w.resize(780, 560)                      # fits the screen of a test machine
    w.rescan()
    scanned()
    node = w._find_node(("dir", os.path.join(lib, "Red", "Deep")))
    w.tree.setCurrentItem(node)
    w.sort_combo.setCurrentIndex(w.sort_combo.findData("size"))
    w.type_combo.setCurrentIndex(w.type_combo.findData("image"))
    w.drag_combo.setCurrentIndex(w.drag_combo.findData("daz"))
    w.size_slider.setValue(120)
    wait(0.3)
    w.view.setCurrentIndex(w.model.index(60))
    wait(0.2)
    w.view.verticalScrollBar().setValue(700)
    wait(0.2)
    w.show_page(1)
    w.online_win.source.setCurrentIndex(w.online_win.source.findData("ambientcg"))
    w.online_win.type.setCurrentIndex(w.online_win.type.findData("hdri"))
    w.online_win.query.setText("forest")
    w.show_page(0)
    before = state()
    # a download is installed: new files, the same view
    new = os.path.join(lib, "Blue", "new.png")
    Image.new("RGB", (8, 8)).save(new)
    w.after_install([{"root": lib, "kind": "other", "created": [["Blue/new.png", 1, 1]], "replaced": []}])
    scanned()
    assert state() == before, (before, state())
    # what was added is shown whatever is filtered, and there is a way back
    from assetloom.ui import viewstate
    w.missing_combo.setCurrentIndex(w.missing_combo.findData("only"))
    wait(0.2)
    assert w.model.rowCount() == 0
    viewstate.show_added(w)
    wait(0.5)
    assert w.model.rowCount() == 241 and w.search.text() == "" and "Just added" in w.crumbs.text(), state()
    w._crumb_clicked("back")
    wait(0.5)
    assert w.model.rowCount() == 0 and w.missing_combo.currentData() == "only"
    w.missing_combo.setCurrentIndex(w.missing_combo.findData(None))
    wait(0.2)
    w.view.setCurrentIndex(w.model.index(60))
    wait(0.1)
    w.view.verticalScrollBar().setValue(700)
    wait(0.2)
    assert state() == before, (before, state())
    viewstate.show_added(w)                 # a restart from here brings back the view from before it
    wait(0.5)
    if sys.argv[3] == "crash":
        w._keep_view()                      # what the timer does; then the app is gone without closing
        print(json.dumps(before), flush=True)
        os._exit(0)
    print(json.dumps(before))
else:
    wait(0.8)
    from assetloom.ui import viewstate
    kept = viewstate.capture(w)["online"]   # still there when the page is not opened this time
    now = state()
    w.show_page(1)
    assert w.online_win.state() == kept == {"source": "ambientcg", "type": "hdri", "query": "forest"}, kept
    w.show_page(0)
    print(json.dumps(now))
w.close()
'''


@pytest.mark.parametrize("end", ["close", "crash"])
def test_the_view_is_back_after_a_restart(tmp_path, end):
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT,
               HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    out = []
    for which in ("first", "again"):
        r = subprocess.run([sys.executable, "-c", RUN, which, str(tmp_path / "lib"), end], env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=90)
        lines = [x for x in r.stdout.splitlines() if x.startswith("{")]
        assert lines, r.stderr[-3000:]
        out.append(json.loads(lines[-1]))
    assert out[0] == out[1] and out[0]["place"] > 0 and out[0]["dir"] and out[0]["sort"] == "size"


def test_coming_back_to_poliigon_does_not_open_the_browser(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import online_window
    app = QApplication.instance() or QApplication([])
    opened = []
    monkeypatch.setattr(online_window.QDesktopServices, "openUrl", opened.append)
    w = online_window.OnlineWindow(dict(config.DEFAULTS), None, {"source": "poliigon", "query": "brick"})
    assert w.state() == {"source": "poliigon", "type": "material", "query": "brick"} and not opened
    w.search()
    assert len(opened) == 1
    w.deleteLater()
    app.processEvents()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    return tmp_path


def test_damaged_settings_come_back_from_the_copy(home):
    config.save(dict(config.DEFAULTS, install_from="E:/mine"))
    config.save(dict(config.DEFAULTS, install_from="E:/mine", sort="size"))          # makes the copy
    (home / "settings.json").write_text('{"install_from": "E:/mi')                 # cut off by a power cut
    assert config.load()["install_from"] == "E:/mine"
    config.save(config.load())
    assert json.loads((home / "settings.json").read_text())["install_from"] == "E:/mine"
    assert (home / "settings.json.damaged").exists()


def test_saving_waits_for_a_program_that_has_the_file_open(home, monkeypatch):
    real, tries = os.replace, []

    def busy(a, b):
        if str(b) != config.SETTINGS_PATH:              # the index of an earlier test's window, still being written beside this
            return real(a, b)
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(config.os, "replace", busy)
    config.save(dict(config.DEFAULTS, sort="size"))
    assert config.load()["sort"] == "size" and len(tries) == 3


def test_every_setting_survives(home):
    s = dict(config.DEFAULTS, gone_products=["A"], remove_installed=False, my_new="x")
    config.save(s)
    config.save({"install_library": "E:/lib"})             # a part never replaces the whole
    assert config.load() == {**s, "install_library": "E:/lib"}


def test_all_of_the_app_is_loaded_at_the_start():
    code = ("import sys, assetloom.__main__ as m; m.load_all(); "
            "print('assetloom.ui.workflow' in sys.modules and 'assetloom.gone' in sys.modules)")
    r = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT),
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.strip().endswith("True"), r.stderr
