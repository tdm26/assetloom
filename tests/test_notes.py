"""Makers put cards among their items (a .duf that only exists for its picture): they are not sent."""
import gzip
from types import SimpleNamespace as NS

import pytest

from assetloom import dazfile

HEAD = '{\n\t"file_version" : "0.6.0.0",\n'


def _file(tmp_path, data):
    p = tmp_path / "card.duf"
    p.write_bytes(data)
    return str(p)


@pytest.mark.parametrize("data, text", [
    (b"do not delete", "do not delete"),
    (b'You can use "03 Tub Zero" to start again\r\n', 'You can use "03 Tub Zero" to start again'),
    (HEAD.encode(), ""),
    (b"\x89PNG\r\n\x1a\n" + b"\0" * 50_000, "")])
def test_a_card(tmp_path, data, text):
    assert dazfile.note_text(_file(tmp_path, data)) == text


@pytest.mark.parametrize("data", [
    (HEAD + '"asset_info" : {"type" : "wearable"}, "scene" : {} }').encode(),
    gzip.compress(b'{"asset_info": {}}'), gzip.compress(b'{"asset_info": {}}')[:20],
    (HEAD + '"asset_info" : {"type" : "wea').encode(),      # cut off: damaged, not a card
    b"", b"\0" * 300, b"x" * 5000])
def test_items_and_damaged_files_are_not_cards(tmp_path, data):
    assert dazfile.note_text(_file(tmp_path, data)) is None


def test_other_files_are_not_cards(tmp_path):
    p = tmp_path / "read me.txt"
    p.write_text("hello")
    assert dazfile.note_text(str(p)) is None
    assert dazfile.note_text(str(tmp_path / "gone.duf")) is None


def test_a_card_is_explained_and_not_sent(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from assetloom.ui import main_window as mw
    said, sent = [], []
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: said.append(a[2]))
    monkeypatch.setattr(mw.bridge, "send", lambda r, host, o: sent.append(r.id))
    monkeypatch.setattr(mw.bridge, "send_order", lambda rows, host: (rows, []))
    monkeypatch.setattr(mw.bases, "is_variation", lambda r: False)
    (tmp_path / "shirt.duf").write_text('{"asset_info": {"type": "wearable"}}')
    (tmp_path / "tip.duf").write_text("Wear the shirt first")
    shirt, tip = (NS(id=n, name=n, type="daz", subtype="", meta={}, primary_path=str(tmp_path / (n + ".duf"))) for n in ("shirt", "tip"))
    w = NS(settings={}, model=NS(drag_resolution=None), index=NS(touch=lambda i: None), _sent={"blender": NS(look=lambda: 1)},
           statusBar=lambda: NS(showMessage=lambda *a: None))
    mw.MainWindow.send_rows(w, [tip], "blender")
    assert sent == [] and "note from the maker" in said[0] and "Wear the shirt first" in said[0]
    mw.MainWindow.send_rows(w, [tip, shirt], "blender")
    assert sent == ["shirt"] and len(said) == 1
    # a character that is only a shape: what completes it goes along, but not from its own page
    (tmp_path / "ivie.duf").write_text('{"asset_info": {"type": "preset_shape"}}')
    ivie = NS(id="ivie", name="ivie", type="daz", subtype="Shape Preset", meta={}, primary_path=str(tmp_path / "ivie.duf"))
    monkeypatch.setattr(mw.parts, "companions", lambda ix, r, ids: [NS(**{**vars(ivie), "id": "skin", "subtype": "Material Preset"})])
    for page, want in ((None, ["ivie", "skin", "shirt"]), (ivie, ["ivie", "shirt"])):
        monkeypatch.setattr(mw.itempage, "base", lambda win: page)
        sent.clear()
        mw.MainWindow.send_rows(w, [ivie, shirt], "blender")
        assert sent == want
