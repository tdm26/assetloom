"""Saved cards of the "Cross Reference Finder" extension in Brave, shown in the Online tab.

The extension sends its list to http://127.0.0.1:47613/brave-cards while AssetLoom runs (the sending
half is hosts/brave/assetloom_sync.js). A backup file made with the extension's "Backup Favorites"
holds the same list and can be loaded by hand. The last list is kept in ``~/.assetloom/brave-cards.json``,
so the cards are there when Brave is closed.

Only what the card itself says is kept: name, maker, picture and the page it was saved from. The
download links to other websites that the extension collects are not taken over, and a page is only
opened when it belongs to a shop (SHOPS); for other cards the shops are searched by name instead.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import config, missing
from .online import OnlineAsset

PORT = 47613
KEY = "brave"
PATH = os.path.join(config.HOME, "brave-cards.json")
MOST = 5000                     # cards; the extension itself keeps up to 500
MAX_BYTES = 8 * 1024 * 1024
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
        out.append({"id": cid, "name": name, "artist": _text(a.get("artist")), "sku": _text(a.get("sku"), 60),
                    "compatible": _text(a.get("compatible")), "image": _web(a.get("imageUrl")), "page": page,
                    "saved": saved if isinstance(saved, (int, float)) and 0 < saved < 1e14 else 0})
    return out


def load() -> list[dict]:
    try:
        with open(PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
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


def about(c: dict) -> str:
    """What is known of a card, one line each."""
    lines = []
    if c["artist"]:
        lines.append("By " + c["artist"])
    if c["compatible"]:
        lines.append("For " + c["compatible"])
    if c["sku"]:
        lines.append("Item number " + c["sku"])
    where = "Saved"
    if c["saved"]:
        t = time.localtime(c["saved"] / 1000)
        where += time.strftime(" on %B ", t) + "%d, %d" % (t.tm_mday, t.tm_year)
    if c["page"]:
        where += " from " + site_of(c["page"])
    if where != "Saved":
        lines.append(where)
    if not is_shop(c["page"]):
        lines.append("Its page is not at a shop AssetLoom knows, so look for it in the shops.")
    return "\n".join(lines)


def assets(query: str = "") -> list[OnlineAsset]:
    """The saved cards, in the order of the extension (newest first)."""
    words = query.lower().split()
    out = []
    for c in load():
        hay = " ".join((c["name"], c["artist"], c["sku"], c["compatible"], site_of(c["page"]))).lower()
        if all(w in hay for w in words):
            # the picture is kept under this id: another picture for the same card is another id
            uid = hashlib.sha1((c["id"] + "\n" + c["image"]).encode("utf-8")).hexdigest()
            out.append(OnlineAsset(source=KEY, id=uid, name=c["name"], type="", thumb_url=c["image"],
                                   page_url=c["page"] if is_shop(c["page"]) else "", license="",
                                   extra={"about": about(c), "artist": c["artist"]}))
    return out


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
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # a website open in the browser can reach this address too, but can't pretend to be an extension
        if self.path != "/brave-cards" or not self.headers.get("Origin", "").startswith("chrome-extension://"):
            return self._answer(403, ok=False)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if not 0 < n <= MAX_BYTES:
            return self._answer(413, ok=False)
        try:
            cards = clean(json.loads(self.rfile.read(n)))
            first = not known()
            if save(cards):
                self.server.changed(len(cards), first)
        except ValueError:
            return self._answer(400, ok=False)
        except OSError:                      # the disk is full, or the file is held by another program
            return self._answer(500, ok=False)
        self._answer(200, ok=True, app="AssetLoom", cards=len(cards))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"    # on Windows this would let two programs share the port


class Receiver:
    """Listens on this computer only. ``changed(number of cards, first time)`` is called from another thread."""

    def __init__(self, changed, port: int = PORT):
        self.server = _Server(("127.0.0.1", port), _Handler)       # OSError when the port is taken
        self.server.changed = changed
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.2,), daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
