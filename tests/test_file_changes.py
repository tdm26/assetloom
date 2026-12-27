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

    def wait(done=lambda: w.rescan_btn.isEnabled(), secs=20):       # on again when the window has the scan's result
        end = time.time() + secs
        while time.time() < end:
            app.processEvents()
            if done() and not w.scan_queue and not w._files_busy:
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
    win.wait(lambda: not win._files_busy)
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


def test_copying_a_folder_does_not_hold_the_window(win, monkeypatch):
    import threading
    from PySide6.QtWidgets import QMessageBox
    go, real, told = threading.Event(), fileops.paste_folder, []
    monkeypatch.setattr(fileops, "paste_folder", lambda *a, **k: go.wait(20) and real(*a, **k))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a[2]))
    folder = os.path.normpath(str(win.root / "People/Genesis 9/Clothing/Maker/Hat"))
    win.clip_folder(folder, False)
    win.paste_here(os.path.normpath(str(win.root / "People/Genesis 9/Clothing")))
    assert win._files_busy and "files" in win.busy_with()                   # and no restart meanwhile
    win.paste_here(os.path.normpath(str(win.root / "People")))
    assert len(told) == 1 and "still busy" in told[0]
    assert not win.close() and len(told) == 2
    go.set()
    win.wait()
    assert len([r for r in win.index.search("Hat") if r.subtype == "Wardrobe"]) == 2
    assert item(win, "Hat") and not win._files_busy


def test_move_items_and_name_those_that_failed(win):
    rows = [item(win, "Hat"), item(win, "Coat")]
    win.index.set_favorite(rows[0].id, True)
    dest = win.root / "People/Genesis 9/Clothing/Best"
    put(dest / "Coat.duf")
    assert win.move_rows(rows, str(dest))
    win.wait()
    got = item(win, "Hat")
    assert os.path.dirname(got.primary_path) == str(dest) and got.favorite
    assert len(win.asked) == 1 and "Coat.duf already exists" in win.asked[0]


def test_refresh_one_folder(win):
    new = put(win.root / "People/Genesis 9/Clothing/Maker/Hat/Hat Two.duf")
    looked = []
    win.rescan, real = (lambda **k: looked.append(k["quick"]) or real(**k)), win.rescan
    win.refresh_folder(win.index.library_for_path(new)["id"], str(win.root / "People/Genesis 9/Clothing/Maker/Hat"))
    win.wait()
    assert len(looked[0]) == 2 and any(r.primary_path == new for r in win.index.search("Two"))


@pytest.mark.skipif(os.name != "nt", reason="the Recycle Bin of Windows")
def test_recycle_bin_from_a_thread(tmp_path):
    import threading
    p = tmp_path / "old.txt"
    p.write_text("x")
    errors = []

    def work():
        try:
            fileops.trash([str(p)])
        except Exception as exc:
            errors.append(exc)
    t = threading.Thread(target=work)
    t.start()
    t.join()
    assert not errors and not p.exists()


def test_sync_in_the_background(win, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QMessageBox
    from assetloom import sync
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: said.append(a[2]))
    cloud = tmp_path / "Cloud"
    devices = cloud / "AssetLoom Sync" / "devices"
    devices.mkdir(parents=True)
    coat = item(win, "Coat")
    key = sync.portable_key(str(win.root), coat.primary_path)
    (devices / "laptop.json").write_text(json.dumps({"assets": {key: {"favorite": True, "tags": "winter"}},
                                                     "searches": {"Coats": "coat"}}))
    (devices / "broken.json").write_text("[]")
    win.settings.update(sync_dir=str(cloud), team_dir=str(tmp_path / "not there"))
    synced = lambda: not win._syncing                       # noqa: E731
    win.sync_now(quiet=True)
    assert win._syncing and win.busy_with()
    win.sync_now(quiet=False)                               # asked for meanwhile: the answer comes when it is done
    assert not said
    win.wait(synced)
    assert synced() and len(said) == 1 and "1 other device(s), 3 change(s)" in said[0]
    assert "can't be reached" in said[0]
    got = item(win, "Coat")
    assert got.favorite and got.tags == "winter" and [r["name"] for r in win.index.saved_searches()] == ["Coats"]
    assert (devices / (sync.device_name() + ".json")).exists()
    win.sync_now(quiet=True)
    win.wait(synced)
    assert len(said) == 1


def everything(folder):
    return sorted(os.path.relpath(os.path.join(d, f), folder) for d, _s, fs in os.walk(folder) for f in fs)


def test_undo_moves_and_renames(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    before = everything(win.root)
    maker = win.root / "People/Genesis 9/Clothing/Maker"
    hat, coat = item(win, "Hat"), item(win, "Coat")
    win._remember("tag", [hat.id])
    win.index.bulk_tags([hat.id], ["winter"])
    dest = win.root / "People/Genesis 9/Clothing/Best"
    dest.mkdir()
    assert win.move_rows([hat, coat], str(dest))
    win.wait()
    assert "move of 2 items" in win.undo_action.text() and "winter" in item(win, "Hat").tags
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Parka", True))
    got = item(win, "Coat")
    monkeypatch.setattr(win, "selected_rows", lambda: [got])
    win.rename_selected()
    win.wait()
    win.rename_folder(str(maker / "Hat"))
    win.wait()
    win.clip_folder(str(maker / "Parka"), True)
    win.paste_here(str(win.root / "People/Genesis 9"))
    win.wait()
    assert everything(win.root) != before
    assert [bool("files" in s) for _t, s in win._undo] == [False, True, True, True, True]
    put(maker / "Parka/x.duf")                              # something else has that name now: nothing is touched
    now = everything(win.root)
    win.undo()
    win.wait()
    assert len(win.asked) == 1 and "another Parka" in win.asked[0] and everything(win.root) == now and len(win._undo) == 5
    os.remove(maker / "Parka/x.duf")
    os.rmdir(maker / "Parka")
    for _ in range(4):
        win.undo()
        win.wait()
    assert everything(win.root) == before
    hat2 = item(win, "Hat")
    assert hat2.id == hat.id and "winter" in hat2.tags and item(win, "Coat") and not item(win, "Parka")
    win.undo()                                              # the tag, set before the move
    assert item(win, "Hat").tags == "" and not win._undo and not win.undo_action.isEnabled()


def test_an_undo_that_fails_halfway_changes_nothing(tmp_path, monkeypatch):
    import shutil
    a, b = tmp_path / "a", tmp_path / "b"
    pairs = [(str(a / n), str(b / n)) for n in ("x.duf", "x.png")]
    for _o, n in pairs:
        put(b / os.path.basename(n))
    real = shutil.move

    def move(s, d):
        if s.endswith("x.duf") and os.path.dirname(s) == str(b):
            raise OSError("in use")
        return real(s, d)
    monkeypatch.setattr(shutil, "move", move)
    with pytest.raises(fileops.FileOpError):
        fileops.move_back(pairs)
    assert everything(b) == ["x.duf", "x.png"] and everything(a) == []


def test_marks_on_many_items_at_once(win):
    ids = [r.id for r in win.index.search("")]
    win.index.set_favorite(ids, True)
    assert all(r.favorite for r in win.index.rows_of(ids)) and win.index.rows_of(["none"]) == []
    from assetloom import picfix
    assert picfix.fixed_ids(win.index) == set()


def test_what_is_left_to_analyze_is_looked_up_in_the_background(win, monkeypatch):
    import threading
    from assetloom import addons, motion
    win.wait(lambda: win.rescan_btn.isEnabled() and not (win.analyze_worker and win.analyze_worker.isRunning()))
    where, began, left = [], [], [False]
    monkeypatch.setattr(motion, "left", lambda ix: where.append(threading.current_thread() is threading.main_thread()) or left[0])
    monkeypatch.setattr(addons, "left", lambda ix: False)
    monkeypatch.setattr(win, "start_analyze", lambda: began.append(1))
    win.index.conn.execute("INSERT OR IGNORE INTO asset_colors(asset_id, r, g, b) SELECT id, 0, 0, 0 FROM assets")
    win.index.conn.commit()
    for left[0] in (False, True):
        win._analyzed_once = False
        win.resume_analyze()
        win.wait(lambda: not win._analysis_look.running and bool(began) == left[0])     # the answer comes as an event
    assert where == [False, False] and began == [1]
    win._analyzed_once = True                               # it runs already
    win.resume_analyze()
    assert where == [False, False]
