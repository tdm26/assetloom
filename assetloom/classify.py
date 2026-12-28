"""File classification: texture map detection, model/HDRI/DAZ recognition.

Everything here is pure Python with no Qt dependency so it can be unit tested.
"""
from __future__ import annotations

import functools
import gzip
import json
import os
import re
import struct
import zlib

MODEL_EXTS = {
    ".fbx", ".obj", ".gltf", ".glb", ".blend", ".usd", ".usda", ".usdc", ".usdz",
    ".abc", ".stl", ".ply", ".dae", ".3ds", ".x3d",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".tga", ".bmp", ".webp", ".exr"}
HDRI_EXTS = {".hdr", ".exr"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg"}
ANIM_EXTS = {".gif"}               # animated pictures play like clips
DAZ_USER_EXTS = {".duf"}           # user facing DAZ files
DAZ_SUPPORT_EXTS = {".dsf"}        # support files under data/, hidden by default
POSER_EXTS = {".pz2", ".cr2", ".pp2", ".hr2", ".fc2", ".lt2", ".cm2", ".mc6", ".hd2", ".pz3"}

# canonical map name -> tokens that identify it in a filename
MAP_TOKENS: dict[str, tuple[str, ...]] = {
    "basecolor": ("basecolor", "base_color", "albedo", "diffuse", "diff", "col", "color",
                  "colour", "basecolour", "alb", "bc", "d"),
    "normal": ("normal", "normalgl", "normaldx", "nrm", "nor", "norm", "nml", "n",
               "nor_gl", "nor_dx"),
    "roughness": ("roughness", "rough", "rgh", "r"),
    "gloss": ("gloss", "glossiness", "smoothness"),
    "metallic": ("metallic", "metalness", "metal", "mtl", "met", "m"),
    "specular": ("specular", "spec", "s", "refl", "reflection"),
    "ao": ("ao", "ambientocclusion", "ambient_occlusion", "occlusion", "occ"),
    "height": ("height", "displacement", "disp", "displace", "bump", "h", "dsp"),
    "opacity": ("opacity", "alpha", "mask", "transparency", "cutout"),
    "emission": ("emission", "emissive", "emit", "glow", "illumination", "e"),
    "translucency": ("translucency", "transmission", "sss", "subsurface"),
    "arm": ("arm", "orm", "rma", "mrao"),  # packed AO/Rough/Metal
}
# single-letter tokens are only trusted when they are the last token
_WEAK = {t for toks in MAP_TOKENS.values() for t in toks if len(t) <= 2}
_TOKEN_TO_MAP: dict[str, str] = {}
for _m, _toks in MAP_TOKENS.items():
    for _t in _toks:
        _TOKEN_TO_MAP.setdefault(_t.replace("_", ""), _m)

# A file named e.g. "Sphere_BaseColor" is a texture map, not a preview render,
# as long as the map token is a strong (multi-letter) one.
STRONG_PREVIEW_SAFE = {"basecolor", "normal", "roughness", "gloss", "metallic", "specular", "ao",
                       "height", "opacity", "emission", "translucency", "arm"}
PREVIEW_WORDS = ("preview", "thumb", "thumbnail", "render", "sphere", "cube", "flat",
                 "cover", "promo", "icon", "sample")
RES_RE = re.compile(r"^(\d{1,2}k|\d{3,5}(px)?|\d{3,5}x\d{3,5})$", re.I)
VARIANT_WORDS = {"gl", "dx", "opengl", "directx", "16bit", "8bit", "lod0", "lod1", "lod2",
                 "metalness", "specular"}  # stripped from material keys
WORKFLOW_WORDS = {"metalness", "specular"}
VAR_RE = re.compile(r"^var\d+$")
_SPLIT_RE = re.compile(r"[\s_\-.]+")
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")


_COMPOUNDS = {("base", "color"): "basecolor", ("base", "colour"): "basecolor",
              ("ambient", "occlusion"): "ambientocclusion", ("sub", "surface"): "subsurface"}


def tokens(stem: str) -> list[str]:
    stem = _CAMEL_RE.sub("_", stem)
    raw = [t for t in _SPLIT_RE.split(stem.lower()) if t]
    out: list[str] = []
    for t in raw:
        if out and (out[-1], t) in _COMPOUNDS:
            out[-1] = _COMPOUNDS[(out[-1], t)]
        else:
            out.append(t)
    return out


def detect_map(stem: str) -> tuple[str | None, str]:
    """Return (map_type, material_key) for an image file stem.

    material_key is the stem with map/resolution/variant tokens removed, so that
    ``Wood_Oak_2K_Albedo`` and ``Wood_Oak_2K_Normal`` share the key ``wood oak``.
    """
    toks = tokens(stem)
    if not toks:
        return None, stem.lower()
    map_type = None
    map_idx = None
    # search from the end; strong tokens anywhere, weak tokens only as last
    # non-resolution token
    trailing = [i for i, t in enumerate(toks) if not RES_RE.match(t)]
    last_real = trailing[-1] if trailing else None
    cands = []
    for i in range(len(toks) - 1, -1, -1):
        t = toks[i]
        m = _TOKEN_TO_MAP.get(t)
        if not m:
            continue
        if t in _WEAK and i != last_real:
            continue
        cands.append((i, m, t))
    # Poliigon-style "<name>_COL_4K_METALNESS": a trailing workflow word is not
    # the map when another map token exists.
    if (len(cands) > 1 and cands[0][2] in WORKFLOW_WORDS
            and cands[1][1] not in ("metallic", "specular")):
        cands = cands[1:]
    if cands:
        map_idx, map_type, _ = cands[0]
    # special case: "metalness"/"specular" as workflow folders vs maps -> handled by map
    key_toks = [t for i, t in enumerate(toks)
                if i != map_idx and not RES_RE.match(t) and t not in VARIANT_WORDS
                and not VAR_RE.match(t)]
    return map_type, " ".join(key_toks)


def is_preview_name(stem: str) -> bool:
    return any(t.rstrip("0123456789") in PREVIEW_WORDS for t in tokens(stem))


def size_tag(stem: str) -> str | None:
    for t in tokens(stem):
        if re.fullmatch(r"\d{1,2}k", t):
            return t.upper()
    return None


# ---------------------------------------------------------------- DAZ

DAZ_TYPE_MAP = {
    "figure": "Figure",
    "wearable": "Wardrobe",
    "prop": "Prop",
    "scene": "Scene",
    "scene_subset": "Scene Subset",
    "character": "Character",
    "hierarchical_material": "Material Preset",
    "preset_hierarchical_material": "Material Preset",   # was filed under its folder ("Wardrobe")
    "preset_properties": "Properties Preset",
    "preset_visibility": "Visibility Preset",
    "preset_animation": "Animation",
    "preset_wearables": "Wardrobe",
    "preset_deformer": "Morph",
    "preset_morph": "Morph",
    "modifier": "Morph",
    "preset_material": "Material Preset",
    "preset_pose": "Pose",
    "preset_hierarchical_pose": "Pose",
    "preset_shader": "Shader Preset",
    "preset_shape": "Shape Preset",
    "preset_character": "Character",
    "preset_figure": "Character",
    "preset_light": "Light",
    "preset_camera": "Camera",
    "preset_render_settings": "Render Settings",
    "preset_environment": "Environment",
    "preset_layered_image": "Layered Image",
    "preset_dforce": "dForce",
    "preset_simulation_settings": "Simulation",
    "preset_puppeteer": "Pose",
    "preset_dform": "Morph",
    "preset_properties": "Properties Preset",
    "preset_visibility": "Visibility Preset",
    "modifier": "Morph",
    "uv_set": "UV Set",
}
DAZ_FOLDER_HINTS = [
    ("pose", "Pose"), ("expression", "Expression"), ("hair", "Hair"),
    ("wardrobe", "Wardrobe"), ("clothing", "Wardrobe"), ("shoes", "Wardrobe"),
    ("material", "Material Preset"), ("mat ", "Material Preset"), ("shader", "Shader Preset"),
    ("light", "Light"), ("camera", "Camera"), ("environment", "Environment"),
    ("props", "Prop"), ("characters", "Character"), ("figures", "Figure"),
    ("morph", "Morph"), ("anatomy", "Anatomy"), ("scene", "Scene"), ("render", "Render Settings"),
]


def gunzip(data: bytes, limit: int = 0) -> bytes:
    """Unpack gzip data, at most ``limit`` bytes when given. Some makers' files have stray spaces after
    the packed part: DAZ Studio reads them, Python's gzip refuses."""
    out = b""
    while data[:2] == b"\x1f\x8b" and not (limit and len(out) >= limit):
        d = zlib.decompressobj(31)
        out += d.decompress(data, limit - len(out)) if limit else d.decompress(data)
        if limit and len(out) >= limit:
            break
        if not d.eof:
            if limit:                    # only the start of a file was given
                break
            raise EOFError("the packed data stops too early")
        data = d.unused_data
    return out


def read_duf_info(path: str, max_bytes: int = 65536, strict: bool = False) -> dict:
    """Read lightweight metadata from a .duf file (plain or gzipped JSON).

    Only the start of the file is read; .duf files keep ``asset_info`` at the top.
    Returns {} on any failure; with ``strict`` a file that can't be reached raises OSError.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(2)
            fh.seek(0)
            if head == b"\x1f\x8b":
                raw = gunzip(fh.read(max_bytes), max_bytes)
            else:
                raw = fh.read(max_bytes)
    except (OSError, EOFError, zlib.error) as exc:       # a damaged file must not stop a whole scan
        if strict and isinstance(exc, OSError) and not isinstance(exc, gzip.BadGzipFile):
            raise
        return {}
    text = raw.decode("utf-8", errors="ignore")
    info: dict = {}
    try:
        data = json.loads(text)
        ai = data.get("asset_info", {}) or {}
        info = {
            "type": ai.get("type"),
            "author": (ai.get("contributor") or {}).get("author"),
            "revision": ai.get("revision"),
            "modified": ai.get("modified"),
            "id": ai.get("id"),
        }
    except (json.JSONDecodeError, AttributeError):
        # truncated file: pull fields with regexes
        m = re.search(r'"asset_info"\s*:\s*\{(.*?)\}\s*,', text, re.S)
        block = m.group(1) if m else text[:4096]
        for field in ("type", "revision", "modified", "id"):
            fm = re.search(r'"%s"\s*:\s*"([^"]*)"' % field, block)
            if fm:
                info[field] = fm.group(1)
        am = re.search(r'"author"\s*:\s*"([^"]*)"', block)
        if am:
            info["author"] = am.group(1)
    return {k: v for k, v in info.items() if v}


# words that are safe to look for anywhere in a folder name ("Make-up-Materials")
DAZ_FOLDER_WORDS = [("materials", "Material Preset"), ("shapes", "Shape Preset"),
                    ("animations", "Animation"), ("accessories", "Accessory"),
                    ("expressions", "Expression"), ("poses", "Pose")]


@functools.lru_cache(maxsize=65536)
def _folder_category(folder: str) -> tuple[int, str]:
    """(place in DAZ_FOLDER_HINTS, category) that a folder's name and place say, for all files in it."""
    last = folder.rpartition("/")[2]
    for i, (hint, cat) in enumerate(DAZ_FOLDER_HINTS):
        # at the start of a word only: the vendor "Starlight13" is not a light
        if "/" + hint in folder or re.search(r"(?<![a-z])" + re.escape(hint), last):
            return i, cat
    for word, cat in DAZ_FOLDER_WORDS:
        if word in folder:
            return len(DAZ_FOLDER_HINTS), cat
    return len(DAZ_FOLDER_HINTS), ""


def is_expression(path: str) -> bool:
    """True for a pose file kept in an "Expressions" folder: DAZ gives faces the type of a pose.
    The deepest folder that says either word decides ("Poses/Expressions", "Expressions/Poses")."""
    for folder in reversed(os.path.dirname(path.replace("\\", "/")).lower().split("/")):
        # (one "pose" inside a longer name is a product: "Expressions/Cowgirl Rebel Pose V1" holds faces)
        pose = folder.strip(" !_-.") == "pose" or re.search(r"(?<![a-z])poses(?![a-z])", folder) is not None
        if pose or "expression" in folder:
            return not pose
    return False


def daz_category(path: str, duf_type: str | None) -> str:
    if duf_type in ("preset_pose", "preset_shape") and is_expression(path):
        return "Expression"
    if duf_type and duf_type in DAZ_TYPE_MAP:
        return DAZ_TYPE_MAP[duf_type]
    folder, slash, name = path.replace("\\", "/").lower().rpartition("/")
    first, cat = _folder_category(folder)
    if slash:
        for hint, named in DAZ_FOLDER_HINTS[:first]:
            if name.startswith(hint):
                return named
    if cat:
        return cat
    if duf_type and duf_type.startswith("preset_"):
        return duf_type[7:].replace("_", " ").title() + " Preset"
    return "DAZ Asset"


def daz_thumbnail(path: str) -> str | None:
    """DAZ thumbnails live next to the file: ``name.duf.png`` or ``name.png``;
    ``name.tip.png`` is the larger tooltip image."""
    base, _ = os.path.splitext(path)
    for cand in (base + ".tip.png", path + ".png", base + ".png", base + ".jpg"):
        if os.path.isfile(cand):
            return cand
    return None


def daz_library_root(path: str, seen: dict | None = None) -> str | None:
    """The content folder a file is in: the one that holds ``data`` and ``Runtime``. Products unpacked one folder too
    deep leave a second "Runtime" in "People" or "Props": DAZ Studio does not look there, so the outermost folder with
    both counts, and the nearest with one of them only when there is no such folder. ``seen`` keeps what each folder
    holds, for asking about many files of the same folders."""
    seen = {} if seen is None else seen
    d, near, whole = os.path.dirname(path), None, None
    for _ in range(12):
        if d not in seen:
            try:
                seen[d] = len({"data", "runtime"} & {n.lower() for n in os.listdir(d)})
            except OSError:
                seen[d] = None
        if seen[d] is None and near is None:
            return None
        if seen[d] == 2:
            whole = d
        if seen[d] and near is None:
            near = d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return whole or near


def is_directx_normal(name: str) -> bool:
    toks = tokens(os.path.splitext(os.path.basename(name))[0])
    return any(t in ("dx", "normaldx", "directx", "nordx", "nrmdx") for t in toks) or \
        any(a in ("nor", "normal", "nrm") and b == "dx" for a, b in zip(toks, toks[1:]))


@functools.lru_cache(maxsize=20000)
def hdr_size(path: str) -> tuple[int, int] | None:
    """(width, height) from the head of a Radiance .hdr file."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(65536)
    except OSError:
        return None
    m = re.search(rb"\n[-+]([XY]) +(\d+) +[-+][XY] +(\d+)\s", head) if head[:2] == b"#?" else None
    if not m:
        return None
    a, b = int(m.group(2)), int(m.group(3))
    return (b, a) if m.group(1) == b"Y" else (a, b)


def exr_size(path: str) -> tuple[int, int] | None:
    """(width, height) from the head of an EXR file."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(65536)
    except OSError:
        return None
    if head[:4] != b"v/1\x01":
        return None
    at = 8
    try:
        while head[at]:                          # name, type, length, value; an empty name ends the list
            end = head.index(b"\0", at)
            kind = head.index(b"\0", end + 1)
            length = struct.unpack_from("<i", head, kind + 1)[0]
            if head[at:end] == b"dataWindow":
                x0, y0, x1, y1 = struct.unpack_from("<4i", head, kind + 5)
                return x1 - x0 + 1, y1 - y0 + 1
            if length < 0:
                return None
            at = kind + 5 + length
    except (IndexError, ValueError, struct.error):
        pass
    return None


_PANORAMA = re.compile(r"(?i)hdri|360|panoram|equirect|lat_?long")


def not_a_panorama(path: str) -> bool:
    """An .exr can be the surroundings for lighting a scene, twice as wide as high, or just a texture."""
    size = None if _PANORAMA.search(os.path.basename(path)) else exr_size(path)
    return bool(size and size[1] > 0 and size[0] / size[1] < 1.5)
