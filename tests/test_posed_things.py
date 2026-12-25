"""The pose of a thing (an open door) brings the thing, as a material does. A person's pose never does."""
import json
import os

import pytest

from assetloom import bases, missing
from assetloom.db import Index
from assetloom.scanner import scan_root


def _prop(name):
    d = "/data/V/%s/%s/%s.dsf" % (name, name, name)
    return {"asset_info": {"type": "prop"}, "scene": {"nodes": [{"id": name, "url": d + "#" + name, "geometries": [{"id": "g"}]}],
                                                      "materials": [{"geometry": "#g", "groups": ["Wood"]}]}}


def _pose(*names, type_="preset_pose"):
    return {"asset_info": {"type": type_}, "scene": {"animations": [
        {"url": "name://@selection%s:?rotation/y/value" % ("/" + n if n else ""), "keys": [[0, 90]]} for n in names]}}


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"

    def put(rel, data):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(json.dumps(data))
    for n in ("Cabinet", "Chair"):
        put("data/V/%s/%s/%s.dsf" % (n, n, n), {})
        put("Props/V/%s/%s.duf" % (n, n), _prop(n))
    put("Props/V/Cabinet/Poses/Door Open.duf", _pose("Door_L"))                 # told by the product file
    put("Props/V/Chair/Poses/Chair Tilted.duf", _pose("Chair"))                 # told by its name
    put("Props/V/Chair/Poses/Lid Up.duf", _pose("Lid"))                         # nothing tells whose lid
    put("Props/V/Chair/Poses/Sit Down.duf", _pose("Chair", "hip", "lThighBend"))      # a person on the chair
    put("Props/V/Chair/Materials/Chair Red.duf", {"asset_info": {"type": "preset_material"},
                                                  "scene": {"materials": [{"groups": ["Wood"]}]}})
    put("Props/V/Cabinet/Poses/Right Door CLOSED.duf", _pose(""))               # the door has to be selected
    # one position for all earrings; its product file names only one of them
    for n in ("Star", "Moon"):
        put("People/Genesis 9/Accessories/V/Earrings/%s.duf" % n, _prop(n))
    put("People/Genesis 9/Accessories/V/Earrings/Positions/Left Ear 1.duf", _pose(""))
    # pins for a hair: the product file names the hair
    put("People/Genesis 9/Hair/V/Pro Hair/Pro Hair.duf", dict(_prop("Pro Hair"), asset_info={"type": "wearable"}))
    put("People/Genesis 9/Hair/V/Pro Hair/Clips/Clip.duf", _prop("Clip"))
    put("People/Genesis 9/Hair/V/Pro Hair/Clips/Poses/Put In Front.duf", _pose("pin"))
    put("People/Genesis 9/Hair/V/Pro Hair/Styles/Swept Back.duf", _pose("Front1"))
    put("People/Genesis 9/Poses/V/Standing.duf", _pose("", "l_thigh"))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    for name, key in (("Cabinet.duf", "item_id"), ("Door Open.duf", "fits_item"), ("Door CLOSED.duf", "fits_item"),
                      ("Star.duf", "item_id"), ("Left Ear 1.duf", "fits_item"), ("Pro Hair.duf", "item_id"),
                      ("Put In Front.duf", "fits_item"), ("Swept Back.duf", "fits_item")):
        ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.%s', ?) WHERE primary_path LIKE ?" % key,
                        ("/V/Hair" if name[:2] in ("Pr", "Pu", "Sw") else "/V/Star" if name[0] in "SL" else "/V/Cabinet", "%" + name))
    ix._json_cache.clear()
    return ix, missing.Resolver([str(root)])


def _file(r):
    return os.path.basename(r.primary_path)[:-4]


def _rows(ix, *names):
    return [next(r for r in ix.search("") if _file(r) == n) for n in names]


def test_a_pose_brings_its_thing(lib):
    ix, res = lib
    groups, plain = bases.plan(ix, _rows(ix, "Door Open", "Chair Tilted", "Lid Up", "Sit Down", "Standing", "Right Door CLOSED",
                                         "Left Ear 1", "Put In Front", "Swept Back"), res)
    assert [([_file(b) for b in g.bases], [_file(v.row) for v in g.variations]) for g in groups] == [
        (["Cabinet"], ["Door Open"]), (["Chair"], ["Chair Tilted"]), (["Pro Hair"], ["Swept Back"])]
    assert [_file(r) for r in plain] == ["Lid Up", "Sit Down", "Standing", "Right Door CLOSED", "Left Ear 1", "Put In Front"]
    assert [bases.pose_of_a_thing(r) for r in _rows(ix, "Door Open", "Standing", "Chair")] == [True, False, False]


def test_with_a_color_it_is_one_job(lib):
    ix, res = lib
    (g,), plain = bases.plan(ix, _rows(ix, "Chair Tilted", "Chair Red"), res)
    assert plain == [] and [_file(b) for b in g.bases] == ["Chair"]
    (look,) = bases.job_set(g, g.variations, True)["looks"]
    assert [(x["asset"]["own_name"], x["pose"]) for x in look] == [("Chair Red", False), ("Chair Tilted", True)]
