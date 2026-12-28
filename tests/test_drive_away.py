"""A drive that goes off during a scan, or a folder that can't be opened for a moment, does not empty the library."""
import json
import os
import shutil
import time

import pytest

from assetloom import classify, scanner
from assetloom.db import DufCache, Index


def _make(root, n=6):
    (root / "data").mkdir(parents=True)
    for i in range(n):
        for name, kind in (("Dress %d" % i, "wearable"), ("Materials/Red %d" % i, "preset_material")):
            f = root / "People/Genesis 9/Clothing/Maker" / ("Dress %d" % i) / (name + ".duf")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"asset_info": {"type": kind}, "scene": {}}))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.ui.main_window import ScanWorker
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "home" / "l.sqlite"))
    (tmp_path / "home").mkdir()
    root = tmp_path / "Library"
    _make(root)
    ix = Index(config.DB_PATH)
    lid = ix.add_library(str(root))

    def scan(quick=None):
        w = ScanWorker(ix.libraries(), False, {lid: set(quick)} if quick is not None else None)
        w.run()
        return w
    scan()
    with ix.conn:
        ix.conn.execute("UPDATE assets SET added = 5")
    state = lambda: {os.path.basename(r[0])[:-4]: (r[1], r[2]) for r in ix.conn.execute("SELECT primary_path, subtype, added FROM assets")}
    assert len(state()) == 12
    yield root, scan, state
    ix.conn.close()


@pytest.mark.parametrize("quick", [None, ()])
def test_the_drive_goes_off_during_the_scan(setup, monkeypatch, quick):
    root, scan, state = setup
    folders = [p for p in root.rglob("*") if p.is_dir()]
    before, real, seen = state(), os.scandir, []

    def pulled(d="."):
        if str(d).startswith(str(root)):
            seen.append(d)
            if len(seen) > 3:
                raise FileNotFoundError(2, "The system cannot find the path specified", str(d))
        return real(d)
    monkeypatch.setattr(scanner.os, "scandir", pulled)
    # a quick scan opens only folders whose date moved
    w = scan(None if quick is None else [str(p) for p in folders])
    assert len(seen) > 4 and w.away == [str(root)] and state() == before
    monkeypatch.setattr(scanner.os, "scandir", real)
    os.rename(root, str(root) + " away")
    assert scan().away == [str(root)] and state() == before         # and while it is off
    root.mkdir()                                                    # an empty folder where the drive should be
    assert scan().away == [str(root)] and state() == before
    root.rmdir()
    os.rename(str(root) + " away", root)
    w = scan()
    assert not w.away and state() == before and not w.new_items


def test_a_folder_that_does_not_open_keeps_its_items(setup, monkeypatch):
    root, scan, state = setup
    before, real = state(), os.scandir
    bad = os.path.join(str(root), "People", "Genesis 9", "Clothing", "Maker", "Dress 2")

    def scandir(d="."):
        if str(d) == bad:
            raise OSError(5, "Input/output error")
        return real(d)
    monkeypatch.setattr(scanner.os, "scandir", scandir)
    shutil.rmtree(os.path.join(os.path.dirname(bad), "Dress 4"))    # this one is really gone
    scan()
    left = {k: v for k, v in before.items() if not k.endswith("4")}
    assert state() == left
    monkeypatch.setattr(scanner.os, "scandir", real)
    time.sleep(.01)
    w = scan([])
    assert state() == left and not w.new_items


def test_a_file_that_does_not_open_stays_what_it_was(setup, monkeypatch):
    root, scan, state = setup
    f = root / "People/Genesis 9/Clothing/Maker/Dress 1/Dress 1.duf"
    new = f.with_name("Coat.duf")
    for p, kind in ((f, "wearable"), (new, "wearable")):
        p.write_text(json.dumps({"asset_info": {"type": kind}, "scene": {}, "x": "changed"}))
    real = classify.read_duf_info

    def broken(path, max_bytes=65536, strict=False):
        if os.path.basename(path) in ("Dress 1.duf", "Coat.duf"):
            if strict:
                raise OSError(5, "Input/output error")
            return {}
        return real(path, max_bytes, strict)
    monkeypatch.setattr(classify, "read_duf_info", broken)
    scan([str(f.parent)])
    assert state().get("Dress 1") == ("Wardrobe", 5), state()
    monkeypatch.setattr(classify, "read_duf_info", real)
    scan([])                                            # nothing changed since, but it was not known what they are
    assert state()["Coat"][0] == "Wardrobe" and state()["Dress 1"] == ("Wardrobe", 5)
    ix = Index(":memory:")
    cache = DufCache(ix)
    assert cache(str(root / "gone.duf"), (1, 1)) == {} and cache.failed and not cache.new


def test_no_blank_card_is_kept_for_a_drive_that_is_off(tmp_path):
    from PIL import Image

    from assetloom import thumbs
    root, cards = tmp_path / "Library", str(tmp_path / "cards")
    _make(root, 1)
    f = root / "People/Genesis 9/Clothing/Maker/Dress 0/Dress 0.duf"
    Image.new("RGB", (91, 91), (250, 10, 10)).save(str(f)[:-4] + ".png")
    ix = Index(":memory:")
    ix.replace_library_assets(ix.add_library(str(root)), scanner.scan_root(str(root)))
    row = next(r for r in ix.search("") if r.primary_path == str(f))
    os.rename(root, str(root) + " away")
    with pytest.raises(FileNotFoundError):
        thumbs.make_thumbnail(row, cards)
    assert not os.path.exists(cards) or not os.listdir(cards)
    os.rename(str(root) + " away", root)
    assert Image.open(thumbs.make_thumbnail(row, cards)).getpixel((128, 128))[0] > 200
    os.remove(str(f)[:-4] + ".png")                     # an item without a picture still gets its stand-in
    row.preview = ""
    os.remove(thumbs.thumb_path(cards, row.id, 256))
    assert os.path.isfile(thumbs.make_thumbnail(row, cards))


def test_what_lies_on_a_drive_that_is_off_is_not_missing(setup, tmp_path):
    from assetloom import config, missing
    from assetloom.ui.main_window import MissingWorker
    root = tmp_path / "Shared"
    _make(root, 1)
    (root / "data/Maker").mkdir()
    (root / "data/Maker/Box.dsf").write_text("{}")
    item = setup[0] / "Box.duf"
    use = lambda *files: item.write_text(json.dumps({"asset_info": {"type": "prop"}, "scene": {"nodes": [
        {"id": "b%d" % i, "url": "/data/Maker/%s#b" % f} for i, f in enumerate(files)]}}))
    ix = Index(config.DB_PATH)
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scanner.scan_root(str(root)))

    def check():
        got = []
        w = MissingWorker([("a", str(item))], [r for r in (str(setup[0]), str(root)) if os.path.isdir(r)])
        w.batch.connect(lambda b: got.extend(b))
        w.run()
        return [x[1]["missing"] for x in got], w.away
    use("Box.dsf")
    assert check() == ([[]], []) and missing.away(ix) == []
    os.rename(root, str(root) + " away")
    assert check() == ([], [str(root)])
    os.rename(str(root) + " away", root)
    use("Box.dsf", "None.dsf")
    assert check() == ([["data/Maker/None.dsf"]], [])
    ix.conn.close()


def test_the_scan_of_the_mcp_server_keeps_them_too(setup, monkeypatch):
    from assetloom import config, services
    root, _scan, state = setup
    before, real = state(), services.scan_root
    ix = Index(config.DB_PATH)

    def pulled(*a, **k):
        os.rename(root, str(root) + " away")
        return real(*a, **k)
    monkeypatch.setattr(services, "scan_root", pulled)
    services.rescan_library(ix, ix.libraries()[0]["id"])
    assert state() == before
    ix.conn.close()
