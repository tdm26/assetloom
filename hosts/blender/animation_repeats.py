"""Things that a library scene shows several times (the chairs around a table, street lamps) come from DAZ as one hidden
object and places that show it. For AssetLoom they become objects of their own, which share the same mesh: so that they
are in its picture, can be walked on, and can be sat on. Only in the scene that is open; the files stay as they are."""
from __future__ import annotations

import bpy

MOST = 600


def _in_thing(obj):
    while obj is not None:
        if "assetloom_thing" in obj:
            return True
        obj = obj.parent
    return False


def real(scene, layer):
    """Makes them. Returns how many."""
    made = 0
    for _ in range(3):                          # one that is shown can show others itself
        places = [obj for obj in scene.objects if obj.type == "EMPTY" and obj.instance_type == "COLLECTION"
                  and obj.instance_collection is not None and obj.visible_get(view_layer=layer) and _in_thing(obj)]
        if not places:
            break
        for place in places:
            source = place.instance_collection
            parts = [obj for obj in source.all_objects if obj.type in ("MESH", "EMPTY") and not obj.hide_viewport
                     and not any(one.type == "ARMATURE" for one in obj.modifiers)]
            if made + len(parts) > MOST:
                return made
            inside = {obj: obj.matrix_world.copy() for obj in parts}
            place.instance_type = "NONE"
            for obj in parts:
                one = obj.copy()                # the mesh is shared
                one.animation_data_clear()
                one.parent = place
                one.matrix_parent_inverse.identity()
                one.constraints.clear()
                one.matrix_basis = _shifted(source, inside[obj])
                for collection in place.users_collection:
                    collection.objects.link(one)
                made += 1
        layer.update()
    return made


def _shifted(source, matrix):
    moved = matrix.copy()
    moved.translation -= source.instance_offset
    return moved
