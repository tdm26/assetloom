"""A picture catalog of the products in the library, as one folder with a web page: open it on
a phone or tablet (copy the folder, or put it in a cloud folder) to see what you own while you
shop. Works without internet and holds names and small pictures only, no paths and no assets."""
from __future__ import annotations

import json
import os
import shutil

from PIL import Image

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>My 3D library</title><style>
:root{color-scheme:dark light}body{margin:0;font:15px/1.4 system-ui,sans-serif;background:#1e1e1e;color:#eee}
header{position:sticky;top:0;background:#262626;padding:10px 12px;display:flex;gap:8px;flex-wrap:wrap;z-index:1}
input,select{font:inherit;font-size:16px;padding:9px;border-radius:7px;border:1px solid #555;background:#1b1b1b;color:#eee;min-width:0}
input{flex:1 1 220px}select{flex:0 1 170px}#n{width:100%;color:#aaa;font-size:13px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:12px;padding:12px}
figure{margin:0}img,.no{width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;background:#333;display:block}
figcaption{padding-top:5px;overflow-wrap:anywhere}small{color:#aaa;display:block}
button{font:inherit;display:block;margin:4px auto 30px;padding:10px 22px;border-radius:7px;border:1px solid #666;background:#333;color:#eee}
</style></head><body><header><input id="q" type="search" placeholder="Search what you own" aria-label="Search">
<select id="f" aria-label="Figure"></select><select id="c" aria-label="Category"></select><div id="n" role="status"></div></header>
<main id="m"></main><button id="b" hidden>Show more</button><script src="products.js"></script><script>
const P=window.PRODUCTS,$=i=>document.getElementById(i),flat=s=>s.toLowerCase().normalize("NFD").replace(/[^a-z0-9]+/g,"");
P.forEach(p=>{p.s=flat([p.n,p.v,p.t,p.f,p.c].join(" "))});
function opts(id,key,all){const v=[...new Set(P.map(p=>p[key]).filter(Boolean))].sort();
 $(id).append(new Option(all,""),...v.map(x=>new Option(x,x)))}
opts("f","f","Any figure");opts("c","c","Any category");let hit=[],shown=0;
function more(){for(const p of hit.slice(shown,shown+120)){const f=document.createElement("figure");
 let i;if(p.i){i=new Image();i.loading="lazy";i.alt="";i.src="pictures/"+p.i}else{i=document.createElement("div");i.className="no"}
 const c=document.createElement("figcaption");c.textContent=p.n;const s=document.createElement("small");
 s.textContent=[p.t,p.f,p.k+(p.k==1?" item":" items")].filter(Boolean).join(" \\u00b7 ");c.append(s);f.append(i,c);$("m").append(f)}
 shown+=120;$("b").hidden=shown>=hit.length}
function go(){const w=$("q").value.split(/\\s+/).map(flat).filter(Boolean),f=$("f").value,c=$("c").value;
 hit=P.filter(p=>(!f||p.f==f)&&(!c||p.c==c)&&w.every(x=>p.s.includes(x)));shown=0;$("m").textContent="";
 $("n").textContent=hit.length.toLocaleString()+" of "+P.length.toLocaleString()+" products";more()}
let t;$("q").oninput=()=>{clearTimeout(t);t=setTimeout(go,150)};$("f").onchange=$("c").onchange=go;$("b").onclick=more;go();
</script></body></html>
"""


def products(index, hide_adult: bool = True) -> list[dict]:
    """One entry per product with the picture to show for it."""
    out: dict[str, dict] = {}
    for p, sub, fig, store, artist, image, preview, adult in index.conn.execute(
            "SELECT json_extract(a.meta, '$.product') AS p, a.subtype, json_extract(a.meta, '$.figure'), "
            "json_extract(a.meta, '$.store'), json_extract(a.meta, '$.author'), "
            "json_extract(a.meta, '$.product_image'), a.preview, COALESCE(u.adult, a.adult, 0) "
            "FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id "
            "WHERE p IS NOT NULL AND p != '' AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
            "AND COALESCE(u.hidden, 0) = 0 ORDER BY a.name"):
        d = out.setdefault(p, {"name": p, "items": 0, "adult": 0, "subs": {}, "figs": {}, "store": "",
                               "artist": "", "pictures": []})
        d["items"] += 1
        d["adult"] += 1 if adult else 0
        d["subs"][sub] = d["subs"].get(sub, 0) + 1
        if fig:
            d["figs"][fig] = d["figs"].get(fig, 0) + 1
        d["store"] = d["store"] or store or ""
        d["artist"] = d["artist"] or artist or ""
        if image and image not in d["pictures"]:
            d["pictures"].insert(0, image)
        elif preview and len(d["pictures"]) < 4:
            d["pictures"].append(preview)

    def top(c):
        return max(c, key=lambda k: (c[k], k)) if c else ""
    rows = [{**d, "category": top(d["subs"]), "figure": top(d["figs"])} for d in out.values()
            if not (hide_adult and d["adult"] * 2 >= d["items"])]
    return sorted(rows, key=lambda d: d["name"].lower())


def export(index, dest: str, hide_adult: bool = True, size: int = 260, progress=None, cancelled=None) -> dict:
    """Write the catalog into ``dest`` (a new folder, or an earlier catalog, which is updated)."""
    if os.path.isdir(dest) and os.listdir(dest) and not os.path.exists(os.path.join(dest, "products.js")):
        raise ValueError("Choose an empty folder: this one has other files in it.")
    pics = os.path.join(dest, "pictures")
    if os.path.isdir(pics):
        shutil.rmtree(pics)
    os.makedirs(pics)
    rows = products(index, hide_adult)
    data, made = [], 0
    for i, d in enumerate(rows):
        if cancelled and cancelled():
            break
        name = ""
        for src in d["pictures"]:
            try:
                with Image.open(src) as im:
                    im.draft("RGB", (size * 2, size * 2))
                    im = im.convert("RGBA")
                    im.thumbnail((size, size))
                    bg = Image.new("RGB", im.size, (51, 51, 51))
                    bg.paste(im, mask=im.split()[3])
                    name = "%05d.jpg" % i
                    bg.save(os.path.join(pics, name), quality=80)
                made += 1
                break
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                name = ""
        data.append({"n": d["name"], "v": d["artist"], "t": d["store"], "f": d["figure"], "c": d["category"],
                     "k": d["items"], "i": name})
        if progress:
            progress(i + 1, len(rows))
    with open(os.path.join(dest, "products.js"), "w", encoding="utf-8") as fh:
        fh.write("window.PRODUCTS=" + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + ";")
    page = os.path.join(dest, "My 3D library.html")
    with open(page, "w", encoding="utf-8") as fh:
        fh.write(PAGE)
    return {"page": page, "products": len(data), "pictures": made}
