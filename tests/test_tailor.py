"""Changing the shape of clothing (tailor.py, tailor_parts.py, tailor_save.py, ui/tailor.py), on made-up clothing."""
import hashlib
import json
import os
import time

import numpy as np
import pytest

import tailor_fixture as fx
from assetloom import dazfile, design, tailor, tailor_parts, tailor_save
from assetloom.tailor import Shape


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("lib"))
    return root, fx.make(root)


@pytest.fixture
def lib(tmp_path, made):
    import shutil
    root = str(tmp_path / "lib")
    shutil.copytree(made[0], root)
    return root, {k: root + v[len(made[0]):] for k, v in made[1].items()}


@pytest.fixture(scope="module")
def clothes(made):
    return {k: tailor.Garment(p, [made[0]]) for k, p in made[1].items()}


def _state(root):
    return {os.path.join(d, f): hashlib.md5(open(os.path.join(d, f), "rb").read()).hexdigest() for d, _s, fs in os.walk(root) for f in fs}


def _loops(c):
    return len(tailor.chains(c, c.part == 0, np.ones(len(c.pos), bool)))


def _sound(g, b):
    """Nothing torn, no stretched texture, all of it hanging on bones, and off the skin."""
    c = b.cloth
    assert _loops(c) == _loops(g.cloth)
    assert np.isfinite(c.pos).all() and np.allclose(c.skin.sum(1), 1, atol=1e-3) and np.allclose(c.w.sum(1), 1)
    f = c.face
    assert f.max() < len(c.pos) and np.ptp(c.uv[:, :3], axis=1).max() < np.ptp(g.cloth.uv, axis=1).max() * 1.6
    assert g.figure.above(c.pos)[2].min() > .05
    # neighbours go around the same way: every inner edge is used once in each direction
    e = c.edges()[:, :2]
    _u, n = np.unique(e, axis=0, return_counts=True)
    assert n.max() == 1


def _mark(g, key, name):
    return dict(g.end(key).marks)[name]


def test_the_edges_are_found(clothes):
    assert [e.key for e in clothes["shirt"].ends] == ["sleeve l", "sleeve r", "hem"]
    assert [e.key for e in clothes["shorts"].ends] == ["leg l", "leg r", "waist"]
    assert [e.key for e in clothes["skirt"].ends] == ["hem", "waist"]
    assert clothes["shirt"].made_for == "Genesis 9" and clothes["shirt"].figure is not None
    assert 5 < clothes["shirt"].end("sleeve l").band < 12          # the cuff is a surface of its own


@pytest.mark.parametrize("item,length", [
    ("shirt", {"sleeve l": "Short", "sleeve r": "Elbow"}), ("shirt", {"hem": "Belly button"}), ("shorts", {"leg l": "Ankle", "leg r": "Knee"}),
    ("shorts", {"waist": "Low"}), ("skirt", {"hem": "Calf"}), ("skirt", {"hem": "Mid thigh", "waist": "High"})])
def test_longer_and_shorter(clothes, item, length):
    g = clothes[item]
    to = {k: _mark(g, k, v) for k, v in length.items()}
    b = tailor.build(g, Shape(length=to))
    _sound(g, b)
    for k, v in to.items():
        f, _s, _a, _r, on = tailor._measure(b, g.end(k))
        assert abs(f[on].max() - v) < 1.0


def test_very_short_shorts_get_long_legs(clothes):
    """There is hardly any leg to copy: the legs are new, of plain cloth, and the lace goes to their ends."""
    g = clothes["hotpants"]
    assert {e.key for e in g.ends} == {"leg l", "leg r", "waist"}
    b = tailor.build(g, Shape(length={"leg l": _mark(g, "leg l", "Ankle"), "leg r": _mark(g, "leg r", "Ankle")}))
    c = b.cloth
    assert c.pos[:, 1].min() < 20 and g.figure.above(c.pos)[2].min() > .05
    y = c.middle()[:, 1]
    assert (c.mat[(y < 72) & (y > 25)] == 0).all() and (c.mat[y < 20] == 1).any() and not (c.mat[y > 60] == 1).any()
    assert c.uv[c.face >= 0].min() >= 0 and c.uv[c.face >= 0].max() <= 1
    for y0 in (60, 40, 25):                                             # no holes: cloth all around, at every height
        for side in (-1, 1):
            k = (np.abs(c.pos[:, 1] - y0) < 2) & (c.pos[:, 0] * side > 0)
            p = c.pos[k] - c.pos[k].mean(0)
            a = np.sort(np.arctan2(p[:, 2], p[:, 0]))
            assert np.diff(np.append(a, a[0] + 2 * np.pi)).max() < .5
    assert b.joints.count("l_shin") == 1


def test_the_cuff_moves_along(clothes):
    g = clothes["shirt"]
    to = {"sleeve l": 27.0}
    b = tailor.build(g, Shape(length=to))
    cuffs = b.surfaces.index("Cuffs")
    left = b.cloth.middle()[b.cloth.mat == cuffs]
    left = left[left[:, 0] > 0]
    old = g.cloth.middle()[g.cloth.mat == cuffs]
    assert abs(len(left) - (old[:, 0] > 0).sum()) < 12 and left[:, 0].max() < old[:, 0].max() - 14
    # and without it the sleeve is just cut off there
    b = tailor.build(g, Shape(length=to, keep_edge=False))
    assert not (b.cloth.middle()[b.cloth.mat == cuffs][:, 0] > 0).any()


def test_long_trousers_bend_with_the_knee(clothes):
    g = clothes["shorts"]
    assert "l_shin" not in g.joints
    b = tailor.build(g, Shape(length={"leg l": _mark(g, "leg l", "Ankle"), "leg r": _mark(g, "leg r", "Ankle")}))
    c = b.cloth
    low = (c.pos[:, 1] < 35) & (c.pos[:, 0] > 0)
    assert c.skin[low][:, b.joints.index("l_shin")].mean() > .8
    fig = g.figure
    for pose in ("Walking", "Sitting"):
        body = tailor.posed(g, fig.pos, fig.skin, fig.joints, pose)
        cloth = tailor.posed(g, c.pos, c.skin, b.joints, pose)
        d = tailor.Near(body).query(cloth[c.pos[:, 1] < 70])[0]
        assert np.percentile(d, 99) < 4.5                       # it is still around the leg


def test_tighter_and_looser(clothes):
    g = clothes["shirt"]
    clear = lambda b: g.figure.above(b.cloth.pos)[2]
    old = clear(tailor.build(g, Shape()))
    low = (g.cloth.pos[:, 1] < 130) & (g.arms < .2)
    tight = tailor.build(g, Shape(fit={"chest": -1, "waist": -1, "hips": -1, "sleeves": -1}))
    loose = tailor.build(g, Shape(fit={"chest": .5, "waist": .5, "hips": .5, "sleeves": .5}))
    for b in (tight, loose):
        _sound(g, b)
    assert clear(tight)[low].mean() < old[low].mean() * .5 < old[low].mean() + 2 < clear(loose)[low].mean()
    wide = tailor.build(g, Shape(width={"hem": 6}))
    hem = g.cloth.pos[:, 1] < 92
    assert np.ptp(wide.cloth.pos[hem, 0]) > np.ptp(g.cloth.pos[hem, 0]) + 8
    assert np.allclose(wide.cloth.pos[g.cloth.pos[:, 1] > 135], g.cloth.pos[g.cloth.pos[:, 1] > 135])


def test_wide_legs_stay_two_legs(clothes, lib):
    root, items = lib
    g = clothes["shorts"]
    b = tailor.build(g, Shape(length={"leg l": 80, "leg r": 80}, width={"leg l": 9, "leg r": 9}))
    p = tailor_save.save(tailor.Garment(items["shorts"], [root]), Shape(length={"leg l": 80, "leg r": 80}, width={"leg l": 9, "leg r": 9}), "Flares")
    assert [e.key for e in tailor.Garment(p, [root]).ends] == ["leg l", "leg r", "waist"]
    assert _loops(b.cloth) == 3


def test_a_zipper_that_stands_open(clothes):
    g = clothes["shirt"]
    shut = tailor.build(g, Shape(parts=[{"kind": "zipper"}]))
    assert "Zipper Metal" in shut.surfaces and _loops(shut.cloth) == _loops(g.cloth)
    half = tailor.build(g, Shape(parts=[{"kind": "zipper", "open": .5, "wide": .5}]))
    c = half.cloth
    front = (c.pos[:, 2] > 3) & (np.abs(c.pos[:, 0]) < 3)
    assert not (front & (c.pos[:, 1] > 143)).any() and (front & (c.pos[:, 1] < 110)).any()
    assert _loops(c) == _loops(g.cloth)                         # the neck and the slit are one edge
    jacket = tailor.build(g, Shape(parts=[{"kind": "opening", "open": 1}])).cloth
    assert _loops(jacket) == _loops(g.cloth) - 1                # neck and hem are one edge now
    assert g.figure.above(jacket.pos)[2].min() > .05
    # each tooth hangs on one point of the cloth, so it is not bent
    t = shut.cloth.face[shut.cloth.mat == shut.surfaces.index("Zipper Metal")]
    assert np.ptp(shut.cloth.skin[t], axis=1).max() == 0


def test_pockets_and_cords(clothes):
    g = clothes["shirt"]
    p = tailor_parts.usual_pocket(g, "pointed")
    b = tailor.build(g, Shape(parts=[p, {"kind": "cord"}]))
    c = b.cloth
    at = c.middle()[(c.part == 1) & (c.mat == 0)]
    assert not b.notes and (at[:, 0] > 2).any() and (at[:, 0] < -2).any()
    d = tailor.Near(g.cloth.pos).query(at)[0]
    assert d.max() < 2.5 and (c.part == 2).any()
    p["at"] = [40, 60, 0]
    assert tailor.build(g, Shape(parts=[p])).notes               # not on the cloth: said, not made


def test_the_new_item_is_complete(lib):
    root, items = lib
    before = _state(root)
    g = tailor.Garment(items["shorts"], [root])
    shape = Shape(length={"leg l": 80, "leg r": 70}, parts=[{"kind": "cord", "length": 9}])
    p = tailor_save.save(g, shape, "Long Pants")
    after = _state(root)
    assert {k: v for k, v in after.items() if k in before} == before
    b = tailor.build(g, shape)
    n = tailor.Garment(p, [root])
    assert np.allclose(n.cloth.pos, b.cloth.pos, atol=1e-5)
    k = b.cloth.face >= 0
    assert np.allclose(n.cloth.uv[k], b.cloth.uv[k], atol=1e-5)
    assert np.allclose(n.cloth.skin[:, [n.joints.index(j) for j in b.joints]], b.cloth.skin, atol=1e-3)
    # the bones it lacked are there, and hang on each other as on the figure
    doc = dazfile.load_json(p)
    dsf = dazfile.load_json(n.dsf_path)
    ups = {x["id"]: x.get("parent") for x in dsf["node_library"]}
    assert ups["l_shin"] == "#l_thigh"
    ids = {x["id"] for x in doc["scene"]["nodes"]}
    assert all(x.get("parent", "#Genesis9").lstrip("#") in ids for x in doc["scene"]["nodes"][1:])
    # DAZ Studio refuses a mesh with an empty list in its regions
    region = dsf["geometry_library"][0]["root_region"]
    assert "map" not in region and region["children"][0]["map"]["count"] == len(region["children"][0]["map"]["values"]) > 0
    # its morph was carried over and names the new file
    m = dazfile.load_json(os.path.join(os.path.dirname(n.dsf_path), "Morphs", "Loom", "Base", "Puffy.dsf"))["modifier_library"][0]
    assert m["morph"]["vertex_count"] == len(b.cloth.pos) and "/AssetLoom/" in m["parent"] and "/AssetLoom/" in m["formulas"][0]["output"]
    assert {v[0] for v in m["morph"]["deltas"]["values"]} >= set(np.flatnonzero(b.cloth.pos[:, 1] > 70).tolist())
    # designs can be put on it, and it can be opened again
    w = design.Work(p, [root])
    assert {"Cloth", "Cord"} <= set(w.surfaces) and not w.mesh.flat
    item, again, name = tailor_save.original(p)
    assert os.path.samefile(item, items["shorts"]) and again.to_dict() == json.loads(json.dumps(shape.to_dict())) and name == "Long Pants"
    assert tailor_save.free_name(items["shorts"], "Long Pants") == "Long Pants 2"
    with pytest.raises(design.CantDo):
        tailor_save.save(g, shape, "Long Pants")
    assert _state(root) == after


def test_nothing_is_left_when_saving_fails(lib, monkeypatch):
    root, items = lib
    before = _state(root)
    g = tailor.Garment(items["shirt"], [root])
    monkeypatch.setattr(tailor_save, "picture", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        tailor_save.save(g, Shape(length={"hem": 100}), "Broken")
    assert _state(root) == before and not os.path.exists(os.path.join(root, "data", "AssetLoom"))


def _until(app, ok, seconds=40):
    end = time.time() + seconds
    while not ok():
        app.processEvents()
        time.sleep(.005)
        assert time.time() < end, "took too long"


def test_pages_and_the_users_own_list(lib, monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import backup, config
    from assetloom.scanner import scan_root
    from assetloom.ui import main_window as M, studio
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    monkeypatch.setattr(studio, "MANY", 1)
    root, items = lib
    w = M.MainWindow()
    w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
    w.refresh()
    w.show()
    w.show_page(4)
    p = w.tailor
    ready = lambda: _until(app, lambda: not p.note.text().startswith("Looking"))
    names = lambda: [w.index.get(i).name for i in p._ids if w.index.get(i).primary_path.startswith(root)]
    ready()
    all_of = names()
    assert len(all_of) == 4 and len(p._rows) == 1 and not p.prev.isEnabled() and p.page_no.maximum() == len(p._ids)
    # the last page, by its number and by the buttons
    p.page_no.setValue(len(p._ids))
    ready()
    assert p._rows[0].id == p._ids[-1] and not p.next.isEnabled()
    p.prev.click()
    ready()
    assert p._rows[0].id == p._ids[-2] and p.list.count() == 1 and "of" in p.note.text()
    # out of the list with a click, and out of a search too; the file stays
    monkeypatch.setattr(studio, "MANY", 1000)
    p.edit("remove")
    ready()
    at = next(i for i, r in enumerate(p._rows) if r.primary_path == items["shirt"])
    p._toggle(p.list.item(at))
    assert p.list.item(at).text().startswith("\u2715") and os.path.exists(items["shirt"])
    p.edit("")
    ready()
    assert sorted(names() + ["Loom Shirt"]) == sorted(all_of)
    p.find.setText("loom shirt")
    p.fill()
    ready()
    assert not names()
    p.find.clear()
    # the other list is not changed by it
    shirt = next(r for r in w.index.search() if r.primary_path == items["shirt"])
    assert not w.tailor.holds(shirt) and w.studio.holds(shirt)
    state = backup.snapshot(w.index)                            # and a backup knows it
    w.index.set_listed([shirt.id], "in_tailor", True)
    backup.restore(w.index, state, replace=True)
    assert w.index.listed("in_tailor") == {shirt.id: False} and not w.index.listed("in_design")
    # it is the first of what can be put in, and a second click takes that back
    p.edit("add")
    ready()
    assert p._rows[0].id == shirt.id
    p._toggle(p.list.item(0))
    assert w.tailor.holds(shirt)
    p._toggle(p.list.item(0))
    assert not w.tailor.holds(shirt)
    p._toggle(p.list.item(0))
    p.edit("")
    ready()
    assert sorted(names()) == sorted(all_of)
    # from the menu, with undo
    p.find.setText("x")
    p.find.clear()                                              # its search is still waiting: it must not take the link away
    p.put_in([shirt], False)
    ready()
    end = time.time() + .5
    _until(app, lambda: time.time() > end)
    ready()
    assert "Undo" in p.note.text() and "Loom Shirt" not in names()
    p._undo()
    ready()
    assert "Loom Shirt" in names()
    # what does not belong in the list can be put in, and is opened then
    from types import SimpleNamespace
    odd = SimpleNamespace(id=shirt.id, type="daz", subtype="Prop", name="x", dir=shirt.dir, primary_path=shirt.primary_path, meta={})
    assert studio.addable(odd) and p.openable(odd) and not p.usual(odd)
    w.index.set_listed([shirt.id], "in_tailor", False)
    assert not p.openable(odd)
    w.index.set_listed([shirt.id], "in_tailor", True)
    w.close()


def test_what_the_list_offers():
    """Makeup, jewelry, bags and shoes come as clothing too, but have nothing to make longer or tighter."""
    from types import SimpleNamespace as R
    from assetloom.ui.tailor import worth_offering
    ok = lambda path, kind="Wardrobe", **meta: worth_offering(R(primary_path="People/Genesis 9/" + path + ".duf", subtype=kind, meta=meta))
    for p in ("Clothing/A/Lyndara Outfit/Lyndara Skirt", "Clothing/A/Boots/Boot Socks", "Clothing/A/HTDO Dress with Belt", "Clothing/A/UN-Hoodie Fm",
              "Clothing/A/ShortTshirt/G9", "Clothing/A/Paula !Set", "Clothing/A/LLFO All Outfit With Collar", "Clothing/A/G1CsJTShirt", "Accessories/A/Knee Socks", "Clothing/A/Bra/Push-Up 01 Gothic Blood Red"):
        assert ok(p), p
    for p in ("DragiHadzitosic/Basic Porn Makeup/Basic Porn Makeup 01", "Clothing/A/Penny Outfit/Earring R G9", "Clothing/A/Lyndara Dress/Lyndara Crossbody Bag",
              "Clothing/A/Pure Class Outfit/Pure Class Bangles L", "Clothing/A/Estelle Boots/Estelle G9", "Clothing/A/HL Sneakers/Mule Right",
              "Clothing/A/G1CsJBoots", "Clothing/A/CsJEarrings"):
        assert not ok(p), p
    assert not ok("Accessories/A/Splash 2") and not ok("Clothing/A/Celine", category="Wardrobe/Footwear") and ok("Clothing/A/Celine", category="Wardrobe/Outerwear")


def test_the_window(lib, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.scanner import scan_root
    from assetloom.ui import main_window as M
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    root, _items = lib
    w = M.MainWindow()
    w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
    w.refresh()
    w.show_page(4)
    # the tests share one database, so clothing of other tests can be in the list too
    ours = lambda: [r for r in w.index.search() if r.primary_path.startswith(root)]
    _until(app, lambda: sum(r.primary_path.startswith(root) for r in getattr(w.tailor, "_rows", [])) == 4)
    row = next(r for r in ours() if r.name == "Loom Shirt")
    assert M.can_tailor(row)
    w.open_tailor(row)
    d = w.tailor.dlg
    idle = lambda: not d.busy and not d._running and not d._want and d.built is not None
    _until(app, idle)
    assert set(d.view.rings) == {"sleeve l", "sleeve r", "hem"} and not d.unsaved() and not d.reset.isEnabled()
    d._pulled("sleeve l", 27.0)                                 # both sleeves follow
    d._settle()
    d.add_part("zipper")
    _until(app, idle)
    assert d.shape.length == {"sleeve l": 27.0, "sleeve r": pytest.approx(27.0, abs=1)} and "Zipper Metal" in d.built.surfaces
    assert w.busy_with().startswith("clothing")                 # no restart now
    d.undo()
    assert not d.shape.parts and d.shape.length
    d.redo()
    _until(app, idle)
    d.use_tool("pull")                                          # by hand, on what is shown
    i = int(np.argmax(d.view.cloth.pos[:, 2]))
    d.view.done_by_hand.emit({"tool": "pull", "point": i, "path": [], "by": np.array([0, 0, 3.0])})
    assert d.shape.pulls[0]["by"] == pytest.approx([0, 0, 3])
    _until(app, idle)
    assert d.view.cloth.pos[:, 2].max() > d.g.cloth.pos[:, 2].max() + 2
    d.undo()
    assert not d.shape.pulls
    d.poses.setCurrentText("Sitting")
    f = os.path.join(root, "People", "Genesis 9", "Poses", "High.duf")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    json.dump({"scene": {"animations": [{"url": "name://@selection/l_upperarm:?rotation/z/value", "keys": [[0, 70]]}]}}, open(f, "w"))
    d.poses.take(f)                                             # any pose of the library, and it is in the list from then on
    _until(app, lambda: d.poses.currentText() == "High" and idle())
    assert d.poses.pose.path == f and d.settings["tailor_poses"]["Genesis 9"] == [f] and not d.view.rings
    n = d.poses.findText("Another pose from my library")
    d.poses.setCurrentIndex(n)                                  # there is none to stand in: said, and the pose stays
    _until(app, lambda: d.poses._task is None)
    assert d.poses.currentText() == "High" and "No pose" in d.status.text()
    d.poses.setCurrentText("As it is")
    d.name.setText("Zip Tee")
    sent = []
    monkeypatch.setattr(w, "send_rows", lambda rows, host, wearer="": sent.append((rows[0].name, host)))
    d.save("daz")
    _until(app, lambda: sent)
    assert [(n.lower(), h) for n, h in sent] == [("zip tee", "daz")]
    _until(app, lambda: not d.busy)
    assert not d.unsaved()
    new = next(r for r in ours() if r.name.lower() == "zip tee")
    w.open_tailor(new)                                          # goes on with it
    d = w.tailor.dlg
    _until(app, idle)
    assert d.shape.parts[0]["kind"] == "zipper" and d.g.item_path == row.primary_path
    w.close()


def test_the_nearest_points_are_the_nearest():
    """Also for points far from all others, such as long hair beside a body."""
    rng = np.random.default_rng(4)
    pts = rng.random((3000, 3)) * 5
    near = tailor.Near(pts, .8)
    q = rng.random((1500, 3)) * 5
    d, i = near.query(q, 5)
    all_of = np.linalg.norm(q[:, None] - pts[None], axis=2)
    assert np.allclose(d, np.sort(all_of, axis=1)[:, :5]) and np.allclose(np.take_along_axis(all_of, i, 1), d)
    q = rng.random((60, 3)) * 90 - 20                       # far away, points close together count as one
    d, i = near.query(q, 1)
    all_of = np.linalg.norm(q[:, None] - pts[None], axis=2)
    assert np.isfinite(d).all() and (d[:, 0] <= all_of.min(1) * 1.2 + 1e-9).all()
