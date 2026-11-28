"""Visual gate (确定性视觉门禁) — compare the painting-camera render with the painting's visual inventory.

Runs in ~2 s, no LLM. MUST pass before any blind review is spawned (WORKFLOW v1.7 规则 2).
Generic for any painting: it only compares image statistics, never named objects.

Checks (each tagged with the layer that owns the fix, see verification/harness/routing.json):
  block_share     structure    each top-5 painting colour block: |render share - painting share| <= 0.15
  block_position  composition  centroid of each block (share >= 0.08) moves <= 0.15 of the frame
  dark_share      rendering    render pixels darker than the painting's p15 >= half of the painting's 15 %
  bright_share    rendering    render pixels brighter than the painting's p85 <= double the painting's 15 %
  median_value    rendering    |median L| difference <= 0.12
  contrast        rendering    (p90 - p10) ratio render / painting >= 0.70
  chroma          rendering    mean chroma ratio in [0.60, 1.60]
  value_layout    composition  correlation of the 16x12 notan grids >= 0.50
  walk_empty      structure    every walk / lookback shot: largest flat, featureless area <= 0.35 of frame

Inputs : <city>/build/visual_inventory.json (run visual_inventory.py first; auto-run if missing)
         <city>/build/shots/painting.png (+ walk_*.png, lookback.png)
Outputs: <city>/build/visual_gate.json, <city>/build/visual_gate.png
Exit code 0 = PASS, 1 = FAIL.

Usage: python verification/tools/visual_gate.py coldstart/<city>
"""
import json, sys, argparse
from pathlib import Path
import numpy as np
import cv2

sys.path.insert(0, str(Path(__file__).parent))
import visual_inventory as vi  # noqa: E402

TH = {
    "block_share_fail": 0.15, "block_share_warn": 0.08, "block_min_share": 0.05,
    "block_pos_fail": 0.15, "block_pos_min_share": 0.08,
    "dark_ratio_min": 0.5, "bright_ratio_max": 2.0,
    "median_fail": 0.12, "contrast_ratio_min": 0.70,
    "chroma_ratio": (0.60, 1.60), "layout_corr_min": 0.50,
    "walk_empty_fail": 0.35, "walk_flat_std": 1.6,
}


def classify(render_lab, inv):
    """Assign every render pixel to the nearest painting block after neutralising global exposure
    (L quantile-mapped to the painting) and global saturation (chroma scaled by the median ratio).
    Hue is preserved, so a missing green / blue / grey mass still shows up as a missing block."""
    L = render_lab[..., 0]
    q_p = np.array([inv["value"]["quantiles_L"][f"p{p:02d}"] for p in (5, 10, 15, 25, 50, 75, 85, 90, 95)])
    q_r = np.percentile(L, [5, 10, 15, 25, 50, 75, 85, 90, 95])
    Lm = np.interp(L, q_r, q_p)
    a, b = render_lab[..., 1], render_lab[..., 2]
    C = np.hypot(a, b)
    ratio = inv["colour"]["chroma_mean"] / max(float(C.mean()), 1e-3)
    lab = np.stack([Lm, a * ratio, b * ratio], -1)
    centres = np.array(inv["all_block_centres_lab"], np.float32)
    d = np.linalg.norm(lab[..., None, :] - centres[None, None], axis=-1)
    return d.argmin(-1)


def flat_share(bgr):
    """Largest connected featureless region (very low local luminance variation), as share of frame."""
    L = vi.to_lab(bgr)[..., 0]
    mu = cv2.blur(L, (9, 9))
    sd = np.sqrt(np.maximum(cv2.blur(L * L, (9, 9)) - mu * mu, 0))
    flat = (sd < TH["walk_flat_std"]).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(flat, connectivity=4)
    if n <= 1:
        return 0.0, None
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return float(stats[i, cv2.CC_STAT_AREA] / flat.size), (lab == i)


def status(fail, warn=False):
    return "FAIL" if fail else ("WARN" if warn else "PASS")


def run(city: Path):
    inv_p = city / "build" / "visual_inventory.json"
    if not inv_p.exists():
        inv_p.write_text(json.dumps(vi.extract(vi.find_painting(city)), ensure_ascii=False, indent=1), encoding="utf-8")
    inv = json.loads(inv_p.read_text(encoding="utf-8"))
    shots = city / "build" / "shots"
    W, H = inv["analysis_px"]
    rbgr = cv2.imdecode(np.fromfile(str(shots / "painting.png"), np.uint8), cv2.IMREAD_COLOR)
    rbgr = cv2.resize(rbgr, (W, H), interpolation=cv2.INTER_AREA)
    rlab = vi.to_lab(rbgr)
    checks = []

    # 1-2 blocks: share (structure) and position (composition)
    idx = classify(vi.to_lab(cv2.pyrMeanShiftFiltering(rbgr, 6, 14)), inv)
    centres = inv["all_block_centres_lab"]
    for bl in inv["blocks"]:
        j = int(np.argmin([np.linalg.norm(np.array(c) - bl["lab"]) for c in centres]))
        g = vi.block_geometry(idx == j)
        if bl["share"] >= TH["block_min_share"]:
            d = g["share"] - bl["share"]
            checks.append({"id": f"block_share:{bl['id']}", "layer": "structure", "block": bl["id"], "hex": bl["hex"],
                           "painting": round(bl["share"], 3), "render": round(g["share"], 3), "delta": round(d, 3),
                           "limit": f"±{TH['block_share_fail']}",
                           "status": status(abs(d) > TH["block_share_fail"], abs(d) > TH["block_share_warn"]),
                           "hint": ("too little" if d < 0 else "too much") + f" of colour block {bl['hex']} on screen"})
        if bl["share"] >= TH["block_pos_min_share"] and g["centroid"][0] is not None:
            dx = g["centroid"][0] - bl["centroid"][0]; dy = g["centroid"][1] - bl["centroid"][1]
            m = max(abs(dx), abs(dy))
            checks.append({"id": f"block_position:{bl['id']}", "layer": "composition", "block": bl["id"], "hex": bl["hex"],
                           "painting": [round(v, 3) for v in bl["centroid"]], "render": [round(v, 3) for v in g["centroid"]],
                           "delta": round(m, 3), "limit": f"≤{TH['block_pos_fail']}",
                           "status": status(m > TH["block_pos_fail"], m > TH["block_pos_fail"] * 0.6),
                           "hint": f"block {bl['hex']} centre shifted dx={dx:+.2f} dy={dy:+.2f} (frame units)"})

    # 3-7 value & colour (rendering)
    pv = inv["value"]
    rv = vi.value_stats(rlab[..., 0], pv["dark_threshold_L"], pv["bright_threshold_L"])
    dr = rv["dark_share"] / max(pv["dark_share"], 1e-3)
    checks.append({"id": "dark_share", "layer": "rendering", "painting": round(pv["dark_share"], 3), "render": round(rv["dark_share"], 3),
                   "delta": round(dr, 2), "limit": f"ratio ≥{TH['dark_ratio_min']}", "status": status(dr < TH["dark_ratio_min"], dr < 0.75),
                   "hint": f"pixels darker than L{pv['dark_threshold_L']:.0f}: render has {dr:.0%} of the painting's dark share"})
    br = rv["bright_share"] / max(pv["bright_share"], 1e-3)
    checks.append({"id": "bright_share", "layer": "rendering", "painting": round(pv["bright_share"], 3), "render": round(rv["bright_share"], 3),
                   "delta": round(br, 2), "limit": f"ratio ≤{TH['bright_ratio_max']}", "status": status(br > TH["bright_ratio_max"], br > 1.5),
                   "hint": f"pixels brighter than L{pv['bright_threshold_L']:.0f}: {br:.0%} of the painting's bright share"})
    dm = rv["median_L01"] - pv["median_L01"]
    checks.append({"id": "median_value", "layer": "rendering", "painting": round(pv["median_L01"], 3), "render": round(rv["median_L01"], 3),
                   "delta": round(dm, 3), "limit": f"±{TH['median_fail']}", "status": status(abs(dm) > TH["median_fail"], abs(dm) > 0.08),
                   "hint": "overall image too " + ("bright" if dm > 0 else "dark")})
    cr = rv["contrast_p90_p10"] / max(pv["contrast_p90_p10"], 1e-3)
    checks.append({"id": "contrast", "layer": "rendering", "painting": round(pv["contrast_p90_p10"], 1), "render": round(rv["contrast_p90_p10"], 1),
                   "delta": round(cr, 2), "limit": f"ratio ≥{TH['contrast_ratio_min']}", "status": status(cr < TH["contrast_ratio_min"], cr < 0.85),
                   "hint": f"value range is {cr:.0%} of the painting's (grey / hazy if low)"})
    rc = vi.chroma_stats(rlab)
    chr_ = rc["chroma_mean"] / max(inv["colour"]["chroma_mean"], 1e-3)
    lo, hi = TH["chroma_ratio"]
    checks.append({"id": "chroma", "layer": "rendering", "painting": round(inv["colour"]["chroma_mean"], 1), "render": round(rc["chroma_mean"], 1),
                   "delta": round(chr_, 2), "limit": f"ratio {lo}–{hi}", "status": status(not lo <= chr_ <= hi, not 0.75 <= chr_ <= 1.35),
                   "hint": f"saturation is {chr_:.0%} of the painting's"})

    # 8 value layout (composition): where the lights and darks sit
    pg = np.array(inv["layout_grid"]).ravel(); rg = vi.layout_grid(rlab[..., 0]).ravel()
    corr = float(np.corrcoef(pg, rg)[0, 1]) if pg.std() > 0 and rg.std() > 0 else 0.0
    checks.append({"id": "value_layout", "layer": "composition", "painting": None, "render": round(corr, 3), "delta": round(corr, 3),
                   "limit": f"corr ≥{TH['layout_corr_min']}", "status": status(corr < TH["layout_corr_min"], corr < 0.65),
                   "hint": "light/dark masses are not where the painting has them"})

    # 9 walk / lookback emptiness (structure)
    flats = {}
    for p in sorted(shots.glob("walk_*.png")) + sorted(shots.glob("lookback.png")):
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        img = cv2.resize(img, (W, round(img.shape[0] * W / img.shape[1])), interpolation=cv2.INTER_AREA)
        s, _ = flat_share(img)
        flats[p.stem] = s
        checks.append({"id": f"walk_empty:{p.stem}", "layer": "structure", "painting": None, "render": round(s, 3), "delta": round(s, 3),
                       "limit": f"≤{TH['walk_empty_fail']}", "status": status(s > TH["walk_empty_fail"], s > 0.25),
                       "hint": f"{p.stem}: {s:.0%} of the frame is one flat, featureless area (empty ground / blank wall / bare sky)"})

    fails = [c for c in checks if c["status"] == "FAIL"]
    res = {"schema": "visual_gate/1", "city": city.name, "verdict": "FAIL" if fails else "PASS",
           "fail_count": len(fails), "warn_count": sum(c["status"] == "WARN" for c in checks),
           "fails_by_layer": {L: [c["id"] for c in fails if c["layer"] == L] for L in ("structure", "composition", "rendering")},
           "thresholds": {k: v for k, v in TH.items()}, "checks": checks}
    (city / "build" / "visual_gate.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    _overlay(city, inv, rbgr, idx)
    return res


def _overlay(city, inv, rbgr, ridx):
    pbgr, _ = vi.load(vi.find_painting(city))
    pbgr = cv2.resize(pbgr, (rbgr.shape[1], rbgr.shape[0]))
    centres = np.array(inv["all_block_centres_lab"], np.float32)
    pidx = np.linalg.norm(vi.to_lab(cv2.pyrMeanShiftFiltering(pbgr, 6, 14))[..., None, :] - centres[None, None], axis=-1).argmin(-1)
    lut = np.array([cv2.cvtColor(np.array([[c]], np.float32), cv2.COLOR_Lab2BGR)[0, 0] for c in centres])
    pm = (np.clip(lut[pidx], 0, 1) * 255).astype(np.uint8); rm = (np.clip(lut[ridx], 0, 1) * 255).astype(np.uint8)
    grid = np.vstack([np.hstack([pbgr, rbgr]), np.hstack([pm, rm])])
    grid = cv2.resize(grid, (grid.shape[1] * 2, grid.shape[0] * 2), interpolation=cv2.INTER_NEAREST)
    for txt, xy in (("painting", (8, 22)), ("render", (grid.shape[1] // 2 + 8, 22)),
                    ("painting blocks", (8, grid.shape[0] // 2 + 22)), ("render -> painting blocks", (grid.shape[1] // 2 + 8, grid.shape[0] // 2 + 22))):
        cv2.putText(grid, txt, xy, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3); cv2.putText(grid, txt, xy, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    cv2.imencode(".png", grid)[1].tofile(str(city / "build" / "visual_gate.png"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    a = ap.parse_args()
    r = run(Path(a.city))
    print(f"[visual_gate] {r['city']}: {r['verdict']}  ({r['fail_count']} fail, {r['warn_count']} warn)")
    for c in r["checks"]:
        if c["status"] != "PASS":
            print(f"  {c['status']:4} [{c['layer']:11}] {c['id']:24} painting={c['painting']} render={c['render']}  {c['hint']}")
    sys.exit(0 if r["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
