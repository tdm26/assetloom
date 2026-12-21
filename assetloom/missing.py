"""Which files a DAZ item needs, which of them are not in any content library, and which
product they belong to, so the user knows what to get.

A .duf (a material preset, a pose, a wearable...) is only a recipe: it points at geometry,
UV sets, morphs and textures under /data and /Runtime of a content library. When only an
add-on pack was installed, the base product's files are absent and DAZ Studio reports
"missing file". Nothing here changes any file; it only reads."""
from __future__ import annotations

import json
import os
import re
import time
from urllib.parse import unquote

from .dazfile import read_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS missing_files (
    asset_id TEXT PRIMARY KEY,
    n INTEGER NOT NULL,           -- how many needed files are absent (0 = complete)
    refs INTEGER NOT NULL,        -- how many files the item needs
    needs TEXT NOT NULL,          -- JSON: see needs()
    mtime REAL NOT NULL,          -- the item's file time when it was checked
    checked REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_missing_n ON missing_files(n);
"""

CHECKABLE = (".duf", ".dsf")
_EXT = (r"dsf|duf|dsa|dse|dsb|jpe?g|png|tiff?|bmp|tga|exr|hdr|dds|webp|obj|fbx|bvh|abc|"
        r"pz2|cr2|pp2|hr2|fc2|mc6|pmd|rsr")
# any quoted "/path/to/file.ext" or "/path/file.ext#part", wherever it stands in the file
_REF = re.compile(r'"(/[^"#?\r\n\\]{2,400}?\.(?:%s))(?:[#?][^"\r\n]*)?"' % _EXT, re.I)
_SELF = re.compile(r'"asset_info"\s*:\s*\{\s*"id"\s*:\s*"([^"#]+)')


def references(path: str) -> list[str]:
    """Files this DAZ file points at, as paths inside a content library
    ('data/AF/Club Wear/.../default.dsf'), each once, in order of first use."""
    text, _ = read_text(path)
    own = _SELF.search(text)
    own = unquote(own.group(1)).strip("/").lower() if own else ""
    seen, out = set(), []
    for m in _REF.finditer(text):
        rel = unquote(m.group(1)).strip("/")
        key = rel.lower()
        if key == own or key in seen:
            continue
        seen.add(key)
        out.append(rel)
    return out


class Resolver:
    """Answers 'is this file in any content library?' for many items, without asking the
    drive twice about the same file or folder. Upper and lower case do not matter."""

    def __init__(self, roots):
        self.roots = [r for r in dict.fromkeys(roots) if r and os.path.isdir(r)]
        self._hit: dict[str, bool] = {}
        self._dirs: dict[str, dict[str, str] | None] = {}

    def _listing(self, d: str):
        got = self._dirs.get(d)
        if got is None and d not in self._dirs:
            try:
                got = {n.lower(): n for n in os.listdir(d)}
            except OSError:
                got = None
            self._dirs[d] = got
        return got

    def _in_root(self, root: str, rel: str) -> bool:
        if os.path.exists(os.path.join(root, rel)):
            return True
        if os.path.normcase("A") == "a":       # Windows already ignored case
            return False
        cur = root
        for part in rel.split("/"):
            names = self._listing(cur)
            real = names.get(part.lower()) if names else None
            if real is None:
                return False
            cur = os.path.join(cur, real)
        return True

    def exists(self, rel: str) -> bool:
        key = rel.lower()
        hit = self._hit.get(key)
        if hit is None:
            hit = self._hit[key] = any(self._in_root(r, rel) for r in self.roots)
            if len(self._hit) > 400000:
                self._hit.clear()
        return hit


def needs(missing: list[str]) -> list[dict]:
    """Group missing files by the product they belong to. DAZ keeps a product's own files
    under data/<vendor>/<product>/... and Runtime/Textures/<vendor>/<product>/..."""
    groups: dict[tuple, dict] = {}
    for rel in missing:
        parts = rel.split("/")
        low = [p.lower() for p in parts]
        vendor = product = ""
        kind = "file"
        if low[0] == "data" and len(parts) >= 4:
            vendor, product, kind = parts[1], parts[2], "product files"
            if low[1] == "daz 3d" and low[2].startswith("genesis") and len(parts) >= 5:
                # DAZ's own products sit one folder deeper, under the figure they are for:
                # data/DAZ 3D/Genesis 8/Victoria 8_1 Eyebrows/...; the figure itself is
                # data/DAZ 3D/Genesis 8/Female/...
                sub = parts[3]
                product = "%s %s" % (parts[2], sub) if sub.lower().split(" ")[0] in ("female", "male") else sub
                product = re.sub(r"(?<=\d)_(?=\d)", ".", product)
        elif low[:2] == ["runtime", "textures"] and len(parts) >= 4:
            vendor, kind = parts[2], "textures"
            product = parts[3] if len(parts) >= 5 else ""
        key = (vendor.lower(), product.lower(), kind)
        g = groups.setdefault(key, {"vendor": vendor, "product": product, "kind": kind, "files": []})
        g["files"].append(rel)
    return sorted(groups.values(), key=lambda g: (-len(g["files"]), g["product"].lower()))


def check_file(path: str, resolver: Resolver, parked=None) -> dict:
    """{'refs': files needed, 'missing': [paths not found], 'needs': grouped by product}.
    ``parked`` (morphpacks.Parked): files in a parked morph pack are noted, not missing."""
    refs = references(path)
    absent = [r for r in refs if not resolver.exists(r)]
    held: dict[str, dict] = {}
    if parked:
        rest = []
        for r in absent:
            pk = parked.find(r)
            if pk is None:
                rest.append(r)
            else:
                held.setdefault(pk.key, {"vendor": pk.vendor, "product": pk.product, "kind": PARKED,
                                         "rel": pk.rel, "library": pk.library, "files": []})["files"].append(r)
        absent = rest
    # /resources/... names a file that comes with DAZ Studio itself, not with a product: even a
    # vendor's own presets name such files. Not finding one in the content libraries says
    # nothing about the item, so it is noted but not counted as missing.
    studio = [r for r in absent if is_studio_file(r)]
    missing = [r for r in absent if not is_studio_file(r)]
    groups = needs(missing) + list(held.values())
    if studio:
        groups.append({"vendor": "", "product": "", "kind": STUDIO, "files": studio})
    if any(g["kind"] == "file" for g in groups):
        # A file outside the product folders (/resources/x.jpg) does not say which product it is
        # from. The item's other files do: most of them belong to its own product.
        own = [g for g in needs(refs) if g["kind"] != "file" and g["product"]]
        own.sort(key=lambda g: (g["kind"] != "product files", -len(g["files"])))
        for g in groups:
            if g["kind"] == "file" and own:
                g["guess"] = {"vendor": own[0]["vendor"], "product": own[0]["product"]}
    return {"refs": len(refs), "missing": missing, "needs": groups}


STUDIO = "comes with DAZ Studio"
PARKED = "parked morph pack"


def is_studio_file(rel: str) -> bool:
    return rel.lower().startswith("resources/")


def real_groups(groups) -> list:
    """The groups that count as missing (not the files that come with DAZ Studio itself)."""
    return [g for g in groups if g.get("kind") not in (STUDIO, PARKED)
            and not (g.get("kind") == "file" and all(is_studio_file(f) for f in g["files"]))]


def studio_files(groups) -> list:
    return [f for g in groups if g not in real_groups(groups) and g.get("kind") != PARKED
            for f in g["files"]]


def parked_groups(groups) -> list:
    return [g for g in groups if g.get("kind") == PARKED]


def lookup(group: dict):
    """(product, vendor, sure) to search for, or None when nothing tells which product it is."""
    if group.get("kind") in (STUDIO, PARKED):
        return None
    if group.get("kind") != "file" and group.get("product"):
        return group["product"], group.get("vendor", ""), True
    g = group.get("guess")
    if g and g.get("product"):
        return g["product"], g.get("vendor", ""), False
    return None


def describe(group: dict) -> str:
    """'Club Wear by AF (product files, 3 missing)'."""
    n = len(group["files"])
    if group.get("kind") == STUDIO:
        return "Comes with DAZ Studio, not checked (%d)" % n
    if group.get("kind") == PARKED:
        return "Parked morph pack: %s by %s (%d files)" % (group["product"], group["vendor"], n)
    if group.get("kind") == "file":
        look = lookup(group)
        return "Files outside any product folder (%d missing%s)" % (
            n, ", probably part of %s%s" % (look[0], " by " + look[1] if look[1] else "") if look else "")
    name = group["product"] or "(unknown product)"
    if group["vendor"]:
        name += " by " + group["vendor"]
    return "%s (%s, %d missing)" % (name, group["kind"], n)


# ---------------------------------------------------------------- stored results
def ensure_table(index) -> None:
    index.conn.executescript(SCHEMA)


def store(index, results) -> None:
    """``results``: (asset_id, check_file() result, file mtime)."""
    ensure_table(index)
    now = time.time()
    with index.conn:
        index.conn.executemany(
            "INSERT OR REPLACE INTO missing_files VALUES (?,?,?,?,?,?)",
            [(a, len(r["missing"]), r["refs"], json.dumps(r["needs"]), m, now) for a, r, m in results])


def stored(index, asset_id: str):
    """The saved result for one item: {'n', 'refs', 'needs', 'mtime'} or None."""
    ensure_table(index)
    r = index.conn.execute("SELECT n, refs, needs, mtime FROM missing_files WHERE asset_id=?",
                           (asset_id,)).fetchone()
    if not r:
        return None
    return {"n": r[0], "refs": r[1], "needs": json.loads(r[2] or "[]"), "mtime": r[3]}


def missing_ids(index) -> set:
    ensure_table(index)
    return {r[0] for r in index.conn.execute("SELECT asset_id FROM missing_files WHERE n > 0")}


def counts(index) -> tuple[int, int]:
    """(items checked, items with missing files)."""
    ensure_table(index)
    r = index.conn.execute("SELECT COUNT(*), COALESCE(SUM(n > 0), 0) FROM missing_files").fetchone()
    return r[0], r[1]


def unchecked(index, ids=None) -> list[tuple[str, str]]:
    """(id, path) of DAZ items not checked yet, or changed since. ``ids`` limits it."""
    ensure_table(index)
    sql = ("SELECT a.id, a.primary_path FROM assets a LEFT JOIN missing_files m ON m.asset_id = a.id "
           "WHERE a.type = 'daz' AND (m.asset_id IS NULL OR m.mtime < a.mtime - 1) "
           "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL)")
    rows = index.conn.execute(sql).fetchall()
    want = set(ids) if ids is not None else None
    return [(r[0], r[1]) for r in rows
            if (want is None or r[0] in want) and r[1].lower().endswith(CHECKABLE)]


def wanted_products(index, limit: int = 200) -> list[tuple[str, str, int]]:
    """What to get, most needed first: (product, vendor, how many items need it)."""
    ensure_table(index)
    tally: dict[tuple, int] = {}
    names: dict[tuple, tuple] = {}
    for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0"):
        seen = set()
        for g in json.loads(js or "[]"):
            look = lookup(g)
            if not look:
                continue
            key = (look[0].lower(), look[1].lower())
            if key in seen:
                continue
            seen.add(key)
            tally[key] = tally.get(key, 0) + 1
            names[key] = (look[0], look[1])
    top = sorted(tally.items(), key=lambda kv: -kv[1])[:limit]
    return [(names[k][0], names[k][1], n) for k, n in top]


# ---- where to look for a missing product -------------------------------------------------

# Legitimate stores and the official product index only. People add their own in Settings.
DEFAULT_STORES = (
    ("DAZ 3D store", "daz3d.com"), ("DAZ product index (readme)", "docs.daz3d.com"),
    ("Renderosity", "renderosity.com"), ("RenderHub", "renderhub.com"),
    ("CGTrader", "cgtrader.com"), ("ShareCG", "sharecg.com"), ("Gumroad", "gumroad.com"),
    ("DeviantArt", "deviantart.com"), ("ArtStation", "artstation.com"),
)
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


def clean_store(name: str, where: str):
    """A (name, where) pair as it is kept in the settings, or None when it can't be used.
    `where` is a site such as "renderosity.com", or a search address holding {query}."""
    name, where = (name or "").strip(), (where or "").strip()
    if not where:
        return None
    low = where.lower()
    if low.startswith(("http://", "https://")):
        if "{query}" not in where:
            host = low.split("//", 1)[1].split("/", 1)[0]
            host = host[4:] if host.startswith("www.") else host
            if not _DOMAIN.match(host):
                return None
            where = host
    else:
        low = low[4:] if low.startswith("www.") else low
        low = low.split("/", 1)[0]
        if not _DOMAIN.match(low):
            return None
        where = low
    return (name or store_domain(where) or where, where)


def store_domain(where: str) -> str:
    if "//" in where:
        host = where.split("//", 1)[1].split("/", 1)[0].lower()
        return host[4:] if host.startswith("www.") else host
    return where.lower()


def stores(settings: dict | None) -> list[tuple[str, str]]:
    """The stores to offer: the person's own list when they changed it, else the defaults."""
    own = (settings or {}).get("store_sites")
    if isinstance(own, list):
        out = []
        for e in own:
            if isinstance(e, dict):
                c = clean_store(e.get("name", ""), e.get("url", ""))
                if c:
                    out.append(c)
        return out
    return list(DEFAULT_STORES)


def search_words(product: str, vendor: str = "") -> str:
    words = '"%s"' % product.strip() if product.strip() else ""
    if vendor.strip():
        words += " " + vendor.strip()
    return words.strip()


def search_url(where: str, product: str, vendor: str = "") -> str:
    """The address that looks for a product at one store."""
    from urllib.parse import quote_plus
    if "{query}" in where:
        return where.replace("{query}", quote_plus(("%s %s" % (product.strip(), vendor.strip())).strip()))
    return "https://duckduckgo.com/?q=" + quote_plus(search_words(product, vendor) + " site:" + where)


def search_all_url(store_list, product: str, vendor: str = "") -> str:
    """One web search across every store in the list."""
    from urllib.parse import quote_plus
    doms = []
    for _n, w in store_list:
        d = store_domain(w)
        if d and d not in doms:
            doms.append(d)
    q = (search_words(product, vendor) + " " + " OR ".join("site:" + d for d in doms)).strip()
    return "https://duckduckgo.com/?q=" + quote_plus(q)
