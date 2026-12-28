"""An outfit put together from the library: hair, clothing and shoes that fit a person, for ideas."""
from __future__ import annotations

import random
import re
from collections import defaultdict

from . import dazfile

_SHOES = re.compile(r"\b(shoes?|boots?|heels?|sandals?|sneakers?|pumps?|stilettos?|loafers?|slippers?)\b", re.I)
_WHOLE = re.compile(r"^!|\b(all|set|complete|wearables?|wear preset)\b|(outfit|full)\b", re.I)
_SMALL = re.compile(r"\b(gloves?|hat|cap|belt|socks?|stockings?|pantyhose|garters?|choker|necklace|earrings?|bracelets?|rings?|"
                    r"mask|glasses|scarf|tie|bag|collar|harness|bows?|ribbons?|nails?|straps?|watch|chain|add ?ons?)\b", re.I)
_NOT_WORN = re.compile(r"\b(props?|hung|hanging|floor|helper|dummy|towels?|ropes?|tape|pearls|access?or(y|ies)|broken|damaged)\b", re.I)
_NOT_HAIR = re.compile(r"\b(cap|skullcap|hairpins?|clips?|bands?|pins?|bows?|ribbons?|decorations?|ornaments?|glasses|add ?ons?|beard|brows?|"
                       r"eyebrows?|lashes|eyelashes|mustache|moustache|stubble|body|pubic|bush|chest|scalp)\b", re.I)
_GARMENTS = {                # what covers the same place: only one of each goes on
    "whole": "dress suit bodysuit jumpsuit romper overalls catsuit gown nightdress nightgown robe kimono lingerie swimsuit monokini "
             "teddy leotard uniform onesie babydoll chemise swimwear",
    "top": "top shirt tshirt blouse sweater hoodie tee tank halter bra corset bustier bralette pullover turtleneck cardigan vest camisole",
    "bottom": "bottom bottoms pants jeans shorts skirt leggings panties panty thong thongs briefs boxers trousers bikini tights miniskirt",
    "over": "jacket coat blazer cape cloak bolero"}
_KIND = {w: kind for kind, words in _GARMENTS.items() for w in words.split()}
_SIDE = re.compile(r"\b(left|right|l|r)\b", re.I)
POSES = 'fits:"%s" cat:pose standing or stand or walking or walk or catwalk'       # needs no chair, bed or wall
_ON_FEET = re.compile(r"\b(standing|stand|walking|walk|catwalk)\b", re.I)
_PART = re.compile(r"\b(top|btm|bottom|upper|lower|half|part(ial)?s?|[lr]?(arms?|legs?|hands?|h)|feet|foot|eyes?|head|neck|face|torso|"
                   r"fingers?|zero|default|reset|hair|skirt|dress|drapes?)\b", re.I)
_NOT_ALONE = re.compile(r"\b(couples?|partners?|duo|trio|group|sex\w*|kinky|nsfw|with|holding|props?|leaning|wall|pole|stairs?|bar|bike|"
                        r"horse|car|broom|umbrella|phone|gun|rifle|pistol|sword|weapons?|guitar|clothing|tied|bondage|trapped|"
                        r"on|at|table|chair|laptop|tablet|backpack|towel|motorcycle|proposal|knees?|kneeling|bent|"
                        r"animations?|injured|skating|expecting|pregnant|predator|victim|wrestling|femdom|headscissors|stroking|"
                        r"contortion|splits?|elbow|forearm|writing|signing|drinking|wands?|headset|jacking|bj|hj|unlocker|hint|sub|dom|male & male|female & female)\b", re.I)
_LEG = re.compile(r"^(l|r|l_|r_)(thigh|thighbend)$", re.I)
_ARM = re.compile(r"^(l|r|l_|r_)(upperarm|shldr|shldrbend)$", re.I)
SITS = -25               # cm: with the hip this far below where it is when the person stands, it does not stand
MANY = 6                 # more things than this in one folder: parts to choose from, not one outfit


def _parts(path: str) -> list[str]:
    return path.replace("\\", "/").lower().split("/")


def sex(path: str) -> str:
    """"f" or "m" when a folder says for whom it is."""
    words = set(re.findall(r"[a-z]+", " ".join(_parts(path)[:-1])))
    return "f" if "female" in words else "m" if "male" in words else ""


def folders(rows, under: str) -> dict[str, list]:
    """{folder: the things in it}, only of those that lie under a folder with this name (Clothing, Hair)."""
    out = defaultdict(list)
    for r in rows:
        p = _parts(r.primary_path)
        if any(x.startswith(under) for x in p[:-1]) and not any("anatomy" in x or "toon" in x for x in p) \
                and not _NOT_WORN.search(r.name):
            out["/".join(p[:-1])].append(r)
    return dict(out)


def garment(name: str) -> str:
    """"top", "bottom", "whole" or "over", by the last word that says it ("Bikini Top" is a top)."""
    return next((_KIND[w] for w in reversed(re.findall(r"[a-z]+", name.lower())) if w in _KIND), "")


def together(rows) -> list:
    """Of the things in one folder those that go on at the same time: one top, one bottom or one dress, and the small things."""
    rows = sorted(rows, key=lambda r: (len(r.name), r.name))
    small = [r for r in rows if _SMALL.search(r.name)]
    by_kind = {}
    for r in rows:
        if r not in small and not is_shoe(r):
            by_kind.setdefault(garment(r.name), r)
    if "whole" in by_kind:
        by_kind.pop("top", None), by_kind.pop("bottom", None)
    if len(by_kind) > 1:
        by_kind.pop("", None)                   # no word that says what it is, next to things that do
    return list(by_kind.values()) + (small if by_kind else []) + pair([r for r in rows if is_shoe(r)])


def pair(rows, rng=None) -> list:
    """One pair of shoes: a left one brings the right one along."""
    if not rows:
        return []
    one = rng.choice(rows) if rng else rows[0]

    def bare(r):
        return _SIDE.sub("", r.name).lower()
    return [r for r in rows if bare(r) == bare(one)][:2] if _SIDE.search(one.name) else [one]


def clothing_sets(rows) -> list[tuple[list, bool]]:
    """[(what to put on together, whether shoes are part of it)], one for each folder that holds something to wear."""
    out = []
    for some in folders(rows, "cloth").values():
        shoes = any(is_shoe(r) for r in some)
        whole = [r for r in some if _WHOLE.search(r.name) and ("!" in r.name or not (
            is_shoe(r) or _SMALL.search(r.name) or garment(r.name)))]
        if len(some) > 1 and whole:
            out.append(([min(whole, key=lambda r: ("!" not in r.name, len(r.name)))], shoes))
        elif len(some) <= MANY and any(map(is_clothing, some)):
            out.append((together(some), shoes))
    return out


def shoes(rows) -> list[list]:
    return [good for some in folders(rows, "cloth").values()
            if (good := [r for r in some if is_shoe(r) and not _SMALL.search(r.name)]) and len(good) <= MANY]


def hairs(rows) -> list[list]:
    return [good for some in folders(rows, "hair").values()
            if (good := [r for r in some if not _NOT_HAIR.search(r.name)]) and len(good) <= MANY]


def one_color(pieces, looks: dict, worn=(), rng=random) -> dict:
    """{id of a piece: a look for it}, one of ``looks`` ({id: [looks]}) that it does not have on. Pieces from one folder
    get the same color where they have it: "Top Red" goes with "Skirt Red"."""
    def says(look, piece):
        return set(re.findall(r"[a-z]+|\d+", look.name.lower())) - set(re.findall(r"[a-z]+|\d+", piece.name.lower()))
    out, before = {}, defaultdict(set)              # {folder: what the names of the looks for it say}
    for p in pieces:
        choice = [c for c in looks.get(p.id, ()) if c.id not in worn]
        if not choice:
            continue
        like = {c.id: len(says(c, p) & before[place(p)]) for c in choice}
        new = out[p.id] = rng.choice([c for c in choice if like[c.id] == max(like.values())])
        if not before[place(p)]:
            before[place(p)] = says(new, p)
    return out


def _words(path: str) -> str:
    """The folders below the figure's and the name, as words: "Poses/V/02 Top/Top 5" is " v 02 top top 5"."""
    p = _parts(path)
    at = max((i for i, x in enumerate(p) if x.startswith("genesis")), default=len(p) - 3)
    return re.sub(r"[^a-z0-9&]+", " ", " ".join(p[at + 1:]).removesuffix(".duf"))


def pose_for(path: str) -> str:
    """"f" or "m" when a folder or the name says for whom a pose is, "both" for one of two people."""
    words = set(re.findall(r"[a-z0-9]+", path.lower()))
    f = bool(words & {"female", "feminine", "g9f", "g8f", "g3f", "women", "woman", "victoria", "v9", "v8"})
    m = bool(words & {"male", "masculine", "gentlemanly", "g9m", "g8m", "g3m", "men", "man", "michael", "m9", "m8"})
    return "both" if f and m else "f" if f else "m" if m else ""


def poses(rows, who: str = "") -> list[list]:
    """The poses of the whole body in which someone stands or walks alone, one list for each folder."""
    out = defaultdict(list)
    for r in rows:
        words = _words(r.primary_path)
        if r.subtype == "Pose" and "toon" not in r.primary_path.lower() and _ON_FEET.search(words) and not _PART.search(words) and not _NOT_ALONE.search(words) \
                and pose_for(r.primary_path) in ("", who or "f", who or "m"):
            out[place(r)].append(r)
    return list(out.values())


def on_feet(path: str) -> bool:
    """Whether the file really poses arms and legs, and leaves the hip high enough to stand, without moving."""
    data = dazfile.load_json(path)
    scene = data.get("scene") if isinstance(data, dict) else None
    legs, arms = set(), set()
    for a in (scene.get("animations") if isinstance(scene, dict) else None) or []:
        url = str(a.get("url") or "") if isinstance(a, dict) else ""
        bone, _, what = url.partition("@selection")[2].partition(":")
        bone = bone.strip("/").rsplit("/", 1)[-1]
        legs.update([bone.lower()] if _LEG.match(bone) else [])
        arms.update([bone.lower()] if _ARM.match(bone) else [])
        if bone.lower() in ("hip", "") and "translation/y" in what:
            keys = a.get("keys") or []
            if len(keys) > 1:
                return False                    # it moves
            if keys and isinstance(keys[0], list) and len(keys[0]) > 1 and isinstance(keys[0][1], (int, float)) and keys[0][1] < SITS:
                return False
    return len(legs) == 2 and len(arms) == 2


def some_poses(rows, who: str = "", most: int = 24, rng=random) -> list:
    """Up to ``most`` poses to choose from, from as many folders as possible. Reads their files."""
    packs, out = poses(rows, who), []
    for p in packs:
        rng.shuffle(p)
    rng.shuffle(packs)
    for _ in range(most * 2):                   # a file that can't be read or does not fit costs one try
        if not packs or len(out) >= most:
            break
        pack = packs.pop(0)
        r = pack.pop()
        if pack:
            packs.append(pack)
        if on_feet(r.primary_path):
            out.append(r)
    return out


def is_shoe(row) -> bool:
    return bool(_SHOES.search(row.name))


def is_clothing(row) -> bool:
    return not is_shoe(row) and not _SMALL.search(row.name)


def place(row) -> str:
    """The folder it is in."""
    return "/".join(_parts(row.primary_path)[:-1])


class Pool:
    """What there is for one Genesis model."""

    def __init__(self, clothing, hair, who: str = "", poses=()):
        def ok(r):
            return not who or sex(r.primary_path) in ("", who)
        clothing = [r for r in clothing if ok(r)]
        self.sets, self.shoes = clothing_sets(clothing), shoes(clothing)
        self.only = {k: [s for s, _shod in self.sets if {garment(r.name) for r in s if not is_shoe(r)} == {k}] for k in ("top", "bottom")}
        self.hair = hairs([r for r in hair if ok(r)])
        self.poses = list(poses)

    def pick(self, need: set, rng=random) -> list:
        """One idea: ``need`` holds which of "hair", "clothing", "shoes" and "pose" are wanted."""
        got, shod = [], False
        if "hair" in need and self.hair:
            got.append(rng.choice(rng.choice(self.hair)))
        if "clothing" in need and self.sets:
            some, shod = rng.choice(self.sets)
            for has, lacks in (("top", "bottom"), ("bottom", "top")):       # a skirt alone gets a top from another product
                if some in self.only[has] and self.only[lacks]:
                    some = some + [r for r in rng.choice(self.only[lacks]) if garment(r.name) == lacks]
            got += [r for r in some if "shoes" in need or not is_shoe(r)]
        if "shoes" in need and not shod and self.shoes:
            got += pair(rng.choice(self.shoes), rng)
        if "pose" in need and self.poses:
            got.append(rng.choice(self.poses))
        return got
