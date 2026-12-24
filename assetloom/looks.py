"""Find items that look like another one. Compares the items' pictures: where light, dark and colour
are, the direction of lines, and the colours of the subject without its backdrop. Shared words in
the name and DAZ's own shelf ("Props/Weapons/Blades") help. No AI model and nothing online.

Reading every picture of a huge library takes too long for one question, so only the most promising
items are compared: those with words in common, those on the same shelf and those with the closest
main colour. What a
picture looks like is remembered, the answer too, and `like:"name"` in the search shows it."""
from __future__ import annotations

import math
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config, thumbs
from .picfix import fixed_picture

SCHEMA = """
CREATE TABLE IF NOT EXISTS looks (            -- what an item's picture looks like, as numbers
    asset_id TEXT PRIMARY KEY, stamp TEXT NOT NULL, look BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS look_results (     -- the answers, for like:"name" in the search
    name TEXT NOT NULL, pos INTEGER NOT NULL, asset_id TEXT NOT NULL, PRIMARY KEY (name, asset_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS look_lists (name TEXT PRIMARY KEY, made REAL NOT NULL);
"""
VERSION = 1
CANDIDATES = 1500          # pictures compared for one question
PER_PRODUCT = 3            # a product with 80 colours of one dress must not fill the list
RESULTS = 200
KEEP_LISTS = 30
COLOUR = {"Material Preset": 0.4, "Shader Preset": 0.8}       # how much colour counts, 0.2 for the rest
READERS = 6                # pictures read at the same time
_GRID = 8
_COMMON = {"the", "and", "for", "with", "genesis", "female", "male", "daz", "iray", "preset", "set", "all", "default"}


def ensure_tables(index) -> None:
    if not getattr(index, "_look_tables", False):
        index.conn.executescript(SCHEMA)
        index._look_tables = True


def list_name(name: str) -> str:
    return " ".join(name.replace('"', " ").split()).lower()


# ------------------------------------------------------------------ pictures as numbers
def describe(img) -> np.ndarray:
    """A picture as 448 numbers from 0 to 255: where the subject is and its light and dark (8x8 each),
    the direction of lines (8x8x4), and the subject's colours (4x4x4). The backdrop is found from
    the picture's border and left out, so a white and a grey one make no difference."""
    n = _GRID * 8

    def cells(v):
        return v.reshape(_GRID, 8, _GRID, 8).mean((1, 3))
    a = np.asarray(img.convert("RGB").resize((n, n)), dtype=np.float32)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    subject = np.abs(a - np.median(border, 0)).sum(-1) > 45
    if subject.mean() < 0.03:                            # a plain material, or nothing there
        subject[:] = True
    light = a @ np.array([0.3, 0.59, 0.11], dtype=np.float32)
    level = light[subject].mean()
    shade = np.where(subject, light - level, 0)
    gy, gx = np.gradient(shade + subject * 60.0)         # the outline counts the same on any backdrop
    strength = np.hypot(gx, gy)
    way = ((np.arctan2(gy, gx) % np.pi) / np.pi * 4 + 0.5).astype(int) % 4       # across, two diagonals, down
    lines = np.stack([cells(strength * (way == k)) for k in range(4)], -1)
    b = np.minimum(a[subject].astype(int) // 64, 3)
    hist = np.bincount(b[:, 0] * 16 + b[:, 1] * 4 + b[:, 2], minlength=64) / len(b)
    return np.concatenate([cells(subject * 255.0).ravel(), (cells(shade) + 128).ravel(),
                           (lines / (lines.max() + 8) * 255).ravel(), np.sqrt(hist) * 255]).clip(0, 255).astype(np.uint8)


def distances(look: np.ndarray, others: np.ndarray, colour: float = 0.2) -> np.ndarray:
    """0 for the same picture, about 1 for unrelated ones. A mirrored picture is the same, and
    shape says more than colour: the same dress in blue comes before red boots. Differences count
    against how much there is in both pictures, or a plain picture would be near everything."""
    g = _GRID

    def parts(v):
        v = v.astype(np.float32) / 255
        return [v[:, k:k + g * g * d].reshape(-1, g, g, d) for k, d in ((0, 1), (g * g, 1), (g * g * 2, 4))] + \
            [v[:, g * g * 6:]]
    cover, shade, lines, hist = parts(look[None])
    covers, shades, liness, hists = parts(others)

    def part(a, b, zero=0.0):
        return np.abs(a - b).sum((1, 2, 3)) / ((np.abs(a - zero) + np.abs(b - zero)).sum((1, 2, 3)) + 1)

    def shape(c, s, e):
        return part(covers, c) * 0.35 + part(shades, s, 128 / 255) * 0.25 + part(liness, e) * 0.4
    straight = shape(cover, shade, lines)
    mirrored = shape(cover[:, :, ::-1], shade[:, :, ::-1], lines[:, :, ::-1][..., [0, 3, 2, 1]])
    return np.minimum(straight, mirrored) + (1 - np.clip((hists * hist).sum(-1), 0, 1)) * colour


def picture(row) -> str:
    """The picture on the item's card, without making thumbnails for DAZ content."""
    fixed = fixed_picture(row.id)
    if fixed:
        return fixed
    if row.type in ("daz", "poser"):
        return row.preview or ""
    return thumbs.make_thumbnail(row, config.THUMB_DIR, 256)


def _look(row) -> tuple[str, np.ndarray] | None:
    try:
        path = picture(row)
        img = thumbs._open_any(path) if path else None
        return None if img is None else (_stamp(row), describe(img))
    except Exception:            # a broken picture is just not in the answer
        return None


def _stamp(row) -> str:
    fixed = fixed_picture(row.id)
    return "%d|%s|%s" % (VERSION, "%.0f" % os.path.getmtime(fixed) if fixed else "", "%.0f" % (row.mtime or 0))


# ------------------------------------------------------------------ candidates
def _name_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{3,}", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower())
            if w not in _COMMON}


def _shelf(row) -> set[str]:
    """DAZ's own category of an item in parts: {'props', 'weapons', 'blades'}."""
    return {s.lower() for s in ((row.meta or {}).get("smart") or "").split("/") if s}


def _gender(row) -> str:
    said = ((row.meta or {}).get("gender") or "").lower()
    shelf = _shelf(row)
    return said or ("female" if shelf & {"female", "feminine"} else "male" if shelf & {"male", "masculine"} else "")


def _bonuses(row, others) -> np.ndarray:
    """What is known about the items besides their pictures. A word few of the others have says
    more ("kneeling") than one that many have ("pose")."""
    words, shelf, gender = _name_words(row.name), _shelf(row), _gender(row)
    figure = (row.meta or {}).get("figure")
    shared = [words & _name_words(r.name) for r in others]
    seen = Counter(w for ws in shared for w in ws)
    worth = {w: math.log(1 + len(others) / n) for w, n in seen.items()}
    total = sum(worth.values()) or 1
    out = np.zeros(len(others), dtype=np.float32)
    for i, r in enumerate(others):
        out[i] = 0.2 * sum(worth[w] for w in shared[i]) / total
        theirs = _shelf(r)
        if shelf and theirs:
            out[i] += 0.1 * len(shelf & theirs) / len(shelf | theirs)
        if figure and (r.meta or {}).get("figure") == figure:
            out[i] += 0.03
        if gender and _gender(r) not in ("", gender):
            out[i] -= 0.05
    return out


def candidates(index, row, limit: int = CANDIDATES) -> list[str]:
    """Items of the same kind worth comparing. The item's own product is left out:
    those are shown beside it already."""
    out = _candidates(index, row, limit)
    shelf = ((row.meta or {}).get("smart") or "").rpartition("/")
    if len(out) < limit // 2 and shelf[1]:
        # a small group: a sword filed as "Prop/Arm" is compared with the blades filed as "Prop" too
        out = list(dict.fromkeys(out + _candidates(index, row, limit, "/" + shelf[2])))[:limit]
    return out


def _candidates(index, row, limit: int, shelf_end: str = "") -> list[str]:
    kind = (row.meta or {}).get("category")
    product = (row.meta or {}).get("product") or ""
    same = "a.type = ? AND a.subtype IS ? AND json_extract(a.meta, '$.category') IS ? AND a.id != ? " \
           "AND a.id NOT IN (SELECT asset_id FROM asset_copies)"
    args = [row.type, row.subtype, kind, row.id]
    if shelf_end:                # that shelf in every category
        same = same.replace("json_extract(a.meta, '$.category') IS ?", "substr(json_extract(a.meta, '$.smart'), ?) = ?")
        args = [row.type, row.subtype, -len(shelf_end), shelf_end, row.id]
    per: dict[str, int] = {}
    out: dict[str, None] = {}

    def take(rows, most):
        for i, p in rows:
            if len(out) >= most:
                break
            if i in out or (p and p == product) or (p and per.get(p, 0) >= PER_PRODUCT):
                continue
            per[p] = per.get(p, 0) + 1
            out[i] = None

    words = _name_words(row.name)
    if words:
        match = "name : (%s)" % " OR ".join('"%s"' % w for w in sorted(words))
        take(index.conn.execute(
            "SELECT a.id, json_extract(a.meta, '$.product') FROM assets_fts f JOIN assets a ON a.id = f.id "
            "WHERE assets_fts MATCH ? AND %s ORDER BY f.rank LIMIT 6000" % same, [match] + args), limit // 2)
    c = index.conn.execute("SELECT r, g, b FROM asset_colors WHERE asset_id=? AND r >= 0", (row.id,)).fetchone()
    if c:
        r, g, b = c
        near = "SELECT a.id, json_extract(a.meta, '$.product') FROM assets a JOIN asset_colors c ON c.asset_id = a.id " \
               "WHERE %s AND c.r >= 0%s ORDER BY (c.r-?)*(c.r-?)*2 + (c.g-?)*(c.g-?)*4 + (c.b-?)*(c.b-?)*3 LIMIT 20000"
        shelf = ((row.meta or {}).get("smart") or "").rpartition("/")
        if shelf[1]:             # the last part only: "Materials/Iray/Feminine/Angharad 8/Makeup" has the product in it
            take(index.conn.execute(near % (same, " AND substr(json_extract(a.meta, '$.smart'), ?) = ?"),
                                    args + [-len(shelf[2]) - 1, "/" + shelf[2], r, r, g, g, b, b]), limit)
        take(index.conn.execute(near % (same, ""), args + [r, r, g, g, b, b]), limit)
    else:                        # the colours of this library are not known yet
        take(index.conn.execute("SELECT a.id, json_extract(a.meta, '$.product') FROM assets a WHERE %s LIMIT 20000"
                                % same, args), limit)
    return list(out)


# ------------------------------------------------------------------ the answer
def find(index, row, cancelled=None, progress=None) -> list[str] | None:
    """Ids of the items that look most like this one, best first, also kept for like:"name".
    None when it was cancelled or the item has no picture."""
    ensure_tables(index)
    rows = [row] + index.get_many(candidates(index, row))
    known = {}
    for start in range(0, len(rows), 500):
        part = [r.id for r in rows[start:start + 500]]
        known.update((i, (s, look)) for i, s, look in index.conn.execute(
            "SELECT asset_id, stamp, look FROM looks WHERE asset_id IN (%s)" % ",".join("?" * len(part)), part))
    looks, fresh = {}, []

    def save():
        with index.conn:
            index.conn.executemany("INSERT OR REPLACE INTO looks VALUES (?,?,?)", fresh)
        fresh.clear()

    new = []
    for r in rows:
        hit = known.get(r.id)
        if hit and hit[0] == _stamp(r):
            looks[r.id] = np.frombuffer(hit[1], dtype=np.uint8)
        else:
            new.append(r)
    with ThreadPoolExecutor(READERS) as pool:
        for start in range(0, len(new), 50):
            if cancelled and cancelled():
                save()
                return None
            part = new[start:start + 50]
            for r, got in zip(part, pool.map(_look, part)):
                if got:
                    looks[r.id] = got[1]
                    fresh.append((r.id, got[0], got[1].tobytes()))
            if row.id not in looks:
                return None
            if progress:
                progress(len(rows) - len(new) + start, len(rows))
            if len(fresh) >= 300:
                save()
    save()
    if row.id not in looks or (cancelled and cancelled()):
        return None
    others = [r for r in rows[1:] if r.id in looks]
    ids = [row.id]
    if others:
        d = distances(looks[row.id], np.stack([looks[r.id] for r in others]),
                      COLOUR.get(row.subtype, 0.2))
        d -= _bonuses(row, others)
        ids += [others[i].id for i in np.argsort(d, kind="stable")[:RESULTS]]
    _keep(index, row.name, ids)
    return ids


def _keep(index, name: str, ids: list[str]) -> None:
    key = list_name(name)
    with index.conn:
        index.conn.execute("DELETE FROM look_results WHERE name=?", (key,))
        index.conn.executemany("INSERT INTO look_results VALUES (?,?,?)", [(key, n, i) for n, i in enumerate(ids)])
        index.conn.execute("INSERT OR REPLACE INTO look_lists VALUES (?,?)", (key, time.time()))
        old = [r[0] for r in index.conn.execute("SELECT name FROM look_lists ORDER BY made DESC LIMIT -1 OFFSET ?",
                                                (KEEP_LISTS,))]
        for n in old:
            index.conn.execute("DELETE FROM look_results WHERE name=?", (n,))
            index.conn.execute("DELETE FROM look_lists WHERE name=?", (n,))
