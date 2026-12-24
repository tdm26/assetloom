"""The light around a scene from DAZ Studio's render settings: many of those presets are HDRI lighting.

Plain Python: works on the parsed .duf file."""
from math import cos, radians, sin
from urllib.parse import unquote


def _channels(value, out):
    if isinstance(value, dict):
        ch = value.get("channel")
        if isinstance(ch, dict) and ch.get("id"):
            out[ch["id"]] = ch
        for v in value.values():
            _channels(v, out)
    elif isinstance(value, list):
        for v in value:
            _channels(v, out)
    return out


def _times(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3)] for r in range(3)]


def _turn(axis, degrees):
    c, s = cos(radians(degrees)), sin(radians(degrees))
    return {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
            "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis]


def surroundings(doc):
    """What the file says about the light around the scene, or None when it says nothing about it:
    {"picture": path in the DAZ library or "", "sun": it uses DAZ's own sun and sky, "strength", "tint",
    "turn": 3x3 matrix for Blender's Mapping node (as Diffeomorphic turns it), "show": True, False or None}"""
    ch = _channels((doc or {}).get("scene"), {})

    def value(name, default):
        c = ch.get(name) or {}
        v = c.get("current_value", c.get("value"))
        return default if v is None else v

    if "Environment Map" not in ch and "Environment Mode" not in ch:
        return None
    mode, sky = value("Environment Mode", 0), ch.get("Environment Map") or {}
    picture = sky.get("image_file") or sky.get("image") or ""
    if picture.startswith("#"):
        maps = [i.get("map") or [] for i in doc.get("image_library") or () if i.get("id") == unquote(picture[1:])]
        picture = (maps[0][0].get("url") or "") if maps and maps[0] else ""
    turn = _turn("z", -value("Dome Rotation", 0))
    for axis, name, sign in (("y", "Dome Orientation Z", -1), ("x", "Dome Orientation X", 1), ("z", "Dome Orientation Y", 1)):
        turn = _times(turn, _turn(axis, sign * value(name, 0)))
    level = value("Environment Map", 1)
    return {"picture": unquote(picture) if mode in (0, 1) else "", "sun": mode == 2,
            "strength": value("Environment Intensity", 1) * (level if isinstance(level, (int, float)) else 1),
            "tint": [max(c, 0) ** 2.2 for c in value("Environment Tint", [1, 1, 1])], "turn": turn,
            "show": value("Draw Dome", None)}
