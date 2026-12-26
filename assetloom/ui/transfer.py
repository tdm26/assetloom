"""The "what goes to DAZ Studio" window: the item each chosen material or style belongs to, the
styles themselves, and anything that is not installed, before a single file is loaded."""
from __future__ import annotations

import html

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import bases, config, missing, thumbs
from . import itempage

GREEN, AMBER, RED, GREY = "#7fc98b", "#e0a84e", "#e57373", "#999999"


class TransferDialog(QDialog):
    def __init__(self, win, finder, groups, plain, resolver=None):
        super().__init__(win)
        self.win, self.finder, self.groups, self.plain, self.resolver = win, finder, groups, plain, resolver
        self.setWindowTitle("Send to DAZ Studio")
        self.resize(820, 560)
        v = QVBoxLayout(self)
        head = QLabel("A material, style or pose of an object only works on the item it was made for, so that item is sent with it. "
                      "Untick anything you don't want.")
        head.setWordWrap(True)
        v.addWidget(head)
        self.tree = t = QTreeWidget()
        t.setColumnCount(3)
        t.setHeaderLabels(["Goes to DAZ Studio", "What it is", "Why"])
        t.setIconSize(QSize(48, 48))
        t.setRootIsDecorated(False)
        t.setSelectionMode(QTreeWidget.NoSelection)
        t.setWordWrap(True)
        t.header().setSectionResizeMode(0, QHeaderView.Stretch)
        t.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        t.header().setSectionResizeMode(2, QHeaderView.Interactive)
        t.setColumnWidth(2, 260)
        v.addWidget(t, 1)
        self.copies = QCheckBox("Put each of these looks on its own copy of the item, so none replaces another")
        self.copies.setToolTip("Copies sit in the same place, so the first is shown and the others are hidden in "
                               "DAZ Studio's Scene pane until you switch them on. Without this, all looks go on "
                               "one item and only the last one stays visible.")
        self.copies.setChecked(True)
        v.addWidget(self.copies)
        self.need = QLabel()
        self.need.setWordWrap(True)
        self.need.setTextFormat(Qt.RichText)
        self.need.setOpenExternalLinks(False)
        self.need.linkActivated.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))
        v.addWidget(self.need)
        self.skip = QCheckBox("Don't show this window again")
        self.skip.setToolTip("Materials are sent straight away, with their item. The window still opens when an item "
                             "is not installed or not recognised. Switch it back on under 'Send to DAZ' in the "
                             "right panel.")
        self.skip.setChecked(not win.settings.get("daz_transfer_window", True))
        v.addWidget(self.skip)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_send = bb.addButton("Send", QDialogButtonBox.AcceptRole)
        self.b_send.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._ticks: list = []          # (group or None, variation or row, tree item)
        self._heads: list = []          # (group, tree item)
        self._wanted: dict = {}         # products to get, by group
        for g in groups:
            self._add_group(g)
        if plain:
            top = self._item(None, "Also sending", "", "")
            top.setFlags(Qt.ItemIsEnabled)
            for r in plain:
                it = self._item(top, r.name, r.subtype or r.type, "Works without another item", r)
                it.setCheckState(0, Qt.Checked)
                self._ticks.append((None, r, it))
        t.expandAll()
        t.itemChanged.connect(lambda *_: self._update())
        self._update()

    # ------------------------------------------------------------ building
    def _icon(self, row) -> QIcon:
        got = self.win.model.icons.get(row.id)
        if got is not None:
            return got
        try:
            return QIcon(thumbs.make_thumbnail(row, config.THUMB_DIR, 256))
        except Exception:
            return self.win.model.blank

    def _item(self, parent, name, kind, why, row=None) -> QTreeWidgetItem:
        it = QTreeWidgetItem(parent if parent is not None else self.tree, [name, kind, why])
        if row is not None:
            it.setIcon(0, self._icon(row))
            it.setToolTip(0, row.primary_path)
        it.setToolTip(2, why)
        return it

    def _add_group(self, g):
        it = self._item(None, "", "", "")
        it.setFlags(Qt.ItemIsEnabled)
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        self._heads.append((g, it))
        for v in g.variations:
            c = self._item(it, v.row.name, v.row.subtype, "You selected this", v.row)
            c.setCheckState(0, Qt.Checked)
            self._ticks.append((g, v, c))
        self._fill_head(g, it)
        # the item was worked out from the files; another version can be picked instead
        have = g.bases + g.other
        choices = (have if g.sides or g.other else g.bases[:1]) + [o for o in g.options if o.id not in {b.id for b in have}]
        if (len(g.bases) <= 1 or g.sides) and g.status != "missing" and (g.options or g.sides or g.other):
            box = QComboBox()
            if not g.bases:
                box.addItem("Choose the item...", None)
            if g.sides:
                box.addItem("Both sides", tuple(g.bases))
            for r in choices:
                box.addItem(r.name, r)
                box.setItemData(box.count() - 1, r.primary_path, Qt.ToolTipRole)
            box.setMaximumWidth(250)
            box.setToolTip("Items from your library this could go on")
            box.currentIndexChanged.connect(lambda _i, g=g, it=it, box=box: self._pick(g, it, box.currentData()))
            self.tree.setItemWidget(it, 2, box)

    def _fill_head(self, g, it):
        if g.status == "missing":
            name = g.bases[0].name if g.bases else next((e["name"] for e in self._to_get(g)), "Unknown item")
            kind, why, col = "Not installed: held back", g.why or "The item these belong to is not in your library", RED
        elif g.status == "unknown":
            name = next((e["name"] for e in self._to_get(g)), "Item not recognised")
            kind = "Only used if selected in DAZ"
            why = "This is made for it, but it is not in your library" if name != "Item not recognised" else \
                "Made for: " + ", ".join(g.hints) if g.hints else ""
            col = AMBER
        else:
            name = " + ".join(b.name for b in g.bases)
            kind = "Base item: you selected it" if g.chosen else (
                "Base figure: added if not in the scene" if g.figure else "Base item: added if not in the scene")
            why, col = g.why, GREEN
        it.setText(0, name)
        it.setText(1, kind)
        it.setText(2, why)
        it.setToolTip(2, why)
        it.setForeground(1, _brush(col))
        if g.bases:
            it.setIcon(0, self._icon(g.bases[0]))
            it.setToolTip(0, "\n".join(b.primary_path for b in g.bases))
        else:
            it.setIcon(0, QIcon())
        for gg, _v, c in self._ticks:
            if gg is g:
                on = g.status != "missing"
                c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if on else Qt.NoItemFlags)
                c.setCheckState(0, c.checkState(0) if on else Qt.Unchecked)

    def _pick(self, g, it, row):
        if row is None:
            bases.set_base(self.finder, g, [])
            g.status = "unknown"
        else:
            both = isinstance(row, tuple)
            bases.set_base(self.finder, g, row if both else [row], both)
            g.why = "You chose both sides" if both else "You chose this item"
            bases.incomplete(self.finder, g, self.resolver)
        self._fill_head(g, it)
        self._update()

    # ------------------------------------------------------------ result
    def chosen(self):
        """([(group, its ticked variations)], ticked items that need no base)."""
        out = []
        for g, _it in self._heads:
            vs = [v for gg, v, c in self._ticks if gg is g and c.checkState(0) == Qt.Checked]
            # an item you selected yourself goes even without styles
            if g.status != "missing" and (vs or g.chosen):
                out.append((g, vs))
        return out, [r for g, r, c in self._ticks if g is None and c.checkState(0) == Qt.Checked]

    def want_copies(self) -> bool:
        return self.copies.isChecked() and not self.copies.isHidden()

    def _update(self):
        groups, plain = self.chosen()
        self.copies.setVisible(any(not g.figure and g.bases and bases.alternatives(vs) for g, vs in groups))
        self.need.setText(self._missing_html())
        self.need.setVisible(bool(self.need.text()))
        n = len(plain) + sum(len(vs) + len(g.bases) for g, vs in groups)
        self.b_send.setText("Send %d item%s to DAZ Studio" % (n, "" if n == 1 else "s") if n else "Nothing to send")
        self.b_send.setEnabled(n > 0)

    def _to_get(self, g) -> list[dict]:
        """The products this group waits for, see missing.to_get()."""
        if id(g) not in self._wanted:
            row = g.bases[0] if g.bases else g.variations[0].row if g.variations else None
            groups = g.products[:3] if g.status == "missing" else [None] if g.status == "unknown" and not g.options else []
            self._wanted[id(g)] = [e for e in (missing.to_get(self.win.index, row.id, p) for p in groups) if e] if row else []
        return self._wanted[id(g)]

    def _missing_html(self) -> str:
        parts, seen = [], set()
        st = missing.stores(self.win.settings)
        for g in self.groups:
            if g.status not in ("missing", "unknown"):
                continue
            for e in self._to_get(g):
                if (e["name"], e["vendor"]) in seen:
                    continue
                seen.add((e["name"], e["vendor"]))
                links = " \u00b7 ".join('<a href="%s">%s</a>' % (html.escape(url), html.escape(label)) for label, url in
                                        [(label, missing.search_url(site, e["name"], e["vendor"])) for label, site in st[:5]])
                parts.append("<b>%s</b>%s is not installed%s. %s%s" % (
                    html.escape(e["name"]), " by " + html.escape(e["vendor"]) if e["vendor"] else "",
                    ", so its materials are held back" if g.status == "missing" else "",
                    '<a href="%s"><b>Open the product page</b></a>' % html.escape(e["page"]) if e["page"] else "",
                    ("%s: " % (" \u00b7 Or look for it" if e["page"] else "Look for it") + links) if links else ""))
        return "<br>".join(parts[:6])


def _brush(color: str):
    from PySide6.QtGui import QBrush, QColor
    return QBrush(QColor(color))


def confirm(win, rows, resolver) -> tuple | None:
    """Works out what ``rows`` need. Returns (groups with variations, plain rows, copies), or
    None when the user cancelled. No window when nothing needs a base item, or when the user
    switched it off and every item was found."""
    groups, plain, finder = bases.plan_with_finder(win.index, rows, resolver, itempage.shown(win))
    if not groups:
        return [], plain, False
    if not win.settings.get("daz_transfer_window", True) and all(g.status == "ready" for g in groups):
        return [(g, list(g.variations)) for g in groups], plain, True
    dlg = TransferDialog(win, finder, groups, plain, resolver)
    if dlg.exec() != QDialog.Accepted:
        return None
    win.set_transfer_window(not dlg.skip.isChecked())
    chosen, plain = dlg.chosen()
    return chosen, plain, dlg.want_copies()
