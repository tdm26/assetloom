"""Verified DAZ compatibility (0.7): verdicts come from file contents, not names."""
import gzip
import json
import os
import time
from types import SimpleNamespace

import pytest

from compat_fixture import G9, M, make_library, morph
from assetloom import compat, compat_jobs, dazfile, hostenv
from assetloom.compat_store import CompatStore


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "My DAZ 3D Library"
    P = make_library(str(root))
    store = CompatStore(str(tmp_path / "compat.sqlite"))
    compat.index_roots(store, [str(root)])
    eng = compat.CompatEngine(store, [str(root)], "daz=1|diffeo=5.2.0|blender=4.2")
    return P, store, eng, str(root)


def _by_path(results):
    return {r["path"]: r for r in results}


def test_morph_reader_uses_file_contents(lib):
    P, store, eng, root = lib
    f = dazfile.read_dsf(P["muscular"])
    assert f["kind"] == "morph" and f["vertex_count"] == 25182 and f["label"] == "Muscular"
    assert f["parent"] == "/data/daz 3d/genesis 9/base/genesis9.dsf#genesis9"
    assert dazfile.read_dsf(P["hd"])["hd"] is True
    assert dazfile.read_dsf(P["jcm"])["visible"] is False
    assert dazfile.read_dsf(P["erc"])["erc_bones"] == ["l_thigh"]
    g = dazfile.read_dsf(P["g9"])
    assert g["kind"] == "figure" and g["generation"] == "Genesis 9" and "l_upperarm" in g["bones"]
    assert "Body" in g["surfaces"] and g["geometry_id"] == "Genesis9-1"


def test_head_read_survives_huge_formula_block(tmp_path):
    big = ["/data/DAZ 3D/Genesis 9/Base/Morphs/x/m%04d.dsf#m%04d" % (i, i) for i in range(4000)]
    p = morph(str(tmp_path), M + "/V/big.dsf", "big", G9 + "#Genesis9", 25182, "Big", reads=big)
    assert os.path.getsize(p) > 0
    f = dazfile.read_dsf(p, head_limit=32 * 1024)   # formulas push the morph data past the head
    assert f["vertex_count"] == 25182 and f["kind"] == "morph"


def test_genesis9_options_are_verified_and_categorized(lib):
    P, store, eng, root = lib
    targets, facts, msg = eng.targets_for(P["g9_duf"])
    assert msg == "" and [t["generation"] for t in targets] == ["Genesis 9", "Genesis 9 Mouth", "Genesis 9 Eyes"]
    res = _by_path(eng.evaluate(targets, facts))
    S = lambda k: res[P[k]]["status"]
    C = lambda k: res[P[k]]["sub"]
    # morphs: the target and vertex count inside the file decide, not the name
    assert S("muscular") == "compatible" and C("muscular") == "Muscle and body details"
    assert C("head_long") == "Head morphs" and C("nose") == "Face morphs" and C("height") == "Height and proportions"
    assert S("liar") == "incompatible"                                  # Genesis 8 vertex count
    assert P["g8_morph"] not in res                                     # "G9" in its name, but made for Genesis 8
    assert S("needs") == "needs_dependency" and res[P["needs"]]["deps"]
    assert res[P["hd"]]["transfer"] == "partial"
    assert res[P["jcm"]]["hidden"] is True
    assert C("smile") == "Facial expressions" and C("fangs") == "Teeth"
    # materials: surfaces + mesh id
    assert C("skin") == "Skin textures and skin changes" and S("skin") == "compatible"
    assert C("eyes") == "Eye color" and C("makeup") == "Makeup" and C("teeth") == "Teeth"
    assert S("missing_tex") == "needs_dependency" and res[P["missing_tex"]]["deps"] == ["/runtime/textures/v/not_there.jpg"]
    assert P["g8_skin"] not in res                                      # named "G9 Skin", made for Genesis 8's mesh
    assert res[P["aoa"]]["transfer"] == "partial"
    # poses: bones must exist
    assert C("stand") == "Poses" and C("wave") == "Animations" and C("smile_pose") == "Facial expressions"
    assert P["g8_pose"] not in res
    assert S("missing_expr") == "needs_dependency"
    assert S("puppeteer") == "not_transferable"
    # shape / character presets
    assert C("ava") == "Character-specific morphs" and S("ava") == "compatible"
    assert S("broken_char") == "needs_dependency"
    # wearables: rig + conform target
    assert C("dress") == "Clothing" and S("dress") == "compatible"
    assert C("hair") == "Hair and hairstyles" and res[P["hair"]]["transfer"] == "partial"     # dForce
    assert S("graft") == "partial"
    assert S("ghost") == "needs_dependency"
    assert P["shirt"] not in res


def test_clothing_target_gets_fitting_morphs_and_its_materials(lib):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["dress"])
    assert targets[0]["is_follower"] is True
    res = _by_path(eng.evaluate(targets, facts))
    assert res[P["dress_morph"]]["sub"] == "Clothing adjustments and fitting morphs"
    assert res[P["dress_mat"]]["sub"] == "Materials and surface changes"
    assert P["skin"] not in res and P["stand"] not in res


def test_character_preset_marks_its_own_morphs(lib):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["ava"])
    res = _by_path(eng.evaluate(targets, facts))
    assert res[P["head_long"]]["sub"] == "Character-specific morphs"
    assert res[P["muscular"]]["sub"] == "Muscle and body details"


def test_material_preset_is_not_a_target(lib):
    P, store, eng, root = lib
    targets, facts, msg = eng.targets_for(P["skin"])
    assert targets == [] and "Select a figure" in msg


def test_results_are_cached_and_refreshed_after_new_files(lib):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["g9_duf"])
    first = eng.evaluate(targets, facts)
    assert store.results(targets[0]["canon"], eng.stamp) is not None
    # a new morph arrives: the next index run reads it and the verdicts are recomputed
    time.sleep(0.01)
    new = morph(root, M + "/V/new.dsf", "body_New", G9 + "#Genesis9", 25182, "Brand New", region="Body")
    stats = compat.index_roots(store, [root])
    assert stats["read"] == 1 and stats["kept"] > 30
    again = _by_path(eng.evaluate(targets, facts))
    assert new in again and len(again) == len(first) + 1
    # a different DAZ / Diffeomorphic / Blender version invalidates stored verdicts
    eng2 = compat.CompatEngine(store, [root], "daz=2|diffeo=5.3|blender=4.3")
    assert store.results(targets[0]["canon"], eng2.stamp) is None
    os.remove(new)
    assert compat.index_roots(store, [root])["dropped"] == 1


def test_daz_and_blender_results_become_evidence(lib, tmp_path):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["g9_duf"])
    main = targets[0]
    res = eng.evaluate(targets, facts)
    rows = [r for r in res if r["path"] in (P["muscular"], P["stand"], P["nose"])]
    job = {"target": main["canon"], "out": str(tmp_path / "daz.json")}
    json.dump({"items": [{"path": P["stand"], "ok": True, "message": "Changed 20 bones"},
                         {"path": P["nose"], "ok": False, "message": "DAZ Studio did not attach this morph"}],
               "morphs": [{"name": "body_bs_Muscular",
                           "uri": "/data/DAZ%203D/Genesis%209/Base/Morphs/DAZ%203D/Base/xq_001.dsf#body_bs_Muscular"}],
               "errors": []}, open(job["out"], "w"))
    r = compat_jobs.ingest_daz(store, job, eng.stamp, eng)
    assert "3 items" in r["message"]
    bj = {"target": main["canon"], "out": str(tmp_path / "bl.json"), "items": []}
    json.dump({"diffeo": "5.2.0", "items": [{"path": P["muscular"], "ok": True, "message": "moves 812 vertices"}],
               "errors": []}, open(bj["out"], "w"))
    compat_jobs.ingest_blender(store, bj, eng.stamp)
    after = _by_path(eng.evaluate(targets, facts))
    assert after[P["muscular"]]["evidence"] == "blender"
    assert after[P["stand"]]["evidence"] == "daz"
    assert any("DAZ Studio check failed" in x for x in after[P["nose"]]["reasons"])
    assert rows  # sanity


def test_blender_failure_downgrades_transfer(lib, tmp_path):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["g9_duf"])
    bj = {"target": targets[0]["canon"], "out": str(tmp_path / "bl.json"),
          "items": [{"path": P["skin"]}, {"path": P["stand"]}]}
    json.dump({"items": [], "errors": ["Diffeomorphic: Cannot find Genesis9.dsf"]}, open(bj["out"], "w"))
    compat_jobs.ingest_blender(store, bj, eng.stamp)
    after = _by_path(eng.evaluate(targets, facts))
    assert after[P["skin"]]["transfer"] == "partial"
    assert any("Figure import failed" in x for x in after[P["skin"]]["reasons"])


def test_apply_job_goes_to_the_host_queue(lib, tmp_path):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["g9_duf"])
    r = _by_path(eng.evaluate(targets, facts))[P["muscular"]]
    path = compat_jobs.queue_apply("blender", r, targets[0], value=0.4, content_dirs=[root],
                                   queue_dir=str(tmp_path / "queue"))
    job = json.load(open(path))
    assert job["action"] == "apply_mod" and job["mod"]["kind"] == "morph"
    assert job["mod"]["id"] == "body_bs_Muscular" and job["mod"]["value"] == 0.4
    assert job["mod"]["target"] == targets[0]["canon"] and job["mod"]["content_dirs"] == [root]


def test_figure_file_for_checks(lib):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["ava"])
    assert compat_jobs.figure_file(eng, targets[0], P["ava"]) == P["g9_duf"]
    assert compat_jobs.figure_file(eng, targets[0], P["g9_duf"]) == P["g9_duf"]


def test_summary_tree_counts_only_requested_statuses(lib):
    P, store, eng, root = lib
    targets, facts, _ = eng.targets_for(P["g9_duf"])
    res = eng.evaluate(targets, facts)
    tree = compat.summarize(res)
    flat = [r for g in tree.values() for lst in g.values() for r in lst]
    assert all(r["status"] != "incompatible" for r in flat)
    assert not any(r.get("hidden") for r in flat)
    assert set(tree) == {g for g, _ in compat.GROUPS}
    only = compat.summarize(res, include=("compatible",))
    assert all(r["status"] == "compatible" for g in only.values() for lst in g.values() for r in lst)


# ------------------------------------------------------------------ program detection
def test_detects_diffeomorphic_and_its_content_folders(tmp_path, monkeypatch):
    cfg = tmp_path / "blendercfg" / "4.2"
    ext = cfg / "extensions" / "user_default" / "import_daz"
    (ext / "to_daz_studio" / "Scripts" / "Diffeomorphic").mkdir(parents=True)
    (ext / "blender_manifest.toml").write_text('id = "import_daz"\nversion = "5.2.0"\n')
    (ext / "to_daz_studio" / "Scripts" / "Diffeomorphic" / "export_to_blender.dsa").write_text("// x")
    (cfg / "config").mkdir()
    (cfg / "config" / "userpref.blend").write_bytes(b"BLENDER...bl_ext.user_default.import_daz\0...")
    br = cfg / "scripts" / "addons" / "assetloom_bridge"
    br.mkdir(parents=True)
    (br / "blender_manifest.toml").write_text('version = "0.3.0"\n')
    settings = tmp_path / "import_daz_settings.json"
    settings.write_text(json.dumps({"daz-settings": {"contentDirs": ["C:/Users/Public/Documents/My DAZ 3D Library"]}}))
    monkeypatch.setattr(hostenv, "blender_config_dirs", lambda: [str(cfg)])
    monkeypatch.setattr(hostenv, "diffeo_settings_path", lambda: str(settings))
    monkeypatch.setattr(hostenv, "find_daz", lambda c="": None)
    monkeypatch.setattr(hostenv, "find_blender", lambda c="": None)
    lib_dir = str(tmp_path / "E" / "My DAZ 3D Library")
    info = hostenv.detect({}, [lib_dir])
    assert info["diffeo_version"] == "5.2.0" and info["diffeo_module"] == "bl_ext.user_default.import_daz"
    assert info["diffeo_enabled"] is True
    assert info["diffeo_export_script"].endswith("export_to_blender.dsa")
    assert info["diffeo_missing_dirs"] == [lib_dir]
    assert any("doesn't know 1 of your DAZ libraries" in i for i in info["issues"])
    assert any("reinstall it" in i for i in info["issues"])            # old AssetLoom add-on
    assert hostenv.add_dirs_to_diffeo([lib_dir]) == [lib_dir]
    assert os.path.exists(str(settings) + ".assetloom-backup")
    assert hostenv.detect({}, [lib_dir])["diffeo_missing_dirs"] == []
    assert hostenv.add_dirs_to_diffeo([lib_dir]) == []


def test_env_stamp_changes_with_versions():
    a = hostenv.env_stamp({"daz_version": "4.22", "diffeo_version": "5.2.0", "blender_version": "4.2"})
    b = hostenv.env_stamp({"daz_version": "4.23", "diffeo_version": "5.2.0", "blender_version": "4.2"})
    assert a != b


# ------------------------------------------------------------------ panel
def test_panel_lists_categories_with_counts(lib, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")     # runs without a display too
    from PySide6.QtWidgets import QApplication
    P, store, eng, root = lib
    app = QApplication.instance() or QApplication([])
    from assetloom.ui import compat_panel as cp
    monkeypatch.setattr(cp, "CompatStore", lambda path=None: CompatStore(path or store.path))
    monkeypatch.setattr(cp.compat_jobs, "start_index", lambda *a, **k: None)
    monkeypatch.setattr(cp.hostenv, "detect", lambda s, r: {"ok": ["Blender 4.2 found."], "issues": []})

    class Row:
        name, primary_path, type = "Genesis 9", P["g9_duf"], "daz"

    class Ix:
        conn = SimpleNamespace(execute=lambda *a: [])      # nothing was removed from the view

        def libraries(self):
            return [{"path": root, "kind": "daz", "mirror_of": None}]
    store.set_env("index_stamp", time.time())
    panel = cp.CompatPanel(Ix(), {}, os.getcwd(), None, row=Row())
    deadline = time.time() + 20
    while not panel.results and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert panel.results
    tops = [panel.tree.topLevelItem(i).text(0) for i in range(panel.tree.topLevelItemCount())]
    assert any(t.startswith("Body and Character Morphs (") for t in tops)
    assert any(t.startswith("Animation and Movement (") for t in tops)
    panel.search.setText("muscular")
    tops = [panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())]
    assert len(tops) == 1 and tops[0].text(0) == "Body and Character Morphs (1)"
    leaf = tops[0].child(0).child(0)
    assert leaf.text(0) == "Muscular" and "Fully compatible" in leaf.text(1)
    panel.tree.setCurrentItem(leaf)
    assert panel.apply_btn.isEnabled() and "Attaches to Genesis 9" in panel.details.toPlainText()
    monkeypatch.setattr(cp.compat_jobs, "queue_apply", lambda *a, **k: setattr(panel, "_sent", (a, k)))
    panel.dest.setCurrentIndex(panel.dest.findData("blender"))
    panel._apply()
    assert panel._sent[0][0] == "blender" and panel._sent[1]["value"] == 1.0
    panel.close()


# ------------------------------------------------------------------ Blender side (needs Blender's Python)
def test_blender_side_in_real_blender(tmp_path):
    """daztransfer.py and assetloom_verify.py in a real background Blender, against a
    stand-in for Diffeomorphic (tests/blender_stub/import_daz.py). Set ASSETLOOM_BPY_PYTHON
    to a Python that has the 'bpy' module (pip install bpy) to run it."""
    import subprocess
    py = os.environ.get("ASSETLOOM_BPY_PYTHON")
    if not py:
        pytest.skip("set ASSETLOOM_BPY_PYTHON to a Python with the bpy module")
    script = os.path.join(os.path.dirname(__file__), "blender_stub", "run_checks.py")
    r = subprocess.run([py, "-I", script], capture_output=True, text=True, timeout=300, cwd=str(tmp_path))
    assert "BLENDER SIDE PASSED" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_lighter_scene_in_real_blender(tmp_path):
    """Small textures and back, subdivision and heavy meshes. Needs ASSETLOOM_BPY_PYTHON."""
    import subprocess
    py = os.environ.get("ASSETLOOM_BPY_PYTHON")
    if not py:
        pytest.skip("set ASSETLOOM_BPY_PYTHON to a Python with the bpy module")
    script = os.path.join(os.path.dirname(__file__), "blender_stub", "run_lighten.py")
    r = subprocess.run([py, "-I", script], capture_output=True, text=True, timeout=300, cwd=str(tmp_path))
    assert "LIGHTEN PASSED" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_clothing_is_draped_in_real_blender():
    """Needs ASSETLOOM_BPY_PYTHON."""
    import subprocess
    py = os.environ.get("ASSETLOOM_BPY_PYTHON")
    if not py:
        pytest.skip("set ASSETLOOM_BPY_PYTHON to a Python with the bpy module")
    r = subprocess.run([py, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "diffeo", "run_drape.py")],
                       capture_output=True, text=True, timeout=120)
    assert "DRAPE PASSED" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_addon_starts_its_new_version_in_an_open_blender(tmp_path):
    """Needs ASSETLOOM_BPY_PYTHON."""
    py = os.environ.get("ASSETLOOM_BPY_PYTHON")
    if not py:
        pytest.skip("set ASSETLOOM_BPY_PYTHON to a Python with the bpy module")
    import subprocess
    r = subprocess.run([py, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "diffeo", "run_renew.py"),
                        str(tmp_path)], capture_output=True, text=True, timeout=120)
    assert "RENEW PASSED" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_real_figure_file_lists_bones_as_nodes(tmp_path):
    """Real DAZ figure files list every bone as a scene node: one target, not one per bone."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "diffeo"))
    import minigen
    root = str(tmp_path / "lib")
    P = minigen.build(root)
    store = CompatStore(str(tmp_path / "c.sqlite"))
    compat.index_roots(store, [root])
    eng = compat.CompatEngine(store, [root])
    targets, facts, _ = eng.targets_for(P["figure_duf"])
    assert len(targets) == 1 and targets[0]["is_follower"] is False
    res = _by_path(eng.evaluate(targets, facts))
    assert res[P["morph"]]["sub"] == "Head morphs" and res[P["morph"]]["status"] == "compatible"
    assert res[P["bad_morph"]]["status"] == "incompatible"
    assert res[P["material"]]["status"] == "compatible" and res[P["pose"]]["status"] == "compatible"


def test_with_real_diffeomorphic(tmp_path):
    """The real Diffeomorphic importer in a background Blender. Needs ASSETLOOM_BPY_PYTHON
    (a Python with bpy) and ASSETLOOM_DIFFEO_SCRIPTS (a folder whose addons/ holds
    import_daz and a copy of hosts/blender/assetloom_bridge)."""
    import subprocess
    py, scripts = os.environ.get("ASSETLOOM_BPY_PYTHON"), os.environ.get("ASSETLOOM_DIFFEO_SCRIPTS")
    if not py or not scripts:
        pytest.skip("set ASSETLOOM_BPY_PYTHON and ASSETLOOM_DIFFEO_SCRIPTS")
    env = dict(os.environ, BLENDER_USER_SCRIPTS=scripts)
    r = subprocess.run([py, "-I", os.path.join(os.path.dirname(__file__), "diffeo", "run_real.py")],
                       capture_output=True, text=True, timeout=600, cwd=str(tmp_path), env=env)
    assert "REAL DIFFEOMORPHIC PASSED" in r.stdout, r.stdout[-4000:] + r.stderr[-4000:]
