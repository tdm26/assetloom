"""Tests never touch the real AssetLoom folder (~/.assetloom): a test run on a computer that
uses AssetLoom once replaced its settings file."""
import os
import tempfile

os.environ["ASSETLOOM_HOME"] = tempfile.mkdtemp(prefix="assetloom-tests-")
