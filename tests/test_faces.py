"""The details panel says how many faces a DAZ item has, before it is sent to Blender."""
import gzip
import json
import os
import random
import subprocess
import sys

from assetloom import faces

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def mesh(path, *counts, packed=True, filler=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    noise = "".join(random.Random(1).choice("abcdef") for _ in range(filler))
    t = json.dumps({"x": noise, "geometry_library": [
        {"id": "g%d" % i, "polylist": {"count": n, "values": [[0, 0, 1, 2]] * 40}} for i, n in enumerate(counts)]}, indent=1)
    path.write_bytes(gzip.compress(t.encode()) if packed else t.encode())
    return str(path)


def item(path, *urls):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scene": {"nodes": [
        {"id": "n%d" % i, "geometries": [{"url": u}]} for i, u in enumerate(urls)] + [{"id": "bone"}]}}))
    return str(path)


def test_counting(tmp_path, monkeypatch):
    assert faces.in_file(mesh(tmp_path / "a.dsf", 638415, 12)) == 638427
    plain = mesh(tmp_path / "b.dsf", 700, 80, 9, packed=False)
    assert faces.in_file(plain) == 789
    text = open(plain, "rb").read()
    for size in (1, 7, 64, 333):                 # a count that lies across two blocks is counted once
        monkeypatch.setattr(faces, "_blocks", lambda _p: (text[i:i + size] for i in range(0, len(text), size)))
        faces._counted.clear()
        assert faces.in_file(plain) == 789, size
    (tmp_path / "end.dsf").write_bytes(b"")
    monkeypatch.setattr(faces, "_blocks", lambda _p: [b'"polylist":{"count":1', b"23"])
    faces._counted.clear()
    assert faces.in_file(str(tmp_path / "end.dsf")) == 123


def test_items(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    mesh(two / "data/V/Big Hair/Hair.dsf", 300_000, filler=600_000)
    mesh(two / "data/V/Cap.dsf", 4_321)
    roots = [str(one), str(two)]
    hair, cap = "/data/V/Big%20Hair/Hair.dsf#Hair", "/data/V/Cap.dsf#Cap"
    assert faces.of_item(item(one / "Hair.duf", hair, cap), roots) == 304_321
    assert faces.of_item(item(one / "Pair.duf", cap, cap), roots) == 8_642
    assert faces.of_item(item(one / "Gone.duf", hair, "/data/V/Gone.dsf#x"), roots) == 0      # not half the truth
    assert faces.of_item(item(one / "Colour.duf"), roots) == 0
    assert faces.text(304_321) == "about 304,000 faces, heavy for Blender"
    assert faces.text(4_321) == "4,321 faces" and faces.text(25_100) == "about 25,000 faces" and faces.text(0) == ""


def test_details_panel(tmp_path):
    lib = tmp_path / "lib"
    mesh(lib / "data/V/Hair/Hair.dsf", 300_000)
    item(lib / "People/Genesis 9/Hair/V/Long Hair.duf", "/data/V/Hair/Hair.dsf#Hair")
    item(lib / "People/Genesis 9/Hair/V/Red.duf")
    code = """
import sys, time
from PySide6.QtWidgets import QApplication
from assetloom import config
from assetloom.db import Index
from assetloom.scanner import scan_root
config.ensure_dirs()
ix = Index(config.DB_PATH)
ix.replace_library_assets(ix.add_library(sys.argv[1], kind="daz"), scan_root(sys.argv[1]))
app = QApplication([])
from assetloom.ui.main_window import MainWindow
MainWindow.first_run = lambda self: None
w = MainWindow()
def spin(s, until=lambda: False):
    end = time.time() + s
    while time.time() < end and not until():
        app.processEvents(); time.sleep(.01)
rows = {r.primary_path.replace(chr(92), "/").rsplit("/", 1)[1]: r for r in ix.search()}
w.current = rows["Long Hair.duf"]
w._count_faces(w.current)
spin(10, lambda: "faces" in w.d_size.text())
assert "about 300,000 faces, heavy" in w.d_size.text(), w.d_size.text()
w._count_faces(rows["Long Hair.duf"])
w.current, before = rows["Red.duf"], w.d_size.setText("1 KB")       # went on before it was counted
hair = rows["Long Hair.duf"].id
spin(10, lambda: hair not in w._face_tasks)
spin(.3)
# the window may write the size of Red itself here, and count it; only the count of the hair must not turn up
assert "faces" not in w.d_size.text() and hair not in w._face_tasks, (w.d_size.text(), list(w._face_tasks))
print("fine"); sys.stdout.flush()
import os; os._exit(0)
"""
    env = dict(os.environ, PYTHONPATH=ROOT, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", code, str(lib)], env=env, capture_output=True, text=True, timeout=100)
    assert "fine" in r.stdout, r.stderr[-1500:]
