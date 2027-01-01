"""Stairs are found by their shape. Without Blender: the finder only needs the points and faces."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/blender"))
import animation_stairs      # noqa: E402


def box(low, high, name="part"):
    points = np.array([(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])], float)
    return name, points, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def one_mesh(parts):
    points, faces = [], []
    for _, own, local in parts:
        faces += [tuple(len(points) + v for v in face) for face in local]
        points += own.tolist()
    return [("whole", np.array(points), faces)]


@pytest.mark.parametrize("solid", [True, False])
@pytest.mark.parametrize("join", [True, False])
def test_where_it_begins_and_ends(solid, join):
    parts = [box((1 + 0.28 * k, -0.6, 0 if solid else 0.17 * k + 0.12), (1.28 + 0.28 * k, 0.6, 0.17 * (k + 1))) for k in range(10)]
    parts.append(box((3.8, -0.6, 1.5), (5.6, 0.6, 1.7)))
    found, = animation_stairs.find(one_mesh(parts) if join else parts)
    assert found["steps"] == 10
    assert found["low"] == pytest.approx([0.55, 0.0, 0.0], abs=0.02)
    assert found["high"][2] == pytest.approx(1.7) and found["high"][0] > 3.6


def test_stairs_that_turn_around():
    first = [box((0.28 * k, 0.0, 0), (0.28 * (k + 1), 1.2, 0.18 * (k + 1))) for k in range(6)]
    landing = [box((1.68, -1.2, 0), (2.9, 1.2, 1.26))]
    second = [box((1.68 - 0.28 * (k + 1), -1.2, 0), (1.68 - 0.28 * k, 0.0, 1.26 + 0.18 * (k + 1))) for k in range(6)]
    found, = animation_stairs.find(first + landing + second)
    assert found["steps"] == 13 and found["low"][0] < 0.0 < found["low"][1] and found["high"][1] < 0.0 and found["high"][2] == pytest.approx(2.34)


def test_what_is_no_stairs():
    shelf = [box((0, 0, 0.3 * k), (1.0, 0.3, 0.3 * k + 0.03)) for k in range(6)]
    kerb = [box((0, 0, 0), (4, 4, 0.0001)), box((4, 0, 0), (6, 4, 0.15))]
    table = [box((0, 0, 0.72), (1.4, 0.8, 0.75)), box((0.2, -0.5, 0.42), (0.6, -0.1, 0.45))]
    assert animation_stairs.find(shelf) == animation_stairs.find(kerb) == animation_stairs.find(table) == animation_stairs.find([]) == []


def test_worn_stone_steps_without_a_flat_face():
    rough = np.random.default_rng(3)
    x, y = np.meshgrid(np.arange(-1.5, 1.5, 0.02), np.arange(0.0, 7.0, 0.02))
    z = 0.2 * (1 + np.minimum(9, np.floor(y / 0.45))) - 0.07 * (y % 0.45 < 0.05) * (y < 4.5) + rough.uniform(-0.012, 0.012, x.shape)
    points, wide = np.stack([x, y, z], -1).reshape(-1, 3), x.shape[1]
    faces = [(k, k + 1, k + wide + 1, k + wide) for k in range(len(points) - wide) if (k + 1) % wide]
    found, = animation_stairs.find([("stone", points, faces)])
    assert found["steps"] == 10 and found["low"][1] < 0.0 and found["high"][2] == pytest.approx(2.0, abs=0.03)
