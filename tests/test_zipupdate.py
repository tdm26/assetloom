"""The user's own version of AssetLoom, installed from a zip."""
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from assetloom import zipupdate as z

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT = "assetloom/__init__.py"
README = "# AssetLoom\n\n## New in 1.2.0\n\n- **Two.** x\n\n## New in 1.1.0\n\n- **One.** x\n\n## Features\n"
APP = {INIT: '__version__ = "1.2.0"\n', "assetloom/a.py": "A = 1\n", "assetloom/b.py": "B = 1\n",
       "assetloom/ui/main_window.py": "", "hosts/daz/x.dsa": "x", "README.md": README, "run.bat": "@echo off\r\n"}


def put(folder, files):
    for r, t in files.items():
        p = folder / r
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(t.encode())


def tree(folder):
    return {r: (folder / r).read_bytes() for r in z.installed(str(folder))}


@pytest.fixture
def app(tmp_path):
    put(tmp_path / "app", APP)
    put(tmp_path / "app", {".venv/x.py": "", "this-pc.json": "{}"})
    return tmp_path / "app"


def pack(tmp_path, files, top=""):
    p = tmp_path / "mine.zip"
    with zipfile.ZipFile(p, "w") as f:
        for r, t in files.items():
            f.writestr(top + r, t)
    return str(p)


def test_githubs_zip_with_everything_in_one_folder(app, tmp_path):
    new = dict(APP, **{INIT: '__version__ = "1.3.0"\n', "assetloom/a.py": "A = 2\n", "assetloom/c.py": "C = 1\n",
                       "README.md": "## New in 1.3.0\n\n- **Mine.** x\n\n" + README, "run.bat": "@echo off\n",
                       "assetloom/b.py": "B = 1\r\n", "this-pc.json": "no", ".git/config": "no", ".venv/x.py": "no"})
    for top in ("", "assetloom-main/", "assetloom/"):
        p = z.look(pack(tmp_path, new, top), str(app))
        assert set(p.files) == {INIT, "README.md", "assetloom/a.py", "assetloom/c.py"}      # line ends are no change
        assert p.new == ["assetloom/c.py"] and p.version == "1.3.0" and not p.outdated and not p.absent
    assert z.is_assetloom(p.zip_path)
    before = tree(app)
    z.apply(p)
    assert (app / "assetloom/a.py").read_text() == "A = 2\n" and (app / "this-pc.json").read_text() == "{}"
    assert not z.look(p.zip_path, str(app)).files
    assert z.just_installed(str(app))["to"] == "1.3.0" and z.just_installed(str(app)) is None
    bat = (app / z.UNDO_BAT).read_bytes()
    assert b'del /q "assetloom\\c.py"' in bat and b"\n" not in bat.replace(b"\r\n", b"")
    assert z.undo(str(app)) == "1.2.0"
    assert tree(app) == before and not (app / z.UNDO_BAT).exists() and z.last(str(app)) is None


def test_only_the_changed_files(app, tmp_path):
    p = z.look(pack(tmp_path, {"assetloom/a.py": "A = 5\n"}), str(app))
    assert list(p.files) == ["assetloom/a.py"] and p.version == "1.2.0" and not p.outdated and not p.absent


def test_a_zip_from_an_older_copy_names_what_would_be_lost(app, tmp_path):
    old = README.replace("## New in 1.2.0\n\n- **Two.** x\n\n", "")
    mine = "## New in 1.3.0\n\n- **Mine.** x\n\n" + old
    files = dict(APP, **{INIT: '__version__ = "1.3.0"\n', "README.md": mine})
    files.pop("assetloom/b.py")
    p = z.look(pack(tmp_path, files), str(app))
    assert p.lacks == ["1.2.0"] and p.outdated and not p.older and p.absent == ["assetloom/b.py"]
    # the same number was given to another change
    p = z.look(pack(tmp_path, dict(files, **{"README.md": README.replace("Two", "Mine")})), str(app))
    assert p.lacks == ["1.2.0"]
    assert z.look(pack(tmp_path, dict(APP, **{INIT: '__version__ = "1.1.0"\n'})), str(app)).older


@pytest.mark.parametrize("files, says", [
    ({"data/x.duf": "x"}, "no AssetLoom"),
    ({"assetloom_bridge/__init__.py": "x"}, "Blender add-on"),
    ({"assetloom/a.py": "x", "assetloom/../../evil.py": "x"}, "can't be used"),
    ({"assetloom/a.py": "x", "assetloom/c:evil.py": "x"}, "can't be used"),
    ({INIT: "x = 1\n"}, "__version__")])
def test_what_is_refused(app, tmp_path, files, says):
    before = tree(app)
    with pytest.raises(z.Refused, match=says):
        z.look(pack(tmp_path, files), str(app))
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"Rar!")
    with pytest.raises(z.Refused, match="not a zip"):
        z.look(str(bad), str(app))
    assert tree(app) == before


def test_a_file_that_cannot_be_written_leaves_everything_as_it_was(app, tmp_path, monkeypatch):
    p = z.look(pack(tmp_path, {"assetloom/a.py": "2", "assetloom/b.py": "2", "assetloom/c.py": "2"}), str(app))
    before, real = tree(app), z._put

    def put_(folder, rel, data):
        if rel == "assetloom/c.py" and folder == str(app):
            raise PermissionError("locked")
        real(folder, rel, data)
    monkeypatch.setattr(z, "_put", put_)
    with pytest.raises(z.Refused, match="as it was before"):
        z.apply(p)
    assert tree(app) == before and z.last(str(app)) is None and not (app / z.UNDO_BAT).exists()


def test_no_going_back_after_another_update(app, tmp_path):
    z.apply(z.look(pack(tmp_path, {"assetloom/a.py": "A = 2\n"}), str(app)))
    assert z.last(str(app))["can"]
    put(app, {INIT: '__version__ = "1.4.0"\n'})
    assert not z.last(str(app))["can"]
    with pytest.raises(z.Refused, match="another way"):
        z.undo(str(app))


def test_two_zips_can_be_taken_back_one_after_the_other(app, tmp_path):
    for n in "23":
        z.apply(z.look(pack(tmp_path, {"assetloom/a.py": "A = %s\n" % n}), str(app)))
    z.undo(str(app))
    assert (app / "assetloom/a.py").read_text() == "A = 2\n" and (app / z.UNDO_BAT).exists()
    z.undo(str(app))
    assert (app / "assetloom/a.py").read_text() == "A = 1\n"


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe")
def test_the_way_back_without_assetloom(app, tmp_path):
    put(app, {"run.bat": "@echo started>started.txt\r\n"})
    before = tree(app)
    z.apply(z.look(pack(tmp_path, {INIT: '__version__ = "1.3.0"\n', "assetloom/a.py": "2", "assetloom/c.py": "2"}), str(app)))
    subprocess.run(["cmd", "/c", str(app / z.UNDO_BAT)], stdin=subprocess.DEVNULL, timeout=60, check=True)
    assert (app / "started.txt").exists()
    (app / "started.txt").unlink()
    assert tree(app) == before and z.last(str(app)) is None


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    d = tmp_path_factory.mktemp("real") / "app"
    d.mkdir()
    for part in ("assetloom", "hosts"):
        shutil.copytree(os.path.join(ROOT, part), d / part, ignore=shutil.ignore_patterns("__pycache__"))
    for n in ("README.md", "run.bat", "requirements.txt"):
        shutil.copyfile(os.path.join(ROOT, n), d / n)
    return d


def test_a_version_that_does_not_start_is_refused(real, tmp_path):
    with open(real / "assetloom/ui/main_window.py", encoding="utf-8") as fh:
        text = fh.read()
    bad = text.replace("        self._build_menu()\n", "        self._build_menu()\n        self.no_such_thing()\n", 1)
    assert bad != text
    p = z.look(pack(tmp_path, {"assetloom/ui/main_window.py": bad}), str(real))
    with pytest.raises(z.Refused, match=r"(?s)doesn't start.*main_window\.py, line \d+: AttributeError.*no_such_thing"):
        z.try_out(p)
    p = z.look(pack(tmp_path, {"assetloom/tidy.py": "def f(:\n", "assetloom/db.py": "x"}), str(real))
    with pytest.raises(z.Refused, match=r"assetloom/tidy\.py, line 1"):
        z.try_out(p)


CODE = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication, QDialog
app = QApplication([])
from assetloom import zipupdate as z
from assetloom.ui.main_window import MainWindow, apply_theme
from assetloom.ui.zipupdate import ZipUpdateDialog
apply_theme(app)
MainWindow.first_run = lambda s: None
folder, src, pics = sys.argv[1:4]
w = MainWindow()
w.show()

def wait(until, seconds=150):
    end = time.time() + seconds
    while not until():
        assert time.time() < end, "too long"
        app.processEvents()
        time.sleep(0.02)

def shot(what, name):
    if pics:
        app.processEvents()
        what.grab().save(os.path.join(pics, name + ".png"))

shot(w, "window")
d = ZipUpdateDialog(w, folder=folder)
d.show()
shot(d, "empty")
d.check(src)
shot(d, "checking")
wait(lambda: d.task is None)
assert d.b_update.isEnabled() and d.b_update.text() == "Update to 99.0.0", d.state.text()
assert "changes 1 file and adds 1" in d.state.text(), d.state.text()
d.b_files.setChecked(True)
shot(d, "ready")
asked = []
w.restart_for_update = lambda: (asked.append(1), setattr(w, "restart_wanted", "yes"))
w._files_busy = "copying"                       # it waits for that
d.update_now()
assert not d.isVisible() and not asked and w.restart_bar.isVisible() and "copying" in w.restart_text.text()
shot(w, "waiting")
w._files_busy = ""
wait(lambda: asked, 10)
assert open(os.path.join(folder, "assetloom", "zz_mine.py")).read() == "X = 1\n"
d = ZipUpdateDialog(w, folder=folder)
d.show()
assert d.b_undo.isVisible() and d.b_undo.text().startswith("Go back to ")
d.check(src)
wait(lambda: d.task is None)
assert "Nothing to do" in d.state.text() and not d.b_update.isEnabled()
copy = os.path.join(os.path.dirname(src), "copy.zip")
assert z.pack(copy, folder) > 100 and z.is_assetloom(copy) and not z.look(copy, folder).files
print("all good", flush=True)
os._exit(0)
'''


def test_the_window(real, tmp_path):
    src = pack(tmp_path, {INIT: '__version__ = "99.0.0"\nAPP_NAME = "AssetLoom"\n', "assetloom/zz_mine.py": "X = 1\n"}, "AssetLoom-main/")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), HOME=str(tmp_path), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(real), src, os.environ.get("ZIP_PICTURES", "")], env=env,
                       capture_output=True, text=True, timeout=300)
    assert "all good" in r.stdout, r.stdout + r.stderr
