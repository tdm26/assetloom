"""The library next to the scene, to drag into it: animations (first those of the same set), clothes and hair for a
character, things and places for the scene, and more characters."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QVBoxLayout, QWidget

from .. import animation_library as library

from ..db import LazyRows
from .animation_cards import _grid
from .animation_viewport import ANIMATION_MIME


def order(index, row, text="", **search):
    """(ids, how many of the first are from the same set as ``row``): what is in its folder comes first, the animation
    itself too, since a character can go on with the same one."""
    rows = index.search(text=text, types=["daz"], subtype="Animation", sort="name", lazy=True, **search)
    first = []
    if row is not None:
        folder = row.dir
        for _wider in range(2):         # a set with a folder for each animation: the folder above
            near = set(index.search(text=text, types=["daz"], subtype="Animation", dir_prefix=folder, lazy=True, **search).ids)
            first = [ident for ident in rows.ids if ident in near]
            parent = folder.replace("\\", "/").rstrip("/").rpartition("/")[0]
            if len(first) > 1 or not parent or parent.lower().endswith(("/animations", "/people")):
                break
            folder = folder[:len(parent)]
    same = set(first)
    return first + [ident for ident in rows.ids if ident not in same], len(first)


# What the menu shows: (label, the kinds of the library, what one of them is to a scene, see animation_library.sort_of)
KINDS = (("Animations", ("Animation",), "animation"),
         ("Clothing", ("Wardrobe",), "wear"), ("Hair", ("Hair",), "wear"), ("Accessories", ("Accessory",), "wear"),
         ("Props", ("Prop",), "thing"), ("Environments", ("Environment",), "thing"), ("Scenes", ("Scene",), "thing"),
         ("Sets of objects", ("Scene Subset",), "thing"), ("Characters", ("Character",), "character"))
_HOW = {"animation": "Drag one onto a character, and that one goes on with it. Drag it anywhere else in the scene, or double-click it, and another character comes in with it.",
        "wear": "Drag one onto a character to put it on. Double-click puts it on the character you direct.",
        "thing": "Drag one into the scene, or double-click it. Then drag it by its ring to where it belongs.",
        "character": "Drag one into the scene, or double-click it: it comes in and plays the animation that is open."}


def everything(index, row, text="", figure=None, **search):
    """(ids, how many of the first are from the same set as ``row``, {id: what it is to a scene}) of all that can go
    into a scene: the animations first, then what a character wears, things and places, and characters. What is found
    under two kinds counts as the first of them."""
    ids, same = order(index, row, text, **search)
    sorts = dict.fromkeys(ids, "animation")
    for _label, kinds, sort in KINDS[1:]:
        for kind in kinds:
            found = index.search(text=text, types=["daz"], subtype=kind, sort="name", lazy=True,
                                 figure=figure if sort == "wear" else None, **search)
            for ident in found.ids:
                if ident not in sorts:
                    sorts[ident] = sort
                    ids.append(ident)
    return ids, same, sorts


class AnimationShelf(QWidget):
    chosen = Signal(object)             # double-clicked: into the scene with it

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.row = None                 # the animation that is open
        self.same = 0                   # so many of the first cards are from its set
        self.setMinimumWidth(170)
        self.setMaximumWidth(420)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 8, 0)
        box.setSpacing(6)
        self.sorts = {}                 # id of a card -> what it is to a scene, while everything is shown
        self.kind = QComboBox()
        self.kind.setAccessibleName("What to show next to the scene")
        self.kind.setToolTip("What of your library to show here: animations, clothes and hair for a character, "
                             "things and places for the scene, or more characters.")
        for number, (label, _kinds, _sort) in enumerate(KINDS):
            self.kind.addItem(label, number)
        self.kind.addItem("Everything", -1)
        self.kind.currentIndexChanged.connect(lambda _index: self.refresh())
        box.addWidget(self.kind)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setAccessibleName("Search the animations next to the scene")
        self.search.setClearButtonEnabled(True)
        self._typed = QTimer(self, singleShot=True, interval=220, timeout=self.refresh)
        self.search.textChanged.connect(lambda _text: self._typed.start())
        box.addWidget(self.search)
        self.grid = None
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: #aaa;")
        box.addWidget(self.note)

    def show_for(self, row):
        self.row = row
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        window = self.window
        if not self.isVisible() or getattr(window, "index", None) is None:
            return
        if self.grid is None:
            self.grid = _grid(window, ANIMATION_MIME)
            self.grid.setAccessibleName("Animations to drag into the scene")
            self.grid.activated.connect(lambda index: index.data(Qt.UserRole) is not None and self.chosen.emit(index.data(Qt.UserRole)))
            self.layout().insertWidget(2, self.grid, 1)
        self.grid.setIconSize(QSize(96, 96))
        self.grid.fit_columns()
        adult = window.adult_combo.currentData()
        text, which = self.search.text().strip(), self.kind.currentData()
        find = {"adult": adult, "hide_copies": bool(window.settings.get("hide_copies", True))}
        figure = (library.figure_of(self.row) or None) if self.row is not None else None
        self.sorts, sort = {}, "animation"
        if which == -1:
            ids, self.same, self.sorts = everything(window.index, self.row, text, figure=figure, **find)
            sort = ""
        elif which:
            _label, kinds, sort = KINDS[which]
            ids, self.same = list(window.index.search(text=text, types=["daz"], subtype=kinds[0], sort="name", lazy=True,
                                                      figure=figure if sort == "wear" else None, **find).ids), 0
        else:
            ids, self.same = order(window.index, self.row, text, **find)
        model = self.grid.model()
        blurred = window.index.adult_ids() if adult == "blur" else set()
        if ids != getattr(model.rows, "ids", None) or blurred != model.blur_ids:
            model.blur_ids = blurred
            model.set_rows(LazyRows(window.index, ids))
            self.grid.scrollToTop()
        rest = len(ids) - self.same
        if self.same:
            said = f"The first {self.same} {'is' if self.same == 1 else 'are'} from the same set as {self.row.name}, then {rest:,} more."
        elif sort == "animation":
            said = f"{len(ids):,} animation{'' if len(ids) == 1 else 's'}." if ids else "No animation fits."
        else:
            said = f"{len(ids):,} item{'' if len(ids) == 1 else 's'}." if ids else "Nothing of this kind fits."
        how = _HOW.get(sort, "Drag one into the scene or onto a character, or double-click it. Clothes and hair go onto "
                             "a character, things stand in the scene, and an animation or a character plays along.")
        self.note.setText(said + (" " + how if ids else ""))

    def sort_of(self, row):
        """What this card is to a scene, as the menu shows it: see animation_library.sort_of."""
        which = self.kind.currentData()
        if which == -1:
            return self.sorts.get(row.id) or library.sort_of(row)
        return KINDS[which][2] if which else library.sort_of(row) or "animation"
