"""The way around walls and furniture to a place, for a character that walks there: through the doorway, around the table.

The ground is asked only where the way could go. `ground(x, y, z)`: how high it is there, below z; `ground.near(x, y, z,
far)`: whether something is closer than that to a point in the air."""
from __future__ import annotations

import heapq
import math

CELL = 0.06                                 # of the height: one step of the grid
WIDE = 0.115                                # of the height: this much is free on both sides of the middle of the body
MOST = 9000                                 # places it looks at, then it goes straight on


class _Map:
    def __init__(self, ground, start, goal, floor, height, step):
        self.ground, self.start, self.goal, self.floor, self.H, self.step = ground, start, goal, floor, height, step
        self.size = CELL * height
        self.known = {}

    def at(self, cell):
        return self.start[0] + cell[0] * self.size, self.start[1] + cell[1] * self.size

    def high(self, x, y, level):
        found = self.ground(x, y, level + 0.62 * self.H)
        return self.floor if found is None else found

    def level(self, cell, level):
        """How high somebody stands there who comes from `level`, or None when nobody can."""
        key = cell, round(level / (0.05 * self.H))
        if key not in self.known:
            self.known[key] = self._look(*self.at(cell), level)
        return self.known[key]

    def _look(self, x, y, level):
        here = self.high(x, y, level)
        if abs(here - level) > self.step:
            return None
        # right at a door, a chair or a table there is less room: that is where it was sent to, or comes from
        tight = min(math.dist((x, y), self.start), math.dist((x, y), self.goal)) < 0.24 * self.H
        wide = 0.05 * self.H if tight else WIDE * self.H
        if any(self.ground.near(x, y, here + up * self.H, wide) for up in (0.45, 0.72)):
            return None
        if not tight and any(self.high(x + dx * wide, y + dy * wide, here) > here + self.step for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            return None
        return here

    def straight(self, a, b, level):
        """The level at b when the way from a to b is free, or None."""
        far = math.dist(a, b)
        count = max(1, math.ceil(far / (self.size * 0.7)))
        for k in range(1, count + 1):
            point = a[0] + (b[0] - a[0]) * k / count, a[1] + (b[1] - a[1]) * k / count
            level = self.level((round((point[0] - self.start[0]) / self.size), round((point[1] - self.start[1]) / self.size)), level)
            if level is None:
                return None
        return level


def route(ground, start, goal, level, floor, height, step):
    """The places to go by from `start` to `goal` (x, y), without these two: [] when it can go straight. None: there
    is no way."""
    start, goal = (float(start[0]), float(start[1])), (float(goal[0]), float(goal[1]))
    map_ = _Map(ground, start, goal, floor, height, step)
    if math.dist(start, goal) < 0.2 * height or map_.straight(start, goal, level) is not None:
        return []
    end = round((goal[0] - start[0]) / map_.size), round((goal[1] - start[1]) / map_.size)
    far = lambda cell: math.dist(cell, end)     # noqa: E731
    open_, came, cost, levels = [(far((0, 0)), (0, 0))], {(0, 0): None}, {(0, 0): 0.0}, {(0, 0): level}
    looked, closed = 0, set()
    while open_ and looked < MOST:
        _, cell = heapq.heappop(open_)
        if cell in closed:
            continue
        closed.add(cell)
        looked += 1
        if cell == end:
            break
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            other = cell[0] + dx, cell[1] + dy
            new = cost[cell] + math.hypot(dx, dy)
            if other in closed or new >= cost.get(other, math.inf):
                continue
            there = map_.level(other, levels[cell])
            if there is None:
                continue
            cost[other], came[other], levels[other] = new, cell, there
            heapq.heappush(open_, (new + far(other), other))
    if end not in closed:
        return None
    line, cell = [], end
    while cell is not None:
        line.append(cell)
        cell = came[cell]
    line.reverse()
    places, at = [], 0
    while at < len(line) - 1:                   # as far as it sees from each corner
        low, high = at + 1, len(line) - 1
        while low < high:
            mid = (low + high + 1) // 2
            if map_.straight(map_.at(line[at]), map_.at(line[mid]), levels[line[at]]) is not None:
                low = mid
            else:
                high = mid - 1
        at = low
        places.append(map_.at(line[at]))
    return places[:-1]
