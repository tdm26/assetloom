"""Forgiving search: product names are spelled in many ways ("Sci-Fi", "SciFi", "Sci Fi",
"swimsuit" and "swim suit", "boot" and "boots"), and people mistype.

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
    return alts[0] if len(alts) == 1 else "(" + " OR ".join(alts) + ")"


def expand(words: list[str], fuzzy: bool = True) -> str:
    """An FTS5 expression for the typed words; every word must match in one of its spellings."""
    toks: list[tuple[str, bool]] = []       # (token, joined to the one before by - ' . _)
    for w in words:
        for i, t in enumerate(_parts(w.replace('"', " "))):
            toks.append((t, i > 0))
    if not fuzzy:
        return " AND ".join('"%s"*' % t for t, _ in toks)
    out, i = [], 0
    while i < len(toks):
        t = toks[i][0]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        # "sci-fi" and "sci fi" also find "SciFi". Two long words are not glued together
        # unless a hyphen says they belong together.
        if nxt and t.isalpha() and nxt[0].isalpha() and len(t) + len(nxt[0]) >= 5 \
                and (nxt[1] or min(len(t), len(nxt[0])) <= 4):
            out.append('((%s AND %s) OR "%s%s"*)' % (_one(t), _one(nxt[0]), t, nxt[0]))
            i += 2
            continue
        out.append(_one(t))
        i += 1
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


def closest(word: str, vocab) -> str:
    """The library's word nearest to a mistyped one, '' when none is near enough.
    ``vocab``: (word, number of items) pairs. Fewer mistakes win, then the same first letter,
    then the more common word."""
    w = word.lower()
    if len(w) < 4 or not w.isalpha():
        return ""
    limit = 1 if len(w) < 7 else 2
    best = None
    for v, n in vocab:
        if abs(len(v) - len(w)) > limit or not v.isalpha():
            continue
        d = distance(w, v, limit)
        if d <= limit and v != w:
            key = (d, v[0] != w[0], -n)
            if best is None or key < best[0]:
                best = (key, v)
    return best[1] if best else ""
