"""The user's own websites in the Online tab: their pages are read into cards (picture, name, price, link).

A website is read the way its owner offers it, the first that works:

* Shopify and WooCommerce shops: the public product lists every such shop has for its own pages.
* RSS and Atom feeds.
* Any other page: its schema.org data and its links that have both a picture and a name.

One page is read for each search or press of "More", under AssetLoom's own name, and never one the website's
robots.txt keeps programs from. A website that refuses, or that builds its page in the browser, is opened in a
window instead (sitewindow.py), where the user takes the cards of the page they are looking at; ``keep`` holds those.

Only cards are read, never downloads: a card opens its web page.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
import zlib
from html.parser import HTMLParser
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

from . import config
from .online import USER_AGENT, OnlineAsset, OnlineError

PATH = os.path.join(config.HOME, "online-sites.json")
KEPT = os.path.join(config.HOME, "online-sites")
PER_PAGE = 60
MOST_KEPT = 5000
BIGGEST = 12 << 20              # bytes of one page
# These give away items that shops sell. They serve as a catalog only (see catalogs.py): names and pictures, with the
# pages of the shops, never their own pages.
CATALOGS = frozenset(["daz3ddl.com"])


class Refused(OnlineError):
    """The website doesn't let programs read this page. ``url`` is where the user finds it in the website window."""

    def __init__(self, text: str, url: str = ""):
        super().__init__(text)
        self.url = url


# ------------------------------------------------------------------ the list of websites
def _web(url) -> str:
    url = str(url or "").strip()
    try:
        p = urlsplit(url)
        return url if p.scheme in ("http", "https") and p.hostname else ""
    except ValueError:
        return ""


def host_of(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def address(text: str) -> str:
    """What the user typed as a web address, or ""."""
    text = "".join(text.split())
    if text and "://" not in text:
        text = "https://" + text
    url = _web(text)
    host = host_of(url)
    if not url or not ("." in host or ":" in host or host == "localhost"):
        return ""
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))


def all_sites() -> list[dict]:
    try:
        with open(PATH, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return []
    return [{"id": str(s["id"]), "name": str(s.get("name") or host_of(s["url"])), "url": s["url"],
             "search": str(s.get("search") or ""), "catalog": bool(s.get("catalog")) or host_of(s["url"]) in CATALOGS}
            for s in got if isinstance(s, dict) and s.get("id") and _web(s.get("url"))] if isinstance(got, list) else []


def get(site_id: str) -> dict | None:
    return next((s for s in all_sites() if s["id"] == site_id), None)


def _save(sites: list[dict]):
    config.write_safely(PATH, json.dumps(sites, indent=1))


def add(url: str, name: str = "", search: str = "", site_id: str = "", catalog: bool = False) -> dict:
    """Add a website, or change the one with ``site_id``. ValueError says what is wrong with what was typed."""
    clean = address(url)
    if not clean:
        raise ValueError("That is not a web address. Example: www.example.com")
    search = "".join(search.split())
    if search:
        search = search.replace("%7Bq%7D", "{q}").replace("%7bq%7d", "{q}")
        if "{q}" not in search or not address(search):
            raise ValueError("The search address needs {q} where the words go. "
                             "Example: https://www.example.com/search?q={q}")
        search = search if "://" in search else "https://" + search
    sites = all_sites()
    same = next((s for s in sites if s["url"].rstrip("/") == clean.rstrip("/") and s["id"] != site_id), None)
    if same:
        raise ValueError("%s is already in your list as \"%s\"." % (clean, same["name"]))
    site = {"id": site_id or "site-" + hashlib.sha1(("%s %s" % (clean, time.time())).encode()).hexdigest()[:12],
            "name": " ".join(name.split())[:60] or host_of(clean), "url": clean, "search": search, "catalog": bool(catalog) or host_of(clean) in CATALOGS}
    if any(s["id"] == site["id"] for s in sites):
        sites = [site if s["id"] == site["id"] else s for s in sites]
    else:
        sites.append(site)
    _save(sites)
    return site


def remove(site_id: str):
    _save([s for s in all_sites() if s["id"] != site_id])
    try:
        os.remove(_kept_path(site_id))
    except OSError:
        pass


# ------------------------------------------------------------------ cards taken in the website window
def _kept_path(site_id: str) -> str:
    return os.path.join(KEPT, re.sub(r"[^\w-]", "_", site_id) + ".json")


def kept(site_id: str) -> list[OnlineAsset]:
    try:
        with open(_kept_path(site_id), encoding="utf-8") as fh:
            rows = json.load(fh)
        return [card(site_id, r["url"], r["name"], r.get("image", ""), r.get("price", ""), r.get("by", ""))
                for r in rows]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def when_kept(site_id: str) -> float:
    try:
        return os.path.getmtime(_kept_path(site_id))
    except OSError:
        return 0.0


def keep(site_id: str, cards: list[OnlineAsset]) -> tuple[int, int]:
    """Add cards to those kept for a website. (new ones, all)"""
    old = kept(site_id)
    known, new = {c.page_url for c in old}, {c.page_url: c for c in cards}
    rows = [*new.values(), *(c for c in old if c.page_url not in new)][:MOST_KEPT]
    os.makedirs(KEPT, exist_ok=True)
    config.write_safely(_kept_path(site_id), json.dumps(
        [{"url": c.page_url, "name": c.name, "image": c.thumb_url, "price": c.extra["price"], "by": c.extra["by"]}
         for c in rows]))
    return len(set(new) - known), len(rows)


def card(source: str, url: str, name: str, image: str = "", price: str = "", by: str = "") -> OnlineAsset:
    image = _web(image)
    return OnlineAsset(source=source, id=hashlib.sha1((url + " " + image).encode("utf-8", "replace")).hexdigest()[:20],
                       name=name, type="site", thumb_url=image, page_url=url, license="",
                       extra={"price": price, "by": by})


def matching(cards: list[OnlineAsset], query: str) -> list[OnlineAsset]:
    words = query.lower().split()
    return [c for c in cards if all(w in (c.name + " " + c.extra["by"]).lower() for w in words)]


# ------------------------------------------------------------------ getting a page
def _unpacked(data: bytes, how: str, biggest: int = BIGGEST) -> bytes:
    if how not in ("gzip", "x-gzip", "deflate"):
        return data
    try:
        d = zlib.decompressobj(47 if how != "deflate" or data[:1] == b"\x78" else -15)
        return d.decompress(data, biggest)
    except zlib.error as exc:
        raise OnlineError("The website sent an answer that can't be read.") from exc


def _get(url: str, accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.5",
         biggest: int = 0) -> tuple[str, str, str]:
    """(address it ended at, kind of content, text)"""
    # a query typed by the user can hold any letter
    url = quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept,
                                               "Accept-Encoding": "gzip", "Accept-Language": "en,*;q=0.5"})
    host = host_of(url)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read((biggest or BIGGEST) + 1)
            if len(raw) > (biggest or BIGGEST):
                raise OnlineError("%s: the page is too large." % host)
            data = _unpacked(raw, (r.headers.get("Content-Encoding") or "").lower(), biggest or BIGGEST)
            kind = r.headers.get_content_type()
            charset = r.headers.get_content_charset()
            final = r.geturl()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 405, 406, 429, 503):
            raise Refused("%s answered %d" % (host, exc.code), url) from exc
        raise OnlineError("%s: HTTP Error %d" % (host, exc.code)) from exc
    except OnlineError:
        raise
    except Exception as exc:                # no connection, a broken certificate, half an answer
        raise OnlineError("%s: %s" % (host, exc)) from exc
    if not charset:
        m = re.search(rb"""(?:charset|encoding)\s*=\s*["']?([\w-]+)""", data[:3000], re.I)
        charset = m.group(1).decode() if m else "utf-8"
    try:
        return final, kind, data.decode(charset, "replace")
    except LookupError:
        return final, kind, data.decode("utf-8", "replace")


_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser]] = {}


def _allowed(url: str) -> bool:
    p = urlsplit(url)
    root = "%s://%s" % (p.scheme, p.netloc)
    when, rules = _robots.get(root, (0, None))
    if rules is None or time.time() - when > 3600:
        rules = urllib.robotparser.RobotFileParser()
        try:
            _u, kind, text = _get(root + "/robots.txt", "text/plain,*/*;q=0.5")
            rules.parse(text.splitlines() if "html" not in kind else [])
        except OnlineError as exc:          # none there: everything may be read; refused: the page itself will tell
            if not isinstance(exc, Refused) and "HTTP Error" not in str(exc):
                raise
            rules.parse([])
        _robots[root] = (time.time(), rules)
    return rules.can_fetch("AssetLoom", url)


_pages: dict[str, tuple[float, tuple[str, str, str]]] = {}


def page(url: str) -> tuple[str, str, str]:
    """A page of a website, asked for again after ten minutes."""
    when, got = _pages.get(url, (0, None))
    if got is not None and time.time() - when < 600:
        return got
    if not _allowed(url):
        raise Refused("%s asks programs not to read this page (robots.txt)" % host_of(url), url)
    got = _get(url)
    if got[0] != url and not _allowed(got[0]):       # it was sent on to such a page
        raise Refused("%s asks programs not to read this page (robots.txt)" % host_of(url), got[0])
    if len(_pages) > 40:
        _pages.clear()
    _pages[url] = (time.time(), got)
    return got


def _json(url: str):
    """The answer of a shop's product list, or None when it has none."""
    try:
        return json.loads(page(url)[2])
    except (OnlineError, ValueError):
        return None


# ------------------------------------------------------------------ reading a page
_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
_SKIP = frozenset("nav footer script style template svg".split())
_PRICE = re.compile(r"(?:US|CA|AU)?[$€£¥]\s?\d[\d.,]*|\d[\d.,]*\s?(?:€|£|USD|EUR|GBP)\b|\bfree\b", re.I)
_NOT_ITEMS = re.compile(r"(?:^|[/?&=._-])(?:cart|basket|checkout|log-?in|sign-?in|sign-?up|register|account|"
                        r"wish-?list|privacy|terms|contact|about|facebook|twitter|instagram|youtube|discord)"
                        r"(?:$|[/?&=._-])", re.I)
_BUTTONS = re.compile(r"(?:add to|view|read|see|shop|learn|buy|quick|open|show|continue|more|details?|download|wish|"
                      r"free|sale|new|hot|next|previous|image|photo|thumbnail|\d+%?)\b[\w\s%!.…]{0,18}", re.I)
_HTTP = re.compile(r"https?://\S+", re.I)


class _Node:
    __slots__ = ("tag", "attrs", "up", "kids")

    def __init__(self, tag, attrs, up):
        self.tag, self.attrs, self.up, self.kids = tag, attrs, up, []

    def text(self) -> str:
        out, todo = [], [self]
        while todo:
            n = todo.pop()
            if isinstance(n, str):
                out.append(n)
            elif n.tag not in _SKIP:
                todo.extend(reversed(n.kids))
        return " ".join(" ".join(out).split())

    def shape(self) -> tuple:
        """What the boxes of one list have in common: tag and classes without numbers."""
        return self.tag, frozenset(c for c in self.attrs.get("class", "").split() if not re.search(r"\d", c))


class _Page(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.root = self.at = _Node("", {}, None)
        self.all: list[_Node] = []
        self.depth = 0
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ("li", "p", "option", "tr", "td") and self.at.tag == tag:       # these are often not closed
            self.handle_endtag(tag)
        n = _Node(tag, {k: v or "" for k, v in attrs}, self.at)
        self.at.kids.append(n)
        self.all.append(n)
        if tag not in _VOID and self.depth < 2000:
            self.at, self.depth = n, self.depth + 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.at.tag == tag and tag not in _VOID:
            self.at, self.depth = self.at.up, self.depth - 1

    def handle_endtag(self, tag):
        n, up = self.at, 0
        while n.up is not None and n.tag != tag:
            n, up = n.up, up + 1
        if n.up is not None:                 # an end without a beginning is left out
            self.at, self.depth = n.up, self.depth - up - 1

    def handle_data(self, data):
        if data.strip():
            self.at.kids.append(data)


def _widest(srcset: str) -> str:
    """The picture of a srcset nearest to what a card shows."""
    best = []
    for m in re.finditer(r"(\S+?)(?:\s+([\d.]+)([wx]))?\s*(?:,\s+|,?$)", srcset.strip()):
        size = float(m.group(2) or 1) * (300 if m.group(3) != "w" else 1)
        best.append((size < 300, abs(size - 400), m.group(1)))
    return min(best)[2] if best else ""


def _picture(n: _Node, base: str) -> str:
    a = n.attrs
    if n.tag not in ("img", "source"):
        m = re.search(r"""background(?:-image)?\s*:[^;]*url\(\s*["']?([^"')]+)""", a.get("style", ""), re.I)
        got = m.group(1) if m else a.get("data-bg", "") or a.get("data-background-image", "")
    else:
        try:
            if 0 < float(re.match(r"[\d.]*", a.get("width", "")).group() or 0) < 50:
                return ""                    # a flag, a star, a small icon
        except ValueError:
            pass
        got = ""
        for k in ("data-src", "data-original", "data-lazy-src", "data-lazy", "data-image", "src"):
            if a.get(k) and not a[k].startswith("data:"):
                got = a[k]
                break
        sets = a.get("data-srcset") or a.get("data-lazy-srcset") or a.get("srcset") or ""
        if sets and (not got or "data-src" not in a):
            got = _widest(sets) or got
    if not got or got.startswith("data:") or re.search(r"\.svg(?:$|\?)|(?:blank|spacer|pixel|placeholder)\.\w+$|/icons?/", got, re.I):
        return ""
    try:
        return _web(urljoin(base, got.strip()))
    except ValueError:
        return ""


def _link(href: str, base: str) -> str:
    try:
        url = _web(urljoin(base, href.strip()))
        p = urlsplit(url)
    except ValueError:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if not re.match(r"utm_|fbclid|gclid|_pos$|_sid$|_ss$|_fid$", k)])
    return urlunsplit((p.scheme, p.netloc, p.path, query, "")) if url else ""


def _name(s: str) -> str:
    s = " ".join(html.unescape(s).split())
    return "" if len(s) < 3 or s[0] in "\u2713\u2714\u2605" or _HTTP.fullmatch(s) or _BUTTONS.fullmatch(s) or re.fullmatch(r"[\W\d]+", s) else s[:160]


def _said(root: _Page, base: str) -> tuple[list[dict], bool]:
    """Products the page describes in its schema.org data. True when the page is that of one product."""
    out = []

    def value(v):
        if isinstance(v, list):
            v = v[0] if v else ""
        if isinstance(v, dict):
            v = v.get("name") or v.get("url") or v.get("contentUrl") or v.get("@id") or ""
        return html.unescape(str(v or ""))

    def walk(d, depth=0):
        if depth > 12:
            return
        if isinstance(d, list):
            for x in d:
                walk(x, depth + 1)
        elif isinstance(d, dict):
            kinds = d.get("@type") if isinstance(d.get("@type"), list) else [d.get("@type")]
            if {"Product", "ProductGroup", "3DModel", "CreativeWork", "SoftwareApplication"} & {str(k) for k in kinds} \
                    and d.get("name"):
                offer = d.get("offers")
                offer = offer[0] if isinstance(offer, list) and offer else offer
                price = ""
                if isinstance(offer, dict) and (offer.get("price") or offer.get("lowPrice")) is not None:
                    price = ("%s %s" % (offer.get("price") or offer.get("lowPrice"), offer.get("priceCurrency") or "")).strip()
                url = value(d.get("url")) or (value(offer) if isinstance(offer, dict) else "")
                out.append({"url": _link(url, base) if url else "", "name": _name(value(d["name"])),
                            "image": _web(urljoin(base, value(d.get("image")))) if d.get("image") else "",
                            "price": price, "by": value(d.get("brand") or d.get("author") or d.get("creator"))[:60]})
                return                       # its related products are not on this page
            for v in d.values():
                walk(v, depth + 1)
    for n in root.all:
        if n.tag == "script" and "ld+json" in n.attrs.get("type", ""):
            try:
                walk(json.loads("".join(k for k in n.kids if isinstance(k, str))))
            except (ValueError, RecursionError):
                continue
    meta = {n.attrs.get("property") or n.attrs.get("name"): n.attrs.get("content", "") for n in root.all if n.tag == "meta"}
    one = "product" in meta.get("og:type", "").lower()
    if one and not out and _name(meta.get("og:title", "")):
        out.append({"url": "", "name": _name(meta["og:title"]), "image": _web(urljoin(base, meta.get("og:image", ""))),
                    "price": "", "by": ""})
    return [o for o in out if o["name"]], one or len(out) == 1


def cards_in(text: str, base: str, source: str = "", without: tuple[str, str] | None = None) -> list[OnlineAsset]:
    """The cards of a web page: every link that has a picture and a name. ``without`` is the text and address of
    the website's first page: a banner there is no search result when it stands on this page too."""
    banners = set()
    if without:
        _page_cards(*without, source, banners)
    return [c for c in _page_cards(text, base, source, set()) if c.page_url not in banners]


def _page_cards(text: str, base: str, source: str, banners: set) -> list[OnlineAsset]:
    root = _Page(text)
    for n in root.all:
        if n.tag == "base" and n.attrs.get("href"):
            try:
                base = urljoin(base, n.attrs["href"])
            except ValueError:
                pass
            break
    home = {_link(base, base).rstrip("/"), "%s://%s" % urlsplit(base)[:2]}
    links: dict[str, dict] = {}
    inside: dict[_Node, str] = {}            # every node inside a link: the page it leads to
    for n in root.all:
        if n.tag in _SKIP or n.up in inside and inside[n.up] is None:
            inside[n] = None                 # menus and footers
            continue
        url = inside.get(n.up, "")
        if n.tag == "a" and n.attrs.get("href"):
            url = _link(n.attrs["href"], base)
            if not url or url.rstrip("/") in home or host_of(url) != host_of(base) or _NOT_ITEMS.search(urlsplit(url).path):
                url = ""
            if url:
                got = links.setdefault(url, {"names": [], "images": [], "at": n, "alts": []})
                got["names"].append((_name(n.text()), n))
                got["alts"].append(_name(n.attrs.get("title", "")) or _name(n.attrs.get("aria-label", "")))
        inside[n] = url
        if not url:
            continue
        got = links[url]
        image = _picture(n, base)
        if image:
            if not got["images"]:
                got["at"] = n
            got["images"].append(image)
            got["alts"].append(_name(n.attrs.get("alt", "")))
        elif re.fullmatch(r"h[1-6]", n.tag):
            got["names"].insert(0, (_name(n.text()), n))

    pictured = {u for u, g in links.items() if g["images"]}
    count: dict[_Node, set] = {}             # which pictured links a box holds
    for u in links:
        n = links[u]["at"]
        while n is not None and u in pictured:
            count.setdefault(n, set()).add(u)
            n = n.up
    found = []
    for u, g in links.items():
        if u not in pictured:
            continue
        box = g["at"]                        # the largest box that holds only this one item
        while box.up is not None and len(count.get(box.up, ())) == 1 and box.up.tag not in ("body", "html", ""):
            box = box.up
        heads = [t for t, n in g["names"] if t and re.fullmatch(r"h[1-6]", n.tag)]
        words = [t for t, n in g["names"] if t]
        # a whole box as one link: its text is name, artist and price in one
        name = next(iter(heads), "") or min((w for w in words if len(w) > 3), key=len, default="")
        alt = next((a for a in g["alts"] if a), "")
        if not name or (not heads and _PRICE.search(name) and alt):
            name = alt or name
        if not name:                         # the name stands next to the picture, without a link
            name = next((_name(n.text()) for n in _under(box)
                         if re.fullmatch(r"h[1-6]", n.tag) or re.search(r"title|name", n.attrs.get("class", ""), re.I)), "")
        if not name:
            continue
        around = box.text()
        price = [m.group(0).strip(" .,") for m in _PRICE.finditer(around.replace(name, " "))]
        by = next(filter(None, (re.sub(r"(?i)^by\b:?\s*", "", n.text()) for n in _under(box) if re.search(
            r"(?:^|[\s_-])(?:artist|author|vendor|brand|creator|seller|by|byline)(?:$|[\s_-])",
            n.attrs.get("class", ""), re.I))), "")
        found.append((box.shape(), {"url": u, "name": name, "image": g["images"][0],
                                    "price": price[-1] if price else "",      # behind the old price stands the new one
                                    "by": by[:60]}))
    shapes: dict[tuple, int] = {}
    for s, _c in found:
        shapes[s] = shapes.get(s, 0) + 1
    lists = {s for s, k in shapes.items() if k >= 3}
    # of several lists those with prices are the items; the others are menus, makers and categories
    priced = {s for s in lists if 2 * sum(1 for t, c in found if t == s and c["price"]) > shapes[s]}
    if lists:                                # single pictures around a list are banners
        banners.update(c["url"] for s, c in found if s not in (priced or lists))
        found = [f for f in found if f[0] in (priced or lists)]
    rows = {c["url"]: c for _s, c in found}

    said, one = _said(root, base)
    if one and said:
        first = dict(said[0], url=_link(base, base))
        rows = {first["url"]: first, **{u: c for u, c in rows.items() if u != first["url"]}}
    else:
        for s in said:
            if s["url"] in rows:
                rows[s["url"]].update({k: s[k] for k in ("price", "by") if s[k]})
            elif s["url"]:
                rows[s["url"]] = s
    return [card(source, c["url"], c["name"], c["image"], c["price"], c["by"]) for c in rows.values()]


def _under(box: _Node):
    todo = [box]
    while todo:
        n = todo.pop()
        yield n
        todo.extend(k for k in reversed(n.kids) if isinstance(k, _Node))


def next_page(text: str, base: str) -> str:
    """Where the page after this one is, or ""."""
    root = _Page(text)
    for n in root.all:
        if n.tag in ("a", "link") and n.attrs.get("href") and (
                "next" in n.attrs.get("rel", "").lower().split()
                or n.tag == "a" and (re.search(r"(?:^|[\s_-])next(?:$|[\s_-])", n.attrs.get("class", ""), re.I)
                                     or re.fullmatch(r"next(?: page)?\s*[›»→>]*|[›»→]", n.text(), re.I))):
            url = _link(n.attrs["href"], base)
            if url and url != _link(base, base) and host_of(url) == host_of(base):
                return url
    return ""


def search_address(text: str, base: str) -> str:
    """The website's own search as an address with {q}, or ""."""
    root = _Page(text)
    for n in root.all:
        if n.tag == "script" and "ld+json" in n.attrs.get("type", ""):
            m = re.search(r'"urlTemplate"\s*:\s*"([^"]+)"|"target"\s*:\s*"([^"]+\{[^"]+)"', "".join(
                k for k in n.kids if isinstance(k, str)))
            url = re.sub(r"\{[^}]*\}", "{q}", (m.group(1) or m.group(2)).replace("\\/", "/"), count=1) if m else ""
            if "{q}" in url:
                url = urljoin(base, url)
                if host_of(url) == host_of(base):
                    return url
    for f in root.all:
        if f.tag != "form" or f.attrs.get("method", "get").lower() == "post":
            continue
        inputs = [n for n in _under(f) if n.tag == "input" and n.attrs.get("name")]
        words = next((n for n in inputs if n.attrs.get("type", "text").lower() in ("search", "text", "")
                      and (n.attrs.get("type") == "search" or re.fullmatch(
                          r"q|s|k|query|search\w*|keywords?|term|text|find", n.attrs["name"], re.I))), None)
        if words is None:
            continue
        hidden = [(n.attrs["name"], n.attrs.get("value", "")) for n in inputs if n.attrs.get("type") == "hidden"]
        for n in _under(f):                  # which part of the website is searched
            if n.tag == "select" and n.attrs.get("name"):
                options = [o for o in _under(n) if o.tag == "option" and "value" in o.attrs]
                chosen = next((o for o in options if "selected" in o.attrs), options[0] if options else None)
                if chosen is not None:
                    hidden.append((n.attrs["name"], chosen.attrs["value"]))
        try:
            url = _web(urljoin(base, f.attrs.get("action") or base))
        except ValueError:
            continue
        if url and host_of(url) == host_of(base):
            p = urlsplit(url)
            return urlunsplit((p.scheme, p.netloc, p.path, "&".join(
                x for x in (urlencode(hidden), quote_plus(words.attrs["name"]) + "={q}") if x), ""))
    return ""


def _feed(text: str, base: str, source: str) -> list[OnlineAsset]:
    if "<!ENTITY" in text[:5000]:
        return []
    try:
        root = ElementTree.fromstring(text.strip().encode("utf-8", "replace") if not text.lstrip().startswith("<?xml")
                                      else re.sub(r"^\s*<\?xml[^>]*\?>", "", text).encode("utf-8", "replace"))
    except ElementTree.ParseError:
        return []
    out = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        name = url = image = by = ""
        body = ""
        for n in item.iter():
            tag, text_ = n.tag.rsplit("}", 1)[-1], (n.text or "").strip()
            if tag == "title" and not name:
                name = _name(re.sub(r"<[^>]+>", "", text_))
            elif tag == "link" and not url and n.get("rel", "alternate") == "alternate":
                url = _link(n.get("href") or text_, base)
            elif tag in ("thumbnail", "content", "enclosure") and n.get("url") and not image and (
                    tag == "thumbnail" or "image" in (n.get("type") or n.get("medium") or "")):
                image = urljoin(base, n.get("url"))
            elif tag in ("creator", "author", "name") and text_ and not by:
                by = text_[:60]
            if tag in ("description", "encoded", "summary", "content"):
                body += text_
        if not image:
            image = next((p for p in (_picture(n, base) for n in _Page(body).all if n.tag == "img") if p), "")
        if name and url:
            out.append(card(source, url, name, image, "", by))
    return out


# ------------------------------------------------------------------ shops with a public product list
LOOK_THROUGH = 4                # Shopify pages of 250 products that are searched here


def _shopify(site: dict, number: int, size: int = PER_PAGE) -> list[OnlineAsset] | None:
    p = urlsplit(site["url"])
    root = "%s://%s" % (p.scheme, p.netloc)
    m = re.match(r"/(?:[\w-]+/)?collections/[^/]+", p.path)
    got = _json("%s%s/products.json?limit=%d&page=%d" % (root, m.group() if m else "", size, number))
    rows = got.get("products") if isinstance(got, dict) else None
    if not isinstance(rows, list):
        return None
    out = []
    for r in rows:
        try:
            image = r.get("image") or next((i["src"] for i in r.get("images") or []), "")
            image = image.get("src", "") if isinstance(image, dict) else image
            price = r.get("price") or next((v["price"] for v in r.get("variants") or []), "")
            out.append(card(site["id"], "%s/products/%s" % (root, quote(str(r["handle"]))), _name(str(r["title"])),
                            urljoin(root, image or ""), str(price), str(r.get("vendor") or "")))
        except (KeyError, TypeError, AttributeError):
            continue
    return out


def _woocommerce(site: dict, query: str, number: int) -> list[OnlineAsset] | None:
    p = urlsplit(site["url"])
    args = {"per_page": PER_PAGE, "page": number}
    if query:
        args["search"] = query
    rows = _json("%s://%s/wp-json/wc/store/v1/products?%s" % (p.scheme, p.netloc, urlencode(args)))
    if not isinstance(rows, list):
        return None
    out = []
    for r in rows:
        try:
            pr, image = r.get("prices") or {}, (r.get("images") or [{}])[0]
            price = ""
            if str(pr.get("price", "")).isdigit():
                unit = int(pr.get("currency_minor_unit") or 0)
                price = html.unescape("%s%.*f%s" % (pr.get("currency_prefix", ""), unit, int(pr["price"]) / 10 ** unit,
                                                    pr.get("currency_suffix", "")))
            out.append(card(site["id"], _link(r["permalink"], site["url"]), _name(re.sub(r"<[^>]+>", "", r["name"])),
                            image.get("thumbnail") or image.get("src") or "", price))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    return out


# ------------------------------------------------------------------ what the Online tab asks for
def read(site: dict, query: str = "", more: str = "") -> tuple[list[OnlineAsset], str, str]:
    """(cards, what to pass as ``more`` for the next page or "", a note for the user or "")

    Raises Refused when the page has to be opened in the website window."""
    query = " ".join(query.split())
    if more.startswith(("http://", "https://")):
        final, _kind, text = page(more)
        return cards_in(text, final, site["id"]), next_page(text, final), ""
    number = int(more or 1)
    if site["search"] and query:             # what the user said goes first
        final, _kind, text = page(site["search"].replace("{q}", quote_plus(query)))
        try:
            start = page(site["url"])
        except OnlineError:
            start = None
        got = cards_in(text, final, site["id"], (start[2], start[0]) if start else None)
        return got, next_page(text, final), ""
    final, kind, text = page(site["url"])
    if re.match(r"\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*(?:<\?.*?\?>\s*)*<(?:rss|feed|rdf:RDF)\b", text, re.S):
        return matching(_feed(text, final, site["id"]), query), "", ""
    here = dict(site, url=final)
    top = urlsplit(final).path.strip("/") == ""
    if re.search(r"cdn\.shopify\.com|Shopify\.theme", text) and (query or top or "/collections/" in final):
        if query:                            # these shops keep programs from their search page, not from the list
            all_, last = [], []
            for n in range(1, LOOK_THROUGH + 1):
                last = _shopify(here, n, 250)
                all_ += last or []
                if len(last or ()) < 250:
                    break
            if all_:
                return matching(all_, query), "", "" if len(last or ()) < 250 else (
                    "Looked through the %d products this shop lists first. " % len(all_) +
                    "For the others, open the website and take the cards from there.")
        else:
            got = _shopify(here, number)
            if got is not None:
                return got, str(number + 1) if len(got) >= PER_PAGE else "", ""
    if re.search(r"woocommerce", text, re.I) and (query or top):
        got = _woocommerce(here, query, number)
        if got is not None:
            return got, str(number + 1) if len(got) >= PER_PAGE else "", ""
    if not query:
        got = cards_in(text, final, site["id"])
        if len(got) < 3 and not any(c.extra["price"] for c in got):      # a banner or two
            raise Refused("%s has no cards AssetLoom can see without a browser" % host_of(final), final)
        return got, next_page(text, final), ""
    where = search_address(text, final)
    if not where and "/wp-content/" in text:
        p = urlsplit(final)
        where = "%s://%s/?s={q}" % (p.scheme, p.netloc)
    if where:
        url, _kind, found = page(where.replace("{q}", quote_plus(query)))
        got = cards_in(found, url, site["id"], (text, final))
        first = {c.page_url for c in cards_in(text, final)}
        # the same items whatever is looked for, or a page without the words: the browser fills in the results
        same = len(got) >= 3 and sum(c.page_url in first for c in got) > 0.8 * len(got) and not matching(got, query)
        if same or not got and not re.search(r"\b(?:no|0|nothing|zero|did not|didn't|couldn't)\b[^.<>]{0,60}"
                                             r"\b(?:result|match|found|find|product|item)", _Page(found).root.text(), re.I):
            raise Refused("%s shows its results only in a browser" % host_of(final), url)
        return got, next_page(found, url), ""
    got = cards_in(text, final, site["id"])
    if not got:
        raise Refused("%s has no cards AssetLoom can see without a browser" % host_of(final), final)
    return matching(got, query), "", ("AssetLoom found no search on this website, so it looked through its first page. "
                                      "Edit website lets you give the search address.")
