"""Cue list, timing controls and performance edit history."""
from copy import deepcopy
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from ..animation_take import GESTURES, HOLD_RAMP, MIN_RECOVERY_DURATION


class CueEditor(QWidget):
    changed = Signal()
    seek_requested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.take = None
        self._selection = ""
        self._undo, self._redo = [], []
        self._refreshing = False
        self._editable = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)

        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setAccessibleName("Performance cues")
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.currentItemChanged.connect(self._select)
        self.list.itemChanged.connect(self._toggled)
        self.list.itemDoubleClicked.connect(self._jump_to)
        layout.addWidget(self.list, 1)

        properties = QFormLayout()
        self.start = self._number(0.0, 86400.0, " s")
        self.duration = self._number(0.001, 86400.0, " s")
        self.amount = self._number(0.0, 2.0, "×")
        for name, field in (("At", self.start), ("Duration", self.duration), ("Strength", self.amount)):
            field.setAccessibleName(name)
            properties.addRow(name, field)
            field.editingFinished.connect(self._edit)
        layout.addLayout(properties)
        self.latch = QCheckBox("Keep the final adjustment")
        self.latch.setToolTip("Keep this offset after the gesture ends so it affects later motion.")
        self.latch.toggled.connect(self._latch_toggled)
        layout.addWidget(self.latch)

        self.upper_body = QCheckBox("Upper body only")
        self.upper_body.setToolTip("Layer the clip onto the torso, head, and arms while the legs keep their motion.")
        self.upper_body.toggled.connect(self._reaction_options)
        layout.addWidget(self.upper_body)
        self.pause_source = QCheckBox("Pause underlying motion")
        self.pause_source.setToolTip("Let the character react before resuming the original motion or continuation.")
        self.pause_source.toggled.connect(self._reaction_options)
        layout.addWidget(self.pause_source)
        self.keep_travel = QCheckBox("Keep reaction travel")
        self.keep_travel.setToolTip("Resume the underlying motion from the ground position reached by this reaction.")
        self.keep_travel.toggled.connect(self._reaction_options)
        layout.addWidget(self.keep_travel)

        history = QHBoxLayout()
        self.undo = QPushButton("Undo", clicked=lambda: self._history(self._undo, self._redo))
        self.redo = QPushButton("Redo", clicked=lambda: self._history(self._redo, self._undo))
        self.remove = QPushButton("Remove", clicked=self._remove)
        for button in (self.undo, self.redo, self.remove):
            history.addWidget(button)
        layout.addLayout(history)

    @staticmethod
    def _number(minimum, maximum, suffix):
        field = QDoubleSpinBox(minimum=minimum, maximum=maximum, singleStep=0.1, suffix=suffix)
        field.setKeyboardTracking(False)
        field.setDecimals(3)
        return field

    def use_take(self, take):
        if take is not self.take:
            self.take = take
            self._selection = ""
            self._undo.clear()
            self._redo.clear()
            self._reload()

    def set_editable(self, enabled):
        self._editable = enabled
        cue = self._cue()
        selected = enabled and cue is not None
        self.list.setEnabled(enabled)
        self.undo.setEnabled(enabled and bool(self._undo))
        self.redo.setEnabled(enabled and bool(self._redo))
        self.remove.setEnabled(selected)
        self.start.setEnabled(selected and cue.kind != "recovery")
        self.duration.setEnabled(selected)
        self.amount.setEnabled(selected and cue.kind not in ("hold", "clip", "recovery", "reaction"))
        self.start.setToolTip("The pause is anchored to the stance found on the walking surface."
                              if cue and cue.kind == "recovery" else "")
        self.latch.setVisible(cue is not None and cue.kind in GESTURES)
        self.latch.setEnabled(selected)
        for option in (self.upper_body, self.pause_source, self.keep_travel):
            option.setVisible(cue is not None and cue.reaction is not None)
            option.setEnabled(selected)
        if cue and cue.reaction is not None and cue.reaction.upper_body:
            self.keep_travel.setEnabled(False)

    def add(self, cue):
        self.add_many([cue])

    def add_many(self, cues):
        self._remember()
        self.take.cues.extend(cues)
        self._changed(cues[0].id)

    def selected(self):
        ids = {item.data(Qt.UserRole) for item in self.list.selectedItems()}
        return sorted((item for item in self.take.cues if item.id in ids), key=lambda item: item.start)

    def _cue(self, ident=None):
        if self.take is None:
            return None
        ident = self._selection if ident is None else ident
        return next((cue for cue in self.take.cues if cue.id == ident), None)

    def _remember(self):
        self._undo.append(deepcopy(self.take.cues))
        del self._undo[:-40]
        self._redo.clear()

    def _changed(self, ident=""):
        self._reload(ident)
        self.changed.emit()

    def _reload(self, ident=""):
        self._refreshing = True
        ident = ident or self._selection
        self.list.clear()
        if self.take:
            for cue in sorted(self.take.cues, key=lambda item: item.start):
                item = QListWidgetItem(f"{cue.start:.2f} s    {cue.name}")
                item.setData(Qt.UserRole, cue.id)
                item.setToolTip(cue.detail or "Double-click to jump to this cue.")
                item.setCheckState(Qt.Checked if cue.enabled else Qt.Unchecked)
                self.list.addItem(item)
                if cue.id == ident:
                    self.list.setCurrentItem(item)
        self._refreshing = False
        self._select(self.list.currentItem(), None)

    def _select(self, item, _previous):
        if self._refreshing:
            return
        self._selection = item.data(Qt.UserRole) if item else ""
        cue = self._cue()
        if cue:
            self.start.setValue(cue.start)
            self.duration.setMinimum(MIN_RECOVERY_DURATION if cue.kind == "recovery" else 0.001)
            self.duration.setValue(cue.duration)
            self.amount.setValue(cue.amount)
            self.latch.blockSignals(True)
            self.latch.setChecked(cue.latch)
            self.latch.blockSignals(False)
            if cue.reaction is not None:
                options = ((self.upper_body, cue.reaction.upper_body), (self.pause_source, cue.reaction.pause_source),
                           (self.keep_travel, cue.reaction.keep_travel))
                for field, value in options:
                    field.blockSignals(True)
                    field.setChecked(value)
                    field.blockSignals(False)
        self.set_editable(self._editable)

    def _toggled(self, item):
        if self._refreshing:
            return
        cue = self._cue(item.data(Qt.UserRole))
        enabled = item.checkState() == Qt.Checked
        if cue and cue.enabled != enabled:
            self._remember()
            cue.enabled = enabled
            self._changed(cue.id)

    def _jump_to(self, item):
        cue = self._cue(item.data(Qt.UserRole))
        if cue:
            self.seek_requested.emit(cue.start + HOLD_RAMP / 2.0 if cue.kind == "recovery" else cue.start)

    def _latch_toggled(self, checked):
        cue = self._cue()
        if cue and cue.kind in GESTURES and cue.latch != checked:
            self._remember()
            cue.latch = checked
            self._changed(cue.id)

    def _reaction_options(self):
        cue = self._cue()
        if self._refreshing or cue is None or cue.reaction is None:
            return
        upper = self.upper_body.isChecked()
        pause = self.pause_source.isChecked() and not (upper and not cue.reaction.upper_body)
        options = replace(cue.reaction, pause_source=pause, keep_travel=self.keep_travel.isChecked(), upper_body=upper)
        if options != cue.reaction:
            self._remember()
            cue.reaction = options
            self._changed(cue.id)

    def _edit(self):
        cue = self._cue()
        if not cue or self._refreshing or not self.duration.isEnabled():
            return
        start = self.start.value() if self.start.isEnabled() else cue.start
        duration, amount = self.duration.value(), self.amount.value()
        current = tuple(round(value, 3) for value in (cue.start, cue.duration, cue.amount))
        if (round(start, 3), duration, amount) == current:
            return
        self._remember()
        if cue.points and duration != cue.duration:
            cue.points = [(time * duration / cue.duration, value) for time, value in cue.points]
        cue.start, cue.duration, cue.amount = start, duration, amount
        self._changed(cue.id)

    def _remove(self):
        cue = self._cue()
        if cue:
            self._remember()
            self.take.cues.remove(cue)
            self._changed()

    def _history(self, source, destination):
        if source and self.take:
            destination.append(deepcopy(self.take.cues))
            self.take.cues = source.pop()
            self._changed()
