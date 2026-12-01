"""Painting-agnostic style lock for M2 restyles: profile -> conditioning -> tone lock -> drift gate ($0, deterministic).

Everything is measured from the city's own painting; no painting, artist or style name appears anywhere.

  profile(painting)                  luminance / chroma percentiles, paper-ground tint, ink-outline density
  style_prompt(profile)              text conditioning appended to every street restyle prompt
  brushwork_crops(painting, n=2)     the n most textured windows of the painting, zoomed 2.5x (close-scale brushwork)
  soft_clay(img)                     lift dark crevices / soften shading of a clay render before it is sent to the model
  tone_lock(img, profile)            LAB luminance-percentile + chroma + tint alignment, shadows never below profile p5
  drift(img, profile) / gate(...)    numeric style-drift report and accept / reject before UV baking

CLI:
  python tools/m2_skin/style_lock.py gate coldstart/<city> <img> [<img> ...]   # print the gate verdict per image
  python tools/m2_skin/style_lock.py lock coldstart/<city> <img> [...]         # tone-lock in place (raw kept in restyle_raw/)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

# ---------------------------------------------------------------- colour helpers


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f > 0.2069, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    Mi = np.array([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]])
    c = np.clip(xyz @ Mi.T, 0, 1)
    c = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.clip(c * 255 + 0.5, 0, 255).astype(np.uint8)


def _inner(im: Image.Image, frac: float = 0.1) -> Image.Image:
    w, h = im.size
    return im.crop((int(w * frac), int(h * frac), int(w * (1 - frac)), int(h * (1 - frac))))


def _grad(L: np.ndarray) -> np.ndarray:
    gy, gx = np.gradient(L)
    return np.hypot(gx, gy)


def dark_edge_ratio(lab: np.ndarray, dark_L: float = 35.0, grad_thr: float = 12.0) -> float:
    """share of pixels that are both dark (L < dark_L) and on a strong luminance edge: ink / pen / marker outlines.
    Absolute thresholds (L units per pixel at ~512 px wide) so painting and restyle are measured on one scale."""
    L = lab[..., 0]
    return float(((L < dark_L) & (_grad(L) > grad_thr)).mean())


def _work_lab(im: Image.Image, width: int = 512) -> np.ndarray:
    im = im.convert("RGB")
    if im.width != width:
        im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
    return srgb_to_lab(np.asarray(im))


# ---------------------------------------------------------------- 1. profile

INK_RATIO = 0.004   # dark-edge share above which a painting is treated as outlined (keylines / pen)


def profile(painting) -> dict:
    im = painting if isinstance(painting, Image.Image) else Image.open(painting)
    lab = _work_lab(_inner(im.convert("RGB")))
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    C = np.hypot(a, b)
    paper = (L >= np.percentile(L, 80)) & (C <= np.percentile(C, 50))
    if paper.sum() < 50:
        paper = L >= np.percentile(L, 90)
    tint_lab = lab[paper].mean(0)
    tint_rgb = lab_to_srgb(tint_lab[None, None, :])[0, 0].tolist()
    der = dark_edge_ratio(lab)
    return {
        "L_p5": round(float(np.percentile(L, 5)), 2), "L_p50": round(float(np.percentile(L, 50)), 2),
        "L_p95": round(float(np.percentile(L, 95)), 2), "L_mean": round(float(L.mean()), 2), "L_std": round(float(L.std()), 2),
        "C_p50": round(float(np.percentile(C, 50)), 2), "C_p90": round(float(np.percentile(C, 90)), 2),
        "a_mean": round(float(a.mean()), 2), "b_mean": round(float(b.mean()), 2),
        "dark_pct": round(float((L < 25).mean()), 4),
        "paper_tint_rgb": [int(v) for v in tint_rgb], "paper_tint_lab": [round(float(v), 2) for v in tint_lab],
        "dark_edge_ratio": round(der, 5), "has_ink_outlines": bool(der >= INK_RATIO),
        "ink_threshold": INK_RATIO,
    }


def style_prompt(p: dict) -> str:
    """conditioning text built only from measured numbers / booleans"""
    lo, hi = p["L_p5"], p["L_p95"]
    t = ("Tone and contrast rule: keep the value range of image 3 - its darkest marks are only as dark as a mid-dark "
         f"(no area darker than about {lo:.0f}% lightness) and its lights about {hi:.0f}%; shadows stay soft and "
         "translucent, never black. Saturation stays as low as image 3's. Never use architectural marker hatching, "
         "hard digital cel-shading, comic or anime rendering, or invented high-contrast cast shadows. ")
    if p["has_ink_outlines"]:
        t += ("Outlines: image 3 has thin outlines; draw lines only with the same thin, low-contrast weight and colour "
              "as image 3's lines, never thick or pure black. ")
    else:
        t += ("Outlines: image 3 has NO dark ink or pen outlines; do not draw dark lines around building edges, roofs "
              "or windows - forms are separated by colour patches and loose strokes only. ")
    return t


# ---------------------------------------------------------------- 2. close-up brushwork crops


def _entropy(g: np.ndarray) -> float:
    h, _ = np.histogram(g, bins=32, range=(0, 255))
    p = h[h > 0] / h.sum()
    return float(-(p * np.log2(p)).sum())


def brushwork_crops(painting, n: int = 2, zoom: float = 2.5, out_px: int = 1024) -> list:
    """n non-overlapping windows (side = short side / zoom) with the highest texture entropy x edge energy inside the
    inner 85 % (no mounts, captions, blank sky), upscaled to out_px: what the brushwork looks like at close range"""
    im = (painting if isinstance(painting, Image.Image) else Image.open(painting)).convert("RGB")
    W, H = im.size
    side = int(min(W, H) / zoom)
    g = np.asarray(im.convert("L"), np.float64)
    gm = _grad(g)
    x0, x1, y0, y1 = int(W * 0.075), int(W * 0.925) - side, int(H * 0.075), int(H * 0.925) - side
    cands = []
    for y in np.linspace(y0, max(y0, y1), 7).astype(int):
        for x in np.linspace(x0, max(x0, x1), 7).astype(int):
            win = g[y:y + side, x:x + side]
            score = _entropy(win) * float(gm[y:y + side, x:x + side].mean())
            cands.append((score, x, y))
    cands.sort(reverse=True)
    picked = []
    for s, x, y in cands:
        if all(abs(x - px) >= side * 0.8 or abs(y - py) >= side * 0.8 for _, px, py in picked):
            picked.append((s, x, y))
        if len(picked) == n:
            break
    return [im.crop((x, y, x + side, y + side)).resize((out_px, out_px), Image.LANCZOS) for _, x, y in picked]


# ---------------------------------------------------------------- 3. soft clay


def soft_clay(img: Image.Image, floor: float = 0.45, gamma: float = 0.8, blur: float = 1.2) -> Image.Image:
    """value v in [0, 1] -> floor + (1 - floor) * v^gamma: crevices become a gentle mid-grey, light faces stay light;
    a slight blur softens razor box edges (outlines stay where they are)"""
    a = np.asarray(img.convert("RGB"), np.float64) / 255.0
    v = floor + (1 - floor) * np.power(a, gamma)
    out = Image.fromarray(np.clip(v * 255 + 0.5, 0, 255).astype(np.uint8))
    return out.filter(ImageFilter.GaussianBlur(blur)) if blur > 0 else out


# ---------------------------------------------------------------- 4. tone lock + drift gate


def tone_lock(img: Image.Image, p: dict, strength: float = 0.8) -> Image.Image:
    """LAB alignment toward the profile: L percentiles (p5 / p50 / p95) mapped piecewise-linearly, chroma scaled so
    its p50 / p90 match, a / b mean pulled toward the painting (temperature); shadows clamped softly at profile p5"""
    lab = srgb_to_lab(np.asarray(img.convert("RGB")))
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    src = np.percentile(L, [5, 50, 95])
    dst = np.array([p["L_p5"], p["L_p50"], p["L_p95"]])
    xs = np.concatenate([[0.0], src, [100.0]])
    ys = np.concatenate([[min(p["L_p5"], src[0])], dst, [100.0]])
    order = np.argsort(xs)
    Lm = np.interp(L, xs[order], np.maximum.accumulate(ys[order]))
    Lm = np.where(Lm < p["L_p5"], p["L_p5"] - (p["L_p5"] - Lm) * 0.25, Lm)   # soft floor: nothing crushes below p5
    C = np.hypot(a, b)
    c50, c90 = np.percentile(C, 50) + 1e-6, np.percentile(C, 90) + 1e-6
    k = 0.5 * (p["C_p50"] / c50 + p["C_p90"] / c90)
    a2 = (a - a.mean()) * k + a.mean() + (p["a_mean"] - a.mean())
    b2 = (b - b.mean()) * k + b.mean() + (p["b_mean"] - b.mean())
    out = np.stack([L + strength * (Lm - L), a + strength * (a2 - a), b + strength * (b2 - b)], -1)
    return Image.fromarray(lab_to_srgb(out))


# Gate limits. Tone drift (lightness / contrast / crush / cast) is what tone_lock fixes, so it is judged AFTER the lock
# (reject only if the lock cannot bring it back); line work cannot be removed by a tone curve, so dark-outline density is
# judged on the RAW restyle against the painting's own density. NOTE: edge_excess = 2.0 was chosen while looking at
# one city's two street sets (12-01); treat it as provisional until checked on other paintings.
GATE = {"dL_mean": 8.0, "L_std_ratio": 1.35, "dab": 6.0, "dark_crush": 0.04, "edge_excess": 2.0, "edge_floor": 0.006}


def drift(img: Image.Image, p: dict) -> dict:
    lab = _work_lab(img)
    L = lab[..., 0]
    der = dark_edge_ratio(lab)
    return {"dL_mean": round(float(L.mean() - p["L_mean"]), 2),
            "L_std_ratio": round(float(L.std() / max(p["L_std"], 1e-6)), 3),
            "dab": round(float(np.hypot(lab[..., 1].mean() - p["a_mean"], lab[..., 2].mean() - p["b_mean"])), 2),
            "dark_crush": round(float((L < p["L_p5"] - 8).mean()), 4),
            "dark_edge_ratio": round(der, 5)}


def gate(raw: Image.Image, p: dict, limits: dict = GATE, locked: Image.Image | None = None) -> dict:
    """raw = the restyle as received; locked = tone_lock(raw) (computed if not given). Returns ok, reasons, both drifts."""
    d_raw = drift(raw, p)
    if locked is None:
        locked = tone_lock(raw, p)
    d = drift(locked, p)
    why = []
    edge_cap = max(limits["edge_floor"], p["dark_edge_ratio"] * limits["edge_excess"])
    if d_raw["dark_edge_ratio"] > edge_cap:
        why.append(f"line work: dark outline density {d_raw['dark_edge_ratio']:.4f} > {edge_cap:.4f}"
                   + ("" if p["has_ink_outlines"] else " (painting has no ink outlines)"))
    if abs(d["dL_mean"]) > limits["dL_mean"]:
        why.append(f"after lock: mean lightness off by {d['dL_mean']:+.1f}")
    if d["L_std_ratio"] > limits["L_std_ratio"]:
        why.append(f"after lock: contrast x{d['L_std_ratio']:.2f} of the painting")
    if d["dab"] > limits["dab"]:
        why.append(f"after lock: colour cast {d['dab']:.1f}")
    if d["dark_crush"] > limits["dark_crush"]:
        why.append(f"after lock: {d['dark_crush'] * 100:.1f}% below the painting's darkest")
    return {"ok": not why, "why": why, "raw": d_raw, "locked": d}


# ---------------------------------------------------------------- CLI


def city_profile(city: Path) -> tuple[dict, Path]:
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    return profile(painting), painting


def main():
    cmd, city, imgs = sys.argv[1], Path(sys.argv[2]), [Path(x) for x in sys.argv[3:]]
    p, _ = city_profile(city)
    for f in imgs:
        im = Image.open(f).convert("RGB")
        if cmd == "gate":
            g = gate(im, p)
            r, l = g["raw"], g["locked"]
            print(f"{f.name:28s} {'PASS  ' if g['ok'] else 'REJECT'} raw: contrast x{r['L_std_ratio']:.2f} crush {r['dark_crush']:.3f} "
                  f"edges {r['dark_edge_ratio']:.4f} | locked: contrast x{l['L_std_ratio']:.2f} crush {l['dark_crush']:.3f} "
                  f"dL {l['dL_mean']:+.1f} cast {l['dab']:.1f}  {'; '.join(g['why'])}")
        elif cmd == "lock":
            raw = f.parent / "restyle_raw"
            raw.mkdir(exist_ok=True)
            if not (raw / f.name).exists():
                shutil.copy2(f, raw / f.name)
            tone_lock(Image.open(raw / f.name), p).save(f)
            print(f.name, "locked")


if __name__ == "__main__":
    main()
