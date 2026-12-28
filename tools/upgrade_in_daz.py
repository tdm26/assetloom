"""Makes some upgraded items (upgrade_item.py) from a real library and loads them in a hidden DAZ Studio, to see what it makes of them.

    python tools/upgrade_in_daz.py "E:/My DAZ 3D Library" C:/somewhere/new "C:/Program Files/DAZ 3D/DAZStudio6/DAZStudio.exe"

Everything is written in the new folder, which is a small library of its own; the real one is only read. result.json there tells what
happened at each step, next to the pictures."""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from assetloom import dazfile, upgrade_item  # noqa: E402

G9, G8, G3 = "Genesis 9", "Genesis 8 Female", "Genesis 3 Female"
ITEMS = {
    "henley": ("Genesis 8 Male/Clothing/Henley Outfit/Henley !Outfit All.duf", G9, "Wardrobe"),
    "faye": (G3 + "/Hair/dForce Faye Hair/Faye Hair.duf", G9, "Hair"),
    "angry": (G8 + "/Expressions/Darkside/Tasha 8/Angry/Darkside - Angry 10 Tasha 8.duf", G9, "Expression"),
    "reach": (G8 + "/Poses/Zeddicuss/Z Pose Library Reaching/03 Bottom/Z POSLRE Btm 11 G8F Reaching.duf", G9, "Pose"),
    "sanny": (G8 + "/Characters/HS Sanny.duf", G9, "Character"),
    "towel": (G9 + "/Clothing/SickleYield/SY dForce Towels for Genesis 9/SYTG9 Chest Towel Genesis 9.duf", G8, "Wardrobe"),
    "shorts": (G9 + "/Clothing/xtrart-3d/X-Fashion Overclock Comfort Outfit/XF-Overclock Comfort Shorts G9.duf", G8, "Wardrobe"),
    "old": (G9 + "/Poses/Zeddicuss/Z Pose Library Old Age/Genesis 9 Feminine/01 Full Body/Z POSLOA Full 15 G9F Old Age Mirror.duf", G8, "Pose"),
    "mandy": (G9 + "/Characters/Vo Mandy G9 HD F.duf", G8, "Character")}


def main(library, out, daz=""):
    slash = lambda p: p.replace("\\", "/")
    library, out = os.path.abspath(library), os.path.abspath(out)
    lib = os.path.join(out, "lib")
    for d in ("data", "Runtime"):
        os.makedirs(os.path.join(lib, d))
    roots, new = [lib, library], {}
    for k, (rel, to, _sub) in ITEMS.items():
        src, dst, t = os.path.join(library, "People", rel), os.path.join(lib, "People", rel), time.time()
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)
        new[k] = upgrade_item.make(dst, to, roots)[0]
        os.remove(dst)
        print("%s: %.0f s" % (k, time.time() - t), flush=True)

    def asset(k, made=True):
        rel, to, sub = ITEMS[k]
        p = new[k] if made else os.path.join(library, "People", rel)
        n = os.path.splitext(os.path.basename(p))[0]
        return {"name": n, "own_name": n, "type": "daz", "subtype": sub, "primary": slash(p), "figure": to if made else rel.split("/")[0],
                "made_for": "", "files": [], "maps": {}}

    def figure(name):
        return {"name": name, "open": slash(os.path.join(library, "People", name, upgrade_item.BASES[name] + ".duf"))}

    def shot(what, name):
        return {"shot": what, "out": name}
    # a dial that is written while the figure is in the scene: three ways to make it known there
    doc = dazfile.load_json(new["angry"])
    dial = next(a["url"] for a in doc["scene"]["animations"] if a["keys"][0][1])
    i = dial.split("#")[1].split(":")[0]
    url = "/data/DAZ%%203D/Genesis%%209/Base/Morphs/AssetLoom/Upgrades/%s.dsf" % i.replace("AssetLoom%20", "", 1)
    doc["scene"]["modifiers"] = [{"id": "AL-1", "url": "%s#%s" % (url, i), "parent": "name://@selection:", "channel": {
        "id": "value", "type": "float", "name": "Value", "value": 0, "current_value": 1}}]
    ways = []
    for kind in ("preset_shape", "modifier"):
        doc["asset_info"]["type"] = kind
        ways.append(os.path.join(lib, "way %s.duf" % kind))
        with open(ways[-1], "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
    from urllib.parse import unquote
    ways.append(os.path.join(lib, *unquote(url).strip("/").split("/")))
    scenes = [
        [figure(G9), {"dir": slash(lib)}, asset("angry"), {"name": "way 1", "open": slash(ways[0])}, {"name": "way 2", "open": slash(ways[1])},
         {"name": "way 3", "open": slash(ways[2])}, asset("angry"), shot("head", "a_new_dial")],
        [figure(G9), asset("henley"), asset("faye"), shot("all", "b_outfit"), shot("head", "b_hair"), asset("reach"), shot("all", "b_pose")],
        [figure(G3), asset("faye", False), shot("head", "c_hair_original")],
        [figure(G8), asset("towel"), asset("shorts"), shot("all", "d_towel"), asset("old"), shot("all", "d_pose")],
        [asset("sanny"), shot("head", "e_sanny_new")], [asset("sanny", False), shot("head", "e_sanny_original")],
        [asset("mandy"), shot("head", "f_mandy_new")], [asset("mandy", False), shot("head", "f_mandy_original")]]
    job = os.path.join(out, "job.json")
    with open(job, "w", encoding="utf-8") as fh:
        json.dump({"id": "upgrades", "dir": slash(out), "result": slash(os.path.join(out, "result.json")), "content_dirs": [slash(library)],
                   "scenes": scenes, "quit": True}, fh, indent=1)
    hosts = os.path.join(HERE, "hosts", "daz")
    read = lambda p: open(p, encoding="utf-8").read()
    text = read(os.path.join(hosts, "AssetLoom Render Picture.dsa")).replace("// %%ASSETLOOM_CORE%%", read(os.path.join(hosts, "assetloom_core.dsi")))
    text = text.replace("%%ASSETLOOM_HOME%%", slash(os.path.join(out, "home"))).replace("%%ASSETLOOM_VERSION%%", "test")
    os.makedirs(os.path.join(out, "home", "logs"))
    script = os.path.join(out, "upgrade_in_daz.dsa")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(text[:text.rindex("\ttry {\n\t\tif (!job)")] + read(os.path.join(HERE, "tools", "upgrade_in_daz.js")))
    args = [daz, "-instanceName", "AssetLoomRender", "-noPrompt", "-noDefaultScene", "-headless", "-scriptArg", slash(job), slash(script)]
    if not daz:
        return print("Made. DAZ Studio was not started.")
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("DAZ Studio runs as process %d" % p.pid, flush=True)
    p.wait()


if __name__ == "__main__":
    main(*sys.argv[1:])
