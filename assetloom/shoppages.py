"""The page of the shop that sells an item, found by its name.

A page counts only when the shop itself writes the same name there: the DAZ store's address is made from the name and
then read, RenderHub is asked through its search. Otherwise "" is kept for a week, and the user gets a web search
across the shops (``missing.search_all_url``). One item is looked up at a time, when its card is clicked."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata

from . import catalogs, config, dazpages, sites
from .online import OnlineError

PATH = os.path.join(config.HOME, "online-shop-pages.json")
AGAIN = 7 * 86400               # a name no shop had is looked for again after a week
_HUB = {"id": "shop", "name": "RenderHub", "url": "https://www.renderhub.com/", "search": ""}
_lock = threading.Lock()


def plain(name: str) -> str:
    """The name as a shop writes it, without what other websites add to it."""
    name = re.sub(r"(?i)[\[(]\s*(?:repost|re-?up(?:load)?|updated?|new|free|download)\s*[\])]", " ", name)
    name = re.sub(r"(?i)\s+(?:free\s+)?download$", "", name)
    return " ".join(name.split())


def _key(name: str) -> str:
    name = unicodedata.normalize("NFKD", name.lower()).replace("&", " and ")
    return re.sub(r"[^a-z0-9]", "", name)


def slug(name: str) -> str:
    """The end of the address the DAZ store gives a product of this name."""
    name = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['\u2019]", "", name).replace("&", " and ")).strip("-")


def _daz(name: str) -> dict | None:
    known = dazpages.page(name)
    if known:
        return {"url": known, "shop": "DAZ 3D", "price": ""}
    if not slug(name):
        return None
    try:
        url, _kind, text = sites.page("https://www.daz3d.com/" + slug(name))
    except sites.Refused:
        raise
    except OnlineError as exc:
        if "HTTP Error 404" in str(exc) or "HTTP Error 410" in str(exc):
            return None
        raise
    for c in sites.cards_in(text, url)[:1]:
        if _key(c.name) == _key(name) and sites.host_of(url) == "daz3d.com":
            return {"url": url, "shop": "DAZ 3D", "price": c.extra["price"]}
    return None


def _renderhub(name: str) -> dict | None:
    for c in sites.read(_HUB, name)[0]:
        if _key(c.name) == _key(name):
            return {"url": c.page_url, "shop": "RenderHub", "price": c.extra["price"]}
    return None


def _kept() -> dict:
    try:
        with open(PATH, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def find(name: str) -> dict | None:
    """{"url", "shop", "price"} of the page that sells the item, or None. Asks the shops: not for the window's thread."""
    name = plain(name)
    key = _key(name)
    if len(key) < 4:
        return None
    here = [s for s in catalogs.sellers(name) if s["sure"]]      # the lists of the shops, when they were fetched
    if here:
        return {"url": here[0]["url"], "shop": here[0]["shop"], "price": ""}
    old = _kept().get(key)
    if isinstance(old, dict) and (old.get("url") or time.time() - old.get("when", 0) < AGAIN):
        return old if sites._web(old.get("url")) else None
    got, asked = None, True
    for shop in (_daz, _renderhub):
        try:
            got = shop(name)
        except OnlineError:                  # no answer is no "not there"
            asked = False
        if got:
            break
    if got or asked:
        with _lock:
            rows = _kept()
            rows[key] = dict(got or {"url": ""}, when=time.time())
            config.write_safely(PATH, json.dumps(dict(list(rows.items())[-20000:])))
    return got
