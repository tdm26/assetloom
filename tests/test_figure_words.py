"""A Genesis figure in the search box: "g9 hair" and "genesis 9 hair" are the same question."""
import json

from assetloom import spelling
from assetloom.db import Index
from assetloom.scanner import scan_root


def make(tmp_path):
    root = tmp_path / "lib"
    (root / "data").mkdir(parents=True)
    for path in ("People/Genesis 9/Hair/Ada/Ada Hair.duf", "People/Genesis 8 Female/Hair/Mia/Mia Hair.duf",
                 "People/Genesis 8.1 Female/Hair/Zoe/Zoe Hair.duf", "People/Genesis 8 Male/Hair/Tom/Tom Hair 9.duf",
                 "People/Genesis 8 Female/Hair/Eva/Eva Hair fits G9.duf", "Props/Bows/Bow Hair for Genesis 9.duf",
                 "Props/Loose/Loose Hair.duf"):
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    # what its product is called names both figures, the hair is for one of them
    ix.conn.execute("UPDATE assets_fts SET subtype = subtype || ' Mia Hair for Genesis 9 and 8 Female' WHERE name = 'Mia Hair'")
    return ix, lambda q: {r.name.split()[0] for r in ix.search(q)}


def test_every_spelling_finds_the_same(tmp_path):
    ix, find = make(tmp_path)
    for q in ("g9", "G9 hair", "hair genesis 9", "genesis9", "genesis-9 hair", "gen 9"):
        assert find(q) == {"Ada", "Eva", "Bows"}, q
    for q in ("g8f", "genesis 8 female hair", "genesis 8f", "g8 female"):
        assert find(q) == {"Mia", "Eva", "Zoe"}, q          # what fits 8 fits 8.1
    assert find("genesis 8.1 female") == find("g8.1f") == find("g81f") == {"Zoe"}
    assert find("g8 hair") == {"Mia", "Eva", "Zoe", "Tom"} and find("g8m") == {"Tom"}
    assert find("mia g9") == set() and find("g3f") == set()


def test_together_with_or_and_without(tmp_path):
    ix, find = make(tmp_path)
    assert find("g9 or g8m") == {"Ada", "Eva", "Bows", "Tom"} and find("zoe|g8m") == {"Zoe", "Tom"}
    assert find("hair -g9") == {"Mia", "Zoe", "Tom", "Loose"}
    ix.fuzzy = False
    assert "Ada" not in find("g9")                          # letter by letter
    assert spelling.figure(["bag", "9"]) is None and spelling.figure(["genesis"]) is None
    assert spelling.figure("genesis 9 female dress".split())[2] == ["dress", "female"]


def test_what_someone_does_in_every_form():
    assert '"kiss"' in spelling.expand(["kissing"]) and '"sits"' in spelling.expand(["sitting"])
    assert '"danc"' not in spelling.expand(["dancing"]) and '"dance"' in spelling.expand(["dancing"])
    assert not any(x in spelling.expand([w]) for w, x in (("bedding", '"bed"'), ("leggings", '"leg"'), ("clothing", '"cloth"')))
    assert "booties" in spelling.other_words("ankle boots") and spelling.other_words("blonde") == ["blond"]
