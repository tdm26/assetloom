"""0.9: forgiving search, zip installs with undo, scene contents, owned check, backups."""
import gzip
import io
import json
import os
import shutil
import subprocess
import time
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


def test_other_words_for_the_same_thing_are_found(tmp_path):
    idx, _ = _lib(tmp_path, ["Old Couch", "Red Sofas", "Sofa Pillow", "Grey Coat", "Gray Hat", "Big Gun", "Small Pistol",
                             "Plain T-Shirt", "Blue Tshirt", "Brave Knight", "Lace Bras"])
    assert _names(idx.search("sofa")) == _names(idx.search("couches")) == ["Old Couch", "Red Sofas", "Sofa Pillow"]
    assert _names(idx.search("GRAY")) == ["Gray Hat", "Grey Coat"] and _names(idx.search("gray coat")) == ["Grey Coat"]
    assert _names(idx.search("guns")) == ["Big Gun", "Small Pistol"] and _names(idx.search("pistol")) == ["Small Pistol"]
    assert len(idx.search("tshirt")) == len(idx.search("t-shirt")) == len(idx.search("t shirt")) == 2
    assert _names(idx.search("underwear")) == ["Lace Bras"]              # whole words only
    assert _names(idx.search('"sofa"')) == ["Sofa Pillow"]               # quotes: only that word
    assert _names(idx.search("coat -gray")) == ["Grey Coat"]
    idx, _ = _lib(tmp_path / "two", ["Coco Bathing Suit", "Red Swimsuit", "Suit for Bathing", "XMAS Dress", "Christmas Hat", "Torn Jeans", "Ripped Jeans Blue",
                                     "Cuddle PJs", "Blue Suit", "Rush Cellphone", "Satin Pyjamas"])
    for q in ("bathing suit", "Bathing Suits", "swimsuit"):                 # two words that mean one thing
        assert {"Coco Bathing Suit", "Red Swimsuit"} <= set(_names(idx.search(q))), q
    assert _names(idx.search("red bathing suit")) == ["Red Swimsuit"] and _names(idx.search("blue suit")) == ["Blue Suit"]
    assert _names(idx.search('"bathing suit"')) == ["Coco Bathing Suit"]
    assert _names(idx.search("xmas")) == _names(idx.search("christmas")) == ["Christmas Hat", "XMAS Dress"]
    assert len(idx.search("torn jeans")) == len(idx.search("ripped jeans")) == 2 and len(idx.search("pajamas")) == 2
    assert _names(idx.search("cell phone")) == ["Rush Cellphone"]
    assert spelling.groups(["red", "Bathing", "suit", "hat"]) == ["red", "Bathing suit", "hat"] and spelling.groups([]) == []
    assert spelling.other_words("glass") == [] and "eyeglasses" in spelling.other_words("Glasses")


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


def _bundle(home, name, files, damaged=False):
    """A .7z download."""
    d = home / ("src-" + name)
    for f, text in files.items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(text)
    out = home / "dl" / (name + ".7z")
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["7z", "a", str(out), "."], cwd=d, check=True, capture_output=True)
    if damaged:
        out.write_bytes(out.read_bytes()[:-20])
    os.utime(out, (time.time() - 60,) * 2)
    return str(out)


def test_a_bundle_is_not_named_after_one_of_its_products(tmp_path):
    dsx = '<ContentDBInstall><Products><Product VALUE="x"></Product></Products><ProductName VALUE="%s"/></ContentDBInstall>'
    one = {"Runtime/Support/A.dsx": dsx % "Summer Shoes", "data/V/P/x.dsf": "x"}
    assert zipinstall.read_zip(_zip(tmp_path / "Zoey Bundle.zip", one)).name == "Summer Shoes"
    two = dict(one, **{"Runtime/Support/B.dsx": dsx % "Zoey"})
    assert zipinstall.read_zip(_zip(tmp_path / "Zoey Bundle.zip", two)).name == "Zoey Bundle"


def test_reasons_say_what_to_do():
    assert "full" in zipinstall.reason(OSError(28, "No space left"))
    assert "a.duf" in zipinstall.reason(PermissionError(13, "denied", "x/a.duf.assetloom-part"))
    assert "Download it again" in zipinstall.reason(zipfile.BadZipFile("Bad CRC-32"))


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
def test_install_window_shows_each_download(home, monkeypatch):
    from PySide6.QtCore import QEventLoop, Qt, QTimer, Signal
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from assetloom.ui.workflow import InstallDialog
    app = QApplication.instance() or QApplication([])
    root = home / "lib"
    root.mkdir(exist_ok=True)
    _bundle(home, "Coat", {"data/V/Coat/a.dsf": "a", "People/Coat.duf": "c"})
    _bundle(home, "Broken", {"data/V/Hat/a.dsf": "b" * 500}, damaged=True)
    _zip(home / "dl" / "Shoes.zip", {"data/V/Shoes/a.dsf": "s"})

    class Win(QWidget):
        items_completed = Signal(int)
        new_checked = Signal(int, dict)
        settings = {"install_from": str(home / "dl"), "downloads_dir": str(home / "other")}
        shown = []

        def install_libraries(self):
            return [str(root)]

        def missing_file_paths(self):
            return set()

        def after_install(self, records):
            self.shown += records

    def wait(dlg):
        end = time.time() + 20
        while dlg.busy() and time.time() < end:
            loop = QEventLoop()
            QTimer.singleShot(20, loop.quit)
            loop.exec()
        assert not dlg.busy()
    win = Win()
    dlg = InstallDialog(win)                # lists the downloads folder by itself
    wait(dlg)
    rows = {it.data(0, 256).path.rsplit(os.sep, 1)[1]: it for it in dlg._rows()}
    assert set(rows) == {"Coat.7z", "Broken.7z", "Shoes.zip"} and str(home / "dl") in dlg.where.text()
    seen, bar, step, progress = [], [], dlg._step, dlg._progress
    dlg._step = lambda w: (seen.append((w[2].path.rsplit(os.sep, 1)[1], w[3])), step(w))
    dlg._progress = lambda i, n: (bar.append(i / n), progress(i, n))
    for it in dlg._rows():
        it.setCheckState(0, Qt.Checked)
    gone = []
    monkeypatch.setattr("assetloom.fileops.trash", lambda ps: [gone.append(os.path.basename(p)) or os.remove(p) for p in ps])
    dlg.tidy.setChecked(False)
    dlg.install()
    assert all(it.text(1) == "Waiting" for it in dlg._rows())
    wait(dlg)
    app.processEvents()
    assert ("Coat.7z", "Unpacking...") in seen and ("Coat.7z", "Installed") in seen and ("Shoes.zip", "Installed") in seen
    assert bar == sorted(bar) and bar[-1] == 1.0
    text = {it.data(0, 256).path.rsplit(os.sep, 1)[1]: it.text(1) for it in dlg._rows()}
    assert text["Coat.7z"] == "Installed with AssetLoom" and text["Shoes.zip"] == "Installed" and text["Broken.7z"].startswith("Failed: ")
    assert "1 not" in dlg.info.text() and "Broken" in dlg.result.toPlainText()
    assert "Coat" not in dlg.result.toPlainText()        # nothing to say about what went well
    assert len(win.shown) == 2 and (root / "data/V/Coat/a.dsf").exists()
    dlg.isVisible = lambda: True
    before = dlg.info.text()
    win.items_completed.emit(3)             # items that were waiting for these files, found a moment later
    win.items_completed.emit(1)
    assert dlg.info.text().startswith(before) and dlg.info.text().count("complete now") == 1
    assert "4 items in your library" in dlg.info.text()
    # and the new items themselves
    win.new_checked.emit(5, {"missing": ["a", "b"], "fixable": ["b"], "products": [("Hat <G9>", 1)]})
    said = dlg.info.text()
    assert said.startswith(before) and "4 items in your library" in said and "2 of the 5 new items still miss files" in said
    assert "Hat &lt;G9&gt;" in said and "Fix 1 item without a download" in said and "href='wanted'" in said
    win.new_checked.emit(5, {"missing": [], "fixable": [], "products": []})
    assert "all 5 new items have every file" in dlg.info.text() and "still miss" not in dlg.info.text()
    bad = next(p for p in dlg.packages if p.failed)
    assert bad.kind == "packed"             # it can be ticked and tried again
    dlg.close()
    # the next time the installed ones are known, also the ones that must be unpacked to look inside
    new = InstallDialog(win)
    wait(new)
    assert {p.path.rsplit(os.sep, 1)[1]: p.status for p in new.packages} == {
        "Coat.7z": zipinstall.INSTALLED, "Shoes.zip": zipinstall.INSTALLED, "Broken.7z": zipinstall.NEW}
    assert gone == [] and not new.b_clean.isHidden() and "2 installed" in new.b_clean.text()
    monkeypatch.setattr("assetloom.ui.workflow.QMessageBox.question", lambda *a: QMessageBox.Yes)
    (root / "data/V/Shoes/a.dsf").write_text("mine")        # this one is not the same any more
    new.clean()
    wait(new)
    assert gone == ["Coat.7z"] and (home / "dl" / "Shoes.zip").exists() and (home / "dl" / "Broken.7z").exists()
    assert "different from yours" in new.result.toPlainText() and "a.dsf" in new.result.toPlainText() and len(zipinstall.installs()) == 2
    new.close()
    _zip(home / "dl" / "Ring.zip", {"data/V/Ring/a.dsf": "r", "Manifest.dsx": "x", "Read me.txt": "x"})
    third = InstallDialog(win)
    wait(third)
    for it in third._rows():
        it.setCheckState(0, Qt.Checked if it.data(0, 256).path.endswith("Ring.zip") else Qt.Unchecked)
    third.tidy.setChecked(True)
    assert third.b_no_copy.isHidden() and "No copy" in third.copy_to.text()
    server = home / "server"
    monkeypatch.setattr("assetloom.ui.workflow.QFileDialog.getExistingDirectory", lambda *a: str(server))
    third.pick_copy_folder()
    assert win.settings["install_copy_to"] == str(server) and str(server) in third.copy_to.text()
    third.install()
    wait(third)
    assert gone == ["Coat.7z", "Ring.zip"] and "One was copied to %s and moved to the Recycle Bin" % server in third.info.text()
    assert (server / "Ring.zip").exists()
    third.close()
    got = zipinstall.new_downloads(str(home / "dl"), [str(root)])
    assert sorted(os.path.basename(p.path) for p in got) == ["Broken.7z"]
    # a product that was unpacked by hand is listed and installed like the others, and its folder stays
    boots = home / "dl" / "Boots" / "data" / "V" / "Boots" / "b.dsf"
    boots.parent.mkdir(parents=True)
    boots.write_text("b")
    fourth = InstallDialog(win)
    wait(fourth)
    row, = (it for it in fourth._rows() if it.data(0, 256).path == str(home / "dl" / "Boots"))
    assert row.text(1) == "Not installed" and row.checkState(0) == Qt.Checked and "It stays" in row.toolTip(4)
    for it in fourth._rows():
        it.setCheckState(0, Qt.Checked if it is row else Qt.Unchecked)
    fourth.install()
    wait(fourth)
    assert (root / "data/V/Boots/b.dsf").read_text() == "b" and boots.exists() and gone == ["Coat.7z", "Ring.zip"]
    assert "a folder that you unpacked" in fourth.result.toPlainText() and not fourth._old_ones()
    fourth.close()


def test_a_download_is_copied_to_the_server(home, monkeypatch):
    path, server, seen = _zip(home / "a.zip", DAZ), home / "server" / "new", []
    names = lambda: sorted(p.name for p in server.iterdir())         # noqa: E731
    assert zipinstall.keep_copy(path, str(server), seen.append) == ""
    assert names() == ["a.zip"] and seen == sorted(seen) and seen[-1] == 1
    assert (server / "a.zip").read_bytes() == open(path, "rb").read()
    assert zipinstall.keep_copy(path, str(server)) == "" and names() == ["a.zip"]
    (server / "a.zip").write_bytes(b"another one")                   # never overwritten
    assert zipinstall.keep_copy(path, str(server)) == "" and names() == ["a (2).zip", "a.zip"]
    assert (server / "a.zip").read_bytes() == b"another one"
    os.remove(server / "a (2).zip")
    assert "stopped" in zipinstall.keep_copy(path, str(server), cancelled=lambda: True) and names() == ["a.zip"]
    monkeypatch.setattr(zipinstall, "_same_contents", lambda *_a: False)
    assert "different" in zipinstall.keep_copy(path, str(server)) and names() == ["a.zip"]
    monkeypatch.undo()
    assert "folder it is in" in zipinstall.keep_copy(path, str(home))
    (home / "file").write_text("x")                                  # as when the server can't be reached
    assert "could not be copied" in zipinstall.keep_copy(path, str(home / "file" / "x")) and os.path.exists(path)


def test_a_download_in_parts_is_one_download(home):
    dl, server = home / "dl", home / "server"
    dl.mkdir()
    for n in ("Coat.part1.rar", "Coat.part2.rar", "Coat.part10.rar", "Hat.rar", "Hat.r00", "Hat.r01", "Hat Box.r00", "B.zip",
              "Late.part2.rar"):
        (dl / n).write_bytes(n.encode() * 50)
    base = lambda ps: [os.path.basename(p) for p in ps]              # noqa: E731
    assert sorted(base(zipinstall.find_archives(str(dl)))) == ["B.zip", "Coat.part1.rar", "Hat.rar", "Late.part2.rar"]
    coat, hat = str(dl / "Coat.part1.rar"), str(dl / "Hat.rar")
    assert base(zipinstall.volumes(coat)) == ["Coat.part1.rar", "Coat.part2.rar", "Coat.part10.rar"]
    assert base(zipinstall.volumes(hat)) == ["Hat.rar", "Hat.r00", "Hat.r01"] and zipinstall.pretty_name(coat) == "Coat"
    assert zipinstall.volumes(str(dl / "B.zip")) == [str(dl / "B.zip")]
    assert "Part 3 " in zipinstall.missing_part(coat) and zipinstall.missing_part(hat) == ""
    assert "Part 1 " in zipinstall.missing_part(str(dl / "Late.part2.rar"))
    assert "Part 3 " in zipinstall.open_packed(coat).problem
    os.rename(dl / "Coat.part10.rar", dl / "Coat.part3.rar")
    assert zipinstall.missing_part(coat) == ""
    server.mkdir()
    (server / "Coat.part2.rar").write_bytes(b"of another one")
    assert zipinstall.keep_copy(coat, str(server)) == ""
    assert sorted(p.name for p in server.iterdir()) == [
        "Coat (2).part1.rar", "Coat (2).part2.rar", "Coat (2).part3.rar", "Coat.part2.rar"]
    gone = []
    assert zipinstall.remove_download(coat, str(dl), lambda p: gone.append(p) or os.remove(p),
                                      copy=lambda p: zipinstall.keep_copy(p, str(server))) == ""
    assert base(gone) == ["Coat.part3.rar", "Coat.part2.rar", "Coat.part1.rar"] and len(list(server.iterdir())) == 4


def test_settings_for_one_pc(home, monkeypatch):
    from assetloom import config
    monkeypatch.setattr(config, "SETTINGS_PATH", str(home / "s.json"))
    monkeypatch.setattr(config, "PC_PATH", str(home / "this-pc.json"))
    assert config.load()["install_copy_to"] == ""
    (home / "this-pc.json").write_text('{"install_copy_to": "Z:/zips"}')
    assert config.load()["install_copy_to"] == "Z:/zips"
    (home / "s.json").write_text('{"install_copy_to": ""}')          # turned off by the user
    assert config.load()["install_copy_to"] == ""


def test_a_download_is_removed_only_when_all_of_it_arrived(home):
    root, dl = home / "lib", home / "dl"
    dl.mkdir()
    gone = []
    p = zipinstall.read_zip(_zip(dl / "a.zip", dict(DAZ, **{"Manifest.dsx": "x"})))
    rec = zipinstall.install(p, str(root))
    assert zipinstall.all_there(rec, p.skipped) == ""
    assert "x.duf" in zipinstall.all_there(rec, ["Extra/x.duf"]) and zipinstall.all_there(rec, ["plugin.dll"])
    assert zipinstall.all_there(dict(rec, kept=["a"])) and zipinstall.all_there(dict(rec, done=False))
    f = root / rec["created"][0][0]
    old = f.read_bytes()
    f.write_bytes(bytes(len(old)))          # same size, other contents
    assert f.name in zipinstall.all_there(rec)
    f.unlink()
    assert "not in the library" in zipinstall.all_there(rec)
    other = _zip(home / "b.zip", DAZ)
    assert "downloads folder" in zipinstall.remove_download(other, str(dl), gone.append)
    assert zipinstall.remove_download(str(dl), str(dl), gone.append) and gone == []
    assert zipinstall.remove_download(p.path, str(dl), lambda x: gone.append(x) or os.remove(x)) == "" and len(gone) == 1
    assert "no server" in zipinstall.remove_download(other, str(home), gone.append, copy=lambda _p: "no server")
    assert len(gone) == 1 and os.path.exists(other)
    from assetloom import fileops
    assert fileops.can_recycle(other) == ""        # on Windows this asks for the drive's kind and size


def _z(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


def _p(n):
    """A product zip the way the DAZ store packs it."""
    return _z({"Manifest.dsx": "x", "Supplement.dsx": '<ProductSupplement><ProductName VALUE="%s"/></ProductSupplement>' % n,
               "Content/data/V/%s/a.dsf" % n: n * 50, "Content/People/%s.duf" % n: n})


def _7z(tmp, files, name="in.7z"):
    d = tmp / ("s%d" % time.monotonic_ns())
    d.mkdir()
    for k, v in files.items():
        (d / k).write_bytes(v if isinstance(v, bytes) else v.encode())
    subprocess.run(["7z", "a", str(d) + name, "."], cwd=d, check=True, capture_output=True)
    with open(str(d) + name, "rb") as fh:
        return fh.read()


def _people(root):
    return sorted(f for f in os.listdir(root / "People")) if (root / "People").exists() else []


def _all_of(home, name, data):
    dl = home / "dl"
    dl.mkdir(exist_ok=True)
    (dl / name).write_bytes(data)
    p = zipinstall.read_zip(str(dl / name))
    if p.kind == "packed":
        p = zipinstall.open_packed(p.path)
    return p, home / "lib"


def _damaged(n):
    """A product zip that lists fine, with one file that has changed inside."""
    b = bytearray(_p(n))
    b[b.index((n * 50).encode()) + 3] ^= 1
    return bytes(b)


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
@pytest.mark.parametrize("shape", ["three zips", "three zips in 7z", "three deep", "7z in zip", "all mixed"])
def test_products_packed_inside_downloads(home, shape):
    tmp, three = home, {"IM00066093-01_A.zip": _p("Aa"), "IM00066111-01_B.zip": _p("Bb"), "IM00066183-01_C.zip": _p("Cc"),
                        "promo-main.jpg": "x"}
    name, data = {
        "three zips": lambda: ("Bundle.zip", _z(three)),
        "three zips in 7z": lambda: ("Bundle.7z", _7z(tmp, three)),
        "three deep": lambda: ("Bundle.zip", _z({"1.zip": _z({"2.zip": _z({"3.zip": _p("Aa")})}), "b.zip": _p("Bb"),
                                                "c.zip": _z({"c.zip": _p("Cc")})})),
        "7z in zip": lambda: ("Bundle.zip", _z({"a.7z": _7z(tmp, {"x.zip": _p("Aa")}), "b.zip": _p("Bb"), "c.zip": _p("Cc")})),
        "all mixed": lambda: ("Bundle.7z", _7z(tmp, {"a.zip": _z({"k.7z": _7z(tmp, {"d.zip": _p("Aa")})}), "b.zip": _p("Bb"),
                                                    "c.7z": _7z(tmp, {"c.zip": _p("Cc")})})),
    }[shape]()
    p, root = _all_of(home, name, data)
    assert p.kind == "daz" and p.name == "Bundle" and sorted(p.parts) == ["Aa", "Bb", "Cc"] and not p.broken, p.problem
    rec = zipinstall.install(p, str(root))
    assert _people(root) == ["Aa.duf", "Bb.duf", "Cc.duf"] and zipinstall.all_there(rec, p.skipped) == ""
    zipinstall.forget(p)


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
@pytest.mark.parametrize("how", ["cut off", "cut off in 7z", "changed inside", "cut off 7z in zip"])
def test_one_damaged_product_in_a_bundle(home, how):
    cut = {"Good.zip": _p("Aa"), "Bad Hat.zip": _p("Bb")[:-40]}
    name, data, bad = {
        "cut off": lambda: ("b.zip", _z(cut), "Bad Hat.zip"),
        "cut off in 7z": lambda: ("b.7z", _7z(home, cut), "Bad Hat.zip"),
        "changed inside": lambda: ("b.zip", _z({"Good.zip": _p("Aa"), "Bad Hat.zip": _damaged("Bb")}), "Bad Hat.zip"),
        "cut off 7z in zip": lambda: ("b.zip", _z({"Good.zip": _p("Aa"), "Bad Hat.7z": _7z(home, {"q.zip": _p("Bb")})[:-9]}),
                                      "Bad Hat.7z"),
    }[how]()
    p, root = _all_of(home, name, data)
    rec = zipinstall.install(p, str(root))
    assert _people(root) == ["Aa.duf"] and not (root / "data" / "V" / "Bb").exists()     # the good one is there, no half one
    assert [b[0] for b in rec["broken"]] == [bad] and "damaged" in rec["broken"][0][1]
    assert bad in zipinstall.all_there(rec, p.skipped)                                # so the download stays
    assert not zipinstall.was_installed(p.path, zipinstall.installed_files())
    zipinstall.forget(p)


def test_a_zip_without_a_product_is_named(home):
    p, root = _all_of(home, "b.zip", _z({"Good.zip": _p("Aa"), "Skins.zip": _z({"t.png": "x"})}))
    rec = zipinstall.install(p, str(root))
    assert _people(root) == ["Aa.duf"] and "Skins.zip" in zipinstall.all_there(rec, p.skipped)


def test_texture_templates_do_not_keep_a_download(home):
    p, root = _all_of(home, "b.zip", _z({"Good.zip": _p("Aa"), "Lully-Dress-TemplatesGuides_32 (2).zip": _z({"t.jpg": "x"}),
                                         "Guide models.zip": _z({"t.obj": "x"})}))
    rec = zipinstall.install(p, str(root))
    assert "Guide models.zip" in zipinstall.all_there(rec, p.skipped)
    p.skipped = [x for x in p.skipped if not x.startswith("Guide models")]
    assert zipinstall.all_there(rec, p.skipped) == ""
    assert (root / "Templates" / "Lully-Dress-TemplatesGuides_32" / "t.jpg").exists()


def test_templates_go_into_their_folder(home):
    yes = ["LF_ReactionDress_Templ_266261", "CoatTemplates", "Coat template", "COAT_TMPL", "coat_uvmaps_3", "Coat-UV Map", "TemplatesGuides"]
    assert all(map(zipinstall.is_template, yes))
    assert not any(map(zipinstall.is_template, ["Temple of Isis", "Templar Knight", "Contemplate", "Dress", "Luv Maps Hair"]))
    root = home / "lib"

    def there(p):
        assert zipinstall.compare(p, [str(root)]).status == zipinstall.NEW and p.kind == "daz", (p.kind, p.problem)
        rec = zipinstall.install(p, str(root))
        assert zipinstall.all_there(rec, p.skipped) == ""
        assert zipinstall.compare(p, [str(root)]).status == zipinstall.INSTALLED
        return sorted(e.rel for e in p.entries if e.rel.startswith("Templates/"))
    # packed beside the product; the pictures' own folder has the zip's name again
    dress = _z({"LF_Dress.zip": _p("Aa"), "LF_Dress_Templ_26.zip": _z({"Templates/a.jpg": "a", "Templates/sub/b.psd": "b"})})
    (home / "x.zip").write_bytes(dress)
    assert there(zipinstall.read_zip(str(home / "x.zip"))) == [
        "Templates/LF_Dress_Templ_26/a.jpg", "Templates/LF_Dress_Templ_26/sub/b.psd"]
    # a download of its own
    assert there(zipinstall.read_zip(_zip(home / "Hat_Templates_9.zip", {"a.jpg": "a", "b.png": "b"}))) == [
        "Templates/Hat_Templates_9/a.jpg", "Templates/Hat_Templates_9/b.png"]
    # a folder or single pictures beside the content
    assert there(zipinstall.read_zip(_zip(home / "Boot.zip", {
        "Content/data/V/Boot/a.dsf": "a", "Templates/a.jpg": "a", "Templates/7_Boot/b.jpg": "b", "Boot UVs/x.jpg": "x",
        "Boot UV Maps/c.jpg": "c", "Boot_template.png": "d", "promo.jpg": "p"}))) == [
        "Templates/7_Boot/b.jpg", "Templates/Boot UV Maps/c.jpg", "Templates/Boot/Boot_template.png", "Templates/Boot/a.jpg"]
    # a product that was installed before without its templates counts as installed
    old = zipinstall.read_zip(_zip(home / "Old.zip", {"data/V/Old/a.dsf": "a", "Templates/o.jpg": "o"}))
    (root / "data" / "V" / "Old").mkdir(parents=True)
    (root / "data" / "V" / "Old" / "a.dsf").write_text("a")
    assert zipinstall.compare(old, [str(root)]).status == zipinstall.INSTALLED


def _big(n, bad=()):
    """A product of 40 files, some of them broken."""
    b = bytearray(_z({"Content/data/V/%s/f%02d.dsf" % (n, i): "%s-%02d-" % (n, i) * 20 for i in range(40)}))
    for i in bad:
        b[b.index(("%s-%02d-" % (n, i) * 20).encode()) + 3] ^= 1
    return bytes(b)


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
@pytest.mark.parametrize("pack", ["zip", "7z"])
def test_a_few_broken_files_do_not_cost_the_product(home, pack):
    inner = {"IM00066093-01_Good.zip": _big("Good"), "IM00066111-01_Night.zip": _big("Night", bad=[7])}
    p, root = _all_of(home, "b." + pack, _z(inner) if pack == "zip" else _7z(home, inner))
    rec = zipinstall.install(p, str(root))
    assert len(os.listdir(root / "data/V/Good")) == 40 and len(os.listdir(root / "data/V/Night")) == 39
    assert rec["damaged"] == ["data/V/Night/f07.dsf"] and rec["damaged_in"] == ["IM00066111-01_Night.zip"]
    assert not rec["broken"] and "f07.dsf" in zipinstall.all_there(rec, p.skipped)
    assert not zipinstall.was_installed(p.path, zipinstall.installed_files())
    zipinstall.forget(p)
    # the good download comes later: only what is missing is added
    q, _ = _all_of(home, "again.zip", _z({"IM00066111-01_Night.zip": _big("Night")}))
    rec = zipinstall.install(q, str(root))
    assert [c[0] for c in rec["created"]] == ["data/V/Night/f07.dsf"] and zipinstall.all_there(rec, q.skipped) == ""


def test_too_many_broken_files_are_not_installed(home):
    p, root = _all_of(home, "b.zip", _z({"a.zip": _big("Good"), "b.zip": _big("Night", bad=range(9))}))
    rec = zipinstall.install(p, str(root))
    assert [b[0] for b in rec["broken"]] == ["b.zip"] and not (root / "data/V/Night").exists() and rec["damaged"] == []


def test_broken_files_that_7zip_names(tmp_path):
    from assetloom import unpack
    assert unpack._bad_files("ERROR: CRC Failed : IM1_a.zip\r\n\r\nSub items Errors: 1") == ["IM1_a.zip"]
    assert unpack._bad_files("ERROR: Data Error : x\\a b.jpg\nERROR: CRC Failed : c.duf") == ["x\\a b.jpg", "c.duf"]
    assert unpack._bad_files("ERROR: CRC Failed : a\nERROR: Unexpected end of archive") is None
    assert unpack._bad_files("ERROR: CRC Failed in encrypted file. Wrong password? : a") is None


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
def test_a_7z_with_one_broken_file_inside(home):
    d = home / "src"
    for i in range(30):
        (d / "data/V/P").mkdir(parents=True, exist_ok=True)
        (d / ("data/V/P/f%02d.dsf" % i)).write_text("name-%02d-" % i * 30)
    out = home / "dl" / "loose.7z"
    out.parent.mkdir()
    subprocess.run(["7z", "a", "-mx0", "-ms=off", str(out), "."], cwd=d, check=True, capture_output=True)
    b = bytearray(out.read_bytes())
    b[b.index(b"name-11-") + 5] ^= 1
    out.write_bytes(bytes(b))
    p = zipinstall.open_packed(str(out))
    assert p.kind == "daz" and p.damaged == ["data/V/P/f11.dsf"], p.problem
    rec = zipinstall.install(p, str(home / "lib"))
    assert len(os.listdir(home / "lib/data/V/P")) == 29 and "f11.dsf" in zipinstall.all_there(rec, p.skipped)
    zipinstall.forget(p)


def test_shared_icons_do_not_count_as_different(home):
    root = home / "lib"
    (root / "People/G8/Lully").mkdir(parents=True)
    (root / "People/G8/lully.png").write_text("mine")
    p, _ = _all_of(home, "b.zip", _z({"People/G8/lully.png": "theirs", "People/G8/Lully/a.duf": "x", "data/V/P/a.dsf": "x"}))
    rec = zipinstall.install(p, str(root))
    assert rec["kept"] == ["People/G8/lully.png"] and zipinstall.all_there(rec, p.skipped) == ""
    assert (root / "People/G8/lully.png").read_text() == "mine"
    assert zipinstall.compare(p, [str(root)]).status == zipinstall.INSTALLED


def _own_case(home, extra=()):
    """A product that is in the library with other contents, next to what ``extra`` puts there."""
    root = home / "lib"
    files = {"data/V/Coat/coat.dsf": "new", "Runtime/Textures/V/Coat/a.jpg": b"\xff\xd8new",
             "Runtime/Textures/V/Misc/shared.jpg": b"\xff\xd8new", "People/G9/Coat/coat.duf": "new"}
    for rel in files:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"\xff\xd8old" if rel.endswith(".jpg") else b"old")
    for rel in extra:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"\xff\xd8other")
    return root, zipinstall.read_zip(_zip(home / "Coat.zip", files))


def test_files_of_the_same_asset_are_copied_over(home):
    root, p = _own_case(home, ["Runtime/Textures/V/Misc/x1.jpg", "Runtime/Textures/V/Misc/x2.jpg", "data/V/Hat/h.dsf"])
    before = _tree_bytes(root)
    rec = zipinstall.install(p, str(root), "own")
    assert rec["kept"] == ["Runtime/Textures/V/Misc/shared.jpg"]            # a folder other products use too
    assert sorted(r[0] for r in rec["replaced"]) == ["People/G9/Coat/coat.duf", "Runtime/Textures/V/Coat/a.jpg",
                                                     "data/V/Coat/coat.dsf"]
    assert (root / "data/V/Coat/coat.dsf").read_text() == "new" and "shared.jpg" in zipinstall.all_there(rec)
    zipinstall.undo(rec, delete=os.remove)
    assert _tree_bytes(root) == before
    # with nothing of others around, all of it is copied over and the download can go
    for n in ("x1", "x2"):
        os.remove(root / ("Runtime/Textures/V/Misc/%s.jpg" % n))
    rec = zipinstall.install(p, str(root), "own")
    assert rec["kept"] == [] and len(rec["replaced"]) == 4 and zipinstall.all_there(rec, p.skipped) == ""


def test_a_file_another_download_installed_is_kept(home):
    root = str(home / "lib")
    zipinstall.install(zipinstall.read_zip(_zip(home / "Hat.zip", {"data/V/Set/s.dsf": "hat"})), root)
    p = zipinstall.read_zip(_zip(home / "Coat.zip", {"data/V/Set/s.dsf": "coat", "data/V/Set/c.dsf": "c"}))
    rec = zipinstall.install(p, root, "own")
    assert rec["kept"] == ["data/V/Set/s.dsf"]
    # the same product again, downloaded twice, may
    again = zipinstall.read_zip(_zip(home / "Hat (1).zip", {"data/V/Set/s.dsf": "hat 2"}))
    os.remove(home / "lib/data/V/Set/c.dsf")
    assert [r[0] for r in zipinstall.install(again, root, "own")["replaced"]] == ["data/V/Set/s.dsf"]


def test_a_good_file_is_never_swapped_for_a_broken_one(home):
    root = home / "lib"
    (root / "Runtime/Textures/V/Coat").mkdir(parents=True)
    for n in "abc":
        (root / ("Runtime/Textures/V/Coat/%s.jpg" % n)).write_bytes(b"\xff\xd8good")
    (root / "Runtime/Textures/V/Coat/d.jpg").write_bytes(b"")               # yours is the broken one
    (root / "Runtime/Textures/V/Coat/other.jpg").write_bytes(b"\xff\xd8x")
    p = zipinstall.read_zip(_zip(home / "Coat.zip", {
        "Runtime/Textures/V/Coat/a.jpg": b"", "Runtime/Textures/V/Coat/b.jpg": b"\0" * 20,
        "Runtime/Textures/V/Coat/c.jpg": b"\xff\xd8new", "Runtime/Textures/V/Coat/d.jpg": b"\xff\xd8new"}))
    rec = zipinstall.install(p, str(root), "own")
    got = {n: (root / ("Runtime/Textures/V/Coat/%s.jpg" % n)).read_bytes() for n in "abcd"}
    assert got == {"a": b"\xff\xd8good", "b": b"\xff\xd8good", "c": b"\xff\xd8new", "d": b"\xff\xd8new"}
    assert sorted(rec["damaged"]) == ["Runtime/Textures/V/Coat/a.jpg", "Runtime/Textures/V/Coat/b.jpg"]
    assert not [f for f in os.listdir(root / "Runtime/Textures/V/Coat") if f.endswith("part")]


def test_two_products_in_one_download_that_share_a_file(home):
    p, _ = _all_of(home, "b.zip", _z({"one.zip": _z({"data/V/S/s.dsf": "1", "data/V/A/a.dsf": "a"}),
                                      "two.zip": _z({"data/V/S/s.dsf": "2", "data/V/B/b.dsf": "b"})}))
    for _again in range(2):
        rec = zipinstall.install(p, str(home / "lib"), "own")
        assert rec["replaced"] == [] and rec["kept"] == [] and zipinstall.all_there(rec, p.skipped) == ""
        assert (home / "lib/data/V/S/s.dsf").read_text() == "2"


def _tree_bytes(root):
    return {os.path.join(d, f): open(os.path.join(d, f), "rb").read() for d, _s, fs in os.walk(root) for f in fs}


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
def test_a_7z_tells_what_is_in_it_without_unpacking(home):
    root = home / "lib"
    files = {"Coat pack/data/V/Coat/a.dsf": "a", "Coat pack/Runtime/Textures/V/Größe 1.jpg": "pic", "Promo.jpg": "p"}
    p = zipinstall.peek(zipinstall.read_zip(_bundle(home, "Coat", files)))
    assert p.kind == "packed" and not p.temp
    assert sorted(e.rel for e in p.entries) == ["Runtime/Textures/V/Größe 1.jpg", "data/V/Coat/a.dsf"]
    assert zipinstall.fills(p, {"runtime/textures/v/größe 1.jpg", "data/x"}) == 1
    dl, roots = str(home / "dl"), [str(root)]
    assert len(zipinstall.new_downloads(dl, roots)) == 1
    for e in p.entries:                     # copied in by hand: there is nothing left to install
        (root / e.rel).parent.mkdir(parents=True, exist_ok=True)
        (root / e.rel).write_text("a" if e.rel.endswith("dsf") else "pic")
    assert zipinstall.new_downloads(dl, roots) == []
    # products packed inside it, and files that are no DAZ content, are only known after unpacking
    _zip(home / "in.zip", {"data/V/P/x.dsf": "x"})
    (home / "src-Set").mkdir()
    shutil.copy(home / "in.zip", home / "src-Set" / "in.zip")
    assert zipinstall.peek(zipinstall.read_zip(_bundle(home, "Set", {"data/V/Q/x.dsf": "x"}))).entries == []
    assert zipinstall.peek(zipinstall.read_zip(_bundle(home, "Pics", {"a/b.jpg": "x"}))).entries == []
    bad = home / "dl" / "bad.rar"
    bad.write_bytes(b"no archive")
    assert zipinstall.peek(zipinstall.read_zip(str(bad))).entries == []


def test_downloads_in_folders_unpacked_by_hand(tmp_path):
    dl = tmp_path / "dl"
    for rel in ("Dress/reaction/Dress.zip", "Hat/a/b/c/Hat.zip", "Hat/a/data/no.zip", "Coat/part/Coat inner.zip", "Coat/Top.zip",
                "Coat.rar"):
        p = dl / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    # Coat.rar is still there, so the zips deep in the folder it was unpacked to are not listed again
    assert sorted(os.path.basename(p) for p in zipinstall.find_archives(str(dl))) == ["Coat.rar", "Dress.zip", "Hat.zip", "Top.zip"]
    assert len(zipinstall._places(str(dl), limit=3)) == 3


def test_products_in_folders_unpacked_by_hand(tmp_path):
    dl, root = tmp_path / "dl", tmp_path / "lib"
    (root / "data").mkdir(parents=True)

    def put(rel, text="x"):
        p = dl / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    put("Turbo/IM00090927-01_TurboLoader/Content/data/V/Turbo/t.dsf", "turbo")
    put("Turbo/IM00090927-01_TurboLoader/Content/Runtime/Support/T.dsx", '<ProductName VALUE="Turbo Loader for Genesis 9"/>')
    put("Turbo/IM00090927-01_TurboLoader/Manifest.dsx")
    put("Turbo/IM00090927-01_TurboLoader/Extra.zip")                    # a download of its own
    put("Turbo/promo.jpg")
    put("Boots/data/V/Boots/b.dsf")
    put("Coat/data/V/Coat/c.dsf")
    put("Coat.rar")                                                       # its download is there too
    put("Lib/data/V/x.dsf")
    put("Notes/readme.txt")
    found = zipinstall.find_folders(str(dl), [str(root), str(dl / "Lib")])
    assert sorted(os.path.basename(p) for p in found) == ["Boots", "IM00090927-01_TurboLoader"]
    assert zipinstall.find_folders(str(dl / "Boots")) == [] and zipinstall.find_folders(str(tmp_path / "no")) == []
    turbo = next(p for p in found if "Turbo" in p)
    before = sorted(str(p) for p in dl.rglob("*"))
    pkg = zipinstall.peek(zipinstall.read_zip(turbo))
    assert pkg.kind == "packed" and zipinstall.compare(pkg, [str(root)]).status == zipinstall.NEW
    pkg = zipinstall.open_packed(turbo)
    assert pkg.kind == "daz" and pkg.name == "Turbo Loader for Genesis 9" and pkg.path == turbo
    rec = zipinstall.install(pkg, str(root))
    temp = pkg.temp
    zipinstall.forget(pkg)
    assert not os.path.exists(temp)
    assert (root / "data/V/Turbo/t.dsf").read_text() == "turbo" and not list(root.rglob("*.zip"))
    assert "you unpacked" in zipinstall.remove_download(turbo, str(dl), delete=lambda p: pytest.fail("removed"))
    assert sorted(str(p) for p in dl.rglob("*")) == before
    again = zipinstall.peek(zipinstall.read_zip(turbo))
    assert zipinstall.compare(again, [str(root)]).status == zipinstall.INSTALLED
    zipinstall.undo(rec, delete=os.remove)
    assert not (root / "data/V/Turbo/t.dsf").exists()


def test_a_folder_with_too_much_in_it_is_no_product(tmp_path, monkeypatch):
    for i in range(4):
        p = tmp_path / "Big" / "data" / str(i) / "x.dsf"
        p.parent.mkdir(parents=True)
        p.write_text("x")
    monkeypatch.setattr(zipinstall, "MOST_FILES", 2)
    got = zipinstall.read_zip(str(tmp_path / "Big"))
    assert got.kind == "bad" and "too many" in got.problem
