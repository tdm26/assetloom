"""Better pictures for flagged assets.

Flagging an asset puts it in the ``picture_fixes`` list. :func:`run_queue` works through the list:
it looks for a better picture the asset already has, trims empty borders, and otherwise has the
AI Motion Studio Blender add-on (its Image Studio) sharpen and enlarge the picture.

The result is AssetLoom's own copy in ``~/.assetloom/fixed``. The files in the library are never
written to, so "Restore original picture" only has to delete that copy.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

from PIL import Image

from . import classify as C, config, thumbs

SIDE = 1024            # longest side of a fixed picture
GOOD_ENOUGH = 512      # a picture this big needs no AI
_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0

SCHEMA = """
CREATE TABLE IF NOT EXISTS picture_fixes (
    asset_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,          -- waiting | done | failed
    mode TEXT DEFAULT 'auto',     -- auto | cover | file
    source TEXT DEFAULT '',       -- the picture chosen by hand (mode 'file')
    note TEXT DEFAULT '',         -- what was done, or why it failed
    snap TEXT DEFAULT '',         -- product cards are not in the index: what is needed of them
    changed REAL
);
"""


class FixError(Exception):
    """A reason to show to the user."""


# ---------------------------------------------------------------- files
def fixed_dir() -> str:
    return os.path.join(config.HOME, "fixed")


def fixed_path(asset_id: str) -> str:
    return os.path.join(fixed_dir(), asset_id + ".png")


def clip_path(asset_id: str) -> str:
    return os.path.join(fixed_dir(), asset_id + ".mp4")


def fixed_picture(asset_id: str) -> str:
    p = fixed_path(asset_id)
    return p if os.path.isfile(p) else ""


def clip_for(row) -> str:
    """The clip to play for an asset: the fixed copy when there is one."""
    p = clip_path(row.id)
    if os.path.isfile(p):
        return p
    return (row.primary_path if row.type == "video" else (row.meta or {}).get("clip")) or ""


# ---------------------------------------------------------------- the list
def ensure_table(index) -> None:
    index.conn.executescript(SCHEMA)


def flag(index, rows, mode: str = "auto", source: str = "") -> int:
    ensure_table(index)
    now = time.time()
    data = []
    for r in rows:
        snap = json.dumps({"id": r.id, "name": r.name, "type": r.type, "preview": r.preview,
                           "primary_path": r.primary_path,
                           "meta": {"product_image": (r.meta or {}).get("product_image")}}) \
            if r.type == "product" else ""
        data.append((r.id, "waiting", mode, source, "", snap, now))
    with index.conn:
        index.conn.executemany("INSERT OR REPLACE INTO picture_fixes VALUES (?,?,?,?,?,?,?)", data)
    return len(data)


def counts(index, listed: bool = False) -> dict[str, int]:
    """Items per state. ``listed`` leaves out product cards, which the item lists can't show."""
    ensure_table(index)
    return dict(index.conn.execute("SELECT state, COUNT(*) FROM picture_fixes %s GROUP BY state"
                                   % ("WHERE snap=''" if listed else "")))


def info(index, asset_id: str):
    ensure_table(index)
    return index.conn.execute("SELECT * FROM picture_fixes WHERE asset_id=?", (asset_id,)).fetchone()


def fixed_ids(index, asset_ids=None) -> set[str]:
    """All items that info() knows."""
    if not index.conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'picture_fixes'").fetchone():
        return set()
    sql = "SELECT asset_id FROM picture_fixes"
    if asset_ids is not None and len(asset_ids) <= 2000:
        return {r[0] for r in index.conn.execute(sql + " WHERE asset_id IN (SELECT value FROM json_each(?))",
                                               (json.dumps(list(asset_ids)),))}
    ids = {r[0] for r in index.conn.execute(sql)}
    return ids if asset_ids is None else ids.intersection(asset_ids)


def restore(index, asset_ids) -> int:
    """Back to the original picture: forget the fix and delete AssetLoom's copy."""
    ensure_table(index)
    ids = list(asset_ids)
    n = 0
    for a in ids:
        for p in (fixed_path(a), clip_path(a)):
            try:
                os.remove(p)
                n += 1
            except FileNotFoundError:
                pass
    with index.conn:
        index.conn.executemany("DELETE FROM picture_fixes WHERE asset_id=?", [(a,) for a in ids])
    thumbs.drop_for(config.THUMB_DIR, ids)
    return n


def retry_failed(index) -> int:
    ensure_table(index)
    with index.conn:
        return index.conn.execute("UPDATE picture_fixes SET state='waiting', note='' "
                                  "WHERE state='failed'").rowcount


def _next(index):
    return index.conn.execute("SELECT * FROM picture_fixes WHERE state='waiting' "
                              "ORDER BY changed LIMIT 1").fetchone()


def _finish(index, job, state: str, note: str) -> bool:
    """Record the outcome, unless the item was restored or flagged again meanwhile."""
    with index.conn:
        return index.conn.execute(
            "UPDATE picture_fixes SET state=?, note=? WHERE asset_id=? AND state='waiting' AND changed=?",
            (state, note, job["asset_id"], job["changed"])).rowcount > 0


# ---------------------------------------------------------------- picking and trimming
def _size(path: str) -> tuple[int, int]:
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:
        img = thumbs._open_any(path) if path.lower().endswith(".rsr") else None
        return img.size if img is not None else (0, 0)


def candidates(row) -> list[str]:
    """Pictures of this very item, biggest first. A tie keeps this order."""
    found = []
    if row.type != "product" and row.primary_path:
        base = os.path.splitext(row.primary_path)[0]
        found += [base + ".tip.png", row.primary_path + ".tip.png"]
    if row.preview:
        found.append(row.preview)
    if row.type == "image":
        found.append(row.primary_path)
    if row.type == "product":
        found.append((row.meta or {}).get("product_image"))
    found.append(os.path.join(config.THUMB_DIR, "rendered", row.id + ".png"))
    seen, out = set(), []
    for p in found:
        key = os.path.normcase(p) if p else ""
        if p and key not in seen and os.path.isfile(p) and _size(p)[0] > 0:
            seen.add(key)
            out.append(p)
    return sorted(out, key=lambda p: -max(_size(p)))


def trim(img: Image.Image, margin: float = 0.04) -> Image.Image:
    """Cut away empty borders (one flat colour, or see-through) so the subject fills the card.

    Careful on purpose: the cut stays square when the picture allows it, keeps a margin, and
    is skipped when it would gain little or leave almost nothing."""
    import numpy as np
    w, h = img.size
    if min(w, h) < 32:
        return img
    a = np.asarray(img.convert("RGBA"), dtype=np.int16)
    if (a[..., 3] < 8).any():
        full = a[..., 3] >= 8
    else:
        corners = a[[0, 0, -1, -1], [0, -1, 0, -1], :3]
        if np.abs(corners - corners[0]).max() > 10:      # no flat border to cut
            return img
        full = np.abs(a[..., :3] - corners[0]).max(axis=2) > 14
    # a few stray JPEG dots don't count as content
    ys = np.flatnonzero(full.sum(axis=1) > max(1, w * 0.01))
    xs = np.flatnonzero(full.sum(axis=0) > max(1, h * 0.01))
    if not len(ys) or not len(xs):
        return img
    pad = int(round(max(xs[-1] - xs[0], ys[-1] - ys[0]) * margin)) + 1
    x0, x1 = max(0, xs[0] - pad), min(w, xs[-1] + 1 + pad)
    y0, y1 = max(0, ys[0] - pad), min(h, ys[-1] + 1 + pad)

    def widen(lo, hi, want, limit):
        want = min(want, limit)
        lo = min(max(0, (lo + hi - want) // 2), limit - want)
        return int(lo), int(lo + want)
    side = max(x1 - x0, y1 - y0)
    x0, x1 = widen(x0, x1, side, w)
    y0, y1 = widen(y0, y1, side, h)
    share = (x1 - x0) * (y1 - y0) / (w * h)
    if share > 0.9 or share < 0.06:
        return img
    return img.crop((x0, y0, x1, y1))


# ---------------------------------------------------------------- finding AI Motion
def blender_python(blender_exe: str) -> str:
    base = os.path.dirname(blender_exe or "")
    names = ("python.exe",) if sys.platform.startswith("win") else ("python3*",)
    for n in names:
        hits = sorted(glob.glob(os.path.join(glob.escape(base), "[0-9]*", "python", "bin", n)), reverse=True)
        if hits:
            return hits[0]
    return ""


def find_aimotion(blender_exe: str) -> tuple[str, str, str]:
    """AI Motion in the given Blender, else in any other Blender on this PC."""
    from . import render
    first = None
    for exe in dict.fromkeys([blender_exe or ""] + render.find_blenders()):
        try:
            return _aimotion_in(exe)
        except FixError as exc:
            if exe and (first is None or "Set up" in str(exc)):
                first = exc
    raise first or FixError("Blender wasn't found. Set it in Settings > Blender.")


def _aimotion_in(blender_exe: str) -> tuple[str, str, str]:
    """(Blender's Python, add-on folder, add-on data folder); raises FixError saying what is missing."""
    py = blender_python(blender_exe)
    if not py:
        raise FixError("Blender wasn't found. Set it in Settings > Blender.")
    version = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(py))))
    user = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~/.config")),
                        "Blender Foundation" if sys.platform.startswith("win") else "",
                        "Blender" if sys.platform.startswith("win") else "blender", version)
    for addon in sorted(glob.glob(os.path.join(glob.escape(user), "extensions", "*", "ai_motion_studio"))):
        if os.path.isfile(os.path.join(addon, "creative_tools", "image_studio.py")):
            break
    else:
        raise FixError("The AI Motion Studio add-on isn't installed in Blender %s." % version)
    data = os.path.join(user, "config", "ai_motion_studio", "creative_tools")
    if not os.path.isdir(os.path.join(data, "bg_engine")):
        raise FixError("Open Image Studio in AI Motion once and press Set up, then try again.")
    return py, addon, data


class AIMotion:
    """Image Studio in a helper process, started for the first picture that needs it."""

    def __init__(self, blender_exe: str, resource_dir: str, on_message=None, cancelled=None):
        self.blender, self.res = blender_exe, resource_dir
        self.on_message = on_message or (lambda _t: None)
        self.cancelled = cancelled or (lambda: False)
        self.proc = None
        self._err = None

    def _start(self):
        py, addon, data = find_aimotion(self.blender)
        script = os.path.join(self.res, "hosts", "blender", "aimotion_picture_fix.py")
        self._err = tempfile.TemporaryFile()
        self.proc = subprocess.Popen([py, "-I", script, addon, data], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self._err, text=True,
                                     encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
        threading.Thread(target=self._watch, args=(self.proc,), daemon=True).start()

    def _watch(self, proc):          # a Stop works while a picture is being made
        while proc.poll() is None:
            if self.cancelled():
                proc.kill()
                return
            time.sleep(0.3)

    def __call__(self, src: str, dst: str, name: str = "", side: int = SIDE) -> tuple[int, int]:
        if self.proc is None or self.proc.poll() is not None:
            self._start()
        try:
            self.proc.stdin.write(json.dumps({"id": "1", "input": src, "output": dst,
                                              "side": side, "name": name[:60]}) + "\n")
            self.proc.stdin.flush()
        except OSError:
            pass                     # it ended at once: the lines below say why
        for line in self.proc.stdout:
            if not line.startswith("{"):
                continue
            msg = json.loads(line)
            if msg.get("fatal"):
                raise FixError(msg["fatal"])
            if "ok" in msg:
                if not msg["ok"]:
                    raise FixError(msg.get("error") or "AI Motion could not fix this picture.")
                return msg["width"], msg["height"]
            self.on_message(msg.get("message") or "")
        self.proc.wait()
        self._err.seek(0)
        tail = self._err.read().decode("utf-8", "replace").strip()[-300:]
        raise FixError("AI Motion's Image Studio stopped. " + tail)

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(30)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
        if self._err:
            self._err.close()


# ---------------------------------------------------------------- one item
def _save(img: Image.Image, asset_id: str, side: int = SIDE) -> None:
    os.makedirs(fixed_dir(), exist_ok=True)
    if max(img.size) > side:
        img = img.copy()
        img.thumbnail((side, side), Image.LANCZOS)
    tmp = fixed_path(asset_id) + ".tmp"
    img.save(tmp, "PNG")
    os.replace(tmp, fixed_path(asset_id))


def _load(path: str) -> Image.Image:
    if path.lower().endswith((".rsr", ".hdr", ".exr")):
        img = thumbs._open_any(path)
        if img is None:
            raise FixError("This picture can't be opened.")
        return img
    try:
        with Image.open(path) as im:
            im.load()
            if im.mode in ("I;16", "I;16B", "I"):
                return im.point(lambda v: v * (1 / 256)).convert("L").convert("RGB")
            return im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
    except Exception as exc:
        raise FixError("This picture can't be opened (%s)." % exc)


def keep_design(original: Image.Image, sharp: Image.Image, rounds: int = 12) -> Image.Image:
    """The sharpened picture, corrected until shrinking it gives the original back.

    An upscaler guesses, and on a tiny picture its guesses can change folds, trims, prints and
    colours. This takes back every difference that can be seen at the original's size, so only
    cleaner edges are left of what the AI did. The proportions are the original's."""
    import numpy as np
    original = original.convert("RGB")
    k = max(sharp.size) / max(original.size)
    size = (max(1, round(original.width * k)), max(1, round(original.height * k)))

    def planes(img):
        return [Image.fromarray(c) for c in np.moveaxis(np.asarray(img.convert("RGB"), dtype=np.float32), 2, 0)]
    out = []
    for want, have, soft in zip(planes(original), planes(sharp.convert("RGB").resize(size, Image.LANCZOS)),
                                planes(original)):
        want = np.asarray(want)
        # half plain enlargement, so invented texture is damped as well
        big = (np.asarray(have) + np.asarray(soft.resize(size, Image.BICUBIC))) / 2
        for _ in range(rounds):
            miss = want - np.asarray(Image.fromarray(big).resize(original.size, Image.BOX))
            big = big + np.asarray(Image.fromarray(miss).resize(size, Image.BICUBIC))
        out.append(big)
    return Image.fromarray(np.clip(np.stack(out, -1) + 0.5, 0, 255).astype(np.uint8), "RGB")


def fix_clip(src: str, dst: str, cancelled=None) -> str:
    """Cut black bars off a clip and enlarge a small one, with ffmpeg. Returns what was done."""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise FixError("Fixing clips needs ffmpeg, which wasn't found on this PC.")
    probe = subprocess.run([exe, "-hide_banner", "-ss", "1", "-t", "20", "-i", src, "-vf", "cropdetect=24:2:0",
                            "-an", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300, creationflags=_NO_WINDOW).stderr
    m = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", probe)
    if not m:
        raise FixError("This clip can't be read.")
    w, h = int(m.group(1)), int(m.group(2))
    filters, done = [], []
    crops = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", probe)
    if crops:
        cw, ch, cx, cy = map(int, crops[-1])
        if cw * ch < w * h * 0.97 and cw >= w * 0.3 and ch >= h * 0.3:
            filters.append("crop=%d:%d:%d:%d" % (cw, ch, cx, cy))
            done.append("black bars cut")
            w, h = cw, ch
    if h < 700 and w < 1200:
        k = min(1080 / h, 1920 / w, 3.0)
        filters.append("scale=%d:%d:flags=lanczos,unsharp=5:5:0.6" % (round(w * k / 2) * 2, round(h * k / 2) * 2))
        done.append("enlarged to %d x %d" % (round(w * k / 2) * 2, round(h * k / 2) * 2))
    if not filters:
        return ""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp.mp4"
    proc = subprocess.Popen([exe, "-v", "error", "-nostdin", "-y", "-i", src, "-vf", ",".join(filters), "-c:v", "libx264",
                             "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac",
                             "-movflags", "+faststart", tmp],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    while proc.poll() is None:
        if cancelled and cancelled():
            proc.kill()
            proc.wait()
            break
        time.sleep(0.2)
    if proc.returncode != 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise FixError("ffmpeg could not convert this clip.")
    os.replace(tmp, dst)
    return " and ".join(done)


def fix_row(row, mode: str, source: str, enlarge, render=None, cancelled=None) -> str:
    """Make the fixed picture (or clip) of one asset. Returns a line saying what was done."""
    meta = row.meta or {}
    clip_note = ""
    clip = row.primary_path if row.type == "video" else meta.get("clip")
    if mode == "auto" and clip and os.path.isfile(clip):
        done = fix_clip(clip, clip_path(row.id), cancelled)
        from .videothumb import first_frame
        clip_note = "clip: %s; " % done if done else ""
        if row.type == "video":
            frame = first_frame(clip_for(row))
            if frame is not None:
                _save(trim(frame), row.id)
            if not done and frame is None:
                raise FixError("No picture could be read from this clip.")
            return ("Clip: " + done) if done else "New picture taken from the clip"
    if mode == "file":
        srcs, what = [source], "Your picture"
    elif mode == "cover":
        srcs, what = [meta.get("product_image")], "Product cover"
    else:
        srcs, what = candidates(row), "Own picture"
        if row.type == "hdri" and not srcs:
            srcs = [row.primary_path]
        if not srcs and render is not None and row.type in ("model", "material"):
            p = render(row)
            srcs, what = ([p] if p else []), "Rendered in Blender"
        if not srcs and meta.get("product_image"):
            srcs, what = [meta["product_image"]], "Product cover"
    src = next((p for p in srcs if p and os.path.isfile(p)), None)
    if not src:
        raise FixError("There is no product cover for this item." if mode == "cover" else
                       "No picture to work from. Use Fix picture > Choose a better picture.")
    img = _load(src)
    before = img.size
    img = trim(img)
    if img.size != before:
        what += ", empty border cut"
    if max(img.size) >= GOOD_ENOUGH:
        _save(img, row.id)
        return "%s%s, %d x %d" % (clip_note, what, *_size(fixed_path(row.id)))
    with tempfile.TemporaryDirectory(prefix="assetloom-fix-") as d:
        a, b = os.path.join(d, "in.png"), os.path.join(d, "out.png")
        if img.mode == "RGBA":       # on the card colour, so no pale edge is baked in
            flat = Image.new("RGB", img.size, (40, 40, 40))
            flat.paste(img, mask=img.getchannel("A"))
            img = flat
        img.save(a)
        # one pass (4 times) at most: a second pass would build on the first one's guesses
        enlarge(a, b, row.name, min(SIDE, 4 * max(img.size)))
        _save(keep_design(img, _load(b)), row.id)
    return "%s%s, sharpened by AI Motion from %d x %d to %d x %d" % (
        (clip_note, what, *img.size) + _size(fixed_path(row.id)))


def _render_batch(index, first, resource_dir: str, daz_exe: str, on_start, on_done, cancelled,
                  renderer=None) -> tuple[int, int]:
    """Every waiting "render again" item, in one DAZ Studio run (it takes a while to start)."""
    from . import picrender
    jobs = index.conn.execute("SELECT * FROM picture_fixes WHERE state='waiting' AND mode='render' "
                              "ORDER BY changed LIMIT 40").fetchall() or [first]
    ok = bad = 0
    items, byid = [], {}
    tmp = os.path.join(fixed_dir(), "render")
    os.makedirs(tmp, exist_ok=True)

    def done(job, state, note):
        nonlocal ok, bad
        if not _finish(index, job, state, note):
            if info(index, job["asset_id"]) is None:
                restore(index, [job["asset_id"]])
            return
        ok += state == "done"
        bad += state == "failed"
        thumbs.drop_for(config.THUMB_DIR, [job["asset_id"]])
        if on_done:
            on_done(job["asset_id"], state, note)

    for job in jobs:
        row = index.get(job["asset_id"])
        size = int(job["source"] or 4096)
        if row is None:
            done(job, "failed", "This item is no longer in the library.")
            continue
        if not daz_exe:
            done(job, "failed", "DAZ Studio was not found. Set it in Settings, then retry.")
            continue
        it, why = picrender.job_item(index, row, os.path.join(tmp, "%s.png" % row.id), size)
        if it is None:
            done(job, "failed", why)
            continue
        items.append(it)
        byid[row.id] = (job, row, size)
    if not items:
        return ok, bad
    names = {i["id"]: byid[i["id"]][1].name for i in items}
    if on_start:
        on_start("%s in DAZ Studio" % (names[items[0]["id"]] if len(items) == 1 else "%d items" % len(items)),
                 counts(index).get("waiting", 0))

    def one(aid, r):
        job, row, size = byid[aid]
        try:
            if not r.get("ok"):
                raise FixError("DAZ Studio could not render it: %s" % (r.get("message") or "no picture"))
            img = _load(r["out"])
            if img.mode == "RGBA" and img.getchannel("A").getbbox() is None:
                raise FixError("DAZ Studio rendered an empty picture: the item's own files may be missing.")
            _save(img, aid, size)
            note = "Rendered again in DAZ Studio, %d x %d (%s)" % (*img.size, r.get("message", "")[:160])
            done(job, "done", note)
        except Exception as exc:
            done(job, "failed", str(exc)[:400])
        finally:
            try:
                os.remove(os.path.join(tmp, "%s.png" % aid))
            except OSError:
                pass

    got = (renderer or picrender.run)(items, daz_exe, resource_dir, cancelled=cancelled, on_item=one)
    if not cancelled():
        for aid in byid:
            if aid not in got:
                done(byid[aid][0], "failed", "DAZ Studio stopped before rendering it (see logs/render-daz.log).")
    return ok, bad


def run_queue(index, blender_exe: str, resource_dir: str, on_start=None, on_done=None,
              on_message=None, cancelled=None, enlarge=None, render=None, daz_exe: str = "",
              renderer=None) -> tuple[int, int]:
    """Work through the flagged items; returns (fixed, failed). Items flagged while it runs are
    picked up too. A stopped run leaves the rest waiting."""
    ensure_table(index)
    cancelled = cancelled or (lambda: False)
    ai = enlarge or AIMotion(blender_exe, resource_dir, on_message, cancelled)
    ok = bad = 0
    try:
        while not cancelled():
            job = _next(index)
            if job is None:
                break
            if job["mode"] == "render":
                a, b = _render_batch(index, job, resource_dir, daz_exe, on_start, on_done, cancelled, renderer)
                ok, bad = ok + a, bad + b
                continue
            row = SimpleNamespace(**json.loads(job["snap"])) if job["snap"] else index.get(job["asset_id"])
            if on_start:
                on_start(row.name if row else "", counts(index).get("waiting", 0))
            try:
                if row is None:
                    raise FixError("This item is no longer in the library.")
                note = fix_row(row, job["mode"], job["source"], ai, render, cancelled)
                state = "done"
            except Exception as exc:
                if cancelled():
                    break
                state, note = "failed", str(exc)[:400] or type(exc).__name__
            if not _finish(index, job, state, note):
                # restored or flagged again while we worked: a leftover copy must not stay
                if info(index, job["asset_id"]) is None:
                    restore(index, [job["asset_id"]])
                continue
            ok += state == "done"
            bad += state == "failed"
            thumbs.drop_for(config.THUMB_DIR, [job["asset_id"]])
            if on_done:
                on_done(job["asset_id"], state, note)
    finally:
        if hasattr(ai, "close"):
            ai.close()
    return ok, bad
