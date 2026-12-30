"""Falling down and getting up again.

A fall is a line of moments: where hips, feet and hands are, and how far the trunk is bent. The first moment is the pose
the character has when it goes down, the last one is standing. In between a smooth curve goes through all of them, and
never beyond them, so that nothing sinks into the ground and what leans on the ground stays where it is.

Lengths are in character heights, seen from a spot on the ground that slides on with the speed of the fall: x ahead,
y to the outside, z above the ground. Turns are in radians, forward is positive.
"""
from __future__ import annotations

import math

import numpy as np

STEP = 1.0 / 60.0
UP = np.array((0.0, 0.0, 1.0))
KEYS = ("hip_x", "hip_z", "pitch", "lie", "nod",
        "foot_lx", "foot_ly", "foot_lz", "point_l", "foot_rx", "foot_ry", "foot_rz", "point_r",
        "hand_lx", "hand_ly", "hand_lz", "grip_l", "hand_rx", "hand_ry", "hand_rz", "grip_r")


def _moment(after, hip, pitch, lie, nod, left, right, hand_l, hand_r):
    """feet: x, y, z above a flat foot, point. hands: x, y, z, grip."""
    return after, np.array((*hip, pitch, lie, nod, *left, *right, *hand_l, *hand_r), float)


# seconds after the one before
FORWARD = (
    _moment(0.24, (0.02, 0.37), 0.95, 0.35, -0.25, (-0.30, .07, .06, 0.9), (-0.22, .07, .04, 0.6), (.38, .15, .14, 1), (.42, .16, .16, 1)),
    _moment(0.17, (0.00, 0.255), 1.22, 0.75, -0.45, (-0.27, .07, .03, 1.5), (-0.25, .07, .03, 1.4), (.40, .16, .02, 1), (.41, .17, .02, 1)),
    _moment(0.24, (0.05, 0.085), 1.47, 1.0, -0.55, (-0.42, .08, .02, 2.5), (-0.41, .07, .02, 2.4), (.40, .18, .02, 1), (.41, .19, .02, 1)),
    _moment(0.30, (0.05, 0.075), 1.50, 1.0, -0.25, (-0.43, .08, .01, 2.6), (-0.42, .07, .01, 2.6), (.39, .19, .02, 1), (.40, .20, .02, 1)),
)
FROM_FRONT = (
    _moment(0.45, (0.05, 0.075), 1.47, 1.0, -0.50, (-0.43, .08, .01, 2.6), (-0.42, .07, .01, 2.6), (.24, .16, .02, 1), (.24, .16, .02, 1)),
    _moment(0.60, (-0.14, 0.245), 1.30, 0.9, -0.45, (-0.43, .08, .01, 2.3), (-0.42, .07, .01, 2.3), (.15, .13, .02, 1), (.15, .13, .02, 1)),
    _moment(0.45, (-0.15, 0.30), 0.90, 0.6, -0.40, (-0.40, .07, .02, 1.3), (0.07, .07, .00, 0.0), (.15, .13, .02, 1), (.10, .09, .27, 1)),
    _moment(0.45, (-0.03, 0.42), 0.55, 0.3, -0.20, (-0.27, .06, .05, 0.9), (0.07, .07, .00, 0.0), (.12, .12, .18, .3), (.10, .09, .30, .8)),
    _moment(0.50, (0.07, 0.54), 0.05, 0.0, 0.00, (0.07, .06, .00, 0.0), (0.07, .06, .00, 0.0), (.10, .14, .28, 0), (.10, .12, .30, 0)),
)
BACKWARD = (
    _moment(0.26, (-0.02, 0.36), -0.15, 0.4, 0.35, (0.10, .08, .00, -.05), (0.16, .08, .03, -.2), (-.18, .20, .20, .8), (-.18, .20, .20, .8)),
    _moment(0.18, (-0.05, 0.095), -0.40, 0.8, 0.45, (0.27, .09, .02, -.3), (0.31, .09, .04, -.4), (-.26, .18, .02, 1), (-.27, .18, .02, 1)),
    _moment(0.24, (-0.06, 0.085), -0.72, 1.0, 0.60, (0.27, .09, .08, -.4), (0.31, .09, .11, -.4), (-.26, .18, .02, 1), (-.27, .18, .02, 1)),
    _moment(0.45, (-0.05, 0.085), -0.32, 0.9, 0.25, (0.28, .09, .00, 0.0), (0.31, .09, .00, 0.0), (-.26, .18, .02, 1), (-.27, .18, .02, 1)),
)
FROM_SEAT = (
    _moment(0.55, (-0.02, 0.095), 0.35, 0.7, 0.00, (0.18, .08, .00, 0.0), (0.20, .08, .00, 0.0), (-.12, .19, .02, 1), (.16, .10, .27, .9)),
    _moment(0.45, (0.05, 0.20), 0.95, 0.6, -0.40, (0.18, .08, .00, 0.0), (0.20, .08, .00, 0.0), (.30, .12, .03, 1), (.20, .10, .27, 1)),
    _moment(0.40, (0.13, 0.36), 0.70, 0.4, -0.30, (0.18, .08, .00, 0.0), (0.20, .08, .00, 0.0), (.24, .12, .20, .5), (.22, .09, .29, .8)),
    _moment(0.50, (0.19, 0.54), 0.05, 0.0, 0.00, (0.18, .07, .00, 0.0), (0.20, .07, .00, 0.0), (.20, .14, .28, 0), (.20, .12, .30, 0)),
)


class Curve:
    """Goes smoothly through the values and never beyond them."""

    def __init__(self, times, values):
        self.t, self.v = np.asarray(times, float), np.asarray(values, float)
        h = np.diff(self.t)[:, None]
        slope = np.diff(self.v, axis=0) / h
        a, b = slope[:-1], slope[1:]
        w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        same = a * b > 1e-12
        inner = np.where(same, (w1 + w2) / np.where(same, w1 / np.where(same, a, 1) + w2 / np.where(same, b, 1), 1), 0.0)
        self.m = np.concatenate((slope[:1], inner, np.zeros_like(slope[:1])))

    def at(self, t):
        t = min(self.t[-1], max(0.0, t))
        i = min(len(self.t) - 2, int(np.searchsorted(self.t, t, side="right")) - 1)
        h = self.t[i + 1] - self.t[i]
        x = (t - self.t[i]) / h
        return ((1 + 2 * x) * (1 - x) ** 2 * self.v[i] + x * (1 - x) ** 2 * h * self.m[i]
                + x * x * (3 - 2 * x) * self.v[i + 1] + x * x * (x - 1) * h * self.m[i + 1])


class Fall:
    def __init__(self, doll, s, pose, plan):
        self.doll, self.H, self.time = doll, doll.H, 0.0
        rest = doll.track.rest
        self.sole = float(np.mean([np.linalg.norm((rest[doll.index[toe]] - rest[doll.index[foot]])[:2])
                                   for foot, toe in (("foot_l", "toe_l"), ("foot_r", "toe_r"))]))
        self.floor, self.ankle = doll.track.floor + s.level, doll.track.ankle
        speed = s.speed if np.linalg.norm(s.speed) > 0.3 * doll.metre and "slip" not in plan else plan.get("shove", s.speed)
        way = math.atan2(speed[1], speed[0]) if np.linalg.norm(speed) > 1e-6 else s.heading
        aside = math.remainder(way - s.heading, math.tau)
        self.back = abs(aside) > 1.9
        if self.back:                           # it turns until the fall goes straight ahead or straight back
            aside = math.remainder(aside + math.pi, math.tau)
        self.heading, self.turn = s.heading, max(-1.1, min(1.1, aside))
        self.base = np.array((s.body[0], s.body[1], 0.0))
        self.speed = s.speed.copy()
        down, up = (BACKWARD, FROM_SEAT) if self.back else (FORWARD, FROM_FRONT)
        now = self._now(s, pose)
        moments = [(0.0, now)]
        for after, values in down:
            moments.append((moments[-1][0] + after, values))
        lying = 0.15 + 0.6 * plan["pause"]
        moments.append((moments[-1][0] + lying, moments[-1][1]))
        for after, values in up:
            moments.append((moments[-1][0] + after, values))
        values = np.array([v for _, v in moments])
        leg = doll.track.leg / self.H * 0.975
        for side in "lr":                       # lying, the legs are nearly straight, however long they are
            straight = values[:, KEYS.index(f"point_{side}")] > 2.2
            straight &= values[:, KEYS.index("hip_z")] < 0.12
            values[straight, KEYS.index(f"foot_{side}x")] = values[straight, 0] - leg
        standing = KEYS.index("hip_z")
        values[-1, standing] = doll.hips / self.H - 0.003
        self.curve = Curve([t for t, _ in moments], values)
        self.end = moments[-1][0]

    def _axes(self, s):
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        return ahead, np.cross(UP, ahead)

    def _now(self, s, pose):
        """The moment the fall starts from, in the same numbers."""
        ahead, left = self._axes(s)
        found = dict.fromkeys(KEYS, 0.0)
        place = lambda role: pose.joints[self.doll.index[role]]
        found["hip_z"] = (place("pelvis")[2] - self.floor) / self.H
        found["pitch"] = float(s.lean @ left)
        self.sideways = s.lean - left * found["pitch"]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            for part in ("foot", "hand"):
                spot = (place(f"{part}_{side}") - self.base) / self.H
                found[f"{part}_{side}x"] = float(spot @ ahead)
                found[f"{part}_{side}y"] = float(spot @ left) * sign
                found[f"{part}_{side}z"] = (place(f"{part}_{side}")[2] - self.floor - (self.ankle if part == "foot" else 0.0)) / self.H
        return np.array([found[key] for key in KEYS])

    def advance(self, s):
        """One step further. True when the character stands again."""
        self.time += STEP
        t = self.time
        value = dict(zip(KEYS, self.curve.at(t)))
        x = min(1.0, t / 0.45)
        s.heading = self.heading + self.turn * x * x * (3 - 2 * x)
        self.speed *= 1.0 - (1.6 if value["hip_z"] > 0.27 else 6.5) * STEP      # the ground brakes
        if t > 1.0:
            self.speed *= 0.85
        self.base = self.base + self.speed * STEP
        s.speed = self.speed.copy()
        ahead, left = self._axes(s)
        s.stand = min(1.0, s.stand + STEP / 0.25)
        s.arms *= 0.88
        s.swing = s.sink = s.spin = 0.0
        s.twist *= 0.92
        self.sideways = self.sideways * 0.90
        s.away = 1.0
        s.body = self.base + ahead * value["hip_x"] * self.H
        track = self.doll.track
        high = track.at(s.tau)[0][0][2] * (1 - s.stand) + (track.floor + self.doll.hips) * s.stand + s.level
        s.drop = high - self.floor - value["hip_z"] * self.H
        s.lean, s.tilt = left * value["pitch"] + self.sideways, np.zeros(3)
        s.lie, s.nod = value["lie"], value["nod"]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            for part in ("foot", "hand"):
                spot = self.base + (ahead * value[f"{part}_{side}x"] + left * sign * value[f"{part}_{side}y"]) * self.H
                spot[2] = self.floor + value[f"{part}_{side}z"] * self.H + (self.ankle if part == "foot" else 0.0)
                if part == "foot":              # as high as the ball of the foot needs
                    c, d = math.cos(value[f"point_{side}"]), math.sin(value[f"point_{side}"])
                    spot[2] = max(spot[2], self.floor + self.ankle * max(c, 0.0) + self.sole * max(d, 0.0) + 0.012 * self.H)
                setattr(s, f"{part}_{side}", spot)
            setattr(s, f"level_{side}", min(1.0, getattr(s, f"level_{side}") + STEP / 0.2))
            setattr(s, f"point_{side}", value[f"point_{side}"])
            setattr(s, f"grip_{side}", value[f"grip_{side}"])
        if t < self.end:
            return False
        s.lie = s.nod = s.point_l = s.point_r = s.grip_l = s.grip_r = 0.0
        return True
