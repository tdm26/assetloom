import json
import os
import zipfile

from assetloom import online
from assetloom.scanner import scan_root

ACG = {"numberOfResults": 2062, "foundAssets": [{
    "assetId": "Facade021A", "displayName": "Facade 021 A", "displayCategory": "Facade",
    "tags": ["facade", "glass"], "shortLink": "https://ambientcg.com/a/Facade021A",
    "downloadFolders": {"default": {"title": "default", "downloadFiletypeCategories": {"zip": {
        "title": "zip", "downloads": [
            {"fullDownloadPath": "https://ambientcg.com/get?file=Facade021A_2K-JPG.zip",
             "downloadLink": "https://ambientcg.com/get?file=Facade021A_2K-JPG.zip",
             "fileName": "Facade021A_2K-JPG.zip", "size": 14113149, "filetype": "zip",
             "attribute": "2K-JPG", "zipContent": []},
            {"fullDownloadPath": "https://ambientcg.com/get?file=Facade021A_1K-JPG.zip",
             "downloadLink": "https://ambientcg.com/get?file=Facade021A_1K-JPG.zip",
             "fileName": "Facade021A_1K-JPG.zip", "size": 5683438, "filetype": "zip",
             "attribute": "1K-JPG", "zipContent": []}]}}}},
    "previewImage": {"64-PNG": "https://x/64.png", "256-PNG": "https://x/256.png"}}]}

PH_ASSETS = {"rock_wall_08": {"name": "Rock Wall 08", "type": 1, "categories": ["wall", "rock"],
                              "tags": ["stone"], "max_resolution": [16384, 16384],
                              "download_count": 46673,
                              "thumbnail_url": "https://cdn.polyhaven.com/asset_img/thumbs/rock_wall_08.png?width=256"},
             "brick_floor": {"name": "Brick Floor", "type": 1, "categories": ["floor"], "tags": [],
                             "max_resolution": [4096, 4096], "download_count": 10}}


def f(url):
    return {"size": 1, "url": url, "md5": "x"}


PH_FILES = {
    "Diffuse": {"2k": {"jpg": f("https://dl/rock_wall_08_diff_2k.jpg"), "png": f("p")}},
    "nor_gl": {"2k": {"jpg": f("https://dl/rock_wall_08_nor_gl_2k.jpg")}},
    "nor_dx": {"2k": {"jpg": f("https://dl/rock_wall_08_nor_dx_2k.jpg")}},
    "Rough": {"2k": {"jpg": f("https://dl/rock_wall_08_rough_2k.jpg")}},
    "Displacement": {"2k": {"png": f("https://dl/rock_wall_08_disp_2k.png")}},
    "gltf": {"2k": {"gltf": {"url": "https://dl/rock_wall_08_2k.gltf", "size": 1, "md5": "x",
                             "include": {"textures/a.jpg": f("https://dl/a.jpg")}}}},
}


def test_ambientcg_parse():
    a = online.AmbientCG().parse_assets(ACG, "material")[0]
    assert a.id == "Facade021A" and a.name == "Facade 021 A"
    assert a.resolutions == ["1K-JPG", "2K-JPG"]
    assert a.thumb_url == "https://x/256.png"


def test_polyhaven_parse_and_plan():
    ph = online.PolyHaven()
    items = ph.parse_assets(PH_ASSETS, "material", "rock")
    assert [i.id for i in items] == ["rock_wall_08"]
    assert "16k" in items[0].resolutions
    assert [i.id for i in ph.parse_assets(PH_ASSETS, "material")] == ["rock_wall_08", "brick_floor"]
    plan = dict((rel, url) for url, rel in ph.plan_files(PH_FILES, items[0], "2k"))
    assert set(plan) == {"rock_wall_08_diff_2k.jpg", "rock_wall_08_nor_gl_2k.jpg",
                         "rock_wall_08_rough_2k.jpg", "rock_wall_08_disp_2k.png"}
    model = online.OnlineAsset("polyhaven", "rock_wall_08", "x", "model")
    mplan = [rel for _, rel in ph.plan_files(PH_FILES, model, "2k")]
    assert mplan == ["rock_wall_08_2k.gltf", "textures/a.jpg"]


def test_ambientcg_download_extracts_and_scans(tmp_path, monkeypatch):
    src = tmp_path / "zipsrc.zip"
    with zipfile.ZipFile(src, "w") as z:
        for m in ("Color", "NormalDX", "NormalGL", "Roughness", "Displacement"):
            z.writestr("Facade021A_1K-JPG_%s.jpg" % m, b"jpg")
        z.writestr("../evil.txt", b"x")

    def fake_download(url, dest, progress=None, cancelled=None):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(src, "rb") as a, open(dest, "wb") as b:
            b.write(a.read())
        return dest
    monkeypatch.setattr(online, "download_file", fake_download)
    acg = online.AmbientCG()
    a = acg.parse_assets(ACG, "material")[0]
    folder = acg.download(a, "1K-JPG", str(tmp_path / "dl"))
    assert os.path.exists(os.path.join(folder, "assetloom-source.json"))
    assert not os.path.exists(tmp_path / "dl" / "ambientCG" / "evil.txt")
    mats = [x for x in scan_root(str(tmp_path / "dl")) if x.type == "material"]
    assert len(mats) == 1
    assert mats[0].maps["normal"].endswith("NormalGL.jpg")
    assert set(mats[0].maps) == {"basecolor", "normal", "roughness", "height"}
    info = json.load(open(os.path.join(folder, "assetloom-source.json")))
    assert info["license"] == "CC0" and info["source"] == "ambientcg"
