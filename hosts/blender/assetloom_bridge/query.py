"""Pro Search: a small query language on top of plain-text search.

Examples
    oak floor type:material res:4k
    type:daz cat:pose author:"DAZ 3D" -sitting
    cat:wardrobe -tag:old -in:Downloads maker:meshed memory>1gb is:complete
    has:normal has:height ext:exr size>50mb
    tag:hero is:fav newer:7d added:1d used:30d is:unused note:lamp color:#a05030 rating>=4
    cat:animation length>10s length<1m
    figure:"genesis 9" product:"Toon Dino"
    fits:g8f                  (also what is made for Genesis 8.1 Female, or for Genesis 8 without saying who)
    coll:"Client X" in:Downloads
    like:"Red Dress"          (after "Find items that look like this")

    bikini or swimsuit figure:g9        black|white dress        tag:hero,villain

"or" (or |) between two words finds items with either. Free words are AND-ed and prefix-matched; "quoted words" match as a phrase;
-word excludes, and so does - before a filter. Unknown key:value pairs are treated as plain words.

hosts/blender/assetloom_bridge/query.py is an exact copy of this file.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

from .spelling import wearable_by

TYPE_ALIASES = {
    "material": "material", "materials": "material", "mat": "material", "tex": "material",
    "texture": "material", "textures": "material", "pbr": "material",
    "model": "model", "models": "model", "mesh": "model", "3d": "model",
    "hdri": "hdri", "hdr": "hdri", "hdris": "hdri", "env": "hdri",
    "video": "video", "videos": "video", "clip": "video", "clips": "video", "movie": "video",
    "gif": "video", "animation": "video",
    "daz": "daz", "duf": "daz", "poser": "poser",
    "image": "image", "images": "image", "img": "image", "map": "image", "decal": "image",
}
NAMED_COLORS = {
    "red": (200, 40, 40), "orange": (230, 130, 40), "yellow": (230, 210, 60),
    "green": (60, 160, 60), "teal": (40, 150, 150), "blue": (50, 90, 200),
    "purple": (130, 60, 170), "pink": (230, 120, 170), "brown": (120, 80, 50),
    "beige": (210, 190, 150), "white": (235, 235, 235), "grey": (128, 128, 128),
    "gray": (128, 128, 128), "black": (20, 20, 20),
}
_SIZE_RE = re.compile(r"^size([<>]=?)(\d+(?:\.\d+)?)(b|kb|mb|gb|tb)?$", re.I)
_UNITS = {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}
_LENGTH_RE = re.compile(r"^(?:length|duration)([<>])=?(\d+(?:\.\d+)?)(s|sec|m|min)?$")
_MEMORY_RE = re.compile(r"^(?:memory|gpu|vram)([<>])=?(\d+(?:\.\d+)?)(mb|gb)?$")
_COLON_RE = re.compile(r"^(-?(?:size|length|duration|rating|stars?|memory|gpu|vram)):(?=[<>])", re.I)      # size:>50mb
_AGE_RE = re.compile(r"^(\d+)([hdwmy])$")
_AGE_S = {"h": 3600, "d": 86400, "w": 7 * 86400, "m": 30 * 86400, "y": 365 * 86400}


@dataclass
class Query:
    words: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    either: list[list[str]] = field(default_factory=list)      # one of each group must match
    exclude: list[str] = field(default_factory=list)
    without: list[str] = field(default_factory=list)       # filters whose items are left out: -cat:pose
    types: list[str] = field(default_factory=list)
    subtypes: list[str] = field(default_factory=list)
    exts: list[str] = field(default_factory=list)
    resolutions: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    makers: list[str] = field(default_factory=list)        # author, store or the maker's folder
    paths: list[str] = field(default_factory=list)
    has_maps: list[str] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)
    min_size: int | None = None
    max_size: int | None = None
    min_length: float | None = None    # seconds that an animation lasts
    max_length: float | None = None
    min_memory: int | None = None      # graphics memory that the pictures of a DAZ item take in a render
    max_memory: int | None = None
    adult: str | None = None           # "only" or "hide"
    missing: str | None = None         # "only": files are missing, "complete"
    newer_than: int | None = None      # seconds
    older_than: int | None = None
    added_within: int | None = None    # seconds since it was first seen in the library
    favorite: bool = False
    unused: bool = False               # never sent to Blender or DAZ Studio from AssetLoom
    used_within: int | None = None     # seconds since it was last sent
    notes: list[str] = field(default_factory=list)
    min_rating: int = 0
    figures: list[str] = field(default_factory=list)
    fits: list[list[str]] = field(default_factory=list)    # fits:g8f, the figures whose things it can wear
    products: list[str] = field(default_factory=list)
    stores: list[str] = field(default_factory=list)
    smarts: list[str] = field(default_factory=list)     # Smart Content category paths
    picked: bool = False               # is:picked, the items the window put in Index.picked
    hidden: bool = False               # is:hidden, items taken out of the library view by the user
    copies: bool | None = None         # is:copy -> True, -is:copy -> False
    genders: list[str] = field(default_factory=list)
    tileable: bool | None = None
    works_with: str | None = None
    color: tuple[int, int, int] | None = None
    like: str = ""                     # the name of an item whose look-alikes were searched
    errors: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return self == Query()


def parse_color(v: str) -> tuple[int, int, int] | None:
    v = v.strip().lower()
    if v in NAMED_COLORS:
        return NAMED_COLORS[v]
    m = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", v)
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _alternatives(parts: list[str], quoted: set[str], q: Query) -> list[str]:
    """Moves "a or b" and "a|b" to q.either; returns the parts that are left."""
    def plain(p):
        return p in quoted or not (p.startswith("-") or ":" in p or _SIZE_RE.match(p) or _LENGTH_RE.match(p.lower()) or
                                   _MEMORY_RE.match(p.lower()) or
                                   re.match(r"^(?:rating|stars?)>", p, re.I))

    out: list[str] = []
    group: list[str] | None = None      # the alternatives that end right before this part
    i = 0
    while i < len(parts):
        p = parts[i]
        if p.lower() in ("or", "|") and p not in quoted and i:
            if i + 1 == len(parts):     # "bikini or" while the next word is still to be typed
                break
            nxt = parts[i + 1]
            if plain(nxt) and (group is not None or (out and plain(out[-1]))):
                if group is None:
                    group = [out.pop()]
                    q.either.append(group)
                group += [x for x in (nxt.split("|") if nxt not in quoted else [nxt]) if x]
                i += 2
                continue
        group = None
        some = [x for x in p.split("|") if x] if "|" in p and plain(p) and p not in quoted else []
        if len(some) > 1:
            group = some
            q.either.append(group)
        else:
            out.append(some[0] if some else p)
        i += 1
    return out


def parse(text: str) -> Query:
    q = Query()
    text = (text or "").strip()
    if not text:
        return q
    try:
        lex = shlex.shlex(text, posix=True)
        lex.whitespace_split = True
        lex.quotes = '"'
        lex.commenters = ""
        parts = list(lex)
    except ValueError:            # unbalanced quote
        parts = text.replace('"', " ").split()
    # shlex drops the quotes; find which parts were quoted to treat them as phrases
    quoted = set(re.findall(r'(?<![:\w])"([^"]+)"', text))
    parts = _alternatives(parts, quoted, q)
    for raw in parts:
        tok = raw.strip()
        if not tok:
            continue
        if tok not in quoted:
            tok = _COLON_RE.sub(r"\1", tok)
        low = tok.lower()
        if tok in quoted and re.search(r"\w", tok):          # one word as well: "sofa" is not a couch
            q.phrases.append(tok)
            continue
        if low in ("is:fav", "is:favorite", "fav", "is:favourite"):
            q.favorite = True
            continue
        if low in ("is:unused", "is:new", "used:never"):
            q.unused = True
            continue
        if low == "is:picked":
            q.picked = True
            continue
        if low == "is:hidden":
            q.hidden = True
            continue
        if low in ("has:note", "is:noted"):
            q.notes.append("")
            continue
        if low in ("is:adult", "is:18+", "-is:adult", "-is:18+"):
            q.adult = "hide" if low.startswith("-") else "only"
            continue
        if low in ("is:missing", "has:missing", "-is:complete"):
            q.missing = "only"
            continue
        if low in ("is:complete", "-is:missing", "-has:missing"):
            q.missing = "complete"
            continue
        if low in ("is:tileable", "is:seamless", "tiling:yes", "tileable", "seamless"):
            q.tileable = True
            continue
        if low in ("is:copy", "is:duplicate", "is:copies"):
            q.copies = True
            continue
        if low in ("-is:copy", "-is:duplicate", "is:original"):
            q.copies = False
            continue
        if low in ("-is:tileable", "-tileable", "tiling:no", "is:not-tileable"):
            q.tileable = False
            continue
        rm = re.match(r"^(?:rating|stars?)(?:>=|:|>)([0-5])$", low)
        if rm:
            q.min_rating = int(rm.group(1)) + (1 if ">" in low and ">=" not in low else 0)
            continue
        m = _SIZE_RE.match(low)
        if m:
            n = float(m.group(2)) * _UNITS[(m.group(3) or "mb")]
            if m.group(1).startswith(">"):
                q.min_size = int(n)
            else:
                q.max_size = int(n)
            continue
        m = _LENGTH_RE.match(low)
        if m:
            n = float(m.group(2)) * (60 if (m.group(3) or "s").startswith("m") else 1)
            if m.group(1) == ">":
                q.min_length = n
            else:
                q.max_length = n
            continue
        m = _MEMORY_RE.match(low)
        if m:
            n = int(float(m.group(2)) * _UNITS[m.group(3) or "mb"])
            if m.group(1) == ">":
                q.min_memory = n
            else:
                q.max_memory = n
            continue
        if low.startswith("-") and len(low) > 1:
            key, _, val = tok[1:].partition(":")
            inner = '%s:"%s"' % (key, val) if val else tok[1:]
            got = parse(inner)
            if got.errors:
                q.errors += got.errors
            elif got.words or got.phrases or got.either or got.exclude:     # no filter: just a word
                q.exclude.append(tok[1:])
            elif not got.empty:
                q.without.append(inner)
            continue
        if ":" in tok and not tok.startswith(":"):
            key, _, val = tok.partition(":")
            key = key.lower()
            if not val:
                q.words.append(key)
                continue
            if key in ("type", "t"):
                t = TYPE_ALIASES.get(val.lower())
                if t:
                    q.types.append(t)
                else:                           # type:prop, type:dress: a DAZ category
                    q.subtypes.append(val)
            elif key in ("for", "app", "works"):
                v = val.lower().replace("-", "_")
                v = {"b": "blender", "d": "daz", "dazstudio": "daz"}.get(v, v)
                if v in ("blender", "daz", "blender_only", "daz_only"):
                    q.works_with = v
                else:
                    q.errors.append("for: takes blender, daz, blender-only or daz-only")
            elif key in ("fits", "fit") and wearable_by(val):
                q.fits.append(wearable_by(val))
            elif key in ("figure", "fig", "fits", "fit"):
                q.figures.append(val)
            elif key in ("product", "prod", "sku"):
                q.products.append(val)
            elif key in ("gender", "sex"):
                v = val.lower()
                q.genders.append({"f": "female", "m": "male", "woman": "female", "man": "male"}.get(v, v))
            elif key in ("smart", "smartcontent"):
                q.smarts.append(val.strip("/"))
            elif key in ("store", "shop"):
                q.stores.append(val)
            elif key in ("maker", "vendor"):
                q.makers.append(val)
            elif key in ("cat", "category", "kind"):
                q.subtypes.append(val)
            elif key in ("ext", "format", "fmt"):
                q.exts.append(val.lower() if val.startswith(".") else "." + val.lower())
            elif key in ("res", "resolution"):
                q.resolutions.append(val.upper())
            elif key == "tag":
                q.tags.append(val)
            elif key in ("note", "notes"):
                q.notes.append(val)
            elif key in ("author", "by", "artist"):
                q.authors.append(val)
            elif key in ("in", "path", "folder"):
                q.paths.append(val)
            elif key in ("has", "map"):
                q.has_maps.append(_canonical_map(val))
            elif key in ("coll", "collection"):
                q.collections.append(val)
            elif key in ("newer", "older", "added", "used"):
                am = _AGE_RE.match(val.lower())
                if am:
                    secs = int(am.group(1)) * _AGE_S[am.group(2)]
                    if key == "newer":
                        q.newer_than = secs
                    elif key == "used":
                        q.used_within = secs
                    elif key == "added":
                        q.added_within = secs
                    else:
                        q.older_than = secs
                else:
                    q.errors.append("use e.g. newer:7d")
            elif key in ("like", "looks"):
                q.like = val
            elif key in ("color", "colour"):
                c = parse_color(val)
                if c:
                    q.color = c
                else:
                    q.errors.append("unknown color '%s'" % val)
            else:
                q.words.append(tok)
            continue
        q.words.append(tok)
    return q


def _canonical_map(v: str) -> str:
    try:
        from .classify import _TOKEN_TO_MAP
    except ImportError:         # the copy in the Blender add-on
        return v.lower()
    return _TOKEN_TO_MAP.get(v.lower().replace("_", ""), v.lower())


def fts_terms(words: list[str]) -> list[str]:
    out = []
    for w in words:
        for t in re.split(r"[^\w]+", w, flags=re.U):
            if t:
                out.append('"%s"*' % t.replace('"', ""))
    return out
