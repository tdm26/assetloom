"""Surprise me: hair, clothing and shoes from the library for the person in the outfit bar."""
import json
import random
import types

from assetloom import suggest


def _rows(*paths):
    return [types.SimpleNamespace(id=p, name=p.rsplit("/", 1)[-1], primary_path="C:\\Lib\\People\\Genesis 9\\" + p.replace("/", "\\") + ".duf")
            for p in paths]


def names(rows):
    return [r.name for r in rows]


def test_what_goes_on_together():
    sets = dict((names(some)[0], (names(some), shod)) for some, shod in suggest.clothing_sets(_rows(
        "Clothing/A/Coat Set/Coat !All", "Clothing/A/Coat Set/Coat Top", "Clothing/A/Coat Set/Coat Shoes",
        "Clothing/B/Beach/Beach Top", "Clothing/B/Beach/Beach Top Open", "Clothing/B/Beach/Beach Shorts", "Clothing/B/Beach/Beach Hat",
        "Clothing/C/Lace/Lace Top", "Clothing/C/Lace/Lace Bottom", "Clothing/C/Lace/Lace Lingerie",
        "Clothing/D/Pumps/Red Pumps", "Clothing/E/Gloves/Long Gloves", "Clothing/F/Dress/Red Dress", "Clothing/F/Dress/Red Dress Prop",
        "Anatomy/Clothing/X/Thing")))
    assert sets == {"Coat !All": (["Coat !All"], True), "Beach Top": (["Beach Top", "Beach Shorts", "Beach Hat"], False),
                    "Lace Lingerie": (["Lace Lingerie"], False), "Red Dress": (["Red Dress"], False)}


def test_a_pick_is_complete():
    cloth = _rows("Clothing/A/Skirt/Long Skirt", "Clothing/B/Shirt/White Shirt", "Clothing/C/Pumps/Pump Left", "Clothing/C/Pumps/Pump Right")
    pool = suggest.Pool(cloth, _rows("Hair/V/Bob/Bob Hair", "Hair/V/Bob/Bob Hair Cap", "Anatomy/Hair/Chest"))
    for seed in range(6):
        got = names(pool.pick({"hair", "clothing", "shoes"}, random.Random(seed)))
        assert sorted(got) == ["Bob Hair", "Long Skirt", "Pump Left", "Pump Right", "White Shirt"], got
    assert names(pool.pick({"hair"})) == ["Bob Hair"]
    assert suggest.Pool([], []).pick({"hair", "clothing", "shoes"}) == []


def test_a_folder_that_says_for_whom_it_is():
    rows = _rows("Male/Clothing/A/Suit", "Female/Clothing/B/Dress", "Clothing/C/Robe")
    assert sorted(names(s)[0] for s, _ in suggest.Pool(rows, [], "f").sets) == ["Dress", "Robe"]


def test_poses_for_one_person_on_the_floor():
    rows = _rows("Poses/Z/01 Full Body/Z Full 01 G9F Standing", "Poses/Z/02 Top/Z Top 01 G9F Standing", "Poses/Z/01 Full Body/Z Full 02 G9F Sitting",
                 "Poses/W/Stylized Walking/Feminine/03", "Poses/W/Stylized Walking/Masculine/03", "Poses/L/Stand - Male & Female F",
                 "Poses/L/Standing On Chair", "Poses/B/Base Pose 1 Walking", "Clothing/C/Coat/Poses/Coat Standing Dress")
    for r in rows:
        r.subtype = "Pose"
    assert sorted(names(sum(suggest.poses(rows, "f"), []))) == ["03", "Base Pose 1 Walking", "Z Full 01 G9F Standing"]
    assert any(r.primary_path.endswith("Masculine\\03.duf") for r in sum(suggest.poses(rows, "m"), []))
    assert len(sum(suggest.poses(rows), [])) == 4


def test_a_pose_file_is_read_before_it_is_offered(tmp_path):
    def pose(name, bones, hip=-3.0, keys=1):
        urls = ["name://@selection/%s:?rotation/x/value" % b for b in bones] + ["name://@selection/hip:?translation/y/value"]
        p = tmp_path / "Poses" / name / (name + " Standing.duf")
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"scene": {"animations": [{"url": u, "keys": [[k, hip] for k in range(keys)]} for u in urls]}}))
        return types.SimpleNamespace(id=name, name=name, primary_path=str(p), subtype="Pose")
    whole, g8 = ["l_thigh", "r_thigh", "l_upperarm", "r_upperarm"], ["lThighBend", "rThighBend", "lShldrBend", "rShldrBend"]
    good = [pose("New", whole), pose("Old", g8)]
    bad = [pose("Waist", whole[2:]), pose("Low", whole, hip=-60), pose("Moves", whole, keys=30)]
    lost = types.SimpleNamespace(id="x", name="x", primary_path=str(tmp_path / "Poses" / "Lost" / "Lost Standing.duf"), subtype="Pose")
    assert {r.id for r in suggest.some_poses(good + bad + [lost])} == {"New", "Old"}
    assert len(suggest.some_poses(good, most=1)) == 1
    pool = suggest.Pool([], [], poses=good)
    assert pool.pick({"pose"})[0] in good and pool.pick({"hair"}) == []
