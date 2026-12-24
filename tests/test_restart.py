"""A newer version put in the app's folder while it runs."""
import os
import time

from assetloom import __version__, updates


def put(root, version, age=0):
    ui = root / "assetloom" / "ui"
    ui.mkdir(parents=True, exist_ok=True)
    for p, text in ((root / "assetloom" / "__init__.py", '__version__ = "%s"\n' % version), (ui / "x.py", "")):
        p.write_text(text)
        os.utime(p, (time.time() - age,) * 2)


def test_newer_version_is_seen_once_the_copy_is_done(tmp_path):
    assert updates.version_on_disk(str(tmp_path)) == ""              # nothing there
    put(tmp_path, "99.1.0", age=5)
    assert updates.version_on_disk(str(tmp_path)) == ""              # still being copied
    put(tmp_path, "99.1.0", age=120)
    assert updates.version_on_disk(str(tmp_path)) == "99.1.0"
    os.utime(tmp_path / "assetloom" / "ui" / "x.py")                 # another file arrives
    assert updates.version_on_disk(str(tmp_path)) == ""


def test_same_or_older_version_is_no_news(tmp_path):
    for v in (__version__, "0.1.0"):
        put(tmp_path, v, age=120)
        assert updates.version_on_disk(str(tmp_path)) == ""
    assert updates.version_on_disk() == ""                           # the app's own folder
