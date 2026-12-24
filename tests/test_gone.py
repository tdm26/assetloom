"""Help for a missing product that is no longer sold."""
import time

from assetloom import gone, missing, owned


def _checker(names):
    c = owned.Checker.__new__(owned.Checker)
    c.products, c.by_sku, c.by_word = [], {}, {}
    for i, n in enumerate(names):
        ws = set(owned.words(n))
        c.products.append((n, "DAZ 3D", "", 3, ws))
        for w in ws:
            c.by_word.setdefault(w, set()).add(i)
    return c


DRESSES = ["Amber Dress for Genesis 9", "Ruby Cocktail Dress for Genesis 9", "Opal Dress for Genesis 8 Female",
           "Mens Cocktail Suit", "Jade Dress", "Cocktail Bar", "Cocktail Shoes", "Cocktail Glasses", "Lily Dress for Genesis 9"]


def test_similar_is_the_same_kind_for_the_same_figure():
    c = _checker(DRESSES + ["Scarlett Cocktail Dress for Genesis 9"])
    assert gone.kind_words(c, "dForce Scarlett Cocktail Dress") == ["cocktail", "dress"]
    got = [n for n, _s, _k in gone.similar(c, "Scarlett Cocktail Dress for Genesis 9")]
    assert got[0] == "Ruby Cocktail Dress for Genesis 9" and "Opal Dress for Genesis 8 Female" not in got
    assert "Scarlett Cocktail Dress for Genesis 9" not in got
    assert gone.similar(c, "WindField") == [] and gone.similar_to_buy(c, missing.DEFAULT_STORES, "WindField") == []


def test_links_lead_to_the_makers_and_the_stores_own_pages():
    assert gone.from_account({"name": "x", "sku": "83137", "store": "DAZ 3D"})[0][1].endswith("/downloader/customer/files#prod_83137")
    assert gone.from_account({"name": "x", "sku": "1", "store": "Renderosity"}) == []
    urls = [u for _l, u in gone.by_maker(missing.DEFAULT_STORES, "Sparkman")]
    assert "https://www.daz3d.com/catalogsearch/result/?q=Sparkman" in urls and all("Sparkman" in u for u in urls)
    assert gone.by_maker(missing.DEFAULT_STORES, "") == []


def test_marking_and_the_link_keep_the_name():
    s = {}
    gone.mark(s, "dforce-SoleMioG8F", True)
    assert gone.is_gone(s, "dForce Sole Mio") and not gone.is_gone(s, "Sole")
    gone.mark(s, "dForce Sole Mio", False)
    assert not gone.is_gone(s, "dforce-SoleMioG8F")
    lead = {"name": "A & B's #2", "vendor": "V+W", "sku": "7", "store": "DAZ 3D"}
    assert gone.read_link(gone.link(lead)) == lead


def test_a_download_you_still_have_is_found(tmp_path):
    for n in ("IM00083137-01_DirtyDishes.zip", "dForce Scarlett Cocktail Dress G9.rar", "Hat.zip"):
        (tmp_path / n).write_bytes(b"x")
    def find(**k):
        return [p.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for p in gone.downloads_like(k, [str(tmp_path), ""])]
    assert find(name="Other", sku="83137", store="DAZ 3D") == ["IM00083137-01_DirtyDishes.zip"]
    assert find(name="dForce Scarlett Cocktail Dress") == ["dForce Scarlett Cocktail Dress G9.rar"]
    assert find(name="Red Hat Stand") == []


def test_window(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom import config
    from assetloom.db import Index
    from assetloom.ui import workflow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "l.sqlite"))
    monkeypatch.setattr(config, "save", lambda s: None)
    Index(config.DB_PATH).conn.close()
    (tmp_path / "Scarlett Dress.zip").write_bytes(b"x")

    class Win(QWidget):
        settings = {"install_from": str(tmp_path)}
    win = Win()
    d = workflow.GoneDialog(win, {"name": "Scarlett Dress", "vendor": "Sparkman", "sku": "", "store": ""})
    end = time.time() + 20
    while d.busy() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    text = d.page.toPlainText()
    assert "You may still have the download" in text and "Sparkman" in text and "Product Library" in text
    d.sold_out.setChecked(True)
    assert gone.is_gone(win.settings, "Scarlett Dress")
    d.close()
