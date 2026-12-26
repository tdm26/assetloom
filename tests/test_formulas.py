import gzip
import json
import os

import pytest

from assetloom import bridge, config, dazfile, formulas


@pytest.fixture(autouse=True)
def _nothing_checked_yet():
    path = os.path.join(config.HOME, formulas.STATE)
    if os.path.exists(path):
        os.remove(path)


def line(bone, val, slider="G9:#Shape?value"):
    return {"output": "%s:/data/x.dsf#%s?end_point/x" % (bone, bone), "operations": [
        {"op": "push", "url": slider}, {"op": "push", "val": val}, {"op": "mult"}]}


def morph(root, name, lines, packed=True, folder="data/DAZ 3D/Genesis 9/Base/Morphs/Maker/Product"):
    p = root.joinpath(*folder.split("/"), name)
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({"file_version": "0.6.0.0", "modifier_library": [{"id": "Shape", "name": "Sh\u00e4pe", "formulas": lines}]},
                     ensure_ascii=False).encode()
    p.write_bytes(gzip.compress(raw) if packed else raw)
    return p


def values(p):
    raw = p.read_bytes()
    d = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    return [f["operations"][1].get("val") for f in d["modifier_library"][0]["formulas"]]


def test_a_value_set_twice_becomes_one_formula():
    curve = {"output": "a", "operations": [{"op": "push", "url": "u"}, {"op": "push", "val": [0, 1]}, {"op": "spline_tcb"}]}
    other = {**curve, "operations": curve["operations"][:1]}
    assert formulas.merge([line("hip", -0.5), line("neck", 1), line("hip", 2.0)]) == ([line("hip", 1.5), line("neck", 1)], 1, 0)
    assert formulas.merge([line("hip", 2), line("hip", 2)]) == ([line("hip", 2)], 1, 0)         # the same line twice
    assert formulas.merge([line("hip", 1), line("hip", 1, "G9:#Other?value")])[1:] == (0, 0)    # two sliders: fine
    assert formulas.merge([curve, other]) == ([curve, other], 0, 1)                             # not ours to guess
    mult = [{**line("hip", v), "stage": "mult"} for v in (2, 3)]
    assert formulas.merge(mult) == (mult, 0, 1)


def test_only_double_files_are_repaired_and_can_be_put_back(tmp_path):
    root = tmp_path / "lib"
    bad = morph(root, "Bad.dsf", [line("hip", 1e-7), line("hip", 2.5), line("neck", 3)])
    plain = morph(root, "Plain.dsf", [line("hip", 1), line("hip", 1.5)], packed=False)
    good = morph(root, "Good.dsf", [line("hip", 1), line("neck", 2)])
    shirt = morph(root, "Shirt.dsf", [line("hip", 1), line("hip", 2)], folder="data/Maker/Shirt")
    (bad.parent / "Broken.dsf").write_bytes(b"\x1f\x8bnot a zip")
    was = {p: p.read_bytes() for p in (bad, plain, good, shirt)}
    seen = formulas.check([str(root)], log_files=[])
    assert seen["looked"] == 4 and {os.path.basename(f[0]) for f in seen["found"]} == {"Bad.dsf", "Plain.dsf"}
    assert all(p.read_bytes() == b for p, b in was.items())              # looking changes nothing
    # DAZ Studio's own log names files elsewhere, too, and pairs that nobody can join
    log = tmp_path / "log.txt"
    block = "2026 [WARNING] :: x.cpp(888): Duplicate formula found:\nPrevious:\n\tFile: %s\n\tOwner: G9\n\tOutput: x\nDuplicate:\n\tFile: %s\n\tOwner: G9\n"
    log.write_text(block % (("/data/Maker/Shirt/Shirt.dsf",) * 2) + block % (
        "/data/Maker/Shirt/Shirt.dsf", "/data/DAZ 3D/Genesis 9/Base/Morphs/Maker/Product/Good.dsf"))
    res = formulas.check([str(root)], fix=True, log_files=[str(log)])
    assert sorted(map(os.path.basename, res["fixed"])) == ["Bad.dsf", "Plain.dsf", "Shirt.dsf"] and not res["failed"]
    assert len(res["pairs"]) == 1 and res["looked"] == 1
    assert values(bad) == [2.5000001, 3] and values(plain) == [2.5] and values(shirt) == [3]
    assert bad.read_bytes()[:2] == b"\x1f\x8b" and plain.read_bytes()[:1] == b"{"
    assert good.read_bytes() == was[good] and not list(root.rglob("*.assetloom"))
    assert formulas.check([str(root)], fix=True, log_files=[str(log)])["fixed"] == []
    # one changed since: it is left alone
    morph(root, "Plain.dsf", [line("hip", 9)], packed=False)
    back, left = formulas.undo()
    assert {os.path.basename(p) for p in back} == {"Bad.dsf", "Shirt.dsf"} and [os.path.basename(p) for p in left] == ["Plain.dsf"]
    assert bad.read_bytes() == was[bad] and values(plain) == [9]
    # what was put back stays that way, until it is asked for
    assert formulas.check([str(root)], fix=True, log_files=[])["fixed"] == []
    assert [os.path.basename(p) for p in formulas.check([str(root)], fix="all", log_files=[])["fixed"]] == ["Bad.dsf"]


def test_the_check_runs_in_its_own_process(tmp_path):
    root = tmp_path / "lib"
    morph(root, "Good \u00e4.dsf", [line("hip", 1)])
    assert formulas.run([str(root)])["found"] == []


def test_a_new_morph_is_repaired_and_said(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
    from assetloom.ui import formulacheck
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "lib"
    bad = morph(root, "Grace.dsf", [line("hip", 1), line("hip", 2)])
    win = QMainWindow()
    win.settings, win.scan_worker, win.install_libraries = {"fix_formulas": False}, None, lambda: [str(root)]
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: said.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    assert not formulacheck.start(win)                                   # switched off
    win.settings.clear()
    monkeypatch.setattr(formulas, "run", lambda roots, fix, stopped: formulas.check(roots, fix, log_files=[]))
    assert formulacheck.start(win)
    win.formula_worker.wait()
    app.processEvents()
    assert values(bad) == [3] and "Grace repaired" in win.formula_label.text() and not said
    win.formula_label.linkActivated.emit("x")
    assert "Repaired 1 morph file that" in said[0] and "Grace" in said[0]
    formulacheck.put_back(win)
    assert values(bad) == [1, 2] and "1 original is put back" in said[1]


def test_clothing_says_which_figure_it_was_made_on(tmp_path):
    root = tmp_path / "lib"
    (root / "Runtime").mkdir(parents=True)
    (root / "People/Runtime/Support").mkdir(parents=True)       # a product unpacked one folder too deep (TDM's library)

    def item(rel, base, name="Hood"):
        dsf = root / "data/V" / name / (name + ".dsf")
        dsf.parent.mkdir(parents=True, exist_ok=True)
        dsf.write_bytes(gzip.compress(json.dumps({"node_library": [{"id": name, "presentation": {
            "type": "Follower/Wardrobe", "preferred_base": base}}]}, indent=1).encode()))
        duf = root / rel
        duf.parent.mkdir(parents=True, exist_ok=True)
        duf.write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {"nodes": [
            {"id": "a", "url": "/data/V/%s/%s.dsf#%s" % (name, name, name)}]}}))
        return str(duf)
    for base, want in (("/Genesis 8/Female", "Genesis 8 Female"), ("/Genesis 8/Female 8_1", "Genesis 8.1 Female"),
                       ("/Genesis 9/Base", "Genesis 9"), ("/Genesis/Base", "Genesis"), ("", "")):
        assert dazfile.made_on(item("People/Genesis 9/Clothing/V/Hood.duf", base), str(root)) == want
    item("People/Genesis 9/Clothing/V/Hood.duf", "/Genesis 8/Female")       # on the wrong shelf
    row = type("R", (), dict(id="1", type="daz", subtype="Wardrobe", name="Hood", files=[], maps={}, formats=[], dir="", meta={"figure": "Genesis 9"},
                             primary_path=str(root / "People/Genesis 9/Clothing/V/Hood.duf")))()
    assert bridge.make_job(row, "daz")["asset"]["figure"] == "Genesis 8 Female"
    assert bridge.make_job(row, "blender")["asset"]["figure"] == "Genesis 9"
    item("People/Genesis 9/Clothing/V/Hood.duf", "/Genesis 8/Base")
    row.meta = {"figure": "Genesis 8 Male"}
    assert bridge.make_job(row, "daz")["asset"]["figure"] == "Genesis 8 Male"
