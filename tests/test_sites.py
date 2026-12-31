"""The user's own websites in the Online tab: what is read from each kind, and the page."""
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assetloom import config, online, sites

ITEMS = ["Velvet Dress", "Castle Hall", "Red Boots", "Long Hair", "Oak Table"]


def box(name, n=1, price="$12.95"):
    slug = name.lower().replace(" ", "-")
    return """<li class="product item-%d"><a href="/item/%s?utm_source=x"><img src="data:image/gif;base64,R0" data-src="/pic/%s.png" alt="Preview"></a>
      <h3 class="title"><a href="/item/%s">%s</a></h3><span class="vendor">by Nirvy</span>
      <del>$20.00</del> <b>%s</b> <a href="/cart/add/%d"><img src="/pic/cart.png">Add to cart</a>""" % (n, slug, slug, slug, name, price, n)


def html(items, extra="", form=True):
    return """<!doctype html><html><head><title>Shop</title></head><body>
      <header><a href="/"><img src="/pic/logo.png" alt="My shop"></a></header>
      <nav><a href="/men"><img src="/pic/men.png">Men things</a></nav>%s
      <a href="/summer-sale"><img src="/pic/banner.png" alt="Summer sale is on"></a>
      <ul>%s</ul>%s<footer><a href="/partners"><img src="/pic/p.png">Our partners</a></footer></body></html>""" % (
        '<form action="/find"><input type="hidden" name="lang" value="en"><input type="search" name="words"></form>' if form else "",
        "".join(box(x, i) for i, x in enumerate(items)), extra)


def png():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 60, 60)).save(out, "PNG")
    return out.getvalue()


class Web(BaseHTTPRequestHandler):
    asked = []

    def log_message(self, *_a):
        pass

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        host = self.headers["Host"].split(":")[0]
        Web.asked.append((host, self.path, self.headers["User-Agent"]))
        code, kind, body = self.answer(host, u.path, q)
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def answer(self, host, path, q):
        page, js, none = "text/html; charset=utf-8", "application/json", (404, "text/plain", "")
        if path.startswith("/pic/"):
            return 200, "image/png", png()
        if host == "plain.localhost":
            if path == "/robots.txt":
                return 200, "text/plain", "User-agent: *\nDisallow: /closed"
            if path == "/find":
                got = [x for x in ITEMS if q["words"].lower() in x.lower()]
                return 200, page, html(got, "" if got or q["words"] == "script" else "<p>No results found</p>")
            if path == "/closed":
                return 200, page, html(ITEMS)
            if path == "/" and q.get("page") == "2":
                return 200, page, html(["Blue Hat", "Green Hat", "Black Hat"])
            return 200, page, html(ITEMS, '<a rel="next" href="/?page=2">2</a>')
        if host == "nosearch.localhost":
            return (200, page, html(ITEMS, form=False)) if path == "/" else none
        if host == "shopify.localhost":
            if path == "/robots.txt":
                return 200, "text/plain", "User-agent: *\nDisallow: /search"
            if path.endswith("/products.json"):
                return 200, js, json.dumps({"products": [
                    {"title": x, "handle": x.lower().replace(" ", "-"), "vendor": "Nirvy",
                     "images": [{"src": "//cdn.test/%d.png" % i}], "variants": [{"price": "9.50"}]}
                    for i, x in enumerate(ITEMS)] if q["page"] == "1" else []})
            return 200, page, '<script src="https://cdn.shopify.com/x.js"></script>'
        if host == "woo.localhost":
            if path == "/wp-json/wc/store/v1/products":
                return 200, js, json.dumps([
                    {"name": x + " &#8211; HD", "permalink": "http://woo.localhost/p/%d" % i, "images": [{"thumbnail": "http://woo.localhost/pic/a.png"}],
                     "prices": {"price": "1250", "currency_minor_unit": 2, "currency_prefix": "&euro;", "currency_suffix": ""}}
                    for i, x in enumerate(ITEMS) if q.get("search", "").lower() in x.lower()])
            return 200, page, '<body class="woocommerce">hello</body>'
        if host == "feed.localhost":
            return 200, "application/rss+xml", """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>News</title>
              <item><title>Velvet Dress</title><link>http://feed.localhost/1</link><description>&lt;img src="/pic/1.png"&gt; new</description></item>
              <item><title>Castle Hall</title><link>http://feed.localhost/2</link></item></channel></rss>"""
        if host == "refuses.localhost":
            return 403, page, "no"
        if host == "script.localhost":
            return 200, page, "<div id=app></div><script src=/app.js></script>"
        return none


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(sites, "PATH", str(tmp_path / "online-sites.json"))
    monkeypatch.setattr(sites, "KEPT", str(tmp_path / "online-sites"))
    monkeypatch.setattr(online, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("NO_PROXY", "localhost,.localhost,127.0.0.1")
    monkeypatch.setenv("no_proxy", "localhost,.localhost,127.0.0.1")
    monkeypatch.setattr(sites, "_pages", {})
    monkeypatch.setattr(sites, "_robots", {})
    # Windows doesn't know names under localhost
    import socket
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, *a, **k: real("127.0.0.1" if str(h).endswith(".localhost") else h, *a, **k))
    Web.asked.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield lambda host, path="/", **k: sites.add("http://%s.localhost:%d%s" % (host, server.server_port, path), **k)
    server.shutdown()
    server.server_close()


def names(cards):
    return [c.name for c in cards]


def test_the_list(web):
    a = sites.add("www.example.com/figures")
    assert a["url"] == "https://www.example.com/figures" and a["name"] == "example.com"
    for bad in ("", "nonsense", "javascript:alert(1)", "file:///c:/x"):
        with pytest.raises(ValueError):
            sites.add(bad)
    with pytest.raises(ValueError, match="already"):
        sites.add("https://www.example.com/figures/")
    with pytest.raises(ValueError, match="{q}"):
        sites.add("other.com", search="https://other.com/search")
    b = sites.add("example.com/hair", "Hair", site_id=a["id"])
    assert sites.all_sites() == [b] and b["id"] == a["id"]
    sites.keep(a["id"], [sites.card(a["id"], "https://example.com/1", "One")])
    sites.remove(a["id"])
    assert sites.all_sites() == [] == sites.kept(a["id"])


def test_a_plain_page(web):
    s = web("plain")
    cards, more, note = sites.read(s)
    assert names(cards) == ITEMS and not note          # no menu, banner, logo or cart
    c = cards[0]
    assert c.page_url.endswith("/item/velvet-dress") and c.thumb_url.endswith("/pic/velvet-dress.png")
    assert c.extra == {"price": "$12.95", "by": "Nirvy"}
    assert names(sites.read(s, "", more)[0]) == ["Blue Hat", "Green Hat", "Black Hat"]
    assert names(sites.read(s, "velvet")[0]) == ["Velvet Dress"]
    assert ("plain.localhost", "/find?lang=en&words=velvet") in [a[:2] for a in Web.asked]
    assert all(a[2].startswith("AssetLoom/") for a in Web.asked)
    assert sites.read(s, "zebra")[0] == []
    with pytest.raises(sites.Refused):                 # the results come from a script
        sites.read(s, "script")


def test_the_search_address_of_the_user(web):
    s = web("nosearch")
    cards, _more, note = sites.read(s, "hair")
    assert names(cards) == ["Long Hair"] and "no search" in note
    s = web("plain", "/x", search="")
    s = sites.add(s["url"], search=s["url"].replace("/x", "/find") + "?words={q}", site_id=s["id"])
    assert names(sites.read(s, "red boots")[0]) == ["Red Boots"]


def test_shops_with_a_list(web):
    s = web("shopify")
    cards = sites.read(s)[0]
    assert names(cards) == ITEMS and cards[0].thumb_url == "http://cdn.test/0.png"
    assert cards[0].extra == {"price": "9.50", "by": "Nirvy"} and cards[0].page_url.endswith("/products/velvet-dress")
    assert names(sites.read(s, "hair")[0]) == ["Long Hair"]
    assert not [a for a in Web.asked if a[1].startswith("/search")]
    cards = sites.read(web("woo"), "castle")[0]
    assert names(cards) == ["Castle Hall \u2013 HD"] and cards[0].extra["price"] == "\u20ac12.50"


def test_a_feed(web):
    s = web("feed")
    cards = sites.read(s)[0]
    assert names(cards) == ["Velvet Dress", "Castle Hall"] and cards[0].thumb_url.endswith("/pic/1.png")
    assert names(sites.read(s, "castle")[0]) == ["Castle Hall"]


def test_a_website_that_refuses(web):
    for host, path in (("refuses", "/"), ("script", "/"), ("plain", "/closed")):
        with pytest.raises(sites.Refused) as e:
            sites.read(web(host, path))
        assert e.value.url.endswith(path)
    assert not [a for a in Web.asked if a[1] == "/closed"]


def test_odd_pages():
    assert sites.cards_in("", "https://a.com/") == [] == sites.cards_in("<a href='http://[bad'><img src=x>Name here</a>", "https://a.com/")
    deep = "<div>" * 1500 + '<a href="/x"><img src="/p.png" alt="Deep thing"></a>'
    assert names(sites.cards_in(deep, "https://a.com/")) == ["Deep thing"]
    one = """<meta property="og:type" content="product"><script type="application/ld+json">{"@type":"Product","name":"Velvet Dress",
      "image":["/a.jpg"],"offers":{"price":12.5,"priceCurrency":"USD"},"brand":{"name":"Nirvy"}}</script>"""
    c, = sites.cards_in(one, "https://a.com/dress")
    assert (c.name, c.page_url, c.thumb_url, c.extra) == ("Velvet Dress", "https://a.com/dress", "https://a.com/a.jpg",
                                                          {"price": "12.5 USD", "by": "Nirvy"})
    whole = "".join('<a class=card href="/m/%d"><img srcset="/s.jpg 100w, /m.jpg 400w, /l.jpg 2000w" alt="Model %d"><p>Model %d</p><p>$%d.00</p></a>'
                    % (i, i, i, i + 3) for i in range(4))
    got = sites.cards_in(whole, "https://a.com/")
    assert names(got) == ["Model 0", "Model 1", "Model 2", "Model 3"] and got[0].thumb_url == "https://a.com/m.jpg"
    assert got[1].extra["price"] == "$4.00"


def test_items_and_the_lists_around_them():
    menu = "".join('<div class="m"><a href="/menu/%d"><img src="/icons/a.png">Menu part %d</a></div>' % (i, i) for i in range(5))
    makers = "".join('<div class="who"><a href="/makers/%d"><img src="/u%d.png">Maker %d</a></div>' % (i, i, i) for i in range(5))
    items = "".join('<div class="tile"><a href="/p/%d"><img src="/%d.png" alt=""></a><a href="/p/%d">Dress %d</a><div class="tile-byline">'
                    '<span class="tile-by">By </span><a href="/makers/1">Nirvy</a></div>$5.00</div>' % (i, i, i, i) for i in range(4))
    got = sites.cards_in(menu + items + makers, "https://a.com/")
    assert names(got) == ["Dress 0", "Dress 1", "Dress 2", "Dress 3"] and got[0].extra == {"price": "$5.00", "by": "Nirvy"}
    assert names(sites.cards_in(menu + makers, "https://a.com/"))[0] == "Maker 0"        # the menu has icons only
    form = '<form action="/s"><select name="in"><option value="all"><option value="shop" selected></select><input name="q"></form>'
    assert sites.search_address(form, "https://a.com/") == "https://a.com/s?in=shop&q={q}"


def test_kept_cards(web):
    c = lambda n, price="": sites.card("site-1", "https://a.com/%d" % n, "Thing %d" % n, "https://a.com/%d.png" % n, price)
    assert sites.keep("site-1", [c(1), c(2)]) == (2, 2)
    assert sites.keep("site-1", [c(2, "$5"), c(3)]) == (1, 3)
    assert names(sites.kept("site-1")) == ["Thing 2", "Thing 3", "Thing 1"] and sites.kept("site-1")[0].extra["price"] == "$5"


@pytest.fixture
def tab(web):
    from PySide6.QtWidgets import QApplication
    from assetloom.ui import online_window
    app = QApplication.instance() or QApplication([])
    made = []

    def make(state):
        w = online_window.OnlineWindow(dict(config.DEFAULTS), None, state)
        made.append(w)
        w.resize(1100, 700)
        w.show()
        return w

    def until(what, seconds=15):
        end = time.time() + seconds
        while not what() and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        assert what()
    yield make, until
    for w in made:
        w.pool.waitForDone(5000)
        w.close()
        w.deleteLater()
    app.processEvents()


def shown(w):
    return [w.grid.item(i).text() for i in range(w.grid.count())]


def test_the_page(web, tab, monkeypatch):
    from assetloom.ui import online_window
    make, until = tab
    s, no = web("plain"), web("refuses", name="Closed shop")
    opened = []
    monkeypatch.setattr(online_window.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    w = make({"source": s["id"], "query": "hair"})
    until(lambda: shown(w) == ["Long Hair"])
    assert not w.dl.isVisible() and not w.type.isVisible() and w.edit.isVisible()
    assert w.state()["source"] == s["id"]
    w.query.clear()
    w.search()
    until(lambda: shown(w) == ITEMS and w.next.isVisible())
    w.show_more()
    until(lambda: len(shown(w)) == 8 and not w.next.isVisible())
    w.grid.setCurrentRow(0)
    assert "$12.95" in w.meta.text()
    w.open_page()
    assert opened == [w.current.page_url]
    until(lambda: os.path.exists(online.thumb_cache_path(w.current) + ".png"))

    w.source.setCurrentIndex(w.source.findData(no["id"]))
    until(lambda: "Closed shop doesn't let" in w.status.text())
    sites.keep(no["id"], [sites.card(no["id"], "https://a.com/1", "Taken by hand")])
    w.search()
    until(lambda: shown(w) == ["Taken by hand"])
    monkeypatch.setattr(online_window.QMessageBox, "question", lambda *a: online_window.QMessageBox.Yes)
    w.remove_site()
    assert w.source.findData(no["id"]) < 0 and w.source.currentData() == "polyhaven" and w.dl.isVisible()


def test_adding(web, tab):
    from assetloom.ui import online_window
    d = online_window.SiteDialog()
    d.url.setText("nonsense")
    d.accept()
    assert d.site is None and "not a web address" in d.wrong.text()
    d.url.setText("example.com")
    d.accept()
    assert d.site == sites.all_sites()[0]


def test_the_page_that_sells_it(web, tmp_path, monkeypatch):
    from assetloom import shoppages
    monkeypatch.setattr(shoppages, "PATH", str(tmp_path / "shops.json"))
    asked = []

    def page(url):
        asked.append(url)
        product = lambda n: '<script type="application/ld+json">{"@type":"Product","name":"%s","offers":{"price":16.99,"priceCurrency":"USD"}}</script>' % n
        if url.endswith("/xx-velvet-dress-for-genesis-9"):
            return url, "text/html", product("XX Velvet Dress for Genesis 9")
        if url.endswith("/xx-other"):
            return url, "text/html", product("Something else")
        raise online.OnlineError("daz3d.com: %s" % ("HTTP Error 404" if "broken" not in url else "timed out"))
    monkeypatch.setattr(sites, "page", page)
    monkeypatch.setattr(sites, "read", lambda s, q: ([sites.card("shop", "https://www.renderhub.com/a/x", "RKS Gina XX for Genesis 9"),
                                                      sites.card("shop", "https://www.renderhub.com/a/g", "Gina XX for Genesis 9", price="$9")], "", ""))
    assert shoppages.find("XX Velvet Dress for Genesis 9 (Repost)") == {"url": "https://www.daz3d.com/xx-velvet-dress-for-genesis-9",
                                                                        "shop": "DAZ 3D", "price": "16.99 USD"}
    assert shoppages.find("Gina XX for Genesis 9")["url"] == "https://www.renderhub.com/a/g"
    assert shoppages.find("XX Other") is None and shoppages.find("XX broken") is None
    n = len(asked)
    assert shoppages.find("xx velvet dress for genesis 9")["shop"] == "DAZ 3D" and shoppages.find("XX Other") is None
    assert len(asked) == n                               # both are remembered
    shoppages.find("XX broken")
    assert len(asked) == n + 1                           # no answer is asked for again


def test_a_card_leads_to_the_shop(web, tab, monkeypatch):
    from assetloom.ui import online_window
    make, until = tab
    s = web("feed")                                      # its items have no price
    opened = []
    monkeypatch.setattr(online_window.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    monkeypatch.setattr(online_window.shoppages, "find", lambda n: {"url": "https://www.daz3d.com/velvet-dress", "shop": "DAZ 3D",
                                                                    "price": "$5"} if n == "Velvet Dress" else None)
    w = make({"source": s["id"]})
    until(lambda: len(shown(w)) == 2)
    w.grid.setCurrentRow(0)
    w.open_seller()                                      # pressed before the answer is there
    until(lambda: opened == ["https://www.daz3d.com/velvet-dress"])
    assert w.sells.text() == "Open at DAZ 3D  ($5)" and w.sells.isVisible()
    w.grid.setCurrentRow(1)
    until(lambda: w.sells.text() == "Search the shops")
    w.open_shop()
    assert "duckduckgo.com" in opened[1] and "daz3d.com" in opened[1]
    w.open_page()
    assert opened[2].endswith("/2")
