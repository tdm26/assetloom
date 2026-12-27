"""AssetLoom or the PC stops in the middle of an install or a download from an online library."""
import io
import json
import os
import subprocess
import sys
import zipfile

import pytest

from assetloom import config, online, zipinstall

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {"data/V/Coat/a.dsf": b"a" * 50, "data/V/Coat/b.dsf": b"b" * 60, "People/Genesis 9/Clothing/V/Coat/Coat.duf": b"{}",
         "Runtime/Textures/V/Coat/c.jpg": b"\xff\xd8\xff" + b"c" * 70 + b"\xff\xd9"}

# stops without any cleaning up, like a crash, while the last file is being written
CRASH = r'''
import os, sys
from assetloom import zipinstall
p = zipinstall.read_zip(sys.argv[1])
last, real = p.entries[-1].rel, os.replace
def replace(a, b):
    if b.replace("\\", "/").endswith(last):
        os._exit(7)
    real(a, b)
os.replace = replace
zipinstall.install(p, sys.argv[2], replace=True)
'''


@pytest.fixture
def cut(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    root = tmp_path / "lib"
    (root / "data/V/Coat").mkdir(parents=True)
    (root / "data/V/Coat/a.dsf").write_bytes(b"my old one")
    z = tmp_path / "Coat.zip"
    with zipfile.ZipFile(z, "w") as f:
        for n, b in FILES.items():
            f.writestr(n, b)
    r = subprocess.run([sys.executable, "-c", CRASH, str(z), str(root)], cwd=ROOT,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home")}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 7, r.stderr
    return root, z


def _tree(root):
    return {os.path.relpath(os.path.join(d, f), root).replace("\\", "/"): open(os.path.join(d, f), "rb").read()
            for d, _s, fs in os.walk(root) for f in fs}


def test_a_cut_off_install_can_be_taken_back(cut):
    root, _z = cut
    rec, = zipinstall.cut_off()
    assert len(rec["created"]) == 2 and len(rec["replaced"]) == 1
    assert any(n.endswith(zipinstall.PART) for n in _tree(root))
    zipinstall.undo(rec, delete=os.remove)
    assert _tree(root) == {"data/V/Coat/a.dsf": b"my old one"} and zipinstall.installs() == []
    assert os.listdir(root) == ["data"]


def test_installing_again_finishes_it_and_can_be_undone(cut):
    root, z = cut
    rec = zipinstall.install(zipinstall.read_zip(str(z)), str(root), replace=True)
    assert _tree(root) == FILES and rec["same"] == [] and len(rec["created"]) == 3
    assert zipinstall.cut_off() == [] and [r["id"] for r in zipinstall.installs()] == [rec["id"]]
    assert zipinstall.all_there(rec) == ""
    zipinstall.undo(zipinstall.installs()[0], delete=os.remove)
    assert _tree(root) == {"data/V/Coat/a.dsf": b"my old one"}


def test_a_half_written_line_is_left_out(cut):
    rec, = zipinstall.cut_off()
    with open(os.path.join(zipinstall.records_dir(), rec["id"], zipinstall._Notes.NAME), "a") as f:
        f.write('["created", "data/V/x')
    assert zipinstall.cut_off()[0]["created"] == rec["created"]


def test_the_window_asks_once(cut, monkeypatch):
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication, QMainWindow
    from assetloom.ui import cutoff
    app = QApplication.instance() or QApplication([])
    root, z = cut
    calls = []

    class Win(QMainWindow):
        pool = QThreadPool.globalInstance()

        def install_zips(self, paths, ready=False):
            calls.append((paths, ready))

        def after_install(self, recs):
            calls.append(recs[0]["name"])

    def press(text):
        box = cutoff.ask(win)
        next(b for b in box.buttons() if b.text().startswith(text)).click()
        return box
    win = Win()
    assert "3 files are" in press("Finish").informativeText() and calls == [([str(z)], True)]
    monkeypatch.setattr("assetloom.fileops.trash", lambda ps: [os.remove(p) for p in ps])
    press("Take it out")
    win.pool.waitForDone(10000)
    app.processEvents()
    assert calls[1:] == ["Coat"] and _tree(root) == {"data/V/Coat/a.dsf": b"my old one"} and cutoff.ask(win) is None


def test_leaving_it_is_remembered(cut):
    rec, = zipinstall.cut_off()
    zipinstall.leave_cut_off(rec)
    assert zipinstall.cut_off()[0]["left"] and len(zipinstall.installs()) == 1


class _Answer(io.BytesIO):
    def __init__(self, data, says):
        super().__init__(data)
        self.headers = {"Content-Length": str(says)}


def test_a_lost_connection_is_not_a_finished_download(tmp_path, monkeypatch):
    dest = str(tmp_path / "x" / "wood.jpg")
    monkeypatch.setattr(online.urllib.request, "urlopen", lambda *a, **k: _Answer(b"x" * 40, 100))
    with pytest.raises(online.OnlineError, match="lost after 40%"):
        online.download_file("https://x/wood.jpg", dest)
    assert os.listdir(tmp_path / "x") == []
    monkeypatch.setattr(online.urllib.request, "urlopen", lambda *a, **k: _Answer(b"x" * 100, 100))
    assert os.path.getsize(online.download_file("https://x/wood.jpg", dest)) == 100


def test_a_broken_kept_answer_is_asked_again(tmp_path, monkeypatch):
    monkeypatch.setattr(online, "CACHE_DIR", str(tmp_path))
    (tmp_path / "k.json").write_text('{"a": ')
    monkeypatch.setattr(online, "http_get", lambda url: b'{"a": 1}')
    assert online.http_json("https://x/y", "k") == {"a": 1} == json.loads((tmp_path / "k.json").read_text())
    monkeypatch.setattr(online, "http_get", lambda url: b"<html>busy")
    with pytest.raises(online.OnlineError, match="can't be read"):
        online.http_json("https://x/y")
