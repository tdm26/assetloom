"""Importers shared by the queue, drag and drop, the sidebar browser and the
background thumbnail renderer: PBR material builder, model import and
placement, HDRI world setup."""

import math
import os

import bpy
from mathutils import Matrix, Vector

from .nearfiles import near_file

NON_COLOR = {"normal", "roughness", "gloss", "metallic", "specular", "ao", "height",
             "opacity", "arm", "translucency"}
MAP_ORDER = ("basecolor", "ao", "metallic", "specular", "roughness", "gloss", "arm",
             "normal", "height", "opacity", "emission", "translucency")


# ------------------------------------------------------------------ helpers
def _img(path, non_color):
    img = bpy.data.images.load(path, check_existing=True)
    if non_color:
        try:
            img.colorspace_settings.name = "Non-Color"
        except TypeError:
            pass
    return img


def _socket(node, *names):
    for n in names:
        s = node.inputs.get(n)
        if s is not None:
            return s
    return None


def is_directx_normal(path):
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    toks = stem.replace("-", "_").replace(" ", "_").split("_")
    return "dx" in toks or any(t.endswith(("normaldx", "nordx", "nrmdx")) for t in toks)


def maps_for(asset, resolution=""):
    """The map set for a resolution ('1K', '2K'...); default set when not given."""
    rm = asset.get("res_maps") or {}
    if resolution and resolution in rm:
        return rm[resolution]
    return asset.get("maps") or {}


def resolutions(asset):
    return [r for r in (asset.get("res_maps") or {}) if r and r != "default"]


# ------------------------------------------------------------------ materials
def build_material(name, maps, displacement=True, mapping="UV", disp_mode=None, scale=1.0):
    """Create a Principled BSDF material from a {map_type: path} dict.

    mapping:   UV | BOX (tri-planar, no UVs needed) | OBJECT (flat object space)
    disp_mode: NORMAL (normal map only) | BUMP (height as bump) | DISPLACE (true
               displacement, Cycles). None keeps the old behaviour of the
               ``displacement`` flag.
    """
    if disp_mode is None:
        disp_mode = "DISPLACE" if displacement else "NORMAL"
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    for n in list(nodes):
        nodes.remove(n)
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (500, 0)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    coord = nodes.new("ShaderNodeTexCoord")
    coord.location = (-900, 0)
    mapn = nodes.new("ShaderNodeMapping")
    mapn.location = (-700, 0)
    mapn.label = "AssetLoom Mapping"
    s = float(scale) if scale else 1.0
    mapn.inputs["Scale"].default_value = (s, s, s)
    src = {"UV": "UV", "BOX": "Object", "OBJECT": "Object"}.get(mapping, "UV")
    links.new(coord.outputs[src], mapn.inputs["Vector"])

    y = 400
    tex = {}
    for kind in MAP_ORDER:
        path = maps.get(kind)
        if not path or not os.path.isfile(path):
            continue
        if kind == "height" and disp_mode == "NORMAL" and "normal" in maps:
            continue
        t = nodes.new("ShaderNodeTexImage")
        t.label = kind
        t.image = _img(path, kind in NON_COLOR)
        t.location = (-400, y)
        if mapping == "BOX":
            t.projection = "BOX"
            t.projection_blend = 0.25
        y -= 280
        links.new(mapn.outputs["Vector"], t.inputs["Vector"])
        tex[kind] = t

    if "basecolor" in tex:
        color_out = tex["basecolor"].outputs["Color"]
        if "ao" in tex:
            mix = nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.location = (150, 350)
            mix.inputs[0].default_value = 1.0
            links.new(color_out, mix.inputs[6])
            links.new(tex["ao"].outputs["Color"], mix.inputs[7])
            color_out = mix.outputs[2]
        links.new(color_out, bsdf.inputs["Base Color"])
    if "arm" in tex:   # packed: R=AO G=Roughness B=Metallic
        sep = nodes.new("ShaderNodeSeparateColor")
        sep.location = (150, 100)
        links.new(tex["arm"].outputs["Color"], sep.inputs["Color"])
        if "roughness" not in tex:
            links.new(sep.outputs[1], bsdf.inputs["Roughness"])
        if "metallic" not in tex:
            links.new(sep.outputs[2], bsdf.inputs["Metallic"])
    if "metallic" in tex:
        links.new(tex["metallic"].outputs["Color"], bsdf.inputs["Metallic"])
    if "roughness" in tex:
        links.new(tex["roughness"].outputs["Color"], bsdf.inputs["Roughness"])
    elif "gloss" in tex:
        inv = nodes.new("ShaderNodeInvert")
        inv.location = (150, -50)
        links.new(tex["gloss"].outputs["Color"], inv.inputs["Color"])
        links.new(inv.outputs["Color"], bsdf.inputs["Roughness"])
    if "specular" in tex and "metallic" not in tex:
        sp = _socket(bsdf, "Specular IOR Level", "Specular")
        if sp:
            links.new(tex["specular"].outputs["Color"], sp)

    normal_out = None
    if "normal" in tex:
        nm = nodes.new("ShaderNodeNormalMap")
        nm.location = (150, -300)
        if is_directx_normal(maps["normal"]):   # DirectX: green channel is flipped
            sep = nodes.new("ShaderNodeSeparateColor")
            inv = nodes.new("ShaderNodeMath")
            inv.operation = "SUBTRACT"
            inv.inputs[0].default_value = 1.0
            comb = nodes.new("ShaderNodeCombineColor")
            sep.location, inv.location, comb.location = (-100, -500), (0, -560), (100, -500)
            links.new(tex["normal"].outputs["Color"], sep.inputs["Color"])
            links.new(sep.outputs[0], comb.inputs[0])
            links.new(sep.outputs[1], inv.inputs[1])
            links.new(inv.outputs[0], comb.inputs[1])
            links.new(sep.outputs[2], comb.inputs[2])
            links.new(comb.outputs["Color"], nm.inputs["Color"])
        else:
            links.new(tex["normal"].outputs["Color"], nm.inputs["Color"])
        normal_out = nm.outputs["Normal"]
    if "height" in tex and disp_mode == "BUMP":
        bump = nodes.new("ShaderNodeBump")
        bump.location = (300, -350)
        bump.inputs["Strength"].default_value = 0.4
        bump.inputs["Distance"].default_value = 0.02
        links.new(tex["height"].outputs["Color"], bump.inputs["Height"])
        if normal_out is not None:
            links.new(normal_out, bump.inputs["Normal"])
        normal_out = bump.outputs["Normal"]
    if normal_out is not None:
        links.new(normal_out, bsdf.inputs["Normal"])
    if "height" in tex and disp_mode == "DISPLACE":
        disp = nodes.new("ShaderNodeDisplacement")
        disp.location = (600, -400)
        disp.inputs["Scale"].default_value = 0.05
        disp.inputs["Midlevel"].default_value = 0.5
        links.new(tex["height"].outputs["Color"], disp.inputs["Height"])
        links.new(disp.outputs["Displacement"], out.inputs["Displacement"])
        for attr in ("displacement_method",):
            try:
                setattr(mat, attr, "BOTH")
            except (AttributeError, TypeError):
                pass
    if "opacity" in tex:
        links.new(tex["opacity"].outputs["Color"], bsdf.inputs["Alpha"])
        for attr, val in (("blend_method", "HASHED"), ("surface_render_method", "DITHERED")):
            try:
                setattr(mat, attr, val)
            except (AttributeError, TypeError):
                pass
    if "emission" in tex:
        em = _socket(bsdf, "Emission Color", "Emission")
        if em:
            links.new(tex["emission"].outputs["Color"], em)
        st = _socket(bsdf, "Emission Strength")
        if st:
            st.default_value = 1.0
    if "translucency" in tex:
        tr = _socket(bsdf, "Transmission Weight", "Transmission")
        if tr:
            links.new(tex["translucency"].outputs["Color"], tr)
    return mat


def get_material(asset, resolution="", mapping="UV", disp_mode="NORMAL", scale=1.0, reuse=True):
    """Build the asset's material, or reuse one built earlier with the same settings."""
    res = resolution if resolution in resolutions(asset) else ""
    key = "%s|%s|%s|%s|%.3f" % (asset.get("id", asset.get("name")), res, mapping, disp_mode,
                                float(scale))
    if reuse:
        for m in bpy.data.materials:
            if m.get("assetloom_key") == key:
                return m, True
    name = asset["name"] + ((" " + res) if res else "")
    mat = build_material(name, maps_for(asset, res), mapping=mapping, disp_mode=disp_mode,
                         scale=scale)
    mat["assetloom_key"] = key
    mat["assetloom_id"] = asset.get("id", "")
    return mat, False


def assign_material(obj, mat, slot_index=None):
    """Put the material on an object: on the given slot, else on every slot."""
    if obj is None or obj.type not in {"MESH", "CURVE", "SURFACE", "META", "FONT"}:
        return False
    mats = obj.data.materials
    if not mats:
        mats.append(mat)
    elif slot_index is not None and 0 <= slot_index < len(obj.material_slots):
        obj.material_slots[slot_index].material = mat
    else:
        for i in range(len(obj.material_slots)):
            obj.material_slots[i].material = mat
    return True


def mesh_targets(context, assign="selected"):
    if assign == "none":
        return []
    return [o for o in context.selected_objects if o.type == "MESH"]


# ------------------------------------------------------------------ models
MODEL_ORDER = [".blend", ".fbx", ".glb", ".gltf", ".usd", ".usdc", ".usdz", ".usda", ".obj",
               ".abc", ".dae", ".ply", ".stl", ".x3d"]


def _pick_model_file(asset):
    files = [f for f in asset["files"] if os.path.splitext(f)[1].lower() in MODEL_ORDER]
    files.sort(key=lambda f: MODEL_ORDER.index(os.path.splitext(f)[1].lower()))
    return files[0] if files else asset["primary"]


def _append_blend(path):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if src.collections:
            dst.collections = list(src.collections)
            dst.scenes = list(src.scenes)           # for what lies in the scene itself, in no collection
        else:
            dst.objects = list(src.objects)
    coll = bpy.context.collection or bpy.context.scene.collection
    new = []
    if dst.collections:
        children = {c for col in dst.collections if col for c in col.children}
        for col in dst.collections:
            if col and col not in children:
                coll.children.link(col)
                new += [o for o in col.all_objects if o not in new]
        for scene in dst.scenes:
            for o in list(scene.collection.objects) if scene else ():
                if o not in new:
                    coll.objects.link(o)
                    new.append(o)
        for scene in dst.scenes:
            if scene:
                bpy.data.scenes.remove(scene)
    else:
        for o in dst.objects:
            if o:
                coll.objects.link(o)
                new.append(o)
    return new


def import_file(path):
    ext = os.path.splitext(path)[1].lower()
    before = set(bpy.data.objects)
    ops = bpy.ops
    if ext == ".blend":
        return _append_blend(path)
    if ext == ".fbx":
        ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        ops.wm.obj_import(filepath=path)
    elif ext in (".gltf", ".glb"):
        ops.import_scene.gltf(filepath=path)
    elif ext in (".usd", ".usda", ".usdc", ".usdz"):
        ops.wm.usd_import(filepath=path)
    elif ext == ".abc":
        ops.wm.alembic_import(filepath=path, as_background_job=False)
    elif ext == ".stl":
        ops.wm.stl_import(filepath=path)
    elif ext == ".ply":
        ops.wm.ply_import(filepath=path)
    elif ext == ".dae":
        ops.wm.collada_import(filepath=path)
    elif ext == ".x3d":
        ops.import_scene.x3d(filepath=path)
    else:
        raise RuntimeError("No Blender importer for %s" % ext)
    return [o for o in bpy.data.objects if o not in before]


def _has_file(img):
    """False for an image whose file is not there."""
    if img.source not in {"FILE", "SEQUENCE", "MOVIE", "TILED"} or img.packed_file or "<" in img.filepath:
        return True
    return os.path.isfile(bpy.path.abspath(img.filepath, library=img.library))


def _material_has_images(mat):
    if not mat or not mat.use_nodes:
        return False
    return any(n.type == "TEX_IMAGE" and n.image and _has_file(n.image)
               for n in mat.node_tree.nodes)


def find_near_images(images, path):
    """Give images without a file the one of the same name near the model at ``path``.
    Returns (how many were found, how many are still missing)."""
    found = lost = 0
    for img in images:
        if _has_file(img):
            continue
        near = near_file(os.path.dirname(path), img.filepath) or near_file(os.path.dirname(path), img.name)
        if near:
            img.filepath = near
            img.reload()
            found += 1
        else:
            lost += 1
    return found, lost


def _bounds(objs):
    """The lowest and highest corner of the objects that have a surface, or None."""
    pts = [o.matrix_world @ Vector(c) for o in objs
           if o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES"} for c in o.bound_box]
    if not pts:
        return None
    return Vector([min(p[k] for p in pts) for k in range(3)]), Vector([max(p[k] for p in pts) for k in range(3)])


CM_OBJ = 20.0               # an OBJ does not say its unit; nothing is this many meters long as often as centimeters


def _centimeters_to_meters(context, objs):
    """An OBJ from DAZ Studio counts in centimeters: a chair would be 90 meters high."""
    context.view_layer.update()
    box = _bounds(objs)
    if box is None or max(box[1] - box[0]) <= CM_OBJ:
        return False
    done = set()
    for o in objs:
        o.location *= 0.01
        if o.data is not None and hasattr(o.data, "transform") and o.data not in done:
            o.data.transform(Matrix.Scale(0.01, 4))
            done.add(o.data)
    return True


def _without_studio(context, objs):
    """Leave out what a .blend file has for its own picture: cameras, and lights outside of the model."""
    context.view_layer.update()
    box = _bounds(objs)
    if box is None:
        return objs
    edge = (box[1] - box[0]) * 0.1
    out = []
    for o in objs:
        at = o.matrix_world.translation
        outside = any(at[k] < box[0][k] - edge[k] or at[k] > box[1][k] + edge[k] for k in range(3))
        if not o.children and (o.type == "CAMERA" or o.type == "LIGHT" and (o.data.type == "SUN" or outside)):
            bpy.data.objects.remove(o)
        else:
            out.append(o)
    return out


def _roots(objs):
    s = set(objs)
    return [o for o in objs if o.parent not in s]


def _copy_tree(root, coll):
    """Linked duplicate of an object and its children (meshes are shared)."""
    new = root.copy()
    coll.objects.link(new)
    out = [new]
    for ch in root.children:
        c = _copy_tree(ch, coll)
        c[0].parent = new
        c[0].matrix_parent_inverse = ch.matrix_parent_inverse.copy()
        out += c
    return out


def place_on_surface(context, objs, location):
    """Move imported objects so the bottom centre of their bounds sits at location."""
    if not objs or location is None:
        return
    context.view_layer.update()
    pts = []
    for o in objs:
        if o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
            pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
    if not pts:
        pts = [o.matrix_world.translation for o in objs]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    bottom = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    delta = Vector(location) - bottom
    for r in _roots(objs):
        r.location += delta


def import_model(asset, context, location=None, reuse=False):
    """Import a model (or a linked copy of one already in the scene) and place it."""
    coll = context.collection or context.scene.collection
    aid = asset.get("id", "")
    new, notes = [], []
    if reuse and aid:
        roots = [o for o in bpy.data.objects
                 if o.get("assetloom_id") == aid and o.parent is None and o.users_scene]
        if roots:
            for r in roots:
                new += _copy_tree(r, coll)
    path = None
    if not new:
        path = _pick_model_file(asset)
        had = set(bpy.data.images)
        new = import_file(path)
        ext = os.path.splitext(path)[1].lower()
        if ext == ".blend":
            new = _without_studio(context, new)
        elif ext == ".obj" and _centimeters_to_meters(context, new):
            notes.append("made 100 times smaller, because its size is in centimeters")
        found, lost = find_near_images([i for i in bpy.data.images if i not in had], path)
        if found:
            notes.append("%d picture%s found in a folder near it" % (found, "" if found == 1 else "s"))
        if lost:
            notes.append("%d picture%s missing" % (lost, " is" if lost == 1 else "s are"))
        for r in _roots(new):
            r["assetloom_id"] = aid
        meshes = [o for o in new if o.type == "MESH"]
        if asset.get("maps") and meshes:
            mats = asset.get("materials") or [{"name": asset["name"], "maps": asset["maps"]}]
            built = None
            for o in meshes:
                if any(_material_has_images(s.material) for s in o.material_slots):
                    continue
                if built is None:
                    built = build_material(mats[0]["name"], mats[0]["maps"], disp_mode="NORMAL")
                assign_material(o, built)
    if location is None:
        location = context.scene.cursor.location.copy()
    place_on_surface(context, new, location)
    for o in context.selected_objects:
        o.select_set(False)
    for o in new:
        try:
            o.select_set(True)
        except RuntimeError:
            pass
    if new:
        context.view_layer.objects.active = _roots(new)[0]
    what = os.path.basename(path) if path else "a linked copy of " + asset["name"]
    return "Imported %s (%d object(s))" % (what, len(new)) + "".join("; " + n for n in notes)


# ------------------------------------------------------------------ hdri
def set_world_hdri(asset, context, strength=1.0, dome=None, tint=None):
    """``dome``: a rotation of the picture as DAZ Studio has it (mathutils Euler); ``tint``: a linear color on it."""
    scene = context.scene
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    bg = nt.nodes.new("ShaderNodeBackground")
    out = nt.nodes.new("ShaderNodeOutputWorld")
    for i, n in enumerate((coord, mapping, env, bg, out)):
        n.location = (-800 + i * 250, 0)
    env.image = bpy.data.images.load(asset["primary"], check_existing=True)
    bg.inputs["Strength"].default_value = strength
    nt.links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    if dome is not None:
        mapping.vector_type = "TEXTURE"
        mapping.inputs["Rotation"].default_value = dome
    color = env.outputs["Color"]
    if tint is not None and any(abs(c - 1) > 1e-3 for c in tint):
        mix = nt.nodes.new("ShaderNodeVectorMath")
        mix.operation = "MULTIPLY"
        mix.label = "Tint"
        mix.location = (-50, -250)
        mix.inputs[1].default_value = tint
        nt.links.new(color, mix.inputs[0])
        color = mix.outputs["Vector"]
    nt.links.new(color, bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    world.name = asset["name"]
    return "World HDRI set to %s (rotate it with the Mapping node's Z rotation)" % asset["name"]


SKY_LEVEL = 0.04            # Blender's sky has the real sun's brightness; this makes daylight look right at exposure 0


def set_world_sky(name, context, sun, strength=1.0, tint=None):
    """Blender's sun and sky. ``sun``: see dazlight.surroundings; ``tint``: a linear color on it."""
    scene = context.scene
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    sky = nt.nodes.new("ShaderNodeTexSky")
    bg = nt.nodes.new("ShaderNodeBackground")
    out = nt.nodes.new("ShaderNodeOutputWorld")
    for i, n in enumerate((sky, bg, out)):
        n.location = (-500 + i * 250, 0)
    kinds = [k.identifier for k in sky.bl_rna.properties["sky_type"].enum_items]
    sky.sky_type = next(k for k in ("MULTIPLE_SCATTERING", "NISHITA", kinds[0]) if k in kinds)
    sky.sun_disc = True
    sky.sun_elevation = math.radians(sun["height"])
    sky.sun_rotation = math.radians(sun["turn"])
    sky.sun_size = math.radians(min(max(sun["size"], 0.1), 90))
    sky.sun_intensity = max(sun["power"], 0)
    setattr(sky, "aerosol_density" if hasattr(sky, "aerosol_density") else "dust_density", min(1 + sun["haze"], 10))
    bg.inputs["Strength"].default_value = strength * SKY_LEVEL
    color = sky.outputs["Color"]
    if tint is not None and any(abs(c - 1) > 1e-3 for c in tint):
        mix = nt.nodes.new("ShaderNodeVectorMath")
        mix.operation = "MULTIPLY"
        mix.label = "Tint"
        mix.location = (-250, -250)
        mix.inputs[1].default_value = tint
        nt.links.new(color, mix.inputs[0])
        color = mix.outputs["Vector"]
    nt.links.new(color, bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    world.name = name


def import_hdri(job, context):          # kept for render_thumbs.py
    return set_world_hdri(job["asset"], context)


# ------------------------------------------------------------------ picking
def ray_hit(context, region, rv3d, coord):
    """Object, material slot and surface point under a region pixel."""
    from bpy_extras import view3d_utils
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    depsgraph = context.evaluated_depsgraph_get()
    hit, loc, _nrm, face, obj, _mtx = context.scene.ray_cast(depsgraph, origin, direction)
    if hit:
        slot = None
        try:
            ev = obj.evaluated_get(depsgraph)
            if ev.type == "MESH" and 0 <= face < len(ev.data.polygons):
                slot = ev.data.polygons[face].material_index
        except Exception:
            slot = None
        return obj.original if hasattr(obj, "original") else obj, slot, loc
    # nothing under the mouse: use the ground plane (z = 0) if the ray points down
    if abs(direction.z) > 1e-6:
        t = -origin.z / direction.z
        if t > 0:
            return None, None, origin + direction * t
    return None, None, None


# ------------------------------------------------------------------ DAZ -> Blender
def _diffeo_module():
    """The Diffeomorphic DAZ Importer module, as an old-style add-on (``import_daz``)
    or a Blender 4.2+ extension (``bl_ext.<repo>.import_daz``)."""
    import sys
    for name, mod in list(sys.modules.items()):
        if name.split(".")[-1] == "import_daz" and hasattr(mod, "set_selection"):
            return mod
    return None


def import_daz_file(path, context, mode="easy"):
    """Import a DAZ .duf with Diffeomorphic (see daztransfer.import_figure)."""
    try:
        from . import daztransfer
    except ImportError:             # loaded as a plain module (render_thumbs.py)
        import importlib.util
        import os
        spec = importlib.util.spec_from_file_location(
            "assetloom_daztransfer", os.path.join(os.path.dirname(__file__), "daztransfer.py"))
        daztransfer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(daztransfer)
    try:
        said = daztransfer.import_figure(path, context)["message"]
        daztransfer.grow_hair(context)
        return said
    except daztransfer.TransferError as e:
        raise RuntimeError(str(e))


def find_missing_textures(search_dirs):
    """Relink missing images in the open .blend by searching folders by file name."""
    before = [i.name for i in bpy.data.images if i.filepath and not i.packed_file
              and not __import__("os").path.exists(bpy.path.abspath(i.filepath))]
    for d in search_dirs:
        if before:
            try:
                bpy.ops.file.find_missing_files(directory=d, find_all=False)
            except Exception:
                pass
    after = [i.name for i in bpy.data.images if i.filepath and not i.packed_file
             and not __import__("os").path.exists(bpy.path.abspath(i.filepath))]
    return before, after
