"""Shoes with heels come with a pose for the feet: which file it is. The Blender add-on has a copy of this file."""
import os
import re
from urllib.parse import unquote

FEET = re.compile(r"foot|feet|heel|(?:shoe|boot|sandal|pump|sneaker).*pose", re.I)
NO_POSE = re.compile(r"reset|remove|hide|zero|\boff\b|flat|barefoot", re.I)
_SAYS_POSE = re.compile(r"pose|foot|feet", re.I)
_NO_NAME = {"pose", "poses", "foot", "feet", "footpose", "heel", "heels", "the", "for", "hierarchical", "heriachical", "hierachical"}


def turned_bones(urls):
    """The bones a pose turns, from the addresses in its file. A hierarchical pose names the figure's file:
    "lFoot:/data/DAZ%203D/Genesis%208/Female/Genesis8Female.dsf#lFoot?rotation/x/value"."""
    found = (re.match(r"(?:name://@selection/)?([^:/?#]+):[^?]*\?rotation/", u or "") for u in urls)
    return {m.group(1) for m in found if m}


def clothes_for(pose):
    """The preset that shapes clothing for this one pose, as its maker keeps it next to the pose: "Sitting4.M.duf" for
    "Sitting4.duf", "!Reset-Morph.duf" for "!Reset-Pose.duf". "" when there is none."""
    stem, end = os.path.splitext(pose)
    names = [stem + ".M" + end, stem + ".Morph" + end]
    if stem.endswith("Reset-Pose"):
        names.append(stem[:-4] + "Morph" + end)
    return next((n for n in names if os.path.isfile(n)), "")


def clothes_beside(pose, load):
    """The clothing ``pose`` comes with, as the files of their meshes in the library ("/data/...", small letters): what lies
    in the folder above it, or else further up. Other outfits have poses of the same names. ``load``: a file's content."""
    folder, found = os.path.dirname(os.path.dirname(pose)), set()
    for _up in range(3):
        try:
            files = [f.path for f in os.scandir(folder) if f.name.lower().endswith(".duf")]
        except OSError:
            break
        for file in files if len(files) < 40 else ():
            try:
                doc = load(file) or {}
                if (doc.get("asset_info") or {}).get("type") in ("wearable", "figure"):
                    found |= {unquote(n.get("url") or "").split("#")[0].lower()
                              for n in (doc.get("scene") or {}).get("nodes") or () if n.get("geometries")} - {""}
            except (OSError, EOFError, ValueError, AttributeError, TypeError):
                pass
        if found:
            break
        folder = os.path.dirname(folder)
    return found


def _name(path):
    return re.sub(r"\s*\(\d+\)$", "", re.split(r"[\\/]", path)[-1].rsplit(".", 1)[0])


def _words(path):
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", _name(path))                  # "BalletHeels Pose"
    return set(re.findall(r"[a-z]{3,}|\d+", name.lower())) - _NO_NAME


def foot_pose(item, names):
    """Of the files ``names`` that come with the shoes ``item``, the one that puts the feet in them; "" when there is
    none or it isn't clear which."""
    names = [n for n in names if FEET.search(_name(n)) and not NO_POSE.search(_name(n))]
    names = [n for n in names if _SAYS_POSE.search(_name(n))] or names       # beside "Foot Pose": "Heel Type 1", a shape
    names = [n for n in names if not re.search("toe", _name(n), re.I)] or names      # "Foot Pose" and "Toes Pose"
    fit = {}
    for name in sorted(names, key=lambda n: (len(n), n)):
        fit.setdefault(frozenset(_words(name)), name)                        # "Feet Pose (2)" is a copy of "Feet Pose"
    ranked = sorted(fit.items(), key=lambda f: len(f[0] & _words(item)), reverse=True)
    if len(ranked) > 1 and len(ranked[0][0] & _words(item)) == len(ranked[1][0] & _words(item)):
        return ""
    return ranked[0][1] if ranked else ""


def _files(folders):
    out = []
    for folder in folders:
        try:
            out += [f.path for f in os.scandir(folder) if f.name.lower().endswith(".duf") and FEET.search(f.name)]
        except OSError:
            pass
    return out


def _folders(folder):
    try:
        return [d.path for d in os.scandir(folder) if d.is_dir()]
    except OSError:
        return []


def beside(item, is_pose=lambda path: True):
    """The foot pose of the shoes ``item``, from their folder and those in it (two deep), or else from the folder above
    when that has it or keeps the poses apart ("Rush Hour/Outfit" and "Rush Hour/Poses"). "" when there is none."""
    def poses(folders):
        return [n for n in _files(folders) if n != item and is_pose(n)]
    here = os.path.dirname(item)
    inside, up = _folders(here), os.path.dirname(here)
    names = poses([here] + inside) or poses([d for i in inside for d in _folders(i)]) or poses(
        [up] + [d for d in _folders(up) if re.search(r"pose|foot|feet", os.path.basename(d), re.I)])
    return foot_pose(item, names)


_ABOVE = re.compile(r"^(hip|pelvis|abdomen|spine|chest|neck|head|([lr]_?)(thigh|shin|collar|shoulder|shldr|upperarm|forearm|hand))", re.I)


def only_feet(urls):
    """Whether a pose turns the feet and nothing above them, so that it can follow a pose of the whole body. Some turn
    them with a dial of the figure, "body_ctrl_lFootHeeledShoe", and some name the shoes too."""
    urls = [u for u in urls if u]
    bones = turned_bones(urls)
    feet = any(re.match(r"[lr]_?foot", b, re.I) for b in bones) or any(
        re.search(r"#[^?]*(foot|heel)[^?]*\?value/value", u, re.I) for u in urls)
    return feet and not any(_ABOVE.match(b) for b in bones)
