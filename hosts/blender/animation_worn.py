"""Everything else that somebody can wear: what neither its name nor its cut says to be one of the clothes of animation_dress.

`sort_any` tells by where a piece is on the body, by its shape and by the type that its maker gave it how it can come off, so
that whatever is added to the library later has a way, or a reason why not. The ways are for what closes around the neck or
the waist (Necklace, Belt), what goes along the arms (Cuffs) or the legs (Stockings), and what only sits there (Lifted).
"""
import math
import re

import numpy as np
from mathutils import Matrix, Vector

from animation_coat import SIDES, UP, _about, _mix, _put, ease, made_at
from animation_doll import WEAR_LONG
from animation_dress import LEG, RINGS, STAYS, STIFF, Garment, Pants, Shoes, _by_shape, between_legs, words

LINKS, CUFF = 16, 4
BODY = r"hair\w*|scalp|brows?|eyebrows?|eye|eyes|lash\w*|eyelash\w*|beard\w*|moustache|mustache|stubble|teeth|tongue|gums|tears?|horns?|ears?|tails?|wings?|fur|fins?|gills|claws?|nails?|fingernails?|toenails?|genital\w*|genitalia|anatom\w*|penis|vagina|nipples?|tattoos?|geograft|graft"
PARTS_OF = r"/(?:Hair|Anatomy|Attachment/(?:Head/Face|Lower-Body/Genital)|Eyelashes|Eyebrows)\b"      # of the body, by the type its maker gave it
MINOR = ("belt", "piece")                       # these cover nothing that matters, unless nothing else is worn there


def shares(obj, rig, bones):
    """How much of it goes with each part of the body: "head", "arms", "hands" (also in "arms"), "legs", "feet", "trunk"."""
    bone = rig.data.bones
    below = lambda role: {bones[role], *(one.name for one in bone[bones[role]].children_recursive)}     # noqa: E731
    feet, hands = below("foot_l") | below("foot_r"), below("hand_l") | below("hand_r")
    parts = {"head": below("head"), "hands": hands, "arms": (below("upper_arm_l") | below("upper_arm_r")) - hands, "feet": feet,
             "legs": (below("thigh_l") | below("thigh_r")) - feet}
    found = dict.fromkeys((*parts, "trunk"), 0.0)
    index = {group.index: next((part for part, names in parts.items() if group.name in names), "trunk") for group in obj.vertex_groups if group.name in bone}
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            if group.group in index:
                found[index[group.group]] += group.weight
    whole = sum(found.values())
    if not whole:
        return None
    found = {part: value / whole for part, value in found.items()}
    found["arms"] += found["hands"]
    return found


def _around(cloth, middle, left, ahead, need=10):
    """Whether it goes all around a line that stands there: has points in enough of twelve directions."""
    at = np.arctan2((cloth - middle) @ left, (cloth - middle) @ ahead)
    return len(np.unique(((at + math.pi) / (math.tau / 12)).astype(int) % 12)) >= need


class Body:
    """Places of the figure as it was made, in the world."""

    def __init__(self, rig, bones):
        place = np.array(rig.matrix_world)
        joint = lambda role: _put(place, np.array(rig.data.bones[bones[role]].head_local)[None])[0]      # noqa: E731
        self.shoulders = (joint("upper_arm_l") + joint("upper_arm_r")) / 2
        self.hips, self.knees = (joint("thigh_l") + joint("thigh_r")) / 2, (joint("shin_l") + joint("shin_r")) / 2
        left = (joint("upper_arm_l") - joint("upper_arm_r")) * (1.0, 1.0, 0.0)
        self.left = left / np.linalg.norm(left)
        self.ahead = np.cross(self.left, UP)
        self.head = joint("head")
        self.neck = np.array((*((self.head + self.shoulders) / 2)[:2], self.shoulders[2] + 0.5 * (self.head[2] - self.shoulders[2])))
        self.H = self.head[2] - min(joint("foot_l")[2], joint("foot_r")[2])


def _behind(cloth, body):
    """How much of it is on the back."""
    return float(np.mean((cloth - body.shoulders) @ body.ahead < -0.03 * body.H))


def on_the_back(obj, rig, bones):
    """Whether something worn on the trunk is a pack, a cape or the tank of a diver."""
    return str(obj.get("assetloom_type", "")).endswith("/Torso/Back") or _behind(made_at(obj), Body(rig, bones)) > 0.5


def sort_any(obj, rig, bones):
    """(kind, why it can't come off) of something that `sort_of` of animation_dress doesn't know. Only for what was put on."""
    share = shares(obj, rig, bones)
    said, typed = words(f"{obj.name} {obj.get('assetloom_worn', '')}"), str(obj.get("assetloom_type", ""))
    if share is None or re.search(PARTS_OF, typed) or re.search(rf"\b(?:{BODY})\b", words(obj.name)) and "/Accessory" not in typed and "/Wardrobe/" not in typed:
        return None, ""
    body, cloth = Body(rig, bones), made_at(obj)
    low, high = np.percentile(cloth[:, 2], (1, 99))
    if re.search(rf"\b(?:{STAYS}|pasties)\b", said) or (
            re.search(r"/Underwear|/Swimwear|/Lingerie", typed) and high - low < 0.16 * body.H and share["legs"] < 0.25 and share["trunk"] > 0.5):   # some makers call shorts that
        return "underwear", "is underwear, which AssetLoom leaves on"
    if share["head"] > 0.7:
        return "accessory", ""
    if share["arms"] > 0.9:
        return "gloves" if share["hands"] > 0.6 else "cuffs", ""
    if share["legs"] + share["feet"] > 0.95:
        return "stockings", ""
    H = body.H
    near = cloth[(cloth[:, 2] > body.shoulders[2] - 0.01 * H) & (np.abs((cloth - body.neck) @ body.left) < 0.11 * H)]
    thin = low > body.shoulders[2] - 0.17 * H and np.ptp(cloth @ body.left) < 0.24 * H or re.search(r"\b(?:scarf|necklace|choker|pendant|amulet|tie)\b", said) or "/Accessory/Neck" in typed
    if thin and (low > body.hips[2] or "scarf" in said or "/Neck" in typed) and len(near) > 8 and _around(near, body.neck, body.left, body.ahead, 7):
        return "necklace", ""
    middle = (cloth @ body.ahead).min() / 2 + (cloth @ body.ahead).max() / 2
    axis = body.hips + body.ahead * (middle - body.hips @ body.ahead)
    upper = high > body.hips[2] + 0.55 * (body.shoulders[2] - body.hips[2])
    if upper:
        if between_legs(rig, obj, bones):
            return "suit", ""
        if share["legs"] + share["feet"] > 0.10:
            return _by_shape(obj, rig, bones, share) or "dress", ""
        waist = cloth[cloth[:, 2] < body.shoulders[2] - 0.05 * H]
        if high - low > 0.05 * H and (len(near) > 8 and _around(near, body.neck, body.left, body.ahead, 7) or len(waist) > 20 and _around(waist, axis, body.left, body.ahead, 9)):
            return "shirt", ""
        return "piece", ""
    if not _around(cloth, axis, body.left, body.ahead, 9):
        return "piece", ""
    if high - low > 0.15 * H and share["legs"] > 0.3 and re.search(rf"\b(?:{STIFF}|harness|\w*belts?)\b", said):
        return "skirt", ""                      # with pouches on the thighs: as a whole down over the legs
    if between_legs(rig, obj, bones):
        return ("pants", "") if share["legs"] > 0.1 else ("underwear", "is as small as underwear, which AssetLoom leaves on")
    band = cloth[cloth[:, 2] > high - 0.07 * H]
    if high - low < 0.11 * H or "/Waist" in typed or re.search(r"\b\w*(?:belts?|sash|holsters?|chain)\b", said) and len(band) < 0.9 * len(cloth):
        return "belt", ""
    return "skirt", ""


def _frames(points, outs):
    """A frame at each point of a line: along it, outwards, and the rest."""
    way, made = np.gradient(points, axis=0), np.tile(np.eye(4), (len(points), 1, 1))
    for number, (one, out) in enumerate(zip(way, outs)):
        one = one / max(1e-9, np.linalg.norm(one))
        out = out - one * (out @ one)
        if np.linalg.norm(out) < 1e-3:
            out = np.cross(one, (1.0, 0.3, 0.2))
        out = out / np.linalg.norm(out)
        made[number, :3, 0], made[number, :3, 1], made[number, :3, 2], made[number, :3, 3] = one, out, np.cross(one, out), points[number]
    return made


class Band(Garment):
    """Closes around the neck or the waist: it is opened there, and then it is a line."""
    anchor, flat = "tie0_r", 0.6
    around, FACE = "pelvis", 1                  # what it goes with, and where it opens: in front (1) or behind

    def _names(self):
        return [f"tie{k}_{'r' if k < LINKS // 2 else 'l'}" for k in range(LINKS)]

    def _places(self, points, middle, left, ahead):
        """(how far around from where it opens, 0 to 1, first to the right, and how far from its middle)"""
        across, deep = (points - middle) @ left, (points - middle) @ ahead * self.FACE
        return (np.arctan2(-across, deep) / math.tau) % 1.0, np.hypot(across, deep)

    def _opens(self, obj):
        body = Body(self.rig, self.bones)
        cloth = made_at(self.objects[0])
        self.middle_ = self._middle(cloth, body)
        rest = made_at(obj)
        beside = (rest - self.middle_) @ body.left
        return rest, beside, (np.abs(beside) < 0.14) & ((rest - self.middle_) @ body.ahead * self.FACE > 0.0)

    def _middle(self, cloth, body):
        deep = (cloth - body.hips) @ body.ahead
        return body.hips + body.ahead * (deep.min() + deep.max()) / 2

    def _own_side(self, share, sides):
        half = LINKS // 2
        for sign, mine, end in ((-1, slice(0, half), 0), (1, slice(half, LINKS), LINKS - 1)):
            wrong = (sides == sign) & (share[:, mine].sum(1) < 0.5)
            share[wrong] = 0.0
            share[wrong, end] = 1.0
        return share

    def _now(self, role=None):
        return np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones[role or self.around]].matrix)

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        role = self.bones[self.around]
        moved = self._now() @ np.linalg.inv(np.array(self.rig.matrix_world @ self.rig.data.bones[role].matrix_local))
        center = _put(moved, self.middle_[None])[0]
        body = Body(self.rig, self.bones)       # around it as it was made, which is where it was cut
        at, _ = self._places(made_at(self.objects[0]), self.middle_, body.left, body.ahead)
        steps = (np.arange(LINKS) + 0.5) / LINKS
        core = []
        for step in steps:
            near = cloth[np.abs(at - step) < 0.6 / LINKS]
            if len(near):                       # the band itself, not what hangs on it
                near = near[near[:, 2] > np.percentile(near[:, 2], 90) - 0.04]
            core.append(np.median(near, 0) if len(near) else None)
        have = [k for k, one in enumerate(core) if one is not None]
        own = np.array([(float(np.hypot((one - center) @ left, (one - center) @ ahead)), one[2]) for one in core if one is not None])
        size, high = (np.interp(steps, steps[have], own[:, n]) for n in (0, 1))
        size, high = (np.convolve(np.pad(one, 1, "edge"), (0.25, 0.5, 0.25), "valid") for one in (size, high))
        turn = steps * math.tau
        self.outs = np.array([ahead * self.FACE * math.cos(a) - left * math.sin(a) for a in turn])
        self.line = np.array((*center[:2], 0.0)) + self.outs * size[:, None] + UP * high[:, None]
        self.inverse = np.linalg.inv(_frames(self.line, self.outs))
        self.along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(self.line, axis=0), axis=1))])
        self.was, self.to_left = np.linalg.inv(self._now()), left
        place = np.interp(at, steps, np.arange(LINKS))
        return np.stack([np.clip(1.0 - np.abs(place - k), 0.0, 1.0) for k in range(LINKS)], 1)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        return self.line[0]

    def _held_at(self, name):
        return self.line[int(re.search(r"\d+", name)[0])]

    def _made(self, points, outs):
        frames = _frames(points, outs)
        return {name: frames[k] @ self.inverse[k] for k, name in enumerate(self._names())}

    def _flat(self):
        """In a loose ring, its outside up."""
        size = max(0.06, self.along[-1] / (math.tau * (1.35 if self.along[-1] > 0.6 else 0.92)))
        turn = self.along / size
        points = np.stack([size * np.cos(turn) - size, size * np.sin(turn), 0.01 * turn / math.tau], 1) * (1.0, 1.0, 1.0)
        points[:, :2] *= (1.0 + 0.02 * turn)[:, None]
        made = self._made(points, np.tile(UP, (LINKS, 1)))
        move = np.eye(4)
        move[2, 3] = -np.percentile(self.bent(made)[:, 2], 1)
        return {name: move @ one for name, one in made.items()}


class Belt(Band):
    """Opened in front, and drawn off around the waist by one hand."""

    def coming_off(self, tau, hand, face, side="r"):
        hand, worn = np.asarray(hand, float), self._now() @ self.was
        line, outs = _put(worn, self.line), self.outs @ worn[:3, :3].T
        line = line + outs * 0.008 * float(ease(tau / 0.5))
        reach = hand - line[0]
        far = float(np.linalg.norm(reach))
        drawn = far * float(ease((tau - 0.75) / 0.35))
        at = self.along - drawn
        points = np.stack([np.interp(at, self.along, line[:, axis]) for axis in range(3)], 1)
        turned = np.stack([np.interp(at, self.along, outs[:, axis]) for axis in range(3)], 1)
        out = at < 0.0
        points[out] = line[0] + reach * (-at[out] / max(1e-6, far))[:, None]
        made = self._made(points, turned)
        share = float(ease((tau - 1.9) / 1.0))
        self.near = float(ease(tau / 0.5)) * (1.0 - share)
        if share > 0.0:
            held = self._hanging(hand, face, self.ground)
            made = {name: _mix(one, held[name], share, self._held_at(name)) for name, one in made.items()}
        return made, float(ease((tau - 0.75) / 0.6))

    def _hanging(self, hand, face, floor=None):
        ahead = np.array((math.cos(face), math.sin(face), 0.0))
        points = np.asarray(hand, float) - UP * self.along[:, None]
        if floor is not None:
            low = points[:, 2] < floor + 0.02
            points[low] += ahead * (floor + 0.02 - points[low, 2])[:, None]
            points[low, 2] = floor + 0.02
        return self._made(points, np.tile(ahead, (LINKS, 1)))

    def hands(self, tau, side, joints, ahead, right, H):
        chest, hips, found = joints["chest"], joints["pelvis"], {}
        front = self.with_chest((self.line[0] + self.line[-1]) / 2, chest, ahead) if self.bound is not None else hips + ahead * 0.08 * H
        for one in "lr":
            out = right if one == "r" else -right
            buckle = front + out * 0.025 * H + ahead * 0.012 * H, -out * 0.8 + ahead * 0.3 - UP * 0.3, ahead * 0.8 + out * 0.4
            pulled = front + out * 0.24 * H + ahead * 0.17 * H, ahead * 0.7 + out * 0.2, out * 0.6 + UP * 0.6
            held = hips + ahead * 0.17 * H + out * 0.15 * H + UP * 0.13 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            found[one] = [(0.0, 0.1, buckle)] + ([(0.75, 1.1, pulled), (2.0, 0.9, held)] if one == side else [])
        return found, 1.5


class Necklace(Band):
    """Opened behind the neck with both hands, which bring its ends to the front."""
    around, FACE = "chest", -1

    def _middle(self, cloth, body):
        return body.neck

    def _hangs(self, one, other, ahead):
        """Between two hands."""
        x, long = self.along / self.along[-1], self.along[-1]
        apart = float(np.linalg.norm(other - one))
        sag = 0.5 * math.sqrt(max(0.0, long ** 2 - apart ** 2)) * 0.96
        across = (other - one) / max(1e-6, apart)
        shape = np.sin(math.pi * x) ** 0.7
        width = 0.16 * sag * np.sin(math.tau * x)   # a loop, not one line on the other
        return one + (other - one) * x[:, None] - UP * (sag * shape)[:, None] - across * width[:, None], np.tile(ahead, (LINKS, 1))

    def _hanging(self, hand, face, floor=None):
        ahead = np.array((math.cos(face), math.sin(face), 0.0))
        right, hand = np.array((ahead[1], -ahead[0], 0.0)), np.asarray(hand, float)
        return self._made(*self._hangs(hand + right * 0.008, hand - right * 0.008, ahead))

    def coming_off(self, tau, hand, face, side="r"):
        ahead = np.array((math.cos(face), math.sin(face), 0.0))
        right, worn = np.array((ahead[1], -ahead[0], 0.0)), self._now() @ self.was
        line, outs = _put(worn, self.line), self.outs @ worn[:3, :3].T
        other = "l" if side == "r" else "r"
        palms = {side: np.asarray(hand, float), other: np.array(self._joint(f"hand_{other}", True))}
        one = float(ease((tau - 2.2) / 0.7))
        palms[other] = palms[other] + (palms[side] + right * (0.016 if other == "r" else -0.016) - palms[other]) * one
        open_ = float(ease((tau - 0.85) / 1.1))
        free, front = self._hangs(palms["r"] + right * 0.008 * one, palms["l"], ahead)
        points = line * (1.0 - open_) + free * open_ + (outs * 0.10 + ahead * 0.06) * (4.0 * open_ * (1.0 - open_))
        made = self._made(points, outs * (1.0 - open_) + front * open_)
        self.near = float(ease(tau / 0.5)) * (1.0 - open_)
        return made, open_

    def hands(self, tau, side, joints, ahead, right, H):
        chest, hips, found = joints["chest"], joints["pelvis"], {}
        nape = self.with_chest((self.line[0] + self.line[-1]) / 2, chest, ahead) if self.bound is not None else joints["head"] - ahead * 0.05 * H
        for one in "lr":
            out = right if one == "r" else -right
            behind = nape + out * 0.030 * H - ahead * 0.015 * H, UP * 0.45 - out * 0.85 - ahead * 0.15, out * 0.35 - ahead * 0.9
            beside = nape + out * 0.10 * H + ahead * 0.06 * H, UP * 0.6 - out * 0.5 - ahead * 0.4, out
            front = chest + ahead * 0.20 * H + out * 0.07 * H + UP * 0.06 * H, ahead * 0.5 - out * 0.4 + UP * 0.6, out * 0.7 + ahead * 0.3
            held = hips + ahead * 0.17 * H + out * 0.15 * H + UP * 0.13 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            found[one] = [(0.0, 0.1, behind), (0.85, 0.5, beside), (1.25, 0.7, front)] + ([(2.6, 0.8, held)] if one == side else [])
        return found, 2.9


class Stockings(Pants):
    """What goes along the legs only: stockings, leg warmers, garters, guards. Down over the foot, on each leg for itself."""
    flat = 0.35

    def _names(self):
        self.legged = True
        return super()._names()

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        self.bound_ahead = ahead
        crotch = (self._joint("thigh_l") + self._joint("thigh_r")) / 2
        self.levels = np.linspace(crotch[2] - 0.10, crotch[2], RINGS)
        apart = self._shares([self._below(f"thigh_{side}") for side, _ in SIDES])
        mine = apart[:, 0] >= apart[:, 1]
        found, self.stops = [np.zeros((len(cloth), RINGS))], {}
        for side, own in (("l", mine), ("r", ~mine)):
            line = self._leg(side)
            far = line.at[::2][np.argmin(((cloth[:, None, :] - line.points[None, ::2, :]) ** 2).sum(2), 1)]
            low, high = np.percentile(far[own], (1, 99)) if own.any() else (0.0, 0.3)
            stops = self.stops[side] = np.linspace(low, max(low + 0.02, high), LEG)
            at = np.interp(far, stops, np.arange(LEG))
            found.append(np.stack([own * np.clip(1.0 - np.abs(at - k), 0.0, 1.0) for k in range(LEG)], 1))
        self.sides = [side for side, own in (("l", mine), ("r", ~mine)) if own.any()]
        return np.concatenate(found, 1)

    def _bound_more(self):
        super()._bound_more()
        side = "r" if "r" in self.sides else "l"
        self.anchor = f"leg0_{side}"

    def _grip_point(self, cloth, middle, ahead, left, weights):
        side = "r" if weights[:, RINGS + LEG:].any() else "l"
        return self._leg(side).frame(self.stops[side][0])[:3, 3]

    def _middle_of(self, name):
        return self.leg[name[-1]][int(name[3:-2])][:3, 3] if name.startswith("leg") else self.bound["collar"]

    def _held_at(self, name):
        return self._middle_of(name)

    def _hanging(self, hand, face, floor=None):
        """Both by their upper ends."""
        bound = self.bound
        ahead = np.array((math.cos(face), math.sin(face), 0.0))
        right, made = np.array((ahead[1], -ahead[0], 0.0)), {f"ring{k}": np.eye(4) for k in range(RINGS)}
        thin = np.eye(3) * (1.0 if self.stiff else 0.6)
        for side, sign in SIDES:
            top = np.asarray(hand, float) - right * sign * (0.055 if self.stiff else 0.02)
            for k, along in enumerate(self.stops[side]):
                down, out = along - self.stops[side][0], 0.0
                if floor is not None and top[2] - down < floor + 0.02:
                    out = floor + 0.02 - (top[2] - down)
                frame = np.eye(4)
                frame[:3, 0], frame[:3, 1], frame[:3, 2] = -UP, ahead, np.cross(-UP, ahead)
                frame[:3, :3] = frame[:3, :3] @ thin
                frame[:3, 3] = top - UP * (down - out) + ahead * out
                made[f"leg{k}_{side}"] = frame @ np.linalg.inv(self.leg[side][k])
        del bound
        return made

    def _down(self, tau):
        """Each down its own leg, over the foot and onto the ground."""
        down, made = self._gone_down(tau), {f"ring{k}": np.eye(4) for k in range(RINGS)}
        wide, to_ground = 0.10 * float(ease(tau / 0.6)), float(ease((down - 0.72) / 0.28))
        for side in "lr":
            line, stops = self._leg(side), self.stops[side]
            long = stops[-1] - stops[0]
            gap = long / (LEG - 1) if self.stiff else min(0.011, long / (LEG - 1))
            end = line.hand - 0.01
            for k, along in enumerate(stops):
                inverse = np.linalg.inv(self.leg[side][k])
                goal = end - (LEG - 1 - k) * gap
                there = line.frame(along + max(0.0, goal - along) * down) @ np.diag((1.0 + wide,) * 3 + (1.0,)) @ inverse
                turn = np.eye(4)
                turn[:3, 0], turn[:3, 1], turn[:3, 2] = -UP, self.bound["ahead"], np.cross(-UP, self.bound["ahead"])
                turn[:3, :3] *= 1.0 + wide
                turn[:3, 3] = np.array((*self.stand[side][:2], self.ground + 0.02 + (LEG - 1 - k) * gap))
                made[f"leg{k}_{side}"] = _mix(there, turn @ inverse, to_ground, self._middle_of(f"leg{k}_{side}"))
        return made, down


class Cuffs(Shoes):
    """Along the arms: cuffs, bracelets, guards, a bandage. The other hand draws each over the hand."""
    anchor = "cuff0_r"
    flat = 0.8

    def _names(self):
        return [f"cuff{k}_{side}" for side, _ in SIDES for k in range(CUFF)]

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        apart = self._shares([self._below(f"upper_arm_{side}") for side, _ in SIDES])
        mine, found, self.stops, self.sides = apart[:, 0] >= apart[:, 1], [], {}, []
        for side, own in (("l", mine), ("r", ~mine)):
            line = lines[side]
            far = line.at[::2][np.argmin(np.where(line.at[::2] < line.hand + 0.1, ((cloth[:, None, :] - line.points[None, ::2, :]) ** 2).sum(2), 9.0), 1)]
            low, high = np.percentile(far[own], (1, 99)) if own.any() else (0.0, 0.1)
            stops = self.stops[side] = np.linspace(low, max(low + 0.01, high), CUFF)
            at = np.interp(far, stops, np.arange(CUFF))
            found.append(np.stack([own * np.clip(1.0 - np.abs(at - k), 0.0, 1.0) for k in range(CUFF)], 1))
            if own.any():
                self.sides.append(side)
        self.anchor = f"cuff0_{'r' if 'r' in self.sides else 'l'}"
        return np.concatenate(found, 1)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        side = "r" if "r" in self.sides else "l"
        return self._line(side).frame(self.stops[side][0])[:3, 3]

    def _bound_more(self):
        self.arm = {side: [self.bound["lines"][side].frame(along).copy() for along in self.stops[side]] for side, _ in SIDES}
        self.low = float(self.bound["points"][:, 2].min())

    def _held_at(self, name):
        return self.arm[name[-1]][int(name[4])][:3, 3]

    def _stood(self, side, first, way, out):
        """Straight, from this place on."""
        made = {}
        for k, along in enumerate(self.stops[side]):
            frame = np.eye(4)
            frame[:3, 0], frame[:3, 1], frame[:3, 2], frame[:3, 3] = way, out, np.cross(way, out), first + way * (along - self.stops[side][0])
            made[f"cuff{k}_{side}"] = frame @ np.linalg.inv(self.arm[side][k])
        return made

    def _hanging(self, hand, face, floor=None):
        ahead = np.array((math.cos(face), math.sin(face), 0.0))
        right, made = np.array((ahead[1], -ahead[0], 0.0)), {}
        for side, sign in SIDES:
            made.update(self._stood(side, np.asarray(hand, float) - right * sign * (0.05 if len(self.sides) > 1 else 0.0) + UP * 0.015, -UP, ahead))
        return made

    def _flat(self):
        made = {}
        for side, sign in SIDES:
            made.update(self._stood(side, np.array((0.0, sign * 0.07 * (len(self.sides) > 1), 0.0)), np.array((1.0, 0.0, 0.0)), UP))
        move = np.eye(4)
        move[2, 3] = -np.percentile(self.bent(made)[:, 2], 1)
        return {name: move @ one for name, one in made.items()}

    def coming_off(self, tau, hand, face, side="r"):
        made, held, offs = {}, self._hanging(hand, face), []
        other = "l" if side == "r" else "r"
        palms = {side: np.asarray(hand, float), other: np.array(self._joint(f"hand_{other}", True))}
        for one, taker, begins in ((other, side, 0.75), (side, other, 2.45)):
            if one not in self.sides:
                made.update({name: held[name] for name in held if name[-1] == one})
                continue
            line, stops = self._line(one), self.stops[one]
            off = float(ease((tau - begins) / 0.75))
            far = off * (line.hand + 0.10 - stops[0])
            taken = float(ease((tau - begins - 0.65) / 0.4))
            there = self._hanging(palms[taker], face)
            last = float(ease((tau - 3.6) / 0.6))
            for k, along in enumerate(stops):
                name = f"cuff{k}_{one}"
                # past the fingers it keeps the way of the hand
                at = min(along + far, line.hand + 0.02)
                on = line.frame(at).copy()
                on[:3, 3] += on[:3, 0] * max(0.0, along + far - at)
                now = on @ np.diag((1.0 + 0.10 * float(ease((tau - begins + 0.4) / 0.4)),) * 3 + (1.0,)) @ np.linalg.inv(self.arm[one][k])
                now = _mix(now, there[name], taken, self._held_at(name))
                made[name] = _mix(now, held[name], last, self._held_at(name))
            offs.append(off)
        return made, max(offs)

    def hands(self, tau, side, joints, ahead, right, H):
        hips, chest, found = joints["pelvis"], joints["chest"], {}
        front = hips * 0.45 + chest * 0.55 + ahead * 0.20 * H
        other = "l" if side == "r" else "r"
        arm = {one: [np.linalg.norm(joints[f"forearm_{one}"] - joints[f"upper_arm_{one}"]), np.linalg.norm(joints[f"hand_{one}"] - joints[f"forearm_{one}"])] for one in "lr"}
        outs = {"r": right, "l": -right}

        def takes(one, late):
            """The place of the hand that draws it, on the arm `one`, which is held in front of the body."""
            out, (upper, lower) = outs[one], arm[one]
            shoulder, palm = joints[f"upper_arm_{one}"], front + out * 0.07 * H
            elbow = palm + out * lower * 0.75 - ahead * lower * 0.45 - UP * 0.02 * H
            first = self.stops[one][0] if self.bound is not None else 0.3
            on = shoulder + (elbow - shoulder) * first / upper if first < upper else elbow + (palm - elbow) * min(1.0, (first - upper) / lower)
            place = on * (1.0 - late) + (palm - out * 0.13 * H + ahead * 0.02 * H) * late
            return place + ahead * 0.02 * H, out * 0.8 + ahead * 0.2, ahead * 0.7 + UP * 0.6

        for one in "lr":
            out = outs[one]
            held = hips + ahead * 0.17 * H + out * 0.14 * H + UP * 0.10 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            shown = front + out * 0.07 * H, ahead * 0.35 - out * 0.9, ahead * 0.8 + UP * 0.5
            if one == side:
                found[one] = [(0.0, 0.1, takes(other, 0.0)), (0.75, 0.75, takes(other, 1.0)), (1.7, 0.5, shown), (3.4, 0.7, held)]
            else:
                found[one] = [(0.0, 0.1, shown), (1.8, 0.6, takes(side, 0.0)), (2.45, 0.75, takes(side, 1.0)), (3.3, 0.7, (held[0] - out * 0.22 * H, held[1], held[2]))]
        return found, 4.1


class Lifted(Shoes):
    """Only sits there, as a mask, a pin or earrings: taken with the fingers. What is there twice, one on each side, by both hands."""
    anchor = "lift_r"
    flat = 0.9
    later, pair, over = 0.55, False, False      # `over`: it goes all around the head, and up over it first

    def _names(self):
        return ["lift_l", "lift_r"]

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        across = (cloth - middle) @ left
        self.pair = bool((across > 0.02).any() and (across < -0.02).any() and not (np.abs(across) < 0.02).any())
        mine = across > 0.0 if self.pair else np.zeros(len(cloth), bool)
        return np.stack([mine, ~mine], 1).astype(float)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        self.spots = {}
        group = {one.index: one.name for one in self.objects[0].vertex_groups if one.name in self.rig.data.bones}
        total = {}
        for vertex in self.objects[0].data.vertices:
            for one in vertex.groups:
                if one.group in group:
                    total[group[one.group]] = total.get(group[one.group], 0.0) + one.weight
        self.on = max(total, key=total.get) if total else self.bones["chest"]
        for n, (side, _) in enumerate(SIDES):
            one = cloth[weights[:, n] > 0.5]
            self.spots[side] = (one.max(0) + one.min(0)) / 2 if len(one) else cloth.mean(0)
        if not self.pair:                       # by its edge, where it is nearest to the hand
            one = cloth[(cloth - cloth.mean(0)) @ (ahead * 0.7 - left * 0.7) >= np.percentile((cloth - cloth.mean(0)) @ (ahead * 0.7 - left * 0.7), 97)]
            self.spots["r"] = one.mean(0)
        head = self._joint("head")
        level = cloth[cloth[:, 2] > head[2]]
        self.over = not self.pair and len(level) > 8 and _around(level, (level.max(0) + level.min(0)) / 2, left, ahead, 11) and float(np.ptp(level @ left)) > 0.10
        return self.spots["r"]

    def _body_now(self):
        return np.array(self.rig.matrix_world @ self.rig.pose.bones[self.on].matrix)

    def _bound_more(self):
        self.was = np.linalg.inv(self._body_now())
        self.near_role = min(("head", "chest", "pelvis"), key=lambda role: float(np.linalg.norm(self._joint(role) - self.spots["r"])))
        self.from_joint = {side: self.spots[side] - self._joint(self.near_role) for side in "lr"}

    def _held_at(self, name):
        return self.spots[name[-1]]

    def _hanging(self, hand, face, floor=None):
        bound, made = self.bound, {}
        turn = face - math.atan2(bound["ahead"][1], bound["ahead"][0])
        right = np.array((math.sin(face), -math.cos(face), 0.0))
        for side, sign in SIDES:
            put, back = np.eye(4), np.eye(4)
            back[:3, 3] = -self.spots[side]
            put[:3, 3] = np.asarray(hand, float) - right * sign * (0.012 if self.pair else 0.0)
            made[f"lift_{side}"] = put @ _about(np.zeros(3), turn) @ back
        return made

    def _flat(self):
        """On its back, as it looked ahead."""
        bound, made = self.bound, {}
        turn = _about(np.zeros(3), -math.atan2(bound["ahead"][1], bound["ahead"][0]))
        points = bound["points"]
        thin = np.argmin([np.ptp(points @ axis) for axis in (bound["ahead"], bound["left"], UP)])
        over = (Matrix.Rotation(-math.pi / 2, 4, "Y"), Matrix.Rotation(math.pi / 2, 4, "X"), Matrix.Identity(4))[thin]
        for n, (side, sign) in enumerate(SIDES):
            mine = points[self.copy_side == n]
            mine = mine if len(mine) else points
            turned = np.array(over) @ turn
            lies = _put(turned, mine)
            put = np.eye(4)
            put[:3, 3] = -(lies.max(0) + lies.min(0)) / 2 + np.array((0.0, sign * 0.04 * self.pair, 0.0))
            put[2, 3] = -lies[:, 2].min()
            made[f"lift_{side}"] = put @ turned
        return made

    def coming_off(self, tau, hand, face, side="r"):
        on, held, made = self._body_now() @ self.was, self._hanging(hand, face), {}
        other = "l" if side == "r" else "r"
        palms = {side: np.asarray(hand, float), other: np.array(self._joint(f"hand_{other}", True))}
        off = float(ease((tau - 0.85) / 0.7)) if not self.over else float(ease((tau - 1.35) / 0.8))
        if self.over:
            on = on.copy()
            on[:3, 3] += UP * 0.30 * float(ease((tau - 0.75) / 0.7))
        for one, _ in SIDES:
            there = self._hanging(palms[one if self.pair else side], face)[f"lift_{one}"]
            now = _mix(on, there, off, self.spots[one])
            made[f"lift_{one}"] = _mix(now, held[f"lift_{one}"], float(ease((tau - 2.1) / 0.6)) if self.pair else 0.0, self.spots[one])
        return made, off

    def hands(self, tau, side, joints, ahead, right, H):
        hips, chest, found = joints["pelvis"], joints["chest"], {}
        for one in "lr":
            out = right if one == "r" else -right
            spot = chest + ahead * 0.10 * H
            if self.bound is not None:
                turn = math.atan2(ahead[1], ahead[0]) - math.atan2(self.bound["ahead"][1], self.bound["ahead"][0])
                spot = joints[self.near_role] + _about(np.zeros(3), turn)[:3, :3] @ self.from_joint[one if self.pair else "r"]
            at = spot + ahead * 0.012 * H + out * 0.012 * H, UP * 0.7 - out * 0.5 - ahead * 0.2, out * 0.7 + ahead * 0.6
            away = at[0] + (ahead * 0.10 * H + out * 0.05 * H if not self.over else UP * 0.16 * H), at[1], at[2]
            held = hips + ahead * 0.17 * H + out * 0.14 * H + UP * 0.12 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            beside = hips + out * 0.22 * H + UP * 0.02 * H, ahead * 0.3 - UP * 0.9, out
            found[one] = [(0.0, 0.1, at if self.pair or one == side else beside), (0.75 if self.over else 0.85, 0.55 if self.over else 0.45, away if self.pair or one == side else beside),
                          (1.35, 0.8, held if one == side else (held[0] - out * 0.22 * H, held[1], held[2]) if self.pair else beside)]
        return found, 2.8 if self.pair else 0.1


def trial(piece, way):
    """Whether this piece stays whole while it comes off in this way, tried in the pose of now: no edge of the cloth gets torn
    long. What can't be reckoned at all does not work either."""
    try:
        if not piece.opens:
            piece.comes(way)
        body = Body(piece.rig, piece.bones)
        turn = (piece.rig.matrix_world @ piece.rig.pose.bones[piece.bones["chest"]].matrix).to_3x3() @ (
            piece.rig.matrix_world @ piece.rig.data.bones[piece.bones["chest"]].matrix_local).to_3x3().inverted()
        ahead = turn @ Vector(body.ahead)
        piece.bind((ahead.x, ahead.y))
        face = math.atan2(ahead.y, ahead.x)
        edges = np.empty(len(piece.copies[0].data.edges) * 2, int)
        piece.copies[0].data.edges.foreach_get("vertices", edges)
        edges = edges.reshape(-1, 2)
        long = lambda points: np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)      # noqa: E731
        was, hand = long(piece.bound["points"]), np.array(piece._joint("hand_r", True))
        last = WEAR_LONG.get(f"{piece.kind}-{way}", piece.long)
        for made in (*(piece.coming_off(part * last, hand, face)[0] for part in (0.2, 0.35, 0.5, 0.75, 1.0)), piece.lain):
            now = long(piece.bent(made))
            if not np.isfinite(now).all() or np.mean((now > was + 0.15) & (now > 4.0 * was)) > 0.005:
                return False
        return True
    except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        print(f"AssetLoom: {piece.name} can't come off as {piece.kind}, {way}: {exc!r}")
        return False
    finally:
        piece.bound = piece.key = None


# what else is tried with a piece that comes apart in its own way
INSTEAD = {"belt": ("skirt",), "necklace": ("shirt",), "stockings": ("socks",), "cuffs": ("gloves",), "shirt": ("necklace",), "pants": ("skirt",)}
MAKES = {"stockings": Stockings, "cuffs": Cuffs, "belt": Belt, "necklace": Necklace, "accessory": Lifted, "piece": Lifted}
