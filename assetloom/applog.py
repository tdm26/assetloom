"""A small log file, ``<home>/logs/app.log``: start-up, errors, and anything in the
window that took long enough to feel stuck. It is what to send when reporting a problem."""
from __future__ import annotations

import faulthandler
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


def watch_crashes() -> None:
    """A crash inside Qt or a driver ends the app without a Python error. Its trace goes to
    ``crash.log`` next to the log, and the next start says that the last run did not end normally."""
    global _crash_file
    p = os.path.join(config.HOME, "logs", "crash.log")
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > MAX_BYTES:
            os.remove(p)
        _crash_file = open(p, "a", encoding="utf-8")
        _crash_file.write("%s  start\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        _crash_file.flush()
        faulthandler.enable(_crash_file)
    except (OSError, RuntimeError):
        pass


_crash_file = None           # faulthandler writes to it for as long as the app runs


def running_mark(on: bool) -> bool:
    """Note that the app is running (or has closed). True when an earlier run left its mark."""
    p = os.path.join(config.HOME, "logs", "running")
    left = os.path.exists(p)
    try:
        if on:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
        elif left:
            os.remove(p)
    except OSError:
        pass
    return left


def install_excepthook() -> None:
    """Errors that would vanish (the app has no console under pythonw) go to the log."""
    old = sys.excepthook

    seen: dict[str, int] = {}

    def hook(etype, value, tb):
        text = "ERROR " + "".join(traceback.format_exception(etype, value, tb)).rstrip()
        # the same error thousands of times would push everything else out of the log
        n = seen[text] = seen.get(text, 0) + 1
        if n <= 3:
            log(text)
        elif n in (10, 100, 1000, 10000):
            log("%s\n  (%d times so far)" % (text.splitlines()[-1], n))
        old(etype, value, tb)
    sys.excepthook = hook
