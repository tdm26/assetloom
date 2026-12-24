import gzip
import json
import os

import pytest

from assetloom import bridge, classify as C
from assetloom.db import Index
from assetloom.scanner import scan_root


def touch(root, rel, data=b"x"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(data)
    return p


@pytest.mark.parametrize("stem,expected", [
    ("Wood_Oak_2K_Albedo", ("basecolor", "wood oak")),
    ("rock_wall_nor_gl_4k", ("normal", "rock wall")),
    ("WoodFine001_COL_VAR1_3K_METALNESS", ("basecolor", "wood fine001")),
    ("T_Chair_BaseColor", ("basecolor", "t chair")),
    ("metal_plate_Metalness", ("metallic", "metal plate")),
    ("Bricks_d", ("basecolor", "bricks")),
    ("Collection_Chair", (None, "collection chair")),
    ("Fabric_AmbientOcclusion", ("ao", "fabric")),
])
def test_detect_map(stem, expected):
    assert C.detect_map(stem) == expected


@pytest.fixture
def library(tmp_path):
    r = str(tmp_path)
    # PBR material, Poly Haven style
    for m in ("diff", "nor_gl", "rough", "disp", "ao"):
        touch(r, "Downloads/rock_wall_%s_4k.jpg" % m)
    # second material in the same folder, Poliigon style
    for m in ("COL_VAR1", "NRM", "ROUGHNESS", "METALNESS"):
        touch(r, "Downloads/WoodFine001_%s_3K_METALNESS.png" % m)
    touch(r, "Downloads/WoodFine001_Preview1.png")
    # an unrelated model dropped into the same Downloads folder must not swallow them
    touch(r, "Downloads/office_chair.fbx")
    # model in several formats with a textures subfolder
    touch(r, "Models/Chair/chair.fbx")
    touch(r, "Models/Chair/chair.obj")
    touch(r, "Models/Chair/chair.mtl")
    touch(r, "Models/Chair/chair_preview.jpg")
    touch(r, "Models/Chair/textures/chair_BaseColor.png")
    touch(r, "Models/Chair/textures/chair_Normal.png")
    # HDRI with tonemapped jpg
    touch(r, "HDRI/sunset_4k.hdr")
    touch(r, "HDRI/sunset_4k.jpg")
    # DAZ library
    duf = json.dumps({"file_version": "0.6.0.0", "asset_info": {
        "id": "/People/Genesis 9/Genesis 9.duf", "type": "figure",
        "contributor": {"author": "DAZ 3D"}}}).encode()
    touch(r, "DAZ/People/Genesis 9/Genesis 9.duf", gzip.compress(duf))
    touch(r, "DAZ/People/Genesis 9/Genesis 9.duf.png", b"png")
    pose = json.dumps({"asset_info": {"type": "preset_pose"}}).encode()
    touch(r, "DAZ/People/Genesis 9/Poses/Wave.duf", pose)
    touch(r, "DAZ/People/Genesis 9/Poses/Wave.png", b"png")
    touch(r, "DAZ/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf")
    touch(r, "DAZ/Runtime/Textures/skin.jpg")
    # junk
    touch(r, "Downloads/readme.txt")
    touch(r, "Downloads/random_photo.jpg")
    return r


def by_name(assets):
    return {a.name: a for a in assets}


def test_scan_groups_everything(library):
    assets = scan_root(library)
    names = by_name(assets)
    types = sorted((a.type, a.name) for a in assets)
    assert ("material", "Rock Wall") in types
    assert ("material", "Wood Fine001") in types
    assert ("model", "Chair") in types
    assert ("hdri", "Sunset") in types
    assert ("daz", "Genesis 9") in types
    assert ("daz", "Wave") in types
    # textures in Chair/textures were absorbed into the model
    assert not any(a.type == "material" and "Chair" in a.name for a in assets)
    assert ("model", "Office Chair") in types
    assert not names["Office Chair"].maps
    assert ("image", "Random Photo") in types
    assert len(assets) == 8, types

    rock = names["Rock Wall"]
    assert set(rock.maps) == {"basecolor", "normal", "roughness", "height", "ao"}
    assert rock.resolution == "4K"

    wood = names["Wood Fine001"]
    assert set(wood.maps) == {"basecolor", "normal", "roughness", "metallic"}
    assert wood.preview.endswith("WoodFine001_Preview1.png")

    chair = names["Chair"]
    assert chair.formats == [".fbx", ".obj"]
    assert chair.primary.endswith("chair.fbx")
    assert set(chair.maps) == {"basecolor", "normal"}
    assert chair.preview.endswith("chair_preview.jpg")
    assert any(f.endswith("chair.mtl") for f in chair.files)

    hdri = names["Sunset"]
    assert hdri.preview.endswith("sunset_4k.jpg")

    g9 = names["Genesis 9"]
    assert g9.subtype == "Figure"
    assert g9.meta["author"] == "DAZ 3D"
    assert g9.preview.endswith("Genesis 9.duf.png")
    assert names["Wave"].subtype == "Pose"


def test_dsf_only_when_asked(library):
    assert not any(a.primary.endswith(".dsf") for a in scan_root(library))
    assert any(a.primary.endswith(".dsf") for a in scan_root(library, include_dsf=True))


def test_index_search_and_user_data(library, tmp_path):
    idx = Index(str(tmp_path / "db" / "lib.sqlite"))
    lib = idx.add_library(library)
    assert idx.replace_library_assets(lib, scan_root(library)) == 8
    assert {r.name for r in idx.search("rock")} == {"Rock Wall"}
    # folder names are searchable too, so the pose inside "Genesis 9/" matches
    assert {r.name for r in idx.search("gen")} == {"Genesis 9", "Wave"}
    assert {r.name for r in idx.search(types=["daz"], subtype="Pose")} == {"Wave"}
    assert {r.name for r in idx.search(ext=".hdr")} == {"Sunset"}
    chair = idx.search("chair", types=["model"], sort="name")[0]
    idx.set_favorite(chair.id, True)
    idx.set_tags(chair.id, "furniture, wood")
    # rescan keeps favorites and tags
    idx.replace_library_assets(lib, scan_root(library))
    assert [r.name for r in idx.search(favorites=True)] == [chair.name]
    assert [r.name for r in idx.search("furniture")] == [chair.name]
    assert idx.counts()["material"] == 2


def test_bridge_writes_atomic_job(library, tmp_path):
    idx = Index(str(tmp_path / "lib.sqlite"))
    lib = idx.add_library(library)
    idx.replace_library_assets(lib, scan_root(library))
    row = idx.search("rock")[0]
    q = str(tmp_path / "queue")
    path = bridge.send(row, "blender", {"assign": "selected"}, queue_dir=q)
    job = json.load(open(path))
    assert job["asset"]["type"] == "material"
    assert set(job["asset"]["maps"]) == {"basecolor", "normal", "roughness", "height", "ao"}
    assert bridge.pending("blender", q) == 1
    assert not [n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")]


def test_pose_files_in_an_expressions_folder_are_expressions(tmp_path):
    touch(tmp_path, "Expressions/DAZ/People/Genesis 9/Expressions/V/Grin.duf", b'{"asset_info": {"type": "preset_pose"}}')
    touch(tmp_path, "Expressions/DAZ/People/Genesis 9/Poses/V/Sit.duf", b'{"asset_info": {"type": "preset_pose"}}')
    found = {a.name: a.subtype for a in scan_root(str(tmp_path / "Expressions" / "DAZ"))}
    assert found == {"Grin": "Expression", "Sit": "Pose"}


def test_expressions_of_an_older_library_are_named_once(tmp_path):
    from assetloom.classify import is_expression
    from assetloom.db import Index
    assert is_expression("People/G9/Poses/Vendor/Expressions/a.duf") and is_expression("x\\Expressions 2\\a.duf")
    assert is_expression("People/G9/Expressions/Cowgirl Pose V1/a.duf")
    assert not is_expression("People/G9/Expressions/Head Poses/a.duf")
    assert not is_expression("People/G9/Poses and Expressions/a.duf") and not is_expression("People/Expression.duf")
    path = str(tmp_path / "l.sqlite")
    ix = Index(path)
    lib = str(tmp_path / "Expressions" / "lib")
    ix.conn.execute("INSERT INTO libraries(id, path, name) VALUES (1, ?, 'x')", (lib,))
    for aid, rel in (("a", "People/Expressions/Grin.duf"), ("b", "People/Poses/Sit.duf")):
        ix.conn.execute("INSERT INTO assets(id, library_id, type, subtype, name, dir, primary_path, meta) "
                        "VALUES (?, 1, 'daz', 'Pose', ?, '', ?, '{}')", (aid, aid, lib + "/" + rel))
        ix.conn.execute("INSERT INTO assets_fts VALUES (?, ?, 'Pose', '', '')", (aid, aid))
    ix.conn.execute("PRAGMA user_version=0")
    ix.conn.commit()
    ix.conn.close()
    ix = Index(path)
    assert dict(ix.conn.execute("SELECT id, subtype FROM assets")) == {"a": "Expression", "b": "Pose"}
    assert [r[0] for r in ix.conn.execute("SELECT id FROM assets_fts WHERE assets_fts MATCH 'expression'")] == ["a"]
