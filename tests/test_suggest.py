"""Surprise me: hair, clothing and shoes from the library for the person in the outfit bar."""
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
