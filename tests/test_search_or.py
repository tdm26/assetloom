"""Search: "a or b", "a|b" and several tags at once."""
import pytest

from assetloom.db import Index
from assetloom.query import parse
from assetloom.scanner import scan_root

NAMES = ("Black Dress", "White Dress", "Red Dress", "Black Hat", "Sea Bikini", "Pool Swimsuit", "Oak Or Pine")


@pytest.fixture
def index(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("x")      # the folder of a test has the searched words in its name
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in NAMES:
        (lib / (n + ".obj")).write_text("v 0 0 0\n")
    i = Index(str(tmp_path / "x.sqlite"))
    i.replace_library_assets(i.add_library(str(lib)), scan_root(str(lib)))
    return i


@pytest.mark.parametrize("text, found", [
    ("bikini or swimsuit", {"Sea Bikini", "Pool Swimsuit"}),
    ("bikini | swimsuit", {"Sea Bikini", "Pool Swimsuit"}),
    ("black or white dress", {"Black Dress", "White Dress"}),
    ("dress black|white", {"Black Dress", "White Dress"}),
    ("black or white or red dress", {"Black Dress", "White Dress", "Red Dress"}),
    ('"red dress" OR bikini', {"Red Dress", "Sea Bikini"}),
    ("black or white -hat", {"Black Dress", "White Dress"}),
    ("bikini or", {"Sea Bikini"}),                      # still typing
    ("type:model or bikini", set()),                    # a filter is no word: "or" stays a word
    ('"oak or pine"', {"Oak Or Pine"}),
    ("|", set(NAMES)),
])
def test_one_or_the_other(index, text, found):
    assert {r.name for r in index.search(text)} == found


def test_one_of_several_tags(index):
    by = {r.name: r.id for r in index.search("")}
    index.set_tags(by["Black Hat"], "hero, night")
    index.set_tags(by["Red Dress"], "villain")
    assert {r.name for r in index.search("tag:hero,villain")} == {"Black Hat", "Red Dress"}
    assert {r.name for r in index.search("tag:hero tag:night")} == {"Black Hat"}


def test_other_searches_stay_as_they_were():
    q = parse('oak floor type:material rating>=4 -sitting "old wood"')
    assert (q.words, q.phrases, q.exclude, q.either) == (["oak", "floor"], ["old wood"], ["sitting"], [])
