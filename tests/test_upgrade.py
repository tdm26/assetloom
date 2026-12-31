"""Items for another Genesis model (upgrade*.py, ui/upgrade.py), on a small made-up library with two figures."""
import json
import os
import subprocess
import sys
import time
from urllib.parse import unquote

import numpy as np
import pytest

import tailor_fixture as T
import upgrade_fixture as F
from assetloom import dazfile, upgrade, upgrade_item, upgrade_pose, upgrade_save, upgrade_shape

G8, G9 = "Genesis 8 Female", "Genesis 9"
G9_SHIRT = "People/Genesis 9/Clothing/Loom/Loom Shirt/Loom Shirt.duf"


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    """Not changed by the tests, except for what they add."""
    root = tmp_path_factory.mktemp("lib")
    F.figures(root)
    T.make(root, ("shirt",))
    F.figures(root)                                     # make() writes the first figure again
    upgrade._BODIES.clear(), upgrade._WAYS.clear(), upgrade_item._HAVE.clear(), upgrade_shape._LISTS.clear()
    yield str(root)
    upgrade._BODIES.clear(), upgrade._WAYS.clear(), upgrade_item._HAVE.clear(), upgrade_shape._LISTS.clear()


@pytest.mark.parametrize("order", ["XYZ", "YZX", "ZXY", "XZY", "YXZ", "ZYX"])
def test_turns_and_angles_are_each_others_opposite(order):
    a = np.array([20.0, -35.0, 50.0])
    assert np.allclose(upgrade.angles(upgrade.turn(a, order), order), a)
    # the first letter is applied first
    want = np.eye(3)
    for k in order:
        want = upgrade.turn([a["XYZ".index(k)] if x == k else 0 for x in "XYZ"]) @ want
    assert np.allclose(upgrade.turn(a, order), want)


def test_the_second_figure_stands_like_the_first(lib):
    b = upgrade.body(G8, [lib])
    assert np.abs(b.posed - b.hub).max() < 1.0          # the clone files bring its arms down


def test_a_shirt_fits_the_other_figure_and_nothing_else_changes(lib):
    item = os.path.join(lib, G9_SHIRT)
    old = F.before(lib)
    p = upgrade_item.look(item, [lib])
    assert (p.kind, p.source, p.targets) == ("wear", G9, [G8])
    path, _notes = upgrade_item.make(item, G8, [lib])
    assert os.path.relpath(path, lib).replace(os.sep, "/") == "People/Genesis 8 Female/Clothing/Loom/Loom Shirt/Upgraded/Loom Shirt for Genesis 8 Female.duf"
    now = F.before(lib)
    assert all(now[k] == v for k, v in old.items())
    doc = dazfile.load_json(path)
    piece = upgrade_save.pieces(doc, [lib])[0]
    v = np.array(piece.geo["vertices"]["values"], float)
    first = upgrade_save.pieces(dazfile.load_json(item), [lib])[0]
    a, b = upgrade.body(G9, [lib]), upgrade.body(G8, [lib])
    was = upgrade._above(a, np.array(first.geo["vertices"]["values"], float))
    up = upgrade._above(b, v)
    assert (up > 0).mean() > .99                        # outside of the body
    assert abs(np.median(up) - np.median(was)) < .5     # and as far away as before
    # on the raised arms, not where the arms of the first figure are
    hand = np.array([c["value"] for c in b.nodes["lHand"]["center_point"]])
    assert np.linalg.norm(v - hand, axis=1).min() < 7
    lib_nodes = piece.dsf["node_library"]
    assert {"lShldrBend", "lForearmBend", "chestLower"} <= {n["id"] for n in lib_nodes}
    assert not any(str(n["id"]).startswith("l_") for n in lib_nodes)
    assert upgrade_item._made_for(piece) == G8
    assert upgrade_item.look(path, [lib]).kind == "" and "made this one for" in upgrade_item.look(path, [lib]).text
    assert upgrade_item.make(item, G8, [lib])[0] == path        # a second time gives the same one


def test_a_pose_there_and_back(lib):
    turns = {"l_upperarm": (0, 0, 35), "r_upperarm": (0, 0, -10), "r_forearm": (0, 0, 30), "l_thigh": (-40, 0, 5), "head": (10, 20, 0)}
    item = F.pose(lib, G9, turns)
    assert upgrade_item.look(item, [lib]).kind == "pose"
    path, _n = upgrade_item.make(item, G8, [lib])
    a, b = upgrade.body(G9, [lib]), upgrade.body(G8, [lib])
    one, _h = _stand(a, item)
    two, _h = _stand(b, path)
    names = upgrade.way(G9, G8, [lib]).names
    for bone in ("l_upperarm", "l_forearm", "r_forearm", "l_thigh", "l_shin", "head"):
        way = lambda f, m, x: (lambda s, e: (m[:3, :3] @ (e - s)) / np.linalg.norm(e - s))(upgrade.vec(f.nodes[x], "center_point"), upgrade.vec(f.nodes[x], "end_point"))
        cos = way(a, one[bone], bone) @ way(b, two[names[bone]], names[bone])
        assert cos > np.cos(np.radians(3)), bone


def _stand(body, path):
    """(the matrix of each bone in a pose file, how far the figure is moved)"""
    turns = {}
    for k in dazfile.load_json(path)["scene"]["animations"]:
        s = upgrade_pose.split(k["url"])
        if s and s[0] and not s[1] and "rotation" in s[2]:
            turns.setdefault(s[0], [0, 0, 0])["xyz".index(s[2].split("/")[1])] = k["keys"][0][1]
    out = {}
    for b, n in body.nodes.items():                     # parents come first
        m = upgrade.about(upgrade.turn(turns.get(b, (0, 0, 0)), n.get("rotation_order", "XYZ")), upgrade.vec(n, "center_point"))
        out[b] = out.get(body.up.get(b), np.eye(4)) @ m
    return out, None


def test_the_file_is_in_the_order_daz_studio_reads_it(lib):
    """Its points before what counts on them, the mesh before the bones and the weights: it drops a mesh that comes otherwise."""
    path, _n = upgrade_item.make(os.path.join(lib, G9_SHIRT), G8, [lib])
    d = upgrade_save.pieces(dazfile.load_json(path), [lib])[0].dsf
    top, geo = list(d), list(d["geometry_library"][0])
    assert top.index("geometry_library") < top.index("node_library") < top.index("modifier_library")
    assert geo.index("vertices") < min(geo.index(k) for k in ("polygon_groups", "polylist", "root_region"))


def test_strands_without_weights_stay_without(lib):
    item = os.path.join(lib, G9_SHIRT)
    p = upgrade_save.pieces(dazfile.load_json(item), [lib])[0]
    next(m for m in p.dsf["modifier_library"] if m.get("skin"))["skin"]["joints"] = []
    go, w = upgrade.way(G9, G8, [lib]), upgrade.read_worn(p.dsf, p.geo)
    d = upgrade_save.fitted_file(p, upgrade.fit(w, go), w, go.b, {}, "/data/x.dsf")
    assert next(m for m in d["modifier_library"] if m.get("skin"))["skin"]["joints"] == []


def test_one_of_an_older_assetloom_is_made_again(lib, monkeypatch):
    item = os.path.join(lib, G9_SHIRT)
    path, _n = upgrade_item.make(item, G8, [lib])
    old = open(path, "rb").read()
    monkeypatch.setattr(upgrade_save, "VERSION", upgrade_save.VERSION + 1)
    monkeypatch.setattr(upgrade_save, "wear", lambda *a, **k: (_ for _ in ()).throw(upgrade.CantDo("no")))
    with pytest.raises(upgrade.CantDo):
        upgrade_item.make(item, G8, [lib])
    assert open(path, "rb").read() == old               # it stays when the new one can't be made
    monkeypatch.undo()
    monkeypatch.setattr(upgrade_save, "VERSION", upgrade_save.VERSION + 1)
    again, _n = upgrade_item.make(item, G8, [lib])
    assert again == path and open(path, "rb").read() != old and not os.path.exists(path + ".old")
    assert upgrade_item.recipe_of(path)["version"] == upgrade_save.VERSION


def test_a_ball_is_found_from_its_points():
    rng = np.random.default_rng(1)
    v = rng.normal(size=(400, 3))
    v = v / np.linalg.norm(v, axis=1, keepdims=True) * 1.8 + [3, 168, 6]
    v[:20] += [0, 0, .5]                                # a cornea
    m, r = upgrade_shape._ball(v)
    assert np.allclose(m, [3, 168, 6], atol=.05) and abs(r - 1.8) < .05


def test_the_ball_goes_behind_the_lids():
    from assetloom import upgrade_shape as S
    a = np.linspace(0, 2 * np.pi, 26, endpoint=False)
    lids = np.c_[1.5 * np.cos(a), np.sin(a), np.zeros(26)]
    lids[:, 2] = np.sqrt(1.8 ** 2 - (lids ** 2).sum(1))
    m, r = S._behind(lids * .95 + [3, 160, 5], lids, np.zeros(3), 1.75, np.array([3.05, 160, 5.6]), 1.25)
    gap = np.linalg.norm(lids * .95 + [3, 160, 5] - m, axis=1) - r
    assert abs(r - 1.75 * .95) < .2 and np.abs(gap - .05).max() < .05


def test_settings_among_the_animations_count():
    from assetloom import upgrade_eyes, upgrade_skin
    key = "Genesis9Eyes#materials/Eye%20Left:?"
    more = key + "extra/studio_material_channels/channels/Translucency%20Color/image"
    doc = {"image_library": [{"id": "Eye Color", "map": [{"url": "/a.jpg"}]}], "scene": {
        "materials": [{"groups": ["Eye Left"], "diffuse": {"channel": {"id": "diffuse", "value": [.7, .7, .7]}}}],
        "animations": [{"url": key + "diffuse/value", "keys": [[0, [1, 1, 1]]]}, {"url": key + "diffuse/image", "keys": [[0, "#Eye%20Color"]]},
                       {"url": key + "diffuse/image_file", "keys": [[0, None]]}, {"url": more, "keys": [[0, "#Eye%20Color"]]}]}}
    got = upgrade_skin.settled(doc)
    m = got["scene"]["materials"][0]
    assert m["diffuse"]["channel"] == {"id": "diffuse", "value": [.7, .7, .7], "current_value": [1, 1, 1], "image": "#Eye%20Color"}
    assert dict(upgrade_skin.channels(m))["Translucency Color"]["image"] == "#Eye%20Color"
    assert "image" not in doc["scene"]["materials"][0]["diffuse"]["channel"]
    # the new picture takes the place of the old one in both
    assert upgrade_eyes._paint(got["scene"], "/new.jpg", [1, .9, .8]) == 2
    keys = {a["url"][len(key):]: a["keys"][0][1] for a in got["scene"]["animations"]}
    assert keys == {"diffuse/value": [1, .9, .8], "diffuse/image_file": "/new.jpg", more[len(key):] + "_file": "/new.jpg"}


def test_eyebrows_come_along_as_an_item_of_their_own(lib):
    from assetloom import upgrade_eyes
    brows = lambda file: {"scene": {"extra": [{"settings": {"PostLoadAddons": {"type": "settings", "value": {
        "Follower/Attachment/Head/Forehead/Eyebrows": {"type": "settings", "value": {"AssetName": "x", "AssetFile": file}}}}}}]}}
    doc, new = brows(G9_SHIRT.replace(os.sep, "/")), brows("/other.duf")
    go = upgrade.way(G9, G8, [lib])
    up = np.zeros_like(go.b.pos) + [0, -11, 0]
    with upgrade_save.Writer() as w:
        assert upgrade_eyes.brows(doc, new, go, upgrade_item.make, w, ("AssetLoom Ann", "Ann", up)) == ""
    s, _m = upgrade_eyes.addon(new, "eyebrows")
    assert s["AssetFile"].endswith("for Genesis 8 Female.duf") and os.path.isfile(lib + s["AssetFile"])
    # and go where the face goes
    url = next(n["url"] for n in dazfile.load_json(lib + s["AssetFile"])["scene"]["nodes"] if n.get("geometries"))
    f = os.path.join(lib + os.path.dirname(unquote(url).partition("#")[0]), "Morphs", "AssetLoom", "Upgrades", "Ann.dsf")
    m = dazfile.load_json(f)["modifier_library"][0]
    assert m["id"] == "AssetLoom Ann" and np.allclose(np.array(m["morph"]["deltas"]["values"])[:, 1:], [0, -11, 0])
    assert "not found" in upgrade_eyes.brows(brows("/gone.duf"), new, go, upgrade_item.make)


def test_layers_of_a_picture(tmp_path):
    """DAZ Studio writes black as the color of a layer that has no tint, and a layer of one color has no file."""
    from PIL import Image
    from assetloom import upgrade_skin
    im = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    im.putpixel((1, 1), (90, 60, 30, 255))
    im.save(tmp_path / "iris.png")
    doc = {"image_library": [{"id": "Eye", "map_size": [4, 4], "map": [
        {"label": "Base", "color": [1, 1, 1]}, {"url": "/iris.png", "color": [0, 0, 0], "transparency": 1}]}]}
    pics = upgrade_skin.Pictures(doc, [str(tmp_path)])
    got = pics.open(pics.of({"image": "#Eye"})).convert("RGB")
    assert got.getpixel((1, 1)) == (90, 60, 30) and got.getpixel((3, 0)) == (255, 255, 255)


def test_things_that_need_no_upgrade_say_why(lib):
    p = upgrade_item.look(os.path.join(lib, "People", "nothing.duf"), [lib])
    assert not p.kind and p.text
    free = T._write(lib, "/Props/Box.duf", {"asset_info": {"type": "prop"}, "scene": {"nodes": [{"id": "Box", "url": "/data/x.dsf#Box"}]}})
    p = upgrade_item.look(free, [lib])
    assert not p.kind and p.text


def test_a_model_that_is_not_installed_is_named(lib):
    item = F.pose(lib, "Genesis 3 Male", {"lShldrBend": (0, 0, 20)})
    p = upgrade_item.look(item, [lib])
    assert not p.kind and "Genesis 3 Male" in p.text


def test_the_helper_answers_in_lines(lib, tmp_path):
    item = os.path.join(lib, G9_SHIRT)
    jobs = [{"do": "look", "n": 0, "item": item, "roots": [lib], "picture": ""},
            {"do": "make", "n": 0, "item": item, "to": G8, "roots": [lib], "picture": ""}]
    p = subprocess.Popen([sys.executable, "-m", "assetloom.upgrade_item"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p.stdin.write("".join(json.dumps(j) + "\n" for j in jobs))
    p.stdin.flush()                                     # closing it means that the window is gone
    said = []
    for line in p.stdout:
        said.append(json.loads(line))
        if "done" in said[-1] or "failed" in said[-1]:
            break
    p.stdin.close()
    assert p.wait(30) == 0
    p.stdout.close()
    assert next(d["plan"] for d in said if "plan" in d)["targets"] == [G8]
    assert os.path.isfile(next(d["done"] for d in said if "done" in d))


# ------------------------------------------------------------------ the tab
@pytest.fixture
def win(tmp_path, monkeypatch):
    lib = str(tmp_path / "library")
    F.figures(lib)
    T.make(lib, ("shirt", "shorts"))
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.scanner import scan_root
    from assetloom.ui import main_window as M
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    w = M.MainWindow()
    w.index.replace_library_assets(w.index.add_library(lib), scan_root(lib))
    w.refresh()
    yield app, w
    w.close()


def _until(app, f, s=90):
    end = time.time() + s
    while not f():
        assert time.time() < end, "timed out"
        app.processEvents()
        time.sleep(.01)


def test_the_tab_from_the_list_to_the_new_item(win, tmp_path, monkeypatch):
    app, w = win
    w.show_page(5)
    page, lib = w.upgrade, os.path.normpath(str(tmp_path / "library"))
    mine = lambda: [r for r in page._rows if r.primary_path.startswith(lib)]       # other tests leave items of their own
    _until(app, lambda: len(mine()) == 2)
    sent = []
    monkeypatch.setattr(w, "send_rows", lambda rows, host: sent.append((rows, host)))
    row = next(r for r in mine() if r.name.startswith("Loom Shirt"))
    page.start(row)
    d = page.dlg
    _until(app, lambda: d.plans and d.to.count())
    assert [d.to.itemText(i) for i in range(d.to.count())] == [G8]
    d.start(True)
    _until(app, lambda: d.found and sent)
    new, host = sent[0][0][0], sent[0][1]
    assert host == "daz" and new.name.lower().endswith("for genesis 8 female")
    assert new.meta.get("figure") == G8
    assert not page.openable(new)
    d.helper.close()


def _sword(lib, name, at, bone="lHand"):
    """A thing that hangs on a bone and says nowhere for which figure it is."""
    mesh = {"file_version": "0.6.0.0", "geometry_library": [{"id": "g", "vertices": {"count": 3, "values": [[0, 0, 0], [0, 1, 0], [0, 0, 1]]},
            "polylist": {"count": 1, "values": [[0, 0, 0, 1, 2]]}}], "node_library": [{"id": "Sword", "name": "Sword", "type": "node"}]}
    doc = {"file_version": "0.6.0.0", "asset_info": {"type": "wearable"}, "scene": {"nodes": [{
        "id": "Sword", "url": "/data/Loom/Sword/Sword.dsf#Sword", "name": "Sword", "parent": "name://@selection/%s:" % bone,
        "geometries": [{"id": "g-1", "url": "/data/Loom/Sword/Sword.dsf#g"}],
        "translation": [{"id": k, "current_value": float(v)} for k, v in zip("xyz", at)]}]}}
    for rel, d in (("data/Loom/Sword/Sword.dsf", mesh), ("Props/Loom/%s.duf" % name, doc)):
        p = os.path.join(lib, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f)
    return p


def test_a_sword_that_does_not_say_its_figure(lib):
    hand = [c["value"] for c in upgrade.body(G8, [lib]).nodes["lHand"]["center_point"]]
    for name in ("Sword G8F", "Sword"):                 # the name says it, or the hand it lies in
        item = _sword(lib, name, hand)
        assert (upgrade_item.look(item, [lib]).kind, upgrade_item.look(item, [lib]).source) == ("wear", G8)
        new = dazfile.load_json(upgrade_item.make(item, G9, [lib])[0])
        assert new["scene"]["nodes"][0]["parent"] == "name://@selection/l_hand:"
    assert upgrade_item.look(_sword(lib, "Far Sword", [300, 0, 300]), [lib]).kind == ""      # in no hand: no guess
    assert upgrade_item.look(_sword(lib, "Odd Sword", hand, "tail"), [lib]).kind == ""


def test_the_figure_in_a_name():
    said = lambda p: upgrade_item._said(p, [])
    assert said("C:\\Props\\G8M\\Food\\Pie G8F.duf") == G8 and said("/Props/G8M/Food/Pie.duf") == "Genesis 8 Male"
    assert said("/Props/Bow G8.1F.duf") == "Genesis 8.1 Female" and said("/Props/Bow Genesis 9.duf") == G9
    assert said("/Props/G9 and G8F/Bow.duf") == said("/Props/G8/Bow.duf") == said("/Props/Bag8f.duf") == ""


def _preset(lib, rel, kind, scene):
    p = os.path.join(lib, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"file_version": "0.6.0.0", "asset_info": {"type": kind}, "scene": scene}, f)
    return p


def _surfaces(figure, group, *parts):
    """A skin of one file with the settings among the "animations", as DAZ Studio saves it; with other parts of the figure in it."""
    nodes, mats, keys = [], [], []
    for n, g in ((figure, group), *parts):
        nodes.append({"id": n, "url": "name://@selection/%s:" % n, "geometries": [{"id": n + "-1", "url": "name://@selection#geometries/%s:" % n}]})
        mats.append({"id": g, "geometry": "#%s-1" % n, "groups": [g], "diffuse": {"channel": {"id": "diffuse"}}})
        keys += [{"url": "%s#materials/%s:?uv_set" % (n, g), "keys": [[0, "x"]]},
                 {"url": "%s#materials/%s:?diffuse/value" % (n, g), "keys": [[0, [1, 0, 0]]]}]
    return {"nodes": nodes, "materials": mats, "animations": keys}


def test_a_skin_in_one_file_with_the_eyes(lib):
    group = upgrade.body(G9, [lib]).geo["polygon_material_groups"]["values"][0]
    p = _preset(lib, "People/Genesis 9/Characters/Loom/All.duf", "preset_hierarchical_material",
                _surfaces("Genesis9", group, ("Genesis9Eyes", "Eye Left")))
    doc = upgrade_item.own_skin(dazfile.load_json(p))
    assert [m["groups"] for m in doc["scene"]["materials"]] == [[group]] and doc["apart"] == ["Eyes"]
    assert all("Genesis9#" in a["url"] for a in doc["scene"]["animations"]) and len(doc["scene"]["animations"]) == 2
    assert (upgrade_item.look(p, [lib]).kind, upgrade_item.look(p, [lib]).source) == ("skin", G9)
    eyes = _preset(lib, "People/Genesis 9/Characters/Loom/Eyes.duf", "preset_hierarchical_material", _surfaces("Genesis9Eyes", "Eye Left"))
    assert upgrade_item.look(eyes, [lib]).kind == "" and "wears" in upgrade_item.look(eyes, [lib]).text


def test_a_style_is_no_expression(lib):
    group = upgrade.body(G9, [lib]).geo["polygon_material_groups"]["values"][0]
    keys = {"materials": [{"id": group, "groups": [group]}], "animations": [
        {"url": "name://@selection#materials/%s:?uv_set" % group, "keys": [[0, "x"]]},
        {"url": "name://@selection#materials/%s:?diffuse/value" % group, "keys": [[0, .5]]}]}
    look = lambda rel, kind="preset_material": upgrade_item.look(_preset(lib, rel, kind, keys), [lib])
    assert look("People/Genesis 9 Toon/Materials/Loom/Blush.duf").kind == "skin"        # the same body
    assert look("People/Genesis 9/Clothing/Loom/Red.duf").kind == ""
    assert look("Props/Loom/Red.duf").kind == ""
    keys.pop("materials")
    assert look("People/Genesis 9/Materials/Loom/Scar.duf", "preset_layered_image").kind == ""


def test_a_second_skin_is_not_changed(lib):
    item = _sword(lib, "Tattoo G8F", [0, 0, 0])
    mesh = os.path.join(lib, "data", "Loom", "Sword", "Sword.dsf")
    d = json.load(open(mesh, encoding="utf-8"))
    d["geometry_library"][0]["vertices"] = {"count": 0, "values": []}
    json.dump(d, open(mesh, "w", encoding="utf-8"))
    p = upgrade_item.look(item, [lib])
    assert p.kind == "" and "second skin" in p.text
