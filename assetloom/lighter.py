"""A lighter copy of a DAZ item or scene: the same file with smaller pictures, for a graphics card that is too small for
the whole scene, or for things that stand far away. The original and its pictures are only read."""
from __future__ import annotations

import datetime
import gzip
import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

from PIL import Image, ImageChops, ImageFilter

from . import classify, dazfile, texmem
from .scanner import item_id

FOLDER = "Runtime/Textures/AssetLoom/Lighter"
SIZES = {4096: "4K", 2048: "2K", 1024: "1K"}
KINDS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")
MODES = {"L", "LA", "RGB", "RGBA", "P", "1"}
MARK = re.compile(r"(?i) lighter [124]k(?: \d+)?$")
_ALREADY = re.compile(r"(?i)^runtime/textures/assetloom/lighter/[124]k/")
SPARE = 1024 ** 3                            # bytes that stay free on a drive
LOOKED_AT = 3                                # pictures that a close-up is chosen from
BIGGEST = 200_000_000                        # bytes of a .duf


class CantDo(Exception):
    """With words for the user."""


class NoRoom(CantDo):
    """The drive is full."""


@dataclass
class Plan:
    path: str
    doc: dict = field(repr=False)
    packed: bool = True
    pictures: dict = field(default_factory=dict)     # the address in the file -> its picture on the drive
    now: int = 0                                     # bytes of graphics memory of all its pictures
    kept: int = 0                                    # pictures that stay as they are: several layers, or a kind like EXR

    def after(self, size: int) -> int:
        """The graphics memory with no picture larger than ``size``."""
        out, seen = self.now, set()
        for p in self.pictures.values():
            if p in seen:
                continue
            seen.add(p)
            w, h, n = _size(p)
            if max(w, h) > size:
                out -= n - n * _fit(w, h, size)[0] * _fit(w, h, size)[1] // (w * h)
        return out

    def larger(self, size: int) -> list[str]:
        return sorted({p for p in self.pictures.values() if max(_size(p)[:2]) > size})


def _size(p: str):
    return texmem._in_file(p, os.path.getmtime(p))


def _fit(w: int, h: int, size: int) -> tuple[int, int]:
    f = size / max(w, h)
    return max(1, round(w * f)), max(1, round(h * f))


def _addresses(obj, key=""):
    """Every text in the file that is the address of a picture, but not the icons."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k not in ("asset_info", "source_file", "icon_large", "location"):
                yield from _addresses(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _addresses(v, key)
    elif isinstance(obj, str) and obj.startswith("/") and obj.lower().endswith(KINDS):
        yield obj


def _layered(image: dict) -> bool:
    """Several pictures on top of each other are laid out by their number of pixels: those are not touched."""
    layers = image.get("map")
    return isinstance(layers, list) and (len(layers) > 1 or any(isinstance(m, dict) and m.get("mask") for m in layers))


def look(path: str, resolver) -> Plan:
    """What can be made smaller in this item or scene."""
    try:
        if os.path.getsize(path) > BIGGEST:
            raise CantDo("This file is too large to copy.")
        with open(path, "rb") as fh:
            packed = fh.read(2) == b"\x1f\x8b"
    except OSError as e:
        raise CantDo("The file can't be read: %s" % (e.strerror or e)) from e
    doc = dazfile.load_json(path)
    if not isinstance(doc, dict):
        raise CantDo("The file can't be read. It may be damaged.")
    plan = Plan(path, doc, packed)
    leave = {a.lower() for im in doc.get("image_library") or [] if _layered(im) for a in _addresses(im.get("map"))}
    everything = {unquote(a).strip("/").lower(): a for a in _addresses(doc)}
    plan.now = texmem.of_item(path, resolver)["bytes"]
    for a in set(_addresses(doc)):
        rel = unquote(a).strip("/")
        p = "" if a.lower() in leave else resolver_path(resolver, rel)
        if p and _size(p)[0]:
            with Image.open(p) as im:
                fine = im.mode in MODES
            if fine:
                plan.pictures[a] = p
                continue
        if everything.pop(rel.lower(), None):
            plan.kept += 1
    return plan


def resolver_path(resolver, rel: str) -> str:
    for root in resolver.roots:
        p = os.path.join(root, *rel.split("/"))
        if os.path.isfile(p):
            return p
        p = resolver.locate(root, rel)
        if p:
            return p
    return ""


def name_for(path: str, size: int) -> str:
    """The new file, beside the original."""
    stem = MARK.sub("", os.path.splitext(path)[0]) + " lighter " + SIZES[size]
    out, n = stem, 1
    while os.path.exists(out + ".duf"):
        n += 1
        out = "%s %d" % (stem, n)
    return out + ".duf"


def _spot(im: Image.Image) -> tuple[int, int, int, float]:
    """(left, top, side, how much there is to see) of the square with the finest details, a twelfth of the picture wide."""
    side = max(im.size) // 12
    gray = im.convert("L")
    gray = gray.resize((max(1, im.width // 2), max(1, im.height // 2)), Image.BOX)
    fine = ImageChops.difference(gray, gray.filter(ImageFilter.BoxBlur(2)))
    step = max(1, side // 2)
    rows = fine.resize((max(1, im.width // step), max(1, im.height // step)), Image.BOX)
    best = max(range(rows.width * rows.height), key=rows.tobytes().__getitem__)
    x, y = best % rows.width * step - side // 4, best // rows.width * step - side // 4
    return (max(0, min(x, im.width - side)), max(0, min(y, im.height - side)), side, rows.tobytes()[best])


def close_up(plan: Plan, show: int = 240) -> dict:
    """{0: a piece of one of its pictures as it is, 2048: the same piece when it is made smaller, ...}, to see before
    a copy is made what a size does. The piece is where the finest details are, such as lettering. {} when it has none."""
    big = plan.larger(min(SIZES))
    colors = [p for p in big if classify.detect_map(os.path.splitext(os.path.basename(p))[0])[0] in (None, "basecolor")]
    best = None
    for p in sorted(colors or big, key=lambda p: -max(_size(p)[:2]))[:LOOKED_AT]:
        try:
            with Image.open(p) as im:
                im = im.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        if min(im.size) < max(im.size) // 12:
            continue
        at = _spot(im)
        if best is None or at[3] > best[1][3]:
            best = im, at
    if best is None or best[1][3] < 4:           # plain leather or paint: nothing that a smaller size could lose
        return {}
    im, (x, y, side, _n) = best
    out = {0: im.crop((x, y, x + side, y + side)).resize((show, show), Image.LANCZOS)}
    for size in SIZES:
        if max(im.size) > size:
            f = size / max(im.size)
            out[size] = im.resize(_fit(*im.size, size), Image.LANCZOS).resize(
                (show, show), Image.BICUBIC, box=(x * f, y * f, (x + side) * f, (y + side) * f))
    return out


def _smaller(src: str, dst: str, size: int) -> None:
    part = "%s.%d.assetloom-part" % (dst, threading.get_ident())
    try:
        with Image.open(src) as im:
            icc, kind = im.info.get("icc_profile"), im.format
            if im.mode in ("P", "1"):
                im = im.convert("RGBA" if "transparency" in im.info else "RGB" if im.mode == "P" else "L")
            im.thumbnail((size, size), Image.LANCZOS)
            more = {"quality": 95, "subsampling": 0} if kind in ("JPEG", "MPO") else {}
            im.save(part, "JPEG" if kind == "MPO" else kind, **({"icc_profile": icc} if icc else {}), **more)
        os.replace(part, dst)
    finally:
        if os.path.exists(part):
            os.remove(part)


def copies_of(index, path: str) -> list[tuple[str, str, int]]:
    """The lighter copies of an item that are in the library, smallest pictures last: (id, "2K", its graphics memory or 0)."""
    stem = os.path.splitext(path)[0]
    if MARK.search(stem):
        return []
    files = {os.path.normpath("%s lighter %s.duf" % (stem, s)): s for s in SIZES.values()}
    rows = index.conn.execute(
        "SELECT a.primary_path, a.id, COALESCE(m.bytes, 0) FROM assets a LEFT JOIN asset_memory m ON m.asset_id = a.id "
        "WHERE a.id IN (?,?,?)", tuple(map(item_id, files))).fetchall()
    found = {files[p]: (i, files[p], n) for p, i, n in rows}
    return [found[s] for s in SIZES.values() if s in found]


def original_of(index, path: str) -> str:
    """The id of the item that a lighter copy was made from, or ""."""
    stem, new = os.path.splitext(path)[0], ""
    if MARK.search(stem):
        new = os.path.normpath(MARK.sub("", stem) + ".duf")
    r = new and index.conn.execute("SELECT id FROM assets WHERE id = ?", (item_id(new),)).fetchone()
    return r[0] if r else ""


def with_copies(index) -> dict[str, str]:
    """Every item that has lighter copies: its file -> "2K" or "4K, 2K"."""
    out: dict[str, list[str]] = {}
    for (p,) in index.conn.execute("SELECT primary_path FROM assets WHERE type = 'daz' AND primary_path LIKE '% lighter _K%.duf'"):
        stem = os.path.splitext(p)[0]
        m = MARK.search(stem)
        if m:
            size = m.group().split()[1].upper()
            have = out.setdefault(stem[:m.start()] + ".duf", [])
            if size not in have:
                have.append(size)
    return {p: ", ".join(s for s in SIZES.values() if s in have) for p, have in out.items()}


def size_of(path: str) -> int:
    """4096, 2048 or 1024 for a lighter copy, 0 for any other file."""
    m = MARK.search(os.path.splitext(path)[0])
    return next((n for n, s in SIZES.items() if m and m.group().split()[1].upper() == s), 0)


def for_copy(path: str, size: int, roots, resolver, progress=lambda done, total: None, stopped=lambda: False) -> str:
    """The file to send for a color that goes on a lighter copy: the same color with pictures no larger than the copy's.
    It lies with the smaller pictures, where the library does not list it. The color itself when its pictures are small."""
    plan = look(path, resolver)
    if not plan.larger(size):
        return path
    root = classify.daz_library_root(path) or next(iter(roots), "")
    if not root:
        raise CantDo("There is no DAZ library to put the smaller pictures in.")
    try:
        rel = os.path.relpath(path, root)
    except ValueError:                           # on another drive
        rel = ".."
    if rel.startswith(".."):
        rel = os.path.join(item_id(path), os.path.basename(path))
    out = os.path.join(root, *FOLDER.split("/"), SIZES[size], "Colors", rel)
    return make(plan, size, roots, progress, stopped, out)


def make(plan: Plan, size: int, roots, progress=lambda done, total: None, stopped=lambda: False, out: str = "") -> str:
    """Writes the copy and returns its file: beside the original, or ``out``, which is written again when it is there.
    When something goes wrong or it is stopped, what was written is taken away."""
    big = plan.larger(size)
    if not big:
        raise CantDo("None of its pictures is larger than %d pixels." % size)
    root = classify.daz_library_root(plan.path) or next(iter(roots), "")
    if not root:
        raise CantDo("There is no DAZ library to put the smaller pictures in.")
    where = {}
    for a, p in plan.pictures.items():
        if p in big:
            rel = _ALREADY.sub("Runtime/Textures/", unquote(a).strip("/"))
            rel = re.sub(r"(?i)^runtime/textures/", "", rel)
            where.setdefault(p, "%s/%s/%s" % (FOLDER, SIZES[size], rel))
    new: list[str] = []
    dirs: list[str] = []
    beside, out = not out, out or name_for(plan.path, size)

    def folder(d):
        missing = []
        while not os.path.isdir(d):
            missing.append(d)
            d = os.path.dirname(d)
        for d in reversed(missing):
            os.mkdir(d)
            dirs.append(d)
    try:
        # nothing is written before there is room for all of it. A scene can lie on another drive than the library
        for d, needed in ((root, sum(os.path.getsize(p) for p in big)), (os.path.dirname(plan.path), 2 * os.path.getsize(plan.path))):
            free = shutil.disk_usage(d).free
            if free < needed + SPARE:
                raise NoRoom("There is not enough room on the drive of %s: %s free, and the copy can take %s. AssetLoom leaves at least "
                             "%s free." % (d, texmem.size_text(free), texmem.size_text(needed), texmem.size_text(SPARE)))
        todo = []
        for p, rel in where.items():
            dst = os.path.join(root, *rel.split("/"))
            try:
                with Image.open(dst) as im:      # made for another item already
                    if max(im.size) == size and os.path.getmtime(dst) >= os.path.getmtime(p):
                        continue
            except OSError:
                pass
            folder(os.path.dirname(dst))
            todo.append((p, dst))
        done = []

        def one(job):
            if stopped():
                return
            if not os.path.exists(job[1]):
                new.append(job[1])
            _smaller(*job, size)
            done.append(job)
            progress(len(done), len(todo))
        with ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) - 1))) as pool:
            jobs = [pool.submit(one, j) for j in todo]
            try:
                for j in jobs:
                    j.result()
            except BaseException:
                for j in jobs:
                    j.cancel()
                raise
        if stopped():
            raise CantDo("Stopped")
        to = {a: "/" + quote(where[p]) for a, p in plan.pictures.items() if p in where}
        doc = _changed(plan.doc, to)
        info = doc.get("asset_info")
        if isinstance(info, dict):
            if classify.daz_library_root(out):
                info = {**info, "id": quote("/" + os.path.relpath(out, root).replace("\\", "/"))}
            doc["asset_info"] = {**info, "modified": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        data = gzip.compress(data, 5) if plan.packed else data
        if not beside:
            folder(os.path.dirname(out))
            part = "%s.%d.assetloom-part" % (out, threading.get_ident())
            new.append(part)
            with open(part, "wb") as fh:
                fh.write(data)
            os.replace(part, out)
            return out
        with open(out, "xb") as fh:
            new.append(out)
            fh.write(data)
        old, stem = os.path.splitext(plan.path)[0], os.path.splitext(out)[0]
        for a, b in ((old + ".duf.png", out + ".png"), (old + ".png", stem + ".png"), (old + ".tip.png", stem + ".tip.png")):
            if os.path.isfile(a) and not os.path.exists(b):
                new.append(b)
                shutil.copyfile(a, b)
        return out
    except BaseException as e:
        for p in new:
            if os.path.isfile(p):
                os.remove(p)
        for d in reversed(dirs):
            try:
                os.rmdir(d)
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise CantDo("Windows does not let AssetLoom write there:\n%s" % (e.filename or root)) from e
        if isinstance(e, OSError):
            raise CantDo("The copy could not be written: %s" % (e.strerror or e)) from e
        raise


def _changed(obj, to: dict, key=""):
    if key in ("asset_info", "source_file", "icon_large", "location"):
        return obj
    if isinstance(obj, dict):
        return {k: _changed(v, to, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_changed(v, to, key) for v in obj]
    return to.get(obj, obj) if isinstance(obj, str) else obj


# ---- several items at once
@dataclass
class Batch:
    """The plans of several items together. Each file is read again when its turn comes: together they could fill the memory."""
    plans: list = field(default_factory=list)
    skipped: list = field(default_factory=list)      # (file, why)

    @property
    def now(self) -> int:
        return sum(p.now for p in self.plans)

    @property
    def kept(self) -> int:
        return sum(p.kept for p in self.plans)

    def after(self, size: int) -> int:
        return sum(p.after(size) for p in self.plans)

    def larger(self, size: int) -> list[str]:
        return sorted({x for p in self.plans for x in p.larger(size)})


def look_all(paths, resolver, progress=lambda done, total: None, stopped=lambda: False) -> Batch:
    out = Batch()
    for n, path in enumerate(paths):
        if stopped():
            break
        if MARK.search(os.path.splitext(path)[0]):
            out.skipped.append((path, "It is a lighter copy itself."))
        else:
            try:
                plan = look(path, resolver)
            except CantDo as e:
                out.skipped.append((path, str(e)))
            else:
                if plan.larger(min(SIZES)):
                    plan.doc = {}
                    out.plans.append(plan)
                else:
                    out.skipped.append((path, "It has no picture that is larger than %d pixels." % min(SIZES)))
        progress(n + 1, len(paths))
    return out


def make_all(batch: Batch, size: int, roots, resolver, progress=lambda done, total: None, stopped=lambda: False):
    """One copy after the other. Returns (the new files, [(file, why not)]). Stopping keeps the copies that are whole."""
    made, left = [], []
    for n, plan in enumerate(batch.plans):
        if stopped():
            break
        there = MARK.sub("", os.path.splitext(plan.path)[0]) + " lighter " + SIZES[size] + ".duf"
        if os.path.exists(there):
            left.append((plan.path, "It has a lighter copy of this size already."))
        elif not plan.larger(size):
            left.append((plan.path, "None of its pictures is larger than %d pixels." % size))
        else:
            try:
                made.append(make(look(plan.path, resolver), size, roots,
                                 lambda i, t: progress(n * 100 + 100 * i // max(1, t), len(batch.plans) * 100), stopped))
            except CantDo as e:
                if stopped():
                    break
                left.append((plan.path, str(e)))
                if isinstance(e, NoRoom):           # nor is there for the others
                    left += [(p.path, "Not tried: the drive is full.") for p in batch.plans[n + 1:]]
                    break
        progress((n + 1) * 100, len(batch.plans) * 100)
    return made, left
