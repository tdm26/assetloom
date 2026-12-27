"""Makers write words together ("GoldBikini", "Folder05"), people type them apart, and the other way around."""
import json

from assetloom import spelling
from assetloom.db import Index
from assetloom.scanner import scan_root


def test_apart():
    a = spelling.apart
    assert a("FSD GoldBikini 009", "E:\\Lib\\FSD_GoldBikini_009") == "Gold Bikini"
    assert a("Black", "/lib/Clothing/SuperJeans/") == "Super Jeans"
    assert a("Gold Bikini", "/lib/GoldBikini") == ""        # found by its words already
    assert a("dForce Hair 3Delight") == "" == a("TSO 01") == a("Lv2 Ring")


def make(tmp_path):
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    for name in ("FSD_GoldBikini_009", "Red Dress Genesis 9", "Shelf Folder05", "Z HighHeels", "Lv2 Wristband", "Plain Hat"):
        d = root / "Props" / "Maker"
        d.mkdir(parents=True, exist_ok=True)
        (d / (name + ".duf")).write_text(json.dumps({"asset_info": {"type": "prop"}, "scene": {}}), encoding="utf-8")
    ix = Index(str(tmp_path / "l.db"))
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root)))
    return ix


def find(ix, text):
    return {r.name for r in ix.search(text=text)}


ASKED = {"fsd gold bikini 009": "009", "bikini": "009", "genesis9 dress": "Dress", "folder 05": "Folder05", "folder05 shelf": "Folder05",
         "heels": "HighHeels", "high heels": "HighHeels", "lv 2 wristband": "Lv2", "-gold hat": "Plain Hat"}


def test_found_either_way(tmp_path):
    ix = make(tmp_path)
    for text, name in ASKED.items():
        got = find(ix, text)
        assert len(got) == 1 and name in got.pop(), (text, find(ix, text))
    aid = next(r.id for r in ix.search(text="heels"))
    ix.set_tags(aid, "party")                    # the words are written again, and are all still there
    assert find(ix, "heels party") == find(ix, "heels") != set()


def test_a_library_from_an_older_version_gets_the_words_once(tmp_path):
    ix = make(tmp_path)
    with ix.conn:
        ix.conn.execute("UPDATE assets_fts SET subtype = 'Prop'")
    assert not ix.sped_up() and find(ix, "heels") == set()
    ix.speed_up()
    assert ix.sped_up() and len(find(ix, "heels")) == 1
    assert ix.conn.execute("SELECT COUNT(*), COUNT(DISTINCT id) FROM assets_fts").fetchone()[:] == (6, 6)


def test_a_mistake_that_is_a_word_too_is_corrected_by_the_other_words(tmp_path):
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    (root / "Props").mkdir()
    for name in ["Dark Princess Boots", "Ghost Boos", "Kitchen Beach", "Sunny Beach", "Office Bench", "Red Couch", "Blue Pouch"] + [
            "Hiking Boots %d" % i for i in range(12)]:
        (root / "Props" / (name + ".duf")).write_text(json.dumps({"asset_info": {"type": "prop"}, "scene": {}}), encoding="utf-8")
    ix = Index(str(tmp_path / "l.db"))
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root)))
    assert ix.corrected("dark princess boos") == "dark princess boots"
    assert ix.corrected("office bech") == "office bench"        # "beach" is more common, but not with "office"
    assert ix.corrected("ghost boos") == "" == ix.corrected("blue couch")       # both are real words: nothing is made up
