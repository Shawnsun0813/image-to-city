"""Painting-fidelity audit (原画吻合度审计) for coldstart cities.

Question it answers: "Is each big thing in the painting the right size, in the right place, in the painting view?"
(The architect audit answers a different question: "Is this a good town by textbook rules?")

Read-only on the city. Inputs:
  coldstart/<city>/spec.json          -> painting size + diagram (fabric_zones, landmark_markers) = what the painting shows
  coldstart/<city>/build/layout.json  -> compiled 3D objects + fitted painting camera        = what the model shows
  coldstart/<city>/build/shots/painting.png (optional, only for the visual overlay)
Outputs (never inside coldstart/):
  verification/fidelity/<city>/fidelity.json, fidelity.png

Method: rasterise a class map (sky / ground / ridge / water / bridge / building / landmark / foliage) of the
painting view by projecting layout objects with the fitted camera (same pinhole model as compile_city.project),
painter's order far -> near. Then compare against the architect's diagram drawn on the painting.

Usage: python verification/tools/fidelity_audit.py coldstart/<city> [--out verification/fidelity]
"""
import json, math, sys, argparse
from pathlib import Path
import numpy as np
import cv2

CLASSES = ["sky", "ground", "ridge", "water", "bridge", "building", "landmark", "foliage"]
CID = {c: i for i, c in enumerate(CLASSES)}
COLORS = {  # BGR for the class map
    "sky": (235, 228, 222), "ground": (150, 200, 215), "ridge": (190, 160, 140), "water": (200, 150, 90),
    "bridge": (40, 120, 230), "building": (70, 90, 200), "landmark": (40, 20, 150), "foliage": (80, 150, 70),
}
# diagram zone kind -> render classes that count as a match
ZONE_EXPECT = {
    "buildings": {"building", "landmark"}, "building": {"building", "landmark"},
    "foliage": {"foliage"}, "trees": {"foliage"},
    "water": {"water", "bridge"},  # a bridge over the river still reads as river zone
    "bridge": {"bridge"}, "landmark": {"landmark"}, "subject": {"bridge", "landmark", "building", "foliage"},
    "void": {"ground", "water", "sky", "ridge"},  # unbuilt: anything but buildings/trees
}
SUBJECT_KINDS = {"bridge", "subject", "landmark"}

# thresholds (gate)
ZONE_MIN_MATCH = 0.55
LM_MAX_ERR = 0.04        # landmark top/base vertical error, fraction of image height
LM_HEIGHT_RANGE = (0.8, 1.25)


class Cam:
    def __init__(self, cam, size):
        self.e = np.array(cam["eye"], float)
        yaw, pitch = cam["yaw"], cam["pitch"]
        self.fwd = np.array([math.cos(pitch) * math.sin(yaw), math.sin(pitch), -math.cos(pitch) * math.cos(yaw)])
        r = np.cross(self.fwd, [0, 1, 0]); self.right = r / np.linalg.norm(r)
        self.up = np.cross(self.right, self.fwd)
        self.W, self.H = size
        self.f = (self.H / 2.0) / math.tan(math.radians(cam["fov"]) / 2.0)
        self.cy = cam.get("cy_offset", 0.0)

    def proj(self, X):
        X = np.atleast_2d(np.asarray(X, float))
        rel = X - self.e
        zc = rel @ self.fwd
        z = np.maximum(zc, 0.1)
        u = self.W / 2.0 + self.f * (rel @ self.right) / z
        v = self.H * (0.5 + self.cy) - self.f * (rel @ self.up) / z
        return np.stack([u, v], -1), zc


NEAR = 0.5


def clip_near(cam, P):
    """Sutherland-Hodgman clip of a 3D polygon against the camera near plane (zc >= NEAR)."""
    P = np.asarray(P, float)
    if len(P) < 3:
        return P[:0]
    zc = (P - cam.e) @ cam.fwd
    out = []
    n = len(P)
    for i in range(n):
        a, b = P[i], P[(i + 1) % n]
        za, zb = zc[i], zc[(i + 1) % n]
        if za >= NEAR:
            out.append(a)
        if (za >= NEAR) != (zb >= NEAR):
            t = (NEAR - za) / (zb - za)
            out.append(a + t * (b - a))
    return np.array(out)


def proj_poly(cam, P):
    """Clip then project a planar 3D polygon; returns Nx2 px or None."""
    C = clip_near(cam, P)
    if len(C) < 3:
        return None, None
    uv, zc = cam.proj(C)
    return uv, float(np.mean(zc))


BOX_FACES = [(0, 2, 4, 6), (1, 3, 5, 7), (0, 2, 3, 1), (2, 4, 5, 3), (4, 6, 7, 5), (6, 0, 1, 7)]


def proj_solid(cam, P):
    """Project a convex solid given its points (8 box corners [+ ridge pts]); clips faces if it crosses the near plane."""
    uv, zc = cam.proj(P)
    if (zc >= NEAR).all():
        return cv2.convexHull(uv.astype(np.float32)).reshape(-1, 2), float(np.mean(zc))
    if (zc < NEAR).all():
        return None, None
    pts = []
    for f in BOX_FACES:
        q, _ = proj_poly(cam, P[list(f)])
        if q is not None:
            pts.append(q)
    if not pts:
        return None, None
    allp = np.vstack(pts).astype(np.float32)
    return cv2.convexHull(allp).reshape(-1, 2), float(np.mean(zc[zc >= NEAR])) if (zc >= NEAR).any() else NEAR


def box_points(c, yaw, w, d, y0, y1, ridge_rise=0.0, ridge_along_w=True):
    """8 corners of a yawed box (+ 2 ridge points). c = [x, z]."""
    cx, cz = c
    ca, sa = math.cos(yaw), math.sin(yaw)
    pts = []
    for lx, lz in [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]:
        x = cx + lx * ca - lz * sa
        z = cz + lx * sa + lz * ca
        pts += [[x, y0, z], [x, y1, z]]
    if ridge_rise > 0:
        for t in (-0.5, 0.5):
            lx, lz = (t * w, 0.0) if ridge_along_w else (0.0, t * d)
            pts.append([cx + lx * ca - lz * sa, y1 + ridge_rise, cz + lx * sa + lz * ca])
    return np.array(pts)


def roof_rise(o):
    if o.get("roof") in ("flat", None):
        return 0.0
    span = o["d"] if o.get("ridge_along_w", True) else o["w"]
    return 0.5 * span * math.tan(math.radians(o.get("pitch", 30.0)))


class Raster:
    def __init__(self, cam):
        self.cam = cam
        self.map = np.full((cam.H, cam.W), CID["sky"], np.uint8)
        self.items = []  # (depth, class, kind, payload, owner)

    def add_poly3d(self, cls, P, owner=None, depth=None):
        uv, zc = self.cam.proj(P)
        if (zc < 0.5).all():
            return
        uv = uv[zc >= 0.5]
        if len(uv) < 3:
            return
        self.items.append((float(np.mean(zc)) if depth is None else depth, cls, "poly", uv, owner))

    def add_hull3d(self, cls, P, owner=None):
        uv, zc = self.cam.proj(P)
        if (zc < 0.5).any():
            return
        hull = cv2.convexHull(uv.astype(np.float32))
        self.items.append((float(np.mean(zc)), cls, "poly", hull.reshape(-1, 2), owner))

    def add_ellipse3d(self, cls, center, rx, ry, owner=None):
        uv, zc = self.cam.proj(center)
        if zc[0] < 0.5:
            return
        k = self.cam.f / zc[0]
        self.items.append((float(zc[0]), cls, "ellipse", (uv[0], rx * k, ry * k), owner))

    def draw(self, layers):
        """layers: list of lists; each layer drawn in order, items inside sorted far -> near."""
        owner_map = np.full(self.map.shape, -1, np.int32)
        owners = []
        for layer in layers:
            for depth, cls, kind, pay, owner in sorted(layer, key=lambda t: -t[0]):
                oid = -1
                if owner is not None:
                    if owner not in owners:
                        owners.append(owner)
                    oid = owners.index(owner)
                if kind == "poly":
                    pts = np.round(pay).astype(np.int32)
                    cv2.fillPoly(self.map, [pts], CID[cls])
                    if oid >= 0:
                        cv2.fillPoly(owner_map, [pts], oid)
                    elif cls not in ("building", "landmark", "foliage", "bridge"):
                        cv2.fillPoly(owner_map, [pts], -1)
                else:
                    (u, v), rx, ry = pay
                    c = (int(round(u)), int(round(v))); ax = (max(1, int(round(rx))), max(1, int(round(ry))))
                    cv2.ellipse(self.map, c, ax, 0, 0, 360, CID[cls], -1)
                    cv2.ellipse(owner_map, c, ax, 0, 0, 360, oid, -1)
        return owner_map, owners


def build_raster(L, cam, horizon_ground=True):
    R = Raster(cam)
    # 1) ground below the horizon (a far point on the lowest datum)
    y0 = min([t["y"] for t in L.get("terraces", [])] + [0.0])
    far = cam.e + np.array([cam.fwd[0], 0, cam.fwd[2]]) / max(1e-6, math.hypot(cam.fwd[0], cam.fwd[2])) * 3000
    far[1] = y0
    (hu, hv), _ = cam.proj(far)[0][0], None
    hv = int(max(0, min(cam.H, round(cam.proj(far)[0][0][1]))))
    if horizon_ground:
        R.map[hv:, :] = CID["ground"]

    ridges, ground, water, objs = [], [], [], []
    # 2) ridges: crest polyline at peak_y with end_ratio taper, base at y0 offset +-width/2
    for rg in L.get("ridges", []):
        pts = np.array(rg["pts"], float)
        n = len(pts)
        er = rg.get("end_ratio", 0.7)
        hw = rg.get("width_m", 60) / 2
        for i in range(n - 1):
            a, b = pts[i], pts[i + 1]
            t0, t1 = i / max(1, n - 1), (i + 1) / max(1, n - 1)
            prof = lambda t: rg["peak_y"] * (er + (1 - er) * math.sin(math.pi * t))
            dx, dz = b - a; ln = math.hypot(dx, dz) or 1
            nx, nz = -dz / ln * hw, dx / ln * hw
            for s in (1, -1):
                P = [[a[0], prof(t0), a[1]], [b[0], prof(t1), b[1]],
                     [b[0] + s * nx, y0, b[1] + s * nz], [a[0] + s * nx, y0, a[1] + s * nz]]
                uv, d = proj_poly(cam, P)
                if uv is not None:
                    ridges.append((d, "ridge", "poly", uv, None))
    # 3) terraces (top surfaces) + water
    for t in L.get("terraces", []):
        P = [[x, t["y"], z] for x, z in t["poly"]]
        uv, d = proj_poly(cam, P)
        if uv is not None:
            ground.append((d, "ground", "poly", uv, None))
    for w in L.get("water", []):
        P = [[x, w.get("level_m", 0.0), z] for x, z in w["poly"]]
        uv, d = proj_poly(cam, P)
        if uv is not None:
            water.append((d, "water", "poly", uv, None))
    # 4) bridges: deck strip + 1.1 m railing
    for s in L.get("streets", []):
        if s.get("kind") != "bridge":
            continue
        pts = np.array(s["pts"], float); ys = s["y"] if isinstance(s["y"], list) else [s["y"]] * len(pts)
        hw = s.get("width", 3.0) / 2
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            dx, dz = b - a; ln = math.hypot(dx, dz) or 1
            nx, nz = -dz / ln * hw, dx / ln * hw
            ya, yb = ys[i], ys[i + 1]
            P = [[a[0] + nx, ya, a[1] + nz], [b[0] + nx, yb, b[1] + nz], [b[0] - nx, yb, b[1] - nz], [a[0] - nx, ya, a[1] - nz],
                 [a[0] + nx, ya + 1.1, a[1] + nz], [b[0] + nx, yb + 1.1, b[1] + nz], [b[0] - nx, yb + 1.1, b[1] - nz], [a[0] - nx, ya + 1.1, a[1] - nz]]
            hull, d = proj_solid(cam, np.array(P))
            if hull is not None:
                objs.append((d, "bridge", "poly", hull, "bridge:" + s["id"]))
    # 5) buildings, landmark parts, trees
    for b in L.get("buildings", []):
        P = box_points(b["c"], b["yaw"], b["w"], b["d"], b.get("foot", b["base"]), b["base"] + b["h"], roof_rise(b), b.get("ridge_along_w", True))
        hull, d = proj_solid(cam, P)
        if hull is not None:
            objs.append((d, "building", "poly", hull, "building:" + b["id"]))
    for lm in L.get("landmarks", []):
        parts = lm.get("parts") or [lm]
        for p in parts:
            top = p["base"] + p["h"]
            rise = roof_rise(p)
            if p.get("apex_y") is not None:
                rise = max(rise, p["apex_y"] - top)
            P = box_points(p["c"], p.get("yaw", 0.0), p["w"], p["d"], p.get("foot", p["base"]), top, rise, p.get("ridge_along_w", True))
            hull, d = proj_solid(cam, P)
            if hull is not None:
                objs.append((d, "landmark", "poly", hull, "landmark:" + lm["id"]))
    for t in L.get("trees", []):
        h = t["h"]; x, z = t["c"]; y = t.get("y", 0.0)
        if t["type"] in ("cypress", "cedar"):
            cen, rx, ry = [x, y + 0.55 * h, z], 0.16 * h, 0.45 * h
        elif t["type"] == "tall_deciduous":
            cen, rx, ry = [x, y + 0.72 * h, z], 0.22 * h, 0.28 * h
        else:
            cen, rx, ry = [x, y + 0.68 * h, z], 0.32 * h, 0.30 * h
        uv, zc = cam.proj(cen)
        if zc[0] > 0.5:
            k = cam.f / zc[0]
            objs.append((float(zc[0]), "foliage", "ellipse", (uv[0], rx * k, ry * k), None))
        # trunk
        P = [[x - 0.15, y, z], [x + 0.15, y, z], [x + 0.15, cen[1], z], [x - 0.15, cen[1], z]]
        uv, zc = cam.proj(P)
        if (zc > 0.5).all():
            objs.append((float(np.mean(zc)) + 0.01, "foliage", "poly", uv, None))
    owner_map, owners = R.draw([ridges, ground, water, objs])
    return R.map, owner_map, owners


def zone_mask(poly, W, H):
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(poly)).astype(np.int32)], 1)
    return m.astype(bool)


def audit(city: Path, out_root: Path):
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    L = json.loads((city / "build/layout.json").read_text(encoding="utf-8"))
    W, H = spec["painting"]["size_px"]
    cam = Cam(L["camera"], (W, H))
    cmap, owner_map, owners = build_raster(L, cam)
    diag = spec.get("diagram", {})
    errors, warnings, zones_out, lms_out = [], [], [], []

    # A) zone coverage
    for z in diag.get("fabric_zones", []):
        exp = ZONE_EXPECT.get(z["kind"])
        if not exp:
            warnings.append(f"zone {z['id']}: unknown kind '{z['kind']}' skipped")
            continue
        m = zone_mask(z["polygon_px"], W, H)
        area = int(m.sum())
        if area == 0:
            continue
        hist = {c: round(float((cmap[m] == CID[c]).mean()), 3) for c in CLASSES}
        match = round(sum(hist[c] for c in exp), 3)
        ok = match >= ZONE_MIN_MATCH
        zones_out.append({"id": z["id"], "kind": z["kind"], "area_pct_of_frame": round(100 * area / (W * H), 1),
                          "match": match, "expected": sorted(exp), "render_mix": {k: v for k, v in hist.items() if v >= 0.03}, "pass": ok})
        if not ok:
            top = max(hist, key=hist.get)
            errors.append(f"zone {z['id']} ({z['kind']}): only {match:.0%} matches; render shows mostly '{top}' ({hist[top]:.0%})")

    # B) landmark size & position vs painting markers
    lm_ids = {lm["id"] for lm in L.get("landmarks", [])}
    for mk in diag.get("landmark_markers", []):
        key = "landmark:" + mk["id"]
        if key not in owners:
            errors.append(f"landmark {mk['id']}: not visible in painting view (fully hidden or off-frame)" if mk["id"] in lm_ids
                          else f"landmark {mk['id']}: marker has no matching landmark in layout")
            lms_out.append({"id": mk["id"], "visible": False, "pass": False})
            continue
        ys, xs = np.nonzero(owner_map == owners.index(key))
        r_top, r_base, r_u = float(ys.min()), float(ys.max()), float(np.median(xs))
        p_top, p_base, p_u = mk["top_px"][1], mk["base_px"][1], 0.5 * (mk["top_px"][0] + mk["base_px"][0])
        p_h, r_h = max(1.0, p_base - p_top), max(1.0, r_base - r_top)
        e_top, e_base, e_u = (r_top - p_top) / H, (r_base - p_base) / H, (r_u - p_u) / W
        ratio = r_h / p_h
        ok = abs(e_top) <= LM_MAX_ERR and abs(e_base) <= LM_MAX_ERR and LM_HEIGHT_RANGE[0] <= ratio <= LM_HEIGHT_RANGE[1]
        lms_out.append({"id": mk["id"], "visible": True, "painting_top_base_px": [p_top, p_base], "render_top_base_px": [round(r_top), round(r_base)],
                        "top_err_pct_H": round(100 * e_top, 1), "base_err_pct_H": round(100 * e_base, 1), "x_err_pct_W": round(100 * e_u, 1),
                        "height_ratio_render_over_painting": round(ratio, 2), "visible_area_pct_of_frame": round(100 * len(ys) / (W * H), 2), "pass": ok})
        if not ok:
            errors.append(f"landmark {mk['id']}: apparent height x{ratio:.2f} (target 0.8–1.25), top {100*e_top:+.1f}% H, base {100*e_base:+.1f}% H")

    # C) main-subject coverage: does the diagram say where the painting's biggest subject is?
    subj = [z for z in diag.get("fabric_zones", []) if z["kind"] in SUBJECT_KINDS]
    bridges = [o for o in owners if o.startswith("bridge:")]
    if not subj:
        warnings.append("diagram has no main-subject zone (kind 'bridge' / 'subject' / 'landmark'): the painting's dominant foreground object is not measured. Add one.")
    subj_share = {}
    for o in bridges + [o for o in owners if o.startswith("landmark:")]:
        subj_share[o] = round(100 * float((owner_map == owners.index(o)).mean()), 2)

    # D) frame composition of the render (for trend tracking)
    frame_mix = {c: round(100 * float((cmap == CID[c]).mean()), 1) for c in CLASSES}

    zs = [z["match"] for z in zones_out]
    ls = [max(0.0, 1 - max(abs(l["top_err_pct_H"]), abs(l["base_err_pct_H"])) / 10) * (1 if LM_HEIGHT_RANGE[0] <= l["height_ratio_render_over_painting"] <= LM_HEIGHT_RANGE[1] else 0.6)
          for l in lms_out if l.get("visible")] + [0.0 for l in lms_out if not l.get("visible")]
    score = round(100 * (0.6 * (np.mean(zs) if zs else 0) + 0.4 * (np.mean(ls) if ls else 0)), 1)
    res = {"schema": "fidelity-audit-1", "city": city.name, "camera_rms_px": round(L["camera"].get("rms_px", -1), 1),
           "fidelity_score": score, "gate_pass": not errors, "errors": errors, "warnings": warnings,
           "zones": zones_out, "landmarks": lms_out, "subject_screen_share_pct": subj_share, "render_frame_mix_pct": frame_mix,
           "thresholds": {"zone_min_match": ZONE_MIN_MATCH, "landmark_max_err_H": LM_MAX_ERR, "landmark_height_ratio": LM_HEIGHT_RANGE}}
    out = out_root / city.name
    out.mkdir(parents=True, exist_ok=True)
    (out / "fidelity.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    draw_report(city, spec, cmap, owner_map, owners, diag, W, H, out / "fidelity.png")
    return res


def draw_report(city, spec, cmap, owner_map, owners, diag, W, H, path):
    paint = cv2.imread(str(city / spec["painting"]["file"]))
    paint = cv2.resize(paint, (W, H)) if paint is not None else np.full((H, W, 3), 255, np.uint8)
    cls_img = np.zeros((H, W, 3), np.uint8)
    for c, i in CID.items():
        cls_img[cmap == i] = COLORS[c]
    shot = cv2.imread(str(city / "build/shots/painting.png"))
    shot = cv2.resize(shot, (W, H)) if shot is not None else cls_img.copy()
    edges = cv2.Canny(cmap * 30, 10, 20) > 0
    shot_o = shot.copy(); shot_o[edges] = (0, 0, 255)
    panels = []
    for img in (paint.copy(), cls_img.copy(), shot_o):
        for z in diag.get("fabric_zones", []):
            cv2.polylines(img, [np.round(np.array(z["polygon_px"])).astype(np.int32)], True, (0, 0, 0), max(1, W // 400))
            cv2.putText(img, z["id"], tuple(np.round(z["polygon_px"][0]).astype(int)), cv2.FONT_HERSHEY_SIMPLEX, W / 1600, (0, 0, 0), max(1, W // 600))
        for mk in diag.get("landmark_markers", []):
            cv2.line(img, tuple(mk["base_px"]), tuple(mk["top_px"]), (255, 0, 255), max(2, W // 300))
        panels.append(img)
    sep = np.full((H, 8, 3), 255, np.uint8)
    out = np.hstack([panels[0], sep, panels[1], sep, panels[2]])
    scale = min(1.0, 2400 / out.shape[1])
    cv2.imwrite(str(path), cv2.resize(out, (int(out.shape[1] * scale), int(out.shape[0] * scale))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--out", default="verification/fidelity")
    a = ap.parse_args()
    r = audit(Path(a.city), Path(a.out))
    print(json.dumps({k: r[k] for k in ("city", "fidelity_score", "gate_pass", "errors", "warnings", "subject_screen_share_pct", "render_frame_mix_pct")}, ensure_ascii=False, indent=1))
