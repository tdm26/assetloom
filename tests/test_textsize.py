"""Settings > Text and button size."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("percent,ratio", [("125", 1.25), ("100", 1.0), ("junk", 1.0), ("900", 2.0)])
def test_size_and_nothing_for_the_programs_started_from_here(percent, ratio):
    code = ("import sys, os; from assetloom.__main__ import make_app; a = make_app([], sys.argv[1]); "
            "print(a.primaryScreen().devicePixelRatio(), 'QT_SCALE_FACTOR' in os.environ, flush=True)")
    env = {k: v for k, v in os.environ.items() if k != "QT_SCALE_FACTOR"}
    r = subprocess.run([sys.executable, "-c", code, percent], cwd=ROOT, capture_output=True, text=True, timeout=60,
                       env=dict(env, QT_QPA_PLATFORM="offscreen"))
    assert r.stdout.split() == [str(ratio), "False"], r.stderr


def test_the_choice_is_kept(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from assetloom import config
    from assetloom.ui.dialogs import SettingsDialog
    app = QApplication.instance() or QApplication([])          # noqa: F841
    dlg = SettingsDialog(dict(config.DEFAULTS))
    assert dlg.result_settings()["ui_scale"] == 100
    dlg.scale.setCurrentIndex(dlg.scale.findData(125))
    assert SettingsDialog(dlg.result_settings()).result_settings()["ui_scale"] == 125
    assert SettingsDialog(dict(config.DEFAULTS, ui_scale=140)).result_settings()["ui_scale"] == 140


def test_large_previews_stay_sharp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication
    from assetloom.ui.media import fitted
    app = QApplication.instance() or QApplication([])          # noqa: F841
    box = QSize(320, 320)

    def look(w, h, ratio):
        out = fitted(QPixmap(w, h), box, ratio)
        shown = out.deviceIndependentSize()
        return out.width(), out.height(), round(shown.width()), round(shown.height())
    assert look(2000, 1000, 1.0) == (320, 160, 320, 160)
    assert look(2000, 1000, 1.5) == (480, 240, 320, 160)        # all the pixels the screen has
    assert look(400, 400, 1.5) == (400, 400, 320, 320)          # no more than the picture has
    assert look(100, 50, 1.5) == (100, 50, 100, 50)
    assert fitted(QPixmap(), box, 2.0).isNull()
