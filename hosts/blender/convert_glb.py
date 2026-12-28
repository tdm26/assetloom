"""Convert any model Blender can import into GLB for AssetLoom's 3D viewer.

    blender -b --factory-startup --python convert_glb.py -- input.fbx output.glb
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assetloom_bridge as AB  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
AB.import_file(src)
AB.core.find_near_images(bpy.data.images, src)
os.makedirs(os.path.dirname(dst), exist_ok=True)
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", export_apply=True)
print("ASSETLOOM_CONVERTED", dst)
