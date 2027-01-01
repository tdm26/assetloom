"""The way around walls, with a ground made of boxes."""
import math
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_route       # noqa: E402

H = 1.7


class Boxes:
    def __init__(self, *boxes):
        self.boxes = boxes                      # (low x, low y, high x, high y, bottom, top)

    def __call__(self, x, y, z):
        found = [top for a, b, c, d, _, top in self.boxes if a <= x <= c and b <= y <= d and top <= z]
        return max(found, default=0.0)

    def near(self, x, y, z, far):
        return any(math.dist((x, y, z), (min(c, max(a, x)), min(d, max(b, y)), min(top, max(low, z)))) < far
                   for a, b, c, d, low, top in self.boxes)


def go(ground, start, goal):
    return animation_route.route(ground, start, goal, 0.0, 0.0, H, 0.17 * H)


WALL = (2.0, -10.0, 2.1, 0.0, 0.0, 2.5), (2.0, 0.85, 2.1, 10.0, 0.0, 2.5)


def test_straight_when_nothing_is_there():
    assert go(Boxes(), (0, 0), (3, 1)) == []
    assert go(Boxes(WALL[0]), (0, 1.0), (3, 1.0)) == []


def test_through_the_doorway():
    way = go(Boxes(*WALL), (0.0, -3.0), (4.0, -3.0))
    assert 1 <= len(way) <= 5
    points = [(0.0, -3.0), *way, (4.0, -3.0)]
    for a, b in zip(points, points[1:]):
        for k in range(21):
            x, y = (p + (q - p) * k / 20 for p, q in zip(a, b))
            if 1.95 < x < 2.15:
                assert 0.12 < y < 0.73


def test_around_a_table_and_not_over_it():
    table = (1.5, -1.0, 2.5, 1.0, 0.7, 0.75)
    way = go(Boxes(table), (0.0, 0.0), (4.0, 0.0))
    assert way and max(abs(y) for _, y in way) > 1.1


def test_up_stairs():
    stairs = [(1.0 + k * 0.28, -1.0, 9.0, 1.0, 0.0, 0.17 * (k + 1)) for k in range(6)]
    assert go(Boxes(*stairs), (0.0, 0.0), (4.0, 0.0)) == []


@pytest.mark.parametrize("goal", [(4.0, 0.0), (40.0, 0.0)])
def test_no_way(goal):
    assert go(Boxes((2.0, -60.0, 2.1, 60.0, 0.0, 2.5)), (0.0, 0.0), goal) is None


def test_up_the_stairs_and_not_to_the_place_below_them():
    stairs = Boxes(*[(1.0 + k * 0.28, -0.6, 1.3 + k * 0.28, 0.6, 0.17 * k + 0.12, 0.17 * (k + 1)) for k in range(12)],
                   (4.36, -0.6, 6.0, 0.6, 2.0, 2.04))
    start, goal = (5.5, -3.0), (5.5, 0.0)
    assert go(stairs, start, goal) == []        # wherever it is there: on the floor below
    way = animation_route.route(stairs, start, goal, 0.0, 0.0, H, 0.19 * H, high=2.04)
    assert min(x for x, _ in way) < 1.35        # around to where the stairs begin
    assert animation_route.route(stairs, goal, start, 2.04, 0.0, H, 0.19 * H, high=0.0)


def test_it_keeps_away_from_an_open_side():
    podium = (-1.0, -1.0, 5.0, 1.0, 0.0, 2.0), (4.0, -1.0, 5.0, 6.0, 0.0, 2.0)      # an L, two metres high
    way = animation_route.route(Boxes(*podium), (0.0, 0.0), (4.5, 5.0), 2.0, 0.0, H, 0.19 * H, high=2.0)
    assert way and all(x > 4.1 or y < 0.9 for x, y in way)
