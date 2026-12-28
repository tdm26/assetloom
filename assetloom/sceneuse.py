"""What a saved DAZ scene is made of: every product it uses, which library items those are, and
which files are missing on this computer. Only reads."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import bases, missing


@dataclass
class Use:
    product: str
    vendor: str = ""
    known: bool = False                         # the name comes from the library, not from a folder
    files: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    items: list = field(default_factory=list)   # ids of library items the scene loaded
    parked: bool = False
    memory: dict = field(default_factory=dict)  # texmem.of_files, when it was asked for


def _plain(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2}


def _library_match(index, d: str, folder_name: str):
    """(product, store name, item ids) for a /data/ folder, or None when the library can't tell."""
    rows = index.conn.execute(
        "SELECT a.id, json_extract(a.meta, '$.product'), json_extract(a.meta, '$.author'), a.subtype "
        "FROM daz_load_keys k JOIN assets a ON a.id = k.asset_id WHERE k.key = ? "
        "AND a.id NOT IN (SELECT asset_id FROM asset_copies) LIMIT 400", ("d:" + d,)).fetchall()
    rows = [r for r in rows if r[1]]
    products: dict[str, list] = {}
    for r in rows:
        products.setdefault(r[1], []).append(r)
    if not products:
        return None
    # "Genesis 9 Eyelashes" comes with the figure: sharing its name says nothing about the product
    want = _words(folder_name) - {"genesis", "female", "male", "daz"}
    best = max(products, key=lambda p: (len(want & _words(p)), len(products[p]), -len(p)))
    # the same clothing file can be loaded by many bundles; the figure itself by every character.
    # With no word in common and several candidates it would be a guess, so the folder name stays.
    if len(products) > 1 and not want & _words(best):
        return None
    return best, products[best][0][2] or "", [r[0] for r in products[best]]


def _products_by_name(index) -> dict[str, str]:
    """'summeroutfitforgenesis9' -> 'Summer Outfit for Genesis 9'; '' when two products share it."""
    out: dict[str, str] = {}
    for (p,) in index.conn.execute("SELECT DISTINCT json_extract(meta, '$.product') FROM assets"):
        k = _plain(p)
        if len(k) >= 6:
            out[k] = p if out.get(k, p) == p else ""
    return out


def read_scene(index, path: str, resolver, parked=None) -> list[Use]:
    """The products used by one scene file (or any .duf), most files first."""
    bases.ensure_tables(index)
    refs = missing.references(path)
    uses: dict[str, Use] = {}
    names: dict[str, str] = {}       # folder product -> key in uses, so its textures join it

    def folder_of(rel):
        g = missing.needs([rel])[0]
        return g["vendor"], g["product"], g["kind"]

    # /data/ files first: they tell which product the textures of the same name belong to
    order = sorted(refs, key=lambda r: not r.lower().startswith("data/"))
    seen_dirs: dict[str, object] = {}
    by_name = _products_by_name(index)
    for rel in order:
        if missing.is_studio_file(rel):
            continue
        vendor, product, _kind = folder_of(rel)
        fkey = _plain(vendor) + "/" + _plain(product)
        key = names.get(fkey)
        d = bases.item_dir(rel)
        match = None
        if d:
            if d not in seen_dirs:
                seen_dirs[d] = _library_match(index, d, product)
            match = seen_dirs[d]
        if match:
            key = "p:" + match[0].lower()
        elif key is None:
            # a texture folder is often the product's name without the spaces
            named = by_name.get(_plain(product), "")
            if named:
                match = named, vendor, []
            key = "p:" + named.lower() if named else "f:" + fkey
        u = uses.get(key)
        if u is None:
            u = uses[key] = Use(match[0] if match else product or "Other files",
                                (match[1] or vendor) if match else vendor, bool(match))
        names.setdefault(fkey, key)
        if match:
            u.items += [i for i in match[2] if i not in u.items]
        u.files.append(rel)
        if not resolver.exists(rel):
            if parked is not None and parked and parked.find(rel) is not None:
                u.parked = True
            else:
                u.missing.append(rel)
    return sorted(uses.values(), key=lambda u: (not u.missing, u.product == "Other files", -len(u.files),
                                                u.product.lower()))


def merge(lists) -> list[Use]:
    """One list for several scenes."""
    out: dict[tuple, Use] = {}
    for uses in lists:
        for u in uses:
            k = (u.product.lower(), "" if u.known else u.vendor.lower())
            t = out.setdefault(k, Use(u.product, u.vendor, u.known))
            for a in ("files", "missing", "items"):
                have = set(getattr(t, a))
                getattr(t, a).extend(x for x in getattr(u, a) if x not in have)
            t.parked = t.parked or u.parked
    return sorted(out.values(), key=lambda u: (not u.missing, u.product == "Other files", -len(u.files),
                                               u.product.lower()))


def as_text(uses) -> str:
    """A list to paste into a render's credits."""
    lines = []
    for u in sorted(uses, key=lambda u: u.product.lower()):
        if u.product == "Other files":
            continue
        lines.append(u.product + (" by " + u.vendor if u.vendor else "")
                     + ("   (%d files missing)" % len(u.missing) if u.missing else ""))
    return "\n".join(lines)


def saved_scenes(index) -> list[tuple[str, str]]:
    """(name, path) of the scenes in the library, newest first."""
    return [(r[0], r[1]) for r in index.conn.execute(
        "SELECT name, primary_path FROM assets WHERE type='daz' AND subtype='Scene' "
        "AND id NOT IN (SELECT asset_id FROM asset_copies) "
        "AND id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) ORDER BY mtime DESC LIMIT 500")]
