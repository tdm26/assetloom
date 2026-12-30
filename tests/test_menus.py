"""The menus are short, and everything that used to be in them is still there."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys
from PySide6.QtWidgets import QApplication, QMenu
app = QApplication([])
from assetloom.db import Row
from assetloom.ui.main_window import MainWindow, apply_theme
from assetloom import bases
apply_theme(app)
MainWindow.first_run = lambda s: None       # the welcome window would wait for a click
w = MainWindow()

def leaves(menu):
    out = {}
    for a in menu.actions():
        if a.menu():
            out.update(leaves(a.menu()))
        elif not a.isSeparator():
            out[a.text()] = a
    return out

tools = next(a.menu() for a in w.menuBar().actions() if a.text() == "&Tools")
got = leaves(tools)
for text in ("What do I need to get?", "Do I already own this?", "Products I never use", "What does this scene use?",
             "Items I removed", "Undo the last install", "Check this list", "Check the whole library", "Stop checking",
             "Check automatically", "Find missing textures", "Fix picture of selection", "Fix all flagged",
             "Stop fixing", "Start fixing as soon", "Render thumbnails for selection", "Render thumbnails for all",
             "Clear thumbnail", "Tag / rate", "Auto-tag", "Find duplicate files", "Hide duplicate copies",
             "Watch library", "Show DAZ support", "DAZ compatibility", "Morph packs", "DAZ library report",
             "Install DAZ Studio scripts", "Asset Browser", "Install Blender add-on", "Sync now", "Set up team",
             "Connect AI", "Open job queue"):
    assert any(text in t for t in got), text
assert len([a for a in tools.actions() if not a.isSeparator()]) <= 14
keys = [a.shortcut().toString() for a in got.values() if not a.shortcut().isEmpty()]
assert sorted(keys) == ["Ctrl+R", "Ctrl+Shift+D", "Ctrl+Shift+F", "Ctrl+Shift+O", "Ctrl+Shift+T"], keys
for a in (w.act_copies, w.act_miss_auto, w.watch_action, w.auto_fix_action):
    assert a.isCheckable() and a.isChecked()
assert not w.dsf_action.isChecked()

row = Row(id="a", library_id=1, type="daz", subtype="Wardrobe", name="Red Dress", dir="E:/x", files=[], maps={},
          primary_path="E:/x/Red Dress.duf", formats=[], exts=[], preview=None, resolution="", size=1, mtime=0,
          meta={}, favorite=False, tags="")
def block_style_probe(*args):
    raise AssertionError("checking styles must not block menu construction")

bases.may_have_styles = block_style_probe
menu = w._items_menu([row])
top = [a for a in menu.actions() if not a.isSeparator() and a.isVisible()]
assert top[0].text().startswith("Send to Blender") and top[-1].text().startswith("Delete") and len(top) <= 17, len(top)
have = leaves(menu)
for text in ("Show in Explorer", "Name", "Path", "The files", "Items that look like", "Mark as adult", "Send to DAZ",
             "All styles for this item",
             "Compatible morphs", "What does it use", "New collection", "Add to favorites", "Tag / rate", "Auto-tag",
             "Missing textures", "Cut", "Rename", "Move to folder", "Remove from my view", "Make it sharper",
             "Render thumbnail", "Export as asset pack", "Open with default app"):
    assert any(t.startswith(text) for t in have), text
have["Name"].trigger()
assert QApplication.clipboard().text() == "Red Dress"
have["Path"].trigger()
assert QApplication.clipboard().text() == "E:/x/Red Dress.duf"
two = leaves(w._items_menu([row, row]))
assert not any(t.startswith("Items that look like") for t in two)
assert not have["Restore original picture"].isEnabled()
from assetloom import picfix
picfix.flag(w.index, [row])
have = leaves(w._items_menu([row]))
assert have["Restore original picture"].isEnabled()
have["Restore original picture"].trigger()
assert not picfix.fixed_ids(w.index, [row.id])
if len(sys.argv) > 1:
    for name, m in (("tools", tools), ("items", menu)):
        m.ensurePolished(); m.adjustSize(); m.grab().save(os.path.join(sys.argv[1], name + ".png"))
print("all good", flush=True)
os._exit(0)
'''


def test_menus(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"),
               HOME=str(tmp_path), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE] + ([os.environ["MENU_PICTURES"]] if os.environ.get("MENU_PICTURES")
                                                       else []), env=env, capture_output=True, text=True, timeout=120)
    assert "all good" in r.stdout, r.stdout + r.stderr
