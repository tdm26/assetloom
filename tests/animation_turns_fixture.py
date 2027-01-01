"""Run inside Blender by test_animation_wear: a body that looks the other way doesn't spin between two frames."""
import math
import sys
from pathlib import Path

import bpy

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_turns  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
body, slow = (bpy.data.objects.new(name, None) for name in ("Body", "Slow"))
for obj in (body, slow):
    scene.collection.objects.link(obj)
for frame, angle in enumerate((178, 179, -179, -178, 179, 178), 1):
    body.rotation_euler.z = math.radians(angle)
    body.keyframe_insert("rotation_euler", frame=frame)
for frame, angle in ((1, 0), (41, 360)):
    slow.rotation_euler.z = math.radians(angle)
    slow.keyframe_insert("rotation_euler", frame=frame)
assert animation_turns.steady() == 1
for half in range(2, 13):
    scene.frame_set(half // 2, subframe=half % 2 / 2)
    assert math.cos(body.rotation_euler.z) < -0.99, (half / 2, body.rotation_euler.z)
scene.frame_set(21)
assert abs(slow.rotation_euler.z - math.pi) < 0.1, "a slow turn stays"
assert animation_turns.steady() == 0
print("TURNS OK")
