"""While a scan saves many items, a star or a tag set in the window is neither blocked nor lost."""
import dataclasses

import pytest

from assetloom import db
from assetloom.db import Index
from assetloom.scanner import scan_root


def make(tmp_path, monkeypatch, n=1200):
    lib = tmp_path / "x"
    lib.mkdir()
    for k in range(n):
        (lib / ("item%04d.obj" % k)).write_text("v 0 0 0\n")
    ix = Index(str(tmp_path / "db.sqlite"))
    lib_id = ix.add_library(str(lib))
    found = list(scan_root(str(lib)))
    ix.replace_library_assets(lib_id, found)
    assert len(ix.search("item")) == n
    window = Index(str(tmp_path / "db.sqlite"))
    window.conn.execute("PRAGMA busy_timeout=0")          # no waiting at all: it only works in a pause
    # every step is saved at once, and what the "window" does happens in the pause
    real = Index._short_writes
    monkeypatch.setattr(Index, "_short_writes", lambda self, steps: real(self, steps, hold=-1, pause=0))
    return ix, window, lib_id, [dataclasses.replace(a, name=a.name + " neu") for a in found], found


def test_marks_set_during_a_save(tmp_path, monkeypatch):
    ix, window, lib_id, new, found = make(tmp_path, monkeypatch)
    early, late = found[0].id, found[-1].id       # written in the first and in the last step
    done = []

    def breath(_s):
        if not done:
            done.append(1)
            window.set_rating([late], 5)
            window.set_tags(early, "stern")
            window.set_many_tags([("mond", late)])
    monkeypatch.setattr(db.time, "sleep", breath)
    ix.replace_library_assets(lib_id, new)
    assert done and ix.last_diff == 1200
    assert ix.get(late).rating == 5
    assert [r.id for r in ix.search("stern")] == [early] and [r.id for r in ix.search("mond")] == [late]
    assert len(ix.search("neu")) == 1200
    assert ix.conn.execute("SELECT count(*), count(DISTINCT id) FROM assets_fts").fetchone()[:] == (1200, 1200)


def test_closed_halfway_the_next_scan_writes_the_rest(tmp_path, monkeypatch):
    ix, window, lib_id, new, found = make(tmp_path, monkeypatch)

    def closed(_s):
        raise KeyboardInterrupt
    monkeypatch.setattr(db.time, "sleep", closed)
    with pytest.raises(KeyboardInterrupt):
        ix.replace_library_assets(lib_id, new)
    ix.conn.close()
    assert len(window.search("item")) == 1200 and len(window.search("neu")) == 500    # whole items, old or new
    monkeypatch.setattr(db.time, "sleep", lambda _s: None)
    window.replace_library_assets(lib_id, new[:-700])         # and 700 files are gone
    assert len(window.search("neu")) == 500 == len(window.search())
    assert window.conn.execute("SELECT count(*) FROM assets_fts").fetchone()[0] == 500
