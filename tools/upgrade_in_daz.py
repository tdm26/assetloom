"""Makes some upgraded items (upgrade_item.py) from a real library and loads them in a hidden DAZ Studio, to see what it makes of them.

    python tools/upgrade_in_daz.py "E:/My DAZ 3D Library" C:/somewhere/new "C:/Program Files/DAZ 3D/DAZStudio6/DAZStudio.exe" [angry sanny mandy]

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
from assetloom import dazfile, meshview, upgrade_eyes, upgrade_item  # noqa: E402

G9, G8 = "Genesis 9", "Genesis 8 Female"
ITEMS = {
    "angry": (G8 + "/Expressions/Darkside/Tasha 8/Angry/Darkside - Angry 10 Tasha 8.duf", G9, "Expression"),
    "sanny": (G8 + "/Characters/HS Sanny.duf", G9, "Character"),
    "mandy": (G9 + "/Characters/Vo Mandy G9 HD F.duf", G8, "Character")}


def main(library, out, daz="", *only):
    slash = lambda p: p.replace("\\", "/")
    library, out = os.path.abspath(library), os.path.abspath(out)
    lib = os.path.join(out, "lib")
    for d in ("data", "Runtime"):
        os.makedirs(os.path.join(lib, d))
    roots, new = [lib, library], {}
    for k, (rel, to, _sub) in ITEMS.items():
        if only and k not in only:
            continue
        src, dst, t = os.path.join(library, "People", rel), os.path.join(lib, "People", rel), time.time()
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)
        extra = []                          # the eyebrows are an item of their own; it, too, is made in the new library
        for w, v in upgrade_eyes.addons(dazfile.load_json(src)).items():
            f = str((v.get("value") or {}).get("AssetFile") or "").strip("/")
            if w.lower().endswith("/eyebrows") and (p := meshview.find("/" + f, [library])):
                extra.append(os.path.join(lib, f))
                os.makedirs(os.path.dirname(extra[0]), exist_ok=True)
                shutil.copy(p, extra[0])
        new[k], notes = upgrade_item.make(dst, to, roots)
        print(k, notes, flush=True)
        for p in [dst, *extra]:
            os.remove(p)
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
    scenes = []
    if "angry" in new:
        # a dial that is written while the figure is in the scene, in a pose preset instead of a shape preset
        p = new["angry"]
        with open(p.replace("Angry 10", "Pose Angry 10"), "w", encoding="utf-8") as fh:
            d = json.loads(json.dumps(dazfile.load_json(p)).replace("Angry%2010", "Pose%20Angry%2010").replace("Angry 10", "Pose Angry 10"))
            d["asset_info"]["type"] = "preset_pose"
            json.dump(d, fh)
        f = os.path.join(lib, "data", "DAZ 3D", "Genesis 9", "Base", "Morphs", "AssetLoom", "Upgrades", os.path.basename(p)[:-4] + ".dsf")
        with open(f.replace("Angry 10", "Pose Angry 10"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(dazfile.load_json(f)).replace("Angry%2010", "Pose%20Angry%2010").replace("Angry 10", "Pose Angry 10"))
        as_pose = {**asset("angry"), "primary": slash(p.replace("Angry 10", "Pose Angry 10"))}
        scenes += [[figure(G9), {"dir": slash(lib)}, asset("angry"), shot("head", "a_new_dial")],
                   [figure(G9), as_pose, shot("head", "b_new_dial_in_a_pose")]]
    for k in ("sanny", "mandy"):
        if k in new:
            scenes += [[{"dir": slash(lib)}, asset(k), shot("head", k + "_new")], [asset(k, False), shot("head", k + "_original")]]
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
