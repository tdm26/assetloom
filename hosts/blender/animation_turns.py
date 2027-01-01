"""Turns that go the long way round between two frames. An animation of a character that looks the other way often has angles
that jump from 180 to -180 degrees. On whole frames that is the same pose, but between them the body spins around once."""
import math

import bpy


def _curves(action):
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                yield from bag.fcurves


def steady():
    """Every angle goes on from the one before it, in the scene that is open. Returns how many curves were changed."""
    changed = 0
    for action in bpy.data.actions:
        if action.library is not None:
            continue
        for curve in _curves(action):
            keys = curve.keyframe_points
            if not curve.data_path.endswith("rotation_euler") or len(keys) < 2:
                continue
            values = [0.0] * (2 * len(keys))
            keys.foreach_get("co", values)
            turns, shift = [], 0.0
            for number in range(len(keys)):
                if number:
                    step = values[2 * number + 1] - values[2 * number - 1]
                    near = keys[number].co.x - keys[number - 1].co.x < 1.5      # a slow full turn has keys further apart
                    shift -= math.tau * round(step / math.tau) if near else 0.0
                turns.append(shift)
            if not any(turns):
                continue
            for key, turn in zip(keys, turns):
                key.co.y += turn
                key.handle_left.y += turn
                key.handle_right.y += turn
            curve.update()
            changed += 1
    return changed
