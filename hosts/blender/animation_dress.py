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

from animation_coat import SIDES, SLEEVE, UP, Coat, Line, _about, _mix, _places, _put, _unsmoothed, ease, faces, frame_of, made_at, zipper
from animation_doll import WEAR_LONG

RINGS, LEG, TIE = 7, 8, 8
LAYER = "assetloom_under_layer"
STIFF = r"armou?r\w*|plates?|metal|steel|\w*holsters?|guards?|pads?|greaves?|bracers?|vambraces?|rings?|brace|cast|chain"      # does not fall together
WORDS = {
    "socks": r"(?:socks?|anklets)",
    "gloves": r"(?:gloves?|mittens?|gauntlets?)",
    "shoes": r"\w*(?:shoes?|sneakers?|boots?|sandals?|pumps|loafers?|slippers?|trainers|heels|flats|oxfords?|stilettos?|flip ?flops?)",
    "dress": r"\w*(?:dress|gown|tunic|nightie|robe|kimono|yukata|negligee|chemise)",
    "skirt": r"(?:\w*skirt|kilt|sarong)",
    "pants": r"\w*(?:pants?|jeans?|trousers|shorts|leggings?|slacks|joggers|chinos|capris?|bottoms?)",
    "shirt": r"\w*(?:shirt|tee|top|blouse|sweater|hoodie|pullover|tank|polo|jumper|turtleneck|camisole|vest|jersey)",
}
STAYS = r"\w*(?:underwear|underpants|panty|panties|thong|bra|bralette|brassi?ere?s?|lingerie|briefs|boxers?|bikini|swimsuit|petticoat|corset)"
WHOLE = r"\w*(?:bodysuit|jumpsuit|overalls?|onesie|catsuit|romper|dungarees|unitard|suit)"


OTHER = r"(?:belts?|sash|necklaces?|scarf|scarves|chokers?|collars?|bracelets?|stockings?|holsters?|harness)"       # see animation_worn


def words(name):
    return re.sub(r"[_\W\d]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)).lower()


def kind_of(name):
    """One of WORDS, "stays" (underwear), "whole" (one piece), or None. The last word that says something counts."""
    return None if (kind := _said(name)) == "other" else kind


def _said(name):
    name, found = words(name), []
    for kind, known in (*WORDS.items(), ("stays", STAYS), ("whole", WHOLE), ("other", OTHER)):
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


COVERS = {"top": {"shirt", "dress", "suit", "closed", "piece"}, "bottom": {"pants", "skirt", "dress", "suit", "belt", "piece"}, "feet": {"shoes", "socks"}}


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
    named, tall = called(obj), max(obj.dimensions)
    if tall < 0.20 and named not in ("shoes", "socks", "gloves"):       # a belt, a jewel, a button
        return None, ""
    if share["head"] > 0.3 or re.search(r"\b(?:hair\w*|eye\w*|lash\w*|brows?|beard)\b", words(obj.name)):
        return None, ""
    if named == "stays":
        return "underwear", "is underwear, which AssetLoom leaves on"
    if named == "whole":
        return ("suit", "") if share["trunk"] > 0.1 else (None, "")
    if named == "socks":
        return ("socks", "") if share["feet"] > 0.1 and share["legs"] + share["feet"] > 0.97 else (None, "")
    if named == "gloves":
        return ("gloves", "") if share["arms"] > 0.97 else (None, "")
    if share["feet"] > 0.35:
        return ("shoes", "") if share["feet"] + share["legs"] > 0.97 else (None, "")
    if named == "shoes":                        # boots: most of it can be on the shins
        return ("shoes", "") if share["feet"] > 0.1 and share["legs"] + share["feet"] > 0.97 else (None, "")
    if share["arms"] > 0.97:     # bracelets
        return None, ""
    upper, lower = share["arms"] + share["trunk"], share["legs"]
    if _said(obj.name) == "other" or named is None and _said(str(obj.get("assetloom_worn", ""))) == "other":
        return None, ""
    if named in ("shirt", "dress") and share["feet"] < 0.3:
        return "suit" if named == "shirt" and between_legs(rig, obj, bones) else named, ""
    if named in ("pants", "skirt") and (lower > 0.1 or named == "skirt") and share["arms"] < 0.02:
        return named, ""
    kind = _by_shape(obj, rig, bones, share) if named is None and share["feet"] < 0.05 else None
    return "suit" if kind == "shirt" and between_legs(rig, obj, bones) else kind, ""


def called(obj):
    """What its name says it is, or else the name of the item it came with ("Coco Mini Mesh" of the Coco Mini Dress)."""
    said = _said(obj.name) or _said(str(obj.get("assetloom_worn", "")))
    return None if said == "other" else said


def below_hips(rig, obj, bones):
    """Whether something for the trunk also covers some of the hips."""
    place, cloth = np.array(rig.matrix_world), _put(np.array(obj.matrix_world), np.array([v.co for v in obj.data.vertices]))
    hips, knees = (np.mean([_put(place, np.array(rig.data.bones[bones[f"{role}_{side}"]].head_local)[None])[0] for side in "lr"], 0) for role in ("thigh", "shin"))
    return float(np.percentile(cloth[:, 2], 2)) < hips[2] + 0.06 * (hips[2] - knees[2])


def between_legs(rig, obj, bones):
    """Whether it is closed between the legs, as a leotard: it can't go over the head then."""
    place = np.array(rig.matrix_world)
    joint = lambda role: _put(place, np.array(rig.data.bones[bones[role]].head_local)[None])[0]      # noqa: E731
    hips, (_, left, ahead) = (joint("thigh_l") + joint("thigh_r")) / 2, frame_of(rig, bones)
    near = made_at(obj) - hips
    room = 0.10 * float(np.linalg.norm(joint("thigh_l") - joint("foot_l")))
    return bool(((np.abs(near @ left) < 0.02) & (near[:, 2] < -0.1 * room) & (near[:, 2] > -2.0 * room) & (np.abs(near @ ahead) < 0.5 * room)).any())


def _by_shape(obj, rig, bones, share):
    """What something is that no name tells about: it has to go all around the body, and to be as long as clothes are."""
    place, cloth = np.array(rig.matrix_world), _put(np.array(obj.matrix_world), np.array([v.co for v in obj.data.vertices]))
    joint = lambda role: _put(place, np.array(rig.data.bones[bones[role]].head_local)[None])[0]      # noqa: E731
    left, right, hips, knees = joint("upper_arm_l"), joint("upper_arm_r"), (joint("thigh_l") + joint("thigh_r")) / 2, (joint("shin_l") + joint("shin_r")) / 2
    across, H = (left - right) / np.linalg.norm(left - right), left[2] - min(joint("foot_l")[2], joint("foot_r")[2])
    low, high = np.percentile(cloth[:, 2], (1, 99))
    if high - low < 0.22 * H:
        return None
    upper = high > hips[2] + 0.6 * (left[2] - hips[2])
    for level in (np.linspace(low, high, 7)[1:-1] if not upper else np.linspace(max(low, hips[2]), hips[2] + 0.55 * (left[2] - hips[2]), 4)):
        near = cloth[(np.abs(cloth[:, 2] - level) < 0.03) & (np.abs((cloth - hips) @ across) < 0.25)]
        if len({int(one) for one in (np.arctan2(near[:, 1] - hips[1], near[:, 0] - hips[0]) + math.pi) / (math.tau / 12)}) < 10:
            return None
    thigh = cloth[np.abs(cloth[:, 2] - (hips[2] * 0.6 + knees[2] * 0.4)) < 0.03]
    parted = len(thigh) > 20 and float(np.mean(np.abs((thigh - hips) @ across) < 0.02)) < 0.01      # one tube for each leg
    if upper:
        return "suit" if parted else "dress" if low < hips[2] - 0.10 * H else "shirt"
    return "pants" if parted else "skirt" if low < hips[2] - 0.05 * H else None


class Garment(Coat):
    """`kind`: a key of WORDS."""
    opens = False
    anchor = "ring6"
    flat = 0.22

    def __init__(self, rig, name, objects, bones, kind):
        self.kind, self.way = kind, type(self).way
        self.stiff = bool(re.search(rf"\b(?:{STIFF})\b", words(f"{objects[0].name} {objects[0].get('assetloom_worn', '')}")))
        if self.stiff:
            self.flat = max(self.flat, 0.7)
        self.long = WEAR_LONG.get(f"{kind}-{self.way}", WEAR_LONG[kind])
        foot = rig.matrix_world @ rig.data.bones[bones["foot_l"]].head_local
        self.ankle = foot.z - rig.matrix_world.translation.z
        self.objects, self.rig, self.bones = objects, rig, bones
        below = self._shares([self._below("thigh_l") | self._below("thigh_r")]).ravel()
        self.tied = ties(rig, objects[0], bones) if kind in ("dress", "shirt") else None
        self.legged = kind == "pants" or kind == "suit" and float(np.mean(below > 0.5)) > 0.12
        super().__init__(rig, name, objects, bones, None if self.tied else opening(rig, objects, bones, kind))

    def comes(self, way):
        """ "over" the head, or "down" off the shoulders, or "up" from the ground. All have the same bones, each binds the cloth to them in its own way."""
        if self.kind in ("dress", "shirt") and way in WAYS and way != self.way:
            self.way, self.bound, self.__class__ = way, None, WAYS[way]

    def _names(self):
        return [f"ring{k}" for k in range(RINGS)] + [f"sleeve{k}_{side}" for side, _ in SIDES for k in range(SLEEVE)] + (
            [f"tie{k}_{side}" for side, _ in SIDES for k in range(TIE)] if self.tied else []) + self._part_names()

    def _part_names(self):
        return [f"part{k}_{side}" for side, _ in SIDES for k in range(RINGS)] if self.zipped else []

    def _opens(self, obj):
        """Where its neck can be untied: behind the neck, in the middle."""
        if self.zipped:
            return super()._opens(obj)
        if not self.tied:
            return None
        middle, left, ahead = frame_of(self.rig, self.bones)
        rest = made_at(obj) - middle
        return rest, rest @ left, (np.abs(rest @ left) < 0.06) & (rest @ ahead < self.tied["neck"]) & (rest[:, 2] > self.tied["above"])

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

    def _bound_more(self):
        self.ground = self._floor()

    def _floor(self):
        """What it can't hang lower than."""
        return min(self._joint(f"foot_{side}")[2] for side in "lr") - self.ankle

    def _hanging(self, hand, face, floor=None):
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
            if floor is not None:               # a long one gathers on the ground
                put[2, 3] = max(put[2, 3], floor + 0.02 + 0.01 * k)
            made[f"ring{k}"] = put @ _about(np.zeros(3), turn) @ squeeze @ move
        self._hang_limbs(made, turn, floor)
        return made

    def _hang_limbs(self, made, turn, floor=None):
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

    def _middle_of(self, name):
        """What goes in a line while this part turns: for a piece of a leg or a sleeve its own middle, or it would swing around the collar."""
        for start, limbs in (("leg", getattr(self, "leg", None)), ("sleeve", getattr(self, "arm", None))):
            if name.startswith(start) and limbs:
                return limbs[name[-1]][int(name[len(start):-2])][:3, 3]
        return self.bound["collar"]

    def _to_hand(self, made, tau, hand, face, share, when):
        self.near = float(ease(tau / 0.5)) * (1.0 - share)
        if share > 0.0:
            held = self._hanging(hand, face, self.ground)
            around = np.eye(4)                  # in front of the body, not through it
            around[:3, 3] = np.array((math.cos(face), math.sin(face), 0.0)) * 0.20 * math.sin(math.pi * share)
            made = {name: around @ _mix(one, held[name], share, self._middle_of(name)) for name, one in made.items()}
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
        return [f"ring{k}" for k in range(RINGS)] + ([f"leg{k}_{side}" for side, _ in SIDES for k in range(LEG)] if self.legged else []) + self._part_names()

    def _leg(self, side):
        joints = [self._joint(f"{role}_{side}") for role in ("thigh", "shin", "foot")]
        return Line([*joints, joints[-1] - UP * 0.05], self.bound_ahead)

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        self.bound_ahead = ahead
        crotch = (self._joint("thigh_l") + self._joint("thigh_r")) / 2
        if not self.legged:
            found = self._rings(cloth, cloth[:, 2].min(), cloth[:, 2].max())
            return found / np.maximum(1e-9, found.sum(1))[:, None]
        low = crotch[2] - 0.10
        shares, parts, self.stops = self._shares([self._below(f"thigh_{side}") for side, _ in SIDES]), [], {}
        across = (cloth - crotch) @ left
        nearer = np.where(np.abs(shares[:, 0] - shares[:, 1]) > 0.02, shares[:, 0] - shares[:, 1], across)
        for n, (side, sign) in enumerate(SIDES):        # by its weights, not by where it is: the legs can cross
            line = self._leg(side)
            far = line.at[::2][np.argmin(((cloth[:, None, :] - line.points[None, ::2, :]) ** 2).sum(2), 1)]
            share = ease((far - 0.03) / 0.10) * ((shares.sum(1) > 0.02) & (sign * nearer > 0.0))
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
        if self.legged:
            self.leg = {side: [self._leg(side).frame(along).copy() for along in self.stops[side]] for side, _ in SIDES}
        self.hips = np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones["pelvis"]].matrix)
        self.stand = {side: self._joint(f"foot_{side}") for side in "lr"}
        self.ground = self._floor()

    def _hang_limbs(self, made, turn, floor=None):
        if not self.legged:
            return
        roll = _about(np.zeros(3), turn)[:3, :3] @ self.bound["ahead"]
        for side, _ in SIDES:
            top = _put(made["ring1"], self.leg[side][0][:3, 3][None])[0]
            first = self.stops[side][0]
            top = top + UP * first
            line = Line([top, top - UP * 0.4, top - UP * 0.8, top - UP * 0.9], roll)
            room = 9.0 if floor is None else top[2] - floor - 0.06
            if room < self.stops[side][-1]:     # the legs fold where they reach the ground
                room = max(0.12, room)
                line = Line([top, top - UP * room, top - UP * room + roll * 0.05, top + roll * 0.05 + UP * 0.3], roll)
            for k in range(LEG):
                made[f"leg{k}_{side}"] = line.frame(self.stops[side][k]) @ np.linalg.inv(self.leg[side][k])

    def coming_off(self, tau, hand, face, side="r"):
        made, down = self._down(tau)
        return self._to_hand(made, tau, hand, face, float(ease((tau - 3.75) / 1.1)), 3.7), down

    ROOM = 0.0                                  # how much it is pulled away in front, to get over the chest

    def _gone_down(self, tau):
        return float(ease((tau - 0.6) / 1.2))

    def _down(self, tau):
        """Down over the legs to the ground, where it steps out of it, and then up to the front."""
        bound, down = self.bound, self._gone_down(tau)
        worn = np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones["pelvis"]].matrix) @ np.linalg.inv(self.hips)
        between = (self.stand["l"] + self.stand["r"]) / 2
        gap, made = 0.011 if self.legged or not self.stiff else 0.45 * float(self.levels[1] - self.levels[0]), {}
        under = LEG * gap if self.legged else 0.0
        legs_, was, now = self.legged, np.zeros(3), np.zeros(3)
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
                made[f"leg{k}_{one}"] = _mix(there, turn @ inverse, float(ease((down - 0.72) / 0.28)), self._middle_of(f"leg{k}_{one}"))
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
            level_ = _mix(follow, np.eye(4), down, self.bound["collar"])
            level_[:3, 3] = goal - level_[:3, :3] @ middle
            wide = np.eye(4)
            wide[:3, :3] *= 1.0 + 0.10 * down + 0.04 * float(ease(tau / 0.6)) * (1.0 - down)
            wide[:3, :3] += np.outer(bound["ahead"], bound["ahead"]) * self.ROOM * float(ease((tau - 0.3) / 0.35)) * (1.0 - float(ease(down / 0.6)))
            wide[:3, 3] = middle - wide[:3, :3] @ middle
            made[f"ring{k}"] = level_ @ wide
        return made, down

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


class Suit(Pants):
    """In one piece: first the arms come out of it, then it goes down like pants."""
    FIRST = 1.6                                 # seconds for the arms, as in animation_doll
    ROOM = 0.35
    SLIDES, LETS = (0.5, 1.2), (1.2, 0.7)       # when a sleeve begins to go down the arm, and hangs from the cloth, and how long that takes

    def _names(self):
        parts = self._part_names()              # in the order of `_weights`, which knows nothing of these
        return [name for name in super()._names() if name not in parts] + [f"sleeve{k}_{side}" for side, _ in SIDES for k in range(SLEEVE)] + parts

    _grip_point = Garment._grip_point

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        arms = self._shares([self._below(f"upper_arm_{side}") for side, _ in SIDES])
        sleeves, parts = {}, []
        for n, (side, _) in enumerate(SIDES):
            part, sleeves[side] = self._along(cloth, arms[:, n], lines[side], SLEEVE)
            parts.append(part)
        found = super()._weights(np.where(cloth[:, 2:] > middle[2] + 0.02, (*middle[:2], middle[2] + 0.02), cloth), middle, ahead, left, joints, lines)
        self.cuffs, self.sleeves_at, self.stops = self.stops if self.legged else {}, sleeves, sleeves
        found = np.concatenate([found * np.clip(1.0 - arms.sum(1), 0.0, 1.0)[:, None], *parts], 1)
        return found / np.maximum(1e-9, found.sum(1))[:, None]

    def _bound_more(self):
        self.stops = self.cuffs                 # those of the legs, from here on
        super()._bound_more()
        self.arm = {side: [self.bound["lines"][side].frame(along).copy() for along in self.sleeves_at[side]] for side, _ in SIDES}

    def _hang_sleeves(self, made, roll, floor=None):
        """Empty sleeves, from the sides of the top."""
        for side, _ in SIDES:
            top = _put(made[self.anchor], self.bound["joints"][side][None])[0]
            room = 0.9 if floor is None else min(0.9, max(0.08, top[2] - floor - 0.03))
            line = Line([top, top - UP * room * 0.4, top - UP * room * 0.8, top - UP * room], roll)
            for k, along in enumerate(self.sleeves_at[side]):
                yield f"sleeve{k}_{side}", line.frame(along) @ np.linalg.inv(self.arm[side][k])

    def _hang_limbs(self, made, turn, floor=None):
        super()._hang_limbs(made, turn, floor)
        made.update(dict(self._hang_sleeves(made, _about(np.zeros(3), turn)[:3, :3] @ self.bound["ahead"], floor)))

    def coming_off(self, tau, hand, face, side="r"):
        later = max(0.0, tau - self.FIRST)
        made, down = self._down(later)
        loose, slid = 0.10 * float(ease(tau / 0.6)), float(ease((tau - self.SLIDES[0]) / self.SLIDES[1]))
        chest = self._chest() @ np.linalg.inv(self.bound["chest"])
        for k in range(RINGS):                  # until it goes down the top goes with the chest
            made[f"ring{k}"] = _mix(chest if k > RINGS // 2 else made[f"ring{k}"], made[f"ring{k}"], float(ease(later / 0.5)), self.bound["collar"])
        hang = dict(self._hang_sleeves(made, self.bound["ahead"], self.ground))
        drop = float(ease((tau - self.LETS[0]) / self.LETS[1]))
        for one, _ in SIDES:
            line = self._line(one)
            far = slid * (line.hand + 0.06)
            for k, along in enumerate(self.sleeves_at[one]):
                on = line.frame(along + far) @ np.diag((1.0 + loose,) * 3 + (1.0,)) @ np.linalg.inv(self.arm[one][k])
                made[f"sleeve{k}_{one}"] = _mix(on, hang[f"sleeve{k}_{one}"], drop, self._middle_of(f"sleeve{k}_{one}"))
        made = self._to_hand(made, later, hand, face, float(ease((later - 3.75) / 1.1)), 3.7)
        self.near = float(ease(tau / 0.5)) * (1.0 - float(ease((later - 3.75) / 1.1)))
        return made, max(down, slid)

    def hands(self, tau, side, joints, ahead, right, H):
        found, free = super().hands(tau, side, joints, ahead, right, H)
        chest, hips = joints["chest"], joints["pelvis"]
        for one, way in found.items():
            out = right if one == "r" else -right
            collar = chest + out * 0.10 * H + ahead * 0.09 * H + UP * 0.05 * H, UP * 0.6 - out * 0.6, ahead
            beside = hips + out * 0.17 * H + ahead * 0.02 * H + UP * 0.02 * H, ahead * 0.3 - UP * 0.9, out
            found[one] = [(0.0, 0.1, collar), (0.5, 0.7, beside)] + [(when + self.FIRST, over, goal) for when, over, goal in way[1:]]
        return found, free + self.FIRST


class Shoes(Garment):
    anchor = "shoe_r"
    flat = 1.0
    TIMES = {"l": (0.2, 1.05), "r": (2.5, 3.35)}        # the foot goes up, and the shoe begins to come off

    def _names(self):
        return ["shoe_l", "shoe_r"]

    def _pinch(self, side):
        """Empty socks and gloves fall together."""
        return np.eye(4)

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        shares = self._shares([self._below(f"shin_{side}") for side, _ in SIDES])
        mine = shares[:, 0] >= shares[:, 1]
        return np.stack([mine, ~mine], 1).astype(float)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        self.heels = {}
        for n, (side, _) in enumerate(SIDES):
            one = cloth[weights[:, n] > 0.5]
            one = one if len(one) else cloth    # only one of them is there
            back = one[(one @ ahead) < np.percentile(one @ ahead, 25)]
            self.heels[side] = np.array((*back.mean(0)[:2], back[:, 2].max()))      # the top of the heel
        return self.heels["r"]

    def _held_at(self, name):
        return self.heels[name[-1]]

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
            made[f"shoe_{side}"] = put @ _about(np.zeros(3), turn) @ nose @ self._pinch(side) @ back
        return made

    def _flat(self):
        """Next to each other on their soles, looking ahead."""
        bound, made = self.bound, {}
        turn = -math.atan2(bound["ahead"][1], bound["ahead"][0])
        for side, sign in SIDES:
            mine = bound["points"][self.copy_side == (0 if side == "l" else 1)]
            mine = mine if len(mine) else bound["points"]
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
            now = _mix(now, there, float(ease((tau - begins - 0.45) / 0.5)), self.heels[one])
            made[f"shoe_{one}"] = _mix(now, held[f"shoe_{one}"], float(ease((tau - 4.5) / 0.8)), self.heels[one])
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


class Socks(Shoes):
    flat = 0.3

    def _pinch(self, side):
        left = self.bound["left"]
        made = np.eye(4)
        made[:3, :3] -= 0.55 * np.outer(left, left)
        return made


class Gloves(Shoes):
    """The one hand pulls the glove off the other at its fingertips. The heels are the fingertips here."""
    anchor = "shoe_r"
    flat = 0.45
    TIMES = {"l": (0.2, 0.95), "r": (1.9, 2.65)}

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        shares = self._shares([self._below(f"upper_arm_{side}") for side, _ in SIDES])
        mine = shares[:, 0] >= shares[:, 1]
        return np.stack([mine, ~mine], 1).astype(float)

    def _along_hand(self, side):
        way = self._joint(f"hand_{side}", True) - self._joint(f"forearm_{side}")
        return way / np.linalg.norm(way)

    def _grip_point(self, cloth, middle, ahead, left, weights):
        self.heels, self.ways = {}, {}
        for n, (side, _) in enumerate(SIDES):
            one, way = cloth[weights[:, n] > 0.5], self._along_hand(side)
            one = one if len(one) else cloth
            tips = one[(one @ way) > np.percentile(one @ way, 97)]
            self.heels[side], self.ways[side] = tips.mean(0), way
        return self.heels["r"]

    def _foot(self, side):
        return np.array(self.rig.matrix_world @ self.rig.pose.bones[self.bones[f"hand_{side}"]].matrix)

    def _turned(self, side, to):
        """Its length from the cuff to the tips goes that way then."""
        made = np.eye(4)
        made[:3, :3] = np.array(Vector(self.ways[side]).rotation_difference(Vector(to)).to_matrix())
        back = np.eye(4)
        back[:3, 3] = -self.heels[side]
        return made @ back

    def _hanging(self, hand, face):
        across, made = np.array((-math.sin(face), math.cos(face), 0.0)), {}
        for side, sign in SIDES:
            put = np.eye(4)
            put[:3, 3] = np.asarray(hand, float) + across * sign * 0.012 - UP * 0.01
            made[f"shoe_{side}"] = put @ self._turned(side, UP)           # held at the fingers, the cuffs hang down
        return made

    def _flat(self):
        made, cloth = {}, self.bound["points"]
        for n, (side, sign) in enumerate(SIDES):
            turn = self._turned(side, (-1.0, 0.0, 0.0))
            lies = _put(turn, cloth[self.copy_side == n] if (self.copy_side == n).any() else cloth)
            put = np.eye(4)
            put[:3, 3] = -(lies.max(0) + lies.min(0)) / 2 + np.array((0.0, sign * 0.07, 0.0))
            put[2, 3] = -lies[:, 2].min()
            made[f"shoe_{side}"] = put @ turn
        return made

    def coming_off(self, tau, hand, face, side="r"):
        made, held, offs = {}, self._hanging(hand, face), []
        other = "l" if side == "r" else "r"
        palms = {side: np.asarray(hand, float), other: np.array(self._joint(f"hand_{other}", True))}
        for one, taker, (_, begins) in ((other, side, self.TIMES["l"]), (side, other, self.TIMES["r"])):
            on = self._foot(one) @ np.linalg.inv(self.foot[one])
            off = float(ease((tau - begins) / 0.6))
            pulled = np.eye(4)
            pulled[:3, 3] = on[:3, :3] @ self.ways[one] * 0.20 * off
            now = pulled @ on
            there = np.eye(4)
            there[:3, :3] = held[f"shoe_{one}"][:3, :3]
            there[:3, 3] = palms[taker] - there[:3, :3] @ self.heels[one]
            now = _mix(now, there, float(ease((tau - begins - 0.5) / 0.45)), self.heels[one])
            made[f"shoe_{one}"] = _mix(now, held[f"shoe_{one}"], float(ease((tau - 3.5) / 0.6)), self.heels[one])
            offs.append(off)
        return made, max(offs)

    def hands(self, tau, side, joints, ahead, right, H):
        hips, chest, found = joints["pelvis"], joints["chest"], {}
        front = hips * 0.45 + chest * 0.55 + ahead * 0.20 * H
        for one in "lr":
            out = right if one == "r" else -right
            held = hips + ahead * 0.17 * H + out * 0.14 * H + UP * 0.10 * H, ahead * 0.8 - out * 0.3 + UP * 0.2, out * 0.6 + UP * 0.6
            shown = front + out * 0.07 * H, ahead * 0.35 - out * 0.9, ahead * 0.8 + UP * 0.5           # its fingers look to the other hand
            takes = front - out * 0.035 * H, -out * 0.9 + ahead * 0.3, ahead * 0.6 + UP * 0.7
            pulls = front + out * 0.15 * H, -out * 0.9 + ahead * 0.3, ahead * 0.6 + UP * 0.7
            if one == side:                     # takes the glove of the other one, then gives its own
                found[one] = [(0.0, 0.1, takes), (0.95, 0.6, pulls), (1.75, 0.5, shown), (3.3, 0.7, held)]
            else:
                found[one] = [(0.0, 0.1, shown), (1.75, 0.6, takes), (2.65, 0.6, pulls), (3.3, 0.6, (held[0] - out * 0.22 * H, held[1], held[2]))]
        return found, 4.1


class Falling(Suit):
    """A dress or a top off the shoulders: it drops to the ground by itself, and the body steps out of it."""
    FIRST = 0.4
    SLIDES, LETS = (0.55, 0.75), (1.1, 0.45)

    def _gone_down(self, tau):
        x = min(1.0, max(0.0, (tau - 0.95) / 0.75))
        return x * x * (1.6 - 0.6 * x)          # faster and faster

    def hands(self, tau, side, joints, ahead, right, H):
        found, free = super().hands(tau, side, joints, ahead, right, H)
        for one, way in found.items():
            out = right if one == "r" else -right
            shoulder = joints[f"upper_arm_{one}"]
            on = shoulder - out * 0.02 * H + ahead * 0.07 * H + UP * 0.02 * H, UP * 0.7 - out * 0.5, ahead
            off = shoulder + out * 0.07 * H + ahead * 0.06 * H - UP * 0.10 * H, UP * 0.3 + out * 0.3 + ahead * 0.4, out
            beside = joints["pelvis"] + out * 0.20 * H + ahead * 0.03 * H + UP * 0.01 * H, ahead * 0.3 - UP * 0.9, out
            feet = (joints["foot_l"] + joints["foot_r"]) / 2
            if self.bound is not None:
                feet = (self.stand["l"] + self.stand["r"]) / 2
            low = feet + out * 0.10 * H + ahead * 0.05 * H + UP * 0.10 * H, ahead * 0.3 - UP * 0.9, out
            found[one] = [(0.0, 0.1, on), (0.5, 0.45, off), (0.95, 0.5, beside), (self.FIRST + 2.9, 0.8, low)] + way[4:]
        return found, free

    @staticmethod
    def suits(rig, obj, bones, kind):
        """Whether this one comes off that way by itself: nothing holds it at the neck or around the shoulders."""
        if re.search(r"\b(?:\w*robe|kimono|yukata)\b", words(f"{obj.name} {obj.get('assetloom_worn', '')}")):
            return True
        found = straps(rig, obj, bones)
        return found["strap"] == 0.0 or found["strap"] < 0.06 and found["neck"] > 0.6


def straps(rig, obj, bones):
    """Of something worn on the trunk, as it was made: how wide it is over a shoulder in meters, and how wide its neck is open,
    as a share of the way between the shoulders."""
    bone, place = rig.data.bones, np.array(rig.matrix_world)
    joint = lambda role: _put(place, np.array(bone[bones[role]].head_local)[None])[0]      # noqa: E731
    left, right = joint("upper_arm_l"), joint("upper_arm_r")
    wide = float(np.linalg.norm(left - right))
    across = (left - right) / max(1e-9, wide)
    ahead = np.cross(across, UP)
    cloth = _put(np.array(obj.matrix_world), np.array([v.co for v in obj.data.vertices])) - (left + right) / 2
    edges = np.array([edge.vertices[:] for edge in obj.data.edges])
    cloth = np.concatenate([cloth, (cloth[edges[:, 0]] + cloth[edges[:, 1]]) / 2])      # a thin strap has few points
    at, over = cloth @ across, (cloth[:, 2] > 0.005) & (np.abs(cloth @ ahead) < 0.045)     # on top of the shoulder, not the neckline at the back
    widths, inner = [], []
    for sign in (1, -1):
        mine = at[over & (at * sign > 0) & (at * sign < wide / 2 + 0.02)] * sign
        if len(mine) < 3:
            return {"strap": 0.0, "neck": 1.0}
        widths.append(float(mine.max() - mine.min()))
        inner.append(float(mine.min()))
    return {"strap": min(widths), "neck": 2 * min(inner) / wide}


def ties(rig, obj, bones):
    """Of a halter: {"neck": how far ahead the middle of the neck is, "above": what is higher than this at the back belongs to
    the strap}, from the middle between the shoulders. None when nothing but the cloth itself holds it at the neck."""
    middle, left, ahead = frame_of(rig, bones)
    cloth = made_at(obj) - middle
    edges = np.array([edge.vertices[:] for edge in obj.data.edges])
    dense = np.concatenate([cloth, (cloth[edges[:, 0]] + cloth[edges[:, 1]]) / 2])
    neck = float((_put(np.array(rig.matrix_world), np.array(rig.data.bones[bones["head"]].head_local)[None])[0] - middle) @ ahead)
    behind = np.sort(dense[(dense @ ahead < neck - 0.045) & (np.abs(dense @ left) < 0.08)][:, 2])
    if not len(behind) or behind[-1] < 0.05:
        return None                             # nothing goes around the neck
    gaps = np.diff(behind)
    wide = np.flatnonzero((gaps > 0.03) & (behind[1:] > -0.12))
    if not len(wide):
        return None                             # it covers the back up to the neck
    above = float(behind[wide[0]] + gaps[wide[0]] / 2)
    beside = np.abs(dense @ left)
    wide_ = float(np.linalg.norm(np.diff([_put(np.array(rig.matrix_world), np.array(rig.data.bones[bones[f"upper_arm_{side}"]].head_local)[None])[0] for side in "lr"], axis=0)))
    if ((beside > wide_ / 2 - 0.02) & (dense[:, 2] > 0.0)).any():
        return None                             # something holds it on the shoulders too
    return {"neck": neck, "above": above}


class Halter:
    """First its neck is untied, with both hands behind the neck. For the two ways in which it then goes down and up."""
    UNTIES = 2.4                                # seconds, as in animation_doll
    later = 0.95

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        found = super()._weights(cloth, middle, ahead, left, joints, lines)
        place = {name: number for number, name in enumerate(self.names)}
        rest = cloth - middle
        across, deep, high = rest @ left, rest @ ahead - self.tied["neck"], rest[:, 2]
        behind = (deep < 0.0) & (high > self.tied["above"]) & (np.abs(across) < 0.11)       # not the edge of the cloth under the arms
        share = np.where(behind, 1.0, ease((high + 0.03) / 0.05))
        self.tie, self.tie_at, shares = {}, {}, np.zeros((len(cloth), len(self.names)))
        around = np.arctan2(np.abs(across), -deep)          # 0 at the nape, half a turn in front
        for side, sign in SIDES:
            strap = (share > 0.5) & (sign * across > -0.005)
            base = strap & (high < 0.03) & (deep > 0.0)
            base = base if base.any() else strap & (around > 0.6 * around[strap].max())
            way = [rest[base].mean(0)]
            for low, top in ((1.2, 2.2), (0.5, 1.2), (0.0, 0.5)):
                here = strap & (around >= low) & (around < top) & (high > 0.02)
                way.append(rest[here].mean(0) if here.any() else way[-1] * 0.5 + (UP * (high[strap].max() - 0.02) + ahead * (self.tied["neck"] - 0.07)) * 0.5)
            self.tie[side] = [point + middle for point in way]
            line = self._strap(side, 0.0, 0.0)
            on = (line.at > -0.02) & (line.at < line.hand + 0.35)       # its ends hang down behind
            along = line.at[on][np.argmin(((cloth[strap][:, None, :] - line.points[on][None]) ** 2).sum(2), 1)]
            stops = self.tie_at[side] = np.linspace(0.0, max(line.hand, float(along.max())), TIE)
            at, half = np.interp(along, stops, np.arange(TIE)), ease(0.5 + sign * across[strap] / 0.08)
            half = np.where(deep[strap] < 0.0, (across[strap] >= 0.0) == (sign > 0.0), half)
            for k in range(TIE):
                shares[strap, place[f"tie{k}_{side}"]] = half * np.clip(1.0 - np.abs(at - k), 0.0, 1.0)
        found = np.pad(found, ((0, 0), (0, len(self.names) - found.shape[1])))
        whole = shares.sum(1)
        shares = shares / np.maximum(1e-9, whole)[:, None]
        share = (share * (whole > 1e-6))[:, None]
        self.nape = (self.tie["l"][-1] + self.tie["r"][-1]) / 2
        return found * (1.0 - share) + shares * share

    def _grip_point(self, cloth, middle, ahead, left, weights):
        """Where the strap begins, in front: it is open behind the neck."""
        return cloth[np.argmin(((cloth - self.tie["r"][0]) ** 2).sum(1))]

    def _strap(self, side, loose, lies):
        """One half of the strap: around the neck, or untied and fallen to the front. `lies`: on what lies on the ground."""
        tied, sign = self.tie[side], 1.0 if side == "l" else -1.0
        ahead = self.bound_ahead
        out, steps = np.cross(UP, ahead) * sign, [float(np.linalg.norm(b - a)) for a, b in zip(tied, tied[1:])]
        falls = -UP * (1.0 - lies) + ahead * (0.10 + 0.9 * lies) + out * 0.25
        falls /= np.linalg.norm(falls)
        down = [tied[0] + ahead * 0.012 + falls * sum(steps[:k]) for k in range(len(tied))]
        wide = [tied[0] + (out * 0.75 + ahead * 0.55 + UP * 0.35) * sum(steps[:k]) for k in range(len(tied))]
        points = [a * (1.0 - loose) ** 2 + b * 2.0 * loose * (1.0 - loose) + c * loose ** 2 for a, b, c in zip(tied, wide, down)]
        return Line(points, ahead)

    def _straps(self, made, loose, lies=0.0):
        top = made[f"ring{RINGS - 1}"]
        turn, _, more = np.linalg.svd(top[:3, :3])              # only turned: a bone can't be turned inside something that is pressed flat
        stiff = np.eye(4)
        stiff[:3, :3] = turn @ more
        for side, _ in SIDES:
            base = self.tie[side][0][None]
            stiff[:3, 3] = (_put(top, base) - base @ stiff[:3, :3].T)[0]
            was, now = self._strap(side, 0.0, 0.0), self._strap(side, loose, lies)
            for k, along in enumerate(self.tie_at[side]):
                made[f"tie{k}_{side}"] = stiff @ now.frame(along) @ np.linalg.inv(was.frame(along))
        return made

    def _hanging(self, hand, face, floor=None):
        return self._straps(super()._hanging(hand, face, floor), 1.0)

    def coming_off(self, tau, hand, face, side="r"):
        later = max(0.0, tau - self.UNTIES)
        made, off = super().coming_off(later, hand, face, side)
        held = float(ease((later - self.FIRST - 3.75) / 1.1))
        self.near = float(ease((tau - self.later) / 0.5)) * (1.0 - held)
        return self._straps(made, float(ease((tau - 1.45) / 0.85)), self._gone_down(max(0.0, later - self.FIRST)) * (1.0 - held)), off

    def hands(self, tau, side, joints, ahead, right, H):
        found, free = super().hands(max(0.0, tau - self.UNTIES), side, joints, ahead, right, H)
        nape = joints["head"] - ahead * 0.05 * H
        if self.bound is not None:
            nape = self.with_chest(self.nape, joints["chest"], ahead)
        for one, way in found.items():
            out = right if one == "r" else -right
            turned = UP * 0.45 - out * 0.85 - ahead * 0.15, out * 0.35 - ahead * 0.9
            at = lambda away, high: (nape + out * away * H - ahead * 0.020 * H + UP * high * H, *turned)     # noqa: E731
            beside = nape + out * 0.075 * H + ahead * 0.05 * H, UP * 0.6 - out * 0.5 - ahead * 0.4, out
            found[one] = [(0.0, 0.1, at(0.030, 0.0)), (0.65, 0.25, at(0.022, 0.008)), (0.95, 0.25, at(0.034, -0.004)), (1.2, 0.3, at(0.045, 0.0)),
                          (1.5, 0.4, beside)] + [(when + self.UNTIES - (0.5 if not number else 0.0), 0.5 if not number else over, goal)
                                                 for number, (when, over, goal) in enumerate(way)]
        return found, free + self.UNTIES


class Untied(Halter, Falling):
    pass


class Tied(Halter, Suit):
    pass


class Opened:
    """A zipper runs down it, in front or in the back, but not to the end: that is opened first. For the ways in which it goes on
    from there."""
    way, later, ZIP = "zip", 0.4, 2.0           # seconds for the zipper, as in animation_doll
    WIDE = 0.075                                # how far each side goes away at the top, in meters
    CLOSE = 0.55                                # of the room between skin and cloth, while the hands are at the zipper

    def _weights(self, cloth, middle, ahead, left, joints, lines):
        found = super()._weights(cloth, middle, ahead, left, joints, lines)
        found = np.pad(found, ((0, 0), (0, len(self.names) - found.shape[1])))
        was, across, front = frame_of(self.rig, self.bones)         # as it was made: the body can stand bent now
        rest = made_at(self.objects[0]) - was
        near = ease((0.15 - np.abs(rest @ across)) / 0.13) * ease(faces(rest, across, front, self.zipped["face"], rest) / 0.04) * (rest[:, 2] > self.zipped["low"] - 0.02)
        for side, sign in SIDES:
            mine = near * (self.beside == sign)
            for k in range(RINGS):
                found[:, self.names.index(f"part{k}_{side}")] = found[:, k] * mine
        found[:, :RINGS] *= 1.0 - near[:, None]
        return found

    def _parts(self, made, share):
        low = self.bound["zip"][1][2]
        for side, sign in SIDES:
            for k, level in enumerate(self.levels):
                away = np.eye(4)
                away[:3, 3] = self.bound["left"] * sign * self.WIDE * share * min(1.0, max(0.0, (level - low) / (self.levels[-1] - low)))
                made[f"part{k}_{side}"] = made[f"ring{k}"] @ away
        return made

    def _hanging(self, hand, face, floor=None):
        return self._parts(super()._hanging(hand, face, floor), 0.4)

    def coming_off(self, tau, hand, face, side="r"):
        begun = max(0.0, tau - self.ZIP)
        made, off = super().coming_off(begun, hand, face, side)
        held = float(ease((begun - getattr(self, "FIRST", 0.0) - 3.75) / 1.1))
        # close to the body until it goes: with all the room at once a skirt would show the legs under it
        self.near = float(self.CLOSE * ease((tau - self.later) / 0.1 + 0.8) + (1.0 - self.CLOSE) * ease((begun - 0.1) / 0.6)) * (1.0 - held)
        return self._parts(made, float(ease((tau - 0.5) / (self.ZIP - 0.5))) * (1.0 - 0.6 * held)), off

    def hands(self, tau, side, joints, ahead, right, H):
        found, free = super().hands(max(0.0, tau - self.ZIP), side, joints, ahead, right, H)
        if self.bound is not None:
            first = (self.unzips if self.zipped["face"] > 0 else self.unzips_behind)(side, joints["chest"], ahead, right, H)
            found = {one: first[one] + [(when + self.ZIP - 0.1 * (not number), over if number else 0.35, goal)
                                        for number, (when, over, goal) in enumerate(way)] for one, way in found.items()}
        return found, free + self.ZIP


class Zipped(Opened, Suit):
    """The arms come out of it."""
    ZIP = 1.5


class ZippedBehind(Opened, Suit):
    way = "backzip"


class ZippedSkirt(Opened, Pants):
    WIDE, CLOSE = 0.045, 0.75                   # what is tucked into it must not come through


class Unzipped(Opened, Falling):
    """A dress or a top that drops when it is open."""


class ZippedUp(Opened, Suit):
    """And how it goes on again."""


def opening(rig, objects, bones, kind):
    """The zipper that lets this piece out, see `zipper`, or None: it has to begin where the cloth ends, and to be long enough."""
    at, cloth = frame_of(rig, bones)[0][2], made_at(objects[0])
    for face in (1, -1) if kind in ("suit", "dress", "shirt") else (-1,) if kind == "skirt" else ():
        found = zipper(rig, objects, bones, face)
        if found is None:
            continue
        end = min(cloth[:, 2].max() - at, 0.06) if face > 0 else found["neck"]
        long = found["low"] < -0.20 if kind != "skirt" else found["top"] - found["low"] > 0.10
        if long and found["top"] > end - 0.10:
            return found
    return None


def suit(rig, name, objects, bones, kind):
    """With a zipper from the neck to below the chest, it is opened first."""
    found = opening(rig, objects, bones, kind)
    return (Suit if found is None else Zipped if found["face"] > 0 else ZippedBehind)(rig, name, objects, bones, kind)


def skirt(rig, name, objects, bones, kind):
    return (ZippedSkirt if opening(rig, objects, bones, kind) else Pants)(rig, name, objects, bones, kind)


WAYS = {"over": Garment, "down": Falling, "up": Suit, "untie": Untied, "tie": Tied, "unzip": Unzipped, "zipup": ZippedUp}       # a dress or a top, see `Garment.comes`
MAKES = {"closed": Garment, "shirt": Garment, "dress": Garment, "pants": Pants, "skirt": skirt, "shoes": Shoes, "socks": Socks, "gloves": Gloves, "suit": suit}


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
        self.sunk = self.folds = None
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
            obj.modifiers.move(len(obj.modifiers) - 2, 0)       # evened out as it stands: after the bending it would be pulled into the body
            first = next((k for k, m in enumerate(obj.modifiers) if m.type == "SUBSURF"), None)
            if first is not None:
                obj.modifiers.move(len(obj.modifiers) - 1, first)
            for again in (False, True) if part == "bottom" else (False,):      # in a deep bend the skin would come through; folds need it twice
                around = obj.modifiers.new("AssetLoom around the body", "SHRINKWRAP")
                around.target, around.wrap_method = body, "NEAREST_SURFACEPOINT"
                around.wrap_mode, around.offset = ("OUTSIDE", 0.002) if part == "bottom" else ("OUTSIDE_SURFACE", 0.0007)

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
        if self.part == "bottom":
            self._fold(body, inside)

    def _fold(self, body, inside):
        """Where skin lies against skin no cloth gets between it: that skin isn't drawn while the cloth is there."""
        from mathutils.bvhtree import BVHTree
        points, unit = [v.co.copy() for v in body.data.vertices], 1.0 / max(body.matrix_world.to_scale()[0], 1e-9)
        tree, found = BVHTree.FromPolygons(points, [tuple(face.vertices) for face in body.data.polygons]), []
        for at in np.flatnonzero(inside > 0.99).tolist():
            way = body.data.vertices[at].normal
            if tree.ray_cast(points[at] + way * 2e-4 * unit, way, 0.03 * unit)[0] is not None:
                found.append(at)
        if found:
            name = "AssetLoom folds"
            (body.vertex_groups.get(name) or body.vertex_groups.new(name=name)).add(found, 1.0, "REPLACE")
            self.folds = body.modifiers.new(name, "MASK")
            self.folds.vertex_group, self.folds.invert_vertex_group = name, True
            self.folds.show_viewport = self.folds.show_render = False

    def key(self, frame, used):
        """For the saved copy."""
        for path in ("hide_viewport", "hide_render"):
            setattr(self.obj, path, not used)
            self.obj.keyframe_insert(path, frame=frame)
        if self.sunk is not None:
            self.sunk.strength = self.DEEP if used else 0.0
            self.sunk.keyframe_insert("strength", frame=frame)
        if self.folds is not None:
            for path in ("show_viewport", "show_render"):
                setattr(self.folds, path, used)
                self.folds.keyframe_insert(path, frame=frame)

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
        if self.folds is not None:
            self.folds.show_viewport = self.folds.show_render = used
        return True

    def remove(self):
        if self.sunk is not None:
            self.body.modifiers.remove(self.sunk)
        if self.folds is not None:
            self.body.modifiers.remove(self.folds)
        mesh = self.obj.data
        bpy.data.objects.remove(self.obj)
        bpy.data.meshes.remove(mesh)
