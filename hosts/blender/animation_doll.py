"""The character as a doll that keeps its own balance.

The source motion is a table of joints over time. `Doll` plays it forward in small steps and lets things happen to it: a
foot that hits a rock, a push. From then on the body is an inverted pendulum that has to put its feet somewhere to stay
up, so the catching steps, their length and their number follow from the speed and are not drawn by hand. Once the
character stands, it can take a moment, and then goes on with the source motion from the place where it is now.

Everything is worked out from the take alone, never from what was on the screen before: the same take always gives the
same performance, and moving a rock changes all that comes after it.

Only numpy. Positions are Blender world positions (z up), `height` is the character's height in the same units.
"""
from __future__ import annotations

from bisect import bisect_right
import itertools
import math

import numpy as np

import animation_route
from animation_fall import Fall

STEP = 1.0 / 60.0
PARENTS = {
    "pelvis": "", "spine_low": "pelvis", "spine_mid": "spine_low", "chest": "spine_mid", "neck": "chest", "head": "neck",
    **{f"{part}_{side}": f"{parent}_{side}" if parent not in ("chest", "pelvis") else parent
       for side in "lr" for part, parent in (("clavicle", "chest"), ("upper_arm", "clavicle"), ("forearm", "upper_arm"),
                                             ("hand", "forearm"), ("thigh", "pelvis"), ("shin", "thigh"),
                                             ("foot", "shin"), ("toe", "foot"))},
}
ROLES = tuple(PARENTS)
INDEX = {role: i for i, role in enumerate(ROLES)}
TIPS = ("head", "hand_l", "hand_r", "toe_l", "toe_r")     # bones whose far end matters too
SIDES = ("l", "r")
UP = np.array((0.0, 0.0, 1.0))
FREE, CATCH, GATHER, THINK, RESUME, FALL, WALK = range(7)
SERIAL = itertools.count()
# How a mood changes the way the character moves. Angles are radians, lengths parts of its height.
STYLE = ("bow", "nod", "drop", "pace", "swing", "sway", "drift", "lift", "glance", "shiver", "breath", "limp_l", "limp_r",
         "arms", "up_ahead", "up_out", "up_up", "low_ahead", "low_out", "low_up")
FEEL = {name: i for i, name in enumerate(STYLE)}


def _mood(arms=0.0, upper=(0, 0, 0), lower=(0, 0, 0), **more):
    """`arms`: how much the arms leave the source motion for these directions (ahead, out, up) of upper arm and forearm."""
    style = np.zeros(len(STYLE))
    for name, value in more.items():
        style[FEEL[name]] = value
    style[FEEL["arms"]] = arms
    style[FEEL["up_ahead"]:] = np.array((*upper, *lower), float) * arms
    return style


MOODS = {
    "normal": _mood(),
    "tired": _mood(bow=0.30, nod=0.30, drop=0.015, pace=-0.28, swing=-0.45, sway=0.05, breath=0.05),
    "sad": _mood(bow=0.15, nod=0.45, pace=-0.22, swing=-0.65),
    "happy": _mood(bow=-0.06, nod=-0.12, pace=0.06, swing=0.35, sway=0.045, lift=0.45),
    "proud": _mood(bow=-0.11, nod=-0.10, pace=-0.05, swing=0.30),
    "angry": _mood(0.35, (0.1, 0.35, -1.0), (0.8, 0.0, -0.45), bow=0.15, nod=0.12, pace=0.14, swing=0.25),
    "scared": _mood(0.75, (0.35, 0.10, -1.0), (0.75, -0.30, 0.75), bow=0.16, drop=0.03, pace=0.04, glance=0.75, shiver=0.012),
    "cold": _mood(0.90, (0.45, -0.05, -1.0), (0.55, -1.0, 0.25), bow=0.16, nod=0.18, pace=-0.06, shiver=0.022),
    "dizzy": _mood(0.40, (0.15, 0.80, -0.70), (0.45, 0.70, -0.30), bow=0.05, nod=0.12, pace=-0.20, sway=0.15, drift=0.75),
    "sneaking": _mood(0.65, (0.30, 0.30, -0.90), (0.95, -0.05, -0.05), bow=0.36, nod=-0.28, drop=0.065, pace=-0.42, lift=0.9),
    "old": _mood(bow=0.42, nod=-0.26, drop=0.035, pace=-0.45, swing=-0.55, sway=0.03),
    "limping left": _mood(limp_l=1.0, pace=-0.22, swing=-0.2, nod=0.08),
    "limping right": _mood(limp_r=1.0, pace=-0.22, swing=-0.2, nod=0.08),
}


def _both(upper, lower):
    return {"l": (upper, lower), "r": (upper, lower)}


# What a character does with its arms, head and trunk for a while. Each gives, for a time in seconds, changes as in STYLE
# ("shake": the head turns) and "aim": for each arm the directions (ahead, out, up) of upper arm and forearm. "r" is the
# arm that does it, and changes places with "l" for someone who uses the left one.
def _between(a, b, w):
    return tuple(x + (y - x) * w for x, y in zip(a, b))


GESTURES = {
    "wave": lambda t: {"aim": {"r": ((0.15, 1.0, 0.25), (0.15, 0.20 + 0.55 * math.sin(9.0 * t), 1.0))}, "nod": -0.05},
    "point": lambda t: {"aim": {"r": ((1.0, 0.15, -0.08), (1.0, 0.0, 0.04))}},
    "cheer": lambda t: {"aim": _both((0.10, 0.50, 1.0 + 0.25 * math.sin(11.0 * t)), (0.05, 0.12, 1.0)), "bow": -0.10, "nod": -0.20},
    "clap": lambda t: {"aim": _both((0.50, 0.10, -0.90), (0.90, -0.42 + 0.20 * math.sin(15.0 * t), 0.40))},
    "hands on hips": lambda t: {"aim": _both((-0.25, 0.85, -0.75), (0.45, -0.95, -0.40)), "bow": -0.03},
    "shrug": lambda t: {"aim": _both((0.05, 0.30, -1.0), (0.55, 0.80, 0.15)), "nod": -0.04, "shake": 0.12 * math.sin(4.0 * t)},
    "nod": lambda t: {"nod": 0.16 - 0.20 * math.cos(9.0 * t)},
    "shake the head": lambda t: {"shake": 0.45 * math.sin(8.0 * t), "nod": 0.05},
    "cover the face": lambda t: {"aim": _both((0.80, 0.12, -0.35), (0.05, -0.38, 1.0)), "nod": 0.35, "bow": 0.12},
    "phone": lambda t: {"aim": {"r": ((0.30, 0.45, -0.90), (0.15, -0.15, 1.0))}, "nod": 0.06},
    "check the time": lambda t: {"aim": {"l": ((0.55, 0.15, -0.80), (0.55, -0.90, 0.25))}, "nod": 0.38},
    "duck": lambda t: {"drop": 0.14, "bow": 0.62, "nod": -0.05},
    "bow": lambda t: {"bow": 0.95, "nod": 0.20},
    "crouch": lambda t: {"drop": 0.26, "bow": 0.42, "nod": -0.25, "aim": _both((0.70, 0.20, -0.75), (0.75, -0.25, -0.35))},
    "pick something up": lambda t: {"drop": 0.31 * ease(t / 0.7) * ease((2.1 - t) / 0.8), "bow": 0.95 * ease(t / 0.7) * ease((2.1 - t) / 0.8),
                                    "nod": 0.10, "aim": {"r": ((0.45, 0.05, -1.0), (0.35 + 0.65 * ease((t - 1.2) / 0.7), -0.10, -0.90 + 1.1 * ease((t - 1.2) / 0.7)))}},
    # what it carries leaves the hand in these, see RELEASE
    "put it down": lambda t: {"drop": 0.31 * ease(t / 0.7) * ease((2.1 - t) / 0.8), "bow": 0.95 * ease(t / 0.7) * ease((2.1 - t) / 0.8),
                              "nod": 0.10, "aim": {"r": ((0.45, 0.05, -1.0), (0.35, -0.10, -0.90))}},
    "drop it": lambda t: {"aim": {"r": ((0.30, 0.30, -0.90), (0.55, 0.05, -0.75))}, "nod": 0.12},
    "throw": lambda t: {"aim": {"r": (_between((-0.45, 0.50, 0.45), (0.90, 0.20, 0.30), ease((t - 0.40) / 0.16)),
                                      _between((-0.25, 0.15, 1.0), (1.0, 0.0, -0.05), ease((t - 0.40) / 0.16)))},
                        "bow": 0.18 * ease((t - 0.40) / 0.2), "nod": -0.05},
    # with what is in the hand, or with the empty hand
    "swing": lambda t: {"aim": {"r": (_between((-0.35, 0.35, 0.85), (0.85, 0.15, -0.30), ease((t - 0.42) / 0.26)),
                                      _between((-0.30, 0.10, 1.0), (1.0, 0.0, -0.25), ease((t - 0.42) / 0.26)))},
                        "bow": 0.15 * ease((t - 0.45) / 0.2), "nod": 0.08},
    "hammer": lambda t: {"aim": {"r": ((0.55, 0.15, -0.70), (0.85, 0.0, 0.25 + 0.55 * math.sin(11.0 * t)))}, "bow": 0.10, "nod": 0.20},
    "shake it": lambda t: {"aim": {"r": ((0.45, 0.25, -0.75), (0.80, 0.12 * math.sin(22.0 * t), 0.45 + 0.18 * math.sin(22.0 * t)))},
                           "nod": 0.10},
    # what one hand carries goes into the other one, see SWITCH: the two hands meet before the chest
    "switch hands": lambda t: {"aim": _both((0.50, 0.10, -0.90), (0.85, -0.60, 0.30)), "nod": 0.14},
    # an umbrella opens or closes, see OPENS: the hand that has it holds it out ahead and up, the other one is at its stick
    "open it": lambda t: {"aim": {"r": ((0.70, 0.22, -0.62), (0.80, -0.05, 0.60)), "l": ((0.55, 0.05, -0.80), (0.80, -0.55, 0.42 + 0.30 * ease((t - 0.40) / 0.45)))},
                          "nod": -0.10},
    "close it": lambda t: {"aim": {"r": ((0.70, 0.22, -0.62), (0.80, -0.05, 0.60)), "l": ((0.55, 0.05, -0.80), (0.80, -0.55, 0.72 - 0.30 * ease((t - 0.40) / 0.45)))},
                           "nod": -0.05},
    # what both hands carry goes up over the head or comes down again: the hands are led there, see RAISES
    "raise it": lambda t: {"nod": -0.12 * ease(t / 0.5)},
    "lower it": lambda t: {"nod": 0.06},
    # on what is behind it, see `_seat`; "rise": the trunk leans that far on the way down and up,
    # "settle": the hips tip back with the trunk, because thighs can't fold up further than hips allow
    "line up": lambda t: {"nod": 0.12},                     # it stands before a thing and looks down at it, for a kick
    "door": lambda t: {"bow": 0.05, "nod": 0.10},           # the hand on its handle is set by animation_doll_rig
    # with its hat or glasses, see animation_wear: the hands are set there
    "wear off": lambda t: {"nod": 0.16 * ease(t / 0.6) * ease((1.5 - t) / 0.5)},
    "wear jacket": lambda t: {"bow": 0.05},
    "wear on": lambda t: {"nod": 0.16 * ease((t - 0.6) / 0.5) * ease((1.9 - t) / 0.5)},
    "wear down": lambda t: {"bow": 0.22 * ease(t / 0.9) * ease((2.0 - t) / 0.7), "nod": 0.15},
    "wear back": lambda t: {"bow": 0.22 * ease(t / 0.8) * ease((1.9 - t) / 0.7), "nod": 0.15},
    "sit": lambda t: {"bow": 0.10, "rise": 0.60, "aim": _both((0.55, 0.12, -0.85), (0.90, -0.10, -0.12))},
    "sit on the ground": lambda t: {"bow": -0.38, "nod": 0.15, "rise": 1.1, "settle": 1.0, "aim": _both((-0.80, 0.42, -0.66), (-0.62, 0.20, -0.80))},
}
# the whole body while it takes off clothes, by how far that is; putting them on is the same backwards. "step": for each foot
# how far it goes ahead, out and up, "shift": the hips over the foot that stands (to the left is more than 0), all of its height
WEAR_LONG = {"jacket": 4.2, "closed": 5.0, "shirt": 5.0, "dress": 5.0, "pants": 6.6, "skirt": 6.6, "shoes": 6.0, "socks": 6.0, "gloves": 4.6, "suit": 8.2, "dress-down": 7.0, "shirt-down": 7.0, "dress-up": 8.2, "shirt-up": 8.2, "shirt-zip": 5.7, "closed-zip": 5.7, "shirt-open": 4.2, "closed-open": 4.2, "dress-untie": 9.4, "shirt-untie": 9.4, "dress-tie": 10.6, "shirt-tie": 10.6, "suit-zip": 9.7, "suit-backzip": 10.2, "skirt-zip": 8.6, "stockings": 6.6, "cuffs": 5.0, "belt": 3.6, "necklace": 4.0, "accessory": 3.2, "piece": 3.2, "dress-unzip": 9.0, "shirt-unzip": 9.0, "dress-zipup": 10.2, "shirt-zipup": 10.2}


def _up_and_back(tau, begins, ends, go=0.5):
    return ease((tau - begins) / go) * ease((ends - tau) / go)


def _arc(tau, begins, long=0.75):
    """(how far on the way, how high) of a step."""
    x = min(1.0, max(0.0, (tau - begins) / long))
    return ease(x), math.sin(math.pi * x)


def _undress(kind, tau):
    if kind == "suit" or kind.endswith("-up"):      # first the arms come out of it
        return _undress("pants", max(0.0, tau - 1.6))
    if kind == "suit-zip":
        return {**_undress("suit", max(0.0, tau - 1.5)), **({"nod": 0.30 * _up_and_back(tau, 0.1, 1.5, 0.45)} if tau < 1.5 else {})}
    if kind in ("suit-backzip", "skirt-zip") or kind.endswith(("-unzip", "-zipup")):        # the zipper first, then the same as without
        then = {"backzip": "", "zip": "", "unzip": "-down", "zipup": "-up"}
        name, _, way = kind.partition("-")
        return {**_undress(name + then[way], max(0.0, tau - 2.0)), **({"nod": 0.25 * _up_and_back(tau, 0.1, 2.0)} if tau < 2.0 else {})}
    if kind.endswith(("-zip", "-open")):        # over the arms, as a jacket; it looks at its zipper first
        return {"bow": 0.05, "nod": 0.30 * _up_and_back(tau, 0.1, 1.8, 0.45) if kind.endswith("-zip") else 0.0}
    if kind.endswith(("-untie", "-tie")):       # both hands behind the neck first
        return {**_undress(kind.replace("-untie", "-down").replace("-tie", "-up"), max(0.0, tau - 2.4)),
                **({"nod": 0.30 * _up_and_back(tau, 0.1, 2.2)} if tau < 2.4 else {})}
    if kind.endswith("-down"):                  # it drops by itself: the body only steps out of it, and bends to pick it up
        later = max(0.0, tau - 0.4)
        deep = ease((later - 2.9) / 0.9) * ease((4.7 - later) / 1.0)
        return {**_undress("pants", later), "bow": 1.0 * deep, "drop": 0.17 * deep, "nod": 0.25 * _up_and_back(tau, 1.0, 3.0) + 0.10 * deep}
    if kind in ("shirt", "dress", "closed"):
        over = _up_and_back(tau, 1.5, 3.4, 0.7)
        return {"bow": 0.10 * _up_and_back(tau, 0.1, 1.9), "nod": 0.30 * over}
    if kind in ("pants", "skirt"):
        deep = ease((tau - 0.55) / 1.1) * ease((4.7 - tau) / 1.0)
        found, shift = {}, 0.0
        for side, sign, begins, home in (("l", 1.0, 1.95, 4.75), ("r", -1.0, 2.80, 5.55)):
            (out, high), (back, low) = _arc(tau, begins), _arc(tau, home, 0.6)
            found[side] = (-0.17 * (out - back), 0.0, 0.12 * high + 0.03 * low)
            shift -= sign * 0.045 * max(high, 0.6 * low)
        return {"bow": 1.0 * deep, "drop": 0.17 * deep, "nod": 0.10 * deep, "step": found, "shift": shift}
    if kind == "stockings":
        return _undress("pants", tau)
    if kind in ("belt", "necklace", "accessory", "piece"):
        return {"nod": {"belt": 0.35, "necklace": 0.25}.get(kind, 0.0) * _up_and_back(tau, 0.1, 1.9)}
    if kind in ("gloves", "cuffs"):
        return {"nod": 0.22 * _up_and_back(tau, 0.2, 3.6)}
    first, second = _up_and_back(tau, 0.1, 2.3, 0.75), _up_and_back(tau, 2.4, 4.6, 0.75)        # shoes: one foot, then the other
    return {"bow": 0.80 * max(first, second), "drop": 0.04 * max(first, second), "nod": 0.15 * max(first, second), "shift": 0.045 * (second - first),
            "step": {"l": (0.13 * first, 0.0, 0.20 * first), "r": (0.13 * second, 0.0, 0.20 * second)}}


PICK_UP = 2.0                                               # seconds until clothes that lay somewhere are held
for _kind in (kind for kind in WEAR_LONG if kind != "jacket"):
    GESTURES[f"wear {_kind} off"] = lambda t, kind=_kind: _undress(kind, t)
    GESTURES[f"wear {_kind} on"] = lambda t, kind=_kind: _undress(kind, WEAR_LONG[kind] - t)
    GESTURES[f"wear {_kind} back"] = lambda t, kind=_kind: _undress(kind, WEAR_LONG[kind] - max(0.0, t - PICK_UP))
STANDING = (*(name for name in GESTURES if name.startswith("wear ") and name.count(" ") == 2), "line up", "bow", "crouch", "pick something up", "put it down", "sit", "sit on the ground", "door", "wear down", "wear back", "wear jacket")       # it stops for these
SWITCH = 0.60       # seconds into "switch hands", the other hand has it
RAISES = 0.7           # seconds in which a thing that both hands carry goes up over the head, or comes down
OPENS = (0.40, 0.50)  # seconds into "open it" and "close it" at which the thing begins to open, and how long that takes
RELEASE = {"put it down": 1.0, "drop it": 0.35, "throw": 0.50}     # seconds into these, what it carries leaves the hand
COME = {"sit": 0.9, "sit on the ground": 1.2}           # seconds to get into it, and out again
NEEDED = ("pelvis", "chest", "head", "thigh_l", "shin_l", "foot_l", "thigh_r", "shin_r", "foot_r")


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


def rotation(vector):
    """Rotation matrix of a turn given as axis times angle."""
    angle = math.sqrt(float(vector[0]) ** 2 + float(vector[1]) ** 2 + float(vector[2]) ** 2)
    if angle < 1e-9:
        return np.eye(3)
    x, y, z = vector[0] / angle, vector[1] / angle, vector[2] / angle
    c, s = math.cos(angle), math.sin(angle)
    k = 1.0 - c
    return np.array(((c + x * x * k, x * y * k - z * s, x * z * k + y * s),
                     (y * x * k + z * s, c + y * y * k, y * z * k - x * s),
                     (z * x * k - y * s, z * y * k + x * s, c + z * z * k)))


def turn_of(matrix):
    """The opposite of `rotation`."""
    c = min(1.0, max(-1.0, (matrix[0, 0] + matrix[1, 1] + matrix[2, 2] - 1.0) / 2.0))
    angle = math.acos(c)
    if angle < 1e-7:
        return np.zeros(3)
    axis = np.array((matrix[2, 1] - matrix[1, 2], matrix[0, 2] - matrix[2, 0], matrix[1, 0] - matrix[0, 1]))
    length = math.sqrt(float(axis @ axis))
    if length < 1e-5:                           # half a turn: the axis is in the symmetric part
        square = (matrix + np.eye(3)) / 2.0
        column = square[:, int(np.argmax(np.diag(square)))]
        return column / np.linalg.norm(column) * angle
    return axis / length * angle


def part_way(matrix, amount):
    if amount <= 0.0:
        return np.eye(3)
    return matrix if amount >= 1.0 else rotation(turn_of(matrix) * amount)


def unit(vector, otherwise=None):
    length = math.sqrt(float(vector @ vector))
    if length < 1e-9:
        return np.array(otherwise if otherwise is not None else (0.0, 0.0, 0.0), dtype=float)
    return vector / length


def between(a, b):
    """The shortest turn that brings direction a onto direction b."""
    a, b = unit(a), unit(b)
    axis = np.cross(a, b)
    sine, cosine = math.sqrt(float(axis @ axis)), float(a @ b)
    if sine < 1e-9:
        if cosine > 0:
            return np.eye(3)
        axis = np.cross(a, (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0))
        return rotation(unit(axis) * math.pi)
    return rotation(axis / sine * math.atan2(sine, cosine))


def frame(direction, normal):
    """Axes of a bone that bends around `normal`."""
    x = unit(direction)
    z = unit(normal - x * float(normal @ x), (0.0, 0.0, 1.0))
    return np.stack((x, np.cross(z, x), z), axis=1)


def flat(vector):
    return np.array((vector[0], vector[1], 0.0))


def yaw(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array(((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0)))


NEAR = 0.15         # of its height: as near to the place it was sent to, it is there


class Track:
    """The source motion: joints[n, role], tips[n, tip] and the turn of each bone away from its rest pose, turns[n, role].

    `extra` seconds are added after the end by going back to the moment that looks most like the last one, and carrying
    the place on the ground along.
    """

    def __init__(self, fps, joints, tips, turns, rest, rest_tips, forward, height, extra=0.0, sole=None, sits=None):
        self.fps, self.joints, self.tips, self.turns = float(fps), joints, tips, turns
        self.rest, self.rest_tips, self.height = rest, rest_tips, float(height)
        self.forward = unit(flat(np.asarray(forward, float)), (0.0, -1.0, 0.0))
        self.count = len(joints)
        self.length = (self.count - 1) / self.fps
        self.gravity = 9.81 * self.height / 1.7
        feet = joints[:, [INDEX["foot_l"], INDEX["foot_r"]]]
        rest_feet = rest[[INDEX["foot_l"], INDEX["foot_r"]]]
        self.ankle = float(rest_feet[:, 2].mean() - min(rest[:, 2].min(), rest_tips[:, 2].min()))
        balls = joints[:, [INDEX["toe_l"], INDEX["toe_r"]]]
        rest_ball = float(rest[[INDEX["toe_l"], INDEX["toe_r"]], 2].mean() - (rest_feet[:, 2].mean() - self.ankle))
        self.floor = float(min(np.percentile(feet[:, :, 2], 4) - self.ankle, np.percentile(balls[:, :, 2], 4) - rest_ball))
        self.sits = 0.065 if sits is None else min(0.17, max(0.05, float(sits)))     # hips over a seat, by height
        if sole is not None:                    # where the soles really are: the joints of a foot lie some way above them
            deep = min(0.08 * self.height, max(-0.03 * self.height, self.floor - float(sole)))
            self.floor, self.ankle = self.floor - deep, self.ankle + deep
        self.leg = float(np.mean([np.linalg.norm(rest[INDEX[f"shin_{s}"]] - rest[INDEX[f"thigh_{s}"]])
                                  + np.linalg.norm(rest[INDEX[f"foot_{s}"]] - rest[INDEX[f"shin_{s}"]]) for s in SIDES]))
        self.loop = None
        self.wanted = max(0.0, float(extra))
        if self.wanted and self.count > 6:
            self.loop = self._find_loop()
        self.seam = None                        # what the last moment of a round has that the first one has not
        if self.loop is not None:
            first, last, turn = self.loop
            back = yaw(turn).T
            step = flat(joints[last, INDEX["pelvis"]] - yaw(turn) @ joints[first, INDEX["pelvis"]])
            self.seam = ((joints[last] - step) @ back.T - joints[first], (tips[last] - step) @ back.T - tips[first],
                         [turn_of(back @ turns[last, role] @ turns[first, role].T) for role in range(turns.shape[1])],
                         min(0.3, 0.4 * (last - first) / self.fps))

    @property
    def duration(self):
        return self.length + (self.wanted if self.loop else 0.0)

    def _find_loop(self):
        """(first, last, travel): playing from `last` on to `first` shows the least."""
        i = [INDEX[r] for r in ROLES if r != "pelvis"]
        local = self.joints[:, i] - self.joints[:, [INDEX["pelvis"]]]
        speed = np.gradient(local, axis=0) * self.fps
        root = np.gradient(self.joints[:, INDEX["pelvis"]], axis=0) * self.fps
        least = max(4, round(0.45 * self.fps))
        best = None
        for last in range(max(least, int(self.count * 0.72)), self.count):
            firsts = np.arange(0, last - least + 1)
            cost = (np.sqrt(((local[firsts] - local[last]) ** 2).sum(-1)).mean(-1)
                    + 0.10 * np.sqrt(((speed[firsts] - speed[last]) ** 2).sum(-1)).mean(-1)
                    + 0.10 * np.sqrt(((root[firsts] - root[last]) ** 2).sum(-1)))
            cost = cost / self.height + 0.02 * (self.count - 1 - last) / self.count + 0.01 * firsts / self.count
            at = int(np.argmin(cost))
            if best is None or cost[at] < best[0]:
                best = float(cost[at]), int(firsts[at]), last
        _, first, last = best
        turn = self._heading(last) - self._heading(first)
        turn = math.atan2(math.sin(turn), math.cos(turn))
        if abs(turn) < math.radians(12):        # a straight run stays straight
            turn = 0.0
        return first, last, turn

    def _heading(self, index):
        d = self.turns[index, INDEX["pelvis"]] @ self.forward
        return math.atan2(d[1], d[0])

    def clock(self, tau):
        """(place in the source in seconds, turn and move of the ground after the loops so far)."""
        tau = max(0.0, tau)
        end = self.loop[1] / self.fps if self.loop else self.length
        if self.loop is None or tau <= end:
            return min(tau, self.length), 0.0, np.zeros(3)
        first, last, turn = self.loop
        span = (last - first) / self.fps
        rounds = math.floor((tau - end) / span) + 1
        inside = first / self.fps + (tau - end) - (rounds - 1) * span
        a, b = self.joints[first, INDEX["pelvis"]], self.joints[last, INDEX["pelvis"]]
        angle, move = 0.0, np.zeros(3)
        one = yaw(turn)
        step = flat(b - one @ a)
        for _ in range(int(rounds)):
            move = yaw(angle) @ step + move
            angle += turn
        return inside, angle, move

    def at(self, tau, raw=False):
        """Joints, tips and turns at this moment. "Keep going" plays a stretch again and again, and its last moment
        never is quite its first one: in a sprint both hands jumped by a hand's width each round. So a new round
        begins as the last one ended and eases into its own motion. `raw`: without that, as the rig has it."""
        inside, angle, move = self.clock(tau)
        x = min(self.count - 1.0, max(0.0, inside * self.fps))
        i = min(self.count - 2, int(x)) if self.count > 1 else 0
        w = x - i
        j = min(i + 1, self.count - 1)
        joints = self.joints[i] * (1 - w) + self.joints[j] * w
        tips = self.tips[i] * (1 - w) + self.tips[j] * w
        turns = self.turns[i if w < 0.5 else j]
        if 1e-6 < w < 1 - 1e-6:
            turns = self.turns[i] * (1 - w) + self.turns[j] * w
            x_ = turns[:, :, 0] / np.linalg.norm(turns[:, :, 0], axis=1, keepdims=True)
            y_ = turns[:, :, 1] - x_ * (x_ * turns[:, :, 1]).sum(1, keepdims=True)
            y_ /= np.linalg.norm(y_, axis=1, keepdims=True)
            turns = np.stack((x_, y_, np.cross(x_, y_)), axis=2)
        left = self.eased(tau) if not raw else 0.0
        if left > 1e-4:
            more, more_tips, more_turns, _ = self.seam
            joints, tips = joints + left * more, tips + left * more_tips
            turns = np.stack([rotation(turn * left) @ turns[role] for role, turn in enumerate(more_turns)])
        if angle or move.any():
            r = yaw(angle)
            joints, tips, turns = joints @ r.T + move, tips @ r.T + move, r @ turns
        return joints, tips, turns

    def eased(self, tau):
        """How much of the last round's end is still in the pose: 1 where a round begins, 0 a moment later."""
        if self.seam is None or tau <= self.loop[1] / self.fps or self.seam[3] <= 0.0:
            return 0.0
        return 1.0 - ease((self.clock(tau)[0] - self.loop[0] / self.fps) / self.seam[3])

    def velocity(self, tau, role="pelvis", window=0.10):
        a, b = max(0.0, tau - window / 2), min(self.duration, tau + window / 2)
        if b - a < 1e-6:
            return np.zeros(3)
        i = INDEX[role]
        return (self.at(b)[0][i] - self.at(a)[0][i]) / (b - a)


class State:
    """All that changes from step to step, as numbers that can be mixed for a time between two steps."""
    KEYS = ("tau", "rate", "move", "turn", "veer", "tuck", "body", "speed", "drop", "sink", "lean", "tilt", "stand", "arms", "fling", "stride", "level", "up_l", "up_r", "swing", "gaze",
            "foot_l", "foot_r", "hold_l", "hold_r", "level_l", "level_r", "twist", "spin", "look", "away", "style", "favour", "clock", "lie", "nod", "point_l", "point_r", "hand_l", "hand_r", "grip_l",
            "grip_r", "went", "hang")

    def __init__(self):
        self.tau, self.rate = 0.0, 1.0
        self.move = np.zeros(3)                 # the ground under the source motion has moved by this much
        self.turn = self.veer = 0.0             # and has turned by this much, and how fast it turns
        self.rise = self.tuck = 0.0             # a jump: how fast it goes up, and how far the feet are pulled up
        self.leap = None                        # what is known of the jump that is going on
        self.done = ()                          # (id, time) of the directions that were followed
        self.route = None, 0                    # the place it goes to, and the corner on the way there that is next
        self.bumps = 0                          # how often it ran into something
        self.turned = 0.0                       # how far it has turned for the place it is heading for
        self.aside = self.off = 0.0             # going around somebody: turned by this much, and this far beside its way
        self.body, self.speed = np.zeros(3), np.zeros(3)    # planar offset of the hips from the source, or (away) their place
        self.away = 0.0
        self.level = self.up_l = self.up_r = 0.0        # how much higher the ground is under the hips and under each foot
        self.drop = self.sink = 0.0             # how much lower the hips are, and how fast that changes
        self.lean, self.tilt = np.zeros(3), np.zeros(3)     # turn of the trunk, and how fast it turns
        self.twist = self.spin = 0.0
        self.stand = 0.0                        # 0 the source's pose, 1 a standing one
        self.arms = self.swing = 0.0            # arms thrown out for balance
        self.fling = np.zeros(3)                # which way
        self.stride = 0.0                       # the arms swing: how far the left foot is ahead
        self.gaze = 0.0
        self.look = np.zeros(3)
        self.foot_l, self.foot_r = np.zeros(3), np.zeros(3)
        self.hold_l = self.hold_r = 0.0         # 0 the foot follows the source, 1 it is where the balance put it
        self.level_l = self.level_r = 0.0       # the sole lies flat
        self.lie = self.nod = 0.0               # the hips turn with the trunk; the head bends back on its own
        self.point_l = self.point_r = 0.0       # the toes point down (a quarter turn) or back (half a turn)
        self.hand_l, self.hand_r = np.zeros(3), np.zeros(3)     # where the hands press on the ground
        self.grip_l = self.grip_r = 0.0
        self.went = np.zeros(3)                 # how far the body has followed a pull
        self.hang = self.plunge = 0.0           # physics: how high a hand has lifted the whole body, and how fast it falls
        self.mode = FREE
        self.waiting = None                     # (cue id, moment both feet settled) for a live change of mind
        self.calm = False                       # it was told to stop, and nothing happened to it
        self.heading = 0.0
        self.style = np.zeros(len(STYLE))       # the mood, that comes and goes by and by
        self.favour = 0.0                       # a limp: 1 the left foot carries the body, -1 the right one
        self.acts = ()                          # (id, time) of the gestures that began
        self.clock = 0.0                        # for what goes on in the character's own time

    def copy(self):
        other = State.__new__(State)
        other.__dict__.update({k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in self.__dict__.items()})
        return other

    def mix(self, other, w):
        result = self.copy()
        for key in self.KEYS:
            setattr(result, key, getattr(self, key) * (1 - w) + getattr(other, key) * w)
        result.heading = self.heading + math.remainder(other.heading - self.heading, math.tau) * w
        return result


class Pose:
    """New place of every joint, and the turn of every bone away from the source pose at the same moment."""

    def __init__(self, joints, tips):
        self.joints, self.tips = joints, tips
        self.turns = {role: np.eye(3) for role in ROLES}
        self.changed = False


class _Shut:
    """The ground with the doors that are shut at this moment."""

    def __init__(self, ground, leaves):
        self.ground, self.leaves = ground, leaves

    def __call__(self, x, y, z):
        return self.ground(x, y, z)

    def near(self, x, y, z, far):
        for leaf in self.leaves:
            (ax, ay), (bx, by) = leaf["from"], leaf["to"]
            if leaf["low"] - far < z < leaf["high"] + far:
                wx, wy = bx - ax, by - ay
                along = max(0.0, min(1.0, ((x - ax) * wx + (y - ay) * wy) / max(1e-9, wx * wx + wy * wy)))
                if math.hypot(x - ax - along * wx, y - ay - along * wy) < far:
                    return True
        return self.ground.near(x, y, z, far)

    def wall(self, start, way, far):
        far = self.ground.wall(start, way, far)
        for leaf in self.leaves:
            if leaf["low"] <= start[2] <= leaf["high"]:
                hit = crossed(start, (start[0] + way[0] * far, start[1] + way[1] * far), leaf)
                far = far if hit is None else far * hit
        return far


def crossed(a, b, leaf):
    """How much of the way from a to b is done where it goes through a door, or None."""
    (ax, ay), (bx, by) = leaf["from"], leaf["to"]
    wx, wy, dx, dy = bx - ax, by - ay, b[0] - a[0], b[1] - a[1]
    cross = dx * wy - dy * wx
    if abs(cross) < 1e-12:
        return None
    part, along = ((ax - a[0]) * wy - (ay - a[1]) * wx) / cross, ((ax - a[0]) * dy - (ay - a[1]) * dx) / cross
    return part if 0.0 <= part <= 1.0 and 0.0 <= along <= 1.0 else None


class Doll:
    def __init__(self, track, events=(), ground=None, leaves=()):
        """events: dicts with "kind" ("rock" or "push"), "start", "amount" (0 to 2), "pause", "fall", and for a rock "place" and
        "size", for a push "push" (metres a second for someone 1.7 m tall) and "role". A rock that is "slick" is a slippery
        spot. Directions: "go" to a "place" (and "pause" there), "look" at a "place" for "pause" seconds, "wait" for
        "pause" seconds, "jump", "pace" ("amount" times as fast from then on), "mood" (a name in MOODS, from then on), and
        "gesture" (a name in GESTURES, for "pause" seconds, with "side" "l" for the left arm).
        "meet": it goes to "place", turns to the angle "face" and stays there for "pause" seconds.
        "own" in place of "place" is seen from the character at that moment: metres ahead, to the left and up, for
        someone 1.7 m tall. "own" with a push means that "push" is given that way.
        `ground`: height of the ground at x, y below z, or None where there is nothing. Without it the ground is flat.
        `leaves`: the doors, see Doors.leaves. One that is shut is a wall."""
        self.ground = self.there = ground       # `there`: with the doors that are shut now
        self.leaves = [leaf for leaf in leaves] if hasattr(ground, "near") and hasattr(ground, "wall") else []
        self.stops = {}                         # the ways that end at a shut door
        self.routes = {}                        # the way to each place it walks to, see animation_route
        self.track = track
        self.H = track.height
        self.metre = self.H / 1.7
        self.index = INDEX
        self.rocks = [dict(e, place=np.asarray(e["place"], float)) for e in events if e["kind"] == "rock"]
        self.pushes = sorted((dict(e, push=np.asarray(e["push"], float)) for e in events if e["kind"] == "push"),
                             key=lambda e: e["start"])
        self.pulls = [e for e in events if e["kind"] == "grab"]
        self.physics = any(e["kind"] == "physics" for e in events)     # a body that is lifted hangs, and falls when let go
        self.directions = sorted((dict(e) for e in events if e["kind"] in ("go", "look", "wait", "jump", "pace", "mood", "gesture", "meet")),
                                 key=lambda e: e["start"])
        for one in self.directions:
            if "place" in one:
                one["place"] = np.asarray(one["place"], float)
        self.looks = [event for event in self.directions if event["kind"] == "look"]
        self.bank = np.zeros(3)
        self.omega = math.sqrt(track.gravity / (track.leg * 1.02))
        rest, sole = track.rest, track.rest[[INDEX["foot_l"], INDEX["foot_r"]], 2].mean() - track.ankle
        self.ball = float(rest[[INDEX["toe_l"], INDEX["toe_r"]], 2].mean() - sole)      # height of the ball of the foot
        self.states = [State()]
        self.states[0].heading = track._heading(0)
        self.states[0].style = self._style(0.0)
        self.memory = [None]                    # what the state does not hold: the plan of the catch
        self._besides = ()
        self.kicked = {}                        # rock id -> (time, speed it got)
        self.met = {}                           # rock id -> time it was hit
        self.company = []                       # the others it goes around, see _free_of_others
        self.tried = {}                         # how long it has walked to a place it was sent to
        self.beside = {}                        # go -> where it goes instead, because somebody stands there
        self.waited = {}                        # go -> how often it stopped behind somebody
        self.holds = []                         # (from, until, where or None): it stands and waits for somebody who comes down the stairs
        self.serial = next(SERIAL)              # which one this is, for those that depend on what it does
        self._going, self._side = (None, 0.0), 0        # the side on which to go around the one in its way
        self.plan = None
        self.end = None
        self._last_feet = None
        self._stand = self._standing()
        self._plants = self._find_plants() if ground else None

    # ------------------------------------------------------------ running it forward
    @property
    def duration(self):
        if self.end is None:
            for one in self.directions:         # the way there, for the limit
                if one["kind"] == "go" and "place" not in one:
                    one["far"] = float(np.linalg.norm(one["own"])) * self.metre
            # Time spent deciding what to do is authored motion. It must not
            # consume the solver's allowance for a catch or a difficult step.
            reactions = sum(25.0 + event.get("pause", 0.0) for event in (*self.rocks, *self.pushes))
            limit = self.track.duration / self._slowest() + 25.0 + reactions + sum(
                8.0 + e.get("pause", 0.0) for e in self.directions) + sum(
                (e["far"] if "far" in e else float(np.linalg.norm(e["place"] - self.track.joints[0, 0]))) / (0.12 * self.metre) for e in self.directions if e["kind"] in ("go", "meet"))
            while self.end is None and len(self.states) * STEP < limit:
                self._advance()
            if self.end is None:
                self.end = len(self.states) * STEP
        return self.end

    def state(self, time):
        time = max(0.0, time)
        x = time / STEP
        i = int(x)
        while len(self.states) < i + 2 and self.end is None:
            self._advance()
        i = min(i, len(self.states) - 1)
        j = min(i + 1, len(self.states) - 1)
        w = min(1.0, max(0.0, x - i))
        a, b = self.states[i], self.states[j]
        if i == j or w < 1e-9:
            return a
        if (a.mode == FREE) != (b.mode == FREE):        # one follows the source, the other stands on its own feet
            a, b = self._anchored(a), self._anchored(b)
        return a.mix(b, w)

    def arrives(self, ident):
        """When it stands where it was sent to. None if it doesn't get there."""
        at = 0
        while True:
            for at in range(at, len(self.states)):
                waiting = self.states[at].waiting
                if waiting and waiting[0] == ident:
                    return waiting[1]
            at = len(self.states)
            if self.end is not None or at * STEP > 180.0:
                return None
            for _ in range(30):
                if self.end is None:
                    self._advance()

    def hopped(self):
        """The rocks that it jumped over without touching them, and when."""
        return {ident: time for ident, time in self.states[-1].done if ident not in self.met
                and any(rock.get("hop") and rock.get("id") == ident for rock in self.rocks)}

    def over(self, ident, kind, begin, seconds):
        """When what began at `begin` is over and the character goes on. None if it never comes to that."""
        if begin is None:
            return None
        if kind in ("pace", "mood"):
            return begin + 0.6
        halts = kind == "gesture" and next((e["gesture"] in STANDING for e in self.directions if e["id"] == ident), False)
        if kind == "look" or (kind == "gesture" and not halts):
            return begin + seconds
        length = self.duration
        if kind in ("go", "wait", "jump", "gesture", "meet") or ident in self.hopped():
            begin = dict(self.states[-1].done).get(ident)
            if begin is None:
                return None
        states = self.states
        i, last = max(0, int(begin / STEP)), min(len(states), int(length / STEP) + 1)
        soon = min(last, i + 20)                # a push takes a moment to throw it off balance
        i = next((k for k in range(i, soon) if states[k].mode != FREE or states[k].leap), soon - 1)
        while i < last and (states[i].mode != FREE or states[i].leap):
            i += 1
        return min(length, i * STEP)

    @staticmethod
    def _foot(s, joints, foot):
        return joints[INDEX[f"foot_{foot}"]] + UP * getattr(s, f"up_{foot}")

    def _anchored(self, s):
        """The same pose, with hips and feet given as places."""
        s = s.copy()
        joints, _, _ = self._source(s)
        for foot in SIDES:
            hold = getattr(s, f"hold_{foot}")
            if hold < 1.0:
                setattr(s, f"foot_{foot}", getattr(s, f"foot_{foot}") * hold + self._foot(s, joints, foot) * (1 - hold))
                setattr(s, f"level_{foot}", getattr(s, f"level_{foot}") * (hold if s.away < 1.0 else 1.0))
                setattr(s, f"hold_{foot}", 1.0)
        if s.away < 1.0:
            here = flat(joints[INDEX["pelvis"]])
            s.body = here + s.body if s.away <= 0.0 else here * (1 - s.away) + s.body * s.away
            s.away = 1.0
        return s

    def branch(self, pull):
        """The same performance up to where `pull` begins. What the pull does after that is worked out as it goes on."""
        begin = max(1, min(len(self.states), int(pull["start"] / STEP) + 1))
        if self.states[begin - 1].mode != FREE:         # it would need the plan of that moment
            return None
        self.state(pull["start"])
        told = [{k: v for k, v in one.items() if k != "place" or "own" not in one} for one in self.directions]
        other = Doll(self.track, [*self.rocks, *self.pushes, *self.pulls, *told, pull], self.ground, self.leaves)
        other.states = self.states[:begin]
        other.physics = self.physics
        other.company, other.holds, other.beside = self.company, self.holds, dict(self.beside)
        other.waited = dict(self.waited)
        other.tried = dict(self.tried)
        other.met = {key: time for key, time in self.met.items() if time < begin * STEP}
        other.kicked = {key: kick for key, kick in self.kicked.items() if key in other.met}
        return other

    # how far a part can be pulled, in character heights, before the character has to go along
    SLACK = {"pelvis": 0.10, "spine_low": 0.12, "spine_mid": 0.14, "chest": 0.16, "neck": 0.17, "head": 0.18, "clavicle": 0.17,
             "upper_arm": 0.18, "forearm": 0.26, "hand": 0.32}

    def _pulled(self, time):
        """How far the pulls of this moment want the whole body to go."""
        total = np.zeros(3)
        for pull in self.pulls:
            role = pull["role"][:-2] if pull["role"][-2:] in ("_l", "_r") else pull["role"]
            if role not in self.SLACK:
                continue
            value = pull_at(pull["points"], pull["start"], 0.0, pull.get("latch", False), pull.get("amount", 1.0), time)
            if value is None:
                continue
            value = flat(value)
            far = float(np.linalg.norm(value))
            if far > self.SLACK[role]:
                total += value * ((far - self.SLACK[role]) / far) * self.H
        return total

    DROP = 0.30         # let go from higher than this, in character heights, it does not land on its feet
    # physics: how far up a part can be pulled before the whole body leaves the ground. An arm is stretched up first.
    LIFT = {**{role: 0.5 * slack for role, slack in SLACK.items()}, "hand": 0.58, "forearm": 0.34, "upper_arm": 0.10}

    def _lifted(self, time):
        """Physics: how high the hands that hold it now have lifted the whole body. None when nobody holds it up."""
        high = None
        for pull in self.pulls:
            role = pull["role"][:-2] if pull["role"][-2:] in ("_l", "_r") else pull["role"]
            points, elapsed = pull["points"], time - pull["start"]
            if role not in self.SLACK or not points or elapsed < 0.0 or (elapsed >= points[-1][0] and not pull.get("latch", False)):
                continue
            value = pull_at(points, pull["start"], 0.0, True, pull.get("amount", 1.0), time)
            if value is not None:
                up = (float(value[2]) - self.LIFT[role]) * self.H
                if up > 0.0:
                    high = max(high or 0.0, up)
        return high

    def _weigh(self, s, time):
        """Physics: it hangs from the hand that lifts it, falls when it is let go, and lands or goes down."""
        high = self._lifted(time - 2 * STEP)
        if high is not None:
            s.hang, s.plunge = high, 0.0
        elif s.hang > 0.0:
            s.plunge -= self.track.gravity * STEP
            s.hang += s.plunge * STEP
            if s.hang <= 0.0:
                speed, s.hang, s.plunge = -s.plunge, 0.0, 0.0
                if speed > math.sqrt(2.0 * self.track.gravity * self.DROP * self.H) and s.mode == FREE:
                    ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
                    joints, _, _ = self._source(s)
                    s.tilt += np.cross(UP, ahead) * 0.6
                    self._lose_balance(s, time, joints, self._velocity(s) + s.speed + ahead * 0.4 * self.metre, None,
                                       {"id": None, "amount": 1.0, "pause": 1.0, "fall": True})
                    self.plan["shove"] = ahead * 0.4 * self.metre
                else:
                    s.sink += 1.1 * speed           # the knees take it

    def _advance(self):
        s = self.states[-1].copy()
        time = len(self.states) * STEP
        if (s.tau >= self.track.duration - 1e-9 and s.mode == FREE and self._calm(s) and not self._expected(s, time)
                and not any(push["start"] >= time - STEP and push.get("late") for push in self.pushes)):
            self.end = (len(self.states) - 1) * STEP
            return
        s.clock = time
        s.style = s.style + (self._style(time) - s.style) * STEP / 0.45
        if np.abs(s.style).max() < 1e-4:
            s.style = np.zeros(len(STYLE))
        for one in self.directions:
            if one["kind"] == "gesture" and one["start"] <= time and all(one["id"] != ident for ident, _ in s.acts) and (
                    one["gesture"] not in STANDING or (s.mode == THINK and any(one["id"] == ident for ident, _ in s.done))):
                s.acts = (*s.acts, (one["id"], time))
            if "own" in one and "place" not in one and one["start"] <= time:
                one["place"] = self._here(s) + self._from_own(s, one["own"])
        self.there = self._shut(s, time)
        for push in self.pushes:
            if time - STEP <= push["start"] < time:
                self._push(s, push, time)
        if self.physics and (self.pulls or s.hang > 0.0):
            self._weigh(s, time)
        self.bank = np.zeros(3)
        # a little late, so that a pull that is still going on is never guessed ahead: what was seen is what is kept
        self.drag = self._pulled(time - 2 * STEP) if self.pulls else np.zeros(3)
        getattr(self, ("_free", "_catch", "_gather", "_think", "_resume", "_fall", "_walk")[s.mode])(s, time)
        if s.mode != THINK:
            s.waiting = None
        elif s.waiting is None and self.plan.get("cause") and not self.plan.get("fall"):
            s.waiting = (self.plan["cause"], time)
        if s.mode != WALK:
            s.stride *= 1.0 - STEP / 0.15
        if s.mode in (CATCH, GATHER, THINK, RESUME):
            for foot in SIDES:                  # the soles come back from the roll of a walk
                setattr(s, f"point_{foot}", getattr(s, f"point_{foot}") * (1.0 - STEP / 0.07))
        if s.mode in (CATCH, GATHER, THINK, WALK):
            self._settle(s)
        elif s.mode == RESUME:
            self._feel(s, self._source(s)[0])
        if s.mode != FREE:
            s.veer = s.veer if s.mode == WALK else 0.0
            self._come_down(s)
        if s.mode != FALL:
            self._springs(s)
        if s.mode != FREE or not self.drag.any():
            s.went = s.went + (self.drag - s.went) * STEP / 0.22
        way = np.array((math.cos(s.heading), math.sin(s.heading), 0.0)) * 0.35 + np.cross(s.lean, UP) * 2.2
        s.fling = way if s.arms < 0.01 else s.fling + (way - s.fling) * STEP / 0.12
        s.tau = min(self.track.duration, s.tau + s.rate * STEP)
        self.states.append(s)

    def _style(self, time):
        """What the mood of this moment asks for."""
        last = [e for e in self.directions if e["kind"] == "mood" and e["start"] <= time]
        return MOODS[last[-1]["mood"]] * float(last[-1].get("amount", 1.0)) if last else MOODS["normal"]

    def _here(self, s):
        """The place on the ground under the hips."""
        source = flat(self._source(s)[0][INDEX["pelvis"]])
        here = source + s.body if s.away <= 0.0 else source * (1 - s.away) + flat(s.body) * s.away
        return flat(here) + UP * (self.track.floor + s.level)

    def _from_own(self, s, own):
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        return (ahead * own[0] + np.cross(UP, ahead) * own[1] + UP * own[2]) * self.metre

    def _limp(self, s, joints):
        """Which foot carries the body, for a character that spares one of them. Returns how much faster the clock runs:
        the bad leg gets it over with, and the other one takes its time."""
        bad = s.style[FEEL["limp_l"]] - s.style[FEEL["limp_r"]]
        if abs(bad) < 0.01:
            s.favour = 0.0
            return 1.0
        low = [math.exp(-max(0.0, joints[INDEX[f"toe_{f}"], 2] - self.track.floor - self.ball) / (0.02 * self.H)) for f in SIDES]
        s.favour += (math.tanh(2.2 * (low[0] - low[1])) - s.favour) * STEP / 0.06
        return 1.0 + 0.42 * max(-1.2, min(1.2, bad)) * s.favour

    @staticmethod
    def _calm(s):
        return (abs(s.drop) < 1e-3 and np.abs(s.lean).max() < 0.01 and np.abs(s.body).max() < 1e-3 and s.stand < 1e-3
                and s.move[2] <= 0.0 and s.leap is None and s.gaze < 0.01)

    def _springs(self, s):
        """The trunk rights itself, with the limited strength a body has."""
        strong = {FREE: 34.0, CATCH: 13.0, GATHER: 20.0, THINK: 26.0, RESUME: 26.0, WALK: 30.0}[s.mode]
        late = self.plan is not None and self.plan["time"] < 0.13      # nobody reacts faster than this
        if late:
            strong = 0.0
        s.tilt += (-strong * (s.lean - self.bank) - (0.0 if late else 1.7 * math.sqrt(strong)) * s.tilt) * STEP
        s.lean += s.tilt * STEP
        angle = float(np.linalg.norm(s.lean))
        if angle > 1.15:
            s.lean *= 1.15 / angle
            s.tilt *= 0.5
        s.spin += (-30.0 * s.twist - 8.0 * s.spin) * STEP
        s.twist += s.spin * STEP

    # ............................................................ the ground
    STAIR = 0.19        # of the height: the highest step that it takes on its way to somewhere, rather than going around
    REACH = 0.36        # of the height: the highest step it can take

    def under(self, place, s):
        """Height of the ground below a place, as far as this character can step up or down there."""
        floor = self.track.floor
        if self.ground is None:
            return floor
        here = floor + s.level
        high = self.ground(float(place[0]), float(place[1]), here + self.REACH * self.H)
        if high is None or abs(high - floor) < 0.012 * self.H:
            high = floor
        return max(high, here - self.REACH * self.H)

    def _steps(self, s, foot, way):
        """The steps of stairs along the way from a foot that stands: [(begins, ends, height)], as distances from that foot.
        Empty where the ground has no edge there, or only one, like a kerb."""
        if self.ground is None:
            return ()
        small, edge = 0.011 * self.H, 0.03 * self.H
        heights, high = [], self.under(foot, s)
        foot = flat(foot)
        for k in range(-16, 62):
            x, y = foot[0] + way[0] * k * small, foot[1] + way[1] * k * small
            found = self.ground(float(x), float(y), high + self.REACH * self.H)
            heights.append(self.track.floor if found is None else found)
        found, begins = [], -math.inf
        for k in range(1, len(heights)):
            if abs(heights[k] - heights[k - 1]) > edge:
                found.append((begins, (k - 16.5) * small, heights[k - 1]))
                begins = (k - 16.5) * small
        found.append((begins, math.inf, heights[-1]))
        k = 1
        while k < len(found) - 1:               # the worn edge of a stone step is no step
            (b0, _, h0), (b1, e1, _), (_, e2, h2) = found[k - 1:k + 2]
            if e1 - b1 < 0.045 * self.H:
                found[k - 1:k + 2] = [(b0, e1, h0), (e1, e2, h2)] if h0 < h2 else [(b0, b1, h0), (b1, e2, h2)]
            else:
                k += 1
        rises = [b[2] - a[2] for a, b in zip(found, found[1:])]
        if not any(a * b > 0.0 and max(abs(a), abs(b)) < self.STAIR * 1.25 * self.H for a, b in zip(rises, rises[1:])):
            return ()
        return found

    def _next_step(self, s, step, way, natural):
        """Where the foot in the air comes down on stairs: {"low", "high": how far from the foot that stands, "deep", "up"}."""
        steps = self._steps(s, step["at"], way)
        ball = 0.05 * self.H                    # the heel can stand over the edge of a short step
        here = next((k for k, one in enumerate(steps) if one[0] <= ball < one[1]), None)
        if here is None or here + 1 == len(steps) and len(steps) < 3:
            return None
        sole, heel = 0.128 * self.H, 0.036 * self.H       # from the ankle to the tip of the shoe, and to its back
        begins, ends, high = steps[here]
        if here + 1 == len(steps) or ends - sole > 0.6 * natural and math.isinf(begins):        # still on the floor, or up already
            if math.isinf(ends):
                return None
            return {"low": -math.inf, "high": ends - sole, "deep": None, "up": 0.0, "floor": high}
        begins, ends, then = steps[here + 1]
        up = then - high
        low, far = begins + heel, ends - (sole if here + 2 < len(steps) and steps[here + 2][2] > then else 0.075 * self.H)
        if far < low:                           # the step is shorter than the foot: the heel, or the toes, stand over its edge
            low = far = far if up > 0.0 else low
        return {"low": low, "high": far, "deep": None if math.isinf(ends) else ends - begins, "up": up, "floor": then}

    def _clear(self, s, here, way, far):
        """How far the body can go in a direction: to somebody who is there, to something that is too high to step on, or
        to an edge that is too deep to step down."""
        far = self._free_of_others(s, here, way, far)
        return self._clear_ground(s, here, way, far) if far > 0.0 else 0.0

    def _free_of_others(self, s, here, way, far):
        """`company`: (where somebody is at a time, how wide they are, on which side to go around them: 1 left, -1 right).
        Who stands in the same place already is no help."""
        here, self._side = flat(here), 0
        for where, wide, turn in self.company:
            now = where(s.clock)
            if abs(float(now[2]) - s.level) > 0.9 * self.H:
                continue                        # on the floor above, or below
            now = flat(now) - here
            if float(now @ now) < (0.22 * self.H) ** 2:
                continue
            if s.clock != self._going[0]:
                self._going = s.clock, float(np.linalg.norm(flat(self._velocity(s, 0.5))))
            pace = self._going[1]
            reach = wide + 0.17 * self.H
            along = float(now @ way)
            beside = now - way * along
            gap = reach * reach - float(beside @ beside)
            then = flat(where(s.clock + 0.15)) - here - way * (pace * 0.15)
            if float(np.linalg.norm(then) - np.linalg.norm(now)) > 0.02 * self.H:       # more than somebody who stands sways
                continue                        # they get away from it: it need not mind them
            if along > 0.0 and gap > 0.0 and along - math.sqrt(gap) < far:      # where they are now
                far, self._side = max(0.0, along - math.sqrt(gap)), turn
            if pace < 0.25 * self.metre or along <= 0.0:
                continue                        # nobody minds who comes from behind
            for k in range(1, 10):              # and where both are in a moment: they may come towards it. That is no
                soon = k * 0.15                 # wall it runs into, so there is always a little room left
                then = flat(where(s.clock + soon)) - here
                to = then - way * (pace * soon)
                if float(to @ to) < reach * reach and float(then @ way) > 0.0:
                    if max(0.12 * self.H, far * (soon - 0.15) / 1.35) < far:
                        far, self._side = max(0.12 * self.H, far * (soon - 0.15) / 1.35), turn
                    break
        return far

    def _clear_ground(self, s, here, way, far):
        wall = getattr(self.there, "wall", None)
        if wall is None:
            return far
        side = np.cross(UP, way) * 0.10 * self.H
        here, high, reach = flat(here), self.track.floor + s.level, self.REACH * self.H
        rays = [(up * self.H, side * beside) for up in (0.40, 0.75) for beside in (-1.0, 1.0)]
        open_ = all(wall(here + UP * (high + up) + aside, way, far) >= far for up, aside in rays)
        step = 0.14 * self.H
        for k in range(math.ceil(far / step)):
            start = here + way * (k * step)
            if not open_:                       # stairs come nearer to the rays too: from step to step only a wall is left
                near = min(wall(start + UP * (high + up) + aside, way, step) for up, aside in rays)
                if near < step:
                    return min(far, k * step + near)
            next_ = start + way * step
            found = self.ground(float(next_[0]), float(next_[1]), high + reach)
            found = self.track.floor if found is None else found
            if found < high - reach:
                return min(far, k * step)
            high = found
        return far

    def _around(self, s, here, way, pace, angle):
        """(angle to go, distance ahead): the direction nearest to the wanted one that is free, or the wanted one."""
        far = 0.45 * self.H + 0.9 * pace
        self._side = 0
        ahead = self._clear(s, here, way, far)
        side = self._side
        wanted = yaw(angle) @ way
        if ahead >= far and self._clear(s, here, wanted, far) >= far:
            return angle, far
        side = side or self._side
        prefer = (1 if s.aside > 0 else -1) if abs(s.aside) > 0.05 else side       # it stays with the side it took
        best = None
        for turn in range(0, 151, 15):
            for sign in ((prefer, -prefer) if prefer else (1, -1) if s.veer >= 0 else (-1, 1)):
                one = angle + math.radians(turn * sign)
                open_ = self._clear(s, here, yaw(one) @ way, far)
                cost = turn / 90.0 + abs(math.remainder(one, math.tau)) * 0.25 + 3.0 * (1.0 - open_ / far) + (
                    0.7 if prefer and turn and sign != prefer else 0.0)
                if best is None or cost < best[0] - 1e-9:
                    best = cost, one
        return math.remainder(best[1], math.tau), ahead

    def _bump(self, s, time, joints, way, pace):
        """It runs into something, staggers back, and doesn't try for ever."""
        s.bumps += 1
        self._lose_balance(s, time, joints, -way * max(0.9 * self.metre, min(1.8 * self.metre, pace * 0.45)), None,
                           {"amount": 1.0, "pause": 0.8})
        self.plan["bumped"] = True
        s.tilt += np.cross(UP, -way) * 1.2

    def _find_plants(self):
        """For each foot the times in which the source motion has it on the ground: (first, last, place)."""
        track, found = self.track, {}
        count = int(track.duration * 60) + 1
        spots = {side: np.empty((count, 2, 3)) for side in SIDES}
        for i in range(count):
            joints, _, _ = track.at(i / 60)
            for side in SIDES:
                spots[side][i] = joints[INDEX[f"foot_{side}"]], joints[INDEX[f"toe_{side}"]]
        for side, way in spots.items():
            speed = np.linalg.norm(np.gradient(way[:, 1, :2], axis=0), axis=1) * 60 if count > 2 else np.zeros(count)
            low = (way[:, 1, 2] < track.floor + self.ball + 0.022 * self.H) & (speed < 1.2 * self.metre)
            edges = np.flatnonzero(np.diff(np.concatenate(([0], low.astype(int), [0]))))
            found[side] = [(a / 60, (b - 1) / 60, way[(a + b - 1) // 2].mean(0)) for a, b in zip(edges[::2], edges[1::2]) if b - a > 2]
        return found

    def _feel(self, s, joints, at_once=False):
        """The feet of the source motion find the real ground: a foot rises or sinks on its way to where it comes down."""
        if self.ground is None:
            return
        planted, floor = [], self.track.floor
        ahead = [joints, *(self._source(s, min(self.track.duration, s.tau + after * s.rate))[0] for after in (0.035, 0.07, 0.105))]
        for side in SIDES:
            foot, toe = joints[INDEX[f"foot_{side}"]], joints[INDEX[f"toe_{side}"]]
            now = getattr(s, f"up_{side}")
            coming = next(((a, b, spot) for a, b, spot in self._plants[side] if b >= s.tau), None)
            if coming is None:
                wanted, soon = self.under((foot + toe) / 2, s) - floor, 0.1
            else:
                begin, _, spot = coming
                wanted = self.under(yaw(s.turn) @ spot + s.move, s) - floor
                soon = max(0.0, begin - s.tau) / max(0.2, s.rate)
                if soon <= 0.0:
                    planted.append(side)
            if side not in planted:             # over what is in between
                needed = 0.0
                for source in ahead:
                    for part, low in (("foot", self.track.ankle), ("toe", self.ball)):
                        spot = source[INDEX[f"{part}_{side}"]]
                        if (rise := self.under(spot, s) - floor) > 0.0:
                            needed = max(needed, rise + 0.02 * self.H - (spot[2] - floor - low))
                if needed > max(wanted, now):   # an edge is close: at once, not by and by
                    wanted, soon = needed, 0.0
                else:
                    wanted = max(wanted, needed)
            speed = 1.0 if at_once else min(1.0, STEP / max(0.035, min(0.20, soon * 0.5)))
            setattr(s, f"up_{side}", now + (wanted - now) * speed)
        both = (s.up_l + s.up_r) / 2
        if len(planted) == 1:
            both = 0.6 * getattr(s, f"up_{planted[0]}") + 0.4 * both
        both = min(both, min(s.up_l, s.up_r) + 0.13 * self.H)
        s.level += (both - s.level) * (1.0 if at_once else STEP / 0.13)
        for key in ("level", "up_l", "up_r"):
            if abs(getattr(s, key)) < 1e-5 * self.H:
                setattr(s, key, 0.0)

    def _settle(self, s):
        """The hips over feet that the balance has put somewhere."""
        if self.ground is None:
            return
        high = [self.under(getattr(s, f"foot_{foot}"), s) - self.track.floor for foot in SIDES]
        s.level += (min(sum(high) / 2, min(high) + 0.13 * self.H) - s.level) * STEP / 0.13

    # ............................................................ walking along
    def _source(self, s, tau=None, raw=False):
        joints, tips, turns = self.track.at(s.tau if tau is None else tau, raw)
        if s.turn:
            turned = yaw(s.turn)
            joints, tips, turns = joints @ turned.T, tips @ turned.T, turned @ turns
        return joints + s.move, tips + s.move, turns

    def source(self, s):
        """Where the source motion has the joints at this moment, on the ground as it was moved: as the rig has them,
        without the easing where a round begins."""
        return self._source(s, raw=True)[0]

    def _velocity(self, s, window=0.10):
        """How fast the source motion carries the body along the ground."""
        return yaw(s.turn) @ flat(self.track.velocity(s.tau, window=window)) * s.rate

    def _free(self, s, time):
        s.speed += (-42.0 * (s.body - self.drag) - 10.0 * s.speed) * STEP
        s.body += s.speed * STEP
        if self.drag.any():
            s.went = s.body.copy()
        s.sink += (-60.0 * s.drop - 12.0 * s.sink) * STEP
        s.drop += s.sink * STEP
        self._relax(s, 0.30)
        joints, tips, turns = self._source(s)
        slower = self._steer(s, time, joints)
        if s.mode == FREE and s.leap is None:
            held = 0.0 if s.hang > 0.04 * self.H else 1.0        # in the air its animation waits
            s.rate += (self._pace(time, s) * self._limp(s, joints) * slower * held - s.rate) * STEP / 0.22
        if self._direct(s, time, joints):
            return
        if s.turn or s.move[2]:
            joints, tips, turns = self._source(s)
        s.heading = self._facing(turns)
        reach = s.body + s.speed / self.omega
        if np.linalg.norm(reach) > 0.115 * self.H:
            self._lose_balance(s, time, joints, self._velocity(s) + s.speed, None,
                               {"amount": 1.0, "pause": 0.35} if self.drag.any() else self._cause(time))
            return
        self._feel(s, joints)
        self._watch_feet(s, time, joints, tips)

    # ............................................................ following directions
    def _slowest(self):
        return min([1.0, *(max(0.3, e["amount"]) for e in self.directions if e["kind"] == "pace")]) * min(
            [1.0, *(max(0.4, 1.0 + 1.3 * MOODS[e["mood"]][FEEL["pace"]] * e.get("amount", 1.0)) for e in self.directions if e["kind"] == "mood")])

    def _pace(self, time, s):
        """How fast the source motion runs at this moment."""
        mood = max(0.4, 1.0 + float(s.style[FEEL["pace"]]))
        last = [e for e in self.directions if e["kind"] == "pace" and e["start"] <= time]
        return mood * (min(2.0, max(0.3, float(last[-1]["amount"]))) if last else 1.0)

    def _told(self, s, time, *kinds):
        """The last direction of these kinds that was given and is not done yet."""
        done = {ident for ident, _ in s.done}
        found = [e for e in self.directions if e["kind"] in kinds and e["start"] <= time and e.get("after", None) in (None, *done)]
        return found[-1] if found and found[-1]["id"] not in done else None

    def _steer(self, s, time, joints):
        """Turns the way of the source motion towards the place the character was sent to, around the foot that stands.
        Returns how much slower it has to go to get through the curve."""
        goal = self._told(s, time, "go", "meet")
        here = joints[INDEX["pelvis"]] + s.body
        way = self._velocity(s, 0.5)
        pace = float(np.linalg.norm(way))
        wanted, slower, around = 0.0, 1.0, False
        walls = pace > 0.25 * self.metre and s.leap is None and (hasattr(self.ground, "wall") or bool(self.company))
        if walls:
            course = way / pace
            aim = 0.0
            if goal is not None:
                to = flat(goal["place"] - here)
                aim = math.atan2(course[0] * to[1] - course[1] * to[0], float(course @ to))
            elif s.aside or s.off:              # back to the way it was on before somebody stood in it
                aim = -s.aside - max(-0.6, min(0.6, s.off * 0.6 / max(pace, 0.5 * self.metre)))
            back = aim
            aim, free = self._around(s, here, course, pace, aim)
            if free < 0.10 * self.H:
                self._bump(s, time, joints, course, pace)
                return 1.0
            if free < 0.45 * self.H + 0.9 * pace:
                fastest = min(3.6, 0.75 * self.track.gravity / pace)
                slower = min(1.0, max(0.35, free / (0.3 * self.H + 0.9 * pace)))
                wanted = max(-fastest, min(fastest, aim * 4.0))
                if self._side and free >= 0.12 * self.H:        # it saw them coming: no need to throw itself around
                    wanted = max(-1.8, min(1.8, wanted))
                around = goal is None and bool(self.company) and self._clear_ground(s, here, course, 0.45 * self.H + 0.9 * pace) >= free
                goal = None
            elif goal is None and (s.aside or s.off):
                if abs(s.aside) < 0.01 and abs(s.off) < 0.03 * self.H:
                    s.aside = s.off = 0.0
                elif aim == back:               # or somebody is still beside it
                    wanted, around = max(-2.2, min(2.2, aim * 2.5)), True
        if goal is not None and pace > 0.25 * self.metre:
            to = flat(goal["place"] - here)
            far = float(np.linalg.norm(to))
            angle = math.atan2(way[0] * to[1] - way[1] * to[0], float(way @ to))
            grip = 0.55 * self.track.gravity                            # more would throw it out of the curve
            fastest = min(3.2, grip / pace)
            bend = 2.0 * abs(math.sin(angle) if abs(angle) < math.pi / 2 else 1.0) / max(min(far, 5.0 * self.metre), 0.3 * self.H)
            full = pace / max(0.1, s.rate) * self._pace(time, s)
            slower = min(1.0, max(0.42, 0.85 * math.sqrt(grip / max(1e-9, bend)) / full))
            wanted = math.copysign(min(fastest, max(bend * pace, abs(angle) * 2.2)), angle)
            s.turned += abs(s.veer) * STEP
            brake = pace / self.omega + 0.10 * self.H if goal.get("pause") else 0.30 * self.H
            meets = goal["kind"] == "meet"
            if meets:                           # it stops a little before, and does the last steps with care
                brake = pace / self.omega + 0.38 * self.H
            beside = abs(angle) > 1.4 and far < 0.8 * self.H        # too near to run a curve to it
            if far < brake or beside or s.turned > 5.0:
                if not meets and goal.get("pause") and s.turned <= 5.0:
                    self._halt(s, time, joints, 0.02)   # what it does there needs it there: it stops, and steps over if it isn't
                    return slower
                if meets:
                    s.turned = 0.0
                    self._halt(s, time, joints, 0.02)
                    return slower
                s.done, s.turned, wanted = (*s.done, (goal["id"], time)), 0.0, 0.0
                # what it came here for begins while it stands: no second stop for that
                s.done += tuple((one["id"], time) for one in self.directions if one.get("after") == goal["id"]) if goal.get("pause") else ()
                if goal.get("pause"):
                    self._halt(s, time, joints, goal["pause"], goal["id"])
            else:
                self._watch(s, goal["place"] + UP * 0.45 * self.H, min(0.7, abs(angle) * 1.3))
        if s.style[FEEL["drift"]] and slower == 1.0:        # it can't keep a straight line
            wanted += self._wander(s) * min(1.0, pace / self.metre)
        if s.leap is not None and s.move[2] > 0.0:
            return slower                       # nothing to push against in the air
        s.veer += (wanted - s.veer) * STEP / 0.16
        if around or ((s.aside or s.off) and goal is None):
            s.aside += s.veer * STEP
            s.off += pace * math.sin(s.aside) * STEP
        if abs(s.veer) < 1e-4:
            s.veer = 0.0
            return slower
        spots, weights = [here], [0.04]
        for foot in SIDES:
            for part in ("foot", "toe"):
                spot = joints[INDEX[f"{part}_{foot}"]]
                spots.append(spot)
                weights.append(math.exp(-max(0.0, spot[2] - self.track.floor) / (0.02 * self.H)))
        pivot = flat(sum(p * w for p, w in zip(spots, weights)) / sum(weights))
        step = yaw(s.veer * STEP)
        s.turn += s.veer * STEP
        s.move = pivot + step @ (s.move - pivot)
        if pace > 1e-6:
            inside = np.cross(UP, way / pace)
            self.bank = np.cross(UP, inside) * math.atan(pace * s.veer / self.track.gravity) * 0.6
        return slower

    @staticmethod
    def _wander(s):
        return float(s.style[FEEL["drift"]]) * (math.sin(1.7 * s.clock + 0.4) + 0.5 * math.sin(2.9 * s.clock))

    def _watch(self, s, place, amount):
        """Turns the head to a place, a little more with every step. `_relax` turns it back."""
        if s.gaze < 0.02:
            s.look = np.array(place, float)
        s.look = s.look + (place - s.look) * min(1.0, STEP / 0.15)
        s.gaze = min(max(amount, s.gaze), s.gaze + STEP / 0.30 + STEP / 0.45)

    def _direct(self, s, time, joints):
        """Waiting, jumping and looking. True when the character has stopped following the source motion."""
        if s.mode != FREE:
            return True
        if s.leap is None and self._told(s, time, "go", "meet") and self._stands(s.tau):
            self._set_off(s, joints)
            return True
        if s.leap is not None:
            return self._leap(s, time)
        told = self._told(s, time, "wait")
        if told is not None:
            s.done = (*s.done, (told["id"], time))
            self._halt(s, time, joints, told["pause"], told["id"])
            return True
        for one in self.directions:
            if (one["kind"] == "gesture" and one["gesture"] in STANDING and one["start"] <= time
                    and all(one["id"] != ident for ident, _ in s.done)
                    and ("after" not in one or any(one["after"] == ident for ident, _ in s.done))):     # first it goes there
                s.done = (*s.done, (one["id"], time))
                self._halt(s, time, joints, one["pause"] + 0.1)
                return True
        told = self._told(s, time, "jump")
        if told is not None:
            s.done = (*s.done, (told["id"], time))
            s.leap = {"time": 0.0, "high": 0.24 * self.metre * told.get("amount", 1.0), "speed": self._velocity(s, 0.3)}
        else:
            self._hop(s, time, joints)
        return False

    def _hop(self, s, time, joints):
        """Jumps in time over a rock that it sees, so that it is highest above it. The jump gets longer when it is slow."""
        going = self._velocity(s, 0.3)
        pace = float(np.linalg.norm(going))
        if pace < 0.4 * self.metre:
            return
        ahead, done = going / pace, {ident for ident, _ in s.done}
        for number, rock in enumerate(self.rocks):
            key = rock.get("id", number)
            if not rock.get("hop") or key in done or key in self.met:
                continue
            to = flat(rock["place"] - joints[INDEX["pelvis"]] - s.body)
            far = float(to @ ahead)
            if far <= 0.0 or np.linalg.norm(to - ahead * far) > rock["size"] * 0.5 + 0.10 * self.H:
                continue
            brisk = max(pace, 2.6 * self.metre)         # slower than that a foot comes down on it
            high = 0.22 * self.metre + rock["size"] * 0.8
            if far <= pace * self.CROUCH + brisk * math.sqrt(2.0 * high / self.track.gravity) + 0.12 * self.metre:
                s.done = (*s.done, (key, time))
                s.leap = {"time": 0.0, "high": high, "speed": ahead * brisk}
                return

    def _expected(self, s, time):
        """The source motion is over, but somebody else counts on it: it waits, or walks there."""
        done = {ident for ident, _ in s.done}
        late = next((e for e in self.directions if e["kind"] == "meet" and e["id"] not in done), None)
        if late is None:
            return False
        joints = self._source(s)[0]
        if late["start"] <= time:
            self._set_off(s, joints)
        else:
            self._halt(s, time, joints, late["start"] - time)
        return True

    def _halt(self, s, time, joints, pause, ident=None):
        """Comes to a stop with the steps it takes, and stands for a while."""
        self._lose_balance(s, time, joints, self._velocity(s) + s.speed, None,
                           {"amount": 0.5, "pause": pause, "calm": True, "id": ident})

    # ............................................................ walking where the source motion only stands
    def _stands(self, tau):
        a, b = max(0.0, tau - 0.5), min(self.track.duration, tau + 0.5)
        if b - a < 0.2:
            return False
        way = self.track.at(b)[0][0] - self.track.at(a)[0][0]
        return float(np.linalg.norm(flat(way))) / (b - a) < 0.2 * self.metre

    def _set_off(self, s, joints):
        """The hips and feet are from now on where the walk puts them."""
        if s.away < 1.0:
            here = flat(joints[INDEX["pelvis"]])
            s.body = here + s.body if s.away <= 0.0 else here * (1 - s.away) + s.body * s.away
            s.away = 1.0
        for foot in SIDES:
            hold = getattr(s, f"hold_{foot}")
            setattr(s, f"foot_{foot}", getattr(s, f"foot_{foot}") * hold + self._foot(s, joints, foot) * (1 - hold))
            setattr(s, f"hold_{foot}", 1.0)
        self.plan = {"time": 1.0, "side": None, "amount": 0.5, "pause": 0.3, "rock": None, "size": 0.0, "pace": 0.0,
                     "feet": {foot: {"down": True, "step": None} for foot in SIDES}, "ahead": None, "steps": 0, "still": 0.0,
                     "tau": s.tau, "rate": 1.0, "fall": False, "calm": True, "walked": True, "phase": 0.0, "gathered": 0,
                     "swing": None, "step": None}
        s.mode, s.calm, s.rate, s.sink = WALK, True, 0.0, 0.0

    def _walk(self, s, time):
        """Steps towards the place it was sent to. The clock of the source motion waits."""
        plan, ahead = self.plan, np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        goal = {"place": plan["escape"]} if "escape" in plan else self._told(s, time, "go", "meet")
        meets = goal is not None and goal.get("kind") == "meet"
        wait = self._told(s, time, "wait")
        led = goal is not None and "id" in goal and hasattr(self.ground, "near")
        if led and goal.get("passing") and self._inside_something(s, goal["place"]):
            s.done = (*s.done, (goal["id"], time))      # nobody can stand there: it finds its own way
            return
        pace = float(np.linalg.norm(s.speed))
        if goal is not None and goal.get("passing"):    # only a place on its way: it goes on to the next one without a stop
            to = flat(goal["place"] - s.body)
            if float(np.linalg.norm(to)) < 0.16 * self.H or (float(np.linalg.norm(to)) < 0.35 * self.H and float(to @ ahead) < 0.0):
                s.done = (*s.done, (goal["id"], time))
                goal = self._told(s, time, "go", "meet")
                meets = goal is not None and goal.get("kind") == "meet"
        hold = next(((till, place) for begin, till, place in self.holds if begin <= s.clock < till - 0.3), None)
        if hold is not None:
            till, place = hold
            if place is None or np.linalg.norm(flat(np.asarray(place) - s.body)) < 0.12 * self.H:
                self._halt_here(plan, s, till - s.clock, None)
                return
            goal, led, meets = {"place": np.asarray(place, float)}, False, False     # out of the way first
        if goal is not None and "around" in goal and self.company:
            goal = self._other_side(s, goal)
        if led and goal is not None and "id" in goal:       # around what stands in between
            goal = self._led(s, self._beside(s, goal) if not meets else goal, ahead)
            led = self.routes[s.route[0]] is not None       # else it gropes its way along
            meets = meets and not goal.get("led")
        if wait is not None:
            s.done = (*s.done, (wait["id"], time))
            self._halt_here(plan, s, wait["pause"], wait["id"])
            return
        most = 1.3 * self.metre * min(1.5, self._pace(time, s))
        want, far, brink = 0.0, 0.0, False
        if goal is not None:
            to = flat(goal["place"] - s.body)
            far = float(np.linalg.norm(to))
            angle = math.atan2(ahead[0] * to[1] - ahead[1] * to[0], float(ahead @ to))
            if "aside" in plan:                 # steps to the side, without turning
                angle, most = 0.0, min(most, 0.75 * self.metre)
            if meets and ("square" in plan or far < 0.035 * self.H or (far < 0.12 * self.H and abs(angle) > 1.0)):
                plan["square"] = True           # it is there, and turns to the other one on the spot
                angle = math.remainder(goal["face"] - s.heading, math.tau)
                s.body = s.body + to * STEP / 0.25
                if abs(angle) > 0.05 or far > 0.012 * self.H:
                    far = 0.0
                else:
                    s.done = (*s.done, (goal["id"], time))
                    s.done += tuple((one["id"], time) for one in self.directions if one.get("after") == goal["id"])     # what it came for
                    s.speed = s.speed * 0.0
                    self._halt_here(plan, s, goal["pause"], goal["id"])
                    plan["met"] = goal.get("clear", 0.22)      # how far it steps aside before it goes on, of its height
                    return
            elif not meets and (far < 0.05 * self.H or self._long_enough(goal, far) or (
                    far < (NEAR if goal.get("pause") else 0.3) * self.H and abs(angle) > 1.2 and not goal.get("led"))):
                if "id" in goal:
                    s.done = (*s.done, (goal["id"], time))
                    if goal.get("pause"):       # what it came here for begins while it stands, as in `_steer`
                        s.done += tuple((one["id"], time) for one in self.directions if one.get("after") == goal["id"])
                self._halt_here(plan, s, max(0.05 if "aside" in plan else 0.3, goal.get("pause", 0.0)), goal.get("id"))
                return
            if (self.company or (hasattr(self.ground, "wall") and not led)) and far > 0.3 * self.H and not meets:
                waited = self.waited.get(goal.get("id"), 0)
                stairs, straight = plan.get("on") is not None and not waited, angle
                angle, free = self._around(s, s.body, ahead, pace, angle)
                if stairs:                      # no stepping aside there: first it stops behind who is in its way
                    angle, free = straight, 0.45 * self.H
                before = self._free_of_others(s, s.body, ahead, 0.45 * self.H)
                free = min(free, before) if stairs else free
                raised = stairs or (led and abs(s.level) > 0.2 * self.H)        # where it could fall off
                if raised and self._side and (before < 0.20 * self.H and abs(angle) < 0.3 or abs(angle) > 1.2):
                    self.waited[goal.get("id")] = waited + 1
                    if waited >= 4 and "id" in goal:        # there is no way past them: this is as far as it gets
                        s.done = (*s.done, (goal["id"], time))
                    self._halt_here(plan, s, 1.5, None)
                    return
                if raised and (free < 0.20 * self.H or before < 0.12 * self.H):
                    brink = True                # an open side is nothing to run into: it turns away from it first
                elif free < 0.10 * self.H and pace > 0.3 * self.metre:
                    self._bump(s, time, self._source(s)[0], ahead, pace)
                    return
            s.veer += (max(-2.4, min(2.4, angle * 3.0)) * (1.0 if "square" in plan else min(1.0, far / (0.2 * self.H))) - s.veer) * STEP / 0.12
            s.heading += (s.veer + self._wander(s) * min(1.0, pace / self.metre)) * STEP
            want = min(most * max(0.12, math.cos(min(math.pi / 2, abs(angle)))), math.sqrt(2.0 * 1.6 * self.metre * (far + (self.H if goal.get("passing") else 0.0))) * 0.8)
            want *= not brink
            self._watch(s, goal["place"] + UP * 0.6 * self.H, min(0.6, abs(angle)))
        if abs(s.veer) < 0.2 or goal is None:
            s.gaze = max(0.0, s.gaze - STEP / 0.5)
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        if led and far > 0.1 * self.H and plan.get("edge", 0.0) < 2.0:
            here, spot = self.under(s.body, s), s.body + ahead * 0.15 * self.H
            below = self.ground(float(spot[0]), float(spot[1]), here + self.REACH * self.H)
            if here - (self.track.floor if below is None else below) > 0.24 * self.H:      # an edge: it turns first
                want, pace = 0.0, pace * (1.0 - STEP / 0.08)
                plan["edge"] = plan.get("edge", 0.0) + STEP
            else:
                plan["edge"] = 0.0
        if plan.get("stairs"):
            want = min(want, plan["stairs"] * min(1.6, self._pace(time, s)))
        pace += max(-3.0 * STEP * self.metre, min(2.2 * STEP * self.metre, want - pace))
        along = plan.get("aside", ahead)
        s.speed = along * pace
        s.body = s.body + s.speed * STEP
        s.stand = min(0.94, s.stand + STEP / 0.40)
        s.swing += (-30.0 * s.arms - 11.0 * s.swing) * STEP
        s.arms += s.swing * STEP

        step = plan["step"]
        if step is None:
            # the foot that is further behind goes first
            behind = {f: float((getattr(s, f"foot_{f}") - s.body) @ along) for f in SIDES}
            foot = plan["swing"] and ("r" if plan["swing"] == "l" else "l") or min(SIDES, key=behind.get)
            plan["swing"], other = foot, "r" if foot == "l" else "l"
            step = plan["step"] = {"time": 0.0, "from": getattr(s, f"foot_{foot}").copy(), "foot": foot, "other": other,
                                   "at": getattr(s, f"foot_{other}").copy(), "point": getattr(s, f"point_{foot}"),
                                   "heel": getattr(s, f"point_{other}")}
            step["stairs"] = self._next_step(s, step, along, 0.34 * self.H) if along is ahead and far > 0.2 * self.H else None
            step["way"] = along.copy()
            step["on"], plan["on"] = plan.get("on"), step["stairs"] and step["stairs"]["floor"]     # of the foot that stands, and the next one
            # one step of the stairs for each step of the legs
            plan["stairs"] = (min(step["stairs"]["deep"] or 0.17 * self.H, 0.26 * self.H) / 0.58) if step["stairs"] and step["stairs"]["up"] else None
        whole = 0.60 - 0.10 * min(1.4, pace / (1.3 * self.metre))
        stairs = step["stairs"]
        step["time"] += STEP / whole
        x, foot, other = min(1.0, step["time"]), step["foot"], step["other"]
        ground = (step["on"] if step["on"] is not None else self.under(step["at"], s)) + self.track.ankle
        sole = 0.085 * self.H
        # the foot in the air: from the toes over the ground to the heel
        land = flat(s.body) + s.speed * whole * (1.0 - x) + along * (pace * whole * 0.5) + self._side_of(s, foot) * 0.048 * self.H
        brisk = min(1.0, pace / (1.1 * self.metre)) if along is ahead else 0.0
        w = ease(x / 0.94)
        if stairs is not None:
            along_it = float((land - flat(step["at"])) @ step["way"])
            land = land + step["way"] * (max(stairs["low"], min(stairs["high"], along_it)) - along_it)
            if stairs["up"] > 0.0:              # the knee lifts it over the edge first
                w = ease((x - 0.16) / 0.78)
        place = flat(step["from"]) * (1 - w) + land * w
        there = (stairs["floor"] if stairs is not None else self.under(land, s)) + self.track.ankle
        early = 0.45 if there > step["from"][2] + 0.03 * self.H else 0.8     # up onto a step first, and then ahead
        lifted = ease(x / early) if stairs is None or stairs["up"] >= 0.0 else ease((x - 0.40) / 0.55)      # down: past the edge first
        tall = step["from"][2] * (1 - lifted) + there * lifted
        place[2] = tall + (0.022 + 0.012 * brisk) * self.H * math.sin(math.pi * min(1.0, x / 0.94)) + sole * 0.22 * brisk * ease((x - 0.6) / 0.3)
        setattr(s, f"foot_{foot}", place)
        toes_up = -0.30 * brisk * ease((x - 0.45) / 0.4)
        setattr(s, f"point_{foot}", step["point"] * (1.0 - ease(x / 0.55)) + toes_up)
        # the foot on the ground: flat first, then the heel comes up
        flat_again = step["heel"] * (1.0 - ease(x / 0.22))
        rolled = 0.62 * brisk * ease((x - 0.50) / 0.55)
        point = flat_again + rolled
        down = flat(step["at"]) + ahead * sole * (1.0 - math.cos(rolled)) + UP * (ground + sole * (math.sin(rolled) + 0.75 * max(0.0, -flat_again)))
        lower = step["at"] * (1.0 - ease(x / 0.12)) + down * ease(x / 0.12)
        setattr(s, f"foot_{other}", lower)
        setattr(s, f"point_{other}", point)
        for side in SIDES:
            setattr(s, f"level_{side}", min(1.0, getattr(s, f"level_{side}") + STEP / 0.25))
        self._reach_down(s, 0.012 * self.H + 0.010 * self.H * brisk * math.cos(math.pi * x) ** 2)
        apart = float((s.foot_l - s.foot_r) @ ahead) / (0.36 * self.H)
        s.stride += (max(-1.2, min(1.2, apart)) - s.stride) * STEP / 0.06
        self.bank = np.cross(UP, ahead) * 0.05 * brisk + np.cross(UP, np.cross(UP, ahead)) * math.atan(pace * s.veer / self.track.gravity) * 0.6
        if x >= 1.0:
            plan["step"] = None
        ball = {side: getattr(s, f"foot_{side}") + ahead * sole - UP * self.track.ankle * 0.7 for side in SIDES}
        joints = np.zeros((len(ROLES), 3))
        for side in SIDES:
            joints[INDEX[f"foot_{side}"]], joints[INDEX[f"toe_{side}"]] = getattr(s, f"foot_{side}"), ball[side]
        joints[INDEX["pelvis"]] = s.body
        self._watch_feet(s, time, joints, np.stack([np.zeros(3)] * 3 + [ball[side] + ahead * 0.05 * self.H for side in SIDES]))

    def _other_side(self, s, goal):
        """It came for a thing, and somebody stands where it would take it from: it takes it from another side."""
        if goal["id"] not in self.beside:
            def free(place):
                return all(abs(float(now[2]) - s.level) > 0.5 * self.H or np.linalg.norm(flat(now - place)) > wide + 0.22 * self.H
                           for now, wide in ((where(s.clock), wide) for where, wide, _ in self.company))
            middle = np.array((goal["around"][0], goal["around"][1], 0.0))
            self.beside[goal["id"]] = goal["place"]
            if not free(goal["place"]):
                for turn in (60, -60, 100, -100, 140, -140, 180):
                    place = middle + yaw(math.radians(turn)) @ flat(goal["place"] - middle) + UP * goal["place"][2]
                    if free(place) and (not hasattr(self.ground, "near") or self._room(place, s)):
                        self.beside[goal["id"]] = place
                        break
        return {**goal, "place": np.asarray(self.beside[goal["id"]], float)}

    def _long_enough(self, goal, far):
        """It has walked around a place it can't get onto, with somebody right beside it: as near as it is now will do."""
        if not goal.get("pause") or "id" not in goal or goal.get("led"):
            return False
        tried = self.tried[goal["id"]] = self.tried.get(goal["id"], 0.0) + STEP
        return tried > (5.0 if far < 0.3 * self.H else 12.0)

    def _inside_something(self, s, place):
        high = self.track.floor + s.level
        found = self.ground(float(place[0]), float(place[1]), high + 0.62 * self.H)
        return (found is not None and found > high + self.STAIR * self.H) or self.there.near(
            float(place[0]), float(place[1]), high + 0.45 * self.H, 0.06 * self.H)

    def _beside(self, s, goal):
        """Somebody stands where it was sent to: it goes next to them, where there is room."""
        if goal["id"] not in self.beside and self.company and np.linalg.norm(flat(goal["place"] - s.body)) < 1.2 * self.H:
            for where, wide, _ in self.company:
                now, soon = where(s.clock), where(s.clock + 1.0)
                if (abs(float(now[2]) - s.level) > 0.5 * self.H or np.linalg.norm(now - soon) > 0.08 * self.H
                        or np.linalg.norm(flat(now - goal["place"])) > wide + 0.10 * self.H):
                    continue
                way = flat(now - s.body)
                way = way / max(1e-6, float(np.linalg.norm(way)))
                for turn in (90, -90, 45, -45, 0, 135, -135):
                    place = flat(now) + yaw(math.radians(turn)) @ way * (wide + 0.20 * self.H) + UP * goal["place"][2]
                    if self._room(place, s):
                        self.beside[goal["id"]] = place
                        return {**goal, "place": place}
        return {**goal, "place": self.beside.get(goal["id"], goal["place"])}

    def _room(self, place, s):
        """Can it stand there, with nothing beside it and no edge?"""
        high = self.track.floor + s.level
        for k in range(8):
            x, y = place[0] + 0.11 * self.H * math.cos(k * math.pi / 4), place[1] + 0.11 * self.H * math.sin(k * math.pi / 4)
            found = self.ground(float(x), float(y), high + self.REACH * self.H)
            if abs((self.track.floor if found is None else found) - high) > 0.08 * self.H:
                return False
        return not self.there.near(float(place[0]), float(place[1]), high + 0.45 * self.H, 0.11 * self.H)

    def _led(self, s, goal, ahead):
        """Where it goes now to get to a place: the next corner on the way there, or the place itself."""
        shut = self.there.leaves if isinstance(self.there, _Shut) else []
        key = goal["id"], tuple(float(v) for v in goal["place"]), tuple(leaf["from"] for leaf in shut)
        if s.route[0] != key:
            s.route = key, 0
            if key not in self.routes:
                about = self.track.floor + s.level, self.track.floor, self.H, self.STAIR * self.H
                line = animation_route.route(self.there, s.body, goal["place"], *about, high=float(goal["place"][2]))
                if line is None and not shut:   # or wherever it is there
                    line = animation_route.route(self.there, s.body, goal["place"], *about)
                self.routes[key] = line
                if line is None and shut and (line := animation_route.route(self.ground, s.body, goal["place"], *about)) is not None:
                    self.routes[key] = self._before_door(s, [tuple(s.body[:2]), *line, tuple(goal["place"][:2])], shut)
                    self.stops[key] = True      # no way but through a door that is shut: it goes up to it
        line, number = self.routes[key] or (), s.route[1]
        while number < len(line):
            to = np.array((*line[number], goal["place"][2])) - s.body
            far = float(np.linalg.norm(flat(to)))
            if far > 0.10 * self.H and not (far < 0.2 * self.H and float(flat(to) @ ahead) < 0.0):
                break
            number += 1
        s.route = key, number
        if number == len(line):
            return goal if key not in self.stops else {**goal, "place": np.array((*flat(s.body)[:2], goal["place"][2]))}
        if key in self.stops and number == len(line) - 1:
            return {**goal, "place": np.array((*line[number], goal["place"][2])), "led": True}
        return {**goal, "place": np.array((*line[number], goal["place"][2])), "passing": True, "led": True}

    def _before_door(self, s, line, shut):
        """The corners of a way up to the first shut door on it, and the place where it stands before that."""
        found = []
        for a, b in zip(line, line[1:]):
            hits = [part for leaf in shut if (part := crossed(a, b, leaf)) is not None]
            far = math.dist(a, b)
            if hits:
                part = max(0.0, min(hits) - 0.24 * self.H / max(far, 1e-6))
                return [*found, (a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)]
            found.append(b)
        return None

    def _shut(self, s, time):
        """The doors that are shut at this moment."""
        if not self.leaves:
            return self.ground
        begun = dict(s.acts)
        found = []
        for leaf in self.leaves:
            turns = sorted((when, to) for who, to in leaf["turns"] if (when := begun.get(who) if isinstance(who, str) else who) is not None
                           and when + (1.1 if abs(to) > 0.35 else 1.5) <= time)     # as soon as there is room, or none any more
            if not turns or abs(turns[-1][1]) <= 0.35:
                found.append(leaf)
        return _Shut(self.ground, found) if found else self.ground

    def _reach_down(self, s, least):
        """The hips come down as far as the legs need to reach both feet."""
        deep = least
        for foot in SIDES:
            place = getattr(s, f"foot_{foot}")
            away, up = float(np.linalg.norm(flat(place) - flat(s.body))), place[2] - self.track.floor - s.level
            leg = self.track.leg * 0.99
            deep = max(deep, self.hips - up - self.hip_joint - math.sqrt(max(0.0, leg * leg - away * away)))
        self._sink_to(s, min(deep, 0.12 * self.H), 160.0)

    def _halt_here(self, plan, s, pause, ident):
        """The last step brings the feet together."""
        plan.update(cause=ident, pause=pause, phase=0.0, gathered=0, step=None,
                    feet={foot: {"down": True, "step": None} for foot in SIDES})
        s.mode = GATHER

    CROUCH = 0.20

    def _leap(self, s, time):
        """Down a little, up in the air with the speed it has, and down again."""
        leap = s.leap = dict(s.leap)
        leap["time"] += STEP
        if leap["time"] <= self.CROUCH:
            s.sink += 5.2 * leap["high"] * math.sin(math.pi * leap["time"] / self.CROUCH) / self.CROUCH * STEP * 2.0
            return False
        if "air" not in leap:
            leap["air"] = 0.0
            s.rise, s.sink = math.sqrt(2.0 * self.track.gravity * leap["high"]), 0.0
        leap["air"] += STEP
        whole = 2.0 * math.sqrt(2.0 * leap["high"] / self.track.gravity)
        s.rate += (0.35 * self._pace(time, s) - s.rate) * STEP / 0.06
        s.rise -= self.track.gravity * STEP
        s.move = s.move + UP * (s.rise * STEP) + (leap["speed"] - self._velocity(s)) * STEP      # it keeps its speed
        x = min(1.0, leap["air"] / whole)
        s.tuck = math.sin(math.pi * x) ** 2 * min(1.0, leap["high"] / (0.24 * self.metre))
        s.arms = max(s.arms, 0.55 * math.sin(math.pi * x))
        if s.move[2] <= 0.0 and s.rise < 0.0:
            s.move, s.leap, s.tuck, s.rise = flat(s.move), None, 0.0, 0.0
            s.sink += 0.9 * math.sqrt(leap["high"] * self.metre) * 0.9
        return False

    def _come_down(self, s):
        """Whatever happens in the air ends on the ground."""
        s.leap = None
        s.tuck = max(0.0, s.tuck - STEP / 0.15)
        if s.move[2] > 0.0:
            s.rise -= self.track.gravity * STEP
            s.move = flat(s.move) + UP * max(0.0, s.move[2] + s.rise * STEP)
        else:
            s.rise = 0.0

    def _cause(self, time):
        """What the last push asks for."""
        last = [p for p in self.pushes if p["start"] <= time]
        return {"id": last[-1]["id"] if last else None, "amount": 1.0, "pause": last[-1].get("pause", 1.0) if last else 0.6,
                "fall": bool(last and last[-1].get("fall"))}

    @staticmethod
    def _relax(s, seconds):
        for key in ("stand", "gaze", "hold_l", "hold_r", "level_l", "level_r"):
            value = getattr(s, key)
            if value:
                setattr(s, key, max(0.0, value - STEP / seconds))
        s.swing += (-60.0 * s.arms - 14.0 * s.swing) * STEP
        s.arms += s.swing * STEP

    def _facing(self, turns):
        d = turns[INDEX["pelvis"]] @ self.track.forward
        return math.atan2(d[1], d[0])

    def _watch_feet(self, s, time, joints, tips):
        feet = {side: (joints[INDEX[f"foot_{side}"]], joints[INDEX[f"toe_{side}"]], tips[TIPS.index(f"toe_{side}")])
                 for side in SIDES}
        if s.up_l or s.up_r:
            feet = {side: tuple(spot + UP * getattr(s, f"up_{side}") for spot in spots) for side, spots in feet.items()}
        before, self._last_feet = self._last_feet, (len(self.states), feet)
        if before is None or before[0] != len(self.states) - 1:
            return
        for number, rock in enumerate(self.rocks):
            key = rock.get("id", number)
            if key in self.met or time < rock.get("start", 0.0):
                continue
            size = rock["size"]
            for side in SIDES:
                for old, new in zip(before[1][side], feet[side]):
                    speed = float(np.linalg.norm(flat(new - old))) / STEP
                    if rock.get("slick"):
                        on = float(np.linalg.norm(flat(new - rock["place"]))) < size * 0.5
                        moving = np.linalg.norm(self._velocity(s)) > 0.3 * self.metre
                        if on and moving and new is feet[side][1] and new[2] < self.under(new, s) + self.ball + 0.012 * self.H:
                            self.met[key] = time
                            self._lose_balance(s, time, joints, self._velocity(s) + s.speed, side, rock)
                            return
                        continue
                    if speed < 0.35 * self.metre:       # a foot that stands beside it
                        continue
                    a, b = flat(old), flat(new)
                    way = b - a
                    along = min(1.0, max(0.0, float((flat(rock["place"]) - a) @ way) / max(1e-12, float(way @ way))))
                    gap = float(np.linalg.norm(a + way * along - flat(rock["place"])))
                    high = float(min(old[2], new[2])) - rock["place"][2]
                    if gap < size * 0.5 + 0.030 * self.H and high < size * 0.62 + 0.022 * self.H:
                        self.met[key] = time
                        going = self._velocity(s)
                        kick = way / STEP if float(way @ going) > 0.0 else going
                        self.kicked[key] = time, kick * (0.45 * min(1.0, 0.07 * self.H / max(1e-9, size)))
                        self._lose_balance(s, time, joints, self._velocity(s) + s.speed, side, rock)
                        return

    def rock_at(self, ident, time):
        """How far a rock that was hit has rolled by now. It rolls less the bigger it is."""
        begin, speed = self.kicked.get(ident, (math.inf, None))
        if time <= begin:
            return np.zeros(3)
        fastest = 2.6 * self.metre
        pace = float(np.linalg.norm(speed))
        return speed * (min(1.0, fastest / max(1e-9, pace)) * (1.0 - math.exp(-3.2 * (time - begin))) / 3.2)

    def under_jump(self, ident):
        """Project the pelvis at the top of this particular leap onto the walking surface."""
        begin = dict(self.states[-1].done).get(ident)
        if begin is None:
            return None
        first = max(0, int(begin / STEP))
        peak = None
        for i in range(first, len(self.states)):
            state = self.states[i]
            if state.leap and "air" in state.leap:
                if peak is not None and state.move[2] <= self.states[peak].move[2]:
                    break
                peak = i
            elif peak is not None or i * STEP > begin + self.CROUCH + 2 * STEP:
                break
        if peak is None:
            return None
        _, pose, _, state = self.pose(peak * STEP)
        place = flat(pose.joints[INDEX["pelvis"]])
        place[2] = self.under(place, state)
        return place

    def in_the_way(self, time, size, after=0.45, slick=False):
        """A place on the ground where a foot will hit something of this size, soon after `time`. None if there is none."""
        for i in range(int((time + after) / STEP), int((time + after + 2.5) / STEP)):
            s = self.state(i * STEP)
            if self.end is not None and i * STEP >= self.end:
                return None
            if s.mode != FREE or s.tau >= self.track.duration - 0.1:
                continue
            now, ahead = self._source(s)[0], self._source(s, s.tau + 2 * STEP)[0]
            for side in SIDES:
                ball = INDEX[f"toe_{side}"]
                high = now[ball, 2] - self.track.floor
                fast = float(np.linalg.norm(flat(ahead[ball] - now[ball]))) / (2 * STEP)
                if slick:                       # where a foot comes down, not where it passes
                    spot = now[ball] + UP * getattr(s, f"up_{side}")
                    if (spot[2] < self.under(spot, s) + self.ball + 0.010 * self.H
                            and np.linalg.norm(self._velocity(s)) > 0.4 * self.metre):
                        return np.array((spot[0], spot[1], self.under(spot, s)))
                    continue
                if fast > 0.9 * self.metre and high < size * 0.45 + 0.02 * self.H:
                    spot = flat(now[ball])
                    return np.array((spot[0], spot[1], self.under(spot, s)))
        return None

    def _push(self, s, push, time):
        shove = flat(self._from_own(s, push["push"]) / self.metre if push.get("own") else push["push"]) * self.metre * push.get("amount", 1.0)
        role = push.get("role", "chest")
        high = {"head": 1.5, "neck": 1.4, "chest": 1.15, "spine_mid": 0.9}.get(role, 1.15 if "arm" in role or "hand" in role
                                                                              or "clavicle" in role else 0.35)
        s.speed += shove * (0.8 if high < 0.5 else 0.6)
        s.tilt += np.cross(UP, shove / self.metre) * 1.35 * (high - 0.2)
        if role.endswith(("_l", "_r")) and high > 0.5:
            ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
            s.spin += float(shove @ ahead) / self.metre * (-1.6 if role.endswith("_l") else 1.6)
        if push.get("fall") and s.mode == FREE:     # one that takes the character off its feet, however soft it is
            joints, _, _ = self._source(s)
            self._lose_balance(s, time, joints, self._velocity(s) + s.speed, None, self._cause(time))
            self.plan["shove"] = shove
        elif s.mode in (GATHER, THINK, RESUME, WALK) and np.linalg.norm(shove) > 0.5 * self.metre:
            joints, _, _ = self._source(s)
            moving = s.speed.copy()
            self._lose_balance(s, time, joints, moving, None, self._cause(time))

    # ............................................................ catching the fall
    def _lose_balance(self, s, time, joints, speed, side, cause):
        amount = float(cause.get("amount", 1.0))
        here = joints[INDEX["pelvis"]]
        if s.away < 1.0:
            s.body = flat(here) + s.body if s.away <= 0.0 else flat(here) * (1 - s.away) + s.body * s.away
            s.away = 1.0
        s.speed = speed.copy()
        pace = float(np.linalg.norm(speed)) / self.metre
        ahead = unit(speed, (math.cos(s.heading), math.sin(s.heading), 0.0))
        for foot in SIDES:
            if getattr(s, f"hold_{foot}") < 1.0:
                source = self._foot(s, joints, foot)
                hold = getattr(s, f"hold_{foot}")
                setattr(s, f"foot_{foot}", getattr(s, f"foot_{foot}") * hold + source * (1 - hold))
                setattr(s, f"hold_{foot}", 1.0)
        feet = {}
        for foot in SIDES:
            low = getattr(s, f"foot_{foot}")[2] - self.under(getattr(s, f"foot_{foot}"), s) < self.track.ankle + 0.055 * self.H
            feet[foot] = {"down": bool(low and foot != side), "step": None}
        self.plan = {"time": 0.0, "side": side, "amount": amount, "pause": float(cause.get("pause", 1.5)),
                     "rock": cause.get("place"), "cause": cause.get("id"), "size": float(cause.get("size", 0.0)),
                     "feet": feet, "pace": pace,
                     "ahead": ahead, "steps": 0, "still": 0.0, "tau": s.tau, "rate": s.rate,
                     "fall": bool(cause.get("fall")), "calm": bool(cause.get("calm"))}
        s.veer, s.leap, s.calm = 0.0, None, self.plan["calm"]
        if side and cause.get("slick"):         # the foot shoots ahead, and the trunk stays behind
            self.plan.update(slip=ahead * (pace * 0.9 + 1.3 * amount) * self.metre, size=0.0, pace=pace)
            self.plan["trip"] = np.cross(UP, ahead) * -min(4.6, 2.2 + 0.7 * pace) * amount / 0.10
            self.plan["shove"] = -ahead * self.metre
            s.speed *= 0.62
        elif side:                                # the foot stays behind, the rest of the body doesn't
            push = min(3.4, 1.1 + 0.62 * pace) * amount
            self.plan["trip"] = np.cross(UP, ahead) * push / 0.10
            s.speed *= 1.0 - 0.10 * min(1.0, amount)
        s.mode = CATCH

    def _support(self, plan, s):
        down = [getattr(s, f"foot_{f}") for f in SIDES if plan["feet"][f]["down"]]
        return flat(sum(down) / len(down)) if down else None

    def _under(self, plan, s, point):
        """The place nearest to `point` where the feet that stand can press on the ground."""
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0)) * 0.035 * self.H
        down = [flat(getattr(s, f"foot_{f}")) + ahead for f in SIDES if plan["feet"][f]["down"]]
        near = down[0]
        if len(down) > 1:
            axis = down[1] - down[0]
            near = near + axis * min(1.0, max(0.0, float((point - near) @ axis) / max(1e-9, float(axis @ axis))))
        way = point - near
        far = float(np.linalg.norm(way))
        return point if far <= 0.055 * self.H else near + way * (0.055 * self.H / far)

    def _catch(self, s, time):
        plan = self.plan
        plan["time"] += STEP
        t = plan["time"]
        s.rate = max(0.0, s.rate - STEP / 0.16)
        s.stand = min(0.86, s.stand + STEP / 0.55)
        if "trip" in plan and t <= 0.10:
            s.tilt += plan["trip"] * STEP
        pace = float(np.linalg.norm(s.speed)) / self.metre
        effort = min(1.0, float(np.linalg.norm(s.lean)) * 1.1 + 0.10 * min(4.0, pace)) * (0.25 if plan["calm"] else 1.0)
        s.swing += (90.0 * (effort - s.arms) - 13.0 * s.swing) * STEP
        s.arms += s.swing * STEP

        stuck = plan["side"] and t < (0.20 if "slip" in plan else 0.085)
        if stuck and "slip" in plan:
            foot = plan["side"]
            setattr(s, f"foot_{foot}", getattr(s, f"foot_{foot}") + plan["slip"] * STEP * (1.0 - t / 0.30))
        feet = plan["feet"]
        support = self._support(plan, s)
        if support is not None:                 # the feet press where that stops the body best
            falling = flat(s.body) + s.speed / self.omega
            near = self._under(plan, s, falling)
            press = self._under(plan, s, falling + (falling - near) * 0.35 + s.speed / self.omega * 0.30)
            lever = flat(s.body) - press
            reach = float(np.linalg.norm(lever))
            if reach > 0.55 * self.track.leg:
                lever *= 0.55 * self.track.leg / reach
            s.speed += self.omega ** 2 * lever * STEP
            across = self._side_of(s, "l")
            s.speed = s.speed * (1.0 - 0.8 * STEP) - across * float(s.speed @ across) * 2.0 * STEP
        s.body = s.body + s.speed * STEP

        flying = [f for f in SIDES if feet[f]["step"]]
        if not flying and not stuck:
            foot = self._next_foot(plan, s)
            if foot:
                self._start_step(plan, s, foot, pace)
        for foot in SIDES:
            self._move_foot(plan, s, foot, stuck and foot == plan["side"])
        low = 0.012 + 0.085 * min(1.0, float(np.linalg.norm(s.lean)) / 0.8) + 0.018 * min(3.0, pace)
        self._sink_to(s, max(low * self.H, self._lunge(plan, s)), 70.0)

        if plan["fall"] and t > 0.24:
            self._go_down(s)
            return
        quiet = pace < 0.22 and not any(feet[f]["step"] for f in SIDES) and support is not None
        plan["still"] = plan["still"] + STEP if quiet else 0.0
        if plan["still"] > 0.05 or t > 6.0:
            s.mode = GATHER
            plan["phase"] = 0.0
            plan["gathered"] = 0

    def _lunge(self, plan, s):
        """How deep the hips have to be for the legs to reach the feet that stand."""
        deep = 0.0
        for foot in SIDES:
            if plan["feet"][foot]["down"]:
                away = float(np.linalg.norm(flat(getattr(s, f"foot_{foot}")) - flat(s.body)))
                leg = self.track.leg * 0.985
                up = getattr(s, f"foot_{foot}")[2] - self.track.floor - s.level
                deep = max(deep, self.hips - up - self.hip_joint - math.sqrt(max(0.0, leg * leg - away * away)))
        return min(deep, 0.24 * self.H)

    def _sink_to(self, s, target, strong):
        s.sink += (strong * (target - s.drop) - 1.5 * math.sqrt(strong) * s.sink) * STEP
        s.drop += s.sink * STEP

    def _next_foot(self, plan, s):
        """A foot has to move when the body would come down outside of what the feet cover."""
        feet = plan["feet"]
        up = [f for f in SIDES if not feet[f]["down"]]
        if up:
            return plan["side"] if plan["side"] in up else up[0]
        coming = flat(s.body) + s.speed / self.omega
        if np.linalg.norm(coming - self._under(plan, s, coming)) < 0.02 * self.H:
            return None
        way = unit(s.speed, plan["ahead"])
        return min(SIDES, key=lambda f: float(flat(getattr(s, f"foot_{f}") - s.body) @ way))      # the one behind

    def _side_of(self, s, foot):
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        return np.array((-ahead[1], ahead[0], 0.0)) * (1.0 if foot == "l" else -1.0)

    def _start_step(self, plan, s, foot, pace):
        start = getattr(s, f"foot_{foot}").copy()
        length = min(0.40, max(0.21, 0.40 - 0.035 * pace)) * (0.85 + 0.15 * min(1.5, plan["amount"]))
        lift = (0.055 + 0.012 * min(4.0, pace)) * self.H
        if plan["steps"] == 0 and plan["size"]:
            lift = max(lift, plan["size"] + 0.05 * self.H)
        plan["feet"][foot] = {"down": False, "step": {"time": 0.0, "length": length, "from": start, "lift": lift, "to": None}}
        plan["steps"] += 1

    def _landing(self, plan, s, foot, left):
        """Where the foot has to come down: beyond the point the body is falling to, as far as a leg can reach."""
        there = flat(s.body) + s.speed * left
        ahead = s.speed / self.omega
        far = float(np.linalg.norm(ahead))
        longest = 0.66 * self.track.leg
        want = min(longest, far) if far > 1e-6 else 0.0
        spot = there + unit(ahead) * want
        out = self._side_of(s, foot)
        width = 0.062 * self.H
        beside = float((spot - there) @ out)
        if beside < width:                      # never across the other leg
            spot = spot + out * (width - beside)
        spot[2] = self.under(spot, s) + self.track.ankle
        return spot

    def _move_foot(self, plan, s, foot, stuck):
        entry = plan["feet"][foot]
        step = entry["step"]
        place = getattr(s, f"foot_{foot}")
        level = getattr(s, f"level_{foot}")
        if stuck:
            return
        if step is None:
            if entry["down"] and np.linalg.norm(flat(place) - flat(s.body)) > 0.80 * self.track.leg:
                entry["down"] = False           # the leg is too short to stay there
            if entry["down"]:                   # the heel comes down
                rest = self.under(place, s) + self.track.ankle
                place[2] += (rest - place[2]) * min(1.0, STEP / 0.05)
                setattr(s, f"level_{foot}", min(1.0, level + STEP / 0.10))
            else:                               # in the air: it comes along with the body, trailing a little
                place += s.speed * STEP
                trail = flat(s.body) - unit(s.speed, plan["ahead"]) * 0.34 * self.track.leg + self._side_of(s, foot) * 0.06 * self.H
                trail[2] = self.under(trail, s) + self.track.ankle + 0.30 * self.track.leg
                place += (trail - place) * min(1.0, STEP / 0.14)
            return
        step["time"] += STEP
        x = min(1.0, step["time"] / step["length"])
        if step["to"] is None or (x < 0.7 and "fixed" not in step):
            aim = self._landing(plan, s, foot, step["length"] - step["time"])
            step["to"] = aim if step["to"] is None else step["to"] + (aim - step["to"]) * 0.35
        w = ease(x)
        spot = step["from"] * (1 - w) + step["to"] * w
        spot[2] += step["lift"] * math.sin(math.pi * x) ** 0.85 if 0 < x < 1 else 0.0
        setattr(s, f"foot_{foot}", spot)
        setattr(s, f"level_{foot}", min(1.0, level + STEP / 0.16) if x > 0.35 else max(0.25, level - STEP / 0.2))
        if x >= 1.0:
            hard = min(1.0, float(np.linalg.norm(s.speed)) / (4.0 * self.metre))
            s.sink += 0.55 * hard * self.H
            s.speed *= 1.0 - 0.10 * hard
            plan["feet"][foot] = {"down": True, "step": None}

    # ............................................................ falling
    def _go_down(self, s):
        """No step helps any more: to the ground, and up again."""
        joints, tips, turns = self._source(s)
        pose = Pose(joints.copy(), tips.copy())
        self._shape(pose, s, joints, tips, turns, ())
        self.plan["down"] = Fall(self, s, pose, self.plan)
        s.rate, s.mode = 0.0, FALL
        for foot in SIDES:
            setattr(s, f"hold_{foot}", 1.0)

    def _fall(self, s, time):
        if self.plan["down"].advance(s):
            s.mode = THINK
            s.speed, s.tilt = np.zeros(3), np.zeros(3)
            self.plan.update(phase=0.0, pause=min(self.plan["pause"], 0.8) if self.plan["rock"] is not None else 0.25,
                             feet={foot: {"down": True, "step": None} for foot in SIDES})

    # ............................................................ getting over it
    def _gather(self, s, time):
        """Both feet back under the hips."""
        plan = self.plan
        plan["phase"] += STEP
        s.stand = min(1.0, s.stand + STEP / 0.4)
        s.swing += (40.0 * (0.12 - s.arms) - 11.0 * s.swing) * STEP
        s.arms += s.swing * STEP
        self._stay_up(plan, s)
        s.gaze = max(0.0, s.gaze - STEP / 0.5)
        feet = plan["feet"]
        flying = [f for f in SIDES if feet[f]["step"]]
        if not flying and plan["phase"] > 0.10:
            worst = None
            for foot in SIDES:
                away = np.linalg.norm(flat(getattr(s, f"foot_{foot}")) - self._home(plan, s, foot))
                if away > 0.055 * self.H and (worst is None or away > worst[0]):
                    worst = away, foot
            if worst and plan["gathered"] < 3:
                foot = worst[1]
                self._start_step(plan, s, foot, 0.4)
                step = feet[foot]["step"]
                home = self._home(plan, s, foot)
                step.update(to=home + UP * (self.under(home, s) + self.track.ankle), fixed=True,
                            length=0.36, lift=0.045 * self.H)
                plan["gathered"] += 1
            elif not worst or plan["gathered"] >= 3:
                s.mode = THINK
                plan["phase"] = 0.0
        for foot in SIDES:
            self._move_foot(plan, s, foot, False)
        self._sink_to(s, max(0.012 * self.H, self._lunge(plan, s)), 38.0)

    def _home(self, plan, s, foot):
        other = "r" if foot == "l" else "l"
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        middle = flat(getattr(s, f"foot_{other}")) + self._side_of(s, foot) * 0.115 * self.H if plan["gathered"] else (
            flat(s.body) + self._side_of(s, foot) * 0.0575 * self.H)
        return middle + ahead * (0.012 if foot == "l" else -0.012) * self.H

    def _stay_up(self, plan, s):
        support = self._support(plan, s)
        if support is not None:
            s.speed += (24.0 * (support - flat(s.body)) - 9.0 * s.speed) * STEP
        s.body = s.body + s.speed * STEP

    def _think(self, s, time):
        """What was that? The character looks at what it tripped over before going on."""
        plan = self.plan
        plan["phase"] += STEP
        t, pause = plan["phase"], plan["pause"]
        s.stand = min(1.0, s.stand + STEP / 0.3)
        s.swing += (30.0 * (0.0 - s.arms) - 11.0 * s.swing) * STEP
        s.arms += s.swing * STEP
        self._stay_up(plan, s)
        self._sink_to(s, 0.003 * self.H, 30.0)
        for foot in SIDES:
            self._move_foot(plan, s, foot, False)
        if plan["rock"] is not None:
            s.look = np.array(plan["rock"], float) + self.rock_at(plan["cause"], time)
            wanted = ease(t / 0.4) * ease((pause - t) / 0.4) if pause > 0.5 else 0.0
            s.gaze += (wanted - s.gaze) * min(1.0, STEP / 0.12)
        if s.bumps > 3 and t >= pause:          # there is no way on from here
            self.end = time
            return
        if t >= pause and not self.drag.any():      # as long as someone pulls, it stays where it is
            if plan.get("bumped"):              # a few steps to where the way is free, and on from there
                far = 3.5 * self.H              # room to get going again
                ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
                turn = min((k * sign for k in range(30, 181, 15) for sign in (1, -1)),
                           key=lambda k: abs(k) / 90 - 4.0 * self._clear(s, s.body, yaw(math.radians(k)) @ ahead, far) / far)
                self._set_off(s, self._source(s)[0])
                self.plan.update(tau=plan["tau"], escape=flat(s.body) + yaw(math.radians(turn)) @ ahead * 0.75 * self.H)
            elif plan.get("met") and not self._told(s, time, "go", "meet") and not self._stands(plan["tau"]):
                # the source motion walks or runs on: past the one that stands there
                ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
                self._set_off(s, self._source(s)[0])
                self.plan.update(tau=plan["tau"], escape=flat(s.body) - np.cross(UP, ahead) * plan["met"] * self.H, aside=-np.cross(UP, ahead))
            elif (told := self._told(s, time, "go", "meet")) and told["kind"] == "go" and told.get("pause") and float(
                    np.linalg.norm(flat(told["place"] - s.body))) <= NEAR * self.H:
                s.done += ((told["id"], time), *((one["id"], time) for one in self.directions if one.get("after") == told["id"]))
                plan.update(phase=0.0, pause=told["pause"], cause=told["id"])      # it stands where it wanted to: what it came for begins
            elif told and (told["kind"] == "meet" or self._stands(plan["tau"]) or (
                    told.get("pause") and float(np.linalg.norm(flat(told["place"] - s.body))) < 3.0 * self.H)):
                self._set_off(s, self._source(s)[0])
                self.plan["tau"] = plan["tau"]
            else:
                self._go_on(s)

    def _go_on(self, s):
        """Back into the source motion where one of its feet stands under the body: from there it can walk off."""
        track, best = self.track, None
        begin = self.plan["tau"]
        for i in range(int(min(1.3, max(0.0, track.duration - begin)) / STEP) + 1):
            tau = begin + i * STEP
            joints, _, _ = track.at(tau)
            for foot in SIDES:
                other = joints[INDEX[f"foot_{'r' if foot == 'l' else 'l'}"]]
                ankle = joints[INDEX[f"foot_{foot}"]]
                cost = (np.linalg.norm(flat(ankle - joints[INDEX["pelvis"]])) + 1.6 * max(0.0, ankle[2] - track.floor - track.ankle)
                        + 0.25 * np.linalg.norm(flat(ankle - other))) / self.H + 0.03 * i * STEP
                if best is None or cost < best[0]:
                    best = float(cost), tau, foot
        _, tau, foot = best
        joints, _, _ = track.at(tau)
        if self.plan.get("walked"):             # the source motion goes on the way it looks now
            s.turn += math.remainder(s.heading - s.turn - self._facing(track.at(tau)[2]), math.tau)
        joints = joints @ yaw(s.turn).T
        s.tau, s.rate, s.mode = tau, 0.0, RESUME
        s.move = flat(getattr(s, f"foot_{foot}") - joints[INDEX[f"foot_{foot}"]])
        self.plan.update(phase=0.0, stance=foot)
        level = s.level
        self._feel(s, self._source(s)[0], at_once=True)
        s.level = level

    def _resume(self, s, time):
        plan = self.plan
        plan["phase"] += STEP
        t = plan["phase"]
        pace = self._pace(time, s)
        s.rate = 0.18 + (pace - 0.18) * ease(t / 0.75)
        blend = 1.0 - ease(t / 0.55)
        s.stand, s.gaze = blend, min(s.gaze, blend)
        for foot in SIDES:
            held = 1.0 - ease(t / (0.30 if foot != plan["stance"] else 0.42))
            setattr(s, f"hold_{foot}", held)
            setattr(s, f"level_{foot}", held)
        s.away = blend
        if blend <= 0.0:
            s.body = np.zeros(3)
        s.speed *= 0.9
        s.swing += (-30.0 * s.arms - 11.0 * s.swing) * STEP
        s.arms += s.swing * STEP
        self._sink_to(s, 0.0, 40.0)
        if t >= 0.75:
            s.away = s.stand = 0.0
            s.body, s.speed = np.zeros(3), np.zeros(3)
            s.rate, s.mode = pace, FREE
            self.plan = None

    # ------------------------------------------------------------ the pose of a moment
    def _standing(self):
        """A relaxed standing pose, as turns away from the rest pose with the character facing its own front."""
        rest, ahead = self.track.rest, self.track.forward
        left = np.cross(UP, ahead)
        pose = {}
        for side, sign in (("l", 1.0), ("r", -1.0)):
            shoulder, elbow, hand = (rest[INDEX[f"{part}_{side}"]] for part in ("upper_arm", "forearm", "hand"))
            upper = between(elbow - shoulder, -UP + left * sign * 0.20 - ahead * 0.02)
            pose[f"upper_arm_{side}"] = upper
            fore = between(upper @ (hand - elbow), -UP + left * sign * 0.10 + ahead * 0.24)
            pose[f"forearm_{side}"] = fore @ upper
            pose[f"hand_{side}"] = fore @ upper
        hips = rest[INDEX["pelvis"], 2] - (rest[INDEX["foot_l"], 2] + rest[INDEX["foot_r"], 2]) / 2.0
        self.hips = float(hips + self.track.ankle)
        self.hip_joint = float(rest[INDEX["pelvis"], 2] - (rest[INDEX["thigh_l"], 2] + rest[INDEX["thigh_r"], 2]) / 2.0)
        return pose

    def _directed_gaze(self, state, time):
        """Layer deliberate looks over automatic attention, even while stopping or regaining balance."""
        if not self.looks or state.mode == FALL:
            return state
        result = state
        for cue in self.looks:
            elapsed = time - cue["start"]
            if elapsed <= 0.0 or elapsed >= cue["pause"] or "place" not in cue:
                continue
            if result is state:
                result = state.copy()
            ramp = min(0.3, cue["pause"] / 2)
            weight = ease(min(elapsed, cue["pause"] - elapsed) / ramp)
            # Blend weighted targets so starting a glance with no existing
            # focus doesn't briefly point the head at the scene origin.
            old = result.gaze * (1.0 - weight)
            result.gaze = old + weight
            result.look = (result.look * old + cue["place"] * weight) / result.gaze
        return result

    def pose(self, time, pulls=(), pins=None, acts=(), look=None, hands=None):
        """(place in the source in seconds, Pose, turn and move of the source). `pulls`: (role, offset) in world units.
        `acts`: what trunk and head do besides, like the gestures; `look`: (place, how much);
        `hands`: side -> (place, where the fingers point, where the back of the hand looks, where the elbow goes, how much)."""
        s = self._directed_gaze(self.state(time), time)
        if look is not None and s.mode != FALL:
            s, (place, weight) = s.copy(), look
            old = s.gaze * (1.0 - weight)
            s.look, s.gaze = (s.look * old + place * weight) / max(1e-9, old + weight), old + weight
        self._besides = acts
        inside, angle, _ = self.track.clock(s.tau)
        joints, tips, turns = self._source(s)
        pose = Pose(joints.copy(), tips.copy())
        quiet = s.mode == FREE and self._calm(s) and not np.any(np.abs(s.tilt) > 0.02) and s.tuck == 0.0 and s.arms < 1e-3 and s.level == s.up_l == s.up_r == 0.0 and s.hold_l + s.hold_r == 0 and not s.style.any() and not self._acting(s) and look is None
        if s.went.any():
            pulls = [(role, offset if role.startswith(("foot", "toe", "shin", "thigh")) else offset - s.went) for role, offset in pulls]
        if self.physics and (pulls or s.hang > 0.0):
            # what a hand holds up now lifts the whole body, also while the animation is stopped
            held = [float(offset[2]) - self.LIFT[role[:-2] if role[-2:] in ("_l", "_r") else role] * self.H
                    for role, offset in pulls if (role[:-2] if role[-2:] in ("_l", "_r") else role) in self.SLACK]
            hang = max([s.hang, *held])
            if hang > 0.0:
                if hang != s.hang:
                    s = s.copy()
                    s.hang = hang
                pulls = [(role, offset if role.startswith(("foot", "toe", "shin", "thigh")) else offset - UP * min(hang, max(0.0, float(offset[2])))) for role, offset in pulls]
        if not quiet or pulls or pins or hands or s.hang > 0.0:
            self._shape(pose, s, joints, tips, turns, pulls, pins, hands)
        if self.track.eased(s.tau) > 1e-4:      # a round begins: the rig has the first moment, the pose still eases into it
            rig = self._source(s, raw=True)[2]
            for role in ROLES:
                pose.turns[role] = pose.turns[role] @ turns[INDEX[role]] @ rig[INDEX[role]].T
            pose.changed = True
        return inside, pose, angle + s.turn, s

    def _shape(self, pose, s, joints, tips, turns, pulls, pins=None, hands=None):
        pose.changed = True
        G = pose.turns
        face = yaw(s.heading - math.atan2(self.track.forward[1], self.track.forward[0]))
        stand = s.stand
        body = INDEX["pelvis"]
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        left = np.cross(UP, ahead)
        lean, angle = s.lean, float(np.linalg.norm(s.lean))
        look, nod = self._gaze(s, joints, face) if s.gaze > 1e-4 else (0.0, 0.0)
        acting = self._acting(s)
        style = s.style * (1.0 - s.lie) if s.style.any() or acting else None
        droop = s.nod
        steps, over = dict.fromkeys(SIDES, np.zeros(3)), 0.0
        if style is not None:
            feel = dict(zip(STYLE, style.tolist()), back=0.0, settle=0.0, upright=0.0)
            shake, aims = 0.0, []
            for weight, act, left_handed in acting:
                for name in ("bow", "nod", "drop", "back", "settle", "upright"):
                    feel[name] += act.get(name, 0.0) * weight
                shake += act.get("shake", 0.0) * weight
                for side, goal in act.get("aim", {}).items():
                    aims.append(({"l": "r", "r": "l"}[side] if left_handed else side, goal, weight))
                for side, way in act.get("step", {}).items():
                    steps[side] = steps[side] + weight * self.H * (ahead * way[0] + left * way[1] * (1.0 if side == "l" else -1.0) + UP * way[2])
                over += act.get("shift", 0.0) * weight
            bow, tip, look_ = self._carriage(s, feel)
            lean = lean + left * bow + ahead * tip
            droop = droop + feel["nod"] + 0.35 * bow * 0.4
            look += look_ * (1.0 - min(1.0, s.gaze)) + shake

        settle, upright = (feel["settle"], feel["upright"]) if style is not None else (0.0, 0.0)
        shares = {"pelvis": (0.34 + 0.76 * settle - 0.30 * upright, 0.10), "spine_low": (0.54 + 0.46 * settle, 0.22), "spine_mid": (0.76, 0.36), "chest": (1.0, 0.52),
                  "neck": (0.66, 0.76), "head": (0.40, 1.0)}
        for role, (bend, turned) in shares.items():
            i = INDEX[role]
            base = part_way(face @ turns[i].T, stand)
            bend += (1.0 - bend) * s.lie
            extra = rotation(lean * bend) @ yaw(s.twist * bend)
            if look or nod:
                side = np.cross(UP, yaw(look * turned) @ ahead)
                extra = rotation(side * nod * (turned - 0.35) / 0.65 if turned > 0.35 else np.zeros(3)) @ yaw(look * turned) @ extra
            if droop and role in ("neck", "head"):
                extra = rotation(left * (droop * (0.5 if role == "neck" else 1.0))) @ extra
            G[role] = extra @ base
        for side, sign in (("l", 1.0), ("r", -1.0)):
            G[f"clavicle_{side}"] = G["chest"] @ part_way(self._local(turns, "chest", f"clavicle_{side}", face), stand)
            for role in ("upper_arm", "forearm", "hand"):
                name = f"{role}_{side}"
                wanted = rotation(lean * (0.55 + 0.45 * s.lie)) @ face @ self._stand[name] @ turns[INDEX[name]].T
                carried = G["chest"]
                G[name] = part_way(wanted @ carried.T, stand) @ carried
        if abs(s.stride) > 1e-3:
            for side, sign in (("l", 1.0), ("r", -1.0)):
                back = sign * s.stride
                swing = rotation(left * back * (0.42 if back > 0 else 0.34))
                bend = rotation(left * min(0.0, back) * 0.30 - left * 0.12 * abs(s.stride))
                G[f"upper_arm_{side}"] = swing @ G[f"upper_arm_{side}"]
                for role in ("forearm", "hand"):
                    G[f"{role}_{side}"] = bend @ swing @ G[f"{role}_{side}"]
        if style is not None:
            self._carry_arms(G, joints, feel, ahead, left, bow, 1.0 - min(1.0, max(0.0, s.arms)))
            for side, (upper, lower), weight in aims:
                self._aim(G, joints, side, ahead, left, upper, lower, weight * (1.0 - min(1.0, max(0.0, s.arms))))
        if s.arms > 1e-3:
            self._throw_arms(G, joints, s, ahead, left, angle)
        if s.hang > 0.0 and s.mode == FREE:     # held up in the air: the arms that nobody holds hang down
            loose = ease(s.hang / (0.07 * self.H)) * (1.0 - min(1.0, max(0.0, s.arms)))
            held = {role[-1] for role, _ in pulls if role[:-2] in ("clavicle", "upper_arm", "forearm", "hand")}
            sway = 0.06 * math.sin(2.1 * s.clock)
            for side in SIDES:
                if side not in held:
                    self._aim(G, joints, side, ahead, left, (0.06 + sway, 0.16, -1.0), (0.14 + sway, 0.06, -1.0), loose)

        place = joints[body] + s.body
        if s.away > 0:
            high = joints[body, 2] * (1 - stand) + (self.track.floor + self.hips) * stand
            away = np.array((s.body[0], s.body[1], high))
            place = away if s.away >= 1.0 else joints[body] * (1 - s.away) + away * s.away
        place = place + UP * (s.level - s.drop + s.hang)
        if style is not None:                   # the hips stay under a trunk that leans
            place = place - UP * (feel["drop"] * self.H) - (ahead * bow - left * tip) * 0.07 * self.H - ahead * (feel["back"] * self.H) + left * (over * self.H)
        pose.joints[body] = place

        feet = {}
        for side in SIDES:
            hold = getattr(s, f"hold_{side}")
            foot = INDEX[f"foot_{side}"]
            feet[side] = self._foot(s, joints, side) * (1 - hold) + getattr(s, f"foot_{side}") * hold
            if s.tuck:
                feet[side] = feet[side] + UP * (0.10 * self.H * s.tuck * (1 - hold))
            if style is not None and feel["lift"]:
                off = max(0.0, joints[INDEX[f"toe_{side}"], 2] - self.track.floor - self.ball - 0.01 * self.H)
                feet[side] = feet[side] + UP * (min(0.07 * self.H, off * feel["lift"]) * (1 - hold))
            feet[side] = feet[side] + steps[side]
            if s.hang > 0.0:                    # in the air the legs hang down from the hips
                loose = ease(s.hang / (0.07 * self.H))
                swing = 0.03 * self.H * math.sin(2.4 * s.clock + (0.0 if side == "l" else 1.3))
                under = (flat(place) + left * ((0.05 if side == "l" else -0.05) * self.H) + ahead * (0.03 * self.H + swing)
                         + UP * (place[2] - (self.hips - self.track.ankle) * 0.97))
                feet[side] = (feet[side] + UP * s.hang) * (1.0 - loose) + under * loose
            level = getattr(s, f"level_{side}") * (hold if s.away < 1.0 else 1.0)
            G[f"foot_{side}"] = part_way(face @ turns[foot].T, level)
            G[f"toe_{side}"] = part_way(face @ turns[INDEX[f"toe_{side}"]].T, level)
            if point := getattr(s, f"point_{side}"):
                G[f"foot_{side}"] = rotation(left * point) @ G[f"foot_{side}"]
                bent = point * ease((point - 1.0) / 1.2) if point > 0 else point     # toes that stand on the ground stay flat
                G[f"toe_{side}"] = rotation(left * bent) @ G[f"toe_{side}"]
            if self.ground is not None and s.lie < 0.02:
                self._tilt(G, s, joints, side, feet[side])
        self._place(pose, joints, tips)
        for side, sign in (("l", 1.0), ("r", -1.0)):
            if getattr(s, f"grip_{side}") > 1e-3:
                self._lean_on(pose, joints, tips, turns, s, side, ahead, left * sign)
        if pulls or pins:
            self._pull(pose, joints, tips, feet, pulls, pins)
        for side, hand in (hands or {}).items():
            self._give_hand(pose, joints, tips, turns, side, hand, left if side == "l" else -left)
        self._legs(pose, joints, tips, feet, ahead, s.stand, self.track.floor + s.level + 0.030 * self.H if s.lie > 0.02 else None)

    def _acting(self, s):
        """[(how much, what, with the left arm)] for the gestures of this moment."""
        found, begun = list(self._besides), dict(s.acts)
        for one in self.directions:
            if one["kind"] != "gesture" or one["id"] not in begun:
                continue
            t, long = s.clock - begun[one["id"]], max(0.3, one["pause"])
            if 0.0 < t < long:
                name = one["gesture"]
                come = min(COME.get(name, 0.35), long / 3)
                weight = ease(t / come) * ease((long - t) / come) * (1.0 - s.lie) * min(1.0, one.get("amount", 1.0))
                if one["gesture"] in STANDING:
                    weight *= s.stand
                act = GESTURES[name](t)
                if "reach" in one:              # the thing is on a table: it bends down less far for it, or not at all
                    act.update(drop=act.get("drop", 0.0) * one["reach"], bow=act.get("bow", 0.0) * one["reach"])
                if one.get("low"):              # the thing lies on the ground, not on a table
                    deep = ease(t / 0.9) * ease((2.1 - t) / 0.8)
                    act.update(drop=max(act.get("drop", 0.0), 0.31 * deep), bow=max(act.get("bow", 0.0), 0.95 * deep))
                if name.startswith("sit"):
                    act.update(self._seat(s, name == "sit"))
                    act["bow"] += act["rise"] * 6.75 * (1.0 - weight) ** 2     # most at a third of the way
                    act["upright"] = min(1.0, 4.0 * (1.0 - weight))
                    act["back"] *= 1.0 + 1.3 * (1.0 - weight)       # first back and then down
                    act["settle"] = act.get("settle", 0.0) * ease((weight - 0.35) / 0.35) / max(1e-6, weight)
                found.append((weight, act, one.get("side") == "l"))
        return found

    def _seat(self, s, chair):
        """How far down and back the hips go to sit: on the thing of the scene that is behind the character, else on a
        chair that is only thought of, or on the ground."""
        high = 0.27 * self.H if chair else 0.0
        if chair and self.ground is not None:
            ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
            here, floor = flat(s.body) - ahead * 0.23 * self.H, self.track.floor + s.level
            behind = self.ground(float(here[0]), float(here[1]), floor + 0.40 * self.H)
            behind = (floor if behind is None else behind) - floor
            if 0.12 * self.H < behind < 0.40 * self.H:
                high = behind
        return {"drop": (self.hips - high) / self.H - self.track.sits, "back": 0.23 if chair else 0.43}

    @staticmethod
    def _aim(G, joints, side, ahead, left, upper, lower, amount):
        """Points upper arm and forearm in directions given as ahead, out and up."""
        sign = 1.0 if side == "l" else -1.0
        a, b, c = (joints[INDEX[f"{part}_{side}"]] for part in ("upper_arm", "forearm", "hand"))
        names = [f"{part}_{side}" for part in ("upper_arm", "forearm", "hand")]
        for k, goal, bone in ((0, upper, b - a), (1, lower, c - b)):
            goal = ahead * goal[0] + left * sign * goal[1] + UP * goal[2]
            turn = part_way(between(G[names[k]] @ bone, goal), amount)
            for name in names[k:]:
                G[name] = turn @ G[name]

    def _carriage(self, s, feel):
        """(bend ahead, bend to the side, turn of the head) that the mood gives the trunk at this moment."""
        t = s.clock
        bow = feel["bow"] + feel["breath"] * math.sin(3.3 * t) + feel["shiver"] * math.sin(57.0 * t)
        tip = feel["sway"] * (math.sin(2.3 * t) + 0.4 * math.sin(3.7 * t + 1.0)) + 0.6 * feel["shiver"] * math.sin(49.0 * t + 1.0)
        bad = feel["limp_l"] - feel["limp_r"]
        if bad:                                 # over the bad leg while it carries the body, so that it carries less
            tip -= 0.23 * abs(bad) * s.favour if bad * s.favour > 0 else 0.05 * abs(bad) * s.favour
            bow += 0.12 * max(0.0, bad * s.favour)
        look = feel["glance"] * math.tanh(3.0 * math.sin(1.9 * t)) * (0.75 + 0.25 * math.sin(0.83 * t)) if feel["glance"] else 0.0
        return bow, tip, look

    @staticmethod
    def _carry_arms(G, joints, feel, ahead, left, bow, free):
        """The arms hang from a trunk that is bent, swing more or less, or go where the mood wants them."""
        for side in SIDES:
            a, b = (joints[INDEX[f"{part}_{side}"]] for part in ("upper_arm", "forearm"))
            names = [f"{part}_{side}" for part in ("upper_arm", "forearm", "hand")]
            turn = rotation(left * -bow * 0.75 * free)
            if feel["swing"]:
                turn = rotation(turn_of(between(-UP, turn @ G[names[0]] @ (b - a))) * feel["swing"] * free) @ turn
            for name in names:
                G[name] = turn @ G[name]
            if feel["arms"] > 1e-3:
                Doll._aim(G, joints, side, ahead, left, [feel[f"up_{way}"] for way in ("ahead", "out", "up")],
                          [feel[f"low_{way}"] for way in ("ahead", "out", "up")], min(1.0, feel["arms"]) * free)

    def _tilt(self, G, s, joints, side, place):
        """The sole lies on a slope. On a step, where the ground has an edge, it stays level."""
        ankle, toe = joints[INDEX[f"foot_{side}"]], joints[INDEX[f"toe_{side}"]]
        way = flat(G[f"foot_{side}"] @ (toe - ankle))
        long = float(np.linalg.norm(way))
        if long < 0.02 * self.H:
            return
        heel, middle, ball = (self.under(place + way * along, s) for along in (0.0, 0.5, 1.0))
        rise = (ball - heel) / long
        if abs(rise) < 0.02 or abs(rise) > 0.8 or abs((heel + ball) / 2 - middle) > 0.006 * self.H:
            return
        near = 1.0 - ease((place[2] - heel - self.track.ankle) / (0.07 * self.H))
        lift = rotation(np.cross(UP, way / long) * -math.atan(rise) * near)
        for part in ("foot", "toe"):
            G[f"{part}_{side}"] = lift @ G[f"{part}_{side}"]

    @staticmethod
    def _bend_arm(pose, joints, side, goal, hint, out):
        """Turns upper arm and forearm so that the wrist gets to `goal`, with the elbow towards `hint`."""
        shoulder, elbow, wrist = (INDEX[f"{part}_{side}"] for part in ("upper_arm", "forearm", "hand"))
        start = pose.joints[shoulder]
        a = float(np.linalg.norm(joints[elbow] - joints[shoulder]))
        b = float(np.linalg.norm(joints[wrist] - joints[elbow]))
        way = goal - start
        length = min((a + b) * 0.998, max(abs(a - b) * 1.02, float(np.linalg.norm(way))))
        way = unit(way, -UP)
        across = unit(hint - way * float(hint @ way), out)
        along = (a * a - b * b + length * length) / (2.0 * length)
        middle = start + way * along + across * math.sqrt(max(0.0, a * a - along * along))
        end = start + way * length
        upper, fore = pose.turns[f"upper_arm_{side}"], pose.turns[f"forearm_{side}"]
        first = between(pose.joints[elbow] - start, middle - start)
        pose.turns[f"upper_arm_{side}"] = first @ upper
        old = first @ (pose.joints[wrist] - pose.joints[elbow])
        second = between(old, end - middle) @ first
        pose.turns[f"forearm_{side}"] = second @ fore
        return middle, end, second

    def _give_hand(self, pose, joints, tips, turns, side, hand, out):
        """A hand goes to a place in the air or on somebody, turned as it has to be there. The trunk stays as it is."""
        place, along, back, hint, amount = hand
        elbow, wrist, k = INDEX[f"forearm_{side}"], INDEX[f"hand_{side}"], TIPS.index(f"hand_{side}")
        rest = self.track.rest_tips[k] - self.track.rest[wrist]
        wanted = frame(along, back) @ frame(rest, UP).T @ turns[wrist].T      # at rest the palm looks down
        goal = place - wanted @ (tips[k] - joints[wrist])
        goal = pose.joints[wrist] * (1 - amount) + goal * amount
        hint = unit(pose.joints[elbow] - pose.joints[INDEX[f"upper_arm_{side}"]]) * (1 - amount) + unit(hint) * amount
        middle, end, second = self._bend_arm(pose, joints, side, goal, hint, out)
        carried = second @ pose.turns[f"hand_{side}"]
        pose.turns[f"hand_{side}"] = part_way(wanted @ carried.T, amount) @ carried
        pose.joints[elbow], pose.joints[wrist] = middle, end
        pose.tips[k] = end + pose.turns[f"hand_{side}"] @ (tips[k] - joints[wrist])

    def _lean_on(self, pose, joints, tips, turns, s, side, ahead, out):
        """An arm that presses on the ground, with the palm down."""
        shoulder, elbow, wrist = (INDEX[f"{part}_{side}"] for part in ("upper_arm", "forearm", "hand"))
        amount = getattr(s, f"grip_{side}")
        start = pose.joints[shoulder]
        goal = pose.joints[wrist] * (1 - amount) + getattr(s, f"hand_{side}") * amount
        hint = unit(pose.joints[elbow] - start) * (1 - amount) + unit(out * 0.75 - ahead * 0.65 + UP * 0.15) * amount
        middle, end, second = self._bend_arm(pose, joints, side, goal, hint, out)
        k = TIPS.index(f"hand_{side}")
        rest = self.track.rest_tips[k] - self.track.rest[wrist]
        flat_hand = frame(ahead + out * 0.35, UP) @ frame(rest, UP).T @ turns[wrist].T     # the palm looks down at rest
        near = 1.0 - ease((end[2] - self.track.floor - s.level) / (0.09 * self.H) - 0.4)
        carried = second @ pose.turns[f"hand_{side}"]
        pose.turns[f"hand_{side}"] = part_way(flat_hand @ carried.T, amount * near) @ carried
        pose.joints[elbow], pose.joints[wrist] = middle, end
        pose.tips[k] = end + pose.turns[f"hand_{side}"] @ (tips[k] - joints[wrist])

    def _local(self, turns, parent, child, face):
        """What brings the source's child back to how it hangs on its parent at rest."""
        a, b = turns[INDEX[parent]], turns[INDEX[child]]
        return a @ b.T

    def _gaze(self, s, joints, face):
        head = joints[INDEX["head"]] * 0 + (
            flat(joints[INDEX["pelvis"]]) * (1 - s.away) + flat(s.body) * (s.away if s.away > 0 else 1.0)
            + UP * (self.track.floor + s.level + 0.92 * self.H))
        way = s.look - head
        ahead = np.array((math.cos(s.heading), math.sin(s.heading), 0.0))
        side = math.atan2(float(np.cross(ahead, flat(way))[2]), float(ahead @ flat(way)))
        behind = ease((math.pi - abs(side)) / 0.9)      # straight behind, neither side is nearer
        side = max(-1.75, min(1.75, side)) * behind
        down = math.atan2(-way[2], max(1e-6, float(np.linalg.norm(flat(way)))))
        return side * s.gaze, min(0.75, down * 0.7) * s.gaze

    def _throw_arms(self, G, joints, s, ahead, left, angle):
        way = s.fling / math.sqrt(float(s.fling @ s.fling) + 0.09)     # goes through nothing when it changes sides
        for side, sign in (("l", 1.0), ("r", -1.0)):
            a, b, c = (joints[INDEX[f"{part}_{side}"]] for part in ("upper_arm", "forearm", "hand"))
            upper, fore = G[f"upper_arm_{side}"], G[f"forearm_{side}"]
            higher = 0.10 if side == "l" else -0.12         # never both arms the same
            goal = way * 0.62 + left * sign * 0.72 + UP * (-0.10 + higher)
            amount = max(0.0, min(1.0, s.arms))
            swing = part_way(between(upper @ (b - a), goal), amount * 0.85)
            G[f"upper_arm_{side}"] = swing @ upper
            goal = way * 0.85 + left * sign * 0.30 + UP * (0.16 + higher)
            bend = part_way(between(swing @ fore @ (c - b), goal), amount * 0.75)
            G[f"forearm_{side}"] = bend @ swing @ fore
            G[f"hand_{side}"] = bend @ swing @ G[f"hand_{side}"]

    @staticmethod
    def _place(pose, joints, tips, roles=ROLES):
        for role in roles:
            parent = PARENTS[role]
            if parent:
                i, j = INDEX[role], INDEX[parent]
                pose.joints[i] = pose.joints[j] + pose.turns[parent] @ (joints[i] - joints[j])
        for k, role in enumerate(TIPS):
            i = INDEX[role]
            pose.tips[k] = pose.joints[i] + pose.turns[role] @ (tips[k] - joints[i])

    # ............................................................ a hand that pulls at the doll
    WILLING = {"spine_low": 0.30, "spine_mid": 0.34, "chest": 0.34, "neck": 0.55, "head": 0.8, "clavicle": 0.30,
               "upper_arm": 1.0, "forearm": 1.0, "hand": 0.0, "pelvis": 0.10}

    def _pull(self, pose, joints, tips, feet, pulls, pins=None):
        """The part that is held goes where the hand goes, and the rest of the body comes along as little as it must."""
        goals = []
        for role, offset in pulls:
            offset = np.asarray(offset, float)
            if role.startswith(("foot_", "toe_")):
                feet[role[-1]] = feet[role[-1]] + offset
            elif role.startswith("shin_"):          # a knee: the foot comes along half as far
                feet[role[-1]] = feet[role[-1]] + offset * 0.5
                goals.append(("pelvis", pose.joints[INDEX["pelvis"]] + offset * 0.18))
            elif role.startswith("thigh_"):
                goals.append(("pelvis", pose.joints[INDEX["pelvis"]] + offset))
            elif role in INDEX:
                goals.append((role, self._point(pose, role) + offset))
        for role, (place, strength) in (pins or {}).items():
            side = role[-1]
            shoulder, elbow, wrist = (pose.joints[INDEX[f"{joint}_{side}"]] for joint in ("upper_arm", "forearm", "hand"))
            hand = pose.tips[TIPS.index(role)]
            reach = np.linalg.norm(elbow - shoulder) + np.linalg.norm(wrist - elbow) + np.linalg.norm(hand - wrist)
            # Fade out beyond arm's reach. A passing rail must not drag the whole runner back to it.
            spare = reach - np.linalg.norm(place - shoulder)
            weight = min(1.0, strength) * ease(1.0 + spare / (0.10 * self.H))
            if weight > 1e-5:
                goals.append((role + ":tip", hand + (place - hand) * weight))
        chains = [(role, goal, self._chain(role.removesuffix(":tip"))) for role, goal in goals]
        used = sorted({r for _, _, chain in chains for r in chain}, key=INDEX.get)
        if not chains:
            return
        columns = {role: 3 + 3 * n for n, role in enumerate(used)}
        weights = np.empty(3 + 3 * len(used))
        only_hips = all(role == "pelvis" for role, _, _ in chains)
        weights[:3] = 1.0 if only_hips else (0.012, 0.012, 0.012)
        for role, at in columns.items():
            weights[at:at + 3] = self.WILLING.get(role[:-2] if role[-2:] in ("_l", "_r") else role, 0.3) ** 2
        for _ in range(9):
            rows, miss = [], []
            for role, goal, chain in chains:
                at = self._point(pose, role)
                J = np.zeros((3, len(weights)))
                J[:, :3] = np.eye(3)
                for link in chain:
                    x, y, z = (at - pose.joints[INDEX[link]]) / self.H
                    J[:, columns[link]:columns[link] + 3] = ((0, z, -y), (-z, 0, x), (y, -x, 0))
                rows.append(J)
                miss.append((goal - at) / self.H)
            J, e = np.concatenate(rows), np.concatenate(miss)
            if float(np.abs(e).max()) < 4e-4:
                break
            size = float(np.linalg.norm(e))
            if size > 0.12:
                e = e * 0.12 / size
            WJ = weights[:, None] * J.T
            step = WJ @ np.linalg.solve(J @ WJ + 4e-4 * np.eye(len(e)), e)
            self._apply(pose, joints, tips, step, columns)
        # the hips cannot leave the feet further behind than the legs are long
        for side in SIDES:
            hip = pose.joints[INDEX[f"thigh_{side}"]]
            way = feet[side] - hip
            length = float(np.linalg.norm(way))
            longest = self.track.leg * 0.995
            if length > longest:
                feet[side] = hip + way * (longest / length)

    @staticmethod
    def _chain(role):
        """The links that move `role`: not itself, except for the head and hands, whose far end is held."""
        chain, link = [], role if role in ("head",) else PARENTS[role]
        while link:
            chain.append(link)
            link = PARENTS[link]
        return chain

    @staticmethod
    def _point(pose, role):
        if role.endswith(":tip"):
            return pose.tips[TIPS.index(role[:-4])]
        return pose.tips[TIPS.index(role)] if role == "head" else pose.joints[INDEX[role]]

    def _apply(self, pose, joints, tips, step, columns):
        move = step[:3] * self.H
        pose.joints[INDEX["pelvis"]] = pose.joints[INDEX["pelvis"]] + move
        turned = {}
        for role in ROLES:
            if role.startswith(("thigh", "shin", "foot", "toe")):
                continue
            above = turned.get(PARENTS[role])
            total = above if above is not None else None
            if role in columns:
                turn = step[columns[role]:columns[role] + 3]
                length = float(np.linalg.norm(turn))
                if length > 0.35:
                    turn = turn * 0.35 / length
                own = rotation(turn)
                total = own @ total if total is not None else own
            if total is not None:
                turned[role] = total
                pose.turns[role] = total @ pose.turns[role]
        self._place(pose, joints, tips)

    # ............................................................ legs
    def _legs(self, pose, joints, tips, feet, ahead, stand, lowest=None):
        for side in SIDES:
            hip, knee, ankle = (INDEX[f"{part}_{side}"] for part in ("thigh", "shin", "foot"))
            G = pose.turns["pelvis"]
            start = pose.joints[hip]
            first = joints[knee] - joints[hip]
            second = joints[ankle] - joints[knee]
            a, b = float(np.linalg.norm(first)), float(np.linalg.norm(second))
            way = feet[side] - start
            length = min(a + b - 1e-4 * self.H, max(abs(a - b) + 1e-4 * self.H, float(np.linalg.norm(way))))
            way = unit(way, -UP)
            # the axis the knee bends around: the source's, and straight across the body when it is hardly bent there
            source_way = unit(joints[ankle] - joints[hip], -UP)
            bent = first - source_way * float(first @ source_way)
            sure = min(1.0, float(np.linalg.norm(bent)) / (0.07 * self.H))
            front = unit(flat(joints[INDEX[f"toe_{side}"]] - joints[ankle]), ahead)
            source_axis = unit(np.cross(source_way, unit(bent))) * sure + np.cross(front, UP) * (1.0 - sure)
            source_axis = unit(source_axis, np.cross(front, UP))
            axis = G @ source_axis
            if stand > 0.0:
                axis = axis * (1.0 - stand) + np.cross(unit(ahead + self._out(side, ahead) * 0.12), UP) * stand
            along = (a * a - b * b + length * length) / (2.0 * length)
            height = math.sqrt(max(0.0, a * a - along * along))
            axis = unit(axis - way * float(axis @ way), np.cross(ahead, UP))
            across = np.cross(axis, way)
            if lowest is not None:              # a knee that would go into the ground turns outwards
                steep = UP - way * way[2]
                rise = float(np.linalg.norm(steep)) * height
                here = start[2] + way[2] * along
                if rise > 1e-6 and here + across[2] * height < lowest:
                    steep = unit(steep)
                    aside = unit(np.cross(way, steep))
                    aside = aside if aside @ self._out(side, ahead) > 0 else -aside
                    part = max(-1.0, min(1.0, (lowest - here) / rise))
                    across = steep * part + aside * math.sqrt(1.0 - part * part)
                    axis = np.cross(way, across)
            middle = start + way * along + across * height
            end = start + way * length
            pose.turns[f"thigh_{side}"] = frame(middle - start, axis) @ frame(first, source_axis).T
            pose.turns[f"shin_{side}"] = frame(end - middle, axis) @ frame(second, source_axis).T
            pose.joints[knee], pose.joints[ankle] = middle, end
            toe = INDEX[f"toe_{side}"]
            pose.joints[toe] = end + pose.turns[f"foot_{side}"] @ (joints[toe] - joints[ankle])
            k = TIPS.index(f"toe_{side}")
            pose.tips[k] = pose.joints[toe] + pose.turns[f"toe_{side}"] @ (tips[k] - joints[toe])

    @staticmethod
    def _out(side, ahead):
        return np.array((-ahead[1], ahead[0], 0.0)) * (1.0 if side == "l" else -1.0)


def shake_off(value, elapsed):
    """What is left of a pull after it was let go: the body swings back past its place once and settles."""
    if elapsed <= 0.0:
        return np.asarray(value, float)
    return np.asarray(value, float) * (math.exp(-6.5 * elapsed) * (math.cos(7.5 * elapsed) + 6.5 / 7.5 * math.sin(7.5 * elapsed)))


SETTLED = 0.9       # seconds after which `shake_off` leaves nothing to see


def pull_at(points, start, duration, latch, amount, time):
    """The offset of a recorded pull at a moment of the performance."""
    elapsed = time - start
    if not points or elapsed < 0.0:
        return None
    last = points[-1][0]
    if elapsed >= last:
        value = np.asarray(points[-1][1], float)
        if not latch:
            if elapsed - last > SETTLED:
                return None
            value = shake_off(value, elapsed - last)
        return value * amount
    n = bisect_right([p[0] for p in points], elapsed)
    if n == 0:
        return None
    (t0, a), (t1, b) = points[n - 1], points[n]
    w = (elapsed - t0) / (t1 - t0) if t1 > t0 else 1.0
    return (np.asarray(a, float) * (1 - w) + np.asarray(b, float) * w) * amount
