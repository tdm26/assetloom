"""Small things that physics moves: a ball falls to the ground, bounces, rolls, and flies off a foot that kicks it.

Only numpy. Positions are Blender world positions (z up)."""
from __future__ import annotations

import numpy as np


def _off(at, speed, near, radius):
    """A ball that is nearer than its radius to the point `near` of something is put outside and bounces off it."""
    away = at - near
    far = float(np.linalg.norm(away))
    if far >= radius or far < 1e-9:
        return at, speed
    out = away / far
    into = float(speed @ out)
    if into < 0.0:
        speed = speed - out * (1.5 * into)      # half of what it came with is left
    return near + out * radius, speed


def path(start, radius, floor, gravity, feet, reach, step, high=None, bodies=None, wide=0.0):
    """How far the thing is from `start`, its middle, at every step. `feet`: steps x points x 3, where the feet of
    everybody are; `reach`: how near to its surface a foot has to come to kick it. `high(x, y)`: how high the big things that stand
    around are there, seen from above, or None; it lies on them and bounces off their sides. `bodies`: steps x
    points x 3, the hips, chests and heads of everybody, each `wide` thick; it bounces off these."""
    at, speed, kicked = np.array(start, float), np.zeros(3), -1.0
    way = np.zeros((len(feet), 3))
    for index in range(1, len(feet)):
        speed[2] -= gravity * step
        before = at
        at = at + speed * step
        ground = floor
        if high is not None:
            top = high(float(at[0]), float(at[1]))
            if top is not None and top > floor:
                if top > at[2] - 0.4 * radius and top > before[2] - 0.4 * radius:      # the side of something: back from it
                    at = np.array((before[0], before[1], at[2]))
                    speed[:2] *= -0.5
                    old = high(float(at[0]), float(at[1]))
                    ground = max(floor, old) if old is not None and old <= at[2] - 0.4 * radius else floor
                else:
                    ground = top
        if at[2] - radius <= ground:            # on the ground: it bounces, then rolls, and comes to rest
            at[2] = ground + radius
            if speed[2] < 0.0:
                speed[2] = -0.55 * speed[2] if speed[2] < -0.5 else 0.0
            speed[:2] *= 1.0 - 0.8 * step
            if abs(speed[0]) + abs(speed[1]) < 0.03:
                speed[:2] = 0.0
        if bodies is not None:
            near = bodies[index][int(np.linalg.norm(bodies[index] - at, axis=1).argmin())]
            gap = at - near
            far = float(np.linalg.norm(gap))
            if 1e-9 < far < radius + wide:
                at, speed = _off(at, speed, near + gap / far * wide, radius)
        time = index * step
        if time - kicked > 0.25:
            away = at - feet[index]
            far = np.linalg.norm(away, axis=1)
            near = int(far.argmin())
            if far[near] < radius + reach:
                swing = (feet[index, near] - feet[index - 1, near]) / step
                pace = float(np.linalg.norm(swing[:2]))
                if float((swing - speed) @ away[near]) > 0.0 and pace > 0.3:
                    speed = np.array((swing[0] * 1.25, swing[1] * 1.25, 0.45 * pace))
                    kicked = time
        way[index] = at - np.asarray(start, float)
    return way
