"""Watch library folders and rescan when files change.

Uses watchdog's native observer for local disks and a polling observer for
network drives (SMB/NFS rarely deliver change events). Changes are debounced:
a library is rescanned once things have been quiet for a few seconds, so a
large download or unzip triggers one rescan, not thousands.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable

# AssetLoom's own data, and its DAZ scripts, which every new version writes again
OWN_FILES = ("/.assetloom", "/scripts/assetloom/")
IGNORE_EXT = (".tmp", ".part", ".crdownload", ".download", ".bak", ".blend1")


def is_network_path(path: str) -> bool:
    p = os.path.abspath(path)
    if p.startswith("\\\\") or p.startswith("//"):
        return True
    if os.name == "nt":
        try:
            import ctypes
            drive = os.path.splitdrive(p)[0] + "\\"
            return ctypes.windll.kernel32.GetDriveTypeW(drive) == 4   # DRIVE_REMOTE
        except Exception:
            return False
    try:
        with open("/proc/mounts") as fh:
            best, fstype = "", ""
            for line in fh:
                parts = line.split()
                if len(parts) > 2 and p.startswith(parts[1]) and len(parts[1]) > len(best):
                    best, fstype = parts[1], parts[2]
        return fstype in ("cifs", "smbfs", "nfs", "nfs4", "fuse.sshfs", "afpfs", "9p")
    except OSError:
        return False


def really_modified(path: str, window: float = 120.0) -> bool:
    """True when the file's content changed just now (not merely its access time)."""
    try:
        age = time.time() - os.stat(path).st_mtime
        return -5.0 <= age <= window     # a date in the future is a wrong clock, not a change
    except OSError:
        return True         # gone again or unreadable: let the rescan sort it out


# A polling watch lists every folder of a network library again and again; past this
# many items that costs more than it helps, so big network libraries wait for Rescan.
POLL_MAX_ITEMS = 20000


class LibraryWatcher:
    """Calls ``on_change(lib_id)`` after files under that library settle."""

    def __init__(self, on_change: Callable[[int], None], quiet: float = 4.0,
                 poll_network: bool = True, poll_interval: float = 30.0):
        self.on_change = on_change
        self.quiet = quiet
        self.poll_network = poll_network
        self.poll_interval = poll_interval
        self._pending: dict[int, float] = {}
        self.samples: dict[int, list[str]] = {}
        self.folders: dict[int, set | None] = {}     # where the changes were; None: too many to name
        self._lock = threading.Lock()
        self._observers = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self.paused = False
        self.available = True
        try:
            import watchdog  # noqa: F401
        except ImportError:
            self.available = False

    def _handler(self, lib_id: int):
        from watchdog.events import FileSystemEventHandler
        watcher = self

        class H(FileSystemEventHandler):
            def on_any_event(self, ev):
                # "attrib" is what Windows reports when a file is only read (its last-access
                # time changes): AssetLoom's own picture and colour passes set off thousands
                if ev.event_type in ("opened", "closed", "closed_no_write", "attrib"):
                    return
                p = getattr(ev, "dest_path", "") or ev.src_path
                if isinstance(p, bytes):
                    p = p.decode(errors="ignore")
                low = p.lower().replace("\\", "/")
                if low.endswith(IGNORE_EXT) or any(own in low + "/" for own in OWN_FILES):
                    return
                if ev.event_type == "modified":
                    # Windows also reports "modified" when a file is only READ (its last-access
                    # time changes), and for the folder around it. AssetLoom's own scan and
                    # thumbnail pass read every file, which used to start the next rescan.
                    if ev.is_directory or not really_modified(p):
                        return
                src = ev.src_path.decode(errors="ignore") if isinstance(ev.src_path, bytes) else ev.src_path
                watcher.touch(lib_id, "%s %s" % (ev.event_type, p), {os.path.dirname(p), os.path.dirname(src)})
        return H()

    MAX_FOLDERS = 5000

    def touch(self, lib_id: int, what: str = "", folders: set | None = None) -> None:
        with self._lock:
            self._pending[lib_id] = time.time()
            have = self.folders.setdefault(lib_id, set())
            if have is not None:
                have.update(folders or ())
                if folders is None or len(have) > self.MAX_FOLDERS:
                    self.folders[lib_id] = None
            if what:
                seen = self.samples.setdefault(lib_id, [])
                if len(seen) < 3 and what not in seen:
                    seen.append(what)

    def take_samples(self, lib_id: int) -> list[str]:
        """A few of the changes that were seen for this library (for the log)."""
        with self._lock:
            return self.samples.pop(lib_id, [])

    def has_changes(self, lib_id: int) -> bool:
        """Did anything change that no scan was told of yet?"""
        with self._lock:
            return lib_id in self.folders

    def take_folders(self, lib_id: int) -> set | None:
        """The folders that changed since this was last asked, or None when they aren't known."""
        with self._lock:
            return self.folders.pop(lib_id, None)

    def start(self, libraries: list[tuple[int, str]]) -> int:
        if not self.available:
            return 0
        from watchdog.observers import Observer
        from watchdog.observers.polling import PollingObserver
        local, remote = Observer(), None
        n = 0
        self.skipped: list[str] = []
        for lib in libraries:
            lib_id, path = lib[0], lib[1]
            count = lib[2] if len(lib) > 2 else 0
            if not os.path.isdir(path):
                continue
            obs = local
            if is_network_path(path) and self.poll_network and count > POLL_MAX_ITEMS:
                self.skipped.append(path)
                continue
            if is_network_path(path) and self.poll_network:
                if remote is None:
                    remote = PollingObserver(timeout=self.poll_interval)
                obs = remote
            try:
                obs.schedule(self._handler(lib_id), path, recursive=True)
                n += 1
            except OSError:
                continue
        for o in (local, remote):
            if o is not None:
                o.daemon = True
                o.start()
                self._observers.append(o)
        self._thread.start()
        return n

    def _loop(self):
        while not self._stop.wait(1.0):
            if self.paused:
                continue
            now = time.time()
            ready = []
            with self._lock:
                for lib_id, t in list(self._pending.items()):
                    if now - t >= self.quiet:
                        ready.append(lib_id)
                        del self._pending[lib_id]
            for lib_id in ready:
                try:
                    self.on_change(lib_id)
                except Exception:
                    pass

    def stop(self):
        self._stop.set()
        for o in self._observers:
            try:
                o.stop()
                o.join(timeout=2)
            except Exception:
                pass
        self._observers = []
