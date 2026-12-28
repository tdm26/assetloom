"""Cards saved with the Brave extension: how they arrive, what is kept of them, and the Online tab."""
import json
import os
import urllib.error
import urllib.request

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assetloom import bravecards

CARDS = {"format": "CRF-ASSETLOOM-SYNC", "assets": [
    {"id": "a", "name": "Velvet  Dress for Genesis 9", "artist": "Nirvy", "sku": "99", "compatible": "Genesis 9",
     "imageUrl": "https://pictures.test/a.jpg", "sourceUrl": "https://www.daz3d.com/velvet-dress", "savedAt": 1797203326633},
    {"id": "b", "name": "Castle <b>Hall</b>", "imageUrl": "javascript:alert(1)", "sourceUrl": "https://files.example/castle"},
    {"id": "a", "name": "twice"}, {"id": "c", "name": ""}, "nonsense"],
    "sources": {"a": {"exact": [{"url": "https://files.example/dress"}]}}}


@pytest.fixture(autouse=True)
def _own_list(tmp_path, monkeypatch):
    monkeypatch.setattr(bravecards, "PATH", str(tmp_path / "cards.json"))


def post(port, data, origin="chrome-extension://abc", path="/brave-cards"):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(data).encode(),
                                 {"Origin": origin} if origin else {})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_what_is_kept():
    bravecards.save(bravecards.clean(CARDS))
    dress, castle = bravecards.assets()
    assert dress.name == "Velvet Dress for Genesis 9" and dress.page_url == "https://www.daz3d.com/velvet-dress"
    assert dress.extra["about"].splitlines()[0] == "By Nirvy"
    assert castle.thumb_url == "" and castle.page_url == ""            # no shop: looked for by name instead
    with open(bravecards.PATH, encoding="utf-8") as fh:
        assert "files.example/dress" not in fh.read()
    assert [a.name for a in bravecards.assets("nirvy genesis")] == [dress.name]
    assert not bravecards.is_shop("https://daz3d.com.example.org/x") and not bravecards.is_shop("https://notdaz3d.com/x")


@pytest.mark.parametrize("name,words", [("Velvet Dress for Genesis 9", "Velvet Dress"), ("dForce Suit: Red", "dForce Suit Red"),
                                        ("Pose for Two", "Pose for Two"), ("Hair for G8F", "Hair")])
def test_words_for_the_library(name, words):
    assert bravecards.library_words(name) == words


def test_only_an_extension_can_send():
    came = []
    r = bravecards.Receiver(lambda n, first: came.append((n, first)), port=0)
    try:
        assert post(r.port, CARDS, "https://website.example") == 403 and post(r.port, CARDS, None) == 403
        assert post(r.port, CARDS, path="/") == 403
        assert post(r.port, {"format": "other"}) == 400 and post(r.port, [1]) == 400
        assert not bravecards.known()
        assert post(r.port, CARDS) == 200 and post(r.port, CARDS) == 200
        assert came == [(2, True)]                                     # the same list again is no news
        assert post(r.port, dict(CARDS, assets=[])) == 200
        assert came[-1] == (0, False) and bravecards.load() == []
    finally:
        r.stop()


def test_in_the_window(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from assetloom import config, online
    from assetloom.ui import online_window
    app = QApplication.instance() or QApplication([])
    opened, wanted = [], []
    monkeypatch.setattr(online_window.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    monkeypatch.setattr(online, "download_file", lambda *a, **k: (_ for _ in ()).throw(online.OnlineError("off")))
    w = online_window.OnlineWindow(dict(config.DEFAULTS), None, {"source": "brave"})
    w.find.connect(wanted.append)
    assert w.grid.count() == 1 and "No cards have arrived" in w.grid.item(0).text()
    assert w.dl.isHidden() and w.type.isHidden() and not w.mine.isHidden()

    backup = tmp_path / "backup.json"
    backup.write_text(json.dumps(dict(CARDS, format="CRF-FAVORITES-BACKUP")), encoding="utf-8")
    monkeypatch.setattr(online_window.QFileDialog, "getOpenFileName", lambda *a: (str(backup), ""))
    w.load_cards_file()
    assert [w.grid.item(i).text() for i in range(2)] == ["Velvet Dress for Genesis 9", "Castle <b>Hall</b>"]
    w.grid.setCurrentRow(0)
    w.page.click()
    w.mine.click()
    assert opened == ["https://www.daz3d.com/velvet-dress"] and wanted == ["Velvet Dress"]
    w.grid.setCurrentRow(1)
    assert not w.page.isEnabled() and w.name.textFormat() == Qt.PlainText
    w.shops.click()
    assert "Castle" in opened[1] and "daz3d.com" in opened[1]

    bravecards.save(bravecards.clean(dict(CARDS, assets=CARDS["assets"][1:2])))
    w.cards_changed()
    assert w.grid.count() == 1 and w.current.name == "Castle <b>Hall</b>"         # still the one that was picked
    w.source.setCurrentIndex(w.source.findData("poliigon"))
    assert not w.type.isHidden() and w.mine.isHidden() and w.grid.count() == 0
    w.pool.waitForDone()
    app.processEvents()
    w.close()
