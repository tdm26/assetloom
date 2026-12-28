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


def stem(r):
    """The file's own name: the shown name can have the product in front (see naming.py)."""
    return os.path.splitext(os.path.basename(r.primary_path))[0]


def rows(ix, *names):
    return [next(r for r in ix.search() if stem(r) == n) for n in names]


def names(g):
    return [stem(b) for b in g.bases], [stem(v.row) for v in g.variations]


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
    look = lambda s: [[x["asset"]["own_name"] for x in l] for l in s["looks"]]
    assert look(bases.job_set(g, g.variations, True)) == [["Panties Red", "0.25"]]
    assert look(bases.job_set(g2, g2.variations, True)) == [["Dress Red"], ["Dress Blue"]]
    assert look(bases.job_set(g2, g2.variations, False)) == [["Dress Red", "Dress Blue"]]


def test_style_shared_by_two_figures_goes_on_its_own_version(lib):
    ix, _res, root = lib
    # one outfit for Genesis 8 and 9; the Genesis 9 folder holds the same style file as Genesis 8
    old, new = "People/Genesis 8 Female/Clothing/S/Cool", "People/Genesis 9/Clothing/F/Cool"
    uv = "/data/S/Cool/Pants%20G8/UV%20Sets/S/Base/default.dsf#default"
    files = {old + "/Pants G8.duf": _loader("Pants G8", "Pants_34", ["Fabric", "Metal"], "S", "Cool"),
             new + "/Pants G9.duf": _loader("Pants G9", "Pants G9_34", ["Fabric", "Metal"], "S", "Cool"),
             new + "/Coat G9.duf": _loader("Coat G9", "Coat G9_35", ["Fabric", "Metal"], "S", "Cool"),
             old + "/Materials/Pants/Pants Old03.duf": _mat("Fabric", FULL, uv),
             new + "/Materials/Pants/Pants Style03.duf": _mat("Fabric", FULL, uv),
             "data/S/Cool/Pants G8/UV Sets/S/Base/default.dsf": {}}
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    bases.store_loads(ix, [(a, bases.read_loader(p), os.path.getmtime(p)) for a, p in bases.unread(ix)])
    g8 = bases.plan(ix, rows(ix, "Pants Old03"))[0][0]
    g9 = bases.plan(ix, rows(ix, "Pants Style03"))[0][0]
    assert names(g8)[0] == ["Pants G8"] and names(g9)[0] == ["Pants G9"]
    look = bases.job_set(g9, g9.variations)["looks"][0][0]
    assert look["nodes"] == ["Pants G9_34"] and look["surfaces"] == ["Fabric"]
    assert "Pants G8" in [stem(o) for o in g9.options]          # can still be picked in the window


def test_reading_in_a_helper_process(lib):
    _ix, _res, root = lib
    r = bases.Reader()
    p = str(root / C / "Dress.duf")
    assert r.read(p) == bases.read_loader(p) != [] and r.read(str(root / "gone \u00e9.duf")) == []
    r.proc.kill()
    r.proc.wait(5)
    with pytest.raises(OSError):
        r.read(p)
        r.read(p)
    r.close()


def test_window_reads_all_items(lib):
    pytest.importorskip("PySide6.QtWidgets")
    from assetloom.ui.main_window import LoadsWorker
    ix, _res, _root = lib
    todo, got = bases.unread(ix), []
    w = LoadsWorker(todo)
    w.batch.connect(got.extend)
    w.run()
    assert sorted(g[0] for g in got) == sorted(t[0] for t in todo) and all(g[1] for g in got)


def test_newer_picture_does_not_mean_reading_again(lib):
    ix, _res, _root = lib
    ix.conn.execute("UPDATE assets SET mtime = mtime + 500")          # a card picture newer than the .duf
    bases.store_loads(ix, [(a, bases.read_loader(p), os.path.getmtime(p)) for a, p in bases.unread(ix)])
    assert bases.unread(ix) == []


def test_old_listener_is_noticed(tmp_path):
    from assetloom import services
    (tmp_path / "queue").mkdir()
    (tmp_path / "logs").mkdir()
    log = tmp_path / "logs/daz.log"
    log.write_text("x  Listener (stay running) 0.8.14 started, watching q\n")
    assert services.old_daz_listener(str(tmp_path)) == ""       # none is running
    beat = tmp_path / "queue/daz.listening"
    beat.write_text("1")
    assert services.old_daz_listener(str(tmp_path)) == "0.8.14"
    os.utime(beat, (1, 1))
    assert services.old_daz_listener(str(tmp_path)) == ""
    beat.write_text("2")
    log.write_text(log.read_text() + "y  Listener (stay running) 0.8.20 started, watching q\n")
    assert services.old_daz_listener(str(tmp_path)) == ""


def test_job_file(lib, tmp_path):
    ix, res, _ = lib
    g = bases.plan(ix, rows(ix, "Dress Red"), res)[0][0]
    job = json.load(open(bases.send(g, g.variations, False, {}, str(tmp_path / "q"))))
    assert job["action"] == "import_set" and job["asset"]["own_name"] == "Dress"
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
    next(c for _g, v, c in d._ticks if stem(getattr(v, "row", v)) == "Dress Blue").setCheckState(0, Qt.Unchecked)
    assert d.b_send.text() == "Send 3 items to DAZ Studio" and not d.want_copies()
    app.processEvents()


def test_window_names_the_product_to_get(lib):
    """Styles of an outfit that is not in the library: its name and its page, not only searches by folder name."""
    pytest.importorskip("PySide6.QtWidgets")
    from types import SimpleNamespace
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom import missing
    from assetloom.ui import transfer
    app = QApplication.instance() or QApplication([])
    ix, res, _ = lib
    silk = rows(ix, "Silk")[0]
    meta = dict(silk.meta, product="Silks for Winterclad", sku="115776", store="DAZ 3D", fits_item="/dForce Winterclad for Genesis 9/Shoes")
    ix.conn.execute("UPDATE assets SET meta=? WHERE id=?", (json.dumps(meta), silk.id))
    page = missing.product_page({"name": "", "sku": "115775", "store": "DAZ 3D"})
    win = QWidget()
    win.model, win.settings, win.index = SimpleNamespace(icons={silk.id: QIcon()}, blank=QIcon()), {}, ix
    groups, plain, finder = bases.plan_with_finder(ix, rows(ix, "Silk"), res)
    d = transfer.TransferDialog(win, finder, groups, plain, res)
    assert groups[0].status == "missing" and d._heads[0][1].text(0) == "dForce Winterclad for Genesis 9"
    assert 'href="%s"' % page in d.need.text() and "held back" in d.need.text() and not d.b_send.isEnabled()
    # nothing says which files it needs: it can still go on what is selected in DAZ Studio
    groups[0].status, groups[0].products, groups[0].options = "unknown", [], []
    d = transfer.TransferDialog(win, finder, groups, plain, res)
    assert d._heads[0][1].text(0) == "dForce Winterclad for Genesis 9" and page in d.need.text()
    assert "held back" not in d.need.text() and d.b_send.isEnabled()
    app.processEvents()


def test_window_can_be_switched_off(lib, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from types import SimpleNamespace
    from assetloom.ui import transfer
    ix, res, _ = lib
    shown = []

    class Dialog:
        def __init__(self, win, finder, groups, plain, resolver):
            shown.append([g.status for g in groups])
            self.skip = SimpleNamespace(filter={}, isChecked=lambda: True)

        def exec(self):
            return transfer.QDialog.Accepted

        def chosen(self):
            return [], []

        def want_copies(self):
            return False
    monkeypatch.setattr(transfer, "TransferDialog", Dialog)
    win = SimpleNamespace(filter={}, settings={}, index=ix)
    win.set_transfer_window = lambda on: win.settings.update(daz_transfer_window=on)
    transfer.confirm(win, rows(ix, "Dress Red"), res)
    assert len(shown) == 1 and win.settings["daz_transfer_window"] is False
    groups, _plain, _copies = transfer.confirm(win, rows(ix, "Dress Red"), res)       # ticked: not shown again
    assert len(shown) == 1 and [stem(b) for b in groups[0][0].bases] == ["Dress"] and len(groups[0][1]) == 1
    transfer.confirm(win, rows(ix, "Dress Red", "Silk"), res)                         # not installed: shown
    assert shown[-1] == ["ready", "missing"]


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
    assert got and all(base[0].endswith(made) for _row, base, made in got)


def test_all_styles_of_an_item(lib):
    ix = lib[0] if isinstance(lib, tuple) else lib
    dress, panties = rows(ix, "Dress", "Panties")
    assert bases.may_have_styles(ix, dress) and bases.may_have_styles(ix, rows(ix, "Dress Red")[0])
    assert sorted(stem(ix.get(i)) for i in bases.styles_of(ix, dress)) == ["Dress Blue", "Dress Red"]
    assert sorted(stem(ix.get(i)) for i in bases.styles_of(ix, panties)) == ["0.25", "Panties Red"]
    ix.set_mark([rows(ix, "Dress Red")[0].id], "hidden", True)
    assert [stem(ix.get(i)) for i in bases.styles_of(ix, dress)] == ["Dress Blue"]


def test_from_a_style_to_its_item(lib):
    ix = lib[0]
    red, gold, silk = rows(ix, "Dress Red", "Gold", "Silk")
    item, ids = bases.family_of(ix, red)
    assert stem(item) == "Dress" and [stem(ix.get(i)) for i in ids] == ["Dress", "Dress Blue", "Dress Red"]
    item, ids = bases.family_of(ix, gold)                # another maker's style, not in the dress's folder
    assert stem(item) == "Dress" and sorted(stem(ix.get(i)) for i in ids) == ["Dress", "Dress Blue", "Dress Red", "Gold"]
    item, ids = bases.family_of(ix, silk)                # its robe is not there
    assert item is None and [stem(ix.get(i)) for i in ids] == ["Named", "Silk"]


def _more(root, ix, files):
    """Adds files to the library and reads it again."""
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))
    ix.replace_library_assets(ix.libraries()[0]["id"], scan_root(str(root)))
    bases.store_loads(ix, [(i, bases.read_loader(p), os.path.getmtime(p)) for i, p in bases.unread(ix)])


def _base(ix, name):
    groups, _plain = bases.plan(ix, rows(ix, name))
    return [(g.status, [os.path.basename(b.primary_path) for b in g.bases]) for g in groups]


def test_colours_whose_surfaces_the_hair_lists_under_another_name(lib):
    ix, _res, root = lib
    hair = "People/Genesis 9/Hair/F/Bun Hair"
    _more(root, ix, {
        hair + "/Bun Hair.duf": _loader("Bun", "Bun_1", ["Base", "Hairline"], "F", "Bun Hair"),
        hair + "/Dye/Root Brown.duf": {**_mat("FE Base", FULL), "scene": {
            "materials": [{"groups": ["FE Base"]}, {"groups": ["FE Hairline"]}]}},
        hair + "/Dye/Root Odd.duf": {**_mat("Fine", FULL), "scene": {
            "materials": [{"groups": ["Fine"]}, {"groups": ["Outer"]}]}}})
    assert _base(ix, "Root Brown") == [("ready", ["Bun Hair.duf"])]
    assert _base(ix, "Root Odd") == [("ready", ["Bun Hair.duf"])]           # the only hair there


def test_surfaces_with_the_name_of_the_body_part_in_front(lib):
    ix, _res, root = lib
    part = "People/Genesis 9/Anatomy/D/Real Ears"
    _more(root, ix, {
        part + "/Real Ears.duf": _loader("Ears", "Real Ears_1026", ["Skin"], "D", "Real Ears"),
        part + "/Tail.duf": _loader("Tail", "Tail_1", ["Skin"], "D", "Real Ears"),
        part + "/Mats/Pale.duf": _mat("Real Ears_Skin", FULL),
        part + "/Mats/Dark.duf": {**_mat("Arms", FULL), "scene": {
            "materials": [{"groups": ["Arms"]}, {"groups": ["Real Ears_Skin"]}]}},
        part + "/Mats/Other.duf": _mat("Long Ears_Skin", FULL)})
    assert _base(ix, "Pale") == _base(ix, "Dark") == [("ready", ["Real Ears.duf"])]
    g = bases.plan(ix, rows(ix, "Pale", "Dark"))[0][0]
    looks = bases.job_set(g, g.variations, True)["looks"]          # no copies of a part that is joined to the person
    assert len(looks) == 1 and [x["root"] for x in looks[0]] == [True, True]
    assert not bases.plan(ix, rows(ix, "Panties Red"))[0][0].variations[0].root
    assert _base(ix, "Other") == [("unknown", [])]


def test_makeup_goes_on_the_plain_figure(lib):
    ix, _res, root = lib
    body = {"asset_info": {"type": "character"}, "scene": {
        "nodes": [{"id": "Genesis9", "url": "/data/Daz%203D/Genesis%209/Base/Genesis9.dsf#Genesis9", "geometries": [{"id": "geo"}]}],
        "materials": [{"geometry": "#geo", "groups": [s]} for s in ("Head", "Body", "Legs", "Arms")]}}
    band = "People/Genesis 9/Accessories/S/Bandage"
    _more(root, ix, {
        "People/Genesis 9/Genesis 9.duf": body,
        "People/Genesis 9/Materials/M/Glow/Lips Pink.duf": _mat("Head", FULL),
        "People/Genesis 9/Materials/M/Glow/Wall Pink.duf": _mat("Wall", FULL),
        "People/Genesis 9/Clothing/M/Not Here/Pants Pink.duf": _mat("Legs", FULL),
        band + "/Bandage.duf": _loader("Bandage", "Bandage_1", ["Legs", "Tape"], "S", "Bandage"),
        band + "/Second.duf": _loader("Second", "Second_1", ["Other"], "S", "Bandage"),
        band + "/Mats/Bloody.duf": _mat("Legs", FULL)})
    assert _base(ix, "Lips Pink") == [("ready", ["Genesis 9.duf"])]
    assert _base(ix, "Wall Pink") == [("unknown", [])]
    assert _base(ix, "Pants Pink") == [("unknown", [])]         # one surface of clothing that is not installed
    assert _base(ix, "Bloody") == [("ready", ["Bandage.duf"])]


def test_a_material_filed_as_support(tmp_path):
    from assetloom.dazmeta import _really_a_preset
    real, label = tmp_path / "Red.duf", tmp_path / "!Info.duf"
    real.write_text(json.dumps({"asset_info": {"type": "preset_material"}, "x": "y" * 4000}))
    label.write_text(json.dumps({"asset_info": {"type": "preset_material"}}))
    assert _really_a_preset(str(real)) == "Material Preset" and _really_a_preset(str(label)) == "Support"
    assert _really_a_preset(str(tmp_path / "gone.duf")) == "Support"


def test_styles_in_another_folder_of_the_product(lib):
    ix, _res, root = lib
    prod = "People/Genesis 9/Clothing/O/Gym Set/"
    g8 = "/data/O/Gym%20Set/Shorts%20G8/UV%20Sets/O/Base/default.dsf#default"
    _more(root, ix, {
        prod + "Outfit Presets/Look 1.duf": _loader("Shorts G9", "Shorts_1", ["cloth", "band"], "O", "Gym Set"),
        prod + "Outfit Presets/Look 2.duf": _loader("Top G9", "Top_1", ["knit"], "O", "Gym Set"),
        prod + "MATS/Cloth Black.duf": _mat("cloth", FULL),
        prod + "MATS/Cloth White.duf": _mat("cloth", FULL, g8),          # names the Genesis 8 shorts
        prod + "MATS/Knit Red.duf": _mat("knit", FULL),
        prod + "MATS/Bag Red.duf": _mat("bag", FULL),
        prod + "Bags/Purse Blue/Purse Blue.duf": _loader("Purse", "Purse_1", ["cloth"], "O", "Gym Set"),
        prod + "Bags/Purse Blue/MAT/02.duf": _mat("Odd", FULL, g8),
        prod + "MATS/Purse Blue Dots.duf": _mat("cloth", FULL)})
    assert [stem(ix.get(i)) for i in bases.styles_of(ix, rows(ix, "Purse Blue")[0])][:1] == ["02"]     # alone in its folder
    look = rows(ix, "Look 1")[0]
    assert bases.may_have_styles(ix, look)
    got = sorted(stem(ix.get(i)) for i in bases.styles_of(ix, look))
    assert got == ["Cloth Black", "Cloth White"]
    assert [stem(ix.get(i)) for i in bases.styles_of(ix, rows(ix, "Look 2")[0])] == ["Knit Red"]


def test_a_whole_outfit_has_the_colors_of_its_pieces(lib):
    ix, _res, root = lib
    prod = "People/Genesis 9/Clothing/O/Beach Set/"
    top, skirt = (_loader(n, n + "_1", ["cloth"], "O", "Beach Set") for n in ("Top", "Skirt"))
    both = json.loads(json.dumps(top))
    for part in ("nodes", "materials"):
        both["scene"][part] += json.loads(json.dumps(skirt["scene"][part]).replace("#geo", "#geo2").replace('"geo"', '"geo2"'))
    both["scene"]["materials"][-1]["geometry"] = "#geo2"
    _more(root, ix, {
        prod + "Pieces/Beach Top.duf": top, prod + "Pieces/Beach Skirt.duf": skirt,
        prod + "Pieces/Beach Bag.duf": _loader("Bag", "Bag_1", ["cloth"], "O", "Beach Set"),
        prod + "Outfits/Outfit 7.duf": both,
        prod + "MATS/Beach Top Red.duf": _mat("cloth", FULL), prod + "MATS/Beach Skirt Red.duf": _mat("cloth", FULL),
        prod + "MATS/Beach Bag Red.duf": _mat("cloth", FULL)})

    def colors(name):
        return sorted(stem(ix.get(i)) for i in bases.styles_of(ix, rows(ix, name)[0]))
    assert colors("Beach Top") == ["Beach Top Red"]
    assert colors("Outfit 7") == ["Beach Skirt Red", "Beach Top Red"]

    # sent from the outfit's page, a color goes on the outfit and there on the right pieces
    _more(root, ix, {prod + "MATS/Cloth Color Blue.duf": _mat("cloth", FULL)})
    page, blue, red = rows(ix, "Outfit 7", "Cloth Color Blue", "Beach Skirt Red")
    g, = bases.plan(ix, [blue], None, page)[0]
    assert [b.id for b in g.bases] == [page.id] and g.variations[0].nodes == ["Top_1", "Skirt_1"]
    assert bases.job_set(g, g.variations)["any"] and page.id not in {o.id for o in g.options} and g.options
    g, = bases.plan(ix, [red], None, page)[0]
    assert [b.id for b in g.bases] == [page.id] and g.variations[0].nodes == ["Skirt_1"]
    # a color for both pieces, picked on the page of one of them, still goes on both
    _more(root, ix, {prod + "MATS/Whole Set Gold.duf": _mat("cloth", FULL)})
    both = bases.Need("preset_material", surfaces={"cloth"}, dirs={i["dir"] for i in bases.Finder(ix).items(page)})
    gold, skirt = rows(ix, "Whole Set Gold", "Beach Skirt")
    f = bases.Finder(ix)
    assert not f.goes_on(skirt, gold, both, [page]) and f.goes_on(page, gold, both, [skirt])
    # a color of something else stays with that, and without the page all is as before
    bag = rows(ix, "Beach Bag Red")[0]
    for r, at in ((red, None), (bag, rows(ix, "Beach Skirt")[0])):
        g, = bases.plan(ix, [r], None, at)[0]
        assert page.id not in {b.id for b in g.bases} and not bases.job_set(g, g.variations)["any"], r.name


def test_blender_gets_the_item_of_a_style(lib):
    ix, _res, _ = lib
    red, gold, silk, leather, dress = rows(ix, "Dress Red", "Gold", "Silk", "Leather", "Dress")
    got = bases.for_blender(ix, [red, gold, silk, leather, dress])
    assert set(got) == {red.id, gold.id}                   # not for what isn't installed, or goes on anything
    assert got[red.id] == {"bases": [dress.primary_path], "base_person": False, "others": []} == got[gold.id]
    assert bases.for_blender(ix, [dress]) == {}


def test_dragged_style_names_its_item(lib, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.ui import main_window
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    ix, _res, _ = lib
    red, dress = rows(ix, "Dress Red", "Dress")
    m = main_window.AssetModel()
    m.rows, m.library = [red, dress], ix
    files = [u.toLocalFile() for u in m.mimeData([m.index(0), m.index(1)]).urls()]
    jobs = [json.load(open(f, encoding="utf-8")) for f in files]
    assert [j["options"].get("bases") for j in jobs] == [[dress.primary_path], None]
    red.name = dress.name = "01"                        # each has a file of its own, also with one name
    files = [u.toLocalFile() for u in m.mimeData([m.index(0), m.index(1)]).urls()]
    assert [json.load(open(f, encoding="utf-8"))["asset"]["primary"] for f in files] == [red.primary_path, dress.primary_path]
    assert app is not None


def test_color_for_a_piece_the_product_entry_does_not_name(lib):
    """One product entry for a whole wardrobe names its first piece; the surfaces say which pieces have the fabric."""
    ix, _res, _ = lib
    red, panties, dress = rows(ix, "Dress Red", "Panties", "Dress")
    panties.meta["item_id"] = red.meta["fits_item"] = "/Night Set"
    with ix.conn:
        ix.conn.execute("UPDATE assets SET meta=? WHERE id=?", (json.dumps(panties.meta), panties.id))
    need = bases.Need("preset_material", surfaces={"Lace"})
    status, got, _why, _rest = bases.Finder(ix, None, [red]).find(red, need)
    assert (status, [b.id for b in got]) == ("ready", [dress.id])
    need.surfaces = {"Panties 1"}
    assert [b.id for b in bases.Finder(ix, None, [red]).find(red, need)[1]] == [panties.id]


def test_a_color_for_a_pair_goes_on_both_sides(lib):
    ix, _res, root = lib
    d = "People/Genesis 9/Accessories/P/Pearls"

    def uv(item):
        return "/data/P/Pearls/%s/UV%%20Sets/P/Base/default.dsf#default" % item
    files = {}
    for thing, last in (("Earring", ""), ("Bracelet", ""), ("Glove", " Inside")):
        for side in "LR":
            files["%s/%s %s.duf" % (d, thing, side)] = _loader(
                thing + side, "%s_%s_1" % (thing, side), ["Metal", "Gem" + (last if side == "R" else "")], "P", "Pearls")
    files.update({d + "/Materials/Earring Gold.duf": _mat("Metal", FULL, uv("EarringL")),
                  d + "/Materials/Earring Silver R.duf": _mat("Metal", FULL, uv("EarringR")),
                  d + "/Materials/Bracelet Gold.duf": _mat("Metal", FULL, uv("BraceletL")),
                  d + "/Materials/Glove Gem.duf": _mat("Gem", FULL, uv("GloveL"))})
    _more(root, ix, files)
    assert _base(ix, "Earring Gold") == [("ready", ["Earring L.duf", "Earring R.duf"])]
    assert _base(ix, "Earring Silver R") == [("ready", ["Earring R.duf"])]
    assert _base(ix, "Glove Gem") == [("ready", ["Glove L.duf"])]                 # the right one has no such surface
    (g,), _ = bases.plan(ix, rows(ix, "Earring Gold"))
    job = bases.job_set(g, g.variations)
    assert job["any"] and job["looks"][0][0]["nodes"] == ["Earring_L_1", "Earring_R_1"] == job["nodes"]
    # a bracelet for either arm: one is brought, but the color finds the other when that is the one in the scene
    (g,), _ = bases.plan(ix, rows(ix, "Bracelet Gold"))
    job = bases.job_set(g, g.variations)
    assert [b["name"] for b in job["bases"]] == [rows(ix, "Bracelet L")[0].name] and job["any"]
    assert job["looks"][0][0]["nodes"] == ["Bracelet_L_1", "Bracelet_R_1"]
    r = rows(ix, "Bracelet Gold")[0]
    assert os.path.basename(bases.for_blender(ix, [r])[r.id]["others"][0]) == "Bracelet R.duf"
    # what was selected with it counts
    (g,), plain = bases.plan(ix, rows(ix, "Earring L", "Earring Gold"))
    assert [stem(b) for b in g.bases] == ["Earring L"] and not bases.job_set(g, g.variations)["any"] and not plain
    (g,), plain = bases.plan(ix, rows(ix, "Earring L", "Earring R", "Earring Gold"))
    assert len(g.bases) == 2 and g.chosen and not plain
    # the other side's files are gone: the one that works is sent
    os.makedirs(root / "data/P/Pearls/EarringL")
    (root / "data/P/Pearls/EarringL/Earring_L_1.dsf").write_text("{}")
    (g,), _ = bases.plan(ix, rows(ix, "Earring Gold"), missing.Resolver([str(root)]))
    assert g.status == "ready" and [stem(b) for b in g.bases] == ["Earring L"]


@pytest.mark.parametrize("name,out", [
    ("Earring L G9", ("earring # g9", "l")), ("AppleWatchRight", ("applewatch#", "r")), ("LeftBoot", ("#boot", "l")),
    ("Shoe_R", ("shoe_#", "r")), ("Leftover Rolls", ("leftover rolls", "")), ("Left and Right", ("# and #", "")),
    ("Bright Copyright", ("bright copyright", ""))])
def test_the_side_in_a_name(name, out):
    assert bases._sideless(name) == out


def test_a_character_that_is_only_a_shape_brings_the_figure(tmp_path):
    root = tmp_path / "lib"

    def put(rel, data):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(json.dumps(data))
    shape = {"asset_info": {"type": "preset_shape"}, "scene": {"animations": [
        {"url": "name://@selection#body_bs_Ivie:?value/value", "keys": [[0, 1]]}]}}
    (root / "Runtime").mkdir(parents=True)
    for who, folder, node in (("Genesis 9", "Genesis 9", "Genesis9"), ("Ann", "Genesis 9/Characters/V", "Genesis9")):
        put("People/%s/%s.duf" % (folder, who), {"asset_info": {"type": "character"}, "scene": {"nodes": [
            {"id": node, "url": "/data/Daz%20 3D/Genesis%209/Base/Genesis9.dsf#Genesis9".replace("%20 ", "%20"), "geometries": [{"id": "g"}]}]}})
    put("People/Genesis 9/Characters/W/Ivie/Ivie Full Apply.duf", shape)
    put("People/Genesis 9/Characters/W/Ivie/Ivie Full Remove.duf", shape)
    put("People/Genesis 9/Shapes/W/Longer Neck.duf", shape)
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root)))
    bases.store_loads(ix, [(i, bases.read_loader(p), os.path.getmtime(p)) for i, p in bases.unread(ix)])
    rows = {r.name: r for r in ix.search()}
    (g,), plain = bases.plan(ix, [rows["Ivie Full Apply"]])
    assert not plain and g.figure and [b.name for b in g.bases] == ["Genesis 9"]
    job = bases.job_set(g, g.variations)
    assert job["figure"] and not job["add"] and job["looks"][0][0]["pose"]         # only when nobody is in the scene
    # sent together with a person, it is for them
    (g,), plain = bases.plan(ix, [rows["Ann"], rows["Ivie Full Apply"]])
    assert [b.name for b in g.bases] == ["Ann"] and not plain
    # to take a shape off, or a small change for whoever is there, nobody has to come along
    assert bases.plan(ix, [rows["Ivie Full Remove"]])[0] == [] == bases.plan(ix, [rows["Longer Neck"]])[0]
    opts = bases.for_blender(ix, [rows["Ivie Full Apply"]])[rows["Ivie Full Apply"].id]
    assert opts["base_person"] and [os.path.basename(b) for b in opts["bases"]] == ["Genesis 9.duf"]
    # a skin sent along is for the same person, whatever other figure names more of its files
    skin = _mat("Face", FULL, "/data/Daz%203D/Genesis%209/Base/UV%20Sets/x.dsf#x")
    put("People/Genesis 9/Characters/W/Ivie/Ivie Skin.duf", skin)
    ix.replace_library_assets(1, scan_root(str(root)))
    bases.store_loads(ix, [(i, bases.read_loader(p), os.path.getmtime(p)) for i, p in bases.unread(ix)])
    rows = {r.name: r for r in ix.search()}
    (g,), plain = bases.plan(ix, [rows["Ivie Full Apply"], rows["Ivie Skin"]])
    assert [b.name for b in g.bases] == ["Genesis 9"] and len(g.variations) == 2 and not plain
