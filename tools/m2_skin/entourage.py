"""Painting-matched 2.5D entourage figures (scale figures) for an M1 / M2 bundle. Painting-agnostic.

  python tools/m2_skin/entourage.py sheet coldstart/<city> export/<city> [--max-usd 0.20]     (1 image call, costs money)
  python tools/m2_skin/entourage.py cut   coldstart/<city> export/<city>                       ($0, re-cut an existing sheet)
  python tools/m2_skin/entourage.py place coldstart/<city> export/<city> [--n 10] [--jobs <dir of video job json>]  ($0)
  python tools/m2_skin/entourage.py check coldstart/<city> export/<city>                       ($0, also run by glb_check)

sheet  one 2x3 sprite sheet of 6 standing / walking people (front, side, 3/4) painted in the painting's own medium,
       palette and period dress, on a flat plain background. Inputs: painting, palette swatch, two brushwork crops.
cut    background flood-filled from the sheet border (so light clothing inside a figure survives), 6 biggest blobs,
       tight trim with the feet on the bottom edge (UV y = 0), alpha eroded 1 px + 1 px feather, colours pulled toward
       the painting's own palette in LAB (deterministic palette lock), white fringe removed -> entourage/fig_<i>.png.
place  6-12 anchors on walkable surfaces only, chosen by what the cameras can actually SEE (depth pass occlusion):
       'near' figures 6-15 m in front of a walk / street camera (>= 70 % unoccluded, inside the central 80 % of the
       frame, at the paved edge so the walk line stays free), then 'painting' figures >= 50 % unoccluded in the painting
       camera AND in at least one walk camera; only if those run out, painting-only figures (flagged).
       Base rules: the walk colliders (*_col) of streets / stairs / bridges / terraces, the
       same meshes the capsule walk test uses. Stations along street centrelines (bridges, stairs, streets first,
       lanes last), lateral offset kept inside the paved width, height = vertical ray onto the collider top (exact),
       >= 3.5 m between groups (2-person pairs 0.8 m apart allowed), >= 3.0 m from every bundle camera and every video
       frame camera (--jobs), never inside a building footprint. Height 1.65-1.75 m. Up to 4 figures get a walking
       path (0.6-0.9 m/s) along their street, densely pre-snapped (every 0.2 m) so a renderer only interpolates.
       -> entourage/entourage.json.  Figures are never part of the .glb: no UV bake, no collider, no walk blocking.
check  every anchor and path sample within 0.05 m of a walkable collider top; no entourage node inside the .glb;
       visibility (depth pass): every figure >= 50 % unoccluded in at least one bundle camera, >= min(3, n) figures
       >= 50 % in the painting camera, >= 1 'near' figure (6-15 m, >= 50 %) in some walk / street camera.
cut    also re-conditions the sprites to the painting (style lock): colour patches (median + palette pull), value range
       compressed into the painting's p5..p95, darks lifted to >= L_p5 + 3 (no dark masses), chroma capped.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "verification" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_lock as SL  # noqa: E402

FIG_H = (1.65, 1.75)
MIN_GAP = 3.5          # m between figure groups
PAIR_GAP = 0.8         # m between the two people of a pair
CAM_CLEAR = 3.0        # m from any camera lens
SNAP_TOL = 0.05        # m, check tolerance
SPEED = (0.6, 0.9)     # m/s
KIND_RANK = {"bridge": 0, "stair": 1, "street": 2, "lane": 3}

SHEET_PROMPT = (
    "Paint a sprite sheet of SIX separate people for use as scale figures in a 3D model of the place in image 1. "
    "Layout: a strict grid of 2 rows x 3 columns, one full-body person per cell, each person standing on the bottom of "
    "their cell, feet fully visible, nobody touching or overlapping a neighbour, generous empty margin around each one. "
    "Poses: cell 1 standing front view, cell 2 walking side view facing left, cell 3 walking three-quarter view, cell 4 "
    "standing three-quarter back view, cell 5 walking side view facing right, cell 6 a person carrying something "
    "(a bundle, basket or tool appropriate to the place). "
    "Clothing, hats, hair and objects: the period and region of image 1 - copy any people already visible in image 1 "
    "first; otherwise infer from its architecture and landscape. No modern clothing unless image 1 shows it. "
    "Medium: exactly the medium of image 1 as seen in the close-ups images 3 and 4 - the same line weight, the same kind "
    "of strokes or flat colour areas, the same paper or ground; never anime, never cel-shaded cartoon, never photo-real, "
    "never glossy digital illustration. Use only colours from the palette swatch image 2, muted like image 1. "
    "Background: one flat plain uniform very light grey (#E8E8E8) everywhere, no ground line, no cast shadow, no "
    "scenery, no frame, no text, no labels.")


# ------------------------------------------------------------------ geometry (no deps beyond numpy)
def _walk_tris(bundle: Path, layout: dict):
    import glb_check as G
    js, binc = G.load_glb(bundle / "whitebox.glb")
    ok = {s["id"] for s in layout["streets"]} | {t["id"] for t in layout["terraces"]} | {"Ground"}
    tris = []
    for n in js["nodes"]:
        nm = n.get("name", "")
        if "mesh" not in n or not nm.endswith("_col") or nm[:-4] not in ok:
            continue
        t = np.array(n.get("translation", [0, 0, 0]), float)
        for pr in js["meshes"][n["mesh"]]["primitives"]:
            P = G.accessor(js, binc, pr["attributes"]["POSITION"]).astype(np.float64) + t
            idx = G.accessor(js, binc, pr["indices"]).ravel() if "indices" in pr else np.arange(len(P))
            tris.append(P[idx.reshape(-1, 3)])
    T = np.concatenate(tris)
    nrm = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(nrm, axis=1) + 1e-12
    up = np.abs(nrm[:, 1]) / ln > 0.3          # walkable tops (either winding)
    return T[up], js


class Surface:
    """vertical ray onto the walk-collider tops; returns the highest top at or below y_hint + reach"""
    def __init__(self, tris):
        self.T = tris
        self.lo = tris[:, :, [0, 2]].min(1)
        self.hi = tris[:, :, [0, 2]].max(1)

    def height(self, x, z, y_hint=None, reach=1.2):
        m = (self.lo[:, 0] <= x) & (self.hi[:, 0] >= x) & (self.lo[:, 1] <= z) & (self.hi[:, 1] >= z)
        if not m.any():
            return None
        T = self.T[m]
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        d = (b[:, 2] - c[:, 2]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 2] - c[:, 2])
        good = np.abs(d) > 1e-12
        d = np.where(good, d, 1.0)
        l1 = ((b[:, 2] - c[:, 2]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (z - c[:, 2])) / d
        l2 = ((c[:, 2] - a[:, 2]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (z - c[:, 2])) / d
        l3 = 1 - l1 - l2
        ins = good & (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        if not ins.any():
            return None
        y = (l1 * a[:, 1] + l2 * b[:, 1] + l3 * c[:, 1])[ins]
        if y_hint is not None:
            y = y[y <= y_hint + reach]
            if not len(y):
                return None
        return float(y.max())


def _poly_len(P):
    return np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])


def _at(P, Y, s, cum):
    s = float(np.clip(s, 0, cum[-1]))
    i = int(np.clip(np.searchsorted(cum, s) - 1, 0, len(P) - 2))
    f = (s - cum[i]) / max(cum[i + 1] - cum[i], 1e-9)
    p = P[i] + f * (P[i + 1] - P[i])
    y = Y[i] + f * (Y[i + 1] - Y[i])
    t = P[i + 1] - P[i]
    t = t / (np.linalg.norm(t) + 1e-9)
    return p, float(y), t


def _cams(bundle: Path, jobs: Path | None):
    pts = []
    cj = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))
    for c in cj["cameras"]:
        M = np.array(c["world_from_camera"], float)
        pts.append(M[:3, 3])
    for sub in ("skin/cameras_novel.json",):
        p = bundle / sub
        if p.exists():
            for c in json.loads(p.read_text(encoding="utf-8")).get("cameras", []):
                if "world_from_camera" in c:
                    pts.append(np.array(c["world_from_camera"], float)[:3, 3])
    frames = []      # (job name, frame index, cam pos)
    if jobs:
        glbs = {str((bundle / "whitebox.glb").resolve()).lower(), str((bundle / "skin" / "whitebox_skinned.glb").resolve()).lower()}
        for jp in sorted(Path(jobs).glob("*.json")):
            j = json.loads(jp.read_text(encoding="utf-8"))
            if str(Path(j.get("glb", "")).resolve()).lower() not in glbs:
                continue
            for i, f in enumerate(j["frames"]):
                frames.append((jp.stem, i, np.array(f["world_from_camera"], float)[:3, 3]))
    return np.array(pts), frames


def _in_building(layout, x, z):
    from matplotlib.path import Path as MPath
    if not hasattr(_in_building, "cache"):
        polys = []
        for b in layout["buildings"]:
            cx, cz = b["c"]
            w, d, yaw = float(b["w"]), float(b["d"]), math.radians(float(b.get("yaw", 0)))
            ca, sa = math.cos(yaw), math.sin(yaw)
            corners = [(cx + ca * u - sa * v, cz + sa * u + ca * v) for u, v in
                       ((-w / 2 - .3, -d / 2 - .3), (w / 2 + .3, -d / 2 - .3), (w / 2 + .3, d / 2 + .3), (-w / 2 - .3, d / 2 + .3))]
            polys.append(MPath(corners))
        _in_building.cache = polys
    return any(p.contains_point((x, z)) for p in _in_building.cache)


VIS_OK = 0.5          # unoccluded share that counts as "visible"
NEAR = (6.0, 15.0)    # m from a walk / street camera for the near-ground figures


def _depth16(path: Path, far_m: float) -> np.ndarray:
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.float64)
    return (a[..., 0] * 256 + a[..., 1]) / 65535.0 * far_m


def view_cams(bundle: Path) -> list:
    """every bundle camera with its depth pass: [{name, role, M (world_from_camera), inv, W, H, k, depth}]"""
    out = []
    for cj_path, root in ((bundle / "cameras.json", bundle), (bundle / "skin" / "street" / "cameras_extra.json", bundle / "skin" / "street")):
        if not cj_path.exists():
            continue
        cj = json.loads(cj_path.read_text(encoding="utf-8"))
        far = float(cj.get("depth", {}).get("far_m", 600.0))
        for c in cj["cameras"]:
            dp = root / c.get("depth", {}).get("png16", f"depth_{c['name']}_16.png")
            if not dp.exists():
                continue
            M = np.array(c["world_from_camera"], float)
            out.append({"name": c["name"], "role": c["role"], "M": M, "inv": np.linalg.inv(M), "W": int(c["width"]),
                        "H": int(c["height"]), "k": c["intrinsics"], "depth": _depth16(dp, far)})
    return out


def visibility(pos, height: float, cam: dict) -> dict:
    """unoccluded share of a camera-facing figure card (8 heights x 3 columns), its distance and on-screen height.
    A sample counts if it projects inside the frame and the depth pass there is not nearer than the sample."""
    p = np.asarray(pos, float)
    eye = cam["M"][:3, 3]
    right = cam["M"][:3, 0].copy()
    right[1] = 0.0
    right /= np.linalg.norm(right) + 1e-9
    k = cam["k"]
    hs = height * np.linspace(0.08, 0.95, 8)
    cols = height / 1.7 * np.array([-0.17, 0.0, 0.17])
    vis, n, us, vs = 0, 0, [], []
    for hh in hs:
        for cc in cols:
            q = p + np.array([0, hh, 0]) + right * cc
            c = cam["inv"] @ np.append(q, 1.0)
            n += 1
            z = -c[2]
            if z <= 0.3:
                continue
            u = k["cx"] + k["fx"] * c[0] / z
            v = k["cy"] - k["fy"] * c[1] / z
            if not (0 <= u < cam["W"] and 0 <= v < cam["H"]):
                continue
            us.append(u)
            vs.append(v)
            d = cam["depth"][int(v), int(u)]
            if d >= z - (0.15 + 0.01 * z):
                vis += 1
    dist = float(np.linalg.norm(p + [0, 0.9, 0] - eye))
    return {"vis": vis / n, "dist": dist, "px_h": float(max(vs) - min(vs)) if vs else 0.0,
            "u_frac": float(np.mean(us) / cam["W"]) if us else -1.0}


def _vis_all(pos, h, cams):
    return {c["name"]: visibility(pos, h, c) for c in cams}


def _is_walkcam(c):
    return c["role"] in ("walk", "lookback")


def place(city: Path, bundle: Path, n_target: int = 10, jobs: Path | None = None, seed: int = 7) -> dict:
    layout = json.loads((city / "build" / "layout.json").read_text(encoding="utf-8"))
    if hasattr(_in_building, "cache"):
        del _in_building.cache
    tris, _ = _walk_tris(bundle, layout)
    surf = Surface(tris)
    cams, frames = _cams(bundle, jobs)
    figs = sorted((bundle / "entourage").glob("fig_*.png"))
    if not figs:
        raise SystemExit("no entourage/fig_*.png - run 'sheet' (or 'cut') first")
    rng = np.random.default_rng(seed)
    streets = sorted(layout["streets"], key=lambda s: (KIND_RANK.get(s["kind"], 4), -_poly_len(np.array(s["pts"]))[-1]))
    vcams = view_cams(bundle)
    pcam = next((c for c in vcams if c["role"] == "painting"), None)
    wcams = [c for c in vcams if _is_walkcam(c)]
    fpos = np.array([f[2] for f in frames]) if frames else np.zeros((0, 3))

    def clear_of_cams(x, y, z):
        q = np.array([x, y + 0.9, z])
        if len(cams) and np.min(np.linalg.norm(cams - q, axis=1)) < CAM_CLEAR:
            return False
        if len(fpos) and np.min(np.linalg.norm(fpos - q, axis=1)) < CAM_CLEAR:
            return False
        return True

    # candidate stations: every 2 m along every street, both paved edges (the walk line in the middle stays free)
    cand = []
    for s in streets:
        P, Y = np.array(s["pts"], float), np.array(s["y"], float)
        cum = _poly_len(P)
        if cum[-1] < 3:
            continue
        lat_max = max(0.0, float(s["width"]) / 2 - 0.45)
        for st in np.arange(1.5, cum[-1] - 1.0, 2.0):
            p, y, t = _at(P, Y, st, cum)
            nrm = np.array([-t[1], t[0]])
            for side in (-1.0, 1.0):
                q = p + nrm * side * 0.6 * lat_max
                x, z = float(q[0]), float(q[1])
                h = surf.height(x, z, y)
                if h is None or abs(h - y) > 0.6 or _in_building(layout, x, z) or not clear_of_cams(x, h, z):
                    continue
                cand.append({"s": s, "st": float(st), "pos": (x, h, z), "t": t, "nrm": nrm, "side": side, "lat": side * 0.6 * lat_max,
                             "vis": _vis_all((x, h, z), 1.7, vcams)})
    rng.shuffle(cand)
    placed, groups = [], []

    def free(x, z):
        return all(math.hypot(x - gx, z - gz) >= MIN_GAP for gx, gz in groups)

    def add(c, role, partner=False):
        x, h, z = c["pos"]
        groups.append((x, z))
        members = [c["pos"]]
        if partner and len(placed) + 2 <= n_target:      # 2-person pair: partner 0.8 m toward the centreline
            x2, z2 = x - c["nrm"][0] * PAIR_GAP * c["side"], z - c["nrm"][1] * PAIR_GAP * c["side"]
            h2 = surf.height(float(x2), float(z2), h)
            if h2 is not None and abs(h2 - h) < 0.3 and not _in_building(layout, x2, z2) and clear_of_cams(x2, h2, z2):
                v2 = _vis_all((x2, h2, z2), 1.7, vcams)
                if role != "painting" or (pcam and v2[pcam["name"]]["vis"] >= VIS_OK):
                    members.append((float(x2), h2, float(z2)))
        for (mx, my, mz) in members:
            vv = _vis_all((mx, my, mz), 1.7, vcams)
            placed.append({"id": f"fig_{len(placed):02d}", "street": c["s"]["id"], "kind": c["s"]["kind"], "s": round(c["st"], 2),
                           "lat": round(float(c["lat"]), 3), "role": role,
                           "pos": [round(mx, 3), round(my, 4), round(mz, 3)],
                           "height_m": round(float(rng.uniform(*FIG_H)), 3),
                           "sprite": figs[len(placed) % len(figs)].name,
                           "facing": [round(float(c["t"][0]), 3), round(float(c["t"][1]), 3)],
                           "vis": {k: round(v["vis"], 2) for k, v in vv.items() if v["vis"] > 0}})

    # 1) near-ground figures: one per walk / street camera, 6-15 m ahead, clearly visible, not dead centre
    n_near = max(1, n_target // 2)
    for wc in sorted(wcams, key=lambda c: c["name"]):
        if sum(1 for f in placed if f["role"] == "near") >= n_near:
            break
        best = None
        for c in cand:
            v = c["vis"][wc["name"]]
            if not (NEAR[0] <= v["dist"] <= NEAR[1] and v["vis"] >= 0.7 and 0.1 <= v["u_frac"] <= 0.9
                    and abs(v["u_frac"] - 0.5) >= 0.06 and free(c["pos"][0], c["pos"][2])):
                continue
            score = v["vis"] - abs(v["dist"] - 9.0) / 20.0
            if best is None or score > best[0]:
                best = (score, c)
        if best:
            add(best[1], "near")
    # 2) painting-camera figures that a walker would also see; bridges / stairs first, larger on screen first
    if pcam:
        pc = [c for c in cand if c["vis"][pcam["name"]]["vis"] >= VIS_OK]
        both = [c for c in pc if any(c["vis"][w["name"]]["vis"] >= VIS_OK for w in wcams)]
        rest = [c for c in pc if c not in both]
        for pool, role in ((both, "painting"), (rest, "painting_only")):
            pool.sort(key=lambda c: (KIND_RANK.get(c["s"]["kind"], 4), -c["vis"][pcam["name"]]["px_h"]))
            for c in pool:
                if len(placed) >= n_target:
                    break
                if free(c["pos"][0], c["pos"][2]):
                    add(c, role, partner=rng.random() < 0.35)
    # walking paths: up to 4 solo figures, on stations whose whole +-span is snappable and clear of cameras
    movers = 0
    for f in placed:
        if movers >= 4:
            break
        s = next(x for x in layout["streets"] if x["id"] == f["street"])
        P, Y = np.array(s["pts"], float), np.array(s["y"], float)
        cum = _poly_len(P)
        span = min(6.0, cum[-1] / 2 - 0.5)
        if span < 2.5:
            continue
        lat = f.get("lat", 0.0)
        span = min(span, 4.0)
        s0, s1 = max(0.5, f["s"] - span), min(cum[-1] - 0.5, f["s"] + span)
        path, ok = [], True
        for st in np.arange(s0, s1 + 1e-6, 0.2):
            p, y, t = _at(P, Y, st, cum)
            q = p + np.array([-t[1], t[0]]) * lat
            h = surf.height(float(q[0]), float(q[1]), y)
            if h is None or abs(h - y) > 0.6 or _in_building(layout, q[0], q[1]):
                ok = False
                break
            path.append([round(float(q[0]), 3), round(h, 4), round(float(q[1]), 3)])
        if not ok or len(path) < 10:
            continue
        others = [g for g in placed if g is not f]
        P3 = np.array(path)
        if any(np.min(np.hypot(P3[:, 0] - g["pos"][0], P3[:, 2] - g["pos"][2])) < 1.2 for g in others):
            continue
        f["path"] = path
        f["speed_mps"] = round(float(rng.uniform(*SPEED)), 2)
        f["phase_m"] = round(float(rng.uniform(0, len(path) * 0.2)), 2)
        # the walker must stay >= CAM_CLEAR from every video frame camera at the time of that frame (30 fps)
        bad = False
        for job, i, cpos in frames:
            q = walker_pos(f, i / 30.0)
            if np.linalg.norm(np.array(q) + [0, 0.9, 0] - cpos) < CAM_CLEAR:
                bad = True
                break
        if bad:
            for k in ("path", "speed_mps", "phase_m"):
                f.pop(k)
            continue
        movers += 1
        side = [x for x in figs if x.name in ("fig_1.png", "fig_4.png")]    # prompt cells 2 / 5: side views (left / right)
        if len(side) == 2:
            f["sprite"] = side[movers % 2].name
            f["sprite_faces"] = "left" if f["sprite"] == "fig_1.png" else "right"
    out = {"schema": "entourage/2", "city": city.name, "fps": 30, "figures": placed,
           "rules": {"min_gap_m": MIN_GAP, "pair_gap_m": PAIR_GAP, "cam_clear_m": CAM_CLEAR, "height_m": FIG_H,
                     "speed_mps": SPEED, "walk_bob_m": 0.03, "surface": "walk colliders (*_col) of streets / terraces",
                     "visible_share_min": VIS_OK, "near_m": NEAR},
           "video_jobs_checked": sorted({f[0] for f in frames})}
    (bundle / "entourage" / "entourage.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def walker_pos(f: dict, t: float) -> list:
    """ping-pong along the pre-snapped path at speed_mps, + 3 cm step bob (2 steps / s); same formula in render_blender"""
    P = f["path"]
    L = (len(P) - 1) * 0.2
    d = (f.get("phase_m", 0.0) + f["speed_mps"] * t) % (2 * L)
    d = d if d <= L else 2 * L - d
    i = min(int(d / 0.2), len(P) - 2)
    u = d / 0.2 - i
    q = [P[i][k] + u * (P[i + 1][k] - P[i][k]) for k in range(3)]
    q[1] += 0.03 * abs(math.sin(math.pi * 2.0 * t))
    return q


def check(city: Path, bundle: Path) -> dict:
    layout = json.loads((city / "build" / "layout.json").read_text(encoding="utf-8"))
    ej = bundle / "entourage" / "entourage.json"
    if not ej.exists():
        return {"present": False, "fail": []}
    E = json.loads(ej.read_text(encoding="utf-8"))
    tris, js = _walk_tris(bundle, layout)
    surf = Surface(tris)
    fail, worst = [], 0.0
    for f in E["figures"]:
        pts = [f["pos"]] + f.get("path", [])
        for p in pts:
            h = surf.height(p[0], p[2], p[1])
            err = 9.9 if h is None else abs(h - p[1])
            worst = max(worst, err)
            if err > SNAP_TOL:
                fail.append(f"{f['id']} {'anchor' if p is f['pos'] else 'path'} {err:.3f} m off the walk surface at {p}")
                break
    in_glb = [n.get("name") for n in js["nodes"] if "fig_" in n.get("name", "").lower() or "entourage" in n.get("name", "").lower()]
    skin = bundle / "skin" / "whitebox_skinned.glb"
    if skin.exists():
        import glb_check as G
        js2, _ = G.load_glb(skin)
        in_glb += [n.get("name") for n in js2["nodes"] if "fig_" in n.get("name", "").lower() or "entourage" in n.get("name", "").lower()]
    if in_glb:
        fail.append(f"entourage nodes inside the .glb (would be baked / collide): {in_glb[:5]}")
    vis = visibility_report(bundle, E["figures"])
    fail += vis.pop("fail")
    return {"present": True, "figures": len(E["figures"]), "walkers": sum(1 for f in E["figures"] if "path" in f),
            "worst_snap_m": round(worst, 4), "visibility": vis, "fail": fail}


def visibility_report(bundle: Path, figures: list, cams: list | None = None) -> dict:
    cams = cams if cams is not None else view_cams(bundle)
    pcam = next((c for c in cams if c["role"] == "painting"), None)
    rows, fail = {}, []
    n_paint = n_near = 0
    for f in figures:
        vv = _vis_all(f["pos"], float(f["height_m"]), cams)
        best = max(vv.items(), key=lambda kv: kv[1]["vis"]) if vv else (None, {"vis": 0.0})
        pv = vv[pcam["name"]]["vis"] if pcam else 0.0
        near = [k for k, v in vv.items() if v["vis"] >= VIS_OK and NEAR[0] <= v["dist"] <= NEAR[1]
                and any(c["name"] == k and _is_walkcam(c) for c in cams)]
        n_paint += pv >= VIS_OK
        n_near += bool(near)
        rows[f["id"]] = {"painting": round(pv, 2), "best_cam": best[0], "best": round(best[1]["vis"], 2), "near_in": near}
        if best[1]["vis"] < VIS_OK:
            fail.append(f"{f['id']} hidden: best unoccluded share {best[1]['vis']:.2f} < {VIS_OK} in every camera")
    need_p = min(3, len(figures))
    if pcam and n_paint < need_p:
        fail.append(f"only {n_paint} figures >= {VIS_OK:.0%} visible in the painting camera (need {need_p})")
    if any(_is_walkcam(c) for c in cams) and figures and n_near < 1:
        fail.append("no near-ground figure (6-15 m, >= 50 % visible) in any walk / street camera")
    return {"per_figure": rows, "painting_visible": n_paint, "near_figures": n_near,
            "mean_best_visible": round(float(np.mean([r["best"] for r in rows.values()])) if rows else 0.0, 3), "fail": fail}


# ------------------------------------------------------------------ sprite sheet
def palette_lab(painting: Path, k: int = 12) -> np.ndarray:
    im = SL._inner(Image.open(painting).convert("RGB"), 0.08)
    im.thumbnail((360, 360))
    q = im.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    pal = np.array(q.getpalette()[:3 * k], np.uint8).reshape(-1, 3)
    return SL.srgb_to_lab(pal[None])[0]


def recondition(sub: np.ndarray, mask: np.ndarray, prof: dict) -> np.ndarray:
    """style lock for a sprite (LAB in, LAB out), painting-agnostic: fine illustration shading -> colour patches
    (median over ~1/60 of the figure height), value range compressed into the painting's p5..p95 (never more contrast
    than the painting), darks lifted to >= L_p5 + 3 so no dark mass appears, chroma toward the painting's range"""
    from scipy import ndimage as _ndi
    k = max(3, int(round(sub.shape[0] / 60)) | 1)
    out = sub.copy()
    for ch in range(3):
        med = _ndi.median_filter(sub[..., ch], size=k)
        out[..., ch] = np.where(mask, med, sub[..., ch])
    if prof.get("has_ink_outlines"):     # outlined source: keep thin key lines (faces, hems), only the fills become patches
        line = mask & (sub[..., 0] < out[..., 0] - 10.0)
        line &= ~_ndi.binary_opening(line, iterations=2)          # thin strokes only, not dark fabric areas
        fill_L = out[..., 0].copy()
        out[line] = sub[line]
        out[line, 0] = sub[line, 0] + 0.45 * (fill_L[line] - sub[line, 0])   # lighter line weight: 45 % toward the fill
    L = out[..., 0]
    if mask.any():
        f5, f50, f95 = np.percentile(L[mask], [5, 50, 95])
        span_p = prof["L_p95"] - prof["L_p5"]
        scale = min(1.0, 0.85 * span_p / max(f95 - f5, 1e-6))
        L2 = prof["L_p50"] - 0.15 * span_p + (L - f50) * scale     # figures sit a little under the painting median
        floor = prof["L_p5"] + 3.0
        out[..., 0] = np.where(mask, np.clip(L2, floor, 100), L)
    return out


def cut(city: Path, bundle: Path, sheet_path: Path | None = None) -> list:
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    od = bundle / "entourage"
    sheet = Image.open(sheet_path or (od / "sheet_raw.png")).convert("RGB")
    A = np.asarray(sheet).astype(np.float64)
    H, W = A.shape[:2]
    lab = SL.srgb_to_lab(A.astype(np.uint8))
    border = np.concatenate([lab[:6].reshape(-1, 3), lab[-6:].reshape(-1, 3), lab[:, :6].reshape(-1, 3), lab[:, -6:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(lab - bg, axis=-1)
    near_bg = dist < 9.0
    lbl, _ = ndi.label(near_bg)
    edge_lbls = set(np.unique(np.concatenate([lbl[0], lbl[-1], lbl[:, 0], lbl[:, -1]]))) - {0}
    bgmask = np.isin(lbl, list(edge_lbls))
    # enclosed background pockets (between arm and body) that are big and flat also go
    pockets, npk = ndi.label(near_bg & ~bgmask)
    if npk:
        sizes = ndi.sum(np.ones_like(dist), pockets, index=np.arange(1, npk + 1))
        for i, sz in enumerate(sizes, 1):
            if sz > 0.0001 * H * W and np.mean(dist[pockets == i]) < 3.5:   # flat bg-coloured gap (between rope and arm)
                bgmask |= pockets == i
    fg = ndi.binary_opening(~bgmask, iterations=1)
    holes, nh = ndi.label(ndi.binary_fill_holes(fg) & ~fg)     # only tiny specks get filled back (light cloth texture)
    if nh:
        hs = ndi.sum(np.ones_like(dist), holes, index=np.arange(1, nh + 1))
        fg |= np.isin(holes, [i + 1 for i, sz in enumerate(hs) if sz < 0.0001 * H * W])
    comp, nc = ndi.label(ndi.binary_closing(fg, iterations=3))
    sizes = ndi.sum(fg, comp, index=np.arange(1, nc + 1))
    keep = [i + 1 for i in np.argsort(sizes)[::-1][:6] if sizes[i] > 0.004 * H * W]
    pal = palette_lab(painting)
    prof = SL.profile(painting)
    outs = []
    boxes = []
    for i in keep:
        ys, xs = np.where(comp == i)
        boxes.append((xs.min(), ys.min(), xs.max(), ys.max(), i))
    boxes.sort(key=lambda b: (round(b[1] / (H / 2)), b[0]))          # reading order: row, then column
    for f in od.glob("fig_*.png"):
        f.unlink()
    for n, (x0, y0, x1, y1, i) in enumerate(boxes):
        m = (comp[y0:y1 + 1, x0:x1 + 1] == i) & fg[y0:y1 + 1, x0:x1 + 1]
        m = ndi.binary_erosion(m, iterations=1)                            # defringe 1 px
        alpha = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.7))
        a = np.asarray(alpha).astype(np.float64) / 255.0
        a = np.clip((a - 0.25) / 0.6, 0, 1)                               # crisp, but no stair-step
        sub = recondition(lab[y0:y1 + 1, x0:x1 + 1].copy(), m, prof)
        # palette lock: pull every pixel 45 % toward its nearest painting colour, chroma capped at the painting's p95
        d = np.linalg.norm(sub[..., None, :] - pal[None, None], axis=-1)
        near = pal[np.argmin(d, axis=-1)]
        sub = sub + 0.45 * (near - sub)
        C = np.hypot(sub[..., 1], sub[..., 2]) + 1e-6
        cap = prof["C_p90"] * 1.15
        k = np.where(C > cap, cap / C, 1.0)
        sub[..., 1] *= k
        sub[..., 2] *= k
        # edge pixels: no light halo - darken the rim toward the figure's own interior tone
        rim = (a > 0) & (a < 0.99)
        if rim.any() and (a >= 0.99).any():
            sub[rim, 0] = np.minimum(sub[rim, 0], np.percentile(sub[a >= 0.99, 0], 60))
        rgb = SL.lab_to_srgb(sub)
        rgba = np.dstack([rgb, (a * 255).astype(np.uint8)])
        # feet on the bottom edge: trim empty rows below the lowest opaque pixel (already tight from the bbox)
        rows = np.where(a.max(1) > 0.5)[0]
        cols = np.where(a.max(0) > 0.5)[0]
        rgba = rgba[rows.min():rows.max() + 1, cols.min():cols.max() + 1]
        p = od / f"fig_{n}.png"
        Image.fromarray(rgba, "RGBA").save(p)
        outs.append(p)
    meta = {"figures": [p.name for p in outs], "bg_lab": [round(float(v), 2) for v in bg],
            "sizes_px": [list(Image.open(p).size) for p in outs]}
    (od / "cut.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return outs


def sheet(city: Path, bundle: Path, max_usd: float = 0.20) -> dict:
    import concept_image as CI
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from restyle_views import palette_swatch
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    od = bundle / "entourage"
    od.mkdir(exist_ok=True)
    sw = palette_swatch(painting, od / "palette_swatch.png")
    bw = []
    for i, im in enumerate(SL.brushwork_crops(painting), 1):
        im.save(od / f"brushwork_{i}.png")
        bw.append(od / f"brushwork_{i}.png")
    prof = SL.profile(painting)
    key = CI.api_key()
    if not key:
        raise SystemExit("no OpenRouter key")
    model = CI.pick_model(CI.image_models())
    prompt = SHEET_PROMPT + " " + SL.style_prompt(prof)
    content = [{"type": "text", "text": prompt},
               {"type": "text", "text": "Image 1 (the painting of the place):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(painting), 1280)}},
               {"type": "text", "text": "Image 2 (palette swatch of image 1):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(sw), 800)}}]
    for i, p in enumerate(bw[:2], 3):
        content += [{"type": "text", "text": f"Image {i} (close-up of image 1's brushwork):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(p), 1024)}}]
    body = {"model": model, "messages": [{"role": "user", "content": content}], "modalities": ["image", "text"],
            "image_config": {"aspect_ratio": "3:2"}}
    logp = od / "sheet_log.json"
    log = json.loads(logp.read_text(encoding="utf-8")) if logp.exists() else {"calls": [], "usd": 0.0}
    if log["usd"] + 0.12 > max_usd + 1e-9:
        raise SystemExit(f"budget gate: ledger ${log['usd']:.3f} + one call could pass ${max_usd}")
    t0 = time.time()
    resp = CI.http("POST", "/chat/completions", body, key=key, timeout=600)
    usd = float((resp.get("usage") or {}).get("cost") or 0.0)
    msg = resp["choices"][0]["message"]
    urls = [x["image_url"]["url"] for x in msg.get("images", []) if x.get("image_url")]
    rec = {"model": model, "usd": round(usd, 4), "sec": round(time.time() - t0, 1)}
    if urls:
        u = urls[0]
        raw = base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else urllib.request.urlopen(u).read()
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        tag = f"sheet_raw_{len(log['calls'])}.png"
        im.save(od / tag)
        im.save(od / "sheet_raw.png")
        rec.update(file=tag, size=list(im.size))
    else:
        rec["error"] = (msg.get("content") or "")[:200]
    log["calls"].append(rec)
    log["usd"] = round(log["usd"] + usd, 4)
    logp.write_text(json.dumps(log, indent=1), encoding="utf-8")
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["sheet", "cut", "place", "check"])
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--max-usd", type=float, default=0.20)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--jobs", default=None)
    ap.add_argument("--sheet", default=None)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    city, bundle = Path(a.city), Path(a.bundle)
    (bundle / "entourage").mkdir(exist_ok=True)
    if a.cmd == "sheet":
        rec = sheet(city, bundle, a.max_usd)
        print(json.dumps(rec))
        if "file" in rec:
            print("cut:", [p.name for p in cut(city, bundle)])
    elif a.cmd == "cut":
        print("cut:", [p.name for p in cut(city, bundle, Path(a.sheet) if a.sheet else None)])
    elif a.cmd == "place":
        E = place(city, bundle, a.n, Path(a.jobs) if a.jobs else None)
        print(f"placed {len(E['figures'])} figures ({sum(1 for f in E['figures'] if 'path' in f)} walking) on "
              f"{sorted({f['street'] for f in E['figures']})}; video jobs checked: {E['video_jobs_checked']}")
        print(json.dumps(check(city, bundle)))
    else:
        r = check(city, bundle)
        print(json.dumps(r, indent=1))
        sys.exit(1 if r["fail"] else 0)


if __name__ == "__main__":
    main()
