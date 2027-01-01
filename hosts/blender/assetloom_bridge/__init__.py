"""AssetLoom Bridge for Blender.

* Drag a tile from the AssetLoom app onto the 3D viewport: a material lands on
  the object (and material slot) under the mouse, a model is placed on the
  surface you dropped it on, an HDRI becomes the world. The "Import AssetLoom
  Asset" panel (bottom left, or F9) changes mapping, displacement, scale and
  material reuse afterwards.
* Browse your AssetLoom library in the sidebar (N > AssetLoom): search, filter,
  and Apply / Import with the resolution you want.
* "Send to Blender" in the app still works through the job queue
  (~/.assetloom/queue/blender).
"""

bl_info = {
    "name": "AssetLoom Bridge",
    "author": "AssetLoom",
    "version": (0, 10, 60),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > AssetLoom, drag and drop from the AssetLoom app",
    "description": "Browse, drag and drop and import materials, models and HDRIs from AssetLoom",
    "category": "Import-Export",
}

import json
import os
import re
import sqlite3
import threading
import time
import traceback

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, StringProperty)

from . import core
from . import dazdrape
from . import daztransfer
from . import lighten
from .query import Query, fts_terms, parse as parse_query
from .spelling import expand, figure
from .core import (build_material, import_file, import_hdri, _pick_model_file,  # noqa: F401
                   _material_has_images)

ADDON = __package__ or __name__
DEFAULT_HOME = os.path.join(os.path.expanduser("~"), ".assetloom")
VERSION = bl_info["version"]            # Blender takes bl_info away from an extension
_state = {"last": "", "count": 0}

MAPPING_ITEMS = [
    ("UV", "UV", "Use the object's UV map"),
    ("BOX", "Box", "Tri-planar projection; works on objects without good UVs"),
    ("OBJECT", "Object", "Flat projection in object space"),
]
DISP_ITEMS = [
    ("NORMAL", "Normal Only", "Normal map only (fastest)"),
    ("BUMP", "Bump", "Height map as bump on top of the normal map"),
    ("DISPLACE", "Displacement", "True displacement from the height map (Cycles)"),
]


def prefs():
    try:
        return bpy.context.preferences.addons[ADDON].preferences
    except (KeyError, AttributeError):
        return None


def home_dir():
    p = prefs()
    if p and p.home_dir:
        return bpy.path.abspath(p.home_dir)
    return os.environ.get("ASSETLOOM_HOME") or DEFAULT_HOME


def queue_dir():
    return os.path.join(home_dir(), "queue", "blender")


# ------------------------------------------------------------------ apply
def _for_a_thing(asset):
    """Is this a prop, or something made for one, such as a chair's own poses?"""
    made_for = asset.get("made_for") or ""
    return asset.get("subtype") in ("Prop", "Accessory", "Environment") or asset.get("subtype") in ("Pose", "Animation") \
        and bool(made_for) and not made_for.startswith(("Genesis", "Victoria", "Michael"))


def apply_asset(asset, context, *, target=None, slot=None, location=None, resolution="",
                mapping="UV", disp_mode="NORMAL", scale=1.0, reuse=True, assign="selected"):
    kind = asset.get("type")
    if kind == "material":
        mat, reused = core.get_material(asset, resolution, mapping, disp_mode, scale, reuse)
        targets = [target] if target is not None else core.mesh_targets(context, assign)
        if not targets and assign == "new_plane":
            bpy.ops.mesh.primitive_plane_add(size=2)
            targets = [context.active_object]
        done = [o for o in targets if core.assign_material(o, mat, slot if target else None)]
        mat.use_fake_user = not done
        if done:
            names = ", ".join(o.name for o in done[:3]) + ("..." if len(done) > 3 else "")
            return "Applied '%s' to %s" % (mat.name, names)
        return "Material '%s' %s (select an object, or drop it onto one)" % (
            mat.name, "reused" if reused else "created")
    if kind == "model":
        return core.import_model(asset, context, location=location, reuse=reuse)
    if kind == "hdri":
        return core.set_world_hdri(asset, context)
    if kind == "daz" or str(asset.get("primary", "")).lower().endswith(".duf"):
        path = asset.get("primary") or (asset.get("files") or [""])[0]
        p = prefs()
        try:
            return daztransfer.send(path, context, LIB.daz_roots(), p is None or p.joints,
                                    asset.get("bases") or (), bool(asset.get("base_person")),
                                    on=target, slot=slot, others=asset.get("others") or (),
                                    thing=_for_a_thing(asset) and asset.get("subtype"),
                                    wearer=asset.get("wearer") or "")
        except daztransfer.TransferError as e:
            raise RuntimeError(str(e))
    raise RuntimeError("Blender can't import %s assets" % kind)


# ------------------------------------------------------------------ queue
def _context_override():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return {"window": win, "screen": win.screen, "area": area, "region": region}
    if wm.windows:
        return {"window": wm.windows[0], "screen": wm.windows[0].screen}
    return {}


def _with_options(asset, opts):
    asset.setdefault("diffeo_mode", opts.get("diffeo_mode", "easy"))
    for k in ("bases", "base_person", "others", "wearer"):          # the item a DAZ material is made for
        asset.setdefault(k, opts.get(k))
    return asset


def run_job(path):
    with open(path, "r", encoding="utf-8") as fh:
        job = json.load(fh)
    opts = job.get("options", {})
    p = prefs()
    _with_options(job["asset"], opts)
    if job.get("action") == "apply_mod":
        return _apply_mod_job(job)
    if job.get("action") == "fix_textures":
        before, after = core.find_missing_textures(opts.get("dirs", []))
        return "Relinked %d of %d missing images" % (len(before) - len(after), len(before))
    with bpy.context.temp_override(**_context_override()):
        return apply_asset(
            job["asset"], bpy.context, resolution=opts.get("resolution", ""),
            mapping=opts.get("mapping", p.mapping if p else "UV"),
            disp_mode=opts.get("displacement", p.displacement if p else "NORMAL"),
            scale=opts.get("scale", 1.0), reuse=opts.get("reuse", True),
            assign=opts.get("assign", "selected"))


def _apply_mod_job(job):
    """An item from AssetLoom's compatibility panel: apply it to the character in this scene
    through Diffeomorphic, check it arrived, and tell AssetLoom (compat/results/<id>.json)."""
    mod = job.get("mod") or {}
    if mod.get("content_dirs"):
        try:
            daztransfer.set_content_dirs(mod["content_dirs"])
        except Exception:
            pass
    with bpy.context.temp_override(**_context_override()):
        try:
            r = daztransfer.apply_mod(mod, bpy.context, value=mod.get("value"))
        except Exception as e:
            r = {"ok": False, "message": "%s: %s" % (type(e).__name__, e)}
    r.update(path=mod.get("path"), kind=mod.get("kind"), target=mod.get("target", ""),
             blender=bpy.app.version_string, diffeo=daztransfer.version(), at=__import__("time").time())
    rdir = os.path.join(home_dir(), "compat", "results")
    os.makedirs(rdir, exist_ok=True)
    tmp = os.path.join(rdir, "%s.json.tmp" % job.get("id", "job"))
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(r, fh, indent=1)
    os.replace(tmp, tmp[:-4])
    label = mod.get("label") or os.path.basename(mod.get("path", ""))
    if not r.get("ok"):
        raise RuntimeError("%s: %s" % (label, r.get("message")))
    return "%s: %s" % (label, r.get("message"))


def tell_app(job_path, ok, message):
    """One line for each thing AssetLoom sent (logs/blender.log): the app shows whether it arrived."""
    try:
        with open(job_path, "r", encoding="utf-8") as fh:
            name = (json.load(fh).get("asset") or {}).get("name") or ""
    except (OSError, ValueError, AttributeError):
        name = ""
    message = " ".join(str(message).split())
    if name and name not in message:
        message = "%s: %s" % (name, message)
    log = os.path.join(home_dir(), "logs", "blender.log")
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
        new = os.path.isfile(log) and os.path.getsize(log) > 1000000        # don't let it grow for ever
        with open(log, "w" if new else "a", encoding="utf-8") as fh:
            fh.write("%s  %s  %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), "OK" if ok else "FAILED", message))
    except OSError:
        pass


_beat = [0.0]


def sign_of_life():
    """Tells the app every few seconds that Blender is open and takes what is sent."""
    if time.time() - _beat[0] < 5:
        return
    _beat[0] = time.time()
    path = os.path.join(home_dir(), "queue", "blender.listening")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(str(int(_beat[0])))
    except OSError:
        pass


# The job being loaded is named in this file, so that one that crashed Blender is not loaded at every start.
def _working_file():
    return os.path.join(home_dir(), "queue", "blender.working")


def _working_on(name=""):
    try:
        if name:
            with open(_working_file(), "w", encoding="utf-8") as fh:
                fh.write("%s\n%d" % (name, os.getpid()))
        else:
            os.remove(_working_file())
    except OSError:
        pass


def _runs(pid):
    """Is that program still there?"""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            pass
        return True
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    handle = k.OpenProcess(0x100000, False, pid)        # SYNCHRONIZE
    if not handle:
        return False
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102       # WAIT_TIMEOUT: it runs
    finally:
        k.CloseHandle(ctypes.c_void_p(handle))


def _left_working():
    """(the job another Blender did not finish, whether that Blender still runs)."""
    try:
        with open(_working_file(), encoding="utf-8") as fh:
            name, pid = fh.read().split("\n")
        old = time.time() - os.path.getmtime(_working_file()) > 3600     # by then the number can be another program's
        pid = int(pid)
    except (OSError, ValueError):
        return "", False
    return name, pid != os.getpid() and not old and _runs(pid)


def process_queue():
    qdir = queue_dir()
    if not os.path.isdir(qdir):
        return 0
    done = 0
    names = [n for n in sorted(os.listdir(qdir)) if n.endswith(".json")]
    if not names:
        return 0
    crashed, busy = _left_working()
    if busy:
        return 0                        # a second Blender is open and loads it
    for name in names:
        path = os.path.join(qdir, name)
        try:
            if name == crashed:
                raise RuntimeError("Blender was closed or crashed while it loaded this, so it is not loaded again. "
                                   "Send it again to retry")
            _working_on(name)
            _state["last"] = run_job(path)
            tell_app(path, True, _state["last"])
            done += 1
        except Exception as exc:
            traceback.print_exc()
            _state["last"] = "Failed: %s" % exc
            tell_app(path, False, str(exc))
            _move_failed(path)
            continue
        try:
            os.remove(path)
        except OSError:
            pass
    _working_on()
    if done:
        _state["count"] += done
        print("[AssetLoom]", _state["last"])
        _redraw()
    return done


# ------------------------------------------------------------------ asking the app
_asked = {}             # {question file: (asset, when)}
PATIENCE = 8            # the app looks every 2 seconds


def ask_app(asset):
    """Only the app knows which clothing or hair a DAZ material is made for: ask it to send the
    material, with that item. False when Blender doesn't take what is sent."""
    p = prefs()
    if p is not None and not p.listen:
        return False
    folder = os.path.join(home_dir(), "queue", "ask")
    path = os.path.join(folder, "%s.json" % asset["id"])
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"id": asset["id"]}, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        return False
    _asked[path] = (asset, time.time())
    return True


def unanswered():
    """The app takes a question away and sends the item. One it left is for this add-on: the app is closed."""
    for path, (asset, when) in list(_asked.items()):
        if os.path.exists(path) and time.time() - when < PATIENCE:
            continue
        del _asked[path]
        try:
            os.remove(path)
        except OSError:
            continue                    # the app has it
        try:
            with bpy.context.temp_override(**_context_override()):
                _state["last"] = apply_asset(asset, bpy.context)
        except Exception as exc:
            _state["last"] = "Failed: %s" % exc
        print("[AssetLoom]", _state["last"])
        _redraw()


def _redraw():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                area.tag_redraw()
    except Exception:
        pass


def _move_failed(path):
    fdir = os.path.join(os.path.dirname(path), "failed")
    os.makedirs(fdir, exist_ok=True)
    try:
        os.replace(path, os.path.join(fdir, os.path.basename(path)))
    except OSError:
        pass


_library_seen = [0.0]


def add_asset_library():
    """Add the folder AssetLoom writes assets to (blender_assets.json) to Blender's asset libraries."""
    path = os.path.join(home_dir(), "blender_assets.json")
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return False
    if stamp == _library_seen[0]:
        return False
    _library_seen[0] = stamp
    with open(path, "r", encoding="utf-8") as fh:
        info = json.load(fh)
    libs = bpy.context.preferences.filepaths.asset_libraries

    def same(a, b):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    if any(same(bpy.path.abspath(lib.path), info["directory"]) for lib in libs):
        return False
    libs.new(name=info["name"], directory=info["directory"])
    bpy.context.preferences.is_dirty = True         # Blender saves it on exit (Auto-Save Preferences)
    print("[AssetLoom] added the asset library", info["directory"])
    return True


# ------------------------------------------------------------------ a new version of this add-on
KEPT = ("assetloom_type", "assetloom_library", "assetloom_category", "assetloom_favorites", "assetloom_columns",
        "assetloom_search", "assetloom_page")
_looked = [0.0]


def version_on_disk():
    """The version AssetLoom put in this folder; the manifest is the last file it writes."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_manifest.toml"), encoding="utf-8") as fh:
            m = re.search(r'^version\s*=\s*"(\d+)\.(\d+)\.(\d+)"', fh.read(), re.M)
        return tuple(int(x) for x in m.groups()) if m else ()
    except OSError:
        return ()


def renew():
    """Start the new version of the add-on in this Blender when AssetLoom has put one here. Not while Blender is
    rendering or a tool is in use. Returns True when it is about to."""
    if time.time() - _looked[0] < 10:
        return False
    _looked[0] = time.time()
    there = version_on_disk()
    if there <= max(VERSION, _state.get("renewed", ())) or bpy.app.is_job_running("RENDER") or any(
            len(getattr(w, "modal_operators", ())) for w in bpy.context.window_manager.windows):
        return False
    name, wm = ADDON, bpy.context.window_manager
    kept, last = {k: getattr(wm, k) for k in KEPT if hasattr(wm, k)}, dict(_state, renewed=there)        # once for each version

    def start_new():                    # after this timer has ended: its own code is taken away
        import sys
        import addon_utils
        addon_utils.disable(name)       # the preferences stay
        for m in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
            del sys.modules[m]
        new = addon_utils.enable(name)
        if new is None:
            print("[AssetLoom] The new version of the add-on did not start. Restart Blender to use it.")
            return
        new._state.update(last)
        for k, v in kept.items():
            try:
                setattr(bpy.context.window_manager, k, v)
            except (AttributeError, TypeError, ValueError):
                pass                    # a choice the new version no longer has
        print("[AssetLoom] The add-on is now version %d.%d.%d" % new.VERSION)
    bpy.app.timers.register(start_new, first_interval=0.1)
    return True


def _timer():
    try:
        if renew():
            return None
    except Exception:
        traceback.print_exc()
    try:
        add_asset_library()
    except Exception:
        traceback.print_exc()
    p = prefs()
    if p is not None and not p.listen:
        return 2.0
    sign_of_life()
    try:
        process_queue()
        unanswered()
    except Exception:
        traceback.print_exc()
    return max(0.25, p.interval if p else 1.0)


# ------------------------------------------------------------------ library (read only)
class Library:
    """Reads the AssetLoom index (SQLite) that the app keeps up to date."""
    BLENDER_TYPES = ("material", "model", "hdri", "daz")
    MOST = 2000
    # names in the order of the app: "!Load all" under L. The app keeps an index for exactly this
    ORDER = ("(ltrim(a.name, ' !_-.#@~+*()[]') = ''), ltrim(a.name, ' !_-.#@~+*()[]') COLLATE NOCASE")
    CATEGORIES = (
        ("CHARACTER", "Characters", ("Character", "Figure")),
        ("CLOTHING", "Clothing", ("Wardrobe", "dForce")),
        ("HAIR", "Hair", ("Hair",)),
        ("ACCESSORY", "Accessories", ("Accessory",)),
        ("PROP", "Props and places", ("Prop", "Environment", "Scene Subset", "Scene")),
        ("POSE", "Poses", ("Pose",)),
        ("EXPRESSION", "Expressions", ("Expression",)),
        ("MATERIAL", "Materials", ("Material Preset", "Layered Image", "Shader Preset")),
        ("SHAPE", "Shapes", ("Shape Preset", "Morph", "Anatomy")))

    def __init__(self, home=""):
        self.home = home                # set for a search in the background: only Blender's main thread may ask Blender
        self.results = []
        self.libs = []
        self.previews = None
        self.error = ""

    def folder(self):
        return self.home or home_dir()

    def db_path(self):
        return os.path.join(self.folder(), "library.sqlite")

    def _conn(self):
        if not os.path.isfile(self.db_path()):
            raise FileNotFoundError(self.db_path())
        uri = "file:%s?mode=ro" % self.db_path().replace("\\", "/")
        c = sqlite3.connect(uri, uri=True, timeout=2)
        c.row_factory = sqlite3.Row
        return c

    def load_libraries(self):
        try:
            c = self._conn()
            self.libs = [(str(r["id"]), r["name"] or r["path"]) for r in
                         c.execute("SELECT id, name, path FROM libraries ORDER BY name")]
            c.close()
        except Exception as exc:
            self.libs, self.error = [], str(exc)
        return self.libs

    def daz_roots(self):
        """The library folders that hold DAZ content."""
        try:
            c = self._conn()
            paths = [r["path"] for r in c.execute("SELECT path FROM libraries")]
            c.close()
        except (OSError, sqlite3.Error):
            return []
        return [p for p in paths if os.path.isdir(os.path.join(p, "data"))]

    def adult_choice(self):
        """What the app does with 18+ items: "show", "blur", "hide" or "only"."""
        try:
            with open(os.path.join(self.folder(), "settings.json"), encoding="utf-8") as fh:
                return json.load(fh).get("adult_filter") or ""
        except (OSError, ValueError, AttributeError):
            return ""

    @staticmethod
    def _as_in_app(c, adult):
        """Conditions that leave out what the app leaves out, and the expression for 18+. A library from an
        older version of the app does not have all of it."""
        def cols(table):
            return {r[1] for r in c.execute("PRAGMA table_info(%s)" % table)}
        user, where = cols("user_data"), []
        if "hidden" in user:
            where.append("COALESCE(u.hidden, 0) = 0")
        if cols("asset_copies"):
            where.append("a.id NOT IN (SELECT asset_id FROM asset_copies)")
        is_adult = "COALESCE(u.adult, a.adult, 0)" if "adult" in user and "adult" in cols("assets") else "0"
        if adult == "hide":
            where.append(is_adult + " = 0")
        lacks = "0"
        if cols("missing_files"):
            lacks = "COALESCE((SELECT n FROM missing_files m WHERE m.asset_id = a.id), 0)"
            if "miss_ok" in user:       # taken off the missing files by the user
                lacks = "CASE WHEN COALESCE(u.miss_ok, 0) THEN 0 ELSE %s END" % lacks
        return where, is_adult, lacks

    # what the search box here understands; the app knows more
    KNOWN = ("words", "phrases", "either", "exclude", "types", "subtypes", "exts", "resolutions", "tags", "authors",
             "paths", "has_maps", "collections", "favorite", "min_rating", "figures", "fits", "products")

    def not_here(self, text):
        """A note for the user when a filter only works in the app, or is not right."""
        q, empty = parse_query(text), Query()
        if q.errors:
            return q.errors[0]
        rest = [k for k in vars(empty) if k not in self.KNOWN and getattr(q, k) != getattr(empty, k)]
        return "One of these filters only works in the AssetLoom window" if rest else ""

    @staticmethod
    def _figure(text):
        """figure:g9, figure:"genesis 8 female"... as (condition, argument), like the app reads it."""
        col = "json_extract(a.meta, '$.figure')"
        m = re.match(r"^\s*(?:genesis|g)\s*(\d(?:\.\d)?)\s*(f|m|female|male)?\s*$", text, re.I)
        if not m:
            return "LOWER(%s) LIKE ?" % col, "%" + text.lower() + "%"
        name = "Genesis " + m.group(1)
        sex = (m.group(2) or "").lower()[:1]
        if sex and m.group(1) != "9":
            return col + " = ?", name + (" Female" if sex == "f" else " Male")
        return col + " LIKE ?", name + "%"

    @classmethod
    def _has_words(cls, c, text):
        """The items that the typed text finds, like in the app: (conditions, arguments)."""
        q = parse_query(text)
        where, args = [], []
        words = q.words + q.phrases
        if c.execute("SELECT 1 FROM sqlite_master WHERE name = 'assets_fts'").fetchone():
            def spelled(w):
                return '"%s"' % w.replace('"', "") if " " in w else expand([w])
            named, plain = figure(q.words), q.words
            if named:                   # "g9 hair" is for Genesis 9, also when only the item's figure says so
                where.append(
                    "a.id IN (SELECT id FROM assets WHERE json_extract(meta, '$.figure') IN (SELECT value FROM json_each(?)) "
                    "UNION ALL SELECT id FROM assets_fts WHERE assets_fts MATCH ? "
                    "UNION ALL SELECT id FROM assets_fts WHERE assets_fts MATCH ? AND id IN "
                    "(SELECT id FROM assets WHERE json_extract(meta, '$.figure') IS NULL))")
                args += [json.dumps(named[0]), "{name tags} : (%s)" % named[1], named[1]]
                plain = named[2]
            terms = [expand(plain)] + [spelled(p) for p in q.phrases]
            for group in q.either:
                terms.append(" OR ".join("(%s)" % t for t in map(spelled, group) if t))
            terms = ["(%s)" % t for t in terms if t]
            if terms:
                where.append("a.id IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?)")
                args.append(" AND ".join(terms))
            words = []
            no = fts_terms(q.exclude)
            if no:
                where.append("a.id NOT IN (SELECT id FROM assets_fts WHERE assets_fts MATCH ?)")
                args.append(" OR ".join(no))
        for w in words:
            where.append("(LOWER(a.name) LIKE ? OR LOWER(a.dir) LIKE ? "
                         "OR LOWER(COALESCE(u.tags, '')) LIKE ? OR LOWER(a.subtype) LIKE ?)")
            args += ["%" + w.lower() + "%"] * 4
        for f in q.figures:
            cond, arg = cls._figure(f)
            where.append(cond)
            args.append(arg)
        for names in q.fits:
            where.append("json_extract(a.meta, '$.figure') IN (%s)" % ",".join("?" * len(names)))
            args += names
        for t in q.tags:
            some = [x.strip().lower() for x in t.split(",") if x.strip()]
            if some:
                where.append("(%s)" % " OR ".join(
                    ["(',' || REPLACE(LOWER(u.tags), ', ', ',') || ',') LIKE ?"] * len(some)))
                args += ["%," + x + "%" for x in some]
        for p in q.products:
            where.append("LOWER(json_extract(a.meta, '$.product')) LIKE ?")
            args.append("%" + p.lower() + "%")
        for p in q.paths:
            where.append("LOWER(a.dir) LIKE ?")
            args.append("%" + p.lower() + "%")
        if q.types:
            where.append("a.type IN (%s)" % ",".join("?" * len(q.types)))
            args += q.types
        if q.subtypes:
            where.append("(%s)" % " OR ".join(["a.subtype LIKE ?"] * len(q.subtypes)))
            args += ["%" + s + "%" for s in q.subtypes]
        for col, some in (("(' ' || a.exts || ' ')", ["% " + e + " %" for e in q.exts]),
                          ("(',' || REPLACE(UPPER(a.resolution), ' ', '') || ',')",
                           ["%," + r + ",%" for r in q.resolutions])):
            if some:
                where.append("(%s)" % " OR ".join([col + " LIKE ?"] * len(some)))
                args += some
        for m in q.has_maps:
            where.append("a.maps LIKE ?")
            args.append('%"' + m + '":%')
        for a in q.authors:
            where.append("LOWER(COALESCE(json_extract(a.meta, '$.author'), '') || ' ' || COALESCE(json_extract(a.meta, '$.artists'), '')) LIKE ?")
            args.append("%" + a.lower() + "%")
        for n in q.collections:
            where.append("a.id IN (SELECT ci.asset_id FROM collection_items ci JOIN collections c "
                         "ON c.id = ci.collection_id WHERE LOWER(c.name) LIKE ?)")
            args.append("%" + n.lower() + "%")
        if q.favorite:
            where.append("u.favorite = 1")
        if q.min_rating:
            where.append("COALESCE(u.rating, 0) >= ?")
            args.append(q.min_rating)
        return where, args

    def search(self, text, kind, lib, favorites, category="ALL"):
        self.results = self._find(text, kind, lib, favorites, category)
        return self.results

    def one(self, aid):
        """One item, also when it is not in the list that is shown."""
        return next(iter(self._find("", "ALL", "ALL", False, aid=aid)), None)

    def _find(self, text, kind, lib, favorites, category="ALL", aid=""):
        self.error = ""
        sql = ("SELECT a.*, COALESCE(u.favorite, 0) AS favorite, COALESCE(u.tags, '') AS tags, %s AS is_adult, "
               "%s AS lacks FROM assets a LEFT JOIN user_data u ON u.asset_id = a.id")
        where, args = [], []
        subs = next((s for k, _label, s in self.CATEGORIES if k == category), ())
        if subs and kind in ("ALL", "daz"):
            kind = "daz"
            where.append("a.subtype IN (%s)" % ",".join("?" * len(subs)))
            args += list(subs)
        if aid:
            where.append("a.id = ?")
            args.append(aid)
        types = self.BLENDER_TYPES if kind == "ALL" else (kind,)
        where.append("a.type IN (%s)" % ",".join("?" * len(types)))
        args += list(types)
        if lib and lib != "ALL":
            where.append("a.library_id = ?")
            args.append(int(lib))
        if favorites:
            where.append("u.favorite = 1")
        adult = self.adult_choice()
        try:
            c = self._conn()
            try:
                more, is_adult, lacks = self._as_in_app(c, adult) if not aid else ([], "0", "0")
                words, typed = self._has_words(c, text) if text.strip() else ([], [])
                sql = (sql % (is_adult, lacks)) + " WHERE " + " AND ".join(where + more + words)
                rows = list(c.execute(sql + " ORDER BY %s LIMIT %d" % (self.ORDER, self.MOST), args + typed))
            finally:
                c.close()
        except Exception as exc:
            self.error = "AssetLoom library not found (%s)" % exc
            return []
        out = []
        for r in rows:
            meta = json.loads(r["meta"] or "{}")
            out.append({
                "id": r["id"], "type": r["type"], "subtype": r["subtype"] or "",
                "name": r["name"], "primary": r["primary_path"],
                "files": json.loads(r["files"] or "[]"), "maps": json.loads(r["maps"] or "{}"),
                "formats": json.loads(r["formats"] or "[]"), "dir": r["dir"],
                "materials": meta.get("materials", []), "res_maps": meta.get("res_maps", {}),
                "favorite": bool(r["favorite"]), "no_picture": adult == "blur" and bool(r["is_adult"]),
                "lacks": r["lacks"],
            })
        return out

    def icon(self, asset):
        if self.previews is None or asset.get("no_picture"):
            return 0
        aid = asset["id"]
        if aid in self.previews:
            return self.previews[aid].icon_id
        thumbs = os.path.join(home_dir(), "thumbs")
        for cand in (os.path.join(thumbs, "rendered", aid + ".png"),
                     os.path.join(thumbs, aid + "_256.jpg"),
                     os.path.join(thumbs, aid + "_320.jpg")):
            if os.path.isfile(cand):
                return self.previews.load(aid, cand, "IMAGE").icon_id
        return 0


class Finder:
    """Searches while Blender goes on. In a very big library each letter typed stopped Blender for a second or more:
    now the search waits until the typing pauses and runs beside it, and only the last one asked for is shown."""
    PAUSE = 0.3

    def __init__(self):
        self.asked = None               # what to search for, until its answer is taken
        self.due = 0.0
        self._thread = self._doing = self._found = None

    def ask(self, home, args, pause=0.0):
        self.asked = (home, args)
        self.due = time.monotonic() + pause

    def forget(self):
        self.asked = None

    def _work(self, asked):
        lib = Library(asked[0])
        try:
            lib.search(*asked[1])
        except Exception as exc:
            lib.error = str(exc)
        self._found = (lib.results, lib.error)

    def answer(self):
        """(items, error) once the search is done, else None. Called again and again by a timer."""
        if self._thread is not None:
            if self._thread.is_alive():
                return None
            found, same = self._found, self._doing is self.asked
            self._thread = self._doing = self._found = None
            if same:
                self.asked = None
                return found
        if self.asked is not None and time.monotonic() >= self.due:
            self._doing = self.asked
            self._thread = threading.Thread(target=self._work, args=(self.asked,), daemon=True)
            self._thread.start()
        return None


LIB = Library()
FINDER = Finder()


def _show_found():
    try:
        found = FINDER.answer()
        if found is not None:
            LIB.results, LIB.error = found
            bpy.context.window_manager.assetloom_page = 0
            _redraw()
    except Exception:
        traceback.print_exc()
        FINDER.forget()
    return 0.05 if FINDER.asked is not None else None


def _redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _refresh(self=None, context=None):
    wm = bpy.context.window_manager
    if len(wm.assetloom_search.strip()) == 1 and self is not None:
        return                      # one letter finds half the library: wait for the next
    args = (wm.assetloom_search, wm.assetloom_type, wm.assetloom_library,
            wm.assetloom_favorites, wm.assetloom_category)
    if bpy.app.background:          # nobody waits at a window, and a script wants the answer now
        LIB.search(*args)
        wm.assetloom_page = 0
        return
    FINDER.ask(home_dir(), args, Finder.PAUSE if self is not None else 0.0)
    if not bpy.app.timers.is_registered(_show_found):
        bpy.app.timers.register(_show_found, first_interval=0.05)


def _library_items(self, context):
    items = [("ALL", "All libraries", "")]
    items += [(i, n, "") for i, n in (LIB.libs or LIB.load_libraries())]
    _library_items.keep = items      # Blender needs the strings kept alive
    return items


def find_asset(aid):
    for a in LIB.results:
        if a["id"] == aid:
            return a
    return Library().one(aid)


# ------------------------------------------------------------------ operators
class _ImportOptions:
    resolution: StringProperty(name="Resolution", default="")
    mapping: EnumProperty(name="Mapping", items=MAPPING_ITEMS, default="UV")
    displacement: EnumProperty(name="Displacement", items=DISP_ITEMS, default="NORMAL")
    scale: FloatProperty(name="Scale", default=1.0, min=0.001, soft_max=100)
    reuse: BoolProperty(name="Reuse Material", default=True,
                        description="Use the material (or model data) already in the file "
                                    "when the same asset was imported before")

    def draw_options(self, layout, kind):
        if kind == "material":
            layout.prop(self, "mapping")
            layout.prop(self, "displacement")
            layout.prop(self, "scale")
            layout.prop(self, "reuse")
        elif kind == "model":
            layout.prop(self, "reuse", text="Reuse Model Data")

    def init_from_prefs(self):
        p = prefs()
        if p:
            self.mapping, self.displacement = p.mapping, p.displacement


class ASSETLOOM_OT_drop(_ImportOptions, bpy.types.Operator):
    """Import assets dragged from the AssetLoom app onto the viewport"""
    bl_idname = "assetloom.drop_asset"
    bl_label = "Import AssetLoom Asset"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE", "HIDDEN"})
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE", "HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement,
                              options={"SKIP_SAVE", "HIDDEN"})
    target: StringProperty(options={"HIDDEN"})
    slot: IntProperty(default=-1, options={"HIDDEN"})
    location: FloatVectorProperty(size=3, options={"HIDDEN"})
    has_location: BoolProperty(default=False, options={"HIDDEN"})
    kinds: StringProperty(options={"HIDDEN"})

    def _paths(self):
        if self.files and self.directory:
            return [os.path.join(self.directory, f.name) for f in self.files if f.name]
        return [self.filepath] if self.filepath else []

    def invoke(self, context, event):
        self.init_from_prefs()
        area = context.area
        region = context.region
        if area is not None and area.type == "VIEW_3D":
            if region is None or region.type != "WINDOW":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
            rv3d = area.spaces.active.region_3d
            if region is not None and rv3d is not None:
                coord = (event.mouse_x - region.x, event.mouse_y - region.y)
                obj, slot, loc = core.ray_hit(context, region, rv3d, coord)
                self.target = obj.name if obj else ""
                self.slot = -1 if slot is None else slot
                if loc is not None:
                    self.location, self.has_location = loc, True
        return self.execute(context)

    def draw(self, context):
        kinds = set(self.kinds.split(","))
        self.draw_options(self.layout, "material" if "material" in kinds else
                          ("model" if "model" in kinds else ""))

    def execute(self, context):
        msgs, kinds = [], set()
        target = bpy.data.objects.get(self.target) if self.target else None
        for path in self._paths():
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                asset = _with_options(data.get("asset", data), data.get("options") or {})
                if target is not None and asset.get("type") == "daz":
                    target.select_set(True)             # it goes on the character or clothing it was dropped on
                    context.view_layer.objects.active = target
                kinds.add(asset.get("type", ""))
                msgs.append(apply_asset(
                    asset, context, target=target,
                    slot=None if self.slot < 0 else self.slot,
                    location=tuple(self.location) if self.has_location else None,
                    resolution=self.resolution or data.get("resolution", ""),
                    mapping=self.mapping, disp_mode=self.displacement, scale=self.scale,
                    reuse=self.reuse))
            except Exception as exc:
                traceback.print_exc()
                self.report({"ERROR"}, "AssetLoom: %s" % exc)
                return {"CANCELLED"}
        self.kinds = ",".join(sorted(kinds))
        if msgs:
            _state["last"] = msgs[-1]
            _state["count"] += len(msgs)
            self.report({"INFO"}, msgs[-1])
        return {"FINISHED"}


class ASSETLOOM_FH_drop(getattr(bpy.types, "FileHandler", object)):     # new in Blender 4.1; build_assets.py runs in 4.0 too
    bl_idname = "ASSETLOOM_FH_drop"
    bl_label = "AssetLoom asset"
    bl_import_operator = "assetloom.drop_asset"
    bl_file_extensions = ".alasset"

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type in {"VIEW_3D", "OUTLINER"}


class ASSETLOOM_OT_apply(_ImportOptions, bpy.types.Operator):
    """Apply this material to the selected objects, import this model at the 3D cursor,
    or set this HDRI as the world"""
    bl_idname = "assetloom.apply_asset"
    bl_label = "Import AssetLoom Asset"
    bl_options = {"REGISTER", "UNDO"}

    asset_id: StringProperty(options={"HIDDEN"})
    kind: StringProperty(options={"HIDDEN"})

    def invoke(self, context, event):
        self.init_from_prefs()
        return self.execute(context)

    def draw(self, context):
        self.draw_options(self.layout, self.kind)

    def execute(self, context):
        asset = find_asset(self.asset_id)
        if asset is None:
            self.report({"ERROR"}, "Asset not found in the AssetLoom library")
            return {"CANCELLED"}
        self.kind = asset["type"]
        if asset["type"] == "daz" and daztransfer.duf_kind(asset.get("primary") or "") == "material" \
                and ask_app(asset):
            _state["last"] = "Getting %s from AssetLoom..." % asset["name"]
            self.report({"INFO"}, _state["last"])
            return {"FINISHED"}
        try:
            msg = apply_asset(asset, context, resolution=self.resolution, mapping=self.mapping,
                              disp_mode=self.displacement, scale=self.scale, reuse=self.reuse)
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        _state["last"] = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class ASSETLOOM_OT_refresh(bpy.types.Operator):
    """Reload the library (after a rescan in the AssetLoom app)"""
    bl_idname = "assetloom.refresh"
    bl_label = "Refresh"

    def execute(self, context):
        LIB.load_libraries()
        if LIB.previews is not None:
            LIB.previews.clear()
        _refresh()
        return {"FINISHED"}


class ASSETLOOM_OT_page(bpy.types.Operator):
    bl_idname = "assetloom.page"
    bl_label = "Page"
    bl_options = {"INTERNAL"}
    step: IntProperty(default=1)

    def execute(self, context):
        wm = context.window_manager
        wm.assetloom_page = max(0, wm.assetloom_page + self.step)
        return {"FINISHED"}


class ASSETLOOM_OT_process(bpy.types.Operator):
    bl_idname = "assetloom.process_queue"
    bl_label = "Import Pending Assets"
    bl_description = "Import everything AssetLoom has sent and Blender has not picked up yet"

    def execute(self, context):
        n = process_queue()
        self.report({"INFO"}, "AssetLoom: imported %d asset(s)" % n)
        return {"FINISHED"}


class ASSETLOOM_OT_open_queue(bpy.types.Operator):
    bl_idname = "assetloom.open_queue"
    bl_label = "Open Queue Folder"

    def execute(self, context):
        os.makedirs(queue_dir(), exist_ok=True)
        bpy.ops.wm.path_open(filepath=queue_dir())
        return {"FINISHED"}


class ASSETLOOM_OT_daz_sliders(bpy.types.Operator):
    """Load DAZ's own morphs for the selected character"""
    bl_idname = "assetloom.daz_sliders"
    bl_label = "Load DAZ Sliders"
    bl_options = {"REGISTER", "UNDO"}
    what: EnumProperty(items=[("FACE", "Face Sliders", "Expressions, mouth shapes and eyes"),
                              ("JOINTS", "Joint Corrections", "Elbows, knees and shoulders keep their shape in poses")])

    @classmethod
    def description(cls, context, properties):
        return ("Load the sliders for expressions, mouth shapes and eyes" if properties.what == "FACE" else
                "Load the corrections that keep elbows, knees and shoulders in shape when posed. Characters "
                "sent from AssetLoom have them already")

    def execute(self, context):
        rig = daztransfer.find_rig(context)
        name = "face sliders" if self.what == "FACE" else "joint corrections"
        if rig is None or rig.type != "ARMATURE":
            self.report({"ERROR"}, "Select a DAZ character first")
            return {"CANCELLED"}
        context.window_manager.progress_begin(0, 1)
        try:
            n = daztransfer.add_sliders(context, rig, self.what, LIB.daz_roots())
        except daztransfer.TransferError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            context.window_manager.progress_end()
        if not n:
            self.report({"WARNING"}, "No new %s for %s: it has them already, or DAZ's morph files for this "
                                     "figure are not in your libraries" % (name, rig.name))
            return {"CANCELLED"}
        self.report({"INFO"}, "%s: %d %s loaded" % (rig.name, n, name))
        return {"FINISHED"}


class ASSETLOOM_OT_drape(bpy.types.Operator):
    """Let the character's dForce clothing fall and fold in the pose it has now. For other clothing, click the piece
    first. Esc stops it. Do it again after you change the pose"""
    bl_idname = "assetloom.drape"
    bl_label = "Drape Clothing"
    off = 'The shape key "Draped" turns it off'
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"}

    def _pieces(self, context):
        rig = daztransfer.find_rig(context)
        body = daztransfer.main_mesh(rig) if rig else None
        if body is None:
            self.report({"ERROR"}, "Select a DAZ character first")
            return None
        cloth, others = dazdrape.pieces(rig, body, context.active_object)
        if not cloth:
            self.report({"WARNING"}, "%s wears no dForce clothing. Click the piece you want to drape first" % rig.name)
            return None
        return rig, body, cloth, others

    def _start(self, context):
        found = self._pieces(context)
        if found is None:
            return False
        self.work = self._work(context, found)
        return self.work is not None

    def _work(self, context, found):
        return dazdrape.drape(context, *found)

    def _step(self):
        """True while there is more to do."""
        try:
            self.far = next(self.work)
            return True
        except StopIteration as e:
            self.done = e.value
            return False

    def _say(self):
        names = ", ".join(o.name.removesuffix(" Mesh") for o in self.done)
        if names:
            self.report({"INFO"}, "Draped: %s. %s" % (names, self.off))
        else:
            self.report({"WARNING"}, "The clothing could not be draped in this pose")

    def execute(self, context):
        if not self._start(context):
            return {"CANCELLED"}
        while self._step():
            pass
        self._say()
        return {"FINISHED"}

    def invoke(self, context, event):
        if bpy.app.background:
            return self.execute(context)
        try:
            if not self._start(context) or not self._step():
                return {"CANCELLED"}
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        context.window_manager.progress_begin(0, 100)
        self.timer = context.window_manager.event_timer_add(0.01, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            self.work.close()
            self._end(context)
            self.report({"INFO"}, "Stopped draping")
            return {"FINISHED"}                     # so that Undo takes back a piece that was done already
        if event.type != "TIMER":
            return {"PASS_THROUGH"} if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"} else \
                {"RUNNING_MODAL"}                   # look around, but change nothing meanwhile
        try:
            more = self._step()
        except (ReferenceError, ValueError, RuntimeError) as e:
            self._end(context)
            self.report({"ERROR"}, "Draping stopped: %s" % e)
            return {"FINISHED"}
        if more:
            context.window_manager.progress_update(int(self.far * 100))
            context.workspace.status_text_set("Draping clothing: %d%%   (Esc stops)" % (self.far * 100))
            return {"RUNNING_MODAL"}
        self._end(context)
        self._say()
        return {"FINISHED"}

    def _end(self, context):
        context.window_manager.event_timer_remove(self.timer)
        context.window_manager.progress_end()
        context.workspace.status_text_set(None)


class ASSETLOOM_OT_drape_all(ASSETLOOM_OT_drape):
    """Let the dForce clothing swing and fold while the character moves, in every frame of the scene. This takes a few
    minutes; Esc stops it. The result is saved in a "drape" folder beside your .blend file. Do it again after you
    change the animation"""
    bl_idname = "assetloom.drape_all"
    bl_label = "Drape the Animation"
    off = 'The modifier "Draped" turns it off'

    def _work(self, context, found):
        if not dazdrape.moves(found[0]):
            self.report({"WARNING"}, "%s has no animation. Drape Clothing is for a single pose" % found[0].name)
            return None
        folder = os.path.join(os.path.dirname(bpy.data.filepath) if bpy.data.is_saved else home_dir(), "drape")
        return dazdrape.drape_all(context, *found, folder)


class ASSETLOOM_OT_undrape(bpy.types.Operator):
    """The clothing only follows the character's bones again"""
    bl_idname = "assetloom.undrape"
    bl_label = "Remove Draping"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        rig = daztransfer.find_rig(context)
        if rig is None or not dazdrape.undo(rig):
            self.report({"WARNING"}, "Nothing is draped here")
            return {"CANCELLED"}
        return {"FINISHED"}


# ------------------------------------------------------------------ UI
PAGE_SIZE = 8


class ASSETLOOM_PT_character(bpy.types.Panel):
    bl_label = "DAZ Character"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AssetLoom"

    @classmethod
    def poll(cls, context):
        return hasattr(bpy.types, "DAZ_OT_import_standard_morphs") and daztransfer.find_rig(context) is not None

    def draw(self, context):
        col = self.layout.column()
        col.label(text=daztransfer.find_rig(context).name, icon="ARMATURE_DATA")
        col.operator("assetloom.daz_sliders", text="Load Face Sliders").what = "FACE"
        col.operator("assetloom.daz_sliders", text="Load Joint Corrections").what = "JOINTS"
        col.label(text="Sliders show in the DAZ Runtime tab")
        row = col.row(align=True)
        row.operator("assetloom.drape", icon="MOD_CLOTH")
        row.operator("assetloom.undrape", text="", icon="X")
        if dazdrape.moves(daztransfer.find_rig(context)):
            col.operator("assetloom.drape_all", icon="RENDER_ANIMATION")


class ASSETLOOM_PT_browser(bpy.types.Panel):
    bl_label = "AssetLoom"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AssetLoom"

    def draw(self, context):
        wm = context.window_manager
        lay = self.layout
        row = lay.row(align=True)
        row.prop(wm, "assetloom_search", text="", icon="VIEWZOOM")
        row.operator("assetloom.refresh", text="", icon="FILE_REFRESH")
        row = lay.row(align=True)
        row.prop(wm, "assetloom_type", expand=True)
        row = lay.row(align=True)
        row.prop(wm, "assetloom_library", text="")
        row.prop(wm, "assetloom_favorites", text="", icon="SOLO_ON")
        if wm.assetloom_type in ("ALL", "daz"):
            lay.prop(wm, "assetloom_category", text="")
        note = LIB.not_here(wm.assetloom_search)
        if note:
            for line in _wrap(note, 34):
                lay.label(text=line, icon="INFO")
        if LIB.error:
            box = lay.box()
            for line in _wrap(LIB.error, 34):
                box.label(text=line)
            box.label(text="Open the AssetLoom app and add a folder.")
            return
        res = LIB.results
        pages = max(1, (len(res) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(wm.assetloom_page, pages - 1)
        lay.label(text="Searching..." if FINDER.asked is not None else
                  "First %d assets, search for more" % LIB.MOST if len(res) == LIB.MOST else
                  "%d asset(s)" % len(res))
        grid = lay.grid_flow(row_major=True, columns=wm.assetloom_columns, even_columns=True)
        for a in res[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
            box = grid.box()
            col = box.column(align=True)
            icon = LIB.icon(a)
            if icon:
                col.template_icon(icon_value=icon, scale=5.0)
            elif a.get("no_picture"):
                col.label(text="18+", icon="HIDE_ON")
            col.label(text=a["name"][:28])
            if a.get("lacks"):
                col.label(text="%d file%s missing" % (a["lacks"], "" if a["lacks"] == 1 else "s"), icon="ERROR")
            self.draw_buttons(col, a)
        row = lay.row(align=True)
        sub = row.row(align=True)
        sub.enabled = page > 0
        sub.operator("assetloom.page", text="", icon="TRIA_LEFT").step = -1
        row.label(text="Page %d / %d" % (page + 1, pages))
        sub = row.row(align=True)
        sub.enabled = page < pages - 1
        sub.operator("assetloom.page", text="", icon="TRIA_RIGHT").step = 1
        row.prop(wm, "assetloom_columns", text="")

    @staticmethod
    def draw_buttons(col, a):
        kind = a["type"]
        if kind == "material":
            resl = core.resolutions(a)
            row = col.row(align=True)
            if resl:
                for r in resl[:4]:
                    op = row.operator("assetloom.apply_asset", text="Apply " + r)
                    op.asset_id, op.resolution = a["id"], r
            else:
                op = row.operator("assetloom.apply_asset", text="Apply", icon="MATERIAL")
                op.asset_id = a["id"]
        elif kind == "model":
            ext = os.path.splitext(core._pick_model_file(a))[1][1:].upper()
            op = col.operator("assetloom.apply_asset", text="Import " + ext, icon="IMPORT")
            op.asset_id = a["id"]
        elif kind == "hdri":
            op = col.operator("assetloom.apply_asset", text="Set World", icon="WORLD")
            op.asset_id = a["id"]
        elif kind == "daz":
            op = col.operator("assetloom.apply_asset", text="Import (Diffeomorphic)", icon="ARMATURE_DATA")
            op.asset_id = a["id"]


class ASSETLOOM_PT_status(bpy.types.Panel):
    bl_label = "Bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AssetLoom"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = prefs()
        col = self.layout.column()
        if p:
            col.prop(p, "listen", text="Listen for 'Send to Blender'")
        n = 0
        try:
            n = sum(1 for f in os.listdir(queue_dir()) if f.endswith(".json"))
        except OSError:
            pass
        col.label(text="Waiting: %d" % n)
        col.operator("assetloom.process_queue", icon="IMPORT")
        col.label(text="Imported this session: %d" % _state["count"])
        if _state["last"]:
            box = col.box()
            for line in _wrap(_state["last"], 32):
                box.label(text=line)
        col.operator("assetloom.open_queue", icon="FILE_FOLDER")
        col.label(text="Tip: drag tiles from AssetLoom")
        col.label(text="straight onto objects.")


def _wrap(text, width):
    words, line, out = text.split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        out.append(line)
    return out


class AssetLoomPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON
    listen: BoolProperty(name="Listen for assets", default=True)
    interval: FloatProperty(name="Check every (s)", default=1.0, min=0.25, max=30)
    home_dir: StringProperty(name="AssetLoom data folder", subtype="DIR_PATH", default="",
                             description="Leave empty for ~/.assetloom")
    mapping: EnumProperty(name="Default mapping", items=MAPPING_ITEMS, default="UV")
    displacement: EnumProperty(name="Default displacement", items=DISP_ITEMS, default="NORMAL")

    joints: BoolProperty(name="Load joint corrections with DAZ characters", default=True,
                         description="Elbows, knees and shoulders keep their shape in poses")

    def draw(self, context):
        for p in ("listen", "interval", "home_dir", "mapping", "displacement", "joints"):
            self.layout.prop(self, p)


CLASSES = (AssetLoomPreferences, ASSETLOOM_OT_drape, ASSETLOOM_OT_drape_all, ASSETLOOM_OT_undrape, ASSETLOOM_OT_drop, ASSETLOOM_FH_drop,
           ASSETLOOM_OT_apply, ASSETLOOM_OT_refresh, ASSETLOOM_OT_page, ASSETLOOM_OT_process,
           ASSETLOOM_OT_open_queue, ASSETLOOM_OT_daz_sliders, ASSETLOOM_PT_browser,
           ASSETLOOM_PT_character) + lighten.CLASSES + (ASSETLOOM_PT_status,)


def _first_refresh():
    try:
        _refresh()
    except Exception:
        traceback.print_exc()
    return None


def register():
    import bpy.utils.previews
    for c in CLASSES:
        bpy.utils.register_class(c)
    wm = bpy.types.WindowManager
    wm.assetloom_search = StringProperty(name="Search", update=_refresh,
                                         options={"TEXTEDIT_UPDATE"})
    wm.assetloom_type = EnumProperty(name="Type", update=_refresh, items=[
        ("ALL", "All", ""), ("material", "Materials", ""), ("model", "Models", ""),
        ("hdri", "HDRIs", ""), ("daz", "DAZ (Diffeomorphic)", "")])
    wm.assetloom_library = EnumProperty(name="Library", items=_library_items, update=_refresh)
    wm.assetloom_category = EnumProperty(name="Category", update=_refresh, items=[
        ("ALL", "All categories", "")] + [(k, label, "DAZ " + label.lower()) for k, label, _s in Library.CATEGORIES])
    wm.assetloom_favorites = BoolProperty(name="Favorites only", update=_refresh)
    wm.assetloom_page = IntProperty(default=0, min=0)
    wm.assetloom_columns = IntProperty(name="Columns", default=1, min=1, max=4)
    LIB.previews = bpy.utils.previews.new()
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=1.0, persistent=True)
    bpy.app.timers.register(_first_refresh, first_interval=0.5)


def unregister():
    import bpy.utils.previews
    for timer in (_timer, _show_found):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    FINDER.forget()
    if LIB.previews is not None:
        bpy.utils.previews.remove(LIB.previews)
        LIB.previews = None
    wm = bpy.types.WindowManager
    for p in ("assetloom_search", "assetloom_type", "assetloom_library", "assetloom_favorites", "assetloom_category",
              "assetloom_page", "assetloom_columns"):
        if hasattr(wm, p):
            delattr(wm, p)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
