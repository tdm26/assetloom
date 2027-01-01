"""Two characters on the same stairs."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from test_animation_doll import Solid, doll, runner, told

import animation_together as together

UP = {"place": (4.4, 0.0, 1.7)}
DOWN = {"place": (-1.0, 0.0, 0.0)}


def stairs(half):
    return Solid(*[(1 + 0.28 * k, -half, 1.28 + 0.28 * k, half, 0.17 * (k + 1)) for k in range(10)], (3.8, -half, 6.3, half, 1.7))


class Actor:
    def __init__(self, ground, cues, seconds=14.0):
        self.make = lambda: doll.Doll(runner(seconds=seconds, speed=0.0), [{**told("go", start=start, **live), "id": name} for name, start, live in cues], ground)
        self.plain = self.doll = self.make()
        self.take, self.preview = SimpleNamespace(cues=[]), SimpleNamespace(height=1.7)

    def avoid(self, others, holds=()):
        if others:
            self.doll = self.make()
            self.doll.company, self.doll.holds = [one[1:] for one in others], list(holds)


def play(half, one, two, since):
    ground = stairs(half)
    actors = {"A": Actor(ground, one), "B": Actor(ground, two)}
    together._give_way(actors)
    dolls = [actor.doll for actor in actors.values()]
    nearest = 9.0
    for t in np.arange(since, max(d.duration for d in dolls), 0.1):
        a, b = (together.path(d)(t) for d in dolls)
        if abs(a[2] - b[2]) < 1.5:
            nearest = min(nearest, math.dist(a[:2], b[:2]))
        for x, y, level in (a, b):                  # nobody steps off the side
            assert not 1.5 < x < 6.2 or abs(y) < half and level > 0.1
    return [(together.path(d)(d.duration), d.states[-1].level, {name for name, _ in d.states[-1].done}) for d in dolls], nearest


@pytest.mark.parametrize("half", [0.6, 1.5])
def test_the_one_who_comes_second_waits_at_the_bottom(half):
    (a, b), nearest = play(half, [("up", 9.0, UP)], [("first", 0.5, UP), ("down", 9.5, DOWN)], 9.5)
    assert "up" in a[2] and "down" in b[2] and nearest > 0.45
    assert a[1] > 1.6 and b[1] < 0.1


def test_the_one_on_top_makes_room_and_waits():
    (a, b), nearest = play(1.5, [("up", 10.5, UP)], [("first", 0.5, UP), ("down", 13.0, DOWN)], 11.0)
    assert "up" in a[2] and "down" in b[2] and nearest > 0.45
    assert a[1] > 1.6 and b[1] < 0.1


def test_two_sent_to_the_same_place_stand_next_to_each_other():
    (a, b), nearest = play(1.5, [("up", 0.5, UP)], [("up", 2.5, UP)], 3.5)
    assert nearest > 0.45 and min(a[1], b[1]) > 1.6
    assert math.dist(a[0][:2], b[0][:2]) < 1.2


def test_nobody_falls_to_get_past_somebody_on_a_narrow_landing():
    (a, b), nearest = play(0.6, [("up", 0.5, UP)], [("past", 6.0, {"place": (5.6, 0.0, 1.7)})], 7.0)
    assert nearest > 0.45 and b[1] > 1.2            # it stops behind, and that has an end


@pytest.mark.parametrize("half", [0.7, 1.0, 1.5])
def test_who_stands_there_sways_and_is_not_walked_into(half):
    actor = Actor(stairs(half), [("up", 0.5, UP)]).make()
    where = lambda t: np.array((4.3 + 0.07 * math.sin(2.5 * t), 0.05 * math.sin(1.7 * t), 1.7))      # noqa: E731
    actor.company = [(where, 0.27, -1)]
    way = together.path(actor)
    times = np.arange(6.0, actor.duration, 0.1)
    assert min(np.linalg.norm(way(t) - where(t)) for t in times) > 0.42
    assert way(actor.duration)[2] > 1.2 and abs(way(actor.duration)[1]) < half
