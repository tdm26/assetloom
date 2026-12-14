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
                for rel, ai in info["assets"].items():
                    table[rel] = dict(prod, **ai)
        self.by_root[root] = table
        return table


def daz_root_of(path: str, scan_root: str) -> str:
    """The DAZ library folder for a file: the parent of the first 'People',
    'Props', 'data', 'Runtime' ... folder in its path, else the scan root."""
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
            if hit.get("content_type"):
                a.meta["content_type"] = hit["content_type"]
            if hit.get("figure"):
                a.meta["figure"] = hit["figure"]
        if not a.meta.get("figure"):
            f = figure_from_text(os.path.relpath(a.primary, root))
            if f:
                a.meta["figure"] = f
    return products
