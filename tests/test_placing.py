import json
import os

import pytest

from assetloom import config, missing, placing, services
from assetloom.db import Index
from assetloom.scanner import scan_root

TEX = "Runtime/Textures/V/Dishes/plate.jpg"
GEO = "data/V/Dishes/Plate/plate.dsf"


def put(p, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make(tmp_path, refs=(TEX, GEO), info=None):
    root = tmp_path / "My DAZ 3D Library"
    duf = {"asset_info": info or {"id": "/Props/V/plate.duf", "type": "scene_subset"},
           "scene": {"nodes": [{"url": "/" + r} for r in refs]}}
    f = put(root / "Props/V/plate.duf", json.dumps(duf).encode())
    (root / "data").mkdir(exist_ok=True)
    (root / "Runtime").mkdir(exist_ok=True)
    missing._NESTED.clear()
    return root, f


def test_a_files_own_old_name_is_not_missing(tmp_path):
    # some DAZ versions write the contributor and type before the id
    root, f = make(tmp_path, [], {"contributor": {"author": "Z"}, "type": "preset_pose",
                                  "id": "/People/Poses/New%20folder/39%20Mirror.duf"})
    assert missing.references(str(f)) == []
    root, f = make(tmp_path, ["People/Other/base.duf"], {"type": "x", "id": "/People/a.duf"})
    assert missing.references(str(f)) == ["People/Other/base.duf"]


def test_paths_of_the_makers_computer_are_not_missing(tmp_path):
    root, f = make(tmp_path, ["C:/Users/me/Desktop/x.jpg"])
    res = missing.check_file(str(f), missing.Resolver([str(root)]))
    assert res["missing"] == [] and missing.author_files(res["needs"]) == ["C:/Users/me/Desktop/x.jpg"]
    assert missing.real_groups(res["needs"]) == [] and missing.studio_files(res["needs"]) == []


def test_misplaced_files_are_found_copied_and_taken_back(tmp_path):
    root, f = make(tmp_path)
    put(root / "Scene Builder" / TEX)
    put(root / "Props" / GEO, b"geo")
    uv = put(root / "Props/data/V/Dishes/Plate/UV Sets/default.dsf", b"uv")   # not named by the item
    put(root / "Props/data/Other/Thing/a.dsf")
    res = missing.check_file(str(f), missing.Resolver([str(root)]))
    assert len(res["missing"]) == 2
    found = {k: v for g in res["needs"] for k, v in g["found"].items()}
    assert set(found) == {TEX, GEO}
    pairs = placing.plan(found, [str(root)])
    assert sorted(os.path.relpath(d, root).replace("\\", "/") for _s, d in pairs) == sorted(
        [TEX, GEO, "data/V/Dishes/Plate/UV Sets/default.dsf"])
    n, errors = placing.place(pairs)
    assert (n, errors) == (3, []) and uv.exists() and (root / GEO).read_bytes() == b"geo"
    assert missing.check_file(str(f), missing.Resolver([str(root)]))["missing"] == []
    assert placing.plan(found, [str(root)]) == []
    (root / TEX).write_bytes(b"changed since")
    assert placing.undo() == (2, 1) and (root / TEX).exists() and not (root / GEO).exists()
    assert (root / "Props" / GEO).exists() and placing.last() is None


def test_existing_files_are_never_replaced(tmp_path):
    root, _f = make(tmp_path)
    src, dst = put(root / "Props" / TEX, b"new"), put(root / TEX, b"mine")
    assert placing.plan({TEX: str(src)}, [str(root)]) == []
    assert placing.place([(str(src), str(dst))]) == (0, []) and dst.read_bytes() == b"mine"


def index_of(tmp_path, root):
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(root)), scan_root(str(root)))
    return ix


def check_all(ix, root):
    todo = missing.unchecked(ix)
    missing.store(ix, [(a, missing.check_file(p, missing.Resolver([str(root)])), os.path.getmtime(p)) for a, p in todo])
    return todo


def test_a_newer_picture_does_not_repeat_the_check(tmp_path):
    root, f = make(tmp_path)
    ix = index_of(tmp_path, root)
    ix.conn.execute("UPDATE assets SET mtime = mtime + 5000")       # its picture is newer than the .duf
    assert len(check_all(ix, root)) == 1 and missing.unchecked(ix) == []
    # flagged under older rules: looked at once more
    ix.conn.execute("UPDATE missing_files SET rev = NULL")
    assert len(check_all(ix, root)) == 1 and missing.unchecked(ix) == []


def test_database_from_before_is_upgraded(tmp_path):
    root, f = make(tmp_path)
    ix = index_of(tmp_path, root)
    ix.conn.execute("DROP TABLE IF EXISTS missing_files")
    ix.conn.execute("CREATE TABLE missing_files (asset_id TEXT PRIMARY KEY, n INTEGER NOT NULL, refs INTEGER NOT NULL,"
                    " needs TEXT NOT NULL, mtime REAL NOT NULL, checked REAL NOT NULL)")
    aid = ix.conn.execute("SELECT id FROM assets").fetchone()[0]
    ix.conn.execute("INSERT INTO missing_files VALUES (?,0,1,'[]',5,9e12)", (aid,))
    assert missing.unchecked(ix) == []


def test_product_page_from_the_items_product_data(tmp_path):
    root, f = make(tmp_path)
    ix = index_of(tmp_path, root)
    check_all(ix, root)
    aid = ix.conn.execute("SELECT id FROM assets").fetchone()[0]
    meta = {"product": "Gotika for Winterclad", "sku": "115776", "store": "DAZ 3D", "fits_item": "/Winterclad/Torque"}
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps(meta),))
    geo, tex = {"kind": "product files", "files": [GEO]}, {"kind": "textures", "files": [TEX]}
    base, own = missing.product_leads(ix, aid, geo)
    assert (base["name"], base["why"], missing.product_page(base)) == ("Winterclad", "base", "")
    assert missing.product_page(own) == "https://www.daz3d.com/catalog/product/view/id/115776"
    # the add-on is installed, and the folder of these textures is nowhere: they come with the base product
    assert [x["why"] for x in missing.product_leads(ix, aid, tex)] == ["base", "own"]
    assert [e["name"] for e in missing.wanted_products(ix)] == ["Winterclad"]
    # its folder is there, with only some of its files: the add-on itself is not complete
    put(root / "Runtime/Textures/V/Dishes/bowl.jpg")
    assert [x["why"] for x in missing.product_leads(ix, aid, tex)] == ["own", "base"]
    assert {e["name"] for e in missing.wanted_products(ix)} == {"Winterclad", "Gotika for Winterclad"}
    # unless that folder is named like the base product
    assert [x["why"] for x in missing.product_leads(ix, aid, dict(tex, product="Winter Clad"))] == ["base", "own"]
    assert missing.product_page({"sku": "12-3", "store": "DAZ 3D"}) == ""
    assert missing.product_page({"sku": "123", "store": "Renderosity"}) == ""
    meta = {"product": "Royal for Fantasy Crowns for Genesis 9", "sku": "91541", "store": "DAZ 3D"}
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps(meta),))
    leads = missing.product_leads(ix, aid, dict(geo, product="Fantasy Crowns", vendor="Hypertaf"))
    assert [(x["name"], x["why"]) for x in leads] == [("Fantasy Crowns for Genesis 9", "base"), (meta["product"], "own")]
    # an add-on names its base product without a number: a checked list has it for DAZ's store only
    meta = {"product": "Sirens Textures", "sku": "110603", "store": "DAZ 3D", "fits_item": "/dForce Late Swim Bikini for Genesis 9/Top"}
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps(meta),))
    base = missing.product_leads(ix, aid, geo)[0]
    assert missing.product_page(base) == "https://www.daz3d.com/catalog/product/view/id/110602"
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps(dict(meta, store="Renderosity")),))
    assert missing.product_page(missing.product_leads(ix, aid, geo)[0]) == ""
    # morphs that a character borrows from another product
    morph = dict(kind="product files", product="200 Plus", vendor="DogZ&Zev0",
                 files=["data/DAZ 3D/Genesis 8/Female/Morphs/DogZ&Zev0/200 Plus/Cheeks.dsf"])
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps({"product": "Minami HD", "sku": "50437", "store": "DAZ 3D"}),))
    assert missing.product_leads(ix, aid, morph) == []
    leona = dict(morph, product="Leona9", files=["data/DAZ 3D/Genesis 9/Base/Morphs/DAZ 3D/Leona9/x.dsf"])
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps({"product": "Leona 9 Shape Add-On", "sku": "1", "store": "DAZ 3D"}),))
    # its name says what it is for; with that folder on the drive, the add-on itself is not complete
    assert [(x["name"], x["why"]) for x in missing.product_leads(ix, aid, leona)] == [("Leona 9", "base"), ("Leona 9 Shape Add-On", "own")]
    put(root / "data/DAZ 3D/Genesis 9/Base/Morphs/DAZ 3D/Leona9/y.dsf")
    assert [x["why"] for x in missing.product_leads(ix, aid, leona)] == ["own"]
    # presets of another product that use the skin of a DAZ character
    skin = {"kind": "textures", "product": "Aiko8", "vendor": "DAZ", "files": ["Runtime/Textures/DAZ/Characters/Genesis8/Aiko8/arms.jpg"]}
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps({"product": "Anatomy Set", "sku": "7", "store": "Local user"}),))
    assert missing.product_leads(ix, aid, skin) == []
    # add-ons for something the library has nothing of
    want = [{"name": "Coat", "why": "base", "have": False, "ids": ["a", "b"]}, {"name": "Hat", "why": "base", "have": True, "ids": ["c"]},
            {"name": "Bag", "why": "base", "have": False, "ids": ["b", "d"]}, {"name": "V", "why": "folder", "ids": ["e"]}]
    assert missing.addons_only(want) == (["a", "b", "d"], ["Coat", "Bag"])
    # a product name guessed from folders proves nothing
    ix.conn.execute("UPDATE assets SET meta=?", (json.dumps({"product": "V", "product_guess": True, "sku": "1"}),))
    assert missing.product_leads(ix, aid, geo) == []


def test_products_with_one_store_page_are_one():
    def e(name, vendor, ids, d):
        return {"name": name, "vendor": vendor, "sku": "", "store": "", "why": "folder", "items": len(ids), "ids": ids, "dirs": {d}, "files": {d + "/f"}}
    got = missing._one_per_page([e("Victoria 9", "DAZ 3D", ["a", "d"], "m"), e("Victoria9", "Daz", ["a", "b", "c"], "t"),
                                 e("Sundress", "X", ["a"], "s"), e("Sundress 2", "X", ["b"], "s2")])
    assert [(x["name"], x["items"], sorted(x["dirs"])) for x in got] == [("Victoria9", 4, ["m", "t"]), ("Sundress", 1, ["s"]), ("Sundress 2", 1, ["s2"])]
    assert got[0]["files"] == {"m/f", "t/f"} and got[0]["also"] == ["Victoria 9"]


@pytest.mark.parametrize("name, made_for", [
    ("InStyle - dForce Dark Magik Outfit for Genesis 9 Add-On", "dForce Dark Magik Outfit for Genesis 9"),
    ("VERSUS - dForce Vulkhara Texture Add-On", "dForce Vulkhara"), ("Tensai School Uniform Texture Add-On Iray", "Tensai School Uniform"),
    ("Addon Swimwear for Omnisuit for Genesis 8 Female and 9", "Omnisuit for Genesis 8 Female and 9"),
    ("Leona 9 Hourglass HD Shape Add-On", "Leona 9"), ("White Wedding Add-On for Genesis 8 Female(s)", ""), ("Winterclad", "")])
def test_what_an_add_on_is_made_for(name, made_for):
    assert missing._addon_for(name) == made_for


def test_a_folder_inside_a_library_is_no_library(tmp_path):
    root, f = make(tmp_path)
    put(root / "Props" / TEX)
    roots = services.daz_roots(index_of(tmp_path, root))
    assert [os.path.normcase(r) for r in roots if str(tmp_path) in r] == [os.path.normcase(str(root))]


def test_part_of_the_settings_never_replaces_them(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    config.save(dict(config.load(), user_name="Ann"))
    config.save({"compat_apply_to": "blender"})
    s = config.load()
    assert s["user_name"] == "Ann" and s["compat_apply_to"] == "blender" and (tmp_path / "settings.json.bak").exists()


def test_daz_store_search_uses_the_product_name_only():
    assert missing.search_url("daz3d.com", "Winterclad for Genesis 9", "TMDesign") == \
        "https://www.daz3d.com/catalogsearch/result/?q=Winterclad+for+Genesis+9"


def test_finding_the_libraries_does_not_look_at_the_items(tmp_path, monkeypatch):
    """It runs whenever an item with missing files is opened."""
    from assetloom import dazmeta
    monkeypatch.setattr(dazmeta, "find_daz_content_dirs", lambda: [])
    lib, deep = tmp_path / "Lib", tmp_path / "Downloads" / "Pack" / "Content"
    for root in (lib, deep):
        for d in ["data", "Runtime"] + ["People/Dress %d" % i for i in range(30)]:
            (root / d).mkdir(parents=True)
            if d.startswith("People"):
                (root / d / "Dress.duf").write_text("{}")
    ix = Index(str(tmp_path / "x.sqlite"))
    ix.replace_library_assets(ix.add_library(str(lib), kind="daz"), scan_root(str(lib)))
    seen, listdir = [], os.listdir
    monkeypatch.setattr(os, "listdir", lambda p=".": (seen.append(p), listdir(p))[1])
    assert services.daz_roots(ix) == [str(lib)] and len(seen) < 6
    monkeypatch.undo()
    monkeypatch.setattr(dazmeta, "find_daz_content_dirs", lambda: [])
    ix.replace_library_assets(ix.add_library(str(tmp_path / "Downloads")), scan_root(str(tmp_path / "Downloads")))
    assert services.daz_roots(ix) == [str(lib), str(deep)]        # one inside an ordinary folder is still found


def test_page_of_a_product_known_by_its_folder():
    page = lambda v, n: missing.product_page({"name": n, "vendor": v, "store": "", "sku": ""})
    assert page("RuDy Studio", "SS09").endswith("/144327/secret-style-09")
    assert page("Sveva", "dForce CS G9") == page("sveva", "dForceCapriSleepwear") != ""
    assert page("RainbowLight", "dForce Bra & Panties(G8F)") == page("RainbowLight", "dForce Bra & Panties")
    assert page("lilflame", "Outline").endswith("/outline-for-genesis-3-female-s") and page("Lilflame", "Outline IV") == ""
    assert page("", "MbM dForce Criss Cross Dress").endswith("/mbm-dforce-criss-cross-dress")
    assert page("Sveva", "dForce Midnight Angel").endswith("/167152/dforce-midnight-angel-g8g81f")
    assert page("daz", "victoria7") == "https://www.daz3d.com/victoria-7"
    # the same name by someone else, another product of this maker, no maker
    assert page("KrashWerks", "Serina") == page("RuDy Studio", "SS08") == page("", "SS09") == ""
    from assetloom import dazpages
    for _maker, _names, url in dazpages._FOLDERS:
        assert url.startswith(("https://www.renderosity.com/", "https://www.daz3d.com/", "https://www.renderhub.com/"))


def test_daz_outfits_without_a_number():
    page = lambda n: missing.product_page({"name": n, "vendor": "", "store": "DAZ 3D", "sku": ""})
    assert page("dForce Bardot Outfit for Genesis 8 Female(s)").endswith("/dforce-bardot-outfit-for-genesis-8-female-s")
    assert page("Summertide Swimwear for Genesis 9").endswith("/summertide-swimwear-outfit-for-genesis-9")
    assert page("dForce Unknown Outfit for Genesis 9") == ""


def test_pages_for_products_named_in_full_and_old_daz_ones():
    from assetloom import missing
    page = lambda name, vendor="": missing.product_page({"name": name, "vendor": vendor, "sku": "", "store": ""})
    assert page("Faertara for Genesis 2 Female(s)").endswith("/faertara-for-genesis-2-female-s")
    assert page("Alchemy Chasm", "DAZ 3D") == "https://www.daz3d.com/the-alchemy-chasm"
    assert page("G2Corset", "RPublishing").endswith("/g2-corset-lingerie-set")
    assert page("Faertara") == "" and page("G2Corset") == ""        # not sure enough


def test_a_makers_uv_set_in_the_figures_folder():
    g = missing.needs(["data/DAZ 3D/Genesis 8/Male/UV Sets/SloshWerks/Base/Base Female.dsf"])[0]
    assert (g["vendor"], g["product"]) == ("SloshWerks", "SloshWerks")
    g = missing.needs(["data/DAZ 3D/Genesis 8/Male/UV Sets/DAZ 3D/Base/Base Male.dsf"])[0]
    assert g["product"] == "Genesis 8 Male"


def test_one_click_covers_the_whole_product(tmp_path):
    root, _f = make(tmp_path, [TEX])
    cup, other = "Runtime/Textures/V/Dishes/Cups/cup.jpg", "Runtime/Textures/V/Chairs/seat.jpg"
    for name, ref in (("cup", cup), ("chair", other)):
        put(root / ("Props/V/%s.duf" % name), json.dumps(
            {"asset_info": {"id": "/x.duf", "type": "scene_subset"}, "scene": {"nodes": [{"url": "/" + ref}]}}).encode())
    for t in (TEX, cup, other):
        put(root / "Scene Builder" / t)
    ix = index_of(tmp_path, root)
    check_all(ix, root)
    one = {TEX: str(root / "Scene Builder" / TEX)}
    items, files = missing.same_product(ix, one)
    assert items == 2 and set(files) == {TEX, cup} and one.keys() == {TEX}
