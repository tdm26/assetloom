"""Missing files in the downloads the user keeps."""
import io
import os
import subprocess
import sys
import zipfile

import pytest

from assetloom import config, saved, zipinstall


def _zip(path, files, how=zipfile.ZIP_DEFLATED):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", how) as z:
        for n, data in files.items():
            z.writestr(n, data)
    return str(path)


def _packed(files):
    fh = io.BytesIO()
    with zipfile.ZipFile(fh, "w") as z:
        for n in files:
            z.writestr(n, "x")
    return fh.getvalue()


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "server"
    _zip(root / "a" / "Coat.zip", {"Content/data/V/Coat/a.dsf": "a", "Content/data/V/Coat/b.dsf": "b", "read me.txt": ""})
    _zip(root / "Bundle.zip", {"IM1.zip": _packed(["data/V/Coat/a.dsf", "Runtime/Textures/V/hat.jpg"]), "big.txt": "x" * 5000}, zipfile.ZIP_STORED)
    _zip(root / "Winter.zip", {"IM00012345-01_ScarlettCocktailDress.zip": _packed(["data/V/Dress/a.dsf"]) * 50})
    (root / "broken.zip").write_bytes(b"no zip")
    (root / "notes.txt").write_text("x")
    return root


def test_what_is_in_them_is_read_once(server, tmp_path, monkeypatch):
    conn = saved.open_db(str(tmp_path / "s.sqlite"))
    seen = []
    assert saved.scan(conn, [str(server)], lambda i, n: seen.append((i, n))) == {"read": 4, "unread": 0, "away": []}
    assert seen[-1] == (4, 4)
    found = saved.with_files(conn, {"data/v/coat/a.dsf", "data/v/coat/b.dsf", "runtime/textures/v/hat.jpg", "data/none.dsf"})
    assert [(os.path.basename(p), n) for p, n, _s in found] == [("Coat.zip", 2), ("Bundle.zip", 1)]
    assert [(os.path.basename(p), n) for p, n, _s in saved.with_names(conn, ["Scarlett Cocktail Dress", "Some Other Thing"])] \
        == [("Winter.zip", "Scarlett Cocktail Dress")]
    read = []
    real = saved.contents
    monkeypatch.setattr(saved, "contents", lambda p: read.append(os.path.basename(p)) or real(p))
    os.remove(server / "Bundle.zip")
    _zip(server / "New.zip", {"data/V/New/a.dsf": "n"})
    assert saved.scan(conn, [str(server)])["read"] == 1 and read == ["New.zip"]
    assert saved.with_files(conn, {"runtime/textures/v/hat.jpg"}) == []
    assert saved.scan(conn, [str(server)], stopped=lambda: True)["read"] == 0
    # the server is off: what is known stays
    os.rename(server, tmp_path / "off")
    assert saved.scan(conn, [str(server)])["away"] == [str(server)]
    assert len(saved.with_files(conn, {"data/v/new/a.dsf"})) == 1


def test_which_download_has_the_files(server, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    files = {"data/v/coat/a.dsf", "data/v/coat/b.dsf", "data/none.dsf"}
    assert saved.where(files) == {} and not (tmp_path / "saved.sqlite").exists()
    conn = saved.open_db()
    saved.scan(conn, [str(server)])
    conn.close()
    at = saved.where(files)
    assert os.path.basename(saved.best(files, at)[0]) == "Coat.zip" and saved.best(files, at)[1] == 2
    assert saved.best({"data/none.dsf"}, at) == ("", 0)


def test_the_folders(tmp_path):
    assert saved.folders({}) == [] and saved.folders({"install_copy_to": "Z:/a"}) == ["Z:/a"]
    assert saved.folders({"install_copy_to": "Z:/a", "saved_dirs": ["Z:/"]}) == ["Z:/"]


def test_the_window(server, tmp_path, monkeypatch):
    import time
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom.ui import workflow
    from assetloom.ui.workflow import SavedDialog
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "s.json"))
    monkeypatch.setattr(workflow, "_wanted_names", lambda: ["Scarlett Cocktail Dress"])

    class Win(QWidget):
        settings = {"saved_dirs": [str(server)]}
        wanted = {"data/v/coat/a.dsf", "data/v/coat/b.dsf"}
        got = []

        def stop_saved_look(self):
            pass

        def missing_file_paths(self):
            return self.wanted

        def install_zips(self, paths, ready=False):
            self.got = list(paths)
            self.wanted = set()
    win = Win()
    dlg = SavedDialog(win)

    def wait():
        end = time.time() + 20
        while dlg.busy() and time.time() < end:
            loop = QEventLoop()
            QTimer.singleShot(20, loop.quit)
            loop.exec()
        app.processEvents()
        assert not dlg.busy()
    wait()
    rows = [(dlg.tree.topLevelItem(i).text(0), dlg.tree.topLevelItem(i).checkState(0) == Qt.Checked)
            for i in range(dlg.tree.topLevelItemCount())]
    assert rows == [("Coat.zip", True), ("Winter.zip", False)] and "2 of your 2 missing files" in dlg.info.text()
    dlg.install()
    wait()
    assert [os.path.basename(p) for p in win.got] == ["Coat.zip"] and dlg.tree.topLevelItemCount() == 1
    dlg.close()


def test_a_saved_download_stays_where_it_is(tmp_path):
    """Installed from the server: it is not in the downloads folder, so there is nothing to clear out."""
    assert not zipinstall.in_folder(str(tmp_path / "server" / "a.zip"), str(tmp_path / "dl"))
    assert zipinstall.in_folder(str(tmp_path / "dl" / "x" / "a.zip"), str(tmp_path / "dl"))


def test_installing_from_the_server(server, tmp_path, monkeypatch):
    import time
    from PySide6.QtCore import QEventLoop, QTimer, Signal
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom.ui.workflow import InstallDialog
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "s.json"))
    root = tmp_path / "lib"
    root.mkdir()
    (tmp_path / "dl").mkdir()

    class Win(QWidget):
        items_completed = Signal(int)
        settings = {"install_from": str(tmp_path / "dl"), "downloads_dir": str(tmp_path / "other"),
                    "install_copy_to": str(tmp_path / "copies")}

        def install_libraries(self):
            return [str(root)]

        def missing_file_paths(self):
            return {"data/v/coat/a.dsf"}

        def after_install(self, records):
            pass

    def wait():
        end = time.time() + 20
        while dlg.busy() and time.time() < end:
            loop = QEventLoop()
            QTimer.singleShot(20, loop.quit)
            loop.exec()
        app.processEvents()
    paths = [str(server / "a" / "Coat.zip"), str(server / "Bundle.zip")]
    dlg = InstallDialog(Win(), paths, ready=True)
    wait()
    assert len(dlg._ticked()) == 2 and dlg.tidy.isChecked()
    dlg.install()
    wait()
    assert (root / "data/V/Coat/a.dsf").exists() and (root / "Runtime/Textures/V/hat.jpg").exists()
    assert all(os.path.exists(p) for p in paths) and not (tmp_path / "copies").exists()
    assert "stays in the folder" not in dlg.result.toPlainText()
    dlg.close()


def test_it_looks_by_itself_once_a_day(server, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    s = {"saved_dirs": [str(server)]}
    assert saved.due({}) == [] and saved.due(dict(s, saved_auto=False)) == []
    assert saved.due(s) == [str(server)]
    got = saved.look(saved.due(s), {"data/v/coat/a.dsf", "data/v/coat/b.dsf", "data/none.dsf"})
    assert got["have"] == 2 and got["read"] == 4
    s["saved_looked"] = got
    assert saved.due(s) == [] and saved.due(dict(s, saved_dirs=["elsewhere"])) == ["elsewhere"]
    assert saved.due(dict(s, saved_looked=dict(got, next=1))) == [str(server)]
    # stopped: it goes on at the next chance
    s["saved_looked"] = saved.look([str(server)], set(), stopped=lambda: True)
    assert saved.due(s) == [str(server)]


WINDOW = r'''
import os, sys, time
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication
from assetloom import config, missing
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
w = M.MainWindow()
w.missing_file_paths = lambda: {"data/v/coat/a.dsf"}
w.settings["saved_dirs"] = [sys.argv[1]]
w.look_in_saved()
end = time.time() + 20
while w.saved_task.running or not w.settings.get("saved_looked"):
    app.processEvents(); time.sleep(.02)
    assert time.time() < end
assert w.saved_label.isVisibleTo(w) and "1 missing file<" in w.saved_label.text(), w.saved_label.text()
t = w.saved_task
w.look_in_saved()
assert w.saved_task is t                 # not again today
print("fine", flush=True)
os._exit(0)
'''


def test_the_window_says_what_it_found(server, tmp_path):
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", WINDOW, str(server)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stderr[-1500:]
