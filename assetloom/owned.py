"""Do I already own this? Compares product names, store links or a pasted wishlist with the
products in the library. Works offline: a store link is read from its words, not opened."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

OWNED, SIMILAR, NEW = "owned", "similar", "new"

_NOISE = {"for", "the", "and", "a", "an", "of", "with", "in", "by", "daz", "3d", "poser", "studio", "iray",
          "product", "s"}
_ID = re.compile(r"[-_/](\d{4,7})(?:$|[-_/.])")


def words(name: str) -> list[str]:
    """The words that tell products apart. 'G8F' and 'Genesis 8 Female' give the same words;
    'Sci-Fi' and 'SciFi' too."""
    t = unquote(name or "").lower().replace("&", " and ")
    t = re.sub(r"(?<=\w)['\u2019]s\b", "s", t)
    t = re.sub(r"\bgenesis\s*(\d)[._]1\b", r"genesis \g<1>1", t)
    t = re.sub(r"\bg(\d)[._]1\s?([fm])?\b", lambda m: "genesis %s1 %s" % (
        m.group(1), {"f": "female", "m": "male"}.get(m.group(2), "")), t)
    t = re.sub(r"\bg(\d)\s?([fm])?\b", lambda m: "genesis %s %s" % (
        m.group(1), {"f": "female", "m": "male"}.get(m.group(2), "")), t)
    t = re.sub(r"\bsci[\s\-_]+fi\b", "scifi", t)
    t = re.sub(r"\bgenesis\s*(\d+)", r"genesis\1", t)
    t = re.sub(r"(\w)-(\w)", r"\1 \2", t)
    out = []
    for w in re.findall(r"[^\W_]+", t):
        if w in _NOISE:
            continue
        w = {"females": "female", "males": "male"}.get(w, w)
        if w not in out:
            out.append(w)
    return out


def _is_figure(w: str) -> bool:
    return w in ("female", "male") or bool(re.match(r"genesis\d*$", w))


def from_line(line: str) -> tuple[str, str]:
    """(name, product number) in one pasted line: a name, or a link to a product page."""
    s = line.strip().strip("-*\u2022\t ").strip()
    if re.match(r"(?i)(https?://|www\.)", s):
        u = urlsplit(s if "//" in s else "https://" + s)
        parts = [unquote(p) for p in u.path.split("/") if p]
        num = _ID.search(u.path)
        named = [re.sub(r"\.(html?|php|aspx?)$", "", p, flags=re.I) for p in parts]
        named = [p for p in named if re.search(r"[a-zA-Z]{3}", p)
                 and p.lower() not in ("product", "products", "item", "items", "marketplace", "shop", "store",
                                       "catalog", "3d-models", "en", "gallery", "details", "view", "rr", "mod", "bcs")]
        slug = max(named, key=len) if named else ""
        slug = re.sub(r"[-_]\d{4,}$|^\d{4,}[-_]", "", slug)
        return re.sub(r"[-_+]+", " ", slug).strip(), num.group(1) if num else ""
    if re.fullmatch(r"#?\d{4,7}", s):
        return "", s.lstrip("#")
    s = re.sub(r"\s*[\$\u20ac\u00a3]\s*\d[\d.,]*.*$", "", s)        # a price copied along
    return s, ""


@dataclass
class Answer:
    text: str                                   # what was asked
    name: str
    state: str = NEW
    matches: list = field(default_factory=list)  # [(product, store, sku, items, score)]
    note: str = ""


class Checker:
    def __init__(self, index):
        self.products = []
        self.by_sku: dict[str, list[int]] = {}
        self.by_word: dict[str, set[int]] = {}
        for name, store, sku, n in index.conn.execute(
                "SELECT json_extract(meta, '$.product') AS p, MAX(json_extract(meta, '$.store')), "
                "MAX(json_extract(meta, '$.sku')), COUNT(*) FROM assets "
                "WHERE p IS NOT NULL AND p != '' AND id NOT IN (SELECT asset_id FROM asset_copies) GROUP BY p"):
            i = len(self.products)
            ws = set(words(name))
            self.products.append((name, store or "", str(sku or ""), n, ws))
            if sku:
                self.by_sku.setdefault(str(sku), []).append(i)
            for w in ws:
                self.by_word.setdefault(w, set()).add(i)

    def _pack(self, i, score):
        return self.products[i][:4] + (score,)

    def check(self, line: str) -> Answer:
        name, num = from_line(line)
        a = Answer(line.strip(), name or ("product number " + num if num else line.strip()))
        ws = set(words(name))
        scored = []
        cands = set()
        for w in ws:
            if not _is_figure(w):
                cands |= self.by_word.get(w, set())
        core = {w for w in ws if not _is_figure(w)}
        for i in cands:
            have = self.products[i][4]
            hcore = {w for w in have if not _is_figure(w)}
            both = core & hcore
            score = 2.0 * len(both) / (len(core) + len(hcore)) if both else 0
            if score >= 0.6 and (len(both) > 1 or score == 1):
                fa, fb = ws - core, have - hcore
                same_figure = not fa or not fb or bool(_gen(fa) & _gen(fb)) or not (_gen(fa) and _gen(fb))
                if {"female", "male"} <= (fa | fb) and not ({"female", "male"} & fa & fb):
                    same_figure = False
                scored.append((score, same_figure, i))
        scored.sort(key=lambda t: (-t[0], not t[1], self.products[t[2]][0]))
        # a product number means the same product only when the names agree: every store has its own numbers
        for i in self.by_sku.get(num, []) if num else []:
            if not core or 2 * len(core & self.products[i][4]) >= len(core):
                a.state = OWNED if core else SIMILAR
                a.matches.append(self._pack(i, 1.0))
                if not core:
                    a.note = "Only the number matches. Stores number their products separately, so check the name."
        exact = [t for t in scored if t[0] == 1 and t[1]]
        if exact:
            a.state = OWNED
        elif a.state == NEW and scored:
            a.state = SIMILAR
            if scored[0][0] == 1:
                a.note = "You have it for another figure."
        seen = {m[0] for m in a.matches}
        for score, _same, i in (exact or scored)[:5]:
            if self.products[i][0] not in seen:
                a.matches.append(self._pack(i, score))
        return a

    def check_text(self, text: str) -> list[Answer]:
        out, seen = [], set()
        for line in text.splitlines():
            if not re.search(r"\w", line) or line.strip().lower() in seen:
                continue
            seen.add(line.strip().lower())
            out.append(self.check(line))
        return out


def _gen(ws) -> set:
    return {w for w in ws if re.match(r"genesis\d", w)}
