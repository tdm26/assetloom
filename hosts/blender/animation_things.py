"""The things of the library that were put into the scene for AssetLoom's Animation tab: a chair, a ball, a house.

Each one hangs under an empty object that has "assetloom_thing". A take says where each stands, how it is turned, and
whether it was taken out again."""
from __future__ import annotations

import json
import math
import re

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

import animation_loose
import animation_stairs

KEY = "assetloom_thing"
PART = "assetloom_part_home"                # where a part of a thing was before the take moved it
HOME = "assetloom_home"
SEATS = "assetloom_seats"                   # on a world of AssetLoom: what can be sat on in it, see animation_worlds
TABLES = "assetloom_tables"                 # the same of its tables
SEATS_MOST = 80
SEAT = ("bench", "seat", "stool", "sofa", "couch", "chair", "ottoman", "pouf", "bed")
NO_SEAT = ("trash", "garbage", "rubbish", "bin", "table", "desk", "counter", "shelf", "crate", "sink", "stove", "toilet", "cycle", "bike", "balcony",
           "railing", "fence", "planter")
TABLE = re.compile(r"table(?!cloth|ware| ?lamp| ?top)|desk(?! ?lamp)|counter", re.I)
BIG = 5.0                                   # metres: wider than this, a thing is a place with things in it
WORLD = "assetloom_world"                   # on one that AssetLoom built itself, see animation_worlds
PREFIX = "thing:"


def roots(scene):
    return [obj for obj in scene.objects if KEY in obj.keys() and not any(KEY in one.keys() for one in _above(obj))]


def _above(obj):
    while obj.parent is not None:               # the rig of a thing can say it too: that is no second thing
        obj = obj.parent
        yield obj


def _back(points, low, size, seat):
    """The angle to the front of a chair that stands at any angle: away from what is high above its seat. None: no back."""
    if seat is None or not 0.25 <= seat <= 0.75:
        return None
    high = points[points[:, 2] > low[2] + seat + 0.22][:, :2]
    if len(high) < 4:
        return None
    way = (low[:2] + size[:2] / 2) - (high.min(0) + high.max(0)) / 2
    if np.linalg.norm(way) < 0.16 * max(size[0], size[1]):
        return None                             # around it on all sides, like the walls of a booth
    angle = math.atan2(way[1], way[0])
    square = round(angle / (math.pi / 2)) * (math.pi / 2)
    return square if abs(angle - square) < math.radians(14) else angle


def _look(points, faces):
    """Something seen from above: (low, high, size, how high it is in 12 x 12 places, how high its seat is or None,
    the angle to its front, how far it reaches there)."""
    low, high = points.min(0), points.max(0)
    size = np.maximum(high - low, 1e-6)
    cells = 12
    tree = BVHTree.FromPolygons([Vector(point) for point in points], faces)
    top = np.full((cells, cells), -np.inf)      # how high it is, seen from above
    for i in range(cells):
        for j in range(cells):
            hit = tree.ray_cast(Vector((low[0] + (i + 0.5) / cells * size[0], low[1] + (j + 0.5) / cells * size[1], high[2] + 1.0)),
                                Vector((0.0, 0.0, -1.0)))[0]
            if hit is not None:
                top[i, j] = hit.z
    inner = top[4:8, 4:8]
    inner = inner[np.isfinite(inner)]
    seat = float(np.median(inner) - low[2]) if len(inner) else None
    # the back of a chair is its highest side; the front is across from it
    solid = np.where(np.isfinite(top), top, low[2])
    sides = {0.0: solid[:2].mean(), math.pi: solid[-2:].mean(), math.pi / 2: solid[:, :2].mean(), -math.pi / 2: solid[:, -2:].mean()}
    front = max(sides, key=sides.get)           # the angle to the side across from the highest one
    backed = seat is not None and max(sides.values()) - low[2] > seat + 0.10
    front = front if backed else -math.pi / 2
    turned = _back(points, low, size, seat) if backed or seat is not None else None
    if turned is not None:                      # it stands at an angle, or the back has a side that is higher
        front, backed = turned, True
    deep = float(size[0] if abs(math.cos(front)) > 0.5 else size[1]) / 2
    if seat is not None and not (0.20 <= seat <= 0.90 and min(size[0], size[1]) >= 0.25):
        seat = None
    return low, high, size, top, seat, front, deep, backed


def _seats(parts):
    """What can be sat on among the parts of a big thing (a bench of a street, a sofa of a room): each a mesh of its
    own that is as big as a seat and has a back, or is as long and low as a bench."""
    found = []
    for name, points, faces in parts:
        if len(found) >= SEATS_MOST or len(faces) > 250_000:
            continue
        size = points.max(0) - points.min(0)
        if not (0.3 <= min(size[0], size[1]) and max(size[0], size[1]) <= 4.0 and 0.3 <= size[2] <= 1.4):
            continue
        low, high, size, _top, seat, front, deep, backed = _look(points, faces)
        said = name.casefold()
        if seat is None or any(word in said for word in NO_SEAT):
            continue
        if not (backed or any(word in said for word in SEAT)):          # without a back, only what is called a seat
            continue
        mid = (low + high) / 2
        found.append({"name": name, "mid": [float(mid[0]), float(mid[1])], "front": front, "deep": deep, "seat": seat,
                      "size": [float(size[0]), float(size[1])], "floor": float(low[2])})
    return found


def _tables(parts, whole=""):
    """What people sit at among the parts of a thing: called a table, as high as one and with a flat top. `whole`: the
    name of the thing, when it is a table as a whole."""
    found = []
    for name, points, _faces in parts:
        if not TABLE.search(whole or name):
            continue
        low, high = points.min(0), points.max(0)
        size, flat = high - low, points[points[:, 2] > points[:, 2].max() - 0.45]
        # the top, without a vase on it: the height at which the thing is widest
        heights, edges = np.histogram(flat[:, 2], 30)
        tops = [(np.ptp(flat[band][:, 0]) * np.ptp(flat[band][:, 1]), edges[k + 1]) for k in range(len(heights))
                if (band := (flat[:, 2] >= edges[k]) & (flat[:, 2] <= edges[k + 1])).sum() > 2]
        if not tops:
            continue
        most = max(area for area, _ in tops)
        top = max(high for area, high in tops if area > 0.8 * most) - low[2]
        if 0.55 <= top <= 1.15 and min(size[0], size[1]) >= 0.4 and max(size[0], size[1]) <= 6.0:
            found.append({"name": name, "mid": [float(v) for v in (low + high)[:2] / 2], "size": [float(size[0]), float(size[1])],
                          "high": float(low[2] + top)})
    return found


def shape(root):
    """What a character has to know to sit on it, in the thing's own directions: the middle of it, the angle to its
    front, how far it reaches there, and how high its seat is (None: nothing to sit on). `seats`: the same of each
    thing to sit on that is in it, when it is a whole world."""
    back = root.matrix_world.inverted()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    nothing = {"mid": [0.0, 0.0], "front": -math.pi / 2, "deep": 0.0, "seat": None, "loose": False, "middle": 0.0, "radius": 0.0,
               "low": [0.0, 0.0], "size": [1.0, 1.0], "top": [], "world": False, "seats": [], "tables": [], "stairs": []}
    if root.get(WORLD):                         # a whole world: not to sit on or to pick up as one, and its ring is under the character
        try:
            seats = json.loads(root.get(SEATS) or "[]")
        except (TypeError, ValueError):
            seats = []
        try:
            tables = json.loads(root.get(TABLES) or "[]")
        except (TypeError, ValueError):
            tables = []
        for one in tables:                      # built before the height of its table was kept: always the same table
            one.setdefault("high", 0.75 / 1.4 * one["size"][0])
        return {**nothing, "world": True, "seats": seats, "tables": tables}
    parts = []
    for obj in root.children_recursive:
        if obj.type == "MESH" and 0 < len(obj.data.polygons) < 400_000 and (obj.hide_viewport or obj.visible_get()):   # or taken out
            mesh = obj.evaluated_get(depsgraph)
            own = np.empty(len(mesh.data.vertices) * 3)
            mesh.data.vertices.foreach_get("co", own)
            world = np.array(back @ mesh.matrix_world)
            parts.append((obj.name, own.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3],
                          [tuple(face.vertices) for face in mesh.data.polygons]))
    if not parts:
        return nothing
    points, faces, start = [], [], 0
    for _name, own, local in parts:
        points.append(own)
        faces.extend(tuple(start + v for v in face) for face in local)
        start += len(own)
    points = np.concatenate(points)
    low, high, size, top, seat, front, deep, _backed = _look(points, faces)
    mid = (low + high) / 2
    seats = _seats(parts) if max(size[0], size[1]) > BIG and len(parts) > 1 else []
    tables = _tables(parts) if len(parts) > 1 else []
    if tables and not seats and (seats := _seats([part for part in parts if not TABLE.search(part[0])])):
        seat = None                             # a table with its chairs: nobody sits down on the middle of that
    if not tables and len(points) < 400_000:    # a table of many parts, or one that only the whole is named after
        tables = [{**one, "name": root.name} for one in _tables([(root.name, points, faces)], root.name)]
    return {"mid": [float(mid[0]), float(mid[1])], "front": front, "deep": deep, "seat": seat,
            # small enough to fall, bounce and be kicked when physics is on; a stick or a closed umbrella may be longer
            "loose": bool(size.max() < 0.6 or (size.max() < 1.3 and float(np.sort(size)[1]) < 0.2)),
            "middle": float(mid[2]), "radius": float(size[2] / 2),
            "low": [float(low[0]), float(low[1])], "size": [float(size[0]), float(size[1])],
            "top": [[float(value) if np.isfinite(value) else None for value in row] for row in top], "world": False,
            "seats": seats, "tables": tables, "stairs": animation_stairs.find(parts)}


class Things:
    def __init__(self, preview, stage_point):
        self.preview, self.stage_point = preview, stage_point
        self.placed = {}                        # where the take puts each one
        self.turned = {}                        # and how it is turned there
        self.home = {}                          # where each one was put first, and how it was turned
        for obj in roots(preview.scene):
            if len(obj.get(HOME, ())) != 4:     # kept on it: a take can have moved it since
                obj[HOME] = [*obj.location, obj.rotation_euler.z]
            self.home[obj.name] = (Vector(obj[HOME][:3]), float(obj[HOME][3]))
            self.placed[obj.name] = Vector(obj.location)
            self.turned[obj.name] = obj.rotation_euler.copy()
        self.seen = {}
        self.serial = 0                         # goes up when one was moved: the ground has to be read again
        self.shapes = {}
        self._paths, self._key, self._shown = {}, None, {}
        self._turns, self._arm = {}, {}         # how the ones that roll turn, and where their middle is from the root
        self.held = set()                       # those in somebody's hand: animation_hold puts them there

    def hold(self, names):
        """Says which things are in a hand now. One that was let go is back at its place."""
        names = set(names)
        back = self.held - names
        self.held = names
        for name in back:
            root = self.preview.scene.objects.get(name)
            if root is None or name not in self.placed:
                continue
            root.location, root.rotation_euler = self.placed[name], self.turned[name]
            self._shown.pop(name, None)
            for mesh in self.preview.meshes:
                if mesh.obj is root or mesh.obj in root.children_recursive:
                    mesh.dirty = True
        if back:
            self.preview.layer.update()

    def about(self):
        for name in self.home:
            if name not in self.shapes:
                self.shapes[name] = shape(self.preview.scene.objects[name])
        return [{"name": name, "at": [float(place.x), float(place.y)], "ground": float(place.z), "turn": turn, **self.shapes[name],
                 "doors": doors.about(name) if (doors := getattr(self.preview, "doors", None)) is not None else []}
                for name, (place, turn) in sorted(self.home.items())]

    def use(self, wanted):
        """`wanted`: name -> {"to": [x, y], "turn": angle, "gone": bool}, each of them only if it was changed."""
        changed = False
        for name, (place, turn) in self.home.items():
            root = self.preview.scene.objects.get(name)
            want = (wanted or {}).get(name) or {}
            key = repr(sorted(want.items()))
            if root is None or self.seen.get(name, "[]") == key:
                continue
            self.seen[name] = key
            to = want.get("to") or (place.x, place.y)
            root.location = self.placed[name] = Vector((float(to[0]), float(to[1]), place.z))
            self._shown.pop(name, None)
            root.rotation_euler = (self.turned[name].x, self.turned[name].y, turn + float(want.get("turn", 0.0)))
            self.turned[name] = root.rotation_euler.copy()
            family = (root, *root.children_recursive)
            for obj in family:                  # a part of it that was moved by itself, like a chair of a room
                way = (want.get("parts") or {}).get(obj.name)
                if obj is root or (way is None and PART not in obj):
                    continue
                if PART not in obj:
                    obj[PART] = list(obj.location)
                over = obj.parent.matrix_world.to_3x3().inverted_safe() @ root.matrix_world.to_3x3()
                obj.location = Vector(obj[PART]) + over @ Vector((*(way or (0.0, 0.0)), 0.0))
            for obj in family:
                obj.hide_viewport = obj.hide_render = bool(want.get("gone"))
            for mesh in self.preview.meshes:
                if mesh.obj in family:
                    mesh.dirty = True
            changed = True
        if changed:
            self.serial += 1
            self.preview.layer.update()

    STEP = 1.0 / 60.0
    BODY = ("pelvis", "chest", "head", "shin_l", "shin_r", "foot_l", "foot_r")      # what a ball bounces off
    THICK = (0.085, 0.085, 0.085, 0.04, 0.04, 0.0, 0.0)     # how thick each is, of the height: a foot has to get to the ball to kick it

    def paths(self, performers):
        """How far each thing that moves is from its place at every step of the performance. With physics a small thing
        falls to the ground, bounces, and rolls away from a foot that kicks it. One that a character picks up goes with
        the hand, and from there to where it is put, dropped or thrown. `performers`: the characters, as `Performance`."""
        self.about()
        performers = [one for one in performers if one.doll is not None]
        physics = bool(performers) and all(getattr(one.take, "physics", False) for one in performers)
        here = [name for name in self.home if name in self.placed and not self.preview.scene.objects[name].hide_viewport]
        taken = {}                              # name -> (who picks it up, the cue)
        for one in performers:
            for cue in one.take.cues:
                if cue.enabled and cue.kind == "rock" and cue.live.get("thing") in here:
                    taken.setdefault(cue.live["thing"], (one, cue))
        loose = [name for name in here if (physics and self.shapes[name]["loose"]) or name in taken]
        kicks = [(one, cue) for one in performers for cue in one.take.cues
                 if cue.enabled and cue.kind == "go" and cue.live.get("kick") and cue.live["kick"]["thing"] in here]

        def key():
            return (tuple(one.doll.serial for one in performers), self.serial, tuple(loose), physics,
                    tuple((one.take.rig, cue.id, cue.start, repr(cue.live)) for one, cue in kicks),
                    tuple((name, cue.id, repr(cue.live)) for name, (_, cue) in sorted(taken.items())))
        if key() == self._key:
            return self._paths
        self._compute(performers, physics, here, taken, loose, kicks)
        self._key = key()
        return self._paths

    def _compute(self, performers, physics, here, taken, loose, kicks):
        self._paths, self._turns = {}, {}
        self._shown.clear()
        if not loose:
            return
        first = performers[0]
        floor, gravity = float(first.track.floor), float(first.track.gravity)
        steps = int((max(one.duration for one in performers) + 3.0) / self.STEP) + 1
        feet = np.full((steps, max(1, len(performers) * 4), 3), 1e9)
        if physics:                             # where the feet are at every step
            for index in range(steps):
                for n, one in enumerate(performers):
                    joints = one.body(index * self.STEP)[0].joints
                    feet[index, n * 4:n * 4 + 4] = [joints[one.doll.index[role]] for role in ("foot_l", "foot_r", "toe_l", "toe_r")]
        reach = 0.05 * first.preview.height
        boxes, bodies = [], None
        if physics:
            bodies = np.empty((steps, len(performers) * len(self.BODY), 3))     # the legs too: most balls come along the ground
            for index in range(steps):
                for n, one in enumerate(performers):
                    joints = one.body(index * self.STEP)[0].joints
                    bodies[index, n * len(self.BODY):(n + 1) * len(self.BODY)] = [joints[one.doll.index[role]] for role in self.BODY]
            for name in here:                   # the big things that stand around
                if not self.shapes[name]["loose"] and name not in taken and not self.shapes[name].get("world"):
                    boxes.append((self.preview.scene.objects[name].matrix_world.inverted(), self.shapes[name]))

        def high(x, y):
            best = None
            for back, form in boxes:
                own = back @ Vector((x, y, 0.0))
                (lx, ly), (sx, sy), top = form["low"], form["size"], form["top"]
                i, j = int((own.x - lx) / sx * len(top)), int((own.y - ly) / sy * len(top))
                if 0 <= i < len(top) and 0 <= j < len(top) and top[i][j] is not None:
                    there = top[i][j] - own.z           # the thing stands upright: its heights are the world's
                    best = there if best is None else max(best, there)
            return best
        for name in loose:
            form, root = self.shapes[name], self.preview.scene.objects[name]
            stands = Matrix.LocRotScale(self.placed[name], self.turned[name], root.scale)      # it can be shown elsewhere now
            start = np.array(stands @ Vector((form["mid"][0], form["mid"][1], form["middle"])))
            self._arm[name] = Vector(start) - self.placed[name]
            radius = max(0.02, form["radius"])
            path = (animation_loose.path(start, radius, floor, gravity, feet, reach, self.STEP, high if boxes else None, bodies,
                                         np.tile(self.THICK, len(performers)) * first.preview.height, self._aim(name, performers, kicks, bodies))
                    if physics and form["loose"] else np.zeros((steps, 3)))
            until = free = None
            if name in taken:
                who, cue = taken[name]
                lies = np.asarray(cue.live["place"], float) - start     # what `rolled` gives is where its middle is from there
                held = False
                for index in range(steps):
                    way = who.rolled(cue, index * self.STEP)
                    if not held and np.any(way):
                        held, until = True, index
                    if held:
                        path[index] = lies + way
                if until is not None:           # free again once it is away from every hand
                    far = 0.6 * radius + 0.1 * first.preview.height
                    free = np.zeros(steps, bool)
                    for index in range(until, steps):
                        at = start + path[index]
                        free[index] = all(np.linalg.norm(at - one.body(index * self.STEP)[0].joints[one.doll.index[side]]) > far
                                          for one in performers for side in ("hand_l", "hand_r"))
            self._paths[name] = path
            if physics and form["loose"] and min(form["size"]) > 1.2 * radius:      # round enough to roll
                self._turns[name] = animation_loose.turns(path, radius, until, free)

    def _aim(self, name, performers, kicks, bodies):
        """For each character, steps x 3: where the one is that it kicks this thing to, from when it was told. None: nobody."""
        if bodies is None:
            return None
        found = [None] * len(performers)
        for start, _, who, target in sorted(
                (cue.start, cue.id,
                 performers.index(one), next((n for n, other in enumerate(performers) if other.take.rig == cue.live["kick"]["at"]), None))
                for one, cue in kicks if cue.live["kick"]["thing"] == name) if kicks else ():
            if target is None:
                continue
            if found[who] is None:
                found[who] = np.full((len(bodies), 3), np.nan)
            begin = min(len(bodies), round(start / self.STEP))
            found[who][begin:] = bodies[begin:, target * len(self.BODY)]
        return found if any(one is not None for one in found) else None

    def _put(self, root, name, path, index, like=None):
        """Puts a thing that moves where it is at this step: it turns around its middle, not around its root."""
        index = min(len(path) - 1, max(0, index))
        way = Vector(path[index].tolist())
        turns = self._turns.get(name)
        if turns is None:
            root.location = self.placed[name] + way
            return
        turn = Quaternion(turns[index].tolist())
        arm = self._arm[name]
        whole = turn @ self.turned[name].to_quaternion()
        root.rotation_euler = whole.to_euler("XYZ", like) if like is not None else whole.to_euler("XYZ")
        root.location = self.placed[name] + way + arm - turn @ arm

    def play(self, time, performers):
        """Shows the things that move where they are at this moment, and the others at their places."""
        paths = self.paths(performers)
        doors = getattr(self.preview, "doors", None)
        turned = doors.play(time) if doors is not None else ()
        for mesh in self.preview.meshes if turned else ():
            if mesh.obj in turned:
                mesh.dirty = True
        changed = bool(turned)
        for name, placed in self.placed.items():
            path = paths.get(name)
            index = round(time / self.STEP) if path is not None else -1
            if self._shown.get(name, -1) == index or name in self.held:
                continue
            self._shown[name] = index
            root = self.preview.scene.objects.get(name)
            if root is None:
                continue
            if path is None:
                root.location, root.rotation_euler = placed, self.turned[name]
            else:
                self._put(root, name, path, index)
            for mesh in self.preview.meshes:
                if mesh.obj is root or mesh.obj in root.children_recursive:
                    mesh.dirty = True
            changed = True
        import animation_props
        if animation_props.play(self.preview, [one for one in performers if one.doll is not None], time):
            changed = True
        if changed:
            self.preview.layer.update()

    def keyed(self, performers, first, last, fps):
        """For the saved copy: the things that move get keys. Returns what undoes that."""
        roots = []
        for name, path in self.paths(performers).items():
            root = self.preview.scene.objects[name]
            root.rotation_euler = self.turned[name]
            for index in range(last - first + 1):
                self._put(root, name, path, round(index / fps / self.STEP), root.rotation_euler.copy())
                root.keyframe_insert("location", frame=first + index)
                if name in self._turns:
                    root.keyframe_insert("rotation_euler", frame=first + index)
            roots.append(root)

        def undo():
            for root in roots:
                action = root.animation_data.action if root.animation_data else None
                root.animation_data_clear()
                if action is not None and action.users == 0:
                    bpy.data.actions.remove(action)
                root.location, root.rotation_euler = self.placed[root.name], self.turned[root.name]
            self._shown.clear()
        return undo

    def handles(self, payload):
        for name in self.home:
            root = self.preview.scene.objects.get(name)
            if root is not None and not root.hide_viewport:
                mid = self.shapes.get(name, {}).get("mid", (0.0, 0.0))      # the ring lies under the thing itself
                under = root.matrix_world @ Vector((mid[0], mid[1], self.shapes.get(name, {}).get("middle", 0.0)))     # one that rolls turns around this
                under.z = self.home[name][0].z      # on the ground, also under a thing that is in the air
                payload["handles"][PREFIX + name] = self.stage_point(under)
