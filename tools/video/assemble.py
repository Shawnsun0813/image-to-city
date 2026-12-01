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


# ---------------------------------------------------------------- cases
def nolli_ink(path):
    nol = crop_content(Image.open(path).convert("RGB"), pad=40)
    return Image.merge("RGB", [c.point(lambda v, lo=lo, hi=hi: lo + (hi - lo) * v // 255) for c, lo, hi in
                               zip(nol.split(), INK, (250, 247, 240))])


CASES = [
    {"city": "gardanne", "pre": "", "walk": "GW", "case_en": "Case 1", "case_zh": "案例 1",
     "artist_en": "Paul Cézanne", "work_en": "Gardanne, 1885–86", "card_zh": "塞尚《加尔达讷》1885–86",
     "b_en": ("Same path, two layers", "M2 baked painting skin  ↔  M1 matte clay whitebox (.glb)"),
     "b_zh": ("同一路径：油画皮肤 vs 素模白盒", "M2 烘焙皮肤 · M1 可行走 .glb 骨架"),
     "w_en": ("Walkable: 34/34 Human-Scale Collider Pass", "Eye height 1.6 m along the walk-test route  ·  up the stone steps"),
     "w_zh": ("实测可走：人体尺度碰撞体通过 34/34", "1.6 m 视高 · 沿实走路线登上石阶"),
     "c_en": ("Patch Mode: 6s Local Rebuild · 100% Untouched Freeze",
              "ops: [{op: street_width, id: S7, width: street}]  —  only S7 and its frontage change"),
     "c_zh": ("局部修改：S7 巷道拓宽，约 6 秒重建", "只改 S7 及沿街一排，其余 100% 冻结"),
     "c_tags_en": ("BEFORE  ·  S7 lane 2.6 m", "AFTER  ·  S7 street 4.2 m"), "c_tags_zh": ("修改前 · 2.6 m", "修改后 · 4.2 m")},
    {"city": "hodogaya", "pre": "H", "walk": "HW", "case_en": "Case 2", "case_zh": "案例 2",
     "artist_en": "Utagawa Hiroshige", "work_en": "Hodogaya (Tōkaidō)", "card_zh": "歌川广重《东海道五十三次·保土谷》",
     "b_en": ("Same pipeline, a woodblock print", "< $1/city Multi-View Skin · Standard .glb Export"),
     "b_zh": ("换一幅浮世绘，同一条管线", "多视角皮肤每城 < $1 · 标准 .glb 导出"),
     "w_en": ("Walkable: 25/25 Human-Scale Collider Pass", "Off the Shinmachi bridge into the Tōkaidō post town"),
     "w_zh": ("实测可走：人体尺度碰撞体通过 25/25", "走下新町桥，进入东海道宿场"),
     "c_en": ("D/H Enclosure Guardrail Active · 6.1s Local Rebuild (37 → 39 Buildings)",
              "S3 lane 3.0 m → 4.2 m accepted  ·  a 7 m Tōkaidō widening was rejected (D/H 2.59)"),
     "c_zh": ("D/H 街巷规则校验通过 · 6.1秒局部重排（37→39栋）", "S3 小巷 3.0 m → 4.2 m；东海道拓到 7 m 被规则拒绝"),
     "c_tags_en": ("BEFORE  ·  S3 lane 3.0 m", "AFTER  ·  S3 street 4.2 m"), "c_tags_zh": ("修改前 · 3.0 m", "修改后 · 4.2 m")},
]
N_B, N_W = 135, 165


def stills():
    S = {}
    for c in CASES:
        city = c["city"]
        S[city] = {"paint": Image.open(ROOT / f"coldstart/{city}/painting.jpg").convert("RGB"),
                   "sec": crop_content(Image.open(ROOT / f"export/{city}/clay_section.png").convert("RGB")),
                   "nol": nolli_ink(ROOT / f"export/{city}/clay_nolli.png")}
    return S


def wipe_fn(a, b, f0, n, finish, ov_a, ov_b, common):
    def f(i):
        t = (i - f0) / n
        if t <= 0:
            return over(finish(a[i]), common, ov_a)
        if t >= 1:
            return over(finish(b[i]), common, ov_b)
        return over(finish(wipe(a[i], b[i], t)), common, ov_b if t > 0.5 else ov_a)
    return f


# ---------------------------------------------------------------- 16:9
def build_h(F: Path, S) -> Timeline:
    W, H = 1920, 1080
    M = 96                       # side safe margin (5 %)
    size = (W, H)
    tl = Timeline(W, H)
    ident = lambda im: im
    for ci, c in enumerate(CASES):
        city, p = c["city"], c["pre"]
        A, B1, B2 = Seq(F / f"{p}A_h"), Seq(F / f"{p}B1_h"), Seq(F / f"{p}B2_h")
        Wk, C0, C1 = Seq(F / f"{c['walk']}_h"), Seq(F / f"{p}C0_h"), Seq(F / f"{p}C1_h")
        st = S[city]
        cv = Image.new("RGB", size, BG).convert("RGBA")
        d = ImageDraw.Draw(cv)
        if ci == 0:
            t1 = "1 Painting → Walkable, Editable 3D City"
            d.text(((W - text_w(d, t1, en(64, True))) // 2, 84), t1, font=en(64, True), fill=INK)
        landscape = st["paint"].width > st["paint"].height
        pf = framed(fit(st["paint"], 1100 if landscape else 600, 720))
        y0 = 210
        px0 = (W - pf.width) // 2 - (180 if landscape else 0)
        cv.alpha_composite(pf, (px0, y0))
        px1 = px0 + pf.width
        d.text((px1 + 8, y0 + pf.height - 108), c["case_en"].upper(), font=en(24, True), fill=ACCENT)
        d.text((px1 + 8, y0 + pf.height - 72), c["artist_en"], font=en(28, True), fill=INK)
        d.text((px1 + 8, y0 + pf.height - 36), c["work_en"], font=en(24), fill=MUTED)
        card = cv.convert("RGB")
        tl.add(f"{city}-card", 45, lambda i, card=card: card, xin=0 if ci == 0 else 12)
        capA = plate(size, [("From the painter’s eye to a 45° diorama", en(40, True), INK),
                            ("Same calibrated camera, then a smooth lift  ·  baked M2 skin", en(26), MUTED)], (M, H - 64))
        tl.add(f"{city}-A", 120, lambda i, A=A, capA=capA: over(A[i], capA if i >= 20 else None), xin=15)
        capB = plate(size, [(c["b_en"][0], en(40, True), INK), (c["b_en"][1], en(26), MUTED)], (M, H - 64))
        tS = tag(size, "BAKED PAINTING SKIN", en(24, True), (W - M, 64), anchor="rt")
        tC = tag(size, "MATTE CLAY  ·  BLENDER AO", en(24, True), (M, 64), anchor="lt")
        tl.add(f"{city}-B", N_B, wipe_fn(B1, B2, 40, 40, ident, tS, tC, capB))
        capW = plate(size, [(c["w_en"][0], en(40, True), INK), (c["w_en"][1], en(26), MUTED)], (M, H - 64))
        tW = tag(size, "STREET LEVEL  ·  EYE 1.6 m", en(24, True), (M, 64))
        tl.add(f"{city}-W", N_W, lambda i, Wk=Wk, capW=capW, tW=tW: over(Wk[i], capW, tW), xin=10)
        sc = Image.new("RGB", size, BG).convert("RGBA")
        d = ImageDraw.Draw(sc)
        t1 = "Architect IR: Section + Nolli Figure-Ground"
        d.text(((W - text_w(d, t1, en(56, True))) // 2, 84), t1, font=en(56, True), fill=INK)
        secf, nolf = framed(fit(st["sec"], 1060, 620)), framed(fit(st["nol"], 560, 620))
        x0 = (W - secf.width - nolf.width - 60) // 2
        sc.alpha_composite(secf, (x0, 220 + max(0, (nolf.height - secf.height) // 2)))
        sc.alpha_composite(nolf, (x0 + secf.width + 60, 220))
        yl = 220 + max(secf.height, nolf.height) + 8
        d.text((x0 + 28, yl), "Terrain section through the town", font=en(28), fill=MUTED)
        d.text((x0 + secf.width + 88, yl), "Nolli plan: built mass vs. public void", font=en(28), fill=MUTED)
        scard = sc.convert("RGB")
        tl.add(f"{city}-sec", 60, lambda i, scard=scard: scard, xin=15)
        capC = plate(size, [(c["c_en"][0], en(38, True), INK), (c["c_en"][1], en(24), MUTED)], (M, H - 64))
        tB = tag(size, c["c_tags_en"][0], en(26, True), (M, 64), fill=INK)
        tA = tag(size, c["c_tags_en"][1], en(26, True), (W - M, 64), fill=ACCENT, anchor="rt")
        tl.add(f"{city}-C", 120, wipe_fn(C0, C1, 40, 36, ident, tB, tA, capC), xin=10)
    ec = Image.new("RGB", size, BG).convert("RGBA")
    d = ImageDraw.Draw(ec)
    for s_, f, col, y in [("Image-to-City", en(84, True), INK, 360),
                          ("Painting → architect IR → walkable .glb → painterly skin", en(36), MUTED, 490),
                          ("Godot: compile + walk test + .glb  ·  Blender: render  ·  FFmpeg: cut", en(26), MUTED, 560),
                          (CREDIT, en(24), MUTED, 960)]:
        d.text(((W - text_w(d, s_, f)) // 2, y), s_, font=f, fill=col)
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

    def chrome(cap, sub, case=None):
        ov = Image.new("RGBA", size, BG + (255,))
        ImageDraw.Draw(ov).rectangle((0, BAND_Y, W, BAND_Y + BAND_H), fill=(0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        s0 = "IMAGE-TO-CITY" + (f"  ·  {case}" if case else "")
        f0 = zh(28, True)
        d.text(((W - text_w(d, s0, f0)) // 2, 78), s0, font=f0, fill=ACCENT)
        s1 = "1 幅画 → 可行走、可编辑的 3D 小镇"
        d.text(((W - text_w(d, s1, zh(54, True))) // 2, 132), s1, font=zh(54, True), fill=INK)
        if cap:
            fc = zh(42, True) if text_w(d, cap, zh(42, True)) < W - 80 else zh(34, True)
            d.text(((W - text_w(d, cap, fc)) // 2, BAND_Y + BAND_H + 40), cap, font=fc, fill=INK)
        if sub:
            fs = zh(30) if text_w(d, sub, zh(30)) < W - 80 else zh(25)
            d.text(((W - text_w(d, sub, fs)) // 2, BAND_Y + BAND_H + 104), sub, font=fs, fill=MUTED)
        return ov

    def band(img):
        canvas = Image.new("RGB", size, BG)
        canvas.paste(img, (0, BAND_Y))
        return canvas

    for ci, c in enumerate(CASES):
        city, p = c["city"], c["pre"]
        A, B1, B2 = Seq(F / f"{p}A_v"), Seq(F / f"{p}B1_v"), Seq(F / f"{p}B2_v")
        Wk, C0, C1 = Seq(F / f"{c['walk']}_v"), Seq(F / f"{p}C0_v"), Seq(F / f"{p}C1_v")
        st = S[city]
        cz = c["case_zh"]
        ch0 = chrome(c["card_zh"], "输入：只有这一幅画", cz)
        bandimg = Image.new("RGB", (W, BAND_H), BG)
        pf = fit(st["paint"], W, BAND_H)
        bandimg.paste(pf, ((W - pf.width) // 2, (BAND_H - pf.height) // 2))
        card = over(band(bandimg), ch0)
        tl.add(f"{city}-card", 45, lambda i, card=card: card, xin=0 if ci == 0 else 12)
        chA = chrome("从画家视角升起，进入 45° 立体沙盘", "同一标定机位 · 烘焙油画皮肤", cz)
        tl.add(f"{city}-A", 120, lambda i, A=A, chA=chA: over(band(A[i]), chA), xin=15)
        chB = chrome(c["b_zh"][0], c["b_zh"][1], cz)
        tS = tag(size, "油画皮肤", zh(28, True), (W - 48, BAND_Y + 36), anchor="rt")
        tC = tag(size, "素模 · Blender AO", zh(28, True), (48, BAND_Y + 36), anchor="lt")
        tl.add(f"{city}-B", N_B, wipe_fn(B1, B2, 40, 40, band, tS, tC, chB))
        chW = chrome(c["w_zh"][0], c["w_zh"][1], cz)
        tW = tag(size, "街道视角 · 视高 1.6 m", zh(28, True), (48, BAND_Y + 36))
        tl.add(f"{city}-W", N_W, lambda i, Wk=Wk, chW=chW, tW=tW: over(band(Wk[i]), chW, tW), xin=10)
        chS = chrome("建筑师中间层：剖面 + 诺利图底", "地形剖面 · 实体建筑与公共空间", cz)
        sc = Image.new("RGB", size, BG).convert("RGBA")
        secf, nolf = framed(fit(st["sec"], 980, 520)), framed(fit(st["nol"], 640, 640))
        y0 = BAND_Y + (BAND_H - secf.height - nolf.height - 40) // 2
        sc.alpha_composite(secf, ((W - secf.width) // 2, y0))
        sc.alpha_composite(nolf, ((W - nolf.width) // 2, y0 + secf.height + 40))
        scard = over(sc.convert("RGB"), chS)
        tl.add(f"{city}-sec", 60, lambda i, scard=scard: scard, xin=15)
        chC = chrome(c["c_zh"][0], c["c_zh"][1], cz)
        tB = tag(size, c["c_tags_zh"][0], zh(28, True), (48, BAND_Y + 36))
        tA = tag(size, c["c_tags_zh"][1], zh(28, True), (W - 48, BAND_Y + 36), fill=ACCENT, anchor="rt")
        tl.add(f"{city}-C", 120, wipe_fn(C0, C1, 40, 36, band, tB, tA, chC), xin=10)
    ec = Image.new("RGB", size, BG).convert("RGBA")
    d = ImageDraw.Draw(ec)
    for s_, f, col, y in [("Image-to-City", en(84, True), INK, 700),
                          ("一幅画 → 建筑师中间层 → 可行走 .glb → 绘画皮肤", zh(36), MUTED, 830),
                          ("Godot 编译与实走 · Blender 渲染 · FFmpeg 剪辑", zh(30), MUTED, 900),
                          ("Drafted by Claude (Anthropic),", en(26), MUTED, 1560),
                          ("based on the direction of Shixuan Sun.", en(26), MUTED, 1600)]:
        d.text(((W - text_w(d, s_, f)) // 2, y), s_, font=f, fill=col)
    d.rectangle(((W - 120) // 2, 800, (W + 120) // 2, 804), fill=ACCENT)
    endc = ec.convert("RGB")
    tl.add("end", 30, lambda i: endc, xin=12)
    return tl


# ---------------------------------------------------------------- cover
def cover(F: Path, S):
    clay = Seq(F / "P_clay_v")[0]                # painting camera, Blender clay AO, 1080x1350
    skin = Seq(F / "A_v")[0]                     # painting camera, Blender skinned (hold frame of clip A)
    paint = S["gardanne"]["paint"].resize(clay.size, Image.LANCZOS)
    W, H = 3 * 560 + 4 * 40, 700 + 260
    cv = Image.new("RGB", (W, H), BG).convert("RGBA")
    d = ImageDraw.Draw(cv)
    t = "1 Painting → Walkable, Editable 3D City"
    d.text(((W - text_w(d, t, en(60, True))) // 2, 52), t, font=en(60, True), fill=INK)
    for k, (im, lab) in enumerate([(paint, "Original painting"), (clay, "Clay 3D (.glb) · AO"), (skin, "Baked 3D skin")]):
        f = framed(im.resize((560, 700), Image.LANCZOS), border=8, shadow=14)
        x = 40 + k * 600 - 14
        cv.alpha_composite(f, (x, 160 - 14))
        d.text((x + 14 + (560 - text_w(d, lab, en(32, True))) // 2, 160 + 700 + 24), lab, font=en(32, True), fill=INK)
        if k < 2:
            d.text((40 + k * 600 + 560 + 6, 160 + 330), "→", font=en(30, True), fill=ACCENT)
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
