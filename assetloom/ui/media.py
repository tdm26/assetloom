"""A preview box that shows a picture, an animated GIF, or plays a video clip."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QImage, QImageReader, QMovie, QPixmap
from PySide6.QtWidgets import QLabel, QStackedWidget

from .. import classify as C, thumbs


def fitted(pm: QPixmap, box: QSize, ratio: float = 1.0, grow: bool = False) -> QPixmap:
    """The picture no larger than ``box``. On a screen that shows everything larger (``ratio`` over 1) it keeps
    the pixels for that, instead of being made small first and blown up again. With ``grow`` a smaller
    picture is enlarged to fill the box."""
    if pm.isNull():
        return pm
    if pm.width() <= box.width() and pm.height() <= box.height():
        return pm.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation) if grow else pm
    size = pm.size().scaled(box * ratio, Qt.KeepAspectRatio).boundedTo(pm.size())
    out = pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    shown = pm.size().scaled(box, Qt.KeepAspectRatio)
    out.setDevicePixelRatio(max(1.0, out.width() / max(1, shown.width())))
    return out


def picture(path: str, most: int = 2560) -> QPixmap:
    """The picture in a file, turned the way it was taken and no larger than ``most``. Qt can't read every kind
    (16K textures, some TGA and PNG files, old Poser pictures): Pillow reads those."""
    rd = QImageReader(path)
    rd.setAutoTransform(True)
    size = rd.size()
    if size.isValid() and max(size.width(), size.height()) > most:
        rd.setScaledSize(size.scaled(most, most, Qt.KeepAspectRatio))
    img = rd.read()
    if img.isNull():
        im = thumbs._open_any(path, most)
        if im is None:
            return QPixmap()
        im = im.convert("RGBA")
        im.thumbnail((most, most))
        img = QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(img)


class MediaView(QStackedWidget):
    """Drop-in for the old preview QLabel (``setPixmap`` / ``setText`` still work),
    plus ``show_clip(path)``. Clips loop without sound; click to pause or resume."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.label = QLabel(alignment=Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.addWidget(self.label)
        self._video = None          # made on first use: Qt Multimedia is slow to load
        self._player = None
        self._audio = None
        self._movie: QMovie | None = None
        self.clip = ""              # what is playing now
        self.error = ""

    # ---- QLabel look-alikes
    def setPixmap(self, pm: QPixmap):
        self.stop()
        self.label.setPixmap(pm)

    def setText(self, text: str):
        self.stop()
        self.label.setText(text)

    def setStyleSheet(self, css: str):      # style the picture area, not the stack
        self.label.setStyleSheet(css)

    # ---- clips
    def _ensure_player(self) -> bool:
        if self._player is not None:
            return True
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget
        except Exception as exc:            # a build without Qt Multimedia
            self.error = str(exc)
            return False
        self._video = QVideoWidget()
        self._video.setAspectRatioMode(Qt.KeepAspectRatio)
        self._video.setStyleSheet("background:#111")
        self.addWidget(self._video)
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._audio.setMuted(True)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._video)
        self._player.setLoops(QMediaPlayer.Infinite)
        self._player.errorOccurred.connect(self._on_error)
        self._video.installEventFilter(self)
        return True

    def _on_error(self, _err, text=""):
        self.error = text or "This clip can't be played here"
        path = self.clip
        self.stop()
        self.label.setText("Can't play this clip\n%s\n\nUse Open to play it in your video player."
                           % os.path.basename(path))

    def show_clip(self, path: str, box: QSize | None = None) -> bool:
        """Play ``path`` (video or animated GIF). Returns False if it can't be shown."""
        self.stop()
        self.error = ""
        ext = os.path.splitext(path)[1].lower()
        if not os.path.isfile(path):
            self.label.setText("Clip not found\n" + os.path.basename(path))
            return False
        if ext in C.ANIM_EXTS:
            mv = QMovie(path)
            if not mv.isValid():
                self.label.setText("Can't read this animation")
                return False
            if box is not None:
                mv.jumpToFrame(0)
                mv.setScaledSize(mv.currentPixmap().size().scaled(box, Qt.KeepAspectRatio))
            self._movie = mv
            self.label.setMovie(mv)
            mv.start()
            self.clip = path
            return True
        if not self._ensure_player():
            self.label.setText("Video playback isn't available\n" + self.error)
            return False
        self.clip = path
        self.setCurrentWidget(self._video)
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()
        return True

    def stop(self):
        if self._movie is not None:
            self._movie.stop()
            self.label.setMovie(None)
            self._movie = None
        if self._player is not None and self.clip:
            self._player.stop()
            self._player.setSource(QUrl())
        self.clip = ""
        self.setCurrentWidget(self.label)

    def toggle(self):
        if self._movie is not None:
            self._movie.setPaused(self._movie.state() == QMovie.Running)
        elif self._player is not None and self.clip:
            from PySide6.QtMultimedia import QMediaPlayer
            if self._player.playbackState() == QMediaPlayer.PlayingState:
                self._player.pause()
            else:
                self._player.play()

    def set_muted(self, muted: bool):
        if self._ensure_player():
            self._audio.setMuted(muted)

    def is_playing(self) -> bool:
        if self._movie is not None:
            return self._movie.state() == QMovie.Running
        if self._player is not None and self.clip:
            from PySide6.QtMultimedia import QMediaPlayer
            return self._player.playbackState() == QMediaPlayer.PlayingState
        return False

    def eventFilter(self, obj, ev):
        if obj is self._video and ev.type() == ev.Type.MouseButtonPress:
            self.toggle()
            return True
        return super().eventFilter(obj, ev)

    def mousePressEvent(self, ev):
        if self.clip:
            self.toggle()
        super().mousePressEvent(ev)

    def hideEvent(self, ev):
        if self._player is not None and self.clip:
            self._player.pause()
        super().hideEvent(ev)

    def showEvent(self, ev):
        if self._player is not None and self.clip:
            self._player.play()
        super().showEvent(ev)
