"""Items with a bare file name ("01.duf") carry the name of what they belong to."""
import json
import os

import pytest

from assetloom import bases, naming
from assetloom.db import Index
from assetloom.scanner import scan_root


@pytest.mark.parametrize("name, folder, fits, want", [
    ("01", "People/Genesis 8 Female/Clothing/Hx Shorts 3 G8/Materials", "", "Hx Shorts 3 G8 01"),
    ("Top 3", "People/Genesis 9/Clothing/Hailey Outfit/Materials", "", "Hailey Outfit Top 3"),
    ("02", "People/Genesis 9/Clothing/Hx Micro Bikini/Materials/Top", "", "Hx Micro Bikini Top 02"),
    ("Black", "Props/V/Pilot Sunglasses/Mats Iray", "", "Pilot Sunglasses Black"),
    ("Yellow", "People/Genesis 9/Clothing/Romar/Leather Jacket/MATs/Shirt", "", "Leather Jacket Shirt Yellow"),
    ("Style 02", "People/Genesis 8 Female/Clothing/RQL/Cheer Outfit/Materials/Pom-Poms", "RQL Pom Poms", "RQL Pom Poms Style 02"),
    ("Pose 07", "People/Genesis 8 Female/Poses/oomphy/Workout Pose Pack/Mirror", "", "Workout Pose Pack 07"),
    ("03", "Props/Romar/Vintage Stool/Poses/Genesis 8 Female", "", "Vintage Stool 03"),
    ("SHORTS", "People/Genesis 9/Clothing/CR8/NIGHT SHORTS", "", "NIGHT SHORTS"),
    ("Style 04", "People/Genesis 9/Accessories/Arah3D/Lucky Hat 02/Materials", "", "Lucky Hat 02 Style 04"),
    # a name that says something stays, and so does one without anything to put in front
    ("Hx Shorts 3 G8", "People/Genesis 8 Female/Clothing/Hx Shorts 3 G8", "", "Hx Shorts 3 G8"),
    ("Office Lady", "People/Genesis 9/Clothing/V/Office/Materials", "", "Office Lady"),
    ("01", "People/Genesis 2 Female/Poses", "", "01"),
])
def test_names(name, folder, fits, want):
    assert naming.full_name(name, folder.split("/"), fits) == want


def test_hx_shorts(tmp_path):
    root = tmp_path / "My DAZ 3D Library"
    d = root / "People" / "Genesis 8 Female" / "Clothing" / "Hx Shorts 3 G8"
    (d / "Materials").mkdir(parents=True)
    geo = root / "data" / "Humanxtextures" / "Hx Shorts 3 G8"
    geo.mkdir(parents=True)
    (geo / "Hx Stretch Pants.dsf").write_text("{}")
    (d / "Hx Shorts 3 G8.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {
        "nodes": [{"id": "Hx Stretch Pants", "url": "/data/Humanxtextures/Hx%20Shorts%203%20G8/Hx%20Stretch%20Pants.dsf#x",
                   "label": "Hx Shorts 3 G8", "geometries": [{"id": "g"}]}],
        "materials": [{"id": "default-1", "geometry": "#g", "groups": ["default"]}]}}))
    for n in ("01", "02"):
        (d / "Materials" / (n + ".duf")).write_text(json.dumps({"asset_info": {"type": "preset_material"},
                                                               "scene": {"materials": [{"groups": ["default"]}]}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    names = {r.name: r for r in ix.search("hx shorts")}
    assert set(names) == {"Hx Shorts 3 G8", "Hx Shorts 3 G8 01", "Hx Shorts 3 G8 02"}
    assert names["Hx Shorts 3 G8 01"].meta["own_name"] == "01"
    assert sorted(p.name for p in (d / "Materials").iterdir()) == ["01.duf", "02.duf"]      # the files stay
    assert scan_root(str(root))[0].name == ix.search("hx shorts")[0].name                    # the same every time
    # sent alone, the material brings the shorts it is for
    groups, plain = bases.plan(ix, [names["Hx Shorts 3 G8 02"]])
    assert not plain and [b.name for b in groups[0].bases] == ["Hx Shorts 3 G8"]


def _duf(path, kind, scene):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"asset_info": {"type": kind}, "scene": scene}))


def _bikini(root):
    """The folders of Hx Micro Bikini: the maker renamed the data folders after saving the materials."""
    d = root / "People" / "Genesis 9" / "Clothing" / "Hx Micro Bikini"
    for part, folder in (("Bikini", "Hx Bikini"), ("Top", "Hx Top")):
        geo = root / "data" / "Humanxtextures" / "Hx Micro Bikini" / folder
        uv = geo / "UV Sets" / "Humanxtextures" / "Base"
        uv.mkdir(parents=True)
        (uv / "default.dsf").write_text("{}")
        (geo / (part + ".dsf")).write_text("{}")
        _duf(d / (part + ".duf"), "wearable", {
            "nodes": [{"id": part, "url": "/data/Humanxtextures/Hx%%20Micro%%20Bikini/%s/%s.dsf#x" % (folder.replace(" ", "%20"), part),
                       "geometries": [{"id": "g"}]}],
            "materials": [{"geometry": "#g", "groups": ["default"]}]})
        _duf(d / "Materials" / part / "1.duf", "preset_material", {"materials": [{
            "groups": ["default"],
            "uv_set": "/data/Humanxtextures/Hx%%20Micro%%20Bikini/%s/UV%%20Sets/Humanxtextures/Base/default.dsf#default" % part}]})
    return d


def test_main_items_get_the_product_name(tmp_path):
    d = _bikini(tmp_path)
    got = {a.primary[len(str(d)) + 1:].replace("\\", "/"): a.name for a in scan_root(str(tmp_path)) if a.type == "daz"}
    assert got == {"Bikini.duf": "Hx Micro Bikini", "Top.duf": "Hx Micro Bikini Top",
                   "Materials/Bikini/1.duf": "Hx Micro Bikini 1", "Materials/Top/1.duf": "Hx Micro Bikini Top 1"}


@pytest.mark.parametrize("name, yes", [("Genesis 9", True), ("Genesis 8.1 Female", True), ("Victoria 8", True),
                                       ("Bikini", False), ("01", False), ("Pants G8", False)])
def test_figures_keep_their_name(name, yes):
    assert naming.names_a_figure(name) is yes


def test_renamed_uv_set_is_not_missing(tmp_path):
    from assetloom import missing
    d = _bikini(tmp_path)
    f = str(d / "Materials" / "Bikini" / "1.duf")
    got = missing.check_file(f, missing.Resolver([str(tmp_path)]))
    assert got["missing"] == [] and missing.renamed_files(got["needs"]) and not missing.real_groups(got["needs"])


@pytest.mark.parametrize("why", ["no base item", "other surfaces", "other maker"])
def test_really_absent_uv_set_stays_missing(tmp_path, why):
    from assetloom import missing
    d = _bikini(tmp_path)
    f = d / "Materials" / "Bikini" / "1.duf"
    if why == "no base item":
        (d / "Bikini.duf").unlink(), (d / "Top.duf").unlink()
    elif why == "other surfaces":
        f.write_text(f.read_text().replace('["default"]', '["Lace"]'))
    else:
        f.write_text(f.read_text().replace("/data/Humanxtextures", "/data/Lilflame"))
    got = missing.check_file(str(f), missing.Resolver([str(tmp_path)]))
    assert len(got["missing"]) == 1


def test_a_makers_folder_is_no_product():
    where, makers = ["People", "Genesis 9", "Clothing", "AF"], frozenset(["af"])
    assert naming.full_name("Dress", where, makers=makers, preset=False) == "Dress"
    assert naming.full_name("Dress", where, product="Club Wear", makers=makers, preset=False) == "Club Wear Dress"
    assert naming.full_name("01", where, makers=makers) == "AF 01"             # better than a bare number


def test_files_one_level_off_are_found_and_put_in_place(tmp_path):
    from assetloom import missing, placing
    lib = tmp_path / "Lib"
    deep = lib / "Other" / "Lab ported" / "My Library" / "Scenes" / "Lab"
    want = {"Scenes/Lab/textures/wall.jpg": deep / "Textures" / "wall.jpg",
            "R_Characters/Runtime/Textures/URQ/Raven.png": lib / "Runtime" / "Textures" / "URQ" / "Raven.png"}
    for p in want.values():
        p.parent.mkdir(parents=True)
        p.write_bytes(b"x")
    f = deep / "Lab.duf"
    f.write_text(json.dumps({"image_library": [{"map": [{"url": "/" + u}]} for u in [*want, "Scenes/Lab/textures/gone.jpg"]]}))
    got = missing.check_file(str(f), missing.Resolver([str(lib)]))
    found = {k: v for g in got["needs"] for k, v in (g.get("found") or {}).items()}
    assert found == {k: str(v) for k, v in want.items()} and len(got["missing"]) == 3
    pairs = placing.plan(found, [str(lib)])
    assert sorted(pairs) == sorted((str(v), str(lib / k)) for k, v in want.items())


def test_material_with_an_old_folder_name_finds_its_item(tmp_path):
    from assetloom import missing
    _bikini(tmp_path)
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(tmp_path), kind="daz"), scan_root(str(tmp_path)))
    for part, base in (("Bikini", "Hx Micro Bikini"), ("Top", "Hx Micro Bikini Top")):
        row = next(r for r in ix.search() if r.dir.replace("\\", "/").endswith("Materials/" + part))
        g = bases.plan(ix, [row], missing.Resolver([str(tmp_path)]))[0][0]
        assert g.status == "ready" and [b.name for b in g.bases] == [base]


def _lynna(root):
    """WF Lynna Hair: presets three folders below the main one, each with its small preview."""
    top = root / "People" / "Genesis 8 Female" / "Hair" / "WF Lynna Hair"
    d = top / "Materials 3Delight" / "Wolfie" / "T-Lynna"
    d.mkdir(parents=True)
    (root / "data" / "WindField").mkdir(parents=True)
    f = d / "004-T-Lynna-Hair.duf"
    f.write_text(json.dumps({"asset_info": {"type": "preset_material"}, "image_library": [{"map": [
        {"url": "/Runtime/Textures/Wolfie/Lynna/T-Lynna/004-T-Lynna-Hair.jpg"},
        {"url": "/Runtime/Textures/Wolfie/Lynna/T-Lynna/004-T-Lynna-Hair.png"}]}]}))
    (d / "004-T-Lynna-Hair.png").write_bytes(b"preview")
    (d / "!!Info.duf").write_text("")
    (d / "!!Info.png").write_bytes(b"note")
    return top, f


def test_the_whole_main_folder_is_searched(tmp_path):
    from assetloom import missing, placing
    top, f = _lynna(tmp_path)

    def found():
        got = missing.check_file(str(f), missing.Resolver([str(tmp_path)]))
        assert len(got["missing"]) == 2
        return {k: v for g in got["needs"] for k, v in (g.get("found") or {}).items()}
    assert found() == {}                         # a preview is not the texture
    jpg = "Runtime/Textures/Wolfie/Lynna/T-Lynna/004-T-Lynna-Hair.jpg"
    here = top / "Presets" / "More" / "Pictures" / "004 T Lynna Hair.jpg"
    here.parent.mkdir(parents=True)
    here.write_bytes(b"")
    assert found() == {}                         # nor is an empty file
    here.write_bytes(b"texture")
    (here.parent / "other.jpg").write_bytes(b"x")
    assert found() == {jpg: str(here)}
    assert placing.plan(found(), [str(tmp_path)]) == [(str(here), str(tmp_path / jpg))]
    assert placing.library_of(jpg, str(here), [str(tmp_path)]) == (str(tmp_path), str(here.parent))
    two = top / "Old" / here.name
    two.parent.mkdir()
    two.write_bytes(b"another")
    assert found() == {}                         # two of that name: nobody knows which


def test_a_texture_folder_that_its_maker_renamed(tmp_path):
    from assetloom import missing, placing
    tex = tmp_path / "Runtime" / "Textures" / "After Choices"
    for d in ("AC Upside Down Tears for G8F_G9", "AC Lactation", "AC Happy Tears"):
        (tex / d).mkdir(parents=True)
        (tex / d / "diffuse.png").write_bytes(b"x")
    f = tmp_path / "People" / "Genesis 9" / "After Choices" / "AC Upside Down Tears" / "Materials" / "01_RedEye.duf"
    f.parent.mkdir(parents=True)
    want = "Runtime/Textures/After Choices/AC Tears/diffuse.png"
    f.write_text(json.dumps({"image_library": [{"map": [{"url": "/" + want.replace(" ", "%20")}]}]}))

    def found():
        got = missing.check_file(str(f), missing.Resolver([str(tmp_path)]))
        assert got["missing"] == [want]
        return got["needs"][0].get("found") or {}
    here = tex / "AC Upside Down Tears for G8F_G9" / "diffuse.png"
    assert found() == {want: str(here)}
    assert placing.library_of(want, str(here), [str(tmp_path)]) == (str(tmp_path), str(tmp_path))
    assert placing.plan(found(), [str(tmp_path)]) == [(str(here), str(tmp_path / want))]
    # the same library under a second path is no second product
    got = missing.check_file(str(f), missing.Resolver([str(tmp_path), str(tmp_path) + "/"]))
    assert got["needs"][0].get("found") == {want: str(here)}
    (tex / "AC Upside Down Tears HD").mkdir()
    (tex / "AC Upside Down Tears HD" / "diffuse.png").write_bytes(b"y")
    assert found() == {}                         # two folders fit: nobody knows which
    here.unlink()
    (tex / "AC Upside Down Tears HD" / "diffuse.png").unlink()
    assert found() == {}                         # "AC Happy Tears" is another product


def test_a_data_folder_that_its_maker_renamed(tmp_path):
    from assetloom import missing, placing
    data, uv = tmp_path / "data" / "fabiana" / "Artissane", "UV Sets/fabiana/Base/default.dsf"
    for d in ("ZERO-PendantComplete1", "ZERO-PendantMini1", "Belt G8", "Skirt(G8.1F)", "Skirt Long(G8F)"):
        (data / d / uv).parent.mkdir(parents=True)
        (data / d / uv).write_bytes(b"{}")
    f = tmp_path / "People" / "Genesis 8 Female" / "Fabiana" / "Skirt(G8.1F)" / "Metal" / "01.duf"
    f.parent.mkdir(parents=True)
    f.write_text("{}")

    def found(name, item=f):
        rel = "data/fabiana/Artissane/%s/%s" % (name, uv)
        got = missing.Resolver([str(tmp_path)]).renamed(rel, str(item))
        assert not got or placing.plan({rel: got}, [str(tmp_path)]) == [(got, str(tmp_path / rel))]
        return got and os.path.relpath(got, data).split(os.sep)[0]
    assert found("ZERO-PendantComplete") == "ZERO-PendantComplete1"
    assert found("ZERO-Pendant") == found("ZERO-PendantComplete2") == ""
    assert found("Skirt(G8F)") == "Skirt(G8.1F)"     # the item's own folder has the new name
    assert found("Belt G3") == ""                    # a belt for another figure is another mesh
    assert found("ZERO-PendantComplete", tmp_path / "People" / "Other" / "01.duf") == ""
    (data / "P\ue08fndant" / uv).parent.mkdir(parents=True)
    (data / "P\ue08fndant" / uv).write_bytes(b"{}")
    assert found("P\u00e9ndant") == "P\ue08fndant"     # a letter that broke while unpacking


def test_empty_label_files_are_no_items(tmp_path):
    _lynna(tmp_path)
    assert [a.primary.rsplit("Lynna", 1)[-1] for a in scan_root(str(tmp_path))] == ["-Hair.duf"]


def test_the_whole_branch_of_the_maker_is_searched(tmp_path):
    from assetloom import missing, placing
    tex, data = tmp_path / "Runtime" / "Textures" / "Kaos", tmp_path / "data" / "Kaos"
    people = tmp_path / "People" / "Genesis 9" / "Clothing"

    def put(p, b=b"x"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
        return str(p)
    item = put(people / "Kaos" / "Overalls" / "Mats" / "01.duf")

    def found(rel):
        got = missing.Resolver([str(tmp_path)]).by_maker(rel, item)
        assert not got or placing.plan({rel: got}, [str(tmp_path)]) == [(got, str(tmp_path / rel))]
        return got
    mesh = put(data / "Fantasy" / "Hook" / "hookon_9726.dsf")
    assert found("data/Kaos/Old Hook/Hook/hookon_9726.dsf") == mesh
    bra = put(tex / "Overalls" / "Bra.jpg")
    assert found("Runtime/Textures/Kaos/JKShirt/Bra.jpg") == bra             # in the item's own product
    put(tex / "Dress" / "Bottoms_diff01.jpg")
    put(tex / "Overalls" / "Pants01.jpg")
    assert found("Runtime/Textures/Kaos/String/Bottoms_diff01.jpg") == ""    # every product has one
    assert found("Runtime/Textures/Kaos/Diverse/Pants01.jpg") == ""
    put(tex / "Shoes" / "clean" / "kaosheel.jpg")
    assert found("Runtime/Textures/Kaos/Shoes/dirt/kaosheel.jpg") == ""      # another look of the same shoes
    up = put(tex / "Shoes" / "kaoslace_x.jpg")
    assert found("Runtime/Textures/Kaos/Shoes/dirt/kaoslace_x.jpg") == up    # one folder higher
    wrong = put(people / "Kaos" / "Overalls" / "Textures" / "kaosdenim.jpg")
    put(people / "Kaos" / "Overalls" / "kaospreview.duf")
    put(people / "Kaos" / "Overalls" / "kaospreview.png")
    assert found("Runtime/Textures/Kaos/JKShirt/kaosdenim.jpg") == wrong     # unpacked below People
    assert found("Runtime/Textures/Kaos/JKShirt/kaospreview.png") == ""
    put(tex / "Other" / "kaosdenim.jpg", b"y")
    assert found("Runtime/Textures/Kaos/JKShirt/kaosdenim.jpg") == wrong     # the own product goes first
    put(data / "Other" / "Hook" / "hookon_9726.dsf", b"other")
    assert found("data/Kaos/Old Hook/Hook/hookon_9726.dsf") == ""            # two different ones: nobody knows which
    prop = put(tmp_path / "Props" / "Kaos" / "Lamp" / "kaoslamp.jpg", b"prop")
    assert found("Runtime/Textures/Kaos/Lights/kaoslamp.jpg") == prop        # Props and the rest are searched too
    first = put(tex / "Lamp" / "kaoslamp.jpg", b"texture")
    assert found("Runtime/Textures/Kaos/Lights/kaoslamp.jpg") == first       # but after data, People and Runtime


def test_a_numbered_copy_in_a_scene_is_not_missing(tmp_path):
    """"Plate01 (2)" is the second Plate01 in the maker's scene."""
    from assetloom import missing
    root = tmp_path / "lib"
    uv = root / "data" / "Polish" / "Jet" / "Plate01" / "UV Sets" / "Polish" / "Base"
    uv.mkdir(parents=True)
    (uv / "default.dsf").write_text("{}")
    res = missing.Resolver([str(root)])
    asked = "data/Polish/Jet/Plate01 (2)/UV Sets/Polish/Base/default.dsf"
    assert res.original(asked) == str(uv / "default.dsf")
    assert res.original(asked.replace("Plate01", "Plate02")) == "" == res.original(asked.replace(" (2)", ""))
    assert res.original("Runtime/Textures/Polish/Wood (2).jpg") == ""
    item = root / "Props" / "Polish" / "Mat.duf"
    item.parent.mkdir(parents=True)
    item.write_text(json.dumps({"scene": {"materials": [{"uv_set": "/" + asked.replace(" ", "%20") + "#default"}]}}))
    got = missing.check_file(str(item), res)
    assert got["needs"][0]["found"] == {asked: str(uv / "default.dsf")}
    from assetloom import placing
    (pair,) = placing.plan(got["needs"][0]["found"], [str(root)])
    assert pair[1] == os.path.join(str(root), *asked.split("/"))


def test_a_shelf_says_nothing_about_the_product(tmp_path):
    """A character someone saved right in "Characters" is not part of the product that has an item there too."""
    from types import SimpleNamespace as NS
    from assetloom import dazmeta
    root = str(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "People").mkdir()
    def item(rel, **meta):
        p = os.path.join(root, *rel.split("/"))
        return NS(type="daz", primary=p, dir=os.path.dirname(p), meta=meta)
    real = {"product": "Agrippina HD", "sku": "64079", "store": "DAZ 3D"}
    items = [item("People/Genesis 8 Female/Characters/Agrippina.duf", **real),
             item("People/Genesis 8 Female/Characters/TX Garance.duf"),
             item("People/Genesis 8 Female/Clothing/V/Coat/Coat.duf", product="Coat", sku="5"),
             item("People/Genesis 8 Female/Clothing/V/Coat/My Coat.duf"),
             item("People/Genesis 8 Female/Clothing/V/Coat/Materials/Red.duf")]
    dazmeta.infer_folder_products(items, root)
    assert [i.meta.get("sku") for i in items] == ["64079", None, "5", "5", "5"]
    assert items[1].meta.get("product") is None


def test_where_an_item_was_made_from_is_not_needed(tmp_path):
    """DAZ Studio notes the Poser file an item was converted from. It loads the .dsf only."""
    from assetloom import missing
    f = tmp_path / "Stand.duf"
    f.write_text(json.dumps({"scene": {"nodes": [{"geometries": [{
        "url": "/data/DAZ%203D/Chasm/stand.dsf#stand",
        "legacy_source_info": {"location": "/Runtime/Geometries/RHS/stand.obj"},
        "extra": [{"source_file": "/Runtime/Geometries/RHS/stand.obj"}, {"source_file": "/runtime/libraries/props/Stand.pp2"}]}]}],
        "modifiers": [{"presentation": {"icon_large": "/data/DAZ 3D/Morphs/smile.png"}}],
        "materials": [{"image": "/Runtime/Textures/RHS/smile.png"}]}}, indent=1))
    assert missing.references(str(f)) == ["data/DAZ 3D/Chasm/stand.dsf", "Runtime/Textures/RHS/smile.png"]


def _own_mesh(node, surfaces, **more):
    return dict({"nodes": [{"id": node + "-1", "url": "#" + node.replace(" ", "%20"), "geometries": [{"id": "g-1", "url": "#g"}]}],
                 "materials": [{"geometry": "#g-1", "groups": [s]} for s in surfaces]}, **more)


def test_items_with_their_mesh_in_the_file(tmp_path, monkeypatch):
    """Bandages, blood and some hair have no file in data/: the mesh is in the .duf."""
    from assetloom import dazfile
    root = tmp_path / "lib"
    p = root / "People" / "Genesis 8 Female"
    band = p / "Accessories" / "V" / "Bandages"
    for n in ("01", "02"):
        _duf(band / "Legs" / ("BA Bandage %s Legs.duf" % n), "wearable", _own_mesh("Bandage %s Legs" % n, ["Legs", "Torso"]))
    _duf(band / "Legs" / "Materials" / "BA Bandage 02 Legs Bloody.duf", "preset_material", {"materials": [{"groups": ["Legs"]}]})
    _duf(p / "Characters" / "V" / "Ada" / "Ada Blood.duf", "wearable", _own_mesh("Ada Blood", ["Legs", "Torso"]))
    _duf(p / "Characters" / "V" / "Ada" / "Materials" / "Ada Skin.duf", "preset_material", {"materials": [{"groups": ["Legs"]}]})
    _duf(p / "Clothing" / "V" / "Thing" / "Thing.duf", "wearable", _own_mesh("Geometry Shell 1", ["A"]))
    assert bases.read_loader(str(p / "Clothing" / "V" / "Thing" / "Thing.duf")) == []       # the name says nothing
    (got,) = bases.read_loader(str(band / "Legs" / "BA Bandage 01 Legs.duf"))
    assert (got["dir"], got["surfaces"]) == ("#ba bandage 01 legs.duf#bandage 01 legs", ["Legs", "Torso"])
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    rows = {os.path.basename(r.primary_path): r for r in ix.search("")}

    def base(name):
        groups, _plain = bases.plan(ix, [rows[name]])
        return [os.path.basename(b.primary_path) for b in groups[0].bases], groups[0]
    names, g = base("BA Bandage 02 Legs Bloody.duf")
    assert names == ["BA Bandage 02 Legs.duf"] and g.dirs == [] and g.nodes == ["Bandage 02 Legs"]
    assert base("Ada Skin.duf")[0] == []                 # a skin is not for the blood of the same character
    # a big file: only what it puts in the scene is read
    big = p / "Clothing" / "V" / "Big" / "Big.duf"
    big.parent.mkdir(parents=True)
    big.write_text(json.dumps({"asset_info": {"type": "wearable"}, "geometry_library": [{"id": "g", "v": list(range(3000))}],
                               "scene": _own_mesh("Big Dress", ["Cloth"])}, indent="\t"))
    monkeypatch.setattr(dazfile, "MAX_DUF_BYTES", 1000)
    assert [i["node"] for i in bases.read_loader(str(big))] == ["Big Dress"]
    assert bases.read_loader(str(big), big=False) == []
    big.write_text(big.read_text().replace('"asset_info": {\n\t\t"type": "wearable"', '"asset_info": {\n\t\t"type": "preset_pose"'))
    assert bases.read_loader(str(big)) == []


def test_the_shell_over_a_dress(tmp_path):
    root = tmp_path / "lib"
    d = root / "People" / "Genesis 9" / "Clothing" / "V" / "Gyp Dress"
    _duf(d / "GD Dress.duf", "wearable", {"nodes": [{"id": "dress", "url": "/data/V/Gyp/dress/dress.dsf#dress", "geometries": [{"id": "g"}]}],
                                          "materials": [{"geometry": "#g", "groups": ["Top"]}]})
    _duf(d / "GD Geoshell.duf", "wearable", _own_mesh("dress_Shell", ["Top"]))
    for n in ("Colors/GD Blue.duf", "Geoshell Materials/GD Blue.duf"):
        _duf(d / n, "preset_material", {"materials": [{"groups": ["Top"]}]})
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.item_id', '/V/Shell') WHERE primary_path LIKE '%GD Geoshell.duf'")
    ix.conn.execute("UPDATE assets SET meta = json_set(meta, '$.fits_item', '/V/Shell') WHERE primary_path LIKE '%GD Blue.duf'")
    ix._json_cache.clear()
    got = {os.path.basename(os.path.dirname(r.primary_path)): os.path.basename(bases.plan(ix, [r])[0][0].bases[0].primary_path)
           for r in ix.search("") if r.primary_path.endswith("GD Blue.duf")}
    assert got == {"Colors": "GD Dress.duf", "Geoshell Materials": "GD Geoshell.duf"}


def test_items_that_looked_empty_are_read_again(tmp_path):
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.conn.executescript("CREATE TABLE daz_loads (asset_id TEXT PRIMARY KEY, mtime REAL NOT NULL, items TEXT NOT NULL, seen REAL);"
                          "INSERT INTO daz_loads VALUES ('a', 1, '[]', 1), ('b', 1, '[{}]', 1);")

    def left():
        return [r[0] for r in ix.conn.execute("SELECT asset_id FROM daz_loads ORDER BY 1")]
    bases.ensure_tables(ix)
    assert left() == ["b"]
    bases.store_loads(ix, [("c", [], 1)])           # empty for this version too: read once
    ix._loads_rev = None
    bases.ensure_tables(ix)
    assert left() == ["b", "c"]
    ix.conn.execute("UPDATE daz_loads SET rev = 1")
    ix._loads_rev = None
    bases.ensure_tables(ix)
    assert left() == ["b"]


def test_a_shell_is_called_by_its_label(tmp_path):
    def shell(label):
        scene = _own_mesh("Geometry Shell 1", ["Legs"])
        scene["nodes"][0]["label"] = label
        return scene
    root = tmp_path / "lib"
    band = root / "People" / "Genesis 8 Female" / "Accessories" / "V" / "Bandages" / "Legs"
    for n in ("01", "02"):
        _duf(band / ("BA Bandage %s Legs.duf" % n), "wearable", shell("Bandage %s Legs" % n))
        _duf(band / "Location" / ("BA " + n) / ("BA Bandage %s Legs L 05.duf" % n), "preset_material", {"materials": [{"groups": ["Legs"]}]})
    _duf(root / "x.duf", "wearable", shell("Geometry Shell (2)"))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    for n in ("01", "02"):
        r = next(r for r in ix.search("") if r.primary_path.endswith("Bandage %s Legs L 05.duf" % n))
        (g,), _plain = bases.plan(ix, [r])
        assert [os.path.basename(b.primary_path) for b in g.bases] == ["BA Bandage %s Legs.duf" % n] and g.nodes == ["Bandage %s Legs" % n]
    assert bases.read_loader(str(root / "x.duf")) == []
