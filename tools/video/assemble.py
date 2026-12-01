"""Assemble the showcase videos from the Godot PNG sequences ($0 API, local ffmpeg only).

  python tools/video/assemble.py --frames <work>/frames [--only h|v] [--cover]

Outputs (export/videos/):
  image_to_city_linkedin_16x9.mp4      1920x1080, 30 fps, H.264 / yuv420p / crf 18 / faststart, bt709 tags
  image_to_city_xiaohongshu_9x16.mp4   1080x1920, same encode; 3D in the 1080x1350 middle band, Chinese captions
  cover_triptych.png                   Original painting | matte clay 3D | baked 3D skin (painting camera)

Each output frame is composed with Pillow and piped as raw RGB into ffmpeg (no intermediate composite PNGs).
"""
from __future__ import annotations

import argparse
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "export/videos"
FPS = 30
BG = (239, 233, 223)          # warm neutral paper
INK = (46, 42, 38)
MUTED = (112, 104, 94)
ACCENT = (192, 96, 58)        # same terracotta as the S7 highlight
FONTS = Path("C:/Windows/Fonts")
CREDIT = "Drafted by Claude (Anthropic), based on the direction of Shixuan Sun."


@lru_cache(maxsize=None)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def en(size, bold=False):
    return font("segoeuib.ttf" if bold else "segoeui.ttf", size)


def zh(size, bold=False):
    return font("msyhbd.ttc" if bold else "msyh.ttc", size)


def ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)


class Seq:
    """PNG sequence f_0000.png ... from tools/video/make_paths.py; index clamped to the last frame"""

    def __init__(self, d: Path):
        self.files = sorted(d.glob("f_*.png"))
        if not self.files:
            raise SystemExit(f"no frames in {d}")

    def __len__(self):
        return len(self.files)

    def __getitem__(self, i: int) -> Image.Image:
        return Image.open(self.files[min(max(i, 0), len(self.files) - 1)]).convert("RGB")


def fit(img: Image.Image, w: int, h: int) -> Image.Image:
    """scale to fit inside w x h (no crop, no stretch)"""
    s = min(w / img.width, h / img.height)
    return img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.LANCZOS)


def crop_content(img: Image.Image, bg_thresh: int = 232, pad: int = 24) -> Image.Image:
    """trim the empty paper / background around a diagram"""
    g = img.convert("L").point(lambda v: 255 if v < bg_thresh else 0)
    bb = g.getbbox()
    if not bb:
        return img
    x0, y0, x1, y1 = bb
    return img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)))


def framed(img: Image.Image, border: int = 10, shadow: int = 18) -> Image.Image:
    """white mat + soft drop shadow, returned as RGBA"""
    w, h = img.width + 2 * border, img.height + 2 * border
    out = Image.new("RGBA", (w + 2 * shadow, h + 2 * shadow), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle((shadow, shadow + 6, shadow + w, shadow + h + 6), fill=(60, 45, 30, 70))
    out = Image.alpha_composite(out, sh.filter(ImageFilter.GaussianBlur(shadow * 0.6)))
    mat = Image.new("RGBA", (w, h), (252, 250, 245, 255))
    mat.paste(img.convert("RGB"), (border, border))
    out.alpha_composite(mat, (shadow, shadow))
    return out


def text_w(d: ImageDraw.ImageDraw, s: str, f) -> int:
    b = d.textbbox((0, 0), s, font=f)
    return b[2] - b[0]


def plate(size, lines, xy, anchor="lb", pad=(26, 18), radius=14, alpha=200, gap=10):
    """lower-third style text block on a translucent paper plate. lines: [(text, font, colour)]; returns RGBA overlay"""
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    widths, heights = [], []
    for s, f, _ in lines:
        b = d.textbbox((0, 0), s, font=f)
        widths.append(b[2] - b[0])
        heights.append(f.size)
    bw = max(widths) + 2 * pad[0]
    bh = sum(heights) + gap * (len(lines) - 1) + 2 * pad[1] + 6
    x, y = xy
    x0 = {"l": x, "m": x - bw // 2, "r": x - bw}[anchor[0]]
    y0 = {"t": y, "m": y - bh // 2, "b": y - bh}[anchor[1]]
    d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius, fill=BG + (alpha,))
    cy = y0 + pad[1]
    for (s, f, c), w, hgt in zip(lines, widths, heights):
        tx = x0 + pad[0] if anchor[0] == "l" else x0 + (bw - w) // 2 if anchor[0] == "m" else x0 + bw - pad[0] - w
        d.text((tx, cy - f.getbbox(s)[1] + 2), s, font=f, fill=c)
        cy += hgt + gap
    return ov


def tag(size, s, f, xy, fill=INK, text=(250, 247, 240), anchor="lt"):
    """small solid pill label"""
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    b = d.textbbox((0, 0), s, font=f)
    w, h = b[2] - b[0] + 32, f.size + 20
    x, y = xy
    x0 = {"l": x, "m": x - w // 2, "r": x - w}[anchor[0]]
    y0 = {"t": y, "m": y - h // 2, "b": y - h}[anchor[1]]
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), h // 2, fill=fill + (235,))
    d.text((x0 + 16, y0 + 10 - b[1] + 1), s, font=f, fill=text)
    return ov


def over(base: Image.Image, *ovs) -> Image.Image:
    im = base.convert("RGBA")
    for o in ovs:
        if o is not None:
            im = Image.alpha_composite(im, o)
    return im.convert("RGB")


def wipe(a: Image.Image, b: Image.Image, t: float, line=(252, 250, 245)) -> Image.Image:
    """left-to-right reveal of b over a, with a thin divider"""
    w, h = a.size
    x = round(w * ease(t))
    out = a.copy()
    if x > 0:
        out.paste(b.crop((0, 0, x, h)), (0, 0))
    if 0 < x < w:
        d = ImageDraw.Draw(out)
        d.rectangle((x - 3, 0, x + 2, h), fill=line)
    return out


# ---------------------------------------------------------------- timeline
class Timeline:
    def __init__(self, w, h):
        self.w, self.h, self.segs = w, h, []

    def add(self, name, n, fn, xin=0):
        """fn(i) -> RGB frame; xin = crossfade frames from the previous segment's last frame"""
        self.segs.append((name, n, fn, xin))

    def frames(self):
        last = None
        for name, n, fn, xin in self.segs:
            for i in range(n):
                im = fn(i)
                if xin and last is not None and i < xin:
                    im = Image.blend(last, im, ease((i + 1) / (xin + 1)))
                yield im
            last = im

    @property
    def n(self):
        return sum(s[1] for s in self.segs)


def encode(tl: Timeline, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{tl.w}x{tl.h}", "-r", str(FPS), "-i", "-",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
           "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
           "-movflags", "+faststart", "-r", str(FPS), str(path)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    k = 0
    for im in tl.frames():
        assert im.size == (tl.w, tl.h), (im.size, k)
        p.stdin.write(im.tobytes())
        k += 1
        if k % 90 == 0:
            print(f"  {path.name}: {k}/{tl.n}")
    p.stdin.close()
    if p.wait() != 0:
        raise SystemExit(f"ffmpeg failed for {path}")
    print(f"wrote {path} ({k} frames, {k / FPS:.2f} s)")


# ---------------------------------------------------------------- shared stills
def stills():
    g = Image.open(ROOT / "coldstart/gardanne/painting.jpg").convert("RGB")
    sec = crop_content(Image.open(ROOT / "export/gardanne/clay_section.png").convert("RGB"))
    nol = crop_content(Image.open(ROOT / "export/gardanne/clay_nolli.png").convert("RGB"), pad=40)
    # nolli: black figure on white ground -> warm ink on paper
    nol = Image.eval(nol, lambda v: v)
    nol = Image.merge("RGB", [c.point(lambda v, lo=lo, hi=hi: lo + (hi - lo) * v // 255) for c, lo, hi in
                              zip(nol.split(), INK, (250, 247, 240))])
    hod = Image.open(ROOT / "coldstart/hodogaya/painting.jpg").convert("RGB")
    return {"g": g, "sec": sec, "nol": nol, "hod": hod}


# ---------------------------------------------------------------- 16:9
def build_h(F: Path, S) -> Timeline:
    W, H = 1920, 1080
    M = 96                       # side safe margin (5 %)
    tl = Timeline(W, H)
    A, B1, B2 = Seq(F / "A_h"), Seq(F / "B1_h"), Seq(F / "B2_h")
    C0, C1, D1, Wk = Seq(F / "C0_h"), Seq(F / "C1_h"), Seq(F / "D1_h"), Seq(F / "W_h")
    size = (W, H)

    # 0 - 1.5 s: painting card
    card = Image.new("RGB", size, BG)
    pf = framed(fit(S["g"], 600, 750))
    card = over(card, None)
    c = card.convert("RGBA")
    c.alpha_composite(pf, ((W - pf.width) // 2, 236))
    d = ImageDraw.Draw(c)
    t1, f1 = "1 Painting \u2192 Walkable, Editable 3D City", en(64, True)
    d.text(((W - text_w(d, t1, f1)) // 2, 92), t1, font=f1, fill=INK)
    t2, f2 = "Paul C\u00e9zanne, Gardanne (1885\u201386)  \u00b7  Image-to-City", en(28)
    px1 = (W + pf.width) // 2
    d.text((px1 + 8, 236 + pf.height - 70), "Paul C\u00e9zanne", font=en(28, True), fill=INK)
    d.text((px1 + 8, 236 + pf.height - 34), "Gardanne, 1885\u201386", font=en(26), fill=MUTED)
    card = c.convert("RGB")
    tl.add("card", 45, lambda i: card)

    # 1.5 - 5.5 s: clip A (crossfade from the card into the painting-camera render)
    capA = plate(size, [("From the painter\u2019s eye to a 45\u00b0 diorama", en(40, True), INK),
                        ("Same calibrated camera, then a smooth lift  \u00b7  baked M2 skin", en(26), MUTED)], (M, H - 64))
    tl.add("A", len(A), lambda i: over(A[i], capA if i >= 20 else None), xin=15)

    # 5.5 - 10.5 s: clip B, wipe skin -> clay on the identical path
    capB = plate(size, [("Same path, two layers", en(40, True), INK),
                        ("M2 baked painting skin  \u2194  M1 matte clay whitebox (.glb)", en(26), MUTED)], (M, H - 64))
    tagS = tag(size, "BAKED PAINTING SKIN", en(24, True), (W - M, 64), anchor="rt")
    tagC = tag(size, "MATTE CLAY WHITEBOX", en(24, True), (M, 64), anchor="lt")

    def fB(i):
        t = (i - 45) / 45.0                      # wipe 1.5 s -> 3.0 s
        if t <= 0:
            return over(B1[i], capB, tagS)
        if t >= 1:
            return over(B2[i], capB, tagC)
        return over(wipe(B1[i], B2[i], t), capB, tagC if t > 0.15 else None, tagS if t < 0.85 else None)
    tl.add("B", 150, fB)

    # 10.5 - 13.5 s: street-level clay walk (eye 1.6 m on the walk-test route, S8 stair toward the belfry)
    capW = plate(size, [("Walkable: 34/34 Human-Scale Collider Pass", en(40, True), INK),
                        ("Eye height 1.6 m on the tested route  ·  matte clay whitebox (.glb)", en(26), MUTED)], (M, H - 64))
    tagW = tag(size, "STREET LEVEL  ·  CLAY", en(24, True), (M, 64))
    tl.add("W", 90, lambda i: over(Wk[i], capW, tagW), xin=10)

    # 13.5 - 15.5 s: section + Nolli card
    sc = Image.new("RGB", size, BG).convert("RGBA")
    d = ImageDraw.Draw(sc)
    t1 = "Architect IR: Section + Nolli Figure-Ground"
    d.text(((W - text_w(d, t1, en(56, True))) // 2, 84), t1, font=en(56, True), fill=INK)
    secf = framed(fit(S["sec"], 1060, 620))
    nolf = framed(fit(S["nol"], 560, 620))
    gap = 60
    x0 = (W - secf.width - nolf.width - gap) // 2
    ytop = 220
    sc.alpha_composite(secf, (x0, ytop + (nolf.height - secf.height) // 2 if nolf.height > secf.height else ytop))
    sc.alpha_composite(nolf, (x0 + secf.width + gap, ytop))
    yl = ytop + max(secf.height, nolf.height) + 8
    d.text((x0 + 28, yl), "Terrain section through the hill town", font=en(28), fill=MUTED)
    d.text((x0 + secf.width + gap + 28, yl), "Nolli plan: built mass vs. public void", font=en(28), fill=MUTED)
    scard = sc.convert("RGB")

    def fSec(i):   # slow 2 % push-in
        s = 1.0 + 0.02 * ease(i / 59)
        if s == 1.0:
            return scard
        cw, ch = round(W / s), round(H / s)
        return scard.crop(((W - cw) // 2, (H - ch) // 2, (W - cw) // 2 + cw, (H - ch) // 2 + ch)).resize(size, Image.LANCZOS)
    tl.add("sec", 60, fSec, xin=8)

    # 15.5 - 19.5 s: clip C, Patch Mode before / after
    capC = plate(size, [("Patch Mode: 6s Local Rebuild \u00b7 100% Untouched Freeze", en(40, True), INK),
                        ("ops: [{op: street_width, id: S7, width: street}]  \u2014  only S7 and its frontage change", en(26), MUTED)],
                 (M, H - 64))
    tagB = tag(size, "BEFORE  \u00b7  S7 lane 2.6 m", en(26, True), (M, 64), fill=INK)
    tagA = tag(size, "AFTER  \u00b7  S7 street 4.2 m", en(26, True), (W - M, 64), fill=ACCENT, anchor="rt")

    def fC(i):
        t = (i - 40) / 36.0                     # wipe 1.33 s -> 2.53 s
        if t <= 0:
            return over(C0[i], capC, tagB)
        if t >= 1:
            return over(C1[i], capC, tagA)
        return over(wipe(C0[i], C1[i], t), capC, tagB if t < 0.5 else None, tagA if t >= 0.5 else None)
    tl.add("C", 120, fC, xin=10)

    # 19.5 - 22.5 s: clip D, Hodogaya closing orbit
    capD = plate(size, [("$0.36/city Multi-View Skin \u00b7 Standard .glb Export", en(40, True), INK),
                        ("Same pipeline, zero painting-specific code", en(26), MUTED)], (M, H - 64))

    def inset(src, label, sub):
        f = framed(fit(src, 340, 230), border=6, shadow=12)
        ov = Image.new("RGBA", size, (0, 0, 0, 0))
        ov.alpha_composite(f, (W - M - f.width + 12, 44))
        t = tag(size, label, en(26, True), (M, 64))
        t2 = tag(size, sub, en(22), (M, 116), fill=(250, 247, 240), text=INK)
        return Image.alpha_composite(Image.alpha_composite(ov, t), t2)
    insH = inset(S["hod"], "Hiroshige  \u00b7  Hodogaya", "Ukiyo-e woodblock \u2192 3D")
    tl.add("D1", 90, lambda i: over(D1[30 + i], capD, insH), xin=10)   # Hodogaya only: 3 s middle slice (frames 30-119) of the 5 s orbit

    # 22.5 - 24 s: end card with the credit line
    ec = Image.new("RGB", size, BG).convert("RGBA")
    d = ImageDraw.Draw(ec)
    for s, f, c, y in [("Image-to-City", en(84, True), INK, 360),
                       ("Painting \u2192 architect IR \u2192 walkable .glb \u2192 painterly skin", en(36), MUTED, 490),
                       ("$0 API spent to make this video  \u00b7  rendered in Godot, cut with FFmpeg", en(26), MUTED, 560),
                       (CREDIT, en(24), MUTED, 960)]:
        d.text(((W - text_w(d, s, f)) // 2, y), s, font=f, fill=c)
    d.rectangle(((W - 120) // 2, 460, (W + 120) // 2, 464), fill=ACCENT)
    endc = ec.convert("RGB")
    tl.add("end", 45, lambda i: endc, xin=12)
    return tl


# ---------------------------------------------------------------- 9:16
def build_v(F: Path, S) -> Timeline:
    W, H = 1080, 1920
    BAND_Y, BAND_H = 285, 1350
    size = (W, H)
    tl = Timeline(W, H)
    A, B1, B2 = Seq(F / "A_v"), Seq(F / "B1_v"), Seq(F / "B2_v")
    C0, C1, D1, Wk = Seq(F / "C0_v"), Seq(F / "C1_v"), Seq(F / "D1_v"), Seq(F / "W_v")

    # persistent chrome: top title, bottom caption area
    def chrome(cap, sub):
        ov = Image.new("RGBA", size, BG + (255,))
        ImageDraw.Draw(ov).rectangle((0, BAND_Y, W, BAND_Y + BAND_H), fill=(0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        s0 = "IMAGE-TO-CITY"
        d.text(((W - text_w(d, s0, en(28, True))) // 2, 78), s0, font=en(28, True), fill=ACCENT)
        s1 = "1 幅画 → 可行走、可编辑的 3D 小镇"
        d.text(((W - text_w(d, s1, zh(54, True))) // 2, 132), s1, font=zh(54, True), fill=INK)
        if cap:
            d.text(((W - text_w(d, cap, zh(42, True))) // 2, BAND_Y + BAND_H + 40), cap, font=zh(42, True), fill=INK)
        if sub:
            d.text(((W - text_w(d, sub, zh(30))) // 2, BAND_Y + BAND_H + 104), sub, font=zh(30), fill=MUTED)
        return ov

    def band(img):
        canvas = Image.new("RGB", size, BG)
        canvas.paste(img, (0, BAND_Y))
        return canvas

    bsize = size
    # 0 - 1.5 s: the painting fills the band exactly (614x768 = 4:5 = the band)
    ch0 = chrome("保罗·塞尚《加尔达讷》1885–86", "输入：只有这一幅画")
    p = S["g"].resize((W, BAND_H), Image.LANCZOS)
    card = over(band(p), ch0)
    tl.add("card", 45, lambda i: card)

    chA = chrome("从画家视角升起，进入 45° 立体沙盘", "同一标定机位 · 烘焙油画皮肤")
    tl.add("A", len(A), lambda i: over(band(A[i]), chA), xin=15)

    chB = chrome("同一路径：油画皮肤 vs 素模白盒", "M2 烘焙皮肤  ·  M1 可行走 .glb 骨架")
    tS = tag(bsize, "油画皮肤", zh(28, True), (W - 48, BAND_Y + 36), anchor="rt")
    tC = tag(bsize, "素模白盒", zh(28, True), (48, BAND_Y + 36), anchor="lt")

    def fB(i):
        t = (i - 45) / 45.0
        if t <= 0:
            return over(band(B1[i]), chB, tS)
        if t >= 1:
            return over(band(B2[i]), chB, tC)
        return over(band(wipe(B1[i], B2[i], t)), chB, tC if t > 0.15 else None, tS if t < 0.85 else None)
    tl.add("B", 150, fB)

    chW = chrome("实测可走：人体尺度碰撞体通过", "1.6 m 视高 · 沿实走路线登上石阶 · 素模白盒")
    tW = tag(bsize, "街道视角 · 素模", zh(28, True), (48, BAND_Y + 36))
    tl.add("W", 90, lambda i: over(band(Wk[i]), chW, tW), xin=10)

    chS = chrome("建筑师中间层：剖面 + 诺利图底", "地形剖面 · 实体建筑与公共空间")
    sc = Image.new("RGB", size, BG).convert("RGBA")
    secf = framed(fit(S["sec"], 980, 520))
    nolf = framed(fit(S["nol"], 640, 640))
    total = secf.height + nolf.height + 40
    y0 = BAND_Y + (BAND_H - total) // 2
    sc.alpha_composite(secf, ((W - secf.width) // 2, y0))
    sc.alpha_composite(nolf, ((W - nolf.width) // 2, y0 + secf.height + 40))
    scard = over(sc.convert("RGB"), chS)
    tl.add("sec", 60, lambda i: scard, xin=8)

    chC = chrome("局部修改：S7 巷道拓宽，约 6 秒重建", "只改 S7 及沿街一排，其余 100% 冻结")
    tB = tag(bsize, "修改前 · 2.6 m", zh(28, True), (48, BAND_Y + 36))
    tA = tag(bsize, "修改后 · 4.2 m", zh(28, True), (W - 48, BAND_Y + 36), fill=ACCENT, anchor="rt")

    def fC(i):
        t = (i - 40) / 36.0
        if t <= 0:
            return over(band(C0[i]), chC, tB)
        if t >= 1:
            return over(band(C1[i]), chC, tA)
        return over(band(wipe(C0[i], C1[i], t)), chC, tB if t < 0.5 else None, tA if t >= 0.5 else None)
    tl.add("C", 120, fC, xin=10)

    chD = chrome("换一幅画也能跑：广重浮世绘", "多视角皮肤约 $0.36/城 · 标准 .glb 导出")

    def inset(src, label):
        f = framed(fit(src, 300, 220), border=6, shadow=12)
        ov = Image.new("RGBA", bsize, (0, 0, 0, 0))
        ov.alpha_composite(f, (W - 36 - f.width, BAND_Y + 24))
        return Image.alpha_composite(ov, tag(bsize, label, zh(28, True), (48, BAND_Y + 36)))
    iH = inset(S["hod"], "广重《保土谷》")
    tl.add("D1", 90, lambda i: over(band(D1[30 + i]), chD, iH), xin=10)   # frames 30-119 of the 5 s orbit

    ec = Image.new("RGB", size, BG).convert("RGBA")
    d = ImageDraw.Draw(ec)
    for s, f, c, y in [("Image-to-City", en(84, True), INK, 700),
                       ("一幅画 → 建筑师中间层 → 可行走 .glb → 绘画皮肤", zh(36), MUTED, 830),
                       ("本视频 API 花费 $0 · Godot 渲染 · FFmpeg 剪辑", zh(30), MUTED, 900),
                       ("Drafted by Claude (Anthropic),", en(26), MUTED, 1560),
                       ("based on the direction of Shixuan Sun.", en(26), MUTED, 1600)]:
        d.text(((W - text_w(d, s, f)) // 2, y), s, font=f, fill=c)
    d.rectangle(((W - 120) // 2, 800, (W + 120) // 2, 804), fill=ACCENT)
    endc = ec.convert("RGB")
    tl.add("end", 30, lambda i: endc, xin=12)
    return tl


# ---------------------------------------------------------------- cover
def cover(F: Path, S):
    clay = Seq(F / "P_clay_v")[0]                # painting camera, matte clay (video clay look), 1080x1350
    skin = Seq(F / "A_v")[0]                     # painting camera, baked skin (hold frame of clip A)
    paint = S["g"].resize(clay.size, Image.LANCZOS)
    W, H = 3 * 560 + 4 * 40, 700 + 260
    cv = Image.new("RGB", (W, H), BG).convert("RGBA")
    d = ImageDraw.Draw(cv)
    t = "1 Painting \u2192 Walkable, Editable 3D City"
    d.text(((W - text_w(d, t, en(60, True))) // 2, 52), t, font=en(60, True), fill=INK)
    for k, (im, lab) in enumerate([(paint, "Original painting"), (clay, "Matte clay 3D (.glb)"), (skin, "Baked 3D skin")]):
        f = framed(im.resize((560, 700), Image.LANCZOS), border=8, shadow=14)
        x = 40 + k * 600 - 14
        cv.alpha_composite(f, (x, 160 - 14))
        d.text((x + 14 + (560 - text_w(d, lab, en(32, True))) // 2, 160 + 700 + 24), lab, font=en(32, True), fill=INK)
        if k < 2:
            d.text((40 + k * 600 + 560 + 6, 160 + 330), "\u2192", font=en(30, True), fill=ACCENT)
    p = OUT / "cover_triptych.png"
    cv.convert("RGB").save(p)
    print("wrote", p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--only", choices=["h", "v"])
    ap.add_argument("--cover", action="store_true")
    a = ap.parse_args()
    F = Path(a.frames)
    S = stills()
    if a.cover:
        cover(F, S)
    if a.only in (None, "h"):
        encode(build_h(F, S), OUT / "image_to_city_linkedin_16x9.mp4")
    if a.only in (None, "v"):
        encode(build_v(F, S), OUT / "image_to_city_xiaohongshu_9x16.mp4")


if __name__ == "__main__":
    main()
