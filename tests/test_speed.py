"""Lists come in the same order whether a known order is used or SQL sorts them, and the sidebar
fills its folders in when they are opened."""
import os

import pytest

from assetloom import config, missing
from assetloom.db import Index
from assetloom.scanner import scan_root


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "My DAZ 3D Library"
    for d in ("People/Genesis 9/Clothing/V/Dress/Red", "People/Genesis 9/Clothing/V/Dress/Blue", "Props/V/Lamp"):
        for n in ("b Item", "A item", "!c item", "Item (2)", "Item"):
            f = root / d / ("%s.duf" % n)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text('{"asset_info": {"id": "/x.duf", "type": "wearable"}, "scene": {}}')
    (root / "data").mkdir()
    (root / "Runtime").mkdir()
    return root


def fill(ix, root):
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    missing.ensure_table(ix)
    return ix


@pytest.mark.parametrize("hide", [True, False])
@pytest.mark.parametrize("sort", ["name", "newest", "size", "type", "recent", "rating", "product", "added"])
def test_known_order_gives_the_same_list(tmp_path, lib, sort, hide, monkeypatch):
    ix = fill(Index(str(tmp_path / "db.sqlite")), lib)
    ix.hide_copies = hide
    ids = [r[0] for r in ix.conn.execute("SELECT id FROM assets ORDER BY id")]
    for n, i in enumerate(ids[:4]):
        ix._ensure_user(i)
        ix.conn.execute("UPDATE user_data SET last_used=?, rating=? WHERE asset_id=?", (100 + n, n % 3, i))
    ix.conn.executemany("INSERT INTO missing_files (asset_id, n, refs, needs, mtime, checked) VALUES (?,?,1,'[]',1,1)",
                        [(i, n % 2) for n, i in enumerate(ids)])
    ix.conn.executemany("UPDATE assets SET added=? WHERE id=?", [(None if n == 3 else 100 + n % 3, i) for n, i in enumerate(ids)])
    calls = [{}, {"missing": "complete"}, {"missing": "only"}, {"text": "item"}, {"text": "blue"}, {"text": "copies:yes"},
             {"dir_prefix": str(lib / "Props")}]

    def lists():
        out = []
        for kw in calls:
            got = ix.search(lazy=True, sort=sort, hide_copies=hide, **kw)
            names = {r.id: (r.name.strip(" !").lower() if sort in ("name", "recent", "rating") else r.id) for r in got}
            out.append((len(got), [names[i] for i in got.ids] if sort in ("name", "recent", "rating") else set(got.ids)))
        return out
    for s in ("name", "newest", "size", "type"):
        ix.search(lazy=True, sort=s, hide_copies=hide)          # now these orders are known
    fast = lists()
    monkeypatch.setattr(Index, "_in_known_order", lambda *a: None)
    slow = lists()
    if sort in ("recent", "rating"):                             # marked items first, then by name
        slow = [(n, x[:0]) for n, x in slow]
        fast = [(n, x[:0]) for n, x in fast]
    assert fast == slow


def test_recent_and_rating_put_marked_items_first(tmp_path, lib):
    ix = fill(Index(str(tmp_path / "db.sqlite")), lib)
    ids = list(ix.search(lazy=True).ids)
    ix.touch(ids[7])
    ix.touch(ids[3])
    ix.set_rating([ids[5]], 4)
    ix.set_rating([ids[9]], 2)
    r = ix.search(lazy=True, sort="recent").ids
    assert set(r[:2]) == {ids[3], ids[7]} and r[2:] == [i for i in ids if i not in r[:2]]
    r = ix.search(lazy=True, sort="rating").ids
    assert r == [ids[5], ids[9]] + [i for i in ids if i not in (ids[5], ids[9])]


def test_folder_search_uses_literal_names_and_includes_descendants(tmp_path):
    ix = Index(str(tmp_path / "db.sqlite"))
    lib_id = ix.add_library(str(tmp_path))
    ix.hide_copies = True
    folders = ("X:/50%_Fit!", "X:/50%_Fit!/Child", "X:/50%_Fit!\\Other", "X:/50XAFit!/Child", "X:/50%_Fit! 2")
    ix.conn.executemany("INSERT INTO assets (id, library_id, name, dir, added) VALUES (?, ?, ?, ?, ?)",
                        [(str(n), lib_id, str(n), folder, n) for n, folder in enumerate(folders)])
    expected = ["2", "1", "0"]
    for indexed in (False, True):
        if indexed:
            ix.speed_up()
        assert ix.search(dir_prefix="x:/50%_fit!", sort="added", hide_copies=True, lazy=True).ids == expected
        assert [r.id for r in ix.search(dir_prefix="x:/50%_fit!", sort="added")] == expected
    ix.conn.close()


def test_sidebar_folders_are_filled_when_opened(tmp_path, lib, monkeypatch):
    widgets = pytest.importorskip("PySide6.QtWidgets")
    app = widgets.QApplication.instance() or widgets.QApplication([])
    from assetloom.ui import main_window as M
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "db.sqlite"))
    monkeypatch.setattr(M.config, "DB_PATH", str(tmp_path / "db.sqlite"), raising=False)
    w = M.MainWindow.__new__(M.MainWindow)
    widgets.QMainWindow.__init__(w)
    w.index = fill(Index(str(tmp_path / "db.sqlite")), lib)
    w.tree = widgets.QTreeWidget()
    w.tree.itemExpanded.connect(w._fill_node)
    w._later = {}
    lib_id = w.index.libraries()[0]["id"]
    top = widgets.QTreeWidgetItem(w.tree, ["lib"])
    top.setData(0, M.Qt.UserRole, ("lib", lib_id))
    counts = w.index.dir_counts(lib_id)
    w._add_dir_nodes(top, str(lib), counts.keys(), counts)
    assert top.childCount() == 0
    top.setExpanded(True)
    assert [top.child(i).text(0) for i in range(top.childCount())] == ["People  (10)", "Props  (5)"]
    deep = os.path.join(str(lib), "People", "Genesis 9", "Clothing", "V", "Dress", "Red")
    it = w._find_node(("dir", deep))
    assert it is not None and it.text(0) == "Red  (5)" and it.data(0, M.Qt.UserRole) == ("dir", deep)
    assert it.childIndicatorPolicy() != widgets.QTreeWidgetItem.ShowIndicator
    assert w._find_node(("dir", deep + "x")) is None
    app.processEvents()


def test_read_ahead_leaves_the_library_alone(tmp_path):
    from assetloom.__main__ import read_ahead
    from assetloom.db import Index
    p = str(tmp_path / "library.sqlite")
    read_ahead(p)                                   # first start: nothing there, nothing made
    assert not os.path.exists(p)
    Index(p).counts()
    read_ahead(p)
    open(str(tmp_path / "broken.sqlite"), "wb").write(b"not a database" * 100)
    read_ahead(str(tmp_path / "broken.sqlite"))     # the window reports that, not this


def test_own_daz_scripts_do_not_start_a_rescan(tmp_path):
    from types import SimpleNamespace as NS
    from assetloom import watcher as W
    w = W.LibraryWatcher(lambda i: None)
    h = w._handler(3)

    def write(*parts):
        f = tmp_path.joinpath(*parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
        h.on_any_event(NS(event_type="modified", src_path=str(f), dest_path="", is_directory=False))
    write("Scripts", "AssetLoom", "AssetLoom Browser.dsa")
    assert not w._pending
    write("Scripts", "AssetLoom Fan", "x.duf")      # only our own folder is left out
    assert 3 in w._pending


def test_a_scan_that_finds_nothing_keeps_the_saved_counts(tmp_path):
    root = tmp_path / "lib"
    (root / "Props").mkdir(parents=True)
    (root / "Props" / "Chair.duf").write_text('{"asset_info":{"type":"prop"}}')
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(str(root))
    idx.replace_library_assets(lib, scan_root(str(root)))
    idx.warm_counts()
    before = idx._stamp()
    idx.replace_library_assets(lib, scan_root(str(root)))
    assert idx.last_diff == 0 and idx._stamp() == before
    (root / "Props" / "Table.duf").write_text('{"asset_info":{"type":"prop"}}')
    idx.replace_library_assets(lib, scan_root(str(root)))
    assert idx._stamp() != before and idx.counts()["daz"] == 2
    before = idx._stamp()                                  # same number of items, one is different
    os.rename(root / "Props" / "Table.duf", root / "Props" / "Bench.duf")
    idx.replace_library_assets(lib, scan_root(str(root)))
    assert idx._stamp() != before


def test_folder_words_are_read_once_with_the_same_answer():
    """The scan looks at each folder once instead of once per file; the answer must not change."""
    from assetloom import adult, classify, dazmeta, scanner
    paths = ["People/Genesis 8 Female/Poses/V/Golden/Palace Sofa.duf", "People/Genesis 9/Clothing/V/Coat/Red.duf",
             "Props/V/New/gens 1.duf", "Props/V/Nude Lips/Makeup 01.duf", "Props/V/Nude/a.duf", "a.duf",
             "Runtime/libraries/pose/V/g8f hair.duf", "People/V/LeonRE9G9/light one.duf", "Props/Starlight13/x.duf"]
    for p in paths:
        folder, _, name = p.rpartition("/")
        assert adult._path_is_adult(folder, name, ("V", None)) == adult.is_adult(p, "V", None), p
    assert [classify.daz_category("/" + p, None) for p in paths[:2] + paths[-1:]] == ["Pose", "Wardrobe", "Prop"]
    assert classify.daz_category("/x/y/light one.duf", None) == "Light"
    assert [dazmeta.figure_from_text(p) for p in paths[:2]] == ["Genesis 8 Female", "Genesis 9"]
    assert dazmeta.figure_from_text("Props/V/LeonRE9G9/a.duf") == "Genesis 9"
    assert dazmeta.figure_from_text("Props/LeonRE9G9/Victoria 4.duf") == "Victoria 4"     # the surer of the two
    for n in ("a.duf", "a.tar.gz", ".hidden", "..a.b", "none", "end.", "..."):
        assert scanner._splitext(n) == os.path.splitext(n)


def test_adult_items_are_found_without_reading_the_library(tmp_path):
    from assetloom.db import Index
    idx = Index(str(tmp_path / "a.sqlite"))
    lib = idx.add_library(str(tmp_path))
    for i, adult in enumerate((1, 1, 0, 0)):
        idx.conn.execute("INSERT INTO assets (id, library_id, type, name, dir, primary_path, adult) VALUES (?,?,?,?,?,?,?)",
                         ("i%d" % i, lib, "daz", "n", "d", "p%d" % i, adult))
    idx.set_adult("i1", False)                   # the user's own word wins
    idx.set_adult("i2", True)
    idx.set_adult("gone", True)
    assert idx.adult_ids() == {"i0", "i2"} and idx.adult_count() == 2
    plan = " ".join(r[3] for r in idx.conn.execute("EXPLAIN QUERY PLAN SELECT id FROM assets WHERE adult = 1"))
    assert "COVERING INDEX ix_assets_adult" in plan
