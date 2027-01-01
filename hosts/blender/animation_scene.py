"""Evaluate a private Blender scene for AssetLoom's Animation workspace."""
from __future__ import annotations

import importlib
import math
from pathlib import Path
import re
import sys
from types import ModuleType

import bpy
from mathutils import Matrix, Quaternion, Vector
import numpy as np

from animation_clips import ClipPlayer, restore_transform, transform_state
from animation_colours import pictures as _pictures
from animation_recovery import apply_recovery


_STAGE = np.array(((1, 0, 0), (0, 0, -1), (0, 1, 0)), dtype=np.float32)
_LARGE = 60_000         # vertices of a mesh whose shading is not renewed in every frame
_PREVIEW_VERTEX_LIMIT = 450_000
_PREVIEW_LOOP_LIMIT = 2_700_000
# What stands still (a street, a house) is read once and then only drawn, so much more of it fits: a whole set of DAZ.
_STILL_VERTEX_LIMIT = 1_600_000
_STILL_LOOP_LIMIT = 9_600_000


def _room():
    """How much still fits into the picture, of what moves and of what stands still: [vertices, corners] for each."""
    return {True: [_PREVIEW_VERTEX_LIMIT, _PREVIEW_LOOP_LIMIT], False: [_STILL_VERTEX_LIMIT, _STILL_LOOP_LIMIT]}
_CHANGING_TOPOLOGY = {"ARRAY", "BOOLEAN", "BUILD", "DECIMATE", "FLUID", "MASK", "MIRROR", "NODES",
                      "PARTICLE_SYSTEM", "REMESH", "SKIN", "SOLIDIFY", "TRIANGULATE", "WELD"}
_MAX_TURN = math.radians(62)
_MAX_REACH = 0.22  # fraction of character height
_REACH_CONSTRAINTS = {"LIMIT_ROTATION"}
_GENERIC = {
    "pelvis": ("hips", "pelvis", "hip"), "spine_low": ("spine", "abdomenLower", "spine1"),
    "chest": ("chestUpper", "chest", "upperChest", "spine2"), "head": ("head",),
}
_SIDES = {
    "upper_arm": ("upper_arm.{s}", "{s}_upperarm", "{s}ShldrBend", "{side}Arm"),
    "forearm": ("forearm.{s}", "{s}_forearm", "{s}ForearmBend", "{side}ForeArm"),
    "hand": ("hand.{s}", "{s}_hand", "{s}Hand", "{side}Hand"),
    "thigh": ("thigh.{s}", "{s}_thigh", "{s}ThighBend", "{side}UpLeg"),
    "shin": ("shin.{s}", "{s}_shin", "{s}Shin", "{side}Leg"),
    "foot": ("foot.{s}", "{s}_foot", "{s}Foot", "{side}Foot"),
}


def _key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower().rsplit(":", 1)[-1])


def _rig_adapter():
    # Use the installed Studio's routing when enabled. Loading the adapter on
    # its own also works with Studio data saved into a file without registering
    # the entire interactive extension in this background process.
    modules = [name for name in bpy.context.preferences.addons.keys() if name.endswith(".ai_motion_studio")]
    for module in modules:
        try:
            return importlib.import_module(module + ".characters.rig_adapter").RigAdapter
        except (ImportError, AttributeError):
            pass
    for kind in ("USER", "SYSTEM"):
        root = bpy.utils.resource_path(kind)
        if not root:
            continue
        for path in Path(root, "extensions").glob("*/ai_motion_studio/characters/rig_adapter.py"):
            package = ModuleType("_assetloom_studio_rig")
            package.__path__ = [str(path.parent.parent)]
            sys.modules[package.__name__] = package
            try:
                return importlib.import_module(package.__name__ + ".characters.rig_adapter").RigAdapter
            except (ImportError, AttributeError):
                continue
    return None


def _fallback_roles(rig):
    names = {_key(bone.name): bone.name for bone in rig.pose.bones}
    presets = dict(_GENERIC)
    for suffix, side in (("l", "Left"), ("r", "Right")):
        for role, aliases in _SIDES.items():
            presets[f"{role}_{suffix}"] = tuple(alias.format(s=suffix, side=side) for alias in aliases)
    return {role: names[key] for role, aliases in presets.items()
            if (key := next((_key(alias) for alias in aliases if _key(alias) in names), None))}


def stage_point(vector):
    return (float(vector.x), float(vector.z), float(-vector.y))


def _sources(scene):
    state = getattr(scene, "ai_motion_studio", None) or scene.get("ai_motion_studio")
    if state is None:
        return "", ""
    def get(key):
        return str(getattr(state, key, "") or state.get(key, ""))
    legacy = get("character_name")
    return get("animation_character_name") or legacy, get("morph_character_name") or legacy


def _connected(child, parent):
    return parent in child.parent_recursive


def _parents(obj):
    while obj.parent:
        obj = obj.parent
        yield obj


def _limit(vector, maximum):
    if vector.length > maximum:
        vector.length = maximum
    return vector


def _rotation(vector):
    vector = _limit(vector, _MAX_TURN)
    return Quaternion(vector.normalized(), vector.length) if vector.length > 1e-8 else Quaternion()


def _most(obj):
    """The material most of a mesh is made of: a body is skin, not the nails its first material is for."""
    slots = [slot.material for slot in obj.material_slots]
    if len(slots) > 1 and len(obj.data.polygons):
        used = np.empty(len(obj.data.polygons), np.int32)
        obj.data.polygons.foreach_get("material_index", used)
        for index in np.argsort(-np.bincount(used, minlength=len(slots))):
            if index < len(slots) and slots[index] is not None:
                return slots[index]
    return next((material for material in slots if material), None)


class PreviewMesh:
    def __init__(self, obj, character, moving):
        self.obj = obj
        self.character = character
        self.moving = moving
        self.layout = None
        self.indices = None
        self.present = False
        self.shading, self.age = None, 0        # the normals sent last, and for how many frames
        self.dirty = False                      # it was put somewhere else: sent once more, see animation_things
        self.split = None                       # of what is shown with its texture: the point of the mesh each shown point is
        self.verify_topology = any(modifier.type in _CHANGING_TOPOLOGY for modifier in obj.modifiers)

        self.links = None

    def stitch(self, evaluated, body, pos, normals, topology):
        """Follow the animated body rim, including the edge points added by subdivision."""
        if topology or self.links is None:
            pairs = np.asarray(self.obj["assetloom_pairs"], int).reshape(-1, 2)
            def along(mesh, rim):
                edges = np.empty(len(mesh.edges)*2, np.int32)
                mesh.edges.foreach_get("vertices", edges)
                links = {}
                for a,b in edges.reshape(-1,2).tolist():
                    if a in rim:
                        links.setdefault(b, set()).add(rim[a])
                    if b in rim:
                        links.setdefault(a, set()).add(rim[b])
                return {tuple(sorted(v)): k for k,v in links.items() if len(v) == 2}

            own = along(evaluated.data, dict(pairs))
            other = along(body.data, {b:b for a,b in pairs})
            extra = [(own[k], other[k]) for k in own.keys() & other.keys()]
            self.links = np.asarray(pairs.tolist()+extra, int).T
        a,b = self.links
        if len(a) and a.max() < len(pos) and b.max() < len(body.data.vertices):
            matrix = np.asarray(body.matrix_world, dtype=np.float32)
            source = body.data.vertices
            pos[a] = np.asarray([source[int(i)].co[:] for i in b]) @ matrix[:3,:3].T @ _STAGE + matrix[:3,3] @ _STAGE
            normals[a] = np.asarray([source[int(i)].normal[:] for i in b]) @ np.linalg.pinv(matrix[:3,:3]) @ _STAGE

    def read(self, evaluated, topology, graph=None):
        mesh = evaluated.data
        count = len(mesh.vertices)
        layout = (count, len(mesh.polygons), len(mesh.loops))
        topology = topology or layout != self.layout
        self.layout = layout
        position = np.empty(count * 3, np.float32)
        place = mesh.attributes.get("position")     # these two are copied in one piece, unlike what `vertices` gives
        (place.data if place else mesh.vertices).foreach_get("vector" if place else "co", position)
        matrix = np.asarray(evaluated.matrix_world, dtype=np.float32)
        basis = matrix[:3, :3]
        position = np.einsum("ij,jk->ik", position.reshape(-1, 3), basis.T @ _STAGE) + matrix[:3, 3] @ _STAGE
        self.age += 1
        if topology or self.shading is None or count < _LARGE or self.age > 3:      # hair: working these out takes the longest
            normal = np.empty(count * 3, np.float32)
            mesh.vertex_normals.foreach_get("vector", normal)
            self.shading = np.einsum("ij,jk->ik", normal.reshape(-1, 3), np.linalg.pinv(basis) @ _STAGE)
            self.age = 0
        normal = self.shading
        body = self.obj.get("assetloom_body")
        if body is not None and graph is not None:
            self.stitch(evaluated, body.evaluated_get(graph), position, normal, topology)
        descriptor = None
        if topology or self.verify_topology:
            indices = np.empty(len(mesh.loop_triangles) * 3, np.uint32)
            mesh.loop_triangles.foreach_get("vertices", indices)
            topology = topology or not np.array_equal(indices, self.indices)
        places, groups = None, []
        if topology:
            self.split = None
            painted = _pictures(evaluated)      # as it is shown: with more faces when a modifier divides them
            if painted:                         # with its textures: a point for each place it has in a texture
                corners = len(mesh.loops)
                of = np.empty(corners, np.int64)
                mesh.loops.foreach_get("vertex_index", of)
                uv = np.empty(corners * 2, np.float32)
                mesh.uv_layers.active.data.foreach_get("uv", uv)
                uv = uv.reshape(-1, 2)
                fine = np.clip(np.round(uv.astype(np.float64) * 8192.0), -(2 ** 20), 2 ** 20 - 1).astype(np.int64) + 2 ** 20
                _same, first, which = np.unique(of * 2 ** 42 + fine[:, 0] * 2 ** 21 + fine[:, 1], return_index=True, return_inverse=True)
                self.split, places = of[first], uv[first]
                corner = np.empty(len(mesh.loop_triangles) * 3, np.int64)
                mesh.loop_triangles.foreach_get("loops", corner)
                face = np.empty(len(mesh.loop_triangles), np.int32)
                mesh.loop_triangles.foreach_get("polygon_index", face)
                kind = painted[0][face]         # what is painted from one texture lies together, to be drawn at once
                hidden = mesh.attributes.get("assetloom_hidden")
                if hidden is not None:
                    mask = np.empty(len(mesh.polygons), bool)
                    hidden.data.foreach_get("value", mask)
                    kind[mask[face]] = -1
                order = np.argsort(kind, kind="stable")
                if len(order) and kind[order[0]] < 0:
                    order = order[kind[order] >= 0]  # Skip the transparent eye cover
                shown = which.reshape(-1)[corner].reshape(-1, 3)[order].reshape(-1).astype(np.uint32)
                amount, begin = np.bincount(kind[order], minlength=len(painted[1])), 0
                for (file, gaps, tint), triangles in zip(painted[1], amount):
                    if triangles:
                        groups.append({"picture": file, "gaps": gaps, "tint": list(tint), "start": int(begin) * 3, "count": int(triangles) * 3})
                        begin += triangles
        if topology:
            self.indices = indices
            if self.split is not None:
                indices = shown
            first_material = _most(evaluated)
            color = list(first_material.diffuse_color[:3]) if first_material else (
                [0.55, 0.64, 0.67] if self.character else [0.32, 0.37, 0.39])
            painted = self.obj.get("assetloom_colour")          # see animation_colours: what its textures look like
            if painted is not None and len(painted) == 3:
                color = [float(value) for value in painted]
            owner = self.obj.find_armature() or self.obj.parent
            descriptor = {"name": self.obj.name, "character": self.character,
                          "rig": owner.name if owner is not None and owner.type == "ARMATURE" else "",
                          "index_count": len(indices), "color": color}
            if places is not None:
                descriptor.update(uv=True, groups=groups, strands=bool(self.obj.get("assetloom_strands")))
                descriptor["eyes"] = bool(self.obj.get("assetloom_eyes"))
                descriptor["skin"] = bool(self.obj.get("assetloom_skin"))
        else:
            indices = np.empty(0, np.uint32)
        self.present = True
        if self.split is not None:
            position, normal, count = position[self.split], normal[self.split], len(self.split)
        return descriptor, count, (position.tobytes(), normal.tobytes(), indices.tobytes(),
                                   places.astype(np.float32).tobytes() if places is not None else b"")


class ScenePreview:
    def __init__(self, scene_name="", rig_name="", mesh=True, responsive=True):
        context = bpy.context
        self.scene = bpy.data.scenes.get(scene_name) if scene_name else context.scene
        if self.scene is None:
            raise ValueError("The saved Blender scene could not be found.")
        if context.window.scene != self.scene:
            context.window.scene = self.scene
        self.layer = context.view_layer
        self.motion_name, self.display_name = _sources(self.scene)
        rigs = [obj for obj in self.layer.objects if obj.type == "ARMATURE" and "assetloom_worn_copy" not in obj]
        available = {obj.name: obj for obj in rigs}
        active = self.layer.objects.active
        if rig_name and rig_name not in available:
            raise ValueError("The take's character is missing from the Blender scene.")
        self.rig = (available.get(rig_name or self.motion_name) or
                    (active if active in rigs else None) or
                    next((obj for obj in rigs if obj.animation_data and obj.animation_data.action), None) or
                    next(iter(rigs), None))
        if self.rig is None:
            raise ValueError("Open a Blender scene with a rigged character.")
        self.rigs = list(available)
        self.roles = {}
        self.forward = Vector((0, -1, 0))
        self._dials = None
        adapter_type = _rig_adapter()
        self.adapter = adapter_type.build(self.rig) if adapter_type else None
        if self.adapter:
            self.roles.update(self.adapter.roles)
            self.forward = self.adapter.forward_vector()
        for role, name in _fallback_roles(self.rig).items():
            if name not in self.roles.values():
                self.roles.setdefault(role, name)
        self.roles = {role: self.rig.pose.bones[name] for role, name in self.roles.items()}
        self.root = self.roles.get("pelvis")
        root_name = self.adapter.root_motion_bone_name() if self.adapter else None
        if root_name:
            self.root = self.rig.pose.bones.get(root_name) or self.root
        elif self.root:
            while self.root.parent:
                self.root = self.root.parent
        self._old_pose = {}
        self._old_rig = None
        self._place = self._seat = None
        self._mesh = mesh
        self._responsive = responsive
        self._simplify = self.scene.render.use_simplify, self.scene.render.simplify_subdivision
        self._hidden = []
        self.meshes = []
        self.skipped = []
        self._first = True
        self.chosen = False                     # its meshes were listed before the first picture, see animation_wear
        self.height = self._height()
        self.chains = self._chains()
        self.ik_controls = self._ik_controls()
        self.clips = ClipPlayer(self.rig, self.root, self.roles.get("pelvis"), self._upper_controls())
        self.recovery_status = ""
        self.recovery_surfaces = {}
        self.configure_preview(True)

    def configure_preview(self, enabled):
        simplify, subdivision = self._simplify
        if enabled and self._responsive:
            simplify, subdivision = True, 0
        self.scene.render.use_simplify = simplify
        self.scene.render.simplify_subdivision = subdivision
        for obj in self._hidden:
            obj.hide_viewport = enabled

    def metadata(self):
        scene = self.scene
        ad = self.rig.animation_data
        first, last = ((scene.frame_preview_start, scene.frame_preview_end) if scene.use_preview_range
                       else (scene.frame_start, scene.frame_end))
        if len(own := self.rig.get("assetloom_range", ())) == 2:        # one of several, see animation_cast
            first, last = own
        return {"scene": scene.name, "rig": self.rig.name, "rigs": self.rigs,
                "motion_rig": self.motion_name, "display_rig": self.display_name,
                "action": ad.action.name if ad and ad.action else "",
                "adapter": self.adapter.family if self.adapter else "Generic humanoid",
                "first": first, "last": last,
                "fps": scene.render.fps / scene.render.fps_base,
                "height": self.height, "roles": list(self.roles), "reach": sorted(set(self.chains) | set(self.ik_controls)),
                "props": sorted(obj.name for obj in self.layer.objects if self.is_prop(obj)),
                "clips": self.clips.available(), "bones": sorted(bone.name for bone in self.rig.pose.bones)}

    def beginning(self, first):
        """Where on the ground the character starts, and which way it looks then (an angle from the x axis)."""
        self.restore()
        self._set_frame(first)
        rig = self.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        hips = self.roles.get("pelvis") or self.root
        spot = rig.matrix_world @ (rig.pose.bones[hips.name].head if hips else Vector())
        ahead = self.forward
        if self.root:
            turn = rig.pose.bones[self.root.name].matrix.to_quaternion() @ self.root.bone.matrix_local.to_quaternion().inverted()
            ahead = turn @ ahead
        ahead = rig.matrix_world.to_3x3() @ ahead
        return [spot.x, spot.y], math.atan2(ahead.y, ahead.x)

    def stand(self, place):
        """The whole character starts somewhere else. `place`: from and to are spots on the ground, turn is an angle."""
        if place == self._place:
            return
        if self._seat is None:
            top = self.rig
            while top.parent is not None:
                top = top.parent
            if any(o.type == "ARMATURE" and o != self.rig and self.rig not in _parents(o) for o in top.children_recursive):
                raise ValueError(f"{self.rig.name} is attached to another character and can't be moved alone.")
            self._seat = bpy.data.objects.new(f"{self.rig.name} start", None)
            self._seat.empty_display_size = self.height * 0.1
            self.scene.collection.objects.link(self._seat)
            top.parent = self._seat
            top.matrix_parent_inverse = Matrix.Identity(4)
        matrix = Matrix.Identity(4)
        if place:
            matrix = (Matrix.Translation((*place["to"], 0.0)) @ Matrix.Rotation(place["turn"], 4, "Z")
                      @ Matrix.Translation((-place["from"][0], -place["from"][1], 0.0)))
        self._seat.matrix_world = matrix
        self._place = place
        self.layer.update()

    def is_prop(self, obj):
        return (obj.type == "MESH" and obj.visible_get(view_layer=self.layer)
                and not any(parent.type == "ARMATURE" for parent in _parents(obj))
                and not any(modifier.type == "ARMATURE" for modifier in obj.modifiers))

    def _height(self):
        points = [self.rig.matrix_world @ point for bone in self.roles.values()
                  for point in (bone.bone.head_local, bone.bone.tail_local)]
        if not points:
            return max(max(self.rig.dimensions), 0.01)
        return max(max(p.z for p in points) - min(p.z for p in points), 0.01)

    def _chains(self):
        chains = {}
        for side in ("l", "r"):
            for names in (("upper_arm", "forearm", "hand"), ("thigh", "shin", "foot")):
                roles = [f"{name}_{side}" for name in names]
                upper, lower, end = [self.roles.get(role) for role in roles]
                if not (upper and lower and end and _connected(lower, upper) and _connected(end, lower)):
                    continue
                if not self._fk_usable(upper, lower):
                    continue
                chains[roles[-1]] = upper, lower, end
        return chains

    @staticmethod
    def _fk_usable(*bones):
        return all(c.type in _REACH_CONSTRAINTS or c.mute or c.influence <= 0.001
                   for bone in bones for c in bone.constraints)

    def _ik_controls(self):
        if self.adapter is None or self.adapter.family != "MHX":
            return {}
        package = type(self.adapter).__module__.rsplit(".", 1)[0]
        try:
            profile = importlib.import_module(f"{package}.leg_controls").discover_leg_control_profile(self.rig)
        except (ImportError, AttributeError, ValueError):
            profile = None
        controls = {}
        for side, suffix in (("l", "L"), ("r", "R")):
            hand = self.rig.pose.bones.get(f"hand.ik.{suffix}")
            property_name = f"MhaArmIk_{suffix}"
            if hand and property_name in self.rig:
                controls[f"hand_{side}"] = (property_name, hand)
            route = getattr(profile, "left" if side == "l" else "right", None)
            if route and route.status in ("ACTIVE", "AVAILABLE_INACTIVE", "PARTIAL_BLEND") and route.writable_controller:
                foot = self.rig.pose.bones.get(route.controller_bone)
                if foot and route.blend_property in self.rig:
                    controls[f"foot_{side}"] = (route.blend_property, foot)
        return controls

    def _active_ik(self, role):
        route = self.ik_controls.get(role)
        if route and float(self.rig.get(route[0], 0.0)) >= 0.5:
            return route[1]
        return None

    def _upper_controls(self):
        regions = ("spine", "chest", "neck", "head", "clavicle", "shoulder", "upper_arm", "forearm", "hand")
        upper = {bone.name for role, bone in self.roles.items() if role.startswith(regions)}
        upper.update(bone.name for role, (_, bone) in self.ik_controls.items() if role.startswith("hand_"))
        return {bone.name for bone in self.rig.pose.bones
                if bone.name in upper or any(parent.name in upper for parent in bone.parent_recursive)}

    def restore(self):
        if self._old_rig is not None:
            restore_transform(self.rig, self._old_rig)
            self._old_rig = None
        for name, original in self._old_pose.items():
            restore_transform(self.rig.pose.bones[name], original)
        self._old_pose.clear()

    def _remember_pose(self, owner):
        if owner == self.rig:
            if self._old_rig is None:
                self._old_rig = transform_state(owner)
        elif owner.name not in self._old_pose:
            self._old_pose[owner.name] = transform_state(owner)

    def _turn(self, bone, quaternion):
        if abs(quaternion.angle) <= 1e-7:
            return
        self._remember_pose(bone)
        matrix = quaternion.to_matrix().to_4x4() @ bone.matrix
        matrix.translation = bone.head
        bone.matrix = matrix

    def _shift(self, bone, vector):
        self._remember_pose(bone)
        matrix = bone.matrix.copy()
        matrix.translation += vector
        bone.matrix = matrix

    def _reach(self, role, vector):
        ik_control = self._active_ik(role)
        if ik_control is not None:
            self._shift(ik_control, vector)
            return
        if role not in self.chains:
            return
        upper, lower, end = self.chains[role]
        if not self._fk_usable(upper, lower):
            return
        a, b, c = upper.head.copy(), lower.head.copy(), end.head.copy()
        first, second = (b - a).length, (c - b).length
        target = c + vector - a
        if min(first, second, target.length) < 1e-6:
            return
        axis = target.normalized()
        perpendicular = (b - a) - axis * (b - a).dot(axis)
        if perpendicular.length < 1e-6:
            return
        distance = min(first + second - 1e-6, max(abs(first - second) + 1e-6, target.length))
        along = (first * first - second * second + distance * distance) / (2.0 * distance)
        elbow = axis * along + perpendicular.normalized() * math.sqrt(max(0.0, first * first - along * along))
        upper_turn = (b - a).rotation_difference(elbow)
        lower_direction = upper_turn @ (c - b)
        lower_turn = lower_direction.rotation_difference(axis * distance - elbow)
        self._turn(upper, upper_turn)
        self._turn(lower, upper_turn.inverted() @ lower_turn @ upper_turn)
        if all(c.type in _REACH_CONSTRAINTS | {"COPY_LOCATION"} for c in end.constraints):
            self._turn(end, (lower_turn @ upper_turn).inverted())

    def dials(self, values):
        """The rig controls, on top of the pose the rig has now (assetloom/animation_rig.py)."""
        self.undialled = {}
        for name, basis in (getattr(self, "stays", None) or {}).items():   # an arm that holds a thing at the ear
            bone = self.rig.pose.bones.get(name)
            if bone is not None:
                self._remember_pose(bone)
                bone.matrix_basis = basis[0] if basis[1] >= 1.0 else bone.matrix_basis.lerp(basis[0], basis[1])
        if not values:
            if getattr(self, "stays", None):
                self.layer.update()
                self._aim()
            return
        import animation_rig_controls
        if self._dials is None:
            self._dials = animation_rig_controls.Controls(self.rig, self.forward)
        # What these bones did before the dials: a search for new dial values starts from there (animation_hold.lift).
        self.undialled = {name: self.rig.pose.bones[name].matrix_basis.copy() for name in self._dials.bones(values)}
        if self._dials.apply(values, self._remember_pose) or getattr(self, "stays", None):
            self.layer.update()
        self._aim()

    def _aim(self):
        """A thing at the ear or the mouth goes after the head (animation_hold.aim)."""
        aims = getattr(getattr(self, "stays", None), "aims", None)
        if aims:
            import animation_hold
            animation_hold.aim(self, aims)

    def dial_bones(self, values):
        import animation_rig_controls
        if self._dials is None:
            self._dials = animation_rig_controls.Controls(self.rig, self.forward)
        return self._dials.bones(values)

    def _set_frame(self, frame):
        whole = math.floor(frame)
        self.scene.frame_set(whole, subframe=frame - whole)

    def evaluate(self, frame, controls, clips=(), clock=0.0):
        self.restore()
        self.recovery_status = ""
        prepared = self.clips.prepare(clips, self._set_frame, self.layer.update)
        self._set_frame(frame)
        if self.clips.apply(prepared, clock, self._remember_pose, self.layer.update):
            self.layer.update()
        if not controls:
            return
        world = self.rig.matrix_world
        inverse = world.to_3x3().inverted_safe()
        rotation_inverse = world.to_quaternion().inverted()
        up = Vector((0, 0, 1))
        forward = self.forward.copy()
        if self.root:
            root_turn = self.root.matrix.to_quaternion() @ self.root.bone.matrix_local.to_quaternion().inverted()
            forward = root_turn @ forward
            forward.z = 0
        forward = forward.normalized() if forward.length > 1e-6 else self.forward
        right = forward.cross(up).normalized()
        for role, edit in controls.items():
            if role.startswith("bone:"):
                bone = self.rig.pose.bones.get(role[5:])
            else:
                bone = self._active_ik(role) or self.roles.get(role)
            if bone is None:
                continue
            turn = rotation_inverse @ Vector(edit.get("rotate", (0, 0, 0)))
            pitch, yaw, bank = edit.get("body_turn", (0, 0, 0))
            turn += -right * pitch + up * yaw + forward * bank
            self._turn(bone, _rotation(turn * (math.pi / 180.0)))
            if "translate" in edit and self.root:
                move = _limit(Vector(edit["translate"]), _MAX_REACH * 2.0) * self.height
                self._shift(self.root, inverse @ move)
        if self._old_pose:
            self.layer.update()
        for role, edit in controls.items():
            if not ("reach" in edit or "body_reach" in edit):
                continue
            x, y, z = edit.get("body_reach", (0, 0, 0))
            vector = Vector(edit.get("reach", (0, 0, 0))) + world.to_quaternion() @ (right * x + forward * y + up * z)
            vector = _limit(vector, _MAX_REACH) * self.height
            if vector.length > 1e-8:
                self._reach(role, inverse @ vector)
        if self._old_pose:
            self.layer.update()

        recovery = controls.get("recovery")
        if recovery:
            manual = any("reach" in controls.get(role, {}) for role in ("foot_l", "foot_r"))
            self.recovery_status = "applied" if not manual and apply_recovery(self, recovery) else "released"

    def _choose_meshes(self, depsgraph):
        favored = {self.rig.name, self.display_name}
        objects = []
        for obj in self.layer.objects:
            if obj.type != "MESH" or not obj.visible_get(view_layer=self.layer):
                continue
            dependencies = [m.object for m in obj.modifiers if m.type == "ARMATURE" and m.show_viewport]
            lineage = [obj, *_parents(obj), *[item for item in dependencies if item]]
            character = any(item.name in favored for item in lineage)
            moving = character or bool(dependencies) or bool(obj.data.shape_keys) or any(
                item.animation_data or item.constraints or item.modifiers for item in lineage)
            objects.append((character, moving, obj))
        room = _room()
        # When not everything fits: the characters first, then small things (a chair, a ball) before a whole world,
        # and of a world its big parts (the ground, the houses) before its small ones.
        heavy, home = {}, {}
        for _character, _moving, obj in objects:
            root = next((item for item in (obj, *_parents(obj)) if "assetloom_thing" in item), None)
            home[obj.name] = root.name if root else ""
            if root:
                heavy[root.name] = heavy.get(root.name, 0) + len(obj.data.vertices)

        def order(part):
            obj = part[2]
            wide = max(obj.dimensions) ** 2 / max(1, len(obj.data.vertices))      # much to see for what it costs
            return (not part[0], heavy.get(home[obj.name], 0), -round(wide, 6), obj.name)

        for character, moving, obj in sorted(objects, key=order):
            if obj.get("assetloom_clear_film"):
                continue
            mesh = obj.evaluated_get(depsgraph).data
            size, corners = len(mesh.vertices), len(mesh.loops)
            left = room[bool(character or moving)]
            if self._responsive and (size == 0 or size > left[0] or corners > left[1]):
                self.skipped.append(obj.name)
                if size > 0 and self._responsive and obj.is_editable and not obj.animation_data:
                    self._hidden.append(obj)
                continue
            self.meshes.append(PreviewMesh(obj, character, moving))
            left[0] -= size
            left[1] -= corners

    def capture(self, focus_bone=""):
        evaluated = self.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        matrix = evaluated.matrix_world
        handles = {}
        for role, source in self.roles.items():
            bone = self.physical_bone(evaluated, role, source)
            point = bone.tail if role.startswith(("hand_", "foot_", "head")) else bone.head
            handles[role] = stage_point(matrix @ point)
        focused = evaluated.pose.bones.get(focus_bone) if focus_bone else None
        if focused:
            midpoint = focused.head.lerp(focused.tail, 0.5)
            handles[f"bone:{focus_bone}"] = stage_point(matrix @ midpoint)
        parts, arrays, removed = [], [], []
        skipped = []
        if self._mesh:
            depsgraph = bpy.context.evaluated_depsgraph_get()
            if self._first:
                if not self.chosen:
                    self._choose_meshes(depsgraph)
                self.configure_preview(True)
            skipped.extend(self.skipped)
            room = _room()
            for index, preview in enumerate(self.meshes):
                evaluated = preview.obj.evaluated_get(depsgraph)
                mesh = evaluated.data
                count, corners = len(mesh.vertices), len(mesh.loops)
                visible = preview.obj.visible_get(view_layer=self.layer)
                left = room[bool(preview.character or preview.moving)]
                fits = not self._responsive or (count <= left[0] and corners <= left[1])
                if not visible or not fits or not count:
                    if preview.present:
                        removed.append(index)
                        preview.present = False
                        preview.layout = preview.indices = None
                    if visible and not fits:
                        skipped.append(preview.obj.name)
                    continue
                left[0] -= count
                left[1] -= corners
                if preview.moving or not preview.present or preview.dirty:
                    preview.dirty = False
                    topology, count, data = preview.read(evaluated, not preview.present, depsgraph)
                    arrays.extend(data)
                    parts.append({"id": index, "count": count, "topology": topology})
        self._first = False
        return {"handles": handles, "parts": parts, "removed": removed, "skipped": skipped,
                "recovery": self.recovery_status}, b"".join(arrays)

    def physical_bone(self, evaluated, role, source):
        if self.adapter and self.adapter.family == "MHX" and role.startswith(("hand_", "foot_", "toe_")):
            side, part = role[-1].upper(), role.split("_", 1)[0]
            physical = evaluated.pose.bones.get(f"{part}.{side}")
            if physical:
                return physical
        return evaluated.pose.bones[source.name]
