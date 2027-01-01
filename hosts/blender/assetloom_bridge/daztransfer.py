"""DAZ -> Blender through the Diffeomorphic DAZ Importer, with checks that the result arrived.

Used by the add-on's job queue (apply a morph, pose, material ... to the character in the
open scene) and by ``assetloom_verify.py`` (AssetLoom's background check: a hidden Blender
imports the figure, applies each item and reports what really changed).

Diffeomorphic operators always return FINISHED, even when they fail; the error is in
``import_daz.get_error_message()``. So every step here looks at that message *and* at the
scene (new shape keys, moved vertices, rotated bones, image textures) before it reports
success.
"""
import contextlib
import functools
import json
import os
import re
import sys
import time
import traceback

import bpy


class TransferError(RuntimeError):
    pass


def _beside(name):
    """Another file of this add-on. assetloom_verify.py and render_thumbs.py load this one by itself."""
    if __package__:
        import importlib
        return importlib.import_module("." + name, __package__)
    known = sys.modules.get("assetloom_" + name)
    if known is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "assetloom_" + name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
        known = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(known)
        sys.modules["assetloom_" + name] = known
    return known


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


@contextlib.contextmanager
def _read_once(mod, keep=3, least=1000000):
    """While one operation runs, Diffeomorphic gets a big file it asks for again from memory. It reads
    an item's file anew for every shape that is stored inside it, a dozen times for some hair."""
    loader = getattr(sys.modules.get(getattr(mod, "__name__", "") + ".load_json"), "JL", None)
    load, held = getattr(loader, "load", None), {}
    if load is None or "load" in vars(loader):          # another version, or already inside an operation
        yield
        return

    def once(filepath, *a, **kw):
        try:
            seen = os.stat(filepath)
        except (OSError, TypeError, ValueError):
            return load(filepath, *a, **kw)
        if seen.st_size < least:
            return load(filepath, *a, **kw)
        key = (filepath, seen.st_mtime_ns, seen.st_size)
        struct = held.pop(key, None) or load(filepath, *a, **kw)
        if struct:                                      # one that could not be read is tried again
            held[key] = struct
            if len(held) > keep:
                del held[next(iter(held))]              # the one asked for longest ago
        return struct
    loader.load = once
    try:
        yield
    finally:
        del loader.load


@contextlib.contextmanager
def _boneless(mod):
    """A shape that is stored for a part without bones (a zipper, a logo) can ask for a turned bone. Diffeomorphic
    stops there with an error, and the whole garment is lost. It gets "no rig" for such a part, which it knows."""
    formula = getattr(sys.modules.get(getattr(mod, "__name__", "") + ".formula"), "Formula", None)
    stage = vars(formula).get("evalStage") if formula else None
    if stage is None or getattr(stage, "assetloom", False):
        yield
        return

    def steady(self, formula_, expr, rig, mesh):
        return stage(self, formula_, expr, rig if getattr(rig, "pose", None) else None, mesh)
    steady.assetloom = True
    formula.evalStage = steady
    try:
        yield
    finally:
        formula.evalStage = stage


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
    # an older Diffeomorphic does not know these options, and Blender then refuses the whole call
    for name in ("useClearMorphs", "fps", "lastFrame"):
        if name in kw and name not in op.get_rna_type().properties:
            del kw[name]
    try:
        mod.clear_selection()
        if selection is not None:
            mod.set_selection(list(selection))
    except Exception:
        pass
    try:
        with _read_once(mod), _boneless(mod):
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


def studio_folders(programs=None):
    """DAZ Studio's own program folders, the newest first. Paths like /resources/x.hdr (its default HDRI, some
    textures) are in there and not in a library."""
    import glob
    for base in programs or [os.environ.get("ProgramFiles") or "", os.environ.get("ProgramW6432") or "", "/Applications"]:
        found = [os.path.dirname(d) for d in glob.glob(os.path.join(glob.escape(base), "DAZ 3D", "DAZStudio*", "resources"))]
        if base and found:
            return sorted(found, reverse=True)
    return []


def set_content_dirs(dirs):
    """Point Diffeomorphic at the DAZ libraries for this Blender session (not saved)."""
    mod = ensure_diffeo()
    have = list(mod.get_global_setting("contentDirs") or [])
    norm = {os.path.normcase(os.path.normpath(d)) for d in have}
    for d in [*dirs, *studio_folders()]:
        if os.path.normcase(os.path.normpath(d)) not in norm:
            have.append(d.replace("\\", "/"))
    mod.set_global_setting("contentDirs", have)


# ------------------------------------------------------------------ finding the character
THING = "assetloom_thing"          # on the bones of a chair, car or weapon: they wear nothing and take no person's pose
_last = {"rig": ""}                # who the last send was for


def _rig_of(ob):
    if ob is None:
        return None
    return ob if ob.type == "ARMATURE" else ob.parent if ob.parent and ob.parent.type == "ARMATURE" else None


def _note_person(context):
    """The pieces of an outfit come one after another, and a prop in between becomes the active object: the rest
    still goes on the one who is being dressed."""
    rig = _rig_of(context.object)
    if rig is not None and not rig.get(THING):
        _last["rig"] = rig.name


def find_rig(context, name="", thing=False):
    """The character to work on: the active one, else the last one something was sent to, else the first.
    ``thing``: the bones of an active prop will do too, as for a chair's own poses."""
    if name and name in bpy.data.objects:
        ob = bpy.data.objects[name]
        return ob if ob.type == "ARMATURE" else (ob.parent if ob.parent and ob.parent.type == "ARMATURE" else ob)
    rig = _rig_of(context.object)
    if rig is not None and (thing or not rig.get(THING)):
        return rig
    rigs = [o for o in context.scene.objects if o.type == "ARMATURE" and (thing or not o.get(THING))]
    return next((o for o in rigs if o.name == _last["rig"]), rigs[0] if rigs else None)


def _daz_file(ob):
    """The .dsf in the DAZ library an imported object comes from, as the library writes it, or ""."""
    try:
        return sys.modules[diffeo().__name__ + ".utils"].dazRna(ob).DazUrl.split("#")[0]
    except (AttributeError, KeyError):
        return ""


def _figure_file(ob):
    """The same in lower case, to compare."""
    return _daz_file(ob).lower()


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
def _skin_for(ob):
    """For hair that no bone moves: a function that gives the weights of the character's skin at some places. DAZ Studio
    hangs such hair on the skin itself. None when it has bones, or nobody wears it."""
    rig = ob.parent
    body = main_mesh(rig) if rig is not None and rig.type == "ARMATURE" else None
    if body is None or body == ob or any(g.name in rig.data.bones for g in ob.vertex_groups):
        return None

    def weights(places):
        from mathutils import Vector
        from mathutils.bvhtree import BVHTree
        keys = body.data.shape_keys
        now = [v.co for v in (keys.reference_key.data if keys else body.data.vertices)]
        faces = [p.vertices[:] for p in body.data.polygons]
        tree, bones = BVHTree.FromPolygons(now, faces), {g.index: g.name for g in body.vertex_groups if g.name in rig.data.bones}
        for place in places:
            at, _normal, face, _far = tree.find_nearest(Vector(place))
            out, total = {}, 0
            for v in faces[face]:
                near = 1 / ((now[v] - at).length + 1e-6)
                for g in body.data.vertices[v].groups:
                    if g.group in bones and g.weight > 0:
                        out[bones[g.group]] = out.get(bones[g.group], 0) + near * g.weight
                        total += near * g.weight
            yield {k: w / total for k, w in out.items() if w > .01 * total}
    return weights


def grow_hair(context):
    """Give hair that came as bare lines its thickness and color, see dazhair."""
    dazhair = _beside("dazhair")
    for ob in context.scene.objects:
        if not dazhair.is_lines(ob) or ob.get(dazhair.HAIR) or not ob.get(LOOK):
            continue
        try:
            doc, file = _read_duf(json.loads(ob[LOOK])[0][0]), _data_file(_figure_file(ob))
            shapes = (_read_url(_daz_file(ob)) or {}).get("geometry_library") or ()
            shape = next((g for g in shapes if (g.get("polyline_list") or {}).get("values")
                          and g["vertices"]["count"] == len(ob.data.vertices)), None)
            dazhair.grow(ob, dazhair.only(doc, file, _data_file), _read_url, shape, _library_file, _skin_for(ob))
        except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError, IndexError) as e:
            print("AssetLoom: %s stays as lines: %r" % (ob.name, e))


def import_figure(path, context, fit=""):
    """Easy Import a .duf. Fitting uses the .dbz next to it (written by Diffeomorphic's
    'Export To Blender' script in DAZ) if there is one, else 'Morphed' fitting."""
    if not os.path.isfile(path):
        raise TransferError("File not found: %s" % path)
    if not fit:
        fit = "DBZFILE" if os.path.isfile(os.path.splitext(path)[0] + ".dbz") else "MORPHED"
    before, note = set(bpy.data.objects), ""
    kw = dict(files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path), fitMeshes=fit)
    try:
        try:
            _run("easy_import_daz", **kw)
        except TransferError as e:
            if "fitMeshes" not in str(e):
                raise
            kw.pop("fitMeshes")
            _run("easy_import_daz", **kw)
    except TransferError as e:
        if not REMARK.match(str(e)) or not any(o.type != "EMPTY" for o in bpy.data.objects if o not in before):
            raise
        note = _not_there(str(e))
    new = [o for o in bpy.data.objects if o not in before]
    if not new:
        raise TransferError("Diffeomorphic imported nothing from %s" % os.path.basename(path))
    rigs = [o for o in new if o.type == "ARMATURE"]
    meshes = [o for o in new if o.type == "MESH"]
    for o in meshes:
        o[LOOK] = json.dumps([[path, None]])
    return {"rig": rigs[0] if rigs else None, "rigs": rigs, "meshes": meshes, "fit": fit,
            "message": "Imported %s (%d objects, fitting: %s)" % (os.path.basename(path), len(new), fit.lower()) + note}


# Diffeomorphic says these when it is done, like an error. What it could build is in the scene then.
REMARK = re.compile(r"\s*(Some assets were not found|Objects with legacy skin|Invalid meshes found|Found meshes without|Found formulas for|"
                    r"Triax approximation|The following (objects|materials)|Unsupported or partially|Could not rebuild sub|Multires vertex|"
                    r"HD objects missing)")


def _not_there(remark):
    """What the user should know of such a remark: the files that are missing."""
    print("AssetLoom: Diffeomorphic said:", remark)
    part = re.match(r"\s*Some assets were not found[^\n]*\n((?:  [^\n]*(?:\n|$))*)", remark)
    names = [os.path.basename(x.strip().split("#")[0]) for x in part.group(1).splitlines() if x.strip()] if part else []
    more = re.match(r"\.\.\. and (\d+) more", part.group(1).strip().splitlines()[-1].strip()) if names else None
    names = list(dict.fromkeys(n for n in names[:-1 if more else None] if n))
    if not names:
        return ""
    n = len(names) + int(more.group(1) if more else 0)
    return ". %s not in your DAZ libraries: %s%s" % ("One of its files is" if n == 1 else "%d of its files are" % n, ", ".join(names[:3]),
                                                       "" if n < 4 else " and %d more" % (n - 3))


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
    trees = [slot.material.node_tree for ob in meshes for slot in ob.material_slots if slot.material and slot.material.node_tree]
    seen = set()
    while trees:                        # layers of makeup are in groups, also in groups inside those
        tree = trees.pop()
        for n in tree.nodes:
            if n.type == "TEX_IMAGE" and n.image is not None:
                total += 1
                fp = bpy.path.abspath(n.image.filepath)
                if not n.image.packed_file and fp and not os.path.exists(fp):
                    missing.append(os.path.basename(fp))
            elif n.type == "GROUP" and n.node_tree and n.node_tree.name not in seen:
                seen.add(n.node_tree.name)
                trees.append(n.node_tree)
    return total, missing


# ------------------------------------------------------------------ Send to Blender
_SETTINGS = ("preset_render_settings", "preset_simulation_settings")      # nothing Blender could use
_KINDS = {"wearable": "wearable", "preset_wearables": "wearable", "preset_wearable": "wearable",
          "preset_pose": "pose", "preset_hierarchical_pose": "pose", "preset_animation": "animation",
          "preset_material": "material", "preset_hierarchical_material": "material", "preset_shape": "shape",
          "preset_layered_image": "material", "preset_shader": "shader"}


def _read_duf(path):
    import gzip
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return json.loads(data.decode("utf-8-sig", "replace"))


def duf_kind(path):
    """What the file is for, from the asset type written in it: "wearable", "pose", "animation",
    "material", "shape", "parts" (shows or hides them), or "" for figures, props, scenes and files that can't be read."""
    try:
        doc = _read_duf(path)
        kind = (doc.get("asset_info") or {}).get("type", "").lower()
        if kind == "figure":                 # clothing is often saved as a figure that is worn
            nodes = (doc.get("scene") or {}).get("nodes") or []
            return "wearable" if nodes and nodes[0].get("conform_target") else ""
        if kind == "preset_properties":          # it can set anything
            urls = [a.get("url") or "" for a in (doc.get("scene") or {}).get("animations") or ()]
            if any("#materials" in u for u in urls):
                return "material"
            if any(re.search(r"/[^/#:]+:\?rotation/", u) for u in urls):
                return "pose"
            return "shape" if any(u.endswith(":?value/value") for u in urls) else "parts"
        if kind in ("preset_pose", "preset_hierarchical_pose"):
            keys = [a.get("keys") or () for a in (doc.get("scene") or {}).get("animations") or ()]
            return "animation" if any(len(k) > 1 for k in keys) else "pose"
        return "settings" if kind in _SETTINGS else _KINDS.get(kind, "")
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return ""


def _library_file(url):
    """The file a DAZ path ("data/Daz 3D/...") names in one of the content folders, or ""."""
    from urllib.parse import unquote
    parts = [p for p in unquote(url or "").replace("\\", "/").split("/") if p]
    for folder in diffeo().get_global_setting("contentDirs") or [] if parts else ():
        path = os.path.join(folder, *parts)
        if os.path.isfile(path):
            return path
    return ""


def script_parts(path):
    """Eyes, mouth, lashes, tears and brows of a Genesis 9 character. They are not in its file: a
    script adds them once DAZ Studio has loaded it, from a list in the file. [(where it goes, figure
    file, [material presets])]"""
    out = []
    try:
        for extra in (_read_duf(path).get("scene") or {}).get("extra") or ():
            parts = ((extra.get("settings") or {}).get("PostLoadAddons") or {}).get("value") or {}
            for where, part in parts.items():
                part = part.get("value") or {}
                looks = [(p.get("value") or {}).get("PresetFile") or ""
                         for p in ((part.get("Presets") or {}).get("value") or {}).values()]
                if part.get("AssetFile"):
                    out.append((where, part["AssetFile"], [p for p in looks if p]))
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return []
    return out


def add_script_parts(path, context, rig):
    """Put the parts of script_parts() on the character. Returns (how many are on, [names of those that aren't])."""
    done, failed = 0, []
    for where, url, looks in script_parts(path):
        name, file = where.split("/")[-1], _library_file(url)
        if not file:
            failed.append(name)
            continue
        before = set(bpy.data.objects)
        try:
            import_figure(file, context)
            new = [o for o in bpy.data.objects if o not in before]
            for ob in new:
                if ob.type == "MESH":
                    shape_part(rig, main_mesh(rig), ob)
            worn = wear(context, rig, new, fit=False)
            if not worn["worn"]:
                raise TransferError(worn["message"])
        except (TransferError, RuntimeError, ReferenceError) as e:
            print("AssetLoom: %s of %s: %s" % (name, rig.name, e))
            failed.append(name)
            continue
        done += 1
        for look in filter(None, map(_library_file, looks)):
            for mesh in [bpy.data.objects[n] for n in worn["meshes"] if n in bpy.data.objects]:
                _activate(context, mesh)
                _apply_material({"path": look}, context, rig, mesh)
    _activate(context, rig)
    return done, failed


def _url(ob):
    """The DAZ path of the file an imported object comes from."""
    from urllib.parse import unquote
    return unquote(sys.modules[diffeo().__name__ + ".utils"].dazRna(ob).DazUrl).split("#")[0]


def _read_url(url):
    file = _library_file(url)
    return _read_duf(file) if file else None


def _shift(ob, move):
    """Move the vertices of a mesh and of all its shape keys. ``move``: a vector for each."""
    for block in ob.data.shape_keys.key_blocks if ob.data.shape_keys else ():
        for v, m in zip(block.data, move):
            v.co += m
    for v, m in zip(ob.data.vertices, move):
        v.co += m
    ob.data.update()


def shape_part(rig, body, ob):
    """Shape the eyes, brows, clothes... that came with a character like its body. ``rig`` holds the
    dials shape_character found. Returns False when the part has a shape already."""
    dazshape = _beside("dazshape")
    utils, count = sys.modules[diffeo().__name__ + ".utils"], len(ob.data.vertices)
    plain = _original_shape(ob, count)
    if plain and max((v.co - o).length for v, o in zip(ob.data.vertices, plain)) > 1e-5:
        return False
    moves = dazshape.part_shape(_url(ob), _url(rig), _dials.get(rig.name, {}), _read_url, count)
    if moves:
        _shift(ob, [utils.d2b(moves.get(i, (0, 0, 0))) for i in range(count)])
    else:
        _fit_to_shape(rig, body, [ob], _solid(_url(ob)))
    return True


_dials = {}              # rig name -> the dials of the character that is being imported


def shape_character(path, context, r):
    """Give an imported character the shape its file asks for, see dazshape.py. ``r``: what
    import_figure returned. Its size comes last, see set_size. Returns a note for the message, or ""."""
    dazshape = _beside("dazshape")
    rig = r["rig"]
    _dials.clear()
    body = main_mesh(rig)
    if body is None or r["fit"] == "DBZFILE":    # DAZ Studio wrote the finished shape down
        return ""
    utils = sys.modules[diffeo().__name__ + ".utils"]
    count = len(body.data.vertices)
    plain = _original_shape(rig, count)
    if plain is None:                            # merged or another resolution: leave it alone
        return ""
    try:
        s = dazshape.character_shape(_read_duf(path), _url(rig), _read_url, count)
    except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError) as e:
        print("AssetLoom: the shape of %s: %r" % (rig.name, e))
        return ""
    _dials[rig.name] = s["dials"]
    r["size"] = s["scale"], utils.d2b(s["place"])
    preserved = s.get("preserve", set())
    for dial in s["dials"]:
        _file, name = dial
        if dial in preserved:
            continue
        # These dials were baked into the base mesh (or its bones). Leave graft
        # and other-mesh dials to Diffeomorphic so they still shape their owner.
        for key in (name, re.sub(r"-0x[0-9a-f]+$", "", name)):
            if isinstance(rig.get(key), (int, float)):
                rig[key] = type(rig[key])(0)
    if s["moves"]:
        keys = body.data.shape_keys
        now = keys.reference_key.data if keys else body.data.vertices
        move = [plain[i] + utils.d2b(s["moves"].get(i, (0, 0, 0))) - now[i].co for i in range(count)]
        if max(m.length for m in move) > 1e-6:
            _shift(body, move)
        for ob in r["meshes"]:                   # its eyes, brows, clothes in the same file
            if (ob != body and ob.parent is not None
                    and not dazshape.is_graft(_url(ob), _read_url)):
                # A geograft has its own topology, skin binding and AutoFollow
                # morphs. Treating it like an ordinary addon can run a second
                # body-fit over the graft after Diffeomorphic has imported it.
                shape_part(rig, body, ob)
    if s["bones"]:
        _activate(context, rig)
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            for b in rig.data.edit_bones:
                b.use_connect = False
            for b in rig.data.edit_bones:
                d = s["bones"].get(b.name.replace("(drv)", ""))
                if d:
                    d = utils.d2b(d)
                    b.head += d
                    b.tail += d
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    lost = sorted({f.rsplit("/", 1)[-1][:-4] for f in s["missing"]})
    return ", without the shape %s (its file is not in your libraries)" % ", ".join(lost[:3]) if lost else ""


def set_size(context, r):
    """The size and place a character's dials ask for. Diffeomorphic puts drivers on both."""
    rig, (scale, place) = r["rig"], r.get("size") or (1.0, None)
    if abs(scale - 1) < 1e-4 and not (place and place.length > 1e-7):
        return
    rig.update_tag()
    _refresh_drivers(rig, rig.data)
    context.view_layer.update()
    for i in range(3):
        rig.driver_remove("scale", i)
        rig.driver_remove("location", i)
    rig.scale *= scale
    rig.location += place
    context.view_layer.update()


def _import_complete(path, context, dirs, joints, thing=False):
    """Import a figure with all that DAZ Studio adds to it: the parts a script loads, and the joint
    corrections of each character when ``joints``. ``dirs``: the DAZ libraries; a character whose
    shape is in a parked morph pack gets it too. Props and figures without all that stay as they are."""
    n, note, done, failed = 0, "", 0, []
    shape = ""
    had, world = {o.name for o in bpy.data.objects if o.type == "CAMERA"}, context.scene.world
    with parked_too(dirs):
        r = import_figure(path, context)
        if r["rig"] is not None:
            try:
                shape = shape_character(path, context, r)
            except Exception:                    # an odd morph file must not cost the whole import
                traceback.print_exc()
                shape = ", but its own shape could not be worked out"
            done, failed = add_script_parts(path, context, r["rig"])
    for rig in r["rigs"] if thing else ():
        rig[THING] = True
    if r["rig"] is not None:
        note = (" with its other parts" if failed else " with its eyes, mouth and other parts") if done else ""
        if failed:
            note += ", without %s (not found, or refused by Diffeomorphic)" % ", ".join(failed).lower()
    for rig in r["rigs"]:
        hide_under(rig, [o for o in r["meshes"] if o.parent == rig])
    for rig in r["rigs"] if joints else ():
        try:
            n += add_sliders(context, rig, "JOINTS", dirs)
        except TransferError as e:
            print("AssetLoom: no joint corrections for %s: %s" % (rig.name, e))
    if r["rig"] is not None:
        set_size(context, r)
    return r["message"] + note + shape + (", with joint corrections" if n else "") + _look_through(path, context, had) + _own_light(path, context, world)


def _own_light(path, context, before):
    """The sky of a scene: Diffeomorphic only knows a picture around it. DAZ Studio's own sun and sky it makes black, and so
    a scene that is lit by them came in dark. ``before``: the world that was there."""
    scene = context.scene
    new = scene.world
    if new is before and new is not None:                       # the file didn't bring one
        return ""
    if new is not None and new.node_tree and any(
            n.type == "TEX_ENVIRONMENT" or n.type == "BACKGROUND" and (n.inputs[0].is_linked or max(n.inputs[0].default_value[:3]) > 0)
            for n in new.node_tree.nodes):
        return ""                                               # it is not black
    try:
        light = _beside("dazlight").surroundings(_read_duf(path))
        lit = bool(light and (light["sun"] or light["picture"]) and _light_with(light, path, context))
    except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError, RuntimeError):
        traceback.print_exc()
        lit = False
    if not lit and before is not None:
        scene.world = before                                    # better than darkness
    return ". It is lit by its own %s, as in DAZ Studio" % ("sun and sky" if light["sun"] else "picture of a place") if lit else ""


def _look_through(path, context, had):
    """A camera sent from DAZ becomes the scene's camera; one that comes with a set only when there is none."""
    scene = context.scene
    new = [o for o in scene.objects if o.type == "CAMERA" and o.name not in had]
    try:
        alone = (_read_duf(path).get("asset_info") or {}).get("type", "").lower() == "preset_camera"
    except (OSError, EOFError, ValueError, AttributeError):
        alone = False
    if not new or (scene.camera is not None and not alone):
        return ""
    scene.camera = new[0]
    return ". %s is the scene's camera now: press 0 on the number pad to look through it" % new[0].name


def _data_file(url):
    from urllib.parse import unquote
    return unquote(url or "").replace("\\", "/").split("#")[0].lower()


def _loads(path):
    try:
        return _dazlook().loads(_read_duf(path))
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return set()


def _in_scene(bases, context, rig):
    """The meshes in the scene that come from the library items ``bases``, or []. When there are
    several: the selected one, else those on the character ``rig``."""
    files = set()
    for b in bases:
        files |= _loads(b)
    found = [o for o in context.scene.objects if o.type == "MESH" and _data_file(_figure_file(o)) in files]
    if context.object in found:
        return [context.object]
    return [o for o in found if rig is not None and o.parent == rig] or found


def _send_material(path, context, rig, bases, person, others, dirs, joints):
    """A material goes on the item it is made for. ``bases``: the library items that AssetLoom
    found for it, brought along when they aren't in the scene yet; ``person``: that is a
    character, which is only brought into a scene without one; ``others``: items it could be for as
    well, such as the other pieces of a wardrobe."""
    for b in bases if rig is not None and not person else ():
        said = _put_shells(b, rig, path)                        # another color for a tattoo is not for the skin
        if said:
            return said
    meshes, said = _in_scene(bases, context, rig), ""
    if others and context.object not in meshes:
        there = _in_scene(others, context, rig)
        if not meshes or context.object in there:
            meshes = there
    if not meshes and not (person and rig is not None):
        before = set(bpy.data.objects)
        for b in bases:
            said += send(b, context, dirs, joints).rstrip(".") + ". "
        meshes = _in_scene(bases, context, rig) or \
            [o for o in context.scene.objects if o.type == "MESH" and o not in before]
        rig = rig or find_rig(context)
    r = _apply_material({"path": path, "bases": [] if person else [*bases, *others]}, context, rig, None, meshes)
    if not r["ok"] and not (r.get("detail") or {}).get("changed"):
        raise TransferError(said + r["message"])
    return said + r["message"]


def _light_scene(path, context, dirs=()):
    """Render settings: of these, Blender can use the HDRI around the scene, or the place of the sun."""
    set_content_dirs(dirs)
    light = _beside("dazlight").surroundings(_read_duf(path))
    if not light or not (light["sun"] or light["picture"]):
        raise TransferError("This holds settings of DAZ Studio's own renderer or simulation. Blender can't use them.")
    said = _light_with(light, path, context)
    if not said:
        raise TransferError("The HDRI picture of %s is not in your DAZ library: %s" % (
            os.path.splitext(os.path.basename(path))[0], light["picture"]))
    return said


def _light_with(light, path, context):
    """Lights the scene with what dazlight.surroundings read. Returns what it did, "" when the picture is not there."""
    from mathutils import Matrix
    name = os.path.splitext(os.path.basename(path))[0]
    if light["sun"]:
        _beside("core").set_world_sky(name, context, light["sun"], light["strength"], light["tint"])
        context.scene.render.film_transparent = light["show"] is False
        if light["sun"]["height"] < -1:
            return "%s is a night sky: the sun is below the horizon." % name
        return ("%s lights the scene now, with Blender's own sun and sky. To move the sun or make it brighter, "
                "open the World's Sky Texture." % name)
    file = _library_file(light["picture"])
    if not file:
        return ""
    _beside("core").set_world_hdri({"primary": file, "name": name}, context, light["strength"],
                                   Matrix(light["turn"]).to_euler(), light["tint"])
    if light["show"] is not None:
        context.scene.render.film_transparent = not light["show"]
    return "%s lights the scene now.%s" % (name, "" if light["show"] is not False else
                                           " As in DAZ Studio, the picture itself doesn't show in the render.")


def send(path, context, dirs=(), joints=False, bases=(), person=False, on=None, slot=None, others=(), thing=False, wearer=""):
    """See _send. Remembers who it was for. ``wearer``: the character that clothing, or a style of it, was made on in
    AssetLoom: it comes first when nobody is in the scene."""
    _note_person(context)
    try:
        first = ""
        if wearer and os.path.isfile(wearer) and duf_kind(path) in ("wearable", "material") and find_rig(context) is None:
            first = _import_complete(wearer, context, dirs, joints).rstrip(".") + ". "
            _note_person(context)
        said = first + _send(path, context, dirs, joints, bases, person, on, slot, others, thing)
        grow_hair(context)
        return said
    finally:
        _note_person(context)


def _send(path, context, dirs, joints, bases, person, on, slot, others, thing):
    """Send to Blender: clothing, poses, expressions and materials go on the character in the scene
    (the selected one, else the first); everything else is imported. ``bases``, ``person``, ``others``: see
    _send_material. ``on``, ``slot``: the object and material slot it was dropped on. ``thing``: it is a prop, or
    made for one. Returns the message."""
    kind = duf_kind(path)
    if kind == "settings":
        return _light_scene(path, context, dirs)
    if kind == "shader":
        ob = on or context.object
        if ob is None or ob.type != "MESH":
            raise TransferError("Select the clothing or object this shader goes on, or drop it there.")
        if slot is None and _surfaces(ob) and ob == main_mesh(ob.parent):
            raise TransferError("%s is selected, and this shader would cover all of it. Select the clothing, or drop "
                                "the shader on one part." % ob.name)
        return shade(path, ob, slot)
    if kind and _is_empty(path):
        raise TransferError("%s holds nothing to load: it is only a card in the library, such as a heading or a note."
                            % os.path.basename(path))
    if not kind and _named_bones(path) and any(_bone(o, n) for o in [find_rig(context)] if o for n in _named_bones(path)):
        kind = "wearable"                   # a staff that was saved as a scene, but for a hand
    bases, others = [b for b in bases if os.path.isfile(b)], [b for b in others if os.path.isfile(b)]
    if kind == "parts":
        return _send_parts(path, context, bases, person, others, dirs, joints, thing)
    if kind in ("shape", "material"):           # some do both: folded cuffs with their buttons left out
        try:
            doc = _read_duf(path)
            both = (doc.get("asset_info") or {}).get("type", "").lower() == "preset_properties" and _beside("dazparts").read(doc)
        except (OSError, EOFError, ValueError, AttributeError, TypeError):
            both = ()
        if both:
            said, failed = "", None
            try:
                said = _send_styled(path, context, dirs, joints, bases, person, others, thing, kind)
            except TransferError as e:
                failed = e
            meshes, _whole = _part_meshes(both, context, bases, person, others, thing)
            _found, new = _show_parts(both, meshes, [])
            if failed and not new:
                raise failed
            return ". ".join(s for s in (said.rstrip("."), _parts_said(both, new) if new else "") if s) + "."
    return _send_styled(path, context, dirs, joints, bases, person, others, thing, kind)


def _part_meshes(changes, context, bases, person, others, thing):
    """(the meshes these parts belong to, the objects of the whole item): what the preset is made for when that is in the
    scene, else what is selected, else the clothing that has such a part, and the character's skin last."""
    parts, diff = _beside("dazparts"), diffeo()

    def has(o):
        return any(parts.knows(diff, o, p, what, os.path.dirname(_library_file(_daz_file(o)) or ""), _read_duf) for p, what, _on in changes)
    rig = find_rig(context, thing=thing)
    made = _in_scene([*bases, *others], context, rig)
    active = context.object
    if made and not person:
        # a car's window can be an object of its own: the whole car counts
        top = {o.parent if o.parent is not None and (o.parent.type != "ARMATURE" or o.parent.get(THING)) else o for o in made}
        return made, [x for o in top for x in (o, *o.children_recursive)]
    if active is not None and active.type == "MESH" and has(active):
        return [active], [active]
    if rig is None:
        whole = [active, *active.children_recursive] if active is not None else []
        return [o for o in whole if o.type == "MESH"], whole
    kids = [o for o in rig.children_recursive if o.type == "MESH"]
    body = main_mesh(rig)
    if rig.get(THING):
        return kids, [rig, *rig.children_recursive]
    # clothing has faces that are named after bones as well, but a part of the skin is meant then
    own = [body] if body is not None and has(body) else [o for o in kids if o != body and has(o)]
    return own, []


def _show_parts(changes, meshes, whole):
    """Returns ({parts found}, {parts that look different now})."""
    parts, rna = _beside("dazparts"), sys.modules[diffeo().__name__ + ".utils"].dazRna
    found, new = set(), set()
    for ob in meshes:
        folder = os.path.dirname(_library_file(_daz_file(ob)) or "")
        f, n = parts.put_on(diffeo(), ob, changes, folder, _read_duf)
        found |= f
        new |= n
    for part, what, on in changes:
        if what == "Enable" or part in found:
            continue
        for o in whole:                          # a part that is an object of its own, or all of the item
            if part and part.lower() not in (o.name.split(".")[0].lower(), str(getattr(rna(o), "DazId", "")).lower()):
                continue
            found.add(part)
            for x in (o, *o.children_recursive) if part else (o,):
                if x.type not in ("MESH", "EMPTY", "CURVES", "CURVE"):
                    continue
                for flag in {"Visible": ("hide_viewport", "hide_render"), "Visible in Viewport": ("hide_viewport",),
                             "Renderable": ("hide_render",)}[what]:
                    if getattr(x, flag) == on:
                        setattr(x, flag, not on)
                        new.add(part)
    return found, new


def _parts_said(changes, new):
    hidden = sorted({p for p, what, on in changes if p in new and on == (what == "Enable")})
    shown = sorted(set(new) - set(hidden))
    out = []
    for word, names in (("Hidden", hidden), ("Shown", shown)):
        if names == [""]:
            out.append("%s: the whole item" % word)
        elif names:
            names = [n for n in names if n]
            out.append("%s: %s%s" % (word, ", ".join(names[:4]), " and %d more parts" % (len(names) - 4) if len(names) > 4 else ""))
    return ". ".join(out)


def _send_parts(path, context, bases, person, others, dirs, joints, thing):
    """A preset that shows or hides parts of an item. The item comes along when it isn't in the scene."""
    name, changes = os.path.splitext(os.path.basename(path))[0], _beside("dazparts").read(_read_duf(path))
    if not changes:
        raise TransferError("%s only changes settings that DAZ Studio uses itself, such as smoothing. Blender doesn't have those, "
                            "so nothing was changed." % name)
    said = ""
    meshes, whole = _part_meshes(changes, context, bases, person, others, thing)
    if bases and not person and not _in_scene([*bases, *others], context, None) and not meshes:
        for b in bases:
            said += send(b, context, dirs, joints, thing=thing).rstrip(".") + ". "
        meshes, whole = _part_meshes(changes, context, bases, person, others, thing)
    found, new = _show_parts(changes, meshes, whole)
    if new:
        return said + _parts_said(changes, new) + "."
    if found:
        return said + "Nothing to change: it already looks like that."
    raise TransferError(said + "The part it is for (%s) isn't in the Blender scene. Send the item first, or select it." % (
        ", ".join(sorted({p for p, _w, _o in changes if p})[:3]) or name))


def _send_styled(path, context, dirs, joints, bases, person, others, thing, kind):
    """The rest of _send: everything that goes through Diffeomorphic."""
    rig = find_rig(context, thing=thing and kind in ("pose", "animation")) if kind else None
    if kind == "material" and bases:
        return _send_material(path, context, rig if rig is not None and rig.type == "ARMATURE" else None,
                              bases, person, others, dirs, joints)
    first = ""
    if kind == "shape" and person and bases and (rig is None or rig.type != "ARMATURE"):
        # a character that is only a shape for the Genesis figure: the figure comes first
        first = _import_complete(bases[0], context, dirs, joints, False).rstrip(".") + ". "
        rig = find_rig(context)
    if rig is None or rig.type != "ARMATURE":
        if kind in ("pose", "animation", "material", "shape"):
            raise TransferError("This goes on a DAZ character, and there is none in the Blender scene: send the "
                                "figure first.")
        if kind == "wearable" and _beside("dazshell").read(_read_duf(path), _read_url):
            raise TransferError("This lies on the skin of a DAZ character, and there is none in the Blender scene: send "
                                "the figure first.")
        return _import_complete(path, context, dirs, joints, thing)
    said = _put_shells(path, rig) if kind == "wearable" else ""
    if said:
        return said
    mod = {"kind": kind, "path": path, "dirs": list(dirs), "thing": thing}
    if kind == "shape" and not person:          # often for clothing or hair: a longer skirt, a shorter fringe
        mod["meshes"] = _in_scene([*bases, *others], context, rig) or \
            [o for o in [context.object] if o and o.type == "MESH" and o.parent == rig]
    r = apply_mod(mod, context, rig=rig)
    if not r["ok"] and not (r.get("detail") or {}).get("objects"):
        raise TransferError(first + r["message"])
    return first + r["message"] + (_drape(path, context, rig, dirs) if kind == "pose" else "")   # not put on: it says why


DRAPE = "AssetLoomDrape"           # on a character: the dials of its clothing that were turned for its last pose


def _drape(path, context, rig, dirs):
    """Clothing that comes with a shape for this very pose takes it, and gives up the one for the pose before."""
    footpose, dazshape = _beside("footpose"), _beside("dazshape")
    try:
        urls = [a.get("url") for a in (_read_duf(path).get("scene") or {}).get("animations") or ()]
        file = footpose.clothes_for(path)
        dials = dazshape.preset_dials(_read_duf(file), zeros=True) if file else {}
        made = footpose.clothes_beside(path, _read_duf) if dials else ()
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return ""
    if not any("Thigh" in b or "thigh" in b for b in footpose.turned_bones(urls)):
        return ""                                 # a hand or a foot: the rest of the pose stays
    was, body, said = [d for d in rig.get(DRAPE, "").split("\n") if d in rig.keys()], main_mesh(rig), ""
    if was:
        for d in was:
            rig[d] = 0.0
        said = " The clothes are back in their normal shape."
    if DRAPE in rig.keys():
        del rig[DRAPE]
    worn = [o for o in rig.children if o.type == "MESH" and o != body and _data_file(_daz_file(o)) in made]
    if worn:
        before = {k: rig[k] for k in rig.keys() if "-0x" in k}
        r = _apply_morphs({"kind": "shape", "path": file, "meshes": worn, "dirs": dirs}, context, rig, body, None)
        on = [k for k in rig.keys() if "-0x" in k and isinstance(rig[k], float) and rig[k] and not before.get(k)]
        if on:
            rig[DRAPE] = "\n".join(on)
        if r["ok"] and r["detail"]["moved"] and any(dials.values()):
            said = " %s took the shape that its maker made for this pose." % " and ".join(o.name.removesuffix(" Mesh") for o in worn)
    if was or worn:
        rig.update_tag()
        _refresh_drivers(rig, rig.data, *[o.data.shape_keys for o in rig.children if o.type == "MESH" and o.data.shape_keys])
        context.view_layer.update()
    return said


SHELLS = "AssetLoomShells"         # on a mesh: the files of the tattoos and other shells on its skin


def _put_shells(path, rig, preset=""):
    """A tattoo, cut or other shell goes on the character's own skin, see dazshell.py. "" when the file is none.
    ``preset``: another look for it."""
    dazshell = _beside("dazshell")
    try:
        shells = dazshell.read(_read_duf(path), _read_url, _read_duf(preset) if preset else None)
    except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError):
        return ""
    if not shells:
        return ""
    if any(dazshell.BARE.search("%s %s" % (path, s["name"])) for s in shells):
        raise TransferError("This is a layer for private parts. AssetLoom leaves those out in Blender.")
    body = main_mesh(rig)
    meshes = [body, *(o for o in rig.children if o.type == "MESH" and o != body)] if body else []
    lost, on = [], []
    for s in shells:
        wanted = {_surface(k) for k in s["looks"]}
        for ob in meshes:                       # the skin first; a shell for clothing has the clothing's surfaces
            has = _surfaces(ob)
            if not wanted & set(has):
                continue
            for name in {s["uvs"][k] for k in s["looks"] if s["uvs"].get(k)}:
                _bring_uvs(ob, name)
            uvs = {u.name.lower() for u in ob.data.uv_layers}
            other = [s["uvs"][k] for k in s["looks"] if _surface(k) in has and s["uvs"].get(k, "").lower() not in uvs | {""}]
            if ob == body and other:            # it would lie somewhere else, in pieces
                raise TransferError("%s is made for another texture layout (%s), which this character doesn't have. It may be made "
                                    "for another figure." % (s["name"], other[0]))
            n, missing = dazshell.put_on(s, ob, has, _library_file, _surface)
            lost += missing
            if n:
                on.append(ob)
                break
    name = " and ".join(s["name"] for s in shells[:3])
    if lost and not on:
        raise TransferError("%s has pictures that aren't in your library: %s." % (name, ", ".join(sorted(set(lost))[:3])))
    if not on:
        raise TransferError("%s is for a surface that %s doesn't have (%s). It may be made for another figure." % (
            name, rig.name, ", ".join(sorted({k for s in shells for k in s["looks"]})[:3])))
    for ob in on:
        ob[SHELLS] = json.dumps([p for p in _shells_on(ob) if p[0] != path] + [[path, preset]])
    msg = "%s is on the skin of %s" % (name, rig.name) if on[0] == body else "%s is on %s" % (name, on[0].name)
    msg += ". It is part of the material, so it follows every pose."
    if lost:
        msg += " Missing: %s." % ", ".join(sorted(set(lost))[:3])
    return msg


def _bring_uvs(ob, name):
    """Gives a mesh one of the other texture layouts its figure has in the library. The usual one stays the active one."""
    import glob
    me = ob.data
    file = _library_file(_daz_file(ob))
    if not file or len(me.uv_layers) > 7 or any(u.name.lower() == name.lower() for u in me.uv_layers):
        return
    home = os.path.dirname(file)
    for f in sorted(glob.glob(os.path.join(glob.escape(home) + "*", "UV Sets", "**", "*.dsf"), recursive=True)):  # Female, Female 8_1
        if os.path.splitext(os.path.basename(f))[0].lower() != name.lower():
            continue
        try:
            us = _read_duf(f)["uv_set_library"][0]
            if us["vertex_count"] != len(me.vertices):
                continue
            at, own = us["uvs"]["values"], {(p, v): t for p, v, t in us.get("polygon_vertex_indices") or ()}
            values = [c for p in me.polygons for v in p.vertices for c in at[own.get((p.index, v), v)]]
        except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError):
            continue
        usual = me.uv_layers.active.name if me.uv_layers.active else ""
        me.uv_layers.new(name=name, do_init=False)
        me.uv_layers[name].data.foreach_set("uv", values)
        if usual:
            me.uv_layers.active = me.uv_layers[usual]
        return


def _shells_on(ob):
    try:
        return [p for p in json.loads(ob.get(SHELLS, "[]")) if isinstance(p, list) and len(p) == 2]
    except ValueError:
        return []


def _shells_again(ob):
    """A new skin has new materials: the tattoos go on it once more."""
    for path, preset in _shells_on(ob):
        try:
            for s in _beside("dazshell").read(_read_duf(path), _read_url, _read_duf(preset) if preset else None):
                _beside("dazshell").put_on(s, ob, _surfaces(ob), _library_file, _surface)
        except (OSError, EOFError, ValueError, AttributeError, TypeError, KeyError):
            traceback.print_exc()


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
        if kind != "wearable" or rig is None:
            grow_hair(context)
        if kind != "wearable":
            return {"ok": True, "message": r["message"], "detail": detail}
        if rig is None:
            return {"ok": True, "message": r["message"] + " There is no DAZ character in the scene to wear it.",
                    "detail": detail}
        try:
            thing, wants = mod.get("thing"), _named_bones(path)
            if thing and wants and not any(_bone(rig, n) for n in wants):       # a sword, with a chair selected
                other = find_rig(context)
                rig = other if other is not None and any(_bone(other, n) for n in wants) else rig
            worn = _hang(path, context, rig, new) if not thing or (thing == "Accessory" or wants) and not rig.get(THING) \
                or any(_bone(rig, n) for n in wants) else None
            worn = worn or wear(context, rig, new)
        except (TransferError, RuntimeError, ReferenceError) as e:
            return {"ok": False, "message": "Imported, but it couldn't be put on %s: %s" % (rig.name, e),
                    "detail": detail}
        if worn["worn"]:
            try:
                dialled = own_dials(path, [o for o in (bpy.data.objects.get(n) for n in worn["meshes"])
                                            if o is not None and o.type == "MESH"])
            except Exception as e:               # a fit that is a little off is better than no clothes
                print("AssetLoom: the item's own morphs were not set:", e)
                dialled = []
            if dialled:
                detail["dialled"] = dialled
        grow_hair(context)
        _activate(context, rig)                  # also when it isn't worn: the next item is for the character
        if worn["worn"] and worn.pop("heels", False):
            worn["message"] += _into_heels(path, context, rig, mod.get("dirs") or ())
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


def own_dials(path, meshes):
    """An outfit is saved with the morphs of its own pieces dialled in: the shirt tucked under the vest, the vest
    shortened. Diffeomorphic loads the pieces without them, and the shirt then comes through the vest. Each such morph
    becomes a shape key of its piece, at the value the file says. Returns [(mesh name, morph, value)]."""
    from urllib.parse import unquote
    mod = diffeo()
    utils = sys.modules[mod.__name__ + ".utils"]
    folders = mod.get_global_setting("contentDirs") or []
    by_file = {}
    for ob in meshes:
        try:
            url = unquote(utils.dazRna(ob).DazUrl).split("#")[0].strip("/").lower()
        except (AttributeError, ReferenceError):
            continue
        if url:
            by_file.setdefault(url, []).append(ob)
    done = []
    for modifier in (_read_duf(path).get("scene") or {}).get("modifiers") or ():
        url = unquote(str(modifier.get("url") or "")).split("#")[0].strip("/")
        value = (modifier.get("channel") or {}).get("current_value")
        if not url.lower().endswith(".dsf") or not isinstance(value, (int, float)) or abs(value) < 1e-4:
            continue
        file = next((p for p in (os.path.join(f, *url.split("/")) for f in folders) if os.path.isfile(p)), None)
        if file is None:
            continue
        for entry in _read_duf(file).get("modifier_library") or ():
            morph = entry.get("morph") or {}
            deltas = (morph.get("deltas") or {}).get("values") or ()
            owner = unquote(str(entry.get("parent") or "")).split("#")[0].strip("/").lower()
            name = str((entry.get("channel") or {}).get("label") or entry.get("name") or entry.get("id") or "Morph")
            for ob in by_file.get(owner, ()):
                count = len(ob.data.vertices)
                if not deltas or morph.get("vertex_count") not in (None, -1, count) or max(int(d[0]) for d in deltas) >= count:
                    continue
                if ob.data.shape_keys is None:
                    ob.shape_key_add(name="Basis", from_mix=False)
                keys = ob.data.shape_keys.key_blocks
                key = keys.get(name) or ob.shape_key_add(name=name, from_mix=False)
                base = ob.data.shape_keys.reference_key.data
                for index, x, y, z in deltas:
                    key.data[int(index)].co = base[int(index)].co + utils.d2b((x, y, z))
                key.slider_min, key.slider_max = min(0.0, float(value)), max(1.0, float(value))
                key.value = float(value)
                done.append((ob.name, name, round(float(value), 3)))
    return done


def _original_shape(ob, count):
    """The own vertices of a figure or a piece of clothing, before any morph, from its file in the DAZ library; None when the
    file isn't found or the mesh was changed since (geografts merged, another resolution)."""
    from urllib.parse import unquote
    mod = diffeo()
    try:
        utils = sys.modules[mod.__name__ + ".utils"]
        url = unquote(utils.dazRna(ob).DazUrl).split("#")[0].lstrip("/")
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


def _solid(name):
    """How a part of a character keeps its form, from its name or file; see _move_solid."""
    name = name.lower().rsplit("/", 1)[-1]
    return "sides" if re.search(r"eyes?(\.dsf)?$", name) else "whole" if re.search(r"mouth(\.dsf)?$", name) else ""


def _move_solid(base, move, how):
    """Eyes and teeth keep their form: instead of each vertex for itself, the whole mesh ("whole") or
    its left and right half ("sides") is shifted and scaled the way its vertices go on average."""
    from mathutils import Vector
    for part in ([i for i, v in enumerate(base) if v.x >= 0], [i for i, v in enumerate(base) if v.x < 0]) \
            if how == "sides" else (range(len(base)),):
        if not part:
            continue
        old = sum((base[i] for i in part), Vector()) / len(part)
        new = sum((base[i] + move[i] for i in part), Vector()) / len(part)
        size = sum((base[i] - old).length for i in part) or 1.0
        grow = sum((base[i] + move[i] - new).length for i in part) / size
        for i in part:
            move[i] = new + (base[i] - old) * grow - base[i]


def _fit_to_shape(rig, body, meshes, solid=""):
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
        if solid:
            _move_solid(base, move, solid)
        for block in (okeys.key_blocks if okeys else ()):
            for v, m in zip(block.data, move):
                v.co += m
        for v, co, m in zip(ob.data.vertices, base, move):
            v.co = co + m
        ob.data.update()
    return True


OUT = "AssetLoom keeps skin out"
CLEAR = 0.0006                          # of the body's height, about 1 mm: between skin and cloth
HAIRY = re.compile(r"hair|lash|brow|beard|fur|scalp|eye|tear|mouth|ponytail|braid", re.I)


def _keep_skin_in(rig, body, meshes, shape):
    """Clothing that was just fitted: where the skin comes through it is moved out, and a modifier does the same in every
    pose and frame. ``shape``: the character has a body shape of its own."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    keys = body.data.shape_keys
    now = [v.co.copy() for v in (keys.reference_key.data if keys else body.data.vertices)]
    tall = max(v.z for v in now) - min(v.z for v in now)
    faces = [p.vertices[:] for p in body.data.polygons]
    if sum(now[f[0]].dot((now[f[1]] - now[f[0]]).cross(now[f[2]] - now[f[0]])) for f in faces) <= 0:
        return                              # its faces look inward: what is outside can't be told
    tree = BVHTree.FromPolygons(now, faces)
    for ob in meshes:
        if HAIRY.search(ob.name) or not ob.data.polygons or any(m.type == "CLOTH" for m in ob.modifiers):
            continue
        okeys = ob.data.shape_keys
        base = np.array([v.co[:] for v in (okeys.reference_key.data if okeys else ob.data.vertices)], dtype=np.float32)
        high = np.zeros(len(base))
        for i, co in enumerate(base):
            at, normal, _tri, _far = tree.find_nearest(co)
            high[i] = (type(at)(co) - at).dot(normal)
        near = (high > -0.012 * tall) & (high < 0.02 * tall)     # deeper in: a hook, the inside of a collar
        if shape and (near & (high < CLEAR * tall)).any():
            edges = np.array([e.vertices[:] for e in ob.data.edges], dtype=int).reshape(-1, 2)
            gap = np.where(near, CLEAR * tall, 0)
            move = _keep_outside(tree, base, gap, _around(edges, len(base)), tall) - base
            for block in (okeys.key_blocks if okeys else ()):
                for v, m in zip(block.data, move):
                    v.co = v.co + type(v.co)(m)
            for v, co, m in zip(ob.data.vertices, base, move):
                v.co = co + m
            ob.data.update()
        if len(base) > 60000 or not near.any():                 # it would make every step slow
            continue
        group = ob.vertex_groups.get(OUT) or ob.vertex_groups.new(name=OUT)
        group.add([int(i) for i in np.flatnonzero(near)], 1.0, "REPLACE")
        mod = ob.modifiers.get(OUT) or ob.modifiers.new(OUT, "SHRINKWRAP")
        mod.target, mod.vertex_group = body, group.name
        mod.wrap_method, mod.wrap_mode, mod.offset = "NEAREST_SURFACEPOINT", "OUTSIDE", CLEAR * tall * rig.scale.z
        mod.show_expanded = False
        first = next((i for i, m in enumerate(ob.modifiers) if m.type in ("SUBSURF", "MULTIRES")), None)
        if first is not None and first < len(ob.modifiers) - 1:
            ob.modifiers.move(len(ob.modifiers) - 1, first)


@functools.lru_cache(maxsize=64)
def _nodes(file, _changed):
    """The items and bones in a library file. Kept: the file of a dense hair takes seconds to read."""
    doc = _read_duf(file)
    return doc.get("nodes") or doc.get("node_library") or []


def _made_for(items):
    """(the figure the clothing was made for, as its own file says it: "Genesis8Female" and the like, or "";
    the names of the items that are hair). ``items``: its meshes and rigs"""
    found, hair = "", set()
    for ob in items:
        try:
            file = _library_file(_daz_file(ob))
            for about in [next(iter(_nodes(file, os.path.getmtime(file))), {}).get("presentation") or {}] if file else ():
                base = about.get("preferred_base") or ""                     # /Genesis 8/Female
                found = found or base.replace("/", "").replace(" ", "")
                if "/hair" in (about.get("type") or "").lower():
                    hair.add(ob.name)
        except (OSError, EOFError, ValueError, AttributeError, TypeError):
            pass
    for ob in items:                                            # some files don't say it: then the folder does
        m = re.findall(r"(?<=[/\\])Genesis(?: \d(?:\.1)?)?(?: (?:Fem|M)ale)?(?=[/\\])", ob.get(LOOK, ""), re.I)
        found = found or (m[-1].title().replace(" ", "") if m else "")
    return re.sub(r"^Genesis8\.1", "Genesis8", found), hair       # the same body in both


def _clone_shape(rig, count, figure):
    """The character's mesh in the shape of another figure, from the "clone" morphs DAZ Studio fits other figures'
    clothing with. None when the library has none."""
    import glob
    was = _original_shape(rig, count)
    home = os.path.dirname(_library_file(_daz_file(rig)))
    if was is None or not home or not figure:
        return None
    utils = sys.modules[diffeo().__name__ + ".utils"]
    for file in sorted(glob.glob(os.path.join(glob.escape(home), "Morphs", "*", "Clones", "Clone%s.dsf" % figure))):
        try:
            for m in _read_duf(file).get("modifier_library") or ():
                moves = ((m.get("morph") or {}).get("deltas") or {}).get("values") or ()
                if moves and (m["morph"].get("vertex_count") or count) == count:
                    for i, *d in moves:
                        was[i] = was[i] + utils.d2b(d)
                    return was
        except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError, IndexError):
            continue
    return None


def _clone_pose(rig, figure):
    return _clone_pose_in(os.path.dirname(_library_file(_daz_file(rig))), figure)


def _clone_pose_in(home, figure):
    """{bone of the other figure: matrix}: how DAZ Studio turns its joints before it fits its clothing (Genesis 8
    stands with its legs further apart than Genesis 9)."""
    from mathutils import Euler, Matrix, Vector
    from math import radians
    utils = sys.modules[diffeo().__name__ + ".utils"]
    axes = [utils.d2b(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    to_blender = Matrix(axes).transposed().to_4x4()
    file = os.path.join(home, "Tools", "Clones", "Clone%s.dsj" % figure)
    turned = {}
    try:
        for n in _read_duf(file).get("nodes") or ():        # parents come first
            way = Euler([radians(x) for x in n["orientation"]]).to_matrix().to_4x4()
            turn = way @ Euler([radians(x) for x in n["rotation"]]).to_matrix().to_4x4() @ way.inverted()
            center = Matrix.Translation(Vector(n["center_point"]))
            turned[n["id"]] = turned.get(n.get("parent"), Matrix()) @ \
                Matrix.Translation(Vector(n["translation"])) @ center @ turn @ center.inverted()
    except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError):
        return {}
    back = to_blender.inverted()
    return {b: to_blender @ m @ back for b, m in turned.items()}


def _turn_joints(ob, own, base, turned):
    """The points ``base`` of a piece of clothing with its bones turned; its own extra bones follow their parent."""
    import numpy as np
    points = np.array([[*v, 1] for v in base])
    total, moved = np.zeros(len(base)), np.zeros((len(base), 3))
    ways = []
    for g in ob.vertex_groups:
        bone = own.data.bones.get(g.name)
        if bone is None:                                    # a selection, not a bone
            ways.append(None)
            continue
        while bone is not None and bone.name not in turned:
            bone = bone.parent
        ways.append(points @ np.array(turned[bone.name]).T[:, :3] if bone is not None else points[:, :3])
    for v in ob.data.vertices:
        for g in (g for g in v.groups if ways[g.group] is not None):
            total[v.index] += g.weight
            moved[v.index] += g.weight * ways[g.group][v.index]
    held = total > 1e-6
    moved[held] /= total[held][:, None]
    moved[~held] = points[~held][:, :3]
    return [type(base[0])(m) for m in moved]


def _around(edges, n):
    """The neighbours of ``n`` points along the ``edges``, laid out so that evening out goes fast (_smooth): the points
    with the most of them first, and then the first neighbour of each, the second one, and so on."""
    import numpy as np
    count = np.bincount(edges.ravel(), minlength=n)
    order = np.argsort(-count, kind="stable")
    place = np.empty_like(order)
    place[order] = np.arange(n)
    ends, other = place[edges.T.ravel()], place[edges[:, ::-1].T.ravel()]
    other, held = other[np.argsort(ends, kind="stable")], count[order]
    first = np.cumsum(held) - held
    return order, place, held, [other[first[:np.searchsorted(-held, -k)] + k] for k in range(held[0] if n else 0)]


def _smooth(values, around, loose, rounds):
    """Evens out ``values`` (one row for each vertex) along the edges (see _around), the more the looser the cloth hangs
    there."""
    import numpy as np
    order, place, held, others = around
    if not others:
        return values
    now, kind = values[order], values.dtype
    pull = np.where(held > 0, loose[order], 0).astype(kind)[:, None]
    held = np.maximum(held, 1).astype(kind)[:, None]
    for _ in range(rounds):
        total = np.zeros_like(now)
        for near in others:
            total[:len(near)] += now[near]
        now = now + pull * (total / held - now)
    return now[place]


def _keep_outside(tree, places, gap, around, near):
    """Moves cloth that ended up under the skin back out. ``gap``: how far each point was outside of the body before."""
    import numpy as np
    from mathutils import Vector
    places, want, look = places.copy(), np.minimum(gap, near * 0.15), gap > 0
    for last in (False, False, True):
        push = np.zeros_like(places)
        for i in np.flatnonzero(look):
            co = Vector(places[i])
            at, normal, _tri, _far = tree.find_nearest(co)
            lack = want[i] - (co - at).dot(normal)
            if lack > 0:
                push[i] = normal * lack
        if not push.any():
            break
        if not last and around[3]:                          # the cloth around it comes along
            size = np.linalg.norm(push, axis=1)
            for _ in range(6):
                spread = _smooth(push, around, np.ones(len(push)), 1)
                push = np.where((np.linalg.norm(spread, axis=1) > size)[:, None], spread, push)
                size = np.linalg.norm(push, axis=1)
        places += push
        look &= push.any(1)                 # the others are where they were
    return places


def _newer_body(body, now, bones, skin, figure, name):
    """The other way around: clothing of Genesis 9 (``figure``) on a Genesis 8 character (``name``). Only the newer figure
    knows the older one's shape, so its own body is taken along: its points on it, where they come to lie on the character,
    its faces, and the character's bones for each of its points. None when the library doesn't have it."""
    import glob
    import numpy as np
    from mathutils.bvhtree import BVHTree
    from mathutils.interpolate import poly_3d_calc
    was = _original_shape(body, len(now))
    number = re.match(r"genesis(\d)", figure.lower())
    if was is None or not number:
        return None
    kinds = {"8": ("Genesis 8", "Female", "Male"), "9": ("Genesis 9", "Base")}.get(number.group(1), ())
    utils = sys.modules[diffeo().__name__ + ".utils"]
    for kind in kinds[1:]:
        file = _library_file("/data/DAZ 3D/%s/%s/%s.dsf" % (kinds[0], kind, "Genesis9" if kind == "Base" else "Genesis8" + kind))
        home = os.path.dirname(file) if file else ""
        clones = [f for f in glob.glob(os.path.join(glob.escape(home), "Morphs", "*", "Clones", "Clone*.dsf")) if home and
                  os.path.basename(f).lower() == "clone%s.dsf" % name]
        if not clones:
            continue
        try:
            geo = next(g for g in _read_duf(file).get("geometry_library") or () if g.get("vertices"))
            points = [utils.d2b(v) for v in geo["vertices"]["values"]]
            faces = [p[2:] for p in geo["polylist"]["values"]]
            there = [v.copy() for v in points]
            for m in _read_duf(clones[0]).get("modifier_library") or ():
                for i, *d in ((m.get("morph") or {}).get("deltas") or {}).get("values") or ():
                    there[i] = there[i] + utils.d2b(d)
        except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError, IndexError, StopIteration):
            continue
        turned = _clone_pose_in(home, os.path.basename(clones[0])[5:-4])
        # the older figure as it stands while the newer one has its shape
        stand = np.zeros((len(was), 3))
        old, total = np.array([[*v, 1] for v in was]), np.zeros(len(was))
        for b, bone in enumerate(bones):
            if bone in turned and skin[:, b].any():
                stand += skin[:, b:b + 1] * (old @ np.array(turned[bone]).T[:, :3])
                total += skin[:, b]
        stand += (1 - total)[:, None] * old[:, :3]
        tris = [(v[0], v[i], v[i + 1]) for v in (p.vertices for p in body.data.polygons) for i in range(1, len(v) - 1)]
        tree = BVHTree.FromPolygons([type(now[0])(v) for v in stand], tris, all_triangles=True)
        lie, weight = [], np.zeros((len(points), len(bones)), dtype=np.float32)
        for i, co in enumerate(there):
            at, _normal, tri, _far = tree.find_nearest(co)
            part = poly_3d_calc([type(now[0])(stand[k]) for k in tris[tri]], at)
            place = type(now[0])()
            for k, p in zip(tris[tri], part):
                place += now[k] * p
                weight[i] += skin[k] * p
            lie.append(place)
        return points, lie, [(v[0], v[i], v[i + 1]) for v in faces for i in range(1, len(v) - 1)], weight
    return None


def _refit(context, rig, body, rigs, meshes):
    """Clothing of another figure (Genesis 8) on this character (Genesis 9), the way DAZ Studio does it: the figure has
    a shape in which its body is the other figure's. What a clothing vertex is nearest to there moves it to the
    character's own shape and gives it its bones. Returns False when the figure has no such shape."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    from mathutils.interpolate import poly_3d_calc
    keys = body.data.shape_keys
    now = [v.co.copy() for v in (keys.reference_key.data if keys else body.data.vertices)]
    figure, hair = _made_for([*meshes, *rigs])
    own_figure = bool(_figure_name(rig)) and figure.lower().startswith(_figure_name(rig))      # a belt with bones of its own
    was = _original_shape(body, len(now)) if own_figure else _clone_shape(rig, len(now), figure)
    turned = {} if own_figure or was is None else _clone_pose(rig, figure)
    tris = []
    for p in body.data.polygons:
        v = p.vertices
        tris += [(v[0], v[i], v[i + 1]) for i in range(1, len(v) - 1)]
    bones = [g.name for g in body.vertex_groups]
    skin = np.zeros((len(now), len(bones)), dtype=np.float32)
    for v in body.data.vertices:
        for g in v.groups:
            skin[v.index, g.group] = g.weight if bones[g.group] in rig.data.bones else 0
    if was is None:
        newer = _newer_body(body, now, bones, skin, figure, _figure_name(rig))
        if newer is None:
            return False
        was, now, tris, skin = newer
    tree = BVHTree.FromPolygons(was, tris, all_triangles=True)
    skin_tree = BVHTree.FromPolygons(now, tris, all_triangles=True)
    shift = np.array([b - a for a, b in zip(was, now)], dtype=np.float32)
    head = np.array([b.lower().startswith(("head", "neck")) for b in bones])
    near = 0.02 * max(v.length for v in was)                 # about 3 cm: further away the cloth hangs loose
    for ob in meshes:
        own = next((r for r in rigs if ob in r.children_recursive), None)
        # it came in where it belongs on a character that stands in the middle of the scene
        ob.data.transform((rig.matrix_world.inverted() if own is None or ob in rig.children_recursive else own.matrix_world.inverted()
                           if turned else type(own.matrix_world)()) @ ob.matrix_world, shape_keys=True)
        okeys = ob.data.shape_keys
        base = [v.co.copy() for v in (okeys.reference_key.data if okeys else ob.data.vertices)]
        posed = _turn_joints(ob, own, base, turned) if own and turned and base else base
        corner, part, far = np.zeros((len(base), 3), int), np.zeros((len(base), 3), np.float32), np.zeros(len(base))
        gap = np.zeros(len(base))
        for i, co in enumerate(posed):
            at, normal, tri, far[i] = tree.find_nearest(co)
            gap[i] = (co - at).dot(normal)
            corner[i] = tris[tri]
            part[i] = poly_3d_calc([was[k] for k in tris[tri]], at)
        edges = np.array([e.vertices[:] for e in ob.data.edges], dtype=int).reshape(-1, 2)
        spots = np.array([v[:] for v in base], dtype=np.float32).reshape(-1, 3)
        steps = np.linalg.norm(spots[edges[:, 0]] - spots[edges[:, 1]], axis=1)
        long = np.bincount(edges.ravel(), np.repeat(steps, 2), len(base)) / np.maximum(np.bincount(edges.ravel(), minlength=len(base)), 1)
        # evens out over a few centimeters, not over a number of edges: a belt can have very long ones
        loose = np.clip(far / near, 0.05, 1) * np.clip(((near + far) / np.maximum(long, 1e-6)) ** 2 / 30, 0, 1)
        around = _around(edges, len(base))
        move = _smooth((shift[corner] * part[:, :, None]).sum(1), around, loose, 30)
        move += np.array([v[:] for v in posed], dtype=np.float32).reshape(-1, 3) - spots
        move = _keep_outside(skin_tree, spots + move, gap, around, near) - spots
        used = np.flatnonzero(skin[np.unique(corner)].any(0))
        if hair & {ob.name, own.name if own else ""} and head[used].any():          # the others are left out below: no need to
            used = used[head[used]]                                                 # work them out for a million points
        weight = _smooth((skin[:, used][corner] * part[:, :, None]).sum(1), around, loose, 20)
        for block in (okeys.key_blocks if okeys else ()):
            for v, m in zip(block.data, move):
                v.co = v.co + type(v.co)(m)
        for v, co, m in zip(ob.data.vertices, base, move):
            v.co = co + type(co)(m)
        kept = {g.name: {v.index: x.weight for v in ob.data.vertices for x in v.groups if x.group == g.index}
                for g in ob.vertex_groups if g.name.startswith("dForce")}      # what may fall, for draping it
        ob.vertex_groups.clear()
        for name, weights in kept.items():
            group = ob.vertex_groups.new(name=name)
            for v, w in weights.items():
                group.add([v], w, "REPLACE")
        if hair & {ob.name, own.name if own else ""} and head[used].any():            # long hair on the shoulders must not follow the arms
            weight[:, ~head[used]] = 0
            top = next((i for i, b in enumerate(used) if bones[b].lower() == "head"), int(np.flatnonzero(head[used])[0]))
            weight[weight.sum(1) < 0.01, top] = 1
        weight[weight < 0.01] = 0
        weight /= np.maximum(weight.sum(1), 1e-6)[:, None]
        for b in np.flatnonzero(weight.any(0)):
            group = ob.vertex_groups.new(name=bones[used[b]])
            for i in np.flatnonzero(weight[:, b]):
                group.add([int(i)], float(weight[i, b]), "REPLACE")
        ob.parent, ob.parent_type = rig, "OBJECT"
        ob.matrix_parent_inverse.identity()
        ob.matrix_basis.identity()
        mods = [m for m in ob.modifiers if m.type == "ARMATURE"]
        for m in mods or [ob.modifiers.new("Armature", "ARMATURE")]:
            m.object = rig
        if not mods:
            ob.modifiers.move(len(ob.modifiers) - 1, 0)
        ob.data.update()
    for r in rigs:
        bpy.data.objects.remove(r)
    context.view_layer.update()
    return True


def _joints(file):
    """{bone: (center, its axes)} from a figure's .dsf or a clone's .dsj, as DAZ Studio has them."""
    from math import radians
    from mathutils import Euler, Vector
    found = {}
    try:
        for n in _nodes(file, os.path.getmtime(file)) if file else ():
            both = [[v.get("value", 0) if isinstance(v, dict) else v for v in n.get(k) or ()]
                    for k in ("center_point", "orientation")]
            if all(len(v) == 3 for v in both):
                found[n["id"]] = (Vector(both[0]), Euler([radians(v) for v in both[1]]).to_matrix())
    except (OSError, EOFError, ValueError, AttributeError, KeyError, TypeError):
        pass
    return found


def _flat_feet(rig, rigs, meshes):
    """Some shoes are modelled for a foot that is bent already, and their joints say how far. Straightens those: the
    foot pose bends them again, together with the foot. Returns True when there were any."""
    from mathutils import Matrix
    utils = sys.modules[diffeo().__name__ + ".utils"]
    to_blender = Matrix([utils.d2b(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]).transposed().to_4x4()
    figure, _hair = _made_for([*meshes, *rigs])
    home = os.path.dirname(_library_file(_daz_file(rig)))
    plain = _joints(_library_file(_daz_file(rig)))
    if not any(b in plain for r in rigs for b in r.data.bones.keys() if re.search("foot", b, re.I)):
        plain = _joints(os.path.join(home, "Tools", "Clones", "Clone%s.dsj" % figure))
    changed = False
    for own in rigs:
        bent, turned = _joints(_library_file(_daz_file(own))), {}
        for foot, toe in (("l_foot", "l_toes"), ("r_foot", "r_toes"), ("lFoot", "lToe"), ("rFoot", "rToe")):
            if not all(b in j for b in (foot, toe) for j in (plain, bent)):
                continue
            (c0, a0), (c1, a1) = plain[foot], bent[foot]
            turn = a1 @ a0.inverted()
            if turn.to_quaternion().angle < 0.05 or (c1 + turn @ (plain[toe][0] - c0) - bent[toe][0]).length > 1.5:
                continue                                    # straight, or only other axes and not another shape
            below = [foot] + [b.name for b in own.data.bones[foot].children_recursive]
            for b in (b for b in below if b in plain and b in bent):
                (c0, a0), (c1, a1) = plain[b], bent[b]
                m = Matrix.Translation(c0) @ (a0 @ a1.inverted()).to_4x4() @ Matrix.Translation(-c1)
                turned[b] = to_blender @ m @ to_blender.inverted()
        for ob in (o for o in meshes if turned and o in own.children_recursive):
            okeys = ob.data.shape_keys
            base = [v.co.copy() for v in (okeys.reference_key.data if okeys else ob.data.vertices)]
            flat = _turn_joints(ob, own, base, turned)
            for points in [k.data for k in okeys.key_blocks] if okeys else []:
                for v, a, b in zip(points, base, flat):
                    v.co += b - a
            for v, b in zip(ob.data.vertices, flat):
                v.co = b
            ob.data.update()
            changed = True
    return changed


def _into_heels(path, context, rig, dirs):
    """Shoes with heels come with a pose for the feet: it is applied, unless the feet are posed already."""
    feet = [b for b in rig.pose.bones if re.match(r"[lr]_?foot$", b.name, re.I)]
    if any(b.matrix_basis.to_3x3().to_quaternion().angle > 0.05 for b in feet):
        return ""
    pose = _beside("footpose").beside(path, lambda f: duf_kind(f) in ("pose", "shape"))
    if pose:
        try:
            r = _apply_pose({"kind": "pose", "path": pose, "dirs": dirs}, context, rig, main_mesh(rig))
        except (TransferError, RuntimeError) as e:
            print("AssetLoom: %s: %s" % (pose, e))
            r = {"ok": False}
        if r["ok"] and any(b.matrix_basis.to_3x3().to_quaternion().angle > 0.05 for b in feet):
            return " The feet are in its foot pose, %s." % os.path.splitext(os.path.basename(pose))[0]
    return " Shoes with heels need their foot pose."


UNDER = "Hidden under "


PART_OF_FACE = re.compile(r"lash|brow|tear|eye|mouth|teeth|tongue|beard", re.I)


def _outer(name):
    """0 for underwear and the like, up to 3 for a coat."""
    for rank, words in ((0, r"bra(?![a-z])|brassi|pant(y|ies)|thong|brief|underwear|undies|bikini|swim|body ?suit|leotard|lingerie|"
                            r"sock|stocking|tights|pantyhose|legging|catsuit"),
                        (3, r"jacket|coat|cardigan|hoodie|blazer|cape|cloak|belt|harness|armou?r|vest(?![a-z])"),
                        (2, r"pants|jeans|trousers|shorts|skirt|shoe|boot|heel|sandal|overall")):
        if re.search(words, name, re.I):
            return rank
    return 1


def _loose_parts(ob):
    """The points of each piece of a mesh that is not joined to the rest."""
    root = list(range(len(ob.data.vertices)))

    def top(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    for e in ob.data.edges:
        a, b = map(top, e.vertices)
        root[a] = b
    parts = {}
    for i in range(len(root)):
        parts.setdefault(top(i), []).append(i)
    return list(parts.values())


PRESSED = {}            # what _layers pressed under other clothes: {(the piece, what lies on it): {point: how far it was moved}}; whoever uses it empties it


def _layers(rig, meshes):
    """Clothes over clothes: where underwear comes through the dress that lies on it, one of them gives way. Which one is
    on top is seen from where most of it lies. What is under goes in, but never into the skin; what is on top goes out where
    that is not enough. Only pairs with one of ``meshes``, the new ones, are looked at. Returns the names of what changed."""
    import numpy as np
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    body = main_mesh(rig)
    if body is None:
        return []
    way, mm = body.matrix_world.inverted(), body.dimensions.z / 1700 or 1

    def cloth(ob):
        n = len(ob.data.vertices)
        return ob.type == "MESH" and ob != body and 50 < n < 200000 and len(ob.data.polygons) > 30 and ob.find_armature() == rig \
            and not HAIRY.search(ob.name) and not PART_OF_FACE.search(ob.name) and not ob.hide_get() \
            and not len(getattr(sys.modules[diffeo().__name__ + ".utils"].dazRna(ob.data), "DazGraftGroup", ())) \
            and all(abs((way @ ob.matrix_world)[i][j] - (i == j)) < 1e-4 for i in range(4) for j in range(4))

    def places(ob):
        keys = ob.data.shape_keys
        return [v.co.copy() for v in (keys.reference_key.data if keys else ob.data.vertices)]

    def tree_of(ob, points):
        tris = [(v[0], v[i], v[i + 1]) for v in (p.vertices for p in ob.data.polygons) for i in range(1, len(v) - 1)]
        return BVHTree.FromPolygons(points, tris, all_triangles=True), tris

    worn = [o for o in rig.children_recursive if o.type == "MESH" and cloth(o)]
    new = [o for o in worn if o in meshes]
    if len(worn) < 2 or not new:
        return []
    skin, _tris = tree_of(body, places(body))
    at = {o.name: places(o) for o in worn}
    trees = {o.name: tree_of(o, at[o.name]) for o in worn}
    moved, pairs = {}, []

    def over(points, name):
        """[(how far a point is outside of that cloth, its outward side, the triangle)], only where they lie on each other."""
        out, (tree, tris) = {}, trees[name]
        for i, co in enumerate(points):
            hit, normal, tri, far = tree.find_nearest(co, 20 * mm)
            if hit is None:
                continue
            _on, outward, _t, _f = skin.find_nearest(co)
            if abs(normal.dot(outward)) < 0.5:
                continue                                            # an edge, a fold, a buckle that stands off
            normal = normal if normal.dot(outward) > 0 else -normal
            s = (co - hit).dot(normal)
            if far < mm or abs(s) > 0.8 * far:                      # over or under it, not beside it
                out[i] = s, normal, tri
        return out

    def shift(ob, by):
        points = at[ob.name]
        for i, d in by.items():
            points[i] = points[i] + d
        total = moved.setdefault(ob.name, {})
        for i, d in by.items():
            total[i] = total[i] + d if i in total else d
        trees[ob.name] = tree_of(ob, points)

    def press(low, top, by):
        shift(low, by)
        total = PRESSED.setdefault((low.name, top.name), {})
        for i, d in by.items():
            total[i] = total[i] + d if i in total else d.copy()

    for k, a in enumerate(worn):
        for b in worn[k + 1:]:
            if a not in new and b not in new or a.parent == b or b.parent == a:         # a buckle belongs on its shorts
                continue
            seen = over(at[a.name], b.name)
            if len(seen) < 30:
                continue
            above = sum(s > 0 for s, _n, _t in seen.values()) / len(seen)
            top, low = (a, b) if above > 0.5 else (b, a)
            if 0.3 < above < 0.7:                                   # as close to the skin: what they are says it, or the last one
                ranks = [_outer(o.name) + (0.5 if o in new else 0) for o in (a, b)]
                top, low = (a, b) if ranks[0] > ranks[1] else (b, a) if ranks[1] > ranks[0] else (top, low)
            pairs.append((top, low))
            back = over(at[b.name], a.name)
            if all((s > 0) == (top == a) for s, _n, _t in seen.values()) and all((s > 0) == (top == b) for s, _n, _t in back.values()):
                continue                                            # nothing comes through
            by = {}
            for i, (s, n, _t) in over(at[low.name], top.name).items():
                if s > -1.5 * mm:
                    co = at[low.name][i]
                    on, out, _t, _f = skin.find_nearest(co)
                    room = (co - on).dot(out) - 0.4 * mm            # as far as the skin lets it
                    if room > 0:
                        by[i] = -n * min(s + 2 * mm, room)
            press(low, top, by)
            by, tree = {}, trees[top.name][0]
            for part in _loose_parts(low):                      # a bow on it: as a whole, also into the skin
                if len(part) > 0.2 * len(at[low.name]):
                    continue
                most, inward = 0, None
                for i in part:
                    co = at[low.name][i]
                    on, out, _t, _f = skin.find_nearest(co)
                    high = (co - on).dot(out)
                    hit = tree.ray_cast(on, out, high)[3] if 0 < high < 30 * mm else None
                    if hit is not None and high - hit + mm > most:
                        most, inward = high - hit + mm, -out
                if inward is not None:
                    by.update((i, inward * most) for i in part)
            press(low, top, by)
            for _ in range(3):
                by, tris = {}, trees[top.name][1]
                for s, n, t in over(at[low.name], top.name).values():
                    if -1.2 * mm < s < 8 * mm:                      # smoothing the surface moves it a little, too
                        for v in tris[t]:
                            if v not in by or by[v].length < s + 1.5 * mm:
                                by[v] = n * (s + 1.5 * mm)
                if not by:
                    break
                push = np.zeros((len(at[top.name]), 3))
                for v, d in by.items():
                    push[v] = d
                around = _around(np.array([e.vertices[:] for e in top.data.edges], dtype=int).reshape(-1, 2), len(push))
                for _round in range(8):                             # the cloth around it comes along
                    spread = _smooth(push, around, np.ones(len(push)), 1)
                    push = np.where((np.linalg.norm(spread, axis=1) > np.linalg.norm(push, axis=1))[:, None], spread, push)
                shift(top, {int(v): Vector(push[v]) for v in np.flatnonzero(np.linalg.norm(push, axis=1) > 0.02 * mm)})
    done = []
    for o in worn:
        by = {i: d for i, d in moved.get(o.name, {}).items() if d.length > 1e-7}
        if by:
            keys = o.data.shape_keys
            for data in [o.data.vertices] + [k.data for k in keys.key_blocks] if keys else [o.data.vertices]:
                for i, d in by.items():
                    data[i].co += d
            o.data.update()
            done.append(o.name)
    pairs.sort(key=lambda p: sum(p[0] == low for _top, low in pairs))           # from the outside in
    for top, low in pairs:
        tree, tris = trees[top.name]
        under = {i: (tri, tree.find_nearest(at[low.name][i])[0]) for i, (s, _n, tri) in over(at[low.name], top.name).items()
                 if -8 * mm < s < 0}
        _bend_along(top, low, {i: (tris[t], _shares([at[top.name][v] for v in tris[t]], on)) for i, (t, on) in under.items()})
    return done


def _shares(corners, on):
    """How much each corner of a triangle counts at a point on it."""
    a, b, c = corners
    whole = (b - a).cross(c - a)
    size = whole.length_squared
    if size < 1e-20:
        return 1.0, 0.0, 0.0
    v = min(max((on - a).cross(c - a).dot(whole) / size, 0), 1)
    w = min(max((b - a).cross(on - a).dot(whole) / size, 0), 1 - v)
    return 1 - v - w, v, w


def _bend_along(top, low, under):
    """Where one piece of clothing lies right under another, it takes over how that one bends and changes shape, so it
    stays under it in a pose. ``under``: {point of ``low``: (three points of ``top``, their shares)}. Around it goes over
    into its own way bit by bit."""
    import numpy as np
    n = len(low.data.vertices)
    if len(under) < 30:
        return
    names = sorted({g.name for ob in (top, low) for g in ob.vertex_groups} & {b.name for b in low.find_armature().data.bones})
    col = {x: k for k, x in enumerate(names)}

    def weights(ob):
        out, of = np.zeros((len(ob.data.vertices), len(names)), dtype=np.float32), [col.get(g.name) for g in ob.vertex_groups]
        for v in ob.data.vertices:
            for g in v.groups:
                if of[g.group] is not None:
                    out[v.index, of[g.group]] = g.weight
        return out
    points = np.array(sorted(under))
    corners, shares = np.array([under[i][0] for i in points]), np.array([under[i][1] for i in points])[:, :, None]
    around = _around(np.array([e.vertices[:] for e in low.data.edges], dtype=int).reshape(-1, 2), n)
    much = np.zeros((n, 1))
    much[points] = 1
    much = np.minimum(much, _smooth(much, around, np.ones(n), 6))
    own, new = weights(low), np.zeros((n, len(names)))
    new[points] = (weights(top)[corners] * shares).sum(1)
    if np.median(np.abs(new[points] - own[points]).sum(1)) > 1.2:
        return                                  # a pack or a piece of armour hangs on a few bones: a shirt goes with the body
    new = own + much * (new - own)
    changed = np.flatnonzero(np.abs(new - own).max(1) > 0.004)
    groups = {}
    for i in changed:
        for k in np.flatnonzero((new[i] > 0.002) | (own[i] > 0)):
            name = names[k]
            group = groups.get(name) or groups.setdefault(name, low.vertex_groups.get(name) or low.vertex_groups.new(name=name))
            if new[i, k] > 0.002:
                group.add([int(i)], float(new[i, k]), "REPLACE")
            else:
                group.remove([int(i)])
    mine, others = low.data.shape_keys, top.data.shape_keys
    if not mine or not others:
        return

    def offsets(keys, key, size):
        a, b = np.zeros(size * 3, dtype=np.float32), np.zeros(size * 3, dtype=np.float32)
        key.data.foreach_get("co", a)
        keys.reference_key.data.foreach_get("co", b)
        return (a - b).reshape(-1, 3)
    for key in mine.key_blocks:
        its = others.key_blocks.get(key.name)
        if key == mine.reference_key or its is None:
            continue
        d, t = offsets(mine, key, n), np.zeros((n, 3))
        t[points] = (offsets(others, its, len(top.data.vertices))[corners] * shares).sum(1)
        base = np.zeros(n * 3, dtype=np.float32)
        mine.reference_key.data.foreach_get("co", base)
        key.data.foreach_set("co", (base.reshape(-1, 3) + d + much * (t - d)).astype(np.float32).ravel())


def hide_under(rig, meshes):
    """Shoes, gloves and suits can say which parts of the body are not to be seen while they are worn:
    DAZ Studio hides those, so toes don't show through a shoe. Does the same with a Mask modifier on
    the body, one for each item. Returns the names of the items it did this for."""
    body = main_mesh(rig)
    if body is None:
        return []
    for m in [m for m in body.modifiers if m.type == "MASK" and m.name.startswith(UNDER)]:
        if not any(o.type == "MESH" and (UNDER + o.name)[:63] == m.name for o in rig.children_recursive):
            group = body.vertex_groups.get(m.vertex_group)          # that item was taken off
            body.modifiers.remove(m)
            if group:
                body.vertex_groups.remove(group)
    rna, done = sys.modules[diffeo().__name__ + ".utils"].dazRna, []
    count, polys = len(body.data.vertices), body.data.polygons
    for ob in meshes:
        if ob == body or ob.type != "MESH":
            continue
        data, name = rna(ob.data), (UNDER + ob.name)[:63]
        hidden = {e.a for e in getattr(data, "DazMaskGroup", ())}
        # a part that is joined to the skin (it has pairs of points) is not worn; other counts: another figure
        if not hidden or len(getattr(data, "DazGraftGroup", ())) or data.DazVertexCount != count \
                or max(hidden) >= len(polys) or name in body.modifiers:
            continue
        seen = {v for p in polys if p.index not in hidden for v in p.vertices}
        points = [i for i in range(count) if i not in seen]
        if not points:
            continue
        group = body.vertex_groups.new(name=name)
        group.add(points, 1.0, "REPLACE")
        mask = body.modifiers.new(name, "MASK")
        mask.vertex_group, mask.invert_vertex_group = group.name, True
        first = next((i for i, m in enumerate(body.modifiers) if m.type in ("SUBSURF", "MULTIRES")), None)
        if first is not None:
            body.modifiers.move(len(body.modifiers) - 1, first)
        done.append(ob.name)
    return done


def _keys_near(body, meshes):
    """The body's shape keys that move the skin next to these items. The others would change nothing there, and handing each
    of them over takes seconds for hair with very many strands."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    names = _body_keys(body)
    if not names or not meshes:
        return names
    if sum(len(o.data.vertices) for o in meshes if HAIRY.search(o.name)) > 500000:
        return []                                               # minutes and gigabytes, for folds no strand shows
    keys = body.data.shape_keys
    base = np.empty(len(body.data.vertices) * 3, dtype=np.float32)
    keys.reference_key.data.foreach_get("co", base)
    faces = [p.vertices[:] for p in body.data.polygons]
    tree = BVHTree.FromPolygons([v.co for v in keys.reference_key.data], faces)
    touched = np.zeros(len(body.data.vertices), dtype=bool)
    way = body.matrix_world.inverted()
    dense = False
    for o in meshes:
        turn = way @ o.matrix_world
        verts = list(o.data.vertices)
        for v in verts[::max(1, len(verts) // 20000)]:
            face = tree.find_nearest(turn @ v.co)[2]
            if face is not None:
                touched[list(faces[face])] = True
        dense = dense or len(verts) > 100000 and bool(HAIRY.search(o.name))
    edges = np.array([e.vertices[:] for e in body.data.edges], dtype=int).reshape(-1, 2)
    for _ in range(3):                                          # and a little around it
        side = touched[edges].any(1)
        touched[edges[side].ravel()] = True
    if dense:                                                   # strands on the shoulders needn't follow a bent elbow
        head = {g.index for g in body.vertex_groups if g.name.lower().startswith(("head", "neck"))}
        touched &= np.array([any(g.group in head and g.weight > .2 for g in v.groups) for v in body.data.vertices], dtype=bool)
    small = 1e-5 * float(np.ptp(base.reshape(-1, 3)[:, 2]))
    found, co = [], np.empty_like(base)
    for n in names:
        keys.key_blocks[n].data.foreach_get("co", co)
        if (np.abs(co - base).reshape(-1, 3)[touched] > small).any():
            found.append(n)
    return found


def _figure_name(rig):
    """The figure a character is, the way _made_for writes it: "genesis9", "genesis8female"."""
    return re.sub(r"[ _]|\.dsf$|(?<=genesis8)[_.]1", "", os.path.basename(_figure_file(rig)))


_NEWER = {"necklower": "neck1", "neckupper": "neck2", "neck": "neck1", "abdomenlower": "spine1", "abdomenupper": "spine2",
          "abdomen": "spine1", "abdomen2": "spine2", "chestlower": "spine3", "chestupper": "spine4", "chest": "spine3",
          "collar": "shoulder", "shldr": "upperarm", "shldrbend": "upperarm", "shldrtwist": "upperarmtwist1",
          "forearmbend": "forearm", "forearmtwist": "forearmtwist1", "thighbend": "thigh", "thightwist": "thightwist1", "toe": "toes"}


def _joint(name):
    """The same word for a joint in all figures: Genesis 8 writes lHand and lShldrBend for l_hand and l_upperarm."""
    plain = re.sub(r"[_ ]", "", name).lower()
    side, rest = (plain[0], plain[1:]) if plain[:1] in "lr" and plain[1:] in _NEWER else ("", plain)
    return side + _NEWER.get(rest, rest)


def _bone(rig, name):
    """The character's bone of this name, also when the name is that of another figure."""
    plain = {re.sub(r"[_ ]", "", b.name).lower(): b.name for b in rig.data.bones}
    return plain.get(re.sub(r"[_ ]", "", name).lower()) or \
        next((b.name for b in rig.data.bones if _joint(b.name) == _joint(name)), "")


_FIGURES = ("Genesis/Base/Genesis", "Genesis 2/Female/Genesis2Female", "Genesis 2/Male/Genesis2Male",
            "Genesis 3/Female/Genesis3Female", "Genesis 3/Male/Genesis3Male", "Genesis 8/Female/Genesis8Female",
            "Genesis 8/Male/Genesis8Male", "Genesis 9/Base/Genesis9")


@functools.lru_cache(maxsize=16)
def _figure_joints(file, _changed):
    """{joint: its place} of a figure that nobody turned, and {bone name: joint}."""
    from mathutils import Vector
    d2b, places, names = sys.modules[diffeo().__name__ + ".utils"].d2b, {}, {}
    for n in _nodes(file, _changed):
        try:
            at = {c["id"]: c.get("value", 0) for c in n["center_point"]}
            places[_joint(n["id"])] = Vector(d2b([at["x"], at["y"], at["z"]]))
            names[n["id"]] = _joint(n["id"])
        except (KeyError, TypeError):
            continue
    return places, names


def _joints_of(file):
    try:
        return _figure_joints(file, os.path.getmtime(file)) if file else ({}, {})
    except (OSError, EOFError, ValueError, AttributeError):
        return {}, {}


def _axes(places, joint):
    """How a hand, or an arm or leg, points in this figure; None when that says nothing about turning."""
    from mathutils import Matrix
    side = joint[:1]
    if re.match(r"[lr](hand|thumb|index|mid|ring|pinky)", joint):
        one, two, three = (places.get(side + k) for k in ("hand", "index1", "pinky1"))
    else:
        after = {"upperarm": "forearm", "upperarmtwist1": "forearm", "forearm": "hand", "forearmtwist1": "hand", "shoulder": "upperarm",
                 "thigh": "shin", "thightwist1": "shin", "shin": "foot"}.get(joint[1:])
        one, two, three = places.get(joint), places.get(side + after) if after else None, None
        if one is not None and two is not None:
            return (two - one).normalized()
    if one is None or two is None or three is None:
        return None
    x = ((two + three) / 2 - one).normalized()
    z = x.cross(two - three).normalized()
    return Matrix((x, z.cross(x), z)).transposed()


def _said_figure(path):
    """The figure that a folder or file name gives last: "genesis8female" for "Genesis 8 Female", "G8F" or "G8.1F"."""
    found = ""
    for number, sex in re.findall(r"(?<![A-Za-z0-9])(?:Genesis ?|G)([2389])(?:[._ ]?1)?[ _]?(Female|Male|F|M)?(?![A-Za-z0-9])", path, re.I):
        if number == "9" or sex:
            found = "genesis9" if number == "9" else "genesis%s%s" % (number, "female" if sex[0] in "fF" else "male")
    return found


def _from_figure(rig, name, bone, places, said=""):
    """The move from the hand (or another bone, ``name``) of the figure a prop was placed on to the same ``bone`` of this
    character: Genesis 3 holds its arms out, Genesis 9 lets them hang. None when it is the character's own figure.
    ``places``: some points of the prop. ``said``: the figure its file or folder names; else the nearest hand tells."""
    from mathutils import Matrix, Vector
    best, own = None, re.sub(r"base$", "", _figure_name(rig))
    for f in _FIGURES:
        file = _library_file("data/DAZ 3D/%s.dsf" % f)
        there, names = _joints_of(file)
        if name in names:
            far = min((Vector(p) - there[names[name]]).length for p in places)
            called = f.rsplit("/", 1)[1].lower()
            far -= there["head"].length * (.06 if called == said else .03 if called == own else 0) if "head" in there else 0
            if best is None or far < best[0]:
                best = far, called, there
    if best is None or best[1] == own:
        return None
    joint, there = _joint(name), best[2]
    here = _joints_of(_library_file(_daz_file(rig)))[0]
    a, b, turn = _axes(there, joint), _axes(here, joint), Matrix()
    if a is not None and b is not None:
        turn = (b @ a.transposed() if isinstance(a, Matrix) else a.rotation_difference(b).to_matrix()).to_4x4()
    return Matrix.Translation(rig.data.bones[bone].head_local) @ turn @ Matrix.Translation(-there[joint])


def _is_empty(path):
    """Some makers put headings and notes between their items: files with a picture and nothing in them."""
    try:
        doc = _read_duf(path)
        scene = doc.get("scene")
        return isinstance(scene, dict) and not any(scene.values()) and not any(k.endswith("_library") and v for k, v in doc.items())
    except (OSError, EOFError, ValueError, AttributeError):
        return False


def _named_bones(path):
    """The bones a ring, bag or sword is to go on, as its file says it."""
    try:
        return _bones_of((_read_duf(path).get("scene") or {}).get("nodes") or ())
    except (OSError, EOFError, ValueError, AttributeError):
        return []


def _bones_of(nodes):
    from urllib.parse import unquote
    return [m.group(1) for n in nodes for m in [re.search(r"@selection/([^/:]+):", unquote(str(n.get("parent"))))] if m]


def _hang(path, context, rig, new):
    """A flower, clip or earring that doesn't bend: it goes on the bone its file names, or on the one the skin next to it
    has. Returns what wear() returns, None when this is something to wear, or nothing for a person at all."""
    try:
        nodes = (_read_duf(path).get("scene") or {}).get("nodes") or ()
    except (OSError, EOFError, ValueError, AttributeError):
        return None
    tops = [n for n in nodes if not str(n.get("parent") or "").startswith("#")]
    if not tops or any(n.get("conform_target") for n in nodes):
        return None
    body, meshes = main_mesh(rig), [o for o in new if o.type == "MESH" and o.data.vertices]
    have = {b.name for b in rig.data.bones}
    if body is None or not meshes or any(o.type == "ARMATURE" and len(have & {b.name for b in o.data.bones}) > 2 for o in new):
        return None
    wants = [(n.get("label") or n.get("name") or "", b) for n in tops for b in _bones_of([n]) if _bone(rig, b)]
    roots = [o for o in new if o.parent not in new]
    if len({b for _label, b in wants}) > 1:                     # one for each hand
        pairs = [(o, next((b for label, b in wants if label and re.sub(r"\.\d+$", "", o.name).startswith(label)), ""))
                 for o in roots if any(x in meshes for x in (o, *o.children_recursive))]
        done = [_hang_on(context, rig, body, [o, *o.children_recursive], b, path) for o, b in pairs]
    else:
        done = [_hang_on(context, rig, body, new, wants[0][1] if wants else "", path)]
    if not all(done):
        return None
    on = " and the ".join(dict.fromkeys(re.sub(r"^(l|r)_?(?=[A-Z]|(?<=_))", lambda m: "left " if m.group(1) == "l" else "right ", b)
                                        .replace("_", " ").lower() for b in (re.sub(r"(twist|bend|lower|upper)?\d*$", "", x, flags=re.I) for x in done)))
    names = [o.name for o in meshes]
    return {"worn": True, "meshes": names, "keys": 0, "message": "%s is on the %s of %s and follows its poses." % (
        re.sub(r" Mesh$", "", names[0]) if len(names) == 1 else os.path.splitext(os.path.basename(path))[0], on, rig.name)}


def _hang_on(context, rig, body, new, name, path):
    """Puts these objects on the bone of this name, or without one on the bone of the skin next to them. The bone, or ""."""
    import numpy as np
    from mathutils import Matrix, Vector
    bone = _bone(rig, name) if name else ""
    meshes, have = [o for o in new if o.type == "MESH" and o.data.vertices], {b.name for b in rig.data.bones}
    if not meshes:
        return ""
    keys = body.data.shape_keys
    now = np.array([v.co[:] for v in (keys.reference_key.data if keys else body.data.vertices)])
    figure = _made_for([o for o in new if o.type in ("MESH", "ARMATURE")])[0].lower()
    figure = "genesis" if figure == "genesisbase" else figure
    own = _figure_name(rig)
    was = _original_shape(body, len(now)) if not figure or figure != "genesis" and own.startswith(figure) or figure.startswith(own) else \
        _clone_shape(rig, len(now), re.sub(r"Base$", "", _made_for(new)[0]))
    was = now if was is None else np.array([v[:] for v in was])
    context.view_layer.update()
    back = rig.matrix_world.inverted()
    places = []
    for o in meshes:
        step = max(1, len(o.data.vertices) // 300)
        places += [(back @ o.matrix_world @ v.co)[:] for v in list(o.data.vertices)[::step]]
    far = np.full(len(was), np.inf)
    for p in places:
        far = np.minimum(far, ((was - np.array(p)) ** 2).sum(1))
    near = np.argsort(far)[:40]
    tall = was[:, 2].max() - was[:, 2].min()
    if not bone:
        if far[near[0]] ** .5 > .03 * tall or was[near, 2].min() < .04 * tall:
            return ""                                           # it stands on the floor, or somewhere in the room
        weight = {}
        for i in near:
            for g in body.data.vertices[int(i)].groups:
                n = body.vertex_groups[g.group].name
                if n in have:
                    weight[n] = weight.get(n, 0) + g.weight
        bone = max(weight, key=weight.get) if weight else ""
        up = rig.data.bones.get(bone)
        bone = next((b.name for b in up.parent_recursive if b.name.lower() == "head"), bone) if up else ""       # not on an ear
    if not bone:
        return ""
    move = (_from_figure(rig, name, bone, places, _said_figure(path) or figure) if name else None) or Matrix.Translation(Vector((now[near] - was[near]).mean(0)))
    b, pb = rig.data.bones[bone], rig.pose.bones[bone]
    turn = rig.matrix_world @ pb.matrix @ b.matrix_local.inverted() @ move @ back
    for o in [o for o in new if o.parent not in new]:
        place = turn @ o.matrix_world
        o.parent, o.parent_type, o.parent_bone = rig, "BONE", bone
        context.view_layer.update()
        o.matrix_world = place
    context.view_layer.update()
    return bone


def _lighten(meshes):
    """Hair and lace with very many faces: Blender shows them without smoothing while you work. The render keeps it."""
    for o in meshes:
        for m in o.modifiers:
            if m.type == "SUBSURF" and m.show_viewport and len(o.data.polygons) * 4 ** m.levels > 1500000:
                m.show_viewport = False


def _clear_ghosts(rig, new):
    """Hair can sit on an invisible cap, which Diffeomorphic leaves behind without its bones."""
    for o in [o for o in bpy.data.objects if o in new and o.type == "MESH" and o.parent is None]:
        arms = [m for m in o.modifiers if m.type == "ARMATURE"]
        if o.hide_get() or o.hide_viewport or o.hide_render:
            bpy.data.objects.remove(o)
        elif arms and not any(m.object for m in arms):
            for m in arms:
                m.object = rig
            o.parent = rig
            o.matrix_parent_inverse.identity()


def wear(context, rig, new, fit=True):
    """Put newly imported clothing or hair on a character that is in the scene: its shape follows
    the character's morphs, and its bones become the character's, so it follows every pose.
    Nothing else in the scene is changed. ``new``: the imported objects. ``fit``: False when
    they have the character's shape already.
    Returns {"worn", "message", "meshes", "keys"}."""
    body = main_mesh(rig)
    rigs = [o for o in new if o.type == "ARMATURE"]
    meshes = [o for o in new if o.type == "MESH"]
    _lighten(meshes)
    made = _beside("dazskirt").remember(meshes)
    names = [o.name for o in meshes]
    have, refitted = set(rig.data.bones.keys()), False
    straightened = fit and bool(rigs) and _flat_feet(rig, rigs, meshes)
    for r in rigs:
        own = set(r.data.bones.keys())
        same = len(own & have)
        # made for another figure (Genesis 8 clothing, Genesis 9 character): only a few names agree
        if own and same < 20 and same * 2 < len(own) and not (
                same > 2 and _figure_name(rig) and _made_for([*meshes, *rigs])[0].lower().startswith(_figure_name(rig))):
            own_one = _made_for([*meshes, *rigs])[0].lower().startswith(_figure_name(rig) or "?")
            refitted = body is not None and _refit(context, rig, body, rigs, meshes)
            if refitted:
                refitted = "own" if own_one else refitted
                break
            return {"worn": False, "meshes": names, "keys": 0, "message":
                    "Imported, but not put on %s: it is made for another figure (%d of its %d bones match). Fit it "
                    "to this figure in DAZ Studio and send the scene." % (rig.name, same, len(own))}
    if not rigs:
        return {"worn": False, "meshes": names, "keys": 0,
                "message": "Imported, but it has no bones, so it can't follow %s. If it belongs on the "
                "body, parent it to a bone by hand." % rig.name}
    # Merging works on every visible rig below the character: keep ones that were there out of it
    others = [o for o in rig.children_recursive if o.type == "ARMATURE" and o not in new and not o.hide_get()]
    rig_names, keys, note = [] if refitted else [o.name for o in rigs], 0, ""
    for o in others:
        o.hide_set(True)
    for r in rigs if not refitted else ():      # an extra part that is off in the file: merging leaves out bones it can't see
        r.hide_viewport = False
        r.hide_set(False)
    try:
        for r in rigs if not refitted else ():
            if r.parent is None or r.parent not in new:
                r.parent = rig
                r.parent_type = "OBJECT"
                r.matrix_parent_inverse.identity()
                r.matrix_basis.identity()
        context.view_layer.update()
        fitted = None
        if body is not None:
            fitted = _fit_to_shape(rig, body, meshes) if fit and not refitted else False
            if fit:
                _keep_skin_in(rig, body, meshes, bool(fitted))
                try:
                    _beside("dazskirt").refit(rig, body, meshes, made)
                except Exception:               # it is fitted, only not as evenly
                    traceback.print_exc()
        solid = [o for o in meshes if len(o.data.polygons)]     # hair made of lines can't take shapes: it follows the head
        shapes = _keys_near(body, solid) if solid else []
        if shapes:
            _activate(context, body)
            for o in solid:
                o.select_set(True)
            try:
                _run("transfer_shapekeys", selection=shapes)
            except TransferError as e:
                note = " Its shape doesn't follow the character's morphs: %s" % e
            keys = max([len(_body_keys(o)) for o in meshes] or [0])
        _activate(context, rig)
        if not refitted:
            _run("merge_rigs")
        left = [n for n in rig_names if n in bpy.data.objects]      # merged rigs are gone
    finally:
        for o in others:
            o.hide_set(False)
        _activate(context, rig)                  # the next item goes on the same character
    if left:
        raise TransferError("Diffeomorphic kept its bones apart from the character's.")
    _refresh_drivers(rig, *[o.data.shape_keys for o in meshes if o.data.shape_keys])
    _clear_ghosts(rig, new)
    here = {o.name for o in bpy.data.objects}
    names = [n for n in names if n in here]
    meshes = [bpy.data.objects[n] for n in names]
    context.view_layer.update()
    own = [n for n, o in zip(names, meshes) if o.parent not in meshes]       # without the buttons that hang on it
    msg = "%s is on %s and follows its poses" % (re.sub(r" Mesh$", "", own[0]) if len(own) == 1 else
                                                         "The hair" if any(HAIRY.search(n) for n in names) else "The clothing", rig.name)
    msg += " and %d of its morphs." % keys if keys else "."
    if refitted:
        note = (" It was fitted to the character's own body shape." if refitted == "own" else
                " It is made for another figure and was fitted to this one.") + note
    elif fitted:
        note = " It was fitted to the character's own body shape." + note
    elif fitted is None:
        note += " The figure's original shape couldn't be compared, so clothing for a changed body may not fit: " \
                "dress it in DAZ Studio and send the scene then."
    skirts = _beside("dazskirt")
    before = skirts.remember([o for o in rig.children_recursive if o.type == "MESH" and o != body])
    if _layers(rig, meshes):
        try:
            skirts.even(rig, body, [bpy.data.objects[n] for n in before], before)
        except Exception:                       # they are apart, only not as evenly
            traceback.print_exc()
        note += " Where layers of clothing came through each other, they were set apart."
    under = hide_under(rig, meshes)
    if under:
        note += " The skin under %s is hidden, as in DAZ Studio." % " and ".join(n.removesuffix(" Mesh") for n in under)
    low = min((v.co.z for o in meshes for v in o.data.vertices), default=0)
    heels = straightened or body is not None and low < min(v.co.z for v in body.data.vertices) - 0.01 * body.dimensions.z
    return {"worn": True, "message": msg + note, "meshes": names, "keys": keys, "heels": heels}


def _apply_morphs(mod, context, rig, mesh, value):
    path = mod["path"]
    if path.lower().endswith(".duf"):
        # shape / character preset: Diffeomorphic loads the preset's morph values as a pose
        only = [o for o in mod.get("meshes") or () if o != mesh]
        dials = bring_dials(path, context, rig, only, mod.get("dirs") or ())
        all_of = [mesh] * bool(mesh) + (only or [o for o in rig.children if o.type == "MESH" and o != mesh])
        _activate(context, rig)
        before = [_mesh_positions(o, context) for o in all_of]
        try:
            _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path),
                 useClearMorphs=False)
        except TransferError as e:
            return {"ok": False, "message": "Diffeomorphic couldn't load the preset: %s" % e}
        there = _turn_own(path, context, rig, [o for o in all_of if o != mesh])
        moved = sum(_moved(b, _mesh_positions(o, context)) for b, o in zip(before, all_of))
        ok = moved > 0
        if there and not ok:
            return {"ok": True, "message": "Nothing to change: it already looks like that.", "detail": {"moved": 0}}
        return {"ok": ok, "message": _with_dials("Applied; %d vertices changed." % moved, dials) if ok else
                "Loaded, but nothing changed." + (_other_figure(path, rig) or " The morphs it sets are not in your DAZ "
                "library, or it is for something that isn't in the scene."), "detail": {"moved": moved}}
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


@contextlib.contextmanager
def parked_too(dirs):
    """Diffeomorphic finds files in ``dirs`` (the DAZ libraries) and in their parked morph packs."""
    mod = ensure_diffeo()
    set_content_dirs(dirs)
    usual = list(mod.get_global_setting("contentDirs") or [])
    set_content_dirs([p for d in dirs for p in parked_roots(d)])
    try:
        yield
    finally:
        mod.set_global_setting("contentDirs", usual)


def add_sliders(context, rig, what, dirs=()):
    """Load the face sliders or the joint corrections of a character. ``dirs``: the DAZ libraries.
    Parked morphs are read where they are. Returns how many morphs arrived."""
    mesh = main_mesh(rig)
    if mesh is None:
        raise TransferError("%s has no body mesh." % rig.name)
    ensure_diffeo()

    def look_again():                        # Diffeomorphic remembers the morph files it found before
        try:
            sys.modules[diffeo().__name__ + ".morphing"].MP.setupMorphPaths(True)
        except (AttributeError, KeyError):
            pass
    was, active = _morphs_on(rig), context.view_layer.objects.active
    picked = [o for o in context.view_layer.objects if o.select_get()]
    _activate(context, rig)
    try:
        with parked_too(dirs):
            look_again()
            _run("import_standard_morphs", ignoreHdMorphs=True, **{k: True for k in SLIDERS[what]})
    finally:
        look_again()
        for o in context.view_layer.objects:
            o.select_set(o in picked)
        context.view_layer.objects.active = active
    _refresh_drivers(rig, rig.data, *[o.data.shape_keys for o in rig.children_recursive
                                      if o.type == "MESH" and o.data.shape_keys])
    return max(len(now - before) for now, before in zip(_morphs_on(rig), was))    # a morph can be both


_found = {}


def _morph_files(mesh):
    """{name in small letters: file} of the morphs of a mesh's item, in the content folders."""
    home = _figure_file(mesh).lstrip("/").rsplit("/", 1)[0]
    if not home:
        return {}
    roots = tuple(diffeo().get_global_setting("contentDirs") or ())
    when, out = _found.get((home, roots), (0, {}))
    if time.time() - when < 300:                # a figure can have 20,000: not again for each expression
        return out
    out = {}
    for root in roots:
        for folder, _subs, files in os.walk(os.path.join(root, *_url(mesh).lstrip("/").split("/")[:-1], "Morphs")):
            for f in files:
                if f.lower().endswith(".dsf"):
                    out.setdefault(f[:-4].lower(), os.path.join(folder, f))
    _found[(home, roots)] = time.time(), out
    return out


def bring_dials(path, context, rig, first=(), dirs=()):
    """A pose, an expression or a shape turns dials. The ones the character doesn't have yet are
    loaded from the library, with the dials those turn. ``first``: the meshes the preset is made for.
    Returns how many files were loaded."""
    dazshape = _beside("dazshape")
    try:
        dials = dazshape.preset_dials(_read_duf(path))
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return 0
    body = main_mesh(rig)
    others = [o for o in rig.children if o.type == "MESH"]
    meshes = list(dict.fromkeys([*first, *([body] if body else []), *others]))

    def missing():
        have = {k.lower() for k in rig.keys()}
        for o in meshes:
            have |= {k.lower() for k in _body_keys(o)}
        for o in first:                       # see _turn_own
            have |= {k.lower().rsplit("-0x", 1)[0] for k in _body_keys(o)}
        return [d for d in dials if d.lower() not in have]
    want, count = missing(), 0
    if not want:
        return 0
    active = context.view_layer.objects.active

    def read(file):
        try:
            return _read_duf(file)
        except (OSError, EOFError, ValueError):
            return None
    with parked_too(dirs) if dirs else contextlib.nullcontext():
        for ob in meshes:
            if not want:
                break
            known = _morph_files(ob)
            files = [known[d.lower()] for d in want if d.lower() in known]
            if not files:
                continue
            files = [f for f in dazshape.needs(files, read, _library_file)
                     if os.path.splitext(os.path.basename(f))[0].lower() not in {k.lower() for k in rig.keys()}]
            _activate(context, ob)
            try:
                _run("import_custom_morphs", selection=files, treatHD="CREATE")
                count += len(files)
            except TransferError as e:
                print("AssetLoom: dials for %s: %s" % (os.path.basename(path), e))
            want = missing()
    if count:
        _refresh_drivers(rig, rig.data, *[o.data.shape_keys for o in meshes if o.data.shape_keys])
        context.view_layer.update()
    context.view_layer.objects.active = active
    return count


def _turn_own(path, context, rig, meshes):
    """The dials of clothing and hair. Diffeomorphic gives each item its own ("Sitting-0xa81e75f"), and a preset names them
    without that ending, so it would leave them alone, also the ones it takes back to zero. Returns whether there were any."""
    try:
        dials = _beside("dazshape").preset_dials(_read_duf(path), zeros=True)
    except (OSError, EOFError, ValueError, AttributeError, TypeError):
        return False
    ends = {k.name.rsplit("-0x", 1)[1] for o in meshes if o.data.shape_keys for k in o.data.shape_keys.key_blocks if "-0x" in k.name}
    there = False
    for name, value in dials.items():
        for prop in [p for p in ("%s-0x%s" % (name, e) for e in ends) if p in rig.keys()]:
            rig[prop], there = float(value), True
    if there:
        rig.update_tag()
        _refresh_drivers(rig, rig.data, *[o.data.shape_keys for o in meshes if o.data.shape_keys])
        context.view_layer.update()
    return there


def _with_dials(message, count):
    return message + (" %d morph%s it needs came along." % (count, "" if count == 1 else "s") if count else "")


def _daz_props(ob):
    mod = sys.modules.get(getattr(diffeo(), "__name__", "import_daz") + ".utils")
    return mod.dazRna(ob) if hasattr(mod, "dazRna") else ob


def _other_figure(path, rig):
    return _beside("dazpose").other_figure(path, getattr(_daz_props(rig), "DazMesh", ""))


def _nothing_moved(path, rig):
    """Why a pose or an expression changed nothing, as far as its file tells."""
    from urllib.parse import unquote
    other = _other_figure(path, rig)
    try:
        moves = (_read_duf(path).get("scene") or {}).get("animations") or ()
        urls = [unquote(str(a.get("url"))) for a in moves]
        turned = [u for u, a in zip(urls, moves) if any(k[1] for k in a.get("keys") or ())]      # many are set to zero
    except (OSError, EOFError, ValueError, AttributeError, TypeError, IndexError):
        urls = turned = []
    parts = {m.group(1) for u in urls for m in [re.search(r"@selection/([^:?]+):", u)] if m}
    dials = {m.group(1) for u in turned for m in [re.search(r"@selection#([^:?/]+):\?value", u)] if m}
    if parts and not other and not any(_bone(rig, p.rsplit("/", 1)[-1]) for p in parts):
        return "Nothing moved: this is for something with parts %s doesn't have (%s). Select that item first." % (
            rig.name, ", ".join(sorted(parts)[:3]))
    if dials and not parts and not other:
        have = set(rig.keys()) | set(rig.data.keys())
        lost = sorted(d for d in dials if d not in have)
        if lost:
            return "Nothing moved: %s doesn't have the dials it sets (%s%s)." % (
                rig.name, ", ".join(lost[:3]), " and %d more" % (len(lost) - 3) if len(lost) > 3 else "")
    return "Loaded, but no bone or vertex moved." + other


def pose_conversion(path, rig):
    """Options for import_pose when a pose is made for another figure than the character in the scene.
    Diffeomorphic finds that out by itself for the whole body only: a hand, an arm or a leg stays still."""
    dazpose = _beside("dazpose")
    try:
        mesh = getattr(_daz_props(rig), "DazMesh", "")
        kind = getattr(_daz_props(rig), "DazRig", "")
        animations = (_read_duf(path).get("scene") or {}).get("animations") or ()
    except (OSError, ValueError, AttributeError):
        return {}
    if not dazpose.generation(mesh) or not kind.startswith("genesis"):
        return {}                                 # Rigify and MHX: Diffeomorphic has its own way
    bones = _beside("footpose").turned_bones(a.get("url") for a in animations)
    source = dazpose.pose_source(bones, path)
    if not source or dazpose.generation(source) == dazpose.generation(mesh):
        return {}
    return {"useConvert": True, "srcCharacter": source}


def _turned(options):
    source = options.get("srcCharacter")
    return " It is made for %s and was fitted to this character." % source.replace("_", " ").title() if source else ""


def _seconds(path):
    """How long the animation in the file is."""
    try:
        return max((k[0] for a in _read_duf(path)["scene"]["animations"] for k in a.get("keys") or ()), default=0)
    except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError):
        return 0


def _fit_scene(scene, rig):
    """The scene plays all of the character's animation; and nothing else, when nothing else in it moves."""
    last = int(rig.animation_data.action.frame_range[1] + 0.99)
    own = {rig, *rig.children_recursive}
    if any(o.animation_data and o.animation_data.action for o in scene.objects if o not in own):
        scene.frame_end = max(scene.frame_end, last)
    else:
        scene.frame_start, scene.frame_end = 1, max(last, 1)


def _apply_pose(mod, context, rig, mesh):
    path = mod["path"]
    dials = bring_dials(path, context, rig, dirs=mod.get("dirs") or ())
    _activate(context, rig)
    before = _bone_state(rig)
    vbefore = _mesh_positions(mesh, context) if mesh else []
    op = {"animation": "import_action", "expression": "import_expression"}.get(mod.get("kind"), "import_pose")
    turned = pose_conversion(path, rig) if op != "import_expression" else {}
    whole = {}
    if op == "import_action":           # by default it stops at frame 250, and plays slower in a scene of 24 a second
        fps = context.scene.render.fps / context.scene.render.fps_base
        whole = {"fps": fps, "lastFrame": max(int(_seconds(path) * fps) + 2, 250)}
    try:
        # (by default Diffeomorphic first sets every shape slider of the character to zero)
        _run(op, files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path), useClearMorphs=False,
             **turned, **whole)
    except TransferError as e:
        if op == "import_action":
            try:
                _run("import_pose", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path),
                     useClearMorphs=False, **turned)
            except TransferError as e2:
                return {"ok": False, "message": "Diffeomorphic couldn't load it: %s" % e2}
        else:
            return {"ok": False, "message": "Diffeomorphic couldn't load it: %s" % e}
    after = _bone_state(rig)
    bones = sorted(b for b in after if after[b] != before.get(b) and not b.endswith("(drv)"))   # helpers of others
    moved = _moved(vbefore, _mesh_positions(mesh, context)) if mesh else 0
    frames = ""
    if rig.animation_data and rig.animation_data.action:
        fr = rig.animation_data.action.frame_range
        frames = " over frames %d-%d" % (fr[0], fr[1])
        if whole:
            _fit_scene(context.scene, rig)
    ok = bool(bones) or moved > 0 or bool(whole and frames)      # it can start in the pose the character has
    return {"ok": ok, "message": _with_dials(
            ("The character moves%s.%s" % (frames, _turned(turned))) if whole and frames else
            ("Posed %d bones%s.%s" % (len(bones), frames, _turned(turned))) if bones else
            ("Changed the face (%d vertices)." % moved if moved else _nothing_moved(path, rig)), dials),
            "detail": {"bones": bones[:50], "moved": moved}}


def _surface(name):
    """A surface name without the "-1" DAZ or the ".001" Blender adds to it, in small letters."""
    from urllib.parse import unquote
    return re.sub(r"(-\d+|\.\d+)+$", "", unquote(name or "")).lower()


def _doc_surfaces(doc):
    """The surfaces a material preset changes; empty when the file doesn't say."""
    out = set()
    try:
        scene = doc.get("scene") or {}
        for m in scene.get("materials") or ():
            out.update(_surface(g) for g in (m.get("groups") or [m.get("id")]) if g)
        for a in scene.get("animations") or ():
            m = re.search(r"#materials/([^:]+):", a.get("url") or "")
            if m:
                out.add(_surface(m.group(1)))
    except (AttributeError, TypeError):
        return set()
    return out


def _own_doc(ob, doc):
    """The preset with this mesh's own surface names, see dazlook.own_surfaces."""
    names = {ob.name, os.path.splitext(os.path.basename(_data_file(_figure_file(ob))))[0]}
    if ob.parent is not None and ob.parent.type == "ARMATURE" and main_mesh(ob.parent) != ob:
        names.add(ob.parent.name)               # not merged: a part can still have its own bones
    parts = {re.sub(r"( mesh)?([_.-]\d+)*$", "", re.sub(r"([_.-]\d+)+$", "", n.lower())) for n in names}
    return _dazlook().own_surfaces(doc, sorted(parts, key=len, reverse=True), set(_surfaces(ob)))


def _surfaces(mesh):
    """{surface name: its number} of a mesh Diffeomorphic made."""
    try:
        utils = sys.modules[diffeo().__name__ + ".utils"]
        return {_surface(k): g.a for k, g in utils.dazRna(mesh.data).DazMaterialGroup.items()} or \
            dict.fromkeys(_beside("dazhair").surfaces(mesh), 0)
    except (AttributeError, KeyError):
        return {}


def _meshes_for(meshes, names, active, doc):
    """The meshes a preset is made for. Clothing and body can share a surface name ("Body"): each
    surface goes to the mesh that has most of the preset's surfaces, or to the selected mesh."""
    has = {o: names & set(_surfaces(o)) for o in meshes}
    out = [o for o in meshes if _own_doc(o, doc) is not doc]       # it names a part joined to the person
    if active in has and has[active] and not out:
        return [active]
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


def _dazlook():
    return _beside("dazlook")


LOOK = "AssetLoomLook"          # on a mesh: the files its look comes from, see dazlook.py


def _has_pictures(mat):
    return bool(mat and mat.node_tree and any(n.type == "TEX_IMAGE" and n.image for n in mat.node_tree.nodes))


def _on_top(ob, path, doc, bases, surfaces):
    """What Diffeomorphic has to load for ``path`` on this mesh: (a full material file or None for the
    file as it is, the files the look then comes from, [surfaces that had to stay as they are])."""
    dl = _dazlook()
    given, doc = doc, _own_doc(ob, doc)
    shader = dl.is_shader(doc)
    own = {}
    try:
        utils = sys.modules[diffeo().__name__ + ".utils"]
        own = {_surface(k): (k, g.a) for k, g in utils.dazRna(ob.data).DazMaterialGroup.items()}
    except (AttributeError, KeyError):
        pass
    on = (set(surfaces or own) & set(own)) if shader else None
    before = dl.remembered(ob.get(LOOK))
    if not before and bases:                    # it came without AssetLoom: the look it has in the library
        mine = [b for b in bases if _data_file(_figure_file(ob)) in _loads(b)]
        before = [(b, None) for b in mine[:1]]
    after = before + [(path, on)]
    want = on if shader else _doc_surfaces(doc) & set(own)
    if not shader and not dl.partial(doc) & set(own):
        return None if doc is given else dl.merged([(doc, on)], {s: own[s][0] for s in want})[0], after, []
    layers = []
    for file, where in before:
        try:
            layers.append((_own_doc(ob, dl.for_mesh(_read_duf(file), _data_file(_figure_file(ob)))), where))
        except (OSError, EOFError, ValueError, AttributeError, TypeError):
            continue                                                # moved or deleted since
    full, unknown = dl.merged(layers + [(doc, on)], {s: own[s][0] for s in want})
    if not full["scene"]["materials"]:
        look = _old_look(ob) or {}
        if doc is given and not shader and not any(_has_pictures(look.get(own[s][1])) for s in want):
            return None, after, []                                  # plain colors: nothing gets lost
        return full, before, unknown
    return full, after, unknown


def _load_materials(path, full, **kw):
    """Diffeomorphic's Import DAZ Materials on the active mesh. ``full``: see _on_top."""
    import shutil
    import tempfile
    folder = tempfile.mkdtemp(prefix="assetloom") if full else ""
    try:
        if full:
            path = os.path.join(folder, os.path.basename(path))
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(full, fh)
        _run("import_daz_materials", files=[{"name": os.path.basename(path)}], directory=os.path.dirname(path), **kw)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def shade(path, ob, slot=None):
    """Put a DAZ shader (a fabric, a metal) on a mesh: on the surface of material slot ``slot``, else on
    all of it. Works on any Blender object too. Returns the message."""
    context, doc = bpy.context, _read_duf(path)
    name = os.path.splitext(os.path.basename(path))[0]
    look = _old_look(ob)
    if look and _surfaces(ob):
        on = None
        if slot is not None and slot < len(ob.data.materials):
            attr = ob.data.attributes["DazMaterialGroup"].data
            numbers = {a.value for p, a in zip(ob.data.polygons, attr) if p.material_index == slot}
            on = {s for s, n in _surfaces(ob).items() if n in numbers}
        r = _apply_material({"path": path, "surfaces": on}, context, None, None, [ob])
        if not r["ok"] and not (r.get("detail") or {}).get("changed"):
            raise TransferError(r["message"])
        return r["message"]
    full, unknown = _dazlook().merged([(doc, {"x"})], {"x": name})
    if unknown:
        raise TransferError("%s only changes a part of a material. Put a full shader on %s first." % (name, ob.name))
    had, count = set(bpy.data.materials), len(ob.data.materials)
    _activate(context, ob)
    _load_materials(path, full, useAddMaterials=True)
    made = [m for m in bpy.data.materials if m not in had]
    if not made or len(ob.data.materials) <= count:
        raise TransferError("Diffeomorphic made no material from %s." % name)
    while len(ob.data.materials) > count:
        ob.data.materials.pop()
    if slot is not None and slot < count:
        ob.data.materials[slot] = made[0]
    else:
        ob.data.materials.clear()
        ob.data.materials.append(made[0])
        for p in ob.data.polygons:
            p.material_index = 0
    return "%s is on %s." % (name, ob.name)


def _simulation_only(doc):
    """Is this a preset for dForce alone, with nothing about how a surface looks?"""
    scene = doc.get("scene") or {}
    urls = [a.get("url") or "" for a in scene.get("animations") or ()]
    return bool(urls) and not scene.get("materials") and all("studio_modifier_channels/" in u for u in urls)


def _apply_material(mod, context, rig, mesh, only=()):
    """``only``: the meshes of the item the material is made for, when that is known."""
    path = mod["path"]
    meshes = list(only) or [o for o in (rig.children if rig else ()) if o.type == "MESH"]
    if not meshes:
        return {"ok": False, "message": "The character has no meshes to put the material on."}
    try:
        doc = _read_duf(path)
    except (OSError, EOFError, ValueError):
        doc = {}
    if _simulation_only(doc):
        return {"ok": False, "message": "%s only holds settings for DAZ Studio's simulation (dForce). Blender has no use for "
                "them. To let clothing fall over the body here, use Drape Clothing in the AssetLoom panel."
                % os.path.splitext(os.path.basename(path))[0]}
    names = _doc_surfaces(doc)
    if names:
        have = [set(_surfaces(o)) for o in meshes]
        if not only and all(have) and not any(_doc_surfaces(_own_doc(o, doc)) & h for o, h in zip(meshes, have)):
            return {"ok": False, "message": "Nothing on %s has the surfaces this material is for (%s): send the "
                    "clothing or hair it belongs to first." % (rig.name, ", ".join(sorted(names)[:3]))}
        meshes = _meshes_for(meshes, names, context.object, doc)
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
    errors, left = [], []
    for ob in meshes:
        if ob.get(_beside("dazhair").HAIR):
            _beside("dazhair").recolor(ob, _own_doc(ob, doc), _read_url, _library_file)
            continue
        full, look, unknown = _on_top(ob, path, doc, mod.get("bases") or (), mod.get("surfaces"))
        left += unknown
        if full and not full["scene"]["materials"]:
            continue
        old, had = _old_look(ob), set(bpy.data.materials)
        _activate(context, ob)
        try:
            _load_materials(path, full)
            ob[LOOK] = _dazlook().note(look)
        except TransferError as e:
            errors.append(str(e))
        if old:
            _keep_other_surfaces(ob, old, [m for m in bpy.data.materials if m not in had])
        _shells_again(ob)
    changed = [o.name for o in meshes if sig(o) != names_before[o.name]]
    total, missing = _images_ok(meshes)
    if not changed and left:
        return {"ok": False, "message": "This only changes a part of a look (%s), and AssetLoom doesn't know the rest: send "
                "the item it is for from AssetLoom, or a full material first." % ", ".join(sorted(set(left))[:3])}
    if not changed:
        return {"ok": False, "message": "No material changed%s." % (": " + errors[0] if errors else "")}
    msg = "Materials changed on %s; %d image texture%s" % (", ".join(changed[:3]), total, "" if total == 1 else "s")
    if missing:
        msg += ", %d missing (%s)" % (len(missing), ", ".join(missing[:3]))
    return {"ok": not missing, "message": msg + ".", "detail": {"changed": changed, "missing_images": missing}}
