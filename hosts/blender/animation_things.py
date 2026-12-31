"""The things of the library that were put into the scene for AssetLoom's Animation tab: a chair, a ball, a house.

Each one hangs under an empty object that has "assetloom_thing". A take says where each stands, how it is turned, and
whether it was taken out again."""
from __future__ import annotations

import bpy
from mathutils import Vector

KEY = "assetloom_thing"
HOME = "assetloom_home"
PREFIX = "thing:"


def roots(scene):
    return [obj for obj in scene.objects if KEY in obj.keys()]


class Things:
    def __init__(self, preview, stage_point):
        self.preview, self.stage_point = preview, stage_point
        self.home = {}                          # where each one was put first, and how it was turned
        for obj in roots(preview.scene):
            if len(obj.get(HOME, ())) != 4:     # kept on it: a take can have moved it since
                obj[HOME] = [*obj.location, obj.rotation_euler.z]
            self.home[obj.name] = (Vector(obj[HOME][:3]), float(obj[HOME][3]))
        self.seen = {}

    def about(self):
        return [{"name": name, "at": [float(place.x), float(place.y)]} for name, (place, _) in sorted(self.home.items())]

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
            root.location = (float(to[0]), float(to[1]), place.z)
            root.rotation_euler.z = turn + float(want.get("turn", 0.0))
            family = (root, *root.children_recursive)
            for obj in family:
                obj.hide_viewport = obj.hide_render = bool(want.get("gone"))
            for mesh in self.preview.meshes:
                if mesh.obj in family:
                    mesh.dirty = True
            changed = True
        if changed:
            self.preview.layer.update()

    def handles(self, payload):
        for name in self.home:
            root = self.preview.scene.objects.get(name)
            if root is not None and not root.hide_viewport:
                payload["handles"][PREFIX + name] = self.stage_point(root.matrix_world.translation)
