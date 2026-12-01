"""Painterly leaf-card texture for foliage clusters (procedural, painting-agnostic, deterministic, $0).

  python tools/m2_skin/leaf_card.py [--size 256] [--out coldstart/tools/leaf_card.png]

RGBA: alpha = a loose cluster of 9-14 tapered brush strokes radiating from a soft centre (hard 0 / 255 after
threshold, so alpha-clip never leaves grey fringes); RGB = near-white stroke shading (0.78-1.0) that only modulates
the per-vertex foliage colour. Edges of every stroke are dilated in RGB so mip-mapping never pulls in dark texels.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]


def make(size: int = 256, seed: int = 11) -> Image.Image:
    rng = np.random.default_rng(seed)
    S = size * 4                                   # supersample, then reduce
    a = Image.new("L", (S, S), 0)
    shade = Image.new("L", (S, S), 235)
    da, ds = ImageDraw.Draw(a), ImageDraw.Draw(shade)
    cx = cy = S / 2
    n = int(rng.integers(9, 15))
    for k in range(n):
        ang = 2 * math.pi * k / n + rng.uniform(-0.35, 0.35)
        r0 = S * rng.uniform(0.02, 0.12)
        r1 = S * rng.uniform(0.30, 0.46)
        w0 = S * rng.uniform(0.13, 0.19)
        bend_k = rng.uniform(-0.35, 0.35)              # one smooth bend per stroke
        pts_l, pts_r = [], []
        for t in np.linspace(0, 1, 12):
            r = r0 + (r1 - r0) * t
            bend = bend_k * math.sin(t * math.pi)
            px, py = cx + r * math.cos(ang + bend), cy + r * math.sin(ang + bend) * 0.92
            w = w0 * (1 - t) ** 0.7 + S * 0.006       # tapered brush tip
            nx, ny = -math.sin(ang + bend), math.cos(ang + bend)
            pts_l.append((px + nx * w, py + ny * w))
            pts_r.append((px - nx * w, py - ny * w))
        poly = pts_l + pts_r[::-1]
        da.polygon(poly, fill=255)
        ds.polygon(poly, fill=int(rng.uniform(200, 255)))
    da.ellipse((cx - S * 0.30, cy - S * 0.27, cx + S * 0.30, cy + S * 0.27), fill=255)
    a = a.filter(ImageFilter.GaussianBlur(S * 0.004)).resize((size, size), Image.LANCZOS)
    a = a.point(lambda v: 255 if v >= 128 else 0)          # binary alpha: clean clip, no fringe
    sh = shade.filter(ImageFilter.GaussianBlur(S * 0.01)).resize((size, size), Image.LANCZOS)
    sh = np.asarray(sh, np.float64) / 255.0
    sh = 0.78 + 0.22 * (sh - sh.min()) / max(sh.max() - sh.min(), 1e-6)
    rgb = np.clip(sh * 255, 0, 255).astype(np.uint8)
    out = np.dstack([rgb, rgb, rgb, np.asarray(a)])
    return Image.fromarray(out, "RGBA")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--out", default=str(ROOT / "coldstart/tools/leaf_card.png"))
    a = ap.parse_args()
    im = make(a.size)
    im.save(a.out)
    al = np.asarray(im)[..., 3]
    print(f"wrote {a.out}  coverage {float((al > 0).mean()):.2f}  alpha values {sorted(set(np.unique(al).tolist()))}")


if __name__ == "__main__":
    main()
