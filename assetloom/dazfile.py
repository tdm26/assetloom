"""Read what DAZ files actually say about themselves.

DAZ Studio's native files (.duf presets and scenes, .dsf data files) are JSON, often
gzip-compressed (the DSON format). The compatibility system never decides from a file
*name*; it reads these facts from inside each file:

* morphs (.dsf ``modifier_library`` with a ``morph``): the exact figure they attach to
  (``parent`` URL), the vertex count they were made for, HD detail (``hd_url``), whether
  the dial is visible, its DAZ region / group / label, and every other property its
  formulas read or drive (dependencies, and bone-moving "ERC" outputs);
* figures (.dsf ``node_library`` type ``figure``): vertex count, surface (material
  group) names, bone names, skin-binding joints and geograft data;
* presets and wearables (.duf): asset type, the figure files they load, conform target,
  surfaces and textures a material preset changes, bones and morph channels a pose sets,
  how many keyframes it has, and every file it references (to find missing products).

Large data files are only read up to the point where the needed facts end
(morph deltas, mesh vertex lists), so indexing a big library stays fast.
"""
from __future__ import annotations

import json
import os
import re
import zlib
from urllib.parse import unquote

from .classify import gunzip

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".tga", ".exr", ".hdr", ".webp")

# Diffeomorphic's own table of base-mesh vertex counts (finger.py): a real geometry
# fingerprint, used to name a figure's generation without trusting its file name.
VERTEX_COUNTS = {
    19296: "Genesis", 21556: "Genesis 2", 17418: "Genesis 3 Female", 17246: "Genesis 3 Male",
    16556: "Genesis 8 Female", 16384: "Genesis 8 Male", 25182: "Genesis 9",
    2120: "Genesis 9 Eyes", 2028: "Genesis 9 Eyelashes", 5079: "Genesis 9 Mouth", 280: "Genesis 9 Tear",
    464: "Genesis 8 Eyelashes", 1128: "Genesis 8.1 Eyelashes", 212: "Genesis 8.1 Tear",
}

MAX_DUF_BYTES = 6 * 1024 * 1024      # bigger .duf files are scenes: only their header is read


# ------------------------------------------------------------------ reading
def read_text(path: str, limit: int | None = None) -> tuple[str, bool]:
    """Decompressed text of a DAZ file (gzip or plain). With ``limit``, only that many
    characters are decoded; returns (text, truncated)."""
    with open(path, "rb") as fh:
        magic = fh.read(2)
        fh.seek(0)
        if magic == b"\x1f\x8b":
            if limit is None:
                return gunzip(fh.read()).decode("utf-8", "replace"), False
            d = zlib.decompressobj(16 + zlib.MAX_WBITS)
            out = bytearray()
            while len(out) < limit:
                chunk = fh.read(65536)
                if not chunk:
                    break
                out += d.decompress(chunk, limit - len(out) + 1)
                while d.unconsumed_tail and len(out) <= limit:
                    out += d.decompress(d.unconsumed_tail, limit - len(out) + 1)
                if d.eof:
                    break
            trunc = len(out) > limit or (not d.eof)
            return bytes(out[:limit]).decode("utf-8", "replace"), trunc
        data = fh.read() if limit is None else fh.read(limit + 1)
        trunc = limit is not None and len(data) > limit
        return data[:limit].decode("utf-8", "replace") if limit else data.decode("utf-8", "replace"), trunc


def load_json(path: str) -> dict | None:
    try:
        doc = json.loads(read_text(path)[0])
    except (OSError, ValueError, EOFError, zlib.error):
        return None
    return doc if isinstance(doc, dict) else None       # a damaged file can hold anything


_PICTURE = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8")


def note_text(path: str) -> str | None:
    """Makers put cards among their items ("!INFO", "Hover Tip", a line with their name): .duf files that only exist
    for the picture shown with them. Returns what is written in such a file ("" when that is nothing to read), None
    for everything else, also for empty, cut off or damaged items."""
    if not path.lower().endswith(".duf"):
        return None
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            data = fh.read(4097)
    except OSError:
        return None
    if data.startswith(_PICTURE):
        return ""
    if size > 4096 or not data.strip(b"\0 \t\r\n") or data.startswith(b"\x1f\x8b") or b"\0" in data:
        return None
    text = data.decode("utf-8", "replace").strip()
    if '"asset_info"' in text:          # was meant to be an item
        return None
    try:
        json.loads(text)
        return None
    except ValueError:
        return "" if text[0] in "{[" else text


MAX_LOADER_BYTES = 160 * 1024 * 1024
_SCENE = re.compile(r'\n[ \t]{0,8}"scene"\s*:\s*(?=\{)')


def load_scene(path: str) -> dict | None:
    """{"asset_info", "scene"} of a .duf that carries its meshes with it (tens of MB): only the last part of the file,
    which says what is put in the scene, is parsed."""
    try:
        if os.path.getsize(path) > MAX_LOADER_BYTES:
            return None
        text, cut = read_text(path, 400_000_000)
        at = None if cut else next(reversed(list(_SCENE.finditer(text))), None)
        if at is None:
            return None
        return {"asset_info": {"type": _jstr(text, "type", max(0, text.find('"asset_info"')))},
                "scene": json.JSONDecoder().raw_decode(text, at.end())[0]}
    except (OSError, ValueError, EOFError, zlib.error, MemoryError):
        return None


def split_url(url: str) -> tuple[str, str, str]:
    """'Genesis9:/data/DAZ%203D/G9/Genesis9.dsf#body_bs_X?value' -> (file, id, property).
    The file part is URL-decoded and lower-cased so it can be compared across files."""
    u = url or ""
    if u.startswith("name://"):
        return "", "", u
    # a leading "node:" scope ("Genesis9:/data/...", "lCollar:#id?..."), not a Windows drive
    m = re.match(r"^([^/#?:]+):(?=[/#])", u)
    if m:
        u = u[m.end():]
    prop = ""
    if "?" in u:
        u, prop = u.split("?", 1)
    frag = ""
    if "#" in u:
        u, frag = u.split("#", 1)
    return unquote(u).replace("\\", "/").lower(), unquote(frag), prop


def file_url(path: str, root: str) -> str:
    """'/data/daz 3d/genesis 9/base/genesis9.dsf' for a file under a content root."""
    rel = os.path.relpath(path, root).replace("\\", "/")
    return "/" + rel.lower()


def _canon(file_part: str, frag: str) -> str:
    return "%s#%s" % (file_part, (frag or "").lower())


# ------------------------------------------------------------------ head scanning (.dsf)
def _scan_head(text: str) -> str:
    """Cut a .dsf text before the bulky parts we never need (morph deltas, vertex lists)."""
    cut = len(text)
    for key in ('"deltas"', '"vertices"', '"polylist"', '"uv_set_library"'):
        i = text.find(key)
        if 0 <= i < cut:
            cut = i
    return text[:cut]


def _jstr(text: str, key: str, start: int = 0) -> str:
    m = re.compile(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % re.escape(key)).search(text, start)
    return json.loads('"%s"' % m.group(1)) if m else ""


def _jnum(text: str, key: str, start: int = 0):
    m = re.compile(r'"%s"\s*:\s*(-?\d+(?:\.\d+)?)' % re.escape(key)).search(text, start)
    if not m:
        return None
    v = m.group(1)
    return float(v) if "." in v else int(v)


def _jbool(text: str, key: str, start: int = 0):
    m = re.compile(r'"%s"\s*:\s*(true|false)' % re.escape(key)).search(text, start)
    return None if not m else m.group(1) == "true"


_URL_RE = re.compile(r'"(?:url|output|parent|hd_url|image_file|uv_set|node|geometry|conform_target)"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _morph_from_text(head: str) -> dict | None:
    """Facts of a morph .dsf read from the text before its deltas."""
    i = head.find('"modifier_library"')
    if i < 0:
        return None
    body = head[i:]
    mid = _jstr(body, "id")
    parent = _jstr(body, "parent")
    if not parent:
        return None
    pres = ""
    pi = body.find('"presentation"')
    if pi >= 0:
        pres = _jstr(body, "type", pi)
    ci = body.find('"channel"')
    label = _jstr(body, "label", ci) if ci >= 0 else ""
    visible = _jbool(body, "visible", ci) if ci >= 0 else None
    vmin = _jnum(body, "min", ci) if ci >= 0 else None
    vmax = _jnum(body, "max", ci) if ci >= 0 else None
    region = _jstr(body, "region")
    group = _jstr(body, "group")
    # vertex count lives in "morph": {"vertex_count": N, "deltas": ...}; the head was cut at "deltas"
    vc = None
    mi = body.rfind('"morph"')
    if mi >= 0:
        vc = _jnum(body, "vertex_count", mi)
    hd = _jstr(body, "hd_url", mi) if mi >= 0 else ""
    reads, drives, bones_out = set(), set(), set()
    fi = body.find('"formulas"')
    if fi >= 0:
        fbody = body[fi:mi if mi > fi else len(body)]
        for m in re.finditer(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', fbody):
            f, frag, prop = split_url(m.group(1))
            if prop and prop != "value":            # center_point/x, translation/y: moves bones
                bones_out.add(frag)
            elif frag and frag.lower() != (mid or "").lower():
                drives.add(_canon(f, frag))
        for m in re.finditer(r'"url"\s*:\s*"((?:[^"\\]|\\.)*)"', fbody):
            f, frag, prop = split_url(m.group(1))
            if frag and frag.lower() != (mid or "").lower():
                reads.add(_canon(f, frag))
    pf, pfrag, _ = split_url(parent)
    return {
        "kind": "morph", "id": mid, "label": label or mid, "parent": _canon(pf, pfrag),
        "parent_file": pf, "presentation": pres, "region": region, "group": group,
        "visible": True if visible is None else visible, "min": vmin, "max": vmax,
        "vertex_count": vc if vc is not None else -1, "hd": bool(hd),
        "has_deltas": mi >= 0 and (vc or 0) > 0,
        "reads": sorted(reads), "drives": sorted(drives), "erc_bones": sorted(bones_out),
    }


def read_dsf(path: str, head_limit: int = 256 * 1024) -> dict:
    """Facts of a .dsf data file. Morphs and other modifiers are read from their head;
    figures are read whole (they are needed for bones, surfaces and skin joints)."""
    try:
        text, trunc = read_text(path, head_limit)
    except (OSError, EOFError, zlib.error) as e:
        return {"kind": "error", "error": "Can't read file: %s" % e}
    atype = _jstr(text, "type", max(0, text.find('"asset_info"')))
    aid = _jstr(text, "id", max(0, text.find('"asset_info"')))
    if atype in ("figure", "prop"):
        return read_figure(path, atype)
    if atype in ("uv_set",):
        vc = _jnum(text, "vertex_count")
        return {"kind": "uv_set", "asset_id": aid, "vertex_count": vc if vc is not None else -1,
                "label": _jstr(text, "label") or _jstr(text, "name")}
    head = _scan_head(text)
    if '"morph"' in head or (atype == "modifier" and '"modifier_library"' in head):
        if trunc and ('"vertex_count"' not in head):
            # big formula blocks pushed the morph data past the head: read on, still without deltas
            try:
                more, _t = read_text(path, 4 * 1024 * 1024)
                head = _scan_head(more)
            except (OSError, EOFError, zlib.error):
                pass
        info = _morph_from_text(head)
        if info:
            if '"morph"' not in head:
                info["kind"] = "modifier"      # formula-only dial (controller) or skin binding
                if '"skin"' in head:
                    info["kind"] = "skin"
            info["asset_id"] = aid
            if not info["hd"]:      # HD detail ships as a .dhdm file next to the morph
                info["hd"] = os.path.exists(os.path.splitext(path)[0] + ".dhdm")
            return info
    return {"kind": atype or "data", "asset_id": aid}


def read_figure(path: str, atype: str = "figure") -> dict:
    data = load_json(path)
    if not data:
        return {"kind": "error", "error": "Can't parse figure file"}
    geo = (data.get("geometry_library") or [{}])[0]
    nodes = data.get("node_library") or []
    root = next((n for n in nodes if n.get("type") == "figure"), nodes[0] if nodes else {})
    bones = sorted({n.get("id", "") for n in nodes if n.get("type") == "bone" and n.get("id")})
    surfaces = list((geo.get("polygon_material_groups") or {}).get("values") or [])
    graft = geo.get("graft") or {}
    joints = []
    skin_vc = None
    for m in data.get("modifier_library") or []:
        sk = m.get("skin")
        if sk:
            skin_vc = sk.get("vertex_count")
            joints = sorted({(j.get("node") or "").lstrip("#") for j in sk.get("joints") or [] if j.get("node")})
            break
    pres = root.get("presentation") or {}
    aid = (data.get("asset_info") or {}).get("id", "")
    vc = (geo.get("vertices") or {}).get("count")
    f, frag, _ = split_url(aid)
    return {
        "kind": "figure" if atype == "figure" else "prop", "asset_id": aid,
        "node_id": root.get("id", ""), "label": root.get("label") or root.get("name") or root.get("id", ""),
        "geometry_id": geo.get("id", ""), "vertex_count": vc if vc is not None else -1,
        "surfaces": surfaces, "bones": bones, "joints": joints, "skin_vertex_count": skin_vc,
        "graft_vertex_count": graft.get("vertex_count"), "content_type": pres.get("type", ""),
        "generation": VERTEX_COUNTS.get(vc or -1, ""),
    }


# ------------------------------------------------------------------ .duf presets
_BASE = re.compile(r'"preferred_base"\s*:\s*"/Genesis ?(\d?)(?:/(Female|Male)?( 8_1)?)?', re.I)      # /Genesis 8/Female 8_1


def made_on(path: str, root: str) -> str:
    """The figure a piece of clothing or hair was made on ("Genesis 8 Female"), as its own file in data/ says it;
    "" when it does not. ``root``: the content folder the .duf is in."""
    try:
        if not root or os.path.getsize(path) > MAX_DUF_BYTES:
            return ""
    except OSError:
        return ""
    scene = (load_json(path) or {}).get("scene") or {}
    seen = set()
    for n in scene.get("nodes") or []:
        m = re.search(r"/data/[^#?]+", unquote(str(n.get("url") or "")), re.I)
        if not m or m.group(0).lower() in seen or len(seen) > 5:
            continue
        seen.add(m.group(0).lower())
        try:
            text = read_text(os.path.join(root, *m.group(0).strip("/").split("/")))[0]
        except (OSError, EOFError, zlib.error):
            continue
        b = _BASE.search(text)              # these files are large, and this is all that is needed of them
        if b:
            return " ".join(["Genesis"] + [x for x in ((b[1] or "") + (".1" if b[3] else ""), (b[2] or "").title()) if x])
    return ""


def _walk(obj, fn):
    if isinstance(obj, dict):
        fn(obj)
        for v in obj.values():
            _walk(v, fn)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, fn)


_POSE_URL = re.compile(r"^name://@selection(?:/([^:#?]+))?(?:#([^:?]+))?:?\?(.*)$")


def read_duf(path: str) -> dict:
    try:
        size = os.path.getsize(path)
    except OSError as e:
        return {"kind": "error", "error": str(e)}
    try:
        if size > MAX_DUF_BYTES:
            text, _t = read_text(path, 64 * 1024)
            return {"kind": "scene", "asset_type": _jstr(text, "type", max(0, text.find('"asset_info"'))),
                    "too_big": True}
        data = load_json(path)
    except (OSError, EOFError, zlib.error) as e:
        return {"kind": "error", "error": str(e)}
    if not isinstance(data, dict):
        return {"kind": "error", "error": "Not a DAZ file (no JSON inside)"}
    ai = data.get("asset_info") or {}
    atype = ai.get("type", "") or ""
    scene = data.get("scene") or {}
    refs: set[str] = set()
    images: set[str] = set()

    def collect(d):
        for k in ("url", "image_file", "uv_set", "hd_url"):
            v = d.get(k)
            if isinstance(v, str) and v.startswith("/"):
                f, frag, _ = split_url(v)
                if f.endswith(IMAGE_EXTS):
                    images.add(f)
                elif f:
                    refs.add(f)
            elif isinstance(v, str) and ":/" in v[:64] and not v.startswith("name://"):
                f, frag, _ = split_url(v)
                if f:
                    refs.add(f)
    _walk(data, collect)
    for lib in data.get("image_library") or []:
        for mp in lib.get("map") or []:
            u = mp.get("url")
            if isinstance(u, str) and u:
                images.add(split_url(u)[0])
    images.discard("")
    out: dict = {"asset_type": atype, "refs": sorted(refs), "images": sorted(images)}

    # figures and props the file loads (characters, wearables)
    nodes = []
    for n in scene.get("nodes") or []:
        u = n.get("url") or ""
        if not u:
            continue
        f, frag, _ = split_url(u)
        nodes.append({"id": n.get("id", ""), "file": f, "node": frag, "label": n.get("label", ""),
                      "conform_target": (n.get("conform_target") or "").lstrip("#"),
                      "parent": n.get("parent", ""),
                      "content_type": (n.get("presentation") or {}).get("type", "")})
    out["nodes"] = nodes

    # morph values a shape / character preset sets
    mods = []
    for m in scene.get("modifiers") or []:
        u = m.get("url") or ""
        f, frag, _ = split_url(u)
        val = None
        ch = m.get("channel") or {}
        if "current_value" in ch:
            val = ch.get("current_value")
        elif "value" in ch:
            val = ch.get("value")
        if f or frag:
            mods.append({"file": f, "id": frag, "value": val, "parent": m.get("parent", "")})
    out["modifiers"] = mods

    # material presets: surfaces, geometry, shader, layered images
    surfaces, geos, shaders = set(), set(), set()
    layered = False
    for mat in scene.get("materials") or []:
        for g in mat.get("groups") or []:
            surfaces.add(g)
        if mat.get("geometry"):
            geos.add(split_url(mat["geometry"])[1] or mat["geometry"].lstrip("#"))
        for ex in mat.get("extra") or []:
            t = ex.get("type") or ""
            if t.startswith("studio/material/"):
                shaders.add(t[len("studio/material/"):])
    for lib in data.get("image_library") or []:
        if len(lib.get("map") or []) > 1:
            layered = True
    out["surfaces"] = sorted(surfaces)
    out["geometries"] = sorted(geos)
    out["shaders"] = sorted(shaders)
    out["layered_image"] = layered

    # poses and animations
    bones, morph_channels = set(), set()
    max_keys = 0
    for an in scene.get("animations") or []:
        u = an.get("url") or ""
        m = _POSE_URL.match(u)
        if not m:
            continue
        bone, morph, _prop = m.group(1), m.group(2), m.group(3)
        if bone:
            bones.add(unquote(bone))
        elif morph:
            morph_channels.add(unquote(morph))
        max_keys = max(max_keys, len(an.get("keys") or []))
    out["pose_bones"] = sorted(bones)
    out["pose_morphs"] = sorted(morph_channels)
    out["keyframes"] = max_keys

    # simulation / dForce and strand hair are flagged because Blender can't take them as-is
    raw_types = set()

    def types(d):
        t = d.get("type")
        if isinstance(t, str) and "/" in t:
            raw_types.add(t.lower())
    _walk(scene, types)
    out["dforce"] = any("simulation" in t or "dforce" in t for t in raw_types)
    out["strand_hair"] = any("strand" in t or "hair_node" in t or t.endswith("/hair") and "follower" not in t
                             for t in raw_types)
    out["kind"] = duf_kind(out)
    return out


def duf_kind(f: dict) -> str:
    """What a .duf does, from its asset type and contents (not its name)."""
    t = (f.get("asset_type") or "").lower()
    if t in ("preset_pose", "preset_hierarchical_pose", "preset_puppeteer"):
        if f.get("keyframes", 0) > 1:
            return "animation"
        return "pose"
    if t in ("preset_animation",):
        return "animation"
    if t in ("preset_material", "preset_hierarchical_material", "preset_shader"):
        return "material"
    if t in ("preset_shape",):
        return "shape"
    if t in ("character", "preset_character"):
        return "character"
    if t == "wearable":
        return "wearable"
    if t in ("figure", "prop"):
        nodes = f.get("nodes") or []
        conf = bool(nodes and nodes[0].get("conform_target"))     # the item itself is worn
        return "wearable" if conf else ("figure" if t == "figure" else "prop")
    if t in ("preset_dform", "preset_simulation", "preset_simulation_settings"):
        return "dforce"
    if t in ("preset_properties", "preset_visibility"):
        return "properties"
    if t in ("preset_light", "preset_camera", "preset_render_settings", "preset_environment"):
        return "scene_setup"
    if t == "scene_subset":
        return "subset"
    if t == "scene":
        return "scene"
    if f.get("pose_bones") or f.get("pose_morphs"):
        return "animation" if f.get("keyframes", 0) > 1 else "pose"
    if f.get("surfaces"):
        return "material"
    if f.get("modifiers") and not f.get("nodes"):
        return "shape"
    return t or "other"


def read_any(path: str) -> dict:
    low = path.lower()
    if low.endswith(".dsf"):
        return read_dsf(path)
    if low.endswith(".duf"):
        return read_duf(path)
    if low.endswith((".dsa", ".dse", ".dsb")):
        return {"kind": "script"}
    return {"kind": "other"}
