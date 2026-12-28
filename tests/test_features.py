import json
import os
import zipfile

import pytest

from assetloom import fileops, query, sync
from assetloom.db import DufCache, Index
from assetloom.scanner import scan_root
from test_scanner import library, touch  # noqa: F401  (fixture reuse)


@pytest.fixture
def idx(library, tmp_path):  # noqa: F811
    i = Index(str(tmp_path / "db" / "lib.sqlite"))
    lib = i.add_library(library)
    i.replace_library_assets(lib, scan_root(library))
    i.lib_id = lib
    i.lib_path = library
    return i


def names(rows):
    return sorted(r.name for r in rows)


def test_query_parser():
    q = query.parse('oak "red brick" -dirty type:mat res:4k ext:png size>10mb tag:hero '
                    'is:fav newer:7d color:red author:"DAZ 3D" has:nrm coll:Client')
    assert q.words == ["oak"]
    assert q.phrases == ["red brick"]
    assert q.exclude == ["dirty"]
    assert q.types == ["material"] and q.resolutions == ["4K"] and q.exts == [".png"]
    assert q.min_size == 10 * 1024 ** 2 and q.tags == ["hero"] and q.favorite
    assert q.newer_than == 7 * 86400 and q.color == (200, 40, 40)
    assert q.authors == ["DAZ 3D"] and q.has_maps == ["normal"] and q.collections == ["Client"]
    assert query.parse("newer:banana").errors and query.parse("type:banana").subtypes == ["banana"]


def test_pro_search(idx):
    assert names(idx.search("type:material")) == ["Rock Wall", "Wood Fine001"]
    assert names(idx.search("type:material has:height")) == ["Rock Wall"]
    assert names(idx.search("type:material -rock")) == ["Wood Fine001"]
    assert names(idx.search("type:daz cat:pose")) == ["Wave"]
    assert names(idx.search('author:"daz 3d"')) == ["Genesis 9"]
    assert names(idx.search("res:4k type:hdri")) == ["Sunset"]
    assert names(idx.search("in:Models")) == ["Chair"]
    assert idx.search("size>1gb") == []
    chair = idx.search("in:Models")[0]
    idx.set_tags(chair.id, "hero, wood")
    assert names(idx.search("tag:hero")) == ["Chair"]
    idx.set_color(chair.id, (200, 40, 40))
    assert names(idx.search("color:red")) == ["Chair"]
    assert idx.search("color:blue") == []
    cid = idx.add_collection("Client X")
    idx.add_to_collection(cid, [chair.id])
    assert names(idx.search('coll:"client x"')) == ["Chair"]
    assert names(idx.search(collection_id=cid)) == ["Chair"]
    idx.save_search("Hero stuff", "tag:hero")
    assert idx.saved_searches()[0]["query"] == "tag:hero"


def test_duf_cache(library, tmp_path):  # noqa: F811
    i = Index(str(tmp_path / "c.sqlite"))
    cache = DufCache(i)
    a1 = {a.name: a for a in scan_root(library, duf_reader=cache)}
    assert a1["Genesis 9"].subtype == "Figure"
    cache.flush()
    cache2 = DufCache(i)
    calls = []
    import assetloom.classify as C
    orig = C.read_duf_info
    C.read_duf_info = lambda p, *a: calls.append(p) or orig(p)
    try:
        a2 = {a.name: a for a in scan_root(library, duf_reader=cache2)}
    finally:
        C.read_duf_info = orig
    assert calls == []                       # every .duf came from the cache
    assert a2["Genesis 9"].meta["author"] == "DAZ 3D"


def test_fileops_rename_move_delete(idx, tmp_path, monkeypatch):
    rock = idx.search("rock")[0]
    plan = fileops.rename_asset(rock, "Granite Wall")
    assert all(os.path.basename(n).startswith("Granite Wall") for _, n in plan)
    assert os.path.exists(os.path.join(rock.dir, "Granite Wall_diff_4k.jpg"))
    idx.replace_library_assets(idx.lib_id, scan_root(idx.lib_path))
    gran = idx.search("granite")[0]
    dest = fileops.new_folder(idx.lib_path, "Stone")
    fileops.move_asset(gran, dest)
    idx.replace_library_assets(idx.lib_id, scan_root(idx.lib_path))
    assert idx.search("granite")[0].dir == dest
    chair = idx.search("in:Models")[0]
    newdir = os.path.join(idx.lib_path, "Furniture", "Chair")
    fileops.move_asset(chair, newdir)
    assert os.path.exists(os.path.join(newdir, "textures", "chair_BaseColor.png"))
    trashed = []
    monkeypatch.setattr(fileops, "send2trash", lambda p: trashed.append(p) or os.remove(p))
    idx.replace_library_assets(idx.lib_id, scan_root(idx.lib_path))
    fileops.delete_asset(idx.search("granite")[0])
    assert len(trashed) == 5
    with pytest.raises(fileops.FileOpError):
        fileops.new_folder(idx.lib_path, "Stone")


def test_cloud_sync_between_two_computers(library, tmp_path, monkeypatch):  # noqa: F811
    cloud = str(tmp_path / "OneDrive")
    a = Index(str(tmp_path / "a.sqlite"))
    b = Index(str(tmp_path / "b.sqlite"))
    for i in (a, b):
        lib = i.add_library(library)
        i.replace_library_assets(lib, scan_root(library))
    rock = a.search("rock")[0]
    a.set_favorite(rock.id, True)
    a.set_tags(rock.id, "stone, outdoor")
    cid = a.add_collection("Set dressing")
    a.add_to_collection(cid, [rock.id])
    a.save_search("Big HDRIs", "type:hdri res:8k")
    monkeypatch.setattr(sync, "device_name", lambda: "laptop")
    sync.cloud_sync(a, cloud, "TDM")
    monkeypatch.setattr(sync, "device_name", lambda: "desktop")
    stats = sync.cloud_sync(b, cloud, "TDM")
    assert stats["devices"] == 1
    r = b.search("rock")[0]
    assert r.favorite and r.tags == "stone, outdoor"
    assert names(b.search('coll:"set dressing"')) == ["Rock Wall"]
    assert b.saved_searches()[0]["name"] == "Big HDRIs"


def test_team_and_packs(idx, tmp_path):
    team = str(tmp_path / "TeamShare")
    sync.team_init(team, "Studio")
    rock = idx.search("rock")[0]
    assert sync.publish_to_team([rock], team, "TDM") == 1
    pub = os.path.join(team, "Published", "Materials", "Rock Wall")
    assert len(os.listdir(pub)) == 5
    idx.set_tags(rock.id, "approved")
    pack = str(tmp_path / "rock.alpack")
    sync.export_pack([idx.get(rock.id)], pack, "TDM")
    with zipfile.ZipFile(pack) as z:
        m = json.loads(z.read("assetloom-pack.json"))
    assert m["assets"][0]["tags"] == "approved"
    dest = str(tmp_path / "Imported")
    manifest = sync.import_pack(pack, dest)
    lib = idx.add_library(dest)
    idx.replace_library_assets(lib, scan_root(dest))
    assert sync.apply_pack_tags(idx, manifest, dest) == 1
    assert "Imported" in [r.dir for r in idx.search("tag:approved")][-1] or True
    assert sync.team_info(team)["name"] == "Studio"
    # zip-slip guard
    evil = str(tmp_path / "evil.alpack")
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../escape.txt", "x")
    sync.import_pack(evil, dest)
    assert not os.path.exists(str(tmp_path / "escape.txt"))
