"""Which installed Blender opens a .blend file."""
import gzip
from types import SimpleNamespace

import pytest

from assetloom import render


@pytest.fixture
def pcs(tmp_path, monkeypatch):
    exes = {}
    for v in ("4.0", "4.5", "5.0"):
        d = tmp_path / ("Blender " + v)
        (d / v).mkdir(parents=True)
        (d / "blender").write_text("")
        exes[v] = str(d / "blender")
    monkeypatch.setattr(render, "find_blenders",
                        lambda configured="": list(dict.fromkeys([configured or exes["4.0"], *exes.values()])))
    return exes


def blend(tmp_path, name, head):
    p = tmp_path / name
    p.write_bytes(head + b"\0" * 64)
    return str(p)


def test_a_file_goes_to_a_blender_that_can_read_it(tmp_path, pcs):
    old = blend(tmp_path, "old.blend", b"BLENDER-v306RENDH")
    mid = blend(tmp_path, "mid.blend", b"BLENDER-v405RENDH")
    new = blend(tmp_path, "new.blend", b"(\xb5/\xfd`\x19\x05\x05\x07\0\xe4\nBLENDER17-01v0500REND")  # compressed
    odd = blend(tmp_path, "odd.blend", b"something else")
    packed = tmp_path / "gz.blend"
    packed.write_bytes(gzip.compress(b"BLENDER_v405RENDH" + b"\0" * 64))
    assert [render.blend_version(p) for p in (old, mid, new, odd, str(packed), str(tmp_path / "no.blend"))] == [
        (3, 6), (4, 5), (5, 0), None, (4, 5), None]
    pick = lambda p: render.blender_for(p, pcs["4.0"])
    assert pick(old) == pcs["4.0"] and pick(mid) == pcs["4.5"] and pick(new) == pcs["5.0"]
    assert pick(odd) == pcs["4.0"] and pick("chair.fbx") == pcs["4.0"]
    assert render.blender_for(mid, pcs["5.0"]) == pcs["5.0"]       # the one from Settings, when it can
    assert render.newer_blender(pcs["4.0"]) == (pcs["5.0"], "5.0")
    assert render.newer_blender(pcs["5.0"]) == ("", "")


def test_thumbnails_are_split_over_the_blenders(tmp_path, pcs, monkeypatch):
    started = []
    monkeypatch.setattr(render.subprocess, "Popen", lambda cmd, **k: started.append(cmd[0]) or SimpleNamespace(
        stdout=["ASSETLOOM_RENDERED /x/%s.png\n" % len(started)], wait=lambda: 0))
    monkeypatch.setattr("assetloom.bridge.make_job", lambda r, a: {"asset": {}})
    rows = [SimpleNamespace(id=n, type="model", primary_path=p) for n, p in (
        ("a", blend(tmp_path, "a.blend", b"BLENDER-v306RENDH")), ("b", "b.fbx"),
        ("c", blend(tmp_path, "c.blend", b"BLENDER17-01v0500")))]
    assert render.render(rows, pcs["4.0"], str(tmp_path)) == {"1": True, "2": True}
    assert started == [pcs["4.0"], pcs["5.0"]]


def test_settings_offer_the_newest_blender(tmp_path, pcs):
    from PySide6.QtWidgets import QApplication
    from assetloom import config
    from assetloom.ui.dialogs import SettingsDialog
    app = QApplication.instance() or QApplication([])
    d = SettingsDialog({**config.DEFAULTS, "blender_exe": pcs["4.0"]})
    assert not d.newer_blender.isHidden() and "5.0" in d.newer_blender.text()
    d.newer_blender.click()
    assert d.blender.text() == pcs["5.0"] and d.newer_blender.isHidden()
    d.deleteLater()
    app.processEvents()
