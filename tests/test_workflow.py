"""0.9: forgiving search, zip installs with undo, scene contents, owned check, backups."""
import gzip
import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest

from assetloom import backup, bases, config, missing, owned, sceneuse, spelling, zipinstall
from assetloom.db import Index
from assetloom.scanner import scan_root


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    return tmp_path


def _duf(kind="wearable", **scene):
    return json.dumps({"asset_info": {"type": kind}, "scene": scene})


def _lib(tmp, names, root="DAZ"):
    base = tmp / root / "People/Genesis 9/Clothing/V"
    for n in names:
        (base / n).mkdir(parents=True, exist_ok=True)
        (base / n / (n + ".duf")).write_text(_duf())
    idx = Index(str(tmp / "db.sqlite"))
    lib = idx.add_library(str(tmp / root), kind="daz")
    idx.replace_library_assets(lib, scan_root(str(tmp / root)))
    return idx, lib


def _names(rows):
    return sorted(r.name for r in rows)


# ------------------------------------------------------------------ search
def test_other_spellings_are_found(tmp_path):
    idx, _ = _lib(tmp_path, ["Sci-Fi Suit", "SciFi Boots", "Sci Fi Helmet", "Swim Suit Red", "Swimsuit Blue",
                             "Leather Boot", "Summer Dress"])
    for q in ("scifi", "sci-fi", "sci fi", "Sci-Fi"):
        assert _names(idx.search(q)) == ["Sci Fi Helmet", "Sci Fi Suit", "SciFi Boots"], q
    assert _names(idx.search("swimsuit")) == _names(idx.search("swim suit")) == ["Swim Suit Red", "Swimsuit Blue"]
    assert _names(idx.search("boots")) == ["Leather Boot", "SciFi Boots"]
    assert _names(idx.search("dresses")) == ["Summer Dress"]
    assert _names(idx.search("boots -scifi")) == ["Leather Boot"]
    assert _names(idx.search('"swim suit"')) == ["Swim Suit Red"]          # quotes stay exact
    assert _names(idx.search("summer leather")) == []


@pytest.mark.parametrize("q", ["a", "-", "'", "it's", "(", "x*", "AND", "OR NOT", "near(a b)", "__", "8.1", "\u00e9t\u00e9", 'a"b'])
def test_odd_searches_do_not_fail(tmp_path, q):
    idx, _ = _lib(tmp_path, ["Coat"])
    idx.search(q)
    idx.corrected(q)


def test_typing_mistakes(tmp_path):
    idx, _ = _lib(tmp_path, ["Leather Boots", "Summer Dress", "Gothic Corset"])
    assert idx.corrected("leahter boots") == "leather boots"
    assert idx.corrected("type:daz gothc corsett") == "type:daz gothic corset"
    assert idx.corrected("leather") == ""            # found: nothing to correct
    assert idx.corrected("qqqqzzzz") == ""
    # one product has the same typing mistake in its name
    idx, _ = _lib(tmp_path / "b", ["Leahter Bag"] + ["Leather Belt %d" % i for i in range(60)])
    assert idx.corrected("leahter") == "leather"
    assert spelling.distance("abcd", "abdc", 2) == 1 and spelling.distance("abcd", "wxyz", 2) == 3


def test_added_filter(tmp_path):
    idx, _ = _lib(tmp_path, ["Old", "New"])
    idx.conn.execute("UPDATE assets SET added = added - 864000 WHERE name='Old'")
    assert _names(idx.search("added:1d")) == ["New"]
    assert [r.name for r in idx.search(sort="added")] == ["New", "Old"]


# ------------------------------------------------------------------ zips
def _zip(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, c in files.items():
            z.writestr(n, c)
    return str(path)


DSX = '<ProductSupplement><ProductName VALUE="Winter &amp; Coat"/></ProductSupplement>'
DAZ = {"data/V/Coat/coat.dsf": "g" * 50, "Runtime/Textures/V/Coat/c.jpg": "t" * 80,
       "People/Genesis 9/Clothing/V/Coat/Coat.duf": _duf()}


@pytest.mark.parametrize("head", ["", "Content/", "My Library/", "Some Pack v2/Content/", "Poses/"])
def test_zip_layouts(tmp_path, head):
    files = {head + k: v for k, v in DAZ.items()}
    files["readme.txt"] = "hello"
    files["__MACOSX/data/x.dsf"] = "junk"
    p = zipinstall.read_zip(_zip(tmp_path / "IM00012345-01_WinterCoat.zip", files))
    assert p.kind == "daz", p.problem
    assert sorted(e.rel for e in p.entries) == sorted(DAZ)
    assert p.skipped == ["readme.txt"] and p.name == "Winter Coat"


def test_zip_with_product_file_and_own_folders(tmp_path):
    files = {"Content/" + k: v for k, v in DAZ.items()}
    files.update({"Supplement.dsx": DSX, "Manifest.dsx": "<x/>", "Content/My Yachts/V/Boat.duf": _duf("prop"),
                  "Content/My Yachts/V/Boat.duf.png": "p", "Content/Promo/a.jpg": "x"})
    p = zipinstall.read_zip(_zip(tmp_path / "a.zip", files))
    assert p.name == "Winter & Coat"
    rels = {e.rel for e in p.entries}
    assert "My Yachts/V/Boat.duf.png" in rels and not any(r.startswith("Promo") for r in rels)


def test_zip_in_zip_other_content_and_bad_files(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        for k, v in DAZ.items():
            z.writestr("Content/" + k, v)
    p = zipinstall.read_zip(_zip(tmp_path / "bundle.zip", {"part1.zip": inner.getvalue(), "readme.txt": "x"}))
    assert p.kind == "daz" and len(p.entries) == 3
    p = zipinstall.read_zip(_zip(tmp_path / "oak_wood.zip", {"oak_color.jpg": "x", "oak_normal.jpg": "x"}))
    assert p.kind == "other" and {e.rel for e in p.entries} == {"oak wood/oak_color.jpg", "oak wood/oak_normal.jpg"}
    p = zipinstall.read_zip(_zip(tmp_path / "parts.zip", {"data/V/P/z.dsf": "x", "part2.zip": inner.getvalue()}))
    assert len(p.entries) == 4 and {e.inner for e in p.entries} == {"", "part2.zip"}
    (tmp_path / "broken.zip").write_bytes(b"PK\x03\x04 half")
    for path in (str(tmp_path / "broken.zip"), str(tmp_path / "gone.zip"),
                 _zip(tmp_path / "docs.zip", {"a.pdf": "x"})):
        p = zipinstall.read_zip(path)
        assert p.kind == "bad" and p.problem


@pytest.mark.parametrize("evil", ["data/../../evil.dsf", "data/V/con.dsf", "data/V/a:b.dsf"])
def test_zip_cannot_write_outside(tmp_path, evil):
    p = zipinstall.read_zip(_zip(tmp_path / "evil.zip", dict(DAZ, **{evil: "x"})))
    assert p.kind == "bad" and "not allowed" in p.problem and not p.entries


def _tree(root):
    return {os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/"): open(os.path.join(d, f)).read()
            for d, _s, fs in os.walk(root) for f in fs}


def test_install_status_and_undo(home):
    root = home / "lib"
    (root / "Runtime/textures").mkdir(parents=True)          # other spelling of the folder
    (root / "data/V/Coat").mkdir(parents=True)
    (root / "data/V/Coat/coat.dsf").write_text("MINE")
    before = _tree(root)
    p = zipinstall.compare(zipinstall.read_zip(_zip(home / "coat.zip", DAZ)), [str(root)])
    assert p.status == zipinstall.PARTLY and p.have == 1
    # keep mine
    rec = zipinstall.install(p, str(root))
    assert rec["kept"] == ["data/V/Coat/coat.dsf"] and len(rec["created"]) == 2
    assert (root / "data/V/Coat/coat.dsf").read_text() == "MINE"
    if os.path.normcase("A") != "a":
        assert not (root / "Runtime/Textures").exists()
    assert zipinstall.compare(p, [str(root)]).status == zipinstall.CHANGED
    zipinstall.undo(rec, delete=os.remove)
    assert _tree(root) == before and not (root / "People").exists() and zipinstall.installs() == []
    # replace, then undo brings mine back
    rec = zipinstall.install(p, str(root), replace=True)
    assert zipinstall.compare(p, [str(root)]).status == zipinstall.INSTALLED
    assert zipinstall.installs()[0]["name"] == p.name
    out = zipinstall.undo(rec, delete=os.remove)
    assert out["restored"] == 1 and _tree(root) == before


def test_undo_leaves_shared_and_changed_files(home):
    root = str(home / "lib")
    a = zipinstall.install(zipinstall.read_zip(_zip(home / "a.zip", DAZ)), root)
    zipinstall.install(zipinstall.read_zip(_zip(home / "b.zip", {
        "data/V/Coat/coat.dsf": DAZ["data/V/Coat/coat.dsf"], "data/V/Hat/hat.dsf": "h"})), root)
    tex = os.path.join(root, "Runtime/Textures/V/Coat/c.jpg")
    open(tex, "w").write("edited by me")
    out = zipinstall.undo(a, delete=os.remove)
    assert sorted(out["left"]) == ["Runtime/Textures/V/Coat/c.jpg", "data/V/Coat/coat.dsf"]
    assert set(_tree(root)) == {"Runtime/Textures/V/Coat/c.jpg", "data/V/Coat/coat.dsf", "data/V/Hat/hat.dsf"}


def test_stopped_or_failed_install_leaves_nothing(home):
    root = home / "lib"
    (root / "data").mkdir(parents=True)
    p = zipinstall.read_zip(_zip(home / "a.zip", DAZ))
    calls = []
    with pytest.raises(zipinstall.Cancelled):
        zipinstall.install(p, str(root), cancelled=lambda: calls.append(1) or len(calls) > 3)
    assert _tree(root) == {} and os.listdir(root) == ["data"] and zipinstall.installs() == []
    # the zip is damaged half way (a wrong checksum on the last file)
    raw = bytearray(open(p.path, "rb").read())
    with zipfile.ZipFile(p.path) as z:
        last = z.infolist()[-1]
    raw[last.header_offset + 30 + len(last.filename) + 5] ^= 0xFF
    open(p.path, "wb").write(raw)
    with pytest.raises(zipinstall.InstallError):
        zipinstall.install(p, str(root))
    assert _tree(root) == {} and zipinstall.installs() == []


# ------------------------------------------------------------------ scenes
def test_scene_products(home):
    root = home / "DAZ"
    cl = root / "People/Genesis 9/Clothing/AF/Club Wear Outfit"
    cl.mkdir(parents=True)
    (root / "data/AF/ClubWear/Top").mkdir(parents=True)
    (root / "data/AF/ClubWear/Top/top.dsf").write_text("{}")
    (root / "Runtime/Textures/AF/ClubWear").mkdir(parents=True)
    (root / "Runtime/Textures/AF/ClubWear/t.jpg").write_text("x")
    node = {"id": "Top", "url": "/data/AF/ClubWear/Top/top.dsf#Top"}
    (cl / "Club Top.duf").write_text(_duf(nodes=[node]))
    idx = Index(str(home / "db.sqlite"))
    lib = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lib, scan_root(str(root)))
    bases.store_loads(idx, [(i, bases.read_loader(p), os.path.getmtime(p)) for i, p in bases.unread(idx)])
    scene = home / "My Scene.duf"
    scene.write_bytes(gzip.compress(_duf(
        "scene", nodes=[node, {"id": "Hat", "url": "/data/Zed/Big%20Hat/Hat/hat.dsf#Hat"}],
        materials=[{"map": "/Runtime/Textures/AF/ClubWear/t.jpg"}, {"map": "/Runtime/Textures/Zed/Big Hat/h.jpg"}]
    ).encode()))
    before = scene.read_bytes()
    uses = sceneuse.read_scene(idx, str(scene), missing.Resolver([str(root)]))
    hat, club = uses                            # what is missing comes first
    assert (hat.product, hat.vendor, len(hat.missing), hat.known) == ("Big Hat", "Zed", 2, False)
    assert club.known and club.product == "Club Wear Outfit" and not club.missing and len(club.files) == 2
    assert [idx.get(i).name for i in club.items] == ["Club Top"]
    text = sceneuse.as_text(uses)
    assert "Big Hat by Zed   (2 files missing)" in text
    assert len(sceneuse.merge([uses, uses])[1].files) == 2 and scene.read_bytes() == before
    # a texture folder named like the product, without the spaces
    scene.write_text(_duf("scene", m="/Runtime/Textures/AF/ClubWearOutfit/x.jpg"))
    only, = sceneuse.read_scene(idx, str(scene), missing.Resolver([str(root)]))
    assert only.product == "Club Wear Outfit" and only.known


def test_names_from_zip_files():
    assert zipinstall.pretty_name("IM00080001-01_NeonRaincoatforGenesis9.zip") == "Neon Raincoat for Genesis 9"
    assert zipinstall.pretty_name("oak_wood (1).zip") == "oak wood"


# ------------------------------------------------------------------ owned
@pytest.fixture
def checker(tmp_path):
    idx, _ = _lib(tmp_path, ["x"])
    lib = idx.libraries()[0]["id"]
    for i, (p, sku) in enumerate((("dForce Winter Coat for Genesis 9", "12345"), ("Sci-Fi Hallway", "777701"),
                                  ("Gothic Style Dress for Genesis 8 Female(s)", ""), ("Classic Long Hair", ""))):
        idx.conn.execute("INSERT INTO assets(id, library_id, type, name, dir, meta) VALUES (?,?,'daz',?,'',?)",
                         ("p%d" % i, lib, p, json.dumps({"product": p, "sku": sku, "store": "DAZ 3D"})))
    return owned.Checker(idx)


@pytest.mark.parametrize("line,state,first", [
    ("dForce Winter Coat for Genesis 9", "owned", "dForce Winter Coat for Genesis 9"),
    ("https://www.daz3d.com/dforce-winter-coat-for-genesis-9", "owned", "dForce Winter Coat for Genesis 9"),
    ("SciFi Hallway   $19.95", "owned", "Sci-Fi Hallway"),
    ("https://www.renderosity.com/marketplace/products/154321/gothic-style-dress-for-g8f", "owned",
     "Gothic Style Dress for Genesis 8 Female(s)"),
    ("Gothic Style Dress for Genesis 9", "similar", "Gothic Style Dress for Genesis 8 Female(s)"),
    ("Winter Coat G9", "similar", "dForce Winter Coat for Genesis 9"),
    ("Summer Shorts for Genesis 9", "new", None),
    ("Curly Hair", "new", None),
    ("https://www.example.com/item/12345/robot-dog", "new", None),      # another store's own number
    ("12345", "similar", "dForce Winter Coat for Genesis 9"),
])
def test_owned(checker, line, state, first):
    a = checker.check(line)
    assert a.state == state, a
    assert (a.matches[0][0] if a.matches else None) == first


# ------------------------------------------------------------------ backups
def test_backup_and_restore(home):
    idx, lib = _lib(home, ["Coat", "Hat", "Shoe"])
    ids = {r.name: r.id for r in idx.search()}
    assert backup.automatic(idx) == ""                       # nothing to save yet
    idx.set_rating(ids["Coat"], 5)
    idx.set_tags(ids["Coat"], "winter")
    idx.set_favorite(ids["Hat"], True)
    idx.set_adult([ids["Shoe"]], True)
    idx.add_to_collection(idx.add_collection("Set A"), [ids["Coat"], ids["Hat"]])
    idx.save_search("red", "color:red")
    path = backup.automatic(idx)
    assert path and backup.automatic(idx) == ""              # once a day
    state = backup.read(path)
    assert backup.summary(state)["rated"] == 1
    # changed since: adding keeps the newer marks, going back does not
    idx.set_rating(ids["Coat"], 2)
    idx.set_tags(ids["Coat"], "blue")
    idx.set_tags(ids["Hat"], "later")
    idx.set_favorite(ids["Hat"], False)
    idx.add_collection("Later")
    backup.restore(idx, state)
    coat = idx.get(ids["Coat"])
    assert coat.rating == 2 and coat.tags == "blue, winter" and idx.get(ids["Hat"]).favorite
    backup.restore(idx, state, replace=True)
    coat = idx.get(ids["Coat"])
    assert (coat.rating, coat.tags, idx.get(ids["Hat"]).tags) == (5, "winter", "")
    assert [c["name"] for c in idx.collections()] == ["Set A"]
    assert _names(idx.search("winter")) == ["Coat"] and _names(idx.search("later")) == []
    assert backup._content(backup.snapshot(idx)) == backup._content(state)
    # the same library on another drive
    (home / "new").mkdir()
    idx2, _ = _lib(home / "new", ["Coat", "Hat"])
    out = backup.restore(idx2, state)
    assert out["unmatched"] == 1 and _names(idx2.search("is:fav")) == ["Hat"]
    bad = home / "bad.json.gz"
    bad.write_bytes(open(path, "rb").read()[:40])
    with pytest.raises(ValueError):
        backup.read(str(bad))


def test_only_old_automatic_backups_are_removed(home, monkeypatch):
    idx, _ = _lib(home, ["Coat"])
    aid = idx.search()[0].id
    monkeypatch.setattr(backup, "EVERY", -1)
    monkeypatch.setattr(backup, "KEEP", 3)
    mine = backup.write(idx)
    for i in range(6):
        idx.set_tags(aid, "t%d" % i)
        p = backup.automatic(idx)
        os.utime(p, (1000 + i, 1000 + i))
    names = backup.files()
    assert mine in names and len(names) == 4


# ------------------------------------------------------------------ rar, 7z and odd packing
def test_wrongly_packed_downloads(tmp_path):
    def rels(name, files):
        p = zipinstall.read_zip(_zip(tmp_path / name, files))
        return p, sorted(e.rel for e in p.entries)
    p, got = rels("deep.zip", {"Props/V/chair.duf": "x", "Props/Runtime/Textures/V/a.jpg": "x", "data/V/P/a.dsf": "x"})
    assert got == ["Props/V/chair.duf", "Runtime/Textures/V/a.jpg", "data/V/P/a.dsf"]
    p, got = rels("two.zip", {"Part A/data/V/P/a.dsf": "x", "Part A/People/a.duf": "x", "Part B/Runtime/Textures/b.jpg": "x",
                              "Part A/People/setup.exe": "x", "readme.txt": "x"})
    assert got == ["People/a.duf", "Runtime/Textures/b.jpg", "data/V/P/a.dsf"]
    assert zipinstall.fills(p, {"runtime/textures/b.jpg", "data/x"}) == 1
    p, got = rels("My_Script.zip", {"Do it.dsa": "x", "Do it.png": "x", "readme.txt": "x"})
    assert p.kind == "daz" and "Scripts/My Script/Do it.dsa" in got
    p, _ = rels("addon.zip", {"import_daz/__init__.py": "x", "import_daz/data/lists/a.json": "x", "import_daz/data/b/c/d.dsa": "x"})
    assert p.kind == "bad" and "Blender add-on" in p.problem
    assert zipinstall.pretty_name("dForceCoat.zip") == "dForce Coat"


@pytest.mark.skipif(not shutil.which("7z"), reason="7-Zip is not installed")
def test_7z_and_a_zip_that_holds_one(home):
    def pack(src, out):
        subprocess.run(["7z", "a", str(out), "."], cwd=src, check=True, capture_output=True)
    a = home / "a/My Library"
    (a / "data/V/P").mkdir(parents=True)
    (a / "data/V/P/a.dsf").write_text("geo")
    (a / "People/G9").mkdir(parents=True)
    (a / "People/G9/dress.duf").write_text(_duf())
    pack(home / "a", home / "Red_Dress.7z")
    (home / "b").mkdir()
    shutil.copy(home / "Red_Dress.7z", home / "b/inside.7z")
    pack(home / "b", home / "Nested.7z")
    outer = _zip(home / "Outer.zip", {"inside.7z": (home / "Red_Dress.7z").read_bytes(), "readme.txt": "x"})
    for path in (str(home / "Red_Dress.7z"), str(home / "Nested.7z"), outer):
        assert zipinstall.read_zip(path).kind == "packed"
        p = zipinstall.open_packed(path)
        assert p.kind == "daz" and p.path == path and p.name == zipinstall.pretty_name(path), p.problem
        root = home / ("lib " + p.name)
        rec = zipinstall.install(p, str(root))
        assert sorted(_tree(root)) == ["People/G9/dress.duf", "data/V/P/a.dsf"] and rec["zip"] == path
        temp = p.temp
        assert os.path.isdir(temp)
        zipinstall.forget(p)
        assert not os.path.exists(temp) and p.kind == "packed"
        zipinstall.undo(rec, delete=os.remove)
        assert _tree(root) == {}
    (home / "bad.rar").write_bytes(b"Rar! no")
    p = zipinstall.open_packed(str(home / "bad.rar"))
    assert p.kind == "bad" and p.problem and not p.temp
