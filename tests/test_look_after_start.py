"""After a start the flagged items are read again only when that is due; after an install always."""
import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

from assetloom import config, missing
from assetloom.ui.main_window import MainWindow as W


def window(monkeypatch, settings):
    saved = []
    monkeypatch.setattr(missing, "counts", lambda ix: (2, 2))
    monkeypatch.setattr(config, "save", lambda s: saved.append(dict(s)))
    w = SimpleNamespace(settings=settings, model=SimpleNamespace(missing_ids={1, 2}), looks=[], saved=saved,
                        _look_again=False, _miss_waiting=None, missing_worker_busy=lambda: False,
                        _missing_status_done=lambda: None, _report_completed=lambda: None,
                        _report_fixable=lambda: None, _check_new=lambda: False,
                        _show_need_label=lambda: None, index=None)
    w._start_look = lambda quick: w.looks.append("quick" if quick else "all")
    w._look_when_free = lambda: (setattr(w, "_look_again", False), w._start_look(True))
    w._recheck_flagged = lambda: W._recheck_flagged(w)
    return w


def done(w, arrived=True, todo=()):
    W._recheck_done(w, SimpleNamespace(_stop=False, arrived=arrived, todo=list(todo)))


def test_start_reads_everything_once_a_day(monkeypatch):
    w = window(monkeypatch, {})
    W._look_after_start(w)
    done(w)
    assert w.looks == ["quick", "all"]
    done(w, arrived=False, todo=[1, 2])
    assert w.saved[-1]["missing_looked"]["rules"] == missing.RULES_REV

    again = window(monkeypatch, dict(w.settings))            # restarted a minute later
    W._look_after_start(again)
    done(again)
    assert again.looks == ["quick"] and again.saved[-1]["missing_looked"]

    for old in ({"rules": missing.RULES_REV, "at": time.time() - 90000}, {"rules": -1, "at": time.time()}):
        late = window(monkeypatch, {"missing_looked": old})
        W._look_after_start(late)
        done(late)
        assert late.looks == ["quick", "all"]


def test_new_files_always_get_the_full_look(monkeypatch):
    fresh = {"rules": missing.RULES_REV, "at": time.time()}
    w = window(monkeypatch, {"missing_looked": dict(fresh)})
    W._look_after_start(w)
    done(w, todo=[1])                                        # something came in while the app was closed
    assert w.looks == ["quick", "all"]

    w = window(monkeypatch, {"missing_looked": dict(fresh)})
    W._look_after_start(w)
    W._recheck_flagged(w)                                    # an install right after the start
    done(w)
    assert w.looks == ["quick", "quick", "all"]
    assert "missing_looked" not in w.saved[-1]               # closed before the end: the next start does it


def test_a_second_check_does_not_report_twice(monkeypatch):
    """While the results of a check wait to be written, another scan can start a second check of the same files: only
    the last one reports. The first took all ids, so the second said "0 new items", and the install window "all well"."""
    pytest.importorskip("PySide6.QtWidgets")
    from types import SimpleNamespace as NS
    from assetloom.ui import main_window as mw
    told, later, workers = [], [], []

    class Worker:
        def __init__(self, *_a):
            self._stop, self.ends = False, []
            self.batch, self.finished = NS(connect=lambda f: None), NS(connect=self.ends.append)
            workers.append(self)

        start = lambda self: None
    monkeypatch.setattr(mw, "MissingWorker", Worker)
    monkeypatch.setattr(mw.missing, "unchecked", lambda ix: [("id1", "/l/new.duf")])
    monkeypatch.setattr(mw.missing, "what_they_need", lambda ix, ids: {"missing": ids})
    monkeypatch.setattr(mw.QTimer, "singleShot", lambda ms, f: later.append(f))
    nop = lambda *a: None
    w = NS(index=None, scan_worker=None, missing_worker_busy=lambda: False, missing_roots=nop, morph_vaults=nop, _missing_batch=nop,
           model=NS(missing_ids={"id1"}), _missing_status_done=nop, _report_fixable=nop, _show_need_label=nop, _need_ids=[],
           new_checked=NS(emit=lambda n, need: told.append((n, need))), _quick_is_enough=True, _look_again=False,
           _new_files={mw.os.path.normcase(mw.os.path.normpath("/l/new.duf"))}, _miss_waiting=[1])
    w._new_done = lambda x: mw.MainWindow._new_done(w, x)
    assert mw.MainWindow._check_new(w)
    workers[0].ends[0]()                # its results are not written yet
    assert mw.MainWindow._check_new(w)  # the next scan is done
    w._miss_waiting = []
    workers[1].ends[0]()
    for f in later:
        f()
    assert told == [(1, {"missing": ["id1"]})]
