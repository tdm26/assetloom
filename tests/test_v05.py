import gzip, json, os, time
from assetloom.db import Index
from assetloom.scanner import scan_root
from assetloom import dazmeta, duplicates, texfix, autotag
from assetloom.query import parse


def _daz_lib(tmp):
    root = tmp / "DAZ"
    (root / "People/Genesis 9/Clothing/Vendor/Coat").mkdir(parents=True)
    (root / "People/Genesis 8 Female/Poses/Sit").mkdir(parents=True)
    (root / "Runtime/Support").mkdir(parents=True)
    (root / "Runtime/Textures/Vendor/Coat").mkdir(parents=True)
    coat = root / "People/Genesis 9/Clothing/Vendor/Coat/Coat.duf"
    coat.write_text(json.dumps({"asset_info": {"type": "wearable"},
        "image_library": [{"map": [{"url": "/Runtime/Textures/Vendor/Coat/coat_d.jpg"},
                                   {"url": "/Runtime/Textures/Vendor/Coat/gone_n.jpg"}]}]}))
    (root / "Runtime/Textures/Vendor/Coat/coat_d.jpg").write_bytes(b"x" * 100)
    (root / "People/Genesis 8 Female/Poses/Sit/Sit 01.duf").write_text('{"asset_info":{"type":"preset_pose"}}')
    (root / "Runtime/Support/DAZ_3D_12345_Winter_Coat.dsx").write_text('''<?xml version="1.0"?>
<ProductSupport VERSION="0.1"><ProductName VALUE="Winter Coat for Genesis 9"/>
<ProductToken VALUE="12345"/><Artists><Artist VALUE="Jane Artist"/></Artists>
<Assets><Asset VALUE="People/Genesis 9/Clothing/Vendor/Coat/Coat.duf">
<ContentType VALUE="Follower/Wardrobe/Outerwear"/>
<Compatibilities><Compatibility VALUE="/Genesis 9"/></Compatibilities></Asset></Assets>
</ProductSupport>''')
    return root


def test_dsx_and_figures(tmp_path):
    root = _daz_lib(tmp_path)
    assets = {a.name: a for a in scan_root(str(root)) if a.type == "daz"}
    coat = assets["Coat"]
    assert coat.meta["product"] == "Winter Coat for Genesis 9"
    assert coat.meta["sku"] == "12345" and coat.meta["store"] == "DAZ 3D"
    assert coat.meta["figure"] == "Genesis 9" and coat.meta["author"] == "Jane Artist"
    assert assets["Sit 01"].meta["figure"] == "Genesis 8 Female"   # from path
    assert dazmeta.figure_from_text("G8.1F hair") == "Genesis 8.1 Female"


def test_ratings_tags_figure_query(tmp_path):
    root = _daz_lib(tmp_path)
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lib, scan_root(str(root)))
    ids = [r.id for r in idx.search(types=["daz"])]
    idx.set_rating(ids[0], 5)
    assert [r.id for r in idx.search("rating>=4")] == [ids[0]]
    assert idx.search(sort="rating")[0].rating == 5
    assert idx.bulk_tags(ids, add=["winter", "hero"]) == 2
    assert idx.bulk_tags(ids, remove=["hero"]) == 2
    assert all(r.tags == "winter" for r in idx.search(types=["daz"]))
    assert [r.name for r in idx.search("figure:\"genesis 9\"")] == ["Coat"]
    assert [r.name for r in idx.search("figure:genesis9")] == ["Coat"]
    assert [r.name for r in idx.search("product:12345")] == ["Coat"]
    assert ("Genesis 9", 1) in idx.daz_groups("figure")
    assert parse("stars>3").min_rating == 4


def test_duplicates(tmp_path):
    a = tmp_path / "a"; b = tmp_path / "Downloads"; a.mkdir(); b.mkdir()
    data = os.urandom(300 * 1024)
    (a / "wood.png").write_bytes(data)
    (b / "wood.png").write_bytes(data)
    (b / "other.png").write_bytes(data[:-1] + b"\0")
    groups = duplicates.find_duplicates([str(p) for p in (a / "wood.png", b / "wood.png", b / "other.png")])
    assert len(groups) == 1 and groups[0].wasted == len(data)
    assert duplicates.suggest_keep(groups[0]) == str(a / "wood.png")


def test_texfix_duf_and_mtl(tmp_path):
    root = _daz_lib(tmp_path)
    moved = tmp_path / "stash"; moved.mkdir()
    (moved / "gone_n.jpg").write_bytes(b"n")
    coat = str(root / "People/Genesis 9/Clothing/Vendor/Coat/Coat.duf")
    # gzip the duf to cover compressed files
    raw = open(coat, "rb").read(); open(coat, "wb").write(gzip.compress(raw))
    mtl = tmp_path / "m.mtl"
    mtl.write_text("newmtl a\nmap_Kd -s 1 1 1 tex/old.png\nmap_Bump missing.png\n")
    (moved / "old.png").write_bytes(b"o")
    refs = texfix.scan_files([coat, str(mtl)], [str(root)], texfix.FileFinder([str(moved)]))
    missing = [r for r in refs if r.missing]
    assert {os.path.basename(r.ref) for r in missing} == {"gone_n.jpg", "old.png", "missing.png"}
    done = texfix.apply_fixes(refs, [str(root)])
    assert done[coat] == 1 and done[str(mtl)] == 1
    assert os.path.exists(coat + ".bak")
    again = [r for r in texfix.scan_files([coat, str(mtl)], [str(root)]) if r.missing]
    assert [os.path.basename(r.ref) for r in again] == ["missing.png"]


def test_offline_tags(tmp_path):
    root = _daz_lib(tmp_path)
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lib, scan_root(str(root)))
    coat = idx.search("Coat", types=["daz"])[0]
    tags = autotag.offline_tags(coat, rgb=(200, 40, 40))
    assert "Genesis 9" in tags and "red" in tags and "coat" in tags


def test_watcher(tmp_path):
    from assetloom.watcher import LibraryWatcher
    hits = []
    w = LibraryWatcher(hits.append, quiet=0.5)
    assert w.start([(7, str(tmp_path))]) == 1
    time.sleep(0.3)
    (tmp_path / "new.png").write_bytes(b"1")
    (tmp_path / "skip.part").write_bytes(b"1")
    for _ in range(40):
        if hits:
            break
        time.sleep(0.1)
    w.stop()
    assert hits == [7]


def test_daz_categories_gender_and_runtime_skip(tmp_path):
    from assetloom.dazmeta import category_from_content_type, gender_of, figure_from_compat
    assert category_from_content_type("Follower/Wardrobe/Outerwear") == ("Wardrobe", "Wardrobe/Outerwear")
    assert category_from_content_type("Follower/Hair")[0] == "Hair"
    assert figure_from_compat(["/Genesis 8/Female 8_1"]) == "Genesis 8.1 Female"
    assert gender_of("Genesis 8 Male") == "Male" and gender_of("Genesis 9") == ""
    root = _daz_lib(tmp_path)
    (root / "People/Genesis 9/Hair/V/Bob").mkdir(parents=True)
    (root / "People/Genesis 9/Hair/V/Bob/Bob.duf").write_text('{"asset_info":{"type":"wearable"}}')
    (root / "Runtime/Support/DAZ_3D_12345_Winter_Coat.jpg").write_bytes(b"jpg")
    assets = {a.name: a for a in scan_root(str(root))}
    assert assets["Bob"].subtype == "Hair"
    assert assets["Coat"].subtype == "Wardrobe" and assets["Coat"].meta["category"] == "Wardrobe/Outerwear"
    assert assets["Coat"].meta["product_image"].endswith(".jpg")
    assert assets["Sit 01"].meta["gender"] == "Female"
    # Runtime/Textures images are part of DAZ products, not separate materials
    assert not any(a.type == "material" for a in assets.values())
    idx = Index(str(tmp_path / "db.sqlite"))
    lib = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lib, list(assets.values()))
    assert [r.name for r in idx.search("gender:female")] == ["Sit 01"]
    assert [r.name for r in idx.search(figure="gender:Female")] == ["Sit 01"]
    assert sorted(r.name for r in idx.search(figure="Genesis 9")) == ["Bob", "Coat"]


def test_daz_connect_cloud_products(tmp_path):
    root = _daz_lib(tmp_path)
    prod = root / "data/cloud/1_47939/people/genesis 8 female/clothing/vendor/dress"
    prod.mkdir(parents=True)
    (prod / "Dress.duf").write_text('{"asset_info":{"type":"wearable"}}')
    (root / "data/Vendor/x").mkdir(parents=True)
    (root / "data/Vendor/x/mesh.duf").write_text("{}")     # plain data/ stays hidden
    assets = {a.name: a for a in scan_root(str(root)) if a.type == "daz"}
    d = assets["Dress"]
    assert d.meta["sku"] == "47939" and d.meta["figure"] == "Genesis 8 Female"
    assert "Daz Connect" in d.meta["product"]
    assert "Mesh" not in assets


def test_category_details_and_cat_query(tmp_path):
    from assetloom.db import Index
    from assetloom.scanner import Asset
    ix = Index(str(tmp_path / "l.sqlite"))
    lib = ix.add_library(str(tmp_path), "L")
    items = []
    for i, cat in enumerate(["Wardrobe/Outerwear", "Wardrobe/Shoes", "Hair/Long"]):
        f = tmp_path / ("x%d.duf" % i)
        f.write_text("{}")
        a = Asset(type="daz", name="item%d" % i, root=str(tmp_path), dir=str(tmp_path),
                  primary=str(f), files=[str(f)], subtype=cat.split("/")[0])
        a.meta["category"] = cat
        items.append(a)
    ix.replace_library_assets(lib, items)
    d = ix.category_details("daz")
    assert [c for c, _ in d["Wardrobe"]] == ["Wardrobe/Outerwear", "Wardrobe/Shoes"]
    assert [r.name for r in ix.search('cat:"Wardrobe/Shoes"')] == ["item1"]
    assert len(ix.search("cat:Wardrobe")) == 2


def test_find_daz_content_dirs_uses_registry(monkeypatch, tmp_path):
    from assetloom import dazmeta
    a, b = tmp_path / "D_DAZ", tmp_path / "Missing"
    a.mkdir()
    monkeypatch.setattr(dazmeta, "registry_content_dirs", lambda: [str(a), str(b), str(a)])
    monkeypatch.setattr(dazmeta, "DEFAULT_DAZ_DIRS", [])
    assert dazmeta.find_daz_content_dirs() == [str(a)]
    assert isinstance(dazmeta.registry_content_dirs.__call__(), list)


REAL_DSX = """<?xml version="1.0" encoding="UTF-8"?>
<ContentDBInstall VERSION="1.0">
 <Products>
  <Product VALUE="dForce Office Shorts and Shirt for Genesis 9">
   <StoreID VALUE="DAZ 3D"/>
   <ProductToken VALUE="101111"/>
   <Artists><Artist VALUE="outoftouch"/></Artists>
   <Assets>
    <Asset VALUE="People/Genesis 9/Clothing/OOT/Office/Office Shirt.duf">
     <ContentType VALUE="Follower/Wardrobe/Shirt"/>
     <Categories><Category VALUE="/Default/Wardrobe"/><Category VALUE="/Default/Wardrobe/Shirts"/></Categories>
     <Tags><Tag VALUE=""/><Tag VALUE="office"/></Tags>
     <Compatibilities><Compatibility VALUE="/Genesis 9/Base"/></Compatibilities>
     <CompatibilityBase VALUE="/dForce Office Shorts and Shirt for Genesis 9/Office Shirt"/>
    </Asset>
    <Asset VALUE="People/Genesis 9/Clothing/OOT/Office/Materials/Shirt Color Red.duf">
     <ContentType VALUE="Preset/Materials/Hierarchical/MDL"/>
     <Categories><Category VALUE="/Default/Materials/Iray/Wardrobe"/></Categories>
     <Compatibilities><Compatibility VALUE="/dForce Office Shorts and Shirt for Genesis 9/Office Shirt"/></Compatibilities>
    </Asset>
   </Assets>
  </Product>
 </Products>
</ContentDBInstall>
"""


def test_real_dsx_format_and_daz_pictures(tmp_path):
    from assetloom.scanner import scan_root
    lib = tmp_path / "My DAZ 3D Library"
    d = lib / "People" / "Genesis 9" / "Clothing" / "OOT" / "Office"
    (d / "Materials").mkdir(parents=True)
    (lib / "data").mkdir()
    sup = lib / "Runtime" / "Support"
    sup.mkdir(parents=True)
    (lib / "Runtime" / "vendorTex").mkdir()
    (sup / "DAZ_3D_101111_dForce_Office_Shorts_and_Shirt_for_Genesis_9.dsx").write_text(REAL_DSX)
    png = bytes.fromhex("89504e470d0a1a0a")
    for f in (d / "Office Shirt.duf", d / "Materials" / "Shirt Color Red.duf"):
        f.write_text('{"asset_info":{"type":"wearable"}}')
        (f.parent / (f.stem + ".png")).write_bytes(png)
        (f.parent / (f.stem + ".tip.png")).write_bytes(png)
        (f.parent / (f.name + ".png")).write_bytes(png)
    # textures in odd places must not turn into materials
    (lib / "Runtime" / "vendorTex" / "skin_basecolor.png").write_bytes(png)
    (lib / "Runtime" / "vendorTex" / "skin_normal.png").write_bytes(png)
    (d / "Materials" / "promo Color Blue.png").write_bytes(png)
    assets = scan_root(str(lib))
    assert sorted(a.type for a in assets) == ["daz", "daz"]
    shirt = next(a for a in assets if a.name.startswith("Office"))
    red = next(a for a in assets if "Red" in a.name)
    assert shirt.preview.endswith(".tip.png") and len(shirt.files) == 4
    assert shirt.meta["product"] == "dForce Office Shorts and Shirt for Genesis 9"
    assert shirt.meta["sku"] == "101111" and shirt.meta["store"] == "DAZ 3D"
    assert shirt.meta["smart"] == "Wardrobe/Shirts" and shirt.meta["category"] == "Wardrobe/Shirt"
    assert shirt.meta["figure"] == "Genesis 9" and shirt.meta["dsx_tags"] == ["office"]
    assert red.subtype == "Material Preset" and red.meta["smart"] == "Materials/Iray/Wardrobe"
    assert red.meta["fits_item"] == shirt.meta["item_id"]
    assert red.meta["figure"] == "Genesis 9"      # from the folder path
