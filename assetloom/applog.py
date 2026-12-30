"""A small log file, ``<home>/logs/app.log``: start-up, errors, and anything in the
window that took long enough to feel stuck. It is what to send when reporting a problem."""
from __future__ import annotations

import faulthandler
import os
import re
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
STILL = 150                  # seconds without a sign of life (one a minute): the window stands still
_last_alive = 0.0


def running_mark(on: bool) -> bool:
    """Note that the app is running (or has closed). True when an earlier run left its mark."""
    global _last_alive
    p = os.path.join(config.HOME, "logs", "running")
    left = os.path.exists(p)
    if not on:
        faulthandler.cancel_dump_traceback_later()
        _last_alive = 0.0
    try:
        if on:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
        elif left:
            os.remove(p)
    except OSError:
        pass
    return left


def _memory() -> tuple[int, int]:
    """(memory this app uses, memory left on the computer) in MB; zeros when that can't be read."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes as W

            class Counters(ctypes.Structure):
                _fields_ = [("cb", W.DWORD), ("faults", W.DWORD)] + [(n, ctypes.c_size_t) for n in (
                    "peak", "used", "a", "b", "c", "d", "pagefile", "peak_pagefile")]

            class Status(ctypes.Structure):
                _fields_ = [("length", W.DWORD), ("load", W.DWORD)] + [(n, ctypes.c_ulonglong) for n in (
                    "total", "free", "a", "b", "c", "d", "e")]
            k = ctypes.WinDLL("kernel32")
            k.GetCurrentProcess.restype = W.HANDLE
            k.K32GetProcessMemoryInfo.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD]
            k.GlobalMemoryStatusEx.argtypes = [ctypes.c_void_p]
            own, all_ = Counters(cb=ctypes.sizeof(Counters)), Status(length=ctypes.sizeof(Status))
            k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(own), own.cb)
            k.GlobalMemoryStatusEx(ctypes.byref(all_))
            return own.used >> 20, all_.free >> 20
        page = os.sysconf("SC_PAGE_SIZE")
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * page >> 20, os.sysconf("SC_AVPHYS_PAGES") * page >> 20
    except Exception:           # only a note for the log
        return 0, 0


def alive() -> None:
    """Every minute, from the window: a sign of life in the mark, so that the next start can tell when and how a run
    ended. When the next one stays out, crash.log gets what the app is doing at that moment."""
    global _last_alive
    now, was = time.time(), _last_alive
    _last_alive = now
    if _crash_file:
        try:
            if was and now - was > STILL:
                _crash_file.write("went on after %d seconds\n" % (now - was))
                _crash_file.flush()
                log("the window stood still for %d seconds (or the computer slept), see crash.log" % (now - was))
            faulthandler.dump_traceback_later(STILL, file=_crash_file)
        except (OSError, RuntimeError, ValueError):
            pass
    try:
        with open(os.path.join(config.HOME, "logs", "running"), "w", encoding="utf-8") as f:
            f.write("%d %d %d" % ((time.time(),) + _memory()))
    except OSError:
        pass


def how_it_ended() -> str:
    """Why the run before this one ended without closing, as far as it can be told; "" when it closed normally.
    Ask before watch_crashes and running_mark, which begin a new run."""
    logs = os.path.join(config.HOME, "logs")
    try:
        with open(os.path.join(logs, "running"), encoding="utf-8") as f:
            seen = [int(x) for x in f.read().split()]
    except (OSError, ValueError):
        seen = []
        if not os.path.exists(os.path.join(logs, "running")):
            return ""
    try:
        with open(os.path.join(logs, "crash.log"), encoding="utf-8", errors="replace") as f:
            last = f.read().rsplit("  start\n", 1)[-1]
    except OSError:
        last = ""
    # This COM exception has appeared in the trace while the same process continued startup and heartbeats.
    # The code identifies a blocked outgoing call during input-synchronous dispatch, not the caller.
    traces = [x for x in last.splitlines() if re.match(r"(Fatal Python error|Windows fatal exception)", x) and "0x8001010d" not in x]
    still = "Timeout (" in last.rsplit("went on after ", 1)[-1]
    out = "the last run did not close normally: " + (
        "it crashed (%s), see crash.log" % traces[-1] if traces else
        "its window stood still, see crash.log for what it was doing" if still else
        "no crash was seen, so it was ended from outside, such as in Task Manager, or the computer went off")
    if len(seen) == 3:
        out += "; last sign of life %s, with %d MB in use and %d MB left on the computer" % (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(seen[0])), seen[1], seen[2])
    return out


on_error = None             # the window hears of errors nothing else dealt with (see ui/room.py)


def install_excepthook() -> None:
    """Errors that would vanish (the app has no console under pythonw) go to the log."""
    old = sys.excepthook

    seen: dict[str, int] = {}

    def hook(etype, value, tb):
        from . import listfix
        if listfix.is_damage(value):
            listfix.note(config.DB_PATH, value)
        if on_error is not None:
            try:
                on_error(value)
            except Exception:
                pass
        text = "ERROR " + "".join(traceback.format_exception(etype, value, tb)).rstrip()
        # the same error thousands of times would push everything else out of the log
        n = seen[text] = seen.get(text, 0) + 1
        if n <= 3:
            log(text)
        elif n in (10, 100, 1000, 10000):
            log("%s\n  (%d times so far)" % (text.splitlines()[-1], n))
        old(etype, value, tb)
    sys.excepthook = hook
