"""AssetLoom performance takes. Times are seconds on the performed take."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass, field, replace
import json
import math
import os
import re
from pathlib import Path
import tempfile
from uuid import uuid4


VERSION = 1
RECOVERY_VERSION = 2
REACTION_VERSION = 3
LIVE_VERSION = 4
PIN_VERSION = 5
CAST_VERSION = 6
GESTURES = {"rotate", "reach", "translate"}
PULLS = GESTURES | {"grab"}                 # recorded with the mouse
DIRECTIONS = ("go", "look", "wait", "jump", "pace", "mood", "gesture", "meet")     # what the character is told to do
MOODS = ("normal", "tired", "sad", "happy", "proud", "angry", "scared", "cold", "dizzy", "sneaking", "old", "limping left",
         "limping right")                   # how each one moves: MOODS in hosts/blender/animation_doll.py
ACTS = ("wave", "point", "cheer", "clap", "hands on hips", "shrug", "nod", "shake the head", "cover the face", "phone",
            "check the time", "duck", "bow", "crouch", "pick something up",
            "put it down", "drop it", "throw", "swing", "hammer", "shake it", "switch hands", "open it", "close it", "raise it", "lower it",
            "sit", "sit on the ground")      # GESTURES there
TOGETHER = ("shake hands", "hug", "high five", "push", "give")         # with somebody else, see hosts/blender/animation_together.py
ONE_DOES = ("push", "give")                  # the other one has "part": "other" in the same cue
LIVE = ("grab", "pin", "push", "rock", "extend", "ground", *DIRECTIONS)   # worked out by hosts/blender/animation_doll.py, in performed time
CUE_TYPES = GESTURES | {"hold", "stumble", "clip", "recovery", "reaction"} | set(LIVE)
HOLD_RAMP = 0.18
SIP_BLEND = 0.6                # seconds in which a held thing goes to the mouth for a sip, and down again
POSE_BLEND = 0.5               # seconds in which the first kept pose of the rig controls comes in
_DIAL = re.compile(r"[a-z0-9_]+(\.[a-z0-9_]+){1,3}")
MIN_RECOVERY_DURATION = 0.55
STUMBLE_DURATION = 1.28
ROLE_LABELS = {
    "pelvis": "Hips", "spine_low": "Waist", "chest": "Chest", "head": "Head",
    "upper_arm_l": "Left shoulder", "forearm_l": "Left elbow", "hand_l": "Left hand",
    "upper_arm_r": "Right shoulder", "forearm_r": "Right elbow", "hand_r": "Right hand",
    "thigh_l": "Left hip", "shin_l": "Left knee", "foot_l": "Left foot",
    "thigh_r": "Right hip", "shin_r": "Right knee", "foot_r": "Right foot",
}
Vec = tuple[float, float, float]
ZERO: Vec = (0.0, 0.0, 0.0)
BONE_PREFIX = "bone:"
ROCK_PREFIX = "rock:"
PLACE_PREFIX = "place:"
PIN_PREFIX = "pin:"
ACTOR_PREFIX = "actor:"
THING_PREFIX = "thing:"                     # a thing of the library that was put into the scene, see animation_things


def role_label(role: str) -> str:
    if role.startswith(PIN_PREFIX):
        return "Hand hold"
    if role.startswith(ACTOR_PREFIX):
        return role[len(ACTOR_PREFIX):]
    if role.startswith(THING_PREFIX):
        return role[len(THING_PREFIX):]
    if role.startswith(ROCK_PREFIX):
        return "Rock"
    if role.startswith(PLACE_PREFIX):
        return "Place"
    return ROLE_LABELS.get(role, role.removeprefix(BONE_PREFIX))


def ways(hold: dict) -> list:
    """A held thing's ways up: the hold itself, and under "also" one more {"sip", "sips"} for each other place that a
    picked-up thing goes to (the ear at one moment, in front of the face at another). Latest first."""
    return [hold, *(one for one in hold.get("also") or () if isinstance(one, dict))]


def sip_part(hold: dict, time: float) -> float:
    """How far a held thing is at the mouth at this moment, 0 to 1: it goes up, stays, and comes down, for each sip."""
    if not hold.get("sips") or not hold.get("sip"):
        return 0.0
    return max(ease(min((time - start) / SIP_BLEND, (end - time) / SIP_BLEND)) for start, end in hold["sips"])


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _interpolate(a: Vec, b: Vec, weight: float) -> Vec:
    return tuple(x + (y - x) * weight for x, y in zip(a, b))


@dataclass(frozen=True)
class MotionClip:
    action: str
    slot: str
    first: float
    last: float


@dataclass(frozen=True)
class Recovery:
    surface: str
    left: Vec
    right: Vec
    shift: Vec


@dataclass(frozen=True)
class Reaction:
    pause_source: bool = True
    keep_travel: bool = True
    upper_body: bool = False


@dataclass
class Cue:
    kind: str
    start: float
    duration: float
    name: str
    role: str = ""
    amount: float = 1.0
    enabled: bool = True
    points: list[tuple[float, Vec]] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid4().hex)
    detail: str = ""
    clip: MotionClip | None = None
    contact_side: str = ""
    latch: bool = False
    recovery: Recovery | None = None
    reaction: Reaction | None = None
    sequence: str = ""          # directions given in the same sentence, in groups that happen together
    beat: int = 0
    live: dict = field(default_factory=dict)    # rock: place, size, slick, hop (jumps over it); go, look: place; push: push (metres a second); both: fall; mood: mood; gesture: gesture, side; own: seen from the character

    def value(self, time: float) -> Vec:
        elapsed = time - self.start
        if not self.points or elapsed < 0.0:
            return ZERO
        if self.latch and elapsed >= self.points[-1][0]:
            return self.points[-1][1]
        if elapsed >= self.duration:
            return ZERO
        vertex = bisect_right(self.points, elapsed, key=lambda point: point[0])
        if vertex == 0:
            return ZERO
        lo, a = self.points[vertex - 1]
        hi, b = self.points[vertex] if vertex < len(self.points) else (self.duration, ZERO)
        weight = (elapsed - lo) / (hi - lo) if hi > lo else 1.0
        return _interpolate(a, b, weight if vertex < len(self.points) else ease(weight))


@dataclass
class Take:
    source: str
    scene: str
    rig: str
    first: float
    last: float
    fps: float
    cues: list[Cue] = field(default_factory=list)
    place: dict | None = None       # the whole character starts elsewhere: from and to, spots on the ground, and turn, an angle
    others: list[Take] = field(default_factory=list)    # what the other characters of the scene do
    still: bool = False             # it stays in place: what its animation does is done on the spot
    physics: bool = False           # a body that a hand lifts hangs from it, and falls when it is let go
    things: dict = field(default_factory=dict)          # the things that were put into the scene: name -> "to" (where on
                                                        # the ground), "turn" (an angle), "gone". Of the one in front.
    cuts: list[dict] = field(default_factory=list)      # parts of its animation that don't play: "from" and "to" in seconds
                                                        # of the whole animation, and "on". One that is off plays again.
    pose: dict = field(default_factory=dict)            # the rig controls (assetloom/animation_rig.py): "base", dial -> value
                                                        # for the whole animation, and "keys", kept poses: "time" in
                                                        # performed seconds and "values". Added to what the animation does.

    holds: dict = field(default_factory=dict)           # things it holds in a hand (hosts/blender/animation_hold.py):
                                                        # name -> "hand" (l or r), "kind", and "grip", the thing's
                                                        # matrix in the frame of the hand, row by row.

    def dials_at(self, time: float) -> dict:
        """What every rig control is set to at this moment. Before the first kept pose it is what holds for the whole
        animation, which goes over into the kept pose in the last half second. After the last kept pose that one stays."""
        found = self._kept_dials(time)
        for held in self.holds.values():        # a sip: the arm's dials go to those of the lifted arm and back
            up = [(part, hold["sip"]["dials"]) for hold in ways(held) if (part := sip_part(hold, time)) > 0.0]
            whole = sum(part for part, _ in up)     # from one place to the next it goes straight over
            for dial in {dial for _, dials in up for dial in dials}:
                there = sum(part * dials.get(dial, found.get(dial, 0.0)) for part, dials in up) / whole
                found[dial] = found.get(dial, 0.0) + (there - found.get(dial, 0.0)) * min(1.0, whole)
        return {dial: value for dial, value in found.items() if abs(value) > 1e-6}

    def _kept_dials(self, time: float) -> dict:
        base = self.pose.get("base") or {}
        keys = self.pose.get("keys") or []
        if not keys:
            return dict(base)
        if time >= keys[-1]["time"]:
            return dict(keys[-1]["values"])
        if time <= keys[0]["time"]:
            a, b, part = base, keys[0]["values"], ease(1.0 - (keys[0]["time"] - time) / POSE_BLEND)
        else:
            after = next(i for i, key in enumerate(keys) if key["time"] > time)
            a, b = keys[after - 1]["values"], keys[after]["values"]
            part = ease((time - keys[after - 1]["time"]) / max(1e-6, keys[after]["time"] - keys[after - 1]["time"]))
        mixed = {dial: a.get(dial, 0.0) + (b.get(dial, 0.0) - a.get(dial, 0.0)) * part for dial in {*a, *b}}
        return {dial: value for dial, value in mixed.items() if abs(value) > 1e-6}

    @property
    def whole_duration(self) -> float:
        """How long its animation is with every part of it."""
        return (self.last - self.first) / self.fps

    def left_out(self) -> list[tuple[float, float]]:
        """The parts that don't play, in the time of the whole animation, in order and not over each other.
        At least a fifth of a second of the animation always plays."""
        whole, found = self.whole_duration, []
        for a, b in sorted((float(cut["from"]), float(cut["to"])) for cut in self.cuts if cut.get("on", True)):
            a, b = max(0.0, a), min(whole, b)
            if b - a < 1e-6:
                continue
            if found and a <= found[-1][1]:
                found[-1] = found[-1][0], max(found[-1][1], b)
            else:
                found.append((a, b))
        while found and whole - sum(b - a for a, b in found) < min(0.2, whole):
            found.pop()
        return found

    @property
    def source_duration(self) -> float:
        """How long what plays of its animation is."""
        return self.whole_duration - sum(b - a for a, b in self.left_out())

    def uncut(self, time: float) -> float:
        """The moment of the whole animation that plays at this moment of what is left of it."""
        whole = self.whole_duration
        for a, b in self.left_out():
            if time >= a and b < whole - 1e-6:      # after a missing end nothing plays
                time += b - a
        return time

    def seams(self) -> list[float]:
        """The moments, in what is left of the animation, where a part is missing."""
        found, gone = [], 0.0
        for a, b in self.left_out():
            found.append(a - gone)
            gone += b - a
        return [at for at in found if 0.0 < at < self.source_duration - 1e-6]

    def pair(self):
        """What this character does together with another one is in the other one's performance too."""
        for other in self.others:
            shared = {cue.id: cue for cue in self.cues if cue.kind == "meet" and cue.live["with"] == other.rig}
            other.cues = [cue for cue in other.cues if cue.kind != "meet" or cue.live["with"] != self.rig]
            for cue in shared.values():
                live = {**cue.live, "with": self.rig, "line": math.remainder(cue.live["line"] + math.pi, math.tau)}
                if cue.live["act"] in ONE_DOES:     # one does it, and it happens to the other
                    live = {key: value for key, value in live.items() if key != "part"} | ({} if cue.live.get("part") else {"part": "other"})
                name = f"{cue.name.split(' · ')[0]} · {self.rig}"
                if cue.live["act"] == "push":
                    name = f"{'Is pushed by' if 'part' in live else 'Pushes'} · {self.rig}"
                elif cue.live["act"] == "give":
                    name = f"{'Gets it from' if 'part' in live else 'Gives it to'} · {self.rig}"
                other.cues.append(replace(cue, name=name, live=live, sequence="", beat=0))

    def retime_pause(self, cue: Cue, seconds: float):
        """Later steps in this instruction follow the recovery. Independently placed actions keep their own time."""
        delta = seconds - cue.duration
        if cue.sequence and cue.kind in ("rock", "push", "go", "wait", "meet") and not cue.live.get("fall"):
            for later in self.cues:
                if later.sequence == cue.sequence and later.beat > cue.beat and later.kind in LIVE and later.kind != "rock":
                    later.start = max(0.0, later.start + delta)
        cue.duration = seconds

    @staticmethod
    def recovery_span(stance: float, duration: float) -> tuple[float, float]:
        # The integrated slowdown reaches zero speed half a ramp after its
        # starting source moment. Place that source moment at the tested stance.
        start = max(0.0, stance - HOLD_RAMP / 2.0)
        return start, start + duration

    def can_place_recovery(self, stance: float, duration: float) -> bool:
        start, end = self.recovery_span(stance, duration)
        return stance >= HOLD_RAMP / 2.0 and all(end <= a or start >= b for a, b in self._holds())

    def _holds(self) -> list[tuple[float, float]]:
        intervals = []
        for cue in self.cues:
            if not cue.enabled:
                continue
            if cue.kind == "hold":
                intervals.append((cue.start, cue.start + cue.duration))
            elif cue.kind == "recovery" and cue.recovery:
                intervals.append(self.recovery_span(cue.start, cue.duration))
            elif cue.kind == "reaction" and cue.reaction and cue.reaction.pause_source:
                intervals.append((cue.start, cue.start + cue.duration))
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        return merged

    def _delay(self, time: float, holds=None) -> float:
        delay = 0.0
        for start, end in self._holds() if holds is None else holds:
            elapsed = time - start
            if elapsed <= 0.0:
                break
            length = end - start
            ramp = min(HOLD_RAMP, length / 2.0)
            if elapsed >= length:
                delay += length - ramp
            elif elapsed <= ramp:
                x = elapsed / ramp
                delay += ramp * (x**3 - x**4 / 2.0)
            elif elapsed >= length - ramp:
                x = (length - elapsed) / ramp
                delay += length - ramp - ramp * (x**3 - x**4 / 2.0)
            else:
                delay += elapsed - ramp / 2.0
        return delay

    @property
    def is_live(self) -> bool:
        return any(cue.enabled and cue.kind in LIVE for cue in self.cues) or self.still or self.physics or bool(self.left_out())

    @property
    def duration(self) -> float:
        """Without what the live cues add: only the evaluator in Blender knows that."""
        end = max((self.recovery_span(cue.start, cue.duration)[1] if cue.kind == "recovery" else cue.start + cue.duration
                   for cue in self.cues if cue.enabled and cue.kind not in LIVE), default=0.0)
        last_motion = self.source_duration
        holds = self._holds()
        for cue in self.cues:
            if cue.enabled and cue.kind == "clip":
                last_motion = max(last_motion, cue.start - self._delay(cue.start, holds) + cue.duration)
        return max(end, last_motion + self._delay(end, holds))

    def sample(self, time: float, *, original: bool = False) -> tuple[float, dict]:
        """Return the source frame and additive control instructions at the playhead."""
        if original:
            return self.first + self.uncut(min(max(time, 0.0), self.source_duration)) * self.fps, {}
        frame = min(self.last, self.first + self.uncut(min(self.source_duration, max(0.0, time - self._delay(time)))) * self.fps)
        controls: dict = {}

        def add(role, channel, value, amount):
            if value == ZERO:
                return
            channels = controls.setdefault(role, {})
            channels[channel] = tuple(a + b * amount for a, b in zip(channels.get(channel, ZERO), value))

        for cue in self.cues:
            if cue.enabled and cue.kind == "recovery" and cue.recovery:
                begin, end = self.recovery_span(cue.start, cue.duration)
                weight = ease((time - begin) / HOLD_RAMP) * ease((end - time) / HOLD_RAMP) * cue.amount
                if weight > 0 and weight > controls.get("recovery", {}).get("weight", 0):
                    controls["recovery"] = {**asdict(cue.recovery), "weight": min(1.0, weight)}
                continue
            elapsed = time - cue.start
            if not cue.enabled or elapsed < 0.0 or (elapsed >= cue.duration and not cue.latch):
                continue
            if cue.kind in GESTURES:
                add(cue.role, cue.kind, cue.value(time), cue.amount)
            elif cue.kind == "stumble":
                phase = elapsed / cue.duration
                impact = ease(phase / 0.16) * ease((0.54 - phase) / 0.30)
                balance = ease((phase - 0.14) / 0.24) * ease((1.0 - phase) / 0.36)
                add("pelvis", "body_turn", (12.0 * impact, 0.0, 0.0), cue.amount)
                add("chest", "body_turn", (16.0 * impact, -6.0 * balance, 0.0), cue.amount)
                add("head", "body_turn", (-10.0 * impact + 13.0 * balance, 9.0 * balance, 0.0), cue.amount)
                if cue.contact_side:
                    release = ease((phase - 0.12) / 0.16) * ease((0.62 - phase) / 0.26)
                    add(f"foot_{cue.contact_side}", "body_reach", (0.0, -0.045 * impact, 0.035 * release), cue.amount)
                for side, direction in (("l", -1.0), ("r", 1.0)):
                    add(f"hand_{side}", "body_reach", (0.07 * direction * balance, 0.08 * impact,
                                                       0.055 * balance), cue.amount)
        return frame, controls

    def clip_plan(self, time: float) -> list[dict]:
        """Describe the underlying clips and temporary reactions at this moment."""
        result = []
        holds = self._holds()
        for cue in sorted(self.cues, key=lambda item: item.start):
            if not cue.enabled or cue.clip is None or time < cue.start:
                continue
            clock_start = cue.start - self._delay(cue.start, holds)
            frame = min(self.last, self.first + clock_start * self.fps)
            spec = {**asdict(cue.clip), "id": cue.id, "start": cue.start,
                    "clock_start": clock_start, "duration": cue.duration, "anchor": frame}
            if cue.kind == "clip":
                result.append(spec)
            elif cue.kind == "reaction" and cue.reaction:
                elapsed = time - cue.start
                keep = cue.reaction.keep_travel and not cue.reaction.upper_body
                if elapsed < cue.duration or keep:
                    spec["reaction"] = {"elapsed": min(elapsed, cue.duration), "keep_travel": keep,
                                        "upper_body": cue.reaction.upper_body}
                    result.append(spec)
        return result

    def playback_time(self, time: float) -> float:
        return max(0.0, time - self._delay(time))

    def performed_time(self, source_seconds: float, near: float) -> float:
        """Return a take position at the same source moment as the comparison."""
        wanted = min(self.source_duration, max(0.0, source_seconds))
        at = lambda seconds: min(self.source_duration, max(0.0, seconds - self._delay(seconds)))
        near = min(self.duration, max(0.0, near))
        if abs(at(near) - wanted) < 1e-6:
            return near
        low, high = (near, self.duration) if at(near) < wanted else (0.0, near)
        for _ in range(42):
            middle = (low + high) / 2.0
            if at(middle) < wanted:
                low = middle
            else:
                high = middle
        return (low + high) / 2.0


def _number(value, lower, upper):
    value = float(value)
    if not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError("A performance value is outside the supported range.")
    return value


def _dials(raw):
    if len(raw) > 400 or any(not isinstance(dial, str) or not _DIAL.fullmatch(dial) for dial in raw):
        raise ValueError("Invalid rig controls.")
    return {dial: _number(value, -2, 2) for dial, value in raw.items()}


def _pose(raw):
    keys = [{"time": _number(key["time"], 0, 86400), "values": _dials(key["values"])} for key in raw.get("keys", [])]
    if len(keys) > 500 or any(b["time"] - a["time"] < 1e-3 for a, b in zip(keys, keys[1:])):
        raise ValueError("Invalid kept poses.")
    return {"base": _dials(raw.get("base", {})), "keys": keys}


def _live(kind, raw, version):
    if version < LIVE_VERSION:
        raise ValueError("Live reactions require a newer take format.")
    vector = {"rock": "place", "pin": "place", "push": "push", "go": "place", "look": "place", "meet": "place"}.get(kind)
    if kind == "mood":
        if raw["mood"] not in MOODS:
            raise ValueError("Unknown mood.")
        return {"mood": raw["mood"]}
    if kind == "gesture":
        if raw["gesture"] not in (*ACTS, "door", "wear", "line up") or any((one in raw) != (raw["gesture"] == one) for one in ("door", "wear")) or raw.get("side", "r") not in ("l", "r"):
            raise ValueError("Unknown gesture.")
        at = {"at": raw["at"]} if raw["gesture"] == "throw" and isinstance(raw.get("at"), str) and raw["at"] else {}
        if at and raw.get("catch") is True:     # that one catches it
            at["catch"] = True
        if raw["gesture"] in ("sit", "door", "wear", "line up") and "seat" in raw:      # it walks to this place first, and turns its back to the seat
            if len(raw["seat"]) != 3 or ("via" in raw and len(raw["via"]) != 3):
                raise ValueError("Invalid live reaction.")
            at = {"seat": [_number(axis, -1e9, 1e9) for axis in raw["seat"]], "face": _number(raw["face"], -100, 100)}
            if "via" in raw:                    # around the thing: it comes from behind it
                at["via"] = [_number(axis, -1e9, 1e9) for axis in raw["via"]]
        if raw["gesture"] == "wear":            # its hat or glasses: what it does with it, and where it lies then
            wear = raw["wear"]
            if not isinstance(wear.get("piece"), str) or not wear["piece"] or wear.get("do") not in ("off", "on", "down", "back") or (
                    wear.get("hand", "r") not in ("l", "r") or ("place" in wear) != (wear["do"] in ("down", "back")) or ("place" in wear) != ("seat" in raw)):
                raise ValueError("Invalid live reaction.")
            at["wear"] = {"piece": wear["piece"], "do": wear["do"], "hand": wear.get("hand", "r"),
                          **({"way": wear["way"]} if wear.get("way") in ("down", "up", "zip", "open", "untie", "tie", "backzip", "unzip", "zipup") else {})}     # a dress that drops to the ground
            if "place" in wear:
                if len(wear["place"]) != 3:
                    raise ValueError("Invalid live reaction.")
                at["wear"]["place"] = [_number(axis, -1e9, 1e9) for axis in wear["place"]]
        if raw["gesture"] == "door":            # which one, how far it turns it, with which hand, and where it goes then
            door = raw["door"]
            if not all(isinstance(door.get(key), str) and door[key] for key in ("thing", "part")) or door.get("hand", "r") not in ("l", "r") or "seat" not in raw:
                raise ValueError("Invalid live reaction.")
            at["door"] = {"thing": door["thing"], "part": door["part"], "to": _number(door["to"], -4, 4), "hand": door.get("hand", "r")}
            if door.get("through"):
                if len(door["through"]) > 4 or any(len(point) != 3 for point in door["through"]):
                    raise ValueError("Invalid live reaction.")
                at["door"]["through"] = [[_number(axis, -1e9, 1e9) for axis in point] for point in door["through"]]
        if raw["gesture"] in ("open it", "close it", "raise it", "lower it") and isinstance(raw.get("thing"), str) and raw["thing"]:
            at["thing"] = raw["thing"][:200]    # what opens
            if raw["gesture"] == "raise it" and isinstance(raw.get("level"), (int, float)) and not isinstance(raw["level"], bool) and raw["level"] < 1.0:
                at["level"] = _number(raw["level"], 0.1, 1.0)       # not all the way over the head: before the face
        if raw["gesture"] == "switch hands" and isinstance(raw.get("thing"), str) and raw["thing"]:
            at["thing"] = raw["thing"][:200]    # what goes into the other hand
            if isinstance(raw.get("swap"), str) and raw["swap"]:
                at["swap"] = raw["swap"][:200]  # and what comes back from that hand, when it is full too
        return {"gesture": raw["gesture"], **({"side": "l"} if raw.get("side") == "l" else {}), **at}     # at: thrown at this one
    if vector is None:
        return {}
    if kind in ("go", "look") and "own" in raw:   # seen from the character: metres ahead, left and up
        vector = "own"
    if len(raw[vector]) != 3:
        raise ValueError("Invalid live reaction.")
    result = {vector: [_number(axis, -1e9, 1e9) for axis in raw[vector]]}
    if kind == "go" and vector == "place" and raw.get("via"):   # it goes by these places first
        if len(raw["via"]) > 4 or any(len(point) != 3 for point in raw["via"]):
            raise ValueError("Invalid live reaction.")
        result["via"] = [[_number(axis, -1e9, 1e9) for axis in point] for point in raw["via"]]
    if kind == "go" and isinstance(raw.get("kick"), dict) and all(isinstance(raw["kick"].get(key), str) and raw["kick"][key]
                                                                 for key in ("thing", "at")):
        result["kick"] = {"thing": raw["kick"]["thing"], "at": raw["kick"]["at"]}     # it kicks this thing to that character
    if kind == "rock":
        result["size"] = _number(raw["size"], 1e-6, 1e6)
        if raw.get("slick"):
            result["slick"] = True
        elif raw.get("hop"):
            result["hop"] = True
        elif raw.get("carry"):              # from the cue's start it goes there, picks it up and carries it
            result["carry"] = True
            if raw.get("side") == "l":          # with the left hand
                result["side"] = "l"
            if isinstance(raw.get("thing"), str) and raw["thing"]:     # it is this thing of the scene, not a rock
                result["thing"] = raw["thing"]
    if kind == "push" and raw.get("own") is True:
        result["own"] = True
    if kind == "meet":
        if raw["act"] not in TOGETHER or not raw["with"]:
            raise ValueError("Unknown thing to do together.")
        result.update({"act": raw["act"], "with": str(raw["with"]), "line": _number(raw["line"], -100, 100)})
        if raw["act"] in ONE_DOES and raw.get("part") == "other":
            result["part"] = "other"
    if raw.get("fall") and (kind in ("rock", "push") or (kind == "meet" and raw["act"] == "push")):
        result["fall"] = True
    return result


def from_dict(data: dict) -> Take:
    if not isinstance(data, dict) or data.get("version") not in (VERSION, RECOVERY_VERSION, REACTION_VERSION, LIVE_VERSION, PIN_VERSION,
                                                                 CAST_VERSION):
        raise ValueError("Unsupported AssetLoom take format.")
    first = _number(data["first"], -1048574, 1048574)
    take = Take(str(data["source"]), str(data["scene"]), str(data["rig"]), first,
                _number(data["last"], first, 1048574), _number(data["fps"], 0.01, 1000))
    ids = set()
    for item in data.get("cues", []):
        cue = Cue(str(item["kind"]), _number(item["start"], 0, 86400),
                  _number(item["duration"], 0.001, 86400), str(item["name"]),
                  str(item["role"]), _number(item["amount"], 0, 2),
                  bool(item["enabled"]), id=str(item["id"]), detail=str(item.get("detail", "")))
        has_bone = cue.kind == "rotate" and cue.role.startswith(BONE_PREFIX) and bool(cue.role[len(BONE_PREFIX):])
        if (cue.kind not in CUE_TYPES or not cue.id or cue.id in ids
                or (cue.kind in PULLS and cue.role not in ROLE_LABELS and not has_bone)):
            raise ValueError("Invalid or duplicate performance cue.")
        ids.add(cue.id)
        if cue.kind == "pin" and (data["version"] < PIN_VERSION or cue.role not in ("hand_l", "hand_r")):
            raise ValueError("A hand hold needs a left or right hand and a compatible take.")
        cue.sequence = str(item.get("sequence", ""))
        cue.beat = int(_number(item.get("beat", 0), 0, 2**31 - 1))
        cue.contact_side = str(item.get("contact_side", ""))
        cue.latch = cue.kind in PULLS and bool(item.get("latch", False))
        if cue.contact_side not in ("", "l", "r"):
            raise ValueError("Invalid foot-contact side.")
        if cue.kind in ("clip", "reaction"):
            clip = item["clip"]
            start_frame = _number(clip["first"], -1048574, 1048574)
            end_frame = _number(clip["last"], start_frame, 1048574)
            if not clip["action"] or not clip["slot"] or end_frame <= start_frame:
                raise ValueError("Invalid Blender motion clip reference.")
            cue.clip = MotionClip(str(clip["action"]), str(clip["slot"]), start_frame, end_frame)
        if cue.kind == "reaction":
            if data["version"] < REACTION_VERSION:
                raise ValueError("Temporary reactions require a newer take format.")
            raw = item["reaction"]
            flags = (raw["pause_source"], raw["keep_travel"], raw.get("upper_body", False))
            if not all(isinstance(flag, bool) for flag in flags):
                raise ValueError("Invalid temporary reaction options.")
            cue.reaction = Reaction(*flags)
        if cue.kind == "recovery":
            if data["version"] < RECOVERY_VERSION:
                raise ValueError("Assisted recovery requires a newer take format.")
            raw = item["recovery"]
            if cue.duration < MIN_RECOVERY_DURATION or cue.start < HOLD_RAMP / 2.0 or not raw["surface"]:
                raise ValueError("Invalid assisted recovery cue.")
            vectors = []
            for key in ("left", "right", "shift"):
                value = raw[key]
                if len(value) != 3:
                    raise ValueError("Invalid recovery anchor.")
                vectors.append(tuple(_number(axis, -1e9, 1e9) for axis in value))
            cue.recovery = Recovery(str(raw["surface"]), *vectors)
        if cue.kind in LIVE:
            cue.live = _live(cue.kind, item.get("live") or {}, data["version"])
        for seconds, vector in item.get("points", []):
            seconds = _number(seconds, 0, cue.duration)
            if len(vector) != 3 or (cue.points and seconds <= cue.points[-1][0]):
                raise ValueError("Invalid gesture samples.")
            cue.points.append((seconds, tuple(_number(axis, -180, 180) for axis in vector)))
        take.cues.append(cue)
    if pose := data.get("pose"):
        take.pose = _pose(pose)
    for name, hold in (data.get("holds") or {}).items():
        if len(take.holds) >= 8 or hold.get("hand") not in ("l", "r") or len(hold.get("grip", ())) != 16:
            raise ValueError("Invalid held thing.")
        take.holds[str(name)] = {"hand": hold["hand"], "kind": str(hold.get("kind", ""))[:20],
                                 "grip": [_number(value, -1e6, 1e6) for value in hold["grip"]]}
        if other := hold.get("other"):          # the other hand is on it too: where its palm is, in the thing's frame
            if other.get("hand") not in ("l", "r") or other["hand"] == hold["hand"] or len(other.get("at", ())) != 3 \
                    or len(other.get("palm", ())) != 3:
                raise ValueError("Invalid held thing.")
            take.holds[str(name)]["other"] = {"hand": other["hand"], "at": [_number(v, -1e3, 1e3) for v in other["at"]],
                                              "palm": [_number(v, -1.0, 1.0) for v in other["palm"]]}
        if hold.get("at") in ("ear", "mouth", "eyes", "up"):  # lifted there: what the arm did before is kept, to lower it again
            carry = hold.get("carry") or {}
            if len(carry) > 16 or any(len(str(dial)) > 40 for dial in carry):
                raise ValueError("Invalid held thing.")
            take.holds[str(name)].update(at=hold["at"], carry={str(dial): _number(value, -2.0, 2.0) for dial, value in carry.items()})
            arm = hold.get("arm") or {}         # what the arm does before its dials: it no longer swings with the animation
            if arm:
                take.holds[str(name)]["arm"] = _arm(arm)
            if len(hold.get("aim") or ()) in (3, 19):   # the thing's upper end in its own frame, and the hand as the head saw it
                take.holds[str(name)]["aim"] = [_number(v, -1e3, 1e3) for v in hold["aim"]]
        if hold.get("sips") and isinstance(hold.get("sip"), dict):     # sips: when, and what the arm does for one
            take.holds[str(name)].update(_sips(hold))
        also = [one for one in hold.get("also") or () if isinstance(one, dict) and one.get("sips") and isinstance(one.get("sip"), dict)]
        if len(also) > 4:
            raise ValueError("Invalid held thing.")
        if also:                                # the other places it goes to
            take.holds[str(name)]["also"] = [_sips(one) for one in also]
        if hold.get("carried") is True:         # a cue picks it up: it is in the hand only from then on
            take.holds[str(name)]["carried"] = True
    if place := data.get("place"):
        take.place = {"from": [_number(axis, -1e6, 1e6) for axis in place["from"][:2]],
                      "to": [_number(axis, -1e6, 1e6) for axis in place["to"][:2]], "turn": _number(place["turn"], -100, 100)}
        if len(take.place["from"]) != 2 or len(take.place["to"]) != 2:
            raise ValueError("Invalid place of a character.")
    take.still = data.get("still") is True
    take.physics = data.get("physics") is True
    for name, thing in (data.get("things") or {}).items():
        if isinstance(name, str) and isinstance(thing, dict):
            to = thing.get("to")
            kept = {"to": [_number(to[0], -100000, 100000), _number(to[1], -100000, 100000)]} if to else {}
            if thing.get("turn"):
                kept["turn"] = _number(thing["turn"], -1000, 1000)
            if thing.get("gone") is True:
                kept["gone"] = True
            parts = thing.get("parts")
            if isinstance(parts, dict) and parts:       # a chair of a room that was moved back from its table
                kept["parts"] = {str(part): [_number(way[0], -100, 100), _number(way[1], -100, 100)] for part, way in list(parts.items())[:200]}
            if kept:
                take.things[name] = kept
    take.cuts = [{"from": float(cut["from"]), "to": float(cut["to"]), "on": cut.get("on", True) is not False}
                 for cut in data.get("cuts") or () if isinstance(cut, dict) and math.isfinite(float(cut["from"]))
                 and math.isfinite(float(cut["to"])) and float(cut["to"]) > float(cut["from"]) >= 0.0]
    names = {take.rig}
    for other in data.get("others") or ():
        guest = from_dict(other)
        if guest.others or guest.rig in names:
            raise ValueError("Each character of the scene can have one performance.")
        names.add(guest.rig)
        take.others.append(guest)
    return take


def to_dict(take: Take) -> dict:
    formats = {"recovery": RECOVERY_VERSION, "reaction": REACTION_VERSION, **{kind: LIVE_VERSION for kind in LIVE}}
    formats["pin"] = PIN_VERSION
    version = max((formats.get(cue.kind, VERSION) for cue in take.cues), default=VERSION)
    data = {**asdict(take), "others": [to_dict(other) for other in take.others]}
    return {"version": CAST_VERSION if take.others or take.place else version, **data}


def _sips(hold: dict) -> dict:
    sips, sip = hold["sips"], hold["sip"]
    if len(sips) > 32 or len(sip.get("dials") or {}) > 16 or any(len(span) != 2 for span in sips):
        raise ValueError("Invalid held thing.")
    found = {"sips": sorted([_number(span[0], 0.0, 1e6), _number(span[1], 0.0, 1e6)] for span in sips),
             "sip": {"dials": {str(dial)[:40]: _number(value, -2.0, 2.0) for dial, value in sip["dials"].items()},
                     "arm": _arm(sip.get("arm") or {})}}
    if len(sip.get("aim") or ()) in (3, 19):
        found["sip"]["aim"] = [_number(v, -1e3, 1e3) for v in sip["aim"]]
    if sip.get("where") in ("ear", "eyes", "up"):     # the same for a phone that goes to the ear for a while
        found["sip"]["where"] = sip["where"]
    if sip.get("hand") in ("l", "r") and len(sip.get("grip") or ()) == 16:     # lifted by the hand it went into later
        found["sip"].update(hand=sip["hand"], grip=[_number(v, -1e6, 1e6) for v in sip["grip"]])
    return found


def _arm(arm: dict) -> dict:
    if len(arm) > 8 or any(len(str(bone)) > 80 or len(basis) != 16 for bone, basis in arm.items()):
        raise ValueError("Invalid held thing.")
    return {str(bone): [_number(v, -1e3, 1e3) for v in basis] for bone, basis in arm.items()}


def directing(take: Take, rig: str) -> Take:
    """The same scene, with another of its characters in front."""
    chosen = next(other for other in take.others if other.rig == rig)
    chosen.others = [take, *(other for other in take.others if other is not chosen)]
    take.others = []
    chosen.things, take.things = take.things, {}
    chosen.others.sort(key=lambda other: other.rig)
    return chosen


def load(path: str | Path) -> Take:
    try:
        with open(path, encoding="utf-8") as file:
            return from_dict(json.load(file))
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("This file does not contain a valid AssetLoom take.") from exc


def portable_move(cues: list[Cue]) -> Take:
    """A move is a take of relative actions with no dependency on the originating scene."""
    import copy

    selected = sorted(cues, key=lambda cue: cue.start)
    if not selected or any(cue.kind not in (*DIRECTIONS, "push", "grab") or "place" in cue.live for cue in selected):
        raise ValueError("Select grabs, pushes or acted directions. Places in the original scene cannot travel with the move.")
    recorded = copy.deepcopy(selected)
    for cue in recorded:
        cue.start -= selected[0].start
        cue.enabled = True
        cue.detail = ""
    # Positions and intervals are in performed seconds, independent of scene FPS.
    end = max(cue.start + cue.duration for cue in recorded)
    return Take("", "", "", 0, end, 1.0, recorded)


def save(take: Take, path: str | Path) -> None:
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=".animation-take-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(to_dict(take), file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
