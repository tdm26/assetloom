"""A model of another Genesis figure is chosen in the Tailor or Design tab: the clothing is converted (refit.py, ui/model.py)."""
import os
import time

import numpy as np
import pytest
from PIL import Image

import tailor_fixture as T
import upgrade_fixture as F
from assetloom import config, dazfile, design, refit, tailor, upgrade, upgrade_item, upgrade_shape
from assetloom.tailor import Shape

G8, G9 = "Genesis 8 Female", "Genesis 9"


def _clear():
    for x in (upgrade._BODIES, upgrade._WAYS, upgrade_item._HAVE, upgrade_shape._LISTS, tailor._FIGURES):
        x.clear()


@pytest.fixture
def lib(tmp_path):
    root = str(tmp_path / "library")
    F.figures(root)
    T.make(root, ("shirt",))
    F.figures(root)
    T._write(root, "/People/Genesis 8 Female/Characters/Ann.duf", {"asset_info": {"type": "character"}, "scene": {
        "nodes": [{"id": "Genesis8Female", "url": F.F8.replace(" ", "%20") + "#Genesis8Female", "name": "Genesis8Female", "label": "Ann",
                   "geometries": [{"id": "g8-1", "url": F.F8.replace(" ", "%20") + "#g8"}]}],
        "materials": [{"id": "Skin-1", "geometry": "#g8-1", "groups": ["Body"],
                       "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": [.8, .6, .5], "current_value": [.8, .6, .5]}}}]}})
    _clear()
    yield root
    _clear()


def _item(root):
    return os.path.join(root, "People", "Genesis 9", "Clothing", "Loom", "Loom Shirt", "Loom Shirt.duf")


def test_what_was_changed_comes_along(lib):
    item = _item(lib)
    path, _n = upgrade_item.make(item, G8, [lib])
    old, new = tailor.Garment(item, [lib]), tailor.Garment(path, [lib])
    assert new.made_for == G8 and new.figure is not None
    i = int(np.argmax(old.cloth.pos[:, 2]))
    at = [float(v) for v in old.cloth.pos[i]]
    s = Shape(length={"sleeve l": 27.0}, fit={"chest": .3}, pulls=[{"tool": "pull", "on": i, "at": at, "by": [0, 0, 3.0], "size": 6}],
              parts=[{"kind": "pocket", "shape": "patch", "at": at, "facing": [0, 0, 1], "width": 11, "height": 12}])
    got = refit.shape(old, new, s)
    assert np.allclose(got.pulls[0]["at"], new.cloth.pos[i], atol=.3)
    assert np.allclose(got.parts[0]["at"], new.cloth.pos[i], atol=.3) and got.parts[0]["facing"][2] > .9
    a, b = (next(e for e in g.ends if e.key == "sleeve l").length for g in (old, new))
    assert got.length["sleeve l"] == pytest.approx(27.0 * b / a) and got.fit == s.fit
    assert s.pulls[0]["at"] == at                               # the one before is not touched
    tailor.build(new, got)


def test_where_to_begin(lib):
    item = _item(lib)
    assert refit.start_from(item, G8) == (item, False)
    path, _n = upgrade_item.make(item, G8, [lib])
    assert refit.start_from(path, G8) == (path, True)
    assert refit.start_from(path, G9) == (item, True)           # back to the maker's own
    assert refit.start_from(path, "Genesis 3 Male") == (item, False)
    os.remove(item)
    with pytest.raises(design.CantDo):
        refit.start_from(path, G9)


def _until(app, f, s=90):
    end = time.time() + s
    while not f():
        assert time.time() < end, "timed out"
        app.processEvents()
        time.sleep(.01)


@pytest.fixture
def win(lib, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from assetloom.scanner import scan_root
    from assetloom.ui import main_window as M
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))
    w = M.MainWindow()
    for k in ("models", "models_known"):
        w.settings.pop(k, None)
    w.index.replace_library_assets(w.index.add_library(lib), scan_root(lib))
    w.refresh()
    yield app, w, said
    w.close()


def _row(w, path):
    r = w.index.conn.execute("SELECT id FROM assets WHERE primary_path = ?", (os.path.normpath(path),)).fetchone()
    return w.index.get(r[0]) if r else None


def test_in_the_tailor_tab(win, lib):
    app, w, said = win
    before = F.before(lib)
    ann = os.path.join(lib, "People", "Genesis 8 Female", "Characters", "Ann.duf")
    w.open_tailor(_row(w, _item(lib)))
    d = w.tailor.dlg
    idle = lambda: not d.busy and not d._running and not d._want and d.model._task is None and d.built is not None and d.built.g is d.g
    _until(app, idle)
    d._pulled("sleeve l", 27.0)
    d._settle()
    _until(app, idle)
    d.model._load(ann, True)
    _until(app, lambda: d.busy)
    assert "converted" in w.busy_with()                         # no restart now
    _until(app, lambda: idle() and d.g.made_for == G8)
    assert not said and d.fitting is None
    new = d.g.item_path
    assert os.path.basename(new) == "Loom Shirt for Genesis 8 Female.duf" and "Loom Shirt for Genesis 8 Female" in d.status.text()
    assert d.model.w.figure == G8 and d.model.path == ann and w.settings["models"] == {G8: ann}
    assert d.shape.length["sleeve l"] > 0 and d.unsaved()       # what was done is still there, to be saved
    _until(app, lambda: _row(w, new) is not None)
    assert all(F.before(lib)[k] == v for k, v in before.items())
    d.save(False)
    _until(app, idle)
    assert not said and not d.unsaved()


def test_in_the_design_tab(win, lib):
    app, w, said = win
    ann = os.path.join(lib, "People", "Genesis 8 Female", "Characters", "Ann.duf")
    w.open_designer(_row(w, _item(lib)))
    d = w.studio.dlg
    idle = lambda: not d.busy and not d._tasks and d.model._task is None and d.figure is not None
    _until(app, idle)
    m = d.work.mesh
    i = int(np.argmax(m.pos[:, 2]))
    d.work.layers.append(design.Layer(Image.new("RGBA", (40, 40), (200, 0, 0, 255)), tuple(m.pos[i]), (0.0, 0.0, 1.0), 10.0))
    d._kept = False
    d.model._load(ann, True)
    _until(app, lambda: idle() and d.figure.name == G8)
    assert not said and "for Genesis 8 Female" in d.status.text()
    assert np.allclose(d.work.layers[0].at, d.work.mesh.pos[i], atol=.3) and d.unsaved()
    assert dazfile.load_json(d.work.item_path)
    d._kept = True


def test_a_genesis_8_1_model_wears_genesis_8_clothes(win, lib):
    """The two bodies are the same, point for point: nothing has to be converted."""
    app, w, said = win
    path, _n = upgrade_item.make(_item(lib), G8, [lib])
    f81 = "/data/DAZ 3D/" + tailor.FIGURES["Genesis 8.1 Female"]
    doc = dazfile.load_json(lib + F.F8)
    T._write(lib, f81, doc)
    ann = os.path.join(lib, "People", "Genesis 8 Female", "Characters", "Ann.duf")
    eve = dazfile.load_json(ann)
    for n in eve["scene"]["nodes"]:
        n["url"] = f81.replace(" ", "%20") + "#Genesis8Female"
        n["geometries"][0]["url"] = f81.replace(" ", "%20") + "#g8"
    T._write(lib, "/People/Genesis 8 Female/Characters/Eve.duf", eve)
    _clear()
    from assetloom.ui import model as um
    eve = ann.replace("Ann", "Eve")
    b = um.ModelButton(w.settings)
    b.figure, b.roots = G8, [lib]
    got, other, told = [], [], []
    b.changed.connect(got.append)
    b.another.connect(lambda *a: other.append(a))
    b.says.connect(told.append)
    b._load(os.path.normpath(eve), True)
    _until(app, lambda: b._task is None)
    assert not other and got and got[-1] is not None, told
    assert got[-1].figure == G8 and len(got[-1].pos) == len(tailor.figure_for(G8, [lib]).pos)
    # clothes made for 8.1 get the same model by themselves, and those for Genesis 9 still have to be converted
    assert um.chosen(w.settings, "Genesis 8.1 Female", [lib]) == os.path.normpath(eve)
    b.figure = G9
    b._load(os.path.normpath(eve), True)
    _until(app, lambda: b._task is None)
    assert other == [(os.path.normpath(eve), "Genesis 8.1 Female")]
    os.remove(lib + f81)                                        # the list of later tests still has this library
