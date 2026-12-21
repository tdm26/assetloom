"""Tell adult (18+) items apart from the rest, from the words in their name, folder,
product, store and category. A guess from words only: the user can overrule it per item."""
from __future__ import annotations

import re

# whole words (after splitting CamelCase, digits and punctuation)
WORDS = frozenset("""
adult adults nsfw xxx nudity naked topless bottomless
sex sexual porn porno hentai lewd erotic erotica erotique kinky fetish bdsm bondage
penis penises cock cocks dick dicks phallus dildo dildos strapon vibrator buttplug
vagina vaginas pussy pussies vulva labia clit clitoris anus anal genital genitals genitalia
gens futa futanari futalicious dicktator testicle testicles scrotum foreskin
cum cumshot creampie orgasm blowjob handjob footjob titjob boobjob fellatio cunnilingus
fuck fucking fucked masturbation masturbating threesome foursome gangbang orgy
doggystyle intercourse backshots sexpose sexposes sextoy sextoys slut whore milf
breast breasts boob boobs boobies tit tits titties nipple nipples areola areolae areolas
butt butts buttocks booty ass pubic crotch cleavage anatomy anatomical
renderotica xcite condom condoms glans hymen missionary squirt squirting
""".split())
# word beginnings
STEMS = ("masturbat", "pornograph", "genital", "erotic", "fuck", "blowjob", "bukkake")
# phrases, matched on the spaced-out text
PHRASES = ("golden palace", "new gens", "sex toy", "sex pose", "doggy style", "strap on",
           "butt plug", "love making", "lovemaking", "breast job", "tit job", "from behind pose")

_SPLIT = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def words_of(text: str) -> list[str]:
    return [w.lower() for w in _SPLIT.findall(text or "")]


# "nude" is also a lipstick and eyeshadow colour
_MAKEUP = frozenset("makeup make mua lip lips lipstick eyeshadow nail nails blush gloss shadow "
                    "liner eyeliner".split())


def is_adult(*texts: str) -> bool:
    """True when any of the texts (name, path, product, store, category) reads as adult."""
    ws = []
    for t in texts:
        if t:
            ws += words_of(str(t))
            ws.append("|")
    if not ws:
        return False
    for w in ws:
        if w in WORDS or (len(w) > 5 and w.startswith(STEMS)):
            return True
    if ("nude" in ws or "nudes" in ws) and not _MAKEUP.intersection(ws):
        return True
    flat = " " + " ".join(ws) + " "
    return any(" " + p + " " in flat for p in PHRASES)


def mark(items) -> set:
    """``items``: (id, path inside the library, other texts...). Returns the ids that are
    adult: by their own words, or because they sit in a product or vendor folder (four
    levels down or deeper, five items or more) where at least half the items are."""
    own, dirs = {}, {}
    tot: dict[str, int] = {}
    hit: dict[str, int] = {}
    for it in items:
        rel = (it[1] or "").replace("\\", "/").strip("/")
        a = own[it[0]] = is_adult(rel, *it[2:])
        parts = rel.split("/")[:-1]
        keys = dirs[it[0]] = ["/".join(parts[:d]).lower() for d in range(4, len(parts) + 1)]
        for k in keys:
            tot[k] = tot.get(k, 0) + 1
            if a:
                hit[k] = hit.get(k, 0) + 1
    flagged = {k for k, n in tot.items() if n >= 5 and hit.get(k, 0) * 2 >= n}
    return {i for i, a in own.items() if a or any(k in flagged for k in dirs[i])}
