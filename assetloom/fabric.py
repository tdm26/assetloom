"""Takes a print off a picture of cloth and fills the place with the cloth around it. Only numpy and Pillow.

The cloth to fill with is copied from right beside the print, from the place whose surroundings look most like the
print's own, so that weave, stripes and folds go on; what differs in colour is evened out from the edge inwards."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter


# ------------------------------------------------------------------ helpers
def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Mean over (2r+1) squared, the edge counted on."""
    if r < 1:
        return a
    for ax in (0, 1):
        pad = [(0, 0)] * a.ndim
        pad[ax] = (r + 1, r)
        c = np.cumsum(np.pad(a, pad, mode="edge"), axis=ax, dtype=np.float64)
        hi, lo = (slice(2 * r + 1, None), slice(None, a.shape[ax]))
        d = c[hi] - c[lo] if ax == 0 else c[:, hi] - c[:, lo]
        a = (d / (2 * r + 1)).astype(np.float32)
    return a


def blur(a: np.ndarray, r: int) -> np.ndarray:
    return _box(_box(np.asarray(a, np.float32), r), r)


def grow(mask: np.ndarray, r: int) -> np.ndarray:
    """The mask, r pixels wider all around."""
    if r < 1 or not mask.any():
        return mask.copy()
    for _ in (0, 1):                                    # sideways, then up and down
        c = np.cumsum(np.pad(mask, ((0, 0), (r + 1, r))), axis=1, dtype=np.int32)
        mask = (c[:, 2 * r + 1:] > c[:, :mask.shape[1]]).T
    return np.ascontiguousarray(mask)


def _known_mean(a, known, r):
    w = blur(known.astype(np.float32), r)
    v = blur(a * (known[..., None] if a.ndim == 3 else known), r)
    return v / np.maximum(w, 1e-6)[..., None] if a.ndim == 3 else v / np.maximum(w, 1e-6), w


def spread(a: np.ndarray, known: np.ndarray, first: int = 3) -> np.ndarray:
    """Fills what is not known smoothly from the edge of what is."""
    f = max(1, max(a.shape[:2]) // 160)
    if f > 1:                       # the result is smooth: worked out small, then enlarged
        h, w = -(-a.shape[0] // f), -(-a.shape[1] // f)
        pad = ((0, h * f - a.shape[0]), (0, w * f - a.shape[1]))
        k = np.pad(known, pad).reshape(h, f, w, f).sum((1, 3))
        v = np.pad(np.where(known[..., None], a, 0), pad + ((0, 0),)).reshape(h, f, w, f, -1).sum((1, 3))
        small = spread((v / np.maximum(k, 1)[..., None]).astype(np.float32), k > 0, max(2, first // f))
        big = np.stack([np.asarray(Image.fromarray(small[..., i].astype(np.float32)).resize((w * f, h * f), Image.BICUBIC))
                        for i in range(small.shape[-1])], -1)[:a.shape[0], :a.shape[1]]
        return np.where(known[..., None], a, big).astype(np.float32)
    out, have, r = np.where(known[..., None], a, 0).astype(np.float32), known.copy(), first
    most = max(a.shape[:2])
    while not have.all() and r < most * 2:
        m, w = _known_mean(a, known, r)
        new = ~have & (w > .02)
        out[new] = m[new]
        have |= new
        r = max(r + 1, int(r * 1.6))
    if not have.all():
        out[~have] = a[known].mean(0) if known.any() else 0
    # where one radius ends and the next begins there is a step
    soft = blur(out, max(2, first))
    return np.where(known[..., None], a, soft)


def level(diff: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """The even part of a difference that is only known on a ring, carried on over everything: at each place the mean of
    the nearest few hundred pixels, so that the weave itself leaves no spots."""
    f = max(1, max(ring.shape) // 200)
    h, w = -(-ring.shape[0] // f), -(-ring.shape[1] // f)
    pad = ((0, h * f - ring.shape[0]), (0, w * f - ring.shape[1]))
    n = np.pad(ring, pad).reshape(h, f, w, f).sum((1, 3)).astype(np.float32)
    v = np.pad(np.where(ring[..., None], diff, 0), pad + ((0, 0),)).reshape(h, f, w, f, -1).sum((1, 3))
    enough = min(250.0, .5 * n.sum())
    out, have, r = np.zeros(v.shape, np.float32), np.zeros((h, w), bool), 2
    while not have.all() and r < 2 * max(h, w):
        cn = blur(n, r)
        new = ~have & (cn * (2 * r + 1) ** 2 >= enough)
        out[new] = (blur(v, r) / np.maximum(cn, 1e-6)[..., None])[new]
        have |= new
        r = max(r + 1, int(r * 1.4))
    if not have.all():
        out[~have] = v.sum((0, 1)) / max(n.sum(), 1)
    out = blur(out, 3)
    return np.stack([np.asarray(Image.fromarray(out[..., i]).resize((w * f, h * f), Image.BICUBIC))
                     for i in range(out.shape[-1])], -1)[:ring.shape[0], :ring.shape[1]]


def pieces(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Numbers the connected parts of a mask from 1 on (0 = not in the mask)."""
    h, w = mask.shape
    parent = [0]

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    runs, above = [], []
    edge = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    for y in range(h):
        row, k = [], 0
        a, b = np.flatnonzero(edge[y] == 1), np.flatnonzero(edge[y] == -1)
        for x0, x1 in zip(a.tolist(), b.tolist()):
            me = 0
            while k < len(above) and above[k][1] < x0:
                k += 1
            j = k
            while j < len(above) and above[j][0] <= x1:
                r = root(above[j][2])
                if me and r != me:
                    parent[max(r, me)] = min(r, me)
                    me = min(r, me)
                else:
                    me = r
                j += 1
            if not me:
                me = len(parent)
                parent.append(me)
            row.append((x0, x1, me))
        runs += [(y,) + r for r in row]
        above = row
    names: dict = {}
    out = np.zeros((h, w), np.int32)
    for y, x0, x1, i in runs:
        out[y, x0:x1] = names.setdefault(root(i), len(names) + 1)
    return out, len(names)


def _shrink(mask: np.ndarray, f: int) -> np.ndarray:
    if f == 1:
        return mask
    h, w = (mask.shape[0] + f - 1) // f, (mask.shape[1] + f - 1) // f
    m = np.zeros((h * f, w * f), bool)
    m[:mask.shape[0], :mask.shape[1]] = mask
    return m.reshape(h, f, w, f).any((1, 3))


def _shrink_max(a: np.ndarray, f: int) -> np.ndarray:
    h, w = -(-a.shape[0] // f), -(-a.shape[1] // f)
    return np.pad(a, ((0, h * f - a.shape[0]), (0, w * f - a.shape[1]))).reshape(h, f, w, f).max((1, 3))


# ------------------------------------------------------------------ which pixels are the print
def _apart(crop: np.ndarray, cloth: np.ndarray, reach: int, inside=None) -> np.ndarray:
    """How far each pixel is from the colour of the cloth there, in steps of the cloth's own unevenness. ``inside``:
    where the print is; what the cloth is like is then seen around it, as a print can hide most of the cloth."""
    a = crop.astype(np.float32)
    f = max(1, min(a.shape[:2]) // 160)
    small, sc = a[::f, ::f], cloth[::f, ::f]
    if sc.sum() < 20:
        return np.zeros(cloth.shape, np.float32)
    plain = cloth
    if inside is not None and (sc & ~inside[::f, ::f]).sum() > max(200, .1 * sc.sum()):
        plain = cloth & ~inside
    sp = plain[::f, ::f]
    mid = np.median(small[sp], 0)
    # the cloth's colour may change from one side to the other: a plane through what looks like cloth
    yy, xx = np.mgrid[0:small.shape[0], 0:small.shape[1]]
    base = np.stack([np.ones(xx.shape), xx / max(1, xx.shape[1]) - .5, yy / max(1, xx.shape[0]) - .5], -1)
    fit = np.broadcast_to(mid, small.shape).astype(np.float32)
    for _ in range(4):
        d = np.abs(small - fit).max(-1)
        lim = max(3.0, 3 * np.median(d[sp]))
        k = sc & (d <= lim)
        if k.sum() < 20:
            break
        co = np.linalg.lstsq(base[k], small[k], rcond=None)[0]
        fit = (base @ co).astype(np.float32)
    H, W = cloth.shape
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    ground = (co[0] + (xx / f / max(1, small.shape[1]) - .5)[..., None] * co[1]
              + (yy / f / max(1, small.shape[0]) - .5)[..., None] * co[2]) if k.sum() >= 20 else mid
    if crop.dtype == np.uint8:                          # the same, much quicker
        a = np.asarray(Image.fromarray(crop).filter(ImageFilter.BoxBlur(reach)), np.float32)
    else:
        a = _box(a, reach)
    d = np.abs(a - ground).max(-1)
    d[~cloth] = 0
    # a hem beside the print makes the cloth look rougher than it is, a large print does so inside: the calmer one counts
    usual, rough = min(((float(np.median(d[k])), float(np.median(np.abs(d[k] - np.median(d[k]))))) for k in (plain, cloth)),
                       key=lambda v: v[1])
    return (d - usual) / max(1.0, 1.48 * rough)


def print_mask(img: np.ndarray, cloth: np.ndarray, box, strength: float = .5, whole: bool = False):
    """(window, mask) of the print inside ``box`` (x0, y0, x1, y1 in pixels). What only passes through the box, such as
    a hem or a seam, is not part of it. ``whole``: everything in the box."""
    H, W = cloth.shape
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, x1 = max(0, min(x0, x1)), min(W, max(x0, x1))
    y0, y1 = max(0, min(y0, y1)), min(H, max(y0, y1))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None, None
    m = int(max(12, .35 * min(x1 - x0, y1 - y0)))
    X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    window = (slice(Y0, Y1), slice(X0, X1))
    c = cloth[window]
    inside = np.zeros(c.shape, bool)
    inside[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = True
    if whole:
        return window, inside & c
    px = max(1, round(max(H, W) / 2048))
    d = _apart(img[window], c, px, inside)
    limit = 10 - 9 * strength                    # .5: 5.5 times as far off as the weave usually is
    strong = d[inside & c & (d > .6 * limit)]
    if len(strong) > .01 * inside.sum():         # a pale print is not much further off than that: half its own strength
        limit = min(limit, max(.55 * limit, .5 * float(np.percentile(strong, 90))))
    mask = d > limit
    # follow the soft edges of what was surely found, not every speck of the weave
    core = mask & inside
    if not core.any():
        return window, core
    f = max(1, max(c.shape) // 700)
    lab, n = pieces(_shrink(mask, f))
    ins = inside[::f, ::f][:lab.shape[0], :lab.shape[1]]
    ins = np.pad(ins, ((0, lab.shape[0] - ins.shape[0]), (0, lab.shape[1] - ins.shape[1])))
    size = np.bincount(lab.ravel(), minlength=n + 1)
    mine = np.bincount(lab.ravel(), weights=ins.ravel(), minlength=n + 1)
    mostly = (mine >= .6 * size) & (np.arange(n + 1) > 0)
    keep = mostly & (size >= max(3, .02 * size[1:].max() if n else 0))
    # the splashes around a worn print belong to it, the specks of the weave further away do not
    short = min(x1 - x0, y1 - y0)
    near = grow(keep[lab], max(2, round(.12 * short / f)))
    close = np.bincount(lab.ravel(), weights=near.ravel(), minlength=n + 1) >= .5 * size
    # and are about as strong: a thread of a dark hem close by is not
    peak = np.zeros(n + 1)
    small = _shrink_max(d, f)[:lab.shape[0], :lab.shape[1]]
    np.maximum.at(peak, lab.ravel(), small.ravel())
    found = (keep | mostly & close & (peak > 1.4 * limit))[lab]
    # narrow gaps between letters go along: the cloth in them is easier made anew than matched on all sides
    r = max(1, round(.02 * short / f))
    found |= ~grow(~grow(np.pad(found, r), r), r)[r:-r, r:-r] & ins
    big = np.repeat(np.repeat(found, f, 0), f, 1)[:c.shape[0], :c.shape[1]]
    big = np.pad(big, ((0, c.shape[0] - big.shape[0]), (0, c.shape[1] - big.shape[1])))
    return window, grow(big, 2 * px + 1) & c


# ------------------------------------------------------------------ filling
def _shifts(reach_x, reach_y, step):
    xs, ys = range(-reach_x, reach_x + 1, step), range(-reach_y, reach_y + 1, step)
    return sorted(((x, y) for y in ys for x in xs if x or y), key=lambda s: s[0] ** 2 + s[1] ** 2)


def _best_shift(img, hole, bad, ring):
    """How far away the cloth lies that fits best around the hole. ``bad``: not to be copied."""
    h, w = hole.shape
    ys, xs = np.nonzero(hole)
    ry, rx = np.nonzero(ring)
    if not len(ry):
        return None
    hh, hw = np.ptp(ys) + 1, np.ptp(xs) + 1
    step = max(1, int(min(hh, hw) // 10))
    # a few hundred places are enough to compare
    pick = np.linspace(0, len(ry) - 1, min(len(ry), 700)).astype(int)
    ry, rx = ry[pick], rx[pick]
    pick = np.linspace(0, len(ys) - 1, min(len(ys), 500)).astype(int)
    iy, ix = ys[pick], xs[pick]
    a = img.astype(np.float32)
    here = a[ry, rx]

    def score(dx, dy):
        Y, X = iy + dy, ix + dx
        if Y.min() < 0 or X.min() < 0 or Y.max() >= h or X.max() >= w or bad[Y, X].any():
            return None
        Y, X = ry + dy, rx + dx
        k = (Y >= 0) & (X >= 0) & (Y < h) & (X < w)
        k[k] = ~bad[Y[k], X[k]]
        if k.sum() < .6 * len(k):
            return None
        d = here[k] - a[Y[k], X[k]]
        even = d.mean(0)                    # an even difference is taken out later, but costs something
        return float(np.abs(d - even).mean() + .3 * np.abs(even).mean())
    best = None
    far_x, far_y = min(w, int(hw * 1.5) + 150), min(h, int(hh * 2.5) + 150)
    for dx, dy in _shifts(far_x, far_y, max(step, int((4 * far_x * far_y / 2500) ** .5))):
        s = score(dx, dy)
        if s is not None and (best is None or s * (1 + .0002 * np.hypot(dx, dy)) < best[0]):
            best = s * (1 + .0002 * np.hypot(dx, dy)), dx, dy
    if best is None:
        return None
    for st in (max(3, step), max(2, step // 3), 1):     # weave and stripes have to meet to the pixel
        _s, cx, cy = best
        for dy in range(cy - 3 * st, cy + 3 * st + 1, st):
            for dx in range(cx - 3 * st, cx + 3 * st + 1, st):
                s = score(dx, dy) if dx or dy else None
                if s is not None and s < best[0]:
                    best = s, dx, dy
    return best[1:]


def fill(img: np.ndarray, mask: np.ndarray, cloth: np.ndarray, avoid=None) -> np.ndarray:
    """A copy of ``img`` (h, w, 3, uint8) with the masked places made cloth again. ``avoid``: other places that must
    not be copied, such as a second print."""
    if not mask.any():
        return img.copy()
    H, W = mask.shape
    out = img.copy()
    ys, xs = np.nonzero(mask)
    bad = mask | ~cloth
    if avoid is not None:
        bad |= avoid
    # letters that nearly touch are filled in one go
    join = max(2, max(np.ptp(ys), np.ptp(xs)) // 60)
    m = max(24, int(1.6 * min(np.ptp(ys) + 1, np.ptp(xs) + 1)), int(.6 * max(np.ptp(ys), np.ptp(xs)))) + 8
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + m + 1), max(0, xs.min() - m), min(W, xs.max() + m + 1)
    win = (slice(y0, y1), slice(x0, x1))
    lm, lb = mask[win], bad[win]
    f = max(1, max(lm.shape) // 800)
    lab, n = pieces(_shrink(grow(lm, join), f))
    lab = np.repeat(np.repeat(lab, f, 0), f, 1)[:lm.shape[0], :lm.shape[1]]
    # d: what is no plain cloth near here (a hem, a seam): not to be copied into the middle of it
    for i in range(1, n + 1):
        hole = lm & (lab == i)
        if not hole.any():
            continue
        hy, hx = np.nonzero(hole)
        r = int(max(3, min(14, .2 * min(np.ptp(hy), np.ptp(hx)) + 3)))
        ky, kx = int(2.5 * np.ptp(hy)) + 180, int(1.5 * np.ptp(hx)) + 180           # as far as _best_shift looks
        q = (slice(max(0, hy.min() - ky), hy.max() + ky + 1), slice(max(0, hx.min() - kx), hx.max() + kx + 1))
        part, hol, no = img[win][q], hole[q], lb[q]
        ring = grow(hol, r) & ~no
        clothy = _apart(part, ~no, 2) if (~no).sum() > 50 else np.zeros(no.shape)
        plain = no | grow(clothy > 5, 1)
        move = _best_shift(part, hol, plain, ring)
        if move is None and ring.any() and (clothy[ring] > 5).mean() > .08:     # cloth with a pattern: that goes on
            move = _best_shift(part, hol, no, ring)
        near = grow(hol, r)
        a = part.astype(np.float32)
        if move is None:                     # nowhere enough cloth to copy: the colour goes on, with a little weave
            new = spread(a, ~no | False, 3)
            rough = a - blur(a, 3)
            some = rough[ring] if ring.any() else np.zeros((1, 3), np.float32)
            rng = np.random.default_rng(1)
            new = new + some[rng.integers(0, len(some), hol.shape)] * hol[..., None]
        else:
            dx, dy = move
            h, w = hol.shape
            Y, X = np.mgrid[0:h, 0:w]
            src = a[np.clip(Y + dy, 0, h - 1), np.clip(X + dx, 0, w - 1)]
            okay = ~no[np.clip(Y + dy, 0, h - 1), np.clip(X + dx, 0, w - 1)]
            new = src + level(a - src, ring & okay)
        soft = np.clip(blur(hol.astype(np.float32), 1) * 2, 0, 1)[..., None] * (near & ~no | hol)[..., None]
        soft[hol] = 1
        out[win][q] = np.clip(np.where(soft > 0, a * (1 - soft) + new * soft, out[win][q]) + .5 * (soft > 0), 0, 255).astype(np.uint8)
    return out


def print_alone(img: np.ndarray, without: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The print by itself as (h, w, 4), colours 0 to 255 and how solid it is 0 to 1. ``without``: the same place after
    the print was taken off."""
    d = img - without
    far = _box(np.abs(d), 1).max(-1)
    edge = grow(mask, 6) & ~mask
    noise = float(np.percentile(far[edge], 90)) if edge.any() else 4.0
    sure = far[mask & (far > noise + 6)]
    lo = min(noise, .25 * float(np.median(sure))) if len(sure) else noise
    hi = max(lo + 8, .55 * float(np.median(sure))) if len(sure) else lo + 20
    al = np.clip((far - lo) / (hi - lo), 0, 1) * mask
    rgb = np.clip(without + d / np.maximum(al, .35)[..., None], 0, 255)
    rgb[al >= .98] = img[al >= .98]
    return np.concatenate([rgb, al[..., None]], -1).astype(np.float32)


def shows(img: np.ndarray, mask: np.ndarray, cloth: np.ndarray) -> bool:
    """Is the print also in this picture (a bump or roughness map)?"""
    if not mask.any():
        return False
    ys, xs = np.nonzero(mask)
    m = 12 + max(np.ptp(ys), np.ptp(xs)) // 5
    q = (slice(max(0, ys.min() - m), ys.max() + m + 1), slice(max(0, xs.min() - m), xs.max() + m + 1))
    a = _box(img[q].astype(np.float32), 1)
    k = mask[q]
    out = cloth[q] & ~grow(k, 3)
    if out.sum() < 50:
        return False
    mid = np.median(a[out], 0)
    d = np.abs(a - mid).max(-1)
    usual = max(1.5, float(np.median(d[out])))
    return bool(np.abs(np.median(a[k], 0) - mid).max() > 1.5 * usual or np.median(d[k]) > 2 * usual)


# ------------------------------------------------------------------ finding prints
def _one_line(a, b) -> bool:
    """Two words next to each other on one line, written across or upwards."""
    for i in (0, 1):
        j = 1 - i
        ha, hb = a[j + 2] - a[j], b[j + 2] - b[j]
        same = min(a[j + 2], b[j + 2]) - max(a[j], b[j])
        gap = max(a[i], b[i]) - min(a[i + 2], b[i + 2])
        long = max(a[i + 2], b[i + 2]) - min(a[i], b[i])
        if same > .75 * max(ha, hb) and gap < .8 * min(ha, hb) and long > 1.2 * max(ha, hb):
            return True
    return False


def _within(a, b) -> bool:
    return a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3] and tuple(a) != tuple(b)


def _words_joined(found: list) -> list:
    """[(score, box)] with the words of one line in one box."""
    out = list(found)
    i = 0
    while i < len(out):
        k = next((k for k in range(i + 1, len(out)) if _one_line(out[i][1], out[k][1])), None)
        if k is None:
            i += 1
            continue
        (sa, a), (sb, b) = out[i], out.pop(k)
        out[i] = (max(sa, sb), (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])))
        i = 0
    return out


def find_prints(img: Image.Image, cloth: np.ndarray, most: int = 8) -> list[tuple]:
    """Boxes (x0, y0, x1, y1 from 0 to 1) around what looks like writing or a logo on the cloth, the likeliest first.
    Seams, hems and patterns all over the cloth are left out."""
    size = 1024
    a = np.asarray(img.convert("RGB").resize((size, size), Image.BOX), np.float32)
    c = np.asarray(Image.fromarray(cloth).convert("L").resize((size, size), Image.BOX)) > 250
    if c.sum() < 400:
        return []
    c = ~grow(~c, 3)
    # the colour of the cloth around each place, whatever is printed on it
    q = 4
    sc = c[::q, ::q]
    s = np.asarray(Image.fromarray(a.astype(np.uint8)).resize((size // q, size // q), Image.BOX), np.float32)
    s = spread(s, sc, 2) if not sc.all() else s
    ground = np.stack([np.asarray(Image.fromarray(np.clip(s[..., k], 0, 255).astype(np.uint8)).filter(
        ImageFilter.MedianFilter(41))) for k in range(3)], -1)
    ground = np.asarray(Image.fromarray(ground).resize((size, size), Image.BILINEAR), np.float32)
    d = np.abs(_box(a, 1) - ground).max(-1)
    d[~c] = 0
    usual = float(np.median(d[c]))
    limit = max(12.0, usual + 7 * 1.48 * float(np.median(np.abs(d[c] - usual))))
    ink = d > limit
    if ink.sum() > .35 * c.sum():
        return []
    # hems, seams and trims go along the edge of the cloth; they are taken out before letters are joined to words
    fine, n = pieces(ink)
    if not n:
        return []
    at_edge = np.bincount(fine[grow(~c, 5)], minlength=n + 1)
    count = np.bincount(fine.ravel(), minlength=n + 1)
    drop = (at_edge > .12 * count) | (count < 3)
    cy, cx = np.nonzero(c)
    ys, xs = np.nonzero(fine)
    at = fine[ys, xs]
    lo, hi = np.full((n + 1, 2), size), np.zeros((n + 1, 2), int)
    np.minimum.at(lo, at, np.stack([xs, ys], 1))
    np.maximum.at(hi, at, np.stack([xs, ys], 1))
    wide = np.maximum(hi - lo + 1, 0)
    drop |= (wide > .35 * np.array([np.ptp(cx), np.ptp(cy)])).any(1) & (count < .3 * wide.prod(1))      # a stripe all around
    drop[0] = True
    ink &= ~drop[fine]
    fine[~ink] = 0
    lab, n = pieces(grow(ink, 7))
    out = []
    whole = c.sum()
    for i in range(1, n + 1):
        k = lab == i
        ys, xs = np.nonzero(k & ink)
        if len(ys) < 25:
            continue
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        w, h = x1 - x0, y1 - y0
        area = w * h
        full = len(ys) / area
        edge = (grow(k, 6) & ~c).sum() / max(1, k.sum())       # hems and seams run along the edge of the cloth
        parts = len(np.unique(fine[y0:y1, x0:x1])) - 1
        high = d[y0:y1, x0:x1][ink[y0:y1, x0:x1]].mean()
        if area > .3 * whole and len(ys) < .8 * ink.sum():
            continue                                            # all over the cloth: a pattern, not one large print
        if full < .1 or high < 1.25 * limit:
            continue                                            # splashes and specks of the fabric itself
        if area > .6 * whole or max(w, h) < 14 or min(w, h) < 5 or edge > .3 or (
                max(w, h) > 14 * min(w, h)):
            continue
        score = min(len(ys), 6000) / 6000 + min(parts, 12) / 6 + high / 200 - 2 * edge
        out.append((full, score, (max(0, x0 - 5) / size, max(0, y0 - 5) / size, min(size, x1 + 5) / size, min(size, y1 + 5) / size)))
    if not out:
        return []
    scores = [o[1] for o in out]
    if len(out) > 40:                   # hundreds of flowers are a pattern; only what stands far above them is a print
        out = [o for o in out if o[1] > 4 * float(np.median(scores))]
    out = [o[1:] for o in out if o[1] > .45 * max(scores) or (o[0] > .2 and len(out) <= 12)]
    out = _words_joined(out)
    out = [o for o in out if not any(b is not o[1] and _within(o[1], b) for _s, b in out)]
    return [b for _s, b in sorted(out, key=lambda o: -o[0])[:most]]
