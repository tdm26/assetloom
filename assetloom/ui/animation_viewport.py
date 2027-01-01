"""AssetLoom's existing 3D renderer with streamed geometry and body handles."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..animation_take import ACTOR_PREFIX, BONE_PREFIX, PIN_PREFIX, PLACE_PREFIX, ROCK_PREFIX, ROLE_LABELS, THING_PREFIX, role_label
from PIL import Image

from .viewer import GL, GLView, Part, _image_to_tex

PICTURE_SIZE = 1024         # the longest side of a texture in the picture
PICTURES_MOST = 96


_ON_GROUND = (ROCK_PREFIX, PLACE_PREFIX)     # handles of things that lie on the ground
_GRAZE = 0.2                                        # a look at the ground counts as at least this steep, see _carried
_POINTING = ("go", "look", "place")                  # a click on the ground says where
_LINKS = (("pelvis", "spine_low"), ("spine_low", "chest"), ("chest", "head")) + tuple(
    (f"{start}_{side}" if start not in ("pelvis", "chest") else start, f"{end}_{side}")
    for side in ("l", "r") for start, end in (("chest", "upper_arm"), ("upper_arm", "forearm"),
                                               ("forearm", "hand"), ("pelvis", "thigh"),
                                               ("thigh", "shin"), ("shin", "foot")))


class HandleOverlay(QWidget):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def paintEvent(self, _event):
        view = self.view
        points = view.projected()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if view.caption:
            painter.setPen(QColor("#fff0e2"))
            painter.drawText(QPointF(14, 14 + painter.fontMetrics().ascent()), view.caption)
        if not points or not view.show_handles:
            return
        painter.setPen(QPen(QColor(37, 33, 29, 190), 3.5))
        for start, end in _LINKS:
            if start in points and end in points:
                painter.drawLine(points[start], points[end])
        if view.mode == "push" and view.drag_role in ROLE_LABELS and view.drag_role in points:
            self._arrow(painter, points[view.drag_role], QPointF(view.last))
        for role, point in points.items():
            if role.startswith(PIN_PREFIX):
                hand = points.get(view.pins[role])
                painter.setPen(QPen(QColor("#65d9cc"), 2.0))
                painter.setBrush(Qt.NoBrush)
                if hand is not None:
                    painter.drawLine(hand, point)
                painter.drawEllipse(point, 10.0, 10.0)
                continue
            if role.startswith(THING_PREFIX):       # a thing of the library: taken by its ring, with its name
                taken = role in (view.highlight, view.thing)
                painter.setPen(QPen(QColor("#fcaa60" if taken else "#65d9cc"), 2.0))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(point, 15.0, 7.5)
                self._label(painter, point + QPointF(-painter.fontMetrics().horizontalAdvance(role_label(role)) / 2, 22),
                            role_label(role), QColor("#fcaa60" if taken else "#fff0e2"))
                continue
            if role.startswith(PLACE_PREFIX):
                painter.setPen(QPen(QColor("#fcaa60"), 2.0))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(point, 13.0, 6.5)
            active = role in (view.highlight, view.drag_role)
            if role.startswith(ACTOR_PREFIX):
                self._label(painter, point + QPointF(-painter.fontMetrics().horizontalAdvance(role_label(role)) / 2, -26),
                            role_label(role), QColor("#fcaa60" if active else "#fff0e2"))
                continue
            available = view.can_drag(role)
            painter.setPen(QPen(QColor("#181515"), 1.5))
            painter.setBrush(QColor("#fcaa60" if active else "#f2d3b4" if available else "#827d77"))
            radius = 7.0 if active else 4.5
            painter.drawEllipse(point, radius, radius)
            if active:
                self._label(painter, point + QPointF(11, -8), role_label(role), QColor("#fff0e2"))

    @staticmethod
    def _label(painter, origin, text, color):
        rect = painter.fontMetrics().boundingRect(text).adjusted(-5, -2, 5, 2)
        rect.translate(origin.toPoint())
        painter.fillRect(rect, QColor(28, 25, 23, 225))
        painter.setPen(color)
        painter.drawText(origin, text)

    @staticmethod
    def _arrow(painter, start, end):
        way = end - start
        length = math.hypot(way.x(), way.y())
        if length < 6.0:
            return
        painter.setPen(QPen(QColor("#fcaa60"), 4.0, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(start, end)
        for angle in (2.6, -2.6):
            c, s = math.cos(angle) * 13.0 / length, math.sin(angle) * 13.0 / length
            painter.drawLine(end, end + QPointF(way.x() * c - way.y() * s, way.x() * s + way.y() * c))


ANIMATION_MIME = "application/x-assetloom-animation"         # the id of an animation of the library, dragged in


class AnimationViewport(GLView):
    gesture_started = Signal(str, str)
    gesture_moved = Signal(tuple)
    gesture_ended = Signal()
    toggle_play = Signal()
    pointed = Signal(tuple)                     # a place on the ground was clicked
    thing_moved = Signal(str, tuple)            # a thing of the scene was dragged to this spot on the ground
    carried = Signal(tuple)                     # the whole character was dragged this far over the ground
    carry_ended = Signal()                      # and was let go
    actor_chosen = Signal(str)                  # the name over another character was clicked
    animation_dropped = Signal(str, str)        # the id of an animation of the library; on whom, see dropped_on

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.overlay = HandleOverlay(self)
        self.handles = {}
        self.pins = {}
        self.show_handles = True
        self.follow = True
        self.textured = True                    # things are shown with their textures
        self.skins = False                      # and the characters, their hair and clothes too
        self._pictures = {}                     # (file, file of the gaps) -> (texture, whether it has gaps) or None
        self.cutaway = False                    # walls, roofs and trees between the view and the character are left out
        self.editable = False
        self.reach_roles = set()
        self.character_height = 1.0
        self.mode = "reach"
        self.caption = ""                       # what the character is doing, over the picture
        self.focused_control = ""
        self.highlight = ""
        self.drag_role = ""
        self.drag_total = np.zeros(3)
        self.floor = None                       # height of the ground, once Blender has worked it out
        self._level = 0.0                       # how high the character has climbed
        self._tile = None
        self._pressed = None
        self._carry = None                      # where the mouse holds the whole character
        self._shift = np.zeros(3, np.float32)   # so far the directed character is shown from where Blender put it
        self._carry_level = 0.0
        self.thing = ""                         # the handle of the thing that is dragged
        self.keep_view = False                  # another character of the same scene is in front: look on from here
        self.turning = False                    # Shift was held for the last click on the ground
        self.meshes = {}
        self._changed = set()
        self._retired = []

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay.setGeometry(self.rect())

    def update(self):
        super().update()
        if hasattr(self, "overlay"):
            self.overlay.update()

    def clear_scene(self):
        self.cancel_drag()
        self.handles.clear()
        self.pins.clear()
        self.floor, self._level = None, 0.0
        self.highlight = ""
        self._retired.extend(self.parts)
        self.meshes.clear()
        self._changed.clear()
        self.set_content([], frame=False)

    def initializeGL(self):
        self._pictures.clear()
        for part in self.meshes.values():
            part.vao = None
            part.tex = None
            part.pending = bool(getattr(part, "groups", None))
        self._retired.clear()
        super().initializeGL()

    def receive(self, frame, data):
        changed_topology = False
        offset = 0
        for ident in frame.get("removed", ()):
            if ident in self.meshes:
                self._retired.append(self.meshes.pop(ident))
                self._changed.discard(ident)
                changed_topology = True
        for block in frame["parts"]:
            ident, count = block["id"], block["count"]
            topology = block["topology"]
            position = np.frombuffer(data, dtype="<f4", count=count * 3, offset=offset).reshape(-1, 3)
            normal = np.frombuffer(data, dtype="<f4", count=count * 3, offset=offset + count * 12).reshape(-1, 3)
            offset += count * 24
            if topology is not None:
                count_indices = topology["index_count"]
                indices = np.frombuffer(data, dtype="<u4", count=count_indices, offset=offset)
                offset += count_indices * 4
                places = None
                if topology.get("uv"):          # it is shown with its texture
                    places = np.frombuffer(data, dtype="<f4", count=count * 2, offset=offset).reshape(-1, 2)
                    offset += count * 8
                old = self.meshes.get(ident)
                if old is not None:
                    self._retired.append(old)
                part = Part(position, normal, places, [], color=topology["color"])
                part.groups = [(int(one["start"]), int(one["count"]), (one["picture"], one.get("gaps") or ""), tuple(one.get("tint") or (1.0, 1.0, 1.0)))
                               for one in topology.get("groups", ())] if places is not None else []
                part.strands = topology.get("strands", False)
                part.eyes = topology.get("eyes", False)
                part.skin = topology.get("skin", False)
                part.pending = bool(part.groups)
                part.idx, part.count = indices, len(indices)
                part.character = topology["character"]
                part.owner = topology.get("rig", "")
                self.meshes[ident] = part
                changed_topology = True
            else:
                part = self.meshes[ident]
                part.pos, part.nor = position, normal
                self._changed.add(ident)
        if offset != len(data):
            raise ValueError("Blender returned an unexpected preview buffer size.")
        previous = self.handles.get("pelvis")
        held = self._carry is not None or bool(np.any(self._shift))     # the mouse moves it: the view stays where it is
        self._shift = np.zeros(3, np.float32)
        first = not self.handles
        self.handles = {role: np.array(point, dtype=np.float32) for role, point in frame["handles"].items()
                        if role in ROLE_LABELS or role == self.focused_control
                        or role.startswith((*_ON_GROUND, ACTOR_PREFIX, THING_PREFIX))}
        current = self.handles.get("pelvis")
        if current is not None and previous is not None and self.follow and not held:
            delta = current - previous
            delta[1] = 0
            self.target += delta
        if changed_topology:
            self.set_content(list(self.meshes.values()), frame=False)
        if first and not self.keep_view:
            self.frame_all()
        self.keep_view = False
        self.update()

    def shift(self, rig, way):
        """Show this character so far from where Blender last put it. Dragging the whole character moves it under the
        mouse at once, and Blender's answer, which takes longer, only confirms where it stands."""
        way = np.asarray(way, np.float32)
        step = way - self._shift
        if not np.any(np.abs(step) > 1e-6):
            return
        self._shift = way
        for ident, part in self.meshes.items():
            if getattr(part, "owner", "") == rig and part.pos is not None:
                part.pos = part.pos + step
                self._changed.add(ident)
        for role in self.handles:
            if role in ROLE_LABELS:
                self.handles[role] = self.handles[role] + step
        self.update()

    def frame_all(self):
        points = [point for role, point in self.handles.items() if role in ROLE_LABELS]
        if not points:
            super().frame_all()
            return
        for role, point in self.handles.items():        # everybody else, from head to foot
            if role.startswith(ACTOR_PREFIX) and np.linalg.norm(point - points[0]) < 4.0 * self.character_height:
                points += [point, point * (1, 0, 1)]
        bounds = np.array(points)
        self.target = (bounds.max(axis=0) + bounds.min(axis=0)) * 0.5
        self.radius = max(self.character_height * 0.62, 0.005, float(np.linalg.norm(np.ptp(bounds, axis=0)[[0, 2]])) * 0.55)
        self.dist = self.radius * 3.25
        self.yaw, self.pitch = 0.65, 0.17

    def cut_for(self, part, eye):
        """With `cutaway`: of the big things (a house, a tree, not a chair) what is in front of the character and
        higher than its shins is not drawn, so a room can be looked into."""
        if not self.cutaway or getattr(part, "character", True):
            return None
        tall = self.character_height or 1.7
        wide = getattr(part, "wide", None)
        if wide is None:
            wide = part.wide = float(np.ptp(part.pos, axis=0).max()) if len(part.pos) else 0.0
        if wide < 2.5 * tall:
            return None
        middle = np.asarray(self.handles.get("pelvis", self.target), float)
        way = middle - np.asarray(eye, float)
        far = float(np.linalg.norm(way))
        if far < 1e-6:
            return None
        way /= far
        feet = [float(point[1]) for role, point in self.handles.items() if role.startswith("foot_")]
        floor = min(feet) if feet else float(middle[1]) - 0.55 * tall
        return (*way, max(1e-4, far - 0.45 * tall), floor + 0.25 * tall)

    def show_skins(self, on):
        """The characters are shown with their textures too, or in one colour again."""
        self.skins = bool(on)
        for part in self.meshes.values():
            part.pending = bool(getattr(part, "groups", None))
        self.update()

    def _picture(self, key):
        """The texture of a thing, small enough to have many of them; None when it can't be read or there are too many."""
        if key in self._pictures:
            return self._pictures[key]
        made = None
        if sum(1 for one in self._pictures.values() if one) < PICTURES_MOST:
            try:
                with Image.open(key[0]) as image:
                    image.draft("RGB", (PICTURE_SIZE, PICTURE_SIZE))        # a JPEG is read small at once
                    image = image.convert("RGBA")
                image.thumbnail((PICTURE_SIZE, PICTURE_SIZE))
                if key[1]:
                    with Image.open(key[1]) as gaps:
                        gaps.draft("L", (PICTURE_SIZE, PICTURE_SIZE))
                        image.putalpha(gaps.convert("L").resize(image.size))
                made = (_image_to_tex(image), bool(key[1]) or image.getextrema()[3][0] < 250)
            except Exception:
                made = None
        self._pictures[key] = made
        return made

    def paintGL(self):
        if self.ready:
            for part in self.meshes.values():
                if getattr(part, "pending", False):         # each stretch of it with its own texture
                    part.pending = False
                    wanted = self.textured and (self.skins or not part.character)
                    part.ranges = []
                    for first, many, key, tint in part.groups:
                        made = self._picture(key) if wanted and key[0] else None
                        clip = .35 if part.strands else .5
                        part.ranges.append((first, many, made[0] if made else None, clip if made and made[1] else 0.0, tint))
            for part in self._retired:
                if part.vao is not None:
                    GL.glDeleteVertexArrays(1, [part.vao])
                    GL.glDeleteBuffers(len(part.vbos), part.vbos)
                    part.vao = None
            self._retired.clear()
            for ident in self._changed:
                part = self.meshes[ident]
                if part.vao is not None:
                    for buffer, array in zip(part.vbos, (part.pos, part.nor)):
                        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buffer)
                        GL.glBufferSubData(GL.GL_ARRAY_BUFFER, 0, array.nbytes, array)
            self._changed.clear()
            if self.floor is not None and self._tile != self._under_foot():
                self._build_grid()              # the ground goes along with the character
        super().paintGL()

    def climb(self, level):
        """The view goes up the stairs too."""
        if self.follow and level != self._level:
            self.target[1] += level - self._level
        self._level = level

    def _under_foot(self):
        step = self.character_height * 0.3
        return round(float(self.target[0]) / step), round(float(self.target[2]) / step), self.floor

    def _build_grid(self):
        if self.floor is None:
            super()._build_grid()
            return
        step, half = self.character_height * 0.3, 16
        self._tile = self._under_foot()
        x, z = self._tile[0] * step, self._tile[1] * step
        line = np.arange(-half, half + 1) * step
        far = half * step
        lines = np.empty((len(line), 4, 3), np.float32)
        lines[..., 1] = self.floor
        lines[:, 0, 0] = lines[:, 1, 0] = x + line
        lines[:, 0, 2], lines[:, 1, 2] = z - far, z + far
        lines[:, 2, 2] = lines[:, 3, 2] = z + line
        lines[:, 2, 0], lines[:, 3, 0] = x - far, x + far
        self._send_grid(lines.reshape(-1))

    def show_pins(self, cues, time):
        """A ring stays where the palm was placed, even if the character has walked on."""
        for key in self.pins:
            self.handles.pop(key, None)
        self.pins.clear()
        active = {}
        for cue in cues:
            if cue.kind == "pin" and cue.enabled and cue.amount and cue.start <= time < cue.start + cue.duration:
                active[cue.role] = cue
        for cue in active.values():
            key = PIN_PREFIX + cue.id
            x, y, z = cue.live["place"]
            self.handles[key] = np.array((x, z, -y), dtype=np.float32)
            self.pins[key] = cue.role

    def projected(self):
        if not self.handles:
            return {}
        proj, view, _eye = self._matrices()
        vp = proj @ view
        w, h = self.width(), self.height()
        points = {}
        for role, position in self.handles.items():
            x, y, _z, depth = vp @ np.append(position, np.float32(1.0))
            if depth > 0:
                points[role] = QPointF(w * (x / depth + 1.0) * 0.5, h * (1.0 - y / depth) * 0.5)
        return points

    def _on_ground(self, point):
        """The place at the height of the held rock that is under the mouse."""
        proj, view, eye = self._matrices()
        x = 2.0 * point.x() / max(1, self.width()) - 1.0
        y = 1.0 - 2.0 * point.y() / max(1, self.height())
        far = np.linalg.inv((proj @ view).astype(float)) @ (x, y, 1.0, 1.0)
        way = far[:3] / far[3] - eye
        if way[1] > -1e-6 * np.linalg.norm(way):
            return None
        spot = eye + way * ((self._ground - eye[1]) / way[1])
        middle = self.handles.get("pelvis", self.target)
        return spot if np.linalg.norm(spot - middle) < 12.0 * self.character_height else None

    def _on_body(self, position):
        """Whether the mouse is on the character itself, to take the whole of it along."""
        spots = [point for role, point in self.projected().items() if role in ROLE_LABELS]
        if len(spots) < 2:
            return False
        xs, ys = [spot.x() for spot in spots], [spot.y() for spot in spots]
        return min(xs) - 24 < position.x() < max(xs) + 24 and min(ys) - 24 < position.y() < max(ys) + 24

    def _held_height(self, point):
        """How high on the character the mouse holds it: where its look meets the character, seen as a flat cut-out."""
        proj, view, eye = self._matrices()
        middle = np.asarray(self.handles.get("pelvis", self.target), float)
        far = np.linalg.inv((proj @ view).astype(float)) @ (2.0 * point.x() / max(1, self.width()) - 1.0,
                                                            1.0 - 2.0 * point.y() / max(1, self.height()), 1.0, 1.0)
        way = far[:3] / far[3] - eye
        away = np.array((middle[0] - eye[0], 0.0, middle[2] - eye[2]))
        along = float(way @ away)
        if along < 1e-9:
            return float(middle[1])
        height = float(eye[1] + way[1] * (float(away @ away) / along))
        heights = [float(spot[1]) for role, spot in self.handles.items() if role in ROLE_LABELS]
        return min(max(height, min(heights, default=height)), max(heights, default=height))

    def _carried(self, before, now):
        """How far over the ground (x, z) the character goes with the mouse. Sideways it stays under the mouse. Up on
        the screen is away from the viewer, as far as the held point goes over the ground at its height; a look that
        only grazes that height counts as a steeper one, or the character would race away for a small way of the mouse."""
        proj, view, eye = self._matrices()
        middle = np.asarray(self.handles.get("pelvis", self.target), float)
        away = np.array((middle[0] - eye[0], 0.0, middle[2] - eye[2]))
        far_off = float(np.linalg.norm(away))
        if far_off < 1e-6:
            return None
        away /= far_off
        right = np.array((-away[2], 0.0, away[0]))
        inverse = np.linalg.inv((proj @ view).astype(float))
        spots = []
        for point in (before, now):             # where the look meets the character, seen as a flat cut-out
            far = inverse @ (2.0 * point.x() / max(1, self.width()) - 1.0, 1.0 - 2.0 * point.y() / max(1, self.height()), 1.0, 1.0)
            way = far[:3] / far[3] - eye
            along = float(way @ away)
            if along < 1e-9:
                return None
            spots.append(eye + way * (far_off / along))
        step = spots[1] - spots[0]
        steep = max(_GRAZE, abs(float(eye[1]) - float(self._carry_level)) / far_off)
        way = right * float(step @ right) + away * (step[1] / steep)
        return way[0], way[2]

    def can_drag(self, role):
        if role.startswith(THING_PREFIX):
            return self.editable
        if role.startswith(PIN_PREFIX):
            return self.editable and self.mode == "pin"
        if role.startswith(_ON_GROUND):
            return self.editable
        if self.focused_control and self.mode == "rotate":
            return self.editable and role == self.focused_control
        if role.startswith((BONE_PREFIX, ACTOR_PREFIX)):
            return False
        return self.editable and (self.mode in ("rotate", "grab", "push") or (self.mode == "pin" and role in ("hand_l", "hand_r"))
                                  or (self.mode == "translate" and role == "pelvis")
                                  or (self.mode == "reach" and role in self.reach_roles))

    def _at(self, position, *, available=False):
        closest, distance = "", 15.0
        if self.show_handles:
            for role, point in self.projected().items():
                if available and not self.can_drag(role):
                    continue
                size = math.hypot(position.x() - point.x(), position.y() - point.y())
                if role.startswith(ACTOR_PREFIX):       # its name, that is written above
                    wide = self.fontMetrics().horizontalAdvance(role_label(role)) / 2 + 5
                    size = 14.0 if abs(position.x() - point.x()) < wide and -46 < position.y() - point.y() < 4 else 99.0
                if self.mode == "pin" and role.startswith(PIN_PREFIX) and size < 12.0:
                    return role
                if size < distance:
                    closest, distance = role, size
        return closest

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(ANIMATION_MIME):
            event.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        if event.mimeData().hasFormat(ANIMATION_MIME):
            event.acceptProposedAction()
            self.animation_dropped.emit(bytes(event.mimeData().data(ANIMATION_MIME)).decode(), self.dropped_on(event.position()))

    def dropped_on(self, position):
        """"." for the character in front, the name of another one, "" where nobody is."""
        proj, view, _eye = self._matrices()
        vp = proj @ view

        def screen(point):
            x, y, _z, depth = vp @ np.append(np.asarray(point, np.float32), np.float32(1.0))
            return (self.width() * (x / depth + 1.0) * 0.5, self.height() * (1.0 - y / depth) * 0.5) if depth > 0 else None

        own = [spot for role, point in self.handles.items() if role in ROLE_LABELS and (spot := screen(point))]
        if own:
            xs, ys = zip(*own)
            if min(xs) - 24 <= position.x() <= max(xs) + 24 and min(ys) - 30 <= position.y() <= max(ys) + 24:
                return "."
        for role, point in self.handles.items():
            if not role.startswith(ACTOR_PREFIX):
                continue
            head, feet = screen(point), screen(point * (1, 0, 1))
            if head and feet:
                tall = abs(feet[1] - head[1])
                if abs(position.x() - (head[0] + feet[0]) / 2) < 0.22 * tall + 12 and head[1] - 0.12 * tall <= position.y() <= feet[1] + 10:
                    return role[len(ACTOR_PREFIX):]
        return ""

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton and self.editable and (role := self._at(event.position())).startswith(THING_PREFIX):
            self.thing = role
            return
        if (event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier and self.editable
                and self.mode == "place" and self._on_body(event.position())
                and not self._at(event.position()).startswith(ACTOR_PREFIX)):
            self._carry = event.position()
            self._carry_level = self._held_height(event.position())
            return
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier:
            self.drag_role = self._at(event.position(), available=True)
            if self.drag_role:
                self.drag_total[:] = 0.0
                self._ground = self.handles[self.drag_role][1]
                operation = self.mode
                if self.drag_role.startswith(_ON_GROUND):
                    operation = "rock"
                elif self.drag_role.startswith(PIN_PREFIX):
                    operation = "adjust_pin"
                self.gesture_started.emit(self.drag_role, operation)
            elif (name := self._at(event.position())).startswith(ACTOR_PREFIX):
                self.actor_chosen.emit(name[len(ACTOR_PREFIX):])
            elif self.editable and self.mode in _POINTING:
                self._pressed = event.position()

        elif event.button() == Qt.LeftButton and self.editable and self.mode == "place":
            self._pressed = event.position()

    def mouseMoveEvent(self, event):
        if self.thing:
            if self.thing in self.handles:
                self._ground = self.handles[self.thing][1]
                spot = self._on_ground(event.position())
                if spot is not None:
                    self.thing_moved.emit(self.thing[len(THING_PREFIX):], (float(spot[0]), float(-spot[2])))
            return
        if self._carry is not None:
            # Along the ground, as far as the mouse goes at the distance of the character:
            # up on the screen is away from the viewer.
            before, self._carry = self._carry, event.position()
            along = self._carried(before, self._carry)
            if along is not None:
                self.carried.emit((float(along[0]), float(-along[1])))
            return
        if self.drag_role:
            pos = event.position().toPoint()
            delta = pos - self.last
            self.last = pos
            if self.drag_role.startswith(_ON_GROUND):
                spot = self._on_ground(event.position())
                if spot is not None:
                    self.gesture_moved.emit((float(spot[0]), float(-spot[2]), 0.0))
                return
            _, view, _ = self._matrices()
            right, up = view[0, :3], view[1, :3]
            if self.mode == "push":             # along the ground: up on the screen is away from the viewer
                away = np.cross((0.0, 1.0, 0.0), right)
                metre_per_pixel = 2.0 * self.dist * math.tan(math.radians(20)) / max(1, self.height())
                self.drag_total += (right * delta.x() - away * delta.y()) * metre_per_pixel / self.character_height
                maximum = 0.60
            elif self.mode == "rotate":
                self.drag_total += (right * delta.y() + up * delta.x()) * 0.5
                maximum = 62.0
            else:
                metre_per_pixel = 2.0 * self.dist * math.tan(math.radians(20)) / max(1, self.height())
                self.drag_total += (right * delta.x() - up * delta.y()) * metre_per_pixel / self.character_height
                maximum = {"translate": 0.44, "grab": 0.60, "pin": 0.60}.get(self.mode, 0.22)
            self._send_drag(maximum)
            return
        self.highlight = self._at(event.position()) if not event.buttons() else ""
        super().mouseMoveEvent(event)

    def _send_drag(self, maximum):
        length = np.linalg.norm(self.drag_total)
        if length > maximum:
            self.drag_total *= maximum / length
        x, y, z = self.drag_total
        self.gesture_moved.emit((float(x), float(-z), float(y)))
        self.overlay.update()

    def wheelEvent(self, event):
        if self.drag_role and self.mode in ("pin", "grab") and not self.drag_role.startswith(_ON_GROUND):
            # Depth travels along the viewing ray. Orbit and zoom stay independent
            # of a recorded gesture, including in a side view.
            _, view, _ = self._matrices()
            self.drag_total += view[2, :3] * (event.angleDelta().y() / 120.0) * 0.025
            self._send_drag(0.60)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.thing:
            self.thing = ""
            self.overlay.update()
            return
        if event.button() == Qt.LeftButton and self._carry is not None:
            self._carry = None
            self.carry_ended.emit()
            return
        if event.button() == Qt.LeftButton:
            self.cancel_drag()
            start, self._pressed = self._pressed, None
            if start is not None and (event.position() - start).manhattanLength() < 6:      # not turning the view
                self._ground = self.floor if self.floor is not None else min(
                    (point[1] for role, point in self.handles.items() if role in ROLE_LABELS), default=0.0)
                spot = self._on_ground(event.position())
                self.turning = bool(event.modifiers() & Qt.ShiftModifier)
                if spot is not None:
                    self.pointed.emit((float(spot[0]), float(-spot[2]), float(spot[1])))
        super().mouseReleaseEvent(event)

    def cancel_drag(self):
        if self.drag_role:
            self.drag_role = ""
            self.gesture_ended.emit()

    def leaveEvent(self, event):
        self.highlight = ""
        self.overlay.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self.toggle_play.emit()
            event.accept()
            return
        super().keyPressEvent(event)
