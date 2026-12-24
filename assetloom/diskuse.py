"""How much disk space a DAZ product takes: its library files, the item folders under /data,
its morphs on DAZ's figures and its textures. Only reads folders. Folders that another product
uses as well are left out, so the answer is on the low side rather than too high."""
from __future__ import annotations

import os
import time
from bisect import bisect_left

from . import bases
from .sceneuse import _plain

KEEP_DAYS = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_sizes (    -- measured once, again after a change in the product or KEEP_DAYS
    product TEXT PRIMARY KEY, size INTEGER NOT NULL, stamp TEXT NOT NULL, measured REAL NOT NULL
);
"""


class Folders:
    """Finds folders by their lower-case path, listing each parent once."""

    def __init__(self):
        self._subs: dict[str, dict[str, str]] = {}

    def subs(self, path: str) -> dict[str, str]:
        """{name in lower case: full path} of the folders in here, links left out."""
        if path not in self._subs:
            try:
                with os.scandir(path) as it:
                    self._subs[path] = {e.name.lower(): e.path for e in it if e.is_dir(follow_symlinks=False)}
            except OSError:
                self._subs[path] = {}
        return self._subs[path]

    def find(self, root: str, rel: str) -> str:
        for part in rel.strip("/").lower().split("/"):
            root = self.subs(root).get(part, "")
            if not root:
                return ""
        return root


def folder_size(path: str, cancelled=None) -> int:
    total, todo = 0, [path]
    while todo:
        if cancelled and cancelled():
            return total
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _named_folders(roots, folders: Folders) -> dict[str, list[str]]:
    """{plain product name: its texture folders and its morph folders on DAZ's figures}."""
    out: dict[str, list[str]] = {}

    def add(parent):
        for vendor in folders.subs(parent).values():
            for name, path in folders.subs(vendor).items():
                out.setdefault(_plain(name), []).append(path)
    for root in roots:
        textures = folders.find(root, "runtime/textures")
        if textures:
            add(textures)
        daz = folders.find(root, "data/daz 3d")
        for figure in (folders.subs(daz).items() if daz else ()):
            if figure[0].startswith("genesis"):
                for part in folders.subs(figure[1]).values():
                    morphs = folders.find(part, "morphs")
                    if morphs:
                        add(morphs)
    out.pop("", None)
    return out


def _item_folders(index) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """({product: item folders under /data}, {item folder: products})."""
    of_product: dict[str, set[str]] = {}
    of_folder: dict[str, set[str]] = {}
    for key, product in index.conn.execute(
            "SELECT DISTINCT k.key, COALESCE(json_extract(a.meta, '$.product'), '') "
            "FROM daz_load_keys k JOIN assets a ON a.id = k.asset_id WHERE k.key LIKE 'd:/data/%'"):
        d = key[2:]
        if d.count("/") >= 3 and not bases.is_figure_dir(d):       # '/data/vendor' alone holds many products
            of_product.setdefault(product, set()).add(d)
            of_folder.setdefault(d, set()).add(product)
    return of_product, of_folder


def _own(product: str, dirs: set[str], owners: list[tuple[str, set[str]]]) -> list[str]:
    """The folders that only this product uses, without folders inside another one of them."""
    out: list[str] = []
    for d in sorted(dirs):
        if any(d.startswith(o + "/") for o in out):
            continue
        if all(who == {product} for _folder, who in _inside(owners, d)):
            out.append(d)
    return out


def _inside(owners, d):
    """The entries of the sorted owners list for d and for the folders in it."""
    for start in (d, d + "/"):
        i = bisect_left(owners, start, key=lambda t: t[0])
        while i < len(owners) and (owners[i][0] == d if start == d else owners[i][0].startswith(start)):
            yield owners[i]
            i += 1


def measure(index, products: list[dict], cancelled=None, on_size=None) -> dict[str, int]:
    """{product: bytes} for rows of sceneindex.never_used(). on_size(i, n, product, bytes) after each."""
    index.conn.executescript(SCHEMA)
    bases.ensure_tables(index)
    known = {r[0]: (r[1], r[2], r[3]) for r in index.conn.execute(
        "SELECT product, size, stamp, measured FROM product_sizes")}
    out: dict[str, int] = {}
    named = None
    now = time.time()
    fresh = []

    def save():
        if fresh:
            with index.conn:
                index.conn.executemany("INSERT OR REPLACE INTO product_sizes VALUES (?,?,?,?)", fresh)
            fresh.clear()

    for i, d in enumerate(products):
        if cancelled and cancelled():
            break
        p, stamp = d["product"], "%d %s" % (d["items"], d["added"])
        hit = known.get(p)
        if hit and hit[1] == stamp and 0 <= now - hit[2] < KEEP_DAYS * 86400:
            out[p] = hit[0]
        else:
            if named is None:
                roots = [r["path"] for r in index.libraries() if r["kind"] == "daz"]
                folders = Folders()
                named = _named_folders(roots, folders)
                of_product, of_folder = _item_folders(index)
                owners = sorted(of_folder.items())
            size = index.conn.execute(
                "SELECT COALESCE(SUM(size), 0) FROM assets WHERE json_extract(meta, '$.product') = ?", (p,)).fetchone()[0]
            paths = list(named.get(_plain(p), ()))
            for rel in _own(p, of_product.get(p, set()), owners):
                paths += [f for f in (folders.find(r, rel) for r in roots) if f]
            for path in dict.fromkeys(paths):
                size += folder_size(path, cancelled)
            if cancelled and cancelled():
                break                                              # half measured
            out[p] = size
            fresh.append((p, size, stamp, now))
            if len(fresh) >= 50:
                save()
        if on_size:
            on_size(i + 1, len(products), p, out[p])
    save()
    return out
