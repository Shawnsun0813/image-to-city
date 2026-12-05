import os
"""Cold-start compiler: relational spec.json -> absolute layout.json + diagrams + plan/section/camera/provenance drawings + checks.

Painting-agnostic. Usage:
  python coldstart/tools/compile_city.py coldstart/<city>
  python coldstart/tools/compile_city.py coldstart/<city> --uv-grid
  python coldstart/tools/compile_city.py coldstart/<city> --raycast X,Y[,TERRACE_ID]
  python coldstart/tools/compile_city.py coldstart/<city> --side-by-side
"""
import argparse
import heapq
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MPath
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verification" / "tools"))
import guardrails as GR  # noqa: E402  (deterministic terrain / foliage / view guardrails)

RAMP_GRADE = 0.15      # max grade for street / ramp / lane
STAIR_GRADE = 0.56     # stair collision slope (~29 deg, safely below 45 deg floor_max_angle)
JOIN_TOL_UV = 0.03     # polyline endpoints closer than this are connected
EDGE_KEYS = ("slope_run_ratio", "slope_max_run_m", "slope_deg", "step_max_m", "step_run_m", "batter_deg")
BRIDGE_KEYS = ("strut_angle_deg", "pier_spacing_m", "arch_span_m", "parapet_h_m")
DH_RANGE = (0.8, 2.0)  # Sitte / Ashihara: comfortable street enclosure
PLINTH_EMBED_M = 2.0   # every building / landmark wall runs this far below its lowest footprint corner
# general bridge deck profiles (spec streets[kind=bridge].deck_profile): structure, rise / span, railing height
DECK_PROFILES = {
    "flat_timber": {"structure": "flat_footbridge", "rise_ratio": 0.02, "rail_h_m": 0.7},
    "gentle_camber_timber": {"structure": "arched_timber", "rise_ratio": 0.06, "rail_h_m": 0.75},
    "stone_arch": {"structure": "stone_arch", "rise_ratio": 0.22, "rail_h_m": 0.9},
}
TB_STEP_M = 1.5        # terrain_base grid
TB_MARGIN_M = 14.0     # base extends past the site extent and tapers to TB_EDGE_Y
TB_EDGE_Y = -2.5
TB_FALL = 1.2          # m drop per m away from a terrace edge (stays under hillside skins / stairs)
TB_SINK = 0.08         # base sits this far under every walking surface (never coplanar)
WALL_BASE = -3.0       # terrace prisms extend down to here
# --rules_off (ablation only, verification/tools/ablation_rules.py): disable the architectural placement rules —
# street grade envelope + auto stair, retaining-wall edge dilation, narrow void stairs, street clearance, house overlap,
# no-build zones, plinth anchoring to the lowest corner. Default (False) = normal compiler.
RULES_OFF = False

PROV_COLORS = {
    "原画可见": "#d9480f",
    "根据原画推断": "#e67700",
    "新增设计": "#1c7ed6",
}


class City:
    def __init__(self, folder: Path):
        self.folder = folder
        self.spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
        self.W, self.D = [float(v) for v in self.spec["site"]["extent_m"]]
        self.errors, self.warnings, self.passes, self.autofix = [], [], [], []
        self.rng = random.Random(7)
        self.terraces = []
        self.streets = []
        self.landmarks = []
        self.buildings = []
        self.trees = []
        self.ridges = []
        self.water = []
        self.no_build_zones = []
        self.camera = {}
        self.walk = {}
        self.rule_diagnostics = []
        self.diagram_alignment = {"contours": [], "landmarks": [], "max_pct_height": 0.0, "ok": True}
        self.hedges = []
        self.enclosure = []
        self.hinterland = {"triggered": False}

    # ---------- coordinates ----------
    def xz(self, uv):
        """uv (u east, v toward viewer) -> world x (east), z (toward viewer); site centred at origin."""
        return np.array([(uv[0] - 0.5) * self.W, (uv[1] - 0.5) * self.D], dtype=float)

    def uv_of(self, xz_pt):
        return [float(xz_pt[0] / self.W + 0.5), float(xz_pt[1] / self.D + 0.5)]

    # ---------- terraces / water / no-build / ridges ----------
    def resolve_terraces(self):
        ts = {t["id"]: t for t in self.spec["terraces"]}
        level = {}

        def lv(tid, depth=0):
            if tid in level:
                return level[tid]
            if depth > 50:
                raise ValueError("terrace level cycle at " + tid)
            t = ts[tid]
            of = t["level"].get("of", "ground")
            base = 0.0 if of in ("ground", None) else lv(of, depth + 1)
            level[tid] = base + float(t["level"].get("rise_m", 0.0))
            return level[tid]

        self.terraces = []
        for tid, t in ts.items():
            poly = np.array([self.xz(p) for p in t["polygon_uv"]], dtype=float)
            of = t["level"].get("of", "ground")
            hill = bool(t.get("hillside_tilt", False))   # experimental: tilts the walkable top (changes street/stair heights)
            self.terraces.append({
                "id": tid, "label": t.get("label", tid), "y": lv(tid), "poly": poly,
                "hillside_skin": bool(t.get("hillside", False)),
                "hillside": hill, "y_front": (0.0 if of in ("ground", None) else lv(of)) if hill else lv(tid),
                "z_back": float(poly[:, 1].min()), "z_front": float(poly[:, 1].max()),
                "path": MPath(poly), "edge": t.get("edge", "retaining_wall"), **{k: float(t[k]) for k in EDGE_KEYS if k in t},
                "provenance": t.get("provenance", ""),
            })
        lo = min(t["y"] for t in self.terraces)
        if abs(lo) > 1e-6:
            for t in self.terraces:
                t["y"] -= lo
                t["y_front"] -= lo
            self.autofix.append(f"台地标高整体平移 {-lo:+.2f} m，使最低台地 y=0")
        self.terraces.sort(key=lambda t: t["y"])
        self.passes.append(f"{len(self.terraces)} 块台地，标高 " + "、".join(f"{t['id']} {t['y']:.1f}" for t in self.terraces))

        self.water = []
        for w in self.spec.get("water", []):
            poly = np.array([self.xz(p) for p in w["polygon_uv"]], dtype=float)
            wpath = MPath(poly)
            boats_out = []
            for b in w.get("boats", []):
                bc = self.xz(b["at_uv"])
                boats_out.append({
                    "c": [round(float(bc[0]), 3), round(float(bc[1]), 3)],
                    "yaw": round(math.radians(float(b.get("yaw_deg", 0.0))), 4),
                    "length_m": float(b.get("length_m", 8.0)),
                    "width_m": float(b.get("width_m", 1.6)),
                    "style": b.get("style", "skiff"),
                    "color": b.get("color", "#2b2a29"),
                    "cabin": bool(b.get("cabin", b.get("style") == "gondola")),
                })
            if w.get("boat_count"):
                w_lo, w_hi = poly.min(0), poly.max(0)
                want_b = int(w["boat_count"])
                tries = 0
                while len(boats_out) < want_b and tries < want_b * 60:
                    tries += 1
                    pt = np.array([self.rng.uniform(w_lo[0], w_hi[0]), self.rng.uniform(w_lo[1], w_hi[1])])
                    if not wpath.contains_point(pt):
                        continue
                    if any(math.hypot(pt[0] - ob["c"][0], pt[1] - ob["c"][1]) < 9.0 for ob in boats_out):
                        continue
                    boats_out.append({
                        "c": [round(float(pt[0]), 3), round(float(pt[1]), 3)],
                        "yaw": round(self.rng.uniform(-math.pi, math.pi), 4),
                        "length_m": round(self.rng.uniform(7.0, 9.5), 2),
                        "width_m": 1.6,
                        "style": w.get("boat_style", "skiff"),
                        "color": "#2b2a29",
                        "cabin": bool(w.get("boat_style") == "gondola"),
                    })
            poles_out = []
            for mp in w.get("mooring_poles", []):
                if "points_uv" in mp:
                    for puv in mp["points_uv"]:
                        pc = self.xz(puv)
                        poles_out.append({
                            "c": [round(float(pc[0]), 3), round(float(pc[1]), 3)],
                            "h": float(mp.get("height_m", 3.2)),
                            "color": mp.get("color", "#5a4632"),
                        })
                elif "at_uv" in mp:
                    pc = self.xz(mp["at_uv"])
                    poles_out.append({
                        "c": [round(float(pc[0]), 3), round(float(pc[1]), 3)],
                        "h": float(mp.get("height_m", 3.2)),
                        "color": mp.get("color", "#5a4632"),
                    })
            self.water.append({
                "id": w["id"], "poly": poly, "path": wpath,
                "level_m": float(w.get("level_m", -0.5)),
                "color": w.get("color", "#4f7c8a"),
                "shallow_color": w.get("shallow_color", ""),
                "boats": boats_out,
                "mooring_poles": poles_out,
                "provenance": w.get("provenance", ""),
            })

        self.no_build_zones = []
        for nb in self.spec.get("no_build_zones", []):
            poly = np.array([self.xz(p) for p in nb["polygon_uv"]], dtype=float)
            self.no_build_zones.append({
                "id": nb["id"],
                "kind": nb.get("kind", "view_corridor"),
                "poly": poly,
                "path": MPath(poly),
                "from_uv": nb.get("from_uv"),
                "from_eye_m": nb.get("from_eye_m"),
                "to_landmark": nb.get("to_landmark"),
                "visible_top_ratio": float(nb.get("visible_top_ratio", 0.65)),
                "target_y_offset_m": nb.get("target_y_offset_m"),
                "margin_m": float(nb.get("margin_m", 2.5)),
                "note": nb.get("note", ""),
            })

        self.ridges = []
        top_y = max(t["y"] for t in self.terraces) if self.terraces else 0.0
        for rg in self.spec.get("ridges", []):
            pts = np.array([self.xz(p) for p in rg["points_uv"]], dtype=float)
            ext = float(rg.get("extend_frac", 0.15))
            if ext > 0 and len(pts) >= 2:   # carry the ridge past both ends so its silhouette leaves the frame
                L_tot = float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))
                d0 = (pts[0] - pts[1]) / (np.linalg.norm(pts[0] - pts[1]) or 1)
                d1 = (pts[-1] - pts[-2]) / (np.linalg.norm(pts[-1] - pts[-2]) or 1)
                pts = np.vstack([pts[0] + d0 * ext * L_tot, pts, pts[-1] + d1 * ext * L_tot])
            peak_y = float(rg["peak_y_m"]) if "peak_y_m" in rg else (top_y + float(rg.get("peak_rise_m", 25.0)))
            self.ridges.append({
                "id": rg["id"],
                "pts": pts,
                "peak_y": peak_y,
                "width_m": float(rg.get("width_m", 55.0)),
                "end_ratio": float(rg.get("end_ratio", 0.38)),
                "color": rg.get("color", "#6b7854"),
                "crest_color": rg.get("crest_color", ""),
                "crest_noise_m": float(rg.get("crest_noise_m", 0.0)),
                "spur_m": float(rg.get("spur_m", float(rg.get("crest_noise_m", 0.0)) * 0.9)),
                "peak_at": float(rg.get("peak_at", 0.5)),
                "end_taper": float(rg.get("end_taper", 0.32)),
                "layers": int(rg.get("layers", 1)),
                "haze": rg.get("haze"),
                "seed": float(len(self.ridges) * 1.7 + 0.3),
                "provenance": rg.get("provenance", ""),
            })

    @staticmethod
    def terrace_y(t, z):
        """Surface height of terrace t at depth z (tilted plane for hillside terraces, flat otherwise)."""
        if not t.get("hillside"):
            return t["y"]
        span = max(t["z_front"] - t["z_back"], 1e-6)
        k = min(max((t["z_front"] - z) / span, 0.0), 1.0)      # 0 at the front edge, 1 at the back edge
        return t["y_front"] + (t["y"] - t["y_front"]) * k

    def ground(self, x, z):
        """Top walkable surface of terraces at (x, z); -inf if outside all terraces."""
        h = -math.inf
        for t in self.terraces:
            if t["path"].contains_point((x, z)):
                h = max(h, self.terrace_y(t, z))
        return h

    def ground_or0(self, x, z):
        h = self.ground(x, z)
        return 0.0 if h == -math.inf else h

    def terrace_at(self, x, z):
        best = None
        for t in self.terraces:
            if t["path"].contains_point((x, z)):
                if best is None or t["y"] > best["y"]:
                    best = t
        return best["id"] if best else None

    # ---------- streets & parabolic bridges ----------
    def resolve_streets(self):
        self.streets = []
        for s in self.spec["streets"]:
            pts = np.array([self.xz(p) for p in s["points_uv"]], dtype=float)
            seg = np.diff(pts, axis=0)
            lens = np.linalg.norm(seg, axis=1)
            total = float(lens.sum())
            n = max(2, int(total / 0.5) + 1)
            cum = np.concatenate([[0], np.cumsum(lens)])
            ss = np.linspace(0, total, n)
            samp = np.array([np.interp(ss, cum, pts[:, 0]), np.interp(ss, cum, pts[:, 1])]).T
            tan = np.gradient(samp, axis=0)
            tan /= np.linalg.norm(tan, axis=1, keepdims=True) + 1e-9
            width_m = float(s.get("width_m", 3.0))
            nrm = np.stack([-tan[:, 1], tan[:, 0]], 1) * width_m * 0.5
            raw_g = np.array([self.ground_or0(*p) for p in samp], dtype=float)
            kind = s.get("kind", "street")
            if kind == "bridge":
                # Bridge spans from bank ground at start to bank ground at end without clamping mid-span to water bed
                y0_g = float(self.ground_or0(*samp[0]))
                y1_g = float(self.ground_or0(*samp[-1]))
                t_lin = ss / max(total, 1e-6)
                h = (1.0 - t_lin) * y0_g + t_lin * y1_g
            else:
                h = np.array([max(self.ground_or0(*p), self.ground_or0(*(p + q)), self.ground_or0(*(p - q))) for p, q in zip(samp, nrm)])
                k = 0 if RULES_OFF else (3 if kind == "stair" else 2)   # dilate ~1 m (stairs ~1.5 m) so ramps top out before a retaining-wall edge
                h = np.array([h[max(0, i - k):i + k + 1].max() for i in range(len(h))])
            self.streets.append({
                "id": s["id"],
                "kind": kind,
                "width": width_m,
                "pts": samp,
                "s": ss,
                "y": h.copy(),
                "ground": h,
                "raw_ground": raw_g,
                "arch_rise_m": float(s.get("arch_rise_m", 1.6)),
                **({"deck_profile": s["deck_profile"]} if s.get("deck_profile") in DECK_PROFILES else {}),
                "bridge_style": s.get("bridge_style", "stone_arch"),
                "deck_color": s.get("deck_color", ""),
                "railing_color": s.get("railing_color", ""),
                "provenance": s.get("provenance", ""),
                **{k: float(s[k]) for k in BRIDGE_KEYS if k in s},
                **{k: s[k] for k in ("vista_target", "role") if k in s},
            })
        tol = JOIN_TOL_UV * max(self.W, self.D)
        links = []
        for a, A in enumerate(self.streets):
            for b, B in enumerate(self.streets):
                if b <= a:
                    continue
                for ia in (0, len(A["pts"]) - 1):
                    d = np.linalg.norm(B["pts"] - A["pts"][ia], axis=1)
                    ib = int(d.argmin())
                    if d[ib] < tol:
                        links.append((a, ia, b, ib))
                for ib in (0, len(B["pts"]) - 1):
                    d = np.linalg.norm(A["pts"] - B["pts"][ib], axis=1)
                    ia = int(d.argmin())
                    if d[ia] < tol:
                        links.append((a, ia, b, ib))
        linked_end = {(a, ia) for a, ia, _, _ in links} | {(b, ib) for _, _, b, ib in links}
        for _ in range(8):
            floors = [st["ground"].copy() for st in self.streets]
            for a, ia, b, ib in links:
                m = max(self.streets[a]["y"][ia], self.streets[b]["y"][ib])
                for k_, i_ in ((a, ia), (b, ib)):
                    st_ = self.streets[k_]
                    near = np.abs(st_["s"] - st_["s"][i_]) <= 1.5
                    floors[k_][near] = np.maximum(floors[k_][near], m)
            for k, st in enumerate(self.streets):
                if st["kind"] == "bridge":
                    total_l = max(float(st["s"][-1]), 1e-6)
                    t_arr = st["s"] / total_l
                    y0, y1 = float(floors[k][0]), float(floors[k][-1])
                    prof = DECK_PROFILES.get(st.get("deck_profile", ""))
                    if prof:
                        st["bridge_style"] = prof["structure"]
                        st["rail_h_m"] = prof["rail_h_m"]
                        rise = prof["rise_ratio"] * total_l
                    else:
                        rise = min(float(st["arch_rise_m"]), total_l * 0.18)
                    st["y"] = (1.0 - t_arr) * y0 + t_arr * y1 + rise * 4.0 * t_arr * (1.0 - t_arr)
                else:
                    g = STAIR_GRADE if st["kind"] == "stair" else RAMP_GRADE
                    st["y"] = floors[k].copy() if RULES_OFF else self.envelope(st["s"], floors[k], g)
        for k, st in enumerate(self.streets):
            if st["kind"] == "bridge":
                continue
            ends = [i for i in (0, len(st["pts"]) - 1) if (k, i) not in linked_end]
            entry = max([st["y"][i] - st["ground"][i] for i in ends] or [0.0])
            if entry > 0.35 and st["kind"] != "stair" and not RULES_OFF:
                self.autofix.append(f"{st['id']}：{st['kind']} 坡度不够爬升（入口悬空 {entry:.1f} m），自动改为台阶")
                st["kind"] = "stair"
                st["y"] = self.envelope(st["s"], st["ground"], STAIR_GRADE)
                entry = max([st["y"][i] - st["ground"][i] for i in ends] or [0.0])
            if entry > 0.35:
                self.errors.append(f"{st['id']}：路太短、高差太大，入口仍悬空 {entry:.1f} m")
        for a, ia, b, ib in links:
            dy = abs(self.streets[a]["y"][ia] - self.streets[b]["y"][ib])
            if dy > 0.3:
                self.warnings.append(f"{self.streets[a]['id']} 与 {self.streets[b]['id']} 交接处高差 {dy:.1f} m")
        self.passes.append(f"{len(self.streets)} 条街/梯/桥，{len(links)} 处交接")

    def cap_void_stairs(self):
        """A stair whose midpoints fall inside an unbuilt zone (foreground_void / garden / orchard) is a narrow path:
        width is capped at 2.0 m so wide, straight stair blocks never show in the painting's unbuilt foreground."""
        if RULES_OFF:
            return
        voids = [nb for nb in self.no_build_zones if nb["kind"] in ("foreground_void", "garden", "orchard")]
        for st in self.streets:
            if st["kind"] != "stair" or st["width"] <= 2.0 or not voids:
                continue
            mids = (st["pts"][:-1] + st["pts"][1:]) / 2
            if any(nb["path"].contains_point(m) for nb in voids for m in mids):
                self.autofix.append(f"{st['id']}: stair inside an unbuilt zone, width {st['width']} -> 2.0 m (narrow path rule)")
                st["width"] = 2.0

    @staticmethod
    def envelope(s, h, g):
        """Lowest profile >= h with slope <= g (slope-limited upper envelope)."""
        y = h.copy()
        for i in range(1, len(y)):
            y[i] = max(y[i], y[i - 1] - g * (s[i] - s[i - 1]))
        for i in range(len(y) - 2, -1, -1):
            y[i] = max(y[i], y[i + 1] - g * (s[i + 1] - s[i]))
        return y

    def street_height_at(self, x, z):
        best = None
        for st in self.streets:
            d = np.linalg.norm(st["pts"] - np.array([x, z]), axis=1)
            i = int(d.argmin())
            if d[i] <= st["width"] * 0.5 + 0.3:
                best = st["y"][i] if best is None else max(best, st["y"][i])
        return best

    def walk_height(self, x, z):
        sh = self.street_height_at(x, z)
        g = self.ground_or0(x, z)
        return g if sh is None else max(g, sh)

    # ---------- geometry & 3D sightline checks ----------
    @staticmethod
    def box_corners(center, yaw, w, d):
        c, s = math.cos(yaw), math.sin(yaw)
        return [
            np.array(center) + np.array([c * a - s * b, s * a + c * b])
            for a, b in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))
        ]

    @staticmethod
    def roof_rise_m(w, d, roof, pitch_deg, ridge_along_w):
        if roof == "flat":
            return 0.0
        pitch = math.radians(float(pitch_deg))
        if roof == "pyramid":
            return w * 0.5 * math.tan(pitch)
        half_span = (d if ridge_along_w else w) * 0.5
        if roof == "mono":
            return half_span * 2.0 * math.tan(pitch)
        return half_span * math.tan(pitch)

    def in_no_build(self, center, yaw, w, d):
        """2D ground exclusion check (sightline_cone does NOT clear ground footprints)."""
        if RULES_OFF:
            return False
        pts = self.box_corners(center, yaw, w, d) + [np.array(center)]
        for nb in self.no_build_zones:
            if nb["kind"] == "sightline_cone":
                continue
            for p in pts:
                if nb["path"].contains_point(p):
                    return True
        for wt in self.water:
            for p in pts:
                if wt["path"].contains_point(p):
                    return True
        return False

    def _sightline_endpoints(self, nb):
        if nb.get("from_uv") is not None:
            ox, oz = self.xz(nb["from_uv"])
            if nb.get("from_eye_m") is not None:
                oy = self.walk_height(ox, oz) + float(nb["from_eye_m"])
            elif self.camera.get("eye"):
                oy = float(self.camera["eye"][1])
            else:
                oy = self.walk_height(ox, oz) + float(self.spec.get("camera", {}).get("guess", {}).get("eye_rise_m", 2.0))
        elif self.camera.get("eye"):
            ox, oy, oz = [float(v) for v in self.camera["eye"]]
        else:
            guess = self.spec.get("camera", {}).get("guess", {})
            ox, oz = self.xz(guess.get("from_uv", [0.5, 1.05]))
            oy = self.walk_height(ox, oz) + float(guess.get("eye_rise_m", 2.0))

        target_id = nb.get("to_landmark")
        lm = next((l for l in self.landmarks if l["id"] == target_id), None)
        if lm is None and self.landmarks:
            lm = self.landmarks[0]
        if lm is None:
            return np.array([ox, oy, oz]), np.array([0.0, oy + 25.0, 0.0])

        tx, tz = float(lm["c"][0]), float(lm["c"][1])
        if nb.get("target_y_offset_m") is not None:
            ty = float(lm["base"]) + float(nb["target_y_offset_m"])
        else:
            # Protect the upper visible_top_ratio (default 65%) of the landmark height
            vis_ratio = float(nb.get("visible_top_ratio", 0.65))
            ty = float(lm["base"]) + (1.0 - vis_ratio) * float(lm["h"])
        return np.array([ox, oy, oz]), np.array([tx, ty, tz])

    def sightline_cap_at(self, x, z):
        """Max allowed roof/tree top elevation at (x, z) across active sightline_cone zones; +inf if unconstrained."""
        cap = math.inf
        pt = np.array([x, z], dtype=float)
        for nb in self.no_build_zones:
            if nb["kind"] != "sightline_cone":
                continue
            if not nb["path"].contains_point(pt):
                continue
            O, T = self._sightline_endpoints(nb)
            ab = np.array([T[0] - O[0], T[2] - O[2]], dtype=float)
            ab_len2 = float(ab @ ab)
            if ab_len2 < 1e-6:
                continue
            t = float(np.clip(((pt - np.array([O[0], O[2]])) @ ab) / ab_len2, 0.0, 1.0))
            y_sight = float(O[1]) + t * float(T[1] - O[1])
            cap = min(cap, y_sight - float(nb.get("margin_m", 2.5)))
        return cap

    def clears_streets(self, center, yaw, w, d, own=None):
        if RULES_OFF:
            return True
        c, s = math.cos(yaw), math.sin(yaw)
        probe = []
        for a in (-0.5, 0, 0.5):
            for b in (-0.5, 0, 0.5):
                probe.append(center + np.array([c * a * w - s * b * d, s * a * w + c * b * d]))
        for st in self.streets:
            need = st["width"] * 0.5 + (0.0 if st["id"] == own else 0.75)
            for p in probe:
                if np.linalg.norm(st["pts"] - p, axis=1).min() < need - 0.05:
                    return False
        return True

    @staticmethod
    def sat_overlap(p, q, margin=0.0):
        for poly in (p, q):
            for i in range(len(poly)):
                ax, az = poly[i]
                bx, bz = poly[(i + 1) % len(poly)]
                nx, nz = az - bz, bx - ax
                ln = math.hypot(nx, nz) or 1.0
                nx, nz = nx / ln, nz / ln
                pa = [x * nx + z * nz for x, z in p]
                qa = [x * nx + z * nz for x, z in q]
                if max(pa) + margin <= min(qa) or max(qa) + margin <= min(pa):
                    return False
        return True

    def free(self, center, yaw, w, d, placed, own_row_rule=None, same_row_tol=-0.36):
        if RULES_OFF:
            return True
        p = self.box_corners(center, yaw, w, d)
        for b in placed:
            if abs(center[0] - b["c"][0]) > (w + b["w"] + d + b["d"]) * 0.65:
                continue
            # Adjacent row houses in the same rule share/interlock party walls along curved or staggered contours
            tol = same_row_tol if (own_row_rule and b.get("rule") == own_row_rule) else -0.06
            if self.sat_overlap(p, self.box_corners(b["c"], b["yaw"], b["w"], b["d"]), margin=tol):
                return False
        for lm in self.landmarks:
            parts = lm.get("parts") or [lm]
            for pr in parts:
                if abs(center[0] - pr["c"][0]) > (w + pr["w"] + d + pr["d"]) * 0.65:
                    continue
                if self.sat_overlap(p, self.box_corners(pr["c"], pr["yaw"], pr["w"], pr["d"]), margin=0.25):
                    return False
        return True

    # ---------- landmarks (surface-mated parts[] + legacy compat) ----------
    @classmethod
    def _part_apex_y(cls, pr):
        y1 = float(pr["base"]) + float(pr["h"])
        shape = pr.get("shape", "box")
        if shape == "open_belfry":
            return y1 + float(pr["w"]) * 0.625
        if shape in ("arcade", "chimney", "spire"):
            return y1                       # a spire's height is its own size_m[2]
        if shape == "pagoda":
            return y1 + float(pr["w"]) * 0.30 + 0.9   # top roof + finial
        if shape == "stepped_gable":
            ns = max(2, min(4, int(pr.get("steps", 3))))
            return y1 + cls.roof_rise_m(float(pr["w"]) / ns, float(pr["d"]), "gable", float(pr.get("pitch", 22)), False)
        return y1 + cls.roof_rise_m(float(pr["w"]), float(pr["d"]), pr.get("roof", "flat"), float(pr.get("pitch", 22)), bool(pr.get("ridge_along_w", True)))

    def resolve_landmarks(self):
        self.landmarks = []
        ter = {t["id"]: t for t in self.terraces}
        for lm in self.spec.get("landmarks", []):
            c = self.xz(lm["at_uv"])
            base = ter[lm["on"]]["y"] if lm.get("on") in ter else self.ground_or0(*c)
            if lm.get("on") in ter and not ter[lm["on"]]["path"].contains_point(c):
                self.warnings.append(f"{lm['id']}：中心不在所属台地 {lm['on']} 内")
            w, d = lm.get("footprint_m", [12, 20])
            yaw = math.radians(lm.get("rotation_deg", 0))
            cy, sy = math.cos(yaw), math.sin(yaw)
            out = {
                "id": lm["id"], "type": lm.get("type", "other"),
                "c": [float(c[0]), float(c[1])], "base": base,
                "w": w, "d": d, "foot": base - 2.2,
                "pitch": float(lm.get("roof_pitch_deg", 28)), "ridge_along_w": True,
                "h": float(lm.get("height_m", 12)), "yaw": yaw,
                "roof": lm.get("roof", "gable"),
                "wall": lm.get("wall_color", "#d9c08a"),
                "roof_color": lm.get("roof_color", "#b8643c"),
                "plinth_color": lm.get("plinth_color", self.spec.get("palette", {}).get("retaining_wall", "#9e8d68")),
                "r": math.hypot(w, d) * 0.5,
                "provenance": lm.get("provenance", ""),
                "anchors": lm.get("anchors", []),
            }

            if lm.get("parts"):
                resolved = {}
                parts_out = []
                for p in lm["parts"]:
                    pid = p["id"]
                    pw, pd, ph = [float(v) for v in p.get("size_m", [6, 6, 6])]
                    parent_id = p.get("attach_to")
                    face = p.get("on_face", "center")
                    align = p.get("align", "flush_bottom")
                    off = [float(v) for v in p.get("offset_m", [0, 0, 0])]
                    if parent_id and parent_id in resolved:
                        par = resolved[parent_id]
                        px, py0, pz = par["lx"], par["ly0"], par["lz"]
                        par_w, par_d, par_h = par["w"], par["d"], par["h"]
                        if face == "east":
                            lx, lz = px + par_w * 0.5 + pw * 0.5, pz
                        elif face == "west":
                            lx, lz = px - par_w * 0.5 - pw * 0.5, pz
                        elif face == "north":
                            lx, lz = px, pz - par_d * 0.5 - pd * 0.5
                        elif face == "south":
                            lx, lz = px, pz + par_d * 0.5 + pd * 0.5
                        else:
                            lx, lz = px, pz

                        if face == "top":
                            ly0 = py0 + par_h
                        elif align == "flush_top":
                            ly0 = py0 + par_h - ph
                        elif align == "center":
                            ly0 = py0 + (par_h - ph) * 0.5
                        else:
                            ly0 = py0
                    else:
                        lx, ly0, lz = 0.0, 0.0, 0.0

                    lx += off[0]
                    ly0 += off[1]
                    lz += off[2]
                    resolved[pid] = {"lx": lx, "ly0": ly0, "lz": lz, "w": pw, "d": pd, "h": ph}

                    wc = c + np.array([cy * lx - sy * lz, sy * lx + cy * lz])
                    part_base = base + ly0
                    corners = self.box_corners(wc, yaw, pw, pd)
                    hs = [self.walk_height(*pt) for pt in corners] + [self.walk_height(*wc)]
                    foot = min(float(min(hs)) - 2.2, part_base - 0.5)
                    if ly0 > 0.5:
                        # a part standing on another part (on_face top / raised offset) has no plinth: a plinth down
                        # to the ground would run through its parent's walls (coplanar duplicate faces, UV overlap)
                        foot = part_base
                    shape = p.get("shape", "box")
                    default_roof = p.get("roof")
                    if default_roof is None:
                        default_roof = shape if shape in ("gable", "hip", "pyramid", "mono") else ("gable" if shape == "stepped_gable" else "flat")
                    p_dict = {
                        "id": f"{lm['id']}.{pid}",
                        "part_id": pid,
                        "shape": shape,
                        "c": [round(float(wc[0]), 3), round(float(wc[1]), 3)],
                        "yaw": yaw,
                        "w": pw, "d": pd, "h": ph,
                        "base": round(float(part_base), 3),
                        "foot": round(float(foot), 3),
                        "roof": default_roof,
                        "pitch": float(p.get("roof_pitch_deg", out["pitch"])),
                        "ridge_along_w": bool(p.get("ridge_along_w", True)),
                        "wall": p.get("wall_color", out["wall"]),
                        "roof_color": p.get("roof_color", out["roof_color"]),
                        "plinth_color": p.get("plinth_color", out["plinth_color"]),
                        "buttresses": int(p.get("buttresses", 0)),
                        "arch_door": bool(p.get("arch_door", False)),
                        "windows": int(p.get("windows", 0)),
                        **{k: p[k] for k in ("steps", "step_drop", "step_dir", "lantern_color", "tiers") if k in p},
                    }
                    p_dict["apex_y"] = round(self._part_apex_y(p_dict), 3)
                    parts_out.append(p_dict)
                out["parts"] = parts_out
                out["parts_map"] = {p["part_id"]: p for p in parts_out}
                max_top = max(p["apex_y"] for p in parts_out)
                out["apex_y"] = round(max_top, 3)
                out["h"] = round(max_top - base, 3)
            elif lm.get("tower"):
                tw = lm["tower"]
                off = np.array(tw.get("offset_m", [0, 0]), dtype=float)
                tc = c + np.array([cy * off[0] - sy * off[1], sy * off[0] + cy * off[1]])
                out["tower"] = {
                    "c": [float(tc[0]), float(tc[1])], "w": float(tw.get("w_m", 4)),
                    "h": float(tw.get("h_m", 22)), "cap": tw.get("cap", "pyramid"),
                }
                out["apex_y"] = round(base + float(tw.get("h_m", 22)) + float(tw.get("w_m", 4)) * 0.5, 3)
            else:
                out["apex_y"] = round(base + out["h"] + self.roof_rise_m(w, d, out["roof"], out["pitch"], True), 3)
            self.landmarks.append(out)
        self.passes.append(f"{len(self.landmarks)} 个地标")

    # ---------- buildings ----------
    def make_building(self, rule, idx, center, yaw, w, d, front_face=0, sight_cap=math.inf):
        s_lo, s_hi = rule.get("storeys", [2, 3])
        storeys = self.rng.randint(int(s_lo), int(s_hi))
        storey_h = float(rule.get("storey_h_m", 3.0))
        corners = self.box_corners(center, yaw, w, d)
        hs = [self.walk_height(*p) for p in corners] + [self.walk_height(*center)]
        base = float(np.median(hs))
        foot = base if RULES_OFF else float(min(hs)) - PLINTH_EMBED_M   # plinth: walls run 2 m below the lowest corner
        ridge = rule.get("ridge", "parallel")
        ridge_along_w = ridge == "parallel"
        roof = rule.get("roof", "hip")
        pitch = float(rule.get("roof_pitch_deg", 22))
        r_rise = self.roof_rise_m(w, d, roof, pitch, ridge_along_w)

        if sight_cap < math.inf:
            while storeys > 1 and (base + storeys * storey_h + r_rise) > sight_cap:
                storeys -= 1
            if (base + storeys * storey_h + r_rise) > sight_cap:
                return None

        h = storeys * storey_h
        pick = lambda key, default: self.rng.choice(rule.get(key) or [default])
        plinth = rule.get("plinth_color") or self.spec.get("palette", {}).get("retaining_wall", "#9e8d68")
        chim_prob = float(rule.get("chimney_prob", 0.28 if roof in ("gable", "hip") else 0.0))
        return {
            "id": f"B_{rule['id']}_{idx:02d}",
            "rule": rule["id"],
            "c": [float(center[0]), float(center[1])],
            "yaw": yaw,
            "w": w, "d": d,
            "base": base,
            "foot": foot - 2.2,
            "h": h,
            "roof": roof,
            "pitch": pitch,
            "ridge_along_w": ridge_along_w,
            "front_face": int(front_face),
            "eave_m": min(0.7, max(0.3, float(rule.get("eave_m", 0.45)))),
            "plinth": rule.get("plinth", "auto"),
            "plinth_h_m": float(rule.get("plinth_h_m", 0.0 if rule.get("plinth") == "none" else 0.4)),
            "opening_depth_m": min(0.25, max(0.0, float(rule.get("opening_depth_m", 0.0)))),
            "opening_frame": rule.get("opening_frame", "none"),
            **({"tissue": rule["tissue"]} if rule.get("tissue") else {}),
            **{k: float(rule[k]) for k in ("shell_thickness_m", "hip_ratio", "camber", "roof_jitter") if k in rule},
            "ground_interface": rule.get("ground_interface", "wall"),
            "chimney": bool(self.rng.random() < chim_prob),
            "wall": pick("wall_colors", "#d8c39a"),
            "roof_color": pick("roof_colors", "#b8643c"),
            "plinth_color": plinth,
            "r": math.hypot(w, d) * 0.5 * 0.85,
            "provenance": rule.get("provenance", ""),
        }

    def resolve_buildings(self):
        self.buildings = []
        self.rule_diagnostics = []
        sid = {st["id"]: st for st in self.streets}
        for rule in self.spec.get("building_rules", []):
            # one random stream per group, seeded by its id: editing one group never moves the houses of another
            # (stable B_<rule>_<nn> ids across Patch edits)
            self.rng = random.Random(f"rule:{rule['id']}")
            n0 = len(self.buildings)
            idx = 0
            rej_nb, rej_st, rej_ov = 0, 0, 0
            if rule["rule"] == "row":
                st = sid.get(rule["along"])
                if st is None:
                    self.errors.append(f"{rule['id']}：沿街 {rule['along']} 不存在")
                    continue
                sides = [1, -1] if rule.get("side") == "both" else ([1] if rule.get("side", "left") == "left" else [-1])
                total = st["s"][-1]
                gap_range = rule.get("gap_m")
                gap_prob = float(rule.get("gap_prob", 0.0 if gap_range is not None else 0.05))
                offset_rad = math.radians(max(-18.0, min(18.0, float(rule.get("ridge_offset_deg", 0.0)))))
                yaw_jit_rad = math.radians(max(0.0, min(22.0, float(rule.get("yaw_jitter_deg", 3.5)))))
                sb_jit_m = max(0.0, min(3.5, float(rule.get("setback_jitter_m", 0.35))))
                same_row_tol = -min(1.65, 0.42 + math.sin(yaw_jit_rad) * 5.2 + sb_jit_m * 0.45)
                # contour-following stagger: setback swells and shrinks along the street (wavelength 12-24 m) and the
                # row breaks into clumps of 2-5 houses, so rows never read as equidistant rectangles from above
                stagger_m = max(0.0, min(4.0, float(rule.get("stagger_m", 0.0))))
                brk = rule.get("break_every")
                brk_gap = rule.get("break_gap_m", [2.5, 5.5])
                h_jit = max(0.0, min(3.0, float(rule.get("height_jitter_m", 0.0))))
                if h_jit > 0.0:
                    same_row_tol = -1.65
                for side in sides:
                    t = 0.5
                    wave_l = self.rng.uniform(12.0, 24.0)
                    wave_p = self.rng.uniform(0.0, 6.283)
                    run_left = self.rng.randint(int(brk[0]), int(brk[1])) if brk else 10 ** 6
                    front_face = 0 if side == 1 else 2
                    while t < total - 1.0:
                        w = self.rng.uniform(*rule.get("bay_m", [5, 8]))
                        d = self.rng.uniform(*rule.get("depth_m", [7, 10]))
                        mid = min(t + w / 2, total)
                        p = np.array([np.interp(mid, st["s"], st["pts"][:, 0]), np.interp(mid, st["s"], st["pts"][:, 1])])
                        p2 = np.array([np.interp(min(mid + 0.8, total), st["s"], st["pts"][:, 0]),
                                       np.interp(min(mid + 0.8, total), st["s"], st["pts"][:, 1])])
                        p1 = np.array([np.interp(max(mid - 0.8, 0), st["s"], st["pts"][:, 0]),
                                       np.interp(max(mid - 0.8, 0), st["s"], st["pts"][:, 1])])
                        tan = p2 - p1
                        tan = tan / (np.linalg.norm(tan) + 1e-9)
                        normal = np.array([-tan[1], tan[0]]) * side
                        street_yaw = math.atan2(tan[1], tan[0])
                        dyaw = self.rng.uniform(-yaw_jit_rad, yaw_jit_rad)
                        dsb = self.rng.uniform(0.0, sb_jit_m) if sb_jit_m > 0.0 else 0.0
                        if stagger_m > 0.0:
                            dsb += stagger_m * (0.5 + 0.5 * math.sin(mid * 6.283 / wave_l + wave_p)) + self.rng.uniform(-0.25, 0.25) * stagger_m
                        yaw = street_yaw + offset_rad + dyaw
                        extra = abs(math.sin(offset_rad + dyaw)) * (w * 0.25)
                        setback = max(float(rule.get("setback_m", 0.0)) + dsb, 0.08)
                        center = p + normal * (st["width"] * 0.5 + setback + d * 0.5 + extra)
                        step_gap = self.rng.uniform(*gap_range) if gap_range is not None else 0.05
                        run_left -= 1
                        if run_left <= 0 and brk:
                            step_gap += self.rng.uniform(*brk_gap)
                            run_left = self.rng.randint(int(brk[0]), int(brk[1]))
                        t += w + step_gap
                        if self.rng.random() < gap_prob:
                            continue
                        if self.in_no_build(center, yaw, w, d):
                            rej_nb += 1
                            continue
                        if not self.clears_streets(center, yaw, w, d, own=st["id"]):
                            rej_st += 1
                            continue
                        if not self.free(center, yaw, w, d, self.buildings, own_row_rule=rule["id"], same_row_tol=same_row_tol):
                            rej_ov += 1
                            continue
                        b_obj = self.make_building(rule, idx, center, yaw, w, d, front_face, self.sightline_cap_at(*center))
                        if b_obj is None:
                            rej_nb += 1
                            continue
                        if h_jit > 0.0:
                            b_obj["h"] = round(max(2.6, float(b_obj["h"]) + self.rng.uniform(-h_jit, h_jit)), 3)
                        self.buildings.append(b_obj)
                        idx += 1
            elif rule["rule"] == "cluster":
                zone_path = None
                if rule.get("zone_uv"):
                    zone_poly = np.array([self.xz(p) for p in rule["zone_uv"]], dtype=float)
                    zone_path = MPath(zone_poly)
                    lo, hi = zone_poly.min(0), zone_poly.max(0)
                    ter = next((t for t in self.terraces if t["id"] == rule.get("on_terrace")), None)
                else:
                    ter = next((t for t in self.terraces if t["id"] == rule["on_terrace"]), None)
                    if ter is None:
                        self.errors.append(f"{rule['id']}：台地 {rule.get('on_terrace')} 不存在")
                        continue
                    zone_path = ter["path"]
                    lo, hi = ter["poly"].min(0), ter["poly"].max(0)
                want = int(rule.get("count", 5))
                tissue = rule.get("tissue")
                if tissue in ("contour_terrace", "perimeter_block", "scattered_cluster"):
                    zpoly = zone_poly if rule.get("zone_uv") else ter["poly"]
                    r_nb, r_st, r_ov, idx = self._place_tissue(rule, tissue, zpoly, zone_path, ter, want, idx)
                    rej_nb, rej_st, rej_ov = rej_nb + r_nb, rej_st + r_st, rej_ov + r_ov
                elif "ridge_dir_deg" in rule:
                    ang = math.radians(float(rule["ridge_dir_deg"]))
                    u_vec = np.array([math.cos(ang), math.sin(ang)])
                    v_vec = np.array([-math.sin(ang), math.cos(ang)])
                    origin = (lo + hi) * 0.5
                    span = float(np.linalg.norm(hi - lo)) * 0.72
                    bay_avg = sum(rule.get("bay_m", [5, 8])) * 0.5
                    dep_avg = sum(rule.get("depth_m", [6, 9])) * 0.5
                    gap_range = rule.get("gap_m", [0.2, 0.9])
                    step_u = bay_avg + sum(gap_range) * 0.5
                    step_v = dep_avg + 1.4
                    v_vals = np.arange(-span, span, step_v)
                    for row_i, vv in enumerate(v_vals):
                        u_shift = (row_i % 2) * step_u * 0.45
                        u_vals = np.arange(-span + u_shift, span, step_u)
                        for uu in u_vals:
                            if len(self.buildings) - n0 >= want:
                                break
                            p = origin + u_vec * (uu + self.rng.uniform(-0.45, 0.45)) + v_vec * (vv + self.rng.uniform(-0.35, 0.35))
                            if not zone_path.contains_point(p):
                                continue
                            if ter is not None and not rule.get("zone_uv") and self.ground(*p) > ter["y"] + 0.01:
                                continue
                            w = self.rng.uniform(*rule.get("bay_m", [5, 8]))
                            d = self.rng.uniform(*rule.get("depth_m", [6, 9]))
                            yaw = ang + self.rng.uniform(-0.05, 0.05)
                            if self.in_no_build(p, yaw, w, d):
                                rej_nb += 1
                                continue
                            if not self.clears_streets(p, yaw, w, d):
                                rej_st += 1
                                continue
                            if not self.free(p, yaw, w, d, self.buildings, own_row_rule=rule["id"]):
                                rej_ov += 1
                                continue
                            b_obj = self.make_building(rule, idx, p, yaw, w, d, 2, self.sightline_cap_at(*p))
                            if b_obj is None:
                                rej_nb += 1
                                continue
                            self.buildings.append(b_obj)
                            idx += 1
                else:
                    tries = 0
                    while len(self.buildings) - n0 < want and tries < want * 60:
                        tries += 1
                        p = np.array([self.rng.uniform(lo[0], hi[0]), self.rng.uniform(lo[1], hi[1])])
                        if not zone_path.contains_point(p):
                            continue
                        if ter is not None and not rule.get("zone_uv") and self.ground(*p) > ter["y"] + 0.01:
                            continue
                        w = self.rng.uniform(*rule.get("bay_m", [5, 8]))
                        d = self.rng.uniform(*rule.get("depth_m", [6, 9]))
                        yaw = self.rng.choice([0.0, math.pi / 2]) + self.rng.uniform(-0.15, 0.15)
                        if self.in_no_build(p, yaw, w, d):
                            rej_nb += 1
                            continue
                        if not self.clears_streets(p, yaw, w, d):
                            rej_st += 1
                            continue
                        if not self.free(p, yaw, w, d, self.buildings):
                            rej_ov += 1
                            continue
                        b_obj = self.make_building(rule, idx, p, yaw, w, d, 0, self.sightline_cap_at(*p))
                        if b_obj is None:
                            rej_nb += 1
                            continue
                        self.buildings.append(b_obj)
                        idx += 1
            got = len(self.buildings) - n0
            self.rule_diagnostics.append({"rule": rule["id"], "kind": rule["rule"], "count": got, "rej_no_build": rej_nb, "rej_street": rej_st, "rej_overlap": rej_ov})
            if got:
                self.passes.append(f"{rule['id']}（{rule['rule']}）生成 {got} 栋")
            else:
                self.warnings.append(f"{rule['id']}（{rule['rule']}）生成 0 栋（禁建/视锥拦截 {rej_nb} / 避街拦截 {rej_st} / 重叠拦截 {rej_ov}）")
        self.passes.append(f"共 {len(self.buildings)} 栋普通建筑")

    def _place_tissue(self, rule, tissue, zpoly, zone_path, ter, want, idx):
        """Zone tissues (urban morphology, painting-agnostic):
        contour_terrace  rows along the contour (ridge_dir_deg), each row offset, houses attached in short runs with
                         setback waves, height jitter and breaks: a staggered hillside figure-ground, never a grid;
        perimeter_block  continuous frontage around the zone edge facing out, empty courtyard inside (Nolli);
        scattered_cluster organic group around a node (node_uv, radius_m), free orientation, garden gaps."""
        rej = [0, 0, 0]
        n0 = len(self.buildings)
        bay, dep = rule.get("bay_m", [5, 8]), rule.get("depth_m", [6, 9])
        gap = rule.get("gap_m", [0.0, 0.3])
        yaw_j = math.radians(float(rule.get("yaw_jitter_deg", 6.0)))
        h_jit = float(rule.get("height_jitter_m", 0.0))
        sb_j = float(rule.get("setback_jitter_m", 0.6))
        stag = float(rule.get("stagger_m", 0.0))
        brk = rule.get("break_every")
        brk_gap = rule.get("break_gap_m", [2.0, 4.5])

        def place(p, yaw, w, d, tol=-0.3, pad=0.0):
            nonlocal idx
            if len(self.buildings) - n0 >= want or not zone_path.contains_point(p):
                return False
            if self.in_no_build(p, yaw, w, d):
                rej[0] += 1; return False
            if not self.clears_streets(p, yaw, w, d):
                rej[1] += 1; return False
            if not self.free(p, yaw, w + pad, d + pad, self.buildings, own_row_rule=rule["id"], same_row_tol=tol):
                rej[2] += 1; return False
            b = self.make_building(rule, idx, p, yaw, w, d, 0, self.sightline_cap_at(*p))
            if b is None:
                rej[0] += 1; return False
            if h_jit > 0:
                b["h"] = round(max(2.6, float(b["h"]) + self.rng.uniform(-h_jit, h_jit)), 3)
            self.buildings.append(b)
            idx += 1
            return True

        lo, hi = zpoly.min(0), zpoly.max(0)
        if tissue == "contour_terrace":
            ang = math.radians(float(rule.get("ridge_dir_deg", 0.0)))
            u_vec, v_vec = np.array([math.cos(ang), math.sin(ang)]), np.array([-math.sin(ang), math.cos(ang)])
            origin = (lo + hi) * 0.5
            span = float(np.linalg.norm(hi - lo)) * 0.6
            row_gap = 0.5 + 0.5 * float(rule.get("row_step_m", 1.6))
            vv = -span
            while vv < span and len(self.buildings) - n0 < want:
                d_row = self.rng.uniform(*dep)
                uu = -span + self.rng.uniform(0.0, sum(bay) * 0.5)
                run_left = self.rng.randint(int(brk[0]), int(brk[1])) if brk else 10 ** 6
                wave_l, wave_p = self.rng.uniform(12.0, 24.0), self.rng.uniform(0, 6.283)
                while uu < span:
                    w = self.rng.uniform(*bay)
                    d = d_row * self.rng.uniform(0.9, 1.08)
                    off = stag * 0.5 * math.sin(uu * 6.283 / wave_l + wave_p) + self.rng.uniform(-sb_j, sb_j) * 0.5
                    p = origin + u_vec * (uu + w * 0.5) + v_vec * (vv + d_row * 0.5 + off)
                    place(p, ang + self.rng.uniform(-yaw_j, yaw_j), w, d)
                    uu += w + self.rng.uniform(*gap)
                    run_left -= 1
                    if run_left <= 0 and brk:
                        uu += self.rng.uniform(*brk_gap)
                        run_left = self.rng.randint(int(brk[0]), int(brk[1]))
                vv += d_row + row_gap + self.rng.uniform(0.0, 0.8)
        elif tissue == "perimeter_block":
            poly = zpoly
            area2 = sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))
            sgn = 1.0 if area2 > 0 else -1.0
            sb = float(rule.get("setback_m", 0.2))
            for i in range(len(poly)):
                a, b = poly[i - 1], poly[i]
                L = float(np.linalg.norm(b - a))
                if L < 4.0:
                    continue
                tan = (b - a) / L
                n_in = np.array([-tan[1], tan[0]]) * sgn
                yaw = math.atan2(tan[1], tan[0])
                if np.dot(np.array([-math.sin(yaw), math.cos(yaw)]), n_in) < 0:
                    yaw += math.pi
                t = float(dep[0]) * 0.6
                while t < L - 1.0:
                    w = self.rng.uniform(*bay)
                    d = self.rng.uniform(*dep)
                    if t + w > L - float(dep[0]) * 0.4:
                        break
                    p = a + tan * (t + w * 0.5) + n_in * (sb + d * 0.5 + self.rng.uniform(0, sb_j))
                    place(p, yaw + self.rng.uniform(-yaw_j, yaw_j), w, d, tol=-0.45)
                    t += w + self.rng.uniform(*gap)
        else:   # scattered_cluster
            node = self.xz(rule["node_uv"]) if rule.get("node_uv") else (lo + hi) * 0.5
            R = float(rule.get("radius_m", 0.5 * min(*(hi - lo))))
            base_ang = math.radians(float(rule.get("ridge_dir_deg", 0.0)))
            pad = float(gap[0])
            tries = 0
            while len(self.buildings) - n0 < want and tries < want * 80:
                tries += 1
                r = min(R, abs(self.rng.gauss(0.0, R * 0.55)))
                th = self.rng.uniform(0, 6.283)
                p = node + np.array([math.cos(th), math.sin(th)]) * r
                yaw = base_ang + self.rng.choice([0.0, math.pi / 2]) + self.rng.uniform(-yaw_j, yaw_j)
                place(p, yaw, self.rng.uniform(*bay), self.rng.uniform(*dep), tol=-0.06, pad=pad)
        return rej[0], rej[1], rej[2], idx

    def check_enclosure(self):
        """Static townscape checks: D/H of primary streets measured on the built houses (D = facade-to-facade distance,
        H = eave height; Sitte / Ashihara comfortable band 0.8-2.0) and vista termination toward vista_target."""
        self.enclosure = []
        rows = {}
        for b in self.buildings:
            rows.setdefault(b["rule"], []).append(b)
        prim = [st for st in self.streets if st.get("role") == "primary"]
        if not prim and not any(st.get("role") for st in self.streets):
            lined = [st for st in self.streets if st["kind"] in ("street", "lane") and any(
                r.get("along") == st["id"] for r in self.spec.get("building_rules", []))]
            prim = sorted(lined, key=lambda st: -sum(len(rows.get(r["id"], [])) for r in self.spec.get("building_rules", [])
                                                     if r.get("along") == st["id"]))[:1]
        for st in prim:
            vals = []
            for i in range(0, len(st["pts"]), 4):
                p = st["pts"][i]
                j = min(i + 1, len(st["pts"]) - 1)
                tan = st["pts"][j] - st["pts"][max(i - 1, 0)]
                tan = tan / (np.linalg.norm(tan) + 1e-9)
                nrm = np.array([-tan[1], tan[0]])
                side = {1: [], -1: []}
                for b in self.buildings:
                    rel = np.array(b["c"]) - p
                    ax_w = np.array([math.cos(b["yaw"]), math.sin(b["yaw"])])
                    ax_d = np.array([-math.sin(b["yaw"]), math.cos(b["yaw"])])
                    ext = lambda v: abs(float(ax_w @ v)) * b["w"] * 0.5 + abs(float(ax_d @ v)) * b["d"] * 0.5
                    along = float(rel @ tan)
                    if abs(along) > ext(tan) + 0.5:
                        continue
                    across = float(rel @ nrm)
                    face = abs(across) - ext(nrm)
                    if 0.0 < face < st["width"] * 0.5 + 6.0:
                        side[1 if across > 0 else -1].append((face, b["h"]))
                if side[1] and side[-1]:
                    fl, fr = min(side[1]), min(side[-1])
                    vals.append((fl[0] + fr[0]) / (0.5 * (fl[1] + fr[1])))
            rec = {"street": st["id"], "samples": len(vals)}
            if not vals:
                self.warnings.append(f"{st['id']}: primary street has no two-sided street wall (D/H undefined)")
            else:
                dh = float(np.median(vals))
                rec["dh"] = round(dh, 2)
                msg = f"{st['id']}: primary street enclosure D/H {dh:.2f} (band {DH_RANGE[0]}-{DH_RANGE[1]}, {len(vals)} sections)"
                (self.passes if DH_RANGE[0] <= dh <= DH_RANGE[1] else self.warnings).append(msg)
            self.enclosure.append(rec)
        lms = {l["id"]: l for l in self.landmarks}
        for st in self.streets:
            tgt = st.get("vista_target")
            if not tgt:
                continue
            if tgt not in lms:
                self.warnings.append(f"{st['id']}: vista_target '{tgt}' is not a landmark"); continue
            end = st["pts"][-1]
            k = max(0, len(st["pts"]) - 17)
            d1 = end - st["pts"][k]
            d2 = np.array(lms[tgt]["c"]) - end
            ang = math.degrees(math.acos(max(-1.0, min(1.0, float(d1 @ d2) / ((np.linalg.norm(d1) * np.linalg.norm(d2)) or 1)))))
            (self.passes if ang <= 30 else self.warnings).append(
                f"{st['id']}: vista toward {tgt} {'framed' if ang <= 30 else 'NOT framed'} (street end heads {ang:.0f} deg off the landmark)")

    # ---------- vegetation ----------
    # ---------- hinterland completion (painting-agnostic) ----------
    HL_GRID_M = 2.0           # occupancy raster for the coverage measure
    HL_FRONT_PAD_M = 8.0      # land closer than front-row depth + this counts as the frontage itself
    HL_MIN_EMPTY_M2 = 6000.0  # trigger: at least this much unbuilt buildable land behind the frontage ...
    HL_MAX_COVER = 0.24       # ... and built coverage of that land below this (dense towns measure 0.26-0.58)
    HL_LAYERS = 3             # secondary block layers grown behind the front row
    HL_ALLEY_M = 3.2          # back-alley width between block layers / cross alleys
    HL_SKY_MARGIN = 0.006     # hinterland tops stay this fraction of the frame height below the existing skyline

    def _cam_params(self):
        c = self.camera
        return np.array([*c["eye"], c["yaw"], c["pitch"], c["fov"], c.get("cy_offset", 0.0)], float)

    def _obj_apex(self, b):
        if "apex_y" in b:
            return float(b["apex_y"])
        return float(b["base"]) + float(b["h"]) + self.roof_rise_m(float(b["w"]), float(b["d"]), b.get("roof", "flat"),
                                                                     float(b.get("pitch", 22)), bool(b.get("ridge_along_w", True)))

    def _proj_hull(self, b, top, scale):
        """projected outline (convex hull, painting px * scale) of a box from its foot to `top`; None if behind the eye"""
        from scipy.spatial import ConvexHull
        cs = self.box_corners(np.array(b["c"], float), float(b["yaw"]), float(b["w"]), float(b["d"]))
        X = np.array([[p[0], y, p[1]] for p in cs for y in (float(b.get("foot", b["base"])), top)])
        uv, zc = self.project(self._cam_params(), X, self.camera["size_px"])
        if (zc < 0.5).any():
            return None
        uv = uv * scale
        try:
            return uv[ConvexHull(uv).vertices]
        except Exception:
            return None

    def _hull_top_rows(self, hull, Wp, Hp):
        """{column: topmost row inside the hull} over the frame"""
        out = {}
        x0, x1 = max(0, int(np.floor(hull[:, 0].min()))), min(Wp - 1, int(np.ceil(hull[:, 0].max())))
        y0, y1 = max(0, int(hull[:, 1].min())), min(Hp - 1, int(hull[:, 1].max()) + 1)
        if x1 < x0 or y1 < y0:
            return out
        ys = np.arange(y0, y1 + 1)
        path = MPath(hull)
        for x in range(x0, x1 + 1):
            inside = path.contains_points(np.c_[np.full(len(ys), x + 0.5), ys + 0.5])
            if inside.any():
                out[x] = int(ys[inside.argmax()])
        return out

    def _skyline(self, objs, scale):
        """topmost occupied image row per column (painting px * scale) of the given objects; +inf = empty column"""
        Wp, Hp = [int(v * scale) for v in self.camera["size_px"]]
        sky = np.full(Wp, np.inf)
        for b in objs:
            hull = self._proj_hull(b, self._obj_apex(b), scale)
            if hull is None:
                continue
            for x, y in self._hull_top_rows(hull, Wp, Hp).items():
                sky[x] = min(sky[x], y)
        return sky

    def _below_skyline(self, b, top, sky, scale):
        """True when the box (foot..top) stays under the existing painting-view skyline, or is wholly out of frame"""
        hull = self._proj_hull(b, top, scale)
        if hull is None:
            return True                                   # behind the painter: not in the painting
        Wp, Hp = len(sky), int(self.camera["size_px"][1] * scale)
        m = self.HL_SKY_MARGIN * Hp
        for x, y in self._hull_top_rows(hull, Wp, Hp).items():
            if y < sky[x] + m:
                return False
        return True

    def _frontage_stats(self):
        """coverage of buildable land behind the painting-facing frontage (camera forward axis)"""
        c = self.camera
        if not c.get("eye") or not self.buildings:
            return None
        ex, _, ez = c["eye"]
        f = np.array([math.sin(c["yaw"]), -math.cos(c["yaw"])])
        g = self.HL_GRID_M
        xs = np.arange(-self.W / 2, self.W / 2, g) + g / 2
        zs = np.arange(-self.D / 2, self.D / 2, g) + g / 2
        X, Z = np.meshgrid(xs, zs)
        P = np.c_[X.ravel(), Z.ravel()]
        land = np.zeros(len(P), bool)
        for t in self.terraces:
            land |= t["path"].contains_points(P)
        for w in self.water:
            land &= ~w["path"].contains_points(P)
        for nb in self.no_build_zones:
            if nb["kind"] != "sightline_cone":
                land &= ~nb["path"].contains_points(P)
        for st in self.streets:
            dd = np.min(np.linalg.norm(P[:, None, :] - np.asarray(st["pts"], float)[None, :, :], axis=2), axis=1)
            land &= dd > st["width"] * 0.5
        occ = np.zeros(len(P), bool)
        for b in self.buildings + [pr for lm in self.landmarks for pr in (lm.get("parts") or [lm])]:
            occ |= MPath(np.array(self.box_corners(np.array(b["c"], float), float(b["yaw"]), float(b["w"]), float(b["d"])))).contains_points(P)
        front = [b for b in self.buildings if not b.get("hinterland")]
        tb = np.array([(np.array(b["c"]) - [ex, ez]) @ f for b in front])
        tall = np.array([(np.array(b["c"]) - [ex, ez]) @ f for b in self.buildings])
        t0 = float(np.percentile(tb, 10))
        d_med = float(np.median([b["d"] for b in front]))
        beh = land & (((P - [ex, ez]) @ f) > t0 + d_med + self.HL_FRONT_PAD_M)
        n_beh = int(beh.sum())
        return {"front_t_m": round(t0, 1), "built_depth_m": round(float(np.percentile(tall, 90) - t0), 1),
                "buildable_behind_m2": round(n_beh * g * g), "empty_behind_m2": round(int((beh & ~occ).sum()) * g * g),
                "coverage_behind": round(float((beh & occ).sum()) / max(n_beh, 1), 3), "buildings": len(self.buildings)}

    def complete_hinterland(self):
        """Shallow / hollow frontage -> grow up to HL_LAYERS secondary perimeter blocks behind the front row.
        Trigger (automatic): >= HL_MIN_EMPTY_M2 of unbuilt buildable land behind the frontage AND built coverage of it
        < HL_MAX_COVER. Blocks run across the camera's forward axis, separated by back alleys (open walkable ground
        that meets the existing streets); townhouses take the dominant rule's storeys / pitch / colours and the median
        footprint, gabled. Every house is capped under the painting-view skyline of the existing city (projected with
        the fitted camera, safety margin HL_SKY_MARGIN of the frame height) and stays off water, no-build zones,
        street corridors and every placed object. Courtyards get a few low trees (same skyline cap)."""
        self.hinterland = {"triggered": False}
        if RULES_OFF or not self.camera.get("fitted") or len(self.buildings) < 4:
            self.hinterland["why"] = "rules off / camera not fitted / too few buildings"
            return
        st0 = self._frontage_stats()
        self.hinterland["before"] = st0
        if st0 is None or st0["empty_behind_m2"] < self.HL_MIN_EMPTY_M2 or st0["coverage_behind"] >= self.HL_MAX_COVER:
            self.hinterland["why"] = "frontage already deep / dense"
            return
        rules = {r["id"]: r for r in self.spec.get("building_rules", [])}
        counts = {}
        for b in self.buildings:
            counts[b["rule"]] = counts.get(b["rule"], 0) + 1
        dom = dict(rules.get(max(counts, key=counts.get), {}))
        w_med = float(np.median([b["w"] for b in self.buildings]))
        d_med = float(np.median([b["d"] for b in self.buildings]))
        rule = {**{k: dom[k] for k in ("storeys", "storey_h_m", "wall_colors", "roof_colors", "plinth", "plinth_h_m", "plinth_color",
                                       "eave_m", "opening_depth_m", "opening_frame", "ground_interface", "shell_thickness_m") if k in dom},
                "id": "hinterland", "rule": "hinterland", "roof": "gable", "ridge": "parallel",
                "roof_pitch_deg": float(dom.get("roof_pitch_deg", 30)), "provenance": "新增设计", "tissue": "perimeter_block"}
        sh = float(rule.get("storey_h_m", 3.0))
        scale = 0.25
        sky = self._skyline(self.buildings + [pr for lm in self.landmarks for pr in (lm.get("parts") or [lm])], scale)
        cyaw = float(self.camera["yaw"])
        ex, _, ez = self.camera["eye"]
        f = np.array([math.sin(cyaw), -math.cos(cyaw)])
        # scattered clusters standing behind the frontage are re-laid as perimeter blocks (continuous street walls
        # round the zone edge, courtyard inside) so the hinterland layers can form a connected fabric; every re-laid
        # house is capped under the ORIGINAL painting skyline, so the painting silhouette can only lose, never gain
        regular = []
        for rl in self.spec.get("building_rules", []):
            if rl.get("rule") != "cluster" or rl.get("tissue") != "scattered_cluster":
                continue
            own = [b for b in self.buildings if b["rule"] == rl["id"]]
            if not own or np.mean([(np.array(b["c"]) - [ex, ez]) @ f for b in own]) <= st0["front_t_m"] + d_med:
                continue
            if rl.get("zone_uv"):
                zpoly = np.array([self.xz(p) for p in rl["zone_uv"]], dtype=float)
                ter = next((t for t in self.terraces if t["id"] == rl.get("on_terrace")), None)
            else:
                ter = next((t for t in self.terraces if t["id"] == rl.get("on_terrace")), None)
                if ter is None:
                    continue
                zpoly = ter["poly"]
            self.buildings = [b for b in self.buildings if b["rule"] != rl["id"]]
            r2 = {**rl, "tissue": "perimeter_block", "yaw_jitter_deg": min(3.0, float(rl.get("yaw_jitter_deg", 3.0))),
                  "gap_m": [0.0, 0.3], "setback_jitter_m": 0.1}
            self.rng = random.Random(f"rule:{rl['id']}")
            n_before = len(self.buildings)
            self._place_tissue(r2, "perimeter_block", zpoly, MPath(zpoly), ter, int(rl.get("count", len(own))), 0)
            kept = self.buildings[:n_before]
            for b in self.buildings[n_before:]:
                while b is not None and not self._below_skyline(b, self._obj_apex(b), sky, scale):
                    if b["h"] <= float(r2.get("storey_h_m", 3.0)) + 1e-6:
                        b = None
                    else:
                        b["h"] -= float(r2.get("storey_h_m", 3.0))
                if b is not None:
                    kept.append(b)
            self.buildings = kept
            rl.update(tissue="perimeter_block", yaw_jitter_deg=r2["yaw_jitter_deg"], gap_m=r2["gap_m"],
                      setback_jitter_m=0.1, regularised_from="scattered_cluster")
            regular.append({"rule": rl["id"], "houses": [len(own), len(kept) - n_before]})
        self.rng = random.Random("rule:hinterland")
        r = np.array([math.cos(cyaw), math.sin(cyaw)])
        eye = np.array([ex, ez])
        t_row = st0["front_t_m"] + d_med + self.HL_ALLEY_M
        court = 0.6 * d_med
        M = 2 * d_med + court + self.HL_ALLEY_M
        corners = np.array([[-self.W / 2, -self.D / 2], [self.W / 2, -self.D / 2], [self.W / 2, self.D / 2], [-self.W / 2, self.D / 2]])
        lat = (corners - eye) @ r
        block_len = 6 * w_med
        placed, capped, courts, idx = [], 0, [], 0
        for k in range(self.HL_LAYERS):
            b0 = t_row + k * M
            for edge, t_c, face in (("front", b0 + d_med / 2, 2), ("back", b0 + 2 * d_med + court - d_med / 2, 0)):
                s_ = lat.min()
                while s_ < lat.max():
                    s_end = s_ + block_len
                    x = s_
                    while True:
                        w = w_med * self.rng.uniform(0.85, 1.15)
                        if x + w > s_end:
                            break
                        dpt = d_med * self.rng.uniform(0.9, 1.05)
                        cxz = eye + f * t_c + r * (x + w / 2)
                        if not all(self.terrace_at(*p) is not None for p in self.box_corners(cxz, cyaw, w, dpt)) \
                                or self.in_no_build(cxz, cyaw, w, dpt) or not self.clears_streets(cxz, cyaw, w, dpt) \
                                or not self.free(cxz, cyaw, w, dpt, self.buildings):
                            x += 1.5                       # slide along the block edge and try again
                            continue
                        x += w + self.rng.uniform(0.0, 0.25)
                        b = self.make_building(rule, idx, cxz, cyaw, w, dpt, front_face=face)
                        if b is None:
                            continue
                        while not self._below_skyline(b, self._obj_apex(b), sky, scale):
                            if b["h"] <= sh + 1e-6:
                                b = None
                                break
                            b["h"] -= sh
                            capped += 1
                        if b is None:
                            continue
                        b["hinterland"] = True
                        self.buildings.append(b)
                        placed.append(b)
                        idx += 1
                    if edge == "front" and court > 2.0:
                        courts.append(eye + f * (b0 + d_med + court / 2) + r * (s_ + block_len / 2))
                    s_ = s_end + self.HL_ALLEY_M
        pts = []
        for cxz in courts:
            if self.terrace_at(*cxz) is None or self.in_no_build(cxz, 0.0, 2.0, 2.0) or not self.clears_streets(cxz, 0.0, 2.0, 2.0):
                continue
            if sum(1 for b in placed if np.linalg.norm(np.array(b["c"]) - cxz) < block_len * 0.6) < 3:
                continue
            yg = self.walk_height(*cxz)
            probe = {"c": [float(cxz[0]), float(cxz[1])], "yaw": 0.0, "w": 4.0, "d": 4.0, "base": yg, "foot": yg}
            if self._below_skyline(probe, yg + 7.0, sky, scale):
                pts.append(self.uv_of(cxz))
        if pts:
            self.spec.setdefault("vegetation", []).append({"id": "hinterland_courts", "type": "broadleaf", "height_m": [5.0, 7.0],
                                                           "points_uv": [[round(u, 4), round(v, 4)] for u, v in pts],
                                                           "provenance": "新增设计"})
        if placed:
            self.spec.setdefault("building_rules", []).append({**rule, "count": len(placed)})
        viol = sum(1 for b in placed if not self._below_skyline(b, self._obj_apex(b), sky, scale))
        ov = 0
        objs = self.buildings + [pr for lm in self.landmarks for pr in (lm.get("parts") or [lm])]
        for a in placed:
            pa = self.box_corners(np.array(a["c"]), a["yaw"], a["w"], a["d"])
            for b in objs:
                if b is a or abs(a["c"][0] - b["c"][0]) > 40 or abs(a["c"][1] - b["c"][1]) > 40:
                    continue
                if self.sat_overlap(pa, self.box_corners(np.array(b["c"]), b["yaw"], b["w"], b["d"]), margin=-0.05):
                    ov += 1
        st1 = self._frontage_stats()
        self.hinterland.update(triggered=True, placed=len(placed), storeys_trimmed=capped, courtyard_trees=len(pts),
                               regularised=regular,
                               skyline_violations=viol, overlaps=ov, after=st1,
                               rule={k: rule[k] for k in ("roof", "roof_pitch_deg", "storeys") if k in rule},
                               footprint_m=[round(w_med, 2), round(d_med, 2)])
        self.autofix.append(f"G7 hinterland: frontage coverage {st0['coverage_behind']:.2f} (< {self.HL_MAX_COVER}) with "
                            f"{st0['empty_behind_m2']} m2 empty buildable land -> {len(placed)} townhouses in up to {self.HL_LAYERS} "
                            f"block layers + {len(pts)} courtyard tree spots; coverage -> {st1['coverage_behind']:.2f}; "
                            f"{capped} storeys trimmed under the painting skyline")
        (self.errors if (viol or ov) else self.passes).append(
            f"G7 hinterland skyline / overlap check: {viol} above the painting skyline, {ov} overlaps")


    def _tree_ok(self, x, z, allow_view_corridor=False, crown_pad_m=1.5):
        pt = np.array([x, z])
        for st in self.streets:
            if np.linalg.norm(st["pts"] - pt, axis=1).min() < st["width"] * 0.5 + crown_pad_m:
                return False
        for b in self.buildings:
            if np.linalg.norm(np.array(b["c"]) - pt) < max(b["w"], b["d"]) * 0.5 + 1.0:
                return False
        for lm in self.landmarks:
            if lm.get("parts"):
                for p in lm["parts"]:
                    if np.linalg.norm(np.array(p["c"]) - pt) < max(p["w"], p["d"]) * 0.5 + 1.5:
                        return False
            else:
                if np.linalg.norm(np.array(lm["c"]) - pt) < max(lm["w"], lm["d"]) * 0.5 + 1.5:
                    return False
        for wt in self.water:
            if wt["path"].contains_point(pt):
                return False
        for nb in self.no_build_zones:
            if nb["kind"] in ("plaza", "foreground_void") and nb["path"].contains_point(pt):
                return False
            if not allow_view_corridor and nb["kind"] == "view_corridor" and nb["path"].contains_point(pt):
                return False
        return True

    CROWN_DEFAULTS = {   # geometric crown parameters per broad growth form (overridable by vegetation[].crown)
        "cypress": {"aspect_wh": 0.25, "droop": 0.0, "trunk_exposure": 0.10, "clump_count": 3},
        "olive": {"aspect_wh": 1.25, "droop": 0.05, "trunk_exposure": 0.30, "clump_count": 5},
        "broadleaf": {"aspect_wh": 1.05, "droop": 0.05, "trunk_exposure": 0.32, "clump_count": 5},
        "tall_deciduous": {"aspect_wh": 0.85, "droop": 0.20, "trunk_exposure": 0.42, "clump_count": 6},
        "cedar": {"aspect_wh": 0.60, "droop": 0.0, "trunk_exposure": 0.45, "clump_count": 6},
    }

    @staticmethod
    def _clip_poly_to_rect(poly, W, H):
        """Sutherland-Hodgman clip of a screen polygon to the image rectangle."""
        def clip(pts, inside, inter):
            out = []
            for i in range(len(pts)):
                a, b = pts[i - 1], pts[i]
                ia, ib = inside(a), inside(b)
                if ib:
                    if not ia:
                        out.append(inter(a, b))
                    out.append(b)
                elif ia:
                    out.append(inter(a, b))
            return out
        pts = [tuple(p) for p in poly]
        for axis, lim, keep_lo in ((0, 0.0, False), (0, W, True), (1, 0.0, False), (1, H, True)):
            if not pts:
                break
            inside = (lambda p, a=axis, l=lim, k=keep_lo: p[a] <= l if k else p[a] >= l)
            def inter(a, b, ax=axis, l=lim):
                t = (l - a[ax]) / ((b[ax] - a[ax]) or 1e-9)
                return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            pts = clip(pts, inside, inter)
        return pts

    def _coverage_count(self, poly_xz, h_mid, crown, coverage):
        """Tree count so that crowns cover `coverage` of the polygon's on-screen area in the painting view."""
        cam = self.camera
        params = [*cam["eye"], cam["yaw"], cam["pitch"], cam["fov"], cam.get("cy_offset", 0.0)]
        W, H = self.spec["painting"]["size_px"]
        ys = np.array([self.walk_height(x, z) if np.isfinite(self.walk_height(x, z)) else 0.0 for x, z in poly_xz])
        P3 = np.column_stack([poly_xz[:, 0], ys + h_mid * 0.6, poly_xz[:, 1]])
        uv, zc = self.project(params, P3, (W, H))
        if (zc <= 0.5).any():
            return None
        clipped = self._clip_poly_to_rect(uv, W, H)
        if len(clipped) < 3:
            return None
        cx = np.array(clipped)
        area_poly = 0.5 * abs(np.dot(cx[:, 0], np.roll(cx[:, 1], 1)) - np.dot(cx[:, 1], np.roll(cx[:, 0], 1)))
        c = poly_xz.mean(0)
        yc = float(np.median(ys))
        ch = h_mid * (1.0 - crown["trunk_exposure"])
        cw = max(ch * crown["aspect_wh"], 0.6)
        fwd, right, up = self._cam_basis(cam["yaw"], cam["pitch"])
        mid = np.array([c[0], yc + h_mid - ch * 0.5, c[1]])
        pts = np.array([mid - right * cw / 2, mid + right * cw / 2, mid - np.array([0, ch / 2, 0]), mid + np.array([0, ch / 2, 0])])
        q, _ = self.project(params, pts, (W, H))
        crown_px = math.pi / 4 * abs(q[1, 0] - q[0, 0]) * abs(q[3, 1] - q[2, 1])
        if crown_px < 1.0:
            return None
        # crowns can only grow on the free part of the polygon (streets / houses excluded; crowns may overhang by 0.8 m)
        mp = MPath(poly_xz); lo, hi = poly_xz.min(0), poly_xz.max(0)
        tot = ok = 0
        for _ in range(600):
            pt = np.array([self.rng.uniform(lo[0], hi[0]), self.rng.uniform(lo[1], hi[1])])
            if not mp.contains_point(pt):
                continue
            tot += 1
            ok += self._tree_ok(pt[0], pt[1], allow_view_corridor=True, crown_pad_m=0.8)
        free = ok / max(tot, 1)
        reach = min(coverage, free * 1.25)
        return int(min(400, math.ceil(reach * area_poly / (crown_px * 0.72)))), cw, round(free, 2)

    def _hedgerow(self, v, crown, h_lo, h_hi, cols):
        """Continuous low shrub band along a polyline; it breaks where it would cross a street or a house."""
        pts = np.array([self.xz(p) for p in v.get("points_uv", [])], dtype=float)
        if len(pts) < 2:
            self.warnings.append(f"vegetation {v.get('id')}: hedgerow needs >= 2 points"); return
        bw = float(crown.get("band_width_m", 1.6))
        run = []
        runs = []
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            n = max(1, int(np.linalg.norm(b - a) / 0.9))
            for k in range(n + (1 if i == len(pts) - 2 else 0)):
                q = a + (b - a) * (k / n)
                blocked = any(np.linalg.norm(st["pts"] - q, axis=1).min() < st["width"] * 0.5 + bw * 0.5 + 0.2 for st in self.streets) \
                    or any(np.linalg.norm(np.array(bd["c"]) - q) < max(bd["w"], bd["d"]) * 0.5 + bw * 0.5 for bd in self.buildings) \
                    or any(wt["path"].contains_point(q) for wt in self.water)
                if blocked:
                    if len(run) >= 2:
                        runs.append(run)
                    run = []
                    continue
                run.append([round(float(q[0]), 3), round(float(self.walk_height(*q)), 3), round(float(q[1]), 3)])
        if len(run) >= 2:
            runs.append(run)
        for r in runs:
            self.hedges.append({"id": v.get("id", "hedge"), "pts": r, "h": round(self.rng.uniform(h_lo, h_hi), 2),
                                "width": bw, "color": self.rng.choice(cols)})
        self.passes.append(f"vegetation {v.get('id', 'hedge')}: hedgerow {len(runs)} runs, {sum(len(r) for r in runs) * 0.9:.0f} m")

    def resolve_vegetation(self):
        self.trees = []
        for vi, v in enumerate(self.spec.get("vegetation", [])):
            gid = v.get("id") or f"veg_{vi}"
            self.rng = random.Random(f"veg:{gid}")
            vtype = v.get("type", "broadleaf")
            crown = dict(self.CROWN_DEFAULTS.get(vtype, self.CROWN_DEFAULTS["broadleaf"]))
            crown.update(v.get("crown", {}))
            h_spec = v.get("height_m", 8)
            h_lo, h_hi = (float(h_spec[0]), float(h_spec[1])) if isinstance(h_spec, list) else (float(h_spec) * 0.88, float(h_spec) * 1.12)
            cols = v.get("colors") or [v.get("color", "#5d7a45")]
            prov = v.get("provenance", "根据原画推断")
            if crown.get("form") == "hedgerow" or v.get("line"):
                self._hedgerow(v, crown, h_lo, h_hi, cols)
                continue
            for p in v.get("points_uv", []):
                x, z = self.xz(p)
                pt = np.array([x, z], dtype=float)
                for obj in self.buildings + [pr for lm in self.landmarks for pr in (lm.get("parts") or [lm])]:
                    oc = np.array(obj["c"], dtype=float)
                    need = max(obj["w"], obj["d"]) * 0.5 + 1.6
                    diff = pt - oc
                    dist = float(np.linalg.norm(diff))
                    if dist < need:
                        dir_v = diff / dist if dist > 0.05 else np.array([0.0, 1.0])
                        pt = oc + dir_v * (need + 0.35)
                if not self._tree_ok(pt[0], pt[1], allow_view_corridor=True):
                    continue
                yg = self.walk_height(pt[0], pt[1])
                th = self.rng.uniform(h_lo, h_hi)
                cap_y = self.sightline_cap_at(pt[0], pt[1])
                if yg + th > cap_y:
                    if cap_y - yg < max(4.0, h_lo * 0.6):
                        continue
                    th = cap_y - yg
                self.trees.append({"group": gid,
                    "type": vtype, "c": [float(pt[0]), float(pt[1])],
                    "y": yg, "h": round(float(th), 2),
                    "color": self.rng.choice(cols),
                    "crown": crown,
                    "provenance": prov,
                })
            if v.get("polygon_uv") and v.get("target_screen_coverage") and not v.get("count"):
                poly_xz = np.array([self.xz(p) for p in v["polygon_uv"]], dtype=float)
                res = self._coverage_count(poly_xz, (h_lo + h_hi) / 2, crown, float(v["target_screen_coverage"]))
                if res:
                    v = {**v, "count": res[0], "min_sep_m": v.get("min_sep_m", max(1.2, 0.55 * res[1])), "_dense": True}
                    self.passes.append(f"vegetation {v.get('id', vtype)}: target_screen_coverage {v['target_screen_coverage']} -> {res[0]} trees (free ground {res[2]:.0%})")
                else:
                    self.warnings.append(f"vegetation {v.get('id', vtype)}: target_screen_coverage set but polygon not visible in the painting view")
            if v.get("polygon_uv") and v.get("count"):
                poly = np.array([self.xz(p) for p in v["polygon_uv"]], dtype=float)
                path = MPath(poly)
                lo, hi = poly.min(0), poly.max(0)
                want = int(v["count"])
                placed = 0
                tries = 0
                min_sep = float(v.get("min_sep_m", 2.2 if vtype == "cypress" else 3.6))
                pts_local = []
                while placed < want and tries < want * (300 if v.get("_dense") else 90):
                    tries += 1
                    pt = np.array([self.rng.uniform(lo[0], hi[0]), self.rng.uniform(lo[1], hi[1])])
                    if not path.contains_point(pt):
                        continue
                    if any(np.linalg.norm(pt - q) < min_sep for q in pts_local):
                        continue
                    th = self.rng.uniform(h_lo, h_hi)
                    pad_m = (th * 0.16 + 1.2) if vtype == "cypress" else (th * 0.28 + 1.4)
                    if v.get("_dense"):
                        pad_m = 0.8   # coverage-driven wood: crowns may overhang lanes, trunks stay off the street
                    if not self._tree_ok(pt[0], pt[1], allow_view_corridor=bool(v.get("allow_in_corridor", False)), crown_pad_m=pad_m):
                        continue
                    yg = self.walk_height(pt[0], pt[1])
                    cap_y = self.sightline_cap_at(pt[0], pt[1])
                    if yg + th > cap_y:
                        if cap_y - yg < max(4.0, h_lo * 0.6):
                            continue
                        th = cap_y - yg
                    pts_local.append(pt)
                    placed += 1
                    self.trees.append({"group": gid,
                        "type": vtype, "c": [float(pt[0]), float(pt[1])],
                        "y": yg, "h": round(float(th), 2),
                        "color": self.rng.choice(cols),
                        "crown": crown,
                        "provenance": prov,
                    })

    # ---------- walk route ----------
    def resolve_walk(self):
        nodes, adj = [], {}

        def add(p, y, key):
            nodes.append((p, y, key))
            return len(nodes) - 1

        for st in self.streets:
            step = max(1, int(4.0 / 0.5))
            ids = [add(st["pts"][i], float(st["y"][i]), (st["id"], i)) for i in range(0, len(st["pts"]), step)]
            if (len(st["pts"]) - 1) % step:
                ids.append(add(st["pts"][-1], float(st["y"][-1]), (st["id"], len(st["pts"]) - 1)))
            for a, b in zip(ids, ids[1:]):
                d = float(np.linalg.norm(nodes[a][0] - nodes[b][0]))
                adj.setdefault(a, []).append((b, d))
                adj.setdefault(b, []).append((a, d))
        tol = JOIN_TOL_UV * max(self.W, self.D)
        P = np.array([n[0] for n in nodes])
        for i, (p, y, key) in enumerate(nodes):
            d = np.linalg.norm(P - p, axis=1)
            for j in np.where(d < tol)[0]:
                j = int(j)
                if nodes[j][2][0] != key[0] and abs(nodes[j][1] - y) < 0.6:
                    adj.setdefault(i, []).append((j, float(d[j])))
        walk = self.spec.get("walk", {})
        start = self.xz(walk.get("start_uv", [0.5, 0.95]))
        goal_lm = next((l for l in self.landmarks if l["id"] == walk.get("goal")), None)
        goal = np.array(goal_lm["c"]) if goal_lm else self.xz([0.5, 0.2])
        s0 = int(np.linalg.norm(P - start, axis=1).argmin())
        g0 = int(np.linalg.norm(P - goal, axis=1).argmin()) if goal_lm else -1
        dist, prev, q = {s0: 0.0}, {}, [(0.0, s0)]
        while q:
            dd, u = heapq.heappop(q)
            if u == g0:
                break
            if dd > dist.get(u, 1e18):
                continue
            for v, w in adj.get(u, []):
                if dd + w < dist.get(v, 1e18):
                    dist[v], prev[v] = dd + w, u
                    heapq.heappush(q, (dd + w, v))
        if not goal_lm:
            # no goal landmark (cold start without landmarks): walk to the farthest reachable node of the network
            g0 = max(dist, key=lambda k: dist[k])
            goal = nodes[g0][0]
        if g0 not in dist:
            reach = {k for k in dist}
            self.errors.append(f"步行路线不通：从起点只能到达 {len(reach)} 个路网节点，到不了 {walk.get('goal')}")
            self.walk = {"ok": False, "waypoints": []}
            return
        path = [g0]
        while path[-1] != s0:
            path.append(prev[path[-1]])
        path.reverse()
        wps = [{"x": float(nodes[i][0][0]), "z": float(nodes[i][0][1]), "y": nodes[i][1], "street": nodes[i][2][0]} for i in path]
        self.walk = {
            "ok": True, "length_m": float(dist[g0]), "climb_m": wps[-1]["y"] - wps[0]["y"],
            "waypoints": wps, "goal": walk.get("goal"),
            "gap_to_goal_m": float(np.linalg.norm(goal - nodes[g0][0])),
        }
        self.passes.append(f"路网连通：起点 → {walk.get('goal')} {dist[g0]:.0f} m，爬升 {self.walk['climb_m']:.1f} m")
        if self.walk["gap_to_goal_m"] > 15:
            self.warnings.append(f"路网最近点离目标地标还有 {self.walk['gap_to_goal_m']:.0f} m")

    # ---------- continuous watertight terrain_base under every city ----------
    def base_height(self, x, z):
        """top of terrain_base + TB_SINK (the solid hill body incl. hillsides between terraces); -inf off-grid"""
        if not hasattr(self, "_tb_grid"):
            return -math.inf
        xs, zs, H = self._tb_grid
        u, v = (x - xs[0]) / TB_STEP_M, (z - zs[0]) / TB_STEP_M
        if u < 0 or v < 0 or u > len(xs) - 1 or v > len(zs) - 1:
            return -math.inf
        i, j = min(int(u), len(xs) - 2), min(int(v), len(zs) - 2)
        a, b = u - i, v - j
        h = H[j, i] * (1 - a) * (1 - b) + H[j, i + 1] * a * (1 - b) + H[j + 1, i] * (1 - a) * b + H[j + 1, i + 1] * a * b
        return float(h) + TB_SINK

    def solid_ground(self, x, z):
        """walking surface or the hill body, whichever is higher: what a trunk must stand on"""
        return max(self.walk_height(x, z), self.base_height(x, z))

    def resolve_terrain_base(self):
        """heightfield over the site + margin: inside a terrace = its top - TB_SINK; outside = highest terrace minus
        TB_FALL per metre of distance (a solid hill body under skins / stairs / plazas); water beds carved 1.8 m below
        the water level with 1:2 banks; every street / stair corridor clamped TB_SINK + 0.04 under its walking
        surface; tapered to TB_EDGE_Y across the outer margin. city.gd meshes it as a closed solid (node TerrainBase)."""
        allp = [np.asarray(t["poly"], float) for t in self.terraces if "poly" in t] + [st["pts"] for st in self.streets] +                [np.asarray(w["poly"], float) for w in self.water if w.get("poly") is not None]
        allp = np.concatenate(allp + [np.array([[-self.W / 2, -self.D / 2], [self.W / 2, self.D / 2]])])
        x0, x1 = float(allp[:, 0].min()) - TB_MARGIN_M, float(allp[:, 0].max()) + TB_MARGIN_M
        z0, z1 = float(allp[:, 1].min()) - TB_MARGIN_M, float(allp[:, 1].max()) + TB_MARGIN_M
        xs = np.arange(x0, x1 + 1e-6, TB_STEP_M)
        zs = np.arange(z0, z1 + 1e-6, TB_STEP_M)
        X, Z = np.meshgrid(xs, zs)
        P = np.stack([X.ravel(), Z.ravel()], 1)

        def poly_dist(poly):
            Q = np.asarray(poly, float)
            d = np.full(len(P), np.inf)
            for i in range(len(Q)):
                a, b = Q[i], Q[(i + 1) % len(Q)]
                ab = b - a
                t = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-9), 0, 1)
                d = np.minimum(d, np.linalg.norm(P - (a + t[:, None] * ab), axis=1))
            inside = MPath(Q).contains_points(P)
            return np.where(inside, 0.0, d), inside

        H = np.full(len(P), 0.0)
        inside_top = np.full(len(P), -np.inf)
        fall = np.full(len(P), -np.inf)
        for t in self.terraces:
            if "poly" not in t:
                continue
            d, ins = poly_dist(t["poly"])
            inside_top = np.where(ins, np.maximum(inside_top, float(t["y"])), inside_top)
            fall = np.maximum(fall, float(t["y"]) - TB_FALL * d)
        H = np.where(np.isfinite(inside_top), inside_top, np.maximum(fall, 0.0)) - TB_SINK
        for w in self.water:
            lvl = float(w.get("level_m", 0.0))
            poly = w.get("poly")
            if poly is None or len(poly) < 3:
                continue
            d, ins = poly_dist(poly)
            bed = lvl - 1.8 + 0.5 * d
            H = np.minimum(H, np.where(ins, lvl - 1.8, bed))
        H = np.where(np.isfinite(inside_top), np.minimum(H, inside_top - TB_SINK), H)   # terrace tops win ...
        # one-cell erosion: grid triangles that straddle a retaining edge drop under the upper terrace's top instead
        # of rising as an earth wedge in front of the wall
        from scipy.ndimage import minimum_filter
        H = minimum_filter(H.reshape(len(zs), len(xs)), size=3, mode="nearest").ravel()
        for st in self.streets:                                                           # ... except under a flight
            if st["kind"] == "bridge":
                continue
            pts, ys = st["pts"], st["y"]
            hw = float(st["width"]) * 0.5 + 0.3
            for i in range(0, len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                ab = b - a
                t = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-9), 0, 1)
                dd = np.linalg.norm(P - (a + t[:, None] * ab), axis=1)
                yy = ys[i] + (ys[i + 1] - ys[i]) * t
                top = yy - TB_SINK - 0.04
                # under the corridor the base follows the walking surface (no void under stairs / ramps); a 3 m
                # fringe falls away at TB_FALL so every flight sits embedded in its own earth bank
                H = np.where(dd < hw, top, np.where(dd < hw + 1.5, np.maximum(H, top - TB_FALL * (dd - hw)), H))
        for st in self.streets:   # second pass: never above ANY walking surface (junction fringes, grid interpolation)
            if st["kind"] == "bridge":
                continue
            pts, ys = st["pts"], st["y"]
            hw = float(st["width"]) * 0.5 + 0.3 + TB_STEP_M
            for i in range(0, len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                ab = b - a
                t = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-9), 0, 1)
                dd = np.linalg.norm(P - (a + t[:, None] * ab), axis=1)
                yy = ys[i] + (ys[i + 1] - ys[i]) * t
                H = np.where(dd < hw, np.minimum(H, yy - TB_SINK - 0.04), H)
        ox = np.maximum(np.maximum(x0 + TB_MARGIN_M - P[:, 0], P[:, 0] - (x1 - TB_MARGIN_M)), 0)   # outer ring only
        oz = np.maximum(np.maximum(z0 + TB_MARGIN_M - P[:, 1], P[:, 1] - (z1 - TB_MARGIN_M)), 0)
        u = np.clip(np.maximum(ox, oz) / TB_MARGIN_M, 0, 1)
        u = u * u * (3 - 2 * u)
        H = H * (1 - u) + TB_EDGE_Y * u
        self._tb_grid = (xs, zs, H.reshape(len(zs), len(xs)))
        self.terrain_base = {"x0": float(x0), "z0": float(z0), "step": TB_STEP_M, "nx": int(len(xs)), "nz": int(len(zs)),
                             "sink_m": TB_SINK, "edge_y": TB_EDGE_Y, "h": [round(float(v), 3) for v in H]}
        self.passes.append(f"terrain_base {len(xs)} x {len(zs)} @ {TB_STEP_M} m, solid under every terrace / stair / plaza")

    # ---------- deterministic guardrails (verification/tools/guardrails.py) ----------
    def run_guardrails(self):
        self.guard = {}
        # G1: ridge ends taper; no unmotivated retaining walls
        rid = [r for r in (self.ridges or []) if isinstance(r, dict)]
        bad_ends = GR.ridge_end_check(rid)
        for b in bad_ends:
            self.errors.append(f"G1 ridge {b['ridge']} {b['end']} cut off: end height {b['ratio'] * 100:.0f}% of peak (max 15%)")

        walls = GR.wall_check([{"id": t["id"], "y": t["y"], "edge": t.get("edge", "wall"), "poly": t["poly"]}
                               for t in self.terraces if "poly" in t], self.ground_or0)
        for w in walls:
            self.errors.append(f"G1 terrace {w['terrace']}: {w['wall_m']:.1f} m retaining wall ({w['edge']}) over "
                               f"{GR.WALL_LIMIT_M:.0f} m without cliff_outcrop")
        self.guard["G1"] = {"ridge_end_cutoffs": bad_ends, "unmotivated_walls": walls}
        # G2: trunk roots on the walking surface and outside street corridors (auto-fix, logged)
        kept, log = GR.tree_grounding(self.trees, [{"kind": st["kind"], "width": st["width"], "pts": st["pts"]} for st in self.streets],
                                      self.solid_ground)
        for e in log:
            self.autofix.append(f"G2 tree {e['group']} at {e['c']}: {e['action']}" + (f" (dy {e['dy']:+.2f} m)" if "dy" in e else ""))
        self.trees = kept
        self.guard["G2"] = {"trees": len(kept), "fixes": log}
        # G5: painting-view foreground foliage vs mid-ground buildings and the primary landmark
        if self.camera and self.camera.get("eye") is not None:
            Wp, Hp = self.spec["painting"]["size_px"]
            fwd, right, up = self._cam_basis(self.camera["yaw"], self.camera["pitch"])
            f = (Hp / 2.0) / math.tan(math.radians(self.camera["fov"]) / 2.0)
            rays = GR.frame_rays(fwd, right, up, f, Wp, Hp, float(self.camera.get("cy_offset", 0.0)), 32, 40)
            top = None
            parts = [pr for lm in self.landmarks for pr in (lm.get("parts") or [lm])]
            if parts:
                pr = max(parts, key=lambda q: float(q["base"]) + float(q["h"]))
                top = [pr["c"][0], float(pr["base"]) + float(pr["h"]) * 0.9, pr["c"][1]]
            occ = GR.view_occlusion(self.camera["eye"], rays, self.buildings, self.trees, top)
            self.guard["G5"] = occ
            if occ["landmark_hidden"]:   # warning, not error: crowns are approximated by spheres
                self.warnings.append("G5 painting view: a foreground crown (sphere approximation) covers the top of the primary landmark")
            msg = f"G5 painting view: foreground crowns cover {occ['blocked_share'] * 100:.0f}% of mid-ground buildings (max 40%)"
            (self.warnings if occ["blocked_share"] > GR.OCCLUSION_MAX else self.passes).append(msg)
        self.ridge_silhouette_fit()
        if not bad_ends and not walls:
            self.passes.append(f"G1 {len(rid)} ridges taper at both ends; no unmotivated retaining wall over {GR.WALL_LIMIT_M:.0f} m")

    def _painting_lab(self):
        """the painting in CIE Lab at spec size_px (None if missing)"""
        try:
            from PIL import Image
            f = self.folder / self.spec.get("painting", {}).get("file", "painting.jpg")
            im = Image.open(f).convert("RGB").resize(tuple(int(v) for v in self.spec["painting"]["size_px"]), Image.LANCZOS)
        except Exception:
            return None
        return GR.srgb_to_lab(np.asarray(im))

    def ridge_silhouette_fit(self, tol_frac=0.015, margin_frac=0.04, taper=0.35, flat_frac=0.10, strip_x=1.5):
        """G6 (auto-fix): at the fitted painting camera no ridge crest may rise above the crest line the diagram traced
        for it in the painting (diagram.contours kind 'ridge'); past either end of the traced x-range (+4 % margin) the
        allowed crest keeps falling from that end at 0.35 px/px (the painting ends the ridge there). A ridge whose crest runs past the traced x-range is first clipped in plan to the part that projects inside it. Over-tall ridges (e.g. a far ridge that would loom behind the primary buildings while
        the painting shows it as a thin horizon strip) get their peak_y scaled down; colour / plan are untouched.
        Vertical extent: when the traced line is nearly flat (relief < 10 % of its span = a distant strip), the strip's
        drawn thickness is measured on the painting below the line (guardrails.strip_thickness) and the crest may stand at
        most 1.5x that above its visible foot at the painting camera (its own ground line, or the crest of a nearer
        ridge in front of it). The crest model is city.gd's (guardrails.ridge_crest_xyz)."""
        if not (self.camera and self.camera.get("fitted")):
            return
        contours = {c["ridge"]: c for c in self.spec.get("diagram", {}).get("contours", []) if c.get("kind") == "ridge" and c.get("ridge")}
        if not contours:
            return
        p = [*self.camera["eye"], self.camera["yaw"], self.camera["pitch"], self.camera["fov"], self.camera.get("cy_offset", 0.0)]
        W, H = self.spec["painting"]["size_px"]
        tol, mar = tol_frac * H, margin_frac * W
        log = []

        def crest(rg, scale, base=False):
            X = GR.ridge_crest_xyz(rg, scale, 41)
            if base:
                X[:, 1] = 0.0
            return self.project(p, X, (W, H))

        if os.environ.get("G6_DEBUG"):
            for rg in self.ridges:
                uv, zc = crest(rg, 1.0)
                ok = [(round(u), round(v)) for (u, v), z in zip(uv, zc) if z > 0.5]
                vis = [q for q in ok if 0 <= q[0] <= W and q[1] <= H]
                print("G6DBG", rg["id"], rg["peak_y"], "n_vis", len(vis), "u", (min(q[0] for q in vis), max(q[0] for q in vis)) if vis else None,
                      "top", min(vis, key=lambda q: q[1]) if vis else None)
        for rg in self.ridges:
            c = contours.get(str(rg["id"]).split("__")[0])
            if c is None:
                continue
            pts = sorted(c["points_px"])
            cx = np.array([q[0] for q in pts], float)
            cy = np.array([q[1] for q in pts], float)
            lo_u = cx[0] - mar if cx[0] > 0.15 * W else -1e9      # a trace that reaches near the frame edge runs on past it
            hi_u = cx[-1] + mar if cx[-1] < 0.85 * W else 1e9

            # extent: clip the ridge plan where its painting-camera crest runs past the traced x-range (+margin),
            # so it ends where the painting ends it instead of looming behind other things
            rpts = np.asarray(rg["pts"], float)
            cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(rpts, axis=0), axis=1))])
            tot = float(cum[-1])
            uv, zc = crest(rg, 1.0)
            # per crest sample: 2 = in frame inside the traced range, 1 = off frame / behind (neutral), 0 = in frame outside
            state = [1 if (zc[i] <= 0.5 or not (0 <= uv[i][0] <= W)) else (2 if lo_u <= uv[i][0] <= hi_u else 0) for i in range(41)]
            if tot > 1e-6 and 0 in state and 2 in state:
                best, best_n, run = (0, 0), -1, None
                for i, st in enumerate(state + [0]):
                    if st and run is None:
                        run = i
                    elif not st and run is not None:
                        k = sum(1 for j in range(run, i) if state[j] == 2)     # the run that holds most traced samples
                        if k > best_n:
                            best, best_n = (run, i - 1), k
                        run = None
                a0, a1 = best[0] / 40.0, best[1] / 40.0
                if a1 - a0 >= 0.3 and (a0 > 0 or a1 < 1):
                    ts = np.linspace(a0 * tot, a1 * tot, max(3, len(rpts)))
                    new = [[round(float(np.interp(t, cum, rpts[:, 0])), 2), round(float(np.interp(t, cum, rpts[:, 1])), 2)] for t in ts]
                    rg["pts"] = np.array(new, float)
                    log.append({"ridge": rg["id"], "clip_arc": [round(a0, 3), round(a1, 3)], "length_m": [round(tot, 1), round((a1 - a0) * tot, 1)]})
                    self.autofix.append(f"G6 ridge {rg['id']}: plan clipped to arc {a0:.2f}-{a1:.2f} ({tot:.0f} -> {(a1 - a0) * tot:.0f} m) so its "
                                        f"painting-camera extent stays within the traced crest line ({c['id']}) +{margin_frac:.0%}")

            def overshoot(scale):
                uv, zc = crest(rg, scale)
                worst = -1e9
                for (u, v), z in zip(uv, zc):
                    if z <= 0.5 or not (0 <= u <= W) or v > H:
                        continue
                    if lo_u <= u <= hi_u or cx[0] <= u <= cx[-1]:
                        lim = float(np.interp(u, cx, cy))
                    else:                                       # past where the painting ends the ridge: keep falling away
                        e = 0 if u < cx[0] else -1
                        lim = float(cy[e]) + taper * (abs(u - cx[e]) - mar)
                    lim = min(lim, H) if np.isfinite(lim) else H
                    worst = max(worst, lim - v - tol)          # > 0: crest drawn above the painting's crest line
                return worst

            if overshoot(1.0) <= 0:
                continue
            lo, hi = 0.25, 1.0
            for _ in range(18):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if overshoot(mid) <= 0 else (lo, mid)
            old = float(rg["peak_y"])
            rg["peak_y"] = round(old * lo, 2)
            log.append({"ridge": rg["id"], "peak_y": [old, rg["peak_y"]], "residual_px": round(overshoot(1.0), 1)})
            self.autofix.append(f"G6 ridge {rg['id']}: peak_y {old:.1f} -> {rg['peak_y']:.1f} m so its painting-camera crest stays "
                                f"on / below the traced crest line ({c['id']})")
        # vertical extent: a traced line that is nearly flat (relief < flat_frac of its span) is a distant strip; its drawn
        # thickness is measured on the painting's own pixels below the line, and the model's crest may stand at most
        # strip_x times that above its own foot (ground under the crest) wherever it projects inside the traced range
        img = self._painting_lab()
        for rg in self.ridges:
            c = contours.get(str(rg["id"]).split("__")[0])
            if c is None or img is None:
                continue
            pts = sorted(c["points_px"])
            cx = np.array([q[0] for q in pts], float)
            cy = np.array([q[1] for q in pts], float)
            if cx[-1] - cx[0] < 1 or (cy.max() - cy.min()) > flat_frac * (cx[-1] - cx[0]):
                continue
            band = GR.strip_thickness(img, cx, cy)
            if band is None:
                continue
            cap = max(strip_x * band, 0.01 * H)

            # the visible foot = its own ground line, or the crest of any other ridge standing in front of it there
            fronts = []
            for o in self.ridges:
                if str(o["id"]).split("__")[0] == str(rg["id"]).split("__")[0]:
                    continue
                ou, oz = crest(o, 1.0)
                ok = oz > 0.5
                if ok.sum() >= 2:
                    order = np.argsort(ou[ok, 0])
                    fronts.append((ou[ok, 0][order], ou[ok, 1][order], oz[ok][order]))

            def extent(scale):
                uv, zc = crest(rg, scale)
                ub, _ = crest(rg, scale, base=True)
                e = 0.0
                for (u, v), (_, vb), z in zip(uv, ub, zc):
                    if not (z > 0.5 and cx[0] <= u <= cx[-1] and 0 <= v <= H):
                        continue
                    foot = vb
                    for fu, fv, fz in fronts:
                        if fu[0] <= u <= fu[-1] and float(np.interp(u, fu, fz)) < z:
                            foot = min(foot, float(np.interp(u, fu, fv)))
                    e = max(e, foot - v)
                return e

            e1 = extent(1.0)
            if e1 <= cap:
                continue
            lo, hi = 0.05, 1.0
            for _ in range(18):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if extent(mid) <= cap else (lo, mid)
            old = float(rg["peak_y"])
            rg["peak_y"] = round(old * lo, 2)
            log.append({"ridge": rg["id"], "strip_px": round(band, 1), "extent_px": [round(e1, 1), round(extent(1.0), 1)],
                        "peak_y": [old, rg["peak_y"]]})
            self.autofix.append(f"G6 ridge {rg['id']}: peak_y {old:.1f} -> {rg['peak_y']:.1f} m so its painting-camera height above "
                                f"its visible foot ({e1:.0f} px) stays within {strip_x:g}x the strip the painting draws ({band:.0f} px, {c['id']})")
        self.guard["G6"] = {"ridge_fits": log}
        if not log:
            self.passes.append(f"G6 painting view: {sum(1 for r in self.ridges if str(r['id']).split('__')[0] in contours)} ridge crests sit on / below their traced lines")

    # ---------- human-level shift-lens camera fit & diagram reprojection check ----------
    def anchor_points(self):
        pts = []
        for lm in self.landmarks:
            pmap = lm.get("parts_map", {})
            for a in lm["anchors"]:
                part = a.get("part", "top")
                if "." in part:
                    pid, sub = part.split(".", 1)
                    if pid in pmap:
                        pr = pmap[pid]
                        if sub == "base":
                            X = [pr["c"][0], pr["base"], pr["c"][1]]
                        elif sub == "eave":
                            X = [pr["c"][0], pr["base"] + pr["h"], pr["c"][1]]
                        elif sub == "roof_ridge":
                            X = [pr["c"][0], self._part_apex_y(pr), pr["c"][1]]
                        else:
                            X = [pr["c"][0], self._part_apex_y(pr), pr["c"][1]]
                        pts.append((np.array(X, float), np.array(a["px"], float), f"{lm['id']}.{part}"))
                        continue
                if part == "tower_top" and "tower" in lm:
                    X = [lm["tower"]["c"][0], lm["base"] + lm["tower"]["h"], lm["tower"]["c"][1]]
                elif part == "tower_top" and "bell_chamber" in pmap:
                    pr = pmap["bell_chamber"]
                    X = [pr["c"][0], self._part_apex_y(pr), pr["c"][1]]
                elif part == "base":
                    X = [lm["c"][0], lm["base"], lm["c"][1]]
                else:
                    X = [lm["c"][0], lm.get("apex_y", lm["base"] + lm["h"]), lm["c"][1]]
                pts.append((np.array(X, float), np.array(a["px"], float), f"{lm['id']}.{part}"))
        cam = self.spec.get("camera", {})
        ter = {t["id"]: t for t in self.terraces}
        for a in cam.get("anchors", []):
            x, z = self.xz(a["uv"])
            y = (ter[a["on"]]["y"] if a.get("on") in ter else self.walk_height(x, z)) + float(a.get("y_offset_m", 0))
            pts.append((np.array([x, y, z]), np.array(a["px"], float), a.get("note", "anchor")[:24]))
        return pts

    @staticmethod
    def _cam_basis(yaw, pitch):
        fwd = np.array([math.cos(pitch) * math.sin(yaw), math.sin(pitch), -math.cos(pitch) * math.cos(yaw)])
        right = np.cross(fwd, [0, 1, 0])
        right /= np.linalg.norm(right)
        up = np.cross(right, fwd)
        return fwd, right, up

    def project(self, params, X, size):
        ex, ey, ez, yaw, pitch, fov = params[:6]
        cy_offset = params[6] if len(params) > 6 else 0.0
        Wp, Hp = size
        fwd, right, up = self._cam_basis(yaw, pitch)
        rel = X - np.array([ex, ey, ez])
        zc = rel @ fwd
        f = (Hp / 2.0) / math.tan(math.radians(fov) / 2.0)
        u = Wp / 2.0 + f * (rel @ right) / np.maximum(zc, 0.1)
        v = Hp * (0.5 + cy_offset) - f * (rel @ up) / np.maximum(zc, 0.1)
        return np.stack([u, v], -1), zc

    def fit_camera(self):
        size = self.spec["painting"]["size_px"]
        pts = self.anchor_points()
        guess = self.spec.get("camera", {}).get("guess", {})
        gx, gz = self.xz(guess.get("from_uv", [0.5, 1.15]))
        ground_at_guess = self.walk_height(gx, gz)
        gy = ground_at_guess + float(guess.get("eye_rise_m", 2.0))
        max_eye_above = float(guess.get("max_eye_above_ground_m", 14.0))
        ey_lo = gy - 3.0
        ey_hi = gy + max_eye_above

        target = np.array([0.0, max(t["y"] for t in self.terraces) * 0.6, 0.0])
        d = target - np.array([gx, gy, gz])
        yaw0 = math.atan2(d[0], -d[2])
        pitch0 = math.atan2(d[1], math.hypot(d[0], d[2]))
        fov0 = float(guess.get("fov_deg", 40.0))
        p0 = np.array([gx, gy, gz, yaw0, pitch0, fov0, 0.0])
        self.camera = {
            "fitted": False, "eye": p0[:3].tolist(), "yaw": float(p0[3]),
            "pitch": float(p0[4]), "fov": float(p0[5]), "cy_offset": 0.0,
            "ground_at_guess_m": round(float(ground_at_guess), 2),
            "size_px": size, "anchors": [],
        }
        if len(pts) < 4:
            self.warnings.append(f"机位锚点只有 {len(pts)} 个，未拟合，使用初值")
            return
        X = np.array([p[0] for p in pts])
        U = np.array([p[1] for p in pts])

        lo_b = np.array([-self.W * 2.5, ey_lo, -self.D * 1.5, -math.pi, -0.85, 24.0, -0.36], dtype=float)
        hi_b = np.array([self.W * 2.5, ey_hi, self.D * 3.5, math.pi, 0.85, 68.0, 0.36], dtype=float)
        # optional: keep the painter where the architect says they stood (stops the fit from backing off
        # to reconcile non-linear painterly perspective by distance alone)
        mm = guess.get("max_move_m")
        if mm is not None:
            lo_b[0], hi_b[0] = gx - float(mm), gx + float(mm)
            lo_b[2], hi_b[2] = gz - float(mm), gz + float(mm)

        def res(p):
            uv, zc = self.project(p, X, size)
            r = (uv - U).ravel()
            behind = np.repeat(np.maximum(0, 1 - zc), 2) * 200.0
            prior = np.array([(p[5] - fov0) * 0.5, p[6] * 12.0])
            return np.concatenate([r + behind, prior])

        best = None
        for dy in (0.0, min(3.5, max_eye_above * 0.35), min(8.0, max_eye_above * 0.75)):
            for dz in ((0.0,) if mm is not None else (0.0, 22.0, 55.0)):
                for cy0 in (0.0, 0.14):
                    start = p0 + np.array([0.0, dy, dz, 0.0, 0.0, 0.0, cy0])
                    start = np.minimum(np.maximum(start, lo_b + 1e-4), hi_b - 1e-4)
                    r = least_squares(res, start, bounds=(lo_b, hi_b))
                    if best is None or r.cost < best.cost:
                        best = r
        uv, _ = self.project(best.x, X, size)
        err = np.linalg.norm(uv - U, axis=1)
        rms = float(np.sqrt((err ** 2).mean()))
        p = best.x
        self.camera = {
            "fitted": True, "eye": [float(v) for v in p[:3]],
            "yaw": float(p[3]), "pitch": float(p[4]), "fov": float(p[5]), "cy_offset": float(p[6]),
            "ground_at_guess_m": round(float(ground_at_guess), 2),
            "eye_above_guess_ground_m": round(float(p[1] - ground_at_guess), 2),
            "rms_px": rms, "size_px": size,
            "anchors": [{"name": n, "px": U[i].tolist(), "proj": uv[i].tolist(), "err": float(err[i])} for i, (_, _, n) in enumerate(pts)],
        }
        msg = (
            f"原画机位拟合：{len(pts)} 个锚点，RMS {rms:.1f} px（画宽 {size[0]}），"
            f"眼高 {p[1]:.1f} m（坡脚 +{p[1] - ground_at_guess:.1f} m），fov {p[5]:.1f}°，cy {p[6]:+.3f}"
        )
        (self.passes if rms < 0.05 * size[0] else self.warnings).append(msg)

    def _match_contour_target(self, ct):
        ter_map = {t["id"].lower(): t for t in self.terraces}
        rg_map = {r["id"].lower(): r for r in self.ridges}
        if ct.get("terrace") and str(ct["terrace"]).lower() in ter_map:
            return "terrace", ter_map[str(ct["terrace"]).lower()]
        if ct.get("ridge") and str(ct["ridge"]).lower() in rg_map:
            return "ridge", rg_map[str(ct["ridge"]).lower()]

        cid = str(ct.get("id", "")).lower()
        stem = cid[2:] if cid.startswith("c_") else cid
        if stem in ter_map:
            return "terrace", ter_map[stem]
        if stem in rg_map:
            return "ridge", rg_map[stem]
        if ct.get("kind") == "ridge":
            tok = stem.replace("_ridge", "").replace("ridge_", "")
            cands = [r for r in self.ridges if r["id"].lower() == tok or r["id"].lower().startswith(tok + "_")]
            if cands:
                cands.sort(key=lambda r: r["peak_y"], reverse=True)
                return "ridge", cands[0]
        return None, None

    def check_diagram_alignment(self):
        diag = self.spec.get("diagram")
        if not diag or not self.camera.get("fitted"):
            self.diagram_alignment = {"contours": [], "landmarks": [], "max_pct_height": 0.0, "ok": True}
            return

        Wp, Hp = [float(v) for v in self.spec["painting"]["size_px"]]
        p_cam = [*self.camera["eye"], self.camera["yaw"], self.camera["pitch"], self.camera["fov"], self.camera.get("cy_offset", 0.0)]
        cam_xz = np.array([self.camera["eye"][0], self.camera["eye"][2]], dtype=float)
        contour_reps = []
        max_pct = 0.0

        for ct in diag.get("contours", []):
            kind_t, target = self._match_contour_target(ct)
            if target is None:
                continue
            pts_2d = np.array(ct["points_px"], dtype=float)
            if len(pts_2d) < 2:
                continue
            order = np.argsort(pts_2d[:, 0])
            x2d, y2d = pts_2d[order, 0], pts_2d[order, 1]
            x_min, x_max = float(x2d.min()), float(x2d.max())

            pts3 = []
            if kind_t == "terrace":
                poly = target["poly"]
                # Ensure CCW in (x, z) so right-hand normal (dz, -dx) or (-dz, dx) points outward; test with MPath
                n_v = len(poly)
                for i in range(n_v):
                    a, b = poly[i], poly[(i + 1) % n_v]
                    seg = b - a
                    seg_l = float(np.linalg.norm(seg))
                    if seg_l < 1e-3:
                        continue
                    mid = (a + b) * 0.5
                    n_cand = np.array([-seg[1], seg[0]]) / seg_l
                    if target["path"].contains_point(mid + n_cand * 0.25):
                        n_cand = -n_cand
                    to_cam = cam_xz - mid
                    to_cam_l = float(np.linalg.norm(to_cam)) + 1e-6
                    if float(n_cand @ (to_cam / to_cam_l)) > 0.12:
                        for s_t in np.linspace(0.0, 1.0, max(5, int(seg_l / 3.0) + 2)):
                            xz_s = a * (1.0 - s_t) + b * s_t
                            pts3.append([xz_s[0], target["y"], xz_s[1]])
                if not pts3:
                    for xz_s in poly:
                        pts3.append([xz_s[0], target["y"], xz_s[1]])
            elif kind_t == "ridge":
                rpts = target["pts"]
                seg = np.diff(rpts, axis=0)
                lens = np.linalg.norm(seg, axis=1)
                total = max(float(lens.sum()), 1e-6)
                cum = np.concatenate([[0.0], np.cumsum(lens)])
                segs_n = 36
                end_r = float(target.get("end_ratio", 0.38))
                for si in range(segs_n + 1):
                    u_along = si / float(segs_n)
                    s_pos = u_along * total
                    rx = float(np.interp(s_pos, cum, rpts[:, 0]))
                    rz = float(np.interp(s_pos, cum, rpts[:, 1]))
                    along_env = math.sin(math.pi * u_along)
                    crest = float(target["peak_y"]) * (end_r + (1.0 - end_r) * along_env) - 1.5
                    pts3.append([rx, crest, rz])

            X3 = np.array(pts3, dtype=float)
            uv_p, zc = self.project(p_cam, X3, [Wp, Hp])
            mask = (zc > 0.5) & (uv_p[:, 0] >= max(0.0, x_min - 18.0)) & (uv_p[:, 0] <= min(Wp, x_max + 18.0))
            if not mask.any():
                mask = zc > 0.5
            if not mask.any():
                continue
            u_vis, v_vis = uv_p[mask, 0], uv_p[mask, 1]
            y_ref = np.interp(np.clip(u_vis, x_min, x_max), x2d, y2d)
            if ct.get("kind") == "foreground" and kind_t == "terrace":
                # Foreground base plane spans past bottom frame: verify diagram line falls within projected terrace span
                all_p = np.array([[xz_s[0], target["y"], xz_s[1]] for xz_s in target["poly"]], dtype=float)
                uv_all, zc_all = self.project(p_cam, all_p, [Wp, Hp])
                vis_all = uv_all[zc_all > 0.5, 1]
                lo_y = float(vis_all.min()) if len(vis_all) else float(v_vis.min())
                hi_y = float(vis_all.max()) if len(vis_all) else float(v_vis.max())
                med_y_ref = float(np.median(y_ref))
                clamped_y = min(max(med_y_ref, lo_y), hi_y)
                med_abs = abs(med_y_ref - clamped_y)
                med_signed = clamped_y - med_y_ref
                proj_med = round(clamped_y, 1)
            else:
                dy_arr = v_vis - y_ref
                med_abs = float(np.median(np.abs(dy_arr)))
                med_signed = float(np.median(dy_arr))
                proj_med = round(float(np.median(v_vis)), 1)
            pct_h = med_abs / Hp * 100.0
            max_pct = max(max_pct, pct_h)
            ok_c = pct_h <= 7.0
            contour_reps.append({
                "contour_id": ct["id"],
                "target_kind": kind_t,
                "target_id": target["id"],
                "diagram_y_median_px": round(float(np.median(y_ref)), 1),
                "projected_y_median_px": proj_med,
                "median_abs_dy_px": round(med_abs, 1),
                "signed_dy_px": round(med_signed, 1),
                "pct_height": round(pct_h, 2),
                "ok": ok_c,
            })
            if not ok_c:
                self.warnings.append(
                    f"图解重投影偏差超限：{ct['id']} → {target['id']} 中位偏差 {med_abs:.1f} px"
                    f"（画高 {pct_h:.1f}% > 7%，图解 y≈{np.median(y_ref):.0f} vs 模型 y≈{np.median(v_vis):.0f}）"
                )

        lm_reps = []
        lm_map = {l["id"]: l for l in self.landmarks}
        for mk in diag.get("landmark_markers", []):
            lm = lm_map.get(mk["id"])
            if lm is None:
                continue
            top_y = float(lm.get("apex_y", lm["base"] + lm["h"]))
            tx, tz = float(lm["c"][0]), float(lm["c"][1])
            if lm.get("parts"):
                top_part = max(lm["parts"], key=lambda pr: pr["apex_y"])
                tx, tz = float(top_part["c"][0]), float(top_part["c"][1])
            X_lm = np.array([[lm["c"][0], lm["base"], lm["c"][1]], [tx, top_y, tz]], dtype=float)
            uv_l, zc_l = self.project(p_cam, X_lm, [Wp, Hp])
            if (zc_l > 0.5).all():
                base_err = float(np.linalg.norm(uv_l[0] - np.array(mk["base_px"], float)))
                top_err = float(np.linalg.norm(uv_l[1] - np.array(mk["top_px"], float)))
                lm_reps.append({
                    "id": mk["id"],
                    "base_err_px": round(base_err, 1),
                    "top_err_px": round(top_err, 1),
                    "proj_top_px": [round(float(uv_l[1][0]), 1), round(float(uv_l[1][1]), 1)],
                })

        all_ok = all(r["ok"] for r in contour_reps)
        self.diagram_alignment = {
            "contours": contour_reps,
            "landmarks": lm_reps,
            "max_pct_height": round(max_pct, 2),
            "ok": all_ok,
        }
        if contour_reps and all_ok:
            self.passes.append(f"二维图解重投影对齐：{len(contour_reps)} 条边线/山脊最大偏差 {max_pct:.1f}% 画高（≤ 7%）")

    def raycast_px(self, px_x: float, px_y: float, terrace_id=None):
        """Cast ray from fitted camera through painting pixel (px_x, px_y) onto terrace plane or ground."""
        Wp, Hp = self.spec["painting"]["size_px"]
        eye = np.array(self.camera["eye"], dtype=float)
        fwd, right, up = self._cam_basis(self.camera["yaw"], self.camera["pitch"])
        f = (Hp / 2.0) / math.tan(math.radians(self.camera["fov"]) / 2.0)
        cy_off = float(self.camera.get("cy_offset", 0.0))
        dx_cam = (px_x - Wp / 2.0) / f
        dy_cam = (Hp * (0.5 + cy_off) - px_y) / f
        ray_dir = fwd + right * dx_cam + up * dy_cam
        ray_dir /= np.linalg.norm(ray_dir)

        if terrace_id:
            ter = next((t for t in self.terraces if t["id"] == terrace_id), None)
            if ter is None:
                raise ValueError(f"Unknown terrace_id: {terrace_id}")
            if abs(ray_dir[1]) < 1e-6:
                raise ValueError("Ray is horizontal relative to terrace plane")
            t_hit = (ter["y"] - eye[1]) / ray_dir[1]
            hit = eye + ray_dir * max(t_hit, 0.1)
            return {
                "px": [px_x, px_y], "uv": [round(v, 4) for v in self.uv_of([hit[0], hit[2]])],
                "world_xz": [round(float(hit[0]), 2), round(float(hit[2]), 2)],
                "y": round(float(ter["y"]), 2), "terrace": terrace_id,
            }

        best_hit = None
        for dist in np.linspace(4.0, max(self.W, self.D) * 3.0, 900):
            p = eye + ray_dir * dist
            gh = self.ground_or0(p[0], p[2])
            if p[1] <= gh:
                best_hit = (p[0], gh, p[2])
                break
        if best_hit is None:
            t_hit = (0.0 - eye[1]) / (ray_dir[1] if abs(ray_dir[1]) > 1e-5 else -0.1)
            p = eye + ray_dir * max(t_hit, 10.0)
            best_hit = (p[0], 0.0, p[2])
        tid = self.terrace_at(best_hit[0], best_hit[2])
        return {
            "px": [px_x, px_y],
            "uv": [round(v, 4) for v in self.uv_of([best_hit[0], best_hit[2]])],
            "world_xz": [round(float(best_hit[0]), 2), round(float(best_hit[2]), 2)],
            "y": round(float(best_hit[1]), 2),
            "terrace": tid,
        }

    # ---------- outputs & drawings ----------
    def build_scene_info(self):
        Wp, Hp = self.spec["painting"]["size_px"]
        p_cam = [*self.camera["eye"], self.camera["yaw"], self.camera["pitch"], self.camera["fov"], self.camera.get("cy_offset", 0.0)]
        lm_info = []
        for l in self.landmarks:
            parts = l.get("parts") or [l]
            xs, zs, ys = [], [], []
            for pr in parts:
                for cx, cz in self.box_corners(pr["c"], pr["yaw"], pr["w"], pr["d"]):
                    xs.append(cx); zs.append(cz)
                ys.extend([pr["base"], pr.get("apex_y", pr["base"] + pr["h"])])
            box_3d = np.array([[x, y, z] for x in (min(xs), max(xs)) for y in (min(ys), max(ys)) for z in (min(zs), max(zs))])
            uv_px, zc = self.project(p_cam, box_3d, [Wp, Hp])
            vis = uv_px[zc > 0.1]
            px_bbox = [round(float(vis[:, 0].min()), 1), round(float(vis[:, 1].min()), 1),
                       round(float(vis[:, 0].max()), 1), round(float(vis[:, 1].max()), 1)] if len(vis) else None
            lm_info.append({
                "id": l["id"], "type": l["type"], "part_count": len(parts),
                "world_aabb_min": [round(min(xs), 2), round(min(ys), 2), round(min(zs), 2)],
                "world_aabb_max": [round(max(xs), 2), round(max(ys), 2), round(max(zs), 2)],
                "projected_px_bbox": px_bbox,
                "provenance": l.get("provenance", ""),
            })
        ter_info = []
        for t in self.terraces:
            poly = t["poly"]
            area = 0.5 * abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly))))
            ter_info.append({"id": t["id"], "label": t["label"], "y_m": round(t["y"], 2), "area_m2": round(float(area), 1), "edge": t["edge"]})
        return {
            "schema": "coldstart-scene-info-1",
            "camera": {
                "fitted": self.camera.get("fitted", False),
                "eye": [round(float(v), 2) for v in self.camera.get("eye", [0, 0, 0])],
                "eye_above_guess_ground_m": self.camera.get("eye_above_guess_ground_m", 0.0),
                "rms_px": round(float(self.camera.get("rms_px", 0.0)), 2),
                "rms_pct_width": round(float(self.camera.get("rms_px", 0.0)) / float(Wp) * 100.0, 2),
                "fov_deg": round(float(self.camera.get("fov", 40.0)), 2),
                "cy_offset": round(float(self.camera.get("cy_offset", 0.0)), 4),
            },
            "diagram_alignment": self.diagram_alignment,
            "terraces": ter_info,
            "landmarks": lm_info,
            "building_rules": self.rule_diagnostics,
            "counts": {
                "terraces": len(self.terraces), "ridges": len(self.ridges), "water": len(self.water),
                "streets": len(self.streets), "buildings": len(self.buildings),
                "landmarks": len(self.landmarks), "trees": len(self.trees),
            },
            "walk": {k: v for k, v in self.walk.items() if k != "waypoints"},
        }

    def write(self):
        out = self.folder / "build"
        out.mkdir(exist_ok=True)
        clean = lambda arr: [[round(float(a), 3) for a in p] for p in arr]
        lm_out = []
        for l in self.landmarks:
            d = {k: v for k, v in l.items() if k not in ("anchors", "r", "provenance", "parts_map")}
            lm_out.append(d)
        b_keys = (
            "id", "rule", "c", "yaw", "w", "d", "base", "foot", "h", "roof", "pitch",
            "ridge_along_w", "front_face", "eave_m", "ground_interface", "chimney",
            "wall", "roof_color", "plinth_color", "shell_thickness_m", "hip_ratio", "camber", "roof_jitter",
            "plinth", "plinth_h_m", "opening_depth_m", "opening_frame", "tissue", "hinterland",
        )
        layout = {
            "schema": "coldstart-layout-1",
            "extent_m": [self.W, self.D],
            "palette": self.spec.get("palette", {}),
            "terraces": [{"id": t["id"], "y": t["y"], "poly": clean(t["poly"]), "edge": t["edge"], "label": t["label"], **{k: t[k] for k in EDGE_KEYS if k in t},
                          **({"hillside": True, "y_front": round(t["y_front"], 3), "z_back": round(t["z_back"], 3), "z_front": round(t["z_front"], 3)} if t.get("hillside") else {}),
                          **({"hillside_skin": True} if t.get("hillside_skin") else {})} for t in self.terraces],
            "ridges": [{
                "id": r["id"], "pts": clean(r["pts"]), "peak_y": round(r["peak_y"], 2),
                "width_m": r["width_m"], "end_ratio": r["end_ratio"],
                "color": r["color"], "crest_color": r["crest_color"],
                "crest_noise_m": r.get("crest_noise_m", 0.0), "haze": r.get("haze_auto", 0.0), "seed": r.get("seed", 0.0),
                "spur_m": r.get("spur_m", 0.0), "peak_at": r.get("peak_at", 0.5), "end_taper": r.get("end_taper", 0.32),
            } for r in self.ridges_with_lookback()],
            "hill": self.hill(),
            "water": [{
                "id": w["id"], "poly": clean(w["poly"]), "level_m": w["level_m"],
                "color": w["color"], "shallow_color": w["shallow_color"],
                "boats": w["boats"], "mooring_poles": w["mooring_poles"],
            } for w in self.water],
            "streets": [{
                "id": s["id"], "kind": s["kind"], "width": s["width"], "pts": clean(s["pts"]),
                "y": [round(float(v), 3) for v in s["y"]],
                "ground": [round(float(v), 3) for v in s["raw_ground"]],
                "arch_rise_m": s["arch_rise_m"],
                "bridge_style": s["bridge_style"],
                "deck_color": s["deck_color"],
                "railing_color": s["railing_color"],
                **{k: s[k] for k in BRIDGE_KEYS + ("vista_target", "role", "deck_profile", "rail_h_m") if k in s},
            } for s in self.streets],
            "terrain_base": getattr(self, "terrain_base", None),
            "hedges": self.hedges,
            "enclosure": self.enclosure,
            "buildings": [{k: b[k] for k in b_keys if k in b} for b in self.buildings],
            "landmarks": lm_out,
            "trees": [{k: t[k] for k in ("group", "type", "c", "y", "h", "color", "crown") if k in t} for t in self.trees],
            "sections": [{"id": sc.get("id", f"sec_{i}"), "a": [round(float(v), 3) for v in self.xz(sc["from_uv"])],
                          "b": [round(float(v), 3) for v in self.xz(sc["to_uv"])]}
                         for i, sc in enumerate(self.spec.get("sections", []) or []) if sc.get("from_uv") and sc.get("to_uv")],
            "style": self.style(),
            "textures": json.loads((self.folder / "textures" / "textures.json").read_text(encoding="utf-8")) if (self.folder / "textures" / "textures.json").exists() else {},
            "camera": self.camera,
            "walk": self.walk,
            "hinterland": getattr(self, "hinterland", {"triggered": False}),
        }
        (out / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=1), encoding="utf-8")
        scene_info = self.build_scene_info()
        (out / "scene_info.json").write_text(json.dumps(scene_info, ensure_ascii=False, indent=2), encoding="utf-8")
        checks = {
            "errors": self.errors, "warnings": self.warnings, "passes": self.passes, "autofix": self.autofix,
            "counts": scene_info["counts"],
            "diagram_alignment": self.diagram_alignment,
        }
        (out / "checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
        self.draw(out)
        self.draw_provenance_map(out)
        self.draw_diagram(out)
        return checks

    def ridges_with_lookback(self):
        """Atmospheric haze by depth order (nearest ridge 0, farthest up to 0.45 unless set) and, when the spec has
        ridges, an automatic far ridge behind the painter so the lookback view meets hills instead of a flat disc."""
        out = [dict(r) for r in self.ridges]
        if not out or not self.camera:
            return out
        eye = np.array([self.camera["eye"][0], self.camera["eye"][2]])
        # depth layers: a ridge with layers = n gets n-1 echoes further from the painter, higher, rougher and hazier,
        # so a distant range reads as overlapping 3D crests instead of one flat slab
        echoes = []
        for r in out:
            n = max(1, min(3, int(r.get("layers", 1))))
            away = r["pts"].mean(0) - eye
            away = away / (np.linalg.norm(away) or 1.0)
            for k in range(1, n):
                e = dict(r)
                e["id"] = f"{r['id']}__layer{k + 1}"
                e["pts"] = r["pts"] + away * r["width_m"] * 0.55 * k + np.array([away[1], -away[0]]) * r["width_m"] * 0.18 * (1 if k % 2 else -1)
                e["peak_y"] = r["peak_y"] * (1.0 + 0.14 * k)
                e["crest_noise_m"] = r.get("crest_noise_m", 0.0) * (1.0 + 0.3 * k) + 1.0
                e["spur_m"] = r.get("spur_m", 0.0) * (1.0 + 0.2 * k)
                e["peak_at"] = min(0.85, max(0.15, r.get("peak_at", 0.5) + (0.12 if k % 2 else -0.12)))
                e["layers"] = 1
                e["haze"] = None
                e["seed"] = r.get("seed", 0.0) + 3.3 * k
                echoes.append(e)
        out += echoes
        dists = [float(np.linalg.norm(r["pts"].mean(0) - eye)) for r in out]
        order = np.argsort(dists)
        for rank, i in enumerate(order):
            auto = 0.45 * rank / max(len(out) - 1, 1)
            out[i]["haze_auto"] = float(out[i]["haze"]) if out[i].get("haze") is not None else auto
        if self.spec.get("auto_lookback_ridge", True):
            yaw = self.camera["yaw"]
            fwd = np.array([math.sin(yaw), -math.cos(yaw)])
            right = np.array([math.cos(yaw), math.sin(yaw)])
            diag = float(math.hypot(self.W, self.D))
            c = eye - fwd * diag * 0.95
            pts = np.array([c - right * diag * 1.1, c - right * diag * 0.35 - fwd * diag * 0.12,
                            c + right * diag * 0.4 + fwd * diag * 0.05, c + right * diag * 1.1])
            top_y = max(t["y"] for t in self.terraces) if self.terraces else 0.0
            col = self.spec.get("palette", {}).get("ridge_far", self.spec.get("palette", {}).get("hill", "#7f8f6c"))
            out.append({"id": "auto_lookback_ridge", "pts": pts, "peak_y": top_y + 0.32 * diag * 0.35 + 12.0,
                        "width_m": diag * 0.30, "end_ratio": 0.55, "color": col, "crest_color": "",
                        "crest_noise_m": 3.0, "haze_auto": 0.40, "seed": 9.1})
        return out

    STYLE_DEFAULTS = {
        "ink_outline_strength": 0.0, "ink_width_px": 1.2, "ink_color": "#2a2622",
        "shadow_value": 0.64, "shadow_cool": 0.22, "shadow_hue_shift_deg": 0.0,
        "shade_bands": 0.0, "brush_facet": 0.0, "bokashi_band": 0.0,
        "canvas_tooth": 0.0, "edge_reserve": 0.0, "wet_ground_reflect": 0.0, "local_warm_glow": 0.0, "foliage_massing": 0.0, "texture_strength": 0.0, "texture_hue": 0.35, "foliage_ragged": 0.0,
        "roof_saturation": 1.0, "roof_tone_var": 0.0, "stone_tint": "", "stone_tint_mix": 0.0,
        "foliage_mid": "", "foliage_lift": 0.0, "foliage_floor": 0.0, "foliage_tex_contrast": 1.0,
    }

    def painting_tones(self):
        """Generic palette probes from the painting itself: warm earth / ochre midtone and foliage midtone (#hex)."""
        from PIL import Image
        f = self.folder / self.spec.get("painting", {}).get("file", "painting.jpg")
        a = np.asarray(Image.open(f).convert("RGB").resize((360, 360)), dtype=np.float32) / 255
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        out = {}
        m = (r > g) & (g > b) & ((r - b) > 0.08) & (lum > 0.45) & (lum < 0.72)
        if m.sum() > 80:
            out["stone_tint"] = "#%02x%02x%02x" % tuple(int(v * 255) for v in np.median(a[m], 0))
        fm = (g > r) & (g > b) & ((a.max(-1) - a.min(-1)) > 0.04)
        if fm.sum() > 80:
            fl = lum[fm]
            lo, hi = np.percentile(fl, 35), np.percentile(fl, 75)
            mm = fm & (lum >= lo) & (lum <= hi)
            out["foliage_mid"] = "#%02x%02x%02x" % tuple(int(v * 255) for v in np.median(a[mm], 0))
        return out

    def style(self):
        """Rendering-layer style block: defaults <- visual_inventory estimate (if built) <- spec.style."""
        st = dict(self.STYLE_DEFAULTS)
        src = {k: "default" for k in st}
        inv = self.folder / "build" / "visual_inventory.json"
        if inv.exists():
            est = json.loads(inv.read_text(encoding="utf-8")).get("style_estimate", {})
            for k, v in est.items():
                if k in st:
                    st[k] = v; src[k] = "visual_inventory"
        for k, v in self.spec.get("style", {}).items():
            st[k] = v; src[k] = "spec"
        if "auto" in (st.get("stone_tint"), st.get("foliage_mid")):
            try:
                tones = self.painting_tones()
            except Exception as e:      # no painting / unreadable: keep shader defaults
                tones = {}
                self.warnings.append(f"style auto tones unavailable: {type(e).__name__}")
            for k in ("stone_tint", "foliage_mid"):
                if st.get(k) == "auto":
                    st[k] = tones.get(k, ""); src[k] = "painting_auto"
        st["_source"] = src
        return st

    def hill(self):
        h = self.spec.get("hill")
        if not h:
            return None
        x, z = self.xz(h.get("peak_uv", [0.4, -0.3]))
        top = max(t["y"] for t in self.terraces)
        return {"c": [float(x), float(z)], "y": top + float(h.get("peak_rise_m", 20)), "r": max(self.W, self.D) * 0.9}

    def draw_provenance_map(self, out: Path):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon
        from matplotlib.lines import Line2D
        from matplotlib.ticker import MultipleLocator
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        pcol = lambda tag: PROV_COLORS.get(str(tag).strip(), "#6c757d")
        counts = {"原画可见": 0, "根据原画推断": 0, "新增设计": 0}
        bump = lambda tag: counts.__setitem__(tag, counts[tag] + 1) if tag in counts else None

        fig, ax = plt.subplots(figsize=(9, 9))
        ax.set_facecolor("#f8f5ee")

        for t in self.terraces:
            c = pcol(t["provenance"]); bump(t["provenance"])
            ax.add_patch(Polygon(t["poly"], closed=True, fc=c, ec=c, alpha=0.14, lw=1.6))
            ctr = t["poly"].mean(0)
            ax.text(ctr[0], ctr[1], f"{t['id']} (+{t['y']:.1f}m)", ha="center", va="center", fontsize=7.5, color="#333", alpha=0.8)

        for w in self.water:
            c = pcol(w["provenance"]); bump(w["provenance"])
            ax.add_patch(Polygon(w["poly"], closed=True, fc=c, ec=c, alpha=0.28, lw=1.5, hatch="//"))

        for rg in self.ridges:
            c = pcol(rg["provenance"]); bump(rg["provenance"])
            ax.plot(rg["pts"][:, 0], rg["pts"][:, 1], "-.", color=c, lw=2.2, alpha=0.85)

        for s in self.streets:
            c = pcol(s["provenance"]); bump(s["provenance"])
            ls = ":" if s["kind"] == "stair" else ("--" if s["kind"] == "bridge" else "-")
            ax.plot(s["pts"][:, 0], s["pts"][:, 1], ls, color=c, lw=max(1.6, s["width"] * 0.85), alpha=0.82, solid_capstyle="round")

        for tr in self.trees:
            c = pcol(tr.get("provenance", "")); bump(tr.get("provenance", ""))
            ax.add_patch(plt.Circle(tr["c"], 1.1 if tr["type"] == "cypress" else 2.0, fc=c, ec="none", alpha=0.45))

        for b in self.buildings:
            c = pcol(b["provenance"]); bump(b["provenance"])
            ax.add_patch(Polygon(self.box_corners(b["c"], b["yaw"], b["w"], b["d"]), closed=True, fc=c, ec="#222", lw=0.45, alpha=0.86))

        for lm in self.landmarks:
            c = pcol(lm["provenance"]); bump(lm["provenance"])
            for p in (lm.get("parts") or [lm]):
                ax.add_patch(Polygon(self.box_corners(p["c"], p["yaw"], p["w"], p["d"]), closed=True, fc=c, ec="#111", lw=1.2, alpha=0.96))
            ax.text(lm["c"][0], lm["c"][1], lm["id"], ha="center", va="center", fontsize=8, fontweight="bold",
                    color="white", bbox=dict(boxstyle="round,pad=0.15", fc="#111", ec="none", alpha=0.65))

        handles = [
            Polygon([[0, 0]], fc="#d9480f", ec="#111", lw=0.6, label=f"原画可见 ({counts['原画可见']})"),
            Polygon([[0, 0]], fc="#e67700", ec="#111", lw=0.6, label=f"根据原画推断 ({counts['根据原画推断']})"),
            Polygon([[0, 0]], fc="#1c7ed6", ec="#111", lw=0.6, label=f"新增设计 ({counts['新增设计']})"),
            Line2D([0], [0], color="#444", lw=2, ls=":", label="台阶 / 桥梁虚线"),
        ]
        ax.legend(handles=handles, loc="upper right", fontsize=8.5, framealpha=0.92)
        ax.xaxis.set_major_locator(MultipleLocator(20))
        ax.yaxis.set_major_locator(MultipleLocator(20))
        ax.grid(True, alpha=0.25, lw=0.6)
        ax.set_aspect("equal")
        ax.set_xlim(-self.W / 2 - 12, self.W / 2 + 12)
        lim_z = [-self.D / 2 - 12, max(self.D / 2 + 12, (self.camera.get("eye") or [0, 0, 0])[2] + 10)]
        ax.set_ylim(lim_z[1], lim_z[0])
        ax.set_xlabel("x (m 东)"); ax.set_ylabel("z (m 南)")
        ax.set_title("三色来源诚实度总图（暖红=原画可见，琥珀=推断，湖蓝=新增设计）")
        fig.savefig(out / "provenance_map.png", dpi=115, bbox_inches="tight")
        plt.close(fig)

    def draw_diagram(self, out: Path):
        diag = self.spec.get("diagram")
        if not diag:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon as MplPoly
        from matplotlib.lines import Line2D
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
        from PIL import Image
        img = Image.open(self.folder / self.spec["painting"]["file"])
        Wp, Hp = img.size
        fig, ax = plt.subplots(figsize=(8, 8 * Hp / Wp))
        ax.imshow(img, alpha=0.88)

        for fz in diag.get("fabric_zones", []):
            pts = np.array(fz["polygon_px"], dtype=float)
            kind = fz.get("kind", "buildings")
            fc = {"buildings": "#f97316", "foliage": "#22c55e", "void": "#38bdf8", "water": "#0284c7"}.get(kind, "#eab308")
            ax.add_patch(MplPoly(pts, closed=True, fc=fc, ec=fc, alpha=0.22, lw=1.2))
            ctr = pts.mean(0)
            ax.text(ctr[0], ctr[1], fz.get("label", fz["id"]), fontsize=7, color="#111", ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.65))
            if "ridge_dir_deg" in fz and kind == "buildings":
                ang = math.radians(fz["ridge_dir_deg"])
                dx, dy = math.cos(ang) * 28, math.sin(ang) * 10
                ax.annotate("", xy=(ctr[0] + dx, ctr[1] + dy + 14), xytext=(ctr[0] - dx, ctr[1] - dy + 14),
                            arrowprops=dict(arrowstyle="->", color="white", lw=2.0))

        ck_colors = {"terrace_edge": "#f59e0b", "water_edge": "#06b6d4", "ridge": "#8b5cf6", "foreground": "#84cc16"}
        for ct in diag.get("contours", []):
            pts = np.array(ct["points_px"], dtype=float)
            col = ck_colors.get(ct.get("kind", "terrace_edge"), "#f59e0b")
            ax.plot(pts[:, 0], pts[:, 1], "-", color=col, lw=2.2)
            ax.text(pts[0][0], pts[0][1] - 4, ct.get("id", ""), fontsize=7, color=col, fontweight="bold",
                    bbox=dict(boxstyle="square,pad=0.1", fc="black", ec="none", alpha=0.45))

        for sl in diag.get("sightlines", []):
            a, b = sl["from_px"], sl["to_px"]
            ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="->", color="#ef4444", lw=2.0, ls="--"))
            ax.text((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, sl.get("label", sl["id"]), fontsize=7, color="#b91c1c",
                    bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none", alpha=0.65))

        for lm in diag.get("landmark_markers", []):
            bx, by = lm["base_px"]
            tx, ty = lm["top_px"]
            ax.plot([bx, tx], [by, ty], "-", color="#dc2626", lw=2.6)
            ax.plot(bx, by, "o", color="#dc2626", ms=5)
            ax.plot(tx, ty, "^", color="#dc2626", ms=7)
            ax.text(tx + 6, ty + 4, lm.get("label", lm["id"]), fontsize=8, color="#991b1b", fontweight="bold",
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="#dc2626", alpha=0.8))

        handles = [
            Line2D([0], [0], color="#f59e0b", lw=2, label="台地边线"),
            Line2D([0], [0], color="#8b5cf6", lw=2, label="山脊轮廓"),
            Line2D([0], [0], color="#06b6d4", lw=2, label="水岸边线"),
            Line2D([0], [0], color="#ef4444", lw=2, ls="--", label="视廊与地标"),
            MplPoly([[0, 0]], fc="#f97316", alpha=0.4, label="屋群肌理"),
            MplPoly([[0, 0]], fc="#22c55e", alpha=0.4, label="绿带植被"),
        ]
        ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=3, fontsize=8, frameon=True)
        ax.set_xlim(0, Wp); ax.set_ylim(Hp, 0)
        ax.set_xlabel("x (px)"); ax.set_ylabel("y (px)")
        fig.savefig(out / "diagram_on_painting.png", dpi=120, bbox_inches="tight")
        plt.close(fig)

    def draw_uv_grid(self):
        out = self.folder / "build"
        out.mkdir(exist_ok=True)
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from PIL import Image
        img = Image.open(self.folder / self.spec["painting"]["file"])
        Wp, Hp = img.size
        size = [Wp, Hp]
        p = [*self.camera["eye"], self.camera["yaw"], self.camera["pitch"], self.camera["fov"], self.camera.get("cy_offset", 0.0)]
        fig, ax = plt.subplots(figsize=(8, 8 * Hp / Wp))
        ax.imshow(img, alpha=0.85)
        us = np.linspace(0.0, 1.0, 11)
        vs = np.linspace(0.0, 1.0, 11)
        for u in us:
            pts3 = []
            for v in np.linspace(0.0, 1.0, 41):
                x, z = self.xz([u, v])
                pts3.append([x, self.ground_or0(x, z), z])
            uv, zc = self.project(p, np.array(pts3), size)
            m = zc > 0.5
            if m.sum() > 1:
                ax.plot(uv[m, 0], uv[m, 1], "-", color="#00e5ff", lw=0.8, alpha=0.75)
                in_frame = m & (uv[:, 0] >= 10) & (uv[:, 0] <= Wp - 30) & (uv[:, 1] >= 15) & (uv[:, 1] <= Hp - 15)
                if in_frame.any():
                    mid = np.where(in_frame)[0][len(np.where(in_frame)[0]) // 2]
                    ax.text(uv[mid, 0], uv[mid, 1], f"u={u:.1f}", fontsize=6, color="#00e5ff", bbox=dict(fc="black", alpha=0.35, ec="none", pad=0.5))
        for v in vs:
            pts3 = []
            for u in np.linspace(0.0, 1.0, 41):
                x, z = self.xz([u, v])
                pts3.append([x, self.ground_or0(x, z), z])
            uv, zc = self.project(p, np.array(pts3), size)
            m = zc > 0.5
            if m.sum() > 1:
                ax.plot(uv[m, 0], uv[m, 1], "-", color="#ffea00", lw=0.8, alpha=0.75)
                in_frame = m & (uv[:, 0] >= 10) & (uv[:, 0] <= Wp - 35) & (uv[:, 1] >= 15) & (uv[:, 1] <= Hp - 15)
                if in_frame.any():
                    mid = np.where(in_frame)[0][0]
                    ax.text(uv[mid, 0], uv[mid, 1], f"v={v:.1f}", fontsize=6, color="#ffea00", bbox=dict(fc="black", alpha=0.35, ec="none", pad=0.5))
        ax.set_xlim(0, Wp); ax.set_ylim(Hp, 0); ax.axis("off")
        ax.set_title("UV 反投网格（青=u 东西，黄=v 远近）")
        fig.savefig(out / "uv_guide.png", dpi=120, bbox_inches="tight")
        plt.close(fig)

    def draw_side_by_side(self):
        from PIL import Image
        out = self.folder / "build"
        paint_path = self.folder / self.spec["painting"]["file"]
        shot_path = out / "shots" / "painting.png"
        if not shot_path.exists():
            raise FileNotFoundError(f"Missing render shot: {shot_path}")
        im1 = Image.open(paint_path).convert("RGB")
        im2 = Image.open(shot_path).convert("RGB")
        H = max(im1.height, im2.height)
        im1r = im1.resize((round(im1.width * H / im1.height), H), Image.Resampling.LANCZOS)
        im2r = im2.resize((round(im2.width * H / im2.height), H), Image.Resampling.LANCZOS)
        gap = 8
        canvas = Image.new("RGB", (im1r.width + gap + im2r.width, H), (245, 240, 230))
        canvas.paste(im1r, (0, 0))
        canvas.paste(im2r, (im1r.width + gap, 0))
        canvas.save(out / "side_by_side.png")
        self.draw_review_sheet()

    def draw_review_sheet(self):
        """30-second human check board. Top: painting | 2D reading overlay | 3D reprojection overlay | styled render.
        Bottom: figure-ground plan + key sections."""
        from PIL import Image, ImageDraw
        out = self.folder / "build"
        tiles_top = [("1 painting", self.folder / self.spec["painting"]["file"]), ("2 diagram_on_painting", out / "diagram_on_painting.png"),
                     ("3 camera_overlay", out / "camera_overlay.png"), ("4 render (style on)", out / "shots" / "painting.png")]
        tiles_bot = [("plan (figure-ground)", out / "plan.png"), ("sections", out / "sections.png")]
        TH = 720

        def load(pth, h):
            if not pth.exists():
                im = Image.new("RGB", (int(h * 0.75), h), (220, 215, 205))
                ImageDraw.Draw(im).text((10, 10), f"missing {pth.name}", fill=(120, 0, 0))
                return im
            im = Image.open(pth).convert("RGB")
            return im.resize((max(1, round(im.width * h / im.height)), h), Image.Resampling.LANCZOS)

        top = [(t, load(pth, TH)) for t, pth in tiles_top]
        bot = [(t, load(pth, TH)) for t, pth in tiles_bot]
        gap, pad = 10, 34
        W = max(sum(im.width for _, im in top) + gap * 3, sum(im.width for _, im in bot) + gap)
        sheet = Image.new("RGB", (W, 2 * (TH + pad) + gap), (246, 242, 234))
        d = ImageDraw.Draw(sheet)
        for row, tiles in ((0, top), (1, bot)):
            x = 0
            y0 = row * (TH + pad + gap)
            for title, im in tiles:
                d.text((x + 6, y0 + 8), title, fill=(40, 30, 20))
                sheet.paste(im, (x, y0 + pad))
                x += im.width + gap
        sheet.save(out / "review_sheet.png")

    def draw(self, out: Path):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon
        from matplotlib.ticker import MultipleLocator
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        # --- plan (Nolli figure-ground + levels + 10m grid) ---
        fig, ax = plt.subplots(figsize=(9, 9))
        ys = [t["y"] for t in self.terraces]
        cmap = plt.get_cmap("YlOrBr")
        for t in self.terraces:
            k = (t["y"] - min(ys)) / (max(ys) - min(ys) + 1e-6)
            ax.add_patch(Polygon(t["poly"], closed=True, fc=cmap(0.15 + 0.55 * k), ec="#7a5a3a", lw=1.4 if t["edge"] == "retaining_wall" else 0.5))
            c = t["poly"].mean(0)
            ax.text(c[0], c[1], f"{t['id']}\n+{t['y']:.1f}m", ha="center", va="center", fontsize=8, color="#5a3a1a")
        for w in self.water:
            ax.add_patch(Polygon(w["poly"], closed=True, fc="#6baed6", ec="#2171b5", lw=1.2, alpha=0.75))
        for nb in self.no_build_zones:
            ec = "#7c3aed" if nb["kind"] == "sightline_cone" else "#0284c7"
            fc = "#ddd6fe" if nb["kind"] == "sightline_cone" else "#bae6fd"
            ax.add_patch(Polygon(nb["poly"], closed=True, fc=fc, ec=ec, lw=1.0, ls="--", alpha=0.24))
        for rg in self.ridges:
            ax.plot(rg["pts"][:, 0], rg["pts"][:, 1], "-.", color="#4d7c0f", lw=2.0, label=f"山脊 {rg['id']}")
        for s in self.streets:
            col = {"stair": "#c0392b", "ramp": "#d35400", "bridge": "#7a4a1f"}.get(s["kind"], "#555")
            ax.plot(s["pts"][:, 0], s["pts"][:, 1], color=col, lw=max(1.2, s["width"] * 0.9), alpha=0.65, solid_capstyle="round")
            ax.text(*s["pts"][len(s["pts"]) // 2], s["id"], fontsize=7, color=col)
        for b in self.buildings:
            ax.add_patch(Polygon(self.box_corners(b["c"], b["yaw"], b["w"], b["d"]), closed=True, fc="#222", ec="none"))
        for lm in self.landmarks:
            parts = lm.get("parts") or [lm]
            for p in parts:
                ax.add_patch(Polygon(self.box_corners(p["c"], p["yaw"], p["w"], p["d"]), closed=True, fc="#991b1b", ec="#450a0a", lw=0.6))
        for tr in self.trees:
            ax.add_patch(plt.Circle(tr["c"], 1.2 if tr["type"] == "cypress" else 2.2, color="#3f6b35", alpha=0.6))
        if self.walk.get("waypoints"):
            w = np.array([[p["x"], p["z"]] for p in self.walk["waypoints"]])
            ax.plot(w[:, 0], w[:, 1], "--", color="#1f77b4", lw=2, label="步行路线")
            ax.legend(loc="lower right", fontsize=8)
        if self.camera.get("eye"):
            e = self.camera["eye"]
            ax.plot(e[0], e[2], "^", color="#1f77b4", ms=12)
            ax.annotate("画家机位", (e[0], e[2]), fontsize=8)
        ax.xaxis.set_major_locator(MultipleLocator(20))
        ax.yaxis.set_major_locator(MultipleLocator(20))
        ax.xaxis.set_minor_locator(MultipleLocator(10))
        ax.yaxis.set_minor_locator(MultipleLocator(10))
        ax.grid(True, which="both", alpha=0.25, lw=0.6)
        ax.set_aspect("equal")
        ax.set_xlim(-self.W / 2 - 10, self.W / 2 + 10)
        lim_z = [-self.D / 2 - 10, max(self.D / 2 + 10, (self.camera.get("eye") or [0, 0, 0])[2] + 10)]
        ax.set_ylim(lim_z[1], lim_z[0])
        ax.set_xlabel("x (m 东)"); ax.set_ylabel("z (m 南)")
        ax.set_title("Nolli 图底总图（黑=建筑，红=地标，网格=10 m；上方=远处）")
        fig.savefig(out / "plan.png", dpi=110, bbox_inches="tight")
        plt.close(fig)

        # --- sections ---
        secs = self.spec.get("sections", [])
        if secs:
            fig, axs = plt.subplots(len(secs), 1, figsize=(10, 3.2 * len(secs)), squeeze=False)
            for ax, sec in zip(axs[:, 0], secs):
                a, b = self.xz(sec["from_uv"]), self.xz(sec["to_uv"])
                L = float(np.linalg.norm(b - a))
                n = int(L / 0.5) + 2
                ts = np.linspace(0, 1, n)
                P = a[None] + (b - a)[None] * ts[:, None]
                g = [self.walk_height(*p) for p in P]
                ax.fill_between(ts * L, -2, g, color="#c9b48a")
                # Plot 3D sightline envelope if section intersects a sightline_cone
                s_caps = [self.sightline_cap_at(*p) for p in P]
                if any(v < math.inf for v in s_caps):
                    cap_arr = np.array([v if v < math.inf else np.nan for v in s_caps])
                    ax.plot(ts * L, cap_arr, "--", color="#7c3aed", lw=1.4, label="三维视线包络")
                for bl in self.buildings:
                    c = np.array(bl["c"])
                    t = np.clip(((c - a) @ (b - a)) / (L * L), 0, 1)
                    if np.linalg.norm(a + (b - a) * t - c) < max(bl["w"], bl["d"]) * 0.55:
                        ax.bar(t * L, bl["h"], width=max(bl["w"], 3) * 0.8, bottom=bl["base"], color="#444", alpha=0.75)
                for lm in self.landmarks:
                    for pr in (lm.get("parts") or [lm]):
                        c = np.array(pr["c"])
                        t = np.clip(((c - a) @ (b - a)) / (L * L), 0, 1)
                        if np.linalg.norm(a + (b - a) * t - c) < max(pr["w"], pr["d"]) * 0.65:
                            ax.bar(t * L, pr["h"], width=max(pr["w"], 3) * 0.85, bottom=pr["base"], color="#991b1b", alpha=0.8)
                ax.xaxis.set_major_locator(MultipleLocator(20))
                ax.yaxis.set_major_locator(MultipleLocator(10))
                ax.grid(True, alpha=0.25, lw=0.6)
                ax.set_title(f"剖面 {sec['id']}：{sec.get('why', '')}")
                ax.set_aspect("equal"); ax.set_ylabel("m")
            fig.savefig(out / "sections.png", dpi=110, bbox_inches="tight")
            plt.close(fig)

        # --- camera overlay on painting ---
        from PIL import Image
        img = Image.open(self.folder / self.spec["painting"]["file"])
        fig, ax = plt.subplots(figsize=(7, 7 * img.size[1] / img.size[0]))
        ax.imshow(img)
        if self.camera.get("fitted"):
            p = [*self.camera["eye"], self.camera["yaw"], self.camera["pitch"], self.camera["fov"], self.camera.get("cy_offset", 0.0)]
            size = self.spec["painting"]["size_px"]
            for t in self.terraces:
                X = np.array([[x, t["y"], z] for x, z in t["poly"]] + [[t["poly"][0][0], t["y"], t["poly"][0][1]]])
                uv, zc = self.project(p, X, size)
                if (zc > 0.2).all():
                    ax.plot(uv[:, 0], uv[:, 1], "-", color="#ffcc00", lw=1.0, alpha=0.8)
            for rg in self.ridges:
                rpts = rg["pts"]
                seg = np.diff(rpts, axis=0)
                cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(seg, axis=1))])
                tot = max(float(cum[-1]), 1e-6)
                end_r = float(rg.get("end_ratio", 0.38))
                X_r = []
                for si in range(29):
                    ua = si / 28.0
                    rx = float(np.interp(ua * tot, cum, rpts[:, 0]))
                    rz = float(np.interp(ua * tot, cum, rpts[:, 1]))
                    cy_r = float(rg["peak_y"]) * (end_r + (1.0 - end_r) * math.sin(math.pi * ua)) - 1.5
                    X_r.append([rx, cy_r, rz])
                uv, zc = self.project(p, np.array(X_r), size)
                m = zc > 0.5
                if m.sum() > 1:
                    ax.plot(uv[m, 0], uv[m, 1], "--", color="#c084fc", lw=1.4)
            for b in self.buildings:
                X = np.array([[b["c"][0], b["base"] + b["h"], b["c"][1]]])
                uv, zc = self.project(p, X, size)
                if zc[0] > 0.2:
                    ax.plot(*uv[0], "s", color="#222", ms=2.6)
            for lm in self.landmarks:
                for pr in (lm.get("parts") or [lm]):
                    X = np.array([[pr["c"][0], pr.get("apex_y", pr["base"] + pr["h"]), pr["c"][1]]])
                    uv, zc = self.project(p, X, size)
                    if zc[0] > 0.2:
                        ax.plot(*uv[0], "s", color="#8e1b1b", ms=4)
            for a in self.camera["anchors"]:
                ax.plot(*a["px"], "o", mfc="none", mec="#00e5ff", ms=8)
                ax.plot(*a["proj"], "x", color="#ff1744", ms=7)
                ax.plot([a["px"][0], a["proj"][0]], [a["px"][1], a["proj"][1]], color="#ff1744", lw=0.8)
            ax.set_title(
                f"机位拟合：RMS {self.camera['rms_px']:.1f} px，眼高 +{self.camera.get('eye_above_guess_ground_m', 0):.1f}m，"
                f"cy {self.camera.get('cy_offset', 0):+.3f}"
            )
        ax.set_xlim(0, img.size[0]); ax.set_ylim(img.size[1], 0); ax.axis("off")
        fig.savefig(out / "camera_overlay.png", dpi=110, bbox_inches="tight")
        plt.close(fig)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default="coldstart/gardanne")
    ap.add_argument("--uv-grid", action="store_true")
    ap.add_argument("--raycast", help="X,Y[,TERRACE_ID]")
    ap.add_argument("--side-by-side", action="store_true")
    ap.add_argument("--rules_off", action="store_true", help="ablation only: disable architectural placement rules")
    args = ap.parse_args()
    global RULES_OFF
    RULES_OFF = bool(args.rules_off)

    folder = Path(args.folder)
    c = City(folder)
    c.resolve_terraces()
    c.resolve_streets()
    c.cap_void_stairs()
    c.resolve_landmarks()
    c.fit_camera()
    c.resolve_buildings()
    c.complete_hinterland()
    c.resolve_vegetation()
    c.check_enclosure()
    c.resolve_walk()
    c.check_diagram_alignment()
    c.resolve_terrain_base()
    c.run_guardrails()

    if args.raycast:
        parts = [s.strip() for s in args.raycast.split(",")]
        px_x, px_y = float(parts[0]), float(parts[1])
        tid = parts[2] if len(parts) > 2 and parts[2] else None
        res = c.raycast_px(px_x, px_y, tid)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    checks = c.write()
    if args.uv_grid:
        c.draw_uv_grid()
    if args.side_by_side:
        c.draw_side_by_side()

    for k in ("errors", "warnings", "autofix", "passes"):
        for m in checks[k]:
            print(f"{k[:-1].upper() if k != 'autofix' else 'AUTOFIX':8} {m}")
    print(f"-> {folder / 'build'}")
    sys.exit(1 if checks["errors"] else 0)


if __name__ == "__main__":
    main()
