"""Visual inventory (原画视觉清单) — generic image statistics for ANY input painting.

No object classes are hard-coded (no "vegetation", "water", "roof" ...). The script only measures what any
image has, so it works the same for a hill town, a rainy night street, a snowy castle or a modern block:

  1. value (明度)      : luminance quantiles, contrast, dark / bright share (dark/bright thresholds = the
                         painting's own 15th / 85th percentile, so "dark" is defined relative to the painting)
  2. colour (色彩)     : mean / p90 chroma, dominant palette (k-means in Lab)
  3. blocks (视觉块)   : the painting's top-5 colour blocks (palette clusters after smoothing), each with
                         screen share, centroid, 10-90% extent and a coarse 8x6 occupancy grid
  4. layout (明暗布局) : a 16x12 grid of normalised luminance (the painting's notan)

Output: <city>/build/visual_inventory.json  (also used by visual_gate.py to classify the render's pixels
into the SAME blocks, so block shares are directly comparable).

Usage: python verification/tools/visual_inventory.py coldstart/<city> [--k 6]
"""
import json, sys, argparse
from pathlib import Path
import numpy as np
import cv2

WORK_W = 256          # analysis width (px); keeps the run well under a second
TOP_BLOCKS = 5
MERGE_DE = 10.0       # palette clusters closer than this (Lab ΔE) are one block
GRID = (16, 12)       # value-layout grid
OCC = (8, 6)          # per-block occupancy grid


def load(path, width=WORK_W):
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"cannot read {path}")
    h, w = img.shape[:2]
    small = cv2.resize(img, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    return small, (w, h)


def to_lab(bgr):
    lab = cv2.cvtColor(bgr.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)  # L 0..100, a/b ~ -128..127
    return lab


def find_painting(city: Path):
    for n in ("painting.jpg", "painting.png", "painting.jpeg"):
        if (city / n).exists():
            return city / n
    raise SystemExit(f"no painting.* in {city}")


def value_stats(L, dark_t=None, bright_t=None):
    q = {f"p{p:02d}": float(np.percentile(L, p)) for p in (5, 10, 15, 25, 50, 75, 85, 90, 95)}
    dark_t = q["p15"] if dark_t is None else dark_t
    bright_t = q["p85"] if bright_t is None else bright_t
    return {
        "quantiles_L": q,
        "median_L01": q["p50"] / 100.0,
        "contrast_p90_p10": q["p90"] - q["p10"],
        "dark_threshold_L": dark_t, "dark_share": float((L < dark_t).mean()),
        "bright_threshold_L": bright_t, "bright_share": float((L > bright_t).mean()),
    }


def chroma_stats(lab):
    C = np.hypot(lab[..., 1], lab[..., 2])
    return {"chroma_mean": float(C.mean()), "chroma_p90": float(np.percentile(C, 90))}


def layout_grid(L):
    g = cv2.resize(L, GRID, interpolation=cv2.INTER_AREA)
    lo, hi = np.percentile(L, 5), np.percentile(L, 95)
    return np.clip((g - lo) / max(hi - lo, 1e-3), 0, 1)


def block_geometry(mask):
    H, W = mask.shape
    share = float(mask.mean())
    if share <= 0:
        return {"share": 0.0, "centroid": [None, None], "extent": None, "occupancy": [[0.0] * OCC[0]] * OCC[1]}
    ys, xs = np.nonzero(mask)
    occ = cv2.resize(mask.astype(np.float32), OCC, interpolation=cv2.INTER_AREA)
    return {
        "share": share,
        "centroid": [float(xs.mean() / W), float(ys.mean() / H)],
        "extent": [float(np.percentile(xs, 10) / W), float(np.percentile(ys, 10) / H),
                   float(np.percentile(xs, 90) / W), float(np.percentile(ys, 90) / H)],
        "occupancy": np.round(occ, 3).tolist(),
    }


def palette_blocks(bgr, lab, k):
    """k-means in Lab on a mean-shift-smoothed image, then merge near-identical clusters."""
    smooth = cv2.pyrMeanShiftFiltering(bgr, 6, 14)
    slab = to_lab(smooth)
    X = slab.reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.2)
    cv2.setRNGSeed(7)
    _, lab_idx, centres = cv2.kmeans(X, k, None, crit, 4, cv2.KMEANS_PP_CENTERS)
    lab_idx = lab_idx.ravel()
    # merge clusters closer than MERGE_DE (union-find on centres)
    parent = list(range(k))
    def f(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i in range(k):
        for j in range(i + 1, k):
            if np.linalg.norm(centres[i] - centres[j]) < MERGE_DE:
                parent[f(j)] = f(i)
    roots = sorted({f(i) for i in range(k)})
    remap = np.array([roots.index(f(i)) for i in range(k)])
    idx = remap[lab_idx].reshape(bgr.shape[:2])
    blocks = []
    for b in range(len(roots)):
        m = idx == b
        if not m.any():
            continue
        c = lab[m].mean(axis=0)
        blocks.append({"lab": [round(float(v), 2) for v in c], "_mask": m})
    blocks.sort(key=lambda d: -d["_mask"].mean())
    out = []
    for i, bl in enumerate(blocks):
        g = block_geometry(bl.pop("_mask"))
        L, a, b_ = bl["lab"]
        rgb = cv2.cvtColor(np.array([[[L, a, b_]]], np.float32), cv2.COLOR_Lab2RGB)[0, 0]
        out.append({"id": f"B{i+1}", "hex": "#%02x%02x%02x" % tuple(int(np.clip(v, 0, 1) * 255) for v in rgb),
                    **bl, **g})
    return out


def extract(img_path, k=6):
    bgr, size = load(img_path)
    lab = to_lab(bgr)
    L = lab[..., 0]
    blocks = palette_blocks(bgr, lab, k)
    return {
        "schema": "visual_inventory/1",
        "source": str(img_path).replace("\\", "/"),
        "size_px": list(size),
        "analysis_px": [bgr.shape[1], bgr.shape[0]],
        "value": value_stats(L),
        "colour": chroma_stats(lab),
        "blocks": blocks[:TOP_BLOCKS],
        "all_block_centres_lab": [b["lab"] for b in blocks],
        "layout_grid": np.round(layout_grid(L), 3).tolist(),
        "note": "Generic statistics only: no semantic classes. Blocks are colour regions of THIS painting; "
                "visual_gate.py classifies render pixels into the same blocks.",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--k", type=int, default=6)
    a = ap.parse_args()
    city = Path(a.city)
    inv = extract(find_painting(city), a.k)
    out = city / "build" / "visual_inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8")
    v = inv["value"]
    print(f"[inventory] {city.name}: median L {v['median_L01']:.2f}  contrast {v['contrast_p90_p10']:.1f}  "
          f"chroma {inv['colour']['chroma_mean']:.1f}")
    for b in inv["blocks"]:
        print(f"  {b['id']} {b['hex']} share {b['share']:.2f} centroid ({b['centroid'][0]:.2f},{b['centroid'][1]:.2f})")
    print(f"  -> {out}")


if __name__ == "__main__":
    main()
