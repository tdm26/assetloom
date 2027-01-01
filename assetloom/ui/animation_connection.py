"""Qt process transport for one private Blender evaluator."""
from __future__ import annotations

import json
import mmap
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, QProcess, Signal

from .. import hostenv, render


_PREFIX = b"ASSETLOOM_ANIMATION "
_FRAME_CAPACITY = 64 * 1024 * 1024


def blender_executable(configured: str, source: str) -> str:
    minimum = max((5, 0), render.blend_version(source) or (5, 0))
    for candidate in render.find_blenders(configured):
        version = hostenv.blender_version_of(candidate).split(".")
        if len(version) >= 2 and all(piece.isdigit() for piece in version[:2]):
            if tuple(map(int, version[:2])) >= minimum:
                return candidate
    raise ValueError(f"Set a Blender {minimum[0]}.{minimum[1]} or newer executable in AssetLoom Settings.")


class BlenderSession(QObject):
    response = Signal(dict)
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self._errors)
        self.process.errorOccurred.connect(self._process_error)
        self.process.finished.connect(self._finished)
        self._serial = 0
        self._closing = False
        self._reported = False
        self._stderr = b""
        self._folder = None
        self._buffer = None

    def start(self, executable, resources, source, refresh=None):
        self._closing = self._reported = False
        self._stderr = b""
        root = Path(resources)
        self._folder = TemporaryDirectory(prefix="assetloom-animation-", ignore_cleanup_errors=True)
        transport = Path(self._folder.name, "preview.bin")
        with transport.open("w+b") as stream:
            stream.truncate(_FRAME_CAPACITY)
            self._buffer = mmap.mmap(stream.fileno(), _FRAME_CAPACITY, access=mmap.ACCESS_READ)
        command = executable, ["--background", "--disable-autoexec", "--python-exit-code", "1",
                               "--python", str(root / "hosts/blender/animation_worker.py"), "--",
                               source, str(root / "assetloom/animation_take.py"), str(transport)]
        self._after_design = None
        if refresh:
            file = transport.with_name("refresh.json")
            file.write_text(json.dumps({**refresh, "plain": str(transport.with_suffix(".blend"))}), "utf-8")
            self._after_design = command
            self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
            args = ["--animation-design"] if getattr(sys, "frozen", False) else ["-m", "assetloom.animation_design"]
            self.process.start(sys.executable, [*args, str(file)])
        else:
            self.process.start(*command)

    def cancel_file(self):
        return Path(self._folder.name, "cancel-export")

    def frame_data(self, size):
        if self._buffer is None or not isinstance(size, int) or size < 0:
            raise ValueError("Blender returned an invalid frame buffer length.")
        if size <= len(self._buffer):
            return self._buffer[:size]
        # Each request waits until Qt consumes the previous frame. The overflow
        # file lives in the same private, temporary folder as the map.
        try:
            with Path(self._folder.name, "preview.extra").open("rb") as rest:
                if rest.seek(0, 2) != size - len(self._buffer):
                    raise ValueError("Blender returned an incomplete full-detail frame.")
                rest.seek(0)
                return self._buffer[:] + rest.read()
        except OSError as exc:
            raise ValueError(f"Cannot read the full-detail preview. {exc}") from exc

    def send(self, command, **payload):
        if self.process.state() != QProcess.Running:
            return None
        self._serial += 1
        body = {"command": command, "serial": self._serial, **payload}
        self.process.write(json.dumps(body, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n")
        return self._serial

    def stop(self):
        self._closing = True
        if getattr(self, "_after_design", None) and self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1500)
        if self.process.state() != QProcess.NotRunning:
            self.send("close")
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(350):
                self.process.kill()
                self.process.waitForFinished(1500)
        if self._buffer is not None:
            self._buffer.close()
            self._buffer = None
        if self._folder is not None:
            self._folder.cleanup()
            self._folder = None

    def _read(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            if self._closing or not line.startswith(_PREFIX):
                continue
            try:
                result = json.loads(line[len(_PREFIX):])
            except (UnicodeDecodeError, ValueError):
                self.failed.emit("Blender sent an incomplete preview frame.")
                continue
            if result.get("kind") == "error" and not result.get("serial"):
                self._reported = True
            self.response.emit(result)

    def _errors(self):
        self._stderr = (self._stderr + bytes(self.process.readAllStandardError()))[-8192:]

    def _process_error(self, error):
        if error == QProcess.FailedToStart and not self._closing:
            self._reported = True
            self.failed.emit(self.process.errorString())

    def _finished(self, code, _status):
        self._read()
        if self._after_design and not self._closing and not self._reported:
            command, self._after_design = self._after_design, None
            if code:
                # A missing DAZ resource must not prevent an existing performance from opening.
                Path(self._folder.name, "design.npz").unlink(missing_ok=True)
            self.process.start(*command)
            return
        if not self._closing and not self._reported:
            lines = self._stderr.decode("utf-8", "replace").strip().splitlines()
            self.failed.emit(lines[-1] if lines else f"The Blender preview stopped (exit {code}).")
