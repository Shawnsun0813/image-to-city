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
import json, sys, argparse, math
from pathlib import Path
import numpy as np
import cv2

WORK_W = 256          # analysis width (px); keeps the run well under a second
TOP_BLOCKS = 5
MERGE_DE = 6.0        # palette clusters closer than this (Lab ΔE) are one block (low so low-chroma prints keep their tones)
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


# ---------------------------------------------------------------- v2: frame trim, spatial regions, skyline
TOP_REGIONS = 8
REGION_MIN_SHARE = 0.01


def trim_box(bgr, max_frac=0.08):
    """Detect a uniform frame / margin strip on each side (picture frame, paper margin, caption band).
    A strip is trimmed while >= 85 % of its pixels lie within ΔE 10 of the strip median AND it differs
    from the image interior. Returns the content box as fractions [x0, y0, x1, y1]."""
    lab = to_lab(cv2.GaussianBlur(bgr, (3, 3), 0))
    H, W = lab.shape[:2]
    inner = np.median(lab[H // 4: 3 * H // 4, W // 4: 3 * W // 4].reshape(-1, 3), axis=0)

    def uniform(strip):
        px = strip.reshape(-1, 3)
        med = np.median(px, axis=0)
        frac = (np.linalg.norm(px - med, axis=1) < 10).mean()
        return frac >= 0.85 and np.linalg.norm(med - inner) > 12

    box = [0, 0, W, H]
    for side in range(4):
        lim = int((W if side in (0, 2) else H) * max_frac)
        for i in range(lim):
            strip = (lab[:, box[0]:box[0] + 1] if side == 0 else lab[box[1]:box[1] + 1, :] if side == 1
                     else lab[:, box[2] - 1:box[2]] if side == 2 else lab[box[3] - 1:box[3], :])
            if not uniform(strip):
                break
            if side == 0: box[0] += 1
            elif side == 1: box[1] += 1
            elif side == 2: box[2] -= 1
            else: box[3] -= 1
    return [box[0] / W, box[1] / H, box[2] / W, box[3] / H]


def bgr_full_res(img_path, box, width=900):
    img = cv2.imdecode(np.fromfile(str(img_path), np.uint8), cv2.IMREAD_COLOR)
    img = crop_frac(img, box)
    return cv2.resize(img, (width, max(1, round(img.shape[0] * width / img.shape[1]))), interpolation=cv2.INTER_AREA)


def crop_frac(img, f):
    H, W = img.shape[:2]
    return img[int(round(f[1] * H)):int(round(f[3] * H)), int(round(f[0] * W)):int(round(f[2] * W))]


def nearest_labels(lab, centres):
    c = np.array(centres, np.float32)
    lbl = np.linalg.norm(lab[..., None, :] - c[None, None], axis=-1).argmin(-1).astype(np.uint8)
    return cv2.medianBlur(lbl, 5)  # remove salt-and-pepper so regions are spatially meaningful


def regions(labels, lab, centres, top=TOP_REGIONS):
    """Spatially connected regions: same colour but not touching = two regions (e.g. sky vs ground)."""
    H, W = labels.shape
    out = []
    for c in range(len(centres)):
        n, cc, stats, cent = cv2.connectedComponentsWithStats((labels == c).astype(np.uint8), connectivity=8)
        for i in range(1, n):
            a = stats[i, cv2.CC_STAT_AREA] / (H * W)
            if a < REGION_MIN_SHARE:
                continue
            x, y, w, h = stats[i, :4]
            out.append({"cls": c, "share": float(a), "centroid": [float(cent[i][0] / W), float(cent[i][1] / H)],
                        "bbox": [float(x / W), float(y / H), float(w / W), float(h / H)], "_mask": cc == i})
    out.sort(key=lambda r: -r["share"])
    return out[:top] if top else out


def skyline(bgr):
    """Top silhouette y(x) as a fraction of height: first row (from the top) that departs from the top band colour.
    Works for any image; if nothing departs (all sky) the value is 1.0 for that column."""
    lab = to_lab(cv2.GaussianBlur(bgr, (5, 5), 0))
    H, W = lab.shape[:2]
    top = np.median(lab[: max(2, H // 30)].reshape(-1, 3), axis=0)
    d = np.linalg.norm(lab - top, axis=-1) > 14
    run = d & np.roll(d, -1, 0) & np.roll(d, -2, 0)
    run[-2:] = d[-2:]
    y = np.where(run.any(0), run.argmax(0), H - 1) / H
    y = cv2.medianBlur((y * 255).astype(np.uint8).reshape(1, -1), 9).ravel() / 255.0
    xs = np.linspace(0, W - 1, 48).astype(int)
    return [round(float(v), 4) for v in y[xs]]


def style_estimate(bgr):
    """Initial values for the rendering-layer style block, measured from the painting (generic optics only):
    ink lines = dark thin edges; flat bands = share of flat-colour pixels; brush facets = gradient coherence in textured
    areas; paper tooth = fine-scale energy in smooth areas; shadow hue/value = darks vs mid-tones. spec.style overrides."""
    lab = to_lab(bgr)
    L = lab[..., 0]
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    med = float(np.median(g))
    edges = cv2.Canny(g, int(max(10, 0.66 * med * 0.5)), int(min(255, 1.33 * med * 0.7))) > 0
    local = cv2.blur(L, (7, 7))
    dark_edge = edges & (L < local - 6.0)
    ink = float(np.clip((dark_edge.mean() - 0.015) / 0.05, 0, 1))
    mu = cv2.blur(L, (5, 5)); sd = np.sqrt(np.maximum(cv2.blur(L * L, (5, 5)) - mu * mu, 0))
    flat = float((sd < 2.2).mean())
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3); gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    jxx, jyy, jxy = (cv2.GaussianBlur(a, (0, 0), 3) for a in (gx * gx, gy * gy, gx * gy))
    coh = np.sqrt((jxx - jyy) ** 2 + 4 * jxy ** 2) / (jxx + jyy + 1e-6)
    textured = sd > 4.0
    coherence = float(coh[textured].mean()) if textured.any() else 0.0
    lap = np.abs(cv2.Laplacian(L, cv2.CV_32F, ksize=1))
    smooth = sd < 3.5
    tooth = float(lap[smooth].mean()) if smooth.any() else 0.0
    p15, p60 = np.percentile(L, 15), np.percentile(L, 60)
    dark = L < np.percentile(L, 20); mid = (L > np.percentile(L, 40)) & (L < np.percentile(L, 70))
    def hue(m):
        a, b = lab[..., 1][m].mean(), lab[..., 2][m].mean()
        return math.degrees(math.atan2(b, a)), math.hypot(a, b)
    hd, cd = hue(dark); hm, cm = hue(mid)
    dh = abs((hd - hm + 180) % 360 - 180) if cd > 3.0 else 0.0
    H = L.shape[0]
    top_drop = float(L[int(H * 0.15):int(H * 0.35)].mean() - L[:int(H * 0.12)].mean())
    return {
        "ink_outline_strength": round(ink, 2),
        "shade_bands": round(float(np.clip((flat - 0.30) / 0.40, 0, 1)) * 0.8, 2),
        "brush_facet": round(float(np.clip((coherence - 0.30) / 0.30, 0, 1)) * 0.8, 2),
        "canvas_tooth": round(float(np.clip((tooth - 0.6) / 1.6, 0, 1)) * 0.8, 2),
        "shadow_hue_shift_deg": round(float(np.clip(dh, 0, 60)), 1),
        "shadow_value": round(float(np.clip((p15 / max(p60, 1)) ** 1.0, 0.35, 0.75)), 2),
        "bokashi_band": round(float(np.clip(top_drop / 12.0, 0, 1)) * 0.7, 2),
        "_measures": {"dark_edge_share": round(float(dark_edge.mean()), 4), "flat_share": round(flat, 3),
                      "gradient_coherence": round(coherence, 3), "fine_energy_smooth": round(tooth, 3),
                      "dark_vs_mid_hue_deg": round(dh, 1), "top_band_drop_L": round(top_drop, 2)},
    }


def extract(img_path, k=6, content_box=None):
    bgr0, size = load(img_path)
    box = content_box or trim_box(bgr0)
    bgr = cv2.resize(crop_frac(bgr0, box), (WORK_W, max(1, round(crop_frac(bgr0, box).shape[0] * WORK_W / crop_frac(bgr0, box).shape[1]))),
                     interpolation=cv2.INTER_AREA)
    lab = to_lab(bgr)
    L = lab[..., 0]
    blocks = palette_blocks(bgr, lab, k)
    centres = [b["lab"] for b in blocks]
    labels = nearest_labels(to_lab(cv2.pyrMeanShiftFiltering(bgr, 6, 14)), centres)
    regs = regions(labels, lab, centres)
    for i, r in enumerate(regs):
        m = r.pop("_mask")
        r["id"] = f"R{i+1}"
        r["lab"] = [round(float(v), 2) for v in lab[m].mean(axis=0)]
        r["hex"] = blocks[r["cls"]]["hex"]
    return {
        "schema": "visual_inventory/2",
        "source": str(img_path).replace("\\", "/"),
        "size_px": list(size),
        "content_box_frac": [round(v, 4) for v in box],
        "analysis_px": [bgr.shape[1], bgr.shape[0]],
        "regions": regs,
        "style_estimate": style_estimate(bgr_full_res(img_path, box)),
        "skyline": skyline(bgr),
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
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8")) if (city / "spec.json").exists() else {}
    inv = extract(find_painting(city), a.k, spec.get("painting", {}).get("content_box_frac"))
    out = city / "build" / "visual_inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8")
    v = inv["value"]
    print(f"[inventory] {city.name}: median L {v['median_L01']:.2f}  contrast {v['contrast_p90_p10']:.1f}  "
          f"chroma {inv['colour']['chroma_mean']:.1f}")
    print(f"  content box {inv['content_box_frac']}")
    for r in inv["regions"]:
        print(f"  {r['id']} {r['hex']} share {r['share']:.2f} centroid ({r['centroid'][0]:.2f},{r['centroid'][1]:.2f})")
    for b in inv["blocks"]:
        print(f"  {b['id']} {b['hex']} share {b['share']:.2f} centroid ({b['centroid'][0]:.2f},{b['centroid'][1]:.2f})")
    print(f"  -> {out}")


if __name__ == "__main__":
    main()
