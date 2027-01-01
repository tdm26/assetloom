"""Put an animation of the DAZ library on its plain character and save that as a Blender scene, for AssetLoom's Animation tab."""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import sys
import traceback

import bpy

_PREFIX = "ASSETLOOM_ANIMATION "


def say(kind, message="", **extra):
    print(_PREFIX + json.dumps({"kind": kind, "message": message, **extra}), flush=True)


def _transfer():
    file = Path(__file__).resolve().parent / "assetloom_bridge" / "daztransfer.py"
    spec = importlib.util.spec_from_file_location("assetloom_daztransfer", file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _save(path):
    """Under its own name only when it is complete."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = f"{path[:-6]}.{os.getpid()}.part.blend"
    bpy.context.preferences.filepaths.save_version = 0
    try:
        bpy.ops.wm.save_as_mainfile(filepath=part, compress=True, copy=True)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)


def _open(daz, job, path):
    if not os.path.isfile(path):
        return False
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=True)
    os.utime(path)                      # used now: others are cleared away first
    daz.set_content_dirs(job["dirs"])
    return True


def _dress(daz, job):
    """Put the clothes and hair on. What doesn't fit is left out. Returns the names of that."""
    left, dialled = [], []
    for number, path in enumerate(job["wears"], 1):
        name = os.path.splitext(os.path.basename(path))[0]
        say("progress", f"Putting on {name} ({number} of {len(job['wears'])})…")
        before = set(bpy.data.objects)
        try:
            done = daz.apply_mod({"kind": "wearable", "path": path, "dirs": job["dirs"]}, bpy.context, daz.find_rig(bpy.context))
        except Exception as exc:        # one odd file must not cost the whole scene
            traceback.print_exc()
            done = {"ok": False, "message": str(exc)}
        if not done["ok"]:
            print(name, done["message"])
            left.append(name)
            for ob in [o for o in bpy.data.objects if o not in before]:
                bpy.data.objects.remove(ob)
            continue
        new = [o for o in bpy.data.objects if o not in before]
        _zippers(daz, new)
        _types(daz, new)
        for ob in new:
            ob["assetloom_worn"] = name
        for one in ((done.get("detail") or {}).get("dialled") or []):
            dialled.append(one)
    job["note"] = _fit(daz, daz.find_rig(bpy.context), {"detail": {"dialled": dialled}})
    return left


def _zippers(daz, objects):
    """Says which points of the clothes are a zipper: surfaces that look the same are made one on the way in, and then its
    name is gone, or the whole dress is called "ZipPull". In a group of points, see `zipper` in animation_coat."""
    for obj in objects:
        if obj.type != "MESH":
            continue
        try:
            shapes = (daz._read_url(daz._daz_file(obj)) or {}).get("geometry_library") or ()
            shape = next((one for one in shapes if one["vertices"]["count"] == len(obj.data.vertices)), None)
            names = {number for number, name in enumerate(shape["polygon_material_groups"]["values"]) if re.search("zip", name, re.I)} if shape else ()
            points = {point for face in shape["polylist"]["values"] if face[1] in names for point in face[2:]} if names else ()
            if points:
                obj.vertex_groups.new(name="AssetLoom zipper").add(sorted(points), 1.0, "REPLACE")
        except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError, IndexError) as exc:
            print(f"AssetLoom: the zipper of {obj.name} can't be read: {exc!r}")


def _types(daz, objects):
    """What its maker says that a piece is ("Follower/Wardrobe/Footwear"), for clothes whose name says nothing, see animation_worn."""
    for obj in objects:
        if obj.type != "MESH":
            continue
        try:
            nodes = (daz._read_url(daz._daz_file(obj)) or {}).get("node_library") or ()
            kinds = [kind for one in nodes if (kind := (one.get("presentation") or {}).get("type"))]
            if kinds:
                obj["assetloom_type"] = str(kinds[0])
        except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError, IndexError) as exc:
            print(f"AssetLoom: the type of {obj.name} can't be read: {exc!r}")


def _go_on(job):
    """Another animation for a character of the scene that is open in AssetLoom: it is kept there as one more Action."""
    daz = _transfer()
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=True)
    daz.set_content_dirs(job["dirs"])
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    rig = scene.objects.get(job["rig"])
    if rig is None or rig.type != "ARMATURE":
        raise RuntimeError(f"{job['rig']} is not in the scene any more.")
    say("progress", f"Reading {job['action']} for {rig.name}…")
    data = rig.animation_data or rig.animation_data_create()
    before = data.action, data.action_slot if data.action else None
    frames = scene.frame_start, scene.frame_end, scene.frame_current
    kept = {key: rig[key] for key in rig.keys() if key.startswith("assetloom")}
    known = set(bpy.data.actions)
    data.action = None
    for other in bpy.context.view_layer.objects:
        other.select_set(other == rig)
    bpy.context.view_layer.objects.active = rig
    done = daz.apply_mod({"kind": "animation", "path": job["animation"], "dirs": job["dirs"]}, bpy.context, rig)
    new = data.action if data.action not in known else None
    if not done["ok"] or new is None:
        raise RuntimeError(done["message"] if not done["ok"] else "This animation does not move this character.")
    new.name = job["action"]
    new.use_fake_user = True
    data.action = before[0]
    if before[0] is not None and before[1] is not None:
        data.action_slot = before[1]
    for key, value in kept.items():
        rig[key] = value
    scene.frame_start, scene.frame_end = frames[:2]
    scene.frame_set(frames[2])
    job["scene"] = job["together"]
    _save(job["scene"])
    return new.name


def _fit(daz, rig, done=None):
    """The fit is checked each time something is put on, and repaired where it can be. Returns what to tell."""
    told = []
    dialled = ((done or {}).get("detail") or {}).get("dialled") or []
    if dialled:
        told.append("Set as the outfit was saved: " + ", ".join(sorted({f"{name} {value:g}" for _mesh, name, value in dialled})))
    try:
        if str(Path(__file__).resolve().parent) not in sys.path:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
        import animation_fit
        animation_fit.loosen(daz.PRESSED)
        told.append(animation_fit.said(animation_fit.repair(daz.main_mesh(rig), animation_fit.worn(rig))))
        # last: a skirt keeps the shape it has now when the character moves
        skirts = daz._beside("dazskirt").hang(rig, daz.main_mesh(rig), animation_fit.worn(rig))
        if skirts:
            told.append("Keeps its folds in motion: " + ", ".join(re.sub(r" Mesh(?=\.|$)", "", name) for name in skirts))
    except Exception:                   # the clothes are on: a check that fails must not take them off again
        traceback.print_exc()
    return ". ".join(filter(None, told))


def _ways(rig):
    """Tries how each piece comes off, so that the scene knows it when it is opened. Leaves nothing else behind. For this the
    character stands as it does in its animation: with the arms out, as it was loaded, a shirt does not come off well."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import animation_wear
    had = {obj: {group.name for group in obj.vertex_groups} for obj in rig.children_recursive if obj.type == "MESH"}
    for obj in had:
        if animation_wear.WAY in obj:
            del obj[animation_wear.WAY]
    try:
        animation_wear.Wardrobe(bpy.context.scene, bpy.context.view_layer).remove()
    except Exception:                   # then it is tried when the scene is opened
        traceback.print_exc()
    for obj in [obj for obj in bpy.data.objects if animation_wear.COPY in obj or "assetloom_under_layer" in obj]:
        bpy.data.objects.remove(obj)
    for obj, names in had.items():
        for group in [group for group in obj.vertex_groups if group.name not in names]:
            obj.vertex_groups.remove(group)


def _wear(job):
    """Clothes, hair or an accessory of the library for a character of the scene that is open in AssetLoom. It is put
    on while the character stands as it was loaded, and what the character does stays."""
    daz = _transfer()
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=True)
    daz.set_content_dirs(job["dirs"])
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    rig = scene.objects.get(job["onto"])
    if rig is None or rig.type != "ARMATURE":
        raise RuntimeError(f"{job['onto']} is not in the scene any more.")
    say("progress", f"Putting {job['name']} on {rig.name}…")
    data = rig.animation_data
    before = (data.action, data.action_slot if data.action else None) if data else None
    frames = scene.frame_start, scene.frame_end, scene.frame_current
    kept = {key: rig[key] for key in rig.keys() if key.startswith("assetloom")}
    if data:
        data.action = None
    for bone in rig.pose.bones:
        bone.location, bone.scale = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        bone.rotation_quaternion, bone.rotation_euler = (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    for other in bpy.context.view_layer.objects:
        other.select_set(other == rig)
    bpy.context.view_layer.objects.active = rig
    bpy.context.view_layer.update()
    known = set(bpy.data.objects)
    try:
        done = daz.apply_mod({"kind": "wearable", "path": job["wear"], "dirs": job["dirs"]}, bpy.context, rig)
    except Exception as exc:
        traceback.print_exc()
        done = {"ok": False, "message": str(exc)}
    new = [obj for obj in bpy.data.objects if obj not in known]
    if not done["ok"] or not any(obj.type == "MESH" for obj in new):
        raise RuntimeError(f"{job['name']} does not fit {rig.name}. " + (done.get("message") or ""))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import animation_colours
    animation_colours.paint(new)
    _zippers(daz, new)
    _types(daz, new)
    for obj in new:
        obj["assetloom_worn"] = job["name"]
    job["note"] = _fit(daz, rig, done)
    if before:
        data.action = before[0]
        if before[0] is not None and before[1] is not None:
            data.action_slot = before[1]
    for key, value in kept.items():
        rig[key] = value
    scene.frame_start, scene.frame_end = frames[:2]
    scene.frame_set(frames[2])
    _ways(rig)
    job["scene"] = job["together"]
    _save(job["scene"])


def _thing(job):
    """A thing of the library comes into the scene that is open in AssetLoom: under an object of its own, to move it by."""
    daz = _transfer()
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=True)
    daz.set_content_dirs(job["dirs"])
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    say("progress", f"Loading {job['name']}…")
    frames = scene.frame_start, scene.frame_end, scene.frame_current
    before = set(bpy.data.objects)
    for other in bpy.context.view_layer.objects:
        other.select_set(False)
    daz.send(job["thing"], bpy.context, job["dirs"], thing=True)
    new = [obj for obj in bpy.data.objects if obj not in before]
    loose = [obj for obj in new if obj.parent is None]
    if not any(obj.type == "MESH" for obj in new):
        raise RuntimeError("Nothing of it could be loaded.")
    if not loose:
        raise RuntimeError("It belongs on a character. Put it on with Wears in the cards.")
    taken = {obj.name for obj in bpy.data.objects}
    name, number = job["name"], 2
    while name in taken:
        name, number = f"{job['name']} {number}", number + 1
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.1
    root["assetloom_thing"] = job["name"]
    scene.collection.objects.link(root)
    if job.get("at"):
        root.location.x, root.location.y = job["at"]
    bpy.context.view_layer.update()
    for obj in loose:
        obj.parent = root           # as it was loaded, around where the thing is put
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import animation_colours
    animation_colours.paint(new)                # what its textures look like, for AssetLoom's picture
    scene.frame_start, scene.frame_end = frames[:2]
    scene.frame_set(frames[2])
    job["scene"] = job["together"]
    _save(job["scene"])


def _world(job):
    """A world that AssetLoom builds itself comes into the scene that is open in AssetLoom, around the character."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import animation_worlds
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=False)
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    say("progress", f"Building {job['name']}…")
    animation_worlds.build(job["world"], scene, job.get("height") or animation_worlds.PERSON, job.get("at") or (0.0, 0.0), job["name"])
    job["scene"] = job["together"]
    _save(job["scene"])


def _prop(job):
    """A thing that AssetLoom builds itself, an umbrella that opens, comes into the scene that is open in AssetLoom."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import animation_props
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=False)
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    say("progress", f"Building {job['name']}…")
    animation_props.build(job["prop"], scene, job.get("height") or animation_props.PERSON, job.get("at") or (0.0, 0.0), job["name"])
    job["scene"] = job["together"]
    _save(job["scene"])


def make(job):
    if job.get("world"):
        _world(job)
        return ""
    if job.get("prop"):
        _prop(job)
        return ""
    if job.get("thing"):
        _thing(job)
        return ""
    if job.get("wear"):
        _wear(job)
        return job.get("note", "")
    if job.get("rig"):
        job["action"] = _go_on(job)
        return ""
    if job.get("base") and os.path.isfile(job["scene"]):        # made before, for this tab
        _add(job)
        return ""
    daz = _transfer()
    left = []
    if not _open(daz, job, job["stand"]):
        if not _open(daz, job, job["plain"]):
            _load(daz, job)
        if job["wears"]:
            left = _dress(daz, job)
            if not left:                # else it is tried again the next time
                _save(job["stand"])
    say("progress", "Putting the animation on the character…")
    rig = daz.find_rig(bpy.context)
    done = daz.apply_mod({"kind": "animation", "path": job["animation"], "dirs": job["dirs"]}, bpy.context, rig)
    if not done["ok"]:
        raise RuntimeError(done["message"])
    if left:
        # A partial outfit can still be previewed or saved in a take, but must
        # never satisfy the next request for the complete outfit.
        job["scene"] = str(Path(job["scene"]).with_suffix(f".partial-{os.getpid()}.blend"))
    _ways(rig)
    _save(job["scene"])
    if job.get("base"):
        _add(job)
    return ". ".join(filter(None, ["Could not be put on: " + ", ".join(left) if left else "", job.get("note", "")]))


def _add(job):
    """The character that was just made comes into the scene that is open in AssetLoom. That one stays as it is on disk."""
    say("progress", "Bringing the character into the scene…")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from animation_cast import join
    single = job["scene"]
    bpy.ops.wm.open_mainfile(filepath=job["base"], load_ui=False, use_scripts=False)
    scene = bpy.data.scenes.get(job.get("base_scene", "")) or bpy.context.scene
    bpy.context.window.scene = scene
    twin = ""
    try:
        if os.path.samefile(single, job["base"]):       # the same animation twice: Blender can't read from the open file
            twin = f"{job['together']}.twin.blend"
            shutil.copyfile(single, twin)
        join(scene, twin or single, job.get("number", 1), job.get("figure", ""))
    finally:
        if twin:
            os.remove(twin)
    job["scene"] = job["together"]
    _save(job["scene"])


def _load(daz, job):
    say("progress", f"Loading {job['figure']}. This is only slow the first time…")
    bpy.ops.wm.read_homefile(use_empty=True)
    daz.set_content_dirs(job["dirs"])
    bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = 30, 1.0       # as in DAZ Studio
    # Import the figure's pose-driven corrections once, before caching or dressing it.
    daz.send(job["character"], bpy.context, job["dirs"], joints=True)
    rig = daz.find_rig(bpy.context)
    if rig is None:
        raise RuntimeError(f"{job['figure']} could not be loaded.")
    sys.path.insert(0, str(Path(__file__).parent))
    import animation_thigh
    animation_thigh.install(rig, daz.main_mesh(rig))
    try:                                                    # after the thigh: it measures what is still too much
        import animation_joints
        animation_joints.install(rig, daz.main_mesh(rig))
    except Exception:                                       # the character still loads, only as it bent before
        traceback.print_exc()
    if "design_dials" in job and (Path(__file__).parent / "animation_design.py").is_file():
        import animation_design
        animation_design.bind(Path(sys.argv[sys.argv.index("--") + 1]))
    _save(job["plain"])


if __name__ == "__main__":
    try:
        job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8"))
        note = make(job)
        say("done", note, scene=job["scene"], action=job.get("action", ""))
    except Exception as exc:
        traceback.print_exc()
        say("error", str(exc) or repr(exc))
