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


@pytest.fixture(autouse=True)
def _no_windows_left():
    """A closed main window still has jobs planned for seconds later, such as a rescan. In a later
    test that scan wrote to the later test's library."""
    yield
    import sys
    M = sys.modules.get("assetloom.ui.main_window")
    if M is None:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    for w in QApplication.topLevelWidgets():
        if isinstance(w, M.MainWindow):
            if hasattr(w, "restart_wanted"):        # some tests use a window that was never built up
                for page in (getattr(w, n, None) for n in ("studio", "tailor", "upgrade")):
                    if page is not None:            # after a failed test it would ask about unsaved work, and wait forever
                        page.may_leave = lambda: True
                w.close()
            w.deleteLater()
            QCoreApplication.sendPostedEvents(w, QEvent.DeferredDelete)
