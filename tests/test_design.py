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
    assert design.item_of(p) == w.item_path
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
    monkeypatch.setattr(w, "send_rows", lambda rows, host: sent.append((rows[0].name, host)))
    d.save(True)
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
