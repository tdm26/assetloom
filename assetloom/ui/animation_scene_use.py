"""The character uses what is in the scene: opens and closes doors, goes through them, sits down at a table. Also the bar
in the view that offers this when the character is near something."""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from .. import animation_places as places
from .. import animation_take as motion
from .. import animation_words

WEAR_TIME = {"off": 2.4, "on": 2.2, "down": 2.4, "back": 3.8}
CLOTH_LONG = {"jacket": 4.2, "closed": 5.0, "shirt": 5.0, "dress": 5.0, "pants": 6.6, "skirt": 6.6, "shoes": 6.0, "socks": 6.0, "gloves": 4.6, "suit": 8.2, "dress-down": 7.0, "shirt-down": 7.0, "dress-up": 8.2, "shirt-up": 8.2, "shirt-zip": 5.7, "closed-zip": 5.7, "shirt-open": 4.2, "closed-open": 4.2, "dress-untie": 9.4, "shirt-untie": 9.4, "dress-tie": 10.6, "shirt-tie": 10.6, "suit-zip": 9.7, "suit-backzip": 10.2, "skirt-zip": 8.6, "stockings": 6.6, "cuffs": 5.0, "belt": 3.6, "necklace": 4.0, "accessory": 3.2, "piece": 3.2, "dress-unzip": 9.0, "shirt-unzip": 9.0, "dress-zipup": 10.2, "shirt-zipup": 10.2}   # as in hosts/blender/animation_doll.py
CLOTH_ROOM = {"closed": 0.42, "shirt": 0.40, "dress": 0.60, "pants": 0.58, "skirt": 0.40, "suit": 0.85, "stockings": 0.45, "belt": 0.20}             # how long it lies there, for a height of 1
OVER = {"closed": ("hat", "glasses"), "shirt": ("jacket", "closed", "hat", "glasses"), "dress": ("jacket", "closed", "hat", "glasses"), "pants": ("shoes", "belt"), "skirt": ("belt",), "socks": ("shoes",), "stockings": ("shoes", "socks"), "suit": ("jacket", "closed", "shoes", "belt")}      # what has to come off before
_KINDS = {"glasses": r"glasses|sunglasses|shades|goggles|spectacles", "jacket": r"jacket|coat|blazer|cardigan|parka|puffer|anorak",
          "hat": r"hat|cap|beanie|fedora|beret|helmet|headphones", "dress": r"dress(?! (?:shirt|shoe|pant|jacket))|gown|tunic|nightdress|bath ?robe|robe|kimono", "skirt": r"skirt|kilt",
          "pants": r"pants|jeans|trousers|shorts|leggings|slacks|joggers",
          "shirt": r"shirt|t-?shirt|tee|tank top|top(?= off)|(?<=her )top|(?<=his )top|(?<=their )top|blouse|sweater|sweatshirt|hoodie|sleepshirt|pullover|jumper|turtleneck",
          "shoes": r"shoes?|sneakers?|boots?|sandals?|heels|pumps|loafers|slippers|trainers", "socks": r"socks?", "gloves": r"gloves?|mittens", "suit": r"jumpsuit|bodysuit|catsuit|onesie|romper|overalls?|dungarees|suit(?! ?(?:jacket|case))", "stockings": r"stockings?|tights|leg ?warmers?|thigh ?highs|garters?",
          "cuffs": r"cuffs?|bracelets?|bangles?|bracers?|arm ?bands?|arm ?warmers?|wrist ?bands?|bandage|watch", "belt": r"belt|sash",
          "necklace": r"necklace|choker|collar|scarf|pendant|bandana", "clothes": r"clothes|clothing|outfit"}
_SAID = re.compile(r"[^a-z0-9]+")
_ONLY = r"genesis|mesh|base|female|male|for|the|and|dforce|g3f?m?|g8f?m?|g81f?m?|g9f?m?"       # says nothing about which piece it is
_SHOULDERS = r"\boff (?:of )?(?:\w+ )?shoulders?\b"
_WORN = "(?:" + "|".join(_KINDS.values()) + ")"
DOOR_TIME, THROUGH_TIME = 2.6, 1.6         # seconds at the door; it walks on while the leaf still swings a little
_STYLE = """
#nearby { background: rgba(24, 27, 33, 225); border: 1px solid #3a4150; border-radius: 10px; }
#nearby QLabel { color: #98a2b3; background: transparent; }
#nearby QPushButton { color: #ffffff; background: #2f3542; border: none; border-radius: 6px; padding: 6px 10px; }
#nearby QPushButton:hover { background: #e8772e; }
#nearby QPushButton:focus { border: 1px solid #e8772e; }
"""


class NearbyBar(QFrame):
    """What the character can do with what is near it. Only offered: nothing happens until one is pressed."""
    chosen = Signal(object)

    def __init__(self, view):
        super().__init__(view)
        self.view, self.offers = view, []
        self.setObjectName("nearby")
        self.setStyleSheet(_STYLE)
        self.setCursor(Qt.ArrowCursor)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(10, 6, 8, 6)
        self.row.setSpacing(6)
        self.row.addWidget(QLabel("Nearby"))
        self.hide()
        view.installEventFilter(self)

    def offer(self, offers):
        """`offers`: [(what the button says, its tip, what to do)]."""
        if [one[0] for one in offers] != [one[0] for one in self.offers]:
            while self.row.count() > 1:
                old = self.row.takeAt(1).widget()
                old.hide()
                old.deleteLater()
            for number, (label, tip, _) in enumerate(offers):
                button = QPushButton(label)
                button.setToolTip(tip)
                button.clicked.connect(lambda _=False, number=number: self.chosen.emit(self.offers[number][2]))
                self.row.addWidget(button)
        self.offers = offers
        self.setVisible(bool(offers))
        if offers:
            self.place()

    def place(self):
        self.adjustSize()
        self.move(max(8, (self.view.width() - self.width()) // 2), max(8, self.view.height() - self.height() - 14))
        self.raise_()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize and self.isVisible():
            self.place()
        return super().eventFilter(watched, event)


def on_stairs(cue):
    return cue.kind == "go" and "stairs" in cue.name


class SceneUse:
    """What AnimationPage does with doors, stairs, chairs and tables."""
    _stairs_time = 0.0                      # seconds for the stairs of the last cue that goes there

    def _person(self):
        hips = self.viewport.handles.get("pelvis")      # shown as x, up, -y
        return (float(hips[0]), -float(hips[2])) if hips is not None else None

    def _everybody(self):
        return (self.take, *self.take.others)

    def _free_hands(self):
        taken = {side for hold in self.take.holds.values() for side in (hold["hand"], hold.get("other", {}).get("hand")) if side}
        taken |= {one["hand"] for one in self._wearing().values() if one["state"] == "hand"}
        return tuple(side for side in "rl" if side not in taken)

    def _doors(self, far=None):
        """[(how far, the door, its angle now)], the nearest first."""
        person = self._person()
        if person is None:
            return []
        return [(away, door, places.door_angle(self._everybody(), door, self._cue_time()))
                for away, door in places.doors(self.metadata.get("things", ()), self.take.things, person, self.viewport.character_height, far)]

    def _door_cue(self, what, door=None):
        """(cue, what to say) for `what`: "open", "close" or "through"; of this door, or of the nearest that fits. The cue is
        None when it can't be done."""
        person, height = self._person(), self.viewport.character_height
        near = self._doors()
        if door is not None:
            near = [one for one in near if (one[1]["thing"], one[1]["part"]) == door]
        if not near:
            return None, "There is no door in the scene that AssetLoom can open."
        open_ = lambda angle: abs(angle) >= math.radians(20)     # noqa: E731
        fit = near if what == "through" else [one for one in near if open_(one[2]) == (what == "close")]
        if not fit:
            return None, "No door is open at this moment." if what == "close" else "The door is open already."
        _, door, angle = fit[0]
        if what == "through" and door["wide"] < 0.35 * height:
            return None, f"{door['thing']} is too narrow to walk through."
        if what == "through" and open_(angle):
            via, place = places.walk_through(door, person, height)
            return motion.Cue("go", self._cue_time(), 0.001, f"Goes through · {door['thing']}", live={"place": place, "via": via}), (
                f"It goes through {door['thing']}.")
        use = places.use_door(door, angle, person, height, self._free_hands(), through=what == "through")
        if use is None:
            return None, ("Both hands hold something. Let go of it first." if not self._free_hands() else
                          f"There is no place to stand where a hand gets to the handle of {door['thing']}.")
        name = {"open": "Opens", "close": "Closes", "through": "Opens and goes through"}[what]
        return motion.Cue("gesture", self._cue_time(), THROUGH_TIME if what == "through" else DOOR_TIME, f"{name} · {door['thing']}", live={"gesture": "door", **use}), {
            "open": f"It walks to {door['thing']}, takes the handle and opens it. It stays open until somebody closes it.",
            "close": f"It takes the handle of {door['thing']} and closes it.",
            "through": f"It opens {door['thing']} and walks through."}[what]

    def _stairs_cue(self, way=None, thing=None):
        """(cue, what to say): it walks up or down the nearest stairs. `way`: "up", "down", or None for the other end."""
        person, stands = self._person() or (0.0, 0.0), self._here.get("stands", 0.0)
        every = [one for one in places.stairs(self.metadata.get("things", ()), self.take.things) if thing in (None, one["thing"])]
        if not every:
            return None, "There are no stairs in the scene that AssetLoom can find."
        above = lambda one: stands > (one["low"][2] + one["high"][2]) / 2    # noqa: E731
        fit = [one for one in every if way is None or above(one) == (way == "down")]
        if not fit:
            return None, "It is at the top of the stairs already." if way == "up" else "It is at the bottom of the stairs already."
        one = min(fit, key=lambda one: math.dist(one["high" if above(one) else "low"][:2], person))
        down = above(one)
        begin, end = (one["high"], one["low"]) if down else (one["low"], one["high"])
        self._stairs_time = 0.7 * one["steps"]
        name = one["thing"]
        via = {} if math.dist(begin[:2], person) < 0.25 * self.viewport.character_height else {"via": [begin]}
        return motion.Cue("go", self._cue_time(), 0.001, f"Goes {'down' if down else 'up'} the stairs · {name}", live={"place": end, **via}), (
            f"It goes {'down' if down else 'up'} the stairs, one step at a time.")

    def _seat_cue(self, seat, table=None):
        """The cue to walk to a seat and sit down on it."""
        height, person = self.viewport.character_height, self._person()
        front, ahead = seat["front"], (math.cos(seat["front"]), math.sin(seat["front"]))
        far = 0.15 * seat["deep"] + 0.23 * height       # the hips go that far back to sit
        spot = [seat["at"][0] + far * ahead[0], seat["at"][1] + far * ahead[1], seat["floor"]]
        via = {}
        if person is not None:
            before = (person[0] - spot[0]) * ahead[0] + (person[1] - spot[1]) * ahead[1]
            side = (person[0] - spot[0]) * -ahead[1] + (person[1] - spot[1]) * ahead[0]
            # it comes from behind, or the table is between them: around the chair, not through it
            if before < 0.2 * height or table is not None:
                out = (0.2 if table is None else 0.02) * height        # close by: a table can stand in front of a chair
                wide = math.copysign(0.5 * max(seat["size"]) + 0.3 * height, side or 1.0)
                via = {"via": [spot[0] + out * ahead[0] - wide * ahead[1], spot[1] + out * ahead[1] + wide * ahead[0], spot[2]]}
        seconds = animation_words.SECONDS["sit"]
        return motion.Cue("gesture", self._cue_time(), seconds, f"Sit · {seat['name']}",
                          live={"gesture": "sit", "seat": spot, "face": front, **via})

    def _table_cue(self, name=None):
        """(cue, what to say): it sits down at a table, on the nearest chair that nobody else has."""
        person, things = self._person() or (0.0, 0.0), self.metadata.get("things", ())
        seat, why = places.free_chair(things, self.take.things, self._everybody(), self.take.rig, person, name)
        if seat is None:
            return None, why
        table = min((one for one in places.tables(things, self.take.things) if places.at_table(seat, one) is not None),
                    key=lambda one: places.at_table(seat, one))
        said = f"It sits down at {self._the(table['name'])} on a chair that is free."
        back = places.pull_out(seat, table, self.viewport.character_height)
        if back > 0.01:                         # it stands close at the table: no legs fit in between
            self._move_part(seat, back)
            seat = {**seat, "at": (seat["at"][0] - back * math.cos(seat["front"]), seat["at"][1] - back * math.sin(seat["front"]))}
            said += f" The chair is moved back {back * 100:.0f} cm, to make room."
        return self._seat_cue(seat, table), said

    @staticmethod
    def _the(name):
        return f"the {name}" if name.islower() else name

    # ------------------------------------------------------------ hats, glasses and clothes
    def _wears(self):
        """The hats, glasses and clothes that the chosen character has."""
        return [one for one in self.metadata.get("wears", ()) if self.take is not None and one["rig"] == self.take.rig]

    def _wearing(self):
        """name -> where it is now: {"state": "worn", "hand" or "lies"}. Nothing for one that was not touched."""
        return self._here.get("wears", {})

    def _wear_cue(self, do, piece=None, where=None):
        """(cue, what to say). `do`: "off", "on" or "down". `piece`: its name, its kind, or None for the one that it had last.
        `where`: "table", "floor", or None for the table when one is near. For "off": "down" or "over", how a dress comes off."""
        every, refused = [one for one in self._wears() if "no" not in one], [one for one in self._wears() if "no" in one]
        mine, now = [one for one in every if piece in (None, one["name"], one["kind"])], self._wearing()
        state = lambda one: now.get(one["name"], {}).get("state", "worn")    # noqa: E731
        if piece == "clothes" or piece is None and do == "off":         # nothing comes off that was not named
            named = ", ".join(one["label"] for one in every)
            return None, f"Say which piece: {named}." if every else f"{self.take.rig} wears nothing that AssetLoom can take off."
        if not mine and any(piece in (None, one["name"], one["kind"]) for one in refused):
            one = next(one for one in refused if piece in (None, one["name"], one["kind"]))
            return None, f"{one['label']} {one['no']}, so it can't come off here."
        if not mine:
            return None, f"{self.take.rig} wears no {piece if piece in _KINDS else 'hat, glasses or clothes'} that AssetLoom can take off."
        fit = [one for one in mine if state(one) in {"off": ("worn",), "on": ("hand", "lies"), "down": ("hand",)}[do]]
        fit.sort(key=lambda one: state(one) != "hand")
        if not fit:
            label = mine[0]["label"]
            return None, {"off": f"{label} is off already.", "on": f"{label} is on already.",
                          "down": f"{label} is not in the hand. Take it off first." if state(mine[0]) == "worn" else f"{label} lies there already."}[do]
        one = fit[0]
        name, label, at = one["name"], one["label"], self._cue_time()
        way = self._way_off(one, at) if do != "off" else one.get("way", "over") if where != "over" or one.get("way") in ("zip", "backzip", "open") else "over"
        long = CLOTH_LONG.get(f"{one['kind']}-{way}", CLOTH_LONG.get(one["kind"]))
        jacket, drops = long is not None, {"way": way} if way != "over" else {}
        times = {"off": long + 0.4, "on": long + 0.5, "down": 2.4, "back": long + 2.5} if jacket else WEAR_TIME
        over = next((other["label"] for other in every if other["kind"] in OVER.get(one["kind"], ()) and not (way in ("zip", "backzip", "open", "unzip", "zipup") and other["kind"] in ("hat", "glasses")) and state(other) == "worn"), None)
        if over and do != "down":
            return None, f"{over} is in the way. Take that off first."
        if jacket and do != "down" and len(self._free_hands()) + (state(one) == "hand") < 2:
            return None, "It needs both hands for that, and one holds something."
        if do == "off":
            free = self._free_hands()
            if not free:
                return None, "Both hands hold something. Let go of it first."
            return motion.Cue("gesture", at, times["off"], f"Takes off · {label}", live={
                "gesture": "wear", "wear": {"piece": name, "do": "off", "hand": free[0], **drops}}), (
                f"It opens the zipper of {label}, slips out of it and keeps it in its hand." if way == "zip" else
                f"It opens the zipper in the back of {label}, slips out of it and keeps it in its hand." if way == "backzip" else
                f"It opens the zipper of {label}, lets it drop to the ground, steps out and picks it up." if way == "unzip" else
                f"It unties {label} at the neck, lets it drop to the ground, steps out and picks it up." if way == "untie" else
                f"{label} drops to the ground. It steps out and picks it up." if way == "down" else f"It takes off {label} and keeps it in its hand."
                if where != "down" or way == "open" or one["kind"] not in ("dress", "shirt") else f"{label} can't drop from the shoulders, so it goes over the head.")
        if do == "on" and state(one) == "hand":
            return motion.Cue("gesture", at, times["on"], f"Puts on · {label}", live={"gesture": "wear", "wear": {"piece": name, "do": "on", **drops}}), f"It puts {label} on again."
        if do == "on":                          # it goes back to where it was laid
            last = max((cue for cue in self.take.cues if cue.enabled and cue.live.get("wear", {}).get("piece") == name and cue.live["wear"]["do"] == "down"
                        and cue.start <= at + 1e-6), key=lambda cue: cue.start, default=None)
            free = self._free_hands()
            if last is None or not free:
                return None, "Both hands hold something. Let go of it first." if last else f"{label} is not there any more."
            return motion.Cue("gesture", at, times["back"], f"Takes back · {label}", live={
                **last.live, "wear": {**last.live["wear"], "do": "back", "hand": free[0], **drops}}), f"It goes back to {label}, takes it and puts it on."
        person, height = self._person() or (0.0, 0.0), self.viewport.character_height
        things, moved = self.metadata.get("things", ()), self.take.things
        found = [spot for table in (places.tables(things, moved) if where != "floor" else ())
                 if where == "table" or math.dist(table["at"], person) < 1.5 * height + max(table["wide"])
                 if (spot := places.lay_on(table, places.seats(things, moved), person, height, 0.27 if jacket else None, CLOTH_ROOM.get(one["kind"], 0.0) * height)) is not None]
        if found:
            place, stand, face = min(found, key=lambda spot: math.dist(spot[1][:2], person))
            said = f"It lays {label} on the table."
        elif where == "table":
            return None, "There is no table in the scene with room for it."
        else:
            face, low = self._here.get("facing", 0.0), self._here.get("stands", 0.0)
            stand, far = [*person, low], (0.34 if jacket else 0.27) * height
            there = [other["at"] for key, other in now.items() if key != name and other.get("state") == "lies"]
            spot = lambda turn, far: (person[0] + far * math.cos(face + turn), person[1] + far * math.sin(face + turn))     # noqa: E731
            free = lambda turn: min((math.dist(spot(turn, along), at[:2]) for at in there for along in (far, far + 0.2 * height)), default=9.0)    # noqa: E731
            face += next((turn for turn in (0.0, 0.9, -0.9, 1.7, -1.7, 2.5, -2.5) if free(turn) > 0.26 * height), 0.0)     # not on what lies there
            place = [*spot(0.0, far), low]
            said = f"It lays {label} on the floor."
        return motion.Cue("gesture", at, times["down"], f"Lays down · {label}", live={
            "gesture": "wear", "wear": {"piece": name, "do": "down", "place": place}, "seat": stand, "face": face}), said

    def _way_off(self, one, at):
        """How this piece goes on again: what was let down to the ground is stepped into and pulled up."""
        last = max((cue for cue in self.take.cues if cue.enabled and cue.live.get("wear", {}).get("piece") == one["name"] and cue.live["wear"]["do"] == "off"
                    and cue.start <= at + 1e-6), key=lambda cue: cue.start, default=None)
        if one.get("way") in ("zip", "backzip", "open"):
            return one["way"]
        return {"down": "up", "untie": "tie", "unzip": "zipup"}.get(last.live["wear"].get("way"), "over") if last is not None else "over"

    def _move_part(self, seat, back):
        """A chair is moved away from where it looks to: the thing itself, or the part of a thing that it is."""
        own = self.take.things.setdefault(seat["thing"], {})
        way = (-back * math.cos(seat["front"]), -back * math.sin(seat["front"]))
        if seat["part"] is None:
            at = own.get("to") or next(one for one in self.metadata["things"] if one["name"] == seat["thing"])["at"]
            own["to"] = [at[0] + way[0], at[1] + way[1]]
        else:
            turn = -next(one for one in self.metadata["things"] if one["name"] == seat["thing"])["turn"] - own.get("turn", 0.0)
            way = (way[0] * math.cos(turn) - way[1] * math.sin(turn), way[0] * math.sin(turn) + way[1] * math.cos(turn))
            old = own.setdefault("parts", {}).get(seat["name"], (0.0, 0.0))
            own["parts"][seat["name"]] = [old[0] + way[0], old[1] + way[1]]
        self.dirty = self._take_news = True

    def _told_to(self, cue, said):
        """Adds a cue of this kind, with the time it needs and the ground it walks on."""
        if cue is None:
            self._status(said)
            return False
        if not any(one.kind == "ground" for one in self.take.cues):
            self._use_ground()
        self.dirty = self._take_news = True
        goal = cue.live.get("seat") or cue.live.get("place")
        if goal is not None:
            self._walk_there(goal)
        self._room_for(cue.duration + 8.0 + (self._stairs_time if on_stairs(cue) else 0.0))
        self.cue_editor.add(cue)
        self._status(said)
        if not self.playing:
            self.toggle_play()
        return True

    def _use_scene(self, what):
        """One of the offers, or a direction in words: ("door", "open", which) or ("table", name)."""
        if self.take is None or not self._selected or self._job:
            return
        self._told_to(*self._scene_cue(what))

    def _scene_cue(self, what):
        if what[0] in ("kick", "walk to", "run up"):
            return self._ball_cue(what)
        if what[0] == "door":
            return self._door_cue(what[1], what[2] if len(what) > 2 else None)
        if what[0] == "wear":
            return self._wear_cue(*what[1:])
        if what[0] == "stairs":
            return self._stairs_cue(*what[1:])
        if what[0] == "table":
            return self._table_cue(what[1] if len(what) > 1 else None)
        seat = next((one for one in places.seats(self.metadata.get("things", ()), self.take.things) if (one["thing"], one["part"]) == what[1]), None)
        if seat is None:
            return None, "It is not in the scene any more."
        return self._seat_cue(seat), f"It walks to {self._the(seat['name'])} and sits down. Make the cue longer to keep it sitting."

    # ------------------------------------------------------------ the bar
    def _offer_nearby(self):
        """After every frame: what is near the character now."""
        self.nearby.offer(self._offers())

    def _offers(self):
        person, height = self._person(), self.viewport.character_height
        if self.take is None or not self._selected or person is None or not height or self._job or self.metadata.get("missing") or (
                self.viewport.caption or self.original.isChecked() or self._script is not None or not self.metadata.get("things")):
            return []
        now = self._cue_time()                  # it is doing something like that already
        if any(cue.enabled and cue.kind == "gesture" and "seat" in cue.live and cue.start <= now + 1e-6
               and now < (self._over.get(cue.id) or cue.start + cue.duration) for cue in self.take.cues):
            return []
        offers = []
        for away, door, angle in self._doors(1.1)[:1]:
            which, opened = (door["thing"], door["part"]), abs(angle) >= math.radians(20)
            if places.use_door(door, angle, person, height, self._free_hands()) is not None:
                offers.append(("Close the door" if opened else "Open the door", f"{door['thing']}: it takes the handle.",
                               ("door", "close" if opened else "open", which)))
            if door["wide"] >= 0.35 * height and (opened or offers):
                offers.append(("Walk through", f"Through {door['thing']}" + ("" if opened else ", which it opens first"), ("door", "through", which)))
        things, moved = self.metadata["things"], self.take.things
        stands = self._here.get("stands", 0.0)
        steps = [(math.dist(one[end][:2], person), one, end) for one in places.stairs(things, moved) for end in ("low", "high")
                 if abs(one[end][2] - stands) < 0.15 * height]
        if steps and (nearest := min(steps, key=lambda one: one[0]))[0] < 1.1 * height:
            _, one, end = nearest
            offers.append(("Go up the stairs" if end == "low" else "Go down the stairs", f"{one['thing']}: {one['steps']} steps, one at a time",
                           ("stairs", "up" if end == "low" else "down", one["thing"])))
        near = [one for one in places.tables(things, moved) if math.dist(one["at"], person) < 0.8 * height + max(one["wide"])]
        if near:
            table = min(near, key=lambda one: math.dist(one["at"], person))
            if places.free_chair(things, moved, self._everybody(), self.take.rig, person, table["name"])[0] is not None:
                offers.append(("Sit at the table", f"{self._the(table['name'])}: on a chair that is free", ("table", table["name"])))
        seats = [one for one in places.seats(things, moved) if math.dist(one["at"], person) < 0.9 * height + 0.5 * max(one["size"])
                 and not places.taken([take for take in self.take.others], one)]
        if seats:
            seat = min(seats, key=lambda one: math.dist(one["at"], person))
            label = seat["name"] if len(seat["name"]) <= 24 else "the seat"
            offers.append((f"Sit on {self._the(label)}", "It turns its back to it and sits down.", ("seat", (seat["thing"], seat["part"]))))
        return offers[:4]

    # ------------------------------------------------------------ in words
    def _is_on(self, piece):
        """Whether a piece of this kind is worn. What is in the hand can be dropped too, which is no undressing."""
        return any("no" not in one and piece in (one["kind"], one["name"]) and self._wearing().get(one["name"], {}).get("state", "worn") == "worn" for one in self._wears())

    def _by_its_name(self, text):
        """The piece that a text names as the library does ("Upscale", "the Rider Outfit Boots"), the one with most of its words."""
        said, found = f" {_SAID.sub(' ', text.casefold()).strip()} ", []
        for one in self._wears():
            own = [word for word in _SAID.sub(" ", one["label"].casefold()).split() if not re.fullmatch(rf"{_ONLY}|\d+", word)]
            if own and len("".join(own)) > 3 and not re.fullmatch(_WORN, " ".join(own)) and f" {' '.join(own)} " in said:
                found.append((len(own), one["name"]))
        return max(found)[1] if found else None

    def _one_called(self, word):
        """The name of a piece that is called so, when it is made like something else: stockings that go up to the waist."""
        kind = next((kind for kind, known in _KINDS.items() if re.fullmatch(known, word, re.I)), None)
        every = [one for one in self._wears() if kind != "clothes" and re.search(rf"\b{re.escape(word)}", one["label"], re.I)]
        return every[0]["name"] if len(every) == 1 and not any(one["kind"] == kind for one in self._wears()) else None

    def _wear_words(self, text, about):
        """What a part of a sentence says to do with something that is worn, or None. `about`: the whole sentence, which says what
        "it" is."""
        if not self._wears():
            return None
        named, own = re.search(rf"\b{_WORN}\b", text, re.I), self._by_its_name(text)
        if not named and not own and not (re.search(r"\b(?:it|them)\b", text, re.I) and (
                re.search(rf"\b{_WORN}\b", about, re.I) or self._by_its_name(about) or any(one["state"] != "worn" for one in self._wearing().values()))):
            return None
        if not named and not own:               # "it" is what was named last before this part
            before = about[:max(0, about.lower().find(text.lower().strip()))]
            named, own = next(reversed(list(re.finditer(rf"\b{_WORN}\b", before, re.I))), None), self._by_its_name(before)
        piece = own or None if own or not named else self._one_called(named[0]) or next(kind for kind, known in _KINDS.items() if re.compile(rf"(?:{known})\b", re.I).match(named.string, named.start()))
        if re.search(r"\b(?:takes?|taking|pulls?|lifts?|slips?|strips?) (?:[\w-]+ ){0,4}?off\b|\bremov(?:es?|ing)\b", text, re.I):
            over = re.search(r"\bover (?:\w+ )?head\b", text, re.I)
            return ("wear", "off", piece, "over") if over else ("wear", "off", piece, "down") if re.search(rf"{_SHOULDERS}|\bdrops?\b", text, re.I) else ("wear", "off", piece)
        if re.search(rf"\b(?:lets?|letting)\b.*\b(?:drop|fall|slide|slip)\b|\b(?:slips?|slides?|drops?|falls?|pulls?|pushes)\b.*{_SHOULDERS}"
                     r"|\b(?:drops?|falls?|slips?|slides?)\b.*\b(?:to|on|onto) (?:the |her |his |their )?(?:floor|ground|feet)\b", text, re.I) and self._is_on(piece):
            return ("wear", "off", piece, "down")
        where = re.search(r"\bon (?:\w+ ){0,2}?(?:(table|desk|counter)|(floor|ground))\b", text, re.I)
        put = re.search(r"\b(?:puts?|putting|lays?|places?|sets?)\b", text, re.I)
        if put and (where or re.search(r"\bdown\b", text, re.I)):
            return ("wear", "down", piece, None if not where else "table" if where[1] else "floor")
        if put and re.search(r"\bon\b", text, re.I) or re.search(r"\b(?:takes?|gets?|picks?) (?:[\w-]+ ){1,4}?(?:back|up)\b|\bpicks? up\b", text, re.I):
            return ("wear", "on", piece)
        return None

    @staticmethod
    def _opened_first(text):
        """"Unzips her jacket and takes it off" is one thing that it does: what comes off is opened first by itself."""
        opens = (rf"\b(?:unzips|unties|unbuttons|undoes|opens)((?: (?!it\b)[\w-]+){{0,3}}? {_WORN})(?: (?:at|behind|in|around) [\w ]*?(?:neck|front|back))?"
                 r"(?:,? and then|,? then|,? and|,) ")
        text = re.sub(opens + r"lets (?:it|them) (?:drop|fall|slide|slip)(?: down)?(?: (?:to|on|onto) (?:the |her |his |their )?(?:floor|ground|feet))?\b", r"takes off\1", text, flags=re.I)
        return re.sub(opens + r"(takes|slips|pulls) (?:it|them) off\b", r"\2 off\1", text, flags=re.I)

    def _scene_reader(self, about):
        """What `animation_words.read` asks about every part of this sentence, or None when there is nothing to use."""
        if not self.metadata.get("things") and not self._wears():
            return None
        return lambda text: self._wear_words(text, about) or (self._scene_words(text) if self.metadata.get("things") else None)

    @staticmethod
    def _scene_words(text):
        """What a part of a sentence says to do with the scene, or None."""
        if re.search(r"\bdoors?\b|\bdoorway\b", text, re.I):
            if re.search(r"\b(?:clos\w+|shuts?)\b", text, re.I):
                return ("door", "close")
            if re.search(r"\bthrough\b|\b(?:goes|walks?|steps?|comes?) (?:in|out)\b", text, re.I):
                return ("door", "through")
            if re.search(r"\bopen\w*\b", text, re.I):
                return ("door", "open")
        if re.fullmatch(r"\W*(?:(?:he|she|it|they) )?(?:walks?|goes|steps?|passes|comes?) (?:back )?through(?: it)?\W*", text, re.I):
            return ("door", "through")
        if re.fullmatch(r"\W*(?:(?:he|she|it|they) )?(?:closes|shuts) it(?: again| behind \w+)?\W*", text, re.I):
            return ("door", "close")
        if re.search(r"\b(?:stairs|staircase|stairway|steps)\b|\b(?:up|down)stairs\b", text, re.I) and re.search(
                r"\b(?:climb\w*|walk\w*|go|goes|going|run\w*|com(?:es?|ing)|tak(?:es?|ing)|descend\w*|ascend\w*|head\w*|steps? (?:up|down))\b", text, re.I):
            down = re.search(r"\bdown(?:stairs)?\b|\bdescend", text, re.I)
            return ("stairs", "down" if down else "up" if re.search(r"\bup(?:stairs)?\b|\bclimb|\bascend", text, re.I) else None)
        if re.search(r"\b(?:sits?|sitting|sat|takes? a seat)\b.*\b(?:at|by)\b.*\b(?:table|desk)\b", text, re.I):
            return ("table",)
        return None
