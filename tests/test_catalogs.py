"""A website as a catalog: its public list, matched with the lists of the shops."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assetloom import catalogs, config, online, shoppages, sites

from test_sites import shown, tab, web  # noqa: F401  (fixtures)

DAZ, ROSITY, HUB = (s[2] for s in catalogs.SHOPS)
SITE = {"id": "site-c", "name": "Catalog", "url": "https://list.test/", "search": "", "catalog": True}


def urls(*all_):
    return "<urlset>%s</urlset>" % "".join("<url><loc>%s</loc></url>" % u for u in all_)


def index(*all_):
    return "<?xml version='1.0'?><sitemapindex>%s</sitemapindex>" % "".join("<sitemap><loc>%s</loc></sitemap>" % u for u in all_)


def item(slug, title, image):
    return ("<url><loc>https://list.test/products/%s</loc><image:image><image:loc>https://list.test/%s</image:loc>"
            "<image:title>%s</image:title></image:image></url>" % (slug, image, title))


@pytest.fixture
def lists(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(catalogs, "PATH", str(tmp_path / "lists.sqlite"))
    monkeypatch.setattr(catalogs, "_wait", lambda s, stopped: None)
    web_ = {
        DAZ: index("https://www.daz3d.com/s1.xml"),
        "https://www.daz3d.com/s1.xml": urls("https://www.daz3d.com/velvet-dress-for-genesis-9", "https://www.daz3d.com/mara-for-genesis-8-female",
                                             "https://www.daz3d.com/forums/velvet"),
        ROSITY: index("https://www.renderosity.com/sitemap/vendors", "https://www.renderosity.com/sitemap/marketplace/products/1"),
        "https://www.renderosity.com/sitemap/marketplace/products/1": urls("https://www.renderosity.com/marketplace/products/7/velvet-dress-for-genesis-9"),
        HUB: index("https://www.renderhub.com/site-map/sitemap-products-1.xml"),
        "https://www.renderhub.com/site-map/sitemap-products-1.xml": urls("https://www.renderhub.com/ion/castle-hall"),
        "https://list.test/robots.txt": "User-agent: *\nAllow: /\nSitemap: https://list.test/sitemap.xml",
        "https://list.test/sitemap.xml": index("https://list.test/posts.xml", "https://list.test/products_1.xml"),
        "https://list.test/products_1.xml": "<urlset>" + item("hall", "Castle Hall", "a.png") + item("mara", "Mara for G8F", "b.png") + item(
            "x", "Tom &amp;amp; Jerry 100%", "c.png") + item("dress", "Velvet Dress for Genesis 9", "d.png") + "</urlset>"}
    asked = []

    def get(url, accept="", biggest=0):
        asked.append(url)
        if url not in web_:
            raise online.OnlineError("%s: HTTP Error 404" % url)
        return url, "text/xml", web_[url]
    monkeypatch.setattr(sites, "_get", get)
    return web_, asked


def test_items_and_who_sells_them(lists):
    _web, asked = lists
    assert not catalogs.ready() and catalogs.sellers("Castle Hall") == []
    said = []
    assert catalogs.update(SITE, said.append) == "" and catalogs.ready() and said[-1].startswith("Matching")
    cards, total, found = catalogs.search(SITE)
    assert (total, found) == (4, 3) and [c.name for c in cards] == ["Velvet Dress for Genesis 9", "Tom & Jerry 100%", "Mara for G8F", "Castle Hall"]
    dress, tom, mara, hall = cards
    assert [(s["shop"], s["sure"]) for s in dress.extra["sellers"]] == [("DAZ 3D", True), ("Renderosity", True)]
    assert [(s["shop"], s["sure"]) for s in mara.extra["sellers"]] == [("DAZ 3D", False)]
    assert hall.page_url == "https://www.renderhub.com/ion/castle-hall"
    assert tom.extra["sellers"] == [] and tom.page_url == "" and tom.thumb_url == "https://list.test/c.png"
    assert [c.name for c in catalogs.search(SITE, "dress velvet")[0]] == ["Velvet Dress for Genesis 9"]
    assert [c.name for c in catalogs.search(SITE, "100%")[0]] == ["Tom & Jerry 100%"]
    assert [c.name for c in catalogs.search(SITE, "", "missing")[0]] == ["Tom & Jerry 100%"]
    assert len(catalogs.search(SITE, "", "found", 1)[0]) == 2
    with open(catalogs.PATH, "rb") as fh:
        assert b"list.test/products/" not in fh.read()       # its own pages are not kept
    n = len(asked)
    catalogs.update(SITE)
    assert len(asked) == n                                   # a week
    assert shoppages.find("Castle Hall")["shop"] == "RenderHub" and len(asked) == n
    catalogs.forget(SITE["id"])
    assert catalogs.search(SITE)[1:] == (0, 0)


def test_when_a_list_can_not_be_had(lists, monkeypatch):
    web_, _asked = lists
    kept = web_.pop(ROSITY)
    assert "Renderosity" in catalogs.update(SITE)            # the other shops do
    assert len(catalogs.search(SITE)[0][0].extra["sellers"]) == 1
    web_[ROSITY] = kept
    assert catalogs.update(SITE) == "" and len(catalogs.search(SITE)[0][0].extra["sellers"]) == 2
    with pytest.raises(online.OnlineError):
        catalogs.update(dict(SITE, id="site-d", url="https://none.test/"))
    monkeypatch.setattr(catalogs, "FRESH", -1)
    with pytest.raises(catalogs.Stopped):
        catalogs.update(SITE, stopped=lambda: True)


def test_names_written_two_ways():
    for a, b in (("Mara for G8F", "mara-genesis-8-female"), ("Boots for Genesis 3 Female(s)", "boots-for-genesis-3-female"),
                 ("Suit G8.1M", "suit-for-genesis-8-1-males")):
        assert catalogs.loose(a) == catalogs.loose(b) != ""
    assert catalogs.loose("Mara for G8F") != catalogs.loose("Mara for G8M") and catalogs.loose("The Dress") == ""


def test_the_page_of_a_catalog(web, tab, lists, monkeypatch):  # noqa: F811
    from assetloom.ui import online_window
    make, until = tab
    s = sites.add("list.test", catalog=True)
    assert sites.add("https://daz3ddl.com/")["catalog"] and not sites.add("other.test")["catalog"]
    opened = []
    monkeypatch.setattr(online_window.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    w = make({"source": s["id"]})
    until(lambda: len(shown(w)) == 4)
    assert shown(w)[0].endswith("\nDAZ 3D, Renderosity") and shown(w)[1].endswith("\nCouldn't find")
    assert "3" in w.status.text() and not w.browse.isVisible() and not w.page.isVisible()
    w.grid.setCurrentRow(0)
    assert w.sells.text() == "Open at DAZ 3D" and w.others[0].text() == "Open at Renderosity" and not w.others[1].isVisible()
    w.open_seller()
    w.others[0].click()
    assert [u.split("/")[2] for u in opened] == ["www.daz3d.com", "www.renderosity.com"]
    w.grid.setCurrentRow(1)
    assert w.sells.text() == "Search the shops" and not w.others[0].isVisible()
    w.open_seller()
    assert "duckduckgo.com" in opened[-1] and "list.test" not in opened[-1]
    w.only.setCurrentIndex(w.only.findData("missing"))
    until(lambda: len(shown(w)) == 1)
