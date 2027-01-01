"""Hats and glasses that a character takes off, holds, lays down and puts on again.

Only such pieces: what sits on the head alone and has a name that says so. Each gets a copy that is stiff, in the open
scene only. A take that uses a piece shows its copy in place of it, wherever it is: on the head, in the hand, or where it
was laid. Everything follows from the cues of the take, so the picture, the other characters and the saved copy agree.
"""
import math
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector

import animation_coat
import animation_dress

KINDS = {"glasses": r"(?:sun|eye)?glass(?:es)?\d*|goggles?|spectacles|shades|aviators?",
         "hat": r"(?:\w*hat|cap|ballcap|beanie|fedora|beret|helmet|headphones?|headset|crown|tiara|bonnet|sombrero|visor|hood ?band)\d*"}
NOT = r"hair\w*|scalp|brows?|eyebrows?|lash\w*|eyelash\w*|beard|moustache|mustache|teeth|mouth|tongue|tears?|eyes?|horns?|ears?|hoodie|mask|kneecaps?|shoulder ?caps?"
COPY = "assetloom_worn_copy"
MOST = 0.8                                  # metres: with parts further away than this, a hand can't show it as one piece
# seconds into each: when the hand has it, when the piece changes between head, hand and ground, and how long it takes
OFF = {"takes": 0.85, "long": 2.4}
ON = {"lets": 1.35, "long": 2.2}
DOWN = {"lets": 1.15, "long": 2.4}
BACK = {"takes": 1.05, "lets": 2.95, "long": 3.8}


def kind_of(*names):
    """"hat", "glasses", or None for what is not offered."""
    words = " ".join(re.sub(r"[_\W]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)) for name in names if name).lower()
    if re.search(rf"\b(?:{NOT})\b", words):
        return None
    return next((kind for kind, known in KINDS.items() if re.search(rf"\b(?:{known})\b", words)), None)


def _on_head(obj, rig, head):
    """Whether everything of this object moves with the head."""
    top = obj
    while top is not None and top != rig:
        if top.parent == rig and top.parent_type == "BONE":
            return top.parent_bone in head
        top = top.parent
    if top is None or not any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers):
        return False
    bones = {group.index: group.name in head for group in obj.vertex_groups if group.name in rig.data.bones}
    here = away = 0.0
    for vertex in obj.data.vertices:
        for g in vertex.groups:
            if g.group in bones:
                if bones[g.group]:
                    here += g.weight
                else:
                    away += g.weight
    return here > 0.0 and away < 0.05 * here


def _label(name):
    return re.sub(r" Mesh(?=\.\d+$|$)", "", name).strip()


class Piece:
    soft = False

    def __init__(self, rig, bone, name, kind, objects):
        self.rig, self.bone, self.name, self.kind, self.objects = rig, bone, name, kind, objects
        self.shown, self.copies, points = False, [], []
        graph = bpy.context.evaluated_depsgraph_get()
        posed = rig.evaluated_get(graph)
        back = (posed.matrix_world @ posed.pose.bones[bone].matrix).inverted()
        for obj in objects:
            seen = obj.evaluated_get(graph)
            mesh = bpy.data.meshes.new_from_object(seen, preserve_all_data_layers=True, depsgraph=graph)
            mesh.transform(back @ seen.matrix_world)
            copy = bpy.data.objects.new(f"{obj.name} in the hand", mesh)
            for key in obj.keys():
                if key.startswith("assetloom") and not isinstance(obj[key], bpy.types.ID) and key != "assetloom_pairs":
                    copy[key] = obj[key]
            copy[COPY] = obj.name
            copy.parent = rig
            bpy.context.scene.collection.objects.link(copy)
            self.copies.append(copy)
            own = np.empty(len(mesh.vertices) * 3, np.float32)
            mesh.vertices.foreach_get("co", own)
            points.append(own.reshape(-1, 3))
        self.points = np.concatenate(points).astype(float)

    def remove(self):
        for copy in self.copies:
            mesh = copy.data
            bpy.data.objects.remove(copy)
            bpy.data.meshes.remove(mesh)

    def put(self, wears, plan, time):
        matrix, state = wears.where(self, plan, time)
        self.place(matrix)
        return {**state, "at": [float(v) for v in matrix @ Vector(self.points.mean(0))]}

    def place(self, matrix):
        for copy in self.copies:
            copy.matrix_world = matrix

    def show(self, used, force=False):
        """`used`: the copy is seen, else the piece itself."""
        if used == self.shown and not force:
            return False
        self.shown = used
        for obj in self.objects:
            obj.hide_viewport = obj.hide_render = used
        for copy in self.copies:
            copy.hide_viewport = copy.hide_render = not used
        return True


class Wardrobe:
    """The pieces of every character of a scene. Made when a scene is opened, before its meshes are listed."""

    def __init__(self, scene, layer):
        self.scene, self.layer, self.pieces, self.states, self.refused, self.layers = scene, layer, {}, {}, [], {}
        for rig in [obj for obj in layer.objects if obj.type == "ARMATURE"]:
            bone = next((b for b in rig.data.bones if b.name.lower() in ("head", "spine.006")), None)
            if bone is None or rig.parent is not None and rig.parent.type == "ARMATURE":
                continue
            head, found = {bone.name, *(b.name for b in bone.children_recursive)}, {}
            for obj in rig.children_recursive:
                if obj.type != "MESH" or not obj.visible_get(view_layer=layer) or not 3 < len(obj.data.vertices) < 200_000:
                    continue
                top, line = obj, [obj.name]
                while top.parent is not None and top.parent != rig:
                    top = top.parent
                    line.append(top.name)
                if kind := kind_of(*line):
                    if _on_head(obj, rig, head):
                        found.setdefault(top.name, (kind, []))[1].append(obj)
            for name, (kind, objects) in found.items():
                piece = Piece(rig, bone.name, name, kind, objects)
                if np.ptp(piece.points, axis=0).max() * max(rig.matrix_world.to_scale()) > MOST:
                    piece.remove()
                else:
                    self.pieces[rig.name, name] = piece
            self._jackets(rig)
            self._clothes(rig)
        if self.pieces:
            layer.update()

    def _jackets(self, rig):
        bones = animation_coat.roles(rig)
        worn = [obj for obj in rig.children_recursive if obj.type == "MESH" and obj.parent == rig and obj.visible_get(view_layer=self.layer)
                and any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers) and COPY not in obj.keys()]
        jackets = [obj for obj in worn if animation_coat.is_jacket(obj.name)]
        same = {}                               # a jacket can be made of several meshes, a lining or false buttons
        for obj in sorted(jackets, key=lambda obj: -len(obj.data.vertices)):
            same.setdefault(obj.get("assetloom_worn", obj.name), []).append(obj)
        for obj in worn:
            if obj not in jackets and obj.get("assetloom_worn") in same:
                same[obj["assetloom_worn"]].append(obj)
        meshes, jackets = [obj for some in same.values() for obj in some], [some[0] for some in same.values()]
        if not bones or not jackets:
            return
        ahead = [obj for obj in worn if obj not in meshes]
        body = max((obj for obj in ahead if re.match(r"(?i)genesis ?\d.*", obj.name)), key=lambda obj: len(obj.data.vertices), default=None) or max(
            ahead, key=lambda obj: len(obj.data.vertices), default=None)
        for obj in jackets:
            graph = bpy.context.evaluated_depsgraph_get()
            mine = same[obj.get("assetloom_worn", obj.name)]
            parts = [*mine, *(one for top in mine for one in top.children_recursive if one.type == "MESH" and one.visible_get(view_layer=self.layer))]
            others = [one for one in worn if one not in (obj, body) and one not in meshes]
            why = animation_coat.why_not(rig, parts, bones, body, others, graph) if len(jackets) == 1 else "is worn with another jacket"
            legs, zipped = animation_dress.legs(rig), animation_coat.zipper(rig, parts, bones)
            if why and "another" not in why and body is not None and ("closed" not in why or zipped and zipped["whole"]):
                # what AssetLoom puts under it covers the body; a zipper is opened first
                made = self.pieces[rig.name, obj.name] = animation_coat.Coat(rig, obj.name, parts, bones, zipped if "closed" in why else None, "closed")
                made.keep_out(body)
            elif why and "closed" in why and legs and body is not None:     # like a sweater then: over the head
                made = self.pieces[rig.name, obj.name] = animation_dress.MAKES["closed"](rig, obj.name, parts, {**bones, **legs}, "closed")
                made.keep_out(body)
            elif why:
                self.refused.append({"rig": rig.name, "name": obj.name, "label": _label(obj.name), "kind": "jacket", "no": why})
            else:
                self.pieces[rig.name, obj.name] = animation_coat.Coat(rig, obj.name, parts, bones)

    def _clothes(self, rig):
        """Shirts, dresses, pants, skirts and shoes."""
        bones, below = animation_coat.roles(rig), animation_dress.legs(rig)
        if not bones or not below:
            return
        bones = {**bones, **below}
        worn = [obj for obj in rig.children_recursive if obj.type == "MESH" and obj.parent == rig and obj.visible_get(view_layer=self.layer)
                and any(m.type == "ARMATURE" and m.object == rig for m in obj.modifiers) and COPY not in obj.keys()]
        body = max((obj for obj in worn if re.match(r"(?i)genesis ?\d.*", obj.name)), key=lambda obj: len(obj.data.vertices), default=None) or max(
            worn, key=lambda obj: len(obj.data.vertices), default=None)
        known = {name for one, name in self.pieces if one == rig.name}
        known |= {obj.name for (one, _), piece in self.pieces.items() if one == rig.name and piece.soft for obj in piece.objects}
        for obj in worn:
            if obj == body or obj.name in known or not 20 < len(obj.data.vertices) < 200_000:
                continue
            kind, why = animation_dress.sort_of(obj, rig, bones)
            if kind or why:
                self.refused = [one for one in self.refused if (one["rig"], one["name"]) != (rig.name, obj.name) or "jacket" in one["no"]]
            if why:
                self.refused.append({"rig": rig.name, "name": obj.name, "label": _label(obj.name), "kind": kind, "no": why})
            elif kind:
                parts = [obj, *(one for one in obj.children_recursive if one.type == "MESH" and one.visible_get(view_layer=self.layer))]
                first = animation_dress.words(obj.name).split()[:2]     # its buttons and buckles, which are meshes of their own
                parts += [one for one in worn if one not in parts and one != body and max(one.dimensions) < 0.2 and (
                    one.get("assetloom_worn", 0) == obj.get("assetloom_worn", 1) or animation_dress.words(one.name).split()[:2] == first)]
                made = self._in_front(rig, obj, parts, bones, body) if kind == "shirt" else None
                made = self.pieces[rig.name, obj.name] = made or animation_dress.MAKES[kind](rig, obj.name, parts, bones, kind)
                if kind in ("dress", "shirt") and not made.opens and made.zipped:
                    made.comes_by_itself = "unzip"
                elif kind in ("dress", "shirt") and not made.opens and animation_dress.Falling.suits(rig, obj, bones, kind):
                    made.comes_by_itself = "down"
                elif getattr(made, "tied", None):
                    made.comes_by_itself = "untie"
                if kind not in ("shoes", "socks", "gloves"):
                    made.keep_out(body)
                made.long_one = kind == "shirt" and animation_dress.below_hips(rig, obj, bones)
        kinds = {piece.kind for (one, _), piece in self.pieces.items() if one == rig.name}
        for part, covered in animation_dress.COVERS.items():
            if (kinds & covered or part == "bottom" and self._long_ones(rig.name)) and (part != "feet" or any(m.type == "MASK" and m.show_viewport for m in body.modifiers)):
                made = animation_dress.Layer(rig, body, part, bones)
                if made.empty:
                    made.remove()
                else:
                    self.layers[rig.name, part] = made

    @staticmethod
    def _in_front(rig, obj, parts, bones, body):
        """A vest, a hoodie or a shirt that is open in front, or that a zipper opens: it comes off like a jacket. Else None."""
        why = animation_coat.why_not(rig, parts, bones, body, [], bpy.context.evaluated_depsgraph_get())
        zipped = animation_coat.zipper(rig, parts, bones) if "closed" in why else None
        return animation_coat.Coat(rig, obj.name, parts, bones, zipped, "shirt") if "closed" not in why or zipped and zipped["whole"] else None

    def _under(self, by_rig, time):
        """What is seen under clothes that are off. Returns whether anything changed."""
        changed = False
        for (rig, part), layer in self.layers.items():
            wears = by_rig[rig].wears if rig in by_rig else None
            off = wears is not None and any(piece.shown for (one, _), piece in self.pieces.items()
                                            if one == rig and piece.soft and piece.kind in animation_dress.COVERS[part]
                                            and (piece.kind != "closed" or not self._under_it(rig, part)))
            if part == "bottom" and wears is not None:
                off = off or any(piece.shown for piece in self._long_ones(rig))
            changed |= layer.show(off)
        return changed

    def _long_ones(self, rig):
        """Shirts that are all that covers the hips, such as a sleepshirt."""
        if any(one == rig and piece.soft and piece.kind in animation_dress.COVERS["bottom"] for (one, _), piece in self.pieces.items()):
            return []
        return [piece for (one, _), piece in self.pieces.items() if one == rig and getattr(piece, "long_one", False)]

    def _under_it(self, rig, part):
        """Whether something is worn under a closed jacket: then no undershirt is needed."""
        return any(one == rig and piece.soft and not piece.shown and piece.kind in animation_dress.COVERS[part] - {"closed"} for (one, _), piece in self.pieces.items())

    def choose(self):
        """After the meshes were listed: only the pieces themselves are seen."""
        for piece in self.pieces.values():
            piece.show(False, True)
        for layer in self.layers.values():
            layer.show(False, True)
        if self.pieces:
            self.layer.update()

    def about(self):
        return [{"rig": rig, "name": name, "label": self._called(piece), "kind": piece.kind,
                 **({"way": way} if (way := getattr(piece, "comes_by_itself", "")) in ("down", "zip", "backzip", "open", "untie", "unzip") else {})} for (rig, name), piece in self.pieces.items()] + self.refused

    @staticmethod
    def _called(piece):
        """A mesh name that says nothing ("ComfySleepgG8") is shown as the item it came with."""
        item = str(piece.objects[0].get("assetloom_worn", "")).lstrip("!")
        return item if piece.soft and item and animation_dress.kind_of(piece.name) is None and not animation_coat.is_jacket(piece.name) else _label(piece.name)

    def show(self, players, time, pose):
        """Puts every piece where it is at this moment, when everybody has the pose of it. `players`: the performances;
        `pose(performance, time)` gives one of them the pose of another time. Returns whether `pose` was used: then
        everybody has to get the pose of this moment again, and this is called once more."""
        by_rig, again, changed, self.states = {one.preview.rig.name: one for one in players}, False, False, {}
        for (rig, name), piece in self.pieces.items():
            wears = by_rig[rig].wears if rig in by_rig else None
            plan = wears.plan(name) if wears is not None else ()
            if plan and wears.learn(piece, plan, pose, time):
                again = True
        for (rig, name), piece in self.pieces.items():
            wears = by_rig[rig].wears if rig in by_rig else None
            plan = wears.plan(name) if wears is not None else ()
            changed |= piece.show(bool(plan) and (not piece.soft or wears.off(piece, plan, time)))
            if plan and not again:
                self.states[rig, name] = piece.put(wears, plan, time)
                changed = True
        if not again:
            changed |= self._under(by_rig, time)
        if changed:
            self.layer.update()
        return again

    def leave(self):
        """What the scene itself has is seen again."""
        if any([piece.show(False) for piece in (*self.pieces.values(), *self.layers.values())]):
            self.layer.update()

    def keyed(self, players, first, last, fps):
        """For the saved copy, with the baked actions playing: pieces that are used get keys. Returns what undoes that."""
        scene, now = self.scene, self.scene.frame_current

        def pose(_, time):
            frame = first + time * fps
            scene.frame_set(math.floor(frame), subframe=frame - math.floor(frame))
        if self.pieces:
            self.show(players, 0.0, pose)
        used, spare, coats = [], [], []
        plans = {one.preview.rig.name: one.wears for one in players}
        for (rig, name), piece in self.pieces.items():
            if piece.soft:
                coats += [piece] if rig in plans and plans[rig].plan(name) else []
                spare.extend([] if piece in coats else [*piece.copies, piece.frame])
            else:
                (used if piece.shown else spare).extend(piece.copies)
        films = [animation_coat.Film(coat) for coat in coats]
        under = [layer for (rig, part), layer in self.layers.items() if any(coat.rig.name == rig and coat.kind in animation_dress.COVERS[part] for coat in coats)]
        spare += [layer.obj for layer in self.layers.values() if layer not in under]
        seen = {layer: [] for layer in under}
        homes = {copy: list(copy.users_collection) for copy in spare}
        for copy, home in homes.items():        # the saved copy gets only what it needs
            for box in home:
                box.objects.unlink(copy)
        last_turn = {}
        heavy = [obj for obj in scene.objects if (used or coats) and obj.type in ("MESH", "CURVES", "CURVE") and not obj.hide_viewport and obj not in used
                 and not any(obj in coat.objects or obj in coat.copies for coat in coats) and not any(obj == layer.obj for layer in under)]
        for obj in heavy:                       # only the bones are needed: the skin takes most of the time of a frame
            obj.hide_viewport = True
        for index in range(last - first + 1 if used or coats else 0):
            scene.frame_set(first + index)
            if self.show(players, index / fps, pose):
                scene.frame_set(first + index)
                self.show(players, index / fps, pose)
            for film in films:
                film.key(first + index)
            for layer, when in seen.items():
                if not when or when[-1][1] != layer.shown:
                    when.append((first + index, layer.shown))
            for copy in used:
                copy.rotation_mode = "QUATERNION"
                copy.matrix_world = copy.matrix_world.copy()
                if copy in last_turn and copy.rotation_quaternion.dot(last_turn[copy]) < 0:
                    copy.rotation_quaternion = -copy.rotation_quaternion
                last_turn[copy] = copy.rotation_quaternion.copy()
                copy.keyframe_insert("location", frame=first + index)
                copy.keyframe_insert("rotation_quaternion", frame=first + index)
        for film in films:
            film.finish()
        for layer, when in seen.items():
            for frame, visible in when:
                layer.key(frame, visible)
        for obj in heavy:
            obj.hide_viewport = False
        scene.frame_set(now)

        def undo():
            for film in films:
                film.undo()
            for copy, home in homes.items():
                for box in home:
                    box.objects.link(copy)
            for copy in (*used, *(layer.obj for layer in under), *{layer.body for layer in under if layer.sunk is not None}):
                action = copy.animation_data.action if copy.animation_data else None
                copy.animation_data_clear()
                if action is not None and action.users == 0:
                    bpy.data.actions.remove(action)
            self.leave()
        return undo
