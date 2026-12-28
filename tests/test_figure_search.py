"""A search for a figure lays lists of ids over each other. It finds what the plain SQL finds, and what changes counts."""
import itertools

import pytest

from assetloom.db import Index
from assetloom.scanner import scan_root


@pytest.fixture
def ix(tmp_path):
    lib = tmp_path / "lib"
    (lib / "data").mkdir(parents=True)
    (lib / "Runtime").mkdir()
    for fig, name in itertools.product(("Genesis 9", "Genesis 8 Female", "Genesis 8 Male", "Genesis 3 Female"),
                                       ("Red Dress", "Blue Shirt", "Long Hair")):
        p = lib / "People" / fig / ("Hair" if "Hair" in name else "Clothing") / "Maker" / name / (name + ".duf")
        p.parent.mkdir(parents=True)
        p.write_text('{"asset_info":{"type":"wearable"}}')
    for n in ("Lamp", "Chair for Genesis 9"):
        p = lib / "Props" / n / (n + ".duf")
        p.parent.mkdir(parents=True)
        p.write_text('{"asset_info":{"type":"prop"}}')
    x = Index(str(tmp_path / "db.sqlite"))
    i = x.add_library(str(lib))
    x.replace_library_assets(i, scan_root(str(lib)))
    x.hide_copies = True
    return x


ASKED = [dict(text=t) for t in ("g9", "genesis 9 dress", "g8f", "dress -g9", "-red g8m", "figure:g9", 'figure:"genesis 8" hair',
                                "gender:female shirt", '"red dress"', "hair or lamp", "clothes g9", "dress -blue -g8f")] + [
    dict(figure="gender:male"), dict(figure="gender:female", text="hair"), dict(figure="Genesis 9"), dict(figure="Genesis 8 Female", text="hair"),
    dict(missing="only"), dict(missing="complete"), dict(missing="own")]


def test_the_same_items_either_way(ix):
    with ix.conn:
        ids = [r[0] for r in ix.conn.execute("SELECT id FROM assets ORDER BY id")]
        ix.conn.executemany("INSERT OR REPLACE INTO missing_files(asset_id, n, refs, needs, mtime, checked) VALUES (?,?,1,'[]',0,0)", [(a, k % 2) for k, a in enumerate(ids[:9])])
    ix._ensure_user(ids[1])
    ix.conn.execute("UPDATE user_data SET miss_ok = 1 WHERE asset_id = ?", (ids[1],))
    ix.conn.commit()
    ix.search(lazy=True, hide_copies=True)              # the whole list is known from here on
    found = 0
    for q in ASKED:
        got = ix.search(lazy=True, hide_copies=True, **q).ids
        assert got == [r.id for r in ix.search(hide_copies=True, **q)], q       # not lazy: the SQL alone
        found += bool(got)
    assert found >= len(ASKED) - 1


def test_a_new_tag_counts_at_once(ix):
    ask = lambda: [r.name for r in ix.search("g9 lamp", lazy=True, hide_copies=True)]       # noqa: E731
    ix.search(lazy=True, hide_copies=True)
    assert ask() == []
    lamp = ix.search("lamp")[0]
    ix.set_tags(lamp.id, "g9")
    assert ask() == [lamp.name]
    other = Index(ix.path if hasattr(ix, "path") else ix.conn.execute("PRAGMA database_list").fetchone()[2])
    other.set_tags(lamp.id, "")                         # written by another connection, such as a scan's
    assert ask() == []
