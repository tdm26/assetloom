"""Run the DAZ Script files against small JavaScript stand-ins for DAZ's API (needs Node)."""
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(__file__)
DAZ = os.path.join(HERE, "..", "hosts", "daz")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")


def _build(script: str, home: str, out: str) -> str:
    core = open(os.path.join(DAZ, "assetloom_core.dsi"), encoding="utf-8").read()
    src = core if script is None else open(os.path.join(DAZ, script), encoding="utf-8").read()
    src = src.replace("// %%ASSETLOOM_CORE%%", core).replace("%%ASSETLOOM_HOME%%", home.replace("\\", "/"))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(src)
    return out


def _node(test: str, *args, cwd):
    shutil.copy(os.path.join(HERE, "daz_mock", "mock.js"), os.path.join(cwd, "mock.js"))
    shutil.copy(os.path.join(HERE, "daz_mock", test), os.path.join(cwd, test))
    return subprocess.run([NODE, test, *args], cwd=cwd, capture_output=True, text=True, timeout=60)


def test_core_apply_and_queue(tmp_path):
    home = tmp_path / "home"
    for d in ("queue/daz", "queue/blender", "logs"):
        (home / d).mkdir(parents=True)
    _build(None, str(home), str(tmp_path / "core.js"))
    r = _node("core_test.js", "core.js", cwd=tmp_path)
    assert "ALL DAZ MOCK CHECKS PASSED" in r.stdout, r.stdout + r.stderr


def test_the_listener_renews_itself_and_never_runs_twice(tmp_path):
    home = tmp_path / "home"
    for d in ("queue/daz", "logs"):
        (home / d).mkdir(parents=True)
    _build("AssetLoom Listener (stay running).dsa", str(home), str(tmp_path / "listener.js"))
    r = _node("listener_test.js", "listener.js", str(home), cwd=tmp_path)
    assert "LISTENER MOCK PASSED" in r.stdout, r.stdout + r.stderr


def test_browser_category_filter(tmp_path):
    from assetloom import services
    from assetloom.db import Index
    lib = tmp_path / "Library"
    subprocess.run([os.sys.executable, os.path.join(HERE, "..", "tools", "make_test_daz_library.py"),
                    str(lib), "25"], check=True, capture_output=True)
    ix = Index(str(tmp_path / "l.sqlite"))
    services.rescan_library(ix, ix.add_library(str(lib), "L", "daz"))
    home = tmp_path / "home"
    home.mkdir()
    services.export_daz_index(ix, str(home / "daz_index.json"), str(tmp_path / "thumbs"))
    _build("AssetLoom Browser.dsa", str(home), str(tmp_path / "browser.js"))
    r = _node("browser_test.js", "browser.js", str(home / "daz_index.json"), cwd=tmp_path)
    assert "BROWSER MOCK PASSED" in r.stdout, r.stdout + r.stderr


def test_compatibility_probe_and_apply(tmp_path):
    import json
    home = tmp_path / "home"
    (home / "logs").mkdir(parents=True)
    out = tmp_path / "probe_result.json"
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"figure": "/People/Genesis 9.duf", "node_id": "Genesis9", "quit": True,
                               "out": str(out), "items": [
                                   {"kind": "morph", "path": "/m/x.dsf", "id": "body_bs_Muscular"},
                                   {"kind": "morph", "path": "/m/missing.dsf", "id": "not_there"},
                                   {"kind": "pose", "path": "/p/pose.duf"},
                                   {"kind": "material", "path": "/p/skin.duf"},
                                   {"kind": "wearable", "path": "/p/dress.duf"},
                                   {"kind": "wearable", "path": "/p/prop.duf"},
                                   {"kind": "shape", "path": "/p/nothing.duf"},
                                   {"kind": "pose", "path": "/p/bad.duf"}]}))
    _build("AssetLoom Compatibility Probe.dsa", str(home), str(tmp_path / "probe.js"))
    r = _node("probe_test.js", "probe.js", str(job), str(out), cwd=tmp_path)
    assert "PROBE MOCK PASSED" in r.stdout, r.stdout + r.stderr
