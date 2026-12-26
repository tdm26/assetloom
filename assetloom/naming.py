"""Names for items whose file name says nothing by itself.

``Hx Shorts 3 G8/Materials/01.duf`` is "01" in the folder it came in, where everybody can see what
it belongs to. In a list of a whole library it has to be "Hx Shorts 3 G8 01". Only the name that
AssetLoom shows and searches changes, never a file."""
from __future__ import annotations

import functools
import re

# What an item is or looks like, but not which product it is
_KINDS = set("""a an and of the for to in on with no not or all by
    mat mats material materials shader shaders iray 3delight 3dl delight uber pbr preset presets option options
    pose poses base default original basic new old set sets style styles color colors colour colours col tone tones
    texture textures tex map maps skin skins makeup makeups make up mu lie layered image overlay decal pattern patterns
    morph morphs shape shapes fbm pbm expression expressions apply remove reset zero restore clear on off hide show
    left right l r f m b g both front back upper lower mirror mirrored male female man woman girl boy
    full partial half part parts piece pieces version ver v variation variations var variant type extra extras bonus
    scene scenes render settings light lights camera cameras cam subset subsets prop props item items
    character characters clothing clothes wardrobe hair hairs outfit outfits accessory accessories anatomy footwear
    people poses animation animations aniblock aniblocks utilities utility scripts script tools hierarchical wearable
    wearables fit fits simulation dforce sim hd sd opacity glossy gloss matte wet dry shiny
    stand standing sit sitting kneel kneeling lying lay laying walk walking run running
    library runtime libraries content my daz 3d studio environments environment vehicles animals
    builder originals""".split())
_COLORS = set("""black white red green blue yellow orange purple pink brown grey gray gold golden silver beige cream teal
    cyan magenta violet lavender turquoise navy burgundy maroon olive tan ivory charcoal copper bronze lilac mint peach
    coral rose dark light pale bright deep blonde blond brunette auburn ginger platinum multi rainbow leather denim
    lace cotton silk satin velvet metal metallic latex fabric plain""".split())
_PARTS = set("""top tops bottom bottoms shirt tshirt tee blouse bra bras panty panties thong brief briefs underwear bikini
    dress dresses skirt skirts pant pants shorts short jeans trousers legging leggings jacket coat vest corset
    bodysuit suit sock socks stocking stockings shoe shoes boot boots heel heels sandal sandals sneaker sneakers sole
    glove gloves hat cap belt buckle strap straps necklace earring earrings ring rings bracelet choker collar
    glasses sunglasses bag eye eyes eyebrow eyebrows brow brows eyelash eyelashes lash lashes lip lips nail nails
    fingernails toenails toe toes finger fingers face head body arm arms leg legs hand hands foot feet torso chest
    blush eyeliner liner eyeshadow shadow teeth tongue iris sclera pupil cornea tattoo tattoos freckles
    sleeve sleeves button buttons zipper bow ribbon trim cloth sheet cushion pillow frame lens lenses""".split())
_FIGURE = re.compile(r"(?i)^(g\d+(f|m)?|gf|gm|g8\.?1[fm]?|g3[fm]|genesis|genesis\d*|v\d+|m\d+|victoria|michael|gen\d+|aiko|dawn|dusk)$")
_WORD = re.compile(r"[A-Za-z0-9]+")
_ORGANIZER = re.compile(r"(?i)[\s_\-]*folders?\s*\d*$")


@functools.lru_cache(maxsize=65536)
def _says_nothing(name: str) -> bool:
    """Only numbers, single letters, kinds of things, colours and parts of an outfit or a body."""
    for w in _WORD.findall(name.replace("_", " ")):
        w = w.lower()
        base = w.strip("0123456789")
        if len(base) <= 1 or base in _KINDS or base in _COLORS or base in _PARTS or w in _KINDS or _FIGURE.match(w):
            continue
        return False
    return True


@functools.lru_cache(maxsize=65536)
def _only_kinds(name: str) -> bool:
    """A folder such as "Materials", "02 Iray" or "Eye Colors"; "Shirt" is worth keeping in a name."""
    return all(len(b) <= 1 or b in _KINDS or b in _COLORS or w.lower() in _KINDS or bool(_FIGURE.match(w))
               for w in _WORD.findall(name.replace("_", " ")) for b in [w.lower().strip("0123456789")])


def says_only_kinds(name: str) -> bool:
    return _only_kinds(name)


def _described_part(folder: str) -> bool:
    """"Leather Jacket" is a product, "Jacket" and "02 Jacket" are parts of one."""
    words = [w.lower() for w in _WORD.findall(folder.replace("_", " "))]
    return any(w in _COLORS for w in words) and any(w in _PARTS for w in words) and \
        all(w in _COLORS or w in _PARTS for w in words)


def tidy(folder: str) -> str:
    return " ".join(folder.replace("_", " ").strip(" !-.@#~").split())


@functools.lru_cache(maxsize=16384)
def owner(folders: tuple[str, ...], makers: frozenset = frozenset(), common: frozenset = frozenset()) -> str:
    """The product or item that a folder belongs to, from the folder names (top first), or "". ``makers``: names
    (lower case) that are not products but the people who made them; ``common``: see common_folders."""
    part, loose = "", ""                     # stops at a maker, or at a folder the user made to sort products
    for f in reversed(folders):
        if _ORGANIZER.search(f) or f.lower() in makers and not _says_nothing(f):
            break
        if f.lower() in common:
            continue
        if not _says_nothing(f) or _described_part(f):
            whole = tidy(f)
            if set(part.lower().split()) <= set(whole.lower().split()) and not re.search(r"\d", part):
                part = ""                    # "Hx Micro Bikini/Materials/Bikini/01"
            return (whole + " " + part).strip()
        if not _only_kinds(f):
            loose = tidy(f)
            part = part or loose             # "Hailey Outfit/Shirt/Materials/01"
    return loose                             # nothing better: "G8M T-Shirt"


def common_folders(folders, makers: frozenset = frozenset(), least: int = 5) -> frozenset:
    """Folder names (lower case) that many products use, so they say nothing about whose folder it is: "Render
    Lighting" is in every character of one maker. ``folders``: every folder of a library, as tuples of names."""
    common: frozenset = frozenset()
    for _again in range(2):             # "Dye Colors/Step2 Tip Colors": once "Dye Colors" is known, the folder in it
        seen: dict[str, set] = {}
        done = set()
        for path in folders:
            above = ""
            for i, f in enumerate(path):
                low = f.lower()
                if low in makers or _ORGANIZER.search(f) or _says_nothing(f):
                    continue
                if above and path[:i + 1] not in done:
                    done.add(path[:i + 1])
                    seen.setdefault(low, set()).add(above)
                if low not in common:
                    above = low
        common = frozenset(f for f, products in seen.items() if len(products) >= least)
    return common


def common_names(items, least: int = 4) -> frozenset:
    """Names (lower case) that items of many products have: "OutfitFull", "Mouth". ``items``: (name, product) pairs."""
    seen: dict[str, set] = {}
    for name, product in items:
        if product:
            seen.setdefault(name.lower(), set()).add(product.lower())
    return frozenset(n for n, products in seen.items() if len(products) >= least)


def names_a_figure(name: str) -> bool:
    """"Genesis 9", "Victoria 8", "Genesis 8.1 Female": the figure itself needs nothing in front."""
    words = [w.lower() for w in _WORD.findall(name.replace("_", " "))]
    return any(_FIGURE.match(w) for w in words) and \
        all(_FIGURE.match(w) or w.isdigit() or w in ("male", "female", "basic", "base") for w in words)


def full_name(name: str, folders, fits: str = "", product: str = "", makers: frozenset = frozenset(),
              preset: bool = True, common: frozenset = frozenset(), known: frozenset = frozenset()) -> str:
    """``name``, with what it belongs to in front when it says nothing by itself. ``fits``: the item it
    was made for; ``product``: from DAZ's own product data; ``preset``: a colour, pose... rather than the item itself.
    ``common``: folders, and ``known``: names, that many products have."""
    if not _says_nothing(name) and name.lower() not in known:
        return name
    if not _says_nothing(name):         # "Mouth" of many products: the folder tells best which one
        own = owner(tuple(folders), makers, common)
        if product and own[:1].isdigit() and product.lower() not in own.lower():
            own = product + " " + own       # "Blow 60/02 Transition"
        fits, product = own or product or fits, ""
    own = next((x for x in (fits if not _says_nothing(fits) else "",
                            owner(tuple(folders), makers, common), product,
                            owner(tuple(folders), common=common) if preset and makers else "") if x), "")
    if not own:
        return name
    # "Cool Top" + "Top 03" is "Cool Top 03"
    have, words = {w.lower() for w in re.findall(r"\w+", own)}, name.split()
    if all(w.lower() in have and not re.search(r"\d", w) for w in words):
        return own                           # "Night Shorts/Shorts.duf"
    while len(words) > 1 and words[0].lower() in have and not words[0].isdigit():
        words.pop(0)
    return own + " " + " ".join(words)
