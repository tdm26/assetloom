"""v0.3: resolution sets, loose images, tiling, related assets, drag files, folder paste,
model previews."""
import json
import os

import numpy as np
from PIL import Image

from assetloom import bridge, fileops, model_preview, thumbs
from assetloom.db import Index
from assetloom.scanner import scan_root


def _img(path, color=(120, 60, 40), size=32, mode="RGB"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new(mode, (size, size), color if mode == "RGB" else 128).save(path)


def _library(tmp_path):
    root = tmp_path / "lib"
    for res, sz in (("1K", 16), ("2K", 32), ("4K", 64)):
        _img(str(root / "Bricks" / f"Bricks_{res}_Color.jpg"), size=sz)
        _img(str(root / "Bricks" / f"Bricks_{res}_NormalGL.png"), (128, 128, 255), sz)
        _img(str(root / "Bricks" / f"Bricks_{res}_Roughness.jpg"), size=sz, mode="L")
    _img(str(root / "Decals" / "graffiti_tag.png"))
    _img(str(root / "Decals" / "lonely_roughness.jpg"), mode="L")
    return str(root)


def test_resolution_sets_and_images(tmp_path):
    root = _library(tmp_path)
    assets = {a.name: a for a in scan_root(root)}
    b = assets["Bricks"]
    assert b.type == "material"
    assert b.resolution == "1K, 2K, 4K"
    assert sorted(b.meta["res_maps"]) == ["1K", "2K", "4K"]
    assert b.maps["basecolor"].endswith("Bricks_2K_Color.jpg")      # 2K is the default set
    assert b.meta["res_maps"]["4K"]["normal"].endswith("Bricks_4K_NormalGL.png")
    assert len(b.files) == 9
    assert assets["Graffiti Tag"].type == "image"
    assert assets["Lonely Roughness"].type == "image"
    assert assets["Lonely Roughness"].subtype == "roughness"


def test_res_search_tiling_related(tmp_path):
    root = _library(tmp_path)
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(root)
    idx.replace_library_assets(lib, scan_root(root))
    assert [r.name for r in idx.search("res:4k")] == ["Bricks"]
    assert [r.name for r in idx.search("type:image", sort="name")] == ["Graffiti Tag",
                                                                         "Lonely Roughness"]
    b = idx.search("bricks")[0]
    idx.set_tileable(b.id, True)
    assert [r.name for r in idx.search(tileable=True)] == ["Bricks"]
    assert [r.name for r in idx.search("is:tileable")] == ["Bricks"]
    assert "Bricks" not in [r.name for r in idx.search(tileable=False)]
    counts = idx.dir_counts(lib)
    assert counts[os.path.join(root, "Decals")] == 2
    g = idx.search("graffiti")[0]
    assert [r.name for r in idx.related(g)] == []        # unrelated neighbours stay out
    asked = []
    idx.conn.set_trace_callback(asked.append)
    idx.related(g)
    idx.conn.set_trace_callback(None)
    for q in asked:                                      # never the whole table: 4 s with 284,000 items
        assert not [p[3] for p in idx.conn.execute("EXPLAIN QUERY PLAN " + q) if p[3].startswith("SCAN a")], q


def test_tileable_heuristic(tmp_path):
    flat = tmp_path / "flat.png"
    Image.new("RGB", (64, 64), (90, 90, 90)).save(flat)
    grad = tmp_path / "grad.png"
    Image.fromarray(np.tile(np.linspace(0, 255, 128), (128, 1)).astype(np.uint8)).save(grad)
    assert thumbs.is_tileable(str(flat)) is True
    assert thumbs.is_tileable(str(grad)) is False
    assert thumbs.is_tileable(str(tmp_path / "missing.png")) is None


def test_drag_file(tmp_path):
    root = _library(tmp_path)
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(root)
    idx.replace_library_assets(lib, scan_root(root))
    b = idx.search("bricks")[0]
    p = bridge.drag_file(b, "4K", drag_dir=str(tmp_path / "drag"))
    assert p.endswith("Bricks.alasset")
    data = json.load(open(p))
    assert data["resolution"] == "4K"
    assert sorted(data["asset"]["res_maps"]) == ["1K", "2K", "4K"]


def test_paste_folder(tmp_path):
    src = tmp_path / "a" / "Stuff"
    src.mkdir(parents=True)
    (src / "x.txt").write_text("hi")
    dest = tmp_path / "b"
    dest.mkdir()
    out = fileops.paste_folder(str(src), str(dest))
    assert os.path.isfile(os.path.join(out, "x.txt")) and src.exists()
    out2 = fileops.paste_folder(str(src), str(dest))
    assert out2.endswith("Stuff (2)")
    moved = fileops.paste_folder(str(src), str(tmp_path / "b" / "Stuff"), cut=True)
    assert not src.exists() and os.path.isfile(os.path.join(moved, "x.txt"))
    try:
        fileops.paste_folder(moved, os.path.join(moved))
        raise AssertionError("pasting into itself must fail")
    except fileops.FileOpError:
        pass


def test_model_preview(tmp_path):
    import trimesh
    p = str(tmp_path / "box.glb")
    trimesh.creation.box((1, 2, 1)).export(p)
    im = model_preview.render(p, 128)
    assert im.size == (128, 128)
    arr = np.asarray(im)
    assert (arr.reshape(-1, 3).max(axis=1) > 120).sum() > 500     # the box is drawn


def test_works_with_filter_and_daz_index(tmp_path):
    import json as _json
    from assetloom import services
    root = tmp_path / "lib"
    (root / "m").mkdir(parents=True)
    (root / "m" / "Chair.glb").write_bytes(b"x")          # Blender only
    (root / "m2").mkdir()
    (root / "m2" / "Table.obj").write_text("v 0 0 0\n")  # both
    (root / "People").mkdir()
    (root / "People" / "Hero.duf").write_text("{}")        # DAZ only
    _img(str(root / "Bricks" / "Bricks_2K_Color.jpg"))
    _img(str(root / "Bricks" / "Bricks_2K_Normal.png"), (128, 128, 255))
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(str(root))
    idx.replace_library_assets(lib, scan_root(str(root)))
    names = lambda **k: sorted(r.name for r in idx.search(**k))   # noqa: E731
    assert names(works_with="blender") == ["Bricks", "Chair", "Table"]
    assert names(works_with="daz") == ["Bricks", "Hero", "Table"]
    assert names(works_with="blender_only") == ["Chair"]
    assert names(works_with="daz_only") == ["Hero"]
    assert sorted(r.name for r in idx.search("for:daz-only")) == ["Hero"]
    p = services.export_daz_index(idx, str(tmp_path / "daz_index.json"), str(tmp_path / "th"))
    data = services.read_daz_index(p)
    assert data["version"] == 4 and "assets" not in _json.load(open(p))      # compact rows on disk
    assert sorted(a["name"] for a in data["assets"]) == ["Bricks", "Hero", "Table"]
    by = {a["name"]: a for a in data["assets"]}
    assert by["Hero"]["primary"].endswith("/People/Hero.duf") and by["Hero"]["type"] == "daz"
    assert by["Bricks"]["maps"]["basecolor"].endswith("Bricks_2K_Color.jpg")
    assert by["Table"]["files"][0].endswith("Table.obj")
    assert data["libraries"] == ["lib"]


def test_build_daz_scripts(tmp_path):
    from assetloom import services
    src = os.path.join(os.path.dirname(__file__), "..", "hosts", "daz")
    files = services.build_daz_scripts(src, str(tmp_path / "Scripts" / "AssetLoom"),
                                       home="C:/Users/me/.assetloom")
    names = sorted(os.path.basename(f) for f in files)
    assert names == ["AssetLoom Browser.dsa", "AssetLoom Compatibility Probe.dsa", "AssetLoom Import Queue.dsa",
                     "AssetLoom Listener (stay running).dsa", "AssetLoom Listener.dsa", "AssetLoom Render Picture.dsa",
                     "AssetLoom Self-Test.dsa",
                     "AssetLoom Send to Blender.dsa"]
    for f in files:
        text = open(f, encoding="utf-8").read()
        assert "%%ASSETLOOM_CORE%%" not in text and "function alApply(" in text
        assert 'var ASSETLOOM_HOME = "C:/Users/me/.assetloom";' in text
        assert os.path.exists(os.path.splitext(f)[0] + ".png")
