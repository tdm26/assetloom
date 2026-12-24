"""Items that look like another item."""
import json

import pytest
from PIL import Image, ImageDraw, ImageOps

from assetloom import config, looks
from assetloom.db import Index
from assetloom.scanner import scan_root


def _dress(color, back=(90, 90, 95), long=True):
    im = Image.new("RGB", (91, 91), back)
    d = ImageDraw.Draw(im)
    d.ellipse((38, 6, 52, 20), fill=(220, 180, 150))
    d.polygon([(38, 22), (52, 22), (66 if long else 56, 84 if long else 52), (24 if long else 34, 84 if long else 52)], fill=color)
    return im


def _boots(color):
    im = Image.new("RGB", (91, 91), (90, 90, 95))
    d = ImageDraw.Draw(im)
    for x in (12, 52):
        d.rectangle((x, 40, x + 12, 80), fill=color)
        d.rectangle((x, 72, x + 28, 84), fill=color)
    return im


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "THUMB_DIR", str(tmp_path / "home" / "thumbs"))
    root = tmp_path / "DAZ"

    def put(product, name, im):
        p = root / "People/Genesis 9/Clothing/V" / product / (name + ".duf")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
        if im:
            im.save(str(p) + ".png")
    put("Gala", "Gala", _dress((180, 30, 40)))
    put("Gala", "Gala Belt", _dress((180, 30, 41)))
    put("Evening", "Evening", ImageOps.mirror(_dress((170, 35, 50))))
    put("Hiking", "Hiking", _boots((180, 30, 40)))
    put("Night", "Night", _dress((30, 40, 160)))
    for i in range(6):
        put("Many", "Many %d" % i, _dress((175, 30 + i, 40)))
    put("Blank", "Blank", None)
    idx = Index(str(tmp_path / "db.sqlite"))
    lid = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lid, scan_root(str(root)))
    return idx, root


def _row(idx, name):
    return next(r for r in idx.search() if r.name == name)


def test_same_shape_comes_before_same_color(lib):
    idx, _ = lib
    ids = looks.find(idx, _row(idx, "Gala"))
    names = [r.name for r in idx.get_many(ids)]
    assert names[0] == "Gala" and "Gala Belt" not in names              # its own product is known already
    assert names.index("Evening") < names.index("Night") < names.index("Hiking")
    assert sum(n.startswith("Many") for n in names) == looks.PER_PRODUCT and "Blank" not in names


def test_search_shows_the_answer_in_order(lib):
    idx, _ = lib
    ids = looks.find(idx, _row(idx, "Gala"))
    assert idx.search('like:"GALA"', lazy=True, sort="newest").ids == ids
    assert [r.id for r in idx.search('like:gala')] == ids
    assert [r.name for r in idx.search('like:gala evening', lazy=True)] == ["Evening"]
    assert not idx.search('like:"never asked"', lazy=True)


def test_pictures_are_read_once(lib, monkeypatch):
    idx, root = lib
    ids = looks.find(idx, _row(idx, "Gala"))
    monkeypatch.setattr(looks, "describe", lambda im: pytest.fail("read twice"))
    assert looks.find(idx, _row(idx, "Gala")) == ids


def test_no_picture_and_stopped(lib):
    idx, _ = lib
    assert looks.find(idx, _row(idx, "Blank")) is None
    assert looks.find(idx, _row(idx, "Gala"), cancelled=lambda: True) is None
    assert not idx.search("like:gala")


def test_only_the_last_lists_are_kept(lib):
    idx, _ = lib
    looks.ensure_tables(idx)
    for i in range(looks.KEEP_LISTS + 3):
        looks._keep(idx, "Item %d" % i, ["a"])
    assert idx.conn.execute("SELECT COUNT(DISTINCT name) FROM look_results").fetchone()[0] == looks.KEEP_LISTS
