"""Realtime 3D viewer (OpenGL 3.3 core) for models, materials and HDRIs.

* Models: OBJ, glTF/GLB, STL, PLY, OFF, DAE load directly (trimesh). FBX, .blend,
  USD and Alembic are converted to GLB once with background Blender and cached.
* Materials: shown on a sphere / cube / plane / torus with basecolor, normal,
  roughness, metallic and AO maps.
* HDRIs: shown as the environment, lighting a chrome and a white ball. The
  environment also lights models and materials (image based reflections).

Controls: left-drag orbit, right/middle-drag pan, wheel zoom, double-click reset,
W wireframe, G grid, R auto-rotate.
"""
from __future__ import annotations

import ctypes
import math
import os

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QPoint, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

from .. import applog

try:
    from OpenGL import GL
except Exception:  # PyOpenGL missing: the panel shows a message instead
    GL = None

DIRECT_FORMATS = {".obj", ".glb", ".gltf", ".stl", ".ply", ".off", ".dae"}
CONVERT_FORMATS = {".fbx", ".blend", ".usd", ".usda", ".usdc", ".usdz", ".abc", ".3ds", ".x3d"}


def configure_default_format():
    """Call before QApplication is created: request a 3.3 core context (needed on macOS)."""
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)


# ------------------------------------------------------------------ geometry
class Part:
    def __init__(self, pos, nor, uv, idx, image=None, color=(0.8, 0.8, 0.8)):
        self.pos = np.ascontiguousarray(pos, np.float32)
        self.nor = np.ascontiguousarray(nor, np.float32)
        self.uv = np.ascontiguousarray(uv if uv is not None else np.zeros((len(pos), 2)), np.float32)
        self.idx = np.ascontiguousarray(idx, np.uint32)
        self.tan = compute_tangents(self.pos, self.nor, self.uv, self.idx)
        self.image = image          # PIL image or None (falls back to asset maps)
        self.color = color
        self.vao = None
        self.count = len(self.idx)
        self.tex = None


def compute_tangents(pos, nor, uv, idx):
    tan = np.zeros_like(pos)
    if len(idx) < 3:
        return np.tile(np.array([1, 0, 0], np.float32), (len(pos), 1))
    tri = idx.reshape(-1, 3)
    p0, p1, p2 = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    t0, t1, t2 = uv[tri[:, 0]], uv[tri[:, 1]], uv[tri[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = t1 - t0, t2 - t0
    r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(r) < 1e-12, 1e-12, r)
    t = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]
    for k in range(3):
        np.add.at(tan, tri[:, k], t)
    tan -= nor * np.sum(tan * nor, axis=1, keepdims=True)
    ln = np.linalg.norm(tan, axis=1, keepdims=True)
    fallback = np.cross(nor, np.array([0, 1, 0.001], np.float32))
    tan = np.where(ln > 1e-8, tan / np.maximum(ln, 1e-8), fallback)
    return tan.astype(np.float32)


def _normals(geom) -> np.ndarray:
    """The normals from the file, or worked out here: without scipy, trimesh goes through a model without them
    point by point, which takes minutes for a large one."""
    if "vertex_normals" in geom._cache:
        return np.asarray(geom.vertex_normals, np.float64)
    v, f = np.nan_to_num(np.asarray(geom.vertices, np.float64)), np.asarray(geom.faces)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])          # larger triangles count for more
    return np.stack([np.bincount(f.reshape(-1), np.repeat(n[:, i], 3), len(v)) for i in range(3)], 1)


def load_parts(path: str) -> list[Part]:
    from ..model_preview import load_scene
    scene = load_scene(path)
    parts = []
    for node in scene.graph.nodes_geometry:
        transform, gname = scene.graph[node]
        geom = scene.geometry.get(gname)
        if geom is None or not hasattr(geom, "faces") or len(geom.faces) == 0:
            continue
        v = np.asarray(geom.vertices, np.float64)
        faces = np.asarray(geom.faces)
        if not np.isfinite(v).all():            # points of a damaged file that are no numbers would hide all of it
            faces = faces[np.isfinite(v[faces]).all(axis=(1, 2))]
            v = np.nan_to_num(v, posinf=0.0, neginf=0.0)
        v = (np.c_[v, np.ones(len(v))] @ np.asarray(transform).T)[:, :3]
        n = np.nan_to_num(_normals(geom)) @ np.asarray(transform)[:3, :3].T
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        uv, image, color = None, None, (0.8, 0.8, 0.8)
        vis = geom.visual
        if getattr(vis, "kind", None) == "texture" and getattr(vis, "uv", None) is not None \
                and len(vis.uv) == len(v):
            uv = np.asarray(vis.uv)
            mat = getattr(vis, "material", None)
            image = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
            bc = getattr(mat, "baseColorFactor", None)
            if bc is None:
                bc = getattr(mat, "diffuse", None)
            if bc is not None and len(bc) >= 3:
                bc = np.asarray(bc, np.float32)
                color = tuple((bc[:3] / (255.0 if bc.max() > 1 else 1.0)).tolist())
        elif getattr(vis, "kind", None) == "face" or getattr(vis, "kind", None) == "vertex":
            try:
                c = np.asarray(vis.main_color, np.float32)[:3] / 255.0
                color = tuple(c.tolist())
            except Exception:
                pass
        parts.append(Part(v, n, uv, faces.reshape(-1), image, color))
    return parts


def primitive_parts(kind: str) -> list[Part]:
    from ..create_models import primitive
    m = primitive(kind, 2.0, 64)
    pos, nor, uv, idx = m.arrays()
    return [Part(pos, nor, uv, idx)]


# ------------------------------------------------------------------ GL helpers
VERT = """
#version 330 core
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNor;
layout(location=2) in vec2 aUV; layout(location=3) in vec3 aTan;
uniform mat4 uMVP; uniform mat4 uModel; uniform float uUVScale;
out vec3 vPos; out vec3 vNor; out vec2 vUV; out vec3 vTan;
void main(){ vPos = (uModel*vec4(aPos,1)).xyz; vNor = mat3(uModel)*aNor; vTan = mat3(uModel)*aTan;
  vUV = aUV*uUVScale; gl_Position = uMVP*vec4(aPos,1); }
"""
FRAG = """
#version 330 core
in vec3 vPos; in vec3 vNor; in vec2 vUV; in vec3 vTan;
uniform sampler2D tBase; uniform sampler2D tNormal; uniform sampler2D tRough;
uniform sampler2D tMetal; uniform sampler2D tAO; uniform sampler2D tEnv;
uniform int hasBase, hasNormal, hasRough, hasMetal, hasAO, hasEnv;
uniform vec3 uColor; uniform vec3 uTint; uniform vec3 uCam; uniform float uRough, uMetal, uEnvRot, uExposure;
uniform int uWire;
uniform bool uStrands, uEyes, uSkin;
uniform float uAlphaClip;                       // with a texture: what is more see-through than this is left out
uniform vec4 uCut; uniform float uCutAbove;     // what is nearer than uCut.w along uCut.xyz and higher than uCutAbove is left out
out vec4 frag;
const float PI = 3.14159265;
vec2 eq(vec3 d){ float u = atan(d.x, -d.z)/(2.0*PI) + 0.5 + uEnvRot; float v = acos(clamp(d.y,-1.0,1.0))/PI;
  return vec2(u, 1.0 - v); }
vec3 studio(vec3 d, float r){ float t = d.y*0.5+0.5; vec3 c = mix(vec3(0.18,0.17,0.16), vec3(0.85,0.87,0.9), smoothstep(0.0,1.0,t));
  c += vec3(2.0)*pow(max(dot(d, normalize(vec3(0.5,0.8,0.4))),0.0), mix(200.0, 4.0, r)); return c; }
vec3 env(vec3 d, float r){ if(hasEnv==1){ return textureLod(tEnv, eq(d), r*7.0).rgb; } return studio(d, r); }
void main(){
  if(uCut.w > 0.0 && vPos.y > uCutAbove && dot(vPos - uCam, uCut.xyz) < uCut.w) discard;
  if(uAlphaClip > 0.0 && hasBase==1 && uStrands){
    // Design's strand coverage, including the opacity lost in smaller mip levels.
    vec2 pixels = vUV * vec2(textureSize(tBase, 0));
    vec2 dx = dFdx(pixels), dy = dFdy(pixels);
    float level = .5 * log2(max(1., max(dot(dx,dx),dot(dy,dy))));
    float alpha = texture(tBase, vUV).a;
    float coverage = (alpha * (1. + level * .25) - uAlphaClip) / max(fwidth(alpha), .08) + .5;
    if(coverage < .02) discard;
  } else if(uAlphaClip > 0.0 && hasBase==1 && texture(tBase, vUV).a < uAlphaClip) discard;
  if(uWire==1){ frag = vec4(0.95,0.6,0.2,1); return; }
  vec3 N = normalize(vNor);
  if(!gl_FrontFacing) N = -N;
  if(hasNormal==1){ vec3 T = normalize(vTan - N*dot(N,vTan)); vec3 B = cross(N,T);
    vec3 tn = texture(tNormal, vUV).xyz*2.0-1.0; N = normalize(mat3(T,B,N)*tn); }
  vec3 base = hasBase==1 ? pow(texture(tBase, vUV).rgb, vec3(2.2)) * uTint : pow(uColor, vec3(2.2));
  float rough = hasRough==1 ? texture(tRough, vUV).r : uRough;
  float metal = hasMetal==1 ? texture(tMetal, vUV).r : uMetal;
  if(uEyes) rough = .35;
  float ao = hasAO==1 ? texture(tAO, vUV).r : 1.0;
  vec3 V = normalize(uCam - vPos); vec3 R = reflect(-V, N);
  vec3 F0 = mix(vec3(0.04), base, metal);
  float NdV = max(dot(N,V), 0.0);
  vec3 F = F0 + (max(vec3(1.0-rough), F0) - F0)*pow(1.0-NdV, 5.0);
  vec3 diffuse = env(N, 1.0) * base * (1.0-metal);
  vec3 spec = env(R, rough) * F;
  // two direct lights for definition
  vec3 L1 = normalize(vec3(0.6,0.8,0.5)); vec3 L2 = normalize(vec3(-0.7,0.3,-0.4));
  vec3 direct = vec3(0.0);
  for(int i=0;i<2;i++){ vec3 L = i==0?L1:L2; float k = i==0?1.6:0.5; vec3 H = normalize(L+V);
    float NdL = max(dot(N,L),0.0); float sh = pow(max(dot(N,H),0.0), 2.0/max(rough*rough,0.002)-2.0+1.0);
    // Skin scatters some incident light across the terminator, as in Design.
    vec3 wrap = vec3(.34,.16,.10);
    vec3 light = uSkin ? clamp((vec3(dot(N,L))+wrap)/(1.+wrap),0.,1.) : vec3(NdL);
    direct += k*(light*base*(1.0-metal)/PI*2.0 + NdL*F*sh*(1.0-rough)*0.5); }
  vec3 col = (diffuse*0.9 + spec + direct*(hasEnv==1?0.35:1.0)) * ao * uExposure;
  if(uEyes && hasBase==1){
    // The opaque preview omits the clear DAZ cornea. Reflect the studio key on the iris layer.
    float glint = pow(max(dot(N,normalize(V+L1)),0.), 2./(.035*.035));
    col += vec3(glint * 1.4);
  }
  col = col/(col+vec3(1.0)); col = pow(col, vec3(1.0/2.2));
  frag = vec4(col, 1.0);
}
"""
BG_VERT = """
#version 330 core
layout(location=0) in vec2 aPos; out vec2 vP;
void main(){ vP = aPos; gl_Position = vec4(aPos, 0.9999, 1); }
"""
BG_FRAG = """
#version 330 core
in vec2 vP; uniform mat4 uInvVP; uniform sampler2D tEnv; uniform int hasEnv; uniform float uEnvRot, uExposure;
out vec4 frag; const float PI = 3.14159265;
void main(){
  if(hasEnv==0){ float t = vP.y*0.5+0.5; frag = vec4(mix(vec3(0.10), vec3(0.20,0.21,0.23), t), 1); return; }
  vec4 a = uInvVP*vec4(vP, 1, 1); vec4 b = uInvVP*vec4(vP, -1, 1);
  vec3 d = normalize(a.xyz/a.w - b.xyz/b.w);
  float u = atan(d.x, -d.z)/(2.0*PI) + 0.5 + uEnvRot; float v = acos(clamp(d.y,-1.0,1.0))/PI;
  vec3 c = textureLod(tEnv, vec2(u, 1.0-v), 1.5).rgb * uExposure; c = c/(c+vec3(1.0));
  frag = vec4(pow(c, vec3(1.0/2.2)), 1);
}
"""
GRID_VERT = """
#version 330 core
layout(location=0) in vec3 aPos; uniform mat4 uMVP; void main(){ gl_Position = uMVP*vec4(aPos,1); }
"""
GRID_FRAG = """
#version 330 core
uniform vec4 uColor; out vec4 frag; void main(){ frag = uColor; }
"""


def _compile(vs, fs):
    def sh(src, kind):
        s = GL.glCreateShader(kind)
        GL.glShaderSource(s, src)
        GL.glCompileShader(s)
        if not GL.glGetShaderiv(s, GL.GL_COMPILE_STATUS):
            raise RuntimeError(GL.glGetShaderInfoLog(s).decode())
        return s
    p = GL.glCreateProgram()
    GL.glAttachShader(p, sh(vs, GL.GL_VERTEX_SHADER))
    GL.glAttachShader(p, sh(fs, GL.GL_FRAGMENT_SHADER))
    GL.glLinkProgram(p)
    if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
        raise RuntimeError(GL.glGetProgramInfoLog(p).decode())
    return p


def _perspective(fov, aspect, near, far):
    f = 1 / math.tan(math.radians(fov) / 2)
    m = np.zeros((4, 4), np.float32)
    m[0, 0], m[1, 1] = f / aspect, f
    m[2, 2], m[2, 3] = (far + near) / (near - far), 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def _look_at(eye, target, up=(0, 1, 0)):
    eye, target, up = (np.asarray(x, np.float32) for x in (eye, target, up))
    f = target - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= max(np.linalg.norm(s), 1e-9)
    u = np.cross(s, f)
    m = np.eye(4, dtype=np.float32)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def _image_to_tex(img: Image.Image, srgb_mip=True, hdr=None):
    tex = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    if hdr is not None:
        h, w = hdr.shape[:2]
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB16F, w, h, 0, GL.GL_RGB, GL.GL_FLOAT,
                        np.ascontiguousarray(hdr[::-1], np.float32))
    else:
        img = img.convert("RGBA")
        if max(img.size) > 2048:
            img.thumbnail((2048, 2048))
        data = np.asarray(img.transpose(Image.FLIP_TOP_BOTTOM), np.uint8)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, img.width, img.height, 0, GL.GL_RGBA,
                        GL.GL_UNSIGNED_BYTE, data)
    GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T,
                       GL.GL_CLAMP_TO_EDGE if hdr is not None else GL.GL_REPEAT)
    return tex


# ------------------------------------------------------------------ smooth edges
SMOOTH_VERT = """
#version 330 core
layout(location=0) in vec2 aPos; out vec2 vUV;
void main(){ vUV = aPos*.5 + .5; gl_Position = vec4(aPos, 0, 1); }
"""
SMOOTH_FRAG = """
#version 330 core
in vec2 vUV; uniform sampler2D tPic; out vec4 frag;
void main(){ frag = vec4(texture(tPic, vUV).rgb, 1); }
"""
MANY_PIXELS = 3_000_000             # a view larger than this is not drawn at twice its size


class Smooth:
    """Draws a view larger and with several samples for each pixel, then takes the mean: edges without steps. The samples that a
    QOpenGLWidget is asked for are not enough: some graphics drivers leave them out."""

    def __init__(self):
        self.size, self.bad, self.told, self.prog = None, False, False, None

    def _make(self, w, h) -> bool:
        self.drop()
        most = int(GL.glGetIntegerv(GL.GL_MAX_SAMPLES))
        k = 2 if w * h <= MANY_PIXELS else 1
        for scale, samples in ((k, min(most, 4 if k == 2 else 8)), (1, min(most, 4)), (2, 0)):
            W, H = w * scale, h * scale
            self.all, self.pic = GL.glGenFramebuffers(1), GL.glGenFramebuffers(1)
            self.buffers = [GL.glGenRenderbuffers(1), GL.glGenRenderbuffers(1)]
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.all)
            for b, kind, at in zip(self.buffers, (GL.GL_RGBA8, GL.GL_DEPTH_COMPONENT24), (GL.GL_COLOR_ATTACHMENT0, GL.GL_DEPTH_ATTACHMENT)):
                GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, b)
                GL.glRenderbufferStorageMultisample(GL.GL_RENDERBUFFER, samples, kind, W, H)
                GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, at, GL.GL_RENDERBUFFER, b)
            ok = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
            self.tex = GL.glGenTextures(1)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, W, H, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
            for name, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                            (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, name, v)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.pic)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.tex, 0)
            ok = ok and GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
            self.size, self.big = (w, h), (W, H)
            if ok:
                if self.prog is None:
                    self.prog = _compile(SMOOTH_VERT, SMOOTH_FRAG)
                if not self.told:
                    self.told = True
                    applog.log("3D view: %d x %d, drawn %d times as large with %d samples" % (w, h, scale, samples))
                return True
            self.drop()
        return False

    def drop(self) -> None:
        if self.size is not None:
            GL.glDeleteFramebuffers(2, [self.all, self.pic])
            GL.glDeleteRenderbuffers(2, self.buffers)
            GL.glDeleteTextures([self.tex])
            self.size = None

    def begin(self, view) -> None:
        """What is drawn from here on goes to the large picture."""
        r = view.devicePixelRatioF()
        w, h = max(int(view.width() * r), 1), max(int(view.height() * r), 1)
        if not self.bad and self.size != (w, h):
            try:
                self.bad = not self._make(w, h)
            except Exception as e:              # an old graphics card: as the window draws it
                applog.log("3D view: no smooth edges: %s" % e)
                self.bad, self.size = True, None
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, view.defaultFramebufferObject() if self.bad else self.all)
        GL.glViewport(0, 0, *((w, h) if self.bad else self.big))
        GL.glEnable(GL.GL_MULTISAMPLE)

    def end(self, view) -> None:
        if self.bad:
            GL.glColorMask(False, False, False, True)           # else the window shows through hair
            GL.glClear(GL.GL_COLOR_BUFFER_BIT)
            GL.glColorMask(True, True, True, True)
            return
        W, H = self.big
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, self.all)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, self.pic)
        GL.glBlitFramebuffer(0, 0, W, H, 0, 0, W, H, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, view.defaultFramebufferObject())
        GL.glViewport(0, 0, *self.size)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glUseProgram(self.prog)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glUniform1i(GL.glGetUniformLocation(self.prog, "tPic"), 0)
        GL.glBindVertexArray(view.bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glBindVertexArray(0)
        GL.glEnable(GL.GL_DEPTH_TEST)


# ------------------------------------------------------------------ widget
class GLView(QOpenGLWidget):
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 200)
        self.parts: list[Part] = []
        self.maps: dict[str, str] = {}
        self.map_imgs: dict[str, Image.Image] = {}
        self.env_hdr = None          # float array HxWx3
        self.yaw, self.pitch, self.dist = 0.6, 0.35, 3.0
        self.target = np.zeros(3, np.float32)
        self.radius = 1.0
        self.wire = False
        self.grid = True
        self.auto = False
        self.uv_scale = 1.0
        self.exposure = 1.0
        self.env_rot = 0.0
        self.last = QPoint()
        self.ready = False
        self.dirty_upload = False
        self.textures: dict[str, int] = {}
        self.env_tex = None
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    # ---------------------------------------------------------- content
    def set_content(self, parts, maps=None, env_hdr=None, frame=True):
        self.parts = parts or []
        self.maps = {k: v for k, v in (maps or {}).items() if v and os.path.isfile(v)}
        self.map_imgs = {}
        for k, p in self.maps.items():
            try:
                self.map_imgs[k] = Image.open(p)
                self.map_imgs[k].load()
            except Exception:
                pass
        self.env_hdr = env_hdr
        self.dirty_upload = True
        if frame:
            self.frame_all()
        self.update()

    def set_env(self, env_hdr):
        self.env_hdr = env_hdr
        self.dirty_upload = True
        self.update()

    def frame_all(self):
        if not self.parts:
            self.target[:] = 0
            self.radius = 1.0
        else:
            allp = np.concatenate([p.pos for p in self.parts])
            lo, hi = allp.min(0), allp.max(0)
            self.target = ((lo + hi) / 2).astype(np.float32)
            self.radius = float(max(np.linalg.norm(hi - lo) / 2, 1e-3))
        self.dist = self.radius * 2.6
        self.yaw, self.pitch = 0.6, 0.3

    # ---------------------------------------------------------- GL
    def initializeGL(self):
        if GL is None:
            return
        try:
            self.prog = _compile(VERT, FRAG)
            self.bg_prog = _compile(BG_VERT, BG_FRAG)
            self.grid_prog = _compile(GRID_VERT, GRID_FRAG)
        except Exception as exc:
            self.status.emit("OpenGL 3.3 is not available: %s" % exc)
            return
        quad = np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32)
        self.bg_vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.bg_vao)
        vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, quad.nbytes, quad, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 0, None)
        self.grid_vao, self.grid_count = None, 0
        self.white = _image_to_tex(Image.new("RGB", (2, 2), (255, 255, 255)))
        self.smooth = Smooth()          # a new window has a new graphics context
        self.ready = True
        self.dirty_upload = True

    def _upload(self):
        for p in self.parts:
            if p.vao is not None:
                continue
            p.vao = GL.glGenVertexArrays(1)
            GL.glBindVertexArray(p.vao)
            p.vbos = []
            for loc, arr, n in ((0, p.pos, 3), (1, p.nor, 3), (2, p.uv, 2), (3, p.tan, 3)):
                vbo = GL.glGenBuffers(1)
                p.vbos.append(vbo)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
                GL.glEnableVertexAttribArray(loc)
                GL.glVertexAttribPointer(loc, n, GL.GL_FLOAT, False, 0, None)
            ebo = GL.glGenBuffers(1)
            p.vbos.append(ebo)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
            GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, p.idx.nbytes, p.idx, GL.GL_STATIC_DRAW)
            if p.image is not None:
                try:
                    p.tex = _image_to_tex(p.image)
                except Exception:
                    p.tex = None
        for t in self.textures.values():
            GL.glDeleteTextures([t])
        self.textures = {}
        for k, img in self.map_imgs.items():
            try:
                self.textures[k] = _image_to_tex(img)
            except Exception:
                pass
        if self.env_tex:
            GL.glDeleteTextures([self.env_tex])
            self.env_tex = None
        if self.env_hdr is not None:
            self.env_tex = _image_to_tex(None, hdr=self.env_hdr)
        self._build_grid()
        self.dirty_upload = False

    def _build_grid(self):
        r = self.radius
        y = float(min((p.pos[:, 1].min() for p in self.parts), default=-1.0))
        step = 10 ** math.floor(math.log10(max(r, 1e-3) / 2))
        n = int(math.ceil(r * 2 / step))
        lines = []
        for i in range(-n, n + 1):
            x = self.target[0] + i * step
            z = self.target[2] + i * step
            lines += [x, y, self.target[2] - n * step, x, y, self.target[2] + n * step,
                      self.target[0] - n * step, y, z, self.target[0] + n * step, y, z]
        self._send_grid(np.array(lines, np.float32))

    def _send_grid(self, arr):
        if self.grid_vao is None:
            self.grid_vao = GL.glGenVertexArrays(1)
            self.grid_vbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self.grid_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.grid_vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, None)
        self.grid_count = len(arr) // 3

    def _matrices(self):
        w, h = max(self.width(), 1), max(self.height(), 1)
        eye = self.target + self.dist * np.array([math.cos(self.pitch) * math.sin(self.yaw),
                                                  math.sin(self.pitch),
                                                  math.cos(self.pitch) * math.cos(self.yaw)],
                                                 np.float32)
        proj = _perspective(40, w / h, self.dist * 0.01, self.dist * 100)
        view = _look_at(eye, self.target)
        return proj, view, eye

    def cut_for(self, part, eye):
        """(x, y, z of the way to look, how far, above which height) of what is left out of `part`, or None: all of it
        is drawn. For a view that looks through a wall at what is behind it."""
        return None

    def paintGL(self):
        if not self.ready:
            return
        if self.dirty_upload:
            self._upload()
        self.smooth.begin(self)
        GL.glClearColor(0.12, 0.12, 0.12, 1)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        GL.glEnable(GL.GL_DEPTH_TEST)
        proj, view, eye = self._matrices()
        vp = proj @ view
        # background
        GL.glDepthMask(False)
        GL.glUseProgram(self.bg_prog)
        self._u_mat(self.bg_prog, "uInvVP", np.linalg.inv(vp))
        self._bind_env(self.bg_prog, 5)
        GL.glUniform1f(GL.glGetUniformLocation(self.bg_prog, "uEnvRot"), self.env_rot)
        GL.glUniform1f(GL.glGetUniformLocation(self.bg_prog, "uExposure"), self.exposure)
        GL.glBindVertexArray(self.bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glDepthMask(True)
        # grid
        if self.grid and self.grid_count and self.parts:
            GL.glUseProgram(self.grid_prog)
            self._u_mat(self.grid_prog, "uMVP", vp)
            GL.glUniform4f(GL.glGetUniformLocation(self.grid_prog, "uColor"), 0.35, 0.35, 0.35, 1)
            GL.glBindVertexArray(self.grid_vao)
            GL.glDrawArrays(GL.GL_LINES, 0, self.grid_count)
        # meshes
        p = self.prog
        GL.glUseProgram(p)
        self._u_mat(p, "uMVP", vp)
        self._u_mat(p, "uModel", np.eye(4, dtype=np.float32))
        GL.glUniform3f(GL.glGetUniformLocation(p, "uCam"), *eye.tolist())
        GL.glUniform1f(GL.glGetUniformLocation(p, "uUVScale"), self.uv_scale)
        GL.glUniform1f(GL.glGetUniformLocation(p, "uEnvRot"), self.env_rot)
        GL.glUniform1f(GL.glGetUniformLocation(p, "uExposure"), self.exposure)
        GL.glUniform1f(GL.glGetUniformLocation(p, "uRough"), 0.5)
        GL.glUniform1f(GL.glGetUniformLocation(p, "uMetal"), 0.0)
        self._bind_env(p, 5)
        units = {"basecolor": (0, "tBase", "hasBase"), "normal": (1, "tNormal", "hasNormal"),
                 "roughness": (2, "tRough", "hasRough"), "metallic": (3, "tMetal", "hasMetal"),
                 "ao": (4, "tAO", "hasAO")}
        for part in self.parts:
            ranges = getattr(part, "ranges", None)      # (first index, how many, texture or None, clip): each with its own texture
            if ranges:
                GL.glUniform3f(GL.glGetUniformLocation(p, "uColor"), *part.color)
                cut = self.cut_for(part, eye)
                GL.glUniform4f(GL.glGetUniformLocation(p, "uCut"), *(cut[:4] if cut else (0.0, 0.0, 0.0, 0.0)))
                GL.glUniform1f(GL.glGetUniformLocation(p, "uCutAbove"), cut[4] if cut else 0.0)
                GL.glUniform1f(GL.glGetUniformLocation(p, "uMetal"), 0.0)
                GL.glUniform1f(GL.glGetUniformLocation(p, "uRough"), 0.5)
                GL.glUniform1i(GL.glGetUniformLocation(p, "uWire"), 0)
                for unit, sampler, flag in list(units.values())[1:]:
                    GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, self.white)
                    GL.glUniform1i(GL.glGetUniformLocation(p, sampler), unit)
                    GL.glUniform1i(GL.glGetUniformLocation(p, flag), 0)
                GL.glBindVertexArray(part.vao)
                GL.glUniform1i(GL.glGetUniformLocation(p, "uStrands"), int(getattr(part, "strands", False)))
                GL.glUniform1i(GL.glGetUniformLocation(p, "uEyes"), int(getattr(part, "eyes", False)))
                GL.glUniform1i(GL.glGetUniformLocation(p, "uSkin"), int(getattr(part, "skin", False)))
                for first, many, tex, clip, tint in ranges:
                    GL.glUniform3f(GL.glGetUniformLocation(p, "uTint"), *tint)
                    GL.glActiveTexture(GL.GL_TEXTURE0)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tex or self.white)
                    GL.glUniform1i(GL.glGetUniformLocation(p, "tBase"), 0)
                    GL.glUniform1i(GL.glGetUniformLocation(p, "hasBase"), 1 if tex else 0)
                    GL.glUniform1f(GL.glGetUniformLocation(p, "uAlphaClip"), clip)
                    GL.glDrawElements(GL.GL_TRIANGLES, many, GL.GL_UNSIGNED_INT, ctypes.c_void_p(first * 4))
                continue
            GL.glUniform1i(GL.glGetUniformLocation(p, "uEyes"), 0)
            GL.glUniform1i(GL.glGetUniformLocation(p, "uSkin"), 0)
            for kind, (unit, sampler, flag) in units.items():
                tex = self.textures.get(kind)
                if kind == "basecolor" and part.tex is not None:
                    tex = part.tex
                GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                GL.glBindTexture(GL.GL_TEXTURE_2D, tex or self.white)
                GL.glUniform1i(GL.glGetUniformLocation(p, sampler), unit)
                GL.glUniform1i(GL.glGetUniformLocation(p, flag), 1 if tex else 0)
            GL.glUniform3f(GL.glGetUniformLocation(p, "uColor"), *part.color)
            GL.glUniform3f(GL.glGetUniformLocation(p, "uTint"), 1.0, 1.0, 1.0)
            GL.glUniform1f(GL.glGetUniformLocation(p, "uAlphaClip"), 0.0)
            cut = self.cut_for(part, eye)
            GL.glUniform4f(GL.glGetUniformLocation(p, "uCut"), *(cut[:4] if cut else (0.0, 0.0, 0.0, 0.0)))
            GL.glUniform1f(GL.glGetUniformLocation(p, "uCutAbove"), cut[4] if cut else 0.0)
            metal = getattr(part, "metal", None)
            GL.glUniform1f(GL.glGetUniformLocation(p, "uMetal"), 1.0 if metal else 0.0)
            GL.glUniform1f(GL.glGetUniformLocation(p, "uRough"), 0.05 if metal else 0.5)
            GL.glBindVertexArray(part.vao)
            GL.glUniform1i(GL.glGetUniformLocation(p, "uWire"), 0)
            GL.glDrawElements(GL.GL_TRIANGLES, part.count, GL.GL_UNSIGNED_INT, None)
            if self.wire:
                GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
                GL.glEnable(GL.GL_POLYGON_OFFSET_LINE)
                GL.glPolygonOffset(-1, -1)
                GL.glUniform1i(GL.glGetUniformLocation(p, "uWire"), 1)
                GL.glDrawElements(GL.GL_TRIANGLES, part.count, GL.GL_UNSIGNED_INT, None)
                GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
                GL.glDisable(GL.GL_POLYGON_OFFSET_LINE)
        self.smooth.end(self)

    def _bind_env(self, prog, unit):
        GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.env_tex or self.white)
        GL.glUniform1i(GL.glGetUniformLocation(prog, "tEnv"), unit)
        GL.glUniform1i(GL.glGetUniformLocation(prog, "hasEnv"), 1 if self.env_tex else 0)

    @staticmethod
    def _u_mat(prog, name, m):
        GL.glUniformMatrix4fv(GL.glGetUniformLocation(prog, name), 1, True,
                              np.ascontiguousarray(m, np.float32))

    # ---------------------------------------------------------- input
    def mousePressEvent(self, e):
        self.last = e.position().toPoint()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        d = pos - self.last
        self.last = pos
        if e.buttons() & Qt.LeftButton and not (e.modifiers() & Qt.ShiftModifier):
            self.yaw -= d.x() * 0.01
            self.pitch = max(-1.5, min(1.5, self.pitch + d.y() * 0.01))
        elif e.buttons() & (Qt.RightButton | Qt.MiddleButton | Qt.LeftButton):
            _, view, _ = self._matrices()
            right, up = view[0, :3], view[1, :3]
            s = self.dist * 0.0015
            self.target -= (right * d.x() - up * d.y()) * s
        self.update()

    def wheelEvent(self, e):
        self.dist *= 0.9 ** (e.angleDelta().y() / 120)
        self.dist = max(self.radius * 0.05, min(self.dist, self.radius * 50))
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.frame_all()
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_W:
            self.wire = not self.wire
        elif k == Qt.Key_G:
            self.grid = not self.grid
        elif k == Qt.Key_R:
            self.toggle_auto()
        elif k == Qt.Key_F:
            self.frame_all()
        self.update()

    def toggle_auto(self, on=None):
        self.auto = (not self.auto) if on is None else on
        self.timer.start() if self.auto else self.timer.stop()

    def _tick(self):
        self.yaw += 0.01
        self.update()


# ------------------------------------------------------------------ loading worker
class _LoadSignals(QObject):
    done = Signal(object, object, str)     # parts, env, error


class _LoadJob(QRunnable):
    def __init__(self, fn, signals):
        super().__init__()
        self.fn, self.signals = fn, signals

    def run(self):
        try:
            parts, env = self.fn()
            self.signals.done.emit(parts, env, "")
        except Exception as exc:
            self.signals.done.emit(None, None, str(exc))


def load_env(path: str, max_width: int = 2048):
    from .. import thumbs
    ext = os.path.splitext(path)[1].lower()
    if ext == ".hdr":
        return thumbs.read_radiance_hdr(path, max_width)
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_width, max_width))
    return (np.asarray(img, np.float32) / 255.0) ** 2.2


class ViewerPanel(QWidget):
    """The 3D tab of the details panel: GL view plus a small toolbar."""

    def __init__(self, convert_fn=None, parent=None):
        super().__init__(parent)
        self.convert_fn = convert_fn      # callable(row) -> glb path or None (uses Blender)
        self.signals = _LoadSignals()
        self.signals.done.connect(self._loaded)
        self.row = None
        self.env_row_hdr = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if GL is None:
            lay.addWidget(QLabel("Install PyOpenGL to enable the 3D viewer\n(pip install PyOpenGL)",
                                 alignment=Qt.AlignCenter))
            self.view = None
            return
        self.view = GLView(self)
        lay.addWidget(self.view, 1)
        bar = QHBoxLayout()
        self.shape = QComboBox()
        self.shape.addItems(["sphere", "cube", "rounded cube", "plane", "cylinder", "torus", "figure"])
        self.shape.currentTextChanged.connect(self._shape_changed)
        self.shape.setToolTip("Preview shape for materials")
        self.shape.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.shape.setMinimumContentsLength(5)
        bar.addWidget(self.shape)
        self.tiling = QComboBox()
        self.tiling.addItems(["1x", "2x", "4x"])
        self.tiling.currentTextChanged.connect(self._tiling)
        self.tiling.setToolTip("Texture tiling")
        bar.addWidget(self.tiling)
        for text, tip, fn in (("Wire", "Wireframe (W)", lambda: self._toggle("wire")),
                              ("Grid", "Grid (G)", lambda: self._toggle("grid")),
                              ("Spin", "Auto-rotate (R)", lambda: self.view.toggle_auto()),
                              ("Frame", "Frame all (F / double-click)", self._frame)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            b.setMinimumWidth(36)
            b.setMaximumWidth(56)
            bar.addWidget(b)
        lay.addLayout(bar)
        self.info = QLabel("Select a model, material or HDRI", alignment=Qt.AlignCenter)
        self.info.setStyleSheet("color:#999")
        lay.addWidget(self.info)
        self.view.status.connect(self.info.setText)

    def _toggle(self, attr):
        setattr(self.view, attr, not getattr(self.view, attr))
        self.view.update()

    def _frame(self):
        self.view.frame_all()
        self.view.update()

    def _tiling(self, t):
        self.view.uv_scale = float(t[:-1])
        self.view.update()

    def _shape_changed(self, kind):
        if self.row is not None and self.row.type == "material":
            self.show_row(self.row)

    def set_environment(self, hdri_path: str | None):
        """Use an HDRI as the lighting for everything shown."""
        if self.view is None:
            return
        self.env_row_hdr = load_env(hdri_path, 1024) if hdri_path else None
        self.view.set_env(self.env_row_hdr)

    def clear(self):
        self.row = None
        if self.view is not None:
            self.view.set_content([], {}, self.env_row_hdr)
            self.info.setText("Select a model, material or HDRI")

    def show_row(self, row):
        if self.view is None:
            return
        self.row = row
        self.info.setText("Loading %s..." % row.name)
        shape = self.shape.currentText()
        env_default = self.env_row_hdr

        def work():
            if row.type == "material":
                return primitive_parts(shape), env_default
            if row.type == "hdri":
                parts = []
                for x, metal in ((-1.2, True), (1.2, False)):
                    pp = primitive_parts("sphere")[0]
                    pp.pos = pp.pos + np.array([x, 0, 0], np.float32)
                    pp.color = (0.95, 0.95, 0.95) if metal else (0.8, 0.8, 0.8)
                    pp.metal = metal
                    parts.append(pp)
                return parts, load_env(row.primary_path)
            if row.type == "model":
                path = pick_viewable(row, self.convert_fn)
                if not path:
                    raise RuntimeError("Set the Blender path in Settings to preview %s files"
                                       % ", ".join(row.formats))
                return load_parts(path), env_default
            raise RuntimeError("No 3D preview for %s assets" % row.type)
        QThreadPool.globalInstance().start(_LoadJob(work, self.signals))

    def _loaded(self, parts, env, error):
        if error:
            self.view.set_content([], {}, self.env_row_hdr)
            self.info.setText(error)
            return
        row = self.row
        maps = row.maps if row is not None and row.type in ("material", "model") else {}
        self.view.set_content(parts, maps, env)
        tris = sum(p.count for p in parts) // 3
        self.info.setText("%s  -  %s triangles" % (row.name, f"{tris:,}") if row.type == "model"
                          else row.name)


def pick_viewable(row, convert_fn=None) -> str | None:
    by_ext = {os.path.splitext(f)[1].lower(): f for f in row.files}
    for ext in (".glb", ".gltf", ".obj", ".ply", ".stl", ".dae", ".off"):
        if ext in by_ext:
            return by_ext[ext]
    if convert_fn and any(e in CONVERT_FORMATS for e in by_ext):
        return convert_fn(row)
    return None
