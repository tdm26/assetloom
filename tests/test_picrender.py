import os
from PIL import Image
from assetloom import config, picfix, picrender
from assetloom.db import Index
from assetloom.scanner import scan_root
import pytest


@pytest.fixture
def lib(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(config, "HOME", str(home))
    monkeypatch.setattr(config, "THUMB_DIR", str(home / "thumbs"))
    daz = tmp_path / "DAZ"
    (daz / "data").mkdir(parents=True)
    props = daz / "Props" / "Kit"
    props.mkdir(parents=True)
    for n in ("Chair", "Lamp"):
        (props / (n + ".duf")).write_text('{"asset_info":{"type":"prop"}}')
        Image.new("RGB", (91, 91), (120, 80, 40)).save(props / (n + ".png"))
    poses = daz / "People" / "Genesis 9" / "Poses"
    poses.mkdir(parents=True)
    (poses / "Sit.duf").write_text('{"asset_info":{"type":"preset_pose"}}')
    idx = Index(str(home / "library.sqlite"))
    idx.replace_library_assets(idx.add_library(str(daz), kind="daz"), scan_root(str(daz)))
    return idx, {r.name: r for r in idx.search(types=["daz"])}, daz


def fake_daz(pictures):
    """Stands in for DAZ Studio: 'renders' each item as the given picture."""
    def run(items, daz_exe, resource_dir, cancelled=None, on_item=None):
        got = {}
        for it in items:
            pictures(it).save(it["out"])
            got[it["id"]] = {"id": it["id"], "ok": True, "out": it["out"], "message": "Loaded " + it["id"]}
            on_item(it["id"], got[it["id"]])
        return got
    return run


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_pose_cant_be_rendered_and_a_prop_can(lib):
    idx, rows, daz = lib
    it, why = picrender.job_item(idx, rows["Sit"], "x.png", 4096)
    assert it is None and "pose" in why
    it, why = picrender.job_item(idx, rows["Chair"], "x.png", 4096)
    assert why == "" and it["size"] == 4096 and it["asset"]["primary"].endswith("Chair.duf")
    assert it["figure"] == "" and not it["portrait"] and it["seconds"] == picrender.SECONDS[4096]
    assert picrender.content_dirs([it])[0].replace("\\", "/") == str(daz).replace("\\", "/")


def test_rendered_pictures_are_kept_at_their_size_and_the_library_is_untouched(lib):
    idx, rows, daz = lib
    before = files(daz)
    picfix.flag(idx, [rows["Chair"], rows["Lamp"], rows["Sit"]], "render", "2048")
    seen = []

    def picture(it):
        im = Image.new("RGBA", (it["size"], it["size"]), (0, 0, 0, 0))
        if it["id"] == rows["Chair"].id:
            im.paste((200, 30, 30, 255), (500, 500, 1500, 1500))
        return im                                  # the lamp comes out empty

    ok, bad = picfix.run_queue(idx, "", "", daz_exe="DAZStudio.exe", renderer=fake_daz(picture),
                               on_done=lambda *a: seen.append(a))
    assert (ok, bad) == (1, 2)
    assert Image.open(picfix.fixed_path(rows["Chair"].id)).size == (2048, 2048)
    assert "Rendered again in DAZ Studio, 2048 x 2048" in picfix.info(idx, rows["Chair"].id)["note"]
    assert "empty picture" in picfix.info(idx, rows["Lamp"].id)["note"]
    assert "pose" in picfix.info(idx, rows["Sit"].id)["note"]
    assert not os.listdir(os.path.join(picfix.fixed_dir(), "render"))      # no leftovers
    assert files(daz) == before
    picfix.restore(idx, [rows["Chair"].id])
    assert not os.path.exists(picfix.fixed_path(rows["Chair"].id))


def test_without_daz_studio_it_says_so(lib):
    idx, rows, _ = lib
    picfix.flag(idx, [rows["Chair"]], "render", "1024")
    assert picfix.run_queue(idx, "", "", daz_exe="", renderer=fake_daz(None)) == (0, 1)
    assert "DAZ Studio was not found" in picfix.info(idx, rows["Chair"].id)["note"]


def test_the_render_script_is_built_with_the_core(tmp_path):
    from assetloom import services
    root = os.path.join(os.path.dirname(__file__), "..")
    out = services.build_daz_scripts(os.path.join(root, "hosts", "daz"), str(tmp_path), home=str(tmp_path))
    text = open([p for p in out if p.endswith("Render Picture.dsa")][0], encoding="utf-8").read()
    assert "function alLoadSet" in text and "%%" not in text.split("ASSETLOOM_HOME")[0]
    assert "addContentDirectory" in text and "DzImageRenderHandler" in text
