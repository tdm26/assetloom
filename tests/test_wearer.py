"""The model the clothes are tried on (wearer.py), and how cloth is kept off its skin and shaped by hand (tailor_fix.py)."""
import os

import numpy as np
import pytest

import tailor_fixture as fx
from assetloom import config, cover, dazfile, design, meshview, stance, tailor, tailor_fix, tailor_save, upgrade, wearer
from assetloom.tailor import Shape


def test_full_body_palace_morph_dials_are_not_filtered_but_anatomical_dials_are():
    assert not wearer.DIAL_BARE.search("Platinum Palace_G9 Body Shape")
    assert not wearer.DIAL_BARE.search("Golden Palace Full Body")
    assert wearer.DIAL_BARE.search("Genital Shape")
    assert wearer.BARE.search("Platinum Palace_G9")  # add-on meshes remain excluded


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("lib"))
    items = fx.make(root)
    fx._write(root, "/People/Genesis 9/Characters/Loom.duf", {"asset_info": {"type": "character"}, "scene": {
        "nodes": [{"id": "Genesis9", "url": "/data/DAZ%203D/Genesis%209/Base/Genesis9.dsf#Genesis9", "name": "Genesis9", "label": "Loom",
                   "geometries": [{"id": "g9-1", "url": "/data/DAZ%203D/Genesis%209/Base/Genesis9.dsf#g9"}]}],
        "materials": [{"id": "Skin-1", "geometry": "#g9-1", "groups": ["Body"],
                       "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": [.8, .6, .5], "current_value": [.8, .6, .5]}}}]}})
    return root, items, os.path.join(root, "People", "Genesis 9", "Characters", "Loom.duf")


@pytest.fixture(scope="module")
def shirt(made):
    return tailor.Garment(made[1]["shirt"], [made[0]])


def _above(g, pos):
    return g.figure.above(pos)[2]


def _pushed_in(g):
    """The shirt with a dent at the chest, where the body comes through."""
    c = g.cloth.copy()
    k = (np.abs(c.pos[:, 1] - 122) < 7) & (c.pos[:, 2] > 3) & (np.abs(c.pos[:, 0]) < 8)
    c.pos[k, 2] -= 2.5
    assert k.sum() > 20 and (_above(g, c.pos[k]) < 0).any()
    return c, k


def test_the_body_does_not_come_through(shirt):
    c, k = _pushed_in(shirt)
    skin = shirt.figure.as_skin()
    b = tailor_fix.Bound(c.pos, c.tris()[0], skin)
    assert len(tailor_fix.poking(c.pos, b, skin))
    p, by = tailor_fix.lift(c.pos, b, skin)
    assert not len(tailor_fix.poking(p, b, skin)) and _above(shirt, p[k]).min() > .05
    assert by[c.pos[:, 1] < 100].max() < .01                    # cloth that is fine stays where it is
    # the other way around, for the Design tab: the cloth stays and the skin goes in
    deep = tailor_fix.under(c.pos, c.tris()[0], skin)
    small = tailor_fix.Skin(skin.pos - skin.normal * deep[:, None], skin.tri)
    assert not (tailor_fix.poking(c.pos, b, small) > .05).any()


def test_it_goes_with_every_shape_and_pose(shirt, made):
    fig = shirt.figure
    big = fig.pos + fig.normal * (3 * np.exp(-((fig.pos[:, 1] - 122) / 9) ** 2))[:, None] * (fig.pos[:, 2] > 2)[:, None]
    w = wearer.Wearer("Loom", "Genesis 9", big, {}, [])
    for pose in ("As it is", "Arms up", "Walking"):
        now = tailor_fix.Worn(shirt, shirt.cloth, shirt.joints, w, pose)
        assert now.pos.shape == shirt.cloth.pos.shape and np.isfinite(now.pos).all()
        skin = tailor_fix.Skin(now.body, fig.tri)
        b = tailor_fix.Bound(shirt.cloth.pos, shirt.cloth.tris()[0], fig.as_skin())
        free = tailor_fix.Worn(shirt, shirt.cloth, shirt.joints, w, pose, guard=False)
        now, free = (tailor_fix.poking(x.pos, b, skin) for x in (now, free))
        print(pose, len(now), len(free), now.max(initial=0))
        assert len(now) <= 3 if pose == "As it is" else len(now) < .3 * len(free)
    # a way in a pose is known again at rest
    i = int(np.argmax(shirt.cloth.pos[:, 0]))
    now = tailor_fix.Worn(shirt, shirt.cloth, shirt.joints, None, "Arms up")
    back = now.back(shirt, shirt.cloth.pos[i], [0, 2, 0])
    assert np.linalg.norm(back) == pytest.approx(2, abs=.3) and abs(back[1]) < 1.9


def test_by_hand(shirt):
    c = shirt.cloth
    i = int(np.argmin(np.linalg.norm(c.pos - [8, 95, 9], axis=1)))
    one = {"tool": "pull", "on": tailor_fix.anchor(c, i), "at": c.pos[i].tolist(), "size": 6, "both": False, "by": [0, 0, 4]}
    b = tailor.build(shirt, Shape(pulls=[one]))
    d = b.cloth.pos - c.pos
    assert d[i, 2] == pytest.approx(4, abs=.2) and np.abs(d[c.pos[:, 0] < -3]).max() < .5
    assert np.abs(d[np.linalg.norm(c.pos - c.pos[i], axis=1) > 7]).max() < .5
    both = tailor.build(shirt, Shape(pulls=[{**one, "both": True}])).cloth.pos - c.pos
    assert both[c.pos[:, 0] < -3, 2].max() > 3
    # pushed into the body it stops at the skin
    inn = tailor.build(shirt, Shape(pulls=[{**one, "by": [0, 0, -5]}]))
    assert _above(shirt, inn.cloth.pos).min() > .05 and inn.fixed
    # the dent is evened out, and all of it can be put back
    path = [c.pos[i].tolist()]
    even = tailor.build(shirt, Shape(pulls=[one, {"tool": "smooth", "path": path, "size": 9, "much": 1, "both": False}])).cloth.pos - c.pos
    assert even[i, 2] < 3.6
    back = tailor.build(shirt, Shape(pulls=[one] + [{"tool": "back", "path": path, "size": 12, "much": 1, "both": False}] * 6)).cloth.pos - c.pos
    assert np.abs(back[i]).max() < .4
    wide = tailor.build(shirt, Shape(pulls=[{"tool": "looser", "path": path, "size": 6, "much": 1, "both": False}])).cloth
    assert _above(shirt, wide.pos[i:i + 1])[0] > _above(shirt, c.pos[i:i + 1])[0] + .5
    # what was done by hand stays with cloth that was made shorter afterwards
    short = tailor.build(shirt, Shape(length={"hem": dict(shirt.end("hem").marks)["Belly button"]}, pulls=[one]))
    assert np.isfinite(short.cloth.pos).all()


def test_saved_it_stays_out_in_daz_studio(made):
    root, items, _c = made
    g = tailor.Garment(items["shirt"], [root])
    p = tailor_save.save(g, Shape(), "Only fixed")              # nothing else was changed
    doc = dazfile.load_json(p)
    m = next(x for x in doc["modifier_library"] if any(e.get("type") == "studio/modifier/smoothing" for e in x["extra"]))
    ch = {c["channel"]["id"]: c["channel"] for e in m["extra"] for c in e.get("channels", ())}
    assert ch["Enable Smoothing"]["current_value"] is True and ch["Collision Iterations"]["current_value"] == tailor_save.ROUNDS
    here = [x for x in doc["scene"]["modifiers"] if x["url"] == "#" + m["id"]]
    assert len(here) == 1 and here[0]["parent"].lstrip("#") in {n["id"] for n in doc["scene"]["nodes"]}
    # one that the maker gave it is kept, and made stronger
    scene = {"scene": {"modifiers": [{**here[0]}]}, "modifier_library": [m]}
    ch["Collision Iterations"]["current_value"] = 3
    tailor_save._stay_out(scene, {"id": here[0]["parent"].lstrip("#")}, "x")
    assert len(scene["scene"]["modifiers"]) == 1 and ch["Collision Iterations"]["current_value"] == tailor_save.ROUNDS
    with pytest.raises(design.CantDo):
        tailor_save.save(g, Shape(guard=False), "Nothing")


def test_a_character_is_read_and_kept(made, tmp_path, monkeypatch):
    root, items, path = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    wearer._SHOWN.clear()
    fig = tailor.figure_for("Genesis 9", [root])
    monkeypatch.setattr(upgrade, "body", lambda *_a: _Body(fig))
    monkeypatch.setattr(wearer.upgrade_shape, "Look", lambda *_a: _Look(fig))
    w = wearer.load(path, [root])
    assert w.figure == "Genesis 9" and w.name == "Loom" and [t.name for t in w.things] == ["body"]
    t = w.things[0]
    assert len(t.pos) > 3 * len(fig.pos) and t.sheets[0].kind == "skin" and t.sheets[0].color == pytest.approx((.8, .6, .5))
    assert (t.dress > 0).any() and (t.dress < 0).any()          # it always wears something
    wearer._SHOWN.clear()
    monkeypatch.setattr(wearer._Reader, "all", lambda _s: 1 / 0)
    again = wearer.load(path, [root])                           # from AssetLoom's folder
    assert np.allclose(again.things[0].pos, t.pos)
    m = again.turned(fig, "Arms up")
    assert np.ptp(again.moved(again.things[0], m)[:, 1]) > np.ptp(t.pos[:, 1]) + 5
    with pytest.raises(design.CantDo):
        wearer.load(items["shirt"] + "x", [root])
    things, where = again.as_made(fig, meshview.Mesh(*(lambda c: (c.pos, c.tris()[0], c.tris()[1], np.zeros(len(c.tris()[0]), int), ["a"]))(
        tailor.Garment(items["shirt"], [root]).cloth)))
    assert np.isfinite(where(things[0])).all()
    p = wearer.plain(fig)
    assert len(p.things[0].pos) == len(t.pos) and (p.things[0].dress > 0).any()


class _Body:
    def __init__(self, fig):
        self.geo, self.nodes = dazfile.load_json(fig.path)["geometry_library"][0], {}


class _Look:
    def __init__(self, fig):
        self.fig, self.bones, self.stands = fig, {}, {}

    def posed(self, without=()):
        return self.fig.pos.copy()


def test_who_is_chosen(tmp_path):
    from assetloom.ui import model
    f = tmp_path / "Ann.duf"
    f.write_text("{}")
    assert model.chosen({"models": {"Genesis 9": str(f)}}, "Genesis 9", []) == str(f)
    assert model.chosen({"models": {"Genesis 9": str(f) + "x"}}, "Genesis 9", []) == ""      # gone: the plain figure
    usual = tmp_path / "People" / "Genesis 9"
    usual.mkdir(parents=True)
    (usual / "Genesis 9.duf").write_text("{}")
    assert model.chosen({}, "Genesis 9", [str(tmp_path)]).endswith("Genesis 9.duf")
    assert model.chosen({"models": {"Genesis 9": model.PLAIN}}, "Genesis 9", [str(tmp_path)]) == ""


def _pose(root, name, keys):
    url = "/People/Genesis 9/Poses/%s.duf" % name
    fx._write(root, url, {"asset_info": {"type": "preset_pose"}, "scene": {"animations": [
        {"url": "name://@selection/%s:?%s/value" % k, "keys": [[0, v]]} for k, v in keys.items()]}})
    return root + url


def test_a_pose_of_the_library(made, shirt):
    root, _items, _c = made
    p = _pose(root, "Arm high", {("l_upperarm", "rotation/z"): 80, ("hip", "translation/y"): 50})
    s = stance.read(p, "Genesis 9", [root])
    assert s.name == "Arm high" and set(s.local) == {"l_upperarm"}
    fig = shirt.figure
    now = tailor_fix.Worn(shirt, shirt.cloth, shirt.joints, None, s)
    hand = np.argmax(fig.pos[:, 0])
    assert now.body[hand, 1] > fig.pos[hand, 1] + 40
    low = fig.pos[:, 1] < 60
    assert np.allclose(now.body[low], fig.pos[low], atol=.01)   # it stays in its place
    with pytest.raises(design.CantDo):
        stance.read(_pose(root, "Other figure", {("lShldrBend", "rotation/z"): 80}), "Genesis 9", [root])


def test_a_fold_of_the_body_is_not_poked_through(shirt):
    fig = shirt.figure
    m = tailor.turns(fig.bones, "Sitting")
    body = upgrade.move(fig.pos, upgrade.blend(m, fig.joints, fig.skin))
    s = tailor_fix.Skin(body, fig.tri, fig.pos)
    fold = s.folded(np.arange(len(body)))
    assert 0 < fold.sum() < .2 * len(body)
    assert not fold[(fig.pos[:, 1] < 30) | (fig.pos[:, 1] > 155)].any()
    assert not tailor_fix.Skin(body, fig.tri).folded(np.arange(len(body))).any()


def test_the_design_tab_shows_clothes_on_the_models_own_body(made, monkeypatch):
    """The item is shown as the model wears it, a design keeps its place on the item as it was made, and the underwear can go."""
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom.ui import designer, stage
    root, items, _c = made
    w, g = design.Work(items["shirt"], [root]), tailor.Garment(items["shirt"], [root])
    fig = g.figure
    big = fig.pos * [1.15, 1.0, 1.15]
    who = wearer.Wearer("Big", fig.name, big, {}, wearer.plain(fig).things)
    pos = tailor_fix.Worn(g, g.cloth, g.joints, who).pos
    v = designer.ItemView()
    v.resize(400, 500)
    v.show_mesh(w.mesh, [w.triangles(s) for s in w.sheets])
    v.put_on(pos)
    assert np.ptp(v.parts[0].pos[:, 0]) > np.ptp(w.mesh.pos[:, 0]) * 1.03
    at = w.mesh.pos[int(np.argmax(w.mesh.pos[:, 2]))]
    from PIL import Image
    la = design.Layer(Image.new("RGBA", (40, 40), (200, 0, 0, 255)), tuple(at), (0.0, 0.0, 1.0), 8.0)
    there = v._there(la)
    assert there.at[2] > la.at[2] + .5 and tuple(la.at) == tuple(at)
    got = v.under(QPointF(*v.on_screen([there.at])[0]))
    assert got is not None and np.linalg.norm(got[0] - at) < .6
    v.put_on(None)
    assert v._there(la) is la and np.allclose(v.parts[0].pos[:, 2].max(), w.mesh.pos[:, 2].max())
    settings = {}
    monkeypatch.setattr(config, "save", lambda s: None)
    box = stage.underwear_box(settings, v)
    assert v.underwear
    box.setChecked(False)
    assert not v.underwear and settings == {"model_underwear": False}
    other = designer.ItemView()
    stage.underwear_box(settings, other)
    assert not other.underwear


def test_the_underwear_ends_where_the_legs_begin():
    """The inside of the thighs can be as close to the middle as the body itself."""
    y = np.linspace(0, 170, 341)
    body = np.stack([np.zeros(341), y, np.full(341, 8.0)], 1)[(y >= 80)]
    thigh = np.stack([np.full(341, .5), y, np.full(341, 5.0)], 1)[(y >= 60) & (y < 80)]

    class Fig:
        name, joints, bones = "Genesis 9", [], {}
        pos = np.concatenate([body, thigh, [[3, 0, 0], [3, 170, 0]]])
        skin = np.zeros((len(pos), 0))
    d = wearer.dress_line(Fig)
    n = len(body)
    assert (d[n:n + len(thigh)][thigh[:, 1] < 78] < 0).all() and d[5] > 0


def test_the_design_tab_shows_the_item_in_a_pose(made, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    import time
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom.ui import designer
    monkeypatch.setattr(config, "save", lambda s: None)
    root, items, _c = made
    d = designer.DesignerDialog("Shirt", lambda *a: design.Work(items["shirt"], [root]), lambda *a: [], {})

    def until(ok):
        t = time.time()
        while not ok():
            assert time.time() - t < 30
            app.processEvents()
            time.sleep(.005)
    v = d.item_view
    until(lambda: d.work and d.figure and v.model and not d._tasks)
    rest = d.work.mesh.pos.copy()
    at = np.array(v.target)
    d.poses.setCurrentText("Arms up")
    until(lambda: v.shown is not None and not d._tasks)
    up = v.shown.pos
    hand = int(np.argmax(rest[:, 0]))
    assert up[hand, 1] > rest[hand, 1] + 10 and np.array_equal(d.work.mesh.pos, rest)
    assert np.allclose(v.target - at, (up.max(0) + up.min(0) - rest.max(0) - rest.min(0)) / 2, atol=.01)
    d.poses.setCurrentText("As it is")                          # and back, as its maker made it
    until(lambda: not d._tasks and (v.shown is None or np.allclose(v.shown.pos, rest, atol=.5)))
    assert np.allclose(v.target, at, atol=.5)
    d.closed = True
    d.close()


def test_skin_that_gives_way_ends_with_its_best_step(shirt):
    """Pushing the skin in again and again can turn it over: never more comes through than before."""
    for pose in ("Sitting", "Arms down"):
        now = tailor_fix.Worn(shirt, shirt.cloth, shirt.joints, None, pose)
        fig = shirt.figure
        bound = tailor_fix.Bound(shirt.cloth.pos, shirt.cloth.tris()[0], fig.as_skin())
        after = tailor_fix.poking(now.pos, bound, tailor_fix.Skin(now.body, fig.tri, fig.pos)).sum()
        if now.into is not None:
            assert np.linalg.norm(now.into, axis=1).max() < 3.6
            before = tailor_fix.poking(now.pos, bound, tailor_fix.Skin(now.body - now.into, fig.tri, fig.pos)).sum()
            assert after < before


def test_cloth_gets_no_streaks_from_a_body_that_moves_unevenly(made):
    """Beside the armpit some points lie on the chest and some on the arm: the cloth must not fold there."""
    _root, items, _c = made
    g = tailor.Garment(items["shirt"], [_root])
    fig, cloth = g.figure, g.cloth
    rng = np.random.default_rng(1)
    big = fig.pos * [1.1, 1.0, 1.1] + rng.uniform(0, .8, (len(fig.pos), 1)) * fig.as_skin().normal
    who = wearer.Wearer("Big", fig.name, big, {}, wearer.plain(fig).things)
    e = np.unique(np.sort(cloth.edges()[:, :2], 1), axis=0)

    def rough(p):
        d = p - cloth.pos
        return float(np.linalg.norm(d[e[:, 0]] - d[e[:, 1]], axis=1).mean())
    raw = tailor_fix.carry(cloth.pos, fig.as_skin(), big - fig.pos)
    even = tailor_fix.Worn(g, cloth, g.joints, who, guard=False).pos
    assert rough(even) < rough(raw) * .9


def _worn_model(root, name, extra, mats=()):
    """The character of ``made`` with more on it. ``extra``: scene nodes"""
    doc = dazfile.load_json(os.path.join(root, "People", "Genesis 9", "Characters", "Loom.duf"))
    doc["scene"]["nodes"] += extra
    doc["scene"]["materials"] += [{"id": "m-%d" % i, "geometry": "#" + g, "groups": [s],
                                   "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": [.1, .1, .1]}}} for i, (g, s) in enumerate(mats)]
    return fx._write(root, "/People/Genesis 9/Characters/%s.duf" % name, doc) or os.path.join(
        root, "People", "Genesis 9", "Characters", name + ".duf")


def test_what_the_model_wears_comes_along(made, monkeypatch, tmp_path):
    """Clothes and props that are on the character are shown, but not where the garment itself goes, and no private parts."""
    root, items, _c = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    from urllib.parse import unquote
    g = tailor.Garment(items["shirt"], [root])
    scene = dazfile.load_json(items["shirt"])["scene"]
    node = next(n for n in scene["nodes"] if n.get("geometries"))
    url, geo = node["url"], node["geometries"][0]["url"]
    own = dazfile.load_json(meshview.find(unquote(url).split("#")[0], [root]))
    names = own["geometry_library"][0]["polygon_material_groups"]["values"]
    ring = {"id": "ring", "name": "ring", "label": "Ring", "vertices": {"count": 4, "values": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]},
            "polylist": {"count": 1, "values": [[0, 0, 0, 1, 2, 3]]}, "polygon_material_groups": {"count": 1, "values": ["Gold"]}}
    for what in ("Ring", "Secret Vagina"):
        fx._write(root, "/data/Loom/%s.dsf" % what, {"asset_info": {}, "geometry_library": [ring], "node_library": [
            {"id": what, "type": "node", "presentation": {"type": "Prop"}}]})
    at = g.figure.pos[int(np.argmax(g.figure.pos[:, 1]))]

    def prop(what, up):
        return {"id": what, "url": "/data/Loom/%s.dsf#%s" % (what.replace(" ", "%20"), what), "label": what, "parent": up,
                "translation": [{"id": k, "current_value": float(v)} for k, v in zip("xyz", at)],
                "geometries": [{"id": what + "-1", "url": "/data/Loom/x.dsf#ring"}]}
    shirt = {"id": "top", "url": url, "label": "Top", "parent": "#Genesis9", "conform_target": "#Genesis9",
             "geometries": [{"id": "top-1", "url": geo}]}
    path = _worn_model(root, "Dressed", [shirt, prop("Ring", "#Genesis9"), prop("Secret Vagina", "#Genesis9"),
                                         {**prop("Ring", "#top"), "id": "pull", "label": "Pull", "geometries": [{"id": "pull-1", "url": "/data/Loom/x.dsf#ring"}]},
                                         {**prop("Ring", None), "id": "loose", "label": "On the floor", "geometries": [{"id": "loose-1", "url": "/data/Loom/x.dsf#ring"}]}],
                       [("top-1", s) for s in names] + [(x + "-1", "Gold") for x in ("Ring", "Secret Vagina", "pull", "loose")])
    w = wearer.load(path, [root])
    got = [t.name for t in w.things if t.name.startswith(wearer.WORN)]
    assert got == ["on: cloth Top", "on: thing Ring", "on: part Top > Pull"], got
    ring_ = next(t for t in w.things if t.name == "on: thing Ring")
    assert np.linalg.norm(ring_.base[0] - at) < .01
    # on a spot of the cloth that only DAZ Studio finds: it stays where its maker put it
    ring["vertices"]["values"] = (np.array(ring["vertices"]["values"]) + g.cloth.pos[0]).tolist()
    fx._write(root, "/data/Loom/Tag.dsf", {"asset_info": {}, "geometry_library": [ring], "node_library": [{"id": "Tag", "type": "node"}]})
    path = _worn_model(root, "Tagged", [shirt, {"id": "spot", "url": "#spot", "label": "Spot", "parent": "#top"}, prop("Tag", "#spot")],
                       [("top-1", s) for s in names] + [("Tag-1", "Gold")])
    tag = wearer.load(path, [root]).things[-1]
    assert tag.name == "on: part Top > Tag" and np.linalg.norm(tag.base[0] - g.cloth.pos[0]) < .01
    # the shirt is worked on: the model's own is taken off, with the pull that hangs on it
    assert [t.name for t in w.beside(g.cloth.pos) if t.name.startswith("on: ")] == ["on: thing Ring"]
    # something elsewhere: all stay
    assert len(w.beside(g.cloth.pos + [0, -70, 0])) == len(w.things) and len(w.beside(None)) == len(w.things)


def test_the_models_own_clothes_stay_under_the_garment(made):
    root, items, _c = made
    from assetloom.ui import stage
    g = tailor.Garment(items["shirt"], [root])
    fig, c = g.figure, g.cloth
    who = wearer.plain(fig)
    n = len(fig.pos)
    skin = fig.as_skin()
    keep = (fig.pos[:, 1] > 60) & (fig.pos[:, 1] < c.pos[:, 1].min() + 8)
    tri = fig.tri[keep[fig.tri].all(1)]
    to = np.full(n, -1)
    use = np.unique(tri)
    to[use] = np.arange(len(use))
    leg = fig.pos[use] + skin.normal[use] * .02
    t = wearer.Thing("on: cloth Pants", leg, leg, to[tri], np.arange(len(use)), np.zeros((len(use), 2)), np.repeat(use[:, None], 4, 1),
                     np.tile([1.0, 0, 0, 0], (len(use), 1)), np.full(len(use), -50.0), [])
    w = wearer.Wearer("Loom", fig.name, fig.pos, {}, [*who.things, t])
    worn = tailor_fix.Worn(g, c, g.joints, w)
    assert w.below(fig, g.cloth.pos) == {"on: cloth Pants"}
    fat = wearer.Thing(**{**vars(t), "pos": leg + skin.normal[use] * 1.5})
    w.things[-1] = fat
    p = stage.place(w, fat, worn)
    b = tailor_fix.Bound(worn.pos, worn.tri, tailor_fix.Skin(leg, t.tri))
    before = tailor_fix.poking(worn.pos, b, tailor_fix.Skin(fat.pos, t.tri))
    after = tailor_fix.poking(worn.pos, b, tailor_fix.Skin(p, t.tri))
    assert len(before) > 5 and after.sum() < .3 * before.sum()


def test_tattoos_lie_on_the_skin(made, monkeypatch, tmp_path):
    """A shell is painted on the picture of the skin: only its own surfaces, parts and shape, and none for private parts."""
    from PIL import Image
    root, _items, _c = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    fig = tailor.figure_for("Genesis 9", [root])
    monkeypatch.setattr(upgrade, "body", lambda *_a: _Body(fig))
    monkeypatch.setattr(wearer.upgrade_shape, "Look", lambda *_a: _Look(fig))
    os.makedirs(os.path.join(root, "Runtime", "Textures"), exist_ok=True)
    half = Image.new("L", (64, 64), 0)
    half.paste(255, (0, 0, 32, 64))
    half.save(os.path.join(root, "Runtime", "Textures", "half.png"))

    def shell(name, color, cut, **vis):
        """A shell as DAZ Studio saves it, and its material"""
        ch = [{"channel": {"id": "Shell Node", "type": "node", "node": "#Genesis9"}}] + [
            {"channel": {"id": k, "type": "bool", "current_value": v}} for k, v in vis.items()]
        return ({"id": name, "url": "#x", "label": name, "parent": "#Genesis9", "geometries": [{"id": name + "-g", "url": "#geometry"}],
                 "extra": [{"type": "studio/node/shell"}, {"type": "studio_node_channels", "channels": ch}]},
                {"id": name + "-m", "geometry": "#" + name + "-g", "groups": ["Body"],
                 "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": color}},
                 "extra": [{"type": "studio_material_channels", "channels": [{"channel": {"id": "Cutout Opacity", "type": "float", **cut}}]}]})

    def skin(*shells):
        doc = dazfile.load_json(os.path.join(root, "People", "Genesis 9", "Characters", "Loom.duf"))
        doc["scene"]["nodes"] += [n for n, _m in shells]
        doc["scene"]["materials"] += [m for _n, m in shells]
        fx._write(root, "/People/Genesis 9/Characters/Inked.duf", doc)
        wearer._SHOWN.clear()
        import shutil
        shutil.rmtree(str(tmp_path), ignore_errors=True)
        w = wearer.load(os.path.join(root, "People", "Genesis 9", "Characters", "Inked.duf"), [root])
        base = w.things[0].sheets[0].base
        return np.asarray(Image.open(base).convert("RGB")).astype(int) if base else None
    im = skin(shell("Ink", [0, 0, 1], {"value": 1, "image_file": "/Runtime/Textures/half.png"}))
    h, w = im.shape[:2]
    assert im[h // 2, w // 4, 2] > 240 and im[h // 2, w // 4, 0] < 15 and abs(im[h // 2, w * 3 // 4] - [204, 153, 128]).max() < 5
    for nothing in (shell("Off", [0, 0, 1], {"value": 1}, material_group_Body_vis=False), shell("Hidden", [0, 0, 1], {"value": 1}, Visible=False),
                    shell("Clear", [0, 0, 1], {"value": 0}), shell("Lost", [0, 0, 1], {"value": 1, "image_file": "/Runtime/gone.png"}),
                    shell("Golden Palace Shell", [0, 0, 1], {"value": 1})):
        assert skin(nothing) is None, nothing[0]["label"]


def _shell(name, url="#x", on="#Genesis9", groups=("Body",), own=False, uvs=(), channels=(), color=(0, 0, 1), cut="/Runtime/Textures/half.png", vis=()):
    """(node, its place in the node_library, material) of a shell"""
    says = [{"type": "studio/node/shell", "material_uvs": [list(u) for u in uvs]}, {"type": "studio_node_channels", "channels": [
        {"channel": {"id": "Shell Node", "type": "node", "node": on}}] + [{"channel": {"id": k, "type": "bool", "current_value": False}} for k in vis]}]
    node = {"id": name, "url": url, "label": name, "parent": on, "geometries": [{"id": name + "-g", "url": "#geometry"}], "extra": [] if own else says}
    more = [{"channel": {"id": "Cutout Opacity", "type": "float", "value": 1, "image_file": cut}}, *({"channel": c} for c in channels)]
    return (node, {"id": url[1:], "type": "node", "extra": says if own else []},
            {"id": name + "-m", "geometry": "#" + name + "-g", "groups": list(groups), "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": list(color)}},
             "extra": [{"type": "studio_material_channels", "channels": more}]})


def _add_shell(doc, shell):
    node, own, mat = shell
    doc["scene"]["nodes"].append(node)
    doc.setdefault("node_library", []).append(own)
    doc["scene"].setdefault("materials", []).append(mat)
    doc.setdefault("geometry_library", []).append({"id": "geometry", "vertices": {"count": 0, "values": []}, "polylist": {"count": 0, "values": []}})
    return doc


@pytest.fixture
def inked(made, monkeypatch, tmp_path):
    """(library folder, function that reads the character with shells on it)"""
    from PIL import Image
    root, _items, path = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    fig = tailor.figure_for("Genesis 9", [root])
    monkeypatch.setattr(upgrade, "body", lambda *_a: _Body(fig))
    monkeypatch.setattr(wearer.upgrade_shape, "Look", lambda *_a: _Look(fig))
    d = os.path.join(root, "Runtime", "Textures")
    os.makedirs(d, exist_ok=True)
    half = Image.new("L", (64, 64), 0)
    half.paste(255, (0, 0, 32, 64))
    half.save(os.path.join(d, "half.png"))
    Image.new("RGB", (64, 64), (220, 128, 200)).save(os.path.join(d, "bumpy.png"))

    def read(*shells):
        doc = dazfile.load_json(path)
        for s in shells:
            _add_shell(doc, s)
        fx._write(root, "/People/Genesis 9/Characters/Cut.duf", doc)
        wearer._SHOWN.clear()
        w = wearer.load(os.path.join(root, "People", "Genesis 9", "Characters", "Cut.duf"), [root])
        assert [t.name for t in w.things] == ["body"]           # one mesh, whatever lies on it
        s = w.things[0].sheets[0]
        return [np.asarray(Image.open(f).convert("RGB")).astype(int) if f else None for f in (s.base, s.relief)]
    return root, read


def test_a_cut_brings_its_relief(inked):
    _root, read = inked
    im, relief = read(_shell("Cut", channels=[{"id": "Normal Map", "type": "float", "value": 1, "image_file": "/Runtime/Textures/bumpy.png"}]))
    h, w = relief.shape[:2]
    assert abs(relief[h // 2, w // 4] - [220, 128, 200]).max() < 6 and abs(relief[h // 2, w * 3 // 4] - [128, 128, 255]).max() < 6
    assert im[h // 2, w // 4, 2] > 240
    assert read(_shell("Flat"))[1] is None


def test_a_shell_is_known_wherever_its_file_says_so(inked):
    """Some files only say it where the node comes from, and some lie on "what is selected"."""
    _root, read = inked
    for s in (_shell("Ink", own=True), _shell("Ink", on="name://@selection:")):
        im, _r = read(s)
        h, w = im.shape[:2]
        assert im[h // 2, w // 4, 2] > 240 and im[h // 2, w * 3 // 4, 2] < 140
    assert read(_shell("Off", own=True, vis=["material_group_Body_vis"]))[0] is None


def test_bones_are_not_asked_whether_they_are_shells(inked, monkeypatch):
    """Each would read the figure's file again: April took minutes."""
    root, read = inked
    from assetloom import shells
    asked, of = [], shells.of
    monkeypatch.setattr(shells, "of", lambda n, *a: asked.append(n["id"]) or of(n, *a))
    monkeypatch.setattr(shells.dazfile, "load_json", lambda p, load=dazfile.load_json: load(p))
    assert read(_shell("Ink"))[0] is not None and len(asked) == len(set(asked))     # each node once
    monkeypatch.setattr(shells.dazfile, "load_json", lambda p: 1 / 0)
    assert of({"id": "l_hand", "url": "/data/DAZ 3D/%s#l_hand" % tailor.FIGURES["Genesis 9"]}, {}, [root]) is None


def test_the_item_can_be_closed_while_its_model_loads(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication
    import shiboken6
    from assetloom.ui import model
    _app = QApplication.instance() or QApplication([])
    f = tmp_path / "Ann.duf"
    f.write_text("{}")
    b, tasks = model.ModelButton({}), []
    b.figure = "Genesis 9"
    monkeypatch.setattr(model.QThreadPool, "globalInstance", lambda: type("Pool", (), {"start": lambda _s, t: tasks.append(t)})())
    b._load(str(f))
    shiboken6.delete(b)
    wrong = []
    monkeypatch.setattr("sys.excepthook", lambda *a: wrong.append(a))
    tasks[0].sig.done.emit(design.CantDo("late"))
    assert not wrong


def _uv_sets(root):
    """Gives the figure its UV set, and one more where left and right have changed places."""
    doc = dazfile.load_json(tailor.figure_for("Genesis 9", [root]).path)
    geo = doc["geometry_library"][0]
    p = np.array(geo["vertices"]["values"])
    u, v = ((p[:, k] - p[:, k].min()) / np.ptp(p[:, k]) * .98 + .01 for k in (0, 1))
    at = "/data/DAZ 3D/Genesis 9/Base/UV Sets/%s/Base/%s.dsf"
    for who, name, x in (("DAZ 3D", "Usual", u), ("Loom", "Turned", 1 - u)):
        fx._write(root, at % (who, name), {"uv_set_library": [{"id": name, "name": name, "vertex_count": len(p), "polygon_vertex_indices": [],
                                                               "uvs": {"count": len(p), "values": np.stack([x, v], 1).round(5).tolist()}}]})
    geo["default_uv_set"] = (at % ("DAZ 3D", "Usual")).replace(" ", "%20") + "#Usual"
    fx._write(root, "/data/DAZ 3D/" + tailor.FIGURES["Genesis 9"], doc)
    tailor._FIGURES.clear()


def test_a_shell_with_another_uv_set(inked):
    """The tattoo lies where the shell's own UV set has it, not where the skin's has."""
    root, read = inked
    _uv_sets(root)
    plain, _r = read(_shell("Ink"))
    other, _r = read(_shell("Ink", uvs=[("Body", "Turned")]))
    blue = [np.argwhere(x[..., 2] > 230)[:, 1].mean() / x.shape[1] for x in (plain, other)]
    assert blue[0] < .4 and blue[1] > .6
    assert read(_shell("Ink", uvs=[("Body", "Nowhere")]))[0] is None        # better none than at the wrong place


def test_a_tattoo_is_seen_on_the_body_in_the_design_tab(inked):
    root, read = inked
    _uv_sets(root)
    doc = _add_shell({"asset_info": {"type": "wearable"}, "scene": {"nodes": []}}, _shell("Paw", on="name://@selection:"))
    fx._write(root, "/People/Genesis 9/Tattoos/Paw.duf", doc)
    p = os.path.join(root, "People", "Genesis 9", "Tattoos", "Paw.duf")
    w = design.Work(p, [root])
    fig = tailor.figure_for("Genesis 9", [root])
    assert not w.mesh.flat and len(w.mesh.tri) == len(fig.tri) and w.sheets[0].surfaces == ["Body"]
    assert np.linalg.norm(w.mesh.pos - fig.pos, axis=1).max() < .05
    # on a model with another shape, and in a pose, it stays on the skin and nothing of the body hides it
    who = wearer.Wearer("Big", fig.name, fig.pos * [1.2, 1.0, 1.2], {}, wearer.plain(fig).things)
    for pose in ("As it is", "Arms up"):
        _at, pos = who.with_shell(fig, w.points, w.mesh.tri, pose)
        m = who.turned(fig, pose)
        skin = who.pos if m is None else upgrade.move(who.pos, m)
        assert np.linalg.norm(pos - skin[w.points], axis=1).max() < .05
    with pytest.raises(design.CantDo, match="like paint"):
        tailor.Garment(p, [root])


def test_shoes_turn_with_the_foot(made, monkeypatch, tmp_path):
    """High heels: the shoe goes with the bone and keeps its shape, and a foot that is too large for it goes in."""
    root, _items, _c = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    fig = tailor.figure_for("Genesis 9", [root])
    a = np.radians(35)
    turn = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    feet = {n: upgrade.about(turn, fig.bones[n][0]) for n in ("l_foot", "r_foot")}
    way = upgrade.blend(feet, fig.joints, fig.skin)

    class Body(_Body):
        def __init__(self):
            super().__init__(fig)
            self.nodes = {n: {"name": n} for n in feet}
            self.up = dict.fromkeys(feet, "")

    class Look(_Look):
        def posed(self, without=()):
            self.stands = {n: np.eye(4) if n in without else m for n, m in feet.items()}
            return self.fig.pos.copy() if without else upgrade.move(self.fig.pos, way)
    monkeypatch.setattr(upgrade, "body", lambda *_a: Body())
    monkeypatch.setattr(wearer.upgrade_shape, "Look", lambda *_a: Look(fig))
    on = fig.skin[:, [i for i, j in enumerate(fig.joints) if j in feet]].sum(1) > .5
    tri = fig.tri[on[fig.tri].all(1)]
    use = np.unique(tri)
    to = np.full(len(fig.pos), -1)
    to[use] = np.arange(len(use))
    pts = fig.pos[use] - fig.as_skin().normal[use] * .6         # too small
    left = pts[:, 0] > 0
    fx._write(root, "/data/Loom/Heels.dsf", {"asset_info": {}, "geometry_library": [{
        "id": "heels", "name": "heels", "vertices": {"count": len(pts), "values": pts.tolist()},
        "polylist": {"count": len(tri), "values": [[0, 0, *map(int, t)] for t in to[tri]]},
        "polygon_material_groups": {"count": 1, "values": ["Leather"]}}],
        "node_library": [{"id": "Heels", "name": "Heels", "type": "figure"}, *(
            {"id": n, "name": n, "type": "bone", "parent": "#Heels"} for n in feet)],
        "modifier_library": [{"id": "SkinBinding", "skin": {"geometry": "#heels", "joints": [
            {"id": n, "node": "#" + n, "node_weights": {"values": [[int(i), 1.0] for i in np.flatnonzero(left == (n[0] == "l"))]}} for n in feet]}}]})
    path = _worn_model(root, "Tall", [{"id": "heels", "url": "/data/Loom/Heels.dsf#Heels", "label": "High Heels", "parent": "#Genesis9",
                                       "conform_target": "#Genesis9", "geometries": [{"id": "heels-1", "url": "/data/Loom/Heels.dsf#heels"}]}],
                       [("heels-1", "Leather")])
    wearer._SHOWN.clear()
    w = wearer.load(path, [root])
    shoe, body = next(t for t in w.things if t.name == "on: cloth High Heels"), w.things[0]
    for n, k in (("l_foot", left), ("r_foot", ~left)):
        assert np.abs(shoe.pos[k] - upgrade.move(pts[k], np.repeat(feet[n][None, :3], k.sum(), 0))).max() < .3
    assert body.give is not None and .3 < np.linalg.norm(body.give, axis=1).max() < 3.6
    skin = tailor_fix.Skin(w.pos, fig.tri)
    bound = tailor_fix.Bound(shoe.pos, shoe.tri, skin)
    now = tailor_fix.Skin(wearer.Wearer.moved(body, None)[:len(fig.pos)], fig.tri)
    assert tailor_fix.poking(shoe.pos, bound, now).sum() < .1 * tailor_fix.poking(shoe.pos, bound, skin).sum()
    # another pair is worked on: the model's own are off, and its feet as they are
    bare = next(t for t in w.beside(pts) if t.name == "body")
    assert bare.give is None and len(w.beside(pts)) == len(w.things) - 1
    assert next(t for t in w.beside(pts + [0, 90, 0]) if t.name == "body").give is not None


@pytest.mark.parametrize("said", [True, False])
def test_shoes_made_on_a_raised_foot(made, monkeypatch, tmp_path, said):
    """The bones of some heels say that the foot was raised when they were made: they are not turned once more. When the
    file leaves the feet flat, they are raised for such shoes. A lid inside the shaft leaves the leg as it is."""
    root, _items, _c = made
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    fig = tailor.figure_for("Genesis 9", [root])
    names = ("l_foot", "r_foot")

    class Body(_Body):
        def __init__(self):
            super().__init__(fig)
            self.nodes = {n: {"name": n, "center_point": [{"id": k, "value": float(v)} for k, v in zip("xyz", fig.bones[n][0])]} for n in names}
            self.up = dict.fromkeys(names, "")

    def turned(x):
        return {n: upgrade.about(upgrade.turn((x, 0, 0)), fig.bones[n][0]) for n in names}

    class Look(_Look):
        def __init__(self):
            super().__init__(fig)
            if said:
                self.bones = {(n, "rotation"): np.array([35.0, 0, 0]) for n in names}

        def posed(self, without=()):
            now = {n: turned(0 if n in without else self.bones.get((n, "rotation"), (0,))[0])[n] for n in names}
            self.stands = now
            return upgrade.move(self.fig.pos, upgrade.blend(now, fig.joints, fig.skin))
    monkeypatch.setattr(upgrade, "body", lambda *_a: Body())
    monkeypatch.setattr(wearer.upgrade_shape, "Look", lambda *_a: Look())
    on = fig.skin[:, [i for i, j in enumerate(fig.joints) if j in names]].sum(1) > .5
    tri = fig.tri[on[fig.tri].all(1)]
    use = np.unique(tri)
    to = np.full(len(fig.pos), -1)
    to[use] = np.arange(len(use))
    way = upgrade.blend(turned(35), fig.joints, fig.skin)
    pts = upgrade.move(fig.pos + fig.as_skin().normal * .5, way)[use]
    left = pts[:, 0] > 0
    fx._write(root, "/data/Loom/Raised.dsf", {"asset_info": {}, "geometry_library": [{
        "id": "heels", "name": "heels", "vertices": {"count": len(pts), "values": pts.tolist()},
        "polylist": {"count": len(tri), "values": [[0, 0, *map(int, t)] for t in to[tri]]},
        "polygon_material_groups": {"count": 1, "values": ["Leather"]}}],
        "node_library": [{"id": "Raised", "name": "Raised", "type": "figure"}, *(
            {"id": n, "name": n, "type": "bone", "parent": "#Raised", "orientation": [{"id": "x", "value": 35.0}]} for n in names)],
        "modifier_library": [{"id": "SkinBinding", "skin": {"geometry": "#heels", "joints": [
            {"id": n, "node": "#" + n, "node_weights": {"values": [[int(i), 1.0] for i in np.flatnonzero(left == (n[0] == "l"))]}} for n in names]}}]})
    path = _worn_model(root, "Raised %s" % said, [{"id": "heels", "url": "/data/Loom/Raised.dsf#Raised", "label": "High Heels", "parent": "#Genesis9",
                                                   "conform_target": "#Genesis9", "geometries": [{"id": "heels-1", "url": "/data/Loom/Raised.dsf#heels"}]}],
                       [("heels-1", "Leather")])
    wearer._SHOWN.clear()
    w = wearer.load(path, [root])
    shoe = next(t for t in w.things if t.name == "on: cloth High Heels")
    assert np.abs(shoe.pos - pts).max() < .3
    assert np.abs(w.pos[use] - upgrade.move(fig.pos, way)[use]).max() < .3


def test_a_change_to_the_code_reads_the_models_again(tmp_path, monkeypatch):
    """The user's own version from a zip must not show the models as the version before made them."""
    model = tmp_path / "Ann.duf"
    model.write_text("{}")
    keys = []
    for text in ("a = 1\n", "a = 1\r\n", "a = 2\n"):
        mine = tmp_path / "wearer.py"
        mine.write_bytes(text.encode())
        monkeypatch.setattr(wearer, "__file__", str(mine))
        wearer._made_by.cache_clear()
        keys.append(wearer._key(str(model)))
    wearer._made_by.cache_clear()
    assert keys[0] == keys[1] != keys[2]


def test_the_underwear_is_cloth_on_the_body(made, shirt):
    fig = shirt.figure
    w = wearer.plain(fig)
    body = w.things[0]
    for pose in ("As it is", "Walking"):
        at = w.moved(body, w.turned(fig, pose))
        c = cover.layer(body, at)
        used = cover.cut(body).used
        assert len(c.tri) and np.isfinite(c.pos).all() and np.isfinite(c.normal).all()
        far = np.linalg.norm(c.pos - at[used], axis=1)
        assert far.min() > .03 and far.max() < 4                # over the skin, and never far from it
        out = tailor_fix.normals(at, body.tri)[used]
        assert ((c.pos - at[used]) * out).sum(1)[c.dress > 1].min() > 0
    at = w.moved(body, None)
    # none where a garment lies right on it, and its outline is that of the paint on the skin below
    full, under = cover.layer(body, at), cover.layer(body, at, [at + .1])
    assert len(full.tri) and not len(under.tri)
    assert np.array_equal(cover.line(body)[cover.cut(body).used], full.dress)


def test_the_underwear_goes_with_the_box(made, shirt, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from assetloom.ui import stage
    w = wearer.plain(shirt.figure)
    got = stage.underwear(w, lambda t: w.moved(t, None))
    assert len(got) == 1 and got[0].cover and got[0].count % 3 == 0 and got[0].count > 30
    assert not any(p.cover for p in stage.pieces(w, lambda t: w.moved(t, None)))


def test_parts_of_the_character_can_be_switched_off(made, shirt, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from dataclasses import replace
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom.ui import model
    b = wearer.plain(shirt.figure).things[0]
    shoes, hat = wearer.WORN + "cloth High Heels", wearer.WORN + "thing Hat"
    w = wearer.Wearer("Loom", shirt.figure.name, shirt.figure.pos, {}, [
        replace(b, give=np.ones_like(b.pos)), *(replace(b, name=n) for n in ("hair", shoes, hat))])
    names = lambda: [t.name for t in w.beside(None)]
    assert names() == ["body", "hair", shoes, hat] and w.beside(None)[0].give is not None
    d = model.PartsDialog(w)
    assert set(d.items) == {"hair", shoes, hat} and not d.hidden()             # the body always stays
    d.items[shoes].setCheckState(0, model.Qt.Unchecked)
    d.tree.topLevelItem(0).setCheckState(0, model.Qt.Unchecked)                 # a group with all that is in it
    assert d.hidden() == {"hair", shoes}
    settings = {}
    monkeypatch.setattr(config, "save", lambda s: None)
    monkeypatch.setattr(model.PartsDialog, "exec", lambda self: self.items[shoes].setCheckState(0, model.Qt.Unchecked) or model.QDialog.Accepted)
    btn = model.ModelButton(settings)
    btn.w, btn.path = w, "/x/Loom.duf"
    btn.parts()
    assert names() == ["body", "hair", hat] and w.beside(None)[0].give is None  # and the feet are flat again
    assert model.hidden_parts(settings, "/x/Loom.duf") == {shoes} and not model.hidden_parts(settings, "/x/Other.duf")
    w.hide({"body"})
    assert names()[0] == "body"
    app.processEvents()
