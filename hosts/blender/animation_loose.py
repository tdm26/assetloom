"""Small things that physics moves: a ball falls to the ground, bounces, rolls, and flies off a foot that kicks it.

Only numpy. Positions are Blender world positions (z up)."""
from __future__ import annotations

import numpy as np


def path(start, radius, floor, gravity, feet, reach, step):
    """How far the thing is from `start`, its middle, at every step. `feet`: steps x points x 3, where the feet of
    everybody are; `reach`: how near to its surface a foot has to come to kick it."""
    at, speed, kicked = np.array(start, float), np.zeros(3), -1.0
    way = np.zeros((len(feet), 3))
    for index in range(1, len(feet)):
        speed[2] -= gravity * step
        at = at + speed * step
        if at[2] - radius <= floor:             # on the ground: it bounces, then rolls, and comes to rest
            at[2] = floor + radius
            if speed[2] < 0.0:
                speed[2] = -0.55 * speed[2] if speed[2] < -0.5 else 0.0
            speed[:2] *= 1.0 - 0.8 * step
            if abs(speed[0]) + abs(speed[1]) < 0.03:
                speed[:2] = 0.0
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
