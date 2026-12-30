"""File details and style availability follow the selected card across slow reads."""
import os
import subprocess
import sys
from pathlib import Path


def test_slow_detail_read_does_not_block_or_update_the_next_card(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path), PYTHONPATH=str(root))
    code = r'''
import os
import threading
from pathlib import Path
from time import monotonic

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from PIL import Image
from assetloom import bases, config
from assetloom.db import Row
from assetloom.ui.main_window import MainWindow

app = QApplication([])
MainWindow.first_run = lambda self: None
MainWindow._show_missing = lambda self, row: None
win = MainWindow()
entered, release = threading.Event(), threading.Event()
threads = []

def check_styles(index, row):
    threads.append(threading.get_ident())
    if row.id == 'first':
        entered.set()
        assert release.wait(10)
        return True
    return False

bases.may_have_styles = check_styles
path = str(Path(config.HOME) / 'second.png')
Image.new('RGB', (60, 80), 'red').save(path)

def asset(aid, files):
    return Row(id=aid, library_id=1, type='daz', subtype='Wardrobe', name=aid, dir=config.HOME,
               files=files, maps={}, primary_path=aid + '.duf', formats=[], exts=[], preview=None,
               resolution='', size=0, mtime=0, meta={}, favorite=False, tags='')

def wait_until(ready):
    end = monotonic() + 5
    while not ready() and monotonic() < end:
        QTest.qWait(10)
    assert ready()

win.model.set_rows([asset('first', ['first.png']), asset('second', [path])])
try:
    win.view.setCurrentIndex(win.model.index(0))
    wait_until(entered.is_set)
    win.view.setCurrentIndex(win.model.index(1))
    assert win.d_files.item(0).text().startswith('second.png')
    assert win.d_styles.isHidden()
finally:
    release.set()

wait_until(lambda: win._detail_task is None)
assert win.d_files.count() == 1
assert ' B' in win.d_files.item(0).text()
assert not win.d_files.item(0).icon().isNull()
assert win.d_styles.isHidden()
assert len(threads) == 2 and threading.get_ident() not in threads
win.view.setCurrentIndex(win.model.index(0))
wait_until(lambda: win._detail_task is None)
assert not win.d_styles.isHidden() and 'Show all styles' in win.d_styles.text()
win.close()
print('details ready', flush=True)
os._exit(0)
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=40)
    assert result.returncode == 0 and "details ready" in result.stdout, result.stdout + result.stderr
