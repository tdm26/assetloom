"""Try another color: a look from an item's own, put in the outfit in place of the one it has."""
import json
import os
import random
import subprocess
import sys

import pytest

from assetloom import bases
from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(root, rel, kind, scene):
    p = os.path.join(str(root), *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"file_version": "0.6.0.0", "asset_info": {"id": "/" + rel, "type": kind}, "scene": scene}, f)


def piece(root, rel, data, surfaces):
    write(root, rel, "wearable", {
        "nodes": [{"id": data, "url": "/data/V/Set/%s/%s.dsf#%s" % (data, data, data),
                   "geometries": [{"id": data + "-geo"}]}],
        "materials": [{"id": s, "geometry": "#%s-geo" % data, "groups": [s]} for s in surfaces]})


def look(root, rel, surfaces, channel="diffuse/value"):
    write(root, rel, "preset_material", {"animations": [
        {"url": "name://@selection#materials/%s:?%s" % (s, channel), "keys": [[0, 1]]} for s in surfaces]})


@pytest.fixture
def lib(tmp_path):
    top, two = "People/Genesis 9/Clothing/V/Set/", ["Cloth", "Trim"]
    piece(tmp_path, top + "Dress.duf", "Dress", two)
    piece(tmp_path, top + "Scarf.duf", "Scarf", two)
    for c in ("Red", "Blue", "Green"):
        look(tmp_path, top + "Materials/Dress %s.duf" % c, two)
        look(tmp_path, top + "Materials/Scarf %s.duf" % c, two)
    look(tmp_path, top + "Materials/Dress Trim Gold.duf", ["Trim"])
    look(tmp_path, top + "Materials/Dress Shiny.duf", two, "extra/studio_material_channels/channels/Glossiness/value")
    look(tmp_path, top + "Materials/Dress Opacity Off.duf", two)
    return tmp_path


def test_only_looks_that_color_the_whole_item(lib, tmp_path_factory):
    ix = Index(str(tmp_path_factory.mktemp("db") / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(str(lib), kind="daz"), scan_root(str(lib)))
    rows = {r.name: r for r in ix.search()}
    assert {r.name for r in bases.colors_of(ix, rows["Dress"])} == {"Dress Red", "Dress Blue", "Dress Green"}
    assert {r.name for r in bases.colors_of(ix, rows["Scarf"])} == {"Scarf Red", "Scarf Blue", "Scarf Green"}
    # few are read, but the one it wears always; a look without a color does not take the place of one with it
    for seed in range(20):
        some = bases.colors_of(ix, rows["Dress"], also=[rows["Dress Green"].id], most=1, rng=random.Random(seed))
        assert len(some) == 2 and "Dress Green" in {r.name for r in some}, seed
    ix.conn.close()


CODE = r'''
import sys, time
from PySide6.QtWidgets import QApplication
from assetloom import config, texmem
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M, outfit as B
M.MainWindow.first_run = lambda s: None
texmem.card()
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(sys.argv[1], kind="daz"), scan_root(sys.argv[1]))
w.show(); w.reload_sidebar(); w.refresh()
rows = {r.name: r for r in w.index.search()}
bar, dress, scarf = w.outfit, rows["Dress"], rows["Scarf"]
names = lambda: [r.name for r in bar.rows()]
def press(*pieces):
    bar.another_color(list(pieces))
    end = time.time() + 20
    while bar.coloring:
        app.processEvents(); time.sleep(.01)
        assert time.time() < end
whole = {"Dress Red", "Dress Blue", "Dress Green"}
bar.put([dress.id, scarf.id])
press(dress)
one = names()
assert len(one) == 3 and one[0] == "Dress" and one[1] in whole and one[2] == "Scarf", one
press(dress)                                                    # in place of the first, never the same again
two = names()
assert len(two) == 3 and two[1] in whole - {one[1]}, (one, two)
w.undo(); assert names() == one, names()
# one picked by hand goes out too, what is only for a part of it stays
bar.put([dress.id, rows["Dress Trim Gold"].id, rows["Dress Green"].id])
press(dress)
now = names()
assert len(now) == 3 and "Dress Trim Gold" in now and "Dress Green" not in now, now
bar.put([dress.id, scarf.id]); press(dress, scarf)              # both at once
now = names()
assert len(now) == 4 and now[1] in whole and now[3].startswith("Scarf "), now
# Surprise me colors what it adds, in one color where a set has it; undo takes back both, the next idea replaces both
from types import SimpleNamespace as NS
bar.put([]); bar.suggested = []
bar.pool = None, NS(pick=lambda need: [dress, scarf])
B.models = lambda rows: ["Genesis 9"]
def idea():
    bar._idea()
    end = time.time() + 20
    while bar.coloring:
        app.processEvents(); time.sleep(.01)
        assert time.time() < end
idea()
now = names()
assert len(now) == 4 and now[1] in whole and now[3] == "Scarf " + now[1].split()[1], now
assert set(bar.suggested) == set(bar.ids)
idea(); assert len(names()) == 4 and names()[0::2] == ["Dress", "Scarf"], names()
bar._idea(); bar._idea()                                       # twice before the first got its color
end = time.time() + 20
while bar.coloring:
    app.processEvents(); time.sleep(.01)
    assert time.time() < end
assert len(names()) == 4, names()
w.undo(); w.undo(); w.undo(); w.undo(); assert names() == [], names()
print("ok", flush=True)
import os; os._exit(0)
'''


def test_another_color_in_the_outfit(lib, tmp_path_factory):
    home = str(tmp_path_factory.mktemp("home"))
    r = subprocess.run([sys.executable, "-c", CODE, str(lib)], capture_output=True, text=True, timeout=120, cwd=ROOT,
                       env={**os.environ, "ASSETLOOM_HOME": home, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": ROOT})
    assert "ok" in r.stdout, r.stdout[-1500:] + r.stderr[-3000:]
