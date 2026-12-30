"""How the Tailor and Design tabs show clothing: in the light of a photo studio, with shadows, on the model (wearer.py).

``Stage`` is mixed into a GLView. It draws ``self.parts`` (the clothing) and ``self.model`` (what the clothing is on)."""
from __future__ import annotations

import numpy as np
from PIL import Image
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QCheckBox

from .. import applog, config, cover, tailor, tailor_fix
from ..wearer import WORN, Sheet
from . import viewer

SHADOW = 2048
CLOTH, SKIN, EYE, CLEAR, HAIR, PLAIN = range(6)
KINDS = {"cloth": CLOTH, "skin": SKIN, "eye": EYE, "clear": CLEAR, "hair": HAIR, "plain": PLAIN}
CLAY = (.80, .64, .55)

VERT = """
#version 330 core
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNor; layout(location=2) in vec2 aUV; layout(location=3) in vec3 aTan;
layout(location=4) in float aDress;
uniform mat4 uMVP, uLight;
out vec3 vPos; out vec3 vNor; out vec2 vUV; out vec3 vTan; out vec4 vSha; out float vDress;
void main(){ vPos = aPos; vNor = aNor; vTan = aTan; vUV = aUV; vDress = aDress; vSha = uLight*vec4(aPos + aNor*.12, 1); gl_Position = uMVP*vec4(aPos,1); }
"""
FRAG = """
#version 330 core
in vec3 vPos; in vec3 vNor; in vec2 vUV; in vec3 vTan; in vec4 vSha; in float vDress;
uniform sampler2D tBase, tNormal, tRough, tCut; uniform sampler2DShadow tShadow;
uniform int hasBase, hasNormal, hasRough, hasCut, uKind, uUnder, uCover;
uniform vec3 uColor, uCam, uKey, uFill, uRim, uHead, uTone; uniform float uShine, uTexel;
out vec4 frag;
const float PI = 3.14159265;
vec3 lin(vec3 c){ return pow(max(c, vec3(0)), vec3(2.2)); }
float shadow(float NL){
  vec3 q = vSha.xyz/vSha.w*.5 + .5;
  if(q.x < 0. || q.y < 0. || q.x > 1. || q.y > 1. || q.z > 1.) return 1.;
  float a = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898,78.233)))*43758.5453)*6.2831, s = 0.;
  mat2 R = mat2(cos(a), sin(a), -sin(a), cos(a));
  for(int i = 0; i < 16; i++){ float r = sqrt((float(i)+.5)/16.), t = float(i)*2.39996;
    s += texture(tShadow, vec3(q.xy + R*vec2(cos(t), sin(t))*r*uTexel*5., q.z - .0012)); }
  return s/16.;
}
float ggx(vec3 N, vec3 V, vec3 L, float r, float f0){
  vec3 H = normalize(V+L); float NL = max(dot(N,L),0.), NV = max(dot(N,V),1e-3), NH = max(dot(N,H),0.), VH = max(dot(V,H),0.);
  float a = r*r, d = NH*NH*(a*a-1.)+1., D = a*a/(PI*d*d), k = (r+1.)*(r+1.)/8.;
  float G = NL/(NL*(1.-k)+k)*NV/(NV*(1.-k)+k), F = f0+(1.-f0)*pow(1.-VH,5.);
  return D*G*F/(4.*NV)*1.; }
vec3 room(vec3 d){ // walls, ceiling and floor of the studio
  vec3 c = mix(vec3(.30,.27,.25), vec3(.62,.64,.68), smoothstep(-.7,.9,d.y)); return c; }
float box(vec3 R, vec3 L, float soft){ return smoothstep(1.-soft, 1.-soft*.35, dot(R,L)); }
void main(){
  float cut = hasCut==1 ? texture(tCut, vUV).r : 1.;
  if(uKind == 4 || uKind == 0){ // hair and lace: the edges stay fine from afar
    vec2 g = vUV*vec2(textureSize(tCut,0)); float m = max(0., .5*log2(max(dot(dFdx(g),dFdx(g)), dot(dFdy(g),dFdy(g)))));
    if(hasCut==1) cut = clamp((cut*(1.+m*.25) - .35)/max(fwidth(cut),.08) + .5, 0., 1.);
  }
  if(cut < .02) discard;
  vec3 N = normalize(vNor), V = normalize(uCam - vPos);
  if(uKind != 1 && uKind != 2 && uKind != 3 && dot(N,V) < 0.) N = -N;
  vec3 G = N;
  bool under = uKind == 1 && vDress > 0.;     // no details there, with the underwear or without
  float edge = fwidth(vDress);
  if(hasNormal==1 && !under){ vec3 T = vTan - N*dot(N,vTan); if(dot(T,T) > 1e-8){ T = normalize(T); vec3 B = cross(N,T);
    vec2 ux = dFdx(vUV), uy = dFdy(vUV); vec3 bd = (dFdy(vPos)*ux.x - dFdx(vPos)*uy.x)*sign(ux.x*uy.y - uy.x*ux.y);
    if(dot(bd,B) < 0.) B = -B; // the texture is mirrored here
    vec3 tn = texture(tNormal, vUV).xyz*2.-1.; tn.xy *= uKind==1 ? .8 : 1.; N = normalize(mat3(T,B,N)*tn); } }
  vec3 base = (hasBase==1 ? lin(texture(tBase, vUV).rgb) : vec3(1.))*lin(uColor);
  float rough = hasRough==1 ? clamp(texture(tRough, vUV).r*uShine, .25, 1.) : clamp(uShine, .2, 1.);
  if(uKind == 1 && uUnder == 1){
    float u = smoothstep(-edge, edge, vDress), hem = smoothstep(.9, .6, abs(vDress-.45)*2.);
    base = mix(base, vec3(.052,.055,.062)*(1.+hem*.5), u); rough = mix(rough, .85, u);
  } else if(uKind == 1){ // without it: smooth and of one color, like a figure in a shop window
    float u = smoothstep(-2.5, 0., vDress); base = mix(base, lin(uTone), u); rough = mix(rough, .6, u);
  }
  float sh = shadow(dot(G,uKey));
  vec3 keyC = vec3(3.0,2.86,2.68), fillC = vec3(.62,.70,.82), rimC = vec3(1.5,1.52,1.6);
  float kl = dot(N,uKey), fl = dot(N,uFill), rl = dot(N,uRim);
  float sky = .55+.45*G.y, NV = max(dot(N,V),0.);
  vec3 col;
  if(uKind == 3){ // the wet film over the eye: only what it mirrors
    vec3 R = reflect(-V,N); float F = .03+.97*pow(1.-NV,5.);
    float s = box(R, uKey, .035)*1.4 + F*.35; frag = vec4(vec3(min(s,1.)), min(s,1.)); return; }
  if(uKind == 1 && (!under || uUnder == 0)){ // light that goes into skin comes out beside where it went in, and red
    vec3 w = vec3(.34,.16,.10);
    vec3 k = clamp((vec3(kl)+w)/(1.+w),0.,1.); vec3 kd = k*k*(3.-2.*k)*.45 + k*.55; vec3 s3 = pow(vec3(sh), vec3(.62,.9,1.));
    vec3 f = clamp((vec3(fl)+w)/(1.+w),0.,1.); vec3 r = clamp((vec3(rl)+w*.6)/(1.+w*.6),0.,1.);
    col = base*(keyC*kd*s3 + fillC*f + rimC*r*.6)/PI*1.25 + base*room(N)*mix(vec3(1.05,.92,.86), vec3(1.), sky)*.42;
    float a = clamp(rough*.95,.3,.8);
    col += keyC*(ggx(N,V,uKey,a,.028)*.75 + ggx(N,V,uKey,a*.6,.028)*.25)*sh*.95 + fillC*ggx(N,V,uFill,a,.028) + rimC*ggx(N,V,uRim,a,.028);
    col += room(reflect(-V,N))*(.028+.3*pow(1.-NV,5.))*(1.-a*.6)*.5;
  } else if(uKind == 4){ // hair shines along its strands
    vec3 T = normalize(vec3(0,1,0) - G*G.y + vec3(1e-4)); 
    float d = clamp(kl*.5+.5,0.,1.); col = base*(keyC*d*d*mix(.35,1.,sh) + fillC*(fl*.5+.5) + rimC*max(rl,0.)*.8)/PI + base*room(N)*.35*mix(.5,1.,sky);
    float th = dot(T, normalize(V+uKey)); float s = pow(sqrt(max(1.-th*th,0.)), 60.);
    col += (base*.7+.05)*keyC*s*sh*.22;
  } else {
    float r = uKind==2 ? .35 : rough;
    col = base*(keyC*max(kl,0.)*sh + fillC*max(fl,0.) + rimC*max(rl,0.)*.8)/PI + base*room(N)*.42*mix(.55,1.,sky);
    col += (keyC*ggx(N,V,uKey,r,.04)*sh + fillC*ggx(N,V,uFill,r,.04) + rimC*ggx(N,V,uRim,r,.04))*(uKind==0 ? .8 : .5);
    if(uKind==0) col += base*pow(1.-NV,3.)*.25*room(N) + room(reflect(-V,N))*.04*(1.-r);
    if(uKind==5) col *= .6;
  }
  col *= 1.02;
  col = (col*(2.51*col+.03))/(col*(2.43*col+.59)+.14);          // film-like highlights
  if(uCover == 1 && vDress < 0.) discard;
  frag = vec4(pow(clamp(col,0.,1.), vec3(1./2.2)), cut);
}
"""
SHA_VERT = """
#version 330 core
layout(location=0) in vec3 aPos; layout(location=2) in vec2 aUV; uniform mat4 uLight; out vec2 vUV;
void main(){ vUV = aUV; gl_Position = uLight*vec4(aPos,1); }
"""
SHA_FRAG = """
#version 330 core
in vec2 vUV; uniform sampler2D tCut; uniform int hasCut;
void main(){ if(hasCut==1 && texture(tCut, vUV).r < .4) discard; }
"""
BACK_FRAG = """
#version 330 core
in vec2 vP; out vec4 frag;
void main(){ float r = length(vP*vec2(.75,.62) - vec2(0,.12)); vec3 c = mix(vec3(.335,.345,.365), vec3(.105,.108,.118), smoothstep(.0,1.15,r));
  c += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898,78.233)))*43758.5453)-.5)/255.; frag = vec4(c,1); }
"""


class Piece(viewer.Part):
    """A part of the model."""

    def __init__(self, pos, nor, uv, idx, sheet, dress=None):
        super().__init__(pos, nor, uv, idx, None, sheet.color)
        self.kind, self.shine = KINDS[sheet.kind], sheet.shine
        self.files = {"base": sheet.base, "normal": sheet.relief, "rough": sheet.rough, "cut": sheet.cut}
        self.dress = None if dress is None else np.ascontiguousarray(dress, np.float32)

    cover = False                   # the underwear: only there while it is worn

    def tone_of(self, picture) -> tuple | None:
        """The color of the skin around the underwear. ``picture``: as it goes to the graphics card, its first row at the bottom"""
        h, w = picture.shape[:2]
        near = (self.dress > -8) & (self.dress < -.5)
        uv = self.uv[near if near.sum() > 20 else self.dress > -50]
        if len(uv):
            c = picture[((uv[:, 1] % 1) * (h - 1)).astype(int), ((uv[:, 0] % 1) * (w - 1)).astype(int)]
            return tuple(np.median(c, 0) / 255 * np.asarray(self.color))
        return None


def pieces(w, pos_of, things=None) -> list:
    """The parts of a model. ``pos_of(thing)``: where its points are."""
    out = []
    for t in things if things is not None else w.things:
        p = pos_of(t)
        nor = _normals(p, t.tri)[t.pick]
        dress = cover.line(t) if t.name == "body" else t.dress
        for s in t.sheets:
            used, idx = np.unique(s.idx, return_inverse=True)
            out.append(Piece(p[t.pick[used]], nor[used], t.uv[used], idx.reshape(-1), s,
                             dress[t.pick[used]] if s.kind == "skin" else None))
    return out


def underwear(who, pos_of, things=None, garment=None) -> list:
    """The model's underwear, as cloth on its body. ``pos_of(thing)``: where its points are, ``garment``: the points of the
    garment on top; the clothes among ``things`` are on top of it, too."""
    things = who.things if things is None else things
    over = [garment] + [pos_of(t) for t in things if t.name.startswith(WORN + "cloth ")]
    for t in things:
        if t.name == "body":
            c = cover.layer(t, pos_of(t), over)
            if c is not None and len(c.tri):
                p = Piece(c.pos, c.normal, np.zeros((len(c.pos), 2)), c.tri.reshape(-1), Sheet("skin", c.tri), c.dress)
                p.cover = True
                return [p]
    return []


def _tucked(who, thing, worn) -> tuple:
    """Clothes of the model's own that stay under the garment: (where they are, how far each point went in, which way is in)"""
    have = worn.__dict__.setdefault("_tucks", {})
    if thing.name not in have:
        p = who.moved(thing, worn.turned)
        s = tailor_fix.Skin(p, thing.tri)
        out = worn.fig.normal[thing.who[:, 0]]
        if worn.turned is not None:
            out = np.einsum("nij,nj->ni", worn.turned[thing.who[:, 0]][:, :3, :3], out)
        s.normal = np.where(((s.normal * out).sum(1) < 0)[:, None], -s.normal, s.normal)       # cloth can have an inside
        by = tailor_fix.under(worn.pos, worn.tri, s, .1)
        have[thing.name] = p - s.normal * by[:, None], by, -s.normal
    return have[thing.name]


def place(who, thing, worn) -> np.ndarray:
    """Where the points of a part of the model are when it wears something (tailor_fix.Worn)."""
    low = who.below(worn.fig, worn.cloth) if worn.fig is not None else ()
    if thing.name in low:
        return _tucked(who, thing, worn)[0]
    p = who.moved(thing, worn.turned)
    if thing.name == "body":
        if worn.into is not None:
            p = p + (worn.into[thing.who] * thing.much[..., None]).sum(1)
        for t in who.things if low else ():                     # the skin below them goes in, too
            if t.name in low:
                at, by, way = _tucked(who, t, worn)
                k = np.flatnonzero(by > .01)
                if len(k):
                    lo, hi = at[k].min(0) - 3, at[k].max(0) + 3
                    q = np.flatnonzero(((p > lo) & (p < hi)).all(1))
                    d, i = tailor.Near(at + -way * by[:, None], 1.5).query(p[q], 4)
                    much = (by[i] * np.clip(3 - d, 0, 1)).max(1)
                    p[q] += way[i[:, 0]] * much[:, None]
    return p


def _normals(pos, tri):
    from ..upgrade import normals
    return normals(pos, tri)


def finer(widget) -> None:
    """More samples for each pixel than the other views have: before the widget is shown."""
    f = QSurfaceFormat(widget.format())
    f.setSamples(8)
    widget.setFormat(f)


def underwear_box(settings: dict, *views) -> QCheckBox:
    """Turns the model's underwear on and off, in the Tailor and Design tabs alike."""
    box = QCheckBox("Underwear", checked=bool(settings.get("model_underwear", True)))
    box.setToolTip("Plain underwear on the model, below the clothes. Without it the body is smooth, like a figure in a shop window")

    def put(on):
        settings["model_underwear"] = on
        config.save(settings)
        for v in views:
            v.wear_underwear(on)
    for v in views:
        v.wear_underwear(box.isChecked())
    box.toggled.connect(put)
    return box


class Stage:
    model: list = []                # Pieces under the clothing
    underwear = True
    lit = True                      # False: the light the other views have

    def _start(self) -> None:
        GL = viewer.GL
        self._gone, self._pics, self._names, self._tones = [], {}, {}, {}
        try:
            self.s_prog, self.s_sha = viewer._compile(VERT, FRAG), viewer._compile(SHA_VERT, SHA_FRAG)
            self.s_back = viewer._compile(viewer.BG_VERT, BACK_FRAG)
        except Exception as e:                  # an old graphics card: as it was before
            applog.log("stage: %s" % e)
            self.s_prog = None
            return
        self.s_depth = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.s_depth)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_DEPTH_COMPONENT24, SHADOW, SHADOW, 0, GL.GL_DEPTH_COMPONENT, GL.GL_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE),
                     (GL.GL_TEXTURE_COMPARE_MODE, GL.GL_COMPARE_REF_TO_TEXTURE), (GL.GL_TEXTURE_COMPARE_FUNC, GL.GL_LEQUAL)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        self.s_fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.s_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_TEXTURE_2D, self.s_depth, 0)
        GL.glDrawBuffer(GL.GL_NONE)
        GL.glReadBuffer(GL.GL_NONE)
        ok = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        self.s_shadow_ok = ok

    def initializeGL(self):
        super().initializeGL()
        self.s_prog = None
        if getattr(self, "ready", False):
            self._start()
            for p in self.model:                # a new window, a new graphics context
                p.vao = None

    def set_model(self, parts: list) -> None:
        self._old_model = getattr(self, "_old_model", []) + [p for p in self.model if p.vao is not None and p not in parts]
        self.model = parts
        self.need(f for p in parts for f in p.files.values())
        self.update()

    def wear_underwear(self, on: bool) -> None:
        self.underwear = on
        self.update()

    def need(self, files) -> None:
        """Opens pictures beside the window."""
        from .tools import _Task
        from PySide6.QtCore import QThreadPool
        self.images = getattr(self, "images", {})
        todo = {f for f in files if f} - set(self.images)

        def read(f):
            def work(_t):
                with Image.open(f) as im:
                    return np.asarray(im.convert("RGB").transpose(Image.FLIP_TOP_BOTTOM))
            return work
        for f in todo:
            self.images[f] = None
            t = _Task(read(f))

            def done(res, f=f):
                self.images[f] = res if isinstance(res, np.ndarray) else False
                try:
                    self.update()
                except RuntimeError:            # the window was closed
                    pass
            t.sig.done.connect(done)
            self._reading = [x for x in getattr(self, "_reading", []) if x.running] + [t]
            QThreadPool.globalInstance().start(t)

    def pictures_there(self) -> bool:
        return not any(v is None for v in getattr(self, "images", {}).values())

    # -------------------------------------------------------------- graphics card
    def _texture(self, f):
        """The number of a picture there, 0 while it is not."""
        GL = viewer.GL
        if f in self._pics:
            return self._pics[f]
        a = getattr(self, "images", {}).get(f)
        if not isinstance(a, np.ndarray):
            return 0
        t = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, t)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB8, a.shape[1], a.shape[0], 0, GL.GL_RGB, GL.GL_UNSIGNED_BYTE, np.ascontiguousarray(a))
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        sharp(GL)
        self._pics[f] = t
        self.images[f] = True                   # it is on the graphics card: no second copy
        return t

    def _send(self, p) -> None:
        GL = viewer.GL
        if p.vao is not None:
            return
        p.vao, p.vbos = GL.glGenVertexArrays(1), []
        GL.glBindVertexArray(p.vao)
        for loc, arr, n in ((0, p.pos, 3), (1, p.nor, 3), (2, p.uv, 2), (3, p.tan, 3), (4, getattr(p, "dress", None), 1)):
            if arr is None:
                continue
            b = GL.glGenBuffers(1)
            p.vbos.append(b)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, b)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
            GL.glEnableVertexAttribArray(loc)
            GL.glVertexAttribPointer(loc, n, GL.GL_FLOAT, False, 0, None)
        b = GL.glGenBuffers(1)
        p.vbos.append(b)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, b)
        GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, p.idx.nbytes, p.idx, GL.GL_STATIC_DRAW)

    def _drop_old(self) -> None:
        GL = viewer.GL
        for p in getattr(self, "_old_model", []):
            if p.vao is not None:
                GL.glDeleteVertexArrays(1, [p.vao])
                GL.glDeleteBuffers(len(p.vbos), p.vbos)
                p.vao = None
        self._old_model = []
        used = {f for p in self.model for f in p.files.values() if f} | {
            f for p in self.parts for f in (getattr(p, "relief", ""), getattr(p, "cut", "")) if f}
        for f in [f for f in self._pics if f not in used]:
            GL.glDeleteTextures([self._pics.pop(f)])
            self.images.pop(f, None)

    # -------------------------------------------------------------- the picture
    def _loc(self, prog, name):
        k = prog, name
        if k not in self._names:
            self._names[k] = viewer.GL.glGetUniformLocation(prog, name)
        return self._names[k]

    def draw(self) -> None:
        """All of it."""
        if not self.ready or not self.lit or self.s_prog is None:
            viewer.GLView.paintGL(self)
            return
        GL = viewer.GL
        if self.dirty_upload:
            self._upload()
        self._drop_old()
        for p in self.model:
            self._send(p)
        proj, view, eye = self._matrices()
        vp = (proj @ view).astype(np.float32)
        right, up = view[0, :3].astype(float), np.array([0, 1.0, 0])
        ahead = eye - self.target
        ahead = np.array([ahead[0], 0, ahead[2]]) / max(np.hypot(ahead[0], ahead[2]), 1e-6)
        way = lambda x, y, z: (v := right * x + up * y + ahead * z) / np.linalg.norm(v)
        key, fill, rim = way(-.62, .78, .85), way(.95, .22, .6), way(.55, .5, -.95)
        for p in self.parts:
            if getattr(p, "fresh", False):      # pulled by hand
                p.fresh = False
                for b, a in zip(p.vbos, (p.pos, p.nor)):
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, b)
                    GL.glBufferSubData(GL.GL_ARRAY_BUFFER, 0, a.nbytes, a)
        light = self._shadows(key)
        self.smooth.begin(self)
        GL.glClearColor(.12, .12, .12, 1)
        GL.glDepthMask(True)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(False)
        GL.glUseProgram(self.s_back)
        GL.glBindVertexArray(self.bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glDepthMask(True)
        P = self.s_prog
        GL.glUseProgram(P)
        self._u_mat(P, "uMVP", vp)
        self._u_mat(P, "uLight", light)
        for n, v in (("uCam", eye), ("uKey", key), ("uFill", fill), ("uRim", rim)):
            GL.glUniform3f(self._loc(P, n), *[float(x) for x in v])
        GL.glUniform1f(self._loc(P, "uTexel"), 1 / SHADOW)
        GL.glUniform1i(self._loc(P, "uUnder"), int(self.underwear))
        GL.glActiveTexture(GL.GL_TEXTURE0 + 6)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.s_depth)
        GL.glUniform1i(self._loc(P, "tShadow"), 6)
        solid = [p for p in self.model if p.kind not in (CLEAR, HAIR) and (self.underwear or not getattr(p, "cover", False))]
        hair, clear = [p for p in self.model if p.kind == HAIR], [p for p in self.model if p.kind == CLEAR]
        lace = [p for p in self.parts if getattr(p, "cut", "")]
        for p in solid + [p for p in self.parts if p not in lace]:
            self._one(P, p)
        if clear:
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glDepthMask(False)
            for p in clear:
                self._one(P, p)
            GL.glDepthMask(True)
            GL.glDisable(GL.GL_BLEND)
        if hair or lace:                        # as many of the samples of a pixel as it covers: needs no order
            GL.glEnable(GL.GL_SAMPLE_ALPHA_TO_COVERAGE)
            for p in lace + hair:
                self._one(P, p)
            GL.glDisable(GL.GL_SAMPLE_ALPHA_TO_COVERAGE)
        self.smooth.end(self)
        GL.glActiveTexture(GL.GL_TEXTURE0)

    def _one(self, P, p) -> None:
        GL = viewer.GL
        files = getattr(p, "files", None)
        tones = self._tones
        if getattr(p, "dress", None) is not None and isinstance(im := getattr(self, "images", {}).get(files["base"]), np.ndarray):
            tones[files["base"]] = p.tone_of(im) or p.color             # now: soon the picture is only on the graphics card
        tex = {k: self._texture(f) if f else 0 for k, f in files.items()} if files else {
            "base": p.tex or 0, **{k: self._texture(f) if (f := getattr(p, n, "")) else 0 for k, n in (("normal", "relief"), ("cut", "cut"))}}
        kind = getattr(p, "kind", CLOTH)
        for unit, (k, sampler, flag) in enumerate((("base", "tBase", "hasBase"), ("normal", "tNormal", "hasNormal"),
                                                   ("rough", "tRough", "hasRough"), ("cut", "tCut", "hasCut"))):
            GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex.get(k) or self.white)
            GL.glUniform1i(self._loc(P, sampler), unit)
            GL.glUniform1i(self._loc(P, flag), 1 if tex.get(k) else 0)
        color = p.color
        if files and files["base"] and not tex["base"]:         # still on its way
            color = CLAY if kind == SKIN else (.5, .42, .34)
        GL.glUniform3f(self._loc(P, "uColor"), *[float(v) for v in (color if files or not p.tex else (1, 1, 1))])
        GL.glUniform3f(self._loc(P, "uTone"), *[float(v) for v in (tones.get(files["base"], color) if files else color)])
        GL.glUniform1f(self._loc(P, "uShine"), float(getattr(p, "shine", .72)))
        GL.glUniform1i(self._loc(P, "uKind"), kind)
        GL.glUniform1i(self._loc(P, "uCover"), int(getattr(p, "cover", False)))
        GL.glBindVertexArray(p.vao)
        if getattr(p, "dress", None) is None:
            GL.glVertexAttrib1f(4, -50.0)
        GL.glDrawElements(GL.GL_TRIANGLES, p.count, GL.GL_UNSIGNED_INT, None)

    def _shadows(self, key):
        """Draws what the main light sees. Gives its matrix."""
        GL = viewer.GL
        all_ = [p for p in [*self.parts, *self.model] if getattr(p, "kind", CLOTH) != CLEAR and not getattr(p, "cover", False)]
        if not all_:
            return np.eye(4, dtype=np.float32)
        for p in all_:
            if not hasattr(p, "lo"):
                p.lo, p.hi = p.pos.min(0), p.pos.max(0)
        a, b = np.min([p.lo for p in all_], 0), np.max([p.hi for p in all_], 0)
        # what is looked at, and a bit around it: the closer, the finer the shadows
        mid, r = (a + b) / 2, float(np.linalg.norm(b - a) / 2)
        near = min(r, max(20.0, self.dist * .62))
        look = np.clip(self.target, a, b).astype(float) if near < r else mid
        view = viewer._look_at(look + key * (r * 2 + near), look)
        proj = np.eye(4, dtype=np.float32)
        far = r * 4 + near * 2
        proj[0, 0] = proj[1, 1] = 1 / near
        proj[2, 2], proj[2, 3] = -2 / far, -1
        m = proj @ view
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.s_fbo)
        GL.glViewport(0, 0, SHADOW, SHADOW)
        GL.glDepthMask(True)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        GL.glEnable(GL.GL_DEPTH_TEST)
        S = self.s_sha
        GL.glUseProgram(S)
        self._u_mat(S, "uLight", m)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(1.5, 2)
        for p in all_ if self.s_shadow_ok else ():
            f = p.files["cut"] if getattr(p, "files", None) else getattr(p, "cut", "")
            cut = self._texture(f) if f else 0
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, cut or self.white)
            GL.glUniform1i(self._loc(S, "tCut"), 0)
            GL.glUniform1i(self._loc(S, "hasCut"), 1 if cut else 0)
            GL.glBindVertexArray(p.vao)
            GL.glDrawElements(GL.GL_TRIANGLES, p.count, GL.GL_UNSIGNED_INT, None)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        return m


def sharp(GL) -> None:
    """The picture that is bound stays sharp when it is seen from the side."""
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    try:
        GL.glTexParameterf(GL.GL_TEXTURE_2D, 0x84FE, 8.0)       # anisotropic filtering, which nearly every card has
        GL.glGetError()
    except Exception:
        pass
