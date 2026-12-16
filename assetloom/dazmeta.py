"""DAZ product metadata.

Every product installed by DAZ Install Manager or DAZ Central leaves a
support file at ``<library>/Runtime/Support/<STORE>_<SKU>_<Name>.dsx``.
It is a small XML file listing the product name, store id, artists, and
every user-facing asset with its content type and compatible figure.

This module reads those files (once per library, cached by mtime) so
AssetLoom can group DAZ items by product, store and figure, and show which
figure an item fits. Products installed by hand have no .dsx; for those the
figure is guessed from the folder path.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

FIGURE_PATTERNS = [   # most specific first
    (r"genesis\s*9", "Genesis 9"),
    (r"genesis\s*8\s*female\s*8[\._]1", "Genesis 8.1 Female"),
    (r"genesis\s*8\s*male\s*8[\._]1", "Genesis 8.1 Male"),
    (r"genesis\s*8[\.\s_]?1\s*female|g8\.?1f", "Genesis 8.1 Female"),
    (r"genesis\s*8[\.\s_]?1\s*male|g8\.?1m", "Genesis 8.1 Male"),
    (r"genesis\s*8\s*female|g8f\b", "Genesis 8 Female"),
    (r"genesis\s*8\s*male|g8m\b", "Genesis 8 Male"),
    (r"genesis\s*8", "Genesis 8"),
    (r"genesis\s*3\s*female|g3f\b", "Genesis 3 Female"),
    (r"genesis\s*3\s*male|g3m\b", "Genesis 3 Male"),
    (r"genesis\s*3", "Genesis 3"),
    (r"genesis\s*2\s*female|g2f\b", "Genesis 2 Female"),
    (r"genesis\s*2\s*male|g2m\b", "Genesis 2 Male"),
    (r"genesis\s*2", "Genesis 2"),
    (r"genesis(?!\s*\d)", "Genesis"),
    (r"\bg9\b", "Genesis 9"),
    (r"victoria\s*4|\bv4\b", "Victoria 4"),
    (r"michael\s*4|\bm4\b", "Michael 4"),
]
_FIG_RE = [(re.compile(p, re.I), name) for p, name in FIGURE_PATTERNS]


def figure_from_text(text: str) -> str | None:
    t = (text or "").replace("\\", "/")
    for rx, name in _FIG_RE:
        if rx.search(t):
            return name
    return None


def figure_from_compat(values: list[str]) -> str | None:
    """'/Genesis 9' or '/Genesis 8/Female' -> a figure name."""
    for v in values:
        f = figure_from_text(v.replace("/", " ").strip())
        if f:
            return f
    return None


# DSX ContentType -> AssetLoom category
CONTENT_TYPES = [
    ("follower/wardrobe", "Wardrobe"), ("follower/hair", "Hair"), ("follower/attachment", "Wardrobe"),
    ("follower", "Wardrobe"), ("actor/character", "Character"), ("actor", "Figure"),
    ("preset/pose", "Pose"), ("preset/animation", "Pose"), ("preset/materials", "Material Preset"),
    ("preset/material", "Material Preset"), ("preset/shader", "Shader Preset"),
    ("preset/morph", "Morph"), ("preset/shape", "Shape Preset"), ("preset/character", "Character"),
    ("preset/light", "Light"), ("preset/camera", "Camera"), ("preset/render-settings", "Render Settings"),
    ("preset/environment", "Environment"), ("preset/layered-image", "Layered Image"),
    ("preset/dforce", "dForce"), ("preset/simulation", "dForce"), ("preset/visibility", "Visibility Preset"),
    ("preset/properties", "Properties Preset"), ("preset/deformer", "Morph"),
    ("preset/puppeteer", "Pose"), ("preset/script", "Script"), ("preset", "Preset"),
    ("prop", "Prop"), ("set", "Environment"), ("scene", "Scene"), ("camera", "Camera"),
    ("light", "Light"), ("modifier", "Morph"), ("script", "Script"),
]


def category_from_content_type(ct: str) -> tuple[str, str]:
    """'Follower/Wardrobe/Outerwear' -> ('Wardrobe', 'Wardrobe/Outerwear')."""
    low = (ct or "").strip().lower().replace(" ", "-")
    for prefix, cat in CONTENT_TYPES:
        if low == prefix or low.startswith(prefix + "/"):
            rest = (ct or "")[len(prefix):].strip("/ ")
            detail = cat + ("/" + rest.split("/")[-1] if rest else "")
            return cat, detail
    return "", ""


def gender_of(figure: str | None, path: str = "") -> str:
    t = ((figure or "") + " " + path).lower()
    if "female" in t or "g8f" in t or "g8.1f" in t or "g3f" in t or "victoria" in t:
        return "Female"
    if re.search(r"(?<!fe)male\b", t) or "g8m" in t or "g3m" in t or "michael" in t:
        return "Male"
    return ""


def _val(el, tag):
    x = el.find(tag)
    return (x.get("VALUE") or "").strip() if x is not None else ""


def parse_dsx(path: str) -> dict | None:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    base = os.path.basename(path)
    m = re.match(r"^(.+?)_(\d+)_(.+)\.dsx$", base, re.I)
    store = (m.group(1).replace("_", " ") if m else "") or ""
    info = {
        "product": _val(root, "ProductName") or (m.group(3).replace("_", " ") if m else base[:-4]),
        "sku": _val(root, "ProductToken") or (m.group(2) if m else ""),
        "store": {"DAZ 3D": "DAZ 3D", "DAZ_3D": "DAZ 3D"}.get(store, store),
        "artists": [a.get("VALUE", "") for a in root.iter("Artist") if a.get("VALUE")],
        "assets": {},
    }
    for ext in (".jpg", ".png", ".jpeg"):
        img = os.path.splitext(path)[0] + ext
        if os.path.isfile(img):
            info["image"] = img
            break
    for a in root.iter("Asset"):
        rel = (a.get("VALUE") or "").replace("\\", "/").lstrip("/").lower()
        if not rel:
            continue
        compat = [c.get("VALUE", "") for c in a.iter("Compatibility")]
        info["assets"][rel] = {
            "content_type": _val(a, "ContentType"),
            "figure": figure_from_compat(compat),
        }
    return info


class ProductIndex:
    """All .dsx products of the DAZ libraries seen in one scan."""

    def __init__(self):
        self.by_root: dict[str, dict[str, dict]] = {}   # root -> rel path -> asset info
        self.products = 0

    def load_root(self, root: str) -> dict[str, dict]:
        if root in self.by_root:
            return self.by_root[root]
        table: dict[str, dict] = {}
        sup = None
        for n in ("Runtime/Support", "runtime/support", "Runtime/support"):
            p = os.path.join(root, n)
            if os.path.isdir(p):
                sup = p
                break
        if sup:
            for n in os.listdir(sup):
                if not n.lower().endswith(".dsx"):
                    continue
                info = parse_dsx(os.path.join(sup, n))
                if not info:
                    continue
                self.products += 1
                prod = {k: info[k] for k in ("product", "sku", "store", "artists")}
                if info.get("image"):
                    prod["product_image"] = info["image"]
                for rel, ai in info["assets"].items():
                    table[rel] = dict(prod, **ai)
        self.by_root[root] = table
        return table


CLOUD_RE = re.compile(r"[\\/]data[\\/]cloud[\\/](\d+)_(\d+)[\\/]", re.I)


def connect_product(path: str) -> tuple[str, str] | None:
    """Daz Connect installs each product in data/cloud/<n>_<sku>/: returns (folder, sku)."""
    m = CLOUD_RE.search(path)
    if not m:
        return None
    return path[:m.end() - 1], m.group(2)


def daz_root_of(path: str, scan_root: str) -> str:
    """The DAZ library folder for a file: the parent of the first 'People',
    'Props', 'data', 'Runtime' ... folder in its path, else the scan root.
    Daz Connect products (data/cloud/1_<sku>/) are their own root."""
    cp = connect_product(path)
    if cp:
        return cp[0]
    rel = os.path.relpath(path, scan_root).replace("\\", "/").split("/")
    markers = {"people", "props", "environments", "light presets", "render presets",
               "scenes", "data", "runtime", "camera presets", "shader presets", "scripts",
               "figures", "characters", "poses", "wardrobe", "hair"}
    for i, part in enumerate(rel[:-1]):
        if part.lower() in markers:
            return os.path.join(scan_root, *rel[:i]) if i else scan_root
    return scan_root


def enrich(assets, scan_root: str, products: ProductIndex | None = None) -> ProductIndex:
    """Add product / store / sku / artists / figure to DAZ assets in place."""
    products = products or ProductIndex()
    for a in assets:
        if a.type != "daz":
            continue
        root = daz_root_of(a.primary, scan_root)
        table = products.load_root(root)
        rel = os.path.relpath(a.primary, root).replace("\\", "/").lower()
        hit = table.get(rel)
        if hit:
            for k in ("product", "sku", "store"):
                if hit.get(k):
                    a.meta[k] = hit[k]
            if hit.get("artists"):
                a.meta["artists"] = hit["artists"]
                a.meta.setdefault("author", hit["artists"][0])
            if hit.get("product_image"):
                a.meta["product_image"] = hit["product_image"]
            if hit.get("content_type"):
                a.meta["content_type"] = hit["content_type"]
                cat, detail = category_from_content_type(hit["content_type"])
                if cat:
                    a.subtype = cat
                    a.meta["category"] = detail
            if hit.get("figure"):
                a.meta["figure"] = hit["figure"]
        cp = connect_product(a.primary)
        if cp and not a.meta.get("product"):
            a.meta["sku"] = cp[1]
            a.meta["store"] = "DAZ 3D (Connect)"
            a.meta["product"] = "Daz Connect product %s" % cp[1]
        rel_path = os.path.relpath(a.primary, root)
        if not a.meta.get("figure"):
            f = figure_from_text(rel_path)
            if f:
                a.meta["figure"] = f
        if a.subtype == "Wardrobe" and re.search(r"[\\/]hair[\\/]", rel_path, re.I):
            a.subtype = "Hair"
        g = gender_of(a.meta.get("figure"), rel_path)
        if g:
            a.meta["gender"] = g
    return products


DEFAULT_DAZ_DIRS = [
    os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Documents", "My DAZ 3D Library"),
    os.path.join(os.path.expanduser("~"), "Documents", "DAZ 3D", "Studio", "My Library"),
    os.path.join(os.path.expanduser("~"), "Documents", "My DAZ 3D Library"),
    os.path.join(os.path.expanduser("~"), "Documents", "DAZ 3D", "Studio", "My DAZ Connect Library"),
    "/Users/Shared/My DAZ 3D Library",
]


def registry_content_dirs() -> list[str]:
    """Content folders DAZ Studio itself uses (Content Directory Manager), read from
    HKCU\\Software\\DAZ\\Studio4* values ContentDir0, ContentDir1... (Windows only)."""
    try:
        import winreg
    except ImportError:
        return []
    out: list[str] = []
    try:
        daz = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\DAZ")
    except OSError:
        return []
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(daz, i)
        except OSError:
            break
        i += 1
        if not sub.lower().startswith("studio"):
            continue
        try:
            key = winreg.OpenKey(daz, sub)
        except OSError:
            continue
        j = 0
        while True:
            try:
                name, val, _t = winreg.EnumValue(key, j)
            except OSError:
                break
            j += 1
            if re.match(r"^(ContentDir|PoserDir)\d+$", name, re.I) and isinstance(val, str) and val:
                out.append(os.path.normpath(val.replace("/", os.sep)))
    return out


def find_daz_content_dirs() -> list[str]:
    """DAZ Studio's own content folders first, then the usual default places."""
    seen, out = set(), []
    for p in registry_content_dirs() + DEFAULT_DAZ_DIRS:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen and os.path.isdir(p):
            seen.add(k)
            out.append(p)
    return out
