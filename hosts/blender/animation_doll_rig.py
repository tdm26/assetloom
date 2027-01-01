"""Between the doll and the rig in the Blender scene: reads the source motion, and puts the doll's pose on the bones."""
from __future__ import annotations

from contextlib import contextmanager
import math
import re
import zlib

import bmesh
import bpy
from mathutils.bvhtree import BVHTree
from mathutils import Matrix, Quaternion, Vector
import numpy as np

import animation_doll as doll
import animation_together as together
from animation_wear_hands import Wears


_MHX_LIMBS = ("upper_arm", "forearm", "hand", "thigh", "shin", "foot", "toe")


def _rotation(matrix):
    q, _ = np.linalg.qr(matrix)
    return q * np.sign(np.sum(q * matrix, axis=0))


def missing(preview):
    return [role for role in doll.NEEDED if role not in preview.roles]


def rocks(take):
    return [cue for cue in take.cues if cue.enabled and cue.kind == "rock"]


def spot_mesh(size):
    """A thin puddle."""
    form = bmesh.new()
    rim = [form.verts.new((math.cos(a) * r, math.sin(a) * r, size * 0.006)) for a, r in
           ((k * math.tau / 28, size * (0.5 + 0.035 * math.sin(3 * k * math.tau / 28 + 1) - 0.035)) for k in range(28))]
    middle = form.verts.new((0.0, 0.0, size * 0.012))
    for k, vertex in enumerate(rim):
        form.faces.new((middle, vertex, rim[(k + 1) % len(rim)]))
    mesh = bpy.data.meshes.new("AssetLoom slippery spot")
    form.to_mesh(mesh)
    form.free()
    return mesh


def rock_mesh(size, name, slick=False):
    """A small stone lying on the ground: a ball that is squeezed and has flat spots. The same name gives the same stone."""
    if slick:
        return spot_mesh(size)
    form = bmesh.new()
    bmesh.ops.create_icosphere(form, subdivisions=2, radius=size / 2.0)
    random = np.random.default_rng(zlib.crc32(name.encode()))
    cuts = random.normal(size=(9, 3))
    cuts /= np.linalg.norm(cuts, axis=1, keepdims=True)
    for vertex in form.verts:
        point = np.array(vertex.co)
        for cut in cuts:
            over = point @ cut - size * 0.40
            if over > 0:
                point = point - cut * over
        vertex.co = point * (1.0, 1.0, 0.8)
    lowest = min(vertex.co.z for vertex in form.verts)
    for vertex in form.verts:
        vertex.co.z -= lowest
    mesh = bpy.data.meshes.new("AssetLoom rock")
    form.to_mesh(mesh)
    form.free()
    return mesh


class RockPreview:
    """Adds the take's rocks to the picture for the window. Only what changed is sent."""

    def __init__(self, height=1.0):
        self.height = height                    # of the character
        self.shown = {}

    def add(self, payload, take, ground=None, rolled=None, others=()):
        """`others`: (take, rolled) of the characters that are not directed now. Their rocks are only looked at."""
        data = []
        wanted = {f"rock:{cue.id}": (cue, rolled, True) for cue in rocks(take) if not cue.live.get("thing")} if take else {}
        for its, roll in others:
            wanted.update({f"rock:{cue.id}": (cue, roll, False) for cue in rocks(its) if not cue.live.get("thing")})
        for cue in take.cues if take else ():
            if cue.enabled and cue.kind in ("go", "look", "meet") and "place" in cue.live:
                x, y, z = cue.live["place"]
                if ground is not None and cue.kind == "go":     # on the step that is there
                    z = max(z, ground(x, y, z + self.height) or z)
                payload["handles"][f"place:{cue.id}"] = (x, z, -y)
        for name in [name for name in self.shown if name not in wanted]:
            payload["removed"].append(name)
            del self.shown[name]
        for name, (cue, rolled, own) in wanted.items():
            at, size = cue.live["place"], cue.live["size"]
            place = [float(a + b) for a, b in zip(at, rolled(cue))] if rolled else at      # the handle stays where it was put
            slick = bool(cue.live.get("slick"))
            if own:
                payload["handles"][name] = (at[0], at[2] + size * (0.02 if slick else 0.4), -at[1])
            old = self.shown.get(name)
            if old is None or old[0] != size:
                points, normals = self._shape(size, cue.id, slick)
            elif old[1] != place:
                points, normals = old[2:]
            else:
                continue
            self.shown[name] = size, list(place), points, normals
            topology = None
            moved = (points + np.array((place[0], place[2], -place[1]))).astype("<f4")
            data += [moved.tobytes(), normals.tobytes()]
            if old is None or old[0] != size:
                data.append(np.arange(len(points), dtype="<u4").tobytes())
                topology = {"index_count": len(points), "color": (0.30, 0.46, 0.58) if slick else (0.42, 0.39, 0.36), "character": False}
            payload["parts"].append({"id": name, "count": len(points), "topology": topology})
        return b"".join(data)

    @staticmethod
    def _shape(size, name, slick):
        mesh = rock_mesh(size, name, slick)
        try:
            corners = np.array([[mesh.vertices[v].co for v in face.vertices] for face in mesh.polygons])
        finally:
            bpy.data.meshes.remove(mesh)
        corners = np.stack((corners[..., 0], corners[..., 2], -corners[..., 1]), axis=-1)
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        return corners.reshape(-1, 3), np.repeat(normals, 3, axis=0).astype("<f4")


class Ground:
    """The top of everything in the scene that is not a character, asked for once for each small tile."""

    def __init__(self, preview):
        points, faces = [], []
        depsgraph = bpy.context.evaluated_depsgraph_get()
        doors = getattr(preview, "doors", None)
        open_ = doors.out_of_the_way() if doors is not None else ()
        for obj in preview.layer.objects:
            if not preview.is_prop(obj) or obj.name in open_:
                continue
            evaluated = obj.evaluated_get(depsgraph)
            mesh, world = evaluated.data, evaluated.matrix_world
            if len(mesh.polygons) > 400_000:
                continue
            start = len(points)
            points.extend(world @ vertex.co for vertex in mesh.vertices)
            faces.extend(tuple(start + v for v in face.vertices) for face in mesh.polygons)
        self.tree = BVHTree.FromPolygons(points, faces) if faces else None
        self.tile = preview.height * 0.008
        self.known = {}

    def __call__(self, x, y, z):
        """Height of the ground at x, y that is not higher than z. None where there is nothing."""
        if self.tree is None:
            return None
        key = round(x / self.tile), round(y / self.tile), round(z / (self.tile * 4))
        if key not in self.known:
            x, y, z = key[0] * self.tile, key[1] * self.tile, key[2] * self.tile * 4
            found, aside = self._below(x, y, z), 2.5 * self.tile
            for dx, dy in ((aside, 0.0), (0.0, aside)):         # a crack between two parts is no hole
                one = self._below(x + dx, y + dy, z)
                if one is not None and (found is None or one > found + 8 * self.tile):
                    other = self._below(x - dx, y - dy, z)
                    if other is not None and (found is None or other > found + 8 * self.tile):
                        found = min(one, other)
            self.known[key] = found
        return self.known[key]

    def _below(self, x, y, z):
        place = self.tree.ray_cast(Vector((x, y, z)), Vector((0, 0, -1)))[0]
        return place.z if place else None

    def near(self, x, y, z, far):
        """Whether something is closer than `far` to this point."""
        return self.tree is not None and self.tree.find_nearest(Vector((x, y, z)), far)[0] is not None

    def wall(self, start, way, far):
        """How far it is to the next thing in this direction, at most `far`."""
        if self.tree is None:
            return far
        _, _, _, distance = self.tree.ray_cast(Vector(start), Vector(way), far)
        return far if distance is None else distance


# l_index1 and lIndex1 on DAZ rigs, f_index.01.L on MHX and Rigify
_FINGER = re.compile(r"(?:([lr])_?(?:index|mid|ring|pinky)([123])|f_(?:index|middle|ring|pinky)\.0([123])\.([lr]))$", re.I)
_CLOSED = (0.65, 0.85, 0.45)                    # radians for the three joints of a finger, around somebody's hand
# what the character is doing, by the mode of the doll
def _travel(hips, fps):
    """How far the animation has carried the hips over the ground at each frame, without the sway of the steps."""
    span = max(1, round(0.5 * fps))
    padded = np.concatenate((np.repeat(hips[:1], span, 0), hips, np.repeat(hips[-1:], span, 0)))
    # the ends go on as they were going, so the first and last steps are not held back
    padded[:span] += (hips[0] - hips[min(span, len(hips) - 1)]) * (np.arange(span, 0, -1) / span)[:, None]
    padded[-span:] += (hips[-1] - hips[max(0, len(hips) - 1 - span)]) * (np.arange(1, span + 1) / span)[:, None]
    window = np.ones(2 * span + 1) / (2 * span + 1)
    smooth = np.stack([np.convolve(padded[:, axis], window, "valid") for axis in range(3)], 1)
    way = smooth - smooth[0]
    way[:, 2] = 0.0
    return way


GOES, PICKS = ":to", ":pick"                # after a cue's id: it goes to the thing, and picks it up
GRASP = 0.9                                 # seconds into picking up: the hand is down and closes around the thing
BOTH = 0.18                                 # a thing wider than this (for a body of 1.7 m) is carried between both hands
DEEP = 1.22         # a thing on the ground: so much deeper than the pick-up gesture bends by itself
ONE_HAND = 0.11     # a hand closes around a thing that is this thin somewhere, for a figure of 1.7 m
FLAT = 0.32         # and holds a flat thing at its rim up to this width
REACH = (0.30, 0.09)                        # of its height: how far before the thing it stands, and how far to its left
_HAPPENED = ("", "catching", "gathering", "looking", "going on", "falling", "")
_TOLD = ("", "stopping", "stopping", "waiting", "going on", "", "walking")


class Performance:
    """One take on one rig. Kept between frames; `use` finds out what a changed take makes necessary."""

    def __init__(self, preview):
        self.preview = preview
        self.track = self.doll = self.take = None
        self._read = self._happened = self._hand = self._ground = None
        self._moved = (0, 0)
        self.missing = missing(preview)
        self.meetings, self.pauses, self.shoves = {}, {}, {}        # what it does with somebody else, see animation_together
        self._poses = {}
        self.wears = Wears(self)                # its hat and glasses, see animation_wear
        self._let = {}                          # when the hand lets go of a door, see _leaves
        self._digits = self._girth = None
        self.plain, self._seen = None, ()       # what it does when nobody is in its way, and those it goes around
        self._gone = {}                         # what left a hand, see _let_go
        self.grips = {}                         # thing -> (its matrix in the right hand's frame, finger dials) or None
        self._sided = {}                        # (thing, side) -> the same, for each hand that had it: see grip_in
        self._wides = {}                        # thing -> how wide it is where a hand would go around it
        self.stops = {}                         # thing -> (when, where) it hit somebody, see animation_together
        self.caught = {}                        # thing -> who caught what this one threw
        self.faces = {}                         # thing -> where it stands and turns to, to catch it
        self.catches = {}                       # thing -> (when, where, which way it came, its size, its cue) this one catches it
        self.cast = {}                          # rig -> the others of the scene, for what it throws at one of them
        self._still, self._travel = False, None  # it stays in place, and where its animation would have taken it
        self._jumps = []
        self._sank = {}                         # seam -> how much higher the hips were just before it than just after it
        self._before = {}                       # seam -> how every bone was turned just before the part that is cut out

    SOFT = 0.3                                  # seconds in which the pose before a cut goes over into the one after it

    def _soften(self, inside):
        """After a part that was cut out, the bones turn from where they were into where the animation has them now."""
        preview = self.preview
        for _, _, seam in self._jumps:
            since = inside - seam
            before = self._before.get(seam)
            if not 0.0 <= since < self.SOFT or not before:
                continue
            left = 1.0 - doll.ease((since + 0.5 / self.take.fps) / self.SOFT)
            for bone in preview.rig.pose.bones:
                was = before.get(bone.name)
                if was is None:
                    continue
                place, now, size = bone.matrix_basis.decompose()
                if now.rotation_difference(was).angle < 1e-4:
                    continue
                preview._remember_pose(bone)
                bone.matrix_basis = Matrix.LocRotScale(place, now.slerp(was, left), size)
            preview.layer.update()
            high = self._sank.get(seam, 0.0) * left
            if abs(high) > 1e-4:                # the hips come from the height they had, not at once
                hips = self._carrier()
                there = hips.matrix.copy()
                there.translation += preview.rig.matrix_world.to_3x3().inverted_safe() @ Vector((0.0, 0.0, high))
                preview._remember_pose(hips)
                hips.matrix = there
                preview.layer.update()

    # ------------------------------------------------------------ reading
    def _source_key(self, take):
        old = [repr(cue) for cue in take.cues if cue.enabled and cue.kind not in self.live_kinds]
        return take.first, take.last, take.fps, repr(take.place), tuple(old), tuple(take.left_out())

    def use(self, take, model, progress=lambda text: None, cancelled=lambda: False):
        if self.missing:
            raise ValueError("This character has no bones AssetLoom knows for: " + ", ".join(self.missing))
        self.take, self.live_kinds, self._happen = take, model.LIVE, ("rock", "push", *model.DIRECTIONS)
        self._free_joints()
        extra = sum(cue.duration for cue in take.cues if cue.enabled and cue.kind == "extend")
        key = self._source_key(take)
        if key != self._read:
            self.preview.stand(take.place)
            self.source = model.from_dict(model.to_dict(take))
            self.source.cues = [cue for cue in self.source.cues if cue.kind not in model.LIVE]
            self._samples = self._bake(self.source, progress, cancelled)
            self._sole = self._soles(self.source, self._samples[0])
            self._sits = self._seated(self.source)
            self._read, self.track = key, None
        still = bool(getattr(take, "still", False))
        if self.track is None or self.track.wanted != extra or still != self._still:
            joints, tips, turns, rest, rest_tips, forward = self._samples
            self._still, self._travel = still, np.zeros((len(joints), 3))
            self._jumps, self._before, self._sank = [], {}, {}  # where a part of the animation is missing, it goes on from where it was
            hips = joints[:, doll.INDEX["pelvis"]]
            for seam in take.seams():
                i = math.ceil(seam * take.fps - 1e-9)
                if 2 <= i < len(joints):
                    self._jumps.append((i, doll.flat(hips[i] - hips[i - 1]) - doll.flat(hips[i - 1] - hips[i - 2]), seam))
            if self._jumps:
                joints, tips = joints.copy(), tips.copy()
                for i, jump, _ in self._jumps:
                    joints[i:] -= jump
                    tips[i:] -= jump
            if still:                           # on the spot: without the way the animation takes it along the ground
                self._travel = _travel(joints[:, doll.INDEX["pelvis"]], take.fps)
                joints, tips = joints - self._travel[:, None, :], tips - self._travel[:, None, :]
            self.track = doll.Track(take.fps, joints, tips, turns, rest, rest_tips, forward, self.preview.height, extra, self._sole, self._sits)
            self._happened = None
        self.build(progress)

    def build(self, progress=lambda text: None):
        take = self.take
        events = [{"id": cue.id, "kind": cue.kind, "start": 0.0 if cue.kind == "rock" else cue.start,
                   "amount": cue.amount, "pause": self.pauses.get(cue.id, cue.duration if cue.duration > 0.02 else 0.0),
                   "role": cue.role, **cue.live} for cue in take.cues if cue.enabled and cue.kind in self._happen
                  and not cue.live.get("carry")]
        for cue in take.cues:                   # a thing that is picked up: it goes there, bends down, and has it
            if cue.enabled and cue.kind == "rock" and cue.live.get("carry"):
                high = float(cue.live["place"][2])      # on a table or a shelf it stands on the floor before it: see below
                events += [{"id": f"{cue.id}{GOES}", "kind": "go", "start": cue.start, "amount": 1.0, "pause": 2.7,
                            "place": self._beside(cue), "lies": high, "around": [float(v) for v in cue.live["place"][:2]]},
                           {"id": f"{cue.id}{PICKS}", "kind": "gesture", "gesture": "pick something up", "start": cue.start,
                            "amount": 1.0, "pause": 2.6, "after": f"{cue.id}{GOES}", "lies": high,
                            **({"side": "l"} if cue.live.get("side") == "l" else {})}]
        for event in events:                    # its hat or glasses
            if event["kind"] == "gesture" and "wear" in event:
                event["gesture"] = f"wear {event['wear']['do']}"
                cloth = self.wears.cloth(event["wear"]["piece"])
                if cloth == "jacket" and event["wear"]["do"] in ("off", "on"):
                    event["gesture"] = "wear jacket"
                elif cloth not in (None, "jacket") and event["wear"]["do"] != "down":
                    way = f"{cloth}-{event['wear'].get('way', 'over')}"
                    event["gesture"] = f"wear {way if way in doll.WEAR_LONG else cloth} {event['wear']['do']}"
                if "place" in event["wear"]:
                    event["low"] = event["wear"]["place"][2] - event["seat"][2] < 0.25 * self.preview.height
        for event in list(events):              # a place it is sent to by another one
            if event["kind"] == "go" and "via" in event:        # before it in the list: the last one that is open counts
                for number, place in enumerate(event["via"]):
                    events.insert(events.index(event), {
                        "id": f"{event['id']}:via{number}", "kind": "go", "start": event["start"], "amount": 1.0, "pause": 0.0,
                        "passing": True, "place": place, **({"after": f"{event['id']}:via{number - 1}"} if number else {})})
                event["after"] = f"{event['id']}:via{len(event['via']) - 1}"
        for event in list(events):              # a seat it was sent to: it walks there and turns its back to it, then sits
            if event["kind"] == "gesture" and "seat" in event:
                goes = f"{event['id']}{GOES}"
                if "via" in event:
                    events.append({"id": f"{goes}:via", "kind": "go", "start": event["start"], "amount": 1.0, "pause": 0.0,
                                   "passing": True, "place": event["via"]})
                events.append({"id": goes, "kind": "meet", "start": event["start"], "amount": 1.0, "pause": event["pause"] + 0.2,
                               "place": event["seat"], "face": event["face"], "clear": 0.0,
                               **({"after": f"{goes}:via"} if "via" in event else {})})
                event["after"] = goes
            if event["kind"] == "gesture" and event.get("door", {}).get("through"):      # open now: it goes on to the other side
                for number, place in enumerate(event["door"]["through"]):
                    events.append({"id": f"{event['id']}:through{number}", "kind": "go", "start": event["start"], "amount": 1.0,
                                   "pause": 0.0, "place": place, "passing": number < len(event["door"]["through"]) - 1,
                                   "after": f"{event['id']}:through{number - 1}" if number else event["id"]})
        for event in events:
            if event["kind"] == "meet" and "act" in event:
                front = self.girth()[0] if event["act"] == "hug" else None
                event.update(place=together.spot(event, self.preview.height, front).tolist(), face=event["line"])
                if event["act"] == "push" and event.get("part") != "other":     # the other one is in the way afterwards
                    event["clear"] = 0.55
        events += [{"id": f"{ident}:shove", "kind": "push", **shove} for ident, shove in self.shoves.items()]
        events += [{"id": f"{ident}:faces", "kind": "meet", "amount": 1.0, "clear": 0.0, **stand} for ident, stand in self.faces.items()]
        events += [{"id": cue.id, "kind": "grab", "start": cue.start, "points": list(cue.points), "latch": cue.latch,
                    "amount": cue.amount, "role": cue.role} for cue in take.cues if cue.enabled and cue.kind == "grab"]
        if getattr(take, "physics", False):
            events.append({"id": "physics", "kind": "physics"})
        real = any(cue.enabled and cue.kind == "ground" for cue in take.cues)
        moved = (getattr(getattr(self.preview, "things", None), "serial", 0), getattr(getattr(self.preview, "doors", None), "serial", 0))
        if moved != self._moved:                # a thing of the scene stands elsewhere now
            self._moved, self._ground, self._happened = moved, None, None
        if real and self._ground is None:
            progress("Reading the ground")
            self._ground = Ground(self.preview)
        stand, tall = None, self.preview.height
        for event in events:                    # a thing that does not lie on the ground it walks on
            high = event.pop("lies", None)
            if high is None:
                continue
            if event["kind"] == "go":
                under = self._ground(event["place"][0], event["place"][1], high - 0.12 * tall) if real else self.track.floor
                stand = high if under is None or not 0.12 * tall < high - under < 0.75 * tall else float(under)
                event["place"] = [event["place"][0], event["place"][1], stand]
            elif stand is not None and high - stand > 0.12 * tall:     # how far down it bends for it: 1 to the ground
                event["reach"] = round(max(0.0, 1.0 - (high - stand) / (0.45 * tall)), 3)
            else:                               # on the ground: down far enough for the hand to be on it
                event["reach"] = DEEP
        doors = getattr(self.preview, "doors", None)
        self._leaves = doors.leaves(take, [one for one in doors.players if one is not self]) if real and doors is not None else []
        if (events, real, self._leaves) != self._happened or self.doll is None:
            self.doll = self.plain = doll.Doll(self.track, events, self._ground if real else None, self._leaves)
            self._seen = ()
            self._happened, self._hand = (events, real, self._leaves), None
            self._poses.clear()

    def _beside(self, cue):
        """Where it stands to pick a thing up: a little before it, with the thing in front of the hand that takes it."""
        at = np.asarray(cue.live["place"], float)
        joints = self.track.at(min(cue.start, self.track.duration))[0]
        to = doll.flat(at - joints[doll.INDEX["pelvis"]])
        far = float(np.linalg.norm(to))
        if far < 0.05 * self.preview.height:
            return at.tolist()
        ahead = to / far
        right = np.array((ahead[1], -ahead[0], 0.0)) * (-1.0 if cue.live.get("side") == "l" else 1.0)
        return (at - ahead * REACH[0] * self.preview.height - right * REACH[1] * self.preview.height).tolist()

    def _reaches(self, time):
        """The hand goes down to the thing that is picked up: `hands` for the doll."""
        found = {}
        for cue in self.take.cues:
            if cue.enabled and cue.kind == "rock" and cue.live.get("carry"):
                pose, state = self.body(time)
                begun = dict(state.acts).get(f"{cue.id}{PICKS}")
                weight = 0.0 if begun is None else doll.ease((time - begun - 0.40) / 0.40) * (
                    1.0 if self._both(cue) else doll.ease((begun + GRASP + 0.45 - time) / 0.35))
                if weight <= 0.0:
                    continue
                ahead = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
                if self._both(cue):
                    found.update(self._between(cue, time, pose, state, begun, ahead))
                    continue
                side = self._side(cue)
                right = np.array((ahead[1], -ahead[0], 0.0)) * (-1.0 if side == "l" else 1.0)     # to the hand's own side
                top = np.asarray(cue.live["place"], float) + doll.UP * 0.75 * float(cue.live["size"])
                shoulder = pose.joints[doll.INDEX[f"upper_arm_{side}"]]
                if np.linalg.norm(top - shoulder) > 0.42 * self.preview.height:     # too far: it takes what it can reach
                    top = shoulder + (top - shoulder) * 0.42 * self.preview.height / np.linalg.norm(top - shoulder)
                found[side] = top, ahead * 0.5 - doll.UP, doll.UP + ahead * 0.3, right - doll.UP * 0.2, weight
        return found

    def _both(self, cue):
        """Whether the thing of this cue is carried between both hands: one that no hand can close around (a ball, a
        box), or a flat one that is too wide to hold at its rim (a tray). A rock that is no thing of the scene goes
        by its size."""
        sizes = self._wide(cue.live["thing"]) if cue.live.get("thing") else None
        scale = self.preview.height / 1.7
        big = (float(cue.live["size"]) > BOTH * scale if sizes is None
               else sizes[0] > ONE_HAND * scale or sizes[1] > FLAT * scale)
        return ("side" not in cue.live and big
                and not any(one is not cue and one.enabled and one.kind == "rock" and one.live.get("carry")
                            for one in self.take.cues))

    def _wide(self, name):
        """The two smaller of the three sizes of a thing of the scene. A hand closes around the smallest: a bottle, a
        hammer, an umbrella or a cup on its saucer fits in one hand, a ball or a box does not. None: not known."""
        if name not in self._wides:
            self._wides[name] = None
            root = self.preview.scene.objects.get(name) if getattr(self.preview, "scene", None) is not None else None
            if root is not None:
                try:
                    import animation_hold
                    points, _ = animation_hold.cloud(root)
                    points = (points - points.mean(0)) * np.array(root.matrix_world.to_scale())
                    _, axes = np.linalg.eigh(np.cov(points.T))
                    self._wides[name] = tuple(float(size) for size in sorted(np.ptp(points @ axes, axis=0))[:2])
                except (ValueError, np.linalg.LinAlgError):
                    pass
        return self._wides[name]

    def _between(self, cue, time, pose, state, begun, ahead):
        """Both hands at the sides of a big thing: down where it lies, then with it in front of the body, until it is
        let go. `hands` for the doll."""
        size, tall = float(cue.live["size"]), self.preview.height
        ends = [when for when in (self._lets_go_at(cue, begun + GRASP + 0.3, state, "r"),) if when is not None]
        ends += [meeting.begin + together.HAND_OVER for meeting in self.meetings.values()
                 if meeting.act == "give" and not meeting.gets and meeting.begin > begun + GRASP]
        weight = doll.ease((time - begun - 0.40) / 0.40) * (1.0 - doll.ease((time - min(ends)) / 0.25) if ends else 1.0)
        if weight <= 0.0:
            return {}
        up = doll.ease((time - begun - GRASP) / 0.45)
        shoulders = 0.5 * (pose.joints[doll.INDEX["upper_arm_r"]] + pose.joints[doll.INDEX["upper_arm_l"]])
        low = np.asarray(cue.live["place"], float) + doll.UP * 0.5 * size
        high = shoulders + ahead * (0.13 * tall + 0.5 * size) - doll.UP * 0.17 * tall
        middle, right, found = low * (1.0 - up) + high * up, np.array((ahead[1], -ahead[0], 0.0)), {}
        over = self.raised(cue.live.get("thing"), time) if up >= 1.0 else 0.0
        if over > 0.0:                          # over the head: the arms go up, the hands stay at its sides
            top = pose.tips[doll.TIPS.index("head")] + doll.UP * (0.07 * tall + 0.5 * size) + ahead * 0.04 * tall
            way = high + (top - high) * over + ahead * 0.16 * tall * math.sin(math.pi * over)      # around the face, not through it
            middle = way
        for side, out in (("r", right), ("l", -right)):
            place = middle + out * (0.5 * size + 0.022 * tall)
            shoulder = pose.joints[doll.INDEX[f"upper_arm_{side}"]]
            far = float(np.linalg.norm(place - shoulder))
            if far > 0.42 * tall:
                place = shoulder + (place - shoulder) * 0.42 * tall / far
            found[side] = (place, ahead * (0.8 - 0.6 * over) - doll.UP * (0.6 - 0.3 * up) * (1.0 - over) + doll.UP * over, out,
                           out - doll.UP * 0.3 * (1.0 - over), weight)
        return found

    def _given(self):
        """(the meeting, the cue of the giver) for each thing that this one is given."""
        found = []
        for meeting in self.meetings.values():
            if meeting.act != "give" or not meeting.gets:
                continue
            giver = meeting.partner
            theirs = dict(giver.body(giver.duration)[1].acts)
            found += [(meeting, cue) for cue in giver.take.cues
                      if cue.enabled and cue.kind == "rock" and cue.live.get("carry")
                      and theirs.get(f"{cue.id}{PICKS}", math.inf) < meeting.begin]
        return found

    def takes_big(self, meeting, cue):
        """Whether what is given at this meeting goes from both hands into both hands: a ball or a box."""
        return meeting.partner._both(cue) and self._both(cue)

    def _taking(self, time):
        """Both hands take a big thing that is given: under it while the giver still has it, then at its sides in front
        of the body, until it is let go. `hands` for the doll."""
        found = {}
        for meeting, cue in self._given():
            if not self.takes_big(meeting, cue):
                continue
            over = meeting.begin + together.HAND_OVER
            pose, state = self.body(min(time, self.duration))
            gone = self._lets_go_at(cue, over, state, "r")
            weight = doll.ease((time - meeting.begin - 0.20) / 0.40) * (1.0 if gone is None else 1.0 - doll.ease((time - gone) / 0.25))
            if weight <= 0.0:
                continue
            size, tall = float(cue.live["size"]), self.preview.height
            front = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
            shoulders = 0.5 * (pose.joints[doll.INDEX["upper_arm_r"]] + pose.joints[doll.INDEX["upper_arm_l"]])
            carried = shoulders + front * (0.13 * tall + 0.5 * size) - doll.UP * 0.17 * tall
            giver = meeting.partner
            theirs = giver._held_between(giver.posed(min(time, over, giver.duration)), size)
            mine = doll.ease((time - over) / 0.5)
            middle, right = theirs * (1.0 - mine) + carried * mine, np.array((front[1], -front[0], 0.0))
            under = (1.0 - mine) * 0.35 * size          # the giver's hands are at its sides: these come from below
            over = self.raised(cue.live.get("thing"), min(time, self.duration)) * mine      # the body stops where its take ends
            if over > 0.0:                      # and up over the head with it, as with what it picked up itself
                top = pose.tips[doll.TIPS.index("head")] + doll.UP * (0.07 * tall + 0.5 * size) + front * 0.04 * tall
                middle = carried + (top - carried) * over + front * 0.16 * tall * math.sin(math.pi * over)
            for side, out in (("r", right), ("l", -right)):
                place = middle + out * (0.5 * size + 0.022 * tall - under) - doll.UP * under - front * under
                shoulder = pose.joints[doll.INDEX[f"upper_arm_{side}"]]
                far = float(np.linalg.norm(place - shoulder))
                if far > 0.42 * tall:
                    place = shoulder + (place - shoulder) * 0.42 * tall / far
                found[side] = (place, front * (0.8 - 0.6 * over) + doll.UP * (0.3 * (1.0 - 2.0 * mine) * (1.0 - over) + over), out,
                               out - doll.UP * 0.3 * (1.0 - over), weight)
        return found

    def _held_between(self, pose, size):
        """Where a thing is that both hands have between them."""
        points = []
        for side in "rl":
            hand, tip = pose.joints[doll.INDEX[f"hand_{side}"]], pose.tips[doll.TIPS.index(f"hand_{side}")]
            points.append(hand + (tip - hand) * 0.5)
        return 0.5 * (points[0] + points[1])

    def _with_piece(self, time):
        """The hand at its hat or glasses: `hands` for the doll."""
        wardrobe = getattr(self.preview, "wardrobe", None)
        return self.wears.hands(time, wardrobe.pieces) if wardrobe is not None and wardrobe.pieces else {}

    def _at_door(self, time):
        """The hand takes the handle of a door and goes with it, as far as the arm reaches: `hands` for the doll."""
        found, doors = {}, getattr(self.preview, "doors", None)
        for cue in self.take.cues if doors is not None else ():
            door = cue.live.get("door") if cue.enabled and cue.kind == "gesture" else None
            key = (door["thing"], door["part"]) if door else None
            if key not in doors.found:
                continue
            pose, state = self.body(time)
            begun = dict(state.acts).get(cue.id)
            if begun is None or not 0.0 < time - begun < cue.duration:
                continue
            pelvis, H = self.body(begun)[0].joints[doll.INDEX["pelvis"]], self.preview.height
            handle, out, _ = (np.array(part) for part in doors.place(key, doors.angle(key, begun), 1))
            side = 1 if float(out @ (pelvis - handle)) >= 0.0 else -1
            handle, out, free = (np.array(part) for part in doors.place(key, doors.angle(key, time), side))
            arm = door.get("hand", "r")
            shoulder = pose.joints[doll.INDEX[f"upper_arm_{arm}"]]
            far = float(np.linalg.norm(handle - shoulder))
            weight = doll.ease((time - begun - 0.05) / 0.60) * doll.ease((cue.duration - time + begun) / 0.40)
            weight *= doll.ease((self._leaves(cue, key, begun, side, arm) + 0.40 - time) / 0.40)
            if weight <= 0.0:
                continue
            reach = 0.42 * H
            place = handle if far <= reach else shoulder + (handle - shoulder) * reach / far
            ahead = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
            outside = np.array((ahead[1], -ahead[0], 0.0)) * (1.0 if arm == "r" else -1.0)
            place = place + doll.UP * 0.020 * H
            found[arm] = place, doll.unit(-out + doll.UP * 0.15), doll.unit(doll.UP + out * 0.25), outside * 0.6 - doll.UP, weight
        return found

    def _leaves(self, cue, key, begun, side, arm):
        """When the hand lets go of a handle: where the arm ends, or at the end of it."""
        doors = self.preview.doors
        mark = cue.id, repr(cue.live), cue.duration, self.doll.serial, repr(doors.turns(key))
        if mark not in self._let:
            self._let.clear() if len(self._let) > 16 else None
            when = begun
            while when < begun + cue.duration:
                shoulder = self.body(when)[0].joints[doll.INDEX[f"upper_arm_{arm}"]]
                if when > begun + 0.6 and np.linalg.norm(np.array(doors.place(key, doors.angle(key, when), side)[0]) - shoulder) > 0.44 * self.preview.height:
                    break
                when += 1.0 / 30.0
            self._let[mark] = when
        return self._let[mark]

    def _catching(self, time):
        """Both hands go to where a thing comes in that was thrown to this one: `hands` for the doll. Also after what it
        does is over."""
        found = {}
        for when, at, way, size, cue in self.catches.values():
            weight = doll.ease((time - when + 0.45) / 0.35) * doll.ease((when + 0.55 - time) / 0.35)
            pose, state = self.body(min(time, self.duration))
            keeps = self._both(cue)             # a big thing stays between both hands, in front of the body
            if keeps:
                gone = self._lets_go_at(cue, when + 0.6, state, "r")
                weight = doll.ease((time - when + 0.45) / 0.35) * (1.0 if gone is None else 1.0 - doll.ease((time - gone) / 0.25))
            if weight <= 0.0:
                continue
            ahead = -np.asarray(way, float)
            if keeps and time > when:
                front = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
                shoulders = 0.5 * (pose.joints[doll.INDEX["upper_arm_r"]] + pose.joints[doll.INDEX["upper_arm_l"]])
                carried = shoulders + front * (0.13 * self.preview.height + 0.5 * size) - doll.UP * 0.17 * self.preview.height
                turn = doll.ease((time - when - 0.15) / 0.5)
                at, ahead = np.asarray(at, float) * (1.0 - turn) + carried * turn, ahead * (1.0 - turn) + front * turn
                ahead = ahead / max(1e-6, float(np.linalg.norm(ahead)))
            right = np.array((ahead[1], -ahead[0], 0.0))
            for side, out in (("r", right), ("l", -right)):
                place = np.asarray(at, float) + out * (0.5 * size + 0.02 * self.preview.height)
                shoulder = pose.joints[doll.INDEX[f"upper_arm_{side}"]]
                far = float(np.linalg.norm(place - shoulder))
                if far > 0.40 * self.preview.height:
                    place = shoulder + (place - shoulder) * 0.40 * self.preview.height / far
                found[side] = place, ahead * 0.7 + doll.UP * 0.6, out, out - doll.UP * 0.5, weight
        return found

    def picked(self, cue, time):
        """Where a thing that is carried is at this moment, as a way from its place: in the hand once it was picked up."""
        time = min(time, self.duration)
        pose, state = self.body(time)
        begun = dict(state.acts).get(f"{cue.id}{PICKS}")
        if begun is None or time < begun + GRASP:
            return np.zeros(3)
        size, place = float(cue.live["size"]), np.asarray(cue.live["place"], float)
        side = self.side_at(cue, time, state)
        gone = self._released(cue, begun + GRASP + 0.3, state)
        given = min((meeting for meeting in self.meetings.values() if meeting.act == "give" and not meeting.gets
                     and meeting.begin > begun + GRASP), key=lambda meeting: meeting.begin, default=None)
        if given is not None and (gone is None or given.begin + together.HAND_OVER < gone[0]):
            share = doll.ease((time - given.begin - together.HAND_OVER + 0.10) / 0.20)
            if share > 0.0:                     # somebody else has it now, and can let go of it like anybody
                partner = given.partner
                theirs = partner._released(cue, given.begin + together.HAND_OVER, partner.body(time)[1], "r")
                if theirs is not None and time > theirs[0]:
                    return partner._flies(theirs, time, size) - place
                mine = 0.0 if share >= 1.0 else (self._held_between(self.posed(time), size) if self._both(cue)
                                                 else self._in_hand(self.posed(time), size, side))
                theirs = (partner._held_between(partner.posed(time), size) if self._both(cue) and partner._both(cue)
                          else self._in_hand(partner.posed(time), size))
                return mine * (1.0 - share) + theirs * share - place
        if gone is not None and time > gone[0]:
            return self._flies(gone, time, size) - place
        if time < self.duration:
            pose = self.posed(time)
        if self._both(cue):
            return (self._held_between(self.posed(time), size) - place) * doll.ease((time - begun - GRASP) / 0.22)
        at, hand = self._in_hand(pose, size, self._side(cue)), self._side(cue)
        for change in self._switched(cue, state):       # from one hand into the other
            share = doll.ease((time - change + 0.10) / 0.20)
            if share <= 0.0:
                break
            hand = "l" if hand == "r" else "r"
            at = at * (1.0 - share) + self._in_hand(pose, size, hand) * share
        return (at - place) * doll.ease((time - begun - GRASP) / 0.22)

    @staticmethod
    def _side(cue):
        """The hand that picks a thing up and carries it: the right one, unless the cue says the left."""
        return "l" if cue.live.get("side") == "l" else "r"

    def _switched(self, cue, state):
        """When what this cue picked up went from one hand into the other: the moments, in order."""
        begun = dict(state.acts)
        return sorted(begun[one.id] + doll.SWITCH for one in self.take.cues
                      if one.enabled and one.kind == "gesture" and one.live.get("gesture") == "switch hands"
                      and cue.live.get("thing") in (one.live.get("thing"), one.live.get("swap")) and one.id in begun)

    def side_at(self, cue, time, state=None, first=None):
        """The hand that has what this cue picked up at a moment. `first`: the hand that had it first, when that is not
        the hand of the cue: what somebody else picked up and gave to this one."""
        state = self.body(min(time, self.duration))[1] if state is None else state
        side = first or self._side(cue)
        for change in self._switched(cue, state):
            if change <= time:
                side = "l" if side == "r" else "r"
        return side

    def _released(self, cue, since, state, first=None):
        """`_let_go` for what this cue picked up, by the hand that has it by then. `first`: as for `side_at`."""
        side = first or self._side(cue)
        for change in (*self._switched(cue, state), math.inf):
            found = self._lets_go(since, state, side)
            if found is not None and found[0] <= change:
                return self._let_go(cue, since, state, side)
            since, side = change, "l" if side == "r" else "r"
        return None

    def opened(self, name, time):
        """How far a thing that opens, an umbrella, is open at a moment because of what this character does with it:
        0 to 1, or None when it does nothing with it up to then."""
        if self.doll is None:
            return None
        begun = dict(self.body(min(time, self.duration))[1].acts)
        events = sorted((begun[one.id], one.live["gesture"] == "open it") for one in self.take.cues
                        if one.enabled and one.kind == "gesture" and one.live.get("gesture") in ("open it", "close it")
                        and one.live.get("thing") == name and one.id in begun)
        if not events:
            return None
        amount = 0.0 if events[0][1] else 1.0   # what is closed first was open
        wait, long = doll.OPENS
        for start, opens in events:
            amount += ((1.0 if opens else 0.0) - amount) * doll.ease((time - start - wait) / long)
        return amount

    def raised(self, name, time):
        """How far up a thing is that both hands carry: 0 in front of the body, 1 over the head, and a "raise it"
        with a `level` of its own in between, before the face."""
        if self.doll is None or not name:
            return 0.0
        begun = dict(self.body(min(time, self.duration))[1].acts)
        amount = 0.0
        for start, up in sorted((begun[one.id], float(one.live.get("level", 1.0)) if one.live["gesture"] == "raise it" else 0.0)
                                for one in self.take.cues
                                if one.enabled and one.kind == "gesture" and one.live.get("gesture") in ("raise it", "lower it")
                                and one.live.get("thing") == name and one.id in begun):
            amount += (up - amount) * doll.ease((time - start) / doll.RAISES)
        return amount

    HANDING = 0.14             # seconds before and after a switch of hands in which the thing goes from grip to grip

    def handing(self, name, time):
        """While a picked-up thing goes from one hand into the other: (the hand it leaves, the hand that takes it, how
        far it is over, 0 to 1). None at any other moment."""
        cue, side = self._carry(name)
        if cue is None:
            return None
        for change in self._switched(cue, self.body(min(time, self.duration))[1]):
            other = "l" if side == "r" else "r"
            if abs(time - change) < self.HANDING:
                part = (time - change + self.HANDING) / (2.0 * self.HANDING)
                return side, other, part * part * (3.0 - 2.0 * part)
            if change <= time:
                side = other
        return None

    def hand_of(self, name, time=None):
        """The hand in which this character carries a thing of the scene that it picked up: at a moment, or at first."""
        cue, first = self._carry(name)
        return first if cue is None or time is None else self.side_at(cue, time, first=first)

    def _carry(self, name):
        """(the cue that picked this thing up, the hand that had it first here): a cue of this character and its hand,
        or the cue of who gave it to this one and the right hand, which takes what is given. (None, "r"): neither."""
        cue = next((cue for cue in self.take.cues if cue.enabled and cue.kind == "rock"
                    and cue.live.get("carry") and cue.live.get("thing") == name), None)
        if cue is not None:
            return cue, self._side(cue)
        return next((cue for _, cue in self._given() if cue.live.get("thing") == name), None), "r"

    def catches_with(self, when):
        """The hand a caught thing ends in: the right one, unless that hand carries something at that moment and the
        left one doesn't."""
        busy = {self.hand_of(name, when) for name, part in self.in_hand(when) if part > 0.5}
        return "l" if busy == {"r"} else "r"

    def gives_with(self, cue):
        """The hand that gives something away at this cue: the one that picked up last before it."""
        had = [one for one in self.take.cues if one.enabled and one.kind == "rock" and one.live.get("carry") and one.start <= cue.start]
        return self.side_at(max(had, key=lambda one: one.start), cue.start) if had else "r"

    def in_hand(self, time):
        """The things of the scene that this character has picked up and has in its hand at this moment:
        (name, how much, 0 to 1). It comes in as the hand closes and goes out when the thing is put down, dropped,
        thrown or given away."""
        time = min(time, self.duration)
        found = []
        for cue in self.take.cues:
            if not (cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing")):
                continue
            state = self.body(time)[1]
            begun = dict(state.acts).get(f"{cue.id}{PICKS}")
            if begun is None or time < begun + GRASP:
                continue
            part = doll.ease((time - begun - GRASP) / 0.22)
            gone = self._released(cue, begun + GRASP + 0.3, state)
            ends = [gone[0]] if gone is not None else []
            ends += [meeting.begin + together.HAND_OVER - 0.10 for meeting in self.meetings.values()
                     if meeting.act == "give" and not meeting.gets and meeting.begin > begun + GRASP]
            if ends and time > min(ends):
                part *= 1.0 - doll.ease((time - min(ends)) / 0.15)
            if part > 0.0:
                found.append((cue.live["thing"], part))
        for meeting, cue in self._given():      # and what somebody gave it, until it lets go of that
            over = meeting.begin + together.HAND_OVER
            part = doll.ease((time - over + 0.10) / 0.20) if cue.live.get("thing") else 0.0
            gone = self._released(cue, over, self.body(time)[1], "r") if part > 0.0 else None
            if gone is not None and time > gone[0]:
                part *= 1.0 - doll.ease((time - gone[0]) / 0.15)
            if part > 0.0 and all(name != cue.live["thing"] for name, _ in found):
                found.append((cue.live["thing"], part))
        return found

    def with_both(self, name):
        """Whether this character has this thing between both hands: one it picked up, or one it was given."""
        return (any(cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing") == name and self._both(cue)
                    for cue in self.take.cues)
                or any(cue.live.get("thing") == name and self.takes_big(meeting, cue) for meeting, cue in self._given()))

    def grip_in(self, name, side):
        """How the hand of this side holds a thing it picked up: (its matrix in the hand's frame, finger dials, the
        side), or None when it is too big for a hand. Worked out once for each hand that has it."""
        if (name, side) not in self._sided:
            import animation_hold
            bones = self.preview.rig.pose.bones     # trying the grip moves the arm and the fingers: the pose of this
            was = [(bone, bone.rotation_quaternion.copy(), bone.rotation_euler.copy(), bone.location.copy())    # moment
                   for bone in bones]               # is put back, or the frame that asks first would show the trial
            try:                                # the arm is where the cue has it: only the grip and the fingers
                hold, fingers = animation_hold.take_hold(self.preview, name, side, None, {f"arms.elbow.{side}": 1e-3})
                if hold["kind"] == "panel":     # flat on the open palm it would fall from a hand that hangs:
                    try:                        # the fingers go around its edges
                        hold, fingers = animation_hold.take_hold(self.preview, name, side, "handle", {f"arms.elbow.{side}": 1e-3})
                    except ValueError:
                        pass
                self._sided[name, side] = (Matrix([hold["grip"][i:i + 4] for i in (0, 4, 8, 12)]),
                                           {dial: value for dial, value in fingers.items() if dial.startswith("hands.")}, side)
            except ValueError:                  # too big for a hand, or not there: it goes along as before
                self._sided[name, side] = None
            finally:
                for bone, turn, euler, place in was:
                    bone.rotation_quaternion, bone.rotation_euler, bone.location = turn, euler, place
                self.preview.layer.update()
        return self._sided[name, side]

    def _with_carried(self, time, dials):
        """The rig controls of this moment, with the fingers around a thing that was picked up. How the hand holds it
        is worked out once, when it is first in the hand (animation_hold.take_hold)."""
        carried = self.in_hand(time)
        if not carried:
            return dials
        import animation_hold
        dials = dict(dials)
        for name, part in carried:
            side = self.hand_of(name, time)
            if self.with_both(name):
                for hand in "rl":               # between both hands: the fingers lie around it, open
                    dials[f"hands.grip.{hand}"] = max(dials.get(f"hands.grip.{hand}", 0.0), 0.15 * part)
                continue
            self.grips[name] = self.grip_in(name, side)
            if any(one.enabled and one.kind == "gesture" and one.live.get("gesture") == "switch hands"
                   and name in (one.live.get("thing"), one.live.get("swap")) for one in self.take.cues):
                self.grip_in(name, "l" if side == "r" else "r")     # now, with the first: trying a grip later would show
            if self.grips[name] is not None:
                for dial, value in self.grips[name][1].items():
                    dials[dial] = max(dials.get(dial, 0.0), value * part)
        return dials

    def posed(self, time):
        """The pose with the hands where they reach for something or somebody: where a thing in the hand is."""
        catching = {**self._catching(time), **self._taking(time)}
        time = min(time, self.duration)
        hands = {}
        for meeting in self.meetings.values():
            hands.update(meeting.hands(self, time))
        hands.update(self._with_piece(time))
        hands.update(self._reaches(time))
        hands.update(self._at_door(time))
        hands.update(catching)
        if not hands:
            return self.body(time)[0]
        acts, look = self._company(time)
        return self.doll.pose(time, acts=acts, look=look, hands=hands)[1]

    @staticmethod
    def _in_hand(pose, size, side="r"):
        hand, tip = pose.joints[doll.INDEX[f"hand_{side}"]], pose.tips[doll.TIPS.index(f"hand_{side}")]
        return hand + (tip - hand) * 0.55 - doll.UP * 0.4 * size

    def _lets_go(self, since, state, side):
        """(when, the cue) of the first time the hand of this `side` puts down, drops or throws something, or None."""
        begun = dict(state.acts)
        return min(((begun[one.id] + doll.RELEASE[one.live["gesture"]], one) for one in self.take.cues
                    if one.enabled and one.kind == "gesture" and one.live["gesture"] in doll.RELEASE
                    and (one.live.get("side") or "r") == side and begun.get(one.id, -1.0) >= since),
                   key=lambda item: item[0], default=None)

    def _lets_go_at(self, cue, since, state, side):
        found = self._lets_go(since, state, side)
        return None if found is None else found[0]

    def _let_go(self, cue, since, state, side="r"):
        """(when, what, where the thing was then, which way the character looked) for the first time it puts down, drops
        or throws what it has in the hand of this `side`, or None."""
        found = self._lets_go(since, state, side)
        if found is None:
            return None
        when, one = found
        aimed = self.cast.get(one.live.get("at"))
        key = cue.id, one.id, round(when * 1000), self.doll.serial, aimed.doll.serial if aimed is not None else None, side
        if key not in self._gone:
            if len(self._gone) > 32:
                self._gone.clear()
            pose, then = self.body(when)
            start = (self._held_between(self.posed(when), float(cue.live["size"])) if self._both(cue)
                     else self._in_hand(pose, float(cue.live["size"]), side))
            self._gone[key] = (when, one.live["gesture"], start,
                               np.array((math.cos(then.heading), math.sin(then.heading), 0.0)), min(1.0, one.amount), cue.id,
                               self._aim(one, when, start))
        return self._gone[key]

    def _aim(self, one, when, start):
        """How fast a thing must leave the hand to get to the chest of the one it is thrown at, or None."""
        other = self.cast.get(one.live.get("at")) if one.live["gesture"] == "throw" else None
        if other is None or other is self:
            return None
        chest, g = doll.INDEX["chest"], self.track.gravity
        far = float(np.linalg.norm(doll.flat(other.body(when)[0].joints[chest] - start)))
        time = min(1.1, max(0.25, far / (5.5 * max(0.4, min(1.0, one.amount)) * self.preview.height / 1.7)))
        way = other.body(when + time)[0].joints[chest] - start     # where that one is by then
        return doll.flat(way) / time + doll.UP * (way[2] / time + 0.5 * g * time)

    def thrown(self):
        """(the thing, what _let_go says of it) for each thing this one throws: its own, or one it was given."""
        state = self.body(self.duration)[1]
        begun, found = dict(state.acts), []
        for cue in self.take.cues:
            pick = begun.get(f"{cue.id}{PICKS}")
            if not (cue.enabled and cue.kind == "rock" and cue.live.get("carry")) or pick is None:
                continue
            gone = self._released(cue, pick + GRASP + 0.3, state)
            given = min((meeting.begin for meeting in self.meetings.values() if meeting.act == "give" and not meeting.gets
                         and meeting.begin > pick + GRASP), default=None)
            if gone is not None and gone[1] == "throw" and (given is None or gone[0] <= given + together.HAND_OVER):
                found.append((cue, gone))
        for meeting in self.meetings.values():
            if meeting.act != "give" or not meeting.gets:
                continue
            giver = meeting.partner
            theirs = dict(giver.body(giver.duration)[1].acts)
            for cue in giver.take.cues:
                pick = theirs.get(f"{cue.id}{PICKS}")
                if cue.enabled and cue.kind == "rock" and cue.live.get("carry") and pick is not None and pick < meeting.begin:
                    gone = self._released(cue, meeting.begin + together.HAND_OVER, state, "r")
                    if gone is not None and gone[1] == "throw":
                        found.append((cue, gone))
        for when, _, _, _, cue in self.catches.values():       # and what it caught
            gone = self._let_go(cue, when + 0.6, state, self.catches_with(when))
            if gone is not None and gone[1] == "throw":
                found.append((cue, gone))
        return found

    def _flies(self, gone, time, size):
        """Where a thing is that left the hand: laid down, fallen, or thrown. It stays where it lands."""
        when, how, start, ahead, hard, thing, aim = gone
        t, floor, g = time - when, self.track.floor + 0.5 * size, self.track.gravity
        mark = f"{thing}@{round(when * 1000)}"      # this throw of it, see animation_together
        stop = self.stops.get(mark)
        if stop is not None and time > stop[0]:     # it hit somebody: it falls down there
            t = time - stop[0]
            catcher = self.caught.get(mark)
            if catcher is not None:             # or it was caught: from the two hands into the one that carries it
                cue = catcher.catches[mark][4]
                with_ = catcher.catches_with(stop[0])
                theirs = catcher._let_go(cue, stop[0] + 0.6, catcher.body(min(time, catcher.duration))[1], with_)
                if theirs is not None and time > theirs[0]:     # who caught it can let go of it like anybody
                    return catcher._flies(theirs, time, size)
                if catcher._both(cue):          # big: it stays between the two hands
                    share = doll.ease(t / 0.2)
                    return stop[1] * (1.0 - share) + catcher._held_between(catcher.posed(time), size) * share
                share = doll.ease((t - 0.25) / 0.45)
                front = -np.asarray(catcher.catches[mark][2], float) * 0.16 * catcher.preview.height * math.sin(math.pi * share)
                return stop[1] * (1.0 - share) + catcher._in_hand(catcher.posed(time), size, with_) * share + front     # around the body
            back = ahead * 0.22 * self.preview.height / 1.7 * (1.0 - math.exp(-4.0 * t))
            return stop[1] - back - doll.UP * min(stop[1][2] - floor, 0.5 * g * t * t)
        if how == "put it down":
            return start + (0.0, 0.0, (floor - start[2]) * doll.ease(t / 0.18))
        speed = (ahead * 5.5 * hard + doll.UP * 2.4 * hard) * self.preview.height / 1.7 if how == "throw" else np.zeros(3)
        if aim is not None:
            speed = aim
            ahead = doll.flat(aim) / max(1e-6, float(np.linalg.norm(doll.flat(aim))))
        high = start[2] - floor
        land = (speed[2] + math.sqrt(speed[2] ** 2 + 2.0 * g * max(0.0, high))) / g
        if t < land:
            return start + speed * t - doll.UP * 0.5 * g * t * t
        rolls = speed * (0.35, 0.35, 0.0) * (1.0 - math.exp(-3.0 * (t - land))) / 3.0        # a little further on the ground
        return start + speed * land * (1.0, 1.0, 0.0) + rolls - doll.UP * high

    def avoid(self, others, holds=()):
        """`others`: (what they do when nobody is in their way, where they are at a time, how wide they are, the side).
        `holds`: (from, until, where), when it waits for one of them."""
        seen = (*(plain.serial for plain, *_ in others), *holds)
        if seen == self._seen:
            return
        self._seen = seen
        if others:
            events, real, _ = self._happened
            self.doll = doll.Doll(self.track, events, self._ground if real else None, self._leaves)
            self.doll.company = [one[1:] for one in others]
            self.doll.holds = list(holds)
        else:
            self.doll = self.plain
        self._hand = None
        self._poses.clear()

    def finish(self):
        """After everybody's doll is ready: when each cue happens."""
        take = self.take
        self.times = self._when(take)
        self.over = {cue.id: self.doll.over(cue.id, cue.kind, self.times.get(cue.id), cue.duration) for cue in take.cues
                     if cue.enabled and cue.kind in self._happen}
        self.over.update({cue.id: cue.start + cue.duration for cue in take.cues if cue.enabled and cue.kind == "grab"})

    def _when(self, take):
        """When each cue happens in the performance. A rock that nobody hits has no time."""
        length = self.doll.duration
        clock = [state.tau for state in self.doll.states]
        times = {}
        for cue in take.cues:
            if cue.kind == "rock" and cue.live.get("carry"):
                times[cue.id] = dict(self.doll.states[-1].acts).get(f"{cue.id}{PICKS}")
            elif cue.kind == "rock":
                times[cue.id] = self.doll.met.get(cue.id, self.doll.hopped().get(cue.id))
            elif cue.kind == "extend":
                times[cue.id] = float(np.searchsorted(clock, self.track.length)) * doll.STEP
            elif cue.kind in self.live_kinds:
                times[cue.id] = cue.start
            else:
                times[cue.id] = min(length, float(np.searchsorted(clock, cue.start - 1e-6)) * doll.STEP)
        return times

    @contextmanager
    def light(self):
        """Without the skin and clothes of the characters: only the bones are read."""
        off = [m for obj in self.preview.layer.objects if obj.type == "MESH"
               and any(m.type == "ARMATURE" and m.object is not None for m in obj.modifiers)
               for m in obj.modifiers if m.show_viewport]      # a hidden object would still be worked out by Blender
        try:
            for modifier in off:
                modifier.show_viewport = False
            yield
        finally:
            for modifier in off:
                modifier.show_viewport = True

    def _bones(self, rig):
        """The bones that show where the body really is: on an MHX rig not the controls."""
        found = {}
        mhx = self.preview.adapter is not None and self.preview.adapter.family == "MHX"
        for role, bone in self.preview.roles.items():
            if role not in doll.INDEX:
                continue
            real = None
            if mhx and role.rsplit("_", 1)[0] in _MHX_LIMBS:
                part, side = role.rsplit("_", 1)
                real = rig.pose.bones.get(f"{part}.{side.upper()}") or rig.pose.bones.get(f"{part}.bend.{side.upper()}")
            found[role] = (real or rig.pose.bones[bone.name]).name
        return found

    GIVES = 0.015                               # of its height: what it sits on and is made of gives way

    def _soles(self, take, joints):
        """How high the lowest point of the feet is while they stand, with the shoes they have on. None without a mesh."""
        preview, names = self.preview, self._bones(self.preview.rig)
        below = {bone.name for role in ("foot_l", "foot_r") if role in names
                 for bone in (preview.rig.data.bones[names[role]], *preview.rig.data.bones[names[role]].children_recursive)}
        worn = []
        for obj in preview.layer.objects:
            if obj.type != "MESH" or not obj.visible_get(view_layer=preview.layer):
                continue
            if obj.parent == preview.rig and obj.parent_type == "BONE" and obj.parent_bone in below:
                worn.append((obj, np.arange(len(obj.data.vertices))))
            elif any(m.type == "ARMATURE" and m.object == preview.rig for m in obj.modifiers):
                groups = {group.index for group in obj.vertex_groups if group.name in below}
                part = [v.index for v in obj.data.vertices if sum(g.weight for g in v.groups if g.group in groups) > 0.5] if groups else ()
                if part:
                    worn.append((obj, np.array(part)))
        if not worn:
            return None
        feet = joints[:, [doll.INDEX[role] for role in ("foot_l", "foot_r", "toe_l", "toe_r")], 2].min(1)
        order, lows = np.argsort(feet), []
        for i in sorted({int(order[int(share * (len(order) - 1))]) for share in (0.0, 0.04, 0.08)}):
            seconds = min(take.duration, i / take.fps)
            frame, controls = take.sample(seconds)
            preview.evaluate(frame, controls, take.clip_plan(seconds), take.playback_time(seconds))
            graph, low = bpy.context.evaluated_depsgraph_get(), []
            for obj, part in worn:
                mesh = obj.evaluated_get(graph)
                if len(mesh.data.vertices) < len(obj.data.vertices):        # a modifier took points away: these aren't the same
                    continue
                points = np.empty(len(mesh.data.vertices) * 3, np.float32)
                mesh.data.vertices.foreach_get("co", points)
                world = np.array(mesh.matrix_world)
                low.append(float((points.reshape(-1, 3)[part] @ world[2, :3]).min() + world[2, 3]))
            if low:
                lows.append(min(low))
        return float(np.median(lows)) if lows else None

    def _seated(self, take):
        """How high the hips are over what it sits on, as a share of its height: the legs are bent as on a chair, and the
        body is measured below the hips. None without a mesh of the whole body."""
        preview, roles = self.preview, self.preview.roles
        if any(role not in roles for role in ("pelvis", "thigh_l", "thigh_r", "foot_l", "hand_l", "head")):
            return None
        whole = {roles[role].name for role in ("foot_l", "hand_l", "head")}
        body = max((obj for obj in preview.layer.objects if obj.type == "MESH" and obj.visible_get(view_layer=preview.layer)
                    and whole <= {group.name for group in obj.vertex_groups}
                    and any(m.type == "ARMATURE" and m.object == preview.rig for m in obj.modifiers)),
                   key=lambda obj: len(obj.data.vertices), default=None)
        if body is None:
            return None
        preview.evaluate(take.sample(0.0)[0], {}, (), 0.0)
        rig = preview.rig
        try:
            left = rig.matrix_world.to_3x3() @ (roles["thigh_l"].head - roles["thigh_r"].head)
            ahead = left.cross(Vector((0, 0, 1))).normalized()
            inverse = rig.matrix_world.to_3x3().inverted_safe()
            for role, bend in (("thigh", ahead), ("shin", Vector((0, 0, -1)))):
                for side in "lr":
                    bone = roles.get(f"{role}_{side}")
                    below = roles.get(f"{'shin' if role == 'thigh' else 'foot'}_{side}")
                    if bone is not None and below is not None:
                        preview._turn(bone, (below.head - bone.head).rotation_difference(inverse @ bend))
                        preview.layer.update()
            mesh = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
            points = np.empty(len(mesh.data.vertices) * 3, np.float32)
            mesh.data.vertices.foreach_get("co", points)
            world = np.array(mesh.matrix_world)
            points = points.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
            hips = np.array(rig.matrix_world @ roles["pelvis"].head)
            near = np.linalg.norm(points[:, :2] - hips[:2], axis=1) < 0.10 * preview.height
            return float(hips[2] - points[near, 2].min()) / preview.height - self.GIVES if near.any() else None
        finally:
            preview.restore()

    def _bake(self, take, progress, cancelled):
        preview = self.preview
        count = max(2, int(round(take.duration * take.fps)) + 1)
        n, k = len(doll.ROLES), len(doll.TIPS)
        joints, tips, turns = np.zeros((count, n, 3)), np.zeros((count, k, 3)), np.tile(np.eye(3), (count, n, 1, 1))
        names = self._bones(preview.rig)
        roles = [r for r in doll.ROLES if r in names]
        at = [doll.INDEX[r] for r in roles]
        rest_turn = [np.array(preview.rig.data.bones[names[r]].matrix_local.to_3x3()) for r in roles]
        base = None
        with self.light():
            for i in range(count):
                if cancelled():
                    raise ValueError("Cancelled.")
                if i % 40 == 0:
                    progress(f"Reading the motion · {i} / {count}")
                seconds = min(take.duration, i / take.fps)
                frame, controls = take.sample(seconds)
                preview.evaluate(frame, controls, take.clip_plan(seconds), take.playback_time(seconds))
                rig = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
                world = np.array(rig.matrix_world)
                spin = _rotation(world[:3, :3])
                if base is None:
                    base = world[:3, :3].copy()
                    base_inverse = [(_rotation(base) @ r).T for r in rest_turn]
                for role, j, back in zip(roles, at, base_inverse):
                    bone = rig.pose.bones[names[role]]
                    joints[i, j] = world[:3, :3] @ np.array(bone.head) + world[:3, 3]
                    turns[i, j] = spin @ _rotation(np.array(bone.matrix.to_3x3())) @ back
                    if role in doll.TIPS:
                        tips[i, doll.TIPS.index(role)] = world[:3, :3] @ np.array(bone.tail) + world[:3, 3]
        rest, rest_tips = np.zeros((n, 3)), np.zeros((k, 3))
        for role, j in zip(roles, at):
            bone = preview.rig.data.bones[names[role]]
            rest[j] = base @ np.array(bone.head_local)
            if role in doll.TIPS:
                rest_tips[doll.TIPS.index(role)] = base @ np.array(bone.tail_local)
        self._fill(names, joints, tips, turns, rest, rest_tips)
        return joints, tips, turns, rest, rest_tips, base @ np.array(preview.adapter.forward_vector() if preview.adapter
                                                                     else preview.forward)

    @staticmethod
    def _fill(names, joints, tips, turns, rest, rest_tips):
        """Rigs without a neck, collarbones or toes get joints that move with the next bone they have."""
        for role in doll.ROLES:
            if role in names:
                continue
            i, p = doll.INDEX[role], doll.INDEX[doll.PARENTS[role]]
            child = next((c for c in doll.ROLES if doll.PARENTS[c] == role and c in names), None)
            place = rest[p].copy()
            if role == "neck" or role.startswith("clavicle") or role == "spine_mid":
                place = (rest[p] + rest[doll.INDEX[child]]) / 2.0 if child else rest[p]
            turns[:, i] = turns[:, p]
            offset = place - rest[p]
            tip = None
            if role.startswith("toe"):              # the far end of the foot bone is not known here: a foot is about this long
                offset = np.zeros(3)
            rest[i] = rest[p] + offset
            joints[:, i] = joints[:, p] + np.einsum("nij,j->ni", turns[:, p], offset)
            if role in doll.TIPS:
                k = doll.TIPS.index(role)
                tip = rest[i] if tip is None else tip
                rest_tips[k], tips[:, k] = tip, joints[:, i]

    # ------------------------------------------------------------ playing
    @property
    def duration(self):
        return self.doll.duration

    def rolled(self, cue, time):
        """How far the rock of a cue has rolled since a foot hit it, also down or up to the ground that is there."""
        if cue.live.get("carry"):
            return self.picked(cue, time)
        way = self.doll.rock_at(cue.id, time)
        if self.doll.ground is not None and way.any():
            x, y, z = np.asarray(cue.live["place"], float) + way
            high = self.doll.ground(float(x), float(y), z + 0.1 * self.preview.height)
            way = way + (0.0, 0.0, (self.track.floor if high is None else high) - z)
        return way

    def pulls(self, time, draft=None):
        """What hands hold at this moment: recorded pulls, and the one that is going on."""
        found = {}
        for cue in self.take.cues:
            if cue.enabled and cue.kind == "grab":
                value = doll.pull_at(cue.points, cue.start, cue.duration, cue.latch, cue.amount, time)
                if value is not None:
                    found[cue.role] = found.get(cue.role, 0.0) + value * self.preview.height
        if draft and draft["kind"] == "grab":
            found[draft["role"]] = found.get(draft["role"], 0.0) + np.asarray(draft["value"], float) * self.preview.height
        return list(found.items())

    def play(self, time, draft=None, dials=None):
        """One frame for the window: what it shows besides the picture."""
        inside, state = self.evaluate(time, draft, dials)
        hand = {"pulled": self._hand[1]["points"]} if draft and self._hand else {}
        return {**hand, "clock": inside, "duration": self.duration, "times": self.times, "over": self.over, "floor": self.track.floor,
                "level": state.level, "waiting": state.waiting,
                "doing": "jumping" if state.leap else (_TOLD if state.calm else _HAPPENED)[state.mode]}

    def spot(self, time, size, slick=False, jump=None):
        """Where a rock has to lie to be hit soon after this moment."""
        if jump:
            place = self.doll.under_jump(jump)
            return {"place": place.tolist() if place is not None else None, "size": size * self.preview.height}
        place = self.doll.in_the_way(time, size * self.preview.height, slick=slick)
        hit = place is not None
        if not hit:                             # nobody walks here: in front of the feet
            _, pose, _, state = self.doll.pose(min(time, self.duration))
            ahead = np.array((math.cos(state.heading), math.sin(state.heading), 0.0))
            place = doll.flat(pose.joints[doll.INDEX["pelvis"]]) + ahead * 0.35 * self.preview.height
            place[2] = self.doll.under(place, state)
        return {"place": [float(v) for v in place], "size": size * self.preview.height, "hit": hit}

    def controls(self):
        """Names of all bones that a pose can move."""
        preview = self.preview
        names = {self._carrier().name}
        if preview.root is not None:
            names.add(preview.root.name)
        for side in "LR":
            names.update(name for part in ("elbow", "knee") if (name := f"{part}.pt.ik.{side}") in preview.rig.pose.bones)
        if self.meetings or any(cue.enabled and cue.live.get("door") for cue in self.take.cues):
            names.update(bone.name for bones in self._fingers().values() for bone, _, _ in bones)
        return names

    def girth(self):
        """How far chest and back (up at the shoulder blades, and lower down) are from the chest joint, of the height."""
        if self._girth is None:
            height, base = self.preview.height, None
            joints, _, _, rest, _, forward = self._samples
            ahead = doll.flat(np.asarray(forward, float))
            ahead /= np.linalg.norm(ahead)
            across, chest = np.cross(doll.UP, ahead), rest[doll.INDEX["chest"]]
            rig = self.preview.rig
            base = np.array(rig.matrix_world)[:3, :3]
            bones, roles = rig.data.bones, self.preview.roles
            off = {bone.name for role in ("neck", "head", "upper_arm_l", "upper_arm_r") if role in roles
                   for bone in (bones[roles[role].name], *bones[roles[role].name].children_recursive)}
            found = [[], [], []]
            with self.light():
                graph = bpy.context.evaluated_depsgraph_get()
                for obj in self.preview.layer.objects:
                    if obj.type != "MESH" or obj.hide_viewport or not any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers):
                        continue
                    mesh = obj.evaluated_get(graph).data
                    points = np.empty(len(mesh.vertices) * 3, np.float32)
                    mesh.vertices.foreach_get("co", points)
                    inside = np.array(rig.matrix_world.inverted() @ obj.matrix_world)
                    points = (points.reshape(-1, 3) @ inside[:3, :3].T + inside[:3, 3]) @ base.T - chest
                    deep, wide, high = points @ ahead / height, np.abs(points @ across) / height, points[:, 2] / height
                    names = [group.name for group in obj.vertex_groups]
                    for k, (low, top) in enumerate(((-0.10, 0.06), (0.0, 0.10), (-0.10, 0.0))):
                        near = np.flatnonzero((wide < 0.08) & (high > low) & (high < top) & ((deep > 0) if k == 0 else (deep < 0)))
                        for i in near:
                            groups = mesh.vertices[int(i)].groups
                            most = max(groups, key=lambda g: g.weight, default=None)
                            if most is not None and names[most.group] in bones and names[most.group] not in off:
                                found[k].append(abs(float(deep[i])))
            usual = (0.085, 0.065, 0.065)
            self._girth = tuple(min(0.16, max(0.03, float(np.percentile(f, 97)))) if len(f) > 20 else u for f, u in zip(found, usual))
        return self._girth

    def _company(self, time):
        acts, look = [], None
        for meeting in self.meetings.values():
            acts += meeting.body(time)
            look = meeting.look(time) or look
        for cue in self.take.cues:              # it looks at the one it throws something at
            other = self.cast.get(cue.live.get("at")) if cue.enabled and cue.kind == "gesture" else None
            if other is not None and other is not self:
                begun = dict(self.body(time)[1].acts).get(cue.id)
                if begun is not None:
                    w = doll.ease((time - begun + 0.1) / 0.3) * doll.ease((begun + 1.6 - time) / 0.5)
                    if w > 0.0:
                        look = other.body(time)[0].joints[doll.INDEX["head"]], 0.9 * w
        if look is None:                        # it looks at the thing it picks up
            for cue in self.take.cues:
                if not (cue.enabled and cue.kind == "rock" and cue.live.get("carry") and len(cue.live.get("place", ())) == 3):
                    continue
                picks = dict(self.body(time)[1].acts).get(f"{cue.id}{PICKS}")
                if picks is not None:
                    w = 0.85 * doll.ease((time - picks + 0.15) / 0.35) * doll.ease((picks + GRASP + 0.45 - time) / 0.45)
                    if w > 0.01:
                        look = np.array(cue.live["place"], float), w
        return acts, look

    def body(self, time):
        """(pose, state) without the hands that reach for somebody: what the other one goes by."""
        time = min(time, self.duration)
        key = round(time * 1000)
        if key not in self._poses:
            if len(self._poses) > 8:
                self._poses.clear()
            acts = [act for meeting in self.meetings.values() for act in meeting.body(time)]
            _, pose, _, state = self.doll.pose(time, acts=acts)
            self._poses[key] = pose, state
        return self._poses[key]

    def _held(self, time, draft):
        """The character while a hand pulls at it: the pull so far is part of what happens to it."""
        start = draft.get("start", time)
        if time <= start + 1e-6 or start >= self.duration:
            self._hand = None
            return None
        value = tuple(draft["value"])
        if self._hand is None or self._hand[0] != (start, draft["role"]) or time - start < self._hand[1]["points"][-1][0]:
            pull = {"id": "", "kind": "grab", "start": start, "points": [(0.0, (0.0, 0.0, 0.0))], "latch": True, "role": draft["role"]}
            self._hand = (start, draft["role"]), pull, self.doll.branch(pull)
        _, pull, actor = self._hand
        if time - start > pull["points"][-1][0]:
            pull["points"].append((time - start, value))
        else:
            pull["points"][-1] = (time - start, value)
        return actor

    def evaluate(self, time, draft=None, dials=None):
        """Puts the scene and the rig into the pose of this moment. Returns (clock of the older cues, state).
        `dials`: the rig controls as the window shows them now, instead of those the take has."""
        preview, take = self.preview, self.source
        actor = self._held(time, draft) if draft and draft["kind"] == "grab" else None
        pins = {}
        for cue in self.take.cues:
            if cue.enabled and cue.kind == "pin" and cue.amount and cue.start < time < cue.start + cue.duration:
                ramp = min(0.15, cue.duration / 3.0)
                weight = doll.ease(min(time - cue.start, cue.start + cue.duration - time) / ramp)
                pins[cue.role] = np.asarray(cue.live["place"], float), weight * cue.amount
        (acts, look), hands = self._company(time), {}
        for meeting in self.meetings.values():
            hands.update(meeting.hands(self, time))
        pieces = self._with_piece(min(time, self.duration))
        hands.update(pieces)
        hands.update(self._reaches(min(time, self.duration)))
        opens = self._at_door(min(time, self.duration))
        hands.update(opens)
        hands.update(self._catching(time))
        hands.update(self._taking(time))
        if draft and draft["kind"] == "pin":
            pins[draft["role"]] = np.asarray(draft["place"], float), 1.0
        inside, pose, angle, state = (actor or self.doll).pose(time if actor else min(time, self.duration), self.pulls(time, draft), pins, acts, look, hands)
        for _, _, seam in self._jumps:          # the pose just before a cut, read once
            if 0.0 <= inside - seam < self.SOFT and seam not in self._before:
                preview.evaluate(take.sample(max(0.0, seam - 1.0 / take.fps))[0], {}, (), 0.0)
                self._before[seam] = {bone.name: bone.matrix_basis.to_quaternion() for bone in preview.rig.pose.bones}
                hips, up = self._carrier(), preview.rig.matrix_world
                high = (up @ hips.head).z
                preview.evaluate(take.sample(seam)[0], {}, (), 0.0)
                self._sank[seam] = high - (up @ hips.head).z        # how much higher the hips were before the cut
        frame, controls = take.sample(inside)
        if draft and draft["kind"] not in ("grab", "pin"):           # one limb, moved with the mouse
            channels = controls.setdefault(draft["role"], {})
            channels[draft["kind"]] = tuple(a + b for a, b in zip(channels.get(draft["kind"], (0, 0, 0)), draft["value"]))
        preview.evaluate(frame, controls, take.clip_plan(inside), take.playback_time(inside))
        _, _, move = self.track.clock(state.tau)
        move = doll.yaw(state.turn) @ move + state.move
        if self._still:                         # the rig still has the way its animation goes: taken back here
            at = min(max(inside, 0.0) * self.take.fps, len(self._travel) - 1.0)
            low = int(at)
            high = min(low + 1, len(self._travel) - 1)
            move = move - doll.yaw(angle) @ (self._travel[low] + (self._travel[high] - self._travel[low]) * (at - low))
        for _, jump, seam in self._jumps:       # the rig is where the whole animation has it: taken back as well
            if inside >= seam - 1e-9:
                move = move - doll.yaw(angle) @ jump
        self._put(pose, angle, move, (actor or self.doll).source(state),
                  {side: hand[-1] for side, hand in hands.items() if self._wrist(side)})
        self._soften(inside)
        for meeting in self.meetings.values():
            self._close(meeting.fingers(time))
        self._close({side: (0.55, hand[-1]) for side, hand in pieces.items() if side not in opens})
        self._close({side: (0.75, hand[-1]) for side, hand in opens.items()})
        preview.dials(self._with_carried(time, self.take.dials_at(time) if dials is None else dials))   # last: nothing above may undo them
        return inside, state

    def _put(self, pose, angle, move, source, reaching=None):
        """`source` is where the joints are without the doll, on the moved ground. `reaching`: side -> how much a hand is
        sent somewhere."""
        preview = self.preview
        rig = preview.rig
        moved = bool(angle) or float(np.abs(move).max()) > 1e-7
        if not pose.changed and not moved:
            return
        world = rig.matrix_world.copy()
        inverse = world.inverted_safe()
        ground = Matrix.Translation(Vector(move)) @ Matrix(doll.yaw(angle).tolist()).to_4x4()

        def rigid(role):
            """World transform that carries the bone from the source pose to the doll's."""
            if role is None:
                return ground
            old, new = source[doll.INDEX[role]], pose.joints[doll.INDEX[role]]
            turn = Matrix(pose.turns[role].tolist()).to_4x4()
            return Matrix.Translation(Vector(new)) @ turn @ Matrix.Translation(-Vector(old)) @ ground

        owners = {}
        if moved and preview.root is not None:
            owners[preview.root.name] = (preview.root, ground, Matrix.Identity(4), True)
        if pose.changed:
            transforms = {role: rigid(role) for role in doll.ROLES}
            above = ground if owners else Matrix.Identity(4)
            hips = self._carrier()
            for role in doll.ROLES:
                bone = preview.roles.get(role)
                if bone is None:
                    continue
                parent = doll.PARENTS[role]
                while parent and parent not in preview.roles:
                    parent = doll.PARENTS[parent]
                base = transforms[parent] if parent else above
                if role == "pelvis":
                    owners[hips.name] = (hips, transforms[role], base if hips.name != getattr(preview.root, "name", "")
                                         else Matrix.Identity(4), True)
                    continue
                if role.rsplit("_", 1)[0] in ("hand", "foot"):
                    control = preview._active_ik(role)
                    if control is not None:
                        owners[control.name] = (control, transforms[role], above, True)
                        self._poles(role, transforms, above, owners)
                        continue
                owners[bone.name] = (bone, transforms[role], base, False)
        arms = {side: inverse @ transforms[f"hand_{side}"] @ world @ self._wrist(side)[1].matrix for side in reaching or ()}
        for bone, target, base, free in owners.values():
            preview._remember_pose(bone)
            old = world @ bone.matrix
            new = inverse @ base.inverted_safe() @ target @ old
            if not free:
                new.translation = bone.head
            bone.matrix = new
        preview.layer.update()
        for side, wanted in arms.items():
            self._roll(side, wanted, doll.ease(reaching[side] * 3.0))
        if arms:
            preview.layer.update()

    def _free_joints(self):
        """A DAZ rig comes with limits on how far each joint turns. The doll says where every bone is, and a limit
        that turns one back puts the hand somewhere else for single frames: an arm that does something in a fast run
        jumped by a hand's width. So the limits of the bones the doll moves are off, here and in the saved copy."""
        if getattr(self, "_freed", None) is self.preview.rig:
            return
        self._freed = self.preview.rig
        import animation_hold
        bones = {bone.name: bone for bone in self.preview.roles.values() if bone is not None}
        for side in doll.SIDES:
            for bone in self._wrist(side) or ():
                bones[bone.name] = bone
        for bone in bones.values():
            for limit in bone.constraints:
                if limit.type == "LIMIT_ROTATION" and not limit.mute:
                    limit.mute = True
                    bone[animation_hold.FREED] = True
        self.preview.layer.update()

    def _wrist(self, side):
        """(bone that rolls the forearm, hand) of a DAZ arm. There the hand itself can hardly roll. None on other rigs."""
        bones = self.preview.rig.pose.bones
        for roll, hand in ((f"{side}ForearmTwist", f"{side}Hand"), (f"{side}_forearm", f"{side}_hand")):
            if roll in bones and hand in bones and bones[hand].parent == bones[roll]:
                return bones[roll], bones[hand]
        return None

    def _roll(self, side, wanted, weight):
        """The roll of a hand starts at the elbow. `wanted`: where the hand has to be, in the rig."""
        roll, hand = self._wrist(side)
        rest = [bone.bone.matrix_local.to_3x3() for bone in (roll, hand)]
        between = rest[0].inverted() @ rest[1]
        fore = roll.matrix.to_3x3().normalized()
        axis = Vector((0, 1, 0))
        _, far = ((fore @ between).inverted() @ wanted.to_3x3().normalized()).to_quaternion().to_swing_twist("Y")
        turn = Quaternion(axis, math.remainder(far, math.tau) * weight)
        for bone, new in ((roll, roll.matrix_basis.to_quaternion() @ turn),
                          (hand, ((fore @ turn.to_matrix() @ between).inverted() @ wanted.to_3x3().normalized()).to_quaternion())):
            self.preview._remember_pose(bone)
            place, old, size = bone.matrix_basis.decompose()
            bone.matrix_basis = Matrix.LocRotScale(place, new if bone == roll else old.slerp(new, weight), size)

    def _fingers(self):
        """side -> [(bone, turn that closes this joint)]: at rest the palm looks down."""
        if self._digits is None:
            self._digits = {"l": [], "r": []}
            for bone in self.preview.rig.pose.bones:
                found = _FINGER.match(bone.name)
                if found is None:
                    continue
                side, joint = (found[1] or found[4]).lower(), int(found[2] or found[3])
                rest = bone.bone.matrix_local.to_3x3()
                axis = (rest @ Vector((0, 1, 0))).cross(Vector((0, 0, -1)))
                if axis.length > 0.2:
                    self._digits[side].append((bone, rest.inverted() @ axis.normalized(), _CLOSED[joint - 1]))
        return self._digits

    def _close(self, grips):
        for side, (closed, weight) in grips.items():
            for bone, axis, far in self._fingers()[side]:
                self.preview._remember_pose(bone)
                place, turn, size = bone.matrix_basis.decompose()
                bone.matrix_basis = Matrix.LocRotScale(place, turn.slerp(Quaternion(axis, far * closed), weight), size)
        if grips:
            self.preview.layer.update()

    def _carrier(self):
        """The bone that carries hips, trunk and legs."""
        roles = self.preview.roles
        line = [roles["pelvis"], *roles["pelvis"].parent_recursive]
        for bone in line:
            if all(bone == roles[r] or bone in roles[r].parent_recursive for r in ("thigh_l", "thigh_r", "chest")):
                return bone
        return self.preview.root or roles["pelvis"]

    def _poles(self, role, transforms, above, owners):
        side = role[-1].upper()
        name, joint = (("elbow.pt.ik", "forearm") if role.startswith("hand") else ("knee.pt.ik", "shin"))
        pole = self.preview.rig.pose.bones.get(f"{name}.{side}")
        if pole is not None:
            owners[pole.name] = (pole, transforms[f"{joint}_{role[-1]}"], above, True)

    def measured(self):
        """Joints as the rig has them now, to compare with what was asked for."""
        rig = self.preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        world = np.array(rig.matrix_world)
        return {role: world[:3, :3] @ np.array(rig.pose.bones[name].head) + world[:3, 3]
                for role, name in self._bones(rig).items()}
