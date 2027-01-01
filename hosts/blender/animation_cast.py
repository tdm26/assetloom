"""The other characters of a scene: each performs its own take while one of them is directed in the Animation tab."""
from __future__ import annotations

import math

import bpy
from mathutils import Matrix, Vector
import numpy as np

import animation_together as together
from animation_clips import action_curves
from animation_doll_rig import Performance, missing
from animation_scene import ScenePreview, stage_point

RANGE = "assetloom_range"       # on a rig: first and last frame of its own motion


def characters(preview):
    """Rigs that act on their own. Clothes with bones and rigs that copy another one move by themselves."""
    pair = {preview.motion_name, preview.display_name} - {""}
    found = []
    for obj in preview.layer.objects:
        if obj == preview.rig:
            found.append(obj)
            continue
        ad = obj.animation_data
        if (obj.type != "ARMATURE" or not obj.visible_get(view_layer=preview.layer) or not ad or not (ad.action or ad.nla_tracks)
                or (obj.name in pair and preview.rig.name in pair)):
            continue
        parent = obj.parent
        while parent is not None and parent.type != "ARMATURE":
            parent = parent.parent
        copies = any(getattr(c, "target", None) is not None and c.target.type == "ARMATURE" and c.target != obj
                     for bone in obj.pose.bones for c in bone.constraints)
        if parent is None and not copies:
            found.append(obj)
    return found


class Member:
    """One other character with everything it does already worked out, so that a frame costs next to nothing."""

    def __init__(self, main, rig):
        self.preview = ScenePreview(main.scene.name, rig.name, False, main._responsive)
        self.preview.doors = getattr(main, "doors", None)
        self.preview.wardrobe = getattr(main, "wardrobe", None)
        self.lame = missing(self.preview)
        self.performance = None if self.lame else Performance(self.preview)
        self.rig = rig
        ad = rig.animation_data
        action = ad.action if ad else None
        self.switches = sorted({curve.data_path[2:-2] for curve in action_curves(action, getattr(ad, "action_slot", None))
                                if curve.data_path.startswith('["')} & set(rig.keys())) if action else []
        self.size = len(rig.pose.bones) * 16
        self.before = self._read()
        self.known = self.data = self.take = None
        self.poses = []

    def _read(self):
        pose = np.empty(self.size, np.float32)
        self.rig.pose.bones.foreach_get("matrix_basis", pose)
        return pose, self.rig.matrix_basis.copy(), [self.rig[name] for name in self.switches]

    def _write(self, pose, place, switches):
        self.rig.pose.bones.foreach_set("matrix_basis", pose)
        self.rig.matrix_basis = place
        for name, value in zip(self.switches, switches):
            self.rig[name] = value
        self.rig.update_tag(refresh={"OBJECT", "DATA"})

    def read(self, data, model, progress, cancelled):
        """What it does by itself."""
        if data == self.data:
            return
        self.data = None
        take = model.from_dict(data)
        if self.performance:
            self.performance.use(take, model, lambda text: progress(f"{self.rig.name}: {text}"), cancelled)
        else:
            self.preview.stand(take.place)
        self.take, self.data = take, data

    def bake(self, company, progress, cancelled):
        """`company`: what those do that it meets. Works everything out unless nothing changed."""
        if (self.data, company) == self.known:
            return
        self.known, take = None, self.take
        if self.performance:
            self.performance.finish()
        self.length, self.fps = self.performance.duration if self.performance else take.duration, take.fps
        count = max(1, math.ceil(self.length * self.fps - 1e-6)) + 1
        poses = []
        try:
            with quiet(self.preview):
                for i in range(count):
                    if cancelled():
                        raise ValueError("Cancelled.")
                    if i % 60 == 0:
                        progress(f"{self.rig.name}: working out what happens · {i} / {count}")
                    self.evaluate(take, min(self.length, i / self.fps))
                    poses.append(self._read())
        finally:
            self.preview.restore()
        self.poses, self.known = poses, (self.data, company)

    def evaluate(self, take, seconds):
        import animation_hold
        self.preview.stays = animation_hold.stays(getattr(take, "holds", None), seconds)    # an arm that holds a thing at the ear
        if self.performance:
            self.performance.evaluate(seconds)
        else:
            frame, controls = take.sample(seconds)
            self.preview.evaluate(frame, controls, take.clip_plan(seconds), take.playback_time(seconds))
            self.preview.dials(take.dials_at(seconds))

    def show(self, time):
        at = min(max(0.0, time) * self.fps, len(self.poses) - 1)
        low = int(at)
        (a, place, switches), part = self.poses[low], at - low
        if part > 1e-3:
            b, further, _ = self.poses[low + 1]
            a, place = a + (b - a) * part, place.lerp(further, part)
        self._write(a, place, switches)

    def leave(self):
        self._write(*self.before)

    def head(self):
        bone = self.preview.roles.get("head")
        rig = self.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        spot = rig.pose.bones[bone.name].tail if bone else Vector((0, 0, self.preview.height))
        return rig.matrix_world @ spot


def quiet(preview):
    return Performance(preview).light()


class Cast:
    def __init__(self, main):
        self.main = main
        self.members = {}

    def about(self):
        """Every character that can be directed, with its own range and where its motion starts."""
        scene, found = self.main.scene, []
        whole = ((scene.frame_preview_start, scene.frame_preview_end) if scene.use_preview_range
                 else (scene.frame_start, scene.frame_end))
        with quiet(self.main):
            for rig in characters(self.main):
                own = rig.get(RANGE)
                first, last = own if own is not None and len(own) == 2 else whole
                preview = self.main if rig == self.main.rig else self.member(rig).preview
                spot, heading = preview.beginning(first)
                found.append({"rig": rig.name, "first": first, "last": last, "start": spot, "heading": heading})
        return found

    def member(self, rig):
        if rig.name not in self.members:
            self.members[rig.name] = Member(self.main, rig)
        return self.members[rig.name]

    def use(self, takes, model, main, progress, cancelled):
        """`main`: the performance of the one that is directed, or None when it has none."""
        wanted = {data["rig"] for data in takes}
        for name in [name for name in self.members if name not in wanted]:
            gone = self.members.pop(name)
            gone.preview.stand(None)
            gone.leave()
        here = []
        for data in takes:
            rig = self.main.layer.objects.get(data["rig"])
            if rig is not None and rig != self.main.rig:
                member = self.member(rig)
                member.read(data, model, progress, cancelled)
                here.append(member)
        acting = {member.rig.name: member.performance for member in here if member.performance}
        if main is not None:
            acting[self.main.rig.name] = main
        together.settle(acting)
        doors = getattr(self.main, "doors", None)
        if doors is not None:
            doors.players = list(acting.values())
        if main is not None:
            main.finish()
        for member in here:
            meets = member.performance is not None and member.performance.meetings
            company = [(name, repr(one.take)) for name, one in acting.items()] if meets else []
            if member.performance is not None:  # and those it goes around
                company.append(member.performance._seen)
            company += [(key, repr(doors.turns(key))) for key in sorted(doors.used)] if doors is not None else []
            member.bake(company, progress, cancelled)

    def suggest(self, main, name, time):
        member = self.members.get(name)
        if member is None or member.performance is None:
            return {"place": None, "line": 0.0}
        place, line = together.suggest(main, member.performance, time)
        return {"place": place, "line": line}

    def playing(self):
        return [member for member in self.members.values() if member.poses]

    def show(self, time):
        """After the directed character was put in place: evaluating it moved the whole scene to its own clock."""
        playing = self.playing()
        for member in playing:
            member.show(time)
        if playing:
            self.main.layer.update()

    def add(self, payload):
        playing = self.playing()
        for member in playing:
            payload["handles"][f"actor:{member.rig.name}"] = stage_point(member.head())
        if playing:
            payload["cast_end"] = max(member.length for member in playing)

    def leave(self):
        for member in self.members.values():
            member.preview.restore()
            member.leave()

    def close(self):
        self.leave()
        for member in self.members.values():
            member.preview.stand(None)
        self.members.clear()


def join(base, single, number, name=""):
    """The character of the scene file `single` comes into the open scene `base`, beside the ones that are there."""
    scene = base
    for rig in [o for o in scene.objects if o.type == "ARMATURE" and o.parent is None and RANGE not in o]:
        rig[RANGE] = [scene.frame_start, scene.frame_end]
    with bpy.data.libraries.load(single, link=False) as (source, wanted):
        wanted.scenes = source.scenes[:1]
    guest = wanted.scenes[0]
    objects = list(guest.objects)
    unseen = _unseen(guest)
    rig = next(o for o in objects if o.type == "ARMATURE" and o.parent is None)
    rate = scene.render.fps / scene.render.fps_base
    factor = rate / (guest.render.fps / guest.render.fps_base)
    first, last = guest.frame_start, guest.frame_end
    if abs(factor - 1.0) > 1e-6:                # the same speed in a scene with another frame rate
        for action in {o.animation_data.action for o in _animated(objects) if o.animation_data and o.animation_data.action}:
            _stretch(action, first, factor)
        last = first + round((last - first) * factor)
    rig[RANGE] = [first, last]
    taken = {o.name for o in scene.objects}
    if name:
        label, count = name, 2
        while label in taken:
            label, count = f"{name} {count}", count + 1
        rig.name = label
    box = bpy.data.collections.new(rig.name)
    scene.collection.children.link(box)
    for child in guest.collection.children:
        box.children.link(child)
    for obj in guest.collection.objects:
        box.objects.link(obj)
    bpy.data.scenes.remove(guest)
    height = max(0.3, max((rig.matrix_world @ b.tail_local).z for b in rig.data.bones))
    side = (number + 1) // 2 * (1 if number % 2 else -1)
    spot = bpy.data.objects.new(f"{rig.name} place", None)
    spot.empty_display_size = height * 0.1
    spot.location = (side * 0.55 * height, 0.0, 0.0)
    box.objects.link(spot)
    for obj in objects:
        if obj.parent is None:
            obj.parent = spot
            obj.matrix_parent_inverse = Matrix.Identity(4)
    for obj in unseen:                          # shapes for the controls of a rig, for example
        obj.hide_set(True)
    scene.frame_end = max(scene.frame_end, last)
    return rig


def _unseen(scene):
    """What a scene that is not open has hidden."""
    layer, hidden = scene.view_layers[0], set()

    def look(branch, off):
        off = off or branch.exclude or branch.hide_viewport or branch.collection.hide_viewport
        if off:
            hidden.update(branch.collection.objects)
        for child in branch.children:
            look(child, off)
    look(layer.layer_collection, False)
    return [obj for obj in scene.objects if obj in hidden or obj.hide_get(view_layer=layer)]


def _animated(objects):
    for obj in objects:
        yield obj
        if obj.data is not None:
            yield obj.data
            if getattr(obj.data, "shape_keys", None):
                yield obj.data.shape_keys


def _stretch(action, first, factor):
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for key in curve.keyframe_points:
                        for part in (key.handle_left, key.co, key.handle_right):
                            part.x = first + (part.x - first) * factor
                    curve.update()
