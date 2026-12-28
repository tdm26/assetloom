"""What the pictures of an item or a scene take of the graphics card's memory in a render."""
import json
import os
import subprocess
import sys

from PIL import Image

from assetloom import missing, texmem

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MB = 1024 ** 2


def lib(tmp_path):
    root = tmp_path / "lib"
    t = root / "Runtime/Textures/V/Coat"
    t.mkdir(parents=True)
    Image.new("RGB", (2048, 1024)).save(t / "Color.jpg")
    Image.new("L", (1024, 1024)).save(t / "Bump.png")
    Image.new("RGBA", (512, 1024)).save(t / "Leaf Alpha.png")
    (t / "Broken.jpg").write_bytes(b"no picture")
    d = root / "People/Genesis 9/Clothing/V/Coat"
    d.mkdir(parents=True)
    p = "/Runtime/Textures/V/Coat/"
    (d / "Coat.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}, "image_library": [
        {"map": [{"url": p + n}]} for n in ("Color.jpg", "color.jpg", "Bump.png", "Leaf%20Alpha.png", "Broken.jpg", "Gone.jpg")]}))
    return root, d / "Coat.duf"


def test_an_item(tmp_path):
    root, duf = lib(tmp_path)
    got = texmem.of_item(str(duf), missing.Resolver([str(tmp_path / "none"), str(root)]))
    assert got == {"count": 3, "bytes": 6 * MB + MB + 2 * MB, "largest": (2048, 1024, "Color.jpg")}
    assert texmem.text(got) == "3 pictures, up to 2048 x 1024: 9 MB of graphics memory, or about 2 MB with compression"
    assert texmem.text(texmem.of_files([], missing.Resolver([]))) == "" and texmem.size_text(3 * 1024 * MB) == "3.0 GB"


def test_the_card(monkeypatch):
    said = "NVIDIA GeForce GTX 1050, 2048\nNVIDIA GeForce RTX 5080, 16303\n"
    monkeypatch.setattr(texmem.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, said, ""))
    texmem.card.cache_clear()
    assert texmem.card() == ("NVIDIA GeForce RTX 5080", 16303 * MB)

    def none(*a, **k):
        raise FileNotFoundError
    monkeypatch.setattr(texmem.subprocess, "run", none)
    texmem.card.cache_clear()
    assert texmem.card() == ("", 0)
    texmem.card.cache_clear()


CODE = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication
from assetloom import config, texmem
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
from assetloom.ui.workflow import SceneDialog
M.MainWindow.first_run = lambda s: None
texmem.card = lambda: ("RTX 5080", 16 * 1024 ** 3)
w = M.MainWindow()
root, duf = sys.argv[1:]
w.index.replace_library_assets(w.index.add_library(root, kind="daz"), scan_root(root))
w.show(); w.reload_sidebar(); w.refresh()
def until(f):
    end = time.time() + 15
    while not f() and time.time() < end:
        app.processEvents(); time.sleep(.01)
    assert f()
assert w.d_memory.isHidden()
w.view.setCurrentIndex(w.model.index(0, 0))
until(lambda: w.d_memory.text().startswith("3 pictures"))
assert not w.d_memory.isHidden() and w.d_form.labelForField(w.d_memory).text() == "In a render"
w.show_details(None)
assert w.d_memory.isHidden()
d = SceneDialog(w, [duf])
until(lambda: d.uses)
assert d.tree.topLevelItem(0).text(4) == "9 MB", d.tree.topLevelItem(0).text(4)
assert "Its pictures take 9 MB" in d.info.text() and "your RTX 5080 has 16.0 GB" in d.info.text(), d.info.text()
print("fine", flush=True)
os._exit(0)
'''


def test_in_the_window(tmp_path):
    root, duf = lib(tmp_path)
    r = subprocess.run([sys.executable, "-c", CODE, str(root), str(duf)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home"), "QT_QPA_PLATFORM": "offscreen"})
    assert "fine" in r.stdout, r.stdout + r.stderr
