"""The DAZ content folders are not searched again for each click."""
import os
from types import SimpleNamespace as NS

from assetloom import classify, services
from assetloom.ui import main_window as mw


def test_window_keeps_the_content_folders(monkeypatch):
    calls, libs = [], [{"id": 1, "path": "a"}]
    monkeypatch.setattr(services, "daz_roots", lambda ix: calls.append(1) or ["a"])
    win = NS(index=NS(libraries=lambda: libs))
    ask = lambda: mw.MainWindow.daz_library_roots(win)
    ask().append("changed by the caller")
    assert ask() == ["a"] and len(calls) == 1
    libs.append({"id": 2, "path": "b"})             # a new library folder counts at once
    ask()
    assert len(calls) == 2
    win._roots_kept = None                          # the end of a scan
    ask()
    assert len(calls) == 3


def test_each_folder_is_opened_once(tmp_path, monkeypatch):
    lib = tmp_path / "in" / "Lib"
    (lib / "data").mkdir(parents=True)
    (lib / "Props" / "X").mkdir(parents=True)
    real, opened = os.listdir, []
    monkeypatch.setattr(classify.os, "listdir", lambda d: opened.append(str(d)) or real(d))
    seen = {}
    for n in range(5):
        assert classify.daz_library_root(str(lib / "Props" / "X" / ("%d.duf" % n)), seen) == str(lib)
    assert len(opened) == len(set(opened)) and str(lib) in opened
    assert classify.daz_library_root(str(tmp_path / "none" / "x.duf"), seen) is None


def test_a_runtime_in_the_wrong_folder_is_not_the_library(tmp_path):
    # TDM's library has People/Runtime: new textures went there, where DAZ Studio does not look
    lib = tmp_path / "My DAZ 3D Library"
    for d in ("data", "Runtime", "People/Runtime/Support", "People/Genesis 9/Clothing", "Props/data", "Props/Runtime", "Props/X"):
        (lib / d).mkdir(parents=True)
    assert classify.daz_library_root(str(lib / "People/Genesis 9/Clothing/Top.duf")) == str(lib)
    assert classify.daz_library_root(str(lib / "Props/X/cup.duf")) == str(lib)
    (tmp_path / "Loose/People/A").mkdir(parents=True)
    (tmp_path / "Loose/data").mkdir()
    assert classify.daz_library_root(str(tmp_path / "Loose/People/A/a.duf")) == str(tmp_path / "Loose")
    assert classify.daz_library_root(str(tmp_path / "none/x.duf")) is None
