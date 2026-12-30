"""Cards saved with the Brave extension: how they arrive, what is kept of them, and the Online tab."""
import io
import json
import os
import urllib.error
import urllib.request

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assetloom import bravecards, online

CARDS = {"format": "CRF-ASSETLOOM-SYNC", "assets": [
    {"id": "a", "name": "Velvet  Dress for Genesis 9", "artist": "Nirvy", "sku": "99", "compatible": "Genesis 9",
     "imageUrl": "https://pictures.test/a.jpg", "sourceUrl": "https://www.daz3d.com/velvet-dress", "savedAt": 1797203326633},
    {"id": "b", "name": "Castle <b>Hall</b>", "imageUrl": "javascript:alert(1)", "sourceUrl": "https://files.example/castle"},
    {"id": "a", "name": "twice"}, {"id": "c", "name": ""}, "nonsense"],
    "sources": {"a": {"exact": [{"url": "https://files.example/dress", "confidence": 99},
                                {"url": "https://www.renderosity.com/dress", "confidence": 80},
                                {"url": "https://renderosity.com/other", "confidence": 70},
                                {"url": "https://www.daz3d.com/again", "confidence": 90}, 7],
                "similar": [{"url": "https://blendermarket.com/similar", "title": "Similar dress", "confidence": 62}],
                "errors": ["One site timed out"]}, "b": "nonsense"},
    "downloadStatuses": {"a": {"status": "browser-completed"}, "b": {"status": "other"}}}
EXT = "chrome-extension://abc"


@pytest.fixture(autouse=True)
def _own_list(tmp_path, monkeypatch):
    monkeypatch.setattr(bravecards, "PATH", str(tmp_path / "cards.json"))
    monkeypatch.setattr(bravecards, "TODO", str(tmp_path / "todo.json"))
    monkeypatch.setattr(bravecards, "PICTURES", str(tmp_path / "pictures"))
    monkeypatch.setattr(bravecards, "wanted", bravecards._Wanted())


def post(port, data, origin=EXT, path="/brave-cards"):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), body, {"Origin": origin} if origin else {})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_what_is_kept():
    bravecards.save(bravecards.clean(CARDS))
    dress, castle = bravecards.find()
    assert dress["name"] == "Velvet Dress for Genesis 9" and dress["status"] == "browser-completed"
    assert [s["url"] for s in dress["shops"]] == ["https://www.renderosity.com/dress"] and dress["others"] == 1
    assert [s["url"] for s in dress["matches"]] == [
        "https://files.example/dress", "https://www.renderosity.com/dress",
        "https://renderosity.com/other"]
    assert [s["url"] for s in dress["similar"]] == ["https://blendermarket.com/similar"]
    assert dress["scan_errors"] == ["One site timed out"]
    assert castle["image"] == "" and castle["status"] == "" and castle["shops"] == []
    with open(bravecards.PATH, encoding="utf-8") as fh:
        assert "files.example/dress" in fh.read()
    assert bravecards.find("nirvy genesis") == [dress] == bravecards.find(only="downloaded")
    assert bravecards.find(only="not-downloaded") == [castle] and bravecards.find(sort="title") == [castle, dress]
    assert not bravecards.is_shop("https://daz3d.com.example.org/x") and not bravecards.is_shop("https://notdaz3d.com/x")


def test_a_list_kept_by_an_older_version():
    with open(bravecards.PATH, "w", encoding="utf-8") as fh:
        json.dump([{"id": "a", "name": "Dress", "artist": "", "sku": "", "compatible": "", "image": "", "page": "", "saved": 0}], fh)
    assert bravecards.find("dress")[0]["shops"] == []


@pytest.mark.parametrize("name,words", [("Velvet Dress for Genesis 9", "Velvet Dress"), ("dForce Suit: Red", "dForce Suit Red"),
                                        ("Pose for Two", "Pose for Two"), ("Hair for G8F", "Hair")])
def test_words_for_the_library(name, words):
    assert bravecards.library_words(name) == words


@pytest.fixture
def receiver():
    came = []
    r = bravecards.Receiver(lambda n, first: came.append((n, first)), port=0)
    r.came = came
    yield r
    r.stop()


def test_only_an_extension_can_send(receiver):
    port, came = receiver.port, receiver.came
    for path in ("/brave-cards", "/brave-wait", "/brave-picture"):
        assert post(port, CARDS, "https://website.example", path)[0] == 403 == post(port, CARDS, None, path)[0]
    assert post(port, CARDS, path="/")[0] == 403
    assert post(port, {"format": "other"})[0] == 400 and post(port, [1])[0] == 400
    assert not bravecards.known() and not bravecards.connected()
    assert post(port, CARDS)[0] == 200 and post(port, CARDS)[0] == 200
    assert came == [(2, True)] and bravecards.connected()              # the same list again is no news
    assert post(port, dict(CARDS, assets=[]))[0] == 200
    assert came[-1] == (0, False) and bravecards.load() == []


def test_what_is_pressed_goes_to_brave(receiver, monkeypatch):
    port = receiver.port
    post(port, CARDS)
    dress, castle = bravecards.find()
    bravecards.press("clear", dress)
    bravecards.press("remove", castle)
    assert [(c["id"], c["status"]) for c in bravecards.cards()] == [("a", "")]
    post(port, CARDS)                                                  # sent before Brave knew: still shown as pressed
    assert [(c["id"], c["status"]) for c in bravecards.cards()] == [("a", "")]
    monkeypatch.setattr(bravecards, "todo", bravecards._Todo())        # AssetLoom was started again
    work = post(port, {"pictures": 0}, path="/brave-wait")[1]["todo"]
    assert [(w["do"], w["id"]) for w in work] == [("clear", "a"), ("remove", "b")]
    post(port, dict(CARDS, assets=CARDS["assets"][:1], downloadStatuses={}, done=[w["n"] for w in work]))
    assert bravecards.todo.all() == [] and [c["id"] for c in bravecards.cards()] == ["a"]
    bravecards.press("restore", castle)
    assert len(bravecards.cards()) == 2
    asset = post(port, {}, path="/brave-wait")[1]["todo"][0]["asset"]
    assert asset["id"] == "b" and asset["sourceUrl"] == "https://files.example/castle"


def test_show_a_card_in_brave(receiver, monkeypatch):
    port = receiver.port
    post(port, CARDS)
    dress = bravecards.find()[0]
    assert "0.19.24" in bravecards.show(dress)                         # an extension that can't do it would stay silent
    monkeypatch.setattr(bravecards, "WAIT", 0)
    assert post(port, {"version": "0.19.24"}, path="/brave-wait")[1]["todo"] == []
    monkeypatch.setattr(bravecards, "WAIT", 20)
    assert bravecards.show(dress) == ""
    assert [(r["do"], r["id"]) for r in post(port, {"version": "0.19.24"}, path="/brave-wait")[1]["todo"]] == [("show", "a")]
    assert bravecards._take_show() == [] and bravecards.todo.all() == []        # once, and nothing is kept for later
    page = "https://files.example/dress"
    assert "0.19.25" in bravecards.open_url(page) and "valid" in bravecards.open_url("javascript:alert(1)")
    bravecards._running[-1].server.version = (0, 19, 25)
    assert bravecards.open_url(page) == "" and [(r["do"], r["url"]) for r in bravecards._take_show()] == [("open-url", page)]
    assert bravecards.todo.all() == [] and bravecards.cards()
    receiver.server.seen = 0
    assert "not connected" in bravecards.show(dress) and bravecards._take_show() == []


def test_pictures_come_through_brave(receiver, monkeypatch):
    from PIL import Image
    port, came = receiver.port, []
    bravecards.on_picture(came.append)

    def blocked(*_a, **_k):
        raise online.OnlineError("403")
    monkeypatch.setattr(online, "download_file", blocked)
    post(port, CARDS)
    dress, castle = bravecards.find()
    assert bravecards.picture(dress) == "" == bravecards.picture(castle)
    asked = post(port, {"pictures": 4}, path="/brave-wait")[1]["pictures"]
    assert [a["uid"] for a in asked] == [bravecards.picture_id(dress), bravecards.picture_id(castle)]
    buf = io.BytesIO()
    Image.new("RGB", (900, 1200), "red").save(buf, "JPEG")
    assert post(port, buf.getvalue(), path="/brave-picture?uid=" + "0" * 40)[1] == {"ok": False}      # not asked for
    assert post(port, buf.getvalue(), path="/brave-picture?uid=" + asked[0]["uid"])[1] == {"ok": True}
    assert post(port, b"", path="/brave-picture?uid=" + asked[1]["uid"])[1] == {"ok": False}
    assert came == [asked[0]["uid"]]
    with Image.open(bravecards.picture(dress)) as im:
        assert im.size == (480, 640)
    assert bravecards.picture(castle) == "" and not bravecards.wanted.open        # there is none: not asked again now


def test_in_the_window(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from assetloom import config
    from assetloom.ui import online_window, savedcards
    app = QApplication.instance() or QApplication([])
    opened, wanted = [], []
    monkeypatch.setattr(savedcards.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    monkeypatch.setattr(online, "download_file", lambda *a, **k: (_ for _ in ()).throw(online.OnlineError("off")))
    w = online_window.OnlineWindow(dict(config.DEFAULTS), None, {"source": "brave"})
    w.find.connect(wanted.append)
    page = w.cards
    assert "No cards have arrived" in page.note.text() and w.split.isHidden() and w.type.isHidden()

    backup = tmp_path / "backup.json"
    backup.write_text(json.dumps(dict(CARDS, format="CRF-FAVORITES-BACKUP")), encoding="utf-8")
    monkeypatch.setattr(savedcards.QFileDialog, "getOpenFileName", lambda *a: (str(backup), ""))
    page.from_file.click()
    dress, castle = page.built
    assert dress.name.text() == "Velvet Dress for Genesis 9" and castle.name.text() == "Castle <b>Hall</b>"
    assert dress.facts.text() == "Artist: Nirvy\nSKU 99\nGenesis 9" and "Downloaded in Brave" in dress.badge.text()
    dress.open.click()
    dress.shop_row.itemAt(0).widget().click()
    dress.mine.click()
    castle.look.click()
    assert opened[:2] == ["https://www.daz3d.com/velvet-dress", "https://www.renderosity.com/dress"]
    assert "Castle" in opened[2] and wanted == ["Velvet Dress"] and not castle.open.isEnabled()

    castle.mark.click()
    assert castle.mark.text() == "Clear download status" and page.built[1] is castle
    monkeypatch.setattr(savedcards.QMessageBox, "exec", lambda _s: QMessageBox.Yes)
    dress.remove.click()
    assert [c.name.text() for c in page.built] == ["Castle <b>Hall</b>"] and not page.undo.isHidden()
    page.undo.click()
    assert [c.card["id"] for c in page.built] == ["a", "b"] and page.undo.isHidden()
    assert [r["do"] for r in bravecards.todo.all()] == ["mark", "remove", "restore", "mark"]      # it was downloaded

    bravecards.save(bravecards.clean({"format": "CRF-ASSETLOOM-SYNC", "assets": [
        {"id": str(i), "name": "Card %d" % i, "savedAt": i + 1} for i in range(200)]}))
    w.cards_changed()
    assert len(page.view) == 201 and len(page.built) == savedcards.AT_ONCE        # the restored card is still among them
    w.source.setCurrentIndex(w.source.findData("poliigon"))
    assert not w.type.isHidden() and page.isHidden() and w.grid.count() == 0
    page.pool.waitForDone()
    app.processEvents()
    w.close()


def _library(tmp_path, monkeypatch):
    from assetloom import config
    from assetloom.db import Index
    path = str(tmp_path / "library.sqlite")
    monkeypatch.setattr(config, "DB_PATH", path)
    index = Index(path)
    root = "E:\\DAZ\\People\\"
    rows = [("1", root + "Genesis 9\\Clothing\\Nirvy\\Velvet Dress", "Wardrobe", {"product": "Velvet Dress for Genesis 9", "store": "DAZ 3D"}),
            ("2", root + "Genesis 9\\Poses\\Laia\\LA Catwalk Poses G9", "Pose Preset", {}),
            ("3", root + "Genesis 9\\Clothing\\Sue\\SU Evening Dress\\Materials", "Material Preset", {}),
            ("4", root + "Genesis 3 Female\\Hair\\Red Curls", "Hair", {}),
            ("5", root + "Genesis 8 Female\\Clothing\\Ripped Jeans", "Wardrobe", {"product": "Ripped Jeans"}),
            ("6", root + "Genesis 9\\Clothing\\Taken Away", "Wardrobe", {})]
    with index.conn:
        for i, folder, kind, meta in rows:
            index.conn.execute("INSERT INTO assets (id, name, type, subtype, dir, primary_path, meta) VALUES (?,?,?,?,?,?,?)",
                               (i, "Item " + i, "daz", kind, folder, folder + "\\Item %s.duf" % i, json.dumps(meta)))
        index.conn.execute("INSERT INTO user_data (asset_id, hidden) VALUES ('6', 1)")
    index.conn.close()
    return path


def test_what_is_in_the_library_already(tmp_path, monkeypatch):
    from assetloom import cardsowned
    names = ["Velvet Dress for Genesis 9", "LA Catwalk Poses for Genesis 9 Masculine", "dForce SU Evening Dress for Genesis 9",
             "Red Curls Hair for Genesis 9", "Red Curls for Genesis 9", "Ripped Jeans for Genesis 9", "Ripped Jeans for Genesis 8.1 Female",
             "Taken Away for Genesis 9", "Velvet Coat for Genesis 9"]
    have = cardsowned.in_library(_library(tmp_path, monkeypatch), [{"id": n, "name": n} for n in names])
    assert have == {names[0]: "Velvet Dress for Genesis 9",
                    names[1]: "LA Catwalk Poses G9",           # added by hand: only its folder has the name
                    names[6]: "Ripped Jeans"}                  # not the colors, another figure, what was hidden, or a similar name


def test_cards_say_that_you_have_it(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from assetloom import config
    from assetloom.ui import savedcards
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(online, "download_file", lambda *a, **k: (_ for _ in ()).throw(online.OnlineError("off")))
    _library(tmp_path, monkeypatch)
    bravecards.save(bravecards.clean(CARDS))
    page = savedcards.SavedCards(dict(config.DEFAULTS))

    def wait():
        page.pool.waitForDone()
        app.processEvents()
    page.show()
    wait()
    dress, castle = page.built
    assert not dress.owned.isHidden() and castle.owned.isHidden()
    page.only.setCurrentIndex(page.only.findData("mine"))
    assert [c["id"] for c in page.view] == ["a"]
    page.only.setCurrentIndex(page.only.findData("not-mine"))
    assert [c["id"] for c in page.view] == ["b"]
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "none.sqlite"))      # no library: nothing is claimed, nothing breaks
    page.looked, page.have = set(), {}
    page.fill()
    wait()
    assert not page.have and len(page.view) == 2 and not page.looking
    page.close()


def test_a_picture_without_its_last_bytes_is_read(tmp_path):
    from PIL import Image
    from assetloom import thumbs  # noqa: F401  (it sets this for the whole app)
    whole, short = tmp_path / "a.png", tmp_path / "b.png"
    Image.effect_noise((256, 256), 60).save(whole)
    short.write_bytes(whole.read_bytes()[:-40])
    with Image.open(short) as im:
        im.load()
        assert im.size == (256, 256)


def test_remove_all_that_a_filter_shows(monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from assetloom import config
    from assetloom.ui import savedcards
    app = QApplication.instance() or QApplication([])
    asked = []
    monkeypatch.setattr(savedcards.QMessageBox, "exec", lambda s: asked.append(s.informativeText()) or QMessageBox.Yes)
    bravecards.save(bravecards.clean({"format": "CRF-ASSETLOOM-SYNC", "assets": [
        {"id": str(i), "name": ("Hat %d" if i < 12 else "Shoe %d") % i, "savedAt": i + 1} for i in range(20)],
        "downloadStatuses": {"3": {"status": "manual"}}}))
    page = savedcards.SavedCards(dict(config.DEFAULTS))
    page.fill()
    assert page.remove_all.isHidden()                         # nobody clears the whole list by accident
    page.search("hat")
    assert page.remove_all.text() == "Remove these 12..." and not page.remove_all.isHidden()
    page.remove_all.click()
    assert asked[0].count("\n") == 10 and asked[0].endswith("and 2 more")
    assert not page.view and len(bravecards.cards()) == 8 and page.undo.text() == "Undo remove (12)"
    assert {r["do"] for r in bravecards.todo.all()} == {"remove"} and len({r["n"] for r in bravecards.todo.all()}) == 12
    page.undo.click()
    assert len(page.view) == 12 and len(bravecards.cards()) == 20
    assert [c["id"] for c in bravecards.cards() if c["status"]] == ["3"]
    page.pool.waitForDone()
    app.processEvents()
