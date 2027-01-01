"""Run inside Blender by test_animation_wear: shirts, dresses, pants, skirts and shoes that come off, and what is seen under them."""
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_coat as coat  # noqa: E402
import animation_doll as doll  # noqa: E402
import animation_dress as dress  # noqa: E402
from animation_wear import Wardrobe  # noqa: E402

NAMES = {"BD Lorei Slouch TShirt Mesh": "shirt", "Angie Jeans Mesh": "pants", "Crossroads Dress G9": "dress", "BD Odessa Skirt": "skirt", "SOA Sneakers": "shoes",
         "Crossroads Boots G9": "shoes", "Dress Shirt": "shirt", "3DL Crew Socks G9": "socks", "MI Uniform Gloves": "gloves", "Sports Bra": "stays", "dForce Petticoat": "stays", "Belt": None, "Hair": None}
assert {name: dress.kind_of(name) for name in NAMES} == NAMES, {name: dress.kind_of(name) for name in NAMES}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene, layer = bpy.context.scene, bpy.context.view_layer
rig = bpy.data.objects.new("April", bpy.data.armatures.new("April"))
scene.collection.objects.link(rig)
layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
BONES = {"hip": ((0, 0, 1.0), (0, 0, 1.2), None), "chestUpper": ((0, 0, 1.2), (0, 0, 1.45), "hip"), "head": ((0, 0, 1.5), (0, 0, 1.7), "chestUpper")}
for s, x in (("l", 1), ("r", -1)):
    BONES |= {f"{s}ShldrBend": ((.19 * x, 0, 1.4), (.28 * x, 0, 1.15), "chestUpper"), f"{s}ForearmBend": ((.28 * x, 0, 1.15), (.34 * x, 0, .92), f"{s}ShldrBend"),
              f"{s}Hand": ((.34 * x, 0, .92), (.36 * x, 0, .84), f"{s}ForearmBend"), f"{s}ThighBend": ((.09 * x, 0, .95), (.09 * x, 0, .5), "hip"),
              f"{s}Shin": ((.09 * x, 0, .5), (.09 * x, 0, .1), f"{s}ThighBend"), f"{s}Foot": ((.09 * x, 0, .1), (.09 * x, -.15, .03), f"{s}Shin")}
for name, (head, tail, parent) in BONES.items():
    bone = rig.data.edit_bones.new(name)
    bone.head, bone.tail = head, tail
    if parent:
        bone.parent = rig.data.edit_bones[parent]
bpy.ops.object.mode_set(mode="OBJECT")


def worn(name, *tubes):
    """`tubes`: (from, to, how wide, how deep, its bone)"""
    points, faces, groups = [], [], {}
    for a, b, wide, deep, bone in tubes:
        first, rings, steps = len(points), 14, 20
        for ring in range(rings + 1):
            middle = np.array(a, float) + (np.array(b, float) - np.array(a)) * ring / rings
            for step in range(steps):
                angle = math.tau * step / steps
                groups.setdefault(bone, []).append(len(points))
                points.append(tuple(middle + (wide * math.sin(angle), -deep * math.cos(angle), 0)))
        faces += [(first + r * steps + k, first + r * steps + (k + 1) % steps, first + (r + 1) * steps + (k + 1) % steps, first + (r + 1) * steps + k)
                  for r in range(rings) for k in range(steps)]
        if "Genesis" in name:                   # a body is closed
            faces += [tuple(range(first + steps - 1, first - 1, -1)), tuple(range(first + rings * steps, first + (rings + 1) * steps))]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    solid = bmesh.new()
    solid.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(solid, faces=solid.faces)
    solid.to_mesh(mesh)
    solid.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    for bone, mine in groups.items():
        obj.vertex_groups.new(name=bone).add(mine, 1.0, "REPLACE")
    obj.parent = rig
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


trunk = lambda low, high, more, bone="chestUpper": ((0, 0, low), (0, 0, high), .16 + more, .10 + more, bone)        # noqa: E731
limbs = lambda wide, *names: [(*BONES[s + name][:2], wide, wide, s + name) for s in "lr" for name in names]     # noqa: E731
feet = lambda wide, high: [((x, -.05, 0), (x, -.02, high), wide, wide + .05, f"{s}Foot") for s, x in (("l", .09), ("r", -.09))]      # noqa: E731
body = worn("Genesis 8 Female Mesh", trunk(.9, 1.45, 0), *limbs(.03, "ShldrBend", "ForearmBend"), *limbs(.06, "ThighBend", "Shin"), *feet(.04, .1),
            ((0, 0, 1.5), (0, 0, 1.75), .08, .09, "head"))
made = {"Shirt": worn("Shirt", trunk(.9, 1.45, .01), *limbs(.045, "ShldrBend")), "Dress": worn("Dress", trunk(.6, 1.45, .02)),
        "Jeans": worn("Jeans", trunk(.88, 1.05, .008, "hip"), *limbs(.075, "ThighBend", "Shin")), "Skirt": worn("Skirt", trunk(.55, 1.05, .03, "hip")),
        "Boots": worn("Boots", *feet(.055, .14)), "Socks": worn("Socks", *feet(.046, .16)), "Gloves": worn("Gloves", *limbs(.04, "Hand")),
        "Jumpsuit": worn("Jumpsuit", trunk(.9, 1.45, .015), *limbs(.05, "ShldrBend"), *limbs(.08, "ThighBend", "Shin")), "Panties": worn("Panties", trunk(.9, 1.0, .005, "hip"))}
mask = body.vertex_groups.new(name="Hidden under Boots")
mask.add([v.index for v in body.data.vertices if v.co.z < .1 and abs(v.co.x) > .03], 1.0, "REPLACE")
hide = body.modifiers.new("Hidden under Boots", "MASK")
hide.vertex_group, hide.invert_vertex_group = mask.name, True
layer.update()

wardrobe = Wardrobe(scene, layer)
assert {name: piece.kind for (_, name), piece in wardrobe.pieces.items()} == {
    "Shirt": "shirt", "Dress": "dress", "Jeans": "pants", "Skirt": "skirt", "Boots": "shoes", "Socks": "socks", "Gloves": "gloves", "Jumpsuit": "suit"}, wardrobe.about()
assert [one["name"] for one in wardrobe.about() if "no" in one] == ["Panties"], "underwear stays on"
assert {part for _, part in wardrobe.layers} == {"top", "bottom", "feet"}
wardrobe.choose()
assert all(one.obj.hide_viewport for one in wardrobe.layers.values()) and not made["Shirt"].hide_viewport
for (_, part), one in wardrobe.layers.items():
    z = [v.co.z for v in one.obj.data.vertices]
    low, high = {"top": (.85, 1.47), "bottom": (.7, 1.2), "feet": (-.01, .11)}[part]
    assert z and low < min(z) and max(z) < high, (part, min(z), max(z))

face = -math.pi / 2
for (_, name), piece, stands in [(*one, stands) for stands in ((0.0, 0.0, 0.0), (7.0, -5.0, 0.0)) for one in wardrobe.pieces.items()]:
    rig.location = stands                       # far from the middle of the scene it has to look the same
    layer.update()
    hand = np.array((-.3, -.3, 1.1)) + stands
    assert piece.long == doll.WEAR_LONG[piece.kind]
    piece.bind((0.0, -1.0))
    piece.show(True)

    def cloth(made, *flat):
        piece.set(made, 1.0, *flat)
        layer.update()
        return coat._places(piece.copies[0], bpy.context.evaluated_depsgraph_get())
    for copy in piece.copies if name == "Jumpsuit" else ():
        for one in [m for m in copy.modifiers if m.type == "SHRINKWRAP"]:
            one.show_viewport = False           # the flat ends of these tubes throw it about; no Genesis body does
    home, before = piece.bound["points"], None
    start = np.abs(cloth(piece.coming_off(0.0, hand, face)[0]) - home).max(1)
    assert np.percentile(start, 85) < 2e-3 and start.max() < 0.08, (name, "begins as it was worn")
    for step in range(int(piece.long * 30) + 1):
        now = cloth(piece.coming_off(step / 30, hand, face)[0])
        gone = np.zeros(1) if before is None else np.abs(now - before).max(1)
        assert np.isfinite(now).all() and np.percentile(gone, 95) < 0.2 and (gone > 0.3).mean() < 0.03, (name, step / 30, np.percentile(gone, 95), gone.max())
        before = now
    held = np.argmin(((home - piece.bound["collar"]) ** 2).sum(1))
    assert np.linalg.norm(before[held] - hand) < 0.06, (name, before[held], "the hand has it")
    held = piece.coming_off(piece.long, hand, face)[0]
    there = np.array((*(hand + (.5, .3, 0))[:2], 0.0))
    ends, half = [cloth(made) for made in (held, piece.lies(there, 1.0))], cloth(piece.between(held, piece.lies(there, 1.0), 0.5))
    assert np.abs(half.mean(0) - (ends[0].mean(0) + ends[1].mean(0)) / 2).max() < 0.6, (name, stands, "it goes straight to the floor")
    flat = cloth(piece.lies((1.0, 2.0, 0.5), 0.0), piece.flat, 0.5)
    assert abs(flat[:, 2].min() - 0.5) < 0.03 and flat[:, 2].max() < 0.72 and np.abs(flat[:, :2].mean(0) - (1, 2)).max() < 0.5, (name, flat.min(0), flat.max(0))
    piece.show(False)

under = wardrobe.layers["April", "top"]
under.show(True)
assert not under.obj.hide_viewport and under.sunk.strength < 0.0, "the skin is a little lower, so that it never comes through"
folded = wardrobe.layers["April", "bottom"]
folded.show(True)
assert folded.folds is None or folded.folds.show_viewport, "skin in a fold isn't drawn under the cloth"
wardrobe.leave()
assert folded.folds is None or not folded.folds.show_viewport
assert under.obj.hide_viewport and under.sunk.strength == 0.0
print("DRESS OK")
