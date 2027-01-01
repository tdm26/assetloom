"""Choosing an animation of the library in the Animation tab."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QProcess, QTimer         # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QListView, QWidget    # noqa: E402

from assetloom import animation_library as library              # noqa: E402
from assetloom.db import Index, Row                             # noqa: E402
from assetloom.ui import animation_cards, animation_page        # noqa: E402

DUF = '{"scene": {"animations": []}}'


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "FOLDER", str(tmp_path / "made"))
    daz = tmp_path / "lib"
    (daz / "data").mkdir(parents=True)
    index = Index(str(tmp_path / "db.sqlite"))
    lib = index.add_library(str(daz))
    rows = {}
    for name, folder, subtype, figure, adult in (
            ("Genesis 9", "People/Genesis 9", "Character", "Genesis 9", 0),
            ("Genesis 8 Basic Male", "People/Genesis 8 Male", "Character", "Genesis 8 Male", 0),
            ("Run", "People/Genesis 9/Animations", "Animation", "Genesis 9", 0),
            ("Walk G8M", "People/Genesis 8/Animations", "Animation", "Genesis 8", 0),
            ("Night", "People/Genesis 9/Animations", "Animation", "Genesis 9", 1),
            ("Stand", "People/Genesis 9/Poses", "Pose", "Genesis 9", 0),
            ("Skirt", "People/Genesis 9/Clothing", "Wardrobe", "Genesis 9", 0),
            ("Curls", "People/Genesis 9/Hair", "Hair", "Genesis 9", 0),
            ("Chair", "Props/Furniture", "Prop", "", 0),
            ("Kitchen", "Environments/Kitchen", "Environment", "", 0)):
        file = daz / folder / (name + ".duf")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(DUF)
        rows[name] = (name, str(file), subtype, figure, adult)
    for i, (name, path, subtype, figure, adult) in enumerate(rows.values()):
        index.conn.execute("INSERT INTO assets (id, library_id, name, type, subtype, primary_path, meta, adult, dir, size, mtime)"
                           " VALUES (?,?,?,'daz',?,?,?,?,?,1,1)",
                           (f"{i:032x}", lib, name, subtype, path, json.dumps({"figure": figure}), adult, os.path.dirname(path)))
        index.conn.execute("INSERT INTO assets_fts (id, name) VALUES (?,?)", (f"{i:032x}", name))
    index.conn.commit()
    return index


def card(index, name) -> Row:
    return next(r for r in index.search(text="", types=["daz"]) if r.name == name)


def test_the_character_comes_from_the_card_or_the_names(shelf):
    run = library.job(shelf, card(shelf, "Run"))
    assert run["figure"] == "Genesis 9" and run["character"].endswith("Genesis 9.duf")
    walk = library.job(shelf, card(shelf, "Walk G8M"))
    assert walk["figure"] == "Genesis 8 Male" and walk["character"].endswith("Genesis 8 Basic Male.duf")
    assert run["stand"] != walk["stand"] and os.path.dirname(run["scene"]) == library.FOLDER
    os.utime(card(shelf, "Run").primary_path, (5, 5))           # another version of it needs another scene
    assert library.job(shelf, card(shelf, "Run"))["scene"] != run["scene"]


def test_an_accidental_library_under_people_does_not_hide_clothes(shelf):
    skirt = card(shelf, "Skirt")
    people = Path(skirt.primary_path).parents[2]
    for folder in (people, people.parent):
        for child in ("data", "Runtime"):
            (folder / child).mkdir(exist_ok=True)
    job = library.job(shelf, card(shelf, "Run"), wears=[skirt])
    assert job["dirs"][:2] == [people.parent.as_posix(), people.as_posix()]


def test_a_missing_character_is_named(shelf):
    row = card(shelf, "Run")
    row.meta["figure"] = "Genesis 3 Female"
    with pytest.raises(ValueError, match="Genesis 3 Female"):
        library.job(shelf, row)


def test_old_scenes_go_but_not_one_with_a_take(shelf):
    os.makedirs(library.FOLDER)
    paths = [os.path.join(library.FOLDER, f"{n}.blend") for n in range(5)]
    for age, path in enumerate(paths):
        open(path, "w").close()
        os.utime(path, (100 + age, 100 + age))
    library.hold(paths[0])
    library.hold(os.path.join(os.path.dirname(library.FOLDER), "elsewhere.blend"))
    library.clear(keep=2)
    assert [os.path.exists(p) for p in paths] == [True, False, False, True, True]
    assert not os.path.exists(os.path.join(os.path.dirname(library.FOLDER), "elsewhere.blend.keep"))


@pytest.fixture
def tab(shelf, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window.settings, window.index = {}, shelf
    window.view, window.adult_combo = QListView(window), QComboBox(window)
    for label, key in (("Hide", "hide"), ("Blur", "blur")):
        window.adult_combo.addItem(label, key)
    page = animation_page.AnimationPage(window, "")
    page.opened = []

    def open_source(path):
        page.close_session()
        page.pages.setCurrentWidget(page.work)
        page.source = path
        page.opened.append(path)
    monkeypatch.setattr(page, "open_source", open_source)
    window.resize(1200, 800)
    page.resize(1200, 800)
    window.show()
    app.processEvents()
    yield page
    page.close_session()
    window.close()
    window.deleteLater()
    app.processEvents()


def names(page):
    return [r.name for r in page.cards.grid.model().rows]


def test_the_tab_starts_with_the_cards_of_all_animations(tab):
    assert tab.pages.currentWidget() is tab.cards
    assert names(tab) == ["Run", "Walk G8M"]                    # adult ones are hidden in this library
    tab.window.adult_combo.setCurrentIndex(1)
    tab.cards.refresh()
    assert names(tab) == ["Night", "Run", "Walk G8M"] and tab.cards.grid.model().blur_ids == {f"{4:032x}"}
    tab.cards.search.setText("walk")
    tab.cards.refresh()
    assert names(tab) == ["Walk G8M"]
    assert tab.library.isHidden() and tab.save.isHidden() and not tab.open.isHidden()


def test_opening_a_card_makes_the_scene_and_the_cards_go_away(tab, monkeypatch, tmp_path):
    script = tmp_path / "blender.py"
    script.write_text("import json, sys, os\n"
                      "job = json.load(open(sys.argv[-1], encoding='utf-8'))\n"
                      "print('ASSETLOOM_ANIMATION ' + json.dumps({'kind': 'progress', 'message': 'Working'}), flush=True)\n"
                      "os.makedirs(os.path.dirname(job['scene']), exist_ok=True); open(job['scene'], 'w').close()\n"
                      "print('noise'); print('ASSETLOOM_ANIMATION ' + json.dumps({'kind': 'done', 'message': ''}), flush=True)\n")
    start = QProcess.start
    monkeypatch.setattr(animation_cards, "blender_executable", lambda *_a: sys.executable)
    monkeypatch.setattr(QProcess, "start", lambda self, exe, args: start(self, exe, [str(script), args[-1]]))
    grid = tab.cards.grid
    grid.activated.emit(grid.model().index(0))
    assert tab.pages.currentWidget() is tab.work and tab.maker.running() and tab.unsaved()
    wait = QEventLoop()
    tab.maker.done.connect(wait.quit)
    tab.maker.failed.connect(wait.quit)
    QTimer.singleShot(20000, wait.quit)
    wait.exec()
    row = card(tab.window.index, "Run")
    scene = library.job(tab.window.index, row)["scene"]
    assert tab.opened == [scene] and not tab.maker.running() and not tab.unsaved()
    tab.library.click()
    assert tab.pages.currentWidget() is tab.cards and tab.source == ""
    tab.open_card(row)                                          # made already: at once
    assert tab.opened == [scene, scene] and not tab.maker.running()


def test_what_went_wrong_is_said_next_to_the_cards(tab, monkeypatch):
    def none(*_a):
        raise ValueError("Set a Blender 5.0 or newer executable in AssetLoom Settings.")
    monkeypatch.setattr(animation_cards, "blender_executable", none)
    tab.open_card(card(tab.window.index, "Run"))
    assert tab.pages.currentWidget() is tab.cards and "Blender 5.0" in tab.message.text()
    tab._card = "Run"
    tab._not_made("The importer is missing.")
    assert "Run could not be opened. The importer is missing." == tab.message.text()


def test_another_character_can_play_the_animations(tab, monkeypatch):
    jobs = []
    monkeypatch.setattr(tab.maker, "start", lambda _exe, _resources, job: jobs.append(job))
    tab.cards.cast.click()
    assert names(tab) == ["Genesis 8 Basic Male", "Genesis 9"] and not tab.cards.plain.isHidden()
    grid = tab.cards.grid
    grid.activated.emit(grid.model().index(0))
    assert names(tab) == ["Run", "Walk G8M"] and tab.cards.cast.text() == "Played by: Genesis 8 Basic Male"
    grid.activated.emit(grid.model().index(0))
    assert jobs[-1]["character"].endswith("Genesis 8 Basic Male.duf") and jobs[-1]["animation"].endswith("Run.duf")
    tab.show_cards()
    tab.cards.cast.click()
    tab.cards.plain.click()
    assert tab.cards.actor() is None
    grid.activated.emit(grid.model().index(0))
    assert jobs[-1]["character"].endswith("Genesis 9.duf")


def test_clothes_and_hair_are_put_on_and_taken_off(tab, monkeypatch):
    jobs = []
    monkeypatch.setattr(tab.maker, "start", lambda _exe, _resources, job: jobs.append(job))
    cards = tab.cards
    double_click = lambda: cards.grid.activated.emit(cards.grid.model().index(0))      # noqa: E731
    double_click()
    tab.show_cards()
    cards.wear.click()
    assert names(tab) == ["Skirt"]
    double_click()
    cards.part.setCurrentIndex(1)
    assert names(tab) == ["Curls"]
    double_click()
    cards.cast.click()
    assert names(tab) == ["Run", "Walk G8M"] and cards.wear.text() == "Wears: 2 items"
    double_click()
    bare, dressed = jobs
    assert [os.path.basename(p) for p in dressed["wears"]] == ["Skirt.duf", "Curls.duf"] and not bare["wears"]
    assert dressed["scene"] != bare["scene"] and dressed["plain"] == bare["stand"] != dressed["stand"]
    tab.show_cards()
    cards.wear.click()
    double_click()                                              # still at the hair: the second time takes it off
    assert [r.name for r in cards.worn()] == ["Skirt"]
    cards.bare.click()
    assert cards.worn() == [] and cards.bare.isHidden()


def test_the_menu_next_to_the_scene_starts_with_the_same_set(tab, monkeypatch):
    from assetloom.ui import animation_shelf
    index = tab.window.index
    run = card(index, "Run")
    extra = [("Run Turn", "People/Genesis 9/Animations", 0), ("Jog", "People/Genesis 9/Animations", 0), ("Aardvark", "People/Genesis 8/Animations", 0)]
    for i, (name, folder, adult) in enumerate(extra, 100):
        path = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(run.dir))), folder, name + ".duf"))
        index.conn.execute("INSERT INTO assets (id, library_id, name, type, subtype, primary_path, meta, adult, dir, size, mtime)"
                           " VALUES (?,?,?,'daz','Animation',?,?,?,?,1,1)",
                           (f"{i:032x}", run.library_id, name, path, json.dumps({"figure": "Genesis 9"}), adult, os.path.dirname(path)))
        index.conn.execute("INSERT INTO assets_fts (id, name) VALUES (?,?)", (f"{i:032x}", name))
    index.conn.commit()
    ids, same = animation_shelf.order(index, run, adult="hide")
    assert [r.name for r in index.get_many(ids)] == ["Jog", "Run", "Run Turn", "Aardvark", "Walk G8M"] and same == 3
    assert animation_shelf.order(index, None, adult="hide")[1] == 0
    assert [r.name for r in index.get_many(animation_shelf.order(index, run, "walk", adult="hide")[0])] == ["Walk G8M"]

    brought = []
    monkeypatch.setattr(tab, "_bring", brought.append)
    tab.pages.setCurrentWidget(tab.work)
    tab.shelf.show_for(run)
    tab._update_controls()
    QApplication.processEvents()
    assert not tab.shelf.isHidden() and tab.shelf_button.text() == "Hide side menu"
    assert [r.name for r in tab.shelf.grid.model().rows[:]] == ["Jog", "Run", "Run Turn", "Aardvark", "Walk G8M"]
    assert "first 3 are from the same set as Run" in tab.shelf.note.text()
    assert tab.shelf.grid.dragEnabled()
    # nothing is open yet: it says so
    tab.viewport.animation_dropped.emit(ids[0], "")
    assert brought == [] and "Wait" in tab.message.text()
    tab.take, tab.source, tab._selected = animation_page.motion.Take("a.blend", "Scene", "Actor", 1, 40, 30), "a.blend", True
    tab.viewport.animation_dropped.emit(ids[0], "")
    tab.shelf.chosen.emit(index.get_many([ids[2]])[0])
    assert [r.name for r in brought] == ["Jog", "Run Turn"]
    # on a character: that one goes on with it
    onto = []
    monkeypatch.setattr(tab, "_go_on_with", lambda row, rig: onto.append((row.name, rig)))
    tab.viewport.animation_dropped.emit(ids[0], ".")
    tab.viewport.animation_dropped.emit(ids[1], "Friend")
    assert onto == [("Jog", "Actor"), ("Run", "Friend")] and len(brought) == 2
    tab.take, tab._selected = None, False
    tab.shelf_button.click()
    assert tab.shelf.isHidden() and tab.shelf_button.text() == "Show side menu" and tab.window.settings["animation_shelf"] is False
    tab.shelf_button.click()
    assert not tab.shelf.isHidden()


def test_a_character_goes_on_with_a_dropped_animation(tab, monkeypatch):
    index = tab.window.index
    job = library.onto(library.job(index, card(index, "Run")), os.path.join(library.FOLDER, "Walk 0123456789.blend"), "Scene", "Actor", "Run: fast")
    assert job["rig"] == "Actor" and job["action"] == "Run_ fast" and job["together"] != job["base"]
    assert os.path.basename(job["together"]).startswith("Walk ") and job["animation"].endswith("Run.duf")
    # the scene is open again with the new Action: it follows what the character does now
    motion = animation_page.motion
    tab.take = motion.Take("a.blend", "Scene", "Actor", 1, 61, 30)
    tab.cue_editor.use_take(tab.take)
    for action, last in (("Walk", 61.0), ("Run_ fast", 31.0)):
        tab.clip.addItem(action, motion.MotionClip(action, "OBActor", 1.0, last))
    tab._next_clip = {"rig": "Actor", "name": "Run: fast", "action": "Run_ fast"}
    tab._take_next_clip()
    cue, = tab.take.cues
    assert (cue.kind, cue.name, cue.start, cue.duration) == ("clip", "Run: fast", 1.75, 1.0) and tab._next_clip is None
    tab._next_clip = {"rig": "Actor", "name": "Jog", "action": "Jog"}
    tab._take_next_clip()
    assert len(tab.take.cues) == 1 and "could not be read" in tab._note
    tab.take = None
    tab.cue_editor.use_take(None)


def test_a_thing_of_the_library_is_put_into_the_scene_that_is_open(tab, monkeypatch):
    index = tab.window.index
    motion = animation_page.motion
    job = library.thing(card(index, "Chair"), os.path.join(library.FOLDER, "Walk 0123456789.blend"), "Scene", (1.0, 2.0))
    assert job["thing"].endswith("Chair.duf") and job["name"] == "Chair" and job["at"] == [1.0, 2.0]
    assert job["scene"] == job["together"] != job["base"] and os.path.basename(job["together"]).startswith("Walk ")
    with pytest.raises(ValueError):
        library.thing(SimpleNamespace(name="Mesh", type="model", primary_path="a.obj"), "a.blend", "Scene")
    tab.source = os.path.join(library.FOLDER, "Walk 0123456789.blend")
    motion = animation_page.motion
    tab.take = motion.Take(tab.source, "Scene", "Actor", 1, 61, 30)
    tab.pages.setCurrentWidget(tab.work)
    started = []
    monkeypatch.setattr(tab.maker, "start", lambda exe, resources, job: started.append(job))
    tab.add_thing()
    assert tab.pages.currentWidget() is tab.cards and names(tab) == ["Chair"]
    assert not tab.cards.thing_kind.isHidden() and tab.cards.figure.isHidden() and tab.cards.wear.isHidden()
    tab.cards.thing_kind.setCurrentIndex(1)
    assert names(tab) == ["Kitchen"]
    tab.cards.cast.click()                                      # back to the scene without one
    assert tab.pages.currentWidget() is tab.work and not started and tab.cards._mode == ""
    # World… opens the same cards on the environments, and a world comes around the character, not beside it
    tab.cards.thing_kind.setCurrentIndex(0)
    tab.viewport.handles = {"pelvis": (1.0, 0.9, -2.0)}
    next(action for action in (tab._fill_worlds() or tab.world_menu.actions()) if action.text().startswith("From your library")).trigger()
    assert tab.pages.currentWidget() is tab.cards and tab.cards.thing_kind.currentData() == "Environment"
    assert names(tab) == ["Kitchen"] and "world" in tab.message.text()
    grid = tab.cards.grid
    grid.activated.emit(grid.model().index(0))
    assert started.pop()["at"] == [1.0, 2.0]
    tab._not_made("No file.")
    # looking through what is in front: only the big things, only above the shins, only before the character
    import numpy as np
    view = tab.viewport
    view.character_height = 1.7
    view.handles = {"pelvis": np.array((0.0, 0.95, 0.0), np.float32), "foot_l": np.array((0.1, 0.05, 0.0), np.float32)}
    house = SimpleNamespace(character=False, pos=np.array(((-5.0, 0.0, -5.0), (5.0, 3.0, 5.0)), np.float32))
    chair = SimpleNamespace(character=False, pos=np.array(((0.0, 0.0, 0.0), (0.5, 1.0, 0.5)), np.float32))
    body = SimpleNamespace(character=True, pos=house.pos)
    eye = np.array((0.0, 0.95, 10.0))
    assert view.cutaway                         # as it starts: a room can be looked into
    view.cutaway = False
    assert view.cut_for(house, eye) is None
    look = next(action for action in (tab._fill_worlds() or tab.world_menu.actions()) if action.text().startswith("Look through"))
    assert look.isCheckable() and not look.isChecked()
    look.trigger()
    assert view.cutaway and tab.window.settings["animation_cutaway"] is True
    cut = view.cut_for(house, eye)
    assert np.allclose(cut[:3], (0.0, 0.0, -1.0)) and abs(cut[3] - (10.0 - 0.45 * 1.7)) < 1e-6 and abs(cut[4] - (0.05 + 0.25 * 1.7)) < 1e-6
    assert view.cut_for(chair, eye) is None and view.cut_for(body, eye) is None
    tab._look_through(False)
    # a thing that comes with its texture: the places in the texture follow the points, and the file is kept for the picture
    points = np.array(((0, 0, 0), (1, 0, 0), (0, 1, 0)), "<f4")
    data = points.tobytes() + points.tobytes() + np.array((0, 1, 2), "<u4").tobytes() + np.array(((0, 0), (1, 0), (0, 1)), "<f4").tobytes()
    view.receive({"removed": [], "handles": {}, "parts": [{"id": 7, "count": 3, "topology": {
        "name": "Wall", "character": False, "index_count": 3, "color": [0.5, 0.5, 0.5], "uv": True,
        "groups": [{"picture": "wall.jpg", "gaps": "", "start": 0, "count": 3}]}}]}, data)
    wall = view.meshes.pop(7)
    assert wall.groups == [(0, 3, ("wall.jpg", ""), (1.0, 1.0, 1.0))] and wall.pending and wall.uv.tolist() == [[0, 0], [1, 0], [0, 1]] and wall.count == 3
    assert not view.skins                                           # the characters keep one colour until it is asked for
    tab._show_skins(True)
    assert view.skins and tab.window.settings["animation_skins"] is True
    tab._show_skins(False)
    assert view._picture(("no such file.jpg", "")) is None          # it can't be read: the thing keeps its colour
    # a world with seats in it: the character goes to the nearest one
    told = []
    with monkeypatch.context() as patch:
        patch.setattr(tab.cue_editor, "add", lambda cue: told.append((cue.kind, cue.name, cue.live)))
        patch.setattr(tab, "_walk_there", lambda place: None)
        patch.setattr(tab, "_use_ground", lambda: None)
        patch.setattr(tab, "_room_for", lambda seconds: None)
        tab.metadata = {"cast": [{"rig": "Actor"}], "things": [
            {"name": "Park", "at": [10.0, 0.0], "ground": 0.0, "turn": 0.0, "mid": [0.0, 0.0], "front": 0.0, "deep": 0.0, "seat": None,
             "world": True, "size": [60.0, 60.0],
             "seats": [{"name": "bench", "mid": [-9.0, 5.0], "front": 0.0, "deep": 0.24, "seat": 0.45, "size": [0.48, 1.6], "floor": 0.1},
                       {"name": "bench", "mid": [30.0, 0.0], "front": 0.0, "deep": 0.24, "seat": 0.45, "size": [0.48, 1.6], "floor": 0.0}]}]}
        tab._fill_things()
        assert "Sit on the nearest seat of Park" in [tab.things.itemText(i) for i in range(tab.things.count())]
        assert tab._named_thing("sits on the bench", "seat", ("bench",)) == "Park"
        tab._sit_on("Park")
        kind, name, live = told.pop()
        assert (kind, name, live["gesture"]) == ("gesture", "Sit · the bench", "sit")
        far = 0.15 * 0.24 + 0.23 * 1.7
        assert live["seat"] == pytest.approx([1.0 + far, 5.0, 0.1]) and live["face"] == 0.0     # the one beside it, on its floor
        # or the one that is clicked: the next click on the ground says which
        items = [tab.things.itemText(i) for i in range(tab.things.count())]
        before = tab.mode.currentIndex()
        tab._do_thing(items.index("Sit on a seat of Park that you click"))
        assert tab.mode.currentData() == "go" and "Click on the ground" in tab.message.text() and not told
        tab._point_at((39.0, 1.0, 0.0))
        kind, name, live = told.pop()
        assert live["seat"] == pytest.approx([40.0 + far, 0.0, 0.0]) and tab.mode.currentIndex() == before and tab._seat_pick is None
        tab._do_thing(items.index("Sit on a seat of Park that you click"))
        tab.mode.setCurrentIndex(tab.mode.findData("grab"))         # something else was chosen: forgotten
        assert tab._seat_pick is None
        tab.mode.setCurrentIndex(before)
    assert view.cut_for(house, eye) is None and tab.window.settings["animation_cutaway"] is False
    tab.viewport.handles = {}
    tab.add_thing()
    tab.cards.thing_kind.setCurrentIndex(0)
    grid = tab.cards.grid
    grid.activated.emit(grid.model().index(0))
    assert tab.pages.currentWidget() is tab.work and started[0]["thing"].endswith("Chair.duf") and tab._thing_name == "Chair"
    tab._not_made("No file.")
    assert "Chair could not be put into the scene. No file." in tab.message.text()
    # where it stands, how it is turned and whether it is gone belong to the take of the one in front
    tab.take.others = [motion.Take(tab.source, "Scene", "Friend", 1, 61, 30)]
    tab.metadata = {"things": [{"name": "Chair", "at": [0.0, 0.0]}]}
    tab._move_thing("Chair", (2.0, -1.0))
    tab._fill_things()
    assert [tab.things.itemText(i) for i in range(tab.things.count())] == ["Things in the scene…", "Turn Chair a quarter", "Take Chair out",
                                                                                 "Build an umbrella that opens"]
    tab._do_thing(1)
    assert tab.take.things == {"Chair": {"to": [2.0, -1.0], "turn": 1.570796}}
    again = motion.from_dict(motion.to_dict(tab.take))
    assert again.things == tab.take.things
    front = motion.directing(again, "Friend")
    assert front.things == tab.take.things and front.others[0].things == {}
    tab._do_thing(2)
    assert tab.take.things["Chair"]["gone"] is True
    assert [tab.things.itemText(i) for i in range(tab.things.count())] == ["Things in the scene…", "Bring Chair back", "Build an umbrella that opens"]
    tab._do_thing(1)                            # and back again: it was only switched off
    assert "gone" not in tab.take.things["Chair"] and tab.things.itemText(2) == "Take Chair out"
    # a world is switched off and on under World…, and a thing as big as a house counts as one
    tab.metadata["things"].append({"name": "City street", "at": [0.0, 0.0], "turn": 0.0, "mid": [0.0, 0.0], "world": True})
    tab.metadata["things"].append({"name": "Villa", "at": [0.0, 0.0], "turn": 0.0, "mid": [0.0, 0.0], "size": [14.0, 9.0]})
    assert tab._worlds_here() == ["City street", "Villa"]
    tab._fill_worlds()
    shown = [(action.text(), action.isChecked()) for action in tab.world_menu.actions() if action.isCheckable() and not action.text().startswith(("Look through", "Show the characters"))]
    assert shown == [("City street", True), ("Villa", True)]
    assert [action.text() for action in tab.world_menu.actions() if action.text().startswith("Build: ")] == [
        "Build: City street", "Build: Park", "Build: Living room", "Build: Basketball court"]
    tab._switch_world("City street", False)
    assert tab.take.things["City street"] == {"gone": True}
    tab._fill_worlds()
    assert [action.isChecked() for action in tab.world_menu.actions() if action.isCheckable() and not action.text().startswith(("Look through", "Show the characters"))] == [False, True]
    tab._switch_world("City street", True)
    assert tab.take.things["City street"] == {}
    tab.metadata["things"] = tab.metadata["things"][:1]
    # a thing with a seat can be sat on: the character walks to the place in front of it and turns its back to it
    tab.take.things = {"Chair": {"to": [2.0, -1.0], "turn": 1.570796}}
    tab.metadata = {"things": [{"name": "Chair", "at": [0.0, 0.0], "turn": 0.0, "mid": [0.0, 0.0], "front": -1.570796, "deep": 0.3, "seat": 0.45}],
                    "cast": [{"rig": tab.take.rig, "start": [0.0, 0.0, 1.0], "heading": 0.0}]}
    tab._fill_things()
    assert tab.things.itemText(1) == "Sit on Chair"
    told, add = [], tab.cue_editor.add
    tab.cue_editor.add = lambda cue: (cue.kind in ("ground", "extend") or told.append((cue.kind, cue.name, cue.live)), add(cue))
    tab.toggle_play = lambda: None
    tab.cue_editor.use_take(tab.take)
    tab._do_thing(1)
    far = 0.15 * 0.3 + 0.23 * tab.viewport.character_height
    (kind, name, live), = told
    assert (kind, name, live["gesture"]) == ("gesture", "Sit · Chair", "sit") and "via" not in live
    assert live["seat"] == pytest.approx([2.0 + far, -1.0, 0.0], abs=1e-4) and abs(live["face"]) < 1e-4
    assert tab.take.place is None and not tab.take.still       # it is not put there: it goes there
    tab.viewport.handles["pelvis"] = (0.0, 1.0, 2.0)            # it is behind the chair: around it, on its own side
    tab._do_thing(1)
    via = told[-1][2]["via"]
    assert via[0] > 2.0 + far and via[1] < -1.0
    del tab.viewport.handles["pelvis"]
    assert any(cue.kind == "ground" for cue in tab.take.cues)
    tab.physics.setChecked(True)
    assert tab.take.physics and all(other.physics for other in tab.take.others)
    # a small thing can be picked up and carried like a rock
    tab.metadata["things"].append({"name": "Ball", "at": [1.0, 1.0], "ground": 0.0, "turn": 0.0, "mid": [0.5, 0.0], "front": 0.0, "deep": 0.1,
                                   "seat": None, "loose": True, "radius": 0.11, "middle": 0.11})
    tab._fill_things()
    offered = [tab.things.itemText(i) for i in range(tab.things.count())]
    assert "Pick up Ball" in offered and "Pick up Chair" not in offered
    tab.toggle_play = lambda: None
    tab._do_thing(offered.index("Pick up Ball"))
    cue = tab.take.cues[-1]
    assert cue.kind == "rock" and cue.live == {"place": [1.5, 1.0, 0.0], "size": 0.22, "carry": True, "thing": "Ball"}
    assert motion.from_dict(motion.to_dict(tab.take)).cues[-1].live["thing"] == "Ball"
    # the words know the things of the scene by their names
    assert tab._named_thing("picks up the ball", "loose", ("ball",)) == "Ball"
    assert tab._named_thing("sits down on the chair", "seat", ("chair",)) == "Chair"
    assert tab._named_thing("picks up a rock", "loose", ("ball",)) is None
    told.clear()
    tab.words.setText("sits on the chair")
    tab._act_out()
    assert told[-1][2]["seat"] == pytest.approx([2.0 + far, -1.0, 0.0], abs=1e-4)
    tab._do_thing(offered.index("Pick up Ball"))
    assert sum(cue.kind == "rock" for cue in tab.take.cues) == 1 and "already picks up Ball" in tab.message.text()
    # and kicked: the character is sent on through it, and physics is on for that
    assert "Kick Ball" in offered and "Kick Chair" not in offered
    tab.physics.setChecked(False)
    tab.viewport.handles["pelvis"] = (1.5, 1.0, 1.0)            # at x 1.5, y -1; the ball's middle is at 1.5, 1
    told.clear()
    tab.words.setText("Kicks the ball")
    tab._act_out()
    assert not told and "can't be kicked" in tab.message.text()     # it was told to pick it up
    tab.take.cues = [cue for cue in tab.take.cues if cue.kind != "rock"]
    tab._act_out()
    (kind, name, live), = told
    assert (kind, name) == ("go", "Kicks Ball") and tab.take.physics
    assert live["place"] == pytest.approx([1.5, 1.0 + 0.7 * tab.viewport.character_height, 0.0], abs=1e-4)
    # one that something has moved is kicked, or picked up, where it lies now
    tab.viewport.handles["thing:Ball"] = (4.0, 0.0, -6.0)
    assert tab._thing_to_carry("Ball")["place"] == pytest.approx([4.0, 6.0, 0.0])
    del tab.viewport.handles["thing:Ball"]
    # to somebody: it goes around the ball to the side that is away from them, and through it their way
    tab.take.others = [motion.Take(tab.take.source, "Scene", "Friend", 1, 40, 30)]
    tab.viewport.handles["actor:Friend"] = (1.5, 1.6, 3.0)      # at x 1.5, y -3: the same side of the ball as the character
    tab._fill_things()
    assert "Kick Ball to Friend" in [tab.things.itemText(i) for i in range(tab.things.count())]
    told.clear()
    tab.words.setText("kicks the ball to Friend")
    tab._act_out()
    (kind, name, live), = told
    on = 0.7 * tab.viewport.character_height
    assert (kind, name) == ("go", "Kicks Ball to Friend") and live["place"] == pytest.approx([1.5, 1.0 - on, 0.0], abs=1e-4)
    assert live["kick"] == {"thing": "Ball", "at": "Friend"}
    assert len(live["via"]) == 2 and live["via"][1] == pytest.approx([1.5, 1.0 + 1.3 * on, 0.0], abs=1e-4)
    assert abs(live["via"][0][0] - 1.5) == pytest.approx(1.3 * on, abs=1e-4)
    tab.take.others = []
    del tab.viewport.handles["pelvis"], tab.viewport.handles["actor:Friend"]
    tab.take = None
    tab.metadata = {}


def test_a_world_of_assetloom_is_built_into_the_scene_that_is_open(tmp_path, monkeypatch):
    from assetloom import animation_library as library
    monkeypatch.setattr(library, "FOLDER", str(tmp_path))
    job = library.world("street", str(tmp_path / "Walk 0123456789.blend"), "Scene", (1.5, -2.0), 1.64)
    assert job["world"] == "street" and job["name"] == "City street" and job["at"] == [1.5, -2.0] and job["height"] == 1.64
    assert job["base_scene"] == "Scene" and job["scene"] == job["together"] and job["scene"] != job["base"]
    assert os.path.basename(job["scene"]).startswith("Walk ") and job["scene"].endswith(".blend")
    with pytest.raises(ValueError):
        library.world("moon", str(tmp_path / "Walk.blend"), "Scene")


def test_a_model_of_your_own_plays_the_animations_that_fit_it(tab, monkeypatch, tmp_path):
    """As the Design tab knows it: a female Genesis 9 model plays the Genesis 9 animations, not those for men or Genesis 8."""
    jobs = []
    monkeypatch.setattr(tab.maker, "start", lambda _exe, _resources, job: jobs.append(job))
    monkeypatch.setattr(animation_cards.config, "save", lambda settings: None)
    own = tmp_path / "mine" / "April-v1.duf"
    own.parent.mkdir()
    own.write_text('{"scene": {"nodes": [{"url": "/data/DAZ%203D/Genesis%209/Base/Genesis9.dsf#Genesis9"}], '
                   '"modifiers": ["body_bs_Feminine", "BaseFeminine"]}}')
    him = tmp_path / "his" / "Max.duf"
    him.parent.mkdir()
    him.write_text('{"scene": {"nodes": [{"url": "/data/DAZ%203D/Genesis%208/Male/Genesis8Male.dsf"}]}}')
    assert library.model_about(str(own)) == ("Genesis 9", "female") and library.model_about(str(him)) == ("Genesis 8", "male")
    assert library.model_about(str(tmp_path / "none.duf")) == ("", "")
    index = tab.window.index
    assert library.sex_of(card(index, "Walk G8M")) == "male" and library.sex_of(card(index, "Run")) == ""
    tab.window.settings["models"] = {"Genesis 9": str(own)}
    tab.cards.refresh()
    assert tab.cards.cast.text() == "Played by: your models"
    assert tab.cards.actor_for(card(index, "Run")).primary_path == str(own)
    assert tab.cards.actor_for(card(index, "Walk G8M")) is None                 # for a man of Genesis 8: the plain one
    grid = tab.cards.grid
    grid.activated.emit(grid.model().index(0))
    assert jobs[-1]["character"] == str(own) and jobs[-1]["figure"] == "April-v1" and jobs[-1]["animation"].endswith("Run.duf")
    tab.show_cards()
    tab.window.settings["models_known"] = [str(him)]
    assert tab.cards.actor_for(card(index, "Walk G8M")).name == "Max"
    # an animation that is said to be for men does not get the female model, until you say she plays those
    walk = SimpleNamespace(name="Masculine Walk", type="daz", meta={"figure": "Genesis 9"}, primary_path=card(index, "Run").primary_path)
    assert library.sex_of(walk) == "male" and library.model_for(tab.window.settings, walk) == ""
    tab.cards._fill_models()
    said = sorted(action.text() for action in tab.cards.own.menu().actions() if action.isChecked())
    assert said == ["April-v1 plays the Genesis 9 animations for women", "Max plays the Genesis 8 animations for men"]
    tab.cards._model_plays(str(own), "male", True)
    assert library.model_for(tab.window.settings, walk) == str(own) and library.model_sex(tab.window.settings, str(own)) == "male"
    # the plain character again, for everything
    tab.cards.cast.click()
    assert not tab.cards.own.isHidden()
    tab.cards.plain.click()
    assert tab.cards.actor_for(card(index, "Run")) is None and tab.cards.cast.text() == "Played by: plain character"


def test_a_model_whose_file_does_not_say_plays_what_nobody_else_does(tmp_path):
    own = tmp_path / "Sam.duf"
    own.write_text('{"url": "/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf"}')
    settings = {"models_known": [str(own)]}
    for name in ("Run", "Masculine Run", "Feminine Run"):
        row = SimpleNamespace(name=name, type="daz", meta={"figure": "Genesis 9"}, primary_path="/lib/People/Genesis 9/a.duf")
        assert library.model_for(settings, row) == str(own)
    eight = SimpleNamespace(name="Run", type="daz", meta={"figure": "Genesis 8 Female"}, primary_path="/lib/a.duf")
    assert library.model_for(settings, eight) == ""


def test_the_models_of_all_your_folders_are_offered_each_once(tmp_path):
    body = '{"url": "/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf", "shape": "Feminine"}'
    for folder, name, text in (("a", "April-v1.duf", body), ("a", "April-v2.duf", body + " "), ("a", "Pose.duf", "{}"),
                               ("b", "April-v1.duf", body), ("b", "Eve.duf", body + "  ")):
        (tmp_path / folder).mkdir(exist_ok=True)
        (tmp_path / folder / name).write_text(text)
    settings = {"models": {"Genesis 9": str(tmp_path / "a" / "April-v1.duf")}, "models_known": [str(tmp_path / "b" / "Eve.duf")]}
    found = [os.path.relpath(path, tmp_path).replace("\\", "/") for path in library.models(settings)]
    assert found == ["b/Eve.duf", "a/April-v1.duf", "a/April-v2.duf"]       # not the pose, and the copy of April-v1 only once
    row = SimpleNamespace(name="Run", type="daz", meta={"figure": "Genesis 9"}, primary_path="/lib/a.duf")
    assert library.model_for(settings, row).endswith("Eve.duf")             # the one you used last comes first


def test_the_model_is_switched_inside_the_scene_and_what_was_directed_stays(tab, monkeypatch, tmp_path):
    jobs = []
    monkeypatch.setattr(tab.maker, "start", lambda _exe, _resources, job: jobs.append(job))
    monkeypatch.setattr(animation_cards.config, "save", lambda settings: None)
    own = tmp_path / "mine" / "April-v1.duf"
    own.parent.mkdir()
    own.write_text('{"url": "/data/DAZ 3D/Genesis 9/Base/Genesis9.dsf", "shape": "Feminine"}')
    tab.window.settings["models"] = {"Genesis 9": str(own)}
    run = card(tab.window.index, "Run")
    tab.open_card(run, None)                                    # the plain character plays it
    assert jobs[-1]["character"].endswith("Genesis 9.duf") and tab._row is run
    tab.source = tab._row_scene                                 # as when Blender has made and opened it
    motion = animation_page.motion
    tab.take = motion.Take(tab.source, "Scene", "Genesis 9", 1.0, 31.0, 30.0)
    tab.take.cues.append(motion.Cue("stumble", 0.5, 1.0, "Stumble & catch"))
    tab.take.still, tab._selected = True, True
    assert tab._own_scene()
    tab._fill_models()
    assert [action.text() for action in tab.model_menu.actions() if action.text()] == ["April-v1", "Plain Genesis 9"]
    tab._switch_model(str(own))
    assert jobs[-1]["character"] == str(own) and tab._kept["still"] and [cue.kind for cue in tab._kept["cues"]] == ["stumble"]
    assert tab.window.settings["animation_models"] == {"female": str(own)}
    # with somebody else in the scene it is not switched: that scene is not the card's own any more
    tab.source, tab.take = tab._row_scene, motion.Take(tab._row_scene, "Scene", "April", 1.0, 31.0, 30.0)
    tab.take.things["Chair"] = {}
    before = len(jobs)
    tab._switch_model("")
    assert len(jobs) == before and not tab._own_scene()
    # the switch for the textures of the characters
    assert not tab.viewport.skins
    tab.skins_button.click()
    assert tab.viewport.skins and tab.window.settings["animation_skins"] is True
    tab.dirty = False


def test_the_menu_next_to_the_scene_tells_clothes_things_and_characters_apart(tab, monkeypatch):
    from assetloom.ui import animation_shelf
    index = tab.window.index
    run = card(index, "Run")
    ids, same, sorts = animation_shelf.everything(index, run, adult="hide")
    names = {row.name: sorts[row.id] for row in index.get_many(ids)}
    assert names == {"Run": "animation", "Walk G8M": "animation", "Skirt": "wear", "Curls": "wear", "Chair": "thing",
                     "Kitchen": "thing", "Genesis 9": "character", "Genesis 8 Basic Male": "character"}
    assert "Stand" not in names and same == 1           # a pose is nothing for a scene
    assert [library.sort_of(card(index, name)) for name in ("Run", "Skirt", "Curls", "Chair", "Kitchen", "Genesis 9", "Stand")] == [
        "animation", "wear", "wear", "thing", "thing", "character", ""]

    did = []
    for name in ("_bring", "_bring_thing", "_bring_model"):
        monkeypatch.setattr(tab, name, lambda row, name=name: did.append((name, row.name)))
    monkeypatch.setattr(tab, "_put_on", lambda row, rig: did.append(("_put_on", row.name, rig)))
    tab.pages.setCurrentWidget(tab.work)
    tab.shelf.show_for(run)
    tab._update_controls()
    QApplication.processEvents()
    shelf = tab.shelf
    shelf.kind.setCurrentIndex(shelf.kind.findText("Clothing"))
    assert [r.name for r in shelf.grid.model().rows[:]] == ["Skirt"] and "put it on" in shelf.note.text()
    shelf.kind.setCurrentIndex(shelf.kind.findText("Everything"))
    assert [r.name for r in shelf.grid.model().rows[:]][:2] == ["Run", "Walk G8M"] and len(shelf.grid.model().rows) == 8
    tab.take, tab.source, tab._selected = animation_page.motion.Take("a.blend", "Scene", "Actor", 1, 40, 30), "a.blend", True
    tab.take.others.append(animation_page.motion.Take("a.blend", "Scene", "Friend", 1, 40, 30))
    tab.viewport.animation_dropped.emit(card(index, "Skirt").id, "Friend")      # onto the one it is dropped on
    tab.viewport.animation_dropped.emit(card(index, "Curls").id, "")            # or the one that is directed
    shelf.chosen.emit(card(index, "Chair"))
    shelf.chosen.emit(card(index, "Genesis 9"))
    shelf.chosen.emit(card(index, "Walk G8M"))
    assert did == [("_put_on", "Skirt", "Friend"), ("_put_on", "Curls", "Actor"), ("_bring_thing", "Chair"),
                   ("_bring_model", "Genesis 9"), ("_bring", "Walk G8M")]
    tab.take, tab._selected = None, False


def test_clothes_for_a_character_of_the_scene_are_a_job_of_their_own(shelf):
    job = library.wear(card(shelf, "Skirt"), "/made/Run 0123456789.blend", "Scene", "Friend")
    assert job["wear"].endswith("Skirt.duf") and job["onto"] == "Friend" and "thing" not in job
    assert job["base"] == "/made/Run 0123456789.blend" and job["scene"] == job["together"] != job["base"]
