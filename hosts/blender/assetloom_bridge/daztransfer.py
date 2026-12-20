"""DAZ -> Blender through the Diffeomorphic DAZ Importer, with checks that the result arrived.

Used by the add-on's job queue (apply a morph, pose, material ... to the character in the
open scene) and by ``assetloom_verify.py`` (AssetLoom's background check: a hidden Blender
imports the figure, applies each item and reports what really changed).

Diffeomorphic operators always return FINISHED, even when they fail; the error is in
``import_daz.get_error_message()``. So every step here looks at that message *and* at the
scene (new shape keys, moved vertices, rotated bones, image textures) before it reports
success.
"""
import os
import sys

import bpy


class TransferError(RuntimeError):
    pass


# ------------------------------------------------------------------ Diffeomorphic module
def diffeo():
    for name, mod in list(sys.modules.items()):
        if name.split(".")[-1] == "import_daz" and hasattr(mod, "get_error_message"):
            return mod
    return None


def ensure_diffeo():
    """Enable Diffeomorphic if it's installed but not loaded (background Blender)."""
    mod = diffeo()
    if mod is not None and hasattr(bpy.ops, "daz") and hasattr(bpy.ops.daz, "easy_import_daz"):
        return mod
    import addon_utils
    names = [m.__name__ for m in addon_utils.modules() if m.__name__.split(".")[-1] == "import_daz"]
    for n in names or ["import_daz"]:
        try:
            # default_set: Diffeomorphic's register() reads its add-on preferences, which only
            # exist once the add-on is in this session's preferences (they are not saved here)
            addon_utils.enable(n, default_set=True, persistent=False)
        except Exception:
            pass
    mod = diffeo()
    if mod is None or not hasattr(bpy.ops.daz, "easy_import_daz"):
        raise TransferError("Diffeomorphic DAZ Importer is not installed or can't be enabled in this Blender.")
    return mod


def version():
    import addon_utils
    for m in addon_utils.modules():
        if m.__name__.split(".")[-1] == "import_daz":
            info = addon_utils.module_bl_info(m)
            return ".".join(str(x) for x in info.get("version", ()))
    return ""


def _run(op_name, **kw):
    """Run a daz.* operator; raise TransferError with Diffeomorphic's own message on failure."""
    mod = ensure_diffeo()
    try:
        mod.set_silent_mode(True)
    except Exception:
        pass
    op = getattr(bpy.ops.daz, op_name, None)
    if op is None:
        raise TransferError("This Diffeomorphic version has no '%s' operation." % op_name)
    try:
        mod.clear_selection()
    except Exception:
        pass
    try:
        res = op(**kw)
    except (RuntimeError, TypeError) as e:
        raise TransferError(_error_line(str(e)) or repr(e))
    msg = ""
    try:
        msg = mod.get_error_message() or ""
    except Exception:
        pass
    if msg:
        raise TransferError(msg.strip())
    if "CANCELLED" in res:
        raise TransferError("%s was cancelled" % op_name)
    try:
        return dict(mod.get_return_value() or {})
    except Exception:
        return {}


def _error_line(text):
    """The useful line of a Python traceback that Blender wraps into a RuntimeError
    ('AttributeError: ...'), not its trailing 'Location: ...' line."""
    import re
    lines = [ln.strip() for ln in (text or "").strip().splitlines() if ln.strip()]
    for ln in reversed(lines):
        m = re.match(r"^(?:Error: )?(?:Python: )?([A-Za-z_.]*(?:Error|Exception|Warning)): (.+)$", ln)
        if m and not ln.startswith(("Error: Python: Traceback",)):
            return "%s: %s" % (m.group(1), m.group(2))
    lines = [ln for ln in lines if not ln.startswith(("Location:", "File ", "Traceback"))]
    return lines[-1] if lines else ""


def _files(paths):
    """Diffeomorphic wants one folder and file names in it."""
    by_dir = {}
    for p in paths:
        by_dir.setdefault(os.path.dirname(p), []).append(os.path.basename(p))
    return by_dir


def set_content_dirs(dirs):
    """Point Diffeomorphic at the DAZ libraries for this Blender session (not saved)."""
    mod = ensure_diffeo()
    have = list(mod.get_global_setting("contentDirs") or [])
    norm = {os.path.normcase(os.path.normpath(d)) for d in have}
    for d in dirs:
        if os.path.normcase(os.path.normpath(d)) not in norm:
            have.append(d.replace("\\", "/"))
    mod.set_global_setting("contentDirs", have)


# ------------------------------------------------------------------ finding the character
def find_rig(context, name=""):
    if name and name in bpy.data.objects:
        ob = bpy.data.objects[name]
        return ob if ob.type == "ARMATURE" else (ob.parent if ob.parent and ob.parent.type == "ARMATURE" else ob)
    ob = context.object
    if ob is not None:
        if ob.type == "ARMATURE":
            return ob
        if ob.parent is not None and ob.parent.type == "ARMATURE":
            return ob.parent
    rigs = [o for o in context.scene.objects if o.type == "ARMATURE"]
    return rigs[0] if rigs else None


def main_mesh(rig):
    kids = [o for o in (rig.children if rig else []) if o.type == "MESH"]
    return max(kids, key=lambda o: len(o.data.vertices)) if kids else None


def _activate(context, ob):
    for o in context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    context.view_layer.objects.active = ob


# ------------------------------------------------------------------ import a figure / scene
def import_figure(path, context, fit=""):
    """Easy Import a .duf. Fitting uses the .dbz next to it (written by Diffeomorphic's
    'Export To Blender' script in DAZ) if there is one, else 'Morphed' fitting."""
    if not os.path.isfile(path):
        raise TransferError("File not found: %s" % path)
    if not fit:
        fit = "DBZFILE" if os.path.isfile(os.path.splitext(path)[0] + ".dbz") else "MORPHED"
    before = set(bpy.data.objects)
    kw = dict(files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path), fitMeshes=fit)
    try:
        _run("easy_import_daz", **kw)
    except TransferError as e:
        if "fitMeshes" in str(e):
            kw.pop("fitMeshes")
            _run("easy_import_daz", **kw)
        else:
            raise
    new = [o for o in bpy.data.objects if o not in before]
    if not new:
        raise TransferError("Diffeomorphic imported nothing from %s" % os.path.basename(path))
    rigs = [o for o in new if o.type == "ARMATURE"]
    meshes = [o for o in new if o.type == "MESH"]
    return {"rig": rigs[0] if rigs else None, "meshes": meshes, "fit": fit,
            "message": "Imported %s (%d objects, fitting: %s)" % (os.path.basename(path), len(new), fit.lower())}


# ------------------------------------------------------------------ checks
def _mesh_positions(ob, context):
    dg = context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        return [v.co.copy() for v in me.vertices]
    finally:
        ev.to_mesh_clear()


def _moved(a, b, eps=1e-6):
    n = 0
    for p, q in zip(a, b):
        if (p - q).length > eps:
            n += 1
    return n


def _bone_state(rig):
    return {pb.name: (tuple(pb.rotation_quaternion), tuple(pb.rotation_euler), tuple(pb.location))
            for pb in rig.pose.bones} if rig else {}


def _refresh_drivers(*ids):
    """Drivers made inside an operator are only evaluated after Blender rebuilds its
    dependency graph; touching each driver's expression forces that."""
    for idb in ids:
        ad = getattr(idb, "animation_data", None) if idb is not None else None
        for fc in (ad.drivers if ad else []):
            try:
                fc.driver.expression = fc.driver.expression
            except Exception:
                pass


def _rig_props(rig):
    return set(rig.keys()) if rig else set()


def _images_ok(meshes):
    total, missing = 0, []
    for ob in meshes:
        for slot in ob.material_slots:
            mat = slot.material
            if not mat or not mat.node_tree:
                continue
            for n in mat.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image is not None:
                    total += 1
                    fp = bpy.path.abspath(n.image.filepath)
                    if not n.image.packed_file and fp and not os.path.exists(fp):
                        missing.append(os.path.basename(fp))
    return total, missing


# ------------------------------------------------------------------ apply one modification
def apply_mod(mod, context, rig=None, value=None):
    """Apply one AssetLoom compatibility item to a Diffeomorphic character and check it.

    mod: {"kind": morph|dial|shape|character|pose|animation|expression|material|wearable,
          "path": file, "id": morph id, "value": 0..1}
    Returns {"ok": bool, "message": str, "detail": {...}}."""
    kind = mod.get("kind", "")
    path = mod.get("path", "")
    if not os.path.isfile(path):
        return {"ok": False, "message": "File not found: %s" % path}
    rig = rig or find_rig(context, mod.get("rig", ""))
    if kind in ("wearable", "figure", "scene"):
        before = set(bpy.data.objects)
        try:
            r = import_figure(path, context)
        except TransferError as e:
            return {"ok": False, "message": str(e)}
        new = [o for o in bpy.data.objects if o not in before]
        if rig is not None:
            note = " Diffeomorphic can't conform clothing to a morphed character by itself: for a perfect fit, " \
                   "dress the character in DAZ Studio and send the scene."
        else:
            note = ""
        return {"ok": True, "message": r["message"] + note, "detail": {"objects": [o.name for o in new]}}
    if rig is None:
        return {"ok": False, "message": "No DAZ character in the Blender scene: send the figure first."}
    mesh = main_mesh(rig)
    if kind in ("morph", "dial", "shape", "character"):
        return _apply_morphs(mod, context, rig, mesh, value)
    if kind in ("pose", "animation", "expression"):
        return _apply_pose(mod, context, rig, mesh)
    if kind == "material":
        return _apply_material(mod, context, rig, mesh)
    return {"ok": False, "message": "Blender can't take %s items through Diffeomorphic." % (kind or "these")}


def _apply_morphs(mod, context, rig, mesh, value):
    path = mod["path"]
    if path.lower().endswith(".duf"):
        # shape / character preset: Diffeomorphic loads the preset's morph values as a pose
        _activate(context, rig)
        before = _mesh_positions(mesh, context) if mesh else []
        try:
            _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path))
        except TransferError as e:
            return {"ok": False, "message": "Diffeomorphic couldn't load the preset: %s" % e}
        moved = _moved(before, _mesh_positions(mesh, context)) if mesh else 0
        ok = moved > 0
        return {"ok": ok, "message": ("Applied; %d vertices changed." % moved) if ok else
                "Loaded, but nothing changed: the morphs it dials are not imported in Blender yet "
                "(import them with the character, or apply them one by one).", "detail": {"moved": moved}}
    _activate(context, mesh or rig)
    props_before = _rig_props(rig)
    keys_before = set(mesh.data.shape_keys.key_blocks.keys()) if mesh and mesh.data.shape_keys else set()
    try:
        ret = _run("import_custom_morphs", files=[{"name": os.path.basename(path)}],
                   directory=os.path.dirname(path), treatHD="CREATE")
    except TransferError as e:
        return {"ok": False, "message": "Diffeomorphic refused it: %s" % e}
    keys_after = set(mesh.data.shape_keys.key_blocks.keys()) if mesh and mesh.data.shape_keys else set()
    new_keys = sorted(keys_after - keys_before)
    new_props = sorted(_rig_props(rig) - props_before)
    prop = None
    try:
        canon = diffeo().get_canonical_filepath(path)
        prop = ret.get(canon) or ret.get(canon.lower() if canon else "")
    except Exception:
        pass
    prop = prop or (new_props[0] if new_props else None) or mod.get("id")
    if not new_keys and not new_props and prop not in rig.keys():
        return {"ok": False, "message": "Diffeomorphic finished but made no shape key or slider for it."}
    v = 1.0 if value is None else float(value)
    _refresh_drivers(rig, mesh.data.shape_keys if mesh else None, mesh)
    context.view_layer.update()
    before = _mesh_positions(mesh, context) if mesh else []
    moved = 0
    if prop and prop in rig.keys():
        rig[prop] = v
        rig.update_tag()
        _refresh_drivers(rig, mesh.data.shape_keys if mesh else None, mesh)
        context.view_layer.update()
        moved = _moved(before, _mesh_positions(mesh, context)) if mesh else 0
    elif new_keys and mesh:
        kb = mesh.data.shape_keys.key_blocks[new_keys[0]]
        kb.value = v
        context.view_layer.update()
        moved = _moved(before, _mesh_positions(mesh, context))
    detail = {"shape_keys": new_keys, "sliders": new_props, "slider": prop, "moved": moved}
    if mod.get("kind") == "dial" and not moved:
        return {"ok": True, "message": "Slider '%s' arrived (it drives other morphs or bones)." % prop, "detail": detail}
    if not moved:
        return {"ok": False, "message": "The slider arrived but moving it changed no vertices.", "detail": detail}
    return {"ok": True, "message": "Arrived as slider '%s'; at %d%% it moves %d vertices." % (prop, round(v * 100), moved),
            "detail": detail}


def _apply_pose(mod, context, rig, mesh):
    path = mod["path"]
    _activate(context, rig)
    before = _bone_state(rig)
    vbefore = _mesh_positions(mesh, context) if mesh else []
    op = {"animation": "import_action", "expression": "import_expression"}.get(mod.get("kind"), "import_pose")
    try:
        _run(op, files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path))
    except TransferError as e:
        if op == "import_action":
            try:
                _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path))
            except TransferError as e2:
                return {"ok": False, "message": "Diffeomorphic couldn't load it: %s" % e2}
        else:
            return {"ok": False, "message": "Diffeomorphic couldn't load it: %s" % e}
    after = _bone_state(rig)
    bones = sorted(b for b in after if after[b] != before.get(b))
    moved = _moved(vbefore, _mesh_positions(mesh, context)) if mesh else 0
    frames = ""
    if rig.animation_data and rig.animation_data.action:
        fr = rig.animation_data.action.frame_range
        frames = " over frames %d-%d" % (fr[0], fr[1])
    ok = bool(bones) or moved > 0
    return {"ok": ok, "message": ("Posed %d bones%s." % (len(bones), frames)) if bones else
            ("Changed the face (%d vertices)." % moved if moved else "Loaded, but no bone or vertex moved."),
            "detail": {"bones": bones[:50], "moved": moved}}


def _apply_material(mod, context, rig, mesh):
    path = mod["path"]
    meshes = [o for o in rig.children if o.type == "MESH"]
    if not meshes:
        return {"ok": False, "message": "The character has no meshes to put the material on."}
    def sig(o):
        out = []
        for s in o.material_slots:
            m = s.material
            imgs = sorted(n.image.filepath for n in (m.node_tree.nodes if m and m.node_tree else [])
                          if n.type == "TEX_IMAGE" and n.image) if m else []
            vals = [tuple(i.default_value) if hasattr(i.default_value, "__len__") else i.default_value
                    for n in (m.node_tree.nodes if m and m.node_tree else []) for i in n.inputs
                    if i.is_linked is False and hasattr(i, "default_value")][:200] if m else []
            out.append((m.name if m else "", tuple(imgs), repr(vals)))
        return out
    names_before = {o.name: sig(o) for o in meshes}
    errors = []
    for ob in meshes:
        _activate(context, ob)
        try:
            _run("import_daz_materials", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path))
        except TransferError as e:
            errors.append(str(e))
    changed = [o.name for o in meshes if sig(o) != names_before[o.name]]
    total, missing = _images_ok(meshes)
    if not changed:
        return {"ok": False, "message": "No material changed%s." % (": " + errors[0] if errors else "")}
    msg = "Materials changed on %s; %d image textures" % (", ".join(changed[:3]), total)
    if missing:
        msg += ", %d missing (%s)" % (len(missing), ", ".join(missing[:3]))
    return {"ok": not missing, "message": msg + ".", "detail": {"changed": changed, "missing_images": missing}}
