"""Doors, tables and repeated things, in a real Blender. See animation_doors_fixture."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSETLOOM_ANIMATION_TEST_BLENDER")


@pytest.mark.skipif(not BLENDER, reason="Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
def test_doors_tables_and_repeated_things():
    done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(ROOT / "tests/animation_doors_fixture.py")],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert done.returncode == 0 and "DOORS OK" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
