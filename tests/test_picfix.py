import json, os, sys
import pytest
from PIL import Image, ImageDraw
from assetloom import config, picfix, thumbs
from assetloom.db import Index
from assetloom.scanner import scan_root


@pytest.fixture
def lib(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(config, "HOME", str(home))
    monkeypatch.setattr(config, "THUMB_DIR", str(home / "thumbs"))
    root = tmp_path / "DAZ" / "People" / "Genesis 9" / "Poses"
    root.mkdir(parents=True)
    for n in ("Sit", "Run", "NoPic"):
        (root / (n + ".duf")).write_text('{"asset_info":{"type":"preset_pose"}}')
    small = Image.new("RGB", (91, 91), (200, 60, 60))
    ImageDraw.Draw(small).ellipse((5, 5, 85, 85), fill=(20, 20, 200))
    small.save(root / "Sit.png")
    small.save(root / "Run.png")
    big = Image.new("RGB", (800, 800), (10, 120, 10))
    ImageDraw.Draw(big).rectangle((0, 0, 400, 800), fill=(200, 200, 10))
    big.save(root / "Run.tip.png")
    idx = Index(str(home / "library.sqlite"))
    lib_id = idx.add_library(str(tmp_path / "DAZ"), kind="daz")
    idx.replace_library_assets(lib_id, scan_root(str(tmp_path / "DAZ")))
    rows = {r.name: r for r in idx.search(types=["daz"])}
    return idx, rows, root


def fake_ai(calls):
    def enlarge(src, dst, name="", side=1024):
        im = Image.open(src)
        calls.append((name, im.size))
        im.resize((side, side)).save(dst)
    return enlarge


def files(root):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()}


def test_queue_uses_a_bigger_own_picture_before_ai_and_never_touches_the_library(lib):
    idx, rows, root = lib
    before = files(root)
    old = thumbs.make_thumbnail(rows["Run"], config.THUMB_DIR)
    old_px = Image.open(old).getpixel((200, 200))
    assert picfix.flag(idx, rows.values()) == 3
    calls, seen = [], []
    ok, bad = picfix.run_queue(idx, "", "", enlarge=fake_ai(calls), on_done=lambda *a: seen.append(a))
    assert (ok, bad) == (2, 1)
    assert [c[0] for c in calls] == ["Sit"]                 # Run had an 800 px picture of its own
    assert Image.open(picfix.fixed_path(rows["Sit"].id)).size == (364, 364)
    assert "No picture to work from" in picfix.info(idx, rows["NoPic"].id)["note"]
    red = root.parent.parent.parent.parent / "red.png"        # a hand-picked picture reaches the card
    Image.new("RGB", (600, 600), (250, 0, 0)).save(red)
    picfix.flag(idx, [rows["Run"]], "file", str(red))
    picfix.run_queue(idx, "", "", enlarge=fake_ai(calls))
    new = thumbs.make_thumbnail(rows["Run"], config.THUMB_DIR)
    assert Image.open(new).getpixel((200, 200))[0] > 200 > old_px[0]
    assert {r.name for r in idx.search(picture_fix="done")} == {"Sit", "Run"}
    assert {r.name for r in idx.search(picture_fix="open")} == {"NoPic"}
    assert files(root) == before

    assert picfix.restore(idx, [rows["Run"].id]) == 1
    back = thumbs.make_thumbnail(rows["Run"], config.THUMB_DIR)
    assert Image.open(back).getpixel((200, 200)) == old_px
    assert {r.name for r in idx.search(picture_fix="done")} == {"Sit"}


def test_restore_while_it_is_being_fixed_wins(lib):
    idx, rows, _ = lib
    sit = rows["Sit"]
    picfix.flag(idx, [sit])

    def enlarge(src, dst, name="", side=1024):
        Image.open(src).resize((1024, 1024)).save(dst)
        picfix.restore(idx, [sit.id])
    assert picfix.run_queue(idx, "", "", enlarge=enlarge) == (0, 0)
    assert not picfix.fixed_picture(sit.id) and picfix.info(idx, sit.id) is None


def test_stop_keeps_the_rest_flagged_and_failures_can_be_retried(lib):
    idx, rows, _ = lib
    picfix.flag(idx, rows.values())
    done = []
    picfix.run_queue(idx, "", "", enlarge=fake_ai([]), on_done=lambda *a: done.append(a), cancelled=lambda: bool(done))
    assert picfix.counts(idx)["waiting"] == 2
    picfix.run_queue(idx, "", "", enlarge=fake_ai([]))
    assert picfix.counts(idx) == {"done": 2, "failed": 1}
    assert picfix.retry_failed(idx) == 1


def test_chosen_picture_and_product_card(lib, tmp_path):
    idx, rows, _ = lib
    from types import SimpleNamespace
    pic = tmp_path / "better.jpg"
    Image.new("RGB", (900, 600), (1, 2, 3)).save(pic)
    picfix.flag(idx, [rows["NoPic"]], "file", str(pic))
    card = SimpleNamespace(id="product-abc", name="Poses", type="product", preview=str(pic),
                           primary_path=str(pic), meta={"product_image": str(pic)})
    picfix.flag(idx, [card])
    assert picfix.run_queue(idx, "", "", enlarge=fake_ai([])) == (2, 0)
    assert picfix.counts(idx, listed=True) == {"done": 1}
    assert Image.open(picfix.fixed_path("product-abc")).size == (900, 600)


def test_trim_cuts_empty_borders_only():
    im = Image.new("RGB", (400, 400), (128, 128, 128))
    ImageDraw.Draw(im).rectangle((150, 180, 249, 279), fill=(250, 10, 10))
    out = picfix.trim(im)
    assert out.width == out.height and 100 < out.width < 125
    full = Image.effect_noise((200, 200), 90).convert("RGB")
    assert picfix.trim(full).size == (200, 200)              # nothing flat to cut
    flat = Image.new("RGB", (200, 200), (9, 9, 9))
    assert picfix.trim(flat).size == (200, 200)
    see = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(see).ellipse((100, 20, 160, 280), fill=(9, 200, 9, 255))
    assert picfix.trim(see).width < 300


def test_missing_ai_motion_is_explained(lib, tmp_path, monkeypatch):
    idx, rows, _ = lib
    from assetloom import render
    monkeypatch.setattr(render, "find_blenders", lambda configured="": [])
    picfix.flag(idx, [rows["Sit"]])
    assert picfix.run_queue(idx, str(tmp_path / "blender.exe"), str(tmp_path)) == (0, 1)
    assert "Blender wasn't found" in picfix.info(idx, rows["Sit"].id)["note"]


def test_clip_black_bars_are_cut(tmp_path):
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    src, dst = str(tmp_path / "a.mp4"), str(tmp_path / "fixed" / "b.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=3", "-vf",
                    "pad=320:260:0:40:black", "-pix_fmt", "yuv420p", src], check=True)
    note = picfix.fix_clip(src, dst)
    assert "black bars cut" in note and "enlarged" in note
    from assetloom.videothumb import first_frame
    w, h = first_frame(dst).size
    assert abs(w / h - 320 / 180) < 0.05


def test_the_blender_that_has_ai_motion_is_used(tmp_path, monkeypatch):
    from assetloom import render
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "app"))
    exes = []
    for v in ("4.0", "5.0"):
        py = tmp_path / ("Blender " + v) / v / "python" / "bin" / "python.exe"
        py.parent.mkdir(parents=True)
        py.write_bytes(b"")
        exes.append(str(tmp_path / ("Blender " + v) / "blender.exe"))
    user = tmp_path / "app" / "Blender Foundation" / "Blender" / "5.0"
    tools = user / "extensions" / "user_default" / "ai_motion_studio" / "creative_tools"
    tools.mkdir(parents=True)
    (tools / "image_studio.py").write_text("")
    monkeypatch.setattr(render, "find_blenders", lambda configured="": exes)
    with pytest.raises(picfix.FixError, match="Set up"):
        picfix.find_aimotion(exes[0])
    (user / "config" / "ai_motion_studio" / "creative_tools" / "bg_engine").mkdir(parents=True)
    assert "5.0" in picfix.find_aimotion(exes[0])[0]


def test_design_and_proportions_are_kept_when_the_ai_changes_them():
    import numpy as np
    small = Image.effect_noise((90, 60), 60).convert("RGB").resize((30, 20)).resize((90, 60), Image.BICUBIC)
    ImageDraw.Draw(small).line((5, 50, 80, 10), fill=(220, 40, 40), width=4)
    wrong = small.resize((360, 360))                              # stretched, recoloured, with a new shape
    ImageDraw.Draw(wrong).ellipse((100, 100, 200, 200), fill=(0, 255, 0))
    out = picfix.keep_design(small, wrong)
    assert out.size == (360, 240)
    back = np.asarray(out.resize(small.size, Image.BOX), dtype=float)
    assert np.abs(back - np.asarray(small, dtype=float)).mean() < 2
