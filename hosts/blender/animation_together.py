"""What two characters do with each other: they walk up to one another, and their hands really meet."""
from __future__ import annotations

import math

import numpy as np

from animation_doll import INDEX, UP, WALK, ease, flat

APART = {"shake hands": 0.345, "hug": 0.19, "high five": 0.42, "push": 0.40, "give": 0.37}      # between their hips, of a character's height
ASIDE = {"hug": 0.044, "shake hands": 0.055, "high five": 0.055, "give": 0.055}  # so that heads, or right hands, are across from each other
LEAN = 0.0                                                          # the chest compared with the hips in a hug
PALM = 0.012                                                        # half of a hand, so that it lies on the back
HAND_OVER = 0.75                            # seconds after two are together: the thing changes hands
SHOVE = 0.42                                                        # after both stand, the hands hit the other one's chest
WAIT = 0.12                                                         # both stand before anything begins


def spot(live, height, front=None):
    """Where this character has to stand. `front`: how far its chest comes forward, of its height: in a hug the chests touch."""
    ahead = np.array((math.cos(live["line"]), math.sin(live["line"]), 0.0))
    left = np.cross(UP, ahead)
    act = live["act"]
    away = APART[act] * 0.5 if front is None else front + LEAN
    return np.asarray(live["place"], float) - ahead * away * height + left * ASIDE.get(act, 0.0) * height


def suggest(one, other, time):
    """(place, line): where the two meet when they are told to at this moment, and which way the first one looks then."""
    spots = []
    for who in (one, other):
        now, soon = (min(time + later, who.duration) for later in (0.0, 0.25))
        a, b = (flat(who.doll.pose(at)[1].joints[INDEX["pelvis"]]) for at in (now, soon))
        going = (b - a) / max(0.05, soon - now) if soon - now > 0.05 else np.zeros(3)
        spots.append((a, going))
    way = spots[1][0] - spots[0][0]
    if np.linalg.norm(way) < 0.05 * one.preview.height:
        way = np.array((1.0, 0.0, 0.0))
    middle = sum(a + going * 0.9 for a, going in spots) / 2.0
    middle[2] = one.track.floor
    return [float(v) for v in middle], math.atan2(way[1], way[0])


class Meeting:
    """One cue as one of the two sees it, once it is known when both are there."""

    def __init__(self, cue, partner, begin, end, smaller=0.0):
        self.cue, self.act, self.partner = cue, cue.live["act"], partner
        self.gets = cue.live.get("part") == "other"         # a push: this one is pushed
        self.begin, self.end = begin, end
        self.smaller = smaller                  # than the partner, of its height: whoever is smaller looks up over the shoulder
        self.side = "r"                         # the hand that gives: the one that has the thing

    def _weight(self, time, come, go, early=0.0):
        return ease((time - self.begin + early) / come) * ease((self.end - time) / go)

    def body(self, time):
        """What trunk and head do for it, without looking at the other one."""
        if self.act == "push":
            w = 0.0 if self.gets else ease((time - self.begin - SHOVE + 0.25) / 0.25) * ease((self.begin + SHOVE + 0.45 - time) / 0.4)
            return [(w, {"bow": 0.16}, False)] if w > 0 else []
        if self.act != "hug":
            w = self._weight(time, 0.4, 0.4)
            return [(w, {"bow": 0.07}, False)] if w > 0 else []
        w = self._weight(time, 0.9, 0.7)
        return [(w, {"bow": 0.17, "nod": 0.08 - min(0.45, max(0.0, self.smaller * 6.0)), "shake": -0.35}, False)] if w > 0 else []

    def look(self, time):
        w = self._weight(time, 0.4, 0.4, 0.8) * (1.0 - 0.9 * (self._weight(time, 0.7, 0.6) if self.act == "hug" else 0.0))
        if w <= 0.0:
            return None
        pose, _ = self.partner.body(time)
        return pose.joints[INDEX["head"]] + UP * 0.05 * self.partner.preview.height, w * 0.9

    def fingers(self, time):
        """side -> (how far the fingers are closed, how much of their own motion that replaces)."""
        if self.act == "push":
            w = 0.0 if self.gets else self._weight(time, 0.3, 0.3)
            return {"r": (0.0, w), "l": (0.0, w)} if w > 0 else {}
        if self.act == "hug":
            w = self._weight(time, 0.6, 0.6)
            return {"r": (0.18, w), "l": (0.18, w)} if w > 0 else {}
        w = self._weight(time, 0.35, 0.35)
        if w <= 0:
            return {}
        closed = ease((time - self.begin - 0.32) / 0.22) * ease((self.end - 0.30 - time) / 0.22) if self.act == "shake hands" else 0.0
        if self.act == "give":                  # one hand lets go when the other one has it
            taken = ease((time - self.begin - HAND_OVER + 0.10) / 0.20)
            closed = 0.45 * (taken if self.gets else 1.0 - taken)
            return {"r" if self.gets else self.side: (closed, w)}
        return {"r": (closed, w)}

    def hands(self, me, time):
        """side -> (place of the fingertips, where they point, where the back of the hand looks, the elbow, how much)."""
        height = me.preview.height
        pose, state = me.body(time)
        ahead = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
        left = np.cross(UP, ahead)
        tall = self.partner.preview.height
        if self.act == "push":
            if self.gets:
                return {}
            hit = self.begin + SHOVE
            w = ease((time - self.begin) / 0.3) * ease((hit + 0.55 - time) / 0.4)
            if w <= 0:
                return {}
            theirs, other = self.partner.body(min(time, hit))       # it goes on to where the chest was
            chest, mine = theirs.joints[INDEX["chest"]], pose.joints[INDEX["chest"]]
            front = np.array((math.cos(other.heading), math.sin(other.heading), 0.0))
            reach = ease((time - hit + 0.20) / 0.20)
            found = {}
            for hand, sign in (("r", 1.0), ("l", -1.0)):
                out = -left * sign
                ready = mine + ahead * 0.13 * height + out * 0.07 * height + UP * 0.02 * height
                there = chest + front * (self.partner.girth()[0] + 0.004) * tall - out * 0.0 + out * 0.055 * tall + UP * 0.035 * tall
                there = there + ahead * 0.05 * height * ease((time - hit) / 0.12)       # through, as far as the arms go
                found[hand] = ready + (there - ready) * reach, UP + ahead * 0.35, -ahead, -UP * 0.6 + out, w
            return found
        theirs, other = self.partner.body(time)
        if self.act != "hug":
            w = self._weight(time, 0.45, 0.45)
            if w <= 0:
                return {}
            hips = INDEX["pelvis"]
            middle = (pose.joints[hips] + theirs.joints[hips]) / 2.0
            t = time - self.begin - 0.40
            if self.act == "give":              # palm up under it, and the other hand comes from above
                middle[2] = me.track.floor + (0.335 if self.gets else 0.325) * (height + tall)
                side = "r" if self.gets else self.side
                return {side: (middle + ahead * 0.030 * height, ahead - UP * 0.05, -UP if not self.gets else UP,
                               -UP - left * (0.35 if side == "r" else -0.35), w)}
            if self.act == "shake hands":
                middle[2] = me.track.floor + 0.325 * (height + tall)
                shaken = max(0.0, min(1.0, t / 0.15)) * ease((self.end - 0.40 - time) / 0.3)
                middle = middle + UP * 0.020 * height * math.sin(max(0.0, t) * math.tau * 2.0) * shaken
                return {"r": (middle + ahead * 0.022 * height - left * 0.008 * height, ahead - UP * 0.10, -left, -UP - left * 0.35, w)}
            middle[2] = me.track.floor + 0.460 * (height + tall)
            hit = ease(1.0 - abs(t) / 0.28) if t < 0 else 1.0       # back a little, then clap
            return {"r": (middle - ahead * height * (0.010 + 0.10 * (1.0 - hit)), UP + ahead * 0.15, -ahead, -UP - left * 0.6, w)}
        w = ease((time - self.begin + 0.5) / 0.45) * ease((self.end + 0.35 - time) / 0.45)
        if w <= 0:
            return {}
        front = np.array((math.cos(other.heading), math.sin(other.heading), 0.0))
        side = np.cross(UP, front)
        chest = theirs.joints[INDEX["chest"]]
        _, upper, lower = self.partner.girth()
        found = {}
        # one arm above theirs, one below; with different heights the taller one hugs over the shoulders, the smaller one the waist
        high_r, high_l = (0.075, -0.060) if abs(self.smaller) < 0.03 else (-0.045, -0.085) if self.smaller > 0 else (0.075, 0.050)
        for hand, sign, high in (("r", 1.0, high_r), ("l", -1.0, high_l)):
            over, deep = high > 0, upper if high > 0 else lower
            shoulder = pose.joints[INDEX[f"upper_arm_{hand}"]]
            out = -left * sign
            wide = shoulder + ahead * 0.22 * height + out * 0.12 * height - UP * 0.08 * height
            past = chest + side * sign * 0.150 * tall + UP * (high + 0.055 * over) * tall - front * 0.03 * tall
            back = chest + side * sign * 0.020 * tall + UP * high * tall - front * (deep + PALM) * tall
            first = ease((time - self.begin) / 0.45) * ease((self.end - time) / 0.40)
            then = ease((time - self.begin - 0.35) / 0.45) * ease((self.end - 0.30 - time) / 0.40)
            place = wide + (past - wide) * first
            along = ahead * (1.0 - then) - side * sign * (0.3 * first + 0.7 * then) - UP * 0.45 * then * over
            found[hand] = place + (back - place) * then, along, out * (1.0 - then) - front * then, out + UP * (0.35 if over else -0.35), w
        return found


def path(doll):
    """Where somebody is at a time, for those who go around them: on the ground below the hips, and how high that is."""
    if hasattr(doll, "where"):
        return doll.where
    spots = {}

    def at(time):
        time = max(0.0, min(time, doll.duration))
        first = int(time * 10.0)
        found = []
        for i in (first, first + 1):
            if i not in spots:
                _, pose, _, state = doll.pose(min(i / 10.0, doll.duration))
                spots[i] = flat(pose.joints[INDEX["pelvis"]]) + UP * state.level
            found.append(spots[i])
        return found[0] + (found[1] - found[0]) * (time * 10.0 - first)
    doll.where = at
    return at


def _climbs(there, height):
    """When somebody is on stairs: from, to, and how much higher it is then."""
    times = np.arange(0.0, there.duration + 0.05, 0.1)
    levels = np.array([there.state(min(t, there.duration)).level for t in times])
    found = []
    steps = np.diff(levels)
    for i in np.flatnonzero(np.abs(steps) > 0.003 * height):
        if found and i - found[-1][1] < 15 and steps[i] * (levels[found[-1][1]] - levels[found[-1][0]]) > 0.0:     # a landing is no end
            found[-1][1] = i + 1
        else:
            found.append([i, i + 1])
    return [(times[a], times[b], levels[b] - levels[a]) for a, b in found if abs(levels[b] - levels[a]) > 0.25 * height]


def _waits(mine, theirs, way, other, height):
    """Two come towards each other on stairs, where nobody can step aside: who gets there later waits before them until
    the other one is off. `mine` is who waits. Gives (from, until, where it stands or
    None for where it is then), or None when they don't meet there."""
    for a, b, up in _climbs(mine, height):
        for c, d, down in _climbs(theirs, height):
            times = np.arange(max(a, c), min(b, d), 0.1)
            if up * down > 0.0 or a < c or not len(times) or min(np.linalg.norm(way(t) - other(t)) for t in times) > 0.45 * height:
                continue
            begin, till = way(a), d
            while till < d + 3.0 and np.linalg.norm(other(till) - begin) < 0.45 * height:
                till += 0.1                             # and out of the way
            line = [other(t) for t in np.arange(c, d + 3.0, 0.2)]
            walks = []                                  # on its way to the stairs, not yet on them
            for t in np.arange(a, -0.05, -0.1):
                if mine.state(max(0.0, t)).mode != WALK or abs(way(t)[2] - begin[2]) > 0.05 * height or np.linalg.norm(way(t) - begin) > 2.0 * height:
                    break
                walks.insert(0, t)
            if not walks:
                continue
            free = [t for t in walks if min(np.linalg.norm(way(t) - spot) for spot in line) > 0.42 * height]
            if free:
                return float(free[-1]), float(till), None
            state = mine.state(walks[0])                # it stands where the other one comes along: it makes room
            for far in (0.5, 0.7, 0.9):
                for k in range(12):
                    place = flat(way(walks[0])) + far * height * np.array((math.cos(k * math.pi / 6), math.sin(k * math.pi / 6), 0.0))
                    if min(np.linalg.norm(place - flat(spot)) for spot in line) > 0.42 * height and mine._room(place, state):
                        return float(walks[0]), float(till), tuple(place)
            back = [t for t in walks if np.linalg.norm(way(t) - begin) > 0.6 * height]
            return float((back or walks[:1])[-1]), float(till), None
    return None


def _give_way(performances):
    """Everybody goes around the others, as these would go if nobody was in their way: so nobody waits for what somebody
    else makes of it. Two that meet don't go around each other, and who never comes near is left alone.
    On which side: where the other one is not when they are nearest, and to the right of who comes straight at it. Both
    work that out from the same two ways, so they don't choose the same side."""
    partners = {rig: {cue.live["with"] for cue in one.take.cues if cue.kind == "meet" and cue.enabled}
                for rig, one in performances.items()}
    ways = {rig: path(one.plain) for rig, one in performances.items()}
    holds = {rig: [] for rig in performances}
    first = {}                                  # who waits -> for whom
    for rig, one in performances.items():
        for other, there in performances.items():
            if other != rig and other not in first.get(rig, ()) and rig not in first.get(other, ()):
                wait = _waits(one.plain, there.plain, ways[rig], ways[other], one.preview.height)
                if wait is not None:
                    holds[rig].append(wait)
                    first.setdefault(rig, []).append(other)
    for rig, one in sorted(performances.items(), key=lambda item: item[0] not in first):       # who waits is worked out first
        near = []
        for other, there in performances.items():
            if other == rig or other in partners[rig] or rig in partners[other]:
                continue
            does = there.doll if rig in first.get(other, ()) else there.plain       # it is known where that one waits
            goes = path(does)
            last = max(one.plain.duration, does.duration)
            reach = 1.6 * max(one.preview.height, there.preview.height)
            times = np.arange(0.0, last + 0.05, 0.2)
            apart = [float(np.linalg.norm(ways[rig](t) - goes(t))) for t in times]
            if min(apart) < reach:
                nearest = float(times[int(np.argmin(apart))])
                ahead = flat(ways[rig](nearest + 0.4) - ways[rig](nearest - 0.4))
                to = goes(nearest) - ways[rig](nearest)
                beside = float(ahead[0] * to[1] - ahead[1] * to[0]) / max(1e-6, float(np.linalg.norm(ahead)))
                near.append((does, goes, 0.16 * there.preview.height, 1 if beside < -0.10 else -1))
        one.avoid(near, holds[rig])


HIT = tuple((role, 0.105) for role in ("head", "chest", "spine_low", "pelvis"))
CATCH = (("chest", 0.20), ("head", 0.08), ("spine_low", 0.105), ("pelvis", 0.105))


def _flight(performances, one, cue, gone, catchers):
    """(when, where, who, which part, which way it came) a thing that is thrown meets somebody, or None."""
    size, when = float(cue.live["size"]), gone[0]
    before = one._flies(gone, when, size)
    for step in range(1, 181):
        time = when + step / 60.0
        at = one._flies(gone, time, size)
        if step > 3 and abs(at[2] - before[2]) < 1e-6:      # it is on the ground
            return None
        struck = next(((other, role) for other in performances.values() if other is not one
                       for role, near in (CATCH if getattr(other.take, "rig", None) in catchers else HIT)        # caught in front of the chest
                       if np.linalg.norm(other.body(time)[0].joints[INDEX[role]] - at) < near * other.preview.height + 0.5 * size), None)
        if struck is not None:
            way = flat(at - before)
            return time, at, struck[0], struck[1], way / max(1e-6, float(np.linalg.norm(way)))
        before = at
    return None


def _hits(performances):
    """A thing that is thrown and meets somebody on its way stops there, and who is hit is pushed by it. One it was
    thrown to turns to it and catches it. Returns whether anybody was hit."""
    found, seen = False, set()
    for _ in range(3):                          # what is caught can be thrown on: that is found in the next round
        news = False
        for one in performances.values():
            for cue, gone in getattr(one, "thrown", lambda: ())():
                if (id(one), cue.id, round(gone[0] * 1000)) in seen:
                    continue
                seen.add((id(one), cue.id, round(gone[0] * 1000)))
                mark = f"{cue.id}@{round(gone[0] * 1000)}"      # this throw of it: it can be thrown again
                news = True
                catchers = {told.live.get("at") for told in one.take.cues if told.enabled and told.kind == "gesture"
                            and told.live.get("gesture") == "throw" and told.live.get("catch")}
                met = _flight(performances, one, cue, gone, catchers)
                if met is None:
                    continue
                time, at, other, role, way = met
                found = True
                if getattr(other.take, "rig", None) in catchers:      # it stands and turns to who throws, a moment before
                    begin = max(0.0, time - 2.6)    # time to come to a stop and to turn around
                    stands = other.body(begin)[0].joints[INDEX["pelvis"]]
                    other.faces[mark] = {"start": begin, "pause": time - begin + 1.0, "face": math.atan2(-way[1], -way[0]),
                                           "place": [float(stands[0]), float(stands[1]), float(other.track.floor)]}
                    other.build()
                    again = next((new for same, new in one.thrown() if same.id == cue.id and round(new[0] * 1000) == round(gone[0] * 1000)),
                                 None)              # the same throw, aimed at where it stands now
                    if again is not None:
                        gone = again
                        met = _flight(performances, one, cue, gone, catchers) or met
                        time, at, other, role, way = met
                    one.stops[mark] = time, at
                    if getattr(other.take, "rig", None) in catchers:
                        one.caught[mark] = other
                        other.catches[mark] = time, at, way, float(cue.live["size"]), cue
                        other._poses.clear()
                        continue
                other.shoves[f"{mark}:hit"] = {"start": time, "push": (way * 2.2).tolist(), "amount": 0.35 + 0.45 * gone[4],
                                                 "role": "head" if role == "head" else "chest", "pause": 0.6,
                                                 "late": True}       # also after what it does is over: it stands there
                one.stops[mark] = time, at
                other.build()
        if not news:
            break
    return found


def settle(performances):
    """Works out when each pair is together, and lets whoever comes first wait for the other. `performances`: rig -> one."""
    pairs = []
    for rig, one in performances.items():
        for cue in one.take.cues:
            if cue.kind != "meet" or not cue.enabled or cue.live["with"] <= rig:
                continue
            other = performances.get(cue.live["with"])
            same = next((c for c in other.take.cues if c.id == cue.id and c.enabled and c.kind == "meet"), None) if other else None
            if same is not None:
                pairs.append((cue.start, cue, one, same, other))
    for one in performances.values():
        one.meetings, one.pauses, one.shoves, one.stops, one.cast = {}, {}, {}, {}, performances
        one.caught, one.catches, one.faces = {}, {}, {}
        one.build()
    _give_way(performances)
    for _, cue, one, same, other in sorted(pairs, key=lambda pair: pair[0]):
        for who in (one, other):
            who.build()
        there = [who.doll.arrives(cue.id) for who in (one, other)]
        if None in there:                       # one of them never gets there
            continue
        begin = max(there) + WAIT
        end = begin + max(1.2 if cue.live["act"] != "hug" else 1.7, cue.duration)
        if cue.live["act"] == "push":
            end = begin + SHOVE + 1.5          # it watches what it has done
            giver, taker = (other, one) if cue.live.get("part") == "other" else (one, other)
            line = next(c for c in giver.take.cues if c.id == cue.id).live["line"]
            taker.shoves[cue.id] = {"start": begin + SHOVE, "push": [2.6 * math.cos(line), 2.6 * math.sin(line), 0.0], "role": "chest",
                                    "amount": cue.amount, "pause": cue.duration, **({"fall": True} if cue.live.get("fall") else {})}
        for who, at, its, partner in ((one, there[0], cue, other), (other, there[1], same, one)):
            who.pauses[cue.id] = end - at + (0.35 if cue.live["act"] == "hug" else 0.0)
            who.meetings[cue.id] = Meeting(its, partner, begin, end, 1.0 - who.preview.height / partner.preview.height)
            if cue.live["act"] == "give":
                who.meetings[cue.id].side = who.gives_with(its)
    for one in performances.values():
        one.build()
    _give_way(performances)
    if _hits(performances):
        _give_way(performances)
