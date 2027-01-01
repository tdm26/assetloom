"""Where a character stands to use what is in the scene: the handle of a door, a free chair at a table.

What the things are, Blender says (hosts/blender/animation_doors and animation_things); this only works with the numbers.
All places are in the world, as (x, y)."""
from __future__ import annotations

import math
import re

SHOULDER, ARM, SIDE = 0.82, 0.40, 0.11      # of the height: how high the shoulder is, how far a hand gets from it, how far it is to the side
ROOM = 0.15                                 # of the height: this much is free between the middle of the body and a leaf
TABLE = re.compile(r"table|desk|counter|\bbar\b", re.I)


def in_world(thing, moved, point):
    """A point of a thing (x, y in its own directions) in the scene. `moved`: what the take says about the thing."""
    turn = thing.get("turn", 0.0) + moved.get("turn", 0.0)
    at = moved.get("to") or thing["at"]
    return (at[0] + point[0] * math.cos(turn) - point[1] * math.sin(turn), at[1] + point[0] * math.sin(turn) + point[1] * math.cos(turn))


def door_in_world(thing, moved, door):
    """A door of a thing where the thing stands now."""
    return {**door, "thing": thing["name"], "hinge": in_world(thing, moved, door["hinge"]), "way": door["way"] + thing.get("turn", 0.0) + moved.get("turn", 0.0),
            "floor": thing.get("ground", 0.0) + door["low"]}


def _on(door, angle, far, out=0.0):
    way = door["way"] + angle
    return (door["hinge"][0] + far * math.cos(way) - out * math.sin(way), door["hinge"][1] + far * math.sin(way) + out * math.cos(way))


def side_of(door, spot):
    """1 or -1: on which side of the closed door somebody is."""
    x, y = spot[0] - door["hinge"][0], spot[1] - door["hinge"][1]
    return 1 if y * math.cos(door["way"]) - x * math.sin(door["way"]) >= 0.0 else -1


def _leaf_from(door, angle, spot):
    """How far a place is from the leaf at this angle."""
    x, y = spot[0] - door["hinge"][0], spot[1] - door["hinge"][1]
    way = door["way"] + angle
    along, off = x * math.cos(way) + y * math.sin(way), y * math.cos(way) - x * math.sin(way)
    return math.hypot(off, along - min(door["wide"], max(0.0, along)))


def _stand(door, now, to, person, height, hands):
    """(how good it is, place, the angle it looks to, hand, how much of the way the hand goes along) of the best place to
    swing the leaf from `now` to `to`, or None."""
    low = door["high"] - SHOULDER * height
    if abs(low) > ARM * height:
        return None
    reach = math.sqrt((ARM * height) ** 2 - low * low)
    steps = [now + (to - now) * k / 8 for k in range(9)]
    start = _on(door, now, door["grip"])
    best = None
    for ring in (0.20, 0.25, 0.30, 0.35, 0.40):
        for k in range(24):
            turn = k * math.tau / 24
            spot = (start[0] + ring * height * math.cos(turn), start[1] + ring * height * math.sin(turn))
            if min(_leaf_from(door, angle, spot) for angle in steps) < ROOM * height:
                continue
            # the wall goes on beside the door, and the place must not be in it
            x, y = spot[0] - door["hinge"][0], spot[1] - door["hinge"][1]
            if abs(y * math.cos(door["way"]) - x * math.sin(door["way"])) < 0.17 * height:
                continue
            middle = _on(door, now + (to - now) * 0.25, door["grip"])
            face = math.atan2(middle[1] - spot[1], middle[0] - spot[0])
            for hand in hands:
                sign = -1.0 if hand == "r" else 1.0
                shoulder = (spot[0] - sign * SIDE * height * math.sin(face), spot[1] + sign * SIDE * height * math.cos(face))
                near = [math.dist(shoulder, _on(door, angle, door["grip"])) <= reach for angle in steps]
                if not near[0]:
                    continue
                along = next((n for n, one in enumerate(near) if not one), len(near)) / len(near)
                walk = math.dist(spot, person) + (1.5 if side_of(door, spot) != side_of(door, person) else 0.0)
                good = along - 0.25 * walk / height - (0.0 if hand == hands[0] else 0.03) - abs(ring - 0.28)
                if best is None or good > best[0]:
                    best = good, spot, face, hand, along
    return best


def use_door(door, now, person, height, hands=("r", "l"), through=False):
    """What a character has to do to open this door, or to close it when it is open (`now`: its angle). `person`: where the
    character is; `hands`: those that are free, the better one first. Returns what the cue needs, or None: it can't get at it."""
    opens = abs(now) < math.radians(20)
    hands = tuple(hands)
    if not hands:
        return None
    found = None
    side = side_of(door, person)
    for to in ([end for end in door["most"] if abs(end) > math.radians(40)] if opens else [0.0]):
        one = _stand(door, now, to, person, height, hands)
        if one is None:
            continue
        good = one[0] + (0.35 if opens and to * side < 0.0 else 0.0)        # away from it is easier: the way through is free then
        if found is None or good > found[0]:
            found = good, to, one
    if found is None:
        return None
    _, to, (_, spot, face, hand, _) = found
    result = {"seat": [spot[0], spot[1], door["floor"]], "face": face, "door": {"thing": door["thing"], "part": door["part"], "to": to, "hand": hand}}
    if side_of(door, spot) != side:             # through the opening to get there
        result["via"] = [*_on(door, 0.0, 0.55 * door["wide"]), door["floor"]]
    if through and opens:
        beyond = -side_of(door, spot)
        result["door"]["through"] = [[*_on(door, 0.0, 0.54 * door["wide"], out), door["floor"]]
                                     for out in (-0.16 * beyond * height, 0.30 * beyond * height, 0.85 * beyond * height)]
    return result


def walk_through(door, person, height):
    """The places to go by, and where to, through a door that is open."""
    beyond = -side_of(door, person)
    via = [[*_on(door, 0.0, 0.54 * door["wide"], out), door["floor"]] for out in (-0.30 * beyond * height, 0.20 * beyond * height)]
    return via, [*_on(door, 0.0, 0.54 * door["wide"], 0.85 * beyond * height), door["floor"]]


def doors(things, moved, person, height, far=None):
    """[(how far, the door in the world)] the nearest first. `things`: as Blender told them; `moved`: of the take."""
    found = []
    for thing in things:
        own = moved.get(thing["name"], {})
        if own.get("gone"):
            continue
        for door in thing.get("doors", ()):
            door = door_in_world(thing, own, door)
            away = _leaf_from(door, 0.0, person)
            if far is None or away <= far * height:
                found.append((away, door))
    return sorted(found, key=lambda one: one[0])


def door_angle(takes, door, time):
    """How far a door is open at this moment, by the cues of everybody who uses it."""
    told = [(cue.start, cue.live["door"]["to"]) for take in takes for cue in take.cues
            if cue.enabled and cue.kind == "gesture" and cue.live.get("door") and cue.start < time + 1e-6
            and (cue.live["door"]["thing"], cue.live["door"]["part"]) == (door["thing"], door["part"])]
    return max(told)[1] if told else 0.0


# ------------------------------------------------------------ seats and tables
def seats(things, moved):
    """Every seat in the scene: {"thing", "name", "at", "front", "floor", "part"}; `part` is the number of it in a world."""
    found = []
    for thing in things:
        own = moved.get(thing["name"], {})
        if own.get("gone"):
            continue
        turn = thing.get("turn", 0.0) + own.get("turn", 0.0)
        if thing.get("seat") is not None and not TABLE.search(thing["name"]):
            found.append({"thing": thing["name"], "name": thing["name"], "part": None, "at": in_world(thing, own, thing["mid"]),
                          "front": turn + thing["front"], "floor": thing.get("ground", 0.0), "deep": thing.get("deep", 0.2),
                          "size": thing.get("size", (0.6, 0.6))})
        for number, one in enumerate(thing.get("seats", ()) if thing.get("seat") is None else ()):
            off = own.get("parts", {}).get(one["name"], (0.0, 0.0))     # it was moved back from its table
            mid = (one["mid"][0] + off[0], one["mid"][1] + off[1])
            found.append({"thing": thing["name"], "name": one["name"], "part": number, "at": in_world(thing, own, mid),
                          "front": turn + one["front"], "floor": thing.get("ground", 0.0) + one.get("floor", 0.0),
                          "deep": one.get("deep", 0.2), "size": one.get("size", (0.6, 0.6))})
    return found


def tables(things, moved):
    """Every table in the scene: {"name", "at" (its middle), "wide" (half of its size, in its own directions), "turn"}."""
    found = []
    for thing in things:
        own = moved.get(thing["name"], {})
        if own.get("gone"):
            continue
        turn = thing.get("turn", 0.0) + own.get("turn", 0.0)
        parts = list(thing.get("tables", ()))
        for one in parts:
            found.append({"name": one["name"], "at": in_world(thing, own, one["mid"]), "turn": turn,
                          "wide": [half / 2 for half in one["size"]], "floor": thing.get("ground", 0.0),
                          "high": thing.get("ground", 0.0) + one["high"] if one.get("high") is not None else None})
    return found


def stairs(things, moved):
    """All stairs in the scene: {"thing", "low", "high": where somebody stands before them and on top, "steps"}."""
    found = []
    for thing in things:
        own = moved.get(thing["name"], {})
        for one in () if own.get("gone") else thing.get("stairs", ()):
            low, high = ([*in_world(thing, own, one[end][:2])[:2], thing.get("ground", 0.0) + one[end][2]] for end in ("low", "high"))
            found.append({"thing": thing["name"], "low": low, "high": high, "steps": one["steps"]})
    return found


def lay_on(table, chairs, person, height, deep=None, long=0.0):
    """(where a hat or glasses go on a table, where the character stands for it, the angle it looks to): the nearest place
    at its edge where no chair stands. `long`: clothes need that much of the table. None when there is no such place."""
    if table.get("high") is None:
        return None
    c, s = math.cos(table["turn"]), math.sin(table["turn"])
    world = lambda x, y: (table["at"][0] + x * c - y * s, table["at"][1] + x * s + y * c)    # noqa: E731
    best = None
    for side in range(4):
        across, along = side % 2, 1 - side % 2              # out over the long or the short edge
        sign = 1.0 if side < 2 else -1.0
        half, wide = table["wide"][across], table["wide"][along]
        if 2 * half < long:
            continue
        inside = min(deep or 0.13 * height / 1.7 + 0.06, half)         # how far its middle is from the edge
        for k in range(-4, 5):
            at = [0.0, 0.0]
            at[along], at[across] = k / 4 * max(0.0, wide - (0.4 if deep else 0.2)), sign * (half + 0.13 * height)
            stand = world(*at)
            if any(math.dist(stand, chair["at"]) < 0.12 * height + 0.5 * max(chair["size"]) for chair in chairs):
                continue
            at[across] = sign * (half - inside)
            spot, far = world(*at), math.dist(stand, person)
            if best is None or far < best[0]:
                best = far, [*spot, table["high"]], [*stand, table["floor"]], math.atan2(spot[1] - stand[1], spot[0] - stand[0])
    return best[1:] if best else None


def at_table(seat, table):
    """How far a seat is from the edge of a table that it looks to, or None: it stands elsewhere, or looks away."""
    x, y = seat["at"][0] - table["at"][0], seat["at"][1] - table["at"][1]
    c, s = math.cos(table["turn"]), math.sin(table["turn"])
    own = (x * c + y * s, y * c - x * s)
    edge = [max(-half, min(half, value)) for half, value in zip(table["wide"], own)]
    gap = math.dist(edge, own)
    if gap > 1.0:
        return None
    way = (edge[0] - own[0], edge[1] - own[1]) if gap > 0.05 else (-own[0], -own[1])
    aim = math.atan2(way[1], way[0]) + table["turn"]
    return gap if abs(math.remainder(seat["front"] - aim, math.tau)) < math.radians(50) else None


def pull_out(seat, table, height):
    """How far a chair has to go back, away from the table, so that somebody can stand before it to sit down."""
    far = 0.15 * seat["deep"] + 0.23 * height
    ahead = (math.cos(seat["front"]), math.sin(seat["front"]))
    c, s = math.cos(table["turn"]), math.sin(table["turn"])
    for back in range(0, 81, 2):
        spot = (seat["at"][0] + (far - back / 100) * ahead[0], seat["at"][1] + (far - back / 100) * ahead[1])
        x, y = spot[0] - table["at"][0], spot[1] - table["at"][1]
        own = (x * c + y * s, y * c - x * s)
        if math.hypot(*(max(0.0, abs(value) - half) for half, value in zip(table["wide"], own))) >= 0.09 * height:
            return back / 100
    return 0.8


def taken(takes, seat):
    """Who sits there: the name of a character that is told to, or ''."""
    for take in takes:
        for cue in take.cues:
            if cue.enabled and cue.kind == "gesture" and cue.live.get("gesture") == "sit" and "seat" in cue.live:
                if math.dist(cue.live["seat"][:2], seat["at"]) < 0.75 and abs(math.remainder(cue.live["face"] - seat["front"], math.tau)) < 0.3:
                    return take.rig
    return ""


def free_chair(things, moved, takes, rig, person, table=None):
    """(the seat to sit on at a table, None) or (None, why not): the nearest one that looks to it and that nobody else has."""
    here = tables(things, moved)
    if table is not None:
        here = [one for one in here if one["name"] == table]
    if not here:
        return None, "There is no table in the scene."
    fit = [seat for seat in seats(things, moved) if any(at_table(seat, one) is not None for one in here)]
    if not fit:
        return None, "No chair stands at the table and looks to it. Put one there with Add a thing…, then ask again."
    free = [seat for seat in fit if taken([take for take in takes if take.rig != rig], seat) == ""]
    if not free:
        return None, "Every chair at the table is taken."
    return min(free, key=lambda seat: math.dist(seat["at"], person)), None
