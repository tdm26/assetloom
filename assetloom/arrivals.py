"""What became of the things sent to DAZ Studio or Blender. Both write a line for each job to
~/.assetloom/logs, so the app can say "it is in your scene" or why it is not."""
from __future__ import annotations

import os
import time

from . import bridge, config

HOSTS = {"daz": "DAZ Studio", "blender": "Blender"}
# DAZ Studio's scripts log plain sentences. These say that the item did not get where it should be.
_NOT_THERE = ("Failed", "Could not", "Not applied", "Not loaded", "Select ", "Couldn't", "Load a figure", "File not found",
              "DAZ Studio can't", "DAZ Studio could not", "DAZ Studio has no")
_NO_RESULT = ("Listener", "ERROR in", "AssetLoom ", "environment:", "self-test")
PATIENCE = 20           # seconds without any sign before the user is told how to start listening


def read_line(host: str, line: str) -> tuple[bool, str] | None:
    """(it worked, what the program said) for a line of its log, None when it is about something else."""
    _stamp, _, text = line.strip().partition("  ")
    text = text.strip()
    if host == "blender":
        word, _, text = text.partition("  ")
        return (word == "OK", text.strip()) if word in ("OK", "FAILED") else None
    if not text or text.startswith(_NO_RESULT):
        return None
    return not text.startswith(_NOT_THERE), text


class Watch:
    """Follows one or more sends to a program until all of it was taken."""

    def __init__(self, host: str, home: str | None = None):
        self.host, self.home = host, home or config.HOME
        self.log = os.path.join(self.home, "logs", host + ".log")
        self.at = self._size()
        self.started = time.time()
        self.results: list[tuple[bool, str]] = []
        self.jobs = 0

    def _size(self) -> int:
        try:
            return os.path.getsize(self.log)
        except OSError:
            return 0

    def look(self) -> int:
        """Read what is new. Returns how many jobs still wait."""
        waiting = bridge.pending(self.host, os.path.join(self.home, "queue"))    # before the log: nothing is missed
        if self._size() < self.at:
            self.at = 0                     # the log was started again
        try:
            with open(self.log, "rb") as fh:
                fh.seek(self.at)
                new = fh.read()
        except OSError:
            new = b""
        new = new[:new.rfind(b"\n") + 1]    # a line that is being written is read next time
        self.at += len(new)
        for line in new.decode("utf-8", "replace").splitlines():
            r = read_line(self.host, line)
            if r:
                self.results.append(r)
        return waiting

    def listening(self) -> bool:
        """The program showed a sign of life shortly before the send, or since."""
        try:
            return os.path.getmtime(os.path.join(self.home, "queue", self.host + ".listening")) > self.started - 15
        except OSError:
            return False

    def nobody_there(self) -> bool:
        return not self.results and not self.listening() and time.time() - self.started > PATIENCE

    def quiet(self) -> int:
        """Minutes since a listener last said it is there: it says nothing while it loads something, or while the
        program waits for an answer."""
        try:
            at = os.path.getmtime(os.path.join(self.home, "queue", self.host + ".listening"))
        except OSError:
            return 0
        return int((time.time() - max(at, self.started)) // 60) if self.listening() else 0


def summary(watch: Watch, waiting: int) -> tuple[str, str]:
    """(kind, text) for the line at the bottom of the window: kind is "wait", "good" or "bad"."""
    name = HOSTS[watch.host]
    bad = [t for ok, t in watch.results if not ok]
    good = len(watch.results) - len(bad)
    if bad:
        text = bad[0] if len(bad) == 1 and not good else "%d of %d did not arrive" % (len(bad), len(watch.results))
        return "bad", "%s: %s" % (name, text)
    if waiting:
        if watch.nobody_there():
            return "wait", "%s has not taken it yet%s. Is it open and listening?" % (
                name, " (%d wait)" % waiting if waiting > 1 else "")
        if watch.quiet() >= 2:
            return "wait", "%s is on it for %d minutes now. Look there: it may be asking you something." % (name, watch.quiet())
        return "wait", "%s is working on it (%d left)..." % (name, waiting)
    if good:
        return "good", "%s: %s" % (name, watch.results[0][1] if good == 1 else "all %d arrived" % good)
    return "good", "%s took it" % name


def ago(when: float, now: float | None = None) -> str:
    m = max(0, int(((now or time.time()) - when) // 60))
    if m < 1:
        return "just now"
    n, unit = (m, "minute") if m < 60 else (m // 60, "hour") if m < 48 * 60 else (m // 1440, "day")
    return "%d %s%s ago" % (n, unit, "" if n == 1 else "s")


def list_waiting(jobs, most: int = 12) -> str:
    out = ["%s  (%s)" % (j["name"], "being loaded now" if j["working"] else "sent " + ago(j["sent"])) for j in jobs[:most]]
    if len(jobs) > most:
        out.append("... and %d more" % (len(jobs) - most))
    return "\n".join(out)


def how_to_listen(host: str) -> str:
    if host == "daz":
        return ("Open DAZ Studio and run 'AssetLoom Listener (stay running)' from Scripts > AssetLoom in its Content "
                "Library. What you sent is kept and loads as soon as it listens.")
    return ("Open Blender. The AssetLoom add-on must be on there (the Blender add-on button installs it). What you sent "
            "is kept and loads as soon as Blender is open.")
