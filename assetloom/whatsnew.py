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
    return versions_in(text)


def versions_in(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2).strip()) for m in
            re.finditer(r"^## New in (\d+(?:\.\d+)+)[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)]


def since(readme: str, seen: str) -> list[tuple[str, str]]:
    got = versions(readme)
    return [v for v in got if _ver(v[0]) > _ver(seen)] if seen else got[:FIRST_TIME]


def headline(news: list[tuple[str, str]]) -> str:
    """The newest change in a few words: its bold beginning."""
    m = re.search(r"\*\*(.+?)\*\*", news[0][1], re.S) if news else None
    return " ".join(m.group(1).split()).rstrip(".:,") if m else ""


MANY = 6                # more versions than this at once: in short first


def highlights(readme: str) -> list[tuple[str, str]]:
    """[(version, one line)] of the "Highlights" part of README.md."""
    try:
        with open(readme, "r", encoding="utf-8") as fh:
            m = re.search(r"^## Highlights\n(.*?)(?=^## |\Z)", fh.read(), re.M | re.S)
    except OSError:
        return []
    return re.findall(r"^- (\d+(?:\.\d+)+): (.+)$", m.group(1), re.M) if m else []


SMALL = 40              # so many of the small changes are listed, the newest


def in_short(readme: str, news: list[tuple[str, str]]) -> str:
    """After many updates at once nobody reads every word: what you can do now, then one line for each other change.
    "" when there are only a few versions."""
    if len(news) <= MANY:
        return ""
    which = {v for v, _t in news}
    best = [(v, t) for v, t in highlights(readme) if v in which]
    rest = [(v, headline([(v, t)])) for v, t in news if v not in {b[0] for b in best}]
    out = ["### %d updates since you last looked" % len(news)]
    if best:
        out += ["**New things you can do**", "\n".join("- " + t for _v, t in best), "**Better or fixed**"]
    rest = [t for _v, t in rest if t]
    out.append("\n".join("- %s" % t for t in rest[:SMALL]))
    if len(rest) > SMALL:
        out.append("And %d older small changes." % (len(rest) - SMALL))
    return "\n\n".join(out)


def as_markdown(news: list[tuple[str, str]]) -> str:
    return "\n\n".join("### %s\n\n%s" % v for v in news)


def readme_path(folder: str) -> str:
    return os.path.join(folder, "README.md")
