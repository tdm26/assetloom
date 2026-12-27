"""New clothing, hair and props are in the list while the scan still goes through the rest; the end result is the
same as that of a full scan."""
import os

import pytest

from assetloom import scanner
from assetloom.db import Index
from assetloom.listing import Listing


def put(root, rel, kind):
    p = root / (rel + ".duf")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"asset_info":{"type":"%s"}}' % kind)
    return str(p)


def state(ix):
    return sorted(tuple(r) for r in ix.conn.execute(
        "SELECT primary_path, type, subtype, name, files, preview, size, mtime, meta, COALESCE(adult, 0) FROM assets"))


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"
    (root / "Runtime").mkdir(parents=True)
    put(root, "People/Genesis 9/Clothing/Maker/Coat/Coat", "wearable")
    put(root, "People/Genesis 9/Clothing/Maker/Coat/Materials/Red", "preset_material")
    ix = Index(str(tmp_path / "db.sqlite"))
    n = ix.add_library(str(root))
    listing = Listing(str(root))
    ix.replace_library_assets(n, scanner.scan_root(str(root), listing=listing))
    return root, ix, n, listing


def scan(ix, n, root, listing):
    seen = []

    def early(some):
        seen.append(ix.add_early(n, some))
        seen.append([r[0] for r in ix.conn.execute("SELECT primary_path FROM assets ORDER BY primary_path")])
        seen.append([r[0] for r in ix.conn.execute("SELECT primary_path FROM assets WHERE adult = 1")])
    got = scanner.scan_root(str(root), listing=listing, early=early)
    if got is not None:
        ix.replace_library_assets(n, got, quick=True)
    return seen


def test_new_items_first_and_the_same_in_the_end(lib, tmp_path):
    root, ix, n, listing = lib
    before = {r[0] for r in ix.conn.execute("SELECT primary_path FROM assets")}
    here = "People/Genesis 9/Clothing/Maker/Nude Dress/"
    dress = put(root, here + "Dress", "wearable")
    shoes = put(root, here + "01", "wearable")
    red = put(root, here + "Materials/Red", "preset_material")
    lamp = put(root, "Props/Maker/Lamp", "prop")
    count, first, adult = scan(ix, n, root, listing)
    assert count == 3 and set(first) - before == {dress, shoes, lamp}       # the style waits
    assert sorted(ix.new_daz) == sorted([dress, shoes, red, lamp]) and ix.last_diff >= 4
    assert set(adult) == {r[0] for r in ix.conn.execute(
        "SELECT primary_path FROM assets WHERE adult = 1 AND primary_path IN (?,?,?)", (dress, shoes, lamp))}
    whole = Index(str(tmp_path / "whole.sqlite"))
    m = whole.add_library(str(root))
    whole.replace_library_assets(m, scanner.scan_root(str(root)))
    assert state(ix) == state(whole)
    words = "SELECT f.name, f.tags, f.dir FROM assets_fts f JOIN assets a ON a.id = f.id ORDER BY f.id"
    assert [tuple(r) for r in ix.conn.execute(words.replace("f.tags, ", ""))] == \
        [tuple(r) for r in whole.conn.execute(words.replace("f.tags, ", ""))]
    assert ix.conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0] == len(state(ix))
    assert scan(ix, n, root, listing) == []                                  # nothing new: nothing first


def test_only_new_items_and_not_in_folders_taken_out(lib):
    root, ix, n, listing = lib
    coat = ix.conn.execute("SELECT id FROM assets WHERE primary_path LIKE '%Coat.duf'").fetchone()[0]
    lamp = put(root, "Props/Maker/Lamp", "prop")
    ix.replace_library_assets(n, scanner.scan_root(str(root), listing=listing), quick=True)
    ix.hide_dir(os.path.dirname(lamp))
    chair = put(root, "Props/Maker/Chair", "prop")
    os.remove(root / "People/Genesis 9/Clothing/Maker/Coat/Materials/Red.duf")
    hat = put(root, "People/Genesis 9/Clothing/Maker/Coat/Hat", "wearable")
    count, first, _adult = scan(ix, n, root, listing)
    assert count == 2 and hat in first and len(first) == 5                   # what is gone goes at the end
    assert ix.conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 4
    shown = {ix.get(i).primary_path for i in ix.search(lazy=True).ids}
    assert hat in shown and not shown & {lamp, chair}
    assert ix.conn.execute("SELECT id FROM assets WHERE primary_path LIKE '%Coat.duf'").fetchone()[0] == coat
