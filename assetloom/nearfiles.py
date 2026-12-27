"""Find a picture that a 3D model asks for, when it is not where the model says.

Many models name their pictures as they lay on the maker's own computer
("C:/Users/.../Textures/wood.jpg"), or the folder with the pictures was moved.
They usually still come along: beside the model, in a "textures" folder there,
or up to two folders higher. Only a file with exactly the same name counts.

The Blender add-on has an exact copy of this file (tests/test_model_files.py).
"""
import os
import re

FOLDERS = {"textures", "texture", "tex", "maps", "map", "images", "image", "materials"}
_OPTIONS = re.compile(r"^(?:-(?:mm|o|s|t|bm|blendu|blendv|cc|clamp|texres|imfchan|type|boost)(?:\s+(?:-?[\d.]+|on|off|[rgbmlz]))+\s+)+", re.I)


def near_file(folder, wanted, up=2):
    """The path of the picture ``wanted`` (as a model names it) near ``folder``, or ""."""
    wanted = _OPTIONS.sub("", str(wanted).strip().strip('"')).replace("\\", "/")
    name = wanted.rsplit("/", 1)[-1].strip()
    if not name:
        return ""
    straight = os.path.join(folder, wanted.lstrip("/")) if not re.match(r"[A-Za-z]:|/", wanted) else wanted
    if os.path.isfile(straight):
        return os.path.normpath(straight)
    folder = os.path.abspath(folder)
    for _ in range(up + 1):
        places = [folder]
        try:
            with os.scandir(folder) as found:
                places += sorted(e.path for e in found if e.name.lower() in FOLDERS and e.is_dir())
        except OSError:
            pass
        for place in places:
            path = os.path.join(place, name)
            if os.path.isfile(path):
                return path
        above = os.path.dirname(folder)
        if above == folder:
            break
        folder = above
    return ""
