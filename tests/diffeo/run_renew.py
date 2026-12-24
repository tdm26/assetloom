"""An add-on that is running starts a newer version of itself: run with Blender's Python and an empty folder."""
import importlib
import os
import shutil
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BRIDGE = os.path.join(ROOT, "hosts", "blender", "assetloom_bridge")
tmp = sys.argv[-1]
os.environ["ASSETLOOM_HOME"] = os.path.join(tmp, "home")

import bpy  # noqa: E402

C, folder = bpy.context, os.path.join(tmp, "ext", "assetloom_bridge")
shutil.copytree(BRIDGE, folder, ignore=shutil.ignore_patterns("__pycache__"))
C.preferences.extensions.repos.new(name="Test", module="test_repo", custom_directory=os.path.dirname(folder))
name = "bl_ext.test_repo.assetloom_bridge"
bpy.ops.preferences.addon_enable(module=name)
old = sys.modules[name]
assert old.VERSION == old.version_on_disk()              # or it would start itself for nothing
C.preferences.addons[name].preferences.interval = 3.0
wm = C.window_manager
wm.assetloom_columns, wm.assetloom_search, old._state["count"] = 3, "bob", 4


def look(busy=False):
    """One round of its timer. A Blender without windows runs no timers, so what it registers is called here."""
    todo, module = [], sys.modules[name]
    module._looked[0], real = 0.0, module.bpy
    app = types.SimpleNamespace(is_job_running=lambda job: busy, timers=types.SimpleNamespace(
        register=lambda f, **more: todo.append(f)))
    module.bpy = types.SimpleNamespace(app=app, context=C)
    try:
        started = module.renew()
    finally:
        module.bpy = real
    for f in todo:
        f()
    return started


assert not look()
for f, a, b in (("blender_manifest.toml", "%d.%d.%d" % old.VERSION, "99.1.0"), ("dazpose.py", '"""', 'NEWER = 1\n"""')):
    with open(os.path.join(folder, f), encoding="utf-8") as fh:
        text = fh.read()
    with open(os.path.join(folder, f), "w", encoding="utf-8") as fh:
        fh.write(text.replace(a, b, 1))
assert not look(busy=True) and sys.modules[name] is old  # a render goes on in peace
assert look()
new = sys.modules[name]
assert new is not old and new.daztransfer._beside("dazpose").NEWER == 1
assert importlib.import_module(".dazpose", name).NEWER == 1
assert C.preferences.addons[name].preferences.interval == 3.0
assert (wm.assetloom_columns, wm.assetloom_search, new._state["count"]) == (3, "bob", 4)
assert bpy.app.timers.is_registered(new._timer) and not bpy.app.timers.is_registered(old._timer)
assert hasattr(bpy.types, "ASSETLOOM_PT_browser")
assert not look()                                        # its code says another version than the manifest: only once
print("RENEW PASSED")
