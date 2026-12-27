"""After "Send to ...", the app shows what became of it."""
import ast
import json
import os
import subprocess
import sys
import time

from assetloom import arrivals, bridge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def say(home, host, *lines):
    os.makedirs(home / "logs", exist_ok=True)
    with open(home / "logs" / (host + ".log"), "a", encoding="utf-8") as fh:
        fh.write("".join("2026-12-24T03:47:39.448Z  %s\n" % x for x in lines))


def job(home, host, n):
    d = home / "queue" / host
    d.mkdir(parents=True, exist_ok=True)
    (d / ("%d.json" % n)).write_text("{}")
    return d / ("%d.json" % n)


def test_daz_studio_loads_one_and_refuses_one(tmp_path):
    say(tmp_path, "daz", "Loaded something else.")          # from before
    w = arrivals.Watch("daz", str(tmp_path))
    a, b = job(tmp_path, "daz", 1), job(tmp_path, "daz", 2)
    assert w.look() == 2 and arrivals.summary(w, 2) == ("wait", "DAZ Studio is working on it (2 left)...")
    say(tmp_path, "daz", "Loaded Night Dress.")
    a.unlink()
    assert w.look() == 1 and w.results == [(True, "Loaded Night Dress.")]
    say(tmp_path, "daz", "ERROR in job 2.json: boom", "Not applied: Red changes Cloth, which Hat does not have.")
    b.unlink()
    assert w.look() == 0 and len(w.results) == 2
    assert arrivals.summary(w, 0) == ("bad", "DAZ Studio: 1 of 2 did not arrive")


def test_nobody_listens(tmp_path):
    w = arrivals.Watch("blender", str(tmp_path))
    job(tmp_path, "blender", 1)
    w.started -= 30
    assert "has not taken it yet" in arrivals.summary(w, w.look())[1]
    (tmp_path / "queue" / "blender.listening").write_text("1")
    assert "working on it" in arrivals.summary(w, w.look())[1]


def test_every_refusal_of_the_daz_scripts_is_known():
    """The sentences come from the DAZ scripts: a new refusal there must be known here."""
    import re
    text = open(os.path.join(ROOT, "hosts", "daz", "assetloom_core.dsi"), encoding="utf-8").read()
    said = re.findall(r'return "((?:[^"\\]|\\.)+)', text)
    bad = [s for s in said if re.search(r"n't|\bnot\b|\bno\b|first|Select", s) and " " in s.strip()]
    assert len(bad) > 6
    for s in bad:
        assert arrivals.read_line("daz", "x  " + s) == (False, s.strip()), s


def test_blender_writes_what_the_app_reads(tmp_path):
    path = os.path.join(ROOT, "hosts", "blender", "assetloom_bridge", "__init__.py")
    fn = [n for n in ast.parse(open(path, encoding="utf-8").read()).body
          if isinstance(n, ast.FunctionDef) and n.name in ("tell_app", "sign_of_life")]
    names = {"os": os, "json": json, "time": time, "home_dir": lambda: str(tmp_path), "_beat": [0.0]}
    exec(compile(ast.Module(fn, []), path, "exec"), names)
    w = arrivals.Watch("blender", str(tmp_path))
    j = job(tmp_path, "blender", 1)
    j.write_text(json.dumps({"asset": {"name": "Coat"}}))
    names["tell_app"](str(j), True, "Imported Coat")
    names["tell_app"](str(j), False, "No DAZ character\nin the scene")
    names["sign_of_life"]()
    assert w.look() == 1 and w.listening()
    assert w.results == [(True, "Imported Coat"), (False, "Coat: No DAZ character in the scene")]


CODE = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication, QMessageBox
from assetloom import bridge, config
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(sys.argv[1]), scan_root(sys.argv[1]))
w.show(); w.refresh(); w.queue_timer.stop()
w.send_rows([w.model.rows[0]], "blender")
w._look_for_arrivals()
assert w.sent_label.isVisibleTo(w) and "working on it" in w.sent_label.text(), w.sent_label.text()
q = os.path.join(config.QUEUE_DIR, "blender")
os.remove(os.path.join(q, os.listdir(q)[0]))
os.makedirs(os.path.join(config.HOME, "logs"), exist_ok=True)
with open(os.path.join(config.HOME, "logs", "blender.log"), "a") as fh:
    fh.write("t  FAILED  Pic: no <room>\n")
w._look_for_arrivals()
assert "Blender: Pic: no &lt;room&gt;" in w.sent_label.text(), w.sent_label.text()
said = []
QMessageBox.information = lambda *a: said.append(a[2])
w.sent_label.linkActivated.emit("blender")
assert "Pic: no <room>" in said[0] and not w.sent_label.isVisibleTo(w)
# picked in the add-on's panel: the app sends it, once
ask = os.path.join(config.QUEUE_DIR, "ask")
os.makedirs(ask)
for aid, age in ((w.model.rows[0].id, 0), ("closed-long-ago", 900)):
    with open(os.path.join(ask, aid + ".json"), "w") as fh:
        fh.write('{"id": "%s"}' % aid)
    os.utime(fh.name, (time.time() - age,) * 2)
before = len(os.listdir(q))
w._answer_blender()
w._answer_blender()
assert len(os.listdir(q)) == before + 1 and os.listdir(ask) == [], os.listdir(q)
# what waited since before this start shows too, and can be called off
w._sent.clear(); w.sent_label.hide()
for n in os.listdir(q):
    os.remove(os.path.join(q, n))
one = w.model.rows[0]
for _ in range(3):
    bridge.send(one, "daz")
first = bridge.waiting("daz")[0]
with open(os.path.join(config.QUEUE_DIR, "daz.working"), "w") as fh:
    fh.write(os.path.basename(first["file"]))
w._look_for_arrivals()
assert w.sent_label.isVisibleTo(w) and "3 left" in w.sent_label.text(), w.sent_label.text()
boxes, pick = [], "Keep"
def ask(box):
    boxes.append(box.text())
    box._b = next(b for b in box.buttons() if b.text().startswith(pick))
    return 0
QMessageBox.exec = ask
QMessageBox.clickedButton = lambda box: box._b
w.sent_label.linkActivated.emit("daz")
assert bridge.pending("daz") == 3 and "(being loaded now)" in boxes[0] and "(sent just now)" in boxes[0], boxes
pick = "Don't send these 3"
w.sent_label.linkActivated.emit("daz")
assert [j["file"] for j in bridge.waiting("daz")] == [first["file"]]        # the one that DAZ Studio has begun
os.remove(os.path.join(config.QUEUE_DIR, "daz.working"))
pick = "Don't send it"
w.sent_label.linkActivated.emit("daz")
assert bridge.pending("daz") == 0 and not w.sent_label.isVisibleTo(w) and not w._sent
print("fine", flush=True)
os._exit(0)
'''


def test_the_line_in_the_window(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "Chair.obj").write_text("v 0 0 0\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr


def test_the_age_of_a_send():
    assert [arrivals.ago(0, s) for s in (5, 60, 300, 3600, 47 * 3600, 3 * 86400)] == [
        "just now", "1 minute ago", "5 minutes ago", "1 hour ago", "47 hours ago", "3 days ago"]


def test_a_broken_job_is_listed_too(tmp_path):
    (tmp_path / "daz").mkdir()
    (tmp_path / "daz" / "1.json").write_text("{ no")
    (tmp_path / "daz" / "2.json").write_text("[]")
    got = bridge.waiting("daz", str(tmp_path))
    assert [j["name"] for j in got] == ["An item"] * 2 and bridge.call_off(got) == 2 and not bridge.pending("daz", str(tmp_path))
    assert bridge.call_off(got) == 0


def test_an_old_send_does_not_hold_up_a_restart(tmp_path):
    d = tmp_path / "daz"
    d.mkdir()
    (d / "1.json").write_text("{}")
    assert bridge.sending("daz", str(tmp_path))
    os.utime(d / "1.json", (time.time() - 900,) * 2)
    assert not bridge.sending("daz", str(tmp_path)) and bridge.pending("daz", str(tmp_path)) == 1


def test_a_program_that_asks_something(tmp_path):
    (tmp_path / "queue" / "daz").mkdir(parents=True)
    (tmp_path / "queue" / "daz" / "1.json").write_text("{}")
    beat = tmp_path / "queue" / "daz.listening"
    beat.write_text("1")
    w = arrivals.Watch("daz", str(tmp_path))
    assert "working on it" in arrivals.summary(w, w.look())[1]
    w.started -= 200
    os.utime(beat, (time.time() - 200,) * 2)
    assert "asking you something" in arrivals.summary(w, w.look())[1]
