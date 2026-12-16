"""Generate a realistic fake DAZ content library for stress tests.

Layout follows what DAZ Install Manager produces: People/<Figure>/..., Props, Environments,
Runtime/Support/<STORE>_<SKU>_<Name>.dsx (+ .jpg product image), Runtime/Textures, data/.
"""
import gzip, json, os, random, sys
from PIL import Image, ImageDraw

root = sys.argv[1]; nprod = int(sys.argv[2]) if len(sys.argv) > 2 else 300
random.seed(7)
FIGS = [("Genesis 9", "Genesis 9", "/Genesis 9"), ("Genesis 8 Female", "Genesis 8 Female", "/Genesis 8/Female"),
        ("Genesis 8 Male", "Genesis 8 Male", "/Genesis 8/Male"), ("Genesis 8.1 Female", "Genesis 8 Female", "/Genesis 8/Female 8_1"),
        ("Genesis 3 Female", "Genesis 3 Female", "/Genesis 3/Female")]
KINDS = [  # folder, ContentType, duf type, names
    ("Clothing", "Follower/Wardrobe/Dress", "wearable", ["Dress", "Skirt", "Top", "Boots", "Jacket"]),
    ("Hair", "Follower/Hair", "wearable", ["Long Hair", "Bob Hair", "Ponytail", "Braids"]),
    ("Poses", "Preset/Pose", "preset_pose", ["Stand", "Sit", "Walk", "Run", "Lean"]),
    ("Characters", "Actor/Character", "preset_character", ["Character", "Full Body", "Head"]),
    ("Materials", "Preset/Materials", "preset_material", ["Skin Light", "Skin Dark", "Eyes Blue", "Makeup"]),
]
STORES = ["DAZ_3D", "Renderosity", "IMG"]
ADJ = ["Summer", "Gothic", "Urban", "Fantasy", "Sci-Fi", "Casual", "Elegant", "Rustic", "Neon", "Royal"]
NOUN = ["Outfit", "Style", "Collection", "Bundle", "Set", "Pack"]
colors = [(200,80,60),(60,120,200),(80,160,90),(180,160,60),(140,70,160),(70,70,70)]

def png(path, size, col, text=""):
    im = Image.new("RGB", (size, size), col)
    d = ImageDraw.Draw(im); d.rectangle([4, 4, size-5, size-5], outline=(255,255,255))
    if text: d.text((8, size//2 - 6), text[:18], fill=(255,255,255))
    im.save(path)

sup = os.path.join(root, "Runtime", "Support"); os.makedirs(sup, exist_ok=True)
count = 0
for p in range(nprod):
    fig, fig_folder, compat = random.choice(FIGS)
    folder, ctype, dtype, names = random.choice(KINDS)
    pname = "%s %s for %s" % (random.choice(ADJ), random.choice(NOUN), fig) if p % 9 else "%s Props %d" % (random.choice(ADJ), p)
    sku = str(10000 + p)
    store = random.choice(STORES)
    vendor = "Vendor%d" % (p % 23)
    manual = p % 11 == 0   # installed by hand: no .dsx
    assets = []
    if p % 9 == 0:   # props product
        base = os.path.join("Props", vendor, pname)
        ctype2, dtype2, items = "Prop", "prop", ["Chair", "Table", "Lamp", "Crate", "Barrel"]
    else:
        base = os.path.join("People", fig_folder, folder, vendor, pname)
        ctype2, dtype2, items = ctype, dtype, names
    os.makedirs(os.path.join(root, base), exist_ok=True)
    texdir = os.path.join(root, "Runtime", "Textures", vendor, pname.replace(" ", "")); os.makedirs(texdir, exist_ok=True)
    col = random.choice(colors)
    for k in range(random.randint(4, 14)):
        nm = "%s %02d" % (random.choice(items), k)
        rel = os.path.join(base, nm + ".duf")
        tex = os.path.join(texdir, "%s_%02d_D.jpg" % (pname.replace(" ", ""), k))
        if k == 0: png(tex, 32, col)
        missing = (p % 17 == 0 and k == 1)
        doc = {"file_version": "0.6.0.0", "asset_info": {"id": "/" + rel.replace(os.sep, "/"), "type": dtype2,
               "contributor": {"author": vendor}, "revision": "1.0"},
               "image_library": [{"map": [{"url": "/" + os.path.relpath(tex if not missing else tex.replace("_D", "_GONE"), root).replace(os.sep, "/")}]}]}
        data = json.dumps(doc).encode()
        with open(os.path.join(root, rel), "wb") as fh:
            fh.write(gzip.compress(data) if k % 2 else data)
        png(os.path.join(root, rel) + ".png", 91, col, nm)
        if k % 3 == 0:
            png(os.path.join(root, base, nm + ".tip.png"), 256, col, nm)
        ct_item = ctype2
        if ctype2 == "Follower/Wardrobe/Dress":   # real products mix wardrobe kinds
            ct_item = "Follower/Wardrobe/" + {"Skirt": "Pants", "Top": "Shirt", "Boots": "Shoe",
                                              "Jacket": "Outerwear"}.get(nm.split()[0], "Dress")
        assets.append((rel, ct_item)); count += 1
    # a data/ support file
    dd = os.path.join(root, "data", vendor, pname.replace(" ", "")); os.makedirs(dd, exist_ok=True)
    open(os.path.join(dd, "mesh.dsf"), "w").write("{}")
    if manual:
        continue
    fname = "%s_%s_%s" % (store, sku, pname.replace(" ", "_"))
    with open(os.path.join(sup, fname + ".dsx"), "w") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<ProductSupport VERSION="0.1">\n')
        fh.write(' <ProductName VALUE="%s"/>\n <ProductToken VALUE="%s"/>\n <Artists>\n  <Artist VALUE="%s"/>\n </Artists>\n <Assets>\n' % (pname, sku, vendor))
        for rel, ct in assets:
            fh.write('  <Asset VALUE="%s">\n   <ContentType VALUE="%s"/>\n' % (rel.replace(os.sep, "/"), ct))
            if not ct == "Prop":
                fh.write('   <Compatibilities>\n    <Compatibility VALUE="%s"/>\n   </Compatibilities>\n' % compat)
            fh.write('  </Asset>\n')
        fh.write(' </Assets>\n</ProductSupport>\n')
    png(os.path.join(sup, fname + ".jpg"), 180, col, pname)
# duplicates: copy some textures to a Downloads folder
dl = os.path.join(root, "..", "Downloads"); os.makedirs(dl, exist_ok=True)
print("generated", count, "duf files in", nprod, "products")
