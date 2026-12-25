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

import functools
import marshal
import os
import re
import zlib
import xml.etree.ElementTree as ET

from .classify import daz_category, is_expression, read_duf_info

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
    (r"\bg9[fm]?\b|(?<![a-z0-9])g9(?![a-z0-9])", "Genesis 9"),
    (r"(?<![a-z0-9])f?g8\.?1f?(?![a-z0-9])", "Genesis 8.1 Female"),
    (r"(?<![a-z0-9])(fg8|g8f|v8)(?![a-z0-9])", "Genesis 8 Female"),
    (r"(?<![a-z0-9])(mg8|g8m|m8)(?![a-z0-9])", "Genesis 8 Male"),
    (r"(?<![a-z0-9])g8(?![a-z0-9])", "Genesis 8"),
    (r"(?<![a-z0-9])(g3f|v7)(?![a-z0-9])", "Genesis 3 Female"),
    (r"(?<![a-z0-9])(g3m|m7)(?![a-z0-9])", "Genesis 3 Male"),
    (r"(?<![a-z0-9])g3(?![a-z0-9])", "Genesis 3"),
    (r"[\\/]dawn(\s*2)?[\\/]", "Dawn"),
    (r"victoria\s*4|\bv4\b", "Victoria 4"),
    (r"michael\s*4|\bm4\b", "Michael 4"),
]
_FIG_RE = [(re.compile(p, re.I), name) for p, name in FIGURE_PATTERNS]


# vendor folders glue the figure onto a name: "SledgeHammerG8", "LeonRE9G9", "ClaireG8F"
_GLUED = re.compile(r"(?<=[a-z0-9])G(9|8\.1|8|3|2)([FM])?(?![A-Za-z0-9])")


def _figure_rank(t: str, below: int = len(_FIG_RE) + 1) -> tuple[int, str | None]:
    """(how sure, figure): the place of the first pattern that fits, of those before ``below``."""
    for i, (rx, name) in enumerate(_FIG_RE[:below]):
        if rx.search(t):
            return i, name
    m = _GLUED.search(t) if below > len(_FIG_RE) else None
    if m:
        gen, sex = m.group(1), {"F": " Female", "M": " Male", None: ""}[m.group(2)]
        return len(_FIG_RE), "Genesis 9" if gen == "9" else "Genesis %s%s" % (gen, sex)
    return len(_FIG_RE) + 1, None


_folder_rank = functools.lru_cache(maxsize=65536)(_figure_rank)


def figure_from_text(text: str) -> str | None:
    """The figure a text or a path names. The folder is looked at once for all the files in it."""
    folder, slash, name = (text or "").replace("\\", "/").rpartition("/")
    if not slash:
        return _figure_rank(name)[1]
    rank, figure = _folder_rank(folder + "/")
    return _figure_rank(name, rank)[1] or figure


def figure_key(meta: dict) -> tuple[str, str]:
    """('8', 'f') for "Genesis 8.1 Female": what fits 8 fits 8.1. ('', '') when no figure is known."""
    m = re.match(r"genesis\s*(\d*)\S*\s*(f|m)?", str(meta.get("figure") or ""), re.I)
    return (m.group(1) or "1", (m.group(2) or "").lower()) if m else ("", "")


def same_figure(a: tuple, b: tuple) -> bool:
    return a[0] == b[0] and (a[1] == b[1] or not a[1] or not b[1])


_SHELF = re.compile(r"(?:^|[\\/])people[\\/](genesis\s*\d[^\\/]*)[\\/]", re.I)


def figure_of_shelf(rel_path: str, figure: str | None) -> str | None:
    """The figure of the folder in "People" that an item is in, when ``figure`` is another one:
    "Genesis 8 Female/Clothing/Urban Outfit for Genesis 9, 8.1 and 8/Boots" is for Genesis 8.
    None when they agree, or when the file's own name says ``figure``."""
    m = _SHELF.search(rel_path)
    shelf = figure_from_text(m.group(1)) if m else None
    if not shelf or not figure or same_figure(figure_key({"figure": shelf}), figure_key({"figure": figure})):
        return None
    return None if figure_from_text(os.path.basename(rel_path.replace("\\", "/"))) == figure else shelf


_FIGURE_BASE = re.compile(r"^(genesis(\s*\d(\.\d)?)?|victoria\s*\d|michael\s*\d|dawn(\s*\d)?|"
                          r"aiko\s*\d|stephanie\s*\d|the\s+girl\s*\d?|david\s*\d)$", re.I)


def is_figure_compat(value: str) -> bool:
    """'/Genesis 9/Base' and '/Genesis 8/Female' name a figure;
    '/Some Product for Genesis 9/Shirt' names one item of a product."""
    first = (value or "").strip().strip("/").split("/")[0].strip()
    return bool(_FIGURE_BASE.match(first))


def figure_from_compat(values: list[str]) -> str | None:
    """'/Genesis 9' or '/Genesis 8/Female' -> a figure name."""
    for v in values:
        if not is_figure_compat(v):
            continue
        f = figure_from_text(v.replace("/", " ").strip())
        if f:
            return f
    return None


# DSX ContentType -> AssetLoom category
CONTENT_TYPES = [
    ("follower/wardrobe", "Wardrobe"), ("follower/hair", "Hair"), ("follower/attachment", "Anatomy"),
    ("follower/accessory", "Accessory"), ("follower", "Wardrobe"),
    ("actor/character", "Character"), ("actor", "Figure"),
    ("preset/wearables", "Wardrobe"), ("preset/wearable", "Wardrobe"),
    ("preset/pose", "Pose"), ("preset/animation", "Animation"), ("preset/materials", "Material Preset"),
    ("preset/material", "Material Preset"), ("preset/shader", "Shader Preset"),
    ("preset/morph", "Morph"), ("preset/shape", "Shape Preset"), ("preset/character", "Character"),
    ("preset/light", "Light"), ("preset/camera", "Camera"), ("preset/render-settings", "Render Settings"),
    ("preset/environment", "Environment"), ("preset/layered-image", "Layered Image"),
    ("preset/dforce", "dForce"), ("preset/simulation-settings", "dForce"), ("preset/simulation", "dForce"),
    ("preset/visibility", "Visibility Preset"),
    ("preset/properties", "Properties Preset"), ("preset/deformer", "Morph"),
    ("preset/puppeteer", "Pose"), ("preset/script", "Script"), ("preset", "Preset"),
    ("prop/hair", "Hair"), ("prop", "Prop"), ("set", "Environment"), ("scene", "Scene"), ("camera", "Camera"),
    ("light", "Light"), ("modifier", "Morph"), ("script", "Script"), ("support", "Support"),
]
# render engines / flags that say nothing about what the item is
_CT_NOISE = {"mdl", "rsl", "fila", "nvidia iray", "hierarchical", "apply", "left", "right"}


def category_from_content_type(ct: str) -> tuple[str, str]:
    """'Follower/Wardrobe/Outerwear/Top' -> ('Wardrobe', 'Wardrobe/Outerwear')."""
    low = (ct or "").strip().lower().replace(" ", "-")
    for prefix, cat in CONTENT_TYPES:
        if low == prefix or low.startswith(prefix + "/"):
            rest = [x for x in (ct or "").strip()[len(prefix):].strip("/ ").split("/")
                    if x and x.lower() not in _CT_NOISE]
            if prefix in ("preset/wearables", "preset/wearable"):
                rest = ["Outfit"]
            detail = cat + ("/" + rest[0] if rest else "")
            return cat, detail
    return "", ""


def _really_a_preset(path: str) -> str:
    """Makers file their "!Info" labels as "Support", and by mistake some real materials and props too.
    A label has next to nothing in it."""
    try:
        if path.lower().endswith(".duf") and os.path.getsize(path) > 3000:
            return daz_category(path, read_duf_info(path).get("type"))
    except OSError:
        pass
    return "Support"


def smart_category(values: list[str]) -> str:
    """DAZ Smart Content categories of an asset ('/Default/Wardrobe/Shirts', ...):
    the deepest one, without the '/Default/' prefix."""
    best = ""
    for v in values:
        v = (v or "").strip().strip("/")
        if v.lower().startswith("default/"):
            v = v[8:]
        elif v.lower() == "default":
            continue
        if v.count("/") > best.count("/") or (not best and v):
            best = v
    return best


def gender_of(figure: str | None, path: str = "") -> str:
    t = ((figure or "") + " " + path).lower()
    if "female" in t or "g8f" in t or "g8.1f" in t or "g3f" in t or "victoria" in t:
        return "Female"
    if re.search(r"(?<!fe)male\b", t) or "g8m" in t or "g3m" in t or "michael" in t:
        return "Male"
    return ""


def _val(el, tag):
    x = el.find(".//" + tag) if el is not None else None
    return (x.get("VALUE") or "").strip() if x is not None else ""


_STORES = {"daz_3d": "DAZ 3D", "daz 3d": "DAZ 3D", "local user": "Local user", "renderhub": "RenderHub",
           "renderosity": "Renderosity", "renderotica": "Renderotica"}


def _store_name(store: str) -> str:
    """'https://www.renderhub.com/...' -> 'RenderHub', 'DAZ_3D' -> 'DAZ 3D'."""
    s = (store or "").strip()
    m = re.match(r"(?i)^(?:https?://)?(?:www\.)?([a-z0-9\-]+)\.[a-z]{2,}(?:[/:]|$)", s)
    if m:
        s = m.group(1)
        return _STORES.get(s.lower(), s[:1].upper() + s[1:])
    return _STORES.get(s.lower(), s)


def _product_image(path: str) -> str:
    """The picture next to a product file."""
    for ext in (".jpg", ".png", ".jpeg"):
        img = os.path.splitext(path)[0] + ext
        if os.path.isfile(img):
            return img
    return ""


class DsxCache:
    """What parse_dsx read, kept between scans: thousands of product files (hundreds of MB in a
    big library) that hardly ever change. A file with another size or date is read again."""
    VERSION = 1          # raise it when parse_dsx returns something else

    def __init__(self, path: str):
        self.path, self.old, self.now, self.read = path, {}, {}, 0
        try:
            with open(path, "rb") as fh:
                version, old = marshal.loads(zlib.decompress(fh.read()))
            if version == self.VERSION:
                self.old = old
        except Exception:                # missing, damaged or from another Python: read them all
            pass

    def parse(self, path: str) -> dict | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        hit = self.old.get(path)
        if hit and hit[:2] == (st.st_size, st.st_mtime):
            info = hit[2]
            info.pop("image", None)
            img = _product_image(path)          # it can come or go without the file changing
            if img:
                info["image"] = img
        else:
            info = parse_dsx(path)
            if info is None:                    # damaged, or in use just now: try again next time
                return None
            self.read += 1
        self.now[path] = (st.st_size, st.st_mtime, info)
        return info

    def save(self, root: str) -> None:
        """Keep it, with what is known about libraries other than ``root``."""
        inside = os.path.normcase(os.path.abspath(root)).rstrip("\\/") + os.sep
        keep = {p: v for p, v in self.old.items() if not os.path.normcase(p).startswith(inside)}
        if not self.read and len(keep) + len(self.now) == len(self.old):
            return
        keep.update(self.now)
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(zlib.compress(marshal.dumps((self.VERSION, keep)), 1))
        os.replace(tmp, self.path)
        self.old, self.now, self.read = keep, {}, 0


def parse_dsx(path: str) -> dict | None:
    """Read one Runtime/Support product file. Real files look like
    <ContentDBInstall><Products><Product VALUE="name"><StoreID/><ProductToken/><Artists/>
    <Assets><Asset VALUE="People/..."><ContentType/><Categories/><Compatibilities/>...;
    the product name is also in the file name: <STORE>_<SKU>_<Name>.dsx."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    base = os.path.basename(path)
    m = re.match(r"^(.+?)_(\d[\d\-]*)_(.+)\.dsx$", base, re.I)
    prod = root.find(".//Product")
    name = (prod.get("VALUE") or "").strip() if prod is not None else ""
    name = name or _val(root, "ProductName") or (m.group(3).replace("_", " ") if m else base[:-4])
    store = _val(root, "StoreID") or ((m.group(1).replace("_", " ")) if m else "")
    info = {
        "product": name,
        "sku": _val(root, "ProductToken") or (m.group(2) if m else ""),
        "store": _store_name(store),
        "artists": [a.get("VALUE", "") for a in root.iter("Artist") if a.get("VALUE")],
        "assets": {},
    }
    img = _product_image(path)
    if img:
        info["image"] = img
    for a in root.iter("Asset"):
        rel = (a.get("VALUE") or "").replace("\\", "/").lstrip("/").lower()
        if not rel:
            continue
        compat = [c.get("VALUE", "") for c in a.iter("Compatibility")]
        ai = {"content_type": _val(a, "ContentType"), "figure": figure_from_compat(compat)}
        smart = smart_category([c.get("VALUE", "") for c in a.iter("Category")])
        if smart:
            ai["smart"] = smart
        # presets made for one item ("/Product/Item"), and the item they are made for
        fits = [c for c in compat if c and not is_figure_compat(c)]
        if fits:
            ai["fits_item"] = fits[0]
        cb = a.find(".//CompatibilityBase")
        if cb is not None and cb.get("VALUE"):
            ai["item_id"] = cb.get("VALUE")
        tags = [t.get("VALUE", "").strip() for t in a.iter("Tag") if (t.get("VALUE") or "").strip()]
        if tags:
            ai["dsx_tags"] = tags[:12]
        info["assets"][rel] = ai
    return info


class ProductIndex:
    """All .dsx products of the DAZ libraries seen in one scan."""

    def __init__(self, cache: DsxCache | None = None):
        self.parse = cache.parse if cache else parse_dsx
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
                info = self.parse(os.path.join(sup, n))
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


_IS_LIBRARY: dict[str, bool] = {}


def daz_root_of(path: str, scan_root: str) -> str:
    """The DAZ library folder for a file: the parent of the first 'People',
    'Props', 'data', 'Runtime' ... folder in its path, else the scan root.
    Daz Connect products (data/cloud/1_<sku>/) are their own root."""
    cp = connect_product(path)
    if cp:
        return cp[0]
    # the scanned folder is itself a DAZ library: everything in it belongs to that library,
    # also "Vehicles/Maker/Yacht/Props/x.duf" (which used to look like a library of its own)
    lib = _IS_LIBRARY.get(scan_root)
    if lib is None:
        lib = _IS_LIBRARY[scan_root] = os.path.isdir(os.path.join(scan_root, "Runtime")) or \
            os.path.isdir(os.path.join(scan_root, "runtime"))
    if lib:
        return scan_root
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
    roots: dict[str, tuple] = {}             # folder -> (its library, what the product files there say)
    for a in assets:
        if a.type != "daz":
            continue
        got = roots.get(a.dir)
        if got is None:
            root = daz_root_of(a.primary, scan_root)
            got = roots[a.dir] = root, products.load_root(root)
        root, table = got
        rel_path = a.primary[len(root):].lstrip("\\/") if a.primary.startswith(root) else os.path.relpath(a.primary, root)
        hit = table.get(rel_path.replace("\\", "/").lower())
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
                if cat == "Support":
                    cat, detail = _really_a_preset(a.primary), ""
                if cat:
                    a.subtype = cat
                    a.meta["category"] = detail
            if hit.get("figure"):
                a.meta["figure"] = hit["figure"]
            for k in ("smart", "fits_item", "item_id", "dsx_tags"):
                if hit.get(k):
                    a.meta[k] = hit[k]
        cp = connect_product(a.primary)
        if cp and not a.meta.get("product"):
            a.meta["sku"] = cp[1]
            a.meta["store"] = "DAZ 3D (Connect)"
            a.meta["product"] = "Daz Connect product %s" % cp[1]
        if not a.meta.get("figure"):
            f = figure_from_text(rel_path)
            if f:
                a.meta["figure"] = f
        if a.subtype == "Wardrobe" and re.search(r"[\\/]hair[\\/]", rel_path, re.I):
            a.subtype = "Hair"
        if a.subtype == "Pose" and is_expression(rel_path):
            a.subtype = "Expression"
        if a.type == "daz" and a.subtype not in ("Pose", "Expression", "Animation"):     # a pose for two is in one folder
            f = figure_of_shelf(rel_path, a.meta.get("figure"))
            if f:
                a.meta["figure"] = f
        g = gender_of(a.meta.get("figure"), rel_path)
        if g:
            a.meta["gender"] = g
    return products


# Folder names that are parts of a product, not products or vendors themselves
_PART_WORDS = {
    "materials", "material", "mats", "mat", "poses", "pose", "textures", "shapes", "shape", "morphs",
    "presets", "preset", "utilities", "utility", "clothes", "clothing", "character", "characters",
    "hair", "props", "prop", "fits", "fit", "options", "iray", "3delight", "shaders", "wearables",
    "outfit", "outfits", "accessories", "expressions", "hd", "base", "lie", "l.i.e", "makeup", "eyes",
    "skin", "anatomy", "hierarchical", "dforce", "simulation", "colors", "colours", "styles", "style",
    "scripts", "lights", "cameras", "scene", "scenes", "subsets", "parts", "full", "partial", "body",
    "head", "face", "nails", "lashes", "brows", "eyebrows", "tattoos", "wet", "dry", "left", "right",
    "mirror", "mirrored", "female", "male", "extras", "extra", "bonus", "resources", "docs", "tools",
    "adjustments", "adjust", "hide", "show", "visibility", "movement", "animations", "aniblocks",
}
_TOP_CATEGORY = {"clothing", "hair", "poses", "characters", "anatomy", "accessories", "materials",
                 "shapes", "expressions", "wardrobe", "props", "footwear", "shoes", "animations"}


# "Iron Straddle/G8F", "Convert It/Genesis 8.1": which figure, not which product
_FIGURE_NAME = re.compile(r"(?i)(genesis\s*\d(\.\d)?|g\d(\.\d)?)(\s*(female|male|f|m))?")
_ORGANIZER = re.compile(r"(?i)[\s_\-]folders?$")


@functools.lru_cache(maxsize=65536)
def _is_part_name(name: str) -> bool:
    n = name.strip(" !_-.@#").lower()
    return n in _PART_WORDS or bool(_FIGURE_NAME.fullmatch(n)) or n.isdigit() or len(n) <= 1 or bool(re.fullmatch(r"(\d+|0?\d+\s*-.*)", n)) \
        or bool(re.fullmatch(r"(iray|3dl|3delight|mats?|poses?)\b.*", n)) \
        or bool(re.match(r"(0\d+|\d+\s*[-.)])\s*\S", n))      # "01 Eyes", "1-Iris Maps", "06. Top Coat"


_SORT_WORDS = ("items", "used", "favorite", "favourite", "misc", "sorted", "stuff", "makeup", "make")


@functools.lru_cache(maxsize=65536)
def _is_sorting_name(name: str) -> bool:
    """A folder someone made to sort products ("Make-up-Materials", "Top-Used-ItemsG9",
    "Shoes_Folder"), not a vendor and not a product."""
    if _ORGANIZER.search(name):
        return True
    for tok in re.split(r"[^a-z]+", name.lower()):
        if tok and (tok in _PART_WORDS or tok in _TOP_CATEGORY or tok.startswith(_SORT_WORDS)):
            return True
    return False


def _guess_product(root: str, parts: list[str], direct: set, children: dict) -> tuple[str, str, str] | None:
    """(product, its folder, vendor or "") for the items of one folder, from the folder names."""
    start = 1
    # (unpacked one folder too deep, "People" is in another folder: "Props/People/Genesis 9/...")
    at = next((j for j, x in enumerate(parts[:3]) if x.lower() == "people"), None)
    if at is not None and len(parts) > at + 1 and figure_from_text("/" + parts[at + 1] + "/") \
            and re.match(r"(?i)\s*(genesis|victoria|michael|dawn|aiko)", parts[at + 1]):
        start = at + (3 if len(parts) > at + 2 and parts[at + 2].lower() in _TOP_CATEGORY else 2)
    cand = parts[start:]
    if not cand:
        return None
    def key_at(i):
        return root + "".join("/" + x.lower() for x in parts[:i + 1])

    def holds_products(i):
        # no items of its own, and mostly named subfolders rather than "Materials", "Poses"
        k = key_at(i)
        kids = children.get(k, ())
        named = [x for x in kids if not _is_part_name(x)]
        return k not in direct and bool(named) and len(named) * 2 >= len(kids)

    # walk down through folders that only hold other products: a vendor folder, and above
    # it at most one sorting folder ("Make-up-Materials/ChangelingChick/CC Rozalina")
    i, vendor = start, ""
    if i < len(parts) - 1 and holds_products(i):
        first = parts[i]
        vendor, i = first, i + 1
        if _is_sorting_name(first) and i < len(parts) - 1 and holds_products(i):
            vendor, i = parts[i], i + 1
        elif _is_sorting_name(first):
            vendor = ""
    name, depth = parts[i], i + 1
    # your own sorting folders ("Shoes_Folder/Heels_Folder/Ruby High Heels") are not products
    while _ORGANIZER.search(name) and depth < len(parts) and \
            root + "".join("/" + x.lower() for x in parts[:depth]) not in direct:
        name, depth = parts[depth], depth + 1
    if _is_part_name(name):
        # "Vendor/Materials/..." : the folder above is the product after all;
        # "01 FullBody/Cool Set/..." : the first properly named folder below is
        if vendor and not _is_sorting_name(vendor):
            name, depth, vendor = vendor, depth - 1, ""
        else:
            deeper = [j for j in range(depth, len(parts)) if not _is_part_name(parts[j])
                      and not _ORGANIZER.search(parts[j])]
            if not deeper:
                return None
            name, depth = parts[deeper[0]], deeper[0] + 1
    author = vendor.strip(" !_@#") if vendor and not _is_sorting_name(vendor) else ""
    return name.strip(" !_@#") or name, os.path.join(root, *parts[:depth]), author


def _is_shelf(parts: list[str]) -> bool:
    """"People/Genesis 9/Characters": a folder where many products put their items, so it says nothing about whose
    a file is."""
    return len(parts) < 2 or all(_is_part_name(p) or p.lower() in _TOP_CATEGORY for p in parts[1:])


def infer_folder_products(assets, scan_root: str) -> int:
    """Give content that was installed by hand (no product file) a product from its folders.

    ``People/Genesis 9/Clothing/Vendor/Cool Dress/Materials/Red.duf`` becomes product
    "Cool Dress" by "Vendor". Without this the Products view shows one card per
    subfolder ("Materials", "Poses"...). Marked with ``product_guess`` so the real
    product data always wins. Returns how many items were given a product."""
    daz = [a for a in assets if a.type == "daz"]
    todo = [a for a in daz if not a.meta.get("product")]
    if not todo:
        return 0
    direct: set[str] = set()                 # folders that hold items themselves
    children: dict[str, set[str]] = {}
    where: dict[str, tuple[str, list[str]]] = {}     # folder -> (library, folder names below it)
    for a in daz:                            # what follows depends on the folder only: once for each
        d = a.dir
        if d in where:
            continue
        root = daz_root_of(a.primary, scan_root)
        parts = [x for x in d[len(root):].replace("\\", "/").split("/") if x]
        where[d] = (root, parts)
        key = root
        for part in parts:
            children.setdefault(key, set()).add(part)
            key += "/" + part.lower()
        direct.add(key)
    # a file that sits in a real product's folder but isn't listed in its product file
    # (a copy, an extra preset someone saved) belongs to that product
    owner: dict[str, dict] = {}
    for a in daz:
        if a.meta.get("product") and not a.meta.get("product_guess") and not _is_shelf(where[a.dir][1]):
            owner.setdefault(os.path.normcase(a.dir), a.meta)
    guesses: dict[str, tuple[str, str, str] | None] = {}
    n = 0
    for a in todo:
        d = a.dir
        root, parts = where[d]
        if not parts:
            continue
        src = owner.get(os.path.normcase(d)) or (
            owner.get(os.path.normcase(os.path.dirname(d))) if _is_part_name(os.path.basename(d)) else None)
        if src:
            for k in ("product", "sku", "store", "artists", "product_image"):
                if src.get(k):
                    a.meta[k] = src[k]
            a.meta.setdefault("figure", src.get("figure") or "")
            if not a.meta["figure"]:
                del a.meta["figure"]
            n += 1
            continue
        if d not in guesses:
            guesses[d] = _guess_product(root, parts, direct, children)
        if guesses[d] is None:
            continue
        name, folder, vendor = guesses[d]
        a.meta["product"] = name
        a.meta["product_guess"] = True
        a.meta["product_dir"] = folder
        if vendor:
            a.meta.setdefault("author", vendor)
        n += 1
    return n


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
