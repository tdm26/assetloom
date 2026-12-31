"""Websites used as a catalog: their list of items, each with the pages of the shops that sell it.

A website can publish a list of its pages for search engines (the "Sitemap" of its robots.txt), often with the title
and picture of each. The DAZ store, Renderosity and RenderHub publish theirs too. Both are kept here for a week in one
small database, so items are matched by name on this computer and no shop is asked about each of them.

Of the catalog only names and pictures are kept, never its own pages: a card leads to a shop, or says that none has it.
"""
from __future__ import annotations

import html
import os
import re
import sqlite3
import threading
import time
from urllib.parse import urlsplit

from . import config, sites
from .online import OnlineAsset, OnlineError

PATH = os.path.join(config.HOME, "online-lists.sqlite")
FRESH = 7 * 86400
BIGGEST = 80 << 20              # bytes of one list
PAGE = 60

# key, name, its list, which files of the list, what a product's address looks like
SHOPS = (
    ("daz", "DAZ 3D", "https://www.daz3d.com/sitemaps/sitemap_index.xml", "", r"https://www\.daz3d\.com/([^/?]+)$"),
    ("renderosity", "Renderosity", "https://www.renderosity.com/sitemap", "/products/",
     r"https://www\.renderosity\.com/marketplace/products/\d+/([^/?]+)$"),
    ("renderhub", "RenderHub", "https://www.renderhub.com/site-map/sitemap-index.xml", "sitemap-products",
     r"https://www\.renderhub\.com/[^/]+/([^/?]+)$"),
)
NAMES = {k: name for k, name, *_ in SHOPS}
_lock = threading.Lock()


class Stopped(Exception):
    pass


def exact(name: str) -> str:
    from .shoppages import _key
    return _key(name)


def loose(name: str) -> str:
    """The words of a name in one order, figures written one way: "Mara for G8F" and "mara-genesis-8-female" are the
    same. "" when too little is left to tell items apart."""
    s = " %s " % " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower().replace("\u2019", "")).split())
    for letter, words in (("f", "f|females?|feminine"), ("m", "m|males?|masculine")):
        s = re.sub(r"\bg(?:enesis)? ?(\d)( 1)? ?(?:%s)\b( s\b)?" % words, lambda m: " g%s%s%s " % (
            m.group(1), "1" if m.group(2) else "", letter), s)
    s = re.sub(r"\bgenesis (\d)", r"g\1", s)
    words = {w for w in s.split() if w not in ("for", "and", "the", "s", "a", "by")}
    return " ".join(sorted(words)) if len(words) > 1 else ""


def _open() -> sqlite3.Connection:
    config.ensure_dirs()
    db = sqlite3.connect(PATH, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS lists (source TEXT PRIMARY KEY, came REAL, items INTEGER);
        CREATE TABLE IF NOT EXISTS sold (shop TEXT, exact TEXT, loose TEXT, url TEXT);
        CREATE INDEX IF NOT EXISTS sold_exact ON sold (exact);
        CREATE INDEX IF NOT EXISTS sold_loose ON sold (loose);
        CREATE TABLE IF NOT EXISTS items (source TEXT, name TEXT, image TEXT, exact TEXT, other TEXT, loose TEXT, found INTEGER);
        CREATE INDEX IF NOT EXISTS items_source ON items (source);
    """)
    return db


def _came(db, source: str) -> float:
    row = db.execute("SELECT came FROM lists WHERE source=?", (source,)).fetchone()
    return row[0] if row else 0.0


def ready() -> bool:
    """Whether the lists of the shops are here."""
    if not os.path.exists(PATH):
        return False
    db = _open()
    try:
        return all(_came(db, k) for k in NAMES)
    finally:
        db.close()


# ------------------------------------------------------------------ getting the lists
def _text(url: str) -> str:
    return sites._get(url, "application/xml,text/xml,*/*;q=0.5", BIGGEST)[2]


def _locs(text: str) -> list[str]:
    return [html.unescape(u.strip()) for u in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", text, re.S)]


def _files(roots: list[str], part: str = "") -> list[str]:
    """The lists a list of lists names; the list itself when it names none."""
    out = []
    for root in roots:
        text = _text(root)
        found = [u for u in _locs(text) if sites._web(u)] if "<sitemapindex" in text[:2000] else [root]
        out += [u for u in found if part in u and sites.host_of(u) == sites.host_of(root)]
    return out[:200]


def _wait(seconds: float, stopped):
    end = time.time() + seconds
    while time.time() < end:
        if stopped():
            raise Stopped()
        time.sleep(0.05)


def _get_shop(db, shop, say, stopped):
    key, name, root, part, address = shop
    files, rows = _files([root], part), {}
    for i, u in enumerate(files):
        say("Getting the product list of %s (%d of %d)" % (name, i + 1, len(files)))
        if i:
            _wait(1, stopped)                # what RenderHub's robots.txt asks for
        for url in _locs(_text(u)):
            m = re.match(address, url)
            if m:
                rows[url] = m.group(1)
    if not rows:
        raise OnlineError("%s: its product list is empty" % name)
    with db:
        db.execute("DELETE FROM sold WHERE shop=?", (key,))
        db.executemany("INSERT INTO sold VALUES (?,?,?,?)", ((key, exact(n), loose(n), u) for u, n in rows.items()))
        db.execute("INSERT OR REPLACE INTO lists VALUES (?,?,?)", (key, time.time(), len(rows)))


def _entries(text: str):
    for m in re.finditer(r"<url>(.*?)</url>", text, re.S):
        part = m.group(1)
        title = re.search(r"<image:title>(?:\s*<!\[CDATA\[)?(.*?)(?:\]\]>\s*)?</image:title>", part, re.S)
        image = re.search(r"<image:loc>(?:\s*<!\[CDATA\[)?(.*?)(?:\]\]>\s*)?</image:loc>", part, re.S)
        if title and image:
            name = " ".join(html.unescape(html.unescape(title.group(1))).split())[:200]
            page = (_locs(part) or [""])[0]
            if name:
                yield name, sites._web(html.unescape(image.group(1).strip())), urlsplit(page).path.rstrip("/").rsplit("/", 1)[-1]


def _get_items(db, site: dict, say, stopped) -> int:
    p = urlsplit(site["url"])
    root = "%s://%s" % (p.scheme, p.netloc)
    try:
        roots = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", sites._get(root + "/robots.txt", "text/plain")[2])
    except OnlineError:
        roots = []
    files = _files([u for u in roots if sites.host_of(u) == sites.host_of(root)][:5] or [root + "/sitemap.xml"])
    files = [u for u in files if "product" in u and "categor" not in u] or files
    rows, pictures = {}, {}
    for i, u in enumerate(files):
        say("Getting the list of %s (%d of %d)" % (site["name"], i + 1, len(files)))
        if i:
            _wait(0.5, stopped)
        for name, image, other in _entries(_text(u)):
            rows.setdefault((exact(name) or name, image), (name, image, other))
            pictures[image] = pictures.get(image, 0) + 1
    if not rows:
        raise OnlineError("%s publishes no list with names and pictures" % site["name"])
    with db:
        db.execute("DELETE FROM items WHERE source=?", (site["id"],))
        # one picture for many items says "no picture"
        db.executemany("INSERT INTO items VALUES (?,?,?,?,?,?,0)", (
            (site["id"], n, im if pictures[im] < 30 else "", exact(n), exact(o), loose(n)) for n, im, o in rows.values()))
        db.execute("INSERT OR REPLACE INTO lists VALUES (?,?,?)", (site["id"], time.time(), len(rows)))
    return len(rows)


def update(site: dict | None, say=lambda text: None, stopped=lambda: False) -> str:
    """Get what is missing or older than a week. Returns a note when an older list had to do.

    An OnlineError means that there is nothing to show; Stopped that the user went away."""
    with _lock:
        db, note, changed = _open(), "", False
        try:
            for source, get in [(s[0], lambda s=s: _get_shop(db, s, say, stopped)) for s in SHOPS] + (
                    [(site["id"], lambda: _get_items(db, site, say, stopped))] if site else []):
                came = _came(db, source)
                if time.time() - came < FRESH:
                    continue
                if stopped():
                    raise Stopped()
                try:
                    get()
                    changed = True
                except OnlineError as exc:
                    if not came and source not in NAMES:
                        raise
                    note = "Couldn't get the newest list of %s (%s)." % (NAMES.get(source, site and site["name"]), exc)
            if changed:
                say("Matching the items with the shops")
                with db:
                    db.execute("""UPDATE items SET found = EXISTS (SELECT 1 FROM sold WHERE sold.exact = items.exact AND items.exact != '')
                        OR EXISTS (SELECT 1 FROM sold WHERE sold.exact = items.other AND items.other != '')
                        OR EXISTS (SELECT 1 FROM sold WHERE sold.loose = items.loose AND items.loose != '')""")
        finally:
            db.close()
        return note


def forget(site_id: str):
    if os.path.exists(PATH):
        db = _open()
        try:
            with db:
                db.execute("DELETE FROM items WHERE source=?", (site_id,))
                db.execute("DELETE FROM lists WHERE source=?", (site_id,))
        finally:
            db.close()


# ------------------------------------------------------------------ what the Online tab asks for
def _sellers(db, name: str, other: str = "") -> list[dict]:
    """[{"shop", "url", "sure"}], a page for each shop. Not sure: only the words of the name are the same."""
    out = {}
    for sure, column, key in ((True, "exact", exact(name)), (True, "exact", other), (False, "loose", loose(name))):
        if key:
            for shop, url in db.execute("SELECT shop, url FROM sold WHERE %s=? ORDER BY rowid" % column, (key,)):
                out.setdefault(shop, {"shop": NAMES.get(shop, shop), "url": url, "sure": sure})
    if any(s["sure"] for s in out.values()):
        out = {k: s for k, s in out.items() if s["sure"]}
    return [out[k] for k in NAMES if k in out]


def sellers(name: str) -> list[dict]:
    if not os.path.exists(PATH):
        return []
    db = _open()
    try:
        return _sellers(db, name)
    finally:
        db.close()


def search(site: dict, query: str = "", only: str = "", start: int = 0) -> tuple[list[OnlineAsset], int, int]:
    """(cards, how many match, how many of those a shop has). ``only``: "found", "missing" or ""."""
    where, args = "source=?", [site["id"]]
    for w in query.split():
        where += " AND name LIKE ? ESCAPE '!'"
        args.append("%" + re.sub(r"([!%_])", r"!\1", w) + "%")
    db = _open()
    try:
        total, found = db.execute("SELECT COUNT(*), COALESCE(SUM(found), 0) FROM items WHERE " + where, args).fetchone()
        if only:
            where += " AND found=%d" % (only == "found")
        out = []
        for name, image, other in db.execute(
                "SELECT name, image, other FROM items WHERE %s ORDER BY rowid DESC LIMIT ? OFFSET ?" % where,
                [*args, PAGE, start]):           # the newest stand last in the list
            got = _sellers(db, name, other)
            c = sites.card(site["id"], got[0]["url"] if got else "", name, image)
            c.id = sites.card(site["id"], name, name, image).id
            c.extra["sellers"] = got
            out.append(c)
        return out, total, found
    finally:
        db.close()
