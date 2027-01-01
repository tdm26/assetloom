import math
from pathlib import Path
import tempfile
import unittest

from assetloom.animation_take import (Cue, HOLD_RAMP, LIVE_VERSION, MotionClip, Reaction, REACTION_VERSION,
                                      Recovery, RECOVERY_VERSION, Take, VERSION, from_dict, load, portable_move, save, to_dict)


class AnimationTakeTests(unittest.TestCase):
    def setUp(self):
        self.take = Take("source.blend", "Scene", "Actor", 1, 121, 24)

    def test_a_move_carries_the_recording_and_spacing_without_the_source_scene(self):
        grab = Cue("grab", 2.5, 0.6, "Chest", "chest", points=[(0.0, (0, 0, 0)), (0.2, (0.12, 0, 0.05))])
        wave = Cue("gesture", 3.0, 1.8, "Wave", live={"gesture": "wave"})
        group = portable_move([wave, grab])
        self.assertEqual([item.start for item in group.cues], [0.0, 0.5])
        self.assertEqual((group.source, group.scene, group.rig), ("", "", ""))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "Chest pull.almove")
            save(group, file)
            self.assertEqual(group, load(file))
        group.cues[0].points.clear()
        self.assertTrue(grab.points)
        self.assertEqual(grab.start, 2.5)
        with self.assertRaises(ValueError):
            portable_move([grab, Cue("look", 2.5, 1.0, "Camera", live={"place": [1, 2, 3]})])

    def test_live_cues_are_saved_and_leave_the_old_clock_alone(self):
        take = self.take
        take.cues += [Cue("rock", 0.0, 1.5, "Rock", live={"place": [1.0, -2.0, 0.5], "size": 0.1}),
                      Cue("push", 1.0, 1.0, "Push", "chest", live={"push": [2.0, 0.0, 0.0], "fall": True}),
                      Cue("grab", 90.0, 0.5, "Pull", "head", points=[(0.0, (0, 0, 0)), (0.2, (0, 0.1, 0))], latch=True),
                      Cue("extend", 0.0, 5.0, "Keep going")]
        self.assertTrue(take.is_live)
        self.assertEqual(take.duration, take.source_duration)
        self.assertEqual(take.sample(91.0)[1], {})
        data = to_dict(take)
        self.assertEqual(data["version"], LIVE_VERSION)
        self.assertEqual(from_dict(data).cues, take.cues)
        for spoiled in ({"place": [0, 0], "size": 1}, {"place": [0, 0, float("nan")], "size": 1}, {"place": [0, 0, 0], "size": 0}):
            data["cues"][0]["live"] = spoiled
            with self.assertRaises(ValueError):
                from_dict(data)
        with self.assertRaises(ValueError):
            from_dict({**to_dict(take), "version": VERSION})

    def test_recovery_holds_at_the_measured_stance_then_resumes(self):
        take = self.take
        self.assertEqual(to_dict(take)["version"], VERSION)
        stance = 1.54
        take.cues.append(Cue("recovery", stance, 1.15, "Braced pause",
                             recovery=Recovery("Walkway", (0, 0, 0), (0.2, 0, 0), (0.02, 0, 0))))
        begin, end = take.recovery_span(stance, 1.15)
        self.assertEqual(take.sample(begin)[1], {})
        self.assertAlmostEqual(take.sample(begin + HOLD_RAMP)[0], 1 + stance * 24)
        frame, controls = take.sample((begin + end) / 2.0)
        self.assertAlmostEqual(frame, 1 + stance * 24)
        self.assertEqual(controls["recovery"]["weight"], 1)
        self.assertEqual(take.sample(end + 0.1)[1], {})
        self.assertAlmostEqual(take.sample(end + 0.1)[0], 1 + (stance + HOLD_RAMP / 2 + 0.1) * 24)
        self.assertAlmostEqual(take.sample(take.duration)[0], take.last)
        data = to_dict(take)
        self.assertEqual(data["version"], RECOVERY_VERSION)
        copy = from_dict(data)
        self.assertEqual(copy.sample((begin + end) / 2.0), (frame, controls))
        self.assertFalse(take.can_place_recovery(2.0, 1.0))

    def test_source_is_exact_outside_edited_motion(self):
        take = self.take
        take.cues.append(Cue("stumble", 1, 1.2, "Stumble"))
        for time in (0.0, 0.99, 2.20, 4.999):
            self.assertEqual(take.sample(time), (1.0 + time * 24.0, {}))
        self.assertTrue(take.sample(1.25)[1]["chest"])
        self.assertEqual(take.sample(1.25, original=True), (31.0, {}))

    def test_overlapping_holds_slow_once_and_rejoin_at_source_end(self):
        take = self.take
        take.cues.extend([Cue("hold", 1, 2, "First"), Cue("hold", 2, 2, "Second")])
        self.assertAlmostEqual(take.duration, 7.82)
        self.assertAlmostEqual(take.sample(1.5)[0], take.sample(3.5)[0])
        self.assertEqual(take.sample(0.9)[0], 22.6)
        self.assertAlmostEqual(take.sample(take.duration)[0], 121.0)
        frames = [take.sample(i / 100.0)[0] for i in range(900)]
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(frames, frames[1:])))

    def test_reach_recording_and_smooth_release_replay_after_roundtrip(self):
        take = self.take
        gesture = Cue("reach", 0.5, 1, "Left hand", "hand_l", points=[(0.0, (0, 0, 0)), (0.5, (0.1, 0.0, 0.0))])
        take.cues.append(gesture)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "My take.altake")
            save(take, path)
            restored = load(path)
        self.assertEqual(restored.cues[0].id, gesture.id)
        self.assertEqual(restored.sample(1.0), take.sample(1.0))
        self.assertAlmostEqual(restored.sample(1.25)[1]["hand_l"]["reach"][0], 0.05)
        self.assertEqual(restored.sample(1.5)[1], {})

    def test_take_can_continue_after_the_source_clip(self):
        self.take.cues.append(Cue("stumble", 5, 1, "React"))
        self.assertEqual(self.take.duration, 6)
        frame, controls = self.take.sample(5.3)
        self.assertEqual(frame, self.take.last)
        self.assertIn("chest", controls)

    def test_final_gesture_offset_can_follow_later_motion(self):
        cue = Cue("translate", 0.5, 1, "New path", "pelvis",
                  points=[(0.0, (0, 0, 0)), (0.5, (0.1, 0.0, 0.0))], latch=True)
        self.take.cues.append(cue)
        self.assertEqual(self.take.sample(4)[1]["pelvis"]["translate"], (0.1, 0.0, 0.0))
        self.assertEqual(self.take.sample(4, original=True)[1], {})
        self.assertTrue(from_dict(to_dict(self.take)).cues[0].latch)

    def test_continuation_extends_take_and_hold_pauses_its_motion(self):
        self.take.cues.append(Cue("clip", 5, 2, "Running", clip=MotionClip("Run", "OBActor", 1, 49)))
        self.take.cues.append(Cue("hold", 5.6, 1, "Wait"))
        self.assertEqual(self.take.clip_plan(4.99), [])
        self.assertAlmostEqual(self.take.duration, 7.82)
        self.assertAlmostEqual(self.take.playback_time(5.9), self.take.playback_time(6.3))
        self.assertEqual(self.take.clip_plan(7.1)[0]["action"], "Run")
        self.assertEqual(from_dict(to_dict(self.take)).clip_plan(7.1), self.take.clip_plan(7.1))

    def test_reaction_runs_on_take_time_and_resumes_the_paused_motion(self):
        take = self.take
        reference = MotionClip("Catch", "OBActor", 1, 25)
        take.cues.append(Cue("reaction", 1.0, 1.0, "Catch", clip=reference, reaction=Reaction(True, True)))
        self.assertEqual(take.clip_plan(0.9), [])
        self.assertAlmostEqual(take.sample(1.3)[0], take.sample(1.7)[0])
        self.assertAlmostEqual(take.clip_plan(1.7)[0]["reaction"]["elapsed"], 0.7)
        self.assertAlmostEqual(take.sample(2.2)[0], 1 + (1.2 + HOLD_RAMP) * 24)
        self.assertEqual(take.clip_plan(2.2)[0]["reaction"], {"elapsed": 1.0, "keep_travel": True, "upper_body": False})
        raw = to_dict(take)
        self.assertEqual(raw["version"], REACTION_VERSION)
        self.assertEqual(from_dict(raw).clip_plan(1.6), take.clip_plan(1.6))
        take.cues[0].reaction = Reaction(False, False)
        self.assertEqual(take.sample(1.7), take.sample(1.7, original=True))
        self.assertEqual(take.clip_plan(2.2), [])
        take.cues[0].reaction = Reaction(False, True, True)
        self.assertTrue(take.clip_plan(1.5)[0]["reaction"]["upper_body"])
        self.assertEqual(take.clip_plan(2.2), [])

    def test_bad_or_duplicate_data_is_rejected(self):
        self.take.cues.append(Cue("hold", 1, 1, "Wait"))
        edited = to_dict(self.take)
        edited["cues"].append(edited["cues"][0])
        with self.assertRaises(ValueError):
            from_dict(edited)
        edited["cues"].pop()
        edited["cues"][0]["start"] = math.nan
        with self.assertRaises(ValueError):
            from_dict(edited)


def test_the_moods_of_the_take_are_the_ones_blender_knows():
    import sys
    from pathlib import Path
    import pytest
    pytest.importorskip("numpy")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
    import animation_doll
    from assetloom import animation_take
    assert set(animation_take.MOODS) == set(animation_doll.MOODS)
    assert set(animation_take.ACTS) == set(animation_doll.GESTURES) - {"door", "line up"} - {one for one in animation_doll.GESTURES if one.startswith("wear ")}    # need a door or clothes


def test_a_push_is_done_by_one_and_happens_to_the_other():
    from dataclasses import replace
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.others = [motion.Take("a.blend", "Scene", "Friend", 1, 40, 30)]
    take.cues.append(motion.Cue("meet", 0.5, 1.5, "Pushes · Friend",
                                live={"act": "push", "with": "Friend", "place": [0.0, 0.0, 0.0], "line": 0.0, "fall": True}))
    take.pair()
    its, = take.others[0].cues
    assert its.live["part"] == "other" and its.live["fall"] and its.name == "Is pushed by · Actor"
    assert motion.from_dict(motion.to_dict(take)) == take
    # seen from the other one, the same cue comes back as it was
    friend = replace(take.others[0], others=[motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)])
    friend.pair()
    assert "part" not in friend.others[0].cues[0].live and friend.others[0].cues[0].name == "Pushes · Friend"


def test_a_rock_that_is_picked_up_is_kept_and_starts_when_it_was_told():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.cues.append(motion.Cue("rock", 1.25, 1.5, "Picks up a rock", live={"place": [0.0, -2.0, 0.0], "size": 0.1, "carry": True}))
    again = motion.from_dict(motion.to_dict(take))
    assert again.cues[0].live["carry"] is True and again.cues[0].start == 1.25 and "hop" not in again.cues[0].live


def test_what_one_gives_the_other_gets():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.others = [motion.Take("a.blend", "Scene", "Friend", 1, 40, 30)]
    take.cues.append(motion.Cue("meet", 1.0, 1.6, "Gives it to · Friend", live={"act": "give", "with": "Friend", "place": [0, 0, 0], "line": 0.0}))
    take.pair()
    theirs = take.others[0].cues[0]
    assert theirs.live["part"] == "other" and theirs.name == "Gets it from · Actor"
    again = motion.from_dict(motion.to_dict(take))
    assert again.others[0].cues[0].live["part"] == "other" and "part" not in again.cues[0].live


def test_keeping_a_character_in_place_is_saved_with_the_take():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    assert motion.from_dict(motion.to_dict(take)).still is False
    take.still = True
    assert motion.from_dict(motion.to_dict(take)).still is True
    old = {key: value for key, value in motion.to_dict(take).items() if key != "still"}      # a take of an older version
    assert motion.from_dict(old).still is False


def test_whom_something_is_thrown_at_is_saved_with_the_take():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.cues.append(motion.Cue("gesture", 1.0, 1.3, "Throw at · Friend", live={"gesture": "throw", "at": "Friend"}))
    take.cues.append(motion.Cue("gesture", 2.0, 1.4, "Nod", live={"gesture": "nod", "at": "Friend"}))
    again = motion.from_dict(motion.to_dict(take))
    assert again.cues[0].live == {"gesture": "throw", "at": "Friend"} and again.cues[1].live == {"gesture": "nod"}


def test_parts_of_the_animation_can_be_left_out_and_brought_back():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 151, 30)                 # five seconds
    assert take.source_duration == 5.0 and not take.is_live and take.seams() == []
    take.cuts = [{"from": 1.0, "to": 2.0, "on": True}, {"from": 4.0, "to": 5.0, "on": True}, {"from": 2.5, "to": 3.0, "on": False}]
    assert take.left_out() == [(1.0, 2.0), (4.0, 5.0)] and take.source_duration == 3.0 and take.is_live
    assert [take.uncut(t) for t in (0.5, 1.0, 1.5, 3.0)] == [0.5, 2.0, 2.5, 3.0 + 1.0]
    assert take.sample(0.5)[0] == 16.0 and take.sample(1.0)[0] == 61.0 and take.sample(3.0)[0] == 121.0   # the end stays out
    assert take.seams() == [1.0]
    again = motion.from_dict(motion.to_dict(take))
    assert again.cuts == take.cuts
    take.cuts[0]["on"] = False                                                  # brought back
    assert take.left_out() == [(4.0, 5.0)] and take.sample(1.5)[0] == 46.0
    take.cuts = [{"from": 0.0, "to": 5.0, "on": True}]                          # never all of it
    assert take.left_out() == [] and take.source_duration == 5.0
    take.cuts = [{"from": 0.5, "to": 1.5, "on": True}, {"from": 1.0, "to": 2.0, "on": True}]
    assert take.left_out() == [(0.5, 2.0)]


def test_physics_is_saved_with_the_take():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.physics = True
    assert motion.from_dict(motion.to_dict(take)).physics is True


def test_a_seat_it_walks_to_is_saved_with_the_gesture():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    live = {"gesture": "sit", "seat": [1.0, -2.4, 0.0], "face": -1.57, "via": [0.2, -3.3, 0.0]}
    take.cues.append(motion.Cue("gesture", 0.3, 5.0, "Sit · Chair", live=dict(live)))
    assert motion.from_dict(motion.to_dict(take)).cues[0].live == live
    take.cues[0] = motion.Cue("gesture", 0.3, 2.0, "Wave", live={"gesture": "wave", "seat": [1.0, -2.4, 0.0], "face": 0.0})
    assert "seat" not in motion.from_dict(motion.to_dict(take)).cues[0].live       # only sitting has a seat
    live = {"gesture": "line up", "seat": [1.0, -2.4, 0.0], "face": -1.57}          # and standing before a thing to kick it
    take.cues[0] = motion.Cue("gesture", 0.3, 0.6, "Goes behind Ball", live=dict(live))
    assert motion.from_dict(motion.to_dict(take)).cues[0].live == live


def test_places_it_goes_by_are_saved_with_where_it_is_sent():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    live = {"place": [1.0, 2.0, 0.0], "via": [[0.0, 1.0, 0.0], [0.5, 1.5, 0.0]], "kick": {"thing": "Ball", "at": "Friend"}}
    take.cues.append(motion.Cue("go", 0.3, 0.001, "Kicks Ball to Friend", live={**live}))
    assert motion.from_dict(motion.to_dict(take)).cues[0].live == live


def test_that_somebody_catches_what_is_thrown_to_them_is_saved_with_the_take():
    from assetloom import animation_take as motion
    take = motion.Take("a.blend", "Scene", "Actor", 1, 40, 30)
    take.cues.append(motion.Cue("gesture", 1.0, 1.3, "Throw to · Friend", live={"gesture": "throw", "at": "Friend", "catch": True}))
    take.cues.append(motion.Cue("gesture", 2.0, 1.3, "Throw", live={"gesture": "throw", "catch": True}))
    again = motion.from_dict(motion.to_dict(take))
    assert again.cues[0].live == {"gesture": "throw", "at": "Friend", "catch": True} and again.cues[1].live == {"gesture": "throw"}


def test_switching_hands_keeps_which_thing_goes_into_the_other_hand():
    from assetloom.animation_take import _live
    assert _live("gesture", {"gesture": "switch hands", "thing": "Smartphone"}, LIVE_VERSION) == {"gesture": "switch hands", "thing": "Smartphone"}
    assert _live("gesture", {"gesture": "switch hands"}, LIVE_VERSION) == {"gesture": "switch hands"}


def test_two_things_that_change_places_and_an_umbrella_that_opens_are_saved_with_the_take():
    from assetloom.animation_take import _live
    swap = {"gesture": "switch hands", "thing": "Bottle", "swap": "Hammer"}
    assert _live("gesture", swap, LIVE_VERSION) == swap
    for gesture in ("open it", "close it"):
        assert _live("gesture", {"gesture": gesture, "thing": "Umbrella", "side": "l"}, LIVE_VERSION) == {
            "gesture": gesture, "thing": "Umbrella", "side": "l"}


def test_a_thing_that_both_hands_raise_is_saved_with_the_take():
    from assetloom.animation_take import _live
    for gesture in ("raise it", "lower it"):
        assert _live("gesture", {"gesture": gesture, "thing": "Play Ball"}, LIVE_VERSION) == {"gesture": gesture, "thing": "Play Ball"}
    face = {"gesture": "raise it", "thing": "Play Ball", "level": 0.5}      # before the face, not over the head
    assert _live("gesture", dict(face), LIVE_VERSION) == face
    assert "level" not in _live("gesture", {**face, "level": 1.0}, LIVE_VERSION) and "level" not in _live("gesture", {**face, "gesture": "lower it"}, LIVE_VERSION)
