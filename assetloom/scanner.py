"""Walk library folders and group loose files into assets.

An *asset* is what the user sees as one tile: a PBR material (several maps),
a model (one or more formats of the same mesh plus its textures), an HDRI, or a
DAZ Studio content file (.duf) with its thumbnail.
"""
from __future__ import annotations

import hashlib
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import classify as C

# folders a repair tool or the user parked on purpose: "_CodexDisabled", "_backup", "_old"
_PARKED = re.compile(r"^[_!~].*(disabled|quarantin|backup|trash)|^_(old|bak|backup|disabled)$")
SKIP_DIRS = {".git", ".svn", "__pycache__", "node_modules", "$recycle.bin", ".trash",
             "system volume information", ".assetloom"}
DAZ_ROOT_MARKERS = {"runtime", "people", "props", "environments", "light presets",
                    "render presets", "scenes", "camera presets", "shader presets"}
RUNTIME_SUPPORT = {"textures", "support", "geometries", "weblinks", "templates"}
TEXTURE_SUBDIRS = {"textures", "texture", "tex", "maps", "images", "materials", "sourceimages"}


def item_id(primary: str) -> str:
    """The id of the item with this main file."""
    return hashlib.sha1(os.path.normcase(primary).encode("utf-8")).hexdigest()[:16]


@dataclass
class Asset:
    type: str                      # material | model | hdri | image | daz | poser
    name: str
    root: str                      # library root this was found under
    dir: str
    primary: str                   # main file (model file, .duf, .hdr, basecolor map...)
    files: list[str] = field(default_factory=list)
    maps: dict[str, str] = field(default_factory=dict)
    formats: list[str] = field(default_factory=list)
    preview: str | None = None
    subtype: str = ""
    resolution: str = ""
    meta: dict = field(default_factory=dict)
    # path -> (size, mtime) gathered during the directory walk, so we never
    # stat files one by one (slow on network drives)
    stats: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def id(self) -> str:
        return item_id(self.primary)

    def _stat(self, f: str) -> tuple[int, float]:
        st = self.stats.get(f)
        if st is None:
            try:
                o = os.stat(f)
                st = (o.st_size, o.st_mtime)
            except OSError:
                st = (0, 0.0)
        return st

    @property
    def size(self) -> int:
        return sum(self._stat(f)[0] for f in self.files)

    @property
    def mtime(self) -> float:
        return max((self._stat(f)[1] for f in self.files), default=0.0)

    @property
    def exts(self) -> list[str]:
        out = set()
        for f in self.files:
            i = f.rfind(".")
            plain = i > max(f.rfind("/"), f.rfind("\\")) + 1
            out.add((f[i:] if plain else os.path.splitext(f)[1]).lower())
        return sorted(out)


def _pretty(name: str) -> str:
    name = name.replace("_", " ").replace("-", " ").strip()
    return " ".join(w if w.isupper() and len(w) > 1 else w[:1].upper() + w[1:]
                    for w in name.split()) or "Untitled"


def is_network_path(path: str) -> bool:
    """UNC paths and mapped network drives (Windows), or common NAS mounts."""
    p = path.replace("/", "\\")
    if p.startswith("\\\\"):
        return True
    if os.name == "nt" and len(path) >= 2 and path[1] == ":":
        try:
            import ctypes
            return ctypes.windll.kernel32.GetDriveTypeW(path[:2] + "\\") == 4  # DRIVE_REMOTE
        except Exception:
            return False
    return path.startswith(("/mnt/", "/Volumes/", "/media/", "/net/"))


# DAZ content libraries met during a walk (folders holding Runtime + data/People/...)
DAZ_LIBRARY_ROOTS: set[str] = set()


def _in_daz_library(d: str) -> bool:
    """True when d is a DAZ content library found by the walk, or inside one."""
    k = os.path.normcase(d)
    for r in DAZ_LIBRARY_ROOTS:
        if k == r or k.startswith(r + os.sep) or k.startswith(r + "/"):
            return True
    return False


UNREAD: list[str] = []          # folders that the scan which runs now could not open


def gone_away(root: str) -> bool:
    """Is a library's folder out of reach, or empty because its drive is not there?"""
    try:
        with os.scandir(root) as it:
            return next(it, None) is None
    except OSError:
        return True


def _list_dir(d: str, include_dsf: bool):
    """One directory listing: files with (size, mtime) from the listing itself."""
    files, stats, subdirs = [], {}, []
    try:
        with os.scandir(d) as it:
            entries = list(it)
    except OSError:
        UNREAD.append(d)
        return d, files, stats, subdirs
    daz_root = None
    lows = {x.name.lower() for x in entries}
    if "runtime" in lows and lows & {"data", "people", "props", "environments"}:
        DAZ_LIBRARY_ROOTS.add(os.path.normcase(d))
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False):
                low = e.name.lower()
                if low in SKIP_DIRS or low.startswith(".") or _PARKED.match(low):
                    continue
                if low == "data" and not include_dsf:
                    if daz_root is None:
                        names = {x.name.lower() for x in entries}
                        daz_root = bool(names & DAZ_ROOT_MARKERS)
                    if daz_root:
                        # data/ holds .dsf support files, except data/cloud/ where
                        # Daz Connect installs whole products (data/cloud/1_<sku>/People/...)
                        cloud = os.path.join(e.path, "cloud")
                        if os.path.isdir(cloud):
                            subdirs.append(cloud)
                        continue
                if not include_dsf and os.path.basename(d).lower() == "runtime" and \
                        (low in RUNTIME_SUPPORT or (_in_daz_library(d) and low != "libraries")):
                    # Runtime/Textures, Runtime/<vendor>... hold textures that belong to
                    # the .duf files; only the Poser Runtime/Libraries is content
                    continue
                subdirs.append(e.path)
            elif e.is_file():
                files.append(e.name)
                st = e.stat()  # free on Windows: comes from the directory listing
                stats[e.path] = (st.st_size, st.st_mtime)
        except OSError:
            continue
    return d, files, stats, subdirs


def walk(root: str, include_dsf: bool = False,
         progress: Callable[[str], None] | None = None,
         cancelled: Callable[[], bool] | None = None,
         stats_out: dict | None = None,
         workers: int | None = None) -> Iterable[tuple[str, list[str]]]:
    """Yield (directory, [file names]) pairs below root, skipping junk and DAZ data/.

    Directories are listed in parallel. On network drives each listing is a
    round trip, so running many at once makes scans several times faster.
    """
    from concurrent.futures import ThreadPoolExecutor
    if workers is None:
        workers = 16 if is_network_path(root) else 4
    todo = [root]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while todo:                  # in batches: waiting on tens of thousands of jobs at once is slow by itself
            some, todo = todo[:workers * 16], todo[workers * 16:]
            for d, files, stats, subdirs in pool.map(lambda x: _list_dir(x, include_dsf), some):
                if cancelled and cancelled():
                    return
                if progress:
                    progress(d)
                if stats_out is not None:
                    stats_out.update(stats)
                yield d, files
                todo.extend(subdirs)


def _looks_like_daz_root(d: str) -> bool:
    try:
        names = {n.lower() for n in os.listdir(d)}
    except OSError:
        return False
    return bool(names & {"runtime", "people", "props", "environments", "light presets",
                         "render presets", "scenes", "camera presets", "shader presets"})


_DOC_DIR = re.compile(r"(?i)/(docs?|documentation|manuals?|help|html|api|sdk|[^/]* sdk)/")
_CLIP_WORDS = re.compile(r"(?i)[\s_\-.]*(preview|promo|turntable|animation|anim|clip|video|demo)\d*$")
# Raised when a new version reads a library differently (new pictures, names, groups):
# the app then rescans once by itself after the update.
SCAN_REV = 14

_DUP_RE = re.compile(r"\s*\(\d+\)\s*$")


def _splitext(n: str) -> tuple[str, str]:
    """os.path.splitext for a bare file name, which is asked millions of times in a large library."""
    i = n.rfind(".")
    return (n[:i], n[i:]) if i > 0 and n[0] != "." else os.path.splitext(n)


def group_directory(d: str, names: list[str], root: str,
                    duf_reader: Callable[[str], dict] = C.read_duf_info,
                    include_dsf: bool = False) -> list[Asset]:
    """Group the files of a single directory into assets."""
    assets: list[Asset] = []
    at = os.path.join(d, "").__add__            # the path of a file in it
    used: set[str] = set()
    by_ext: dict[str, list[str]] = defaultdict(list)
    for n in names:
        by_ext[_splitext(n)[1].lower()].append(n)
    lower_names = {n.lower(): n for n in names}

    # ---- DAZ .duf: one asset each, thumbnail next to it
    for n in sorted(by_ext.get(".duf", [])):
        p = at(n)
        stem = n[:-4]
        thumb = None
        pics = []
        # the large tooltip picture first; every sibling picture belongs to the .duf
        for cand in (stem + ".tip.png", n + ".tip.png", n + ".png", stem + ".png", stem + ".jpg",
                     n + ".jpg"):
            real = lower_names.get(cand.lower())
            if real and real not in used:
                pics.append(at(real))
                used.add(real)
        copy_of = None
        if not pics:
            # "Name (2).duf" copies and names with stray spaces borrow the original's picture
            base = _DUP_RE.sub("", stem).strip()
            if base != stem and _DUP_RE.search(stem) and (base + ".duf").lower() in lower_names:
                copy_of = at(lower_names[(base + ".duf").lower()])
            if base != stem:
                for cand in (base + ".tip.png", base + ".duf.tip.png", base + ".duf.png",
                             base + ".png", base + ".jpg"):
                    real = lower_names.get(cand.lower())
                    if real:
                        pics.append(at(real))
                        break
        if pics:
            thumb = pics[0]
        info = duf_reader(p)
        a = Asset(type="daz", name=_pretty(stem), root=root, dir=d, primary=p,
                  files=[p] + pics, preview=thumb,
                  subtype=C.daz_category(p, info.get("type")), meta=info)
        a.formats = [".duf"]
        if copy_of:                 # a Windows "copy (2)" of the file next to it
            a.meta = dict(a.meta, copy_of=copy_of)
        assets.append(a)
        used.add(n)
    for n in sorted(by_ext.get(".dsf", []) if include_dsf else []):
        p = at(n)
        assets.append(Asset(type="daz", name=_pretty(n[:-4]), root=root, dir=d, primary=p,
                            files=[p], subtype="Support File", formats=[".dsf"]))
        used.add(n)

    # ---- Poser content
    # "Runtime/Libraries/!DAZ" holds the morph data Poser-era figures load by themselves
    # (thousands of files per figure, no pictures): support files, not content
    low_d = d.replace("\\", "/").lower() + "/"
    poser_support = not include_dsf and "/runtime/libraries/!daz" in low_d
    if not poser_support and not include_dsf and "/runtime/libraries/!" in low_d:
        # other vendors use the same "!Name" convention for morph data (InjDeltas...):
        # a folder of those has no pictures at all
        poser_support = not any(n.lower().endswith((".png", ".jpg", ".rsr")) for n in names)
    for ext in C.POSER_EXTS:
        for n in by_ext.get(ext, []):
            if poser_support:
                used.add(n)
                continue
            p = at(n)
            stem = n[: -len(ext)]
            thumb = None
            base = _DUP_RE.sub("", stem).strip()      # "Pose (2).pz2" borrows "Pose.png"
            # ".rsr" is the Poser 4 thumbnail: used when there is no .png
            for cand in (stem + ".png", stem + ".jpg") + \
                    ((base + ".png", base + ".jpg") if base != stem else ()) + (stem + ".rsr",) + \
                    ((base + ".rsr",) if base != stem else ()):
                real = lower_names.get(cand.lower())
                if real and thumb is None:
                    thumb = at(real)
                    used.add(real)
            pa = Asset(type="poser", name=_pretty(stem), root=root, dir=d, primary=p,
                       files=[p] + ([thumb] if thumb else []), preview=thumb,
                       subtype=ext[1:].upper(), formats=[ext])
            if base != stem and (base + ext).lower() in lower_names:
                pa.meta["copy_of"] = at(lower_names[(base + ext).lower()])
            assets.append(pa)
            used.add(n)

    has_daz_content = bool(assets)

    # ---- Models: same stem in several formats = one asset
    model_groups: dict[str, list[str]] = defaultdict(list)
    for ext in C.MODEL_EXTS:
        for n in by_ext.get(ext, []):
            stem = _splitext(n)[0]
            key = " ".join(t for t in C.tokens(stem) if not C.RES_RE.match(t)
                           and not t.startswith("lod"))
            model_groups[key or stem.lower()].append(n)
    format_rank = [".blend", ".fbx", ".glb", ".gltf", ".usd", ".usdc", ".usdz", ".usda",
                   ".obj", ".abc", ".dae", ".ply", ".stl", ".3ds", ".x3d"]
    model_assets: list[Asset] = []
    for key, members in model_groups.items():
        members.sort(key=lambda n: format_rank.index(_splitext(n)[1].lower())
                     if _splitext(n)[1].lower() in format_rank else 99)
        files = [at(n) for n in members]
        # sidecar .mtl / .bin files
        for n in members:
            stem = _splitext(n)[0]
            for side in (".mtl", ".bin"):
                real = lower_names.get((stem + side).lower())
                if real and at(real) not in files:
                    files.append(at(real))
                    used.add(real)
        a = Asset(type="model", name=_pretty(_splitext(members[0])[0]), root=root,
                  dir=d, primary=files[0], files=files,
                  formats=sorted({_splitext(n)[1].lower() for n in members}))
        used.update(members)
        model_assets.append(a)
    assets.extend(model_assets)

    # ---- Images: texture maps, HDRIs, previews
    # key -> resolution -> map type -> file name
    mat_res: dict[str, dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    mat_extra: dict[str, list[str]] = defaultdict(list)
    previews: list[str] = []
    hdris: list[str] = []
    plain: list[str] = []
    flat_exr: list[str] = []           # textures saved as .exr, no surroundings to light a scene with
    # inside a DAZ content library, and next to .duf / Poser files, pictures are
    # thumbnails, promos and textures of that content: never materials of their own
    daz_pictures = not include_dsf and (has_daz_content or _in_daz_library(d))
    for n in names:
        if n in used:
            continue
        ext = _splitext(n)[1].lower()
        stem = _splitext(n)[0]
        if ext == ".hdr":
            hdris.append(n)
            continue
        if ext not in C.IMAGE_EXTS:
            continue
        if daz_pictures and ext != ".exr":
            continue
        map_type, key = C.detect_map(stem)
        if C.is_preview_name(stem) and not (map_type and map_type in C.STRONG_PREVIEW_SAFE):
            previews.append(n)
            continue
        if map_type:
            res = C.size_tag(stem) or ""
            slot = mat_res[key][res]
            if map_type in slot:
                cur = slot[map_type]
                # Blender wants OpenGL normals: prefer NormalGL over NormalDX
                if map_type == "normal" and C.is_directx_normal(cur) and not C.is_directx_normal(n):
                    slot[map_type] = n
                    mat_extra[key].append(cur)
                else:
                    mat_extra[key].append(n)      # second variant of the map (format, DX...)
            else:
                slot[map_type] = n
        elif ext == ".exr":
            (flat_exr if C.not_a_panorama(at(n)) else hdris).append(n)
        else:
            plain.append(n)
    mat_groups: dict[str, dict[str, str]] = {}
    mat_resolutions: dict[str, dict[str, dict[str, str]]] = {}
    for key, by_res in mat_res.items():
        # the default set: 2K if there is one, else the closest smaller, else the smallest
        order = sorted(by_res, key=_res_value)
        pick = None
        for r in order:
            if _res_value(r) <= 2048:
                pick = r
        if pick is None:
            pick = order[0]
        mat_groups[key] = dict(by_res[pick])
        if len(by_res) > 1:
            mat_resolutions[key] = {r: dict(by_res[r]) for r in order}
            for r in order:
                if r != pick:
                    mat_extra[key].extend(by_res[r].values())

    # HDRIs: tonemapped preview = plain image with the same key
    plain_by_key = {C.detect_map(_splitext(n)[0])[1]: n for n in plain}
    for n in sorted(hdris):
        p = at(n)
        stem = _splitext(n)[0]
        key = C.detect_map(stem)[1]
        prev = plain_by_key.pop(key, None)
        files = [p]
        if prev:
            files.append(at(prev))
            plain.remove(prev)
        a = Asset(type="hdri", name=_pretty(key or stem), root=root, dir=d, primary=p,
                  files=files, preview=at(prev) if prev else None,
                  resolution=C.size_tag(stem) or "", formats=[_splitext(n)[1].lower()])
        assets.append(a)

    # Materials: need a colour map or at least two maps
    mat_assets: list[Asset] = []
    loose_maps: list[str] = []
    for key, maps in mat_groups.items():
        if len(maps) < 2 and "basecolor" not in maps and "normal" not in maps:
            # a lone roughness/ao map is not a material; it is listed as an image
            loose_maps.extend(maps.values())
            loose_maps.extend(mat_extra.get(key, []))
            continue
        primary_name = maps.get("basecolor") or maps.get("normal") or next(iter(maps.values()))
        files = [at(n) for n in maps.values()]
        files += [at(n) for n in mat_extra.get(key, [])]
        resmaps = mat_resolutions.get(key)
        res_label = ", ".join(r for r in resmaps if r) if resmaps else (C.size_tag(primary_name) or "")
        a = Asset(type="material", name=_pretty(key or _splitext(primary_name)[0]),
                  root=root, dir=d, primary=at(primary_name), files=files,
                  maps={m: at(n) for m, n in maps.items()},
                  resolution=res_label,
                  formats=sorted({_splitext(n)[1].lower() for n in maps.values()}))
        if resmaps:
            a.meta["res_maps"] = {r or "default": {m: at(n) for m, n in mm.items()}
                                  for r, mm in resmaps.items()}
        mat_assets.append(a)

    # Previews: match by key, otherwise to the only asset in the folder
    for n in previews:
        p = at(n)
        pkey = " ".join(t for t in C.tokens(_splitext(n)[0])
                        if t.rstrip("0123456789") not in C.PREVIEW_WORDS
                        and not C.RES_RE.match(t))
        target = None
        for a in model_assets + mat_assets + [x for x in assets if x.type == "hdri"]:
            akey = " ".join(t for t in C.tokens(a.name) if not C.RES_RE.match(t))
            if pkey and (pkey == akey or pkey in akey or akey in pkey):
                target = a
                break
        candidates = model_assets + mat_assets
        if target is None and len(candidates) == 1:
            target = candidates[0]
        if target is not None and target.preview is None:
            target.preview = p
            target.files.append(p)

    # One model + materials in the same folder: the textures belong to the model
    # (only sets whose name matches the model, or a lone set next to a lone model;
    # a Downloads folder full of unrelated materials must stay as separate assets)
    if len(model_assets) == 1 and mat_assets:
        m = model_assets[0]
        mkey = set(C.tokens(m.name))
        owned = [x for x in mat_assets if mkey & set(C.tokens(x.name))]
        if not owned and len(mat_assets) == 1:
            owned = list(mat_assets)
        for mat in owned:
            m.files.extend(f for f in mat.files if f not in m.files)
            if not m.maps:
                m.maps = dict(mat.maps)
            m.meta.setdefault("materials", []).append({"name": mat.name, "maps": mat.maps})
        mat_assets = [x for x in mat_assets if x not in owned]
    assets.extend(mat_assets)

    # ---- Clips: a video named like an asset is that asset's preview clip
    # ("Walk Cycle.duf" + "Walk Cycle.mp4"); any other video is an asset of its own.
    moving = by_ext.keys() & (C.VIDEO_EXTS | C.ANIM_EXTS)
    clips = [n for n in names if _splitext(n)[1].lower() in moving] if moving else []
    if clips and _DOC_DIR.search(d.replace("\\", "/") + "/"):
        # little animations that illustrate a manual ("SDK/docs/qt/images/flickable.gif")
        clips = [n for n in clips if _splitext(n)[1].lower() not in C.ANIM_EXTS]
    if clips:
        by_stem = {os.path.splitext(os.path.basename(a.primary))[0].lower(): a for a in assets}
        only = assets[0] if len(assets) == 1 else None
        for n in sorted(clips):
            p = at(n)
            stem, ext = _splitext(n)
            key = _CLIP_WORDS.sub("", stem).strip(" _-.").lower()
            owner = by_stem.get(stem.lower()) or by_stem.get(key)
            if owner is None and only is not None and (key != stem.lower() or len(clips) == 1) \
                    and only.type != "video":
                owner = only            # "preview.mp4" beside a single asset
            if owner is not None and not owner.meta.get("clip"):
                owner.meta["clip"] = p
                owner.files.append(p)
                continue
            assets.append(Asset(type="video", name=_pretty(stem), root=root, dir=d, primary=p,
                                files=[p], subtype="Animated image" if ext.lower() in C.ANIM_EXTS else "Clip",
                                formats=[ext.lower()]))

    # Loose images (a single map, a decal, a reference photo) are assets too, unless
    # the folder is DAZ / Poser content, where pictures are thumbnails and textures
    # that belong to the .duf files.
    if not any(a.type in ("daz", "poser") for a in assets) and not _is_daz_dir(d):
        for n in sorted(plain + loose_maps):
            p = at(n)
            stem, ext = _splitext(n)
            assets.append(Asset(type="image", name=_pretty(stem), root=root, dir=d, primary=p,
                                files=[p], preview=p, subtype=(C.detect_map(stem)[0] or ""),
                                resolution=C.size_tag(stem) or "", formats=[ext.lower()]))
    for n in sorted(flat_exr):
        stem = _splitext(n)[0]
        assets.append(Asset(type="image", name=_pretty(stem), root=root, dir=d, primary=at(n), files=[at(n)],
                            preview=at(n), resolution=C.size_tag(stem) or "", formats=[".exr"]))
    return assets


def _res_value(tag: str) -> int:
    """'2K' -> 2048, '' -> 0 (unknown sorts first)."""
    t = (tag or "").upper()
    if t.endswith("K") and t[:-1].isdigit():
        return int(t[:-1]) * 1024
    return 0


def _is_daz_dir(d: str) -> bool:
    parts = {p.lower() for p in d.replace("\\", "/").split("/")}
    return bool(parts & ({"runtime", "data", "scripts"} | DAZ_ROOT_MARKERS))


_FIGURE_WORDS = re.compile(r"\b(?:for\s+)?(?:genesis\s*\d(?:\.\d)?|gf?\d(?:\.\d)?)(?:\s*(?:fe)?males?\b|[fm]\b|\b)", re.I)


def plain_name(name: str) -> str:
    """The same for "Flat Sandals G8F" and "Flat Sandals for Genesis 9"."""
    return re.sub(r"[\W_]+", "", _FIGURE_WORDS.sub(" ", name.replace("_", " "))).lower()


def name_made_for(out: list) -> None:
    """Give each preset the name of the item it was made for (``fits_name``).

    Several files can carry the same item id (the item and presets saved with it).
    The item itself is the one that is not a preset; ties go to the shortest name,
    so the answer is the same on every scan whatever order the folders came in.

    Makers sell one product for several figures and often write the Genesis 8 item in the product
    file of the Genesis 9 materials too. Then the item of the same name for the preset's own figure
    is meant; ``fits_path`` says where it is."""
    from .bases import NOT_LOADERS
    from .dazmeta import figure_key, same_figure
    item_names: dict[str, tuple] = {}
    twins: dict[tuple, list] = {}
    for a in out:
        iid = a.meta.get("item_id")
        if iid:
            rank = (str(a.meta.get("content_type", "")).lower().startswith("preset"),
                    len(a.name), a.name.lower(), a.primary.lower())
            if iid not in item_names or rank < item_names[iid][0]:
                item_names[iid] = (rank, a)
        if a.type == "daz" and a.meta.get("product") and a.subtype not in NOT_LOADERS and figure_key(a.meta)[0]:
            twins.setdefault((a.meta["product"], plain_name(a.name)), []).append(a)
    for a in out:
        a.meta.pop("fits_path", None)
        fits = a.meta.get("fits_item")
        if fits not in item_names:
            continue
        item = item_names[fits][1]
        mine, its = figure_key(a.meta), figure_key(item.meta)
        if mine[0] and its[0] and not same_figure(mine, its):
            own = [t for t in twins.get((a.meta.get("product"), plain_name(item.name)), ())
                   if t is not a and t.subtype == item.subtype and same_figure(mine, figure_key(t.meta))]
            if own:
                item = min(own, key=lambda t: (len(t.name), t.name.lower(), t.primary.lower()))
                a.meta["fits_path"] = item.primary
        if item is not a and item.primary != a.primary:
            a.meta["fits_name"] = item.name


def _name_after_owner(out: list, root: str) -> None:
    """"01" in "Hx Shorts 3 G8/Materials" is called "Hx Shorts 3 G8 01" (see naming.py)."""
    from . import dazmeta, naming
    below: dict[str, list[str]] = {}
    tops: dict[str, str] = {}
    known: dict[str, frozenset] = {}

    def makers(top: str) -> frozenset:
        """The folders in data/ carry the makers' names."""
        if top not in known:
            try:
                known[top] = frozenset(n.lower() for n in os.listdir(os.path.join(top, "data")))
            except OSError:
                known[top] = frozenset()
        return known[top]

    items = [a for a in out if a.type in ("daz", "poser")]
    for a in items:
        if a.dir not in below:
            top = tops[a.dir] = dazmeta.daz_root_of(a.primary, root)
            below[a.dir] = [x for x in a.dir[len(top):].replace("\\", "/").split("/") if x]
    people = {d: makers(top) | makers(root) for d, top in tops.items()}
    everyone = frozenset().union(*set(people.values()))
    common = naming.common_folders({tuple(x) for x in below.values()}, everyone)
    known = naming.common_names((a.name, naming.owner(tuple(below[a.dir]), people[a.dir], common)) for a in items)
    taken = {(a.dir, a.name.lower()) for a in out}
    for a in items:
        if naming.names_a_figure(a.name) and not re.search(r"Preset|Image|Pose|Shader", a.subtype or ""):
            continue
        name = naming.full_name(a.name, below[a.dir], a.meta.get("fits_name") or "",
                                "" if a.meta.get("product_guess") else a.meta.get("product") or "",
                                people[a.dir], bool(re.search(r"Preset|Image|Pose|Shader", a.subtype or "")), common, known)
        if name.lower() != a.name.lower():
            if (a.dir, name.lower()) in taken:   # "Night Shorts" is there too, next to "Shorts"
                name += " " + a.name
            a.meta["own_name"], a.name = a.name, name


EARLY_FOLDERS = 400      # with more changed folders the first look takes about as long as the whole scan


def scan_root(root: str, include_dsf: bool = False,
              progress: Callable[[str], None] | None = None,
              cancelled: Callable[[], bool] | None = None,
              duf_reader: Callable[[str], dict] = C.read_duf_info,
              listing=None, named: Iterable[str] = (), dsx_cache=None,
              early: Callable[[list[Asset]], None] | None = None) -> list[Asset] | None:
    """All assets below root. With ``listing`` (see listing.py) only folders that changed since it
    was made, and those in ``named``, are opened; None when nothing changed at all. ``early`` gets what is in
    the changed folders before the whole library is gone through, with names and products that may still change."""
    root = os.path.abspath(root)
    out: list[Asset] = []
    stats: dict = {}
    reader = duf_reader
    if getattr(duf_reader, "wants_stat", False):   # cache-aware reader (see db.DufCache)
        reader = lambda p: duf_reader(p, stats.get(p))  # noqa: E731
    # DAZ's own product files already say what most items are; opening 238,000 .duf
    # files on a slow or network drive takes an hour, so only open the unknown ones.
    from . import dazmeta as DM
    products = DM.ProductIndex(dsx_cache)
    table_of: dict[str, tuple] = {}      # folder -> (what its library's product files say, length of the library's path)
    read_file = reader

    def reader(p):  # noqa: F811
        d = os.path.dirname(p)
        got = table_of.get(d)
        if got is None:
            droot = DM.daz_root_of(p, root)
            got = table_of[d] = products.load_root(droot), len(droot)
        if got[0]:
            hit = got[0].get(p[got[1]:].lstrip("\\/").replace("\\", "/").lower())
            if hit and hit.get("content_type") and DM.category_from_content_type(hit["content_type"])[0]:
                skipped[0] += 1
                return {}
        return read_file(p)

    skipped = [0]
    if listing is not None:
        first = not listing.dirs
        pairs = list(listing.walk(named, progress, cancelled, stats,
                                  workers=16 if is_network_path(root) else 4))
        if not first and not listing.changed and not (cancelled and cancelled()):
            return None
        if early and 0 < len(listing.fresh) <= EARLY_FOLDERS and not (cancelled and cancelled()):
            some = [a for d, names in listing.fresh for a in group_directory(d, names, root, reader, include_dsf)]
            for a in some:
                a.stats = stats
            DM.enrich(some, root, products)
            early([a for a in some if a.type != "daz" or (stats.get(a.primary) or (1,))[0] != 0])
            skipped[0] = 0
    else:
        pairs = walk(root, include_dsf, progress, cancelled, stats_out=stats)
    for d, names in pairs:
        out.extend(group_directory(d, names, root, reader, include_dsf))
    out.sort(key=lambda a: a.primary.lower())      # folders are listed in parallel: fix the order
    for a in out:
        a.stats = stats
    scan_root.last_skipped = skipped[0]
    if any(a.type == "daz" for a in out):
        DM.enrich(out, root, products)
        DM.infer_folder_products(out, root)
        # presets made for one item remember that item's name ("Office Shirt"), so DAZ Studio
        # can put them on it whatever is selected
        name_made_for(out)
    # an empty "!!Info.duf" only carries a label for its folder: DAZ Studio can do nothing with it
    out = [a for a in out if a.type != "daz" or (stats.get(a.primary) or (1,))[0] != 0]
    # a copy is the same content as its original: same category, product and figure
    originals = {a.primary: a for a in out if a.type in ("daz", "poser")}
    for a in out:
        src = originals.get(a.meta.get("copy_of")) if a.type in ("daz", "poser") else None
        if src is not None:
            a.subtype = src.subtype
            for k, v in src.meta.items():
                if k not in ("copy_of", "id", "item_id") and v and not a.meta.get(k):
                    a.meta[k] = v
    _name_after_owner(out, root)
    # Models whose textures live in a "textures"/"maps" subfolder
    by_dir: dict[str, list[Asset]] = defaultdict(list)
    for a in out:
        by_dir[a.dir].append(a)
    absorbed: set[int] = set()
    for d, items in by_dir.items():
        if os.path.basename(d).lower() not in TEXTURE_SUBDIRS:
            continue
        parent = os.path.dirname(d)
        parent_models = [a for a in by_dir.get(parent, []) if a.type == "model"]
        if len(parent_models) != 1:
            continue
        model = parent_models[0]
        for a in items:
            if a.type != "material":
                continue
            model.files.extend(f for f in a.files if f not in model.files)
            if not model.maps:
                model.maps = dict(a.maps)
            model.meta.setdefault("materials", []).append({"name": a.name, "maps": a.maps})
            absorbed.add(id(a))
    return [a for a in out if id(a) not in absorbed]
