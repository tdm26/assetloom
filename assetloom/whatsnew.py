"""What changed since the user last looked, read from the "New in" parts of README.md."""
from __future__ import annotations

import os
import re

from .updates import _ver

FIRST_TIME = 5          # versions shown when it is not known which one the user saw last


def versions(readme: str) -> list[tuple[str, str]]:
    """[(version, its text)], newest first. Empty when there is no README next to the app."""
    try:
        with open(readme, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return []
    return [(m.group(1), m.group(2).strip()) for m in
            re.finditer(r"^## New in (\d+(?:\.\d+)+)[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)]


def since(readme: str, seen: str) -> list[tuple[str, str]]:
    got = versions(readme)
    return [v for v in got if _ver(v[0]) > _ver(seen)] if seen else got[:FIRST_TIME]


def headline(news: list[tuple[str, str]]) -> str:
    """The newest change in a few words: its bold beginning."""
    m = re.search(r"\*\*(.+?)\*\*", news[0][1], re.S) if news else None
    return " ".join(m.group(1).split()).rstrip(".:,") if m else ""


def as_markdown(news: list[tuple[str, str]]) -> str:
    return "\n\n".join("### %s\n\n%s" % v for v in news)


def readme_path(folder: str) -> str:
    return os.path.join(folder, "README.md")
