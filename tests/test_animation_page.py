"""The Animation tab, with a stand-in for the Blender process."""
from copy import deepcopy
import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QWidget     # noqa: E402

from assetloom import animation_take as motion          # noqa: E402
from assetloom.ui.animation_page import AnimationPage   # noqa: E402


class Window(QWidget):
    settings = {}


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    window = Window()
    window.settings = {}
    page = AnimationPage(window, "")
    page.asked = []

    def send(command, **payload):
        page.asked.append((command, payload))
        return len(page.asked)
    page.session.send = send
    page.session.frame_data = lambda size: b""
    yield page
    page.dirty = False
    page.close_session()
    window.deleteLater()
    app.processEvents()


def select(page, missing=()):
    page._received({"kind": "ready", "serial": 0})
    page._received({"kind": "selection", "serial": page._request, "scene": "Scene", "rig": "Actor", "rigs": ["Actor"], "first": 1,
                    "last": 61, "fps": 30.0, "height": 1.7, "roles": [], "reach": [], "props": [], "clips": [], "bones": [],
                    "action": "Run", "motion_rig": "", "missing": list(missing)})


def answer(page, duration=2.0, clock=0.0, times=None, doing=""):
    while page._request:                            # the page can have asked for another frame meanwhile
        page._received({"kind": "frame", "serial": page._request, "handles": {"pelvis": (0, 1, 0), "chest": (0, 1.3, 0)},
                        "parts": [], "removed": [], "duration": duration, "clock": clock, "times": times or {}, "floor": 0.0,
                        "doing": doing})


def test_a_rock_makes_the_take_longer_and_shows_when_it_is_hit(page):
    select(page)
    command, payload = page.asked[-1]
    assert command == "frame" and payload["time"] == 0.0 and payload["take"]["cues"] == []
    answer(page)
    assert page._extent() == 2.0
    page.seek(0.5)
    assert "take" not in page.asked[-1][1]          # nothing changed since
    answer(page, duration=6.0, clock=0.5)
    page.rock.click()
    assert page.asked[-1][0] == "spot"
    page._received({"kind": "spot", "serial": page._request, "place": [0, -1, 0], "size": 0.12, "hit": True})
    rock, = page.take.cues
    assert rock.kind == "rock" and page.playing and page.dirty
    assert page.asked[-1][1]["take"]["cues"][0]["live"]["size"] == 0.12
    page.pause()
    answer(page, 6.0, 0.5, {rock.id: 1.25}, "catching")
    assert page._extent() == 6.0 and page.viewport.caption
    assert page.cue_editor.list.item(0).text().startswith("1.25 s")
    page._hold()                                    # belongs to the source motion, that stands at 0.5 s
    page.pause()
    assert page.take.cues[-1].start == 0.5


def test_dragging_a_rock_is_one_step_back(page):
    select(page)
    answer(page)
    rock = motion.Cue("rock", 0.0, 1.5, "Rock", live={"place": [0.0, -1.0, 0.0], "size": 0.1})
    page.cue_editor.add(rock)
    page._begin_gesture("rock:" + rock.id, "rock")
    for x in (0.1, 0.2, 0.3):
        page._move_gesture((x, -1.0, 0.0))
    page._end_gesture()
    assert page.take.cues[0].live["place"] == [0.3, -1.0, 0.0]
    page.cue_editor.undo.click()
    assert page.take.cues[0].live["place"] == [0.0, -1.0, 0.0]


def test_a_hand_can_be_held_at_a_stage_position(page):
    import numpy as np
    select(page)
    answer(page)
    page.mode.setCurrentIndex(page.mode.findData("pin"))
    answer(page)
    view = page.viewport
    view.handles["hand_l"] = np.array([1.0, 2.0, -3.0])
    assert view.can_drag("hand_l") and not view.can_drag("chest")
    page.keep.setChecked(True)
    page._begin_gesture("hand_l", "pin")
    page._move_gesture((0.10, -0.05, 0.04))
    answer(page)
    goal = [1 + 0.1 * view.character_height, 3 - 0.05 * view.character_height, 2 + 0.04 * view.character_height]
    assert page.asked[-1][1]["draft"]["place"] == goal
    page._end_gesture()
    answer(page)
    pin, = page.take.cues
    assert pin.kind == "pin" and pin.role == "hand_l" and pin.live["place"] == goal
    assert motion.from_dict(motion.to_dict(page.take)) == page.take
    key = motion.PIN_PREFIX + pin.id
    assert view.pins[key] == "hand_l" and view.can_drag(key)
    page._begin_gesture(key, "adjust_pin")
    page._move_gesture((0.0, 0.0, 0.05))
    page._end_gesture()
    answer(page)
    assert pin.live["place"][2] > goal[2]
    page.cue_editor.undo.click()
    answer(page)
    assert page.take.cues[0].live["place"] == goal
    page.cue_editor.undo.click()
    assert not page.take.cues


def test_pull_and_push_become_cues(page):
    select(page)
    answer(page)
    page._begin_gesture("chest", "grab")
    page._move_gesture((0.1, 0.0, 0.2))
    answer(page)
    assert page.asked[-1][1]["draft"]["value"] == (0.1, 0.0, 0.2)
    page._end_gesture()
    answer(page)
    page._begin_gesture("chest", "push")
    page._move_gesture((0.3, 0.0, 0.0))
    page._end_gesture()
    page.pause()
    assert [cue.kind for cue in page.take.cues] == ["grab", "push"]
    assert page.take.cues[1].live["push"][0] == pytest.approx(1.8)
    assert motion.from_dict(motion.to_dict(page.take)).cues == page.take.cues


def test_repeat_here_keeps_the_gesture_spacing_and_undoes_as_one_edit(page):
    select(page)
    answer(page)
    editor = page.cue_editor
    pull = motion.Cue("grab", 0.1, 0.5, "Chest", "chest", points=[(0.0, motion.ZERO), (0.2, (0.1, 0.0, 0.0))])
    wave = motion.Cue("gesture", 0.4, 1.2, "Wave", live={"gesture": "wave"})
    editor.add_many([pull, wave])
    answer(page)
    editor.list.selectAll()
    page.seek(1.5)
    answer(page)
    editor.repeat.click()
    page.pause()
    first, second, extra = page.take.cues[2:]
    assert first.start == 1.5 and second.start == 1.8 and extra.kind == "extend"
    assert first.points == pull.points and first.points is not pull.points
    assert first.id != pull.id and second.id != wave.id and second.live is not wave.live
    assert motion.from_dict(motion.to_dict(page.take)) == page.take
    answer(page, duration=7.0)
    editor.undo.click()
    assert page.take.cues == [pull, wave]


def test_repeat_a_recorded_hand_on_the_source_clock_during_slow_motion(page):
    select(page)
    answer(page)
    editor = page.cue_editor
    slow = motion.Cue("pace", 0.0, 1.0, "Slow", amount=0.5)
    hand = motion.Cue("reach", 0.1, 0.5, "Hand", "hand_l", points=[(0.0, motion.ZERO), (0.2, (0.1, 0.0, 0.0))])
    editor.add_many([hand, slow])
    page.seek(1.6)
    answer(page, duration=4.0, clock=0.8)
    editor.list.selectAll()
    assert not editor.repeat.isEnabled()
    editor.list.clearSelection()
    editor.list.item(1).setSelected(True)
    editor.repeat.click()
    page.pause()
    assert page.take.cues[-1].kind == "reach" and page.take.cues[-1].start == 0.8


def test_use_saved_move_in_another_take(page):
    from pathlib import Path
    import tempfile
    from unittest.mock import patch
    from PySide6.QtWidgets import QFileDialog

    select(page)
    answer(page)
    pull = motion.Cue("grab", 0.2, 0.5, "Chest", "chest", points=[(0.0, motion.ZERO), (0.2, (0.1, 0.0, 0.0))])
    page.cue_editor.add(pull)
    answer(page)
    with tempfile.TemporaryDirectory() as folder:
        file = str(Path(folder, "Chest pull.almove"))
        with patch.object(QFileDialog, "getSaveFileName", return_value=(file, "")):
            page.gesture.activated.emit(page.gesture.findData("save_move"))
        assert motion.load(file).source == ""
        page.take = motion.Take("Other.blend", "Street", "Walker", 1, 301, 60.0)
        page.cue_editor.use_take(page.take)
        page.seek(0.5)
        answer(page, duration=5.0)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(file, "")):
            page.gesture.activated.emit(page.gesture.findData("load_move"))
    page.pause()
    copy, = page.take.cues
    assert copy.start == 0.5 and copy.id != pull.id and copy.points == pull.points
    assert page.take.rig == "Walker" and page.take.fps == 60.0
    page.cue_editor.undo.click()
    assert not page.take.cues


def test_saved_move_names_survive_a_restart_and_never_replace_another_recording(page):
    import json
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from PySide6.QtWidgets import QInputDialog

    with tempfile.TemporaryDirectory() as folder:
        first, second = [Path(folder, actor, "Signal.almove") for actor in ("Walk", "Run")]
        for file, gesture in ((first, "wave"), (second, "nod")):
            file.parent.mkdir()
            motion.save(motion.portable_move([motion.Cue("gesture", 1.0, 1.5, gesture, live={"gesture": gesture})]), file)
            page._remember_move(file)
        assert page.window.settings["animation_moves"] == {"Signal": str(first), "Signal (2)": str(second)}
        with patch.object(QInputDialog, "getItem", return_value=("Signal", True)):
            page._forget_move()
        assert first.is_file() and second.is_file()
        other = Window()
        other.settings = json.loads(json.dumps(page.window.settings))
        with patch.object(motion, "load", side_effect=AssertionError("loading before a choice")):
            reopened = AnimationPage(other, "")
        assert reopened.gesture.findData("move:signal") == -1
        assert reopened._read_move("move:signal (2)").cues[0].live["gesture"] == "nod"
        second.rename(second.with_suffix(".moved"))
        assert reopened._read_move("move:signal (2)") is None
        assert "Signal.almove" in reopened.message.text()
        reopened.close_session()
        other.deleteLater()


def test_a_recorded_move_inside_a_direction_keeps_the_original_points(page):
    select(page)
    answer(page)
    pull = motion.Cue("grab", 0.2, 0.7, "Chest", "chest", points=[(0.0, motion.ZERO), (0.2, (0.1, 0.0, 0.0))])
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "Turn and pull.almove")
        motion.save(motion.portable_move([pull]), path)
        page._remember_move(path)
        page.words.setText('use "turn and pull", then wave')
        page.act.click()
    recorded = page.take.cues[-1]
    assert recorded.start == 0.0 and recorded.id != pull.id and recorded.points == pull.points
    answer_once(page, 8.0, times={recorded.id: 0.0}, over={recorded.id: 0.7})
    wave = page.take.cues[-1]
    assert wave.kind == "gesture" and wave.start == 0.7 and wave.sequence == recorded.sequence
    answer_once(page, 8.0, over={wave.id: 2.5})
    page.pause()
    page.cue_editor.undo.click()
    assert not page.take.cues
    page.words.setText('jump, then use "never recorded"')
    page.act.click()
    assert not page.take.cues and "never recorded" in page.message.text()


def test_a_character_without_known_bones_keeps_the_other_tools(page):
    select(page, ["thigh_l"])
    assert page.mode.currentData() == "reach" and not page.rock.isEnabled() and page.stumble.isEnabled()
    assert "frame" in page.asked[-1][1] and "time" not in page.asked[-1][1]


def test_unsaved_animation_work_keeps_a_restart_waiting(page):
    assert not page.unsaved()
    page.dirty = True
    assert page.unsaved()
    page.dirty, page._job = False, "export"
    assert page.unsaved()
    page._job = ""


def test_a_pull_while_playing_is_kept_as_the_character_felt_it(page):
    select(page)
    answer(page)
    page.toggle_play()
    page._begin_gesture("chest", "grab")
    page._move_gesture((0.3, 0.0, 0.0))
    page._performed({"duration": 2.0, "clock": 0.1, "times": {}, "floor": 0.0, "doing": "",
                     "pulled": [[0.0, [0, 0, 0]], [0.1, [0.2, 0, 0]], [0.4, [0.3, 0, 0]]]})
    page._end_gesture()
    page.pause()
    cue, = page.take.cues
    assert cue.points == [(0.0, (0, 0, 0)), (0.1, (0.2, 0, 0)), (0.4, (0.3, 0, 0))] and cue.duration == 0.4


def test_a_click_on_the_ground_sends_the_character_there(page):
    select(page)
    answer(page, duration=6.0)
    page.seek(1.0)
    page.mode.setCurrentIndex(page.mode.findData("go"))
    page._point_at((1.0, -2.0, 0.0))
    page.pause()
    cue = page.take.cues[-1]
    assert (cue.kind, cue.live) == ("go", {"place": [1.0, -2.0, 0.0]})
    page._begin_gesture(f"place:{cue.id}", "rock")
    page._move_gesture((3.0, 4.0, 0.0))
    page._end_gesture()
    assert page.take.cues[-1].live["place"] == [3.0, 4.0, 0.0]
    again = motion.from_dict(motion.to_dict(page.take))
    assert again.cues[-1].live == {"place": [3.0, 4.0, 0.0]}


def test_slower_twice_is_one_change_of_pace(page):
    select(page)
    answer(page, duration=60.0)
    page.slower.click()
    page.pause()
    page.slower.click()
    page.pause()
    paces = [cue for cue in page.take.cues if cue.kind == "pace"]
    assert [cue.amount for cue in paces] == [0.6]


def test_a_clip_that_is_nearly_over_goes_on(page):
    select(page)
    answer(page, duration=2.0)
    page.jump.click()
    page.wait.click()
    page.pause()
    assert sorted(cue.kind for cue in page.take.cues) == ["extend", "jump", "wait"]


def test_the_scene_ground_is_offered_once_and_only_when_there_is_one(page):
    select(page)
    answer(page)
    assert not page.ground.isEnabled()
    page.metadata["props"] = ["Stairs"]
    page._update_controls()
    page.ground.click()
    assert [cue.kind for cue in page.take.cues] == ["ground"] and not page.ground.isEnabled()
    assert motion.from_dict(motion.to_dict(page.take)).is_live


def test_jump_over_a_rock_places_the_rock_and_continues_after_landing(page):
    select(page)
    answer(page)
    page.words.setText("jump over a rock, then wave")
    page.act.click()
    while page.asked[-1][0] != "spot":
        answer_once(page)
    jump = next(cue for cue in page.take.cues if cue.kind == "jump")
    assert page.asked[-1][1]["jump"] == jump.id
    page._received({"kind": "spot", "serial": page._request, "place": [0, -1, 0], "size": 0.12})
    rock = page.take.cues[-1]
    assert rock.kind == "rock" and rock.live["place"] == [0, -1, 0]
    answer_once(page, 8.0, times={jump.id: 0.0, rock.id: None}, over={jump.id: 0.8})
    wave = page.take.cues[-1]
    assert wave.kind == "gesture" and wave.start == 0.8
    answer_once(page, 8.0, over={wave.id: 2.6})
    assert page._script is None
    page.pause()
    page.cue_editor.undo.click()
    assert not page.take.cues


def test_live_choice_times_the_recovery_from_the_displayed_stance(page):
    select(page)
    answer(page)
    pause = motion.Cue("wait", 0.4, 3.0, "Wait", sequence="a", beat=1)
    together = motion.Cue("mood", 0.4, 1.0, "Proud", live={"mood": "proud"}, sequence="a", beat=1)
    wave = motion.Cue("gesture", 4.6, 1.2, "Wave", live={"gesture": "wave"}, sequence="a", beat=2)
    separate = motion.Cue("jump", 5.0, 0.8, "Jump")
    page.cue_editor.add_many([pause, together, wave, separate])
    answer(page, duration=8.0)
    page.seek(2.2)

    def standing():
        page._received({"kind": "frame", "serial": page._request, "handles": {}, "parts": [], "removed": [],
                        "duration": 8.0, "clock": 0.5, "times": {}, "floor": 0.0, "doing": "waiting",
                        "waiting": [pause.id, 1.5]})

    standing()
    assert not page.wait_more.isHidden()
    page.wait_more.click()
    assert pause.duration == 4.0 and wave.start == 5.6
    page.pause()
    standing()
    page.resume_now.click()
    page.pause()
    assert abs(pause.duration - 0.7) < 1e-6 and abs(wave.start - 2.3) < 1e-6
    assert together.start == 0.4 and separate.start == 5.0
    assert motion.from_dict(motion.to_dict(page.take)) == page.take
    page.cue_editor.undo.click()
    page.cue_editor.undo.click()
    assert [cue.start for cue in page.take.cues] == [0.4, 0.4, 4.6, 5.0]
    assert page.take.cues[0].duration == 3.0


def test_what_is_written_happens_step_by_step_and_is_one_undo(page):
    select(page)
    answer(page)
    page.words.setText("trips on a rock, then jumps, then does a cartwheel")
    page.act.click()
    while page.asked[-1][0] != "spot":
        answer_once(page)
    page._received({"kind": "spot", "serial": page._request, "place": [0, -1, 0], "size": 0.12, "hit": True})
    rock = page.take.cues[-1]
    assert rock.kind == "rock" and page._script is not None
    answer_once(page, 12.0, times={rock.id: 1.0}, over={rock.id: 4.5})
    jump = page.take.cues[-1]
    assert jump.kind == "jump" and jump.start == 4.5
    answer_once(page, 12.0, times={rock.id: 1.0, jump.id: 4.5}, over={rock.id: 4.5, jump.id: 5.2})
    assert page._script is None and page.playing and "cartwheel" in page.message.text()
    page.pause()
    page.cue_editor.undo.click()
    assert page.take.cues == []


def answer_once(page, duration=2.0, times=None, over=None):
    page._received({"kind": "frame", "serial": page._request, "handles": {"pelvis": (0, 1, 0)}, "parts": [], "removed": [],
                    "duration": duration, "clock": 0.0, "times": times or {}, "over": over or {}, "floor": 0.0, "doing": ""})


def test_a_mood_starts_at_the_playhead(page):
    select(page)
    answer(page, duration=9.0)
    page.seek(0.5)
    page.mood.activated.emit(page.mood.findData("tired"))
    page.pause()
    cue = page.take.cues[-1]
    assert (cue.kind, cue.start, cue.live) == ("mood", 0.5, {"mood": "tired"}) and page.mood.currentIndex() == 0


def test_a_gesture_starts_at_the_playhead(page):
    select(page)
    answer(page, duration=9.0)
    page.seek(0.5)
    page.gesture.activated.emit(page.gesture.findData("bow"))
    page.pause()
    cue = page.take.cues[-1]
    assert (cue.kind, cue.start, cue.live) == ("gesture", 0.5, {"gesture": "bow"}) and page.gesture.currentIndex() == 0


def scene(page, rig="Actor", serial=None):
    """Two characters: Actor runs for 2 s and Friend walks for 3 s."""
    page._received({"kind": "selection", "serial": serial or page._request, "scene": "Scene", "rig": rig, "rigs": ["Actor", "Friend"],
                    "first": 1, "last": 61 if rig == "Actor" else 91, "fps": 30.0, "height": 1.7, "roles": [], "reach": [], "props": [],
                    "clips": [], "bones": [], "action": "Run", "motion_rig": "", "missing": [],
                    "cast": [{"rig": "Actor", "first": 1, "last": 61, "start": [0, 0, 0], "heading": 0.0},
                             {"rig": "Friend", "first": 1, "last": 91, "start": [1, 0, 0], "heading": 0.0}]})


def test_each_character_of_a_scene_is_directed_on_its_own(page):
    page._received({"kind": "ready", "serial": 0})
    scene(page)
    answer(page)
    assert [other.rig for other in page.take.others] == ["Friend"] and page.take.others[0].source_duration == 3.0
    page._tell("jump", 0.8, "Jump")
    page.pause()
    answer(page)
    page.viewport.actor_chosen.emit("Friend")
    assert page.asked[-1] == ("select", {"scene": "Scene", "rig": "Friend", "responsive": True})
    scene(page, "Friend")
    answer(page, 3.0)
    assert page.take.rig == "Friend" and page.take.cues == []
    assert page.take.others[0].cues[-1].kind == "jump"
    page._start_at((3.0, 0.0, 0.0), False)
    answer(page, 3.0)
    page._start_at((3.0, 2.0, 0.0), True)
    assert page.take.place["to"] == [3.0, 0.0] and round(page.take.place["turn"], 3) == 1.571
    page.viewport.mode = "place"
    page.viewport.carried.emit((0.5, -1.0))             # the whole character is dragged over the ground
    assert page.take.place["to"] == [3.5, -1.0] and round(page.take.place["turn"], 3) == 1.571
    page.viewport.mode = "grab"
    page.viewport.carried.emit((0.5, -1.0))
    assert page.take.place["to"] == [3.5, -1.0]
    assert motion.from_dict(motion.to_dict(page.take)) == page.take


def test_what_two_do_together_is_in_both_performances(page):
    page._received({"kind": "ready", "serial": 0})
    scene(page)
    answer(page)
    assert page.together.count() == 3 + len(motion.TOGETHER) and page.together.isEnabled()        # and throw at, throw to
    page.words.setText("hugs friend")
    page.act.click()
    while page.asked[-1][0] != "meet":
        answer_once(page)
    assert page.asked[-1][1]["with"] == "Friend"
    page._received({"kind": "meet", "serial": page._request, "place": [1, -2, 0], "line": 0.5})
    mine = page.take.cues[-1]
    its, = page.take.others[0].cues
    assert mine.id == its.id and its.live["with"] == "Actor" and mine.name == "Hug · Friend" and its.name == "Hug · Actor"
    assert its.live["place"] == mine.live["place"] and abs(abs(its.live["line"] - mine.live["line"]) - 3.14159) < 1e-3
    answer_once(page, 9.0, times={mine.id: 0.0}, over={mine.id: 6.0})
    assert page._script is None
    page.pause()
    page.cue_editor.undo.click()
    assert page.take.cues == [] and page.take.others[0].cues == []


def test_nobody_to_hug_is_said(page):
    select(page)
    answer(page)
    assert not page.together.isEnabled()
    page.words.setText("gives a hug")
    page.act.click()
    assert "Add a character" in page.message.text() and page.take.cues == []


def test_the_whole_character_is_dragged_over_the_ground(page):
    import numpy as np
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    view = page.viewport
    view.resize(800, 600)
    view.editable, view.mode, view.floor = True, "place", 0.0
    view.handles = {"pelvis": np.array([0.0, 1.0, 0.0], np.float32), "head": np.array([0.0, 1.7, 0.0], np.float32),
                    "foot_l": np.array([0.1, 0.0, 0.0], np.float32), "foot_r": np.array([-0.1, 0.0, 0.0], np.float32)}
    spots = view.projected()
    assert len(spots) == 4
    start = spots["pelvis"]
    far = []
    view.carried.connect(far.append)

    def mouse(kind, at, buttons):
        return QMouseEvent(kind, at, view.mapToGlobal(at), Qt.LeftButton, buttons, Qt.NoModifier)
    view.mousePressEvent(mouse(QEvent.MouseButtonPress, start, Qt.LeftButton))
    view.mouseMoveEvent(mouse(QEvent.MouseMove, start + QPointF(60, 0), Qt.LeftButton))
    view.mouseMoveEvent(mouse(QEvent.MouseMove, start + QPointF(120, 0), Qt.LeftButton))
    view.mouseReleaseEvent(mouse(QEvent.MouseButtonRelease, start + QPointF(120, 0), Qt.NoButton))
    assert len(far) == 2 and all(abs(x) + abs(y) > 0.05 for x, y in far)
    assert view._carry is None
    view.mode = "grab"                                  # in another mode the body is not taken along
    view.mousePressEvent(mouse(QEvent.MouseButtonPress, start, Qt.LeftButton))
    view.mouseMoveEvent(mouse(QEvent.MouseMove, start + QPointF(60, 0), Qt.LeftButton))
    view.mouseReleaseEvent(mouse(QEvent.MouseButtonRelease, start + QPointF(60, 0), Qt.NoButton))
    assert len(far) == 2


def test_the_whole_character_goes_with_the_mouse_before_blender_answers(page):
    """Dragging the whole character: the picture moves at once, and the view does not run after it."""
    import numpy as np
    from assetloom.ui.viewer import Part
    view = page.viewport
    view.resize(800, 600)
    square = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    for name, owner in (("body", "Actor"), ("other", "Friend"), ("chair", "")):
        part = Part(square.copy(), square.copy(), None, np.arange(3, dtype=np.uint32))
        part.owner = owner
        view.meshes[name] = part
    view.handles = {"pelvis": np.array([0.0, 1.0, 0.0], np.float32), "head": np.array([0.0, 1.7, 0.0], np.float32),
                    "actor:Friend": np.array([2.0, 1.8, 0.0], np.float32)}
    target = view.target.copy()
    view.shift("Actor", (0.5, 0.0, -0.25))
    view.shift("Actor", (0.75, 0.0, -0.25))             # so far from where Blender put it, not that much further
    assert np.allclose(view.meshes["body"].pos, square + (0.75, 0.0, -0.25))
    assert np.allclose(view.meshes["other"].pos, square) and np.allclose(view.meshes["chair"].pos, square)
    assert np.allclose(view.handles["pelvis"], (0.75, 1.0, -0.25)) and np.allclose(view.handles["actor:Friend"], (2.0, 1.8, 0.0))
    assert np.allclose(view.target, target)
    # Blender's answer has it there: nothing is added twice, and the view stays where it is
    frame = {"parts": [], "handles": {"pelvis": [0.75, 1.0, -0.25], "head": [0.75, 1.7, -0.25]}}
    view.receive(frame, b"")
    assert not view._shift.any() and np.allclose(view.handles["pelvis"], (0.75, 1.0, -0.25)) and np.allclose(view.target, target)
    # sideways the character stays under the mouse, whatever the height of the eye
    view._carry_level = 1.0
    from PySide6.QtCore import QPointF
    before = view.projected()["pelvis"]
    along = view._carried(before, QPointF(before.x() + 60, before.y()))
    view.shift("Actor", (along[0], 0.0, along[1]))
    assert abs(view.projected()["pelvis"].x() - (before.x() + 60)) < 1.0
    # and Blender is asked once, when the mouse lets go
    select(page)
    answer(page)
    page.metadata["cast"] = [{"rig": "Actor", "first": 1, "last": 61, "start": [0, 0, 0], "heading": 0.0}]
    page.mode.setCurrentIndex(page.mode.findData("place"))
    answer(page)
    asked = len(page.asked)
    page._carry((0.3, 0.1))
    page._carry((0.2, 0.0))
    assert len(page.asked) == asked and page.take.place["to"][0] - page.take.place["from"][0] == pytest.approx(0.5)
    view.carry_ended.emit()
    assert len(page.asked) == asked + 1 and page.asked[-1][1]["take"]["place"]["to"] == page.take.place["to"]


def test_a_part_of_the_animation_is_cut_out_brought_back_and_the_cut_removed(page):
    from PySide6.QtCore import Qt
    select(page)
    whole = page.take.whole_duration
    page._end_cut()
    assert page.take.cuts == []                         # no start yet
    page.position = 0.5
    page._mark_cut()
    page.position = 1.5
    page._end_cut()
    assert page.take.cuts == [{"from": 0.5, "to": 1.5, "on": True}] and page.take.source_duration == whole - 1.0
    assert page.cuts.count() == 1 and not page.cuts.isHidden() and page.dirty
    page.cuts.item(0).setCheckState(Qt.Unchecked)       # that part plays again
    assert page.take.cuts[0]["on"] is False and page.take.source_duration == whole
    page.cuts.item(0).setCheckState(Qt.Checked)
    assert page.take.source_duration == whole - 1.0
    page.position = 0.0
    page._mark_cut()
    page.position = page.take.source_duration
    page._end_cut()                                     # nothing would be left
    assert len(page.take.cuts) == 1
    page.cuts.setCurrentRow(0)
    page._remove_cut()
    assert page.take.cuts == [] and page.cuts.isHidden() and page.take.source_duration == whole


def test_rig_controls_go_to_blender_with_every_frame_and_a_kept_pose_comes_in_at_its_moment(page):
    """Advanced Rig Controls: what the sliders say is sent with each picture, held for the whole animation until a
    pose is kept, and Undo takes a change back."""
    select(page)
    answer(page)
    assert page.asked[-1][1]["dials"] == {}
    page.rig_button.click()
    assert page.window.settings["animation_rig_panel"]
    page.rig_panel.began.emit()
    page.rig_panel.edited.emit({"hands.grip.l": 0.7}, False)            # while the slider is held
    assert page.asked[-1][1]["dials"] == {"hands.grip.l": 0.7} and page.dirty
    answer(page)
    page.rig_panel.edited.emit({"hands.grip.l": 1.0}, True)
    assert page.take.pose == {"base": {"hands.grip.l": 1.0}}
    assert page.asked[-1][1]["take"]["pose"] == {"base": {"hands.grip.l": 1.0}}     # Blender has it for a saved copy
    answer(page)
    page.seek(1.0)
    answer(page, clock=1.0)
    page.rig_panel.keep.emit()                                          # from this moment on instead
    assert page.take.pose == {"base": {}, "keys": [{"time": 1.0, "values": {"hands.grip.l": 1.0}}]}
    answer(page, clock=1.0)
    page.seek(0.2)
    assert page.asked[-1][1]["dials"] == {}                             # before it: as the animation was
    answer(page, clock=0.2)
    page.seek(1.5)
    assert page.asked[-1][1]["dials"] == {"hands.grip.l": 1.0}
    answer(page, clock=1.5)
    page.rig_panel.began.emit()
    page.rig_panel.edited.emit({"hands.index.l": 0.5}, True)            # between kept poses: a new one is kept here
    assert [key["time"] for key in page.take.pose["keys"]] == [1.0, 1.5]
    assert page.take.pose["keys"][1]["values"] == {"hands.grip.l": 1.0, "hands.index.l": 0.5}
    answer(page, clock=1.5)
    page.cue_editor.undo.click()
    assert [key["time"] for key in page.take.pose["keys"]] == [1.0]
    page.rig_panel.forget.emit(0)
    assert page.take.pose["keys"] == []
    answer(page, clock=1.5)
    page.original.setChecked(True)                                      # Compare source: without them
    answer(page, clock=1.5)
    assert all(not payload.get("dials") for command, payload in page.asked[-2:] if command == "frame")


def test_written_words_set_a_pose_of_the_rig_controls(page):
    select(page)
    page.metadata["bones"] = ["l_upperarm", "r_upperarm"]
    answer(page)
    page.words.setText("T-pose")
    page.act.click()
    assert page.take.pose == {"base": {"body.t_pose": 1.0}} and "Not understood" not in page.message.text()
    answer(page)
    page.words.setText("makes a fist")                                  # this rig has no fingers
    page.act.click()
    assert page.take.pose == {"base": {"body.t_pose": 1.0}} and "no bones" in page.message.text()


def test_a_thing_is_held_in_a_hand_and_let_go_again(page):
    """Smart holding: Blender says where the thing sits in the hand and how far each finger closes; the take keeps it,
    every picture is asked for with it, and the sliders of the rig controls show what was set."""
    select(page)
    page.metadata["bones"] = [f"r_{f}{n}" for f in ("thumb", "index", "mid", "ring", "pinky") for n in (1, 2, 3)] + ["r_hand"]
    page.metadata["things"] = [{"name": "Water Gun", "size": [0.26, 0.06], "at": [1, 0], "mid": [0, 0], "turn": 0.0},
                               {"name": "House", "size": [9.0, 7.0], "at": [5, 5], "mid": [0, 0], "turn": 0.0}]
    page._fill_things()
    answer(page)
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Hold Water Gun in the right hand" in offered and not any("Hold House" in text for text in offered)
    page._do_thing(offered.index("Hold Water Gun in the right hand"))
    command, payload = page.asked[-1]
    assert command == "hold" and payload["thing"] == "Water Gun" and payload["hand"] == "r"
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    page._received({"kind": "held", "serial": page._request, "thing": "Water Gun",
                    "hold": {"hand": "r", "kind": "pistol", "grip": grip},
                    "dials": {"hands.own.r": 1.0, "hands.index.r": 0.4, "hands.middle.r": 0.7, "arms.elbow.r": 0.5}})
    assert page.take.holds == {"Water Gun": {"hand": "r", "kind": "pistol", "grip": grip}} and page.dirty
    assert page.take.pose["base"] == {"hands.own.r": 1.0, "hands.index.r": 0.4, "hands.middle.r": 0.7}     # no elbow on this rig
    command, payload = page.asked[-1]
    assert command == "frame" and payload["holds"] == page.take.holds and payload["take"]["holds"] == page.take.holds
    assert "by its grip in the right hand" in page.message.text()
    answer(page)
    again = motion.from_dict(motion.to_dict(page.take))
    assert again.holds == page.take.holds
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Let go of Water Gun" in offered and "Hold Water Gun in the left hand" not in offered
    page._do_thing(offered.index("Let go of Water Gun"))
    assert page.take.holds == {} and page.asked[-1][1]["holds"] == {}
    assert not page.take.pose.get("base")                               # the hand opens, the arm is the animation's again
    answer(page)
    page.cue_editor.undo.click()                                        # Undo gives it back into the hand
    assert "Water Gun" in page.take.holds
    answer(page)
    page._hold_thing("House", "l")                                      # Blender refuses what is too big
    page._received({"kind": "held", "serial": page._request, "thing": "House", "error": "This is too big to hold in a hand."})
    assert "House" not in page.take.holds and "can't be held" in page.message.text()


def test_a_thing_dropped_on_the_character_goes_into_its_hand(page):
    select(page)
    answer(page)
    page._hold_next = set()                                             # what was there before the drop: nothing
    page._pending_take = page.take
    page._received({"kind": "ready", "serial": 0})                      # Blender has loaded the thing into the scene
    page._received({"kind": "selection", "serial": page._request, "scene": "Scene", "rig": "Actor", "rigs": ["Actor"],
                    "first": 1, "last": 61, "fps": 30.0, "height": 1.7, "roles": [], "reach": [], "props": [], "clips": [],
                    "bones": [], "action": "Run", "motion_rig": "", "missing": [],
                    "things": [{"name": "Water Gun", "size": [0.26, 0.06], "at": [1, 0], "mid": [0, 0], "turn": 0.0}]})
    answer_once(page)                                                   # once the pose of this moment is shown
    assert page.asked[-1][0] == "hold" and page.asked[-1][1]["thing"] == "Water Gun" and page.asked[-1][1]["hand"] == "r"
    assert page._hold_next is None


def test_a_big_thing_is_held_with_both_hands(page):
    select(page)
    page.metadata["bones"] = [f"{s}_{f}{n}" for s in "lr" for f in ("thumb", "index", "mid", "ring", "pinky") for n in (1, 2, 3)]
    page.metadata["things"] = [{"name": "Box", "size": [0.4, 0.3], "at": [1, 0], "mid": [0, 0], "turn": 0.0},
                               {"name": "Pen", "size": [0.14, 0.01], "at": [2, 0], "mid": [0, 0], "turn": 0.0}]
    page._fill_things()
    answer(page)
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Hold Box with both hands" in offered and "Hold Pen with both hands" not in offered
    page._do_thing(offered.index("Hold Box with both hands"))
    command, payload = page.asked[-1]
    assert command == "hold" and payload["thing"] == "Box" and payload["both"] is True
    grip = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
    hold = {"hand": "r", "kind": "ball", "grip": grip, "other": {"hand": "l", "at": [0.2, 0.0, 0.1], "palm": [-1.0, 0.0, 0.0]}}
    page._received({"kind": "held", "serial": page._request, "thing": "Box", "hold": hold, "both": True,
                    "dials": {"hands.own.r": 1.0, "hands.index.r": 0.3, "hands.own.l": 1.0, "hands.index.l": 0.2}})
    assert page.take.holds["Box"]["other"]["hand"] == "l" and "with both hands" in page.message.text()
    assert motion.from_dict(motion.to_dict(page.take)).holds == page.take.holds
    answer(page)
    page._hold_thing("Pen", "l")                                        # the left hand is on the box
    assert "holds something already" in page.message.text() and page.asked[-1][0] != "hold"
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Lift Box to the mouth" in offered and "Hold Box up to look at it" in offered
    assert "Hold Box to the ear" not in offered                        # the ear takes one hand
    page._lift_thing("Box", "ear")
    assert "One hand is needed" in page.message.text() and page.asked[-1][0] != "lift"
    page._lift_thing("Box", "eyes")                                     # with both hands on it, it goes up all the same
    while page.asked[-1][0] != "lift":
        answer(page)
    assert page.asked[-1][1]["to"] == "eyes" and page.asked[-1][1]["hold"]["other"]["hand"] == "l"
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page._received({"kind": "lifted", "serial": page._request, "thing": "Box", "to": "eyes", "away": 0.02, "arm": still,
                    "aim": [0.0, 0.0, 0.1], "dials": {"arms.elbow.r": 0.8}})
    assert page.take.holds["Box"]["at"] == "eyes" and page.take.holds["Box"]["other"]["hand"] == "l"
    answer(page)
    page._lower_thing("Box")
    answer(page)
    assert not page.take.holds["Box"].get("at")
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    page._do_thing(offered.index("Let go of Box"))
    assert page.take.holds == {} and not page.take.pose.get("base")     # both hands are free again


def test_a_face_is_made_with_words(page):
    select(page)
    page.metadata["bones"] = ["l_lipcorner", "r_lipcorner", "l_cheek", "r_cheek", "l_eyelidupper", "r_eyelidupper",
                              "l_eyelidlower", "r_eyelidlower"]
    answer(page)
    assert page._say_pose("She smiles.") and page.take.pose["base"] == {"face.smile": 1.0}
    assert page._say_pose("closes her eyes") and page.take.pose["base"]["face.blink"] == 1.0
    assert page._say_pose("winks") and page.take.pose["base"]["face.wink.l"] == 1.0
    assert page._say_pose("neutral face") and not any(page.take.pose["base"].values())
    page.metadata["bones"] = ["lLipCorner", "rLipCorner"]              # a rig without lid bones
    assert page._say_pose("closes the eyes") and "no bones" in page.message.text() and not any(page.take.pose["base"].values())
    assert not page._say_pose("walks to the door")


# ------------------------------------------------------------ doors, tables and what is near
ROOM = {"name": "Room", "at": [0.0, 0.0], "turn": 0.0, "ground": 0.0, "mid": [0.0, 0.0], "seat": None, "world": True, "size": [1, 1],
        "tables": [{"name": "table", "mid": [5.0, 5.0], "size": [1.4, 0.8]}],
        "seats": [{"name": "chair", "mid": [5.0, 4.45], "front": 1.5708, "deep": 0.2, "size": [0.4, 0.4], "seat": 0.45}],
        "doors": [{"part": "leaf", "hinge": [0.5, -1.0], "way": 3.14159, "wide": 0.9, "grip": 0.8, "high": 1.0, "out": 0.05, "low": 0.0,
                   "tall": 2.0, "most": [-1.5, 1.5]}]}


def in_room(page):
    select(page)
    page.metadata["things"] = [deepcopy(ROOM)]
    page._fill_things()
    answer(page)


def test_it_offers_what_is_near_and_does_nothing_by_itself(page):
    in_room(page)
    assert [one[0] for one in page.nearby.offers] == ["Open the door", "Walk through"] and page.take.cues == []
    page.nearby.row.itemAt(2).widget().click()
    cue = next(cue for cue in page.take.cues if cue.kind == "gesture")
    assert cue.live["gesture"] == "door" and len(cue.live["door"]["through"]) == 3 and abs(cue.live["door"]["to"]) == 1.5
    assert any(cue.kind == "ground" for cue in page.take.cues) and page.playing
    page.pause()
    answer(page, 20.0)
    assert page.nearby.offers == []                 # it is at it


def test_the_door_is_closed_after_it_was_opened(page):
    in_room(page)
    page._use_scene(("door", "close"))
    assert page.take.cues == [] and "open" in page.message.text()
    page._use_scene(("door", "open"))
    page.pause()
    answer(page, 20.0)
    page.seek(10.0)
    answer(page, 20.0)
    page._use_scene(("door", "close"))
    assert [cue.live["door"]["to"] == 0.0 for cue in page.take.cues if cue.kind == "gesture"] == [False, True]


def test_hands_that_are_full_do_not_open_a_door(page):
    in_room(page)
    page.take.holds = {"Box": {"hand": "r", "other": {"hand": "l"}}}
    page._use_scene(("door", "open"))
    assert page.take.cues == [] and "Both hands" in page.message.text()


def test_the_chair_is_moved_back_from_the_table(page):
    in_room(page)
    page.words.setText("sits at the table")
    page._act_out()
    cue = next(cue for cue in page.take.cues if cue.kind == "gesture")
    back = -page.take.things["Room"]["parts"]["chair"][1]
    assert 0.1 < back < 0.8 and cue.live["seat"][1] < 4.6 and "moved back" in page.message.text()
    assert motion.from_dict(motion.to_dict(page.take)).things == page.take.things


def test_a_sentence_uses_the_door_and_then_the_table(page):
    in_room(page)
    page.words.setText("opens the door, walks through, then sits at the table and waves")
    page._act_out()
    for _ in range(12):
        if page._script is None:
            break
        answer(page, 60.0, times={}, doing="")
        page._over = {}
    names = [cue.name for cue in page.take.cues if cue.kind in ("gesture", "go")]
    assert names[:4] == ["Opens · Room", "Goes through · Room", "Sit · chair", "Wave"], names


def test_a_held_thing_is_lifted_to_the_ear_and_lowered_again(page):
    """Blender finds what the arm has to do; the take keeps what the arm did before, so that lowering gives it back."""
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder"] + [
        f"r_{f}{n}" for f in ("thumb", "index", "mid", "ring", "pinky") for n in (1, 2, 3)]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0}]
    page._fill_things()
    answer(page)
    page._hold_thing("Phone", "r")
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    page._received({"kind": "held", "serial": page._request, "thing": "Phone", "hold": {"hand": "r", "kind": "panel", "grip": grip},
                    "dials": {"hands.own.r": 1.0, "hands.index.r": 0.4, "arms.elbow.r": 0.5, "arms.forward.r": 0.3}})
    answer(page)
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Hold Phone to the ear" in offered and "Lift Phone to the mouth" in offered and "Lower Phone" not in offered
    page.words.setText("She holds the phone to her ear")
    page._act_out()
    command, payload = page.asked[-1]
    assert command == "lift" and payload["thing"] == "Phone" and payload["to"] == "ear" and payload["hold"]["hand"] == "r"
    assert payload["dials"]["arms.elbow.r"] == 0.5
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "arm": still,
                    "aim": [0.0, 0.0, 0.07, *still["r_forearm"]],
                    "dials": {"arms.elbow.r": 0.9, "arms.forward.r": 1.0, "arms.twist.r": 0.4}})
    hold = page.take.holds["Phone"]
    assert hold["arm"] == still                                         # the arm no longer swings with the animation
    # the thing's upper end, and the hand as the head saw it: the hand goes with the head
    assert hold["aim"] == [0.0, 0.0, 0.07, *still["r_forearm"]]
    assert hold["at"] == "ear" and hold["carry"] == {"arms.elbow.r": 0.5, "arms.forward.r": 0.3}
    base = page.take.pose["base"]
    assert base["arms.elbow.r"] == 0.9 and base["arms.forward.r"] == 1.0 and base["hands.index.r"] == 0.4
    assert "at the ear" in page.message.text()
    answer(page)
    again = motion.from_dict(motion.to_dict(page.take))
    assert again.holds == page.take.holds                               # a saved take knows it is lifted
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Lower Phone" in offered and "Hold Phone to the ear" not in offered
    page.words.setText("lowers it")
    page._act_out()
    base = page.take.pose["base"]
    assert "at" not in page.take.holds["Phone"] and "carry" not in page.take.holds["Phone"]
    assert "arm" not in page.take.holds["Phone"] and "aim" not in page.take.holds["Phone"]
    assert base["arms.elbow.r"] == 0.5 and base["arms.forward.r"] == 0.3 and "arms.twist.r" not in base
    answer(page)
    page.cue_editor.undo.click()                                        # Undo lifts it again
    assert page.take.holds["Phone"].get("at") == "ear" and page.take.pose["base"]["arms.elbow.r"] == 0.9
    answer(page)
    page._lift_thing("Phone", "mouth")
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "mouth",
                    "error": "The arm can't bring it to the mouth from here."})
    assert page.take.holds["Phone"]["at"] == "ear" and "stays where it is" in page.message.text()


# ------------------------------------------------------------ hats and glasses
def with_hat(page, **here):
    select(page)
    page.metadata["wears"] = [{"rig": "Actor", "name": "Hat", "label": "Hat", "kind": "hat"}, {"rig": "Someone", "name": "Cap", "label": "Cap", "kind": "hat"}]
    page._fill_things()
    answer(page, 20.0)
    page._here = {"facing": 0.0, "stands": 0.0, **here}


def test_a_hat_comes_off_only_when_it_is_picked(page):
    with_hat(page)
    page._offer_nearby()
    assert page.nearby.offers == [] and page.take.cues == []
    texts = [page.things.itemText(number) for number in range(page.things.count())]
    assert "Take off Hat" in texts and not any("Cap" in text for text in texts) and not page.things.isHidden()
    page._use_scene(("wear", "on", "Hat"))
    assert page.take.cues == [] and "on already" in page.message.text()
    page._use_scene(("wear", "down", "Hat"))
    assert page.take.cues == [] and "Take it off first" in page.message.text()
    page._do_thing(texts.index("Take off Hat"))
    cue = next(cue for cue in page.take.cues if cue.kind == "gesture")
    assert cue.live == {"gesture": "wear", "wear": {"piece": "Hat", "do": "off", "hand": "r"}}
    assert motion.from_dict(motion.to_dict(page.take)).cues[-1].live == cue.live


def test_the_hat_goes_on_the_table_or_the_floor_and_back(page):
    with_hat(page, wears={"Hat": {"state": "hand", "hand": "r"}})
    assert page._free_hands() == ("l",)
    cue, said = page._wear_cue("down")
    assert cue.live["wear"]["place"][2] == 0.0 and cue.live["wear"]["place"][0] > 0.3 and "floor" in said
    assert page._wear_cue("down", "hat", "table")[0] is None
    page.metadata["things"] = [deepcopy(ROOM)]
    page.metadata["things"][0]["tables"][0].update(mid=[1.5, 0.0], high=0.75)
    cue, said = page._wear_cue("down")
    assert cue.live["wear"]["place"][2] == 0.75 and "table" in said
    page.take.cues.append(cue)
    page._here["wears"] = {"Hat": {"state": "lies"}}
    back, _ = page._wear_cue("on")
    assert back.live["wear"] == {**cue.live["wear"], "do": "back", "hand": "r"} and back.live["seat"] == cue.live["seat"]


@pytest.mark.parametrize("text, wanted", [
    ("takes off the hat", ("wear", "off", "hat")), ("she takes her hat off", ("wear", "off", "hat")), ("removes his sunglasses", ("wear", "off", "glasses")),
    ("puts it on the table", ("wear", "down", "hat", "table")), ("lays the hat on the floor", ("wear", "down", "hat", "floor")),
    ("puts it down", ("wear", "down", "hat", None)), ("puts it back on", ("wear", "on", "hat")), ("puts on the hat", ("wear", "on", "hat")),
    ("picks it up", ("wear", "on", "hat")), ("waves", None), ("takes off running", None)])
def test_words_for_a_hat(page, text, wanted):
    with_hat(page)
    assert page._scene_reader("takes off the hat, " + text)(text) == wanted


def test_it_is_only_the_hat_when_a_hat_was_named(page):
    with_hat(page)
    assert page._scene_reader("picks up the box, puts it down")("puts it down") is None


def test_a_sip_lifts_the_held_thing_for_a_moment_and_more_sips_need_no_new_search(page):
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder"] + [
        f"r_{f}{n}" for f in ("thumb", "index", "mid", "ring", "pinky") for n in (1, 2, 3)]
    page.metadata["things"] = [{"name": "Cup", "size": [0.1, 0.1], "at": [1, 0], "mid": [0, 0], "turn": 0.0}]
    page._fill_things()
    answer(page)
    page._hold_thing("Cup", "r")
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    page._received({"kind": "held", "serial": page._request, "thing": "Cup", "hold": {"hand": "r", "kind": "handle", "grip": grip},
                    "dials": {"hands.own.r": 1.0, "arms.elbow.r": 0.4}})
    answer(page)
    assert "Take a sip from Cup here" in [page.things.itemText(i) for i in range(page.things.count())]
    page.seek(0.5)
    answer(page)
    page.position = 1.0
    page._lift_thing("Cup", "mouth", True)                              # one second before the end: the take goes on for it
    assert page._want_lift == ("Cup", "mouth", True) and any(cue.kind == "extend" for cue in page.take.cues)
    page._want_lift = None
    page.take.cues[:] = [cue for cue in page.take.cues if cue.kind != "extend"]
    answer(page)
    page.position = 0.5
    page._extent = lambda: 9.0
    page.words.setText("She takes a sip")
    page._act_out()
    if page.asked[-1][0] == "frame":            # the take without the longer end goes to Blender first
        answer_once(page, duration=9.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["to"] == "mouth"
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page._received({"kind": "lifted", "serial": page._request, "thing": "Cup", "to": "mouth", "away": 0.01, "arm": still,
                    "dials": {"arms.elbow.r": 1.0, "arms.forward.r": 0.8}})
    hold = page.take.holds["Cup"]
    assert "at" not in hold and hold["sips"] == [[0.5, 2.7]] and hold["sip"]["arm"] == still
    assert page.take.pose.get("base", {}).get("arms.elbow.r") == 0.4    # what holds for the whole animation stays
    at = page.take.dials_at
    assert at(0.4)["arms.elbow.r"] == 0.4 and "arms.forward.r" not in at(0.4)
    assert abs(at(0.8)["arms.elbow.r"] - 0.7) < 1e-6                     # half way up
    assert at(1.5)["arms.elbow.r"] == 1.0 and at(1.5)["arms.forward.r"] == 0.8 and at(1.5)["hands.own.r"] == 1.0
    assert at(2.8)["arms.elbow.r"] == 0.4
    assert motion.from_dict(motion.to_dict(page.take)).holds == page.take.holds
    answer(page)
    asked = len(page.asked)
    page.seek(1.0)
    answer(page)
    page._lift_thing("Cup", "mouth", True)
    assert "already" in page.message.text() and hold["sips"] == [[0.5, 2.7]]
    page.position = 3.0                                                 # a later moment
    page._lift_thing("Cup", "mouth", True)                              # the arm knows the way: Blender is not asked again
    assert hold["sips"] == [[0.5, 2.7], [3.0, 5.2]] and not [c for c, _ in page.asked[asked:] if c == "lift"]
    page.cue_editor.undo.click()
    assert page.take.holds["Cup"]["sips"] == [[0.5, 2.7]]
    page._fill_things()
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    page._do_thing(offered.index("No more sips from Cup"))
    assert "sips" not in page.take.holds["Cup"] and "sip" not in page.take.holds["Cup"]


def test_a_jacket_needs_both_hands_and_says_why_it_stays_on(page):
    with_hat(page)
    page.metadata["wears"] = [{"rig": "Actor", "name": "Jacket", "label": "Jacket", "kind": "jacket"}]
    assert page._scene_reader("takes off the coat")("takes off the coat") == ("wear", "off", "jacket")
    cue, _ = page._wear_cue("off", "jacket")
    assert cue.live["wear"]["do"] == "off" and cue.duration > 4
    page.take.holds = {"Box": {"hand": "l"}}
    assert page._wear_cue("off", "jacket")[0] is None
    page.take.holds = {}
    page._here["wears"] = {"Jacket": {"state": "hand", "hand": "r"}}
    assert page._wear_cue("on", "jacket")[0].live["wear"]["do"] == "on"
    page.metadata["wears"][0]["no"] = "is closed in front"
    page._fill_things()
    assert not any("Jacket" in page.things.itemText(number) for number in range(page.things.count()))
    cue, said = page._wear_cue("off", "jacket")
    assert cue is None and "closed in front" in said


def test_clothes_come_off_one_by_one_and_only_when_named(page):
    with_hat(page)
    page.metadata["wears"] = [{"rig": "Actor", "name": name, "label": name, "kind": kind} for name, kind in (
        ("Jacket", "jacket"), ("Jeans", "pants"), ("Shirt", "shirt"), ("Sneakers", "shoes"), ("Crew Socks", "socks"), ("Mittens", "gloves"))]
    for text, wanted in (("takes off the jeans", ("wear", "off", "pants")), ("pulls the t-shirt off", ("wear", "off", "shirt")), ("removes her boots", ("wear", "off", "shoes")),
                         ("takes off her top", ("wear", "off", "shirt")), ("pulls the socks off", ("wear", "off", "socks")), ("takes off his gloves", ("wear", "off", "gloves")), ("takes off the clothes", ("wear", "off", "clothes")), ("puts the shoes back on", ("wear", "on", "shoes")),
                         ("steps on top of the box", None)):
        assert page._scene_reader(text)(text) == wanted, text
    both = "takes off the jacket and then the shoes, puts them on the floor"
    assert page._scene_reader(both)("puts them on the floor") == ("wear", "down", "shoes", "floor"), "what was named last"
    cue, said = page._wear_cue("off", "clothes")
    assert cue is None and "Jeans, Shirt" in said
    for kind, first in (("pants", "Sneakers"), ("shirt", "Jacket"), ("socks", "Sneakers")):
        cue, said = page._wear_cue("off", kind)
        assert cue is None and first in said, "what is over it comes off first"
    page._here["wears"] = {"Sneakers": {"state": "lies", "at": [0.5, 0.0, 0.0]}}
    assert page._wear_cue("off", "pants")[0].live["wear"]["do"] == "off"
    page._here = {**page._here, "facing": 0.0, "stands": 0.0, "wears": {"Sneakers": {"state": "lies", "at": [0.5, 0.0, 0.0]}, "Jeans": {"state": "hand", "hand": "r"}}}
    page._person = lambda: (0.0, 0.0)
    page.viewport.character_height = 1.7
    down = page._wear_cue("down", "pants", "floor")[0].live
    assert abs(down["face"]) > 0.5, "not on top of the shoes"


def test_any_piece_comes_off_by_its_own_name(page):
    with_hat(page)
    page.metadata["wears"] = [{"rig": "Actor", "name": name, "label": label, "kind": kind} for name, label, kind in (
        ("Upscale G9 Mesh", "Upscale G9", "dress"), ("Q7", "Nightmare Wedding Earrings", "accessory"), ("Rz", "Rz 01 ArmCuffs", "cuffs"), ("Sash", "WW - Sash", "belt"), ("Jeans", "Angie Jeans", "pants"))]
    for text, wanted in (("takes off the upscale", ("wear", "off", "Upscale G9 Mesh")), ("takes off her Nightmare Wedding Earrings", ("wear", "off", "Q7")), ("removes the belt", ("wear", "off", "belt")),
                         ("takes off the Rz ArmCuffs", ("wear", "off", "Rz")), ("takes off the angie jeans", ("wear", "off", "Jeans")), ("takes off the stockings", ("wear", "off", "stockings"))):
        assert page._scene_reader(text)(text) == wanted, text
    both = "takes off the upscale and puts it on the floor"
    assert page._scene_reader(both)("puts it on the floor") == ("wear", "down", "Upscale G9 Mesh", "floor")
    assert page._wear_cue("off", "Q7")[0].live["wear"]["piece"] == "Q7"
    assert page._wear_cue("off", "stockings")[0] is None, "nothing else comes off in its place"
    cue, said = page._wear_cue("off", "pants")
    assert cue is None and "Sash" in said, "a belt is opened first"


def test_a_dress_drops_from_the_shoulders_or_goes_over_the_head(page):
    with_hat(page)
    dress = {"rig": "Actor", "name": "Gown", "label": "Gown", "kind": "dress", "way": "down"}
    page.metadata["wears"] = [dress]
    for text, wanted in (("lets the dress drop to the floor", "down"), ("she slips the dress off her shoulders", "down"), ("the dress falls to the ground", "down"),
                         ("takes the dress off over her head", "over"), ("pulls the robe off", None)):
        assert page._scene_reader(text)(text) == ("wear", "off", "dress", *([wanted] if wanted else [])), text
    cue, said = page._wear_cue("off", "dress")
    assert cue.live["wear"]["way"] == "down" and "drops" in said, "by itself, when nothing holds it at the shoulders"
    assert "way" not in page._wear_cue("off", "dress", "over")[0].live["wear"]
    page.take.cues.append(cue)
    page._here["wears"] = {"Gown": {"state": "hand", "hand": "r"}}
    assert page._scene_reader("the dress falls to the ground")("the dress falls to the ground") is None, "it is not worn any more"
    assert page._wear_cue("on", "dress")[0].live["wear"]["way"] == "up", "stepped into, and pulled up"
    del dress["way"]
    page._here["wears"] = {}
    cue, said = page._wear_cue("off", "dress", "down")
    assert "way" not in cue.live["wear"] and "over the head" in said, "a collar or sleeves hold it"


def test_a_zipper_is_opened_and_a_halter_neck_untied_first(page):
    with_hat(page)
    hoodie = {"rig": "Actor", "name": "Hoodie", "label": "Hoodie", "kind": "shirt", "way": "zip"}
    halter = {"rig": "Actor", "name": "Halter", "label": "Halter", "kind": "dress", "way": "untie"}
    page.metadata["wears"] = [hoodie, halter, {"rig": "Actor", "name": "Cap", "label": "Cap", "kind": "hat"}]
    cue, said = page._wear_cue("off", "shirt", "over")
    assert cue.live["wear"]["way"] == "zip" and "zipper" in said and cue.duration > 5.7, "never over the head, so the cap can stay"
    page.take.cues.append(cue)
    again = motion.Take.from_dict(page.take.to_dict()) if hasattr(motion.Take, "from_dict") else page.take
    assert again.cues[-1].live["wear"]["way"] == "zip"
    page._here["wears"] = {"Cap": {"state": "lies"}}
    cue, said = page._wear_cue("off", "dress")
    assert cue.live["wear"]["way"] == "untie" and "unties" in said
    page.take.cues.append(cue)
    page._here["wears"] = {"Cap": {"state": "lies"}, "Halter": {"state": "hand", "hand": "r"}, "Hoodie": {"state": "lies"}}
    assert page._wear_cue("on", "dress")[0].live["wear"]["way"] == "tie"
    assert page._way_off(hoodie, 99.0) == "zip"
    for text, wanted in (("unzips her hoodie and takes it off", "takes off her hoodie"), ("unties the dress at the neck, then slips it off", "slips off the dress"),
                         ("waves, then unzips the jacket, and pulls it off, then sits", "waves, then pulls off the jacket, then sits"), ("opens the door and takes it off", "opens the door and takes it off"),
                         ("unzips the dress in the back and lets it drop to the floor, then waves", "takes off the dress, then waves"),
                         ("unzips her hoodie", "unzips her hoodie")):
        assert page._opened_first(text) == wanted, (text, page._opened_first(text))


def test_a_dress_with_a_zipper_drops_when_it_is_open_and_is_closed_again(page):
    with_hat(page)
    page.metadata["wears"] = [{"rig": "Actor", "name": "Gown", "label": "Gown", "kind": "dress", "way": "unzip"}, {"rig": "Actor", "name": "Scuba", "label": "Scuba", "kind": "suit", "way": "backzip"},
                              {"rig": "Actor", "name": "Skirt", "label": "Skirt", "kind": "skirt", "way": "zip"}, {"rig": "Actor", "name": "Cap", "label": "Cap", "kind": "hat"}]
    page._here["wears"] = {}
    for kind, way, back in (("dress", "unzip", "zipup"), ("suit", "backzip", "backzip"), ("skirt", "zip", "zip")):
        cue, said = page._wear_cue("off", kind)
        assert cue.live["wear"]["way"] == way and "zipper" in said, "nothing of it goes over the head, so the cap can stay"
        page.take.cues.append(cue)
        again = motion.Take.from_dict(page.take.to_dict()) if hasattr(motion.Take, "from_dict") else page.take
        assert again.cues[-1].live["wear"]["way"] == way
        assert page._way_off(next(one for one in page.metadata["wears"] if one["kind"] == kind), 99.0) == back


def test_the_times_of_clothes_are_those_of_the_doll():
    from assetloom.ui import animation_scene_use as use
    text = (Path(__file__).resolve().parents[1] / "hosts/blender/animation_doll.py").read_text(encoding="utf-8")
    assert eval(re.search(r"^WEAR_LONG = (.*)$", text, re.M)[1]) == use.CLOTH_LONG


def test_a_thing_that_a_cue_picks_up_goes_to_the_ear_from_a_moment_on_and_comes_down_later(page):
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder"]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Phone"}))
    assert page._picked_up() == ["Phone"]
    page._fill_things()
    answer(page)
    assert "From here: Phone to the ear" in [page.things.itemText(i) for i in range(page.things.count())]
    page.position = 5.0
    page._displayed_time = 5.0
    page.words.setText("holds it to the ear")
    page._act_out()
    command, payload = page.asked[-1]
    assert command == "lift" and payload["hold"] == {"hand": "r", "carried": True} and payload["time"] == 5.0
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear",
                    "error": "it is not in the hand at this moment. Go to a moment after it was picked up."})
    assert "Phone" not in page.take.holds and page._then_lift["name"] == "Phone"     # it is being picked up: half a second later
    answer_once(page, duration=12.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["time"] == 5.5, page.asked[-1]
    page._then_lift = page._want_lift = None
    page.position = page._displayed_time = 5.0
    answer(page)
    page._lift_thing("Phone", "ear")
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "grip": grip,
                    "arm": {"r_forearm": grip}, "aim": [0, 0, 0.07], "dials": {"arms.elbow.r": 1.0}})
    hold = page.take.holds["Phone"]
    assert hold["carried"] and hold["grip"] == grip and hold["sip"]["where"] == "ear" and hold["sips"] == [[5.0, 100000.0]]
    assert "arms.elbow.r" not in page.take.dials_at(4.9) and page.take.dials_at(6.0)["arms.elbow.r"] == 1.0
    assert motion.from_dict(motion.to_dict(page.take)).holds == page.take.holds
    throw = motion.Cue("gesture", 7.0, 1.0, "Throw", live={"gesture": "throw"})
    page.take.cues.append(throw)                # thrown away later: the arm is down by then, by itself
    page._changed()
    assert hold["sips"] == [[5.0, 7.0]]
    page.take.cues.remove(throw)
    hold["sips"] = [[5.0, 100000.0]]
    pick = page.take.cues[-1]
    pick.enabled = False                        # not picked up any more: the arm has nothing to lift
    page._changed()
    assert "Phone" not in page.take.holds
    pick.enabled = True
    page.take.holds["Phone"] = hold
    page.position = 8.0
    page.words.setText("lowers it")
    page._act_out()
    assert hold["sips"] == [[5.0, 8.6]] and page.take.dials_at(8.0)["arms.elbow.r"] == 1.0 and "arms.elbow.r" not in page.take.dials_at(8.7)
    page.position = 9.5
    page._lift_thing("Phone", "ear")                                    # once more: Blender is not asked again
    assert hold["sips"] == [[5.0, 8.6], [9.5, 100000.0]]
    page._fill_things()
    offered = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Hold Phone in the right hand" not in offered
    page._do_thing(offered.index("Phone no longer goes to the ear or mouth"))
    assert "Phone" not in page.take.holds


def with_stairs(page, stands=0.0):
    select(page)
    page.metadata["things"] = [{"name": "Steps", "at": [1.0, 0.0], "turn": 0.0, "ground": 0.0, "mid": [0.0, 0.0], "seat": None, "world": True, "size": [1, 1],
                                "stairs": [{"low": [0.0, 0.0, 0.0], "high": [4.0, 0.0, 2.4], "steps": 14}]}]
    page._fill_things()
    answer(page)
    page._here["stands"] = stands


def test_stairs_up_and_down(page):
    with_stairs(page)
    assert [one[0] for one in page._offers()] == ["Go up the stairs"] and page.take.cues == []
    cue, said = page._scene_cue(("stairs", "up"))
    assert cue.kind == "go" and cue.live["place"] == [5.0, 0.0, 2.4] and "up the stairs" in said
    assert page._scene_cue(("stairs", "down"))[0] is None
    page._here["stands"] = 2.4
    cue, _ = page._scene_cue(("stairs", None))
    assert cue.live == {"place": [1.0, 0.0, 0.0], "via": [[5.0, 0.0, 2.4]]}
    page.take.things["Steps"] = {"gone": True}
    assert page._scene_cue(("stairs",))[0] is None


@pytest.mark.parametrize("text, use", [("climbs the stairs", "up"), ("goes up the steps", "up"), ("walks down the stairs", "down"), ("runs upstairs", "up"),
                                       ("takes the stairs", None), ("comes back downstairs", "down")])
def test_stairs_in_words(page, text, use):
    with_stairs(page)
    assert page._scene_reader(text)(text) == ("stairs", use)


def test_the_rest_of_picks_up_then_holds_it_to_the_ear_waits_until_the_thing_is_in_the_hand(page):
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder"]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    assert page._lift_kind("holds it to her ear") == ("ear", False) and page._lift_kind("takes a sip") == ("mouth", True)
    assert page._lift_kind("lifts it to the mouth") == ("mouth", False) and page._lift_kind("looks around") is None
    assert page._lift_kind("looks at the phone") == ("eyes", False) and page._lift_kind("reads it") == ("eyes", False)
    assert page._lift_kind("looks at the door") is None and page._at("eyes") == "in front of the face" and page._at("ear") == "at the ear"
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Phone"}))
    answer(page, duration=12.0)
    page._then_lift = {"kind": ("ear", False), "at": 1.0, "back": 0.0, "left": 40}
    page._lift_after_pick()
    while page.asked[-1][0] != "lift":          # the frame of that moment first, then the question
        answer_once(page, duration=12.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["time"] == 1.0
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear",
                    "error": "it is not in the hand at this moment. Go to a moment after it was picked up."})
    while page.asked[-1][0] != "lift":
        answer_once(page, duration=12.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["time"] == 1.5 and page._then_lift["left"] == 38
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "grip": grip,
                    "arm": {"r_forearm": grip}, "aim": [0, 0, 0.07], "dials": {"arms.elbow.r": 1.0}})
    assert page._then_lift is None and page.take.holds["Phone"]["sips"] == [[1.5, 100000.0]] and page.position == 0.0
    page.pause()
    page._then_lift = {"kind": ("ear", False), "at": 11.8, "back": 0.0, "left": 40}     # never in the hand: it says so
    page._lift_after_pick()
    assert page._then_lift is None and "not in the hand in time" in page.message.text()


def test_other_steps_are_no_stairs(page):
    with_stairs(page)
    assert page._scene_words("steps back") is None and page._scene_words("looks at the stairs") is None


def test_the_rig_controls_mirror_one_side_to_the_other(page):
    select(page)
    answer(page)
    panel = page.rig_panel
    panel.can = set(panel.can) | {"arms.raise.l", "arms.raise.r", "hands.grip.l", "hands.grip.r", "body.twist"}
    panel.values.update({"arms.raise.l": 0.6, "hands.grip.l": 0.8, "hands.grip.r": 0.1, "body.twist": 0.3})
    sent = []
    panel.edited.connect(lambda change, done: sent.append(change))
    panel.tabs["Hands"].setChecked(True)
    panel._mirror("l", "r", False)              # this tab only
    assert sent[-1] == {"hands.grip.r": 0.8} and panel.values["arms.raise.l"] == 0.6 and "arms.raise.r" not in sent[-1]
    panel._mirror("l", "r", True)
    assert sent[-1] == {"arms.raise.r": 0.6}
    panel.can |= {"arms.twist.l", "arms.twist.r"}
    panel.values["arms.twist.l"] = 0.4          # a twist mirrors with the other sign
    panel._mirror("l", "r", True)
    assert sent[-1] == {"arms.twist.r": -0.4}
    panel.values.update({"hands.grip.r": 0.1})
    panel._mirror("l", "r", True, True)         # swapped: the twist goes the other way
    assert sent[-1]["hands.grip.r"] == 0.8 and sent[-1]["hands.grip.l"] == 0.1 and sent[-1]["body.twist"] == -0.3
    assert panel._amount(["arms.elbow.l"], 50) == "70°" and panel._amount(["arms.raise.l", "arms.raise.r"], -100) == "-95°"
    assert panel._amount(["hands.grip.l"], 80) == "80%" and panel._amount(["body.t_pose"], 100) == "100%"     # several joints
    panel.tabs["Arms"].setChecked(True)
    panel._build()
    panel._typed("arms.elbow", 70.0)            # typed in degrees: half of its 140
    assert sent[-1] == {"arms.elbow.l": 0.5}
    panel._typed("arms.elbow", 400.0)           # never past the end of the slider
    assert sent[-1] == {"arms.elbow.l": 1.0}
    count = len(sent)
    panel.values.update({"body.twist": 0.0, "hands.grip.l": 0.8, "arms.elbow.r": 1.0})
    panel._mirror("l", "r", True)               # nothing differs: nothing is sent
    assert len(sent) == count


def test_a_thing_that_the_left_hand_picks_up_is_lifted_and_let_go_with_that_hand(page):
    select(page)
    page.metadata["bones"] = ["l_hand", "l_upperarm", "l_forearm", "l_shoulder"]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "side": "l", "thing": "Phone"}))
    page._fill_things()
    answer(page)
    again = motion.from_dict(motion.to_dict(page.take))
    assert again.cues[-1].live["side"] == "l"                           # a saved take knows the hand
    assert page._picked_hand("Phone") == "l"
    page.position = 5.0
    page._displayed_time = 5.0
    page.words.setText("holds it to the ear")
    page._act_out()
    assert page.asked[-1][0] == "lift" and page.asked[-1][1]["hold"] == {"hand": "l", "carried": True}
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    still = {"l_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "arm": still,
                    "aim": [0.0, 0.0, 0.07], "grip": grip, "dials": {"arms.elbow.l": 0.9}})
    assert page.take.holds["Phone"]["hand"] == "l" and page.take.holds["Phone"]["sips"][0][1] == page._LASTS
    page.take.cues.append(motion.Cue("gesture", 8.0, 1.8, "Throw", live={"gesture": "throw"}))
    page._changed()
    assert page.take.cues[-1].live["side"] == "l"                       # the hand that has it throws it
    assert page.take.holds["Phone"]["sips"][0][1] == 8.0                # and the arm comes down before


def test_with_a_thing_in_each_hand_the_one_that_is_named_is_let_go(page):
    select(page)
    page.metadata["things"] = [{"name": name, "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}
                               for name in ("Phone", "Water Bottle")]
    page._extent = lambda: 12.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Phone"}))
    page.take.cues.append(motion.Cue("rock", 2.0, 1.5, "Picks up Water Bottle",
                                     live={"place": [2.0, 0.0, 0.0], "size": 0.05, "carry": True, "side": "l", "thing": "Water Bottle"}))
    page._fill_things()
    for at, words, side in ((6.0, "drops the bottle", "l"), (8.0, "throws the phone", None), (9.0, "drops it", "l"),
                            (1.0, "drops it", None)):      # the last one names nothing: what was picked up last by then
        page.position = page._displayed_time = at
        page.words.setText(words)
        page._act_out()
        answer(page)
        let = [cue for cue in page.take.cues if cue.kind == "gesture"][-1]
        assert let.live.get("side") == side and "said" not in let.live, (words, let.live)
    page.position = page._displayed_time = 10.0
    page.words.setText("drops everything")
    page._act_out()
    answer(page)
    both = [cue for cue in page.take.cues if cue.kind == "gesture" and cue.start == 10.0]
    assert sorted(cue.live.get("side", "r") for cue in both) == ["l", "r"], [cue.live for cue in both]


def test_a_thing_is_known_by_a_short_word_of_its_name_and_said_back_by_it(page):
    select(page)
    page.metadata["things"] = [{"name": "Coffee Mug", "size": [0.1, 0.1], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True},
                               {"name": "Claw Hammer", "size": [0.3, 0.1], "at": [2, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    page._fill_things()
    assert page._named_thing("picks up the mug", "loose", ()) == "Coffee Mug"
    assert page._named_thing("picks up the thing for her", "loose", ()) is None         # "the", "for", "her" name nothing
    page.words.setText("juggles the hammer")
    page._act_out()
    assert page.message.text() == "Not understood: juggles the hammer.", page.message.text()


def test_a_thing_is_known_by_the_end_of_its_name_and_it_is_the_one_in_the_hand_now(page):
    from assetloom.ui.animation_page import _called
    assert _called("Smartphone", ["phone"]) and _called("Flashlight 2", ["light"]) and _called("Coffee Mug", ["mug"])
    assert not _called("Smartphone", ["one"]) and not _called("Claw Hammer", ["ham"])       # no short ends, no beginnings
    select(page)
    page.metadata["things"] = [{"name": "Smartphone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True},
                               {"name": "Claw Hammer", "size": [0.3, 0.1], "at": [2, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 20.0
    page._fill_things()
    assert page._named_thing("picks up the phone", "loose", ()) == "Smartphone"
    for name, start in (("Claw Hammer", 0.0), ("Smartphone", 6.0)):
        page.take.cues.append(motion.Cue("rock", start, 1.5, f"Picks up {name}",
                                         live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": name}))
    page.take.cues.append(motion.Cue("gesture", 4.0, 1.0, "Put it down", live={"gesture": "put it down"}))
    page.position = 3.0
    assert page._in_hand_now() == ["Claw Hammer"]
    page.position = 5.0                         # put down again: nothing is in the hand
    assert page._in_hand_now() == []
    page.position = 9.0                         # "it" is the phone now, not the hammer that was picked up first
    assert page._in_hand_now() == ["Smartphone"]


def test_a_thing_that_both_hands_carry_stays_in_front_of_the_body_and_the_page_says_so(page):
    select(page)
    page.metadata["things"] = [{"name": "Volleyball", "size": [0.2, 0.2], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Volleyball",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.22, "carry": True, "thing": "Volleyball"}))
    page._fill_things()
    answer(page)
    page.position = page._displayed_time = 5.0
    page.words.setText("holds the ball over the head")
    page._act_out()
    if page.asked[-1][0] == "frame":
        answer_once(page, duration=12.0)
    assert page.asked[-1][0] == "lift"
    page._received({"kind": "lifted", "serial": page._request, "thing": "Volleyball", "to": "up", "error": "both hands carry it."})
    assert page._then_lift is None and "Volleyball" not in page.take.holds
    assert "with both hands" in page.message.text() and "over the head" in page.message.text(), page.message.text()


def test_a_picked_up_thing_goes_from_one_place_to_another(page):
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder"]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 12.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Phone"}))
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page.take.holds["Phone"] = {"hand": "r", "kind": "", "grip": grip, "carried": True,
                                "sip": {"dials": {"arms.elbow.r": 0.9}, "arm": still, "where": "eyes"}, "sips": [[5.0, page._LASTS]]}
    page._fill_things()
    answer(page)
    page.position = 7.0
    page._displayed_time = 7.0
    page.words.setText("holds it to the ear")
    page._act_out()
    command, payload = page.asked[-1]                                   # first Blender sees the arm without the place it is at
    assert command == "frame" and "sip" not in payload["holds"]["Phone"] and "arms.elbow.r" not in payload["dials"]
    answer_once(page, duration=12.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["to"] == "ear" and "arms.elbow.r" not in payload["dials"]
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "arm": still,
                    "aim": [0.0, 0.0, 0.07], "grip": grip, "dials": {"arms.elbow.r": 0.5, "arms.forward.r": 0.4}})
    hold = page.take.holds["Phone"]
    assert hold["sip"]["where"] == "ear" and hold["sips"] == [[7.0, page._LASTS]]
    assert [(one["sip"]["where"], one["sips"]) for one in hold["also"]] == [("eyes", [[5.0, 7.6]])]     # it goes straight over
    assert motion.from_dict(motion.to_dict(page.take)).holds == page.take.holds
    half = page.take.dials_at(7.3)                                      # half way: between the two, not down
    assert abs(half["arms.elbow.r"] - 0.7) < 1e-6 and abs(half["arms.forward.r"] - 0.2) < 1e-6
    answer(page)
    page.position = 9.0
    page._lower_thing("Phone")
    assert page.take.holds["Phone"]["sips"] == [[7.0, 9.6]]
    page.position = 10.5
    page._displayed_time = 10.5
    page._lift_thing("Phone", "eyes")                                   # a place it knows already: Blender is not asked again
    hold = page.take.holds["Phone"]
    assert hold["sip"]["where"] == "eyes" and hold["sips"] == [[5.0, 7.6], [10.5, page._LASTS]] and hold["also"][0]["sip"]["where"] == "ear"


def test_words_for_holding_a_thing_over_the_head():
    kind = AnimationPage._lift_kind
    for said in ("holds it over the head", "holds the umbrella above her head", "holds the flashlight up", "raises the bottle",
                 "lifts it up", "holds it up high", "She holds the trophy in the air"):
        assert kind(said) == ("up", False), said
    assert kind("holds up the phone") == ("eyes", False) and kind("looks at it") == ("eyes", False)
    assert kind("holds it to the ear") == ("ear", False) and kind("picks it up") is None and kind("gets up") is None


def test_a_thing_that_changed_hands_is_lifted_again_by_the_hand_that_has_it_now(page):
    select(page)
    page.metadata["bones"] = ["r_hand", "r_upperarm", "r_forearm", "r_shoulder", "l_hand", "l_upperarm", "l_forearm", "l_shoulder"]
    page.metadata["things"] = [{"name": "Phone", "size": [0.15, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 20.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Phone",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Phone"}))
    page.take.cues.append(motion.Cue("gesture", 9.0, 1.3, "Switch hands · Phone", live={"gesture": "switch hands", "thing": "Phone"}))
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    other = [1.0, 0, 0, -0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    left = {"l_forearm": still["r_forearm"]}
    page.take.holds["Phone"] = {"hand": "r", "kind": "", "grip": grip, "carried": True,
                                "sip": {"dials": {"arms.elbow.r": 0.9}, "arm": still, "where": "ear"}, "sips": [[5.0, 9.0]]}
    page._fill_things()
    answer(page)
    page.position = 12.0
    page._displayed_time = 12.0
    page._lift_thing("Phone", "ear")                                    # the same place, but the arm of the first hand knows the way
    for _ in range(3):
        if page.asked[-1][0] != "lift":
            answer_once(page, duration=20.0)
    command, payload = page.asked[-1]
    assert command == "lift" and payload["to"] == "ear", [one[0] for one in page.asked[-4:]]
    page._received({"kind": "lifted", "serial": page._request, "thing": "Phone", "to": "ear", "away": 0.01, "arm": left,
                    "aim": [0.0, 0.0, 0.07], "grip": other, "hand": "l", "dials": {"arms.elbow.l": 0.5}})
    hold = page.take.holds["Phone"]
    assert hold["hand"] == "r" and hold["grip"] == grip                 # the first hand's way is kept as it was
    assert hold["sip"]["hand"] == "l" and hold["sip"]["grip"] == other and hold["sips"] == [[12.0, page._LASTS]]
    assert [(one["sip"]["hand"], one["sips"]) for one in hold["also"]] == [("r", [[5.0, 9.0]])]
    assert motion.from_dict(motion.to_dict(page.take)).holds == page.take.holds
    now = page.take.dials_at(14.0)
    assert abs(now["arms.elbow.l"] - 0.5) < 1e-6 and "arms.elbow.r" not in now


def test_two_things_change_places_and_closing_an_umbrella_brings_it_down(page):
    select(page)
    page.metadata["things"] = [{"name": name, "size": [0.3, 0.07], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}
                               for name in ("Bottle", "Umbrella")]
    page._extent = lambda: 30.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Bottle",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Bottle"}))
    page.take.cues.append(motion.Cue("rock", 3.0, 1.5, "Picks up Umbrella",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.05, "carry": True, "thing": "Umbrella", "side": "l"}))
    page.take.cues.append(motion.Cue("gesture", 9.0, 1.3, "Switch hands · Bottle and Umbrella",
                                     live={"gesture": "switch hands", "thing": "Bottle", "swap": "Umbrella"}))
    assert (page._picked_hand("Bottle", 8.0), page._picked_hand("Umbrella", 8.0)) == ("r", "l")
    assert (page._picked_hand("Bottle", 12.0), page._picked_hand("Umbrella", 12.0)) == ("l", "r")
    grip = [1.0, 0, 0, 0.01, 0, 1.0, 0, 0.02, 0, 0, 1.0, 0.03, 0, 0, 0, 1.0]
    still = {"r_forearm": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}
    page.take.holds["Umbrella"] = {"hand": "r", "kind": "", "grip": grip, "carried": True,
                                   "sip": {"dials": {"arms.elbow.r": 0.9}, "arm": still, "where": "up"}, "sips": [[14.0, page._LASTS]]}
    page.take.cues.append(motion.Cue("gesture", 20.0, 1.5, "Close · Umbrella", live={"gesture": "close it", "thing": "Umbrella"}))
    page._changed()
    assert page.take.holds["Umbrella"]["sips"] == [[14.0, 20.0]]
    page._fill_things()
    texts = [page.things.itemText(i) for i in range(page.things.count())]
    assert "Build an umbrella that opens" in texts and "From here: Umbrella over the head" in texts
    assert "Open Umbrella here" in texts and "Close Umbrella here" in texts and "Open Bottle here" not in texts
    said = []
    page._act_out = lambda: said.append(page.words.text())
    page._do_thing(texts.index("Open Umbrella here"))
    assert said == ["opens the umbrella"]


def test_a_ball_that_both_hands_carry_goes_over_the_head_and_comes_down(page):
    select(page)
    page.metadata["things"] = [{"name": "Ball", "size": [0.3, 0.3], "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 30.0
    page.take.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Ball",
                                     live={"place": [1.0, 0.0, 0.0], "size": 0.3, "carry": True, "thing": "Ball"}))
    page.position = 8.0
    page._asked_lift = ("Ball", "up", False)
    page._thing_lifted({"thing": "Ball", "error": "both hands carry it."})
    raised = [cue for cue in page.take.cues if cue.kind == "gesture"]
    assert [(cue.live["gesture"], cue.live["thing"], cue.start) for cue in raised] == [("raise it", "Ball", 8.0)]
    assert "over the head with both hands" in page.message.text()
    page.position = 7.0
    assert not page._raised_now("Ball")
    page.position = 11.0
    assert page._raised_now("Ball")
    page._asked_lift = ("Ball", "up", False)
    page._thing_lifted({"thing": "Ball", "error": "both hands carry it."})
    assert len([cue for cue in page.take.cues if cue.kind == "gesture"]) == 1 and "already" in page.message.text()
    page.words.setText("lowers it")
    assert page._say_lift("lowers it")
    assert [cue.live["gesture"] for cue in sorted(page.take.cues, key=lambda cue: cue.start) if cue.kind == "gesture"] == ["raise it", "lower it"]
    page.position = 12.0
    assert not page._raised_now("Ball")
    page._asked_lift = ("Ball", "ear", False)       # to the ear it still can't go
    page._thing_lifted({"thing": "Ball", "error": "both hands carry it."})
    assert "stays in front of the body" in page.message.text()


def test_a_ball_that_was_given_goes_over_the_head_of_who_got_it(page):
    select(page)
    page.metadata["things"] = [{"name": "Ball", "size": [0.3, 0.3], "radius": 0.15, "at": [1, 0], "mid": [0, 0], "turn": 0.0, "loose": True},
                               {"name": "Phone", "size": [0.07, 0.15], "radius": 0.005, "at": [2, 0], "mid": [0, 0], "turn": 0.0, "loose": True}]
    page._extent = lambda: 30.0
    friend = motion.Take("Other.blend", "Street", "Friend", 1, 301, 60.0)
    friend.cues.append(motion.Cue("rock", 0.0, 1.5, "Picks up Ball", live={"place": [1.0, 0.0, 0.0], "size": 0.3, "carry": True, "thing": "Ball"}))
    page.take.others.append(friend)
    page.take.cues.append(motion.Cue("meet", 5.0, 1.6, "Gets it from · Friend",
                                     live={"act": "give", "with": "Friend", "part": "other", "place": [0, 0, 0], "line": 0.0}))
    page.position = 4.0
    assert page._given_now() == [] and page._picked_up() == ["Ball"] and page._in_hand_now() == []    # not yet
    page.position = 9.0
    assert page._given_now() == [("Ball", "Friend")] and page._for_both_hands("Ball") and not page._for_both_hands("Phone")
    assert page._say_lift("holds it over the head")
    raised = [cue for cue in page.take.cues if cue.kind == "gesture"]
    assert [(cue.live["gesture"], cue.live["thing"], cue.start) for cue in raised] == [("raise it", "Ball", 9.0)]
    page.position = 11.0
    assert page._in_hand_now() == ["Ball"]
    assert page._say_lift("holds the ball to the ear") and "stays in front of the body" in page.message.text()
    assert page._say_lift("lowers it")
    assert [cue.live["gesture"] for cue in sorted(page.take.cues, key=lambda cue: cue.start) if cue.kind == "gesture"] == ["raise it", "lower it"]
    page.position = 11.5
    assert page._say_lift("holds the ball up before the face") and page._raised_now("Ball") == 0.5     # not all the way up
    assert [cue.name for cue in page.take.cues if cue.live.get("level")] == ["Hold up · Ball"]
    assert page._say_lift("looks at the ball") and "already" in page.message.text()
    page.take.cues = [cue for cue in page.take.cues if not cue.live.get("level")]
    page.take.cues.append(motion.Cue("gesture", 12.0, 1.3, "Throw", live={"gesture": "throw"}))
    page.position = 13.0
    assert page._given_now() == []                                                      # thrown away: it has nothing
    friend.cues[0].live["thing"] = "Phone"
    page.position = 9.0
    page.take.cues = [cue for cue in page.take.cues if cue.kind == "meet"]
    page._selected, page._job = True, None
    assert page._say_lift("holds it to the ear")                                        # a phone: Blender lifts it, like one it picked up
    assert page._want_lift == ("Phone", "ear", False) and not [cue for cue in page.take.cues if cue.kind == "gesture"]
    page.take.cues.append(motion.Cue("gesture", 10.0, 1.3, "Switch hands · Phone", live={"gesture": "switch hands", "thing": "Phone"}))
    assert page._picked_hand("Phone", 10.0) == "r" and page._picked_hand("Phone", 11.0) == "l"     # given into the right hand, then changed
