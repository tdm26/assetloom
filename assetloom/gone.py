"""A missing product that is no longer sold: where it can still come from, and what can take its place.

Only ways that are the maker's or the store's own: the buyer's account, a download still on the drive, other
shops the maker sells in, the maker themselves, or something similar. Never sites that share paid products."""
from __future__ import annotations

import os
import re
from urllib.parse import quote_plus, urlencode

from . import missing, owned, zipinstall

LINK = "assetloom:gone?"
# words that say nothing about what kind of thing a product is
_PLAIN = {"dforce", "one", "two", "three", "piece", "hd", "set", "pack", "bundle", "base", "collection", "expansion", "new", "volume", "vol", 
          "addon", "add", "on", "textures", "texture", "materials", "styles", "bonus", "mega", "ultimate", "ii", "iii"}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", missing.shop_name(name or "").lower())


def is_gone(settings: dict | None, name: str) -> bool:
    """Did the person mark this product as no longer sold?"""
    return _key(name) in {_key(n) for n in (settings or {}).get("gone_products") or []}


def mark(settings: dict, name: str, on: bool) -> None:
    left = [n for n in settings.get("gone_products") or [] if _key(n) != _key(name)]
    settings["gone_products"] = left + [name] if on else left


def link(lead: dict) -> str:
    """The address inside AssetLoom that opens the help for this product."""
    return LINK + urlencode({k: lead.get(k) or "" for k in ("name", "vendor", "sku", "store")})


def read_link(href: str) -> dict:
    from urllib.parse import parse_qsl
    got = dict(parse_qsl(href[len(LINK):]))
    return {k: got.get(k, "") for k in ("name", "vendor", "sku", "store")}


def maker(index, lead: dict) -> str:
    """Who made it: from its folder, else from the items of it that are in the library."""
    if lead.get("vendor"):
        return lead["vendor"]
    r = index.conn.execute(
        "SELECT json_extract(meta, '$.author') FROM assets WHERE json_extract(meta, '$.product') = ? "
        "AND json_extract(meta, '$.author') IS NOT NULL LIMIT 1", (lead.get("name") or "",)).fetchone()
    return "" if not r or r[0].lower() in ("daz 3d", "daz3d", "daz") else r[0]


def from_account(lead: dict) -> list[tuple[str, str]]:
    """Pages of the DAZ account that still offer a product after it left the store."""
    sku, store = lead.get("sku") or "", (lead.get("store") or "").lower()
    if store and not store.startswith("daz"):
        return []
    page = "https://www.daz3d.com/downloader/customer/files"
    if store and re.fullmatch(r"\d{1,7}", sku):
        page += "#prod_%d" % int(sku)
    return [("Your DAZ Product Library", page)]


def by_maker(store_list, who: str) -> list[tuple[str, str]]:
    """Other places where the maker sells or can be asked."""
    if not who:
        return []
    out = [(label, missing.search_url(where, "", who) if missing.store_domain(where) != "daz3d.com"
            else "https://www.daz3d.com/catalogsearch/result/?q=" + quote_plus(who))
           for label, where in store_list if missing.store_domain(where) != "docs.daz3d.com"]
    return out + [("the maker's own page or contact", "https://duckduckgo.com/?q=" + quote_plus(
        '"%s" DAZ Studio artist shop contact' % who))]


def downloads_like(lead: dict, folders) -> list[str]:
    """Downloads on the drive that look like this product, by its number or its name."""
    want = _core(lead.get("name") or "")
    sku, out = lead.get("sku") or "", []
    for folder in dict.fromkeys(f for f in folders if f):
        for p in zipinstall.find_archives(folder):
            base = os.path.basename(p)
            m = re.match(r"IM(\d{8})-", base)
            have = _core(zipinstall.pretty_name(p))
            if (m and sku.isdigit() and int(m.group(1)) == int(sku) and (lead.get("store") or "").startswith("DAZ")) \
                    or (want and want <= have) or (len(have) > 1 and have <= want):
                out.append(p)
    return out


def _core(name: str) -> set[str]:
    return {w for w in owned.words(missing.shop_name(name)) if not owned._is_figure(w) and w not in _PLAIN}


def kind_words(checker: owned.Checker, name: str) -> list[str]:
    """The words of a name that say what it is ("cocktail dress"), not what it is called ("Scarlett"):
    those that several other products share."""
    return [w for w in owned.words(missing.shop_name(name)) if not owned._is_figure(w) and w not in _PLAIN
            and not w.isdigit() and len(checker.by_word.get(w, ())) >= 5]


def similar(checker: owned.Checker, name: str, limit: int = 8) -> list[tuple[str, str, int]]:
    """(product, store, items) in the library that could stand in, best first: the same kind of thing,
    for the same figure when the name tells which."""
    kinds = kind_words(checker, name)
    if not kinds:
        return []
    ws = set(owned.words(name))
    gen, sex = owned._gen(ws), ws & {"female", "male"}
    me, scored = _key(name), []
    for i in set().union(*(checker.by_word[w] for w in kinds)):
        prod, store, _sku, n, have = checker.products[i]
        if _key(prod) == me:
            continue
        hgen, hsex = owned._gen(have), have & {"female", "male"}
        if (gen and hgen and not gen & hgen) or (sex and hsex and not sex & hsex):
            continue
        # a word few products share says more; the last word is mostly the thing itself
        score = sum((2.0 if w == kinds[-1] else 1.0) + 1.0 / len(checker.by_word[w]) for w in kinds if w in have)
        scored.append((score + (0.5 if gen & hgen else 0), prod, store, n))
    scored.sort(key=lambda t: (-t[0], t[1].lower()))
    return [t[1:] for t in scored[:limit]]


def similar_to_buy(checker: owned.Checker, store_list, name: str) -> list[tuple[str, str]]:
    kinds = kind_words(checker, name)[-3:]
    if not kinds:
        return []
    fig = re.search(r"Genesis \d(?:\.\d)?(?: (?:Female|Male))?", name)
    words = " ".join(kinds + ([fig.group(0)] if fig else []))
    return [(label, "https://www.daz3d.com/catalogsearch/result/?q=" + quote_plus(words)
             if missing.store_domain(where) == "daz3d.com" else
             "https://duckduckgo.com/?q=" + quote_plus(words + " DAZ site:" + missing.store_domain(where)))
            for label, where in store_list if missing.store_domain(where) not in ("docs.daz3d.com",)][:5]
