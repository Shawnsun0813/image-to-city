"""Painting-derived brush detail for the procedural ridges / hills (not baked), painting-agnostic, $0.

  python tools/m2_skin/ridge_brush.py coldstart/<city> export/<city>   -> export/<city>/skin/ridge_brush.png

Samples only the painting pixels that the M1 ridges / hill cover in the fitted painting camera (id pass; fallback: the
calm half of the painting), so no houses, people or bridges leak in; keeps only the high-frequency part as a per-channel ratio to a wide blur (stroke direction, size and coloured edges survive; the
local colour does not - the ridge keeps its builder colour), quilts random stroke-sized patches with Hann windows on a torus (seamless, no mirror pattern), soft-clamps it.
Encoding (linear, read as Non-Color): value 0.5 = no change, 0.5 + 0.5 * (ratio - 1) / AMP otherwise.
tools/render_blender.py multiplies the ridge colour by 1 + (v - 0.5) * 2 * AMP * strength (world box projection).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_lock as SL  # noqa: E402

AMP = 0.35          # +-35 % of the colour at full scale
SIZE = 1024


def ridge_mask(bundle: Path, size) -> np.ndarray | None:
    """pixels of the painting that the M1 ridges / hill occupy in the fitted painting camera (id pass), eroded"""
    idp, idj = bundle / "id_painting.png", bundle / "ids.json"
    if not (idp.exists() and idj.exists()):
        return None
    from scipy import ndimage as ndi
    J = json.loads(idj.read_text(encoding="utf-8"))
    lut = np.array(J["lut"], float)
    raw = np.asarray(Image.open(idp).convert("RGB").resize(size, Image.NEAREST))
    q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
    codes = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
    want = [v for k, v in J["nodes"].items() if k in ("Ridges", "Hill") or k.startswith("Ridge")]
    m = np.isin(codes, want)
    return ndi.binary_erosion(m, iterations=6)


def build(painting: Path, bundle: Path, seed: int = 3) -> tuple[Image.Image, dict]:
    im = Image.open(painting).convert("RGB")
    im = SL._inner(im, 0.04)
    W = 1600
    im = im.resize((W, int(im.height * W / im.width)), Image.LANCZOS)
    a = np.asarray(im).astype(np.float64) / 255.0 + 0.02
    b = np.asarray(im.filter(ImageFilter.GaussianBlur(14))).astype(np.float64) / 255.0 + 0.02
    r = a / b
    L = r.mean(-1, keepdims=True)
    r = L + 0.6 * (r - L)                                      # mostly value, a little stroke colour
    m = ridge_mask(bundle, im.size)
    src = "ridge pixels of the painting (id pass)"
    P = 40                                                     # patch px at painting scale (~ one brush stroke)
    if m is None or m.mean() < 0.02:
        e = np.asarray(im.convert("L").filter(ImageFilter.FIND_EDGES), float)
        m = e < np.percentile(e, 50)                           # fallback: the calmer half of the painting
        src = "calm half of the painting (no ridge pixels visible)"
    from scipy import ndimage as ndi
    ok = ndi.minimum_filter(m.astype(np.uint8), size=P) > 0   # patch fully inside the mask
    ys, xs = np.where(ok[: -P, : -P])
    if len(ys) < 50:
        ys, xs = np.where(np.ones((r.shape[0] - P, r.shape[1] - P), bool))
        src += " (too few, whole painting)"
    rng = np.random.default_rng(seed)
    N = 512
    acc = np.zeros((N, N, 3))
    wsum = np.zeros((N, N, 1))
    win = np.outer(np.hanning(P), np.hanning(P))[..., None] + 1e-3
    for _ in range(int(3.0 * (N / P * 2) ** 2)):              # dense random quilting on a torus -> seamless
        k = rng.integers(len(ys))
        patch = r[ys[k]: ys[k] + P, xs[k]: xs[k] + P]
        if rng.random() < 0.5:
            patch = patch[:, ::-1]
        oy, ox = rng.integers(N), rng.integers(N)
        iy = (np.arange(P) + oy) % N
        ix = (np.arange(P) + ox) % N
        acc[np.ix_(iy, ix)] += patch * win
        wsum[np.ix_(iy, ix)] += win
    t = acc / wsum
    sel = r[ys[:: max(1, len(ys) // 4000)], xs[:: max(1, len(xs) // 4000)]]
    t = 1 + (t - t.mean((0, 1))) * (sel.std(0).mean() / (t.std(0).mean() + 1e-9))   # restore the source contrast
    t = 1 + np.tanh((t - 1) / AMP) * AMP
    v = np.clip(0.5 + 0.5 * (t - 1) / AMP, 0, 1)
    out = Image.fromarray((v * 255).round().astype(np.uint8)).resize((SIZE, SIZE), Image.BICUBIC)
    return out, {"source": src, "candidates": int(len(ys))}


def main():
    city, bundle = Path(sys.argv[1]), Path(sys.argv[2])
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    out = bundle / "skin" / "ridge_brush.png"
    im, info = build(painting, bundle)
    im.save(out)
    a = np.asarray(im).astype(float) / 255
    print(f"{out}  {im.size}  mean {a.mean():.3f}  std {a.std():.3f}  amp {AMP}  {info}")


if __name__ == "__main__":
    main()
