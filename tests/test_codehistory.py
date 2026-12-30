"""Copies of AssetLoom's own files, for users who write changes in the folder."""
import os
import time

import pytest

from assetloom import codehistory as h, config, onewindow, updates, zipupdate as z
from test_zipupdate import APP, INIT, put, tree


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    put(tmp_path / "app", dict(APP, **{".venv/x.py": "", "this-pc.json": "{}", "before-update/1/files/a.py": "old"}))
    return tmp_path / "app"


def test_a_copy_of_each_change_and_the_way_back(app):
    now = time.time()
    assert h.keep(str(app), now) and not h.keep(str(app), now + 1)
    put(app, {"assetloom/b.py": "B = 1\r\n"})
    assert not h.keep(str(app), now + 2)                             # other line ends are no change
    first = tree(app)
    put(app, {"assetloom/a.py": "A = 'mine'\n"})
    assert h.keep(str(app), now + 60)
    put(app, {"assetloom/a.py": "A = broken", INIT: '__version__ = "1.3.0"\n'})
    assert h.keep(str(app), now + 60)                                # in the same second
    got = h.copies()
    assert [c["version"] for c in got] == ["1.3.0", "1.2.0", "1.2.0"] and got[2]["first"]
    assert got[1]["changed"] == ["assetloom/a.py"] and got[0]["changed"] == [INIT, "assetloom/a.py"]
    assert h.is_copy(got[0]["path"]) and not h.is_copy(str(app / "x.zip"))
    p = z.look(got[2]["path"], str(app))
    assert set(p.files) == {INIT, "assetloom/a.py"}
    z.apply(p)
    assert {r: d.replace(b"\r\n", b"\n") for r, d in tree(app).items()} == {
        r: d.replace(b"\r\n", b"\n") for r, d in first.items()}


def test_only_the_newest_stay_and_a_damaged_one_does_no_harm(app, monkeypatch):
    monkeypatch.setattr(h, "KEEP", 3)
    for i in range(5):
        put(app, {"assetloom/a.py": "A = %d\n" % i})
        h.keep(str(app), 1e9 + i * 60)
    assert len(h.copies()) == 3 == len(os.listdir(h.folder()))
    with open(h.copies()[0]["path"], "wb") as fh:
        fh.write(b"no zip")
    assert len(h.copies()) == 2 and h.keep(str(app), 1e9 + 600)


def test_waits_until_the_files_were_left_alone(app, monkeypatch):
    monkeypatch.setattr(updates, "app_folder", lambda: str(app))
    states = ["one"]
    monkeypatch.setattr(onewindow, "files", lambda: states[0])
    monkeypatch.setattr(h, "_seen", "")

    def look():
        h.look()
        with h._busy:                                                # until the thread is done
            return len(h._names())
    assert look() == 0                                               # saved just now
    old = time.time() - 600
    for d in (app / "assetloom", app / "assetloom" / "ui"):
        for f in d.glob("*.py"):
            os.utime(f, (old, old))
    assert look() == 1 and h._seen == "one"
    put(app, {"hosts/daz/x.dsa": "y"})
    assert look() == 1                                               # looks again when the program itself changed
    states[0] = "two"
    assert look() == 2


def test_the_list_in_the_update_window(app, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import zipupdate as ui
    _app = QApplication.instance() or QApplication([])               # noqa: F841
    h.keep(str(app), time.time() - 90000)
    put(app, {"assetloom/a.py": "A = 2\n"})
    h.keep(str(app))
    d = ui.HistoryDialog(None)
    assert d.list.topLevelItemCount() == 2 and not d.b_take.isEnabled()
    assert [d.list.topLevelItem(i).text(2) for i in (0, 1)] == ["a.py", "the first copy"]
    assert d.list.topLevelItem(0).text(0).startswith("Today")
    d.list.setCurrentItem(d.list.topLevelItem(1))
    d.b_take.click()
    assert d.chosen == h.copies()[1]["path"]
    w = ui.ZipUpdateDialog(None, folder=str(app))
    monkeypatch.setattr(z, "try_out", lambda plan, stop: None)
    w._checked(z.look(d.chosen, str(app)))
    assert w.b_update.text() == "Go back to this one" and w.b_update.isEnabled()
