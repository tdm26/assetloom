"""Clothes that a character takes off like a person: a shirt or a dress over the head, pants or a skirt down over the legs,
shoes off the feet. All of it is a Coat, see animation_coat: a copy on a few bones of its own, bound in the pose in which
it begins to come off, that one hand brings to the front. Putting it on is the same the other way round.

The body is never seen without anything: see `Layer`, the plain undershirt and shorts that are there then.
"""
import math
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector

from animation_coat import SIDES, SLEEVE, UP, Coat, Line, _about, _mix, _places, _put, _unsmoothed, ease
from animation_doll import WEAR_LONG

RINGS, LEG = 7, 8
LAYER = "assetloom_under_layer"
WORDS = {
    "shoes": r"\w*(?:shoes?|sneakers?|boots?|sandals?|pumps|loafers?|slippers?|trainers|heels|flats|oxfords?|stilettos?|flip ?flops?)",
    "dress": r"\w*(?:dress|gown|tunic|nightie|sundress)",
    "skirt": r"(?:\w*skirt|kilt|sarong)",
    "pants": r"\w*(?:pants?|jeans?|trousers|shorts|leggings?|slacks|joggers|chinos|capris?|bottoms?)",
    "shirt": r"\w*(?:shirt|tee|top|blouse|sweater|hoodie|pullover|tank|polo|jumper|turtleneck|camisole|vest|jersey)",
}
STAYS = r"\w*(?:underwear|underpants|panty|panties|thong|bra|bralette|lingerie|briefs|boxers?|bikini|swimsuit|petticoat|corset)"
WHOLE = r"\w*(?:bodysuit|jumpsuit|overalls?|onesie|catsuit|romper|dungarees|unitard|suit)"


def words(name):
    return re.sub(r"[_\W\d]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)).lower()


def kind_of(name):
    """One of WORDS, "stays" (underwear), "whole" (one piece), or None. The last word that says something counts."""
    name, found = words(name), []
    for kind, known in (*WORDS.items(), ("stays", STAYS), ("whole", WHOLE)):
        found += [(hit.end(), hit.end() - hit.start(), kind) for hit in re.finditer(rf"\b(?:{known})\b", name)]
    if any(kind == "stays" for *_, kind in found):
        return "stays"
    return max(found)[2] if found else None


def legs(rig):
    """The bones of both legs by role, or None."""
    known = {"pelvis": ("hip", "hips", "pelvis", "spine")}
    for side in "lr":
        known[f"thigh_{side}"] = (f"{side}_thigh", f"{side}thighbend", f"{side}thigh", f"thigh.{side}")
        known[f"shin_{side}"] = (f"{side}_shin", f"{side}shin", f"shin.{side}")
        known[f"foot_{side}"] = (f"{side}_foot", f"{side}foot", f"foot.{side}")
    have = {bone.name.lower(): bone.name for bone in rig.data.bones}
    found = {role: next((have[name] for name in names if name in have), None) for role, names in known.items()}
    return None if None in found.values() else found


COVERS = {"top": {"shirt", "dress"}, "bottom": {"pants", "skirt", "dress"}, "feet": {"shoes"}}


def sort_of(obj, rig, bones):
    """(kind, why it can't come off). By its name, and by where it is on the body: a name alone can say anything."""
    bone = rig.data.bones
    below = lambda role: {bones[role], *(one.name for one in bone[bones[role]].children_recursive)}     # noqa: E731
    parts = {"head": below("head"), "arms": below("upper_arm_l") | below("upper_arm_r"), "feet": below("foot_l") | below("foot_r"),
             "legs": (below("thigh_l") | below("thigh_r")) - below("foot_l") - below("foot_r")}
    index = {group.index: part for group in obj.vertex_groups if group.name in bone
             for part in [next((part for part, names in parts.items() if group.name in names), "trunk")]}
    share = dict.fromkeys((*parts, "trunk"), 0.0)
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            if group.group in index:
                share[index[group.group]] += group.weight
    whole = sum(share.values())
    if not whole:
        return None, ""
    share = {part: value / whole for part, value in share.items()}
    named, tall = kind_of(obj.name), max(obj.dimensions)
    if share["head"] > 0.3 or re.search(r"\b(?:hair\w*|eye\w*|lash\w*|brows?|beard)\b", words(obj.name)):
        return None, ""
    if named == "stays":
        return "underwear", "is underwear, which AssetLoom leaves on"
    if named == "whole":
        return "suit", "is one piece from top to legs, which AssetLoom can't take off yet"
    if share["feet"] > 0.35:
        return ("shoes", "") if share["feet"] + share["legs"] > 0.97 else (None, "")
    if named == "shoes":                        # boots: most of it can be on the shins
        return ("shoes", "") if share["feet"] > 0.1 and share["legs"] + share["feet"] > 0.97 else (None, "")
    if share["arms"] > 0.97 or tall < 0.20:     # gloves, belts, jewels
        return None, ""
    upper, lower = share["arms"] + share["trunk"], share["legs"]
    if named in ("shirt", "dress") and share["feet"] < 0.05:
        return named, ""
    if named in ("pants", "skirt") and (lower > 0.1 or named == "skirt") and share["arms"] < 0.02:
        return named, ""
    return None, ""


class Garment(Coat):
    """`kind`: a key of WORDS."""
    anchor = "ring6"
    flat = 0.22

    def __init__(self, rig, name, objects, bones, kind):
        self.kind, self.long = kind, WEAR_LONG[kind]
        foot = rig.matrix_world @ rig.data.bones[bones["foot_l"]].head_local
        self.ankle = foot.z - rig.matrix_world.translation.z
        super().__init__(rig, name, objects, bones)

    def _names(self):
        return [f"ring{k}" for k in range(RINGS)] + [f"sleeve{k}_{side}" for side, _ in SIDES for k in range(SLEEVE)]

    def _below(self, role):
        top = self.rig.data.bones[self.bones[role]]
        return {top.name, *(bone.name for bone in top.children_recursive)}

    def _shares(self, groups):
        """How much of each point of the cloth goes with these sets of bones."""
        obj = self.objects[0]
        found = np.zeros((len(obj.data.vertices), len(groups)))
        index = {group.index: k for group in obj.vertex_groups for k, names in enumerate(groups) if group.name in names}
        whole = {group.index for group in obj.vertex_groups if group.name in self.rig.data.bones}
        total = np.zeros(len(found))
        for vertex in obj.data.vertices:
            for group in vertex.groups:
                if group.group in whole:
                    total[vertex.index] += group.weight
                if group.group in index:
                    found[vertex.index, index[group.group]] += group.weight
        return found / np.maximum(1e-9, total)[:, None]

    def _rings(self, cloth, low, high):
        """Each point between two rings of the trunk, by its height."""
        self.levels = np.linspace(low, high, RINGS)
        at = np.interp(cloth[:, 2], self.levels, np.arange(RINGS))
        return np.stack([np.clip(1.0 - np.abs(at - k), 0.0, 1.0) for k in range(RINGS)], 1)

    def _along(self, cloth, share, line, count, low=0.0):
        """Each point between two rings of an arm or a leg. Also where these are along it."""
        mine = share > 0.02
        away = ((cloth[mine][:, None, :] - line.points[None, ::2, :]) ** 2).sum(2)
        along = line.at[::2][np.argmin(np.where(line.at[::2] < line.hand + 0.12, away, 9.0), 1)]
        stops = np.linspace(low, max(low + 0.2, float(np.percentile(along, 99)) if mine.any() else low + 0.3), count)
        at, found = np.interp(along, stops, np.arange(count)), np.zeros((len(cloth), count))
        for k in range(count):
            found[mine, k] = share[mine] * np.clip(1.0 - np.abs(at - k), 0.0, 1.0)
        return found, stops

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        arms = self._shares([self._below(f"upper_arm_{side}") for side, _ in SIDES])
        self.stops, parts = {}, []
        for n, (side, _) in enumerate(SIDES):
            part, self.stops[side] = self._along(cloth, arms[:, n], lines[side], SLEEVE)
            parts.append(part)
        trunk = np.clip(1.0 - arms.sum(1), 0.0, 1.0)
        found = np.concatenate([self._rings(cloth, cloth[:, 2].min(), middle[2] + 0.02) * trunk[:, None], *parts], 1)
        return found / np.maximum(1e-9, found.sum(1))[:, None]

    def _grip_point(self, cloth, middle, ahead, left, weights):
        """Where a hand has it: the back of the collar."""
        near = np.abs((cloth - middle) @ left) < 0.04
        spine = cloth[near & ((cloth - middle) @ ahead < 0.02)]
        spine = spine if len(spine) else cloth
        return spine[np.argmax(spine[:, 2])]

    def _floor(self):
        """What it can't hang lower than."""
        return min(self._joint(f"foot_{side}")[2] for side in "lr") - self.ankle

    def _hanging(self, hand, face):
        bound = self.bound
        turn = face - math.atan2(bound["ahead"][1], bound["ahead"][0])
        made, top = {}, self.levels[-1]
        for k, level in enumerate(self.levels):
            drop = (top - level) * 0.97
            squeeze = np.eye(4)
            squeeze[:3, :3] = np.eye(3) + np.outer(bound["ahead"], bound["ahead"]) * (0.45 - 1.0)     # empty cloth falls together
            move = np.eye(4)
            move[:3, 3] = -np.array((*bound["collar"][:2], level))
            put = np.eye(4)
            put[:3, 3] = np.asarray(hand, float) + UP * (top - bound["collar"][2] - drop)
            made[f"ring{k}"] = put @ _about(np.zeros(3), turn) @ squeeze @ move
        self._hang_limbs(made, turn)
        return made

    def _hang_limbs(self, made, turn):
        bound = self.bound
        for side, _ in SIDES:
            top = _put(made[self.anchor], bound["joints"][side][None])[0]
            roll = _about(np.zeros(3), turn)[:3, :3] @ bound["ahead"]
            line = Line([top, top - UP * 0.2, top - UP * 0.4, top - UP * 0.5], roll)
            for k in range(SLEEVE):
                made[f"sleeve{k}_{side}"] = line.frame(self.stops[side][k]) @ np.linalg.inv(self.sleeve[side][k])

    def _flat(self):
        """How it lies: spread out on its back, the end that the hand had near who laid it there."""
        hang = self._hanging((0.0, 0.0, 0.0), 0.0)
        over = np.array(Matrix.Rotation(-math.pi / 2, 4, "Y"))      # what was up lies ahead, what was the front looks up
        made = {name: over @ one for name, one in hang.items()}
        cloth = self.bent(made)
        move = np.eye(4)
        move[:3, 3] = (-cloth[:, 0].min() - 0.12, -(cloth[:, 1].max() + cloth[:, 1].min()) / 2, -np.percentile(cloth[:, 2], 1))
        return {name: move @ one for name, one in made.items()}

    def coming_off(self, tau, hand, face, side="r"):
        """Up over the head, with both arms, and then to the front."""
        bound = self.bound
        lift, slid = float(ease((tau - 0.7) / 1.1)), float(ease((tau - 1.75) / 1.25))
        worn = self._chest() @ np.linalg.inv(bound["chest"])
        made, moved = {}, []
        loose = 0.08 * float(ease(tau / 0.6)) * (1.0 - slid)        # a little wider, for what moves under it
        for one, _ in SIDES:
            line = self._line(one)
            far = slid * (line.hand + 0.06)
            for k, along in enumerate(self.stops[one]):
                made[f"sleeve{k}_{one}"] = line.frame(along + far) @ np.diag((1.0 + 2.5 * loose,) * 3 + (1.0,)) @ np.linalg.inv(self.sleeve[one][k])
            moved.append(line.frame(0.02 + far)[:3, 3] - line.frame(0.02)[:3, 3])
        place = np.eye(4)
        place[:3, 3] = (moved[0] + moved[1]) / 2
        wide = 4.0 * slid * (1.0 - slid)                # the head comes through
        for k, level in enumerate(self.levels):
            up = (self.levels[-1] - level) * 0.80 * lift
            middle = np.array((*bound["middle"][:2], level))
            size = np.eye(4)
            size[:3, :3] *= 1.0 + 0.28 * wide + loose
            size[:3, 3] = middle - size[:3, :3] @ middle + UP * (up + 0.35 * loose * (k >= RINGS - 2))
            made[f"ring{k}"] = place @ worn @ size
        share = float(ease((tau - 3.0) / 1.1))
        return self._to_hand(made, tau, hand, face, share, 2.9), slid

    def _to_hand(self, made, tau, hand, face, share, when):
        self.near = float(ease(tau / 0.5)) * (1.0 - share)
        if share > 0.0:
            held = self._hanging(hand, face)
            around = np.eye(4)                  # in front of the body, not through it
            around[:3, 3] = np.array((math.cos(face), math.sin(face), 0.0)) * 0.20 * math.sin(math.pi * share)
            made = {name: around @ _mix(one, held[name], share) for name, one in made.items()}
        grip = float(ease((tau - when) / 0.5))
        if grip > 0.0:
            move = np.eye(4)
            move[:3, 3] = (np.asarray(hand, float) - _put(made[self.anchor], self.bound["collar"][None])[0]) * grip * share
            made = {name: move @ one for name, one in made.items()}
        return made

    def hands(self, tau, side, joints, ahead, right, H):
        """{side: [(from when on, over how long, (place, fingers, back of the hand))]}, and when the other one lets go."""
        hips, chest, head = joints["pelvis"], joints["chest"], joints["head"]
        found = {}
        for one in "lr":
            out = right if one == "r" else -right
            hem = hips + out * 0.10 * H + ahead * 0.08 * H + UP * 0.01 * H, ahead * 0.5 - out * 0.3 - UP * 0.7, out
            high = chest + out * 0.11 * H + ahead * 0.09 * H, UP * 0.5 - out * 0.6 + ahead * 0.3, ahead * 0.6 + out * 0.6
            over = head + UP * 0.24 * H + out * 0.09 * H + ahead * 0.06 * H, UP * 0.9 - out * 0.3, ahead * 0.3 + out * 0.8
            front = chest + ahead * 0.22 * H + out * 0.06 * H + UP * 0.02 * H, ahead * 0.7 + UP * 0.4, out
            held = hips + ahead * 0.17 * H + out * 0.15 * H + UP * (0.13 * H + self.raise_), ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            found[one] = [(0.0, 0.1, hem), (0.70, 1.0, high), (1.60, 0.9, over), (2.75, 0.8, front)] + ([(3.4, 0.8, held)] if one == side else [])
        return found, 3.9

    raise_ = 0.0


class Pants(Garment):
    """Also a skirt: then without legs."""

    def _names(self):
        return [f"ring{k}" for k in range(RINGS)] + ([f"leg{k}_{side}" for side, _ in SIDES for k in range(LEG)] if self.kind == "pants" else [])

    def _leg(self, side):
        joints = [self._joint(f"{role}_{side}") for role in ("thigh", "shin", "foot")]
        return Line([*joints, joints[-1] - UP * 0.05], self.bound_ahead)

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        self.bound_ahead = ahead
        crotch = (self._joint("thigh_l") + self._joint("thigh_r")) / 2
        if self.kind != "pants":
            found = self._rings(cloth, cloth[:, 2].min(), cloth[:, 2].max())
            return found / np.maximum(1e-9, found.sum(1))[:, None]
        low = crotch[2] - 0.10
        shares, parts, self.stops = self._shares([self._below(f"thigh_{side}") for side, _ in SIDES]), [], {}
        down = ease((crotch[2] - 0.03 - cloth[:, 2]) / 0.10)
        across = (cloth - crotch) @ left
        for n, (side, sign) in enumerate(SIDES):
            share = down * np.where(shares[:, 0] + shares[:, 1] > 0.02, sign * across > 0.0, 0.0)
            part, self.stops[side] = self._along(cloth, share, self._leg(side), LEG, 0.06)
            parts.append(part)
        trunk = np.clip(1.0 - sum(part.sum(1) for part in parts), 0.0, 1.0)
        found = np.concatenate([self._rings(cloth, low, cloth[:, 2].max()) * trunk[:, None], *parts], 1)
        return found / np.maximum(1e-9, found.sum(1))[:, None]

    def _grip_point(self, cloth, middle, ahead, left, weights):
        near = cloth[np.abs((cloth - middle) @ left) < 0.04]
        near = near if len(near) else cloth
        front = near[(near - near.mean(0)) @ ahead > 0.0]
        return front[np.argmax(front[:, 2])] if len(front) else near[np.argmax(near[:, 2])]

    def _bound_more(self):
        if self.kind == "pants":
            self.leg = {side: [self._leg(side).frame(along).copy() for along in self.stops[side]] for side, _ in SIDES}
        self.hips = np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones["pelvis"]].matrix)
        self.stand = {side: self._joint(f"foot_{side}") for side in "lr"}
        self.ground = self._floor()

    def _hang_limbs(self, made, turn):
        if self.kind != "pants":
            return
        roll = _about(np.zeros(3), turn)[:3, :3] @ self.bound["ahead"]
        for side, _ in SIDES:
            top = _put(made["ring1"], self.leg[side][0][:3, 3][None])[0]
            first = self.stops[side][0]
            top = top + UP * first
            line = Line([top, top - UP * 0.4, top - UP * 0.8, top - UP * 0.9], roll)
            for k in range(LEG):
                made[f"leg{k}_{side}"] = line.frame(self.stops[side][k]) @ np.linalg.inv(self.leg[side][k])

    def coming_off(self, tau, hand, face, side="r"):
        """Down over the legs to the ground, where it steps out of it, and then up to the front."""
        bound, down = self.bound, float(ease((tau - 0.6) / 1.2))
        worn = np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones["pelvis"]].matrix) @ np.linalg.inv(self.hips)
        between = (self.stand["l"] + self.stand["r"]) / 2
        gap, made = 0.011, {}
        under = LEG * gap if self.kind == "pants" else 0.0
        legs_, was, now = self.kind == "pants", np.zeros(3), np.zeros(3)
        for one, _ in SIDES if legs_ else ():
            line = self._leg(one)
            end, top = line.hand - 0.01, self.stops[one][0]
            was, now = was + line.frame(top)[:3, 3] / 2, now + line.frame(top + (end - top) * down)[:3, 3] / 2
            for k, along in enumerate(self.stops[one]):
                inverse = np.linalg.inv(self.leg[one][k])
                there = line.frame(along + max(0.0, end - along) * down) @ inverse
                turn = np.eye(4)
                turn[:3, :3] = Line([UP, UP * 0.6, UP * 0.2, UP * 0.1], bound["ahead"]).frame(0.1)[:3, :3]
                turn[:3, 3] = np.array((*self.stand[one][:2], self.ground + 0.02 + (LEG - 1 - k) * gap))
                wide = 0.16 * float(ease(tau / 0.6))
                there = there @ self.leg[one][k] @ np.diag((1.0 + wide,) * 3 + (1.0,)) @ inverse
                made[f"leg{k}_{one}"] = _mix(there, turn @ inverse, float(ease((down - 0.72) / 0.28)))
        for k, level in enumerate(self.levels):
            middle = np.array((*bound["middle"][:2], level))
            lowest = self.ground + 0.03 + under + k * gap
            follow = worn.copy()
            here = _put(worn, middle[None])[0]
            # down along both legs: between the knees on the way
            knees = (self._joint("shin_l") + self._joint("shin_r")) / 2
            path = [here, here * 0.4 + knees * 0.6 + UP * 0.03, np.array((*between[:2], lowest))]
            if legs_:                           # the top goes with the legs of it
                goal = now + (here - was) * (1.0 - 0.85 * down)
                goal = goal + (path[2] - goal) * float(ease((down - 0.72) / 0.28))
            else:
                goal = path[0] + (path[1] - path[0]) * min(1.0, down * 2.0) if down < 0.5 else path[1] + (path[2] - path[1]) * (down * 2.0 - 1.0)
            level_ = _mix(follow, np.eye(4), down)
            level_[:3, 3] = goal - level_[:3, :3] @ middle
            wide = np.eye(4)
            wide[:3, :3] *= 1.0 + 0.10 * down + 0.04 * float(ease(tau / 0.6)) * (1.0 - down)
            wide[:3, 3] = middle - wide[:3, :3] @ middle
            made[f"ring{k}"] = level_ @ wide
        share = float(ease((tau - 3.75) / 1.1))
        return self._to_hand(made, tau, hand, face, share, 3.7), down

    def hands(self, tau, side, joints, ahead, right, H):
        hips = joints["pelvis"]
        feet = (joints["foot_l"] + joints["foot_r"]) / 2
        if self.bound is not None:
            feet = (self.stand["l"] + self.stand["r"]) / 2
        found = {}
        for one in "lr":
            out = right if one == "r" else -right
            waist = hips + out * 0.11 * H + ahead * 0.02 * H + UP * 0.05 * H, ahead * 0.4 - UP * 0.8, out
            knees = (joints["shin_l"] + joints["shin_r"]) / 2 + out * 0.11 * H + ahead * 0.02 * H, ahead * 0.3 - UP * 0.9, out
            low = feet + out * 0.10 * H + ahead * 0.05 * H + UP * 0.10 * H, ahead * 0.3 - UP * 0.9, out
            held = hips + ahead * 0.17 * H + out * 0.15 * H + UP * 0.13 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            found[one] = [(0.0, 0.1, waist), (0.6, 0.6, knees), (1.2, 0.6, low)] + ([(3.9, 1.0, held)] if one == side else [])
        return found, 4.4


class Shoes(Garment):
    anchor = "shoe_r"
    flat = 1.0
    TIMES = {"l": (0.2, 1.05), "r": (2.5, 3.35)}        # the foot goes up, and the shoe begins to come off

    def _names(self):
        return ["shoe_l", "shoe_r"]

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        shares = self._shares([self._below(f"shin_{side}") for side, _ in SIDES])
        mine = shares[:, 0] >= shares[:, 1]
        return np.stack([mine, ~mine], 1).astype(float)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        self.heels = {}
        for n, (side, _) in enumerate(SIDES):
            one = cloth[weights[:, n] > 0.5]
            back = one[(one @ ahead) < np.percentile(one @ ahead, 25)]
            self.heels[side] = np.array((*back.mean(0)[:2], back[:, 2].max()))      # the top of the heel
        return self.heels["r"]

    def _bound_more(self):
        self.foot = {side: self._foot(side) for side in "lr"}
        self.low = float(self.bound["points"][:, 2].min())

    def _foot(self, side):
        return np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones[f"foot_{side}"]].matrix)

    def _hanging(self, hand, face):
        """Both heels in one hand, the soles towards each other."""
        bound, made = self.bound, {}
        turn = face - math.atan2(bound["ahead"][1], bound["ahead"][0])
        for side, sign in SIDES:
            heel = self.heels[side]
            nose = np.array(Matrix.Rotation(0.9, 4, Vector(bound["left"])))      # the noses hang down
            put, back = np.eye(4), np.eye(4)
            back[:3, 3] = -heel
            put[:3, 3] = np.asarray(hand, float) + _about(np.zeros(3), turn)[:3, :3] @ bound["left"] * sign * 0.035 - UP * 0.02
            made[f"shoe_{side}"] = put @ _about(np.zeros(3), turn) @ nose @ back
        return made

    def _flat(self):
        """Next to each other on their soles, looking ahead."""
        bound, made = self.bound, {}
        turn = -math.atan2(bound["ahead"][1], bound["ahead"][0])
        for side, sign in SIDES:
            mine = bound["points"][self.copy_side == (0 if side == "l" else 1)]
            middle = np.array((*((mine.max(0) + mine.min(0)) / 2)[:2], mine[:, 2].min()))
            put, back = np.eye(4), np.eye(4)
            back[:3, 3] = -middle
            put[:3, 3] = np.array((0.0, sign * 0.065, 0.0))
            made[f"shoe_{side}"] = put @ _about(np.zeros(3), turn) @ back
        return made

    def coming_off(self, tau, hand, face, side="r"):
        made, held, offs = {}, self._hanging(hand, face), []
        other = "l" if side == "r" else "r"
        palms = {side: np.asarray(hand, float), other: np.array(self._joint(f"hand_{other}", True))}
        for one, taker in (("l", side), ("r", other)):
            _, begins = self.TIMES[one]
            on = self._foot(one) @ np.linalg.inv(self.foot[one])
            off = float(ease((tau - begins) / 0.55))
            way = on[:3, :3] @ (self.bound["ahead"] * 0.85 - UP * 0.5)
            pulled = np.eye(4)
            pulled[:3, 3] = way * 0.17 * off
            now = pulled @ on
            there = np.eye(4)
            there[:3, :3] = held[f"shoe_{one}"][:3, :3]
            there[:3, 3] = palms[taker] - there[:3, :3] @ self.heels[one]
            now = _mix(now, there, float(ease((tau - begins - 0.45) / 0.5)))
            made[f"shoe_{one}"] = _mix(now, held[f"shoe_{one}"], float(ease((tau - 4.5) / 0.8)))
            offs.append(off)
        return made, max(offs)

    def hands(self, tau, side, joints, ahead, right, H):
        hips, found = joints["pelvis"], {}
        other = "l" if side == "r" else "r"
        for one in "lr":
            out = right if one == "r" else -right
            held = hips + ahead * 0.17 * H + out * 0.14 * H + UP * 0.03 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            aside = hips + ahead * 0.20 * H + out * 0.20 * H - UP * 0.06 * H, ahead * 0.7 - UP * 0.5, out
            knee = joints[f"shin_{one}"] + UP * 0.045 * H + ahead * 0.01 * H + out * 0.01 * H, ahead * 0.5 - UP * 0.8, UP * 0.5 + ahead * 0.7 + out * 0.2

            def at(foot, where=one):
                out_ = right if where == "r" else -right
                return joints[f"foot_{foot}"] + UP * 0.025 * H - ahead * 0.02 * H + out_ * 0.02 * H, ahead * 0.3 - UP * 0.9, out_ - ahead * 0.3
            if one == side:
                found[one] = [(0.0, 0.1, at("l")), (1.5, 0.7, aside), (4.3, 0.7, held)]
            else:
                found[one] = [(0.0, 0.1, knee), (2.5, 0.75, at("r")), (3.9, 0.8, (held[0] - out * 0.22 * H, held[1], held[2]))]
        return found, 5.3


MAKES = {"shirt": Garment, "dress": Garment, "pants": Pants, "skirt": Pants, "shoes": Shoes}


# ------------------------------------------------------------ what is there under it
class Layer:
    """A part of the body again, as plain cloth over it (or as bare feet where shoes had hidden them)."""
    DEEP = -0.006

    def __init__(self, rig, body, part, bones):
        self.rig, self.part, self.shown, self.edges = rig, part, False, []
        mesh = body.data.copy()
        self.obj = obj = body.copy()
        obj.data = mesh
        obj.name = {"top": "Undershirt", "bottom": "Undershorts", "feet": "Bare feet"}[part]
        for key in [key for key in obj.keys() if key.startswith("assetloom")]:
            del obj[key]
        obj[LAYER] = part
        bpy.context.scene.collection.objects.link(obj)
        masks = [m for m in obj.modifiers if m.type == "MASK"]
        keep = self._feet(obj, bones) if part == "feet" else self._cloth(obj, bones)
        for one in masks:
            obj.modifiers.remove(one)
        self.empty = not keep.any()
        self.sunk = None
        if part != "feet" and not self.empty:
            self._sink(body, keep)
        self._cut(obj, keep, self.edges)
        if part != "feet":
            mesh.materials.clear()
            mesh.materials.append(self._plain())
            for face in mesh.polygons:
                face.material_index = 0
                face.use_smooth = True
            smooth = obj.modifiers.new("AssetLoom plain", "SMOOTH")
            smooth.factor, smooth.iterations = 0.5, 8
            out = obj.modifiers.new("AssetLoom over the skin", "DISPLACE")
            out.strength, out.mid_level, out.direction = -0.0005, 0.0, "NORMAL"
            subs = [k for k, m in enumerate(obj.modifiers) if m.type == "SUBSURF"]
            for one in (smooth, out):           # before the surface is smoothed
                if subs:
                    obj.modifiers.move(list(obj.modifiers).index(one), min(k for k, m in enumerate(obj.modifiers) if m.type == "SUBSURF"))

    @staticmethod
    def _plain():
        material = bpy.data.materials.get("AssetLoom plain cloth") or bpy.data.materials.new("AssetLoom plain cloth")
        material.diffuse_color = (0.62, 0.63, 0.66, 1.0)
        material.use_nodes = True
        for node in material.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                node.inputs["Base Color"].default_value = (0.62, 0.63, 0.66, 1.0)
                node.inputs["Roughness"].default_value = 0.9
        return material

    def _where(self, obj, names):
        index = {group.index for group in obj.vertex_groups if group.name in names}
        return np.array([sum(g.weight for g in v.groups if g.group in index) for v in obj.data.vertices])

    def _cloth(self, obj, bones):
        rest = np.array([obj.matrix_local @ v.co for v in obj.data.vertices])
        bone = self.rig.data.bones
        head = lambda role: np.array(bone[bones[role]].head_local)      # noqa: E731
        below = lambda role: {bones[role], *(one.name for one in bone[bones[role]].children_recursive)}     # noqa: E731
        up = int(np.argmax(np.abs(head("upper_arm_l") - head("thigh_l"))))      # the axis that is up in the rig
        high = np.sign(head("upper_arm_l")[up] - head("thigh_l")[up])
        at = rest[:, up] * high
        shoulder, hip, knee = (head(role)[up] * high for role in ("upper_arm_l", "thigh_l", "shin_l"))
        arms = self._where(obj, below("upper_arm_l") | below("upper_arm_r"))
        skull = self._where(obj, below("head"))
        waist = hip + 0.30 * (shoulder - hip)
        side = int(np.argmax(np.abs(head("upper_arm_l") - head("upper_arm_r"))))
        out = abs(head("upper_arm_l")[side] - head("upper_arm_r")[side]) / 2
        if self.part == "top":                  # with a clean edge: cut, not by whole faces
            low, far = waist - 0.10, 0.93 * out
            self.edges = [(up, high, low, -1), (up, high, shoulder + 0.05, 1), (side, 1, far, 1), (side, -1, far, 1)]
            return (arms < 0.97) & (skull < 0.5) & (at > low - 0.06) & (np.abs(rest[:, side]) < far + 0.06)
        low = hip - 0.42 * (hip - knee)
        self.edges = [(up, high, waist, 1), (up, high, low, -1)]
        return (arms < 0.05) & (at < waist + 0.06) & (at > low - 0.06)

    def _sink(self, body, keep):
        """The skin under it goes in a little while it is seen, so that it never comes through."""
        rest = np.array([body.matrix_local @ v.co for v in body.data.vertices])
        inside = np.where(keep, 1.0, 0.0)
        for axis, sign, where, over in self.edges:
            inside = np.minimum(inside, np.clip((where - rest[:, axis] * sign) * over / 0.015, 0.0, 1.0))
        name = f"AssetLoom under {self.part}"
        group = body.vertex_groups.get(name) or body.vertex_groups.new(name=name)
        for value in np.unique(np.round(inside, 1)):
            group.add(np.flatnonzero(np.round(inside, 1) == value).tolist(), float(value), "REPLACE")
        self.sunk = body.modifiers.new(name, "DISPLACE")
        self.sunk.strength, self.sunk.mid_level, self.sunk.direction, self.sunk.vertex_group = 0.0, 0.0, "NORMAL", name
        first = next((k for k, m in enumerate(body.modifiers) if m.type == "SUBSURF"), None)
        if first is not None:
            body.modifiers.move(len(body.modifiers) - 1, first)
        self.body = body

    def key(self, frame, used):
        """For the saved copy."""
        for path in ("hide_viewport", "hide_render"):
            setattr(self.obj, path, not used)
            self.obj.keyframe_insert(path, frame=frame)
        if self.sunk is not None:
            self.sunk.strength = self.DEEP if used else 0.0
            self.sunk.keyframe_insert("strength", frame=frame)

    def _feet(self, obj, bones):
        names = {m.vertex_group for m in obj.modifiers if m.type == "MASK"}
        index = {group.index for group in obj.vertex_groups if group.name in names}
        bone = self.rig.data.bones
        feet = self._where(obj, {one.name for side in "lr" for one in (bone[bones[f"shin_{side}"]], *bone[bones[f"shin_{side}"]].children_recursive)})
        return (np.array([any(g.group in index for g in v.groups) for v in obj.data.vertices]) if index else np.zeros(len(obj.data.vertices), bool)) & (feet > 0.5)

    @staticmethod
    def _cut(obj, keep, edges):
        import bmesh
        made = bmesh.new()
        mesh = obj.data
        made.from_mesh(mesh)
        made.verts.ensure_lookup_table()
        bmesh.ops.delete(made, geom=[v for v in made.verts if not keep[v.index]], context="VERTS")
        inverse = obj.matrix_local.inverted()
        for axis, sign, where, over in edges:   # (which axis, which way is up, how far, whether what is over that goes)
            way, at = Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.0, 0.0))
            way[axis], at[axis] = sign * over, sign * where
            bmesh.ops.bisect_plane(made, geom=[*made.verts, *made.edges, *made.faces], plane_co=inverse @ at,
                                   plane_no=(obj.matrix_local.to_3x3().transposed() @ way).normalized(), clear_outer=True)
        made.to_mesh(mesh)
        made.free()

    def show(self, used, force=False):
        if used == self.shown and not force:
            return False
        self.shown = used
        self.obj.hide_viewport = self.obj.hide_render = not used
        if self.sunk is not None:
            self.sunk.strength = self.DEEP if used else 0.0
        return True

    def remove(self):
        if self.sunk is not None:
            self.body.modifiers.remove(self.sunk)
        mesh = self.obj.data
        bpy.data.objects.remove(self.obj)
        bpy.data.meshes.remove(mesh)
