"""Finds stairs in a thing of the scene by their shape: flat pieces that lie next to each other, each one step higher."""
from __future__ import annotations

import math

import numpy as np

RISE = 0.07, 0.26                           # metres from one step to the next
ROOM = 1.6                                  # metres above a step that are free
STEPS = 3                                   # fewer are a kerb or a podium
MOST = 60_000                               # flat faces that are looked at


def _plates(parts):
    """The flat pieces that somebody can stand on: [(low x, low y, high x, high y, height)]."""
    found = []
    for _name, points, faces in parts:
        if len(faces) >= 150_000:
            continue
        flat = []
        for face in faces:
            a, b, c = points[face[0]], points[face[1]], points[face[2]]
            one, two = b - a, c - b
            x, y, z = one[1] * two[2] - one[2] * two[1], one[2] * two[0] - one[0] * two[2], one[0] * two[1] - one[1] * two[0]
            if abs(z) > 0.98 * math.sqrt(x * x + y * y + z * z) and z != 0.0:
                flat.append(face)
                if len(flat) > MOST:
                    break
        if not flat or len(flat) > MOST:
            continue
        # faces at one height that touch are one piece
        boss = {}

        def top(v, boss=boss):
            while boss.setdefault(v, v) != v:
                boss[v] = boss[boss[v]]
                v = boss[v]
            return v
        place = {}                              # points that lie in the same spot are one point
        key = np.round(points / 0.004).astype(np.int64)
        for face in flat:
            same = [place.setdefault(tuple(key[v]), v) for v in face]
            for v in same[1:]:
                boss[top(v)] = top(same[0])
        groups = {}
        for v in list(boss):
            groups.setdefault(top(v), []).append(v)
        for group in groups.values():
            own = points[group]
            low, high = own.min(0), own.max(0)
            if min(high[0] - low[0], high[1] - low[1]) >= 0.12 and max(high[0] - low[0], high[1] - low[1]) >= 0.45 and high[2] - low[2] < 0.03:
                found.append((low[0], low[1], high[0], high[1], float(high[2])))
    return found


def _rough_plates(parts, cell=0.05):
    """The same for worn or carved stone, which has no flat face: seen from above in small squares, the heights that many
    of them share."""
    points = [own for _name, own, _faces in parts if len(own) > 4000]
    if not points:
        return []
    points = np.concatenate(points)
    low = points[:, :2].min(0)
    size = np.ceil((points[:, :2].max(0) - low) / cell).astype(int) + 1
    if size.max() > 1200:
        return []
    top, place = np.full(size, -np.inf), ((points[:, :2] - low) / cell).astype(int)
    np.maximum.at(top, (place[:, 0], place[:, 1]), points[:, 2])
    for axis in (0, 1):                         # a square without a point of its own is as high as those next to it
        beside = np.maximum(np.roll(top, 1, axis), np.roll(top, -1, axis))
        top = np.where(np.isinf(top), beside, top)
    seen = top[np.isfinite(top)]
    if not len(seen):
        return []
    begins = seen.min() - 0.05
    count = np.bincount(((seen - begins) / 0.01).astype(int), minlength=12)
    count, found, least = np.convolve(count, np.ones(5), "same"), [], 0.12 * 0.45 / cell ** 2
    while count.max() >= least and len(found) < 400:
        peak = int(count.argmax())
        height = begins + (peak + 0.5) * 0.01
        count[max(0, peak - 5):peak + 6] = 0
        left = np.abs(top - height) < 0.035
        while left.any():
            start = tuple(np.argwhere(left)[0])
            group, todo = [], [start]
            left[start] = False
            while todo:
                x, y = todo.pop()
                group.append((x, y))
                for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= a < size[0] and 0 <= b < size[1] and left[a, b]:
                        left[a, b] = False
                        todo.append((a, b))
            if len(group) < least:
                continue
            own = np.array(group)
            ends = []                           # without single squares that stick out
            for axis in (0, 1):
                rows = np.bincount(own[:, axis])
                full = np.flatnonzero(rows >= 0.5 * rows.max())
                ends.append((full[0], full[-1] + 1))
            a, b = (low + np.array([end[k] for end in ends]) * cell for k in (0, 1))
            if min(b - a) >= 0.12 and max(b - a) >= 0.45 and len(group) * cell ** 2 > 0.5 * np.prod(b - a):
                found.append((a[0], a[1], b[0], b[1], float(np.median(top[own[:, 0], own[:, 1]]))))
    area = lambda one: (one[2] - one[0]) * (one[3] - one[1])        # noqa: E731
    worn = lambda one: any(area(one) < 0.4 * area(other) and abs(one[4] - other[4]) < 0.16 and other[0] < (one[0] + one[2]) / 2 < other[2]       # noqa: E731
                           and other[1] < (one[1] + one[3]) / 2 < other[3] for other in found)      # the worn edge of a step
    return [one for one in found if not worn(one)]


def _next_to(a, b):
    """Whether two pieces touch or overlap a little, seen from above, and don't lie over each other."""
    wide = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if min(wide) < -0.06 or max(wide) < 0.3:
        return False
    small = min(min(one[2] - one[0], one[3] - one[1]) for one in (a, b))
    return min(wide) < 0.6 * small


def find(parts, most=8):
    """[{"low": [x, y, z], "high": [x, y, z], "steps": how many}]: where somebody stands before each of the stairs, and on top."""
    return _find(_plates(parts), most) or _find(_rough_plates(parts), most, 0.30, 0.12)


def _find(plates, most, rise=RISE[1], uneven=0.09):
    plates = sorted(plates, key=lambda one: one[4])
    plates = [one for k, one in enumerate(plates) if not any(
        max(abs(one[i] - other[i]) for i in range(5)) < 0.02 for other in plates[max(0, k - 4):k])]        # a lining, or the same twice
    if len(plates) > 4000:
        return []
    boxes = np.array(plates).reshape(-1, 5)
    middles = (boxes[:, :2] + boxes[:, 2:4]) / 2
    plates = [one for k, one in enumerate(plates) if not (      # the underside of a step: nobody has room to stand there
        (boxes[:, 4] > one[4] + 0.02) & (boxes[:, 4] < one[4] + ROOM)
        & (boxes[:, 0] < middles[k, 0]) & (boxes[:, 2] > middles[k, 0]) & (boxes[:, 1] < middles[k, 1]) & (boxes[:, 3] > middles[k, 1])).any()]
    if len(plates) < STEPS:
        return []
    heights = np.array([one[4] for one in plates])
    after = {}
    for k, one in enumerate(plates):
        begins, ends = np.searchsorted(heights, (one[4] + RISE[0], one[4] + rise))
        near = [n for n in range(begins, ends) if _next_to(one, plates[n])]
        if near:                                # the one that is as wide as this one: the next step, not a shelf beside it
            size = lambda n: abs((plates[n][2] - plates[n][0]) * (plates[n][3] - plates[n][1]) - (one[2] - one[0]) * (one[3] - one[1]))    # noqa: E731
            after[k] = min(near, key=lambda n: (plates[n][4] - one[4] > 0.21, size(n)))
    lower, found = set(after.values()), []
    for k in range(len(plates)):
        if k in lower or k not in after:
            continue
        line = [k]
        while line[-1] in after:
            line.append(after[line[-1]])
        rises = np.diff([plates[n][4] for n in line])
        if len(line) < STEPS or np.ptp(rises) > uneven:
            continue
        middle = lambda n: np.array((plates[n][0] + plates[n][2], plates[n][1] + plates[n][3])) / 2    # noqa: E731
        # which way each end goes: over the edge that the two pieces share
        def over(a, b):
            way = middle(b) - middle(a)
            size = [(plates[a][2] - plates[a][0] + plates[b][2] - plates[b][0]) / 2, (plates[a][3] - plates[a][1] + plates[b][3] - plates[b][1]) / 2]
            axis = int(abs(way[1]) / size[1] > abs(way[0]) / size[0])
            return axis, math.copysign(1.0, way[axis])
        axis, sign = over(line[0], line[1])
        first, last = plates[line[0]], plates[line[-1]]
        low = middle(line[0])
        floor = first[4] - float(np.median(rises))
        if max(first[2] - first[0], first[3] - first[1]) > 1.2 and (first[2 + axis] - first[axis]) > 0.6:      # the floor itself is the first piece
            low = middle(line[1])
            low[axis] = (plates[line[1]][axis] if sign > 0 else plates[line[1]][2 + axis]) - sign * 0.45
            floor = first[4]
        else:
            low[axis] = (first[axis] if sign > 0 else first[2 + axis]) - sign * 0.45
        axis, sign = over(line[-2], line[-1])
        high = middle(line[-2]) * 0.5 + middle(line[-1]) * 0.5
        begins = last[axis] if sign > 0 else last[2 + axis]
        high[axis] = begins + sign * min(0.45, 0.5 * (last[2 + axis] - last[axis]))
        high = np.clip(high, (last[0] + 0.05, last[1] + 0.05), (last[2] - 0.05, last[3] - 0.05))
        found.append({"low": [float(low[0]), float(low[1]), floor], "high": [float(high[0]), float(high[1]), last[4]], "steps": len(line)})
    return sorted(found, key=lambda one: -one["steps"])[:most]
