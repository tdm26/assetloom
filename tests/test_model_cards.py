"""Cards of 3D models: without holes, bright enough to see, and with the picture that a Blender file holds."""
import gzip
import struct

import pytest

np = pytest.importorskip("numpy")
trimesh = pytest.importorskip("trimesh")

from assetloom import model_preview as m


def _drawn(im):
    a = np.asarray(im.convert("L")).astype(int)
    return a > 46


def test_a_dense_model_has_no_holes(tmp_path):
    f = tmp_path / "ball.ply"
    trimesh.creation.icosphere(subdivisions=7).export(f)        # 327,680 triangles
    on = _drawn(m.render(str(f), 200))
    ys, xs = np.nonzero(on)
    assert xs.max() - xs.min() > 160                            # it fills the card
    yy, xx = np.mgrid[0:200, 0:200]
    assert on[(yy - 100) ** 2 + (xx - 100) ** 2 < 80 ** 2].mean() > 0.999


def test_what_is_in_front_hides_what_is_behind(tmp_path):
    small, wall = trimesh.creation.box((1, 1, 1)), trimesh.creation.box((6, 6, .1))
    small.visual.face_colors = (250, 30, 30, 255)
    wall.visual.face_colors = (30, 30, 250, 255)
    f = tmp_path / "a.ply"
    trimesh.util.concatenate([small, wall.apply_translation((0, 0, -2))]).export(f)
    im = np.asarray(m.render(str(f), 200)).astype(int)
    assert (im[..., 0] > im[..., 2] + 60).sum() > 300 and (im[..., 2] > im[..., 0] + 60).sum() > 5000


def test_dark_materials_can_be_seen_and_bad_points_are_left_out(tmp_path):
    (tmp_path / "d.mtl").write_text("newmtl a\nKd .02 .02 .02\n")
    f = tmp_path / "a.obj"
    f.write_text("mtllib d.mtl\nusemtl a\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv nan nan 0\nf 1 2 3\nf 1 2 4\n")
    assert _drawn(m.render(str(f), 200)).sum() > 5000
    from assetloom.ui.viewer import load_parts
    part, = load_parts(str(f))
    assert np.isfinite(part.pos).all() and part.count == 3
    (tmp_path / "p.obj").write_text("v 0 0 0\nv 1 1 1\n")
    assert m.render(str(tmp_path / "p.obj"), 100) is None


def _blend(new=False, code=b"TEST"):
    px = b"\xff\x00\x00\xff" * 8 + b"\x00\x00\xff\xff" * 8          # the lower half first
    body = struct.pack("<ii", 4, 4) + px
    if new:
        block = lambda c, b: c + struct.pack("<iQqq", 0, 0, len(b), 1) + b          # noqa: E731
        return b"BLENDER17-01v0500" + block(b"REND", b"x" * 72) + block(code, body)
    block = lambda c, b: c + struct.pack("<iQii", len(b), 0, 0, 1) + b              # noqa: E731
    return b"BLENDER-v404" + block(b"REND", b"x" * 72) + block(code, body) + block(b"GLOB", b"y" * 99)


def test_the_picture_in_a_blender_file(tmp_path):
    f = tmp_path / "a.blend"
    for data in (_blend(), _blend(True), gzip.compress(_blend())):
        f.write_bytes(data)
        im = m.blend_picture(str(f))
        assert im.size == (4, 4) and im.getpixel((0, 0))[:3] == (0, 0, 255) and im.getpixel((0, 3))[:3] == (255, 0, 0)
    try:
        from compression import zstd
        packed = zstd.compress(_blend())
    except ImportError:
        packed = None
    if packed:
        f.write_bytes(packed)
        assert m.blend_picture(str(f)).size == (4, 4)
    for data in (_blend(code=b"GLOB"), _blend()[:130], b"", b"no blender file"):
        f.write_bytes(data)
        assert m.blend_picture(str(f)) is None
