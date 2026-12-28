"""A copy of an item or scene with smaller pictures."""
import gzip
import json
import os
import subprocess
import sys

import pytest
from PIL import Image, ImageStat

from assetloom import bases, dazfile, lighter, missing
from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEX = "Runtime/Textures/V/Coat"
CLO = "People/Genesis 9/Clothing/V/Coat"


def lib(tmp_path):
    root = tmp_path / "lib"
    (root / TEX).mkdir(parents=True)
    (root / CLO).mkdir(parents=True)
    (root / "data/V/Coat").mkdir(parents=True)
    (root / "data/V/Coat/coat.dsf").write_text("{}")
    red = Image.new("RGB", (4096, 2048), (200, 10, 10))
    red.paste(Image.effect_noise((300, 300), 90).convert("RGB"), (900, 900))
    red.save(root / TEX / "Red Color.jpg")
    Image.new("L", (4096, 4096), 7).save(root / TEX / "Bump.png")
    Image.new("RGBA", (512, 512)).save(root / TEX / "Small.png")
    Image.new("RGB", (4096, 4096)).save(root / TEX / "Tattoo.jpg")
    u = "/" + TEX + "/"

    def image(i, *names):
        return {"id": i, "name": i, "map_gamma": 0, "map": [{"url": u + n, "label": n} for n in names]}
    doc = {"file_version": "0.6.0.0", "asset_info": {"id": "/People/x.duf", "type": "wearable"},
           "image_library": [image("a", "Red%20Color.jpg"), image("b", "Small.png"), image("c", "Small.png", "Tattoo.jpg")],
           "material_library": [{"id": "m", "extra": [{"channels": [{"channel": {"id": "Bump", "image_file": u + "Bump.png"}}]}]}],
           "scene": {"nodes": [{"id": "Coat", "name": "Coat", "url": "/data/V/Coat/coat.dsf#Coat", "x": 0.1234567890123}],
                     "animations": [{"url": "#m:?diffuse/image_file", "keys": [[0, u + "Red%20Color.jpg"]]}]}}
    duf = root / CLO / "Coat.duf"
    duf.write_bytes(gzip.compress(json.dumps(doc).encode()))
    (root / CLO / "Coat.duf.png").write_bytes(b"\x89PNG icon")
    return root, duf


def _all(root):
    return {os.path.relpath(os.path.join(d, f), root).replace("\\", "/"): os.stat(os.path.join(d, f)).st_mtime_ns
            for d, _s, fs in os.walk(root) for f in fs}


def test_the_copy(tmp_path):
    root, duf = lib(tmp_path)
    before = _all(root)
    plan = lighter.look(str(duf), missing.Resolver([str(root)]))
    mb = 1024 ** 2
    assert plan.now == 4096 * 2048 * 3 + 16 * mb + 512 * 512 * 4 + 48 * mb and plan.kept == 2
    assert plan.after(2048) == 2048 * 1024 * 3 + 4 * mb + mb + 48 * mb and len(plan.larger(2048)) == 2
    seen = []
    new = lighter.make(plan, 2048, [str(root)], lambda i, n: seen.append((i, n)))
    assert os.path.basename(new) == "Coat lighter 2K.duf" and seen[-1] == (2, 2)
    L = "Runtime/Textures/AssetLoom/Lighter/2K/V/Coat/"
    after = _all(root)
    assert {k: after[k] for k in before} == before                 # the original and its pictures are not touched
    assert set(after) - set(before) == {CLO + "/Coat lighter 2K.duf", CLO + "/Coat lighter 2K.duf.png", L + "Red Color.jpg", L + "Bump.png"}
    with Image.open(root / L / "Red Color.jpg") as a, Image.open(root / L / "Bump.png") as b:
        assert (a.size, a.mode, b.size, b.mode) == ((2048, 1024), "RGB", (2048, 2048), "L") and a.getpixel((5, 5))[0] > 190
    doc, old = dazfile.load_json(new), dazfile.load_json(str(duf))
    assert doc["image_library"][0]["map"][0]["url"] == "/" + L + "Red%20Color.jpg" == doc["scene"]["animations"][0]["keys"][0][1]
    assert doc["image_library"][1:] == old["image_library"][1:] and doc["scene"]["nodes"] == old["scene"]["nodes"]
    assert doc["asset_info"]["id"] == "/People/Genesis%209/Clothing/V/Coat/Coat%20lighter%202K.duf"
    got = missing.check_file(new, missing.Resolver([str(root)]))
    assert got["missing"] == [] and {g["product"] for g in missing.needs(missing.references(new))} == {"Coat"}
    # once more: the pictures are there already; and a lighter one of the lighter one
    stamp = os.stat(root / L / "Bump.png").st_mtime_ns
    again = lighter.make(plan, 2048, [str(root)])
    assert os.path.basename(again) == "Coat lighter 2K 2.duf" and os.stat(root / L / "Bump.png").st_mtime_ns == stamp
    small = lighter.make(lighter.look(new, missing.Resolver([str(root)])), 1024, [str(root)])
    assert os.path.basename(small) == "Coat lighter 1K.duf" and (root / L.replace("2K", "1K") / "Bump.png").exists()


def test_nothing_is_left_when_it_is_stopped_or_fails(tmp_path, monkeypatch):
    root, duf = lib(tmp_path)
    before = _all(root)
    plan = lighter.look(str(duf), missing.Resolver([str(root)]))
    with pytest.raises(lighter.CantDo):
        lighter.make(plan, 2048, [str(root)], stopped=lambda: True)
    real = lighter._smaller

    def full(src, dst, size):
        if src.endswith("Bump.png"):
            raise OSError(28, "No space left on device")
        real(src, dst, size)
    monkeypatch.setattr(lighter, "_smaller", full)
    with pytest.raises(lighter.CantDo, match="No space"):
        lighter.make(plan, 2048, [str(root)])
    assert _all(root) == before and not (root / "Runtime/Textures/AssetLoom").exists()
    with pytest.raises(lighter.CantDo, match="larger than 4096"):
        lighter.make(plan, 4096, [str(root)])
    (tmp_path / "bad.duf").write_text("{")
    with pytest.raises(lighter.CantDo, match="damaged"):
        lighter.look(str(tmp_path / "bad.duf"), missing.Resolver([str(root)]))


def test_a_scene_outside_the_library(tmp_path):
    root, duf = lib(tmp_path)
    scene = tmp_path / "Scenes" / "Party.duf"
    scene.parent.mkdir()
    scene.write_bytes(duf.read_bytes())
    new = lighter.make(lighter.look(str(scene), missing.Resolver([str(root)])), 1024, [str(root)])
    assert new == str(scene.parent / "Party lighter 1K.duf")
    assert (root / "Runtime/Textures/AssetLoom/Lighter/1K/V/Coat/Red Color.jpg").exists()


def test_a_color_goes_on_the_original(tmp_path):
    root, duf = lib(tmp_path)
    lighter.make(lighter.look(str(duf), missing.Resolver([str(root)])), 2048, [str(root)])
    (root / CLO / "Materials").mkdir()
    (root / CLO / "Materials/Blue.duf").write_text(json.dumps({"asset_info": {"type": "preset_material"}, "scene": {
        "materials": [{"id": "Cloth", "url": "#Cloth", "geometry": "/data/V/Coat/coat.dsf#Coat", "groups": ["Cloth"]}]}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root)))
    blue, = (r for r in ix.search() if r.primary_path.endswith("Blue.duf"))
    groups, _left = bases.plan(ix, [blue])
    assert [b.name for g in groups for b in g.bases] == ["Coat"], [(g.status, g.bases) for g in groups]


def test_a_color_for_the_copy(tmp_path):
    """From the copy's own page a color goes on the copy, with pictures as small as the copy's."""
    root, duf = lib(tmp_path)
    find = missing.Resolver([str(root)])
    copy = lighter.make(lighter.look(str(duf), find), 1024, [str(root)])
    assert lighter.size_of(copy) == 1024 and lighter.size_of(str(duf)) == 0
    blue = root / CLO / "Materials/Blue.duf"
    small = root / CLO / "Materials/Small.duf"
    blue.parent.mkdir()
    for f, name in (blue, "Red%20Color.jpg"), (small, "Small.png"):
        f.write_text(json.dumps({"asset_info": {"type": "preset_material"}, "image_library": [
            {"id": "a", "map": [{"url": "/%s/%s" % (TEX, name)}]}], "scene": {"materials": [
                {"id": "Cloth", "url": "#Cloth", "geometry": "/data/V/Coat/coat.dsf#Coat", "groups": ["Cloth"]}]}}))
    before = _all(root)
    new = lighter.for_copy(str(blue), 1024, [str(root)], find)
    assert os.path.relpath(new, root).replace("\\", "/") == lighter.FOLDER + "/1K/Colors/" + CLO + "/Materials/Blue.duf"
    plan = lighter.look(new, missing.Resolver([str(root)]))
    assert [Image.open(p).size for p in plan.pictures.values()] == [(1024, 512)] and not plan.kept
    assert lighter.for_copy(str(blue), 1024, [str(root)], find) == new            # again: the same file
    assert lighter.for_copy(str(small), 1024, [str(root)], find) == str(small)    # small enough as it is
    after = _all(root)
    assert {k: after[k] for k in before} == before and not [k for k in after if "part" in k]
    # stopped: nothing new stays
    with pytest.raises(lighter.CantDo):
        lighter.for_copy(str(blue), 2048, [str(root)], find, stopped=lambda: True)
    assert _all(root).keys() == after.keys()

    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root)))
    rows = {os.path.normpath(r.primary_path): r for r in ix.search()}
    assert os.path.normpath(new) not in rows                                      # not in the list
    (g,), _left = bases.plan(ix, [rows[str(blue)]], None, rows[os.path.normpath(copy)])
    assert [b.primary_path for b in g.bases] == [copy]
    g.variations[0].file = new
    job = bases.job_set(g, g.variations)
    assert job["looks"][0][0]["asset"]["primary"] == new and job["bases"][0]["primary"] == copy
    assert "light" not in job["looks"][0][0]
    g.variations[0].light = {"1K": new}
    assert bases.job_set(g, g.variations)["looks"][0][0]["light"] == {"1K": new}


CODE = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication
from assetloom import config
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
from assetloom.ui.lighter import LighterDialog
from assetloom.ui.workflow import SceneDialog
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()
root, duf = sys.argv[1:]
w.index.replace_library_assets(w.index.add_library(root, kind="daz"), scan_root(root))
w.show(); w.reload_sidebar(); w.refresh()
def until(f, what=""):
    end = time.time() + 20
    while not f() and time.time() < end:
        app.processEvents(); time.sleep(.01)
    assert f(), what() if callable(what) else what
assert w.d_lighter.isHidden()
w.view.setCurrentIndex(w.model.index(0, 0))
until(lambda: not w.d_lighter.isHidden(), "link")
w.make_lighter()
d = w.findChild(LighterDialog)
until(lambda: d.b_make.isEnabled(), "looked")
assert d.group.checkedId() == 2048 and "take 89 MB" in d.info.text(), d.info.text()
until(lambda: not d.v_then.isHidden(), "close-up")
assert "With 2K" in d.v_then.text() and "Close up now" in d.v_now.text() and 4096 not in d.near
d.sizes[1024].click()
assert "With 1K" in d.v_then.text()
d.sizes[2048].click()
d.b_make.click()
until(lambda: w.current is not None and w.current.name == "Coat Lighter 2K", lambda: (w.current and w.current.name, [r.name for r in w.index.search()], w.statusBar().currentMessage()))
# from the copy to the original, and from there the copy is sent
copy = w.current.id
until(lambda: "Show the original" in w.d_lighter.text(), "original")
first = w.d_lighter.text().split("show:")[1].split("'")[0]
w.d_lighter.linkActivated.emit("show:" + first)
until(lambda: w.current.id == first and "send:" + copy in w.d_lighter.text(), lambda: w.d_lighter.text())
assert "Send its 2K copy" in w.d_lighter.text() and "Make another lighter copy" in w.d_lighter.text(), w.d_lighter.text()
sent = []
w.send_rows = lambda rows, host: sent.append((rows[0].id, host))
w.d_lighter.linkActivated.emit("send:" + copy)
assert sent == [(copy, "daz")]
# the list by graphics memory says which items have one
from assetloom import gpumem
gpumem.keep(w.index, w.index.get(first), 89 << 20)
w.show_heaviest()
until(lambda: w.model.lighter and w.model.rowCount(), "list")
said = [w.model.data(w.model.index(i, 0), M.SUBTITLE_ROLE) for i in range(w.model.rowCount())]
assert any("89 MB (has a 2K copy)" in t for t in said) and sum("copy)" in t for t in said) == 1, said
# sending a very heavy item offers the lighter copy first
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
from assetloom import texmem
from assetloom.ui import lighter as L
texmem.card = lambda: ("Card", 16 << 30)
def ask(rows, press, never=False):
    said = []
    def answer():
        box = app.activeModalWidget()
        said.append(box.text())
        if never: box.checkBox().setChecked(True)
        next(b for b in box.buttons() if press in b.text()).click()
    QTimer.singleShot(0, answer)
    got = L.before_send(w, rows)
    return said, None if got is None else [r.id for r in got]
orig, light = w.index.get(first), w.index.get(copy)
assert L.before_send(w, [orig]) == [orig]                     # not heavy: no question
gpumem.keep(w.index, orig, 5 << 30); gpumem.keep(w.index, light, 1 << 30)
said, got = ask([orig], "Send the lighter copy")
assert got == [copy] and "5.0 GB" in said[0] and "16.0 GB" in said[0] and "(2K) takes 1.0 GB" in said[0], (said, got)
assert ask([orig], "Send as it is")[1] == [first] and ask([orig], "Cancel")[1] is None
assert L.before_send(w, [light]) == [light]
gpumem.keep(w.index, light, 0)                                # nothing known of the copy: another is offered
made = []
w.make_lighter = lambda path="", paths=(): made.append(list(paths))
assert ask([orig], "Make a lighter copy")[1] is None and made == [[orig.primary_path]]
assert ask([orig], "Send as it is", never=True)[1] == [first] and L.before_send(w, [orig]) == [orig]
assert not w.ask_heavy.isChecked()
w.ask_heavy.click()
assert w.settings["daz_heavy_window"] is True
# a color for the copy is made smaller before it is sent
from types import SimpleNamespace as NS
from assetloom import missing
def color(base, chosen=False):
    v = NS(row=NS(primary_path=duf), need=NS(type="preset_material"), file="", light={})
    assert L.colors_to_fit(w, [(NS(bases=[base], chosen=chosen), [v])], missing.Resolver([root]))
    return v.file.replace(os.sep, "/"), v.light
new = color(light)
assert "/Lighter/2K/Colors/" in new[0] and os.path.isfile(new[0]) and new[1] == {}, new
# the copy can be in the scene when a color is sent for the original: DAZ Studio gets both files
both = color(orig)
assert both[0] == "" and list(both[1]) == ["2K"] and both[1]["2K"].replace(os.sep, "/") == new[0], both
assert color(orig, True) == ("", {})
s = SceneDialog(w, [duf])
until(lambda: s.uses, "scene")
assert s.b_lighter.isEnabled()
print("fine", flush=True)
os._exit(0)
'''


def test_in_the_window(tmp_path):
    root, duf = lib(tmp_path)
    r = subprocess.run([sys.executable, "-c", CODE, str(root), str(duf)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home"), "QT_QPA_PLATFORM": "offscreen"})
    assert "fine" in r.stdout, r.stdout + r.stderr


def test_the_close_up_shows_the_finest_details(tmp_path):
    im = Image.new("RGB", (4096, 2048), (120, 120, 120))
    im.paste(Image.effect_noise((200, 200), 90).convert("RGB"), (3000, 1500))
    im.save(tmp_path / "Shirt Color.png")
    Image.effect_noise((4096, 4096), 90).convert("RGB").save(tmp_path / "Shirt Normal.png")
    plan = lighter.Plan("x", {}, pictures={n: str(tmp_path / n) for n in ("Shirt Color.png", "Shirt Normal.png")})
    near = lighter.close_up(plan)
    assert set(near) == {0, 2048, 1024} and {x.size for x in near.values()} == {(240, 240)}
    spread = {k: ImageStat.Stat(x.convert("L")).stddev[0] for k, x in near.items()}
    assert spread[0] > spread[2048] > spread[1024] > 1, spread          # the noise, and less of it when smaller
    x, y, side, _n = lighter._spot(im)
    assert x < 3100 < x + side and y < 1600 < y + side
    assert lighter.close_up(lighter.Plan("x", {})) == {}
    Image.new("RGB", (4096, 4096), (30, 20, 10)).save(tmp_path / "Leather Color.png")
    assert lighter.close_up(lighter.Plan("x", {}, pictures={"a": str(tmp_path / "Leather Color.png")})) == {}


def test_a_full_drive_is_seen_before_anything_is_written(tmp_path, monkeypatch):
    root, duf = lib(tmp_path)
    scene = tmp_path / "Other drive" / "Party.duf"
    scene.parent.mkdir()
    scene.write_bytes(duf.read_bytes())
    before = _all(tmp_path)
    plan = lighter.look(str(scene), missing.Resolver([str(root)]))
    for full in (str(root), str(scene.parent)):
        monkeypatch.setattr(lighter.shutil, "disk_usage", lambda d: type("U", (), {"free": 5 * 10 ** 8 if d == full else 10 ** 12}))
        with pytest.raises(lighter.CantDo, match="not enough room") as e:
            lighter.make(plan, 2048, [str(root)])
        assert full in str(e.value) and _all(tmp_path) == before


def several(tmp_path):
    """Coat and Cape can be made lighter; Ring has no pictures, and one is a lighter copy already."""
    root, duf = lib(tmp_path)
    (duf.parent / "Cape.duf").write_bytes(duf.read_bytes())
    (duf.parent / "Ring.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {}}))
    (duf.parent / "Hat lighter 1K.duf").write_bytes(duf.read_bytes())
    return root, [str(duf.parent / (n + ".duf")) for n in ("Coat", "Cape", "Ring", "Hat lighter 1K")]


def test_several_at_once(tmp_path, monkeypatch):
    root, files = several(tmp_path)
    before, res = _all(root), missing.Resolver([str(root)])
    seen = []
    batch = lighter.look_all(files, res, lambda i, n: seen.append((i, n)))
    assert seen[-1] == (4, 4) and [os.path.basename(p.path) for p in batch.plans] == ["Coat.duf", "Cape.duf"]
    assert [(os.path.basename(p), "itself" in why) for p, why in batch.skipped] == [("Ring.duf", False), ("Hat lighter 1K.duf", True)]
    one = lighter.look(files[0], res)
    assert batch.now == 2 * one.now and batch.after(2048) == 2 * one.after(2048) and batch.larger(2048) == one.larger(2048)
    # a full drive: tried once, and nothing is written
    with monkeypatch.context() as m:
        m.setattr(lighter.shutil, "disk_usage", lambda d: type("U", (), {"free": 10 ** 6}))
        made, left = lighter.make_all(batch, 2048, [str(root)], res)
    assert not made and "not enough room" in left[0][1] and "Not tried" in left[1][1] and _all(root) == before
    # stopped after the first one: that one is whole and stays
    done = []
    made, left = lighter.make_all(batch, 2048, [str(root)], res,
                                  stopped=lambda: os.path.exists(files[0][:-4] + " lighter 2K.duf"))
    assert [os.path.basename(p) for p in made] == ["Coat lighter 2K.duf"] and not left and dazfile.load_json(made[0])
    assert not [f for f in _all(root) if "part" in f or "Cape l" in f]
    # again: only what is missing
    made, left = lighter.make_all(batch, 2048, [str(root)], res, lambda i, n: done.append((i, n)))
    assert [os.path.basename(p) for p in made] == ["Cape lighter 2K.duf"] and done[-1] == (200, 200)
    assert len(left) == 1 and "already" in left[0][1]
    now = _all(root)
    assert {k: now[k] for k in before} == before


MANY = CODE.split("assert w.d_lighter.isHidden()")[0] + r'''
from PySide6.QtWidgets import QMessageBox, QMenu
w.view.selectAll()
menu = w._items_menu(w._chosen())
acts = [a for m in [menu] + menu.findChildren(QMenu) for a in m.actions() if "ighter" in a.text()]
assert [a.text() for a in acts] == ["Make lighter copies (4)..."], [a.text() for a in acts]
acts[0].trigger()
d = w.findChild(LighterDialog)
until(lambda: d.b_make.isEnabled(), "looked")
assert d.info.text().startswith("2 items can be made lighter. The pictures take") and "2 items are left out" in d.info.text(), d.info.text()
until(lambda: not d.v_then.isHidden(), "close-up")
shown = (w.search.text(), dict(w.filter))
d.b_make.click()
until(lambda: w.findChild(QMessageBox), "result")
box = w.findChild(QMessageBox)
assert "2 lighter copies made" in box.text() and "Not made" not in box.text(), box.text()
assert (w.search.text(), dict(w.filter)) == shown                 # the view stays as it is until it is asked for
next(b for b in box.buttons() if b.text() == "Show them").click()
until(lambda: sorted(r.name for r in w.model.rows) == ["Cape Lighter 2K", "Coat Lighter 2K"], lambda: [r.name for r in w.model.rows])
print("fine", flush=True)
os._exit(0)
'''


def test_several_in_the_window(tmp_path):
    root, files = several(tmp_path)
    r = subprocess.run([sys.executable, "-c", MANY, str(root), files[0]], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home"), "QT_QPA_PLATFORM": "offscreen"})
    assert "fine" in r.stdout, r.stdout + r.stderr
