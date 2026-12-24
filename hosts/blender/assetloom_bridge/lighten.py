"""Make a heavy DAZ scene lighter to work in, and put it back for the final render.

* Small textures: every image bigger than the chosen size is swapped for a smaller copy kept in
  the AssetLoom data folder. The original files are only read. The image remembers its original,
  also in a saved .blend.
* Low subdivision: Blender's own Simplify, for the viewport only.
* Normal maps off: they slow down every frame in which a character moves. The nodes stay and remember
  where they were connected.
* Heaviest pieces: the meshes with the most faces in the viewport."""

import hashlib
import json
import os
import struct

import bpy

FULL = "assetloom_full"              # on an image: the path of its original
SIMPLIFY = "assetloom_simplify"      # on a scene: its Simplify settings before
NORMALS = "assetloom_normals"        # on a Normal Map node: what it was connected to
PLAIN = "AssetLoom Plain Normal"     # the node that stands in for them
_sizes = {}


# ------------------------------------------------------------------ textures
def image_size(path):
    """(width, height) from the file's first bytes, without loading the picture; None if unknown."""
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
        if key not in _sizes:
            with open(path, "rb") as fh:
                _sizes[key] = _header(fh)
        return _sizes[key]
    except (OSError, struct.error):
        return None


def _header(fh):
    head = fh.read(26)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    if head[:2] != b"\xff\xd8":
        return None
    fh.seek(2)
    while True:                                  # JPEG: walk the segments to the frame header
        b = fh.read(1)
        if not b:
            return None
        if b != b"\xff":
            continue
        while b == b"\xff":
            b = fh.read(1)
        mark = b[0] if b else 0xD9
        if mark in (0xD9, 0xDA):
            return None
        if mark == 0x01 or 0xD0 <= mark <= 0xD8:
            continue
        size, = struct.unpack(">H", fh.read(2))
        if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
            _bits, h, w = struct.unpack(">BHH", fh.read(5))
            return w, h
        fh.seek(size - 2, 1)


def scene_images():
    """The images that materials use from single files on the drive."""
    return [i for i in bpy.data.images
            if i.source == "FILE" and i.filepath and i.users and not i.packed_file and not i.library]


def full_path(img):
    return bpy.path.abspath(img.get(FULL) or img.filepath)


def is_small(img):
    return bool(img.get(FULL))


def to_shrink(limit):
    """Images whose original is bigger than the limit. Unknown formats are looked at when their turn comes."""
    out = []
    for i in scene_images():
        size = image_size(full_path(i))
        if size is None and not os.path.isfile(full_path(i)):
            continue                             # missing: nothing to make smaller
        if size is None or max(size) > limit:
            out.append(i)
    return out


def memory(images=None):
    """Rough memory for the images as they are now, in bytes (4 bytes a pixel)."""
    total = 0
    for i in (scene_images() if images is None else images):
        w, h = image_size(bpy.path.abspath(i.filepath)) or (0, 0)
        total += w * h * 4
    return total


def _point(img, path):
    """Another file for the image, with its colour settings kept."""
    space, alpha = img.colorspace_settings.name, img.alpha_mode
    img.filepath = path
    if img.colorspace_settings.name != space:
        img.colorspace_settings.name = space
    if img.alpha_mode != alpha:
        img.alpha_mode = alpha
    img.reload()


def shrink(img, limit, folder):
    """Swap one image for a copy of at most limit pixels. True when it is small now."""
    src = full_path(img)
    st = os.stat(src)
    ext = os.path.splitext(src)[1].lower()
    jpeg = ext in (".jpg", ".jpeg")
    name = hashlib.sha1(("%s|%d|%d" % (os.path.normcase(src), st.st_mtime, st.st_size)).encode("utf-8")).hexdigest()
    dest = os.path.join(folder, "%s-%d%s" % (name[:20], limit, ".jpg" if jpeg else ".png"))
    if not os.path.isfile(dest):
        os.makedirs(folder, exist_ok=True)
        tmp = bpy.data.images.load(src, check_existing=False)
        try:
            w, h = tmp.size
            if not w or tmp.is_float or max(w, h) <= limit:
                return False                     # unreadable, HDR, or small already
            f = limit / max(w, h)
            tmp.scale(max(1, round(w * f)), max(1, round(h * f)))
            part = dest + (".part.jpg" if jpeg else ".part.png")
            tmp.filepath_raw = part
            tmp.file_format = "JPEG" if jpeg else "PNG"
            tmp.save()
            os.replace(part, dest)               # a copy is there completely or not at all
        finally:
            bpy.data.images.remove(tmp)
    if not img.get(FULL):
        img[FULL] = img.filepath
    _point(img, dest)
    return True


def restore():
    """(images back to their originals, originals that are gone)."""
    back, gone = 0, 0
    for img in bpy.data.images:
        if not img.get(FULL):
            continue
        if not os.path.isfile(full_path(img)):
            gone += 1                            # keep the small copy rather than show pink
            continue
        path = img[FULL]
        del img[FULL]
        _point(img, path)
        back += 1
    return back, gone


# ------------------------------------------------------------------ subdivision
def simplify(scene, on):
    r = scene.render
    if on and SIMPLIFY not in scene:
        scene[SIMPLIFY] = [int(r.use_simplify), int(r.simplify_subdivision)]
        r.use_simplify, r.simplify_subdivision = True, 0
    elif not on and SIMPLIFY in scene:
        used, level = scene[SIMPLIFY]
        r.use_simplify, r.simplify_subdivision = bool(used), int(level)
        del scene[SIMPLIFY]


# ------------------------------------------------------------------ normal maps
def _trees():
    return [m.node_tree for m in bpy.data.materials if m.node_tree and not m.library] + \
           [g for g in bpy.data.node_groups if g.type == "SHADER" and not g.library]


def normals_off():
    return any(PLAIN in t.nodes for t in _trees())


def switch_normals(on):
    """Take the normal maps out of the materials, or connect them again. Returns how many."""
    count = 0
    for tree in _trees():
        for node in [n for n in tree.nodes if n.type == "NORMAL_MAP"]:
            if not on and NORMALS not in node:
                links = [x for x in node.outputs[0].links]
                if not links:
                    continue
                plain = tree.nodes.get(PLAIN)
                if plain is None:
                    plain = tree.nodes.new("ShaderNodeNewGeometry")
                    plain.name = plain.label = PLAIN
                    plain.location = (node.location.x, node.location.y - 200)
                ends = [(x.to_node.name, x.to_socket.identifier, x.to_socket) for x in links]
                node[NORMALS] = json.dumps([e[:2] for e in ends])
                for _n, _s, socket in ends:          # a link into a socket takes the place of the old one
                    tree.links.new(plain.outputs["Normal"], socket)
                count += 1
            elif on and NORMALS in node:
                for name, ident in json.loads(node[NORMALS]):
                    to = tree.nodes.get(name)
                    socket = next((s for s in to.inputs if s.identifier == ident), None) if to else None
                    # something else was connected there meanwhile: that stays
                    if socket and socket.links and socket.links[0].from_node.name == PLAIN:
                        tree.links.new(node.outputs[0], socket)
                del node[NORMALS]
                count += 1
        plain = tree.nodes.get(PLAIN)
        if on and plain is not None:
            tree.nodes.remove(plain)
    return count


# ------------------------------------------------------------------ heavy meshes
def faces(ob, scene):
    """About how many faces the viewport draws for a mesh."""
    n, r = len(ob.data.polygons), scene.render
    for m in ob.modifiers:
        if m.show_viewport and m.type in ("SUBSURF", "MULTIRES"):
            n *= 4 ** (min(m.levels, r.simplify_subdivision) if r.use_simplify else m.levels)
    return n


def heaviest(scene, count=5):
    """[(object, faces)] most first, those switched off in the viewport included."""
    obs = [(o, faces(o, scene)) for o in scene.objects if o.type == "MESH"]
    return sorted((x for x in obs if x[1] >= 20000), key=lambda x: -x[1])[:count]


def short(n):
    return "%.1f M" % (n / 1e6) if n >= 1e6 else "%d k" % (n / 1000)


# ------------------------------------------------------------------ operators and panel
def _folder():
    from . import home_dir
    return os.path.join(home_dir(), "small-textures")


class ASSETLOOM_OT_small_textures(bpy.types.Operator):
    """Swap big textures for smaller copies while you work. Your files are not changed. Esc stops"""
    bl_idname = "assetloom.small_textures"
    bl_label = "Small Textures"
    limit: bpy.props.IntProperty(default=1024, min=64, max=8192)

    def invoke(self, context, event):
        self._start(context)
        if not self.todo:
            return self._end(context)
        wm = context.window_manager
        wm.progress_begin(0, len(self.todo))
        self.timer = wm.event_timer_add(0.01, window=context.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            return self._end(context)
        if event.type == "TIMER":
            self._one()
            context.window_manager.progress_update(self.at)
            if self.at >= len(self.todo):
                return self._end(context)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        self._start(context)
        while self.at < len(self.todo):
            self._one()
        return self._end(context)

    def _start(self, context):
        self.todo = [i.name for i in to_shrink(self.limit)]
        self.at = self.done = self.failed = 0
        self.timer, self.folder = None, _folder()

    def _one(self):
        img = bpy.data.images.get(self.todo[self.at])
        self.at += 1
        try:
            self.done += bool(img and shrink(img, self.limit, self.folder))
        except (OSError, RuntimeError) as e:
            self.failed += 1
            print("AssetLoom: no small copy of %s: %s" % (self.todo[self.at - 1], e))

    def _end(self, context):
        if self.timer is not None:
            context.window_manager.event_timer_remove(self.timer)
            context.window_manager.progress_end()
        msg = "%d texture(s) are small now" % self.done if self.done else "No texture is bigger than %d" % self.limit
        if self.failed:
            msg += ", %d could not be read" % self.failed
        self.report({"WARNING" if self.failed else "INFO"}, msg)
        return {"FINISHED"}


class ASSETLOOM_OT_full_textures(bpy.types.Operator):
    """Go back to the original textures, for the final render"""
    bl_idname = "assetloom.full_textures"
    bl_label = "Original Textures"

    def execute(self, context):
        back, gone = restore()
        self.report({"WARNING" if gone else "INFO"}, "%d texture(s) are back to full size%s" % (
            back, ", %d originals were not found" % gone if gone else ""))
        return {"FINISHED"}


class ASSETLOOM_OT_simplify(bpy.types.Operator):
    """Show meshes without subdivision while you work. The render keeps its own subdivision"""
    bl_idname = "assetloom.low_subdivision"
    bl_label = "Low Subdivision"
    bl_options = {"REGISTER", "UNDO"}
    on: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        simplify(context.scene, self.on)
        return {"FINISHED"}


class ASSETLOOM_OT_normal_maps(bpy.types.Operator):
    """Leave normal maps out while you pose and animate: characters move more smoothly in Material Preview and
    Rendered view. Turn them on again for the final render"""
    bl_idname = "assetloom.normal_maps"
    bl_label = "Normal Maps"
    bl_options = {"REGISTER", "UNDO"}
    on: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        n = switch_normals(self.on)
        self.report({"INFO"}, "%d normal map(s) are %s" % (n, "back" if self.on else "off") if n else
                    "No normal maps in this scene")
        return {"FINISHED"}


class ASSETLOOM_PT_lighten(bpy.types.Panel):
    bl_label = "Lighter Scene"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AssetLoom"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        col, scene = self.layout.column(), context.scene
        images = scene_images()
        small = sum(1 for i in images if is_small(i))
        col.label(text="%d textures, about %.1f GB" % (len(images), memory(images) / 1024 ** 3), icon="TEXTURE")
        row = col.row(align=True)
        for limit, text in ((1024, "1K"), (2048, "2K")):
            row.operator("assetloom.small_textures", text=text).limit = limit
        sub = row.row(align=True)
        sub.enabled = small > 0
        sub.operator("assetloom.full_textures", text="Original")
        if small:
            col.label(text="%d are small, in renders too" % small, icon="INFO")
        on = SIMPLIFY in scene
        col.operator("assetloom.low_subdivision", text="Low Subdivision", depress=on, icon="MOD_SUBSURF").on = not on
        off = normals_off()
        col.operator("assetloom.normal_maps", text="Normal Maps Off", depress=off, icon="NORMALS_FACE").on = off
        if off:
            col.label(text="They are off in renders too", icon="INFO")
        heavy = heaviest(scene)
        if heavy:
            col.separator()
            col.label(text="Most faces in the viewport:")
            for ob, n in heavy:
                row = col.row(align=True)
                row.label(text=ob.name)
                sub = row.row()
                sub.alignment = "RIGHT"
                sub.label(text=short(n))
                row.prop(ob, "hide_viewport", text="", emboss=False)


CLASSES = (ASSETLOOM_OT_small_textures, ASSETLOOM_OT_full_textures, ASSETLOOM_OT_simplify, ASSETLOOM_OT_normal_maps, ASSETLOOM_PT_lighten)
