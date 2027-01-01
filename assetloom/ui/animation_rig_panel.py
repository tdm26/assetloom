"""Advanced Rig Controls: a panel that floats in the animation view, with sliders for the whole body."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from .. import animation_rig as rig

WIDTH = 318
_SIDES = (("Left", "l"), ("Right", "r"), ("Both sides", "lr"))
_STYLE = """
#rigPanel { background: rgba(24, 27, 33, 235); border: 1px solid #3a4150; border-radius: 10px; }
#rigPanel QLabel { color: #d7dce5; background: transparent; }
#rigPanel QLabel#rigTitle { font-weight: 600; font-size: 14px; color: #ffffff; }
#rigPanel QLabel#rigState { color: #98a2b3; }
#rigPanel QToolButton { color: #c3cad6; background: transparent; border: none; padding: 4px 2px; border-radius: 6px; font-size: 12px; }
#rigPanel QToolButton:checked { color: #ffffff; background: #e8772e; }
#rigPanel QToolButton:hover:!checked { background: #2f3542; }
#rigPanel QPushButton { padding: 5px 8px; }
#rigPanel QPushButton#rigKeep { background: #e8772e; color: #ffffff; border: none; border-radius: 6px; font-weight: 600; }
#rigPanel QPushButton#rigKeep:disabled { background: #5a4a40; color: #a8a8a8; }
#rigPanel QScrollArea, #rigPanel QWidget#rigRows { background: transparent; border: none; }
#rigPanel QSlider::groove:horizontal { height: 5px; background: #3a4150; border-radius: 2px; }
#rigPanel QSlider::sub-page:horizontal { background: #e8772e; border-radius: 2px; }
#rigPanel QSlider::handle:horizontal { width: 13px; margin: -5px 0; border-radius: 6px; background: #f2f4f7; }
#rigPanel QSlider::handle:horizontal:disabled { background: #6b7280; }
"""


class RigPanel(QFrame):
    began = Signal()                    # a change starts: the moment to remember what was, for Undo
    edited = Signal(dict, bool)         # dial -> value; whether the change is finished
    keep = Signal()                     # Keyframe pose
    forget = Signal(int)                # remove a kept pose
    go = Signal(float)                  # show the moment of a kept pose
    bone_chosen = Signal(str)           # turn this bone with the mouse
    closed = Signal()

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName("rigPanel")
        self.setStyleSheet(_STYLE)
        self.setFixedWidth(WIDTH)
        self.setCursor(Qt.ArrowCursor)
        self.values, self.can, self.bones = {}, set(rig.idents()), []
        self._rows, self._held = {}, False
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("Advanced Rig Controls")
        title.setObjectName("rigTitle")
        close = QToolButton(text="✕", clicked=self._close)
        close.setToolTip("Hide the rig controls. What you set stays.")
        head.addWidget(title, 1)
        head.addWidget(close)
        box.addLayout(head)
        self.search = QLineEdit(placeholderText="Search bones and controls…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._build)
        box.addWidget(self.search)
        tabs = QHBoxLayout()
        tabs.setSpacing(2)
        self.tabs = {}
        for region in rig.REGIONS:
            button = QToolButton(text=region, checkable=True, autoExclusive=True)
            button.setMinimumWidth(44)
            button.clicked.connect(self._build)
            tabs.addWidget(button)
            self.tabs[region] = button
        self.tabs["Hands"].setChecked(True)
        box.addLayout(tabs)
        self.side = QComboBox()
        for text, data in _SIDES:
            self.side.addItem(text, data)
        self.side.currentIndexChanged.connect(self._build)
        box.addWidget(self.side)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        box.addWidget(self.area, 1)
        self.state = QLabel()
        self.state.setObjectName("rigState")
        self.state.setWordWrap(True)
        box.addWidget(self.state)
        foot = QHBoxLayout()
        self.reset = QPushButton("Reset controls", clicked=self._reset)
        self.reset.setToolTip("Back to what the animation does, for the sliders shown here.")
        self.keep_button = QPushButton("Keyframe pose", clicked=self.keep.emit)
        self.keep_button.setObjectName("rigKeep")
        self.keep_button.setToolTip("Keep this pose at this moment of the animation. Before it the character moves as it did,\n"
                                    "and goes over into the pose. Keep another pose later to change it again.")
        foot.addWidget(self.reset)
        foot.addWidget(self.keep_button)
        box.addLayout(foot)
        self.mirror = QPushButton("Mirror…")
        self.mirror.setToolTip("Copies what one side does to the other side, or swaps the two sides.")
        menu = QMenu(self.mirror)
        menu.addAction("Left side to the right, this tab", lambda: self._mirror("l", "r", False))
        menu.addAction("Right side to the left, this tab", lambda: self._mirror("r", "l", False))
        menu.addAction("Left side to the right, whole body", lambda: self._mirror("l", "r", True))
        menu.addAction("Right side to the left, whole body", lambda: self._mirror("r", "l", True))
        menu.addAction("Swap left and right, whole body", lambda: self._mirror("l", "r", True, True))
        self.mirror.setMenu(menu)
        box.addWidget(self.mirror)
        self.kept = QPushButton("Kept poses…")
        self.kept_menu = QMenu(self.kept)
        self.kept.setMenu(self.kept_menu)
        box.addWidget(self.kept)
        view.installEventFilter(self)
        self._build()
        self.hide()

    # where it floats
    def eventFilter(self, watched, event):
        if watched is self.view and event.type() in (QEvent.Resize, QEvent.Show):
            self.place()
        return False

    def place(self):
        height = max(220, min(self.view.height() - 24, 640))
        self.setFixedHeight(height)
        self.move(max(0, self.view.width() - WIDTH - 12), 12)
        self.raise_()

    def showEvent(self, event):
        self.place()
        super().showEvent(event)

    def _close(self):
        self.hide()
        self.closed.emit()

    def wheelEvent(self, event):        # never turns the view behind it
        event.accept()

    def mousePressEvent(self, event):
        event.accept()

    # what it shows
    def region(self):
        return next(name for name, button in self.tabs.items() if button.isChecked())

    def _sides(self):
        return self.side.currentData()

    def shown(self):
        """The dials of the rows that are shown: row key -> the dials it sets."""
        return {key: row[3] for key, row in self._rows.items()}

    def _build(self, *_):
        text = self.search.text().strip().lower()
        holder = QWidget()
        holder.setObjectName("rigRows")
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 12, 0)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 1)
        self._rows = {}
        line = 0
        sided = False
        if text:
            found = [(ident, [ident]) for ident in rig.idents()
                     if text in rig.label(ident).lower() or text in ident
                     or any(text in (name or "").lower() for name in self._names(ident))]
        else:
            found = []
            for dial, entry in rig.DIALS.items():
                if entry["region"] != self.region():
                    continue
                sided = sided or entry["sided"]
                found.append((dial, [dial + "." + side for side in self._sides()] if entry["sided"] else [dial]))
        for key, idents in found:
            entry = rig.DIALS[rig.split(idents[0])[0]]
            name = QLabel(rig.label(key) if text else entry["label"])
            name.setToolTip("Turns " + ", ".join(sorted({n or "a joint this rig does not have" for i in idents for n in self._names(i)}))
                            + ".\nDouble-click the name to set it back.")
            slider = QSlider(Qt.Horizontal)
            slider.setRange(round(entry["low"] * 100), round(entry["high"] * 100))
            slider.setPageStep(5)
            slider.setEnabled(all(ident in self.can for ident in idents))
            if not slider.isEnabled():
                name.setToolTip("This rig has no bones for this control.")
            value = QLabel()
            value.setMinimumWidth(38)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setToolTip(("How far this joint is turned, in degrees." if self._amount(idents, 0).endswith("°") else
                              "How far of its range: it turns several joints.") + "\nDouble-click to type a number.")
            value.installEventFilter(_Back(value, lambda key=key: self._type(key)))
            slider.sliderPressed.connect(self._press)
            slider.sliderReleased.connect(lambda key=key: self._release(key))
            slider.valueChanged.connect(lambda number, key=key: self._moved(key, number))
            name.installEventFilter(_Back(name, lambda key=key: self._back(key)))
            grid.addWidget(name, line, 0)
            grid.addWidget(slider, line, 1)
            grid.addWidget(value, line, 2)
            self._rows[key] = (slider, value, name, idents)
            line += 1
        if not text and self.region() == "Hands":
            poses = QGridLayout()
            poses.setSpacing(4)
            for index, pose in enumerate(rig.HANDS):
                button = QPushButton(pose, clicked=lambda _=False, pose=pose: self._hand(pose))
                button.setToolTip(f"Sets the fingers of the chosen hand: {pose.lower()}.")
                poses.addWidget(button, index // 3, index % 3)
            grid.addLayout(poses, line, 0, 1, 3)
            line += 1
        if text:
            for bone in [bone for bone in self.bones if text in bone.lower()][:12]:
                button = QPushButton(f"Turn {bone} with the mouse", clicked=lambda _=False, bone=bone: self.bone_chosen.emit(bone))
                button.setToolTip("Shows this bone in the picture. Drag it there to turn it.")
                grid.addWidget(button, line, 0, 1, 3)
                line += 1
            if not line:
                grid.addWidget(QLabel("Nothing found."), 0, 0, 1, 3)
                line = 1
        grid.setRowStretch(line, 1)
        self.side.setVisible(sided and not text)
        for region, button in self.tabs.items():
            button.setEnabled(not text)
        self.area.setWidget(holder)
        self._show()

    def _names(self, ident):
        return [rig.bone(self.bones, joint, side) for joint, side, motion, _ in rig.joints(ident) if motion != "t"]

    def _show(self):
        for slider, value, _, idents in self._rows.values():
            number = self.values.get(idents[0], 0.0)
            slider.blockSignals(True)
            slider.setValue(round(number * 100))
            slider.blockSignals(False)
            value.setText(self._amount(idents, round(number * 100)))

    def show_values(self, values, can=None, bones=None, state="", keys=(), ready=True):
        """`values`: dial -> value now. `can`: the dials this rig has. `keys`: the moments of the kept poses."""
        if can is not None and (can != self.can or bones != self.bones):
            self.can, self.bones = set(can), list(bones or ())
            self._build()
        if not self._held:
            self.values = dict(values)
            self._show()
        self.state.setText(state)
        self.area.setEnabled(ready)
        self.reset.setEnabled(ready)
        self.keep_button.setEnabled(ready)
        self.kept.setVisible(bool(keys))
        self.kept_menu.clear()
        for index, moment in enumerate(keys):
            self.kept_menu.addAction(f"Go to the pose at {moment:.2f} s", lambda moment=moment: self.go.emit(moment))
            self.kept_menu.addAction(f"Remove the pose at {moment:.2f} s", lambda index=index: self.forget.emit(index))

    # what you do with it
    def _press(self):
        self._held = True
        self.began.emit()

    @staticmethod
    def _amount(idents, number):
        """What a slider is set to, in words: degrees where it turns one joint, else percent of its range."""
        parts = rig.DIALS[rig.split(idents[0])[0]]["parts"]
        if len(parts) == 1 and parts[0][1] not in ("t", "own"):
            return f"{round(number * parts[0][2] / 100)}°"
        return f"{number}%"

    def _typed(self, key, number):
        """A number that was typed for a row: degrees or percent, as the row shows it. It stays inside the slider."""
        slider, _, _, idents = self._rows[key]
        parts = rig.DIALS[rig.split(idents[0])[0]]["parts"]
        scale = parts[0][2] if self._amount(idents, 0).endswith("°") else 100.0
        wanted = min(slider.maximum(), max(slider.minimum(), round(100.0 * number / scale))) / 100
        self._set({ident: wanted for ident in idents})

    def _type(self, key):
        slider, value, name, idents = self._rows[key]
        if not slider.isEnabled():
            return
        degrees = self._amount(idents, 0).endswith("°")
        scale = rig.DIALS[rig.split(idents[0])[0]]["parts"][0][2] if degrees else 100.0
        low, high = sorted((slider.minimum() * scale / 100, slider.maximum() * scale / 100))
        number, fine = QInputDialog.getDouble(self, name.text(), "Degrees:" if degrees else "Percent:",
                                              slider.value() * scale / 100, low, high, 0)
        if fine:
            self._typed(key, number)

    def _moved(self, key, number):
        slider, value, _, idents = self._rows[key]
        value.setText(self._amount(idents, number))
        if not self._held:              # a click beside the handle, or the keyboard
            self.began.emit()
        for ident in idents:
            self.values[ident] = number / 100
        self.edited.emit({ident: number / 100 for ident in idents}, not self._held)

    def _release(self, key):
        self._held = False
        slider, _, _, idents = self._rows[key]
        self.edited.emit({ident: slider.value() / 100 for ident in idents}, True)

    def _set(self, change):
        self.began.emit()
        self.values.update(change)
        self._show()
        self.edited.emit(change, True)

    def _back(self, key):
        if self._rows[key][0].isEnabled():
            self._set({ident: 0.0 for ident in self._rows[key][3]})

    def _reset(self):
        self._set({ident: 0.0 for row in self._rows.values() for ident in row[3] if ident in self.can})

    _TURNS = ("body.twist", "body.lean", "face.turn", "face.tilt", "face.eyes_side")     # these go the other way in a mirror

    def _mirror(self, source, target, whole, swap=False):
        """What one side is set to goes to the other side; with `swap` the other side's goes back, and the body's own
        turns to a side change their way."""
        change = {}
        for dial, entry in rig.DIALS.items():
            if not entry["sided"] or not (whole or entry["region"] == self.region()):
                continue
            a, b = f"{dial}.{source}", f"{dial}.{target}"
            way = -1.0 if any(part[1] == "twist" for part in entry["parts"]) else 1.0      # a twist turns the same way on both sides
            change[b] = way * self.values.get(a, 0.0)
            if swap:
                change[a] = way * self.values.get(b, 0.0)
        if swap:
            change.update({dial: -self.values.get(dial, 0.0) for dial in self._TURNS})
        change = {ident: value for ident, value in change.items() if ident in self.can and abs(value - self.values.get(ident, 0.0)) > 1e-9}
        if change:
            self._set(change)

    def _hand(self, pose):
        change = {}
        for side in self._sides():
            for dial in (d for d, entry in rig.DIALS.items() if entry["region"] == "Hands" and d not in ("hands.wrist", "hands.own")):
                change[f"{dial}.{side}"] = rig.HANDS[pose].get(dial, 0.0)
        self._set({ident: value for ident, value in change.items() if ident in self.can})


class _Back(QWidget):
    """A double click on a name sets its control back."""

    def __init__(self, label, action):
        super().__init__(label)
        self.action = action
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonDblClick:
            self.action()
            return True
        return False
