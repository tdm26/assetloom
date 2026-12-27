"""Filters typed in the search box do what they say, and none is ignored."""
import json

from assetloom.db import Index
from assetloom.query import parse
from assetloom.scanner import scan_root


def make(tmp_path):
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    for path, kind, author in (("People/Genesis 9/Clothing/Meshed/Red Dress/Red Dress.duf", "wearable", "Anna"),
                               ("People/Genesis 9/Clothing/Fred/Blue Dress/Blue Dress.duf", "wearable", "Fred"),
                               ("People/Genesis 9/Poses/Anna/Sitting Down/Sitting Down.duf", "preset_pose", "Anna"),
                               ("Props/Anna/Chair/Chair.duf", "prop", "Anna")):
        f = root / path
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"asset_info": {"type": kind, "contributor": {"author": author}}, "scene": {}}))
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    return ix


def test_what_they_find(tmp_path):
    ix = make(tmp_path)
    ids = {r.name: r.id for r in ix.search("")}
    assert set(ids) == {"Red Dress", "Blue Dress", "Sitting Down", "Chair"}, ids

    def find(text, **k):
        got = sorted(r.name for r in ix.search(text, **k))
        assert got == sorted(r.name for r in ix.search(text, lazy=True, **k)), text
        return got
    ix.search("", lazy=True)                    # the list by name is known: lists are laid over each other then
    assert find("type:prop") == find("cat:prop") == ["Chair"] and find("type:nothing") == []
    assert find("author:red") == ["Blue Dress"], "Fred, and not every item with \"red\" in its other details"
    assert find("author:anna") == ["Chair", "Red Dress", "Sitting Down"]
    assert find("maker:meshed") == find("vendor:meshed") == ["Red Dress"] and find("maker:fred") == ["Blue Dress"]
    # left out
    assert find("-cat:pose") == ["Blue Dress", "Chair", "Red Dress"] and find("dress -maker:fred") == ["Red Dress"]
    assert find('-in:"Red Dress" -type:pose') == ["Blue Dress", "Chair"] and find("-dress") == ["Chair", "Sitting Down"]
    ix.set_favorite(ids["Sitting Down"], True)
    ix.set_rating(ids["Chair"], 5)
    assert find("-is:fav") == ["Blue Dress", "Chair", "Red Dress"] and find("-rating>=4 -cat:wardrobe") == ["Sitting Down"]
    # with a colon before the sign, as people type it
    assert find("rating:>=4") == ["Chair"] and find("size:<1mb") == sorted(ids) and find("size:>1mb") == []
    with ix.conn:
        ix.conn.executemany("INSERT INTO asset_memory VALUES (?, 0, ?)", [(ids["Red Dress"], 2 * 1024 ** 3), (ids["Chair"], 5 * 1024 ** 2)])
        ix.conn.executemany("INSERT INTO missing_files (asset_id, n, refs, needs, mtime, checked) VALUES (?, ?, 0, '[]', 0, 0)", [(ids["Sitting Down"], 2), (ids["Chair"], 0)])
    assert find("memory>1gb") == find("gpu:>1gb") == ["Red Dress"] and find("memory<200mb") == ["Chair"]
    assert find("is:missing") == ["Sitting Down"] and find("is:complete") == ["Chair"]
    ix.set_adult(ids["Red Dress"], True)
    assert find("is:adult") == ["Red Dress"] == find("is:adult", adult="hide") and "Red Dress" not in find("-is:adult")


def test_how_they_are_read():
    assert parse("-dirty").exclude == ["dirty"] and not parse("-dirty").without
    assert parse('-in:"My Things"').without == ['in:"My Things"'] and parse("-newer:x").errors
    assert parse('"size:>5mb"').phrases == ["size:>5mb"]


def test_what_a_figure_can_wear(tmp_path):
    """fits: is wider than figure:, since Genesis 8 and 8.1 share their clothing and some of it is for women and men."""
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    for i, who in enumerate(("Genesis 9", "Genesis 8 Female", "Genesis 8.1 Female", "Genesis 8 Male", "Genesis 8")):
        f = root / "People" / who / "Clothing" / "V" / ("Coat%s" % "ABCDE"[i]) / ("Coat%s.duf" % "ABCDE"[i])
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    ix = Index(str(tmp_path / "l.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    ix.search("", lazy=True)
    for text, want in (("fits:g8f cat:wardrobe", "BCE"), ('fits:"Genesis 8.1 Male" cat:wardrobe', "DE"), ("fits:g9", "A"),
                       ("figure:g8f cat:wardrobe", "B"), ("cat:wardrobe -fits:g8", "A"), ("fits:g8f fits:g8m", "E")):
        for lazy in (False, True):
            got = "".join(sorted(r.name[4:] for r in ix.search(text, lazy=lazy)))
            assert got == want, (text, lazy, got)
            # the "Fits" box above the list
            assert "".join(sorted(r.name[4:] for r in ix.search("", figure="Genesis 8 Female", lazy=lazy))) == "BCE"
