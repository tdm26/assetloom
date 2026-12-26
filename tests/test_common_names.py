"""A name that many products of a library use says nothing by itself."""
import json

from assetloom import naming
from assetloom.db import Index
from assetloom.scanner import scan_root


def _lib(tmp_path, who):
    root = tmp_path / "lib"
    (root / "data" / "Vendor").mkdir(parents=True)
    for n in who:
        base = root / "People" / "Genesis 9" / "Characters" / "Vendor" / n
        for f, kind in (("Clothes/OutfitFull.duf", "wearable"), ("Render Lighting/Dome Reset Intensity.duf", "preset_render_settings"),
                        ("Clothes/%s Coat.duf" % n, "wearable")):
            (base / f).parent.mkdir(parents=True, exist_ok=True)
            (base / f).write_text(json.dumps({"asset_info": {"type": kind}, "scene": {}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    return ix


def test_the_product_goes_in_front(tmp_path):
    ix = _lib(tmp_path, ("Zara", "Mirabel", "Quinta", "Ottilie", "Wenda"))
    names = {r.name for r in ix.search("")}
    assert {"Zara OutfitFull", "Wenda OutfitFull", "Zara Dome Reset Intensity", "Zara Coat"} <= names and "OutfitFull" not in names
    r = next(r for r in ix.search("") if r.name == "Zara OutfitFull")
    assert r.meta["own_name"] == "OutfitFull"               # what it is called in a scene


def test_a_name_that_few_have_stays(tmp_path):
    ix = _lib(tmp_path, ("Zara", "Mirabel"))
    assert "OutfitFull" in {r.name for r in ix.search("")}


def test_the_folder_says_which_part_it_is_for():
    known = frozenset(("blood orange",))
    f = lambda *folders, **k: naming.full_name("Blood Orange", folders, known=known, **k)
    assert f("People", "Zara G9", "MATS", "Lips") == "Zara G9 Lips Blood Orange"
    assert f("People", "Zara G9", "Materials", fits="Zara Belt") == "Zara G9 Blood Orange"
    assert f("Poses", "Blow", "02 Transition", product="Kitchen Poses") == "Kitchen Poses 02 Transition Blood Orange"
    assert f("People", "Zara G9", "Gloss Pack", common=frozenset(("gloss pack",))) == "Zara G9 Blood Orange"


def test_a_folder_in_many_products_is_no_product():
    paths = [("People", "Mina %s" % n, "Dye Colors", "Step2 Tip Colors") for n in "Abel Bert Cato Dora Emil".split()]
    assert naming.common_folders(paths) == {"dye colors", "step2 tip colors"}
    assert naming.common_folders(paths[:3]) == frozenset()
