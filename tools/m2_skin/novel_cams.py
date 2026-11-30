"""Synthesize held-out cameras (never used for baking) from an M1 cameras.json, painting-agnostic ($0).

  python tools/m2_skin/novel_cams.py export/<city>

novel_orbit60: the first overview camera orbited 60 deg about the point where its view axis meets the ground.
novel_walk:    a walk camera (the second one if present) moved up to 4 m forward along the street (keeping >= 3 m
               clear in front, read from its depth map) and turned 25 deg toward the more open side of its frame.
Writes export/<city>/skin/cameras_novel.json (same schema as cameras.json).
"""
import json
import sys
from pathlib import Path

import numpy as np


def roty(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def main():
    b = Path(sys.argv[1])
    cj = json.loads((b / "cameras.json").read_text(encoding="utf-8"))
    out = []
    ov = [c for c in cj["cameras"] if c["role"] == "overview"]
    if ov:
        e = ov[0]
        M = np.array(e["world_from_camera"]); R = M[:3, :3]; t = M[:3, 3]
        fwd = -R[:, 2]
        ground_y = float(t[1] - 40.0 if abs(fwd[1]) < 1e-3 else 0.0)
        s_ = (ground_y - t[1]) / fwd[1] if abs(fwd[1]) > 1e-3 else 80.0
        centre = t + fwd * s_
        Ry = roty(np.radians(60))
        M2 = np.eye(4); M2[:3, :3] = Ry @ R; M2[:3, 3] = centre + Ry @ (t - centre)
        out.append({**e, "name": "novel_orbit60", "world_from_camera": M2.tolist()})
    wk = [c for c in cj["cameras"] if c["role"] == "walk"]
    if wk:
        w = wk[1] if len(wk) > 1 else wk[0]
        M = np.array(w["world_from_camera"]); R = M[:3, :3]; t = M[:3, 3]
        side = 1.0
        step = 4.0
        dp = b / f"depth_{w['name']}_16.png"
        if dp.exists():     # step toward the more open half of the frame (never into a wall beside the street)
            from PIL import Image
            d16 = np.asarray(Image.open(dp).convert("RGB"), dtype=np.float64)
            D = (d16[..., 0] * 256 + d16[..., 1]) / 65535.0 * float(cj["depth"]["far_m"])
            h, wd = D.shape
            band = D[int(h * 0.35):int(h * 0.75)]
            side = 1.0 if np.median(band[:, int(wd * 0.6):]) >= np.median(band[:, :int(wd * 0.4)]) else -1.0
            ahead = float(np.median(D[int(h * 0.45):int(h * 0.6), int(wd * 0.45):int(wd * 0.55)]))
            step = float(np.clip(ahead - 3.0, 0.0, 4.0))          # stay on the street: keep >= 3 m in front
        fwd_h = -R[:, 2].copy(); fwd_h[1] = 0.0
        fwd_h /= np.linalg.norm(fwd_h) + 1e-9
        M2 = np.eye(4); M2[:3, :3] = roty(np.radians(-25 * side)) @ R; M2[:3, 3] = t + fwd_h * step
        out.append({**w, "name": "novel_walk", "world_from_camera": M2.tolist()})
    (b / "skin").mkdir(exist_ok=True)
    (b / "skin" / "cameras_novel.json").write_text(json.dumps({**cj, "cameras": out}, indent=1), encoding="utf-8")
    print("novel cameras:", [c["name"] for c in out])


if __name__ == "__main__":
    main()
