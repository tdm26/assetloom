"""A material sent to DAZ Studio brings the item it belongs to."""
import json
import os

import pytest

from assetloom import bases, missing
from assetloom.db import Index
from assetloom.scanner import scan_root

C = "People/Genesis 9/Clothing/V/Night Set"


def _loader(item, node, surfaces, vendor="V", product="Night Set"):
    d = "/data/%s/%s/%s/%s.dsf" % (vendor, product.replace(" ", "%20"), item, node)
    return {"asset_info": {"type": "wearable"}, "scene": {
        "nodes": [{"id": node, "url": d + "#" + node, "geometries": [{"id": "geo"}], "conform_target": "name://@selection:"},
                  {"id": "hip", "url": d + "#hip", "parent": "#" + node}],
        "materials": [{"geometry": "#geo", "groups": [s]} for s in surfaces]}}


def _mat(surface, channels, uv=None, type_="preset_material", nodes=()):
    m = {"groups": [surface], "url": "#" + surface}
    if uv:
        m["uv_set"] = uv
    return {"asset_info": {"type": type_}, "scene": {
        "nodes": [{"url": "name://@selection/%s:" % n} for n in nodes], "materials": [m],
        "animations": [{"url": "name://@selection#materials/%s:?%s/value" % (surface.replace(" ", "%20"), c),
                        "keys": [[0, 1]]} for c in channels]}}


FULL = ["diffuse", "extra/c/Glossy", "extra/c/Bump", "extra/c/Cutout%20Opacity"]


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"

    def put(rel, data):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))
    (root / "Runtime").mkdir(parents=True)
    for item, node in (("Panties", "Panties_11"), ("Dress", "Dress_52")):
        put("data/V/Night Set/%s/%s.dsf" % (item, node), {})
        put("data/V/Night Set/%s/UV Sets/V/Base/default.dsf" % item, {})
    put(C + "/Panties.duf", _loader("Panties", "Panties_11", ["Panties 1"]))
    put(C + "/Dress.duf", _loader("Dress", "Dress_52", ["Cloth", "Lace"]))
    uv = "/data/V/Night%20Set/Dress/UV%20Sets/V/Base/default.dsf#default"
    put(C + "/Materials/Dress Red.duf", _mat("Cloth", FULL, uv))
    put(C + "/Materials/Dress Blue.duf", _mat("Cloth", FULL, uv))
    put(C + "/Materials/Panties Red.duf", _mat("Panties 1", FULL))
    put(C + "/Materials/Opacity/Panties/0.25.duf", _mat("Panties 1", ["extra/c/Cutout%20Opacity"]))
    # another vendor's textures for the dress, in a product of their own
    put("People/Genesis 9/Clothing/W/Dress Addon/Materials/Gold.duf", _mat("Cloth", FULL, uv))
    # ... and for something that is not installed
    put("People/Genesis 9/Clothing/W/Robe Addon/Materials/Silk.duf",
        _mat("Robe", FULL, "/data/K/Passion%20Wish/Robe/UV%20Sets/K/Base/default.dsf#default"))
    put("People/Genesis 9/Clothing/W/Robe Addon/Materials/Named.duf",
        _mat("Thing", FULL, type_="preset_hierarchical_material", nodes=["Genesis9", "hip", "Mystery_5"]))
    put("Shader Presets/W/Leather.duf", _mat("Chair", FULL, type_="preset_shader"))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    return ix, missing.Resolver([str(root)]), root


def rows(ix, *names):
    return [next(r for r in ix.search() if r.name == n) for n in names]


def names(g):
    return [b.name for b in g.bases], [v.row.name for v in g.variations]


def test_item_found_by_uv_set_and_by_surface(lib):
    ix, res, _ = lib
    groups, plain = bases.plan(ix, rows(ix, "0.25", "Dress Red", "Panties Red"), res)
    assert plain == [] and [g.status for g in groups] == ["ready", "ready"]
    assert names(groups[0]) == (["Panties"], ["0.25", "Panties Red"])
    assert names(groups[1]) == (["Dress"], ["Dress Red"])
    assert groups[1].variations[0].nodes == ["Dress_52"] and not groups[1].chosen


def test_item_you_selected_is_not_sent_twice(lib):
    ix, res, _ = lib
    groups, plain = bases.plan(ix, rows(ix, "Dress", "Dress Red", "Leather"), res)
    assert len(groups) == 1 and groups[0].chosen and [r.name for r in plain] == ["Leather"]


def test_addon_finds_its_item_in_another_product(lib):
    ix, res, _ = lib
    todo = bases.unread(ix)
    assert len(todo) == 2
    bases.store_loads(ix, [(a, bases.read_loader(p), os.path.getmtime(p)) for a, p in todo])
    assert bases.unread(ix) == []
    groups, _ = bases.plan(ix, rows(ix, "Gold"), res)
    assert groups[0].status == "ready" and names(groups[0])[0] == ["Dress"]


def test_not_installed_is_held_back_and_named(lib):
    ix, res, root = lib
    groups, plain = bases.plan(ix, rows(ix, "Silk", "Named"), res)
    assert plain == [] and [g.status for g in groups] == ["missing", "unknown"]
    assert missing.lookup(groups[0].products[0])[0].lower() == "passion wish"
    assert groups[1].variations[0].nodes == ["Mystery_5"]      # no bones, no figure
    # the item is in the library but its mesh is gone: that is missing as well
    os.remove(root / "data/V/Night Set/Dress/Dress_52.dsf")
    g = bases.plan(ix, rows(ix, "Dress Red"), missing.Resolver([str(root)]))[0][0]
    assert g.status == "missing" and "not installed" in g.why


def test_colours_get_a_copy_each_and_opacity_goes_on_all(lib):
    ix, res, _ = lib
    g = bases.plan(ix, rows(ix, "0.25", "Panties Red"), res)[0][0]
    assert bases.alternatives(g.variations) == []
    g2 = bases.plan(ix, rows(ix, "Dress Red", "Dress Blue"), res)[0][0]
    look = lambda s: [[x["asset"]["name"] for x in l] for l in s["looks"]]
    assert look(bases.job_set(g, g.variations, True)) == [["Panties Red", "0.25"]]
    assert look(bases.job_set(g2, g2.variations, True)) == [["Dress Red"], ["Dress Blue"]]
    assert look(bases.job_set(g2, g2.variations, False)) == [["Dress Red", "Dress Blue"]]


def test_job_file(lib, tmp_path):
    ix, res, _ = lib
    g = bases.plan(ix, rows(ix, "Dress Red"), res)[0][0]
    job = json.load(open(bases.send(g, g.variations, False, {}, str(tmp_path / "q"))))
    assert job["action"] == "import_set" and job["asset"]["name"] == "Dress"
    assert job["set"]["nodes"] == ["Dress_52"] and job["set"]["dirs"] == ["/data/v/night set/dress"]


def test_window_shows_and_returns_the_choice(lib, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import transfer
    app = QApplication.instance() or QApplication([])
    ix, res, _ = lib
    model = SimpleNamespace(icons={r.id: QIcon() for r in ix.search()}, blank=QIcon())
    groups, plain, finder = bases.plan_with_finder(ix, rows(ix, "Dress Red", "Dress Blue", "Silk", "Leather"), res)
    from PySide6.QtWidgets import QWidget
    win = QWidget(); win.model, win.settings, win.index = model, {}, ix
    d = transfer.TransferDialog(win, finder, groups, plain, res)
    assert d.b_send.text() == "Send 4 items to DAZ Studio" and d.want_copies()
    assert "passion wish" in d.need.text().lower()
    chosen, loose = d.chosen()
    assert [names(g)[0] for g, _ in chosen] == [["Dress"]] and [r.name for r in loose] == ["Leather"]
    next(c for _g, v, c in d._ticks if getattr(v, "row", v).name == "Dress Blue").setCheckState(0, Qt.Unchecked)
    assert d.b_send.text() == "Send 3 items to DAZ Studio" and not d.want_copies()
    app.processEvents()


def test_browser_list_names_the_item(tmp_path):
    import subprocess
    import sys
    from assetloom import services
    root = tmp_path / "Library"
    subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "tools", "make_test_daz_library.py"),
                    str(root), "25"], check=True, capture_output=True)
    ix = Index(str(tmp_path / "l.sqlite"))
    services.rescan_library(ix, ix.add_library(str(root), "L", "daz"))
    d = json.load(open(services.export_daz_index(ix, str(tmp_path / "i.json"), str(tmp_path / "t"))))
    got = [(d["rows"][int(i)], d["rows"][x["base"]], x["made_for"]) for i, x in d["extra"].items() if "base" in x]
    assert got and all(base[0] == made for _row, base, made in got)
