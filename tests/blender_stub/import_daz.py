"""A stand-in for the Diffeomorphic DAZ Importer, for testing AssetLoom's Blender side in a
real (background) Blender: same operator names, arguments and api functions, and the same
habit of returning FINISHED even when it fails (the error is in get_error_message()).
It builds a tiny rig + mesh instead of reading DAZ geometry."""
import os

import bpy

_state = {"error": "", "ret": {}, "silent": False, "settings": {"contentDirs": []}, "selection": []}


def get_error_message():
    return _state["error"]


def set_silent_mode(v):
    _state["silent"] = v


def clear_selection():
    _state["selection"] = []


def get_return_value():
    return _state["ret"]


def get_canonical_filepath(p):
    p = p.replace("\\", "/").lower()
    return "/data/" + p.rsplit("/data/", 1)[1] if "/data/" in p else p


def get_global_setting(k):
    return _state["settings"].get(k)


def set_global_setting(k, v):
    _state["settings"][k] = v


def _paths(op):
    return [os.path.join(op.directory, f.name) for f in op.files]


class _Base:
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement)
    directory: bpy.props.StringProperty()

    def execute(self, context):
        _state["error"] = ""
        _state["ret"] = {}
        try:
            self.run(context)
        except Exception as e:
            _state["error"] = str(e)
        return {"FINISHED"}


class EasyImport(_Base, bpy.types.Operator):
    bl_idname = "daz.easy_import_daz"
    bl_label = "Easy Import"
    fitMeshes: bpy.props.StringProperty(default="DBZFILE")

    def run(self, context):
        p = _paths(self)[0]
        if self.fitMeshes == "DBZFILE" and not os.path.exists(os.path.splitext(p)[0] + ".dbz"):
            raise RuntimeError("Cannot find dbz file")
        if "broken" in p:
            raise RuntimeError("Missing asset: /data/x.dsf")
        arm = bpy.data.armatures.new("Genesis 9")
        rig = bpy.data.objects.new("Genesis 9", arm)
        context.scene.collection.objects.link(rig)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for n in ("hip", "head", "l_upperarm"):
            b = arm.edit_bones.new(n)
            b.head, b.tail = (0, 0, 0), (0, 0, 1)
        bpy.ops.object.mode_set(mode="OBJECT")
        me = bpy.data.meshes.new("Genesis 9 Mesh")
        me.from_pydata([(x, 0, 0) for x in range(10)], [], [])
        mesh = bpy.data.objects.new("Genesis 9 Mesh", me)
        context.scene.collection.objects.link(mesh)
        mesh.parent = rig
        mat = bpy.data.materials.new("Body")
        me.materials.append(mat)
        mesh.shape_key_add(name="Basis")


class CustomMorphs(_Base, bpy.types.Operator):
    bl_idname = "daz.import_custom_morphs"
    bl_label = "Import Custom Morphs"
    treatHD: bpy.props.StringProperty(default="ERROR")

    def run(self, context):
        mesh = context.object
        rig = mesh.parent
        for p in _paths(self):
            name = os.path.splitext(os.path.basename(p))[0]
            if "mismatch" in name:
                raise RuntimeError("Vertex count mismatch: 16556 not in [10]")
            kb = mesh.shape_key_add(name=name, from_mix=False)
            if "flat" not in name:
                kb.data[0].co.x += 0.5
            rig[name] = 0.0
            fc = kb.driver_add("value")
            v = fc.driver.variables.new()
            v.targets[0].id = rig
            v.targets[0].data_path = '["%s"]' % name
            fc.driver.expression = v.name
            _state["ret"][get_canonical_filepath(p)] = name


class _PoseRun:
    def run(self, context):
        rig = context.object
        if "nobones" in _paths(self)[0]:
            return
        rig.pose.bones["l_upperarm"].rotation_quaternion = (0.9, 0.4, 0, 0)


class ImportPose(_PoseRun, _Base, bpy.types.Operator):
    bl_idname = "daz.import_pose"
    bl_label = "Import Pose"


class ImportAction(_PoseRun, _Base, bpy.types.Operator):
    bl_idname = "daz.import_action"
    bl_label = "Import Action"


class ImportExpression(_PoseRun, _Base, bpy.types.Operator):
    bl_idname = "daz.import_expression"
    bl_label = "Import Expression"


class ImportMaterials(_Base, bpy.types.Operator):
    bl_idname = "daz.import_daz_materials"
    bl_label = "Import DAZ Materials"

    def run(self, context):
        ob = context.object
        mat = bpy.data.materials.new("Body-skin")
        mat.use_nodes = True
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        p = os.path.join(os.path.dirname(_paths(self)[0]), "missing.jpg" if "gone" in _paths(self)[0] else "skin.jpg")
        img = bpy.data.images.new("skin", 4, 4)
        img.filepath = p
        tex.image = img
        ob.material_slots[0].material = mat


CLASSES = [EasyImport, CustomMorphs, ImportPose, ImportAction, ImportExpression, ImportMaterials]


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
