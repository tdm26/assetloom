"""Which DAZ figure a pose is made for."""
import re


def turned_bones(urls):
    """The bones a pose turns, from the addresses in its file. A hierarchical pose names the figure's file:
    "lFoot:/data/DAZ%203D/Genesis%208/Female/Genesis8Female.dsf#lFoot?rotation/x/value"."""
    found = (re.match(r"(?:name://@selection/)?([^:/?#]+):[^?]*\?rotation/", u or "") for u in urls)
    return {m.group(1) for m in found if m}


FEET = re.compile(r"foot|feet|heel|(?:shoe|boot|sandal|pump|sneaker).*pose", re.I)
NO_POSE = re.compile(r"reset|remove|hide|zero|\boff\b|flat|barefoot", re.I)


def foot_pose(item, names):
    """Of the files ``names`` that come with the shoes ``item``, the one that puts the feet in them; "" when there is
    none or it isn't clear which."""
    def words(name):
        name = re.sub(r"\s*\(\d+\)$", "", re.split(r"[\\/]", name)[-1].rsplit(".", 1)[0])
        return set(re.findall(r"[a-z]{3,}|\d+", name.lower())) - {"pose", "poses", "foot", "feet", "heel", "heels", "the", "for"}
    fit = {}
    for name in sorted(names, key=lambda n: (len(n), n)):
        last = re.split(r"[\\/]", name)[-1]
        if FEET.search(last) and not NO_POSE.search(last):
            fit.setdefault(frozenset(words(name)), name)                   # "Feet Pose (2)" is a copy of "Feet Pose"
    ranked = sorted(fit.items(), key=lambda f: len(f[0] & words(item)), reverse=True)
    if len(ranked) > 1 and len(ranked[0][0] & words(item)) == len(ranked[1][0] & words(item)):
        return ""
    return ranked[0][1] if ranked else ""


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


def other_figure(path, mesh):
    """" It is made for Genesis 8, ..." when the file's folder names another generation than the character
    (``mesh``: "Genesis9") has; sliders of one don't exist for the other. Else ""."""
    here = {int(n) for n in re.findall(r"genesis[ _]?(\d)", path.replace("\\", "/").lower())}
    here |= {int(n) for n in re.findall(r"(?<![a-z0-9])g([2389])[fm]?(?![a-z0-9])", path.replace("\\", "/").lower())}
    has = generation(mesh)
    if not has or not here or has in here:
        return ""
    return " It is made for Genesis %d, and the sliders it sets don't exist for your Genesis %d character." % (max(here), has)
