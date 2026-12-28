"""Main items and what belongs to them. The list can show only what loads by itself (a dress, a hair, a chair) and
leave its colours, materials, shapes and own poses to the item's page. A preset that has no such item in the library
(a pack of shaders or poses) is a main item itself, so nothing gets out of reach."""
from __future__ import annotations

import os
import re

from . import addons, bases, spelling

STYLES = bases.STYLES + ("Morph", "UV Set", "Visibility Preset")
POSES = ("Pose", "Expression", "Animation")
HELPERS = ("dForce", "Simulation", "Preset", "Script", "Support")       # "Sim Along Timeline", "Smoothing ON", "!Tip"
# A room's cameras and lights, a character's "4K Portrait". They are on the page too, but only the render settings of
# people and clothing leave the list: cameras and lights are also looked for by themselves.
VIEWS = ("Camera", "Light", "Render Settings")
POSER = ("PZ2", "MC6", "MT5", "CM2", "LT2", "HD2", "FC2")     # what is not a thing by itself in a Poser library
_WORN = ("Hair", "Wardrobe", "Accessory", "Prop", "Anatomy")        # poses in their folder are their own
_PEOPLE = ("Genesis", "Victoria", "Michael")
_MADE_HERE = re.compile(r"[\\/]Custom Designs[\\/][^\\/]+$")            # design.FOLDER
_KEY = "parts7"             # another number when the rules below change
_LEADS = "leads1"
PACKS = "packs2"            # the cards of loose() (ui/itempage.py makes them)

# what the buttons on an item's page are called, in this order
GROUPS = (("Material Preset", "Materials"), ("Layered Image", "Layered images"), ("Shader Preset", "Shaders"),
          ("Shape Preset", "Shapes"), ("Morph", "Morphs"), ("Properties Preset", "Properties"), ("Pose", "Poses"),
          ("Expression", "Expressions"), ("Animation", "Animations"), ("UV Set", "UV sets"),
          ("Visibility Preset", "Visibility"), ("dForce", "dForce settings"), ("Simulation", "Simulation settings"),
          ("Preset", "Other settings"), ("Script", "Scripts and tips"), ("Support", "Extras and tips"),
          ("Camera", "Cameras"), ("Light", "Lights"), ("Render Settings", "Render settings"),
          ("PZ2", "Poser poses and settings"), ("MC6", "Poser materials"), ("MT5", "Poser materials (single)"), ("CM2", "Poser cameras"),
          ("LT2", "Poser lights"), ("HD2", "Poser hands"), ("FC2", "Poser faces"))


# Makers put a character loose in "Characters" and its parts in a folder named after it: "Characters/V3D Agnes 8.1.duf"
# and "Characters/Vicey3D/V3D Agnes/Materials/...".
_PERSON = ("Character", "Figure", "Scene Subset")
_PEOPLE_DIR = re.compile(r"(?i)(^|[\\/])people[\\/]")
_SHAPES = ("Shape Preset", "Properties Preset")
_CHARACTERS = re.compile(r"(?i)(^|[\\/])characters([\\/]|$)")
_NO_NAME = re.compile(r"(?i)\b(?:for|genesis|female|male|g?\d+[fm]?|hd|character)\b")


def _name(text: str) -> str:
    """"V3D Agnes 8.1" and "V3D Agnes" are the same one; "" when little of a name is left."""
    words = _NO_NAME.sub(" ", re.sub(r"[_\W]+", " ", text))
    key = " ".join(words.lower().split())
    return key if len(key.replace(" ", "")) >= 4 else ""


def _named_folders(d: str, most: int = 3):
    """(folder, name of a folder at most ``most`` levels below it that ``d`` is or lies in), nearest first."""
    cut = [m.start() for m in re.finditer(r"[\\/]", d)] + [len(d)]
    for i in range(len(cut) - 1, 0, -1):
        key = _name(d[cut[i - 1] + 1:cut[i]])
        if key:
            for j in range(i - 1, max(-1, i - 1 - most), -1):
                yield d[:cut[j]], key


# Some characters have no file that loads a person, only "Venya 01 Apply All", "Venya 02 Head Apply" and materials for the
# Genesis figure that is in the scene. The first of these stands for the character then.
_WHOLE = {"full": 0, "all": 0, "fbm": 0, "shape": 1, "morph": 1, "morphs": 1, "body": 2, "head": 3}
_ON = {"apply", "app", "apl", "on"}
_OFF = {"remove", "rem", "rmv", "off", "reset", "zero", "default", "restore", "clear"}


def _who(name: str) -> tuple[str, int] | None:
    """("venya", how much of the person it changes, 0 is most) for a preset that puts a character's shape on."""
    words = [w.lower() for t in re.split(r"[_\W]+", name) for w in spelling.pieces(t)]
    if _OFF & set(words):
        return None
    key = _name(" ".join(w for w in words if not w.isdigit() and w not in _WHOLE and w not in _ON))
    size = min((_WHOLE[w] for w in words if w in _WHOLE), default=9 if _ON & set(words) else None)
    return (key, size) if key and size is not None else None


def _lead(shapes) -> str | None:
    """Which of these (id, file) stands for the character; None for a pack with the shapes of several people."""
    found = [(w[1], path.lower(), w[0], aid) for aid, path in shapes if (w := _who(_stem(path)))]
    found = [f for f in found if f[0] < 9] or found         # "Nails Apply" says nothing next to "Body Apply"
    if len({f[2] for f in found}) != 1:
        return None
    best = min(found)
    beside = [f for f in found if f[0] == best[0] and os.path.dirname(f[1].replace("\\", "/")) == os.path.dirname(best[1].replace("\\", "/"))]
    return best[-1] if len(beside) == 1 else None           # "Body 01 Apply", "Body 02 Apply": a pack as well


def leads(index) -> set[str]:
    """Ids of the presets that stand for a character without a file of its own."""
    return index._cached(_LEADS, lambda: _both(index, _KEY)[1])


def is_main(row, index=None) -> bool:
    """Does this item have a page of its own?"""
    if index is not None and row.subtype in _SHAPES and row.id in (index._known(_LEADS) or ()):
        return True
    return row.type == "daz" and row.subtype not in bases.NOT_LOADERS and row.subtype not in STYLES + POSES + HELPERS


def part_ids(index) -> set[str]:
    """Ids of everything that belongs to another item of the library. Kept until a scan changes something."""
    return index._cached(_KEY, lambda: _both(index, _LEADS)[0])


def _both(index, other: str) -> tuple[set[str], set[str]]:
    """The parts and the leads come from one look at the library. The one that was not asked for is kept too, unless
    something changed meanwhile: it would count as up to date then, and the main list showed everything."""
    before = index._stamp()
    got = _work_out(index)
    if index._stamp() == before:
        index._cached(other, lambda: got[0 if other == _KEY else 1])
    return got


def before(index, what: str = "parts"):
    """What was worked out last, by an older version or before something changed; None when there is nothing. Good
    enough to show until part_ids is ready: the list would hold everything for the first half minute after an update."""
    import pickle
    try:
        r = index.conn.execute("SELECT value FROM count_cache WHERE key LIKE ? ORDER BY key DESC LIMIT 1",
                               ("%s%%|%d" % (what, bool(index.hide_copies)),)).fetchone()
        return pickle.loads(r[0]) if r else None
    except Exception:           # nothing readable: the list waits, as without it
        return None


def known(index):
    """The same when it is worked out already, else None (it takes seconds on a big library)."""
    return index._known(_KEY)


def forget(index, saved: bool = True) -> None:
    """Something the parts depend on was found without a scan. ``saved`` False: another connection saved the new ones."""
    index._count_mem.pop(_KEY, None)
    index._count_mem.pop(_LEADS, None)
    index._count_mem.pop(PACKS, None)
    if not saved:
        return
    with index.conn:
        index.conn.execute("DELETE FROM count_cache WHERE key LIKE ? OR key LIKE ? OR key LIKE ?",
                           (_KEY + "|%", _LEADS + "|%", PACKS + "|%"))


def loose(index) -> list[str]:
    """Ids of the poses, materials, lights and the like that belong to no item: they came as a pack."""
    kinds = STYLES + POSES + HELPERS + VIEWS
    off = part_ids(index) | leads(index) | {r[0] for r in index.conn.execute("SELECT asset_id FROM asset_copies")}
    return [r[0] for r in index.conn.execute("SELECT id FROM assets WHERE type = 'daz' AND subtype IN (%s) OR type = 'poser' AND subtype IN (%s)"
                                             % (",".join("?" * len(kinds)), ",".join("?" * len(POSER))), kinds + POSER) if r[0] not in off]


def rest_of_pack(index, card) -> list[str]:
    """What the product of a pack has besides: the chair that its poses are for."""
    product = card.meta.get("product")
    if not product:
        return []
    have = set(card.meta["item_ids"])
    return [r[0] for r in index.conn.execute(
        "SELECT a.id FROM assets a WHERE json_extract(a.meta, '$.product') = ? AND +a.library_id = ? AND +a.type = 'daz' "
        "AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
        "AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) LIMIT 5000", (product, card.library_id)) if r[0] not in have]


def _work_out(index) -> tuple[set[str], set[str]]:
    """(the parts, the leads)"""
    rows = index.conn.execute(
        "SELECT id, library_id, dir, subtype, json_extract(meta, '$.product'), json_extract(meta, '$.fits_name'), "
        "json_extract(meta, '$.fits_item'), json_extract(meta, '$.item_id'), "
        "CASE WHEN subtype IN ('Character', 'Figure', 'Scene Subset', 'Shape Preset', 'Properties Preset') THEN primary_path END FROM assets WHERE type = 'daz'").fetchall()
    copies = {r[0] for r in index.conn.execute("SELECT asset_id FROM asset_copies")}
    products, dirs, worn, items, people = set(), set(), set(), set(), set()
    for aid, lib, d, sub, product, _made_for, _fits, item, path in rows:
        if sub in bases.NOT_LOADERS or sub in STYLES + POSES + HELPERS or aid in copies:
            continue
        if product:
            products.add((lib, product))
        if item:
            items.add(item)
        d = d.rstrip("\\/")
        if path and _CHARACTERS.search(d):
            people.add((lib, d, _name(_stem(path))))
        if os.path.basename(d.replace("\\", "/")).lower() not in bases._SHELVES:
            dirs.add((lib, d))
            if sub in _WORN:
                worn.add((lib, d))
    below: dict = {}

    def inside(lib, d, which, name):
        """Is there a main item in this folder or in one above it?"""
        key = (name, lib, d)
        if key not in below:
            up = d[:max(d.rfind("\\"), d.rfind("/"), 0)]
            below[key] = (lib, d) in which or bool(up) and inside(lib, up, which, name)
        return below[key]

    of_people: dict = {}

    def of_a_character(lib, d):
        if (lib, d) not in of_people:
            of_people[lib, d] = bool(_CHARACTERS.search(d)) and any((lib,) + x in people for x in _named_folders(d))
        return of_people[lib, d]

    out = addons.with_item(index)           # colors sold separately: their item's page has them
    for aid, lib, d, sub, product, name, fits, _item, _path in rows:
        d = d.rstrip("\\/")
        if sub in STYLES:
            if _MADE_HERE.search(d) or (product and (lib, product) in products) or fits in items and fits or inside(lib, d, dirs, "all") \
                    or of_a_character(lib, d):
                out.add(aid)
        elif sub in HELPERS or sub == "Render Settings" and _PEOPLE_DIR.search(d):
            if (product and (lib, product) in products) or fits in items and fits or inside(lib, d, dirs, "all") or of_a_character(lib, d):
                out.add(aid)
        elif sub in POSES:
            if (fits and fits in items and not str(name or "").startswith(_PEOPLE)) or inside(lib, d, worn, "worn"):
                out.add(aid)
    alone: dict = {}            # characters without a main item: {(library, product): [(id, file)]}
    for aid, lib, d, sub, product, _made_for, _fits, _item, path in rows:
        if sub in _SHAPES and product and aid not in out and aid not in copies and _CHARACTERS.search(d) and _PEOPLE_DIR.search(d):
            alone.setdefault((lib, product), []).append((aid, path))
    found = {k: lead for k, shapes in alone.items() if (lead := _lead(shapes))}
    if found:
        kinds = STYLES + POSES + HELPERS
        out.update(r[0] for r in rows if (r[1], r[4]) in found and _CHARACTERS.search(r[2]) and r[3] in kinds)
        out.difference_update(found.values())
    return out, set(found.values())


def _stem(path: str) -> str:
    return re.split(r"[\\/]", path)[-1].rsplit(".", 1)[0]


def _own_folders(index, row) -> list[str]:
    """The folders named after a character that lies loose beside them."""
    d, key = row.dir.rstrip("\\/"), _name(_stem(row.primary_path))
    if row.subtype not in _PERSON or not key or not _CHARACTERS.search(d):
        return []
    found = index.conn.execute("SELECT DISTINCT dir FROM assets WHERE library_id = ? AND ((dir > ? AND dir < ?) OR (dir > ? AND dir < ?))",
                               (row.library_id, d + "\\", d + "]", d + "/", d + "0"))
    return [r[0] for r in found if (d, key) in _named_folders(r[0].rstrip("\\/"))]


def of_item(index, row, stop=lambda: False) -> list[str]:
    """Ids of all that belongs to a main item: its styles, and its own poses, morphs, settings and the like."""
    if is_main(row, index) and row.subtype in _SHAPES:          # all of its product is for this character
        return rest_of(index, row, ())
    out = dict.fromkeys(bases.styles_of(index, row, stop=stop))
    kinds = [s for s in STYLES + POSES + HELPERS + VIEWS if s not in bases.STYLES]
    marks = ",".join("?" * len(kinds))
    where, args = bases._tree(row)
    if where:
        out.update(dict.fromkeys(r[0] for r in index.conn.execute(
            "SELECT a.id FROM assets a WHERE %s AND a.type = 'daz' AND a.subtype IN (%s) LIMIT 3000" % (where, marks),
            args + kinds)))
    out.update((r.id, None) for r in index.made_for(row, 1500) if r.subtype in kinds
               and (r.meta or {}).get("fits_path") in (None, row.primary_path))
    product = (row.meta or {}).get("product")
    if product:
        # a character's make-up is often in another folder; the styles of clothing were looked at one by one above
        kinds = [k for k in kinds if k not in POSES] + (list(bases.STYLES) if row.subtype in ("Character", "Figure") else [])
        out.update(dict.fromkeys(r[0] for r in index.conn.execute(
            "SELECT a.id FROM assets a WHERE json_extract(a.meta, '$.product') = ? AND +a.library_id = ? "
            "AND +a.type = 'daz' AND +a.subtype IN (%s) AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
            "AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) LIMIT 3000" % ",".join("?" * len(kinds)),
            [product, row.library_id] + kinds)))
    own = _own_folders(index, row)
    if own:
        import json
        kinds = STYLES + POSES + HELPERS + VIEWS
        out.update(dict.fromkeys(r[0] for r in index.conn.execute(
            "SELECT id FROM assets WHERE library_id = ? AND dir IN (SELECT value FROM json_each(?)) AND +type = 'daz' "
            "AND +subtype IN (%s) AND id NOT IN (SELECT asset_id FROM asset_copies) "
            "AND id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) LIMIT 3000" % ",".join("?" * len(kinds)),
            [row.library_id, json.dumps(own)] + list(kinds))))
    out.pop(row.id, None)
    return list(out)


def rest_of(index, row, ids) -> list[str]:
    """Parts in the item's folder and product that are not in ``ids``: for its sister pieces, or not clearly for it."""
    kinds = STYLES + POSES + HELPERS + VIEWS
    marks = ",".join("?" * len(kinds))
    out: dict = {}
    where, args = bases._tree(row)
    if where:
        out.update(dict.fromkeys(r[0] for r in index.conn.execute(
            "SELECT a.id FROM assets a WHERE %s AND a.type = 'daz' AND a.subtype IN (%s) LIMIT 5000" % (where, marks),
            args + list(kinds))))
    product = (row.meta or {}).get("product")
    if product:
        out.update(dict.fromkeys(r[0] for r in index.conn.execute(
            "SELECT a.id FROM assets a WHERE json_extract(a.meta, '$.product') = ? AND +a.library_id = ? "
            "AND +a.type = 'daz' AND +a.subtype IN (%s) AND a.id NOT IN (SELECT asset_id FROM asset_copies) "
            "AND a.id NOT IN (SELECT asset_id FROM user_data WHERE hidden = 1) LIMIT 5000" % marks,
            [product, row.library_id] + list(kinds))))
    have = set(ids) | {row.id}
    return [i for i in out if i not in have]


def groups(index, ids) -> list[tuple[str, str, int]]:
    """[(subtype, what to call it, how many)] of the parts on an item's page."""
    import json
    n = dict(index.conn.execute("SELECT subtype, COUNT(*) FROM assets WHERE id IN (SELECT value FROM json_each(?)) "
                                "GROUP BY subtype", (json.dumps(list(ids)),)))
    return [(s, name, n[s]) for s, name in GROUPS if n.get(s)]


# ------------------------------------------------------------------ the rest of a character that is only a shape
_ALL_OF_IT = {"skin", "skins", "mat", "mats", "matr", "material", "materials", "maps", "all", "full", "base", "apply", "iray", "main"}
_SAYS_SKIN = {"skin", "skins", "mat", "mats", "matr", "material", "materials", "maps", "all"}
_ONE_PLACE = {"eyes", "eye", "mouth"}
_G9_PARTS = {"eyelashes", "lashes", "tear", "tears"}        # they come with Genesis 9; older lashes are items of their own


def _words(row) -> list[str]:
    return re.findall(r"[a-z]+|\d+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", _stem(row.primary_path)).lower())


def companions(index, row, picked=()) -> list:
    """What makes the shape ``row`` (see leads) the character on its picture: the shape of the head, the skin, and eyes
    and mouth when each has just one file. Without a skin when ``picked`` (ids) holds one of its materials."""
    if row.id not in (index._known(_LEADS) or ()):      # not worked out here: that takes a while in a large library
        return []
    made_for = (row.meta or {}).get("figure")           # a product can hold her for Genesis 8 and for Genesis 9
    mine = [r for r in index.rows_of(of_item(index, row)) if r.id != row.id and (r.meta or {}).get("figure") in (None, made_for)]
    who, out = _words(row), []
    if "body" in who:                                   # "Lissa Body Apply" and "Lissa Head Apply"
        def but(words, part):
            return [w for w in words if w != part and not w.isdigit()]
        out += [r for r in mine if r.subtype in _SHAPES and "head" in _words(r) and but(_words(r), "head") == but(who, "body")][:1]
    looks = [r for r in mine if r.subtype == "Material Preset"]
    if any(r.id in set(picked) for r in looks):
        return out

    def rest(r):
        """What its name says besides the character's."""
        return [w for w in _words(r) if (w not in who or w in _ALL_OF_IT) and not w.isdigit()]

    def old(r):
        return "3delight" in r.primary_path.lower()
    skins = [r for r in looks if (w := rest(r)) and set(w) <= _ALL_OF_IT and set(w) & _SAYS_SKIN]
    skins.sort(key=lambda r: (old(r), len(rest(r)), len(r.primary_path), r.primary_path))
    if skins:
        out.append(skins[0])
        for place in sorted(_ONE_PLACE | (_G9_PARTS if made_for == "Genesis 9" else set())):
            out += [r for r in looks if rest(r) == [place] and not _stem(r.primary_path)[-1:].isdigit() and r.dir == skins[0].dir]
    return out
