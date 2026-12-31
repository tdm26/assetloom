"""The animations of the library next to the scene: first those of the same set, to drag into the scene."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QLineEdit, QVBoxLayout, QWidget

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
        self.title = QLabel("Animations")
        self.title.setStyleSheet("font-weight: 600;")
        box.addWidget(self.title)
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
        ids, self.same = order(window.index, self.row, self.search.text().strip(), adult=adult,
                               hide_copies=bool(window.settings.get("hide_copies", True)))
        model = self.grid.model()
        blurred = window.index.adult_ids() if adult == "blur" else set()
        if ids != getattr(model.rows, "ids", None) or blurred != model.blur_ids:
            model.blur_ids = blurred
            model.set_rows(LazyRows(window.index, ids))
            self.grid.scrollToTop()
        rest = len(ids) - self.same
        if self.same:
            said = f"The first {self.same} {'is' if self.same == 1 else 'are'} from the same set as {self.row.name}, then {rest:,} more."
        else:
            said = f"{len(ids):,} animation{'' if len(ids) == 1 else 's'}." if ids else "No animation fits."
        self.note.setText(said + (" Drag one onto a character, and that one goes on with it. Drag it anywhere else in the scene, or double-click it, and another character comes in with it." if ids else ""))
