"""Lightweight schematic of an Architect IR (pure Python: numpy + Pillow, no game engine).

Panels, left to right:  painting | perspective schematic from the painting camera | 50/50 overlay | plan
The diagram colours below are fixed diagram conventions (kind of space), not city colours.

  python tools/architect_ir/render_schematic.py IR.yaml --base <city>/spec.json \
         [--painting <city>/painting.jpg] [--layout <city>/build/layout.json] --out compare.png
  python tools/architect_ir/render_schematic.py --self-test
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compile_yaml as cy  # noqa: E402

H_PANEL = 640
DIAGRAM = {  # fixed diagram legend (space kinds)
    "bg": (246, 244, 238), "terrace": (214, 206, 190), "terrace_side": (168, 158, 140), "water": (120, 160, 205),
    "no_build": (236, 214, 150), "street": (70, 70, 70), "bridge": (150, 95, 40), "wall": (226, 150, 90),
    "wall_dark": (186, 110, 60), "roof": (170, 70, 50), "tree": (70, 140, 80), "tree_dark": (40, 100, 55),
    "landmark": (200, 30, 40), "text": (30, 30, 30), "ridge": (150, 150, 185),
}


# ---------------------------------------------------------------- geometry from the compiled spec
def terrace_levels(spec):
    ts = {t["id"]: t for t in spec["terraces"]}
    memo = {}

    def lv(tid, depth=0):
        if tid in ("ground", None):
            return 0.0
        if tid in memo:
            return memo[tid]
        if depth > 50:
            raise ValueError("level cycle")
        t = ts[tid]
        memo[tid] = lv(t["level"].get("of", "ground"), depth + 1) + float(t["level"].get("rise_m", 0.0))
        return memo[tid]

    lev = {tid: lv(tid) for tid in ts}
    lo = min(lev.values()) if lev else 0.0
    return {k: v - lo for k, v in lev.items()}


def in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1:
            inside = not inside
    return inside


class Scene:
    def __init__(self, spec):
        self.spec = spec
        self.W, self.D = [float(x) for x in spec.get("site", {}).get("extent_m", [100, 100])]
        self.lev = terrace_levels(spec)
        self.rng = random.Random(0)

    def xz(self, uv):
        return (uv[0] - 0.5) * self.W, (uv[1] - 0.5) * self.D

    def ground(self, uv):
        best = None
        for t in self.spec["terraces"]:            # later / higher terraces win where they overlap
            if in_poly(uv, t["polygon_uv"]):
                y = self.lev[t["id"]]
                best = y if best is None else max(best, y)
        return 0.0 if best is None else best

    def buildings(self):
        """Representative boxes: [(cx, cz, w, d, yaw, y0, wall_h, pitch, roof)]."""
        out = []
        streets = {s["id"]: s for s in self.spec["streets"]}
        for r in self.spec.get("building_rules", []):
            bay = sum(r.get("bay_m", [6, 8])) / 2
            dep = sum(r.get("depth_m", [7, 10])) / 2
            hgt = sum(r.get("storeys", [2, 2])) / 2 * float(r.get("storey_h_m", 3.0))
            pitch = float(r.get("roof_pitch_deg", 25))
            if r.get("rule") == "row" and r.get("along") in streets:
                s = streets[r["along"]]
                pts = [np.array(self.xz(p)) for p in s["points_uv"]]
                sides = {"left": [1], "right": [-1], "both": [1, -1]}[r.get("side", "both")]
                for a, b in zip(pts[:-1], pts[1:]):
                    seg = b - a
                    L = float(np.linalg.norm(seg))
                    if L < 1e-6:
                        continue
                    t_hat = seg / L
                    n_hat = np.array([-t_hat[1], t_hat[0]])
                    yaw = math.atan2(t_hat[1], t_hat[0])
                    k = 0.0
                    while k + bay <= L:
                        c = a + t_hat * (k + bay / 2)
                        for sg in sides:
                            p = c + n_hat * sg * (float(s["width_m"]) / 2 + dep / 2)
                            uv = (p[0] / self.W + 0.5, p[1] / self.D + 0.5)
                            out.append((p[0], p[1], bay * 0.95, dep, yaw, self.ground(uv), hgt, pitch, r.get("roof")))
                        k += bay + sum(r.get("gap_m", [0, 0.2])) / 2
            elif r.get("zone_uv"):
                poly = r["zone_uv"]
                us = [p[0] for p in poly]
                vs = [p[1] for p in poly]
                yaw = math.radians(float(r.get("ridge_dir_deg", 0)))
                placed, tries = [], 0
                while len(placed) < int(r.get("count", 6)) and tries < 400:
                    tries += 1
                    uv = (self.rng.uniform(min(us), max(us)), self.rng.uniform(min(vs), max(vs)))
                    if not in_poly(uv, poly):
                        continue
                    x, z = self.xz(uv)
                    if any(math.hypot(x - q[0], z - q[1]) < max(bay, dep) * 0.9 for q in placed):
                        continue
                    placed.append((x, z))
                    j = math.radians(self.rng.uniform(-1, 1) * float(r.get("ridge_jitter_deg", 0)))
                    out.append((x, z, bay, dep, yaw + j, self.ground(uv), hgt, pitch, r.get("roof")))
        return out

    def trees(self):
        """[(x, z, y0, h, crown_w)]"""
        out = []
        for v in self.spec.get("vegetation", []):
            h = sum(v.get("height_m", [6, 8])) / 2
            asp = float((v.get("crown") or {}).get("aspect_wh", 1.0))
            cw = max(h * 0.7 * asp, 0.8)
            if v.get("points_uv"):
                for p in v["points_uv"]:
                    x, z = self.xz(p)
                    out.append((x, z, self.ground(p), h, cw))
            elif v.get("polygon_uv"):
                poly = v["polygon_uv"]
                us = [p[0] for p in poly]
                vs = [p[1] for p in poly]
                area = (max(us) - min(us)) * self.W * (max(vs) - min(vs)) * self.D
                n = int(v.get("count") or min(60, max(3, float(v.get("target_screen_coverage", 0.4)) * area / max(cw * cw, 1))))
                for _ in range(n):
                    uv = (self.rng.uniform(min(us), max(us)), self.rng.uniform(min(vs), max(vs)))
                    x, z = self.xz(uv)
                    out.append((x, z, self.ground(uv), h, cw))
        return out


# ---------------------------------------------------------------- perspective
class Cam:
    def __init__(self, cam, size_px):
        self.e = np.array(cam["eye"], dtype=float)
        yaw, pitch = float(cam["yaw"]), float(cam["pitch"])
        self.fwd = np.array([math.cos(pitch) * math.sin(yaw), math.sin(pitch), -math.cos(pitch) * math.cos(yaw)])
        r = np.cross(self.fwd, [0, 1, 0])
        self.right = r / np.linalg.norm(r)
        self.up = np.cross(self.right, self.fwd)
        self.Wp, self.Hp = size_px
        self.f = (self.Hp / 2.0) / math.tan(math.radians(float(cam["fov"])) / 2.0)
        self.cy = float(cam.get("cy_offset", 0.0))

    def proj(self, P):
        rel = np.asarray(P, dtype=float) - self.e
        zc = float(rel @ self.fwd)
        if zc < 0.3:
            return None, zc
        return (self.Wp / 2 + self.f * float(rel @ self.right) / zc, self.Hp * (0.5 + self.cy) - self.f * float(rel @ self.up) / zc), zc


def draw_perspective(scene: Scene, cam: Cam):
    img = Image.new("RGB", (int(cam.Wp), int(cam.Hp)), DIAGRAM["bg"])
    dr = ImageDraw.Draw(img)
    faces = []   # (depth, polygon_px, fill, outline)

    def face(P3, fill, outline=None):
        pts, ds = [], []
        for P in P3:
            q, d = cam.proj(P)
            if q is None:
                return
            pts.append(q)
            ds.append(d)
        faces.append((max(ds), pts, fill, outline))

    def shade(c, k):
        return tuple(int(x * k) for x in c)

    # ridges (far background, flat diagram band)
    for r in scene.spec.get("ridges", []):
        pts = r.get("points_uv") or []
        if len(pts) >= 2:
            pk = float(r.get("peak_y_m", r.get("peak_rise_m", 30)))
            top = [(*scene.xz(p),) for p in pts]
            poly = [(x, 0.0, z) for x, z in top] + [(x, pk * (0.6 if i in (0, len(top) - 1) else 1.0), z)
                                                    for i, (x, z) in reversed(list(enumerate(top)))]
            face(poly, DIAGRAM["ridge"], None)
    for w in scene.spec.get("water", []):
        y = float(w.get("level_m", -1))
        face([(*scene.xz(p)[:1], y, scene.xz(p)[1]) for p in w["polygon_uv"]], DIAGRAM["water"], (60, 90, 130))
    for t in scene.spec["terraces"]:
        y = scene.lev[t["id"]]
        P = [(scene.xz(p)[0], y, scene.xz(p)[1]) for p in t["polygon_uv"]]
        face(P, DIAGRAM["terrace"], (120, 110, 95))
        rise = float(t["level"].get("rise_m", 0))
        if rise > 0.05:
            for a, b in zip(P, P[1:] + P[:1]):
                face([a, b, (b[0], y - rise, b[2]), (a[0], y - rise, a[2])], DIAGRAM["terrace_side"], None)
    for nb in scene.spec.get("no_build_zones", []):
        if nb.get("kind") == "sightline_cone":
            continue
        P = [(scene.xz(p)[0], scene.ground(p) + 0.05, scene.xz(p)[1]) for p in nb["polygon_uv"]]
        face(P, DIAGRAM["no_build"], None)
    for s in scene.spec["streets"]:
        pts = s["points_uv"]
        is_b = s.get("kind") == "bridge"
        if is_b:
            a, b = np.array(pts[0]), np.array(pts[-1])
            ya, yb = scene.ground(list(a)), scene.ground(list(b))
            pts = [list(a + (b - a) * t) for t in np.linspace(0, 1, 13)]
            ys = [ya + (yb - ya) * t + float(s.get("arch_rise_m", 0)) * 4 * t * (1 - t) for t in np.linspace(0, 1, 13)]
        else:
            ys = [scene.ground(p) for p in pts]
        hw = float(s["width_m"]) / 2
        for (p, y0), (q, y1) in zip(zip(pts, ys), zip(pts[1:], ys[1:])):
            (ax, az), (bx, bz) = scene.xz(p), scene.xz(q)
            d = np.array([bx - ax, bz - az])
            L = float(np.linalg.norm(d)) or 1e-6
            n = np.array([-d[1], d[0]]) / L * hw
            face([(ax + n[0], y0 + 0.08, az + n[1]), (bx + n[0], y1 + 0.08, bz + n[1]),
                  (bx - n[0], y1 + 0.08, bz - n[1]), (ax - n[0], y0 + 0.08, az - n[1])],
                 DIAGRAM["bridge"] if is_b else DIAGRAM["street"], None)
    for (x, z, w, d, yaw, y0, hgt, pitch, roof) in scene.buildings():
        c, s_ = math.cos(yaw), math.sin(yaw)
        def L2W(lx, lz, ly):
            return (x + lx * c - lz * s_, ly, z + lx * s_ + lz * c)
        corners = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
        for i in range(4):
            (a1, b1), (a2, b2) = corners[i], corners[(i + 1) % 4]
            face([L2W(a1, b1, y0), L2W(a2, b2, y0), L2W(a2, b2, y0 + hgt), L2W(a1, b1, y0 + hgt)],
                 DIAGRAM["wall"] if i % 2 == 0 else DIAGRAM["wall_dark"], (90, 60, 40))
        rh = (d / 2) * math.tan(math.radians(pitch))
        top = y0 + hgt
        if roof == "mono" or pitch < 6:
            face([L2W(a, b, top) for a, b in corners], DIAGRAM["roof"], (90, 40, 30))
        else:
            face([L2W(-w / 2, -d / 2, top), L2W(w / 2, -d / 2, top), L2W(w / 2, 0, top + rh), L2W(-w / 2, 0, top + rh)],
                 DIAGRAM["roof"], (90, 40, 30))
            face([L2W(-w / 2, d / 2, top), L2W(w / 2, d / 2, top), L2W(w / 2, 0, top + rh), L2W(-w / 2, 0, top + rh)],
                 shade(DIAGRAM["roof"], 0.8), (90, 40, 30))
    trees = []
    for (x, z, y0, h, cw) in scene.trees():
        q, dpt = cam.proj((x, y0 + h * 0.62, z))
        if q is not None:
            r_px = cam.f * cw / 2 / dpt
            ry = cam.f * h * 0.42 / dpt
            trees.append((dpt, q, r_px, ry))
    for lm in scene.spec.get("landmarks", []):
        if lm.get("at_uv"):
            x, z = scene.xz(lm["at_uv"])
            y0 = scene.ground(lm["at_uv"])
            h = float(lm.get("height_m", 15))
            fw, fd = (lm.get("footprint_m") or [8, 8])[:2]
            for a, b, c2, d2 in ((-1, -1, 1, -1), (1, -1, 1, 1), (1, 1, -1, 1), (-1, 1, -1, -1)):
                face([(x + a * fw / 2, y0, z + b * fd / 2), (x + c2 * fw / 2, y0, z + d2 * fd / 2),
                      (x + c2 * fw / 2, y0 + h, z + d2 * fd / 2), (x + a * fw / 2, y0 + h, z + b * fd / 2)],
                     DIAGRAM["landmark"], (120, 10, 20))
    items = [(f[0], "face", f) for f in faces] + [(t[0], "tree", t) for t in trees]
    items.sort(key=lambda it: -it[0])
    for _, kind, it in items:
        if kind == "face":
            _, pts, fill, outline = it
            dr.polygon(pts, fill=fill, outline=outline)
        else:
            _, (u, v), rx, ry = it
            dr.ellipse([u - rx, v - ry, u + rx, v + ry], fill=DIAGRAM["tree"], outline=DIAGRAM["tree_dark"])
    return img


def draw_plan(scene: Scene, size=H_PANEL):
    s = size / max(scene.W, scene.D)
    Wp, Hp = int(scene.W * s), int(scene.D * s)
    img = Image.new("RGB", (Wp, Hp), DIAGRAM["bg"])
    dr = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    P = lambda uv: (uv[0] * Wp, uv[1] * Hp)
    mx = max(scene.lev.values()) or 1.0
    for t in scene.spec["terraces"]:
        k = 1.0 - 0.35 * (scene.lev[t["id"]] / mx)
        dr.polygon([P(p) for p in t["polygon_uv"]], fill=tuple(int(c * k) for c in DIAGRAM["terrace"]), outline=(90, 80, 70))
    for w in scene.spec.get("water", []):
        dr.polygon([P(p) for p in w["polygon_uv"]], fill=DIAGRAM["water"], outline=(60, 90, 130))
    for nb in scene.spec.get("no_build_zones", []):
        if nb.get("kind") != "sightline_cone":
            dr.polygon([P(p) for p in nb["polygon_uv"]], outline=(190, 150, 40))
    for st in scene.spec["streets"]:
        dr.line([P(p) for p in st["points_uv"]], fill=DIAGRAM["bridge"] if st.get("kind") == "bridge" else DIAGRAM["street"],
                width=max(2, int(float(st["width_m"]) * s)))
    for (x, z, w, d, yaw, *_rest) in scene.buildings():
        c, sn = math.cos(yaw), math.sin(yaw)
        pts = [((x + a * c - b * sn) / scene.W + 0.5, (z + a * sn + b * c) / scene.D + 0.5)
               for a, b in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]
        dr.polygon([P(p) for p in pts], fill=DIAGRAM["wall"], outline=(90, 60, 40))
    for (x, z, _y, _h, cw) in scene.trees():
        u, v = P((x / scene.W + 0.5, z / scene.D + 0.5))
        r = max(2, cw * s / 2)
        dr.ellipse([u - r, v - r, u + r, v + r], fill=DIAGRAM["tree"])
    for lm in scene.spec.get("landmarks", []):
        if lm.get("at_uv"):
            u, v = P(lm["at_uv"])
            dr.regular_polygon((u, v, 9), 5, fill=DIAGRAM["landmark"])
            dr.text((u + 10, v - 6), str(lm.get("id")), fill=DIAGRAM["landmark"], font=font)
    for zid, z in (scene.spec.get("architect_ir", {}).get("zones") or {}).items():
        u0, v0, u1, v1 = z["rect"]
        dr.text(P(((u0 + u1) / 2 - 0.04, (v0 + v1) / 2)), zid, fill=DIAGRAM["text"], font=font)
    dr.text((6, 4), "plan  (top = back / far,  bottom = front / painter)", fill=DIAGRAM["text"], font=font)
    return img


def compose(painting: Image.Image | None, persp: Image.Image | None, plan: Image.Image, title=""):
    panels = []
    font = ImageFont.load_default()

    def fit(im):
        return im.resize((max(1, int(im.width * H_PANEL / im.height)), H_PANEL))
    if painting is not None:
        panels.append(("painting", fit(painting.convert("RGB"))))
    if persp is not None:
        panels.append(("IR schematic, painting camera", fit(persp)))
        if painting is not None:
            pa = fit(painting.convert("RGB")).resize(fit(persp).size)
            panels.append(("overlay 50/50", Image.blend(pa, fit(persp), 0.5)))
    panels.append(("plan", fit(plan)))
    W = sum(p.width for _, p in panels) + 12 * (len(panels) - 1)
    out = Image.new("RGB", (W, H_PANEL + 22), (255, 255, 255))
    dr = ImageDraw.Draw(out)
    x = 0
    for name, p in panels:
        out.paste(p, (x, 22))
        dr.text((x + 4, 4), name, fill=(0, 0, 0), font=font)
        x += p.width + 12
    if title:
        dr.text((W - 8 * len(title) - 4, 4), title, fill=(80, 80, 80), font=font)
    return out


def render(ir_path, base_path, out_path, painting_path=None, layout_path=None):
    base = json.loads(Path(base_path).read_text(encoding="utf-8"))
    spec = cy.compile_ir(yaml.safe_load(Path(ir_path).read_text(encoding="utf-8")), base, source=str(ir_path))
    scene = Scene(spec)
    persp = None
    cam_d = None
    if layout_path and Path(layout_path).exists():
        cam_d = json.loads(Path(layout_path).read_text(encoding="utf-8")).get("camera")
    if cam_d and cam_d.get("eye"):
        persp = draw_perspective(scene, Cam(cam_d, cam_d.get("size_px") or base["painting"]["size_px"]))
    painting = None
    if painting_path and Path(painting_path).exists():
        with Image.open(painting_path) as im:
            painting = im.convert("RGB")
    img = compose(painting, persp, draw_plan(scene), Path(ir_path).name)
    img.save(out_path)
    return out_path


def self_test():
    ok = True
    td = Path(__file__).resolve().parent / "_selftest"     # kept (overwritten each run) so the sample can be inspected
    td.mkdir(exist_ok=True)
    if True:
        (td / "ir.yaml").write_text(cy.SAMPLE_IR, encoding="utf-8")
        base = json.loads(json.dumps(cy.SAMPLE_BASE))
        (td / "spec.json").write_text(json.dumps(base), encoding="utf-8")
        cam = {"eye": [0.0, 14.0, 70.0], "yaw": 0.0, "pitch": -0.25, "fov": 55.0, "cy_offset": 0.0, "size_px": [800, 600]}
        (td / "layout.json").write_text(json.dumps({"camera": cam}), encoding="utf-8")
        Image.new("RGB", (800, 600), (200, 200, 200)).save(td / "painting.jpg")
        out = td / "compare.png"
        render(td / "ir.yaml", td / "spec.json", out, td / "painting.jpg", td / "layout.json")
        with Image.open(out) as im:
            w_, h_ = im.size
        checks = [("compare image written", out.exists() and w_ > 3 * H_PANEL // 2 and h_ == H_PANEL + 22)]
        spec = cy.compile_ir(yaml.safe_load(cy.SAMPLE_IR), base)
        persp = np.asarray(draw_perspective(Scene(spec), Cam(cam, cam["size_px"]))).astype(int)
        drawn = (np.abs(persp - np.array(DIAGRAM["bg"])).sum(-1) > 12).mean()
        checks.append((f"perspective panel has geometry ({drawn:.0%} of pixels drawn)", 0.05 < drawn < 0.98))
        sc = Scene(spec)
        checks.append((f"buildings sampled ({len(sc.buildings())})", len(sc.buildings()) >= 6))
        checks.append((f"trees sampled ({len(sc.trees())})", len(sc.trees()) >= 3))
        plan = np.asarray(draw_plan(Scene(spec))).astype(int)
        checks.append(("plan panel drawn", (np.abs(plan - np.array(DIAGRAM["bg"])).sum(-1) > 12).mean() > 0.3))
        r1 = np.asarray(draw_perspective(Scene(spec), Cam(cam, cam["size_px"])))
        checks.append(("deterministic", bool((r1 == persp.astype(np.uint8)).all())))
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        ok &= passed
    print(f"render_schematic self-test: {sum(c[1] for c in checks)}/{len(checks)} passed")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ir", nargs="?")
    ap.add_argument("--base")
    ap.add_argument("--painting")
    ap.add_argument("--layout")
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.self_test:
        return 0 if self_test() else 1
    if not (a.ir and a.base and a.out):
        ap.error("IR yaml, --base and --out are required (or --self-test)")
    try:
        render(a.ir, a.base, a.out, a.painting, a.layout)
    except cy.IRError as e:
        print(f"[render_schematic] {type(e).__name__}: {e}")
        return e.code
    print(f"[render_schematic] -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
