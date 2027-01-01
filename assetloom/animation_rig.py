"""The rig controls of the Animation tab: which dials there are and which joints each one turns.

Pure data, read by the window and by Blender (hosts/blender/animation_rig_controls.py). A dial has a value from
-1 to 1 (1 is 100%). Each of its parts turns one joint by so many degrees at 100%, in a motion that Blender works
out from the rest pose of the rig itself, so that the same dial does the same on Genesis 3, 8, 8.1 and 9.
"""
from __future__ import annotations

REGIONS = ("Face", "Body", "Arms", "Hands", "Legs", "Feet")

# joint -> the names it has: Genesis 9, Genesis 3/8/8.1, MHX and Rigify. {s} is l or r, {S} is L or R.
ALIASES = {
    "head": ("head",), "jaw": ("lowerjaw", "lowerJaw"), "eye": ("{s}_eye", "{s}Eye"),
    # the bones of the face itself. Genesis 3 and 8 have three bones along each lid; the ones marked (drv) are not these.
    "lid_up": ("{s}_eyelidupper", "{s}EyelidUpper"), "lid_low": ("{s}_eyelidlower", "{s}EyelidLower"),
    "lid_up_in": ("{s}EyelidUpperInner",), "lid_up_out": ("{s}EyelidUpperOuter",),
    "lid_low_in": ("{s}EyelidLowerInner",), "lid_low_out": ("{s}EyelidLowerOuter",),
    "brow_in": ("{s}_browinner", "{s}BrowInner"), "brow_out": ("{s}_browouter", "{s}BrowOuter"),
    "brow_mid": ("centerbrow", "CenterBrow"), "lip_corner": ("{s}_lipcorner", "{s}LipCorner"), "ear": ("{s}_ear", "{s}Ear"),
    "cheek": ("{s}_cheek", "{s}CheekUpper"),
    "neck1": ("neck1", "neckLower"), "neck2": ("neck2", "neckUpper"),
    "spine1": ("spine1", "abdomenLower"), "spine2": ("spine2", "abdomenUpper"),
    "spine3": ("spine3", "chestLower"), "spine4": ("spine4", "chestUpper"),
    "pelvis": ("pelvis",),
    "collar": ("{s}_shoulder", "{s}Collar"),
    "upperarm": ("{s}_upperarm", "{s}ShldrBend"), "upperarm_twist": ("{s}_upperarm", "{s}ShldrTwist"),
    "forearm": ("{s}_forearm", "{s}ForearmBend"), "forearm_twist": ("{s}_forearm", "{s}ForearmTwist"),
    "hand": ("{s}_hand", "{s}Hand"),
    "thigh": ("{s}_thigh", "{s}ThighBend"), "thigh_twist": ("{s}_thigh", "{s}ThighTwist"),
    "shin": ("{s}_shin", "{s}Shin"), "foot": ("{s}_foot", "{s}Foot"), "toes": ("{s}_toes", "{s}Toe"),
    **{f"{finger}{n}": (f"{{s}}_{finger}{n}", f"{{s}}{finger.title()}{n}", f"{mhx}.0{n}.{{S}}")
       for finger, mhx in (("thumb", "thumb"), ("index", "f_index"), ("mid", "f_middle"), ("ring", "f_ring"),
                           ("pinky", "f_pinky")) for n in (1, 2, 3)},
}
OPTIONAL = {"lid_up_in", "lid_up_out", "lid_low_in", "lid_low_out"}       # a rig without these still has the dial
FINGERS = ("index", "mid", "ring", "pinky")
_CURL = (70.0, 95.0, 65.0)              # degrees of the three joints of a closed finger
_THUMB = (28.0, 40.0, 60.0)
_SPREAD = {"thumb": 30.0, "index": 18.0, "mid": 4.0, "ring": -10.0, "pinky": -22.0}


def _finger(name, most=_CURL, motion="curl"):
    return [(f"{name}{n}", motion, degrees) for n, degrees in zip((1, 2, 3), most)]


def _spine(motion, degrees, joints=("spine1", "spine2", "spine3", "spine4")):
    return [(joint, motion, degrees / len(joints)) for joint in joints]


_LIDS = (("lid_up", 42.0), ("lid_low", -8.0), ("lid_up_in", 30.0), ("lid_up_out", 30.0), ("lid_low_in", -5.0), ("lid_low_out", -5.0))

# (id, region, label, sided, lowest, highest, parts). The sign of a value is the way the label says.
_LIST = [
    ("face.nod", "Face", "Head down / up", False, -1, 1, [("head", "nod", 28.0), ("neck2", "nod", 12.0)]),
    ("face.turn", "Face", "Head turn", False, -1, 1, [("head", "turn", 45.0), ("neck2", "turn", 15.0), ("neck1", "turn", 10.0)]),
    ("face.tilt", "Face", "Head tilt", False, -1, 1, [("head", "tilt", 25.0), ("neck2", "tilt", 10.0)]),
    ("face.jaw", "Face", "Jaw open", False, 0, 1, [("jaw", "nod", 24.0)]),
    ("face.eyes_down", "Face", "Eyes down / up", False, -1, 1, [("eye.l", "nod", 28.0), ("eye.r", "nod", 28.0)]),
    ("face.eyes_side", "Face", "Eyes left / right", False, -1, 1, [("eye.l", "turn", 32.0), ("eye.r", "turn", 32.0)]),
    ("face.blink", "Face", "Eyes closed", False, 0, 1, [(f"{joint}.{s}", "nod", degrees) for s in "lr" for joint, degrees in _LIDS]),
    ("face.wink", "Face", "Wink", True, 0, 1, [(joint, "nod", degrees) for joint, degrees in _LIDS]),
    # "lift", "wide", "fore": the bone is moved, by so many millimetres at 100%
    ("face.brows", "Face", "Brows down / up", False, -1, 1, [("brow_in.l", "lift", 6.0), ("brow_in.r", "lift", 6.0),
                                                            ("brow_out.l", "lift", 6.0), ("brow_out.r", "lift", 6.0),
                                                            ("brow_mid", "lift", 4.0)]),
    ("face.frown", "Face", "Inner brows down / up", False, -1, 1, [("brow_in.l", "lift", 6.0), ("brow_in.r", "lift", 6.0),
                                                                  ("brow_in.l", "wide", 2.0), ("brow_in.r", "wide", 2.0),
                                                                  ("brow_mid", "lift", 5.0)]),
    ("face.smile", "Face", "Mouth corners down / up", False, -1, 1, [("lip_corner.l", "lift", 10.0), ("lip_corner.r", "lift", 10.0),
                                                                    ("lip_corner.l", "wide", 7.0), ("lip_corner.r", "wide", 7.0),
                                                                    ("cheek.l", "lift", 3.0), ("cheek.r", "lift", 3.0)]),

    ("body.t_pose", "Body", "T-pose", False, 0, 1, [("*", "t", 1.0)]),
    ("body.bend", "Body", "Bend forward / back", False, -1, 1, _spine("nod", 70.0)),
    ("body.twist", "Body", "Twist", False, -1, 1, _spine("turn", 60.0)),
    ("body.lean", "Body", "Lean to the side", False, -1, 1, _spine("tilt", 45.0)),
    ("body.chest", "Body", "Chest forward / back", False, -1, 1, _spine("nod", 35.0, ("spine3", "spine4"))),
    ("body.waist", "Body", "Waist forward / back", False, -1, 1, _spine("nod", 35.0, ("spine1", "spine2"))),
    ("body.pelvis", "Body", "Pelvis tilt", False, -1, 1, [("pelvis", "nod", 25.0)]),
    ("body.neck", "Body", "Neck forward / back", False, -1, 1, [("neck1", "nod", 20.0), ("neck2", "nod", 15.0)]),

    ("arms.shrug", "Arms", "Shoulder up / down", True, -1, 1, [("collar", "up", 28.0)]),
    ("arms.shoulder", "Arms", "Shoulder forward / back", True, -1, 1, [("collar", "forward", 25.0)]),
    ("arms.raise", "Arms", "Arm up / down", True, -1, 1, [("upperarm", "up", 95.0)]),
    ("arms.forward", "Arms", "Arm forward / back", True, -1, 1, [("upperarm", "forward", 95.0)]),
    ("arms.twist", "Arms", "Upper arm twist", True, -1, 1, [("upperarm_twist", "twist", 80.0)]),
    ("arms.elbow", "Arms", "Elbow bend", True, 0, 1, [("forearm", "forward", 140.0)]),
    ("arms.forearm", "Arms", "Forearm twist", True, -1, 1, [("forearm_twist", "twist", 80.0)]),
    ("arms.wrist", "Arms", "Wrist bend", True, -1, 1, [("hand", "palm", 75.0)]),
    ("arms.wrist_side", "Arms", "Wrist to the side", True, -1, 1, [("hand", "side", 35.0)]),

    ("hands.grip", "Hands", "Grip", True, 0, 1,
     [part for finger in FINGERS for part in _finger(finger)] + _finger("thumb", _THUMB, "thumb")),
    ("hands.thumb", "Hands", "Thumb", True, -0.3, 1, _finger("thumb", _THUMB, "thumb")),
    ("hands.index", "Hands", "Index", True, -0.3, 1, _finger("index")),
    ("hands.middle", "Hands", "Middle", True, -0.3, 1, _finger("mid")),
    ("hands.ring", "Hands", "Ring", True, -0.3, 1, _finger("ring")),
    ("hands.pinky", "Hands", "Pinky", True, -0.3, 1, _finger("pinky")),
    ("hands.spread", "Hands", "Finger spread", True, -0.5, 1,
     [(f"{finger}1", "spread", degrees) for finger, degrees in _SPREAD.items()]),
    ("hands.wrist", "Hands", "Wrist bend", True, -1, 1, [("hand", "palm", 75.0)]),
    # the fingers leave what the animation does with them and start from the open hand: for a hand that holds a thing
    ("hands.own", "Hands", "Fingers of their own", True, 0, 1,
     [(f"{finger}{n}", "own", 1.0) for finger in ("thumb", *FINGERS) for n in (1, 2, 3)]),

    ("legs.forward", "Legs", "Leg forward / back", True, -0.5, 1, [("thigh", "forward", 110.0)]),
    ("legs.side", "Legs", "Leg to the side", True, -0.4, 1, [("thigh", "out", 70.0)]),
    ("legs.twist", "Legs", "Leg twist", True, -1, 1, [("thigh_twist", "twist", 60.0)]),
    ("legs.knee", "Legs", "Knee bend", True, 0, 1, [("shin", "back", 140.0)]),

    ("feet.bend", "Feet", "Foot up / down", True, -1, 1, [("foot", "up", 45.0)]),
    ("feet.turn", "Feet", "Foot turn", True, -1, 1, [("foot", "turn", 40.0)]),
    ("feet.tilt", "Feet", "Foot tilt", True, -1, 1, [("foot", "twist", 30.0)]),
    ("feet.toes", "Feet", "Toes up / down", True, -1, 1, [("toes", "up", 55.0)]),
]
DIALS = {item[0]: {"region": item[1], "label": item[2], "sided": item[3], "low": item[4], "high": item[5], "parts": item[6]}
         for item in _LIST}

# Hand poses: what the dials of the Hands tab are set to.
HANDS = {
    "Open": {},
    "Relaxed": {"hands.grip": 0.22, "hands.spread": 0.1},
    "Fist": {"hands.grip": 1.0, "hands.thumb": 0.25},
    "Point": {"hands.middle": 1.0, "hands.ring": 1.0, "hands.pinky": 1.0, "hands.thumb": 0.9},
    "Pinch": {"hands.index": 0.55, "hands.thumb": 0.7, "hands.middle": 0.2, "hands.ring": 0.25, "hands.pinky": 0.3},
    "Flat": {"hands.spread": -0.5},
}


def split(ident):
    """hands.grip.l -> ("hands.grip", "l"); body.bend -> ("body.bend", "")."""
    if ident[-2:] in (".l", ".r") and ident[:-2] in DIALS:
        return ident[:-2], ident[-1]
    return ident, ""


def idents(region=None):
    """Every dial there is, with its side."""
    return [dial + end for dial, entry in DIALS.items() if region in (None, entry["region"])
            for end in ((".l", ".r") if entry["sided"] else ("",))]


def joints(ident):
    """(joint, side, motion, degrees) for each part of this dial."""
    dial, side = split(ident)
    found = []
    for joint, motion, degrees in DIALS[dial]["parts"] if dial in DIALS else ():
        joint, _, own = joint.partition(".")
        found.append((joint, own or side, motion, degrees))
    return found


def bone(names, joint, side):
    """The bone of this rig for a joint, by its exact name in any writing of capitals. None when it has none."""
    if not isinstance(names, dict):
        names = {name.lower(): name for name in names}
    for alias in ALIASES.get(joint, ()):
        found = names.get(alias.format(s=side, S=side.upper()).lower())
        if found is not None:
            return found
    return None


def available(names):
    """The dials this rig can do: every joint of one has a bone. The T-pose needs both upper arms."""
    lower = {name.lower(): name for name in names}
    return {ident for ident in idents()
            if all(bone(lower, "upperarm", s) for s in "lr") and ident == "body.t_pose"
            or ident != "body.t_pose" and all(bone(lower, joint, side) for joint, side, _, _ in joints(ident)
                                              if joint not in OPTIONAL)}


def label(ident):
    dial, side = split(ident)
    return f"{DIALS[dial]['label']}{ {'l': ', left', 'r': ', right', '': ''}[side] }" if dial in DIALS else ident
