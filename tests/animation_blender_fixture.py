"""Build a small weighted rig with a slotted Action and a scene obstacle."""
import sys
from math import pi

import bpy
from mathutils import Vector


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
options = sys.argv[sys.argv.index("--") + 1:]
recovery = "RECOVERY" in options
scene.render.fps = 24
scene.frame_start, scene.frame_end = 1, 57 if recovery else 33
armature = bpy.data.armatures.new("Performance Fixture")
actor = bpy.data.objects.new("Actor", armature)
scene.collection.objects.link(actor)
bpy.context.view_layer.objects.active = actor
actor.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")


def limb(name, root, tip, parent=None):
    bone = armature.edit_bones.new(name)
    bone.head = root
    bone.tail = tip
    if parent:
        bone.parent = armature.edit_bones[parent]


limb("root", (0, 0, 0), (0, 0, 0.2))
limb("hips", (0, 0, 0.85), (0, 0, 1.04), "root")
limb("spine", (0, 0, 1.04), (0, 0, 1.25), "hips")
limb("chest", (0, 0, 1.25), (0, 0, 1.5), "spine")
limb("head", (0, 0, 1.5), (0, 0, 1.78), "chest")
for direction, side in ((1, "l"), (-1, "r")):
    limb(f"upper_arm.{side}", (0.18 * direction, 0, 1.43), (0.43 * direction, 0, 1.38), "chest")
    limb(f"forearm.{side}", (0.43 * direction, 0, 1.38), (0.61 * direction, -0.10, 1.35), f"upper_arm.{side}")
    limb(f"hand.{side}", (0.61 * direction, -0.10, 1.35), (0.68 * direction, -0.13, 1.32), f"forearm.{side}")
    limb(f"thigh.{side}", (0.16 * direction, 0, 0.85), (0.16 * direction, -0.12, 0.50), "hips")
    limb(f"shin.{side}", (0.16 * direction, -0.12, 0.50), (0.16 * direction, -0.02, 0.17), f"thigh.{side}")
    limb(f"foot.{side}", (0.16 * direction, -0.02, 0.17), (0.16 * direction, -0.18, 0.14), f"shin.{side}")
bpy.ops.object.mode_set(mode="OBJECT")

vertices, triangles, groups = [], [], {}
for bone in armature.bones:
    first = len(vertices)
    width = Vector((0.05, 0, 0)) if abs((bone.tail_local - bone.head_local).x) < 0.03 else Vector((0, 0, 0.05))
    depth = Vector((0, 0.06, 0))
    for point in (bone.head_local, bone.tail_local):
        vertices.extend(point + width * sx + depth * sy for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)))
    for i in range(4):
        a, b = first + i, first + (i + 1) % 4
        triangles.extend([(a, b, a + 4), (b, b + 4, a + 4)])
    groups[bone.name] = list(range(first, first + 8))
model = bpy.data.meshes.new("Weighted Actor")
model.from_pydata(vertices, [], triangles)
skin = bpy.data.objects.new("Weighted Actor", model)
scene.collection.objects.link(skin)
skin.parent = actor
modifier = skin.modifiers.new("Source armature", "ARMATURE")
modifier.object = actor
for name, indices in groups.items():
    skin.vertex_groups.new(name=name).add(indices, 1.0, "REPLACE")

bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=0.05, location=(0, -0.18, 0.13))
bpy.context.object.name = "Pebble"
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.06 if recovery else -0.08))
bpy.context.object.name = "Walkway"
bpy.context.object.scale = (6, 2, 0.12)
if recovery:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, -0.8))
    bpy.context.object.name = "Lower floor"
    bpy.context.object.scale = (6, 2, 0.12)
bpy.context.view_layer.objects.active = actor
scene["ai_motion_studio"] = {"character_name": "Actor", "animation_character_name": "Actor", "morph_character_name": "Actor"}
for frame, x in ((1, -1.0), (scene.frame_end, 2.5 if recovery else 1.0)):
    actor.location.x = x
    actor.keyframe_insert(data_path="location", frame=frame, index=0)
for frame, angle in ((1, 0.0), (17, 0.16), (33, 0.0)):
    chest = actor.pose.bones["chest"]
    chest.rotation_mode = "XYZ"
    chest.rotation_euler.x = angle
    chest.keyframe_insert(data_path="rotation_euler", index=0, frame=frame)
actor.animation_data.action.name = "Fixture Source Action"
source = actor.animation_data.action
source.use_fake_user = True
continuation = source.copy()
continuation.name = "Fixture Continuation"
continuation.use_fake_user = True
curves = continuation.layers[0].strips[0].channelbag(continuation.slots[0]).fcurves
location = curves.find("location", index=0)
for point in location.keyframe_points:
    point.co.y += 10
    point.handle_left.y += 10
    point.handle_right.y += 10
location.update()
chest_turn = curves.find('pose.bones["chest"].rotation_euler', index=0)
for point in chest_turn.keyframe_points:
    point.co.y += 0.4
chest_turn.update()
if "REACTION" in options:
    actor.rotation_mode = "XYZ"
    actor.rotation_euler.z = pi / 2
    reaction = source.copy()
    reaction.name = "Fixture Reaction"
    reaction.use_fake_user = True
    channels = reaction.layers[0].strips[0].channelbag(reaction.slots[0]).fcurves
    x = channels.find("location", index=0)
    x.keyframe_points.clear()
    z = channels.new("location", index=2)
    yaw = channels.new("rotation_euler", index=2)
    for frame, move, lift, angle in ((1, 4.0, 0.0, 0.0), (17, 4.2, 0.25, 0.3), (33, 4.4, 0.10, 0.5)):
        x.keyframe_points.insert(frame, move)
        z.keyframe_points.insert(frame, lift)
        yaw.keyframe_points.insert(frame, angle)
    for point in channels.find('pose.bones["chest"].rotation_euler', index=0).keyframe_points:
        point.co.y += 0.4
if "NLA" in options:
    animation = actor.animation_data
    source_slot = animation.action_slot
    animation.action = None
    track = animation.nla_tracks.new()
    track.name = "Fixture Original NLA"
    strip = track.strips.new("Original motion", 1, source)
    strip.action_slot = source_slot
if "LARGE" in options:
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=680, y_subdivisions=680, size=8.0)
    bpy.context.object.name = "Detailed walkway"
    # It moves (a modifier), so it has to share the room of what is read again every frame. What stands still has
    # room of its own, for a whole street of DAZ.
    bpy.context.object.modifiers.new("Sway", "DISPLACE").strength = 0.0
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
