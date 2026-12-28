"""Forgiving search: product names are spelled in many ways ("Sci-Fi", "SciFi", "Sci Fi",
"swimsuit" and "swim suit", "boot" and "boots"), and people mistype. Makers also use other words for
the same thing ("sofa" and "couch").

``expand`` turns typed words into a search that accepts the usual spellings. ``correct`` is
only asked when nothing was found: it looks for the closest words the library really has."""
from __future__ import annotations

import re

_SPLIT = re.compile(r"[^\w]+|_+", re.U)


def _parts(word: str) -> list[str]:
    return [t for t in _SPLIT.split(word) if t]


def singular(word: str) -> str:
    """'boots' -> 'boot', 'bodies' -> 'body', 'dresses' -> 'dress'. '' when there is none."""
    w = word.lower()
    if len(w) < 4 or not w.endswith("s") or w.endswith(("ss", "us", "is")):
        return ""
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "shes", "ches", "xes", "zes")):
        return w[:-2]
    return w[:-1]


_PIECE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_ONE_WORD = {"dforce", "3delight", "assetloom"}


def pieces(word: str) -> list[str]:
    """"AubreyHeadApply" -> ["Aubrey", "Head", "Apply"]"""
    return _PIECE.findall(word)


def apart(name: str, folder: str = "") -> str:
    """The words that a maker wrote together: "FSD_GoldBikini", "SYbedCouch" -> "Gold Bikini", "SY bed Couch".
    The search finds words by how they begin, so nobody finds these as a bikini or a couch. ``folder``: the whole
    path, its last part is looked at as well. '' when nothing is hidden that way."""
    seen = [t.lower() for t in _SPLIT.split(name + " " + folder) if t]
    out = []
    for t in _parts(name) + _parts(re.split(r"[\\/]", folder.rstrip("\\/"))[-1]):
        some = pieces(t)
        if len(some) > 1 and t.lower() not in _ONE_WORD and any(
                len(p) > 2 and p.isalpha() and not any(s.startswith(p.lower()) for s in seen) for p in some):
            text = " ".join(some)
            if text not in out:
                out.append(text)
    return " ".join(out)


# Words for the same thing: each finds all of its group
_SAME = [g.split(",") for g in (
    "gray,grey", "armor,armour", "jewelry,jewellery", "color,colour", "sofa,couch,settee", "purse,handbag", "trousers,pants",
    "phone,smartphone,cellphone,cell phone,mobile phone", "glasses,eyeglasses,spectacles", "lashes,eyelashes",
    "hoodie,hoody", "automobile,car", "theater,theatre", "axe,ax", "mustache,moustache",
    "pajamas,pyjamas,pjs", "panties,knickers", "tshirt,t shirt,tee shirt", "pantyhose,tights",
    "seated,sitting", "makeup,make up", "airplane,aeroplane", "motorcycle,motorbike", "refrigerator,fridge",
    "television,tv", "restroom,toilet",
    "christmas,xmas", "sneakers,trainers", "swimsuit,bathing suit,bathsuit", "earrings,ear rings",
    "ripped jeans,torn jeans,distressed jeans", "stockings,thigh highs", "braids,plaits", "backpack,rucksack",
    "sweater,jumper,pullover", "sweatpants,joggers,track pants", "nightgown,nightie,nightdress,negligee",
    "romper,playsuit", "bicycle,bike", "lying,laying", "bra,brassiere", "blonde,blond")]
# Kinds of something: "gun" finds pistols, but "pistol" does not find every gun
_KINDS = {k: v.split(",") for k, v in {
    "gun": "pistol,revolver,rifle,shotgun,handgun", "necklace": "choker,pendant", "swimwear": "swimsuit,bikini",
    "underwear": "panties,bra,thong", "bag": "handbag,backpack,purse", "dress": "gown,sundress,minidress",
    "vehicle": "car,truck,motorcycle,motorbike", "headwear": "hat,cap,helmet", "footwear": "shoes,boots,heels,sandals,sneakers",
    "pants": "jeans,leggings", "sword": "katana", "plane": "airplane",
    "high heels": "stilettos,pumps", "ankle boots": "booties", "undies": "panties,underwear,bra", "robot": "android,cyborg", "braids": "braided"}.items()}
_OTHER: dict[str, list[str]] = {}
for _g in _SAME:
    for _w in _g:
        _OTHER.setdefault(_w, []).extend(x for x in _g if x != _w)
for _w, _g in _KINDS.items():
    _OTHER.setdefault(_w, []).extend(x for x in _g if x not in _OTHER[_w])

# What someone does: "kissing" also finds "Kiss 01". Not worked out for every word: a legging is no leg, bedding no bed.
_DOING: dict[str, list[str]] = {}
for _w in ("walk run dance sit stand kneel sleep jump fight crawl squat swim sing read drink eat hug hold lean pose smile laugh "
           "scream cry wave fly ride drive climb stretch bend kick punch fall cook talk look point play shoot smoke twist kiss "
           "cuddle carry pull push grab throw catch wink relax rest flirt crouch float bow pray clap whisper blow bite lick "
           "massage undress strip wrestle spank yawn stare").split():
    _ing = _w[:-1] + "ing" if _w.endswith("e") else _w + _w[-1] + "ing" if _w in (
        "run", "sit", "squat", "swim", "hug", "grab", "strip", "clap") else _w + "ing"
    _DOING[_ing] = [_w, _w[:-1] + "ies" if _w.endswith("y") and _w[-2] not in "aeiou" else
                    _w + ("es" if _w.endswith(("ss", "ch", "sh", "x")) else "s")]


def other_words(word: str) -> list[str]:
    """What else to look for with a typed word or two: "couch" for "sofa" and "sofas", "swimsuit" for "bathing suit"."""
    w = word.lower()
    for k in (w, singular(w), w + "s"):
        if k in _OTHER:
            return _OTHER[k]
    return []


def groups(words: list[str]) -> list[str]:
    """The typed words, with those together that mean something as a pair: ["red", "bathing suit"]."""
    out, i = [], 0
    while i < len(words):
        pair = " ".join(words[i:i + 2]).lower()
        two = " " in pair and bool(other_words(pair))
        out.append(" ".join(words[i:i + 2]) if two else words[i])
        i += 2 if two else 1
    return out


def _others(word: str) -> list[str]:
    return ['"%s"' % x for w in other_words(word) for x in (w, singular(w) or w + "s")]


def _one(word: str) -> str:
    """The search for one typed word without separators in it."""
    alts = ['"%s"*' % word]
    s = singular(word)
    if s:
        alts.append('"%s"' % s)
    if word.isalpha() and len(word) >= 5:
        # "swimsuit" also finds "Swim Suit". A phrase of two real words: a split that makes no
        # sense ("swi msuit") matches nothing
        tail = s or word
        for i in range(3, len(word) - 1):
            alts.append('"%s %s"%s' % (word[:i], word[i:], "*" if len(word) - i > 2 else ""))
            if s and len(tail) - i >= 2:
                alts.append('"%s %s"' % (tail[:i], tail[i:]))
    some = re.findall(r"[^\W\d]+|\d+", word)
    if len(some) > 1 and max(map(len, some)) > 2:       # "genesis9" also finds "Genesis 9"
        alts.append('"%s"*' % " ".join(some))
    alts += _others(word) + ['"%s"' % w for w in _DOING.get(word.lower(), ())]
    return alts[0] if len(alts) == 1 else "(" + " OR ".join(alts) + ")"


_FIGURE = re.compile(r"(?<!\S)(?:genesis[\s_-]*|gen[\s_-]*|g)(9|8\.1|81|8|3|2)(?:[\s_-]*(female|male|f|m))?(?!\S)", re.I)


def figure(words: list[str]) -> tuple[list[str], str, list[str]] | None:
    """The Genesis figure that typed words name: "g9 hair" and "genesis 9 hair" ask for the same.
    (the figures, a search for the ways makers write it, the other words), or None. Letter by letter, "g9" misses what
    only has it as the figure it is for, and "genesis 9" finds every Genesis 8 item with a 9 somewhere."""
    text = " ".join(words)
    m = _FIGURE.search(text)
    if not m:
        return None
    n, sex = m.group(1).replace("81", "8.1"), (m.group(2) or "")[:1].lower()
    rest = text[:m.start()] + " " + text[m.end():]
    if n == "9":                        # one figure for both: "g9 female" asks for the word as well
        rest += " " + m.group(2) if len(m.group(2) or "") > 1 else ""
        sex = ""
    ends = {"f": [" Female"], "m": [" Male"], "": ["", " Female", " Male"]}[sex]
    versions = ["8", "8.1"] if n == "8" else [n]        # what fits 8 fits 8.1
    names = ["Genesis " + v + e for v in versions for e in ends]
    said = {"f": ["f", " f", " female"], "m": ["m", " m", " male"], "": ["", "f", "m"]}[sex]
    texts = ['"%s%s%s"' % (head, v, e) for head in ("genesis ", "genesis", "g") for x in versions
             for v in ([x] if x != "8.1" else ["8 1", "81"]) for e in said]
    return names, " OR ".join(texts), rest.split()


def wearable_by(text: str) -> list[str]:
    """The figures whose things the one named here can wear: Genesis 8 and 8.1 share them, and "Genesis 8" is for both
    women and men. [] when it is no Genesis figure."""
    m = _FIGURE.fullmatch(text.strip())
    if not m:
        return []
    n, sex = m.group(1).replace("81", "8.1"), (m.group(2) or "")[:1].lower() if m.group(1) != "9" else ""
    ends = {"f": ["", " Female"], "m": ["", " Male"], "": ["", " Female", " Male"]}[sex]
    return ["Genesis " + v + e for v in (["8", "8.1"] if n.startswith("8") else [n]) for e in ends]


def expand(words: list[str], fuzzy: bool = True) -> str:
    """An FTS5 expression for the typed words; every word must match in one of its spellings."""
    toks: list[tuple[str, bool]] = []       # (token, joined to the one before by - ' . _)
    for w in words:
        for i, t in enumerate(_parts(w.replace('"', " "))):
            toks.append((t, i > 0))
    if not fuzzy:
        return " AND ".join('"%s"*' % t for t, _ in toks)
    pairs = []              # what may stand for a word and the next one together
    for i, (t, _joined) in enumerate(toks[:-1]):
        n, joined = toks[i + 1]
        also = _others("%s %s" % (t, n))
        # "sci-fi" and "sci fi" also find "SciFi", "folder 05" also "Folder05". Two long words are not glued
        # together unless a hyphen says they belong together.
        # Nor in "red bathing suit", where the second word belongs to the third.
        if joined or also or i + 2 == len(toks) or not other_words("%s %s" % (n, toks[i + 2][0])):
            if t[-1].isalpha() != n[0].isalpha() or (
                    t.isalpha() and n.isalpha() and len(t) + len(n) >= 5 and (joined or min(len(t), len(n)) <= 4)):
                also.insert(0, '"%s%s"*' % (t, n))
        pairs.append(also)
    out = []
    for i, (t, _joined) in enumerate(toks):     # each word itself, or together with the one before or after it
        alts = [_one(t)] + (pairs[i - 1] if i else []) + (pairs[i] if i < len(pairs) else [])
        out.append(alts[0] if len(alts) == 1 else "(%s)" % " OR ".join(alts))
    return " AND ".join(out)


# ------------------------------------------------------------------ typing mistakes
def distance(a: str, b: str, limit: int) -> int:
    """Typing mistakes between two words (a letter missing, extra, wrong, or two swapped);
    ``limit + 1`` as soon as it is more than ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if before is not None and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                v = min(v, before[j - 2] + 1)
            cur.append(v)
        if min(cur) > limit:
            return limit + 1
        before, prev = prev, cur
    return prev[-1]


def closest_few(word: str, vocab, many: int = 8) -> list[str]:
    """The library's words nearest to a mistyped one, the best first.
    ``vocab``: (word, number of items) pairs. Fewer mistakes win, then the same first letter,
    then the more common word."""
    w = word.lower()
    if len(w) < 4 or not w.isalpha():
        return []
    limit = 1 if len(w) < 7 else 2
    found = []
    for v, n in vocab:
        if abs(len(v) - len(w)) > limit or not v.isalpha():
            continue
        d = distance(w, v, limit)
        if d <= limit and v != w:
            found.append((d, v[0] != w[0], -n, v))
    return [x[-1] for x in sorted(found)[:many]]


def closest(word: str, vocab) -> str:
    """The nearest one, '' when none is near enough."""
    return next(iter(closest_few(word, vocab, 1)), "")
