"""Write the performed character as a new Action in an independent .blend copy."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
import json
import math
import os
import shutil
import sys
from pathlib import Path
import tempfile

import bpy
import numpy as np

import animation_together as together
from animation_doll_rig import Performance, missing, rock_mesh, rocks
from animation_clips import ROTATION_PROPERTY, action_curves, restore_transform, transform_state


_SAMPLE_RAM = 128 * 1024 * 1024


@contextmanager
def _sample_buffer(rows, columns, folder):
    """Use scratch space beside the output for long performances and rigs with many channels."""
    shape = (rows, columns)
    size = rows * columns * np.dtype(np.float32).itemsize
    if size <= _SAMPLE_RAM:
        yield np.empty(shape, np.float32)
        return
    if shutil.disk_usage(folder).free < size:
        raise ValueError(f"Blender needs {math.ceil(size / 1024**2):,} MiB of temporary space beside the export.")
    with tempfile.TemporaryFile(dir=folder) as scratch:
        samples = np.memmap(scratch, mode="w+", dtype=np.float32, shape=shape)
        yield samples


def _strips(strips):
    for strip in strips:
        if strip.action is not None:
            yield strip.action, getattr(strip, "action_slot", None)
        yield from _strips(strip.strips)


def _channels(preview, clips, extra_controls):
    """Keep animated rig properties such as FK/IK decisions with the pose."""
    rig = preview.rig
    paths = {}
    ad = rig.animation_data
    if ad:
        sources = [(ad.action, getattr(ad, "action_slot", None))]
        for track in ad.nla_tracks:
            if not track.mute:
                sources.extend(_strips(track.strips))
        for action, slot in sources:
            for curve in action_curves(action, slot):
                paths.setdefault(curve.data_path, set()).add(curve.array_index)
    for clip in clips:
        for path, channel in clip.channels.items():
            indices = range(len(getattr(channel.owner, channel.prop))) if channel.prop.startswith("rotation_") else channel.curves
            paths.setdefault(path, set()).update(indices)
    # Include the controls we can move even if the source held them still.
    controls = {bone.name for bone in preview.roles.values()}
    controls.update(extra_controls)
    controls.update(bone.name for _, bone in preview.ik_controls.values())
    if preview.root:
        controls.add(preview.root.name)
    for owner in (rig, *(rig.pose.bones[name] for name in sorted(controls))):
        rotation = ROTATION_PROPERTY.get(owner.rotation_mode, "rotation_euler")
        for prop in ("location", rotation, "scale"):
            path = owner.path_from_id(prop)
            paths.setdefault(path, set()).update(range(len(getattr(owner, prop))))
    driven = {(curve.data_path, curve.array_index) for curve in ad.drivers} if ad else set()
    for path, indices in sorted(paths.items()):
        try:
            value = rig.path_resolve(path)
        except (ValueError, KeyError):
            continue
        scalar = isinstance(value, (float, int))
        if not scalar and not hasattr(value, "__len__"):
            continue
        for index in sorted(indices):
            if (path, index) not in driven and (scalar or index < len(value)):
                yield path, index, scalar, isinstance(value if scalar else value[index], (bool, int))


def _new_action(rig, label):
    action = bpy.data.actions.new(label)
    slot = action.slots.new(id_type="OBJECT", name=rig.name)
    strip = action.layers.new("Performance").strips.new(type="KEYFRAME")
    return action, slot, strip.channelbag(slot, ensure=True).fcurves


def _continuous_rotations(samples, channels):
    quaternions = {}
    for column, (path, index, _scalar, _discrete) in enumerate(channels):
        if path.endswith("rotation_quaternion"):
            quaternions.setdefault(path, {})[index] = column
        elif path.endswith("rotation_euler"):
            samples[:, column] = np.unwrap(samples[:, column])
    for components in quaternions.values():
        if len(components) != 4:
            continue
        columns = [components[index] for index in range(4)]
        values = samples[:, columns]
        reverse = np.sum(values[1:] * values[:-1], axis=1) < 0
        signs = np.concatenate(([1], np.cumprod(np.where(reverse, -1, 1))))
        samples[:, columns] = values * signs[:, None]


def _fill(action_curves, frames, samples, channels, cancelled):
    coordinates = np.empty((len(frames), 2), np.float32)
    coordinates[:, 0] = frames
    for column, (path, index, _scalar, discrete) in enumerate(channels):
        if cancelled():
            raise ValueError("Blender export cancelled.")
        values = samples[:, column]
        if not np.isfinite(values).all():
            raise ValueError(f"The Blender rig produced a non-finite value for {path}.")
        curve = action_curves.new(path, index=index)
        if np.max(values) - np.min(values) <= 1e-8:
            curve.keyframe_points.insert(float(frames[0]), float(values[0]))
        else:
            coordinates[:, 1] = values
            points = curve.keyframe_points
            points.add(len(frames))
            points.foreach_set("co", coordinates.ravel())
            interpolation = "CONSTANT" if discrete else "LINEAR"
            for point in points:
                point.interpolation = interpolation
            curve.update()


def _write_new(destination, cancelled):
    # Publish atomically and refuse to overwrite even if another application
    # created the output while Blender was baking.
    with tempfile.TemporaryDirectory(prefix=".assetloom-animation-", dir=destination.parent) as folder:
        # Blender's relative paths need to be relative to the final location.
        # Saving one directory deeper would change them on publish.
        staged = destination.with_name(f"{Path(folder).name}.blend")
        try:
            bpy.ops.wm.save_as_mainfile(filepath=str(staged), copy=True, relative_remap=True)
            if cancelled():
                raise ValueError("Blender export cancelled.")
            if os.name == "nt":
                os.rename(staged, destination)
            else:
                os.link(staged, destination)
        finally:
            staged.unlink(missing_ok=True)


@contextmanager
def _performance_binding(preview, action, slot, first, last, fps, program):
    rig, scene = preview.rig, preview.scene
    had_animation = rig.animation_data is not None
    ad = rig.animation_data_create()
    source, source_slot = ad.action, getattr(ad, "action_slot", None)
    if ad.use_tweak_mode:
        raise ValueError("Exit NLA tweak mode in Blender and save the scene before exporting the take.")
    use_nla = ad.use_nla
    influence, blend, extrapolation = ad.action_influence, ad.action_blend_type, ad.action_extrapolation
    frame_range = (scene.frame_start, scene.frame_end, scene.use_preview_range)
    source_rate = (scene.render.fps, scene.render.fps_base)
    pose = [(bone, transform_state(bone)) for bone in rig.pose.bones]
    transform = transform_state(rig)
    output_name = "assetloom_performance_take"
    had_metadata = output_name in scene
    metadata = scene.get(output_name)
    fake_user = source.use_fake_user if source else None
    try:
        if source:
            source.use_fake_user = True
        ad.use_nla = False
        ad.action = action
        if slot:
            ad.action_slot = slot
        ad.action_blend_type = "REPLACE"
        ad.action_influence = 1.0
        ad.action_extrapolation = "HOLD"
        scene.use_preview_range = False
        scene.frame_start, scene.frame_end = first, last
        if abs(scene.render.fps / scene.render.fps_base - fps) > 1e-6:
            scene.render.fps = max(1, round(fps))
            scene.render.fps_base = scene.render.fps / fps
        scene[output_name] = program
        scene.frame_set(first)
        yield
    finally:
        if had_animation:
            ad.action = source
            if source_slot is not None:
                ad.action_slot = source_slot
            ad.action_extrapolation, ad.action_influence, ad.action_blend_type = extrapolation, influence, blend
            ad.use_nla = use_nla
        else:
            rig.animation_data_clear()
        restore_transform(rig, transform)
        for bone, original in pose:
            restore_transform(bone, original)
        if source:
            source.use_fake_user = fake_user
        scene.frame_start, scene.frame_end, scene.use_preview_range = frame_range
        scene.render.fps, scene.render.fps_base = source_rate
        if had_metadata:
            scene[output_name] = metadata
        elif output_name in scene:
            del scene[output_name]


@contextmanager
def _rocks(preview, take, live=None, first=0, count=0):
    """The rocks of the take are real objects in the saved copy."""
    made = []
    try:
        for cue in rocks(take):
            if cue.live.get("thing"):           # a thing of the scene is carried in place of a rock: see animation_things
                continue
            mesh = rock_mesh(cue.live["size"], cue.id, cue.live.get("slick"))
            obj = bpy.data.objects.new(mesh.name, mesh)
            obj.location = cue.live["place"]
            preview.scene.collection.objects.link(obj)
            hit = live.doll.met.get(cue.id) if live else None
            taken = live.times.get(cue.id) if live and cue.live.get("carry") else None
            if taken is not None:               # it is carried, handed on, thrown: wherever that takes it
                for index in range(max(0, int(taken * take.fps)), count + 1):
                    obj.location = [a + float(b) for a, b in zip(cue.live["place"], live.rolled(cue, index / take.fps))]
                    obj.keyframe_insert("location", frame=first + index)
            elif hit is not None and not cue.live.get("slick"):       # it rolls away
                begin = max(0, int(hit * take.fps))
                for index in range(begin, min(count, begin + int(2.0 * take.fps)) + 1):
                    obj.location = [a + float(b) for a, b in zip(cue.live["place"], live.rolled(cue, index / take.fps))]
                    obj.keyframe_insert("location", frame=first + index)
            made.append((obj, mesh))
        yield
    finally:
        for obj, mesh in made:
            action = obj.animation_data.action if obj.animation_data else None
            bpy.data.objects.remove(obj)
            if action is not None:
                bpy.data.actions.remove(action)
            bpy.data.meshes.remove(mesh)


def _ready(preview, take, cancelled, say, company=False):
    """The doll for this take, or None if the take only needs the source motion. `company`: somebody else in the scene
    does something that can get to this one, like a thing that is thrown at it."""
    if preview.rig.library or not preview.rig.is_editable:
        raise ValueError("Export requires an editable character rig in the source Blender file.")
    if take.is_live or ((take.place or company) and not missing(preview)):
        live = Performance(preview)
        live.use(take, sys.modules[type(take).__module__], say, cancelled)
        return live
    preview.stand(take.place)
    return None


def _perform(preview, take, live, first, folder, label, cancelled, say):
    """What the character does in this take, as a new Action. (preview, take, live, action, slot, last frame, released)"""
    length = live.duration if live else take.duration
    steps = math.ceil(length * take.fps - 1e-8)
    last = first + steps
    frame_range = preview.scene.bl_rna.properties["frame_end"]
    if steps < 0 or first < frame_range.hard_min or last > frame_range.hard_max:
        raise ValueError(f"Frames {first:,} to {last:,} exceed Blender's scene range "
                         f"({frame_range.hard_min:,} to {frame_range.hard_max:,}).")
    extra = []
    for cue in take.cues:
        if cue.enabled and cue.clip:
            clip = preview.clips.sources.get((cue.clip.action, cue.clip.slot))
            if clip is None:
                raise ValueError(f"The saved clip {cue.clip.action} is missing from this Blender scene.")
            extra.append(clip)
    extra_controls = {cue.role[5:] for cue in take.cues if cue.enabled and cue.role.startswith("bone:")}
    posed = take.pose.get("base", {}) | {dial: 1.0 for key in take.pose.get("keys", ()) for dial in key["values"]}
    extra_controls |= preview.dial_bones(posed)
    if live:
        extra_controls |= live.controls()
    if any(preview.rig.pose.bones.get(name) is None for name in extra_controls):
        raise ValueError("A recorded rig control is missing from this Blender scene.")
    channels = tuple(_channels(preview, extra, extra_controls))
    frames = range(first, last + 1)
    with _sample_buffer(steps + 1, len(channels), folder) as samples:
        released = _sample_motion(preview, take, live, frames, channels, samples, cancelled, say, length)
        preview.restore()
        say("Writing the new Blender Action and performance copy…")
        action, slot, action_curves = _new_action(preview.rig, label)
        try:
            _continuous_rotations(samples, channels)
            _fill(action_curves, frames, samples, channels, cancelled)
        except Exception:
            bpy.data.actions.remove(action)
            raise
    del samples
    action.use_frame_range = True
    action.frame_start, action.frame_end = first, last
    return preview, take, live, action, slot, last, released


def export_take(preview, take, source, request, publish):
    destination = Path(request["path"]).resolve()
    if destination == Path(source).resolve() or destination.exists() or destination.suffix.lower() != ".blend":
        raise ValueError("Choose an unused .blend filename for the Blender performance copy.")
    if take.scene != preview.scene.name or take.rig != preview.rig.name:
        raise ValueError("The performance take does not match the current scene and rig.")
    serial = request["serial"]
    cancel_path = request.get("cancel")

    def cancelled():
        return bool(cancel_path and Path(cancel_path).exists())

    def say(text):
        publish("progress", {"message": text}, serial=serial)

    scene = preview.scene
    original = scene.frame_current + scene.frame_subframe
    first = math.ceil(take.first)
    done, cast = [], []
    try:
        preview.configure_preview(False)
        if getattr(preview, "doors", None) is not None:
            preview.doors.tell([take, *take.others])
        for part in (take, *take.others):       # everybody starts at the first frame of the one in front
            name = f"{destination.stem} | AssetLoom Performance"
            actor = preview
            if part is not take:
                rig = scene.objects.get(part.rig)
                if rig is None:
                    raise ValueError(f"The character {part.rig} is missing from the Blender scene.")
                actor, name = preview.cast.member(rig).preview, f"{name} · {part.rig}"
            company = any(one.is_live for one in (take, *take.others) if one is not part)
            cast.append((actor, part, _ready(actor, part, cancelled, say, company), name))
        acting = {part.rig: live for _, part, live, _ in cast if live}
        together.settle(acting)
        doors = getattr(preview, "doors", None)
        if doors is not None:
            doors.players = list(acting.values())
        for live in acting.values():
            live.finish()
        for actor, part, live, name in cast:
            done.append(_perform(actor, part, live, first, destination.parent, name, cancelled, say))
        last = max(one[5] for one in done)
        with ExitStack() as all_bound:
            for actor, part, live, action, slot, end, _ in done:
                all_bound.enter_context(_performance_binding(actor, action, slot, first, last, take.fps,
                                                             json.dumps(request["take"], ensure_ascii=True)))
                all_bound.enter_context(_rocks(actor, part, live, first, end - first))
            things = getattr(preview, "things", None)
            if things is not None:
                all_bound.callback(things.keyed(list(acting.values()), first, last, take.fps))
                import animation_hold as _carry
                _carry.carried_keyed(scene, [(actor, live) for actor, _, live, _ in cast], first, last, take.fps,
                                     turning=set(things._turns))
            if doors is not None:
                all_bound.callback(doors.keyed(first, last, take.fps))
            import animation_props
            all_bound.callback(animation_props.keyed(scene, list(acting.values()), first, last, take.fps))
            import animation_hold
            all_bound.callback(animation_hold.keyed(scene, [(actor, part.holds) for actor, part, _, _ in cast], first, last))
            wardrobe = getattr(preview, "wardrobe", None)
            if wardrobe is not None and wardrobe.pieces:
                all_bound.callback(wardrobe.keyed(list(acting.values()), first, last, take.fps))
            _write_new(destination, cancelled)
    finally:
        for one in done:
            if one[3].users == 0:
                bpy.data.actions.remove(one[3])
        preview.configure_preview(True)
        preview.evaluate(original, {})
    return sum(one[6] for one in done)


def _sample_motion(preview, take, live, frames, channels, samples, cancelled, say, length):
    released = 0
    steps = len(frames) - 1
    import animation_hold as _hold
    with live.light() if live else nullcontext():
        for index in range(steps + 1):
            if cancelled():
                raise ValueError("Blender export cancelled.")
            if index % max(1, (steps + 1) // 100) == 0:
                say(f"Baking {preview.rig.name} · {index + 1:,} / {steps + 1:,} frames")
            seconds = min(length, index / take.fps)
            preview.stays = _hold.stays(take.holds, seconds)
            if live:
                live.evaluate(seconds)
                controls = {}
            else:
                frame, controls = take.sample(seconds)
                preview.evaluate(frame, controls, take.clip_plan(seconds), take.playback_time(seconds))
                preview.dials(take.dials_at(seconds))
            if any("other" in hold for hold in take.holds.values()):        # a second hand on a held thing goes with it
                import animation_hold
                animation_hold.follow(preview, take.holds)
            if controls.get("recovery", {}).get("weight", 0.0) >= 1.0 - 1e-6 and preview.recovery_status != "applied":
                released += 1
            rig = preview.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            previous = ""
            for column, (path, component, scalar, _discrete) in enumerate(channels):
                if path != previous:
                    value = rig.path_resolve(path)
                    previous = path
                samples[index, column] = float(value if scalar else value[component])
    return released
