"""An item is found under every category it belongs to, not only the one its maker wrote in the file; and a filter that
keeps results out says so."""
import json
import os
import re
import time

import pytest

from assetloom import kinds
from assetloom.db import Index
from assetloom.scanner import scan_root

FILES = {   # where it is, what its maker saved it as
    "People/Genesis 8 Female/Animations/Maker/Injured Walk.duf": "preset_pose",
    "People/Genesis 8 Female/Animations/Maker/Lazy Dog.duf": "preset_properties",
    "People/Genesis 8 Female/Poses/Maker/Standing.duf": "preset_pose",
    "People/Genesis 8 Female/Poses/Maker/Bent Knee Fix.duf": "preset_properties",
    "People/Genesis 8 Female/Expressions/Maker/Smile.duf": "preset_pose",
    "People/Genesis 8 Female/Clothing/Maker/Gala/Gala Dress.duf": "wearable",
    "People/Genesis 8 Female/Accessories/Maker/Gala Necklace.duf": "wearable",
    "People/Genesis 8 Female/Hair/Maker/Bob/Bob Hair.duf": "wearable",
    "People/Genesis 8 Female/Hair/Maker/Bob/Materials/Bob Hair Red.duf": "preset_material",
    "People/Genesis 8 Female/Anatomy/Maker/Shapes/Wide.duf": "preset_morph",
    "Environments/Maker/Kitchen/Props/Stool.duf": "scene_subset",
    "Environments/Maker/Kitchen/Whole Kitchen.duf": "scene_subset",
}


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "Library"
    (root / "data").mkdir(parents=True)
    for f, kind in FILES.items():
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(json.dumps({"asset_info": {"type": kind}, "scene": {}}))
    return str(root)


def _names(rows):
    return sorted(r.name for r in rows)


def test_a_filter_finds_what_was_filed_elsewhere(lib, tmp_path):
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
    find = lambda kind: _names(ix.search(subtype=kind))     # noqa: E731
    assert find("Animation") == ["Injured Walk", "Lazy Dog"] == _names(ix.search("cat:animation"))
    assert "Bent Knee Fix" in find("Pose") and "Smile" not in find("Pose") and find("Expression") == ["Smile"]
    assert "Gala Necklace" in find("Accessory") and "Gala Dress" not in find("Accessory")
    assert "Wide" in find("Shape Preset") and "Wide" in find("Morph")
    assert "Bob Hair Red" not in find("Hair")               # a color for hair is no hair
    assert find("Environment") == ["Whole Kitchen"] and "Stool" in find("Prop")
    assert _names(ix.search("walk", subtype="Animation")) == ["Injured Walk"]
    # the numbers in the list of categories say the same
    n = dict(ix.subtypes("daz"))
    assert n["Animation"] == 2 and {k: len(ix.search(subtype=k)) for k in n} == n
    ix.set_mark([r.id for r in ix.search("lazy")], "hidden", True)
    assert dict(ix.subtypes("daz"))["Animation"] == 1 == len(ix.search(subtype="Animation"))


def lockout_words(w):
    from assetloom.ui import lockout
    return [re.sub(r"<[^>]+>", "", x).split(" &nbsp;")[0] for x in lockout._other_words(w)]


def test_what_a_filter_keeps_out_is_said(lib, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.ui import main_window as M
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    w = M.MainWindow()

    def until(f):
        end = time.time() + 30
        while not f():
            assert time.time() < end, "timed out"
            app.processEvents()
            time.sleep(.01)
    try:
        w.index.replace_library_assets(w.index.add_library(lib), scan_root(lib))
        monkeypatch.setattr(kinds, "BIG", 5)        # a big library after an update: no scan follows that works it out
        w.reload_sidebar()
        box = w.cat_combo
        until(lambda: box.findData("Animation") > 0)
        assert "(2)" in box.itemText(box.findData("Animation"))
        assert "saved slider settings" in box.itemText(box.findData("Properties Preset"))
        box.setCurrentIndex(box.findData("Animation"))
        w.search.setText("gala")
        w._refresh()
        assert w.model.rowCount() == 0
        until(lambda: getattr(w, "_kept_out", None))
        assert "2 in other categories" in w.empty_label.text()
        w._empty_link("free:cat_combo")
        w._refresh()
        assert box.currentData() is None and w.model.rowCount() == 2 and not w._kept_out
        # nothing has all the words: without one of them there is something
        w.search.setText("bob zeppelin")
        w._refresh()
        until(lambda: getattr(w, "_fewer", None))
        assert w._fewer[0][1:] == ("zeppelin", "bob") and "Without \"zeppelin\": " in re.sub(r"<[^>]+>", "", w.empty_label.text()).replace("&quot;", '"')
        w._empty_link("words:bob")
        w._refresh()
        assert w.search.text() == "bob" and w.model.rowCount() and not w._fewer
        # the length is asked for with animations only, and never stays on unseen
        w.search.setText("")
        assert w.length_combo.isHidden()
        box.setCurrentIndex(box.findData("Animation"))
        w.index.conn.execute("INSERT OR REPLACE INTO asset_motion VALUES (?,0,14.7)", (w.model.rows[0].id,))
        w.length_combo.setCurrentIndex(w.length_combo.findData("10-"))
        w._refresh()
        assert not w.length_combo.isHidden() and w.model.rowCount() == 1 and "1 item<" in w.crumbs.text()
        box.setCurrentIndex(0)
        w._refresh()
        assert w.length_combo.isHidden() and w.length_combo.currentData() is None and w.model.rowCount() > 2
        # next to results
        box.setCurrentIndex(box.findData("Hair"))
        w.search.setText("bob")
        w._refresh()
        until(lambda: w._kept_out)
        assert w.model.rowCount() == 1 and "+ 1 in other categories" in w.left_out.text()
        # other words for the same thing, and only the typed one
        box.setCurrentIndex(0)
        w.search.setText("type:daz purse red-purse")
        assert lockout_words(w) == ["Also looked for handbag"]
        w._crumb_clicked("only:purse")
        assert w.search.text() == 'type:daz "purse" red-purse'
        box.setCurrentIndex(box.findData("Hair"))
        w.search.setText("bob")
        w._refresh()
        until(lambda: w._kept_out)
        # all of it can be read and clicked in a narrow window
        w.left_out.resize(230, 10)
        assert w.left_out.wordWrap() and w.left_out.heightForWidth(100) > w.left_out.heightForWidth(600)
        # adult content that was switched off is not mentioned
        box.setCurrentIndex(0)
        w.adult_combo.setCurrentIndex(w.adult_combo.findData("hide"))
        assert w._kept_out is not None
        from assetloom.ui import lockout
        assert lockout._set(w) == []
    finally:
        w.adult_combo.setCurrentIndex(0)
        w.close()


def test_the_words_for_a_category():
    assert kinds.also("Pose", "/People/Genesis 9/Animations/X") == {"Animation"}
    assert kinds.also("Pose", "/People/Genesis 9/Clothing/Secret Agent Shape/High Heels") == set()   # a product's name
    assert kinds.also("Prop", "/Things", "Tree", "Environments/Nature") == {"Environment"}
    assert kinds.also("Material Preset", "/People/Genesis 9/Hair/Bob/Iray") == set()
    assert kinds.also("Properties Preset", "/People/Genesis 9/Extras", "Slow Walk Animation") == {"Animation"}


def test_an_animation_is_known_by_its_movement(tmp_path):
    import gzip
    from assetloom import motion
    root = tmp_path / "Library"
    d = root / "People" / "Genesis 9" / "Poses" / "Maker"
    d.mkdir(parents=True)

    def save(name, keys, pack=False, kind="preset_pose"):
        t = json.dumps({"asset_info": {"type": kind}, "scene": {"animations": [
            {"url": "name://@selection#a", "keys": [[0, 1]]}, {"url": "name://@selection#b", "keys": keys}]}}).encode()
        (d / name).write_bytes(gzip.compress(t) if pack else t)
    save("Still.duf", [[0, 1]])
    save("Same.duf", [[0, 1], [2, 1]])                  # two keys, but nothing changes
    save("Idle.duf", [[0, 1], [1, 5], [14.7, 1]], pack=True)
    save("Wave.duf", [[0, 1], [.5, 5]], kind="preset_properties")
    (d / "Broken.duf").write_text('{"keys": [[0, 1], [')
    ix = Index(str(tmp_path / "l.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    find = lambda: _names(ix.search(subtype="Animation"))     # noqa: E731
    assert find() == [] and motion.left(ix)
    assert motion.look(ix) == 2
    kinds.forget(ix)
    assert find() == ["Idle", "Wave"] and dict(ix.subtypes("daz"))["Animation"] == 2
    row = ix.search("idle")[0]
    assert kinds.of_row(ix, row) == ["Animation"] and motion.words(motion.of_item(ix, row.id)) == "15 s"
    # by how long it lasts
    some = lambda text="", **kw: _names(ix.search(text, **kw))     # noqa: E731
    assert some("length>10s") == some(subtype="Animation", length="10-") == ["Idle"]
    assert some("length<1m") == ["Idle", "Wave"] and some("animation length<2") == some(length="-2") == ["Wave"]
    assert some("length>10s", length="-2") == [] == some(length="2-10")
    assert some("idle or wave length>=0.5m") == []
    # read once, and again when the file changed
    assert motion.look(ix) == 0
    save("Still.duf", [[0, 1], [3, 2]])
    os.utime(d / "Still.duf", (time.time() + 50, time.time() + 50))
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert motion.left(ix) and motion.look(ix) == 1 and "Still" in find()
    assert motion.words(83) == "1:23 min" and motion.words(1.62) == "1.6 s"
    # a drive that is away is no reason to believe that nothing moves
    ix.conn.execute("DELETE FROM asset_motion")
    os.rename(d, str(d) + " away")
    assert motion.look(ix) == 0 and motion.left(ix)


def test_lists_laid_over_each_other_are_the_same_lists(lib, tmp_path):
    """The quick way (ids read from an index) and the search that looks at each item must agree."""
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
    rows = ix.search("")
    with ix.conn:
        ix.conn.executemany("UPDATE assets SET added = ? WHERE id = ?", [(100 + i % 3, r.id) for i, r in enumerate(rows)])
        ix.conn.execute("UPDATE assets SET adult = 1 WHERE name IN ('Smile', 'Stool', 'Gala Dress')")
        ix.conn.execute("INSERT INTO asset_copies VALUES (?, 1)", (ix.search("standing")[0].id,))
    ix.set_adult([r.id for r in ix.search("stool")], False)
    ix.set_adult([r.id for r in ix.search("bent knee")], True)
    ix._count_mem.clear()
    ix.conn.execute("DELETE FROM count_cache")
    ix.hide_copies = True
    assert not ix.sped_up()
    ix.speed_up()
    assert ix.sped_up()
    for sort in ("name", "added", "newest"):
        for adult in (None, "hide", "only"):
            for f in ({}, {"subtype": "Prop"}, {"subtype": "Pose"}, {"types": ["daz"]}, {"types": ["daz"], "subtype": "Hair"}):
                ask = dict(sort=sort, adult=adult, hide_copies=True, **f)
                slow = [r.id for r in ix.search(**ask)]
                ix.search(lazy=True, sort=sort, hide_copies=True)       # the whole list is known now
                assert ix.search(lazy=True, **ask).ids == slow, ask
    names = [r.name for r in ix.search(lazy=True, adult="only", hide_copies=True)]
    assert names == ["Bent Knee Fix", "Gala Dress", "Smile", "Wide"]       # "Wide": from its folder


def test_a_typed_category_word_finds_the_category(lib, tmp_path):
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
    find = lambda text: _names(ix.search(text))     # noqa: E731
    # nothing in its name, folder or data says "clothes"
    gala = ["Gala Dress", "Gala Necklace"]          # its maker saved the necklace as clothing
    assert "Gala Dress" in find("clothes") and find("gala clothes") == gala == find("clothes gala")
    assert find("lazy animations") == ["Lazy Dog"] and "Stool" not in find("clothes")
    # what has the words themselves is still found: a color for hair is no hair, but it is in a "Hair" folder
    assert find("red hair") == ["Bob Hair Red"] and find("bob hair material") == ["Bob Hair Red"]
    assert find("zzz clothes") == [] and find("-gala clothes") == [n for n in find("clothes") if "Gala" not in n]
    ix.fuzzy = False
    assert find("gala clothes") == gala
    assert kinds.of_word("Lights") == "Light" and kinds.of_word("lightning") is None


def test_what_the_name_of_a_worn_item_says():
    """Many makers save hair, eyebrows and earrings as clothing."""
    worn = r"\People\Genesis 8 Female\Clothing\X"
    for own, folder, name, want in (
            ("Wardrobe", worn, "SelenaHair", {"Hair"}), ("Scene Subset", "/People/A/A Objects", "A Objects Hair", {"Hair"}),
            ("Wardrobe", worn, "Leon Beard 02", {"Hair"}), ("Wardrobe", worn, "Alexa Pubic Hair", {"Anatomy"}),
            ("Wardrobe", worn, "Diana Eyebrows Load", {"Anatomy"}), ("Wardrobe", worn, "LJ_EarRings", {"Accessory"}),
            ("Wardrobe", worn, "MN1 Hat Genesis 8 Female", {"Accessory"}), ("Prop", "/Props/Jewels", "JE Bracelet 02", {"Accessory"}),
            ("Accessory", "/People/Genesis 9/Accessories", "Kasia Hair Clip G9", set()), ("Prop", "/Props/Yoga", "Bean Bag", set()),
            ("Prop", "/Environments/Shop", "Chair03", set()), ("Prop", "/Environments/Shop", "High Heels01", set()),
            ("Wardrobe", worn, "Red Dress", set()), ("Material Preset", worn, "Black Hair", set()), ("Wardrobe", worn, "02", set())):
        assert kinds.also(own, folder, name) == want, name


def test_counting_again_reads_the_library_once(lib, tmp_path):
    """The names come from an index in their order, and the parts and leads from one look at the items."""
    from assetloom import parts
    from assetloom.db import NAME_ORDER
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
    plain = ix.search("", sort="name", lazy=True).ids
    ix.speed_up()
    plan = " ".join(r[3] for r in ix.conn.execute("EXPLAIN QUERY PLAN SELECT a.id FROM assets a ORDER BY %s, a.id" % NAME_ORDER))
    assert "ix_assets_byname" in plan and "TEMP B-TREE" not in plan
    ix._count_mem.clear()
    ix.conn.execute("DELETE FROM count_cache")
    assert ix.search("", sort="name", lazy=True).ids == plain
    lead = parts.leads(ix)
    assert parts.known(ix) == parts._work_out(ix)[0] and lead == parts._work_out(ix)[1]


def test_a_change_while_counting_is_not_missed(lib, tmp_path, monkeypatch):
    """Items that arrive while the parts are worked out: the old answer must not pass for the new one."""
    from assetloom import parts
    ix = Index(str(tmp_path / "l.sqlite"))
    lid, real = ix.add_library(lib), parts._work_out

    def slow(index):
        got = real(index)
        monkeypatch.setattr(parts, "_work_out", real)
        index.replace_library_assets(lid, scan_root(lib))
        return got
    for ask in (parts.leads, parts.part_ids):
        ix.replace_library_assets(lid, [])
        monkeypatch.setattr(parts, "_work_out", slow)
        ask(ix)
        assert parts.known(ix) is None and ix._known(parts._LEADS) is None
        assert parts.part_ids(ix) == real(ix)[0] != set()
