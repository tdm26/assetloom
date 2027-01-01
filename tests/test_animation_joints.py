"""Opt-in: hips and knees that keep their size when they bend, in a private Blender 5 background process."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSETLOOM_ANIMATION_TEST_BLENDER")


@pytest.mark.skipif(not BLENDER, reason="Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
def test_a_hip_that_swells_when_it_bends_gets_its_size_back_and_nothing_else_changes():
    done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                           str(ROOT / "tests/animation_joints_fixture.py")],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert done.returncode == 0 and "JOINTS OK" in done.stdout, done.stdout + done.stderr
