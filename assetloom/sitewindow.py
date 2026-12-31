"""A website of the user in a window of its own, for pages AssetLoom can't read by itself.

    python -m assetloom.sitewindow <website id> [address]

It is an ordinary browser window that the user works. "Take the cards on this page" reads the page they are
looking at and keeps its cards (``sites.keep``); the Online tab sees them arrive. It runs as its own program because
Qt's browser wants to be set up before the application starts, and so that a website can never stop AssetLoom.
"""
from __future__ import annotations

import os
import sys

from . import config, sites


def possible() -> bool:
    """False in the installed .exe, and where Qt came without its browser."""
    from importlib.util import find_spec
    return not getattr(sys, "frozen", False) and find_spec("PySide6.QtWebEngineWidgets") is not None


def main(argv: list[str]) -> int:
    import shiboken6
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

    site = sites.get(argv[0]) if argv else None
    if site is None:
        return 2
    app = QApplication(sys.argv[:1])
    # its own place for cookies, so the user stays signed in
    store = os.path.join(config.HOME, "online-sites", "browser")
    profile = QWebEngineProfile("assetloom-sites")
    profile.setPersistentStoragePath(os.path.join(store, "data"))
    profile.setCachePath(os.path.join(store, "cache"))

    class View(QWebEngineView):
        def createWindow(self, _kind):       # links that want a new tab open here
            return self

    win = QWidget()
    win.setWindowTitle("%s - AssetLoom" % site["name"])
    win.resize(1200, 850)
    view = View()
    view.setPage(QWebEnginePage(profile, view))
    back, forward = QPushButton("Back"), QPushButton("Forward")
    back.clicked.connect(view.back)
    forward.clicked.connect(view.forward)
    where = QLineEdit()

    def go():
        url = sites.address(where.text())
        if url:
            view.load(QUrl(url))
    where.returnPressed.connect(go)
    view.urlChanged.connect(lambda u: where.setText(u.toString()))
    outside = QPushButton("Open in my browser")
    outside.clicked.connect(lambda: QDesktopServices.openUrl(view.url())
                            if view.url().scheme() in ("http", "https") else None)
    take = QPushButton("Take the cards on this page")
    take.setStyleSheet("font-weight:600; padding:6px 14px")
    told = QLabel("Search or browse until you see the items you want, then take their cards into AssetLoom.")
    told.setWordWrap(True)

    def took(text: str):
        take.setEnabled(True)
        cards = sites.cards_in(text, view.url().toString(), site["id"])
        if not cards:
            told.setText("No cards found on this page. Go to a page that lists items with pictures, "
                         "and wait until they show.")
            return
        new, total = sites.keep(site["id"], cards)
        told.setText("%d card%s on this page, %d new. AssetLoom has %d from %s now. Go to the next page for more." % (
            len(cards), "" if len(cards) == 1 else "s", new, total, site["name"]))

    def press():
        take.setEnabled(False)
        view.page().toHtml(took)
    take.clicked.connect(press)

    top, bottom, lay = QHBoxLayout(), QHBoxLayout(), QVBoxLayout(win)
    for w in (back, forward):
        top.addWidget(w)
    top.addWidget(where, 1)
    top.addWidget(outside)
    bottom.addWidget(told, 1)
    bottom.addWidget(take)
    lay.addLayout(top)
    lay.addWidget(view, 1)
    lay.addLayout(bottom)
    view.load(QUrl((sites.address(argv[1]) if len(argv) > 1 else "") or site["url"]))
    win.show()
    win.raise_()
    win.activateWindow()
    app.site_window = win, view, take, told  # for the tests
    code = app.exec()
    shiboken6.delete(view.page())            # the page goes before its profile
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
