"""The Animation tab, with a stand-in for the Blender process."""
import os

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
