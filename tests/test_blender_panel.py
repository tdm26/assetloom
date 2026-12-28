"""The list in Blender's sidebar shows what the app shows. Its Library class needs no Blender."""
import ast
import json
import os
import re
import sqlite3
import threading
import time

import pytest

from assetloom import query, spelling
from assetloom.db import Index
from assetloom.scanner import scan_root

ADDON = os.path.join(os.path.dirname(__file__), "..", "hosts", "blender", "assetloom_bridge", "__init__.py")


@pytest.fixture
def panel(tmp_path):
    tree = ast.parse(open(ADDON, encoding="utf-8").read())
    cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in ("Library", "Finder")]
    names = {"os": os, "re": re, "json": json, "Query": query.Query, "fts_terms": query.fts_terms,
             "parse_query": query.parse, "expand": spelling.expand, "figure": spelling.figure, "sqlite3": sqlite3, "threading": threading, "time": time, "home_dir": lambda: str(tmp_path)}
    exec(compile(ast.Module(cls, []), ADDON, "exec"), names)
    lib = tmp_path / "lib" / "People" / "Genesis 9" / "Clothing" / "Set"
    lib.mkdir(parents=True)
    for n in ("Coat", "Coat (2)", "Hat", "Scarf"):
        (lib / (n + ".duf")).write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    ix = Index(str(tmp_path / "library.sqlite"))
    ix.replace_library_assets(ix.add_library(str(tmp_path / "lib")), scan_root(str(tmp_path / "lib")))
    return names["Library"](), ix, tmp_path


def shown(lib, text="", **more):
    out = lib.search(text, "ALL", "ALL", False, **more)
    assert lib.error == ""
    return [a["primary"].replace("\\", "/").rsplit("/", 1)[1][:-4] for a in out]


def test_removed_items_and_copies_are_left_out(panel):
    lib, ix, _home = panel
    assert shown(lib) == ["Coat", "Hat", "Scarf"]
    hat = next(r.id for r in ix.search() if r.primary_path.endswith("Hat.duf"))
    ix.set_mark([hat], "hidden", True)
    assert shown(lib) == ["Coat", "Scarf"] and shown(lib, "hat") == []
    ix.set_mark([hat], "hidden", False)
    assert shown(lib, "hat") == ["Hat"]


def test_adult_choice_of_the_app(panel):
    lib, ix, home = panel
    scarf = next(r.id for r in ix.search() if r.primary_path.endswith("Scarf.duf"))
    with ix.conn:
        ix.conn.execute("UPDATE assets SET adult = 1 WHERE id = ?", (scarf,))
    assert shown(lib) == ["Coat", "Hat", "Scarf"] and not any(a["no_picture"] for a in lib.results)
    (home / "settings.json").write_text(json.dumps({"adult_filter": "blur"}))
    assert shown(lib) == ["Coat", "Hat", "Scarf"] and [a["no_picture"] for a in lib.results] == [False, False, True]
    (home / "settings.json").write_text(json.dumps({"adult_filter": "hide"}))
    assert shown(lib) == ["Coat", "Hat"]


def test_library_of_an_older_app(panel, tmp_path):
    lib, ix, _home = panel
    ix.conn.close()
    c = sqlite3.connect(tmp_path / "library.sqlite")
    c.execute("DROP TABLE asset_copies")
    c.execute("DROP TABLE IF EXISTS missing_files")
    c.execute("DROP TABLE assets_fts")
    c.execute("DROP INDEX IF EXISTS ix_user_hidden")
    c.execute("ALTER TABLE user_data DROP COLUMN hidden")
    c.commit()
    c.close()
    assert len(shown(lib)) == 4 and shown(lib, "oa genesis") == ["Coat", "Coat (2)"]


def test_the_add_on_searches_like_the_app(panel):
    lib, _ix, _home = panel
    here = os.path.dirname(ADDON)
    for name in ("spelling.py", "query.py"):
        assert open(os.path.join(here, name), encoding="utf-8").read() == \
            open(os.path.join(here, "..", "..", "..", "assetloom", name), encoding="utf-8").read()
    assert shown(lib, "coats") == ["Coat"] and shown(lib, "genesis scarf") == ["Scarf"]
    assert shown(lib, "arf") == [] and shown(lib, '"') == ["Coat", "Hat", "Scarf"]


def test_filters_in_the_search_box(panel):
    lib, ix, _home = panel
    ids = {r.primary_path.rsplit(os.sep, 1)[1][:-4]: r.id for r in ix.search()}
    ix.set_tags(ids["Hat"], "hero, night")
    ix.set_tags(ids["Scarf"], "villain")
    with ix.conn:
        ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.figure', 'Genesis 8 Female') WHERE id = ?",
                        (ids["Scarf"],))
    for text in ("hat or scarf", "coat|scarf", '"scarf"', "genesis -hat", "tag:hero", "tag:hero,villain", "figure:g9",
                 "figure:g8", "figure:g8f", "figure:g8m", "fits:g8f", "fits:g9", 'figure:"genesis 8 female"', "ext:duf hat", "type:daz -coat",
                 "in:clothing scarf", "is:fav", "rating>=1", "has:normal", "res:4k", "coll:none", "author:nobody",
                 'product:"set"', "cat:clothing", "g9", "g8f scarf", "genesis 9 coat"):
        app = [r.primary_path.rsplit(os.sep, 1)[1][:-4] for r in ix.search(text, hide_copies=True)]
        assert sorted(shown(lib, text)) == sorted(app), text
    assert shown(lib, "figure:g8f") == ["Scarf"] and shown(lib, "hat or scarf") == ["Hat", "Scarf"]
    assert lib.not_here("hat tag:x") == "" and "only works" in lib.not_here("hat color:red")
    assert "newer:7d" in lib.not_here("newer:what")


def test_categories_missing_files_and_one_item(panel):
    from assetloom import missing
    lib, ix, _home = panel
    assert shown(lib, category="CLOTHING") == ["Coat", "Hat", "Scarf"] and shown(lib, category="HAIR") == []
    hat = next(r.id for r in ix.search() if r.primary_path.endswith("Hat.duf"))
    missing.store(ix, [(hat, {"missing": ["a", "b"], "refs": 3, "needs": []}, 1.0)])
    lib.search("", "daz", "ALL", False)
    assert [a["lacks"] for a in lib.results] == [0, 2, 0]
    ix.set_mark([hat], "miss_ok", True)             # taken off the missing files in the app
    lib.search("", "daz", "ALL", False)
    assert [a["lacks"] for a in lib.results] == [0, 0, 0]
    assert lib.one(hat)["primary"].endswith("Hat.duf") and lib.one("nothing") is None and len(lib.results) == 3


def answered(finder):
    """What the timer in Blender does, until there is an answer."""
    until = time.monotonic() + 5
    while time.monotonic() < until:
        found = finder.answer()
        if found is not None:
            return found
        time.sleep(0.005)
    raise AssertionError("no answer")


def test_search_runs_beside_blender(panel):
    lib, _ix, home = panel
    names = type(lib).search.__globals__

    def only_in_the_main_thread():
        assert threading.current_thread() is threading.main_thread()
        return str(home)
    names["home_dir"] = only_in_the_main_thread
    finder = names["Finder"]()
    # typed quickly: nothing is searched before the pause, and then only the last word
    for word in ("sc", "sca", "hat"):
        finder.ask(str(home), (word, "ALL", "ALL", False, "ALL"), 0.05)
        assert finder.answer() is None and finder._thread is None
    items, error = answered(finder)
    assert error == "" and [a["name"] for a in items] == ["Hat"] and finder.asked is None


def test_a_search_that_is_overtaken_is_not_shown(panel):
    lib, _ix, home = panel
    names, go, calls = type(lib).search.__globals__, threading.Event(), []
    names["home_dir"] = lambda: str(home)
    search = names["Library"].search

    def slow(self, text, *more):
        calls.append(text)
        if text == "hat":
            go.wait(5)
        return search(self, text, *more)
    names["Library"].search = slow
    finder = names["Finder"]()
    finder.ask(str(home), ("hat", "ALL", "ALL", False, "ALL"))
    assert finder.answer() is None and finder.answer() is None      # the first one is still busy
    finder.ask(str(home), ("scarf", "ALL", "ALL", False, "ALL"))
    go.set()
    assert [a["name"] for a in answered(finder)[0]] == ["Scarf"] and calls == ["hat", "scarf"]


def test_a_search_without_a_library_says_so(panel, tmp_path):
    names = type(panel[0]).search.__globals__
    finder = names["Finder"]()
    finder.ask(str(tmp_path / "nowhere"), ("", "ALL", "ALL", False, "ALL"))
    items, error = answered(finder)
    assert items == [] and "not found" in error
