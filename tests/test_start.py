"""The app itself starts and keeps running, also with a database that the version before it left. On Windows this uses
the real windows, not Qt's "offscreen"."""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_it_starts_twice(tmp_path):
    env = dict(os.environ, PYTHONPATH=ROOT, ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONUNBUFFERED="1")
    if os.name != "nt":
        env["QT_QPA_PLATFORM"] = "offscreen"
    log, printed = tmp_path / "home" / "logs" / "app.log", tmp_path / "printed.txt"

    def said():
        return log.read_text(encoding="utf-8") if log.exists() else ""
    for n in (1, 2):
        with open(printed, "ab") as out:
            p = subprocess.Popen([sys.executable, "-m", "assetloom"], env=env, stdout=out, stderr=out, cwd=str(tmp_path))
        try:
            end = time.time() + 90
            while said().count("  start ") < n and time.time() < end and p.poll() is None:
                time.sleep(.2)
            time.sleep(6)                       # the jobs that begin once the window is there
            told = said() + printed.read_text(encoding="utf-8", errors="replace")
            assert p.poll() is None and said().count("  start ") == n, told
            assert "ERROR" not in told and "Traceback" not in told, told
        finally:
            p.kill()
            p.wait()
    assert "did not close normally" in said()
    if os.name == "nt":
        print(said())
