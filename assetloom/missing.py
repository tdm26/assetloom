"""Which files a DAZ item needs, which of them are not in any content library, and which
product they belong to, so the user knows what to get.

A .duf (a material preset, a pose, a wearable...) is only a recipe: it points at geometry,
UV sets, morphs and textures under /data and /Runtime of a content library. When only an
add-on pack was installed, the base product's files are absent and DAZ Studio reports
"missing file". Nothing here changes any file; it only reads."""
from __future__ import annotations

import filecmp
import itertools
import json
import os
import re
import sqlite3
import time
from urllib.parse import unquote

from . import dazpages, naming
from .dazfile import read_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS missing_files (
    asset_id TEXT PRIMARY KEY,
    n INTEGER NOT NULL,           -- how many needed files are absent (0 = complete)
    refs INTEGER NOT NULL,        -- how many files the item needs
    needs TEXT NOT NULL,          -- JSON: see needs()
    mtime REAL NOT NULL,          -- the item's file time when it was checked
    checked REAL NOT NULL,
    seen REAL,                    -- the library's time for the item then (its picture can be newer)
    rev INTEGER                   -- RULES_REV of the check
);
DROP INDEX IF EXISTS ix_missing_n;
CREATE INDEX IF NOT EXISTS ix_missing_n_id ON missing_files(n, asset_id);
"""

# Raise it when the rules for what counts as missing change: flagged items are then checked again.
RULES_REV = 13
CHECKABLE = (".duf", ".dsf")
_EXT = (r"dsf|duf|dsa|dse|dsb|jpe?g|png|tiff?|bmp|tga|exr|hdr|dds|webp|obj|fbx|bvh|abc|"
        r"pz2|cr2|pp2|hr2|fc2|mc6|pmd|rsr")
# any quoted "/path/to/file.ext" or "/path/file.ext#part", wherever it stands in the file. The first group is set for
# notes that DAZ Studio never loads: the Poser file or .obj an item was once made from, and the icon of a slider
_REF = re.compile(r'(?:"(location|source_file|icon_large)"\s*:\s*)?"(/[^"#?\r\n\\]{2,400}?\.(?:%s))(?:[#?][^"\r\n]*)?"' % _EXT, re.I)
_ID = re.compile(r'"id"\s*:\s*"(/[^"#]+)')


def own_path(text: str) -> str:
    """The path a DAZ file gives as its own ("asset_info" > "id"), lower case. It is the name the
    file had when its maker saved it, so it often no longer exists: it is not a needed file.
    Some DAZ versions write other entries (contributor, revision) before it."""
    i = text.find('"asset_info"')
    m = _ID.search(text, i, i + 4000) if i >= 0 else None
    return unquote(m.group(1)).strip("/").lower() if m else ""


def references(path: str) -> list[str]:
    """Files this DAZ file points at, as paths inside a content library
    ('data/AF/Club Wear/.../default.dsf'), each once, in order of first use."""
    text, _ = read_text(path)
    own = own_path(text)
    seen, out = set(), []
    for m in _REF.finditer(text):
        if m.group(1):
            continue
        rel = unquote(m.group(2)).strip("/")
        key = rel.lower()
        if key == own or key in seen:
            continue
        seen.add(key)
        out.append(rel)
    return out


def loose_name(name: str) -> str:
    """A file or folder name without its spaces, hyphens and underscores. Between two digits something
    stays, or "1-1" would be "11"."""
    return re.sub(r"[\s_\-]+", "", re.sub(r"(?<=\d)[\s_\-]+(?=\d)", "~", name.lower()))


def _words(name: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)}


_FIGURE = re.compile(r"(?<![a-z])g(?:enesis ?)?\d(?:[._]\d)?(?:[fm](?![a-z]))?")


def _same_folder(old: str, new: str, maker: str, own: list[str], textures: bool) -> bool:
    """Is ``new`` the name that a maker later gave to the product folder ``old``? ``own``: the item's folders."""
    plain = [re.sub(r"[^a-z0-9]", "", n.lower()) for n in (old, new)]
    if not (old + new).isascii() and plain[0] == plain[1] and len(plain[0]) > 2:
        return True                          # "pk\u00e9sz" unpacked with a broken letter
    if textures:                             # "AC Tears" and "AC Upside Down Tears for G8F_G9"
        was, now = _words(old), _words(new)
        if was and was < now and any(was <= w and (w <= now or now <= w) for w in map(_words, own)):
            return True
    if loose_name(maker) not in map(loose_name, own):
        return False
    figures = [_FIGURE.findall(n.lower()) for n in (old, new)]
    if figures[0] and figures[0] != figures[1] and loose_name(new) not in map(loose_name, own):
        return False                         # the same piece for another figure is another mesh
    # "Pendant" and "Pendant1", "OPS Tie" and "OPS Tie Iray", "Skirt(G8F)" and "Skirt(G8.1F)"
    keys = [re.sub(r"(?<!\d)1$", "", re.sub(r"[^a-z0-9]", "", re.sub(r"(?<![a-z])iray(?![a-z])", "",
                                                                  _FIGURE.sub("", n.lower())))) for n in (old, new)]
    if len(keys[0]) < 3 or re.findall(r"\d+", keys[0]) != re.findall(r"\d+", keys[1]):
        return False
    return keys[0] == keys[1] or _misspelt(*(_FIGURE.sub("", n.lower()) for n in (old, new)))


def _misspelt(a: str, b: str) -> bool:
    """"dFroce Skirt" for "dForce Skirt": every word is the same but for swapped letters or a plural. No looser:
    "Shirt" and "Skirt", or "Bra U" and "Bra V", are one letter apart too."""
    was, now = (re.findall(r"[a-z]+", n) for n in (a, b))
    return len(was) == len(now) and all(x == y or x + "s" == y or y + "s" == x or (
        len(x) > 4 and x[0] == y[0] and sorted(x) == sorted(y)) for x, y in zip(was, now))


# file names that many products use
_COMMON = re.compile(r"(?i)base|colou?r|diffuse|diff|albedo|normal|norm|nrm|nml|bump|spec|specular|gloss|glossy|glossiness|"
                     r"rough|roughness|metal|metallic|metalness|height|displacement|disp|opacity|alpha|trans|transparency|"
                     r"cutout|mask|ao|ambient|occlusion|emission|emissive|refl|reflection|map|maps|texture|tex|mat|material|"
                     r"opengl|directx|dx|gl|mixed|default|custom|top|coat|weight|image|new|copy|final|left|right|front|back|"
                     r"arms|legs|face|head|body|torso|eyes|nails|mouth|bra|panty|shirt|skirt|dress|pants|shoes|hair|logo|"
                     r"tops|bottoms?|opac|rghnss|socks?|panties|briefs?|belts?|boots?|heels?|sole|straps?|sleeves?|collar|buttons?|"
                     r"stockings?|gloves?|hat|bag|jacket|jeans|shorts|corset|thong|choker|bikini|robe|skin|lips|lash|lashes|"
                     r"brows?|iris|sclera|pubic|tattoo|makeup|pattern|style|purple|yellow|orange|brown|"
                     r"white|black|red|blue|green|pink|grey|gray|gold|silver|fabric|leather|lace|cotton|wood|glass|"
                     r"k|jpg|png|tif|dsf|\d+")


_DEEPER = re.compile(r"(?i)^.+?/((?:runtime/textures|data)/.+)$")


class Resolver:
    """Answers 'is this file in any content library?' for many items, without asking the
    drive twice about the same file or folder. Upper and lower case do not matter."""

    def __init__(self, roots):
        self.roots = [r for r in dict.fromkeys(roots) if r and os.path.isdir(r)]
        self._hit: dict[str, bool] = {}
        self._dirs: dict[str, dict[str, str] | None] = {}
        self._nested = None
        self._items: dict[str, list[dict]] = {}
        self._trees: dict[str, dict[str, list[str]]] = {}
        self._makers: dict[tuple, dict] = {}
        self._loose_dirs: dict[str, dict[str, str]] = {}

    def misplaced(self, rel: str) -> str:
        """The file's full path when it is on the drive in the wrong place: in a data or Runtime
        folder further down in a library, where DAZ Studio does not look. Else ''."""
        if self._nested is None:
            self._nested = [n for r in self.roots for n in nested_roots(r)]
        for n in self._nested:
            if self._in_root(n, rel):
                return os.path.join(n, *rel.split("/"))
        return ""

    def locate(self, root: str, rel: str) -> str:
        """The file's full path below root as it is spelled there, or ''."""
        cur = root
        for part in rel.split("/"):
            names = self._listing(cur)
            real = names.get(part.lower()) if names else None
            if real is None:
                return ""
            cur = os.path.join(cur, real)
        return cur

    def around(self, rel: str, item: str) -> str:
        """The file's full path when it came with the item but one level off, else ''. Either the maker saved
        "R_Characters/Runtime/Textures/x.jpg" for what is in Runtime/Textures, or the product's own
        "Scenes/.../x.jpg" is in "<some folder>/Scenes/...", next to the item."""
        m = _DEEPER.search(rel)
        if m:
            for root in self.roots:
                got = self.locate(root, m.group(1))
                if got:
                    return got
        home = next((r for r in sorted(self.roots, key=len, reverse=True)
                     if os.path.normcase(item).startswith(os.path.normcase(r).rstrip("\\/") + os.sep)), "")
        d = os.path.dirname(item)
        while home and len(d) > len(home.rstrip("\\/")):
            got = self.locate(d, rel)
            if got:
                return got
            d = os.path.dirname(d)
        return self._in_main_folder(rel, item, home) if home else ""

    def _in_main_folder(self, rel: str, item: str, home: str) -> str:
        """The file by its name anywhere below the asset's main folder ("Hair/WF Lynna Hair"), at any depth. The small
        picture next to a preset is its preview, never a texture; two different files of that name tell nothing."""
        parts = os.path.dirname(item)[len(home.rstrip("\\/")):].replace("\\", "/").strip("/").split("/")
        makers = self._listing(os.path.join(home, "data")) or {}
        n = next((i for i, p in enumerate(parts) if p and p.lower() not in makers and not _SHELVES.match(p)
                  and not _ABOVE.match(p)), None)
        if n is None:
            return ""
        top = os.path.join(home, *parts[:n + 1])
        if top not in self._trees:
            tree: dict[str, list[str]] = {}
            for d, _dirs, names in itertools.islice(os.walk(top), 3000):
                low = {x.lower() for x in names}
                for x in names:
                    stem, ext = os.path.splitext(x.lower())
                    if ext in (".duf", ".dsa", ".dse") or stem.endswith((".tip", ".duf")) or ext in (".png", ".jpg") and any(
                            stem + e in low for e in (".duf", ".dsa", ".dse", ".dsf")):
                        continue
                    tree.setdefault(loose_name(x), []).append(os.path.join(d, x))
            self._trees[top] = tree
        got = self._trees[top].get(loose_name(rel.rsplit("/", 1)[-1])) or []
        if len(got) > 1:                         # ".../Dress/Color.jpg" and ".../Shoes/Color.jpg"
            folder = loose_name(rel.split("/")[-2]) if "/" in rel else ""
            got = [g for g in got if loose_name(os.path.basename(os.path.dirname(g))) == folder]
        try:
            return got[0] if len(got) == 1 and os.path.getsize(got[0]) else ""
        except OSError:
            return ""

    def similar(self, rel: str) -> str:
        """The file's full path when it is there under a name that differs only in spaces, hyphens and
        underscores ("004 T Lynna.jpg" for "004-T-Lynna.jpg"), else ''. DAZ Studio takes only the exact
        name, so such a file is still missing, but there is nothing to buy."""
        for root in self.roots:
            cur = root
            for part in rel.split("/"):
                names = self._listing(cur)
                real = names and (names.get(part.lower()) or self._loose(cur, names).get(loose_name(part)))
                if not real:
                    break
                cur = os.path.join(cur, real)
            else:
                return cur
        return ""

    def original(self, rel: str) -> str:
        """The full path of what "Plate01 (2)/UV Sets/..." is a copy of, else ''. DAZ Studio numbers the second plate in
        a scene like that, and a preset saved from it asks for a folder that no product has."""
        plain = re.sub(r" \(\d{1,2}\)(?=/|\.\w+$)", "", rel)
        return next(filter(None, (self.locate(r, plain) for r in self.roots)), "") \
            if plain != rel and rel.lower().startswith("data/") else ""

    def renamed(self, rel: str, item: str) -> str:
        """The file's full path when one folder on the way to it was renamed by its maker, who forgot the item: the
        item asks for "Artissane/ZERO-PendantComplete/UV Sets/...", and "Artissane/ZERO-PendantComplete1/UV Sets/..."
        is there. Every garment has such a "default.dsf", so the names must belong together (_same_folder), and
        only one folder may fit. Else ''."""
        parts = rel.split("/")
        top = [p.lower() for p in parts[:2]]
        first = 2 if top[0] == "data" else 3 if top == ["runtime", "textures"] else 0
        if not first or len(parts) < first + 2:
            return ""
        own = [p for p in re.split(r"[\\/]", os.path.dirname(item)) if p]
        fits: dict[str, str] = {}            # by folder name: a library can be known by two paths
        for root in self.roots:
            cur, i = root, 0
            while i < len(parts) - 1:
                real = (self._listing(cur) or {}).get(parts[i].lower())
                if real is None:
                    break
                cur, i = os.path.join(cur, real), i + 1
            if not first <= i < len(parts) - 1 or self.exists("/".join(parts[:i + 1])):
                continue
            for name in (self._listing(cur) or {}).values():
                if _same_folder(parts[i], name, parts[first - 1], own, first == i == 3):
                    got = self.locate(os.path.join(cur, name), "/".join(parts[i + 1:]))
                    if got:
                        fits.setdefault(name.lower(), got)
        return next(iter(fits.values())) if len(fits) == 1 else ""

    def by_maker(self, rel: str, item: str) -> str:
        """The file's full path when it is in another folder of the same maker ("data/fabiana/..."), else ''. Most is
        in data, People and Runtime, so these come first, and Props, Environments and the rest only after them. "normal.jpg" and "Pants01.jpg" are in many products, each time another picture. So
        such a file counts only in a folder of the item's own product. Any other needs a name that says enough
        ("strapon_9726.dsf") and must be there once, or be the same file each time."""
        parts = rel.split("/")
        top = [p.lower() for p in parts[:2]]
        depth = 2 if top[0] == "data" else 3 if top == ["runtime", "textures"] else 0
        name = parts[-1].lower()
        if not depth or len(parts) < depth + 2 or name == "default.dsf" or parts[depth - 1].lower() in (
                "daz 3d", "daz originals", "daz"):
            return ""
        return self._in_branch(parts, depth, item, False) or self._in_branch(parts, depth, item, True)

    def _in_branch(self, parts: list[str], depth: int, item: str, rest: bool) -> str:
        name = parts[-1].lower()
        maker = loose_name(parts[depth - 1]), rest
        if maker not in self._makers:
            self._makers[maker] = self._maker_files(*maker)
        asked = "/".join(parts[depth:-1]).lower() + "/"
        there = {}
        for below, p in (self._makers[maker].get(name) or {}).items():
            at = below.rpartition("/")[0] + "/"
            # "Shoes/dirt/heel.jpg" is not "Shoes/clean/heel.jpg", but it can be "Shoes/heel.jpg"
            if at.split("/")[0] != asked.split("/")[0] or at.startswith(asked) or asked.startswith(at):
                there[below] = p
        if not there or len(there) > 8:
            return ""
        own = {loose_name(p) for p in re.split(r"[\\/]", os.path.dirname(item)) if p}
        mine = {b: p for b, p in there.items() if "/" in b and loose_name(b.split("/")[0]) in own}
        if len(mine) == 1:
            (b, p), = mine.items()
            if not re.search(r"\d", name) or ("/" + b).split("/")[-2] == parts[-2].lower():
                return p
        said = [w for w in re.findall(r"[a-z]+", name.rpartition(".")[0]) if not _COMMON.fullmatch(w)]
        if len("".join(said)) < 5 and not re.search(r"[a-z].*\d{4}", name):
            return ""
        got = list(there.values())
        try:
            if len({os.path.getsize(p) for p in got}) == 1 and os.path.getsize(got[0]) and all(
                    filecmp.cmp(got[0], p, shallow=False) for p in got[1:]):
                return got[0]
        except OSError:
            pass
        return ""

    def _maker_folders(self, maker: str, rest: bool):
        for root in self.roots:
            tops = [] if rest else [self.locate(root, "data"), self.locate(root, "Runtime/Textures")]
            for low, shelf in (self._listing(root) or {}).items():
                if low in ("data", "runtime") or (low != "people") != rest or "." in low:
                    continue
                shelf = os.path.join(root, shelf)
                inner = [os.path.join(shelf, n) for n in (self._listing(shelf) or {}).values() if "." not in n]
                tops += [shelf, *inner]
                if not rest:                 # People/<figure>/<kind>/<maker>
                    tops += [os.path.join(d, n) for d in inner for n in (self._listing(d) or {}).values() if "." not in n]
            for top in filter(None, tops):
                name = self._loose(top, self._listing(top) or {}).get(maker)
                if name:
                    yield os.path.join(top, name)

    def _maker_files(self, maker: str, rest: bool) -> dict[str, dict[str, str]]:
        """{file name: {path below the maker's folder: full path}}, or {} for a maker with too much to look through.
        The small picture next to a preset is its preview, no texture."""
        out: dict[str, dict[str, str]] = {}
        n = 0
        for top in self._maker_folders(maker, rest):
            for d, _dirs, names in os.walk(top):
                below = "" if d == top else os.path.relpath(d, top).replace("\\", "/") + "/"
                n += len(names) + 1
                if n > 80000:
                    return {}
                low = {x.lower() for x in names}
                for x in names:
                    stem, ext = os.path.splitext(x.lower())
                    if ext in (".duf", ".dsa", ".dse") or stem.endswith((".tip", ".duf")) or ext in (".png", ".jpg") and any(
                            stem + e in low for e in (".duf", ".dsa", ".dse", ".dsf")):
                        continue
                    out.setdefault(x.lower(), {}).setdefault((below + x).lower(), os.path.join(d, x))
        return out

    def _loose(self, d: str, names: dict) -> dict:
        got = self._loose_dirs.get(d)
        if got is None:
            got = self._loose_dirs[d] = {loose_name(n): n for n in names.values()}
        return got

    def items_in(self, d: str) -> list[dict]:
        """The items that the .duf files of one folder load (bases.read_loader), read once."""
        if d not in self._items:
            from . import bases
            try:
                names = [n for n in os.listdir(d) if n.lower().endswith(".duf")][:60]
            except OSError:
                names = []
            self._items[d] = [i for n in names for i in bases.read_loader(os.path.join(d, n), big=False)]
        return self._items[d]

    def folder_exists(self, rel: str) -> bool:
        """Is the folder this file belongs in there at all?"""
        return self.exists(rel.rpartition("/")[0])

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


_NESTED: dict[str, tuple[float, list[str]]] = {}


def _subdirs(d: str) -> list[str]:
    try:
        return [e.name for e in os.scandir(d) if e.is_dir()]
    except OSError:
        return []


def nested_roots(root: str, keep: float = 300.0) -> list[str]:
    """Folders inside a content library, up to two levels down, that hold a data or Runtime folder
    of their own ("<library>/Content", "<library>/Props"): what is left when a product was
    unpacked into the wrong folder."""
    got = _NESTED.get(root)
    if got and time.time() - got[0] < keep:
        return got[1]
    out, level = [], [(root, _subdirs(root))]
    if not {n.lower() for n in level[0][1]} & {"data", "runtime"}:
        level = []                       # not a content library (DAZ Studio's program folder)
    for _depth in range(2):
        nxt = []
        for d, names in level:
            for n in names:
                if n.lower() in ("data", "runtime", "scripts"):
                    continue
                p = os.path.join(d, n)
                kids = _subdirs(p)
                if {k.lower() for k in kids} & {"data", "runtime"}:
                    out.append(p)
                nxt.append((p, kids))
        level = nxt
    _NESTED[root] = (time.time(), out)
    return out


# folders that sort a vendor's products and are no product themselves
_SHELF = re.compile(r"characters?|people|clothing|wardrobe|hair|props?|environments?|materials?|textures?|"
                    r"genesis ?\d?(\.1|_1)?[fm]?( ?(fe)?males?)?", re.I)


def _figure_addon(parts: list[str]):
    """(vendor, product) of a morph or UV set that a product puts in DAZ's own figure folder:
    data/DAZ 3D/Genesis 9/Base/Morphs/<vendor>/<product>/x.dsf. None when it is the figure's own."""
    low = [p.lower() for p in parts]
    for word in ("morphs", "uv sets"):
        if word not in low[3:]:
            continue
        i = low.index(word, 3)
        rest = parts[i + 1:-1]
        if len(rest) < 2:
            return None
        if rest[1].lower() == "base":    # DAZ's own, or a maker's whose product the folders do not name
            return None if rest[0].lower() == "daz 3d" else (rest[0], rest[0])
        if low[i + 1] == "daz 3d":       # "Genesis 3 Female Body Morphs" are products of their own
            if word == "morphs" and rest[1].lower() in ("body", "head"):
                figure = parts[2] + (" " + parts[3] if low[3] in ("female", "male") else "")
                return "DAZ 3D", "%s %s Morphs" % (figure, rest[1])
            return ("DAZ 3D", rest[1]) if word == "morphs" and rest[1].lower() not in ("base pose", "expressions", "facsexpressions") \
                else None
        return rest[0], rest[1]
    return None


def _is_figure(g: dict) -> bool:
    """DAZ's own figure (Genesis 9, its mouth, its eyelashes...): every character uses it."""
    return g["vendor"].lower() == "daz 3d" and bool(re.match(r"genesis\b", g["product"], re.I))


_LIGHTER = re.compile(r"(?i)^runtime/textures/assetloom/lighter/[^/]+/(?=[^/]+/)")


def needs(missing: list[str]) -> list[dict]:
    """Group missing files by the product they belong to. DAZ keeps a product's own files
    under data/<vendor>/<product>/... and Runtime/Textures/<vendor>/<product>/..."""
    groups: dict[tuple, dict] = {}
    for rel in missing:
        parts = _LIGHTER.sub("Runtime/Textures/", rel).split("/")        # a smaller copy belongs to the same product
        low = [p.lower() for p in parts]
        # "R_Characters/Runtime/Textures/...": the maker's folder was one level too high
        at = next((i for i in range(1, min(4, len(low) - 1))
                   if low[i:i + 2] == ["runtime", "textures"]), 0) if low[0] not in ("data", "runtime") else 0
        parts, low = parts[at:], low[at:]
        vendor = product = ""
        kind = "file"
        if low[0] == "data" and len(parts) >= 4:
            vendor, product, kind = parts[1], parts[2], "product files"
            if low[1] == "daz 3d" and low[2].startswith("genesis") and len(parts) >= 5:
                # DAZ's own products sit one folder deeper, under the figure they are for:
                # data/DAZ 3D/Genesis 8/Victoria 8_1 Eyebrows/...; the figure itself is
                # data/DAZ 3D/Genesis 8/Female/...
                sub = parts[3]
                product = "%s %s" % (parts[2], sub) if sub.lower().split(" ")[0] in ("female", "male") else \
                    parts[2] if sub.lower() == "base" else sub
                product = re.sub(r"(?<=\d)_(?=\d)", ".", product)
                vendor, product = _figure_addon(parts) or (vendor, product)
        elif low[:2] == ["runtime", "textures"] and len(parts) >= 4:
            vendor, kind = parts[2], "textures"
            folders = parts[3:-1]
            while len(folders) > 1 and _SHELF.fullmatch(folders[0]):
                folders = folders[1:]
            product = folders[0] if folders else ""
            if low[2] == "wolfie":           # Wolfie/<hair's maker>/<hair>/T-Lynna: "Touchable Lynna"
                product = next(("Touchable " + p[2:] for p in reversed(parts[3:-1]) if re.match(r"t-\w", p, re.I)), product)
        key = (vendor.lower(), product.lower(), kind)
        g = groups.setdefault(key, {"vendor": vendor, "product": product, "kind": kind, "files": []})
        g["files"].append(rel)
    return sorted(groups.values(), key=lambda g: (-len(g["files"]), g["product"].lower()))


_UV = re.compile(r"(?i)^data/([^/]+)/.*/uv sets/(.+)$")
_SHELVES = re.compile(r"(?i)^(people|props|clothing|wardrobe|hair|accessories|characters|anatomy|poses|footwear|"
                      r"environments?|genesis.*)$")
# folders above an asset's main folder
_ABOVE = re.compile(r"(?i)^(clothes|character|scenes?|materials?|runtime|libraries|architecture|vehicles|animals|"
                    r"daz originals|scene builder|(light|shader|camera|render) presets|.*[ _]folder)$")


def _surfaces(path: str) -> set[str]:
    """The surfaces a material preset is for."""
    from . import dazfile
    data = dazfile.load_json(path)
    scene = data.get("scene") if isinstance(data, dict) else None
    return {g for m in (scene or {}).get("materials") or [] for g in m.get("groups") or []}


def renamed_uv(path: str, rel: str, resolver: Resolver) -> bool:
    """True when a preset names a UV set by a folder its maker renamed later, and the item next to the
    preset has that UV set under its new folder. "Hx Shorts 3 G8/Materials/01.duf" asks for
    data/Humanxtextures/Hx Stretch Pants/.../default.dsf; the shorts bring it as data/Humanxtextures/
    Hx Shorts 3 G8/.../default.dsf. No product holds the old one, so there is nothing to get.
    The item has to be there, by the same maker, with the surfaces the preset is for."""
    m = _UV.match(rel)
    if not m:
        return False
    vendor, tail, want = m.group(1).lower(), m.group(2), None
    d = os.path.dirname(path)
    for _hop in range(5):
        if not d or _SHELVES.match(os.path.basename(d)):
            break
        for item in resolver.items_in(d):
            parts = item["dir"].strip("/").split("/")
            if len(parts) < 3 or parts[1] != vendor or not resolver.exists("%s/UV Sets/%s" % ("/".join(parts), tail)):
                continue
            if want is None:
                want = _surfaces(path)
            if want and want <= set(item["surfaces"]):
                return True
        d = os.path.dirname(d)
    return False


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
    author = [r for r in absent if is_author_path(r)]
    renamed = [r for r in absent if renamed_uv(path, r, resolver)]
    missing = [r for r in absent if not is_studio_file(r) and not is_author_path(r) and r not in renamed]
    groups = needs(missing) + list(held.values())
    for g in groups:
        if g["kind"] != PARKED:
            found = {f: p for f in g["files"] for p in [resolver.misplaced(f) or resolver.around(f, path) or resolver.similar(f)
                                                   or resolver.original(f) or resolver.renamed(f, path)
                                                   or resolver.by_maker(f, path)] if p}
            if found:
                g["found"] = found
            elif g["kind"] == "textures" and not any(resolver.folder_exists(f) for f in g["files"]):
                g["no_folder"] = True
    if author:
        groups.append({"vendor": "", "product": "", "kind": AUTHOR, "files": author})
    if renamed:
        groups.append({"vendor": "", "product": "", "kind": RENAMED, "files": renamed})
    if studio:
        groups.append({"vendor": "", "product": "", "kind": STUDIO, "files": studio})
    if any(g["kind"] == "file" for g in groups):
        # A file outside the product folders (/resources/x.jpg) does not say which product it is
        # from. The item's other files do: most of them belong to its own product.
        own = [g for g in needs(refs) if g["kind"] != "file" and g["product"] and not _is_figure(g)]
        own.sort(key=lambda g: (g["kind"] != "product files", -len(g["files"])))
        for g in groups:
            if g["kind"] == "file" and own:
                g["guess"] = {"vendor": own[0]["vendor"], "product": own[0]["product"]}
    return {"refs": len(refs), "missing": missing, "needs": groups}


STUDIO = "comes with DAZ Studio"
PARKED = "parked morph pack"
AUTHOR = "on the maker's computer"
RENAMED = "renamed by the maker"
NOT_MISSING = (STUDIO, PARKED, AUTHOR, RENAMED)


def is_author_path(rel: str) -> bool:
    """'C:/Users/someone/Desktop/x.jpg': the maker saved the item with a file of their own
    computer. No product holds it, so there is nothing to get."""
    return bool(re.match(r"[a-z]:", rel, re.I))


def is_studio_file(rel: str) -> bool:
    return rel.lower().startswith("resources/")


def real_groups(groups) -> list:
    """The groups that count as missing (not the files that come with DAZ Studio itself)."""
    return [g for g in groups if g.get("kind") not in NOT_MISSING
            and not (g.get("kind") == "file" and all(is_studio_file(f) for f in g["files"]))]


def studio_files(groups) -> list:
    return [f for g in groups if g not in real_groups(groups) and g.get("kind") not in (PARKED, AUTHOR, RENAMED)
            for f in g["files"]]


def author_files(groups) -> list:
    return [f for g in groups if g.get("kind") == AUTHOR for f in g["files"]]


def renamed_files(groups) -> list:
    return [f for g in groups if g.get("kind") == RENAMED for f in g["files"]]


def parked_groups(groups) -> list:
    return [g for g in groups if g.get("kind") == PARKED]


def lookup(group: dict):
    """(product, vendor, sure) to search for, or None when nothing tells which product it is."""
    if group.get("kind") in NOT_MISSING:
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
    if group.get("kind") == AUTHOR:
        return "Files on the maker's own computer, not part of any product (%d)" % n
    if group.get("kind") == RENAMED:
        return "Old names of files the item has under a new name (%d)" % n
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
    have = {r[1] for r in index.conn.execute("PRAGMA table_info(missing_files)")}
    if "rev" not in have:                # a database from before 0.8.22
        with index.conn:
            if "seen" not in have:
                index.conn.execute("ALTER TABLE missing_files ADD COLUMN seen REAL")
            index.conn.execute("ALTER TABLE missing_files ADD COLUMN rev INTEGER")
            # checked after the item last changed: that check still holds
            index.conn.execute(
                "UPDATE missing_files SET seen = (SELECT a.mtime FROM assets a WHERE a.id = asset_id) "
                "WHERE checked > (SELECT a.mtime FROM assets a WHERE a.id = asset_id)")


def store(index, results) -> None:
    """``results``: (asset_id, check_file() result, file mtime)."""
    ensure_table(index)
    now = time.time()
    with index.conn:
        index.conn.executemany(
            "INSERT OR REPLACE INTO missing_files (asset_id, n, refs, needs, mtime, checked, seen, rev) "
            "VALUES (?,?,?,?,?,?,(SELECT mtime FROM assets WHERE id=?),?)",
            [(a, len(r["missing"]), r["refs"], json.dumps(r["needs"]), m, now, a, RULES_REV)
             for a, r, m in results])


def stored(index, asset_id: str):
    """The saved result for one item: {'n', 'refs', 'needs', 'mtime'} or None."""
    try:
        r = index.conn.execute("SELECT n, refs, needs, mtime FROM missing_files WHERE asset_id=?",
                               (asset_id,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table: missing_files" not in str(exc):
            raise
        return None
    if not r:
        return None
    return {"n": r[0], "refs": r[1], "needs": json.loads(r[2] or "[]"), "mtime": r[3]}


# Items the user took off the list, or hid from the library, count for nothing below.
_OFF = "(SELECT asset_id FROM user_data WHERE miss_ok = 1 UNION SELECT asset_id FROM user_data WHERE hidden = 1)"
# results of items that were deleted stay in the table (a drive can come back), but don't count
_THERE = " AND EXISTS (SELECT 1 FROM assets WHERE id = m.asset_id)"


def missing_ids(index) -> set:
    ensure_table(index)
    return {r[0] for r in index.conn.execute("SELECT asset_id FROM missing_files WHERE n > 0")} - off_ids(index)


def away(index) -> list[str]:
    """The library folders with DAZ items that can't be reached now. What another item needs may lie there."""
    from .scanner import gone_away
    return [p for i, p in index.conn.execute("SELECT id, path FROM libraries WHERE mirror_of IS NULL").fetchall()
            if gone_away(p) and index.conn.execute(
                "SELECT 1 FROM assets WHERE library_id = ? AND type = 'daz' LIMIT 1", (i,)).fetchone()]


def with_arrived_files(index, resolver: Resolver, stopped=lambda: False) -> list[tuple[str, str]]:
    """[(asset id, path)] of the flagged items of which at least one missing file is there now. Only looks
    for the missing files, folder by folder; no item is read."""
    ensure_table(index)
    waiting: dict[str, dict[str, set]] = {}          # folder -> file -> items
    for aid, js in index.conn.execute("SELECT asset_id, needs FROM missing_files m WHERE n > 0" + _THERE):
        for g in real_groups(json.loads(js or "[]")):
            for f in g["files"]:
                waiting.setdefault(f.rpartition("/")[0], {}).setdefault(f, set()).add(aid)
    ids: set[str] = set()
    for folder, files in waiting.items():
        if stopped():
            return []
        if folder and not resolver.exists(folder):
            continue
        for f, items in files.items():
            if not items <= ids and resolver.exists(f):
                ids |= items
    todo = sorted(ids)
    return [r for i in range(0, len(todo), 500) for part in [todo[i:i + 500]] for r in index.conn.execute(
        "SELECT id, primary_path FROM assets WHERE id IN (%s)" % ",".join("?" * len(part)), part)]


def off_ids(index) -> set:
    return index.marked_ids("miss_ok") | index.marked_ids("hidden")


def counts(index) -> tuple[int, int]:
    """(items checked, items with missing files)."""
    ensure_table(index)
    done = index.conn.execute("SELECT COUNT(*) FROM missing_files").fetchone()[0]
    return done, index.conn.execute("SELECT COUNT(*) FROM missing_files m WHERE n > 0 AND asset_id NOT IN " + _OFF
                                    + _THERE).fetchone()[0]


def outdated(index) -> int:
    """Items flagged under older rules that still wait for a new check. Most of them turn out fine."""
    ensure_table(index)
    return index.conn.execute("SELECT COUNT(*) FROM missing_files m WHERE n > 0 AND COALESCE(rev, 0) < ? "
                              "AND asset_id NOT IN " + _OFF + _THERE, (RULES_REV,)).fetchone()[0]


def unchecked(index, ids=None) -> list[tuple[str, str]]:
    """(id, path) of DAZ items not checked yet, or changed since. ``ids`` limits it.
    Flagged ones come first: they may be false alarms from older rules."""
    ensure_table(index)
    sql = ("SELECT a.id, a.primary_path FROM assets a LEFT JOIN missing_files m ON m.asset_id = a.id "
           "WHERE a.type = 'daz' AND (m.asset_id IS NULL OR COALESCE(m.seen, m.mtime) < a.mtime - 1 "
           "OR (m.n > 0 AND COALESCE(m.rev, 0) < %d)) "
           "AND a.library_id NOT IN (SELECT id FROM libraries WHERE mirror_of IS NOT NULL) "
           "ORDER BY COALESCE(m.n, 0) > 0 DESC" % RULES_REV)
    rows = index.conn.execute(sql).fetchall()
    want = set(ids) if ids is not None else None
    return [(r[0], r[1]) for r in rows
            if (want is None or r[0] in want) and r[1].lower().endswith(CHECKABLE)]


def what_they_need(index, ids) -> dict:
    """For items just installed that miss files: {"missing": their ids, "fixable": ids whose files are all on the
    drive, "products": [(name, items that need it)], the most needed first}."""
    bad, fixable, names = [], [], {}
    for aid in ids:
        got = stored(index, aid)
        groups = [g for g in (got or {}).get("needs", []) if g["kind"] not in NOT_MISSING]
        left = [g for g in groups if len(g.get("found") or {}) < len(g["files"])]
        if not groups:
            continue
        bad.append(aid)
        if not left:
            fixable.append(aid)
        said = set()
        for g in left:
            lead = next(iter(product_leads(index, aid, g)), {})
            said.add(lead.get("full") or lead.get("name") or g.get("product") or "")
        for n in said - {""}:
            names[n] = names.get(n, 0) + 1
    return {"missing": bad, "fixable": fixable, "products": sorted(names.items(), key=lambda x: (-x[1], x[0].lower()))}


def product_leads(index, asset_id: str, group: dict) -> list[dict]:
    """The products a missing file can come from, by the item's own product data, best first:
    {'name', 'sku', 'store', 'why': 'base' | 'own'}. Empty for content without product data.

    'base': the item's product file says it is made for that product ("Compatibility").
    'own': the product the item itself came with, when its own files are not all there."""
    if group.get("kind") in NOT_MISSING:
        return []
    r = index.conn.execute("SELECT meta FROM assets WHERE id=?", (asset_id,)).fetchone()
    return _leads(index, json.loads(r[0] or "{}") if r else {}, group, {})


def to_get(index, asset_id: str, group: dict | None = None) -> dict | None:
    """The product to get before this item can be used, with its store 'page' ('' when not known): for the missing files
    in ``group``, or without one the product that the item's own product data says it is made for, when the library has
    nothing of that. None when nothing is known."""
    leads = product_leads(index, asset_id, group or {"kind": "product files", "files": []})
    if group is None:
        leads = [x for x in leads if x["why"] == "base" and not x.get("have")]
    look = lookup(group) if group else None
    if leads:
        e = dict(leads[0], vendor="")
    elif look:
        e = {"name": look[0], "vendor": look[1], "sku": "", "store": "", "why": "folder"}
    else:
        return None
    return dict(e, page=product_page(e))


def _leads(index, meta: dict, group: dict, cache: dict) -> list[dict]:
    own = None
    if meta.get("product") and not meta.get("product_guess") and meta.get("sku"):
        own = {"name": meta["product"], "sku": str(meta["sku"]), "store": meta.get("store", ""), "why": "own"}
    base = None
    first = (meta.get("fits_item") or "").strip("/").split("/")[0].strip()
    if first.lower() == (meta.get("product") or "").lower():
        first = ""
    if not first and own and group.get("kind") == "product files" and group.get("product"):
        # "Royal for Fantasy Crowns for Genesis 9" needs data/.../Fantasy Crowns/...
        m = re.search(r"\bfor\s+(%s\b.*)$" % re.escape(group["product"]), own["name"], re.I)
        first = m.group(1).strip() if m else ""
    files = group.get("files") or [""]
    if not first and own and group.get("product"):
        first = _addon_for(own["name"])
        if first and _on_the_drive(index, set(map(_product_folder, files)), cache):
            first = ""                  # the folder is there: it is the add-on that is not complete
        elif first and dazpages.folder_page(group.get("vendor", ""), group["product"]):
            return []                   # the folder says it better than a name made from the add-on's
    if first:
        if first not in cache:
            r = index.conn.execute(
                "SELECT json_extract(meta, '$.sku'), json_extract(meta, '$.store') FROM assets "
                "WHERE json_extract(meta, '$.product') = ? ORDER BY json_extract(meta, '$.sku') IS NULL LIMIT 1",
                (first,)).fetchone()
            cache[first] = (str(r[0] or ""), r[1] or "", True) if r else ("", "", False)
        sku, store, have = cache[first]
        if not sku and (store or meta.get("store", "")).startswith("DAZ 3D"):
            sku = dazpages.sku(first)
        base = {"name": first, "sku": sku, "store": store or meta.get("store", ""), "why": "base", "have": have}
    # an add-on brings its own textures; geometry and UV sets come from the product it is made for
    order = (own, base) if group.get("kind") == "textures" and not (
        own and base and not base["have"] and _of_the_base(index, group, base["name"], cache)) else (base, own)
    if group.get("kind") == "product files" and all(map(_IN_FIGURE.match, files)) or all(map(_OF_A_CHARACTER.match, files)):
        # a character that uses the morphs of another product: "Minami HD" and "200 Plus"; an anatomy set with
        # presets that use the skin of DAZ's own characters
        said = _telling(group.get("product", ""))
        order = tuple(x for x in order if x and said & _telling(x["name"]))
    return [x for x in order if x]


def _of_the_base(index, group: dict, name: str, cache: dict) -> bool:
    """An installed add-on needs textures, and the product ``name`` it is made for is not in the library. Do they come
    with that product? Yes when their folder is named like it, or is not on the drive at all: the add-on would have
    brought its own folder. Once the product is there and they are still missing, the add-on comes first again."""
    folder = _letters(group.get("product") or "")
    if len(folder) > 3 and folder in _letters(name):
        return True
    dirs = {f.rsplit("/", 1)[0] for f in group.get("files") or () if "/" in f}
    return bool(dirs) and not _on_the_drive(index, dirs, cache)


def _product_folder(path: str) -> str:
    """The folder of one product: data/<maker>/<product>, Runtime/Textures/<maker>/<product>, or its folder in a figure."""
    m = _IN_FIGURE.match(path) or _OF_A_CHARACTER.match(path)
    return m.group(0).rstrip("/") if m else "/".join(path.split("/")[:4 if path.lower().startswith("runtime") else 3])


def _on_the_drive(index, dirs, cache: dict) -> bool:
    if _ROOTS not in cache:
        from . import services
        cache[_ROOTS] = services.daz_roots(index)
    return any(os.path.isdir(os.path.join(r, *d.split("/"))) for r in cache[_ROOTS] for d in dirs)


def _addon_for(name: str) -> str:
    """What an add-on is made for, when only its name says so: "InStyle - dForce Dark Magik Outfit Add-On", "Addon Swimwear
    for Omnisuit for Genesis 9", "Leona 9 Hourglass HD Shape Add-On". Or ""."""
    m = re.match(r"(?i)(?:textures?\s+)?add[\s-]?on\b.*?\bfor\s+(.+)$", name)
    if m:
        return "" if naming.names_a_figure(m.group(1)) else m.group(1).strip()
    m = re.match(r"(?i)(?:[^-]{2,20} - )?(.+?)[\s,-]*(?:\biray\s+)?(?:\btextures?\s+)?\badd[\s-]?ons?(?:\s+iray)?$", name)
    if not m:
        return ""
    shape = re.match(r"(?i)(.+? \d(?:\.\d)?) .*\bshape$", m.group(1))
    return (shape or m).group(1).strip()


_ROOTS = object()
_OF_A_CHARACTER = re.compile(r"(?i)runtime/textures/daz/characters/genesis[^/]*/[^/]*\d(_\d)?/")
_IN_FIGURE = re.compile(r"(?i)data/daz 3d/genesis[^/]*/.+/morphs/[^/]+/[^/]+/")


def _telling(name: str) -> set[str]:
    """The words of a product's name that tell it from others."""
    return {w for w in _words(name) if len(w) > 2} - {"genesis", "female", "male", "for", "and", "the", "body", "head",
                                                      "morphs", "hair", "character", "expressions"}


def product_page(lead: dict) -> str:
    """The product's own page in its store, or '' when only a search can find it."""
    if (lead.get("store") or "").startswith("DAZ 3D") and re.fullmatch(r"\d{1,7}", lead.get("sku") or ""):
        return "https://www.daz3d.com/catalog/product/view/id/%d" % int(lead["sku"])
    if (lead.get("vendor") or lead.get("store") or "").lower() in ("daz", "daz 3d", "daz originals", "wolfie"):
        found = dazpages.page(lead.get("name") or "")
        if found:
            return found
    return dazpages.folder_page(lead.get("vendor") or "", lead.get("name") or "") or \
        dazpages.named_page(lead.get("name") or "")


def readme_page(lead: dict) -> str:
    """DAZ's own page about the product, with its file list."""
    if product_page(lead) and lead.get("sku"):
        return "https://docs.daz3d.com/public/read_me/index/%d/start" % int(lead["sku"])
    return ""


def _letters(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def better_name(folder: str, product: str, vendor: str) -> str:
    """Makers shorten names in data/ ("RuDy Studio/SS09") that they write out where the items are:
    ".../Clothing/RuDy Studio/Secret Style 09/Bra". That longer name, or "" when it says nothing more."""
    parts = [x for x in re.split(r"[\\/]", folder) if x]
    at = next((i for i, x in enumerate(parts) if _letters(x) == _letters(vendor)), None) if _letters(vendor) else None
    if at is None or at + 1 >= len(parts) or naming.says_only_kinds(parts[at + 1]):
        return ""
    name = parts[at + 1].strip(" !-_.")
    base = re.search(r"\bfor\s+(.+)$", name, re.I)          # an add-on: "Sweetheart for dForce Capri Sleepwear"
    if base and not naming.names_a_figure(base.group(1)):
        name = base.group(1)
    name = re.sub(r"(?i)^mats?\b[\s_\-]*", "", shop_name(name)).strip()
    # Only the same name written out counts. The folder may just as well hold something else of this maker.
    long = [w.lower() for w in re.findall(r"[A-Za-z]+|\d+", name)]
    plain = re.sub(r"(?i)(?<![a-z0-9])(for\s+)?(genesis\s*\d*(\.\d)?|%s)(?![a-z0-9])" % _FIGURE_CODE, " ", shop_name(product))
    short = [w.lower() for w in re.findall(r"[A-Za-z]+|\d+", re.sub(r"(?<=[a-z]{2})(?=[A-Z])", " ", plain))]
    initials = "".join(w[0] for w in long if w.isalpha())
    if not short or not all(w in long or (w.isalpha() and 2 <= len(w) <= 5 and w in initials) for w in short):
        return ""
    known = _letters(product)
    new = [w for w in long if len(w) > 2 and w.isalpha() and w not in known and not naming.names_a_figure(w)]
    return name if new else ""


def wanted_products(index, limit: int | None = None) -> list[dict]:
    """What to get, most needed first: {'name', 'vendor', 'sku', 'store', 'why', 'items', 'ids'}
    and 'full', a better name to search for (see better_name()). 'dirs' are the folders its files belong in,
    'files' the missing files in lower case.
    Files that are on the drive in the wrong folder are left out: they need no shopping. So are results from older rules (see
    outdated()): they sent people shopping for products they already have."""
    ensure_table(index)
    tally: dict[tuple, dict] = {}
    cache: dict = {}
    full: dict[tuple, dict] = {}
    for js, meta, aid, folder in index.conn.execute(
            "SELECT m.needs, a.meta, a.id, a.dir FROM missing_files m JOIN assets a ON a.id = m.asset_id "
            "WHERE m.n > 0 AND m.rev >= ? AND m.asset_id NOT IN " + _OFF, (RULES_REV,)).fetchall():
        seen, meta = set(), json.loads(meta or "{}")
        for g in real_groups(json.loads(js or "[]")):
            if len(g.get("found") or ()) == len(g["files"]):
                continue
            leads = _leads(index, meta, g, cache)
            look = lookup(g)
            if leads:
                e = dict(leads[0], vendor="")
            elif look:
                e = {"name": look[0], "vendor": look[1], "sku": "", "store": "", "why": "folder"}
            else:
                continue
            # "dForcePixieTop" and "dForce Pixie Top", "Skirt" and "Skirt(G8F)" are one product
            files = {f.lower() for f in g["files"] if f not in (g.get("found") or ())}
            key = (_letters(re.sub(r"\(%s\)$" % _FIGURE_CODE, "", e["name"])) or e["name"], e["vendor"].lower())
            if key in tally:
                tally[key]["dirs"].update(f.rsplit("/", 1)[0] for f in g["files"])
                tally[key]["files"].update(files)
            if key not in seen:
                seen.add(key)
                got = tally.setdefault(key, dict(e, items=0, ids=[], dirs=set(), files=set()))
                got["items"] += 1
                got["ids"].append(aid)
                got["dirs"].update(f.rsplit("/", 1)[0] for f in g["files"])
                got["files"].update(files)
                if " " in e["name"].strip() and " " not in got["name"]:
                    got["name"] = e["name"]
                if e["why"] == "folder":
                    n = full.setdefault(key, {})
                    better = better_name(folder, e["name"], e["vendor"])
                    n[better] = n.get(better, 0) + 1
    for key, names in full.items():
        best = max(names, key=lambda x: (names[x], x))
        if best and names[best] * 2 > sum(names.values()):
            tally[key]["full"] = best
    return sorted(_one_per_page(tally.values()), key=lambda e: (-e["items"], e["name"].lower()))[:limit]


def _one_per_page(products) -> list[dict]:
    """Products with the same store page are one: "Victoria9" in the textures and "Victoria 9" in the morphs, or the
    Genesis 8 and Genesis 9 folders of one outfit. The name that most items ask for stays, the others go in its 'also'."""
    out, by_page = [], {}
    for e in sorted(products, key=lambda e: (-e["items"], e["name"].lower())):
        page = product_page(e)
        first = by_page.setdefault(page, e) if page else e
        if first is e:
            out.append(e)
            continue
        first["ids"] = list(dict.fromkeys(first["ids"] + e["ids"]))
        first["items"] = len(first["ids"])
        first.setdefault("also", []).append(e.get("full") or e["name"])
        first["dirs"] |= e["dirs"]
        first["files"] |= e["files"]
    return out


def addons_only(want: list[dict]) -> tuple[list[str], list[str]]:
    """(items, products) of ``want`` = wanted_products(): materials and other extras made for a product of which the
    library has nothing at all. They can't be used before the user gets that product."""
    base = [e for e in want if e["why"] == "base" and not e.get("have")]
    return list(dict.fromkeys(i for e in base for i in e["ids"])), [e.get("full") or e["name"] for e in base]


def partly_there(dirs, roots, most: int = 20) -> int:
    """How many files are in the folders that the missing ones belong in. 0 when one of these folders is not
    there or empty: then the product, or a part of it, was never installed."""
    total = 0
    for d in sorted(dirs)[:most]:
        n = 0
        for root in roots:
            try:
                with os.scandir(os.path.join(root, *d.split("/"))) as it:
                    n += sum(x.is_file() for x in it)
            except OSError:
                pass
        if not n:
            return 0
        total += n
    return total


def missing_paths(index) -> set[str]:
    """Every file some checked item needs and does not find, as a library path in lower case."""
    ensure_table(index)
    return {f.lower() for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0 AND asset_id NOT IN " + _OFF)
            for g in real_groups(json.loads(js or "[]")) for f in g["files"]}


def paths_to_get(index) -> set[str]:
    """missing_paths() without the files that are on the drive in another place."""
    ensure_table(index)
    return {f.lower() for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0 AND asset_id NOT IN " + _OFF)
            for g in real_groups(json.loads(js or "[]")) for f in g["files"] if f not in (g.get("found") or {})}


def misplaced_files(index) -> tuple[int, dict[str, str]]:
    """(items that need them, {library path: where the file is now}) over all flagged items."""
    ensure_table(index)
    items, files = 0, {}
    for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0 AND needs LIKE '%\"found\"%' "
                                 "AND asset_id NOT IN " + _OFF):
        items += 1
        for g in json.loads(js):
            files.update(g.get("found") or {})
    return items, files


def same_product(index, found: dict[str, str]) -> tuple[int, dict[str, str]]:
    """(items that need them, ``found`` and what other flagged items need from the same product folders)."""
    from .placing import product_folder
    ensure_table(index)

    def folder(f):
        return (product_folder(f) or f.rpartition("/")[0]).lower()
    want = {folder(f) for f in found}
    items, files = 0, dict(found)
    for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0 AND needs LIKE '%\"found\"%' "
                                 "AND asset_id NOT IN " + _OFF):
        more = {f: p for g in json.loads(js) for f, p in (g.get("found") or {}).items() if folder(f) in want}
        items += bool(more)
        files.update(more)
    return items, files


def fixable(index) -> tuple[int, dict[str, str]]:
    """Like misplaced_files(), for the items that miss nothing else: they are complete once these files are in place."""
    ensure_table(index)
    items, files = 0, {}
    for (js,) in index.conn.execute("SELECT needs FROM missing_files WHERE n > 0 AND needs LIKE '%\"found\"%' "
                                 "AND asset_id NOT IN " + _OFF):
        groups = real_groups(json.loads(js))
        if groups and all(len(g.get("found") or ()) == len(g["files"]) for g in groups):
            items += 1
            for g in groups:
                files.update(g["found"])
    return items, files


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


_FIGURE_CODE = r"G[2389](?:[._]?1)?[FM]?"


def shop_name(product: str) -> str:
    """A folder's name as a shop would write it: 'dforce-SoleMioG8F' is sold as "dforce Sole Mio".
    Names that already are words stay as they are, but for a figure code at the end."""
    name = product.strip()
    out = re.sub(r"\s*\(%s\)$" % _FIGURE_CODE, "", name)
    out = re.sub(r"(?<=[a-z])%s$" % _FIGURE_CODE, "", out)
    if " " not in name:
        out = re.sub(r"(?<=[a-z])(\d)_(\d)$", r" \1.\2", out)       # Victoria8_1
        out = re.sub(r"[_\-]+", " ", out)
        out = re.sub(r"^%s(?=[A-Z][a-z])" % _FIGURE_CODE, "", out)
        out = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", out)
        out = re.sub(r"(?<=[a-z]{3})(?=\d+$)", " ", out)
        out = re.sub(r"\bd Force\b", "dForce", out)
        out = " ".join(w for w in out.split() if not re.fullmatch(_FIGURE_CODE, w))
    return out.strip() or name


def search_words(product: str, vendor: str = "") -> str:
    name = shop_name(product)
    # an exact phrase only for a name that is known, not for one made from a folder's name
    words = ('"%s"' % name if name == product.strip() else name) if name else ""
    if vendor.strip():
        words += " " + vendor.strip()
    return words.strip()


def search_url(where: str, product: str, vendor: str = "") -> str:
    """The address that looks for a product at one store."""
    from urllib.parse import quote_plus
    if where == "daz3d.com":             # the store's own search; it knows no vendor folders
        return "https://www.daz3d.com/catalogsearch/result/?q=" + quote_plus(shop_name(product))
    if "{query}" in where:
        return where.replace("{query}", quote_plus(("%s %s" % (shop_name(product), vendor.strip())).strip()))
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
