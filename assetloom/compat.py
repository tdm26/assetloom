"""Verified DAZ compatibility: which morphs and modifications really fit a figure.

Nothing here decides from file or folder names. Every verdict comes from what the files
themselves say (see dazfile.py), checked against the selected figure's real data:

  morph         its ``parent`` URL is the figure, and its vertex count equals the figure's
  material      the surfaces it changes exist on the figure (and its geometry id matches)
  pose          the bones (and morph dials) it sets exist on the figure
  shape preset  every morph it dials is installed and attaches to the figure
  clothing/hair the item's skin joints are the figure's bones and it conforms to the
                figure; geografts must have the figure's vertex count
  any file      every file it references exists (else: "needs" with the missing files)

DAZ Studio and Blender can then confirm a verdict by really loading the file (see
compat_jobs.py); their answers are stored and shown as stronger evidence.

Each verdict also says how well it survives Diffeomorphic's transfer into Blender, based on
what Diffeomorphic 5 supports (shape keys, drivers, Iray materials, poses, actions) and on
what it doesn't (HD detail without the HD importer, dForce, strand hair, aniBlocks, scripts).

Run ``python -m assetloom.compat index`` to build the file index in the background.
"""
from __future__ import annotations

import os
import sys
import time
from functools import lru_cache

from . import dazfile, dazmeta
from .compat_store import CompatStore

RULES_VERSION = "1"

STATUS_LABELS = {
    "compatible": "Fully compatible",
    "needs_dependency": "Needs another product",
    "partial": "Partly supported",
    "not_transferable": "Can't transfer to Blender",
    "incompatible": "Not compatible",
}
TRANSFER_LABELS = {"full": "Transfers to Blender", "partial": "Partly transfers", "none": "Stays in DAZ"}

GROUPS = [
    ("Appearance and Materials", ["Skin textures and skin changes", "Makeup", "Eye color", "Eye details",
                                  "Materials and surface changes"]),
    ("Body and Character Morphs", ["Body shape changes", "Face morphs", "Head morphs", "Muscle and body details",
                                   "Height and proportions", "Character-specific morphs"]),
    ("Clothing and Accessories", ["Clothing", "Shoes and footwear", "Hair and hairstyles", "Accessories",
                                  "Clothing adjustments and fitting morphs"]),
    ("Facial Features", ["Teeth", "Tongue and mouth", "Eyes", "Facial expressions", "Lip and mouth adjustments"]),
    ("Animation and Movement", ["Emotes", "Poses", "Animations", "Facial animations", "Body movements"]),
]
GROUP_OF = {sub: g for g, subs in GROUPS for sub in subs}

EYE_SURFACES = {"irises", "iris", "pupils", "pupil", "sclera", "cornea", "eyemoisture", "eye moisture",
                "eyes", "eye_left", "eye_right", "eyesocket", "eye socket", "eye left", "eye right",
                "irises_l", "irises_r", "sclera_l", "sclera_r", "pupils_l", "pupils_r"}
EYE_COLOR_SURFACES = {"irises", "iris", "irises_l", "irises_r", "eyes", "eye_left", "eye_right"}
MOUTH_SURFACES = {"teeth", "gums", "mouth", "tongue", "mouth cavity", "mouthcavity", "inner mouth"}
SKIN_SURFACES = {"body", "head", "face", "torso", "arms", "legs", "lips", "ears", "fingernails", "toenails",
                 "legs_1001", "neck", "hips", "shoulders", "forearms", "hands", "feet", "nipples", "genitalia",
                 "eyesocket", "eyebrows"}
FACE_SURFACES = {"face", "lips", "head", "eyesocket", "eyelashes", "ears"}

# bones that only move the face (Genesis 3/8 and 9 names)
FACE_BONE_HINTS = ("brow", "eyelid", "lip", "cheek", "jaw", "tongue", "nostril", "nose", "eye", "teeth",
                   "mouth", "chin", "ear", "squint", "facs", "center_", "upperface", "lowerface")
HAND_BONE_HINTS = ("thumb", "index", "mid", "ring", "pinky", "carpal", "hand")


# ------------------------------------------------------------------ content roots
def content_roots(index=None, extra=()) -> list[str]:
    """DAZ content folders: the DAZ libraries in AssetLoom (main copies only) and the
    folders DAZ Studio itself uses."""
    roots, seen = [], set()

    def add(p):
        k = os.path.normcase(os.path.normpath(p))
        if p and k not in seen and os.path.isdir(p):
            seen.add(k)
            roots.append(os.path.normpath(p))
    if index is not None:
        try:
            for lib in index.libraries():
                keys = lib.keys()
                p = lib["path"]
                is_daz = (lib["kind"] if "kind" in keys else "") == "daz" or \
                    os.path.isdir(os.path.join(p, "data")) or os.path.isdir(os.path.join(p, "Runtime"))
                if not is_daz:
                    continue
                if "mirror_of" in keys and lib["mirror_of"]:
                    continue
                add(lib["path"])
        except Exception:
            pass
    for p in extra:
        add(p)
    if not roots:
        for p in dazmeta.find_daz_content_dirs():
            add(p)
    return roots


def _root_for(path: str, root: str) -> str:
    cp = dazmeta.connect_product(path)
    return cp[0] if cp else root


# ------------------------------------------------------------------ indexing
_SKIP_DIRS = {"textures", "geometries", "uv sets", "projection templates", "templates", "temp",
              "$recycle.bin", "system volume information", ".git", "__pycache__"}


def walk_daz_files(root: str):
    """(path, size, mtime) of .dsf files under data/ and of .duf files anywhere."""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        low = e.name.lower()
                        if low in _SKIP_DIRS and (os.path.basename(d).lower() == "runtime" or low.startswith(("$", "."))
                                                  or low in ("system volume information", "__pycache__")):
                            continue
                        stack.append(e.path)
                        continue
                    low = e.name.lower()
                    if low.endswith(".duf") or (low.endswith(".dsf") and "data" in e.path.lower()):
                        st = e.stat()
                        yield e.path, st.st_size, st.st_mtime
                except OSError:
                    continue


def index_roots(store: CompatStore, roots, progress=None, should_stop=None, batch: int = 400) -> dict:
    """Read every new or changed DAZ file under ``roots`` into the store. Unchanged files
    (same size and mtime) are skipped, deleted files are dropped. Returns counts."""
    stats = {"read": 0, "kept": 0, "dropped": 0, "errors": 0}
    store.set_env("progress", {"phase": "listing", "done": 0, "total": 0, "started": time.time()})
    for root in roots:
        known = store.known(root)
        seen = set()
        todo = []
        for path, size, mtime in walk_daz_files(root):
            seen.add(path)
            k = known.get(path)
            if k and k[0] == size and abs((k[1] or 0) - mtime) < 1e-3:
                stats["kept"] += 1
                continue
            todo.append((path, size, mtime))
        # data files first: figures and morphs are what presets are checked against
        todo.sort(key=lambda t: (0 if t[0].lower().endswith(".dsf") else 1, t[0]))
        gone = [p for p in known if p not in seen]
        if gone:
            store.drop_files(gone)
            stats["dropped"] += len(gone)
        rows = []
        total = len(todo)
        for i, (path, size, mtime) in enumerate(todo):
            if should_stop and should_stop():
                break
            try:
                facts = dazfile.read_any(path)
            except Exception as e:          # one odd file must never stop the index
                facts = {"kind": "error", "error": "%s: %s" % (type(e).__name__, e)}
            if facts.get("kind") == "error":
                stats["errors"] += 1
            r = _root_for(path, root)
            rows.append((path, root, dazfile.file_url(path, r), size, mtime, facts))
            stats["read"] += 1
            if len(rows) >= batch:
                store.put_files(rows)
                rows = []
                store.set_env("progress", {"phase": "reading", "root": root, "done": i + 1, "total": total})
                if progress:
                    progress(i + 1, total, root)
        if rows:
            store.put_files(rows)
    store.set_env("progress", {"phase": "done", "finished": time.time(), **stats})
    store.set_env("index_stamp", time.time())
    return stats


# ------------------------------------------------------------------ file lookup
class Resolver:
    """Finds the file behind a DAZ URL ('/runtime/textures/x.jpg') in the content roots,
    ignoring letter case like DAZ Studio does on Windows."""

    def __init__(self, roots, store: CompatStore | None = None):
        self.roots = list(roots)
        self.store = store
        self._listing: dict[str, dict[str, str]] = {}

    def _list(self, d: str) -> dict[str, str]:
        got = self._listing.get(d)
        if got is None:
            try:
                got = {n.lower(): n for n in os.listdir(d)}
            except OSError:
                got = {}
            self._listing[d] = got
        return got

    @lru_cache(maxsize=200000)
    def resolve(self, url: str) -> str | None:
        rel = (url or "").strip("/").replace("\\", "/")
        if not rel:
            return None
        if self.store is not None:
            for f in self.store.files_by_url("/" + rel.lower()):
                return f["path"]
        for root in self.roots:
            p = os.path.join(root, *rel.split("/"))
            if os.path.exists(p):
                return p
            cur = root
            for part in rel.split("/"):
                hit = self._list(cur).get(part.lower())
                if not hit:
                    cur = None
                    break
                cur = os.path.join(cur, hit)
            if cur and os.path.exists(cur):
                return cur
        return None

    def exists(self, url: str) -> bool:
        return self.resolve(url) is not None


# ------------------------------------------------------------------ categories (from DAZ's own fields)
def _has(text: str, *words) -> bool:
    return any(w in text for w in words)


def categorize_morph(m: dict, target: dict) -> str:
    """Category of a morph from its DAZ region, property group, label and target mesh."""
    if target.get("kind") == "figure" and target.get("is_follower"):
        return "Clothing adjustments and fitting morphs"
    gen = (target.get("generation") or "")
    group = (m.get("group") or "").lower()
    region = (m.get("region") or "").lower()
    label = (m.get("label") or m.get("id") or "").lower()
    pres = (m.get("presentation") or "").lower()
    text = " ".join((group, region, label))
    if gen.endswith("Mouth") or _has(region, "mouth", "teeth", "tongue") or _has(group, "/mouth", "teeth", "tongue"):
        if _has(text, "teeth", "tooth", "fang", "gum"):
            return "Teeth"
        if _has(text, "lip"):
            return "Lip and mouth adjustments"
        return "Tongue and mouth"
    if gen.endswith(("Eyes", "Eyelashes", "Tear")):
        return "Eyes"
    if _has(group, "expression", "pose controls", "facs", "viseme", "emotion") or pres == "modifier/pose" \
            and _has(text, "face", "head", "expression"):
        return "Facial expressions"
    if _has(group, "/people", "actor/", "/actor", "character") or _has(label, "character"):
        return "Character-specific morphs"
    if _has(text, "height", "scale", "proportion", "length", "tall", "short", "size"):
        return "Height and proportions"
    if _has(text, "muscle", "muscul", "defin", "bodybuilder", "fitness", "fat", "weight", "heavy", "thin",
            "belly", "vein", "abs", "pregnan", "emaciated", "voluptuous"):
        return "Muscle and body details"
    if _has(region, "eye") or _has(group, "/eyes") or _has(label, "iris", "pupil", "eyelid"):
        return "Eyes"
    if _has(region, "lip") or _has(label, "lip"):
        return "Lip and mouth adjustments"
    if _has(region, "nose", "cheek", "jaw", "chin", "brow", "ear", "forehead", "face", "lip") \
            or _has(group, "/face", "nose", "cheek", "jaw", "chin", "brow", "ears"):
        return "Face morphs"
    if _has(region, "head", "neck", "skull") or _has(group, "/head"):
        return "Head morphs"
    return "Body shape changes"


def categorize_material(f: dict, target: dict) -> str:
    if target.get("is_follower"):
        return "Materials and surface changes"
    surf = {s.lower() for s in f.get("surfaces") or []}
    if not surf:
        return "Materials and surface changes"
    if surf <= EYE_SURFACES:
        return "Eye color" if surf & EYE_COLOR_SURFACES else "Eye details"
    if surf <= MOUTH_SURFACES:
        return "Teeth" if surf & {"teeth", "gums"} and "tongue" not in surf else "Tongue and mouth"
    if f.get("layered_image") and surf <= FACE_SURFACES | {"lips"}:
        return "Makeup"
    if surf <= FACE_SURFACES | {"lips"} and len(surf) <= 3:
        return "Makeup"
    if surf & SKIN_SURFACES:
        return "Skin textures and skin changes"
    return "Materials and surface changes"


def _is_face_bone(b: str) -> bool:
    b = b.lower()
    return any(h in b for h in FACE_BONE_HINTS) and not any(h in b for h in ("shldr", "shoulder", "forearm"))


def categorize_pose(f: dict) -> str:
    bones = f.get("pose_bones") or []
    morphs = f.get("pose_morphs") or []
    face = [b for b in bones if _is_face_bone(b)]
    hands = [b for b in bones if any(h in b.lower() for h in HAND_BONE_HINTS)]
    body = [b for b in bones if b not in face and b not in hands]
    if face or morphs:      # an expression may also tilt the head and neck
        body = [b for b in body if not b.lower().startswith(("head", "neck"))]
    animated = f.get("keyframes", 0) > 1
    face_only = (face or morphs) and not body and not hands
    if animated:
        if face_only:
            return "Facial animations"
        if (face or morphs) and body:
            return "Emotes"
        return "Animations"
    if face_only:
        return "Facial expressions"
    if hands and not body:
        return "Body movements"
    if body and len(body) < 8:
        return "Body movements"
    return "Poses"


def categorize_wearable(content_type: str, dsx_category: str = "") -> str:
    t = (content_type or "").lower() + " " + (dsx_category or "").lower()
    if "hair" in t or "brow" in t or "beard" in t or "lash" in t:
        return "Hair and hairstyles"
    if "shoe" in t or "foot" in t or "boot" in t or "sock" in t:
        return "Shoes and footwear"
    if "accessor" in t or "jewel" in t or "attachment" in t or "prop" in t:
        return "Accessories"
    return "Clothing"


# ------------------------------------------------------------------ engine
def canon_of(fig: dict) -> str:
    return "%s#%s" % (fig.get("url", "").lower(), (fig.get("node_id") or "").lower())


class CompatEngine:
    def __init__(self, store: CompatStore, roots, env_stamp: str = "", row_meta=None):
        self.store = store
        self.roots = list(roots)
        self.resolver = Resolver(self.roots, store)
        self.env_stamp = env_stamp
        self.row_meta = row_meta          # optional: path -> library meta (DSX content type etc.)

    @property
    def stamp(self) -> str:
        return "rules%s|%s" % (RULES_VERSION, self.env_stamp)

    # -------------------------------------------------------- targets
    def figure_by_url(self, file_url: str) -> dict | None:
        for f in self.store.files_by_url(file_url.lower()):
            if f.get("kind") in ("figure", "prop"):
                return f
        return None

    def targets_for(self, path: str) -> tuple[list[dict], dict, str]:
        """The figure(s) a selected file stands for: (targets, facts of the file, message).
        targets[0] is the main figure; the rest are figures it loads with it (Genesis 9's
        separate mouth, eyes and lashes)."""
        targets, f, msg = self._targets_for(path)
        if targets and not targets[0].get("is_follower") and len(targets) == 1:
            targets += self._companions(targets[0])
        return targets, f, msg

    def _companions(self, main: dict) -> list[dict]:
        """Figures DAZ loads together with a base figure (Genesis 9's own mouth, eyes,
        lashes): found in the installed figure file that loads ``main`` first."""
        out = []
        mid = (main.get("node_id") or "").lower()
        for f in self.store.files_by_kind("figure", "character"):
            nodes = f.get("nodes") or []
            if not nodes or nodes[0].get("file") != main.get("url"):
                continue
            for n in nodes[1:]:
                if (n.get("conform_target") or "").lower() != mid:
                    continue
                fig = self.figure_by_url(n["file"])
                if fig and fig.get("generation"):
                    out.append(self._mark(dict(fig), False))
            if out:
                break
        return out

    def _targets_for(self, path: str) -> tuple[list[dict], dict, str]:
        f = self.store.file(path) or dazfile.read_any(path)
        kind = f.get("kind")
        if kind in ("figure", "prop") and path.lower().endswith(".dsf"):
            f.setdefault("url", dazfile.file_url(path, self._root_of(path)))
            return [self._mark(f, False)], f, ""
        if kind in ("figure", "character", "wearable", "prop", "scene", "subset") and f.get("nodes"):
            figs, main, seen = [], None, set()
            for n in f["nodes"]:
                fig = self.figure_by_url(n["file"])
                if not fig:
                    continue
                if n.get("node") and fig.get("node_id") and n["node"].lower() != fig["node_id"].lower():
                    continue            # a bone of the figure (DAZ lists every bone as a scene node)
                fig = dict(fig)
                follower = bool(n.get("conform_target"))
                if main is None:
                    main = fig
                    self._mark(fig, kind == "wearable", decided=True)
                elif not follower or n.get("conform_target", "").lower() == (main.get("node_id") or "").lower():
                    if not (fig.get("generation") or not follower):
                        continue
                    self._mark(fig, False, decided=True)
                else:
                    continue
                if fig["canon"] in seen:
                    continue
                seen.add(fig["canon"])
                figs.append(fig)
            if figs:
                return figs, f, ""
            missing = [n["file"] for n in f["nodes"]]
            return [], f, "The figure files this item loads are not installed or not indexed yet: " + \
                ", ".join(missing[:3])
        if kind in ("shape", "character") and f.get("modifiers"):
            for m in f["modifiers"]:
                mf = self.store.files_by_url(m["file"]) if m.get("file") else []
                for x in mf:
                    if x.get("parent"):
                        fig = self.figure_by_url(x["parent"].split("#")[0])
                        if fig:
                            return [self._mark(dict(fig), False)], f, ""
            return [], f, "None of the morphs this preset dials are installed, so its figure is unknown."
        return [], f, ("Select a figure, character, clothing or hair item to see what fits it "
                       "(this item is a %s)." % (kind or "file"))

    def _mark(self, fig: dict, follower: bool, decided: bool = False) -> dict:
        """A follower is clothing, hair or another item worn by a figure. Known base meshes
        (by vertex count) never are; for others the index decides: base figures carry many
        morphs from many products, worn items only a few fitting morphs."""
        fig["canon"] = canon_of(fig)
        if decided:                     # the .duf that loads it says (conform target or not)
            fig["is_follower"] = follower
        elif fig.get("generation"):
            fig["is_follower"] = False
        elif follower:
            fig["is_follower"] = True
        else:
            fig["is_follower"] = bool(fig.get("joints")) and len(self.store.morphs_for([fig["canon"]])) < 25
        return fig

    def _root_of(self, path: str) -> str:
        n = os.path.normcase(path)
        best = ""
        for r in self.roots:
            if n.startswith(os.path.normcase(r)) and len(r) > len(best):
                best = r
        return _root_for(path, best or os.path.dirname(path))

    # -------------------------------------------------------- evaluation
    def evaluate(self, targets: list[dict], selected: dict | None = None, use_cache: bool = True) -> list[dict]:
        if not targets:
            return []
        main = targets[0]
        key = main["canon"]
        if use_cache:
            cached = self.store.results(key, self.stamp)
            last = self.store.checked_at(key) or 0
            newest = self.store.get_env("index_stamp", 0) or 0
            if cached is not None and last >= newest:
                return self._with_verify(key, cached, selected)
        out = []
        out += self._morphs(targets)
        out += self._presets(targets)
        self.store.put_results(key, out, self.stamp)
        return self._with_verify(key, out, selected)

    def _missing(self, urls) -> list[str]:
        return [u for u in urls if u and not self.resolver.exists(u)]

    def _morphs(self, targets) -> list[dict]:
        by_canon = {t["canon"]: t for t in targets}
        out = []
        for m in self.store.morphs_for(list(by_canon)):
            t = by_canon.get(m.get("parent"))
            if not t:
                continue
            reasons, deps = [], []
            label = m.get("label") or m.get("id") or os.path.basename(m["path"])
            hidden = (not m.get("visible", True)) or "corrective" in (m.get("presentation") or "").lower()
            vc, tvc = m.get("vertex_count", -1), t.get("vertex_count", -1)
            status, transfer = "compatible", "full"
            if m.get("kind") == "morph" and vc not in (-1, 0, None) and tvc not in (-1, None) and vc != tvc:
                if m.get("hd"):
                    status, transfer = "partial", "partial"
                    reasons.append("Made for a %d-vertex mesh; %s has %d. Only the HD part may apply." % (vc, t["label"], tvc))
                else:
                    reasons.append("Vertex count %d doesn't match %s (%d): DAZ would refuse it." % (vc, t["label"], tvc))
                    status = "incompatible"
            else:
                if m.get("kind") == "morph":
                    reasons.append("Attaches to %s and was made for its %d vertices." % (t["label"], tvc))
                else:
                    reasons.append("Control dial on %s (drives other morphs or bones)." % t["label"])
            own = m["url"]
            fig_file = t.get("url", "")
            need = {r.split("#")[0] for r in (m.get("reads") or []) + (m.get("drives") or [])}
            need.discard("")
            need.discard(own)
            need.discard(fig_file)
            missing = self._missing(sorted(need))
            if missing and status != "incompatible":
                status = "needs_dependency"
                deps = missing
                reasons.append("Needs %d file(s) that aren't installed (another product)." % len(missing))
            if m.get("hd") and transfer == "full":
                transfer = "partial"
                reasons.append("Has HD detail: Blender gets the base shape; HD detail needs Diffeomorphic's HD morph import or normal maps.")
            if m.get("erc_bones"):
                reasons.append("Also moves bones (%s): Diffeomorphic adds ERC bones for this in Easy Import." %
                               ", ".join(m["erc_bones"][:3]))
            sub = categorize_morph(m, t)
            out.append({"path": m["path"], "status": status, "transfer": transfer, "group": GROUP_OF[sub], "sub": sub,
                        "label": label, "kind": "morph" if m.get("kind") == "morph" else "dial",
                        "evidence": "file", "reasons": reasons, "deps": deps, "hidden": hidden,
                        "id": m.get("id", ""), "target": t["canon"]})
        return out

    def _presets(self, targets) -> list[dict]:
        main = targets[0]
        surfaces = {s.lower() for t in targets for s in t.get("surfaces") or []}
        geos = {(t.get("geometry_id") or "").lower() for t in targets} - {""}
        bones = {b.lower() for t in targets for b in (t.get("bones") or [])}
        canons = {t["canon"] for t in targets}
        morph_ids = {m.get("id", "").lower() for m in self.store.morphs_for(list(canons))}
        out = []
        for f in self.store.files_by_kind("material", "pose", "animation", "shape", "character", "wearable", "figure"):
            if f["path"] == main.get("path"):
                continue
            k = f["kind"]
            r = None
            if k == "material":
                r = self._check_material(f, main, surfaces, geos)
            elif k in ("pose", "animation"):
                r = self._check_pose(f, main, bones, morph_ids)
            elif k in ("shape", "character"):
                r = self._check_shape(f, main, canons)
            elif k in ("wearable", "figure") and not main.get("is_follower"):
                r = self._check_wearable(f, main, bones)
            if r:
                out.append(r)
        return out

    def _label(self, f) -> str:
        return os.path.splitext(os.path.basename(f["path"]))[0]

    def _result(self, f, status, transfer, sub, reasons, deps=(), kind=None) -> dict:
        return {"path": f["path"], "status": status, "transfer": transfer, "group": GROUP_OF[sub], "sub": sub,
                "label": self._label(f), "kind": kind or f["kind"], "evidence": "file",
                "reasons": list(reasons), "deps": list(deps)}

    def _check_material(self, f, main, surfaces, geos):
        mine = {s.lower() for s in f.get("surfaces") or []}
        if not mine:
            return None
        fgeo = {g.lower() for g in f.get("geometries") or []}
        hit = mine & surfaces
        if fgeo and geos and not (fgeo & geos):
            return None                 # made for another mesh
        if not hit:
            return None
        if not fgeo and len(mine) < 2 and not (mine & (SKIN_SURFACES | EYE_SURFACES | MOUTH_SURFACES)):
            return None                 # one generic surface name ("Default") proves nothing
        reasons = []
        status, transfer = "compatible", "full"
        if hit == mine:
            reasons.append("All %d surfaces it changes exist on %s%s." % (
                len(mine), main["label"], " (same mesh id)" if fgeo & geos else ""))
        else:
            status = "partial"
            reasons.append("Changes %d of its %d surfaces on %s (missing: %s)." % (
                len(hit), len(mine), main["label"], ", ".join(sorted(mine - hit)[:4])))
        deps = self._missing(f.get("images") or [])
        deps += self._missing([u for u in f.get("refs") or [] if u.startswith("/data/") and "/uv sets/" in u])
        if deps:
            status = "needs_dependency"
            reasons.append("%d texture or UV file(s) it uses are missing." % len(deps))
        shaders = set(f.get("shaders") or [])
        if shaders - {"uber_iray", "pbrskin", "iray_uber", "daz_uber_iray", ""}:
            if any("shader" in s or "3delight" in s or "aoa" in s for s in shaders):
                transfer = "partial"
                reasons.append("Uses a 3Delight shader: Blender gets an approximation.")
            elif any("brick" in s for s in shaders):
                transfer = "partial"
                reasons.append("Uses a custom MDL shader brick: Diffeomorphic converts the main channels only.")
        if f.get("dforce"):
            transfer = "partial"
            reasons.append("Contains dForce settings, which don't transfer.")
        return self._result(f, status, transfer, categorize_material(f, main), reasons, deps)

    def _check_pose(self, f, main, bones, morph_ids):
        pb = {b.lower() for b in f.get("pose_bones") or []}
        pm = {m.lower() for m in f.get("pose_morphs") or []}
        if not pb and not pm:
            return None
        reasons, deps = [], []
        status = "compatible"
        if pb:
            cover = len(pb & bones) / len(pb)
            if cover < 0.5 or (len(pb) < 4 and cover < 1):
                return None
            if cover < 0.9:
                status = "partial"
                reasons.append("Sets %d of its %d bones on %s." % (len(pb & bones), len(pb), main["label"]))
            else:
                reasons.append("All %d bones it moves exist on %s." % (len(pb), main["label"]) if cover == 1 else
                               "%d of %d bones it moves exist on %s." % (len(pb & bones), len(pb), main["label"]))
        if pm:
            have = pm & morph_ids
            if not pb and not have:
                return None
            if have != pm:
                status = "needs_dependency"
                deps = sorted(pm - have)
                reasons.append("Uses %d morph dial(s) that aren't installed for this figure: %s." % (
                    len(deps), ", ".join(deps[:4])))
            else:
                reasons.append("All %d morph dials it sets are installed." % len(pm))
        transfer = "full"
        if (f.get("asset_type") or "") == "preset_puppeteer":
            transfer = "none"
            status = "not_transferable"
            reasons.append("Puppeteer presets work only inside DAZ Studio.")
        sub = categorize_pose(f)
        return self._result(f, status, transfer, sub, reasons, deps)

    def _check_shape(self, f, main, canons):
        mods = f.get("modifiers") or []
        if not mods:
            return None
        mine, other, missing = 0, 0, []
        for m in mods:
            if not m.get("file"):
                continue
            hits = self.store.files_by_url(m["file"])
            if not hits:
                if not self.resolver.exists(m["file"]):
                    missing.append(m["file"])
                continue
            par = hits[0].get("parent", "")
            if par in canons:
                mine += 1
            elif par:
                other += 1
        own_nodes = [n for n in f.get("nodes") or [] if n.get("file") == main.get("url", "")]
        if not mine and not own_nodes:
            return None
        if other > mine and not own_nodes:
            return None
        reasons = ["Dials %d morph(s) that attach to %s." % (mine, main["label"])] if mine else \
            ["Loads %s itself." % main["label"]]
        status = "compatible"
        if missing:
            status = "needs_dependency"
            reasons.append("%d morph file(s) it dials are not installed." % len(missing))
        img_missing = self._missing(f.get("images") or [])
        if img_missing:
            status = "needs_dependency"
            reasons.append("%d texture(s) it uses are missing." % len(img_missing))
        return self._result(f, status, "full", "Character-specific morphs", reasons, missing + img_missing,
                            kind="character" if f["kind"] == "character" else "shape")

    def _check_wearable(self, f, main, bones):
        nodes = [n for n in f.get("nodes") or [] if n.get("file")]
        if not nodes:
            return None
        n = nodes[0]
        fig = self.figure_by_url(n["file"])
        reasons, deps = [], []
        conform = (n.get("conform_target") or "").lower()
        main_id = (main.get("node_id") or "").lower()
        if fig is None:
            if conform and conform == main_id:
                return self._result(f, "needs_dependency", "full", categorize_wearable(n.get("content_type", "")),
                                    ["Conforms to %s, but its own figure file is missing." % main["label"]], [n["file"]],
                                    kind="wearable")
            return None
        if fig.get("path") == main.get("path"):
            return None
        joints = {j.lower() for j in (fig.get("joints") or fig.get("bones") or [])}
        cover = len(joints & bones) / len(joints) if joints else 0.0
        gvc = fig.get("graft_vertex_count")
        status, transfer = "compatible", "full"
        if gvc:
            if gvc != main.get("vertex_count"):
                return None
            status = transfer = "partial"
            reasons.append("Geograft made for %s's %d vertices: merge it with Diffeomorphic's Merge Geografts." %
                           (main["label"], gvc))
        elif conform == main_id and cover >= 0.8:
            reasons.append("Conforms to %s; %d of %d skin joints are its bones." % (main["label"], len(joints & bones), len(joints)))
        elif conform and cover >= 0.95 and len(joints) >= 3:
            reasons.append("Rigged to %s's bones (%d joints match)." % (main["label"], len(joints & bones)))
        else:
            return None
        if fig.get("kind") == "prop" and not conform:
            return None
        missing = self._missing([x["file"] for x in nodes[1:] if x.get("file")])
        missing += self._missing(f.get("images") or [])
        if missing:
            status = "needs_dependency"
            deps = missing
            reasons.append("%d file(s) it needs are missing." % len(missing))
        if f.get("dforce"):
            transfer = "partial"
            reasons.append("dForce cloth: shape transfers, the simulation doesn't (re-simulate in Blender).")
        if f.get("strand_hair"):
            transfer = "partial"
            reasons.append("Strand-based hair: Diffeomorphic makes particle hair or curves; look will differ.")
        ct = n.get("content_type") or fig.get("content_type") or ""
        if self.row_meta:
            meta = self.row_meta(f["path"]) or {}
            ct = ct or meta.get("content_type", "")
        return self._result(f, status, transfer, categorize_wearable(ct), reasons, deps, kind="wearable")

    # -------------------------------------------------------- what DAZ / Blender confirmed
    def _with_verify(self, key: str, results: list[dict], selected: dict | None) -> list[dict]:
        ver = self.store.verifications(key)
        char_files = set()
        if selected and selected.get("kind") == "character":
            char_files = {m.get("file") for m in selected.get("modifiers") or [] if m.get("file")}
        out = []
        for r in results:
            r = dict(r)
            v = ver.get(r["path"], {})
            d, b = v.get("daz"), v.get("blender")
            if d:
                if d["ok"]:
                    r["evidence"] = "daz"
                    r["reasons"] = r["reasons"] + ["DAZ Studio loaded it onto the figure."]
                else:
                    r["status"] = "incompatible" if "refus" in (d["message"] or "").lower() else r["status"]
                    r["reasons"] = r["reasons"] + ["DAZ Studio check failed: %s" % d["message"]]
            if b:
                if b["ok"]:
                    r["evidence"] = "blender"
                    r["reasons"] = r["reasons"] + ["Blender check passed: %s" % (b["message"] or "arrived intact")]
                else:
                    if r["transfer"] == "full":
                        r["transfer"] = "partial"
                    r["reasons"] = r["reasons"] + ["Blender check failed: %s" % b["message"]]
                if self.env_stamp and b.get("stamp") and b["stamp"] != self.stamp:
                    r["reasons"].append("(Checked with older program versions; recheck to confirm.)")
            if char_files and r.get("kind") in ("morph", "dial"):
                url = dazfile.file_url(r["path"], self._root_of(r["path"]))
                if url in char_files:
                    r["sub"], r["group"] = "Character-specific morphs", GROUP_OF["Character-specific morphs"]
            if r["transfer"] == "none" and r["status"] == "compatible":
                r["status"] = "not_transferable"
            out.append(r)
        return out


def summarize(results: list[dict], include=("compatible", "needs_dependency", "partial", "not_transferable"),
              show_hidden: bool = False) -> dict:
    """group -> sub -> [results], only the statuses in ``include``."""
    tree: dict[str, dict[str, list]] = {g: {s: [] for s in subs} for g, subs in GROUPS}
    for r in results:
        if r["status"] not in include:
            continue
        if r.get("hidden") and not show_hidden:
            continue
        tree.setdefault(r["group"], {}).setdefault(r["sub"], []).append(r)
    for g in tree.values():
        for lst in g.values():
            lst.sort(key=lambda r: r["label"].lower())
    return tree


# ------------------------------------------------------------------ command line (background process)
def main(argv=None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python -m assetloom.compat")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("index", help="read new and changed DAZ files into the compatibility database")
    p.add_argument("roots", nargs="*")
    p.add_argument("--db")
    q = sub.add_parser("check", help="print what fits a figure / character / clothing file")
    q.add_argument("path")
    q.add_argument("--db")
    q.add_argument("roots", nargs="*")
    a = ap.parse_args(argv)
    store = CompatStore(a.db)
    if a.cmd == "index":
        roots = a.roots
        if not roots:
            try:
                from .db import Index
                from . import config
                roots = content_roots(Index(config.DB_PATH))
            except Exception:
                roots = content_roots()
        stop_file = os.path.join(os.path.dirname(store.path), "compat.stop")
        if os.path.exists(stop_file):
            os.remove(stop_file)
        store.set_env("indexer_pid", os.getpid())
        stats = index_roots(store, roots, should_stop=lambda: os.path.exists(stop_file))
        store.set_env("indexer_pid", 0)
        print(json.dumps(stats))
        return 0
    if a.cmd == "check":
        eng = CompatEngine(store, a.roots or content_roots())
        targets, facts, msg = eng.targets_for(a.path)
        if not targets:
            print(msg)
            return 1
        for r in eng.evaluate(targets, facts, use_cache=False):
            print("%-18s %-8s %-40s %s" % (r["status"], r["transfer"], r["sub"], r["label"]))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
