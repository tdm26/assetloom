"""The list can be sorted by the graphics memory that each item needs in a render."""
import json
import os
import subprocess
import sys

from PIL import Image

from assetloom import gpumem, missing
from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MB = 1024 ** 2


def make(tmp_path):
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    t = root / "Runtime/Textures/V"
    t.mkdir(parents=True)
    for name, side in (("Small", 1024), ("Big", 2048)):
        Image.new("RGB", (side, side)).save(t / (name + ".jpg"))
    for name, kind, pictures in (("Chair", "scene_subset", ["Small"]), ("Lamp", "scene_subset", []),
                                 ("Sofa", "scene_subset", ["Big", "Small"]), ("Table", "scene_subset", ["Big"]),
                                 ("Red", "preset_material", ["Big"])):
        d = root / "Props" / "V" / name
        d.mkdir(parents=True)
        (d / (name + ".duf")).write_text(json.dumps({"asset_info": {"type": kind}, "scene": {}, "image_library": [
            {"map": [{"url": "/Runtime/Textures/V/%s.jpg" % p}]} for p in pictures]}))
    return root


def test_measured_once(tmp_path):
    root = make(tmp_path)
    ix = Index(str(tmp_path / "l.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    res = missing.Resolver([str(root)])
    names = lambda **k: [r.name for r in ix.search("", types=["daz"], sort="memory", **k)]
    assert gpumem.left(ix) == 4
    assert gpumem.look(ix, res, stopped=lambda: True) == 0 and gpumem.left(ix) == 4
    assert gpumem.look(ix, res) == 4 and gpumem.left(ix) == gpumem.look(ix, res) == 0
    assert names() == names(lazy=True) == ["Sofa", "Table", "Chair", "Lamp", "Red"], names()
    ix.search("", lazy=True)                            # with the list by name known, another way is used
    assert names(lazy=True) == names() and names(lazy=True, subtype="Material Preset") == ["Red"]
    ids = {r.name: r for r in ix.search("")}
    assert gpumem.sizes(ix) == {ids["Sofa"].id: 15 * MB, ids["Table"].id: 12 * MB, ids["Chair"].id: 3 * MB}
    gpumem.keep(ix, ids["Lamp"], 99 * MB)
    gpumem.keep(ix, ids["Red"], 99 * MB)                # a color is not an item
    assert names()[0] == "Lamp" and len(gpumem.sizes(ix)) == 4
    # again when a file changed, and not while its drive is away
    os.utime(ids["Chair"].primary_path, (1, 1))
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert gpumem.left(ix) == 1
    os.rename(root, str(root) + " away")
    assert gpumem.look(ix, res) == 0 and gpumem.left(ix) == 1


def test_hdr_skies_count(tmp_path):
    root = make(tmp_path)
    sky = root / "Runtime/Textures/V/Sky.hdr"
    sky.write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 512 +X 1024\n" + bytes(64))
    (root / "Props/V/Lamp/Lamp.duf").write_text(json.dumps({"asset_info": {"type": "scene"}, "scene": {}, "extra": [
        {"value": "/Runtime/Textures/V/Sky.hdr"}]}))
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    lamp = next(r for r in ix.search("") if r.name == "Lamp")
    gpumem.keep(ix, lamp, 0)                            # as 0.12.8 measured it
    assert lamp.subtype == "Scene", lamp.subtype
    ix.set_state("memory_rev", "")
    assert gpumem.left(ix) == 4
    gpumem.look(ix, missing.Resolver([str(root)]))
    assert gpumem.sizes(ix)[lamp.id] == 6 * MB and gpumem.left(ix) == 0


CODE = r'''
import os, sys, threading, time
from PySide6.QtWidgets import QApplication
from assetloom import config, gpumem
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
where = []
real = M.MainWindow._found_moving
M.MainWindow._found_moving = lambda self, w: (where.append(threading.current_thread() is threading.main_thread()), real(self, w))
w = M.MainWindow()
root = sys.argv[1]
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show(); w.reload_sidebar()
w.search.setText("chair"); w.refresh()
w.show_heaviest()
names = lambda: [r.name for r in w.model.rows]
assert w.search.text() == "" and "still measuring in the background: 4 items to go" in w.statusBar().currentMessage(), w.statusBar().currentMessage()
w.start_analyze()
end = time.time() + 40
while (names()[:3] != ["Sofa", "Table", "Chair"] or gpumem.left(w.index) or not where) and time.time() < end:
    app.processEvents(); time.sleep(.01)
assert names()[:3] == ["Sofa", "Table", "Chair"] and where and all(where), (names(), where)
under = [w.model.index(i).data(M.SUBTITLE_ROLE) for i in range(4)]
assert under[0].startswith("15 MB \u00b7 ") and under[2].startswith("3 MB \u00b7 ") and "MB" not in under[3], under
assert "measuring" not in w.statusBar().currentMessage()
w.sort_combo.setCurrentIndex(w.sort_combo.findData("name")); w.refresh()
assert not any("MB" in w.model.index(i).data(M.SUBTITLE_ROLE) for i in range(4))
print("fine", flush=True)
os._exit(0)
'''


def test_in_the_window(tmp_path):
    root = make(tmp_path)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(root)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
