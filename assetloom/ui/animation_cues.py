"""Cue list, timing controls and performance edit history."""
import math
from copy import deepcopy
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from ..animation_take import DIRECTIONS, GESTURES, HOLD_RAMP, MIN_RECOVERY_DURATION, PULLS


class CueEditor(QWidget):
    changed = Signal()
    seek_requested = Signal(float)
    repeat_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.take = None
        self.height = 1.0                       # of the character, in the units of its scene
        self.times = {}                         # cue id -> when it happens, once Blender has worked it out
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
        self.list.itemSelectionChanged.connect(self._repeat_state)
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
        self.size = QDoubleSpinBox(minimum=1.0, maximum=60.0, singleStep=1.0, decimals=1, suffix=" cm")
        self.size.setKeyboardTracking(False)
        self.size.setAccessibleName("Size")
        self.size.setToolTip("Measured for a person 1.70 m tall.")
        self.size.valueChanged.connect(self._resize)
        properties.addRow("Size", self.size)
        self.properties = properties
        layout.addLayout(properties)
        self.latch = QCheckBox("Keep the final adjustment")
        self.latch.setToolTip("Keep this offset after the gesture ends so it affects later motion.")
        self.latch.toggled.connect(self._latch_toggled)
        layout.addWidget(self.latch)

        self.fall = QCheckBox("Falls down")
        self.fall.setToolTip("The character can't catch itself. It goes to the ground, stays there for a moment and gets up again.")
        self.fall.toggled.connect(self._fall_toggled)
        layout.addWidget(self.fall)
        self.hop = QCheckBox("Jumps over it")
        self.hop.setToolTip("The character sees the rock and jumps over it in time, also when you drag it to another place.")
        self.hop.toggled.connect(self._hop_toggled)
        layout.addWidget(self.hop)
        self.carry = QCheckBox("Picks it up")
        self.carry.setToolTip("The character goes to the rock, bends down for it and carries it along in the right hand.")
        self.carry.toggled.connect(self._carry_toggled)
        layout.addWidget(self.carry)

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

        self.repeat = QPushButton("Repeat here")
        self.repeat.clicked.connect(self.repeat_requested.emit)
        layout.addWidget(self.repeat)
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
            self._selection, self.times = "", {}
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
        self._repeat_state()
        self.start.setEnabled(selected and cue.kind not in ("recovery", "rock", "extend", "ground"))
        self.duration.setEnabled(selected and cue.kind not in ("jump", "pace", "mood", "ground"))
        self.amount.setEnabled(selected and cue.kind not in ("hold", "clip", "recovery", "reaction", "extend", "ground", "go", "look", "wait")
                               and not (cue.kind == "meet" and cue.live["act"] != "push"))
        self.start.setToolTip("The pause is anchored to the stance found on the walking surface."
                              if cue and cue.kind == "recovery" else
                              "It happens when a foot reaches the rock. Drag the rock to change that."
                              if cue and cue.kind == "rock" else "")
        self.properties.setRowVisible(self.size, cue is not None and cue.kind == "rock")
        self.size.setEnabled(selected)
        kind = cue.kind if cue else ""
        self.properties.labelForField(self.duration).setText({"rock": "Pause after", "push": "Pause after", "go": "Waits there",
                                                              "meet": "Pause after" if cue and cue.live.get("act") == "push" else "Together for"}
                                                             .get(kind, "Duration"))
        self.properties.labelForField(self.amount).setText({"pace": "Speed", "jump": "Height"}.get(kind, "Strength"))
        self.latch.setVisible(cue is not None and cue.kind in PULLS)
        self.latch.setEnabled(selected)
        self.fall.setVisible(cue is not None and not cue.live.get("carry") and (cue.kind in ("rock", "push") or (cue.kind == "meet" and cue.live["act"] == "push")))
        self.fall.setEnabled(selected)
        self.hop.setVisible(cue is not None and cue.kind == "rock" and not cue.live.get("slick"))
        self.hop.setEnabled(selected)
        self.carry.setVisible(cue is not None and cue.kind == "rock" and not cue.live.get("slick"))
        self.carry.setEnabled(selected)
        for option in (self.upper_body, self.pause_source, self.keep_travel):
            option.setVisible(cue is not None and cue.reaction is not None)
            option.setEnabled(selected)
        if cue and cue.reaction is not None and cue.reaction.upper_body:
            self.keep_travel.setEnabled(False)

    def _repeat_state(self):
        if self._refreshing:
            return
        cues = self.selected() if self.take else []
        live = all(cue.kind in (*DIRECTIONS, "grab", "push") for cue in cues)
        source = all(cue.kind in GESTURES or cue.kind in ("hold", "stumble", "clip", "reaction") for cue in cues)
        available = bool(cues) and (live or source)
        self.repeat.setEnabled(self._editable and available)
        self.repeat.setToolTip("Replay the selection now, keeping the spacing between actions. Ctrl-click to group them."
                               if available else "Select live actions together or select source gestures and clips together.")

    def add(self, cue):
        self.add_many([cue])

    def add_many(self, cues, again=False):
        """`again`: they belong to what was added before, and Undo takes all of it back."""
        if not again:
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
        self._undo.append((deepcopy(self.take.cues), deepcopy(self.take.pose), deepcopy(self.take.holds)))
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
            for cue in sorted(self.take.cues, key=self._when):
                item = QListWidgetItem(self._label(cue))
                item.setData(Qt.UserRole, cue.id)
                item.setToolTip(cue.detail or "Double-click to jump to this cue.")
                item.setCheckState(Qt.Checked if cue.enabled else Qt.Unchecked)
                self.list.addItem(item)
                if cue.id == ident:
                    self.list.setCurrentItem(item)
        self._refreshing = False
        self._select(self.list.currentItem(), None)

    def _when(self, cue):
        when = self.times.get(cue.id, cue.start)
        return math.inf if when is None or (cue.kind in ("rock", "extend") and cue.id not in self.times) else when

    def _label(self, cue):
        when = self._when(cue)
        return f"{when:.2f} s    {cue.name}" if when < math.inf else f"–    {cue.name}" + \
            (" (nobody steps on it)" if cue.enabled and cue.kind == "rock" and cue.id in self.times else "")

    def set_times(self, times):
        """Blender's answer to when the cues happen. Fields that are being typed in stay as they are."""
        if times == self.times:
            return
        self.times = times
        cues = {cue.id: cue for cue in self.take.cues}
        self._refreshing = True
        for row in range(self.list.count()):
            item = self.list.item(row)
            if cue := cues.get(item.data(Qt.UserRole)):
                item.setText(self._label(cue))
        self._refreshing = False

    def begin_change(self):
        """Before a cue is changed from outside, so that Undo knows how it was."""
        self._remember()

    def end_change(self, ident):
        self._changed(ident)

    def _resize(self, value):
        cue = self._cue()
        if self._refreshing or cue is None or cue.kind != "rock":
            return
        size = value / 170.0 * self.height
        if abs(size - cue.live["size"]) > 1e-4 * self.height:
            self._remember()
            cue.live["size"] = size
            self._changed(cue.id)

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
            if cue.kind == "rock":
                self.size.blockSignals(True)
                self.size.setValue(cue.live["size"] / self.height * 170.0)
                self.size.blockSignals(False)
            self.latch.blockSignals(True)
            self.latch.setChecked(cue.latch)
            self.latch.blockSignals(False)
            self.fall.blockSignals(True)
            self.fall.setChecked(bool(cue.live.get("fall")))
            self.fall.blockSignals(False)
            self.hop.blockSignals(True)
            self.hop.setChecked(bool(cue.live.get("hop")))
            self.hop.blockSignals(False)
            self.carry.blockSignals(True)
            self.carry.setChecked(bool(cue.live.get("carry")))
            self.carry.blockSignals(False)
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
            when = self._when(cue)
            if when < math.inf:
                self.seek_requested.emit(when + HOLD_RAMP / 2.0 if cue.kind == "recovery" else when)

    def _latch_toggled(self, checked):
        cue = self._cue()
        if cue and cue.kind in PULLS and cue.latch != checked:
            self._remember()
            cue.latch = checked
            self._changed(cue.id)

    def _fall_toggled(self, checked):
        self._mark("fall", ("rock", "push", "meet"), checked)

    def _hop_toggled(self, checked):
        self._mark("hop", ("rock",), checked, "carry")

    def _carry_toggled(self, checked):
        """From the moment where playback is: only then it goes there."""
        cue = self._cue()
        if cue and cue.kind == "rock" and bool(cue.live.get("carry")) != checked:
            self._remember()
            cue.live = {**{k: v for k, v in cue.live.items() if k not in ("hop", "fall")}, "carry": True} if checked else {
                k: v for k, v in cue.live.items() if k != "carry"}
            if cue.name in ("Rock", "Picks up a rock"):
                cue.name = "Picks up a rock" if checked else "Rock"
            self._changed(cue.id)

    def _mark(self, name, kinds, checked, instead=""):
        """`instead`: what it can't be at the same time."""
        cue = self._cue()
        if cue and cue.kind in kinds and bool(cue.live.get(name)) != checked:
            self._remember()
            cue.live = {**{k: v for k, v in cue.live.items() if k != instead}, name: True} if checked else {
                k: v for k, v in cue.live.items() if k != name}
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
        if not cue or self._refreshing or not self._editable:
            return
        start = self.start.value() if self.start.isEnabled() else cue.start
        duration, amount = self.duration.value(), self.amount.value()
        current = tuple(round(value, 3) for value in (cue.start, cue.duration, cue.amount))
        if (round(start, 3), duration, amount) == current:
            return
        self._remember()
        if cue.points and duration != cue.duration:
            cue.points = [(time * duration / cue.duration, value) for time, value in cue.points]
        self.take.retime_pause(cue, duration)
        cue.start, cue.amount = start, amount
        self._changed(cue.id)

    def _remove(self):
        cue = self._cue()
        if cue:
            self._remember()
            self.take.cues.remove(cue)
            self._changed()

    def _history(self, source, destination):
        if source and self.take:
            destination.append((deepcopy(self.take.cues), deepcopy(self.take.pose), deepcopy(self.take.holds)))
            self.take.cues, self.take.pose, self.take.holds = source.pop()
            self._changed()
