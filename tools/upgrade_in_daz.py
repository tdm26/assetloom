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

G9, G8 = "Genesis 9", "Genesis 8 Female"
ITEMS = {
    "angry": (G8 + "/Expressions/Darkside/Tasha 8/Angry/Darkside - Angry 10 Tasha 8.duf", G9, "Expression"),
    "sanny": (G8 + "/Characters/HS Sanny.duf", G9, "Character"),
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
    # the eyes of Genesis 9 are a figure of their own that follows the body: (as made, with moved joints, without a dial of their own)
    sanny = [asset("sanny")]
    base, name = os.path.join(lib, "data", "DAZ 3D", "Genesis 9"), "HS Sanny for Genesis 9"
    for v in "BC":
        def renamed(p, to, change=lambda d: d, v=v):
            t = json.dumps(dazfile.load_json(p))
            for lead in ("Morphs/AssetLoom/Upgrades/", "AssetLoom ", "AssetLoom%20"):
                for q in (name, name.replace(" ", "%20")):
                    t = t.replace(lead + q, lead + q.replace("Sanny", "Sanny" + v))
            with open(to, "w", encoding="utf-8") as fh:
                json.dump(change(json.loads(t)), fh)

        def joints(d):
            f = [x for x in body["modifier_library"][0]["formulas"] if "_eye?center_point" in x["output"]]
            f = json.loads(json.dumps(f).replace("Genesis%209/Base/Genesis9.dsf", "Genesis%209/Genesis%209%20Eyes/Genesis9Eyes.dsf").replace(
                "Genesis9:#", "Genesis9Eyes:#").replace("AssetLoom%20HS%20Sanny%20", "AssetLoom%20HS%20SannyB%20"))
            d["modifier_library"][0]["formulas"] = f
            return d
        up = lambda *a: os.path.join(base, *a, "Morphs", "AssetLoom", "Upgrades", "%s.dsf")
        body = dazfile.load_json(up("Base") % name)
        renamed(up("Base") % name, up("Base") % name.replace("Sanny", "Sanny" + v))
        if v == "B":
            renamed(up("Genesis 9 Eyes") % name, up("Genesis 9 Eyes") % name.replace("Sanny", "Sanny" + v), joints)
        p = new["sanny"].replace("HS Sanny for", "HS Sanny%s for" % v)
        renamed(new["sanny"], p)
        sanny.append({**sanny[0], "name": "Sanny " + v, "own_name": "Sanny " + v, "primary": slash(p)})
    scenes = [
        [figure(G9), {"dir": slash(lib)}, asset("angry"), {"name": "way 1", "open": slash(ways[0])}, {"name": "way 2", "open": slash(ways[1])},
         {"name": "way 3", "open": slash(ways[2])}, asset("angry"), shot("head", "a_new_dial")],
        *[[{**x, "boxes": True}, shot("head", "e_sanny_" + v)] for x, v in zip(sanny, "ABC")],
        [asset("mandy"), shot("head", "f_mandy_new")]]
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
