"""Animations of the library for the Animation tab: which character one is for, and the Blender scene that is made of the two."""
from __future__ import annotations

import hashlib
import os
import re
from uuid import uuid4

from . import classify, config, dazmeta, picrender

FOLDER = os.path.join(config.HOME, "animation")
KEEP_CHARACTERS = 6
KEEP = 12                   # scenes of animations; one a take was saved for stays as well
_REV = "2"                  # rebuild scenes that may have omitted garments from the outer library
_MALE = re.compile(r"(?<![a-z])(?:male|masculine|man|g8(?:\.?1)?m|g3m)(?![a-z])", re.I)


def figure_of(row) -> str:
    """The character an animation is made for, or "" when nothing says so. "Genesis 8" alone gets its sex from the names."""
    figure = str((row.meta or {}).get("figure") or "") or dazmeta.figure_from_text(row.primary_path) or ""
    if figure in ("Genesis 8", "Genesis 8.1", "Genesis 3", "Genesis 2"):
        file = os.path.splitext(os.path.basename(row.primary_path.replace("\\", "/")))[0]
        figure += " Male" if _MALE.search(file) or _MALE.search(row.name or "") else " Female"
    return figure


def character_for(index, figure: str) -> str:
    """The file of the plain character. A Genesis 8.1 animation also moves Genesis 8, and the other way round."""
    other = figure.replace("8.1", "8") if "8.1" in figure else figure.replace("Genesis 8", "Genesis 8.1")
    return picrender.figure_file(index, figure) or picrender.figure_file(index, other)


def _made_from(*files) -> str:
    said = [_REV]
    for file in files:
        said += [os.path.normcase(os.path.abspath(file)), str(int(os.stat(file).st_mtime))]
    return hashlib.sha1("|".join(said).encode("utf-8")).hexdigest()[:10]


def file_name(name: str) -> str:
    return re.sub(r'[^\w .()-]+', "_", name).strip(" .")[:60] or "Animation"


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
    roots = [classify.daz_library_root(path) for path in files]
    nested = picrender.content_dirs([{"figure": path} for path in files])
    dirs = list(dict.fromkeys(root.replace("\\", "/") for root in [*roots, *nested] if root))
    stand = lambda *files: os.path.join(FOLDER, "characters", f"{file_name(figure)} {_made_from(*files)}.blend")   # noqa: E731
    return {"figure": figure, "character": character, "animation": row.primary_path, "wears": worn,
            "dirs": dirs,
            "plain": stand(character), "stand": stand(character, *worn),
            "scene": os.path.join(FOLDER, f"{file_name(row.name)} {_made_from(row.primary_path, character, *worn)}.blend")}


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
