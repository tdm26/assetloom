"""EXR textures and panoramas: pictures, tiling, and the stand-ins from before AssetLoom could read them."""
import os

import numpy as np
import pytest
from PIL import Image

from assetloom import services, thumbs
from assetloom.db import Index

OpenEXR = pytest.importorskip("OpenEXR")


def write(path, chans, how=None):
    with OpenEXR.File({"compression": OpenEXR.PIZ_COMPRESSION if how is None else how}, chans) as f:
        f.write(str(path))


def flat(v, h=300, w=600):
    return np.full((h, w), v, "float16")


def test_colours_layers_and_single_channels(tmp_path):
    write(tmp_path / "a.exr", {"R": flat(0.8), "G": flat(0.2), "B": flat(0.1), "A": flat(1)})
    r, g, b = thumbs._open_any(str(tmp_path / "a.exr")).getpixel((5, 5))
    assert r > g > b
    write(tmp_path / "b.exr", {"beauty.R": flat(0.1), "beauty.G": flat(0.2), "beauty.B": flat(0.9)})
    r, g, b = thumbs._open_any(str(tmp_path / "b.exr")).getpixel((5, 5))
    assert b > g > r
    write(tmp_path / "c.exr", {"R": flat(0.5)}, OpenEXR.ZIP_COMPRESSION)
    r, g, b = thumbs._open_any(str(tmp_path / "c.exr")).getpixel((5, 5))
    assert r == g == b


def test_big_and_below_zero(tmp_path):
    ramp = np.tile(np.linspace(-1, 1, 3000, dtype="float32"), (1500, 1))
    ramp[0, 0] = np.nan
    write(tmp_path / "d.exr", {"Y": ramp})
    im = thumbs._open_any(str(tmp_path / "d.exr"))
    assert im.width <= 1500 and im.getpixel((3, 9))[0] < 10 and im.getpixel((im.width - 3, 9))[0] > 245
    assert thumbs.is_tileable(str(tmp_path / "d.exr")) is False
    (tmp_path / "e.exr").write_bytes(b"v/1\x01 broken")
    assert thumbs._open_any(str(tmp_path / "e.exr")) is None
    assert thumbs.is_tileable(str(tmp_path / "e.exr")) is None


def test_old_stand_ins_are_made_again_once(tmp_path):
    lib, pics = tmp_path / "lib", str(tmp_path / "thumbs")
    lib.mkdir()
    write(lib / "Studio_2k.exr", {"R": flat(0.9), "G": flat(0.1), "B": flat(0.1)})
    Image.new("RGB", (64, 64), "blue").save(lib / "plain.png")
    ix = Index(str(tmp_path / "db.sqlite"))
    services.ensure_library(ix, str(lib))
    services.rescan_library(ix, ix.libraries()[0]["id"], False)
    rows = {os.path.splitext(r.primary_path)[1]: r for r in ix.search()}
    assert set(rows) == {".exr", ".png"}
    os.makedirs(pics)
    for r in rows.values():                 # what the versions before left behind
        Image.new("RGB", (256, 256), "grey").save(thumbs.thumb_path(pics, r.id, 256))
        ix.set_colors([(r.id, (1, 1, 1))])
    assert thumbs.renew_exr(ix, pics) == 1 and thumbs.renew_exr(ix, pics) == 0
    assert not ix.has_color(rows[".exr"].id) and ix.has_color(rows[".png"].id)
    r, g, b = Image.open(thumbs.make_thumbnail(rows[".exr"], pics)).convert("RGB").getpixel((128, 128))
    assert r > g + 50
