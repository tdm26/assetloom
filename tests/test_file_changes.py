"""Renaming, moving and deleting in the window: the list is right at once, the scan runs in the background, and what
the user had set on an item goes along with it."""
import os
import time

import pytest

from assetloom import fileops


def put(p, kind="wearable"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"asset_info":{"type":"%s"}}' % kind)
    return str(p)


@pytest.fixture
def win(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from assetloom import config, services
    from assetloom.ui import main_window as M
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "home" / "library.sqlite"))
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(M.MainWindow, "first_run", lambda self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    asked = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: asked.append(a[2]) or QMessageBox.No)
    root = tmp_path / "lib"
    (root / "Runtime").mkdir(parents=True)
    (root / "data").mkdir()
    for n in ("Coat", "Hat"):
        put(root / "People/Genesis 9/Clothing/Maker" / n / (n + ".duf"))
        put(root / "People/Genesis 9/Clothing/Maker" / n / "Materials" / "Red.duf", "preset_material")
    w = M.MainWindow()
    w.asked, w.root = asked, root
    lib = w.index.add_library(str(root))

    def wait(done=lambda: not w.scan_worker or not w.scan_worker.isRunning(), secs=20):
        end = time.time() + secs
        while time.time() < end:
            app.processEvents()
            if done() and not w.scan_queue:
                app.processEvents()
                return
    w.wait = wait
    w.rescan(only=lib)
    wait()
    monkeypatch.setattr(services, "rescan_library", lambda *a, **k: pytest.fail("the window waits for a whole scan"))
    yield w
    wait()
    w.close()


def item(w, name):
    p = [r for r in w.index.search(name) if os.path.basename(r.primary_path) == name + ".duf"]
    return p[0] if p else None


def test_rename_keeps_what_the_user_set(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    coat = item(win, "Coat")
    win.index.set_favorite(coat.id, True)
    win.index.bulk_tags([coat.id], ["winter"])
    c = win.index.add_collection("Mine")
    win.index.add_to_collection(c, [coat.id])
    monkeypatch.setattr(win, "selected_rows", lambda: [coat])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Parka", True))
    win.rename_selected()
    assert item(win, "Coat") is None                    # at once
    win.wait()
    got = item(win, "Parka")
    assert got and got.favorite and "winter" in got.tags and [r.id for r in win.index.search(collection_id=c)] == [got.id]
    assert not win.index.gone and len(win.index.search("Red")) == 2


def test_delete_shows_at_once(win, monkeypatch):
    monkeypatch.setattr(fileops, "send2trash", lambda p: os.remove(p))
    hat = item(win, "Hat")
    monkeypatch.setattr(win, "selected_rows", lambda: [hat])
    win.delete_selected()
    assert item(win, "Hat") is None and hat.id not in list(win.model.pos)
    win.wait()
    assert item(win, "Hat") is None and win.index.get(hat.id) is None


def test_folder_and_its_styles_move_along(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    red = [r for r in win.index.search("Red") if "Hat" in r.dir][0]
    win.index.set_favorite(red.id, True)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Cap", True))
    folder = win.root / "People/Genesis 9/Clothing/Maker/Hat"
    win.rename_folder(str(folder))
    win.wait()
    assert not win.asked
    reds = {os.path.basename(os.path.dirname(r.dir)): r.favorite for r in win.index.search("Red")}
    assert bool(reds["Cap"]) and not reds["Coat"] and "Hat" not in reds


def test_asks_before_a_folder_daz_studio_needs(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Other", True))
    put(win.root / "Runtime/Textures/Maker/x.duf")
    for d in ("Runtime", "People", "Runtime/Textures/Maker", "."):
        win.rename_folder(os.path.normpath(str(win.root / d)))
        win.delete_folder(os.path.normpath(str(win.root / d)))
        assert (win.root / d).is_dir()
    assert len(win.asked) == 8


def test_nothing_is_deleted_for_good(tmp_path, monkeypatch):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a"), b.write_text("b")
    gone = []
    monkeypatch.setattr(fileops, "send2trash", gone.append)
    monkeypatch.setattr(fileops, "can_recycle", lambda p: "this drive has no Recycle Bin" if p.endswith("b.txt") else "")
    with pytest.raises(fileops.FileOpError, match="no Recycle Bin"):
        fileops.trash([str(a), str(b)])
    assert not gone


def test_a_failed_move_goes_back(tmp_path, monkeypatch):
    import shutil
    from types import SimpleNamespace as NS
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir(), dest.mkdir()
    files = []
    for n in ("a.duf", "a.png"):
        (src / n).write_text(n)
        files.append(str(src / n))
    real = shutil.move

    def move(a, b):
        if a.endswith("a.png") and "dest" in b:
            raise OSError("full")
        return real(a, b)
    monkeypatch.setattr(shutil, "move", move)
    with pytest.raises(fileops.FileOpError):
        fileops.move_asset(NS(files=files, dir=str(src)), str(dest))
    assert sorted(os.listdir(src)) == ["a.duf", "a.png"] and not os.listdir(dest)
