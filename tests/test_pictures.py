"""Pictures and clips that are large, damaged, turned or unusual still get a card and a preview."""
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from assetloom import thumbs, videothumb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
np = pytest.importorskip("numpy")


def _two_colors(w=600, h=300):
    im = Image.new("RGB", (w, h), (200, 60, 40))
    im.paste((20, 80, 220), (0, 0, w // 4, h))
    return im


def test_turned_pictures_are_put_upright(tmp_path):
    e = Image.Exif()
    e[0x0112] = 6
    _two_colors().save(tmp_path / "a.jpg", exif=e)
    im = thumbs._open_any(str(tmp_path / "a.jpg"))
    assert im.size == (300, 600) and im.convert("RGB").getpixel((150, 20))[2] > 150


def test_very_large_pictures_are_read(tmp_path):
    Image.new("L", (16384, 16384), 90).save(tmp_path / "a.png", compress_level=1)
    im = thumbs._open_any(str(tmp_path / "a.png"))
    assert im is not None and max(im.size) < 4096 and abs(im.getpixel((9, 9)) - 90) < 2


def test_a_cut_off_picture_shows_what_there_is(tmp_path):
    for name, im in (("a.jpg", _two_colors()), ("a.png", Image.effect_noise((600, 300), 60).convert("RGB"))):
        f = tmp_path / name
        im.save(f)
        data = f.read_bytes()
        f.write_bytes(data[:len(data) * 2 // 3])
        assert thumbs._open_any(str(f)).size == (600, 300), name
    (tmp_path / "empty.jpg").write_bytes(b"")
    assert thumbs._open_any(str(tmp_path / "empty.jpg")) is None


def test_height_maps_with_decimals_are_not_black(tmp_path):
    g = np.linspace(0, 1, 600 * 300).reshape(300, 600)
    for name, a in (("unit", g.astype(np.float32)), ("deep", (g * 40 - 20).astype(np.float32)), ("whole", (g * 2e9).astype(np.int32))):
        Image.fromarray(a).save(tmp_path / (name + ".tif"))
        im = thumbs._open_any(str(tmp_path / (name + ".tif"))).convert("L")
        assert 110 < im.getpixel((300, 150)) < 145 and im.getpixel((300, 2)) < 20 and im.getpixel((300, 297)) > 235, name


def test_a_large_copy_for_quick_look(tmp_path):
    _two_colors(4000, 2000).save(tmp_path / "a.tif")
    out = thumbs.big_copy(str(tmp_path / "a.tif"), str(tmp_path / "t"), "id1")
    with Image.open(out) as im:             # Windows deletes no file that is still open
        assert im.size == (1920, 960)
    assert thumbs.drop_for(str(tmp_path / "t"), ["id1"]) == 1


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg makes the clips")
def test_clips_side_by_side(tmp_path):
    run = lambda *a: subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)      # noqa: E731
    for i in range(5):
        run("-f", "lavfi", "-i", "color=red:s=320x180:d=3:r=25", "-pix_fmt", "yuv420p", str(tmp_path / ("c%d.mp4" % i)))
    run("-f", "lavfi", "-i", "color=black:s=320x180:d=2:r=25", "-f", "lavfi", "-i", "color=red:s=320x180:d=6:r=25",
        "-filter_complex", "[0][1]concat=n=2:v=1", "-pix_fmt", "yuv420p", str(tmp_path / "fade.mp4"))
    run("-f", "lavfi", "-i", "sine=d=2", str(tmp_path / "sound.mp4"))
    assert videothumb._ffmpeg_frame(str(tmp_path / "fade.mp4"), 1.0).getpixel((99, 99))[0] > 200
    code = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
app = QApplication([])
from assetloom import config, videothumb
from assetloom.db import Index
from assetloom.scanner import scan_root
from assetloom.ui import main_window as M
videothumb._ffmpeg_frame = lambda *a: None          # as on a PC without ffmpeg
config.ensure_dirs()
QThreadPool.globalInstance().setMaxThreadCount(2)
ix = Index(config.DB_PATH)
ix.replace_library_assets(ix.add_library(sys.argv[1]), scan_root(sys.argv[1]))
m = M.AssetModel()
m.set_rows(ix.search())
t = time.time()
for i in range(m.rowCount()):
    m.data(m.index(i), M.Qt.DecorationRole)
while len(m.icons) < 7 and time.time() - t < 40:
    app.processEvents(); time.sleep(.01)
red = [r.name for r in m.rows if m.icons[r.id].pixmap(256, 256).toImage().pixelColor(128, 128).getRgb()[0] > 200]
assert len(red) == 6 and time.time() - t < 20, (red, time.time() - t)
print("fine", flush=True)
os._exit(0)
'''
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    lib = tmp_path / "lib"
    lib.mkdir()
    for f in tmp_path.glob("*.mp4"):
        f.rename(lib / f.name)
    r = subprocess.run([sys.executable, "-c", code, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr[-3000:]
