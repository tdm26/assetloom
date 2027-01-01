"""Two characters that do something with each other, on made-up runners."""
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import animation_doll as doll           # noqa: E402
import animation_together as together   # noqa: E402
from test_animation_doll import runner  # noqa: E402


class Actor:
    """As much of a Performance as a meeting needs."""

    def __init__(self, track, cues=(), aside=0.0):
        track.joints[..., 0] += aside
        track.tips[..., 0] += aside
        self.track, self.take = track, SimpleNamespace(cues=list(cues))
        self.preview = SimpleNamespace(height=1.7)
        self.girth = lambda: (0.085, 0.065, 0.065)
        self.meetings, self.pauses, self.shoves = {}, {}, {}
        self.others, self.plain = [], None
        self.build()

    holds = ()

    def avoid(self, others, holds=()):
        self.others, self.holds = others, list(holds)
        self.build()

    def build(self):
        events = [
            {"id": c.id, "kind": "meet", "start": c.start, "amount": 1.0, "pause": self.pauses.get(c.id, c.duration),
             "place": together.spot(c.live, 1.7), "face": c.live["line"]} for c in self.take.cues]
        events += [{"id": key + ":shove", "kind": "push", **shove} for key, shove in self.shoves.items()]
        self.doll = self.plain = doll.Doll(self.track, events)
        if self.others:
            self.doll = doll.Doll(self.track, events)
            self.doll.company = [one[1:] for one in self.others]
            self.doll.holds = self.holds

    @property
    def duration(self):
        return self.doll.duration

    def body(self, time):
        acts = [act for meeting in self.meetings.values() for act in meeting.body(time)]
        _, pose, _, state = self.doll.pose(time, acts=acts)
        return pose, state

    def seen(self, time):
        hands = {}
        for meeting in self.meetings.values():
            hands.update(meeting.hands(self, time))
        meeting, = self.meetings.values()
        return self.doll.pose(time, acts=meeting.body(time), look=meeting.look(time), hands=hands)[1]


def pair(act, start=0.5, seconds=2.0, other=4.0, aside=1.2, **more):
    one, two = Actor(runner()), Actor(runner(other), aside=aside)
    place, line = together.suggest(one, two, start)
    for me, name, way in ((one, "b", line), (two, "a", line + np.pi)):
        part = {"part": "other"} if act == "push" and me is two else {}
        me.take.cues.append(SimpleNamespace(id="m", kind="meet", enabled=True, start=start, duration=seconds, amount=1.0,
                                            live={"act": act, "with": name, "place": place, "line": way, **part, **more}))
    together.settle({"a": one, "b": two})
    return one, two


@pytest.mark.parametrize("act", ["shake hands", "high five"])
def test_the_hands_really_meet(act):
    one, two = pair(act)
    meeting = one.meetings["m"]
    assert meeting.end - meeting.begin == pytest.approx(2.0)
    time = (meeting.begin + meeting.end) / 2
    tip = doll.TIPS.index("hand_r")
    a, b = one.seen(time), two.seen(time)
    assert np.linalg.norm(a.tips[tip] - b.tips[tip]) < 0.10
    # they look each other in the eye
    ahead = [np.array((np.cos(s.heading), np.sin(s.heading))) for s in (one.body(time)[1], two.body(time)[1])]
    assert ahead[0] @ ahead[1] < -0.98


def test_a_hug_puts_the_hands_on_the_back_of_the_other():
    one, two = pair("hug", seconds=2.5)
    time = (one.meetings["m"].begin + one.meetings["m"].end) / 2
    for me, you in ((one, two), (two, one)):
        pose, (theirs, state) = me.seen(time), you.body(time)
        front = np.array((np.cos(state.heading), np.sin(state.heading), 0.0))
        for side in "lr":
            hand = pose.tips[doll.TIPS.index(f"hand_{side}")]
            assert (hand - theirs.joints[doll.INDEX["chest"]]) @ front < -0.05


def test_whoever_comes_first_waits_and_nobody_walks_through_the_other():
    one, two = pair("hug", other=0.8)               # the motion of the second one is over long before they meet
    assert one.meetings["m"].begin == two.meetings["m"].begin
    after = np.arange(one.meetings["m"].end, one.duration, 0.05)
    hips = doll.INDEX["pelvis"]
    assert one.duration > one.meetings["m"].end + 1.0       # and runs on
    apart = [np.linalg.norm((one.body(t)[0].joints[hips] - two.body(min(t, two.duration))[0].joints[hips])[:2]) for t in after]
    assert min(apart) > 0.3


def test_somebody_who_is_gone_leaves_no_meeting():
    one, two = pair("hug")
    two.take.cues[0].enabled = False
    together.settle({"a": one, "b": two})
    assert not one.meetings and not two.meetings


def test_the_fingers_close_only_while_the_hands_hold_each_other():
    meeting = pair("shake hands")[0].meetings["m"]
    middle = (meeting.begin + meeting.end) / 2
    assert meeting.fingers(middle)["r"] == pytest.approx((1.0, 1.0))
    assert meeting.fingers(meeting.begin + 0.3)["r"][0] < 0.05          # open on the way there
    assert not meeting.fingers(meeting.begin - 0.1) and not meeting.fingers(meeting.end + 0.1)
    assert pair("high five")[0].meetings["m"].fingers(middle)["r"][0] == 0.0


def test_both_get_to_the_place_where_the_chests_touch():
    for start, aside in ((0.5, 1.2), (0.3, 0.6), (0.8, 2.0)):
        one, two = pair("hug", start=start, aside=aside)
        time = one.meetings["m"].begin - 0.1            # before they lean into it
        for me in (one, two):
            place = together.spot(me.take.cues[0].live, 1.7)
            assert np.linalg.norm((me.body(time)[0].joints[doll.INDEX["pelvis"]] - place)[:2]) < 0.04 * 1.7


def test_somebody_with_a_bigger_chest_stands_further_away():
    live = {"act": "hug", "line": 0.0, "place": (0.0, 0.0, 0.0)}
    assert together.spot(live, 1.7, 0.12)[0] == pytest.approx(together.spot(live, 1.7, 0.07)[0] - 0.05 * 1.7)


def test_the_taller_one_hugs_over_the_shoulders_and_the_smaller_one_the_waist():
    one, two = pair("hug")
    meeting = one.meetings["m"]
    time = (meeting.begin + meeting.end) / 2
    chest = two.body(time)[0].joints[doll.INDEX["chest"]][2]
    for smaller, over in ((0.0, (True, False)), (0.06, (False, False)), (-0.06, (True, True))):
        meeting.smaller = smaller
        hands = meeting.hands(one, time)
        assert tuple(bool(hands[side][0][2] > chest) for side in "rl") == over


@pytest.mark.parametrize("fall", [False, True])
def test_one_pushes_and_the_other_one_stumbles_or_falls(fall):
    one, two = pair("push", **({"fall": True} if fall else {}))
    meeting = one.meetings["m"]
    hit = meeting.begin + together.SHOVE
    assert not one.shoves and two.shoves["m"]["start"] == pytest.approx(hit)
    assert set(meeting.hands(one, hit)) == {"r", "l"} and not two.meetings["m"].hands(two, hit)
    hips = doll.INDEX["pelvis"]
    before, after = (two.body(at)[0].joints[hips] for at in (hit - 0.05, hit + 0.8))
    away = np.array((np.cos(one.take.cues[0].live["line"]), np.sin(one.take.cues[0].live["line"]), 0.0))
    assert (after - before) @ away > 0.15                       # away from the one that pushed
    assert np.linalg.norm((one.body(hit + 0.8)[0].joints[hips] - one.body(hit - 0.05)[0].joints[hips])[:2]) < 0.05
    low = min(two.body(hit + k * 0.25)[0].joints[hips][2] for k in range(1, 14))
    assert (low < 0.5 * before[2]) == fall


def test_who_comes_later_in_the_names_goes_around_the_other():
    hips = doll.INDEX["pelvis"]
    stands = Actor(runner(4.0, speed=0.0))
    stands.track.joints[..., 1] -= 5.0          # in the way of the one that runs towards -Y
    stands.track.tips[..., 1] -= 5.0
    stands.build()
    runs = Actor(runner(4.0, speed=2.5))
    straight = [runs.body(t)[0].joints[hips].copy() for t in np.arange(0.0, 3.5, 0.1)]
    assert min(np.linalg.norm((p - stands.body(0.0)[0].joints[hips])[:2]) for p in straight) < 0.1        # right through
    together.settle({"a": stands, "b": runs})
    assert len(runs.doll.company) == 1
    around = [runs.body(t)[0].joints[hips].copy() for t in np.arange(0.0, 3.5, 0.1)]
    assert min(np.linalg.norm((p - stands.body(0.0)[0].joints[hips])[:2]) for p in around) > 0.35
    assert around[-1][1] < -6.0                 # and it still gets past
    assert max(abs(p[0]) for p in around) > 0.5 and abs(around[-1][0]) < 0.45        # and back to its own way
    assert np.allclose(stands.body(2.0)[0].joints[hips][:2], (0.0, -5.0), atol=0.02)


def test_two_that_come_towards_each_other_pass_and_those_side_by_side_stay():
    hips = doll.INDEX["pelvis"]
    one, other = Actor(runner(4.0, speed=1.5)), Actor(runner(4.0, speed=1.5))
    for part in (other.track.joints, other.track.tips):
        part[..., 1] = -part[..., 1] - 8.0      # towards +Y, from 8 m away
    other.build()
    together.settle({"a": one, "b": other})
    times = np.arange(0.0, 4.0, 0.05)
    assert min(np.linalg.norm((one.body(t)[0].joints[hips] - other.body(t)[0].joints[hips])[:2]) for t in times) > 0.5
    assert all(other.body(t)[1].mode == doll.FREE for t in times)       # no bump, no stagger
    assert one.body(2.6)[0].joints[hips][0] * other.body(2.6)[0].joints[hips][0] < 0.0     # each to its own side

    left, right = Actor(runner(4.0, speed=2.5)), Actor(runner(4.0, speed=2.5), aside=0.6)
    together.settle({"a": left, "b": right})
    assert max(abs(right.body(t)[0].joints[hips][0] - 0.6) for t in times) < 1e-6


class Thrower(Actor):
    """Throws something in a straight line from where its hand is, at one second, to a place it reaches 0.4 seconds later."""

    def __init__(self, track, to):
        self.to, self.stops = np.asarray(to, float), {}
        super().__init__(track)
        self.thing = SimpleNamespace(id="r", live={"size": 0.12})

    def thrown(self):
        start = self.body(1.0)[0].joints[doll.INDEX["hand_r"]]
        return [(self.thing, (1.0, "throw", start, None, 1.0, "r"))]

    def _flies(self, gone, time, size):
        stop = self.stops.get(f"{gone[5]}@{round(gone[0] * 1000)}")
        if stop is not None and time > stop[0]:
            return stop[1] * (1.0, 1.0, 0.0)
        return gone[2] + (self.to - gone[2]) * (time - gone[0]) / 0.4


@pytest.mark.parametrize("aim", ["chest", "past"])
def test_what_is_thrown_stops_at_whoever_it_meets_and_pushes_them(aim):
    two = Actor(runner(4.0), aside=1.6)
    chest = two.body(1.4)[0].joints[doll.INDEX["chest"]]
    one = Thrower(runner(), chest if aim == "chest" else chest + (0.0, 0.0, 1.5))
    one.take.cues, two.take.cues = [], []
    together.settle({"a": one, "b": two})
    if aim == "past":
        assert not one.stops and not two.shoves
        return
    when, where = one.stops["r@1000"]
    assert 1.0 < when <= 1.4 + 1e-6 and np.linalg.norm(where - two.body(when)[0].joints[doll.INDEX["chest"]]) < 0.3
    hit = two.shoves["r@1000:hit"]
    assert hit["start"] == when and hit["push"][0] > 0.5          # along the way it flew: away from the one that threw it
    assert one._flies(one.thrown()[0][1], when + 1.0, 0.12)[2] == 0.0
    calm = Actor(runner(4.0), aside=1.6)
    hips = doll.INDEX["pelvis"]
    assert two.body(when + 0.5)[0].joints[hips][0] - calm.body(when + 0.5)[0].joints[hips][0] > 0.03


class Catcher(Actor):
    """One that something can be thrown to: it can be told where to stand and turn."""

    def __init__(self, track, aside=0.0):
        self.faces, self._poses = {}, {}
        super().__init__(track, aside=aside)
        self.take.rig = "b"

    def build(self):
        super().build()
        events = [{"id": key + ":faces", "kind": "meet", "amount": 1.0, "clear": 0.0, **stand} for key, stand in self.faces.items()]
        if events:
            self.doll = self.plain = doll.Doll(self.track, events)


def test_what_is_thrown_to_somebody_is_caught_by_them_and_they_stand_and_turn_for_it():
    hips = doll.INDEX["pelvis"]
    two = Catcher(runner(4.0), aside=1.6)
    chest = two.body(1.4)[0].joints[doll.INDEX["chest"]]
    one = Thrower(runner(), chest)
    throw = SimpleNamespace(id="t", enabled=True, kind="gesture", start=0.5, duration=1.3, live={"gesture": "throw", "at": "b", "catch": True})
    one.build = lambda: None                    # it has nothing but the throw to do
    one.take.cues = [throw]
    together.settle({"a": one, "b": two})
    when, where = one.stops["r@1000"]
    assert one.caught["r@1000"] is two and not two.shoves     # caught, not hit
    caught, at, way, size, _ = two.catches["r@1000"]
    assert caught == when and size == 0.12 and way[0] > 0.5         # it came from the one that threw it
    stand = two.faces["r@1000"]
    assert stand["start"] < when - 1.0 and abs(abs(stand["face"]) - np.pi) < 0.6      # it looks back to where it came from
    still = [two.body(t)[0].joints[hips][:2] for t in (when - 0.3, when, when + 0.5)]
    assert max(np.linalg.norm(p - still[0]) for p in still) < 0.12    # it stands there for it
