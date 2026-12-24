"""The list in Blender's sidebar shows what the app shows. Its Library class needs no Blender."""
import ast
import json
import os
import sqlite3

import pytest

from assetloom.db import Index
from assetloom.scanner import scan_root

ADDON = os.path.join(os.path.dirname(__file__), "..", "hosts", "blender", "assetloom_bridge", "__init__.py")


@pytest.fixture
def panel(tmp_path):
    tree = ast.parse(open(ADDON, encoding="utf-8").read())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Library")
    names = {"os": os, "json": json, "sqlite3": sqlite3, "home_dir": lambda: str(tmp_path)}
    exec(compile(ast.Module([cls], []), ADDON, "exec"), names)
    lib = tmp_path / "lib" / "People" / "Genesis 9" / "Clothing" / "Set"
    lib.mkdir(parents=True)
    for n in ("Coat", "Coat (2)", "Hat", "Scarf"):
        (lib / (n + ".duf")).write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    ix = Index(str(tmp_path / "library.sqlite"))
    ix.replace_library_assets(ix.add_library(str(tmp_path / "lib")), scan_root(str(tmp_path / "lib")))
    return names["Library"](), ix, tmp_path


def shown(lib, text=""):
    out = lib.search(text, "ALL", "ALL", False)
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
    c.execute("DROP INDEX IF EXISTS ix_user_hidden")
    c.execute("ALTER TABLE user_data DROP COLUMN hidden")
    c.commit()
    c.close()
    assert len(shown(lib)) == 4
