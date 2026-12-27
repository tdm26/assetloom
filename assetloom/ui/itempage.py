"""The page of one item: the item and everything that belongs to it, with buttons for each kind and a list of its
folders to filter by, and a way back to the list as it was. And the list that shows only main items (parts.py)."""
from __future__ import annotations

import os

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QComboBox, QPushButton, QWidget

from .. import applog, bases, config, kinds, parts
from ..db import Index, LazyRows
from . import viewstate

REST = "rest"               # the button for what the product has for its other pieces


# ------------------------------------------------------------------ the list with main items only
def _wants_parts(win, q, f, subtype) -> bool:
    """Was something chosen that is about the materials and poses themselves?"""
    return bool(subtype or any(kinds.of_word(w) in kinds.STYLES for w in q.words) or f.get("whole") or f["picture_fix"] or f["collection_id"] or f["favorites"] or q.subtypes or q.smarts
                or q.products or q.collections or q.favorite or q.like or q.picked or q.hidden or q.copies
                or q.added_within is not None or q.used_within is not None or q.notes
                or q.min_length is not None or q.max_length is not None or win.missing_combo.currentData())


def arrange(win, rows, q, f, subtype):
    """(the rows to show, how many parts of items were left out)"""
    ids = getattr(rows, "ids", None)
    page = shown(win)
    if page and ids is not None:
        if page.id in ids:                  # the item itself comes first, however the list is sorted
            return LazyRows(win.index, [page.id] + [i for i in ids if i != page.id]), 0
        return rows, 0
    if not ids or win.group_combo.currentData() != "main" or _wants_parts(win, q, f, subtype):
        return rows, 0
    out = parts.known(win.index)
    if out is None:                         # takes a moment on a big library: the list is there meanwhile
        _work_out(win)
        out = getattr(win, "_parts_last", None) or parts.before(win.index)      # as it was, until that is done
        if out is None:
            return rows, 0
    win._parts_last = out
    main = [i for i in ids if i not in out]
    # only colors match, or this is a folder with nothing else: better those than an empty list
    return (LazyRows(win.index, main), len(ids) - len(main)) if main else (rows, 0)


def _work_out(win, tries: int = 3) -> None:
    from .tools import _Task
    # a scan has them ready when it ends; asking before that would only slow it down
    if getattr(getattr(win, "_parts_task", None), "running", False) or (win.scan_worker and win.scan_worker.isRunning()):
        return
    hide = win.index.hide_copies

    def work(task):
        index = Index(config.DB_PATH)
        index.hide_copies = hide
        try:
            return len(parts.part_ids(index))
        finally:
            index.conn.close()

    def done(res):
        if isinstance(res, Exception):
            applog.log("main items: %r" % res)
        elif parts.known(win.index) is not None:
            viewstate.refresh_in_place(win)
        elif tries:                 # the library changed meanwhile
            _work_out(win, tries - 1)
    win._parts_task = _Task(work)
    win._parts_task.sig.done.connect(done)
    QThreadPool.globalInstance().start(win._parts_task)


def note(win) -> str:
    n = getattr(win, "_parts_out", 0)
    return "" if not n else (
        '<span style="color:#777">+ {:,} styles and poses on the pages of their items '
        '(double-click an item) &nbsp;</span><a style="color:#d9822b" href="everything">Show everything</a>'.format(n))


# ------------------------------------------------------------------ the page of an item
def shown(win):
    """The item whose page is open, or None."""
    if win.filter.get("extra") != viewstate.PICKED or win.search.text().strip():
        return None
    return getattr(win, "_item_page", None)


def opens(win, row) -> bool:
    """Does a double-click open a page? On a page, and for an item without anything else, it sends."""
    return shown(win) is None and parts.is_main(row, win.index) and (
        not parts.is_main(row) or bases.may_have_styles(win.index, row) or any(r.subtype in parts.POSES + parts.HELPERS + parts.VIEWS + parts.STYLES
                                                     for r in win.index.made_for(row, 5)))


def open_item(win, row, select=None) -> None:
    """Shows the page at once with the item; what belongs to it is added when it is found."""
    from .tools import _Task
    old = getattr(win, "_page_task", None)
    if old is not None:
        old.stop = True
    win._page_busy = True
    win._page_ids, win._page_rest, win._page_kinds, win._page_kind = [], [], [], None
    viewstate.show_picked(win, [row.id], row.name, row)
    _select(win, row.id)

    def work(task):
        index = Index(config.DB_PATH)
        try:
            ids = parts.of_item(index, row, stop=lambda: task.stop)
            return ids, parts.rest_of(index, row, ids)
        finally:
            index.conn.close()

    def done(res):
        if task.stop or getattr(win, "_item_page", None) is not row:
            return
        win._page_busy = False
        if isinstance(res, Exception):
            applog.log("item page: %r" % res)
            win.statusBar().showMessage("Could not read what belongs to it: %s" % res, 6000)
            res = [], []
        win._page_ids, win._page_rest = [row.id] + res[0], res[1]
        if select is not None and select.id not in win._page_ids:
            win._page_ids.append(select.id)
            win._page_rest = [i for i in win._page_rest if i != select.id]
        win._page_kinds = parts.groups(win.index, win._page_ids[1:])
        if win.filter.get("extra") != viewstate.PICKED:
            return                          # went back already
        win.index.picked = win._page_ids
        _fill_folders(win, row)
        win.refresh()
        if select is not None and shown(win):
            _select(win, select.id)
    task = win._page_task = _Task(work)
    task.sig.done.connect(done)
    update_bar(win)
    QThreadPool.globalInstance().start(task)


def _select(win, aid: str) -> None:
    if aid in win.model.pos:
        win.view.setCurrentIndex(win.model.index(win.model.pos[aid]))


def build_bar(win) -> QWidget:
    from .main_window import FlowLayout
    bar = win.item_bar = QWidget()
    FlowLayout(bar, spacing=6)
    back = win.item_back = QPushButton("\u2190 Back", bar)
    back.setToolTip("Back to the list as you left it")
    back.clicked.connect(lambda: viewstate.leave_added(win))
    bar.layout().addWidget(back)
    draw = QPushButton("Design\u2026", bar)
    draw.setToolTip("Remove a printed text or logo from this item, or put your own design on it")
    draw.clicked.connect(lambda: shown(win) and win.open_designer(shown(win)))
    bar.layout().addWidget(draw)
    fit = QPushButton("Shape\u2026", bar)
    fit.setToolTip("Change the shape of this item: longer or shorter, tighter or looser, with a zipper, buttons or pockets")
    fit.clicked.connect(lambda: shown(win) and win.open_tailor(shown(win)))
    bar.layout().addWidget(fit)
    win.item_chips = []
    box = win.item_folders = QComboBox(bar)
    box.setToolTip("Only what is in one of the item's folders")
    box.currentIndexChanged.connect(lambda _i: _folder_chosen(win))
    bar.hide()
    return bar


def _folder_chosen(win) -> None:
    if shown(win):
        win.filter["dir_prefix"] = win.item_folders.currentData()
        win.refresh()


def _fill_folders(win, row) -> None:
    """The folders the parts are in, named from the item's own folder on."""
    import json
    box = win.item_folders
    box.blockSignals(True)
    box.clear()
    box.addItem("Folder: Any", None)
    dirs = [r[0] for r in win.index.conn.execute(
        "SELECT DISTINCT dir FROM assets WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(win._page_ids[1:] + win._page_rest),))]
    base = row.dir.rstrip("\\/")
    named = []
    for d in dirs:
        tail = d[len(base):].strip("\\/") if d.startswith((base + "\\", base + "/")) else os.path.join(
            *d.replace("\\", "/").split("/")[-2:])
        if tail and d != base:
            named.append((tail.replace("\\", "/").replace("/", " / "), d))
    for tail, d in sorted(named, key=lambda x: x[0].lower()):
        box.addItem(tail, d)
    box.blockSignals(False)


def clear_filters(win) -> None:
    if shown(win):
        win.filter.update(subtype=None, dir_prefix=None)
        win._page_kind, win.index.picked = None, win._page_ids or win.index.picked
        win.item_folders.blockSignals(True)
        win.item_folders.setCurrentIndex(0)
        win.item_folders.blockSignals(False)


def _kind_chosen(win, subtype) -> None:
    if shown(win):
        win._page_kind = subtype
        win.filter["subtype"] = None if subtype == REST else subtype
        win.index.picked = win._page_rest if subtype == REST else win._page_ids
        win.refresh()
        win.view.verticalScrollBar().setValue(0)


def update_bar(win) -> None:
    """The buttons follow the page: which kinds there are, how many, and which one is chosen."""
    page = shown(win)
    win.item_bar.setVisible(page is not None)
    win.group_combo.setEnabled(page is None)
    win.folder_search.setPlaceholderText("Search on this page..." if page else "Search folder...")
    if page is None:
        return
    lay = win.item_bar.layout()
    for b in win.item_chips:
        lay.removeWidget(b)
        b.hide()
        b.deleteLater()
    lay.removeWidget(win.item_folders)
    win.item_chips = []
    now = win._page_kind
    kinds = getattr(win, "_page_kinds", [])
    busy = getattr(win, "_page_busy", False)
    chips = [(None, "Looking for what belongs to it\u2026" if busy else "All ({:,})".format(len(win._page_ids)))]
    chips += [(sub, "{} ({:,})".format(name, n)) for sub, name, n in kinds]
    if win._page_rest:
        chips.append((REST, "Rest of its product ({:,})".format(len(win._page_rest))))
    for sub, text in chips:
        b = QPushButton(text, win.item_bar)
        b.setCheckable(True)
        b.setChecked(sub == now and not busy)
        b.setEnabled(not busy)
        if sub == REST:
            b.setToolTip("For the other pieces of the product or folder, or AssetLoom could not tell which piece they are for")
        b.clicked.connect(lambda _c=False, sub=sub: _kind_chosen(win, sub))
        lay.addWidget(b)
        b.show()
        win.item_chips.append(b)
    lay.addWidget(win.item_folders)
    win.item_folders.setVisible(not busy and win.item_folders.count() > 2)
