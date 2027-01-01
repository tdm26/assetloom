"""The animations of the library as cards, and the process that puts a chosen one on its character."""
from __future__ import annotations

import json
import sys
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QMimeData, QObject, QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDrag, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QMenu, QPushButton, QVBoxLayout, QWidget)

from .animation_connection import blender_executable
from .. import animation_library as library, config
from types import SimpleNamespace

_PREFIX = b"ASSETLOOM_ANIMATION "
_ICONS = 400            # pictures kept in memory, next to those of the Local tab
_FIGURES = ("Genesis 9", "Genesis 8.1 Female", "Genesis 8.1 Male", "Genesis 8 Female", "Genesis 8 Male", "Genesis 8",
            "Genesis 3 Female", "Genesis 3 Male")
_WORN = (("Clothing", "Wardrobe"), ("Hair", "Hair"), ("Accessories", "Accessory"))
_THINGS = (("Props", "Prop"), ("Environments", "Environment"), ("Scenes", "Scene"), ("Sets of objects", "Scene Subset"))
_LENGTHS = (("Any length", None), ("Up to 2 seconds", "-2"), ("2 to 10 seconds", "2-10"), ("Over 10 seconds", "10-"))


class SceneMaker(QObject):
    """Blender in the background, once for each animation that is opened for the first time."""
    progress = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.process = None
        self._folder = None
        self._scene = self._error = ""
        self._stderr = b""
        self._ready = False
        self.note = ""
        self.action = ""        # the Action that was made for a character that goes on with another animation

    def start(self, configured, resources, job):
        self.stop()
        executable = blender_executable(configured, "")
        self._scene, self._error, self._stderr, self._ready = job["scene"], "", b"", False
        self.note = ""
        self._folder = TemporaryDirectory(prefix="assetloom-animation-", ignore_cleanup_errors=True)
        file = Path(self._folder.name, "job.json")
        file.write_text(json.dumps(job), "utf-8")
        process = self.process = QProcess(self)
        process.readyReadStandardOutput.connect(self._read)
        process.readyReadStandardError.connect(self._errors)
        process.errorOccurred.connect(self._process_error)
        process.finished.connect(self._finished)
        self._build = executable, ["--background", "--disable-autoexec", "--python",
                                   str(Path(resources) / "hosts/blender/animation_library.py"), "--", str(file)]
        if (library.has_design() and "design_dials" in job and not os.path.isfile(job["plain"]) and not os.path.isfile(job["stand"])
                and job["character"].lower().endswith(".duf")):
            self.progress.emit("Reading the Design model and its skin…")
            process.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
            args = ["--animation-design"] if getattr(sys, "frozen", False) else ["-m", "assetloom.animation_design"]
            process.start(sys.executable, [*args, str(file)])
        else:
            self._launch()

    def _launch(self):
        executable, args = self._build
        self._build = None
        self.process.start(executable, args)

    def running(self) -> bool:
        return self.process is not None

    def stop(self):
        process = self._forget()
        if process is not None and process.state() != QProcess.NotRunning:
            process.kill()
            process.waitForFinished(1500)

    def _forget(self):
        process, self.process = self.process, None
        if process is not None:
            for signal in (process.readyReadStandardOutput, process.readyReadStandardError, process.errorOccurred,
                           process.finished):
                signal.disconnect()
            process.deleteLater()
        if self._folder is not None:
            self._folder.cleanup()
            self._folder = None
        return process

    def _read(self):
        while self.process is not None and self.process.canReadLine():
            line = bytes(self.process.readLine())
            if not line.startswith(_PREFIX):
                continue
            try:
                said = json.loads(line[len(_PREFIX):])
            except ValueError:
                continue
            if said["kind"] == "progress":
                self.progress.emit(said["message"])
            elif said["kind"] == "error":
                self._error = said["message"]
            elif said["kind"] == "done":
                self._scene = said.get("scene", self._scene)
                self._ready, self.note, self.action = True, said["message"], said.get("action", "")

    def _errors(self):
        self._stderr = (self._stderr + bytes(self.process.readAllStandardError()))[-4096:]

    def _process_error(self, error):
        if error == QProcess.FailedToStart:
            text = self.process.errorString()
            self._forget()
            self.failed.emit(text)

    def _finished(self, code, _status):
        self._read()
        if self._build and code == 0:
            self._launch()
            return
        lines = self._stderr.decode("utf-8", "replace").strip().splitlines()
        self._forget()
        if self._ready and not self._error and os.path.isfile(self._scene):
            self.done.emit(self._scene)
        else:
            self.failed.emit(self._error or (lines[-1] if lines else f"Blender stopped (exit {code})."))


def _grid(window, mime=None):
    """The grid of the Local tab, without what belongs to that tab: its details, its keys and dragging.
    With ``mime`` a card can be dragged: what is dropped is the id of its item, in that format."""
    from .main_window import AssetModel, AssetView, CardDelegate, visible_rows

    class Model(AssetModel):
        ICON_CACHE = _ICONS

    class Grid(AssetView):
        def keyPressEvent(self, event):
            QListView.keyPressEvent(self, event)

        def startDrag(self, actions):
            index = self.currentIndex()
            row = index.data(Qt.UserRole) if index.isValid() else None
            if mime is None or row is None:
                return
            data = QMimeData()
            data.setData(mime, row.id.encode())
            drag = QDrag(self)
            drag.setMimeData(data)
            icon = index.data(Qt.DecorationRole)
            if isinstance(icon, QIcon):
                drag.setPixmap(icon.pixmap(96, 96))
            drag.exec(Qt.CopyAction)

        def resizeEvent(self, event):
            QListView.resizeEvent(self, event)
            self.fit_columns()
            looked.start()

    grid = Grid(window)
    model = Model(grid)
    model.library = window.index
    looked = QTimer(grid, singleShot=True, interval=30)

    def look():
        model.window = visible_rows(grid)
        grid.viewport().update()
    looked.timeout.connect(look)
    grid.verticalScrollBar().valueChanged.connect(lambda _value: look())
    grid.verticalScrollBar().rangeChanged.connect(lambda *_range: looked.start())
    grid.setModel(model)
    grid.setItemDelegate(CardDelegate(grid))
    grid.setMouseTracking(True)
    grid.setViewMode(QListView.IconMode)
    grid.setResizeMode(QListView.Adjust)
    grid.setMovement(QListView.Static)
    grid.setUniformItemSizes(True)
    grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    grid.setSpacing(2)
    grid.setSelectionMode(QAbstractItemView.SingleSelection)
    grid.setDragEnabled(mime is not None)
    grid.setLayoutMode(QListView.Batched)
    grid.setBatchSize(200)
    grid.setAccessibleName("Animations")
    return grid


class AnimationCards(QWidget):
    chosen = Signal(object)
    thing_chosen = Signal(object)       # a thing of the library, to put into the scene that is open
    back = Signal()                     # back to the scene, without a thing

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.adding = False     # the one that is opened comes into the scene that is there
        self._mode = ""         # "actor" or "wear": the cards are characters or clothes now, to choose from
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search your animations…")
        self.search.setAccessibleName("Search your animations")
        self.search.setClearButtonEnabled(True)
        self._typed = QTimer(self, singleShot=True, interval=220, timeout=self.refresh)
        self.search.textChanged.connect(lambda _text: self._typed.start())
        self.figure = QComboBox()
        self.figure.setAccessibleName("Made for")
        self.figure.addItem("Any character", None)
        for figure in _FIGURES:
            self.figure.addItem(figure, figure)
        self.length = QComboBox()
        self.length.setAccessibleName("Length")
        for label, span in _LENGTHS:
            self.length.addItem(label, span)
        for choice in (self.figure, self.length):
            choice.currentIndexChanged.connect(lambda _index: self.refresh())
        self.cast = QPushButton(clicked=lambda: self.back.emit() if self._mode == "thing" else self._show("actor"))
        self.thing_kind = QComboBox()
        self.thing_kind.setAccessibleName("Kind of thing")
        for label, subtype in _THINGS:
            self.thing_kind.addItem(label, subtype)
        self.thing_kind.currentIndexChanged.connect(lambda _index: self.refresh())
        self.plain = QPushButton("Plain character", clicked=lambda: self._play_by(None))
        self.plain.setToolTip("Each animation plays on the plain character it is made for.")
        self.own = QPushButton("Your models")
        self.own.setToolTip("The models of your own, as the Design tab knows them, play the animations that fit them: a female "
                            "model those for women, a male model those for men. The others play on the plain character.")
        self.own.setMenu(QMenu(self.own))
        self.own.menu().aboutToShow.connect(self._fill_models)
        self.wear = QPushButton(clicked=lambda: self._show("wear"))
        self.bare = QPushButton("Take all off", clicked=lambda: self._put_on([]))
        self.part = QComboBox()
        self.part.setAccessibleName("Kind")
        for label, subtype in _WORN:
            self.part.addItem(label, subtype)
        self.part.currentIndexChanged.connect(lambda _index: self.refresh())
        for widget in (self.cast, self.plain, self.own, self.wear, self.bare, self.part, self.thing_kind):
            bar.addWidget(widget)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.figure)
        bar.addWidget(self.length)
        box.addLayout(bar)
        self.grid = None
        self.count = QLabel("")
        self.count.setAlignment(Qt.AlignCenter)
        self.count.setStyleSheet("color: #aaa;")
        box.addWidget(self.count)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def actor(self):
        """The character that plays the animations, None for the plain one each is made for."""
        chosen = self.window.settings.get("animation_actor")
        row = self.window.index.get_many([chosen])[0] if chosen else None
        return row if row is not None and row.primary_path else None

    def actor_for(self, row):
        """Who plays this animation: the character you chose, else the model of your own that fits it (a female model for
        an animation for women), else None for the plain character."""
        actor = self.actor()
        if actor is not None or self.window.settings.get("animation_actor") == "plain":
            return actor
        path = library.model_for(self.window.settings, row)
        return SimpleNamespace(id="", name=os.path.splitext(os.path.basename(path))[0], primary_path=path) if path else None

    def _fill_models(self):
        """Your own models, and whether each plays the animations for women or those for men."""
        menu, settings = self.own.menu(), self.window.settings
        menu.clear()
        for path in library.models(settings):
            name, sex = os.path.splitext(os.path.basename(path))[0], library.model_sex(settings, path)
            family = library.model_about(path)[0]
            for wanted, label in (("female", "women"), ("male", "men")):
                action = menu.addAction(f"{name} plays the {family or 'DAZ'} animations for {label}")
                action.setCheckable(True)
                action.setChecked(sex == wanted)
                action.triggered.connect(lambda on, path=path, wanted=wanted: self._model_plays(path, wanted, on))
            menu.addSeparator()
        menu.addAction("Add a model of your own…", self._add_model)

    def _model_plays(self, path, sex, on):
        said = {key: value for key, value in (self.window.settings.get("animation_models") or {}).items() if value != path}
        if on:
            said[sex] = path
        self.window.settings["animation_models"] = said
        config.save(self.window.settings)
        self._play_by(None, "")

    def _add_model(self):
        path, _kind = QFileDialog.getOpenFileName(self, "A character you saved from DAZ Studio", "", "DAZ files (*.duf)")
        if not path:
            return
        path = os.path.normpath(path)
        known = [one for one in self.window.settings.get("models_known") or [] if one != path]
        self.window.settings["models_known"] = [path, *known[:7]]
        config.save(self.window.settings)
        self._play_by(None, "")

    def worn(self):
        """The clothes and hair that are put on whoever plays."""
        chosen = self.window.settings.get("animation_wears") or []
        return [row for row in self.window.index.get_many(chosen) if row.primary_path] if chosen else []

    def _put_on(self, rows):
        self.window.settings["animation_wears"] = [row.id for row in rows]
        self.refresh()

    def things(self, on, kind=""):
        """The cards are the things of the library now (a chair, a ball, a house), or the animations again.
        `kind`: the kind of thing they start with, as "Environment"."""
        index = self.thing_kind.findData(kind) if kind else -1
        if index >= 0 and index != self.thing_kind.currentIndex():
            self.thing_kind.blockSignals(True)          # the list is made new below, once
            self.thing_kind.setCurrentIndex(index)
            self.thing_kind.blockSignals(False)
        self._mode = "thing" if on else ""
        self._new_list()

    def _show(self, mode):
        self._mode = "" if self._mode else mode
        self._new_list()

    def _play_by(self, row, plain="plain"):
        """A character of the library plays everything; or, with no row, the plain characters do, or your own models
        where one fits (`plain` "")."""
        self.window.settings["animation_actor"] = row.id if row is not None else plain
        self._mode = ""
        self._new_list()

    def _new_list(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._typed.stop()
        self.refresh()

    def refresh(self):
        """Read again each time the cards come into view: the library can have changed meanwhile."""
        window = self.window
        if not self.isVisible() or getattr(window, "index", None) is None:
            return
        if self.grid is None:
            self.grid = _grid(window)
            self.grid.activated.connect(self._activated)
            self.layout().insertWidget(1, self.grid, 1)
        self.grid.setIconSize(window.view.iconSize() if window.view.iconSize().width() >= 96 else QSize(160, 160))
        self.grid.fit_columns()
        adult = window.adult_combo.currentData()
        actor = self.actor()
        worn = self.worn()
        mode = self._mode
        self.cast.setText("‹ Back to the scene" if mode == "thing" else "‹ Back to the animations" if mode else
                          "Played by: " + (actor.name if actor else "plain character" if window.settings.get("animation_actor") == "plain"
                                           or not library.models(window.settings) else "your models"))
        self.cast.setToolTip("" if mode else "Choose which character of your library plays the animations.")
        self.wear.setText("Wears: " + (worn[0].name if len(worn) == 1 else f"{len(worn)} items" if worn else "nothing"))
        self.wear.setToolTip("Choose clothes and hair for the character." + "".join(f"\n{row.name}" for row in worn))
        for widget, shown in ((self.plain, mode == "actor"), (self.own, mode == "actor"), (self.wear, not mode), (self.bare, mode == "wear" and bool(worn)),
                              (self.part, mode == "wear"), (self.length, not mode), (self.thing_kind, mode == "thing"),
                              (self.figure, mode != "thing")):
            widget.setVisible(shown)
        self.search.setPlaceholderText({"actor": "Search your characters…", "wear": "Search your clothes and hair…",
                                        "thing": "Search your props and places: chair, ball, car, house…"}.get(
            mode, "Search your animations…"))
        kind = {"actor": "Character", "wear": self.part.currentData(), "thing": self.thing_kind.currentData()}.get(mode, "Animation")
        rows = window.index.search(text=self.search.text().strip(), types=["daz"],
                                   subtype=kind, figure=None if mode == "thing" else self.figure.currentData(),
                                   length=None if mode else self.length.currentData(), adult=adult,
                                   sort="name", lazy=True, hide_copies=bool(window.settings.get("hide_copies", True)))
        model = self.grid.model()
        blurred = window.index.adult_ids() if adult == "blur" else set()
        same = getattr(rows, "ids", None) == getattr(model.rows, "ids", ()) and blurred == model.blur_ids
        if not same:
            model.blur_ids = blurred
            model.set_rows(rows)
        if mode == "thing":
            self.count.setText("%s item%s · double-click one to put it into the scene" % (f"{len(rows):,}", "" if len(rows) == 1 else "s")
                               if len(rows) else "Nothing of this kind fits the search. Try another kind next to the search box.")
            return
        if mode == "wear":
            self.count.setText("Double-click to put on or take off. " + (
                "Wears: " + ", ".join(row.name for row in worn) if worn else "The character wears nothing yet."))
            return
        if mode:
            self.count.setText("%s character%s · double-click the one that plays your animations"
                               % (f"{len(rows):,}", "" if len(rows) == 1 else "s"))
            return
        asked = self.search.text().strip() or self.figure.currentData() or self.length.currentData()
        self.count.setText("%s animation%s · double-click one to %s" % (f"{len(rows):,}", "" if len(rows) == 1 else "s",
                                                                      "bring another character with it into the scene" if self.adding else "play it")
                           if len(rows) else "No animation fits this search." if asked else
                           "No animations in your library yet. Add a folder with DAZ animations in the Local tab.")

    def _activated(self, index):
        row = index.data(Qt.UserRole)
        if row is None:
            return
        if self._mode == "thing":
            self.thing_chosen.emit(row)
        elif self._mode == "actor":
            self._play_by(row)
        elif self._mode:
            worn = self.worn()
            rest = [other for other in worn if other.id != row.id]
            self._put_on(rest if len(rest) < len(worn) else [*worn, row])
        else:
            self.chosen.emit(row)
