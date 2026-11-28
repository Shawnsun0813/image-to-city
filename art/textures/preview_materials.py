"""Numpy approximation of art/watercolor_surface.gdshaderinc on flat swatches, next to painting crops."""
import sys, json, numpy as np
from PIL import Image, ImageDraw

ROOT = sys.argv[1]
OUT = sys.argv[2]
ART = json.load(open(ROOT + "/config/art_direction.json", encoding="utf-8"))
PAR = ART["materials"]["params"]
pal = ART["palette"]
pat = np.asarray(Image.open(ROOT + "/art/textures/wc_pattern.png")).astype(float) / 255
noi = np.asarray(Image.open(ROOT + "/art/textures/wc_noise.png")).astype(float) / 255


def hexc(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float) / 255


def samp(tex, u, v):
    H, W = tex.shape[:2]
    x = (u % 1.0) * W - 0.5
    y = (v % 1.0) * H - 0.5
    x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int)
    fx = (x - x0)[..., None]; fy = (y - y0)[..., None]
    x0 %= W; y0 %= H; x1 = (x0 + 1) % W; y1 = (y0 + 1) % H
    return (tex[y0, x0] * (1 - fx) * (1 - fy) + tex[y0, x1] * fx * (1 - fy) + tex[y1, x0] * (1 - fx) * fy + tex[y1, x1] * fx * fy)


def wc(base, kind, U, V, sx, sy, p=PAR):
    """U,V = face metres (u along face, v up the face/slope). sx,sy = screen pixel coords."""
    c = np.clip(base, 0, 1)[None, None, :] * np.ones(U.shape + (3,))
    is_ = lambda k: 1.0 if kind == k else 0.0
    r_roof, r_wall, r_wood, r_stone, r_pave = is_(1), is_(2), is_(3), is_(4), is_(5)
    r_cloth, r_veg = is_(8), is_(7)
    r_other = 1 - (r_roof + r_wall + r_wood + r_stone + r_pave + r_cloth)
    mx = base.max(); sat = (mx - base.min()) / max(mx, 1e-3)
    brick = r_wall * float(np.clip((sat - 0.32) / 0.13, 0, 1) ** 2 * (3 - 2 * np.clip((sat - 0.32) / 0.13, 0, 1)))
    span = {1: (3.52, 3.36), 3: (1.28, 2.56), 2: (1.23, 1.23), 5: (4.8, 4.8)}.get(kind, (3.2, 3.2))
    pt = samp(pat, U / span[0], -V / span[1])
    sel = np.array([r_roof, r_stone + brick, r_wood, r_pave])
    dp = ((pt - 0.5) * sel).sum(-1)
    contrast = r_roof * p["wc_roof_contrast"] + r_stone * p["wc_stone_contrast"] + r_wood * p["wc_timber_contrast"] + r_pave * p["wc_paving_contrast"] + brick * p["wc_brick_contrast"]
    gn = samp(noi, U * 0.625, V * 0.625)
    wn = samp(noi, U * 0.1428 + 0.37 * kind, V * 0.1428 + 0.11 * kind)
    paper = samp(noi, sx / 720 * p["wc_paper_tiles"], sy / 720 * p["wc_paper_tiles"])[..., 0]
    gen = p["wc_other_amp"] if r_other else 1.0
    k = -dp * 4 * contrast * p["wc_pattern_amp"]
    leaf = samp(noi, U * 0.9 + 0.63, V * 0.9 + 0.29)[..., 1]
    k = k + r_veg * p.get("wc_leaf_amp", 0) * (0.5 - leaf) * 2
    k = k + p["wc_gran_amp"] * gen * (gn[..., 1] - 0.5) * 2 * (1 + np.maximum(-dp, 0) * 2)
    k = k + p["wc_wash_amp"] * gen * (wn[..., 2] - 0.5) * 2
    k = k + p["wc_edge_amp"] * gen * (wn[..., 3] - p["wc_edge_mean"])
    c = np.clip(c - (c - c * c) * k[..., None], 0, 1)
    c = c * (1 - p["wc_wash_light"] * gen * (wn[..., 2:3] - 0.5) * 2)
    lw = p.get("wc_leaf_warm", 0)
    tints = {1: ((1.05, .98, .93), (.95, .96, 1.05)), 4: ((.96, .98, 1.02), (1.05, 1.0, .90)), 3: ((1.03, .97, .92), (.97, .99, 1.04)),
             5: ((.92, .97, 1.07), (1.04, 1.0, .93)), 2: ((.96, .98, 1.02), (1.02, .99, .95)),
             7: ((1 - lw, 1, 1 + lw), (1 + lw, 1 + 0.3 * lw, 1 - lw))}
    lo, hi = [np.array(x) for x in tints.get(kind, ((1, 1, 1), (1, 1, 1)))]
    tt = np.clip(0.5 + dp * 2 + (wn[..., 2] - 0.5) * 0.8 + r_veg * (leaf - 0.5) * 1.6, 0, 1)[..., None]
    c = c * (lo + (hi - lo) * tt)
    sh = (r_roof * p["wc_roof_sheen"] * np.clip(dp * 2, 0, 1))[..., None]
    c = c + (np.array([.60, .58, .65]) - c) * sh
    sm = np.clip((wn[..., 2] - 0.62) / 0.18, 0, 1); sm = sm * sm * (3 - 2 * sm)
    moss = sm * np.clip(0.4 - dp * 2, 0, 1) * p["wc_moss"] * (r_roof + r_stone + 0.3 * r_pave)
    c = c + (np.array([.42, .47, .26]) - c) * (moss * 0.6)[..., None]
    ss = lambda e0, e1, v: (lambda t: t * t * (3 - 2 * t))(np.clip((v - e0) / (e1 - e0), 0, 1))
    joint = r_pave * (1 - ss(0.08, 0.22, pt[..., 3]))
    patchm = ss(0.45, 0.68, wn[..., 2]) * (0.6 + 0.8 * gn[..., 1])
    c = c + (np.array([.30, .38, .17]) - c) * np.clip(joint * patchm * p.get("wc_pave_moss", 0), 0, .85)[..., None]
    cn = samp(noi, U * 0.4 + 0.21, V * 0.4 + 0.53)[..., 2]
    st = ss(0.62, 0.70, cn)[..., None]; tide = np.exp(-((cn - 0.62) / 0.022) ** 2)[..., None]
    w = r_cloth * p.get("wc_cloth_stain", 0)
    c = c * (1 + (np.array([.90, .85, .79]) - 1) * w * st)
    c = c * (1 - w * 0.30 * tide * np.array([.9, 1.0, 1.1]))
    c = c * (1 + p["wc_paper_amp"] * (paper - 0.5) * 2)[..., None]
    return np.clip(c, 0, 1)


def swatch(base, kind, width_m, px=(360, 240), ss=3, light=0.97, ox=0.0):
    W, H = px[0] * ss, px[1] * ss
    sy, sx = np.mgrid[0:H, 0:W].astype(float)
    U = ox + sx / W * width_m
    V = (H - sy) / W * width_m
    img = wc(hexc(base), kind, U, V, sx / ss, sy / ss) * light
    im = Image.fromarray((img * 255).astype(np.uint8)).resize(px, Image.LANCZOS)  # stands in for mip filtering
    return im


rows = [
    ("roof tile (1)  tile #33363b", "tile", 1, "01-harbor.png", (20, 590, 330, 690)),
    ("timber (3)  timber #6e4630", "timber", 3, "03-fish-market.png", (180, 60, 420, 420)),
    ("door (3)  door #4a3a30", "door", 3, "01-harbor.png", (240, 680, 700, 800)),
    ("stone (4)  stone #cfc5b4", "stone", 4, "04-stone-bridge.png", (560, 820, 1240, 1010)),
    ("quay (4)  quay_wall #9c9282", "quay_wall", 4, "04-stone-bridge.png", (960, 520, 1300, 700)),
    ("plaster (2)  plaster #e4dccb", "plaster", 2, "01-harbor.png", (0, 490, 260, 600)),
    ("brick (2)  brick #d1a066", "brick", 2, "01-harbor.png", (560, 380, 760, 470)),
    ("paving (5)  paving #d9ccb3", "paving", 5, "03-fish-market.png", (380, 720, 900, 1000)),
    ("A-quay street (5)  paving_hi", "paving_hi", 5, "T", (250, 600, 760, 848)),
    ("A-quay timber (3)  timber", "timber", 3, "T", (95, 20, 300, 200)),
    ("A-quay canvas (8)  canvas", "canvas", 8, "T", (240, 265, 540, 400)),
    ("willow_light (7)", "willow_light", 7, "T", (760, 190, 960, 360)),
    ("willow (7)", "willow", 7, "T", (640, 20, 1000, 180)),
    ("willow_dark (7)", "willow_dark", 7, "T", (960, 120, 1200, 300)),
]
TARGET = ROOT + "/verification/concept/A_quay/04_target_google-gemini-nano-banana-2-1_0.png"
CW, SW, SH = 360, 360, 240
sheet = Image.new("RGB", (CW + 3 * SW + 4 * 10 + 10, len(rows) * (SH + 30) + 40), (245, 240, 228))
d = ImageDraw.Draw(sheet)
d.text((10, 8), "painting crop", fill=(0, 0, 0))
d.text((CW + 20, 8), "wc_surface @ ~3 m (2.5 m wide)", fill=(0, 0, 0))
d.text((CW + SW + 30, 8), "@ ~8 m (6 m wide)", fill=(0, 0, 0))
d.text((CW + 2 * SW + 40, 8), "@ ~25 m (18 m wide) vs flat base", fill=(0, 0, 0))
for i, (label, key, kind, f, box) in enumerate(rows):
    y = 30 + i * (SH + 30)
    crop = Image.open(TARGET if f == "T" else ROOT + "/harbor-five-views/" + f).convert("RGB").crop(box)
    crop.thumbnail((CW, SH), Image.LANCZOS)
    sheet.paste(crop, (10, y))
    sheet.paste(swatch(pal[key], kind, 2.5), (CW + 20, y))
    sheet.paste(swatch(pal[key], kind, 6.0, ss=4), (CW + SW + 30, y))
    far = swatch(pal[key], kind, 18.0, ss=6)
    fd = ImageDraw.Draw(far)
    fd.rectangle((SW - 70, 0, SW, SH), fill=tuple(int(v * 255 * 0.97) for v in hexc(pal[key])))
    sheet.paste(far, (CW + 2 * SW + 40, y))
    d.text((10, y + SH + 4), label.split("#")[0] + pal[key] + "   <- " + ("04_target #0" if f == "T" else f), fill=(0, 0, 0))
sheet.save(OUT)
print("saved", OUT, sheet.size)
