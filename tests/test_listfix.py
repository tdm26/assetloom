"""A damaged library list is repaired at the start, with what a scan can't find again."""
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest

from assetloom import backup, config, listfix
from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "Library"
    (root / "data").mkdir(parents=True)
    for i in range(300):
        f = root / "Props" / ("Set %d" % (i % 7)) / ("Chair %03d.duf" % i)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"asset_info": {"type": "prop"}, "scene": {}}))
    return str(root)


@pytest.fixture
def path(lib, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    p = str(tmp_path / "home" / "library.sqlite")
    ix = Index(p)
    ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
    ix.set_favorite([ix.search("chair 007")[0].id], True)
    ix.set_tags(ix.search("chair 008")[0].id, "red, old")
    ix.add_to_collection(ix.add_collection("Mine"), [ix.search("chair 009")[0].id])
    backup.write(ix)
    ix.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    ix.conn.close()
    return p


def _root_page(p, name):
    con = sqlite3.connect(p)
    try:
        return con.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (name,)).fetchone()[0], con.execute("PRAGMA page_size").fetchone()[0]
    finally:
        con.close()


def _leaves(p):
    """Pages with items on them (SQLite marks a leaf of a table with 13)."""
    _root, size = _root_page(p, "assets")
    with open(p, "rb") as f:
        data = f.read()
    return [n for n in range(1, len(data) // size) if data[n * size] == 13 and data[n * size:(n + 1) * size].count(b"Chair") > 1
            and b'"files"' not in data[n * size:n * size + 100] and b"daz" in data[n * size:(n + 1) * size]], size


def _spoil(p, pages, size):
    with open(p, "r+b") as f:
        for n in pages:
            f.seek(n * size)
            f.write(b"\xa5" * size)


def test_a_good_list_is_left_alone(path):
    before = os.path.getsize(path)
    assert listfix.damage(path) == ""
    listfix.note(path, sqlite3.OperationalError("database is locked"))
    listfix.note(path, sqlite3.OperationalError("malformed JSON"))      # an item's facts, not the file
    assert not os.path.exists(path + ".check")
    listfix.note(path, sqlite3.DatabaseError("database disk image is malformed"))
    assert os.path.exists(path + ".check")
    assert listfix.damage(path) == "" and not os.path.exists(path + ".check") and os.path.getsize(path) == before


def test_what_can_be_read_is_kept(path, lib):
    pages, size = _leaves(path)
    _spoil(path, pages[2:4], size)
    ix = Index(path)
    with pytest.raises(sqlite3.DatabaseError):
        [r for r in ix.conn.execute("SELECT * FROM assets NOT INDEXED")]
        ix.conn.execute("SELECT SUM(LENGTH(meta)) FROM assets NOT INDEXED").fetchone()
    ix.conn.close()
    listfix.note(path, sqlite3.DatabaseError("database disk image is malformed"))
    assert listfix.damage(path)
    got = listfix.repair(path)
    assert 200 < got["items"] < 300 and got["lost"] == ["assets"] and os.path.isfile(got["aside"])
    assert listfix.damage(path) == "" and not os.path.exists(path + ".check") and not os.path.exists(path + ".new")
    ix = Index(path)
    assert ix.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    ix.replace_library_assets(ix.libraries()[0]["id"], scan_root(lib))
    assert len(ix.search("chair")) == 300
    assert [r.name for r in ix.search("", favorites=True)] == ["Chair 007"]
    assert listfix.finish(ix) is None                   # nothing of the user's was lost
    assert ix.get_state(listfix.STATE) == ""
    ix.conn.close()


def test_an_unreadable_file_starts_from_the_backup(path, lib):
    with open(path, "r+b") as f:
        f.write(b"\x00" * 9000)
    with pytest.raises(sqlite3.DatabaseError):
        Index(path)
    assert "not a database" in listfix.damage(path)
    if os.path.isdir("/proc/self/fd"):              # Windows could not move the file then
        assert path not in [os.path.realpath("/proc/self/fd/" + n) for n in os.listdir("/proc/self/fd")]
    got = listfix.repair(path)
    assert got["items"] == 0
    ix = Index(path)
    assert [r["path"] for r in ix.libraries()] == [lib]
    ix.replace_library_assets(ix.libraries()[0]["id"], scan_root(lib))
    assert listfix.finish(ix)["collections"] == 1
    assert [r.name for r in ix.search("", favorites=True)] == ["Chair 007"] and [r.name for r in ix.search("tag:red")] == ["Chair 008"]
    ix.conn.close()


def test_without_room_nothing_is_changed(path, monkeypatch):
    with open(path, "r+b") as f:
        f.write(b"\x00" * 9000)
    before = open(path, "rb").read()
    monkeypatch.setattr(listfix.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1000})())
    with pytest.raises(OSError):
        listfix.repair(path)
    assert open(path, "rb").read() == before and not os.path.exists(path + ".damaged")


def test_a_list_in_use_is_left_as_it_is(path, monkeypatch):
    def held(*_a):
        raise PermissionError("in use")
    before = open(path, "rb").read()
    monkeypatch.setattr(listfix.os, "replace", held)
    monkeypatch.setattr(listfix.time, "sleep", lambda _s: None)
    with pytest.raises(PermissionError):
        listfix.repair(path)
    assert open(path, "rb").read() == before and not os.path.exists(path + ".new")


def test_the_app_starts_with_a_damaged_list(path, tmp_path):
    with open(path, "r+b") as f:
        f.write(b"\x00" * 9000)
    env = dict(os.environ, PYTHONPATH=ROOT, ASSETLOOM_HOME=config.HOME, QT_QPA_PLATFORM="offscreen")
    log = os.path.join(config.HOME, "logs", "app.log")
    out = open(tmp_path / "out.txt", "w")
    p = subprocess.Popen([sys.executable, "-m", "assetloom"], cwd=ROOT, env=env, stdout=out, stderr=out)
    try:
        until = time.time() + 90
        while time.time() < until and p.poll() is None and not (os.path.isfile(log) and "after the repair, from" in open(log, encoding="utf-8").read()):
            time.sleep(.5)
        said = open(log, encoding="utf-8").read()
        assert "library list repaired" in said and "after the repair, from" in said, said + (tmp_path / "out.txt").read_text()
    finally:
        p.kill()
        p.wait()
        out.close()
    ix = Index(path)
    assert len(ix.search("chair")) == 300 and len(ix.search("", favorites=True)) == 1
    ix.conn.close()


def _with_room(path, mb=12):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE filler (x)")
    c.executemany("INSERT INTO filler VALUES (?)", [(os.urandom(1 << 20),)] * mb)
    c.execute("DROP TABLE filler")
    c.commit()
    c.close()


def test_unused_room_goes_back_to_the_drive(path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(listfix.shutil, "disk_usage", lambda _p: type("U", (), {"free": 100 << 30})())
    said = []
    from assetloom import applog
    monkeypatch.setattr(applog, "log", said.append)
    _with_room(path)
    big = os.path.getsize(path)
    assert listfix.at_start(app, path) and os.path.getsize(path) == big and not said       # not worth it
    monkeypatch.setattr(listfix, "EMPTY", 5 << 20)
    # another program is writing: the app opens all the same
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    assert listfix.at_start(app, path) and os.path.getsize(path) == big and "not made smaller" in said[-1]
    other.execute("ROLLBACK")
    other.close()
    monkeypatch.setattr(listfix.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1 << 30})())
    assert not listfix.worth_packing(path)                      # no room for it
    monkeypatch.setattr(listfix.shutil, "disk_usage", lambda _p: type("U", (), {"free": 100 << 30})())
    assert listfix.at_start(app, path) and os.path.getsize(path) < big - (10 << 20), said
    assert "smaller in" in said[-1] and not listfix.worth_packing(path)
    ix = Index(path)
    assert len(ix.search("chair")) == 300 and [r.name for r in ix.search("", favorites=True)] == ["Chair 007"]
    assert [r.name for r in ix.search("tag:red")] == ["Chair 008"]
    ix.conn.close()
