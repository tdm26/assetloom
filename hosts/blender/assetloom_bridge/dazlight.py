"""The light around a scene from DAZ Studio's render settings: many of those presets are HDRI lighting.

Plain Python: works on the parsed .duf file."""
from math import asin, atan2, cos, degrees, pi, radians, sin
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


def sun_place(day, seconds, utc_offset, latitude, longitude):
    """Where the sun stands: (height above the horizon, compass direction clockwise from north), in degrees.
    ``day``: the Julian day of the date; ``seconds``: local time after midnight. Good to about half a degree."""
    utc = seconds / 3600 - utc_offset
    d = day - 2451545 + (utc - 12) / 24                     # days since noon UTC on 1 January 2000
    g = radians(357.529 + 0.98560028 * d)
    mean = 280.459 + 0.98564736 * d
    ecliptic = radians(mean + 1.915 * sin(g) + 0.02 * sin(2 * g))
    tilt = radians(23.439 - 0.00000036 * d)
    right_ascension = atan2(cos(tilt) * sin(ecliptic), cos(ecliptic))
    declination = asin(sin(tilt) * sin(ecliptic))
    hour = radians((18.697374558 + 24.06570982441908 * d) * 15 + longitude) - right_ascension
    lat = radians(latitude)
    height = asin(sin(lat) * sin(declination) + cos(lat) * cos(declination) * cos(hour))
    compass = atan2(-sin(hour) * cos(declination),
                    sin(declination) * cos(lat) - cos(declination) * cos(hour) * sin(lat))
    return degrees(height), degrees(compass % (2 * pi))


def surroundings(doc):
    """What the file says about the light around the scene, or None when it says nothing about it:
    {"picture": path in the DAZ library or "", "strength", "tint",
    "sun": None, or for DAZ's own sun and sky {"height", "turn" (clockwise from Blender's +Y), "size" in degrees,
    "power", "haze"},
    "turn": 3x3 matrix for Blender's Mapping node (as Diffeomorphic turns it), "show": True, False or None}"""
    ch = {}
    for node in (doc or {}).get("node_library") or ():          # a scene keeps all of it there, and only its picture with the scene
        if isinstance(node, dict) and "nvironment" in str(node.get("id")):
            _channels(node, ch)
    ch.update(_channels((doc or {}).get("scene"), {}))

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
    sun = None
    if mode == 2:                                           # north is DAZ Studio's -Z, which is Blender's +Y
        height, compass = sun_place(value("SS Day", 2457092), value("SS Time", 54000), value("SS UTC Offset", -6),
                                    value("SS Latitude", 40.76426), value("SS Longitude", -111.8972))
        sun = {"height": height, "turn": (compass + value("Dome Rotation", 0)) % 360,
               "size": 0.53 * value("SS Sun Disk Scale", 4), "power": value("SS Sun Disk Intensity", 1),
               "haze": value("SS Haze", 0)}
        level = value("SS Multiplier", 0.10132) / 0.10132
    return {"picture": unquote(picture) if mode in (0, 1) else "", "sun": sun,
            "strength": value("Environment Intensity", 1) * (level if isinstance(level, (int, float)) else 1),
            "tint": [max(c, 0) ** 2.2 for c in value("Environment Tint", [1, 1, 1])], "turn": turn,
            "show": value("Draw Dome", None)}
