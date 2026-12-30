"""How the windows look from outside: AssetLoom's icon, the title bars, the menus and the line icons of the toolbars.
Everything is drawn here, so it is sharp at every size and no picture files are needed."""
from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QWindow)

BAR = "#232323"            # the title bar and the menu bar are one surface
LINE = "#3c3c3c"
TEXT = "#dcdcdc"

STYLE = """
QToolTip { color:#e6e6e6; background:#333; border:1px solid #555; }
QMenuBar { background:%(bar)s; color:%(text)s; border-bottom:1px solid #171717; padding:2px 4px; }
QMenuBar::item { background:transparent; padding:5px 10px; margin:1px; border-radius:4px; }
QMenuBar::item:selected { background:#383838; }
QMenuBar::item:pressed { background:#454545; color:#ffffff; }
QMenu { background:#262626; color:%(text)s; border:1px solid %(line)s; padding:5px; }
QMenu::item { padding:6px 28px 6px 30px; border-radius:4px; }
QMenu::item:selected { background:#3d3d3d; color:#ffffff; }
QMenu::item:disabled { color:#6f6f6f; background:transparent; }
QMenu::indicator { width:14px; height:14px; left:8px; }
QMenu::separator { height:1px; background:%(line)s; margin:5px 8px; }
""" % {"bar": BAR, "text": TEXT, "line": LINE}


# ------------------------------------------------------------------ the icon: an A whose bar is woven through its legs
def draw_icon(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    tile = QLinearGradient(0, 0, 0, size)
    tile.setColorAt(0, QColor("#f09a3e"))
    tile.setColorAt(1, QColor("#c4661a"))
    p.setPen(Qt.NoPen)
    p.setBrush(tile)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.21, size * 0.21)
    p.setClipRect(QRectF(size * 0.1, size * 0.1, size * 0.8, size * 0.8))

    def line(color, width, *points):
        p.setPen(QPen(color, width * size, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
        p.drawPolyline([QPointF(x * size, y * size) for x, y in points])
    white, thread, wide = QColor("#ffffff"), QColor("#ffdcb5"), 0.12 if size >= 32 else 0.14
    top, left, right = (0.5, 0.2), (0.24, 0.84), (0.76, 0.84)
    if size < 32:                                  # a plain A stays readable
        line(white, wide * 0.9, (0.33, 0.65), (0.67, 0.65))
        line(white, wide, left, top, right)
    else:
        def on(end, t):                            # a point on a leg
            return top[0] + (end[0] - top[0]) * t, top[1] + (end[1] - top[1]) * t
        gap = 0.035
        line(white, wide, left, top, right)
        line(tile, wide + 2 * gap, (0.12, 0.63), (0.47, 0.63))             # the bar goes over the left leg
        line(thread, wide * 0.92, (0.16, 0.63), (0.84, 0.63))
        line(tile, wide + 2 * gap, on(right, 0.49), on(right, 0.86))       # and under the right one
        line(white, wide, on(right, 0.44), on(right, 0.92))
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(draw_icon(size))
    return icon


# ------------------------------------------------------------------ line icons
def _folder(p):
    path = QPainterPath(QPointF(3, 18.5))
    for x, y in ((3, 5.5), (9, 5.5), (11.2, 8), (21, 8), (21, 18.5)):
        path.lineTo(x, y)
    path.closeSubpath()
    p.drawPath(path)


def _add_folder(p):
    _folder(p)
    p.drawLine(QPointF(12, 10.7), QPointF(12, 16.1))
    p.drawLine(QPointF(9.3, 13.4), QPointF(14.7, 13.4))


def _rescan(p):
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 60 * 16, 270 * 16)
    p.drawPolyline([QPointF(11.6, 2.4), QPointF(15.9, 5.6), QPointF(12.1, 9)])


def _library(p):
    for x in (4, 13.5):
        for y in (4, 13.5):
            p.drawRoundedRect(QRectF(x, y, 6.5, 6.5), 1.3, 1.3)


def _online(p):
    p.drawEllipse(QRectF(3.5, 3.5, 17, 17))
    p.drawEllipse(QRectF(8.3, 3.5, 7.4, 17))
    p.drawLine(QPointF(3.5, 12), QPointF(20.5, 12))


def _create(p):
    p.drawRoundedRect(QRectF(3.5, 3.5, 17, 17), 3, 3)
    p.drawLine(QPointF(12, 8), QPointF(12, 16))
    p.drawLine(QPointF(8, 12), QPointF(16, 12))


def _design(p):
    p.drawPolyline([QPointF(*q) for q in ((9, 4), (4, 6.5), (2.5, 11), (6, 12), (6, 20), (18, 20), (18, 12), (21.5, 11), (20, 6.5),
                                          (15, 4))])
    p.drawArc(QRectF(9, 1.5, 6, 5), 180 * 16, 180 * 16)
    p.drawPolygon([QPointF(*q) for q in ((12, 9.5), (13.2, 12.3), (16, 12.6), (13.8, 14.5), (14.6, 17.4), (12, 15.8), (9.4, 17.4),
                                         (10.2, 14.5), (8, 12.6), (10.8, 12.3))])


def _tailor(p):
    """Scissors"""
    p.drawEllipse(QRectF(3.5, 14.5, 5.6, 5.6))
    p.drawEllipse(QRectF(14.9, 14.5, 5.6, 5.6))
    p.drawLine(QPointF(8, 15), QPointF(16.5, 3.5))
    p.drawLine(QPointF(16, 15), QPointF(7.5, 3.5))


def _upgrade(p):
    """A person and an arrow up"""
    p.drawEllipse(QRectF(5, 3.5, 5, 5))
    p.drawPolyline([QPointF(*q) for q in ((3, 20.5), (3, 14.5), (5, 11.5), (10, 11.5), (12, 14.5), (12, 20.5))])
    p.drawLine(QPointF(17.5, 20), QPointF(17.5, 5.5))
    p.drawPolyline([QPointF(*q) for q in ((14, 9), (17.5, 5), (21, 9))])


def _animation(p):
    p.drawRoundedRect(QRectF(2.5, 4.5, 19, 15), 2, 2)
    p.drawPolygon([QPointF(10, 8.5), QPointF(16, 12), QPointF(10, 15.5)])


_DRAW = {"folder": _folder, "add-folder": _add_folder, "rescan": _rescan, "library": _library, "online": _online, "create": _create,
         "design": _design, "tailor": _tailor, "upgrade": _upgrade, "animation": _animation}


def line_icon(name: str) -> QIcon:
    icon = QIcon()
    for mode, state, color in ((QIcon.Normal, QIcon.Off, "#c8c8c8"), (QIcon.Normal, QIcon.On, "#f0a050"),
                               (QIcon.Disabled, QIcon.Off, "#6a6a6a")):
        for size in (16, 22, 24, 32, 44, 48):
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(size / 24, size / 24)
            p.setPen(QPen(QColor(color), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            _DRAW[name](p)
            p.end()
            icon.addPixmap(pm, mode, state)
    return icon


# ------------------------------------------------------------------ title bars
def _colorref(color: str) -> int:
    c = QColor(color)
    return c.red() | c.green() << 8 | c.blue() << 16


def dark_title_bar(win: QWindow | None) -> None:
    """Windows 11 paints the title bar in the menu bar's color, Windows 10 a dark one. Elsewhere nothing changes."""
    if win is None or not sys.platform.startswith("win") or win.type() not in (Qt.Window, Qt.Dialog):
        return
    import ctypes
    try:
        put, hwnd = ctypes.windll.dwmapi.DwmSetWindowAttribute, ctypes.c_void_p(int(win.winId()))
        for what, value in ((20, 1), (35, _colorref(BAR)), (36, _colorref(TEXT))):    # dark, background, text
            v = ctypes.c_int(value)
            put(hwnd, ctypes.c_uint(what), ctypes.byref(v), ctypes.c_uint(ctypes.sizeof(v)))
    except (AttributeError, OSError):         # an older Windows keeps its own colors
        pass


def dress(app) -> None:
    """The icon and the title bar of every window, also of those that are opened later."""
    if sys.platform.startswith("win"):
        import ctypes
        try:        # without it the taskbar shows Python's icon
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AssetLoom.AssetLoom")
        except (AttributeError, OSError):
            pass
    app.setWindowIcon(app_icon())
    if isinstance(app, QGuiApplication):
        app.focusWindowChanged.connect(dark_title_bar)
