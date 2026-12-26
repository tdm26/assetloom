import pytest
import gzip, json, os
from assetloom import missing, placing
from assetloom.db import Index
from assetloom.scanner import scan_root

DUF = {
    "asset_info": {"id": "/People/Genesis%208%20Female/Clothing/V/MAT/01-Club%20Wear%20Panty.duf",
                   "type": "preset_material"},
    "image_library": [{"map": [{"url": "/Runtime/Textures/V/ISClubWear/panty_01.jpg"}]}],
    "scene": {"animations": [{"url": "name://@selection#materials:?uv_set",
                              "keys": [[0, "/data/AF/Club%20Wear/Club%20Wear%20Panty/UV%20Sets/AF/Base/default.dsf#default"]]}],
              "materials": [{"url": "#Panty", "geometry": "/data/AF/Club%20Wear/Club%20Wear%20Panty/Panty.dsf#Panty"}]},
}


def make(tmp_path, zipped=False):
    root = tmp_path / "lib"
    f = root / "People/Genesis 8 Female/Clothing/V/MAT/01-Club Wear Panty.duf"
    f.parent.mkdir(parents=True)
    data = json.dumps(DUF, indent=1).encode()
    f.write_bytes(gzip.compress(data) if zipped else data)
    tex = root / "Runtime/textures/V/ISClubWear/PANTY_01.JPG"      # other case than the reference
    tex.parent.mkdir(parents=True)
    tex.write_bytes(b"x")
    return root, f


def test_references_and_missing(tmp_path):
    for zipped in (False, True):
        root, f = make(tmp_path / str(zipped), zipped)
        refs = missing.references(str(f))
        assert refs == ["Runtime/Textures/V/ISClubWear/panty_01.jpg",
                        "data/AF/Club Wear/Club Wear Panty/UV Sets/AF/Base/default.dsf",
                        "data/AF/Club Wear/Club Wear Panty/Panty.dsf"]
        res = missing.check_file(str(f), missing.Resolver([str(root)]))
        assert res["refs"] == 3 and len(res["missing"]) == 2      # the texture is there
        g = res["needs"][0]
        assert (g["vendor"], g["product"], len(g["files"])) == ("AF", "Club Wear", 2)
        assert missing.describe(g) == "Club Wear by AF (product files, 2 missing)"


def test_found_in_a_second_library(tmp_path):
    root, f = make(tmp_path)
    other = tmp_path / "other"
    for rel in ("data/AF/Club Wear/Club Wear Panty/UV Sets/AF/Base/default.dsf",
                "data/AF/Club Wear/Club Wear Panty/Panty.dsf"):
        p = other / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    assert missing.check_file(str(f), missing.Resolver([str(root), str(other)]))["missing"] == []


def test_stored_results_and_filter(tmp_path):
    root, f = make(tmp_path)
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    todo = missing.unchecked(ix)
    assert len(todo) == 1
    aid, path = todo[0]
    res = missing.check_file(path, missing.Resolver([str(root)]))
    missing.store(ix, [(aid, res, os.path.getmtime(path))])
    assert missing.unchecked(ix) == [] and missing.missing_ids(ix) == {aid}
    assert missing.counts(ix) == (1, 1) and missing.stored(ix, aid)["n"] == 2
    assert [(e["name"], e["vendor"], e["items"]) for e in missing.wanted_products(ix)] == [("Club Wear", "AF", 1)]
    assert [r.id for r in ix.search(missing="only")] == [aid] and ix.search(missing="complete") == []


def test_store_list_and_links():
    from assetloom import missing as m
    assert m.stores({}) == list(m.DEFAULT_STORES)
    assert m.clean_store("", "https://www.Renderosity.com/") == ("renderosity.com", "renderosity.com")
    assert m.clean_store("Shop", "https://shop.example.com/find?q={query}") == (
        "Shop", "https://shop.example.com/find?q={query}")
    assert m.clean_store("x", "not a site") is None and m.clean_store("x", "javascript:alert(1)") is None
    own = {"store_sites": [{"name": "Shop", "url": "https://shop.example.com/find?q={query}"},
                           {"name": "bad", "url": "ftp://x"}]}
    assert m.stores(own) == [("Shop", "https://shop.example.com/find?q={query}")]
    assert m.search_url("https://shop.example.com/find?q={query}", "Club Wear", "AF") == \
        "https://shop.example.com/find?q=Club+Wear+AF"
    u = m.search_url("renderhub.com", "Club Wear", "AF")
    assert u.startswith("https://duckduckgo.com/?q=") and "site%3Arenderhub.com" in u
    assert "site%3Ashop.example.com" in m.search_all_url(m.stores(own), "Club Wear")
    assert m.stores({"store_sites": []}) == []


def test_loose_file_is_not_named_as_a_product():
    from assetloom import missing as m
    gs = m.needs(["resources/grunge_d.jpg"])
    assert gs[0]["kind"] == "file" and gs[0]["product"] == "" and m.lookup(gs[0]) is None
    gs[0]["guess"] = {"vendor": "AF", "product": "Club Wear"}
    assert m.lookup(gs[0]) == ("Club Wear", "AF", False)
    assert "probably part of Club Wear by AF" in m.describe(gs[0])
    assert m.lookup({"kind": "file", "product": "resources", "vendor": "", "files": ["resources/x.jpg"]}) is None


def test_daz_studio_resources_are_not_counted(tmp_path):
    import json
    from assetloom import missing as m
    lib = tmp_path / "lib"; (lib / "Runtime" / "Textures" / "V" / "P").mkdir(parents=True)
    (lib / "Runtime" / "Textures" / "V" / "P" / "a.jpg").write_text("x")
    f = lib / "x.duf"
    f.write_text(json.dumps({"asset_info": {"id": "/x.duf"}, "image_library": [
        {"map": [{"url": "/resources/grunge_d.jpg"}]}, {"map": [{"url": "/Runtime/Textures/V/P/a.jpg"}]}]}))
    r = m.check_file(str(f), m.Resolver([str(lib)]))
    assert r["missing"] == [] and r["refs"] == 2
    assert m.real_groups(r["needs"]) == [] and m.studio_files(r["needs"]) == ["resources/grunge_d.jpg"]
    old = [{"vendor": "", "product": "", "kind": "file", "files": ["resources/grunge_d.jpg"]}]
    assert m.real_groups(old) == []


def test_daz_own_products_are_named_one_folder_deeper():
    from assetloom import missing as m
    g = m.needs(["data/Daz 3D/Genesis 8/Victoria 8_1 Eyebrows/Victoria 81 Eyebrows.dsf"])[0]
    assert (g["product"], g["vendor"]) == ("Victoria 8.1 Eyebrows", "Daz 3D")
    g = m.needs(["data/DAZ 3D/Genesis 8/Female/Morphs/DAZ 3D/Base/x.dsf"])[0]
    assert g["product"] == "Genesis 8 Female"
    g = m.needs(["data/DAZ 3D/Genesis 8/Female 8_1/UV Sets/x.dsf"])[0]
    assert g["product"] == "Genesis 8 Female 8.1"


def test_results_from_older_rules_send_nobody_shopping(tmp_path):
    root = tmp_path / "lib"
    for n in ("Old", "New", "Fresh"):
        p = root / "Props" / "V" / ("%s.duf" % n)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"asset_info": {"id": "/x.duf", "type": "prop"}, "a": "/data/AF/%s Wear/a/b.dsf"}' % n)
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    res = missing.Resolver([str(root)])
    todo = {os.path.basename(p)[:-4]: (a, p) for a, p in missing.unchecked(ix)}
    assert len(todo) == 3
    for n in ("New", "Old"):
        a, p = todo[n]
        missing.store(ix, [(a, missing.check_file(p, res), os.path.getmtime(p))])
    ix.conn.execute("UPDATE missing_files SET rev = NULL WHERE asset_id = ?", (todo["Old"][0],))
    assert missing.outdated(ix) == 1
    assert [e["name"] for e in missing.wanted_products(ix)] == ["New Wear"]
    assert [os.path.basename(p) for _a, p in missing.unchecked(ix)] == ["Old.duf", "Fresh.duf"]
    a, p = todo["Old"]
    missing.store(ix, [(a, missing.check_file(p, res), os.path.getmtime(p))])
    assert missing.outdated(ix) == 0 and len(missing.wanted_products(ix)) == 2


@pytest.mark.parametrize("folder, name", [
    ("dforce-SoleMioG8F", "dforce Sole Mio"), ("HighLegOnePieceSwimsuit", "High Leg One Piece Swimsuit"),
    ("CW_Olivia_G9", "CW Olivia"), ("SpicySkinG8", "Spicy Skin"), ("G8Beachwear", "Beachwear"),
    ("dForceCapriSleepwear", "dForce Capri Sleepwear"), ("dForce Bra & Panties(G8F)", "dForce Bra & Panties"),
    ("CruX Rogue RavenG8", "CruX Rogue Raven"), ("Club Wear", "Club Wear"), ("USM 2.0", "USM 2.0"),
    ("Hongyu's Tshirt for V6", "Hongyu's Tshirt for V6"), ("Fantasy Crowns for Genesis 9", "Fantasy Crowns for Genesis 9"),
    ("victoria7", "victoria 7"), ("RosaMaria8_1", "Rosa Maria 8.1"), ("ASB3", "ASB3"), ("G9", "G9"), ("", "")])
def test_folder_names_become_shop_names(folder, name):
    assert missing.shop_name(folder) == name


def test_only_known_names_are_searched_as_a_phrase():
    assert missing.search_words("Club Wear", "AF") == '"Club Wear" AF'
    assert missing.search_words("SpicySkinG8", "AmourEtLuxure") == "Spicy Skin AmourEtLuxure"
    assert missing.search_url("daz3d.com", "SpicySkinG8").endswith("?q=Spicy+Skin")


@pytest.mark.parametrize("path, vendor, product", [
    ("runtime/textures/daz/characters/genesis3/victoria7/v7arms.jpg", "daz", "victoria7"),
    ("Runtime/Textures/Deva3D/Genesis9/TDT-Marie/Nails/R.jpg", "Deva3D", "TDT-Marie"),
    ("Runtime/Textures/AF/Club Wear/a.jpg", "AF", "Club Wear"),
    ("Runtime/Textures/AF/Hair/a.jpg", "AF", "Hair"),
    ("Runtime/Textures/Wolfie/WindField/Lynna/T-Lynna/004-T-Lynna-Hair.jpg", "Wolfie", "Touchable Lynna"),
    ("Runtime/Textures/Wolfie/FlashyG9/a.jpg", "Wolfie", "FlashyG9"),
    ("Runtime/Textures/x3d/Genesis 8 Male Real Gens/d.jpg", "x3d", "Genesis 8 Male Real Gens"),
    ("R_Characters/Runtime/Textures/URQ/ToonT Texture/ToonT_Face.png", "URQ", "ToonT Texture"),
    ("data/Daz 3D/Genesis 9/Genesis 9 Mouth/Morphs/P3Design/Rowan/Teeth.dsf", "P3Design", "Rowan"),
    ("data/Daz 3D/Genesis 8/Male/Morphs/xenic101/Musculature/Flex/x.dsf", "xenic101", "Musculature"),
    ("data/DAZ 3D/Genesis 3/Female/Morphs/DAZ 3D/Body/FBMThin.dsf", "DAZ 3D", "Genesis 3 Female Body Morphs"),
    ("data/DAZ 3D/Genesis 9/Base/Genesis9.dsf", "DAZ 3D", "Genesis 9"),
    ("data/DAZ 3D/Genesis 8/Female/Genesis8Female.dsf", "DAZ 3D", "Genesis 8 Female"),
    ("data/DAZ 3D/Genesis 8/Female 8_1/UV Sets/DAZ 3D/Base/b.dsf", "DAZ 3D", "Genesis 8 Female 8.1"),
    ("data/DAZ 3D/Genesis 8/Victoria 8_1 Eyebrows/e.dsf", "DAZ 3D", "Victoria 8.1 Eyebrows")])
def test_product_is_read_from_the_right_folder(path, vendor, product):
    g = missing.needs([path])[0]
    assert (g["vendor"], g["product"]) == (vendor, product) and g["files"] == [path]


def test_the_figure_is_no_guess_for_a_stray_file(tmp_path):
    f = tmp_path / "x.duf"
    f.write_text('{"a": "/data/DAZ%203D/Genesis%209/Base/Genesis9.dsf", "b": "/Stray/pores.jpg"}')
    g = next(g for g in missing.check_file(str(f), missing.Resolver([]))["needs"] if g["kind"] == "file")
    assert missing.lookup(g) is None


@pytest.mark.parametrize("name, vendor, slug", [
    ("Victoria8_1", "DAZ", "victoria-8-1"), ("Kiko8_1", "DAZ", "kiko-81"), ("MeiLin8", "DAZ", "mei-lin-8"),
    ("victoria8", "daz", "victoria-8"), ("Girl8", "DAZ", "the-girl-8"), ("Michael9", "Daz", "michael-9-hd"),
    ("Leona 9", "DAZ 3D", "leona-9"), ("Genesis 8 Female Body Morphs", "DAZ 3D", "genesis-8-female-body-morphs"),
    ("Touchable Lynna", "Wolfie", "touchable-lynna"), ("Jada8_1", "DAZ", "jada-81"), ("Brooke8_1", "DAZ", "brooke-8-1"), ("Nobody8_1", "DAZ", ""), ("Teeth", "DAZ", ""), ("Victoria 8", "SomeoneElse", "")])
def test_daz_characters_link_to_their_page(name, vendor, slug):
    lead = {"name": name, "vendor": vendor, "sku": "", "store": ""}
    assert missing.product_page(lead) == ("https://www.daz3d.com/" + slug if slug else "")
    assert missing.readme_page(lead) == ""


def test_a_name_with_other_separators_is_found_but_not_taken_for_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(placing.config, "HOME", str(tmp_path / "home"))
    root = tmp_path / "lib"
    f = root / "People/Hair/004-T-Lynna-Hair.duf"
    f.parent.mkdir(parents=True)
    a, b, c = ("Runtime/Textures/V/T-Lynna/%s.jpg" % n for n in ("004-T-Lynna-Hair", "1-1", "005-T-Lynna"))
    f.write_text(json.dumps({"x": ["/" + a, "/" + b, "/" + c, "/Runtime/Textures/Gone/Set/x.jpg"]}))
    f.with_suffix(".png").write_bytes(b"preview")               # the preset and its preview are not the texture
    there = root / "Runtime/Textures/V/T_Lynna"
    there.mkdir(parents=True)
    (there / "004 T_Lynna Hair.jpg").write_bytes(b"tex")
    (there / "11.jpg").write_bytes(b"another one")
    (there / "005-T-Lynna.png").write_bytes(b"another kind")
    res = missing.check_file(str(f), missing.Resolver([str(root)]))
    assert len(res["missing"]) == 4                             # DAZ Studio takes only the exact name
    found = {k: v for g in res["needs"] for k, v in g.get("found", {}).items()}
    assert found == {a: str(there / "004 T_Lynna Hair.jpg")}
    assert [g["product"] for g in res["needs"] if g.get("no_folder")] == ["Set"]
    placing.place([x for x in placing.plan(found, [str(root)]) if x[1].endswith("004-T-Lynna-Hair.jpg")])
    assert (root / a).read_bytes() == b"tex" and a not in missing.check_file(str(f), missing.Resolver([str(root)]))["missing"]


def test_better_name_only_writes_out_the_same_name():
    b = missing.better_name
    assert b("People/Clothing/RuDy Studio/Secret Style 09/Bra", "SS09", "RuDy Studio") == "Secret Style 09"
    assert b("People/Clothing/Sveva/Sweetheart for dForce Capri Sleepwear", "dForce CS G8F", "Sveva") == "dForce Capri Sleepwear"
    # another product of this maker, the same name, a figure, no folder of the maker
    assert b("Props/Wraps/Star Trek", "COD MW 2019", "Wraps") == ""
    assert b("People/Raze-M/Fishnet Stockings", "Torn Stockings for Genesis 9", "Raze-M") == ""
    assert b("People/Pawn/Anatomy Layer for G8F", "Anatomy Layer for G8F", "Pawn") == ""
    assert b("People/V/Marie G9", "Marie", "V") == ""
    assert b("People/Clothing/Secret Style 09", "SS09", "RuDy Studio") == ""


def test_one_product_spelled_two_ways_is_listed_once(tmp_path):
    from assetloom.scanner import scan_root as scan
    names = ["dForcePixieTop", "dForce Pixie Top", "SS09"]
    dirs = ["People/Genesis 9/Clothing/Sveva/Mats", "People/Genesis 9/Clothing/Sveva/Mats",
            "People/Genesis 9/Clothing/RuDy Studio/Secret Style 09/Bra"]
    for i, d in enumerate(dirs):
        f = tmp_path / "lib" / d / ("Look %d.duf" % i)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"asset_info": {"type": "preset_material"}, "scene": {}}))
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(tmp_path / "lib")), scan(str(tmp_path / "lib")))
    rows = []
    for aid, path in missing.unchecked(ix):
        i = int(path[-5])
        need = {"kind": "product files", "product": names[i], "vendor": "RuDy Studio" if i == 2 else "Sveva",
                "files": ["data/x/%d.dsf" % i]}
        rows.append((aid, {"refs": 1, "missing": need["files"], "needs": [need]}, 0))
    missing.store(ix, rows)
    got = {e["name"]: (e["items"], e.get("full")) for e in missing.wanted_products(ix)}
    assert got == {"dForce Pixie Top": (2, None), "SS09": (1, "Secret Style 09")}


def test_partly_there(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "Runtime/Textures/X/Dress").mkdir(parents=True)
    (b / "Runtime/Textures/X/Dress").mkdir(parents=True)
    (a / "Runtime/Textures/X/Dress/1.jpg").write_bytes(b"1")
    (b / "Runtime/Textures/X/Dress/2.jpg").write_bytes(b"1")
    roots = [str(a), str(b)]
    assert missing.partly_there({"Runtime/Textures/X/Dress"}, roots) == 2
    assert missing.partly_there({"Runtime/Textures/X/Dress", "data/X/Dress"}, roots) == 0
    assert missing.partly_there(set(), roots) == 0
