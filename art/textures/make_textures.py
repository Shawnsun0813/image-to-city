"""Generate tileable watercolor material textures for art/watercolor_surface.gdshaderinc.
wc_noise.png  256x256 RGBA: R paper grain, G pigment granulation, B wash (low-freq fbm), A wet-edge/backrun lines
wc_pattern.png 512x512 RGBA (each channel mean 0.5): R roof tile, G ashlar stone, B timber planks, A paving flagstones (4.8 m tile)
"""
import sys, json, numpy as np
from PIL import Image

OUT = sys.argv[1]
rng = np.random.default_rng(20261126)


def band_noise(n, f_lo, f_hi, seed=None, aniso=(1.0, 1.0)):
    """Periodic noise: white noise filtered in frequency domain (cycles per tile)."""
    r = np.random.default_rng(seed)
    w = r.standard_normal((n, n))
    F = np.fft.fft2(w)
    fy = np.fft.fftfreq(n)[:, None] * n * aniso[1]
    fx = np.fft.fftfreq(n)[None, :] * n * aniso[0]
    f = np.sqrt(fx ** 2 + fy ** 2)
    mask = np.exp(-0.5 * (np.log(np.maximum(f, 1e-6) / np.sqrt(f_lo * f_hi)) / (0.5 * np.log(f_hi / f_lo) + 0.35)) ** 2)
    mask[0, 0] = 0
    out = np.real(np.fft.ifft2(F * mask))
    return (out - out.mean()) / (out.std() + 1e-9)


def norm(a, std=0.17):
    a = (a - a.mean()) / (a.std() + 1e-9) * std + 0.5
    a = np.clip(a, 0.0, 1.0)
    return a - a.mean() + 0.5


def h2(i, j, s=0):
    """integer hash -> [0,1)"""
    x = (np.asarray(i, np.int64) * 374761393 + np.asarray(j, np.int64) * 668265263 + s * 1013904223) & 0xFFFFFFFF
    x = (x ^ (x >> 13)) * 1274126177 & 0xFFFFFFFF
    x = x ^ (x >> 16)
    return (x & 0xFFFFFF) / float(0x1000000)


def gauss_edge(d, w):
    return np.exp(-(d / w) ** 2)


# ---------------- wc_noise ----------------
N = 256
paper = 0.6 * band_noise(N, 40, 128, 1) + 0.4 * band_noise(N, 12, 40, 2)
fib = band_noise(N, 30, 90, 3, aniso=(0.35, 1.0))  # faint fibres
paper = norm(paper + 0.5 * fib, 0.16)
gran = band_noise(N, 20, 60, 4)
gran = norm(np.sign(gran) * np.abs(gran) ** 1.6, 0.17)  # clumpy pigment specks
wash = 0.65 * band_noise(N, 1, 3, 5) + 0.35 * band_noise(N, 3, 8, 6)
wash = norm(wash, 0.17)
e = 0.8 * band_noise(N, 1.5, 4, 7) + 0.2 * band_noise(N, 6, 14, 8)
edge = gauss_edge(e, 0.16)  # thin dark backrun lines where the wash front dried
edge_mean = float(edge.mean())
noise = np.stack([paper, gran, wash, edge], -1)
Image.fromarray((noise * 255 + 0.5).astype(np.uint8), "RGBA").save(OUT + "/wc_noise.png")

# ---------------- wc_pattern ----------------
P = 512
y, x = np.mgrid[0:P, 0:P].astype(float)
warp_x = band_noise(P, 6, 18, 11) * 1.6 + band_noise(P, 30, 80, 17) * 0.5
warp_y = band_noise(P, 6, 18, 12) * 1.6 + band_noise(P, 30, 80, 18) * 0.5
xw, yw = x + warp_x, y + warp_y  # hand-drawn wobble on every edge
fine = band_noise(P, 25, 80, 13)
mid = band_noise(P, 10, 30, 14)

# R: roof tile. 16 columns (0.22 m) x 12 courses (0.28 m); texture spans 3.52 m across slope, 3.36 m along.
# Image row index grows downward = down-slope (shader v grows up-slope, so v uses 1-uv.y implicitly via flip below).
cols, rows = 16, 12
cu = xw / (P / cols)
ci = np.floor(cu).astype(int) % cols
pu = cu - np.floor(cu)
off = h2(ci, 0, 1) * 0.35
cv = yw / (P / rows) + off
ri = np.floor(cv).astype(int) % rows
pv = cv - np.floor(cv)  # 0 at top (up-slope end) of each tile, 1 at its lower exposed edge
dc = np.abs(pu - 0.5)
cover = np.sqrt(np.clip(1 - (dc / 0.34) ** 2, 0, 1))  # convex cover tile, lit on top
channel = 1 - cover
course = 1 - 0.55 * np.clip(1 - pv / 0.30, 0, 1) ** 1.5  # shadow under the tile above
pool = gauss_edge(dc - 0.34, 0.035) + 1.0 * gauss_edge(np.minimum(pv, 1 - pv), 0.05)  # pigment collects at edges
jit = (h2(ci, ri, 2) - 0.5) * 0.12 + (h2(ci, 9, 9) - 0.5) * 0.16
roof = 0.48 + 0.42 * cover * course + jit - 0.34 * pool - 0.14 * channel + 0.025 * fine + 0.06 * mid
roof = norm(roof, 0.19)

# G: ashlar stone. 3.2 m tile, 8 courses of 0.4 m, block lengths 0.5-1.2 m per row.
srows = 8
rh = P / srows
sri = np.floor(yw / rh).astype(int) % srows
spv = (yw / rh) - np.floor(yw / rh)
stone = np.zeros((P, P))
bid = np.zeros((P, P), int)
du_edge = np.full((P, P), 1e9)
for r in range(srows):
    lens = []
    while sum(lens) < P - 80:
        lens.append(int(rng.uniform(0.5, 1.2) * 160))
    lens[-1] += P - sum(lens)
    starts = np.cumsum([0] + lens[:-1]) + int(rng.uniform(0, P))
    m = sri == r
    xx = xw[m] % P
    best = np.full(xx.shape, 1e9)
    which = np.zeros(xx.shape, int)
    for k, s0 in enumerate(starts):
        for s in (s0 - P, s0, s0 + P):
            d = np.minimum(np.abs(xx - s), np.abs(xx - s - lens[k]))
            inside = (xx >= s) & (xx < s + lens[k])
            which = np.where(inside, k, which)
            best = np.where(inside, np.minimum(best, d), best)
    du_edge[m] = best
    bid[m] = which + r * 100
dv_edge = np.minimum(spv, 1 - spv) * rh
d_edge = np.minimum(du_edge, dv_edge)  # px to nearest mortar line
mortar = np.clip(1 - (d_edge - 2.2) / 1.5, 0, 1)
rim = gauss_edge(d_edge - 5, 4.0)  # wet edge just inside the block
bj = (h2(bid, 7, 3) - 0.5) * 0.36
face = 0.62 + bj + 0.08 * mid + 0.025 * fine - 0.10 * (spv > 0.5) * (spv - 0.5)  # lower half slightly shaded
stone = face * (1 - mortar) + 0.18 * mortar - 0.16 * rim * (1 - mortar)
stone = norm(stone, 0.19)

# B: timber. 8 planks of 0.16 m across (64 px), texture spans 1.28 m x 2.56 m; grain runs along v.
planks = 8
pw = P / planks
pi_ = np.floor(xw / pw).astype(int) % planks
ppu = xw / pw - np.floor(xw / pw)
joint_v = h2(pi_, 0, 4) * P
dj = np.abs(((yw - joint_v + P / 2) % P) - P / 2)
grain = band_noise(P, 6, 30, 15, aniso=(1.0, 10.0))  # long streaks
grain2 = band_noise(P, 25, 90, 16, aniso=(1.0, 8.0))
knot_c = h2(pi_, 1, 5) * P
kd = np.sqrt(((ppu - 0.5) * pw * 1.6) ** 2 + (np.abs(((yw - knot_c + P / 2) % P) - P / 2)) ** 2 * 0.35)
knot = gauss_edge(kd, 5) * (h2(pi_, 2, 6) > 0.4)
seam = gauss_edge(np.minimum(ppu, 1 - ppu) * pw, 1.6) + gauss_edge(dj, 1.4)
prim = gauss_edge(np.minimum(ppu, 1 - ppu) * pw - 4, 3.0)
pj = (h2(pi_, 3, 7) - 0.5) * 0.30
wood = 0.6 + pj + 0.10 * grain + 0.05 * grain2 - 0.45 * seam - 0.10 * prim - 0.25 * knot + 0.06 * np.cos((ppu - 0.5) * 3.14)
wood = norm(wood, 0.19)

# A: paving flagstones (art-4, target 04 A-quay crop x250-760,y600-848). Texture spans 4.8 x 4.8 m (106.7 px/m).
# Random-course flags: 6 courses of 0.62-0.95 m, slabs 0.6-1.1 m long, each course sheared a little so joints are
# not square, per-slab edge offsets (joints step slightly), dark narrow joints (moss lives here, see shader),
# a pooled darker rim inside every slab, and some slabs carry a granulated wet blotch with a crisp backrun edge.
# Slab tones are bimodal (pale cream vs blue-grey): the shader maps low values to the cool tint, high to the warm one.
PPM = P / 4.8
rng_p = np.random.default_rng(404)
hs = []
while True:
    hs = rng_p.uniform(0.62, 0.95, 6)
    if abs(hs.sum() * PPM - P) < 0.12 * P:
        break
hs = hs / hs.sum() * P  # px heights summing to the tile
y0s = np.concatenate([[0], np.cumsum(hs)[:-1]])
xw2 = x + band_noise(P, 3, 8, 21) * 2.2 + band_noise(P, 20, 60, 22) * 0.7  # wobbly hand-drawn joints
yw2 = y + band_noise(P, 3, 8, 23) * 2.2 + band_noise(P, 20, 60, 24) * 0.7
yy = yw2 % P
cr = np.searchsorted(np.cumsum(hs), yy, side="right").clip(0, len(hs) - 1)
pv_px = yy - y0s[cr]
chh = hs[cr]
pave_d = np.full((P, P), 1e9)
pave_id = np.zeros((P, P), int)
for r in range(len(hs)):
    lens = []
    while sum(lens) < P - 1.1 * PPM:
        lens.append(rng_p.uniform(0.6, 1.1) * PPM)
    lens.append(P - sum(lens))
    if lens[-1] < 0.45 * PPM:  # share a sliver between the two previous slabs
        last = lens.pop()
        lens[-1] += last / 2
        lens[-2] += last / 2
    starts = np.cumsum([0.0] + lens[:-1]) + rng_p.uniform(0, P)
    shear = rng_p.uniform(-0.14, 0.14)
    m = cr == r
    xx = (xw2[m] + shear * (pv_px[m] - hs[r] / 2)) % P
    pvm = pv_px[m]
    best = np.full(xx.shape, 1e9)
    which = np.zeros(xx.shape, int)
    for k, s0 in enumerate(starts):
        ot, ob = rng_p.uniform(-3.0, 3.0, 2)  # this slab's top / bottom edge offset in px
        for s_ in (s0 - 2 * P, s0 - P, s0, s0 + P):
            inside = (xx >= s_) & (xx < s_ + lens[k])
            du = np.minimum(xx - s_, s_ + lens[k] - xx)
            dv = np.minimum(np.abs(pvm - ot), np.abs(hs[r] - pvm + ob))
            which = np.where(inside, k, which)
            best = np.where(inside, np.minimum(du, dv), best)
    pave_d[m] = best
    pave_id[m] = which + r * 100
assert not (pave_d > 1e8).any()
pjoint = np.clip(1 - (pave_d - 1.3) / 1.3, 0, 1)
prim3 = gauss_edge(pave_d - 4.5, 4.0)  # pigment pooled just inside each slab edge
t0 = h2(pave_id, 11, 12)
tone = np.where(t0 < 0.6, 0.70 + 0.10 * h2(pave_id, 13, 14), 0.40 + 0.12 * h2(pave_id, 15, 16))  # cream vs blue-grey
blot_n = band_noise(P, 4, 12, 25)
has_blot = h2(pave_id, 17, 18) < 0.55
blot = np.clip((blot_n - 0.35) / 0.25, 0, 1) * has_blot
blot_edge = gauss_edge(blot_n - 0.35, 0.10) * has_blot
pave = (tone + 0.06 * mid + 0.02 * fine - 0.17 * blot - 0.12 * blot_edge) * (1 - pjoint) + 0.04 * pjoint     - 0.10 * prim3 * (1 - pjoint)
pave = norm(pave, 0.20)

pat = np.stack([roof, stone, wood, pave], -1)
Image.fromarray((pat * 255 + 0.5).astype(np.uint8), "RGBA").save(OUT + "/wc_pattern.png")

print("edge_mean", edge_mean, "means", pat.reshape(-1, 4).mean(0), noise.reshape(-1, 4).mean(0))
