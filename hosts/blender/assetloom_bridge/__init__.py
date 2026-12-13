"""AssetLoom Bridge for Blender.

Watches the AssetLoom job queue (~/.assetloom/queue/blender) and imports what
the AssetLoom app sends: PBR materials (full Principled BSDF node tree), models
(FBX, OBJ, glTF, USD, Alembic, STL, PLY, DAE, .blend) and HDRIs (world setup).
"""

bl_info = {
    "name": "AssetLoom Bridge",
    "author": "AssetLoom",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > AssetLoom",
    "description": "Import materials, models and HDRIs sent from the AssetLoom library app",
    "category": "Import-Export",
}

import json
import os
import time
import traceback

import bpy
from bpy.props import BoolProperty, FloatProperty, StringProperty

DEFAULT_QUEUE = os.path.join(os.path.expanduser("~"), ".assetloom", "queue", "blender")
NON_COLOR = {"normal", "roughness", "gloss", "metallic", "specular", "ao", "height",
             "opacity", "arm", "translucency"}
_state = {"last": "", "count": 0}


def prefs():
    try:
        return bpy.context.preferences.addons[__name__].preferences
    except (KeyError, AttributeError):
        return None


def queue_dir():
    p = prefs()
    return bpy.path.abspath(p.queue_dir) if p and p.queue_dir else DEFAULT_QUEUE


# ------------------------------------------------------------------ materials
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


def build_material(name, maps, displacement=True):
    """Create a Principled BSDF material from a {map_type: path} dict."""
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
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-700, 0)
    links.new(coord.outputs["UV"], mapping.inputs["Vector"])

    y = 400
    tex = {}
    for kind in ("basecolor", "ao", "metallic", "specular", "roughness", "gloss", "arm",
                 "normal", "height", "opacity", "emission", "translucency"):
        path = maps.get(kind)
        if not path or not os.path.isfile(path):
            continue
        t = nodes.new("ShaderNodeTexImage")
        t.label = kind
        t.image = _img(path, kind in NON_COLOR)
        t.location = (-400, y)
        y -= 280
        links.new(mapping.outputs["Vector"], t.inputs["Vector"])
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
        s = _socket(bsdf, "Specular IOR Level", "Specular")
        if s:
            links.new(tex["specular"].outputs["Color"], s)
    if "normal" in tex:
        nm = nodes.new("ShaderNodeNormalMap")
        nm.location = (150, -300)
        # DirectX normal maps have an inverted green channel
        stem = os.path.splitext(os.path.basename(maps["normal"]))[0].lower()
        toks = stem.replace("-", "_").replace(" ", "_").split("_")
        if "dx" in toks or any(t.endswith(("normaldx", "nordx", "nrmdx")) for t in toks):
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
        links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if "height" in tex and displacement:
        disp = nodes.new("ShaderNodeDisplacement")
        disp.location = (600, -400)
        disp.inputs["Scale"].default_value = 0.05
        disp.inputs["Midlevel"].default_value = 0.5
        links.new(tex["height"].outputs["Color"], disp.inputs["Height"])
        links.new(disp.outputs["Displacement"], out.inputs["Displacement"])
        try:
            mat.displacement_method = "BOTH"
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
        s = _socket(bsdf, "Emission Color", "Emission")
        if s:
            links.new(tex["emission"].outputs["Color"], s)
        st = _socket(bsdf, "Emission Strength")
        if st:
            st.default_value = 1.0
    if "translucency" in tex:
        s = _socket(bsdf, "Transmission Weight", "Transmission")
        if s:
            links.new(tex["translucency"].outputs["Color"], s)
    return mat


def _mesh_targets(context, assign):
    if assign == "none":
        return []
    sel = [o for o in context.selected_objects if o.type == "MESH"]
    if sel or assign == "selected":
        return sel
    return []


def import_material(job, context):
    a = job["asset"]
    mat = build_material(a["name"], a.get("maps", {}))
    assign = job.get("options", {}).get("assign", "selected")
    targets = _mesh_targets(context, assign)
    if not targets and assign == "new_plane":
        bpy.ops.mesh.primitive_plane_add(size=2)
        targets = [context.active_object]
    for o in targets:
        if o.data.materials:
            o.data.materials[0] = mat
        else:
            o.data.materials.append(mat)
    mat.use_fake_user = not targets
    return "Material '%s'%s" % (mat.name, (" on %d object(s)" % len(targets)) if targets else
                                " created (select an object and use it from the material slot)")


# ------------------------------------------------------------------ models
def _pick_model_file(asset):
    order = [".blend", ".fbx", ".glb", ".gltf", ".usd", ".usdc", ".usdz", ".usda", ".obj",
             ".abc", ".dae", ".ply", ".stl", ".x3d"]
    files = [f for f in asset["files"] if os.path.splitext(f)[1].lower() in order]
    files.sort(key=lambda f: order.index(os.path.splitext(f)[1].lower()))
    return files[0] if files else asset["primary"]


def _append_blend(path):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if src.collections:
            dst.collections = list(src.collections)
        else:
            dst.objects = list(src.objects)
    coll = bpy.context.scene.collection
    new = []
    if dst.collections:
        # only link top-level collections
        children = {c for col in dst.collections if col for c in col.children}
        for col in dst.collections:
            if col and col not in children:
                coll.children.link(col)
                new += list(col.all_objects)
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


def _material_has_images(mat):
    if not mat or not mat.use_nodes:
        return False
    return any(n.type == "TEX_IMAGE" and n.image and n.image.has_data is not False
               for n in mat.node_tree.nodes)


def import_model(job, context):
    a = job["asset"]
    path = _pick_model_file(a)
    new = import_file(path)
    meshes = [o for o in new if o.type == "MESH"]
    applied = 0
    if a.get("maps") and meshes:
        # give untextured meshes the PBR set that shipped with the model
        mats = a.get("materials") or [{"name": a["name"], "maps": a["maps"]}]
        built = None
        for o in meshes:
            if any(_material_has_images(s.material) for s in o.material_slots):
                continue
            if built is None:
                built = build_material(mats[0]["name"], mats[0]["maps"], displacement=False)
            if o.data.materials:
                for i in range(len(o.data.materials)):
                    o.data.materials[i] = built
            else:
                o.data.materials.append(built)
            applied += 1
    for o in context.selected_objects:
        o.select_set(False)
    for o in new:
        try:
            o.select_set(True)
        except RuntimeError:
            pass
    if new:
        context.view_layer.objects.active = new[0]
    msg = "Imported %s (%d object(s))" % (os.path.basename(path), len(new))
    if applied:
        msg += ", textured %d mesh(es)" % applied
    return msg


# ------------------------------------------------------------------ hdri
def import_hdri(job, context):
    a = job["asset"]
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
    env.image = bpy.data.images.load(a["primary"], check_existing=True)
    nt.links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    world.name = a["name"]
    return "World HDRI set to %s (rotate it with the Mapping node's Z rotation)" % a["name"]


HANDLERS = {"material": import_material, "model": import_model, "hdri": import_hdri}


# ------------------------------------------------------------------ queue
def _context_override():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return {"window": win, "screen": win.screen, "area": area, "region": region}
    if wm.windows:
        return {"window": wm.windows[0], "screen": wm.windows[0].screen}
    return {}


def run_job(path):
    with open(path, "r", encoding="utf-8") as fh:
        job = json.load(fh)
    handler = HANDLERS.get(job["asset"]["type"])
    if handler is None:
        raise RuntimeError("Blender can't import %s assets" % job["asset"]["type"])
    override = _context_override()
    with bpy.context.temp_override(**override):
        return handler(job, bpy.context)


def process_queue():
    qdir = queue_dir()
    if not os.path.isdir(qdir):
        return 0
    done = 0
    for name in sorted(os.listdir(qdir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(qdir, name)
        try:
            msg = run_job(path)
            _state["last"] = msg
            done += 1
        except Exception as exc:
            traceback.print_exc()
            _state["last"] = "Failed: %s" % exc
            _move_failed(path)
            continue
        try:
            os.remove(path)
        except OSError:
            pass
    if done:
        _state["count"] += done
        print("[AssetLoom]", _state["last"])
        for area in bpy.context.screen.areas if bpy.context.screen else []:
            area.tag_redraw()
    return done


def _move_failed(path):
    fdir = os.path.join(os.path.dirname(path), "failed")
    os.makedirs(fdir, exist_ok=True)
    try:
        os.replace(path, os.path.join(fdir, os.path.basename(path)))
    except OSError:
        pass


def _timer():
    p = prefs()
    if p is not None and not p.listen:
        return 2.0
    try:
        process_queue()
    except Exception:
        traceback.print_exc()
    return max(0.25, p.interval if p else 1.0)


# ------------------------------------------------------------------ UI
class ASSETLOOM_OT_process(bpy.types.Operator):
    bl_idname = "assetloom.process_queue"
    bl_label = "Import Pending Assets"
    bl_description = "Import everything AssetLoom has sent and Blender has not picked up yet"

    def execute(self, context):
        n = process_queue()
        self.report({"INFO"}, "AssetLoom: imported %d asset(s)" % n)
        return {"FINISHED"}


class ASSETLOOM_OT_open_queue(bpy.types.Operator):
    bl_idname = "assetloom.open_queue"
    bl_label = "Open Queue Folder"

    def execute(self, context):
        os.makedirs(queue_dir(), exist_ok=True)
        bpy.ops.wm.path_open(filepath=queue_dir())
        return {"FINISHED"}


class ASSETLOOM_PT_panel(bpy.types.Panel):
    bl_label = "AssetLoom"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AssetLoom"

    def draw(self, context):
        p = prefs()
        col = self.layout.column()
        if p:
            col.prop(p, "listen", text="Listen for assets")
        n = 0
        try:
            n = sum(1 for f in os.listdir(queue_dir()) if f.endswith(".json"))
        except OSError:
            pass
        col.label(text="Waiting: %d" % n)
        col.operator("assetloom.process_queue", icon="IMPORT")
        col.label(text="Imported this session: %d" % _state["count"])
        if _state["last"]:
            box = col.box()
            for line in _wrap(_state["last"], 32):
                box.label(text=line)
        col.operator("assetloom.open_queue", icon="FILE_FOLDER")


def _wrap(text, width):
    words, line, out = text.split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        out.append(line)
    return out


class AssetLoomPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__
    listen: BoolProperty(name="Listen for assets", default=True)
    interval: FloatProperty(name="Check every (s)", default=1.0, min=0.25, max=30)
    queue_dir: StringProperty(name="Queue folder", subtype="DIR_PATH", default="",
                              description="Leave empty for ~/.assetloom/queue/blender")

    def draw(self, context):
        self.layout.prop(self, "listen")
        self.layout.prop(self, "interval")
        self.layout.prop(self, "queue_dir")


CLASSES = (AssetLoomPreferences, ASSETLOOM_OT_process, ASSETLOOM_OT_open_queue, ASSETLOOM_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
