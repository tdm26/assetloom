"""A small but structurally real DAZ library (DSON files) for the compatibility tests.

Every file has the fields DAZ Studio writes (asset_info, node_library, geometry_library,
modifier_library, scene ...). File names deliberately say nothing useful, or lie
("G9_Morph_ForG8.dsf" is really for Genesis 8), so the tests prove that verdicts come
from file contents.
"""
from __future__ import annotations

import gzip
import json
import os

G9_BONES = ["hip", "pelvis", "spine1", "spine2", "spine3", "spine4", "neck1", "neck2", "head",
            "l_thigh", "r_thigh", "l_shin", "r_shin", "l_foot", "r_foot", "l_shoulder", "r_shoulder",
            "l_upperarm", "r_upperarm", "l_forearm", "r_forearm", "l_hand", "r_hand",
            "l_index1", "l_index2", "r_index1", "r_index2", "l_thumb1", "r_thumb1",
            "l_eye", "r_eye", "lowerjaw", "l_lipcorner", "r_lipcorner", "l_browinner", "r_browinner"]
G8_BONES = ["hip", "pelvis", "abdomenLower", "abdomenUpper", "chestLower", "chestUpper", "neckLower", "head",
            "lThighBend", "rThighBend", "lShin", "rShin", "lFoot", "rFoot", "lCollar", "rCollar",
            "lShldrBend", "rShldrBend", "lForearmBend", "rForearmBend", "lHand", "rHand", "lEye", "rEye"]


def enc(url_path: str) -> str:
    return url_path.replace(" ", "%20")


def write(root, rel, doc, gz=False):
    p = os.path.join(root, *rel.strip("/").split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = json.dumps(doc, indent=1).encode("utf-8")
    with open(p, "wb") as fh:
        fh.write(gzip.compress(data) if gz else data)
    return p


def figure(root, rel, node_id, label, vc, surfaces, bones, joints=None, graft=None, ctype="", gz=True):
    geo = {"id": node_id + "-1", "name": node_id, "type": "polygon_mesh",
           "vertices": {"count": vc, "values": [[0.0, 0.0, 0.0]] * 4},
           "polygon_material_groups": {"count": len(surfaces), "values": surfaces},
           "polylist": {"count": 1, "values": [[0, 0, 0, 1, 2, 3]]}}
    if graft:
        geo["graft"] = {"vertex_count": graft, "poly_count": 100, "vertex_pairs": {"count": 0, "values": []}}
    nodes = [{"id": node_id, "name": node_id, "type": "figure", "label": label,
              "presentation": {"type": ctype} if ctype else {}}]
    nodes += [{"id": b, "name": b, "type": "bone", "parent": "#" + node_id} for b in bones]
    doc = {"file_version": "0.6.0.0",
           "asset_info": {"id": enc(rel), "type": "figure", "contributor": {"author": "DAZ 3D"}},
           "geometry_library": [geo], "node_library": nodes,
           "modifier_library": [{"id": "SkinBinding", "name": "SkinBinding", "parent": "#" + node_id,
                                 "skin": {"node": "#" + node_id, "geometry": "#" + node_id + "-1",
                                          "vertex_count": vc,
                                          "joints": [{"id": j, "node": "#" + j} for j in (joints or bones)]}}]}
    return write(root, rel, doc, gz)


def morph(root, rel, mid, parent_url, vc, label, region="", group="/Morphs", visible=True, reads=(),
          bone_out=None, hd=False, pres="Modifier/Shape", gz=True):
    formulas = []
    for r in reads:
        formulas.append({"output": "%s?value" % ("Genesis9:" + enc(rel) + "#" + mid),
                         "operations": [{"op": "push", "url": "Genesis9:" + enc(r) + "?value"},
                                        {"op": "push", "val": 1}, {"op": "mult"}]})
    if bone_out:
        formulas.append({"output": "%s:%s#%s?center_point/x" % (bone_out, enc(parent_url.split("#")[0]), bone_out),
                         "operations": [{"op": "push", "url": "Genesis9:#" + mid + "?value"}]})
    m = {"id": mid, "name": mid, "parent": enc(parent_url),
         "presentation": {"type": pres, "label": "", "description": ""},
         "channel": {"id": "value", "type": "float", "name": mid, "label": label, "visible": visible,
                     "value": 0, "min": 0, "max": 1},
         "region": region, "group": group, "formulas": formulas}
    if vc is not None:
        m["morph"] = {"vertex_count": vc, "deltas": {"count": 2, "values": [[0, 0.1, 0, 0], [1, 0, 0.2, 0]]}}
        if hd:
            m["morph"]["hd_url"] = enc(rel[:-4] + ".dhdm")
    doc = {"file_version": "0.6.0.0", "asset_info": {"id": enc(rel), "type": "modifier"}, "modifier_library": [m]}
    p = write(root, rel, doc, gz)
    if hd:
        open(p[:-4] + ".dhdm", "wb").write(b"\0" * 16)
    return p


def preset(root, rel, atype, scene, images=(), image_layers=1):
    doc = {"file_version": "0.6.0.0", "asset_info": {"id": enc(rel), "type": atype}, "scene": scene}
    if images:
        doc["image_library"] = [{"id": "img%d" % i, "map": [{"url": enc(u)} for _ in range(image_layers)]}
                                for i, u in enumerate(images)]
    return write(root, rel, doc)


G9 = "/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf"
G9_MOUTH = "/data/DAZ 3D/Genesis 9/Genesis 9 Mouth/Genesis9Mouth.dsf"
G9_EYES = "/data/DAZ 3D/Genesis 9/Genesis 9 Eyes/Genesis9Eyes.dsf"
G8F = "/data/DAZ 3D/Genesis 8/Female/Genesis8Female.dsf"
DRESS = "/data/Vendor/Summer Dress/SummerDress.dsf"
M = "/data/DAZ 3D/Genesis 9/Base/Morphs"


def make_library(root: str) -> dict:
    """Builds the library and returns the paths the tests talk about."""
    P = {}
    P["g9"] = figure(root, G9, "Genesis9", "Genesis 9", 25182, ["Body", "Head", "Arms", "Legs", "Fingernails", "Toenails"],
                     G9_BONES)
    figure(root, G9_MOUTH, "Genesis9Mouth", "Genesis 9 Mouth", 5079, ["Teeth", "Gums", "Mouth Cavity", "Tongue"],
           ["lowerjaw"])
    figure(root, G9_EYES, "Genesis9Eyes", "Genesis 9 Eyes", 2120, ["Irises", "Sclera", "Pupils", "Cornea"],
           ["l_eye", "r_eye"])
    P["g8f"] = figure(root, G8F, "Genesis8Female", "Genesis 8 Female", 16556,
                      ["Torso", "Face", "Lips", "Arms", "Legs", "Irises", "Sclera"], G8_BONES)
    # clothing: a figure rigged to Genesis 9's bones
    P["dress_dsf"] = figure(root, DRESS, "SummerDress", "Summer Dress", 8000, ["Fabric", "Straps"],
                            ["hip", "pelvis", "spine1", "spine2", "l_thigh", "r_thigh"], ctype="Follower/Wardrobe/Dress")
    figure(root, "/data/Vendor/Old Shirt/OldShirt.dsf", "OldShirt", "Old Shirt", 3000, ["Cloth"],
           ["hip", "abdomenLower", "lShldrBend", "rShldrBend"])
    figure(root, "/data/Vendor/Graft/Graft.dsf", "Graft", "Graft", 900, ["Graft"], ["hip", "pelvis"], graft=25182)
    figure(root, "/data/Vendor/Long Hair/LongHair.dsf", "LongHair", "Long Hair", 4000, ["Hair"], ["head", "neck1"],
           ctype="Follower/Hair")

    # ---- morphs (names don't tell the truth; contents do)
    P["muscular"] = morph(root, M + "/DAZ 3D/Base/xq_001.dsf", "body_bs_Muscular", G9 + "#Genesis9", 25182,
                          "Muscular", region="Torso", group="/Morphs/Body/Muscle")
    P["head_long"] = morph(root, M + "/Vendor/Pack/hl.dsf", "head_Long", G9 + "#Genesis9", 25182, "Head Long",
                           region="Head", group="/Morphs/Head")
    P["nose"] = morph(root, M + "/Vendor/Pack/nw.dsf", "face_NoseWide", G9 + "#Genesis9", 25182, "Nose Wide",
                      region="Nose", group="/Morphs/Face/Nose")
    P["height"] = morph(root, M + "/Vendor/Pack/ht.dsf", "body_Height", G9 + "#Genesis9", 25182, "Height",
                        region="Body", group="/Morphs/Body/Proportions")
    P["liar"] = morph(root, M + "/Vendor/Pack/G9_Morph_ForG9.dsf", "liar", G9 + "#Genesis9", 16556, "Liar",
                      region="Body")                       # vertex count of Genesis 8: DAZ would refuse it
    P["needs"] = morph(root, M + "/Vendor/Pack/nd.dsf", "needs_other", G9 + "#Genesis9", 25182, "Needs Other",
                       reads=["/data/Other Vendor/Starter/Morphs/base_Missing.dsf#base_Missing"])
    P["hd"] = morph(root, M + "/Vendor/Pack/hd.dsf", "head_HDDetail", G9 + "#Genesis9", 25182, "HD Detail",
                    region="Head", hd=True)
    P["jcm"] = morph(root, M + "/DAZ 3D/Base/pJCM.dsf", "body_cbs_ElbowBend", G9 + "#Genesis9", 25182, "Elbow fix",
                     visible=False, pres="Modifier/Corrective")
    P["smile"] = morph(root, M + "/DAZ 3D/Base/fs.dsf", "facs_Smile", G9 + "#Genesis9", 25182, "Smile",
                       group="/Pose Controls/Head/Expressions", region="Face")
    P["erc"] = morph(root, M + "/Vendor/Pack/erc.dsf", "body_Tall", G9 + "#Genesis9", 25182, "Tall Legs",
                     region="Legs", group="/Morphs/Body/Proportions", bone_out="l_thigh")
    P["fangs"] = morph(root, G9_MOUTH.rsplit("/", 1)[0] + "/Morphs/V/f.dsf", "teeth_Fangs", G9_MOUTH + "#Genesis9Mouth",
                       5079, "Fangs", region="Mouth")
    P["g8_morph"] = morph(root, "/data/DAZ 3D/Genesis 8/Female/Morphs/V/G9_Morph_ForG8.dsf", "g8m",
                          G8F + "#Genesis8Female", 16556, "Looks like G9 by name")
    P["dress_morph"] = morph(root, "/data/Vendor/Summer Dress/Morphs/loose.dsf", "Loose", DRESS + "#SummerDress",
                             8000, "Loose Fit")

    # ---- figures as you load them
    P["g9_duf"] = preset(root, "/People/Genesis 9/Genesis 9.duf", "figure", {"nodes": [
        {"id": "Genesis9", "url": enc(G9 + "#Genesis9"), "label": "Genesis 9"},
        {"id": "Genesis9Mouth", "url": enc(G9_MOUTH + "#Genesis9Mouth"), "parent": "#Genesis9",
         "conform_target": "#Genesis9"},
        {"id": "Genesis9Eyes", "url": enc(G9_EYES + "#Genesis9Eyes"), "parent": "#Genesis9",
         "conform_target": "#Genesis9"}]})
    P["g8_duf"] = preset(root, "/People/Genesis 8 Female/Genesis 8 Female.duf", "figure", {"nodes": [
        {"id": "Genesis8Female", "url": enc(G8F + "#Genesis8Female")}]})
    P["ava"] = preset(root, "/People/Genesis 9/Characters/V/Ava.duf", "preset_character", {"modifiers": [
        {"url": enc(M + "/Vendor/Pack/hl.dsf#head_Long"), "channel": {"id": "value", "current_value": 0.6}},
        {"url": enc(M + "/Vendor/Pack/nw.dsf#face_NoseWide"), "channel": {"id": "value", "current_value": 1}}]})
    P["broken_char"] = preset(root, "/People/Genesis 9/Characters/V/Zed.duf", "preset_shape", {"modifiers": [
        {"url": enc(M + "/Vendor/Pack/hl.dsf#head_Long"), "channel": {"current_value": 1}},
        {"url": enc(M + "/Gone/Gone.dsf#gone"), "channel": {"current_value": 1}}]})

    # ---- materials
    os.makedirs(os.path.join(root, "Runtime", "Textures", "V"), exist_ok=True)
    for n in ("skin.jpg", "iris.jpg", "lips.png", "fabric.jpg"):
        open(os.path.join(root, "Runtime", "Textures", "V", n), "wb").write(b"\xff\xd8\xff")
    mat = lambda geo, groups, extra="studio/material/uber_iray": [
        {"id": g, "url": "#" + g, "geometry": "#" + geo, "groups": [g], "extra": [{"type": extra}]} for g in groups]
    P["skin"] = preset(root, "/People/Genesis 9/Materials/V/a1.duf", "preset_material",
                       {"materials": mat("Genesis9-1", ["Body", "Head", "Arms", "Legs"])},
                       images=["/Runtime/Textures/V/skin.jpg"])
    P["eyes"] = preset(root, "/People/Genesis 9/Materials/V/a2.duf", "preset_material",
                       {"materials": mat("Genesis9Eyes-1", ["Irises"])}, images=["/Runtime/Textures/V/iris.jpg"])
    P["makeup"] = preset(root, "/People/Genesis 9/Materials/V/a3.duf", "preset_material",
                         {"materials": mat("Genesis9-1", ["Head"])}, images=["/Runtime/Textures/V/lips.png"],
                         image_layers=2)
    P["missing_tex"] = preset(root, "/People/Genesis 9/Materials/V/a4.duf", "preset_material",
                              {"materials": mat("Genesis9-1", ["Body", "Arms"])},
                              images=["/Runtime/Textures/V/not_there.jpg"])
    P["g8_skin"] = preset(root, "/People/Genesis 9/Materials/V/G9 Skin.duf", "preset_material",
                          {"materials": mat("Genesis8Female-1", ["Torso", "Face", "Arms"])})
    P["teeth"] = preset(root, "/People/Genesis 9/Materials/V/a5.duf", "preset_material",
                        {"materials": mat("Genesis9Mouth-1", ["Teeth", "Gums"])})
    P["aoa"] = preset(root, "/People/Genesis 9/Materials/V/a6.duf", "preset_material",
                      {"materials": mat("Genesis9-1", ["Body", "Head"], "studio/material/daz_shader")})
    P["dress_mat"] = preset(root, "/People/Genesis 9/Clothing/V/Summer Dress/Red.duf", "preset_material",
                            {"materials": mat("SummerDress-1", ["Fabric"])}, images=["/Runtime/Textures/V/fabric.jpg"])

    # ---- poses and animations
    rot = lambda b, keys=1: {"url": "name://@selection/%s:?rotation/x/value" % b,
                             "keys": [[i / 30.0, 10.0 * i] for i in range(keys)]}
    P["stand"] = preset(root, "/People/Genesis 9/Poses/V/p1.duf", "preset_pose",
                        {"animations": [rot(b) for b in G9_BONES[:20]]})
    P["g8_pose"] = preset(root, "/People/Genesis 9/Poses/V/G9 Pose.duf", "preset_pose",
                          {"animations": [rot(b) for b in G8_BONES[:18]]})
    P["smile_pose"] = preset(root, "/People/Genesis 9/Expressions/V/e1.duf", "preset_pose",
                             {"animations": [{"url": "name://@selection#facs_Smile:?value", "keys": [[0, 1]]}]})
    P["missing_expr"] = preset(root, "/People/Genesis 9/Expressions/V/e2.duf", "preset_pose",
                               {"animations": [rot("head"), rot("lowerjaw"),
                                               {"url": "name://@selection#facs_NotInstalled:?value", "keys": [[0, 1]]}]})
    P["wave"] = preset(root, "/People/Genesis 9/Animations/V/w.duf", "preset_pose",
                       {"animations": [rot(b, 3) for b in G9_BONES[:20]]})
    P["puppeteer"] = preset(root, "/People/Genesis 9/Poses/V/pup.duf", "preset_puppeteer",
                            {"animations": [rot(b) for b in G9_BONES[:20]]})

    # ---- wearables
    P["dress"] = preset(root, "/People/Genesis 9/Clothing/V/Summer Dress/Summer Dress.duf", "wearable", {"nodes": [
        {"id": "SummerDress", "url": enc(DRESS + "#SummerDress"), "conform_target": "#Genesis9",
         "presentation": {"type": "Follower/Wardrobe/Dress"}}]}, images=["/Runtime/Textures/V/fabric.jpg"])
    P["shirt"] = preset(root, "/People/Genesis 8 Female/Clothing/Old Shirt.duf", "wearable", {"nodes": [
        {"id": "OldShirt", "url": enc("/data/Vendor/Old Shirt/OldShirt.dsf#OldShirt"), "conform_target": "#Genesis8Female"}]})
    P["graft"] = preset(root, "/People/Genesis 9/Anatomy/Graft.duf", "wearable", {"nodes": [
        {"id": "Graft", "url": enc("/data/Vendor/Graft/Graft.dsf#Graft"), "conform_target": "#Genesis9"}]})
    P["hair"] = preset(root, "/People/Genesis 9/Hair/V/Long Hair.duf", "wearable", {"nodes": [
        {"id": "LongHair", "url": enc("/data/Vendor/Long Hair/LongHair.dsf#LongHair"), "conform_target": "#Genesis9",
         "presentation": {"type": "Follower/Hair"}}],
        "modifiers": [], "extra": [{"type": "studio/simulation/dforce"}]})
    P["ghost"] = preset(root, "/People/Genesis 9/Clothing/V/Ghost.duf", "wearable", {"nodes": [
        {"id": "Ghost", "url": enc("/data/Vendor/Ghost/Ghost.dsf#Ghost"), "conform_target": "#Genesis9"}]})
    return P
