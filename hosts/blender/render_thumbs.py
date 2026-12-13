"""Render AssetLoom thumbnails in background Blender.

Run by the AssetLoom app:
    blender -b --factory-startup --python render_thumbs.py -- jobs.json

jobs.json is a list of {"asset": {...same as a bridge job...}, "out": "x.png", "size": 256}.
Models are framed with a three-quarter studio camera; materials go on a sphere;
HDRIs light a chrome and a white ball. Uses EEVEE when available, else Cycles.
"""
import json
import math
import os
import sys
import traceback

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import assetloom_bridge as AB  # noqa: E402  (shares the importers and material builder)


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    try:
        scene.view_settings.view_transform = "AgX"
    except TypeError:
        scene.view_settings.view_transform = "Filmic"
    return scene


def set_engine(scene, engine="auto", samples=24):
    order = {"cycles": ["CYCLES"], "eevee": ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"],
             "auto": ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"]}[engine]
    for e in order:
        try:
            scene.render.engine = e
            break
        except TypeError:
            continue
    if scene.render.engine == "CYCLES":
        scene.cycles.samples = samples
        scene.cycles.use_denoising = True
        scene.cycles.device = "CPU"
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            for t in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
                try:
                    prefs.compute_device_type = t
                    prefs.get_devices()
                    if any(d.type != "CPU" for d in prefs.devices):
                        for d in prefs.devices:
                            d.use = True
                        scene.cycles.device = "GPU"
                        break
                except TypeError:
                    continue
        except Exception:
            pass
    else:
        try:
            scene.eevee.taa_render_samples = samples
        except AttributeError:
            pass


def studio_world(scene, strength=0.6):
    world = bpy.data.worlds.new("Studio")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.5, 0.5, 0.52, 1)
    bg.inputs["Strength"].default_value = strength


def add_light(name, kind, loc, energy, size=2.0):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    if kind == "AREA":
        data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    direction = -Vector(loc)
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def studio_lights(radius):
    r = max(radius, 0.01)
    add_light("Key", "AREA", (3 * r, -3 * r, 4 * r), 900 * r * r, 3 * r)
    add_light("Fill", "AREA", (-4 * r, -2 * r, 2 * r), 300 * r * r, 4 * r)
    add_light("Rim", "AREA", (0, 4 * r, 3 * r), 500 * r * r, 2 * r)


def mesh_bounds(objs):
    pts = []
    for o in objs:
        if o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
            pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
    if not pts:
        return Vector((0, 0, 0)), 1.0
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 1e-4)
    return center, radius


def frame_camera(center, radius, direction=(1.0, -1.25, 0.75), lens=50):
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.lens = lens
    cam = bpy.data.objects.new("Cam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    fov = 2 * math.atan(cam_data.sensor_width / (2 * lens))
    dist = radius / math.sin(fov / 2) * 0.92   # bounding-sphere fit, slightly tight
    d = Vector(direction).normalized()
    cam.location = center + d * dist
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_start = dist / 1000
    cam_data.clip_end = dist * 10
    return cam


def render_material(asset):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=1)
    obj = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    mat = AB.build_material(asset["name"], asset.get("maps", {}), displacement=False)
    obj.data.materials.append(mat)
    studio_world(bpy.context.scene)
    studio_lights(1.0)
    frame_camera(Vector((0, 0, 0)), 1.0, direction=(0, -1, 0.25))


def render_model(asset):
    path = AB._pick_model_file(asset)
    new = AB.import_file(path)
    meshes = [o for o in new if o.type == "MESH"]
    if asset.get("maps") and meshes:
        mat = None
        for o in meshes:
            if any(AB._material_has_images(s.material) for s in o.material_slots):
                continue
            mat = mat or AB.build_material(asset["name"], asset["maps"], displacement=False)
            if o.data.materials:
                for i in range(len(o.data.materials)):
                    o.data.materials[i] = mat
            else:
                o.data.materials.append(mat)
    bpy.context.view_layer.update()
    center, radius = mesh_bounds(new or bpy.context.scene.objects)
    studio_world(bpy.context.scene)
    studio_lights(radius)
    frame_camera(center, radius)


def render_hdri(asset):
    AB.import_hdri({"asset": asset}, bpy.context)
    bpy.context.scene.render.film_transparent = False
    for x, metal in ((-1.1, 1.0), (1.1, 0.0)):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=1, location=(x, 0, 0))
        bpy.ops.object.shade_smooth()
        m = bpy.data.materials.new("ball")
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = 0.05 if metal else 0.5
        b.inputs["Base Color"].default_value = (0.9, 0.9, 0.9, 1)
        bpy.context.active_object.data.materials.append(m)
    frame_camera(Vector((0, 0, 0)), 2.2, direction=(0, -1, 0.1), lens=35)


RENDERERS = {"material": render_material, "model": render_model, "hdri": render_hdri}


def render_jobs(jobs, engine="auto"):
    results = []
    for job in jobs:
        a = job["asset"]
        try:
            fn = RENDERERS.get(a["type"])
            if fn is None:
                raise RuntimeError("can't render %s" % a["type"])
            scene = reset_scene()
            set_engine(scene, engine, job.get("samples", 24))
            size = int(job.get("size", 256))
            scene.render.resolution_x = scene.render.resolution_y = size
            scene.render.resolution_percentage = 100
            fn(a)
            scene.render.filepath = job["out"]
            os.makedirs(os.path.dirname(job["out"]), exist_ok=True)
            try:
                bpy.ops.render.render(write_still=True)
            except RuntimeError:
                if scene.render.engine != "CYCLES":   # no GPU context: fall back
                    set_engine(scene, "cycles", 16)
                    bpy.ops.render.render(write_still=True)
                else:
                    raise
            results.append({"id": a.get("id"), "ok": True, "out": job["out"]})
            print("ASSETLOOM_RENDERED", job["out"], flush=True)
        except Exception as exc:
            traceback.print_exc()
            results.append({"id": a.get("id"), "ok": False, "error": str(exc)})
            print("ASSETLOOM_FAILED", a.get("id"), exc, flush=True)
    return results


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("usage: blender -b --python render_thumbs.py -- jobs.json [engine]")
        sys.exit(1)
    with open(argv[0], encoding="utf-8") as fh:
        jobs = json.load(fh)
    res = render_jobs(jobs, argv[1] if len(argv) > 1 else "auto")
    with open(argv[0] + ".result.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh)
