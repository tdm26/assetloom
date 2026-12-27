"""Saved searches keep the words together with every filter, the place in the sidebar and the sorting.

Libraries and collections are kept by path and name, so a saved search also works from a backup or on another computer.
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import APP_NAME
from . import viewstate

ORDER = ("group_combo", "sort_combo")


def now(win) -> dict | None:
    """What the list shows, or None when that can't be saved (picked items, a page of one item)."""
    if viewstate.showing_added(win):
        return None
    words = win.search.text().strip()
    f = win._blank_filter() if words else dict(win.filter)      # the search at the top looks everywhere
    lib, coll = f.pop("library_id"), f.pop("collection_id")
    if lib:
        f["library"] = win._lib_path(lib)
    if coll:
        f["collection"] = next((c["name"] for c in win.index.collections() if c["id"] == coll), None)
    blank = win._blank_filter()
    return {"search": words, "folder_search": "" if words else win.folder_search.text().strip(),
            "combos": {n: getattr(win, n).currentData() for n in viewstate.COMBOS},
            "filter": {k: v for k, v in f.items() if v != blank.get(k)}}


def words_for(win, view: dict) -> str:
    """The search in a few words, for its name and its tooltip."""
    f, out = view["filter"], [view["search"], view["folder_search"]]
    out += [f.get("collection"), os.path.basename((f.get("dir_prefix") or f.get("library") or "").rstrip("/\\")),
            "Favorites" if f.get("favorites") else "", f.get("extra")]
    out += [f.get("subtype")] if f.get("subtype") else [str(t).capitalize() for t in f.get("types") or ()]
    for n, v in view["combos"].items():
        if v is not None and n not in ORDER:
            box = getattr(win, n)
            i = box.findData(v)
            out.append(box.itemText(i).split("  (")[0].strip() if i >= 0 else str(v))
    return ", ".join(dict.fromkeys(x for x in out if x))


def _view_of(row) -> dict | None:
    try:
        view = json.loads(row["view"] or "null")
        return view if isinstance(view, dict) and isinstance(view.get("filter"), dict) and isinstance(view.get("combos"), dict) else None
    except ValueError:
        return None


def _row(win, sid):
    return next((r for r in win.index.saved_searches() if r["id"] == sid), None)


def _same(win, name, but=None):
    return next((r for r in win.index.saved_searches() if r["name"].casefold() == name.casefold() and r["id"] != but), None)


def _current(win) -> dict | None:
    view = now(win)
    if view is None:
        QMessageBox.information(win, APP_NAME, "This page shows picked items, not a search. Go back to your view first.")
    elif not words_for(win, view):
        QMessageBox.information(win, APP_NAME, "Type a search or choose a filter first, then save it.")
        view = None
    return view


def save(win) -> None:
    view = _current(win)
    if view is None:
        return
    name, ok = QInputDialog.getText(win, "Save search", "The search is saved with its filters and sorting.\n\nName:",
                                    text=words_for(win, view)[:60])
    name = name.strip()
    if not ok or not name:
        return
    old = _same(win, name)
    if old and QMessageBox.question(win, APP_NAME, "You already have a saved search called \"%s\". Replace it?" % old["name"]) \
            != QMessageBox.Yes:
        return
    _write(win, old, name, view)
    win.statusBar().showMessage("Saved. You find it in the sidebar under Saved searches.", 6000)


def _write(win, old, name, view):
    if old:
        _undoable(win, "change a saved search", old)
        win.index.delete_search(old["id"])
    win.index.save_search(name, view["search"] or view["folder_search"], json.dumps(view))
    _chosen(win, name)


def _chosen(win, name):
    """The sidebar again, with this search marked: the list shows it already."""
    win.reload_sidebar()
    row = _same(win, name)
    it = win._find_node(("search", (row["id"], row["query"]))) if row else None
    if it is not None:
        win.tree.blockSignals(True)
        win.tree.clearSelection()
        win.tree.setCurrentItem(it)
        it.setSelected(True)
        win.tree.blockSignals(False)


def _undoable(win, what, row):
    old = dict(row)

    def back():
        win.index.delete_search(old["id"])
        for r in win.index.saved_searches():
            if r["name"] == old["name"]:
                win.index.delete_search(r["id"])
        win.index.save_search(old["name"], old["query"], old["view"])
    win.remember_step("%s (%s)" % (what, old["name"]), back)


def update(win, sid) -> None:
    row, view = _row(win, sid), _current(win)
    if row and view:
        _write(win, row, row["name"], view)
        win.statusBar().showMessage("\"%s\" now finds what the list shows. Ctrl+Z takes that back." % row["name"], 6000)


def rename(win, sid) -> None:
    row = _row(win, sid)
    if row is None:
        return
    name, ok = QInputDialog.getText(win, "Rename saved search", "New name:", text=row["name"])
    name = name.strip()
    if not ok or not name or name == row["name"]:
        return
    if _same(win, name, but=sid):
        QMessageBox.information(win, APP_NAME, "You already have a saved search called \"%s\"." % name)
        return
    win.index.delete_search(sid)
    was = [it.data(0, Qt.UserRole) for it in win.tree.selectedItems()] == [("search", (sid, row["query"]))]
    win.index.save_search(name, row["query"], row["view"])
    _chosen(win, name) if was else win.reload_sidebar()


def delete(win, sid) -> None:
    row = _row(win, sid)
    if row:
        _undoable(win, "delete a saved search", row)
        win.index.delete_search(sid)
        win.reload_sidebar()
        win.statusBar().showMessage("Deleted. Ctrl+Z brings it back.", 6000)


def open_(win, sid, words: str) -> str:
    """Set the words and filters of a saved search. The caller fills the list and shows the note.
    One from before 0.12.8 has only words."""
    row = _row(win, sid)
    view = _view_of(row) if row else None
    if view is None:
        view = {"search": words, "folder_search": "", "combos": {}, "filter": {}}
    f, gone = dict(view["filter"]), []
    lib, coll = f.pop("library", None), f.pop("collection", None)
    if lib:
        f["library_id"] = next((r["id"] for r in win.index.libraries() if os.path.normcase(r["path"]) == os.path.normcase(lib)), None)
        gone += [] if f["library_id"] else ["the folder %s" % lib]
    if coll:
        f["collection_id"] = next((c["id"] for c in win.index.collections() if c["name"] == coll), None)
        gone += [] if f["collection_id"] else ["the collection \"%s\"" % coll]
    if view["combos"]:
        for n in viewstate.COMBOS:
            if n not in ORDER:                  # a filter that no longer exists must not leave another one on
                box = getattr(win, n)
                box.blockSignals(True)
                box.setCurrentIndex(max(0, box.findData(None)))
                box.blockSignals(False)
    viewstate.restore(win, {k: view.get(k) for k in ("search", "folder_search", "combos")})
    blank = win._blank_filter()
    win.filter = {**blank, **{k: v for k, v in f.items() if k in blank}}
    return "Shown without %s, which AssetLoom no longer has" % " and ".join(gone) if gone else ""


def again(win, sid, words: str) -> bool:
    """A click on the saved search that is already chosen: True when the list showed something else since."""
    row = _row(win, sid)
    view = _view_of(row) if row else None
    return now(win) != view if view else win.search.text().strip() != words
