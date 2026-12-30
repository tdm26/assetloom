"""How a run ended is told by the next one."""
import os
import signal
import subprocess
import sys
import time

import pytest

from assetloom import applog, config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_how_the_last_run_ended(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    logs = tmp_path / "logs"
    assert applog.how_it_ended() == ""                          # never ran
    applog.running_mark(True)
    assert "ended from outside" in applog.how_it_ended() and "last sign of life" not in applog.how_it_ended()   # an older version's mark
    applog.alive()
    said = applog.how_it_ended()
    assert "last sign of life " + time.strftime("%Y-%m-%d") in said and " 0 MB in use" not in said, said
    (logs / "crash.log").write_text("d  start\nFatal Python error: old\nd  start\nWindows fatal exception: code 0x8001010d\nThread 1\n")
    assert "ended from outside" in applog.how_it_ended()        # the main process continued after this COM exception
    with open(logs / "crash.log", "a") as f:
        f.write("Windows fatal exception: access violation\n")
    assert "it crashed (Windows fatal exception: access violation)" in applog.how_it_ended()
    applog.running_mark(False)
    assert applog.how_it_ended() == ""                          # closed normally
    applog.alive()
    (logs / "running").write_text("half")
    assert "did not close normally" in applog.how_it_ended()


@pytest.mark.skipif(os.name == "nt", reason="ends the app with a signal")
def test_an_ended_app_is_noticed(tmp_path):
    env = dict(os.environ, PYTHONPATH=ROOT, ASSETLOOM_HOME=str(tmp_path), QT_QPA_PLATFORM="offscreen")
    log = tmp_path / "logs" / "app.log"
    for n in (1, 2):
        p = subprocess.Popen([sys.executable, "-m", "assetloom"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 60
        while not (log.exists() and log.read_text().count("  start ") == n) and time.time() < end and p.poll() is None:
            time.sleep(.1)
        time.sleep(1)
        assert p.poll() is None
        p.send_signal(signal.SIGKILL)
        p.wait()
    assert log.read_text().count("ended from outside") == 1


def test_a_window_that_stands_still_is_noted(tmp_path):
    code = '''if 1:
        import sys, time
        from assetloom import applog
        applog.STILL = .3
        applog.watch_crashes()
        applog.running_mark(True)
        applog.alive()
        def busy_for_long():
            time.sleep(1)
        busy_for_long()
        if sys.argv[1] == "on":
            applog.alive()
            applog.running_mark(False)
            applog.running_mark(True)
            time.sleep(.6)              # called off: nothing more is written
    '''
    env = dict(os.environ, PYTHONPATH=ROOT, ASSETLOOM_HOME=str(tmp_path))
    ask = [sys.executable, "-c", "from assetloom import applog; print(applog.how_it_ended())"]
    for how, said in (("on", "ended from outside"), ("stays", "stood still")):
        subprocess.run([sys.executable, "-c", code, how], env=env, check=True)
        assert said in subprocess.run(ask, env=env, capture_output=True, text=True, check=True).stdout
    trace = (tmp_path / "logs" / "crash.log").read_text()
    assert trace.count("Timeout (") == 2 and trace.count("busy_for_long") == 2 and trace.count("went on after 1 seconds") == 1
    assert "stood still for 1 seconds" in (tmp_path / "logs" / "app.log").read_text()
