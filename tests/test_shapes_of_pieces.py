"""A shape preset of an outfit goes on the piece whose sliders it sets."""
import json
import os
import sqlite3
import time

import pytest

from assetloom import bases, missing
from assetloom.db import Index
from assetloom.scanner import scan_root

C = "People/Genesis 9/Clothing/V/Night Set/"


def _shape(*sliders):
    return {"asset_info": {"type": "preset_shape"}, "scene": {"animations": [
        {"url": "name://@selection#%s:?value/value" % s, "keys": [[0, 1]]} for s in sliders]}}


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"

    def put(rel, data):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(json.dumps(data))

    def piece(name, *sliders, file=None):
        d = "data/v/night set/%s/" % name.lower()
        put(d + name.lower() + ".dsf", {})
        for s in sliders:
            put(d + "morphs/v/base/%s.dsf" % s, {})
        return {"id": name, "url": "/" + d + name.lower() + ".dsf#" + name, "geometries": [{"id": "g" + name}]}
    (root / "Runtime").mkdir(parents=True)
    top, skirt = piece("Top", "Top Down", "Bow Size"), piece("Skirt", "Wind Front", "Bow Size")
    put(C + "Top.duf", {"asset_info": {"type": "wearable"}, "scene": {"nodes": [top]}})
    put(C + "Skirt.duf", {"asset_info": {"type": "wearable"}, "scene": {"nodes": [skirt]}})
    put(C + "!Night Set.duf", {"asset_info": {"type": "wearable"}, "scene": {"nodes": [top, skirt]}})
    put(C + "Shapes/Off One Side.duf", _shape("Top%20Down", "FBMSomebody"))
    put(C + "Shapes/Breeze.duf", _shape("Wind%20Front"))
    put(C + "Shapes/Larger Bow.duf", _shape("Bow%20Size"))          # both pieces have one
    put(C + "Shapes/Skirt Bow Larger.duf", _shape("Bow%20Size"))    # its name tells
    # clothing that presses into the skin: the slider is on both, and the one of the body is meant
    put("data/v/night set/top/morphs/v/base/Top Pressure.dsf", {})
    put("data/daz 3d/genesis 9/base/morphs/v/night set/Top Pressure.dhdm", {})
    put(C + "Shapes/Top Pressure ON.duf", _shape("Top%20Pressure"))
    put(C + "Shapes/Tight Skin.duf", _shape("body_bs_Pressure"))    # a slider of the person
    # a pair shares its sliders
    for thing in ("Hoop Earring G9 L", "Hoop Earring G9 R", "Bangle Left", "Bangle Right"):
        put(C + thing + ".duf", {"asset_info": {"type": "wearable"}, "scene": {"nodes": [piece(thing, thing[:4] + " Bigger")]}})
    put(C + "Shapes/Big Hoops.duf", _shape("Hoop%20Bigger"))
    put(C + "Shapes/Big Hoop R.duf", _shape("Hoop%20Bigger"))
    put(C + "Shapes/Big Bangle.duf", _shape("Bang%20Bigger"))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    return ix, missing.Resolver([str(root)])


def _file(r):
    return os.path.basename(r.primary_path)[:-4]


def _rows(ix, *names):
    return [next(r for r in ix.search("") if _file(r) == n) for n in names]


def test_a_shape_finds_its_piece(lib):
    ix, res = lib
    groups, plain = bases.plan(ix, _rows(ix, "Off One Side", "Breeze", "Larger Bow", "Tight Skin", "Top Pressure ON",
                                         "Skirt Bow Larger"), res)
    assert [([_file(b) for b in g.bases], [_file(v.row) for v in g.variations]) for g in groups] == [
        (["Top"], ["Off One Side"]), (["Skirt"], ["Breeze", "Skirt Bow Larger"])]
    assert [_file(r) for r in plain] == ["Larger Bow", "Tight Skin", "Top Pressure ON"]


def test_the_chosen_outfit_is_used_and_the_piece_in_it_is_aimed_at(lib):
    ix, res = lib
    (g,), plain = bases.plan(ix, _rows(ix, "Breeze", "!Night Set"), res)
    assert [_file(b) for b in g.bases] == ["!Night Set"] and plain == []
    assert g.variations[0].nodes == ["Skirt"]
    look = bases.job_set(g, g.variations)["looks"][0][0]
    assert look["nodes"] == ["Skirt"] and look["pose"]


def test_an_item_lists_the_shapes_it_has_sliders_for(lib):
    ix, _res = lib

    def shapes(name):
        return {_file(ix.get(i)) for i in bases.styles_of(ix, _rows(ix, name)[0])}
    body = {"Tight Skin", "Top Pressure ON"}            # for the person: shown with every piece, as before
    assert shapes("Top") == {"Off One Side", "Larger Bow"} | body
    assert shapes("Skirt") == {"Breeze", "Larger Bow", "Skirt Bow Larger"} | body
    assert shapes("!Night Set") == {"Off One Side", "Breeze", "Larger Bow", "Skirt Bow Larger"} | body


def test_shapes_in_another_folder_of_the_product(lib):
    ix, _res = lib
    ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.product', 'Night Set')")
    ix.conn.execute("UPDATE assets SET dir = replace(replace(dir, 'Night Set/Shapes', 'Night Set Shapes'), 'Night Set\\Shapes', 'Night Set Shapes') WHERE dir LIKE '%Shapes'")
    ix._json_cache.clear()
    got = {_file(ix.get(i)) for i in bases.styles_of(ix, _rows(ix, "Skirt")[0])}
    assert got == {"Breeze", "Larger Bow", "Skirt Bow Larger"}


def test_the_second_time_the_presets_are_not_opened_again(lib, monkeypatch):
    ix, _res = lib
    top = _rows(ix, "Top")[0]
    first = bases.styles_of(ix, top)
    read, opened = bases.read_need, []
    monkeypatch.setattr(bases, "read_need", lambda p: opened.append(p) or read(p))
    assert bases.styles_of(ix, top) == first and not opened
    breeze = _rows(ix, "Breeze")[0].primary_path         # its maker's update: this one is read again
    os.utime(breeze, (1, 1))
    assert bases.styles_of(ix, top) == first and opened == [breeze]


def test_a_list_does_not_wait_for_a_scan_that_writes(lib, tmp_path):
    ix, _res = lib
    top = _rows(ix, "Top")[0]
    want = bases.styles_of(ix, top)
    ix.conn.execute("DELETE FROM daz_needs")
    ix.conn.commit()
    other = sqlite3.connect(ix.conn.execute("PRAGMA database_list").fetchone()[2])
    other.execute("BEGIN IMMEDIATE")
    t = time.time()
    assert bases.styles_of(ix, top) == want and time.time() - t < 2
    other.rollback()
    other.close()


def _options(**sliders):
    d = _shape()
    d["asset_info"]["type"] = "preset_properties"
    d["scene"]["animations"] = [{"url": "name://@selection#%s:?value/value" % k.replace("_", "%20"), "keys": [[0, v]]}
                                for k, v in sliders.items()]
    return d


def test_properties_go_by_the_sliders_they_move(lib, tmp_path):
    """Saved with all sliders of the whole outfit: what is not zero tells the piece."""
    ix, _res = lib
    d = tmp_path / "lib" / C / "Options"
    d.mkdir()
    (d / "Shoulder Free.duf").write_text(json.dumps(_options(Top_Down=1, Wind_Front=0, Bow_Size=0)))
    (d / "Storm.duf").write_text(json.dumps(_options(Top_Down=0, Wind_Front=0.5, Bow_Size=0)))
    (d / "Fancy Bow.duf").write_text(json.dumps(_options(Top_Down=0, Wind_Front=0, Bow_Size=1)))
    assert bases.read_need(str(d / "Storm.duf")).morphs == {"wind front"}
    (d / "Reset.duf").write_text(json.dumps(_options(Top_Down=0, Bow_Size=0)))
    assert bases.read_need(str(d / "Reset.duf")).morphs == {"top down", "bow size"}
    ix.replace_library_assets(ix.add_library(str(tmp_path / "lib")), scan_root(str(tmp_path / "lib")))
    finder = bases.Finder(ix)

    def base(name):
        row = _rows(ix, name)[0]
        status, found, _why, _others = finder.find(row, bases.read_need(row.primary_path))
        return _file(found[0]) if status == "ready" else status
    assert [base(n) for n in ("Shoulder Free", "Storm", "Reset")] == ["Top", "Skirt", "Top"]
    assert base("Fancy Bow") == "unknown"               # both pieces have a bow: not guessed
    outfit = _rows(ix, "!Night Set")[0]                 # its maker made this one for the whole outfit
    ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.fits_path', ?) WHERE primary_path LIKE '%Reset.duf'",
                    (outfit.primary_path,))
    ix._json_cache.clear()
    assert base("Reset") == "!Night Set"
    listed = {_file(ix.get(i)) for i in bases.styles_of(ix, _rows(ix, "Skirt")[0])}
    assert "Storm" in listed and "Shoulder Free" not in listed


def test_a_shape_for_a_pair_goes_on_both_sides(lib):
    ix, res = lib
    (g,), plain = bases.plan(ix, _rows(ix, "Big Hoops"), res)
    assert [_file(b) for b in g.bases] == ["Hoop Earring G9 L", "Hoop Earring G9 R"] == g.variations[0].nodes and not plain
    assert bases.job_set(g, g.variations)["any"]
    (g,), _ = bases.plan(ix, _rows(ix, "Big Bangle"), res)
    assert [_file(b) for b in g.bases + g.other] == ["Bangle Left", "Bangle Right"] and len(g.bases) == 1
    (g,), _ = bases.plan(ix, _rows(ix, "Big Hoop R"), res)
    assert [_file(b) for b in g.bases] == ["Hoop Earring G9 R"] and not g.other          # it says its side
