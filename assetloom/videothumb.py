"""First frame of a video or animated picture, for card images.

Order of attempts: Pillow (animated GIF/WebP), an ``ffmpeg`` program if one is on the
PATH, then Qt's own media player (bundled with the app, so it works without ffmpeg).
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess

from PIL import Image

from . import classify as C


def is_clip(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in C.VIDEO_EXTS | C.ANIM_EXTS


def _pil_frame(path: str) -> Image.Image | None:
    try:
        im = Image.open(path)
        try:                      # a frame from the middle says more than a blank first one
            n = getattr(im, "n_frames", 1)
            im.seek(min(n - 1, n // 3))
        except Exception:
            im.seek(0)
        return im.convert("RGB")
    except Exception:
        return None


def _ffmpeg_frame(path: str, at: float) -> Image.Image | None:
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for seek in (at, 0.0):
        try:
            out = subprocess.run(
                [exe, "-v", "error", "-ss", "%.2f" % seek, "-i", path, "-frames:v", "1",
                 "-vf", "scale=640:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                capture_output=True, timeout=20, creationflags=flags).stdout
            if out:
                return Image.open(io.BytesIO(out)).convert("RGB")
        except Exception:
            return None
    return None


def _qt_frame(path: str, at: float, timeout_ms: int = 8000) -> Image.Image | None:
    try:
        from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, QUrl
        from PySide6.QtGui import QImage
        from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
    except Exception:
        return None
    if QCoreApplication.instance() is None:
        return None
    loop = QEventLoop()
    player, sink = QMediaPlayer(), QVideoSink()
    player.setVideoSink(sink)
    got: dict = {}

    def on_frame(frame):
        if "img" in got or not frame.isValid():
            return
        # skip the very first frames: many clips fade in from black
        if player.position() < min(at * 1000, max(0, player.duration() - 200) / 3) and got.setdefault("n", 0) < 40:
            got["n"] += 1
            return
        img = frame.toImage()
        if not img.isNull():
            got["img"] = img.convertToFormat(QImage.Format_RGB888).copy()
            loop.quit()

    sink.videoFrameChanged.connect(on_frame)
    player.errorOccurred.connect(lambda *_a: loop.quit())
    player.setSource(QUrl.fromLocalFile(path))
    player.play()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    player.stop()
    sink.videoFrameChanged.disconnect(on_frame)
    player.setVideoSink(None)
    player.deleteLater()
    sink.deleteLater()
    img = got.get("img")
    if img is None:
        return None
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    return Image.frombuffer("RGB", (w, h), bytes(img.constBits()), "raw", "RGB", bpl, 1).copy()


def first_frame(path: str, at: float = 1.0) -> Image.Image | None:
    """A representative frame, or None when the file can't be decoded here."""
    ext = os.path.splitext(path)[1].lower()
    if ext in C.ANIM_EXTS:
        return _pil_frame(path)
    return _ffmpeg_frame(path, at) or _qt_frame(path, at)
