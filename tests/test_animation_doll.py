"""The character that keeps its own balance, on a made-up runner."""
import math
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_doll as doll   # noqa: E402


def runner(seconds=4.0, speed=3.0, extra=0.0):
    """Swings its legs and moves towards -Y."""
    at = {"pelvis": (0, 0, .95), "spine_low": (0, 0, 1.05), "spine_mid": (0, 0, 1.15), "chest": (0, 0, 1.28),
          "neck": (0, 0, 1.47), "head": (0, 0, 1.55)}
    for side, x in (("l", 1), ("r", -1)):
        at.update({f"clavicle_{side}": (.03 * x, 0, 1.44), f"upper_arm_{side}": (.17 * x, 0, 1.42),
                   f"forearm_{side}": (.19 * x, .02, 1.14), f"hand_{side}": (.20 * x, -.02, .9),
                   f"thigh_{side}": (.09 * x, 0, .92), f"shin_{side}": (.09 * x, -.02, .5),
                   f"foot_{side}": (.09 * x, .02, .08), f"toe_{side}": (.09 * x, -.10, .02)})
    rest = np.array([at[role] for role in doll.ROLES], float)
    tip = {"head": (0, 0, 1.7), "hand_l": (.2, -.04, .75), "hand_r": (-.2, -.04, .75), "toe_l": (.09, -.16, .02), "toe_r": (-.09, -.16, .02)}
    rest_tips = np.array([tip[role] for role in doll.TIPS], float)
    count = round(seconds * 30) + 1
    joints, tips = np.empty((count, *rest.shape)), np.empty((count, *rest_tips.shape))
    turns = np.empty((count, len(doll.ROLES), 3, 3))
    for i in range(count):
        t = i / 30
        place = np.zeros_like(rest)
        for role in doll.ROLES:
            j, parent = doll.INDEX[role], doll.PARENTS[role]
            turn = turns[i, doll.INDEX[parent]] if parent else np.eye(3)
            phase = 2 * math.pi * 1.5 * t + (math.pi if role.endswith("_r") else 0)
            if role.startswith("thigh"):
                turn = doll.rotation((-0.55 * math.sin(phase), 0, 0))
            elif role.startswith("shin"):
                turn = doll.rotation((0.55 * max(0, math.cos(phase)), 0, 0)) @ turn
            turns[i, j] = turn
            place[j] = place[doll.INDEX[parent]] + turns[i, doll.INDEX[parent]] @ (rest[j] - rest[doll.INDEX[parent]]) if parent \
                else rest[j] + (0, -speed * t, 0)
        joints[i] = place
        for k, role in enumerate(doll.TIPS):
            tips[i, k] = place[doll.INDEX[role]] + turns[i, doll.INDEX[role]] @ (rest_tips[k] - rest[doll.INDEX[role]])
    return doll.Track(30, joints, tips, turns, rest, rest_tips, (0, -1, 0), 1.7, extra)


def rock(track, time=1.0, **more):
    place = doll.Doll(track).in_the_way(time, 0.1)
    assert place is not None
    return {"id": "r", "kind": "rock", "place": place, "size": 0.1, "amount": 1.0, "pause": 1.0, **more}


def hips(actor, time):
    return actor.pose(time)[1].joints[doll.INDEX["pelvis"]]


def test_nothing_happens_without_events():
    track = runner()
    actor = doll.Doll(track)
    assert actor.duration == pytest.approx(track.length, abs=0.04)
    inside, pose, angle, _ = actor.pose(1.7)
    assert not pose.changed and angle == 0 and inside == pytest.approx(1.7)
    np.testing.assert_allclose(pose.joints, track.at(1.7)[0], atol=1e-9)


def test_a_rock_trips_the_runner_who_stops_and_runs_on():
    track = runner()
    event = rock(track)
    actor = doll.Doll(track, [event])
    hit = actor.met.get("r") if actor.duration else None
    assert 1.0 < hit < 4
    modes = [state.mode for state in actor.states]
    order = [mode for i, mode in enumerate(modes) if i == 0 or mode != modes[i - 1]]
    assert order == [doll.FREE, doll.CATCH, doll.GATHER, doll.THINK, doll.RESUME, doll.FREE]
    assert actor.duration > track.length + event["pause"]
    standing = modes.index(doll.THINK) * doll.STEP + 0.4
    assert np.linalg.norm(hips(actor, standing) - hips(actor, standing + 0.3)) < 0.05
    assert hips(actor, actor.duration)[1] < hips(actor, standing)[1] - 1.0        # and further along the way
    for time in np.arange(0, actor.duration, 1 / 30):
        joints = actor.pose(time)[1].joints
        assert np.isfinite(joints).all()
        assert joints[:, 2].min() > track.floor - 0.06


def test_a_long_recovery_does_not_lose_the_rest_of_the_run():
    track = runner()
    actor = doll.Doll(track, [rock(track, pause=55.0)])
    assert actor.duration > 55.0 + track.length
    assert actor.states[-1].mode == doll.FREE
    assert actor.states[-1].tau >= track.duration - doll.STEP


def test_the_runner_can_look_elsewhere_after_catching_itself():
    track = runner()
    event = rock(track, pause=3.0)
    plain = doll.Doll(track, [event])
    assert plain.duration
    start = next(i for i, state in enumerate(plain.states) if state.mode == doll.THINK) * doll.STEP
    at = start + 0.8
    spot = np.array(event["place"]) + plain.rock_at("r", at)
    np.testing.assert_allclose(plain.pose(at)[3].look, spot, atol=1e-4)
    focus = hips(plain, at) + (3.0, -1.0, 0.6)
    directed = doll.Doll(track, [event, told("look", at - 0.4, place=focus, pause=1.0)])
    assert directed.duration == plain.duration
    _, seen, _, state = directed.pose(at)
    np.testing.assert_allclose(state.look, focus)
    assert np.linalg.norm(seen.turns["head"] - plain.pose(at)[1].turns["head"]) > 0.2
    for role in ("pelvis", "foot_l", "foot_r"):
        np.testing.assert_allclose(seen.joints[doll.INDEX[role]], plain.pose(at)[1].joints[doll.INDEX[role]], atol=1e-6)
    np.testing.assert_allclose(directed.pose(at + 1)[3].look, plain.pose(at + 1)[3].look)
    np.testing.assert_allclose(directed.pose(at)[3].look, focus)


def test_the_same_take_gives_the_same_performance_in_any_order():
    track = runner()
    event = rock(track)
    one, other = doll.Doll(track, [event]), doll.Doll(track, [event])
    late = other.pose(3.0)[1].joints
    for time in np.arange(0, 3.0, 0.1):
        one.pose(time)
    np.testing.assert_array_equal(one.pose(3.0)[1].joints, late)


def test_the_palm_stays_in_the_world_and_releases_beyond_reach():
    actor = doll.Doll(runner(speed=0.6))
    hand = doll.TIPS.index("hand_l")
    place = actor.pose(1.0)[1].tips[hand] + np.array((0.08, -0.16, 0.18))
    pins = {"hand_l": (place, 1.0)}
    for moment in (1.0, 1.15, 1.35, 1.05):
        held = actor.pose(moment, pins=pins)[1]
        assert np.linalg.norm(held.tips[hand] - place) < 0.01
    far = actor.pose(3.8, pins=pins)[1]
    np.testing.assert_allclose(far.joints, actor.pose(3.8)[1].joints, atol=1e-6)


def test_a_push_moves_the_character_that_way():
    track = runner()
    actor = doll.Doll(track, [{"id": "p", "kind": "push", "start": 1.0, "push": (2.5, 0, 0), "role": "chest", "amount": 1.0, "pause": 0.5}])
    assert hips(actor, 1.5)[0] > 0.1
    assert np.isfinite(hips(actor, actor.duration)).all()


def test_a_pull_reaches_its_place_and_swings_back():
    actor = doll.Doll(runner())
    before = actor.pose(1.0)[1].joints
    after = actor.pose(1.0, [("hand_l", np.array((0.1, -0.1, 0.25)))])[1].joints
    hand = doll.INDEX["hand_l"]
    assert np.linalg.norm(after[hand] - before[hand] - (0.1, -0.1, 0.25)) < 0.08
    points = [(0.0, (0, 0, 0)), (0.2, (0, 0, 0.2))]
    assert doll.pull_at(points, 1.0, 0.2, False, 1.0, 0.9) is None
    np.testing.assert_allclose(doll.pull_at(points, 1.0, 0.2, False, 1.0, 1.1), (0, 0, 0.1))
    assert doll.pull_at(points, 1.0, 0.2, False, 1.0, 1.2 + doll.SETTLED + 0.01) is None
    np.testing.assert_allclose(doll.pull_at(points, 1.0, 0.2, True, 1.0, 9.0), (0, 0, 0.2))


def test_keep_going_runs_on_without_a_jump():
    track = runner(extra=5.0)
    assert track.duration == pytest.approx(9.0)
    pelvis = np.array([track.at(t)[0][doll.INDEX["pelvis"]] for t in np.arange(0, 9.0, 1 / 30)])
    steps = np.linalg.norm(np.diff(pelvis, axis=0), axis=1)
    assert steps.max() < 0.13 and pelvis[-1, 1] < -25


@pytest.mark.parametrize("speed, push, lowest_head", [(3.0, None, 0.30), (0.8, (0, 5.0, 0), 0.75), (1.5, (5.0, 0, 0), 0.30)])
def test_a_fall_goes_to_the_ground_and_up_again(speed, push, lowest_head):
    """Over a rock, backwards onto the seat, and to the side."""
    track = runner(speed=speed)
    event = {**rock(track), "fall": True} if push is None else \
        {"id": "p", "kind": "push", "start": 1.0, "push": push, "role": "chest", "amount": 1.0, "pause": 1.0, "fall": True}
    actor = doll.Doll(track, [event])
    modes = []
    end = actor.duration
    for state in actor.states:
        if not modes or modes[-1] != state.mode:
            modes.append(state.mode)
    assert modes == [doll.FREE, doll.CATCH, doll.FALL, doll.THINK, doll.RESUME, doll.FREE]
    before, lowest = None, 9.0
    for time in np.arange(0, end, doll.STEP):
        _, pose, _, state = actor.pose(time)
        assert np.isfinite(pose.joints).all()
        assert pose.joints[:, 2].min() > track.floor - 0.04
        if before is not None:                              # nothing jumps
            moved = pose.joints - before
            assert np.linalg.norm(moved - moved[0], axis=1).max() < 0.45, (time, state.mode)
        before = pose.joints
        lowest = min(lowest, pose.joints[doll.INDEX["head"], 2])
    assert lowest < lowest_head
    assert hips(actor, end)[2] > 0.85


def test_a_strong_pull_makes_the_character_stagger_that_way():
    track = runner(speed=1.0)

    def pull(far):
        return {"id": "g", "kind": "grab", "start": 1.0, "role": "chest", "amount": 1.0, "latch": False,
                "points": [(0.0, (0, 0, 0)), (0.3, (far, 0, 0)), (1.0, (far, 0, 0))]}
    soft, hard = doll.Doll(track, [pull(0.10)]), doll.Doll(track, [pull(0.45)])
    assert soft.duration == pytest.approx(track.length, abs=0.04)
    assert {state.mode for state in soft.states} == {doll.FREE}
    assert hard.duration > track.length + 1.0
    assert hips(hard, 2.0)[0] > hips(soft, 2.0)[0] + 0.25
    assert hard.states[-1].mode == doll.FREE and np.abs(hard.states[-1].went).max() < 0.01
    # the same while the hand is still pulling, continued from the performance without it
    live = doll.Doll(track)
    assert live.duration
    live = live.branch(pull(0.45))
    for time in (1.2, 1.6, 2.4):
        np.testing.assert_allclose(live.pose(time)[1].joints, hard.pose(time)[1].joints, atol=1e-9)


def told(kind, start=1.0, **more):
    return {"id": kind, "kind": kind, "start": start, "amount": 1.0, "pause": 0.0, **more}


@pytest.mark.parametrize("aside, ahead", [(4, -9), (-5, -4), (2, 1)])
def test_it_goes_where_it_is_sent(aside, ahead):
    track = runner(extra=4.0)
    place = np.array((aside, ahead, 0.0))
    actor = doll.Doll(track, [told("go", place=place)])
    way = np.array([hips(actor, t / 30) for t in range(int(actor.duration * 30))])
    assert np.linalg.norm(way[:, :2] - place[:2], axis=1).min() < 0.5
    assert np.linalg.norm(np.diff(way, axis=0), axis=1).max() * 30 < 4.5     # it runs there and is never moved there
    assert actor.states[-1].done and all(state.mode == doll.FREE for state in actor.states)


def test_it_stops_at_the_place_when_told_to_wait_there():
    track = runner(extra=4.0)
    actor = doll.Doll(track, [told("go", place=(2, -8, 0), pause=1.0)])
    still = next(i for i, state in enumerate(actor.states) if state.mode == doll.THINK) * doll.STEP if actor.duration else 0
    assert np.linalg.norm(hips(actor, still)[:2] - (2, -8)) < 0.8
    assert actor.state(actor.duration).mode == doll.FREE


def test_waiting_adds_the_pause_and_a_slower_pace_the_time():
    track = runner()
    waits = doll.Doll(track, [told("wait", pause=2.0)])
    assert waits.duration > track.length + 2.0
    assert max(np.linalg.norm(state.lean) for state in waits.states) < 0.35
    slow = doll.Doll(track, [told("pace", amount=0.5)])
    assert slow.duration == pytest.approx(1.0 + (track.length - 1.0) * 2, abs=0.25)


def test_the_rock_goes_under_the_chosen_jump():
    track = runner()
    jumps = [told("jump", 0.5, id="first"), told("jump", 2.0, id="second")]
    actor = doll.Doll(track, jumps)
    assert actor.duration
    first, second = actor.under_jump("first"), actor.under_jump("second")
    assert second[1] < first[1] - 3.0 and second[2] == track.floor
    assert actor.under_jump("absent") is None
    obstacle = {**rock(track), "place": second}
    performed = doll.Doll(track, [*jumps, obstacle])
    assert performed.duration and "r" not in performed.met


def test_a_jump_clears_the_rock_that_trips_the_runner_otherwise():
    track = runner()
    event = rock(track)
    hit = doll.Doll(track, [event])
    assert hit.duration and "r" in hit.met
    over = doll.Doll(track, [event, told("jump", hit.met["r"] - doll.Doll.CROUCH - 0.2, amount=1.5)])
    assert over.duration == pytest.approx(track.length, abs=0.8) and "r" not in over.met
    high = [hips(over, t / 30)[2] for t in range(int(over.duration * 30))]
    assert 1.15 < max(high) < 1.5
    assert over.pose(over.duration)[1].joints[:, 2].min() > track.floor - 0.03


@pytest.mark.parametrize("speed", [1.3, 3.0, 4.5])
def test_a_rock_can_be_jumped_over_wherever_it_lies(speed):
    track = runner(speed=speed)
    for time in (0.8, 1.2):
        event = rock(track, time, size=0.12, hop=True)
        actor = doll.Doll(track, [event])
        assert actor.duration and "r" not in actor.met
        begin = actor.hopped()["r"]
        over = actor.over("r", "rock", begin, 1.5)
        assert begin + 0.4 < over < begin + 1.5
        assert max(hips(actor, begin + t / 30)[2] for t in range(20)) > hips(doll.Doll(track), begin)[2] + 0.15


@pytest.mark.parametrize("fall", [False, True])
def test_a_slippery_spot_takes_the_foot_away(fall):
    track = runner()
    event = rock(track, slick=True, size=0.5, fall=fall)
    actor = doll.Doll(track, [event])
    assert actor.duration > track.length + 1.0 and "r" in actor.met
    assert min(state.lean[0] for state in actor.states) < -0.3       # it runs towards -Y: this is leaning back
    assert any(state.mode == doll.FALL for state in actor.states) == fall


def test_it_looks_at_a_place_and_goes_on():
    track = runner()
    actor = doll.Doll(track, [told("look", place=(6, -6, 1.5), pause=1.0)])
    assert actor.duration == pytest.approx(track.length, abs=0.05)
    seen = actor.pose(1.8)[1].turns["head"] @ (0, -1, 0)
    assert seen[0] > 0.4
    assert not actor.pose(3.5)[1].changed or abs((actor.pose(3.5)[1].turns["head"] @ (0, -1, 0))[0]) < 0.05


def test_a_standing_character_walks_to_the_place_and_goes_on_there():
    track = runner(seconds=3.0, speed=0.0)
    actor = doll.Doll(track, [told("go", place=(2.0, 1.5, 0.0))])
    way = np.array([actor.pose(t / 30)[1].joints for t in range(int(actor.duration * 30))])
    assert doll.WALK in [state.mode for state in actor.states] and actor.states[-1].mode == doll.FREE
    np.testing.assert_allclose(way[-1, 0, :2], (2.0, 1.5), atol=0.3)
    assert np.linalg.norm(np.diff(way[:, 0], axis=0), axis=1).max() * 30 < 1.8
    assert way[:, :, 2].min() > track.floor - 0.05
    facing = actor.state(actor.duration).heading            # it stays turned the way it came
    assert math.cos(facing - math.atan2(1.5, 2.0)) > 0.8


def test_a_push_on_the_way_does_not_make_it_forget_the_place():
    track = runner(seconds=3.0, speed=0.0)
    push = {"id": "p", "kind": "push", "start": 2.0, "push": (0, 1.8, 0), "amount": 1.0, "pause": 0.5}
    actor = doll.Doll(track, [told("go", place=(3.0, 0.0, 0.0)), push])
    end = hips(actor, actor.duration)
    modes = [state.mode for state in actor.states]
    assert doll.CATCH in modes and np.linalg.norm(end[:2] - (3.0, 0.0)) < 0.3


def test_the_feet_follow_stairs_up_and_down_again():
    def stairs(x, y, z):
        step = min(4, max(0, math.floor((-y - 4.0) / 0.35) + 1)) * 0.16
        return step if y > -8.0 else 0.0
    track = runner(speed=2.5)
    actor = doll.Doll(track, [], stairs)
    way = np.array([actor.pose(t / 60)[1].joints for t in range(int(actor.duration * 60))])
    assert max(state.level for state in actor.states) == pytest.approx(0.64, abs=0.05)
    assert abs(actor.states[-1].level) < 0.05
    for side in "lr":
        for place in way[:, doll.INDEX[f"foot_{side}"]]:
            assert place[2] > stairs(*place) + track.ankle - 0.06
    assert np.abs(np.diff(way[:, 0, 2])).max() * 60 < 3.0        # the hips glide up


def test_flat_ground_changes_nothing():
    track = runner()
    actor = doll.Doll(track, [], lambda x, y, z: track.floor + 0.004)
    assert not actor.pose(1.7)[1].changed


class Room:
    """Flat ground with a box in it: x and y of its corners."""

    def __init__(self, *box):
        self.box = np.array(box, float).reshape(2, 2)

    def __call__(self, x, y, z):
        return 0.0

    def wall(self, start, way, far):
        with np.errstate(divide="ignore", invalid="ignore"):
            hits = np.sort((self.box - start[:2]) / way[:2], axis=0)
        near, back = np.nanmax(hits[0]), np.nanmin(hits[1])
        return min(far, max(0.0, near)) if near < back and back > 0 else far


def test_it_goes_around_a_table_and_still_gets_to_the_place():
    track = runner(speed=2.5, extra=4.0)
    actor = doll.Doll(track, [told("go", 0.2, place=(0.0, -9.0, 0.0))], Room(-0.6, -5.5, 0.9, -4.5))
    way = np.array([hips(actor, t / 30) for t in range(int(actor.duration * 30))])
    inside = (way[:, 0] > -0.6) & (way[:, 0] < 0.9) & (way[:, 1] > -5.5) & (way[:, 1] < -4.5)
    assert not inside.any() and [ident for ident, _ in actor.states[-1].done] == ["go"]


def test_it_runs_into_a_wall_that_leaves_no_way_and_turns_back():
    class Corner(Room):
        def wall(self, start, way, far):
            return min(Room(-4, -8.3, 4, -8).wall(start, way, far), Room(-1.3, -8, -1, -3).wall(start, way, far),
                       Room(1, -8, 1.3, -3).wall(start, way, far))
    track = runner(speed=3.0, extra=3.0)
    actor = doll.Doll(track, [], Corner(0, 0, 0, 0))
    way = np.array([hips(actor, t / 30) for t in range(int(actor.duration * 30))])
    assert actor.states[-1].bumps >= 1 and doll.CATCH in [state.mode for state in actor.states]
    assert way[:, 1].min() > -8.1 and way[-1, 1] > way[:, 1].min() + 1.0


def test_stairs_are_no_wall_and_an_edge_is_not_walked_over():
    class Stairs:
        def __call__(self, x, y, z):
            if abs(x) > 1.5 or y < -9:
                return None
            return min(6, max(0, math.floor((-y - 2.0) / 0.35) + 1)) * 0.17

        def wall(self, start, way, far):
            for k in range(int(far / 0.02) + 1):
                place = start + way * k * 0.02
                if (self(*place) or 0.0) > place[2]:
                    return k * 0.02
            return far
    track = runner(speed=1.8, extra=2.0)
    actor = doll.Doll(track, [], Stairs())
    way = np.array([hips(actor, t / 30) for t in range(int(actor.duration * 30))])
    assert max(state.level for state in actor.states) == pytest.approx(1.02, abs=0.06)
    top = next(i for i, state in enumerate(actor.states) if state.level > 0.9) // 2
    assert np.abs(way[:top, 0]).max() < 0.3                         # straight up
    assert way[:, 1].min() > -9.2 and np.abs(way[top:, 0]).max() < 1.6      # and it stays on the platform


@pytest.mark.parametrize("mood", [mood for mood in doll.MOODS if mood != "normal"])
def test_a_mood_changes_the_posture_and_leaves_the_feet_on_the_ground(mood):
    track = runner(speed=1.8)
    plain = doll.Doll(track)
    actor = doll.Doll(track, [{"id": "m", "kind": "mood", "mood": mood, "start": 1.0, "amount": 1.0}])
    np.testing.assert_allclose(actor.pose(0.9)[1].joints, plain.pose(0.9)[1].joints, atol=1e-9)
    last, most = None, 0.0
    for i in range(60, int(actor.duration * 60)):
        inside, pose, _, state = actor.pose(i / 60)
        assert np.isfinite(pose.joints).all()
        low = pose.joints[[doll.INDEX["foot_l"], doll.INDEX["foot_r"]], 2].min()
        assert low > track.floor + track.ankle - 0.03
        if last is not None:
            assert np.abs(pose.joints - last).max() * 60 < 14
        last, source = pose.joints, track.at(inside)[0]
        most = max(most, np.abs((pose.joints - pose.joints[0]) - (source - source[0])).max())
    assert np.abs(state.style - doll.MOODS[mood]).max() < 0.02
    assert most > 0.03


def test_a_mood_ends_and_a_limp_hurries_over_the_bad_leg():
    track = runner(speed=1.8, extra=4.0)
    actor = doll.Doll(track, [{"id": "a", "kind": "mood", "mood": "limping left", "start": 0.0, "amount": 1.0},
                              {"id": "b", "kind": "mood", "mood": "normal", "start": 4.0, "amount": 1.0}])
    actor.duration
    limping = actor.states[60:240]
    bad = np.mean([s.rate for s in limping if s.favour > 0.3])
    good = np.mean([s.rate for s in limping if s.favour < -0.3])
    assert bad > good
    assert not actor.states[-1].style.any()


def test_directions_seen_from_the_character():
    track = runner(speed=1.8, extra=6.0)
    left = doll.Doll(track, [{"id": "g", "kind": "go", "own": [1.0, 4.0, 0.0], "start": 1.0, "amount": 1.0, "pause": 0.0}])
    end = hips(left, left.duration)
    assert end[0] > 2.0                             # it runs towards -Y, so left is +X
    assert left.over("g", "go", 1.0, 0.0) > 1.5
    pushed = doll.Doll(track, [{"id": "p", "kind": "push", "push": [0.0, 2.6, 0.0], "own": True, "start": 1.0, "amount": 1.0,
                                "pause": 1.0, "role": "chest"}])
    assert hips(pushed, 1.6)[0] > 0.15
    over = pushed.over("p", "push", 1.0, 1.0)
    assert over > 2.0 and pushed.state(over + 0.05).mode == doll.FREE


def test_a_slippery_spot_lies_where_a_foot_comes_down():
    track = runner(speed=1.8, extra=4.0)
    for time in (0.5, 1.1, 1.7):
        place = doll.Doll(track).in_the_way(time, 0.5, slick=True)
        actor = doll.Doll(track, [{"id": "s", "kind": "rock", "slick": True, "place": place, "size": 0.5, "amount": 1.0, "pause": 1.0}])
        actor.duration
        assert time < actor.met["s"] < time + 1.6


@pytest.mark.parametrize("gesture", list(doll.GESTURES))
def test_a_gesture_comes_and_goes(gesture):
    track = runner(speed=1.8, extra=4.0)
    actor = doll.Doll(track, [{"id": "g", "kind": "gesture", "gesture": gesture, "start": 1.0, "amount": 1.0, "pause": 2.0}])
    plain = doll.Doll(track)
    actor.duration
    over = actor.over("g", "gesture", 1.0, 2.0)
    begun = dict(actor.states[-1].acts)["g"]
    assert over >= begun + 1.9
    last = None
    for i in range(int((begun - 0.1) * 60), int((over + 0.2) * 60)):
        joints = actor.pose(i / 60)[1].joints
        assert np.isfinite(joints).all() and (last is None or np.abs(joints - last).max() * 60 < 14)
        last = joints
    if gesture in doll.STANDING:
        assert np.linalg.norm(hips(actor, begun + 1.5) - hips(actor, begun + 0.5)) < 0.45      # it stands
        assert actor.duration > plain.duration + 2.0
    else:
        np.testing.assert_allclose(actor.pose(over + 0.1)[1].joints, plain.pose(over + 0.1)[1].joints, atol=1e-6)


def seated(gesture, ground=None):
    track = runner(speed=1.8, extra=4.0)
    actor = doll.Doll(track, [{"id": "g", "kind": "gesture", "gesture": gesture, "start": 1.0, "amount": 1.0, "pause": 5.0}], ground=ground)
    assert actor.duration
    begun = dict(actor.states[-1].acts)["g"]
    return track, actor.pose(begun + 2.5)[1].joints, actor.pose(begun + 0.0)[1].joints


def test_sitting_down_reaches_the_ground_a_chair_or_the_bench_behind():
    body, foot = doll.INDEX["pelvis"], doll.INDEX["foot_l"]
    track, low, _ = seated("sit on the ground")
    _, chair, _ = seated("sit")
    assert low[body][2] - track.floor < 0.12 * doll.Doll(track).H
    assert 0.2 < chair[body][2] - low[body][2] < 0.7
    for joints in (low, chair):
        assert abs(joints[foot][2] - track.floor) < 0.15 and joints[foot][1] < joints[body][1] - 0.2     # feet ahead, on the floor
    _, bench, _ = seated("sit", lambda x, y, top: 0.60 if y > chair[body][1] - 0.15 and top >= 0.60 else track.floor)
    assert bench[body][2] > chair[body][2] + 0.05


def test_the_left_hand_can_wave():
    track = runner(speed=1.8)
    high = {}
    for side in "lr":
        actor = doll.Doll(track, [{"id": "g", "kind": "gesture", "gesture": "wave", "side": side, "start": 0.5, "amount": 1.0, "pause": 2.0}])
        joints = actor.pose(1.5)[1].joints
        high[side] = joints[doll.INDEX["hand_l"], 2] - joints[doll.INDEX["hand_r"], 2]
    assert high["l"] > 0.3 and high["r"] < -0.3


def test_a_rock_that_is_hit_rolls_ahead_and_comes_to_rest():
    track = runner()
    event = rock(track)
    actor = doll.Doll(track, [event])
    actor.duration
    hit = actor.met["r"]
    assert not actor.rock_at("r", hit).any()
    soon, late, last = (actor.rock_at("r", hit + t) for t in (0.2, 2.0, 2.5))
    assert soon[1] < -0.05 and late[1] < soon[1] and abs(last[1] - late[1]) < 0.01 and abs(late[1]) < 1.0


def test_what_it_goes_somewhere_for_begins_when_it_stands_there():
    place = [0.3, -4.0, 0.0]
    one = doll.Doll(runner(8.0, speed=1.3), [
        {"id": "a:to", "kind": "go", "start": 0.5, "amount": 1.0, "pause": 2.7, "place": place},
        {"id": "a:pick", "kind": "gesture", "gesture": "pick something up", "start": 0.5, "amount": 1.0, "pause": 2.6, "after": "a:to"}])
    assert one.duration > 8.0
    arrived, begun = dict(one.states[-1].done)["a:to"], dict(one.states[-1].acts)["a:pick"]
    assert 2.0 < arrived < begun < arrived + 2.5            # not at 0.5, when it was told
    _, pose, _, state = one.pose(begun + 0.9)
    assert state.mode == doll.THINK
    assert np.linalg.norm((pose.joints[doll.INDEX["pelvis"]] - place)[:2]) < 0.3
    assert pose.joints[doll.INDEX["hand_r"]][2] < 0.45      # the hand is down
    assert sum(1 for ident, _ in one.states[-1].done if ident == "a:pick") == 1        # one stop, not two


def test_it_walks_to_a_seat_turns_its_back_to_it_and_sits_down():
    place, face = [0.8, -3.0, 0.0], 0.0         # it runs towards -Y; the seat wants it to look along +X
    one = doll.Doll(runner(8.0, speed=1.3), [
        {"id": "s:to", "kind": "meet", "start": 0.5, "amount": 1.0, "pause": 3.2, "place": place, "face": face, "clear": 0.0},
        {"id": "s", "kind": "gesture", "gesture": "sit", "start": 0.5, "amount": 1.0, "pause": 3.0, "after": "s:to"}])
    assert one.duration > 8.0
    arrived, begun = dict(one.states[-1].done)["s:to"], dict(one.states[-1].acts)["s"]
    assert 1.5 < arrived <= begun < arrived + 0.5
    _, pose, _, state = one.pose(begun + 1.5)
    hips = pose.joints[doll.INDEX["pelvis"]]
    assert hips[2] < 0.80                       # down, from 0.95
    assert abs(math.remainder(state.heading - face, math.tau)) < 0.2
    assert np.linalg.norm(hips[:2] - (place[0] - 0.23 * one.H, place[1])) < 0.25     # the hips went back, onto the seat
    _, later, _, _ = one.pose(begun + 6.0)
    assert later.joints[doll.INDEX["pelvis"]][2] > 0.85     # and it got up again


def test_it_goes_behind_a_thing_it_has_passed_and_faces_it():
    place = [0.6, -3.0, 0.0]
    one = doll.Doll(runner(8.0, speed=1.3), [
        {"id": "k:to", "kind": "meet", "start": 2.8, "amount": 1.0, "pause": 0.8, "place": place, "face": -math.pi / 2, "clear": 0.0},
        {"id": "k", "kind": "gesture", "gesture": "line up", "start": 2.8, "amount": 1.0, "pause": 0.6, "after": "k:to"}])
    over = one.over("k", "gesture", 2.8, 0.6)
    assert dict(one.states[-1].done)["k:to"] < over     # not over before it is there
    _, pose, _, state = one.pose(over)
    assert abs(math.remainder(state.heading + math.pi / 2, math.tau)) < 0.3
    assert np.linalg.norm(pose.joints[doll.INDEX["pelvis"]][:2] - place[:2]) < 0.75


def _lift(high, latch=False):
    return {"id": "g", "kind": "grab", "role": "pelvis", "start": 1.0, "latch": latch,
            "points": [(0.0, (0, 0, 0)), (0.4, (0, 0, high)), (1.0, (0, 0, high))]}


def _lifted(actor, track, pull, time):
    value = doll.pull_at(pull["points"], pull["start"], 0.0, pull["latch"], 1.0, time)
    _, pose, _, state = actor.pose(time, [("pelvis", value * track.height)] if value is not None else [])
    low = min(pose.joints[doll.INDEX[f"foot_{side}"], 2] for side in "lr") - track.floor
    return (pose.joints[doll.INDEX["pelvis"], 2] - track.floor) / track.height, low / track.height, state


@pytest.mark.parametrize("high, falls", [(0.2, False), (0.6, True)])
def test_with_physics_a_lifted_body_hangs_and_falls_when_it_is_let_go(high, falls):
    track = runner(6.0, 1.4)
    pull = _lift(high)
    actor = doll.Doll(track, [pull, {"id": "physics", "kind": "physics"}])
    stands = _lifted(actor, track, pull, 0.9)[0]
    hips_, feet, state = _lifted(actor, track, pull, 1.8)
    assert hips_ > stands + high - 0.08 and feet > high - 0.12            # the whole body is in the air, legs hanging
    assert state.mode == doll.FREE
    modes = {_lifted(actor, track, pull, time)[2].mode for time in np.arange(2.0, 4.0, 0.1)}
    assert (doll.FALL in modes) == falls
    lowest = min(_lifted(actor, track, pull, time)[0] for time in np.arange(2.0, 4.0, 0.1))
    assert lowest < 0.2 if falls else stands - 0.25 < lowest < stands - 0.02     # down on the ground, or the knees gave
    assert _lifted(actor, track, pull, 2.6)[2].hang == 0.0
    actor.state(60.0)
    assert actor.end is not None and abs(_lifted(actor, track, pull, actor.end)[0] - stands) < 0.06     # up again


def test_without_physics_a_lifted_body_keeps_its_feet_near_the_ground():
    track = runner(6.0, 1.4)
    pull = _lift(0.6)
    assert _lifted(doll.Doll(track, [pull]), track, pull, 1.8)[2].hang == 0.0


def test_with_physics_a_body_that_is_held_stays_up():
    track = runner(6.0, 1.4)
    pull = _lift(0.4, latch=True)
    actor = doll.Doll(track, [pull, {"id": "physics", "kind": "physics"}])
    assert abs(_lifted(actor, track, pull, 4.0)[2].hang - (0.4 - 0.05) * track.height) < 1e-6


def test_a_hand_that_lifts_it_right_now_has_physics_too():
    track = runner(6.0, 1.4)
    actor = doll.Doll(track, [{"id": "physics", "kind": "physics"}])
    pull = {"id": "", "kind": "grab", "start": 1.0, "points": [(0.0, (0.0, 0.0, 0.0))], "latch": True, "role": "pelvis"}
    live = actor.branch(pull)                   # what the page does while the mouse holds the character
    assert live.physics
    pull["points"].append((0.5, (0.0, 0.0, 0.5)))
    _, pose, _, state = live.pose(1.5, [("pelvis", np.array((0.0, 0.0, 0.5)) * track.height)])
    feet = [pose.joints[doll.INDEX[f"foot_{side}"]] for side in "lr"]
    assert state.hang > 0.4 * track.height
    assert min(foot[2] for foot in feet) - track.floor > 0.3 * track.height        # both feet off the ground
    assert abs(feet[0][2] - feet[1][2]) < 0.05 * track.height                      # hanging side by side, not in a stride


def test_the_soles_and_the_seat_are_measured_on_the_body():
    plain = runner()
    low = plain.floor - 0.05
    track = doll.Track(30, plain.joints, plain.tips, plain.turns, plain.rest, plain.rest_tips, (0, -1, 0), 1.7, sole=low, sits=0.1)
    assert track.floor == pytest.approx(low) and track.ankle == pytest.approx(plain.ankle + 0.05) and track.sits == 0.1
    hips = doll.INDEX["pelvis"]
    for one, high in ((plain, plain.floor), (track, low)):
        stands = doll.Doll(one, [], lambda x, y, z: high)       # on ground as high as its own soles nothing changes
        assert stands.pose(1.0)[1].joints[hips][2] == pytest.approx(one.at(1.0)[0][hips][2], abs=0.02)
    wild = doll.Track(30, plain.joints, plain.tips, plain.turns, plain.rest, plain.rest_tips, (0, -1, 0), 1.7, sole=-5.0, sits=3.0)
    assert plain.floor - wild.floor == pytest.approx(0.08 * 1.7) and wild.sits == 0.17      # a train on the ground is no shoe


class Solid:
    """Ground made of boxes: (low x, low y, high x, high y, top), all from the floor up."""

    def __init__(self, *boxes):
        self.boxes = boxes

    def __call__(self, x, y, z):
        return max((top for a, b, c, d, top in self.boxes if a <= x < c and b <= y < d and top <= z), default=0.0)

    def near(self, x, y, z, far):
        return any(math.dist((x, y, z), (min(c, max(a, x)), min(d, max(b, y)), min(top, z))) < far for a, b, c, d, top in self.boxes)

    def wall(self, start, way, far):
        for k in range(int(far / 0.04) + 1):
            x, y = start[0] + way[0] * k * 0.04, start[1] + way[1] * k * 0.04
            if any(a <= x < c and b <= y < d and start[2] < top for a, b, c, d, top in self.boxes):
                return k * 0.04
        return far


@pytest.mark.parametrize("deep", [0.215, 0.28])
def test_one_step_of_the_stairs_at_a_time(deep):
    stairs = [(1.0 + deep * k, -0.7, 1.0 + deep * (k + 1), 0.7, 0.17 * (k + 1)) for k in range(8)]
    ground = Solid(*stairs, (1.0 + deep * 8, -0.7, 5.0, 0.7, 1.36))
    actor = doll.Doll(runner(seconds=3.0, speed=0.0), [told("go", place=(4.0, 0.0, 1.36))], ground)
    assert actor.duration > 3.0
    stood, last = {"l": [], "r": []}, None
    for state in actor.states:
        for side in "lr":
            place = getattr(state, f"foot_{side}")
            if last is not None and np.linalg.norm(place - getattr(last, f"foot_{side}")) < 0.0008 and 1.0 < state.body[0] < 1.0 + deep * 7 and state.mode == doll.WALK:
                stood[side].append(round((place[2] - actor.track.floor - actor.track.ankle) / 0.17, 1))
        last = state
    steps = [sorted(set(stood[side])) for side in "lr"]
    assert all(abs(step - round(step)) < 0.11 for side in steps for step in side), steps        # on a step, not in one
    every = {round(step) for side in steps for step in side}
    assert len(every) >= 6 and not {round(step) for step in steps[0]} & {round(step) for step in steps[1]}, steps
    assert abs(actor.states[-1].level - 1.36) < 0.05


def test_a_door_that_is_shut_stops_it_until_it_is_opened():
    walls = Solid((2.0, -12.0, 2.1, -0.45, 2.5), (2.0, 0.45, 2.1, 12.0, 2.5))
    leaf = {"from": (2.05, -0.45), "to": (2.05, 0.45), "low": 0.0, "high": 2.0, "turns": []}
    go = [told("go", place=(4.0, 0.0, 0.0))]
    end = lambda leaves: hips(actor := doll.Doll(runner(seconds=3.0, speed=0.0), go, walls, leaves), actor.duration)[0]      # noqa: E731
    assert 1.4 < end([leaf]) < 1.85             # right before it
    assert abs(end([]) - 4.0) < 0.3
    assert abs(end([{**leaf, "turns": [(-5.0, 1.5)]}]) - 4.0) < 0.3                 # somebody opened it
    assert 1.4 < end([{**leaf, "turns": [(-5.0, 1.5), (-3.0, 0.0)]}]) < 1.85        # and closed it again


@pytest.mark.parametrize("speed, place", [(3.0, (1.5, 0.0, 0.0)), (5.0, (3.5, -0.2, 0.0)), (5.0, (4.5, 0.3, 0.0)), (6.5, (1.5, 0.0, 0.0)),
                                          (3.0, (1.0, -2.5, 0.0))])
def test_what_it_does_at_a_place_begins_when_it_stands_there_not_where_it_came_to_a_stop(speed, place):
    track = runner(speed=speed, extra=10.0)
    actor = doll.Doll(track, [{"id": "g", "kind": "go", "start": 0.5, "amount": 1.0, "pause": 2.7, "place": list(place)},
                              {"id": "p", "kind": "gesture", "gesture": "pick something up", "start": 0.5, "amount": 1.0,
                               "pause": 2.6, "after": "g"}])
    actor.duration
    begun = next(dict(state.acts)["p"] for state in actor.states if "p" in dict(state.acts))
    off = np.linalg.norm((hips(actor, begun + 0.6) - np.array(place))[:2])
    assert off < 0.30, f"it picks the thing up {off:.2f} m from where it was sent to"


def test_it_takes_a_thing_from_another_side_when_somebody_stands_where_it_would_take_it_from():
    track = runner(speed=1.3, extra=20.0)
    thing, place = np.array((2.5, 0.2, 0.0)), [2.0, 0.2, 0.0]
    other = np.array((1.95, 0.35, 0.0))                  # right on the place it would stand at
    actor = doll.Doll(track, [{"id": "g", "kind": "go", "start": 0.5, "amount": 1.0, "pause": 2.7, "place": place,
                               "around": [2.5, 0.2]},
                              {"id": "p", "kind": "gesture", "gesture": "pick something up", "start": 0.5, "amount": 1.0,
                               "pause": 2.6, "after": "g"}])
    actor.company = [(lambda time: other, 0.16 * track.height, 1)]
    actor.duration
    begun = next((dict(state.acts)["p"] for state in actor.states if "p" in dict(state.acts)), None)
    assert begun is not None and begun < 14.0, "it never gets to the thing"
    stands = hips(actor, begun + 0.6)
    assert np.linalg.norm((stands - other)[:2]) > 0.3 * track.height         # not in the other one
    assert np.linalg.norm((stands - thing)[:2]) < 0.45 * track.height        # and as near to the thing as it would have been


def test_a_new_round_begins_as_the_last_one_ended():
    plain = runner()
    joints = plain.joints.copy()
    hand = doll.INDEX["hand_l"]
    joints[:, hand, 2] += np.linspace(0.0, 0.3, len(joints))     # the hand drifts up: the end of a round is not its beginning
    track = doll.Track(plain.fps, joints, plain.tips, plain.turns, plain.rest, plain.rest_tips, plain.forward, plain.height, extra=4.0)
    assert track.loop is not None and track.seam is not None

    def steps(raw):
        times = np.arange(3.0, 7.5, 1 / 60)
        hands = np.array([track.at(t, raw)[0][hand] - track.at(t, raw)[0][doll.INDEX["pelvis"]] for t in times])
        return np.linalg.norm(np.diff(hands, axis=0), axis=1)

    assert steps(True).max() > 0.05             # the rig's own animation jumps there
    assert steps(False).max() < 0.02            # the doll's does not
    end = track.loop[1] / track.fps
    assert np.allclose(track.at(end + 1e-4)[0], track.at(end)[0], atol=2e-3)
    assert track.eased(end + 1.0) == 0.0 and np.allclose(track.at(end + 0.4)[0], track.at(end + 0.4, True)[0])
    figure = doll.Doll(track)
    state = figure.state(end + 0.05)
    _, pose, _, _ = figure.pose(end + 0.05)
    assert pose.changed and not np.allclose(figure.source(state), pose.joints, atol=1e-3)   # the rig is moved to where the pose is
