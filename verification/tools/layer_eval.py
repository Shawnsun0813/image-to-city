"""Three separate layer verdicts (2026-11-29). Painting-agnostic; reads only build artefacts.

  Structure   : city compiler PASS, walk test PASS, physical scale PASS, local edit kept (patch freeze, if a patch ran)
  Composition : painting camera alignment (RMS < 5 % of width), >= 2 distant ridge layers with separated haze,
                pure-sky backdrop (procedural sky, no painting projected into the sky)
  Painting    : colour accuracy (calibration lit error <= 8/255), surface brushwork + foliage massing switched on,
                blind review mean >= 3.5 (latest review file for the city)

A layer's verdict never depends on another layer's metrics: a structure patch is judged on structure only.

Usage: python verification/tools/layer_eval.py coldstart/<city> [--patch-log path] [--calib path]
Writes <city>/build/layer_eval.json
"""
import json, re, sys, argparse, glob
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def jload(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return d


def physical_scale(L):
    """Human-scale sanity of compiled geometry (generic ranges)."""
    bad = []
    for b in L.get("buildings", []):
        if not 2.3 <= float(b["h"]) <= 30.0:
            bad.append(f"building {b['id']} height {b['h']} m")
        if not (1.5 <= float(b["w"]) <= 40 and 1.5 <= float(b["d"]) <= 40):
            bad.append(f"building {b['id']} footprint {b['w']}x{b['d']} m")
    for s in L.get("streets", []):
        if not 0.9 <= float(s["width"]) <= 14.0:
            bad.append(f"street {s['id']} width {s['width']} m")
        ys, pts = s.get("y", []), s.get("pts", [])
        for i in range(len(pts) - 1):
            run = ((pts[i + 1][0] - pts[i][0]) ** 2 + (pts[i + 1][1] - pts[i][1]) ** 2) ** 0.5
            if run > 0.5 and s["kind"] != "stair" and abs(ys[i + 1] - ys[i]) / run > 0.18:
                bad.append(f"street {s['id']} segment {i} grade {abs(ys[i + 1] - ys[i]) / run:.0%} > 18 % (not a stair)")
    for t in L.get("trees", []):
        if not 1.5 <= float(t["h"]) <= 35.0:
            bad.append(f"tree height {t['h']} m"); break
    return bad


def run(city: Path, patch_log=None, calib=None):
    b = city / "build"
    L = jload(b / "layout.json", {})
    ck = jload(b / "checks.json", {})
    wk = jload(b / "walk.json", {})
    out = {"city": city.name}

    # ---------------- structure
    scale_bad = physical_scale(L)
    pl = jload(patch_log, {}) if patch_log else {}
    s = {"compile": bool(ck) and not ck.get("errors"), "walk": bool(wk.get("ok")), "physical_scale": not scale_bad,
         "local_edit_kept": pl.get("freeze_ok", True) if pl else True,
         "details": {"compile_errors": ck.get("errors", []), "walk_problems": len(wk.get("problems", [])),
                     "scale_issues": scale_bad[:10], "patch": pl.get("result") if pl else "no patch in this build"}}
    s["verdict"] = "PASS" if all(s[k] for k in ("compile", "walk", "physical_scale", "local_edit_kept")) else "FAIL"
    out["structure"] = s

    # ---------------- composition
    cam = L.get("camera", {})
    W = (cam.get("size_px") or [1, 1])[0]
    rms = float(cam.get("rms_px", 9e9))
    ridges = [r for r in L.get("ridges", []) if r.get("id") != "auto_lookback_ridge"]
    hazes = sorted(float(r.get("haze", 0.0)) for r in ridges)
    c = {"camera_alignment": rms < 0.05 * W, "ridge_layers": len(ridges) >= 2 and (hazes[-1] - hazes[0] >= 0.15 if hazes else False),
         "pure_sky_backdrop": not L.get("sky_backdrop_image"),
         "details": {"rms_px": round(rms, 1), "rms_pct_width": round(100 * rms / max(W, 1), 2), "ridge_count": len(ridges),
                     "haze_range": [hazes[0], hazes[-1]] if hazes else None}}
    c["verdict"] = "PASS" if all(c[k] for k in ("camera_alignment", "ridge_layers", "pure_sky_backdrop")) else "FAIL"
    out["composition"] = c

    # ---------------- painting
    st = L.get("style", {})
    cal = jload(calib, {}) if calib else {}
    g = jload(b / "visual_gate.json", {})
    dark = next((x for x in g.get("checks", []) if x["id"] == "dark_share"), None)
    revs = sorted(glob.glob(str(ROOT / "verification/reviews" / f"*{city.name}*.md")))
    score = None
    if revs:
        m = re.findall(r"mean of \d+ scores: ([0-9.]+)", Path(revs[-1]).read_text(encoding="utf-8"))
        if m:
            score = float(m[-1])
    p = {"colour_accuracy": bool(cal.get("lit_pass")) if cal else None,
         "brushwork_and_foliage_massing": (float(st.get("brush_facet", 0)) > 0 or float(st.get("canvas_tooth", 0)) > 0)
                                          and float(st.get("foliage_massing", 0)) > 0 and (dark is None or dark["status"] != "FAIL"),
         "blind_review_ge_3_5": (score is not None and score >= 3.5),
         "details": {"calib_worst_lit_255": cal.get("worst_lit_err_255"), "dark_share": dark and dark["status"],
                     "latest_review": Path(revs[-1]).name if revs else None, "review_mean": score}}
    p["verdict"] = "PASS" if all(p[k] for k in ("colour_accuracy", "brushwork_and_foliage_massing", "blind_review_ge_3_5")) else "FAIL"
    out["painting"] = p
    (b / "layer_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city"); ap.add_argument("--patch-log"); ap.add_argument("--calib")
    a = ap.parse_args()
    r = run(Path(a.city), a.patch_log, a.calib)
    for k in ("structure", "composition", "painting"):
        v = r[k]
        print(f"[layer_eval] {r['city']} {k:11}: {v['verdict']}  " + ", ".join(f"{x}={v[x]}" for x in v if x not in ("verdict", "details")))


if __name__ == "__main__":
    main()
