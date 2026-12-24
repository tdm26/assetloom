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


def _run(op_name, selection=None, **kw):
    """Run a daz.* operator; raise TransferError with Diffeomorphic's own message on failure.
    ``selection``: the names an operator should work on (it asks in a window otherwise)."""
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
        if selection is not None:
            mod.set_selection(list(selection))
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


def _figure_file(ob):
    """The .dsf in the DAZ library an imported object comes from, or ""."""
    try:
        return sys.modules[diffeo().__name__ + ".utils"].dazRna(ob).DazUrl.split("#")[0].lower()
    except (AttributeError, KeyError):
        return ""


def main_mesh(rig):
    """The character's body. Hair and clothing can have more vertices than the body, so the mesh
    from the character's own file comes first."""
    kids = [o for o in (rig.children if rig else []) if o.type == "MESH"]
    own = _figure_file(rig) if rig else ""
    kids = [o for o in kids if own and _figure_file(o) == own] or kids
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
    return {"rig": rigs[0] if rigs else None, "rigs": rigs, "meshes": meshes, "fit": fit,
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


# ------------------------------------------------------------------ Send to Blender
_KINDS = {"wearable": "wearable", "preset_wearables": "wearable", "preset_wearable": "wearable",
          "preset_pose": "pose", "preset_hierarchical_pose": "pose", "preset_animation": "animation",
          "preset_material": "material", "preset_hierarchical_material": "material", "preset_shape": "shape"}


def _read_duf(path):
    import gzip
    import json
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return json.loads(data.decode("utf-8-sig", "replace"))


def duf_kind(path):
    """What the file is for, from the asset type written in it: "wearable", "pose", "animation",
    "material", "shape", or "" for figures, props, scenes and files that can't be read."""
    try:
        doc = _read_duf(path)
        kind = (doc.get("asset_info") or {}).get("type", "").lower()
        if kind == "figure":                 # clothing is often saved as a figure that is worn
            nodes = (doc.get("scene") or {}).get("nodes") or []
            return "wearable" if nodes and nodes[0].get("conform_target") else ""
        if kind in ("preset_pose", "preset_hierarchical_pose"):
            keys = [a.get("keys") or () for a in (doc.get("scene") or {}).get("animations") or ()]
            return "animation" if any(len(k) > 1 for k in keys) else "pose"
        return _KINDS.get(kind, "")
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return ""


def _import_with_joints(path, context, dirs):
    """Import, and give each character its joint corrections (``dirs``: the DAZ libraries, None: don't).
    Props and figures without such morphs are left as they are."""
    r = import_figure(path, context)
    n = 0
    for rig in r["rigs"] if dirs is not None else ():
        try:
            n += add_sliders(context, rig, "JOINTS", dirs)
        except TransferError as e:
            print("AssetLoom: no joint corrections for %s: %s" % (rig.name, e))
    return r["message"] + (", with joint corrections" if n else "")


def send(path, context, dirs=None):
    """Send to Blender: clothing, poses, expressions and materials go on the character in the scene
    (the selected one, else the first); everything else is imported. Returns the message."""
    kind = duf_kind(path)
    rig = find_rig(context) if kind else None
    if rig is None or rig.type != "ARMATURE":
        if kind in ("pose", "animation", "material", "shape"):
            raise TransferError("This goes on a DAZ character, and there is none in the Blender scene: send the "
                                "figure first.")
        return _import_with_joints(path, context, dirs)
    r = apply_mod({"kind": kind, "path": path}, context, rig=rig)
    if not r["ok"] and not (r.get("detail") or {}).get("objects"):
        raise TransferError(r["message"])
    return r["message"]                       # imported but not put on: the message says why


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
        detail = {"objects": [o.name for o in new]}
        if kind != "wearable":
            return {"ok": True, "message": r["message"], "detail": detail}
        if rig is None:
            return {"ok": True, "message": r["message"] + " There is no DAZ character in the scene to wear it.",
                    "detail": detail}
        try:
            worn = wear(context, rig, new)
        except (TransferError, RuntimeError, ReferenceError) as e:
            return {"ok": False, "message": "Imported, but it couldn't be put on %s: %s" % (rig.name, e),
                    "detail": detail}
        detail.update(worn)
        detail["objects"] = worn["meshes"] or detail["objects"]
        return {"ok": worn["worn"], "message": worn["message"], "detail": detail}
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


def _body_keys(mesh):
    """The character's shape keys, without the base shape."""
    keys = mesh.data.shape_keys if mesh else None
    return [k.name for k in keys.key_blocks if k != keys.reference_key] if keys else []


def _original_shape(rig, count):
    """The figure's own vertices, before any morph, from its file in the DAZ library; None when the
    file isn't found or the mesh was changed since (geografts merged, another resolution)."""
    from urllib.parse import unquote
    mod = diffeo()
    try:
        utils = sys.modules[mod.__name__ + ".utils"]
        url = unquote(utils.dazRna(rig).DazUrl).split("#")[0].lstrip("/")
        for folder in mod.get_global_setting("contentDirs") or []:
            path = os.path.join(folder, *url.split("/"))
            if url and os.path.isfile(path):
                for g in _read_duf(path).get("geometry_library") or ():
                    v = g.get("vertices") or {}
                    if v.get("count") == count == len(v.get("values") or ()):
                        return [utils.d2b(x) for x in v["values"]]
                return None
    except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError):
        pass
    return None


def _fit_to_shape(rig, body, meshes):
    """A character from DAZ Studio often has its body shape in the mesh itself, without a slider,
    and clothing arrives in the size of the figure's original shape. Moves each clothing vertex the
    way the skin nearest to it differs from the original. Returns True when it changed the
    clothing, False when there was nothing to do, None when the original shape isn't known."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform
    keys = body.data.shape_keys
    now = [v.co.copy() for v in (keys.reference_key.data if keys else body.data.vertices)]
    was = _original_shape(rig, len(now))
    if was is None:
        return None
    if max((a - b).length for a, b in zip(now, was)) < 0.0005 * max(1e-9, max(v.length for v in was)):
        return False
    tris = []
    for p in body.data.polygons:
        v = p.vertices
        tris += [(v[0], v[i], v[i + 1]) for i in range(1, len(v) - 1)]
    tree = BVHTree.FromPolygons(was, tris, all_triangles=True)
    for ob in meshes:
        okeys = ob.data.shape_keys
        base = [v.co.copy() for v in (okeys.reference_key.data if okeys else ob.data.vertices)]
        move = []
        for co in base:
            at, _normal, tri, _dist = tree.find_nearest(co)
            if tri is None:
                move.append(Vector((0, 0, 0)))
                continue
            a, b, c = tris[tri]
            move.append(barycentric_transform(at, was[a], was[b], was[c], now[a], now[b], now[c]) - at)
        for block in (okeys.key_blocks if okeys else ()):
            for v, m in zip(block.data, move):
                v.co += m
        for v, co, m in zip(ob.data.vertices, base, move):
            v.co = co + m
        ob.data.update()
    return True


def wear(context, rig, new):
    """Put newly imported clothing or hair on a character that is in the scene: its shape follows
    the character's morphs, and its bones become the character's, so it follows every pose.
    Nothing else in the scene is changed. ``new``: the imported objects.
    Returns {"worn", "message", "meshes", "keys"}."""
    body = main_mesh(rig)
    rigs = [o for o in new if o.type == "ARMATURE"]
    meshes = [o for o in new if o.type == "MESH"]
    names = [o.name for o in meshes]
    have = set(rig.data.bones.keys())
    for r in rigs:
        own = set(r.data.bones.keys())
        same = len(own & have)
        # made for another figure (Genesis 8 clothing, Genesis 9 character): only a few names agree
        if own and same < 20 and same * 2 < len(own):
            return {"worn": False, "meshes": names, "keys": 0, "message":
                    "Imported, but not put on %s: it is made for another figure (%d of its %d bones match). Fit it "
                    "to this figure in DAZ Studio and send the scene." % (rig.name, same, len(own))}
    if not rigs:
        return {"worn": False, "meshes": names, "keys": 0,
                "message": "Imported, but it has no bones, so it can't follow %s. Parent it to a bone by hand." % rig.name}
    # Merging works on every visible rig below the character: keep ones that were there out of it
    others = [o for o in rig.children_recursive if o.type == "ARMATURE" and o not in new and not o.hide_get()]
    rig_names, keys, note = [o.name for o in rigs], 0, ""
    for o in others:
        o.hide_set(True)
    try:
        for r in rigs:
            if r.parent is None or r.parent not in new:
                r.parent = rig
                r.parent_type = "OBJECT"
                r.matrix_parent_inverse.identity()
                r.matrix_basis.identity()
        context.view_layer.update()
        shapes, fitted = _body_keys(body), None
        if body is not None:
            fitted = _fit_to_shape(rig, body, meshes)
        if shapes:
            _activate(context, body)
            for o in meshes:
                o.select_set(True)
            try:
                _run("transfer_shapekeys", selection=shapes)
            except TransferError as e:
                note = " Its shape doesn't follow the character's morphs: %s" % e
            keys = max([len(_body_keys(o)) for o in meshes] or [0])
        _activate(context, rig)
        _run("merge_rigs")
        left = [n for n in rig_names if n in bpy.data.objects]      # merged rigs are gone
    finally:
        for o in others:
            o.hide_set(False)
        _activate(context, rig)                  # the next item goes on the same character
    if left:
        raise TransferError("Diffeomorphic kept its bones apart from the character's.")
    _refresh_drivers(rig, *[o.data.shape_keys for o in meshes if o.data.shape_keys])
    context.view_layer.update()
    msg = "%s is on %s and follows its poses" % (names[0] if len(names) == 1 else "The clothing", rig.name)
    msg += " and %d of its morphs." % keys if keys else "."
    if fitted:
        note = " It was fitted to the character's own body shape." + note
    elif fitted is None:
        note += " The figure's original shape couldn't be compared, so clothing for a changed body may not fit: " \
                "dress it in DAZ Studio and send the scene then."
    return {"worn": True, "message": msg + note, "meshes": names, "keys": keys}


def _apply_morphs(mod, context, rig, mesh, value):
    path = mod["path"]
    if path.lower().endswith(".duf"):
        # shape / character preset: Diffeomorphic loads the preset's morph values as a pose
        _activate(context, rig)
        before = _mesh_positions(mesh, context) if mesh else []
        try:
            _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path),
                 useClearMorphs=False)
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
    if not moved and not v:
        return {"ok": True, "message": "Slider '%s' is at 0%%." % prop, "detail": detail}
    if not moved:
        return {"ok": False, "message": "The slider arrived but moving it changed no vertices.", "detail": detail}
    return {"ok": True, "message": "Arrived as slider '%s'; at %d%% it moves %d vertices." % (prop, round(v * 100), moved),
            "detail": detail}


# DAZ's own morphs that Diffeomorphic can load in one go, by what they are for. A figure takes
# the ones made for its generation; the others are passed over.
SLIDERS = {"FACE": ("useHead", "useUnits", "useVisemes", "useExpressions", "useFacs", "useFacsexpr"),
           "JOINTS": ("useJcms", "useFlexions", "useMasculine", "useFeminine")}


def _morphs_on(rig):
    """(names of the character's sliders, names of its shape keys)"""
    keys = set()
    for ob in rig.children_recursive:
        if ob.type == "MESH" and ob.data.shape_keys:
            keys |= set(ob.data.shape_keys.key_blocks.keys())
    return _rig_props(rig), keys


def parked_roots(library):
    """Morph packs that were parked for a faster DAZ Studio (assetloom/morphpacks.py) keep the
    library's layout in a vault folder beside it: <vault>/<Figure>/Library_001/data/..."""
    import glob
    vault = os.path.join(os.path.dirname(os.path.normpath(library)), "SmartMorphLoader_Disabled")
    return [os.path.dirname(d) for d in sorted(glob.glob(os.path.join(glob.escape(vault), "*", "Library_*", "data")))]


def add_sliders(context, rig, what, dirs=()):
    """Load the face sliders or the joint corrections of a character. ``dirs``: the DAZ libraries.
    Parked morphs are read where they are. Returns how many morphs arrived."""
    mesh = main_mesh(rig)
    if mesh is None:
        raise TransferError("%s has no body mesh." % rig.name)
    mod = ensure_diffeo()
    set_content_dirs(dirs)
    usual = list(mod.get_global_setting("contentDirs") or [])
    set_content_dirs([p for d in dirs for p in parked_roots(d)])

    def look_again():                        # Diffeomorphic remembers the morph files it found before
        try:
            sys.modules[diffeo().__name__ + ".morphing"].MP.setupMorphPaths(True)
        except (AttributeError, KeyError):
            pass
    look_again()
    was, active = _morphs_on(rig), context.view_layer.objects.active
    picked = [o for o in context.view_layer.objects if o.select_get()]
    _activate(context, rig)
    try:
        _run("import_standard_morphs", ignoreHdMorphs=True, **{k: True for k in SLIDERS[what]})
    finally:
        mod.set_global_setting("contentDirs", usual)
        look_again()
        for o in context.view_layer.objects:
            o.select_set(o in picked)
        context.view_layer.objects.active = active
    _refresh_drivers(rig, rig.data, *[o.data.shape_keys for o in rig.children_recursive
                                      if o.type == "MESH" and o.data.shape_keys])
    return max(len(now - before) for now, before in zip(_morphs_on(rig), was))    # a morph can be both


def _apply_pose(mod, context, rig, mesh):
    path = mod["path"]
    _activate(context, rig)
    before = _bone_state(rig)
    vbefore = _mesh_positions(mesh, context) if mesh else []
    op = {"animation": "import_action", "expression": "import_expression"}.get(mod.get("kind"), "import_pose")
    try:
        # (by default Diffeomorphic first sets every shape slider of the character to zero)
        _run(op, files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path), useClearMorphs=False)
    except TransferError as e:
        if op == "import_action":
            try:
                _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path),
                     useClearMorphs=False)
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


def _surface(name):
    """A surface name without the "-1" DAZ or the ".001" Blender adds to it, in small letters."""
    import re
    from urllib.parse import unquote
    return re.sub(r"(-\d+|\.\d+)+$", "", unquote(name or "")).lower()


def preset_surfaces(path):
    """The surfaces a material preset changes; empty when the file doesn't say."""
    import re
    out = set()
    try:
        scene = _read_duf(path).get("scene") or {}
        for m in scene.get("materials") or ():
            out.update(_surface(g) for g in (m.get("groups") or [m.get("id")]) if g)
        for a in scene.get("animations") or ():
            m = re.search(r"#materials/([^:]+):", a.get("url") or "")
            if m:
                out.add(_surface(m.group(1)))
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return set()
    return out


def _surfaces(mesh):
    """{surface name: its number} of a mesh Diffeomorphic made."""
    try:
        utils = sys.modules[diffeo().__name__ + ".utils"]
        return {_surface(k): g.a for k, g in utils.dazRna(mesh.data).DazMaterialGroup.items()}
    except (AttributeError, KeyError):
        return {}


def _meshes_for(meshes, names, active):
    """The meshes a preset is made for. Clothing and body can share a surface name ("Body"): each
    surface goes to the mesh that has most of the preset's surfaces, or to the selected mesh."""
    has = {o: names & set(_surfaces(o)) for o in meshes}
    if active in has and has[active]:
        return [active]
    out = []
    for n in names:
        most = max([len(v) for v in has.values() if n in v] or [0])
        out += [o for o in meshes if n in has[o] and len(has[o]) == most and o not in out]
    return out or list(meshes)


def _old_look(mesh):
    """Which material each surface has now: {surface number: material}, or None."""
    attr = mesh.data.attributes.get("DazMaterialGroup")
    if attr is None or len(attr.data) != len(mesh.data.polygons):
        return None
    mats, out = list(mesh.data.materials), {}
    for p, a in zip(mesh.data.polygons, attr.data):
        if a.value not in out and p.material_index < len(mats):
            out[a.value] = mats[p.material_index]
    return out


def _keep_other_surfaces(mesh, old, made):
    """Diffeomorphic empties the material list before it loads a preset, and fills it in the
    preset's order: surfaces the preset says nothing about lose their material, and one of its own
    can take another's place. Puts every material on its own surface.
    ``old``: see _old_look. ``made``: the materials the preset brought."""
    number = _surfaces(mesh)
    new = {number[_surface(m.name)]: m for m in made if _surface(m.name) in number}
    if not new:
        return
    slots = {**old, **new}
    mesh.data.materials.clear()
    place = {}
    for n in sorted(slots):
        place[n] = len(place)
        mesh.data.materials.append(slots[n])
    for p, a in zip(mesh.data.polygons, mesh.data.attributes["DazMaterialGroup"].data):
        p.material_index = place.get(a.value, 0)


def _apply_material(mod, context, rig, mesh):
    path = mod["path"]
    meshes = [o for o in rig.children if o.type == "MESH"]
    if not meshes:
        return {"ok": False, "message": "The character has no meshes to put the material on."}
    names = preset_surfaces(path)
    if names:
        meshes = _meshes_for(meshes, names, context.object)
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
        old, had = _old_look(ob), set(bpy.data.materials)
        _activate(context, ob)
        try:
            _run("import_daz_materials", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path))
        except TransferError as e:
            errors.append(str(e))
        if old:
            _keep_other_surfaces(ob, old, [m for m in bpy.data.materials if m not in had])
    changed = [o.name for o in meshes if sig(o) != names_before[o.name]]
    total, missing = _images_ok(meshes)
    if not changed:
        return {"ok": False, "message": "No material changed%s." % (": " + errors[0] if errors else "")}
    msg = "Materials changed on %s; %d image textures" % (", ".join(changed[:3]), total)
    if missing:
        msg += ", %d missing (%s)" % (len(missing), ", ".join(missing[:3]))
    return {"ok": not missing, "message": msg + ".", "detail": {"changed": changed, "missing_images": missing}}
