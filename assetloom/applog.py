"""A small log file, ``<home>/logs/app.log``: start-up, errors, and anything in the
window that took long enough to feel stuck. It is what to send when reporting a problem."""
from __future__ import annotations

import os
import sys
import time
import traceback
from contextlib import contextmanager

from . import config

MAX_BYTES = 512 * 1024
SLOW_SECONDS = 0.7


def path() -> str:
    return os.path.join(config.HOME, "logs", "app.log")


def log(msg: str) -> None:
    try:
        p = path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > MAX_BYTES:      # keep the newest half
            with open(p, "rb") as fh:
                fh.seek(-MAX_BYTES // 2, os.SEEK_END)
                tail = fh.read()
            with open(p, "wb") as fh:
                fh.write(tail[tail.find(b"\n") + 1:])
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


@contextmanager
def timed(what, slow: float = SLOW_SECONDS):
    """Log ``what`` (text, or a function that gives it afterwards) when it takes longer
    than ``slow`` seconds."""
    t = time.perf_counter()
    try:
        yield
    finally:
        took = time.perf_counter() - t
        if took >= slow:
            try:
                note = what() if callable(what) else what
            except Exception:
                note = "?"
            log("slow %.1fs  %s" % (took, note))


def install_excepthook() -> None:
    """Errors that would vanish (the app has no console under pythonw) go to the log."""
    old = sys.excepthook

    def hook(etype, value, tb):
        log("ERROR " + "".join(traceback.format_exception(etype, value, tb)).rstrip())
        old(etype, value, tb)
    sys.excepthook = hook
