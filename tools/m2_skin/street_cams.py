"""Street-level bake cameras along the walk-test route (M2 close-up skin, painting-agnostic, $0).

  python tools/m2_skin/street_cams.py coldstart/<city> --from_wp I0 --to_wp I1 --out <json> [--stations 0.15,0.5,0.85]

At each station along the route polyline (waypoints I0..I1 of build/layout.json walk.waypoints): one camera looking
along the route (what a walker sees) and two turned +-60 deg toward the street walls (head-on facade texels for the
bake's single-best-view high frequencies). Eye 1.6 m above the walking surface, 4 deg up. Output feeds
city.gd --bundle=<dir> --bundle_cams=<json> (clay / depth / id frames for restyle_views.py + bake_skin.py).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("--from_wp", type=int, required=True)
    ap.add_argument("--to_wp", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stations", default="0.15,0.5,0.85")
    ap.add_argument("--side_deg", type=float, default=60.0)
    ap.add_argument("--eye_h", type=float, default=1.6)
    a = ap.parse_args()
    L = json.loads((Path(a.city) / "build/layout.json").read_text(encoding="utf-8"))
    wps = L["walk"]["waypoints"][a.from_wp:a.to_wp + 1]
    P = np.array([[w["x"], w["y"], w["z"]] for w in wps], float)
    cum = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P[:, [0, 2]], axis=0), axis=1))])
    at = lambda d: np.array([np.interp(d, cum, P[:, k]) for k in range(3)])
    cams = []
    for k, f in enumerate(float(x) for x in a.stations.split(",")):
        d = f * cum[-1]
        eye = at(d) + np.array([0, a.eye_h, 0])
        ahead = np.mean([at(d + 6 + o) for o in (-1.5, 0, 1.5)], axis=0) + np.array([0, a.eye_h, 0])
        h = (ahead - eye)[[0, 2]]
        h /= np.linalg.norm(h)
        street = wps[int(np.searchsorted(cum, d, side="right")) - 1]["street"]
        for tag, ang in (("fwd", 0.0), ("left", a.side_deg), ("right", -a.side_deg)):
            r = math.radians(ang)
            hx, hz = h[0] * math.cos(r) + h[1] * math.sin(r), -h[0] * math.sin(r) + h[1] * math.cos(r)
            tgt = eye + np.array([hx, math.tan(math.radians(4.0)), hz]) * 10.0
            cams.append({"name": f"street_{k}_{tag}", "eye": eye.round(3).tolist(), "tgt": tgt.round(3).tolist(),
                         "w": 1280, "h": 720, "street": street})
    Path(a.out).write_text(json.dumps({"cameras": cams}, indent=1), encoding="utf-8")
    print(f"{len(cams)} street cameras -> {a.out}")


if __name__ == "__main__":
    main()
