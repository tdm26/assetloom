"""Says when a filter keeps out what a search would find: "12 more in other categories - Show them". Without it, a filter
that is still set, or an item its maker filed elsewhere, looks as if the library does not have it."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import QThreadPool, QUrl

from .. import applog, config, kinds, spelling
from ..db import Index
from ..query import parse as parse_query

# (combo box of the window, what the search calls it, what to say)
FILTERS = (("cat_combo", ("subtype", "types"), "in other categories"), ("type_combo", ("types",), "of other types"),
           ("fit_combo", ("figure",), "for other figures"), ("ext_combo", ("ext",), "with another extension"),
           ("tile_combo", ("tileable",), "without the tiling filter"), ("app_combo", ("works_with",), "for other programs"),
           ("length_combo", ("length",), "of another length"),
           ("adult_combo", ("adult",), "that are not adult content"),
           ("missing_combo", ("missing",), "without the filter for missing files"))
ALWAYS = ("cat_combo", "type_combo")        # said next to results too; the others only when nothing was found


def _set(win) -> list:
    out = []
    for combo, args, say in FILTERS:
        v = getattr(win, combo).currentData()
        # adult content that is switched off stays unmentioned
        if v is not None and not (combo == "adult_combo" and v != "only"):
            out.append((combo, args, say))
    return out


def look(win, query: str, args: dict, q, found: int) -> None:
    """Count in the background what the filters keep out of this search. ``args``: what Index.search was asked."""
    win._kept_out, win._fewer = [], []
    old = getattr(win, "_lockout_task", None)
    if old is not None:
        old.stop = True
    on = [f for f in _set(win) if not found or f[0] in ALWAYS]
    # nothing has all the words: what is there without one of them
    drop = list(dict.fromkeys(q.words)) if not found and 2 <= len(q.words) <= 6 else []
    if not (on or drop) or q.picked or not (q.words or q.phrases or q.either):
        return
    from .tools import _Task
    hide, fuzzy = win.index.hide_copies, win.index.fuzzy
    fewer: list = []

    def work(task):
        index = Index(config.DB_PATH)
        index.hide_copies, index.fuzzy = hide, fuzzy
        try:
            out = []
            for combo, names, say in on:
                if task.stop:
                    return []
                free = {**args, **{n: [] if n == "types" else None for n in names}}
                n = len(index.search(text=query, **free)) - found
                if n > 0:
                    out.append((combo, say, n))
            if not out and not found and len(on) > 1 and not task.stop:
                free = {**args, **{n: [] if n == "types" else None for _c, names, _s in on for n in names}}
                n = len(index.search(text=query, **free))
                if n:
                    out.append(("all", "without these filters", n))
            for w in drop if not out else ():
                if task.stop:
                    return []
                rest = " ".join(re.sub(r"(?<!\S)%s(?!\S)" % re.escape(w), " ", query, flags=re.I).split())
                n = len(index.search(text=rest, **args)) if rest and rest != query else 0
                if n:
                    fewer.append((n, w, rest))
            return out
        finally:
            index.conn.close()

    def done(res):
        if task.stop:
            return
        if isinstance(res, Exception):
            applog.log("filters: %r" % res)
            return
        win._kept_out, win._fewer = res, sorted(fewer)[:3]      # the fewest say the most
        if res or fewer:
            win._update_crumbs(bool(win.search.text().strip()))
            win._update_empty(True)
    task = win._lockout_task = _Task(work)
    task.sig.done.connect(done)
    QThreadPool.globalInstance().start(task)


def prepare(win) -> None:
    """After an update no scan may follow, and only a scan works out which other categories an item belongs to."""
    if (getattr(getattr(win, "_kinds_task", None), "running", False) or (win.scan_worker and win.scan_worker.isRunning())
            or not (kinds.missing(win.index) or not win.index.sped_up())):
        return
    from . import viewstate
    from .tools import _Task
    hide = win.index.hide_copies

    def work(task):
        index = Index(config.DB_PATH)
        index.hide_copies = hide
        try:
            index.speed_up()
            index._newest_first()
            return len(kinds.all_ids(index))
        finally:
            index.conn.close()

    def done(res):
        if isinstance(res, Exception):
            applog.log("categories: %r" % res)
        elif not kinds.missing(win.index):          # else something changed meanwhile, and the next look does it
            applog.log("categories: ready")
            win.reload_sidebar()
            if win.cat_combo.currentData() or win.search.text().strip():
                viewstate.refresh_in_place(win)
    win._kinds_task = _Task(work)
    win._kinds_task.sig.done.connect(done)
    QThreadPool.globalInstance().start(win._kinds_task)


def _links(win) -> list[str]:
    return ['{:,} {} &nbsp;<a style="color:#d9822b" href="free:{}">Show {}</a>'.format(
        n, html.escape(say), combo, "it" if n == 1 else "them") for combo, say, n in getattr(win, "_kept_out", [])]


def note(win) -> str:
    """Above the items that were found."""
    got = _links(win) if win.model.rowCount() else []
    return " &nbsp; ".join(['<span style="color:#e0b050">+ %s</span>' % x for x in got] + _other_words(win))


def _other_words(win) -> list[str]:
    """Which other words the search looked for, and a way to have only the typed one."""
    if not win.index.fuzzy:
        return []
    out = []
    for w in spelling.groups(parse_query(win.search.text()).words):
        more = spelling.other_words(w)
        if more:
            out.append('<span style="color:#999">Also looked for %s &nbsp;<a style="color:#d9822b" href="only:%s">Only '
                       '&quot;%s&quot;</a></span>' % (html.escape(", ".join(more)), html.escape(w), html.escape(w)))
    return out


def empty(win) -> str:
    """In the middle of an empty list."""
    got = _links(win)
    fewer = ['Without &quot;%s&quot;: <a style="color:#d9822b" href="words:%s">%s item%s</a>' % (
        html.escape(w), bytes(QUrl.toPercentEncoding(rest)).decode(), "{:,}".format(n), "" if n == 1 else "s")
        for n, w, rest in getattr(win, "_fewer", [])]
    if fewer and not got:
        return "No item has all of these words.<br>%s<br><br>" % "<br>".join(fewer)
    return "" if not got else "But there %s:<br>%s<br><br>" % ("is" if win._kept_out[0][2] == 1 else "are", "<br>".join(got))


def clicked(win, href: str) -> bool:
    if href.startswith("only:"):
        w = href[5:]
        win.search.setText(re.sub(r"(?<![\w\":-])%s(?![\w\":-])" % re.escape(w), '"%s"' % w, win.search.text(), flags=re.I))
        return True
    if href.startswith("words:"):
        win.search.setText(QUrl.fromPercentEncoding(href[6:].encode()))
        return True
    if not href.startswith("free:"):
        return False
    which = href[5:]
    boxes = [getattr(win, combo) for combo, _a, _s in _set(win) if which in (combo, "all")]
    for i, box in enumerate(boxes):
        to = max(0, box.findData("blur" if box is win.adult_combo else None))
        if i < len(boxes) - 1:                      # one new list is enough
            box.blockSignals(True)
            box.setCurrentIndex(to)
            box.blockSignals(False)
        else:
            box.setCurrentIndex(to)
    return True
