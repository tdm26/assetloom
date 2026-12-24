"""Which DAZ figure a pose is made for."""
import re


def pose_source(bones, path=""):
    """The DAZ figure a pose is made for, as Diffeomorphic calls it, from the names of its bones; "" when they
    don't say. Genesis 3 and 8 have the same names but hold their arms differently: the path tells them apart."""
    bones = set(bones)
    where = path.replace("\\", "/").lower()
    sex = "male" if re.search(r"(?<!fe)male\b|(?<![a-z0-9])g[1238]m(?![a-z])", where) else "female"
    if any(re.match(r"[lr]_[a-z]", b) or b in ("spine1", "spine2", "spine3", "spine4", "neck1", "neck2") for b in bones):
        return "genesis_9"
    if any(re.match(r"[lr](Shldr|Forearm|Thigh)(Bend|Twist)$|[lr](Metatarsals|BigToe_2)$|(abdomen|chest|neck)(Lower|Upper)$", b)
           for b in bones):
        return "genesis_%d_%s" % (3 if re.search(r"genesis 3\b|(?<![a-z0-9])g3[fm]?(?![a-z0-9])", where) else 8, sex)
    if any(re.match(r"[lr](Shldr|ForeArm|Thigh)$|(abdomen2?|chest|neck)$", b) for b in bones):
        return "genesis_2_" + sex
    if any(re.match(r"[lr](Hand|Foot|Shin|Collar|Toe|Eye|Carpal\d|(Thumb|Index|Mid|Ring|Pinky)\d)$", b) for b in bones):
        return "genesis_8_" + sex                 # hands, feet and eyes: the same names in every older figure
    return ""


def generation(name):
    m = re.search(r"genesis[_ ]?(\d)", (name or "").lower())
    return int(m.group(1)) if m else 0
