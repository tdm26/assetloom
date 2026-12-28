"""Installing the add-on with Blender's command line, against a stand-in Blender."""
import os
import stat
import sys
import zipfile

import pytest

from assetloom import blenderaddon, hostenv, render

FAKE = '''#!%s
import os, sys, zipfile
if %r == "fail":
    print("Error: repository not found"); sys.exit(1)
assert sys.argv[1:7] == ["--command", "extension", "install-file", "--repo", "user_default", "--enable"]
if %r == "ok":
    zipfile.ZipFile(sys.argv[7]).extractall(%r)
'''


@pytest.fixture
def pc(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg" / "4.5"
    cfg.mkdir(parents=True)
    monkeypatch.setattr(hostenv, "blender_config_dirs", lambda: [str(cfg)])
    z = tmp_path / "assetloom_bridge.zip"
    with zipfile.ZipFile(z, "w") as fh:
        fh.writestr("assetloom_bridge/blender_manifest.toml", 'id = "assetloom_bridge"\nversion = "0.6.0"\n')

    def blender(mode, version="4.5"):
        d = tmp_path / ("Blender " + version)
        (d / version).mkdir(parents=True, exist_ok=True)
        exe = d / "blender"
        exe.write_text(FAKE % (sys.executable, mode, mode, str(cfg / "extensions" / "user_default")))
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        return str(exe)
    return blender, str(z), cfg


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the stand-in is a script")
def test_install_is_checked_not_assumed(pc):
    blender, z, cfg = pc
    assert blenderaddon.installed_version("4.5") == ""
    assert blenderaddon.install(blender("ok"), z) == (True, "0.6.0")
    assert blenderaddon.installed_version("4.5") == "0.6.0"
    ok, why = blenderaddon.install(blender("fail"), z)
    assert not ok and "repository not found" in why
    (cfg / "extensions" / "user_default" / "assetloom_bridge" / "blender_manifest.toml").write_text('version = "0.5.0"\n')
    ok, why = blenderaddon.install(blender("nothing"), z)           # says fine, but the old one is still there
    assert not ok and "0.5.0" in why
    ok, why = blenderaddon.install(os.path.join(str(cfg), "gone.exe"), z)
    assert not ok and "could not be started" in why


def test_only_blenders_that_take_extensions(pc, monkeypatch):
    blender, _z, _cfg = pc
    exes = [blender("ok", v) for v in ("5.1", "4.5", "4.1", "3.6")]
    monkeypatch.setattr(render, "find_blenders", lambda configured="": exes + exes[:1])
    assert [v for _e, v in blenderaddon.blenders()] == ["5.1", "4.5"]


def test_old_style_copy_is_reported(pc):
    _b, _z, cfg = pc
    assert blenderaddon.old_style_copy("4.5") == ""
    p = cfg / "scripts" / "addons" / "assetloom_bridge"
    p.mkdir(parents=True)
    assert blenderaddon.old_style_copy("4.5") == str(p)


def test_outdated_addon_is_found(tmp_path, monkeypatch):
    def addon(folder, version):
        folder.mkdir(parents=True)
        (folder / "blender_manifest.toml").write_text('version = "%s"\n' % version)
        return str(folder)
    source = addon(tmp_path / "app" / "assetloom_bridge", "0.10.2")
    cfg = {v: tmp_path / "Blender" / v for v in ("4.2", "4.5", "5.0", "5.1")}
    addon(cfg["4.5"] / "extensions" / "user_default" / "assetloom_bridge", "0.10.2")
    addon(cfg["5.0"] / "extensions" / "user_default" / "assetloom_bridge", "0.9.12")
    cfg["4.2"].mkdir(parents=True)
    monkeypatch.setattr(blenderaddon.hostenv, "blender_config_dirs", lambda: [str(d) for d in cfg.values()])
    assert blenderaddon.outdated(source) == ("5.0", "0.9.12")
    # only the newest Blender that has it counts: nobody is told about a Blender they left behind
    addon(cfg["5.1"] / "extensions" / "user_default" / "assetloom_bridge", "0.10.2")
    assert blenderaddon.outdated(source) is None


def test_addon_is_brought_up_to_date_while_blender_is_closed(tmp_path, monkeypatch):
    source, cfg = tmp_path / "app", tmp_path / "Blender" / "5.0"
    there = cfg / "extensions" / "user_default" / "assetloom_bridge"
    for d, version, code in ((source, "0.10.16", "new"), (there, "0.10.1", "old")):
        d.mkdir(parents=True)
        (d / "blender_manifest.toml").write_text('version = "%s"\n' % version)
        (d / "__init__.py").write_text(code)
    (source / "dazpose.py").write_text("new")
    monkeypatch.setattr(blenderaddon.hostenv, "blender_config_dirs", lambda: [str(cfg)])
    is_open = [True]
    monkeypatch.setattr(blenderaddon, "is_running", lambda: is_open[0])
    assert blenderaddon.refresh(str(source)) == "open" and (there / "__init__.py").read_text() == "old"
    is_open[0] = False
    copy = blenderaddon.shutil.copyfile

    def full(src, dst):
        if src.endswith("dazpose.py"):
            raise OSError("disk full")
        return copy(src, dst)
    monkeypatch.setattr(blenderaddon.shutil, "copyfile", full)
    with pytest.raises(OSError):
        blenderaddon.refresh(str(source))
    assert (there / "__init__.py").read_text() == "old" and len(list(there.iterdir())) == 2      # nothing half done
    monkeypatch.setattr(blenderaddon.shutil, "copyfile", copy)
    assert blenderaddon.refresh(str(source)) == ""
    assert sorted(p.name for p in there.iterdir()) == ["__init__.py", "blender_manifest.toml", "dazpose.py"]
    assert (there / "__init__.py").read_text() == "new" and blenderaddon.installed_version("5.0") == "0.10.16"
    assert blenderaddon.refresh(str(source)) is None                # up to date
    (source / "dazpose.py").write_bytes(b"newer\n")                  # changed under the same number
    assert blenderaddon.outdated(str(source)) == ("5.0", "0.10.16") and blenderaddon.refresh(str(source)) == ""
    (there / "dazpose.py").write_bytes(b"newer\r\n")                 # Windows line ends are no change
    assert blenderaddon.refresh(str(source)) is None
    (source / "dazpose.py").write_bytes(b"older\n")
    (there / "blender_manifest.toml").write_text('version = "0.10.17"\n')
    assert blenderaddon.refresh(str(source)) is None                # never back to an older one
    (there / "blender_manifest.toml").write_text('version = "0.10.16"\n')
    for old, answer in (("0.10.21", ""), ("0.10.20", "open")):      # the newer one renews itself in an open Blender
        is_open[0] = True
        (there / "blender_manifest.toml").write_text('version = "%s"\n' % old)
        (source / "blender_manifest.toml").write_text('version = "0.10.30"\n')
        assert blenderaddon.refresh(str(source)) == answer


def test_the_window_says_when_there_is_nothing_to_do(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from assetloom import blenderaddon, config
    from assetloom.ui.main_window import AddonInstallDialog
    app = QApplication.instance() or QApplication([])
    have = ["1.2.3"]
    monkeypatch.setattr(blenderaddon, "blenders", lambda _c="": [("blender.exe", "5.0")])
    monkeypatch.setattr(blenderaddon, "installed_version", lambda _v: have[0])
    monkeypatch.setattr(blenderaddon, "zip_version", lambda _p: "1.2.3")
    monkeypatch.setattr(config, "load", lambda: dict(config.DEFAULTS))
    dlg = AddonInstallDialog("x.zip")
    assert "Nothing to do" in dlg.state.text() and "Reinstall" in dlg.b_install.text()
    dlg.updates_itself, have[0] = False, "1.2.3"
    dlg._show_state()
    assert dlg.state.text() == "Version 1.2.3 is installed."
    have[0] = "1.2.2"
    dlg._show_state()
    assert "this is 1.2.3" in dlg.state.text()
    app.processEvents()


def test_the_addon_has_one_version():
    """It stands in two files. When they differ, the add-on starts itself again and again for a version it already is."""
    import re
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "blender", "assetloom_bridge")
    code = open(os.path.join(folder, "__init__.py"), encoding="utf-8").read()
    toml = open(os.path.join(folder, "blender_manifest.toml"), encoding="utf-8").read()
    in_code = re.search(r'"version": \((\d+), (\d+), (\d+)\)', code).groups()
    assert in_code == re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"', toml, re.M).groups()
