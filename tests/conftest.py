"""Tests never touch the real AssetLoom folder (~/.assetloom): a test run on a computer that
uses AssetLoom once replaced its settings file."""
import os
import tempfile

import pytest

os.environ["ASSETLOOM_HOME"] = tempfile.mkdtemp(prefix="assetloom-tests-")

@pytest.fixture(autouse=True)
def _no_old_copies_journal():
    from assetloom import placing
    if os.path.exists(placing.journal_path()):
        os.remove(placing.journal_path())
    yield
