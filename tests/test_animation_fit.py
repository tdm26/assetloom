"""Opt-in: the check of how clothes sit on each other, in a private Blender 5 background process."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSETLOOM_ANIMATION_TEST_BLENDER")


@pytest.mark.skipif(not BLENDER, reason="Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
def test_a_patch_that_shows_through_is_tucked_in_and_a_collar_stays():
    done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                           str(ROOT / "tests/animation_fit_fixture.py")],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
