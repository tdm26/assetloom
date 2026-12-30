"""The outfit bar under the list: things picked from different searches (a person, hair, clothing, colors) that go to
DAZ Studio or Blender together. A saved outfit is a collection, so it is in the sidebar, the backups and the sync."""
from __future__ import annotations

import functools
import html
from collections import Counter

from PySide6.QtCore import QSize, Qt, QThreadPool
from PySide6.QtWidgets import (QAbstractItemView, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .. import APP_NAME, applog, bases, config, dazfile, footpose, lighter, suggest, texmem, upgrade
from ..db import Index
from ..scanner import item_id
from . import itempage
from .workflow import plural

MOST = 60
FULL = 0.75              # of the graphics card: the scene, its light and the render itself need room too
MORE = (("Hair", "cat:hair"), ("Clothing", "cat:wardrobe"), ("Shoes", "cat:wardrobe shoes or boots or heels or sandals or sneakers"),
        ("Accessories", "cat:accessory"), ("Poses", "cat:pose"), ("Expressions", "cat:expression"))
WORN = ("Wardrobe", "dForce", "Hair", "Accessory", "Anatomy")


def possible(row) -> bool:
    return row is not None and row.type == "daz" and row.primary_path.lower().endswith(".duf")


def _sex(figure: str) -> str:
    low = figure.lower()
    return "f" if "female" in low else "m" if "male" in low else ""


def models(rows) -> list[str]:
    """The Genesis models of the people in the outfit, or without a person the one that most things were made for."""
    def model(r):
        return (r.meta or {}).get("figure") or ""
    rows = [r for r in rows if model(r).startswith("Genesis")]
    people = {model(r) for r in rows if r.subtype in ("Character", "Figure")}
    return sorted(people) or [m for m, _n in Counter(       # a character can be only a preset: "Buffy Apply"
        model(r) for r in [r for r in rows if r.subtype in WORN] or rows).most_common(1)]


def for_another_model(rows) -> tuple[str, list]:
    """(the model of the person in the outfit, the things to wear that were made for another one). Without a person it
    is the model that most of them were made for. Genesis 8 and 8.1 wear the same things, and Genesis 9 is one model."""
    def model(r):
        return (r.meta or {}).get("figure") or ""
    worn = [r for r in rows if r.subtype in WORN and model(r).startswith("Genesis")]
    want = models(rows)                          # two people: a thing can be for either of them

    def fits(a, b):
        return upgrade.generation(a) == upgrade.generation(b) and (not _sex(a) or not _sex(b) or _sex(a) == _sex(b))
    return " and ".join(want), [r for r in worn if not any(fits(model(r), w) for w in want)]


def feet_for(index, rows):
    """The pose that puts the feet of the outfit's person in its shoes, as the maker of the shoes has it, or None. Only
    for one person, and only a pose that leaves the rest of the body alone."""
    people = [r for r in rows if r.subtype in ("Character", "Figure")]
    if len(people) != 1 or any(r.subtype == "Pose" and footpose.FEET.search(r.name) for r in rows):
        return None
    made = {upgrade.generation(m) for m in models(people)}
    kinds, found = ("Pose", "Shape Preset", "Properties Preset"), {}
    for r in (r for r in rows if r.subtype in WORN and suggest.is_shoe(r)):
        if upgrade.generation((r.meta or {}).get("figure") or "") not in made:
            continue
        pose = index.get(item_id(footpose.beside(
            r.primary_path, lambda f: getattr(index.get(item_id(f)), "subtype", "") in kinds) or "-"))
        if pose is not None and pose.id not in index.marked_ids("hidden") and _only_feet(pose.primary_path, pose.mtime):
            found[pose.id] = pose
    return next(iter(found.values())) if len(found) == 1 else None


@functools.lru_cache(512)
def _only_feet(path: str, _when) -> bool:
    scene = (dazfile.load_json(path) or {}).get("scene")
    turns = scene.get("animations") if isinstance(scene, dict) else ()
    return footpose.only_feet([a.get("url") for a in turns or () if isinstance(a, dict)])


class _Things(QListWidget):
    """The pictures, side by side."""

    def __init__(self, bar):
        super().__init__()
        self.bar = bar
        self.setViewMode(QListWidget.IconMode)
        self.setFlow(QListWidget.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListWidget.Static)
        self.setIconSize(QSize(56, 56))
        self.setGridSize(QSize(88, 80))
        self.setFixedHeight(98)
        self.setTextElideMode(Qt.ElideRight)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setDragDropMode(QAbstractItemView.NoDragDrop)
        self.setContextMenuPolicy(Qt.CustomContextMenu)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.bar.take_out(self.chosen())
            return
        super().keyPressEvent(e)

    def chosen(self) -> list[str]:
        return [it.data(Qt.UserRole) for it in self.selectedItems()]


class OutfitBar(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.ids: list[str] = []
        self.asking = None
        self.suggested: list[str] = []           # what "Surprise me" put in: the next press replaces it
        self.colors: dict = {}                   # {a piece: (ids looked at, some of its looks)}
        self.coloring = None
        self.color_next = None                   # pieces of a newer idea that wait for theirs
        self.pool = None                         # (for what, a suggest.Pool)
        self.need = self.has = 0                 # bytes of graphics memory: of all pieces, and of the card
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)
        from .main_window import FlowLayout
        holder = QWidget()
        top = FlowLayout(holder, spacing=6)         # wraps onto a second line in a narrow window
        self.info = QLabel()
        self.info.setTextFormat(Qt.PlainText)
        self.info.setMinimumHeight(self.info.fontMetrics().height() + 8)
        top.addWidget(self.info)
        self.b_more = QPushButton("Find more")
        self.b_more.setMenu(QMenu(self))
        self.b_more.menu().aboutToShow.connect(self._fill_more)
        top.addWidget(self.b_more)
        self.b_idea = QPushButton("Surprise me")
        self.b_idea.setToolTip("Hair, clothing, shoes and a pose from your library that fit the person. Press again for others.\n"
                               "What you put in yourself stays. Ctrl+Z brings the one before back")
        self.b_idea.clicked.connect(self.surprise)
        top.addWidget(self.b_idea)
        self.b_daz = QPushButton("Send to DAZ")
        self.b_daz.setToolTip("Everything in the outfit, in the right order: the person first, then hair and clothing, each with its colors")
        self.b_daz.clicked.connect(lambda: self.send("daz"))
        self.b_blender = QPushButton("Send to Blender")
        self.b_blender.clicked.connect(lambda: self.send("blender"))
        self.b_save = QPushButton("Save...")
        self.b_save.setToolTip("Keep this outfit under Collections in the sidebar. Right-click it there to send it or to change it")
        self.b_save.clicked.connect(self.save)
        self.b_clear = QPushButton("Clear")
        self.b_clear.setToolTip("Empty the outfit. Nothing is deleted from your library")
        self.b_clear.clicked.connect(lambda: self.put([]))
        for b in (self.b_daz, self.b_blender, self.b_save, self.b_clear):
            top.addWidget(b)
        lay.addWidget(holder)
        self.note = QLabel(wordWrap=True)
        self.note.setTextFormat(Qt.RichText)
        self.note.linkActivated.connect(self._note_link)
        lay.addWidget(self.note)
        self.list = _Things(self)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemDoubleClicked.connect(lambda it: self._open(it.data(Qt.UserRole)))
        lay.addWidget(self.list)
        win.model.signals.done.connect(self._picture)
        self.hide()

    # ---- what is in it
    def rows(self) -> list:
        return self.win.index.rows_of(self.ids)

    def put(self, ids, save: bool = True) -> None:
        """Exactly these items. Not saved at the start: something can be missing only until a scan is done."""
        self.ids = list(dict.fromkeys(ids))
        rows = self.rows()
        self.ids = [r.id for r in rows]
        if save and self.win.settings.get("outfit", []) != self.ids:
            self.win.settings["outfit"] = self.ids
            sent = self.win.settings.get("outfit_sent") or {}
            self.win.settings["outfit_sent"] = {h: [i for i in some if i in self.ids] for h, some in sent.items()}
            config.save(self.win.settings)
        self.list.clear()
        for r in rows:
            it = QListWidgetItem(self.win.model.picture(r), r.name)
            it.setData(Qt.UserRole, r.id)
            fits = (r.meta or {}).get("figure")
            it.setToolTip("%s\n%s%s\nDouble-click %s, Delete to take it out" % (
                r.name, r.subtype or "", "\nFits: " + fits if fits else "",
                "for its colors and styles" if itempage.has_page(self.win, r) else "to show it"))
            self.list.addItem(it)
        self.setVisible(bool(rows))
        self.say()

    def say(self) -> None:
        need = sum(map(self.win.index.memory_of, self.ids))
        text = "Outfit: %s" % plural(len(self.ids), "item")
        if need:
            has = 0
            if texmem.card.cache_info().currsize:
                has = texmem.card()[1]
            elif need >= 1024 ** 3 and self.asking is None:         # the driver takes a moment to answer
                from .tools import _Task
                self.asking = _Task(lambda _t: texmem.card())
                self.asking.sig.done.connect(lambda _r: self.say())
                QThreadPool.globalInstance().start(self.asking)
            text += ", about %s of%s graphics memory" % (texmem.size_text(need), " your %s of" % texmem.size_text(has) if has else "")
        self.info.setText(text)
        self.need, self.has = need, has if need else 0
        self.look()

    def _lighter(self) -> dict:
        """{a piece: its lighter copy}: the best looking copies, or the smallest when those would still be too much.
        One that was just made is not measured yet and counts as 0."""
        have = {}
        for r in self.rows():
            now = self.win.index.memory_of(r.id)
            copies = [c for c in lighter.copies_of(self.win.index, r.primary_path) if c[2] < now]       # 4K, 2K, 1K
            if copies:
                have[r.id] = now, copies
        after = self.need - sum(now - copies[0][2] for now, copies in have.values())
        return {i: copies[-1 if after > self.has * FULL else 0][0] for i, (_n, copies) in have.items()}

    def _heavy(self) -> list[str]:
        """The files that take most of the memory and are no lighter copies yet, the heaviest first."""
        rows = [(self.win.index.memory_of(r.id), r.primary_path) for r in self.rows() if not lighter.size_of(r.primary_path)]
        return [p for n, p in sorted(rows, reverse=True) if n >= max(300 * 1024 ** 2, self.need // 20)]

    def look(self) -> None:
        """What to know before it is sent: missing files, and things made for another Genesis model."""
        rows, lines = self.rows(), []
        self.b_more.setVisible(bool(models(rows)))
        self.b_idea.setVisible(bool(models(rows)))
        link = " <a style='color:#d9822b' href='%s'>%s</a>"

        def names(some):
            return html.escape(", ".join(r.name for r in some[:4])) + (" and %d more" % (len(some) - 4) if len(some) > 4 else "")
        lost = [r for r in rows if r.id in self.win.model.missing_ids]
        if lost:
            lines.append("<span style='color:#e57373'>Files are missing:</span> %s." % names(lost)
                         + link % ("show:" + lost[0].id, "See which"))
        if self.has and self.need > self.has * FULL:
            line = "<span style='color:#e57373'>This may be too much for your graphics card</span>, and a render would then be very slow."
            if self._lighter():
                line += link % ("swap", "Use the lighter copies you have")
            elif self._heavy():
                line += link % ("make", "Make lighter copies...")
            lines.append(line)
        want, other = for_another_model(rows)
        if other:
            lines.append("<span style='color:#e0a84e'>Not made for %s:</span> %s. DAZ Studio fits it when it loads." % (
                html.escape(want), names(other)))
            if any(self.win.upgrade.openable(r) for r in other):
                lines[-1] += link % ("upgrade", "Make a version for it instead")
        if feet_for(self.win.index, rows):
            on = self.win.settings.get("outfit_feet", True)
            lines.append(("The feet go into the shoes: their foot pose is sent along." if on else
                          "The foot pose of the shoes is not sent along.") + link % ("feet", "Leave it out" if on else "Send it"))
        self.note.setText("<br>".join(lines))
        self.note.setVisible(bool(lines))

    def surprise(self) -> None:
        """Hair, clothing, shoes and a pose that fit the person. Reading what there is takes a moment, so not in the window."""
        people = models(self.rows())
        if not people or not self.b_idea.isEnabled():
            return
        who = {suggest.sex(r.primary_path) for r in self.rows() if r.subtype in ("Character", "Figure")} - {""}
        who = _sex(people[0]) or (who.pop() if len(who) == 1 else "")
        adult = "hide" if self.win.adult_combo.currentData() == "hide" else None
        lost = set(self.win.model.missing_ids)
        what = people[0], who, adult, len(lost), self.win.index._stamp()
        if self.pool and self.pool[0] == what:
            self._idea()
            return
        from .tools import _Task

        def work(_task):
            index = Index(config.DB_PATH)
            try:
                some = [index.search('fits:"%s" cat:%s' % (people[0], kind), adult=adult) for kind in ("wardrobe", "hair")]
                poses = suggest.some_poses(filter(possible, index.search(suggest.POSES % people[0], adult=adult)), who)
                return suggest.Pool(*([r for r in rows if possible(r) and r.id not in lost] for rows in some), who, poses)
            finally:
                index.conn.close()

        def done(res):
            self.b_idea.setEnabled(True)
            if isinstance(res, Exception):
                applog.log("surprise me: %r" % res)
                self.win.statusBar().showMessage("Could not look through your library: %s" % res, 6000)
                return
            self.pool = what, res
            if people == models(self.rows()):       # not emptied or changed to someone else meanwhile
                self._idea()
        self.b_idea.setEnabled(False)
        task = self._idea_task = _Task(work)
        task.sig.done.connect(done)
        QThreadPool.globalInstance().start(task)

    def _idea(self) -> None:
        rows, before = self.rows(), (list(self.ids), list(self.suggested))
        places = {suggest.place(r) for r in rows if r.id in self.suggested and r.subtype in WORN}
        keep = [r for r in rows if r.id not in self.suggested and not (      # a color of what goes out goes with it
            r.subtype not in WORN + ("Character", "Figure") and any(suggest.place(r).startswith(p + "/") or suggest.place(r) == p for p in places))]
        worn = [r for r in keep if r.subtype in WORN]
        need = {"hair", "clothing", "shoes"}
        if any(r.subtype == "Hair" for r in worn):
            need.discard("hair")
        if any(suggest.is_shoe(r) for r in worn):
            need.discard("shoes")
        if any(r.subtype in ("Wardrobe", "dForce") and suggest.is_clothing(r) for r in worn):
            need.discard("clothing")
        if sum(r.subtype in ("Character", "Figure") for r in keep) == 1 and not any(r.subtype in ("Pose", "Animation") for r in keep):
            need.add("pose")                        # with nobody in the outfit, or two, it is not clear who gets it
        said = self.win.statusBar().showMessage
        if not need:
            said("The outfit has hair, clothing, shoes and a pose already. Take one out to get an idea for it", 7000)
            return
        size, card = self.win.index.memory_of, texmem.card()[1] if texmem.card.cache_info().currsize else 0
        room = card * FULL - sum(size(r.id) for r in keep)
        there, new = {r.id for r in keep}, []
        for _ in range(12):                         # one that the graphics card can hold, when there is one
            some = [r for r in self.pool[1].pick(need) if r.id not in there]
            if some and (not new or sum(size(r.id) for r in some) < sum(size(r.id) for r in new)):
                new = some
            if new and (not card or sum(size(r.id) for r in new) <= room):
                break
        if not new or len(keep) + len(new) > MOST:
            said("There is nothing in your library that fits %s for this" % models(rows)[0] if not new
                 else "An outfit holds up to %d items" % MOST, 6000)
            return

        def back():
            self.put(before[0])
            self.suggested = before[1]
        self.win.remember_step("Surprise me", back)
        self.put([r.id for r in keep + new])
        self.suggested = [r.id for r in new]
        said("%s. Press Surprise me again for another idea" % ", ".join(r.name for r in new[:4]), 9000)
        self.another_color([r for r in new if r.subtype in WORN and bases.may_have_styles(self.win.index, r)], idea=True)

    def another_color(self, pieces, idea: bool = False) -> None:
        """Another look for each of these, taken at random from its own. The color it has in the outfit goes out.
        ``idea``: for what "Surprise me" just put in. It belongs to that step, and says nothing when there is none."""
        from .tools import _Task
        if self.coloring:
            if idea:                                # pressed again meanwhile: these are next
                self.color_next = pieces
            return
        if not pieces:
            return
        # looked up once, and again when a look came in by hand that was not looked at
        looks = {r.id for r in self.rows() if r.subtype == "Material Preset"}
        known = {r.id: self.colors[r.id][1] for r in pieces if r.id in self.colors and looks <= self.colors[r.id][0]}

        def work(_task):
            index = Index(config.DB_PATH)
            try:
                return {r.id: known[r.id] if r.id in known else bases.colors_of(index, r, looks) for r in pieces}
            finally:
                index.conn.close()

        def done(res):
            self.coloring = None
            following, self.color_next = self.color_next, None
            if following:
                self.another_color(following, idea=True)
            said = self.win.statusBar().showMessage
            if isinstance(res, Exception):
                applog.log("another color: %r" % res)
                said("Could not look for its colors: %s" % res, 6000)
                return
            self.colors.update((i, (looks | {c.id for c in every}, every)) for i, every in res.items())
            now, got, mine = list(self.ids), [], []
            still = [r for r in pieces if r.id in now]
            for i, new in suggest.one_color(still, res, set(now)).items():
                worn = {c.id for c in res[i]}
                now = [x for x in now if x not in worn]             # two colors would make two copies of it
                now.insert(now.index(i) + 1, new.id)
                got.append(new.name)
                if i in self.suggested:
                    mine.append(new.id)                             # goes out with it at the next idea
            if idea:
                if got and len(now) <= MOST:
                    self.put(now)
                    self.suggested += mine
                return
            if not got or len(now) > MOST:
                said("There is no other color for %s in your library" % pieces[0].name if not got
                     else "An outfit holds up to %d items" % MOST, 6000)
                return
            before = list(self.ids), list(self.suggested)

            def back():
                self.put(before[0])
                self.suggested = before[1]
            self.win.remember_step("another color", back)
            self.put(now)
            self.suggested += mine
            said("%s. Try another color again for the next one" % ", ".join(got[:4]), 8000)
        if not idea:
            self.win.statusBar().showMessage("Looking for its colors...", 5000)
        task = self.coloring = _Task(work)
        task.sig.done.connect(done)
        QThreadPool.globalInstance().start(task)

    def _fill_more(self) -> None:
        menu, people = self.b_more.menu(), models(self.rows())
        menu.clear()
        for m in people:
            menu.addSection("That fits " + m)
            for name, words in MORE:
                menu.addAction(name, lambda m=m, words=words: self._find(m, words))

    def _find(self, model: str, words: str) -> None:
        win = self.win
        win.reset_filters()
        win.search.setText('fits:"%s" %s ' % (model, words))        # more words can be typed behind it
        win.refresh()
        win.search.setFocus()

    def _note_link(self, href: str) -> None:
        what, _, aid = href.partition(":")
        if what == "show":
            self._show(aid)
        elif what == "swap":
            new = self._lighter()
            self.put(new.get(i, i) for i in self.ids)
            self.win.statusBar().showMessage("%s in the outfit replaced by %s" % (
                plural(len(new), "piece"), "its lighter copy" if len(new) == 1 else "their lighter copies"), 8000)
        elif what == "feet":
            self.win.settings["outfit_feet"] = not self.win.settings.get("outfit_feet", True)
            config.save(self.win.settings)
            self.look()
        elif what == "make":
            self.win.make_lighter(paths=self._heavy())
        else:
            self.win.open_upgrade(for_another_model(self.rows())[1])

    def add(self, rows) -> None:
        good = [r for r in rows if possible(r)]
        new = [r for r in good if r.id not in self.ids]
        said = self.win.statusBar().showMessage
        if not new:
            said("That is in the outfit already" if good else "Only DAZ items can be put in the outfit", 5000)
            return
        if len(self.ids) + len(new) > MOST:
            said("An outfit holds up to %d items" % MOST, 6000)
            return
        first = not self.ids
        self.put(self.ids + [r.id for r in new])
        self.list.scrollToItem(self.list.item(self.list.count() - 1))
        said("%s added to the outfit%s" % (new[0].name if len(new) == 1 else plural(len(new), "item"),
             ". Search for more and add it with the O key, then send it all together" if first else ""), 8000)

    def take_out(self, ids) -> None:
        self.put([i for i in self.ids if i not in set(ids)])

    def _picture(self, aid, path) -> None:
        if aid in self.ids:
            r = self.win.index.get(aid)
            if r is not None and self.win.model.icons.get(aid) is not None:
                self.list.item(self.ids.index(aid)).setIcon(self.win.model.picture(r))

    # ---- what to do with it
    def send(self, host: str) -> None:
        rows = self.rows()
        if len(rows) < len(self.ids):               # deleted or moved since
            self.put(r.id for r in rows)
        before = self.win.settings.get("outfit_sent") or {}
        there = [r for r in rows if r.id in before.get(host, ())]
        if there and len(there) < len(rows):
            rows = self._which(rows, there, host)
        feet = feet_for(self.win.index, rows) if self.win.settings.get("outfit_feet", True) else None
        if rows and self.win.send_rows(rows + [feet] if feet else rows, host):          # after a pose of the whole body
            self.win.settings["outfit_sent"] = {**before, host: list(self.ids)}
            config.save(self.win.settings)

    def _which(self, rows, there, host) -> list:
        """A piece was added to an outfit that was sent already: all of it again would put the person there twice."""
        new = [r for r in rows if r not in there]
        names = ", ".join(r.name for r in new[:4]) + (" and %d more" % (len(new) - 4) if len(new) > 4 else "")
        box = QMessageBox(QMessageBox.Question, APP_NAME, "You sent %d of these %d pieces to %s before. Send only what is new?\n\n"
                          "New: %s" % (len(there), len(rows), "Blender" if host == "blender" else "DAZ Studio", names), parent=self.win)
        box.setInformativeText("Send everything when you started a new scene. What you took out of the outfit stays in the "
                               "scene until you delete it there.")
        only = box.addButton("Send only the new", QMessageBox.AcceptRole)
        everything = box.addButton("Send everything", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(only)
        box.exec()
        return new if box.clickedButton() is only else rows if box.clickedButton() is everything else []

    def save(self) -> None:
        win = self.win
        name, ok = QInputDialog.getText(win, "Save the outfit", "Name of the outfit:", text=getattr(self, "name", ""))
        name = name.strip()
        if not ok or not name:
            return
        old = win._collection_called(name)
        if old:
            if QMessageBox.question(win, APP_NAME, "You already have a collection called \"%s\". Replace what is in it with this "
                                    "outfit? Ctrl+Z brings the old one back." % old["name"]) != QMessageBox.Yes:
                return
            cid, state = old["id"], win.index.collection_state(old["id"])

            def back():
                win.index.remove_from_collection(cid, win.index.collection_assets(cid))
                win.index.put_collection_back(state)
            win.remember_step("replace an outfit (%s)" % old["name"], back)
            win.index.remove_from_collection(cid, win.index.collection_assets(cid))
        else:
            cid = win.index.add_collection(name)
        win.index.add_to_collection(cid, self.ids)
        self.name = name
        win.reload_sidebar()
        if win.filter["collection_id"] == cid:
            win.refresh()
        win.statusBar().showMessage("Saved as \"%s\", under Collections in the sidebar" % name, 8000)

    def open_saved(self, cid) -> None:
        """A collection from the sidebar, to change it or send it."""
        rows = [r for r in self.win._coll_rows(cid) if possible(r)]
        if not rows or len(rows) > MOST:
            self.win.statusBar().showMessage("An outfit holds up to %d items" % MOST if rows else "There are no DAZ items in it", 6000)
            return
        if self.ids and set(self.ids) != {r.id for r in rows} and QMessageBox.question(
                self.win, APP_NAME, "The outfit bar holds %s. Replace what is in it?" % plural(len(self.ids), "item")) != QMessageBox.Yes:
            return
        self.name = next((c["name"] for c in self.win.index.collections() if c["id"] == cid), "")
        self.put(r.id for r in rows)

    def _show(self, aid) -> None:
        self.win.reveal_asset(aid)

    def _open(self, aid) -> None:
        """Clothing, hair or a person: the page with its colors, styles and poses, to pick one for the outfit."""
        r = self.win.index.get(aid)
        if r is None or not itempage.has_page(self.win, r):
            self._show(aid)
            return
        self.win.show_page(0)
        itempage.open_item(self.win, r)
        self.win.statusBar().showMessage("Click a color or style and press O to add it to the outfit", 8000)

    def _menu(self, pos) -> None:
        it = self.list.itemAt(pos)
        if it is None:
            return
        menu = QMenu(self)
        ids = self.list.chosen() or [it.data(Qt.UserRole)]
        if len(ids) == 1:
            r = self.win.index.get(ids[0])
            if r is not None and itempage.has_page(self.win, r):
                menu.addAction("Colors and styles...", lambda: self._open(ids[0]))
            menu.addAction("Show it in the list", lambda: self._show(ids[0]))
        wear = [r for r in self.win.index.rows_of(ids) if r.subtype in WORN and bases.may_have_styles(self.win.index, r)]
        if wear:
            menu.addAction("Try another color", lambda: self.another_color(wear))
        menu.addAction("Take out of the outfit", lambda: self.take_out(ids))
        menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()

    # ---- cards dropped on it
    def dragEnterEvent(self, e):
        from .main_window import ASSET_MIME
        e.acceptProposedAction() if e.mimeData().hasFormat(ASSET_MIME) else e.ignore()

    def dropEvent(self, e):
        from .main_window import ASSET_MIME
        e.setDropAction(Qt.CopyAction)
        e.accept()
        self.add(self.win.index.rows_of(bytes(e.mimeData().data(ASSET_MIME)).decode().split("\n")))
