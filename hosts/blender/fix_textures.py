"""Run by AssetLoom: blender -b file.blend --python fix_textures.py -- <report.json> <dir> [<dir>...]

Relinks missing images by file name under the given folders, saves the .blend
(Blender keeps the previous version as file.blend1) and writes a JSON report.
"""
import json
import os
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
report_path, dirs = argv[0], argv[1:]


def missing():
    return [i.filepath for i in bpy.data.images
            if i.filepath and not i.packed_file and i.source in {"FILE", "SEQUENCE", "TILED"}
            and not os.path.exists(bpy.path.abspath(i.filepath))]


before = missing()
if before:
    for d in dirs:
        try:
            bpy.ops.file.find_missing_files(directory=d, find_all=False)
        except Exception as e:
            print("AssetLoom: find_missing_files failed:", e)
after = missing()
fixed = len(before) - len(after)
if fixed:
    bpy.ops.wm.save_mainfile()
with open(report_path, "w", encoding="utf-8") as fh:
    json.dump({"file": bpy.data.filepath, "missing_before": before, "still_missing": after,
               "fixed": fixed}, fh, indent=1)
