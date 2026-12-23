"""Library items as assets in Blender's Asset Browser (with a stand-in for Blender)."""
import json
import os
import stat
import sys

import pytest
from PIL import Image

from assetloom import blenderassets as B
from assetloom import config
from assetloom.db import Index
from assetloom.scanner import scan_root

FAKE = '''#!%s
import json, os, sys
for job in json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")):
    a = job["asset"]
    print("ASSETLOOM_START", a["id"], flush=True)
    if a["name"].startswith("Crash"):
        os._exit(11)
    if a["name"].startswith("Broken"):
        print("ASSETLOOM_FAILED", a["id"], "not a model", flush=True)
        continue
    os.makedirs(os.path.dirname(job["out"]), exist_ok=True)
    json.dump(job, open(job["out"], "w"))
    print("ASSETLOOM_DONE", a["id"], flush=True)
'''


@pytest.fixture
def setup(tmp_path, monkeypatch):
    if sys.platform.startswith("win"):
        pytest.skip("the stand-in for Blender is a script")
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "THUMB_DIR", str(tmp_path / "home/thumbs"))
    lib = tmp_path / "lib"
    for name in ("OakPlanks", "RedBrick"):
        (lib / name).mkdir(parents=True)
        for kind in ("Color", "Roughness"):
            Image.new("RGB", (32, 32), (120, 80, 40)).save(lib / name / ("%s_1K_%s.png" % (name, kind)))
    for name in ("Broken", "Crash", "Vase"):
        (lib / name).mkdir()
        (lib / name / (name + ".obj")).write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nf 1 2 3\n")
    idx = Index(str(tmp_path / "db.sqlite"))
    lid = idx.add_library(str(lib))
    idx.replace_library_assets(lid, scan_root(str(lib)))
    exe = tmp_path / "blender"
    exe.write_text(FAKE % sys.executable)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return idx, str(exe), str(tmp_path / "out")


def _rows(idx):
    return idx.search(types=list(B.TYPES))


def test_a_bad_file_does_not_stop_the_rest_and_a_second_run_only_does_changes(setup):
    idx, exe, out = setup
    steps = []
    r = B.export(_rows(idx), out, exe, ".", progress=lambda i, n: steps.append((i, n)))
    assert r["made"] == 3 and not r["stopped"] and steps[-1] == (5, 5)
    assert r["failed"] == {"Broken": "not a model", "Crash": "Blender crashed on this file"}
    assert json.load(open(os.path.join(config.HOME, "blender_assets.json")))["directory"] == os.path.abspath(out)
    good = [x for x in _rows(idx) if x.name not in ("Broken", "Crash")]
    assert B.export(good, out, exe, ".")["same"] == 3
    oak = next(x for x in good if x.name.startswith("Oak"))
    idx.set_tags(oak.id, "dark floor, mine")
    r = B.export([x for x in _rows(idx) if x.name in {g.name for g in good}], out, exe, ".")
    assert (r["made"], r["same"]) == (1, 2)
    job = json.load(open(os.path.join(out, B.read_manifest(out)[oak.id]["file"])))
    assert job["tags"][:2] == ["dark floor", "mine"] and os.path.isfile(job["preview"])


def test_catalogs_are_sorted_and_your_own_stay(setup):
    idx, exe, out = setup
    assert {x.name: B.catalog_path(x) for x in _rows(idx)}["Vase"] == "Models"
    paths = {B.catalog_path(x) for x in _rows(idx)}
    assert {"Materials/Wood", "Materials/Brick and tile"} <= paths
    os.makedirs(out)
    B.write_catalogs(out, paths)
    cats = os.path.join(out, B.CATALOGS)
    text = open(cats).read().replace("Materials/Wood:", "My floors:") + "11111111-2222-3333-4444-555555555555:Mine:Mine\n"
    open(cats, "w").write(text)
    B.write_catalogs(out, paths | {"HDRIs/Night"})
    now = open(cats).read()
    assert now.startswith(text) and "HDRIs/Night" in now and "Materials/Wood:" not in now
    assert now.count("VERSION 1") == 1


def test_stopping_keeps_what_is_done(setup):
    idx, exe, out = setup
    done = []
    r = B.export(_rows(idx), out, exe, ".", progress=lambda i, n: done.append(i), cancelled=lambda: len(done) >= 1)
    assert r["stopped"] and len(B.read_manifest(out)) == r["made"] <= 1


def test_a_blender_that_does_not_start_is_reported(setup):
    idx, _exe, out = setup
    with pytest.raises(RuntimeError, match="did not start"):
        B.export(_rows(idx), out, "/bin/true", ".")
