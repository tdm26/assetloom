"""The sentences offered in "Act it out": each one works, and is found by what people type."""
import math
import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt                     # noqa: E402
from PySide6.QtTest import QTest                          # noqa: E402

from assetloom import animation_rig                       # noqa: E402
from assetloom import animation_sentences as sentences    # noqa: E402
from assetloom import animation_take as motion            # noqa: E402
from assetloom import animation_words                     # noqa: E402
from assetloom.animation_sentences import Scene, ideas, suggest     # noqa: E402
from tests.test_animation_page import page, select        # noqa: E402,F401

FULL = Scene(things={"Volleyball 2": "", "Bottle": "", "Smartphone": "", "Claw Hammer": ""}, others=["Anna"], seats=["Oak Chair"],
             worn=["jacket", "shoes", "dress"], off=["hat"], has={"dress", "table", "door", "stairs", *animation_rig.idents()})


def texts(typed, scene=None, many=8):
    return [one.text for one in suggest(typed, scene)][:many]


def test_a_word_lists_sentences_with_it():
    found = suggest("ball", FULL)
    assert len(found) >= 8 and all("ball" in one.text and not one.missing for one in found[:8])
    assert {"picks up the ball", "kicks the ball", "picks up the ball, then throws it"} <= {one.text for one in found}
    nowhere = suggest("ball")                           # none in the scene: it says so, and knows where to look
    assert nowhere[0].missing == "Needs a ball in the scene" and nowhere[0].search == ("Props", "ball")


@pytest.mark.parametrize("typed, expected", [
    ("bal", "picks up the ball"), ("piks up teh bal", "picks up the ball"), ("trow", "throws it"), ("soccer", "kicks the ball"),
    ("i want her to wave", "waves"), ("say hello", "says hello"), ("tripp", "trips on a rock"), ("stubmle", "trips on a rock"),
    ("drunk", "is dizzy"), ("exausted", "is exhausted"), ("limp", "limps on the left leg"), ("sit", "sits down"), ("chair", "sits on the chair"),
    ("couch", "sits on the"), ("hug", "hugs the other one"), ("take off jaket", "takes off the jacket"), ("remove shoes", "takes off the shoes"),
    ("upstairs", "goes up the stairs"), ("dor", "door"), ("fone", "phone"), ("coffee", "takes a sip"), ("fall down", "falls down"),
    ("make her jump over rock", "jumps over a rock"), ("run fast", "runs faster"), ("smille", "smiles"), ("walk like grandma", "old person"),
    ("look back", "looks behind"), ("push", "is pushed from behind"), ("w", "w"), ("put hat back on", "puts the hat back on")])
def test_it_is_found_by_other_words_and_with_mistakes(typed, expected):
    assert any(expected in text for text in texts(typed, FULL)), texts(typed, FULL)


def test_the_best_one_is_first():
    for typed, expected in (("wave", "waves"), ("trip", "trips on a rock"), ("jumps", "jumps"), ("turn left", "turns left"), ("fall down", "falls down"),
                            ("looks ar", "looks around"), ("pick up the ball", "picks up the ball"), ("kick", "kicks the ball"), ("sit down", "sits down")):
        found = texts(typed, FULL)
        assert expected in found[:2] or typed == expected, (typed, found)


def test_a_sentence_goes_on_after_then():
    found = suggest("waves, then tur", FULL)
    assert found[0].text == "waves, then turns left"
    assert all(one.text.startswith("waves, then ") for one in found)
    after = texts("picks up the bottle, then ", FULL, 12)
    assert "picks up the bottle, then takes a sip" in after and "picks up the bottle, then throws it" in after
    assert "waves, then kicks the ball" in texts("waves, then kick", FULL)
    assert not any("drinks" in text for text in texts("waves, then drink", FULL))   # that one works alone only
    assert sentences.parted("sits down and wa") == ("sits down and ", "wa")


def test_mistyped_words_are_put_right():
    assert sentences.spelled("piks up teh bal, then thorws it").lower() in ("picks up the ball, then throws it", "pick up the ball, then throws it")
    assert sentences.spelled('use "Shouldr swep", then wave') == 'use "Shouldr swep", then wave'
    for line in sentences.book():
        text = re.sub(r"\{\w+\}", "ball", line.text)
        assert sentences.spelled(text) == text
    assert sentences.spelled("hugs Xantia", ["Xantia"]) == "hugs Xantia"


def test_only_what_the_scene_has_can_be_done_now():
    now = {one.text for group in sentences.GROUPS for one in ideas(group) if not one.missing}
    assert "waves" in now and not any(word in text for text in now for word in ("ball", "door", "stairs", "other one", "jacket"))
    assert not ideas("Face and hands")                  # no face: nothing to add that would help
    assert all(one.missing in ("", "Needs something in the hand") for group in sentences.GROUPS for one in ideas(group, FULL))
    busy = Scene(things={"Ball": "Anna picks it up already"})
    assert suggest("ball", busy)[0].missing == "Anna picks it up already"
    held = Scene(things={"Ball": ""}, held=["Ball"], had=["Ball"])
    assert "throws the ball" in texts("throw", held) and "picks up the ball" not in texts("ball", held, 40)


def test_two_balls_are_told_apart():
    two = Scene(things={"Beach Ball": "", "Volleyball": ""})
    assert {"picks up the Beach Ball", "picks up the volleyball"} <= set(texts("pick up ball", two, 20))


def test_what_was_written_before_is_offered_again():
    before = Scene(said=["spins around the lamp"])
    assert suggest("lamp", before)[0].text == "spins around the lamp"


# ------------------------------------------------------------ in the tab
def furnish(page):
    """A scene with everything a sentence can need."""
    select(page)
    page.metadata["bones"] = []
    thing = {"at": [1.0, 0.0], "mid": [0.0, 0.0], "turn": 0.0, "radius": 0.1, "ground": 0.0, "middle": 0.1, "size": (0.2, 0.2), "loose": True}
    page.metadata["things"] = [{**thing, "name": name} for name in FULL.things] + [{**thing, "name": "Oak Chair", "loose": False, "seat": 0.45}]
    page.take.others.append(motion.Take(page.take.source, "Scene", "Anna", 1, 61, 30.0))
    page._wears = lambda: [{"name": kind, "label": kind, "kind": kind} for kind in (*FULL.worn, *FULL.off)]



def show(page):
    page.window.resize(1300, 800)
    page.window.show()
    page.setGeometry(0, 0, 1300, 800)
    page.show()
    page.words.setFocus()


@pytest.mark.parametrize("group", sentences.GROUPS)
def test_every_sentence_is_understood(page, group, monkeypatch):    # noqa: F811
    furnish(page)
    done = []
    monkeypatch.setattr(page, "_next_step", lambda over=None: done.append("steps"))
    for name in ("_kick", "_sit_on", "_use_scene", "_lift_thing", "_lower_thing"):
        monkeypatch.setattr(page, name, lambda *_, name=name: done.append(name))
    monkeypatch.setattr(animation_rig, "available", lambda bones: set(animation_rig.idents()))
    for one in ideas(group, FULL) + ([] if group not in ("Pick up, throw and kick", "Drink, phone and tools") else ideas(
            group, Scene(held=["Bottle"], had=["Bottle"], others=["Anna"]))):
        if one.missing:
            continue
        in_hand = one.alone and not one.text.startswith(("picks", "kicks", "sits"))
        monkeypatch.setattr(page, "_picked_up", lambda in_hand=in_hand: ["Bottle"] if in_hand else [])
        if in_hand and "lower" in one.text or one.text == "hangs up":
            page.take.holds["Bottle"] = {"hand": "r", "kind": "", "at": "ear"}
        else:
            page.take.holds.clear()
        done.clear()
        page._script, page._asked_back = None, ""
        page._status("")
        page.words.setText(one.text)
        page._act_out()
        said = page.message.text()
        assert (done or said.startswith("Done")) and "Not understood" not in said, (one.text, said)
        if done == ["steps"]:
            assert not page._script["said"], (one.text, page._script["said"])
            if ", then " in one.text and one.alone:
                assert page._script["then"], one.text


def test_the_list_opens_while_typing_and_a_click_fills_the_box(page):    # noqa: F811
    furnish(page)
    show(page)
    page.words.setFocus()
    QTest.keyClicks(page.words, "ball")
    assert page.suggest.isVisible() and page.suggest.list.count() > 5
    row = page.suggest.list.item(0)
    wanted = row.data(Qt.UserRole).text
    QTest.mouseClick(page.suggest.list.viewport(), Qt.LeftButton, pos=page.suggest.list.visualItemRect(row).center())
    assert page.words.text() == wanted and not page.suggest.isVisible() and "Press Enter" in page.message.text()
    page.words.clear()
    QTest.keyClicks(page.words, "wav")
    QTest.keyClick(page.words, Qt.Key_Down)
    QTest.keyClick(page.words, Qt.Key_Return)           # takes the sentence, and does not act it out yet
    assert page.words.text() == "waves" and page._script is None
    QTest.keyClick(page.words, Qt.Key_Return)
    assert page.window.settings["animation_said"] == ["waves"]
    assert page.take.cues[-1].live["gesture"] == "wave"


def test_ideas_show_every_kind_and_then_its_sentences(page):    # noqa: F811
    furnish(page)
    show(page)
    page.ideas.click()
    box = page.suggest
    first = box.list.item(0)
    assert box.isVisible() and first.data(Qt.UserRole) == ("ideas", sentences.GROUPS[0])
    box._take(first)
    assert box.list.count() > 10 and box.geometry().bottom() <= page.height()
    box._take(box.list.item(0))
    assert box.list.item(0).data(Qt.UserRole)[1] == sentences.GROUPS[0]
    QTest.keyClick(page.words, Qt.Key_Escape)
    assert not box.isVisible()


def test_a_mistyped_sentence_is_asked_back_once(page):    # noqa: F811
    furnish(page)
    page.words.setText("wavs, then jumps")
    page._act_out()
    assert page._script is None and not page.take.cues and "Did you mean" in page.message.text()
    page._act_out()                                     # as it is written
    assert [cue.kind for cue in page.take.cues if cue.kind != "extend"] == ["jump"]


def test_a_missing_thing_is_looked_for_in_the_side_menu(page):    # noqa: F811
    select(page)
    page._take_sentence(suggest("ball")[0])
    assert page.shelf.search.text() == "ball" and page.shelf.kind.currentText() == "Props"
    assert "Needs a ball in the scene first" in page.message.text()
    page.suggest.wanted.emit("dance")
    assert page.shelf.search.text() == "dance" and page.shelf.kind.currentText() == "Animations"


def test_what_it_does_not_know_points_to_the_animations(page):    # noqa: F811
    furnish(page)
    show(page)
    page.words.setText("breakdance")
    page._act_out()
    assert page.suggest.list.item(0).data(Qt.UserRole) == ("find", "breakdance")
    assert page.suggest.mapTo(page, QPoint(0, 0)).x() >= 0


def test_a_kick_is_one_step_of_a_longer_sentence(page):    # noqa: F811
    furnish(page)
    page.viewport.handles["pelvis"], page._here = (-3.0, 1.0, 0.0), {**page._here, "facing": 0.0}     # the ball is ahead
    steps = []
    page._next_step = lambda over=None: steps.append([(step.kind, step.live.get("use", ("",))[0]) for step in page._script["steps"]])
    for text, expected in (("kicks the ball, then cheers", [("scene", "kick"), ("gesture", "")]),
                           ("walks to the volleyball, then kicks it", [("scene", "kick")]), ("walks to the ball, then picks it up", [("rock", "")]),
                           ("walks to the ball and waves", [("scene", "walk to"), ("gesture", "")]),
                           ("after 2 seconds kicks the ball to Anna", [("scene", "kick")])):
        steps.clear()
        page.words.setText(text)
        page._act_out()
        assert steps == [expected], text
        assert "Not understood" not in page.message.text()
    assert page.take.physics                            # or the ball would not move
    page.viewport.handles["pelvis"] = (0.0, 1.0, 0.0)
    cue, _ = page._ball_cue(("walk to", "Volleyball 2"))
    assert 0.3 < cue.live["place"][0] < 0.8             # short of it, not on it
    page._here["facing"] = math.pi                      # it is behind it now: it goes around first
    page._script = {"steps": [], "sequence": "s", "beat": 1, "last": [], "said": ""}
    page._want_scene, made = animation_words.Step("scene", "Kick", live={"use": ("kick", "Volleyball 2", None)}), []
    page.cue_editor.add_many = lambda cues, again=False: made.extend(cues)
    page._scene_step()
    assert made[-1].live["gesture"] == "line up" and page._script["steps"][0].live["use"][0] == "kick"
    page.take.cues.append(motion.Cue("rock", 0.0, 1.0, "Picks it up", live={"place": [1.0, 0.0, 0.0], "size": 0.1, "carry": True, "thing": "Volleyball 2"}))
    page._in_hand_now = lambda: []
    assert "picked up before" in page._ball_cue(("kick", "Volleyball 2", None))[1]
    page._in_hand_now = lambda: ["Volleyball 2"]
    assert page._ball_cue(("kick", "Volleyball 2", None))[0] is None
