"""Come back the way the window was left: search, filters, sorting, folder, open branches, the item looked at,
the place in the list, the Online page's search, and the window's own size and layout. Kept in ``<home>/view.json``."""
from __future__ import annotations

import base64
import json
import os

from PySide6.QtCore import QByteArray, QPoint, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView

from .. import applog, config

COMBOS = ("app_combo", "type_combo", "ext_combo", "tile_combo", "fit_combo", "cat_combo", "length_combo", "missing_combo",
          "group_combo", "sort_combo")


def path() -> str:
    return os.path.join(config.HOME, "view.json")


def _tuples(x):
    """JSON makes lists of the sidebar's tuples; turn them back."""
    return tuple(_tuples(v) for v in x) if isinstance(x, list) else x


ADDED, HIDDEN, PICKED = "added:1h", "is:hidden", "is:picked"


def showing_added(win) -> bool:
    return win.filter.get("extra") in (ADDED, HIDDEN, PICKED) and not win.search.text().strip()


def show_picked(win, ids, title: str, item=None) -> None:
    """Just these items, under a title, with a way back. ``item``: they are the page of this one."""
    win.index.picked, win._picked_title = list(ids), title
    show_added(win, PICKED, item)


def show_added(win, what: str = ADDED, item=None) -> None:
    """The newest items (or the ones removed from the view, or picked ones), whatever is filtered or searched now. That view is kept: "Back" brings it
    back, and it is also the one a restart brings back."""
    if not showing_added(win):
        win._before_added = capture(win)
    win._item_page = item
    quiet = [win.search, win.folder_search, win.tree] + [getattr(win, n) for n in COMBOS]
    for w in quiet:
        w.blockSignals(True)
    try:
        win.search.clear()
        win.folder_search.clear()
        win.tree.clearSelection()
        for n in COMBOS:
            if n not in ("group_combo", "sort_combo"):
                getattr(win, n).setCurrentIndex(max(0, getattr(win, n).findData(None)))
    finally:
        for w in quiet:
            w.blockSignals(False)
    win.filter = dict(win._blank_filter(), extra=what)
    win.show_page(0)
    win.refresh()
    win.view.verticalScrollBar().setValue(0)


def leave_added(win) -> None:
    state = {k: v for k, v in (getattr(win, "_before_added", None) or {}).items() if k not in ("geometry", "split")}
    win.filter = win._blank_filter()
    restore(win, state)
    win.refresh()
    go_back(win, state)


def _online(win) -> dict:
    page = getattr(win, "online_win", None)
    return page.state() if page is not None else getattr(win, "_online_view", {})


def capture(win) -> dict:
    before = getattr(win, "_before_added", None)
    if before and showing_added(win):
        return dict(before, online=_online(win))
    sel = win.tree.selectedItems()
    return {
        "search": win.search.text(), "folder_search": win.folder_search.text(),
        "combos": {n: getattr(win, n).currentData() for n in COMBOS},
        "side": sel[0].data(0, Qt.UserRole) if sel else None,
        # a search typed on such a page: "Back" brings back that search, over the whole library
        "filter": win._blank_filter() if win.filter.get("extra") in (ADDED, HIDDEN, PICKED) else dict(win.filter),
        "open": [it.data(0, Qt.UserRole) for it in win._iter_tree() if it.isExpanded() and it.data(0, Qt.UserRole)],
        "current": win.current.id if win.current is not None else None,
        "top": _top_row(win),
        "page": win.stack.currentIndex(), "split": win.split.sizes(),
        "online": _online(win),
        "geometry": base64.b64encode(bytes(win.saveGeometry())).decode("ascii"),
    }


def save(win) -> None:
    """Write it when something changed. Called now and then, so a crash loses little."""
    try:
        text = json.dumps(capture(win))
        if text == getattr(win, "_view_saved", ""):
            return
        config.write_safely(path(), text)
        win._view_saved = text
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        applog.log("view not saved: %r" % exc)


def load() -> dict:
    try:
        with open(path(), encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def restore(win, state: dict) -> None:
    """Set everything without loading the list; the caller refreshes once afterwards."""
    if not state:
        return
    try:
        if isinstance(state.get("online"), dict):
            win._online_view = state["online"]
        if state.get("geometry"):
            win.restoreGeometry(QByteArray(base64.b64decode(state["geometry"])))
        sizes = state.get("split") or []
        if len(sizes) == win.split.count() and sum(sizes) > 0:
            win.split.setSizes([int(x) for x in sizes])
        for name in ("search", "folder_search"):
            box = getattr(win, name)
            box.blockSignals(True)
            box.setText(str(state.get(name) or ""))
            box.blockSignals(False)
        for name, val in (state.get("combos") or {}).items():
            if name not in COMBOS:
                continue
            combo = getattr(win, name)
            i = combo.findData(val)
            if i >= 0:                       # a filter that no longer exists stays at "Any"
                combo.blockSignals(True)
                combo.setCurrentIndex(i)
                combo.blockSignals(False)
        win.tree.blockSignals(True)
        try:
            for data in state.get("open") or []:
                it = win._find_node(_tuples(data))
                if it is not None:
                    win._fill_node(it)
                    it.setExpanded(True)
            side = _tuples(state.get("side"))
            it = win._find_node(side) if side else None
            if it is not None:
                win.tree.clearSelection()
                win.tree.setCurrentItem(it)
                it.setSelected(True)
        finally:
            win.tree.blockSignals(False)
        blank = win._blank_filter()
        kept = {k: v for k, v in (state.get("filter") or {}).items() if k in blank}
        lib, coll = kept.get("library_id"), kept.get("collection_id")
        # a library, folder or collection that is gone would show an empty list
        if (it is not None or not side) and (not lib or win._lib_path(lib)) and (not coll or it is not None):
            win.filter = {**blank, **kept}
    except (TypeError, ValueError, AttributeError, KeyError, RuntimeError) as exc:
        applog.log("view not restored: %r" % exc)


def _top_row(win):
    """(the first card on screen, how far it is scrolled above the edge); None at the top of the list."""
    if win.view.verticalScrollBar().value() <= 0:
        return None
    cell = win.view.gridSize()
    for y in range(2, max(200, 2 * cell.height()), 16):
        for x in range(8, max(60, min(cell.width(), win.view.viewport().width())), 16):
            ix = win.view.indexAt(QPoint(x, y))
            if ix.isValid():
                row = ix.data(Qt.UserRole)
                return (row.id, win.view.visualRect(ix).top()) if row is not None else None
    return None


def _scroll_to(win, place) -> None:
    pos = win.model.pos
    if place and place[0] in pos:
        ix = win.model.index(pos[place[0]])
        win.view.scrollTo(ix, QAbstractItemView.PositionAtTop)
        bar = win.view.verticalScrollBar()
        bar.setValue(bar.value() + win.view.visualRect(ix).top() - int(place[1]))


def refresh_in_place(win) -> None:
    """Fill the list again without moving it: for changes the person did not ask to see."""
    place, bar = _top_row(win), win.view.verticalScrollBar()
    win.refresh()
    if place:
        win.view.doItemsLayout()
        _scroll_to(win, place)
        for wait in (0, 80):                 # the scroll bar comes back and moves the cards once more
            QTimer.singleShot(wait, lambda: _scroll_to(win, place))
    else:
        bar.setValue(0)
        QTimer.singleShot(0, lambda: bar.setValue(0))


def go_back(win, state: dict) -> None:
    """After the list is filled: the item that was open, the place in the list, the page."""
    current, top = state.get("current"), state.get("top")
    pos = win.model.pos
    if current and current in pos:
        win.view.setCurrentIndex(win.model.index(pos[current]))
    if state.get("page") in (1, 2):
        win.show_page(state["page"])

    def scroll():                            # the cards need their places first
        win.view.doItemsLayout()
        if top:
            _scroll_to(win, top)
            QTimer.singleShot(80, lambda: _scroll_to(win, top))
        else:
            win.view.verticalScrollBar().setValue(0)
    QTimer.singleShot(300, scroll)
