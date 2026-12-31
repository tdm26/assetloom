"""Find the next close approach of a performed foot to a scene prop."""
from __future__ import annotations

import math
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree

from animation_recovery import plan_recovery


def find_contact(preview, take, request, publish, model):
    if take.scene != preview.scene.name or take.rig != preview.rig.name:
        raise ValueError("The contact search requires the take's original Blender scene and character.")
    obstacle = preview.layer.objects.get(request["obstacle"])
    if obstacle is None or not preview.is_prop(obstacle):
        raise ValueError("The obstacle is not a visible scene mesh.")
    ground = None
    if ground_name := request.get("ground"):
        ground = preview.layer.objects.get(ground_name)
        if ground is None or ground == obstacle or not preview.is_prop(ground):
            raise ValueError("Choose a visible walking surface separate from the obstacle.")
    feet = [(role, bone) for role, bone in preview.roles.items() if role.startswith(("foot_", "toe_"))]
    if not feet:
        raise ValueError("The selected rig has no mapped feet.")
    start = max(0.0, float(request["start"]))
    finish = take.duration
    if start > finish:
        return None
    steps = math.ceil((finish - start) * take.fps)
    report_every = max(1, round(take.fps))
    scene = preview.scene
    original = scene.frame_current + scene.frame_subframe
    previous = {}
    threshold = preview.height * 0.028
    static = not obstacle.modifiers and not obstacle.data.shape_keys
    cancel_file = Path(request["cancel"])
    tree = None
    try:
        for i in range(steps + 1):
            if cancel_file.exists():
                raise ValueError("Contact search cancelled.")
            if i % report_every == 0:
                publish("progress", {"message": f"Checking feet against {obstacle.name} · {i} / {steps}"},
                        serial=request["serial"])
            seconds = min(finish, start + i / take.fps)
            frame, edits = take.sample(seconds)
            preview.evaluate(frame, edits, take.clip_plan(seconds), take.playback_time(seconds))
            depsgraph = bpy.context.evaluated_depsgraph_get()
            if not static or tree is None:
                tree = BVHTree.FromObject(obstacle, depsgraph)
            transform = obstacle.evaluated_get(depsgraph).matrix_world
            inverse = transform.inverted_safe()
            evaluated = preview.rig.evaluated_get(depsgraph)
            rig_world = evaluated.matrix_world
            closest = None
            for role, source in feet:
                bone = preview.physical_bone(evaluated, role, source)
                for point_id, point in enumerate((bone.head, bone.tail)):
                    world = rig_world @ point
                    hit, _, _, _ = tree.find_nearest(inverse @ world)
                    if hit is None:
                        continue
                    distance = (transform @ hit - world).length
                    key = role, point_id
                    past_distance, past_point, past_time = previous.get(key, (math.inf, world, seconds))
                    previous[key] = distance, world, seconds
                    if distance <= threshold < past_distance and (closest is None or distance < closest[0]):
                        speed = (world - past_point).length / max(1e-6, seconds - past_time)
                        closest = distance, role, speed
            if closest is not None:
                distance, role, speed = closest
                moving = speed > threshold / 0.16
                if ground and not moving:
                    continue
                side = role[-1]
                result = {"time": seconds, "frame": frame, "side": "left" if side == "l" else "right",
                          "distance": distance, "prop": obstacle.name, "moving": moving}
                if ground:
                    publish("progress", {"message": f"Checking a braced pause on {ground.name}…"}, serial=request["serial"])
                    stumble = model.Cue("stumble", seconds, model.STUMBLE_DURATION, "Stumble & catch", contact_side=side)
                    take.cues.append(stumble)
                    try:
                        result["recovery"] = plan_recovery(preview, take, seconds, ground, obstacle, cancel_file.exists, model)
                    finally:
                        take.cues.pop()
                return result
        return None
    finally:
        preview.evaluate(original, {})
