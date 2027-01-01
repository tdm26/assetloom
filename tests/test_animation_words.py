"""Directions in plain English for the Animation tab."""
import pytest

from assetloom import animation_take as motion
from assetloom.animation_words import read


def kinds(text):
    return [(step.kind, step.name) for step in read(text)[0]]


def test_the_runner_who_trips_and_runs_on():
    steps, unknown = read("The runner trips on a pebble and almost goes down, catches himself for 3 seconds, looks around, then continues the run")
    assert [step.kind for step in steps] == ["rock", "look", "look"] and not unknown
    assert steps[0].duration == 3.0 and "fall" not in steps[0].live


@pytest.mark.parametrize("text, expected", [
    ("slips and falls down", [("rock", "Slippery spot")]),
    ("is pushed from the left", [("push", "Push from the left")]),
    ("turns right, then limps on the right leg", [("go", "Turns right"), ("mood", "Limping right")]),
    ("stops for two seconds", [("wait", "Stop and wait")]),
    ("runs faster", [("pace", "Speed 135%")]),
    ("jumps", [("jump", "Jump")]),
    ("jumps over a rock and waves", [("jump", "Jump"), ("gesture", "Wave")]),
    ("recovers", [("mood", "Normal")]),
    ("waves with the left hand", [("gesture", "Wave")]),
    ("picks up a coin, then shakes his head", [("gesture", "Pick something up"), ("gesture", "Shake the head")]),
    ("sits down, then runs faster", [("gesture", "Sit"), ("pace", "Speed 135%")]),
    ("sits on the ground", [("gesture", "Sit on the ground")]),
    ("checks the time", [("gesture", "Check the time")]),
])
def test_what_it_knows(text, expected):
    steps, unknown = read(text)
    assert [(step.kind, step.name) for step in steps] == expected and not unknown


def test_times_and_things_that_happen_together():
    steps, _ = read("after 2 seconds jumps, turns left and walks slowly while tired")
    assert [step.after for step in steps] == [2.0, 0.0, 0.0, 0.0]
    assert [step.together for step in steps] == [False, False, False, True]
    assert read("slips and falls down")[0][0].live == {"slick": True, "fall": True}


def test_a_time_with_a_decimal_point_is_one_time():
    steps, unknown = read("sits down for 3.5 seconds. waves")
    assert [step.kind for step in steps] == ["gesture", "gesture"] and not unknown
    assert steps[0].duration == 3.5


def test_jump_over_a_rock_keeps_the_next_direction_after_landing():
    steps, unknown = read("jumps over a pebble, then waves before continuing the run")
    assert not unknown and [s.kind for s in steps] == ["jump", "gesture"]
    assert steps[0].obstacle and not read("jumps")[0][0].obstacle


def test_user_move_names_can_include_verbs_and_punctuation():
    steps, unknown = read('after two seconds use "jump and duck, again" while happy, then perform “My move”')
    assert not unknown and [step.kind for step in steps] == ["move", "mood", "move"]
    assert steps[0].name == "jump and duck, again" and steps[0].after == 2.0
    assert steps[1].together and steps[2].name == "My move"


def test_it_says_what_it_does_not_know():
    steps, unknown = read("does a cartwheel, then waits")
    assert [step.kind for step in steps] == ["wait"] and unknown == ["does a cartwheel"]
    assert read("") == ([], [])


def test_every_step_can_be_saved_in_a_take():
    text = "is pushed from behind, turns around scared, looks up, limps, walks slowly, jumps, waits, waves with the left hand, bows, falls down"
    take = motion.Take("a.blend", "Scene", "Actor", 1, 61, 30.0)
    take.cues = [motion.Cue(step.kind, 1.0, step.duration, step.name, amount=step.amount, live=step.live)
                 for step in read(text)[0]]
    assert len(take.cues) >= 10
    assert motion.from_dict(motion.to_dict(take)) == take


def test_what_two_do_together():
    steps, unknown = read("waves, then shakes hands with Genesis 9 and hugs her for 4 seconds, then high fives")
    assert not unknown and [s.live.get("act", s.kind) for s in steps] == ["gesture", "shake hands", "hug", "high five"]
    assert steps[2].duration == 4.0 and "Genesis 9" in steps[1].live["said"]
    assert [s.live["gesture"] for s in read("shakes the head")[0]] == ["shake the head"]


def test_a_push_for_somebody_else_and_one_for_the_character_itself():
    from assetloom.animation_words import alone
    steps, unknown = read("walks up and pushes Genesis 9 over, then waves")
    assert not unknown and steps[0].live == {"act": "push", "said": steps[0].live["said"], "fall": True}
    assert read("shoves her hard")[0][0].amount == 1.4 and "fall" not in read("shoves her")[0][0].live
    for text in ("is pushed from the left", "gets a push from behind"):
        assert [s.kind for s in read(text)[0]] == ["push"]
    lonely = alone(steps)
    assert lonely[0].kind == "push" and lonely[0].live["fall"] and lonely[1] is steps[1]


def test_a_thing_that_is_picked_up_is_a_rock_to_carry():
    kinds = lambda text: [(step.kind, step.live.get("carry", False)) for step in read(text)[0]]    # noqa: E731
    assert kinds("picks up a rock") == [("rock", True)]
    assert kinds("walks to the stone and picks it up") == [("rock", True)]
    assert kinds("grabs the ball, then waves") == [("rock", True), ("gesture", False)]
    assert kinds("picks up a coin") == [("gesture", False)]         # no such thing in the scene: only the motion
    assert kinds("trips on a rock") == [("rock", False)]
    assert read("picks up a rock with the left hand")[0][0].live == {"carry": True, "side": "l"}
    assert "side" not in read("picks up a rock")[0][0].live


def test_what_it_carries_can_be_put_down_dropped_or_thrown():
    names = lambda text: [step.live.get("gesture", step.kind) for step in read(text)[0]]     # noqa: E731
    assert names("picks up a rock, then throws it") == ["rock", "throw"]
    plain, at = (read(text)[0][-1].live for text in ("picks up a rock, then throws it", "picks up a rock and throws it at Genesis 9"))
    assert plain["said"] == "throws it" and "Genesis 9" in at["said"] and at["gesture"] == "throw"     # the scene knows at whom, and which thing
    assert names("picks up the stone and puts it down") == ["rock", "put it down"]
    assert names("grabs the ball, then drops it") == ["rock", "drop it"]
    assert names("puts hands on hips") == ["hands on hips"]
    assert "drop it" not in names("drops to the ground")


def test_giving_something_to_somebody_is_done_together():
    acts = lambda text: [step.live.get("act", step.live.get("gesture", step.kind)) for step in read(text)[0]]      # noqa: E731
    assert acts("picks up a rock, then gives it to Genesis 9") == ["rock", "give"]
    assert acts("hands the ball to her friend") == ["give"]
    assert acts("hands it over") == ["give"]
    assert acts("puts hands on hips") == ["hands on hips"]
    assert acts("shakes hands with Genesis 9") == ["shake hands"]


def test_laying_something_on_the_ground_and_dropping_everything_are_understood():
    for text, gesture in (("puts it on the ground", "put it down"), ("lays the bottle on the floor", "put it down"),
                          ("drops everything", "drop it"), ("drops both", "drop it")):
        steps, unknown = read(text)
        assert [step.live.get("gesture") for step in steps] == [gesture] and not unknown, (text, steps, unknown)


def test_swinging_hammering_and_shaking_what_is_in_the_hand_are_understood():
    for said, gesture in (("swings the ball", "swing"), ("she strikes", "swing"), ("hammers on the table", "hammer"),
                          ("bangs on the door", "hammer"), ("shakes the ball", "shake it"), ("shakes it", "shake it")):
        steps, unknown = read(said)
        assert [step.live.get("gesture") for step in steps if step.kind == "gesture"] == [gesture] and not unknown, (said, steps, unknown)
        assert steps[-1].live["said"] == said
    for said, gesture in (("shakes the head", "shake the head"), ("picks up the hammers", "pick something up")):
        steps, unknown = read(said)
        assert [step.live.get("gesture") for step in steps if step.kind == "gesture"] == [gesture], (said, steps)
    steps, unknown = read("shakes it off")      # a mood, no gesture
    assert not [step for step in steps if step.kind == "gesture"]
    steps, unknown = read("shakes her hand")    # for two: nothing is shaken in the hand
    assert not [step for step in steps if step.live.get("gesture") == "shake it"]


def test_a_thing_going_into_the_other_hand_is_understood():
    for said in ("switches hands", "changes hands", "swaps hands", "takes it in the other hand", "puts the phone into her other hand",
                 "passes it from one hand to the other"):
        steps, unknown = read(said)
        assert [step.live.get("gesture") for step in steps if step.kind == "gesture"] == ["switch hands"] and not unknown, (said, steps, unknown)
        assert steps[-1].live["said"] == said
    assert [step.live.get("gesture") for step in read("shakes hands")[0] if step.kind == "gesture"] != ["switch hands"]


def test_an_umbrella_is_opened_and_closed():
    from assetloom.animation_words import opens
    for said, gesture in (("opens the umbrella", "open it"), ("puts up her umbrella", "open it"), ("unfolds the parasol", "open it"),
                          ("closes the umbrella", "close it"), ("folds up his umbrella", "close it"), ("shuts the red umbrella", "close it")):
        steps, unknown = read(said)
        assert [step.live.get("gesture") for step in steps if step.kind == "gesture"] == [gesture] and not unknown, (said, steps, unknown)
        assert opens(said)
    assert not opens("opens the door") and not opens("picks up the umbrella")
