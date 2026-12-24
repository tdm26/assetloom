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
    (root / "data/Vendor").mkdir(parents=True)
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
    (b / "other.png").write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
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
    shirt = next(a for a in assets if a.name == "Office Shirt")
    red = next(a for a in assets if "Red" in a.name)
    assert shirt.preview.endswith(".tip.png") and len(shirt.files) == 4
    assert shirt.meta["product"] == "dForce Office Shorts and Shirt for Genesis 9"
    assert shirt.meta["sku"] == "101111" and shirt.meta["store"] == "DAZ 3D"
    assert shirt.meta["smart"] == "Wardrobe/Shirts" and shirt.meta["category"] == "Wardrobe/Shirt"
    assert shirt.meta["figure"] == "Genesis 9" and shirt.meta["dsx_tags"] == ["office"]
    assert red.subtype == "Material Preset" and red.meta["smart"] == "Materials/Iray/Wardrobe"
    assert red.meta["fits_item"] == shirt.meta["item_id"]
    assert red.meta["fits_name"] == shirt.name
    from assetloom.bridge import make_job
    from types import SimpleNamespace as NS
    job = make_job(NS(id="x", type="daz", subtype=red.subtype, name=red.name, primary_path=red.primary,
                      files=[], maps={}, formats=[], meta=red.meta, dir=""), "daz")
    assert job["asset"]["made_for"] == shirt.name
    assert red.meta["figure"] == "Genesis 9"      # from the folder path


def _real_lib(tmp_path):
    lib = tmp_path / "My DAZ 3D Library"
    d = lib / "People" / "Genesis 9" / "Clothing" / "OOT" / "Office"
    (d / "Materials").mkdir(parents=True)
    (lib / "data").mkdir()
    sup = lib / "Runtime" / "Support"
    sup.mkdir(parents=True)
    (sup / "DAZ_3D_101111_dForce_Office_Shorts_and_Shirt_for_Genesis_9.dsx").write_text(REAL_DSX)
    png = bytes.fromhex("89504e470d0a1a0a")
    for f in (d / "Office Shirt.duf", d / "Materials" / "Shirt Color Red.duf"):
        f.write_text('{"asset_info":{"type":"wearable"}}')
        (f.parent / (f.name + ".png")).write_bytes(png)
    # a Windows-style duplicate without its own picture
    (d / "Office Shirt (2).duf").write_text('{"asset_info":{"type":"wearable"}}')
    return lib


def test_smart_content_made_for_and_lazy_rows(tmp_path):
    from assetloom.scanner import scan_root
    from assetloom.db import Index, LazyRows
    lib = _real_lib(tmp_path)
    assets = scan_root(str(lib))
    dup = next(a for a in assets if a.name.endswith("(2)"))
    assert dup.preview and dup.preview.endswith("Office Shirt.duf.png")   # borrowed picture
    ix = Index(str(tmp_path / "i.sqlite"))
    lid = ix.add_library(str(lib), "DAZ", "daz")
    assert ix.replace_library_assets(lid, assets) == 3
    assert dict(ix.smart_paths()) == {"Wardrobe/Shirts": 2, "Materials/Iray/Wardrobe": 1}   # shirt + its copy
    assert [r.name for r in ix.search('smart:"Materials"')] == ["Office Shirt Color Red"]
    assert [r.name for r in ix.search('smart:"wardrobe/shirts"', hide_copies=True)] == ["Office Shirt"]
    assert ix.search('smart:"Mat"') == []                 # whole path segments only
    shirt = ix.search('smart:"Wardrobe"')[0]
    red = ix.search("red")[0]
    assert [r.name for r in ix.made_for(shirt)] == ["Office Shirt Color Red"]
    assert [r.name for r in ix.made_for(red)] == ["Office Shirt"]
    assert ix.related(shirt)[0].name == "Office Shirt Color Red"
    # plain words find the product name and the DAZ tags (the unlisted copy joined the product)
    assert len(ix.search("dforce shorts")) == 3 and \
        [r.name for r in ix.search("office -red", hide_copies=True)] == ["Office Shirt"]    # not "-2": pytest-2x is in the path
    lazy = ix.search("", lazy=True)
    assert isinstance(lazy, LazyRows) and len(lazy) == 3
    assert [r.id for r in lazy] == [r.id for r in ix.search("")] == [lazy[i].id for i in range(3)]
    assert lazy[-1].id == lazy.ids[-1] and [r.id for r in lazy[1:]] == lazy.ids[1:]


def test_rescan_only_writes_changes(tmp_path):
    from assetloom.scanner import scan_root
    from assetloom.db import Index
    lib = _real_lib(tmp_path)
    ix = Index(str(tmp_path / "i.sqlite"))
    lid = ix.add_library(str(lib), "DAZ", "daz")
    assets = scan_root(str(lib))
    ix.replace_library_assets(lid, assets)
    added = {r[0]: r[1] for r in ix.conn.execute("SELECT id, added FROM assets")}
    ix.set_tags(assets[0].id, "keepme")
    before = ix.conn.total_changes
    ix.replace_library_assets(lid, assets)
    assert ix.conn.total_changes - before <= 1            # only the last_scan stamp
    assets[1].meta["figure"] = "Genesis 8 Female"
    gone = assets.pop()
    ix.replace_library_assets(lid, assets)
    assert ix.get(gone.id) is None and ix.get(assets[1].id).meta["figure"] == "Genesis 8 Female"
    assert {r[0]: r[1] for r in ix.conn.execute("SELECT id, added FROM assets")} == \
        {k: v for k, v in added.items() if k != gone.id}
    assert ix.conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0] == 2
    assert [r.id for r in ix.search("keepme")] == [assets[0].id]


def test_clips_and_videos(tmp_path):
    from PIL import Image
    from assetloom.scanner import scan_root
    from assetloom.db import Index
    from assetloom import thumbs
    lib = tmp_path / "lib"
    walk = lib / "People" / "Genesis 9" / "Poses" / "Walk"
    walk.mkdir(parents=True)
    (lib / "Clips").mkdir()
    for n in ("Walk Cycle", "Run Cycle"):
        (walk / (n + ".duf")).write_text('{"asset_info":{"type":"preset_pose"}}')
    (walk / "Walk Cycle_preview.mp4").write_bytes(b"\x00" * 32)       # belongs to Walk Cycle
    (lib / "Clips" / "turntable.mp4").write_bytes(b"\x00" * 32)
    frames = [Image.new("RGB", (40, 30), c) for c in ((200, 0, 0), (0, 200, 0), (0, 0, 200))]
    frames[0].save(lib / "Clips" / "loop.gif", save_all=True, append_images=frames[1:], duration=80, loop=0)
    assets = scan_root(str(lib))
    by = {a.name: a for a in assets}
    assert sorted((a.type, a.name) for a in assets) == [
        ("daz", "Run Cycle"), ("daz", "Walk Cycle"), ("video", "Loop"), ("video", "Turntable")]
    assert by["Walk Cycle"].meta["clip"].endswith("Walk Cycle_preview.mp4") and "clip" not in by["Run Cycle"].meta
    assert by["Loop"].subtype == "Animated image" and by["Turntable"].subtype == "Clip"
    ix = Index(str(tmp_path / "i.sqlite"))
    ix.replace_library_assets(ix.add_library(str(lib)), assets)
    assert {r.name for r in ix.search("type:clip")} == {"Loop", "Turntable"}
    gif = ix.search("loop")[0]
    out = thumbs.make_thumbnail(gif, str(tmp_path / "t"), 128)
    r, g, b = Image.open(out).convert("RGB").getpixel((64, 64))
    assert max(r, g, b) > 150 and min(r, g, b) < 60          # a real frame, not the grey placeholder
    # a broken video still gets a card (placeholder), it must not raise
    assert os.path.isfile(thumbs.make_thumbnail(ix.search("turntable")[0], str(tmp_path / "t"), 128))


def test_scan_skips_duf_files_dsx_already_describes(tmp_path):
    from assetloom.scanner import scan_root
    lib = _real_lib(tmp_path)
    opened = []
    def reader(p):
        opened.append(os.path.basename(p))
        return {"type": "wearable"}
    assets = scan_root(str(lib), duf_reader=reader)
    assert opened == ["Office Shirt (2).duf"]          # the two product items were not opened
    by = {a.name: a for a in assets}
    assert by["Office Shirt"].subtype == "Wardrobe" and by["Office Shirt Color Red"].subtype == "Material Preset"
    assert by["Office Shirt"].meta["author"] == "outoftouch"
    # scanning the parent folder finds the library root by itself
    opened.clear()
    scan_root(str(tmp_path), duf_reader=reader)
    assert opened == ["Office Shirt (2).duf"]


def test_products_from_folders_for_hand_installed_content(tmp_path):
    from assetloom.scanner import scan_root
    lib = tmp_path / "My DAZ 3D Library"
    (lib / "data").mkdir(parents=True)
    (lib / "Runtime").mkdir()
    files = """People/Genesis 9/Clothing/Vendor/Cool Dress/Cool Dress.duf
People/Genesis 9/Clothing/Vendor/Cool Dress/Materials/Red.duf
People/Genesis 9/Clothing/Vendor/Hot Pants/Hot Pants.duf
People/Genesis 9/Clothing/Lone Jacket/Jacket.duf
People/Genesis 9/Clothing/Lone Jacket/Materials/Iray/Blue.duf
People/Genesis 9/Clothing/Shoes_Folder/Heels_Folder/Ruby Heels/Ruby.duf
People/Genesis 9/Clothing/Shoes_Folder/Heels_Folder/Ruby Heels/Mats/Gold.duf
People/Genesis 9/Clothing/Shoes_Folder/Heels_Folder/Katie Heels/Katie.duf
People/zeppers/LeonG9/Mats/LeonMats.duf
People/zeppers/LeonG9/Clothes/Gloves.duf
People/zeppers/ClaireG8/Claire/Eyes.duf
Environments/Big House/House.duf
Environments/Big House/Props/Chair.duf
People/Genesis 8 Female/Poses/Loose.duf
People/Genesis 9/Make-up-Materials/ChangelingChick/CC Vampire/01 Eyes/01 Bases/A.duf
People/Genesis 9/Make-up-Materials/ChangelingChick/CC Rozalina/Shaping/B.duf
People/Genesis 9/Make-up-Materials/Mattymanx/MMX Eyes/1-Iris Maps/Orange Iris/C.duf
People/Genesis 9/Characters/Top-Used-ItemsG9/SomeVendor/CC Marius/Materials/D.duf
People/Genesis 9/Characters/Top-Used-ItemsG9/SomeVendor/CC Other/Materials/E.duf
People/Genesis 9/Clothing/Aeon Soul/Love2/Iray MATs/Customize/Customize Bra/F.duf
People/Genesis 9/Anatomy/HD_Stuff_Folder/Luth/HD Essentials/Lips Anatomy/G.duf
Vehicles/Polish/Luxury Yacht/Props/H.duf
People/Genesis 8 Female/Poses/Thunder/Expressions/For Her/Hunger/I.duf
People/Genesis 8 Female/Poses/Thunder/Other Pack/J.duf
_CodexDisabled/Repair/backups/People/Genesis 9/Genesis 9.duf""".splitlines()
    for f in files:
        p = lib / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"asset_info":{"type":"wearable"}}')
    got = {os.path.relpath(a.primary, lib).replace(os.sep, "/"): a.meta for a in scan_root(str(lib))}
    prod = {k: v.get("product") for k, v in got.items()}
    assert prod == {
        files[0]: "Cool Dress", files[1]: "Cool Dress", files[2]: "Hot Pants",
        files[3]: "Lone Jacket", files[4]: "Lone Jacket",
        files[5]: "Ruby Heels", files[6]: "Ruby Heels", files[7]: "Katie Heels",
        files[8]: "LeonG9", files[9]: "LeonG9", files[10]: "ClaireG8",
        files[11]: "Big House", files[12]: "Big House", files[13]: None,
        files[14]: "CC Vampire", files[15]: "CC Rozalina", files[16]: "MMX Eyes",
        files[17]: "CC Marius", files[18]: "CC Other", files[19]: "Love2",
        files[20]: "HD Essentials", files[21]: "Luxury Yacht",
        files[22]: "Thunder", files[23]: "Other Pack"}
    assert files[24] not in got                      # parked by a repair tool: not scanned
    assert got[files[14]]["author"] == "ChangelingChick" and got[files[20]]["author"] == "Luth"
    assert got[files[19]]["author"] == "Aeon Soul" and got[files[21]]["author"] == "Polish"
    assert got[files[0]]["author"] == "Vendor" and got[files[8]]["author"] == "zeppers"
    assert "author" not in got[files[5]] and got[files[5]]["product_guess"] is True
    assert got[files[6]]["product_dir"].replace(os.sep, "/").endswith("Heels_Folder/Ruby Heels")
    assert got[files[8]]["figure"] == "Genesis 9" and got[files[10]]["figure"] == "Genesis 8"


def test_poser_support_files_and_duplicate_pictures(tmp_path):
    from assetloom.scanner import scan_root
    lib = tmp_path / "My DAZ 3D Library"
    (lib / "data").mkdir(parents=True)
    morphs = lib / "Runtime" / "Libraries" / "!DAZ" / "Victoria 4" / "Deltas"
    poses = lib / "Runtime" / "Libraries" / "Pose" / "V4 Poses"
    morphs.mkdir(parents=True)
    poses.mkdir(parents=True)
    for i in range(5):
        (morphs / ("InjDeltas.%d.pz2" % i)).write_text("{}")
    for n in ("Seated 03.pz2", "Seated 03 (2).pz2", "Standing.pz2"):
        (poses / n).write_text("{}")
    (poses / "Seated 03.png").write_bytes(bytes.fromhex("89504e470d0a1a0a"))
    got = {a.name: a for a in scan_root(str(lib))}
    assert sorted(got) == ["Seated 03", "Seated 03 (2)", "Standing"]          # no morph data files
    assert got["Seated 03 (2)"].preview == got["Seated 03"].preview and got["Standing"].preview is None
    assert len(scan_root(str(lib), include_dsf=True)) == 8                      # still there on request


def test_installed_daz_scripts_follow_app_version(tmp_path):
    from assetloom import services, __version__
    src = os.path.join(os.path.dirname(__file__), "..", "hosts", "daz")
    dest = tmp_path / "Lib" / "Scripts" / "AssetLoom"
    assert services.installed_daz_script_version(str(dest)) is None
    assert services.refresh_daz_scripts(src, [str(dest)]) == [] and not dest.exists()   # never installs by itself
    services.build_daz_scripts(src, str(dest), home="C:/h")
    assert services.installed_daz_script_version(str(dest)) == __version__
    assert services.refresh_daz_scripts(src, [str(dest)]) == []
    f = dest / "AssetLoom Browser.dsa"
    f.write_text(f.read_text(encoding="utf-8").replace('AL_VERSION = "%s"' % __version__, 'AL_VERSION = "0.5.2"'),
                 encoding="utf-8")
    assert services.refresh_daz_scripts(src, [str(dest), str(dest)]) == [str(dest)]
    assert services.installed_daz_script_version(str(dest)) == __version__


def test_duplicate_copies_are_flagged_and_can_be_hidden(tmp_path):
    from assetloom.scanner import scan_root
    from assetloom.db import Index
    lib = _real_lib(tmp_path)
    assets = scan_root(str(lib))
    dup = next(a for a in assets if a.name.endswith("(2)"))
    assert dup.meta["copy_of"].endswith("Office Shirt.duf")
    # the copy is the same content: category, Smart Content path and figure come along
    assert dup.subtype == "Wardrobe" and dup.meta["smart"] == "Wardrobe/Shirts" and dup.meta["figure"] == "Genesis 9"
    ix = Index(str(tmp_path / "i.sqlite"))
    lid = ix.add_library(str(lib), "DAZ", "daz")
    ix.replace_library_assets(lid, assets)
    assert ix.copy_count() == 1 and len(ix.search("")) == 3
    assert len(ix.search("", hide_copies=True)) == 2 and len(ix.search("", hide_copies=True, lazy=True)) == 2
    assert [r.name for r in ix.search("is:copy", hide_copies=True)] == ["Office Shirt (2)"]
    assert len(ix.search("-is:copy")) == 2
    ix.replace_library_assets(lid, [a for a in assets if a is not dup])
    assert ix.copy_count() == 0


def test_sidebar_counts_follow_hidden_copies(tmp_path):
    from assetloom.scanner import scan_root
    from assetloom.db import Index
    lib = _real_lib(tmp_path)
    ix = Index(str(tmp_path / "i.sqlite"))
    lid = ix.add_library(str(lib), "DAZ", "daz")
    ix.replace_library_assets(lid, scan_root(str(lib)))
    assert ix.counts() == {"daz": 3} and dict(ix.subtypes("daz"))["Wardrobe"] == 2
    ix.hide_copies = True
    assert ix.counts() == {"daz": 2} and dict(ix.subtypes("daz")) == {"Wardrobe": 1, "Material Preset": 1}
    assert dict(ix.smart_paths())["Wardrobe/Shirts"] == 1
    assert dict(ix.daz_groups("figure")) == {"Genesis 9": 2}
    assert dict(ix.daz_groups("product")) == {"dForce Office Shorts and Shirt for Genesis 9": 2}
    assert sum(ix.dir_counts(lid).values()) == 2
    assert ix.category_details("daz")["Wardrobe"] == [("Wardrobe/Shirt", 1)]


def test_same_product_for_two_figures_gets_two_named_cards(tmp_path):
    from assetloom.ui.main_window import group_products
    from assetloom.db import Row
    def row(i, fig, d):
        return Row(id=i, library_id=1, type="daz", subtype="Wardrobe", name="Top", dir=d, primary_path=d + "/Top.duf",
                   files=[], maps={}, formats=[], exts=[], preview=None, resolution="", size=1, mtime=1,
                   meta={"product": "Love2", "product_guess": True, "product_dir": d, "figure": fig},
                   favorite=False, tags="", rating=0)
    cards = group_products([row("a", "Genesis 9", "/l/G9/Love2"), row("b", "Genesis 8 Female", "/l/G8F/Love2"),
                            row("c", "Genesis 9", "/l/G9/Love2")])
    assert sorted(c.name for c in cards) == ["Love2 (Genesis 8 Female)", "Love2 (Genesis 9)"]


def test_same_library_in_two_places_is_shown_once(tmp_path):
    from assetloom.db import Index
    from assetloom.services import rescan_library as scan_library
    for root in ("drive", "server"):
        for i in range(30):
            p = tmp_path / root / "Lib" / "People" / "Genesis 9" / "Poses" / "Pack" / ("Pose %d.duf" % i)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('{"asset_info":{"type":"preset_pose"}}')
        (tmp_path / root / "Lib" / "Runtime").mkdir()
    ix = Index(str(tmp_path / "db.sqlite"))
    a = ix.add_library(str(tmp_path / "drive" / "Lib"))
    b = ix.add_library(str(tmp_path / "server" / "Lib"))
    scan_library(ix, a); scan_library(ix, b)
    assert len(ix.search("", hide_copies=True)) == 60
    found = ix.detect_mirrors()
    assert len(found) == 1 and found[0][0].endswith(os.path.join("server", "Lib"))
    assert ix.detect_mirrors() == []                       # only reported once
    rows = ix.search("", hide_copies=True)
    assert len(rows) == 30 and {r.library_id for r in rows} == {a}
    assert len(ix.search("")) == 60                        # still there when copies are shown
    scan_library(ix, b)                                    # a rescan keeps the copy hidden
    assert len(ix.search("", hide_copies=True)) == 30
    ix.set_main_library(b)
    assert {r.library_id for r in ix.search("", hide_copies=True)} == {b}
    ix.remove_library(b)                                   # main gone: the other shows again
    assert {r.library_id for r in ix.search("", hide_copies=True)} == {a}


def test_names_sort_by_letters_and_store_urls_are_names(tmp_path):
    from assetloom.db import Index
    from assetloom.services import rescan_library
    from assetloom.dazmeta import _store_name
    for n in ("!", "!Read Me", "_Zeta", "Alpha", "beta"):
        p = tmp_path / "Lib" / "Props" / (n + ".duf")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"asset_info":{"type":"prop"}}')
    ix = Index(str(tmp_path / "db.sqlite"))
    rescan_library(ix, ix.add_library(str(tmp_path / "Lib")))
    assert [r.name for r in ix.search("", sort="name")] == ["Alpha", "Beta", "!Read Me", "Zeta", "!"]
    assert "ix_assets_sortname" in " ".join(str(tuple(r)) for r in ix.conn.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM assets a ORDER BY " + __import__("assetloom.db").db.NAME_ORDER))
    assert _store_name("https://www.renderhub.com/x") == "RenderHub"
    assert _store_name("DAZ_3D") == "DAZ 3D" and _store_name("Daz_IMC") == "Daz_IMC"


def test_watcher_ignores_reads_and_skips_big_network_libraries(tmp_path, monkeypatch):
    import time, types
    from assetloom import watcher as W
    old = tmp_path / "old.duf"; old.write_text("x"); os.utime(old, (time.time(), time.time() - 3600))
    new = tmp_path / "new.duf"; new.write_text("x")
    assert W.really_modified(str(new)) and not W.really_modified(str(old))
    w = W.LibraryWatcher(lambda i: None)
    if not w.available:
        return
    h = w._handler(7)
    ev = lambda kind, p, d=False: types.SimpleNamespace(event_type=kind, src_path=str(p), is_directory=d)
    h.on_any_event(ev("modified", old)); h.on_any_event(ev("modified", tmp_path, True))
    assert w._pending == {}                       # only read, or just the folder around it
    h.on_any_event(ev("modified", new)); assert 7 in w._pending
    w._pending.clear(); h.on_any_event(ev("created", old)); assert 7 in w._pending
    monkeypatch.setattr(W, "is_network_path", lambda p: True)
    w2 = W.LibraryWatcher(lambda i: None, poll_interval=3600)
    assert w2.start([(1, str(tmp_path), 500000)]) == 0 and w2.skipped == [str(tmp_path)]
    w2.stop()


def test_manual_gifs_skipped_wal_limited_and_slow_steps_logged(tmp_path, monkeypatch):
    from assetloom.db import Index
    from assetloom import applog, config
    lib = tmp_path / "Lib"
    for f in ("DAZStudio4.5+ SDK/docs/qt/images/flickable.gif", "Documents/Documentation/Tutorial.mp4",
              "People/Genesis 9/Poses/Walk/Walk.gif"):
        (lib / f).parent.mkdir(parents=True, exist_ok=True); (lib / f).write_bytes(b"GIF89a")
    names = {a.name for a in scan_root(str(lib)) if a.type == "video"}
    assert names == {"Tutorial", "Walk"}
    ix = Index(str(tmp_path / "db.sqlite"))
    assert ix.conn.execute("PRAGMA journal_size_limit").fetchone()[0] == 64 * 1024 * 1024
    ix.add_library(str(lib)); ix.checkpoint()
    assert os.path.getsize(str(tmp_path / "db.sqlite") + "-wal") == 0
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    with applog.timed("quick"):
        pass
    with applog.timed("sidebar", slow=0.0):
        pass
    text = open(applog.path()).read()
    assert "sidebar" in text and "quick" not in text


def test_sidebar_counts_are_cached_until_a_scan_changes_something(tmp_path):
    from assetloom.db import Index
    from assetloom.services import rescan_library
    lib = tmp_path / "Lib"
    for n in ("A", "B"):
        p = lib / "Props" / (n + ".duf"); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"asset_info":{"type":"prop"}}')
    ix = Index(str(tmp_path / "db.sqlite")); lid = ix.add_library(str(lib))
    rescan_library(ix, lid)
    assert ix.counts() == {"daz": 2} and dict(ix.subtypes("daz")) == {"Prop": 2}
    calls = []
    real = ix._counts
    ix._counts = lambda: calls.append(1) or real()
    assert ix.counts() == {"daz": 2} and calls == []            # from the cache
    ix2 = Index(str(tmp_path / "db.sqlite"))                     # also after a restart
    ix2._counts = lambda: 1 / 0
    assert ix2.counts() == {"daz": 2}
    (lib / "Props" / "C.duf").write_text('{"asset_info":{"type":"prop"}}')
    rescan_library(ix, lid)
    assert ix.counts() == {"daz": 3} and calls == [1]            # a scan makes it count again
    assert sum(ix.dir_counts(lid).values()) == 3
    ix.warm_counts(); calls.clear()
    ix.hide_copies = True
    assert ix.counts() == {"daz": 3} and calls == []            # both settings were warmed


def test_start_view_list_is_cached_until_a_scan(tmp_path):
    from PIL import Image
    from assetloom.db import Index
    from assetloom.scanner import scan_root
    root = tmp_path / "L"; root.mkdir()
    def put(*names):
        for n in names:
            Image.new("RGB", (8, 8), "red").save(root / (n + ".png"))
        ix.replace_library_assets(lib, scan_root(str(root)))
    ix = Index(str(tmp_path / "c.sqlite"))
    lib = ix.add_library(str(root))
    put("bravo", "alpha")
    first = ix.search(lazy=True, hide_copies=True)
    assert [r.name for r in first[:]] == ["Alpha", "Bravo"]
    n = ix.conn.execute("SELECT COUNT(*) FROM count_cache WHERE key LIKE 'ids|name%'").fetchone()[0]
    assert n == 1
    assert ix.search(lazy=True, hide_copies=True).ids == first.ids
    assert ix.search(lazy=True, hide_copies=False).ids == first.ids      # own entry
    # a filtered search is never served from the kept list
    assert [r.name for r in ix.search("alpha", lazy=True, hide_copies=True)[:]] == ["Alpha"]
    put("charlie")
    assert [r.name for r in ix.search(lazy=True, hide_copies=True)[:]] == ["Alpha", "Bravo", "Charlie"]


def _make_rsr(path, w=91, h=91, rgb=(200, 40, 10)):
    """A Poser 4 style thumbnail: Mac resource file with one 32-bit packed PICT."""
    import struct
    def run(v, n):                      # PackBits run of n equal bytes
        out = b""
        while n:
            k = min(n, 128)
            out += (bytes([257 - k, v]) if k > 1 else bytes([0, v]))
            n -= k
        return out
    row = run(0, w) + run(rgb[0], w) + run(rgb[1], w) + run(rgb[2], w)
    rect = struct.pack(">4h", 0, 0, h, w)
    pix = (struct.pack(">IH", 0xFF, 0x8000 | (w * 4)) + rect +
           struct.pack(">HHIIIHHHHIII", 0, 4, 0, 0x480000, 0x480000, 16, 32, 4, 8, 0, 0, 0) +
           rect + rect + struct.pack(">H", 0x40) +
           b"".join(struct.pack(">H", len(row)) + row for _ in range(h)))
    pict = (struct.pack(">H", 0) + rect + b"\x00\x11\x02\xff" + struct.pack(">H", 0x0C00) + b"\0" * 24 +
            struct.pack(">HH", 1, 10) + rect + struct.pack(">H", 0x9A) + pix)
    pict += b"\0" * (len(pict) % 2) + struct.pack(">H", 0xFF)
    data = struct.pack(">I", len(pict)) + pict
    head = struct.pack(">IIII", 0x100, 0x100 + len(data), len(data), 0x3A)
    with open(path, "wb") as f:
        f.write(head + b"\0" * (0x100 - len(head)) + data + b"\0" * 0x3A)


def test_old_poser_rsr_thumbnail_is_read_and_used(tmp_path):
    from assetloom import thumbs
    from assetloom.db import Index
    from assetloom.rsr import read_rsr
    from assetloom.scanner import scan_root
    d = tmp_path / "L" / "Runtime" / "Libraries" / "Pose" / "Old"
    d.mkdir(parents=True)
    (d / "Wave.pz2").write_text("{ version { number 4 } }")
    (d / "Bow.pz2").write_text("{ version { number 4 } }")
    ix = Index(str(tmp_path / "r.sqlite"))
    lib = ix.add_library(str(tmp_path / "L"))
    ix.replace_library_assets(lib, scan_root(str(tmp_path / "L")))
    wave = [r for r in ix.search("wave")][0]
    assert not wave.preview
    td = str(tmp_path / "thumbs")
    old = thumbs.make_thumbnail(wave, td, 96)            # a placeholder
    assert os.path.isfile(old)

    _make_rsr(str(d / "Wave.rsr"))
    assert (d / "Wave.rsr").read_bytes()[:4] == b"\x00\x00\x01\x00"
    img = read_rsr(str(d / "Wave.rsr"))
    assert img.size == (91, 91) and img.getpixel((45, 45)) == (200, 40, 10)
    assert read_rsr(str(d / "Wave.pz2")) is None         # not a picture: no error

    ix.replace_library_assets(lib, scan_root(str(tmp_path / "L")))
    wave = [r for r in ix.search("wave")][0]
    assert wave.preview.lower().endswith("wave.rsr")
    assert ix.picture_changed == {wave.id}                # only the item that got a picture
    assert thumbs.drop_for(td, ix.picture_changed) == 1 and not os.path.exists(old)
    from PIL import Image
    px = Image.open(thumbs.make_thumbnail(wave, td, 96)).convert("RGB").getpixel((48, 48))
    assert px[0] > 170 and px[1] < 70 and px[2] < 40


def test_watcher_ignores_wrong_clock_files_and_keeps_samples(tmp_path):
    from assetloom.watcher import LibraryWatcher, really_modified
    f = tmp_path / "a.duf"; f.write_text("x")
    assert really_modified(str(f))
    os.utime(f, (time.time() + 86400 * 400,) * 2)        # dated next year: read, not written
    assert not really_modified(str(f))
    os.utime(f, (time.time() - 3600,) * 2)
    assert not really_modified(str(f))
    w = LibraryWatcher(lambda i: None)
    for n in range(5):
        w.touch(7, "created /lib/x%d.duf" % n)
    assert w.take_samples(7) == ["created /lib/x0.duf", "created /lib/x1.duf", "created /lib/x2.duf"]
    assert w.take_samples(7) == []


def test_scan_reports_how_much_changed_and_lazy_search_keeps_order(tmp_path):
    from PIL import Image
    root = tmp_path / "L"; root.mkdir()
    for n in ("Zed", "_Alpha", "mid", "Beta 2", "beta 10"):
        Image.new("RGB", (8, 8), "red").save(root / (n + ".png"))
    ix = Index(str(tmp_path / "d.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert ix.last_diff == 5
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert ix.last_diff == 0                              # nothing new: no redraw, no warm-up
    os.remove(root / "mid.png")
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert ix.last_diff == 1
    for sort in ("name", "newest", "size"):
        for text in ("", "beta"):
            plain = [r.id for r in ix.search(text, sort=sort)]
            assert ix.search(text, sort=sort, lazy=True).ids == plain
    assert ix.search("nothing-like-this", lazy=True).ids == []


def test_hidden_copy_of_a_library_is_not_analysed_again(tmp_path):
    from PIL import Image
    ix = Index(str(tmp_path / "m.sqlite"))
    libs = []
    for name in ("Main", "Copy"):
        root = tmp_path / name; root.mkdir()
        for n in ("One", "Two"):
            Image.new("RGB", (8, 8), "red").save(root / (n + ".png"))
        libs.append(ix.add_library(str(root)))
        ix.replace_library_assets(libs[-1], scan_root(str(root)))
    assert len(ix.unanalyzed_ids()) == 4
    ix.conn.execute("UPDATE libraries SET mirror_of=? WHERE id=?", (libs[0], libs[1])); ix.conn.commit()
    todo = ix.get_many(ix.unanalyzed_ids())
    assert len(todo) == 2 and {r.library_id for r in todo} == {libs[0]}


def test_watcher_ignores_read_only_attribute_events(tmp_path):
    from watchdog.events import FileCreatedEvent, FileSystemEvent
    from assetloom.watcher import LibraryWatcher
    w = LibraryWatcher(lambda i: None)
    h = w._handler(3)
    ev = FileSystemEvent(str(tmp_path / "Pose.tip.png")); ev.event_type = "attrib"
    h.dispatch(ev)
    assert not w._pending                      # a file that was only read
    h.dispatch(FileCreatedEvent(str(tmp_path / "New.duf")))
    assert 3 in w._pending and w.take_samples(3)[0].startswith("created ")


def test_vendor_morph_data_folders_are_not_content(tmp_path):
    from PIL import Image
    lib = tmp_path / "L" / "Runtime" / "Libraries"
    data = lib / "!3DUniverse" / "K4"; data.mkdir(parents=True)
    for n in ("InjDeltas.head", "InjDeltas.chest"):
        (data / (n + ".pz2")).write_text("{}")
    shown = lib / "!Vendor" / "Poses"; shown.mkdir(parents=True)
    (shown / "Wave.pz2").write_text("{}"); Image.new("RGB", (8, 8)).save(shown / "Wave.png")
    plain = lib / "Pose" / "NoPics"; plain.mkdir(parents=True)
    (plain / "Sit.pz2").write_text("{}")
    names = sorted(a.name for a in scan_root(str(tmp_path / "L")) if a.type == "poser")
    assert names == ["NoPics Sit", "Wave"]
    assert len([a for a in scan_root(str(tmp_path / "L"), include_dsf=True) if a.type == "poser"]) == 4


def test_made_for_name_is_the_item_and_the_same_on_every_scan():
    import random
    from assetloom.scanner import Asset, name_made_for
    def make():
        mk = lambda name, ct, item=None, fits=None: Asset(
            type="daz", name=name, root="/l", dir="/l/p", primary="/l/p/%s.duf" % name,
            meta={k: v for k, v in (("content_type", ct), ("item_id", item), ("fits_item", fits)) if v})
        return [mk("RFMP HELMET", "Prop/Head", "/P/Helmet", "/P/Helmet"),
                mk("RFMP HELMET HOLD GENESIS 8 FEMALE", "Preset/Pose", "/P/Helmet", "/P/Helmet"),
                mk("RFMP HELMET HOLD GENESIS 3 MALE", "Preset/Pose", "/P/Helmet", "/P/Helmet"),
                mk("Helmet Red", "Preset/Materials", None, "/P/Helmet")]
    seen = set()
    for seed in range(6):
        rows = make(); random.Random(seed).shuffle(rows)
        name_made_for(rows)
        by = {a.name: a.meta.get("fits_name") for a in rows}
        assert by["Helmet Red"] == "RFMP HELMET" and by["RFMP HELMET HOLD GENESIS 3 MALE"] == "RFMP HELMET"
        assert by["RFMP HELMET"] is None                 # the item is not "made for" itself
        seen.add(tuple(sorted(by.items(), key=str)))
    assert len(seen) == 1


def test_made_for_means_the_item_for_the_same_figure():
    """The product file of a Genesis 9 material often names the Genesis 8 item (Tracy Flat Sandals)."""
    from assetloom.scanner import Asset, name_made_for
    def mk(name, sub, figure, item=None, fits=None, product="Flat Sandals"):
        return Asset(type="daz", subtype=sub, name=name, root="/l", dir="/l/p", primary="/l/p/%s.duf" % name, meta={
            k: v for k, v in (("item_id", item), ("fits_item", fits), ("figure", figure), ("product", product)) if v})
    rows = [mk("Sandals G8F", "Wardrobe", "Genesis 8 Female", "/S/Sandals"),
            mk("Sandals for Genesis 9", "Wardrobe", "Genesis 9", "/S/Sandals 9"),
            mk("Sandals G3", "Wardrobe", "Genesis 3 Female", product="Another"),
            mk("Red G9", "Material Preset", "Genesis 9", fits="/S/Sandals"),
            mk("Red G8.1", "Material Preset", "Genesis 8.1 Female", fits="/S/Sandals"),
            mk("Red G3", "Material Preset", "Genesis 3 Female", fits="/S/Sandals"),
            mk("Red", "Material Preset", None, fits="/S/Sandals")]
    name_made_for(rows)
    got = {a.name: (a.meta.get("fits_name"), a.meta.get("fits_path")) for a in rows if a.subtype != "Wardrobe"}
    assert got == {"Red G9": ("Sandals for Genesis 9", "/l/p/Sandals for Genesis 9.duf"),
                   "Red G8.1": ("Sandals G8F", None), "Red": ("Sandals G8F", None),
                   "Red G3": ("Sandals G8F", None)}      # another product's sandals are not meant
    rows[1].meta["figure"] = "Genesis 8 Male"            # that item is gone: the old answer comes back
    name_made_for(rows)
    assert rows[3].meta["fits_name"] == "Sandals G8F" and "fits_path" not in rows[3].meta


def test_the_daz_browser_loads_the_item_for_the_same_figure(tmp_path):
    from assetloom import services
    from assetloom.db import Index
    from assetloom.scanner import Asset
    ix = Index(str(tmp_path / "l.sqlite"))
    lib = ix.add_library(str(tmp_path), "L", "daz")
    d = str(tmp_path)
    def mk(name, sub, **meta):
        return Asset(type="daz", subtype=sub, name=name, root=d, dir=d, primary=os.path.join(d, name + ".duf"), meta=meta)
    ix.replace_library_assets(lib, [
        mk("Sandals G8", "Wardrobe", item_id="/S/Sandals", figure="Genesis 8 Female"),
        mk("Sandals G9", "Wardrobe", item_id="/S/Sandals 9", figure="Genesis 9"),
        mk("Red G9", "Material Preset", fits_item="/S/Sandals", fits_name="Sandals G9",
           fits_path=os.path.join(d, "Sandals G9.duf"), figure="Genesis 9"),
        mk("Red G8", "Material Preset", fits_item="/S/Sandals", fits_name="Sandals G8", figure="Genesis 8 Female")])
    data = json.load(open(services.export_daz_index(ix, str(tmp_path / "i.json"), str(tmp_path / "t"))))
    got = {data["rows"][int(i)][0]: data["rows"][x["base"]][0] for i, x in data["extra"].items() if "base" in x}
    assert got == {"Red G9": "Sandals G9", "Red G8": "Sandals G8"}
    red = next(r for r in ix.search("red g9") if r.name == "Red G9")
    assert [r.name for r in ix.made_for(red)][0] == "Sandals G9"


def test_the_people_folder_says_the_figure():
    f = dazmeta.figure_of_shelf
    outfit = "People/Genesis 8 Female/Clothing/DC/Urban Outfit for Genesis 9, 8.1 and 8 Female/"
    assert dazmeta.figure_from_text(outfit + "UF Boots.duf") == "Genesis 9"           # what it was filed under
    assert f(outfit + "UF Boots.duf", "Genesis 9") == "Genesis 8 Female"
    assert f(outfit.replace("/", "\\") + "UF Boots G8.duf", "Genesis 9") == "Genesis 8 Female"
    assert f(outfit + "UF Boots.duf", "Genesis 8.1 Female") is None                   # fits both
    assert f(outfit + "UF Boots.duf", None) is None
    assert f("People/Genesis 3 Male/Accessories/Liam/Hat Genesis 3 Female.duf", "Genesis 3 Female") is None
    assert f("Props/Chair/Chair.duf", "Genesis 9") is None


def test_products_are_not_called_after_a_figure():
    from types import SimpleNamespace as NS
    root = "/l"
    files = ["Scene Builder/People/Genesis 8 Male/Anatomy/T3D/USM 2/Tip.duf",       # unpacked one folder too deep
             "Scene Builder/People/Genesis 8 Male/Anatomy/T3D/USM 3/Tip.duf",
             "Props/IronStraddle/G8F/Seat.duf", "Props/IronStraddle/Object/G9F/Seat.duf",
             "Shaders/Convert It/Genesis 8.1/Mouth.duf", "People/Genesis 9/Clothing/Vendor/Cool Dress/Mats/Red.duf"]
    items = [NS(type="daz", primary=root + "/" + f, dir=root + "/" + f.rpartition("/")[0], meta={}) for f in files]
    old, dazmeta.daz_root_of = dazmeta.daz_root_of, lambda p, r: root
    try:
        dazmeta.infer_folder_products(items, root)
    finally:
        dazmeta.daz_root_of = old
    got = [a.meta.get("product") for a in items]
    assert got[:3] == ["USM 2", "USM 3", "IronStraddle"] and got[4:] == ["Convert It", "Cool Dress"], got


def test_card_title_number_names():
    from assetloom.ui.main_window import card_title
    assert card_title("01", "Stylized Walking Poses") == "Stylized Walking Poses 01"
    assert card_title("12b", "Flirty") == "Flirty 12b"
    assert card_title("01", None) == "01"
    assert card_title("Breast Shape", "Anything") == "Breast Shape"
    assert card_title("007 Adult Animation", "X") == "007 Adult Animation"


def test_adult_words():
    from assetloom.adult import is_adult as a, mark
    assert a("AdultDazAnimation") and a("Golden Palace G8F") and a("x", "Renderotica")
    assert a("People/Genesis 9/Poses/Nude Beach/01.duf")
    for yes in ("Breast Shape", "Nipples Size", "Butt Lift", "People/Genesis 8 Female/Anatomy/X/a.duf"):
        assert a(yes), yes
    for ok in ("Essex House", "Cocktail Dress", "Button Shirt", "Titan Armor", "Glass Bottle", "Analog Clock", "Genesis 9 Hands", "Titan Assets",
               "MUA Full Look 017 Orange Nude", "Flats Acc Strap Only"):
        assert not a(ok), ok
    # a pack where most items say so marks the plainly named ones in it too
    items = [("a%d" % i, "People/G9/Poses/Vendor/Pack/Sex pose %d.duf" % i) for i in range(4)]
    items += [("b%d" % i, "People/G9/Poses/Vendor/Pack/0%d.duf" % i) for i in range(3)]
    items += [("c%d" % i, "People/G9/Poses/Other/Walk/0%d.duf" % i) for i in range(6)]
    got = mark(items)
    assert {"a0", "b0", "b2"} <= got and not any(i.startswith("c") for i in got)


def test_adult_filter(tmp_path):
    import os
    from assetloom.db import Index
    root = tmp_path / "lib"
    for rel in ("People/Genesis 9/Poses/V/Sex Poses/one.duf", "People/Genesis 9/Poses/V/Walk/two.duf",
                "People/Genesis 9/Poses/V/Walk/three.duf"):
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('{"asset_info":{"type":"preset_pose"}}')
    ix = Index(str(tmp_path / "db.sqlite"))
    lib = ix.add_library(str(root))
    ix.replace_library_assets(lib, scan_root(str(root)))
    names = lambda mode: sorted(r.name.lower() for r in ix.search(adult=mode, lazy=True))
    assert names(None) == ["one", "three", "two"]
    assert names("hide") == ["three", "two"] and names("only") == ["one"]
    two = [r for r in ix.search() if r.name.lower() == "two"][0]
    ix.set_adult(two.id, True)
    assert names("only") == ["one", "two"] and names("hide") == ["three"]
    ix.set_adult(two.id, None)
    assert names("only") == ["one"]
    ix.replace_library_assets(lib, scan_root(str(root)))
    assert ix.last_diff == 0 and names("only") == ["one"]


def test_count_line_under_the_grid():
    from assetloom.ui.main_window import count_text
    assert count_text((24, 35), 35056) == "Showing 25 \u2013 36 of 35,056 items"
    assert count_text((0, 5), 6) == "Showing all 6 items"
    assert count_text((0, 0), 1) == "Showing all 1 item"
    assert count_text((0, 1 << 30), 0) == "No items to show"
    assert count_text((0, 1 << 30), 250000) == "250,000 items"
    assert count_text((2, 3), 10, "product") == "Showing 3 \u2013 4 of 10 products"
