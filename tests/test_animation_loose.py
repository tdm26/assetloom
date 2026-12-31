"""Small things that physics moves in the Animation tab."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import animation_loose as loose   # noqa: E402

STEP = 1.0 / 60.0


def test_a_ball_in_the_air_falls_bounces_and_comes_to_rest():
    nobody = np.full((240, 1, 3), 100.0)
    way = loose.path((0.0, 0.0, 1.2), 0.11, 0.0, 9.81, nobody, 0.08, STEP)
    high = way[:, 2] + 1.2
    assert high.min() >= 0.11 - 1e-9 and abs(high[-1] - 0.11) < 1e-6       # never in the ground, and on it at the end
    landed = int(np.argmax(high <= 0.11 + 1e-9))
    assert 0.40 < landed * STEP < 0.55 and high[landed + 1:landed + 30].max() > 0.2     # it bounces up again
    assert not way[:, :2].any()                 # straight down


def test_a_foot_kicks_the_ball_the_way_it_goes():
    feet = np.zeros((360, 1, 3))
    feet[:, 0, 1] = -3.0 + 2.0 * np.arange(360) * STEP      # a foot that goes along y, 2 m a second, on the ground
    feet[:, 0, 2] = 0.05
    way = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, feet, 0.08, STEP)
    met = int(np.argmax(way[:, 1] > 0.0))
    assert abs(feet[met, 0, 1]) < 0.3           # when the foot was there
    assert way[-1, 1] > 1.0 and abs(way[-1, 0]) < 1e-6 and way[:, 2].max() > 0.02      # ahead of the foot, and off the ground
    resting = loose.path((1.0, 0.0, 0.11), 0.11, 0.0, 9.81, feet, 0.08, STEP)
    assert not resting.any()                    # a ball beside the way stays where it is


def test_a_ball_bounces_off_a_thing_and_off_a_body():
    nobody = np.full((360, 1, 3), 100.0)
    feet = np.zeros((360, 1, 3))
    feet[:, 0, 1] = -1.0 + 3.0 * np.arange(360) * STEP      # a kick along y
    feet[:, 0, 2] = 0.05
    kick = np.concatenate((feet[:40], nobody[40:]))
    free = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, kick, 0.08, STEP)
    box = lambda x, y: 1.0 if 1.5 <= y <= 2.5 and -1.0 <= x <= 1.0 else None     # noqa: E731
    stopped = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, kick, 0.08, STEP, high=box)
    assert free[-1, 1] > 2.0                    # nothing in its way: it rolls far
    assert stopped[:, 1].max() < 1.5 and stopped[-1, 1] < stopped[:, 1].max() - 0.05    # it came back from the box
    on_it = loose.path((0.0, 2.0, 1.8), 0.11, 0.0, 9.81, nobody, 0.08, STEP, high=box)
    assert abs(on_it[-1, 2] + 1.8 - 1.11) < 1e-6                                  # dropped on it, it lies on top
    bodies = np.zeros((360, 1, 3))
    bodies[:, 0] = (0.0, 1.5, 0.3)
    back = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, kick, 0.08, STEP, bodies=bodies, wide=0.15)
    assert back[:, 1].max() < 1.5 and back[-1, 1] < back[:, 1].max() - 0.05


def test_a_ball_that_rolls_turns_as_far_as_it_goes():
    way = np.zeros((101, 3))
    way[:, 1] = np.linspace(0.0, 2 * np.pi * 0.11 / 4, 101)       # a quarter of its girth along y
    turned = loose.turns(way, 0.11)
    w, x, y, z = turned[-1]
    assert abs(2 * np.arccos(w) - np.pi / 2) < 1e-6 and x < -0.7 and abs(y) + abs(z) < 1e-9     # a quarter turn, top goes ahead
    assert np.allclose(turned[0], (1, 0, 0, 0))
    held = loose.turns(way, 0.11, until=51)
    assert np.allclose(held[50], held[-1]) and abs(2 * np.arccos(held[-1][0]) - np.pi / 4) < 1e-2    # in a hand it stays as it is


def test_a_ball_that_rolls_one_way_and_then_another_turns_like_a_real_one():
    quarter = 2 * np.pi * 0.11 / 4
    way = np.zeros((201, 3))
    way[:101, 1] = np.linspace(0.0, quarter, 101)
    way[100:, 1] = quarter
    way[100:, 0] = np.linspace(0.0, quarter, 101)
    w, x, y, z = loose.turns(way, 0.11)[-1]
    # what was on top goes ahead along y first; the turn along x then leaves it there, pointing along y
    top = np.array((2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)))
    assert np.allclose(top, (0.0, 1.0, 0.0), atol=1e-6)


def test_a_ball_that_is_kicked_to_somebody_goes_their_way():
    feet = np.zeros((360, 1, 3))
    feet[:, 0, 1] = -3.0 + 2.0 * np.arange(360) * STEP      # the foot goes along y
    feet[:, 0, 2] = 0.05
    aim = np.tile((4.0, 3.0, 0.9), (360, 1))                # the other one stands off to the side
    way = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, feet, 0.08, STEP, aim=aim)
    gone = way[-1, :2]
    assert np.linalg.norm(gone) > 1.0 and abs(gone[1] / gone[0] - 0.75) < 0.1      # along the line to them, not along the foot's way


def test_only_the_one_that_was_told_aims_and_a_foot_gets_to_the_ball():
    feet = np.full((360, 8, 3), 100.0)          # two characters, four points of the feet each
    feet[:, 4, 0] = 0.0                         # the second one's foot goes along y to the ball
    feet[:, 4, 1] = -3.0 + 2.0 * np.arange(360) * STEP
    feet[:, 4, 2] = 0.05
    aim = np.tile((4.0, 3.0, 0.9), (360, 1))
    bodies = feet[:, 4:5]                       # the same foot is something a ball bounces off, but it is thin
    way = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, feet, 0.08, STEP, bodies=bodies, wide=[0.0], aim=[aim, None])
    assert way[-1, 1] > 1.0 and abs(way[-1, 0]) < 0.05      # kicked ahead by the second one, who does not aim
    way = loose.path((0.0, 0.0, 0.11), 0.11, 0.0, 9.81, feet, 0.08, STEP, bodies=bodies, wide=[0.0], aim=[None, aim])
    assert abs(way[-1, 1] / way[-1, 0] - 0.75) < 0.1        # the second one aims


def test_a_ball_that_was_held_and_thrown_turns_again_and_less_in_the_air():
    steps = 120
    way = np.zeros((steps, 3))
    way[40:, 0] = np.linspace(0.0, 4.0, 80)                  # it flies and then rolls
    way[40:80, 2] = 1.0 - np.linspace(-1, 1, 40) ** 2 + 0.0   # an arc, on the ground from step 80
    free = np.arange(steps) >= 40
    kept = loose.turns(way, 0.11, until=10)
    assert np.allclose(kept[-1], kept[10])                   # without being told it is free, it stays as it was
    turned = loose.turns(way, 0.11, until=10, free=free)
    assert np.allclose(turned[39], turned[10])               # held in the hand
    whole = (way[78, 0] - way[40, 0]) * loose.AIR / 0.11     # in the air: a part of what it would roll
    assert abs(abs(turned[78, 0]) - abs(np.cos(whole / 2))) < 0.05
    on_ground = way[119, 0] - way[80, 0]
    assert on_ground > 1.9 and not np.allclose(turned[119], turned[80])
