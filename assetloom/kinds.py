"""The other categories an item belongs to. Its own category is what the maker wrote in the file, and makers differ: an
animation is saved as a pose or as "properties", a shape as a morph, a necklace as clothing. The folder it is in, its place
in DAZ's Smart Content and its name often say what people look for it as, so it is found under those categories too."""
from __future__ import annotations

import functools
import os
import re

from . import motion

BIG = 20000                 # a library with more items than this takes seconds
_KEY = "also4"              # another number when the rules below change

_MOTION = {"Pose", "Expression", "Animation", "Properties Preset", "Shape Preset", "Morph", "Preset"}
_SHAPE = {"Shape Preset", "Morph", "Properties Preset", "Preset"}
_LOOK = {"Material Preset", "Shader Preset", "Layered Image", "Properties Preset", "Visibility Preset", "Preset"}
_THING = {"Wardrobe", "Accessory", "Prop", "Hair", "Anatomy", "Environment", "Scene", "Scene Subset", "DAZ Asset"}
_WHOLE = {"Scene", "Scene Subset", "Environment", "DAZ Asset"}
_SET_UP = {"Light", "Camera", "Render Settings", "Environment", "Scene", "Scene Subset", "Properties Preset", "Preset"}

# (category, the words for it in a folder's name, which items can be meant by it, its folder in Smart Content).
# A material in a "Hair" folder is no hair, so not every item can be everything.
RULES = tuple((kind, re.compile(r"(?<![a-z])(?:%s)(?![a-z])" % words, re.I), who, smart) for kind, words, who, smart in (
    ("Animation", r"animations?|aniblocks?", _MOTION, "animations"),
    ("Pose", r"poses?", _MOTION - {"Expression"}, "poses"),
    ("Expression", r"expressions?", _MOTION, "expressions"),
    ("Shape Preset", r"shapes?|shaping", _SHAPE, "shaping"),
    ("Morph", r"morphs?", _SHAPE, ""),
    ("Material Preset", r"materials?|mats?", _LOOK, "materials"),
    ("Shader Preset", r"shaders?", _LOOK, "shaders"),
    ("Hair", r"hairs?|hairstyles?", _THING, "hair"),
    ("Wardrobe", r"clothing|clothes|wardrobe|outfits?|shoes|footwear", _THING - _WHOLE, "wardrobe"),
    ("Accessory", r"accessory|accessories|jewell?ery", _THING, "accessories"),
    ("Anatomy", r"anatomy", _THING, "anatomy"),
    ("Prop", r"props", _THING, "props"),
    ("Environment", r"environments?", _WHOLE, "environments"),
    ("Scene", r"scenes?", _WHOLE, "scenes"),
    ("Character", r"characters?", {"Figure", "Scene", "Scene Subset", "DAZ Asset"}, "figures"),
    ("Light", r"lights?|lighting", _SET_UP, "lights"),
    ("Camera", r"cameras?", _SET_UP, "cameras"),
    ("Render Settings", r"render(?: settings?| presets?)?", _SET_UP, "render-settings"),
))
# what DAZ's own words mean, where they do not say it themselves
HINTS = {"Properties Preset": "saved slider settings of an item", "Material Preset": "colors and materials of an item",
         "Shader Preset": "a material for any object", "Layered Image": "make-up, tattoos and other layers on a texture",
         "Shape Preset": "another shape for a figure or item", "Morph": "changes the shape of a figure or item",
         "Visibility Preset": "shows or hides parts of an item", "Scene Subset": "several objects that load together",
         "dForce": "settings for cloth simulation", "Simulation": "settings for cloth simulation",
         "Wardrobe": "clothing and shoes", "Anatomy": "body parts and what goes on them", "Support": "help files of a product"}
_NAMES = {k.lower(): k for k in {*(r[0] for r in RULES), *HINTS, "Figure", "Script", "Preset"}}
# What people type for a category. Only words that mean all of it: not every accessory is "jewelry", and a "mat" is no material
_WORDS = {w: kind for kind, words in {
    "Animation": "animation animations", "Pose": "pose poses", "Expression": "expression expressions",
    "Shape Preset": "shape shapes", "Morph": "morph morphs", "Material Preset": "material materials",
    "Shader Preset": "shader shaders", "Hair": "hair hairs hairstyle hairstyles", "Wardrobe": "wardrobe clothing clothes",
    "Accessory": "accessory accessories", "Prop": "prop props", "Environment": "environment environments",
    "Scene": "scene scenes", "Character": "character characters", "Light": "light lights", "Camera": "camera cameras",
}.items() for w in words.split()}
# these belong to an item, and the list with main items only leaves them out
STYLES = ("Animation", "Pose", "Expression", "Shape Preset", "Morph", "Material Preset", "Shader Preset")
_IN_NAME = ("Animation",)               # clear enough to count in the item's own name: "Walk Animation"

# What a worn item is, by the last word of its name: many hairs, eyebrows and earrings are saved as clothing.
_JEWELRY = "necklace necklaces earring earrings bracelet bracelets anklet anklets choker chokers pendant tiara piercing piercings"
_THINGS = {w: kind for kind, words in {
    "Hair": "hair hairs hairstyle hairstyles hairdo wig wigs ponytail ponytails pigtails bangs braid braids beard beards "
            "mustache moustache goatee stubble sideburns",
    "Anatomy": "eyebrow eyebrows brow brows eyelash eyelashes lashes nipple nipples genitalia genitals teeth tongue tail "
               "horns wings nails toenails fingernails",
    "Wardrobe": "dress shirt tshirt blouse bra bras panty panties pants trousers jeans shorts skirt jacket coat hoodie "
                "sweater sweatshirt vest corset bikini thong boots shoes heels sandals sneakers stockings socks tights "
                "gloves bodysuit leotard swimsuit robe gown leggings cape cloak",
    "Accessory": _JEWELRY + " glasses sunglasses goggles headband hairband hairclip watch belt belts hat cap crown mask bag "
                 "purse handbag backpack brooch bangle bangles cuffs handcuffs",
}.items() for w in words.split()}
_JEWELRY = frozenset(_JEWELRY.split())
_ON_BODY = {"Wardrobe", "Accessory", "Hair", "Anatomy", "Prop", "Scene Subset"}
# may stand behind that word: "Dia Eyebrows Load", "Hat Genesis 8 Female"
_TAIL = frozenset("left right genesis female male apply load for new only on off up down hd base default dforce".split())
_WORD = re.compile(r"[a-z]+|\d[a-z\d.]*")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_PEOPLE = re.compile(r"(?:^|[\\/])people(?:[\\/]|$)", re.I)


@functools.lru_cache(maxsize=65536)
def _of_name(subtype: str, name: str, on_people: bool) -> str:
    """The category that the name of a worn item stands for, or ""."""
    words = _WORD.findall(_CAMEL.sub(" ", name.replace("EarRing", "Earring")).lower())
    while words and (len(words[-1]) < 3 or words[-1][0].isdigit() or words[-1] in _TAIL):
        words.pop()
    kind = _THINGS.get(words[-1], "") if words else ""
    if subtype in ("Prop", "Scene Subset") and not on_people and words and words[-1] not in _JEWELRY:
        return ""                       # a bean bag, glasses on a tray, the shoes in a shop
    if kind == "Hair" and not {"pubic", "body", "anatomical", "vellus", "leg", "arm"}.isdisjoint(words):
        return "Anatomy"
    return kind


@functools.lru_cache(maxsize=65536)
def _of_folder(subtype: str, folder: str) -> frozenset:
    out = {kind for kind, words, who, _s in RULES if kind != subtype and subtype in who and words.search(folder)}
    if "Prop" in out:                   # "Environments/Elegant Kitchen/Props/Stool" is no environment
        out.discard("Environment")
    return frozenset(out)


def also(subtype: str, folder: str, name: str = "", smart: str = "") -> frozenset:
    """The categories an item belongs to besides its own. ``folder``: where it is inside its library."""
    out = _of_folder(subtype or "", folder)
    top = (smart or "").split("/")[0].strip().lower()
    more = {kind for kind, words, who, place in RULES if kind != subtype and (
        (subtype in who or kind == "Environment" and subtype == "Prop") and place and place == top
        or kind in _IN_NAME and subtype in who and words.search(name or ""))}
    if name and subtype in _ON_BODY:
        thing = _of_name(subtype, name, bool(_PEOPLE.search(folder)))
        if thing and thing != subtype:
            more.add(thing)
    return out | more if more else out


def _work_out(index) -> dict[str, list[str]]:
    roots = {r[0]: len(r[1].rstrip("\\/")) for r in index.conn.execute("SELECT id, path FROM libraries")}
    out: dict[str, list[str]] = {}
    moves = motion.moving(index)
    for aid, lib, sub, folder, name, smart in index.conn.execute(
            "SELECT id, library_id, subtype, dir, name, json_extract(meta, '$.smart') FROM assets WHERE type = 'daz'"
            + (" AND id NOT IN (SELECT asset_id FROM asset_copies)" if index.hide_copies else "")):
        kinds = also(sub, folder[roots.get(lib, 0):], name, smart)
        for kind in kinds | {"Animation"} if aid in moves and sub != "Animation" else kinds:
            out.setdefault(kind, []).append(aid)
    from . import parts
    lead = sorted(parts.leads(index) - set(out.get("Character", ())))
    if lead:                            # "Venya 01 Apply All" is all there is of that character
        out.setdefault("Character", []).extend(lead)
    return out


def all_ids(index) -> dict[str, list[str]]:
    """{category: ids of the items that belong to it besides their own category}, kept until a scan changes something."""
    return index._cached(_KEY, lambda: _work_out(index))


def forget(index) -> None:
    """Something the categories depend on was found without a scan."""
    index._count_mem.pop(_KEY, None)
    with index.conn:
        index.conn.execute("DELETE FROM count_cache WHERE key LIKE ?", (_KEY + "|%",))


def full_name(kind: str) -> str | None:
    """The category with exactly this name, as it is written in the library. None: a part of one ("prop") or a place
    below one ("Wardrobe/Shirts")."""
    return _NAMES.get(kind.strip().lower())


def of_word(word: str) -> str | None:
    """The category a typed word stands for: "clothes" is Wardrobe."""
    return _WORDS.get(word.strip().lower())


def _ready(index) -> dict[str, list[str]]:
    """A big library is worked out in the background; until then it is as it was before the last change."""
    got = index._known(_KEY)
    if got is None:
        got = getattr(index, "_kinds_last", {}) if sum(index.counts().values()) > BIG else all_ids(index)
    index._kinds_last = got
    return got


def missing(index) -> bool:
    """Is there something to work out in the background?"""
    return index._known(_KEY) is None and sum(index.counts().values()) > BIG


def counts(index) -> dict[str, int]:
    """{category: how many items of other categories belong to it}, without those the user hid."""
    got = _ready(index)
    off = index.marked_ids("hidden")
    return {k: n for k, ids in got.items() if (n := sum(i not in off for i in ids) if off else len(ids))}


def ids_for(index, kind: str) -> list[str]:
    """Items of other categories that a filter for this one finds too."""
    got = _ready(index)
    kind = kind.strip().lower()
    out: dict = {}
    for k, ids in got.items():
        if kind == k.lower() or kind and kind not in _NAMES and kind in k.lower():
            out.update(dict.fromkeys(ids))
    return list(out)


def of_row(index, row) -> list[str]:
    """The other categories one item is found under."""
    if row.type != "daz":
        return []
    lib = index.conn.execute("SELECT path FROM libraries WHERE id = ?", (row.library_id,)).fetchone()
    root = len(lib[0].rstrip("\\/")) if lib else 0
    out = also(row.subtype, (row.dir or "")[root:], row.name, (row.meta or {}).get("smart") or "")
    if row.subtype != "Animation" and motion.of_item(index, row.id):
        out = out | {"Animation"}
    from . import parts
    if parts.is_main(row, index) and row.subtype in ("Shape Preset", "Properties Preset"):
        out = out | {"Character"}
    return sorted(out)
