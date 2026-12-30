"""Own designs on clothing: takes the maker's print off an item's textures and puts a picture or a text on it.

* ``Look``   what an item, or one of its styles, looks like: the channels and pictures of every surface;
* ``Work``   one piece of an item in one look, with what is to be changed: places to clean and designs to add;
* ``save``   writes the result as a new style next to the item: new texture files and a new material preset.

The maker's files are only read. A design is projected on the mesh the way a print is pressed on a shirt, so it keeps
its shape over seams and stretched textures. A flat texture is enough when the mesh can't be read."""
from __future__ import annotations

import copy
import datetime
import gzip
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

import numpy as np
from PIL import Image, ImageChops

from . import bases, dazfile, fabric, meshview

FOLDER = "Custom Designs"           # beside the item, in the library
TEXTURES = "Runtime/Textures/AssetLoom Designs"
RECIPE = "design.json"              # beside the textures: what was done, to go on with it later
COLOR = "diffuse"
GLOBAL_TILES = ("Horizontal Tiles", "Vertical Tiles", "Horizontal Offset", "Vertical Offset")
_ANIM = re.compile(r"^(name://@selection(?:/([^:#?]+))?:?#materials/)([^:]+):\?(.*)$")
_EXTRA = "extra/studio_material_channels/channels/"
MOST = 8192


def _id(ref) -> str:
    """'#Skate%20Socks' and 'Skate Socks' are the same thing."""
    return unquote(str(ref or "").split("#")[-1])


class CantDo(Exception):
    """Said to the user as it is."""


# ------------------------------------------------------------------ what an item looks like
@dataclass
class Channel:
    value: object = None
    image: str = ""                                 # library path of its picture
    tiles: tuple = (1.0, 1.0)
    offset: tuple = (0.0, 0.0)
    layered: bool = False                           # a picture made of several layers


@dataclass
class Look:
    path: str
    doc: dict
    preset: bool                                    # a style; else the item itself
    surfaces: dict = field(default_factory=dict)    # {surface: {channel: Channel}}
    prefix: dict = field(default_factory=dict)      # {surface: how the preset names it}
    names: dict = field(default_factory=dict)       # {surface: the material of the item's file}


def _channels_of(material: dict):
    for key, v in material.items():
        ch = v.get("channel") if isinstance(v, dict) else None
        if isinstance(ch, dict):
            yield COLOR if key == "diffuse" else key, ch
    for ex in material.get("extra") or []:
        for c in ex.get("channels") or []:
            if isinstance(c.get("channel"), dict):
                yield str(c["channel"].get("id")), c["channel"]


def _picture_of(doc: dict, ref) -> tuple[str, bool]:
    """'#Shirt.jpg-1' -> (library path, is it layered)"""
    want = unquote(str(ref or "").lstrip("#"))
    for im in doc.get("image_library") or []:
        if unquote(str(im.get("id"))) == want:
            maps = [m for m in im.get("map") or [] if m.get("url")]
            return (unquote(maps[0]["url"]), len(im["map"]) > 1) if maps else ("", False)
    return "", False


def _set(doc, ch: Channel, prop: str, v) -> None:
    if prop in ("value", "current_value"):
        ch.value = v
    elif prop == "image_file":
        if v:
            ch.image, ch.layered = unquote(str(v)), False
        elif not ch.layered:
            ch.image = ""
    elif prop == "image":
        if v:
            ch.image, ch.layered = _picture_of(doc, v)
        else:
            ch.image, ch.layered = "", False
    elif prop.startswith("image_modification/"):
        what = prop.split("/")[1]
        for name, attr in (("tiles", "tiles"), ("tiling_offset", "offset")):
            if what in ("horizontal_" + name, "vertical_" + name):
                a = list(getattr(ch, attr))
                a[what.startswith("vertical")] = float(v or 0)
                setattr(ch, attr, tuple(a))


def _read_channel(doc, ch: Channel, d: dict) -> None:
    for p in ("value", "current_value", "image", "image_file"):
        if d.get(p) is not None:
            _set(doc, ch, p, d[p])
    for k, v in (d.get("image_modification") or {}).items():
        _set(doc, ch, "image_modification/" + k, v)


def _scene_surfaces(doc: dict, geometry: str | None, look: Look) -> None:
    lib = {_id(m.get("id")): m for m in doc.get("material_library") or []}
    for m in (doc.get("scene") or {}).get("materials") or []:
        if geometry is not None and _id(m.get("geometry")) not in ("", geometry):
            continue
        for s in m.get("groups") or []:
            chans = look.surfaces.setdefault(s, {})
            look.names[s] = m
            for part in (lib.get(_id(m.get("url"))), m):
                for name, d in _channels_of(part or {}):
                    _read_channel(doc, chans.setdefault(name, Channel()), d)


def read_look(path: str, geometry: str | None = None, node: str = "") -> Look:
    """``geometry``: only the surfaces of this piece of an item. ``node``: the same for a style of a whole outfit."""
    doc = dazfile.load_json(path)
    if not isinstance(doc, dict):
        raise CantDo("%s can't be read." % os.path.basename(path))
    kind = str((doc.get("asset_info") or {}).get("type") or "")
    look = Look(path, doc, kind.startswith("preset"))
    _scene_surfaces(doc, None if look.preset else geometry, look)
    for a in (doc.get("scene") or {}).get("animations") or [] if look.preset else []:
        m = _ANIM.match(a.get("url") or "")
        if not m or not a.get("keys"):
            continue
        if m.group(2) and node and bases.node_key(m.group(2)) != bases.node_key(node):
            continue
        s = unquote(m.group(3))
        what = m.group(4)
        if what.startswith(_EXTRA):
            name, _, prop = what[len(_EXTRA):].partition("/")
            name = unquote(name)
        else:
            name, _, prop = what.partition("/")
            name = COLOR if name == "diffuse" else unquote(name)
        look.prefix.setdefault(s, m.group(1))
        ch = look.surfaces.setdefault(s, {}).setdefault(name, Channel())
        v = a["keys"][0][1] if len(a["keys"][0]) > 1 else None
        if prop == "image_file" and v is None and ch.layered:
            continue
        _set(doc, ch, prop, v)
    return look


@dataclass
class Piece:
    """One mesh of an item: an outfit file can load several."""
    label: str
    node: str
    geometry_id: str
    geometry_url: str
    uv: str


def pieces(path: str) -> list[Piece]:
    doc = dazfile.load_json(path) if os.path.getsize(path) <= dazfile.MAX_LOADER_BYTES else None
    if not isinstance(doc, dict):
        raise CantDo("%s can't be read." % os.path.basename(path))
    out = []
    mats = (doc.get("scene") or {}).get("materials") or []
    for n in (doc.get("scene") or {}).get("nodes") or []:
        for g in n.get("geometries") or []:
            url = str(g.get("url") or "")
            uv = next((m["uv_set"] for m in mats if m.get("uv_set")
                       and _id(m.get("geometry")) == _id(g.get("id"))), "")
            if url and any(_id(m.get("geometry")) == _id(g.get("id")) for m in mats):
                node = unquote(str(n.get("url") or "").split("#")[-1]) or str(n.get("name") or n.get("id"))
                out.append(Piece(str(n.get("label") or n.get("name") or n.get("id")), node, _id(g.get("id")), url, uv))
    return out


def shell_of(doc: dict, piece: Piece, roots):
    """The shell that a piece of an item is; None for everything with a mesh of its own."""
    from . import shells
    node = next((n for n in (doc.get("scene") or {}).get("nodes") or () if any(_id(g.get("id")) == piece.geometry_id for g in n.get("geometries") or ())), None)
    return shells.of(node, doc, roots) if node else None


# ------------------------------------------------------------------ textures
@dataclass
class Sheet:
    """Surfaces that share one picture."""
    surfaces: list
    image: str                      # library path, "" when they have only a colour
    file: str                       # the file, "" when it is missing
    tint: tuple                     # the colour the picture is multiplied with, 0 to 1
    tiles: tuple = (1.0, 1.0)
    offset: tuple = (0.0, 0.0)
    layered: bool = False


@dataclass
class Clean:
    """A place on a sheet where the maker's print goes away. box: x0, y0, x1, y1 from 0 to 1, from the top left."""
    sheet: str                      # one of the sheet's surfaces
    box: tuple
    strength: float = .5
    whole: bool = False


@dataclass
class Layer:
    """A design on the item. ``art``: PIL picture with transparency; what made it is in ``source``."""
    art: Image.Image
    at: tuple                       # the place on the item, in cm
    facing: tuple                   # which way the item faces there
    width: float                    # in cm
    angle: float = 0.0
    opacity: float = 1.0
    weave: float = .5               # how much of the cloth shows in the print
    mirror: bool = False
    source: dict = field(default_factory=dict)
    gone: Image.Image | None = None  # as large as ``art``: white where the user has erased it

    def shown(self) -> Image.Image:
        """The design without its erased parts."""
        if self.gone is None:
            return self.art
        key = id(self.art), id(self.gone)
        if getattr(self, "_shown", (None,))[0] != key:
            im = self.art.convert("RGBA")
            im.putalpha(ImageChops.multiply(im.getchannel("A"), ImageChops.invert(self.gone)))
            self._shown = key, im
        return self._shown[1]

    def corners(self) -> np.ndarray:
        """Where its corners are in space, from the top left around, and the middle of its top."""
        right, up, _out = up_and_right(self.facing)
        t = np.radians(self.angle)
        r = (right * np.cos(t) + up * np.sin(t)) * self.width / 2
        u = (up * np.cos(t) - right * np.sin(t)) * self.width * self.art.height / max(1, self.art.width) / 2
        at = np.asarray(self.at, float)
        return np.stack([at - r + u, at + r + u, at + r - u, at - r - u, at + u])

    def holds(self, point) -> bool:
        """Is this place of the item under the design?"""
        c = self.corners()
        d = np.asarray(point, float) - self.at
        r, u = (c[1] - c[0]) / 2, c[4] - self.at
        return bool(abs(d @ r) <= r @ r and abs(d @ u) <= u @ u and np.linalg.norm(d) < 1.5 * np.linalg.norm(r + u) + 1)


def _tint(v) -> tuple:
    if isinstance(v, (int, float)):
        v = [v] * 3
    return tuple(float(min(1, max(0, x))) for x in v[:3]) if isinstance(v, (list, tuple)) and len(v) >= 3 else (1.0,) * 3


def _number(ch: Channel | None, default: float) -> float:
    try:
        return float(ch.value) if ch is not None and ch.value is not None else default
    except (TypeError, ValueError):
        return default


def open_rgb(path: str) -> Image.Image:
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(path)
    if im.mode in ("I;16", "I", "F"):
        a = np.asarray(im, np.float32)
        im = Image.fromarray(np.clip(a / max(1.0, 257.0 if a.max() > 255 else 1.0), 0, 255).astype(np.uint8))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.getchannel("A"))
        return flat
    return im.convert("RGB")


def up_and_right(facing) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(right, up, out) for someone who looks at a place on the item."""
    n = np.asarray(facing, float)
    n = n / max(np.linalg.norm(n), 1e-9)
    up = np.array([0.0, 1, 0]) if abs(n[1]) < .95 else np.array([0.0, 0, -1 if n[1] > 0 else 1])
    right = np.cross(up, n)
    right /= np.linalg.norm(right)
    return right, np.cross(n, right), n


class Work:
    """A piece of an item in one look, and what is changed on it."""

    def __init__(self, item_path: str, roots, piece: int = 0, style_path: str = ""):
        self.item_path, self.roots = item_path, list(roots)
        self.pieces = pieces(item_path)
        if not self.pieces:
            raise CantDo("There is nothing with surfaces in this file, so there is nothing to put a design on.")
        self.piece = self.pieces[min(piece, len(self.pieces) - 1)]
        self.cleans: list[Clean] = []
        self.layers: list[Layer] = []
        self._cleaned: dict = {}
        self._files: dict = {}
        self.item_look = read_look(item_path, self.piece.geometry_id)
        self.points = None              # of a tattoo or the like: which points of the figure it lies on
        self.mesh = meshview.read(self.item_look.doc, self.piece.geometry_url, self.piece.uv, self.roots) or self._as_shell()
        self.set_style(style_path)
        if self.mesh is None:
            self.mesh = meshview.sheet_mesh([s.surfaces[0] for s in self.sheets])

    def _as_shell(self) -> meshview.Mesh | None:
        """A tattoo, cut or bite has no mesh in its file: it is seen on the body of the figure it was made for."""
        from . import shells, tailor
        shell = shell_of(self.item_look.doc, self.piece, self.roots)
        name = tailor._made_for(self.item_look.doc, self.item_path) if shell else ""
        rel = tailor.FIGURES.get(name)
        path = meshview.find("/data/DAZ 3D/" + rel, self.roots) if rel else None
        got = shells.mesh(shell, path, self.roots) if path else None
        if got is None:
            return None
        self.points = got[1]
        return got[0]

    # -------------------------------------------------------------- the look it starts from
    def set_style(self, style_path: str = "") -> None:
        """Another style to start from; "": as the item comes."""
        self.style_path = style_path
        self.look = read_look(style_path, node=self.piece.node) if style_path else self.item_look
        self.surfaces = {}
        for s, chans in self.item_look.surfaces.items():
            if self.mesh is not None and not self.mesh.flat and not len(self.mesh.of([s])):
                # named in the file, but no part of this piece
                continue
            self.surfaces[s] = {**copy.deepcopy(chans), **copy.deepcopy(self.look.surfaces.get(s, {}))}
        if not self.surfaces:
            raise CantDo("This piece has nothing that a design can be put on.")
        self.sheets = self._sheets()
        self._cleaned.clear()

    def _sheets(self) -> list[Sheet]:
        out: dict = {}
        for s, chans in self.surfaces.items():
            c = chans.get(COLOR) or Channel()
            tiles = (c.tiles[0] * _number(chans.get(GLOBAL_TILES[0]), 1), c.tiles[1] * _number(chans.get(GLOBAL_TILES[1]), 1))
            offset = (c.offset[0] + _number(chans.get(GLOBAL_TILES[2]), 0), c.offset[1] + _number(chans.get(GLOBAL_TILES[3]), 0))
            tint = _tint(c.value)
            key = (c.image.lower(), tiles, offset, tint) if c.image else ("", s)
            if key in out:
                out[key].surfaces.append(s)
            else:
                out[key] = Sheet([s], c.image, self.file(c.image), tint, tiles, offset, c.layered)
        return list(out.values())

    def file(self, url: str) -> str:
        if not url:
            return ""
        if url not in self._files:
            self._files[url] = meshview.find(url, self.roots) or ""
        return self._files[url]

    def sheet_of(self, surface: str) -> Sheet | None:
        return next((s for s in self.sheets if surface in s.surfaces), None)

    def triangles(self, sheet: Sheet) -> np.ndarray:
        return self.mesh.of(sheet.surfaces if not self.mesh.flat else sheet.surfaces[:1])

    def main_sheet(self) -> Sheet:
        """The one that covers most of the item."""
        return max(self.sheets, key=lambda s: (bool(s.file), self.mesh.area[self.triangles(s)].sum()))

    def notes(self) -> list[str]:
        """What the user should know about this item."""
        out = []
        if self.mesh.flat:
            out.append("The shape of this item can't be read, so its textures are shown flat.")
        if any(s.layered for s in self.sheets):
            out.append("This look uses pictures with layers; only the lowest layer is kept in the new style.")
        gone = [s.image for s in self.sheets if s.image and not s.file]
        if gone:
            out.append("Texture not found: %s" % os.path.basename(gone[0]))
        if self.repeats():
            out.append("This item shows its texture several times. A design can appear in more than one place.")
        return out

    def repeats(self) -> bool:
        """The same part of a texture is on places far from each other, as on two sleeves or both sides of a sock."""
        if self.mesh.flat:
            return False
        if (np.ptp(self.mesh.uv, axis=1).max(1) > 1.01).mean() > .05:
            return True
        n, twice, all_ = 256, 0, 0
        mid = self.mesh.pos[self.mesh.tri].mean(1)
        for s in self.sheets:
            t = self.triangles(s)
            lots = [(i, y * n + x) for i, x, y, _b in meshview.raster(meshview.to_pixels(self.mesh.uv[t], n, n), 0, 0, n, n)]
            if not lots:
                continue
            tri, at = t[np.concatenate([i for i, _p in lots])], np.concatenate([p for _i, p in lots])
            first, last = np.full(n * n, -1), np.full(n * n, -1)
            first[at[::-1]] = tri[::-1]
            last[at] = tri
            k = first >= 0
            twice += int((np.linalg.norm(mid[first[k]] - mid[last[k]], axis=1) > 6).sum())
            all_ += int(k.sum())
        return twice > .15 * max(1, all_)

    # -------------------------------------------------------------- cleaning
    def cloth(self, sheet: Sheet, w: int, h: int) -> np.ndarray:
        return meshview.cloth_mask(self.mesh, self.triangles(sheet), w, h, .75)

    def find_prints(self) -> list[Clean]:
        """What looks like writing or a logo of the maker, on any of the sheets."""
        out = []
        for s in self.sheets:
            if s.file and s.tiles == (1.0, 1.0):
                im = open_rgb(s.file)
                mask = self.cloth(s, 1024, 1024)
                out += [Clean(s.surfaces[0], tuple(float(v) for v in b)) for b in fabric.find_prints(im, mask)]
        return out

    def clean_picture(self, sheet: Sheet) -> tuple[Image.Image, np.ndarray | None]:
        """(the sheet's picture without the marked prints, the mask of what was taken off)"""
        todo = [c for c in self.cleans if c.sheet in sheet.surfaces]
        key = sheet.file, tuple((c.box, c.strength, c.whole) for c in todo)
        got = self._cleaned.get(sheet.surfaces[0])
        if got and got[0] == key:
            return got[1], got[2]
        im = open_rgb(sheet.file) if sheet.file else Image.new("RGB", (1024, 1024), (255, 255, 255))
        mask = None
        if todo and sheet.file:
            a = np.asarray(im)
            h, w = a.shape[:2]
            cloth = self.cloth(sheet, w, h)
            mask = np.zeros((h, w), bool)
            for c in todo:
                x0, y0, x1, y1 = c.box
                win, m = fabric.print_mask(a, cloth, (x0 * w, y0 * h, x1 * w, y1 * h), c.strength, c.whole)
                if win is not None:
                    mask[win] |= m
            im = Image.fromarray(clean(a, mask, cloth))
        self._cleaned[sheet.surfaces[0]] = key, im, mask
        return im, mask

    def lift(self, clean: Clean) -> Layer | None:
        """The maker's print as a design of its own, just where it was: it can then be moved and sized like any other."""
        sheet = self.sheet_of(clean.sheet)
        if sheet is None or not sheet.file or sheet.tiles != (1.0, 1.0):
            return None
        a = np.asarray(open_rgb(sheet.file))
        h, w = a.shape[:2]
        x0, y0, x1, y1 = clean.box
        win, m = fabric.print_mask(a, self.cloth(sheet, w, h), (x0 * w, y0 * h, x1 * w, y1 * h), clean.strength, clean.whole)
        if win is None or not m.any():
            return None
        without = np.asarray(self.clean_picture(sheet)[0])[win].astype(np.float32)
        rgba = fabric.print_alone(a[win].astype(np.float32), without, m)
        rgba[..., :3] *= sheet.tint
        # where that is on the item: the triangle under the middle of the print, and those near it
        tris = self.triangles(sheet)
        px = meshview.to_pixels(self.mesh.uv[tris], w, h) - [win[1].start, win[0].start]
        ys, xs = np.nonzero(rgba[..., 3] > .3)
        if not len(ys):
            return None
        mid = np.array([(xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2])
        inner = px.mean(1)
        i = int(np.argmin(np.hypot(*(inner - mid).T)))
        p = self.mesh.pos[self.mesh.tri[tris]]
        e1, e2 = px[i][1:] - px[i][0]
        det = e1[0] * e2[1] - e1[1] * e2[0]
        if abs(det) < 1e-9:
            return None
        per_cm = float((abs(det) / max(1e-9, self.mesh.area[tris[i]])) ** .5)
        b, c = np.linalg.solve(np.stack([e1, e2], 1), mid - px[i][0])
        b, c = np.clip([b, c], 0, 1)
        at = p[i][0] + b * (p[i][1] - p[i][0]) + c * (p[i][2] - p[i][0])
        reach = np.hypot(np.ptp(xs), np.ptp(ys)) / per_cm
        near = np.linalg.norm(p.mean(1) - at, axis=1) < reach
        on = near & (inner > [xs.min(), ys.min()]).all(1) & (inner < [xs.max(), ys.max()]).all(1)
        on &= self.mesh.face[tris] @ self.mesh.face[tris[i]] > .2
        n = (self.mesh.face[tris[on]] * self.mesh.area[tris[on]][:, None]).sum(0) if on.any() else self.mesh.face[tris[i]]
        right, up, out = up_and_right(n)
        # flattened as seen from the front, so that printing it there again gives the same
        per_cm = min(per_cm, 4000 / max(1e-6, 2 * reach))
        q = p - at
        flat = np.stack([q @ right, -(q @ up)], -1) * per_cm
        k = near & (self.mesh.face[tris] @ out > .12)
        k &= (px.max(1) > 0).all(1) & (px.min(1) < [m.shape[1], m.shape[0]]).all(1)
        if not k.any():
            return None
        flat, px = flat[k], px[k]
        lo = np.floor(flat.min((0, 1))) - 2
        gw, gh = (np.minimum(np.ceil(flat.max((0, 1))) + 3 - lo, 8000)).astype(int)
        art = np.zeros((gh, gw, 4), np.float32)
        for t, x, y, w3 in meshview.raster(flat - lo, 0, 0, gw, gh, .6):
            sx, sy = (px[t] * w3[..., None]).sum(1).T
            ok = (sx >= 0) & (sy >= 0) & (sx < m.shape[1] - 1) & (sy < m.shape[0] - 1)
            sx, sy, x, y = sx[ok], sy[ok], x[ok], y[ok]
            ix, iy = sx.astype(int), sy.astype(int)
            fx, fy = (sx - ix)[:, None], (sy - iy)[:, None]
            art[y, x] = ((rgba[iy, ix] * (1 - fx) + rgba[iy, ix + 1] * fx) * (1 - fy)
                         + (rgba[iy + 1, ix] * (1 - fx) + rgba[iy + 1, ix + 1] * fx) * fy)
        ys, xs = np.nonzero(art[..., 3] > .1)
        if not len(ys):
            return None
        X0, X1, Y0, Y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        shift = (np.array([(X0 + X1 - 1) / 2, (Y0 + Y1 - 1) / 2]) + lo) / per_cm
        art = art[Y0:Y1, X0:X1]
        art[..., 3] *= 255
        im = Image.fromarray(np.clip(art + .5, 0, 255).astype(np.uint8))
        at = at + right * shift[0] - up * shift[1]
        return Layer(im, tuple(float(v) for v in at), tuple(float(v) for v in out), round(float((X1 - X0) / per_cm), 2), weave=0.0,
                     source={"lifted": os.path.basename(sheet.image), "sheet": clean.sheet, "box": list(clean.box)})

    # -------------------------------------------------------------- designs
    def base_picture(self, sheet: Sheet, size: int) -> Image.Image:
        """The clean sheet as a picture that is shown exactly once, in the item's own colour."""
        im, _mask = self.clean_picture(sheet)
        long = max(im.size)
        w, h = max(1, round(im.width * size / long)), max(1, round(im.height * size / long))
        if sheet.tiles != (1.0, 1.0) or sheet.offset != (0.0, 0.0):
            # as DAZ Studio lays the picture several times over the item
            px = (np.arange(w) + .5) / w * sheet.tiles[0] + sheet.offset[0]
            py = (1 - (np.arange(h) + .5) / h) * sheet.tiles[1] + sheet.offset[1]
            tw, th = max(1, round(w / max(1, sheet.tiles[0]))), max(1, round(h / max(1, sheet.tiles[1])))
            a = np.asarray(im.resize((min(tw, im.width), min(th, im.height)), Image.LANCZOS))
            a = a[(((1 - py % 1.0) % 1.0) * a.shape[0]).astype(int)[:, None], ((px % 1.0) * a.shape[1]).astype(int)[None]]
            im = Image.fromarray(a)
        elif (w, h) != im.size:
            im = im.resize((w, h), Image.LANCZOS)
        if sheet.tint != (1.0,) * 3:
            im = im.point([int(i * t + .5) for t in sheet.tint for i in range(256)])
        return im

    def picture_with(self, sheet: Sheet, size: int, base: Image.Image | None = None, on: Image.Image | None = None):
        """(the sheet with all designs, how much of each pixel is covered by them or None). ``on``: the base with
        designs that are there already; the threads still come from ``base``."""
        im = base or self.base_picture(sheet, size)
        a, cover = None, None
        if on is not None and on is not im:
            a, cover = np.asarray(on).copy(), np.zeros((im.height, im.width), np.uint8)
        for layer in self.layers:
            for ys, xs, rgb, alpha in self._print(sheet, layer, im.width, im.height):
                if a is None:
                    a, cover = np.asarray(im).copy(), np.zeros((im.height, im.width), np.uint8)
                under = a[ys, xs].astype(np.float32)
                al = alpha[:, None]
                if layer.weave > 0:
                    rgb = rgb * self._weave(im, ys, xs, layer.weave)[:, None]
                a[ys, xs] = np.clip(under * (1 - al) + rgb * al + .5, 0, 255).astype(np.uint8)
                cover[ys, xs] = np.maximum(cover[ys, xs], (alpha * 255).astype(np.uint8))
        return (im, None) if a is None else (Image.fromarray(a), cover)

    @staticmethod
    def _weave(im, ys, xs, much):
        """Light and dark of the threads, without the cloth's colour."""
        y0, x0 = ys.min(), xs.min()
        g = np.asarray(im.crop((int(x0), int(y0), int(xs.max()) + 1, int(ys.max()) + 1)).convert("L"), np.float32)
        r = max(2, max(im.size) // 200)
        rel = (g + 12) / (fabric.blur(g, r) + 12)
        return np.clip(1 + (rel[ys - y0, xs - x0] - 1) * much * 1.4, .55, 1.5)

    def _print(self, sheet: Sheet, layer: Layer, w: int, h: int):
        """Where on the sheet the design lands: lots of (rows, columns, colours, opacity)."""
        tris = self.triangles(sheet)
        if not len(tris) or layer.width <= 0:
            return
        right, up, out = up_and_right(layer.facing)
        t = np.radians(layer.angle)
        r = right * np.cos(t) + up * np.sin(t)
        u = up * np.cos(t) - right * np.sin(t)
        high = layer.width * layer.art.height / max(1, layer.art.width)
        p = self.mesh.pos[self.mesh.tri[tris]] - np.asarray(layer.at, float)
        s, v, d = p @ r / layer.width, p @ u / high, p @ out
        # what faces the viewer and lies under the design, not the back or an arm behind it
        k = ((self.mesh.face[tris] @ out > .12) & (np.abs(d).min(1) < max(4.0, .6 * max(layer.width, high)))
             & (s.min(1) < .5) & (s.max(1) > -.5) & (v.min(1) < .5) & (v.max(1) > -.5))
        tris, s, v = tris[k], s[k], v[k]
        if not len(tris):
            return
        px = meshview.to_pixels(self.mesh.uv[tris], w, h)
        # the design at about the size it gets in the texture, else fine lines flicker
        e = px[:, 1] - px[:, 0]
        ds = np.hypot((s[:, 1] - s[:, 0]) * layer.width, (v[:, 1] - v[:, 0]) * high)
        per_cm = float(np.median(np.hypot(e[:, 0], e[:, 1]) / np.maximum(ds, 1e-6)))
        aw = int(np.clip(per_cm * layer.width * 1.15, 8, max(layer.art.width, 8)))
        ah = max(1, round(aw * layer.art.height / layer.art.width))
        art = layer.shown().convert("RGBA")
        if layer.mirror:
            art = art.transpose(Image.FLIP_LEFT_RIGHT)
        pic = np.asarray(art.convert("RGBa").resize((aw, ah), Image.LANCZOS), np.float32)
        pic = np.pad(pic, ((1, 1), (1, 1), (0, 0)))
        for i, x, y, b in meshview.raster(px, 0, 0, w, h, .75):
            gx = ((s[i] * b).sum(1) + .5) * aw + .5
            gy = (.5 - (v[i] * b).sum(1)) * ah + .5
            k = (gx > 0) & (gy > 0) & (gx < aw + 1) & (gy < ah + 1)
            if not k.any():
                continue
            gx, gy, x, y = gx[k], gy[k], x[k], y[k]
            # neighbours share the pixels of their common edge: each is printed once
            _at, one = np.unique(y.astype(np.int64) * w + x, return_index=True)
            gx, gy, x, y = gx[one], gy[one], x[one], y[one]
            ix, iy = gx.astype(int), gy.astype(int)
            fx, fy = (gx - ix)[:, None], (gy - iy)[:, None]
            c = ((pic[iy, ix] * (1 - fx) + pic[iy, ix + 1] * fx) * (1 - fy)
                 + (pic[iy + 1, ix] * (1 - fx) + pic[iy + 1, ix + 1] * fx) * fy)
            al = np.clip(c[:, 3] / 255, 0, 1)
            k = al > .004
            if k.any():
                yield y[k], x[k], np.clip(c[k, :3] / np.maximum(al[k], .004)[:, None], 0, 255), al[k] * layer.opacity

    # -------------------------------------------------------------- where to put it
    def spot(self, name: str, high: float = 0.0) -> tuple[tuple, tuple] | None:
        """(place, facing) of a usual place for a print. ``high``: how tall it is; it is moved down from the neck or up
        from the hem until all of it is on the cloth."""
        lo, hi = self.mesh.box()
        if self.mesh.flat:
            return ((0.0, 60.0, 0.0), (0.0, 0.0, 1.0))
        if name.endswith("sleeve"):
            return self._sleeve(1 if name.startswith("left") else -1)
        if name.endswith("side"):
            return self.around(((lo[0] + hi[0]) / 2, lo[1] + .4 * (hi[1] - lo[1]), hi[2]), 90 if name.startswith("left") else -90)
        back = name.startswith("back")
        x, share = {"front upper": (0, .68), "front middle": (0, .5), "front lower": (0, .2), "back upper": (0, .72),
                    "back middle": (0, .5), "back lower": (0, .2), "left chest": (.42, .68), "right chest": (-.42, .68)}.get(name, (0, .5))
        d = np.array([0, 0, 1.0 if back else -1.0])
        z = lo[2] - 50 if back else hi[2] + 50
        mid, half = (lo[0] + hi[0]) / 2, (hi[0] - lo[0]) / 2
        # a T-pose stretches the box over the sleeves: the body is about as wide as it is deep
        half = min(half, 1.0 * (hi[2] - lo[2]))
        for dx in (0, .12, -.12, .25, -.25, .45, -.45):              # trousers have nothing in the middle
            best = None
            for dy in (0, -.08, .08, -.16, .16, -.24, .24, -.32, .32):
                at = [mid + (x + dx) * half, lo[1] + (share + dy) * (hi[1] - lo[1]), z]
                h = meshview.hit(self.mesh, at, d)
                if not h:
                    continue
                fits = sum(meshview.hit(self.mesh, [at[0], at[1] + e * high / 2, z], d) is not None
                           for e in (-1.04, -.6, .6, 1.04))
                if best is None or fits > best[0]:
                    best = fits, h
                if fits == 4:
                    break
            if best:                    # too tall for the cloth here: still in the middle, where most of it fits
                return self.facing_at(best[1][0], best[1][1])
        return None

    def facing_at(self, point, triangle: int, around: float = 5.0) -> tuple[tuple, tuple]:
        """The mean direction of the cloth around a place, so that one fold does not tilt a print."""
        n = self.mesh.face[triangle]
        c = self.mesh.pos[self.mesh.tri].mean(1)
        k = (np.linalg.norm(c - point, axis=1) < around) & (self.mesh.face @ n > .3)
        m = (self.mesh.face[k] * self.mesh.area[k, None]).sum(0) if k.any() else n
        return tuple(float(v) for v in point), tuple(float(v) for v in m / max(np.linalg.norm(m), 1e-9))

    def slide(self, at, facing, dx: float, dy: float) -> tuple[tuple, tuple]:
        """(place, facing) so many cm to the right and up from a place, on the cloth again when there is some."""
        right, up, out = up_and_right(facing)
        p = np.asarray(at, float) + right * dx + up * dy
        h = meshview.hit(self.mesh, p + out * 12, -out)
        return self.facing_at(h[0], h[1]) if h else (tuple(float(v) for v in p), tuple(facing))

    def around(self, at, degrees: float) -> tuple[tuple, tuple] | None:
        """(place, facing) at the same height, so far around the body: 180 is the back of what is in front. Looked for from
        the inside, so that an arm beside the body is not in the way."""
        lo, hi = self.mesh.box()
        mid = np.array([(lo[0] + hi[0]) / 2, at[1], (lo[2] + hi[2]) / 2])
        a = np.arctan2(at[0] - mid[0], at[2] - mid[2]) + np.radians(degrees)
        d = np.array([np.sin(a), 0, np.cos(a)])
        h = meshview.hit(self.mesh, mid, d, inside=True)
        return self.facing_at(h[0], h[1]) if h else None

    def _sleeve(self, side: int) -> tuple[tuple, tuple] | None:
        """The outer side of the left (1) or right (-1) sleeve; None without sleeves."""
        lo, hi = self.mesh.box()
        mid, half, body = (lo[0] + hi[0]) / 2, (hi[0] - lo[0]) / 2, hi[2] - lo[2]
        if self.mesh.flat or half < body * 1.05:
            return None
        c = self.mesh.pos[self.mesh.tri].mean(1)
        x = (c[:, 0] - mid) * side

        def middle(a, b):
            k = (x > a) & (x <= b)
            return np.average(c[k], axis=0, weights=self.mesh.area[k] + 1e-9) if k.any() else None
        cut = body * .8 + (half - body * .8) / 2
        inner, outer = middle(body * .8, cut), middle(cut, half)
        if inner is None or outer is None:
            return None
        axis = outer - inner
        d = np.array([-axis[1], axis[0], 0.0]) * side
        d /= max(np.linalg.norm(d), 1e-9)
        at = (inner + outer) / 2
        h = meshview.hit(self.mesh, at + d * 60, -d)
        return self.facing_at(h[0], h[1]) if h else None

    def usual_width(self) -> float:
        lo, hi = self.mesh.box()
        return float(np.clip(.55 * min(hi[0] - lo[0], 1.7 * (hi[2] - lo[2]) if not self.mesh.flat else 60), 2, 24))

    def preview(self, size: int = 1024) -> dict:
        """{surface: picture} as the item will look."""
        out = {}
        for s in self.sheets:
            im, _c = self.picture_with(s, size)
            out.update(dict.fromkeys(s.surfaces, im))
        return out


def clean(a: np.ndarray, mask: np.ndarray, cloth: np.ndarray) -> np.ndarray:
    """The print taken off, a window around each at a time, so that large textures stay quick."""
    return fabric.fill(a, mask, cloth) if mask.any() else a


# ------------------------------------------------------------------ saving
def safe_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r'[^\w\-+&(). ]+', " ", name)).strip(" .")[:80] or "My design"


def own_folder(item_path: str) -> str:
    """Where the styles made for an item are."""
    d, name = os.path.split(item_path)
    return os.path.join(d, FOLDER, safe_name(os.path.splitext(name)[0]))


def places(item_path: str, name: str) -> tuple[str, str, str]:
    """(the library, the new style's file, the folder of its textures)"""
    from . import classify
    root = classify.daz_library_root(item_path)
    if not root:
        raise CantDo("This item is not in a DAZ library folder, so DAZ Studio could not find the new style.")
    folder = own_folder(item_path)
    item = os.path.basename(folder)
    return root, os.path.join(folder, safe_name(name) + ".duf"), os.path.join(root, *TEXTURES.split("/"), item, safe_name(name))


def free_name(item_path: str, name: str) -> str:
    """The name, with a number when there is a style of that name already."""
    base, n = safe_name(name), 1
    out = base
    while any(os.path.exists(p) for p in places(item_path, out)[1:]):
        n += 1
        out = "%s %d" % (base, n)
    return out


def _key(prefix: str, surface: str, channel: str, prop: str) -> str:
    where = "diffuse" if channel == COLOR else _EXTRA + quote(channel)
    return "%s%s:?%s/%s" % (prefix, quote(surface), where, prop)


class _Preset:
    """The new style: the one it started from, or the item's own look, with some channels changed."""

    def __init__(self, work: Work):
        src = work.look
        self.work = work
        self.doc = copy.deepcopy(src.doc) if src.preset else self._from_item(work)
        self.anims = self.doc["scene"].setdefault("animations", [])
        self.at: dict = {}
        for i, a in enumerate(self.anims):
            m = _ANIM.match(a.get("url") or "")
            if m:
                self.at[(m.group(1), unquote(m.group(3)), unquote(m.group(4)))] = i
        self.prefix = src.prefix

    @staticmethod
    def _from_item(work: Work) -> dict:
        src = work.item_look
        mats, anims, lib = [], [], []
        have = {_id(m.get("id")): m for m in src.doc.get("material_library") or []}
        for s, chans in src.surfaces.items():
            m = src.names[s]
            own = have.get(_id(m.get("url")))
            if own is not None and own not in lib:
                lib.append(own)
            new = {"url": m.get("url") or "#" + quote(s), "groups": [s]}
            uv = m.get("uv_set") or work.piece.uv
            if uv:
                new["uv_set"] = uv
            kinds = [{k: v for k, v in e.items() if k != "channels"} for e in m.get("extra") or [] if "channels" not in e]
            if kinds:
                new["extra"] = kinds
            mats.append(new)
            for name, c in chans.items():
                if c.value is not None:
                    anims.append({"url": _key("name://@selection#materials/", s, name, "value"), "keys": [[0, c.value]]})
                if c.image:
                    anims.append({"url": _key("name://@selection#materials/", s, name, "image_file"),
                                  "keys": [[0, quote(c.image)]]})
                    for side, i in (("horizontal", 0), ("vertical", 1)):
                        for prop, v in (("tiles", c.tiles[i]), ("tiling_offset", c.offset[i])):
                            anims.append({"url": _key("name://@selection#materials/", s, name,
                                                      "image_modification/%s_%s" % (side, prop)), "keys": [[0, v]]})
        return {"file_version": src.doc.get("file_version") or "0.6.0.0", "asset_info": {"type": "preset_material"},
                "image_library": copy.deepcopy(src.doc.get("image_library") or []), "material_library": copy.deepcopy(lib),
                "scene": {"materials": copy.deepcopy(mats), "animations": anims}}

    def put(self, surface: str, channel: str, prop: str, value) -> None:
        prefix = self.prefix.get(surface, "name://@selection#materials/")
        url = _key(prefix, surface, channel, prop)
        m = _ANIM.match(url)
        k = m.group(1), surface, unquote(m.group(4))
        keys = [[0, value]]
        if k in self.at:
            self.anims[self.at[k]]["keys"] = keys
        else:
            self.at[k] = len(self.anims)
            self.anims.append({"url": url, "keys": keys})

    def drop(self, surface: str, channel: str, prop: str) -> None:
        prefix = self.prefix.get(surface, "name://@selection#materials/")
        i = self.at.get((prefix, surface, unquote(_ANIM.match(_key(prefix, surface, channel, prop)).group(4))))
        if i is not None:
            self.anims[i]["keys"] = [[0, None]]
            self.anims[i]["gone"] = True

    def picture(self, surface: str, channel: str, url: str, tiles=(1, 1), offset=(0, 0)) -> None:
        self.drop(surface, channel, "image")
        self.put(surface, channel, "image_file", quote(url))
        self.put(surface, channel, "image_modification/horizontal_tiles", tiles[0])
        self.put(surface, channel, "image_modification/vertical_tiles", tiles[1])
        self.put(surface, channel, "image_modification/horizontal_tiling_offset", offset[0])
        self.put(surface, channel, "image_modification/vertical_tiling_offset", offset[1])

    def surface_known(self, surface: str) -> None:
        """A preset only touches surfaces it lists."""
        mats = self.doc["scene"].setdefault("materials", [])
        if not any(surface in (m.get("groups") or []) for m in mats):
            m = self.work.item_look.names.get(surface) or {}
            mats.append({"url": "#" + quote(surface), "groups": [surface],
                         "extra": [e for e in m.get("extra") or [] if "channels" not in e]})
            lib = self.doc.setdefault("material_library", [])
            if not any(str(x.get("id")) == surface for x in lib):
                lib.append({"id": surface})

    def write(self, path: str, root: str, images: dict) -> set:
        """Gives the pictures the style uses."""
        self.anims[:] = [a for a in self.anims if not a.pop("gone", False)]
        used = {unquote(str(k[1])) for a in self.anims if str(a.get("url", "")).endswith("/image_file")
                for k in a.get("keys") or [] if len(k) > 1 and k[1]}
        lib = self.doc.setdefault("image_library", [])
        self.doc["image_library"] = lib = [
            i for i in lib if len(i.get("map") or []) > 1 or any(unquote(m.get("url") or "") in used for m in i.get("map") or [])]
        for url, gamma in images.items():
            if url not in used:
                continue
            name = url.rsplit("/", 1)[-1]
            lib.append({"id": quote(name), "name": name, "map_gamma": gamma, "map": [{"url": quote(url), "label": name}]})
        kind = str((self.doc.get("asset_info") or {}).get("type") or "preset_material")
        if kind not in bases.MATERIAL_TYPES:
            kind = "preset_material"
        self.doc["asset_info"] = {
            "id": quote("/" + os.path.relpath(path, root).replace("\\", "/")), "type": kind,
            "contributor": {"author": "AssetLoom", "email": "", "website": ""}, "revision": "1.0",
            "modified": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        with open(path, "xb") as fh:                    # never over a file that is there
            fh.write(gzip.compress(json.dumps(self.doc, ensure_ascii=False).encode("utf-8")))
        return used


def _gamma(doc: dict, url: str) -> float:
    for im in doc.get("image_library") or []:
        if any(unquote(m.get("url") or "").lower() == url.lower() for m in im.get("map") or []):
            return im.get("map_gamma", 0)
    return 0


def save(work: Work, name: str, solid: bool = True, progress=lambda text: None) -> str:
    """Writes the new style and returns its file. ``solid``: lace and mesh are closed under a design. Nothing that is
    there already is touched; when something goes wrong, what was written so far is taken away again."""
    name = safe_name(name)
    root, path, folder = places(work.item_path, name)
    if os.path.exists(path) or os.path.exists(folder):
        raise CantDo('There is a style called "%s" for this item already.' % name)
    new: list[str] = []
    made_dirs: list[str] = []

    def folder_for(p):
        todo = []
        while not os.path.isdir(p):
            todo.append(p)
            p = os.path.dirname(p)
        for d in reversed(todo):
            os.mkdir(d)
            made_dirs.append(d)
    try:
        folder_for(folder)
        folder_for(os.path.dirname(path))
        _save(work, name, solid, progress, root, path, folder, new)
        return path
    except BaseException as e:
        for p in new + [path] * (path not in new and not isinstance(e, FileExistsError)):
            if os.path.isfile(p):
                os.remove(p)
        for d in reversed(made_dirs):
            try:
                os.rmdir(d)
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise CantDo("Windows does not let AssetLoom write in\n%s" % os.path.dirname(path)) from e
        if isinstance(e, OSError) and not isinstance(e, FileExistsError):
            raise CantDo("Could not write the new style: %s" % (e.strerror or e)) from e
        raise


def _save(work, name, solid, progress, root, path, folder, new):
    preset = _Preset(work)
    images: dict = {}
    written: dict = {}
    base_url = "/" + os.path.relpath(folder, root).replace("\\", "/")

    def write(im: Image.Image, what: str, gamma=0, key=None) -> str:
        if key is not None and key in written:
            return written[key]
        n, file = 1, what
        while os.path.join(folder, file + ".jpg") in new:
            n += 1
            file = "%s %d" % (what, n)
        p = os.path.join(folder, file + ".jpg")
        new.append(p)
        im.save(p, quality=95, subsampling=0)
        url = "%s/%s.jpg" % (base_url, file)
        images[url] = gamma
        if key is not None:
            written[key] = url
        return url

    changed = 0
    for n, sheet in enumerate(work.sheets):
        if sheet.image and not sheet.file:
            continue
        progress("Texture %d of %d" % (n + 1, len(work.sheets)))
        cleaned, mask = work.clean_picture(sheet)
        off = mask is not None and mask.any()
        size = min(MOST, max(max(cleaned.size) if sheet.file else 0, 4096))
        printed, cover = (None, None)
        if work.layers:
            quick, seen = work.picture_with(sheet, 256, Image.new("RGB", (256, 256)))
            if seen is not None:
                printed, cover = work.picture_with(sheet, size)
        if not off and cover is None:
            continue
        changed += 1
        title = safe_name(" ".join(sheet.surfaces[0].split("_")))[:40]
        clean_url = write(cleaned, title + " clean", _gamma(work.look.doc, sheet.image), sheet.image.lower()) if off and (
            cover is None or any(c.image.lower() == sheet.image.lower() for s in sheet.surfaces
                                 for k, c in work.surfaces[s].items() if k != COLOR)) else ""
        url = write(printed, title) if cover is not None else clean_url
        for s in sheet.surfaces:
            preset.surface_known(s)
            chans = work.surfaces[s]
            tiles = tuple(_number(chans.get(k), 1) for k in GLOBAL_TILES[:2])
            shift = tuple(_number(chans.get(k), 0) for k in GLOBAL_TILES[2:])
            bare = cover is not None and (tiles != (1, 1) or shift != (0, 0))
            if cover is not None:
                preset.picture(s, COLOR, url)
                preset.put(s, COLOR, "value", [1, 1, 1])
            else:
                c = chans[COLOR]
                preset.picture(s, COLOR, url, c.tiles, c.offset)
            if bare:                # the colour is laid out once now; the other pictures go on repeating by themselves
                for k in GLOBAL_TILES[:2]:
                    preset.put(s, k, "value", 1)
                for k in GLOBAL_TILES[2:]:
                    if k in chans:
                        preset.put(s, k, "value", 0)
            for ch, c in chans.items():
                if ch == COLOR or ch in GLOBAL_TILES:
                    continue
                f = work.file(c.image) if c.image else ""
                ct = tuple(a * b for a, b in zip(c.tiles, tiles)) if bare else c.tiles
                co = tuple(a + b for a, b in zip(c.offset, shift)) if bare else c.offset
                same = bool(c.image) and c.image.lower() == sheet.image.lower()
                cl = written.get(c.image.lower(), "") if c.image else ""
                if off and f and not cl and not same and not c.layered:
                    cl = _clean_other(work, sheet, mask, f, c.image, ch, title, write)
                closes = solid and ch == "Cutout Opacity" and (f or _number(c, 1) < 1)
                blocks = ch == "Translucency Weight" and _number(c, 0) > .02
                if cover is not None and (closes or blocks) and (f or not c.image):
                    # a print is not see-through: no light through it, and no holes of the lace in it
                    white = Image.new("L", (1024, 1024), 255)
                    under = open_rgb(os.path.join(folder, cl.rsplit("/", 1)[-1]) if cl else f).convert("L") if f else white
                    if closes and not f:
                        under = white.point(lambda v, o=_number(c, 1): int(v * o))
                    if ct != (1, 1) or co != (0, 0):
                        under = _laid_out(under, ct, co, size)
                    cov = Image.fromarray(cover).resize(under.size, Image.LANCZOS)
                    under = under.copy()
                    under.paste(255 if closes else 0, mask=cov)
                    u = write(under, "%s %s" % (title, ch.lower()), _gamma(work.look.doc, c.image) if c.image else 1,
                              (ch, c.image.lower(), sheet.surfaces[0], ct, co))
                    preset.picture(s, ch, u)
                    if closes and not f:
                        preset.put(s, ch, "value", 1)
                elif cl:
                    preset.picture(s, ch, cl, ct, co)
                elif bare and c.image:
                    for side, i in (("horizontal", 0), ("vertical", 1)):
                        preset.put(s, ch, "image_modification/%s_tiles" % side, ct[i])
                        preset.put(s, ch, "image_modification/%s_tiling_offset" % side, co[i])
    if not changed:
        raise CantDo("Nothing is changed yet: mark a print to remove, or add a design that touches the item.")
    progress("Style and picture")
    used = preset.write(path, root, images)
    new.append(path)                        # only now: a file that somebody else put there is not taken away
    for url in images:
        if url not in used:                 # was only needed on the way
            p = os.path.join(folder, url.rsplit("/", 1)[-1])
            os.remove(p)
            new.remove(p)
    look = work.preview(1024)
    facing = work.layers[0].facing if work.layers else None
    if facing is None and work.cleans:
        facing = _facing_of(work, work.cleans[0])
    pic = meshview.picture(work.mesh, look, 256, look_at=facing)
    for p, im in ((path + ".png", pic.resize((91, 91), Image.LANCZOS)), (path[:-4] + ".tip.png", pic)):
        new.append(p)
        im.save(p)
    recipe = to_recipe(work, name, folder, new)
    new.append(os.path.join(folder, RECIPE))
    with open(new[-1], "w", encoding="utf-8") as fh:
        json.dump(recipe, fh, indent=1)


def _laid_out(im, tiles, offset, size):
    a = np.asarray(im)
    x = ((np.arange(size) + .5) / size * tiles[0] + offset[0]) % 1.0
    y = (1 - ((1 - (np.arange(size) + .5) / size) * tiles[1] + offset[1]) % 1.0) % 1.0
    return Image.fromarray(a[(y * a.shape[0]).astype(int)[:, None], (x * a.shape[1]).astype(int)[None]])


def _clean_other(work, sheet, mask, file, image, channel, title, write) -> str:
    """The print is often in the bump or roughness map as well."""
    try:
        im = open_rgb(file)
    except (OSError, ValueError):
        return ""
    m = np.asarray(Image.fromarray(mask).convert("L").resize(im.size, Image.BOX)) > 60
    a = np.asarray(im)
    cloth = work.cloth(sheet, im.width, im.height)
    if not fabric.shows(a, m, cloth):
        return ""
    return write(Image.fromarray(clean(a, fabric.grow(m, 1) & cloth, cloth)), "%s %s clean" % (title, channel.lower()),
                 _gamma(work.look.doc, image), image.lower())


def _facing_of(work: Work, c: Clean):
    """Which way a cleaned place looks, to show it on the picture of the style."""
    s = work.sheet_of(c.sheet)
    if s is None:
        return None
    t = work.triangles(s)
    u, v = (c.box[0] + c.box[2]) / 2, 1 - (c.box[1] + c.box[3]) / 2
    if not len(t):
        return None
    i = t[np.argmin(np.hypot(*(work.mesh.uv[t].mean(1) - [u, v]).T))]
    return tuple(work.mesh.face[i])


# ------------------------------------------------------------------ going on with a saved design
def to_recipe(work: Work, name: str, folder: str, new: list) -> dict:
    layers = []
    for i, la in enumerate(work.layers, 1):
        p = os.path.join(folder, "layer %d.png" % i)
        new.append(p)
        la.art.save(p)
        gone = ""
        if la.gone is not None and la.gone.getbbox():
            gone = "layer %d erased.png" % i
            new.append(os.path.join(folder, gone))
            la.gone.save(new[-1])
        layers.append({"art": os.path.basename(p), "erased": gone, "at": la.at, "facing": la.facing, "width": la.width, "angle": la.angle,
                       "opacity": la.opacity, "weave": la.weave, "mirror": la.mirror, "source": la.source})
    return {"version": 1, "name": name, "item": os.path.basename(work.item_path), "piece": work.pieces.index(work.piece),
            "style": os.path.relpath(work.style_path, os.path.dirname(work.item_path)).replace("\\", "/") if work.style_path else "",
            "cleans": [vars(c) for c in work.cleans], "layers": layers}


def recipe_of(style_path: str) -> str:
    """The recipe of a style made here, "" for others."""
    d = os.path.dirname(style_path)
    if os.path.basename(os.path.dirname(d)) != FOLDER:
        return ""
    item = os.path.join(os.path.dirname(os.path.dirname(d)), os.path.basename(d) + ".duf")
    try:
        p = os.path.join(places(item, os.path.splitext(os.path.basename(style_path))[0])[2], RECIPE)
    except CantDo:
        return ""
    return p if os.path.isfile(p) else ""


def item_of(style_path: str) -> str:
    """The item a style made here belongs to."""
    d = os.path.dirname(style_path)
    up = os.path.dirname(os.path.dirname(d))
    try:
        return next((os.path.join(up, n) for n in os.listdir(up) if n.lower().endswith(".duf")
                     and safe_name(n[:-4]) == os.path.basename(d)), "")
    except OSError:
        return ""


def reopen(style_path: str, roots) -> Work:
    recipe = recipe_of(style_path)
    with open(recipe, encoding="utf-8") as fh:
        r = json.load(fh)
    item = item_of(style_path)
    if not item:
        raise CantDo("The item this design was made for is no longer there.")
    style = os.path.normpath(os.path.join(os.path.dirname(item), r["style"])) if r.get("style") else ""
    w = Work(item, roots, r.get("piece", 0), style if os.path.isfile(style) else "")
    w.cleans = [Clean(c["sheet"], tuple(c["box"]), c["strength"], c["whole"]) for c in r["cleans"]]
    for la in r["layers"]:
        with Image.open(os.path.join(os.path.dirname(recipe), la["art"])) as im:
            art = im.convert("RGBA")
        gone = None
        if la.get("erased"):
            with Image.open(os.path.join(os.path.dirname(recipe), la["erased"])) as im:
                gone = im.convert("L")
        w.layers.append(Layer(art, tuple(la["at"]), tuple(la["facing"]), la["width"], la["angle"], la["opacity"],
                              la["weave"], la["mirror"], la.get("source") or {}, gone))
    return w
