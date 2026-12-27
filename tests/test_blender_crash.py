"""An item that crashed Blender while it loaded is not loaded again at every start."""
import ast
import json
import os
import subprocess
import sys
import time
import traceback

from assetloom import arrivals, bridge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "hosts", "blender", "assetloom_bridge", "__init__.py")


def addon(home, run_job):
    """The add-on's queue, as one Blender has it, without Blender."""
    want = ("tell_app", "process_queue", "queue_dir", "_move_failed", "_working_file", "_working_on", "_runs", "_left_working")
    fn = [n for n in ast.parse(open(PATH, encoding="utf-8").read()).body if isinstance(n, ast.FunctionDef) and n.name in want]
    assert len(fn) == len(want)
    names = {"os": os, "json": json, "time": time, "traceback": traceback, "home_dir": lambda: str(home), "run_job": run_job,
             "_state": {"last": "", "count": 0}, "_redraw": lambda: None}
    exec(compile(ast.Module(fn, []), PATH, "exec"), names)
    return names


def send(home, *names):
    d = home / "queue" / "blender"
    d.mkdir(parents=True, exist_ok=True)
    for i, n in enumerate(names):
        (d / ("%d.json" % i)).write_text(json.dumps({"asset": {"name": n}}))


def test_it_is_skipped_after_a_crash(tmp_path):
    send(tmp_path, "Chair", "Bad Dress", "Lamp")
    loaded = []

    def crash(path):
        name = json.load(open(path))["asset"]["name"]
        if name == "Bad Dress":
            raise SystemExit                # Blender is gone: nothing after this runs
        loaded.append(name)
        return "Imported " + name
    try:
        addon(tmp_path, crash)["process_queue"]()
    except SystemExit:
        pass
    now = bridge.waiting("blender", str(tmp_path / "queue"))
    assert [(j["name"], j["working"]) for j in now] == [("Bad Dress", True), ("Lamp", False)]
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    mark = tmp_path / "queue" / "blender.working"
    mark.write_text(mark.read_text().split("\n")[0] + "\n%d" % dead.pid)
    watch = arrivals.Watch("blender", str(tmp_path))
    n = addon(tmp_path, lambda p: loaded.append(json.load(open(p))["asset"]["name"]) or "Imported")["process_queue"]()
    assert n == 1 and loaded == ["Chair", "Lamp"] and watch.look() == 0 and not mark.exists()
    assert not watch.results[0][0] and "Bad Dress: Blender was closed or crashed" in watch.results[0][1]
    assert os.listdir(tmp_path / "queue" / "blender" / "failed") == ["1.json"]


def test_a_second_blender_leaves_it_to_the_first(tmp_path):
    send(tmp_path, "Chair")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        mark = tmp_path / "queue" / "blender.working"
        mark.write_text("0.json\n%d" % other.pid)
        b = addon(tmp_path, lambda p: "Imported")
        assert b["process_queue"]() == 0 and bridge.pending("blender", str(tmp_path / "queue")) == 1
        os.utime(mark, (time.time() - 7200,) * 2)       # that long ago the number says nothing
        assert b["process_queue"]() == 0 and bridge.pending("blender", str(tmp_path / "queue")) == 0
    finally:
        other.kill()
        other.wait()
    send(tmp_path, "Lamp")
    mark.write_text("nonsense")
    assert b["process_queue"]() == 1 and not mark.exists()
