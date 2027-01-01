"""Playback, direct manipulation and editable performance cues."""
from __future__ import annotations

from copy import deepcopy
import math
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from PySide6.QtCore import QFileSystemWatcher, QProcess, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSlider, QSplitter, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from types import SimpleNamespace

from .. import animation_library as library
from .. import animation_places as places
from .. import animation_take as motion
from .. import animation_sentences, animation_words
from .animation_cards import AnimationCards, SceneMaker
from .animation_connection import BlenderSession, blender_executable
from .. import animation_rig
from .animation_cues import CueEditor
from .animation_rig_panel import RigPanel
from .animation_scene_use import NearbyBar, SceneUse, on_stairs
from .animation_shelf import AnimationShelf
from .animation_suggest import SuggestBox
from .animation_viewport import AnimationViewport


_FILE_FILTER = "AssetLoom takes (*.altake)"
_READ_AT_ONCE = 1500        # frames; the motion of a longer scene is read when something first happens to the character
_SLICK = 0.30
_ROOM = 3.0                 # seconds that should be left after something happens
_TOGETHER = {act: (name, seconds) for act, name, seconds, _ in animation_words.TOGETHER}
_ROCK = 0.07                # of the character's height
_PUSH = 6.0                 # metres a second for a drag as long as the character is tall
_DOING = {"catching": "Catching the fall", "gathering": "Finding balance", "looking": "Looking what happened",
          "going on": "Going on", "falling": "Falling and getting up",
          "jumping": "Jumping", "stopping": "Coming to a stop", "waiting": "Waiting", "walking": "Walking there"}


_FITTING = object()          # who plays a card: the one that fits by itself
_NO_NAME = frozenset("the and for with her his its their that this from into onto one two new old set prop props".split())


def _name_words(name):
    """The words a thing can be called by: those of its name, also short ones like mug, cup or key."""
    return [word for word in re.findall(r"[a-z]{3,}", name.casefold()) if word not in _NO_NAME]


def _called(name, words):
    """Whether one of the written words names this thing: a word of its name, or the end of one ("phone" for a
    Smartphone, "light" for a Flashlight)."""
    return any(part == word or (len(word) >= 4 and part.endswith(word)) for part in _name_words(name) for word in words)


class AnimationPage(SceneUse, QWidget):
    def __init__(self, window, resources):
        super().__init__(window)
        self.window = window
        self.resources = resources
        self.session = BlenderSession(self)
        self.session.response.connect(self._received)
        self.session.failed.connect(self._failed)
        self.maker = SceneMaker(self)
        self.maker.progress.connect(self._making)
        self.maker.done.connect(self._made)
        self.maker.failed.connect(self._not_made)
        self.take = None
        self.take_path = ""
        self.source = ""
        self._card = ""             # the name of the animation that was opened from its card
        self._note = ""             # what could not be put on the character for it
        self._start_playing = False
        self._known = None          # rigs that were there before somebody came in
        self._thing_name = ""       # the thing of the library that is being put into the scene
        self._world_name = ""       # or the world that AssetLoom builds around the character
        self._row = None            # the card that is open, and the scene that was made of it
        self._row_scene = ""
        self._kept = None           # what was directed, for the model that takes over
        self._walks_on = False      # what is being added is a world: the feet follow its ground from the start
        self._seat_pick = None      # (the world, the way of directing before): the next click says which of its seats
        self._next_clip = None      # {"rig", "name", "action"}: an animation that a character goes on with, once the scene is open
        self._adding = False        # another character is being made for the scene that is open
        self._cast_end = 0.0        # when the last of the other characters is done
        self.source_watcher = QFileSystemWatcher(self)
        self.source_watcher.fileChanged.connect(self._source_changed)
        self.metadata = {}
        self.position = 0.0
        self.playing = False
        self.dirty = False
        self._pending_take = None
        self._request = None
        self._need_frame = False
        self._sent_time = self._displayed_time = 0.0
        self._source_updated = False
        self._selected = False
        self._job = ""
        self._contact_response = []
        self._waiting = None
        self._moves = {}             # file references only. A performance gets independent copies of the actual actions.
        self._recovery_preview = ""
        self._compare_take_time = 0.0
        self._draft = None
        self._rig_bones, self._rig_can = None, set()
        self._length = None         # of the performance, as Blender worked it out
        self._inside = 0.0          # the moment of the source motion that is shown
        self._take_news = True      # the take has changes that Blender has not seen
        self._take_sent = False     # and has not answered yet
        self._worn_name = None      # (what, on whom) is being put on a character of the scene
        self._sent_place = self._shown_place = None     # where the directed character starts: as asked, and as shown
        self._want_rock = self._slick = False
        self._want_meet = None      # {"act", "with", "name", "duration"}, until Blender says where
        self._want_scene = None     # a step of a script that uses the scene, until the character is shown where it begins
        self._here = {}             # where its hat and glasses are, and how it stands, as Blender said it last
        self._over = {}             # when each cue is over, as Blender said it last
        self._want_hold = None      # (thing, hand), until Blender says how the hand holds it
        self._plain = None          # [a picked-up thing, shown]: Blender sees its arm down before it finds another place for it
        self._then_lift = None      # the rest of "picks up the phone, then holds it to the ear", until it is in the hand
        self._want_lift = None      # (thing, "ear" or "mouth", only for a sip), until Blender says how the arm brings it there
        self._lift_sip = False
        self._hold_next = None      # the things that were there before one was dropped onto the character
        self._script = None         # what was written, while it is being worked out
        self._asked_back = ""       # a text with a mistyped word, that was shown with the word put right
        self._reading = False
        self._go_to = ""
        self._last_clock = 0.0
        self.timer = QTimer(self, interval=16)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self._build()
        self._update_controls()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 10)
        layout.setSpacing(10)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.library = QPushButton("‹ All animations", clicked=self.show_cards)
        self.add = QPushButton("Add a character…", clicked=self.add_character)
        self.add.setToolTip("Choose an animation. Another character comes into this scene with it, and all of them play together.")
        self.add_thing_button = QPushButton("Add a thing…", clicked=self.add_thing)
        self.add_thing_button.setToolTip("Put something of your library into this scene: a chair, a ball, a car, a house. "
                                         "Drag it by its ring to where it belongs.")
        self.world_button = QPushButton("World…")
        self.world_button.setToolTip("A world around the character, at its size: a street, a park, a room, a court, or an environment of your "
                                     "library. Switch each one on or off here at any time.")
        self.world_menu = QMenu(self.world_button)
        self.world_menu.aboutToShow.connect(self._fill_worlds)
        self.world_button.setMenu(self.world_menu)
        self.model_button = QPushButton("Model…")
        self.model_button.setToolTip("Switch who plays this animation, without going back to the cards: one of your own models "
                                     "or the plain character. What you directed stays.")
        self.model_menu = QMenu(self.model_button)
        self.model_menu.aboutToShow.connect(self._fill_models)
        self.model_button.setMenu(self.model_menu)
        self.skins_button = QPushButton("Textures")
        self.skins_button.setCheckable(True)
        self.skins_button.setToolTip("Show the characters with their skin, hair and clothes textures, as the Design tab does. "
                                     "Off, they have one colour, which is a little faster.")
        self.skins_button.clicked.connect(self._show_skins)
        self.shelf_button = QPushButton(clicked=self._toggle_shelf)
        self.shelf_button.setToolTip("The animations of your library next to the scene, to drag in. Those from the same set come first.")
        self.open = QPushButton("Open Blender scene…", clicked=self.open_scene)
        self.open_take = QPushButton("Open take…", clicked=self.open_performance)
        self.save = QToolButton()
        self.save.setText("Save take")
        self.save.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.save.setPopupMode(QToolButton.MenuButtonPopup)
        self.save.clicked.connect(self.save_performance)
        save_menu = QMenu(self.save)
        save_menu.addAction("Save take as…", lambda: self.save_performance(copy_as=True))
        self.save.setMenu(save_menu)
        self.export = QPushButton("Export Blender copy…", clicked=self.export_performance)
        self.reload = QPushButton("Reload source", clicked=self.reload_source)
        self.reload.setToolTip("Read the latest saved Blender scene and keep your current take.")
        self.cancel_job = QPushButton("Cancel", clicked=self._cancel_job)
        for button in (self.library, self.shelf_button, self.model_button, self.skins_button, self.add, self.add_thing_button, self.world_button, self.open, self.open_take, self.save, self.export, self.reload, self.cancel_job):
            toolbar.addWidget(button)
        toolbar.addStretch()
        self.rigs = QComboBox()
        self.rigs.setMinimumContentsLength(15)
        self.rigs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.rigs.setAccessibleName("Character")
        self.rigs.currentTextChanged.connect(self._change_rig)
        toolbar.addWidget(self.rigs)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.pages = QStackedWidget()
        self.cards = AnimationCards(self.window)
        self.cards.chosen.connect(self.open_card)
        self.cards.thing_chosen.connect(self._bring_thing)
        self.cards.back.connect(self.show_cards)
        self.pages.addWidget(self.cards)
        self.pages.addWidget(splitter)
        self.work = splitter
        layout.addWidget(self.pages, 1)
        stage = QWidget()
        stage_box = QVBoxLayout(stage)
        stage_box.setContentsMargins(0, 0, 0, 0)
        stage_box.setSpacing(8)
        self.shelf = AnimationShelf(self.window)
        self.shelf.chosen.connect(self._drop)
        splitter.addWidget(self.shelf)
        splitter.addWidget(stage)
        self.stage = QStackedWidget()
        self.viewport = AnimationViewport()
        self.viewport.cutaway = bool(self.window.settings.get("animation_cutaway", True))
        self.viewport.skins = bool(self.window.settings.get("animation_skins", False))
        self.viewport.gesture_started.connect(self._begin_gesture)
        self.viewport.gesture_moved.connect(self._move_gesture)
        self.viewport.gesture_ended.connect(self._end_gesture)
        self.viewport.toggle_play.connect(self.toggle_play)
        self.viewport.pointed.connect(self._point_at)
        self.viewport.carried.connect(self._carry)
        self.viewport.carry_ended.connect(self._refresh_frame)
        self.viewport.thing_moved.connect(self._move_thing)
        self.viewport.actor_chosen.connect(self._change_rig)
        self.viewport.animation_dropped.connect(
            lambda ident, on: [self._drop(row, on) for row in self.window.index.get_many([ident])])
        self.viewport.status.connect(self._status)
        self.empty = QLabel("Open a saved Blender scene with an animated character.")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(280)
        self.empty.setStyleSheet("padding: 30px; background-color: #252525; border-radius: 6px;")
        self.stage.addWidget(self.empty)
        self.stage.addWidget(self.viewport)
        stage_box.addWidget(self.stage, 1)

        transport = QHBoxLayout()
        self.rewind = QPushButton("Start", clicked=lambda: self.seek(0.0))
        self.play = QPushButton("Play", clicked=self.toggle_play)
        self.play.setMinimumWidth(76)
        self.clock = QLabel("0.00 s")
        self.clock.setMinimumWidth(133)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setAccessibleName("Take playhead")
        self.scrub.valueChanged.connect(lambda tick: self.seek(tick / 1000.0))
        self.loop = QCheckBox("Loop")
        self.speed = QComboBox()
        self.speed.setAccessibleName("Playback speed")
        for label, rate in (("¼×", 0.25), ("½×", 0.5), ("1×", 1.0), ("1½×", 1.5), ("2×", 2.0)):
            self.speed.addItem(label, rate)
        self.speed.setCurrentIndex(2)
        self.detail = QComboBox()
        self.detail.setAccessibleName("Viewport detail")
        self.detail.addItem("Responsive mesh", True)
        self.detail.addItem("Full mesh", False)
        self.detail.setToolTip("Responsive mesh prioritizes the actor. Full mesh includes large sets and detailed clothes.")
        self.detail.currentIndexChanged.connect(self._change_detail)
        for widget in (self.rewind, self.play, self.clock):
            transport.addWidget(widget)
        transport.addWidget(self.scrub, 1)
        transport.addWidget(self.detail)
        transport.addWidget(self.speed)
        transport.addWidget(self.loop)
        stage_box.addLayout(transport)

        panel = QFrame()
        panel.setMinimumWidth(270)
        panel.setMaximumWidth(390)
        side = QVBoxLayout(panel)
        side.setContentsMargins(10, 0, 0, 0)
        side.setSpacing(9)
        splitter.addWidget(panel)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([230, 760, 305])
        side.addWidget(self._heading("Direct the character"))
        self.mode = QComboBox()
        self.mode.addItem("Grab like a doll", "grab")
        self.mode.addItem("Keep a hand here", "pin")
        self.mode.addItem("Push", "push")
        self.mode.addItem("Send it to a place", "go")
        self.mode.addItem("Let it look at a place", "look")
        self.mode.addItem("Move only a hand or foot", "reach")
        self.mode.addItem("Turn a body part", "rotate")
        self.mode.addItem("Move the character", "translate")
        self.mode.addItem("Move the whole character", "place")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        side.addWidget(self.mode)
        whole = QHBoxLayout()
        self.move_all = QPushButton("Move whole character", clicked=lambda: self.mode.setCurrentIndex(self.mode.findData("place")))
        self.move_all.setToolTip("Then click on the ground: the whole character stands there. Shift-click turns it to look that way.")
        self.still = QPushButton("Keep in place")
        self.still.setCheckable(True)
        self.still.setToolTip("On: the character stays where it is and walks or runs on the spot. Off: its animation carries it along.")
        self.still.toggled.connect(self._keep_in_place)
        whole.addWidget(self.move_all)
        whole.addWidget(self.still)
        self.physics = QPushButton("Physics")
        self.physics.setCheckable(True)
        self.physics.setToolTip("On: gravity pulls at the characters. One that you lift with Play with the doll hangs from your hand, "
                                "legs loose, and falls when you let go: from a little height it lands on its feet, from higher it "
                                "goes down and gets up again. Everything else works as before.")
        self.physics.toggled.connect(self._use_physics)
        side.addLayout(whole)
        side.addWidget(self.physics)
        cutting = QHBoxLayout()
        self.cut_from = QPushButton("Cut starts here", clicked=self._mark_cut)
        self.cut_from.setToolTip("Leaves a part of the animation out. Go to where that part begins and press this, "
                                 "then go to where it ends and press Cut ends here.")
        self.cut_to = QPushButton("Cut ends here", clicked=self._end_cut)
        self.cut_to.setToolTip("The part between the two moments does not play any more. It is kept: untick it below to bring it back.")
        cutting.addWidget(self.cut_from)
        cutting.addWidget(self.cut_to)
        side.addLayout(cutting)
        self.cuts = QListWidget()
        self.cuts.setMaximumHeight(84)
        self.cuts.setToolTip("The parts that are cut out. Untick one to let it play again. Select one and press Delete to remove the cut.")
        self.cuts.itemChanged.connect(self._cut_ticked)
        self.cuts.hide()
        self._cut_mark, self._say = None, ""
        QShortcut(QKeySequence(Qt.Key_Delete), self.cuts, self._remove_cut, context=Qt.WidgetShortcut)
        self.cut_remove = QPushButton("Remove this cut", clicked=self._remove_cut)
        self.cut_remove.hide()
        side.addWidget(self.cuts)
        side.addWidget(self.cut_remove)
        self.things = QComboBox()
        self.things.setToolTip("The things you put into the scene. Drag one by its ring in the picture to move it.")
        self.things.activated.connect(self._do_thing)
        self.things.hide()
        side.addWidget(self.things)
        self.rig_button = QPushButton("Advanced Rig Controls", checkable=True, clicked=self._toggle_rig)
        self.rig_button.setToolTip("Sliders for the whole body in the picture: face, body, arms, hands and every finger, legs and feet.\n"
                                   "They are added to what the animation does. Keyframe pose keeps a pose at a moment.")
        side.addWidget(self.rig_button)
        self.nearby = NearbyBar(self.viewport)
        self.nearby.chosen.connect(self._use_scene)
        self.rig_panel = RigPanel(self.viewport)
        self.rig_panel.began.connect(lambda: self.cue_editor._remember())
        self.rig_panel.edited.connect(self._set_dials)
        self.rig_panel.keep.connect(self._keep_pose)
        self.rig_panel.forget.connect(self._forget_pose)
        self.rig_panel.go.connect(self.seek)
        self.rig_panel.bone_chosen.connect(self._turn_bone)
        self.rig_panel.closed.connect(self._toggle_rig)
        self.rig_control = QPushButton("Choose a rig control…", clicked=self._pick_control)
        self.rig_control.setToolTip("Expose an individual Blender bone, including detail controls such as fingers.")
        side.addWidget(self.rig_control)
        self.help = QLabel("Drag a hand or foot handle. Drag the background to orbit.")
        self.help.setWordWrap(True)
        self.help.setStyleSheet("color: palette(midlight);")
        side.addWidget(self.help)

        flags = QHBoxLayout()
        self.handles = QCheckBox("Handles")
        self.handles.setChecked(True)
        self.handles.toggled.connect(self._show_handles)
        self.follow = QCheckBox("Follow")
        self.follow.setChecked(True)
        self.follow.toggled.connect(lambda enabled: setattr(self.viewport, "follow", enabled))
        self.frame = QPushButton("Frame", clicked=self._frame)
        for widget in (self.handles, self.follow, self.frame):
            flags.addWidget(widget)
        side.addLayout(flags)
        self.keep = QCheckBox("Keep gestures in take")
        self.keep.setChecked(True)
        side.addWidget(self.keep)
        self.original = QCheckBox("Compare source")
        self.original.toggled.connect(self._compare)
        side.addWidget(self.original)

        side.addSpacing(7)
        cues = QHBoxLayout()
        cues.addWidget(self._heading("Performance cues"), 1)
        self.ideas = QPushButton("Ideas…", clicked=self._show_ideas)
        self.ideas.setFocusPolicy(Qt.NoFocus)
        cues.addWidget(self.ideas)
        side.addLayout(cues)
        self.words = QLineEdit()
        self.words.setPlaceholderText("Write what happens…")
        self.words.setAccessibleName("Write what happens")
        self.words.setClearButtonEnabled(True)
        self.words.returnPressed.connect(self._act_out)
        self.act = QPushButton("Act it out", clicked=self._act_out)
        said = QHBoxLayout()
        said.addWidget(self.words, 1)
        said.addWidget(self.act)
        side.addLayout(said)
        self.suggest = SuggestBox(self.words, self, self._sentence_scene)
        self.suggest.chosen.connect(self._take_sentence)
        self.suggest.wanted.connect(lambda word: self._find_in_shelf("Animations", word))
        self.mood = QComboBox()
        self.mood.setAccessibleName("Mood")
        self.mood.addItem("Mood…", "")
        for mood in motion.MOODS:
            self.mood.addItem(mood.capitalize(), mood)
        self.mood.activated.connect(self._feel)
        self.gesture = QComboBox()
        self.gesture.setAccessibleName("Gesture")
        self.gesture.addItem("Gesture…", "")
        for gesture in motion.ACTS:
            self.gesture.addItem(gesture.capitalize(), gesture)
        self.gesture.insertSeparator(self.gesture.count())
        self.gesture.addItem("Save selected move…", "save_move")
        self.gesture.addItem("Use saved move…", "load_move")
        self.gesture.addItem("Forget a move…", "forget_move")
        self.gesture.insertSeparator(self.gesture.count())
        remembered = self.window.settings.get("animation_moves")
        if isinstance(remembered, dict):
            for label, path in remembered.items():
                if isinstance(label, str) and label and isinstance(path, str) and path.lower().endswith(".almove"):
                    self._register_move(path, label)
        self.gesture.activated.connect(self._gesture)
        chosen = QHBoxLayout()
        for box in (self.mood, self.gesture):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(9)
            chosen.addWidget(box, 1)
        side.addLayout(chosen)
        self.together = QComboBox()
        self.together.setAccessibleName("Do something together")
        self.together.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.together.addItem("Together…", None)
        self.together.activated.connect(self._do_together)
        self.rock = QPushButton("Drop a rock", clicked=lambda: self._drop_rock())
        self.slick = QPushButton("Slippery spot", clicked=lambda: self._drop_rock(slick=True))
        self.jump = QPushButton("Jump", clicked=lambda: self._tell("jump", 0.8, "Jump"))
        self.wait = QPushButton("Stop and wait", clicked=lambda: self._tell("wait", 1.5, "Stop and wait"))
        self.slower = QPushButton("Slower", clicked=lambda: self._change_pace(-0.2))
        self.faster = QPushButton("Faster", clicked=lambda: self._change_pace(0.2))
        self.further = QPushButton("Keep going +5 s", clicked=self._go_further)
        happen = QGridLayout()
        for place, button in enumerate((self.rock, self.slick, self.jump, self.wait, self.slower, self.faster)):
            happen.addWidget(button, place // 2, place % 2)
        self.ground = QPushButton("Use the ground", clicked=self._use_ground)
        happen.addWidget(self.further, 3, 0)
        happen.addWidget(self.ground, 3, 1)
        self.resume_now = QPushButton("Go on now", clicked=lambda: self._time_pause(False))
        self.wait_more = QPushButton("Wait +1 s", clicked=lambda: self._time_pause(True))
        self.resume_now.setToolTip("Let the character continue from the stance you see now.")
        self.wait_more.setToolTip("Give the character another second before moving on.")
        happen.addWidget(self.resume_now, 4, 0)
        happen.addWidget(self.wait_more, 4, 1)
        side.addLayout(happen)
        buttons = QHBoxLayout()
        self.stumble = QPushButton("Stumble && catch", clicked=self._stumble)
        self.hold = QPushButton("Hold motion", clicked=self._hold)
        buttons.addWidget(self.stumble)
        buttons.addWidget(self.hold)
        side.addLayout(buttons)
        clips = QHBoxLayout()
        self.clip = QComboBox()
        self.clip.setAccessibleName("Saved Blender motion clip")
        self.clip.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.clip.setMinimumContentsLength(12)
        self.clip.setToolTip("Use a compatible Action already saved in this Blender scene.")
        self.continue_clip = QPushButton("Continue", clicked=self._continue_clip)
        self.continue_clip.setToolTip("Switch to this clip and hold its last pose until the next clip.")
        self.react_clip = QPushButton("React now", clicked=self._react_clip)
        self.react_clip.setToolTip("Play this clip as a temporary reaction, then resume the underlying motion.")
        clips.addWidget(self.clip, 1)
        clips.addWidget(self.continue_clip)
        clips.addWidget(self.react_clip)
        side.addLayout(clips)
        self.contact = QPushButton("Cue on foot contact…", clicked=self._on_contact)
        pair = QHBoxLayout()
        self.together.setMinimumContentsLength(9)
        pair.addWidget(self.together, 1)
        pair.addWidget(self.contact, 1)
        side.addLayout(pair)
        self.cue_editor = CueEditor()
        self.cue_editor.changed.connect(self._changed)
        self.cue_editor.repeat_requested.connect(self._repeat_here)
        self.cue_editor.seek_requested.connect(self.seek)
        side.addWidget(self.cue_editor, 1)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

    @staticmethod
    def _heading(text):
        label = QLabel(text)
        font = label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() + 1)
        label.setFont(font)
        return label

    def _status(self, message):
        self.message.setText(message)

    def _update_controls(self):
        has_take = self.take is not None
        ready = self._selected and has_take and not self._job
        editable = ready and not self.original.isChecked()
        self.viewport.editable = editable
        if not editable:
            self._show_pause(None)
        choosing = self.pages.currentWidget() is self.cards
        for widget in (self.save, self.export, self.reload, self.rigs):
            widget.setVisible(not choosing)
        self.library.setVisible(not choosing or self.cards.adding)
        self.library.setText("‹ Back to the scene" if choosing else "‹ All animations")
        self.library.setToolTip("Leave the scene as it is." if choosing else "Go back to the cards of your animations.")
        self.library.setEnabled(not self._job)
        self.add.setVisible(not choosing and has_take)
        self.add_thing_button.setVisible(not choosing and has_take)
        self.add_thing_button.setEnabled(ready)
        self.world_button.setVisible(not choosing and has_take)
        self.world_button.setEnabled(ready)
        self.model_button.setVisible(not choosing and has_take and self._row is not None)
        self.model_button.setEnabled(ready and self._own_scene())
        self.model_button.setToolTip("Switch who plays this animation, without going back to the cards: one of your own models "
                                     "or the plain character. What you directed stays." if self._own_scene() else
                                     "The model can be switched while the animation is alone in its scene: before another "
                                     "character, a thing or a world is added.")
        self.skins_button.setVisible(not choosing and has_take)
        self.skins_button.setChecked(self.viewport.skins)
        shown = bool(self.window.settings.get("animation_shelf", True))
        self.shelf.setVisible(shown)
        self.shelf_button.setVisible(not choosing)
        self.shelf_button.setText("Hide side menu" if shown else "Show side menu")
        self.add.setEnabled(ready)
        self.play.setText("Pause" if self.playing else "Play")
        self.open.setEnabled(not self._job)
        self.open_take.setEnabled(not self._job)
        self.reload.setEnabled(bool(self.source) and not self._job)
        self.save.setEnabled(has_take and not self._job)
        self.export.setEnabled(editable)
        self.cancel_job.setVisible(bool(self._job) or self.maker.running())
        self.rigs.setEnabled(ready and self.rigs.count() > 1)
        for widget in (self.play, self.rewind, self.scrub, self.speed, self.detail, self.loop, self.original, self.frame):
            widget.setEnabled(ready)
        for widget in (self.mode, self.stumble, self.hold, self.keep):
            widget.setEnabled(editable)
        missing = self.metadata.get("missing", [])
        for widget, text in ((self.rock, "Put a rock in the way of the next step. Drag it to another place at any time."),
                             (self.slick, "Put a slippery spot in the way. Drag it to another place at any time."),
                             (self.jump, "The character jumps at this moment, also over a rock."),
                             (self.wait, "The character comes to a stop, stands for a while and goes on."),
                             (self.slower, "From this moment on the character is slower."),
                             (self.faster, "From this moment on the character is faster."),
                             (self.further, "The motion goes on after its end."),
                             (self.mood, "From this moment on the character moves like that. Strength in the list sets how much."),
                             (self.gesture, "Perform a gesture now. Save selected pulls or directions to reuse on another animation."),
                             (self.words, "For example: trips on a rock, looks around, then limps on\n"
                                          "It starts at this moment. One thing follows the other.\n"
                                          "Write a word, like ball, to see the sentences for it."),
                             (self.ideas, "Every sentence that Act it out knows, by kind."),
                             (self.act, "The character does what you wrote, from this moment on.")):
            widget.setEnabled(editable and not missing)
            widget.setToolTip(text if not missing else self._not_a_doll())
        others = has_take and bool(self.take.others)
        for widget in (self.cut_from, self.cut_to, self.cuts, self.cut_remove):
            widget.setEnabled(editable and not missing)
        self.together.setEnabled(editable and not missing and others)
        self.together.setToolTip(self._not_a_doll() if missing else
                                 "Shake hands, hug, high five or push another character. They walk up to each other." if others else
                                 "For two characters. Press Add a character… first.")
        self._show_ground(editable and not missing)
        self.rig_control.setEnabled(editable and bool(self.metadata.get("bones")))
        rig_shown = bool(self.window.settings.get("animation_rig_panel", False)) and has_take and not choosing
        self.rig_button.setChecked(rig_shown)
        self.rig_button.setEnabled(has_take)
        self.rig_panel.setVisible(rig_shown)
        self._show_rig()
        self.cue_editor.set_editable(editable)
        self.contact.setEnabled(editable and bool(self.metadata.get("props")))
        if ready and not self.metadata.get("props"):
            self.contact.setToolTip("Add a visible prop in Blender, save the scene, then reload the source.")
        else:
            self.contact.setToolTip("Search from this moment to the end of the source motion for the first foot near a prop.")
        self.clip.setEnabled(editable and self.clip.count() > 0)
        self.continue_clip.setEnabled(editable and self.clip.count() > 0)
        self.react_clip.setEnabled(editable and self.clip.count() > 0)

    def _not_a_doll(self):
        names = ", ".join(motion.role_label(role).lower() for role in self.metadata.get("missing", []))
        return f"AssetLoom does not know which bones of this character are: {names}."

    def _is_live(self):
        """Blender works out the whole performance, and the page only says which moment to show."""
        if self.take is None or self.original.isChecked() or self.metadata.get("missing", True):
            return False
        return (self.take.is_live or self.take.place or bool(self.take.things) or any(other.cues or other.place or other.left_out() for other in self.take.others) or self._want_rock or self._want_meet or (self._draft is not None and self._draft["kind"] in ("grab", "pin"))
                or self.take.last - self.take.first <= _READ_AT_ONCE)

    def unsaved(self) -> bool:
        """Changes, or work in Blender: AssetLoom doesn't restart by itself then."""
        return bool(self.dirty or self._job or self.maker.running())

    def may_leave(self):
        if self._job:
            QMessageBox.information(self, "Animation", "Finish or cancel the active Blender operation first.")
            return False
        if not self.dirty:
            return True
        self.pause()
        decision = QMessageBox.question(self, "Save performance take?", "Keep your Animation cues before leaving?",
                                        QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        return decision == QMessageBox.Discard or (decision == QMessageBox.Save and self.save_performance())

    def _toggle_shelf(self):
        self.window.settings["animation_shelf"] = not self.window.settings.get("animation_shelf", True)
        self._update_controls()

    def _drop(self, row, on=""):
        """A card from the menu next to the scene. An animation dropped on a character: that one goes on with it, and
        anywhere else another character comes in with it. Clothes and hair go onto the character they are dropped on, or
        the one that is directed. A thing stands in the scene, and a character comes in and plays what is open."""
        if self._job or self.take is None or not self.source or not self._selected:
            self._status("Wait until the animation is open, then drag this one in again.")
            return
        self.pause()
        sort = self.shelf.sort_of(row)
        if sort == "wear":
            self._put_on(row, self.take.rig if on in ("", ".") else on)
        elif sort == "thing":
            if on == self.take.rig and getattr(row, "subtype", "") not in ("Environment", "Scene"):
                self._hold_next = {one["name"] for one in self.metadata.get("things", ())}     # it goes into the hand
            self._bring_thing(row)
        elif sort == "character":
            self._bring_model(row)
        elif sort != "animation":
            self._status(f"{row.name} can't go into a scene. Choose an animation, clothes, hair, a thing or a character.")
        elif on:
            self._go_on_with(row, self.take.rig if on == "." else on)
        else:
            self._bring(row)

    def _put_on(self, row, rig):
        """Clothes, hair or an accessory for a character that is in the scene."""
        try:
            job = library.wear(row, self.source, self.take.scene, rig)
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._job = True, "add"
        self._worn_name = (row.name, rig)
        self.pages.setCurrentWidget(self.work)
        self._making(f"Putting {row.name} on {rig}. Blender fits it in the background…")
        self._update_controls()

    def _bring_model(self, row):
        """One more character of the library comes in, and plays the animation that is open."""
        if self._row is None:
            self._status("Open an animation from the cards first: the new character plays the same one.")
            return
        try:
            job = library.job(self.window.index, self._row, row, ())
            job = library.together(job, self.source, self.take.scene, 1 + len(self.take.others))
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._job = True, "add"
        self.pages.setCurrentWidget(self.work)
        self._making(f"Bringing in {row.name} with {self._row.name}…")
        self._update_controls()

    def _go_on_with(self, row, rig):
        try:
            job = library.job(self.window.index, row)
            job = library.onto(job, self.source, self.take.scene, rig, row.name)
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._job = True, "add"
        self._next_clip = {"rig": rig, "name": row.name}
        self._making(f"{rig} gets {row.name}…")
        self._update_controls()

    def _take_next_clip(self):
        """The scene is open again, with the animation that a character goes on with: it follows what that one does now."""
        wanted = self._next_clip
        if wanted is None:
            return
        if wanted["rig"] != self.take.rig:
            if "asked" in wanted or all(other.rig != wanted["rig"] for other in self.take.others):
                self._next_clip = None
            else:
                wanted["asked"] = True
                QTimer.singleShot(0, lambda: self._next_clip is wanted and self._direct(wanted["rig"]))
            return
        self._next_clip = None
        reference = next((self.clip.itemData(i) for i in range(self.clip.count())
                          if self.clip.itemData(i).action == wanted.get("action")), None)
        if reference is None:
            self._note = f"{wanted['name']} could not be read for {self.take.rig}."
            return
        clips = [cue for cue in self.take.cues if cue.enabled and cue.kind == "clip"]
        end = max([self.take.source_duration, *(cue.start + cue.duration for cue in clips)])
        cue = motion.Cue("clip", max(0.0, end - 0.25), (reference.last - reference.first) / self.take.fps, wanted["name"],
                         clip=reference)
        self.cue_editor.add(cue)
        self.dirty = True
        self._note = f"{self.take.rig} goes on with {wanted['name']}. It is in the list below, where you can move or remove it"

    def add_character(self):
        """The cards once more, and the scene stays open behind them."""
        self.pause()
        self.cards.adding = True
        self._choose()
        self._status("Choose who plays it with Played by, then double-click the animation.")

    def add_thing(self, kind=""):
        """The cards of the things of the library, and the scene stays open behind them. `kind`: what they start with."""
        self.pause()
        self.cards.adding = True
        self.cards.things(True, kind if isinstance(kind, str) else "")
        self._choose()
        self._status("Double-click the world you want around the character. Scenes are in the list at the top, too."
                     if kind == "Environment" else
                     "Double-click what you want in the scene: a chair, a ball, a car, a house.")

    def _bring_thing(self, row):
        hips = self.viewport.handles.get("pelvis")
        at = None
        if hips is not None:                    # beside the character, to be dragged from there
            at = [float(hips[0]) + 0.6 * self.viewport.character_height, -float(hips[2])]
            if getattr(row, "subtype", "") in ("Environment", "Scene"):         # a world: around the character
                at = [float(hips[0]), -float(hips[2])]
        self._walks_on = getattr(row, "subtype", "") in ("Environment", "Scene")
        try:
            job = library.thing(row, self.source, self.take.scene, at)
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._thing_name = True, row.name
        self.cards.adding = False
        self.cards.things(False)
        self._job = "add"
        self.pages.setCurrentWidget(self.work)
        self._making(f"Loading {row.name}. Blender reads it in the background…")
        self._update_controls()

    def _worlds_here(self):
        """The things of the scene that are a world: built by AssetLoom, or too big to be anything else."""
        tall = self.viewport.character_height or 1.7
        return [one["name"] for one in self.metadata.get("things", ())
                if one.get("world") or max(one.get("size") or (0.0, 0.0)) > 3.5 * tall]

    def _fill_worlds(self):
        menu = self.world_menu
        menu.clear()
        for name in self._worlds_here():
            shown = not (self.take and self.take.things.get(name, {}).get("gone"))
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(shown)
            action.setToolTip("Switch this world off or on. It stays in the scene.")
            action.triggered.connect(lambda on, name=name: self._switch_world(name, on))
        if menu.actions():
            menu.addSeparator()
        for key, label in library.WORLDS.items():
            menu.addAction(f"Build: {label}", lambda key=key: self._bring_world(key))
        menu.addSeparator()
        menu.addAction("From your library: environments and scenes…", lambda: self.add_thing("Environment"))
        menu.addSeparator()
        look = menu.addAction("Look through what is in front of the character")
        look.setCheckable(True)
        look.setChecked(self.viewport.cutaway)
        look.setToolTip("Walls, roofs and trees between you and the character are left out of the picture, "
                        "so you can look into a room. They stay in the scene and in the saved copy.")
        look.triggered.connect(self._look_through)
        skins = menu.addAction("Show the characters with their textures")
        skins.setCheckable(True)
        skins.setChecked(self.viewport.skins)
        skins.setToolTip("Skin, hair and clothes are drawn with their textures, as the things of the scene are. "
                         "Without the tick the characters have one colour, which is a little faster.")
        skins.triggered.connect(self._show_skins)

    def _show_skins(self, on):
        self.viewport.show_skins(on)
        self.window.settings["animation_skins"] = bool(on)
        self._status("The characters are shown with their textures." if on else "The characters have one colour again.")

    def _look_through(self, on):
        self.viewport.cutaway = bool(on)
        self.window.settings["animation_cutaway"] = bool(on)
        self.viewport.update()
        self._status("What is in front of the character is left out of the picture. It is still in the scene."
                     if on else "Everything is drawn again.")

    def _switch_world(self, name, on):
        if self.take is None:
            return
        thing = self.take.things.setdefault(name, {})
        if on:
            thing.pop("gone", None)
        else:
            thing["gone"] = True
        self._status(f"{name} is {'on' if on else 'off'}. Switch it under World… at any time.")
        self.dirty = self._take_news = True
        self._fill_things()
        self._refresh_frame()

    def _bring_world(self, key):
        """One of AssetLoom's own worlds is built around the character, as big as fits its height."""
        if self.take is None or self._job:
            return
        self.pause()
        hips = self.viewport.handles.get("pelvis")
        at = [float(hips[0]), -float(hips[2])] if hips is not None else None
        try:
            job = library.world(key, self.source, self.take.scene, at, self.viewport.character_height or 0.0)
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._thing_name, self._world_name = True, job["name"], job["name"]
        self._walks_on = True
        self._job = "add"
        self.pages.setCurrentWidget(self.work)
        self._making(f"Building {job['name']} at the character's size…")
        self._update_controls()

    def _bring_prop(self, key):
        """One of AssetLoom's own things, an umbrella that opens, is built next to the character."""
        if self.take is None or self._job:
            return
        self.pause()
        hips = self.viewport.handles.get("pelvis")
        tall = self.viewport.character_height or 1.7
        at = [float(hips[0]) + 0.5 * tall, -float(hips[2])] if hips is not None else None
        try:
            job = library.prop(key, self.source, self.take.scene, at, tall)
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding, self._thing_name, self._world_name = True, job["name"], ""
        self._job = "add"
        self.pages.setCurrentWidget(self.work)
        self._making(f"Building {job['name']}…")
        self._update_controls()

    def _move_thing(self, name, spot):
        if self.take is None:
            return
        thing = self.take.things.setdefault(name, {})
        about = next((one for one in self.metadata.get("things", ()) if one["name"] == name), {})
        (x, y), turn = about.get("mid", (0.0, 0.0)), about.get("turn", 0.0) + thing.get("turn", 0.0)
        thing["to"] = [round(spot[0] - x * math.cos(turn) + y * math.sin(turn), 4),
                       round(spot[1] - x * math.sin(turn) - y * math.cos(turn), 4)]
        self.dirty = self._take_news = True
        self._refresh_frame()

    def _fill_things(self):
        here = [one["name"] for one in self.metadata.get("things", ())
                if self.take and not self.take.things.get(one["name"], {}).get("gone")]
        self.things.clear()
        self.things.addItem("Things in the scene…", None)
        gone = [one["name"] for one in self.metadata.get("things", ()) if one["name"] not in here]
        for one in self.metadata.get("things", ()):
            if one["name"] in here and one.get("seat") is not None:
                self.things.addItem(f"Sit on {one['name']}", ("sit", one["name"]))
            elif one["name"] in here and one.get("seats"):              # a world with benches, a sofa, chairs
                self.things.addItem(f"Sit on the nearest seat of {one['name']}", ("sit", one["name"]))
                if len(one["seats"]) > 1:
                    self.things.addItem(f"Sit on a seat of {one['name']} that you click", ("sit at", one["name"]))
        if self.take and places.tables([one for one in self.metadata.get("things", ()) if one["name"] in here], {}):
            self.things.addItem("Sit at the table", ("use", ("table",)))
        for one in self.metadata.get("things", ()):
            for number, door in enumerate(one.get("doors", ()) if one["name"] in here else ()):
                named = one["name"] if len(one["doors"]) == 1 else f"{one['name']}, {number + 1}"
                for what, label in (("open", "Open"), ("close", "Close"), ("through", "Walk through")):
                    self.things.addItem(f"{label} the door · {named}", ("use", ("door", what, (one["name"], door["part"]))))
        wears = [one for one in self._wears() if "no" not in one]
        for one in wears:
            self.things.addItem(f"Take off {one['label']}", ("use", ("wear", "off", one["name"])))
            self.things.addItem(f"Put {one['label']} down", ("use", ("wear", "down", one["name"])))
            self.things.addItem(f"Put {one['label']} on again", ("use", ("wear", "on", one["name"])))
        for one in self.metadata.get("things", ()):
            if one["name"] in here and one.get("loose"):
                self.things.addItem(f"Pick up {one['name']}", ("pick", one["name"]))
                self.things.addItem(f"Pick up {one['name']} with the left hand", ("pick left", one["name"]))
                self.things.addItem(f"Kick {one['name']}", ("kick", one["name"]))
                for other in self.take.others:
                    self.things.addItem(f"Kick {one['name']} to {other.rig}", ("kick", (one["name"], other.rig)))
        picked = self._picked_up()
        for one in self.metadata.get("things", ()):
            name = one["name"]
            if name not in here or one.get("world") or max(one.get("size", (9, 9))) > 1.6:
                continue
            if self.take.holds.get(name, {}).get("carried"):
                self.things.addItem(f"From here: {name} to the ear", ("lift", (name, "ear")))
                self.things.addItem(f"From here: {name} to the mouth", ("lift", (name, "mouth")))
                self.things.addItem(f"From here: look at {name}", ("lift", (name, "eyes")))
                self.things.addItem(f"From here: {name} over the head", ("lift", (name, "up")))
                if re.search(r"umbrella|parasol", name, re.I):
                    self.things.addItem(f"Open {name} here", ("say", "opens the umbrella"))
                    self.things.addItem(f"Close {name} here", ("say", "closes the umbrella"))
                self.things.addItem(f"Take a sip from {name} here", ("lift", (name, "mouth", True)))
                self.things.addItem(f"From here: lower {name}", ("lower", name))
                self.things.addItem(f"{name} no longer goes to the ear or mouth", ("no sips", name))
            elif name in self.take.holds:
                if self.take.holds[name].get("at"):
                    self.things.addItem(f"Lower {name}", ("lower", name))
                else:
                    if "other" not in self.take.holds[name]:
                        self.things.addItem(f"Hold {name} to the ear", ("lift", (name, "ear")))
                    self.things.addItem(f"Lift {name} to the mouth", ("lift", (name, "mouth")))
                    self.things.addItem(f"Hold {name} up to look at it", ("lift", (name, "eyes")))
                    self.things.addItem(f"Hold {name} over the head", ("lift", (name, "up")))
                    self.things.addItem(f"Take a sip from {name} here", ("lift", (name, "mouth", True)))
                    if self.take.holds[name].get("sips"):
                        self.things.addItem(f"No more sips from {name}", ("no sips", name))
                self.things.addItem(f"Let go of {name}", ("let go", name))
            elif name in picked:                # a cue picks it up: from then on it can go up
                self.things.addItem(f"From here: {name} to the ear", ("lift", (name, "ear")))
                self.things.addItem(f"From here: {name} to the mouth", ("lift", (name, "mouth")))
                self.things.addItem(f"From here: look at {name}", ("lift", (name, "eyes")))
                self.things.addItem(f"From here: {name} over the head", ("lift", (name, "up")))
                if re.search(r"umbrella|parasol", name, re.I):
                    self.things.addItem(f"Open {name} here", ("say", "opens the umbrella"))
                    self.things.addItem(f"Close {name} here", ("say", "closes the umbrella"))
                self.things.addItem(f"Take a sip from {name} here", ("lift", (name, "mouth", True)))
            else:
                self.things.addItem(f"Hold {name} in the right hand", ("hold", (name, "r")))
                self.things.addItem(f"Hold {name} in the left hand", ("hold", (name, "l")))
                if max(one.get("size", (0, 0))) >= 0.2:
                    self.things.addItem(f"Hold {name} with both hands", ("hold", (name, "r", True)))
        for name in here:
            self.things.addItem(f"Turn {name} a quarter", ("turn", name))
        for name in here:
            self.things.addItem(f"Take {name} out", ("gone", name))
        for name in gone:
            self.things.addItem(f"Bring {name} back", ("back", name))
        for key, called in library.PROPS.items():      # what AssetLoom builds itself: it can do something
            self.things.addItem(f"Build an {called.lower()} that opens", ("build", key))
        self.things.setVisible(self.take is not None)

    def _do_thing(self, index):
        chosen = self.things.itemData(index)
        self.things.setCurrentIndex(0)
        if not chosen or self.take is None:
            return
        what, name = chosen
        if what == "sit at":                    # the next click on the ground says which seat
            self._seat_pick = (name, self.mode.currentIndex())
            self.mode.setCurrentIndex(self.mode.findData("go"))
            self._status(f"Click on the ground at the seat of {name} that it should sit on.")
            return
        if what == "use":
            self._use_scene(name)
            return
        if what == "sit":
            self._sit_on(name)
            return
        if what in ("pick", "pick left"):
            self._pick_up(name, "l" if what == "pick left" else "r")
            return
        if what == "build":
            self._bring_prop(name)
            return
        if what == "say":                       # the same as writing it under Act it out
            self.words.setText(name)
            self._act_out()
            return
        if what == "kick":
            self._kick(*(name if isinstance(name, tuple) else (name,)))
            return
        if what == "hold":
            self._hold_thing(*name)
            return
        if what == "lift":
            self._lift_thing(*name)
            return
        if what == "lower":
            self._lower_thing(name)
            return
        if what == "no sips":
            self.cue_editor._remember()
            self.take.holds[name].pop("sips", None)
            self.take.holds[name].pop("sip", None)
            self.take.holds[name].pop("also", None)
            if self.take.holds[name].get("carried"):
                del self.take.holds[name]
            self._changed()
            self._fill_things()
            self._status(f"{self.take.rig} takes no more sips from {name}.")
            self._refresh_frame()
            return
        if what == "let go":
            self.cue_editor._remember()
            hold = self.take.holds.pop(name, None)
            if hold:                            # the hand opens and the arm goes back to what the animation does
                sides = tuple("." + hand for hand in (hold["hand"], hold.get("other", {}).get("hand")) if hand)
                base = self.take.pose.get("base", {})
                for dial in [dial for dial in base if dial.endswith(sides) and dial.split(".")[0] in ("hands", "arms")]:
                    del base[dial]
            self._status(f"{self.take.rig} lets go of {name}. It is back at its place, and hand and arm do what the "
                         "animation does again.")
            self.dirty = self._take_news = True
            self._fill_things()
            self._show_rig()
            self._refresh_frame()
            return
        thing = self.take.things.setdefault(name, {})
        if what == "turn":
            thing["turn"] = round(math.remainder(thing.get("turn", 0.0) + math.pi / 2, math.tau), 6)
            self._status(f"{name} is turned a quarter. Drag it by its ring to move it.")
        elif what == "back":
            thing.pop("gone", None)
            self._status(f"{name} is back in the scene.")
        else:
            thing["gone"] = True
            self._status(f"{name} is out of the scene. Bring it back under Things in the scene…")
        self.dirty = self._take_news = True
        self._fill_things()
        self._refresh_frame()

    # Smart holding: the thing goes into the hand where its shape says, and the fingers close around it
    _HELD = {"pistol": "by its grip", "handle": "by its handle", "panel": "flat in the hand", "ball": "in the open hand"}

    def _hold_thing(self, name, side="", both=False):
        if self.take is None or not self._selected or self._job:
            return
        if both and self.take.holds:
            self._status("Both hands are needed for this. Let go of what is held first.")
            return
        if not side:                            # the right hand, unless it has something already
            taken = {hold["hand"] for hold in self.take.holds.values()}
            side = "r" if "r" not in taken else "l"
        if any(side in (hold["hand"], hold.get("other", {}).get("hand")) for thing, hold in self.take.holds.items() if thing != name):
            self._status(f"The {'right' if side == 'r' else 'left'} hand holds something already. Let go of it first, or use the other hand.")
            return
        self.pause()
        self._want_hold = (name, side, both)
        self._status(f"{self.take.rig} takes {name}…")
        self._refresh_frame()

    def _thing_held(self, result):
        """Blender says how the hand holds it: where it sits in the hand, and how far each finger closes."""
        if result.get("error"):
            self._status(f"{result['thing']} can't be held: {result['error']}")
            self._refresh_frame()
            return
        name, hold = result["thing"], result["hold"]
        side, how = hold["hand"], self._HELD.get(hold["kind"], "")
        self.cue_editor._remember()
        self.take.holds[name] = hold
        change = dict(result.get("dials") or {})
        change[f"hands.grip.{side}"] = 0.0      # each finger has its own value now
        other = hold.get("other", {}).get("hand")
        if other:
            change[f"hands.grip.{other}"] = 0.0
        can = animation_rig.available(self.metadata.get("bones", []))
        self._set_dials({dial: value for dial, value in change.items() if dial in can}, True)
        self._fill_things()
        where = "with both hands" if other else f"{how} in the {'right' if side == 'r' else 'left'} hand"
        short = " One hand holds it: the other is not needed or does not reach." if result.get("both") and not other else ""
        self._status(f"{self.take.rig} holds {name} {where}.{short} Fingers and arm are set in Advanced Rig Controls, where you "
                     "can change them. Let go under Things in the scene…")

    _LIFTED = ("arms.forward", "arms.raise", "arms.elbow", "arms.twist", "arms.forearm", "arms.wrist", "arms.wrist_side", "arms.shrug")

    _SIP = 2.2                      # seconds: up, a moment at the mouth, and down again

    def _sip(self, name):
        """A sip at this moment: the arm goes up as Blender found it, and comes down again."""
        hold = self.take.holds[name]
        left = self._extent() - self.position
        if getattr(self, "_sip_room", False):   # room was made for it just now
            self._sip_room, left = False, max(left, self._SIP)
        self.cue_editor._remember()
        span = [round(self.position, 3), round(self.position + min(self._SIP, left), 3) if self._lift_sip else self._LASTS]
        for other in hold.get("also") or ():    # it was somewhere else from an earlier moment on: from there it goes here
            for one in other.get("sips", []):
                if one[0] <= span[0] and one[1] >= self._LASTS:
                    one[1] = round(max(span[0], one[0] + motion.SIP_BLEND) + motion.SIP_BLEND, 3)
                    span[0] = round(one[1] - motion.SIP_BLEND, 3)
        hold["sips"] = sorted([*(one for one in hold.get("sips", []) if one[1] <= span[0] or one[0] >= span[1]), span])[-32:]
        self._changed()
        self._fill_things()
        if self._lift_sip:
            self._status(f"{self.take.rig} takes a sip from {name} here. Play it from a little earlier to see it. "
                         "More sips can follow at other moments.")
        else:
            self._status(f"From here {self.take.rig} holds {name} {self._at(hold['sip'].get('where', 'mouth'))}. "
                         'Write "lowers it" at a later moment to bring it down again.')
        self._refresh_frame()

    _LASTS = 100000.0               # the end of a span that lasts until it is lowered

    def _own_picked(self):
        """The things of the scene that a cue of this character picks up."""
        return [cue.live["thing"] for cue in self.take.cues
                if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")]

    def _picked_up(self):
        """The things of the scene that this character has in a hand at some time: what a cue of it picks up, and what
        somebody gives it."""
        had = self._own_picked()
        for meet in self.take.cues:
            if meet.enabled and meet.kind == "meet" and meet.live.get("act") == "give" and meet.live.get("part") == "other":
                giver = next((other for other in self.take.others if other.rig == meet.live.get("with")), None)
                theirs = sorted((cue for cue in (giver.cues if giver is not None else ())
                                 if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")
                                 and cue.start < meet.start), key=lambda cue: cue.start)
                if theirs and theirs[-1].live["thing"] not in had:
                    had.append(theirs[-1].live["thing"])
        return had

    def _in_hand_now(self):
        """The picked-up things that are still in a hand at this moment, the one picked up last first: what "it" is
        in "drinks" or "holds it up"."""
        at, now = self.position, []
        for cue in sorted((cue for cue in self.take.cues if cue.enabled and cue.kind == "rock" and cue.live.get("carry")
                           and cue.live.get("thing") and cue.start <= at), key=lambda cue: -cue.start):
            gone = any(one.enabled and one.kind == "gesture" and one.live.get("gesture") in self._RELEASES
                       and cue.start < one.start <= at
                       and ("l" if one.live.get("side") == "l" else "r") == self._picked_hand(cue.live["thing"], one.start)
                       for one in self.take.cues)
            if not gone and cue.live["thing"] not in now:
                now.append(cue.live["thing"])
        return now + [name for name, _ in self._given_now() if name not in now]

    def _given_now(self):
        """What somebody gave this character and it still has at this moment: (the thing, who gave it), the last
        one first. It can let go of it like of anything else."""
        at, found = self.position, []
        for meet in sorted((cue for cue in self.take.cues if cue.enabled and cue.kind == "meet" and cue.live.get("act") == "give"
                            and cue.live.get("part") == "other" and cue.start <= at), key=lambda cue: -cue.start):
            giver = next((other for other in self.take.others if other.rig == meet.live.get("with")), None)
            had = sorted((cue for cue in (giver.cues if giver is not None else ())
                          if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")
                          and cue.start < meet.start), key=lambda cue: cue.start)
            gone = any(one.enabled and one.kind == "gesture" and one.live.get("gesture") in self._RELEASES
                       and meet.start < one.start <= at for one in self.take.cues)
            if had and not gone and all(had[-1].live["thing"] != name for name, _ in found):
                found.append((had[-1].live["thing"], giver.rig))
        return found

    def _for_both_hands(self, name):
        """Whether a thing of the scene is one that both hands carry whatever way it is turned: a ball, a box."""
        thing = next((one for one in self.metadata.get("things", ()) if one["name"] == name), None)
        tall = float(getattr(self.viewport, "character_height", 0.0) or 1.7)
        return thing is not None and min(*thing["size"], 2.0 * float(thing.get("radius") or 0.0)) > 0.18 * tall / 1.7

    def _lift_given(self, name, giver, up):
        """"Holds it over the head" for a thing that was given: both arms take a ball or a box up."""
        if up not in (("up", False), ("eyes", False)):
            self._status(f"{self.take.rig} got {name} from {giver} and holds it with both hands, so it stays in front of the body. "
                         f"It can go over the head or up before the face.")
        else:
            self._raise(name, up[0])
        self._refresh_frame()

    _FACE = 0.5             # how far up "before the face" is for what both hands carry: 1 is over the head

    def _raise(self, name, where):
        """Both arms take a thing that they carry up: over the head, or ("eyes") before the face. A step in the list."""
        level = self._FACE if where == "eyes" else 1.0
        if abs(self._raised_now(name) - level) < 0.01:
            self._status(f"{name} is {'before the face' if level < 1.0 else 'over the head'} at this moment already.")
            return
        self._room_for(2.0)                 # also after the end of its own animation, while others go on
        self.cue_editor.add(motion.Cue("gesture", self.position, 1.0, f"{'Hold up' if level < 1.0 else 'Raise'} · {name}",
                                       live={"gesture": "raise it", "thing": name, **({"level": level} if level < 1.0 else {})}))
        self._status(f'From here {self.take.rig} holds {name} {"up before the face" if level < 1.0 else "over the head"} with both hands. '
                     'Write "lowers it" at a later moment to bring it down again.')

    def _picked_hand(self, name, at=None):
        """The hand that a cue picks this thing up with, or the one that has it at a moment: "switches hands" changes it."""
        side = next(("l" if cue.live.get("side") == "l" else "r" for cue in self.take.cues
                     if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing") == name), "r")
        if at is not None:
            changes = sum(1 for cue in self.take.cues if cue.enabled and cue.kind == "gesture" and cue.live.get("gesture") == "switch hands"
                          and name in (cue.live.get("thing"), cue.live.get("swap")) and cue.start + 0.6 <= at)
            side = side if changes % 2 == 0 else "l" if side == "r" else "r"
        return side

    def _lift_carried(self, name, where, sip):
        """The same for a thing that a cue picked up: from this moment on, or for a sip. Blender says whether it is in
        the hand now."""
        hold = self.take.holds.get(name)
        hand = self._picked_hand(name, self.position)      # after it changed hands the other arm lifts it: a way of its own
        for way in motion.ways(hold) if hold else ():
            if motion.sip_part(way, self.position) <= 0.0:
                continue
            there = way["sip"].get("where", "mouth")
            lasting = any(span[0] <= self.position and span[1] >= self._LASTS for span in way.get("sips", []))
            if there == where or sip or not lasting:    # only from a place where it stays it goes on to another one
                self._status(f"{name} is {self._at(there)} at this moment already." if there == where or lasting else
                             f"{name} is still on its way {self._at(there).replace('at the ', 'from the ', 1)} at this moment. "
                             "Go to a moment where it is down again.")
                return
        if sip and self._extent() - self.position < 1.4:
            if self._then_lift is not None:     # looked for the moment the hand has it, up to the end
                self._status(f"{name} is not in the hand before the animation ends. Make it longer with Keep going, or go to an earlier moment.")
                self._then_lift = None
                return
            self._room_for(2.0)                 # the take goes on for the sip
            self._sip_room = True               # its new length comes from Blender only later
        first = hold.get("hand", hand) if hold else hand

        def way_of(one):                        # where a way goes, and which hand's arm takes it there
            return one.get("sip", {}).get("where", "mouth"), one.get("sip", {}).get("hand", first)

        if hold and hold.get("sip") and way_of(hold) != (where, hand) and hold.get("sips"):
            known = next((one for one in hold.get("also") or () if way_of(one) == (where, hand)), None)
            if known is None and len(hold.get("also") or ()) >= 4:
                self._status(f"{name} goes up in five ways in this animation already.")
                return
            self.cue_editor._remember()         # another place: the one it had is kept beside it
            rest = [one for one in hold.get("also") or () if one is not known]
            if hold.get("carried"):             # each way says which hand it is, and how that hand holds the thing
                hold["sip"].setdefault("hand", first)
                hold["sip"].setdefault("grip", hold["grip"])
            hold["also"] = [{"sip": hold.pop("sip"), "sips": hold.pop("sips")}, *rest]
            if known is not None:
                hold.update(sip=known["sip"], sips=known["sips"])
            elif any(motion.sip_part(way, self.position) > 0.0 for way in hold["also"]):
                self._plain = [name, False]     # it is up somewhere now: the way to the new place is found from below
        if hold and hold.get("sip") and way_of(hold) == (where, hand):   # the arm knows the way already
            self._lift_sip = sip
            self._sip(name)
            return
        self.pause()
        self._want_lift = self._asked_lift = (name, where, sip)
        self._status(f"{self.take.rig} lifts {name}…")
        self._refresh_frame()

    def _lift_thing(self, name, where, sip=False):
        """A thing in the hand goes to the ear or to the mouth: Blender finds what the arm has to do. `sip`: only for
        a moment, from where the take is now."""
        hold = self.take.holds.get(name) if self.take is not None else None
        if self.take is None or not self._selected or self._job:
            return
        if (not hold or hold.get("carried")) and name in self._picked_up():
            self._lift_carried(name, where, sip)
            return
        if not hold:
            return
        if "other" in hold and where == "ear":
            self._status(f"{name} is held with both hands. One hand is needed to hold it to the ear.")
            return
        if sip and hold.get("at"):
            self._status(f"{name} is {self._at(hold['at'])} already. Lower it first.")
            return
        if sip and motion.sip_part(hold, self.position) > 0.0:
            self._status(f"{self.take.rig} is taking a sip from {name} at this moment already.")
            return
        if sip and self._extent() - self.position < 1.4:       # up and down again take 1.2 seconds
            self._room_for(2.0)
        if sip and hold.get("sip"):             # the arm knows the way already
            self._lift_sip = True
            self._sip(name)
            return
        self.pause()
        self._want_lift = self._asked_lift = (name, where, sip)
        self._status(f"{self.take.rig} lifts {name}…")
        self._refresh_frame()

    def _thing_lifted(self, result):
        name, where = result["thing"], result.get("to")
        hold = self.take.holds.get(name)
        carried = len(result.get("grip") or ()) == 16       # a cue picked it up: the hold is only for lifting it
        then = self._then_lift
        if then is not None and "not in the hand" in str(result.get("error")):
            then["at"] += 0.5                   # not yet: a little later
            self._lift_after_pick()
            return
        asked = getattr(self, "_asked_lift", None)
        if (then is None and "not in the hand" in str(result.get("error")) and asked and asked[0] == name
                and name in self._in_hand_now()):   # it is being picked up: done at the first moment the hand has it
            self._then_lift = {"kind": asked[1:], "at": self.position + 0.5, "back": self.position, "left": 40, "name": name}
            self._lift_after_pick()
            return
        self._then_lift = None
        if "both hands" in str(result.get("error")) and asked and asked[0] == name and asked[1] in ("up", "eyes") and not asked[2]:
            self._raise(name, asked[1])         # both arms take it up: a step in the list
            self._refresh_frame()
            return
        if "both hands" in str(result.get("error")):    # a ball: no hand has a grip on it that an arm could lift it by
            self._status(f"{name} is carried with both hands, so it stays in front of the body. "
                         f"It can't go {self._at(where).replace('at the', 'to the')}.")
            self._refresh_frame()
            return
        if result.get("error") or not (hold or carried):
            self._status(f"{name} stays where it is: {result.get('error', 'it is not held any more.')}")
            self._refresh_frame()
            return
        if carried:
            self.cue_editor._remember()
            also = (hold or {}).get("also")
            was = hold or {}
            hand = result.get("hand") if result.get("hand") in ("l", "r") else self._picked_hand(name, self.position)
            hold = self.take.holds[name] = {"hand": was.get("hand", hand), "kind": "", "grip": was.get("grip") or result["grip"],
                                            "carried": True, **({"also": also} if also else {})}
        if self._lift_sip or carried:
            can = animation_rig.available(self.metadata.get("bones", []))
            hold["sip"] = {"dials": {dial: value for dial, value in (result.get("dials") or {}).items() if dial in can},
                           "arm": result.get("arm") or {}}
            if result.get("aim"):
                hold["sip"]["aim"] = result["aim"]
            if where in ("ear", "eyes", "up"):
                hold["sip"]["where"] = where
            if carried and hand != hold["hand"]:   # the other hand has it by now: its own grip goes with this way
                hold["sip"].update(hand=hand, grip=result["grip"])
            self._sip(name)
            if then is not None:                # show all of it
                self._set_position(then["back"])
                if not self.playing:
                    self.toggle_play()
            return
        self.cue_editor._remember()
        hold.pop("sips", None)                  # it stays up there now
        hold.pop("sip", None)
        side = hold["hand"]
        now = self.take.dials_at(self.position)
        if not hold.get("at"):                  # what the arm did while it only held the thing
            hold["carry"] = {f"{dial}.{side}": now[f"{dial}.{side}"] for dial in self._LIFTED if f"{dial}.{side}" in now}
        hold["at"] = where
        if isinstance(result.get("arm"), dict):
            hold["arm"] = result["arm"]
        if result.get("aim"):
            hold["aim"] = result["aim"]
        can = animation_rig.available(self.metadata.get("bones", []))
        self._set_dials({dial: value for dial, value in (result.get("dials") or {}).items() if dial in can}, True)
        self._fill_things()
        self._status(f"{self.take.rig} holds {name} {self._at(where)}. The arm is set in Advanced Rig Controls, where you can "
                     "change it. Lower it again under Things in the scene…")

    def _raised_now(self, name):
        """How far up both hands have this thing at this moment: 0 not, 1 over the head, in between before the face."""
        steps = [cue for cue in self.take.cues if cue.enabled and cue.kind == "gesture" and cue.live.get("thing") == name
                 and cue.live.get("gesture") in ("raise it", "lower it") and cue.start <= self.position]
        last = max(steps, key=lambda cue: cue.start).live if steps else {}
        return float(last.get("level", 1.0)) if last.get("gesture") == "raise it" else 0.0

    def _lower_thing(self, name):
        hold = self.take.holds.get(name) if self.take is not None else None
        if self.take is not None and self._raised_now(name):
            self._room_for(2.0)             # also after the end of its own animation, while others go on
            self.cue_editor.add(motion.Cue("gesture", self.position, 1.0, f"Lower · {name}", live={"gesture": "lower it", "thing": name}))
            self._status(f"{self.take.rig} lowers {name} from here.")
            self._refresh_frame()
            return
        if hold and hold.get("carried"):        # it comes down from this moment on
            lasting = [span for way in motion.ways(hold) for span in way.get("sips", [])
                       if span[0] <= self.position and span[1] >= self._LASTS]
            if lasting:
                self.cue_editor._remember()
                lasting[0][1] = round(max(self.position, lasting[0][0] + motion.SIP_BLEND) + motion.SIP_BLEND, 3)
                self._changed()
                self._status(f"{self.take.rig} lowers {name} from here.")
                self._refresh_frame()
            return
        if not hold or not hold.get("at"):
            return
        self.cue_editor._remember()
        side, carry = hold["hand"], hold.pop("carry", {})
        hold.pop("at", None)
        hold.pop("arm", None)
        hold.pop("aim", None)
        self._set_dials({f"{dial}.{side}": carry.get(f"{dial}.{side}", 0.0) for dial in self._LIFTED}, True)
        self._fill_things()
        self._status(f"{self.take.rig} lowers {name}. It is held as before.")

    @staticmethod
    def _at(where):
        return {"eyes": "in front of the face", "up": "over the head"}.get(where, f"at the {where}")

    @staticmethod
    def _lift_kind(said):
        """("ear" or "mouth", only for a sip) when these words bring a thing in the hand up, else None."""
        said = re.sub(r"^(?:he|she|it|they) ", "", re.sub(r"[^a-z]+", " ", said.casefold()).strip())
        if re.search(r"\b(?:to|at|on) (?:the |her |his |its |their )?ear\b", said) or re.fullmatch(r"(?:makes a call|phones|calls|answers(?: the phone)?)", said):
            return "ear", False
        if re.fullmatch(r"(?:drinks|takes a sip|sips|has a sip|takes a drink|takes a bite|bites)(?: (?:from|of|into) .*| it)?", said):
            return "mouth", True
        if re.search(r"\b(?:to|at) (?:the |her |his |its |their )?(?:mouth|lips)\b", said):
            return "mouth", False
        if (re.search(r"\b(?:over|above) (?:the |her |his |its |their )?head\b|\bup high\b|\bhigh up\b|\bin the air\b", said)
                or re.fullmatch(r"(?:holds|lifts|raises) (?:it|(?:the |her |his |its |their |a )\w+(?: \w+)?) (?:up|high)", said)
                or re.fullmatch(r"(?:raises|lifts up|holds up high) (?:it|(?:the |her |his |its |their |a )\w+(?: \w+)?)", said)):
            return "up", False
        if (re.fullmatch(r"(?:looks at|reads|checks|holds up|shows) (?:it|(?:the |her |his |its |their |a )"
                        r"(?:phone|smartphone|screen|book|map|letter|tablet|paper|note|label|card|photo|picture|watch"
                        r"|ball|volleyball|football|basketball|box|crate|basket|globe|parcel|package))", said)
                or re.search(r"\b(?:before|in front of) (?:the |her |his |its |their )?(?:face|eyes)\b", said)):
            return "eyes", False
        return None

    def _lasting_lift(self, name, at):
        """Whether this thing is up somewhere "from here on" at that moment."""
        hold = self.take.holds.get(name) if self.take is not None else None
        return any(span[0] <= at and span[1] >= self._LASTS for way in (motion.ways(hold) if hold else ()) for span in way.get("sips", []))

    def _lift_after_pick(self):
        """"Picks up the phone, then holds it to the ear": the second half, at the first moment the thing is in the
        hand. Blender says when that is: half a second later is tried until it says yes."""
        then = self._then_lift
        picked = self._picked_up()
        if then is None or not picked or then["left"] <= 0 or then["at"] > self._extent() - 0.5:
            self._then_lift = None
            if then is not None:
                self._status(f"{then.get('name') or (picked[-1] if picked else 'It')} was not in the hand in time, so it stays down. "
                             "Go to a moment after it was picked up and write the rest there.")
                self._set_position(then["back"])
            return
        then["left"] -= 1
        self.seek(then["at"])
        self._lift_carried(then.get("name") or picked[-1], *then["kind"])
        if self._want_lift is None:             # not asked: said why
            self._then_lift = None

    def _say_lift(self, text):
        """Words for a thing that is in a hand: "holds the phone to the ear", "drinks", "lowers it"."""
        given = dict(self._given_now())
        held = list(dict.fromkeys([*self.take.holds, *self._picked_up(), *given]))
        if not held:
            return False
        said = re.sub(r"[^a-z]+", " ", text.casefold()).strip()
        said = re.sub(r"^(?:he|she|it|they) ", "", said)
        named = [name for name in held if _called(name, said.split())]
        theirs = (named or self._in_hand_now() or list(given))[0] if given else None
        if theirs in given and theirs not in self._own_picked() and self._for_both_hands(theirs) and self._lift_kind(said):
            self._lift_given(theirs, given[theirs], self._lift_kind(said))
            self.words.clear()
            return True
        one = (named or self._in_hand_now() or [name for name in held if "other" not in self.take.holds.get(name, {})] or held)[0]
        up = self._lift_kind(said)
        if not up and named and re.match(r"(?:looks at|reads|checks|holds up|shows) ", said):
            up = "eyes", False                  # "looks at the flashlight": a thing that is in the hand, by its name
        if up:
            self._lift_thing(one, *up)
        elif re.fullmatch(r"(?:lowers|puts down) (?:it|the .*|her .*|his .*|its .*)|stops drinking|hangs up|lowers the (?:arm|hand)", said):
            high = [name for name in (named or held) if self._raised_now(name)]
            if high:                            # both hands have it over the head: it comes down
                self._lower_thing(high[0])
                self.words.clear()
                return True
            up = [name for name in (named or held) if any(span[0] <= self.position and span[1] >= self._LASTS
                                                          for way in motion.ways(self.take.holds.get(name, {}))
                                                          for span in way.get("sips", []))]
            if up:                              # picked up by a cue and at the ear: it comes down
                self._lower_thing(up[0])
                if said.startswith("puts down"):    # and the words still mean what they say
                    return False
                self.words.clear()
                return True
            lifted = [name for name in (named or held) if self.take.holds.get(name, {}).get("at")]
            if not lifted and not said.startswith("puts down") and any(self.take.holds.get(name, {}).get("carried") for name in held):
                self._status("Nothing is at the ear or mouth at this moment. Go to a moment where it is up and write it there.")
                return True
            if not lifted:
                return False
            self._lower_thing(lifted[0])
        else:
            return False
        self.words.clear()
        return True

    def _thing_to_carry(self, name):
        """What a cue needs to pick up this thing in place of a rock."""
        thing = next(one for one in self.metadata.get("things", ()) if one["name"] == name)
        moved = self.take.things.get(name, {})
        turn = thing["turn"] + moved.get("turn", 0.0)
        at = moved.get("to") or thing["at"]
        place = [at[0] + thing["mid"][0] * math.cos(turn) - thing["mid"][1] * math.sin(turn),
                 at[1] + thing["mid"][0] * math.sin(turn) + thing["mid"][1] * math.cos(turn),
                 thing.get("ground", 0.0) + thing.get("middle", 0.0) - thing.get("radius", 0.0)]    # its underside, wherever its root is
        shown = self.viewport.handles.get(f"thing:{name}")      # x, up, -y: where it is now, if something has moved it
        if shown is not None and thing.get("loose"):
            place[:2] = [float(shown[0]), -float(shown[2])]
        return {"place": place, "size": max(0.04, 2.0 * thing["radius"]), "carry": True, "thing": name}

    def _pick_up(self, name, side="r"):
        """The character that is directed goes to this small thing, picks it up and carries it, like a rock."""
        thing = next((one for one in self.metadata.get("things", ()) if one["name"] == name), None)
        if thing is None:
            return
        for take in (self.take, *self.take.others):     # one thing, one hand
            if any(cue.kind == "rock" and cue.live.get("thing") == name for cue in take.cues):
                self._status(f"{take.rig} already picks up {name}. Remove that from its cues first.")
                return
        self._more_room()
        carry = {**self._thing_to_carry(name), **({"side": "l"} if side == "l" else {})}
        self._walk_there(carry["place"])
        self.cue_editor.add(motion.Cue("rock", self._cue_time(), 1.5, f"Picks up {name}", live=carry))
        self._status(f"It goes to {name} and picks it up. Then choose Put it down, Drop it or Throw among the gestures, "
                     "or Give what it carries under Together…")
        if not self.playing:
            self.toggle_play()

    def _kick(self, name, towards=None):
        """The character that is directed goes to this small thing and on through it: its foot kicks it away. `towards`:
        another character; it goes behind the thing first, and kicks it their way."""
        if not any(one["name"] == name for one in self.metadata.get("things", ())):
            return
        cue, said = self._kick_cue(name, towards)
        if cue is None:
            self._status(said)
            return
        self._walk_there((cue.live.get("via") or [cue.live["place"]])[0])
        self._tell(cue.kind, cue.duration, cue.name, **cue.live)
        self._status(said)

    def _cant_kick(self, name):
        """Why this thing can't be kicked at this moment, or "". One that was carried lies where the hand left it: it doesn't roll."""
        if name in self._in_hand_now():
            return f"{name} is in the hand, so it can't be kicked. Kick it before it is picked up."
        if any(cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing") == name
               and cue.start <= self.position for cue in self.take.cues):
            return f"{name} was picked up before, and it can't be kicked after that yet. Kick it first, then pick it up."
        return ""

    def _kick_cue(self, name, towards=None):
        """(cue, what to say) for a kick from where the character is now."""
        no = self._cant_kick(name)
        if no:
            return None, no
        place = self._thing_to_carry(name)["place"]
        on = 0.7 * self.viewport.character_height
        hips = self.viewport.handles.get("pelvis")      # shown as x, up, -y
        aim = self.viewport.handles.get(f"actor:{towards}") if towards else None
        to, via = list(place), {}
        if aim is not None:
            way = (float(aim[0]) - place[0], -float(aim[2]) - place[1])
        else:
            way = (place[0] - float(hips[0]), place[1] + float(hips[2])) if hips is not None else (0.0, 0.0)
        far = math.hypot(*way)
        if far > 1e-6:                          # a go ends a little before its place: it is sent on, past the thing
            to = [place[0] + way[0] / far * on, place[1] + way[1] / far * on, place[2]]
            if aim is not None:
                ahead = (way[0] / far, way[1] / far)
                behind = [place[0] - ahead[0] * 1.3 * on, place[1] - ahead[1] * 1.3 * on, place[2]]
                via = {"via": [behind]}
                if hips is not None:
                    own = (float(hips[0]) - place[0], -float(hips[2]) - place[1])
                    if own[0] * ahead[0] + own[1] * ahead[1] > -0.5 * on:       # it is not behind the thing: around it, not through it
                        side = math.copysign(1.0, own[1] * ahead[0] - own[0] * ahead[1] or 1.0)
                        via = {"via": [[place[0] - ahead[1] * side * 1.3 * on - ahead[0] * 0.4 * on,
                                        place[1] + ahead[0] * side * 1.3 * on - ahead[1] * 0.4 * on, place[2]], behind]}
        if not self.take.physics:               # without it the thing would not move
            self.physics.setChecked(True)
        if aim is not None:
            return motion.Cue("go", self._cue_time(), 0.001, f"Kicks {name} to {towards}", live={
                "place": to, "kick": {"thing": name, "at": towards}, **via}), (
                f"It goes behind {name} and kicks it to {towards}. Physics is on, so that the ball flies and rolls.")
        return motion.Cue("go", self._cue_time(), 0.001, f"Kicks {name}", live={"place": to}), (
            f"It goes to {name} and kicks it away. Physics is on, so that the ball flies and rolls.")

    def _passes_by(self, name):
        """Whether the character is so close beside this thing, or past it, that it can't get a foot to it from its motion.
        Not if a sentence has sent it there and it still stands before it."""
        stood = self._script.get("before", {}).get(name) if self._script else None
        if stood is not None and self.position <= self._over.get(stood, -1.0) + 0.3:
            return False
        hips, front = self.viewport.handles.get("pelvis"), self._here.get("facing")
        if hips is None or front is None:
            return False
        place = self._thing_to_carry(name)["place"]
        way = (place[0] - float(hips[0]), place[1] + float(hips[2]))
        far = math.hypot(*way)
        return far < 1.1 * self.viewport.character_height or way[0] * math.cos(front) + way[1] * math.sin(front) < 0.7 * far

    def _run_up_cue(self, name):
        """(cue, what to say): it goes behind this thing and turns to it, so that it can kick it from there."""
        place, front = self._thing_to_carry(name)["place"], self._here.get("facing", 0.0)
        back = 0.6 * self.viewport.character_height
        return motion.Cue("gesture", self._cue_time(), 0.6, f"Goes behind {name}", live={
            "gesture": "line up", "face": front, "seat": [place[0] - back * math.cos(front), place[1] - back * math.sin(front), place[2]]}), (
            f"It goes behind {name}.")

    def _walk_to_cue(self, name):
        """(cue, what to say): it walks up to this thing and stops short of it."""
        place, hips = self._thing_to_carry(name)["place"], self.viewport.handles.get("pelvis")
        way = (float(hips[0]) - place[0], -float(hips[2]) - place[1]) if hips is not None else (0.0, 0.0)
        far = math.hypot(*way)
        part = min(1.0, 0.3 * self.viewport.character_height / far) if far > 1e-6 else 0.0
        return motion.Cue("go", self._cue_time(), 1.5, f"Goes to {name}", live={
            "place": [place[0] + way[0] * part, place[1] + way[1] * part, place[2]]}), f"It goes to {name}."

    _KICKS = re.compile(r"\W*(?:(?:he|she|it|they)\s+)?kicks?\s+(?:(?:the\s+|a\s+|that\s+)?ball|it)(?:\s+away|\s+(?:to|at|towards)\s+(.+?))?\W*", re.I)
    _GOES_TO = re.compile(r"\W*(?:(?:he|she|it|they)\s+)?(?:walks?|goes|go|runs?|steps?|comes?)\s+(?:up\s+|over\s+|back\s+)?to\s+(?:the\s+|a\s+|that\s+)ball\W*", re.I)

    def _ball_reader(self, ball, scene):
        """What `animation_words.read` asks about every part, where the sentence speaks of a thing of the scene (it is written
        as "ball" there): a kick, and a walk to it."""
        def reader(part):
            kicks = self._KICKS.fullmatch(part)
            if kicks:
                return "kick", ball, kicks[1]
            if self._GOES_TO.fullmatch(part):
                return "walk to", ball
            return scene(part) if scene is not None else None
        return reader

    def _ball_cue(self, what):
        """(cue, what to say) for what the reader above found, at the moment when it happens."""
        name = what[1]
        if what[0] == "run up":
            return self._run_up_cue(name)
        if what[0] == "walk to":
            return self._walk_to_cue(name)
        if what[2] and not self.take.others:
            return None, "There is nobody else in the scene to kick it to. Add a character… first."
        return self._kick_cue(name, self._partner(what[2]) if what[2] else None)

    def _sit_on(self, name, near=None):
        """The character that is directed walks to this thing, turns its back to it, and sits down on it. Of a world
        it is the seat nearest to the character, or to the place `near`."""
        about = next((one for one in self.metadata.get("cast", ()) if one["rig"] == self.take.rig), None)
        thing = next((one for one in self.metadata.get("things", ()) if one["name"] == name), None)
        if about is None or thing is None:
            return
        own = self.take.things.get(name, {})
        seats = places.seats([thing], {name: {key: value for key, value in own.items() if key != "gone"}})
        if not seats and thing.get("seat") is not None:         # a table: it can be sat on, when that is asked for
            seats = [{"thing": name, "name": name, "part": None, "at": places.in_world(thing, own, thing["mid"]),
                      "front": thing["turn"] + own.get("turn", 0.0) + thing["front"], "floor": float(thing.get("ground", 0.0)),
                      "deep": thing["deep"], "size": thing.get("size", (0.6, 0.6))}]
        if not seats:
            return
        here = tuple(near[:2]) if near else self._person() or seats[0]["at"]
        seat = min(seats, key=lambda one: math.dist(one["at"], here))
        called = self._the(seat["name"])
        self._told_to(self._seat_cue({**seat, "name": called}),
                      f"It walks to {called}, sits down on it, and gets up again. Make the cue longer to keep it sitting.")

    def show_cards(self):
        """Back to the cards. The animation that was open is closed."""
        if self.cards.adding:
            self.cards.adding = False
            self.cards.things(False)
            self.pages.setCurrentWidget(self.work)
            self._update_controls()
            self._refresh_frame()
            return
        if not self.may_leave():
            return
        self.close_session()
        self.take, self.take_path, self.source, self.dirty = None, "", "", False
        self.metadata = {}
        self.cue_editor.use_take(None)
        self._choose()
        self._status("")

    def _choose(self):
        self.pages.setCurrentWidget(self.cards)
        self._update_controls()

    def _own_scene(self):
        """The scene is the one that was made of the open card, with nobody and nothing added."""
        return bool(self._row is not None and self.source and self.source == self._row_scene and self.take is not None
                    and not self.take.others and not self.take.things)

    def _fill_models(self):
        """Who can play the animation that is open: your own models that fit it, and the plain character."""
        menu, row = self.model_menu, self._row
        menu.clear()
        if row is None:
            return
        family = library.family_of(library.figure_of(row))
        for path in library.models(self.window.settings):
            if library.model_about(path)[0] != family:
                continue
            name = os.path.splitext(os.path.basename(path))[0]
            action = menu.addAction(name, lambda path=path: self._switch_model(path))
            action.setToolTip(path)
        if not menu.actions():
            menu.addAction(f"None of your models is {family or 'for this animation'}").setEnabled(False)
        menu.addSeparator()
        menu.addAction(f"Plain {library.figure_of(row)}", lambda: self._switch_model(""))
        menu.setToolTipsVisible(True)

    def _switch_model(self, path):
        """Another model plays the animation that is open. The cues, cuts and the place stay with it."""
        row, take = self._row, self.take
        if row is None or take is None or self._job or not self._own_scene():
            return
        self.pause()
        carry = {"cues": deepcopy(take.cues), "cuts": deepcopy(take.cuts), "place": deepcopy(take.place),
                 "still": take.still, "physics": take.physics, "dirty": self.dirty}
        actor = None
        if path:
            actor = SimpleNamespace(id="", name=os.path.splitext(os.path.basename(path))[0], primary_path=path)
            sex = library.sex_of(row) or library.model_sex(self.window.settings, path) or "female"
            said = {key: value for key, value in (self.window.settings.get("animation_models") or {}).items() if value != path}
            self.window.settings["animation_models"] = {**said, sex: path}      # from now on it plays the likes of this
        self.dirty = False
        self.open_card(row, actor)
        if self.pages.currentWidget() is self.work:         # it is being made or opened: what was directed goes with it
            self._kept = carry

    def open_card(self, row, actor=_FITTING):
        """Put an animation of the library on its character and play it. The cards make way for it.
        `actor`: who plays it, in place of the one that fits by itself; None for the plain character."""
        if self.cards.adding:
            self._bring(row)
            return
        if not self.may_leave():
            return
        self._kept = None
        self.close_session()
        self.take, self.take_path, self.source, self.dirty = None, "", "", False
        self.metadata = {}
        try:
            job = library.job(self.window.index, row, self.cards.actor_for(row) if actor is _FITTING else actor, self.cards.worn())
            self._card = row.name
            self._row, self._row_scene = row, str(Path(job["scene"]).resolve())
            self.shelf.show_for(row)
            if Path(job["scene"]).is_file():
                self.maker.note = ""
                self._made(job["scene"])
                return
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._choose()
            self._status(str(exc))
            return
        self.cue_editor.use_take(None)
        self.stage.setCurrentWidget(self.empty)
        self.pages.setCurrentWidget(self.work)
        self._making("Starting Blender in the background…")
        self._update_controls()

    def _bring(self, row):
        try:
            job = library.job(self.window.index, row, self.cards.actor_for(row), self.cards.worn())
            job = library.together(job, self.source, self.take.scene, 1 + len(self.take.others))
            self.maker.start(self.window.settings.get("blender_exe", ""), self.resources, job)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self._adding = True
        self.cards.adding = False
        self._job = "add"
        self.pages.setCurrentWidget(self.work)
        self._making(f"Bringing in {row.name}…")
        self._update_controls()

    def _brought(self, scene):
        """The same scene with one more character. What the others do stays."""
        self._job, self._adding = "", False
        if self._next_clip is not None:
            self._next_clip["action"] = self.maker.action
        note, card, take = self.maker.note, self._card, self.take
        known = {take.rig, *(other.rig for other in take.others)}
        for one in (take, *take.others):
            one.source = scene
        self.open_source(scene, take, self.take_path, preserve=True)
        self.dirty = True
        self._card, self._note, self._known = card, note, known
        walks_on, self._walks_on = self._walks_on, False
        if walks_on and self._thing_name and not any(cue.kind == "ground" for cue in self.take.cues):
            self._use_ground()              # kerbs, steps and floors of the world are walked on without asking
        if self._thing_name:
            self._note = (f"{self._thing_name} is around the character, at its size, and the feet follow its ground. Switch it off "
                          "and on under World…, and drag it by the ring under the character"
                          if self._world_name else f"{self._thing_name} is in the scene. Drag it by its ring to where it belongs")
            self._thing_name = self._world_name = ""
        if self._worn_name:
            self._note = ". ".join(filter(None, ["%s wears %s now" % self._worn_name[::-1], note]))
            self._worn_name = None
        self._start_playing = self.session.process.state() != QProcess.NotRunning

    def _join(self, result):
        """Everybody in the scene has a performance. One who has just come in keeps going as long as the others."""
        take, known = self.take, self._known
        self._known = None
        here = {one["rig"]: one for one in result.get("cast", ())}
        take.others = [other for other in take.others if other.rig in here]
        for rig, one in here.items():
            if rig != take.rig and all(other.rig != rig for other in take.others):
                take.others.append(motion.Take(self.source, take.scene, rig, one["first"], one["last"], result["fps"]))
        take.others.sort(key=lambda other: other.rig)
        if known is None or known >= set(here):
            return
        everybody = (take, *take.others)
        longest = max(max(self._length or 0.0, one.duration) if one is take else self._full(one) for one in everybody)
        for one in everybody:
            short = longest - self._full(one)
            if short > 0.1 and not result["missing"]:
                one.cues.append(motion.Cue("extend", 0.0, short, "Keep going"))
        new = ", ".join(rig for rig in here if rig not in known)
        self._note = " · ".join(filter(None, [f"{new} came in. Click a name in the picture to direct that character", self._note]))

    @staticmethod
    def _full(take):
        return take.duration + sum(cue.duration for cue in take.cues if cue.enabled and cue.kind == "extend")

    def _making(self, message):
        if self._adding:
            self._status(message)
            return
        self.empty.setText(f"{self._card}\n\n{message}")
        self._status(message)

    def _made(self, scene):
        if self._adding:
            self._brought(scene)
            return
        name, note = self._card, self.maker.note
        try:
            os.utime(scene)             # used now: the others are cleared away first
        except OSError:
            pass
        library.clear()
        self.open_source(scene)
        if not self.source:             # no Blender for it: the message below says so
            self._choose()
            return
        self._card, self._note = name, note
        self._start_playing = self.session.process.state() != QProcess.NotRunning
        self.empty.setText(f"{name}\n\nOpening it…")

    def _not_made(self, error):
        if self._adding:
            self._job, self._adding = "", False
            self._update_controls()
            going_on, self._next_clip = self._next_clip, None
            thing, self._thing_name, self._world_name = self._thing_name, "", ""
            worn, self._worn_name = self._worn_name, None
            self._status(f"{going_on['rig']} can't go on with {going_on['name']}. {error}" if going_on else
                         f"{worn[0]} could not be put on {worn[1]}. {error}" if worn else
                         f"{thing} could not be put into the scene. {error}" if thing else
                         f"The character could not be brought in. {error}")
            self._refresh_frame()
            return
        self._choose()
        self._status(f"{self._card} could not be opened. {error}")

    def open_scene(self):
        if not self.may_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open Blender scene", str(Path(self.source).parent),
                                              "Blender scenes (*.blend)")
        if path:
            self.shelf.show_for(None)
            self.open_source(path)

    def open_performance(self):
        if not self.may_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open performance take", self.take_path, _FILE_FILTER)
        if not path:
            return
        try:
            take = motion.load(path)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        source = Path(take.source)
        if not source.is_file():
            replacement, _ = QFileDialog.getOpenFileName(self, "Locate the take's Blender scene", str(source.parent),
                                                         "Blender scenes (*.blend)")
            if not replacement:
                return
            take.source = replacement
        self.open_source(take.source, take, path)

    def open_source(self, source, take=None, take_path="", preserve=False):
        source = str(Path(source).resolve())
        try:
            if not Path(source).is_file():
                raise ValueError("The Blender scene is missing.")
            executable = blender_executable(self.window.settings.get("blender_exe", ""), source)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return
        self.close_session()
        self.pages.setCurrentWidget(self.work)
        self.source, self.take_path = source, take_path
        self.take = take
        self.metadata = {}
        self.viewport.focused_control = ""
        self._pending_take = take
        self.dirty = self.dirty if preserve else False
        self.position = self.position if preserve else 0.0
        self._sent_time = self._displayed_time = self.position
        self._source_updated = False
        self.source_watcher.addPath(self.source)
        self.original.setChecked(False)
        self.cue_editor.use_take(self.take)
        self.empty.setText(f"Opening {Path(source).name} in Blender…")
        self.stage.setCurrentWidget(self.empty)
        self._status("Loading the saved scene in a private Blender process.")
        try:
            refresh = None
            if take and (preserve or take_path):
                refresh = library.refresh_model(self.window.index, take, self.window.settings)
            if refresh:
                self._status(f"Refreshing {refresh['rig']} from Design. This can take a minute…")
                self.session.start(executable, self.resources, source, refresh=refresh)
            else:
                self.session.start(executable, self.resources, source)
        except OSError as exc:
            self._failed(str(exc))

    def reload_source(self):
        if self.source and not self._job:
            self.open_source(self.source, self.take, self.take_path, preserve=True)

    def _source_changed(self, path):
        if path != self.source:
            return
        self._source_updated = True
        self._status("The Blender file changed on disk. Reload source to use the latest saved scene.")
        if Path(path).is_file() and path not in self.source_watcher.files():
            self.source_watcher.addPath(path)

    def close_session(self):
        self.pause()
        self.maker.stop()
        self._start_playing = False
        self._card = self._note = ""
        self._selected = False
        self._request = None
        self._need_frame = self._want_rock = self._take_sent = False
        self._want_meet = None
        self._length = self._script = None
        self._cast_end = 0.0
        self._known = None
        self._adding = self.cards.adding = False
        self.viewport.caption = ""
        self._draft = None
        if self.source_watcher.files():
            self.source_watcher.removePaths(self.source_watcher.files())
        self.viewport.clear_scene()
        self.session.stop()
        self._update_controls()

    def hideEvent(self, event):
        self.pause()
        self.viewport.cancel_drag()
        super().hideEvent(event)

    def _failed(self, error):
        self.pause()
        self._selected = False
        self._job = ""
        self._request = self._script = None
        self.empty.setText("Could not open the animation preview.")
        self.stage.setCurrentWidget(self.empty)
        self._update_controls()
        self._status(error)

    def _received(self, result):
        kind = result["kind"]
        if kind == "ready":
            if result.get("refreshed") is False:
                self._note = "The Design model did not match the rig. Showing the saved appearance."
            elif result.get("refreshed"):
                self._note = "Design appearance refreshed. The take keeps its motion."
            session = self._pending_take
            self._request = self.session.send("select", scene=session.scene if session else "",
                                              rig=session.rig if session else "", responsive=self.detail.currentData())
            return
        if kind == "progress" and result["serial"] == self._request:
            self._status(result["message"])
            self._reading = not self._job
            return
        if kind == "error" and not result["serial"]:
            self._failed(result["error"])
            return
        if result["serial"] != self._request:
            return
        self._request = None
        if kind == "selection":
            self._select(result)
        elif kind == "frame":
            try:
                self.viewport.receive(result, self.session.frame_data(result.get("bytes", 0)))
            except (KeyError, ValueError) as exc:
                self._failed(f"Could not display the Blender frame. {exc}")
                return
            self._displayed_time = self._sent_time
            self._shown_place = self._sent_place
            self._show_carried()
            self._over = result.get("over") or {}
            self._here = {key: result[key] for key in ("wears", "facing", "stands") if key in result}
            self._performed(result)
            if self._want_scene and self._displayed_time == self.position and not self._take_news:
                self._scene_step()
            self._offer_nearby()
            if self.stage.currentWidget() != self.viewport:
                self.stage.setCurrentWidget(self.viewport)
                self._scene_status(result.get("skipped", []))
                if self._start_playing:
                    self._start_playing = False
                    self.loop.setChecked(True)
                    self.toggle_play()
            recovery = result.get("recovery", "")
            if recovery == "released" and self._recovery_preview != recovery:
                self._status("The braced stance released to preserve the current pose.")
            self._recovery_preview = recovery
        elif kind == "spot":
            self._take_sent = False
            self._place_rock(result)
        elif kind == "meet":
            self._take_sent = False
            self._meet(result)
        elif kind == "held":
            self._thing_held(result)
        elif kind == "lifted":
            self._thing_lifted(result)
        elif kind == "exported":
            self._job = ""
            self._update_controls()
            message = f"Saved Blender performance copy to {result['path']}"
            if released := result.get("released_recovery_frames", 0):
                message += f" · Braced stance released on {released} frames"
            self._status(message)
        elif kind == "contact":
            self._job = ""
            self._complete_contact(result["contact"])
        elif kind == "error":
            if self._job:
                self._job = ""
                self._update_controls()
                self._status(result["error"])
                self._refresh_frame()
            else:
                self._failed(result["error"])
            return
        self._send_frame()

    def _select(self, result):
        self._sent_place = self._shown_place = None
        self.metadata = result
        # Switching out of Grab on a partial rig emits a mode change. Wait to
        # request its frame until the new rig, take and controls agree.
        self._selected = False
        self.viewport.character_height = self.cue_editor.height = result["height"]
        self._take_news, self._length = True, None
        self._allow_doll(not result["missing"])
        self.viewport.reach_roles = set(result["reach"])
        if self.viewport.focused_control.removeprefix(motion.BONE_PREFIX) not in result["bones"]:
            self.viewport.focused_control = ""
        if self._pending_take is None:
            self.take = motion.Take(self.source, result["scene"], result["rig"], result["first"], result["last"], result["fps"])
        else:
            self.take = self._pending_take
        self._pending_take = None
        carry, self._kept = self._kept, None
        if carry is not None and self.source == self._row_scene:        # the model was switched: it does what the other did
            self.take.cues, self.take.cuts, self.take.place = carry["cues"], carry["cuts"], carry["place"]
            self.take.still, self.take.physics = carry["still"], carry["physics"]
            self.dirty = carry["dirty"]
            self.cue_editor.use_take(self.take)
            self._note = f"{self.take.rig} plays it now. What you directed is kept"
        self._cast_end = 0.0
        self._join(result)
        self.rigs.blockSignals(True)
        self.rigs.clear()
        self.rigs.addItems(result["rigs"])
        self.rigs.setCurrentText(result["rig"])
        self.rigs.blockSignals(False)
        previous_clip = self.clip.currentData()
        self.clip.clear()
        active = 0
        for index, description in enumerate(result["clips"]):
            clip = motion.MotionClip(**description)
            self.clip.addItem(clip.action, clip)
            if clip == previous_clip or (previous_clip is None and clip.action == result["action"]):
                active = index
        if self.clip.count():
            self.clip.setCurrentIndex(active)
        self._fill_together()
        self.cue_editor.use_take(self.take)
        self._take_next_clip()
        self._selected = True
        self._mode_changed()
        self._update_controls()
        before, self._hold_next = self._hold_next, None
        new = [one for one in result.get("things", ()) if before is not None and one["name"] not in before]
        if len(new) == 1 and not new[0].get("world") and max(new[0].get("size", (9, 9))) <= 1.6:
            self._hold_thing(new[0]["name"], both=max(new[0]["size"]) >= 0.45 and not self.take.holds)      # a big one: both hands
        self._show_clock()
        self._need_frame = True

    def _allow_doll(self, allowed):
        for mode in ("grab", "pin", "push", "go", "look", "place"):
            index = self.mode.findData(mode)
            self.mode.model().item(index).setEnabled(allowed)
            self.mode.setItemData(index, "" if allowed else self._not_a_doll(), Qt.ToolTipRole)
        if not allowed and self.mode.currentData() in ("grab", "pin", "push", "go", "look", "place"):
            self.mode.setCurrentIndex(self.mode.findData("reach"))

    def _performed(self, result):
        """What Blender says about the performance besides the picture."""
        self.viewport.show_pins(self.take.cues if "duration" in result else (), self._displayed_time)
        self._show_pause(result.get("waiting") if self.viewport.editable and not self._take_news else None)
        if "duration" not in result:
            self.viewport.caption = ""
            return
        self._take_sent = False
        self._inside = result["clock"]
        self.viewport.floor = result["floor"]
        self.viewport.climb(result.get("level", 0.0))
        if self._draft is not None and "pulled" in result:
            self._draft["pulled"] = result["pulled"]        # the pull as the character felt it: this is what is kept
        if self._reading:
            self._reading = False
            self._scene_status(result.get("skipped", []))
        self.viewport.caption = _DOING.get(result["doing"], "")
        self.cue_editor.set_times(result["times"])
        if (self._length, self._cast_end) != (result["duration"], result.get("cast_end", 0.0)):
            self._length, self._cast_end = result["duration"], result.get("cast_end", 0.0)
            if not self._draft and not self._take_news and self.position > self._end():
                self.position = self._end()
                self._need_frame = True
            self._show_clock()
        if self._script is not None and not self._take_news and not self._want_rock and not self._want_meet and not self._want_scene and "rock" not in self._script:
            self._next_step(result.get("over"))
        when = result["times"].get(self._go_to)
        if when is not None and not self._take_news:
            self._go_to = ""
            self._set_position(when)

    def _show_pause(self, waiting):
        if waiting and any(cue.id == waiting[0] and cue.kind == "meet" for cue in self.take.cues):
            waiting = None                      # the other one has a say in it: Together for, in the list
        self._waiting = waiting
        for button in (self.resume_now, self.wait_more):
            button.setVisible(bool(waiting))

    def _time_pause(self, longer):
        if not self._waiting or not self.viewport.editable:
            return
        ident, settled = self._waiting
        cue = next((item for item in self.take.cues if item.id == ident), None)
        if not cue or not cue.enabled or cue.kind not in ("rock", "push", "go", "wait"):
            return
        # Use the rendered moment. During a catch the underlying run clock stands still.
        elapsed = max(0.0, self._displayed_time - settled)
        duration = min(86400.0, cue.duration + 1.0) if longer else max(0.001, elapsed)
        self.cue_editor.begin_change()
        self.take.retime_pause(cue, duration)
        self._show_pause(None)
        self.cue_editor.end_change(ident)
        if not self.playing:
            self.toggle_play()

    def _scene_status(self, skipped):
        data = self.metadata
        action = data.get("action") or "Scene animation"
        studio = " · AI Motion Studio routing" if data.get("motion_rig") == data["rig"] else ""
        missing = f" · {len(skipped)} meshes omitted. Choose Full mesh to include them." if skipped else ""
        available = {(clip["action"], clip["slot"]) for clip in data.get("clips", [])}
        unavailable = [cue.clip.action for cue in self.take.cues if cue.enabled and cue.clip
                       and (cue.clip.action, cue.clip.slot) not in available]
        if unavailable:
            missing += f" · Missing saved clip {unavailable[0]}"
        if self._source_updated:
            missing += " · Source file updated on disk"
        self._status(f"{self._card or Path(self.source).name}  ·  {data['rig']}  ·  {action}{studio}{missing}"
                     + (f"  ·  {self._note}" if self._note else ""))
        if self._say:                           # what was just done, said once the motion is read again
            self._status(self._say)
            self._say = ""

    def _change_rig(self, name):
        if not self._selected or not name or name == self.take.rig or self._job:
            return
        if any(other.rig == name for other in self.take.others):
            self._direct(name)
            return
        if not self.may_leave():
            self.rigs.blockSignals(True)
            self.rigs.setCurrentText(self.take.rig)
            self.rigs.blockSignals(False)
            return
        self.pause()
        self._selected = False
        self.viewport.clear_scene()
        self.stage.setCurrentWidget(self.empty)
        self.empty.setText(f"Opening {name}…")
        self.take_path = ""
        self.dirty = False
        self.position = 0.0
        self._update_controls()
        self._request = self.session.send("select", scene=self.take.scene, rig=name,
                                          responsive=self.detail.currentData())

    def _direct(self, name):
        """Another character of the scene is in front now. Everything goes on at the same moment."""
        playing = self.playing
        self.pause()
        self._selected, self._request, self._script, self._want_meet, self._want_scene = False, None, None, None, None
        self._pending_take = motion.directing(self.take, name)
        self._start_playing = playing
        self.viewport.focused_control = ""
        self.viewport.clear_scene()
        self.viewport.keep_view = True
        self._update_controls()
        self._request = self.session.send("select", scene=self._pending_take.scene, rig=name,
                                          responsive=self.detail.currentData())

    def _change_detail(self):
        if not self._selected or self._job:
            return
        self.pause()
        self._selected = False
        self._pending_take = self.take
        self.viewport.clear_scene()
        self.empty.setText("Updating the Blender viewport…")
        self.stage.setCurrentWidget(self.empty)
        self._status("Updating the Blender viewport…")
        self._update_controls()
        self._request = self.session.send("select", scene=self.take.scene, rig=self.take.rig,
                                          responsive=self.detail.currentData())

    def _extent(self):
        if self.take is None:
            return 0.0
        if self.original.isChecked():
            return self.take.source_duration
        length = self._length if self._length is not None and self._is_live() else self.take.duration
        return max(self.position if self._draft else 0.0, length)

    def _end(self):
        """When everybody in the scene is done."""
        return max(self._extent(), self._cast_end if self._is_live() else 0.0)

    def _show_clock(self):
        extent = self._end()
        self.scrub.blockSignals(True)
        self.scrub.setRange(0, round(extent * 1000))
        self.scrub.setValue(round(self.position * 1000))
        self.scrub.blockSignals(False)
        self.clock.setText(f"{self.position:.2f} / {extent:.2f} s")
        self._show_rig()

    def seek(self, time_seconds):
        self.pause()
        self._set_position(time_seconds)

    def _set_position(self, time_seconds):
        self.position = min(self._end(), max(0.0, time_seconds))
        self._show_clock()
        self._refresh_frame()

    def toggle_play(self):
        if not self._selected or self._job:
            return
        if self.playing:
            self.pause()
            return
        if self.position >= self._end() and not self._draft:
            self._set_position(0.0)
        self._last_clock = time.perf_counter()
        self.playing = True
        self.timer.start()
        self._update_controls()

    def pause(self):
        self.timer.stop()
        self.playing = False
        self._update_controls()

    def _tick(self):
        now = time.perf_counter()
        target = self.position + (now - self._last_clock) * self.speed.currentData()
        self._last_clock = now
        extent = self._end()
        if self._draft:
            self.position = target
            self._show_clock()
            self._refresh_frame()
        elif target >= extent and (self._take_news or self._take_sent):
            self._set_position(extent)          # what was just added can make it longer
        elif target >= extent:
            if self.loop.isChecked() and extent > 0.0:
                self._set_position(target % extent)
            else:
                self.pause()
                self._set_position(extent)
        else:
            self._set_position(target)

    def _refresh_frame(self):
        self._need_frame = True
        self._send_frame()

    def _plain_dials(self):
        """The rig controls of this moment without what the arms do to bring a thing to the ear or the mouth."""
        return {dial: value for dial, value in self.take._kept_dials(self.position).items() if abs(value) > 1e-6}

    def _send_frame(self):
        if self._want_hold or self._want_lift:
            self._need_frame = True
        if self._request is not None or not self._selected or not self._need_frame or self._job:
            return
        focus = self.viewport.focused_control.removeprefix(motion.BONE_PREFIX) if self.viewport.mode == "rotate" else ""
        if self._want_hold and self._displayed_time == self.position and not self._take_news:
            (name, side, both), self._want_hold = self._want_hold, None # with the pose that is shown now
            self._request = self.session.send("hold", thing=name, hand=side, both=both, dials=self.take.dials_at(self.position))
            return
        plain = self._plain if self._want_lift and self._plain and self._plain[0] == self._want_lift[0] else None
        self._plain = plain
        if self._want_lift and self._displayed_time == self.position and not self._take_news and (plain is None or plain[1]):
            (name, where, self._lift_sip), self._want_lift = self._want_lift, None
            self._plain = None
            hold = self.take.holds.get(name)
            if hold is None or hold.get("carried"):
                hold = {"hand": self._picked_hand(name, self.position), "carried": True} if name in self._picked_up() else None
            if hold is not None:
                self._request = self.session.send("lift", thing=name, to=where, hold=hold, time=self.position,
                                                  dials=self._plain_dials() if plain else self.take.dials_at(self.position))
                return
        if self._is_live():
            news = {}
            if self._take_news:
                self.take.pair()
                news["take"] = motion.to_dict(self.take)
                self._take_news, self._take_sent = False, True
            if self._want_rock:
                self._want_rock = False
                if self._script and "jump" in self._script:
                    news["jump"] = self._script["jump"]
                self._request = self.session.send("spot", time=self.position, size=_SLICK if self._slick else _ROCK,
                                                  slick=self._slick, **news)
                return
            if self._want_meet:
                self._request = self.session.send("meet", time=self.position, **{"with": self._want_meet["with"]}, **news)
                return
            if self._draft is not None and self._draft["kind"] not in ("rock", "push", "adjust_pin"):
                news["draft"] = {**{key: self._draft[key] for key in ("role", "kind", "value")}, "start": self._draft["began"]}
                if self._draft["kind"] == "pin":
                    news["draft"]["place"] = self._draft["place"]
            if plain:                           # once without the places this thing goes to
                plain[1] = True
                bare = {name: hold if name != plain[0] else {key: value for key, value in hold.items() if key not in ("sip", "sips", "also")}
                        for name, hold in self.take.holds.items()}
                self._request = self.session.send("frame", time=self.position, focus_bone=focus,
                                                  dials=self._plain_dials(), holds=bare, **news)
            else:
                self._request = self.session.send("frame", time=self.position, focus_bone=focus,
                                                  dials=self.take.dials_at(self.position), holds=self.take.holds, **news)
            self._sent_time = self.position
            self._sent_place = self._stands() or self._started_at()
            self._need_frame = False
            return
        frame, controls = self.take.sample(self.position, original=self.original.isChecked())
        if self._draft is not None and self._draft["kind"] not in ("rock", "push", "pin", "adjust_pin"):
            role, kind = self._draft["role"], self._draft["kind"]
            channels = controls.setdefault(role, {})
            channels[kind] = tuple(a + b for a, b in zip(channels.get(kind, motion.ZERO), self._draft["value"]))
        clips = [] if self.original.isChecked() else self.take.clip_plan(self.position)
        dials = {} if self.original.isChecked() else self.take.dials_at(self.position)
        self._request = self.session.send("frame", frame=frame, controls=controls, clips=clips, focus_bone=focus,
                                          clock=self.take.playback_time(self.position), dials=dials, moment=self.position,
                                          holds={} if self.original.isChecked() else self.take.holds)
        self._sent_time = self.position
        self._need_frame = False

    def _show_handles(self, checked):
        self.viewport.show_handles = checked
        self.viewport.update()

    def _frame(self):
        self.viewport.frame_all()
        self.viewport.update()

    def _mode_changed(self):
        self.viewport.cancel_drag()
        self.viewport.mode = self.mode.currentData()
        if self.viewport.mode != "go":
            self._seat_pick = None
        if self.viewport.mode == "rotate" and self.viewport.focused_control:
            self.help.setText(f"Drag the highlighted control for {motion.role_label(self.viewport.focused_control)}.")
        elif self.viewport.mode == "rotate":
            self.help.setText("Drag any highlighted handle to turn that body part.")
        elif self.viewport.mode == "grab":
            self.help.setText("Pull any handle during playback. Roll the wheel while holding it to pull toward you or push away.")
        elif self.viewport.mode == "pin":
            self.help.setText("Click a hand to hold it here. Drag the green ring and roll the wheel for depth. It releases beyond reach.")
        elif self.viewport.mode == "push":
            self.help.setText("Drag from a handle in the direction of the push. The character has to catch itself.")
        elif self.viewport.mode == "go":
            self.help.setText("Click on the ground, also while it plays. The character turns and goes there.")
        elif self.viewport.mode == "look":
            self.help.setText("Click on the ground. The character looks that way for a while.")
        elif self.viewport.mode == "place":
            self.help.setText("Drag the character to where it should stand, or click on the ground there. Shift-click to let it look that way.")
        elif self.viewport.mode == "translate":
            self.help.setText("Drag the hips handle to move the whole character.")
        elif self._selected and not self.viewport.reach_roles:
            self.help.setText("This rig has no exposed FK limbs for dragging. Choose Turn a body part.")
        else:
            self.help.setText("Drag a hand or foot handle. Drag the background to orbit.")
        self.viewport.update()
        self._refresh_frame()

    def _pick_control(self):
        self.pause()
        body = "Use body handles"
        bones = self.metadata.get("bones", [])
        current = self.viewport.focused_control.removeprefix(motion.BONE_PREFIX)
        names = [body, *bones]
        index = names.index(current) if current in names else 0
        choice, okay = QInputDialog.getItem(self, "Choose a rig control", "Blender bone", names, index, True)
        if not okay:
            return
        if choice not in names:
            self._status("Choose a bone from the character's saved rig.")
            return
        self._turn_bone(choice if choice != body else "")

    def _turn_bone(self, name):
        self.viewport.focused_control = f"{motion.BONE_PREFIX}{name}" if name else ""
        self.mode.setCurrentIndex(self.mode.findData("rotate"))
        self._mode_changed()

    # Advanced Rig Controls: sliders that are added to what the animation does
    def _toggle_rig(self, *_):
        self.window.settings["animation_rig_panel"] = not self.window.settings.get("animation_rig_panel", False)
        self._update_controls()

    def _pose_key(self, make=False):
        """The kept pose at this moment, if there is one. `make`: when poses are kept but none here, one is kept here."""
        keys = self.take.pose.get("keys") or []
        for key in keys:
            if abs(key["time"] - self.position) < 0.04:
                return key
        if not make or not keys:
            return None
        key = {"time": round(self.position, 3), "values": self.take.dials_at(self.position)}
        keys.append(key)
        keys.sort(key=lambda key: key["time"])
        return key

    def _set_dials(self, change, done):
        """Sliders moved. With no kept pose they hold for the whole animation; with kept poses they set the one at
        this moment, which is kept now if there was none."""
        if self.take is None or not self._selected:
            return
        pose = self.take.pose
        key = self._pose_key(make=True)
        values = key["values"] if key else pose.setdefault("base", {})
        for dial, value in change.items():
            if abs(value) < 1e-6:
                values.pop(dial, None)
            else:
                values[dial] = round(float(value), 4)
        self.dirty = True
        if done:
            self._take_news = True          # Blender needs the take for the others and for a saved copy
            self._update_controls()
        self._refresh_frame()

    def _keep_pose(self):
        if self.take is None or not self._selected:
            return
        pose = self.take.pose
        if self._pose_key():
            self._status(f"This pose is already kept at {self.position:.2f} s. Move the sliders to change it.")
            return
        self.cue_editor._remember()
        keys = pose.setdefault("keys", [])
        if keys:
            self._pose_key(make=True)
        else:                               # what held for the whole animation now comes in at this moment
            keys.append({"time": round(self.position, 3), "values": dict(pose.get("base") or {})})
            pose["base"] = {}
        self._changed()
        self._status(f"Pose kept at {self.position:.2f} s. Before it the character moves as it did, and goes over into the pose.")

    def _forget_pose(self, index):
        keys = self.take.pose.get("keys") or []
        if 0 <= index < len(keys):
            self.cue_editor._remember()
            del keys[index]
            self._changed()

    def _show_rig(self):
        if self.take is None or not self.window.settings.get("animation_rig_panel", False):
            return
        bones = self.metadata.get("bones", [])
        if self._rig_bones is not bones:
            self._rig_bones, self._rig_can = bones, animation_rig.available(bones)
        keys = [key["time"] for key in self.take.pose.get("keys") or []]
        if not keys:
            state = "What you set holds for the whole animation. Keyframe pose keeps it from this moment on instead."
        elif self._pose_key():
            state = f"A pose is kept here, at {self.position:.2f} s. The sliders change it."
        else:
            state = "Between kept poses. Moving a slider keeps a new pose at this moment."
        ready = bool(self._selected and not self._job and not self.original.isChecked())
        self.rig_panel.show_values(self.take.dials_at(self.position), self._rig_can, bones, state, keys, ready)

    def _compare(self, original):
        if self.take is not None:
            # Compare the same position in the source even when the take has a hold.
            if self._length is not None and not self.metadata.get("missing", True):
                if original:
                    self._compare_take_time, self.position = self.position, self._inside
                else:
                    self.position = self._compare_take_time
            elif original:
                self._compare_take_time = self.position
                frame, _ = self.take.sample(self.position)
                self.position = (frame - self.take.first) / self.take.fps
            else:
                self.position = self.take.performed_time(self.position, self._compare_take_time)
            self._set_position(self.position)
        self._update_controls()

    def _begin_gesture(self, role, kind):
        if kind == "pin" and (role not in ("hand_l", "hand_r") or role not in self.viewport.handles):
            return
        if kind in ("rock", "adjust_pin"):
            self.cue_editor.begin_change()
        moment = self._cue_time() if kind in motion.LIVE else self._source_time()
        self._draft = {"role": role, "kind": kind, "start": moment, "began": self._cue_time(), "playing": self.playing,
                       "value": motion.ZERO, "points": [(0.0, motion.ZERO)]}
        if kind in ("pin", "adjust_pin"):
            x, y, z = self.viewport.handles[role]
            self._draft["origin"] = self._draft["place"] = [float(x), -float(z), float(y)]

    def _move_gesture(self, value):
        if self._draft is None:
            return
        draft = self._draft
        draft["value"] = value
        if draft["kind"] in ("pin", "adjust_pin"):
            draft["place"] = [a + b * self.viewport.character_height for a, b in zip(draft["origin"], value)]
        if draft["kind"] in ("rock", "adjust_pin"):
            cue = next((cue for cue in self.take.cues if cue.id == draft["role"].partition(":")[2]), None)
            if cue:
                cue.live["place"] = draft["place"] if draft["kind"] == "adjust_pin" else [value[0], value[1], cue.live["place"][2]]
                self._take_news = True
        elapsed = self.position - draft["began"]
        if draft["playing"] and elapsed - draft["points"][-1][0] >= 1.0 / 30.0:
            draft["points"].append((elapsed, value))
        self._refresh_frame()

    def _end_gesture(self):
        draft, self._draft = self._draft, None
        if not draft:
            return
        value = draft["value"]
        if draft["kind"] in ("rock", "adjust_pin"):
            self.cue_editor.end_change(draft["role"].partition(":")[2])
            return
        if draft["kind"] == "push":
            self._add_push(draft)
            return
        if draft["kind"] == "pin":
            if self.keep.isChecked():
                role = draft["role"]
                length = max(1.0, self.position - draft["began"] + 0.3)
                self.cue_editor.add(motion.Cue("pin", draft["began"], length, f"Hold {motion.role_label(role).lower()} here",
                                               role, live={"place": draft["place"]}))
                if not draft["playing"]:
                    self._set_position(draft["began"] + 0.15)
            else:
                self._refresh_frame()
            return
        if self.keep.isChecked() and (value != motion.ZERO or len(draft["points"]) > 1):
            points = draft["points"]
            if draft["playing"] and len(draft.get("pulled", ())) > 1:
                points = [(when, tuple(place)) for when, place in draft["pulled"]]
                elapsed = points[-1][0]
            elif draft["playing"]:
                elapsed = max(0.07, self.position - draft["began"], points[-1][0] + 0.001)
                points.append((elapsed, value))
            else:
                elapsed = 0.50
                points.extend([(0.15, value), (elapsed, value)])
            settle = 0.0 if draft["kind"] == "grab" else 0.24       # a doll swings back by itself
            self.cue_editor.add(motion.Cue(draft["kind"], draft["start"], elapsed + settle,
                                          motion.role_label(draft["role"]), draft["role"], points=points))
            if not draft["playing"]:
                self._set_position(draft["began"] + 0.15)
        else:
            self._set_position(self.position)

    def _add_push(self, draft):
        push = [axis * _PUSH for axis in draft["value"]]
        if math.hypot(*push) < 0.15:
            self._set_position(self.position)
            return
        self.cue_editor.add(motion.Cue("push", self._cue_time(), 1.0, f"Push at {motion.role_label(draft['role']).lower()}",
                                       draft["role"], live={"push": push}))
        if not self.playing:
            self.toggle_play()

    def _drop_rock(self, slick=False):
        self._more_room()
        self._want_rock, self._slick = True, slick
        self._refresh_frame()

    def _more_room(self):
        """A clip that is nearly over goes on, or there would be no time left for what was just added."""
        if self._extent() - self._cue_time() < _ROOM and not any(cue.kind == "extend" and cue.enabled for cue in self.take.cues):
            self._go_further()

    def _room_for(self, seconds):
        """What is told now takes this long, a walk to somewhere for one: the take goes on for at least that."""
        short = seconds - (self._extent() - self._cue_time())
        if short <= 0.0:
            return
        room = next((cue for cue in self.take.cues if cue.kind == "extend" and cue.enabled), None)
        if room is None:
            self.cue_editor.add(motion.Cue("extend", 0.0, max(5.0, float(math.ceil(short))), "Keep going"))
        else:
            room.duration += float(math.ceil(short))
            self.dirty = self._take_news = True

    def _walk_there(self, place):
        """Room for a walk from where the character is to this place, and for what it does there."""
        hips = self.viewport.handles.get("pelvis")
        far = math.hypot(place[0] - float(hips[0]), place[1] + float(hips[2])) if hips is not None else 3.0
        self._room_for(far / (0.6 * self.viewport.character_height) + 5.0)

    def _repeat_here(self):
        """Keep the timing of a group on its own clock, including during a slowdown or pause."""
        if not self.cue_editor.repeat.isEnabled():
            return
        self._replay(self.cue_editor.selected())

    def _replay(self, cues):
        live = cues[0].kind in motion.LIVE
        start = self._cue_time() if live else self._source_time()
        copies = self._copies(cues, start)
        end = max(cue.start + cue.duration for cue in copies)
        if live and not self.metadata.get("missing") and end > self._extent():
            copies.append(motion.Cue("extend", 0.0, math.ceil(end - self._extent() + _ROOM), "Keep going"))
        self.cue_editor.add_many(copies)
        if not self.playing:
            self.toggle_play()

    @staticmethod
    def _copies(cues, start):
        copies = deepcopy(cues)
        first = copies[0].start
        groups = {}
        for cue in copies:
            cue.id = uuid4().hex
            if cue.sequence:
                cue.sequence = groups.setdefault(cue.sequence, uuid4().hex)
            cue.start = start + (cue.start - first)
            cue.enabled = True
        return copies

    def _tell(self, kind, duration, name, amount=1.0, **live):
        """The character is told to do something at this moment."""
        start = self._cue_time()
        self._more_room()
        self.cue_editor.add(motion.Cue(kind, start, duration, name, amount=amount, live=live))
        if not self.playing:
            self.toggle_play()

    def _do_together(self, index):
        chosen = self.together.itemData(index)
        self.together.setCurrentIndex(0)
        if chosen:
            act, partner = chosen
            if act == "throw":
                self._tell("gesture", animation_words.SECONDS["throw"], f"Throw at · {partner}", gesture="throw", at=partner)
                return
            if act == "throw to":
                self._tell("gesture", animation_words.SECONDS["throw"], f"Throw to · {partner}", gesture="throw", at=partner, catch=True)
                return
            self.pause()
            self._want_meet = {"act": act, "with": partner, "name": _TOGETHER[act][0], "duration": _TOGETHER[act][1]}
            self._refresh_frame()

    # ------------------------------------------------------------ parts of the animation that are left out
    def _whole_time(self):
        """The moment of the whole animation that is shown now."""
        return min(self.take.whole_duration, max(0.0, self.take.uncut(self._source_time())))

    def _mark_cut(self):
        if self.take is None:
            return
        self.pause()
        self._cut_mark = self._whole_time()
        self._status("The cut starts here. Go to where the part ends, and press Cut ends here.")

    def _end_cut(self):
        if self.take is None:
            return
        self.pause()
        if self._cut_mark is None:
            self._status("Go to where the part begins and press Cut starts here first.")
            return
        a, b = sorted((self._cut_mark, self._whole_time()))
        if b - a < 0.05:
            self._status("Go further on in the animation before you press Cut ends here.")
            return
        before = self.take.source_duration
        self.take.cuts.append({"from": round(a, 4), "to": round(b, 4), "on": True})
        if self.take.source_duration >= before - 1e-6:     # nothing would be left
            self.take.cuts.pop()
            self._status("Some of the animation has to stay. Cut a shorter part.")
            return
        self._cut_mark = None
        self._cuts_changed(f"{b - a:.1f} s are cut out. Untick the cut in the list to bring that part back.")

    def _cuts_changed(self, text):
        self.dirty = self._take_news = True
        self._fill_cuts()
        self._set_position(min(self.position, self.take.duration))
        self._say = text
        self._status(text)

    def _fill_cuts(self):
        self.cuts.blockSignals(True)
        self.cuts.clear()
        for cut in (self.take.cuts if self.take else ()):
            item = QListWidgetItem(f"{cut['from']:.1f} s to {cut['to']:.1f} s  ·  {cut['to'] - cut['from']:.1f} s cut out")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if cut.get("on", True) else Qt.Unchecked)
            self.cuts.addItem(item)
        self.cuts.blockSignals(False)
        shown = self.cuts.count() > 0
        self.cuts.setVisible(shown)
        self.cut_remove.setVisible(shown)

    def _cut_ticked(self, item):
        cut = self.take.cuts[self.cuts.row(item)]
        cut["on"] = item.checkState() == Qt.Checked
        self._cuts_changed("That part is cut out again." if cut["on"] else "That part plays again. Tick it to cut it out again.")

    def _remove_cut(self):
        row = self.cuts.currentRow() if self.cuts.currentRow() >= 0 else self.cuts.count() - 1
        if self.take is None or row < 0:
            return
        del self.take.cuts[row]
        self._cuts_changed("The cut is removed. That part plays again.")

    def _use_physics(self, on):
        """Gravity for everybody in the scene."""
        if self.take is None or self.take.physics == on:
            return
        for take in (self.take, *self.take.others):
            take.physics = on
        self.dirty = self._take_news = True
        self._refresh_frame()
        self._status("Physics is on. Choose Play with the doll, take the character by the hips or the chest and lift it. "
                     "Let go, and it falls." if on else "Physics is off.")

    def _keep_in_place(self, on):
        if self.take is None or self.take.still == on:
            return
        self.take.still = on
        self.dirty = self._take_news = True
        self._status("It stays in place now and moves on the spot." if on else "Its animation carries it along again.")
        self._refresh_frame()

    def _fill_together(self):
        """What the character can do with each of the others."""
        self._fill_cuts()
        self._fill_things()
        self.still.blockSignals(True)           # of the character that is directed now
        self.still.setChecked(bool(self.take and self.take.still))
        self.still.blockSignals(False)
        self.physics.blockSignals(True)
        self.physics.setChecked(bool(self.take and self.take.physics))
        self.physics.blockSignals(False)
        others = [other.rig for other in self.take.others] if self.take else []
        self.together.clear()
        self.together.addItem("Together…", None)
        for act in motion.TOGETHER:
            for name in others:
                label = (f"Give what it carries to {name}" if act == "give" else f"{act.capitalize()} with {name}") if len(others) > 1 else (
                    "Give what it carries" if act == "give" else act.capitalize())
                self.together.addItem(label, (act, name))
        for name in others:
            self.together.addItem(f"Throw what it carries at {name}" if len(others) > 1 else "Throw what it carries at them", ("throw", name))
            self.together.addItem(f"Throw what it carries to {name}, who catches it" if len(others) > 1
                                  else "Throw what it carries to them, who catch it", ("throw to", name))

    def _partner(self, said):
        """The other character that a sentence means."""
        names = sorted((other.rig for other in self.take.others), key=len, reverse=True)
        return next((name for name in names if name.lower() in said.lower()), names[-1] if names else "")

    def _meet(self, result):
        wanted, self._want_meet = self._want_meet, None
        script, partner = self._script, wanted["with"]
        if result["place"] is None:
            if script is not None:
                script["said"] += f" {partner} can't do that."
            else:
                self._status(f"AssetLoom does not know enough bones of {partner} for this.")
            self._refresh_frame()
            return
        live = {"act": wanted["act"], "with": partner, "place": result["place"], "line": result["line"],
                **({"fall": True} if wanted.get("fall") else {})}
        name = f"{wanted['name']} · {partner}"
        cue = motion.Cue("meet", self.position, wanted["duration"], name, amount=wanted.get("amount", 1.0), live=live)
        if script is not None:
            cue.sequence, cue.beat = script["sequence"], script["beat"]
            again, script["begun"] = script.get("begun", False), True
            script["last"].append((cue.id, name))
            self.cue_editor.add_many([cue], again=again)
            return
        self.cue_editor.add(cue)
        self._status("They walk up to each other. Drag the ring to change where they meet.")
        if not self.playing:
            self.toggle_play()

    def _feel(self, index):
        mood = self.mood.itemData(index)
        self.mood.setCurrentIndex(0)
        if mood:
            self._tell("mood", 1.0, mood.capitalize(), mood=mood)

    def _gesture(self, index):
        gesture = self.gesture.itemData(index)
        self.gesture.setCurrentIndex(0)
        if gesture in ("save_move", "load_move"):
            self.pause()
            try:
                self._move_file(gesture == "save_move")
            except (OSError, ValueError) as exc:
                self._status(str(exc))
        elif gesture == "forget_move":
            self.pause()
            self._forget_move()
        elif gesture in self._moves:
            move = self._read_move(gesture)
            if move:
                self._replay(move.cues)
        elif gesture:
            self._tell("gesture", animation_words.SECONDS.get(gesture, 1.8), gesture.capitalize(), gesture=gesture)

    def _move_file(self, saving):
        """Only the recorded cues travel between actors. No Blender scene or Action is loaded."""
        file_filter = "AssetLoom moves (*.almove)"
        if saving:
            move = motion.portable_move(self.cue_editor.selected())
            suggested = library.file_name(move.cues[0].name) + ".almove"
            path, _ = QFileDialog.getSaveFileName(self, "Save selected move", suggested, file_filter)
            if path:
                if not path.lower().endswith(".almove"):
                    path += ".almove"
                    if Path(path).exists():
                        self._status("That move exists. Select its full name to confirm replacement.")
                        return
                motion.save(move, path)
                self._remember_move(path)
            return
        path, _ = QFileDialog.getOpenFileName(self, "Perform saved move here", "", file_filter)
        if path:
            move = motion.portable_move(motion.load(path).cues)
            self._replay(move.cues)
            self._remember_move(path)

    def _register_move(self, path, label=""):
        """Remember the name without opening the user's files during startup."""
        path = os.path.abspath(path)
        name = Path(path).stem.strip()
        for key, known in self._moves.items():
            if os.path.normcase(known) == os.path.normcase(path):
                return self.gesture.itemText(self.gesture.findData(key))
        label = label or name
        number = 1
        while True:
            key = "move:" + label.casefold()
            if key not in self._moves:
                self.gesture.addItem(label, key)
                self.gesture.setItemData(self.gesture.count() - 1, path, Qt.ToolTipRole)
                self._moves[key] = path
                break
            number += 1
            label = f"{name} ({number})"
        return label

    def _save_move_names(self):
        self.window.settings["animation_moves"] = {
            self.gesture.itemText(self.gesture.findData(key)): path for key, path in self._moves.items()
        }

    def _remember_move(self, path):
        name = self._register_move(path)
        self._save_move_names()
        example = f'Use "{name}", then wave'
        self.words.setPlaceholderText(example)
        self._status(f'{name} is in Gesture. Try writing: {example}')

    def _read_move(self, key):
        path = self._moves[key]
        try:
            return motion.portable_move(motion.load(path).cues)
        except (OSError, ValueError) as exc:
            self._status(f"Cannot perform {path}. {exc} Open it again under Gesture if it moved.")
            return None

    def _forget_move(self):
        if not self._moves:
            self._status("Save a move or open one in Gesture to keep it here.")
            return
        names = [self.gesture.itemText(self.gesture.findData(key)) for key in self._moves]
        name, ok = QInputDialog.getItem(self, "Forget a move", "Remove from Gesture and keep the file on disk:",
                                        names, 0, False)
        if ok:
            key = "move:" + name.casefold()
            del self._moves[key]
            self.gesture.removeItem(self.gesture.findData(key))
            self._save_move_names()
            self.words.setPlaceholderText("Write what happens…")
            self._status(f"Removed {name} from Gesture. You can open it again at any time.")

    # what was written happens step by step: each one begins when Blender knows how long the one before takes
    def _named_thing(self, text, wanted, words):
        """The thing of the scene that the sentence speaks of: by a word of its name, or by one of `words` when there
        is only one that fits (`wanted`: "seat" or "loose")."""
        fit = [one for one in self.metadata.get("things", ())
               if ((one.get("seat") is not None or bool(one.get("seats"))) if wanted == "seat" else one.get("loose"))
               and not self.take.things.get(one["name"], {}).get("gone")]
        said = set(_name_words(text))
        for one in fit:
            parts = _name_words(one["name"])
            if _called(one["name"], said) or any(word in part for word in said & set(words) for part in parts):
                return one["name"]
        return fit[0]["name"] if len(fit) == 1 and said & set(words) else None

    def _say_pose(self, text):
        """Words for a pose of the rig controls: t-pose, fists, open hands. Returns whether it was one."""
        said = re.sub(r"[^a-z]+", " ", text.casefold()).strip()
        said = re.sub(r"^(?:he|she|it|they) |^(?:goes|stands|gets) (?:in|into) (?:a |the )?|^makes? (?:a |two )?| both hands$", "", said)
        hands = {"fist": "Fist", "fists": "Fist", "open hand": "Open", "open hands": "Open", "opens the hands": "Open",
                 "opens its hands": "Open", "opens hands": "Open", "relaxed hands": "Relaxed", "relaxes the hands": "Relaxed", "relaxes hands": "Relaxed"}
        said = re.sub(r" (?:her|his|its|their|the|an|one) ", " ", f" {said} ").strip()
        faces = {"smiles": {"face.smile": 1.0}, "smile": {"face.smile": 1.0}, "stops smiling": {"face.smile": 0.0},
                 "looks sad": {"face.smile": -1.0, "face.frown": -0.6}, "frowns": {"face.frown": -1.0, "face.smile": -0.4},
                 "closes eyes": {"face.blink": 1.0}, "eyes closed": {"face.blink": 1.0}, "opens eyes": {"face.blink": 0.0},
                 "winks": {"face.wink.l": 1.0}, "wink": {"face.wink.l": 1.0},
                 "raises eyebrows": {"face.brows": 1.0}, "raises brows": {"face.brows": 1.0}, "looks surprised": {"face.brows": 1.0, "face.jaw": 0.3},
                 "opens mouth": {"face.jaw": 0.6}, "closes mouth": {"face.jaw": 0.0},
                 "neutral face": {dial: 0.0 for dial in ("face.smile", "face.frown", "face.blink", "face.brows", "face.jaw",
                                                         "face.wink.l", "face.wink.r")}}
        if said in ("t pose", "tpose"):
            change = {"body.t_pose": 1.0}
        elif said in faces:
            change = dict(faces[said])
        elif said in ("normal pose", "reset pose", "no pose", "leaves the t pose"):
            change = {ident: 0.0 for ident in self.take.dials_at(self.position)}
        elif said in hands:
            change = {f"{dial}.{side}": animation_rig.HANDS[hands[said]].get(dial, 0.0) for side in "lr"
                      for dial, entry in animation_rig.DIALS.items() if entry["region"] == "Hands" and dial not in ("hands.wrist", "hands.own")}
        else:
            return False
        can = animation_rig.available(self.metadata.get("bones", []))
        change = {ident: value for ident, value in change.items() if ident in can}
        if not change and said != "no pose":
            self._status("This rig has no bones for that pose.")
            return True
        self.cue_editor._remember()
        self._set_dials(change, True)
        self.words.clear()
        kept = bool(self.take.pose.get("keys"))
        self._status(f"Done: {said}" + (f", kept at {self.position:.2f} s." if kept else ". It holds for the whole animation; "
                     "Keyframe pose in Advanced Rig Controls keeps it from this moment on instead."))
        return True

    # the sentences to choose from while somebody writes, see animation_sentences
    def _sentence_scene(self):
        """What is in the scene that a sentence can speak of."""
        scene = animation_sentences.Scene(moves=[self.gesture.itemText(self.gesture.findData(key)) for key in self._moves],
                                          said=self._said_before())
        if self.take is None:
            return scene
        every = [one for one in self.metadata.get("things", ()) if not self.take.things.get(one["name"], {}).get("gone")]
        scene.others = [other.rig for other in self.take.others]
        scene.had = self._in_hand_now()
        scene.held = list(dict.fromkeys([*self.take.holds, *scene.had]))
        scene.held = [name for name in scene.held if name in scene.had or not self.take.holds[name].get("carried")]
        taken = {cue.live["thing"]: take.rig for take in (self.take, *self.take.others) for cue in take.cues
                 if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")}
        scene.things = {one["name"]: f"{taken[one['name']]} picks it up already" if one["name"] in taken else "" for one in every if one.get("loose")}
        scene.seats = [one["name"] for one in every if one.get("seat") is not None or one.get("seats")]
        scene.has = set(animation_rig.available(self.metadata.get("bones", [])))
        scene.has |= {need for need, there in (("table", scene.seats and places.tables(every, self.take.things)), ("door", any(one.get("doors") for one in every)),
                                               ("stairs", any(one.get("stairs") for one in every))) if there}
        now = self._wearing()
        for one in self._wears():
            if "no" not in one:
                (scene.worn if now.get(one["name"], {}).get("state", "worn") == "worn" else scene.off).append(
                    one["kind"] if one["kind"] not in ("accessory", "piece") else re.sub(r"[,;!\n.]+", " ", one["label"]))
        scene.has |= {"dress"} & set(scene.worn)
        return scene

    def _said_before(self):
        said = self.window.settings.get("animation_said")
        return [one for one in said if isinstance(one, str)] if isinstance(said, list) else []

    def _remember_said(self, text):
        """What worked is offered again the next time, the latest first."""
        text = " ".join(text.split())
        if 2 < len(text) <= 200:
            self.window.settings["animation_said"] = [text, *(one for one in self._said_before() if one.casefold() != text.casefold())][:40]

    def _show_ideas(self):
        if self.suggest.isVisible():
            self.suggest.hide()
            return
        self.words.setFocus()
        self.suggest.browse()

    def _take_sentence(self, found):
        """A sentence of the list goes into the box. Where something is missing for it, the side menu looks for that."""
        self.words.setText(found.text)
        self.words.setFocus()
        if not found.missing:
            self._status("Press Enter or Act it out to do this from the moment that is shown.")
        elif found.search == ("other",):
            self._status("There is one character in the scene. Press Add a character… first, then Act it out.")
        elif found.search:
            self._find_in_shelf(*found.search)
            self._status(f"{found.missing} first: drag one in from the side menu, then press Act it out.")
        else:
            self._status(f"{found.missing}.")

    def _find_in_shelf(self, kind, words):
        """The side menu shows what the library has of this."""
        if not self.window.settings.get("animation_shelf", True):
            self._toggle_shelf()
        self.shelf.kind.setCurrentIndex(max(0, self.shelf.kind.findText(kind)))
        self.shelf.search.setText(words)

    def _ask_back(self, text, unknown):
        """A mistyped sentence is not acted out by half: what was probably meant is shown first. The same text once more
        does it as it is written. Returns whether it waits."""
        if not unknown or self._asked_back == text:
            self._asked_back = ""
            return False
        scene = self._sentence_scene()
        fixed = animation_sentences.spelled(text, [*scene.things, *scene.others])
        if fixed == text:
            return False
        self._asked_back = text
        self.suggest.look(text, first=True)
        self._status(f"Not understood: {'; '.join(unknown)}. Did you mean “{fixed}”? Choose it in the list, or press Enter again to do what you wrote.")
        return True

    def _act_out(self):
        self.suggest.hide()
        written = text = self.words.text()
        after = re.fullmatch(r"(.*\bpicks? up\b.+?)(?:,?\s*(?:and\s+)?then\s+|,\s*(?:and\s+)?|\s+and\s+)([^,]+?)\W*", text, flags=re.I)
        after = after if after and self._lift_kind(after[2]) else None
        if after:                               # the thing goes up once it is in the hand
            text = after[1]
        elif self.take is not None and self._selected and (self._say_pose(text) or self._say_lift(text)):
            self._remember_said(written)
            return
        ball, spoken = self._named_thing(text, "loose", ("ball", "thing", "volleyball", "football", "basketball")), None
        if ball and animation_words.opens(text):    # "opens the umbrella": read as it is written
            ball = None
        if ball:                                # its name reads as "ball" to the words
            for part in sorted({word for word in _name_words(text) if _called(ball, [word])}, key=len, reverse=True):
                spoken = spoken or next(iter(re.findall(rf"\b{re.escape(part)}\b", text, flags=re.I)), None)
                text = re.sub(rf"\b{re.escape(part)}\b", "ball", text, flags=re.I)
            text = re.sub(r"\bball(?: ball)+\b", "ball", text, flags=re.I)
        kicks = self._KICKS.fullmatch(text) if ball else None
        if kicks and (kicks[1] or not self._passes_by(ball)):   # the one that is in the scene
            partner = self._partner(kicks[1]) if kicks[1] else None
            if kicks[1] and not partner:
                self._status("There is nobody else in the scene to kick it to. Add a character… first.")
                return
            self._remember_said(written)
            self._kick(ball, partner)
            return
        text = self._opened_first(text)
        steps, unknown = animation_words.read(text, self._ball_reader(ball, self._scene_reader(text)) if ball else self._scene_reader(text))
        if self._ask_back(written, unknown):
            return
        # to the ball, then picks it up: what comes next goes there by itself
        steps = [step for step, after in zip(steps, [*steps[1:], None]) if not (
            step.kind == "scene" and step.live["use"][0] == "walk to" and not step.after and after is not None and (
                after.kind == "rock" and after.live.get("carry") or after.kind == "scene" and after.live["use"][0] == "kick"))]
        for place, step in enumerate(steps):    # what it does at the thing, it does while it stands there
            if step.kind == "scene" and step.live["use"][0] == "walk to":
                for after in steps[place + 1:]:
                    if after.kind not in ("gesture", "look") or after.live.get("gesture") in ("sit", "sit on the ground", "throw"):
                        break
                    step.live["stays"] = step.live.get("stays", 0.3) + after.after + after.duration
        if steps and not unknown:
            self._remember_said(written)
        if len(steps) == 1 and steps[0].kind == "scene" and steps[0].live["use"][0] != "kick" and not unknown and not steps[0].after:
            self._use_scene(steps[0].live["use"])
            return
        if len(steps) == 1 and steps[0].kind == "gesture" and steps[0].live.get("gesture") == "sit":
            seat = self._named_thing(text, "seat", ("chair", "seat", "bench", "sofa", "couch", "stool", "throne", "armchair"))
            if seat:                            # on the one that is in the scene
                self._sit_on(seat)
                return
        recordings = {}
        for step in steps:
            if step.kind == "move":
                key = "move:" + step.name.casefold()
                if key not in self._moves:
                    self._status(f'Open "{step.name}" in Gesture → Use saved move first.')
                    return
                if key not in recordings:
                    recordings[key] = self._read_move(key)
                    if recordings[key] is None:
                        return
                step.duration = recordings[key].duration
        if not self.take.others:
            steps = animation_words.alone(steps)
        if any(step.kind == "meet" for step in steps) and not self.take.others:
            self._status("There is nobody else in the scene. Add a character first.")
            return
        if spoken and spoken.casefold() != "ball":       # said back with the name that was written
            unknown = [re.sub(r"\bball\b", spoken, part) for part in unknown]
        not_known = f"Not understood: {'; '.join(unknown)}." if unknown else ""
        if not steps:
            self._status(not_known or "Write what the character does, for example: trips on a rock, looks around, then limps on.")
            if unknown:
                self.suggest.look(written, first=True)
            return
        self.pause()
        if not self.take.physics and any(step.kind == "scene" and step.live["use"][0] == "kick" for step in steps):
            self.physics.setChecked(True)       # without it the thing would not move
        self._script = {"steps": steps, "at": self._cue_time(), "last": [], "begin": self._cue_time(), "back": self._cue_time(), "thing": ball,
                        "said": not_known, "missed": [], "sequence": uuid4().hex, "beat": 0, "moves": recordings,
                        "then": self._lift_kind(after[2]) if after and any(step.kind == "rock" for step in steps) else None}
        self._next_step()

    def _next_step(self, over=None):
        script = self._script
        together = bool(script["steps"]) and script["steps"][0].together
        if not together:                        # what goes on at the same time ends with the last of it
            for ident, name in script["last"]:
                end = (over or {}).get(ident)
                if end is None:
                    script["missed"].append(name)
                    end = script["begin"] + 1.0
                script["at"] = max(script["at"], end - script.pop("stays", 0.0))
            script["last"] = []
        if not script["steps"]:
            self._script = None
            missed = [f"{name} did not happen in time." for name in script["missed"]]
            self._status(" ".join(filter(None, [script["said"], *missed])) or "Every step is in the list below, where you can change it.")
            if script.get("then") and not missed:
                self._then_lift = {"kind": script["then"], "at": script["back"] + 1.0, "back": script["back"], "left": 40}
                self._lift_after_pick()
                return
            if script.get("opened") and not missed and not self._lasting_lift(script["opened"][0], script["opened"][1]):
                name, at = script["opened"]
                self._then_lift = {"kind": ("up", False), "at": at, "back": script["back"], "left": 6, "name": name}
                self._lift_after_pick()
                return
            self._set_position(script["back"])
            if not self.playing:
                self.toggle_play()
            return
        step = script["steps"].pop(0)
        if not together:
            script["beat"] += 1
        at = (script["begin"] if step.together else script["at"]) + step.after
        script["begin"] = at
        need = at + step.duration + _ROOM - (self._length if self._length is not None else self._extent())
        cues = []
        if need > 0:
            room = script.get("room")
            if room is None or room not in self.take.cues:      # the one that is there already goes on: no second one
                room = script["room"] = next((one for one in self.take.cues if one.kind == "extend" and one.enabled), None)
            if room is not None and room in self.take.cues:
                room.duration += max(5.0, math.ceil(need))
            else:
                script["room"] = room = motion.Cue("extend", 0.0, max(5.0, float(math.ceil(need))), "Keep going")
                cues.append(room)
            self._take_news = True
        if step.kind == "rock":
            script["rock"] = step
            if cues:
                self.cue_editor.add_many(cues, again=script.get("begun", False))
                script["begun"] = True
            self._want_rock, self._slick = True, bool(step.live.get("slick"))
            self.position = at
            self._refresh_frame()
            return
        if step.kind == "scene":                # a door, a table: from where it is by then
            if cues:
                self.cue_editor.add_many(cues, again=script.get("begun", False))
                script["begun"] = True
            self._want_scene, self.position = step, at
            self._refresh_frame()
            return
        if step.kind == "meet":
            if cues:
                self.cue_editor.add_many(cues, again=script.get("begun", False))
                script["begun"] = True
            self._want_meet = {"act": step.live["act"], "with": self._partner(step.live["said"]), "name": step.name,
                               "duration": step.duration, "amount": step.amount, "fall": bool(step.live.get("fall"))}
            self.position = at
            self._refresh_frame()
            return
        if step.kind == "move":
            group = self._copies(script["moves"]["move:" + step.name.casefold()].cues, at)
            for part in group:
                part.sequence, part.beat = script["sequence"], script["beat"]
                script["last"].append((part.id, part.name))
            script["at"] = max(script["at"], at + step.duration)
            again, script["begun"] = script.get("begun", False), True
            self.cue_editor.add_many([*cues, *group], again=again)
            return
        live = dict(step.live)
        said = live.pop("said", None) if step.kind == "gesture" else None
        if said is not None and "side" not in live and live.get("gesture") in (*self._RELEASES, *self._WITH_IT, *self._OPENS, "switch hands"):
            words = set(_name_words(said))      # "drops the bottle": the hand that has the bottle
            named = script.get("thing") if script.get("thing") in self._picked_up() else next(
                (name for name in self._picked_up() if _called(name, words)), None)
            if named is None:                   # "drops it": what it picked up last
                had = [cue for cue in self.take.cues if cue.enabled and cue.kind == "rock" and cue.live.get("carry")
                       and cue.live.get("thing") and cue.start <= at]
                named = max(had, key=lambda cue: cue.start).live["thing"] if had else next((name for name, _ in self._given_now()), None)
            if live.get("gesture") == "switch hands":
                if named is not None:
                    live["thing"] = named
                    step.name = f"Switch hands · {named}"
                    other = next((name for name in self._in_hand_now() if name != named
                                  and self._picked_hand(name, at) != self._picked_hand(named, at)), None)
                    if other is not None:       # the other hand is full too: the two things change places
                        live["swap"] = other
                        step.name = f"Switch hands · {named} and {other}"
            elif live.get("gesture") in self._OPENS:
                if named is not None:           # the hand that has it holds it out, the other one opens it
                    live["thing"] = named
                    step.name = f"{'Open' if live['gesture'] == 'open it' else 'Close'} · {named}"
                    if live["gesture"] == "open it":        # once it is open it goes up: nobody lets an open one hang
                        script["opened"] = (named, at + animation_words.SECONDS["open it"])
                    if self._picked_hand(named, at) == "l":
                        live["side"] = "l"
            elif named is not None and self._picked_hand(named, at) == "l":
                live["side"] = "l"
        if (said is not None and self.take.others and live.get("gesture") == "throw"
                and re.search(r"\b(?:at|to|towards?)\b", said, re.I)):        # thrown at one of the others
            live["at"] = self._partner(said)
            step.name = f"Throw at · {live['at']}"
            if re.search(r"\bto\b", said, re.I) and not re.search(r"\bat\b", said, re.I):      # thrown to somebody: that one catches it
                live["catch"] = True
                step.name = f"Throw to · {live['at']}"
        cue = motion.Cue(step.kind, at, step.duration, step.name, role="chest" if step.kind == "push" else "",
                         amount=step.amount, live=live, sequence=script["sequence"], beat=script["beat"])
        again, script["begun"] = script.get("begun", False), True
        script["last"].append((cue.id, step.name))
        if (said is not None and live.get("gesture") in ("put it down", "drop it") and re.search(r"\b(?:everything|both|all|them)\b", said, re.I)
                and len({self._picked_hand(name) for name in self._picked_up()}) == 2):
            other = motion.Cue(step.kind, at, step.duration, step.name, amount=step.amount, sequence=script["sequence"], beat=script["beat"],
                               live={**live, "side": "l"} if live.get("side") != "l" else {key: value for key, value in live.items() if key != "side"})
            script["last"].append((other.id, step.name))       # a thing in each hand: both let go
            cues = [*cues, other]
        if step.obstacle:
            script["jump"] = cue.id
            self._want_rock, self._slick = True, False
        self.cue_editor.add_many([*cues, cue], again=again)

    def _scene_step(self):
        """A step of a script that uses a door or a table, now that it is known where the character is."""
        step, self._want_scene, script = self._want_scene, None, self._script
        if script is None:
            return
        use = step.live["use"]
        if (use[0] == "kick" and not use[2] and not step.live.get("ready") and not self._cant_kick(use[1])
                and self._passes_by(use[1])):   # it stops and walks up to it first
            step.live["ready"], step.after = True, 0.0
            script["steps"].insert(0, step)
            step = animation_words.Step("scene", step.name, live={"use": ("run up", use[1])})
        cue, said = self._scene_cue(step.live["use"])
        if cue is None:
            script["said"] = " ".join(filter(None, [script["said"], said]))
            self._next_step()
            return
        cues = [] if step.live["use"][0] in ("kick", "walk to", "run up") or any(one.kind == "ground" for one in self.take.cues) else [motion.Cue("ground", 0.0, 1.0, "Uses the scene's ground")]
        cue.sequence, cue.beat = script["sequence"], script["beat"]
        need = 16.0 + (self._stairs_time if on_stairs(cue) else 0.0) - ((self._length if self._length is not None else self._extent()) - self.position)      # a walk, and what it does there
        room = next((one for one in self.take.cues if one.kind == "extend" and one.enabled), None)
        if need > 0 and room is not None:
            room.duration += math.ceil(need)
        elif need > 0:
            cues.append(motion.Cue("extend", 0.0, float(math.ceil(need)), "Keep going"))
        self._take_news = True
        again, script["begun"] = script.get("begun", False), True
        script["last"].append((cue.id, cue.name))
        if step.live["use"][0] == "walk to":
            script.setdefault("before", {})[step.live["use"][1]] = cue.id
        if step.live.get("stays"):
            cue.duration = max(cue.duration, step.live["stays"])
            script["stays"] = cue.duration - 0.2
        self.cue_editor.add_many([*cues, cue], again=again)

    def _change_pace(self, step):
        start = self._cue_time()
        now = max((cue for cue in self.take.cues if cue.kind == "pace" and cue.enabled and cue.start <= start + 1e-6),
                  key=lambda cue: cue.start, default=None)
        pace = round(min(2.0, max(0.4, (now.amount if now else 1.0) + step)), 2)
        if now is not None and start - now.start < 0.4:     # pressed twice: the same change, only more of it
            self.cue_editor.begin_change()
            now.amount, now.name = pace, f"Speed {pace:.0%}"
            self.cue_editor.end_change(now.id)
        else:
            self._tell("pace", 1.0, f"Speed {pace:.0%}", pace)

    def _start_at(self, spot, turn):
        """The whole character starts at another spot, or looks another way there."""
        about = next((one for one in self.metadata.get("cast", ()) if one["rig"] == self.take.rig), None)
        if about is None:
            return
        old = self.take.place or {"from": list(about["start"][:2]), "to": list(about["start"][:2]), "turn": 0.0}
        if turn:
            x, y = spot[0] - old["to"][0], spot[1] - old["to"][1]
            place = {**old, "turn": math.remainder(math.atan2(y, x) - about["heading"], math.tau)}
        else:
            place = {**old, "to": [spot[0], spot[1]]}
        self.take.place = place
        self.dirty = self._take_news = True
        self._set_position(0.0)

    def _started_at(self):
        about = next((one for one in self.metadata.get("cast", ()) if one["rig"] == self.take.rig), None) if self.take else None
        return tuple(about["start"][:2]) if about else None

    def _carry(self, way):
        """The whole character is dragged over the ground."""
        about = next((one for one in self.metadata.get("cast", ()) if one["rig"] == self.take.rig), None)
        if about is None or self.viewport.mode != "place":
            return
        old = self.take.place or {"from": list(about["start"][:2]), "to": list(about["start"][:2]), "turn": 0.0}
        self.take.place = {**old, "to": [old["to"][0] + way[0], old["to"][1] + way[1]]}
        self.dirty = self._take_news = True
        self._show_carried()        # Blender is only asked when the mouse lets go: nothing it answers would show before

    def _stands(self):
        """Where the take lets the directed character start, or None while it starts where its animation does."""
        return tuple(self.take.place["to"]) if self.take is not None and self.take.place else None

    def _show_carried(self):
        """The picture goes with the mouse at once: Blender answers with the whole performance, which takes longer."""
        now, shown = self._stands(), self._shown_place
        if now is None or shown is None:
            return
        self.viewport.shift(self.take.rig, (now[0] - shown[0], 0.0, shown[1] - now[1]))

    def _point_at(self, place):
        if self._seat_pick:
            (name, mode), self._seat_pick = self._seat_pick, None
            self.mode.setCurrentIndex(mode)
            self._sit_on(name, near=place)
            return
        if self.viewport.mode == "place":
            self._start_at(place, self.viewport.turning)
            return
        if self.viewport.mode == "go":
            self._tell("go", 0.001, "Goes to a place", place=list(place))
            self._status("Drag the ring to send the character somewhere else. Set Waits there to let it stop.")
        else:
            x, y, z = place
            self._tell("look", 1.5, "Looks at a place", place=[x, y, z + 0.5 * self.viewport.character_height])

    def _place_rock(self, spot):
        script = self._script
        if script is not None and script.pop("jump", None):
            if spot["place"] is None:
                script["said"] += " No airborne moment found for the rock."
                self._refresh_frame()
                return
            # A cleared obstacle has no hit time. Later directions follow the landing.
            self.cue_editor.add_many([motion.Cue("rock", 0.0, 1.5, "Rock under jump",
                                                 live={"place": spot["place"], "size": spot["size"]})], again=True)
            return
        if script is not None and (step := script.pop("rock", None)):
            live, name = {"place": spot["place"], "size": spot["size"], **step.live}, step.name
            taken = any(cue.kind == "rock" and cue.live.get("thing") == script.get("thing")
                        for take in (self.take, *self.take.others) for cue in take.cues)
            if step.live.get("carry") and script.get("thing") and not taken:       # the thing of the scene that was named
                live, name = {**live, **self._thing_to_carry(script["thing"])}, f"Picks up {script['thing']}"
                self._walk_there(live["place"])  # it can lie far behind a runner: time to get to it
            cue = motion.Cue("rock", self.position if step.live.get("carry") else 0.0, step.duration, name, amount=step.amount,
                             sequence=script["sequence"], beat=script["beat"], live=live)
            again, script["begun"] = script.get("begun", False), True
            script["last"].append((cue.id, name))
            self.cue_editor.add_many([cue], again=again)
            return
        self.cue_editor.add(motion.Cue("rock", 0.0, 1.5, "Slippery spot" if self._slick else "Rock", live={
            "place": spot["place"], "size": spot["size"], **({"slick": True} if self._slick else {})}))
        self._status("Drag it to change where the character trips." if spot["hit"] else
                     "Nobody walks here soon. Drag it to where a foot passes.")
        if spot["hit"] and not self.playing:
            self.toggle_play()

    def _go_further(self):
        self.cue_editor.add(motion.Cue("extend", 0.0, 5.0, "Keep going"))

    def _use_ground(self):
        self.cue_editor.add(motion.Cue("ground", 0.0, 1.0, "Uses the scene's ground"))

    def _show_ground(self, editable):
        props = bool(self.metadata.get("props"))
        used = self.take is not None and any(cue.kind == "ground" for cue in self.take.cues)
        self.ground.setEnabled(editable and props and not used)
        self.ground.setToolTip("The feet step up and down on the stairs, ramps and other things in the scene." if props else
                               "This scene has nothing to walk on. Add it in Blender, save the scene, then reload the source.")

    def _source_time(self):
        """The moment for cues that belong to the source motion, not to the performance."""
        return self._inside if self._length is not None and self._is_live() else self._cue_time()

    def _stumble(self):
        self.cue_editor.add(motion.Cue("stumble", self._source_time(), motion.STUMBLE_DURATION, "Stumble & catch"))
        if not self.playing:
            self.toggle_play()

    def _hold(self):
        self.cue_editor.add(motion.Cue("hold", self._source_time(), 1.15, "Hold motion"))
        if not self.playing:
            self.toggle_play()

    def _cue_time(self):
        if self.playing and self._displayed_time <= self.position:
            return self._displayed_time
        return self.position

    def _clip_cue(self, reference):
        return motion.Cue("clip", self._source_time(), (reference.last - reference.first) / self.take.fps,
                          reference.action, clip=reference)

    def _continue_clip(self):
        reference = self.clip.currentData()
        if reference:
            self.cue_editor.add(self._clip_cue(reference))
            if not self.playing:
                self.toggle_play()

    def _reaction_cue(self, reference):
        duration = (reference.last - reference.first) / self.take.fps
        return motion.Cue("reaction", self._source_time(), duration, f"React with {reference.action}",
                          clip=reference, reaction=motion.Reaction())

    def _react_clip(self):
        reference = self.clip.currentData()
        if reference:
            self.cue_editor.add(self._reaction_cue(reference))
            if not self.playing:
                self.toggle_play()

    def _on_contact(self):
        self.pause()
        self.viewport.cancel_drag()
        dialog = QDialog(self)
        dialog.setWindowTitle("Cue on foot contact")
        form = QFormLayout(dialog)
        props = QComboBox()
        props.addItems(self.metadata["props"])
        form.addRow("Scene prop", props)
        reactions = QComboBox()
        assisted = len(self.metadata["props"]) > 1
        if assisted:
            reactions.addItem("Stumble, pause, and continue")
        reactions.addItem("Stumble & catch", [motion.Cue("stumble", 0.0, motion.STUMBLE_DURATION, "Stumble & catch")])
        reactions.addItem("Hold motion", [motion.Cue("hold", 0.0, 1.15, "Hold motion")])
        selected = [cue for cue in self.cue_editor.selected() if cue.kind != "recovery"]
        if len(selected) > 1:
            reactions.addItem(f"Replay {len(selected)} selected cues", selected)
        for cue in self.take.cues:
            if cue.kind in motion.ACTS:
                reactions.addItem(f"{cue.name} gesture at {cue.start:.2f} s", [cue])
        for index in range(self.clip.count()):
            reference = self.clip.itemData(index)
            reactions.addItem(f"React with {reference.action}, then resume", [self._reaction_cue(reference)])
            reactions.addItem(f"Continue with {reference.action}", [self._clip_cue(reference)])
        form.addRow("Response", reactions)
        surfaces = QComboBox()
        surface_label = QLabel("Walking surface")
        surface_label.setBuddy(surfaces)
        surfaces.setToolTip("Choose the ground or walkway that can support the character's feet.")
        form.addRow(surface_label, surfaces)

        def update_surfaces():
            visible = assisted and reactions.currentIndex() == 0
            surface_label.setVisible(visible)
            surfaces.setVisible(visible)
            previous = surfaces.currentText()
            surfaces.clear()
            surfaces.addItems([name for name in self.metadata["props"] if name != props.currentText()])
            if previous:
                surfaces.setCurrentText(previous)

        props.currentTextChanged.connect(update_surfaces)
        reactions.currentIndexChanged.connect(update_surfaces)
        update_surfaces()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Find contact")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        if assisted and reactions.currentIndex() == 0:
            self._contact_response = [motion.Cue("stumble", 0.0, motion.STUMBLE_DURATION, "Stumble & catch")]
            ground = surfaces.currentText()
        else:
            self._contact_response = deepcopy(reactions.currentData())
            ground = ""
        self._start_job("contact", "Looking for foot contact…", obstacle=props.currentText(),
                        start=self._source_time(), ground=ground)

    def _complete_contact(self, contact):
        responses, self._contact_response = self._contact_response, []
        if contact and responses:
            beginning = min(cue.start for cue in responses)
            detail = f"{contact['side'].capitalize()} foot near {contact['prop']} at source frame {contact['frame']:.2f}."
            for cue in responses:
                cue.id = uuid4().hex
                cue.start = contact["time"] + (cue.start - beginning)
                cue.enabled = True
                cue.name = f"{cue.name} at {contact['prop']}"
                cue.detail = detail
                if cue.kind == "stumble":
                    cue.contact_side = contact["side"][0] if contact["moving"] else ""
            if plan := contact.get("recovery"):
                support = motion.Recovery(plan["surface"], tuple(plan["left"]), tuple(plan["right"]), tuple(plan["shift"]))
                responses.append(motion.Cue("recovery", plan["time"], plan["duration"], f"Braced pause on {support.surface}",
                                            detail=f"Supported stance measured on {support.surface}.", recovery=support))
                detail += f" Added a braced pause on {support.surface}."
            elif "recovery" in contact:
                detail += " Added the stumble. The feet were outside reach of a braced stance on the selected surface."
            self.cue_editor.add_many(responses)
            if self._is_live():
                self._go_to = responses[0].id
            else:
                self._set_position(contact["time"])
            self._status(detail)
        else:
            self._update_controls()
            self._status("No close foot contact found from here to the end of the source motion.")

    _RELEASES = ("put it down", "drop it", "throw")
    _WITH_IT = ("swing", "hammer", "shake it")  # done with the hand that has the thing
    _OPENS = ("open it", "close it")            # an umbrella in the hand

    def _lower_before_release(self):
        """A thing that is up at the ear or mouth "from here on" comes down before it is put down, dropped, thrown or
        given away, or the arm would stay up without it."""
        if self.take is None:
            return
        picked = self._picked_up()
        hands = {"l" if cue.live.get("side") == "l" else "r" for cue in self.take.cues
                 if cue.enabled and cue.kind == "rock" and cue.live.get("carry")}
        switched = any(cue.enabled and cue.kind == "gesture" and cue.live.get("gesture") == "switch hands" for cue in self.take.cues)
        if hands == {"l"} and not switched:     # all it carries is in the left hand: that is the hand that lets go
            for cue in self.take.cues:
                if cue.kind == "gesture" and cue.live.get("gesture") in (*self._RELEASES, *self._WITH_IT) and cue.live.get("side") != "l":
                    cue.live = {**cue.live, "side": "l"}
        for name in [name for name, hold in self.take.holds.items() if isinstance(hold, dict) and hold.get("carried") and name not in picked]:
            del self.take.holds[name]           # it is not picked up any more: nothing to lift
        for thing, hold in self.take.holds.items():
            if not (isinstance(hold, dict) and hold.get("carried")):
                continue
            for span in [span for way in motion.ways(hold) for span in way.get("sips", [])]:
                if span[1] < self._LASTS:
                    continue
                ends = [cue.start for cue in self.take.cues
                        if cue.enabled and cue.start > span[0] and (
                            (cue.kind == "gesture" and cue.live.get("gesture") in self._RELEASES
                             and (cue.live.get("side") or "r") == hold.get("hand", "r"))
                            or (cue.kind == "gesture" and cue.live.get("gesture") == "switch hands" and thing in (cue.live.get("thing"), cue.live.get("swap")))
                            or (cue.kind == "gesture" and cue.live.get("gesture") == "close it" and cue.live.get("thing") == thing)
                            or (cue.kind == "meet" and cue.live.get("act") == "give" and cue.live.get("part") != "other"))]
                if ends:
                    span[1] = round(max(min(ends), span[0] + 2.0 * motion.SIP_BLEND), 3)

    def _changed(self):
        self._lower_before_release()
        self._show_pause(None)
        self.dirty = self._take_news = True
        self._fill_things()
        self.take.pair()
        self._update_controls()
        if self._draft is None and not self._is_live():
            self.position = min(self.position, self._extent())
        self._show_clock()
        self._refresh_frame()

    def _own_file(self, ending):
        """Where a take or a copy is saved by default: next to the scene, or in Documents for one made from a card."""
        if self._card and library.ours(self.source):
            documents = Path.home() / "Documents"
            return (documents if documents.is_dir() else Path.home()) / (library.file_name(self._card) + ending)
        source = Path(self.source)
        return source.with_name(source.stem + ending)

    def save_performance(self, copy_as=False):
        if self.take is None:
            return False
        self.pause()
        if self.take_path and not copy_as:
            path = self.take_path
        else:
            existing = Path(self.take_path) if self.take_path else self._own_file(".altake")
            suggested = str(existing.with_stem(existing.stem + " - Variant")) if copy_as else str(existing)
            path, _ = QFileDialog.getSaveFileName(self, "Save performance take", suggested, _FILE_FILTER)
            if not path:
                return False
            if not path.casefold().endswith(".altake"):
                path += ".altake"
        try:
            motion.save(self.take, path)
            library.hold(self.take.source)
        except (OSError, ValueError) as exc:
            self._status(str(exc))
            return False
        self.take_path, self.dirty = path, False
        self._status(f"Saved performance take to {path}")
        return True

    def export_performance(self):
        if self.take is None or not self._selected or self._job:
            return
        self.pause()
        proposed = str(self._own_file(" - Performance.blend"))
        path, _ = QFileDialog.getSaveFileName(self, "Export Blender performance copy", proposed,
                                             "Blender scenes (*.blend)")
        if not path:
            return
        if not path.casefold().endswith(".blend"):
            path += ".blend"
        destination = Path(path).resolve()
        if destination.exists():
            self._status("Choose an unused file name for the Blender performance copy.")
            return
        self._start_job("export", "Preparing the Blender performance copy…", path=str(destination))

    def _start_job(self, job, message, **options):
        self._job = job
        self._update_controls()
        self._status(message)
        cancel = self.session.cancel_file()
        cancel.unlink(missing_ok=True)
        self._request = self.session.send(job, take=motion.to_dict(self.take), cancel=str(cancel), **options)

    def _cancel_job(self):
        if self._adding:
            self.maker.stop()
            self._not_made("It was cancelled.")
        elif self.maker.running():
            self.maker.stop()
            self._choose()
            self._status("")
        elif self._job:
            self.session.cancel_file().touch()
            self._status("Cancelling the Blender operation…")
