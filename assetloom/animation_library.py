"""Animations of the library for the Animation tab: which character one is for, and the Blender scene that is made of the two."""
from __future__ import annotations

import hashlib
import json
import os
import re
from uuid import uuid4

from . import classify, config, dazmeta, picrender, services

FOLDER = os.path.join(config.HOME, "animation")
KEEP_CHARACTERS = 6
KEEP = 12                   # scenes of animations; one a take was saved for stays as well
_REV = "12"                 # rebuild: hips and knees keep their size when they bend
_MALE = re.compile(r"(?<![a-z])(?:male|masculine|man|g8(?:\.?1)?m|g3m)(?![a-z])", re.I)


def figure_of(row) -> str:
    """The character an animation is made for, or "" when nothing says so. "Genesis 8" alone gets its sex from the names."""
    figure = str((row.meta or {}).get("figure") or "") or dazmeta.figure_from_text(row.primary_path) or ""
    if figure in ("Genesis 8", "Genesis 8.1", "Genesis 3", "Genesis 2"):
        file = os.path.splitext(os.path.basename(row.primary_path.replace("\\", "/")))[0]
        figure += " Male" if _MALE.search(file) or _MALE.search(row.name or "") else " Female"
    return figure


_FEMALE = re.compile(r"(?<![a-z])(?:female|feminine|woman|g8(?:\.?1)?f|g3f)(?![a-z])", re.I)
_ABOUT = {}                 # file of a model -> (when it was changed, (family, sex))
_FAMILIES = (("genesis 9/", "Genesis 9", ""), ("genesis 8/female", "Genesis 8", "female"), ("genesis 8/male", "Genesis 8", "male"),
             ("genesis 3/female", "Genesis 3", "female"), ("genesis 3/male", "Genesis 3", "male"))


def sex_of(row) -> str:
    """"female", "male", or "" when nothing says whom an animation is for."""
    figure = figure_of(row)
    if figure.endswith(" Male"):
        return "male"
    if figure.endswith(" Female"):
        return "female"
    said = f"{row.primary_path} {row.name or ''}".replace("\\", "/")
    return "male" if _MALE.search(said) else "female" if _FEMALE.search(said) else ""


def family_of(figure: str) -> str:
    """Genesis 8.1 Female -> Genesis 8: who can play whose animations."""
    return re.sub(r"\s+(Female|Male)$", "", figure.replace("8.1", "8"))


def model_about(path: str) -> tuple:
    """(family, sex) of a model of your own, a character saved from DAZ Studio as a .duf: read from what it is built of.
    ("", "") when the file can't be read or nothing in it says."""
    try:
        changed = os.stat(path).st_mtime
        if _ABOUT.get(path, (None,))[0] == changed:
            return _ABOUT[path][1]
        with open(path, "rb") as file:
            raw = file.read()
        if raw[:2] == b"\x1f\x8b":
            import gzip
            raw = gzip.decompress(raw)
    except (OSError, EOFError, ValueError):
        return "", ""
    text = raw.decode("utf-8", "replace").replace("%20", " ").lower()
    found = ("", "")
    counts = [(text.count("/data/daz 3d/" + part), family, sex) for part, family, sex in _FAMILIES]
    most = max(counts)
    if most[0]:
        family, sex = most[1], most[2]
        if not sex:                 # Genesis 9 is one figure for both: its shape says which
            she, he = text.count("feminine"), text.count("masculine")
            sex = "female" if she > he else "male" if he > she else ""
        found = (family, sex)
    _ABOUT[path] = (changed, found)
    return found


def models(settings: dict) -> list:
    """The files of your own models, as the Design tab knows them, newest first."""
    known = [*(settings.get("animation_models") or {}).values(), *(settings.get("models_known") or []),
             *(settings.get("models") or {}).values()]
    known = [path for path in dict.fromkeys(known) if path and path.lower().endswith(".duf") and os.path.isfile(path)]
    found, seen = [], set()
    for path in [*known, *_beside(known)]:          # the same model saved twice, or reached by two spellings, is shown once
        try:
            same = (os.path.basename(path).lower(), os.path.getsize(path))
        except OSError:
            continue
        if same not in seen and os.path.normcase(path) not in {os.path.normcase(one) for one in found}:
            seen.add(same)
            found.append(path)
    return found


def _beside(known) -> list:
    """The other characters in the folders your models are in: every folder of them, each file once."""
    more = []
    for folder in dict.fromkeys(os.path.dirname(path) for path in known):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names[:200]:
            path = os.path.join(folder, name)
            if name.lower().endswith(".duf") and path not in known and model_about(path)[0]:
                more.append(path)
    return more


def model_sex(settings: dict, path: str) -> str:
    """Whom a model of your own plays: what you said, else what its file says."""
    said = settings.get("animation_models") or {}
    for sex in ("female", "male"):
        if said.get(sex) == path:
            return sex
    return model_about(path)[1]


def model_for(settings: dict, row) -> str:
    """The model of your own that plays this animation by default: one of the same family and the same sex. "" for none."""
    family, sex = family_of(figure_of(row)), sex_of(row)
    if not family:
        return ""
    said = settings.get("animation_models") or {}
    fitting = [path for path in models(settings) if model_about(path)[0] == family]
    for wanted in ([sex] if sex else ["female", "male"]):
        if said.get(wanted) in fitting:
            return said[wanted]
        taken = set(said.values())
        for path in fitting:
            if path not in taken and model_about(path)[1] == wanted:
                return path
    taken = set(said.values())          # a model whose file does not say: it plays what nobody else does
    return next((path for path in fitting if path not in taken and not model_about(path)[1]), "")


def character_for(index, figure: str) -> str:
    """The file of the plain character. A Genesis 8.1 animation also moves Genesis 8, and the other way round."""
    other = figure.replace("8.1", "8") if "8.1" in figure else figure.replace("Genesis 8", "Genesis 8.1")
    return picrender.figure_file(index, figure) or picrender.figure_file(index, other)


def _made_from(*files, state="") -> str:
    said = [_REV, state]
    for file in files:
        said += [os.path.normcase(os.path.abspath(file)), str(int(os.stat(file).st_mtime))]
    return hashlib.sha1("|".join(said).encode("utf-8")).hexdigest()[:10]


def file_name(name: str) -> str:
    return re.sub(r'[^\w .()-]+', "_", name).strip(" .")[:60] or "Animation"


def has_design() -> bool:
    """Whether this AssetLoom can read a model's Design appearance for the Animation tab (animation_design.py)."""
    return os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "animation_design.py"))


def _content_roots(index, files):
    """Use identical DAZ resolution order for initial and saved character jobs."""
    roots = [*(classify.daz_library_root(path) for path in files), *services.daz_roots(index)]
    nested = picrender.content_dirs([{"figure": path} for path in files])
    dirs = list(dict.fromkeys(root.replace("\\", "/") for root in [*roots, *nested] if root))
    return dirs


def refresh_model(index, take, settings):
    """Resolve a saved rig to a unique Design character, including older April-v1 cards."""
    if not has_design():
        return None
    cast = [take, *take.others]
    by_name = {}
    for path in models(settings):
        label = os.path.splitext(os.path.basename(path))[0].casefold()
        by_name.setdefault(label, []).append(path)
    for role in cast:
        name = re.sub(r"\.\d{3}$", "", role.rig).casefold()
        found = by_name.get(name) or [path for label, paths in by_name.items()
                                     if re.sub(r"[-_ ]v\d+$", "", label) == name for path in paths]
        if len(found) == 1:
            path = found[0]
            roots = _content_roots(index, [path])
            dials = (settings.get("model_graft_morphs") or {}).get(os.path.normcase(os.path.abspath(path)), {})
            return {"character": path, "dirs": roots,
                    "design_dials": dials, "rig": role.rig}
    return None


def job(index, row, actor=None, wears=()) -> dict:
    """What Blender has to do for this animation. ``actor``: the character of the library that plays it, in place of the
    plain one it is made for. ``wears``: the clothes and hair that are put on. ValueError says why it can't be shown."""
    if row.type != "daz" or not row.primary_path.lower().endswith(".duf"):
        raise ValueError("Only DAZ animations can be put on a character here.")
    if not os.path.isfile(row.primary_path):
        raise ValueError("The file of this animation is missing.")
    figure = actor.name if actor else figure_of(row)
    if not figure:
        raise ValueError(f"Nothing in {row.name} says which character it is for. Choose who plays it.")
    character = actor.primary_path if actor else character_for(index, figure)
    if actor and not os.path.isfile(character):
        raise ValueError(f"The file of {figure} is missing. Choose another character.")
    if not character:
        raise ValueError(f"This animation is for {figure}, and the plain {figure} character is not in your library.")
    worn = [r.primary_path for r in wears if os.path.isfile(r.primary_path)]
    files = (row.primary_path, character, *worn)
    # Some products add their own data and Runtime below People. Resolve the
    # containing library first, retaining nested roots for those products.
    # Design and Tailor resolve character data from AssetLoom's configured DAZ
    # libraries. Animation must use that same list or custom skin, morph, and
    # graft material files can be absent even when the UI preview finds them.
    dirs = _content_roots(index, files)
    overrides = (config.load().get("model_graft_morphs") or {}).get(os.path.normcase(os.path.abspath(character)), {})
    state = json.dumps([dirs, overrides], sort_keys=True)
    def stand(*sources):
        return os.path.join(FOLDER, "characters", f"{file_name(figure)} {_made_from(*sources, state=state)}.blend")
    return {"figure": figure, "character": character, "animation": row.primary_path, "wears": worn,
            "dirs": dirs, "design_dials": overrides,
            "plain": stand(character), "stand": stand(character, *worn),
            "scene": os.path.join(FOLDER, f"{file_name(row.name)} {_made_from(*files, state=state)}.blend")}



def together(job: dict, base: str, scene: str, number: int) -> dict:
    """The same job, for a character that comes into the scene file `base`. `number`: how many are there already."""
    name = re.sub(r"( \+ \d+)? [0-9a-f]{10}$", "", os.path.splitext(os.path.basename(base))[0])
    return {**job, "base": base, "base_scene": scene, "number": number,
            "together": os.path.join(FOLDER, f"{file_name(name)} + {number} {uuid4().hex[:10]}.blend")}


def thing(row, base: str, scene: str, at=None) -> dict:
    """What Blender has to do to put a thing of the library (a chair, a ball, a house) into the scene file `base`.
    `at`: where on the ground. ValueError says why it can't be done."""
    if row.type != "daz" or not row.primary_path.lower().endswith(".duf"):
        raise ValueError("Only DAZ items can be put into the scene here.")
    if not os.path.isfile(row.primary_path):
        raise ValueError("The file of this item is missing.")
    roots = [classify.daz_library_root(row.primary_path)]
    nested = picrender.content_dirs([{"figure": row.primary_path}])
    dirs = list(dict.fromkeys(root.replace("\\", "/") for root in [*roots, *nested] if root))
    file = re.sub(r" [0-9a-f]{10}$", "", os.path.splitext(os.path.basename(base))[0])
    together = os.path.join(FOLDER, f"{file_name(file)} {uuid4().hex[:10]}.blend")
    return {"thing": row.primary_path, "name": file_name(row.name), "dirs": dirs, "base": base, "base_scene": scene,
            "at": list(at) if at else None, "scene": together, "together": together}


WORN = ("Wardrobe", "Hair", "Accessory")                  # what goes onto a character
THINGS = ("Prop", "Environment", "Scene", "Scene Subset")   # what stands in the scene


def sort_of(row) -> str:
    """What an item of the library is to a scene: "animation", "wear" (goes onto a character), "thing" (stands in the
    scene), "character" (one more plays along), or "" for what a scene can't take (a pose, a material, a shape)."""
    if getattr(row, "type", "") != "daz":
        return ""
    subtype = getattr(row, "subtype", "") or ""
    return ("animation" if subtype == "Animation" else "wear" if subtype in WORN else "thing" if subtype in THINGS
            else "character" if subtype == "Character" else "")


def wear(row, base: str, scene: str, rig: str) -> dict:
    """What Blender has to do to put clothes, hair or an accessory of the library on the character `rig` of the scene
    file `base`. ValueError says why it can't be done."""
    job = thing(row, base, scene)
    job["wear"], job["onto"] = job.pop("thing"), rig
    return job


WORLDS = {"street": "City street", "park": "Park", "room": "Living room", "court": "Basketball court"}       # see animation_worlds


def world(key: str, base: str, scene: str, at=None, height: float = 0.0) -> dict:
    """What Blender has to do to build one of AssetLoom's own worlds into the scene file `base`, around `at` and for
    somebody as tall as `height`."""
    if key not in WORLDS:
        raise ValueError("There is no such world.")
    file = re.sub(r" [0-9a-f]{10}$", "", os.path.splitext(os.path.basename(base))[0])
    together = os.path.join(FOLDER, f"{file_name(file)} {uuid4().hex[:10]}.blend")
    return {"world": key, "name": WORLDS[key], "base": base, "base_scene": scene, "at": list(at) if at else None,
            "height": float(height), "scene": together, "together": together}


PROPS = {"umbrella": "Umbrella"}            # things AssetLoom builds itself because they do something: see animation_props


def prop(key: str, base: str, scene: str, at=None, height: float = 0.0) -> dict:
    """What Blender has to do to build one of AssetLoom's own things into the scene file `base`, at `at` on the ground
    and for somebody as tall as `height`."""
    if key not in PROPS:
        raise ValueError("There is no such thing.")
    file = re.sub(r" [0-9a-f]{10}$", "", os.path.splitext(os.path.basename(base))[0])
    together = os.path.join(FOLDER, f"{file_name(file)} {uuid4().hex[:10]}.blend")
    return {"prop": key, "name": PROPS[key], "base": base, "base_scene": scene, "at": list(at) if at else None,
            "height": float(height), "scene": together, "together": together}


def onto(job: dict, base: str, scene: str, rig: str, name: str) -> dict:
    """The same job, for a character that is in the scene file `base` already: it gets this animation to go on with."""
    file = re.sub(r" [0-9a-f]{10}$", "", os.path.splitext(os.path.basename(base))[0])
    return {**job, "base": base, "base_scene": scene, "rig": rig, "action": file_name(name),
            "together": os.path.join(FOLDER, f"{file_name(file)} {uuid4().hex[:10]}.blend")}


def _scenes(folder):
    try:
        return [entry for entry in os.scandir(folder) if entry.name.endswith(".blend")]
    except OSError:
        return []


def ours(scene: str) -> bool:
    return os.path.normcase(os.path.dirname(os.path.abspath(scene))) == os.path.normcase(os.path.abspath(FOLDER))


def hold(scene: str) -> None:
    """A take was saved for this scene: it is not cleared away."""
    if ours(scene):
        with open(scene + ".keep", "w"):
            pass


def clear(keep: int = KEEP) -> None:
    """Removes the scenes that were not opened for the longest time. They are made again when they are needed."""
    loose = [e for e in _scenes(FOLDER) if not os.path.exists(e.path + ".keep") and " - Performance" not in e.name]
    for entries, most in ((loose, keep), (_scenes(os.path.join(FOLDER, "characters")), KEEP_CHARACTERS)):
        for entry in sorted(entries, key=lambda e: e.stat().st_mtime, reverse=True)[most:]:
            try:
                os.remove(entry.path)
            except OSError:
                pass                    # open in Blender
