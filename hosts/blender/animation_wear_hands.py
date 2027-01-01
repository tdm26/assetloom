"""What one character does with its hat or glasses: when, with which hand, and where the piece is at each moment."""
import math

import numpy as np
from mathutils import Matrix, Vector

import animation_doll as doll
from animation_wear import BACK, DOWN, OFF, ON


def _mixed(a, b, share):
    """A matrix between two others."""
    if share <= 0.0:
        return a
    if share >= 1.0:
        return b
    return a.lerp(b, share)


class Wears:
    def __init__(self, performance):
        self.of = performance
        self.grips, self.known, self._reads = {}, {}, {}

    def cues(self):
        return [cue for cue in self.of.take.cues if cue.enabled and cue.kind == "gesture" and "wear" in cue.live] if self.of.take else []

    def plan(self, name):
        """[(when it begins, what, cue)] of everything that is done with this piece and can be done then."""
        cues = [cue for cue in self.cues() if cue.live["wear"]["piece"] == name]
        if not cues or self.of.doll is None:
            return []
        key = name, self.of.doll.serial, repr([(cue.id, cue.start, cue.duration, cue.live) for cue in cues])
        if key not in self.known:
            if len(self.known) > 16:
                self.known.clear()
            begun = dict(self.of.body(self.of.duration)[1].acts)
            found, state = [], "worn"
            for when, cue in sorted(((begun[cue.id], cue) for cue in cues if cue.id in begun), key=lambda one: one[0]):
                do = cue.live["wear"]["do"]
                after = {("worn", "off"): "hand", ("hand", "on"): "worn", ("hand", "down"): "lies", ("lies", "back"): "worn"}.get((state, do))
                if after:
                    found.append((when, do, cue))
                    state = after
            self.known[key] = found
        return self.known[key]

    # ------------------------------------------------------------ the hands
    def _axes(self, piece):
        """(the rest turn of the head in the world, ahead, where the head's joint is) of the figure as it was made."""
        rig, forward = self.of.preview.rig, self.of._samples[5]
        base = np.array(rig.matrix_world.to_3x3())
        ahead = doll.unit(doll.flat(np.asarray(forward, float)))
        return base @ np.array(rig.data.bones[piece.bone].matrix_local.to_3x3()), ahead

    def grasp(self, piece, side):
        """Where a hand takes it, from the joint of the head, and the way out from there, on the figure at rest. Also how
        far the piece goes on behind that place."""
        key = piece.rig.name, piece.name, side
        if key not in self._reads:
            turn, ahead = self._axes(piece)
            points = piece.points @ turn.T
            out = np.array((ahead[1], -ahead[0], 0.0)) * (1.0 if side == "r" else -1.0)
            way = doll.unit(ahead * 0.72 + out * 0.69)
            low, high = np.percentile(points[:, 2], (1, 99))
            rim = points[points[:, 2] < low + 0.4 * (high - low)] if piece.kind == "hat" else points
            spot = rim[int(np.argmax(rim @ way))]
            self._reads[key] = spot, way, float((points @ way).max() - (points @ way).min())
        return self._reads[key]

    def _around(self, state):
        ahead = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
        return ahead, np.array((ahead[1], -ahead[0], 0.0))

    def _at_head(self, piece, side, pose, state):
        """The hand on the piece while it is on the head: place, fingers, back of the hand."""
        spot, way, _ = self.grasp(piece, side)
        turn = pose.turns["head"] @ self.of.doll._source(state)[2][doll.INDEX["head"]]
        way = turn @ way
        up = turn @ doll.UP
        return pose.joints[doll.INDEX["head"]] + turn @ spot + way * 0.010 * self.of.preview.height, doll.unit(up * 0.9 - way * 0.25), way

    def _before_it(self, piece, side, pose, state):
        """The hand that holds it in front of the body."""
        H, deep = self.of.preview.height, self.grasp(piece, side)[2]
        ahead, right = self._around(state)
        out = right if side == "r" else -right
        place = pose.joints[doll.INDEX["pelvis"]] * 0.6 + pose.joints[doll.INDEX["chest"]] * 0.4
        return place + ahead * min(0.27 * H, 0.10 * H + deep) + out * 0.05 * H, doll.unit(-out * 0.75 + doll.UP * 0.55 + ahead * 0.2), doll.unit(ahead * 0.9 + out * 0.45)

    def _lies(self, piece, cue):
        """Where it lies after it was laid down: as it was made, turned the way the character looked."""
        live = cue.live
        turn, ahead = self._axes(piece)
        face = float(live.get("face", 0.0)) - math.atan2(ahead[1], ahead[0])
        full = doll.yaw(face) @ turn
        points = piece.points @ full.T
        middle = (points.max(0) + points.min(0)) / 2.0
        place = np.asarray(live["wear"]["place"], float) - (middle[0], middle[1], points[:, 2].min())
        matrix = Matrix(full.tolist()).to_4x4()
        matrix.translation = Vector(place)
        return matrix

    def _at_rest(self, piece, side, cue, state):
        """The hand on the piece while it lies somewhere."""
        matrix = self._lies(piece, cue)
        turn, _ = self._axes(piece)
        spot, way, _ = self.grasp(piece, side)
        over = np.array(matrix.to_3x3()) @ np.linalg.inv(turn)
        ahead, _ = self._around(state)
        near = np.array(matrix.translation) + over @ spot
        middle = np.array(matrix @ Vector(piece.points.mean(0)))
        near = middle + (near - middle) * 0.9
        return near + doll.UP * 0.015 * self.of.preview.height, doll.unit(ahead * 0.6 - doll.UP * 0.8), doll.unit(doll.UP * 0.7 + ahead * 0.5)

    def hands(self, time, pieces):
        """`hands` for the doll."""
        found = {}
        for name in {cue.live["wear"]["piece"] for cue in self.cues()}:
            piece, plan = pieces.get((self.of.preview.rig.name, name)), self.plan(name)
            now = max((number for number, one in enumerate(plan) if one[0] <= time), default=None)
            if piece is None or now is None:
                continue
            begun, do, cue = plan[now]
            t, side = time - begun, self.side(plan, now)
            pose, state = self.of.body(time)
            way, weight = [], 1.0               # [(from when on, over how long, the place)]
            head = self._at_head(piece, side, pose, state)
            above = head[0] + doll.UP * 0.07 * self.of.preview.height + head[2] * 0.05 * self.of.preview.height, head[1], head[2]
            held = self._before_it(piece, side, pose, state)
            if do == "off":
                weight = doll.ease(t / 0.75)
                way = [(0, 0, head), (OFF["takes"] + 0.08, 0.35, above), (OFF["takes"] + 0.35, 0.85, held)]
            elif do == "on":
                weight = doll.ease((ON["lets"] + 0.65 - t) / 0.55)
                way = [(0, 0, held), (0.0, 0.85, above), (0.75, 0.50, head)]
            elif do == "down":
                weight = doll.ease((DOWN["lets"] + 0.65 - t) / 0.55)
                way = [(0, 0, held), (0.05, 0.95, self._at_rest(piece, side, cue, state))]
            elif do == "back":
                weight = doll.ease(t / 0.85) * doll.ease((BACK["lets"] + 0.65 - t) / 0.55)
                laid = next(one[2] for one in reversed(plan[:now]) if one[1] == "down")
                way = [(0, 0, self._at_rest(piece, side, laid, state)), (BACK["takes"] + 0.08, 0.95, held), (1.75, 0.75, above), (2.35, 0.50, head)]
            if weight <= 0.0:
                continue
            place, along, back = way[0][2]
            for begins, over, goal in way[1:]:
                share = doll.ease((t - begins) / over)
                place, along, back = (a * (1.0 - share) + b * share for a, b in zip((place, along, back), goal))
            shoulder = pose.joints[doll.INDEX[f"upper_arm_{side}"]]
            far, reach = float(np.linalg.norm(place - shoulder)), 0.42 * self.of.preview.height
            if far > reach:
                place = shoulder + (place - shoulder) * reach / far
            _, right = self._around(state)
            out = right if side == "r" else -right
            found[side] = place, doll.unit(along), doll.unit(back), out - doll.UP * 0.6, weight
        return found

    @staticmethod
    def side(plan, now):
        """The hand that took it keeps it."""
        for _, do, cue in reversed(plan[:now + 1]):
            if do in ("off", "back"):
                return cue.live["wear"].get("hand", "r")
        return "r"

    # ------------------------------------------------------------ the piece
    def _key(self, when):
        return round(when * 1000), self.of.doll.serial, repr(self.of.take.pose)

    def _times(self, plan):
        for when, do, _ in plan:
            if do == "off":
                yield when + OFF["takes"]
            elif do == "on":
                yield when + ON["lets"]
            elif do == "back":
                yield when + BACK["takes"]
                yield when + BACK["lets"]

    def learn(self, piece, plan, pose):
        """How the hand holds it, read from the rig at the moments it takes it. Returns whether the rig was moved."""
        moved = False
        for now, when in enumerate(self._times(plan)):
            key = piece.name, self._key(when)
            if key in self.grips:
                continue
            if len(self.grips) > 64:
                self.grips.clear()
            pose(self.of, min(when, self.of.duration))
            moved = True
            self.grips[key] = {side: matrix for side in "lr" if (matrix := self._hand(side)) is not None}, self._head(piece)
        return moved

    def _hand(self, side):
        bone = self.of.preview.roles.get(f"hand_{side}")
        return self.of.preview.rig.matrix_world @ bone.matrix if bone is not None else None

    def _head(self, piece):
        return piece.rig.matrix_world @ piece.rig.pose.bones[piece.bone].matrix

    def _grip(self, piece, when, side, at=None):
        """The piece in the frame of the hand at that moment: on the head, or where it lies."""
        hands, head = self.grips[piece.name, self._key(when)]
        return hands[side].inverted() @ (head if at is None else at)

    def where(self, piece, plan, time):
        """(its matrix, {"state": "worn", "hand" or "lies", "hand": side}) with the rig in the pose of this moment."""
        now = max((number for number, one in enumerate(plan) if one[0] <= time), default=None)
        head = self._head(piece)
        if now is None:
            return head, {"state": "worn"}
        begun, do, cue = plan[now]
        t, side = time - begun, self.side(plan, now)
        hand = self._hand(side)

        def before():
            """How it is held when this begins."""
            when, did, _ = plan[now - 1]
            return self._grip(piece, when + OFF["takes"], side) if did == "off" else None
        if do == "off":
            if t < OFF["takes"]:
                return head, {"state": "worn"}
            return hand @ self._grip(piece, begun + OFF["takes"], side), {"state": "hand", "hand": side}
        if do == "on":
            if t >= ON["lets"]:
                return head, {"state": "worn"}
            held = _mixed(before(), self._grip(piece, begun + ON["lets"], side), doll.ease(t / 0.9))
            return _mixed(hand @ held, head, doll.ease((t - ON["lets"] + 0.25) / 0.25)), {"state": "hand", "hand": side}
        if do == "down":
            share = doll.ease((t - DOWN["lets"] + 0.25) / 0.35)
            return _mixed(hand @ before(), self._lies(piece, cue), share), ({"state": "lies"} if t >= DOWN["lets"] else {"state": "hand", "hand": side})
        laid = self._lies(piece, next(one[2] for one in reversed(plan[:now]) if one[1] == "down"))
        if t < BACK["takes"]:
            return laid, {"state": "lies"}
        if t >= BACK["lets"]:
            return head, {"state": "worn"}
        held = _mixed(self._grip(piece, begun + BACK["takes"], side, laid), self._grip(piece, begun + BACK["lets"], side),
                      doll.ease((t - BACK["takes"] - 0.3) / 1.3))
        return _mixed(hand @ held, head, doll.ease((t - BACK["lets"] + 0.25) / 0.25)), {"state": "hand", "hand": side}
