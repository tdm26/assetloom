"""Which of the saved Brave cards are for something that is in the library already. A card counts only when the names agree:
a product with "similar" words is mostly another product of the same shop."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from . import owned
from .bravecards import library_words

_EXTRA = {"dforce", "repost"}            # in the shop's name, often not in the folder's
_LOOKS = ("Material Preset", "Shader Preset", "Layered Image", "Shape Preset", "Properties Preset", "Visibility Preset")


def _figures(words) -> set:
    """8.1 wears what is made for 8, and shops name them together."""
    return {w[:-1] if len(w) > 8 else w for w in owned._gen(words)}


def _core(name: str) -> frozenset:
    return frozenset(w for w in owned.words(name.replace("_", " ")) if not owned._is_figure(w) and w not in _EXTRA)


def _folders(conn) -> dict:
    """{words of a folder's name: [folder]}"""
    seen, out = set(), {}
    for (d,) in conn.execute("SELECT DISTINCT dir FROM assets"):
        while d and d not in seen:
            seen.add(d)
            up, _, name = d.replace("/", "\\").rpartition("\\")
            core = _core(name)
            if len(core) > 1:
                out.setdefault(core, []).append(d)
            d = d[:len(up)]
    return out


def _loads_something(conn, folder: str) -> bool:
    """More than colors: an add-on with textures often goes into the folder of the item it is for."""
    return conn.execute("SELECT 1 FROM assets WHERE dir >= ? AND dir < ? AND (dir = ? OR substr(dir, ?, 1) IN "
                        "('\\', '/')) AND type = 'daz' AND id NOT IN "
                        "(SELECT asset_id FROM user_data WHERE hidden = 1) AND subtype NOT IN (%s) LIMIT 1" % ",".join("?" * len(_LOOKS)),
                        (folder, folder + "\uffff", folder, len(folder) + 1, *_LOOKS)).fetchone() is not None


def in_library(db: str, cards: list[dict]) -> dict[str, str]:
    """{card id: the name it has in the library}. Reads its own connection, so it can run in the background."""
    conn = sqlite3.connect(Path(db).absolute().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        checker, folders, out = owned.Checker(SimpleNamespace(conn=conn)), _folders(conn), {}
        for c in cards:
            figures = _figures(owned.words(c["name"]))
            answer = checker.check(re.sub(r"(?i)\(\s*repost\s*\)", "", c["name"]))
            if answer.state == owned.OWNED:
                name, store = answer.matches[0][:2]
                # without a shop the name is that of a download, which can leave out the figure
                if store or not figures or _figures(owned.words(name)):
                    out[c["id"]] = name
                    continue
            for folder in folders.get(_core(library_words(c["name"])), ()):
                theirs = _figures(owned.words(folder.replace("\\", " ").replace("/", " ")))
                if (not figures or not theirs or figures & theirs) and _loads_something(conn, folder):
                    out[c["id"]] = re.split(r"[\\/]", folder)[-1]
                    break
        return out
    finally:
        conn.close()
