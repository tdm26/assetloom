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
