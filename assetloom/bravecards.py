"""Saved cards of the "Cross Reference Finder" extension in Brave, shown in the Online tab.

The other half is hosts/brave/assetloom_sync.js in the extension. While both run they are connected through
http://127.0.0.1:47613, always asked for by the extension:

* /brave-cards: the whole list, when they connect and after every change.
* /brave-wait: answered at once when AssetLoom has something to do for the extension, else after WAIT seconds.
  That is a card to show in Saved Assets, what was pressed on a card here (kept in ``brave-todo.json`` until the extension did it, so nothing
  is lost while Brave is closed), and pictures a shop gives to a browser but not to AssetLoom.
* /brave-picture: such a picture.

A backup file made with the extension's "Backup Favorites" holds the same list and can be loaded by hand. The
last list is kept in ``~/.assetloom/brave-cards.json``, so the cards are there when Brave is closed.

A card also has the pages that scans of the extension found. They are opened by the extension, in Brave.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import applog, config, missing, online

PORT = 47613
KEY = "brave"
PATH = os.path.join(config.HOME, "brave-cards.json")
TODO = os.path.join(config.HOME, "brave-todo.json")
PICTURES = os.path.join(online.CACHE_DIR, "thumbs", KEY)
WAIT = 20                       # seconds; Brave ends an extension that hears nothing for 30
MOST = 5000                     # cards; the extension itself keeps up to 2000
MAX_BYTES = 32 * 1024 * 1024
FORMATS = ("CRF-ASSETLOOM-SYNC", "CRF-FAVORITES-BACKUP")

SHOPS = {d for _n, d in missing.DEFAULT_STORES} | {
    "sketchfab.com", "patreon.com", "fab.com", "itch.io", "cubebrush.co", "turbosquid.com", "renderotica.com",
    "blendermarket.com", "superhivemarket.com", "poliigon.com", "polyhaven.com", "ambientcg.com",
    "hivewire3d.com", "posersoftware.com", "sdebstore.com", "aeonsoul.com", "most-digital-creations.com",
    "inlitestudio.com", "posercontent.com", "vanishingpoint.biz", "poserworld.com"}


def _text(v, most=300) -> str:
    return " ".join(str(v).split())[:most] if isinstance(v, (str, int, float)) else ""


def _web(v) -> str:
    v = _text(v, 2000)
    try:
        parts = urlsplit(v)
        return v if parts.scheme in ("http", "https") and parts.hostname else ""
    except ValueError:
        return ""


def site_of(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def is_shop(url: str) -> bool:
    host = site_of(url)
    return any(host == d or host.endswith("." + d) for d in SHOPS)


def _sources(row, page: str) -> tuple[list[dict], int]:
    """What scans found for a card: one page for each shop, best first, and how many other websites there were."""
    rows = [e for e in row.get("exact") or () if isinstance(e, dict)] if isinstance(row, dict) and \
        isinstance(row.get("exact"), list) else []
    sure = lambda e: e["confidence"] if isinstance(e.get("confidence"), (int, float)) else 0
    shops, others = {}, set()
    for e in sorted(rows[:200], key=sure, reverse=True):
        url = _web(e.get("url"))
        host = site_of(url)
        if not host or host == site_of(page):
            continue
        if is_shop(url):
            shops.setdefault(host, {"site": host, "url": url, "title": _text(e.get("title"))})
        else:
            others.add(host)
    return list(shops.values()), len(others)


def _scan_rows(row, page: str) -> tuple[list[dict], list[dict], list[str]]:
    """All saved scan results, not only the small set of recognized shop domains."""
    if not isinstance(row, dict):
        return [], [], []
    def rows_for(key):
        raw = row.get(key)
        if not isinstance(raw, list):
            return []
        seen, out = set(), []
        for item in raw[:100]:
            if not isinstance(item, dict):
                continue
            url = _web(item.get("url"))
            host = site_of(url)
            if not url or not host or host == site_of(page):
                continue
            identity = url.split("#", 1)[0].split("?", 1)[0].rstrip("/")
            if identity in seen:
                continue
            seen.add(identity)
            confidence = item.get("confidence")
            out.append({"url": url, "site": _text(item.get("siteName"), 90) or host,
                        "title": _text(item.get("title"), 250),
                        "confidence": max(0, min(100, int(confidence))) if isinstance(confidence, (int, float)) else 0})
        return out
    errors = [_text(e, 300) for e in row.get("errors", [])[-8:]] if isinstance(row.get("errors"), list) else []
    return rows_for("exact"), rows_for("similar"), errors


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def clean(data) -> list[dict]:
    """The cards of a list the extension sent or saved. Raises ValueError when it is something else."""
    if not isinstance(data, dict) or data.get("format") not in FORMATS or not isinstance(data.get("assets"), list):
        raise ValueError("This is not a list of saved cards from Cross Reference Finder.")
    out, seen = [], set()
    for a in data["assets"][:MOST]:
        if not isinstance(a, dict):
            continue
        name, page = _text(a.get("name")), _web(a.get("sourceUrl"))
        cid = _text(a.get("id"), 100) or page or name
        if not name or cid in seen:
            continue
        seen.add(cid)
        saved = a.get("savedAt")
        source_state = _dict(data.get("sources")).get(cid)
        shops, others = _sources(source_state, page)
        matches, similar, errors = _scan_rows(source_state, page)
        status = _dict(_dict(data.get("downloadStatuses")).get(cid)).get("status")
        out.append({"id": cid, "name": name, "artist": _text(a.get("artist")), "sku": _text(a.get("sku"), 60),
                    "compatible": _text(a.get("compatible")), "brand": _text(a.get("brand")), "image": _web(a.get("imageUrl")), "page": page,
                    "saved": saved if isinstance(saved, (int, float)) and 0 < saved < 1e14 else 0,
                    "status": status if status in STATUS else "", "shops": shops, "others": others,
                    "matches": matches, "similar": similar, "scan_errors": errors,
                    "scan_complete": bool(source_state.get("complete")) if isinstance(source_state, dict) else False,
                    "scanned_at": source_state.get("scannedAt", 0) if isinstance(source_state, dict) and isinstance(source_state.get("scannedAt"), (int, float)) else 0})
    return out


STATUS = {"manual": "\u2713 Downloaded", "browser-completed": "\u2713 Downloaded in Brave",
          "browser-started": "Download started in Brave", "browser-interrupted": "Download stopped in Brave"}
_NEWER = {"brand": "", "status": "", "shops": [], "others": 0}       # not in lists kept by 0.12.27


def load() -> list[dict]:
    try:
        with open(PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return [dict(_NEWER, **c) for c in data if isinstance(c, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def known() -> bool:
    """A list arrived before, even if it was empty."""
    return os.path.exists(PATH)


_saving = threading.Lock()


def save(cards: list[dict]) -> bool:
    """Keeps the list. False when it is the one that was there."""
    with _saving:
        if known() and load() == cards:
            return False
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cards, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)
        return True


def load_file(path: str) -> int:
    """Takes over a "Backup Favorites" file; the number of cards in it."""
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("This file is too large to be a list of saved cards.")
    with open(path, encoding="utf-8-sig") as fh:
        cards = clean(json.load(fh))
    save(cards)
    return len(cards)


# ------------------------------------------------------------------ what was pressed here
class _Todo:
    """Goes to the extension, in this order. Until it is done there, the cards are shown as if it was."""

    def __init__(self):
        self.lock = threading.Condition()
        self.path, self.rows = "", []

    def _load(self):
        if self.path != TODO:
            self.path, self.rows = TODO, []
            try:
                with open(TODO, encoding="utf-8") as fh:
                    self.rows = [r for r in json.load(fh) if isinstance(r, dict) and r.get("n") and r.get("do")]
            except (OSError, ValueError, TypeError):
                pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(TODO), exist_ok=True)
            with open(TODO + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.rows, fh, ensure_ascii=False)
            os.replace(TODO + ".tmp", TODO)
        except OSError as exc:                 # it still goes to the extension while AssetLoom runs
            applog.log("saved cards from Brave: could not keep what was pressed (%s)" % exc)

    def all(self) -> list[dict]:
        with self.lock:
            self._load()
            return list(self.rows)

    def add(self, *rows: dict):
        with self.lock:
            self._load()
            self.rows += [dict(row, n=uuid.uuid4().hex) for row in rows]
            self._save()
            self.lock.notify_all()

    def done(self, ns):
        with self.lock:
            self._load()
            left = [r for r in self.rows if r["n"] not in ns]
            if len(left) != len(self.rows):
                self.rows = left
                self._save()


todo = _Todo()


def press(do: str, *cards: dict):
    """``do`` is "mark" (downloaded), "clear" (that again), "remove" or "restore"."""
    rows = [{"do": do, "id": c["id"], "card": c} for c in cards]
    if do == "restore":                    # Brave forgot that it was downloaded when it removed the card
        rows += [{"do": "mark", "id": c["id"], "card": c} for c in cards if c["status"]]
    todo.add(*rows)


def open_url(url: str) -> str:
    """Ask the connected Brave extension to open a discovered result in a new tab. "" when it is on its way."""
    value = _web(url)
    if not value:
        return "This result does not have a valid web address."
    if not connected():
        return ("Brave is not connected. Open Brave, or reload Cross Reference Finder at "
                "brave://extensions, then try again.")
    if not _can(CAN_OPEN):
        return "Cross Reference Finder needs version 0.19.25 for this. Reload it at brave://extensions."
    _now({"do": "open-url", "id": "", "url": value})
    return ""


CAN_SHOW = (0, 19, 24)           # the first version of the extension that can jump to a card
CAN_OPEN = (0, 19, 25)           # and the first that opens a web page for AssetLoom
_show: list[dict] = []           # only for a moment: Brave must not jump there an hour later


def _can(version: tuple) -> bool:
    return any(r.server.version >= version for r in _running)


def _now(row: dict):
    """For Brave to do at once, or not at all."""
    if os.name == "nt":              # else Windows only lets the Brave button in the taskbar blink
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except (OSError, AttributeError):
            pass
    with todo.lock:
        _show[:] = [r for r in _show if r["do"] != "show" or row["do"] != "show"]        # one card at a time
        _show.append(dict(row, n=uuid.uuid4().hex, until=time.time() + 15))
        todo.lock.notify_all()


def show(card: dict) -> str:
    """Opens the card in Saved Assets in Brave. "" when it is on its way, else why it can't be done."""
    if not connected():
        return ("Brave is not connected. Open Brave, or reload Cross Reference Finder at brave://extensions. "
                "It connects within a minute.")
    if not _can(CAN_SHOW):
        return "Cross Reference Finder needs version 0.19.24 for this. Reload it at brave://extensions."
    _now({"do": "show", "id": card["id"]})
    return ""


def _take_show() -> list[dict]:
    with todo.lock:
        got, _show[:] = [r for r in _show if r["until"] > time.time()], []
    return [{k: v for k, v in r.items() if k != "until"} for r in got]


def _version(v) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d{1,6}", _text(v, 40))[:4])


def cards() -> list[dict]:
    """The saved cards, with what was pressed here and is not done in Brave yet."""
    out = load()
    for r in todo.all():
        if r["do"] == "restore":
            if not any(c["id"] == r["id"] for c in out):
                out.insert(0, dict(_NEWER, **r["card"]))
        elif r["do"] == "remove":
            out = [c for c in out if c["id"] != r["id"]]
        else:
            out = [dict(c, status="manual" if r["do"] == "mark" else "") if c["id"] == r["id"] else c for c in out]
    return out


def _to_send(r: dict) -> dict:
    out = {"n": r["n"], "do": r["do"], "id": r["id"]}
    if r["do"] == "restore":
        c = r["card"]
        out["asset"] = {"id": c["id"], "name": c["name"], "artist": c["artist"], "sku": c["sku"],
                        "compatible": c["compatible"], "brand": c.get("brand", ""), "imageUrl": c["image"],
                        "sourceUrl": c["page"], "savedAt": c["saved"]}
    return out


FILTERS = (("All saved cards", ""), ("Downloaded", "downloaded"), ("Not downloaded", "not-downloaded"))
SORTS = (("Newest saved", "newest"), ("Oldest saved", "oldest"), ("Title A to Z", "title"), ("Artist A to Z", "artist"))


def find(query: str = "", only: str = "", sort: str = "newest") -> list[dict]:
    words = query.lower().split()
    out = []
    for c in cards():
        hay = " ".join((c["name"], c["artist"], c["sku"], c["compatible"], c["brand"], c["page"])).lower()
        have = c["status"] in ("manual", "browser-completed")
        if all(w in hay for w in words) and (not only or have == (only == "downloaded")):
            out.append(c)
    if sort == "title":
        out.sort(key=lambda c: c["name"].lower())
    elif sort == "artist":
        out.sort(key=lambda c: (not c["artist"], c["artist"].lower()))
    else:
        out.sort(key=lambda c: c["saved"], reverse=sort != "oldest")
    return out


def saved_on(c: dict) -> str:
    if not c["saved"]:
        return ""
    t = time.localtime(c["saved"] / 1000)
    return time.strftime("Saved %b ", t) + "%d, %d" % (t.tm_mday, t.tm_year)


# ------------------------------------------------------------------ pictures
def picture_id(c: dict) -> str:
    return hashlib.sha1((c["id"] + "\n" + c["image"]).encode("utf-8")).hexdigest()     # a new picture is a new id


def picture_path(uid: str) -> str:
    return os.path.join(PICTURES, uid + ".img.png")


def _keep_picture(uid: str, im) -> str:
    os.makedirs(PICTURES, exist_ok=True)
    p = picture_path(uid)
    tmp = "%s.%d.tmp" % (p, threading.get_ident())
    im.thumbnail((640, 640))                   # shops send large ones, and there can be hundreds
    im.convert("RGB").save(tmp, "PNG")
    os.replace(tmp, p)
    return p


class _Wanted:
    """Pictures AssetLoom could not get. Brave is asked for them, a few at a time."""
    AGAIN = 7 * 24 * 3600                      # Brave could not get it either: try again after a week

    def __init__(self):
        self.lock = threading.Lock()
        self.open: dict[str, dict] = {}
        self.asked: dict[str, float] = {}

    def add(self, uid: str, c: dict):
        try:
            if time.time() - os.path.getmtime(picture_path(uid) + ".none") < self.AGAIN:
                return
        except OSError:
            pass
        with self.lock:
            self.open.setdefault(uid, {"uid": uid, "image": c["image"], "page": c["page"]})
        with todo.lock:
            todo.lock.notify_all()

    def next(self, n: int) -> list[dict]:
        with self.lock:
            now = time.time()
            got = [w for u, w in self.open.items() if now - self.asked.get(u, 0) > 120][:max(0, n)]
            self.asked.update((w["uid"], now) for w in got)
            return got

    def came(self, uid: str, data: bytes) -> bool:
        from PIL import Image
        with self.lock:
            if self.open.pop(uid, None) is None:
                return False
        try:
            _keep_picture(uid, Image.open(io.BytesIO(data)))
            return True
        except Exception:                      # nothing, or no picture: Pillow raises many kinds
            os.makedirs(PICTURES, exist_ok=True)
            with open(picture_path(uid) + ".none", "w"):
                pass
            return False


wanted = _Wanted()


def picture(c: dict) -> str:
    """The file with the card's picture, fetched when needed. "" when there is none (yet): Brave is asked then."""
    from PIL import Image
    uid = picture_id(c)
    p, raw = picture_path(uid), os.path.join(PICTURES, uid + ".img")
    try:
        if not os.path.exists(p):
            if not c["image"]:
                raise ValueError("no picture")
            online.download_file(c["image"], raw)
            with Image.open(raw) as im:
                _keep_picture(uid, im)
    except Exception:                          # blocked by the shop, gone, or an SVG placeholder
        wanted.add(uid, c)
        p = ""
    try:
        os.remove(raw)                         # the large one is not needed any more
    except OSError:
        pass
    return p


def library_words(name: str) -> str:
    """What to type in the search of the library: the name without the figures it is for."""
    name = re.split(r"\s+for\s+(?:the\s+)?(?:Genesis|Victoria|Michael|G[2389]|V\d|M\d)", name, maxsplit=1, flags=re.I)[0]
    return " ".join(re.sub(r"[^\w'.]+", " ", name).split())


# ------------------------------------------------------------------ the receiving end
class _Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *_a):
        pass

    def _answer(self, code: int, **data):
        body = json.dumps(data).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:                      # Brave was closed meanwhile
            pass

    def do_POST(self):
        path, _, uid = self.path.partition("?uid=")
        what = {"/brave-cards": self._cards, "/brave-wait": self._wait, "/brave-picture": self._picture}.get(path)
        # a website open in the browser can reach this address too, but can't pretend to be an extension
        if what is None or not self.headers.get("Origin", "").startswith("chrome-extension://"):
            return self._answer(403, ok=False)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BYTES:
            return self._answer(413, ok=False)
        try:
            what(self.rfile.read(n), uid)
        except ValueError:
            self._answer(400, ok=False)
        except OSError:                      # the disk is full, or the file is held by another program
            self._answer(500, ok=False)

    def _cards(self, body, _uid):
        data = json.loads(body)
        new = clean(data)
        first = not known()
        news = save(new)
        done = data.get("done")
        if isinstance(done, list) and done:
            todo.done(set(map(str, done)))
        self.server.seen = time.time()
        if news or done:
            self.server.changed(len(new), first)
        self._answer(200, ok=True, app="AssetLoom", cards=len(new))

    def _wait(self, body, _uid):
        data = _dict(json.loads(body or b"{}"))
        free = data.get("pictures") if isinstance(data.get("pictures"), int) else 0
        self.server.version = _version(data.get("version"))
        end = time.time() + WAIT
        while True:
            self.server.seen = time.time()
            rows, pictures = [_to_send(r) for r in todo.all()] + _take_show(), wanted.next(min(free, 8))
            left = end - time.time()
            if rows or pictures or left <= 0 or self.server.stopping:
                return self._answer(200, ok=True, todo=rows, pictures=pictures)
            with todo.lock:
                todo.lock.wait(min(left, 1))

    def _picture(self, body, uid):
        got = re.fullmatch(r"[0-9a-f]{40}", uid) is not None and wanted.came(uid, body)
        if got:
            self.server.picture(uid)
        self._answer(200, ok=got)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False                   # one of them waits for something to do
    allow_reuse_address = os.name != "nt"    # on Windows this would let two programs share the port


_running: list = []


def connected() -> bool:
    """The extension was heard of a moment ago."""
    return any(time.time() - r.server.seen < WAIT + 15 for r in _running)


def on_picture(call):
    """``call(uid)`` when Brave sent a picture, from another thread."""
    _pictures[:] = [call]


_pictures: list = []


def _picture_came(uid: str):
    for call in _pictures:
        try:
            call(uid)
        except RuntimeError:                 # that window is gone
            pass


class Receiver:
    """Listens on this computer only. ``changed(number of cards, first time)`` is called from another thread."""

    def __init__(self, changed, port: int = PORT):
        self.server = _Server(("127.0.0.1", port), _Handler)       # OSError when the port is taken
        self.server.changed, self.server.picture = changed, _picture_came
        self.server.seen, self.server.stopping, self.server.version = 0.0, False, ()
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.2,), daemon=True)
        self.thread.start()
        _running.append(self)

    def stop(self):
        self.server.stopping = True
        _running.remove(self)
        with todo.lock:
            todo.lock.notify_all()
        self.server.shutdown()
        self.server.server_close()
