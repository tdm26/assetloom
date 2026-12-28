"""Help > What's new, and the link at the bottom after an update."""
import os
import subprocess
import sys

from assetloom import __version__, whatsnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_readme_tells_what_is_new_in_this_version():
    path = whatsnew.readme_path(ROOT)
    every = whatsnew.versions(path)
    assert every[0][0] == __version__ and len(every) > 100
    assert whatsnew.headline(every[:1])


def test_only_what_the_user_has_not_seen(tmp_path):
    p = tmp_path / "README.md"
    p.write_text("# X\n\n## New in 0.10.10\n\n- **Two.** More.\n\n## New in 0.10.9\n\n- **One:** text\n\n## Features\n\nno\n")
    assert [v for v, _t in whatsnew.since(str(p), "0.10.9")] == ["0.10.10"]
    assert whatsnew.since(str(p), "0.10.10") == [] and len(whatsnew.since(str(p), "")) == 2
    assert whatsnew.headline(whatsnew.versions(str(p))) == "Two"
    assert "no" not in whatsnew.as_markdown(whatsnew.versions(str(p))).split()
    assert whatsnew.versions(str(tmp_path / "none.md")) == [] and whatsnew.headline([]) == ""


def test_many_updates_at_once_come_in_short():
    path = whatsnew.readme_path(ROOT)
    every = {v: t for v, t in whatsnew.versions(path)}
    best = whatsnew.highlights(path)
    assert len(best) > 10 and all(v in every for v, _t in best)
    news = whatsnew.since(path, "0.11.6")
    text = whatsnew.in_short(path, news)
    assert text.startswith("### %d updates" % len(news)) and "*Tailor* tab" in text and len(text.split()) < 1500
    listed = text.count("\n- ")                 # all that is new to use, and the newest of the small changes
    assert listed == len([v for v, _t in best if v in dict(news)]) + whatsnew.SMALL
    assert "And %d older small changes." % (len(news) - listed) in text and whatsnew.in_short(path, news[:3]) == ""


CODE = r'''
import os, sys
from PySide6.QtWidgets import QApplication
from assetloom import __version__, config, whatsnew
every = [v for v, _t in whatsnew.versions(whatsnew.readme_path(sys.argv[2]))]
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
new = M.MainWindow()                    # a new user: no libraries yet, nothing to announce
assert new.settings["news_seen"] == __version__ and not new.news_label.isVisibleTo(new)
new.index.add_library(sys.argv[1])
s = config.load(); s["news_seen"] = every[2]; config.save(s)
w = M.MainWindow()
assert w.news_label.isVisibleTo(w) and "New: " in w.news_label.text(), w.news_label.text()
shown = []
M.NewsDialog.show = lambda self: shown.append(self.text.toPlainText())
w.show_news()
assert every[0] in shown[0] and every[1] in shown[0] and every[2] not in shown[0].splitlines(), shown[0][:300]
assert not w.news_label.isVisibleTo(w) and config.load()["news_seen"] == __version__
w.show_news()                           # from the menu, with nothing new: the last few versions
assert every[4] in shown[1].splitlines() and every[5] not in shown[1].splitlines()
s = config.load(); s["news_seen"] = "0.11.6"; config.save(s)
boxes = []
M.NewsDialog.show = lambda self: boxes.append(self)
M.MainWindow().show_news()
d = boxes[0]
assert "updates since you last looked" in d.text.toPlainText() and not d.full.isHidden()
d.full.click()
assert every[0] in d.text.toPlainText().splitlines() and d.full.isHidden()
print("fine", flush=True)
os._exit(0)
'''


def test_the_link_in_the_window(tmp_path):
    (tmp_path / "lib").mkdir()
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib"), ROOT], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
