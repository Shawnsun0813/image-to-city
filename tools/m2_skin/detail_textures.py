"""Seamless tileable painterly detail bases for M2 v2 close-up surfaces (procedural, painting-agnostic, $0).

  python tools/m2_skin/detail_textures.py [--size 512]

Writes tools/m2_skin/detail/{plaster,stone,roof,ground,foliage}.png: grayscale, mean ~0.5, used as a multiplicative
high-frequency layer under the baked M2 colour (0.5 = no change). Every texture tiles seamlessly (periodic noise,
strokes drawn with wrap-around). Deterministic (fixed seed).
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "detail"


def periodic_noise(n, scale, rng):
    """Tileable band-limited noise via FFT filtering of white noise."""
    w = rng.standard_normal((n, n))
    f = np.fft.fft2(w)
    fy = np.fft.fftfreq(n)[:, None]
    fx = np.fft.fftfreq(n)[None, :]
    r = np.sqrt(fx ** 2 + fy ** 2) * n
    filt = np.exp(-(r / scale) ** 2)
    out = np.real(np.fft.ifft2(f * filt))
    out -= out.mean()
    return out / (np.abs(out).max() + 1e-9)


def strokes(n, count, length, width, angle_mu, angle_sd, rng, value_sd=0.35):
    """Short painterly strokes with wrap-around (drawn on a 3x3 canvas, centre tile kept)."""
    big = Image.new("F", (n * 3, n * 3), 0.0)
    d = ImageDraw.Draw(big)
    for _ in range(count):
        x, y = rng.uniform(0, n), rng.uniform(0, n)
        a = rng.normal(angle_mu, angle_sd)
        L = length * rng.uniform(0.6, 1.3)
        v = rng.normal(0.0, value_sd)
        dx, dy = np.cos(a) * L / 2, np.sin(a) * L / 2
        for ox in (0, n, 2 * n):
            for oy in (0, n, 2 * n):
                d.line([(x + ox - dx, y + oy - dy), (x + ox + dx, y + oy + dy)], fill=float(v), width=int(max(1, width * rng.uniform(0.7, 1.3))))
    from scipy import ndimage
    arr = ndimage.gaussian_filter(np.asarray(big, dtype=np.float64), 0.8, mode="wrap")
    return arr[n:2 * n, n:2 * n]


def to_png(a, contrast, path):
    a = 0.5 + a * contrast
    Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L").save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=512)
    n = ap.parse_args().size
    OUT.mkdir(exist_ok=True)
    rng = np.random.default_rng(20261201)
    # plaster: soft mottling + loose cross-hatched brush strokes
    plaster = 0.55 * periodic_noise(n, 6, rng) + 0.25 * periodic_noise(n, 40, rng) \
        + 0.5 * strokes(n, 900, n * 0.06, 3, 0.7, 0.5, rng) + 0.4 * strokes(n, 600, n * 0.05, 2, -0.8, 0.4, rng)
    to_png(plaster, 0.22, OUT / "plaster.png")
    # stone: block courses (rows of staggered blocks, dark joints) + mottling
    y, x = np.mgrid[0:n, 0:n] / n
    rows = 8
    ry = (y * rows) % 1.0
    row_i = np.floor(y * rows)
    rx = (x * 5 + 0.5 * (row_i % 2)) % 1.0
    joints = np.minimum(np.minimum(ry, 1 - ry) * 14, 1) * np.minimum(np.minimum(rx, 1 - rx) * 22, 1)
    stone = (joints - 0.85) * 1.2 + 0.45 * periodic_noise(n, 10, rng) + 0.3 * strokes(n, 500, n * 0.05, 2, 0.0, 0.6, rng)
    to_png(stone, 0.28, OUT / "stone.png")
    # roof: horizontal tile rows with per-tile value jitter and curved tile edges
    rows = 16
    ry = (y * rows) % 1.0
    row_i = np.floor(y * rows)
    cols = 12
    cx = (x * cols + 0.5 * (row_i % 2)) % 1.0
    tile_id = np.floor(x * cols + 0.5 * (row_i % 2)) + row_i * 31
    jit = (np.sin(tile_id * 12.9898) * 43758.5453) % 1.0 - 0.5
    edge = -np.clip(0.18 - ry, 0, 1) * 4 - np.clip(np.abs(cx - 0.5) - 0.44, 0, 1) * 8
    roof = 0.35 * jit + edge * 0.9 + 0.25 * periodic_noise(n, 12, rng) + 0.25 * strokes(n, 400, n * 0.04, 2, 0.0, 0.2, rng)
    to_png(roof, 0.3, OUT / "roof.png")
    # ground: cobble / earth dabs
    ground = 0.5 * periodic_noise(n, 16, rng) + 0.3 * periodic_noise(n, 60, rng) + 0.55 * strokes(n, 1500, n * 0.025, 4, 0.0, 1.6, rng)
    to_png(ground, 0.24, OUT / "ground.png")
    # foliage: leafy dabs in clusters
    foliage = 0.4 * periodic_noise(n, 8, rng) + 0.8 * strokes(n, 2200, n * 0.02, 5, 1.2, 1.2, rng, value_sd=0.5)
    to_png(foliage, 0.26, OUT / "foliage.png")
    for f in sorted(OUT.glob("*.png")):
        a = np.asarray(Image.open(f), dtype=np.float64) / 255
        seam = max(np.abs(a[0] - a[-1]).mean(), np.abs(a[:, 0] - a[:, -1]).mean())
        print(f"{f.name}: mean {a.mean():.3f} std {a.std():.3f} edge-seam diff {seam:.3f}")


if __name__ == "__main__":
    main()
