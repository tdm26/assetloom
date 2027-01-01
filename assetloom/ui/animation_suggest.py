"""The list under "Write what happens…": whole sentences to click while somebody types, and all sentences by kind."""
from __future__ import annotations

from html import escape
import math
import re

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QTextDocument
from PySide6.QtWidgets import QFrame, QLabel, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout

from .. import animation_sentences as sentences

_STYLE = """
#suggest { background: #22262e; border: 1px solid #465066; border-radius: 8px; }
#suggest QLabel { color: #98a2b3; background: transparent; border: none; padding: 1px 4px; }
#suggest QListWidget { background: transparent; border: none; outline: none; }
#suggest QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
#suggest QScrollBar::handle:vertical { background: #4a5468; border-radius: 4px; min-height: 24px; margin: 1px; }
#suggest QScrollBar::add-line:vertical, #suggest QScrollBar::sub-line:vertical { height: 0; }
#suggest QScrollBar::add-page:vertical, #suggest QScrollBar::sub-page:vertical { background: transparent; }
"""
_WIDE, _HIGH = 470, 330
_TEXT, _HIT, _NOTE, _UNDER = "#eef1f6", "#ffa45c", "#98a2b3", QColor("#39414f")


class _Rows(QStyledItemDelegate):
    """A sentence, on two lines where it is long, with the words that were asked for in colour."""

    @staticmethod
    def _page(option, index, wide):
        page = QTextDocument()
        page.setDefaultFont(option.font)
        page.setDocumentMargin(5)
        page.setHtml(index.data(Qt.UserRole + 1))
        page.setTextWidth(wide)
        return page

    def paint(self, painter, option, index):
        painter.save()
        if option.state & (QStyle.State_Selected | QStyle.State_MouseOver):
            painter.setPen(Qt.NoPen)
            painter.setBrush(_UNDER)
            painter.drawRoundedRect(option.rect, 5, 5)
        painter.translate(option.rect.topLeft())
        self._page(option, index, option.rect.width()).drawContents(painter)
        painter.restore()

    def sizeHint(self, option, index):
        wide = option.widget.viewport().width() if option.widget is not None else _WIDE
        return QSize(60, math.ceil(self._page(option, index, wide).size().height()))


def _shown(text, hits=(), note=""):
    """A row as it is drawn."""
    marked = {word.lower() for word in hits}
    parts = [f'<span style="color:{_HIT}">{escape(part)}</span>' if part.lower() in marked else escape(part)
             for part in re.split(r"(\w+)", text)]
    under = f'<br><span style="color:{_NOTE}; font-size:small">{escape(note)}</span>' if note else ""
    return f'<span style="color:{_TEXT}">{"".join(parts)}</span>{under}'


class SuggestBox(QFrame):
    """Belongs to a line edit, which keeps the keyboard: down and up choose, Enter or Tab takes, Esc closes."""
    chosen = Signal(object)             # a sentences.Found
    wanted = Signal(str)                # a word that no sentence has, to look for among the animations

    def __init__(self, words, page, scene):
        super().__init__(page)
        self.words, self.page, self.scene = words, page, scene
        self.setObjectName("suggest")
        self.setStyleSheet(_STYLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(5, 5, 5, 5)
        box.setSpacing(2)
        self.head = QLabel("")
        box.addWidget(self.head)
        self.list = QListWidget()
        self.list.setAccessibleName("Sentences to choose from")
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setItemDelegate(_Rows(self.list))
        self.list.itemClicked.connect(self._take)
        box.addWidget(self.list)
        self.hide()
        words.textEdited.connect(self.look)
        words.installEventFilter(self)
        page.installEventFilter(self)

    # ------------------------------------------------------------ what it shows
    def look(self, text, first=False):
        """The sentences for what is written. `first`: it is all written, the last word too."""
        if not text.strip():
            self.hide()
            return
        scene = self.scene()
        done = text if first or text[-1].isspace() else text[:text.rfind(" ") + 1]      # not the word that is still being written
        fixed = sentences.spelled(done, [*scene.things, *scene.others]) + text[len(done):]
        found = sentences.suggest(fixed, scene)
        rows = []
        if fixed.strip().lower() != text.strip().lower():
            rows.append((sentences.Found(fixed.strip(), ""), "Did you mean this?"))
        rows += [(one, one.missing or (one.group if one.group in ("You wrote this before", "Your moves") else ""))
                 for one in found if not rows or one.text.lower() != rows[0][0].text.lower()]
        if rows:
            self._fill("Click a sentence, or go on writing", rows)
            return
        last = next(iter(reversed(re.findall(r"[A-Za-z]{4,}", sentences.parted(text)[1]))), "")
        if not sentences.asks(text) or not last or not text[-1].isspace() and not first:
            self.hide()                         # nothing to say about half a word
            return
        self._fill("Act it out has no sentence for that yet", [
            (("find", last), f"Look for “{last}” among your animations"), (("ideas", ""), "Show everything it can do")])

    def browse(self, group=""):
        """Every sentence there is: first the kinds, then those of one kind."""
        scene = self.scene()
        if group:
            self._fill(group, [(("ideas", ""), "‹ All kinds"), *((one, one.missing) for one in sentences.ideas(group, scene))])
            return
        rows = []
        for name in sentences.GROUPS:
            some = sentences.ideas(name, scene)
            if some:
                now = sum(not one.missing for one in some)
                rows.append((("ideas", name), (name, f"{now} sentence{'' if now == 1 else 's'} for this scene" if now else some[0].missing)))
        self._fill("What can it do? Choose a kind", rows)

    def _fill(self, head, rows):
        self.head.setText(head)
        self.list.clear()
        for what, note in rows:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, what)
            if isinstance(what, sentences.Found):
                item.setData(Qt.UserRole + 1, _shown(what.text, what.hits, note))
                item.setData(Qt.AccessibleTextRole, what.text + (f". {note}" if note else ""))
            else:
                text, under = note if isinstance(note, tuple) else (note, "")
                item.setData(Qt.UserRole + 1, _shown(text, (), under))
                item.setData(Qt.AccessibleTextRole, text)
            self.list.addItem(item)
        self.list.setCurrentRow(-1)
        self.show()
        self.place()
        self.list.scrollToTop()

    def place(self):
        """Under the text box, or above it where there is more room."""
        words, page = self.words, self.page
        corner = words.mapTo(page, QPoint(0, 0))
        wide = min(max(_WIDE, words.width()), page.width() - 16)
        self.setFixedWidth(wide)
        self.list.setFixedWidth(wide - 12)
        below, above = page.height() - corner.y() - words.height() - 10, corner.y() - 10
        room = min(_HIGH, max(below, above))
        self.list.doItemsLayout()
        rows = sum(self.list.sizeHintForRow(row) for row in range(self.list.count())) + 4
        frame = self.head.sizeHint().height() + 14
        self.list.setFixedHeight(max(24, min(rows, room - frame)))
        high = self.list.height() + frame
        self.setFixedHeight(high)
        self.move(max(8, min(corner.x() + words.width() - wide, page.width() - wide - 8)),
                  corner.y() + words.height() + 4 if high <= below or below >= above else corner.y() - high - 4)
        self.raise_()

    # ------------------------------------------------------------ choosing
    def _take(self, item):
        what = item.data(Qt.UserRole)
        if isinstance(what, (tuple, list)):
            if what[0] == "ideas":
                self.browse(what[1])
            else:
                self.hide()
                self.wanted.emit(what[1])
            return
        self.hide()
        self.chosen.emit(what)

    def _step(self, by):
        many = self.list.count()
        row = self.list.currentRow()
        self.list.setCurrentRow((row + by) % many if row >= 0 else 0 if by > 0 else many - 1)

    def eventFilter(self, watched, event):
        if watched is self.page:
            if event.type() == QEvent.Resize and self.isVisible():
                self.place()
        elif event.type() == QEvent.FocusOut:
            self.hide()
        elif event.type() == QEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Down and not self.isVisible():
                self.look(self.words.text()) if self.words.text().strip() else self.browse()
                return True
            if self.isVisible():
                if key in (Qt.Key_Down, Qt.Key_Up):
                    self._step(1 if key == Qt.Key_Down else -1)
                    return True
                if key == Qt.Key_Escape:
                    self.hide()
                    return True
                row = self.list.currentRow()
                if key == Qt.Key_Tab or key in (Qt.Key_Return, Qt.Key_Enter) and row >= 0:
                    self._take(self.list.item(max(0, row)))
                    return True
        return super().eventFilter(watched, event)
