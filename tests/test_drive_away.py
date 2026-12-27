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
