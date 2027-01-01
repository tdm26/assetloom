"""Run inside Blender by test_animation_fit: a shirt under a vest, with a patch that shows through and a collar."""
import math
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts" / "blender"))
import animation_fit  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
AROUND, UP = 48, 40


def tube(name, radius, low, high):
    """A tube around the z axis. `radius(z, angle)` gives how wide it is there."""
    points, faces = [], []
    for row in range(UP):
        z = low + (high - low) * row / (UP - 1)
        for step in range(AROUND):
            angle = math.tau * step / AROUND
            r = radius(z, angle)
            points.append((r * math.cos(angle), r * math.sin(angle), z))
    for row in range(UP - 1):
        for step in range(AROUND):
            a, b = row * AROUND + step, row * AROUND + (step + 1) % AROUND
            faces.append((a, b, b + AROUND, a + AROUND))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def patch(z, angle):        # on the chest, in the middle of the vest
    return abs(z - 1.2) < 0.04 and abs(angle - 1.0) < 0.25


body = tube("Body", lambda z, a: 0.100, 0.8, 1.7)
shirt = tube("Shirt", lambda z, a: 0.125 if patch(z, a) else 0.118 if z > 1.42 else 0.105, 0.9, 1.5)     # a collar above the vest
vest = tube("Vest", lambda z, a: 0.112, 1.0, 1.4)
bpy.context.view_layer.update()

done = animation_fit.repair(body, [shirt, vest])
assert len(done) == 1 and done[0]["inner"] == "Shirt" and done[0]["outer"] == "Vest", done
key = shirt.data.shape_keys.key_blocks["AssetLoom under Vest"]
assert key.value == 1.0
now = np.array([tuple(v.co) for v in key.data])
was = np.array([tuple(v.co) for v in shirt.data.shape_keys.reference_key.data])
radius = np.hypot(now[:, 0], now[:, 1])
angle = np.arctan2(was[:, 1], was[:, 0]) % math.tau
in_patch = np.array([patch(z, a) for z, a in zip(was[:, 2], angle)])
assert in_patch.sum() > 10 and radius[in_patch].max() < 0.112          # the patch is under the vest now
assert 0.100 < radius[in_patch].min()                                   # and not in the skin
assert np.allclose(now[~in_patch], was[~in_patch])                      # the collar and all the rest stay
assert "tucked in (Shirt under Vest)" in animation_fit.said(done)
assert animation_fit.repair(body, [shirt, vest]) == []                  # a second look finds nothing
# a coat over the vest is in order as it is
coat = tube("Coat", lambda z, a: 0.13, 0.9, 1.5)
assert animation_fit.repair(body, [coat, vest]) == []
