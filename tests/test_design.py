"""Removing a print from clothing and adding a design (design.py, fabric.py, meshview.py, ui/designer.py), on a small
made-up library with a shirt that has "HX SPORTS" printed on it, and with the example designs."""
import hashlib
import json
import os
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from assetloom import bases, dazfile, design, design_art, fabric

ITEM = "People/Genesis 9/Clothing/Loom/Shirt/Loom Shirt.duf"
SIZE = 512


def _fabric_picture():
    rng = np.random.default_rng(3)
    a = 120 + fabric.blur(rng.normal(0, 40, (SIZE, SIZE)), 1)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGB")


def _printed(im):
    im = im.copy()
    ImageDraw.Draw(im).text((70, 230), "HX SPORTS", (245, 245, 245), ImageFont.load_default(26))
    return im


def _shirt():
    """A tube, open above and below: the front is the left half of the texture, the back the right half."""
    n, h = 24, 12
    pos, uvs, polys = [], [], []
    for j in range(h + 1):
        for i in range(n + 1):
            t = i / n * 2 * np.pi
            pos.append([-20 * np.cos(t), 100 + 50 * j / h, 12 * np.sin(t)])
            uvs.append([.02 + .96 * i / n, .04 + .92 * j / h])
    for j in range(h):
        for i in range(n):
            a = j * (n + 1) + i
            polys.append([0, 0, a, a + 1, a + n + 2, a + n + 1])
    return pos, uvs, polys


def _write(root, rel, doc):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        json.dump(doc, fh)
    return p


def _channel(name, value, image="", **more):
    c = {"id": name, "type": "float", "value": value, "current_value": value, **more}
    if image:
        c["image_file"] = image
    return {"channel": c}


def make_library(root, color=(1, 1, 1), extra=(), tiles=1):
    root = str(root)
    pos, uvs, polys = _shirt()
    _write(root, "data/Loom/Shirt/Shirt.dsf", {
        "file_version": "0.6.0.0", "asset_info": {"id": "/data/Loom/Shirt/Shirt.dsf", "type": "figure"},
        "geometry_library": [{
            "id": "Shirt", "name": "Shirt", "type": "polygon_mesh", "vertices": {"count": len(pos), "values": pos},
            "polygon_groups": {"count": 1, "values": ["all"]},
            "polygon_material_groups": {"count": 1, "values": ["Cloth"]},
            "polylist": {"count": len(polys), "values": polys}, "default_uv_set": "/data/Loom/Shirt/UV/default.dsf#default"}],
        "node_library": [{"id": "Shirt", "name": "Shirt", "type": "figure", "label": "Loom Shirt"}]})
    _write(root, "data/Loom/Shirt/UV/default.dsf", {
        "file_version": "0.6.0.0", "asset_info": {"type": "uv_set"},
        "uv_set_library": [{"id": "default", "vertex_count": len(pos), "uvs": {"count": len(uvs), "values": uvs},
                            "polygon_vertex_indices": []}]})
    tex = os.path.join(root, "Runtime", "Textures", "Loom", "Shirt")
    os.makedirs(tex, exist_ok=True)
    _printed(_fabric_picture()).save(os.path.join(tex, "shirt.png"))
    Image.new("L", (64, 64), 90).save(os.path.join(tex, "lace.png"))
    chans = [_channel(k, tiles) for k in design.GLOBAL_TILES[:2]] + list(extra)
    _write(root, ITEM, {
        "file_version": "0.6.0.0", "asset_info": {"id": "/" + ITEM.replace(" ", "%20"), "type": "wearable"},
        "scene": {
            "nodes": [{"id": "Shirt-1", "url": "/data/Loom/Shirt/Shirt.dsf#Shirt", "name": "Shirt", "label": "Loom Shirt",
                       "geometries": [{"id": "Shirt-g", "url": "/data/Loom/Shirt/Shirt.dsf#Shirt"}]}],
            "materials": [{"id": "Cloth-1", "url": "#Cloth", "geometry": "#Shirt-g", "groups": ["Cloth"],
                           "uv_set": "/data/Loom/Shirt/UV/default.dsf#default",
                           "diffuse": {"channel": {"id": "diffuse", "type": "color", "value": list(color),
                                                   "current_value": list(color),
                                                   "image_file": "/Runtime/Textures/Loom/Shirt/shirt.png"}},
                           "extra": [{"type": "studio/material/uber_iray"},
                                     {"type": "studio_material_channels", "channels": chans}]}]},
        "material_library": [{"id": "Cloth"}]})
    return root


@pytest.fixture
def lib(tmp_path):
    return make_library(tmp_path / "My Library")


def _state(root):
    out = {}
    for d, _s, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.md5(fh.read()).hexdigest()
    return out


def _work(lib, **k):
    return design.Work(os.path.join(lib, ITEM), [lib], **k)


def _add(w, name="Lightning", spot="front middle", width=14):
    at, facing = w.spot(spot)
    w.layers.append(design.Layer(design_art.example(name), at, facing, width, source={"example": name}))


def _color(style, lib):
    """The colour texture a saved style uses."""
    c = design.read_look(style).surfaces["Cloth"][design.COLOR]
    return Image.open(os.path.join(lib, *c.image.strip("/").split("/"))).convert("RGB"), c


def test_the_print_is_found_and_taken_off(lib):
    w = _work(lib)
    w.cleans = w.find_prints()
    assert len(w.cleans) == 1
    x0, y0, x1, y1 = (v * SIZE for v in w.cleans[0].box)
    assert x0 < 80 and y0 < 240 and x1 > 200 and y1 > 250 and y1 - y0 < 80
    im, _mask = w.clean_picture(w.sheets[0])
    a = np.asarray(im.convert("L"), float)
    plain = np.asarray(_fabric_picture().convert("L"), float)
    where = np.s_[225:265, 65:215]
    assert np.asarray(_printed(_fabric_picture()).convert("L"))[where].max() > 235
    assert a[where].max() <= plain.max() + 8                                   # no trace of the letters
    assert abs(a[where].mean() - plain[where].mean()) < 4
    assert abs(a[where].std() - plain[where].std()) < plain[where].std() * .3   # and it still has the weave
    assert np.abs(a[:180] - plain[:180]).max() == 0                            # the rest is as it was


def test_plain_cloth_has_nothing_to_find(lib):
    _fabric_picture().save(os.path.join(lib, "Runtime/Textures/Loom/Shirt/shirt.png"))
    assert _work(lib).find_prints() == []


@pytest.mark.parametrize("name", [n for n, _draw in design_art.EXAMPLES])
def test_every_example_prints(lib, name):
    w = _work(lib)
    _add(w, name)
    plain = np.asarray(w.base_picture(w.sheets[0], 256), int)
    im, cover = w.picture_with(w.sheets[0], 256)
    changed = np.abs(np.asarray(im.convert("RGB"), int) - plain).max(2) > 12
    assert changed.sum() > 150
    ys, xs = np.nonzero(changed)
    assert 40 < xs.mean() < 90                 # the front is the left half of the texture
    assert xs.max() < 128                      # nothing goes through to the back
    assert cover[changed].min() > 0


def test_saved_as_a_new_style_and_nothing_else_is_touched(lib):
    before = _state(lib)
    w = _work(lib)
    w.cleans = w.find_prints()
    _add(w)
    p = design.save(w, "Bolt")
    after = _state(lib)
    assert {k: after[k] for k in before} == before
    new = sorted(k.replace(os.sep, "/") for k in set(after) - set(before))
    assert all(k.startswith(("People/Genesis 9/Clothing/Loom/Shirt/Custom Designs/Loom Shirt/Bolt.",
                             "Runtime/Textures/AssetLoom Designs/Loom Shirt/Bolt/")) for k in new)
    assert p.replace(os.sep, "/").endswith("Custom Designs/Loom Shirt/Bolt.duf")
    im, c = _color(p, lib)
    assert c.value == [1, 1, 1]
    b = np.asarray(im.resize((256, 256)), int)
    yellow = (b[..., 0] > 150) & (b[..., 1] > 120) & (b[..., 2] < 110)
    assert yellow[:, :128].sum() > 100 and not yellow[:, 128:].any()
    doc = dazfile.load_json(p)
    assert doc["asset_info"]["type"] == "preset_material"
    for i in doc["image_library"]:                         # every picture it names is there
        for m in i["map"]:
            assert os.path.isfile(os.path.join(lib, *m["url"].replace("%20", " ").strip("/").split("/")))


def test_the_style_belongs_to_its_item(lib):
    w = _work(lib)
    _add(w)
    p = design.save(w, "Bolt")
    assert os.path.normpath(design.item_of(p)) == os.path.normpath(w.item_path)
    need = bases.read_need(p)
    assert need.type in bases.MATERIAL_TYPES and [str(s).lower() for s in need.surfaces] == ["cloth"]


def test_a_name_that_is_taken_is_never_written_over(lib):
    w = _work(lib)
    _add(w)
    design.save(w, "Bolt")
    before = _state(lib)
    with pytest.raises(design.CantDo):
        design.save(w, "Bolt")
    assert _state(lib) == before
    assert design.free_name(w.item_path, "Bolt") == "Bolt 2"


def test_when_saving_fails_nothing_stays_behind(lib, monkeypatch):
    w = _work(lib)
    _add(w)
    before, folders = _state(lib), sorted(d for d, _s, _f in os.walk(lib))

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(design, "to_recipe", full)
    with pytest.raises(design.CantDo, match="No space"):
        design.save(w, "Bolt")
    assert _state(lib) == before
    assert sorted(d for d, _s, _f in os.walk(lib)) == folders


def test_a_file_that_comes_in_while_saving_is_left_alone(lib, monkeypatch):
    w = _work(lib)
    _add(w)
    path = design.places(w.item_path, "Bolt")[1]
    real = design._Preset.write

    def late(self, p, *a):
        with open(path, "w") as fh:
            fh.write("somebody else's")
        return real(self, p, *a)
    monkeypatch.setattr(design._Preset, "write", late)
    with pytest.raises(Exception):
        design.save(w, "Bolt")
    with open(path) as fh:
        assert fh.read() == "somebody else's"


def test_nothing_changed_is_not_saved(lib):
    before = _state(lib)
    with pytest.raises(design.CantDo, match="Nothing is changed"):
        design.save(_work(lib), "Empty")
    assert _state(lib) == before


def test_opened_again_with_everything_in_it(lib):
    w = _work(lib)
    w.cleans = w.find_prints()
    _add(w, "Sunset", "back upper", 18)
    w.layers[0].angle, w.layers[0].opacity, w.layers[0].mirror = 12.0, .8, True
    p = design.save(w, "Sun")
    r = design.reopen(p, [lib])
    assert [vars(c) for c in r.cleans] == [vars(c) for c in w.cleans]
    a, b = r.layers[0], w.layers[0]
    assert (a.width, a.angle, a.opacity, a.mirror, a.source) == (b.width, b.angle, b.opacity, b.mirror, b.source)
    assert np.allclose(a.at, b.at) and np.allclose(a.facing, b.facing)
    assert np.array_equal(np.asarray(a.art), np.asarray(b.art))
    x = r.picture_with(r.sheets[0], 256)[0], w.picture_with(w.sheets[0], 256)[0]
    assert np.array_equal(np.asarray(x[0]), np.asarray(x[1]))


def test_a_design_can_start_from_a_saved_style(lib):
    w = _work(lib)
    w.cleans = w.find_prints()
    p = design.save(w, "Plain")
    again = _work(lib, style_path=p)
    assert again.find_prints() == []
    _add(again, "Heart")
    q = design.save(again, "Heart")
    im, _c = _color(q, lib)
    b = np.asarray(im.resize((256, 256)), int)
    assert (np.abs(b[..., 0] - b[..., 1]) > 60).sum() > 100


def test_the_color_of_the_item_stays_and_the_design_keeps_its_own(tmp_path):
    lib = make_library(tmp_path / "Lib", color=(1, .2, .2))
    w = _work(lib)
    _add(w)
    im, c = _color(design.save(w, "Red"), lib)
    assert c.value == [1, 1, 1]                            # the red is in the picture, or the design would turn red too
    b = np.asarray(im.resize((256, 256)), int)
    cloth = b[60:200, 150:240].reshape(-1, 3).mean(0)
    assert cloth[0] > cloth[1] * 1.6
    assert ((b[..., 0] > 150) & (b[..., 1] > 120) & (b[..., 2] < 110)).sum() > 100


def test_surfaces_that_the_mesh_does_not_have_are_left_out(lib):
    p = os.path.join(lib, ITEM)
    doc = dazfile.load_json(p)
    more = json.loads(json.dumps(doc["scene"]["materials"][0]))
    more["id"], more["url"], more["groups"] = "Pocket-1", "#Pocket", ["Pocket"]
    doc["scene"]["materials"].insert(0, more)
    with open(p, "w") as fh:
        json.dump(doc, fh)
    assert [s.surfaces for s in _work(lib).sheets] == [["Cloth"]]


def test_words_on_one_line_are_one_place():
    line = [(1, (10, 50, 30, 60)), (2, (36, 50, 80, 61)), (1, (10, 90, 80, 100))]
    assert fabric._words_joined(line) == [(2, (10, 50, 80, 61)), (1, (10, 90, 80, 100))]


def test_a_design_stays_in_the_middle_when_it_is_too_tall(lib):
    w = _work(lib)
    for high in (10, 80):
        at, facing = w.spot("front middle", high)
        assert abs(at[0]) < .5 and facing[2] > .9
    assert w.spot("back upper", 10)[1][2] < -.9


def test_it_says_when_two_places_share_a_texture(lib):
    w = _work(lib)
    assert not w.repeats() and w.notes() == []
    w.mesh.uv[..., 0] = w.mesh.uv[..., 0] * 2 % 1            # front and back on the same part
    assert w.repeats() and "more than one place" in w.notes()[0]


def test_cloth_that_repeats_gets_one_design(tmp_path):
    lib = make_library(tmp_path / "Lib", tiles=4)
    w = _work(lib)
    assert w.sheets[0].tiles == (4, 4)
    _add(w)
    p = design.save(w, "One")
    look = design.read_look(p).surfaces["Cloth"]
    assert [look[k].value for k in design.GLOBAL_TILES[:2]] == [1, 1]
    b = np.asarray(_color(p, lib)[0].resize((256, 256)), int)
    ys, xs = np.nonzero((b[..., 0] > 150) & (b[..., 1] > 120) & (b[..., 2] < 110))
    assert len(xs) > 100 and xs.max() < 128 and np.ptp(ys) < 120


@pytest.mark.parametrize("solid", [True, False])
def test_lace_is_closed_under_the_design_when_asked(tmp_path, solid):
    lace = "/Runtime/Textures/Loom/Shirt/lace.png"
    lib = make_library(tmp_path / "Lib", extra=[_channel("Cutout Opacity", 1, lace)])
    w = _work(lib)
    _add(w)
    c = design.read_look(design.save(w, "Lace", solid=solid)).surfaces["Cloth"]["Cutout Opacity"]
    if not solid:
        assert c.image == lace
        return
    a = np.asarray(Image.open(os.path.join(lib, *c.image.strip("/").split("/"))).convert("L"), int)
    assert a.max() > 240 and abs(int(np.median(a)) - 90) < 3


def test_a_picture_with_a_plain_background_can_be_cut_out():
    im = Image.new("RGBA", (200, 200), "white")
    ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill=(200, 20, 20, 255))
    assert design_art.has_ground(im)
    a = np.asarray(design_art.without_ground(im))[..., 3]
    assert a[2, 2] == 0 and a.shape[0] <= 200 and a[a.shape[0] // 2, a.shape[1] // 2] == 255
    assert not design_art.has_ground(design_art.example("Star"))


# ------------------------------------------------------------------ logos of all kinds
def _cloth(color, rough=12, size=1024):
    rng = np.random.default_rng(5)
    a = np.array(color, float) + fabric.blur(rng.normal(0, rough * 3, (size, size)), 1)[..., None]
    return np.clip(a, 0, 255).astype(np.uint8)


def _take_off(a):
    """(the boxes found, the picture without them)"""
    cloth = np.ones(a.shape[:2], bool)
    cloth[:40], cloth[-40:], cloth[:, :40], cloth[:, -40:] = False, False, False, False
    boxes = fabric.find_prints(Image.fromarray(a), cloth)
    mask = np.zeros(cloth.shape, bool)
    for b in boxes:
        win, m = fabric.print_mask(a, cloth, [v * len(a) for v in b])
        mask[win] |= m
    return boxes, fabric.fill(a, mask, cloth)


def test_a_worn_logo_goes_with_all_its_splashes():
    plain = _cloth((200, 140, 10))
    im = Image.fromarray(plain)
    d = ImageDraw.Draw(im)
    d.ellipse((380, 380, 640, 640), fill=(200, 50, 10))
    d.rectangle((400, 500, 620, 540), fill=(20, 140, 20))
    for i in range(24):                                     # bits all around it
        x, y = 510 + 145 * np.cos(i * .26), 510 + 145 * np.sin(i * .26)
        d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(200, 40, 10))
    boxes, out = _take_off(np.asarray(im))
    assert len(boxes) == 1
    smooth = np.abs(fabric.blur(out.astype(np.float32), 3) - fabric.blur(plain.astype(np.float32), 3)).max(-1)
    assert smooth[340:680, 340:680].max() < 30 and smooth[340:680, 340:680].mean() < 8


def test_a_print_over_the_whole_front_is_found():
    im = Image.fromarray(_cloth((230, 80, 110), 4))
    d = ImageDraw.Draw(im)
    for i in range(9):
        for j in range(13):
            if (i + j) % 7:
                d.ellipse((70 + i * 48, 130 + j * 48, 122 + i * 48, 182 + j * 48), fill=(20 + 20 * i, 60 + 10 * j, 90))
    boxes, out = _take_off(np.asarray(im))
    assert len(boxes) == 1 and boxes[0][2] - boxes[0][0] > .4 and boxes[0][3] - boxes[0][1] > .55
    assert (np.abs(out[100:800, 60:560].astype(int) - [230, 80, 110]).max(-1) > 60).mean() < .01


def test_splashes_all_over_the_cloth_are_no_logo():
    rng = np.random.default_rng(2)
    im = Image.fromarray(_cloth((15, 15, 18), 5))
    d = ImageDraw.Draw(im)
    for x, y in rng.integers(60, 960, (500, 2)):
        d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(110, 30, 10))
    plain = np.asarray(im).copy()
    assert _take_off(plain)[0] == []
    d.text((330, 480), "REBEL", (235, 235, 225), ImageFont.load_default(110))
    boxes, out = _take_off(np.asarray(im))
    assert len(boxes) == 1 and .28 < boxes[0][0] < .36
    assert out[470:620, 320:720].min(-1).max() < 100            # nothing of the letters is left


def test_a_dark_hem_under_the_print_changes_nothing():
    a = _cloth((165, 165, 165), 22).copy()
    a[560:600] = (a[560:600] * .45).astype(np.uint8)
    a[615:640] = (a[615:640] * .45).astype(np.uint8)
    plain = a.copy()
    im = Image.fromarray(a)
    ImageDraw.Draw(im).text((330, 440), "HX Sports", (254, 254, 254), ImageFont.load_default(80))
    printed = np.asarray(im)
    cloth = np.ones(a.shape[:2], bool)
    win, m = fabric.print_mask(printed, cloth, (320, 440, 720, 556))
    mask = np.zeros(cloth.shape, bool)
    mask[win] = m
    letters = (printed != plain).any(-1) & (printed.min(-1) > 245)
    assert letters.sum() > 3000 and (letters & ~mask).sum() < .002 * letters.sum()
    assert not mask[566:].any()


# ------------------------------------------------------------------ the window, and AssetLoom around it
@pytest.fixture
def win(lib, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.scanner import scan_root
    from assetloom.ui import main_window as M
    config.ensure_dirs()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda s: None, raising=False)
    w = M.MainWindow()
    w.index.replace_library_assets(w.index.add_library(lib), scan_root(lib))
    w.refresh()
    yield app, w
    w.close()


def _until(app, f, s=60):
    end = time.time() + s
    while not f():
        assert time.time() < end, "timed out"
        app.processEvents()
        time.sleep(.01)


def test_the_window_from_print_to_daz(win, lib, monkeypatch):
    from assetloom import parts
    from assetloom.ui import designer
    app, w = win
    row = next(r for r in w.index.search() if r.name.startswith("Loom Shirt"))
    assert designer.can_design(row)
    d = designer.open_designer(w, row)
    _until(app, lambda: d.work and not d.busy)
    d.find_prints()
    _until(app, lambda: not d.busy)
    assert len(d.work.cleans) == 1
    d.add_art(design_art.example("Flame"), {"example": "Flame"})
    text = {"text": "LOOM", "font": "DejaVu Sans", "bold": True, "color": "#ffffff", "outline": 4,
            "outline_color": "#101010", "arc": 20}
    d.add_art(designer.text_picture(text), text)
    d.name.setText("Flame shirt")
    sent = []
    monkeypatch.setattr(w, "send_rows", lambda rows, host, wearer="": sent.append((rows[0].name, host)))
    d.save("daz")
    _until(app, lambda: sent)
    assert [(n.lower(), h) for n, h in sent] == [("flame shirt", "daz")]
    new = next(r for r in w.index.search() if r.name.lower() == "flame shirt")
    groups, plain = bases.plan(w.index, [new])
    assert [b.name for b in groups[0].bases] == [row.name] and not plain      # the shirt is sent along with it
    assert new.id in parts.part_ids(w.index)                                 # on the page of the shirt, not in the list
    _until(app, lambda: not d.busy)
    d.close()
    again = designer.open_designer(w, new)
    _until(app, lambda: again.work and not again.busy)
    assert [la.source.get("text") or la.source.get("example") for la in again.work.layers] == ["Flame", "LOOM"]
    assert again.name.text() != "" and len(again.work.cleans) == 1
    again._kept = True
    again.close()


# ------------------------------------------------------------------ moving, resizing and erasing
def _white(im):
    """Where the print is: the letters are the only thing on the shirt that is near white."""
    return np.asarray(im.convert("L"), int) > 215


def test_the_makers_logo_becomes_a_design_that_prints_the_same(lib):
    w = _work(lib)
    w.cleans = w.find_prints()
    la = w.lift(w.cleans[0])
    w.layers.append(la)
    now = _white(w.picture_with(w.sheets[0], SIZE)[0])
    was = _white(Image.open(os.path.join(lib, "Runtime/Textures/Loom/Shirt/shirt.png")))
    assert was.sum() > 100
    near = fabric.grow(was, 2)
    assert not (now & ~near).any()                             # just where it was
    assert (fabric.grow(now, 2) & was).sum() > was.sum() * .9


def test_the_makers_logo_moves_shrinks_and_loses_parts(lib):
    w = _work(lib)
    w.cleans = w.find_prints()
    la = w.lift(w.cleans[0])
    w.layers.append(la)
    a = np.nonzero(_white(w.picture_with(w.sheets[0], SIZE)[0]))
    la.at = (la.at[0], la.at[1] + 8, la.at[2])
    b = np.nonzero(_white(w.picture_with(w.sheets[0], SIZE)[0]))
    assert a[0].mean() - b[0].mean() > 40                      # higher up, and none left at the old place
    assert b[0].max() < a[0].min()
    la.width *= .6
    c = np.nonzero(_white(w.picture_with(w.sheets[0], SIZE)[0]))
    assert .45 < np.ptp(c[1]) / np.ptp(b[1]) < .75
    la.width /= .6
    la.gone = Image.new("L", la.art.size, 0)                   # the right half goes
    la.gone.paste(255, (la.art.width // 2, 0) + la.art.size)
    d = np.nonzero(_white(w.picture_with(w.sheets[0], SIZE)[0]))
    assert len(d[0]) and np.ptp(d[1]) < np.ptp(b[1]) * .6
    r = design.reopen(design.save(w, "Half"), [lib])
    assert r.layers[0].source == la.source
    assert np.array_equal(np.asarray(r.layers[0].gone), np.asarray(la.gone))       # so that it can still come back
    assert np.array_equal(np.asarray(r.layers[0].art), np.asarray(la.art))


def test_a_click_takes_one_color_or_a_whole_shape():
    im = Image.new("RGBA", (120, 60), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((5, 5, 50, 50), fill=(200, 30, 30, 255))
    d.rectangle((20, 20, 35, 35), fill=(255, 255, 255, 255))
    d.rectangle((70, 5, 110, 50), fill=(200, 30, 30, 255))
    one = np.asarray(design_art.part_at(im, 27, 27, True)) > 0
    assert one[27, 27] and not one[10, 10] and not one[27, 90]
    whole = np.asarray(design_art.part_at(im, 27, 27, False)) > 0
    assert whole[27, 27] and whole[10, 10] and not whole[27, 90]
    assert design_art.part_at(im, 60, 30, True) is None


def test_the_window_moves_resizes_turns_and_erases(win, lib, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from assetloom.ui import designer
    app, w = win
    d = designer.open_designer(w, next(r for r in w.index.search() if r.name.startswith("Loom Shirt")))
    _until(app, lambda: d.work and not d.busy)
    d.find_prints()
    _until(app, lambda: not d.busy)
    d.lift_logo()
    _until(app, lambda: not d.busy)
    assert len(d.work.layers) == 1 and d.layer_list.item(0).text().startswith("Logo from")
    d.lift_logo()                                              # again: the same one, not a second
    assert len(d.work.layers) == 1 and not d.busy
    v, la = d.item_view, d.work.layers[0]

    def drag(a, b):
        a, b = QPoint(*map(round, a)), QPoint(*map(round, b))
        QTest.mousePress(v, Qt.LeftButton, pos=a)
        QTest.mouseMove(v, b)
        QTest.mouseRelease(v, Qt.LeftButton, pos=b)
        app.processEvents()

    mid, at, width = v.on_screen([la.at])[0], la.at, la.width
    drag(mid + [6, 0], mid + [6, 0])
    assert np.allclose(la.at, at, atol=1)                      # a click on it does not move it
    drag(mid, mid + [0, -40])
    assert la.at[1] > at[1] + 1 and la.width == width
    mid, corner = v.on_screen([la.at])[0], v.handles()[0][1]
    drag(corner, mid + (corner - mid) * .5)
    assert la.width == pytest.approx(width * .5, rel=.15) and d.width_box.value() == pytest.approx(la.width, abs=.1)
    knob = v.handles()[2]
    drag(knob, v.on_screen([la.at])[0] + [40, 40])
    assert abs(la.angle) > 20
    x = la.width
    QTest.keyClick(v, Qt.Key_Plus)
    d.more_btn.click()
    assert la.width > x * 1.1

    def erase(dlg):
        dlg.view.box(0, 0, la.art.width / 2, la.art.height)
        return designer.QDialog.Accepted
    monkeypatch.setattr(designer.EraseDialog, "exec", erase)
    d.erase_parts()
    assert np.asarray(la.shown())[:, : la.art.width // 2 - 1, 3].max() == 0 and np.asarray(la.shown())[..., 3].max() > 0
    d.clean_list.setCurrentRow(0)
    d._drop_clean()                                            # the print is back in its place: not twice on the shirt
    assert not d.work.layers and not d.work.cleans
    d._kept = True
    d.close()


# ------------------------------------------------------------------ the Design Studio
def test_a_copy_goes_to_the_other_side(lib):
    w = _work(lib)
    at, facing = w.spot("front middle")
    back = w.around(at, 180)
    assert facing[2] > .9 and back[1][2] < -.9
    assert back[0][1] == pytest.approx(at[1], abs=.5) and back[0][2] < 0 < at[2]
    assert w.spot("left side")[1][0] > .9 and w.spot("right side")[1][0] < -.9
    to = w.slide(at, facing, 5, -4)
    assert to[0][0] == pytest.approx(at[0] + 5, abs=.6) and to[0][1] == pytest.approx(at[1] - 4, abs=.6)
    assert w.spot("left sleeve") is None                       # a tube has none


def test_designs_already_printed_can_be_kept(lib):
    w = _work(lib)
    _add(w, "Star")
    _add(w, "Flame", "front lower")
    s = w.sheets[0]
    base = w.base_picture(s, 256)
    all_of_it = np.asarray(w.picture_with(s, 256, base)[0])
    both, w.layers = w.layers, w.layers[:1]
    first = w.picture_with(s, 256, base)[0]
    w.layers = both[1:]
    assert np.array_equal(np.asarray(w.picture_with(s, 256, base, first)[0]), all_of_it)


@pytest.fixture
def studio(win, lib):
    from assetloom.ui import designer
    app, w = win
    d = designer.open_designer(w, next(r for r in w.index.search() if r.name.startswith("Loom Shirt")))
    _until(app, lambda: d.work and not d.busy)
    assert w.stack.currentIndex() == 3 and w.studio.dlg is d and not d.isWindow()
    yield app, w, d
    if w.studio.dlg is not None:
        w.studio.close_design()


def _drag(app, view, *places):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    p = [QPoint(*(round(float(v)) for v in q)) for q in places]
    QTest.mousePress(view, Qt.LeftButton, pos=p[0])
    for q in p[1:]:
        QTest.mouseMove(view, q)
    QTest.mouseRelease(view, Qt.LeftButton, pos=p[-1])
    app.processEvents()


def test_a_drawing_is_on_the_shirt_and_can_be_gone_on_with(studio, lib):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    app, w, d = studio
    b = d.board

    def on(x, y):
        q = b._on(QPointF(x, y))
        return q.x(), q.y()
    d.draw_new()
    app.processEvents()
    assert not d.work.layers
    _drag(app, b, on(200, 700), on(500, 760), on(800, 700))
    assert len(d.work.layers) == 1 and [o["k"] for o in b.objects] == ["stroke"]
    la = d.work.layers[0]
    wide = la.width
    d._tool("shape")
    _drag(app, b, on(350, 200), on(650, 500))
    assert d.work.layers == [la] and la.width == pytest.approx(wide, rel=.02)       # higher now, but not wider
    assert b.tool == "select" and b.chosen()["shape"] == "Star"
    x = b.chosen()["x"]
    _drag(app, b, on(500, 380), on(600, 380))
    assert b.chosen()["x"] == pytest.approx(x + 100, abs=8)
    c = b._handles()[0][2]
    w0 = b.chosen()["w"]
    _drag(app, b, (c.x(), c.y()), (c.x() + 20, c.y() + 20))
    assert b.chosen()["w"] > w0 + 5
    d._tool("erase")
    before = np.asarray(la.art)[..., 3].astype(int).sum()
    _drag(app, b, on(300, 700), on(700, 760))
    assert np.asarray(la.art)[..., 3].astype(int).sum() < before
    QTest.keyClick(b, Qt.Key_Z, Qt.ControlModifier)
    assert [o["k"] for o in b.objects] == ["stroke", "shape"]
    at = la.at                                                 # moved on the shirt: it stays there when it is drawn on
    la.at, la.facing = d.work.slide(la.at, la.facing, 0, 6)
    d._tool("brush")
    _drag(app, b, on(500, 720), on(520, 720))
    assert la.at[1] - at[1] == pytest.approx(6, abs=1.0)
    again = design.reopen(design.save(d.work, "Drawn"), [lib])
    assert again.layers[0].source["drawing"] == json.loads(json.dumps(la.source["drawing"]))
    b.clear()
    assert not d.work.layers


def test_every_view_shows_and_moves_the_designs(studio):
    app, w, d = studio
    d.add_art(design_art.example("Star"), {"example": "Star"})
    d.copy_layer((180,))
    d.copy_layer((None,))
    assert len(d.work.layers) == 3
    assert [designer_side(la) for la in d.work.layers] == ["front", "back", "back"]
    d.set_mode("2d")
    app.processEvents()
    v = d.flats[0]
    v.look_from("Front")
    d.layer_list.setCurrentRow(0)
    la = d.work.layers[0]
    assert v.handles() is not None
    q = v.on_screen(la.corners())
    k = np.linalg.norm(q[1] - q[0]) / la.width
    mid = v.on_screen([la.at])[0]
    at = la.at
    _drag(app, v, mid, mid + [30, 0])
    assert la.at[0] - at[0] == pytest.approx(30 / k, rel=.15)              # flat: a cm is as long everywhere
    mid = v.on_screen([la.at])[0]
    _drag(app, v, mid, [v.middle_line() + 3, mid[1]])
    assert abs(la.at[0]) < .05                                            # it holds on to the middle
    v.look_from("Back")
    assert v.handles() is None
    d.set_mode("all")
    app.processEvents()
    assert [f.side for f in d.flats] == ["Front", "Back", "Left", "Right"] and len(d._views()) == 4
    d.copy_layer((90, 180, -90))
    assert len(d.work.layers) == 6
    d._drop_layer()
    d._step()
    d.undo()
    assert len(d.work.layers) == 6
    d.redo()
    assert len(d.work.layers) == 5
    for mode in ("both", "draw", "text", "3d"):
        d.set_mode(mode)
        app.processEvents()
        assert d.mode == mode
    d._show_before()
    assert len(d._before) == len(d.work.sheets)


def designer_side(la):
    from assetloom.ui import designer
    return designer._side_of(la.facing)


def test_the_tab_lists_clothing_and_guards_what_is_not_saved(win, lib, monkeypatch):
    from assetloom.ui import studio as page
    app, w = win
    w.show_page(3)
    _until(app, lambda: w.studio.list.count())
    mine = [i for i, r in enumerate(w.studio._rows) if r.primary_path.startswith(lib)]      # one index for all tests
    assert len(mine) == 1 and {r.name for r in w.studio._rows} == {"Loom Shirt"}
    w.studio._open(w.studio.list.item(mine[0]))
    d = w.studio.dlg
    _until(app, lambda: d.work and not d.busy)
    d.add_art(design_art.example("Star"), {"example": "Star"})
    assert w.busy_with() == "a design that is not saved yet"
    asked = []
    monkeypatch.setattr(page.QMessageBox, "question", lambda *a: asked.append(a) or page.QMessageBox.No)
    w.open_designer(w.studio._rows[0])
    assert asked and w.studio.dlg is d                          # it is kept
    assert not w.close()
    w.studio.close_design()
    assert w.studio.dlg is None and w.studio.stack.currentIndex() == 0 and not w.busy_with()


# ------------------------------------------------------------------ the tools of the drawing board
def _round(n=40, x=500, y=500, r=200):
    t = np.linspace(0, 2 * np.pi, n)
    return np.stack([x + r * np.cos(t), y + r * np.sin(t)], 1)


def _corners(*p, n=20):
    p = np.array(p + p[:1], float)
    return np.concatenate([np.linspace(a, b, n) for a, b in zip(p, p[1:])])


def test_a_rough_line_becomes_the_shape_that_was_meant():
    from assetloom.ui import draw
    shake = np.random.default_rng(1).normal(0, 3, (400, 2))

    def shape(p):
        return draw.clean_shape(p + shake[:len(p)], 10, "#fff")
    o = shape(_round())
    assert o["shape"] == "Ellipse" and o["w"] == o["h"] == pytest.approx(400, abs=20) and o["x"] == pytest.approx(500, abs=8)
    o = shape(_corners((200, 200), (700, 210), (690, 500), (205, 490)))
    assert o["shape"] == "Rectangle" and o["a"] == 0 and o["w"] == pytest.approx(500, abs=25)
    o = shape(_corners((200, 600), (500, 200), (800, 600)))
    assert o["k"] == "path" and len(o["nodes"]) == 3 and o["closed"]
    o = shape(np.linspace([100, 100], [600, 115], 30))
    assert o["shape"] == "Line" and o["a"] == 0
    t = np.linspace(0, 6.3, 60)
    assert shape(np.stack([100 + 120 * t, 500 + 200 * np.sin(t)], 1)) is None      # a wave stays a wave


@pytest.fixture
def board():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import draw
    app = QApplication.instance() or QApplication([])
    b = draw.Board()
    b.resize(624, 624)                                          # 600 pixels for the 1000 units
    b.show()
    yield app, b
    b.close()


def _box(b, x, y, w=100, h=100, **more):
    b.objects.append({"k": "shape", "shape": "Rectangle", "x": x, "y": y, "w": w, "h": h, "a": 0, "c": "#d8262c", "filled": True, **more})


def _on(b, x, y):
    from PySide6.QtCore import QPointF
    q = b._on(QPointF(x, y))
    return q.x(), q.y()


def test_parts_are_lined_up_grouped_and_repeated(board):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    app, b = board
    for x, y in ((200, 200), (330, 500), (800, 620)):
        _box(b, x, y)
    b.choose_all()
    b.distribute(True)
    assert [o["x"] for o in b.objects] == pytest.approx([200, 500, 800])
    b.align("top")
    assert {round(o["y"]) for o in b.objects} == {200}
    QTest.keyClick(b, Qt.Key_G, Qt.ControlModifier)
    b.choose(1)
    assert sorted(b.sel) == [0, 1, 2]                           # one of a group is all of it
    b.tool = "select"
    _drag(app, b, _on(b, 500, 200), _on(b, 520, 300), _on(b, 507, 502))
    assert [o["x"] for o in b.objects] == pytest.approx([200, 500, 800], abs=.01) and b.objects[0]["y"] == pytest.approx(500)       # it snaps
    b.align("bottom")                                           # one thing: with the board
    assert b.objects[0]["y"] == pytest.approx(950)
    b.double()
    assert len(b.objects) == 6 and len({o["g"] for o in b.objects}) == 2
    b.remove()
    b.group(False)
    b.choose([0])
    b.repeat("circle", 6)
    assert len(b.objects) == 8
    b.choose([0])
    b.repeat("brick", 4, 3)
    x0, y0, x1, y1 = __import__("assetloom.ui.draw", fromlist=["x"]).bounds(b.objects[-12:])
    assert len(b.objects) == 19 and x0 >= 19 and x1 <= 981
    n = len(b.done)
    while b.done:
        b.undo()
    assert len(b.objects) == 3 and n > 8 and b.objects[1]["x"] == 330


def test_order_locks_and_colors_of_parts(board):
    app, b = board
    for i, c in enumerate(("#ff0000", "#00ff00", "#0000ff")):
        _box(b, 300 + 60 * i, 500, 200, 200, name=i)
        b.objects[-1]["c"] = c
    b.choose(0)
    b.shift(1)
    assert [o["name"] for o in b.objects] == [1, 0, 2]
    b.shift(2)
    assert [o["name"] for o in b.objects] == [1, 2, 0] and b.chosen()["name"] == 0
    b.shift(-2)
    b.shift(-1)
    assert [o["name"] for o in b.objects] == [0, 1, 2]
    b.order([2, 1, 0])
    assert b.chosen()["name"] == 0 and b.current == 2
    b.recolor("#00ff00", "#123456")
    assert b.colors()[:3] and "#123456" in b.colors() and "#00ff00" not in b.colors()
    b.set_flag(2, "lock", True)
    b.choose_all()
    b.remove()
    assert [o["name"] for o in b.objects] == [0]


def test_symmetry_smoothing_and_the_pen(board):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from assetloom.ui import draw
    app, b = board
    b.symmetry, b.color = "v", "#ffffff"
    _drag(app, b, *[_on(b, x, 200 + x / 4) for x in range(100, 420, 20)])
    assert len(b.objects) == 2 and b.objects[0]["x"] + b.objects[1]["x"] == pytest.approx(1000)
    a = np.asarray(draw.from_qimage(draw.draw_all(b.objects, 400)))[..., 3].astype(int)
    assert np.abs(a - a[:, ::-1]).mean() < 1.5
    b.symmetry = "r6"
    _drag(app, b, _on(b, 500, 100), _on(b, 500, 200))
    assert len(b.objects) == 8
    b.symmetry = ""
    b.clear()
    zig = [(100 + 10 * i, 500 + 25 * (-1) ** i) for i in range(60)]

    def rough(smooth):
        b.smooth = smooth
        b.begin(QPointF(*zig[0]))
        for q in zig[1:]:
            b.go(QPointF(*q))
        b.end()
        return np.abs(np.diff(np.array(b.objects[-1]["pts"])[5:-2, 1])).mean()
    assert rough(.9) < rough(0) * .3
    o = b.objects[-2]
    assert o["x"] + o["w"] / 2 == pytest.approx(zig[-1][0], abs=1)          # it still ends where the hand did
    b.clear()
    b.tool = "pen"
    for q in ((300, 700), (500, 300), (700, 700)):
        _drag(app, b, _on(b, *q), _on(b, q[0] + 40, q[1]))
    QTest.keyClick(b, Qt.Key_Z)                                 # not a key of the board
    QTest.mouseClick(b, Qt.LeftButton, pos=draw.QPointF(*_on(b, 300, 700)).toPoint())
    assert [o["k"] for o in b.objects] == ["path"] and b.objects[0]["closed"] and not b.nodes
    b.choose(0)
    n = draw.board_nodes(b.objects[0])
    assert np.allclose([x[:2] for x in n], [(300, 700), (500, 300), (700, 700)], atol=2)
    _drag(app, b, _on(b, n[1][0], n[1][1]), _on(b, 500, 400))
    assert draw.board_nodes(b.objects[0])[1][1] == pytest.approx(400, abs=2)


def test_effects_change_only_what_they_should():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import draw
    app = QApplication.instance() or QApplication([])  # noqa: F841
    disc = {"k": "shape", "shape": "Ellipse", "x": 500, "y": 500, "w": 400, "h": 400, "a": 0, "c": "#ffffff", "filled": True}
    bar = dict(disc, shape="Rectangle", w=900, h=100, c="#ff0000")

    def alpha(*o):
        return np.asarray(draw.from_qimage(draw.draw_all(list(o), 200)))
    plain = alpha(disc)[..., 3]
    inside = alpha(disc, dict(bar, clip=True))
    assert np.abs(inside[..., 3].astype(int) - plain).max() <= 2 and tuple(inside[100, 100]) == (255, 0, 0, 255)
    assert alpha(dict(disc, o=.5))[100, 100, 3] == pytest.approx(128, abs=2)
    worn = alpha(dict(disc, worn=.6))[..., 3]
    assert .2 < worn.sum() / plain.sum() < .8 and not worn[plain == 0].any()
    assert np.array_equal(worn, alpha(dict(disc, worn=.6))[..., 3])
    assert alpha(dict(disc, shadow=.8))[..., 3].astype(int).sum() > plain.astype(int).sum() * 1.05
    fade = alpha(dict(disc, c2="#000000", grad="down"))
    assert fade[65, 100, 0] > 200 > 60 > fade[135, 100, 0]
    assert not alpha(dict(disc, hide=True)).any()
    soft = {"k": "stroke", "pts": [[-200, 0], [200, 0]], "x": 500, "y": 500, "a": 0, "w": 400, "h": 1, "w0": 400, "h0": 1, "size": 80,
            "c": "#ffffff"}
    assert len(np.unique(alpha(dict(soft, soft=1.0))[60:140, 100, 3])) > len(np.unique(alpha(soft)[60:140, 100, 3])) + 5
    # drawings of 0.11.42 look as they did
    assert draw.to_art([soft])[1] == pytest.approx((260, 460, 740, 540), abs=2)


def test_the_brush_draws_on_the_shirt_itself(studio):
    app, w, d = studio
    d.draw_new()
    app.processEvents()
    b, v = d.board, d.item_view
    b.smooth = 0
    mid = v.on_screen([d._anchor["at"]])[0]
    _drag(app, v, *[mid + [x, 10] for x in range(-20, 21, 4)])
    assert [o["k"] for o in b.objects] == ["stroke"] and len(d.work.layers) == 1
    la = d.work.layers[0]
    ends = v.on_screen(la.corners())
    assert ends[:2, 0].min() == pytest.approx(mid[0] - 20, abs=5) and la.holds(v.under(draw_point(mid + [0, 10]))[0])
    at = np.array(la.at)
    _drag(app, v, mid + [0, -30], mid + [0, -20])               # what was there stays where it was
    assert len(b.objects) == 2 and la.at[1] > at[1]
    assert v.on_screen(la.corners())[:, 1].max() == pytest.approx(ends[:, 1].max(), abs=1.5)
    v.look_from("Back")
    _drag(app, v, mid, mid + [10, 0])
    assert len(b.objects) == 2 and "New design" in d.status.text()


def draw_point(q):
    from PySide6.QtCore import QPointF
    return QPointF(*q)


def test_a_drawing_is_kept_for_other_items_and_layouts_open(studio, tmp_path, monkeypatch):
    from assetloom.ui import designer, drawpanel
    app, w, d = studio
    d.settings["created_dir"] = str(tmp_path)
    d.draw_new()
    p = d.draw_panel
    p.add_template(drawpanel.templates()["Round badge"])
    n = len(d.board.objects)
    assert n == 5 and p.parts.count() == n and len(d.work.layers) == 1
    monkeypatch.setattr(designer.QInputDialog, "getText", lambda *a, **k: ("Badge: 1", True))
    d._keep_drawing()
    d._keep_drawing()
    assert sorted(os.listdir(tmp_path / "Designs")) == ["Badge 1 2.design.json", "Badge 1 2.png", "Badge 1.design.json", "Badge 1.png"]
    d.board.clear()

    def pick(dlg):
        dlg.chosen = "file", str(tmp_path / "Designs" / "Badge 1.png")
        return designer.QDialog.Accepted
    monkeypatch.setattr(designer.GalleryDialog, "exec", pick)
    d._board_example()
    assert len(d.board.objects) == n and d.board.objects[3]["text"]["text"] == "BRAND"
    p.parts.item(0).setSelected(True)
    d.board.sel = [n - 1]
    p.opacity.setValue(40)
    assert d.board.objects[-1]["o"] == .4 and "o" not in d.board.objects[0]
    for make in drawpanel.templates().values():
        assert make()
